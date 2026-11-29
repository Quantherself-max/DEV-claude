"""V60 : positions longue et courte dans les outils de dessin, comme sur TradingView : zone d'objectif et zone de stop autour de l'entrée,
chacune avec sa couleur (réglable), étiquettes (prix, écart en %, ratio, quantité et dollars pour le montant risqué), et ce qu'est devenue la
position sur les bougies (en attente de l'entrée, en cours, objectif atteint, stop touché)."""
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

# Faux graphique : bougies d'une heure de 60 pixels (la dernière à l'heure 100 h), prix = 1000 - y. Bougies : prix 100 sauf deux bougies
# (heure 90 : plus haut 112 ; heure 95 : plus bas 92), pour vérifier dans quel ordre l'objectif et le stop sont touchés.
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
for (let i = 0; i < 50; i++) {
  const t = LAST - (49 - i) * H, hr = t / H;
  candles.push([t, 100, hr === 90 ? 112 : 101, hr === 95 ? 92 : 99, 100]);
}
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
T.p = panel; T.store = {v: 1, s: {}, def: {}}; T.sel = null; T.undoS = [];
T.ctx = {measureText: s => ({width: s.length * 7})}; T.body = {clientWidth: 960, clientHeight: 700};
const G = T.geo();
const pos = (type, t1, p, tp, sl, risk) => ({id: type + t1, type, t1: t1 * H, t2: (t1 + 20) * H, p, tp, sl, risk, tpColor: '#26a69a', slColor: '#ef5350', fill: 0.2});
const out = {};
const info = it => { const r = T.posInfo(it); return {st: r.st, at: r.at == null ? null : r.at / H, rr: +r.rr.toFixed(4), qty: +r.qty.toFixed(6), gain: +r.gain.toFixed(4)}; };
out.longTp = info(pos('long', 85, 100, 110, 95, 50));          // l'objectif (112 à l'heure 90) avant le stop (92 à l'heure 95)
out.longStop = info(pos('long', 91, 100, 110, 95, 0));         // après l'heure 90 : seul le stop est touché
out.shortTp = info(pos('short', 91, 100, 94, 105, 0));          // courte : le plus bas 92 atteint l'objectif 94
out.wait = info(pos('long', 85, 120, 130, 115, 0));             // le prix n'atteint jamais l'entrée
out.open = info(pos('long', 96, 100, 120, 80, 0));              // entrée touchée, ni objectif ni stop
const it = Object.assign(pos('long', 85, 100, 110, 95, 50), {info: true});   // V62 : chiffres affichés (double-clic)
T.store.s.SOLUSDT = [it];
const g = T.geom(it, G);
out.labels = g.plabs.map(b => b.lines.join(' / '));
out.handles = g.hs.map(h => (h.tk || '') + (h.pk || ''));
out.hitZone = (T.hit({x: (g.pos.l + g.pos.r) / 2, y: (g.pos.ye + g.pos.yt) / 2}, G) || {}).id;
const bad = Object.assign({}, it, {tp: 90, sl: 105});
D.fixPos(bad); out.fixed = [bad.tp > bad.p, bad.sl < bad.p];
const mv = JSON.parse(JSON.stringify(it)); T.shift(mv, it, 120, -10, G);
out.moved = [(mv.t1 - it.t1) / H, mv.p - it.p, mv.tp - it.tp, mv.sl - it.sl];
T.save = () => {}; T.showFloat = () => {}; T.render = () => {};
const fl = JSON.parse(JSON.stringify(it)); T.store.s.SOLUSDT = [fl]; T.flip(fl);
out.flip = [fl.type, fl.tp, fl.sl];
T.remember(Object.assign({}, it, {tpColor: '#2962ff', slColor: '#ff9800', risk: 250}));
out.shared = [T.style('short').tpColor, T.style('short').slColor, T.style('short').risk];
out.valid = [D.valid(it), D.valid(Object.assign({}, it, {tp: null}))];
console.log(JSON.stringify(out));
"""


class PositionLogicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node absent")
        r = subprocess.run(["node", "-e", NODE, str(WEB / "dessins.js")], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.o = json.loads(r.stdout.strip().splitlines()[-1])

    def test_outcome_on_the_candles(self):
        o = self.o
        self.assertEqual((o["longTp"]["st"], o["longTp"]["at"]), ("tp", 90))
        self.assertEqual((o["longStop"]["st"], o["longStop"]["at"]), ("stop", 95))
        self.assertEqual(o["shortTp"]["st"], "tp")
        self.assertEqual(o["wait"]["st"], "wait")
        self.assertEqual(o["open"]["st"], "open")

    def test_ratio_quantity_and_dollars(self):
        r = self.o["longTp"]
        self.assertEqual(r["rr"], 2.0)                                  # objectif à 10, stop à 5
        self.assertEqual(r["qty"], 10.0)                                # 50 $ risqués / 5 $ par unité
        self.assertEqual(r["gain"], 100.0)
        lab = self.o["labels"]
        self.assertEqual(lab[0], "Objectif 110.00 (+10,00 %) · +100 $")
        self.assertEqual(lab[1], "Stop 95.00 (−5,00 %) · −50 $")
        self.assertIn("Ratio 2,00 · 10,00 SOL (1 000 $)", lab[2].replace(" ", " ").replace("\xa0", " "))
        self.assertIn("objectif atteint", lab[2])

    def test_handles_move_and_sides(self):
        o = self.o
        self.assertEqual(o["handles"], ["t1p", "tp", "sl", "t2"])         # entrée, objectif, stop, largeur
        self.assertEqual(o["hitZone"], "long85")                         # on prend la position par sa zone
        self.assertEqual(o["fixed"], [True, True])                       # objectif au-dessus, stop en dessous pour une longue
        self.assertEqual(o["moved"][0], 2)
        self.assertAlmostEqual(o["moved"][1], 10)
        self.assertAlmostEqual(o["moved"][2], 10)                        # objectif et stop suivent
        self.assertAlmostEqual(o["moved"][3], 10)
        self.assertEqual(o["flip"], ["short", 90, 105])                  # inversée autour de l'entrée
        self.assertEqual(o["shared"], ["#2962ff", "#ff9800", 250])       # couleurs et risque repris par l'autre sens
        self.assertEqual(o["valid"], [True, False])


class PageTest(unittest.TestCase):
    def test_tools_and_settings(self):
        js = read("dessins.js")
        for s in ("['long', 'Position longue", "['short', 'Position courte", "btn('tpColor'", "btn('slColor'", "btn('risk'", "btn('flip'",
                  "data-cc data-k=\"${a}\"", "data-risk", "'lt.histRiskUsd'", "KeyL: 'long', KeyS: 'short'", "dScan", "static fixPos(it)",
                  "en attente de l\\'entrée", "objectif atteint ✓", "stop touché ✗"):
            self.assertIn(s, js, s)
        self.assertIn("dScan(t0, t1, fn) {", read("tpo.js"))             # aussi sur le graphique TPO
        css = read("style.css")
        for s in (".dtpop .dtpt{", ".dtpop .dtnote{", ".dtcust input[type=number]{"):
            self.assertIn(s, css, s)

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (60, 60))
        self.assertRegex(read("app.js"), r"const NEED_API = (6\d|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("dessins.js", "tpo.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
