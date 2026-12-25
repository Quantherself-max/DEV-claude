"""V72 · « Qui est piégé ? » : les positions à levier du dernier mois, à quel prix elles perdent, à quel prix elles sont fermées de force.

Ce qui est su, ce qui est déduit :
  - chaque contrat a UN acheteur et UN vendeur. Quand l'intérêt ouvert monte de 100 pièces dans l'heure, 100 pièces d'acheteurs et 100 de
    vendeurs viennent d'entrer, au prix de cette heure. Le prix d'entrée moyen du mois et la part de chaque côté en perte à n'importe quel prix
    se calculent donc directement (les échanges de positions entre deux personnes, eux, ne se voient pas : c'est une estimation) ;
  - la majorité vient de la part des comptes acheteurs publiée par Binance, comparée à SA propre moyenne d'un mois : sur le Bitcoin il y a
    presque toujours plus de comptes acheteurs que de vendeurs, le chiffre brut ne dit donc rien ;
  - les fermetures forcées (liquidations) sont calées sur les VRAIES liquidations publiées par Binance : contrats garantis en pièces de BTC, ETH
    et SOL, du 25 juin 2023 au 14 octobre 2024 (192 000 liquidations datées à la milliseconde), et total quotidien des contrats USDT en 2023.
    Part des positions fermées de force quand le prix va de x % contre elles : environ 0,2 % pour 3 %, 0,4 % pour 5 %, 1 % pour 10 %. Les
    contrats en pièces donnent plus (0,8 % pour 5 %), les contrats USDT moins (0,25 %, mais Binance n'y publie qu'une liquidation par seconde
    au plus) : on retient le milieu. C'est un ordre de grandeur, à un facteur deux près. L'ancien calcul (toute position finit liquidée)
    annonçait 6 à 15 fois trop ;
  - où elles tombent : moitié la courbe ci-dessus, moitié les prix de liquidation des positions prises, par levier. Jugé sur une crypto absente
    du réglage, ce mélange suit mieux les vraies liquidations que l'ancien moteur (corrélation 0,77 contre 0,64 à 24 heures).

Ce que ça annonce pour le prix : tools/mesure_piege.py, reports/piege_ALL.json."""
from __future__ import annotations

import math
import threading
from array import array
from bisect import bisect_left, bisect_right

HOUR = 3_600_000
MONTH = 720                                       # heures : « les positions du mois »
RANK_H = 180 * 24                                 # le levier ajouté est comparé à ses 180 derniers jours
WARM_H = MONTH + RANK_H                           # historique utile
GAP_H = 6                                         # au-delà de 6 heures sans relevé, on ne compare plus deux relevés (la hausse n'aurait pas de prix)
MMR = 0.004                                       # marge de maintenance de Binance sur les petites positions
# part des positions prises qui finit fermée de force, par levier : proportions réglées sur les vraies liquidations, total mis à la même échelle
# que la courbe ci-dessous sur 31 cryptos (en moyenne 0,8 % de l'intérêt ouvert à moins de 10 % du prix)
PARTS = ((50, 0.007), (25, 0.014), (10, 0.0225), (5, 0.0125), (3, 0.073))
CURVE = (0.1585, 1.2)                             # part de l'intérêt ouvert fermée de force pour un mouvement m : 0,1585 × m^1,2 (1 % pour 10 %)
LOSS = 0.70                                       # un côté est « en perte » quand au moins 70 % de ses positions du mois perdent
CROWD = 0.10                                      # une foule compte quand le rapport acheteurs / vendeurs s'écarte de 10 % de sa moyenne du mois
SPAN = 0.15                                       # la carte des prix va de −15 % à +15 %
STEP = 0.005
TIERS = (25, 10, 5)                               # leviers montrés sur la carte
MAP_REAL = 0.1                                    # carte des liquidations du graphique : elle suppose que toute position finit liquidée, dix fois trop
FRESH = 900_000                                   # un relevé de l'intérêt ouvert peut arriver en retard : on relit tout au moins tous les quarts d'heure
NAN = float("nan")


def liq_price(entry: float, side: int, lev: float) -> float:
    """Prix où une position est fermée de force (marge isolée) ; side : 1 acheteur, -1 vendeur."""
    return entry * (1.0 - side * (1.0 / lev - MMR))


def forced_share(m: float) -> float:
    """Part de l'intérêt ouvert fermée de force quand le prix va de m (0,05 = 5 %) contre un côté."""
    return CURVE[0] * m ** CURVE[1] if m > 0 else 0.0


