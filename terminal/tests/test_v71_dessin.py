"""V71, sixième partie : la page Options dessinée comme dans le navigateur, avec les réponses du serveur : chaque carte, sur PC et sur téléphone, souris
passée partout. Un marché riche, un marché où rien n'est encore mesuré, un marché sans aucun échange, et un terminal qui n'a encore rien lu."""
from __future__ import annotations
import json
import random
import tempfile
import unittest
from pathlib import Path

from data import cboe
from engine import gamma as G
from engine import optview as ov
from tests.test_v69 import PAGE, node
from tests.test_v71 import DAY, HOUR, NOW, Bourse
from tests.test_v71_carnet import marche
from tests.test_v71_lecture import lecteur
from tests.test_v71_page import marche_btc, tout_connu, vue

PARTS = ("flux", "paris", "niveaux", "amplitude", "echeances")
CARDS = {"flux": ("tilt", "flow", "fams", "when", "vol", "proof"), "paris": ("map", "list", "record"), "niveaux": ("grid", "now2", "truth", "etf"),
         "amplitude": ("cone", "chance", "table", "calm", "honest"), "echeances": ("dates", "next", "pain")}


def etf(b: Bourse) -> dict:
    """Une chaîne d'options IBIT inventée, lue par le vrai lecteur."""
    px, rows = 26.8, []
    for d in ("261224", "261231", "270115"):
        for k in range(20, 36):
            rows += [{"option": f"IBIT{d}{t}{k * 1000:08d}", "iv": 0.5, "open_interest": 900.0 + 40 * k, "volume": 50.0} for t in "CP"]
    return cboe.parse({"data": {"current_price": px, "last_trade_time": "2026-12-23T15:59:58", "options": rows}}, lambda t: b.spot)


