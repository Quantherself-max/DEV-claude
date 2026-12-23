"""Volume échangé à chaque prix, JOUR PAR JOUR (V70) : la brique des profils de volume longs (trimestre, année, tout l'historique).

Un jour = un histogramme sur la grille logarithmique du terminal (engine/vp.py : une case tous les 0,03 %, soit 14 $ quand le bitcoin vaut
47 000 $), construit avec ses bougies d'UNE MINUTE (1 440 par jour) : le volume de chaque minute suit le trajet probable du prix dans la minute
(ouverture, extrêmes, clôture), comme les profils de séance. Une minute couvre d'habitude 2 ou 3 cases : l'erreur est minuscule, alors que les
bougies d'une heure utilisées jusqu'à la V69 étalaient leur volume sur 30 cases et plus.

Rangement compact : la part de chaque case tient sur un octet (0 à 255, la plus grosse case du jour vaut 255) et le volume total du jour est
gardé exact à côté. Seize ans de bitcoin tiennent ainsi dans environ un mégaoctet (voir data/longhist.py et tools/build_history_pack.py).

Compter le volume sur plusieurs années : en BTC, une même somme d'argent compte 100 fois plus quand le bitcoin vaut 500 $ que quand il en vaut
50 000 ; en dollars, tout ce qui précède 2020 disparaît, parce que les bourses étaient minuscules. D'où l'« activité relative » : le volume de
chaque jour est divisé par le volume quotidien moyen de l'année qui l'entoure, sur la même bourse. Un jour deux fois plus actif que
d'habitude compte double, qu'il soit de 2012 ou de 2026. Module PUR (aucun accès réseau ni disque)."""
from __future__ import annotations
import math

from array import array

from . import vp
from .footprint import Footprint
from .sessionvp import levels_of, nice_step, nodes, shape, value_area
from .vp import VP_GRID

DAY = 86_400_000
STEP, BASE = VP_GRID.step, VP_GRID.base
FULL = 255                 # part de la plus grosse case du jour
MODES = ("rel", "usd", "coin")          # activité relative, dollars, nombre de pièces


def edge(i: float) -> float:
    """Bord bas de la case i de la grille (bord haut : edge(i + 1))."""
    return math.exp((i + BASE) * STEP)


class Day:
    """Histogramme d'un jour : numéro du jour (depuis 1970), première case, parts sur un octet, part des acheteurs (0 à 100) ou None, volume.
    x : fait avec CHAQUE transaction de la journée (sinon avec ses bougies d'une minute)."""
    __slots__ = ("d", "lo", "q", "b", "v", "s", "x")

    def __init__(self, d: int, lo: int, q: bytes, b, v: float, x: bool = False):
        self.d, self.lo, self.q, self.b, self.v, self.x = d, lo, q, b, v, x
        self.s = sum(q)

    def cells(self):
        """(case, volume, volume acheteur) de chaque case échangée."""
        k = self.v / self.s if self.s else 0.0
        for j, x in enumerate(self.q):
            if x:
                yield self.lo + j, x * k, x * k * (self.b[j] / 100.0 if self.b is not None else 0.5)

    def add_profile(self, p) -> float:
        """Ajoute le jour à un engine.vp.Profile (même grille). Renvoie le volume."""
        bins = p.bins
        for i, v, _ in self.cells():
            bins[i] = bins.get(i, 0.0) + v
        a, b = self.lo, self.lo + len(self.q) - 1
        p.lo, p.hi = a if p.lo is None else min(p.lo, a), b if p.hi is None else max(p.hi, b)
        p.version += 1
        return self.v

    def add_rows(self, k0: int, n: int, step: float, vol, buy) -> float:
        """Ajoute le jour aux lignes [k0, k0 + n[ d'un pas `step` en dollars ; une case à cheval sur deux lignes est partagée au prorata."""
        for i, v, y in self.cells():
            a, b = edge(i), edge(i + 1)
            j0, j1 = math.floor(a / step + 1e-9) - k0, math.floor(b / step - 1e-9) - k0
            if j1 <= j0:
                j = 0 if j0 < 0 else n - 1 if j0 > n - 1 else j0
                vol[j] += v
                buy[j] += y
                continue
            for r in range(j0, j1 + 1):
                f = max(0.0, min(b, (k0 + r + 1) * step) - max(a, (k0 + r) * step)) / (b - a)
                j = 0 if r < 0 else n - 1 if r > n - 1 else r
                vol[j] += v * f
                buy[j] += y * f
        return self.v

    def moments(self):
        """(volume, somme prix x volume, somme prix² x volume) : écart-type du VWAP d'une période."""
        v = pv = p2v = 0.0
        for i, x, _ in self.cells():
            p = edge(i + 0.5)
            v += x
            pv += p * x
            p2v += p * p * x
        return v, pv, p2v


