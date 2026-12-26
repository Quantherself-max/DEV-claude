"""Faux Hyperliquid pour « Mes trades » (tests) : un marché et une personne inventés, reproductibles, avec les mêmes chemins, champs et textes que les vraies
réponses : exécutions, funding, ordres, positions, portefeuille, bougies."""
from __future__ import annotations

import json
import math
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOUR, DAY, GRID = 3_600_000, 86_400_000, 300_000
STEPS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": HOUR, "4h": 4 * HOUR, "1d": DAY}
ME = "0x" + "ab12" * 10
s = lambda x: f"{x:.10f}".rstrip("0").rstrip(".") if x else "0.0"


class Market:
    """Prix inventés, un point toutes les cinq minutes ; entre deux points, une ligne droite."""

    def __init__(self, now: int, days: int = 130, coins=None, seed: int = 5):
        self.t0 = (now - days * DAY) // DAY * DAY
        self.now, self.p = now, {}
        for i, (c, (px, vol)) in enumerate((coins or {"BTC": (62_000.0, 0.025), "ETH": (2_600.0, 0.035), "SOL": (150.0, 0.045), "HYPE": (28.0, 0.055)}).items()):
            rnd, n, L = random.Random(seed * 100 + i), (now - self.t0) // GRID + 2, [math.log(px)]
            sd, drift = vol / math.sqrt(288), 0.0
            for k in range(n):
                if k % 1440 == 0:
                    drift = rnd.gauss(0, vol / 1100)
                L.append(L[-1] + drift + rnd.gauss(0, sd))
            self.p[c] = [math.exp(x) for x in L]

    def px(self, coin: str, t: int) -> float:
        k, r = divmod(max(0, t - self.t0), GRID)
        L = self.p[coin]
        k = min(k, len(L) - 2)
        return L[k] + (L[k + 1] - L[k]) * r / GRID

    def bars(self, coin: str, step: str, a: int, b: int) -> list:
        size, out = STEPS[step], []
        t = max(a // size * size, self.t0, (self.now // size - 4999) * size)
        while t <= min(b, self.now):
            end = min(t + size, self.now)
            pts = [self.px(coin, t), self.px(coin, end)] + ([self.p[coin][k] for k in range((t - self.t0) // GRID + 1, min((end - self.t0) // GRID + 1, len(self.p[coin])))] if size > GRID else [])
            out.append({"t": t, "T": t + size - 1, "s": coin, "i": step, "o": s(pts[0]), "c": s(pts[1]), "h": s(max(pts)), "l": s(min(pts)), "v": "1.0", "n": 1})
            t += size
        return out


class Account:
    """Une personne inventée : ses ordres s'exécutent au prix du marché inventé."""

    def __init__(self, market: Market, user: str = ME, fee: float = 0.00045):
        self.m, self.user, self.fee = market, user, fee
        self.fills, self.orders, self.funding, self.pos, self.oid, self.tid = [], [], [], {}, 1000, 5000
        self.role, self.subs, self.live, self.spot = {"role": "user"}, [], [], []

    def _fill(self, coin, t, side, sz, px, oid, taker=True, liq=False, parts=1):
        q, e = self.pos.get(coin, (0.0, 0.0))
        shuts = q * side < 0
        for _ in range(parts):
            z = sz / parts
            pnl = z * (px - e) * (1 if q > 0 else -1) if shuts else 0.0
            self.tid += 1
            word = ("Close Long" if q > 0 else "Close Short") if shuts else ("Open Long" if side > 0 else "Open Short")
            x = {"coin": coin, "px": s(px), "sz": s(z), "side": "B" if side > 0 else "A", "time": int(t), "startPosition": s(q), "dir": ("Liquidated Cross Long" if q > 0 else "Liquidated Cross Short") if liq else word, "closedPnl": s(pnl),
                 "hash": "0x0", "oid": oid, "crossed": taker, "fee": s(z * px * self.fee), "tid": self.tid, "feeToken": "USDC", "twapId": None}
            if liq:
                x["liquidation"] = {"liquidatedUser": self.user, "markPx": s(px), "method": "market"}
            self.fills.append(x)
            e = (abs(q) * e + z * px) / (abs(q) + z) if not shuts else e
            q = round(q + side * z, 10)
        self.pos[coin] = (q, e) if abs(q) > 1e-9 else (0.0, 0.0)

    def order(self, coin, side, kind, t, done, status, sz=0.0, trig=0.0, shuts=False):
        self.oid += 1
        self.orders.append({"order": {"coin": coin, "side": "B" if side > 0 else "A", "limitPx": s(trig or 1.0), "sz": "0.0", "oid": self.oid, "timestamp": int(t), "triggerCondition": f"Price below {trig}" if trig else "N/A", "isTrigger": bool(trig),
                                      "triggerPx": s(trig), "children": [], "isPositionTpsl": False, "reduceOnly": shuts, "orderType": kind, "origSz": s(sz), "tif": None, "cloid": None}, "status": status, "statusTimestamp": int(done)})
        return self.oid

    def trade(self, coin, side, t0, t1=None, usd=1000.0, adds=(), stop=None, goal=None, how="Market", parts=1, liq=False, px=None):
        """Ouvre en t0, renforce en adds [(heure, dollars)], ferme en t1 (None : reste ouvert). stop et goal : prix des ordres posés."""
        p0 = self.m.px(coin, t0)
        total = usd / p0
        self._fill(coin, t0, side, total, p0, self.order(coin, side, "Market", t0, t0, "filled", total), parts=parts)
        for t, u in adds:
            p = self.m.px(coin, t)
            self._fill(coin, t, side, u / p, p, self.order(coin, side, "Limit", t - HOUR // 2, t, "filled", u / p), taker=False)
            total += u / p
        for kind, trig in (("Stop Market", stop), ("Take Profit Market", goal)):
            if trig and t1 and how != kind:
                self.order(coin, -side, kind, t0 + 1000, t1 + 500, "canceled", total, trig, True)
            elif trig and not t1:
                k = self.order(coin, -side, kind, t0 + 1000, t0 + 1000, "open", total, trig, True)
                self.live.append({**self.orders[-1]["order"], "oid": k})
        end = t1 or self.m.now
        q = side * total
        for h in range(t0 // HOUR + 1, (end - 1) // HOUR + 1):            # funding de chaque heure, payé par les achats
            v = -q * self.m.px(coin, h * HOUR) * 1.25e-5
            self.funding.append({"time": h * HOUR + 60, "hash": "0x0", "delta": {"type": "funding", "coin": coin, "usdc": s(v), "szi": s(q), "fundingRate": "0.0000125", "nSamples": None}})
        if t1:
            trig = {"Stop Market": stop, "Take Profit Market": goal}.get(how, 0.0) or 0.0
            k = 0 if liq else self.order(coin, -side, how, t0 + 1000 if trig else t1, t1, "filled", total, trig, True)
            self._fill(coin, t1, -side, abs(self.pos[coin][0]), px or self.m.px(coin, t1), k or 999, liq=liq, parts=parts)

    def answer(self, d: dict):
        k, now = d.get("type"), self.m.now
        F = sorted(self.fills + self.spot, key=lambda f: (f["time"], f["tid"]))
        if k == "candleSnapshot":
            r = d["req"]
            return self.m.bars(r["coin"], r["interval"], r["startTime"], r["endTime"]) if r["coin"] in self.m.p else None
        if str(d.get("user", "")).lower() != self.user:
            return {"role": "missing"} if k == "userRole" else [] if k not in ("clearinghouseState", "subAccounts") else None if k == "subAccounts" else {"marginSummary": {"accountValue": "0.0"}, "assetPositions": [], "time": now}
        if k == "userRole":
            return self.role
        if k == "userFills":
            return group(F[-2000:])[::-1] if d.get("aggregateByTime") else F[-2000:][::-1]
        if k == "userFillsByTime":
            L = [f for f in F if f["time"] >= d["startTime"]][:2000]
            return group(L) if d.get("aggregateByTime") else L
        if k == "userFunding":
            return sorted((x for x in self.funding if x["time"] >= d["startTime"]), key=lambda x: x["time"])[:500]
        if k == "historicalOrders":
            return sorted(self.orders, key=lambda x: -x["statusTimestamp"])[:2000]
        if k == "frontendOpenOrders":
            return self.live if not d.get("dex") else []
        if k == "subAccounts":
            return self.subs or None
        if k == "clearinghouseState":
            A = []
            for c, (q, e) in self.pos.items():
                if q and (c.split(":")[0] if ":" in c else "") == (d.get("dex") or ""):
                    p = self.m.px(c, now)
                    paid = -sum(float(x["delta"]["usdc"]) for x in self.funding if x["delta"]["coin"] == c and x["time"] >= max(f["time"] for f in F if f["coin"] == c and float(f["startPosition"]) == 0))
                    A.append({"type": "oneWay", "position": {"coin": c, "szi": s(q), "leverage": {"type": "cross", "value": 5}, "entryPx": s(e), "positionValue": s(abs(q) * p), "unrealizedPnl": s(q * (p - e)), "returnOnEquity": "0.0",
                                                             "liquidationPx": s(e * (1 - math.copysign(0.18, q))), "marginUsed": s(abs(q) * p / 5), "maxLeverage": 40, "cumFunding": {"allTime": s(paid), "sinceOpen": s(paid), "sinceChange": "0.0"}}})
            return {"marginSummary": {"accountValue": "5000.0", "totalNtlPos": "0.0", "totalRawUsd": "0.0", "totalMarginUsed": "0.0"}, "assetPositions": A, "time": now}
        if k == "portfolio":
            un = sum(q * (self.m.px(c, now) - e) for c, (q, e) in self.pos.items() if q)
            tot = sum(float(f["closedPnl"]) - float(f["fee"]) for f in self.fills) + sum(float(x["delta"]["usdc"]) for x in self.funding) + un
            H = {"accountValueHistory": [[now - DAY, "4900.0"], [now, "5000.0"]], "pnlHistory": [[now - DAY, "0.0"], [now, s(tot)]], "vlm": "1.0"}
            return [[n, H] for n in ("day", "week", "month", "allTime", "perpDay", "perpWeek", "perpMonth", "perpAllTime")]
        return []


def group(L: list) -> list:
    """aggregateByTime : les exécutions d'un même ordre à la même milliseconde n'en font qu'une."""
    out = {}
    for f in L:
        k = (f["time"], f["oid"], f["coin"], f["dir"])
        if k in out:
            g = out[k]
            for n in ("sz", "closedPnl", "fee"):
                g[n] = s(float(g[n]) + float(f[n]))
        else:
            out[k] = dict(f)
    return list(out.values())


def habits(m: Market, n: int = 70, seed: int = 11) -> Account:
    """Une personne inventée avec des défauts : elle coupe ses gains vite, renforce en perte, et tient ses pertes trop longtemps."""
    a, rnd, t = Account(m), random.Random(seed), m.t0 + 4 * DAY
    coins = list(m.p)
    for i in range(n):
        c, side, usd = rnd.choice(coins), 1 if rnd.random() < 0.6 else -1, rnd.choice((800, 1000, 1200, 2500))
        p0, end, adds, how = m.px(c, t), None, [], "Market"
        cap = p0 * (1 - side * 0.05) if i % 5 == 0 else None
        e = p0
        for h in range(1, 24 * 9):
            u = t + h * HOUR
            if u > m.now - 2 * DAY:
                break
            g = (m.px(c, u) / e - 1) * side
            if cap and (m.px(c, u) - cap) * side <= 0:
                end, how = u, "Stop Market"
                break
            if g >= 0.022:
                end = u
                break
            if g <= -0.04 and len(adds) < 2 and i % 3 == 0:
                adds.append((u, usd))
                e = (e + m.px(c, u)) / 2
        end = end or min(t + 24 * 9 * HOUR, m.now - 2 * DAY)
        if end <= t:
            break
        a.trade(c, side, t, end, usd, adds, stop=cap, how=how, parts=rnd.choice((1, 2)))
        t = end + int(rnd.choice((0.4, 5, 14, 30)) * HOUR)
        if t > m.now - 3 * DAY:
            break
    return a


class Server:
    def __init__(self, account: Account):
        self.a, self.calls, self.fail = account, [], None
        me = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.calls.append(d)
                bad = me.fail(d) if me.fail else None
                raw = b"null" if bad else json.dumps(me.a.answer(d)).encode()
                self.send_response(bad or 200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.http.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()
