"""Faux Hyperliquid (tests) : mêmes chemins, mêmes noms de champs et mêmes textes que les vraies réponses. Un petit marché inventé, reproductible."""
from __future__ import annotations
import gzip
import json
import math
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from data.ws import OP_TEXT

HOUR = 3_600_000


def state(value, positions, t=0):
    """Réponse de clearinghouseState. positions : [(paire, taille, entrée, liquidation, levier, funding payé depuis l'ouverture)]."""
    f = lambda x: None if x is None else f"{x:.10f}".rstrip("0").rstrip(".")
    return {"marginSummary": {"accountValue": f(value), "totalNtlPos": "0.0", "totalRawUsd": "0.0", "totalMarginUsed": "0.0"}, "crossMaintenanceMarginUsed": "0.0",
            "withdrawable": "0.0", "time": int(t),
            "assetPositions": [{"type": "oneWay", "position": {
                "coin": c, "szi": f(q), "leverage": {"type": "cross", "value": lev}, "entryPx": f(e), "positionValue": f(abs(q) * e), "unrealizedPnl": "0.0",
                "returnOnEquity": "0.0", "liquidationPx": f(liq), "marginUsed": "0.0", "maxLeverage": 40,
                "cumFunding": {"allTime": f(paid), "sinceOpen": f(paid), "sinceChange": "0.0"}}} for c, q, e, liq, lev, paid in positions]}


def order(coin, side, px, sz, kind="Stop Market", whole=False, reduce=True, trigger=True):
    return {"coin": coin, "side": side, "limitPx": str(px), "sz": str(sz), "oid": 1, "timestamp": 0, "triggerCondition": f"Price below {px}" if trigger else "N/A",
            "isTrigger": trigger, "triggerPx": str(px) if trigger else "0.0", "children": [], "isPositionTpsl": whole, "reduceOnly": reduce, "orderType": kind,
            "origSz": str(sz), "tif": None, "cloid": None}


