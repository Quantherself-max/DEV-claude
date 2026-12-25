"""Series VWAP (jour / semaine / mois / annee, avec ecart-type) et VWAP ancrees, alignees sur les bougies du graphique.
Calcul sur les bougies les plus fines en memoire (V70 : 1 h pour le passe lointain, 5 minutes sur les 70 derniers jours, celles du graphique en
1 et 3 minutes ; bougie en cours incluse) : une valeur par bougie du graphique, prise a la fin de cette bougie. A chaque remise a zero de la
periode, la page coupe la ligne (rangs « cuts »)."""
from __future__ import annotations
import math
from array import array
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone

from .atr import avg_price
from .periods import period_key  # noqa: F401  (tools/mesure_vwap.py s'en sert)

HOUR = 3_600_000
DAY = 86_400_000
KIND_MS = {"D": DAY, "W": 7 * DAY, "M": 28 * DAY, "Q": 90 * DAY, "Y": 365 * DAY}        # V72 : le trimestre
NAMES = {"D": "VWAP jour", "W": "VWAP semaine", "M": "VWAP mois", "Q": "VWAP trimestre", "Y": "VWAP année"}

# V72 : les étoiles d'une VWAP. Ce qui compte n'est pas son nom mais son ÂGE, le nombre de jours depuis son départ : le 5 janvier, celle de l'année
# n'a que cinq jours de volume. (âge en jours, importance de 0 à 1), mesuré sur le Bitcoin depuis 2012 et sur 31 cryptos depuis 2021 par
# tools/mesure_vwap.py (reports/vwap_ALL.json) : ce que change, pour les deux semaines suivantes, d'être au-dessus ou en dessous, rapporté au plus fort.
WEIGHT = ((1, 0.287), (3, 0.333), (7, 0.497), (14, 0.699), (30, 0.865), (45, 0.936), (60, 0.933), (90, 0.82), (120, 0.783), (180, 0.694), (270, 0.405), (365, 0.416), (545, 0.297), (730, 0.143))
THIRDS = (0.1, 1 / 3, 2 / 3)                            # une étoile, deux étoiles, trois étoiles


def weight(age: float) -> float:
    """Importance (0 à 1) d'une VWAP partie il y a `age` jours ; rien n'a été trouvé au-delà de deux ans."""
    if age <= WEIGHT[0][0]:
        return WEIGHT[0][1]
    for (a, x), (b, y) in zip(WEIGHT, WEIGHT[1:]):
        if age <= b:
            return x + (y - x) * math.log(age / a) / math.log(b / a)
    return 0.0


def stars_of(age: float) -> int:
    """Étoiles (0 à 3) : au moins 10 %, un tiers, deux tiers de l'importance la plus forte."""
    w = weight(age)
    return sum(w >= x for x in THIRDS)


def rank(anchor: int, now: int) -> dict:
    """Départ, âge en jours, étoiles et importance d'une VWAP."""
    age = max(0.0, (now - anchor) / DAY)
    return {"anchor": anchor, "age": round(age, 2), "stars": stars_of(age), "w": round(weight(age), 3)}


