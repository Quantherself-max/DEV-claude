"""V54 : onglet Quant allégé (« L'essentiel » en grandes cases avec une phrase de lecture, détail rangé dessous), têtes courtes des
fenêtres sous le graphique, unité de temps 3 minutes, onglet Assistant retiré de la page."""
from __future__ import annotations
import shutil
import subprocess
import unittest
from pathlib import Path

from engine.atr import INTERVAL_MS, resample, Candle
from service import TFS

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")


class ThreeMinutesTest(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(TFS[:3], ("1m", "3m", "5m"))
        self.assertEqual(INTERVAL_MS["3m"], 180_000)
        app, mtf = read("app.js"), read("mtf.js")
        self.assertIn("'3m': 180", app)
        self.assertIn("'3m': '3 minutes (les 3 derniers jours)'", app)
        self.assertIn("const TFS = ['1m', '3m', '5m'", mtf)
        from data import store
        self.assertGreaterEqual(store.M1_BARS, 4500)                     # 3 jours de minutes : 1 500 bougies de 3 minutes
        svc = (ROOT / "service.py").read_text(encoding="utf-8")
        self.assertIn('if tf == "3m":', svc)
        self.assertIn("return s.m1[-CHART_DEFAULT:]", svc)               # la 1m reste sur 25 heures

    def test_resample_three_minutes(self):
        m1 = [Candle(t * 60_000, 10 + t, 12 + t, 9 + t, 11 + t, 1.0, 0.6, 10.0, 6.0) for t in range(9)]
        r = resample(m1, INTERVAL_MS["3m"])
        self.assertEqual([k.t for k in r], [0, 180_000, 360_000])
        self.assertEqual((r[0].o, r[0].h, r[0].l, r[0].c, r[0].v), (10, 14, 9, 13, 3.0))
        self.assertAlmostEqual(r[0].tb, 1.8)


class AssistantRemovedTest(unittest.TestCase):
    def test_no_assistant_tab(self):
        html, app, css = read("index.html"), read("app.js"), read("style.css")
        self.assertNotIn('data-layout="chat"', html)
        self.assertNotIn('data-pane="chat"', html)
        for s in ("loadChat", "chatView", "renderSugg", "CHAT_SUGG"):
            self.assertNotIn(s, app, s)
        self.assertNotIn("#desk.lchat", css)
        for s in ("chatInstall", "chatKey", "xAccounts", "xToken"):         # V72 : la discussion et les avis sur X sont retirés aussi des réglages
            self.assertNotIn(s, app, s)
            self.assertNotIn(s, html, s)


class QuantPageTest(unittest.TestCase):
    def test_dashboard(self):
        js = read("qtab.js")
        for s in ("function pressCard()", "function kpis()", "function flowCard()", "function moversCard()", "function bookCard()", "function oiCard()", "function crowdCard()", "function quadCard()",
                  "function liqCard()", "function stopsCard()", "function etfCard()", "function whaleCard()", "function optCard()"):         # V69 : une carte par question
            self.assertIn(s, js, s)
        for s in ("divergence", "absorption", "Divergence", "Absorption"):                                                                      # retirées à la demande : jugées inutiles
            self.assertNotIn(s, js, s)
        for gone in ("function venuesCard", "function profileCard", "function derivsCard", "function regimeCard", "function lastSignals", "data-qgo", "data-qtab"):
            self.assertNotIn(gone, js, gone)
        self.assertEqual(js.count("data-part="), 16 + 4)                                                                                        # emplacements fixes (V72 : deux de plus, « Qui est piégé ? » ; V73 : deux de plus, vraies positions et squeeze) : la page ne saute pas pendant les lectures

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_syntax(self):
        for f in ("qtab.js", "panels.js", "panes.js", "app.js", "desk.js", "mtf.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


class PaneHeadTest(unittest.TestCase):
    def test_short_heads(self):
        p, panes, css = read("panels.js"), read("panes.js"), read("style.css")
        for s in ("paneHead(k, I, idx, Z, zi, G, ok, zok)", "static get HEAD_NAME()", "deltaStrong(I, idx, DV, spot = false)", "S.head(k, [hd.r1.filter(Boolean)",
                  "'accumulation'", "'distribution'", "chip('neutre')", "noAxis: true}, {v: -0.01 * m"):
            self.assertIn(s, p, s)
        self.assertIn("head(k, rows, tip)", panes)
        self.assertIn('class="pc"', panes)
        self.assertIn(".pwin .phr .pc{", css)


if __name__ == "__main__":
    unittest.main()
