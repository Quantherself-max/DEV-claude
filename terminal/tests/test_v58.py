"""V58 : outils de dessin sur le graphique principal, comme TradingView (web/dessins.js) : ligne de tendance, demi-droite, ligne
horizontale, demi-droite horizontale, ligne verticale, rectangle, texte ; couleur, épaisseur, style, remplissage, texte sur chaque dessin,
verrou, aimant ; gardés par symbole dans les réglages de la page (clé liqDraw, partagée entre ordinateurs)."""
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

# Le module est chargé dans node avec un faux graphique : 1 pixel = 1 minute en temps (bougies d'une heure de 60 pixels, la dernière à
# l'heure 100 h), et prix = 1000 - y. On vérifie ce que la souris ferait : trouver un dessin, le déplacer, coller un point aux bougies.
NODE = r"""
const vm = require('vm'), fs = require('fs');
const store = {};
const ctx = {console, Math, JSON, Date, isNaN, isFinite, parseInt, String, Object, Array, Number, setTimeout,
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }}};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + '\nthis.Dessins = Dessins;', ctx);
const D = ctx.Dessins, H = 3600, LAST = 100 * H;
const candles = []; for (let i = 0; i < 50; i++) { const t = LAST - (49 - i) * H; candles.push([t, 500, 520, 480, 510]); }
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
T.p = panel; T.store = {v: 1, s: {}, def: {}}; T.sel = null;
T.ctx = {measureText: s => ({width: s.length * 7})}; T.body = {clientWidth: 960, clientHeight: 700};
const G = T.geo();
const out = {};
T.store.s.SOLUSDT = [
  {id: 'h', type: 'hline', p: 700, color: '#ff9800', w: 1},
  {id: 'r', type: 'rect', t1: LAST - 5 * H, p1: 800, t2: LAST - 2 * H, p2: 750, fill: 0.2, color: '#2962ff', w: 1},
  {id: 'l', type: 'trend', t1: LAST - 10 * H, p1: 600, t2: LAST - 6 * H, p2: 640, color: '#2962ff', w: 2},
  {id: 'v', type: 'vline', t: LAST - 8 * H, color: '#9e9e9e', w: 1},
  {id: 'x', type: 'text', t: LAST - 9 * H, p: 900, text: 'Support clé', fs: 14},
];
const hitId = (x, y) => { const h = T.hit({x, y}, G); return h ? h.id + (h.h ? ':' + (h.h.tk || '') + (h.h.pk || '') : '') : null; };
out.hits = {
  hline: hitId(100, 300), hlineNear: hitId(100, 304), nothing: hitId(100, 330),
  rectInside: hitId(360, 225), trendMid: hitId(150, 376), vline: hitId(120, 500), text: hitId(70, 100),
};
T.sel = 'l'; out.handle = hitId(240, 360);                                     // poignée de fin de la ligne de tendance
T.sel = null;
const rect = T.store.s.SOLUSDT[1], orig = JSON.parse(JSON.stringify(rect));
T.shift(rect, orig, 125, -30, G);                                              // deux bougies à droite, 30 pixels plus haut
out.moved = {t1: (rect.t1 - orig.t1) / H, t2: (rect.t2 - orig.t2) / H, p1: rect.p1 - orig.p1, p2: rect.p2 - orig.p2};
out.future = T.xt(600 + 3 * 60) === LAST + 3 * H;                              // à droite de la dernière bougie : heures à venir
out.past = T.xt(600 - 4 * 60 + 10) === LAST - 4 * H;
T.store.mag = true; out.magnet = T.snap({x: 600 - 60, y: 1000 - 518}).p;       // près du plus haut (520) : collé
out.magnetFar = T.snap({x: 600 - 60, y: 1000 - 600}).p;                        // trop loin : prix du pointeur
out.valid = [D.valid({id: 'a', type: 'hline', p: 3}), D.valid({id: 'a', type: 'hline'}), D.valid({id: 'a', type: 'oval', p: 3}), D.valid({id: 'a', type: 'trend', t1: 1, p1: 2, t2: 3, p2: NaN})];
out.rgba = D.rgba('#ef5350', 0.25); out.light = [D.light('#ffffff'), D.light('#2962ff')]; out.dash = [D.dash(0, 1), D.dash(1, 2), D.dash(2, 1)];
store.liqDraw = JSON.stringify({v: 1, s: {SOLUSDT: [{id: 'a', type: 'hline', p: 3}, {id: 'b', type: 'hline'}, 'x'], BTC: 'pas une liste'}, def: 5});
const L = D.load(); out.load = {sol: L.s.SOLUSDT.length, btc: 'BTC' in L.s, def: typeof L.def};
store.liqDraw = '{pas du json'; out.loadBad = JSON.stringify(D.load().s);
console.log(JSON.stringify(out));
"""


class LogicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node absent")
        r = subprocess.run(["node", "-e", NODE, str(WEB / "dessins.js")], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.o = json.loads(r.stdout.strip().splitlines()[-1])

    def test_clicks_find_the_right_drawing(self):
        h = self.o["hits"]
        self.assertEqual(h["hline"], "h")
        self.assertEqual(h["hlineNear"], "h")                     # quelques pixels à côté : encore la ligne
        self.assertIsNone(h["nothing"])                           # ailleurs : le graphique se déplace comme avant
        self.assertEqual(h["rectInside"], "r")                    # rectangle rempli : on le prend par l'intérieur
        self.assertEqual(h["trendMid"], "l")
        self.assertEqual(h["vline"], "v")
        self.assertEqual(h["text"], "x")
        self.assertEqual(self.o["handle"], "l:t2p2")              # dessin choisi : ses poignées l'étirent

    def test_move_and_time(self):
        m = self.o["moved"]
        self.assertEqual((m["t1"], m["t2"]), (2, 2))              # 125 pixels = deux bougies de 60 pixels
        self.assertAlmostEqual(m["p1"], 30)
        self.assertAlmostEqual(m["p2"], 30)
        self.assertTrue(self.o["future"])
        self.assertTrue(self.o["past"])

    def test_magnet(self):
        self.assertEqual(self.o["magnet"], 520)
        self.assertEqual(self.o["magnetFar"], 600)

    def test_saved_drawings_are_checked(self):
        self.assertEqual(self.o["valid"], [True, False, False, False])
        self.assertEqual(self.o["load"], {"sol": 1, "btc": False, "def": "object"})
        self.assertEqual(self.o["loadBad"], "{}")
        self.assertEqual(self.o["rgba"], "rgba(239,83,80,0.25)")
        self.assertEqual(self.o["light"], [True, False])
        self.assertEqual(self.o["dash"], [[], [12, 8], [1, 3]])


class PageTest(unittest.TestCase):
    def test_tools_and_options(self):
        js = read("dessins.js")
        for s in ("['trend', 'Ligne de tendance", "['ray', 'Demi-droite", "['hline', 'Ligne horizontale", "['hray', 'Demi-droite horizontale",
                  "['vline', 'Ligne verticale", "['rect', 'Rectangle", "['text', 'Texte", 'data-dx="mag"', 'data-dx="hide"', 'data-dx="clear"',
                  'data-dx="fold"', "btn('color'", "btn('w'", "btn('st'", "btn('fill'", "btn('txt'", "btn('fs'", "btn('extR'", "btn('lock'",
                  "btn('dup'", "btn('del'", 'type="color" data-cc', "static get KEY() { return 'liqDraw'; }", "KeyH: 'hline'"):
            self.assertIn(s, js, s)
        # le clic pris par un dessin n'arrive jamais au graphique (pas de déplacement du graphique pendant qu'on dessine)
        self.assertIn("b.addEventListener('pointerdown', e => this.down(e), true);", js)
        self.assertIn("b.addEventListener('mousedown', e => { if (this.eat.m)", js)

    def test_wired_in_the_page(self):
        idx, panels, app, css = read("index.html"), read("panels.js"), read("app.js"), read("style.css")
        self.assertLess(idx.index('<script src="panels.js">'), idx.index('<script src="dessins.js">'))   # chargé avant app.js, qui crée les graphiques
        self.assertLess(idx.index('<script src="formes.js">'), idx.index('<script src="dessins.js">'))   # V69 : la bibliothèque de formes avant l'outil
        self.assertLess(idx.index('<script src="dessins.js">'), idx.index('<script src="app.js">'))
        self.assertIn("this.tr = new Dessins(this);", panels)
        self.assertIn("this.drawTraces();", panels)
        self.assertIn("'lt.histRiskUsd', 'liqDraw'];", app)                  # partagés entre ordinateurs avec les autres réglages
        self.assertIn("['Dessins', 'dessins.js']", app)                       # fichier bloqué : redemandé, cause cherchée
        self.assertIn("toast, syncSoon, setTf, showErr, icons, ", app)
        for s in (".dtbar{", ".dtfloat{", ".dtpop{", ".dted{", ".pbody .dcv{z-index:3;pointer-events:none}", ".panel.dt-on{position:relative;padding-left:46px}"):
            self.assertIn(s, css, s)

    def test_easy_to_find(self):
        # V58.1 : outils faciles à trouver ; V69 : barre toujours ouverte à gauche du graphique, un bouton la rouvre quand elle est repliée, version dans le menu d'état
        js, idx, app, css = read("dessins.js"), read("index.html"), read("app.js"), read("style.css")
        self.assertIn("this.opener.addEventListener('click', () => this.fold(false));", js)
        self.assertIn(".panel.dt-fold .dtopen{display:grid;", css)
        self.assertIn("this.opener.title = 'Outils de dessin'", js)
        self.assertRegex(idx, r'<div class="hrow"><span>Version</span><span id="verTag"')
        self.assertIn("$('#verTag').textContent = `V${cfg.version || '?'}`;", app)

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (58, 58))
        self.assertRegex(read("app.js"), r"const NEED_API = (5[89]|[6-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("dessins.js", "panels.js", "app.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
