"""V25.2 : « couverture », une idée envoyée dans l'autre sens pendant une idée en cours. La V72 n'en envoie plus (toutes les idées ouvertes vont dans le même
sens), mais le journal garde celles d'avant : leur récit, leur catégorie, et la mesure sur l'historique avec BTC et SOL rejoués ensemble."""
from __future__ import annotations
import tempfile
import unittest

from alerts.trades import TradeDesk, r_of
from config import Config
from engine import sigtest
from engine.atr import Candle
from tests.anciennes import H, M5, MON, Phone, idea, put


def sol(side, entry, stop, tp1, etype="limite"):
    return idea("SOLUSDT", side, 75.0, entry, stop, tp1, None, f"{side}{entry}", etype=etype)


class HedgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(source="binance", data_dir=self.tmp.name, signal_direction="both")
        self.n = Phone()
        self.desk = TradeDesk(self.cfg, self.n)
        self.long_ = put(self.desk, sol("long", 150.0, 146.0, 158.0), MON)
        self.desk.track("SOLUSDT", [(MON + M5, 150.5, 149.9, 150.2)], MON + 2 * M5)
        self.assertEqual(self.long_["status"], "active")

    def tearDown(self):
        self.tmp.cleanup()

    def hedge(self):
        o = self.long_
        return put(self.desk, sol("short", 152.5, 155.0, 145.0, "marché"), MON + 13 * H, hedgeOf=[{k: o[k] for k in ("id", "symbol", "side", "created", "status")}])

    def test_both_live_their_own_life(self):
        tr = self.hedge()
        self.assertEqual((self.long_["status"], self.long_["result"], r_of(self.long_), self.desk.stats()["switch"]), ("active", None, None, 0))
        self.desk.track("SOLUSDT", [(MON + 13 * H + M5, 158.5, 152.0, 158.0)], MON + 13 * H + 2 * M5)
        self.assertEqual((self.long_["status"], tr["result"]), ("tp1", "stop"))                              # l'achat atteint son objectif 1, la vente touche son stop

    def test_journal_story_and_category(self):
        self.hedge()
        h = self.desk.history(MON + 14 * H)
        rows = {r["side"]: r for r in h["trades"]}
        self.assertTrue(any(w.startswith("Couverture : envoyée pendant l’achat SOL le ") for w in rows["short"]["story"]["why"]))
        self.assertIsNotNone(rows["short"]["hedgeOf"])
        g = {x["key"]: x for x in h["summary"]["groups"]}["hedge"]
        self.assertEqual([(r["label"], r["n"]) for r in g["rows"]], [("envoyée seule", 1), ("envoyée en couverture d'une idée en cours", 1)])
        self.assertEqual(self.desk.public(MON + 14 * H)["trades"][0]["hedgeOf"][0]["side"], "long")

    def test_no_hedge_category_without_hedges(self):
        self.assertNotIn("hedge", {x["key"] for x in self.desk.history(MON + H)["summary"]["groups"]})

    def test_expired_message_without_reminder(self):
        put(self.desk, idea(), MON)
        self.desk.track("BTCUSDT", [(MON + M5, 101.8, 100.4, 101.5)], MON + 49 * H)
        msg = self.n.sent[-1]
        self.assertTrue(msg.startswith("⌛ Idée expirée · BTCUSDT achat"))
        self.assertTrue(msg.endswith("garde ton stop à 98,00 et ton objectif 1 à 104,00."))


class HedgeStudyTests(unittest.TestCase):
    T0 = 1_759_104_000_000                                     # lundi 00:00 UTC

    def bars(self, n=260, px=100.0):
        return [Candle(self.T0 + i * H, px, px + 0.1, px - 0.1, px) for i in range(n)]

    def test_policies_on_two_pairs(self):
        a, b = self.bars(), self.bars(px=50.0)
        series = {"AAA": (a, [(10, "long", 8.0, 100.0, 98.0, 104.0, True, 1)]),
                  "BBB": (b, [(30, "short", 8.0, 50.0, 51.0, 48.0, True, -1)])}
        st = sigtest.hedge_study(series)
        self.assertEqual((st["never"]["n"], st["hedge"]["n"]), (1, 2))                                      # la vente BBB arrive pendant l'achat AAA
        self.assertEqual((st["hedge"]["hedge"]["n"], st["hedge"]["otherPair"]["n"], st["hedge"]["samePair"]["n"]), (1, 1, 0))
        gated = sigtest.hedge_study(series, gate=True)                                                      # BBB va contre sa tendance : filtree
        self.assertEqual((gated["ideas"], gated["hedge"]["n"]), (1, 1))

    def test_same_pair_and_two_open_ideas_per_pair(self):
        a = self.bars()
        series = {"AAA": (a, [(10, "long", 8.0, 100.0, 98.0, 104.0, True, 1), (30, "short", 8.0, 100.0, 102.0, 96.0, True, 1),
                              (50, "long", 8.0, 100.0, 99.0, 102.0, True, 1)])}
        h = sigtest.hedge_study(series)["hedge"]
        self.assertEqual((h["n"], h["samePair"]["n"]), (2, 1))                                             # la 3e : deja 2 idees ouvertes sur la paire


if __name__ == "__main__":
    unittest.main()
