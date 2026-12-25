"""Suivi des idées des versions d'avant (deux objectifs, 7 jours au plus) : le terminal n'en crée plus, mais celles du journal gardent leur règle.
Les idées de la V72 ont leurs propres tests (test_v72_bureau.py)."""
from __future__ import annotations
import tempfile
import unittest

from alerts.trades import TradeDesk
from config import Config
from tests.anciennes import H, M5, MON, Phone, idea, put

FakeNotifier = Phone


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(source="binance", data_dir=self.tmp.name, signal_direction="both")
        self.n = Phone()
        self.desk = TradeDesk(self.cfg, self.n)

    def tearDown(self):
        self.tmp.cleanup()

    # ---------- vie de l'idee ----------
    def create(self, **kw):
        return put(self.desk, idea(**kw), MON)

    def candles(self, start, rows):
        return [(start + k * M5, h, l, c) for k, (h, l, c) in enumerate(rows)]

    def test_limit_fill_then_targets(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(101.0, 100.5, 100.8)]), t0 + M5)
        self.assertEqual(tr["status"], "pending")
        self.desk.track("BTCUSDT", self.candles(t0 + M5, [(100.8, 99.9, 100.2)]), t0 + 2 * M5)
        self.assertEqual(tr["status"], "active")
        self.assertIn("exécuté", self.n.sent[-1])
        self.desk.track("BTCUSDT", self.candles(t0 + 2 * M5, [(104.2, 100.0, 104.0)]), t0 + 3 * M5)
        self.assertEqual(tr["status"], "tp1")
        self.assertIn("Objectif 1 atteint", self.n.sent[-1])
        self.assertIn("remonte ton stop", self.n.sent[-1])
        self.desk.track("BTCUSDT", self.candles(t0 + 3 * M5, [(108.5, 104.0, 108.2)]), t0 + 4 * M5)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "tp2"))
        self.assertIn("Objectif 2", self.n.sent[-1])

    def test_stop_after_fill(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(100.5, 99.5, 100.0), (100.2, 99.0, 99.2), (99.0, 97.9, 98.2)]), t0 + 4 * M5)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "stop"))
        self.assertIn("Stop touché", self.n.sent[-1])

    def test_fill_and_stop_in_the_same_candle_is_a_stop(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(100.6, 97.5, 98.0)]), t0 + M5)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "stop"))

    def test_target_in_the_fill_candle_is_ignored(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(105.0, 99.5, 104.5)]), t0 + M5)
        self.assertEqual(tr["status"], "active")                        # execute, mais l'objectif n'est pas compte dans la meme bougie

    def test_breakeven_after_first_target(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(100.4, 99.8, 100.0), (104.5, 100.0, 104.0), (104.0, 99.9, 100.1)]), t0 + 4 * M5)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "tp1_be"))

    def test_missed_when_the_target_is_reached_without_fill(self):
        tr = self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(101.0, 100.5, 100.8), (104.5, 101.0, 104.0)]), t0 + 3 * M5)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "missed"))
        self.assertIn("Retire ton ordre", self.n.sent[-1])

    def test_expiry_of_a_pending_order(self):
        tr = self.create()
        self.desk.track("BTCUSDT", [], MON + 49 * H)
        self.assertEqual((tr["status"], tr["result"]), ("closed", "expired"))

    def test_candles_before_creation_are_ignored(self):
        tr = self.create()
        self.desk.track("BTCUSDT", self.candles(MON - 6 * M5, [(100.0, 90.0, 95.0)] * 3), MON + M5)
        self.assertEqual(tr["status"], "pending")

    def test_market_entry_is_active_immediately(self):
        tr = self.create(etype="marché", kind="reprise")
        self.assertEqual(tr["status"], "active")
        self.assertEqual(tr["filledAt"], MON)

    def test_short_trade(self):
        tr = self.create(side="short", entry=100.0, stop=102.0, tp1=96.0, tp2=92.0)
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(100.2, 99.0, 99.5), (99.5, 95.5, 96.0)]), t0 + 3 * M5)
        self.assertEqual(tr["status"], "tp1")

    # ---------- persistance et statistiques ----------
    def test_persistence_and_stats(self):
        self.create()
        t0 = MON + M5
        self.desk.track("BTCUSDT", self.candles(t0, [(100.4, 99.8, 100.0), (99.9, 97.5, 98.0)]), t0 + 3 * M5)
        again = TradeDesk(self.cfg, FakeNotifier())
        self.assertEqual(len(again.trades), 1)
        self.assertEqual(again.trades[0]["result"], "stop")
        st = again.stats()
        self.assertEqual((st["ideas"], st["executed"], st["stop"]), (1, 1, 1))
        self.assertAlmostEqual(st["r"], -1.0)
        pub = again.public(MON + H)
        self.assertEqual((pub["trades"][0]["symbol"], pub["trades"][0]["solo"], pub["pace"]["sent"]), ("BTCUSDT", False, 0))      # hors du rythme de la V72
        self.assertNotIn("text", pub["trades"][0])
        self.assertIsNone(again.bias(MON + H))

    def test_open_ideas_of_both_directions(self):
        self.create()
        put(self.desk, idea("SOLUSDT", "short", entry=60.0, stop=61.0, tp1=57.0, tp2=55.0), MON + H)
        b = self.desk.public(MON + 3 * H)["bias"]
        self.assertEqual((b["side"], b["mixed"], {(o["symbol"], o["side"]) for o in b["open"]}), ("short", True, {("BTCUSDT", "long"), ("SOLUSDT", "short")}))

    def test_alert_outcome_is_tracked_silently(self):
        tr = put(self.desk, idea(side="short", entry=110.0, stop=112.0, tp1=106.0, tp2=102.0, etype="marché"), MON, mode="alerte", n=None)
        self.desk.track("BTCUSDT", [(MON + M5, 110.5, 105.5, 106.0)], MON + 2 * M5)
        self.assertEqual(self.n.sent, [])                                       # pas de message de suivi pour une alerte
        h = self.desk.history(MON + 3 * M5)
        row = next(r for r in h["trades"] if r["id"] == tr["id"])
        self.assertTrue(row["verdict"])                                         # le prix a baisse jusqu'au premier objectif : l'alerte avait raison
        self.assertIsNone(row["r"])
        self.assertEqual((h["stats"]["alerts"]["right"], h["stats"]["ideas"]), (1, 0))

    def test_history_rows_have_results(self):
        tr = self.create(etype="marché")
        self.desk.track("BTCUSDT", [(MON + M5, 101.0, 97.5, 98.0)], MON + 2 * M5)
        row = self.desk.history(MON + 3 * M5)["trades"][0]
        self.assertEqual((row["id"], row["r"], row["resultText"]), (tr["id"], -1.0, "stop touché"))
        self.assertIn("Idée de trade", row["text"])


if __name__ == "__main__":
    unittest.main()