def spread(rows):
    """rows : (ouverture, plus haut, plus bas, clôture, volume, volume acheteur) de bougies fines (ou de transactions : quatre fois le même prix).
    Renvoie (première case, volumes, volumes acheteurs), ou None s'il n'y a aucun volume."""
    rows = [r for r in rows if r[4] > 0]
    if not rows:
        return None
    i0 = VP_GRID.idx(min(r[2] for r in rows))
    n = VP_GRID.idx(max(r[1] for r in rows)) - i0 + 1
    top = n - 1
    E = [edge(i0 + j) for j in range(n + 1)]
    vol, buy = [0.0] * n, [0.0] * n
    log, floor, off = math.log, math.floor, BASE + i0
    for o, h, l, c, v, tb in rows:
        if h == l:                                                   # un seul prix dans la minute
            j = floor(log(c) / STEP) - off
            j = 0 if j < 0 else top if j > top else j
            vol[j] += v
            buy[j] += tb
            continue
        path = (o, l, h, c) if c >= o else (o, h, l, c)
        total = abs(path[1] - o) + (h - l) + abs(c - path[2])
        a = o
        for b in path[1:]:
            if b != a:
                x, y = (a, b) if a < b else (b, a)
                w = (y - x) / total
                j, j1 = floor(log(x) / STEP) - off, floor(log(y) / STEP) - off
                j = 0 if j < 0 else top if j > top else j
                j1 = j if j1 < j else top if j1 > top else j1
                if j == j1:
                    vol[j] += v * w
                    buy[j] += tb * w
                else:                                                # à cheval sur plusieurs cases : au prorata du prix parcouru dans chacune
                    k = w / (y - x)
                    f = max(0.0, E[j + 1] - x) * k
                    vol[j] += v * f
                    buy[j] += tb * f
                    for m in range(j + 1, j1):
                        f = (E[m + 1] - E[m]) * k
                        vol[m] += v * f
                        buy[m] += tb * f
                    f = max(0.0, y - E[j1]) * k
                    vol[j1] += v * f
                    buy[j1] += tb * f
            a = b
    return i0, vol, buy


def pack_day(d: int, spreaded, sides: bool = True):
    """Jour compact à partir de spread() ; None s'il n'y a rien. `sides` : garder la part des acheteurs."""
    if spreaded is None:
        return None
    i0, vol, buy = spreaded
    m = max(vol)
    if m <= 0:
        return None
    q = bytes(int(v / m * FULL + 0.5) for v in vol)
    a, b = 0, len(q)
    while a < b and not q[a]:
        a += 1
    while b > a and not q[b - 1]:
        b -= 1
    side = bytes(max(0, min(100, int(y / v * 100 + 0.5))) if v > 0 else 50 for v, y in zip(vol[a:b], buy[a:b])) if sides and sum(buy) > 0 else None
    return Day(d, i0 + a, q[a:b], side, sum(vol))


class Exact:
    """Journée connue à la transaction près : achats et ventes agressifs à CHAQUE pas de prix de l'empreinte (engine/footprint.py), sur deux octets
    (la plus grosse case vaut 65 535). Donne les mêmes profils que les transactions elles-mêmes, en dollars comme en pourcentage, pour quelques
    Ko au lieu de deux Mo : c'est ce qui reste d'une journée quand ses transactions quittent la mémoire."""
    __slots__ = ("d", "step", "tick", "i0", "buy", "sell", "v")
    x, s = True, True

    def __init__(self, d: int, step: float, tick: float, i0: int, buy, sell, v: float):
        self.d, self.step, self.tick, self.i0, self.buy, self.sell, self.v = d, step, tick, i0, buy, sell, v

    def footprint(self) -> Footprint:
        """La journée sous la forme d'une empreinte d'une seule tranche : mêmes calculs, au même endroit du code."""
        f, k = Footprint(self.step, self.tick), self.v / ((sum(self.buy) + sum(self.sell)) or 1)
        f.put(self.d * DAY, self.i0, [x * k for x in self.buy], [x * k for x in self.sell])
        return f

    def add_profile(self, p) -> float:
        return self.footprint().add_profile(self.d * DAY, self.d * DAY + 1, p)

    def add_rows(self, k0: int, n: int, step: float, vol, buy) -> float:
        return self.footprint().add_rows(self.d * DAY, self.d * DAY + 1, k0, n, step, vol, buy)

    def moments(self):
        return self.footprint().moments(self.d * DAY, self.d * DAY + 1)

    def day(self) -> Day | None:
        """Le même jour au format compact (grille de 0,03 %, un octet par case), pour les longues sommes."""
        x = pack_day(self.d, self.footprint().grid(self.d * DAY, self.d * DAY + 1))
        if x is not None:
            x.x, x.v = True, self.v
        return x


