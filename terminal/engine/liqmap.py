"""Carte des liquidations sur plusieurs mois (V29), pour l'AFFICHAGE seulement.
V47 : sur plusieurs années (depuis décembre 2021, début des archives d'intérêt ouvert de Binance), une photo par heure sur la dernière
année et une toutes les 4 heures avant.

Même moteur que les poches de liquidation (engine/liquidity.py : leviers 10x, 25x, 50x et 100x, répartition longs / shorts par le
volume acheteur agressif, un niveau s'éteint quand le prix le touche, réduction quand l'intérêt ouvert baisse), rejoué sur les bougies
d'une heure avec l'intérêt ouvert de chaque heure : celui des 29 derniers jours (adresse Binance, comme les poches) et, avant, celui
des archives publiques de Binance (« metrics », data.binance.vision, toutes les 5 minutes depuis décembre 2021). Une photo compacte par
heure (tranches de 0,15 % du prix, ±30 % autour du prix de l'heure).

Ce moteur est SÉPARÉ de celui des poches : les poches, les confluences, les idées de trade et leurs scores ne changent pas.
C'est une estimation (on ne connaît ni les leviers réels ni les prix d'entrée), comme les cartes de liquidation des sites spécialisés.

V70 : la carte d'une paire tenait 35 Mo en mémoire et demandait des dizaines de millions d'additions à chaque démarrage. Le moteur tient
maintenant le total de chaque tranche à jour au fil des niveaux (Totals), et les photos sont rangées par blocs de 64 heures, tranche par
tranche, compressés : d'une heure à la suivante presque rien ne bouge (les tailles sont gardées AVANT le coefficient commun `g`, qui change à
chaque heure). Même image, vingt fois moins de mémoire."""
from __future__ import annotations
import array
import base64
import math
import threading
import time
import zlib

from . import calme
from .liquidity import LIQ_GRID, LiqEngine, band_of, band_price

H1 = 3_600_000
DAY = 86_400_000
SPAN = 0.30                                   # tranches gardées à ±30 % du prix de l'heure
GAP = 3 * H1                                  # trou dans l'intérêt ouvert au-delà duquel on repart de zéro (pas de bloc artificiel)
OI_LAG = 20 * 60_000                          # V68 : une heure fermée attend son intérêt ouvert (publié quelques minutes après) 20 minutes au plus
LIVE_DAYS = 29                                # V68 : jours que l'adresse Binance donne : une heure restée sans intérêt ouvert peut encore l'obtenir
FINE_DAYS = 365                               # V47 : une photo par heure sur la dernière année...
COARSE = 4 * H1                               # ... et une toutes les 4 heures avant (graphiques 4 h et journalier : mémoire divisée par 4)


def _at_or_after(s, t) -> int:
    lo, hi = 0, len(s)                                                 # recherche par moitiés (bisect avec key= demande Python 3.10)
    while lo < hi:
        mid = (lo + hi) // 2
        if s[mid][0] < t:
            lo = mid + 1
        else:
            hi = mid
    return lo


class Totals(LiqEngine):
    """Le moteur des poches, avec en plus le total de chaque tranche de 0,15 % (longs et shorts, avant le coefficient `g`), tenu à jour à chaque
    niveau créé ou éteint au lieu d'être refait en entier à chaque photo."""

    def __init__(self, **kw):
        super().__init__(max_snaps=2, **kw)
        self.lb: dict[int, float] = {}
        self.sb: dict[int, float] = {}

    def band(self, i: int) -> int:
        b = self._bandc.get(i)
        if b is None:
            b = self._bandc[i] = band_of(LIQ_GRID.price(i))
        return b

    def _add(self, side, price, amt):
        super()._add(side, price, amt)
        b, d = self.band(LIQ_GRID.idx(price)), self.lb if side == "long" else self.sb
        d[b] = d.get(b, 0.0) + amt / self.g

    def _left(self, d, sz, act, edge, gone) -> None:
        """Après un balayage : tranches vidées retirées, celle qui reste entamée recomptée niveau par niveau (aucun reste d'arrondi)."""
        for b in [b for b in d if gone(b)]:
            del d[b]
        if edge is not None:
            b, tot = self.band(edge), 0.0
            for i in act:
                if self.band(i) != b:
                    break
                tot += sz[i]
            d[b] = tot

    def _sweep_long(self, low):
        r = super()._sweep_long(low)
        if r[0]:
            top = self.lact[-1] if self.lact else None
            lim = self.band(top) if top is not None else None
            self._left(self.lb, self.lsz, reversed(self.lact), top, lambda b: lim is None or b > lim)
        return r

    def _sweep_short(self, high):
        r = super()._sweep_short(high)
        if r[0]:
            low = self.sact[0] if self.sact else None
            lim = self.band(low) if low is not None else None
            self._left(self.sb, self.ssz, self.sact, low, lambda b: lim is None or b < lim)
        return r

    def _scale_down(self, f):
        g = self.g * f
        super()._scale_down(f)
        if self.g != g:                                       # coefficient remis à 1 : les tailles ont été multipliées par l'ancien
            for d in (self.lb, self.sb):
                for b in d:
                    d[b] *= g

    def _bands_now(self):
        g = self.g
        return [{b: v * g for b, v in d.items()} for d in (self.lb, self.sb)]


