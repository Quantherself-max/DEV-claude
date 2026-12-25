"""V72 · Changer de paire ou d'unité de temps sans attendre. La page demande d'abord les bougies, abandonne ce qu'elle n'attend plus et ne lit que les courbes
qu'elle dessine ; le terminal garde les autres paires prêtes, ne calcule plus une réponse que personne n'attend, et ses gros calculs de fond s'écartent quand la
page demande quelque chose. Page laissée ouverte, terminal fermé : quelques demandes par seconde, plus cinquante."""
from __future__ import annotations
import json
import math
import random
import socket
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace as NS
from unittest import mock

import server
import service as service_mod
from config import Config
from data import trades as trades_mod
from data.simulated import SimulatedSource
from engine import bias, calme, stats, tpo, vpx
from engine.atr import Candle
from engine.liqmap import LiqMap, LiqMapKeeper
from tests.test_v23 import make_trades, zip_day
from tests.test_v69 import BROWSER, node, read

H, DAY = 3_600_000, 86_400_000
NOW = 1_772_000_000_000

# Les vraies fonctions de la page (app.js), une horloge que l'on avance à la main et un faux réseau où chaque demande reste en route tant qu'on n'y répond pas.
QUEUE = BROWSER + r"""
const app = fs.readFileSync(process.argv[1] + '/app.js', 'utf8');
const cut = (a, b) => { const i = app.indexOf(a), j = app.indexOf(b, i); if (i < 0 || j < 0) throw new Error('introuvable : ' + a); return app.slice(i, j); };
let now = 1772000000000, seq = 0; const timers = new Map(), asked = [], calls = [], saved = [], label = {textContent: '', className: ''};
const flush = () => new Promise(ok => setImmediate(ok));
const pass = async ms => { const end = now + ms; for (;;) { const d = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0]; if (!d) break;
  now = Math.max(now, d[1].at); timers.delete(d[0]); d[1].f(); await flush(); } now = end; await flush(); };
const S = {symbol: 'BTCUSDT', tf: '1h', mainOpts: {}, vpOpts: {}, cfg: {tfs: ['5m', '1h', '4h', '1d'], symbols: ['BTCUSDT', 'SOLUSDT']}, liqOpts: {hours: 24}, version: 0, serN: 0, data: null, series: null, vpd: null, page: 'desk'};
Object.assign(ctx, {AbortController, st: S, panels: [], $: () => label, live: {}, document: {querySelectorAll: () => [], body: {classList: {add() {}, remove() {}}}},
  setTimeout: (f, ms, ...a) => { timers.set(++seq, {at: now + (ms || 0), f: () => f(...a)}); return seq; }, clearTimeout: id => { timers.delete(id); }, Date: class extends Date { static now() { return now; } },
  Passe: {drop() {}, keep() {}}, Desk: {rememberTf() {}, apply() {}, wsOf: () => ({}), vwapStatus() {}}, MTF: {refresh() { calls.push('MTF'); }}, TPO: {refresh() { calls.push('TPO'); }}, hasMod: () => false,
  savePrefs: () => saved.push(S.tf), liveConnect() {}, cbConnect() {}, applyLayout: () => ctx.setTimeout(() => ctx.refreshAll(), 90), views: ['main'], mergeTail: () => null, showErr() {}, apply: d => { S.data = d; }, lookAgain() {},
  fetch: (u, o = {}) => new Promise((ok, ko) => { const q = {u, state: 'en route', ok: async d => { q.state = 'répondue'; ok({ok: true, status: 200, headers: {get: () => null}, json: async () => d}); await flush(); await flush(); },
    ko: async m => { q.state = 'échec'; ko(new TypeError(m)); await flush(); await flush(); }}; asked.push(q);
    if (o.signal) o.signal.addEventListener('abort', () => { if (q.state === 'en route') { q.state = 'abandonnée'; ko(Object.assign(new Error('abandon'), {name: 'AbortError'})); } }); })});
ctx.needs = k => ctx.views.includes(k); ctx.LT = {st: S, TF_SEC: {'5m': 300, '1h': 3600, '4h': 14400, '1d': 86400}, livePrice: () => 1, fmtP: String};
load('vwaps.js');
vm.runInContext('var timer, vpTimer;\n' + cut('async function api(', '// ---------- etat partage') + cut('const needsSeries = ', 'function syncRange() {') + cut('async function poll(again) {', 'function buildControls(cfg) {')
  + cut('function curveKinds() {', 'async function saveVP') + cut('function openTf(', 'function applyTheme() {') + 'function changePair(s) { const sel = {value: s};\n' + cut('    st.symbol = sel.value;', "    if (st.page === 'quant'") + '}', ctx);
for (const f of ['pollHeat', 'pollLiqs', 'pollXProf', 'pollSpotProf', 'pollAnalysis', 'pollSignals']) ctx[f] = () => calls.push(f);
const path = q => q.u.replace(/^\/api\//, ''), urls = () => asked.map(path), done = () => { console.log(JSON.stringify(out)); process.exit(0); };
const state = (sym, tf, v = 'a') => ({ready: true, symbol: sym, tf, v, candles: [[1, 1, 1, 1, 1, 1]], vwaps: []});
"""


# Les lectures des fenêtres et des images du graphique (desk.js), avec une horloge et des réponses qu'on tient dans la main
DESK = QUEUE + r"""
ctx.document = el; load('viz.js', 'profil.js'); delete ctx.Desk; load('desk.js'); const D = get('Desk'), P = {kind: 'main', visible: () => true, body: {clientHeight: 500, clientWidth: 900}, plotWidth: () => 800, candleBottom: h => h - 30, series: {coordinateToPrice: y => 100 - y / 10},
  chart: {timeScale: () => ({getVisibleLogicalRange: () => range, width: () => 800})}};
let clock = 1772000000000, range = {from: 0, to: 1}; const reads = []; ctx.Date = class extends Date { static now() { return clock; } };
const once = (what, key, u) => new Promise((ok, ko) => reads.push({what, key, u, ok, ko}));
Object.assign(ctx.LT, {panels: () => [P], once, quiet: e => !!e && e.name === 'AbortError', api: () => new Promise(() => {}), serverNow: () => clock, savePrefs() {}, needs: () => true});
vm.runInContext('var LT;', ctx);
"""


