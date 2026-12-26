"""V76 : page « Mes trades ». À partir des exécutions publiques d'un compte Hyperliquid (ingest/compte.py), reconstitue chaque trade, du premier achat à la
fermeture complète, avec son vrai résultat : gain ou perte, frais et funding compris. Aucun réseau ici, aucune heure lue : tout est donné.

Une exécution : (heure ms, paire, prix, taille, sens +1/-1, position juste avant, gain réalisé, frais en dollars, ordre, preneur 0/1, liquidé 0/1, tid).
Un trade va d'une position nulle à une position nulle (ou de sens contraire). La bourse donne la position avant chaque exécution : quand elle ne suit pas la
précédente, il manque des exécutions, et le trade est marqué « début inconnu » au lieu d'être inventé."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict

HOUR, DAY = 3_600_000, 86_400_000
T, COIN, PX, SZ, SIDE, START, PNL, FEE, OID, TAKER, LIQ, TID = range(12)
ADD = 0.003                              # ajouter à une position est « moyenner à la baisse » si le prix est au moins 0,3 % contre l'entrée moyenne


def _near(a: float, b: float, size: float) -> bool:
    return abs(a - b) <= 1e-6 * max(abs(a), abs(b), size, 1e-12)


def _thread(left: list, at: float, tries: list):
    """Range des exécutions simultanées pour que chacune parte de la position où la précédente s'est arrêtée. None si ce n'est pas possible."""
    if not left:
        return []
    tries[0] -= 1
    for k, f in enumerate(left):
        if tries[0] <= 0:
            return None
        if _near(f[START], at, f[SZ]) and not any(g[START] == f[START] and g[SIDE] == f[SIDE] and g[SZ] == f[SZ] for g in left[:k]):
            rest = _thread(left[:k] + left[k + 1:], f[START] + f[SIDE] * f[SZ], tries)
            if rest is not None:
                return [f] + rest
    return None


def chain(L: list) -> list:
    """Exécutions d'une paire dans l'ordre où elles ont eu lieu. Plusieurs peuvent porter la même milliseconde : la position d'avant chacune les départage."""
    L = sorted(L, key=lambda f: f[T])
    out, i, pos = [], 0, None
    while i < len(L):
        j = i
        while j < len(L) and L[j][T] == L[i][T]:
            j += 1
        left = L[i:j]
        if len(left) > 1:
            ends = [f[START] + f[SIDE] * f[SZ] for f in left]
            at = pos if pos is not None and any(_near(f[START], pos, f[SZ]) for f in left) else next(
                (f[START] for f in left if not any(_near(f[START], e, f[SZ]) for e in ends)), min((f[START] for f in left), key=abs))      # une boucle : elle part de la plus petite position, zéro si elle y passe
            whole = _thread(left, at, [500]) if len(left) <= 200 else None
            if whole:
                out += whole
                left, at = [], whole[-1][START] + whole[-1][SIDE] * whole[-1][SZ]
            while left:                                                   # il en manque une : au plus près
                k = next((n for n, f in enumerate(left) if _near(f[START], at, f[SZ])), 0)
                f = left.pop(k)
                out.append(f)
                at = f[START] + f[SIDE] * f[SZ]
            pos = at
        else:
            out.append(left[0])
            pos = left[0][START] + left[0][SIDE] * left[0][SZ]
        i = j
    return out