class World:
    """n comptes ; value : dollars gagnés ou perdus en 24 h, c'est ce qui annonce les grosses positions, comme en vrai. coins : {paire: (prix, pièces
    ouvertes d'un côté, funding de l'heure)} ; la bourse, elle, publie le total des deux côtés."""

    def __init__(self, n=400, coins=None, seed=7, now=None, hist=None, shift=None):
        self.coins = coins or {"BTC": (50_000.0, 0.0, 1.25e-5), "SOL": (90.0, 0.0, -0.8e-5)}
        self.now = now or time.time
        rnd, self.acc, self.orders, self.value = random.Random(seed), {}, {}, {}
        shift = shift or {}
        for i in range(n):
            a = "0x" + f"{rnd.getrandbits(160):040x}"
            v = 60e6 * (i + 1) ** -1.05
            pos = []
            for c, (px, _, f) in self.coins.items():
                if rnd.random() < 0.55:
                    continue
                s = 1 if rnd.random() < 0.5 else -1
                age = 900 ** (rnd.random() ** 0.5)
                e = hist(c, age, rnd) if hist else px * math.exp(rnd.gauss(shift.get(c, 0.0), 0.035))
                lev = rnd.choice((2, 3, 5, 10, 20, 40))
                liq = e * (1 - s * (0.97 / lev))
                if s * (px - liq) <= 0.004 * px:
                    continue
                q = s * v * rnd.uniform(0.2, 2.0) * min(1.0, lev / 5) / px
                if lev == 2 and s > 0:
                    liq = None                                            # la bourse n'en donne pas quand il est hors d'atteinte
                paid = q * px * f * int(age) if not hist else q * hist.paid(c, age)
                pos.append((c, q, e, liq, lev, paid))
                if rnd.random() < 0.35:
                    st = e * (1 - s * rnd.uniform(0.01, 0.06))
                    if s * (px - st) > 0.003 * px:
                        self.orders.setdefault(a, []).append(order(c, "A" if s > 0 else "B", round(st, 6), "0.0" if rnd.random() < 0.5 else round(abs(q) / 2, 6), whole=True))
                self.orders.setdefault(a, []).append(order(c, "A" if s > 0 else "B", round(px * (1 + s * 0.08), 6), "0.0", "Take Profit Market", whole=True))
            self.acc[a], self.value[a] = pos, v
        both = {c: sum(abs(p[1]) for L in self.acc.values() for p in L if p[0] == c) for c in self.coins}
        self.coins = {c: (px, oi or both[c] / 2 * 1.05, f) for c, (px, oi, f) in self.coins.items()}
        self.hist = hist

    def board(self):
        """Classement : une ligne par compte, dans un ordre quelconque, comme le vrai fichier. La valeur du compte ne dit rien de ses positions."""
        rnd = random.Random(4)
        w = lambda v: [["day", {"pnl": f"{rnd.choice((v, -v)):.6f}", "roi": "0.01", "vlm": "2.0"}]] + [[k, {"pnl": f"{rnd.uniform(-9e7, 9e7):.6f}", "roi": "0.01", "vlm": "2.0"}] for k in ("week", "month", "allTime")]
        rows = [{"ethAddress": a, "accountValue": f"{rnd.uniform(0, 9e7):.6f}", "windowPerformances": w(v), "prize": 0, "displayName": None} for a, v in self.value.items()]
        random.Random(3).shuffle(rows)
        return json.dumps({"leaderboardRows": rows}, indent=2).encode()             # mis en page, comme le vrai

    def answer(self, d):
        t, now = d.get("type"), self.now()
        if t == "clearinghouseState":
            return state(self.value.get(d["user"], 0.0), self.acc.get(d["user"], []), now * 1000)
        if t == "frontendOpenOrders":
            return self.orders.get(d["user"], [])
        if t == "metaAndAssetCtxs":
            return [{"universe": [{"name": c, "szDecimals": 2, "maxLeverage": 40, "marginTableId": 1} for c in self.coins]},
                    [{"markPx": str(px), "midPx": str(px), "oraclePx": str(px), "openInterest": str(2 * oi), "funding": str(f), "dayNtlVlm": "0", "premium": "0"} for px, oi, f in self.coins.values()]]
        if t == "fundingHistory":
            a, b = d["startTime"], int(now * 1000)
            hours = range(-(-a // HOUR) * HOUR, b, HOUR)[:500]
            rate = (lambda h: self.hist.rate(d["coin"], h)) if self.hist else (lambda h: self.coins[d["coin"]][2])
            return [{"coin": d["coin"], "fundingRate": f"{rate(h):.10f}", "premium": "0.0", "time": h + 37} for h in hours]
        return None


class FakeHyper:
    """Serveur : POST /info et GET /leaderboard. asked : demandes reçues ; refuse : prochains statuts à rendre à la place d'une réponse."""

    def __init__(self, world, delay=0.0, zipped=True, per_min=None):
        self.world, self.asked, self.refuse, self.conns, me = world, [], [], set(), self
        self.lock, self.slot = threading.Lock(), {}
        weight = {"clearinghouseState": 2}

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            wbufsize = 65_536                                             # en-têtes et contenu dans le même paquet, comme un vrai serveur

            def log_message(self, *a):
                pass

            def _send(self, code, raw, zipit=False):
                if zipit:
                    raw = gzip.compress(raw, 1)
                self.send_response(code)
                if zipit:
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._send(200, me.world.board(), zipped)

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with me.lock:
                    me.asked.append((time.time(), d))
                    me.conns.add(self.client_address)
                    m = int(time.time() // 60)
                    me.slot[m] = me.slot.get(m, 0) + weight.get(d["type"], 20)
                    code = me.refuse.pop(0) if me.refuse else 429 if per_min and me.slot[m] > per_min else 200
                if delay:
                    time.sleep(delay)
                got = me.world.answer(d) if code == 200 else None
                self._send(code, json.dumps(got).encode() if code == 200 else b"", zipped and code == 200)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def count(self, kind):
        with self.lock:
            return sum(1 for _, d in self.asked if d["type"] == kind)

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def trade(coin, px, sz, buyer, seller, t=0):
    return json.dumps({"channel": "trades", "data": [{"coin": coin, "side": "B", "px": str(px), "sz": str(sz), "time": int(t), "hash": "0x0", "tid": 1, "users": [buyer, seller]}]})


def feed_script(world, gap=0.2, seed=5):
    """Direct des transactions pour tests/fakews.FakeWSServer : des comptes au hasard, surtout les gros."""
    def run(path, send, alive, sock):
        rnd, users = random.Random(seed), list(world.acc)
        while alive():
            c = rnd.choice(list(world.coins))
            a, b = users[int(len(users) * rnd.random() ** 3)], users[int(len(users) * rnd.random() ** 3)]
            px = world.coins[c][0]
            send(OP_TEXT, trade(c, px, 30_000 / px, a, b, world.now() * 1000).encode())
            time.sleep(gap)
    return run
