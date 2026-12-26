"""V69 : nouvelle interface. Ici : les outils de dessin (chacun se place, se déplace et se garde), la bibliothèque de graphiques, le recadrage du
prix au changement de paire, et les calculs des pages Quant, Macro, Idées, Backtest et de la vue Gamma, exécutés comme dans le navigateur."""
from __future__ import annotations
import ast
import email
import email.policy
import io
import json
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import tokenize
import unittest
import zlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import server
from alerts import macrocard
from alerts.notifier import TelegramNotifier
from data import fed
from data import reports as reports_mod
from engine import flowstrat, macro, subcharts
from engine import macroweek as mw

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")

# Faux navigateur : juste ce dont les calculs ont besoin. Les fichiers de la page partagent la même portée, comme des balises <script>.
PRELUDE = r"""
const vm = require('vm'), fs = require('fs'), store = {}, out = {};
const ctx = {console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {}, queueMicrotask,
  localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; }}};
ctx.window = ctx; ctx.innerWidth = 1440; ctx.innerHeight = 900; ctx.addEventListener = () => {}; ctx.dispatchEvent = () => {};
vm.createContext(ctx);
const load = (...F) => F.forEach(f => vm.runInContext(fs.readFileSync(process.argv[1] + '/' + f, 'utf8'), ctx, {filename: f}));
const get = n => vm.runInContext(n, ctx);
const near = (a, b, e = 1e-6) => Math.abs(a - b) <= e;
"""


# De quoi charger toutes les pages sans navigateur : tout élément demandé répond, rien n'est dessiné.
BROWSER = r"""
const el = new Proxy(function () {}, {get: (t, k) => k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? function* () {} : k === 'length' ? 0 : el, set: () => true, apply: () => el, construct: () => el});
Object.assign(ctx, {document: el, history: el, LightweightCharts: el, navigator: {userAgent: ''}, location: {hash: ''}, screen: {}, performance: {now: () => 0}, Image: class {}, Path2D: class {}, HTMLElement: class {},
  matchMedia: () => ({matches: false, addEventListener() {}}), ResizeObserver: class { observe() {} }, fetch: () => new Promise(() => {}), requestAnimationFrame: () => 0, getComputedStyle: () => el});
"""