def riche() -> ov.OptView:
    """Des échanges sur un mois, des blocs, des positions toutes connues, l'ETF lu, un prix qui bouge."""
    b, r = Bourse(), random.Random(11)
    marche(b, 700, NOW - 23 * HOUR, NOW - 2000, 5)
    for i in range(14):
        b.hit(b.exp[r.randint(2, 5)], r.choice(b.k), r.choice("CP"), r.choice((1, -1)), r.choice((90.0, 250.0, 600.0)), NOW - r.randint(1, 22) * HOUR)
    b.hit(b.exp[3], 44_000, "P", 1, 400.0, NOW - 5 * HOUR, block_trade_id="B1", block_trade_leg_count=2)
    b.hit(b.exp[3], 40_000, "P", -1, 400.0, NOW - 5 * HOUR, block_trade_id="B1", block_trade_leg_count=2)
    b.hit(b.exp[4], 47_000, "C", 1, 300.0, NOW - 3 * HOUR, block_trade_id="B2", block_trade_leg_count=2)
    b.hit(b.exp[4], 47_000, "P", 1, 300.0, NOW - 3 * HOUR, block_trade_id="B2", block_trade_leg_count=2)
    wave = lambda t: 47_000.0 * (1 + 0.012 * ((t // HOUR) % 9 - 4) / 4 * (0 if t >= NOW - 2 * HOUR else 1))
    v = vue(b, market=marche_btc(wave, live=47_030.0))
    tout_connu(v, b)
    v.f.ibit = type("Lu", (), {"data": etf(b), "error": None, "read_t": NOW, "rows": lambda s, now: [x for x in s.data["rows"] if x[2] > now]})()
    return v


def rien() -> ov.OptView:
    f = lecteur(Bourse())                                                 # le programme vient de démarrer : aucune lecture
    return ov.OptView(f, lambda: marche_btc())


def answers(v: ov.OptView) -> dict:
    out = {}
    for part in PARTS:
        for h in ((4, 24, 72, 168, 720) if part in ("flux", "paris") else (24,)):
            d = getattr(v, part)(h) if part in ("flux", "paris") else getattr(v, part)()
            out[f"{part}{h if part in ('flux', 'paris') else ''}"] = d
    return json.loads(json.dumps({"state": v.state(), "d": out, "touch": v.touch(52_000, NOW + 7 * DAY) if v.desk.surf else {"error": "pas encore lu"}, "graphe": v.graphe(), "brief": v.brief()},
                                 allow_nan=False))


# Tout graphique posé par une carte est dessiné à la largeur W, puis la souris passe partout ; les textes des bulles sont gardés.
DRAW = r"""
const nul = new Proxy(function () {}, {get: (o, k) => k === Symbol.iterator ? function* () {} : k === Symbol.toPrimitive ? () => '' : nul, set: () => true, apply: () => nul}), tips = [];
ctx.document = {addEventListener() {}, body: {appendChild() {}}, activeElement: null, createElement: () => ({style: {}, setAttribute() {}, offsetWidth: 180, offsetHeight: 70, set innerHTML(v) { tips.push(v); }})};
load('viz.js', 'options.js'); const V = get('VIZ'), O = get('Opt')._, S = JSON.parse(fs.readFileSync(FILE, 'utf8'));
const lt = LTF({serverNow: () => S.now}); ctx.LT = lt; O.set({LT: lt});
function paint(html, W) {
  const E = [...html.matchAll(/data-vz="(\d+)" style="height:(\d+)px"/g)].map(m => { const o = {}; let h = '';
    const el = new Proxy({}, {get: (t, k) => k === 'dataset' ? {vz: m[1]} : k === 'clientWidth' ? W : k === 'innerHTML' ? h : k === 'getBoundingClientRect' ? () => ({left: 0, top: 0, right: W, bottom: +m[2], width: W, height: +m[2]}) : k in o ? o[k] : nul,
      set: (t, k, v) => { if (k === 'innerHTML') h = v; else o[k] = v; return true; }}); return {el, H: +m[2], move: () => o.onpointermove, leave: () => o.onpointerleave, svg: () => h}; });
  V.paint({querySelectorAll: () => E.map(e => e.el)});
  E.forEach(e => { if (e.move()) { for (let i = 0; i <= 12; i++) for (let j = 0; j <= 8; j++) e.move()({clientX: W * i / 12, clientY: e.H * j / 8, pointerType: 'mouse'}); if (e.leave()) e.leave()({}); } });
  return E.map(e => e.svg());
}
const BAD = /NaN|undefined|Infinity|\bnull\b|\[object|Graphique indisponible|rencontré une erreur/, bad = [], text = {};
// une coordonnée hors du cadre ne se voit pas à l'écran : contrôlée à part, avec une marge pour les étiquettes
const off = (svg, W) => [...svg.matchAll(/<(?:rect|circle|text)[^>]*? (?:x|cx)="(-?[\d.]+)"/g)].filter(m => +m[1] < -60 || +m[1] > W + 60).length;
"""


class DrawTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b = Bourse()
        marche(b, 300, NOW - 20 * HOUR, NOW - 2000)
        cas = {"riche": riche(), "supposé": vue(b), "sans échange": vue(Bourse()), "rien": rien()}
        cls.S = {"now": NOW, "cas": {k: answers(v) for k, v in cas.items()}}
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.file = Path(tmp.name) / "reponses.json"
        cls.file.write_text(json.dumps(cls.S), encoding="utf-8")

    def js(self, script: str) -> dict:
        return node(PAGE + f"const FILE = {json.dumps(str(self.file))};" + DRAW + script)

    def test_every_card_every_state_every_width(self):
        r = self.js("const CARDS = " + json.dumps(CARDS) + r""";
out.n = 0; out.vz = 0;
for (const [cas, A] of Object.entries(S.cas)) for (const [W, vw] of [[330, 390], [760, 1440], [1180, 1600]]) {
  ctx.innerWidth = vw;
  for (const [tab, L] of Object.entries(CARDS)) for (const win of tab === 'flux' || tab === 'paris' ? ['4', '24', '72', '168', '720'] : ['24']) {
    O.set({tab, win, d: A.d[tab + (tab === 'flux' || tab === 'paris' ? win : '')], state: A.state, out: A.touch, price: 52000});
    for (const [n, h] of [['head', O.head()], ['note', O.note()], ...L.map(k => [k, O.part(k)])]) {
      const at = [cas, W, tab + win, n].join(' '); tips.length = 0;
      const svg = paint(h, W); out.n++; out.vz += svg.length;
      [h, ...svg, ...tips].forEach(t => { const m = BAD.exec(t); if (m) bad.push(at + ' : ' + t.slice(Math.max(0, m.index - 60), m.index + 60)); });
      svg.forEach(t => { if (off(t, W)) bad.push(at + ' : hors du cadre'); if (!t) bad.push(at + ' : vide'); });
      if (W === 760 && win === '24') text[cas + ' ' + n] = clean(h);
    }
  }
}
out.bad = [...new Set(bad)].slice(0, 12); out.text = text;
""")
        self.assertEqual(r["bad"], [])
        self.assertGreater(r["n"], 500)
        self.assertGreater(r["vz"], 120)
        T = type(self).text = r["text"]
        # rien lu : c'est dit, jamais traduit par « tout s'équilibre »
        for cas in ("sans échange", "rien"):
            for k in CARDS["flux"][:5] + ("map",):
                self.assertIn("Pas encore d'échange lu", T[f"{cas} {k}"])
            self.assertIn("Aucun gros pari", T[f"{cas} list"])
        for k in CARDS["niveaux"] + ("cone", "chance", "table", "calm", "honest", "dates"):
            self.assertIn("pas encore lu", T[f"rien {k}"])
        self.assertIn("0 jour sur 30", T["rien note"])
        # un marché riche : tout est là, et chaque phrase suit ses chiffres
        self.assertIn("mesuré", T["riche grid"])
        self.assertIn("supposé", T["supposé grid"])
        self.assertRegex(T["supposé truth"], r"\d+ % du poids total est déjà lu ; à 80 %, la mesure remplace la supposition")
        self.assertIn("L'ETF de BlackRock pèse", T["riche etf"])
        self.assertIn("pas encore lu", T["supposé etf"])
        self.assertIn("bloc négocié", T["riche list"])
        self.assertIn("Achat de straddle 47 000", T["riche list"])
        self.assertIn("le 1er janv.", T["riche list"])
        self.assertNotRegex(" ".join(T.values()), r"\.\.|  +·|le 1 janv")

    def test_what_the_flow_is_worth(self):
        """« Est-ce que ce flux annonce la suite ? » : chaque verdict a sa phrase, et la lecture de deux ans se demande puis s'arrête."""
        r = self.js(r"""
const A = S.cas.riche, d = A.d.flux24, st = (v, hit) => ({window: 4, ready: true, days: 60, need: 14, hit, lo: 0.42, hi: 0.58, verdict: v});
const show = (study, state) => { O.set({tab: 'flux', win: '24', d: Object.assign({}, d, {study}), state: Object.assign({}, A.state, state)}); return clean(O.part('proof')); };
out.yes = show([st('annonce', 0.66), {...st('inverse', 0.3), window: 24}], {depth: 30, left: 0});
out.none = show([st('rien', 0.51), {...st('rien', 0.49), window: 24}], {depth: 730, left: 400, days: 330});
out.end = show([st('rien', 0.51), {...st('rien', 0.49), window: 24}], {depth: 730, left: 0, days: 730}); out.off = show([], {depth: 0});
""")
        self.assertIn("annonce la suite", r["yes"])
        self.assertIn("annonce l'inverse", r["yes"])
        self.assertIn("dans 66 % des cas. Le hasard seul donne entre 42 % et 58 %.", r["yes"])
        self.assertNotIn("Pour l'instant, non", r["yes"])
        self.assertIn("Lire deux ans d'échanges", r["yes"])
        self.assertIn("Pour l'instant, non.", r["none"])
        self.assertIn("330 jours sur 730", r["none"])
        self.assertIn("Arrêter", r["none"])
        self.assertNotIn("Arrêter", r["end"])
        self.assertNotIn("deux ans", r["end"] + r["off"])

    def test_no_effect_is_said(self):
        """Des options qui ne pèsent rien : la carte disait « freinent », avec 0 $ partout."""
        r = self.js(r"""
const d = JSON.parse(JSON.stringify(S.cas.riche.d.niveaux)), see = () => { O.set({tab: 'niveaux', win: '24', d, state: S.cas.riche.state}); const h = O.part('now2'); paint(h, 420); return [clean(h), /class="[^"]*tacc/.test(h)]; };
out.full = see(); for (const m of [d.real, d.usual]) if (m) m.flows.forEach(f => { f.up = f.down = 2e4; });
out.none = see();
""")
        self.assertRegex(r["full"][0], "vendeurs d'options (freinent|accélèrent) les mouvements")
        self.assertIn("les options ne pèsent presque pas sur le Bitcoin", r["none"][0])
        self.assertNotRegex(r["none"][0], "(freinent|accélèrent) les mouvements")
        self.assertFalse(r["none"][1])                                        # pas de cadre bleu : il veut dire « ça freine »

    def test_the_archive_note_ends_with_the_reading(self):
        """L'archive peut commencer plus tard que demandé, et la journée d'hier attend deux heures du matin : rien à lire, donc rien à annoncer."""
        r = self.js(r"""
const n = o => { O.set({state: {depth: 30, days: 30, left: 0, past: {error: null}, error: null, ...o}}); return clean(O.note()); };
out.first = n({days: 4, left: 26}); out.done = n({}); out.short = n({depth: 730, days: 512, left: 0}); out.night = n({days: 28, left: 0}); out.one = n({days: 29, left: 1}); out.deep = n({depth: 730, days: 40, left: 690});
out.err = n({days: 4, left: 26, past: {error: 'archive injoignable'}});
""")
        self.assertIn("Première lecture des archives : 4 jours sur 30.", r["first"])
        self.assertEqual([r[k] for k in ("done", "short", "night", "one")], [""] * 4)
        self.assertIn("Lecture des archives : 40 jours sur 730.", r["deep"])
        self.assertIn("(archive injoignable)", r["err"])

    def test_first_days_do_not_claim_a_month(self):
        """Onze jours lus : la page disait « du dernier mois » et « 30 jours »."""
        r = self.js(r"""
const x = S.cas.riche.d, t = u => { O.set({tab: 'flux', win: '24', d: {...x.flux24, rank: .91, usualDays: u}}); return clean(O.part('tilt')); }, p = n => { O.set({tab: 'paris', win: '24', d: {...x.paris24, past: {days: n, n: 20, win: 12, gain: 1e5, paid: 3e6, lean: {up: [10, 6, 1.2e5], down: [10, 6, -2e4]}}}}); return clean(O.part('record')); };
out.t = [11.3, 26.9, 30, 90].map(t); out.p = [1, 11, 30].map(p);
O.set({tab: 'flux', win: '24', d: {...x.flux24, rank: .9468, level: 2, dir: -1, tilt: -.37, usualDays: 35}}); out.edge = clean(O.part('tilt'));
""")
        for h, end in zip(r["t"], ("des 11 derniers jours.", "des 26 derniers jours.", "du dernier mois.", "des 3 derniers mois.")):
            self.assertIn("Plus déséquilibré que 91 % des périodes de 24 heures " + end, h)
        for h, n in zip(r["p"], ("1 jour", "11 jours", "30 jours")):
            self.assertIn("gagnent-ils ??" + n + "Ce qui", h)
        self.assertIn("Nettement à la baisse", r["edge"])                       # 94,68 % : pas encore « très nettement », donc pas « 95 % »
        self.assertIn("Plus déséquilibré que 94 % des", r["edge"])

    def test_no_line_starts_with_a_punctuation_mark(self):
        """Un « ; » tombait seul au début d'une ligne. Les espaces avant ; : ? ! % et autour des guillemets sont insécables ; les balises restent intactes."""
        r = self.js(r"""
out.f = V.fine('<p title="x : y" style="a : b ; c">un : deux ; 5 % ? « oui » !</p>'); out.twice = V.fine(out.f) === out.f; out.bad = [];
for (const [k, s] of Object.entries(S.cas)) for (const [tab, parts] of Object.entries(O.PARTS)) for (const [, part] of parts) {
  O.set({tab, win: '24', d: s.d[tab === 'flux' || tab === 'paris' ? tab + '24' : tab], state: s.state}); const h = O.part(part); out.seen = (out.seen || 0) + 1;
  const m = h.replace(/<[^>]*>/g, '|').match(/.{0,20}(?: [;:?!%»]|« ).{0,10}/); if (m) out.bad.push([k, part, m[0]]); }
""")
        self.assertEqual(r["f"], '<p title="x : y" style="a : b ; c">un\u00a0: deux\u00a0; 5\u00a0%\u00a0? «\u00a0oui\u00a0»\u00a0!</p>')
        self.assertTrue(r["twice"])
        self.assertEqual(r["bad"], [])
        self.assertGreater(r["seen"], 40)

    def test_two_years_on_request(self):
        """Le bouton « deux ans » est proposé tant qu'il sert ; pendant la lecture, l'avancée et « Arrêter » ; une fois tout lu, plus rien."""
        r = self.js(r"""
O.set({tab: 'flux', win: '24', d: S.cas.riche.d.flux24});
for (const [k, depth, days, left] of [['month', 30, 30, 0], ['first', 30, 4, 26], ['two', 730, 200, 530], ['done', 730, 730, 0], ['own', 90, 40, 50], ['ownDone', 90, 90, 0], ['off', 0, 0, 0]]) {
  O.set({state: {depth, days, left, past: {error: null}, error: null}}); const h = O.part('proof'); out[k] = [/data-deep="730"/.test(h), /data-deep="30"/.test(h), (clean(h).match(/Lecture de [^:]*/) || [''])[0].trim()]; }
""")
        offer, none = [True, False, ""], [False, False, ""]
        self.assertEqual([r[k] for k in ("month", "first", "ownDone")], [offer] * 3)
        self.assertEqual((r["two"], r["own"]), ([False, True, "Lecture de deux ans d'échanges"], [False, True, "Lecture de 90 jours d'échanges"]))
        self.assertEqual((r["done"], r["off"]), (none, none))

    def test_the_needle_agrees_with_the_word(self):
        r = self.js(r"""
const zone = p => (Math.abs(p) <= 20 ? 0 : Math.abs(p) < 60 ? 1 : 2), want = [0, 1, 1, 2]; out.bad = []; out.order = true;
for (const s of [1, -1]) for (let level = 0; level < 4; level++) for (const rank of [null, 0, .1, .49, .5, .7, .8, .94, .95, 1]) for (const a of level ? [.05, .1, .2, .3, .9] : [0, .01, .05, .1, .2, .3, .9]) {
  const p = O.tiltPos({gross: 1, tilt: s * a, rank, level}); if (zone(p) !== want[level] || (a && level && Math.sign(p) !== s)) out.bad.push([level, rank, a, p]); }
const run = [[.02, .4, 0], [.08, .6, 1], [.2, .85, 2], [.3, .96, 3]].map(([tilt, rank, level]) => O.tiltPos({gross: 1, tilt, rank, level})); out.run = run;
const f = d => { O.set({tab: 'flux', win: String(d.h), d}); return clean(O.part('tilt')); }, x = S.cas.riche.d;
out.none = f({...x.flux720, rank: null, usualDays: 35.4, needDays: 285}); out.month = f({...x.flux24, rank: .97, usualDays: 35}); out.year = f({...x.flux168, rank: .8, usualDays: 210}); out.one = f({...x.flux24, rank: null, usualDays: 1.2, needDays: 10});
""")
        self.assertEqual(r["bad"], [])
        self.assertEqual(r["run"], sorted(r["run"]))
        self.assertIn("Pour dire si c'est rare, il faut 285 jours d'échanges : 35 sont lus pour l'instant.", r["none"])
        self.assertIn("il faut 10 jours d'échanges : 1 est lu pour l'instant.", r["one"])
        self.assertIn("Plus déséquilibré que 97 % des périodes de 24 heures du dernier mois.", r["month"])
        self.assertIn("Plus déséquilibré que 80 % des périodes de 7 jours des 7 derniers mois.", r["year"])

    def test_odds_in_words(self):
        r = self.js(r"""
const a = (lived, up = true) => clean(O.answer({lived, touch: 0.3, end: 0.1, up})); out.a = [0.03, 0.12, 0.3, 0.5, 0.7, 0.97, 1].map(x => a(x)); out.dn = a(0.2, false);
out.err = clean(O.answer({error: 'prix hors de portée'})); out.wait = clean(O.answer(null));
""")
        for got, want in zip(r["a"], ("Très improbable", "Peu probable", "Possible", "Une chance sur deux", "Probable", "Très probable", "Très probable")):
            self.assertIn(want, got)
        self.assertIn("99 %", r["a"][-1])                                    # jamais « 100 % de chances »
        self.assertIn("Et finir en dessous à cette date : 10 %", r["dn"])
        self.assertIn("prix hors de portée", r["err"])

    def test_payoff_drawing_follows_the_bet(self):
        """Le petit dessin d'un pari : du vert là où il gagne, du rouge là où il perd, jamais hors de son cadre."""
        r = self.js(r"""
O.set({tab: 'paris', win: '24', d: S.cas.riche.d.paris24}); out.n = 0; out.bad = [];
for (const o of S.cas.riche.d.paris24.orders) {
  const g = O.payoff(o), P = o.pay, up = /<path d="([^"]*)" fill="#14b39c"/.exec(g)[1], dn = /<path d="([^"]*)" fill="#f2415a"/.exec(g)[1]; out.n++;
  if (!!up !== P.y.some(v => v > 0) || !!dn !== P.y.some(v => v < 0)) out.bad.push('couleurs : ' + o.title);
  for (const m of (up + dn).matchAll(/([\d.-]+),([\d.-]+)/g)) if (+m[1] < 0 || +m[1] > 104 || +m[2] < 0 || +m[2] > 46) { out.bad.push('hors du cadre : ' + o.title); break; }
}
out.empty = O.payoff({pay: {x: [], y: []}});
""")
        self.assertGreater(r["n"], 20)
        self.assertEqual((r["bad"], r["empty"]), ([], ""))


class ElsewhereTest(unittest.TestCase):
    """Les options dans le reste du terminal : page Quant, panneau « Marché », vue Gamma, graphique."""

    @classmethod
    def setUpClass(cls):
        cls.v = v = riche()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.file = Path(tmp.name) / "reponses.json"
        g = v.gex()
        cls.brief = {k: G.brief({"gex": v.gamma()["usual"], "t": NOW, "gexSets": {"all": {"all": None}}, "expiries": []}, [], 47_030.0, 300.0, NOW, "all", "all", m) for k, m in (("mes", g),)}
        cls.graphe = v.graphe()
        cls.file.write_text(json.dumps({"now": NOW, "brief": cls.brief, "resume": v.brief(), "graphe": cls.graphe, "candles": [[c.t // 1000, c.o, c.h, c.l, c.c, c.v] for c in v.market().store.h1]}),
                            encoding="utf-8")

    def js(self, script: str) -> dict:
        return node(PAGE + f"const FILE = {json.dumps(str(self.file))}, S = JSON.parse(fs.readFileSync(FILE, 'utf8'));" + script)

    def test_quant_card(self):
        r = self.js(r"""
load('viz.js', 'qtab.js'); const Q = get('QUANTV')._; const lt = LTF({serverNow: () => S.now}); ctx.LT = lt;
const card = (o, g = S.brief.mes) => { Q.set({LT: lt, opts: o, gex: {ok: true, brief: g}}); return Q.optCard(); };
out.on = clean(card({ok: true, d: S.resume})); out.off = clean(card({ok: false, why: 'coupé'})); out.wait = clean(card(null)); out.none = clean(card(null, null));
const start = gex => { Q.set({LT: lt, opts: null, gex}); return clean(Q.optCard()); }; out.start = start({ok: false, wait: true, why: 'options BTC pas encore chargées'}); out.dead = start({ok: false, wait: false, why: 'options BTC pas encore chargées (Deribit injoignable)'});
""")
        self.assertRegex(r["on"], r"Sur 24 heures, les paris (penchent|s'équilibrent)")
        self.assertIn("positions mesurées", r["on"])
        self.assertIn("8 chances sur 10", r["on"])
        for k in ("on", "off", "wait", "none"):
            self.assertNotRegex(r[k], r"NaN|undefined|null", k)
        self.assertIn("vue Gamma complète", r["off"])                           # flux coupé : la carte d'avant
        self.assertIn("Lecture des options…", r["start"])                       # premières secondes du terminal : rien n'est en panne
        self.assertNotIn("indisponibles", r["start"])
        self.assertIn("Options indisponibles", r["dead"])
        self.assertIn("Deribit injoignable", r["dead"])

    def test_market_panel(self):
        r = self.js(r"""
load('viz.js', 'rail.js'); const R = get('Rail'), els = {};
const el = id => els[id] || (els[id] = {id, innerHTML: '', scrollTop: 0, querySelector: () => null, querySelectorAll: () => [], addEventListener: () => {}});
ctx.document = Object.assign(ctx.document, {getElementById: el, querySelector: () => null, querySelectorAll: () => []});
const data = {price: 47000, candles: [[NOW / 1000, 1, 1, 1, 1, 1]], levels: [], zones: [], ladder: {above: [], below: [], inside: []}, liquidity: {pools: [], pricePools: []}};
const lt = LTF({api: () => new Promise(() => {}), byId: () => ({}), livePrice: d => d.price, change24: () => null, explain: () => '', edgeOf: () => null, TF_SEC: {'1h': 3600}}); lt.st.data = data; lt.st.tf = '1h'; ctx.LT = lt; R.init(lt, el('box'));
const show = (opt, sym) => { data.opt = opt; lt.st.symbol = sym || 'BTCUSDT'; R.show('market'); return clean(el('box').innerHTML); };
out.dn = show({h: 24, tilt: -0.4, rank: 0.9, level: 2, dir: -1, gross: 1e8, lo: 45900, hi: 48100}); out.eq = show({h: 24, tilt: 0, rank: null, level: 0, dir: 0, gross: 1e8, lo: null, hi: null}); out.sol = show({dir: 1, level: 3}, 'SOLUSDT'); out.no = show(null);
""")
        self.assertIn("Paris d'optionsBaissenettement, 24 h", r["dn"])
        self.assertIn("D'ici demain45,9 à 48,1 k8 chances sur 10", r["dn"])
        self.assertIn("Partagésà l'équilibre, 24 h", r["eq"])
        self.assertNotIn("D'ici demain", r["eq"])
        self.assertNotIn("Paris d'options", r["sol"] + r["no"])

    def test_gamma_view_follows_the_live_price(self):
        """Le total a été calculé à un prix ; le prix en direct a pu passer la bascule depuis : la couleur suit le prix."""
        r = self.js(r"""
load('viz.js', 'gex.js'); const G = get('GEXV')._; G.set(LTF(), {});
const b = {total: 5e6, sign: 1, price: 47000, flip: 46000, zones: [{lo: 0, hi: 46000, sign: -1}, {lo: 46000, hi: 1e9, sign: 1}]};
out.of = [G.signOf(b, 47000), G.signOf(b, 45000), G.signOf({total: -5e6, price: 45000, flip: 46000}, 47000)]; out.at = [47000, 46000, 45999, 30000].map(p => G.signAt(b, p)); out.no = G.signAt({sign: -1}, 5);
out.b = [S.brief.mes].map(m => [G.signAt(m, m.price), m.sign]);
""")
        self.assertEqual(r["of"], [[-1, 1]] * 3)                               # même lecture, quel que soit le côté où est le prix
        self.assertEqual((r["at"], r["no"]), ([1, 1, -1, -1], -1))
        self.assertTrue(all(a == s for a, s in r["b"]))

    def test_a_candle_without_a_bar_says_why(self):
        r = self.js(r"""
load('passe.js', 'viz.js', 'panels.js'); const Panel = get('Panel'), h = 3600, T = [NOW / 1000 - 90 * 24 * h, NOW / 1000 - 5 * h, NOW / 1000], P = Object.assign(Object.create(Panel.prototype), {optInfo: () => ({pw: {r: [null, null, null]}, cum: []}), ofS: {}});
ctx.LT = LTF(); const I = {symbol: 'BTCUSDT', tf: '1h', unit: 'BTC', times: T, optOk: true, optNet: [null, null, null], optUp: [], optDn: [], optSince: NOW - 30 * D1, optT: NOW + 4000};
out.why = T.map((t, i) => Panel.optNone(I, i)); out.line = P.paneLines('optf', I, 1)[0];
const say = (net, i) => P.paneLines('optf', {...I, optNet: net, optUp: net.map(v => (v == null ? null : Math.max(v, 0))), optDn: net.map(v => (v == null ? null : Math.min(v, 0)))}, i).join(' ');
out.one = say([null, null, -5e6], 2); out.all = say([4e6, 5e6, 6e6], 2);
const head = (net, i) => JSON.stringify(P.paneHead('optf', {...I, optNet: net, optUp: net.map(v => (v == null ? null : Math.max(v, 0))), optDn: net.map(v => (v == null ? null : Math.min(v, 0)))}, i, null, null, null, true, false));
out.hone = head([null, null, -5e6], 2); out.hall = head([4e6, 5e6, 6e6], 2); out.flat = head([4e6, -4e6, null], 1);
""")
        self.assertEqual(r["why"], ["avant le premier échange lu", "bougie pas encore lue", "bougie en cours de lecture"])
        self.assertIn("bougie pas encore lue", r["line"])
        self.assertIn("1 bougie lue : −5,0 M $", r["one"])                          # en semaine, au premier jour : une seule bougie connue, pas 24
        self.assertIn("3 bougies : +15,0 M $", r["all"])
        self.assertIn("1 bougie lue : penche à la baisse", r["hone"])
        self.assertIn("3 bougies : penchent à la hausse", r["hall"])
        self.assertIn("2 bougies : les paris s'équilibrent", r["flat"])

    def test_fan_and_bets_on_the_chart(self):
        r = self.js(r"""
load('passe.js', 'viz.js', 'panels.js'); const Panel = get('Panel'), H = 3600, cs = S.candles, last = cs[cs.length - 1][0], bs = (s, tf) => Math.floor(s / H) * H;
const lt = LTF({serverNow: () => S.now, livePrice: () => 47030, TF_SEC: {'1h': H}, barStart: bs, fmtP: p => String(Math.round(p)), fmtUsdShort: v => (v / 1e6).toFixed(1) + ' M', num: (v, d) => v.toFixed(d)}); ctx.LT = lt;
Object.assign(lt.st, {tf: '1h', optc: S.graphe, mainOpts: {optc: 1, optb: 1, optbMin: 1e5}, data: {candles: cs}});
let pts = [], fills = [], txt = [];
const cx = new Proxy({}, {get: (o, k) => k === 'measureText' ? t => ({width: 6 * String(t).length}) : k in o ? o[k] : (...a) => { if (k === 'moveTo' || k === 'lineTo') pts.push(a); else if (k === 'fill') { fills.push([o.fillStyle, pts]); } else if (k === 'fillText') txt.push(a[0]); else if (k === 'beginPath') pts = []; }, set: (o, k, v) => { o[k] = v; return true; }});
const Y = v => (56000 - v) / 30, P = Object.assign(Object.create(Panel.prototype), {ctx: cx, kind: 'main', rightLimit: 1500, series: {priceToCoordinate: Y}, timeX: t => 1000 + (t - last) / H * 6, th: () => ({font: 'x', bg: '#000'}), placeTag: (t, x, y) => txt.push(t)}), L = {plotW: 1500, xr: 1000, barW: 6, d: {candles: cs, price: 47030}};
P.drawOptCone(L, 700); out.bands = fills.length; const wide = fills[0][1], k = 47030 / S.graphe.spot;
// à la date d'une échéance calculée, le bord de l'éventail est la fourchette du serveur, ramenée au prix en direct
out.cone = S.graphe.cone.filter(c => c[0] < S.now + 3 * D1).map(c => { const x = 1000 + (c[0] / 1000 - last) / H * 6, q = wide.slice(0, wide.length / 2), j = q.findIndex(p => p[0] >= x); if (j < 1) return 0; const a = q[j - 1], b = q[j], y = a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]); return Math.abs(y - Y(c[1] * k)); });
const t1 = S.now + D1, x1 = 1000 + (t1 / 1000 - last) / H * 6; out.tip = clean(P.coneAt(x1, Y(47030)) || ''); out.above = P.coneAt(x1, 5); out.past = P.coneAt(900, Y(47030));
const n = f => { fills = []; P.betHits = []; f(); P.drawOptCone(L, 700); P.drawOptBets(L, 700); return [fills.length, (P.betHits || []).length]; };
out.sol = n(() => { lt.st.symbol = 'SOLUSDT'; }); out.off = n(() => { lt.st.symbol = 'BTCUSDT'; lt.st.mainOpts = {}; }); out.none = n(() => { lt.st.mainOpts = {optc: 1, optb: 1}; lt.st.optc = null; }); out.half = n(() => { lt.st.optc = {cone: [], bets: [], spot: null}; });
lt.st.optc = S.graphe; lt.st.mainOpts = {optb: 1, optbMin: 1e5}; txt = []; P.drawOptBets(L, 700); out.hits = P.betHits.map(h => [h.x, h.y, h.r, clean(h.html)]); out.tags = txt.length;
out.side = P.betHits.map(h => { const c = cs.find(q => Math.abs(1000 + (q[0] - last) / H * 6 - h.x) < 0.01); return !c ? 'sans bougie' : /à la hausse/.test(h.html) ? h.y > Y(c[3]) : /à la baisse/.test(h.html) ? h.y < Y(c[2]) : true; });
lt.st.mainOpts = {optb: 1, optbMin: 5e6}; P.drawOptBets(L, 700); out.big = P.betHits.length;
""")
        self.assertEqual(r["bands"], 2)                                          # huit chances sur dix, puis une sur deux
        self.assertTrue(r["cone"] and max(r["cone"]) < 1.5, r["cone"])           # moins de 1,5 pixel d'écart
        self.assertIn("8 chances sur 10 entre", r["tip"])
        self.assertEqual((r["above"], r["past"]), (None, None))                  # bulle seulement dans l'éventail
        for k in ("sol", "off", "none", "half"):
            self.assertEqual(r[k], [0, 0], k)
        self.assertGreater(len(r["hits"]), 5)
        self.assertTrue(all(x is True for x in r["side"]), r["side"])             # hausse sous la bougie, baisse au-dessus
        self.assertTrue(all("undefined" not in h[3] and "NaN" not in h[3] for h in r["hits"]))
        self.assertLessEqual(r["tags"], 3)
        self.assertLess(r["big"], len(r["hits"]))
        for i, a in enumerate(r["hits"]):                                        # deux losanges ne se couvrent jamais
            for b in r["hits"][:i]:
                self.assertGreater(abs(a[0] - b[0]) + abs(a[1] - b[1]), 0.85 * (a[2] + b[2] - 8))


if __name__ == "__main__":
    unittest.main()