def exact_day(d: int, fp) -> Exact | None:
    """Jour d fait avec toutes ses transactions (engine/footprint.Footprint), None si l'empreinte n'a pas la journée entière."""
    r = fp.steps(d * DAY, (d + 1) * DAY) if fp.complete(d * DAY, (d + 1) * DAY) else None
    if r is None:
        return None
    i0, buy, sell = r
    k = 65535.0 / max(max(buy), max(sell))
    return Exact(d, fp.step, fp.tick, i0, array("H", [int(x * k + 0.5) for x in buy]), array("H", [int(x * k + 0.5) for x in sell]), sum(buy) + sum(sell))


class Sum:
    """Somme d'histogrammes : volumes par case fine, volumes acheteurs et volumes dont le sens est connu (avant 2020, il ne l'est pas)."""

    def __init__(self, i0: int, n: int):
        self.i0, self.vol, self.buy, self.known = i0, [0.0] * n, [0.0] * n, [0.0] * n
        self.total = self.exact = 0.0                                # exact : part de `total` faite de jours connus à la transaction près
        self.days = 0

    def copy(self) -> "Sum":
        s = Sum.__new__(Sum)
        s.i0, s.vol, s.buy, s.known, s.total, s.days = self.i0, list(self.vol), list(self.buy), list(self.known), self.total, self.days
        s.exact = self.exact
        return s

    def freeze(self) -> "Sum":
        """Même somme, rangée serrée (8 octets par case au lieu de 32) pour être gardée en mémoire ; copy() la rend modifiable."""
        self.vol, self.buy, self.known = array("d", self.vol), array("d", self.buy), array("d", self.known)
        return self

    def room(self, lo: int, hi: int) -> None:
        """Agrandit la somme pour contenir les cases lo à hi comprises."""
        if lo < self.i0:
            add = [0.0] * (self.i0 - lo)
            self.vol, self.buy, self.known, self.i0 = add + self.vol, add + self.buy, add + self.known, lo
        end = self.i0 + len(self.vol)
        if hi >= end:
            add = [0.0] * (hi - end + 1)
            self.vol, self.buy, self.known = self.vol + add, self.buy + add, self.known + add

    def add(self, day: Day, weight: float | None = None) -> None:
        """Ajoute un jour. `weight` : ce que pèse le jour entier (par défaut son volume en pièces)."""
        w = day.v if weight is None else weight
        if w <= 0 or not day.s:
            return
        k, j, vol = w / day.s, day.lo - self.i0, self.vol
        if day.b is None:
            for x in day.q:
                if x:
                    vol[j] += x * k
                j += 1
        else:
            buy, known, kb = self.buy, self.known, k / 100.0
            for x, s in zip(day.q, day.b):
                if x:
                    y = x * k
                    vol[j] += y
                    known[j] += y
                    buy[j] += x * s * kb
                j += 1
        self.total += w
        self.exact += w if day.x else 0.0
        self.days += 1


def total(days, weight=None) -> Sum | None:
    """Somme d'une liste de jours ; `weight(jour)` : poids de chaque jour (None : son volume en pièces)."""
    days = [x for x in days if x is not None and x.s]
    if not days:
        return None
    lo = min(x.lo for x in days)
    s = Sum(lo, max(x.lo + len(x.q) for x in days) - lo)
    for x in days:
        s.add(x, None if weight is None else weight(x))
    return s


def of_profile(p) -> Sum:
    """Un engine.vp.Profile (même grille) sous la forme d'une somme, sans le sens des transactions."""
    s = Sum(p.lo, p.hi - p.lo + 1)
    for i, v in p.bins.items():
        s.vol[i - p.lo] = v
    s.total = sum(s.vol)
    return s