def node(script: str, timeout: int = 60) -> dict:
    if not shutil.which("node"):
        raise unittest.SkipTest("node absent")
    r = subprocess.run(["node", "-e", PRELUDE + script + "\nconsole.log(JSON.stringify(out));", str(WEB)], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


# Faux graphique : 200 bougies d'une heure de 6 pixels, prix = 100 + (300 - y) / 10. Le prix ondule, avec du volume.
CHART = r"""
load('profil.js', 'formes.js', 'dessins.js');
const D = get('Dessins'), F = get('Formes'), H = 3600, N = 200, LAST = 1000 * H, candles = [];
for (let i = 0; i < N; i++) { const c = 100 + 8 * Math.sin(i / 14) + i * 0.02, o = c - 0.4 * Math.cos(i); candles.push([LAST - (N - 1 - i) * H, o, Math.max(o, c) + 0.6, Math.min(o, c) - 0.5, c, 50 + (i * 37) % 41]); }
vm.runInContext('var LT;', ctx);
ctx.LT = {st: {symbol: 'BTCUSDT', tf: '1h', data: {symbol: 'BTCUSDT', candles}, lastBarObj: null}, TF_SEC: {'1h': H, '4h': 4 * H, '1d': 24 * H}, barEnd: t => t + H, serverNow: () => LAST * 1000, api: async () => ({}), fmtP: p => p.toFixed(2), fmtQty: q => q.toFixed(1)};
const XR = 1100, ts = {
  timeToCoordinate: t => (t - LAST) % H === 0 && t <= LAST && t >= candles[0][0] ? XR + (t - LAST) / H * 6 : null,
  coordinateToLogical: x => (x - XR) / 6 + N - 1, logicalToCoordinate: i => (i - N + 1) * 6 + XR,
  coordinateToTime: x => { const i = Math.round((x - XR) / 6 + N - 1); return i >= 0 && i < N ? candles[i][0] : null; }};
const panel = {n: N, lastBar: LAST, series: {priceToCoordinate: v => 300 - (v - 100) * 10, coordinateToPrice: y => 100 + (300 - y) / 10}, chart: {timeScale: () => ts},
  plotWidth: () => 1200, candleBottom: h => h - 30, layout: () => ({d: ctx.LT.st.data, xr: XR, plotW: 1200, barW: 6}), timeX: (t, L) => XR + (t - LAST) / H * 6};
const T = Object.create(D.prototype);
T.p = panel; T.store = {v: 1, s: {}, def: {}, fav: [], last: {}}; T.sel = null; T.undoS = []; T.hov = null; T.tool = 'cur';
T.ctx = {measureText: s => ({width: String(s).length * 7})}; T.body = {clientWidth: 1260, clientHeight: 700};
T.save = () => {}; T.showFloat = () => {}; T.render = () => {}; T.winOn = () => {}; T.winOff = () => {}; T.cursor = () => {}; T.setTool = k => { T.tool = k; }; T.select = id => { T.sel = id; };
T.openEd = it => { it.text = 'mon texte'; T.added = it; };
const G = T.geo(), TOOLS = D.GROUPS.flatMap(g => g[2].flatMap(s => s[1]));
const finite = v => typeof v !== 'number' || isFinite(v);
const flat = q => Array.isArray(q) ? q.every(flat) : q && typeof q === 'object' ? Object.values(q).every(flat) : finite(q);
// un outil, posé par des clics comme dans le terminal : renvoie le dessin
function place(k, P) {
  T.added = null; T.add = it => { it.id = 'd_' + k; T.added = it; }; T.tool = k; T.mk = null;
  T.begin({x: P[0][0], y: P[0][1]}, null);
  if (T.mk) {
    const n = T.mk.n;
    if (n === 0) { P.slice(1).concat(P.map(p => [p[0] + 90, p[1] + 25])).forEach(p => T.mkMove({x: p[0], y: p[1]}, null)); T.mkUp(); }
    else { T.mkUp(); for (let i = 1; T.mk && i < P.length; i++) { T.mk.down = true; T.mkPoint({x: P[i][0], y: P[i][1]}, null); if (T.mk) T.mkUp(); } if (T.mk) T.mkEnd(); }
  }
  const it = T.added; if (it) it.id = 'd_' + k; return it;
}
"""


class DrawingToolsTest(unittest.TestCase):
    """Chaque outil de la barre de gauche se pose par des clics, se trace sans erreur, se déplace, et survit à l'enregistrement."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(CHART + r"""
const pts = [[300, 300], [420, 220], [520, 330], [610, 180], [700, 340], [780, 230], [860, 300]];
out.tools = TOOLS; out.n = new Set(TOOLS).size; out.bad = {}; out.moved = {}; out.kinds = {};
for (const k of TOOLS) {
  try {
    const it = place(k, pts); if (!it) { out.bad[k] = 'rien de posé'; continue; }
    const copy = JSON.parse(JSON.stringify(it)); out.kinds[k] = it.type;
    if (!D.valid(copy)) out.bad[k] = 'refusé à la relecture';
    const g = T.geom(copy, G); if (!g) { out.bad[k] = 'pas de tracé'; continue; }
    if (!flat([g.segs, g.boxes, g.hs, g.P || []])) out.bad[k] = 'coordonnée impossible';
    if (!(g.segs.length || g.boxes.length || (g.P || []).length || g.pos || g.txt || g.tbox || copy.type === 'text')) out.bad[k] = 'tracé vide';
    if (!D.nameOf(k) || D.nameOf(k) === k) out.bad[k] = 'pas de nom';
    if (!D.icon(k)) out.bad[k] = 'pas d\'icône';
    const mv = JSON.parse(JSON.stringify(it)); T.shift(mv, copy, 60, -20, G);
    const first = o => o.pts ? o.pts[0] : [o.t1 ?? o.t ?? null, o.p1 ?? o.p ?? null], a = first(copy), b = first(mv);
    out.moved[k] = [a[0] == null ? null : +((b[0] - a[0]) / H).toFixed(3), a[1] == null ? null : +(b[1] - a[1]).toFixed(3)];
  } catch (e) { out.bad[k] = e.message; }
}
// figures dégénérées : points confondus, à la verticale, à l'envers, hors de l'écran : jamais d'erreur ni de coordonnée impossible
out.odd = {};
const ODD = {confondus: [[400, 250], [400, 250], [400, 250], [400, 250], [400, 250], [400, 250], [400, 250]], vertical: pts.map((p, i) => [400, 200 + 30 * i]), plat: pts.map((p, i) => [300 + 60 * i, 260]),
  envers: pts.slice().reverse(), dehors: pts.map(p => [p[0] - 2600, p[1] - 900]), futur: pts.map(p => [p[0] + 700, p[1]])};
for (const f of Object.keys(F.DEFS)) for (const [w, P] of Object.entries(ODD)) {
  const n = F.DEFS[f].n, m = n > 0 ? n : 5, it = Object.assign({id: 'x', type: f, pts: P.slice(0, m).map(p => [T.xt(p[0]) ?? LAST, T.yp(p[1])])}, F.DEFS[f].def);
  if (F.DEFS[f].text) it.text = 'note';
  try { const g = T.geom(it, G); if (g && !flat([g.hs, g.P, g.boxes])) out.odd[f + ' ' + w] = 'coordonnée impossible'; } catch (e) { out.odd[f + ' ' + w] = e.message; }
}
""")

    def test_more_than_fifty_tools_each_with_name_and_icon(self):
        self.assertGreaterEqual(self.r["n"], 50)
        self.assertEqual(len(self.r["tools"]), self.r["n"])                    # aucun outil en double dans la barre
        self.assertEqual(self.r["bad"], {})

    def test_the_tools_tradingview_users_look_for(self):
        for k in ("trend", "ray", "hline", "vline", "cross", "channel", "regr", "pitch", "fib", "fibx", "gannfan", "xabcd", "hns", "ell5", "long", "short", "forecast", "mprice", "avwap", "fvp",
                  "brush", "hilite", "arrow", "rect", "ellipse", "path", "text", "callout", "emoji"):
            self.assertIn(k, self.r["tools"], k)

    def test_moving_keeps_candles_and_price_gap(self):
        for k, (dt, dp) in self.r["moved"].items():
            if dt is not None:
                self.assertAlmostEqual(dt, 10, 2, k)                           # 60 pixels = 10 bougies
            if dp is not None:
                self.assertAlmostEqual(dp, 2, 2, k)                            # 20 pixels vers le haut = 2 de prix

    def test_odd_points_never_break_the_chart(self):
        self.assertEqual(self.r["odd"], {})

    def test_no_label_left_from_a_drawing_out_of_sight(self):
        """Un Fibonacci resté plus à gauche que l'écran n'écrit plus ses niveaux au bord ; à l'écran, ils sont bien écrits."""
        r = node(CHART + r"""
const at = dx => ['fib', 'fibx'].map(f => { const n = F.DEFS[f].n, P = [[300, 420], [420, 120], [500, 300]].slice(0, n).map(p => [T.xt(p[0] + dx) ?? LAST, T.yp(p[1])]);
  return T.geom(Object.assign({id: 'x', type: f, pts: P}, F.DEFS[f].def), G).P.filter(o => o.k === 't' && o.s).length; });
out.seen = at(0); out.left = at(-900); out.right = at(3000);
""")
        self.assertTrue(all(n >= 5 for n in r["seen"]), r)
        self.assertEqual((r["left"], r["right"]), ([0, 0], [0, 0]))


class DrawingResultTest(unittest.TestCase):
    """Les outils qui calculent quelque chose donnent le bon chiffre."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(CHART + r"""
const texts = g => (g.P || []).filter(p => p.k === 't').map(p => p.s), at = (i, p) => [LAST - (N - 1 - i) * H, p], put = (type, P, o) => Object.assign({id: 'a', type, pts: P}, F.DEFS[type].def, o);
// Fibonacci : 100 → 110 : le niveau 0,618 est à 110 - 6,18
out.fib = texts(T.geom(put('fib', [at(60, 100), at(90, 110)], {lp: true}), G));
// mesures : +10 % en 30 bougies d'une heure
out.mprice = texts(T.geom(put('mprice', [at(60, 100), at(90, 110)]), G)).join(' | ');
out.mdate = texts(T.geom(put('mdate', [at(60, 100), at(90, 110)]), G)).join(' | ');
out.mboth = texts(T.geom(put('mboth', [at(60, 100), at(90, 110)]), G)).join(' | ');
// ligne avec mesures et ligne avec angle
out.info = texts(T.geom({id: 'i', type: 'trend', stats: true, t1: at(60, 0)[0], p1: 100, t2: at(90, 0)[0], p2: 95, color: '#fff', w: 1, st: 0}, G)).join(' | ');
// VWAP ancré, recalculé à la main
const from = 120, bars = candles.slice(from); let pv = 0, vv = 0; bars.forEach(c => { const m = (c[2] + c[3] + c[4]) / 3; pv += m * c[5]; vv += c[5]; });
const ga = T.geom(put('avwap', [at(from, 100)]), G), lines = ga.P.filter(p => p.k === 'l' && p.p.length > 10); out.vwap = [T.yp(lines[0].p[lines[0].p.length - 1][1]), pv / vv]; out.nl = lines.length;
// régression : la ligne du milieu passe par la droite des moindres carrés
const b2 = candles.slice(60, 91), n = b2.length; let sx = 0, sy = 0, xx = 0, xy = 0; b2.forEach((c, i) => { sx += i; sy += c[4]; xx += i * i; xy += i * c[4]; }); const k = (n * xy - sx * sy) / (n * xx - sx * sx), m = (sy - k * sx) / n;
const gr = T.geom(put('regr', [at(60, 0), at(90, 0)]), G); out.regr = [T.yp(gr.hs[0].y), m, T.yp(gr.hs[1].y), m + k * (n - 1)];
// profil de volume : le prix le plus échangé est entre le plus bas et le plus haut de la zone
const gp = T.geom(put('fvp', [at(60, 100), at(130, 100)]), G); out.prof = gp.P.length;
// visible seulement sur certaines unités de temps
out.vt = [['eq', '1h'], ['eq', '4h'], ['le', '4h'], ['ge', '4h'], ['ge', '1h']].map(v => T.shown({vt: v}));
// annuler puis rétablir, commun à tous les graphiques
D.all = [T]; T.closePop = () => {}; T.store.s = {BTCUSDT: [{id: 'z', type: 'hline', p: 1}]}; D.U = []; D.R = []; T.undoS = D.U; T.save = () => {};
T.pushUndo(); T.store.s.BTCUSDT = []; out.undo = [D.undo(), T.store.s.BTCUSDT.length, D.redo(), T.store.s.BTCUSDT.length, D.redo()];
// anciens dessins (avant la V69) : toujours valables
out.old = [{id: 'a', type: 'trend', t1: 1, p1: 2, t2: 3, p2: 4}, {id: 'b', type: 'hline', p: 3}, {id: 'c', type: 'rect', t1: 1, p1: 2, t2: 3, p2: 4}, {id: 'd', type: 'long', t1: 1, t2: 2, p: 3, tp: 4, sl: 2}].map(D.valid);
out.wrong = [{id: 'a', type: 'fib', pts: [[1, 2]]}, {id: 'a', type: 'fib', pts: [[1, null], [2, 3]]}, {id: 'a', type: 'inconnu', pts: [[1, 2]]}, {type: 'hline', p: 3}, null].map(D.valid);
""")

    def test_measures(self):
        r = self.r
        self.assertTrue(any(s.startswith("0,618") and "103.82" in s for s in r["fib"]), r["fib"])
        self.assertIn("+10,00\u00a0%", r["mprice"])
        self.assertIn("30 bougies", r["mdate"])
        self.assertIn("1 j 6 h", r["mdate"])
        for part in ("+10,00\u00a0%", "30 bougies"):
            self.assertIn(part, r["mboth"])
        self.assertIn("−5,00\u00a0%", r["info"])

    def test_vwap_and_regression_match_a_hand_calculation(self):
        r = self.r
        self.assertAlmostEqual(r["vwap"][0], r["vwap"][1], 6)
        self.assertAlmostEqual(r["regr"][0], r["regr"][1], 6)
        self.assertAlmostEqual(r["regr"][2], r["regr"][3], 6)
        self.assertGreater(r["prof"], 20)

    def test_visibility_undo_and_old_drawings(self):
        r = self.r
        self.assertEqual(r["vt"], [True, False, True, False, True])
        self.assertEqual(r["undo"], [True, 1, True, 0, False])
        self.assertEqual(r["old"], [True] * 4)
        self.assertEqual(r["wrong"], [False] * 5)


class ChartLibraryTest(unittest.TestCase):
    """viz.js : nombres en français, étiquettes qui ne se chevauchent pas, bulle d'aide à côté de l'élément, issue d'une idée."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(r"""
load('viz.js'); const V = get('VIZ');
out.num = [V.num(1234.5, 1), V.num(-0.0001, 1), V.num(-3.2, 1), V.num(null), V.sgn(2.5, 1), V.sgn(-2.5, 1), V.sgn(0.001, 1), V.pct(4.25, 1), V.pc(44.4), V.usd(-1.25e9), V.usd(3.4e6, true), V.usd(52000), V.usd(NaN)];
out.val = [V.val('0.3%'), V.val('-1.2%'), V.val('227K'), V.val('2.5M'), V.val(null)];
out.ev = [V.evName({key: 'CB_OTHER', country: 'JPY'}), V.evBrief({key: 'NFP', country: 'USD'}), V.evName({label: 'PCE core (inflation préférée de la Fed)'})];
// étiquettes : même hauteur, trop serrées, au bord : jamais l'une sur l'autre, jamais hors du cadre, dans l'ordre des prix
const rnd = (s => () => (s = (s * 16807) % 2147483647) / 2147483647)(7), bad = [];
for (let k = 0; k < 400; k++) {
  const n = 1 + Math.floor(rnd() * 12), rows = Array.from({length: n}, () => ({y: rnd() * 420 - 10})), A = V.spread(rows, 18, 0, 400);
  A.forEach((r, i) => { if (r.ly - 9 < -1e-6 || r.ly + 9 > 400 + 1e-6) bad.push('hors du cadre'); if (i && r.ly - A[i - 1].ly < 18 - 1e-6) bad.push('chevauchement'); if (i && r.y < A[i - 1].y) bad.push('ordre'); });
}
out.spread = bad.length; out.alone = V.spread([{y: 100}, {y: 300}], 18, 0, 400).map(r => r.ly); out.pack = V.spread([{y: 100}, {y: 104}, {y: 108}], 18, 0, 400).map(r => r.ly);
// barres et répartitions
out.bars = (V.hbars([{label: 'a', v: 50}, {label: 'b', v: 100}]).match(/width:([\d.]+)%/g) || []).join(); out.div = V.hbars([{label: 'a', v: -5}, {label: 'b', v: 10}]).includes('right:50%;width:25%');
out.safe = V.hbars([{label: '<img src=x onerror=1>', v: 1}]).includes('<img') || V.card({title: 't', help: '"><b>'}).includes('"><b>');
// graduations régulières et rondes
out.ticks = [V.ticks(0, 100, 5), V.ticks(-0.03, 0.03, 4), V.ticks(79500, 81200, 4)];
// issue d'une idée : gain en % du prix (r fois la distance du stop) ; une idée jamais exécutée ne compte pas
const t = {entry: 100, stop: 98, r: 3, result: 'tp'}; out.res = [V.resultOf(t), V.resultOf({...t, result: 'expired'}), V.resultOf({...t, r: -1, result: 'stop'}), V.resultOf({...t, r: 0.4, result: 'timeout'})];
out.risk = [V.riskOf(t), V.riskOf({entry: 100})];
// titre d'une plage grisée, à toutes les hauteurs : aucune ligne de la grille ne le traverse
const nul = new Proxy(function () {}, {get: (o, k) => k === Symbol.iterator ? function* () {} : nul, set: () => true, apply: () => nul});
const drawn = s => { let html = ''; const id = /data-vz="(\d+)"/.exec(V.slot(s))[1]; V.paint({querySelectorAll: () => [new Proxy({}, {get: (o, k) => k === 'dataset' ? {vz: id} : k === 'clientWidth' ? 700 : k in o ? o[k] : nul,
  set: (o, k, v) => { if (k === 'innerHTML') html = v; o[k] = v; return true; }})]}); return html; };
out.band = []; out.bandN = 0;
for (let h = 90; h <= 330; h += 5) for (const type of ['lines', 'bars']) {
  const X = Array.from({length: 60}, (_, i) => i * 864e5), y = X.map((_, i) => h / 10 * Math.sin(i / 7) + i / 9), html = drawn({type, h, x: X, y, series: [{name: 'a', color: '#fff', y}], bands: [{x0: X[30], x1: X[59], i0: 30, i1: 60, label: 'titre'}]});
  const m = /<text x="[\d.]+" y="([\d.]+)" class="lb">titre/.exec(html), g = [...html.matchAll(/y1="([\d.]+)" y2="[\d.]+" class="(?:gl|zr)"/g)].map(q => +q[1]);
  if (html.lastIndexOf(type === 'lines' ? 'class="ln"' : '<path') > html.indexOf('titre')) out.band.push('sous la courbe ' + type + ' ' + h);
  if (m && g.length) { out.bandN++; if (g.some(v => v > m[1] - 9 && v < +m[1] + 3)) out.band.push(type + ' ' + h); }
}
""")

    def test_french_numbers(self):
        r = self.r
        self.assertEqual([x.replace("\u202f", " ").replace("\u00a0", " ") for x in r["num"]],
                         ["1 234,5", "0,0", "−3,2", "–", "+2,5", "−2,5", "0,0", "+4,3 %", "44 %", "−1,25 Md$", "+3,4 M$", "52 k$", "–"])
        self.assertEqual([x.replace("\u202f", " ").replace("\u00a0", " ") for x in r["val"]], ["0,3 %", "−1,2 %", "227 000", "2,5 millions", ""])
        self.assertEqual(r["ev"], ["Banque du Japon", "Emploi US", "Inflation PCE sous-jacente"])

    def test_labels_never_overlap(self):
        r = self.r
        self.assertEqual(r["spread"], 0)
        self.assertEqual(r["alone"], [100, 300])                               # rien à écarter : à leur vraie hauteur
        self.assertEqual(r["pack"], [86, 104, 122])                            # le paquet reste centré sur ses prix
        self.assertEqual((r["bandN"], r["band"]), (98, []))

    def test_bars_ticks_and_safe_text(self):
        r = self.r
        self.assertEqual(r["bars"], "width:50%,width:100%")
        self.assertTrue(r["div"])
        self.assertFalse(r["safe"])                                            # rien de ce qui vient d'ailleurs n'est interprété comme du code
        for T in r["ticks"]:
            self.assertGreaterEqual(len(T), 2)
            steps = {round(b - a, 9) for a, b in zip(T, T[1:])}
            self.assertEqual(len(steps), 1, T)

    def test_result_of_an_idea(self):
        a, b, c, d = self.r["res"]
        self.assertEqual((a["word"], a["tone"], round(a["pct"], 6), a["counted"]), ("Objectif atteint", "up", 6, True))
        self.assertEqual((b["counted"], b["pct"]), (False, None))
        self.assertEqual((c["tone"], round(c["pct"], 6)), ("dn", -2))
        self.assertEqual((d["word"], d["tone"], round(d["pct"], 6)), ("Durée écoulée", "up", 0.8))
        self.assertEqual(self.r["risk"], [2, None])

    def test_help_bubble_sits_beside_the_element(self):
        r = node(r"""
const mk = () => ({style: {}, setAttribute() {}, set innerHTML(v) {}, hidden: true, offsetWidth: 300, offsetHeight: 90}); let el = null;
ctx.document = {addEventListener: () => {}, createElement: () => (el = mk()), body: {appendChild: () => {}}};
load('viz.js'); const V = get('VIZ'); out.over = [];
for (const [vw, vh] of [[1440, 900], [820, 700], [390, 800]]) { ctx.innerWidth = vw; ctx.innerHeight = vh;
  for (let x = 0; x < vw - 40; x += 23) for (let y = 0; y < vh - 24; y += 31) for (const w of [18, 120, 320]) {
    const b = {left: x, top: y, right: Math.min(vw, x + w), bottom: y + 20}; V.tip('<b>aide</b>', b.right, y + 10, b);
    const L = parseFloat(el.style.left), T = parseFloat(el.style.top), hit = L < b.right && L + 300 > b.left && T < b.bottom && T + 90 > b.top, off = L < 0 || T < 0 || L + 300 > vw + 0.5 && vw > 306 || T + 90 > vh + 0.5;
    if (hit || off) out.over.push([vw, x, y, w, L, T, hit, off]); } }
out.n = out.over.length; out.over = out.over.slice(0, 5);
""")
        self.assertEqual(r["n"], 0, r["over"])


class PriceScaleTest(unittest.TestCase):
    """Passer du BTC (80 000) au SOL (190) : l'échelle des prix redevient automatique, et les niveaux lointains ne l'écrasent pas."""

    def test_new_pair_resets_the_price_scale(self):
        js, tpo, mtf = read("panels.js"), read("tpo.js"), read("mtf.js")
        self.assertRegex(js, r"autoPrice\(\) \{ try \{ this\.chart\.priceScale\('right'\)\.applyOptions\(\{autoScale: true\}\)")
        self.assertRegex(js, r"this\.series\.setData\(bars\);[^\n]*this\.autoPrice\(\);")          # à chaque nouveau jeu de bougies (paire, unité de temps)
        self.assertIn("priceScale('right').applyOptions({autoScale: true})", tpo)
        self.assertIn("priceScale('right').applyOptions({autoScale: true})", mtf)

    def test_far_levels_do_not_flatten_the_candles(self):
        r = node(r"""
ctx.document = {createElement: () => ({getContext: () => ({}), style: {}, classList: {add() {}}}), addEventListener() {}};
load('panels.js'); const P = get('Panel');
out.near = P.fitRange(180, 200, [175, 204]); out.far = P.fitRange(180, 200, [60, 900, 80000]); out.mix = P.fitRange(180, 200, [193.5, 207, 207.1, NaN, null]); out.none = P.fitRange(180, 200, null);
""")
        self.assertEqual(r["near"], [175, 204])                                # niveaux proches : visibles
        self.assertEqual(r["far"], [180, 200])                                 # niveaux d'une autre époque ou d'une autre paire : ignorés
        self.assertEqual(r["mix"], [180, 207])
        self.assertEqual(r["none"], [180, 200])

# Faux terminal pour les pages : la paire affichée et les fonctions communes que les pages demandent à app.js
PAGE = r"""
vm.runInContext('var LT;', ctx);
const LTF = o => Object.assign({st: {symbol: 'BTCUSDT', cfg: {symbols: ['BTCUSDT', 'SOLUSDT', 'PUMPUSDT']}}, fmtP: p => String(p), serverNow: () => NOW, showErr: e => { throw e; }}, o);
const NOW = Date.UTC(2026, 11, 23, 12), H1 = 36e5, D1 = 864e5, clean = s => String(s).replace(/<[^>]+>/g, '').replace(/[\u202f\u00a0]/g, ' ').replace(/&#39;/g, "'");
ctx.document = {addEventListener: () => {}, createElement: () => ({style: {}}), body: {appendChild: () => {}}};
"""


class QuantPageTest(unittest.TestCase):
    """Page Quant : force d'un achat, lecture de qui achète, gros ordres et liquidations par bourse."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + r"""
load('viz.js', 'qtab.js'); const Q = get('QUANTV')._;
const h = Array.from({length: 200}, (_, i) => (i % 2 ? 1 : -1) * (i + 1));                       // 200 périodes : 1, 2, … 200 en taille
out.force = [Q.force(h, 100.5), Q.force(h, -150.5), Q.force(h, 0.5), Q.force(h, 1e9), Q.force(h.slice(0, 99), 5), Q.force(h, null), Q.force(h.concat(Array(50).fill(null)), 100.5)];
out.roll = Q.roll([1, 2, 3, null, 5], 2); out.cum = Q.cum([1, null, -3]);
const t0 = Date.UTC(2026, 0, 1, 10, 45);                                                          // 10 h 45 : la tranche d'une heure commence à 10 h
out.pack = Q.pack([0, 1, 2, 3, 4].map(i => t0 + i * 9e5), H1, [[1, 2, 3, null, 5]]); out.pack.x = out.pack.x.map(t => new Date(t).toISOString().slice(11, 16));
out.word = [0, 19, 20, 54, 55, -19, -20, -90].map(Q.word);
const P = (s, l) => (s == null ? [] : [{label: 'Comptant', v: s}]).concat([{label: 'Perpétuels', v: l}]);
out.say = [60, 0, -60].flatMap(s => [60, 0, -60].map(l => Q.sayFlow(P(s, l)))); out.solo = [60, 0, -60].map(l => Q.sayFlow(P(null, l))); out.edge = [Q.sayFlow(P(29, 29)), Q.sayFlow(P(30, 30))];
// gros ordres : seuls ceux d'un million et plus comptent
const c = (a, b) => [[9e6, 9e6, 50, 50], a, b], venues = [{id: 'cb', name: 'Coinbase', market: 'spot'}, {id: 'bn', name: 'Binance', market: 'perp'}, {id: 'zz', name: 'Muette', market: 'perp'}];
const ord = {venues: {cb: {c: c([3e6, 1e6, 2, 1], [5e6, 0, 1, 0]), cover: 1}, bn: {c: c([1e6, 4e6, 1, 3], [0, 6e6, 0, 1]), cover: 0.5}}, top: [{v: 'bn', s: -1, usd: 6e6, t: Date.now() - 6e4}, {v: 'cb', s: 1, usd: 4e5, t: Date.now()}]};
const cex = {ok: true, classes: [1e5, 1e6, 5e6], windows: [1, 24], venues, orders: {'1': ord, '24': ord}, liqEx: [{id: 'binance', name: 'Binance'}, {id: 'okx', name: 'OKX'}],
  liq: {'24': {long: 3e6, short: 1e6, ex: {binance: {long: 2e6, short: 1e6, cover: 1}, okx: {long: 1e6, short: 0, cover: 0.4}}, top: [{side: 'long', usd: 9e5, px: 80100, ex: 'okx', t: Date.now() - 36e5}]}}};
const lt = LTF(); Q.set({LT: lt, cex});
out.bigs = Q.bigs('24'); out.none = Q.bigs('72'); out.whale = clean(Q.whaleCard()); out.liq = clean(Q.exLiq());
lt.st.symbol = 'SOLUSDT'; out.sol = [clean(Q.whaleCard()).includes('Le Bitcoin sert de repère pour SOL') || clean(Q.whaleCard()).includes('incomplète'), Q.exLiq()];
""")

    def test_strength_compares_with_the_past_month(self):
        self.assertEqual(self.r["force"], [50, -75, 0, 100, None, None, 50])     # part des périodes plus calmes ; rien sans assez d'historique

    def test_groups_follow_the_clock(self):
        self.assertEqual(self.r["roll"], [3, 5, 3, 5])
        self.assertEqual(self.r["cum"], [1, 1, -2])
        self.assertEqual(self.r["pack"], {"x": ["10:00", "11:00"], "cols": [[1, 10]]})

    def test_words(self):
        self.assertEqual(self.r["word"], ["Équilibre", "Équilibre", "Plutôt acheteur", "Plutôt acheteur", "Nettement acheteur", "Équilibre", "Plutôt vendeur", "Nettement vendeur"])
        self.assertEqual(self.r["say"], ["Argent réel et levier achètent ensemble.", "L'argent réel achète, le levier ne suit pas encore.", "L'argent réel achète, le levier vend.",
                                         "Seul le levier achète, l'argent réel ne suit pas.", "Achats et ventes s'équilibrent.", "Seul le levier vend, l'argent réel ne suit pas.",
                                         "L'argent réel vend, le levier achète : mouvement plus fragile.", "L'argent réel vend, le levier ne suit pas encore.", "Argent réel et levier vendent ensemble."])
        self.assertEqual(self.r["solo"], ["Le levier achète.", "Personne ne prend la main.", "Le levier vend."])
        self.assertEqual(self.r["edge"], ["Achats et ventes s'équilibrent.", "Argent réel et levier achètent ensemble."])

    def test_big_orders_and_liquidations(self):
        r = self.r
        self.assertEqual([(b["id"], b["buy"], b["sell"], b["net"], b["n"]) for b in r["bigs"]], [("cb", 8e6, 1e6, 7e6, 4), ("bn", 1e6, 10e6, -9e6, 5)])
        self.assertIsNone(r["none"])                                             # fenêtre absente : pas de chiffre inventé
        self.assertIn("2,0 M$ de ventes de plus que d'achats", r["whale"])
        self.assertIn("L'argent réel achète, le levier vend.", r["whale"])
        self.assertIn("la journée est incomplète", r["whale"])                   # une bourse lue la moitié du temps : dit clairement
        self.assertNotIn("400 k$", r["whale"])                                   # sous le million : pas dans la liste
        self.assertIn("La plus grosse : 900 k$ d'acheteurs vers 80 100 sur OKX", r["liq"])
        self.assertIn("Enregistrement incomplet pour OKX", r["liq"])
        self.assertEqual(r["sol"], [True, ""])


class MacroPageTest(unittest.TestCase):
    """Page Macro : l'aiguille du vent, les annonces à venir sans doublon, les probabilités comparées à l'habitude."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + r"""
load('viz.js', 'macro.js'); const M = get('Macro')._;
out.wind = [-9, -2, -0.75, -0.74, 0, 0.74, 0.75, 1.99, 2, 5, 40].map(M.windPos); out.wnull = M.windPos(null); out.bias = [-100, -60, -15, 0, 15, 60, 100].map(M.biasPos);
let last = -101; out.mono = true; for (let s = -6; s <= 6; s += 0.05) { const v = M.windPos(+s.toFixed(2)); if (v < last - 1e-9) out.mono = false; last = v; }
const ev = (id, h, title, o) => Object.assign({id, t: NOW + h * H1, title, label: title, country: 'USD', impact: 3, forecast: '0.3%', previous: '0.2%'}, o);
M.set({LT: LTF(), per: 'w', an: {macro: {upcoming: [ev('a', -2, 'Déjà passée'), ev('b', 5, 'CPI', {typical: {x: 1}}), ev('c', 5, 'CPI core'), ev('d', 5, 'Ventes', {country: 'EUR'}), ev('e', 30, 'PIB'), ev('f', 40, 'PIB')]}},
  w: {current: true, view: {upcoming: [ev('b', 5, 'CPI', {estimateText: '0,31 %'})]}}});
out.ev = M.events().map(e => [e.id, e.also.map(z => z.id), !!e.typical, e.estimateText || '']);
out.fng = [0, 25, 26, 45, 46, 55, 56, 75, 76, 100].map(M.FNG);
const fedText = (cuts, cutsChange) => { M.set({w: {current: true, view: {fed: {cuts, cutsChange, lo: 3.5, hi: 3.75, path: [{m: 0, r: 3.6}, {m: 12, r: 3.1}], dots: []}}}}); return M.part('fed').replace(/<[^>]*>/g, '').replace(/\u00a0/g, ' ').match(/(Le marché|L'attente) .*?(moins|plus|an|connue)\.(?! Sur)/)[0]; };
out.cuts = [[1.97, -2.04], [1.94, 1], [-1, 0], [0.1, 0.4], [null, null]].map(q => fedText(...q));
const pub = (key, title, d, got, exp, prev, dir, surprise) => ({id: title + d, key, title, label: title, t: NOW - d * D1, country: 'USD', impact: 3, past: true, forecast: exp, previous: prev, actual: got ? {text: got} : null, dir, surprise});
M.set({w: {current: true, events: [pub('FOMC', 'Fed 1', 1, '3.75%', '3.75%', '4.00%', -1), pub('FOMC', 'Fed 2', 2, '4.00%', '3.75%', '4.00%', 0), pub('FOMC', 'Fed 3', 3, '4.25%', '4.00%', '4.00%', 1),
  pub('FOMC', 'Fed 4', 4, '4.00%', '4.00%', '', 0), pub('FOMC', 'Communiqué', 2, '', '', '', null), pub('SPEECH', 'Discours', 2.5, '', '', '', null), pub('CPI', 'CPI', 5, '0.2%', '0.3%', '0.3%', -1, -0.1), pub('UNRATE', 'Chômage', 6, '4.4%', '4.3%', '4.3%', 1, 0.1),
  pub('CLAIMS', 'Inscriptions', 7, '228K', '223K', '223K', 0, 5)]}});
out.past = M.part('past').split('class="evp"').slice(1).map(q => [/<div><b>(.*?)<\/b>/.exec(q)[1], (/class="tg">(.*?)</.exec(q) || [])[1] || '']);
""")

    def test_needle_agrees_with_the_word(self):
        w = [round(v, 6) for v in self.r["wind"]]
        self.assertEqual([w[1], w[2], w[4], w[6], w[8], w[10], w[0]], [-61, -21, 0, 21, 61, 98, -98])       # 0,75 et 2 : les seuils des mots « favorable » et « très favorable »
        self.assertLess(w[5], 20)
        self.assertLess(w[7], 60)
        self.assertTrue(self.r["mono"])                                          # un vent plus fort pousse toujours l'aiguille plus loin
        self.assertIsNone(self.r["wnull"])
        self.assertEqual(self.r["bias"], [-98, -61, -21, 0, 21, 61, 98])

    def test_upcoming_events_are_grouped_and_unique(self):
        ev = self.r["ev"]
        self.assertEqual([e[0] for e in ev], ["b", "d", "e"])                    # passée retirée, doublon du même jour retiré, un rendez-vous par heure et par pays
        self.assertEqual(ev[0], ["b", ["c"], True, "0,31 %"])                    # l'estimation du bilan complète l'annonce du calendrier

    def test_number_of_rate_cuts_in_plain_french(self):
        self.assertEqual(self.r["cuts"], ["Le marché attend 2 baisses d'un quart de point d'ici un an. Sur la semaine : 2 baisses de moins.",
                                          "Le marché attend 1,9 baisse d'un quart de point d'ici un an. Sur la semaine : 1 baisse de plus.",
                                          "Le marché attend 1 hausse d'un quart de point d'ici un an.",
                                          "Le marché n'attend aucun changement de taux d'ici un an. Sur la semaine : 0,4 baisse de plus.",
                                          "L'attente du marché n'est pas encore connue."])

    def test_fed_decision_is_not_read_as_a_miss(self):
        self.assertEqual(self.r["past"], [["Fed 1", "▼ taux baissé"], ["Fed 2", "taux inchangé"], ["Discours", ""], ["Fed 3", "▲ taux relevé"], ["Fed 4", "comme prévu"], ["CPI", "▼ en dessous"],
                                            ["Chômage", "▲ au-dessus"], ["Inscriptions", "comme prévu"]])                                    # communiqué sans chiffre retiré ; petit écart : le même mot que le bilan

    def test_sentiment_words(self):
        self.assertEqual(self.r["fng"], ["Peur extrême", "Peur extrême", "Peur", "Peur", "Neutre", "Neutre", "Avidité", "Avidité", "Avidité extrême", "Avidité extrême"])


class IdeasAndBacktestTest(unittest.TestCase):
    """Journal et Backtest : les résultats affichés sont ceux des trades, ni plus ni moins."""

    @classmethod
    def setUpClass(cls):
        rep = json.loads((ROOT / "reports" / "swing_ALL.json").read_text(encoding="utf-8"))      # V72 : la règle des idées a changé, son rapport aussi
        cls.rep = rep
        cls.r = node(PAGE + r"""
load('viz.js', 'ideas.js', 'backtest.js'); const I = get('Ideas')._, B = get('Backtest')._;
const t = (result, r, endAt, o) => Object.assign({status: 'closed', result, r, endAt, symbol: 'BTCUSDT', side: 'long'}, o);
const a = I.agg([t('stop', -1, 30), t('tp', 3, 10), t('timeout', 0.4, 20), t('late', null, 5), t('expired', 0, 6), t('nodata', null, 7), {status: 'active', r: 2}]);
out.agg = {n: a.n, w: a.w, l: a.l, r: a.r, dd: a.dd, curve: a.curve, tp: a.tp, stop: a.stop, end: a.end, rate: a.rate}; out.empty = (e => [e.n, e.rate, e.r, e.avgW])(I.agg([]));
const T = [[3, 5], [-1, 9], [-1, 12], [2, 40]].map(([r, d]) => ({r, end: NOW + d * D1}));
out.m = B.measure(T, NOW); out.m.days = out.m.dry / D1; out.m.ddAt = (out.m.ddAt - NOW) / D1; delete out.m.x;
const per = s => ({period: {start: NOW}, views: {strict: {start: NOW + s * 7 * D1}}});
out.hold = B.hold({assets: ['A', 'B'], hold: {stepDays: 7, A: [1, 2, 1], B: [1, 1, 0.5]}, ...per(0)}, 'strict'); out.nohold = B.hold({assets: ['A'], ...per(0)}, 'strict');
out.later = B.hold({assets: ['A', 'B'], hold: {stepDays: 7, A: [9, 1, 2, 1], B: [9, 2, 2, 1]}, ...per(1)}, 'strict');
const R = JSON.parse(fs.readFileSync(process.argv[1] + '/../reports/swing_ALL.json', 'utf8')), cnt = (L, k) => L.filter(x => x.res === k).length;
out.tf = Object.fromEntries(['strict', 'finale'].map(k => { const L = B.trades(R, k), m = B.measure(L, L[0].t); return [k, {n: L.length, sum: L.reduce((s, x) => s + x.r, 0), w: L.filter(x => x.r > 0).length, total: m.total, dd: m.dd, order: L.every((x, i) => !i || L[i - 1].end <= x.end), streak: m.streak, ends: ['tp2', 'tp1', 'time', 'stop'].map(x => cnt(L, x))}]; }));
out.gone = B.trades({views: {}}, 'strict'); B.set({rep: R, view: 'strict'}); out.say = clean(B.part('verdict')()); B.set({view: 'finale'}); out.say2 = clean(B.part('verdict')());
B.set({list: [{kind: 'tpo', label: 'BTC', badge: {state: 'ok', short: 'x'}}, {kind: 'tpo', label: 'SOL', badge: {state: 'no', short: 'y'}}, {kind: 'pockets', label: 'BTC', badge: {state: 'no', short: 'z'}}, {kind: 'swing', label: 'ALL', badge: {state: 'ok', short: ''}}, {kind: 'avwap', label: 'BTC'}]});
out.merged = B.merged().map(x => [x.k, x.state, x.short]);
""")

    def test_journal_totals(self):
        a = self.r["agg"]
        self.assertEqual((a["n"], a["w"], a["l"]), (3, 2, 1))                    # partie trop tard, jamais exécutée, fin inconnue, en cours : pas comptées
        self.assertEqual([round(x, 6) for x in a["curve"]], [3, 3.4, 2.4])       # dans l'ordre des sorties
        self.assertAlmostEqual(a["dd"], 1)
        self.assertAlmostEqual(a["rate"], 200 / 3)
        self.assertEqual((a["tp"], a["stop"], a["end"]), (1, 1, 1))
        self.assertEqual(self.r["empty"], [0, None, 0, None])

    def test_capital_curve(self):
        m = self.r["m"]
        cap = [103, 103 * 0.99, 103 * 0.99 ** 2, 103 * 0.99 ** 2 * 1.02]         # 1 % du capital du moment risqué à chaque trade
        for x, y in zip(m["cap"], cap):
            self.assertAlmostEqual(x, y, 9)
        self.assertAlmostEqual(m["dd"], (0.99 ** 2 - 1) * 100, 9)
        self.assertEqual((m["streak"], m["ddAt"], m["days"]), (2, 12, 35))       # plus haut du 5e jour jamais repassé : 35 jours d'attente
        h = self.r["hold"]
        self.assertAlmostEqual(h["total"], -25)                                  # moyenne des deux : 1 → 1,5 → 0,75
        self.assertAlmostEqual(h["dd"], -50)
        self.assertAlmostEqual(self.r["later"]["total"], -25)                    # la vue commence une semaine plus tard : achetées ce jour-là, pas avant (1 → 1,5 → 0,75)
        self.assertIsNone(self.r["nohold"])
        self.assertIsNone(self.r["gone"])

    def test_page_shows_the_report(self):
        for k, g in self.r["tf"].items():
            s = self.rep["views"][k]
            self.assertEqual(g["n"], s["all"]["n"], k)                           # tous les trades de l'étude, aucun en plus
            self.assertAlmostEqual(g["sum"] / g["n"], s["all"]["expR"], 2, k)    # même gain moyen que l'étude
            self.assertAlmostEqual(g["w"] / g["n"], s["all"]["win"], 3, k)
            e = s["results"]
            self.assertEqual(g["ends"], [e["tp2"], e["tp1"] + e["tp1temps"], e["temps"], e["stop"]], k)
            self.assertTrue(g["order"])
            self.assertLess(g["dd"], 0)
            self.assertGreater(g["total"], 0)
        c = self.rep["chance"]
        self.assertIn(f"{c['win']} trades gagnants sur 100", self.r["say"])      # le chiffre à attendre est celui « sans tricher »
        self.assertIn("ces années ont servi à la choisir. Compte plutôt sur " + str(c["win"]), self.r["say2"])

    def test_a_study_true_on_one_coin_only_is_not_called_useful(self):
        self.assertEqual(self.r["merged"], [["tpo", "mid", "Marche sur BTC seulement."], ["pockets", "no", "z"]])      # sans pastille : pas montrée


class GammaAndTpoTest(unittest.TestCase):
    """Vue Gamma et vue TPO."""

    def test_gamma_reads_the_side_of_the_flip(self):
        r = node(PAGE + r"""
load('viz.js', 'gex.js'); const G = get('GEXV')._; G.set(LTF(), {});
out.sign = [G.signOf({total: 5, flip: 90}, 100), G.signOf({total: -5, flip: 110}, 100), G.signOf({total: 5}, 100), G.signOf({total: 0, flip: 90}, 100)];
out.dom = G.domain([{putWall: 80, callWall: 120, flip: null}], 100); out.flat = G.domain([{}], 100);
out.txt = clean(G.flows({flows: [{pct: 1, up: -2e8, down: 1e8}, {pct: 2, up: -4e8, down: -3e8}]})); out.none = G.flows({});
""")
        self.assertEqual(r["sign"], [[-1, 1], [-1, 1], [1, 1], [0, 0]])          # [sous la bascule, au-dessus] : positif au-dessus, négatif en dessous
        self.assertEqual(r["dom"], [76.8, 123.2])
        self.assertEqual(r["flat"], [99, 101])
        self.assertIn("S'il monte de 2 %, ils vendent 400 M$ : ça freine.", r["txt"])
        self.assertIn("S'il baisse de 2 %, ils vendent 300 M$ : ça accélère.", r["txt"])
        self.assertEqual(r["none"], "")

    def test_merging_two_sessions(self):
        r = node(PAGE + r"""
load('viz.js', 'tpo.js'); const T = get('TPO');
const s = (rows, br) => ({rows, br, open: 100, close: 101, high: 104, low: 99, start: NOW, end: NOW + D1});
// deux séances : [prix, cases, ?, volume, delta]
const A = s([[99, 1, 0, 10, -2], [100, 4, 0, 40, 5], [101, 3, 0, 30, 1]], [[0, 101, 99, 100], [1, 102, 100, 101]]), B = s([[100, 1, 0, 5, 0], [101, 5, 0, 60, 9], [102, 2, 0, 20, 3]], [[0, 102, 100, 101]]);
const m = T._merge([A, B], 1, [], 101); out.keys = Object.keys(m); out.m = JSON.parse(JSON.stringify(m));
""")
        m = r["m"]
        rows = {round(x[0], 6): x for x in m["rows"]}
        self.assertEqual({k: v[1] for k, v in rows.items()}, {99: 1, 100: 5, 101: 8, 102: 2})      # les cases s'additionnent, prix par prix
        self.assertEqual({k: v[3] for k, v in rows.items()}, {99: 10, 100: 45, 101: 90, 102: 20})
        self.assertEqual(m["poc"], 101.5)                                        # milieu de la ligne la plus remplie, comme dans engine/tpo.py
        self.assertEqual((m["high"], m["low"], m["open"], m["close"]), (104, 99, 100, 101))
        self.assertEqual((m["val"], m["vah"]), (100, 102))                       # 13 cases sur 16 : au moins 70 %


class PanelTest(unittest.TestCase):
    """Panneau de droite du graphique : niveaux en mots courants, du bon côté du prix."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + r"""
load('viz.js', 'rail.js'); const R = get('Rail'), els = {};
const el = id => els[id] || (els[id] = {id, innerHTML: '', scrollTop: 0, querySelector: () => null, querySelectorAll: () => [], addEventListener: (k, f) => { els[id].click = f; }});
ctx.document = Object.assign(ctx.document, {getElementById: el, querySelector: () => null, querySelectorAll: () => []});
const lv = (id, name, price, pool) => ({id, name, price, pool}), stop = (id, side, price) => lv(id, 'Stops ' + (side === 'long' ? 'acheteurs' : 'vendeurs') + ' (prix)', price, {side, price});
const L = [stop('s1', 'short', 110), stop('s2', 'short', 95), stop('b1', 'long', 90), stop('b2', 'long', 105), lv('p', 'PDH', 95.2), lv('v', 'dVWAP', 104.8)];
const z = (id, side, mid, members) => ({id, side, mid, lo: mid - 0.5, hi: mid + 0.5, members, grade: 4});
const data = {price: 100, candles: [[NOW / 1000, 1, 1, 1, 1, 1]], levels: L, zones: [z('z1', 'above', 110, ['s1']), z('z2', 'above', 105, ['b2', 'v']), z('z3', 'below', 95, ['s2', 'p']), z('z4', 'below', 95.6, ['s2']), z('z5', 'below', 90, ['b1'])],
  ladder: {above: ['z1', 'z2'], below: ['z4', 'z3', 'z5'], inside: []}, liquidity: {pools: [], pricePools: L.filter(x => x.pool).map(x => Object.assign({src: 'sommet sur 1 h', score: 50}, x.pool))}};
const lt = LTF({byId: a => Object.fromEntries(a.map(x => [x.id, x])), livePrice: d => d.price, explain: () => '', edgeOf: () => null, TF_SEC: {'1h': 3600}}); lt.st.data = data; lt.st.tf = '1h'; lt.st.sel = null;
R.init(lt, el('box')); R.show('levels');
const rows = h => [...h.matchAll(/<div class="lv[ "][\s\S]*?<span class="p">([^<]*)<\/span><span class="n"><span>([\s\S]*?)<\/span>/g)].map(m => [m[1], clean(m[2])]);
out.zones = rows(el('box').innerHTML);
el('box').click({target: {closest: s => s === '[data-lev]' ? {dataset: {lev: 'ppools'}} : null}});
out.stops = rows(el('box').innerHTML).map(x => x[0]); out.html = clean(el('box').innerHTML);
const plain = n => R.plain(n)[1]; out.names = ['PWH', 'pwVAH', 'dPOC', 'mVWAP+2σ', 'yOpen', 'VP 90j HVN', 'nPOC J-3', 'Liq longs', 'Rond 85 000', 'inconnu'].map(plain);
""")

    def test_stops_are_always_on_the_right_side(self):
        self.assertEqual(self.r["zones"], [["110", "Stops de vendeurs"], ["105", "Prix moyen du jour +1"], ["95.6", "Ancien sommet"], ["95", "Haut d'hier +1"], ["90", "Stops d'acheteurs"]])
        self.assertEqual(self.r["stops"], ["110", "90"])                         # ceux que le prix a déjà pris ne sont plus dans la liste
        self.assertNotIn("rencontré une erreur", self.r["html"])

    def test_level_names_are_plain_words(self):
        self.assertEqual(self.r["names"], ["Haut de la semaine dernière", "Haut de valeur de la semaine dernière", "Volume max du jour", "Prix moyen du mois, bande haute", "Ouverture de l'année",
                                           "Zone de gros volume sur 90 jours", "Volume max pas revu depuis 3 jours", "Acheteurs à levier liquidés", "Chiffre rond", "inconnu"])


class ViewsTest(unittest.TestCase):
    """Passer d'une paire ou d'une vue à l'autre : l'unité de temps choisie reste, et rien ne s'ouvre à côté."""

    def test_time_frame_and_view_follow_the_choice(self):
        r = node(BROWSER + r"""
load('viz.js', 'panes.js', 'panels.js', 'formes.js', 'dessins.js', 'desk.js');
const D = get('Desk'), S = {cfg: {symbols: ['BTCUSDT', 'SOLUSDT', 'PUMPUSDT'], heatmapSymbols: ['BTCUSDT'], tfs: ['5m', '1h', '4h']}, page: 'desk', symbol: 'BTCUSDT', layout: 'main', tf: '1h', mainOpts: {}, utabs: []};
let button = S.tf; out.asked = [];
const setTf = tf => { S.tf = button = tf; D.rememberTf(tf); };
D.init(new Proxy({st: S, setTf, switchSymbol: s => { S.symbol = s; S.layout = D.wsOf(s).layout || 'main'; out.asked.push(s.slice(0, 3) + ' ' + S.tf); }}, {get: (t, k) => k in t ? t[k] : () => {}}));
const see = () => [S.symbol.slice(0, 3), S.layout, S.tf].join(' ') + (button === S.tf ? '' : ' (bouton ' + button + ')'), pair = s => { D.setTab(s); return see(); }, view = l => { D.rememberTf(S.tf); S.layout = l; D.onLayout(l); return see(); };
setTf('4h');
out.steps = [see(), view('heat'), pair('SOLUSDT'), pair('BTCUSDT'), view('heat'), view('main'), view('tpo'), pair('PUMPUSDT')];      // la Heatmap du BTC a ses 5 minutes, le graphique garde ses 4 heures
D.setTab('BTCUSDT'); D.restoreTab('gex'); out.gamma = see(); out.leave = pair('SOLUSDT');
// « BTC + SOL » (V72) : suit le graphique tant qu'on n'y choisit rien, puis garde son unité de temps, même après une réouverture
D.setTab('BTCUSDT'); view('main'); setTf('1h'); out.both = [view('pair'), view('main')]; setTf('4h'); out.both.push(view('pair')); setTf('5m'); out.both.push(see(), D.viewTf(), view('main'), view('pair'), view('tpo'), D.viewTf(), view('pair')); setTf('4h'); view('main'); setTf('1h'); out.both.push(view('pair'), JSON.stringify(D.wsOf('BTCUSDT')).includes('pairTf'), pair('SOLUSDT'), view('pair'));
""")
        self.assertEqual(r["steps"], ["BTC main 4h", "BTC heat 5m", "SOL main 4h", "BTC main 4h", "BTC heat 5m", "BTC main 4h", "BTC tpo 4h", "PUM tpo 4h"])
        self.assertEqual((r["gamma"], r["leave"]), ("BTC gex 4h", "SOL main 4h"))
        self.assertEqual(r["both"], ["BTC pair 1h", "BTC main 1h", "BTC pair 4h", "BTC pair 5m", "5m", "BTC main 4h", "BTC pair 5m", "BTC tpo 4h", "4h", "BTC pair 5m", "BTC pair 1h", False, "SOL main 1h", "SOL pair 1h"])
        self.assertEqual(r["asked"], ["SOL 4h", "BTC 4h", "PUM 4h", "BTC 4h", "SOL 4h", "BTC 4h", "SOL 1h"])           # jamais les bougies de 5 minutes pour rien

    def test_links_lead_to_a_pair_or_a_view(self):
        views, seen = set(re.findall(r'data-layout="(\w+)"', read("index.html"))), []
        for js in sorted(WEB.glob("*.js")):
            for what, name in re.findall(r"\bDesk\.(setTab|openTab|restoreTab)\('(\w+)'\)", js.read_text(encoding="utf-8")):
                seen.append((what, name))
                self.assertTrue(name in ("BTCUSDT", "SOLUSDT", "PUMPUSDT") if what == "setTab" else name in views, f"{js.name} : {what}('{name}')")
        self.assertIn(("restoreTab", "gex"), seen)                               # « vue Gamma complète », page Quant


class WiringTest(unittest.TestCase):
    """Rien ne manque et rien ne traîne : fichiers, pages, menus, styles."""

    def test_every_file_is_used_and_present(self):
        html = read("index.html")
        src = re.findall(r'<script src="([^"]+)"></script>', html)
        for f in src:
            self.assertTrue((WEB / f).is_file(), f)
        self.assertEqual(sorted(p.name for p in WEB.glob("*.js")), sorted(f for f in src if "/" not in f))      # aucun ancien fichier oublié
        self.assertEqual(src[-1], "app.js")                                      # la mise en route en dernier
        for lib in ("viz.js", "panels.js", "formes.js", "dessins.js"):
            self.assertLess(src.index(lib), src.index("app.js"))
        self.assertLess(src.index("viz.js"), src.index("panels.js"))
        self.assertLess(src.index("formes.js"), src.index("dessins.js"))
        css = read("style.css")
        for f in re.findall(r"url\(([^)]+)\)", css):
            if not f.strip("'\"").startswith("data:"):
                self.assertTrue((WEB / f.strip("'\"")).is_file(), f)

    def test_every_menu_entry_opens_something(self):
        html, app = read("index.html"), read("app.js")
        pages = re.findall(r'data-page="(\w+)"', html)
        self.assertEqual(sorted(pages), sorted(["desk", "quant", "options", "macro", "ideas", "trades", "backtest"]))      # V71 : page Options ; V76 : Mes trades
        for nav in ("nav", "botnav"):
            part = html[html.index(f'<nav id="{nav}"'):]
            part = part[:part.index("</nav>")]
            self.assertEqual(re.findall(r'data-nav="(\w+)"', part), ["desk", "quant", "options", "macro", "ideas", "trades", "backtest"], nav)
        for old in re.search(r"const OLD_PAGES = \{([^}]*)\}", app).group(1).split(","):       # anciennes adresses : toujours une page
            self.assertIn(old.split(":")[1].strip(" '"), pages)
        for box in re.findall(r"\['\w+', '(\w+Box)', '[\w.]+'\]", app):
            self.assertEqual(html.count(f'id="{box}"'), 1, box)
        rail = read("rail.js")
        for k in re.findall(r'data-rail="(\w+)"', html):
            self.assertRegex(rail, rf"\b{k}\b", k)
        menu, secs = re.findall(r'data-setnav="(\w+)"', html), re.findall(r'<section data-set="(\w+)"', html)
        self.assertEqual(sorted(menu), sorted(secs))                             # réglages : une rubrique par bouton
        self.assertGreaterEqual(len(secs), 7)                                    # V72 : discussion et avis sur X retirés
        for js in WEB.glob("*.js"):                                              # les raccourcis des pages mènent à une rubrique qui existe
            for k in re.findall(r"openSettings\('(\w+)'\)|data-set=\"(\w+)\"", js.read_text(encoding="utf-8")):
                self.assertIn(k[0] or k[1], secs, js.name)

    def test_ids_used_by_the_page_exist(self):
        html, app = read("index.html"), read("app.js")
        ids = set(re.findall(r'\bid="([\w-]+)"', html))
        used = set(re.findall(r"\$\('#([\w-]+)'\)\.(?:onclick|onchange|oninput|value|checked|textContent|innerHTML|hidden|classList|style|dataset)", app))
        made = set(re.findall(r'id="([\w-]+)"', app)) | set(re.findall(r"\.id = '([\w-]+)'", app))
        self.assertEqual(sorted(used - ids - made), [])                          # un identifiant oublié arrêterait la mise en route de la page

    def test_calls_between_files_exist(self):
        """« Desk.ouvrir » écrit dans une page alors que Desk ne donne pas « ouvrir » : le bouton ne ferait rien. Les vrais modules sont chargés
        dans l'ordre de la page, puis chaque « Module.nom » de chaque fichier est cherché dans ce que le module donne."""
        r = node(BROWSER + r"""
out.mods = {}; out.lost = [];
const F = [...fs.readFileSync(process.argv[1] + '/index.html', 'utf8').matchAll(/<script src="([^"/]+)"/g)].map(m => m[1]), src = {};
for (const f of F) { src[f] = fs.readFileSync(process.argv[1] + '/' + f, 'utf8').replace(/(^|\s)\/\/ .*$/gm, ''); if (f !== 'app.js') load(f); }
for (const f of F.slice(0, -1)) for (const m of src[f].matchAll(/^(?:const|var|class) (\w+)/gm)) { const v = get(m[1]); if (v && /object|function/.test(typeof v)) out.mods[m[1]] = Object.getOwnPropertyNames(v); }
const lt = src['app.js'].slice(src['app.js'].indexOf('window.LT = {') + 13); out.mods.LT = [...lt.slice(0, lt.indexOf('};')).replace(/\([^()]*(?:\([^()]*\)[^()]*)*\)/g, '').matchAll(/(?:^|,)\s*(\w+)/g)].map(m => m[1]);
const all = Object.values(src).join('\n');
out.check = (name, js) => {
  const as = Object.fromEntries(Object.keys(out.mods).map(k => [k, k]));
  for (const m of js.matchAll(/\b(\w+) = (\w+)\b(?=[,;])/g)) if (out.mods[m[2]] && !out.mods[m[1]]) as[m[1]] = m[2];
  for (const [a, k] of Object.entries(as)) for (const m of js.matchAll(new RegExp('(?<![\\w.$])' + a + '\\??\\.(\\w+)', 'g')))
    if (!out.mods[k].includes(m[1]) && !(m[1] in Function.prototype) && !new RegExp('\\b' + k + '\\.' + m[1] + '\\s*=(?!=)').test(all)) out.lost.push(name + ' : ' + k + '.' + m[1]);
};
for (const f of F) out.check(f, src[f]);
out.real = out.lost.slice(); out.lost = []; out.check('essai', "const V = VIZ; V.ligne(1); Desk.ouvrir('x'); Desk.setTab('x'); LT.st.tf;"); out.seen = out.lost;
""")
        self.assertGreaterEqual(len(r["mods"]), 15, list(r["mods"]))
        self.assertEqual(r["real"], [])
        self.assertEqual(sorted(r["seen"]), ["essai : Desk.ouvrir", "essai : VIZ.ligne"])      # le contrôle voit bien une faute

    def test_styles_are_sound(self):
        css = read("style.css")
        plain = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        self.assertEqual(plain.count("{"), plain.count("}"))
        defined = set(re.findall(r"(--[\w-]+)\s*:", plain))
        for js in WEB.glob("*.js"):
            defined |= set(re.findall(r"(--[\w-]+)\s*:", js.read_text(encoding="utf-8"))) | set(re.findall(r"setProperty\('(--[\w-]+)'", js.read_text(encoding="utf-8")))
        used = set(re.findall(r"var\((--[\w-]+)\)", plain))                       # sans valeur de secours
        self.assertEqual(sorted(used - defined), [])

    def test_versions_agree(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (69, 69))
        self.assertIn(f"const NEED_API = {server.API_LEVEL};", read("app.js"))
        src = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertRegex(src, r'(?m)^VERSION = "\d+"')                           # la forme exacte que la mise à jour automatique sait lire

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_syntax_of_every_file(self):
        for f in sorted(WEB.glob("*.js")):
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f.name + "\n" + r.stderr[-800:])

    def test_python_files_read_with_python_39(self):
        """Une ligne lisible seulement par un Python récent ferait refuser la mise à jour sur un ordinateur plus ancien."""
        bad = []
        for p in sorted(ROOT.rglob("*.py")):
            rel = p.relative_to(ROOT)
            if not {"data_local", ".update", "__pycache__"} & set(rel.parts):
                src = p.read_text(encoding="utf-8")
                ast.parse(src, str(p), feature_version=(3, 9))
                bad += [f"{rel.as_posix()}:{n}" for n in recent_fstrings(src) + recent_walrus(src)]
        self.assertEqual(bad, [])
        if sys.version_info >= (3, 11):                                          # un Python plus ancien ne lit pas l'exemple lui-même
            self.assertEqual(recent_walrus("a[(i := 1)]\nb[j := 2]\n{k := 3}\n{(m := 4), 5}\nc[1:2]\nd[*e]\nf[(n := 6), 7]\n"), [2, 3, 6])     # V71
        if hasattr(tokenize, "FSTRING_START"):                                   # le contrôle voit bien ce qu'il doit voir
            self.assertEqual(recent_fstrings("a = f\"{'x' if b else \"y\"}\"\nc = f'{d:%H:%M} {e[\"f\"]}'\ng = f'{h.split(\"\\n\")}'\n"), [1, 3])


def recent_walrus(src: str) -> list:
    """V71 : lignes où « := » est écrit sans parenthèses dans un indice ou un ensemble (Python 3.10), ou une étoile dans un indice (3.11) : la lecture
    « à la façon de 3.9 » d'un Python récent les laisse passer. Trouvé en repassant tous les tests avec Python 3.9."""
    out, lines = set(), src.encode("utf-8").split(b"\n")
    for n in ast.walk(ast.parse(src)):
        inside = [n.slice] if isinstance(n, ast.Subscript) else n.elts if isinstance(n, ast.Set) else [n.elt] if isinstance(n, ast.SetComp) else []
        for x in inside:
            for y in x.elts if isinstance(x, ast.Tuple) else [x]:
                bare = isinstance(y, ast.NamedExpr) and not lines[y.lineno - 1][:y.col_offset].rstrip().endswith(b"(")
                if bare or (isinstance(y, ast.Starred) and isinstance(n, ast.Subscript)):
                    out.add(y.lineno)
    return sorted(out)


def recent_fstrings(src: str) -> list:
    """Lignes dont une f-string ne se lit qu'à partir de Python 3.12 : ses propres guillemets, un antislash ou un retour à la ligne entre ses
    accolades. (Avec un Python plus ancien, le fichier ne s'ouvre pas : le test échoue de lui-même.)"""
    start, own, out, around = getattr(tokenize, "FSTRING_START", -1), (getattr(tokenize, "FSTRING_MIDDLE", -1), getattr(tokenize, "FSTRING_END", -1)), set(), []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        for q in around[:-1] if t.type in own else around:
            if q in t.string or "\\" in t.string or (len(q) == 1 and t.type in (tokenize.NL, tokenize.COMMENT)):
                out.add(t.start[0])
        if t.type == start:
            around.append(t.string.lstrip("rRfF"))
        elif t.type == own[1]:
            around.pop()
    return sorted(out)


def utc(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp() * 1000)


def pixels(png: bytes):
    """(largeur, hauteur, lignes RVB) d'un PNG 24 bits, relu sans la bibliothèque qui l'a dessiné ; vérifie aussi les sommes de contrôle."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    at, data, w, h = 8, b"", 0, 0
    while at < len(png):
        n, kind = struct.unpack(">I4s", png[at:at + 8])
        body = png[at + 8:at + 8 + n]
        assert zlib.crc32(kind + body) == struct.unpack(">I", png[at + 8 + n:at + 12 + n])[0], kind
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", body[:10])
            assert (depth, color) == (8, 2), (depth, color)
        data += body if kind == b"IDAT" else b""
        at += 12 + n
    raw, rows, size, prev = zlib.decompress(data), [], w * 3, bytearray(w * 3)
    for y in range(h):
        f, line = raw[y * (size + 1)], bytearray(raw[y * (size + 1) + 1:(y + 1) * (size + 1)])
        if f == 1:
            for i in range(3, size):
                line[i] = (line[i] + line[i - 3]) & 255
        elif f == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        else:
            assert f == 0, f"filtre {f}"
        rows.append(bytes(line))
        prev = line
    return w, h, rows


class FakeTelegram:
    """Un vrai serveur HTTP local qui répond comme Telegram : l'envoi de l'image est testé jusqu'aux octets reçus."""

    def __enter__(self):
        got, state = self.got, self.state = [], {"mode": "ok"}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body, kind, method = self.rfile.read(int(self.headers["Content-Length"])), self.headers["Content-Type"], self.path.rsplit("/", 1)[1]
                if kind.startswith("multipart"):
                    msg = email.message_from_bytes(b"Content-Type: " + kind.encode() + b"\r\n\r\n" + body, policy=email.policy.HTTP)
                    data = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.iter_parts()}
                else:
                    data = json.loads(body)
                code = 502 if state["mode"] == "down" else 400 if state["mode"] == "nophoto" and method == "sendPhoto" else 200
                got.append((method, code, data))
                res = json.dumps({"ok": code == 200, "result": {}, "description": "Bad Request: PHOTO_INVALID_DIMENSIONS" if code == 400 else ""}).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(res)))
                self.end_headers()
                self.wfile.write(res)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


