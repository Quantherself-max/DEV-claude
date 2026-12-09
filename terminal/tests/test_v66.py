"""V66 : comptant contre perpétuels à court terme, toutes bourses (Binance, Coinbase, Bitstamp, Bybit, OKX ; BTC et SOL) : qui porte le prix
sur 15 min, 1 h et 4 h (part du mouvement expliquée par le flux net de chaque marché, minute par minute), entrées et sorties du comptant,
frise de 4 heures, depuis quand chaque marché achète ou vend. Les flux SOL des autres bourses ne vont qu'au moteur exact (rien dans l'onglet GEX)."""
from __future__ import annotations
import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path

import server
from data import cexflow
from ingest.hub import QuantHub
from quant import drivers as qd
from quant import flow as qflow
from quant.num import UNIT, units

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")
MIN = 60_000
NOW = 1_796_846_400_000 + 30_000           # 30 secondes dans la minute en cours


def market(leader: str, seed: int = 7, minutes: int = 300, late_coinbase: int | None = None):
    """Marché fabriqué où l'on SAIT qui porte le prix : à chaque minute, le prix bouge de (flux net du meneur) / 1 000 000 $ × 0,1 %,
    l'autre marché a un flux net au hasard, sans lien avec le prix. Binance comptant et perpétuel, Coinbase (comptant), Bybit (perpétuel)."""
    rnd = random.Random(seed)
    spot, perp, vf = qflow.TickCvd(MIN, 400), qflow.TickCvd(MIN, 400), qflow.VenueFlow(MIN, 400)
    cur = NOW - NOW % MIN
    px, basis = 100.0, 0.0
    for i in range(minutes):
        t = cur - (minutes - 1 - i) * MIN
        lead_net = rnd.gauss(0, 1_000_000)
        other = rnd.gauss(0, 1_000_000)
        s_net, p_net = (lead_net, other) if leader == "spot" else (other, lead_net)
        px *= 1 + 0.001 * lead_net / 1_000_000 + 0.0002                 # légère hausse de fond
        basis += (0.00002 if leader == "perp" else -0.00002) * px          # le levier tire : les perpétuels prennent de l'avance
        for src, net, p in ((spot, s_net * 0.6, px), (perp, p_net * 0.6, px + basis)):
            q = 10_000_000 / p
            src.add(t + 1000, units(f"{p:.4f}"), units(f"{q:.6f}"), 1)
            src.add(t + 2000, units(f"{p:.4f}"), units(f"{max(0.001, q - net / p):.6f}"), -1)
        for venue, net, p in (("coinbase", s_net * 0.4, px * 1.0001), ("bybit_perp", p_net * 0.4, px + basis)):
            if venue == "coinbase" and late_coinbase is not None and i < minutes - late_coinbase:
                continue
            q = 5_000_000 / p
            vf.add(venue, t + 1500, units(f"{p:.4f}"), units(f"{q:.6f}"), 1)
            vf.add(venue, t + 2500, units(f"{p:.4f}"), units(f"{max(0.001, q - net / p):.6f}"), -1)
    return spot, perp, vf