class Bloc:
    """Jusqu'à 64 photos : heures, coefficients `g`, et les tailles (sans `g`) tranche par tranche, compressées."""
    __slots__ = ("t", "g", "b0", "nl", "c0", "ns", "z")

    def __init__(self, photos):
        self.t = array.array("q", [p[0] for p in photos])
        self.g = array.array("d", [p[1] for p in photos])
        n, sides = len(photos), []
        for k in (2, 3):
            lo = min((min(p[k]) for p in photos if p[k]), default=0)
            hi = max((max(p[k]) for p in photos if p[k]), default=-1)
            a = array.array("f", bytes(4 * n * (hi - lo + 1)))
            for j, p in enumerate(photos):
                for b, v in p[k].items():
                    a[(b - lo) * n + j] = v
            sides.append((lo, hi - lo + 1, a))
        (self.b0, self.nl, a), (self.c0, self.ns, b) = sides
        self.z = zlib.compress(a.tobytes() + b.tobytes(), 6)

    def matrix(self) -> array.array:
        a = array.array("f")
        a.frombytes(zlib.decompress(self.z))
        return a

    def photo(self, j: int, a: array.array):
        """(heure, première tranche longs, tailles longs, première tranche shorts, tailles shorts, g) de la j-ième photo ; `a` = matrix()."""
        n = len(self.t)
        cut = self.nl * n
        return self.t[j], self.b0, a[j:cut:n], self.c0, a[cut + j::n], self.g[j]

    def raw(self) -> list:
        """Les photos, comme elles sont entrées."""
        a, out = self.matrix(), []
        for j in range(len(self.t)):
            t, b0, x, c0, y, g = self.photo(j, a)
            out.append((t, g, {b0 + i: v for i, v in enumerate(x) if v > 0}, {c0 + i: v for i, v in enumerate(y) if v > 0}))
        return out


