"""V70, quatrième partie : la page. Les bougies affichées finissent toujours par être celles de la bourse, l'historique se charge en remontant
dans le temps sans déplacer la vue, et la pastille d'état dit vrai. Le vrai code de la page est exécuté avec Node, sur un graphique inventé."""
from __future__ import annotations
import re
import unittest

from tests.test_v69 import BROWSER, WEB, node, read

# Le morceau de app.js qui reçoit les bougies (pushBars, apply, mergeTail, poll), avec un vrai panneau (panels.js) sur une bibliothèque
# graphique inventée qui garde les bougies reçues, et refuse comme la vraie de modifier une bougie plus ancienne que la dernière.
PAGE = BROWSER + r"""
load('viz.js', 'profil.js', 'panes.js', 'panels.js', 'passe.js');
const Panel = get('Panel'), app = fs.readFileSync(process.argv[1] + '/app.js', 'utf8');
const cut = (a, b) => { const i = app.indexOf(a), j = app.indexOf(b, i); if (i < 0 || j < 0) throw new Error('introuvable : ' + a); return app.slice(i, j); };
const H = 3600, NOW = 1772000000 - 1772000000 % (24 * H), SECS = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '1h': H, '4h': 4 * H, '1d': 24 * H, '1w': 168 * H, '1M': 720 * H};
Object.assign(ctx, {st: {symbol: 'BTCUSDT', tf: '1h', mainOpts: {}, cfg: {tfs: Object.keys(SECS)}, version: 0, lastBar: 0, okBar: 0, key: null, data: null}, live: {bar: null, price: null, t: 0, sym: 'BTCUSDT'},
  liveFresh: () => false, needsSeries: () => false, panels: [], header: () => {}, banner: () => {}, updateBanner: () => {}, esc: s => String(s), hasMod: () => false, Rail: {}, Desk: {renderLegend() {}, renderTabs() {}}, $: () => ctx.label,
  label: {textContent: '', className: ''}, errors: []});
ctx.console = {log: console.log, error: e => ctx.errors.push(String(e && e.message || e))};
const S = ctx.st;
let range = null, views = 0;
const scale = {getVisibleLogicalRange: () => range, setVisibleLogicalRange: r => { range = r; views++; }};
class Series { constructor() { this.data = []; } setData(a) { this.data = a.slice(); } applyOptions() {} options() { return {}; }
  update(b) { const n = this.data.length, l = this.data[n - 1]; if (l && b.time < l.time) throw new Error('Cannot update oldest data'); if (l && l.time === b.time) this.data[n - 1] = b; else this.data.push(b); } }
const P = Object.create(Panel.prototype);
Object.assign(P, {kind: 'main', series: new Series(), chart: {timeScale: () => scale, priceScale: () => ({applyOptions() {}, width: () => 60})}, body: {clientWidth: 1200, dataset: {}}, layers: {}, raw: [], n: 0, lastBar: 0});
P.visible = () => true; P.rebuildLines = () => {}; P.autoPrice = () => {}; P.rightSpace = () => 12;
ctx.panels.push(P);
const toasts = [], asked = [];
ctx.LT = {st: S, serverNow: () => NOW * 1000, TF_SEC: SECS, TF_LABEL: {}, panels: () => ctx.panels, toast: t => toasts.push(t), savePrefs() {}, pxFormat: () => ({}), barEnd: (t, tf) => t + SECS[tf],
  setTf: tf => { S.tf = tf; S.data = null; ctx.newTf = tf; }, api: async u => { asked.push(u); return ctx.serve(u); }};
get('Passe').init(ctx.LT);
vm.runInContext(cut('const going = {}', '// ---------- etat partage'), ctx);                                       // V72 : une seule lecture en route par sujet
vm.runInContext(cut('const liveFresh', '\n') .replace('const liveFresh', 'liveFresh') + '\n' + cut('function pushBars(d) {', '// unité de temps du graphique') + '\nvar timer;'.replace('\nvar timer;', ''), ctx);
const bar = (t, c, x = {}) => [t, c - 1, c + 2, c - 3, c, 10].map((v, i) => x[i] ?? v);
const state = (cs, x = {}) => Object.assign({ready: true, symbol: S.symbol, tf: S.tf, candles: cs, now: NOW * 1000, lastUpdate: NOW, history: {from: cs[0][0], first: cs[0][0]}}, x);
const shown = () => P.series.data.map(b => [b.time, b.open, b.high, b.low, b.close]), want = cs => cs.map(c => c.slice(0, 5));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
"""