class Trade:
    __slots__ = ("coin", "side", "t0", "t1", "pos", "entry", "top", "usd", "pnl", "fees", "funding", "cut", "lost", "liq", "ins", "outs", "steps", "taker", "vol", "down", "up")

    def __init__(self, coin: str, side: int, t: int, cut: bool = False):
        self.coin, self.side, self.t0, self.t1 = coin, side, t, None
        self.pos, self.entry, self.top, self.usd = 0.0, 0.0, 0.0, 0.0      # taille en cours, prix moyen d'entrée, plus grande taille, et sa valeur en dollars
        self.pnl = self.fees = self.funding = 0.0
        self.cut, self.lost, self.liq = cut, False, False                  # début inconnu ; fin inconnue ; fermé de force
        self.ins, self.outs, self.steps = [], [], []                       # ordres d'entrée et de sortie [heure, prix, taille, ordre] ; (heure, taille signée, entrée, réalisé net)
        self.taker = self.vol = 0.0                                        # dollars échangés au marché ; dollars échangés en tout
        self.down = self.up = 0

    @property
    def id(self) -> str:
        return f"{self.coin}-{self.t0}"

    @property
    def net(self) -> float:
        return self.pnl - self.fees + self.funding

    @property
    def pct(self):
        """Résultat net en % de la plus grande taille prise (sans le levier)."""
        return self.net / self.usd * 100 if self.usd else None

    @property
    def market(self) -> bool:
        """Au moins la moitié des ordres sont passés au marché : c'est là qu'un ordre limite coûterait moins cher."""
        return self.taker >= 0.5 * self.vol

    @property
    def exit(self):
        q = sum(o[2] for o in self.outs)
        return sum(o[1] * o[2] for o in self.outs) / q if q else None

    def _order(self, L: list, f, sz: float) -> bool:
        """Réunit les exécutions d'un même ordre. Rend vrai si c'est un nouvel ordre."""
        o = next((o for o in reversed(L[-4:]) if o[3] == f[OID]), None)
        if o:
            o[1] = (o[1] * o[2] + f[PX] * sz) / (o[2] + sz)
            o[2] += sz
            return False
        L.append([f[T], f[PX], sz, f[OID]])
        return True

    def enter(self, f, sz: float, fee: float) -> None:
        if self._order(self.ins, f, sz) and self.pos:
            gap = (f[PX] / self.entry - 1) * self.side if self.entry else 0.0
            if gap <= -ADD:
                self.down += 1
            elif gap >= ADD:
                self.up += 1
        self.entry = (self.entry * self.pos + f[PX] * sz) / (self.pos + sz)
        self.pos += sz
        self._did(f, sz, fee)

    def leave(self, f, sz: float, fee: float) -> None:
        self._order(self.outs, f, sz)
        self.pnl += f[PNL]
        self.liq = self.liq or bool(f[LIQ])
        self.pos = max(0.0, self.pos - sz)
        self._did(f, sz, fee)

    def _did(self, f, sz: float, fee: float) -> None:
        self.fees += fee
        self.vol += sz * f[PX]
        self.taker += sz * f[PX] if f[TAKER] else 0.0
        if self.pos * self.entry > self.usd:
            self.top, self.usd = self.pos, self.pos * self.entry
        self.steps.append((f[T], self.pos * self.side, self.entry, self.pnl - self.fees))


def build(fills, funding=None) -> list:
    """Tous les trades, du plus ancien au plus récent. funding : {paire: [(heure ms, dollars reçus, négatif si payés)]}."""
    by = defaultdict(list)
    for f in fills:
        by[f[COIN]].append(f)
    out = []
    for coin, L in by.items():
        cur = None
        for f in chain(L):
            s, sz = f[START], f[SZ]
            if cur is not None and not _near(s, cur.pos * cur.side, sz):  # il manque des exécutions
                if s * cur.side > 0:
                    cur.cut, cur.pos = True, abs(s)                       # même sens : on repart de la vraie taille
                else:
                    cur.lost = True                                       # fermé sans qu'on l'ait vu
                    cur.t1 = cur.steps[-1][0]
                    out.append(cur)
                    cur = None
            if _near(s, 0.0, sz):
                s = 0.0
            if cur is None and s:                                         # position déjà ouverte : le gain réalisé donne son prix d'entrée
                cur = Trade(coin, 1 if s > 0 else -1, f[T], True)
                closing = s * f[SIDE] < 0
                cur.pos, cur.entry = abs(s), f[PX] - f[PNL] / min(sz, abs(s)) * cur.side if closing else f[PX]
                cur.top, cur.usd = cur.pos, cur.pos * cur.entry
            if cur is None:
                cur = Trade(coin, f[SIDE], f[T])
            if f[SIDE] == cur.side:
                cur.enter(f, sz, f[FEE])
                continue
            shut = min(sz, cur.pos)
            cur.leave(f, shut, f[FEE] * shut / sz if sz else 0.0)
            if cur.pos <= 1e-9 * max(cur.top, 1e-12) or _near(cur.pos, 0.0, cur.top):
                cur.pos, cur.t1 = 0.0, f[T]
                out.append(cur)
                cur = None
                if sz - shut > 1e-6 * sz:                                 # retourné d'un seul coup
                    cur = Trade(coin, f[SIDE], f[T])
                    cur.enter(f, sz - shut, f[FEE] * (sz - shut) / sz)
        if cur is not None:
            out.append(cur)
    if funding:
        for t in out:
            R = funding.get(t.coin)
            if R:
                a, b = bisect_right(R, (t.t0, float("inf"))), bisect_right(R, (t.t1, float("inf"))) if t.t1 else len(R)
                t.funding = sum(x[1] for x in R[a:b])
    out.sort(key=lambda t: (t.t1 or 1 << 62, t.t0))
    return out


