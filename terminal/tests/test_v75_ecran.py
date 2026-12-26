"""V75 : l'actualité à l'écran : rien que du vérifié, ce qui vient de l'être, ce qu'il faut oublier, et le fil qui prévient la page à la seconde (web/fil.js)."""
from __future__ import annotations
import re
import unittest
from pathlib import Path

from tests.test_v69 import PAGE, WEB, node, read

STORY = r"""
const G = o => ({id: 'a', t: NOW - 5 * H1, last: NOW, title: 'Zcash bondit', url: 'https://a.test/1', src: 'Cryptoast', lang: 'fr', coins: ['ZEC'], themes: ['techno'], theme: 'Technique', n: 2, kind: 'info', on: 'ZEC', level: 2, vague: false, move: null, more: [],
  sure: true, truth: {s: 'ok', label: 'Vérifiée', why: '2 sources indépendantes : Cryptoast, CoinDesk.', n: 2}, ...o});
const S = (s, label, o) => ({sure: s === 'ok' || s === 'off', truth: {s, label, why: 'Raison ' + s + '.', n: 1, ...o}});
"""


class MacroTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + STORY + r"""
ctx.window = ctx; load('viz.js', 'macro.js'); const M = get('Macro')._, lt = LTF({api: () => Promise.reject(new Error('non'))}); M.set({LT: lt}); M.setTab('news');
const w = h => clean(h).replace(/\s+/g, ' ').trim();
const D = o => ({ready: true, now: NOW, read: NOW - 2e4, first: true, coins: ['BTC', 'ZEC'], coin: '', days: 7, items: [], hot: [], sources: [{name: 'CoinDesk', ok: NOW, good: 1, of: 1, error: null, lag: 42}, {name: 'SEC', ok: NOW, good: 1, of: 1, error: null, lag: 600}, {name: 'Fed', ok: NOW, good: 1, of: 1, error: null, lag: null}], ...o});
const bad = {t: NOW - H1, title: 'Zcash dément', url: 'https://b.test/9', src: 'CoinDesk', lang: 'fr'};
const L = {ok: G({}), off: G({id: 'f', title: 'La Fed parle', ...S('off', 'Officielle')}), big: G({id: 'p', title: 'Zcash passe 700 $', level: 3}), plain: G({id: 'z', title: 'Petite note', level: 1})};
const U = ['held', 'one', 'none', 'den', 'con'].map(k => G({id: k, title: 'Douteux ' + k, level: 3, sure_at: NOW - 1e5, ...S(k, 'Statut ' + k)}));          // le serveur ne les envoie jamais ; la page ne les montrerait pas non plus
out.rows = Object.fromEntries(Object.entries(L).map(([k, g]) => [k, M.nwRow(g)])); out.words = Object.fromEntries(Object.entries(out.rows).map(([k, h]) => [k, w(h)]));
const list = (I, o) => { M.nw.d = D({items: I, ...o}); return w(M.nwNow()) + w(M.nwList()) + w(M.nwSide()); };
out.list = list([...Object.values(L), ...U]); M.nw.all = true; out.all = list([...Object.values(L), ...U]); out.allNone = list([]); M.nw.all = false;
out.wait = [0, 1, 7].map(n => list([L.ok], {wait: n})); out.empty = list([], {wait: 7}); out.onlyPlain = list([L.plain, G({id: 'z2', level: 1})]);
const fresh = G({id: 'n', title: 'Toute fraîche', t: NOW - 7 * H1, sure_at: NOW - 3e5}), F = [fresh, G({id: 'm', title: 'Encore plus', t: NOW - 9 * H1, sure_at: NOW - 6e4}), G({id: 'old', title: 'Une heure', sure_at: NOW - 36e5}), G({id: 'o2', title: 'Officielle fraîche', sure_at: NOW - 2e5, ...S('off', 'Officielle')}), L.ok];
M.nw.d = D({items: F}); out.now = w(M.nwNow()); out.under = w(M.nwList()); M.nw.d = D({items: [fresh]}); out.alone = w(M.nwList());
M.nw.d = D({items: [L.ok]}); out.quiet = M.nwNow(); M.nw.d = D({hot: [{coin: 'ZEC', move: 4.31}]}); out.hot = w(M.nwNow()); M.nw.d = null; out.noData = M.nwNow();
const gone = {id: 'g', t: NOW - 5 * H1, at: NOW - 6e5, title: 'Zcash <piraté>', url: 'https://a.test/3', src: 'A', lang: 'fr', level: 2, s: 'den', label: 'Démentie', why: 'Un démenti a été publié par CoinDesk.', den: bad}, less = {...gone, id: 'g2', title: 'Autre', label: 'Plus confirmée', why: 'Seul A la donne.', den: null};
M.nw.d = D({items: [fresh], gone: [gone, less]}); out.goneH = M.nwNow(); out.gone = w(out.goneH); M.nw.d = D({gone: [less]}); out.goneOnly = w(M.nwNow());
const mv = {h1: 9, done: true, before: 0, near: 0, since: 9, usual: 1, z: 9, zb: 0, zn: 0, calm: true, k: 'h1', odd: true, path: []};
M.nw.d = D({items: [{...L.ok, move: mv}, {...U[3], move: mv}]}); out.side = w(M.nwSide());
M.nw.top = {ready: true, now: NOW, coins: ['ZEC'], items: [L.ok], live: [fresh], gone: [gone, less]}; out.top = w(M.nwTop()); M.nw.top = {ready: true, items: [L.ok], live: [L.ok]}; out.topSame = w(M.nwTop()); M.nw.top = {ready: true, items: [], live: [fresh]}; out.topLive = w(M.nwTop());
M.nw.top = {ready: true, items: [], live: [], gone: [gone]}; out.topGone = w(M.nwTop()); M.nw.top = {ready: true, items: [], live: []}; out.topNone = M.nwTop();
""")

    def test_each_story_says_how_it_was_verified(self):
        r = self.r
        for k, word, why in (("ok", "Vérifiée", "2 sources indépendantes : Cryptoast, CoinDesk."), ("off", "Officielle", "Raison off.")):
            self.assertIn('<em class="vr ok"', r["rows"][k])
            self.assertTrue(word in r["words"][k] and why in r["words"][k], r["words"][k])
        self.assertEqual([re.search(r'class="nw (l\d)"', r["rows"][k])[1] for k in ("ok", "off", "big", "plain")], ["l2", "l2", "l3", "l1"])
        self.assertIn("parue il y a 5 h", r["words"]["ok"])

    def test_nothing_doubtful_is_ever_drawn(self):
        """Même si une nouvelle pas vérifiée arrivait jusqu'à la page, aucune partie ne la montrerait."""
        r = self.r
        for k in ("list", "all", "side"):
            self.assertNotIn("Douteux", r[k])
            self.assertNotIn("Statut", r[k])
        self.assertTrue(all(t in r["list"] for t in ("Zcash bondit", "La Fed parle", "Zcash passe 700 $")) and "Petite note" not in r["list"])
        self.assertIn("Petite note", r["all"])
        for f in ("macro.js", "rail.js"):
            self.assertNotRegex(read(f).lower(), "à confirmer|en vérification|source inconnue|pas vérifiées")

    def test_how_many_are_held_back(self):
        """Leur nombre, jamais leur titre."""
        r = self.r
        self.assertNotIn("preuves", r["wait"][0])
        self.assertIn("1 nouvelle des dernières 24 heures n'a pas encore assez de preuves : elle n'est pas montrée.", r["wait"][1])
        self.assertIn("7 nouvelles des dernières 24 heures n'ont pas encore assez de preuves : elles ne sont pas montrées.", r["wait"][2])
        self.assertTrue("Rien de vérifié pour l'instant" in r["empty"] and "7 nouvelles des dernières 24 heures" in r["empty"])
        self.assertIn("2 nouvelles ordinaires vérifiées : clique sur « Tout » pour les voir.", r["onlyPlain"])
        self.assertIn("Rien de vérifié pour l'instant", r["allNone"])

    def test_what_was_just_verified(self):
        r = self.r
        self.assertLess(r["now"].index("Encore plus"), r["now"].index("Toute fraîche"))                 # la dernière vérifiée d'abord, même parue plus tôt
        self.assertTrue("Tout juste vérifié" in r["now"] and "Vérifiée il y a 5 min" in r["now"] and "parue il y a 7 h" in r["now"], r["now"])
        self.assertNotIn("Officielle il y a", r["now"])
        for t in ("Une heure", "Zcash bondit"):
            self.assertNotIn(t, r["now"])
            self.assertIn(t, r["under"])
        self.assertNotIn("Toute fraîche", r["under"])                                                    # pas deux fois sur la page
        self.assertIn("Rien d'autre d'important, vérifié", r["alone"])
        self.assertEqual((r["quiet"], r["noData"]), ("", ""))
        self.assertIn("Zcash bouge plus que d'habitude : +4,3 % en 15 minutes. Ses sources sont relues toutes les 30 secondes.", r["hot"])
        self.assertNotRegex(r["hot"], r"à cause|parce que|grâce")

    def test_what_must_be_forgotten(self):
        """Montrée, puis démentie : la page le dit, avec le lien du démenti."""
        r = self.r
        self.assertTrue(r["gone"].index("À oublier") < r["gone"].index("Toute fraîche"))
        self.assertIn("Démentie il y a 10 min. Un démenti a été publié par CoinDesk. Zcash dément", r["gone"])
        self.assertIn("Autre Plus confirmée il y a 10 min. Seul A la donne.", r["gone"])
        self.assertTrue('<s>Zcash &lt;piraté&gt;</s>' in r["goneH"] and 'href="https://b.test/9"' in r["goneH"] and 'class="say no"' in r["goneH"])
        self.assertIn("Rectificatif", r["goneOnly"])
        self.assertTrue("À oublier" in r["top"] and "Autre" not in r["top"] and "À oublier" in r["topGone"])

    def test_the_other_blocks(self):
        r = self.r
        self.assertIn("Zcash bondit", r["side"])
        self.assertTrue(all(t in r["side"] for t in ("CoinDeskarrive en 42 s", "SECarrive en 10 min", "Fedlu ")))
        self.assertLess(r["top"].index("Toute fraîche"), r["top"].index("Depuis 48 heures"))
        self.assertNotIn("Tout juste vérifié", r["topSame"])
        self.assertTrue("Toute fraîche" in r["topLive"] and "Depuis 48 heures" not in r["topLive"])
        self.assertEqual(r["topNone"], "")


