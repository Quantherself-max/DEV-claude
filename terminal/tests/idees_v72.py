"""De quoi fabriquer des idées du radar (engine/swing.propose) et des bougies pour les tests de la V72. Ce module n'en contient aucun."""
from __future__ import annotations

from engine import swing as sw

H = 3_600_000
M5 = 300_000
DAY = 24 * H
T0 = 1_790_000_000_000 // sw.H4 * sw.H4                # une clôture de 4 heures

SELL_M = {"crowd": 1.9, "fund": 14.0, "cvd7": 0.012, "oi7": 0.03, "pQ": -2.4, "bpW": -1.1, "bpM": -0.4, "bMove30": -0.02, "spx5": -0.6, "dvr": 0.31, "atrPct": 0.03}


def swing_idea(sym="BTCUSDT", side=-1, t=T0, price=100.0, atr=2.0, pts=5, **kw) -> dict:
    """Idée comme engine/swing.propose la rend, avec le numéro donné par le radar. Stop à 1,5 fois l'amplitude d'une journée : 3 $ pour 100 $."""
    setup = "acheteurs" if side < 0 else "cassure"
    keys = [k for k, *_ in sw.FACTS[setup]]
    out = {"id": f"{sym}-{t}", "sym": sym, "t": t, "setup": setup, "side": side, "pts": pts, "max": len(keys), "known": len(keys), "facts": {k: i < pts for i, k in enumerate(keys)},
           "m": dict(SELL_M), "own": True, "ev": {"lvl": price * (1.01 if side < 0 else 0.99), "oi": 0.031, "t0": t - 4 * DAY}, "wave": ["AVAXUSDT", "LINKUSDT", "ADAUSDT", "XRPUSDT", sym], "atr": atr,
           "until": t + sw.HOLD_H * H, **sw.levels(side, price, atr)}
    out.update(kw)
    return out


def path(points, start=T0, first=100.0, wick=0.0, step=M5):
    """points : [(prix, nombre de bougies)] -> bougies (t, haut, bas, clôture) en ligne droite d'un prix au suivant."""
    out, t, p = [], start, first
    for goal, n in points:
        a = p
        for k in range(n):
            c = a + (goal - a) * (k + 1) / n
            out.append((t, max(p, c) + wick, min(p, c) - wick, c))
            t, p = t + step, c
    return out


# ---------------------------------------------------------------- un petit marché inventé, pour la règle et le radar

MARKET = ("BTCUSDT", "SOLUSDT", "PUMPUSDT", "AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT", "EEEUSDT")


def coin(T=T0, side=-1, n=900, px=100.0, crowd=None, rate=0.0001, oi_step=0.0005, delta=0.04, after=()):
    """Une crypto qui oscille de moins en moins fort, puis casse son dernier creux (side -1) ou son dernier sommet (+1) exactement à la clôture T, des
    positions s'ouvrant et les agresseurs poussant dans ce sens. after : clôtures suivantes. Rend de quoi remplir engine/swing.Serie."""
    import math
    rows, oi, ls, fund, prev, o_i, m = [], {}, {}, [], None, 1_000_000.0, n + len(after)
    for i in range(m):
        u, t = n - 1 - i, T - (n - i) * sw.H4
        a = 0.02 * (1 + 0.002 * max(u, 0))
        x = -a * math.cos(2 * math.pi * (u - 12) / 24) if u >= 6 else -0.0225 * (6 - u) / 6 if u >= 0 else None
        c = px * (1 - side * x) if x is not None else after[i - n]
        o = c if prev is None else prev
        h, l = max(o, c) * 1.001, min(o, c) * 0.999
        rows.append([t, o, h, l, c, 1000.0, 1000.0 * (o + c) / 2, 1000.0 * (0.5 + side * delta / 2)])
        o_i *= 1 + (oi_step if 0 <= u < 100 else 0)
        oi[t + sw.H4], ls[t + sw.H4] = o_i, crowd or (3.0 if side < 0 else 1.5)
        if (t + sw.H4) % (8 * H) == 0:
            fund.append((t + sw.H4 + 3, rate))
        prev = c
    return {"k": rows, "oi": oi, "ls": ls, "fund": fund}


