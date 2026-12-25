"""V73 · « Les vraies positions » (Hyperliquid, lues par ingest/hyper.py) : qui est entré où, qui perd, et à quel prix chacun est forcé de sortir.

Ce qui est lu, sans rien estimer : la taille, le prix d'entrée, le prix de liquidation et les ordres stop de chaque compte. Une position sort de force au
premier des deux prix que le marché touche : son stop, sinon sa liquidation. Un vendeur qui sort rachète (il pousse le prix vers le haut : short squeeze),
un acheteur qui sort revend (long squeeze).

Ce qui est déduit : l'âge d'une position. La bourse ne donne pas sa date d'ouverture, mais elle publie le funding payé depuis. Comme on connaît le funding
et le prix de chaque heure, on remonte le temps jusqu'à retrouver ce montant. Une position prise en plusieurs fois a donc l'âge moyen de ses morceaux.

Les plus gros paquets de sorties sont des endroits où un mouvement PEUT s'emballer, si le prix y va. Rien ici ne dit qu'il ira."""
from __future__ import annotations

import math
from bisect import bisect_left

HOUR = 3_600_000
WINDOWS = {"24h": 1, "3j": 3, "7j": 7, "30j": 30}
SPAN = (0.15, 0.20)                               # le profil montre au moins ±15 % autour du prix, au plus ±20 %
KEEP = 0.98                                       # et 98 % des entrées quand elles tiennent dedans
ROWS = 75                                         # tranches de prix au plus
REACH = 0.15                                      # les paquets de sorties sont cherchés à moins de 15 % du prix
WIDE = 0.012                                      # largeur d'un paquet : 1,2 % du prix
FIRST = 0.5                                       # « le premier paquet » : au moins la moitié du plus gros, le plus proche du prix
MIN_SHARE = 0.01                                  # un paquet de moins de 1 % des positions du côté ne compte pas
STEPS = (0.03, 0.05, 0.10)
TILT = 1.5                                        # un côté est nettement plus chargé que l'autre à partir d'une fois et demie
SEEN = 0.5                                        # avant d'avoir lu la moitié des positions de chaque côté, on ne conclut rien
HURT = 0.6                                        # un côté est « en perte » quand au moins 60 % de sa taille perd au prix du moment


class Dates:
    """Âge des positions d'une paire. rates : {heure (ms): funding de l'heure} ; bars : bougies d'une heure [(ouverture, haut, bas, clôture)]."""

    def __init__(self, rates: dict, bars):
        close = {int(b[0]) + HOUR: b for b in bars}                       # la bougie qui finit à l'heure du versement
        self.t, self.bar, cost, last = [], [], [], None
        for h in sorted(rates):
            b = close.get(h) or last
            if b is None:
                continue
            last = b
            self.t.append(h)
            self.bar.append((b[2], b[1]))
            cost.append(rates[h] * b[3])
        s, back = 0.0, [0.0]                                              # back[k] : payé par pièce par qui est entré avant les k derniers versements
        for c in reversed(cost):
            s += c
            back.append(s)
        self.back = back
        self.hi, self.lo = [0.0], [0.0]                                   # plus haut et plus bas atteints en remontant : croissants, donc cherchables vite
        for v in back[1:]:
            self.hi.append(max(self.hi[-1], v))
            self.lo.append(min(self.lo[-1], v))
        n = len(back)
        self.hi2, self.lo2 = back[:], back[:]                             # la même chose en partant du plus ancien : la dernière fois que ce montant a été vu
        for k in range(n - 2, -1, -1):
            self.hi2[k] = max(back[k], self.hi2[k + 1])
            self.lo2[k] = min(back[k], self.lo2[k + 1])

    def __len__(self):
        return len(self.t)

    def _fits(self, k: int, entry: float) -> bool:
        """Le prix d'entrée était-il touché dans les heures où cette position aurait été ouverte ?"""
        n = len(self.t)
        return any(self.bar[n - 1 - j][0] <= entry <= self.bar[n - 1 - j][1] for j in (k - 1, k, k + 1) if 0 <= j < n)

    def age_h(self, paid, entry: float):
        """Âge en heures d'après le funding payé par pièce ; math.inf : plus vieux que nos relevés ; None : on ne sait pas."""
        n = len(self.t)
        if paid is None or n < 24:
            return None
        b, tiny = self.back, 1e-9 * abs(entry)
        if abs(paid) <= tiny:
            return 0.5
        up = paid > 0
        H = self.hi if up else [-v for v in self.lo]                      # premier moment, en remontant, où le montant est atteint
        x = abs(paid)
        k = bisect_left(H, x)
        if k > n:
            return math.inf if (b[-1] > 0) == up and abs(b[-1]) > 0 else None
        if abs(b[k - 1] - paid) < abs(b[k] - paid):
            k -= 1
        if not self._fits(k, entry):                                      # le funding a changé de signe : ce montant a pu être vu plusieurs fois
            far = self._last(paid)
            if far is not None and far != k and self._fits(far, entry):
                k = far
        return max(0.5, k)

    def _last(self, paid: float):
        """Le plus ancien moment où ce montant a été vu."""
        b = self.back
        lo, hi = 0, len(b) - 1
        while lo < hi:                                                    # dernier k tel que la suite (plus ancienne) contient encore ce montant
            m = (lo + hi + 1) // 2
            if self.lo2[m] <= paid <= self.hi2[m]:
                lo = m
            else:
                hi = m - 1
        return lo if self.lo2[lo] <= paid <= self.hi2[lo] else None