class LiqMap:
    """Photos de la carte, en pièces : `blocs` (compressés, Bloc) puis `tail`, les dernières heures : (début de l'heure, g, tailles longs,
    tailles shorts), tailles sans `g`."""
    SIZE = 64

    def __init__(self, days: int = 180, fine_days: int = FINE_DAYS):
        self.days = max(1, int(days))
        self.fine_days = max(1, int(fine_days))
        self._thin_t = 0
        self.eng = Totals()
        self.blocs: list = []
        self.tail: list = []
        self.fed = None                       # ouverture de la dernière bougie rangée
        self.oi_t = None                      # fin de la dernière heure dont l'intérêt ouvert est connu
        self.oi_first = None                  # première heure avec un intérêt ouvert
        self.missing: set = set()             # V68 : fins des heures récentes rangées sans leur intérêt ouvert (panne, vrai trou)
        self.lock = threading.Lock()

    @property
    def times(self) -> list:
        return [t for b in self.blocs for t in b.t] + [p[0] for p in self.tail]

    @property
    def snaps(self) -> list:
        """Toutes les photos dépliées (contrôles) : (début de l'heure, tailles longs, tailles shorts) par tranche, en pièces."""
        rows = [p for b in self.blocs for p in b.raw()] + self.tail
        return [(t, {b: v * g for b, v in x.items()}, {b: v * g for b, v in y.items()}) for t, g, x, y in rows]

    def _photo(self, t, price):
        """L'état des niveaux à ±30 % de `price`, tailles sans `g`."""
        lo_b, hi_b = band_of(price * (1 - SPAN)), band_of(price * (1 + SPAN))
        e = self.eng
        return (t, e.g, *({b: v for b, v in d.items() if v > 0 and lo_b <= b <= hi_b} for d in (e.lb, e.sb)))

    def _push(self, p) -> None:
        self.tail.append(p)
        if len(self.tail) >= self.SIZE:
            self.blocs.append(Bloc(self.tail))
            self.tail = []

    def _drop(self, before: int) -> None:
        """Photos plus vieilles que la durée gardée : par blocs entiers."""
        while self.blocs and self.blocs[0].t[-1] < before:
            del self.blocs[0]

    def _thin(self, cut: int) -> None:
        """Photos passées au-delà d'un an : une toutes les 4 heures (les petits blocs voisins sont réunis)."""
        out, rest = [], []
        for b in self.blocs:
            if b.t[0] >= cut or (len(b.t) == self.SIZE and all(t % COARSE == 0 for t in b.t) and not rest):
                if rest:
                    out.append(Bloc(rest))
                    rest = []
                out.append(b)
                continue
            for p in b.raw():
                if p[0] >= cut or p[0] % COARSE == 0:
                    rest.append(p)
                    if len(rest) >= self.SIZE:
                        out.append(Bloc(rest))
                        rest = []
        if rest:
            out.append(Bloc(rest))
        self.blocs = out
        self.tail = [p for p in self.tail if p[0] >= cut or p[0] % COARSE == 0]

    def feed(self, bars, oi_at, now_ms: int | None = None) -> int:
        """bars : bougies d'une heure FERMÉES, dans l'ordre ; oi_at(fin de l'heure) -> intérêt ouvert (pièces) ou None. Rend le nombre rangé."""
        n = 0
        with self.lock:
            fine_from = (now_ms - self.fine_days * DAY) if now_ms is not None else None
            for k in bars:
                if self.fed is not None and k.t <= self.fed:
                    continue
                if n & 63 == 63:
                    calme.souffle()                              # V72 : plusieurs années à rejouer : la page passe devant
                if fine_from is None or k.t >= fine_from or k.t % COARSE == 0:
                    self._push(self._photo(k.t, k.o))                # l'état au début de l'heure (toutes les 4 h avant la dernière année)
                oi = oi_at(k.t + H1)
                if oi is not None:
                    if self.oi_t is not None and k.t + H1 - self.oi_t > GAP:
                        self.eng.oi_last = None
                    self.oi_t = k.t + H1
                    if self.oi_first is None:
                        self.oi_first = k.t
                elif now_ms is not None and k.t + H1 > now_ms - LIVE_DAYS * DAY:
                    self.missing.add(k.t + H1)
                self.eng.step(oi, k.h, k.l, k.c, k.v, k.tb if k.tb > 0 else None, None)
                self.fed = k.t
                n += 1
            if now_ms is not None:
                self._drop(now_ms - self.days * DAY)
                if now_ms - self._thin_t > DAY:              # une fois par jour : les photos qui passent au-delà d'un an sont espacées
                    self._thin_t = now_ms
                    self._thin(now_ms - self.fine_days * DAY)
        return n

    def since(self):
        with self.lock:
            return self.blocs[0].t[0] if self.blocs else self.tail[0][0] if self.tail else None

    def query(self, t0: int, t1: int, lo: float, hi: float, cols: int = 300, rows: int = 250, price: float | None = None) -> dict:
        """Image temps x prix (lignes de prix régulières) : chaque colonne montre la dernière photo horaire (l'heure en cours : l'état
        actuel), longs et shorts additionnés. Valeurs codées sur 0-255 (puissance 0,85 jusqu'au 98,5e centile ; sous 5 % : rien).
        V47 : en DOLLARS (pièces x prix de la tranche) : sur plusieurs années, les périodes à bas prix ne paraissent plus surchargées."""
        cols = max(10, min(600, int(cols)))
        rows = max(10, min(400, int(rows)))
        if not (t1 > t0 and hi > lo > 0):
            return {"ready": False}
        with self.lock:
            if not self.blocs and not self.tail:
                return {"ready": False, "why": "carte en préparation"}
            blocs, tail = list(self.blocs), list(self.tail)          # jamais modifiés une fois rangés
            if price and self.fed is not None:
                tail.append(self._photo(self.fed + H1, price))
        when = [(t, b, j) for b in blocs if b.t[-1] >= t0 - COARSE - H1 and b.t[0] <= t1 for j, t in enumerate(b.t)] + [(p[0], None, p) for p in tail]
        when = when[max(0, _at_or_after(when, t0) - 1):_at_or_after(when, t1 + 1)]
        if price and self.fed is not None and (not when or when[-1][0] != self.fed + H1):
            when.append((self.fed + H1, None, tail[-1]))
        cur: list = [None, None]                                     # le bloc déplié en ce moment
        b_lo, b_hi = band_of(lo) - 1, band_of(hi) + 1

        def photo(k):
            """Les tranches visibles de la k-ième photo : [(tranche, taille sans g)] et g."""
            _, b, j = when[k]
            if b is None:
                return [x for d in (j[2], j[3]) for x in d.items() if b_lo <= x[0] <= b_hi], j[1]
            if cur[0] is not b:
                cur[:] = [b, b.matrix()]
            _, b0, x, c0, y, g = b.photo(j, cur[1])
            out = []
            for q0, q in ((b0, x), (c0, y)):
                i0, i1 = max(0, b_lo - q0), min(len(q), b_hi - q0 + 1)
                if i1 > i0:
                    out += zip(range(q0 + i0, q0 + i1), q[i0:i1])
            return out, g
        rowsz = (hi - lo) / rows
        dt = (t1 - t0) / cols
        fine_from = (self.fed or 0) - self.fine_days * DAY
        mat = [0.0] * (cols * rows)
        alloc: dict = {}

        def rows_of(b):
            r = alloc.get(b)
            if r is None:
                y1, y2 = (band_price(b) - lo) / rowsz, (band_price(b + 1) - lo) / rowsz
                r = []
                for j in range(max(0, math.floor(y1)), min(rows - 1, math.floor(y2)) + 1):
                    ov = min(j + 1, y2) - max(j, y1)
                    if ov > 0:
                        r.append((j, ov / (y2 - y1)))
                alloc[b] = r
            return r

        px_of: dict = {}                                                   # V47 : prix de chaque tranche (montants en dollars)
        p = -1
        for ci in range(cols):
            tc = t0 + (ci + 1) * dt
            while p + 1 < len(when) and when[p + 1][0] <= tc:
                p += 1
            if p < 0 or tc - when[p][0] > max(2 * H1 if when[p][0] >= fine_from else COARSE + H1, dt):
                continue
            cells, g = photo(p)
            for b, v in cells:
                if v > 0:
                    pb = px_of.get(b)
                    if pb is None:
                        pb = px_of[b] = band_price(b)
                    v *= g * pb                                    # V47 : en dollars, pas en pièces (sinon 2022, à 20 000 $, paraît 3 fois plus chargé)
                    for j, f in rows_of(b):
                        mat[j * cols + ci] += v * f
        base = {"ready": True, "usd": True, "t0": t0, "t1": t1, "cols": cols, "rows": rows, "lo": lo, "rowsz": rowsz,
                "since": when[0][0] if when else None, "oiSince": self.oi_first}
        nz = sorted(v for v in mat if v > 0)
        if not nz:
            return {**base, "empty": True, "ref": 0.0, "data": ""}
        ref = nz[min(len(nz) - 1, int(len(nz) * 0.985))] or nz[-1]
        buf = bytearray(cols * rows)
        for i, v in enumerate(mat):
            r = v / ref
            if r >= 0.05:
                buf[i] = max(1, min(255, int(255 * min(1.0, r) ** 0.85)))
        return {**base, "empty": False, "ref": ref, "data": base64.b64encode(bytes(buf)).decode("ascii")}


