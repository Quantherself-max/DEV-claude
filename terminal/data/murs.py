"""Murs d'achat et de vente (V72) : les rares prix où attend bien plus d'argent qu'ailleurs, sur les bourses dont le terminal lit le carnet.

Avant la V72, le graphique n'avait pas de murs : seulement une image de chaleur, et des repères d'absorption mélangés aux bulles. Ici, un mur est
une ZONE de prix, avec un seul côté (achat sous le prix, vente au-dessus), un montant, un âge et les bourses qui le portent.

UN MUR, C'EST (réglé sur trois jours de vrais carnets Bitcoin de Binance, 1er au 3 avril 2024, une photo toutes les 10 secondes) :
  - UN SEUL prix (une tranche des photos : 20 $ sur le Bitcoin) qui tient à lui seul au moins PART (5 %) de tout l'argent posé du même côté à
    moins de 4 % du prix. Sur ces trois jours, le plus gros en tenait 16 % (9,7 M$), le deuxième 9 %, le troisième 6 %, le huitième 2 % : au-delà
    de trois, ce ne sont plus des murs. Compter toute une zone aurait pris pour un mur les ordres que les professionnels étalent partout ;
  - au moins MULT (8) fois l'habitude des prix voisins (médiane des tranches à moins de 25 pas) ;
  - au moins FLOOR dollars, selon la paire ;
  - là depuis au moins MIN_AGE (10 minutes), et 30 minutes s'il touche le prix : l'argent posé juste à côté du prix y est tout le temps, ce n'est
    pas un mur.
Les tranches voisines assez grosses (au moins un quart de la plus grosse, à moins de 0,15 % du prix) font partie du même mur et s'ajoutent à son
montant : 71 900, 71 980 et 72 000 sont un seul mur, pas trois.

ÂGE : on remonte les photos gardées (24 heures) tant qu'au moins la moitié du montant d'aujourd'hui attendait déjà là. Une bourse sans photo à
ce moment-là ne compte pas (ni pour, ni contre) ; au-delà de 10 minutes sans aucune photo (terminal éteint), on s'arrête et l'âge est donné
« au moins ». Rien n'est supposé.

Ce qu'un mur ne dit pas : un ordre en attente peut être retiré à tout moment. Module sans réseau : il lit les photos de HeatBook."""
from __future__ import annotations
import math
import threading
import time

from .heatbook import EXCHANGES, EX_NAMES, EX_SERIES, SERIES, THIN_AFTER, THIN_EVERY, _at_or_after

RANGE = 0.04                 # portée : à moins de 4 % du prix
PART = 0.05                  # part de l'argent posé du même côté
MULT = 8.0                   # fois l'habitude des prix voisins
NEAR = 25                    # voisins : 25 tranches de chaque côté
ZONE = 0.0015                # tranches réunies en un seul mur : à moins de 0,15 % de la plus grosse
JOIN = 0.25                  # ... et au moins un quart de la plus grosse
TOP = 3                      # murs montrés de chaque côté
MIN_AGE = 600_000
TOUCH = 0.001                # à moins de 0,1 % du prix : l'argent y est tout le temps, il faut TOUCH_AGE
TOUCH_AGE = 1_800_000
KEEP = 0.5                   # le mur était déjà là si la moitié du montant actuel y attendait
HOLE = 600_000               # plus longtemps sans photo : on ne sait plus
FLOOR = {"BTC": 1_500_000.0, "ETH": 800_000.0, "SOL": 400_000.0, "ZEC": 150_000.0, "HYPE": 100_000.0, "PUMP": 60_000.0}
FLOOR_ELSE = 60_000.0
FRESH = 120_000              # aucune photo depuis deux minutes : le carnet n'est plus à jour


def floor_of(symbol: str) -> float:
    s = symbol.upper()
    return FLOOR.get(s[:-4] if s.endswith("USDT") else s, FLOOR_ELSE)


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return 0.0 if not n else s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