# ---------- le chemin du prix pendant et après le trade ----------
STEPS = (("1m", 60_000), ("5m", 300_000), ("15m", 900_000), ("1h", HOUR), ("4h", 4 * HOUR), ("1d", DAY))
KEEP, FINE = 4_900, 400                  # bougies gardées par la bourse pour chaque unité de temps ; bougies au plus pour un trade
AFTER = (4 * HOUR, 14 * DAY)             # après la sortie, on regarde aussi longtemps que le trade a duré, entre 4 heures et 14 jours


def after(t0: int, t1: int) -> int:
    return min(max(t1 - t0, AFTER[0]), AFTER[1])


def window(t0: int, t1: int, now: int):
    """(unité, début, fin) des bougies à lire pour mesurer un trade fermé. None : trop court pour les bougies que la bourse garde encore."""
    end = t1 + after(t0, t1)
    for name, size in STEPS:                                              # la plus fine qui couvre tout le trade
        if (t1 - t0) / size <= FINE and t0 > now - KEEP * size:
            return (name, t0 - size, end) if (t1 - t0) >= 4 * size else None
    return ("1d", t0 - DAY, end) if t1 - t0 >= 4 * DAY else None


def path(t: Trade, bars: list, size: int, end, now: int) -> dict:
    """Jusqu'où le trade est allé, en % de sa plus grande taille (frais compris, funding à part), et ce que le prix a fait après la sortie, en % du prix.
    Seules les bougies entières entre deux exécutions comptent : une bougie coupée par une entrée ou une sortie montre des prix que le trade n'a pas connus.
    end : fin de l'après-sortie ; None pour un trade encore ouvert."""
    S = t.steps
    times, hi, lo, th, tl = [s[0] for s in S], 0.0, 0.0, None, None
    seen, back = 0, 0.0                                                   # back : plus grand gain rendu en entier (le trade est repassé par zéro après l'avoir eu)
    for x in bars:
        a, b = x[0], x[0] + size
        if a < t.t0 or b > (t.t1 or now):
            continue
        k = bisect_right(times, a) - 1
        if k < 0 or bisect_left(times, b) - 1 > k:                          # une exécution au milieu ; à la dernière milliseconde, la bougie est entière
            continue
        seen += 1
        _, q, e, done = S[k]
        u, v = sorted((done + q * (x[2] - e), done + q * (x[3] - e)))
        if u <= 0:                                                        # la bougie du sommet ne compte pas : on n'y sait pas ce qui est venu d'abord
            back = max(back, hi)
        if v > hi:
            hi, th = v, a
        if u < lo:
            lo, tl = u, a
    if t.t1:                                                              # le résultat final est un point du chemin
        hi, lo = max(hi, S[-1][3]), min(lo, S[-1][3])
        back = hi if S[-1][3] <= 0 else back
    if not seen or not t.usd:
        return {"done": 1}
    out = {"hi": round(hi / t.usd * 100, 3), "lo": round(lo / t.usd * 100, 3), "bk": round(back / t.usd * 100, 3), "th": th, "tl": tl}
    if end is None:
        return out
    post = [x for x in bars if t.t1 <= x[0] < end]
    if now >= end + size:
        if post and t.exit:
            up, dn = max(x[2] for x in post) / t.exit - 1, min(x[3] for x in post) / t.exit - 1
            out["ab"], out["aw"] = (round(100 * v, 3) for v in ((max(0.0, up), min(0.0, dn)) if t.side > 0 else (max(0.0, -dn), min(0.0, -up))))
        out["done"] = 1
    else:
        out["next"] = end + size
    return out
