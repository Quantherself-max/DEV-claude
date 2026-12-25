"""V32 : les divergences prix / intérêt ouvert / CVD, en journalier, 4 heures et 1 heure. V72 : plus d'idée en direct, la mesure reste dans la page Backtest."""
from __future__ import annotations
import re
import unittest
from pathlib import Path

from data import reports as reports_mod
from engine import fine
from engine import flowstrat as fs

H = 3_600_000
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class _DS:
    def __init__(self, b1h):
        self.b1h = b1h


def hours(rows, t0=0):
    """[(haut, bas, clôture, delta)] -> bougies 1 heure (volume 100)."""
    b = fine.Bars(H)
    for k, (h, l, c, d) in enumerate(rows):
        b.append(t0 + k * H, c, h, l, c, 100.0, d)
    return b.build_cum()


class DivergenceTests(unittest.TestCase):
    def test_a_new_high_is_compared_with_the_previous_confirmed_high(self):
        rows = [(100.0, 99.0, 99.5, 0.0)] * 4 + [(101.0, 99.5, 100.5, 10.0), (105.0, 100.0, 104.0, 10.0), (103.0, 101.0, 102.0, -10.0)]
        rows += [(102.0, 100.0, 101.0, -10.0)] * 3 + [(106.0, 101.0, 105.5, -30.0)]             # nouveau plus haut, vendeurs agressifs
        b = hours(rows)
        oi = [1000.0] * 5 + [1000.0] * 5 + [1020.0]                                             # intérêt ouvert +2 % depuis le sommet
        ev = fs.build_divergences(_DS(b), oi, 0, 10 ** 15, "1h")
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual((e["lvl"], e["st"], e["src"]), (105.0, (1, 1, -1), "sommet 1 heure"))
        self.assertEqual(e["t"], 11 * H)                                                         # connu à la clôture, rien du futur
        self.assertAlmostEqual(e["oiChg"], 0.02)
        self.assertLess(e["cvdImb"], 0)
        self.assertEqual(fs.reaction(e["st"]), -1)                                               # argent neuf, vendeurs agressifs : vente

    def test_a_high_is_only_known_once_confirmed(self):
        rows = [(100.0, 99.0, 99.5, 0.0)] * 4 + [(105.0, 100.0, 104.0, 10.0), (103.0, 101.0, 102.0, 0.0), (106.0, 102.0, 105.0, 10.0)]
        ev = fs.build_divergences(_DS(hours(rows)), [1000.0] * 7, 0, 10 ** 15, "1h")
        self.assertEqual(ev, [])                                                                 # le sommet n'était pas encore confirmé

    def test_levels(self):
        self.assertEqual(fs.div_level({"expR": 0.2}, {"expR": 0.1}, 0.95), "validé")
        self.assertEqual(fs.div_level({"expR": 0.2}, {"expR": 0.1}, 0.78), "prometteur")
        self.assertEqual(fs.div_level({"expR": 0.08}, {"expR": 0.02}, 0.9), "non validé")
        self.assertEqual(fs.div_level({"expR": -0.05}, {"expR": 0.2}, 0.99), "non validé")
        self.assertEqual(fs.DIV_TFS, ("1d", "4h", "1h"))                                         # rien en dessous de l'heure


class ReportTests(unittest.TestCase):
    def test_shipped_report(self):
        rep = reports_mod.load([ROOT / "reports"], "ALL", "div")
        self.assertEqual(rep["kind"], "divergences")
        self.assertEqual(set(rep["assets"]), {"SOL", "BTC", "ETH"})
        self.assertEqual(set(rep["tfs"]), {"1d", "4h", "1h"})
        lv = {tf: fs.div_level(r["strategy"]["is"], r["strategy"]["oos"], r["strategy"]["control"]["pctOos"]) for tf, r in rep["tfs"].items()}
        self.assertEqual(lv, {"1d": "prometteur", "4h": "non validé", "1h": "non validé"})
        for tf, r in rep["tfs"].items():
            self.assertEqual(len(r["matrix"]), 8)
            self.assertIn(r["exit"], fs.DIV_EXITS)
        self.assertLess(rep["tfs"]["1h"]["strategy"]["oos"]["expR"], 0)                          # en 1 heure : trop de bruit, perd après frais


class PageTests(unittest.TestCase):
    BT = (WEB / "backtest.js").read_text(encoding="utf-8")
    APP = (WEB / "app.js").read_text(encoding="utf-8")

    def test_pages(self):
        for k in ("function verdict()", "function capital(T, m)", "function luck()", "function years(T, m)", "Les autres pistes testées"):      # V69 : page refaite, en images
            self.assertIn(k, self.BT)
        self.assertGreaterEqual(int(re.search(r"NEED_API = (\d+)", self.APP).group(1)), 33)   # V35 : 34
        self.assertIn("div", reports_mod.KINDS)


if __name__ == "__main__":
    unittest.main()