def nice(x: float) -> float:
    """Pas rond juste au-dessus de x : 1, 2, 2,5 ou 5 fois une puissance de dix."""
    e = 10.0 ** math.floor(math.log10(x))
    return next(m * e for m in (1.0, 2.0, 2.5, 5.0, 10.0) if m * e >= x * (1 - 1e-9))


def exits(row, price: float) -> list:
    """Sorties forcées d'une position au prix du moment : [(prix, pièces, "stop" ou "liq")]. Un stop ou une liquidation que le prix a déjà passé
    n'existe plus ; un stop plus loin que la liquidation ne servira pas."""
    q, liq, S = row[0], row[2], row[5]
    s, left, out = (1 if q > 0 else -1), abs(q), []
    alive = liq is not None and s * (price - liq) > 0
    for px, sz in S or ():
        if s * (price - px) <= 0 or (alive and s * (px - liq) <= 0) or left <= 0:
            continue
        x = min(left, sz)
        out.append((px, x, "stop"))
        left -= x
    if alive and left > 1e-9 * abs(q):
        out.append((liq, left, "liq"))
    return out


def packs(events, price: float, total: float):
    """(premier paquet, plus gros paquet) : [(prix, dollars, "stop" ou "liq")] d'un seul côté. Un paquet : les sorties groupées dans WIDE du prix."""
    E = sorted(((abs(p / price - 1.0), p, u, k) for p, u, k in events if abs(p / price - 1.0) <= REACH))
    best, first, sums = None, None, []
    a, run = 0, 0.0
    for b, e in enumerate(E):                                             # fenêtre glissante, du plus proche au plus lointain
        run += e[2]
        while e[0] - E[a][0] > WIDE:
            run -= E[a][2]
            a += 1
        sums.append((run, a, b))
        if best is None or run > best[0] * (1 + 1e-12):
            best = (run, a, b)
    if best is None or best[0] < MIN_SHARE * total:
        return None, None

    def say(x):
        _, i, j = x
        P = E[i:j + 1]
        u = sum(e[2] for e in P)
        return {"near": P[0][1], "far": P[-1][1], "usd": u, "stop": sum(e[2] for e in P if e[3] == "stop") / u, "move": P[0][0]}
    first = next(x for x in sums if x[0] >= FIRST * best[0])
    j = first[2]                                                          # le paquet commencé est pris en entier : ce qui tient encore dans sa largeur
    while j + 1 < len(E) and E[j + 1][0] - E[first[1]][0] <= WIDE:
        j += 1
    return say((0, first[1], j)), say(best)


def _quantile(pairs, total: float, p: float) -> float:
    s = 0.0
    for v, w in pairs:
        s += w
        if s >= p * total:
            return v
    return pairs[-1][0]


def scale(rows, price: float) -> tuple:
    """(bas, pas, nombre de tranches) du profil : les entrées de tout le monde, pour que l'image ne bouge pas quand on change de période."""
    P = sorted((r[1], abs(r[0])) for r in rows)
    T = sum(w for _, w in P)
    lo = min(price * (1 - SPAN[0]), max(price * (1 - SPAN[1]), _quantile(P, T, (1 - KEEP) / 2)))
    hi = max(price * (1 + SPAN[0]), min(price * (1 + SPAN[1]), _quantile(P, T, (1 + KEEP) / 2)))
    step = nice((hi - lo) / ROWS)
    a = math.floor(lo / step)
    return a * step, step, math.ceil(hi / step) - a


def entries(rows, s: int, price: float, lo: float, step: float, n: int) -> dict:
    """Entrées encore ouvertes d'un côté (1 acheteurs, -1 vendeurs), en dollars au prix du moment : en perte (« coincées ») et en gain, par tranche."""
    lose, win = [0.0] * n, [0.0] * n
    q = cost = hurt = pain = far = lev = 0.0
    R = [r for r in rows if r[0] * s > 0]
    for r in R:
        w, bad = abs(r[0]), s * (price - r[1]) < 0
        q, cost, lev = q + w, cost + w * r[1], lev + w * r[3]
        if bad:
            hurt, pain = hurt + w, pain + w * abs(price - r[1])
        i = math.floor((r[1] - lo) / step)
        if 0 <= i < n:
            (lose if bad else win)[i] += w * price
        else:
            far += w
    return {"n": len(R), "usd": q * price, "losing": hurt * price, "pain": pain, "entry": cost / q if q else None, "lev": lev / q if q else None,
            "far": far / q if q else 0.0, "lose": lose, "win": win}