class Positions:
    """Positions d'une paire, heure par heure. bars : bougies d'une heure FERMÉES dans l'ordre [(ouverture en ms, haut, bas, clôture)] ;
    oi_at(fin de l'heure en ms) -> intérêt ouvert en pièces, ou None."""

    def __init__(self, bars, oi_at):
        self.t, self.h, self.l, self.c, self.px, self.oi, self.add, self.keep = (array("d") for _ in range(8))
        self.sa, self.sp = array("d", [0.0]), array("d", [0.0])         # sommes cumulées : positions prises, positions × prix
        last = age = None
        g = 1.0
        for t, h, l, c in bars:
            v = oi_at(int(t) + HOUR)
            v = float(v) if v is not None and v > 0 else NAN
            p, a = (h + l + c) / 3.0, 0.0
            if v == v:
                if last is not None and age < GAP_H:
                    a = max(0.0, v - last)
                    g *= min(1.0, v / last)
                last, age = v, 0
            elif age is not None:
                age += 1
            for arr, x in ((self.t, float(t) + HOUR), (self.h, h), (self.l, l), (self.c, c), (self.px, p), (self.oi, v), (self.add, a), (self.keep, g)):
                arr.append(x)
            self.sa.append(self.sa[-1] + a)
            self.sp.append(self.sp[-1] + a * p)
        self._sorted = None

    def __len__(self):
        return len(self.t)

    # ---------- prix d'entrée ----------
    def entry(self, i: int | None = None, hours: int = MONTH):
        """Prix d'entrée moyen des positions prises pendant les `hours` heures qui finissent à la bougie i (la dernière par défaut)."""
        i = len(self) - 1 if i is None else i
        a = max(0, i + 1 - hours)
        n = self.sa[i + 1] - self.sa[a]
        return (self.sp[i + 1] - self.sp[a]) / n if n > 0 else None

    def losing_at(self, i: int, price: float, hours: int = MONTH):
        """Part des acheteurs entrés pendant les `hours` heures finissant en i qui perdent à ce prix (celle des vendeurs : le reste)."""
        a, n, s = max(0, i + 1 - hours), 0.0, 0.0
        for q, p in zip(self.add[a:i + 1], self.px[a:i + 1]):
            n += q
            if p > price:
                s += q
        return s / n if n > 0 else None

    def _table(self):
        """Positions du mois rangées par prix d'entrée, avec leur cumul (calculé une fois)."""
        if self._sorted is None:
            a = max(0, len(self) - MONTH)
            rows = sorted((p, q) for p, q in zip(self.px[a:], self.add[a:]) if q > 0)
            P, S, s = array("d"), array("d", [0.0]), 0.0
            for p, q in rows:
                s += q
                P.append(p)
                S.append(s)
            self._sorted = P, S
        return self._sorted

    def losing(self, price: float):
        """Part des acheteurs du mois qui perdent à ce prix."""
        P, S = self._table()
        return 1.0 - S[bisect_right(P, price)] / S[-1] if S[-1] > 0 else None

    def price_of(self, share: float):
        """Prix sous lequel au moins `share` des acheteurs du mois perdent (0,5 : le prix d'entrée médian)."""
        P, S = self._table()
        if not P or S[-1] <= 0:
            return None
        return P[min(len(P) - 1, max(0, bisect_left(S, (1.0 - share) * S[-1]) - 1))]

    # ---------- levier ----------
    def lever(self, i: int, days: int = 7):
        """Variation de l'intérêt ouvert sur `days` jours, à la bougie i (relevé de l'heure, ou des 6 heures d'avant)."""
        def near(k):
            for j in range(k, max(-1, k - GAP_H), -1):
                if j >= 0 and self.oi[j] == self.oi[j]:
                    return self.oi[j]
            return None
        if i - 24 * days < 0:
            return None
        a, b = near(i), near(i - 24 * days)
        return a / b - 1.0 if a and b else None

    def lever_rank(self, days: int = 7, i: int | None = None):
        """(levier ajouté en `days` jours, part des 180 derniers jours où il était plus bas, None si l'historique est trop court)."""
        n = len(self) - 1 if i is None else i
        now = self.lever(n, days) if n >= 0 else None
        if now is None:
            return None, None
        old = [x for x in (self.lever(i, days) for i in range(n - 4, max(24 * days, n - RANK_H) - 1, -4)) if x is not None]
        return now, (sum(1 for x in old if x < now) / len(old) if len(old) >= 180 else None)

    def last_oi(self):
        for v in reversed(self.oi):
            if v == v:
                return v
        return None

    # ---------- fermetures forcées ----------
    def levels(self) -> dict:
        """Prix de liquidation encore en place, par côté : {1: [(prix, pièces fermées)], -1: […]}. Un niveau disparaît quand le prix le touche ;
        une baisse de l'intérêt ouvert réduit toutes les positions à proportion."""
        n = len(self)
        out = {1: [], -1: []}
        lo, hi = math.inf, 0.0
        g = self.keep[-1] if n else 1.0
        for i in range(n - 1, -1, -1):                                  # en remontant : le plus bas et le plus haut vus depuis l'entrée
            lo, hi, a = min(lo, self.l[i]), max(hi, self.h[i]), self.add[i]
            if a <= 0:
                continue
            q = a * g / self.keep[i]
            if q <= 0:
                continue
            for lev, part in PARTS:
                p = liq_price(self.px[i], 1, lev)
                if p < lo:
                    out[1].append((p, q * part))
                p = liq_price(self.px[i], -1, lev)
                if p > hi:
                    out[-1].append((p, q * part))
        out[1].sort(reverse=True)                                       # du plus proche du prix au plus lointain
        out[-1].sort()
        return out

    def forced(self, price: float, targets, levels: dict | None = None) -> list:
        """Pièces fermées de force si le prix va de `price` à chacun des prix `targets` (acheteurs sous le prix, vendeurs au-dessus)."""
        L, oi = levels or self.levels(), self.last_oi() or 0.0
        cum = {}
        for s in (1, -1):
            P, S, x = array("d"), array("d", [0.0]), 0.0
            for p, q in L[s]:
                x += q
                P.append(-s * p)                                        # croissant quand on s'éloigne du prix
                S.append(x)
            cum[s] = P, S
        out = []
        for t in targets:
            s = 1 if t < price else -1
            P, S = cum[s]
            out.append(0.5 * oi * forced_share(s * (1.0 - t / price)) + 0.5 * S[bisect_right(P, -s * t)])
        return out