class PageQueueTest(unittest.TestCase):
    def test_one_reading_per_subject(self):
        """Même lecture encore en route : pas envoyée deux fois. Une autre paire : l'ancienne est abandonnée. Un réglage changé : redemandée."""
        r = node(QUEUE + r"""
(async () => {
  const quiet = get('quiet'), a = ctx.once('x', 'BTC', '/a'), b = ctx.once('x', 'BTC', '/a'); out.one = asked.length;
  await asked[0].ok({v: 1}); out.both = [(await a).v, (await b).v];
  const c = ctx.once('x', 'BTC', '/a').catch(e => quiet(e)); out.two = asked.length;                                   // la première est finie : on relit
  const d = ctx.once('x', 'SOL', '/b').catch(e => quiet(e)), y = ctx.once('y', 'BTC', '/y'); await flush(); out.gone = [await c, asked.map(q => q.state)];
  ctx.once('x', 'SOL', '/b').catch(() => 0); out.still = asked.length;                                                 // la fin de l'ancienne n'a pas effacé la nouvelle
  const e = ctx.once('x', 'SOL', '/b', true).catch(e => quiet(e)); await flush(); out.again = [await d, asked.length, asked[2].state];
  now += 59000; ctx.once('x', 'SOL', '/b'); out.minute = asked.length; now += 2000; ctx.once('x', 'SOL', '/b').catch(() => 0); out.lost = asked.length;      // réponse perdue : une minute au plus
  now -= 7200000; ctx.once('x', 'SOL', '/b').catch(() => 0); out.back = asked.length;                                  // horloge du PC reculée
  await flush(); await asked[asked.length - 1].ko('coupure'); out.free = Object.keys(get('going')); const z = ctx.once('x', 'SOL', '/b'); out.after = asked.length;
  out.real = quiet(new TypeError('coupure')) || quiet(null); done();
})();
""")
        self.assertEqual((r["one"], r["both"], r["two"]), (1, [1, 1], 2))
        self.assertEqual(r["gone"], [True, ["répondue", "abandonnée", "en route", "en route"]])
        self.assertEqual((r["still"], r["again"]), (4, [True, 5, "abandonnée"]))
        self.assertEqual((r["minute"], r["lost"], r["back"]), (5, 6, 7))
        self.assertEqual((r["free"], r["after"], r["real"]), (["y"], 8, False))

    def test_candles_first(self):
        r = node(QUEUE + r"""
(async () => {
  ctx.views = ['main', 'liq']; S.mainOpts = {vwapk: true}; S.data = state('BTCUSDT', '1h');
  ctx.setTf('4h'); await flush(); ctx.refreshAll(); out.first = [urls(), calls.length];                                // les bougies seules, même si la vue se redessine
  await asked[0].ok(state('BTCUSDT', '4h')); out.then = [urls().slice(1), calls.splice(0)];
  ctx.setTf('5m'); await flush(); asked.length = 0; await pass(2900); out.wait = calls.length; await pass(200); out.late = calls.splice(0); const n = asked.length;      // elles tardent : le reste part après trois secondes
  const q = asked.find(x => x.u.includes('/api/state')) ; out.once = !q;                                               // la même lecture n'est pas repartie toutes les deux secondes
  S.tf = '1h'; S.data = null; asked.length = 0; calls.length = 0;
  ctx.changePair('SOLUSDT'); ctx.setTf('1d'); ctx.changePair('BTCUSDT'); ctx.setTf('4h'); await pass(500); out.burst = asked.map(x => [path(x).replace(/&gex.*/, ''), x.state]); out.before = calls.filter(c => !['MTF', 'TPO'].includes(c));
  calls.length = 0; await asked[asked.length - 1].ok(state('BTCUSDT', '4h', 'b')); await pass(1500); out.after = calls.splice(0); out.shown = [S.data.symbol, S.data.tf];
  ctx.changePair('SOLUSDT'); calls.length = 0; await pass(100); await asked[asked.length - 1].ok(state('SOLUSDT', '4h', 'c')); out.pair = calls.splice(0);
  done();
})();
""")
        rest = ["pollHeat", "pollLiqs", "pollXProf", "pollSpotProf"]
        self.assertEqual(r["first"], [["state?symbol=BTCUSDT&tf=4h&gexScope=all&gexSrc=all"], 0])
        self.assertEqual(r["then"], [["vp?symbol=BTCUSDT&tf=4h"], rest])
        self.assertEqual((r["wait"], r["late"], r["once"]), (0, rest, True))
        self.assertEqual([s for _, s in r["burst"]], ["abandonnée"] * 3 + ["en route"])                              # quatre changements : une seule lecture reste en route
        self.assertEqual((r["burst"][-1][0], r["before"]), ("state?symbol=BTCUSDT&tf=4h", []))
        self.assertEqual((r["after"], r["shown"]), (rest, ["BTCUSDT", "4h"]))                                         # et le reste n'est demandé qu'une fois
        self.assertEqual(r["pair"], rest + ["pollAnalysis", "pollSignals"])

    def test_abandoned_is_not_a_failure(self):
        r = node(QUEUE + r"""
(async () => {
  ctx.poll(); await flush(); ctx.setTf('4h'); await flush(); await flush(); out.quiet = label.textContent;
  await pass(1900); out.n = asked.length; ctx.poll(); out.same = asked.length; ctx.poll(true); await flush(); out.forced = [asked.length, asked[1].state];
  await asked[asked.length - 1].ko('Failed to fetch'); out.real = [label.textContent.slice(0, 20), label.className]; const k = asked.length; await pass(2100); out.retry = asked.length - k; done();
})();
""")
        self.assertEqual((r["quiet"], r["n"], r["same"], r["forced"]), ("", 2, 2, [3, "abandonnée"]))
        self.assertEqual((r["real"], r["retry"]), (["terminal injoignable", "bad"], 1))                              # une vraie panne se dit, et la page réessaie toute seule

    def test_only_the_curves_on_screen_are_read(self):
        """Avant : toutes les courbes à chaque changement, 290 Ko dont rien n'était dessiné avec les réglages d'origine."""
        r = node(QUEUE + r"""
(async () => {
  const ask = async (views, main, grid, vwaps) => { ctx.views = views; S.mainOpts = main; S.vpOpts = grid || {}; S.data = {...state('BTCUSDT', '1h'), vwaps: vwaps || []}; asked.length = 0; ctx.pollVP(true); await flush();
    return urls().filter(u => u.startsWith('series')).map(u => u.replace('series?symbol=BTCUSDT&tf=1h', ''))[0] || 'rien'; };
  const rows = [{key: 'M', anchor: 1, stars: 3, w: 0.9, age: 40}, {key: 'D', anchor: 2, stars: 1, w: 0.2, age: 1}];
  out.none = await ask(['main'], {vwapk: true}); out.key = await ask(['main'], {vwapk: true}, {}, rows); out.bands = await ask(['main'], {vwapb: true, vbK: ['W', 'pM']});
  out.day = await ask(['main'], {vwap: true}); out.some = await ask(['main'], {vwapW: true, vwapQ: true, avwap: true}); out.all = await ask(['main'], {vwap: true, vwapW: true, vwapM: true, vwapQ: true, vwapY: true, avwap: true});
  out.grid = await ask(['vp'], {vwapW: true}, {vD: true, vY: true, avwap: true}); out.off = await ask(['mtf'], {vwap: true});
  // une courbe de plus à l'écran : ce qui était en route ne suffit pas
  S.mainOpts = {vwap: true}; ctx.views = ['main']; asked.length = 0; ctx.pollVP(); await flush(); S.mainOpts = {vwap: true, vwapW: true}; ctx.pollVP(); await flush(); out.more = asked.filter(q => q.u.includes('/series')).map(q => [q.u.split('&only=')[1], q.state]);
  done();
})();
""")
        self.assertEqual((r["none"], r["off"]), ("rien", "rien"))
        self.assertEqual((r["key"], r["bands"]), ("&bands=M&only=-", "&bands=W,pM&only=-"))
        self.assertEqual((r["day"], r["some"], r["all"], r["grid"]), ("&only=D", "&only=W,Q,A", "&only=D,W,M,Q,Y,A", "&only=D,Y,A"))
        self.assertEqual(r["more"], [["D", "abandonnée"], ["D,W", "en route"]])

    def test_what_is_read_is_what_is_drawn(self):
        """Toutes les combinaisons d'éléments : les lignes dessinées avec les courbes demandées sont exactement celles de la réponse complète."""
        r = node(QUEUE + r"""
ctx.document = el; load('viz.js', 'profil.js', 'panes.js', 'panels.js', 'passe.js'); const Panel = get('Panel');
const T = [1, 2, 3], KS = ['D', 'W', 'M', 'Q', 'Y'], full = {ready: true, symbol: 'BTCUSDT', tf: '1h', times: T, cuts: {}, vwap: {}, sd: {}, at: {}, avwap: [1, 2].map(i => ({label: 'AVWAP ' + i, v: [i, i, i], anchor: i, stars: 1})), bands: []};
KS.forEach((k, i) => { full.vwap[k] = [i + 1, i + 2, i + 3]; full.sd[k] = [0.1 * i, 0.2, 0.3]; full.at[k] = {anchor: i, stars: 2, w: 0.5, age: 9}; });
const part = only => { const K = only.split(','), pick = o => Object.fromEntries(Object.entries(o).filter(([k]) => K.includes(k))); return {...full, vwap: pick(full.vwap), sd: pick(full.sd), at: pick(full.at), avwap: K.includes('A') ? full.avwap : []}; };
Object.assign(ctx.LT, {PER: {d: '#111111', w: '#222222', m: '#333333', y: '#444444'}, linePts: (t, v) => t.map((x, i) => [x, v[i]]), barEnd: t => t});
const draw = (kind, series) => { const L = []; const P = Object.create(Panel.prototype); S.series = series; S.data = state('BTCUSDT', '1h');
  Object.assign(P, {kind, layers: {}, series: {options: () => ({})}, th: () => ({vwap: '#fff', band: '#ccc'}), chart: {addLineSeries: o => ({applyOptions() {}, setData: d => L.push([o.color, d])}), removeSeries() {}}}); P.applySeries(); return JSON.stringify(L); };
let n = 0, lines = 0; out.bad = [];
for (const [kind, names] of [['main', ['vwap', 'vwapW', 'vwapM', 'vwapQ', 'vwapY', 'avwap']], ['vp', ['vD', 'vW', 'vM', 'vY', 'avwap', 'bands']]]) for (let c = 0; c < 64; c++) {
  const o = Object.fromEntries(names.map((k, i) => [k, !!(c >> i & 1)])); ctx.views = [kind]; S.mainOpts = kind === 'main' ? o : {}; S.vpOpts = kind === 'vp' ? o : {};
  const a = draw(kind, full), b = draw(kind, part(ctx.curveKinds().join(','))); n++; lines += JSON.parse(a).length; if (a !== b) out.bad.push([kind, c]);
}
out.n = n; out.lines = lines;
""")
        self.assertEqual((r["bad"], r["n"]), ([], 128))
        self.assertGreater(r["lines"], 400)

    def test_windows_of_the_old_pair_do_not_make_the_new_one_wait(self):
        """Fenêtres sous le graphique et images (carnet, liquidations). Et après une panne, cinq secondes de pause : la lecture repartait à chaque image."""
        r = node(DESK + r"""
(async () => {
  try { D.init(ctx.LT); } catch (e) { /* menus : pas besoin ici */ }
  const go = (sym, tf) => { S.symbol = sym; S.tf = tf; S.layout = 'main'; S.mainOpts = {oi: true, sizes: true}; S.data = {symbol: sym, tf, candles: [[1, 1, 1, 1, 1, 1], [2, 1, 1, 1, 1, 1]]}; };
  const see = () => reads.splice(0).map(q => q.what + ' ' + q.key.split('|').slice(0, 2).join(' '));
  go('BTCUSDT', '1h'); D.tick(); D.tick(); const old = reads.slice(); out.first = see();
  go('SOLUSDT', '1h'); D.tick(); D.tick(); const sol = reads.slice(); out.pair = see();
  old.forEach(q => q.ko(Object.assign(new Error('x'), {name: 'AbortError'}))); await flush(); D.tick(); out.aborted = see();             // la fin de l'ancienne ne libère pas la place de la nouvelle
  sol.forEach(q => q.ko(new TypeError('Failed to fetch'))); await flush(); for (let i = 0; i < 50; i++) D.tick(); out.closed = see();    // terminal fermé : cinquante images, aucune demande
  clock += 5100; D.tick(); D.tick(); out.later = see(); go('BTCUSDT', '4h'); D.tick(); out.other = see(); done();
})();
""")
        both = lambda s: ["ind " + s, "sizes " + s]
        self.assertEqual((r["first"], r["pair"], r["aborted"]), (both("BTCUSDT 1h"), both("SOLUSDT 1h"), []))
        self.assertEqual((r["closed"], r["later"], r["other"]), ([], both("SOLUSDT 1h"), both("BTCUSDT 4h")))

    def test_each_window_asks_for_what_it_shows_at_its_own_pace(self):
        r = node(DESK + r"""
(async () => {
  try { D.init(ctx.LT); } catch (e) { /* menus : pas besoin ici */ }
  const bars = [[1, 1, 1, 1, 1, 1], [2, 1, 1, 1, 1, 1]], go = (sym, tf, o) => { S.symbol = sym; S.tf = tf; S.mainOpts = o; S.data = {symbol: sym, tf, candles: bars.slice()}; }, see = () => reads.splice(0).map(q => q.u.replace('/api/', ''));
  const url = (o, i) => { go(i % 2 ? 'SOLUSDT' : 'BTCUSDT', '1h', o); D.tick(); return (see()[0] || 'rien').replace(/^indicators.symbol=[A-Z]+.tf=1h/, 'ind'); };
  out.urls = [{oi: 1}, {delta: 1}, {fund: 1}, {dspot: 1}, {cvd: 1}, {cvd: 1, cvdMode: 'spot'}, {cvd: 1, cvdMode: 'both'}, {cvd: 1, cvdMode: 'perp'}, {liq: 1}, {optf: 1}, {fund: 1, dspot: 1, liq: 1, optf: 1}, {}].map(url);
  S.data = null; S.mainOpts = {oi: 1, sizes: 1}; D.tick(); S.data = {candles: []}; D.tick(); go('BTCUSDT', '4h', {oi: 1, sizes: 1}); S.page = 'quant'; D.tick(); S.page = 'desk'; out.nothing = see();
  // rythme : trente secondes (quinze avec les liquidations ou les options), tout de suite à la bougie suivante
  const answer = async (q, x = {}) => { q.ok({symbol: S.symbol, tf: S.tf, ...x}); await flush(); }, due = async ms => { clock += ms; D.tick(); const n = reads.length; for (const q of reads.splice(0)) await answer(q); return n; };
  const pace = async o => { go('BTCUSDT', '4h', o); D.tick(); for (const q of reads.splice(0)) await answer(q); const a = [await due(14999), await due(1), await due(14999), await due(1)]; S.data.candles.push([3, 1, 1, 1, 1, 1]); return a.concat(await due(0)); };
  out.pace = [await pace({oi: 1}), await pace({liq: 1}), await pace({optf: 1}), await pace({sizes: 1})]; D.pollHeat(true); out.forced = see();
  // réponse d'une autre paire, d'une autre unité ou d'autres fenêtres : laissée de côté
  const late = async (change, o = {oi: 1, sizes: 1}) => { go('BTCUSDT', '15m', o); S.ind = S.size = null; reads.length = 0; clock += 60000; D.tick(); const Q = reads.splice(0); change(); for (const q of Q) q.ok({symbol: 'BTCUSDT', tf: '15m'}); await flush(); return [!!S.ind, !!S.size]; };
  out.late = [await late(() => 0), await late(() => { S.symbol = 'SOLUSDT'; }), await late(() => { S.tf = '1h'; }), await late(() => { S.mainOpts.fund = 1; }), await late(() => { S.mainOpts.dspot = 1; }), await late(() => { S.mainOpts.liq = 1; }), await late(() => { S.mainOpts.optf = 1; })];
  // images du carnet et des liquidations
  ctx.atob = atob; reads.length = 0; const img = {ready: true, cols: 2, rows: 1, data: btoa('\x05\xff')}, one = async (d = {...img}) => { const Q = reads.splice(0); for (const q of Q) q.ok(d); await flush(); return Q.map(q => q.what + ' ' + q.u.split('?')[0]); };
  S.heatEx = ['okx', 'by&bit']; go('BTCUSDT', '1h', {heat: 1, liqmap: 1}); D.pollHeat(false); out.heat = reads.map(q => q.u); out.images = await one(); out.stored = [S.bookHeat.at === clock, [...S.bookHeat.bytes], !!S.bookHeat.img, S.liqMap.at === clock];
  out.again = [(D.pollHeat(false), await one()), (clock += 29400, D.pollHeat(false), await one()), (clock += 200, D.pollHeat(false), await one()), (clock += 29950, D.pollHeat(false), await one())];
  range = {from: 0, to: 0.4}; D.tick(); out.moved = [reads.length, (clock += 400, D.tick(), reads.length), (clock += 101, D.tick(), D.tick(), await one())]; range = {from: 0, to: 1};
  D.pollHeat(true); D.pollHeat(true); out.once = reads.length; const old = reads.splice(0); S.symbol = 'SOLUSDT'; const kept = S.bookHeat; old.forEach(q => q.ok({...img})); await flush(); out.other = S.bookHeat === kept; D.pollHeat(true); out.sol = reads.map(q => q.u.split('&')[0]);
  await one({ready: true, empty: true, cols: 2, rows: 1}); out.empty = [S.bookHeat.empty, S.bookHeat.img === undefined]; D.pollHeat(true); reads.splice(0).forEach(q => q.ko(new Error('coupure'))); await flush(); D.pollHeat(true); out.retry = reads.length; reads.length = 0;
  const every = async (tf, ms) => { go('BTCUSDT', tf, {heat: 1}); D.pollHeat(true); await one(); clock += ms - 501; D.pollHeat(false); const a = reads.length; clock += 1; D.pollHeat(false); const b = reads.length; await one(); return [a, b]; };
  out.every = [await every('5m', 8000), await every('15m', 15000), await every('1h', 30000), await every('4h', 60000)]; done();
})();
""", timeout=90)
        self.assertEqual(r["urls"], ["ind", "ind", "ind&fund=1", "ind&spot=1", "ind", "ind&spot=1", "ind&spot=1", "ind", "ind&liq=1", "ind&opt=1", "ind&fund=1&spot=1&liq=1&opt=1", "rien"])
        self.assertEqual(r["nothing"], [])
        self.assertEqual(r["pace"], [[0, 0, 0, 1, 1], [0, 1, 0, 1, 1], [0, 1, 0, 1, 1], [0, 1, 0, 1, 1]])
        self.assertEqual(r["forced"], ["sizeflow?symbol=BTCUSDT&tf=4h"])
        self.assertEqual(r["late"], [[True, True], [False, False], [False, False]] + [[False, True]] * 4)
        self.assertEqual([u.split("&t0=")[0] for u in r["heat"]], ["/api/heatmap?symbol=BTCUSDT", "/api/liqmap?symbol=BTCUSDT"])
        self.assertTrue(r["heat"][0].endswith("&cols=400&rows=250&ex=okx%2Cby%26bit"), r["heat"][0])
        both = ["image heat /api/heatmap", "image liqmap /api/liqmap"]
        self.assertEqual((r["images"], r["stored"]), (both, [True, [5, 255], True, True]))
        self.assertEqual(r["again"], [[], [], both[:1], both])                                                       # carnet toutes les 30 secondes, liquidations chaque minute
        self.assertEqual((r["moved"], r["once"], r["other"]), ([0, 0, both], 2, True))                               # la vue bouge : une demande, une demi-seconde après
        self.assertEqual((r["sol"], r["empty"], r["retry"]), (["/api/heatmap?symbol=SOLUSDT", "/api/liqmap?symbol=SOLUSDT"], [True, True], 2))
        self.assertEqual(r["every"], [[0, 1]] * 4)

    def test_no_message_for_an_abandoned_reading(self):
        """Grille multi-unités : la lecture abandonnée d'une ancienne paire n'écrit pas « indisponible » sur le graphique de la nouvelle ; une vraie panne, si."""
        r = node(QUEUE + r"""
const texts = [], spy = new Proxy(function () {}, {get: (t, k) => k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? function* () {} : k === 'length' ? 0 : spy, set: (t, k, v) => { if (k === 'textContent') texts.push(String(v)); return true; }, apply: () => spy, construct: () => spy});
ctx.document = spy; ctx.LightweightCharts = spy; vm.runInContext('var LT;', ctx); load('viz.js', 'panels.js', 'mtf.js'); const M = get('MTF'), reads = [];
Object.assign(S, {theme: 'nuit', mtf: {n: 2, tfs: ['1h', '4h']}, sig: null});
Object.assign(ctx.LT, {once: (what, key) => new Promise((ok, ko) => reads.push({what, key, ko})), quiet: e => e.name === 'AbortError', pxFormat: () => ({}), linePts: () => [], barStart: t => t, barEnd: t => t, serverNow: () => 0, savePrefs() {}, change24: () => null, leftTxt: () => '', planVisible: () => false, parisAt: () => ''});
(async () => {
  M.init(ctx.LT, spy); M.show(); out.reads = reads.map(q => q.key); texts.length = 0;
  reads[0].ko(Object.assign(new Error('abandon'), {name: 'AbortError'})); await flush(); out.quiet = texts.filter(t => t.startsWith('indisponible')); reads[1].ko(new Error('coupure')); await flush(); out.real = texts.filter(t => t.startsWith('indisponible')); done();
})();
""")
        self.assertEqual((r["reads"], r["quiet"], r["real"]), (["BTCUSDT|1h", "BTCUSDT|4h"], [], ["indisponible : coupure"]))
        for f in ("tpo.js", "qtab.js"):                                                          # les autres pages : aucune erreur écrite sans cette question d'abord
            src = read(f)
            for i in [i for i in range(len(src)) if src.startswith("LT.once(", i)]:
                self.assertRegex(src[src.index("catch (e) {", i):][:60], r"catch \(e\) \{\s*if \(LT\.quiet\(e\)\) return;", f)


