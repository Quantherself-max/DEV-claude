"""V74 : les idées de trade après une grosse nouvelle (choc contraire du prix), la mesure propre à ZEC dans le message, et HYPE essayée puis écartée."""
from __future__ import annotations
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS

import server
from alerts import ideacard as card
from config import Config
from engine import swing as sw
from tests.test_v72_message import CHANCE, T0, Case
from tests.test_v72_regle import DVOL, SPX, market, serie, signals


class ChocTest(unittest.TestCase):
    def give(self, move, side=-1, pairs=("BTCUSDT",)):
        """L'idée donnée au Bitcoin sur une vague, son prix ayant fait `move` fois son amplitude quotidienne en 24 heures."""
        ctx, S = sw.Contexte(SPX, DVOL), {s: serie(s, d) for s, d in market(side=side).items()}
        B, i = S["BTCUSDT"], S["BTCUSDT"].at(T0)
        B.o[i - 5] = B.c[i] - move * B.atr[i]
        sigs = signals(S, ctx)
        return sw.propose(T0, [s for s in sigs if s["t"] == T0], sw.Vague(sigs), S, ctx, pairs, []), sw.shock(B, i, side)

    def test_no_sell_right_after_a_big_rise(self):
        for move, given in ((0.0, True), (1.49, True), (1.51, False), (5.0, False), (-3.0, True)):       # à la vente, une hausse est contraire ; une baisse, non
            x, s = self.give(move)
            self.assertEqual((x is not None, round(s, 2)), (given, -move), move)

    def test_no_buy_right_after_a_big_fall(self):
        for move, given in ((-1.51, False), (-1.49, True), (3.0, True)):
            x, s = self.give(move, side=1)
            self.assertEqual((x is not None, round(s, 2)), (given, move), move)

    def test_another_pair_takes_its_place(self):
        x, _ = self.give(4.0, pairs=("BTCUSDT", "SOLUSDT"))
        self.assertEqual(x["sym"], "SOLUSDT")


class MesureTest(Case):
    REP = json.loads((Path(server.__file__).parent / "reports" / "swing_ALL.json").read_text(encoding="utf-8"))["chance"]

    def test_zec_cites_its_own_figure(self):
        own, all_ = self.REP["alone"]["ZEC"], card.text(self.rec(), {"chance": self.REP}, T0 + 60_000)
        t = card.text(self.rec(sym="ZECUSDT"), {"chance": self.REP}, T0 + 60_000)
        self.assertIn(f"Sur 100 trades sur ZEC seule, {own['win']} ont gagné ({own['years']}, {own['n']} trades seulement, sans tricher sur le passé)", t)
        self.assertNotIn("ZEC seule", all_)
        self.assertIn(f"{self.REP['sides']['short']['win']} ont gagné", all_)

    def test_without_its_own_figure_nothing_breaks(self):
        t = card.text(self.rec(sym="ZECUSDT"), {"chance": CHANCE}, T0 + 60_000)                          # rapport d'avant la V74
        self.assertIn("56 ont gagné", t)

    def test_hype_was_tried_and_says_so(self):
        self.assertEqual((sw.GUESTS, list(sw.TRIED)), (("ZECUSDT",), ["HYPEUSDT"]))
        self.assertGreaterEqual(self.REP["alone"]["ZEC"]["r"], 0.1)                                       # la mesure livrée justifie les deux choix
        self.assertLess(self.REP["alone"]["HYPE"]["r"], 0)
        from service import Service
        s = NS(markets={"HYPEUSDT": 1, "DOTUSDT": 1}, radar=NS(pairs=["BTCUSDT"]), cfg=NS(signal_on=True, signal_leverage=5), source=NS(now_ms=lambda: 5), last_price=lambda x: 40.0)
        self.assertIn("essayée sur HYPE et elle y perd", Service.signals(s, "HYPEUSDT")["why"])
        self.assertNotIn("HYPE", Service.signals(s, "DOTUSDT")["why"])


class ReglageTest(unittest.TestCase):
    def test_pairs_after_the_third_are_light(self):
        c = Config()
        self.assertEqual(c.light, ("ETHUSDT", "ZECUSDT", "HYPEUSDT"))
        self.assertEqual([c.years(s) for s in c.symbols], [0, 0, 0, 3, 3, 3])
        self.assertEqual([Config(history_years=n).years("ZECUSDT") for n in (1, 3, 8)], [1, 3, 3])        # un réglage plus court est respecté
        self.assertEqual(Config(symbols=("ZECUSDT", "BTCUSDT")).light, ())


class CacheTest(unittest.TestCase):
    """Historique d'une paire devenue légère : le cache plus long est raccourci à la lecture, à la première bougie voulue près."""
    def test_a_longer_cache_is_cut(self):
        from data.store import DataStore, H1, Candle
        now = 1_798_200_000_000 // H1 * H1
        with tempfile.TemporaryDirectory() as d:
            src = NS(name="essai", now_ms=lambda: now)
            old = DataStore(src, "ZECUSDT", now, 5, d)
            first = old.history_start - old.history_start % H1
            old.h1 = [Candle(first + k * H1, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5) for k in range((now - first) // H1 + 1)]
            old.save_cache()
            new = DataStore(src, "ZECUSDT", now, 3, d)
            new._load_cache()
            self.assertEqual(new.h1[0].t, new.history_start - new.history_start % H1)
            self.assertEqual(new.h1[-1].t, old.h1[-2].t)                                             # la bougie en cours ne se garde pas
            self.assertLess(len(new.h1), 0.75 * len(old.h1))


class ZonesTest(unittest.TestCase):
    def test_route_of_the_button(self):
        with tempfile.TemporaryDirectory() as d:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=d, port=0), env_path=None)
            srv = server.serve(app)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                get = lambda q: json.load(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/hyper/zones{q}"))
                self.assertEqual(get(""), {"ready": False, "why": "les vraies positions ne sont pas lues"})
                app.zones = NS(page=lambda sym: {"seen": sym})
                self.assertEqual((get("?symbol=zecusdt"), get("")), ({"ready": True, "symbol": "ZECUSDT", "seen": "ZECUSDT"}, {"ready": True, "symbol": "BTCUSDT", "seen": "BTCUSDT"}))
            finally:
                srv.shutdown()
                srv.server_close()
                app.shutdown()


if __name__ == "__main__":
    unittest.main()