class MacroCardTest(unittest.TestCase):
    """Bilans macro sur Telegram : une image et une légende courte, au lieu de trois longs messages."""

    @classmethod
    def setUpClass(cls):
        from config import Config
        from data.simulated import SimulatedSource
        cls.dir = tempfile.TemporaryDirectory()
        cls.now = utc(2026, 10, 10, 9)
        cls.app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.dir.name, port=0), env_path=None, make_source=lambda c: SimulatedSource(now_ms=cls.now))
        cls.app.service.ext.refresh(force=True)
        cls.week, cls.month = cls.app.service.macro_week(), cls.app.service.macro_month()

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_image_is_readable_on_a_phone(self):
        for kind, rep in (("week", self.week), ("month", self.month)):
            png = macrocard.image(rep, kind, self.month, self.now)
            w, h, rows = pixels(png)
            self.assertEqual(w, 1080, kind)
            self.assertTrue(1500 < h < 2400, h)                                  # Telegram : largeur + hauteur sous 10 000, rapport sous 20
            self.assertLess(len(png), 1_500_000)                                 # envoyée en « photo » : 10 Mo au plus
            colors = {r[i:i + 3] for r in rows[::7] for i in range(0, 3240, 21)}
            self.assertGreater(len(colors), 60, kind)
            filled = sum(1 for r in rows[::7] for i in range(0, 3240, 21) if max(r[i:i + 3]) > 60) / (len(rows[::7]) * 155)
            self.assertTrue(0.03 < filled < 0.6, (kind, filled))                 # ni vide, ni noyée

    def test_image_survives_missing_parts(self):
        from copy import deepcopy
        for drop in ("impact", "view", "upcoming", "next"):
            rep = deepcopy(self.week)
            rep.pop(drop, None)
            self.assertEqual(pixels(macrocard.image(rep, "week", None, self.now))[0], 1080, drop)      # sans l'analyse du mois non plus
            self.assertTrue(macrocard.caption(rep, "week", None, self.now).startswith("📊 Bilan macro, semaine du 5 au 11 oct."), drop)

    def test_caption_says_the_essential(self):
        for kind, rep, title in (("week", self.week, "📊 Bilan macro, semaine du 5 au 11 oct."), ("month", self.month, "📊 Bilan macro, octobre 2026")):
            text = macrocard.caption(rep, kind, self.month, self.now)
            self.assertTrue(text.startswith(title), text[:80])
            self.assertLessEqual(len(text), 1020)                                # limite de Telegram pour une légende : 1 024
            self.assertLessEqual(len(text.splitlines()), 15)
            for part in ("Vent ", "3 mois plus tard", "▲ Bon signe : ", "▼ Mauvais signe : ", "📅 À surveiller :"):
                self.assertIn(part, text, kind)
            for bad in ("None", "nan", "inf ", "{", "[", "—"):
                self.assertNotIn(bad, text, kind)

    def test_published_figures_and_their_effect(self):
        """« Sorti cette semaine » : le dernier chiffre de chaque annonce, et son effet sur les baisses de taux, du bon côté."""
        D = 86_400_000
        ev = lambda key, got, exp, dirn, diff=None, t=0, title="", country="USD", **kw: {"key": key, "t": self.now - 9 * D + t * D, "country": country, "title": title or key, "forecast": exp,
                                                                                        "actual": {"value": 0, "text": got} if got else None, "dir": dirn, "surprise": diff, **kw}
        rows = macrocard.published({"events": [
            ev("CLAIMS", "240K", "225K", 1, 15.0, 1), ev("CLAIMS", "210K", "225K", -1, -15.0, 8), ev("CPI", "3.1%", "3.0%", 1, 0.1, 2, "CPI y/y"), ev("CPI", "0.2%", "0.3%", -1, -0.1, 2, "CPI m/m"),
            ev("CORE_CPI", "0.5%", "0.3%", 1, 0.2, 2), ev("NFP", "105K", "175K", -1, -70.0, 3), ev("UNRATE", "4.4%", "4.3%", 1, 0.1, 3), ev("JOLTS", "7.80M", "7.45M", 1, 0.35, 4),
            ev("RETAIL", None, "0.4%", None, None, 5), ev("CPI", "2.0%", "1.9%", 1, 0.1, 6, country="EUR"), ev("MINUTES", None, "", None, None, 6), ev("PMI", "50.0", "50.0", 0, 0.0, 7)]}, 9)
        plain = [(a, b.replace("\u202f", " ").replace("\u00a0", " "), c.replace("\u202f", " ").replace("\u00a0", " "), round(d, 2)) for a, b, c, d in rows]
        self.assertEqual(plain, [("Inflation sous-jacente", "0,5 %", "0,3 %", -2.0), ("Inflation", "0,2 %", "0,3 %", 1.0), ("Créations d'emplois", "105 000", "175 000", 1.0), ("Taux de chômage", "4,4 %", "4,3 %", 1.0),
                                 ("Activité (PMI)", "50,0", "50,0", 0.0), ("Inscriptions au chômage", "210 000", "225 000", -1.0), ("Offres d'emploi", "7,80 M", "7,45 M", -1.0)])
        self.assertEqual(len(macrocard.published({"events": [ev(k, "1%", "2%", -1, -1.0) for k in macrocard.OUT]})), 5)       # l'image reste courte
        self.assertEqual(macrocard.cuts_effect(ev("CORE_CPI", "0.4%", "0.3%", 1, None, z=1.0)), -1.0)                        # bilan du mois : écart déjà calculé
        self.assertEqual(macrocard.surprise_words(rows).replace("\u00a0", " "), "inflation sous-jacente à 0,5 % au lieu de 0,3 %, ce qui éloigne en principe les baisses de taux.")
        self.assertEqual(macrocard.surprise_words([("Inflation", "0,3 %", "0,3 %", 0.0), ("Salaires", "0,4 %", "", 2.0)]), "")                      # sans attente connue, pas de surprise
        self.assertEqual((macrocard.published({}), macrocard.surprise_words([])), ([], ""))
        month = macrocard.published(self.month)                                  # bilan du mois du terminal : des chiffres sont sortis, l'image et la légende le disent
        self.assertGreaterEqual(len(month), 2)
        if any(abs(r[3]) >= 0.5 and r[2] for r in month):
            self.assertIn("📌 Surprise : ", macrocard.caption(self.month, "month", None, self.now))

    def test_published_list_has_the_same_reading_as_the_report(self):
        t, row = self.now - 3 * 86_400_000, {"country": "USD", "impact": 3, "unit": "%"}
        cal = {"a": {**row, "id": "a", "t": t, "title": "CPI m/m", "forecast": "0.3%", "previous": "0.2%", "fnum": 0.3, "pnum": 0.2, "actual": {"value": 0.4, "text": "0.4%", "sid": "CPIAUCSL"}},
               "b": {**row, "id": "b", "t": t + 1000, "title": "Unemployment Claims", "forecast": "223K", "previous": "223K", "fnum": 223.0, "pnum": 223.0, "actual": {"value": 228.0, "text": "228K", "sid": "ICSA"}},
               "c": {**row, "id": "c", "t": t + 2000, "title": "Retail Sales m/m", "forecast": "0.4%", "previous": "0.4%", "fnum": 0.4, "pnum": 0.4}}
        state, _ = macro.analyse(self.now, {"calendar": cal, "cross5": {}, "crossD": {}, "fng": []}, [], [], "BTCUSDT", [])
        got = {e["id"]: (e["dir"], e["read"][:30]) for e in mw.read_past(state["past"])}
        ref = {e["id"]: (e["dir"], e["read"][:30]) for e in mw.week_events(cal, {}, t - 1, t + 5000, self.now)}
        self.assertEqual(got, ref)
        self.assertEqual([got[k][0] for k in "abc"], [1, 0, None])

    def test_a_fed_decision_is_compared_with_what_was_expected(self):
        """Une baisse prévue n'est pas une surprise ; une baisse prévue qui ne vient pas en est une. Avec le moteur du bilan, du calendrier au texte."""
        ms = lambda d, h=0: int(datetime(2026, 12, d, h, tzinfo=timezone.utc).timestamp() * 1000)
        clean = lambda q: q.replace("\u202f", " ").replace("\u00a0", " ")
        def read(prev, exp, new):
            pc = lambda v: "" if v is None else f"{v:.2f}%"
            row = {"t": ms(9, 19), "country": "USD", "impact": 3, "unit": "%"}
            cal = {"f": {**row, "id": "f", "title": "Federal Funds Rate", "forecast": pc(exp), "previous": pc(prev), "fnum": exp, "pnum": prev},
                   "s": {**row, "id": "s", "title": "FOMC Statement", "forecast": "", "previous": "", "fnum": None, "pnum": None}}
            events = mw.week_events(cal, {"DFEDTARU": [(ms(d), 4.0 if d <= 9 else new) for d in range(1, 14)]}, ms(7), ms(14), ms(14))
            rep = {**self.week, "events": events}
            rows = macrocard.published(rep)
            text = macrocard.caption(rep, "week", None, ms(14))
            self.assertLessEqual(len(text), 1020)
            return [clean(rows[0][0]), rows[0][3], clean(macrocard.decision_words(rows)), "📌" in text, "🏦 Fed : taux " in text]
        self.assertEqual(read(4.0, 3.75, 3.75), ["Taux de la Fed baissé", 0.0, "taux baissé à 3,75 %, comme prévu", False, True])
        self.assertEqual(read(4.0, 4.0, 4.0), ["Taux de la Fed inchangé", 0.0, "taux inchangé à 4,00 %, comme prévu", False, True])
        self.assertEqual(read(4.0, 3.75, 4.0), ["Taux de la Fed inchangé", -2.0, "taux inchangé à 4,00 %", True, True])
        self.assertEqual(read(4.0, 4.0, 3.75), ["Taux de la Fed baissé", 2.0, "taux baissé à 3,75 %", True, True])
        self.assertEqual(read(4.0, 4.0, 4.25), ["Taux de la Fed relevé", -2.0, "taux relevé à 4,25 %", True, True])
        self.assertEqual(read(4.0, None, 3.75), ["Taux de la Fed baissé", 2.0, "taux baissé à 3,75 %", False, True])                              # attente inconnue : rien d'affirmé
        self.assertEqual(read(None, 4.0, 4.0), ["Taux de la Fed", 0.0, "", False, False])                                                          # taux d'avant inconnu : pas de « baissé »
        for cuts, words in ((2.2, "2,2 baisses de taux attendues d'ici un an"), (1.97, "2 baisses de taux attendues d'ici un an"), (1.94, "1,9 baisse de taux attendue d'ici un an"),
                            (1.0, "1 baisse de taux attendue d'ici un an"), (-1.0, "1 hausse de taux attendue d'ici un an"), (0.1, "aucun changement attendu d'ici un an")):
            text = macrocard.caption({**self.week, "events": [], "view": {"fed": {"cuts": cuts, "cutsChange": 0.0}}}, "week", None, self.now)
            self.assertIn(f"🏦 Fed : {words} (attente stable).", clean(text))

    def test_long_words_never_run_into_the_figures(self):
        class Spy:                                                               # note chaque texte écrit : place occupée, sans rien dessiner
            def __init__(self):
                self.t, self.real = [], macrocard.Toile(10, 10, "#000000")
            def text(self, x, y, s, size, *a, anchor="l", **kw):
                bold = a[1] if len(a) > 1 else kw.get("bold", False)
                w = self.real.width(s, size, bold)
                x -= {"l": 0, "m": w / 2, "r": w}[a[2] if len(a) > 2 else anchor]
                self.t.append((round(y), x, x + w, s))
                return x + w
            def __getattr__(self, k):
                return getattr(self.real, k) if k in ("width", "fit", "wrap") else lambda *a, **kw: None
        T, rows = Spy(), [(n, "1\u202f105\u202f000", "1\u202f150\u202f000", 1.0) for n in [*macrocard.OUT.values(), "Taux de la Fed inchangé", "Un nom beaucoup trop long pour la place qui lui est donnée"]]
        macrocard._out(T, rows, "month", 0, 900)
        self.assertGreater(len(T.t), 30)
        for a in T.t:
            self.assertTrue(66 <= a[1] and a[2] <= 1015, a)
            for b in T.t:
                if a is not b and a[0] == b[0] and a[1] <= b[1]:
                    self.assertLess(a[2] + 6, b[1], (a, b))

    def test_medium_term_effect_is_in_the_report(self):
        imp = self.week["impact"]
        self.assertEqual([x["h"] for x in imp["weeks"]], list(range(1, 14)))     # 1 à 13 semaines
        for x in imp["weeks"]:
            self.assertTrue(0 <= x["hit"] <= 100 and x["p10"] <= x["p25"] <= x["p50"] <= x["p75"] <= x["p90"], x)
            self.assertLessEqual(x["neff"], x["n"] / x["h"])                     # périodes qui se chevauchent : comptées pour ce qu'elles valent
        self.assertLessEqual(imp["past"][-1][0], self.now)
        old = {k: v for k, v in self.week.items() if k != "impact"}              # bilan archivé avant la V69
        self.assertEqual(self.app.service._with_impact(old, self.now, self.week["end"])["impact"]["weeks"], imp["weeks"])
        self.assertNotIn("impact", old)

    def test_sent_for_real(self):
        app, marks = self.app, []
        with FakeTelegram() as tg, mock.patch.object(app, "notifier", TelegramNotifier("1:abc", "42", tg.url)), \
                mock.patch.object(app.service, "macro_week_mark_sent", lambda k, t: marks.append(k)):
            name = "bilan de la semaine sur Telegram"
            tg.state["mode"] = "down"
            self.assertFalse(app.send_macro("week", self.week["week"]))
            self.assertEqual([m for m, _, _ in tg.got], ["sendPhoto", "sendMessage"])
            self.assertEqual(marks, [])                                          # pas noté comme envoyé : il repartira
            self.assertIn(name, app.service.errors)
            tg.got.clear()
            tg.state["mode"] = "nophoto"
            self.assertTrue(app.send_macro("week", self.week["week"]))           # image refusée : le texte part quand même
            self.assertEqual([(m, c) for m, c, _ in tg.got], [("sendPhoto", 400), ("sendMessage", 200)])
            self.assertTrue(tg.got[1][2]["text"].startswith("📊 Bilan macro"))
            self.assertNotIn(name, app.service.errors)
            tg.got.clear()
            tg.state["mode"] = "ok"
            self.assertTrue(app.send_macro("week", self.week["week"]))
            (method, code, d), = tg.got
            self.assertEqual((method, code, d["chat_id"]), ("sendPhoto", 200, b"42"))
            self.assertEqual(pixels(d["photo"])[0], 1080)                        # l'image reçue est intacte
            self.assertEqual(d["caption"].decode("utf-8"), app.macro_card("week", self.week["week"])[1])
            self.assertEqual(marks, [self.week["week"]] * 2)

    def test_automatic_report_waits_for_the_bitcoin_measure(self):
        """Ordinateur allumé un samedi matin : le bilan attend l'historique du Bitcoin (30 minutes au plus) au lieu de partir sans sa partie la plus utile."""
        app, sent, clock, asked = self.app, [], [1_000_000.0], []
        full = {"week": "2026-10-05", "start": self.now - 7 * 86_400_000, "impact": {"price": 1.0, "past": [[0, 1]] * 20}}
        cfg = SimpleNamespace(macro_week_telegram=True, macro_month_telegram=True, telegram_on=True)
        def tick(rep, at, kind="week"):
            clock[0], n = 1_000_000.0 + at, len(asked)
            with mock.patch("server.time") as t, mock.patch.object(app, "cfg", cfg), mock.patch.object(app, "send_macro", lambda k, key: sent.append((k, at))), \
                    mock.patch.object(app.service, "macro_week", lambda *a: asked.append(at) or rep), mock.patch.object(app.service, "macro_month", lambda *a: asked.append(at) or rep):
                t.time.side_effect = lambda: clock[0]
                (app.macro_week_tick if kind == "week" else app.macro_month_tick)()
            return len(asked) > n
        def restart():
            sent.clear()
            for k in ("_mw_tick", "_mw_src", "_mm_tick", "_mm_src", "_macro_wait"):
                app.__dict__.pop(k, None)
        empty = {k: v for k, v in full.items() if k != "impact"}
        self.addCleanup(restart)
        for kind in ("week", "month"):
            restart()
            self.assertEqual([tick(empty, 0, kind), tick(empty, 30, kind), tick(empty, 61, kind)], [True, False, True], kind)       # nouvel essai au bout d'une minute, pas à chaque tour
            self.assertEqual(sent, [], kind)
            tick(full, 125, kind)
            self.assertEqual(sent, [(kind, 125)])                                # l'historique est là : il part
            restart()
            for at in range(0, 1801, 60):
                tick({**empty, "impact": {"price": None}}, at, kind)
            self.assertEqual(sent, [(kind, 1800)])                               # jamais mesuré : il part quand même, une fois
            restart()
            tick({**full, "sentAt": 5.0}, 0, kind)
            self.assertEqual(sent, [], kind)
        short, long = (pixels(macrocard.image(r, "week", None, self.now))[1] for r in ({k: v for k, v in self.week.items() if k != "impact"}, self.week))
        self.assertLess(short, long - 400)                                       # sans mesure : une ligne, pas un grand cadre vide

    def test_rate_labels_stay_off_the_curve(self):
        for path in ([4.3, 4.1, 3.6, 3.65, 3.7], [4.3, 4.1, 3.6, 3.5, 4.1], [3.7, 3.9, 4.1, 4.3], [4.3, 4.0, 3.7, 3.4], [3.5, 4.2, 4.3, 3.6], [4.0, 4.0, 4.0], [4.3, 4.3, 4.2, 3.6, 3.8]):
            texts, plates, T = [], [], mock.Mock()
            T.width.side_effect = macrocard.Toile(10, 10, "#000000").width
            T.text.side_effect = lambda x, y, s, size, *a: texts.append((x, y, s))
            T.rect.side_effect = lambda x, y, w, h, *a: plates.append((x, y))
            P = macrocard._mini(T, 356, 112, 130, 74, path, "#d28e05")
            for i, x in ((0, 348), (-1, 504)):
                macrocard._tag(T, P, i, x, f"{macrocard.nb(path[i], 1)} %", "#ffffff", i != 0)
            self.assertEqual([t[2] for t in texts], [f"{macrocard.nb(path[i], 1)} %" for i in (0, -1)])
            for x, y, s in texts:
                w = macrocard.Toile(10, 10, "#000000").width(s, 25, True)
                near = [(a, b) for (xa, ya), (xb, yb) in zip(P, P[1:]) for k in range(51) for a, b in [(xa + (xb - xa) * k / 50, ya + (yb - ya) * k / 50)] if x <= a <= x + w and y - 20 <= b <= y + 2]
                self.assertTrue(not near or plates, (path, s))                   # à côté de la courbe, ou sur un petit fond
            self.assertEqual(bool(plates), path == [4.3, 4.3, 4.2, 3.6, 3.8], path)