class LiqMapKeeper:
    """Tient la carte d'une paire à jour, en tâche de fond : la construit dès que l'historique est chargé, ajoute chaque heure fermée, la
    reconstruit quand des archives d'intérêt ouvert arrivent (de nouvelles heures anciennes deviennent connues).
    market() -> Market (store.h1, store.oi) ou None ; archive.points() -> {fin de période 5 min (ms): intérêt ouvert} ; archive.fetch()
    télécharge les jours manquants (rend le nombre de jours nouveaux)."""

    def __init__(self, symbol: str, market, archive=None, days: int = 180, now=time.time, deep=None):
        self.symbol, self.market, self.archive, self.days, self.now = symbol, market, archive, days, now
        self.deep = deep                                      # V33 : intérêt ouvert sur plusieurs années (bougies sous le graphique seulement)
        self.map: LiqMap | None = None
        self.stop_ev = threading.Event()
        self.thread = None
        self.state = {"state": "en attente de l'historique", "error": "", "builtAt": None, "archiveDays": 0}
        self._rebuild = True

    def _oi_at(self):
        m = self.market()
        live = dict(m.store.oi) if m is not None else {}
        arch = self.archive.points() if self.archive is not None else {}
        deep = self.deep.points() if self.deep is not None else {}          # V47 : une valeur par heure depuis décembre 2021

        def at(t_end):
            v = live.get(t_end - 300_000)                    # OI de l'adresse Binance : clé = ouverture de la bougie 5 min
            if v is None:
                v = arch.get(t_end)
                if v is None:
                    v = arch.get(t_end - 300_000)
                    if v is None:
                        v = deep.get(t_end)                  # clé : fin de l'heure (dernier relevé de l'heure)
            return v
        return at

    def _old_news(self, days) -> bool:
        """V47 : des jours d'intérêt ouvert arrivés plus anciens que les 27 derniers jours (déjà connus par l'adresse Binance) : il faut
        rejouer la carte. Un nouveau jour récent (le cas de chaque jour) ne demande pas de tout rejouer : quelques secondes d'économie."""
        lim = int(self.now() * 1000) - 27 * DAY
        return any(d < lim for d in days)

    def _bars(self, after=None):
        m = self.market()
        if m is None or not m.ready or not m.store.h1:
            return None
        now = int(self.now() * 1000)
        t0 = now - self.days * DAY
        return [k for k in list(m.store.h1) if k.t >= t0 and k.t + H1 <= now and (after is None or k.t > after)]

    def _wait_oi(self, bars):
        """V68 : Binance publie l'intérêt ouvert quelques minutes après la clôture. La dernière heure fermée l'attend (OI_LAG au plus) : rangée
        tout de suite, elle resterait sans nouvelles positions, et la carte ne bougeait plus que par ses niveaux éteints."""
        if not bars:
            return bars
        end, oi = bars[-1].t + H1, self.market().store.oi
        if oi and int(self.now() * 1000) - end < OI_LAG and not any(t in oi for t in range(end - 300_000, end + OI_LAG, 300_000)):
            return bars[:-1]                                  # (un relevé plus récent est déjà là : vrai trou, inutile d'attendre)
        return bars

    def _found_oi(self) -> bool:
        """V68 : l'intérêt ouvert d'une heure rangée sans lui est arrivé depuis (fin d'une panne) : il faut rejouer la carte."""
        mp, m = self.map, self.market()
        if mp is None or not mp.missing or m is None:
            return False
        old = int(self.now() * 1000) - LIVE_DAYS * DAY
        mp.missing = {t for t in mp.missing if t > old}
        return any(t - 300_000 in m.store.oi for t in mp.missing)

    def step(self) -> bool:
        """Un passage : construit, reconstruit ou complète la carte. Rend True si elle a changé."""
        if self._rebuild or self.map is None or self._found_oi():
            bars = self._wait_oi(self._bars())
            if not bars:
                return False
            mp, oi = LiqMap(self.days), self._oi_at()
            with calme.tour:                                     # V72 : un seul gros calcul de fond à la fois
                mp.feed(bars, oi, int(self.now() * 1000))
            self.map, self._rebuild = mp, False
            self.state.update(state="à jour", builtAt=int(self.now() * 1000))
            return True
        bars = self._bars(self.map.fed)
        if bars:
            bars = self._wait_oi(bars)
        if bars:
            self.map.feed(bars, self._oi_at(), int(self.now() * 1000))
            return True
        return False

    def fetch_archives(self) -> int:
        if self.archive is None:
            return 0
        try:
            n = self.archive.fetch(self.stop_ev)
            self.state["error"] = ""
        except Exception as e:                                # réseau : on réessaie plus tard
            self.state["error"] = f"{type(e).__name__}: {e}"[:160]
            return 0
        self.state["archiveDays"] = self.archive.days_count()
        if n and self._old_news(getattr(self.archive, "new_days", None) or [0]):
            self._rebuild = True
        return n

    def _loop(self):
        nxt_arch = 0.0
        while not self.stop_ev.wait(3.0 if self.map is None else 30.0):
            try:
                self.step()
                if time.monotonic() >= nxt_arch and self.map is not None:
                    self.fetch_archives()
                    nxt_arch = time.monotonic() + (600 if self.state["error"] else 3 * 3600)
                    self.step()
                    if self.deep is not None:                 # après la carte : l'intérêt ouvert des années précédentes, au calme
                        try:
                            self.deep.fetch(self.stop_ev)
                            self.state["deepDays"] = self.deep.days_count()
                            if self._old_news(getattr(self.deep, "new_days", None) or []):
                                self._rebuild = True          # V47 : la carte remonte aussi loin que l'intérêt ouvert archivé
                                self.step()
                        except Exception as e:
                            self.state["deepError"] = f"{type(e).__name__}: {e}"[:160]
            except Exception as e:                            # une erreur ici ne doit jamais arrêter le terminal
                self.state["error"] = f"{type(e).__name__}: {e}"[:160]

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name=f"carte-liquidations-{self.symbol}", daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def status(self) -> dict:
        mp = self.map
        return {**self.state, "since": mp.since() if mp else None, "oiSince": mp.oi_first if mp else None, "days": self.days}
