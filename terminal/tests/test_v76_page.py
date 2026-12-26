"""V76 : la page « Mes trades » comme la voit la personne : coller l'adresse, lire le récap, ouvrir un trade, changer de période, ne plus suivre.
Les données viennent des vrais calculs (engine/bilan.py) sur un compte inventé : la page et les calculs ne peuvent pas se séparer sans que ce test le dise."""
from __future__ import annotations

import json
import unittest

from engine import bilan as b
from engine import compte as cp
from ingest import compte as ic
from tests import fakecompte as fc
from tests.page_dom import DOM
from tests.test_v69 import PAGE, node
from tests.test_v72_page import WORDS

NOW = 1_780_000_000_000 // fc.DAY * fc.DAY + 15 * fc.HOUR


def sample() -> dict:
    """Ce que le terminal envoie pour un compte inventé, avec une position ouverte et le trajet mesuré de chaque trade."""
    m = fc.Market(NOW, days=200)
    a = fc.habits(m)
    a.trade("HYPE", 1, NOW - 30 * fc.HOUR, None, 1500)
    T = cp.build([ic.fill(f, fc.ME) for f in fc.group(sorted(a.fills, key=lambda f: (f["time"], f["tid"])))], {c: [(x["time"], float(x["delta"]["usdc"])) for x in a.funding if x["delta"]["coin"] == c] for c in m.p})
    P = {}
    for t in T:
        if t.t1:
            w = cp.window(t.t0, t.t1, NOW)
            if w:
                R = [(x["t"], float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"])) for x in m.bars(t.coin, *w)]
                P[t.id] = cp.path(t, R, dict(cp.STEPS)[w[0]], t.t1, NOW)
    q, e = a.pos["HYPE"]
    px = m.px("HYPE", NOW)
    o = {"HYPE": {"coin": "HYPE", "q": q, "entry": e, "mark": px, "liq": e * 0.82, "lev": 5, "pnl": q * (px - e), "funding": -1.2}}
    page = b.page(T, NOW, P, {}, 0, o, {})
    return {"ready": True, "address": fc.ME, "rev": 3, "fatal": None, "status": {"stage": "ok", "left": 0, "fills": 400, "error": None, "note": None}, "subs": [], "check": {"theirs": 12.0, "ours": 12.4, "gap": 0.0}, "spot": None, **page}


class TradesPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(json.dumps(sample()))
        cls.r = node(PAGE + WORDS + DOM + "const D = " + json.dumps(cls.d) + r""";
ctx.AbortController = AbortController; load('viz.js', 'trades.js'); const T = get('Trades'), P = T._, asked = [], sent = []; let answer = D, post = {ok: true, address: D.address}, fail = null;
const LT = LTF({st: {symbol: 'BTCUSDT'}, api: (u, body) => { if (body) { sent.push(body); return fail ? Promise.reject(new Error(fail)) : Promise.resolve(post); } asked.push(u);
  if (u.includes('/wait')) return new Promise(() => {}); if (u.includes('/trade?')) return fail ? Promise.reject(new Error(fail)) : Promise.resolve(chart(u)); return Promise.resolve(answer); }});
const chart = u => { const t = D.trades.find(x => u.endsWith(encodeURIComponent(x.id))), n = 40, h = 36e5; return {id: t.id, step: h, from: t.t0, to: t.t1, entry: t.entry, exit: t.exit, stop: t.entry * 0.95, ins: [[t.t0, t.entry]], outs: [[t.t1, t.exit]], bars: Array.from({length: n}, (_, i) => [t.t0 - 5 * h + i * h, t.entry, t.entry * 1.02, t.entry * 0.98, t.entry])}; };
const see = k => txt(app.querySelector(`[data-part="${k}"]`)) || '', html = k => app.querySelector(`[data-part="${k}"]`).innerHTML;
(async () => {
  // rien n'est suivi : juste un champ à remplir
  answer = {ready: false, address: '', rev: 0}; T.init(LT, app); T.show(); await wait(); out.first = see('ask'); out.others = ['state', 'sum', 'open', 'advice', 'where', 'list'].map(see).join('');
  // une clé privée est refusée par le terminal : la phrase s'affiche, la clé ne reste pas à l'écran
  const key = '0x' + '5c'.repeat(32); post = {ok: false, detail: 'C\'est une clé privée'}; app.querySelector('#mtAddr').value = key; app.querySelector('#mtForm').fire('submit'); await wait(); await wait();
  out.key = see('ask'); out.keyLeft = app.querySelector('#mtAddr').value + app.innerHTML.includes('5c5c5c'); out.bad = [sent.length, sent[0].address === key];
  app.querySelector('#mtAddr').value = '0x1234'; app.querySelector('#mtForm').fire('submit'); await wait(); await wait(); out.typo = app.querySelector('#mtAddr').value;
  // la bonne adresse : le récap arrive
  post = {ok: true, address: D.address}; answer = D; app.querySelector('#mtAddr').value = D.address; app.querySelector('#mtForm').fire('submit'); await wait(); await wait(); await wait();
  out.form = see('ask'); for (const k of ['head', 'state', 'sum', 'open', 'advice', 'where', 'list', 'foot']) out[k] = see(k);
  out.wrong = [...'x'].map(() => bad(app.querySelectorAll('[data-part]').map(e => e.innerHTML).join('')))[0]; out.rows = app.querySelectorAll('.mtr').length; out.head = see('head'); out.title = app.querySelector('[data-edit]').at.title;
  // une saisie en cours n'est pas effacée quand le terminal a du nouveau
  tap('[data-edit]'); app.querySelector('#mtAddr').value = '0xab'; P.render(); out.typing = app.querySelector('#mtAddr').value; out.hidden = see('sum'); tap('[data-cancel]'); out.back = see('sum').length > 50 && see('ask') === '';
  // ouvrir un trade : une seule lecture, le trajet, puis refermer
  const id = app.querySelectorAll('[data-row]')[0].dataset.row, n = asked.length; tap('[data-row]'); out.loading = see('list').includes('Lecture du trajet du prix'); await wait(); await wait();
  out.detail = see('list').slice(0, 900); out.svg = html('list').includes('<svg'); out.badDetail = bad(html('list')); tap('[data-row]'); out.closed = !app.querySelector('.idd'); tap('[data-row]'); await wait(); out.once = asked.slice(n).filter(u => u.includes('/trade?')).length; tap('[data-row]');
  fail = 'panne'; const two = app.querySelectorAll('[data-row]')[1]; two.click(); await wait(); await wait(); out.ko = see('list').includes('Trajet indisponible') && see('list').includes('panne'); app.querySelectorAll('[data-row]')[1].click(); fail = null; app.querySelectorAll('[data-row]')[1].click(); await wait(); await wait(); out.retry = !see('list').includes('Trajet indisponible') && !!app.querySelector('.idd'); app.querySelectorAll('[data-row]')[1].click();
  // filtres
  tap('[data-res="loss"]'); out.loss = app.querySelectorAll('.mtv b').every(e => e.className === 'dn'); tap('[data-res="win"]'); out.win = app.querySelectorAll('.mtv b').every(e => e.className !== 'dn'); tap('[data-res="all"]');
  tap('[data-more]'); out.more = app.querySelectorAll('.mtr').length; tap('[data-per="90"]'); await wait(); out.per = asked.filter(u => !u.includes('wait')).pop(); out.kept = store['lt.tradesPeriod'];
  const S = app.querySelector('#mtCoin'); S.value = 'BTC'; S.fire('change'); await wait(); out.coin = asked.filter(u => !u.includes('wait')).pop(); out.noCoinCard = !see('where').includes('Par crypto');
  S.value = ''; app.querySelector('#mtCoin').value = ''; app.querySelector('#mtCoin').fire('change'); await wait();
  // états
  const with_ = o => { P.set({...D, ...o}); P.render(); };
  with_({status: {stage: 'past', left: 0, fills: 2000, error: 'Hyperliquid : trop de demandes', note: 'Cette adresse est un sous-compte.'}, check: null, subs: [['0x' + '77'.repeat(20), 'test']]}); out.busy = see('state');
  tap('[data-follow]'); await wait(); await wait(); out.sub = sent[sent.length - 1].address;
  with_({status: {stage: 'paths', left: 7, fills: 2000, error: null, note: null}}); out.paths = see('state');
  with_({fatal: 'Cette adresse n\'a jamais rien fait sur Hyperliquid.'}); out.fatal = see('state') + '|' + see('sum');
  with_({check: {theirs: -100, ours: -140, gap: 28.6}}); out.gap = see('sum').includes('Écart avec Hyperliquid'); with_({check: {theirs: -100, ours: -103, gap: 2.9}}); out.near = see('sum').includes('Total vérifié à 3 % près'); out.exact = out.sum.includes('Total vérifié avec Hyperliquid');
  with_({spot: {n: 1, net: 49.8}}); out.spot = see('foot');
  const zero = {n: 0, w: 0, net: 0, rate: null, dd: 0, avgW: null, avgL: null, fees: 0, funding: 0}, none = {sum: zero, curve: [], byMonth: [], byCoin: [], bySide: [], byHeld: [], byEnd: [], byIdea: [], trades: [], open: [], coins: [], advice: {few: true, need: 20, list: [], facts: []}};
  with_({...none, all: 0}); out.empty = see('sum') + '|' + see('advice') + see('list'); with_({...none, all: 4}); out.noneHere = see('sum'); with_({...none, all: 0, status: {stage: 'first', left: 0, fills: 0}}); out.reading = see('state') + see('sum');
  with_({sum: {...D.sum, n: 3}, advice: {few: true, need: 20, list: [], facts: []}}); out.few = see('advice'); with_({advice: {few: false, need: 20, list: [], facts: []}}); out.noAdvice = see('advice');
  with_({trades: [{...D.trades[0], name: '<img src=x>', txt: '<script>', tip: ''}], coins: [['<b>', '<b>', 1], ['ETH', 'ETH', 2]]}); out.safe = !/<script>|<img|<b><b>/.test(html('list') + html('head'));
  // ne plus suivre : deux clics, pas un
  P.set(D); P.render(true); tap('[data-edit]'); const s = sent.length; tap('[data-forget]'); await wait(); out.sure = [txt(app.querySelector('[data-forget]')), sent.length - s]; answer = {ready: false, address: '', rev: 9}; tap('[data-forget]'); await wait(); await wait(); await wait(); out.forget = [sent[sent.length - 1], see('ask').includes('Colle ton adresse'), see('sum') + see('list')];
  T.hide(); console.log(JSON.stringify(out)); process.exit(0);
})().catch(e => { console.error(e.stack); process.exit(1); });
""")

    def test_only_an_address_is_asked(self):
        r = self.r
        self.assertIn("Colle ton adresse Hyperliquid", r["first"])
        self.assertIn("Jamais de clé privée ni de phrase secrète", r["first"])
        self.assertEqual(r["others"], "")

    def test_a_private_key_does_not_stay_on_screen(self):
        r = self.r
        self.assertIn("C'est une clé privée", r["key"])
        self.assertEqual(r["keyLeft"], "false")
        self.assertEqual(r["bad"], [1, True])
        self.assertEqual(r["typo"], "0x1234")                             # une faute de frappe se corrige, elle

    def test_the_recap(self):
        r, d = self.r, self.d
        self.assertEqual((r["form"], r["state"], r["wrong"]), ("", "", ""))
        s = d["sum"]
        self.assertIn(f"{s['w']} sur {s['n']}", r["sum"])
        self.assertIn("Total vérifié avec Hyperliquid", r["sum"])
        self.assertIn("pour être à l'équilibre", r["sum"])
        self.assertIn("Mois par mois", r["where"])
        for x in d["byCoin"] + d["byHeld"] + d["bySide"]:
            self.assertIn(x["label"], r["where"])
        self.assertEqual(r["rows"], 15)
        self.assertIn(d["trades"][0]["txt"].replace("\u00a0", " "), r["list"])
        self.assertIn("HYPE", r["open"])
        self.assertIn("Aucun stop posé.", r["open"])
        self.assertIn("0x", r["head"])
        self.assertEqual(r["title"], fc.ME)

    def test_the_advice_shows_the_two_results(self):
        a, txt = self.d["advice"], self.r["advice"]
        self.assertFalse(a["few"])
        self.assertTrue(a["list"] or a["facts"])
        for x in a["list"]:
            self.assertIn(x["title"].replace("\u00a0", " "), txt)
            self.assertIn(x["do"].replace("\u00a0", " "), txt)
        for x in a["facts"]:
            self.assertIn(x["txt"].replace("\u00a0", " "), txt)

    def test_typing_is_never_erased(self):
        self.assertEqual((self.r["typing"], self.r["hidden"], self.r["back"]), ("0xab", "", True))

    def test_opening_a_trade(self):
        r = self.r
        self.assertTrue(r["loading"] and r["svg"] and r["closed"])
        self.assertEqual((r["once"], r["badDetail"]), (1, ""))
        self.assertIn("Le tradeEntrée", r["detail"])
        self.assertTrue(r["ko"] and r["retry"])                           # une panne ne reste pas

    def test_filters(self):
        r = self.r
        self.assertTrue(r["loss"] and r["win"])
        self.assertEqual(r["more"], min(45, len(self.d["trades"])))
        self.assertEqual((r["per"], r["kept"]), ("/api/compte?p=90&coin=", "90"))
        self.assertEqual(r["coin"], "/api/compte?p=90&coin=BTC")
        self.assertTrue(r["noCoinCard"])

    def test_states(self):
        r = self.r
        self.assertIn("Lecture de ton historique, jusqu'au premier jour : 2 000 exécutions lues", r["busy"])
        self.assertIn("trop de demandes", r["busy"])
        self.assertIn("sous-compte", r["busy"])
        self.assertEqual(r["sub"], "0x" + "77" * 20)
        self.assertIn("reste 7 trades", r["paths"])
        self.assertIn("n'a jamais rien fait sur Hyperliquid", r["fatal"])
        self.assertTrue(r["fatal"].endswith("|"))
        self.assertTrue(r["gap"] and r["near"] and r["exact"])
        self.assertIn("En plus, au comptant : 1 vente", r["spot"])
        self.assertIn("Aucun trade terminé pour l'instant", r["empty"])
        self.assertTrue(r["empty"].endswith("|"))
        self.assertIn("Aucun trade terminé sur cette période", r["noneHere"])
        self.assertIn("Lecture de tes derniers trades", r["reading"])
        self.assertIn("Il faut au moins 20 trades fermés", r["few"])
        self.assertIn("Aucun des changements essayés", r["noAdvice"])
        self.assertTrue(r["safe"])

    def test_forgetting_takes_two_clicks(self):
        r = self.r
        self.assertEqual(r["sure"], ["Sûr ? Clique encore pour effacer", 0])
        self.assertEqual(r["forget"], [{"forget": True}, True, ""])


class SmallPageTest(unittest.TestCase):
    """Un compte minuscule, écrit à la main : chaque mot, chaque signe et chaque couleur se vérifient."""
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + WORDS + DOM + r"""
ctx.AbortController = AbortController; load('viz.js', 'trades.js'); const T = get('Trades'), P = T._, S = P.parts, asked = [], h = 36e5, t0 = Date.UTC(2026, 9, 5, 8), waits = [];
const LT = LTF({st: {symbol: 'BTCUSDT'}, api: u => { asked.push(u); return u.includes('/wait') ? new Promise((ok, no) => waits.push([ok, no])) : u.includes('/trade?') ? Promise.resolve(path) : Promise.resolve(D); }});
const t = o => ({id: 'BTC-' + (o.t0 || t0), coin: 'BTC', name: 'BTC', side: 1, t0, t1: t0 + 30 * h, entry: 100, exit: 104, usd: 1000, net: 38.5, pct: 3.85, pnl: 40, fees: 1.5, funding: 0, hi: 5, lo: -2, after: null, end: 'main', stop: 5, down: 0, ins: 1, outs: 1, cut: false, idea: false, txt: 'Gain.', tip: '', ...o});
const A = t({}), B = t({id: 'ETH-2', coin: 'ETH', name: 'ETH', side: -1, t0: t0 + 40 * h, t1: t0 + 40 * h + 45 * 6e4, net: -7.25, pct: -0.725, pnl: -6, fees: 1.25, funding: -0.004, hi: null, lo: null, stop: false, ins: 2, outs: 3, txt: 'Perte.', tip: 'Pose un stop.'}), Z = t({id: 'SOL-3', name: 'SOL', coin: 'SOL', t0: t0 + 50 * h, t1: t0 + 170 * h, net: 0, pct: 0, stop: -1, funding: 2, idea: true, cut: true});
const path = {id: A.id, step: h, from: A.t0, to: A.t1, entry: 100, exit: 104, stop: 95, ins: [[A.t0, 100], [A.t0 + h, 101]], outs: [[A.t1 - h, 103], [A.t1, 104]], bars: Array.from({length: 40}, (_, i) => [t0 - 5 * h + i * h, 100, 105, 97, 102])};
const g = (label, n, w, net) => ({k: label, label, n, w, net}), o = x => ({coin: 'BTC', name: 'BTC', side: 1, entry: 100, mark: 110, liq: 80, stop: 95, goal: 130, lev: 5, usd: 1000, net: 99, pct: 9.9, funding: -1, t0: Date.now() - 50 * h, hi: 12, lo: -1, txt: 'Ça va.', tip: '', ...x});
const D = {ready: true, address: '0xabcdef' + '0'.repeat(30) + '1234', rev: 1, fatal: null, status: {stage: 'ok', left: 0, fills: 4, error: null, note: null}, subs: [], check: {theirs: 31, ours: 31.25, gap: 5}, spot: null, coins: [['BTC', 'BTC', 1], ['ETH', 'ETH', 1], ['SOL', 'SOL', 1]], all: 3,
  sum: {n: 3, w: 1, net: 31.25, rate: 33.333, dd: 7.25, gain: 38.5, loss: -7.25, avgW: 38.5, avgL: -7.25, pctW: 3.85, pctL: -0.7, fees: 4.25, funding: 1.996, held: 30 * h}, curve: [[A.t1, 38.5, A.id], [B.t1, 31.25, B.id], [Z.t1, 31.25, Z.id]],
  byCoin: [g('BTC', 1, 1, 38.5), g('ETH', 1, 0, -7.25)], bySide: [g('Achats', 2, 1, 38.5), g('Ventes', 1, 0, -7.25)], byMonth: [['2026-09', -7.25, 1], ['2026-10', 38.5, 2]], byHeld: [g('1 à 7 jours', 3, 1, 31.25)], byEnd: [g('Au stop', 2, 1, 5)], byIdea: [],
  advice: {few: false, need: 20, list: [{k: 'stop', n: 9, title: 'Un stop à 5 %', txt: 'Neuf trades.', do: 'Pose un stop.', real: -20, would: 40}], facts: [{txt: 'Bien vu.', do: 'Continue.', good: true}, {txt: 'Moins bien.', do: '', good: false}], proof: 'Vérifié ainsi.'}, open: [o({}), o({coin: 'ETH', name: 'ETH', side: -1, entry: 100, mark: 90, liq: 130, stop: 105, goal: 70, net: -150, pct: -15, lev: null, t0: null})], trades: [A, B, Z], more: 0};
const see = (k, o) => { P.set({...D, ...o}); return S[k](); }, W = (k, o) => words(see(k, o)), rows = h => h.split('<article').slice(1);
(async () => {
  T.init(LT, app); T.show(); await wait(); await wait(); const Q = k => app.querySelectorAll(k);
  out.sum = W('sum'); out.sumH = see('sum'); out.one = W('sum', {sum: {...D.sum, n: 1, w: 1}}); out.need = W('sum', {sum: {...D.sum, n: 20, rate: 15.9, avgW: 42, avgL: -8}}); out.need2 = W('sum', {sum: {...D.sum, n: 20, rate: 16, avgW: 42, avgL: -8}}); out.noLoss = W('sum', {sum: {...D.sum, avgL: null, pctL: null, dd: 0, held: null}});
  out.lost = see('sum', {sum: {...D.sum, net: -5}}).includes(get('VIZ').C.warn); out.gap = [5, 5.1, 1, 1.1].map(g => W('sum', {check: {theirs: 1, ours: 2, gap: g}}).match(/Total vérifié[^.]*?(?= [+−]3)|Écart avec Hyperliquid/)[0]);
  out.tip = get('VIZ') && (() => { const m = D.curve.map((_, i) => i + 1); return m.length; })();
  // chaque trade
  const L = rows(see('list')); out.rows = L.map(words); out.cls = L.map(x => (/<span class="mtv"><b class="(\w*)"/.exec(x) || [])[1]); out.tags = L.map(x => (/class="tg (\w+)/.exec(x) || [])[1]); out.dots = L.map(x => [/<b style="left:([\d.]+)%" class="(\w)"/.exec(x)[1], /<b style="left:[\d.]+%" class="(\w)"/.exec(x)[1], x.includes('class="l"')]); out.help = L.map(x => /data-help="([^"]*)"/.exec(x)[1].replace(/ /g, ' '));
  out.more = W('list', {more: 7}).includes('Les 3 derniers sont affichés'); out.few = W('list').includes('derniers sont affichés');
  // le détail
  P.paths[A.id] = path; P.set(D, {open: A.id}); const d = S.list(); out.detail = words(d.slice(d.indexOf('class="idd"'))).split('Perte.')[0]; P.render(true); await wait(20); const svg = app.querySelector('.idd').innerHTML + app.querySelectorAll('.idc').map(e => e.all().map(x => x.innerHTML).join('')).join(''); out.avg = svg.includes('Entrée moyenne'); out.marks = [app.querySelectorAll('.idd circle').length, svg.includes('>Stop')]; P.paths[B.id] = {...path, bars: []}; P.set(D, {open: B.id}); out.detB = words(S.list().split('class="idd"')[1]); P.paths[Z.id] = {...path, stop: null, ins: [path.ins[0]], exit: null}; P.set(D, {open: Z.id}); out.detZ = words(S.list().split('class="idd"')[1]); P.set(D, {open: null});
  // positions ouvertes : à gauche ce qui ferait sortir, à droite l'objectif, dans les deux sens
  const O = see('open'); out.open = words(O); const lv = rows(O).map(x => [...x.matchAll(/<s style="left:([\d.]+)%/g)].map(m => +(+m[1]).toFixed(1)).concat(+(+/<u style="left:([\d.]+)%/.exec(x)[1]).toFixed(1))); out.lv = lv; out.bar = rows(O).map(x => /<div class="mtb"><i class="(\w*)" style="left:([\d.]+)%;width:([\d.]+)%"/.exec(x).slice(1).map((v, i) => i ? +(+v).toFixed(1) : v)); out.solo = W('open', {open: [o({liq: 40, lev: null})]}); out.none = see('open', {open: []}); out.flat = see('open', {open: [o({liq: null, stop: null, goal: null, mark: 100})]}).includes('left:50%');
  // où ça gagne
  out.where = W('where', {sum: {...D.sum, n: 5}}); out.where4 = see('where', {sum: {...D.sum, n: 4}}); const cols = x => (see('where', {sum: {...D.sum, n: 9}, ...x}).match(/<div class="c[46]"><section/g) || []).map(c => +c[13]).join(''); out.cols = [cols({}), cols({byIdea: [g('Avec', 1, 1, 2)]}), cols({byMonth: []}), cols({byMonth: [], byCoin: []})];
  out.advice = W('advice'); out.adH = see('advice'); out.noFacts = see('advice', {advice: {...D.advice, facts: []}}).includes('mtfacts'); out.noProof = see('advice', {advice: {...D.advice, proof: ''}}).includes('mtproof');
  out.head = words(S.head()); out.oneCoin = S.head(P.set({...D, coins: [['BTC', 'BTC', 3]]})).includes('mtCoin'); P.set(null); out.empty = S.state(); P.set({ready: false, address: ''}); out.empty2 = S.state();
  // suivre : une seule demande ouverte ; elle repart quand le terminal répond, et s'arrête avec la page
  P.set(D); await wait(1600); const n = () => asked.filter(u => u.includes('/wait')).length; out.w = [n()]; waits[0][0]({rev: 2}); await wait(20); out.w.push(n(), asked.filter(u => u.startsWith('/api/compte?')).length); await wait(900); out.w.push(n()); out.since = asked.filter(u => u.includes('/wait')).pop(); T.hide(); waits[waits.length - 1][0]({rev: 5}); await wait(950); out.w.push(n());
  console.log(JSON.stringify(out)); process.exit(0);
})().catch(e => { console.error(e.stack); process.exit(1); });
""")

    def test_the_summary_in_words(self):
        r = self.r
        self.assertIn("1 sur 3", r["sumH"])
        self.assertIn("Peu de trades : ces chiffres vont encore bouger.", r["sum"])
        self.assertIn("Quand ça gagne +3,9 % de la position +39 $", r["sum"])
        self.assertIn("Quand ça perd −0,7 % de la position −7,25 $", r["sum"])
        self.assertIn("Frais −4,25 $ Funding +2,00 $", r["sum"])
        self.assertIn("+31 $ 3 trades fermés Pire baisse −7,25 $ Durée habituelle 30 h", r["sum"])
        self.assertIn("1 trade fermé", r["one"])
        self.assertIn("il en faudrait 16 % pour être à l'équilibre", r["need"])
        self.assertIn("16 % suffisent pour être à l'équilibre", r["need2"])
        self.assertIn("Pire baisse 0", r["noLoss"])
        self.assertNotIn("Durée habituelle", r["noLoss"])
        self.assertNotIn("pour être à l'équilibre", r["noLoss"])
        self.assertTrue(r["lost"])
        self.assertEqual(r["gap"], ["Total vérifié à 5 % près", "Écart avec Hyperliquid", "Total vérifié avec Hyperliquid", "Total vérifié à 1 % près"])
        self.assertNotIn("La bourse ne publie pas", r["sumH"])

    def test_each_row(self):
        r = self.r
        self.assertRegex(r["rows"][0], r"30 h ▲ Achat BTC main \+39 \$ \+3,9 % Gain\.$")
        self.assertRegex(r["rows"][1], r"45 min ▼ Vente ETH main −7,25 \$ −0,7 % Perte\.$")
        self.assertNotIn("5 jours", r["rows"][2])                         # début inconnu : pas de durée
        self.assertEqual((r["cls"], r["tags"]), (["up", "dn", ""], ["up", "dn", "up"]))
        self.assertEqual([x[1:] for x in r["dots"]], [["p", True], ["n", False], ["p", True]])
        self.assertTrue(float(r["dots"][0][0]) > 50 > float(r["dots"][1][0]))
        self.assertEqual(float(r["dots"][2][0]), 50)
        self.assertEqual(r["help"][0], "Au mieux +5,0 %, au pire −2,0 %, fin +3,9 %.")
        self.assertIn("Trade trop court ou trop ancien", r["help"][1])
        self.assertTrue(r["more"] and not r["few"])

    def test_the_detail(self):
        r = self.r
        self.assertIn("Entrée 100", r["detail"])
        self.assertIn("Stop posé à 5,0 % de l'entrée Gain du prix +40 $ Frais −1,50 $", r["detail"])
        self.assertNotIn("Funding", r["detail"])
        self.assertNotIn("À essayer", r["detail"])
        self.assertTrue(r["avg"])
        self.assertEqual(r["marks"], [4, True])                          # deux entrées, deux sorties
        for w in ("Bougies plus disponibles", "À essayer Pose un stop.", "en 2 fois", "en 3 fois", "Stop aucun"):
            self.assertIn(w, r["detB"])
        self.assertNotIn("Funding", r["detB"])                            # moins d'un centime
        for w in ("Stop posé à l'entrée ou mieux", "Funding +2,00 $", "Idée du terminal oui"):
            self.assertIn(w, r["detZ"])

    def test_open_positions_read_from_left_to_right(self):
        r = self.r
        self.assertIn("en tout −51 $", r["open"])
        self.assertIn("× 5 +99 $ +9,9 %", r["open"])
        self.assertIn("1 000 $ engagés · ouvert depuis 2 jours", r["open"])
        liq, stop, entry, goal, now = r["lv"][0]
        self.assertTrue(4 == liq < stop < entry < now < goal == 96, r["lv"])
        liq, stop, entry, goal, now = r["lv"][1]
        self.assertTrue(4 == liq < stop < entry < now < goal == 96, r["lv"])
        self.assertEqual([b[0] for b in r["bar"]], ["up", "up"])
        self.assertAlmostEqual(r["bar"][0][2], r["lv"][0][4] - r["lv"][0][2], 0)
        self.assertNotIn("Liquidation", r["solo"])                        # très loin : elle écraserait la barre
        self.assertNotIn("en tout", r["solo"])
        self.assertNotIn("×", r["solo"])
        self.assertEqual(r["none"], "")
        self.assertTrue(r["flat"])

    def test_where_it_wins(self):
        r = self.r
        self.assertIn("BTC 1 trade, 100 % gagnants +39 $", r["where"])
        self.assertIn("Achats 2 trades, 50 % gagnants +39 $", r["where"])
        self.assertIn("Comment ils se sont fermés Au stop 2 trades", r["where"])
        self.assertEqual((r["where4"], r["cols"]), ("", ["6666", "66444", "444", "66"]))

    def test_advice_card(self):
        r = self.r
        self.assertIn("Un stop à 5 % Neuf trades. Ton résultat −20 $ Avec ce changement +40 $ Pose un stop. Bien vu. Continue. Moins bien. Vérifié ainsi.", r["advice"])
        self.assertIn('<li class="ok">', r["adH"])
        self.assertIn('<li class="no">', r["adH"])
        self.assertFalse(r["noFacts"] or r["noProof"])

    def test_head_and_nothing_yet(self):
        r = self.r
        self.assertIn("0xabcd…1234", r["head"])
        self.assertIn("ETH (1)", r["head"])
        self.assertEqual((r["oneCoin"], r["empty"], r["empty2"]), (False, "", ""))

    def test_one_request_stays_open_while_the_page_is_shown(self):
        self.assertEqual(self.r["w"], [1, 1, 2, 2, 2])                    # une demande ; réponse : la page est relue, puis une nouvelle ; page fermée : plus rien
        self.assertEqual(self.r["since"], "/api/compte/wait?since=1")


if __name__ == "__main__":
    unittest.main()