class LeadTest(unittest.TestCase):
    def test_who_explains_the_move(self):
        rnd = random.Random(1)
        s = [rnd.gauss(0, 1) for _ in range(60)]
        p = [rnd.gauss(0, 1) for _ in range(60)]
        r = [2 * a + 0.1 * rnd.gauss(0, 1) for a in s]
        L = qd.lead(r, s, p)
        self.assertGreater(L["spot"], 0.95)
        self.assertGreater(L["r2"], 0.9)
        L2 = qd.lead([2 * b for b in p], s, p)
        self.assertGreater(L2["perp"], 0.95)
        L3 = qd.lead([a + b for a, b in zip(s, p)], s, p)
        self.assertTrue(0.35 < L3["spot"] < 0.65)                            # les deux à parts égales
        self.assertIsNone(qd.lead(r[:5], s[:5], p[:5]))                     # trop peu de minutes
        self.assertIsNone(qd.lead(r, s, [0.0] * 60))                        # un marché sans flux : on ne compare pas

    def test_reading(self):
        L = {"spot": 0.8, "perp": 0.2, "r2": 0.4}
        R = qd.read(0.004, L, {"chg": -2.0}, 1e6, -1e6)
        self.assertEqual((R["driver"], R["dir"], R["label"], R["basisSays"]), ("spot", 1, "Hausse portée par le comptant", "spot"))
        self.assertEqual(R["check"], "l'écart perpétuel / comptant le confirme")
        R = qd.read(-0.004, {"spot": 0.2, "perp": 0.8, "r2": 0.4}, {"chg": 3.0}, 0, -1e6)
        self.assertEqual((R["driver"], R["label"], R["basisSays"]), ("perp", "Baisse portée par les perpétuels", "spot"))
        self.assertIn("plutôt le comptant", R["check"])
        self.assertEqual(qd.read(0.004, {"spot": 0.5, "perp": 0.5, "r2": 0.03}, None, 0, 0)["driver"], "none")       # R² trop faible
        self.assertEqual(qd.read(0.0001, L, None, 0, 0)["label"], "Prix plat : le comptant domine les flux")
        self.assertEqual(qd.read(0.004, None, None, 0, 0)["label"], "Hausse · qui mène : mesure en cours")       # rien de mesuré : on le dit
        self.assertEqual(qd.read(0.0008, L, None, 0, 0, qd.MOVE_BY[60])["label"], "Prix plat : le comptant domine les flux")   # 0,08 % en 1 h : plat
        self.assertEqual(qd.read(0.0008, L, None, 0, 0)["label"], "Hausse portée par le comptant")                            # 0,08 % en 5 min : une hausse


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spot_led = qd.build(NOW, *market("spot"))
        cls.perp_led = qd.build(NOW, *market("perp", seed=3))

    def test_the_leader_is_found(self):
        for k in ("1h", "4h"):
            w = self.spot_led["windows"][k]
            self.assertEqual((w["read"]["driver"], w["read"]["dir"]), ("spot", 1), k)
            self.assertGreater(w["lead"]["spot"], 0.8)
            self.assertEqual(self.perp_led["windows"][k]["read"]["driver"], "perp", k)
            self.assertEqual(self.perp_led["windows"][k]["read"]["basisSays"], "perp", k)     # le levier tire : écart dans le sens du mouvement
        self.assertIsNone(self.spot_led["windows"]["5m"]["lead"])            # 5 minutes : pas de régression
        self.assertEqual(self.spot_led["priceSrc"], "binance_perp")
        self.assertEqual(self.spot_led["basisSrc"], "binance")
        self.assertIsNotNone(self.spot_led["windows"]["1h"]["cbPremium"])    # Coinbase contre le comptant Binance

    def test_sums_are_exact_and_all_venues_count(self):
        spot, perp, vf = market("spot")
        D = qd.build(NOW, spot, perp, vf)
        w = D["windows"]["1h"]
        t0 = w["from"]
        want_buy = spot.window(t0, w["to"])["buyq"] + vf.venues["coinbase"].window(t0, w["to"])["buyq"]
        self.assertEqual(w["spot"]["buyUsd"], want_buy / qflow.QUNIT)
        self.assertEqual(w["minutes"], 60)
        ids = {v["id"] for v in w["venues"]}
        self.assertEqual(ids, {"binance_spot", "binance_perp", "coinbase", "bybit_perp"})
        self.assertAlmostEqual(sum(v["netUsd"] for v in w["venues"] if v["market"] == "spot"), w["spot"]["netUsd"], places=3)
        self.assertEqual(D["prev1h"]["to"], t0)                              # l'heure d'avant s'arrête où la dernière heure commence

    def test_timeline_and_since(self):
        D = self.spot_led
        T = D["timeline"]
        self.assertEqual(len(T), 48)
        self.assertTrue(all(x[0] % (5 * MIN) == 0 for x in T))               # tranches calées sur l'horloge
        self.assertEqual(T[-1][0], NOW - NOW % (5 * MIN))                     # la dernière tranche est celle en cours
        f = D["flips"]["spot"]
        self.assertIn(f["sign"], (-1, 0, 1))
        roll = sum(x[1] for x in T[-3:])
        self.assertAlmostEqual(f["net15"], roll, places=3)
        if f["since"] is not None:
            i = [x[0] for x in T].index(f["since"])
            prev = sum(x[1] for x in T[max(0, i - 3):i])
            self.assertNotEqual((prev > 0) - (prev < 0), f["sign"])         # juste avant « depuis », le sens était autre

    def test_late_venue_is_marked(self):
        D = qd.build(NOW, *market("spot", late_coinbase=30))
        cb = next(v for v in D["windows"]["1h"]["venues"] if v["id"] == "coinbase")
        self.assertTrue(cb["partial"])
        self.assertIsNotNone(cb["since"])
        cb15 = next(v for v in D["windows"]["15m"]["venues"] if v["id"] == "coinbase")
        self.assertFalse(cb15["partial"])                                     # lue sur toute la fenêtre de 15 minutes

    def test_without_binance(self):
        spot, perp, vf = market("spot")
        D = qd.build(NOW, qflow.TickCvd(MIN, 10), qflow.TickCvd(MIN, 10), vf)  # Binance absent : autres bourses seulement
        self.assertEqual(D["priceSrc"], "bybit_perp")
        self.assertIsNone(D["basisSrc"])                                      # pas de paire perpétuel / comptant sur une même bourse
        json.dumps(D)