class Photos:
    """Lecture des photos d'un HeatBook à n'importe quel moment, bourse par bourse (la photo en direct passe devant la photo profonde là
    où elle couvre le prix, comme sur l'image de chaleur)."""

    def __init__(self, book):
        self.step = book.step
        with book.lock:
            self.snaps = {n: list(s) for n, s in book.series.items() if s}
            self.mids = dict(book.mids)
        self.dense = (self.last() or 0) - THIN_AFTER + 60_000             # avant : les photos peuvent être espacées de 5 minutes

    def last(self):
        return max((s[-1][0] for s in self.snaps.values()), default=None)

    def first(self):
        return min((s[0][0] for s in self.snaps.values()), default=None)

    def at(self, name: str, t: int):
        """Photo de la série en vigueur à l'instant t (au plus vieille de son âge maximal), ou None."""
        s = self.snaps.get(name)
        if not s:
            return None
        i = _at_or_after(s, t + 1) - 1
        old = SERIES[name][2] if t >= self.dense else max(SERIES[name][2], THIN_EVERY + 30_000)
        return s[i] if i >= 0 and t - s[i][0] <= old else None

    def column(self, ex: str, t: int, k_lo: int, k_hi: int):
        """({tranche: dollars}, heure de la photo la plus récente) d'une bourse dans [k_lo, k_hi], ou None sans photo."""
        out, cover, when = {}, None, None
        for n in EX_SERIES[ex]:
            x = self.at(n, t)
            if x is None:
                continue
            tt, k0, arr = x
            k1 = k0 + len(arr) - 1
            when = max(when or 0, tt)
            for k in range(max(k0, k_lo), min(k1, k_hi) + 1):
                v = arr[k - k0]
                if v > 0 and not (cover and cover[0] <= k <= cover[1]):
                    out[k] = out.get(k, 0.0) + v
            cover = (k0, k1) if cover is None else (min(cover[0], k0), max(cover[1], k1))
        return None if when is None else (out, when)

    def zone(self, ex: str, t: int, ka: int, kb: int):
        """Dollars de la bourse dans la zone à l'instant t ; None si elle n'a pas de photo ou si sa photo ne va pas jusque-là."""
        tot, seen, cover = 0.0, False, None
        for n in EX_SERIES[ex]:
            x = self.at(n, t)
            if x is None:
                continue
            _, k0, arr = x
            k1 = k0 + len(arr) - 1
            if k1 < ka or k0 > kb:
                continue
            seen = True
            for k in range(max(k0, ka), min(k1, kb) + 1):
                if not (cover and cover[0] <= k <= cover[1]):
                    tot += arr[k - k0]
            cover = (k0, k1) if cover is None else (min(cover[0], k0), max(cover[1], k1))
        return tot if seen else None

    def mid(self, ex: str):
        return next((self.mids[n] for n in EX_SERIES[ex] if n in self.mids), None)


def born(ph: Photos, ka: int, kb: int, now: int, ex_usd: dict) -> tuple:
    """(depuis quand au moins la moitié du montant actuel attend dans la zone, vrai si on a vu le mur arriver, montant une heure plus tôt).
    Une mesure par minute pendant une heure, puis toutes les cinq minutes."""
    total = sum(ex_usd.values())
    first = ph.first() or now
    t, ok_t, last_known, low, hour = now, now, now, 0, None
    while True:
        t -= 60_000 if now - t < 3_600_000 else 300_000
        if t < first:
            return ok_t, False, hour                                    # les photos commencent après la naissance du mur
        got, waited = 0.0, 0.0
        for ex, usd in ex_usd.items():
            v = ph.zone(ex, t, ka, kb)
            if v is not None:
                got += v
                waited += usd
        if waited < 0.3 * total:                                        # les bourses qui portent le mur n'ont pas de photo à ce moment
            if last_known - t > HOLE:
                return ok_t, False, hour
            continue
        last_known = t
        if hour is None and now - t >= 3_600_000:
            hour = got * total / waited
        if got >= KEEP * waited:
            ok_t, low = t, 0
            continue
        low += 1
        if low >= 3 or now - t >= 3_600_000:                             # une photo isolée plus maigre ne coupe pas l'âge
            return ok_t, True, hour