class CandlesOnScreenTest(unittest.TestCase):
    def test_a_closed_candle_takes_its_official_values(self):
        """Le flux en direct a dessiné une mèche ou une clôture fausse : à la lecture suivante, la bougie fermée est celle de la bourse."""
        r = node(PAGE + r"""
const T = i => NOW + i * H, cs = [...Array(300)].map((_, i) => bar(T(i), 100 + i % 7));
ctx.apply(state(cs.slice(0, 200)));
out.start = same(shown(), want(cs.slice(0, 200)));
// en direct : la bougie en cours monte trop haut, puis une nouvelle bougie s'ouvre avant que la page ait relu la bourse
const lie = {time: T(199), open: 99, high: 999, low: 50, close: 77};
P.updateBar(lie); P.updateBar({time: T(200), open: 1, high: 2, low: 0.5, close: 1.5}); S.lastBar = T(200);
out.lied = P.series.data[199].high;
ctx.apply(state(cs.slice(0, 201)));
out.fixed = same(shown(), want(cs.slice(0, 201))); out.n = P.n;
// ordinateur en veille : cinq bougies de plus d'un coup, et une bougie d'avant corrigée par la bourse juste après sa clôture
const late = cs.slice(0, 206); late[199] = bar(T(199), 42);
ctx.apply(state(late));
out.after = same(shown(), want(late)); out.n2 = P.n;
// une bougie manquait au milieu : elle est mise à sa place
P.raw.splice(204, 1); P.series.setData(P.raw); P.n = P.raw.length;
ctx.apply(state(cs.slice(0, 199).concat(late.slice(199), [cs[206]])));
out.filled = same(shown(), want(cs.slice(0, 199).concat(late.slice(199), [cs[206]]))); out.n3 = P.n; out.errors = ctx.errors;
""")
        self.assertEqual(r["lied"], 999)
        self.assertEqual((r["start"], r["fixed"], r["after"], r["filled"]), (True, True, True, True))
        self.assertEqual((r["n"], r["n2"], r["n3"], r["errors"]), (201, 206, 207, []))

    def test_live_price_stays_on_the_current_candle(self):
        """Entre deux lectures, la bougie en cours garde les extrêmes vus en direct ; les bougies fermées, jamais."""
        r = node(PAGE + r"""
const T = i => NOW + i * H, cs = [...Array(50)].map((_, i) => bar(T(i), 100));
ctx.apply(state(cs));
Object.assign(ctx.live, {price: 111, t: Date.now(), sym: 'BTCUSDT', bar: {time: T(49), open: 99, high: 111, low: 97, close: 111}});
ctx.apply(state(cs));
out.now = shown()[49]; out.last = [S.lastBarObj.high, S.lastBarObj.close];
ctx.live.bar = {time: T(50), open: 111, high: 112, low: 110, close: 112}; ctx.live.price = 112;
ctx.apply(state(cs.concat([bar(T(50), 108)])));
out.closed = same(shown().slice(0, 50), want(cs)); out.next = shown()[50];
""")
        self.assertEqual((r["now"][2:], r["last"]), ([111, 97, 111], [111, 111]))
        self.assertTrue(r["closed"])
        self.assertEqual(r["next"][2:], [112, 105, 112])

    def test_an_answer_that_comes_too_late(self):
        """On change de paire pendant que l'ancienne se charge : la réponse de l'ancienne est ignorée (elle s'affichait un instant)."""
        r = node(PAGE + r"""
const cs = [...Array(20)].map((_, i) => bar(NOW + i * H, 100));
let answer; ctx.fetch = u => { asked.push(u); return new Promise(ok => { answer = d => ok({headers: {get: () => null}, json: async () => d}); }); };
const tick = () => new Promise(r => setTimeout(r, 5));
(async () => {
  const a = ctx.poll(); S.symbol = 'SOLUSDT'; answer(state(cs, {symbol: 'BTCUSDT'})); await a;
  out.ignored = S.data === null;
  const b = ctx.poll(); answer(state(cs, {v: 7})); await b;
  out.taken = S.data.symbol; out.url = asked[asked.length - 1];
  const c = ctx.poll(); answer({same: true, now: NOW * 1000}); await c;                       // rien de neuf : rien n'est redessiné
  out.v = asked[asked.length - 1]; out.kept = S.data.candles.length;
  const d = ctx.poll(); answer(state(cs.slice(-3).concat([bar(NOW + 20 * H, 105)]), {tail: true, v: 8})); await d;
  out.glued = [S.data.candles.length, P.n];
  const e = ctx.poll(); answer(state([bar(NOW + 90 * H, 105)], {tail: true, v: 9})); await e;   // il manque des bougies : tout est redemandé
  out.again = S.stateKey; out.still = P.n; out.errors = ctx.errors;
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual((r["ignored"], r["taken"]), (True, "SOLUSDT"))
        self.assertNotIn("&v=", r["url"])
        self.assertIn("&v=7", r["v"])
        self.assertEqual((r["kept"], r["glued"], r["again"], r["still"], r["errors"]), (20, [21, 21], None, 21, []))

    def test_glue(self):
        r = node(PAGE + r"""
const a = [1, 2, 3, 4, 5].map(t => [t, t]), g = (x, y) => { const z = ctx.mergeTail(x, y); return z && z.map(c => c.join(':')).join(' '); };
out.r = [g(a, [[4, 9], [5, 9], [6, 9]]), g(a, [[7, 9]]), g(a, [[0, 9]]), g([], a), g(a, []), g(a, [[1, 9]])];
""")
        self.assertEqual(r["r"], ["1:1 2:2 3:3 4:9 5:9 6:9", None, None, None, None, "1:9"])


# Un terminal inventé qui sert ses bougies par pages, depuis le 17 juillet 2010 en jour, comme le vrai (/api/bars).
SERVE = PAGE + r"""
const BORN = Date.UTC(2010, 6, 17) / 1000;
const every = tf => { const u = SECS[tf], a = []; for (let t = Math.ceil(BORN / u) * u; t <= NOW; t += u) a.push(bar(t, 50 + (t / u) % 900)); return a; };
const book = {}; const all = tf => book[tf] || (book[tf] = every(tf));
const first = (tf, n = 1500) => state(all(tf).slice(-n), {tf, history: {from: all(tf)[0][0], first: BORN, src: [[BORN, 'Mt. Gox'], [Date.UTC(2013, 4, 1) / 1000, 'Bitstamp'], [Date.UTC(2019, 8, 8) / 1000, 'Binance perpétuel']]}});
ctx.serve = u => { const q = new URL('http://x' + u).searchParams, tf = q.get('tf'), before = +q.get('before'), n = +q.get('n'), a = all(tf).filter(c => c[0] < before), page = a.slice(-n);
  return {ready: true, candles: page, more: a.length > page.length, from: page.length ? page[0][0] : before}; };
const Pa = get('Passe'), whole = tf => same(shown(), want(all(tf)));
const wait = async ok => { for (let i = 0; i < 400 && !ok(); i++) await new Promise(r => setTimeout(r, 5)); return ok(); };
const done = () => { out.errors = ctx.errors; out.toasts = toasts; out.asked = asked.length; console.log(JSON.stringify(out)); process.exit(0); };
"""


class SameEverywhereTest(unittest.TestCase):
    """Une VWAP n'a pas d'oblique entre deux jours, et « sur 24 heures » donne le même chiffre dans toute la page."""

    def test_a_line_is_cut_where_it_starts_again(self):
        r = node(PAGE + r"""
vm.runInContext(cut('function change24(sym) {', 'function onTick(price'), ctx);
const T = [1, 2, 3, 4, 5, 6, 7, 8];
out.plain = ctx.linePts(T, [5, 6, 7, 8, 9, 10, 11, 12]);
out.cut = ctx.linePts(T, [5, 6, 7, 1, 2, 3, 9, 9], [3, 6]).map(p => [p.value, p.color || '']);
out.hole = ctx.linePts(T, [5, 6, null, null, 2, 3, 4, null], [3, 7]).map(p => [p.value ?? null, p.color || '']);
out.none = ctx.linePts(T, undefined, [2]);
""")
        self.assertEqual(r["plain"], [{"time": i, "value": i + 4} for i in range(1, 9)])
        clear = "rgba(0,0,0,0)"
        self.assertEqual([x[1] for x in r["cut"]], ["", "", clear, "", "", clear, "", ""])                    # le trait qui part de la dernière valeur d'avant
        self.assertEqual([x[1] for x in r["hole"]], ["", clear, "", "", "", "", "", ""])                      # valeur manquante au milieu ; rien après la fin
        self.assertEqual(r["none"], [{"time": i} for i in range(1, 9)])

    def test_the_24_hour_change_follows_the_live_price(self):
        r = node(PAGE + r"""
vm.runInContext(cut('function change24(sym) {', 'function onTick(price'), ctx);
ctx.livePrice = d => d.live;
S.ov = {symbols: [{symbol: 'BTCUSDT', price: 110, change24: 10, lo24: 95, hi24: 112}, {symbol: 'SOLUSDT', price: 63, change24: -4.5}, {symbol: 'PUMPUSDT', ready: false}]};
S.data = {symbol: 'BTCUSDT', live: 120};
out.live = ctx.change24('BTCUSDT'); out.other = ctx.change24('SOLUSDT'); out.none = [ctx.change24('PUMPUSDT'), ctx.change24('ETHUSDT')];
S.data = {symbol: 'SOLUSDT', live: 64}; out.old = ctx.change24('BTCUSDT');
""")
        self.assertAlmostEqual(r["live"], 20.0, places=9)                                                     # 120 face à 100, il y a 24 heures
        self.assertAlmostEqual(r["other"], -4.5, places=9)
        self.assertEqual(r["none"], [None, None])
        self.assertAlmostEqual(r["old"], 10.0, places=9)                                                      # la page affiche encore l'autre paire
        for f, n in (("desk.js", 2), ("mtf.js", 1), ("rail.js", 1), ("qtab.js", 2)):
            self.assertEqual((read(f).count("LT.change24("), len(re.findall(r"\.change24\b(?!\()", read(f)))), (n, 0), f)     # une seule façon de le calculer


    def test_the_quant_page_measures_the_same_24_hours(self):
        """Page Quant : prix et positions ouvertes sur 24 heures pile, comme la barre du haut et le panneau Marché."""
        r = node(BROWSER + r"""
load('viz.js', 'qtab.js'); const Q = get('QUANTV')._;
const n = 400, T = [...Array(n)].map((_, i) => 1772000100 + i * 900), S = {ready: true, times: T, close: T.map((_, i) => 100 + i), deltaUsd: T.map(() => 1), spotOk: false, oi: T.map((_, i) => [0, 0, 0, 1000 + i]), funding: []};
const LT = {st: {symbol: 'BTCUSDT'}, fmtP: String, change24: () => 6.28}, lever = {oi: {usd: 5e9, rank30: 88, chg24h: 0.0123, chg7d: -0.02}};
const say = (win, lev, c24) => { LT.change24 = () => c24; Q.set({LT, win, q: {symbol: 'BTCUSDT', _sym: 'BTCUSDT', lever: lev}, ind: {'BTCUSDT|15m': S, 'BTCUSDT|1h': S}});
  return [Q.flowCard(), Q.oiCard()].map(h => [...h.matchAll(/[+−-]\d+(?:,\d+)?\s?%/g)].map(m => m[0].replace(/\s/g, ' '))[0]); };
out.day = say('d', lever, 6.28); out.week = say('w', lever, 6.28); out.none = say('d', {}, null);
const M = get('QUANTV'), badge = {}, box = {addEventListener() {}, querySelector: s => s === '[data-c24]' ? badge : el}; LT.api = LT.once = () => new Promise(() => {}); LT.quiet = () => false;      // la page est ouverte, les prix arrivent
M.init(LT, box); M.show(); LT.change24 = () => -6.87; M.prices(); out.badge = [badge.textContent.replace(/\s/g, ' '), badge.className]; LT.change24 = () => null; M.prices(); out.kept = badge.textContent.replace(/\s/g, ' ');
""")
        self.assertEqual(r["day"], ["+6,3 %", "+1,2 %"])                                                      # donnés par le terminal
        self.assertEqual(r["week"], ["+%s %%" % format((499 / 331 - 1) * 100, ".1f").replace(".", ","), "−2,0 %"])         # prix : depuis la clôture d'avant la période
        self.assertEqual(r["none"], [None, "+%s %%" % format((1399 / 1303 - 1) * 100, ".1f").replace(".", ",")])      # prix pas encore reçu : rien, plutôt qu'une autre mesure
        self.assertEqual((r["badge"], r["kept"]), (["−6,9 %", "tg dn"], "−6,9 %"))                           # suit la barre du haut sans attendre 30 secondes
        self.assertIn("QUANTV.prices()", read("app.js"))

    def test_not_measured_is_not_unexplained(self):
        """« Qui fait bouger le prix ? », première minute après un démarrage : la mesure est en cours, on ne conclut pas que les achats n'expliquent rien."""
        r = node(BROWSER + r"""
load('viz.js', 'qtab.js'); const Q = get('QUANTV')._, LT = {st: {symbol: 'BTCUSDT'}, fmtP: String};
const say = lead => { Q.set({LT, q: {symbol: 'BTCUSDT', _sym: 'BTCUSDT', drivers: {windows: {'15m': {lead, move: 0.01, read: {driver: 'none', dir: 1}}}}}}); return [...Q.moversCard().matchAll(/<i>([^<]*)<\/i><\/div>/g)].map(m => m[1]); };
out.none = say(null); out.weak = say({spot: 0.5, perp: 0.5, r2: 0.02}); out.good = say({spot: 0.3, perp: 0.7, r2: 0.5});
""")
        wait = "mesure en cours"                                                              # les deux autres périodes ne sont pas encore mesurées
        self.assertEqual(r["none"], [wait] * 3)
        self.assertEqual(r["weak"], ["les achats et ventes n'expliquent pas le prix", wait, wait])
        self.assertEqual(r["good"], [wait, wait])                                             # 15 minutes : la barre des parts


class PastTest(unittest.TestCase):
    """Remonter dans le temps (passe.js) : les bougies plus anciennes arrivent par pages et se collent devant."""

    def test_scrolling_left_loads_what_is_older(self):
        r = node(SERVE + r"""
(async () => {
  S.tf = '1d'; ctx.apply(first('1d'));
  out.n0 = P.n; Pa.onRange({from: 800, to: 1400}); await new Promise(r => setTimeout(r, 20)); out.quiet = asked.length;       // loin du bord gauche : rien n'est demandé
  range = {from: 5, to: 400};
  Pa.onRange(range); await wait(() => !Pa.state.more);
  out.whole = whole('1d'); out.n = P.n; out.all = all('1d').length; out.first = P.series.data[0].time === all('1d')[0][0]; out.view = same(range, {from: 5, to: 400});
  // la lecture suivante du terminal (les 1 500 dernières) garde ce qui est déjà chargé devant
  const more = all('1d').slice(-1500).concat([bar(NOW + 24 * H, 123)]);
  ctx.apply(state(more, {tf: '1d', history: {from: all('1d')[0][0], first: BORN}}));
  out.kept = P.n === all('1d').length + 1 && S.data.candles.length === P.n; out.end = P.series.data[P.n - 1].close;
  const k = asked.length; Pa.onRange({from: 0, to: 300}); await new Promise(r => setTimeout(r, 20)); out.stop = asked.length === k;       // tout est là : plus rien à demander
  done();
})();
""")
        self.assertEqual((r["n0"], r["quiet"], r["whole"], r["first"], r["view"]), (1500, 0, True, True, True))
        self.assertEqual(r["n"], r["all"])
        self.assertGreater(r["n"], 5_600)
        self.assertEqual((r["kept"], r["end"], r["stop"], r["errors"]), (True, 123, True, []))

    def test_a_long_sleep_starts_again(self):
        """Ordinateur en veille plus longtemps que ce que le terminal renvoie : pas de trou dans le graphique, il repart proprement."""
        r = node(SERVE + r"""
S.tf = '1h'; const a = all('1h');
ctx.apply(state(a.slice(-4000, -2500), {tf: '1h'})); out.before = P.n;
ctx.apply(state(a.slice(-1500), {tf: '1h'}));
out.n = P.n; out.clean = same(shown(), want(a.slice(-1500)));
""")
        self.assertEqual((r["before"], r["n"], r["clean"]), (1500, 1500, True))

    def test_periods_and_dates(self):
        r = node(SERVE + r"""
(async () => {
  const day = t => new Date(t * 1000).toISOString().slice(0, 10), arrive = async tf => { if (S.data === null) { ctx.apply(first(S.tf)); await Pa.settle(); } await wait(() => !Pa.goal()); };
  const seen = () => { const d = P.series.data, i = Math.max(0, Math.round(range.from)), j = Math.min(d.length - 1, Math.round(range.to)); return [S.tf, day(d[i].time), day(d[Math.round((range.from + range.to) / 2)]?.time ?? NOW), day(d[j].time)]; };
  S.tf = '1h'; ctx.apply(first('1h'));
  Pa.period(0); await arrive(); out.all = seen(); out.log = [Pa.isLog('1w'), Pa.isLog('1h')];
  Pa.period(365); await arrive(); out.year = seen();
  Pa.date('2013-11-30'); await arrive(); out.date = seen(); out.src = Pa.source(Date.UTC(2013, 10, 30) / 1000);
  Pa.date('2009-01-01'); await arrive(); out.early = seen();
  Pa.date('2090-01-01'); out.never = Pa.goal();
  // unité de temps changée en regardant 2013 : la même date reste au milieu
  S.tf = '1d'; ctx.apply(first('1d')); await Pa.settle(); Pa.date('2017-12-17'); await arrive(); out.d1 = seen();
  Pa.keep('4h'); S.tf = '4h'; S.data = null; await arrive(); out.h4 = seen();
  out.seams = Pa.seams().map(x => x.slice(1).join(' puis '));
  done();
})();
""", timeout=90)
        self.assertEqual((r["all"][0], r["all"][1][:7]), ("1w", "2010-07"))
        self.assertEqual(r["log"], [True, False])                                              # toute la vie du bitcoin : échelle logarithmique
        self.assertEqual(r["year"][0], "1d")
        self.assertEqual(r["date"][2][:7], "2013-11")
        self.assertEqual(r["src"], "Bitstamp")
        self.assertEqual(r["early"][1][:7], "2010-07")
        self.assertIsNone(r["never"])
        self.assertEqual((r["d1"][0], r["d1"][2]), ("1d", "2017-12-17"))
        self.assertEqual((r["h4"][0], r["h4"][2]), ("4h", "2017-12-17"))
        self.assertEqual(r["seams"], ["Mt. Gox puis Bitstamp", "Bitstamp puis Binance"])
        self.assertTrue(any("première bougie le 17 juillet 2010" in t for t in r["toasts"]), r["toasts"])
        self.assertTrue(any("pas encore arrivée" in t for t in r["toasts"]))
        self.assertEqual(r["errors"], [])

    def test_a_failure_is_said_and_tried_again_later(self):
        r = node(SERVE + r"""
(async () => {
  S.tf = '1d'; ctx.apply(first('1d')); const ok = ctx.serve;
  ctx.serve = () => { throw new Error('site en panne'); };
  range = {from: 0, to: 200}; out.a = await Pa.load(); out.err = Pa.state.err; Pa.onRange(range); await new Promise(r => setTimeout(r, 20)); out.once = asked.length;     // pas de nouvelle demande tout de suite
  ctx.serve = ok; Pa.state.wait = 0; Pa.onRange(range); await wait(() => !Pa.state.more); out.whole = whole('1d'); out.clear = Pa.state.err;
  // paire changée pendant la lecture : la page reçue n'est pas collée à l'autre
  S.tf = '4h'; S.symbol = 'SOLUSDT'; ctx.apply(first('4h')); const n = P.n; let go; ctx.serve = u => new Promise(r => { go = () => r(ok(u)); });
  const p = Pa.load(); S.symbol = 'PUMPUSDT'; ctx.apply(state(all('4h').slice(-100), {tf: '4h', symbol: 'PUMPUSDT'})); go(); out.mixed = [await p, P.n];
  done();
})();
""")
        self.assertEqual((r["a"], r["err"], r["once"]), (False, "site en panne", 1))
        self.assertEqual((r["whole"], r["clear"], r["mixed"], r["errors"]), (True, "", [False, 100], []))

    def test_a_late_page_never_leaves_a_hole(self):
        """V72 : BTC remonté de deux pages, la troisième en route, SOL puis de nouveau BTC : la réponse tardive était collée devant, avec un trou jamais comblé."""
        r = node(SERVE + r"""
(async () => {
  const ok = ctx.serve, held = [], holes = () => S.data.candles.filter((c, i, a) => i && c[0] - a[i - 1][0] !== H).length, breath = () => new Promise(r => setTimeout(r, 10));
  const away = () => { S.symbol = 'SOLUSDT'; ctx.apply(state(all('1h').slice(-300), {tf: '1h', symbol: 'SOLUSDT', history: {from: all('1h')[0][0], first: BORN}})); }, back = () => { S.symbol = 'BTCUSDT'; ctx.apply(first('1h')); };
  S.tf = '1h'; ctx.apply(first('1h')); await Pa.load(); await Pa.load(); out.deep = [P.n, holes()];
  ctx.serve = u => new Promise((yes, no) => held.push({u, yes: () => yes(ok(u)), no: () => no(new Error('coupure'))}));
  range = {from: 1200, to: 1500}; let p = Pa.load(); away(); back(); held.shift().yes(); out.late = [await p, P.n, holes(), Pa.state.busy];
  out.quiet = held.length;                                                      // vue loin du bord gauche : rien d'autre n'est demandé
  p = Pa.load(); held.shift().yes(); out.next = [await p, P.n, holes()];        // la suite se charge normalement
  // la panne d'un graphique quitté ne bloque pas celui qui est affiché, et s'il est déjà au bord gauche sa page est demandée tout de suite
  p = Pa.load(); away(); range = {from: 0, to: 200}; held.shift().no(); out.left = [await p, Pa.state.err, Pa.state.wait]; await breath();
  out.edge = held.map(q => new URL('http://x' + q.u).searchParams).map(q => [q.get('symbol'), +q.get('before') === S.data.candles[0][0]]);
  ctx.serve = ok; range = {from: 1200, to: 1500}; held.shift().yes(); await breath(); out.sol = [P.n > 300, holes()];
  done();
})();
""")
        self.assertEqual(r["deep"], [4500, 0])
        self.assertEqual((r["late"], r["quiet"]), ([False, 1500, 0, False], 0))
        self.assertEqual(r["next"], [True, 3000, 0])
        self.assertEqual((r["left"], r["edge"]), ([False, "", 0], [["SOLUSDT", True]]))
        self.assertEqual((r["sol"], r["errors"]), ([True, 0], []))

    def test_memory_of_the_browser_is_bounded(self):
        r = node(SERVE + r"""
(async () => {
  S.tf = '1h'; ctx.apply(first('1h'));
  range = {from: 0, to: 100000}; Pa.onRange(range); await wait(() => Pa.state.all.length >= Pa.CAP && !Pa.state.busy);
  Pa.onRange({from: 0, to: 300}); Pa.onRange({from: 0, to: 300});
  out.n = P.n; out.cap = Pa.CAP; out.tf = Pa.go(BORN, 0, '1h'); done();
})();
""", timeout=90)
        self.assertGreaterEqual(r["n"], r["cap"])
        self.assertLess(r["n"], r["cap"] + 200)
        self.assertEqual(sum("unité de temps plus grande" in t for t in r["toasts"]), 1)            # dit une fois, pas à chaque mouvement
        self.assertEqual(r["tf"], "4h")                                                             # 2010 en bougies d'une heure : trop long, 4 heures


class StatusTest(unittest.TestCase):
    CHECK = r"""
load('viz.js', 'controle.js');
const C = get('Controle'), nodes = {}, S = {symbol: 'BTCUSDT'};
const el2 = id => nodes[id] || (nodes[id] = {id, hidden: false, innerHTML: '', textContent: '', className: '', title: '', addEventListener() {}, classList: {contains(c) { return (' ' + this.of.className + ' ').includes(' ' + c + ' '); }}});
const E = id => { const e = el2(id); e.classList.of = e; return e; };
ctx.document = {getElementById: E, hidden: false}; ctx.setTimeout = () => 0;
let now = 1772000000000, reply;
C.init({st: S, serverNow: () => now, api: async u => { out.url = u; if (reply instanceof Error) throw reply; return reply; }});
const rowOf = (name, state, x) => Object.assign({id: name, name, state, age: 12, why: null, note: null, text: null, error: null}, x);
const good = {symbol: 'BTCUSDT', t: now, state: 'ok', text: 'Données à jour et justes', issues: [], others: [], sources: 2, checks: 1,
  groups: [{id: 'px', name: 'Prix', state: 'ok', ok: 1, of: 1, rows: [rowOf('Bougies', 'ok')]}], checkList: [{id: 'a', name: 'Compte', ok: true, text: 'aucun écart'}, {id: 'b', name: 'Autre', ok: null, text: 'pas encore'}]};
const text = () => E('ckBox').innerHTML.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
"""

    def test_the_menu(self):
        r = node(self.CHECK + r"""
(async () => {
  reply = good; await C.poll(); out.good = text(); out.state = C.state();
  reply = Object.assign({}, good, {state: 'warn', text: '2 points à surveiller', issues: [{id: 'x', name: 'Funding <b>', text: 'dernière donnée il y a 7 min', why: 'le site ne répond pas', group: 'flow'}, {id: 'y', name: 'Compte', text: 'écart de 3 %', why: null, group: 'check'}],
    others: [{symbol: 'SOLUSDT', state: 'bad', text: 'Bougies : arrêtées'}], groups: [{id: 'flow', name: 'Flux', state: 'late', ok: 0, of: 1, rows: [rowOf('Funding', 'late', {age: 420, why: 'le site ne répond pas', error: 'URLError "x"'}), rowOf('Quant', 'off', {age: null, note: 'en veille'})]}],
    checkList: [{id: 'a', name: 'Compte', ok: false, text: 'écart de 3 %'}]});
  await C.poll(); out.warn = text(); out.raw = E('ckBox').innerHTML; out.why = C.state().why;
  now += 200000; out.old = C.state(); now -= 200000;                                             // contrôle vieux de plus de 3 minutes : il ne compte plus
  S.symbol = 'SOLUSDT'; out.other = C.state(); C.onSymbol(); out.wait = text(); S.symbol = 'BTCUSDT';
  reply = new Error('terminal injoignable'); await C.poll(); out.err = text(); out.none = C.state();
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual(r["url"], "/api/checkup?symbol=BTCUSDT")
        self.assertIn("Données à jour et justes", r["good"])
        self.assertIn("2 sources suivies, 1 recoupement", r["good"])
        self.assertIn("Chiffres recoupés 1 sur 1", r["good"])                                    # celui qui n'a pas encore pu être fait ne compte pas
        self.assertEqual(r["state"]["state"], "ok")
        for t in ("2 points à surveiller", "dernière donnée il y a 7 min", "le site ne répond pas", "SOL : Bougies : arrêtées", "0 sur 1", "en veille"):
            self.assertIn(t, r["warn"])
        self.assertNotIn("Funding <b>", r["raw"])                                                 # un texte venu d'ailleurs n'est jamais lu comme du code
        self.assertIn('title="URLError &quot;x&quot;"', r["raw"])
        self.assertIn("Funding <b> : dernière donnée", r["why"])
        self.assertEqual((r["old"], r["other"], r["none"]), (None, None, None))
        self.assertIn("lecture en cours", r["wait"])
        self.assertIn("terminal injoignable", r["err"])

    def test_the_dot_tells_the_truth(self):
        """Depuis la V28, la pastille était toujours rouge : « bad » était trouvé dans « badge »."""
        r = node(self.CHECK + r"""
const app = fs.readFileSync(process.argv[1] + '/app.js', 'utf8'), i = app.indexOf('function headStatus() {'), j = app.indexOf("$('#hStatus').onclick", i);
Object.assign(ctx, {$: s => E(s.slice(1)), st: {cfg: {source: 'binance', wsBase: 'wss://x'}}}); ctx.Controle = null;
vm.runInContext(app.slice(i, j), ctx);
const see = (tg, lv, status, ck, src) => {
  Object.assign(E('tgBadge'), {className: 'badge ' + tg, textContent: tg === 'bad' ? 'En erreur' : 'Actif'}); Object.assign(E('liveBadge'), {className: 'badge ' + lv, textContent: lv === 'ok' ? '● TEMPS RÉEL' : '● PRIX ~1 s', hidden: false});
  Object.assign(E('status'), {className: status, textContent: status === 'bad' ? 'erreur' : 'à jour, il y a 2 s'}); ctx.st.cfg.source = src || 'binance'; ctx.Controle = ck ? {state: () => ck} : null;
  ctx.headStatus(); return [E('hStatusTxt').textContent, E('hDot').className];
};
const ck = (state, text) => ({state, text, why: 'Bougies : arrêtées'});
out.r = {ok: see('ok', 'ok', 'muted'), sans: see('', 'ok', 'muted'), lent: see('ok', 'warn', 'muted'), tg: see('bad', 'ok', 'muted'), sim: see('ok', 'ok', 'muted', null, 'simulated'),
  juste: see('ok', 'ok', 'muted', ck('ok', 'Données à jour et justes')), warn: see('ok', 'ok', 'muted', ck('warn', '1 point à surveiller')), info: see('ok', 'ok', 'muted', ck('info', 'À jour, sauf 1')), stop: see('ok', 'ok', 'muted', ck('bad', 'Prix arrêtés'))};
out.tip = E('hStatus').title;
""")["r"]
        self.assertEqual({k: v[1] for k, v in r.items()}, {"ok": "ok", "sans": "ok", "lent": "warn", "tg": "bad", "sim": "warn", "juste": "ok", "warn": "warn", "info": "ok", "stop": "bad"})
        self.assertEqual((r["ok"][0], r["stop"][0], r["tg"][0]), ("En direct", "Prix arrêtés", "Telegram en erreur"))


class PageFilesTest(unittest.TestCase):
    def test_everything_is_in_place(self):
        html, app = read("index.html"), read("app.js")
        scripts = re.findall(r'<script src="([^"]+)"', html)
        for f in ("passe.js", "controle.js"):
            self.assertIn(f, scripts)
            self.assertLess(scripts.index(f), scripts.index("app.js"))
            self.assertRegex(read(f), r"(?m)^var \w+ = \(\(\) => \{")                             # rechargeable si le fichier n'est pas arrivé
        i = html.index('id="hStatusPop"')
        self.assertLess(i, html.index('id="ckBox"'))
        self.assertLess(html.index('id="ckBox"'), html.index('id="srcBadge"'))
        self.assertIn('id="perBtn"', html)
        choices = re.search(r"const VP_CHOICES = \[(.*?)\];", app).group(1)
        self.assertIn("[7, 30, 90, 180, 365, 730, 1460, 2920]", choices)                          # profils de 2, 4 et 8 ans
        self.assertIn("2010-07-17", choices)                                                      # et toute la vie du bitcoin
        self.assertTrue((WEB / "passe.js").stat().st_size < 20_000)


if __name__ == "__main__":
    unittest.main()