class FeedsTest(unittest.TestCase):
    def feeds(self, symbols=("BTCUSDT", "SOLUSDT")):
        f = cexflow.CexFeeds(cexflow.CexFlow(), symbols=symbols)
        got, fills = [], []
        f.tap = lambda *a: got.append(a)
        f.flow.fill = lambda *a, **k: fills.append(a)
        return f, got, fills

    def test_sol_goes_to_the_engine_only(self):
        f, got, fills = self.feeds()
        f.on_coinbase(json.dumps({"type": "match", "product_id": "SOL-USD", "side": "sell", "size": "5.89321942", "price": "61.2", "time": "2026-12-09T19:52:22.104000Z"}))
        f.on_bitstamp(json.dumps({"event": "trade", "channel": "live_trades_solusd", "data": {"amount": 1, "amount_str": "1.00000", "price": 61.185,
                                                                                          "price_str": "61.185", "type": 0, "microtimestamp": "1796845822408000"}}))
        f.on_bybit(json.dumps({"topic": "publicTrade.SOLUSDT", "data": [{"T": 1796845822383, "S": "Buy", "v": "60.2", "p": "61.160"}]}), "perp")
        f.on_okx(json.dumps({"arg": {"channel": "trades"}, "data": [{"instId": "SOL-USDT-SWAP", "px": "61.15", "sz": "3.5", "side": "sell", "ts": "1796845822000"},
                                                                   {"instId": "SOL-USD-SWAP", "px": "61.15", "sz": "7", "side": "buy", "ts": "1796845822001"},
                                                                   {"instId": "SOL-USDT", "px": "61.16", "sz": "2", "side": "buy", "ts": "1796845822002"}]}))
        self.assertEqual(fills, [])                                           # l'onglet GEX (BTC) ne reçoit rien du SOL
        self.assertEqual(got[0], ("coinbase", 1796845942104, "61.2", "5.89321942", 1, None, "SOLUSDT"))   # vendeur affiché touché : achat au marché
        self.assertEqual(got[1], ("bitstamp", 1796845822408, "61.185", "1.00000", 1, None, "SOLUSDT"))
        self.assertEqual(got[2], ("bybit_perp", 1796845822383, "61.160", "60.2", 1, None, "SOLUSDT"))
        self.assertEqual(got[3], ("okx_perp", 1796845822000, "61.15", "3.5", -1, None, "SOLUSDT"))    # 1 contrat = 1 SOL
        self.assertEqual(got[4], ("okx_perp", 1796845822001, "61.15", None, 1, "70", "SOLUSDT"))       # 1 contrat = 10 dollars
        self.assertEqual(got[5], ("okx_spot", 1796845822002, "61.16", "2", 1, None, "SOLUSDT"))

    def test_btc_unchanged_and_sol_ignored_without_the_pair(self):
        f, got, fills = self.feeds(("BTCUSDT",))
        f.on_coinbase(json.dumps({"type": "match", "product_id": "SOL-USD", "side": "sell", "size": "1", "price": "61", "time": "2026-12-09T19:52:22Z"}))
        f.on_bybit(json.dumps({"topic": "publicTrade.SOLUSDT", "data": [{"T": 1, "S": "Buy", "v": "1", "p": "61"}]}), "spot")
        self.assertEqual((got, fills), ([], []))
        f.on_coinbase(json.dumps({"type": "match", "product_id": "BTC-USD", "side": "buy", "size": "0.5", "price": "90000", "time": "2026-12-09T19:52:22Z"}))
        self.assertEqual((len(got), len(fills)), (1, 1))                     # BTC : comme avant, GEX et moteur
        self.assertEqual(len(got[0]), 6)

    def test_subscriptions(self):
        f, _, _ = self.feeds()

        class C:
            def __init__(self):
                self.sent = []

            def send_text(self, t):
                self.sent.append(json.loads(t))
        c = C()
        f._open_coinbase(c)
        f._open_bitstamp(c)
        f._open_bybit(c, "spot")
        f._open_okx(c)
        self.assertEqual(c.sent[0]["product_ids"], ["BTC-USD", "SOL-USD"])
        self.assertEqual([m["data"]["channel"] for m in c.sent[1:3]], ["live_trades_btcusd", "live_trades_solusd"])
        self.assertEqual(c.sent[3]["args"], ["publicTrade.BTCUSDT", "publicTrade.SOLUSDT"])
        okx = [a.get("instId") for a in c.sent[4]["args"]]
        for i in ("BTC-USDT-SWAP", "SOL-USDT-SWAP", "SOL-USD-SWAP", "SOL-USDT"):
            self.assertIn(i, okx)