class StateTest(unittest.TestCase):
    """La lecture des prix par la page, réponse par réponse : bougies recollées, réponse en retard, terminal redémarré ou en panne."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(QUEUE + r"""
const seen = [], applied = [], heads = []; let boot = null, stale = null, reloaded = 0; delete ctx.mergeTail; vm.runInContext(cut('function mergeTail(prev, tail) {', '\n}') + '\n}', ctx);
Object.assign(ctx, {location: {reload: () => { reloaded++; }}, banner: (k, h) => seen.push([k, h]), updateBanner: x => seen.push(['mise à jour', x]), header: d => heads.push([d.error || '', S.clockOff]), esc: x => String(x).replace(/</g, '&lt;'), apply: d => { applied.push(d); S.data = d; }, barsIn: () => calls.push('bougies')});
ctx.fetch = (u, o = {}) => new Promise((ok, ko) => { const q = {u, ok: async d => { ok({headers: {get: k => ({'X-Terminal-Boot': boot, 'X-Terminal-Stale': stale})[k] ?? null}, json: async () => d}); await flush(); await flush(); }, ko: async m => { ko(new TypeError(m)); await flush(); await flush(); }}; asked.push(q);
  if (o.signal) o.signal.addEventListener('abort', () => ko(Object.assign(new Error('abandon'), {name: 'AbortError'}))); });