class WindStudyTest(unittest.TestCase):
    """« Et après un vent pareil ? » : la mesure retrouve un vrai effet, n'en invente pas, et ne regarde jamais l'avenir."""
    START, WEEKS = utc(2018, 1, 1), 400

    def study(self, drift, noise=0.0, score=lambda i: (1.0, -1.0, 0.0)[i // 20 % 3]):
        rnd, W, D = random.Random(5), mw.WEEK, mw.DAY
        px, p = [], 10_000.0
        for d in range(self.WEEKS * 7):
            t = self.START + d * D
            k = int((t - mw.week_start(self.START + 430 * D) - W) // W)          # rang du lundi, comme dans wind_study
            p *= 1 + drift(score(k)) + rnd.gauss(0, noise)
            px.append((t, p))
        fred, seen = {"CPILFESL": [(self.START, 1.0)]}, []

        def dash(f, m, lagged=False):
            seen.append(lagged)
            return m
        first = mw.week_start(max(px[0][0], self.START + 430 * D)) + W
        with mock.patch.object(mw, "dashboard", dash), mock.patch.object(mw, "verdict", lambda m, ev: {"score": score(int((m - first) // W))}):
            st = mw.wind_study(fred, px, px[-1][0])
        self.assertTrue(all(seen))                                               # seulement les chiffres déjà publiés ce jour-là
        return st

    def test_real_effect_is_found(self):
        st = self.study(lambda s: 0.004 * s, 0.004)
        fav, unf = mw.impact(st, 1.2), mw.impact(st, -3)
        self.assertEqual((fav["side"], unf["side"]), (1, -1))
        self.assertGreater(fav["weeks"][3]["hit"], 85)
        self.assertLess(unf["weeks"][3]["hit"], 15)
        self.assertEqual(fav["verdict"], "net")
        self.assertGreater(fav["weeks"][3]["p50"], 0)
        self.assertEqual([st["all"][0]["n"] - x["n"] for x in st["all"]], list(range(13)))       # une période pas encore finie n'est jamais comptée

    def test_noise_is_called_noise(self):
        calm = [mw.impact(self.study(lambda s: 0.0, 0.03), x)["verdict"] for x in (1, -1, 0)]
        self.assertGreaterEqual(calm.count("hasard"), 2, calm)

    def test_too_few_comparable_weeks_is_said(self):
        st = self.study(lambda s: 0.0, 0.01, score=lambda i: 1.0 if i < 8 else 0.0)
        imp = mw.impact(st, 1.0)
        self.assertTrue(imp["thin"])
        self.assertEqual((imp["verdict"], imp["weeks"]), ("peu", st["all"]))     # on montre toutes les semaines, et on le dit
        self.assertIsNone(mw.impact(None, 1.0))
        self.assertIsNone(mw.impact({"ready": False}, 1.0))
        self.assertIsNone(mw.impact(st, None))
        self.assertFalse(mw.wind_study({}, [(0, 1.0)] * 10, 0)["ready"])

    def test_thresholds(self):
        self.assertEqual([mw.wind_side(x) for x in (None, 0.74, 0.75, 3, -0.74, -0.75)], [None, 0, 1, 1, 0, -1])
        self.assertEqual([mw._quantile([3, 1, 2], q) for q in (0, 0.25, 0.5, 1)], [1, 1.5, 2, 3])
        self.assertEqual([mw._rank([(1, 0), (3, 0), (3, 0), (9, 0)], t) for t in (0, 1, 2, 3, 100)], [0, 1, 1, 3, 4])


class ServiceBitsTest(unittest.TestCase):
    def test_study_not_ready_is_retried_soon(self):
        from service import Service
        s, calls, ready = Service.__new__(Service), [], [False]
        s._mw_study = None

        def fn():
            calls.append(1)
            return {"ready": ready[0]}
        clock = [1000.0]
        with mock.patch("service.time.time", lambda: clock[0]):
            s._measure("_mw_study", 5, fn)
            s._measure("_mw_study", 5, fn)
            self.assertEqual(len(calls), 1)
            clock[0] += 61
            ready[0] = True
            self.assertTrue(s._measure("_mw_study", 5, fn)["ready"])             # avant : vide pendant 6 heures
            clock[0] += 5 * 3600
            s._measure("_mw_study", 5, fn)
            self.assertEqual(len(calls), 2)
            s._measure("_mw_study", 6, fn)                                       # un nouveau chiffre est arrivé
            clock[0] += 6 * 3600 + 1
            s._measure("_mw_study", 6, fn)
            self.assertEqual(len(calls), 4)
            clock[0] += 7 * 3600
            self.assertIn("ZeroDivisionError", s._measure("_mw_study", 6, lambda: 1 / 0)["note"])

    def test_prices_of_every_pair(self):
        from service import Market, Service
        s, now = Service.__new__(Service), utc(2026, 12, 23, 12)
        K = lambda minutes, c: SimpleNamespace(t=now - minutes * 60_000, c=c, l=c - 1, h=c + 1)
        s.source = SimpleNamespace(now_ms=lambda: now)
        btc = SimpleNamespace(ready=True, price=lambda: 110.0, store=SimpleNamespace(m5=[K(1445, 90.0), K(1440, 100.0), K(5, 105.0)]))      # V70 : prix d'il y a 24 h à 5 minutes près
        btc._price_at = lambda t: Market._price_at(btc, t)
        s.markets = {"BTCUSDT": btc, "SOLUSDT": SimpleNamespace(ready=False)}
        a, b = s.prices()["symbols"]
        self.assertEqual((a["symbol"], a["price"]), ("BTCUSDT", 110.0))
        self.assertAlmostEqual(a["change24"], 10.0)
        self.assertEqual((a["lo24"], a["hi24"]), (99.0, 110.0))                    # V70 : bornes des mêmes 24 heures, prix du moment compris
        self.assertEqual(b, {"symbol": "SOLUSDT", "ready": False})

    def test_funding_period_of_each_pair(self):
        H = 3_600_000
        self.assertEqual([subcharts.period_hours([(0, 1e-4), (h * H, 1e-4)]) for h in (8, 4, 2, 1, 7.9, 4.1)], [8, 4, 2, 1, 8, 4])
        self.assertEqual([subcharts.period_hours(x) for x in (None, [], [(0, 1e-4)])], [8, 8, 8])
        self.assertIn("pr[\"funding\"] * 100 * 8.0 / hours", (ROOT / "service.py").read_text(encoding="utf-8"))
        app = server.App.__new__(server.App)
        for h in (8, 4):                                                         # même coût sur un an : payé 0,01 % toutes les 8 h, ou 0,005 % toutes les 4 h
            rows = [(k * h * H, 1e-4 * h / 8) for k in range(5)]
            store = SimpleNamespace(oi={}, oi_now=None, ctx={"premium": {"funding": 1e-4 * h / 8, "next_funding": 0}, "funding": rows})
            liq = SimpleNamespace(pools=lambda *a: {"pools": []}, levs=(10.0,), wts=(1.0,), mmr=0.005, steps=0)
            app.service = SimpleNamespace(markets={"PUMPUSDT": SimpleNamespace(ready=True, price=lambda: 1.0, liq=liq, store=store, oi_change=lambda dt: None, live_range=lambda p: (p, p))}, lock=threading.RLock())
            app.source = SimpleNamespace(now_ms=lambda: 40 * H)
            self.assertAlmostEqual(app.lever_view("PUMPUSDT")["funding"]["annual"], 1e-4 * 3 * 365, 9)

    def test_funding_period_read_from_the_exchanges(self):
        from ingest import venues
        H, t = 3_600_000, 1_700_000_000_000
        by = venues.Bybit(SimpleNamespace(get=lambda p, q, **k: {"retCode": 0, "result": {"list": [{"markPrice": "1", "indexPrice": "1", "lastPrice": "1", "fundingRate": "0.00005", "nextFundingTime": str(t),
                                                                                                  "openInterest": "1", "openInterestValue": "1", **extra}]}}))
        extra = {"fundingIntervalHour": "4"}
        self.assertEqual(by.ticker("PUMPUSDT")["hours"], 4)
        extra = {}
        self.assertEqual(by.ticker("BTCUSDT")["hours"], 8)
        for h in (8, 4):
            ok = venues.Okx(SimpleNamespace(get=lambda p, q, **k: {"code": "0", "data": [{"ts": str(t), "fundingRate": "0.0001", "fundingTime": str(t), "nextFundingTime": str(t + h * H)}]}))
            self.assertEqual(ok.funding_now("PUMP-USDT-SWAP")["hours"], h)


class FedTest(unittest.TestCase):
    def test_decision_hour_follows_washington(self):
        hour = lambda *a: datetime.fromtimestamp(fed.meeting(*a)["decision"] / 1000, timezone.utc).strftime("%d/%m %H h")
        self.assertEqual([hour(2026, 1, 27, 28, False), hour(2026, 3, 17, 18, True), hour(2026, 10, 27, 28, False), hour(2026, 12, 8, 9, True)], ["28/01 19 h", "18/03 18 h", "28/10 18 h", "09/12 19 h"])
        self.assertEqual([fed.us_summer(*d) for d in ((2026, 3, 7), (2026, 3, 8), (2026, 10, 31), (2026, 11, 1), (2027, 3, 13), (2027, 3, 14), (2027, 11, 6), (2027, 11, 7))], [False, True, True, False] * 2)

    def test_2027_calendar(self):
        L = [m for m in fed.fallback_meetings() if utc(2027, 1, 1) <= m["start"] < utc(2028, 1, 1)]
        self.assertEqual([datetime.fromtimestamp(m["end"] / 1000, timezone.utc).strftime("%d/%m") for m in L], ["27/01", "17/03", "28/04", "09/06", "28/07", "15/09", "17/11"])
        self.assertEqual([m["sep"] for m in L], [False, True, False, True, False, True, True])
        nxt = fed.next_meeting(fed.fallback_meetings(), utc(2027, 9, 20))        # 26 et 27 octobre 2027 : réunion de stratégie, aucune décision sur le taux
        self.assertEqual(nxt["start"], utc(2027, 11, 16))

    def test_statement_wording(self):
        self.assertEqual(fed.clean("3\u20111/2 to 3\u20103/4\u00a0percent <b>range</b>"), "3-1/2 to 3-3/4 percent range")
        old = ["Voting against this action was Jane Doe, who preferred to lower the target range by 1/2 percentage point."]
        new = ["Voting for the monetary policy action were A and B. Voting against the monetary policy action were C and D, who preferred no change."]
        self.assertEqual(fed.dissents(old), ["Jane Doe, who preferred to lower the target range by 1/2 percentage point"])
        self.assertEqual(fed.dissents(new), ["C and D, who preferred no change"])


class BacktestReportsTest(unittest.TestCase):
    DIRS = [ROOT / "reports"]

    def test_each_study_has_a_verdict_in_one_word_and_a_drawing(self):
        L = reports_mod.summaries(self.DIRS)
        self.assertGreaterEqual(len({x["kind"] for x in L}), 10)
        for x in L:
            self.assertIn(x["badge"]["state"], ("ok", "mid", "no"), x["label"])
            self.assertTrue(10 < len(x["badge"]["short"]) < 120, x["badge"])
            b = reports_mod.brief(self.DIRS, x["label"], x["kind"])
            self.assertEqual(b["badge"], x["badge"])
            self.assertLess(len(json.dumps(b)), 12_000)                          # avant : jusqu'à 1 Mo pour lire une conclusion
            f = b["figure"]
            if f:
                self.assertIn(f["form"], ("gain", "share", "dots", "move", "side"))       # V72 : move, mouvement moyen du prix (« Qui est piégé ? ») ; side, au-dessus ou en dessous (VWAP)
                for row in f.get("rows") or []:
                    self.assertTrue(all(isinstance(v, (int, float)) for v in row[1:]), (x["kind"], row))
        self.assertIsNone(reports_mod.brief(self.DIRS, "XYZ", "tpo"))
        self.assertGreaterEqual(sum(1 for x in L if reports_mod.brief(self.DIRS, x["label"], x["kind"])["figure"]), len(L) * 0.7)

    def test_trades_are_stored_in_compact_columns(self):
        H = 3_600_000
        tr = [{"t": 10 * H, "asset": "SOL", "side": "short", "result": "stop", "hours": 5.4, "r": -1.02345}, {"t": 4 * H, "asset": "BTC", "side": "long", "result": "tp", "hours": 30.0, "r": 2.9},
              {"t": 10 * H, "asset": "BTC", "side": "long", "result": "timeout", "hours": 240.0, "r": 0.4}]
        self.assertEqual(flowstrat.trade_columns(tr, ["BTC", "SOL"]),
                         {"t0": 4 * H, "t": [0, 6, 6], "asset": "001", "side": "LLS", "result": "tos", "hours": [30, 240, 5], "r": [2.9, 0.4, -1.023]})
        self.assertEqual(flowstrat.trade_columns([], ["BTC"])["t"], [])
        bars = SimpleNamespace(t=[i * H for i in range(400)], c=[100.0 + i for i in range(400)], idx_at=lambda t: int(t // H))
        self.assertEqual(flowstrat.hold_curve(SimpleNamespace(b1h=bars), 0, 336 * H, 168 * H), [1.0, 2.68, 4.36])

    def test_costs_are_part_of_the_result(self):
        rep = reports_mod.load(self.DIRS, "ALL", "div")
        for k in ("1d", "4h", "1h"):
            c = rep["tfs"][k]["strategy"]["costs"]
            self.assertGreater(c["sans frais"]["expR"], c["frais normaux"]["expR"], k)
            self.assertGreater(c["frais normaux"]["expR"], c["frais doublés"]["expR"], k)
            self.assertAlmostEqual(c["frais normaux"]["expR"], rep["tfs"][k]["strategy"]["all"]["expR"], 3, k)


if __name__ == "__main__":
    unittest.main()
