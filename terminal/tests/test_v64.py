"""V64 : suivi du trade sur les positions longue et courte dessinées, comme sur TradingView : dès que le prix touche l'entrée, une zone plus
foncée et un trait pointillé vont de la bougie d'entrée au prix actuel (couleur de l'objectif si le trade gagne, du stop s'il perd), et
s'arrêtent sur la bougie où l'objectif ou le stop est touché ; le résultat en cours s'ajoute aux chiffres du double-clic."""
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

# Faux graphique de test_v60 : bougies d'une heure de 60 pixels (la dernière à l'heure 100 h, en cours : clôture 503), prix = 1000 - y.
# Bougies 500 ± 2 sauf : heure 90 plus bas 490, heure 95 plus haut 530.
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
  candles.push([t, 500, hr === 95 ? 530 : 502, hr === 90 ? 490 : 498, hr === 100 ? 499 : 500]);
}
const live = {time: LAST, open: 500, high: 502, low: 498, close: 503};
ctx.LT = {st: {symbol: 'SOLUSDT', tf: '1h', data: {symbol: 'SOLUSDT', candles}, lastBarObj: live}, TF_SEC: {'1h': H}, fmtP: p => p.toFixed(2)};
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
const G = T.geo(), out = {};
const pos = (type, t1, p, tp, sl, extra) => Object.assign({id: type + t1, type, t1: t1 * H, t2: (t1 + 30) * H, p, tp, sl, risk: 100, tpColor: '#26a69a', slColor: '#ef5350', fill: 0.2}, extra || {});
const view = it => {
  const g = T.geom(it, G), I = g.pinfo, k = g.track;
  return {st: I.st, inAt: I.inAt == null ? null : I.inAt / H, out: I.out, pnlPct: I.pnlPct == null ? null : +I.pnlPct.toFixed(3), pnl: I.pnl == null ? null : +I.pnl.toFixed(2),
    track: k ? {xa: k.xa, xb: k.xb, y: k.y, done: k.done, col: k.col} : null, labels: (g.plabs || []).map(b => b.lines.join(' / '))};
};
out.open = view(pos('long', 92, 500, 540, 490, {info: true}));         // entrée touchée à l'heure 92, ni objectif ni stop : prix actuel 503
out.winning = view(pos('long', 96, 501, 540, 480));                   // longue à 501, prix actuel 503 : elle gagne
out.short = view(pos('short', 96, 500, 470, 520));                     // courte à 500 : prix 503, elle perd
out.tp = view(pos('long', 92, 500, 520, 480));                         // objectif 520 touché à l'heure 95 (plus haut 530)
out.stop = view(pos('long', 86, 500, 540, 492));                       // stop 492 touché à l'heure 90 (plus bas 490)
out.wait = view(pos('long', 92, 600, 650, 580));                       // jamais touchée
console.log(JSON.stringify(out));
"""


class TrackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node absent")
        r = subprocess.run(["node", "-e", NODE, str(WEB / "dessins.js")], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.o = json.loads(r.stdout.strip().splitlines()[-1])

    def test_open_trade_follows_the_price(self):
        o = self.o["open"]
        self.assertEqual((o["st"], o["inAt"], o["out"]), ("open", 92, 503))   # prix actuel : la bougie en cours
        self.assertAlmostEqual(o["pnlPct"], 0.6)
        self.assertAlmostEqual(o["pnl"], 30.0)                                  # 100 $ risqués sur 10 $ : 10 unités × 3 $
        t = o["track"]
        self.assertEqual((t["xa"], t["xb"], t["y"], t["done"], t["col"]), (600 - 8 * 60, 600, 497, False, "#26a69a"))
        self.assertIn("en cours +0,60 % · +30 $", o["labels"][2])

    def test_colour_says_winning_or_losing(self):
        self.assertEqual(self.o["winning"]["track"]["col"], "#26a69a")
        s = self.o["short"]
        self.assertEqual((s["st"], s["track"]["col"]), ("open", "#ef5350"))      # courte à 500, prix 503 : elle perd
        self.assertLess(s["pnlPct"], 0)

    def test_stops_on_the_exit_candle(self):
        tp, stop = self.o["tp"], self.o["stop"]
        self.assertEqual((tp["st"], tp["out"], tp["track"]["done"], tp["track"]["xb"], tp["track"]["y"]), ("tp", 520, True, 600 - 5 * 60, 480))
        self.assertEqual((stop["st"], stop["out"], stop["track"]["col"], stop["track"]["xb"]), ("stop", 492, "#ef5350", 600 - 10 * 60))
        self.assertIsNone(self.o["wait"]["track"])                              # entrée pas touchée : rien de plus
        self.assertEqual(self.o["tp"]["labels"], [])                            # chiffres toujours cachés sans double-clic


class PageTest(unittest.TestCase):
    def test_wired(self):
        js = read("dessins.js")
        for s in ("track(it, g, G) {", "g.track = this.track(it, g, G);", "const tr = g.track;", "inAt, last, out, pnlPct:",
                  "fn(c[0], live ? lb.high : c[2], live ? lb.low : c[3], live ? lb.close : c[4])"):
            self.assertIn(s, js, s)
        self.assertIn("fn(T[i], b[0], b[1], b[2])", read("tpo.js"))           # aussi sur le graphique TPO

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (64, 64))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[4-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("dessins.js", "tpo.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