const bars = (a, z) => Array.from({length: z - a + 1}, (_, i) => [a + i, 1, 1, 1, 1, a + i]), full = (o = {}) => ({ready: true, v: 'v1', symbol: S.symbol, tf: S.tf, candles: bars(1, 9), ...o}), last = () => asked[asked.length - 1], ask = async () => { ctx.poll(); await flush(); return last(); };
const zero = o => { seen.length = applied.length = heads.length = asked.length = calls.length = 0; timers.clear(); label.textContent = label.className = ''; Object.assign(S, {symbol: 'BTCUSDT', tf: '1h', mainOpts: {}, data: null, stateKey: null, clockOff: 0, ...o}); };
(async () => {
  // la première lecture demande tout ; ensuite la page dit ce qu'elle a, et ne reçoit que la fin
  let q = await ask(); await q.ok(full()); out.first = [q.u, applied.length, S.stateKey, calls.slice()];
  q = await ask(); await q.ok({same: true, error: 'une source manque', now: now + 1500}); out.same = [q.u.split('&v=')[1], applied.length, S.data.error, heads.slice()]; heads.length = 0; q = await ask(); await q.ok({same: true}); out.plain = [S.data.error === undefined, S.clockOff];
  q = await ask(); await q.ok(full({v: 'v2', tail: true, candles: [[9, 1, 1, 1, 2, 90], [10, 1, 1, 1, 3, 4]]})); out.tail = [applied.length, S.data.candles.map(b => b[0]), S.data.candles[8], S.data.v, 'tail' in S.data];
  // trou entre les deux : tout est redemandé, vingt fois plus vite que d'habitude
  q = await ask(); await q.ok(full({v: 'v3', tail: true, candles: bars(12, 14)})); const n = asked.length; await pass(49); const a = asked.length; await pass(1); out.hole = [applied.length, a - n, asked.length - n, last().u.includes('&v=')]; await last().ok(full({v: 'v4'})); out.whole = S.data.v;
  // les options du gamma font partie de la demande
  zero({mainOpts: {gexScope: 'week', gexSrc: 'deribit'}}); q = await ask(); await q.ok(full()); out.gex = [q.u, S.stateKey]; S.mainOpts = {gexScope: 'month'}; q = await ask(); out.gex2 = q.u;
  // réponse arrivée après un changement de paire, d'unité ou d'options : ni affichée, ni comptée
  out.late = []; for (const change of [() => { S.symbol = 'SOLUSDT'; }, () => { S.tf = '4h'; }, () => { S.mainOpts = {gexScope: 'week'}; }, () => { S.mainOpts = {gexSrc: 'okx'}; }, () => 0]) { zero(); q = await ask(); change(); await q.ok(full()); out.late.push([applied.length, calls.length, label.textContent, seen.length]); }
  zero(); q = await ask(); S.data = full(); S.stateKey = 'SOLUSDT|1h|all|all'; await q.ok({same: true, error: 'x', now}); out.lateSame = [S.data.error === undefined, heads.length]; zero(); q = await ask(); await q.ok({same: true, now}); out.empty = [heads.length, label.textContent]; await q.ok(null);
  // terminal relancé : la page se recharge une seule fois, et jamais à la première réponse
  zero({boot: null}); boot = 'A'; q = await ask(); await q.ok(full()); out.boot = [reloaded, S.boot, S.stale]; stale = '1'; q = await ask(); await q.ok(full()); out.stale = [reloaded, S.stale]; boot = null; q = await ask(); await q.ok(full()); out.noBoot = [reloaded, S.boot]; stale = '0'; boot = 'B'; applied.length = 0; q = await ask(); await q.ok(full()); out.again = [reloaded, applied.length, S.stale]; boot = null;
  // pas encore prêt, en panne, coupé
  zero(); q = await ask(); await q.ok({ready: false, error: 'chargement des donnees...'}); out.load = [label.textContent, label.className, seen.slice()]; zero(); q = await ask(); await q.ok({ready: false}); out.load2 = [label.textContent, seen.slice()];
  zero(); q = await ask(); await q.ok({ready: false, error: 'Binance <refuse>'}); out.error = [label.textContent, seen.slice()]; zero(); q = await ask(); await q.ko('Failed to fetch'); out.cut = [label.textContent, label.className, timers.size]; const k = asked.length; await pass(2000); out.retry = asked.length - k; await last().ok(full());
  zero(); ctx.apply = () => { throw new Error('dessin'); }; const err = ctx.console && ctx.console.error; if (ctx.console) ctx.console.error = () => 0; q = await ask(); await q.ok(full()); out.broken = [label.textContent, label.className]; if (ctx.console) ctx.console.error = err;
  // courbes et profils : ceux d'une autre paire ou d'une autre unité sont laissés, l'essentiel n'est pas redonné pour rien
  const V = ids => ({ready: true, profiles: ids.map(id => ({id}))}), curves = o => { zero({series: null, seriesKey: null, vpd: null, vpFocus: null, version: 0, serN: 0, ...o}); S.mainOpts = {vwap: true}; ctx.views = ['main']; }, find = w => asked.filter(q => q.u.includes('/' + w)).pop();
  let status = 0; ctx.Desk.vwapStatus = () => { status++; }; ctx.fetch = (u, o = {}) => new Promise((ok, ko) => asked.push({u, ok: async d => { ok({ok: true, status: 200, headers: {get: () => null}, json: async () => d}); await flush(); await flush(); }, ko: async () => { ko(new TypeError('x')); await flush(); await flush(); }}));
  const both = async (s, v) => { ctx.pollVP(true); await flush(); const a = find('series'), b = find('vp'); return async () => { if (a) await a.ok(s); await b.ok(v); return a && a.u; }; };
  curves(); let go = await both({v: 'c1'}, V(['A', 'B'])); await go(); out.curves = [S.series.v, S.series.stampN, S.seriesKey, S.vpFocus, S.vpd.profiles.length, S.version, status];
  S.vpFocus = 'B'; go = await both({same: true}, V(['A', 'B'])); out.known = (await go()).split('&v=')[1].split('&')[0]; out.kept = [S.series.v, S.series.stampN, S.vpFocus, S.version, status]; go = await both({v: 'c2'}, V(['A'])); await go(); out.next = [S.series.v, S.series.stampN, S.vpFocus]; go = await both({v: 'c3'}, V([])); await go(); out.noProfile = S.vpFocus;
  S.vpFocus = 'B'; go = await both({v: 'c4'}, {ready: false}); await go(); out.notReady = S.vpFocus; S.mainOpts = {vwapW: true}; go = await both({v: 'c5'}, V(['A'])); out.otherCurves = (await go()).includes('&v='); S.mainOpts = {}; go = await both(null, V(['A'])); await go(); out.none = [S.series.v, asked.filter(q => q.u.includes('/series')).length];
  out.lateCurves = []; for (const change of [() => { S.symbol = 'SOLUSDT'; }, () => { S.tf = '4h'; }]) { curves(); go = await both({v: 'z'}, V(['Z'])); change(); await go(); out.lateCurves.push([S.series, S.vpd, S.version]); }
  curves(); ctx.views = ['mtf']; asked.length = 0; timers.clear(); ctx.pollVP(true); await flush(); out.hidden = [asked.length, timers.size];
  // changer d'unité : une unité inconnue ne fait rien, la même non plus, et la date regardée reste au milieu de l'écran sauf si l'on vise un endroit
  const kept = []; ctx.Passe = {drop: () => kept.push('fin'), keep: t => kept.push(t)}; ctx.poll = () => kept.push('lecture'); const B = ['1h', '4h'].map(tf => ({dataset: {tf}, on: tf === '1h', classList: {toggle(c, v) { this.b.on = v; }}})); B.forEach(b => { b.classList.b = b; }); ctx.document.querySelectorAll = () => B;
  const set = (...a) => { kept.length = 0; saved.length = 0; S.data = 'ancien'; ctx.setTf(...a); return [kept.slice(), S.tf, S.data, B.map(b => b.on), saved.slice()]; }; zero(); out.tf = [set('3h'), set('1h'), set('4h'), set('1h', true)]; const cfg = S.cfg; S.cfg = null; out.noCfg = set('4h')[1]; S.cfg = cfg;
  // une case de la grille multi-unités ouverte en grand : la vue Graphique et cette unité, retenues toutes les deux
  Object.assign(ctx, {applyLayout: () => kept.push('dessin ' + S.layout)}); Object.assign(ctx.Desk, {rememberTf: t => kept.push(S.layout + ' ' + t), onLayout: l => { kept.push('vue ' + l); ctx.setTf('4h'); }}); S.layout = 'mtf'; kept.length = saved.length = 0; ctx.openTf('4h'); out.open = [kept.slice(), S.layout, S.tf, saved.slice()];
  S.layout = 'mtf'; kept.length = 0; ctx.openTf('2h'); out.openNone = [kept.slice(), S.layout];
  done();
})();
""")

    def test_only_the_end_of_the_candles_travels(self):
        r = self.r
        self.assertEqual(r["first"], ["/api/state?symbol=BTCUSDT&tf=1h&gexScope=all&gexSrc=all", 1, "BTCUSDT|1h|all|all", ["bougies"]])
        self.assertEqual(r["same"], ["v1", 1, "une source manque", [["une source manque", 1500]]])
        self.assertEqual(r["plain"], [True, 1500])                                       # le défaut disparaît dès qu'il est réglé, l'heure du terminal reste connue
        self.assertEqual(r["tail"], [2, list(range(1, 11)), [9, 1, 1, 1, 2, 90], "v2", False])
        self.assertEqual((r["hole"], r["whole"]), ([2, 0, 1, False], "v4"))
        self.assertEqual(r["gex"], ["/api/state?symbol=BTCUSDT&tf=1h&gexScope=week&gexSrc=deribit", "BTCUSDT|1h|week|deribit"])
        self.assertEqual(r["gex2"], "/api/state?symbol=BTCUSDT&tf=1h&gexScope=month&gexSrc=all")      # autre réglage : la version connue ne sert plus

    def test_a_late_answer_is_never_shown(self):
        self.assertEqual(self.r["late"], [[0, 0, "", 0]] * 4 + [[1, 1, "", 0]])
        self.assertEqual((self.r["lateSame"], self.r["empty"]), ([True, 0], [0, ""]))

    def test_restarted_terminal(self):
        r = self.r
        self.assertEqual((r["boot"], r["stale"], r["noBoot"], r["again"]), ([0, "A", False], [0, True], [0, "A"], [1, 0, True]))

    def test_not_ready_or_broken(self):
        r = self.r
        self.assertEqual(r["load"], ["chargement des données...", "muted", [["mise à jour", None]]])
        self.assertEqual(r["load2"], ["chargement des données...", [["mise à jour", None]]])
        self.assertEqual(r["error"], ["erreur", [["bad", "<span>Données indisponibles : Binance &lt;refuse></span><button data-open-settings>Tester la connexion</button>"]]])
        self.assertEqual((r["cut"], r["retry"]), (["terminal injoignable : redémarrage en cours, ou la fenêtre du programme est fermée", "bad", 1], 1))
        self.assertEqual(r["broken"], ["erreur d'affichage : dessin", "bad"])

    def test_curves_and_profiles(self):
        r = self.r
        self.assertEqual(r["curves"], ["c1", 1, "BTCUSDT|1h||D", "A", 2, 1, 1])
        self.assertEqual((r["known"], r["kept"]), ("c1", ["c1", 1, "B", 2, 1]))           # le profil choisi le reste tant qu'il existe
        self.assertEqual((r["next"], r["noProfile"], r["notReady"], r["otherCurves"]), (["c2", 2, "A"], None, "B", False))
        self.assertEqual((r["none"][0], r["none"][1]), ("c5", 6))                         # aucune courbe à l'écran : aucune demandée
        self.assertEqual(r["lateCurves"], [[None, None, 0]] * 2)
        self.assertEqual(r["hidden"], [0, 0])

    def test_change_of_unit(self):
        on = lambda tf: [tf == "1h", tf == "4h"]
        self.assertEqual(self.r["tf"], [[[], "1h", "ancien", on("1h"), []], [[], "1h", "ancien", on("1h"), []], [["fin", "4h", "lecture"], "4h", None, on("4h"), ["4h"]], [["lecture"], "1h", None, on("1h"), ["1h"]]])      # retenue dès le clic
        self.assertEqual(self.r["open"], [["main 4h", "vue main", "fin", "4h", "main 4h", "lecture", "dessin main"], "main", "4h", ["4h"]])
        self.assertEqual(self.r["openNone"], [[], "mtf"])
        self.assertEqual(self.r["noCfg"], "1h")


def hours(n, seed=3, p=100.0, t0=NOW // H * H):
    r, out = random.Random(seed), []
    for i in range(n):
        o, p = p, p * math.exp(r.gauss(0, 0.006))
        v = 100 + 80 * r.random()
        out.append(Candle(t0 - (n - i) * H, o, max(o, p) * 1.002, min(o, p) * 0.998, p, v, v * (0.3 + 0.4 * r.random())))
    return out


class BackgroundTest(unittest.TestCase):
    """Les gros calculs de fond : un seul à la fois, et la page passe devant."""

    def yields(self, f) -> int:
        with mock.patch.object(calme, "souffle") as s:
            f()
        return s.call_count

    def test_every_big_loop_gives_way(self):
        cs = hours(6000)
        oi, rnd, v = {}, random.Random(5), 1e6
        for k in cs:
            v *= 1 + rnd.gauss(0, 0.01)
            oi[k.t + H] = v
        self.assertGreaterEqual(self.yields(lambda: LiqMap(400).feed(cs[:1000], oi.get, cs[1000].t)), 1000 // 64)
        rows = make_trades(NOW // DAY * DAY - DAY, NOW // DAY * DAY - DAY + 6 * H, every_ms=1000)
        self.assertGreater(len(rows), 10_000)
        self.assertGreaterEqual(self.yields(lambda: trades_mod.parse_day(zip_day(rows))), len(rows) // 2048)
        atrs = stats.atr_series(cs)
        self.assertGreaterEqual(self.yields(lambda: stats.reaction_stats(cs, atrs=atrs)), len(cs) // 128)
        self.assertGreaterEqual(self.yields(lambda: stats.reach_table(cs, atrs)), len(stats.REACH_HOURS))
        r, n = random.Random(2), 400
        X, y = [[r.gauss(0, 1) for _ in range(5)] for _ in range(n)], [r.randrange(2) for _ in range(n)]
        self.assertGreaterEqual(self.yields(lambda: bias.build_features(cs)), len(cs) // 512)
        self.assertGreaterEqual(self.yields(lambda: bias.fit_logistic(X, y, 1.0)), 6 * 2)                          # chaque colonne, à chaque passage
        self.assertEqual(self.yields(lambda: bias._boot_ci([r.random() for _ in y], y, 0.5, reps=50, block=12)), 50)
        rows, up = [[r.gauss(0, 1)] for _ in range(6000)], [r.randrange(2) for _ in range(6000)]
        with mock.patch.object(bias, "train", lambda X, y: None), mock.patch.object(bias, "predict", lambda m, x: 0.5):
            self.assertGreaterEqual(self.yields(lambda: bias.walk_forward(rows, up, range(6000), 4)), 4)           # chaque pli de la vérification dans le temps

    def test_gives_way_a_moment_only(self):
        """Personne n'attend : aucune pause. Une demande en route : une pause, qui finit avec elle, et de toute façon après cinquante millièmes de seconde."""
        t, naps = [0.0], []

        def sleep(s):
            naps.append(s)
            t[0] += s
            if len(naps) == stop[0]:
                calme.page.__exit__()
        stop = [0]
        calme.souffle(sleep=sleep, now=lambda: t[0])
        self.assertEqual(naps, [])
        calme.page.__enter__()
        calme.souffle(sleep=sleep, now=lambda: t[0])
        self.assertTrue(0.045 <= sum(naps) <= 0.06, naps)
        naps.clear()
        stop[0] = 3
        calme.souffle(sleep=sleep, now=lambda: t[0])
        self.assertEqual((len(naps), calme.page.n), (3, 0))

    def test_the_page_is_not_slowed_down(self):
        """Une carte des liquidations se construit pendant que la page demande quelque chose : le calcul de fond rend presque tout le processeur."""
        cs = hours(3000)
        oi = {k.t + H: 1e6 * (1 + 0.1 * math.sin(i)) for i, k in enumerate(cs)}
        seen = []

        class Watch(dict):
            def get(self, t, d=None):
                seen.append(time.perf_counter())
                return oi.get(t, d)
        th = threading.Thread(target=lambda: LiqMap(400).feed(cs, Watch().get, cs[-1].t + H), daemon=True)
        with calme.page:
            th.start()
            time.sleep(0.6)
            rate_busy = len(seen) / 0.6
        th.join(60)
        rate_free = (len(seen) - rate_busy * 0.6) / max(1e-6, seen[-1] - seen[int(rate_busy * 0.6)])
        self.assertLess(rate_busy, 0.5 * rate_free)

    def test_one_at_a_time(self):
        """Statistiques de trois paires, cartes et archives : jamais deux en même temps, ni pendant qu'une réponse du réseau se fait attendre."""
        svc = service_mod.Service(SimulatedSource(now_ms=NOW), Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT", "PUMPUSDT"), data_dir=tempfile.mkdtemp()))
        busy, worst, order = [0], [0], []

        def big(*a, **k):
            busy[0] += 1
            worst[0] = max(worst[0], busy[0])
            time.sleep(0.03)
            busy[0] -= 1
            return {"family": {}, "since": 0, "ready": False}

        def slow_net(*a):                                                          # pendant l'attente du réseau, un autre calcul finit par avoir son tour
            def other():
                order.append(calme.tour.acquire(timeout=10))
                if order[-1]:
                    calme.tour.release()
            t = threading.Thread(target=other)
            t.start()
            t.join()
            return []
        for m in svc.markets.values():
            m.store.h1 = hours(1200)
            m.ready = True
        keeper = LiqMapKeeper("BTCUSDT", lambda: svc.markets["BTCUSDT"], None, now=lambda: NOW / 1000)
        with mock.patch.object(service_mod, "reaction_stats", big), mock.patch.object(service_mod, "reach_table", big), mock.patch.object(service_mod.bias_engine, "analyse", big), \
                mock.patch.object(LiqMap, "feed", big), mock.patch.object(svc.source, "funding_history", slow_net, create=True), mock.patch.object(svc, "load_absorb", lambda s: None):
            T = [threading.Thread(target=svc.compute_stats, args=(s,)) for s in svc.markets] + [threading.Thread(target=keeper.step)]
            [t.start() for t in T]
            [t.join(30) for t in T]
        self.assertEqual((worst[0], order, dict(svc.errors)), (1, [True] * 3, {}))

    def test_archives_wait_for_their_turn_too(self):
        ts = trades_mod.TradeSync("BTCUSDT", tempfile.mkdtemp(), 3, get=lambda *a: [])
        seen = []

        def parse(*a, **k):
            def other():
                seen.append(calme.tour.acquire(blocking=False))
                if seen[-1]:
                    calme.tour.release()
            t = threading.Thread(target=other)
            t.start()
            t.join()
            return None
        with mock.patch.object(trades_mod, "parse_day", parse):
            ts._load_day(NOW // DAY * DAY - DAY, b"")
        self.assertEqual(seen, [False])


class SameBiasTest(unittest.TestCase):
    """Le biais statistique va deux à trois fois plus vite, et donne les mêmes chiffres : comparé ici au calcul écrit simplement."""

    @staticmethod
    def plain_fit(X, y, lam, iters=8):
        p = len(X[0]) + 1
        w = [0.0] * p
        for _ in range(iters):
            g, hess = [0.0] * p, [[0.0] * p for _ in range(p)]
            for xi, yi in zip(X, y):
                row = [1.0] + xi
                pr = bias._sigmoid(sum(a * b for a, b in zip(w, row)))
                for a in range(p):
                    g[a] += (pr - yi) * row[a]
                    for b in range(p):
                        hess[a][b] += max(pr * (1 - pr), 1e-6) * row[a] * row[b]
            for a in range(1, p):
                g[a] += lam * w[a]
                hess[a][a] += lam
            step = bias._solve(hess, g)
            w = [a - b for a, b in zip(w, step)]
            if max(abs(s) for s in step) < 1e-6:
                break
        return w

    def test_fit(self):
        r = random.Random(8)
        for n, p, lam in ((400, 10, 60.0), (300, 1, 1e-3), (500, 4, 5.0)):
            X = [[r.gauss(0, 1) for _ in range(p)] for _ in range(n)]
            y = [1 if r.random() < bias._sigmoid(0.3 + 0.8 * x[0]) else 0 for x in X]
            for a, b in zip(bias.fit_logistic(X, y, lam), self.plain_fit(X, y, lam)):
                self.assertAlmostEqual(a, b, places=10)
        self.assertGreater(bias.fit_logistic(X, y, 5.0)[1], 0.5)                                                     # la variable qui compte est bien retrouvée

    def test_confidence(self):
        """Même tirage, mêmes intervalles que la mesure directe, prévisions égales comprises."""
        r = random.Random(4)
        for digits in (3, 1):                                                                                       # 1 : beaucoup de prévisions égales
            ys = [int(r.random() < 0.52) for _ in range(700)]
            preds = [round(0.5 + 0.1 * (y - 0.5) + r.gauss(0, 0.08), digits) for y in ys]
            base, rnd, acc = sum(ys) / len(ys), random.Random(11), {"auc": [], "skill": [], "edge": []}
            for _ in range(200):
                idx = []
                for _ in range(len(ys) // 12):
                    s = rnd.randrange(0, len(ys) - 12)
                    idx += range(s, s + 12)
                m = bias._metrics([preds[i] for i in idx], [ys[i] for i in idx], base)
                for k in acc:
                    acc[k].append(m[k])
            got = bias._boot_ci(preds, ys, base, block=12)
            for k, v in acc.items():
                v.sort()
                self.assertAlmostEqual(got[k][0], v[int(0.05 * len(v))], places=12, msg=k)
                self.assertAlmostEqual(got[k][1], v[int(0.95 * len(v)) - 1], places=12, msg=k)
            self.assertGreater(got["auc"][1] - got["auc"][0], 0.02)
        same = bias._boot_ci([0.4, 0.6] * 60, [1] * 120, 1.0, block=12)                                              # que des hausses : rien à classer
        self.assertEqual(same["auc"], (0.5, 0.5))


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = server.App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=tempfile.mkdtemp(), port=0), env_path=None, make_source=lambda c: SimulatedSource(now_ms=NOW))
        cls.app.service.refresh_all()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.app))
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_only_the_curves_asked(self):
        s = self.app.service
        full = s.get_series("BTCUSDT", "1h", ("M",))
        self.assertGreater(len(full["avwap"]), 2)
        for only in ((), ("D",), ("W", "Q"), ("A",), ("D", "W", "M", "Q", "Y", "A")):
            d = s.get_series("BTCUSDT", "1h", ("M",), only)
            K = [k for k in only if k != "A"]
            self.assertEqual((list(d["vwap"]), list(d["sd"])), (K, K), only)
            for k in K:
                self.assertEqual((d["vwap"][k], d["sd"][k], d["cuts"].get(k)), (full["vwap"][k], full["sd"][k], full["cuts"].get(k)), k)
            self.assertEqual((d["avwap"], d["bands"], d["times"]), (full["avwap"] if "A" in only else [], full["bands"], full["times"]))
            self.assertEqual((set(d["at"]), d["at"]), ({"D", "W", "M", "Q", "Y"}, full["at"]))                       # les étoiles, elles, sont toujours là : la légende les montre même pour une VWAP éteinte
        p = self.app.series_page
        a, b, c = p("BTCUSDT", "1h", "", "M", "-"), p("BTCUSDT", "1h", "", "M", "D,x,A"), p("BTCUSDT", "1h", "", "M")
        self.assertEqual(([*a["vwap"]], [*b["vwap"]], [*c["vwap"]]), ([], ["D"], ["D", "W", "M", "Q", "Y"]))
        self.assertEqual(len({a["v"], b["v"], c["v"]}), 3)                                                          # chacune sa version : jamais « rien de neuf » pour une autre sélection
        self.assertLess(len(json.dumps(a)), 0.45 * len(json.dumps(c)))
        self.assertNotIn("same", p("BTCUSDT", "1h", a["v"], "M", "D"))

    def ask(self, path):
        s = socket.create_connection(("127.0.0.1", self.port))
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
        return s

    def wait(self, cond, what):
        end = time.time() + 10
        while not cond():
            self.assertLess(time.time(), end, what)
            time.sleep(0.005)

    def test_nothing_is_computed_for_a_page_that_left(self):
        svc, m = self.app.service, self.app.service.markets["SOLUSDT"]
        self.app.forget_states()
        self.wait(lambda: calme.page.n == 0, "aucune demande")
        for path, name in (("/api/state?symbol=SOLUSDT&tf=4h", "state"), ("/api/vp?symbol=SOLUSDT&tf=4h", "vp_profiles"), ("/api/series?symbol=SOLUSDT&tf=4h&only=D", "vwap_series")):
            self.app.forget_states()
            with mock.patch.object(m, name, wraps=getattr(m, name)) as work:
                with svc.lock:                                                                                      # un autre calcul est en cours : les deux demandes attendent leur tour
                    gone, stay = self.ask(path), self.ask(path)
                    self.wait(lambda: calme.page.n == 2, "deux demandes en attente")
                    time.sleep(0.05)
                    gone.close()
                    time.sleep(0.05)
                stay.settimeout(20)
                head = stay.recv(64)
                self.wait(lambda: calme.page.n == 0 or stay.recv(65536), "réponse lue")
                stay.close()
            self.assertIn(b" 200 ", head, path)
            self.assertEqual(work.call_count, 1, path)                                                              # une seule fois : pour celle qui est restée
        self.wait(lambda: calme.page.n == 0, "le compte des demandes revient à zéro")

    def test_the_count_survives_errors(self):
        for path in ("/api/state?symbol=INCONNU", "/api/nimporte", "/index.html"):
            s = self.ask(path)
            s.settimeout(10)
            self.assertTrue(s.recv(64), path)
            s.close()
        self.wait(lambda: calme.page.n == 0, "le compte des demandes revient à zéro")

    def test_a_pair_is_ready_before_you_click(self):
        """Après la préparation, les gros morceaux du premier affichage (profils, TPO) sont déjà faits, dans les trois unités préparées."""
        svc = service_mod.Service(SimulatedSource(now_ms=NOW), Config(source="simulated", symbols=("SOLUSDT",), data_dir=tempfile.mkdtemp()))
        svc.refresh_all()
        held, real = [], svc.lock

        class Lock:
            def __enter__(self):
                real.acquire()
                held.append(time.perf_counter())

            def __exit__(self, *e):
                real.release()
        svc.lock = Lock()
        svc.warm("SOLUSDT")
        self.assertGreaterEqual(len(held), 8)                                                                       # un morceau à la fois : la page peut passer entre deux
        self.assertEqual(calme.page.n, 0)
        with mock.patch.object(vpx, "build", side_effect=AssertionError("profil refait")), mock.patch.object(tpo, "profile", side_effect=AssertionError("TPO refait")):
            for tf in ("1h", "4h", "1d"):
                st = svc.get_state("SOLUSDT", tf)
                self.assertTrue(st["ready"] and st["levels"], tf)
        self.assertEqual(svc.markets["SOLUSDT"].rank_error, None)
        svc.warm("INCONNU")                                                                                         # paire retirée entre-temps, ou pas encore lue : rien à faire
        svc.markets["SOLUSDT"].ready = False
        n = len(held)
        svc.warm("SOLUSDT")
        self.assertEqual(len(held), n)

    def test_other_pairs_kept_ready_while_a_page_is_open(self):
        t, done = [1000.0], []

        def warm(s):
            done.append(s)
            t[0] += 1
            if s == bad[0]:
                raise ValueError("trou")
        bad = [None]
        svc, app = NS(warm=warm, errors={}), NS()
        pairs, keep = ["BTCUSDT", "SOLUSDT", "PUMPUSDT"], lambda: server.App.keep_ready(app, svc, pairs)
        with mock.patch.object(server.time, "monotonic", lambda: t[0]):
            keep()
            self.assertEqual(done, [])                                                                              # aucune page ouverte : rien
            app.page_at, app.page_sym = t[0], "BTCUSDT"
            keep()
            self.assertEqual(done, ["SOLUSDT", "PUMPUSDT", "BTCUSDT"])                                              # celle que l'on regarde en dernier
            keep()
            self.assertEqual(len(done), 3)
            t[0] += server.READY_S + 5
            app.page_at, bad[0] = t[0], "SOLUSDT"
            keep()
            self.assertEqual((len(done), list(svc.errors)), (6, []))                                                # une paire en panne n'empêche pas les autres
            t[0] += server.READY_S + 5
            pairs[:] = ["SOLUSDT"]
            app.page_at = t[0]
            keep()
            self.assertEqual(svc.errors, {"préparation": "SOLUSDT : ValueError: trou"})
            t[0] += server.SCREEN_S + 5
            keep()
            self.assertEqual(len(done), 7)                                                                          # page fermée depuis dix minutes : plus rien

    def test_wired(self):
        """La vraie boucle du terminal prépare les paires, et la page qui lit un graphique le lui dit."""
        app, seen = self.app, []
        app.state_page("SOLUSDT", "1h")
        self.assertEqual(app.page_sym, "SOLUSDT")
        with mock.patch.object(app.service, "warm", seen.append), mock.patch.object(app.ideas, "cycle", lambda *a: None):
            app._warm_at = {}
            app.alert_cycle(app.service)
        self.assertEqual(seen, ["BTCUSDT", "SOLUSDT"])


if __name__ == "__main__":
    unittest.main()