def side_of(loss) -> int:
    """Le côté en perte : 1 les acheteurs, -1 les vendeurs, 0 aucun nettement."""
    return 0 if loss is None else 1 if loss >= LOSS else -1 if loss <= 1.0 - LOSS else 0


def crowd_side(x) -> int:
    """La foule : 1 plus d'acheteurs que d'habitude, -1 plus de vendeurs, 0 comme d'habitude (ou inconnue)."""
    return 0 if x is None else 1 if x > CROWD else -1 if x < -CROWD else 0


def crowd_gap(ratios, hours_step: int = 4):
    """Écart du rapport acheteurs / vendeurs à sa moyenne d'un mois (en logarithme : 0,1 = 10 % de plus). ratios : relevés réguliers, le
    dernier est celui de maintenant. Rend (écart, rapport d'habitude), ou (None, None) sans au moins une semaine de relevés."""
    v = [math.log(x) for x in ratios[-(MONTH // hours_step):] if x == x and x > 0]
    if len(v) < 7 * 24 // hours_step or not (ratios[-1] == ratios[-1] and ratios[-1] > 0):
        return None, None
    m = sum(v) / len(v)
    return math.log(ratios[-1]) - m, math.exp(m)


def verdict(loss, crowd) -> str:
    """non : aucun côté ne perd nettement ; sinon un côté est piégé, et il est plus nombreux que d'habitude (fort : le seul cas où le prix
    réagit ensuite, mesuré), moins nombreux (peu), ou ni l'un ni l'autre (simple)."""
    s, f = side_of(loss), crowd_side(crowd)
    return "non" if not s else "fort" if f == s else "peu" if f == -s else "simple"


def share_of(ratio):
    """Part des comptes acheteurs, à partir du rapport acheteurs / vendeurs."""
    return ratio / (1.0 + ratio) if ratio is not None and ratio > 0 else None


def since(pos: Positions, side: int, price: float):
    """Depuis quand ce côté est en perte sans interruption (dernière heure où moins de la moitié de ses positions du mois perdait)."""
    if not side or not len(pos):
        return None
    n = len(pos)

    def lost(i):
        x = pos.losing_at(i, pos.c[i]) if i < n else None
        return x is not None and (x if side > 0 else 1.0 - x) >= 0.5
    for i in range(n - 1, MONTH // 4, -2):                              # une heure sur deux, puis l'heure exacte
        if not lost(i):
            return int(pos.t[min(n - 1, i + 1 if lost(i + 1) else i + 2)])
    return int(pos.t[MONTH // 4]) if n > MONTH // 4 else None           # paire suivie depuis à peine une semaine : trop tôt pour dater


def history(pos: Positions, days: int = 90, step: int = 4) -> dict:
    """Prix et prix d'entrée moyen du mois, un point toutes les `step` heures."""
    n = len(pos)
    a = max(MONTH // 4, n - 24 * days)                                  # il faut au moins une semaine de positions pour une moyenne
    I = list(range(n - 1, a - 1, -step))[::-1]
    return {"t": [int(pos.t[i]) for i in I], "px": [pos.c[i] for i in I], "e": [pos.entry(i) for i in I]}


def read(pos: Positions, price: float, ratios=None, step: int = 4) -> dict:
    """Tout ce que la page montre, au prix du moment. ratios : rapport acheteurs / vendeurs des comptes, un relevé toutes les `step` heures,
    le dernier étant celui de maintenant."""
    n = len(pos)
    if n < 24 * 7 or not price or price <= 0 or pos.entry() is None:
        return {"ready": False, "why": "pas encore assez de relevés de l'intérêt ouvert (il faut une semaine)"}
    loss, e, oi = pos.losing(price), pos.entry(), pos.last_oi()
    x, usual = crowd_gap(ratios or [NAN], step)
    ratio = ratios[-1] if ratios and ratios[-1] == ratios[-1] else None
    side, code = side_of(loss), verdict(loss, x)
    d7, rank = pos.lever_rank()
    grid = [price * (1.0 + k * STEP) for k in range(-round(SPAN / STEP), round(SPAN / STEP) + 1)]
    L = pos.levels()
    cum = pos.forced(price, grid, L)
    mid = len(grid) // 2
    usd = [(cum[k] - cum[k + 1]) * grid[k] if k < mid else (cum[k + 1] - cum[k]) * grid[k + 1] for k in range(len(grid) - 1)]     # par tranche de prix
    first = next((i for i, a in enumerate(pos.add) if a > 0), n - 1)
    return {"ready": True, "price": price, "entry": e, "gap": price / e - 1.0, "loss": loss, "half": pos.price_of(0.5),
            "trapLong": pos.price_of(LOSS), "trapShort": pos.price_of(1.0 - LOSS), "days": min(MONTH, n - first) / 24.0, "side": side, "verdict": code,
            "since": since(pos, side, price), "oi": oi * price if oi else None, "asOf": int(pos.t[-1]),
            "crowd": {"side": crowd_side(x), "gap": x, "share": share_of(ratio), "usual": share_of(usual)} if x is not None else None,
            "lever": {"d7": d7, "rank": rank},
            "map": {"lo": grid[0], "step": STEP * price, "loss": [pos.losing(p) for p in grid], "usd": [max(0.0, v) for v in usd],
                    "cum": [c * (price + p) / 2.0 for c, p in zip(cum, grid)]},
            "tiers": [{"lev": v, "long": liq_price(e, 1, v), "short": liq_price(e, -1, v)} for v in TIERS]}


class Suivi:
    """Ce que sert /api/piege pour une paire. Les positions sont refaites à chaque heure fermée, le reste est lu au prix du moment.
    bars() -> bougies d'une heure fermées ; oi_at() -> fonction (fin de l'heure) -> intérêt ouvert ; ratios() -> rapport acheteurs / vendeurs."""

    def __init__(self, bars, oi_at, ratios, now_ms):
        self.bars, self.oi_at, self.ratios, self.now = bars, oi_at, ratios, now_ms
        self.lock = threading.Lock()
        self._key = self._pos = self._hist = None

    def positions(self):
        now = int(self.now())
        key = (now // HOUR, now // FRESH)
        if key != self._key:
            pos = Positions([b for b in self.bars(now - WARM_H * HOUR) if b[0] + HOUR <= now], self.oi_at())
            self._pos, self._hist, self._key = pos, history(pos), key
        return self._pos

    def page(self, price: float) -> dict:
        with self.lock:
            pos = self.positions()
            out = read(pos, price, self.ratios())
            if out["ready"]:
                out["hist"] = self._hist
        return out
