"""V22 : mesures refaites sur l'historique Binance (perpetuels BTC et SOL, vrai volume acheteur agressif). Le rapport d'absorptions livre
avec le terminal (outil, de 5 min a 4 h) est utilise quand tu n'as pas lance l'outil toi-meme (V72 : et rien d'autre)."""
from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import absorption as ab


class ShippedAbsorptionReportTests(unittest.TestCase):
    """V72 : le terminal ne mesure plus lui-meme (ses bougies d'une heure ne disent pas ou, dans la bougie, les ordres sont arrives)."""

    def test_which_report_is_used(self):
        from config import Config
        from server import App
        from tests.test_v21 import market
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=tempfile.mkdtemp(), port=0)
        app = App(cfg, env_path=None)
        app.service.refresh_all()
        svc, m = app.service, app.service.markets["BTCUSDT"]
        st, empty, shipped = ab.study(*market(6000, 3, 0.02)), Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.assertTrue(st["ready"])
        rep = ab.report("BTC", {"5m": st, "15m": st, "1h": st, "4h": {"ready": False}}, "Binance Vision (futures)", "outil", 1, 1.0)
        mine, theirs = Path(cfg.data_dir) / "reports" / "absorption_BTC.json", shipped / "reports" / "absorption_BTC.json"
        for f in (mine, theirs):
            f.parent.mkdir(parents=True, exist_ok=True)
        put = lambda f, r: f.write_text(json.dumps(r), encoding="utf-8")
        with mock.patch("service.ROOT", empty):                                 # aucun rapport : aucune mesure affichee, et rien d'ecrit
            svc.load_absorb("BTCUSDT")
        self.assertEqual((m.absorb_study, mine.exists()), ({}, False))
        put(theirs, rep)
        put(mine, dict(rep, origin="terminal", version=ab.VERSION - 1, tfs={"1h": st}))      # ecrit par une ancienne version du terminal, avec l'ancienne regle
        with mock.patch("service.ROOT", shipped):
            svc.load_absorb("BTCUSDT")
            self.assertFalse(mine.exists())                                     # retire : il parlait d'autre chose
            self.assertEqual(set(m.absorb_study), {"5m", "15m", "1h"})          # et le rapport livre est utilise
            self.assertEqual(m.state("5m")["absorb"]["study"]["unit"], "1 heure")      # (les bougies de l'essai sont d'une heure)
            put(mine, dict(rep, tfs={"5m": st}))                                # ton rapport, fait avec l'outil : il passe devant
            svc.load_absorb("BTCUSDT")
            self.assertEqual((set(m.absorb_study), mine.exists()), ({"5m"}, True))
            put(mine, dict(rep, version=ab.VERSION - 1, tfs={"5m": st}))        # ton rapport, mais avec l'ancienne regle : ignore, pas efface
            svc.load_absorb("BTCUSDT")
            self.assertEqual((set(m.absorb_study), mine.exists()), ({"5m", "15m", "1h"}, True))
            put(theirs, dict(rep, version=ab.VERSION - 1))
            svc.load_absorb("BTCUSDT")
            self.assertEqual(m.absorb_study, {})


class DeliveredReportsTests(unittest.TestCase):
    """Rapports livres avec le terminal (reports/) : SOL mesure sur le perpetuel Binance, BTC verifie sur les deux historiques."""
    ROOT = Path(__file__).resolve().parent.parent / "reports"

    def load(self, name):
        return json.loads((self.ROOT / name).read_text(encoding="utf-8"))

    def test_sol_has_every_measure_from_binance(self):
        from data import reports as reports_mod
        for kind in ("backtest", "strategy", "avwap", "pockets", "squeeze", "tpo", "absorption"):
            r = self.load(f"{kind}_SOL.json")
            self.assertIn("Binance", json.dumps(r.get("source"), ensure_ascii=False), kind)
            self.assertNotIn("agressif reel", json.dumps(r, ensure_ascii=False), kind)
            self.assertIsNotNone(reports_mod.load([self.ROOT], "SOL", kind), kind)
        sq = self.load("squeeze_SOL.json")
        self.assertTrue(sq["hasOi"] and sq["hasFunding"])                          # interet ouvert et financement reels

    def test_absorption_reports_are_used_by_the_terminal(self):
        for lab in ("SOL", "BTC"):
            r = self.load(f"absorption_{lab}.json")
            self.assertEqual((r["origin"], r["version"]), ("outil", ab.VERSION))   # sinon le terminal l'ignore (version de la mesure)
            self.assertTrue(r["tfs"]["5m"]["ready"] and r["tfs"]["1h"]["ready"])
            self.assertTrue(ab.compact(r["tfs"]["5m"]))

    def test_tpo_reports_feed_the_tpo_view(self):
        from engine import tpostudy
        for lab in ("SOL", "BTC"):
            r = self.load(f"tpo_{lab}.json")
            for kind in ("D", "4h", "1h", "W"):
                self.assertIsNotNone(tpostudy.compact(r, kind), (lab, kind))
        self.assertNotIn("du bitcoin", json.dumps(self.load("tpo_SOL.json"), ensure_ascii=False))

    def test_btc_price_measures_carry_the_binance_check(self):
        for kind in ("backtest", "strategy", "avwap", "pockets"):
            r = self.load(f"{kind}_BTC.json")
            self.assertIn("Bitstamp", r["source"], kind)                            # 13 ans de Bitstamp gardes...
            self.assertTrue(any(n.startswith("Vérification sur le perpétuel Binance") for n in r["verdict"]["notes"]), kind)   # ... verifies sur Binance
        t = self.load("tpo_BTC.json")
        self.assertTrue(any(x.get("key") == "check" and "Binance" in x["text"] for x in t["summary"]))
        sq = self.load("squeeze_BTC.json")
        self.assertTrue(sq["hasOi"] and "Binance" in sq["source"])                  # vrai delta et interet ouvert : la mesure Binance remplace


if __name__ == "__main__":
    unittest.main()
