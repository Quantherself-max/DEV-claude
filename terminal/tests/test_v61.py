"""V61 : VWAP ancrés avec bandes (comme « Anchored VWAP with Bands » de TradingView) : semaine, semaine passée, mois, mois passé, trimestre,
trimestre passé et années, chacun avec sa bande à ±1 ou ±2 écarts-types en couleur pâle sous les bougies ; et le menu « ＋ Éléments »
rangé en cartes, une par module, sur plusieurs colonnes."""
from __future__ import annotations
import math
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import server
from config import Config
from engine import vwapx
from engine.atr import Candle
from server import App

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")
H = 3_600_000
ms = lambda *a: int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)
day = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%d")


class AnchorsTest(unittest.TestCase):
    def test_anchors_of_a_saturday_in_november(self):
        a = {k: (lab, day(t)) for k, lab, t in vwapx.band_anchors(ms(2026, 11, 28, 19, 50))}
        self.assertEqual(a["W"], ("Semaine", "2026-11-23"))                  # lundi
        self.assertEqual(a["pW"], ("Semaine passée", "2026-11-16"))
        self.assertEqual(a["M"][1], "2026-11-01")
        self.assertEqual(a["pM"][1], "2026-10-01")
        self.assertEqual(a["Q"], ("Trimestre", "2026-10-01"))
        self.assertEqual(a["pQ"], ("Trimestre passé", "2026-07-01"))
        self.assertEqual((a["Y"], a["pY"], a["ppY"]), (("2026", "2026-01-01"), ("2025", "2025-01-01"), ("2024", "2024-01-01")))
        self.assertEqual([k for k, _, _ in vwapx.band_anchors(ms(2026, 11, 28))], list(vwapx.BAND_KEYS))

    def test_year_turn(self):
        a = {k: day(t) for k, _, t in vwapx.band_anchors(ms(2026, 1, 15))}
        self.assertEqual((a["pM"], a["Q"], a["pQ"]), ("2025-12-01", "2026-01-01", "2025-10-01"))
        self.assertEqual(day(dict((k, t) for k, _, t in vwapx.band_anchors(ms(2026, 1, 1, 5)))["pW"]), "2025-12-22")


class BandsTest(unittest.TestCase):
    def test_vwap_and_deviation_from_the_anchor(self):
        t0 = ms(2026, 3, 2)
        # 4 bougies d'une heure : prix typique 100, 102, 104, 106 ; volumes 1, 1, 2, 4
        h1 = [Candle(t0 + i * H, p, p, p, p, v) for i, (p, v) in enumerate(((100, 1), (102, 1), (104, 2), (106, 4)))]
        times = [t0 + i * H for i in range(4)]
        r = vwapx.bands(h1, times, H, [("A", "dès le début", t0), ("B", "dès la 3e heure", t0 + 2 * H), ("C", "trop ancienne", t0 - 30 * H)])
        self.assertEqual([b["key"] for b in r], ["A", "B"])                  # ancre avant les données : pas calculée
        A, B = r
        vw = (100 + 102 + 104 * 2 + 106 * 4) / 8
        self.assertAlmostEqual(A["v"][-1], vw)
        self.assertAlmostEqual(A["sd"][-1], math.sqrt((100 ** 2 + 102 ** 2 + 2 * 104 ** 2 + 4 * 106 ** 2) / 8 - vw * vw))
        self.assertEqual(B["v"][:2], [None, None])                           # rien avant l'ancre
        self.assertAlmostEqual(B["v"][-1], (104 * 2 + 106 * 4) / 6)
        self.assertAlmostEqual(A["v"][0], 100.0)
        self.assertAlmostEqual(A["sd"][0], 0.0)


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp, port=0), env_path=None)
        cls.app.service.refresh_all()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_only_what_the_chart_asks_for(self):
        d0 = self.app.series_page("BTCUSDT", "1h", "")
        self.assertEqual(d0["bands"], [])                                    # rien demandé : rien calculé ni envoyé
        d = self.app.series_page("BTCUSDT", "1h", "", "W,pW,Q,nimporte")
        self.assertEqual([b["key"] for b in d["bands"]], ["W", "pW", "Q"])
        self.assertNotEqual(d["v"], d0["v"])                                 # la version dit quelles bandes sont dedans
        n = len(d["times"])
        for b in d["bands"]:
            self.assertEqual((len(b["v"]), len(b["sd"])), (n, n))
            vals = [(v, s) for v, s in zip(b["v"], b["sd"]) if v is not None]
            self.assertTrue(vals and all(s is not None and s >= 0 for _, s in vals))
        w = d["bands"][0]
        first = next(i for i, v in enumerate(w["v"]) if v is not None)
        self.assertGreater(d["times"][first] * 1000 + 3_600_000, w["anchor"])   # la semaine commence à son lundi
        for _ in range(3):                                                   # la version change aussi à chaque minute : on réessaie à cheval sur une minute
            v = self.app.series_page("BTCUSDT", "1h", "", "W,pW,Q")["v"]
            r = self.app.series_page("BTCUSDT", "1h", v, "W,pW,Q")
            if r.get("same"):
                break
        self.assertEqual(r, {"same": True, "ready": True, "v": v})


class PageTest(unittest.TestCase):
    def test_element_and_settings(self):
        desk = read("desk.js")
        for s in ("vwapb: ['VWAP ancrés avec bandes'", "'vwapY', 'avwap', 'vwapb',", "const VB_DEF = ['W', 'pW', 'M', 'Q', 'pQ', 'Y', 'pY', 'ppY'",
                  "data-vbk=", "sel('vbMult'", "sel('vbFill'", "'vbMult', 'vbFill', 'vwapSel'].includes(t.dataset.copt)", "vbK: vbKeys(s)"):
            self.assertIn(s, desk, s)
        panels = read("panels.js")
        for s in ("drawBands(L, h) {", "this.drawBands(L, h);", "static get BAND_COL()", "id: 'mB' + b.key", "Vwaps.labels(this, L, h);"):      # V72 : les étiquettes sont dans vwaps.js, avec les étoiles
            self.assertIn(s, panels, s)
        app = read("app.js")
        self.assertIn("&bands=", app)
        self.assertIn("'avwap', 'vwapb'].some(k => st.mainOpts[k])", app)

    def test_menu_in_columns(self):
        # V69 : une fenêtre comme sur TradingView : recherche en haut, familles à gauche, indicateurs à droite
        desk, css = read("desk.js"), read("style.css")
        self.assertIn("const CATS = ['Niveaux', 'VWAP', 'Profils de volume', 'TPO', 'Volume et delta', 'Dérivés', 'Carnet et gros ordres', 'Options', 'Idées'];", desk)
        self.assertNotIn("'Flux d\\'ordres'", desk)                         # l'ancienne grande famille est partagée en trois modules
        for s in ('type="search" data-chq', '<nav class="ch-n">', "CATS.map(c => nav(c, c, ", "nav('on', 'Sur le graphique', n) + nav('all', 'Tous')", "<span>Modèles</span>"):
            self.assertIn(s, desk, s)
        for s in (".chooser{position:fixed;", ".ch-n{flex:none;width:216px", ".ch-l{flex:1;"):
            self.assertIn(s, css, s)

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (61, 61))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[1-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("desk.js", "panels.js", "app.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
