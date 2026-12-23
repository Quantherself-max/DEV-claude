"""Intérêt ouvert archivé (V29), pour la carte des liquidations sur plusieurs mois : archives publiques quotidiennes de Binance
(« metrics », data.binance.vision, une valeur toutes les 5 minutes depuis décembre 2021), gardées dans data_local/history/<PAIRE>/raw_metrics
(le même dossier que tools/fetch_history.py : ce qui y est déjà n'est pas retéléchargé). 11 Ko par jour, 2 Mo pour 180 jours.
SimOiArchive fabrique un intérêt ouvert plausible pour le mode « données simulées » (rien n'est écrit sur le disque)."""
from __future__ import annotations
import calendar
import json
import math
import os
import random
import threading
import time
from array import array
from bisect import bisect_left
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor

from engine import history
from . import listing

DAY = 86_400_000
M5 = 300_000


def _ymd(t_ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(t_ms / 1000))


class Points(Mapping):
    """Relevés {heure (ms) : valeur} à pas régulier, dans un seul tableau (V70) : 8 octets par relevé au lieu d'une centaine dans un dictionnaire
    (trois paires, 180 jours de relevés toutes les 5 minutes et cinq ans d'heures). Se lit comme un dictionnaire, dans l'ordre du temps ; un
    relevé qui ne tombe pas sur le pas est gardé à part."""
    __slots__ = ("step", "t0", "a", "n", "odd")
    HOLE = float("nan")

    def __init__(self, step: int, src=None):
        self.step, self.t0, self.a, self.n, self.odd = int(step), 0, array("d"), 0, {}
        if isinstance(src, Points):
            self.t0, self.a, self.n, self.odd = src.t0, array("d", src.a), src.n, dict(src.odd)

    def put(self, t: int, v: float) -> None:
        i, r = divmod(t - self.t0, self.step) if len(self.a) else (0, t % self.step)
        if r or abs(i) > 4_000_000:                            # hors du pas (ou date absurde) : à part
            self.odd[t] = v
            return
        if not len(self.a):
            self.t0 = t
        if i < 0:
            self.a, self.t0, i = array("d", [self.HOLE]) * -i + self.a, t, 0
        elif i >= len(self.a):
            self.a.extend(array("d", [self.HOLE]) * (i - len(self.a) + 1))
        self.n += self.a[i] != self.a[i]
        self.a[i] = v

    def get(self, t, default=None):
        i, r = divmod(t - self.t0, self.step)
        if not r and 0 <= i < len(self.a):
            v = self.a[i]
            if v == v:
                return v
        return self.odd.get(t, default) if self.odd else default

    def __getitem__(self, t):
        v = self.get(t)
        if v is None:
            raise KeyError(t)
        return v

    def __contains__(self, t):
        return self.get(t) is not None

    def __len__(self):
        return self.n + len(self.odd)

    def series(self, since: int = 0):
        """(heures, valeurs) triées, à partir de `since`."""
        i0 = max(0, -((self.t0 - since) // self.step))
        ts, vs, t = [], [], self.t0 + i0 * self.step
        for v in self.a[i0:]:
            if v == v:
                ts.append(t)
                vs.append(v)
            t += self.step
        for t, v in sorted(self.odd.items()):
            if t >= since:
                k = bisect_left(ts, t)
                ts.insert(k, t)
                vs.insert(k, v)
        return ts, vs

    def first(self):
        """Heure du premier relevé, None s'il n'y en a pas."""
        i = next((i for i, v in enumerate(self.a) if v == v), None)
        return min(([self.t0 + i * self.step] if i is not None else []) + list(self.odd), default=None)

    def __iter__(self):
        return iter(self.series()[0])

    def items(self):
        return list(zip(*self.series()))


class OiArchive:
    """points() -> {horodatage (ms) : intérêt ouvert en pièces} pour les `days` derniers jours ; fetch() télécharge les jours manquants."""

    def __init__(self, symbol: str, folder: str, days: int = 180, now=time.time, http_bytes=None, workers: int = 4, seed=None):
        """seed (V70) : (relevés, jours couverts en ms) livrés avec le terminal (data/recentpack.py) : ces jours-là ne sont pas téléchargés."""
        self.symbol, self.folder, self.days, self.now, self.workers = symbol.upper(), folder, max(1, int(days)), now, workers
        self.http_bytes = http_bytes
        self.lock = threading.Lock()
        self._pts = Points(M5)
        self._parsed: set = set()
        self.seeded: set = set(seed[1]) if seed and seed[0] is not None else set()
        if self.seeded and seed[0].step == M5:                             # (les relevés d'une heure sont gardés par DeepOi)
            first = min(self._wanted(), default=0)
            self._pts = Points(M5)
            for t, v in zip(*seed[0].series(first)):
                self._pts.put(t, v)
        self._tried_path = os.path.join(folder, "_essais.json")

    def _file(self, day: int) -> str:
        return os.path.join(self.folder, f"{self.symbol}-metrics-{_ymd(day)}.zip")

    def _wanted(self):
        today = int(self.now() * 1000) // DAY * DAY
        first = listing.first_ms(self.symbol)                              # V42 : rien avant le premier jour de la paire
        return [d for d in (today - k * DAY for k in range(1, self.days + 1)) if d >= first]

    def days_count(self) -> int:
        return sum(1 for d in self._wanted() if d in self.seeded or os.path.exists(self._file(d)))

    def points(self) -> Points:
        """Lit les archives présentes (une seule fois chacune). Le résultat n'est jamais modifié ensuite : de nouveaux jours donnent un nouvel objet."""
        with self.lock:
            pts = None
            for d in self._wanted():
                f = self._file(d)
                if d in self.seeded or f in self._parsed or not os.path.exists(f):
                    continue
                self._parsed.add(f)
                pts = Points(M5, self._pts) if pts is None else pts
                try:
                    for t, oi, _, _ in history.parse_metrics(history.read_zip_rows(f)):
                        pts.put(t, oi)
                except Exception:                                  # archive abîmée : supprimée, elle sera retéléchargée
                    try:
                        os.remove(f)
                    except OSError:
                        pass
                    self._parsed.discard(f)
            if pts is not None:
                self._pts = pts
            return self._pts

    def fetch(self, stop_ev=None) -> int:
        """Télécharge les jours manquants, du plus récent au plus ancien. Une archive absente (404) n'est redemandée qu'une fois par jour
        pendant 3 jours (publication du lendemain), puis une fois par semaine. Rend le nombre de jours ajoutés."""
        if self.http_bytes is None:
            from .trades import http_bytes
            self.http_bytes = http_bytes
        os.makedirs(self.folder, exist_ok=True)
        try:
            with open(self._tried_path, encoding="utf-8") as f:
                tried = json.load(f)
        except (OSError, ValueError):
            tried = {}
        now = int(self.now() * 1000)
        todo = []
        for d in self._wanted():
            if d in self.seeded or os.path.exists(self._file(d)):
                continue
            age = (now - d) // DAY
            if now - int(tried.get(_ymd(d), 0)) < (DAY if age <= 3 else 7 * DAY):
                continue
            todo.append(d)

        def one(day):
            if stop_ev is not None and stop_ev.is_set():
                return None
            y, m, dd = (int(x) for x in _ymd(day).split("-"))
            raw = self.http_bytes(history.vision_metrics_url(self.symbol, y, m, dd), timeout=60)
            if raw is None:
                return False
            tmp = self._file(day) + ".part"
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, self._file(day))
            return True

        got, err = 0, None
        self.new_days = []                                     # V47 : jours ajoutés par ce passage (la carte décide s'il faut la rejouer)
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            futs = [(d, ex.submit(one, d)) for d in todo]
            for d, fu in futs:
                try:
                    ok = fu.result()
                except Exception as e:                             # réseau : ce jour sera redemandé au prochain tour
                    err = e
                    continue
                if ok:
                    got += 1
                    self.new_days.append(d)
                elif ok is False:
                    tried[_ymd(d)] = now
        try:
            with open(self._tried_path, "w", encoding="utf-8") as f:
                json.dump(tried, f)
        except OSError:
            pass
        if err is not None and not got:
            raise err
        return got


class SimOiArchive:
    """Mode simulé : un intérêt ouvert plausible (tendance, rafales de nouvelles positions, purges) avant les 30 jours fournis par la source
    simulée, raccordé à sa première valeur. first() -> (horodatage, valeur) de la première valeur de la source, ou None."""

    def __init__(self, symbol: str, first, days: int = 180, now=time.time):
        self.symbol, self.first, self.days, self.now = symbol, first, max(1, int(days)), now
        self._pts = None

    def days_count(self) -> int:
        return self.days if self._pts else 0

    def points(self) -> dict:
        if self._pts is None:
            f = self.first()
            if not f:
                return {}
            t_end, v_end = f
            t0 = (int(self.now() * 1000) - self.days * DAY) // M5 * M5
            rnd = random.Random(f"oi-{self.symbol}")
            oi, walk = 1.0, []
            for t in range(t0, t_end, M5):
                d = rnd.gauss(0.00002, 0.0004)
                if rnd.random() < 0.02:
                    d += rnd.uniform(0.002, 0.009)
                if rnd.random() < 0.012:
                    d -= 0.004 * oi
                oi = max(0.3, oi + d)
                walk.append((t, oi))
            k = v_end / walk[-1][1] if walk else 1.0
            self._pts = {t: v * k for t, v in walk}
        return self._pts

    def fetch(self, stop_ev=None) -> int:
        return 0


class DeepOi:
    """V33 : intérêt ouvert sur plusieurs années (depuis décembre 2021, début des archives « metrics » de Binance), une valeur par heure, pour
    les bougies d'intérêt ouvert sous le graphique en journalier et en 4 heures. Mêmes fichiers que OiArchive (dossier raw_metrics : rien n'est
    téléchargé deux fois) ; seule la dernière valeur de chaque heure est gardée en mémoire (40 000 valeurs pour 4 ans et demi au lieu de 500 000).
    Les heures déjà lues sont gardées dans oi_deep_1h.csv : au redémarrage, seules les nouvelles archives sont relues."""

    START = 1_638_316_800_000          # 2021-12-01

    def __init__(self, symbol: str, folder: str, now=time.time, http_bytes=None, seed=None):
        days = max(1, int((now() * 1000 - self.START) // DAY))
        self.arch = OiArchive(symbol, folder, days, now=now, http_bytes=http_bytes, seed=seed)
        self.seed = seed if self.arch.seeded else None                     # V70 : relevés d'une heure livrés avec le terminal
        self.folder = folder
        self.cache = os.path.join(folder, "oi_deep_1h.csv")
        self.lock = threading.Lock()
        self._pts = Points(3_600_000)
        self._done: set = set()
        self._loaded = False

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        if self.seed is not None:
            self._pts = Points(3_600_000, self.seed[0])
        try:
            with open(self.cache, encoding="utf-8") as f:
                head = f.readline().strip()
                self._done = set(head.split(",")[1:]) if head.startswith("#done") else set()
                for line in f:
                    a, _, b = line.partition(",")
                    try:
                        self._pts.put(int(a), float(b))
                    except ValueError:
                        continue
        except OSError:
            pass
        self._done |= {os.path.basename(self.arch._file(d)) for d in self.arch.seeded}

    def refresh(self) -> int:
        """Lit les archives présentes pas encore lues (à appeler en tâche de fond, la lecture se fait hors du verrou) ; rend le nombre de jours ajoutés."""
        with self.lock:
            self._load()
            todo = [f for f in (self.arch._file(d) for d in self.arch._wanted())
                    if os.path.basename(f) not in self._done and os.path.exists(f)]
        last, names = {}, []
        for f in todo:
            try:
                rows = history.parse_metrics(history.read_zip_rows(f))
            except Exception:
                continue
            for t, oi, _, _ in rows:
                if oi:
                    last[(t + 3_599_999) // 3_600_000 * 3_600_000] = oi              # clé : fin de l'heure ; le dernier relevé de l'heure l'emporte
            names.append(os.path.basename(f))
        self.new_days = sorted({calendar.timegm(time.strptime(n.rsplit("-metrics-", 1)[1][:10], "%Y-%m-%d")) * 1000
                                for n in names if "-metrics-" in n})
        if not names:
            return 0
        with self.lock:
            pts = Points(3_600_000, self._pts)
            for t in sorted(last):
                pts.put(t, last[t])
            self._pts = pts
            self._done.update(names)
            try:
                tmp = self.cache + ".part"
                with open(tmp, "w", encoding="utf-8") as fo:
                    fo.write("#done," + ",".join(sorted(self._done)) + "\n")
                    for t, v in pts.items():
                        fo.write(f"{t},{v}\n")
                os.replace(tmp, self.cache)
            except OSError:
                pass
        return len(names)

    def fetch(self, stop_ev=None) -> int:
        n = self.arch.fetch(stop_ev)
        self.refresh()
        return n

    def points(self) -> Points:
        with self.lock:
            self._load()
            return self._pts

    def days_count(self) -> int:
        return len(self._done)