def linear_rows(s: Sum, step: float, by_price: bool = False):
    """Lignes de hauteur égale en dollars. `by_price` : chaque case est comptée en dollars (volume x prix). Renvoie (k0, vol, buy, known)."""
    n = len(s.vol)
    a = next((j for j in range(n) if s.vol[j] > 0), 0)
    b = next((j for j in range(n - 1, -1, -1) if s.vol[j] > 0), n - 1)
    k0 = math.floor(edge(s.i0 + a) / step + 1e-9)
    m = math.floor(edge(s.i0 + b + 1) / step - 1e-9) - k0 + 1
    vol, buy, known = [0.0] * m, [0.0] * m, [0.0] * m
    x = edge(s.i0 + a)
    for j in range(a, b + 1):
        y, v = edge(s.i0 + j + 1), s.vol[j]
        if v > 0:
            g = (x + y) / 2 if by_price else 1.0
            r0, r1 = math.floor(x / step + 1e-9) - k0, min(m - 1, math.floor(y / step - 1e-9) - k0)
            for r in range(max(0, r0), max(r0, r1) + 1):
                f = 1.0 if r1 <= r0 else max(0.0, min(y, (k0 + r + 1) * step) - max(x, (k0 + r) * step)) / (y - x)
                vol[r] += v * f * g
                if s.known[j]:
                    buy[r] += s.buy[j] * f * g
                    known[r] += s.known[j] * f * g
        x = y
    return k0, vol, buy, known


def log_rows(s: Sum, g: int):
    """Lignes de hauteur égale en pourcentage (g cases fines chacune), alignées sur la grille. Renvoie (première case, vol, buy, known)."""
    b0 = s.i0 - s.i0 % g
    m = (s.i0 + len(s.vol) - 1 - b0) // g + 1
    vol, buy, known = [0.0] * m, [0.0] * m, [0.0] * m
    for j, v in enumerate(s.vol):
        if v:
            r = (s.i0 + j - b0) // g
            vol[r] += v
            buy[r] += s.buy[j]
            known[r] += s.known[j]
    return b0, vol, buy, known


def out_rows(lows, vol, buy, known):
    """Lignes envoyées au graphique : [prix bas, volume, volume acheteur ou None]. Quand le sens n'est connu que pour une partie du volume de la
    ligne (années d'avant 2020), la part des acheteurs connue est appliquée à toute la ligne ; sous un quart du volume, elle n'est pas montrée."""
    return [[lo, v, (b / k * v if k > 0.25 * v and k > 0 else None)] for lo, v, b, k in zip(lows, vol, buy, known)]


def profile(s: Sum, target_rows: int, by_price: bool = False):
    """Profil d'une somme de jours, dans le format des profils de séance (engine/sessionvp.build) : lignes en dollars, POC, zone de valeur,
    nœuds de volume, forme, delta."""
    if s is None or s.total <= 0:
        return None
    lo, hi = span(s)
    step = nice_step(max(hi - lo, 1e-9) / max(4, target_rows))
    k0, vol, buy, known = linear_rows(s, step, by_price)
    tot = sum(vol)
    poc = max(range(len(vol)), key=vol.__getitem__)
    up, dn = value_area(vol, poc)
    hvn, lvn = nodes(vol, k0, step, poc)
    has = sum(known) > 0.25 * tot
    share = sum(buy) / sum(known) if has else None
    return {"step": step, "rows": out_rows([round((k0 + j) * step, 10) for j in range(len(vol))], vol, buy, known), "poc": (k0 + poc + 0.5) * step,
            "vah": (k0 + up + 1) * step, "val": (k0 + dn) * step, "high": hi, "low": lo, "volume": tot, "buyShare": share,
            "delta": (2 * share - 1) * tot if has else None, "marks": [], "hvn": hvn, "lvn": lvn, "shape": shape(vol, poc), "days": s.days}


def window_profile(s: Sum, rows_cap: int = 100, hvn_n: int = 2, bars: int | None = None):
    """Même somme dans le format des profils choisis (engine/vpx.build), avec les mêmes lignes en dollars. Sert aux fenêtres qui commencent avant les
    bougies d'une heure gardées en mémoire. `bars` : nombre de bougies dont dépend le nombre de lignes (par défaut une par heure)."""
    if s is None or s.total <= 0:
        return None
    bars = bars or s.days * 24
    r = profile(s, min(vp.auto_rows(bars), rows_cap))
    return {**levels_of(r, hvn_n), "rows": [[x[0], x[0] + r["step"], x[1]] for x in r["rows"]], "step": r["step"], "bars": bars, "volume": r["volume"],
            "exact": round(s.exact / s.total, 4)}


def span(s: Sum):
    """(plus bas, plus haut) des cases qui portent du volume."""
    a = next(j for j, v in enumerate(s.vol) if v > 0)
    b = next(j for j in range(len(s.vol) - 1, -1, -1) if s.vol[j] > 0)
    return edge(s.i0 + a), edge(s.i0 + b + 1)