class VoletTest(unittest.TestCase):
    def test_the_side_panel(self):
        r = node(PAGE + STORY + r"""
load('viz.js', 'fil.js', 'rail.js'); const R = get('Rail'), F = get('Fil')._, els = {}, asked = [], said = [], mem = {};
const el = id => els[id] || (els[id] = {id, innerHTML: '', scrollTop: 0, querySelector: () => null, querySelectorAll: () => [], addEventListener: () => {}});
ctx.document = Object.assign(ctx.document, {getElementById: el, querySelector: () => null, querySelectorAll: () => []}); ctx.localStorage = {getItem: k => mem[k] || null, setItem: (k, v) => { mem[k] = v; }};
let ans = {now: NOW, items: [G({title: 'Forte'})], live: [G({id: 'n', title: 'Fraîche'})]};
const lt = LTF({api: async u => { asked.push(u); return ans; }, toast: t => said.push(t), byId: a => ({}), livePrice: d => d.price, explain: () => '', edgeOf: () => null, change24: () => null, TF_SEC: {'1h': 3600}});
lt.st.data = {symbol: 'BTCUSDT', price: 100, candles: [[NOW / 1000, 1, 1, 1, 1, 1]], levels: [], zones: [], ladder: {above: [], below: [], inside: []}, liquidity: {pools: [], pricePools: []}}; lt.st.tf = '1h'; lt.st.sel = null;
const nap = () => new Promise(r => setTimeout(r, 5)), w = () => clean(el('box').innerHTML).replace(/\s+/g, ' '); let rev = 7;
const tell = async o => { ans = {now: Date.now(), items: [], live: [], gone: [], ...o}; const k = said.length; F.got(rev++); await nap(); return said.slice(k); };
(async () => {
  R.init(lt, el('box')); R.show('market'); await nap(); R.show('market'); out.a = w(); out.n1 = asked.length;
  const big = o => G({id: 'maj', title: 'Énorme', level: 3, t: Date.now() - 6e4, ...o});
  out.said = await tell({items: [big()]}); R.show('market'); out.b = w(); out.n2 = asked.length;
  F.got(7); await nap(); out.n3 = asked.length; out.again = await tell({items: [big()]});
  out.old = await tell({items: [big({id: 'vieille', t: Date.now() - 4 * H1})]}); out.late = await tell({items: [big({id: 'tard', title: 'Tardive', t: Date.now() - 5 * H1, sure_at: Date.now() - H1})]});
  const x = {id: 'maj', title: 'Énorme', level: 3, at: Date.now() - 6e4, t: Date.now() - H1, s: 'den', label: 'Démentie', why: 'Un démenti <ici>.', den: null};
  out.gone = await tell({gone: [x]}); R.show('market'); out.c = el('box').innerHTML; out.goneAgain = await tell({gone: [x]});
  out.goneOld = await tell({gone: [{...x, id: 'g3', at: Date.now() - 4 * H1}]}); out.goneSmall = await tell({gone: [{...x, id: 'g4', level: 1}]});
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertTrue(r["a"].index("Tout juste vérifié") < r["a"].index("Fraîche") < r["a"].index("Dernière nouvelle importante") < r["a"].index("Forte"), r["a"])
        self.assertTrue("Nouvelle majeure" in r["b"] and "Énorme" in r["b"] and "Tout juste vérifié" not in r["b"])
        self.assertEqual((r["n2"] > r["n1"], r["n3"] - r["n2"]), (True, 0))                             # même numéro : rien n'est redemandé
        self.assertEqual((r["said"], r["again"], r["old"], r["late"]), (["Nouvelle majeure : Énorme"], [], [], ["Nouvelle majeure : Tardive"]))    # dite une fois ; une vieille non, sauf si elle vient d'être vérifiée
        self.assertEqual((r["gone"], r["goneAgain"], r["goneOld"], r["goneSmall"]), (["À oublier : « Énorme ». Démentie."], [], [], []))
        self.assertTrue('<h4>À oublier</h4><a class="nwr bad"' in r["c"] and 'title="Un démenti &lt;ici&gt;."' in r["c"])


class FilTest(unittest.TestCase):
    def test_the_thread(self):
        r = node(r"""
load('fil.js'); const F = get('Fil'), T = F._, calls = [], got = []; let ans = () => Promise.resolve({rev: 5});
T.set({api: (u, a, b, sig) => { calls.push([u, !!sig]); return ans(); }}); const off = F.on(r => got.push(r)); F.on(() => { throw new Error('une partie en panne'); });
ctx.AbortController = AbortController;
(async () => {
  out.w = [await T.ask()]; out.got1 = got.slice();
  out.w.push(await T.ask());                                                                        // réponse immédiate sans rien de neuf : trop de fenêtres, on souffle
  ans = () => Promise.resolve({rev: 0}); out.w.push(await T.ask());
  ans = () => Promise.reject(new Error('coupé')); out.w.push(await T.ask());
  ans = () => new Promise(r => setTimeout(() => r({rev: 5}), 1050)); out.w.push(await T.ask());
  off(); T.got(9); out.got2 = got; out.calls = calls; out.rev = T.rev();
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual(r["w"], [300, 15000, 60000, 5000, 0])
        self.assertEqual((r["got1"], r["got2"], r["rev"]), ([5], [5], 9))
        self.assertEqual(r["calls"][:2], [["/api/news/wait?since=0", True], ["/api/news/wait?since=5", True]])

    def test_hidden_page_and_only_one_window_asks(self):
        r = node(r"""
const L = {}, mk = (hidden, chan) => { const c = vm.createContext({console, setTimeout, clearTimeout, AbortController, queueMicrotask}), H = [];
  c.document = {hidden, addEventListener: (k, f) => H.push(f), removeEventListener: (k, f) => { const i = H.indexOf(f); if (i >= 0) H.splice(i, 1); }};
  c.navigator = {locks: {request: (n, f) => { const p = (L[n] || Promise.resolve()).then(f); L[n] = p.catch(() => {}); return p; }}};
  c.BroadcastChannel = class { constructor() { chan.push(this); } postMessage(d) { chan.filter(x => x !== this).forEach(x => setTimeout(() => x.onmessage({data: d}), 0)); } };
  vm.runInContext(fs.readFileSync(process.argv[1] + '/fil.js', 'utf8') + ';this.Fil = Fil', c);
  const o = {c, n: 0, got: [], show: h => { c.document.hidden = h; H.slice().forEach(f => f()); }}; o.start = () => { c.Fil.on(r => o.got.push(r)); c.Fil.init({api: (u, a, b, sig) => { o.n++; return new Promise((ok, no) => { o.answer = r => ok({rev: r}); sig && sig.addEventListener('abort', () => no(new Error('arrêt'))); }); }}); c.Fil.init({}); }; return o; };
const chan = [], A = mk(false, chan), B = mk(false, chan), C = mk(true, chan), nap = t => new Promise(r => setTimeout(r, t));
(async () => {
  [A, B, C].forEach(x => x.start()); await nap(20); out.first = [A.n, B.n, C.n];
  A.answer(3); await nap(20); out.got = [A.got, B.got, C.got];
  await nap(320); A.show(true); await nap(30); out.after = [A.n, B.n, C.n];                          // A passe derrière : B prend le relais
  C.show(false); await nap(20); out.c = C.n; B.show(true); await nap(30); out.c2 = C.n;
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual(r["first"], [1, 0, 0])
        self.assertEqual(r["got"], [[3], [3], [3]])
        self.assertEqual(r["after"][1:], [1, 0])
        self.assertEqual((r["c"], r["c2"]), (0, 1))

    def test_the_page_uses_it(self):
        h = read("index.html")
        self.assertLess(h.index('src="fil.js"'), h.index('src="rail.js"'))
        self.assertIn("Fil.init(window.LT)", read("app.js"))
        css = read("style.css")
        self.assertTrue(all(k in css for k in (".vr.ok", ".vr.no", ".say.no", ".nwr.bad>b")))
        self.assertTrue((Path(WEB) / "fil.js").stat().st_size < 5000)


if __name__ == "__main__":
    unittest.main()