def find(ph: Photos, price: float, now: int, floor: float, top: int = TOP) -> dict:
    """Murs en vigueur : {"bid": [...], "ask": [...], "depth": {"bid", "ask"}, "seen": {bourse: heure de la photo}}. Voir l'en-tête."""
    step = ph.step
    k_lo, k_hi = math.floor(price * (1 - RANGE) / step), math.floor(price * (1 + RANGE) / step)
    sides, per_ex, seen = {"bid": {}, "ask": {}}, {}, {}
    for ex in EXCHANGES:
        c = ph.column(ex, now, k_lo, k_hi)
        if not c:
            continue
        col, seen[ex] = c
        per_ex[ex] = col
        mid = ph.mid(ex) or price                                       # le côté se lit sur le carnet de chaque bourse : son prix à elle
        for k, v in col.items():
            s = sides["bid" if (k + 0.5) * step < mid else "ask"]
            s[k] = s.get(k, 0.0) + v
    out = {"bid": [], "ask": [], "depth": {}, "seen": seen}
    reach = max(1, int(price * ZONE / step))
    for name, col in sides.items():
        total = sum(col.values())
        out["depth"][name] = total
        if total <= 0:
            continue
        used, walls = set(), []
        for k, v in sorted(col.items(), key=lambda x: -x[1]):
            if v < PART * total or v < floor or len(walls) >= 4 * top:       # du plus gros au plus petit : les suivants n'en sont pas non plus
                break
            if k in used:
                continue
            med = _median([col.get(j, 0.0) for j in range(k - NEAR, k + NEAR + 1) if j != k and k_lo <= j <= k_hi and (j in col or j not in sides["ask" if name == "bid" else "bid"])])
            if med > 0 and v < MULT * med:
                continue
            ks = [j for j in range(k - reach, k + reach + 1) if j not in used and col.get(j, 0.0) >= JOIN * v]
            usd = sum(col[j] for j in ks)
            used.update(range(min(ks), max(ks) + 1))
            walls.append({"side": name, "k": k, "ka": min(ks), "kb": max(ks), "usd": usd, "share": usd / total, "mult": v / med if med > 0 else None, "ks": ks})
        walls.sort(key=lambda w: -w["usd"])
        for w in walls:
            if len(out[name]) >= top:
                break
            ex_usd = {ex: sum(col2.get(j, 0.0) for j in w["ks"]) for ex, col2 in per_ex.items()}
            ex_usd = {ex: u for ex, u in ex_usd.items() if u > 0.02 * w["usd"]}
            t0, sure, hour = born(ph, w["ka"], w["kb"], now, ex_usd)
            age, dist = now - t0, abs((w["k"] + 0.5) * step / price - 1)
            if (age < (TOUCH_AGE if dist < TOUCH else MIN_AGE)) and (sure or now - (ph.first() or now) >= MIN_AGE):
                continue
            out[name].append({"side": name, "price": round(w["k"] * step, 10), "lo": round(w["ka"] * step, 10), "hi": round((w["kb"] + 1) * step, 10),
                              "usd": round(w["usd"]), "share": round(w["share"], 4), "mult": round(w["mult"], 1) if w["mult"] else None,
                              "from": int(t0), "sure": bool(sure), "hour": None if hour is None else round(hour),
                              "ex": {ex: round(u) for ex, u in sorted(ex_usd.items(), key=lambda x: -x[1])}})
        out[name].sort(key=lambda w: -w["price"])
    return out


class Murs:
    """Murs d'une paire, relus au plus toutes les 5 secondes. book : HeatBook ; price() : prix du graphique."""

    def __init__(self, symbol: str, book, price, now=time.time, every: float = 5.0):
        self.symbol, self.book, self.price, self.now, self.every = symbol, book, price, now, every
        self.lock = threading.Lock()
        self._at, self._out = 0.0, None
        self._deep_at, self._deep = -1e9, None

    def read(self) -> dict:
        t = self.now()
        with self.lock:
            if self._out is not None and 0 <= t - self._at < self.every:
                return self._out
            self._out, self._at = self._read(int(t * 1000)), t
            return self._out

    def deep(self) -> dict | None:
        """Ordres posés que les flux en direct ne montrent pas, pour le carnet à côté du graphique : OKX profond (toutes les 3 minutes), Bybit
        (30 secondes) et Coinbase (10 minutes). {"step", "rows": [(bourse, côté, prix, dollars)]}, ou None sans photo."""
        t = self.now()
        with self.lock:
            if 0 <= t - self._deep_at < self.every:
                return self._deep
            self._deep, self._deep_at = None, t
            if self.book.step is None:
                return None
            ph, rows = Photos(self.book), []
            for n in ("okxDeep", "bybit", "coinbase"):
                x = ph.at(n, int(t * 1000))
                if x is None:
                    continue
                mid = ph.mids.get(n) or self.price()
                if not mid:
                    continue
                name = EX_NAMES[SERIES[n][0]]
                for i, v in enumerate(x[2]):
                    if v > 0:
                        p = (x[1] + i + 0.5) * ph.step
                        rows.append((name, "bid" if p < mid else "ask", p, v))
            self._deep = {"step": ph.step, "rows": rows} if rows else None
            return self._deep

    def _read(self, now: int) -> dict:
        base = {"symbol": self.symbol, "now": now, "ready": False, "walls": []}
        if self.book.step is None:
            return {**base, "why": "premières photos du carnet en cours"}
        ph = Photos(self.book)
        last, px = ph.last(), self.price()
        if last is None or not px:
            return {**base, "why": "premières photos du carnet en cours"}
        if now - last > FRESH:
            return {**base, "why": "le carnet n'arrive plus : murs masqués", "last": last}
        r = find(ph, px, now, floor_of(self.symbol))
        return {**base, "ready": True, "price": px, "since": ph.first(), "last": last, "walls": r["ask"] + r["bid"], "depth": {k: round(v) for k, v in r["depth"].items()},
                "seen": {ex: {"name": EX_NAMES[ex], "t": t} for ex, t in r["seen"].items()}, "range": RANGE}