def auto_anchors(now_ms):
    """Ancrages automatiques : debut de l'annee et du mois precedents (comme les AVWAP « previous » du script Pine)."""
    d = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc)
    py = int(datetime(d.year - 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    m = d.year * 12 + d.month - 2
    pm = int(datetime(m // 12, m % 12 + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    return [("AVWAP année préc.", py), ("AVWAP mois préc.", pm)]


def swing_anchors(h1, now_ms):
    """Ancrages sur les extremes recents : plus bas / plus haut de l'annee et des 3 derniers mois (la ou les poids se sont
    inverses). Deux extremes a moins de 4 jours l'un de l'autre ne comptent qu'une fois."""
    out = []
    for days, lab in ((365, "1 an"), (90, "3 mois")):
        sub = [k for k in h1 if k.t >= now_ms - days * DAY]
        if len(sub) < 24 * 10:
            continue
        lo, hi = min(sub, key=lambda k: k.l), max(sub, key=lambda k: k.h)
        for name, k in ((f"AVWAP bas {lab}", lo), (f"AVWAP haut {lab}", hi)):
            if all(abs(k.t - a) > 4 * DAY for _, a in out):
                out.append((name, k.t - k.t % HOUR))
    return out


INNER = 1.0 / (24.0 * math.log(2.0))      # part de (haut - bas)² qui revient aux mouvements À L'INTÉRIEUR d'une bougie (marche au hasard)


class Tape:
    """V70 : volume, dollars et prix² x volume cumulés après chaque bougie, remis à zéro chaque jour UTC, avec le total des jours d'avant :
    n'importe quel VWAP (jour, semaine, mois, année, ancré) et son écart-type se lisent par différence, sans tout recompter à chaque passage.
    L'écart-type compte aussi les mouvements à l'intérieur de chaque bougie (INNER) : sans eux, les bandes du jour étaient environ 6 % trop
    étroites sur des bougies d'une heure (mesuré contre les bougies 1 minute de 200 jours ; 0,2 % avec eux)."""
    __slots__ = ("t", "end", "v", "pv", "p2", "day", "first", "V", "PV", "P2")

    def __init__(self):
        self.t, self.end = array("q"), array("q")                        # ouverture et fin de chaque bougie
        self.v, self.pv, self.p2 = array("d"), array("d"), array("d")    # cumuls depuis minuit
        self.day, self.first = [], []                                    # chaque jour : son numéro et sa première bougie
        self.V, self.PV, self.P2 = [], [], []                            # chaque jour : cumuls de tous les jours d'avant

    def add(self, candles, step: int) -> "Tape":
        """Bougies de `step` ms à la suite, dans l'ordre (la dernière peut être en cours)."""
        v, pv, p2 = (self.v[-1], self.pv[-1], self.p2[-1]) if self.t else (0.0, 0.0, 0.0)
        last = self.day[-1] if self.day else None
        for k in candles:
            d = k.t // DAY
            if d != last:
                self.day.append(d)
                self.first.append(len(self.t))
                for tot, x in ((self.V, v), (self.PV, pv), (self.P2, p2)):
                    tot.append(tot[-1] + x if tot else 0.0)
                v = pv = p2 = 0.0
                last = d
            p, r = avg_price(k), k.h - k.l
            v += k.v
            pv += p * k.v
            p2 += (p * p + INNER * r * r) * k.v
            self.t.append(k.t)
            self.end.append(k.t + step)
            self.v.append(v)
            self.pv.append(pv)
            self.p2.append(p2)
        return self

    def head(self, before: int) -> "Tape":
        """Copie des bougies ouvertes avant `before` (ms)."""
        n, o = bisect_left(self.t, before), Tape()
        q = bisect_left(self.first, n)
        for a in ("t", "end", "v", "pv", "p2"):
            setattr(o, a, getattr(self, a)[:n])
        for a in ("day", "first", "V", "PV", "P2"):
            setattr(o, a, getattr(self, a)[:q])
        return o


def _tape(candles, fine_from=None, fine_ms=300_000) -> Tape:
    """Bougies 1 h ; à partir de `fine_from`, bougies de `fine_ms`."""
    n = len(candles) if fine_from is None else next((i for i, k in enumerate(candles) if k.t >= fine_from), len(candles))
    return Tape().add(candles[:n], HOUR).add(candles[n:], fine_ms)


def _dev(v, pv, p2):
    vw = pv / v
    return vw, math.sqrt(max(p2 / v - vw * vw, 0.0))


def _ends(chart_times, tf_ms) -> list:
    """Fin de chaque bougie du graphique ; un mois finit où commence le suivant (28 à 31 jours), le dernier est en cours."""
    return [t + tf_ms for t in chart_times] if tf_ms < KIND_MS["M"] else list(chart_times[1:]) + [1 << 62]


def read(tape: Tape, chart_times, tf_ms, anchors, kinds=("D", "W", "M", "Q", "Y")) -> dict:
    """V70 : VWAP du jour, de la semaine, du mois, du trimestre (V72) et de l'année avec leur écart-type, et VWAP ancrés, une valeur par bougie du graphique, prise
    à la fin de cette bougie. {vwap:{K:[v|None]}, sd:{K:[...]}, cuts:{K:[i, ...]}, avwap:[{label, anchor, v:[...]}]}. `cuts` : rang des bougies où
    une nouvelle période commence, pour que la page y coupe le trait (avant, cette première bougie restait vide : pendant une bougie, jusqu'à
    4 heures en 4 h, la VWAP « du jour » affichée était encore celle de la veille)."""
    kinds = [k for k in kinds if KIND_MS[k] > tf_ms]                       # inutile si la periode <= une bougie
    n = len(chart_times)
    out_v, out_s, cuts = {k: [None] * n for k in kinds}, {k: [None] * n for k in kinds}, {k: [] for k in kinds}
    key, start, prev = dict.fromkeys(kinds), dict.fromkeys(kinds, 0), dict.fromkeys(kinds)
    V, PV, P2, v, pv, p2, first = tape.V, tape.PV, tape.P2, tape.v, tape.pv, tape.p2, tape.first
    ends, at, q = _ends(chart_times, tf_ms), [], -1                         # at : (derniere bougie terminee, son jour) pour chaque bougie du graphique
    for i, e in enumerate(ends):
        j = bisect_right(tape.end, e) - 1
        while j >= 0 and q + 1 < len(first) and first[q + 1] <= j:
            q += 1
            for k in kinds:
                x = period_key(k, tape.day[q] * DAY)
                if x != key[k]:
                    key[k], start[k] = x, q
        at.append((j, q))
        if j < 0:
            continue
        for k in kinds:
            if key[k] != prev[k]:
                if prev[k] is not None:
                    cuts[k].append(i)                                      # remise a zero : la page coupe la ligne ici
                prev[k] = key[k]
            a = start[k]
            w = V[q] - V[a] + v[j]
            if w > 0:
                out_v[k][i], out_s[k][i] = _dev(w, PV[q] - PV[a] + pv[j], P2[q] - P2[a] + p2[j])
    av = []
    for lab, a in anchors:
        vals = [x[0] if x else None for x in _from(tape, a, at, ends)]
        if any(x is not None for x in vals):
            av.append({"label": lab, "anchor": a, "v": vals})
    return {"vwap": out_v, "sd": out_s, "cuts": cuts, "avwap": av}


def _from(tape: Tape, anchor: int, at, ends) -> list:
    """(VWAP, écart-type) depuis l'ancre, pour chaque bougie du graphique ; None avant elle."""
    i0 = bisect_left(tape.t, anchor)
    out = [None] * len(at)
    if i0 >= len(tape.t):
        return out
    a = bisect_right(tape.first, i0) - 1
    b = (tape.v[i0 - 1], tape.pv[i0 - 1], tape.p2[i0 - 1]) if i0 > tape.first[a] else (0.0, 0.0, 0.0)     # ancre en cours de journée
    V, PV, P2, v, pv, p2 = tape.V, tape.PV, tape.P2, tape.v, tape.pv, tape.p2
    for i, (j, q) in enumerate(at):
        if j < i0 or ends[i] <= anchor:
            continue
        w = V[q] - V[a] + (v[j] - b[0])
        if w > 0:
            out[i] = _dev(w, PV[q] - PV[a] + (pv[j] - b[1]), P2[q] - P2[a] + (p2[j] - b[2]))
    return out


def series(h1, chart_times, tf_ms, anchors, kinds=("D", "W", "M", "Q", "Y"), fine_from=None, fine_ms=300_000):
    """h1 : bougies 1h triees (la derniere peut etre en cours) ; chart_times : ouvertures des bougies du graphique (ms) ;
    anchors : [(libelle, ms)]. V23 : chaque bougie compte a son prix moyen EXACT (volume en dollars / volume) quand la bourse le donne ;
    `fine_from` : a partir de cet instant les bougies sont de `fine_ms` (5 min) et non plus d'1 heure. V70 : voir Tape et read."""
    return read(_tape(h1, fine_from, fine_ms), chart_times, tf_ms, anchors, kinds)


# ---------- V61 : VWAP ancrés avec bandes (comme « Anchored VWAP with Bands » de TradingView) ----------
BAND_KEYS = ("D", "W", "pW", "M", "pM", "Q", "pQ", "Y", "pY", "ppY", "pppY")   # V63 : pppY, l'année d'il y a trois ans (2023 en 2026) ; V72 : D
KEY_VWAPS = BAND_KEYS[:9]                                # V72 : celles que « VWAP importants » compare


def band_anchors(now_ms):
    """Ancres des VWAP avec bandes, à l'instant now_ms (UTC) : jour, semaine (lundi 00 h), semaine passée, mois, mois passé, trimestre,
    trimestre passé, année, et les trois années d'avant (V63 : la troisième ajoutée). [(clé, nom, ms)]. Chaque VWAP part de son ancre et continue jusqu'à maintenant."""
    d = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc)
    day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
    w = day0 - d.weekday() * DAY
    ms = lambda y, m: int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)
    pm = d.year * 12 + d.month - 2
    q0 = (d.month - 1) // 3 * 3 + 1
    pq = d.year * 12 + q0 - 4
    return [("D", "Jour", day0), ("W", "Semaine", w), ("pW", "Semaine passée", w - 7 * DAY), ("M", "Mois", ms(d.year, d.month)), ("pM", "Mois passé", ms(pm // 12, pm % 12 + 1)),
            ("Q", "Trimestre", ms(d.year, q0)), ("pQ", "Trimestre passé", ms(pq // 12, pq % 12 + 1)),
            ("Y", str(d.year), ms(d.year, 1)), ("pY", str(d.year - 1), ms(d.year - 1, 1)), ("ppY", str(d.year - 2), ms(d.year - 2, 1)),
            ("pppY", str(d.year - 3), ms(d.year - 3, 1))]


def read_bands(tape: Tape, chart_times, tf_ms, anchors) -> list:
    """VWAP ancrés et leur écart-type pondéré par le volume (pour des bandes à ±k écarts-types), alignés sur les bougies du graphique
    comme read(). anchors : [(clé, nom, ms)]. Une ancre plus ancienne que la première bougie n'est pas calculée (rien d'inventé).
    Rend [{key, label, v:[...], sd:[...], anchor, age, stars, w}] ; V72 : âge en jours, étoiles et importance (rank)."""
    if not tape.t:
        return []
    now = tape.end[-1]
    ends = _ends(chart_times, tf_ms)
    at = [(j, bisect_right(tape.first, j) - 1) for j in (bisect_right(tape.end, e) - 1 for e in ends)]
    out = []
    for key, lab, a in anchors:
        if a >= tape.t[0] - HOUR:
            r = _from(tape, a, at, ends)
            if not any(r):
                continue
            out.append({"key": key, "label": lab, "v": [x[0] if x else None for x in r], "sd": [x[1] if x else None for x in r], **rank(a, now)})
    return out


def standing(tape: Tape, anchors, price: float, closes: dict) -> list:
    """V72 : où est le prix face à chaque VWAP, à cet instant : [{key, label, anchor, v, sd, age, stars, w, above, days}], les plus importantes
    d'abord. closes : {jour : clôture}. days : nombre de clôtures de journée d'affilée du même côté (0 : il vient de passer), None si la VWAP est née aujourd'hui."""
    out = []
    if not tape.t or not price:
        return out
    now, last = tape.end[-1], len(tape.t) - 1
    today = len(tape.day) - 1
    for key, lab, a in anchors:
        if a < tape.t[0] - HOUR:
            continue
        i0 = bisect_left(tape.t, a)
        if i0 > last:
            continue
        s = bisect_right(tape.first, i0) - 1                               # les ancres sont à minuit : i0 est la première bougie de sa journée
        x = _from(tape, a, [(last, today)], [now])[0]
        if x is None:
            continue
        above, days = price > x[0], None
        if tape.day[s] < tape.day[today]:
            days = 0
            for q in range(today - 1, s - 1, -1):                          # clôtures de journée, de la dernière à la première
                c = closes.get(tape.day[q])
                v = tape.V[q + 1] - tape.V[s]
                if c is None or v <= 0 or (c > (tape.PV[q + 1] - tape.PV[s]) / v) != above:
                    break
                days += 1
        out.append({"key": key, "label": lab, "v": x[0], "sd": x[1], "above": above, "days": days, **rank(a, now)})
    out.sort(key=lambda r: -r["w"])
    return out


def bands(h1, chart_times, tf_ms, anchors, fine_from=None, fine_ms=300_000):
    """read_bands à partir d'une liste de bougies (mêmes règles que series)."""
    return read_bands(_tape(h1, fine_from, fine_ms), chart_times, tf_ms, anchors)
