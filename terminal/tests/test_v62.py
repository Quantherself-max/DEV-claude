"""V62 : les positions longue et courte n'écrivent plus leurs chiffres sur le graphique (objectif, stop, ratio, quantité) : seulement les
deux zones. Un double-clic sur la position (ou le bouton « ⓘ Infos » de sa barre) les affiche, un autre les cache ; gardé pour chaque
position (champ info). Le double-clic sur les autres dessins sert toujours à écrire dessus."""
from __future__ import annotations
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import server

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")

# Même faux graphique que test_v60 : bougies d'une heure de 60 pixels (la dernière à l'heure 100 h), prix = 1000 - y (graphique de 700 pixels de haut).
NODE = r"""
const vm = require('vm'), fs = require('fs');
const store = {};
const ctx = {console, Math, JSON, Date, isNaN, isFinite, parseInt, parseFloat, String, Object, Array, Number, setTimeout,
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }}};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + '\nthis.Dessins = Dessins;', ctx);
const D = ctx.Dessins, H = 3600, LAST = 100 * H;
const candles = [];
for (let i = 0; i < 50; i++) { const t = LAST - (49 - i) * H; candles.push([t, 100, 101, 99, 100]); }
ctx.LT = {st: {symbol: 'SOLUSDT', tf: '1h', data: {symbol: 'SOLUSDT', candles}, lastBarObj: null}, TF_SEC: {'1h': H}, fmtP: p => p.toFixed(2)};
const ts = {
  timeToCoordinate: t => (t % H === 0 && t <= LAST && t >= candles[0][0]) ? t / 60 - LAST / 60 + 600 : null,
  coordinateToLogical: x => (x - 600) / 60 + 49, logicalToCoordinate: i => (i - 49) * 60 + 600,
  coordinateToTime: x => { const i = Math.round((x - 600) / 60 + 49); return i >= 0 && i < 50 ? candles[i][0] : null; },
};
const panel = {n: 50, lastBar: LAST, series: {priceToCoordinate: v => 1000 - v, coordinateToPrice: y => 1000 - y}, chart: {timeScale: () => ts},
  plotWidth: () => 900, candleBottom: h => h - 2, layout: () => ({d: ctx.LT.st.data, xr: 600, plotW: 900, barW: 60}),
  timeX: (t, L) => 600 + (t - LAST) / H * 60};
const T = Object.create(D.prototype);
T.p = panel; T.store = {v: 1, s: {}, def: {}}; T.sel = null; T.undoS = []; T.tool = 'cur';
T.ctx = {measureText: s => ({width: s.length * 7})};
T.body = {clientWidth: 960, clientHeight: 700, getBoundingClientRect: () => ({left: 0, top: 0})};
T.save = () => {}; T.showFloat = () => {}; T.render = () => {};
T.select = id => { T.sel = id; };
const edited = []; T.edit = it => edited.push(it.id);
const G = T.geo(), out = {};
const pos = {id: 'p', type: 'long', t1: 85 * H, t2: 105 * H, p: 500, tp: 550, sl: 475, risk: 50, tpColor: '#26a69a', slColor: '#ef5350', fill: 0.2};
const hl = {id: 'h', type: 'hline', p: 800, color: '#ff9800', w: 1};
T.store.s.SOLUSDT = [pos, hl];
const labels = () => (T.geom(pos, G).plabs || []).map(b => b.lines.join(' / '));
out.byDefault = labels();
out.boxes = T.geom(pos, G).boxes.length;                                   // seulement les deux zones
pos.label = 'Idée du lundi';
out.ownText = labels();
delete pos.label;
const ev = (x, y) => ({clientX: x, clientY: y, target: {closest: () => true}, preventDefault() {}, stopPropagation() {}});
const g = T.geom(pos, G), mid = ev((g.pos.l + g.pos.r) / 2, (g.pos.ye + g.pos.yt) / 2);
T.dbl(mid);
out.afterDbl = [pos.info, labels().length, T.sel, T.undoS.length];
T.dbl(mid);
out.afterDbl2 = [pos.info, labels().length];
T.dbl(ev(100, 200));                                                      // la ligne horizontale à 800 : double-clic pour écrire dessus
out.edited = edited;
out.newPosHasNoInfo = !('info' in T.style('long'));
console.log(JSON.stringify(out));
"""


class PositionInfoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node absent")
        r = subprocess.run(["node", "-e", NODE, str(WEB / "dessins.js")], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.o = json.loads(r.stdout.strip().splitlines()[-1])

    def test_nothing_written_by_default(self):
        self.assertEqual(self.o["byDefault"], [])
        self.assertEqual(self.o["boxes"], 2)
        self.assertEqual(self.o["ownText"], ["Idée du lundi"])            # le texte écrit soi-même reste

    def test_double_click_shows_then_hides(self):
        self.assertEqual(self.o["afterDbl"], [True, 3, "p", 1])         # objectif, stop, ratio ; annulable par Ctrl+Z
        self.assertEqual(self.o["afterDbl2"], [False, 0])
        self.assertEqual(self.o["edited"], ["h"])                        # autres dessins : le double-clic sert toujours à écrire
        self.assertTrue(self.o["newPosHasNoInfo"])                       # une nouvelle position commence sans chiffres


class PageTest(unittest.TestCase):
    def test_button_and_wiring(self):
        js = read("dessins.js")
        for s in ("if (!it.info) {", "if (Dessins.isPos(it)) this.change(it, 'info', !it.info);", "btn('info', 'ⓘ Infos'",
                  "if (a === 'info') return this.change(it, 'info', !it.info);"):
            self.assertIn(s, js, s)
        self.assertNotIn("'info'", js[js.index("static get STYLE()"):js.index("static isPos(")])   # pas repris par les positions suivantes

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (62, 62))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[2-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        self.assertEqual(subprocess.run(["node", "--check", str(WEB / "dessins.js")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
