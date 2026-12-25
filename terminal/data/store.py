"""Historique d'un symbole en memoire : bougies 1h (depuis l'ancre / l'annee precedente), bougies 5 min +
Open Interest sur ~29 jours, et contexte derives (funding, base, ratio long/short, prix spot / Coinbase).
refresh() ne telecharge que ce qui manque ; le contexte est optionnel (ses erreurs n'arretent rien)."""
from __future__ import annotations
import gzip
import json
import os
import time
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path

from engine.atr import Candle
from .net import together

H1 = 3_600_000
M5 = 300_000
M1 = 60_000
M1_BARS = 4500     # V36 : bougies 1 minute gardées pour les unités 1m (les 25 dernières heures) et 3m (V54 : 3 jours, 1 500 bougies de 3 minutes)
DAY = 86_400_000
OI_DAYS = 29       # Binance ne donne l'OI 5 min que sur ~30 jours
M5_FINE_DAYS = 70  # bougies 5 min gardees pour les profils de volume du jour, de la semaine et du mois (courants et precedents)
OI_RETRY = (15_000, 30_000, 60_000, 120_000, 300_000)     # V68 : pauses entre deux demandes de l'interet ouvert quand il ne repond pas
OI_FRESH = 45 * 60_000    # V68 : au-dela, le dernier interet ouvert connu est trop vieux pour decrire le moment (les releves ont quelques minutes de retard)
EARLIEST = 1_567_296_000_000      # 2019-09-01 : debut des futures perpetuels Binance (BTC)
REREAD = 3         # V70 : à chaque lecture, les deux dernières bougies FERMÉES sont relues avec celle en cours : lue une seconde après sa clôture, une bougie peut
                   # encore changer (transaction arrivée en retard). Avant, cette première lecture restait pour toujours, jusque dans le cache du disque
CACHE_VERSION = 3       # V23 : volume en dollars de chaque bougie (VWAP exact) ; V37 : volume acheteur en dollars (delta exact) ; l'ancien cache est retelecharge une fois


def merge(lst: list, new: list) -> None:
    """Range `new` (dans l'ordre) a la fin de lst : une bougie deja connue est remplacee par sa version la plus recente (celle qui se formait, et
    V70 : les dernieres fermees), une bougie qui manquait prend sa place."""
    if not new:
        return
    i = len(lst)
    while i > 0 and lst[i - 1].t >= new[0].t:
        i -= 1
    if i == len(lst):
        lst.extend(new)
        return
    d = {k.t: k for k in lst[i:]}
    d.update((k.t, k) for k in new)
    lst[i:] = [d[t] for t in sorted(d)]