def slope(T=T0, side=-1, n=900, px=50_000.0, after=0, **kw):
    """Une crypto qui glisse doucement, sans creux ni sommet : aucun signal. C'est le Bitcoin du petit marché (n + after bougies)."""
    import math
    d = coin(T, side, n, px, oi_step=0.0, after=[px] * after, **kw)
    prev = px * math.exp(-side * 0.0005)
    for i, r in enumerate(d["k"]):
        c = px * math.exp(side * 0.0005 * i)
        r[1:5], r[6] = [prev, max(prev, c) * 1.001, min(prev, c) * 0.999, c], 1000.0 * (prev + c) / 2
        prev = c
    return d


def serie(sym: str, d: dict, end=None) -> sw.Serie:
    """end : ce qui était connu à cette clôture, et rien d'après."""
    ok = (lambda t: True) if end is None else (lambda t: t <= end)
    return sw.Serie(sym, [r for r in d["k"] if ok(r[0] + sw.H4)], {t: v for t, v in d["oi"].items() if ok(t)}, {t: v for t, v in d["ls"].items() if ok(t)},
                    [x for x in d["fund"] if ok(x[0] - 60_000)])


SPX = [(T0 - k * DAY, 6000.0) for k in range(60, 0, -1)]
DVOL = [(T0 - k * DAY, 30.0 + k * 0.1) for k in range(420, 0, -1)]


def market(T=T0, side=-1, lag=(40, 28, 16, 8, None), own=0, more=0, **kw) -> dict:
    """Cinq cryptos cassent en 72 heures : quatre avant T (lag, en heures), puis SOL à T (own : heures d'avance). Le Bitcoin glisse dans le même sens."""
    names = [s for s in MARKET if s not in ("BTCUSDT", "SOLUSDT", "PUMPUSDT")]
    out = {"BTCUSDT": slope(T, side, after=more), "PUMPUSDT": slope(T, side, px=0.004, after=more)}
    for s, h in zip(names, lag):
        k = 0 if h is None else h // 4
        d = coin(T - k * sw.H4, side, 900 - k, px=10.0) if h is not None else None
        if d is None:
            out[s] = slope(T, side, px=7.0, after=more)
            continue
        last = d["k"][-1][4]
        out[s] = coin(T - k * sw.H4, side, 900 - k, px=10.0, after=[last] * (k + more))
    k = own // 4
    last = coin(T - k * sw.H4, side, 900 - k)["k"][-1][4]
    out["SOLUSDT"] = coin(T - k * sw.H4, side, 900 - k, after=kw.get("after") or [last] * (k + more))
    return out


class Binance:
    """Les quatre adresses que le radar lit, à l'heure clock[0] (ms) : jamais rien de plus récent. down : cryptos en panne ; late : retard des relevés."""
    def __init__(self, data: dict, clock: list):
        self.data, self.clock, self.fapi, self.calls, self.down, self.late = data, clock, self, [], set(), {}

    def get(self, path, p, weight=1, retries=1, floats=True):
        sym, now = p["symbol"], self.clock[0]
        self.calls.append((path.rsplit("/", 1)[1], sym, p.get("limit")))
        if sym in self.down or "tout" in self.down:
            raise RuntimeError("HTTP 503")
        d = self.data[sym]
        if path.endswith("klines"):
            rows = [r for r in d["k"] if r[0] <= min(p["endTime"], now)][-p["limit"]:]
            return [[r[0], *map(str, r[1:6]), r[0] + sw.H4 - 1, str(r[6]), 0, str(r[7]), "0", "0"] for r in rows]
        if path.endswith("fundingRate"):
            return [{"fundingTime": t, "fundingRate": str(x)} for t, x in d["fund"] if p["startTime"] <= t <= min(p["endTime"], now)][:p["limit"]]
        key, name = ("oi", "sumOpenInterest") if "openInterest" in path else ("ls", "longShortRatio")
        return [{"timestamp": t, name: str(v)} for t, v in sorted(d[key].items()) if now - 30 * DAY <= t and t + self.late.get(sym, 40_000) <= now][-p["limit"]:]