def forced(rows, s: int, price: float, lo: float, step: float, n: int) -> dict:
    """Sorties forcées d'un côté, en dollars au prix où elles se font : par tranche, premier et plus gros paquets, total à 3, 5 et 10 % du prix."""
    R = [r for r in rows if r[0] * s > 0]
    q = sum(abs(r[0]) for r in R)
    ev, bars, stopped = [], {"stop": [0.0] * n, "liq": [0.0] * n}, 0.0
    for r in R:
        for p, x, k in exits(r, price):
            ev.append((p, x * p, k))
            stopped += x if k == "stop" else 0.0
            i = math.floor((p - lo) / step)
            if 0 <= i < n:
                bars[k][i] += x * p
    first, big = packs(ev, price, q * price)
    hurt = sum(abs(r[0]) for r in R if s * (price - r[1]) < 0)
    return {"usd": q * price, "hurt": hurt / q if q else 0.0, "first": first, "big": big, "cum": [sum(u for p, u, _ in ev if abs(p / price - 1.0) <= m) for m in STEPS],
            "read": sum(abs(r[0]) for r in R if r[5] is not None) / q if q else 0.0,                  # part des positions dont les ordres stop ont été lus
            "stopped": stopped / q if q else 0.0, **bars}


def signs(out: dict, trap: dict | None = None) -> dict:
    """Trois signes par côté : [le plus de positions à faire sauter à 5 % du prix, en perte ici, en perte d'après l'estimation sur Binance (engine/piege.py)],
    True, False, ou None quand on ne sait pas. side : -1 si les vendeurs en ont au moins deux et plus que les acheteurs (short squeeze possible), 1 pour
    l'inverse (long squeeze), 0 sinon."""
    S, L = out["short"], out["long"]
    seen = trap.get("side") if trap and trap.get("ready") else None
    r = {k: [x["cum"][1] >= max(TILT * y["cum"][1], MIN_SHARE * x["usd"]) and x["cum"][1] > 0, x["hurt"] >= HURT, None if seen is None else seen == s]
         for k, x, y, s in (("short", S, L, -1), ("long", L, S, 1))}
    a, b = (sum(1 for v in r[k] if v) for k in ("short", "long"))
    return {"side": -1 if a > max(b, 1) else 1 if b > max(a, 1) else 0, **r}


def read(rows, price, oi, dates: Dates | None = None, window: str = "", trap: dict | None = None) -> dict:
    """Tout ce que la page montre. rows : [(taille signée, entrée, liquidation, levier, funding par pièce, stops ou None)] ; oi : pièces ouvertes sur la
    bourse. `window` ne choisit que les entrées montrées : les sorties forcées comptent toujours toutes les positions."""
    rows = [r for r in rows if r[0] and r[1] > 0]
    if not price or price <= 0 or not rows:
        return {"ready": False, "why": "aucune position lue pour l'instant"}
    grid = (price, *scale(rows, price))
    H, known, keep, recent = WINDOWS.get(window, 0) * 24, 0.0, rows, []
    dated = dates is not None and len(dates) >= 24
    if dated:
        ages = [dates.age_h(r[4], r[1]) for r in rows]
        known = sum(abs(r[0]) for r, a in zip(rows, ages) if a is not None) / sum(abs(r[0]) for r in rows)
        if H:
            keep = [r for r, a in zip(rows, ages) if a is not None and a <= H]
        for w in ("24h", "3j", "7j"):                                     # ceux qui viennent d'entrer : gagnent-ils déjà ?
            x = {}
            for s, k in ((1, "long"), (-1, "short")):
                R = [(abs(r[0]), r[1]) for r, a in zip(rows, ages) if r[0] * s > 0 and a is not None and a <= WINDOWS[w] * 24]
                q = sum(b for b, _ in R)
                x[k] = {"usd": q * price, "gain": s * (price * q / sum(b * e for b, e in R) - 1.0) if R else None}
            recent.append({"w": w, **x})
    both = {s: sum(abs(r[0]) for r in rows if r[0] * s > 0) for s in (1, -1)}
    out = {"long": forced(rows, 1, *grid), "short": forced(rows, -1, *grid)}
    return {"ready": True, "price": price, "window": window if H and dated else "", "dated": known, "accounts": len(rows),
            "cover": {"long": both[1] / oi, "short": both[-1] / oi} if oi else None, "enough": bool(oi) and min(both.values()) >= SEEN * oi, "lo": grid[1], "step": grid[2], "n": grid[3],
            "long": entries(keep, 1, *grid), "short": entries(keep, -1, *grid), "recent": recent, "exits": out, "signs": signs(out, trap)}