class HubTest(unittest.TestCase):
    def test_other_venues_count_per_pair_even_tab_closed(self):
        hub = QuantHub(["BTCUSDT", "SOLUSDT"], now=lambda: NOW / 1000)
        hub.autostart = False
        self.assertFalse(hub.active)
        hub.on_venue_trade("coinbase", NOW - 5 * MIN, "61.2", "10", 1, None, "SOLUSDT")
        hub.on_venue_trade("coinbase", NOW - 5 * MIN, "90000", "1", -1)                    # sans paire : le BTC, comme avant
        hub.on_venue_trade("coinbase", NOW - 5 * MIN, "1", "1", 1, None, "PUMPUSDT")       # paire non suivie : ignorée
        sol = hub.vflows["SOLUSDT"].venues["coinbase"].window(NOW - 10 * MIN, NOW)
        btc = hub.vflows["BTCUSDT"].venues["coinbase"].window(NOW - 10 * MIN, NOW)
        self.assertEqual((sol["buyq"], btc["sellq"]), (units("61.2") * units("10"), units("90000") * UNIT))
        self.assertIs(hub.venues, hub.vflows["BTCUSDT"])
        self.assertNotIn("PUMPUSDT", hub.vflows)


class PageTest(unittest.TestCase):
    def test_wired(self):
        q = read("qtab.js")
        for s in ("function driversCard(d)", "function spotFlowCard(d)", "function timelineCard(d)", "'Qui porte le prix · 1 h'", "data-qspw=",
                  "row(driversCard(d)) + row(spotFlowCard(d), timelineCard(d))", "function spMore(d)"):
            self.assertIn(s, q, s)
        self.assertIn(".qflowb{", read("style.css"))
        h = (ROOT / "ingest" / "hub.py").read_text(encoding="utf-8")
        self.assertIn('out["drivers"] = qdrivers.build(now, spot, perp, self.vflows.get(s))', h)
        self.assertIn("symbols=cfg.symbols)", (ROOT / "server.py").read_text(encoding="utf-8"))

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (66, 66))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[6-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        self.assertEqual(subprocess.run(["node", "--check", str(WEB / "qtab.js")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