# ---------- profil de tout l'historique : niveaux lus sur la densité par pourcentage, les mêmes que l'échelle des prix soit normale ou log ----------
LEVEL_G = 33               # lignes de 1 % pour chercher le POC et les nœuds
PEAK_W = 6                 # un pic doit dominer ses voisins à plus et moins 6 %


def density_levels(s: Sum, top: int = 12):
    """Niveaux d'une très longue période, lus sur des lignes de 1 % : POC (ligne la plus échangée), zone de valeur (70 % de l'argent), pics de
    volume (HVN) et creux entre deux pics (LVN), du plus au moins marqué. La densité par pourcentage est la même que celle des dollars par
    dollar : ces niveaux ne changent donc pas quand on passe l'échelle des prix en logarithmique."""
    b0, vol, _, _ = log_rows(s, LEVEL_G)
    n = len(vol)
    sm = [(vol[max(0, i - 1)] + 2 * vol[i] + vol[min(n - 1, i + 1)]) / 4 for i in range(n)]
    lo = lambda i: edge(b0 + i * LEVEL_G)
    poc = max(range(n), key=sm.__getitem__)
    money = [v * lo(i + 0.5) for i, v in enumerate(vol)]             # 70 % de l'argent (et non des pièces) autour du POC
    up, dn = value_area(money, poc)
    peaks = [i for i in range(n) if sm[i] >= 0.12 * sm[poc] and sm[i] == max(sm[max(0, i - PEAK_W):i + PEAK_W + 1])]
    peaks = [i for j, i in enumerate(peaks) if not j or i - peaks[j - 1] > 1]
    tot = sum(sm) or 1.0
    hv, lv = [], []
    for i in peaks:
        a = b = i
        while a > 0 and sm[a - 1] >= 0.8 * sm[i] and i - a < PEAK_W:
            a -= 1
        while b < n - 1 and sm[b + 1] >= 0.8 * sm[i] and b - i < PEAK_W:
            b += 1
        hv.append((sm[i], [lo(a), lo(b + 1), sum(sm[a:b + 1]) / tot, lo(i + 0.5)]))
    for x, y in zip(peaks, peaks[1:]):
        m = min(range(x + 1, y), key=sm.__getitem__, default=None)
        if m is not None and sm[m] < 0.45 * min(sm[x], sm[y]):       # creux net : zone que le prix a traversée vite
            a = b = m
            while a - 1 > x and sm[a - 1] <= 1.25 * sm[m]:
                a -= 1
            while b + 1 < y and sm[b + 1] <= 1.25 * sm[m]:
                b += 1
            lv.append((sm[m] / min(sm[x], sm[y]), [lo(a), lo(b + 1), sum(sm[a:b + 1]) / tot, lo(m + 0.5)]))
    hv.sort(key=lambda x: -x[0])
    lv.sort(key=lambda x: x[0])
    return {"poc": lo(poc + 0.5), "pocZone": [lo(poc), lo(poc + 1)], "vah": lo(up + 1), "val": lo(dn), "hvn": sorted(x[1] for x in hv[:top]), "lvn": sorted(x[1] for x in lv[:top])}


def long_profile(s: Sum, rows: int, log: bool = False):
    """Profil de tout l'historique. log=False : lignes égales en dollars (comptées en dollars) ; log=True : lignes égales en pourcentage.
    Les barres ont la même forme dans les deux cas, et les niveaux (POC, zone de valeur, nœuds) sont identiques."""
    if s is None or s.total <= 0:
        return None
    lo, hi = span(s)
    out = {"high": hi, "low": lo, "days": s.days, "marks": [], "shape": None}
    if log:
        g = LEVEL_G                                                  # lignes de 1 % ; le graphique les regroupe quand il est dézoomé
        b0, vol, buy, known = log_rows(s, g)
        out.update(step=None, ratio=math.exp(g * STEP), rows=out_rows([edge(b0 + j * g) for j in range(len(vol))], vol, buy, known))
    else:
        step = nice_step((hi - lo) / rows)
        k0, vol, buy, known = linear_rows(s, step, True)
        out.update(step=step, ratio=None, rows=out_rows([round((k0 + j) * step, 10) for j in range(len(vol))], vol, buy, known))
    tot, kn = sum(vol), sum(known)
    share = sum(buy) / kn if kn > 0.25 * tot else None
    out.update(volume=tot, buyShare=share, delta=(2 * share - 1) * tot if share is not None else None, **density_levels(s))
    return out
