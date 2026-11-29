"""V63 : VWAP ancré avec bande de l'année d'il y a trois ans (2023 en 2026) dans « VWAP ancrés avec bandes », coché au départ ; les années
écrites en chiffres dans les réglages ; une liste d'ancres choisie avant la V63 la reçoit aussi (une fois)."""
from __future__ import annotations
import json
import re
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


class AnchorTest(unittest.TestCase):
    def test_three_years_ago(self):
        a = {k: (lab, t) for k, lab, t in vwapx.band_anchors(ms(2026, 11, 29, 12))}
        self.assertEqual(a["pppY"], ("2023", ms(2023, 1, 1)))
        self.assertEqual(vwapx.BAND_KEYS[-1], "pppY")
        self.assertEqual(dict((k, l) for k, l, _ in vwapx.band_anchors(ms(2027, 1, 2)))["pppY"], "2024")   # l'année suivante, la liste avance d'un an

    def test_computed_when_the_history_reaches_it(self):
        t0 = ms(2023, 1, 1)
        h1 = [Candle(t0 + i * 240 * H, 100 + i, 100 + i, 100 + i, 100 + i, 1.0) for i in range(30)]     # une bougie tous les 10 jours depuis 2023
        anchors = [b for b in vwapx.band_anchors(ms(2023, 8, 1)) if b[0] in ("pY", "pppY")]
        times = [k.t for k in h1]
        r = {b["key"]: b for b in vwapx.bands(h1, times, H, [("pppY", "2023", t0)] + anchors)}
        self.assertAlmostEqual(r["pppY"]["v"][-1], sum(100 + i for i in range(30)) / 30)
        self.assertNotIn("pY", r)                                         # 2022 : avant la première bougie, rien d'inventé


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp, port=0), env_path=None)
        cls.app.service.refresh_all()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_asked_by_the_page(self):
        d = self.app.series_page("BTCUSDT", "1d", "", "ppY,pppY")
        keys = [b["key"] for b in d["bands"]]
        first = self.app.service.markets["BTCUSDT"].store.h1[0].t
        if first <= vwapx.band_anchors(int(datetime.now(timezone.utc).timestamp() * 1000))[-1][2]:
            self.assertIn("pppY", keys)
        else:
            self.assertEqual(keys, ["ppY"])                               # données simulées depuis 2024 : pas de 2023 inventé


NODE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const a = src.indexOf('  const YR = '), b = src.indexOf('\n', src.indexOf('  const vbKeys = '));
const f = new Function(src.slice(a, b) + '\nreturn {VB, VB_DEF, vbKeys, YR};')();
console.log(JSON.stringify({
  names: f.VB.slice(-4).map(v => v[1]), YR: f.YR, def: f.VB_DEF,
  fresh: f.vbKeys({}),
  oldList: f.vbKeys({vbK: ['W', 'Y']}),                        // choisie en V61 / V62 : 2023 ajoutée
  ownList: f.vbKeys({vbK: ['W', 'Y'], vbV: 2}),                // choisie après la V63 (2023 décochée) : respectée
}));
"""


class PageTest(unittest.TestCase):
    def test_choice_and_migration(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        r = subprocess.run(["node", "-e", NODE, str(WEB / "desk.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        y = o["YR"]
        self.assertEqual(o["names"], [f"année {y}", str(y - 1), str(y - 2), str(y - 3)])
        self.assertIn("pppY", o["def"])
        self.assertIn("pppY", o["fresh"])
        self.assertEqual(o["oldList"], ["W", "Y", "pppY"])
        self.assertEqual(o["ownList"], ["W", "Y"])
        self.assertIn("s.vbV = 2; changed();", read("desk.js"))

    def test_colour_and_order(self):
        p = read("panels.js")
        self.assertIn("pppY: '#7f8b96'", p)
        self.assertIn("const order = ['pppY', 'ppY',", p)                 # la plus longue dessinée en premier, sous les autres

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (63, 63))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[3-9]|[7-9]\d);")


if __name__ == "__main__":
    unittest.main()