class DataStore:
    def __init__(self, source, symbol: str, anchor_ms: int, history_years: int = 0, cache_dir: str | None = None):
        self.source, self.symbol = source, symbol
        now = source.now_ms()
        y = datetime.fromtimestamp(now / 1000, timezone.utc).year
        prev_year = int(datetime(y - 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        # le profil de l'annee precedente est necessaire ; au-dela, l'historique le plus long possible (ou N annees)
        wanted = EARLIEST if history_years <= 0 else now - int(history_years * 365.25 * DAY)
        self.history_start = min(anchor_ms, prev_year, wanted)
        self.cache = Path(cache_dir) / f"h1_{symbol}.json.gz" if cache_dir else None
        self._saved_at = 0.0
        self._saved_n = 0
        self.h1: list[Candle] = []
        self.m5: list[Candle] = []
        self.m1: list[Candle] = []                         # V36 : bougies 1 minute récentes (unité 1m)
        self.m1_error = None
        self.m5_old: list[Candle] = []                       # bougies 5 min plus anciennes que m5 (profils de volume precis)
        self._m5_old_try = 0.0
        self.oi: dict[int, float] = {}                       # ouverture de la bougie 5 min -> OI a sa fin
        self.oi_t: list[int] = []                            # memes donnees, triees (recherche par date)
        self.oi_v: list[float] = []
        self.oi_now = None                                   # V37 : (heure ms, OI) à l'instant, plus récent que les relevés 5 min
        self.oi_error = None                                 # V68 : pourquoi l'interet ouvert manque (None : tout va bien)
        self._oi_fails, self._oi_next = 0, 0                 # V68 : echecs de suite, et heure (ms) avant laquelle on ne redemande pas
        self.ctx = {"premium": None, "funding": [], "ls_global": [], "ls_top": [], "spot": None,
                    "coinbase": None, "errors": {}}
        self.ctx_at: dict = {}                               # V70 : heure (ms) de la derniere lecture reussie de chacun (controle des donnees)
        self._ctx_due = {"funding": 0.0, "ls": 0.0, "px": 0.0, "coinbase": 0.0}
        self._fund_next = None                          # V70 : prochain versement annoncé à la dernière lecture du funding
        self.last_error = None
        self.last_refresh = 0
        self._oi_look = 0                               # V70 : prochaine recherche d'un releve d'interet ouvert manquant
        self._redo = None                               # V70 : bougies a relire a partir de cette heure (reread)
        self.redone: dict[int, int] = {}                # heure -> derniere relecture demandee
        self.repaired = 0                               # nombre de fois ou une bougie ancienne a ete corrigee ou remise a sa place

    def reread(self, t: int) -> bool:
        """V70 : le controle des donnees a trouve un trou, ou deux bougies qui ne concordent pas : tout est relu depuis l'heure t au prochain passage.
        Au plus une fois par heure pour un meme endroit (la bourse peut ne rien avoir de mieux)."""
        now = self.source.now_ms()
        if now - self.redone.get(t, 0) < H1:
            return False
        self.redone[t] = now
        self._redo = t if self._redo is None else min(self._redo, t)
        return True

    # --- cache disque des bougies 1h fermees : le redemarrage ne retelecharge que ce qui manque ---
    def _load_cache(self) -> None:
        if not self.cache or self.h1:
            return
        try:
            with gzip.open(self.cache, "rt", encoding="utf-8") as f:
                d = json.load(f)
            if d.get("v") != CACHE_VERSION or d.get("symbol") != self.symbol or not d["rows"] \
                    or d.get("start", 0) > self.history_start + 2 * DAY:
                return                                       # autre version / paire, ou cache demande avec moins d'historique
            self.h1 = [Candle(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8] if len(r) > 8 else 0.0) for r in d["rows"] if r[0] >= self.history_start - self.history_start % H1]   # V37 : 9e valeur facultative
            self._saved_n = len(self.h1)
        except (OSError, ValueError, KeyError, IndexError, EOFError):
            self.h1 = []

    def reopened(self) -> bool:
        """V72 : terminal rouvert : l'historique horaire attend sur le disque, il ne manque que les derniers jours."""
        return not self.m5 and bool(self.h1 or (self.cache and self.cache.exists()))

    def save_cache(self) -> None:
        """V72 : ecrit par paquets, et par l'appelant une fois le verrou du service rendu. Avant, l'ecriture se faisait mot par mot sous le verrou : la page
        restait figee plusieurs secondes par paire a l'ouverture, puis a chaque nouvelle heure."""
        closed = self.closed_h1()
        if not self.cache or len(closed) < 100 or len(closed) == self._saved_n:
            return
        if self._saved_n and time.time() - self._saved_at < 1800:      # au plus une ecriture toutes les 30 min
            return
        try:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache.with_suffix(".tmp")
            head = json.dumps({"v": CACHE_VERSION, "symbol": self.symbol, "start": self.history_start})
            with gzip.open(tmp, "wb", compresslevel=3) as f:
                f.write((head[:-1] + ', "rows": [').encode())
                for i in range(0, len(closed), 4000):
                    rows = json.dumps([[k.t, k.o, k.h, k.l, k.c, k.v, k.tb, k.q, k.bq] for k in closed[i:i + 4000]])
                    f.write(((", " if i else "") + rows[1:-1]).encode())
                f.write(b"]}")
            os.replace(tmp, self.cache)
            self._saved_n, self._saved_at = len(closed), time.time()
        except OSError:
            pass

    def fetch(self) -> dict:
        """V46 : partie RESEAU du rafraichissement. Ne modifie aucune liste lue par l'affichage : elle se fait donc SANS le verrou du
        service (avant, chaque graphique attendait la fin de ces echanges avec Binance). Le resultat passe ensuite a apply()."""
        now = self.source.now_ms()
        self._load_cache()
        d = {"now": now}
        redo = self._redo

        def from_(a, step):                                      # V70 : premiere bougie a (re)lire
            t = a[-min(REREAD, len(a))].t
            return t if redo is None else max(a[0].t, min(t, redo - redo % step))

        def hours():
            s1 = from_(self.h1, H1) if self.h1 else self.history_start - self.history_start % H1
            d["h1"] = self.source.candles(self.symbol, "1h", s1, now)

        def fives():
            s5 = from_(self.m5, M5) if self.m5 else now - OI_DAYS * DAY
            s5 -= s5 % M5
            d["m5"] = self.source.candles(self.symbol, "5m", s5, now)
            self._load_old_m5(now, self.m5[0].t if self.m5 else (d["m5"][0].t if d["m5"] else None))

        def minutes():
            try:                                                 # V36 : bougies 1 minute ; un échec n'arrête rien (le reste continue)
                sm = from_(self.m1, M1) if self.m1 else now - M1_BARS * M1
                d["m1"] = self.source.candles(self.symbol, "1m", sm - sm % M1, now)
                d["m1_error"] = None
            except Exception as e:
                d["m1"], d["m1_error"] = None, f"{type(e).__name__}: {str(e)[:120]}"

        def interest():
            # V68 : une panne de l'interet ouvert (autre adresse que les bougies) n'arrete plus rien : avant, elle figeait aussi les bougies, donc les
            # niveaux, les alertes et le suivi des idees. Il est redemande de plus en plus rarement ; ce qui manque arrive d'un coup a son retour.
            d["oi"], d["oi_error"] = [], self.oi_error
            if now >= self._oi_next:
                so = (self.oi_t[-1] + M5 + M5) if self.oi_t else now - OI_DAYS * DAY
                so = min(so, self._oi_hole(now) or so)
                try:
                    d["oi"] = self.source.open_interest(self.symbol, "5m", so, now)
                    d["oi_error"], self._oi_fails, self._oi_next = None, 0, 0
                except Exception as e:
                    d["oi_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                    self._oi_next = now + OI_RETRY[min(self._oi_fails, len(OI_RETRY) - 1)]
                    self._oi_fails += 1
            try:                                                 # V37 : intérêt ouvert à l'instant (la bougie en cours n'attend plus le relevé 5 min)
                d["oi_now"] = self.source.open_interest_now(self.symbol)
            except Exception:
                d["oi_now"] = None
        jobs = (hours, fives, minutes, interest)
        if self.h1 and self.reopened() and getattr(self.source, "together", False):
            together(jobs)                                       # V72 : terminal rouvert (une trentaine de pages a lire) : les quatre series ensemble, deux fois moins d'attente
        else:                                                    # premiere installation (tout l'historique) : l'une apres l'autre, pour rester loin des limites de Binance
            for job in jobs:
                job()
        if self._redo == redo:                                   # V70 : relecture faite (en cas de panne avant ici, elle reste a faire)
            self._redo = None
        return d

    def _put(self, lst: list, new: list) -> None:
        """V70 : merge(), en comptant (`repaired`) les corrections d'une bougie ANCIENNE : ce qui en avait ete deduit est alors a recompter
        (Market.recount). Les dernieres bougies, relues a chaque passage, ne comptent pas."""
        if new and len(lst) > REREAD and new[0].t < lst[-REREAD].t:
            t = lst[-REREAD].t
            i = len(lst) - REREAD
            while i > 0 and lst[i - 1].t >= new[0].t:
                i -= 1
            was = {k.t: k.row() for k in lst[i:-REREAD]}
            if any(k.t < t and was.get(k.t) != k.row() for k in new):
                self.repaired += 1
        merge(lst, new)

    def _oi_hole(self, now: int) -> int | None:
        """V70 : heure du premier releve qui manque dans les dernieres 24 heures (publie en retard par la bourse), au plus une fois par quart d'heure.
        Avant, un releve saute n'etait jamais redemande."""
        if now < self._oi_look:
            return None
        self._oi_look = now + 15 * M1
        ts = self.oi_t[-288:]
        return next((a + M5 + M5 for a, b in zip(ts, ts[1:]) if b - a > M5), None)

    def apply(self, d: dict) -> None:
        """V46 : range en memoire ce que fetch() a lu. Rapide (aucun reseau) : c'est la seule partie faite sous le verrou du service."""
        self._put(self.h1, d["h1"])
        self._put(self.m5, d["m5"])
        if d.get("m1") is not None:
            self._put(self.m1, d["m1"])
            if len(self.m1) > M1_BARS + 300:
                del self.m1[:-M1_BARS]
        self.m1_error = d.get("m1_error")
        for ts, v in d["oi"]:
            k = ts - M5
            if k not in self.oi:
                self.oi[k] = v
                if not self.oi_t or k > self.oi_t[-1]:
                    self.oi_t.append(k)
                    self.oi_v.append(v)
                else:                                            # V70 : releve qui manquait : a sa place
                    i = bisect_left(self.oi_t, k)
                    self.oi_t.insert(i, k)
                    self.oi_v.insert(i, v)
        if d.get("oi_now") is not None:
            self.oi_now = d["oi_now"]
        self.oi_error = d.get("oi_error")
        old = d["now"] - (M5_FINE_DAYS + 1) * DAY                  # V70 : terminal allumé des semaines : les bougies 5 min trop vieilles sont rendues
        for name in ("m5_old", "m5"):
            a = getattr(self, name)
            if a and a[0].t < old - DAY:                            # (une fois par jour ; nouvelle liste : un lecteur garde la sienne)
                setattr(self, name, [k for k in a if k.t >= old])
        self.last_refresh = d["now"]
        self.last_error = None

    def refresh(self) -> None:
        self.apply(self.fetch())
        self.save_cache()

    def _load_old_m5(self, now: int, first_t=None) -> None:
        """Une seule fois : les bougies 5 min des (M5_FINE_DAYS - OI_DAYS) jours qui precedent m5. Un echec n'arrete rien (nouvel essai dans l'heure).
        `first_t` : debut de la premiere bougie 5 min connue (celle de m5, ou celle qui vient d'etre lue au premier passage)."""
        if first_t is None:
            first_t = self.m5[0].t if self.m5 else None
        if self.m5_old or first_t is None or time.time() - self._m5_old_try < 3600:
            return
        self._m5_old_try = time.time()
        a = now - M5_FINE_DAYS * DAY
        a -= a % M5
        b = first_t - M5
        if b <= a:
            return
        try:
            self.m5_old = [k for k in self.source.candles(self.symbol, "5m", a, b) if k.t < first_t]
        except Exception:
            self.m5_old = []

    def fine_m5(self) -> list:
        """Toutes les bougies 5 min disponibles (anciennes + recentes), dans l'ordre."""
        return self.m5_old + self.m5 if self.m5_old else self.m5

    def refresh_context(self) -> None:
        """Donnees de contexte (V2). Chacune peut echouer sans bloquer le reste."""
        now = self.source.now_ms()
        errs = dict(self.ctx["errors"])                 # V46 : copie, remplacee d'un coup a la fin (cette fonction tourne hors du verrou du service)

        def safe(name, fn):
            try:
                v = fn()
                errs.pop(name, None)
                self.ctx_at[name] = now
                return v
            except Exception as e:                      # reseau, endpoint absent, format inattendu...
                errs[name] = f"{type(e).__name__}: {str(e)[:150]}"
                return None

        self.ctx["premium"] = safe("premium", lambda: self.source.premium_index(self.symbol)) or self.ctx["premium"]
        wall = time.time()
        if wall >= self._ctx_due["px"]:                         # prix spot / Coinbase : inutile de les demander a chaque cycle
            self.ctx["spot"] = safe("spot", lambda: self.source.spot_price(self.symbol))
            from data.binance import coinbase_product
            if wall >= self._ctx_due["coinbase"]:                # V72 : Coinbase muet (reseau qui le bloque) : redemande toutes les 5 minutes. Avant : trois essais par
                self.ctx["coinbase"] = safe("coinbase", lambda: self.source.coinbase_price(coinbase_product(self.symbol)))      # paire a chaque passage, 6 a 60 s perdues
                self._ctx_due["coinbase"] = 0.0 if self.ctx["coinbase"] is not None else wall + 300
            self._ctx_due["px"] = wall + 15
        paid = self.ctx["funding"][-1][0] if self.ctx["funding"] else None
        nxt = (self.ctx["premium"] or {}).get("next_funding")
        if wall >= self._ctx_due["funding"] or (paid and nxt and nxt != self._fund_next and now > paid + H1):      # V70 : un versement vient de tomber
            self._fund_next = nxt
            f = safe("funding", lambda: self.source.funding_history(self.symbol, now - 7 * DAY, now))
            if f is not None:
                self.ctx["funding"] = f
                self._ctx_due["funding"] = wall + 3600
        if wall >= self._ctx_due["ls"]:
            g = safe("ls_global", lambda: self.source.long_short(self.symbol, "15m", now - 2 * DAY, now, "global"))      # V70 : au quart d'heure (avant : à l'heure)
            tp = safe("ls_top", lambda: self.source.long_short(self.symbol, "15m", now - 2 * DAY, now, "top"))
            if g is not None:
                self.ctx["ls_global"] = g
            if tp is not None:
                self.ctx["ls_top"] = tp
            self._ctx_due["ls"] = wall + 300
        self.ctx["errors"] = errs

    def oi_stale(self) -> bool:
        """V68 : le dernier interet ouvert connu est trop vieux (panne) pour dire quoi que ce soit du moment."""
        return bool(self.oi_t) and self.source.now_ms() - (self.oi_t[-1] + M5) > OI_FRESH

    def forming_h1(self):
        k = self.h1[-1] if self.h1 else None
        return k if k and k.t + H1 > self.source.now_ms() else None

    def closed_h1(self):
        now = self.source.now_ms()
        return self.h1 if not self.h1 or self.h1[-1].t + H1 <= now else self.h1[:-1]
