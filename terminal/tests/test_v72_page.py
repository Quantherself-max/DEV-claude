"""V72 · pages : Idées (radar, plans en cours, trajet du prix, journal), Backtest avec le rapport livré, image d'une idée, panneau de droite,
et dates sous le graphique quand la fenêtre du bas est vide."""
from __future__ import annotations
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from config import Config
from server import App, make_handler
from tests.page_dom import DOM
from tests.test_v69 import BROWSER, PAGE, node, read

ROOT = Path(__file__).resolve().parent.parent
WORDS = r"""
const words = h => String(h).replace(/<svg[\s\S]*?<\/svg>/g, '').replace(/<[^>]*>/g, ' ').replace(/[\u00a0\u202f\s]+/g, ' ').replace(/&#39;/g, "'").replace(/ ([.,)])/g, '$1').trim();
const bad = h => (String(h).match(/[^<>]{0,30}(NaN|undefined|Infinity|\[object)[^<>]{0,30}/) || [''])[0];
"""


class IdeasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + WORDS + r"""
load('viz.js', 'ideas.js'); const I = get('Ideas')._, asked = [], bars = Array.from({length: 40}, (_, i) => [Date.now() - (40 - i) * 36e5, 100 - i * 0.1, 101 - i * 0.1, 99 - i * 0.1, 99.9 - i * 0.1]);
const idea = o => ({id: 'BTCUSDT-1790000000000', kind: 'swing', symbol: 'BTCUSDT', side: 'short', entry: 100, stop: 103, tp1: 97, tp2: 94, rr1: 1, rr2: 2, status: 'active', created: Date.now() - 9 * 36e5, filledAt: Date.now() - 9 * 36e5, rBest: 0.9, rWorst: -0.2, rNow: 0.5, held: 9 * 36e5, image: true, ...o});
const F = {acheteurs: {pts: 6, need: 5, max: 8, lines: [[true, 'crowd', 'La foule est à l\'achat', '64 %'], [null, 'fund', 'Le funding est haut', '']]}, cassure: null};
const sig = o => ({on: true, direction: 'both', symbols: {}, radar: {n: 31, cursor: 1, next: Date.now() + 36e5, facts: {BTCUSDT: F}, waves: {acheteurs: {n: 6, need: 5, coins: [['1000PEPEUSDT', 1], ['SOLUSDT', 2]]}, cassure: {n: 1, need: 6, coins: []}}},
  desk: {pace: {days: 30, sent: 2, cap: 5}, waiting: null, outbox: 0, trades: [idea()]}, ...o});
const LT = LTF({st: {symbol: 'BTCUSDT', cfg: {symbols: ['BTCUSDT', 'SOLUSDT']}, sig: sig(), ov: {symbols: [{symbol: 'BTCUSDT', price: 98.5}]}},
  api: u => { asked.push(u); return u.includes('KO') ? Promise.reject(new Error('panne')) : Promise.resolve({bars, bar: 36e5, to: Date.now(), events: [{kind: 'fill', t: bars[31][0], p: 100, label: 'entrée'}, {kind: 'tp1', t: bars[38][0], p: 97, label: 'objectif 1'}]}); }});
I.set({LT}); const see = k => words(I.part(k)());
out.radar = see('radar'); out.dots = (I.part('radar')().match(/class="idots"[\s\S]*?<\/span>/)[0].match(/class="on"/g) || []).length;
const S = LT.st; S.sig = sig({desk: {...sig().desk, outbox: 2, waiting: {code: 'sources', why: 'elle part dès que son message est complet'}}}); out.wait = see('radar');
S.sig = sig({radar: {n: 31, cursor: 0, state: '12 cryptos lues sur 31', facts: {}, waves: null}}); out.first = see('radar');
S.sig = sig({radar: {n: 31, cursor: 1, next: Date.now() - 6e4, facts: {}, waves: null}}); out.now = see('radar');
S.sig = sig({on: false}); out.off = see('radar'); S.sig = sig({radar: null}); out.fake = see('radar');
S.sig = sig({symbols: {SOLUSDT: {ideas: [{id: 'x', t: Date.now(), side: 1, send: {state: 'missed', text: 'trop tard : le stop a été touché'}}]}}}); out.gone = see('radar');
S.sig = sig(); out.live = see('live'); out.empty = (S.sig = sig({desk: {...sig().desk, trades: []}}), see('live')); out.noTracks = I.part('tracks')(); S.sig = sig();
// le trajet : une lecture par idée, même demandée trois fois ; une panne ne reste pas
out.loading = see('tracks');
(async () => {
  await Promise.all([I.loadPath('A-1', 3e5), I.loadPath('A-1', 3e5), I.loadPath('A-1')]); out.once = asked.length; out.fresh = await I.loadPath('A-1', 3e5); I.paths['A-1'].at -= 4e5; out.old = await I.loadPath('A-1', 3e5); out.again = await I.loadPath('A-1'); out.asks = asked.length;
  await I.loadPath('KO-1'); out.ko = I.paths['KO-1'].error; await I.loadPath('KO-1', 1); await I.loadPath('A-1');
  await I.loadPath(idea().id); const h = I.part('tracks')(); out.tracks = words(h); out.badTrack = bad(h);
  // journal : les idées de l'ancienne règle restent à part
  const old = idea({id: 'BTCUSDT-1', kind: 'div', status: 'closed', result: 'stop', r: -1, endAt: 5, closedAt: 5}), done = idea({id: 'BTCUSDT-2', status: 'closed', result: 'tp2', r: 1.5, endAt: 6, closedAt: 6, held: 7 * 864e5});
  I.set({data: {trades: [idea(), old, done], summary: {expect: {BTCUSDT: {winRate: 0.59, proxy: true}}}}}); out.journal = see('journal'); out.results = see('results');
  I.set({rule: 'all'}); out.all = see('journal'); I.set({rule: 'old'}); out.old2 = see('journal'); I.set({rule: null, open: 'BTCUSDT-2'}); await I.loadPath('BTCUSDT-2'); const d = I.part('journal')(); out.detail = words(d); out.img = d.includes('/api/ideacard.png?id=BTCUSDT-2'); out.badJ = bad(d) || bad(I.part('results')()) || bad(I.part('foot')());
  out.foot = see('foot'); out.held = [4 * 6e4, 30 * 36e5, 9 * 864e5, null].map(I.held); out.tone = [0.03, -0.03, 0.2, -0.2].map(I.tone); I.set({risk: 50}); out.tone50 = [0.009, 0.02].map(I.tone); out.usd = see('results');
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")

    def test_radar_in_words(self):
        r = self.r
        self.assertIn("Une idée part quand au moins 5 cryptos sur 31 donnent le même signal en 3 jours.", r["radar"])
        self.assertRegex(r["radar"], r"Prochaine lecture dans (59|60) min|Prochaine lecture dans 1 h 00")
        self.assertIn("en 3 jours. Lecture en cours.", r["now"])                                # la clôture vient de passer : plus de « Prochaine lecture passé »
        self.assertIn("Vente vague en cours : 6 cryptos", r["radar"])
        self.assertIn("SOL PEPE", r["radar"])                                                   # la plus récente d'abord, sans le « 1000 »
        self.assertIn("Achat 1 sur 6", r["radar"])
        self.assertIn("aucune crypto en ce moment", r["radar"])
        self.assertIn("BTC 6 sur 8 –", r["radar"])
        self.assertEqual(r["dots"], 2)                                                          # deux idées reçues en 30 jours, sur cinq
        self.assertIn("2 messages attendent : Telegram ne répond pas. Rien n'est perdu.", r["wait"])
        self.assertIn("Une idée attend : elle part dès que son message est complet.", r["wait"])
        self.assertIn("Première lecture des 31 cryptos : 12 cryptos lues sur 31.", r["first"])
        self.assertIn("Les idées de trade sont coupées", r["off"])
        self.assertIn("ne se cherchent que sur les vraies données", r["fake"])
        self.assertIn("Idées manquées ▲ Achat SOL", r["gone"])
        self.assertIn("trop tard : le stop a été touché", r["gone"])

    def test_open_ideas_and_their_path(self):
        r = self.r
        self.assertIn("À l'objectif 1 : ferme la moitié et mets le stop à ton entrée. Le reste vise l'objectif 2.", r["live"])
        self.assertIn("+0,5 %", r["live"])                                                      # 1,5 % gagné pour un stop à 3 % : la moitié du risque
        self.assertIn("Aucune idée ouverte", r["empty"])
        self.assertIn("même si elles sont nées terminal éteint", r["empty"])
        self.assertEqual(r["noTracks"], "")
        self.assertIn("Lecture du trajet du prix", r["loading"])
        self.assertEqual((r["once"], r["fresh"], r["old"], r["again"], r["asks"]), (1, False, True, False, 2))
        self.assertEqual(r["ko"], "panne")
        self.assertTrue(r["tracks"].startswith("Le trajet du prix ▼ Vente BTC"), r["tracks"])
        self.assertEqual(r["badTrack"], "")

    def test_journal_keeps_the_two_rules_apart(self):
        r = self.r
        self.assertNotIn("Stop touché", r["journal"].split("Résultats pour")[0].replace("Du stop", ""))
        self.assertIn("+1,5 %", r["journal"])
        self.assertIn("7 jours", r["journal"])
        self.assertIn("100 %", r["results"])                                                    # seule l'idée de la nouvelle règle compte
        self.assertIn("Trop tôt pour juger", r["results"])
        self.assertIn("prévu 59 % (mesuré sur toutes les paires)", r["results"])
        self.assertIn("−1,0 %", r["all"])
        self.assertNotIn("+1,5 %", r["old2"])
        self.assertTrue(r["img"])
        self.assertIn("L'image envoyée sur Telegram", r["detail"])
        self.assertEqual(r["badJ"], "")
        self.assertIn("+75 $", r["usd"])                                                        # 50 $ risqués, 1,5 fois le risque
        self.assertIn("Mesuré sans tricher : 59 % d'idées gagnantes.", r["foot"])

    def test_small_numbers(self):
        self.assertEqual(self.r["held"], ["4 min", "30 h", "9 jours", "–"])
        self.assertEqual(self.r["tone"], ["", "", "up", "dn"])                                  # un résultat affiché « 0,0 % » n'est ni vert ni rouge
        self.assertEqual(self.r["tone50"], ["", "up"])


class SwapTest(unittest.TestCase):
    """Un bloc qui se redessine ne défait pas ce que la personne vient d'y faire (avant : l'image ouverte dans le journal se refermait au bout de 30 secondes)."""

    def test_what_the_reader_did_stays(self):
        r = node(PAGE + DOM + r"""
load('viz.js'); const V = get('VIZ'), seen = () => app.querySelectorAll('details').map(d => +d.open).join(''), pos = () => app.querySelectorAll('.box').map(b => [b.scrollLeft, b.scrollTop]);
const page = (n, extra = '') => `<p>${n}</p>${extra}<details><summary>Plan</summary><details><summary>Message</summary><pre class="box">texte</pre></details></details><details><summary>Plan</summary><p>autre</p></details><details open><summary>Ouvert au départ</summary><img src="a.png"><img src="b.png"></details><div class="box">un</div><div class="box">deux</div>${V.slot({type: 'bars', h: 90, x: [1, 2], y: [n, 2]})}`;
const roll = (e, x, y) => { e.scrollLeft = x; e.scrollTop = y; e.fire('scroll', {}, false); };
(async () => {
  V.swap(app, page(1)); out.start = seen(); out.drawn = app.querySelector('.vz').innerHTML.includes('<svg');
  const D = app.querySelectorAll('details'); D[0].querySelector('summary').click(); D[1].querySelector('summary').click(); D[3].querySelector('summary').click(); await wait(2);
  const [a, b] = app.querySelectorAll('img'); a.naturalWidth = 800; const B = app.querySelectorAll('.box'); roll(B[2], 0, 40); roll(B[0], 5, 70); B[1].scrollTop = 9;
  out.did = seen(); V.swap(app, page(2, '<details><summary>Nouveau</summary>x</details>')); await wait(2);
  out.kept = seen(); out.pos = pos(); const [c, d] = app.querySelectorAll('img'); out.pics = [c === a, d === b, c.isConnected && c.parentNode.tagName]; out.text = txt(app.querySelector('p'));
  V.swap(app, page(3)); await wait(2); out.again = [seen(), pos(), app.querySelectorAll('img')[0] === a];
  V.swap(app, '<p>presque rien</p><div class="box">un</div>'); out.less = pos(); V.swap(app, page(4)); out.back = [seen(), pos()];      // ce qui a disparu puis revient repart de zéro
  app.querySelectorAll('.box')[1].scrollTop = 0; app.querySelector('summary').click(); roll(app.querySelectorAll('.box')[2], 0, 33); V.swap(app, page(5), true); out.fresh = [seen(), pos()];
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual((r["start"], r["drawn"], r["did"]), ("0001", True, "1100"))
        self.assertEqual(r["kept"], "01100")                                             # le nouveau repli fermé, les autres comme avant ; celui ouvert au départ reste refermé
        self.assertEqual(r["pos"], [[5, 70], [0, 0], [0, 40]])                          # seulement ce que la personne a fait défiler
        self.assertEqual(r["pics"], [True, False, "DETAILS"])                            # l'image reçue reste en place ; l'autre, pas encore arrivée, est redemandée
        self.assertEqual((r["text"], r["again"]), ("2", ["1100", [[5, 70], [0, 0], [0, 40]], True]))
        self.assertEqual(r["less"], [[0, 0]])
        self.assertEqual(r["back"], ["0001", [[0, 0], [0, 0], [0, 0]]])
        self.assertEqual(r["fresh"], ["0001", [[0, 0], [0, 0], [0, 0]]])                 # la personne a changé d'onglet ou de filtre : on repart de zéro


class IdeasDetailsTest(unittest.TestCase):
    """Page Idées : chaque calcul refait à la main, et chaque bouton."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + WORDS + r"""
load('viz.js', 'ideas.js'); const I = get('Ideas'), T0 = Date.now(), asked = [], slots = []; rings = []; get('VIZ').slot = o => { slots.push(o); return `<i data-slot="${slots.length}"></i>`; }; get('VIZ').ring = (v, o) => { rings.push([v, o.sub, o.color]); return ''; };
let seq = 0; const idea = o => ({id: 'BTCUSDT-' + ++seq, kind: 'swing', symbol: 'BTCUSDT', side: 'short', entry: 100, stop: 103, tp1: 97, tp2: 94, rr1: 1, rr2: 2, status: 'active', created: T0 - 9 * H1, filledAt: T0 - 9 * H1, rBest: 0.9, rWorst: -0.2, rNow: 0.5, held: 9 * H1, ...o});
const end = (r, result, at, o = {}) => idea({status: 'closed', result, r, endAt: T0 - at * D1, closedAt: T0 - at * D1, ...o});
const sig = (o = {}, desk = {}) => ({on: true, direction: 'both', symbols: {}, radar: {n: 31, cursor: 1, next: T0 + H1, facts: {}, waves: null}, desk: {pace: {days: 30, sent: 2, cap: 5}, waiting: null, outbox: 0, trades: [], ...desk}, ...o});
const LT = LTF({st: {symbol: 'BTCUSDT', cfg: {symbols: ['BTCUSDT', 'SOLUSDT', 'PUMPUSDT']}, sig: sig(), ov: {symbols: [{symbol: 'BTCUSDT', price: 98.5}, {symbol: 'SOLUSDT', price: 51}]}, planHide: [], planShow: [], planOn: false}, api: u => { asked.push(u); return ctx.serve(u); }, livePrice: () => 97});
ctx.serve = () => new Promise(() => {}); I._.set({LT}); const part = k => I._.part(k)(), see = k => words(part(k)), S = LT.st, near6 = v => +v.toFixed(6);
// les comptes : dans l'ordre des sorties, sans les idées annulées ni celles sans résultat
const J = [end(-1, 'stop', 8), end(1.5, 'tp2', 9), end(0.3, 'timeout', 2, {endAt: null}), end(0.5, 'tp1_be', 7), end(-0.4, 'switch', 5), end(0, 'cancelled', 1), end(null, 'tp', 1), idea({r: 3, result: 'tp2'})];
const a = I._.agg(J); out.agg = [a.n, a.w, a.l, a.rate, near6(a.r), near6(a.dd), a.curve.map(near6), near6(a.avgW), near6(a.avgL), a.tp, a.half, a.stop, a.end]; const z = I._.agg([]); out.zero = [z.n, z.rate, z.avgW, z.avgL, z.dd]; out.even = I._.agg([end(0, 'timeout', 1)]).l;
// le verdict : au moins 30 idées, puis la marge d'erreur de la moyenne
const say = (w, l, up = 1, dn = -1) => { I._.set({data: {trades: Array.from({length: w + l}, (_, i) => end(i < w ? up : dn, i < w ? 'tp2' : 'stop', 60 - i)), summary: {}}}); return see('results').match(/Taux de réussite \? (.*?) (Il faut|Moyenne)/)[1] + '|' + (see('results').match(/Moyenne par idée : (.*?)\./) || [])[1]; };
out.verdict = [say(29, 0), say(30, 0), say(26, 14), say(25, 15), say(15, 25), say(14, 26)];
// ce que montre la page des résultats
const D = [...J, end(2, 'tp2', 3, {symbol: 'SOLUSDT', side: 'long'}), idea({mode: 'alerte', verdict: true}), idea({mode: 'alerte', verdict: false})]; I._.set({data: {trades: D, summary: {expect: {BTCUSDT: {winRate: 0.67}, SOLUSDT: {winRate: 0.55, proxy: true}, PUMPUSDT: {winRate: 0.59, proxy: true}}}}});
slots.length = rings.length = 0; out.results = see('results'); const q = slots[0]; out.ring = [Math.round(rings[0][0]), rings[0][1], rings[0][2] === get('VIZ').C.up]; out.curve = [q.series[0].y.map(near6), q.x.length, q.x[0] <= q.x[1], q.x.slice(1).every((x, i) => !i || x >= q.x[i]), clean(q.fmtY(1.5)), clean(q.fmtX(T0, 0)), clean(q.fmtX(T0 - 9 * D1, 1)).slice(0, 26), words(q.tip(1)), q.tip(0)];
const back = t => t.match(/Réel contre backtest \? (.*)$/)[1]; out.back = back(out.results); I._.set({risk: 50}); slots.length = 0; out.usd = see('results'); out.usdCurve = [slots[0].series[0].y.map(near6), clean(slots[0].fmtY(75))]; I._.set({risk: 0}); out.badR = bad(part('results')) || bad(part('journal'));
// radar : ce qui attend, ce qui a été manqué, et les faits
const F = (pts, need) => ({pts, need, max: 8, lines: [[true, 'a', 'La foule est à l\'achat', '64 %'], [false, 'b', 'Funding haut', ''], [null, 'c', 'Bourse', '']]}), coins = n => Array.from({length: n}, (_, i) => ['C' + i + 'USDT', i]);
const missed = (i, t, side, text, state = 'missed') => ({id: i, t: T0 - t * D1, side, send: {state, text}});
const rad = (o, d) => { S.sig = sig(o, d); return see('radar'); }, radarOf = o => ({n: 31, cursor: 1, next: T0 + H1, facts: {}, waves: null, ...o});
out.one = rad({}, {outbox: 1}); out.tele = rad({}, {waiting: {code: 'telegram', why: 'pas de réponse'}}); out.err = rad({radar: radarOf({error: '3 cryptos non lues'})}); out.start = rad({radar: radarOf({cursor: 0, error: 'Binance ne répond pas'})}); out.dir = ['long', 'short', 'both', undefined].map(direction => rad({direction}).match(/Sens de tes trades : (.*?) ·/)[1]);
rad({}, {pace: null}); out.noPace = part('radar').match(/class="idots"[\s\S]*?<\/span>/)[0].replace(/<i class="(\w*)"><\/i>/g, (m, c) => (c ? '1' : '0')).replace(/<[^>]+>/g, '');
rad({radar: radarOf({waves: {acheteurs: {n: 9, need: 5, coins: coins(9)}, cassure: {n: 5, need: 6, coins: coins(7)}}, facts: {SOLUSDT: {acheteurs: F(5, 5), cassure: F(4, 5)}}})}); const R = part('radar'); out.waves = words(R); out.bars = [...R.matchAll(/class="wvb"[\s\S]*?<\/div>/g)].map(m => (m[0].match(/class="on"/g) || []).length); out.ok = [...R.matchAll(/class="(fct[^"]*)" data-help="([^"]*)"/g)].map(m => [m[1], m[2].replace(/&#39;/g, "'").split('\n')]);
out.gone = rad({symbols: {SOLUSDT: {ideas: [missed('1', 1, 1, 'un'), missed('2', 5, -1, 'cinq'), missed('9', 0, 1, 'partie', 'sent')]}, BTCUSDT: {ideas: [missed('3', 3, -1, 'trois'), missed('4', 0.5, 1, 'demi')]}}}).split('Idées manquées')[1].replace(/\d+ \S+/g, '#');
S.sig = null; out.wait = [see('radar'), see('live')];
// en cours : le gain de chaque idée au prix du moment, en part du risque ; une idée en attente ou sans prix ne compte pas
const live = (t, risk = 0) => { S.sig = sig({}, {trades: t}); I._.set({risk}); const w = see('live'); I._.set({risk: 0}); return (w.match(/au prix actuel, (.*?) %? ?▼|au prix actuel, (.*?\$)/) || []).slice(1).find(Boolean) || null; };
const L1 = idea({id: 'A'}), L2 = idea({id: 'B', symbol: 'SOLUSDT', side: 'long', entry: 50, stop: 48, tp1: 52, tp2: 54}), L3 = idea({id: 'C', status: 'pending', entry: 90}), L4 = idea({id: 'E', symbol: 'PUMPUSDT'});
out.live = [live([L1, L2]), live([L1, L2, L3, L4]), live([L1, L2], 50), live([L3]), live([{...L1, mode: 'alerte'}])]; S.data = {symbol: 'BTCUSDT'}; out.livePx = live([L1]); S.data = null; S.sig = sig({}, {trades: [{...L1, kind: 'div'}]}); out.oldFoot = see('live').includes('ferme la moitié');
// journal : filtres, trajet en petit, alertes
const jr = () => part('journal'), N = h => (h.match(/<tr data-id/g) || []).length; I._.set({data: {trades: D, summary: {}}}); out.all = N(jr()); out.alerts = see('journal').match(/avant frais\..*$/)[0];
const mini = o => { I._.set({data: {trades: [idea(o)], summary: {}}}); const h = jr().match(/class="idmc">([\s\S]*?)<\/td>/)[1]; return h.includes('idm') ? [...h.matchAll(/(left|width):([\d.]+)%/g)].map(m => Math.round(m[2] * 100) / 100).concat(words(h.match(/data-help="([^"]*)"/)[1])) : words(h); };
out.mini = [mini({}), mini({solo: true, rr1: 3, rBest: 5, rWorst: -2, status: 'closed', result: 'tp', r: 3}), mini({rBest: -0.1, rWorst: null, rNow: null}), mini({status: 'pending', filledAt: null}), mini({filledAt: null}), mini({status: 'closed', filledAt: null, result: 'cancelled'})];
out.words = [idea({status: 'pending', rNow: null}), idea({}), end(-0.02, 'timeout', 1), end(1.5, 'tp2', 1)].map(t => { I._.set({data: {trades: [t], summary: {}}}); return jr().match(/<td>(?:<span class="tg amb">)?[^<]*(?:<\/span>)?<\/td><td class="r"><b class="\w*">[^<]*/g).pop().replace(/<[^>]*class="([\w ]*)">/g, '[$1]').replace(/<[^>]*>/g, '').replace(/[\u00a0\u202f]/g, ' '); });
// trajet : les traits du plan, les zones de gain et de perte, les moments
const path = (t, p) => { slots.length = 0; I._.paths[t.id] = p; I._.set({data: {trades: [t], summary: {}}, open: t.id}); const h = see('journal'); I._.set({open: null}); return slots[0] || h; }, P = (o = {}) => ({bars: [[1, 1, 1, 1, 1]], bar: H1, to: 777, events: [{kind: 'fill', t: 1, p: 100}, {kind: 'tp1', t: 2, p: 97}, {kind: 'end', t: 3, p: 94}, {kind: 'autre', t: 4, p: 1}], ...o}), C2 = get('VIZ').C;
const form = s => [s.refs.map(x => [x.label, x.y]), s.boxes.map(b => [b.x1 === 777 ? 'maintenant' : b.x1, b.y0, b.y1, b.color === C2.up]), s.marks.map(m => [m.x, m.color === '#fff' ? 'blanc' : m.color === C2.up])];
out.path = [form(path(idea({}), P())), form(path({...end(-1, 'stop', 1), endAt: 555}, P())), form(path(idea({solo: true, filledAt: null}), P({levels: {entry: 10, stop: 9, tp1: 13}}))), path(idea({}), {error: 'site en panne'}).includes('Trajet indisponible site en panne')]; out.pathTp = form(path({...end(1.5, 'tp2', 1), closedAt: 444, endAt: null}, P()))[1][0][0];
// en bas : les derniers messages d'abord, et ceux qui ne sont pas partis
I._.set({data: {trades: [], summary: {expect: {A: {winRate: 0.7}, B: {winRate: 0.59, proxy: true}}}}}); out.foot = see('foot');
console.log(JSON.stringify(out)); process.exit(0);
""", timeout=90)

    def test_counts(self):
        r = self.r
        self.assertEqual(r["agg"], [5, 3, 2, 60, 0.9, 1.0, [1.5, 0.5, 1.0, 0.6, 0.9], 0.766667, -0.7, 1, 1, 1, 2])
        self.assertEqual((r["zero"], r["even"]), ([0, None, None, None, 0], 1))
        self.assertEqual(r["verdict"], ["Trop tôt pour juger|None".replace("None", "undefined"), "Avantage confirmé|+1,00 %", "Avantage confirmé|+0,30 %", "Pas mieux que le hasard, pour l'instant|+0,25 %",
                                        "Pas mieux que le hasard, pour l'instant|−0,25 %", "Perd de l'argent|−0,30 %"])

    def test_results(self):
        r = self.r
        self.assertEqual(r["ring"], [67, "4 sur 6", True])
        self.assertIn("Trop tôt pour juger Il faut une trentaine d'idées terminées", r["results"])
        self.assertIn("33 % 17 % 33 % 17 % Dernier objectif 2 Objectif 1, puis entrée 1 Durée écoulée 2 Stop 1", r["results"])
        self.assertIn("Quand ça gagne +1,1 % Quand ça perd −0,7 %", r["results"])
        self.assertIn("+2,9 % 1 % du capital risqué par idée Pire baisse −1,0 % Idées terminées 6", r["results"])
        self.assertIn("Par paire BTC 60 % de réussite sur 5 +0,9 % SOL 100 % de réussite sur 1 +2,0 %", r["results"])
        self.assertIn("Par sens Achats 100 % de réussite sur 1 +2,0 % Ventes 60 % de réussite sur 5 +0,9 %", r["results"])
        self.assertEqual(r["curve"], [[0, 1.5, 0.5, 1.0, 0.6, 2.6, 2.9], 7, True, True, "+1,5 %", "Départ", "Vente BTC, sortie le " + r["curve"][6][21:], "Objectif 2 atteint +1,5 %", ""])
        self.assertEqual(r["back"], "BTC prévu 67 % 60 % SOL prévu 55 % (mesuré sur toutes les paires) 100 % PUMP prévu 59 % (mesuré sur toutes les paires) –")
        self.assertIn("+145 $ 50 $ risqués par idée Pire baisse −50 $", r["usd"])
        self.assertEqual((r["usdCurve"], r["badR"]), ([[0, 75, 25, 50, 30, 130, 145], "+75 $"], ""))

    def test_radar(self):
        r = self.r
        self.assertIn("Un message attend : Telegram ne répond pas.", r["one"])
        self.assertNotIn("Une idée attend", r["tele"])                                          # déjà dit par les messages en attente
        self.assertIn("Dernière lecture incomplète : 3 cryptos non lues. Nouvel essai chaque minute.", r["err"])
        self.assertIn("Première lecture des 31 cryptos : Binance ne répond pas.", r["start"])
        self.assertNotIn("incomplète", r["start"])
        self.assertEqual(r["dir"], ["achats seulement", "ventes seulement", "achats et ventes", "achats et ventes"])
        self.assertEqual((r["noPace"], r["bars"]), ('class="idots" title="0 idée(s) reçue(s) en 30 jours, 5 au plus">00000', [5, 5]))
        self.assertIn("vague en cours : 9 cryptos C8 C7 C6 C5 C4 C3 C2 + 2", r["waves"])
        self.assertIn("5 sur 6 C6 C5 C4 C3 C2 C1 C0 Faits réunis", r["waves"])
        self.assertEqual(r["ok"], [["fct ok", ["✓ La foule est à l'achat (64 %)", "✕ Funding haut", "? Bourse (pas lu)"]], ["fct", ["✓ La foule est à l'achat (64 %)", "✕ Funding haut", "? Bourse (pas lu)"]]])
        self.assertEqual(r["gone"].split(" Sens")[0], " ▲ Achat BTC # demi ▲ Achat SOL # un ▼ Vente BTC # trois")      # les trois dernières, la plus récente d'abord
        self.assertEqual([len(x) > 5 and "undefined" not in x for x in r["wait"]], [True, True])

    def test_open_now(self):
        r = self.r
        self.assertEqual(r["live"], ["sur ton capital +1,0", "sur ton capital +1,0", "en tout +50 $", None, None])      # +1,5 % pour un stop à 3 %, et +2 % pour un stop à 4 %
        self.assertEqual((r["livePx"], r["oldFoot"]), ("sur ton capital +1,0", False))          # paire affichée : son prix en direct

    def test_journal(self):
        r = self.r
        self.assertEqual(r["all"], 9)
        self.assertTrue(r["alerts"].endswith("2 alertes de prudence en plus, dont 1 juste."), r["alerts"])
        self.assertEqual(r["mini"][0], [26.67, 6.67, 33.33, 30, 33.33, 50, "Au mieux +0,9 %, au pire −0,2 %, maintenant +0,5 %. À gauche le stop, à droite l'objectif, le trait : ton entrée."])
        self.assertEqual(r["mini"][1][:7], [0, 25, 25, 75, 25, 100, "Au mieux +5,0 %, au pire −2,0 %, fin +3,0 %. À gauche le stop, à droite l'objectif, le trait : ton entrée."])
        self.assertEqual(r["mini"][2], [33.33, 0, 33.33, 0, 33.33, "Au mieux −0,1 %, au pire 0,0 %. À gauche le stop, à droite l'objectif, le trait : ton entrée."])
        self.assertEqual(r["mini"][3:], ["ordre pas encore exécuté", "vient de partir", "pas de trajet"])
        self.assertEqual(r["words"], ["[tg amb]En attente[r][muted]–", "[tg amb]En cours[r][up]+0,5 %", "Durée écoulée[r][]0,0 %", "Objectif 2 atteint[r][up]+1,5 %"])

    def test_path(self):
        r = self.r
        two = [["Entrée", 100], ["Stop", 103], ["Objectif 1", 97], ["Objectif 2", 94]]
        self.assertEqual(r["path"][0], [two, [["maintenant", 100, 94, True], ["maintenant", 100, 103, False]], [[1, "blanc"], [2, True], [3, False]]])
        self.assertEqual(r["path"][1], [two, [[555, 100, 94, True], [555, 100, 103, False]], [[1, "blanc"], [2, True], [3, False]]])
        self.assertEqual(r["path"][2][:2], [[["Entrée", 10], ["Stop", 9], ["Objectif", 13]], []])      # ancienne règle : un seul objectif ; ordre pas encore exécuté : pas de zone
        self.assertEqual((r["path"][3], r["pathTp"]), (True, 444))
        self.assertIn("Mesuré sans tricher : 59 % d'idées gagnantes.", r["foot"])


class TabsAndFoldsTest(unittest.TestCase):
    """Sur téléphone, la barre d'onglets défilée à la main ne revient pas toute seule ; le détail du TPO reste ouvert (avant : au bout de 20 secondes, tout se remettait au départ)."""

    def bar(self, file, name, attr, other, change):
        r = node(PAGE + DOM + r"""
const free = {}; load('viz.js', '%s'); const P = get('%s'), LT = LTF({api: u => new Promise((ok, no) => { free[u.split('?')[0].slice(5)] = [ok, no]; }), showErr: e => { throw e; }}); ctx.window = Object.assign(ctx.window || {}, {scrollTo() {}}); ctx.setInterval = () => 0; ctx.clearInterval = () => {}; ctx.setTimeout = () => 0; ctx.clearTimeout = () => {};
// un écran étroit : la barre est plus large que lui, et chaque onglet a sa place
const size = (k, f) => Object.defineProperty(Elem.prototype, k, {get: f, set() {}, configurable: true}), rank = e => e.parentNode.children.indexOf(e);
size('clientWidth', () => 300); size('offsetWidth', () => 100); size('scrollWidth', function () { return this.classList.contains('tabs') ? 700 : 300; }); size('offsetLeft', function () { return 140 * rank(this); });
const bar = () => app.querySelector('.tabs');
(async () => {
  P.init(LT, app); P.show(); out.tabs = bar().children.length; out.start = bar().scrollLeft; bar().scrollLeft = 333; bar().fire('scroll', {}, false);
  const w = app.querySelector('[data-part="head"]').writes; %s await wait(2); out.drawn = app.querySelector('[data-part="head"]').writes - w; out.kept = bar().scrollLeft;
  tap('[data-%s="%s"]'); const on = bar().querySelector('.on'); out.on = on.dataset['%s']; out.moved = bar().scrollLeft - 140 * rank(on); P.hide(); console.log(JSON.stringify(out)); process.exit(0);
})();
""" % (file, name, change, attr, other, attr))
        self.assertGreaterEqual(r["tabs"], 5)
        self.assertGreaterEqual(r["drawn"], 1)                                                   # la barre a bien été redessinée…
        self.assertEqual((r["start"], r["kept"]), (-100, 333))                                   # … sans revenir au premier onglet
        self.assertEqual((r["on"], r["moved"]), (other, -100))                                   # un autre onglet choisi : il est amené au milieu de l'écran

    def test_macro(self):
        self.bar("macro.js", "Macro", "mtab", "market", "free.macroweeks[0]({current: '2026-12-21', weeks: [{week: '2026-12-21', current: true}]}); free.macromonths[0]({current: '2026-12', months: [{month: '2026-12', label: 'décembre 2026'}]}); free.macroweek[1](Error('panne'));")

    def test_options(self):
        self.bar("options.js", "Opt", "otab", "amplitude", "free.options[1](Error('panne'));")

    def test_tpo_detail(self):
        r = node(PAGE + DOM + r"""
const any = new Proxy(function () {}, {get: (t, k) => k === Symbol.toPrimitive ? () => 0 : k === Symbol.iterator ? undefined : any, apply: () => any, construct: () => any}); Elem.prototype.getContext = () => any;
Object.assign(ctx, {LightweightCharts: any, Panel: {TH: {nuit: {}}, prototype: {}}, requestAnimationFrame: () => 1, cancelAnimationFrame() {}, ResizeObserver: class { observe() {} disconnect() {} }}); ctx.window = Object.assign(ctx.window || {}, {addEventListener() {}, devicePixelRatio: 1}); let again = null; ctx.setInterval = f => { again = f; return 1; }; ctx.clearInterval = () => {};
load('viz.js', 'tpo.js'); const T = get('TPO'); let n = 0, rate = 0.62;
const study = () => ({symbol: 'BTCUSDT', from: '2019-09-08', to: '2026-12-24', n: 2600 + n, poc: {rate, control: 0.6}, summary: [{verdict: 'hasard', text: 'Le POC <n\'attire pas>'}, {verdict: 'net', text: 'Autre mesure'}]});
const LT = LTF({st: {symbol: 'BTCUSDT', tpoOpts: {kind: 'D'}, tpoGroups: {}, theme: 'nuit'}, serverOld: () => false, quiet: () => false, savePrefs() {}, once: async () => ({ready: true, symbol: 'BTCUSDT', sessions: [], study: study()})});
(async () => {
  T.init(LT, app); T.show(); await wait(5); if (/indisponible/.test(txt(app.querySelector('.tpomsg')))) throw Error(txt(app.querySelector('.tpomsg'))); const box = () => app.querySelector('.tpostudybody'), fold = () => box().querySelector('details'); out.first = txt(box()); out.shut = fold().open;
  fold().querySelector('summary').click(); await wait(2); rate = 0.7; n = 1; await again(); await wait(2); out.second = txt(box()); out.open = fold().open; out.items = fold().querySelectorAll('li').map(txt); T.hide();
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertIn("62", r["first"])
        self.assertEqual((r["shut"], r["open"]), (False, True))                                  # ouvert par la personne : il le reste
        self.assertIn("70", r["second"])
        self.assertEqual(r["items"], ["≈ hasard Le POC <n'attire pas>", "mesuré Autre mesure"])


class IdeasClicksTest(unittest.TestCase):
    """Page Idées montée en entier dans un mini-navigateur : chaque bouton, chaque filtre, le clavier, les pannes et les rafraîchissements."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + DOM + r"""
load('viz.js', 'ideas.js'); const I = get('Ideas'), T0 = Date.now(), calls = [], did = [], late = [], dropped = []; let serve, wNow = 0.5;
ctx.setTimeout = (f, ms) => ms >= 1000 ? (late.push([f, ms]), 'L' + late.length) : setTimeout(f, ms); ctx.clearTimeout = i => { dropped.push(i); clearTimeout(i); }; ctx.location = {hash: ''}; ctx.Desk = {setTab: x => did.push('paire ' + x)};
const idea = (id, o) => ({id, kind: 'swing', symbol: 'BTCUSDT', side: 'short', entry: 100, stop: 103, tp1: 97, tp2: 94, rr1: 1, rr2: 2, status: 'active', created: T0 - 9 * H1, filledAt: T0 - 9 * H1, rBest: 0.9, rWorst: -0.2, held: 9 * H1, mode: 'moyen', story: {result: ['Résumé ' + id], lesson: [], events: [{t: T0 - 9 * H1, text: 'Envoyée'}, {text: 'Prix 97'}], plan: ['Entrée à 100'], why: ['Foule à l\'achat']}, ...o});
const end = (id, r, result, days, o) => idea(id, {status: 'closed', result, r, endAt: T0 - days * D1, closedAt: T0 - days * D1, ...o});
const S2 = {symbol: 'SOLUSDT'}, OLD = {kind: 'div'};
const trades = () => [idea('en cours', {rNow: wNow, image: true, text: 'Message <envoyé>'}), end('n1', 1.5, 'tp2', 9), end('n2', -1, 'stop', 8), end('n3', 2, 'tp2', 3, S2), end('annulée', 0, 'cancelled', 4, {...OLD, filledAt: null}),
  ...Array.from({length: 14}, (_, i) => end('v' + i, i % 3 ? -1 : 3, i % 3 ? 'stop' : 'tp', 40 - i, {...OLD, solo: true, ...(i < 4 ? S2 : {})})), idea('alerte', {mode: 'alerte', verdict: true})];
const NORMAL = u => u === '/api/history' ? {trades: trades(), summary: {n: 17, expect: {}}} : u === '/api/alerts' ? {log: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(i => ({t: T0 / 1000 - 3600 * (11 - i), text: '\n  \nMessage ' + i + '\nsuite', sent: i !== 9}))} : u === '/api/signals' ? {symbols: {}}
  : {bars: [[T0 - 2 * H1, 100, 101, 99, 100], [T0 - H1, 100, 101, 97, 98]], bar: H1, to: T0, events: [{kind: 'fill', t: T0 - 2 * H1, p: 100, label: 'Entrée'}], levels: {entry: 100, stop: 103, tp1: 97, tp2: 94}};
serve = NORMAL; const desk = {pace: {days: 30, sent: 2, cap: 5}, waiting: null, outbox: 0, trades: []}, sigOf = d => ({on: true, direction: 'both', symbols: {}, radar: null, desk: {...desk, ...d}});
const LT = LTF({st: {symbol: 'BTCUSDT', cfg: {symbols: ['BTCUSDT', 'SOLUSDT', 'PUMPUSDT']}, sig: sigOf({trades: [idea('en cours', {rNow: 0.5})]}), ov: {symbols: [{symbol: 'BTCUSDT', price: 98.5}]}, planHide: [], planShow: [], planOn: true}, api: async u => { calls.push(u); return serve(u); }, livePrice: () => 97, planVisible: t => !LT.st.planHide.includes(t.id) && (LT.st.planShow.includes(t.id) || t.status !== 'closed'),
  openSettings: k => did.push('réglages ' + k), syncSoon: () => did.push('synchro'), savePrefs: () => did.push('préférences'), syncAllTools: () => did.push('graphiques'), showErr: (e, w) => did.push('erreur ' + w)});
const part = k => app.querySelector(`[data-part="${k}"]`), rows = () => app.querySelectorAll('tr[data-id]').map(t => t.dataset.id), on = a => app.querySelectorAll(`[data-${a}].on`).map(b => b.dataset[a]).join(), did_ = () => did.splice(0), calls_ = () => calls.splice(0), again = async () => { late.pop()[0](); await wait(2); }, heads = () => part('results').querySelectorAll('h3').map(txt);
(async () => {
  I.init(LT, null); I.init(LT, app); I.onSignals(); late.length = 0; out.before = [app.innerHTML, calls.length];
  const slow = {}; serve = u => u.includes('trade?') ? NORMAL(u) : new Promise(r => { slow[u] = () => r(NORMAL(u)); }); I.show(); out.wait = [txt(part('results')), txt(part('journal')), on('pair'), app.querySelectorAll('[data-rule]').length]; out.asked = calls_().sort();
  slow['/api/alerts'](); slow['/api/signals'](); await wait(2); out.still = txt(part('results')); slow['/api/history'](); await wait(4); serve = NORMAL;
  out.first = [rows(), on('rule'), on('res'), on('pair'), late.map(x => x[1])]; out.foot = part('foot').querySelectorAll('.idlog').map(x => [txt(x.querySelector('span')), x.querySelector('.ss').getAttribute('title')]);
  // la règle, le résultat, la paire, « Voir plus » : chaque filtre remet la liste à douze lignes
  tap('[data-rule="old"]'); out.old = [rows().length, on('rule'), txt(app.querySelector('[data-more]'))]; tap('[data-more]'); out.more = [rows().length, app.querySelector('[data-more]')]; tap('[data-res="loss"]'); out.loss = rows().length; tap('[data-res="win"]'); out.win = rows(); tap('[data-res="none"]'); out.none = [rows(), on('res')]; tap('[data-res="all"]'); out.reset = rows().length;
  tap('[data-more]'); tap('[data-rule="all"]'); out.ruleAll = rows().length; out.headsAll = heads(); tap('[data-more]'); tap('[data-pair="SOLUSDT"]'); out.sol = [rows(), on('pair'), heads(), part('results').querySelectorAll('.c6').length, part('results').querySelectorAll('.c4').length]; tap('[data-pair="PUMPUSDT"]'); out.pump = [txt(part('results')), txt(part('journal')), app.querySelectorAll('[data-res]').length]; tap('[data-pair="all"]'); tap('[data-rule="new"]'); out.news = rows();
  // une ligne : son trajet n'est lu qu'une fois ; une réponse qui arrive trop tard ne change rien
  calls_(); tap('tr[data-id="n1"]'); const det = () => app.querySelectorAll('.iddet').length, hot = id => app.querySelector(`tr[data-id="${id}"]`); out.open = [det(), txt(part('journal').querySelector('.idc')), hot('n1').className, hot('n1').getAttribute('aria-expanded'), hot('n2').getAttribute('aria-expanded')]; await wait(2);
  out.read = [calls_(), !!app.querySelector('.idc svg'), app.querySelectorAll('.iddet h4').map(txt), app.querySelectorAll('.iddet .idimg').length, app.querySelectorAll('.iddet .idp').length]; tap('tr[data-id="n1"]'); out.shut = [det(), hot('n1').className]; tap('tr[data-id="n1"]'); await wait(2); out.twice = [det(), calls_()];
  let free; serve = u => new Promise(r => { free = () => r(NORMAL(u)); }); tap('tr[data-id="n2"]'); tap('tr[data-id="n1"]'); let w = part('journal').writes; free(); await wait(2); out.late = [part('journal').writes - w, hot('n1').className]; tap('tr[data-id="n3"]'); serve = NORMAL; w = part('journal').writes; I.hide(); free(); await wait(2); out.gone = part('journal').writes - w; I.show(); await wait(4); calls_();
  // au clavier
  const key = (e, k) => e.fire('keydown', {key: k}).prevented; tap('[data-rule="new"]'); out.keys = [key(hot('n1'), 'a'), det(), key(hot('n1'), 'Enter'), hot('n1').className, key(hot('n1'), ' '), hot('n1').className, key(hot('n1').children[0], 'Enter'), det()]; await wait(2);
  // l'image dépliée reste dépliée et en place quand le journal se redessine ; le texte défilé aussi
  tap('tr[data-id="en cours"]'); await wait(2); const F = () => app.querySelectorAll('.iddet details'); F().forEach(d => d.querySelector('summary').click()); const pic = app.querySelector('.idimg'), msg = app.querySelector('.idp'); out.pic = [pic.src, txt(msg)]; pic.naturalWidth = 900; msg.scrollTop = 44; msg.fire('scroll', {}, false);
  wNow = 0.62; w = part('journal').writes; await again(); out.stay = [part('journal').writes > w, F().map(d => d.open), app.querySelector('.idimg') === pic, app.querySelector('.idp').scrollTop, txt(hot('en cours')).includes('+0,6 %')]; w = ['head', 'radar', 'results', 'journal', 'foot'].map(k => part(k).writes); await again(); out.quiet = ['head', 'radar', 'results', 'journal', 'foot'].map((k, i) => part(k).writes - w[i]);
  tap('tr[data-id="n1"]'); await wait(2); out.other = F().map(d => d.open); tap('tr[data-id="n1"]');
  // « Voir » : la bonne paire, l'idée dessinée même si elle était masquée
  did_(); const see = async (id, o) => { Object.assign(LT.st, {symbol: 'BTCUSDT', planHide: [], planShow: [], planOn: true}, o); ctx.location.hash = ''; if (id !== 'en cours') tap(`tr[data-id="${id}"]`); await wait(2); app.querySelectorAll(`[data-see="${id}"]`).pop().click(); if (id !== 'en cours') tap(`tr[data-id="${id}"]`); return [ctx.location.hash, LT.st.planHide.join(), LT.st.planShow.join(), LT.st.planOn, did_().join()]; };
  out.see = [await see('en cours'), await see('en cours', {planHide: ['x', 'en cours']}), await see('en cours', {planOn: false}), await see('n3'), await see('n1', {planShow: ['n1']}), await see('n1', {planShow: ['n1'], planOn: false})]; app.querySelector('[data-see]').dataset.see = 'inconnue'; ctx.location.hash = ''; tap('[data-see]'); out.unknown = [ctx.location.hash, did_()];
  tap('[data-set]'); out.set = did_();
  // le risque en dollars
  const risk = v => { const e = app.querySelector('#idRisk'); e.value = v; ctx.document.activeElement = e; e.fire('change'); return [txt(app.querySelector('.idsum small')), store['lt.histRiskUsd'], app.querySelector('#idRisk').value, ctx.document.activeElement === e]; }; out.risk = ['12,5', '50', '-3', 'abc'].map(risk); out.sync = did_(); app.querySelector('h1').fire('change'); out.noSync = did_();
  const E = app.querySelector('#idRisk'); ctx.document.activeElement = E; wNow = 0.9; w = [part('results').writes, part('journal').writes]; await again(); out.typing = [part('results').writes - w[0], part('journal').writes - w[1]]; tap('[data-rule="all"]'); out.typed = part('results').writes - w[0]; ctx.document.activeElement = app;
  // pannes : une partie en erreur n'arrête pas les autres, une lecture ratée garde ce qui était affiché
  LT.st.sig = {...sigOf(), get on() { throw Error('boum'); }}; I.onSignals(); out.broken = [txt(part('radar')), txt(part('live')).slice(0, 8), did_()]; LT.st.sig = sigOf({trades: [1, 2, 3, 4, 5].map(i => idea('o' + i, {}))}); calls_(); I.onSignals(); await wait(3); out.trail = [calls_(), part('paths').querySelectorAll('h4').length, !!part('paths').querySelector('svg')]; I.onSignals(); await wait(2); out.trail2 = calls_();
  serve = u => u === '/api/history' ? Promise.reject(Error('le terminal ne répond pas')) : NORMAL(u); w = rows().length; await again(); out.kept = rows().length === w; serve = u => u === '/api/history' ? NORMAL(u) : Promise.reject(Error('panne')); await again(); out.alone = [rows().length === w, part('foot').querySelectorAll('.idlog').length];
  const n = calls.length, f = late[late.length - 1][0]; I.hide(); f(); await wait(2); out.hidden = [calls.length - n, dropped.includes('L' + late.length)]; LT.st.cfg = null; I.show(); out.noCfg = app.querySelectorAll('[data-pair]').length;
  console.log(JSON.stringify(out)); process.exit(0);
})().catch(e => { console.error(e.stack); process.exit(1); });
""", timeout=90)

    def test_first_reading(self):
        r = self.r
        self.assertEqual(r["before"], ["", 0])
        self.assertEqual(r["wait"], ["Lecture du journal…", "", "all", 0])
        self.assertEqual(r["asked"][:3], ["/api/alerts", "/api/history", "/api/history/trade?id=en%20cours"])
        self.assertEqual(r["still"], "Lecture du journal…")
        self.assertEqual(r["first"], [["en cours", "n1", "n2", "n3"], "new", "all", "all", [30000]])      # la nouvelle règle dès qu'elle a une idée terminée
        self.assertEqual(r["foot"], [[f"Message {i}", "pas parti" if i == 9 else "reçu"] for i in range(10, 2, -1)])

    def test_filters(self):
        r = self.r
        self.assertEqual(r["old"], [12, "old", "Voir plus (3)"])
        self.assertEqual((r["more"], r["loss"], r["win"]), ([15, None], 9, ["v0", "v3", "v6", "v9", "v12"]))
        self.assertEqual((r["none"], r["reset"], r["ruleAll"]), ([["annulée"], "none"], 12, 12))
        self.assertEqual([h for h in r["headsAll"] if h.startswith("Par")], ["Par paire", "Par sens"])
        self.assertEqual(r["sol"], [["n3", "v0", "v1", "v2", "v3"], "SOLUSDT", ["Taux de réussite", "Résultat cumulé", "Par sens"], 1, 1])
        self.assertEqual(r["pump"][0], "Pas encore d'idée terminée sur PUMPIci : ton taux de réussite, la courbe de résultat et le détail de chaque idée.")
        self.assertEqual((r["pump"][1], r["pump"][2]), ("JournalAucune idée envoyée pour l'instant", 0))
        self.assertEqual(r["news"], ["en cours", "n1", "n2", "n3"])

    def test_a_row(self):
        r = self.r
        self.assertEqual(r["open"], [1, "Lecture du trajet du prix…", "on", "true", "false"])
        self.assertEqual(r["read"], [["/api/history/trade?id=n1"], True, ["Ce qui s'est passé", "Plan", "Pourquoi cette idée"], 0, 0])      # ni image, ni message, ni leçon : rien d'affiché à leur place
        self.assertEqual((r["shut"], r["twice"]), ([0, ""], [1, []]))
        self.assertEqual((r["late"], r["gone"]), ([0, "on"], 0))
        self.assertEqual(r["keys"], [False, 0, True, "on", True, "", False, 0])

    def test_what_is_open_stays_open(self):
        r = self.r
        self.assertEqual(r["pic"], ["/api/ideacard.png?id=en%20cours", "Message <envoyé>"])
        self.assertEqual(r["stay"], [True, [True, True, True], True, 44, True])
        self.assertEqual(r["quiet"], [0, 0, 0, 0, 0])                                   # rien n'a changé : rien n'est redessiné
        self.assertEqual(r["other"], [False])                                           # une autre idée s'ouvre repliée

    def test_buttons(self):
        r = self.r
        same, drawn = ["#/desk", "", "", True, ""], "préférences,graphiques"
        self.assertEqual(r["see"], [same, ["#/desk", "x", "en cours", True, drawn], ["#/desk", "", "en cours", True, drawn], ["#/desk", "", "n3", True, "paire SOLUSDT," + drawn],
                                    ["#/desk", "", "n1", True, ""], ["#/desk", "", "n1", True, drawn]])
        self.assertEqual((r["unknown"], r["set"]), (["", []], ["réglages ideas"]))
        pct = "1 % du capital risqué par idée"
        self.assertEqual(r["risk"], [["12,50 $ risqués par idée", "12.5", "12.5", False], ["50 $ risqués par idée", "50", "50", False], [pct, "0", "", False], [pct, "0", "", False]])
        self.assertEqual((r["sync"], r["noSync"]), (["synchro"] * 4, []))
        self.assertEqual((r["typing"], r["typed"]), ([0, 0], 1))                        # on écrit dans le champ : la page ne le redessine pas dessous

    def test_failures(self):
        r = self.r
        self.assertEqual(r["broken"], ["Cette partie a rencontré une erreurboum", "En cours", ["erreur page Idées"]])
        self.assertEqual(r["trail"], [[f"/api/history/trade?id=o{i}" for i in range(1, 5)], 4, True])
        self.assertEqual((r["trail2"], r["kept"], r["alone"]), ([], True, [True, 8]))
        self.assertEqual((r["hidden"], r["noCfg"]), ([0, True], 1))


class IdeasEdgesTest(unittest.TestCase):
    """Page Idées : ce qui ne doit pas s'afficher, les séries perdantes, chaque paire à part, une relecture ratée."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + DOM + r"""
store['lt.histRiskUsd'] = '40'; load('viz.js', 'ideas.js'); const I = get('Ideas'), V = get('VIZ'), C = V.C, T0 = Date.now(), late = [], slots = [], rings = [], slot = V.slot, ring = V.ring;
V.slot = o => { slots.push(o); return slot(o); }; V.ring = (v, o) => { rings.push([Math.round(v), o.color === C.up ? 'vert' : o.color === C.warn ? 'orange' : o.color]); return ring(v, o); };
ctx.setTimeout = (f, ms) => ms >= 1000 ? (late.push(f), 'L' + late.length) : setTimeout(f, ms); ctx.clearTimeout = clearTimeout; ctx.location = {hash: ''};
const idea = (id, o) => ({id, kind: 'swing', symbol: 'BTCUSDT', side: 'short', entry: 100, stop: 103, tp1: 97, tp2: 94, rr1: 1, rr2: 2, status: 'active', created: T0 - 9 * H1, filledAt: T0 - 9 * H1, rBest: 0.9, rWorst: -0.2, rNow: 0.5, held: 9 * H1, mode: 'moyen', story: {}, ...o});
const end = (id, r, result, days, o) => idea(id, {status: 'closed', result, r, endAt: T0 - days * D1, closedAt: T0 - days * D1, ...o}), SOL = {symbol: 'SOLUSDT', side: 'long', entry: 50, stop: 48, tp1: 52, tp2: 54}, PUMP = {symbol: 'PUMPUSDT'}, OLD = {kind: 'div'};
let trades = [], signals = {}, expect = {}, path = null;
const serve = u => u === '/api/history' ? {trades, summary: {expect}} : u === '/api/alerts' ? {log: []} : u === '/api/signals' ? {symbols: signals} : path || Promise.reject(Error('pas lu'));
const desk = {pace: {days: 30, sent: 1, cap: 3}, waiting: null, outbox: 0, trades: []}, radar = {n: 31, cursor: 1, next: T0 + H1, facts: {}, waves: null}, sigOf = (d, o) => ({on: true, direction: 'both', symbols: {}, radar, desk: {...desk, ...d}, ...o});
const LT = LTF({st: {symbol: 'BTCUSDT', cfg: {symbols: ['BTCUSDT', 'SOLUSDT', 'PUMPUSDT']}, sig: null, ov: {symbols: [{symbol: 'BTCUSDT', price: 98.5}, {symbol: 'SOLUSDT', price: 51}]}, planHide: [], planShow: [], planOn: true}, api: async u => serve(u), livePrice: () => 97, syncSoon: () => {}, showErr: (e, w) => { (out.errors = out.errors || []).push(w + ' : ' + e.message); }});
const part = k => app.querySelector(`[data-part="${k}"]`), rows = () => app.querySelectorAll('tr[data-id]').map(t => t.dataset.id), on = a => app.querySelectorAll(`[data-${a}].on`).map(b => b.dataset[a]).join(), again = async t => { if (t) trades = t; late.pop()(); await wait(3); }, say = k => txt(part(k)), card = t => { const c = part('results').querySelectorAll('.cd').find(x => txt(x.querySelector('h3')) === t); return c ? txt(c).slice(t.length) : null; }, cls = s => app.querySelector(s).className;
(async () => {
  // rien n'est lu, puis tout l'est : la page le dit, et le risque choisi la dernière fois est revenu
  trades = [end('n1', 1.5, 'tp2', 9)]; I.init(LT, app); I.show(); out.empty = [say('radar'), say('live')]; await wait(3); out.risk = txt(app.querySelector('.idsum')); out.one = [on('rule'), rings.pop(), cls('.idsum .num')]; app.querySelector('#idRisk').value = ''; app.querySelector('#idRisk').fire('change');
  // une seule idée, gagnante : aucune baisse ; puis une série perdante : orange, rouge, et la pire baisse
  out.win = [txt(app.querySelector('.idsum')), rings.pop()]; await again([end('n1', -1, 'stop', 9), end('n2', -1, 'stop', 8), end('n3', 0.5, 'tp1_be', 7, SOL)]); out.lose = [txt(app.querySelector('.idsum')), rings.pop(), cls('.idsum .num')];
  const q = slots.pop(); out.tips = [1, 2, 3].map(i => [clean(q.fmtX(q.x[i], i)).replace(/ le .*/, ''), txt({children: [], get textContent() { return q.tip(i).replace(/<[^>]*>/g, ' '); }}).replace(/\s+/g, ' ').trim(), q.tip(i).includes(C.up)]);
  // sans aucun gain (ou aucune perte), la barre reste vide au lieu de se tromper
  await again([end('n1', -1, 'stop', 9), end('n2', -0.5, 'timeout', 8)]); const bars = () => part('results').querySelectorAll('.hr').map(b => [txt(b.querySelector('.hl')), txt(b.querySelector('.hv2')), +b.querySelector('i').getAttribute('style').match(/width:([\d.]+)%/)[1]]); out.bars = bars().slice(0, 2);
  // règle montrée au départ : la nouvelle seulement quand elle a une idée vraiment terminée
  const old = [end('v1', 3, 'tp', 20, {...OLD, solo: true}), end('v2', -1, 'stop', 19, {...OLD, ...SOL, solo: true})]; await again([idea('en cours', {}), ...old]); out.rule = [[on('rule'), rows()]]; await again([end('nulle', 0, 'cancelled', 3, {filledAt: null}), ...old]); out.rule.push([on('rule'), rows().length]); await again([end('n1', 1.5, 'tp2', 3), ...old]); out.rule.push([on('rule'), rows()]); await again([idea('en cours', {}), end('n1', 1.5, 'tp2', 3)]); out.rule.push([app.querySelectorAll('[data-rule]').length, rows()]);
  // par paire, par sens, et le backtest : une paire sans idée terminée le dit
  expect = {BTCUSDT: {winRate: 0.6}, SOLUSDT: {winRate: 0.55, proxy: true}}; await again([end('n1', 1.5, 'tp2', 9), end('n2', -1, 'stop', 8), end('n3', 2, 'tp2', 3, SOL), idea('attend', {...PUMP, status: 'pending'})]); out.by = [card('Par paire'), card('Par sens'), card('Réel contre backtest'), part('results').querySelectorAll('.c4').length]; out.cols = part('results').querySelectorAll('.cd').pop().querySelectorAll('.hr').map(h => [txt(h.querySelector('.hl')).slice(0, 3), h.querySelector('i').getAttribute('style').includes(C.up) ? 'vert' : h.querySelector('i').getAttribute('style').includes(C.acc) ? 'bleu' : '?']);
  tap('[data-pair="SOLUSDT"]'); out.sol = [card('Par paire'), card('Par sens'), card('Réel contre backtest'), part('results').querySelectorAll('.c4').length, part('results').querySelectorAll('.c6').length]; tap('[data-pair="PUMPUSDT"]'); out.pump = say('results').slice(0, 42);
  // en cours : ni les idées fermées, ni celles des autres paires ; le trajet dit achat ou vente
  path = {bars: [[T0 - 2 * H1, 100, 101, 99, 100], [T0 - H1, 100, 101, 97, 98]], bar: H1, to: T0, events: []}; LT.st.sig = sigOf({trades: [idea('a', {}), idea('b', SOL), end('c', 1, 'tp1_be', 1), idea('d', {status: 'tp1'})]}); tap('[data-pair="all"]'); await wait(3);
  const live = () => [part('live').querySelectorAll('.tr').length, part('paths').querySelectorAll('h4').map(h => [txt(h), h.querySelector('.tg').className])]; out.live = [live()]; tap('[data-pair="SOLUSDT"]'); out.live.push(live()); tap('[data-pair="PUMPUSDT"]'); out.live.push([say('live').slice(0, 28), part('paths').innerHTML]); tap('[data-pair="all"]');
  // un trajet déjà lu reste affiché quand sa relecture échoue ; il est remplacé quand elle réussit
  const P = I._.paths; P.a.at -= 4e5; path = null; I.onSignals(); await wait(3); out.kept = [P.a.error || 'gardé', part('paths').querySelectorAll('svg').length]; path = {bars: [[T0 - H1, 100, 101, 97, 96]], bar: H1, to: T0, events: []}; P.a.at = 0; I.onSignals(); await wait(3); out.newer = [P.a.bars.length, P.b.bars.length];
  // radar : rien n'attend, rien n'a été manqué, aucun fait : aucune ligne à leur place ; trois idées au plus par mois ici
  out.calm = [say('radar'), part('radar').querySelectorAll('.idots i').map(i => i.className), part('radar').querySelectorAll('table').length, part('radar').querySelectorAll('.idn').length, part('radar').querySelectorAll('h4').length];
  signals = {PUMPUSDT: {ideas: [{id: 'm', t: T0 - 2 * D1, side: -1, send: {state: 'missed', text: 'trop tard'}}]}}; await again(); I.onSignals(); out.missed = say('radar').includes('Idées manquées▼ Vente PUMP'); LT.st.sig = sigOf({}, {radar: null}); I.onSignals(); out.demo = part('radar').querySelector('.q').dataset.help.includes('lit 31 cryptos');
  // journal : pluriels, douze lignes pile, et la couleur de chaque fin
  const al = (n, k) => Array.from({length: n}, (_, i) => idea('z' + i, {mode: 'alerte', verdict: i < k})), foot = () => (txt(part('journal').querySelector('footer')).match(/avant frais\.(?: Clique.*?retient\.)?(.*)$/) || [])[1]; out.foot = []; for (const [n, k] of [[0, 0], [1, 1], [2, 1], [3, 2]]) { await again([end('n1', 1, 'tp2', 3), ...al(n, k)]); out.foot.push(foot()); }
  await again([...Array(12)].map((_, i) => end('k' + i, 1, 'tp2', 20 - i))); out.twelve = [rows().length, app.querySelector('[data-more]')]; await again([...Array(13)].map((_, i) => end('k' + i, 1, 'tp2', 20 - i))); out.thirteen = [rows().length, txt(app.querySelector('[data-more]'))];
  const color = o => { const h = part('journal').innerHTML.split(`data-id="${o}"`)[1].split('</tr>')[0], c = (h.match(/<b style="[^"]*background:(#\w+)/) || [])[1]; return c === C.up ? 'vert' : c === C.dn ? 'rouge' : c; }; await again([end('gain', 1, 'tp2', 3), end('perte', -1, 'stop', 4, SOL), end('nul', 0.04, 'timeout', 5), end('moins', -0.04, 'timeout', 6)]); out.colors = ['gain', 'perte', 'nul', 'moins'].map(k => [color(k), app.querySelector(`tr[data-id="${k}"] .tg`).className, app.querySelector(`tr[data-id="${k}"] td.r b`).className, txt(app.querySelector(`tr[data-id="${k}"] td.r b`))]);
  out.held = [0, 6e4, H1 - 1, H1, 48 * H1 - 1, 48 * H1, -5].map(I._.held);
  console.log(JSON.stringify(out)); process.exit(0);
})().catch(e => { console.error(e.stack); process.exit(1); });
""", timeout=90)

    def test_nothing_shown_in_place_of_nothing(self):
        r = self.r
        self.assertEqual(r["empty"], ["RadarChargement…", "En coursLecture des idées…"])
        self.assertEqual(r["calm"], ["Radar?Une idée part quand au moins 5 cryptos sur 31 donnent le même signal en 3 jours. Prochaine lecture dans 1 h 00.Sens de tes trades : achats et ventes · changer",
                                     ["on", "", ""], 0, 0, 0])                           # ni message en attente, ni faits, ni idée manquée ; trois points quand le plafond est de trois
        self.assertEqual((r["missed"], r["demo"]), (True, True))                        # une idée manquée sur une autre paire que celle du graphique se voit aussi
        self.assertNotIn("errors", r)

    def test_the_risk_chosen_last_time_is_back(self):
        self.assertEqual(self.r["risk"], "+60 $40 $ risqués par idéePire baisse0Idées terminées1")
        self.assertEqual(self.r["one"], ["", [100, "vert"], "num up"])

    def test_a_losing_series(self):
        r = self.r
        self.assertEqual(r["win"], ["+1,5 %1 % du capital risqué par idéePire baisse0Idées terminées1", [100, "vert"]])
        self.assertEqual(r["lose"], ["−1,5 %1 % du capital risqué par idéePire baisse−2,0 %Idées terminées3", [33, "orange"], "num dn"])
        self.assertEqual(r["tips"], [["Vente BTC, sortie", "Stop touché −1,0 %", False]] * 2 + [["Achat SOL, sortie", "Objectif 1, puis entrée +0,5 %", True]])
        self.assertEqual(r["bars"], [["Quand ça gagne", "0,0 %", 0], ["Quand ça perd", "−0,8 %", 100]])

    def test_which_rule_is_shown_first(self):
        self.assertEqual(self.r["rule"], [["all", ["en cours", "v1", "v2"]], ["all", 3], ["new", ["n1"]], [0, ["en cours", "n1"]]])

    def test_each_pair_apart(self):
        r = self.r
        self.assertEqual(r["by"], ["BTC50 % de réussite sur 2+0,5 %SOL100 % de réussite sur 1+2,0 %PUMPaucune terminée–", "Achats100 % de réussite sur 1+2,0 %Ventes50 % de réussite sur 2+0,5 %",
                                   "?BTCprévu 60 %50 %SOLprévu 55 % (mesuré sur toutes les paires)100 %", 4])
        self.assertEqual(r["cols"], [["BTC", "bleu"], ["SOL", "vert"]])                 # vert : au moins ce que le backtest prévoyait
        self.assertEqual(r["sol"], [None, "Achats100 % de réussite sur 1+2,0 %Ventesaucune terminée–", "?SOLprévu 55 % (mesuré sur toutes les paires)100 %", 1, 2])
        self.assertTrue(r["pump"].startswith("Pas encore d'idée terminée sur PUMP"), r["pump"])

    def test_open_ideas_only(self):
        r, btc, sol = self.r, ["▼ Vente BTC", "tg dn"], ["▲ Achat SOL", "tg up"]
        self.assertEqual(r["live"], [[3, [btc, sol, btc]], [1, [sol]], ["En cours?Aucune idée ouverte", ""]])
        self.assertEqual((r["kept"], r["newer"]), (["gardé", 3], [1, 2]))               # relecture ratée : le trajet déjà lu reste ; réussie : il est remplacé

    def test_small_print(self):
        r = self.r
        self.assertEqual(r["foot"], ["", " 1 alerte de prudence en plus, dont 1 juste.", " 2 alertes de prudence en plus, dont 1 juste.", " 3 alertes de prudence en plus, dont 2 justes."])
        self.assertEqual((r["twelve"], r["thirteen"]), ([12, None], [12, "Voir plus (1)"]))
        self.assertEqual(r["colors"], [["vert", "tg dn", "up", "+1,0 %"], ["rouge", "tg up", "dn", "−1,0 %"], ["#9fb0cc", "tg dn", "", "0,0 %"], ["#9fb0cc", "tg dn", "", "0,0 %"]])   # « 0,0 % » n'est ni vert ni rouge
        self.assertEqual(r["held"], ["1 min", "1 min", "60 min", "1 h", "48 h", "2 jours", "–"])


class NumbersTest(unittest.TestCase):
    """Un nombre négatif garde toujours son signe (avant : −0,5 arrondi à l'unité s'écrivait « 1 », comme un gain)."""

    def test_the_sign_is_never_lost(self):
        r = node(PAGE + r"""
load('viz.js'); const V = get('VIZ'), S = v => clean(v); out.bad = []; let n = 0;
for (let d = 0; d < 4; d++) for (let k = 1; k <= 40; k++) for (const v of [k / 2 / 10 ** d, k / 20 / 10 ** d]) { n++; const p = S(V.sgn(v, d)), m = S(V.sgn(-v, d)), zero = !/[1-9]/.test(p); if (zero ? p !== m || p[0] === '+' : p[0] !== '+' || m !== '−' + p.slice(1) || S(V.num(-v, d)) !== m) out.bad.push([v, d, p, m]); }
out.n = n; out.half = [V.sgn(-0.5, 0), V.sgn(0.5, 0), V.pct(-0.05, 1), V.num(-0.5, 0), V.pct(-0.04, 1), V.num(-0.04, 1), V.sgn(-0, 1), V.sgn(null), V.num(NaN)].map(S); console.log(JSON.stringify(out));
""")
        self.assertEqual((r["bad"], r["n"]), ([], 320))
        self.assertEqual(r["half"], ["−1", "+1", "−0,1 %", "−1", "0,0 %", "0,0", "0,0", "–", "–"])

    def test_amounts(self):
        """Montants : l'unité change à mille, un million et un milliard, avec d'autant moins de décimales que le nombre est grand."""
        want = {0: "0 $", 999: "999 $", 1000: "1 k$", 999_400: "999 k$", 1e6: "1,0 M$", 12.34e6: "12,3 M$", 99.94e6: "99,9 M$", 1e8: "100 M$", 999e6: "999 M$", 1e9: "1,00 Md$", 9.994e9: "9,99 Md$", 1e10: "10,0 Md$", 99.94e9: "99,9 Md$", 1e11: "100 Md$", 2.5e12: "2 500 Md$"}
        r = node(PAGE + "load('viz.js'); const V = get('VIZ'), X = " + json.dumps(list(want)) + r""";
out.usd = X.map(v => [V.usd(v), V.usd(-v), V.usd(v, true)].map(clean)); out.none = [null, undefined, NaN, Infinity].map(v => [V.usd(v), V.usd(v, true), V.pct(v), V.pc(v)].join('')); out.pc = [V.pc(12.34), V.pc(12.34, 1), V.pct(12.34), V.pct(-12.34, 0)].map(clean);
""")
        self.assertEqual(r["usd"], [[t, "−" * (v > 0) + t, "+" * (v > 0) + t] for v, t in want.items()])
        self.assertEqual((r["none"], r["pc"]), (["––––"] * 4, ["12 %", "12,3 %", "+12,3 %", "−12 %"]))


class BacktestTest(unittest.TestCase):
    """Toutes les cartes de la page, avec le rapport livré, dans les deux lectures."""

    @classmethod
    def setUpClass(cls):
        cls.rep = json.loads((ROOT / "reports" / "swing_ALL.json").read_text(encoding="utf-8"))
        cls.r = node(PAGE + WORDS + r"""
load('viz.js', 'backtest.js'); const B = get('Backtest')._, R = JSON.parse(fs.readFileSync(process.argv[1] + '/../reports/swing_ALL.json', 'utf8'));
out.bad = []; out.t = {}; out.move = words(B.part('figure')({figure: {form: 'move', base: 0.2, rows: [['Acheteurs piégés', -0.85, 24769], ['Vendeurs piégés', 2.19, 17697]]}}));
for (const view of ['strict', 'finale']) {
  B.set({rep: R, view, list: [{kind: 'piege', label: 'ALL', badge: {state: 'mid', short: 'Un vent.'}}]});
  const T = B.trades(R, view), m = B.measure(T, T[0].t), o = out.t[view] = {};
  for (const [k, a] of [['head', []], ['verdict', [T, m]], ['capital', [T, m]], ['ends', [T]], ['balance', [T]], ['luck', []], ['late', []], ['years', [T, m]], ['who', [T]], ['expect', [T, m]], ['last', [T]], ['fees', []], ['others', []], ['redo', []]]) {
    const h = B.part(k)(...a); o[k] = words(h); if (bad(h)) out.bad.push([view, k, bad(h)]);
  }
}
""")

    def test_no_broken_number(self):
        self.assertEqual(self.r["bad"], [])

    def test_only_the_two_buttons_change_the_reading(self):
        """<body> porte aussi data-view (la vue du graphique) : un clic n'importe où sur la page passait pour un choix de lecture."""
        r = node(PAGE + WORDS + r"""
load('viz.js', 'backtest.js'); const B = get('Backtest'), on = {}, kids = {};
const part = k => kids[k] || (kids[k] = {innerHTML: '', querySelectorAll: () => [], querySelector: () => null});
const box = {innerHTML: '', addEventListener: (k, f) => { on[k] = f; }, querySelectorAll: () => [], querySelector: q => (box.innerHTML ? part((q.match(/data-k="(\w+)"/) || [0, 'head'])[1]) : null)};
B.init(LTF({api: () => new Promise(() => {}), num: (v, d) => v.toFixed(d).replace('.', ',')}), box);
B._.set({rep: JSON.parse(fs.readFileSync(process.argv[1] + '/../reports/swing_ALL.json', 'utf8')), list: []}); B.show();
const see = () => [store['lt.btView'] || null, words(part('head').innerHTML).includes('Sans tricher :'), words(part('body').innerHTML).includes('Pas mesurée')];
const click = view => on.click({target: {closest: q => (q === '[data-view]' && view ? {dataset: {view}} : null)}});
out.start = see(); click('main'); out.body = see(); click(null); out.none = see(); click('finale'); out.final = see(); click('heat'); out.stay = see(); click('strict'); out.back = see();
""")
        self.assertEqual((r["start"], r["body"], r["none"]), ([None, True, False],) * 3)
        self.assertEqual((r["final"], r["stay"], r["back"]), (["finale", False, False], ["finale", False, False], ["strict", True, False]))

    def test_what_the_cards_say_is_what_was_measured(self):
        pc = lambda v: f"{round(v * 100)} %"
        for view in ("strict", "finale"):
            o, s = self.r["t"][view], self.rep["views"][view]
            self.assertIn(f"Au hasard, {pc(s['control']['win'])} des trades gagnent ; avec la règle, {pc(s['all']['win'])}.", o["luck"])
            up, dn = s["bySide"]["long"], s["bySide"]["short"]
            self.assertIn(f"Les achats gagnent {pc(up['win'])} du temps, les ventes {pc(dn['win'])}.", o["who"])
            self.assertIn(f"{pc(up['win'])} sur {up['n']} trades", o["who"])
            self.assertIn(f"Idées par mois {int(s['perMonth'] * 10 + 0.5 + 1e-9) / 10:.1f}".replace(".", ",") + " 5 au plus", o["expect"])
            day = next(x for x in s["late"] if x["h"] == 24)
            self.assertIn(f"prise un jour plus tard, {pc(day['win'])} gagnent encore", o["late"])
            self.assertIn(f"{pc(day['keep'])} encore prenables", o["late"])
            self.assertIn("Même doublés, elle reste gagnante.", o["fees"])
        self.assertIn("Sans tricher :", self.r["t"]["strict"]["head"])
        self.assertIn("ces chiffres sont flattés", self.r["t"]["finale"]["head"])
        self.assertIn("Qui est piégé ?", self.r["t"]["strict"]["others"])
        self.assertEqual(self.r["move"], "Acheteurs piégés 24 769 moments −0,9 % Vendeurs piégés 17 697 moments +2,2 % D'habitude +0,2 %")
        self.assertIn(f"{self.rep['coins']} cryptos lues", self.r["t"]["strict"]["redo"])


class ImageTest(unittest.TestCase):
    """/api/ideacard.png : l'image d'une idée, et rien d'autre du disque."""

    def test_address(self):
        d = tempfile.mkdtemp()
        app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=d, port=0), env_path=None)
        app.desk.png_dir.mkdir(parents=True, exist_ok=True)
        (app.desk.png_dir / "BTCUSDT-1790000000000.png").write_bytes(b"\x89PNG image")
        (Path(d) / "secret.png").write_bytes(b"secret")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{httpd.server_address[1]}/api/ideacard.png?id="
            with urllib.request.urlopen(url + "BTCUSDT-1790000000000", timeout=5) as r:
                self.assertEqual((r.status, r.headers["Content-Type"], r.read()), (200, "image/png", b"\x89PNG image"))
            for name in ("BTCUSDT-1790000000001", "..%2Fsecret", "", "BTCUSDT-1790000000000.png"):
                with self.assertRaises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(url + name, timeout=5)
                self.assertEqual(e.exception.code, 404, name)
        finally:
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(d, True)


class PaneTest(unittest.TestCase):
    """Fenêtres sous le graphique : la dernière porte les dates. Vide, elle les affichait fausses (défaut présent depuis la V53)."""

    def test_an_empty_pane_keeps_the_dates(self):
        r = node(BROWSER + r"""
load('panes.js'); const P = get('PaneStack');
out.carry = P.carry([10, 20, 30]); out.one = P.carry([10]); out.none = P.carry([]);
const sent = {a: [], b: []}, w = k => ({carrier: {setData: d => sent[k].push(d)}});
vm.runInContext('var LT;', ctx); ctx.LT = {st: {data: {symbol: 'BTCUSDT', tf: '1h', candles: [[10, 1], [20, 1], [30, 1]]}}};
const s = Object.create(P.prototype); Object.assign(s, {win: {a: w('a'), b: w('b')}, keys: ['a', 'b'], carKey: '', p: {lastBar: 40, chart: {timeScale: () => ({getVisibleLogicalRange: () => null})}}, follow() {}});
s.carriers(); s.carriers(); out.sent = [sent.a.length, sent.b.length]; out.last = sent.a[0];
""")
        self.assertEqual(r["carry"], [{"time": 10}, {"time": 20}, {"time": 30, "value": 0}])     # une vraie valeur à la fin : sans elle, la bibliothèque n'aligne pas le temps
        self.assertEqual((r["one"], r["none"]), ([{"time": 10, "value": 0}], []))
        self.assertEqual(r["sent"], [1, 1])                                                      # une seule fois tant que rien ne change
        self.assertEqual(r["last"], [{"time": 10}, {"time": 20}, {"time": 30}, {"time": 40, "value": 0}])
        js = read("panes.js")
        self.assertIn("autoscaleInfoProvider: () => null", js)                                   # cette valeur ne déforme jamais l'échelle de la fenêtre


class ClosedChartTest(unittest.TestCase):
    """Un graphique fermé n'est plus jamais touché : la bibliothèque s'arrêtait sur « Object is disposed » et le terminal montrait une erreur rouge (trouvé par le robot
    qui clique au hasard, en changeant vite de vue avec un réseau lent)."""

    def test_an_answer_that_comes_after_the_chart_is_closed(self):
        r = node(BROWSER + r"""
const asked = [], after = [], sets = []; let made = 0;
ctx.LightweightCharts = {CrosshairMode: {Normal: 0}, createChart: () => {
  const st = {id: made++, dead: false};
  const h = name => new Proxy(function () {}, {get: (t, k) => typeof k === 'symbol' ? undefined : k === 'remove' ? () => { st.dead = true; } : h(name + '.' + k), set: () => true, apply: (t, s, a) => {
    if (st.dead) after.push(st.id + name); if (/setData$/.test(name) && a[0].length) sets.push(st.id);
    return /width$|height$/i.test(name) ? 900 : h(name); }});
  return h(''); }};
load('viz.js', 'panels.js', 'mtf.js'); const M = get('MTF');
const LT = {st: {symbol: 'BTCUSDT', tf: '1h', theme: 'nuit', mainOpts: {}, mtf: {n: 2, tfs: ['1h', '4h']}, sig: null, cfg: {symbols: ['BTCUSDT', 'SOLUSDT']}}, api: u => new Promise((ok, ko) => asked.push({u, ok, ko})), once: (what, key, u) => LT.api(u), quiet: e => e.name === 'AbortError',
  pxFormat: () => ({}), linePts: () => [{time: 1, value: 1}], barStart: t => t, barEnd: t => t, serverNow: () => 0, savePrefs() {}, change24: () => null, leftTxt: () => '', planVisible: () => false, parisAt: () => ''};
vm.runInContext('var LT;', ctx); ctx.LT = LT;
const answer = {ready: true, price: 1.5, candles: [[1, 1, 2, 0.5, 1.5, 9], [2, 1, 2, 0.5, 1.5, 9]], times: [1, 2], vwapD: [1, 1], sdD: [0.1, 0.1], vwapW: [1, 1], levels: [{price: 1, name: 'x'}], profiles: {}};
(async () => {
  M.init(LT, el); M.showPair(['BTCUSDT', 'SOLUSDT']); M.show(); out.asked = asked.map(a => a.u); out.made = made;
  asked.slice(1).forEach(a => a.ok(answer)); asked[0].ko(new Error('coupure')); await new Promise(ok => setImmediate(ok));
  out.after = after; out.sets = [...new Set(sets)].sort(); console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual((r["made"], len(r["asked"])), (4, 4))                                   # « BTC + SOL » puis « Multi-unités » : deux graphiques fermés, deux ouverts
        self.assertEqual(r["after"], [])                                                         # les réponses des deux premiers arrivent trop tard : rien n'est touché
        self.assertEqual(r["sets"], [2, 3])                                                      # et les deux ouverts reçoivent bien leurs bougies

    def test_a_pane_already_closed_took_its_series_away(self):
        r = node(BROWSER + r"""
load('viz.js', 'panels.js'); const hits = [], c = n => ({removeSeries: s => hits.push(n + s)}), p = Object.create(get('Panel').prototype), open = c('ouverte '), gone = c('fermée ');
Object.assign(p, {stack: {win: {oi: {chart: open}}}, oiS: 'oiS', oiSc: open, cvdS: 'cvdS', cvdSc: gone});
p.dropSub('oiS'); p.dropSub('cvdS'); p.dropSub('dS'); out.hits = hits; out.left = [p.oiS, p.oiSc, p.cvdS, p.cvdSc];
""")
        self.assertEqual((r["hits"], r["left"]), (["ouverte oiS"], [None] * 4))

    def test_lines_of_a_closed_pane_are_left_alone(self):
        """Retirer un trait d'une fenêtre fermée la faisait redessiner à l'image suivante : « Object is disposed » en rouge, presque à chaque fenêtre retirée."""
        r = node(BROWSER + r"""
load('viz.js', 'panels.js'); const hits = [], P = get('Panel'), p = Object.create(P.prototype); let made = 0;
const se = n => ({createPriceLine: o => { hits.push(`${n} +${o.price}`); return ++made; }, removePriceLine: l => hits.push(`${n} -${l}`)}), G = (s, ...v) => ({se: s, lv: v.map(x => ({v: x, txt: 'haut', col: '#fff'}))});
const win = {delta: 'fenêtre 1'}; p.stack = {chart: k => win[k] || null}; const a = se('a'), b = se('b');
p.subLevels('delta', G(a, 5, 9)); p.subLevels('delta', G(a, 5, 9)); p.subLevels('delta', G(a, 6)); out.open = hits.splice(0);
delete win.delta; p.subLevels('delta', null); p.subLevels('delta', null); out.closed = hits.splice(0);
win.delta = 'fenêtre 2'; p.subLevels('delta', G(b, 7)); p.subLevels('delta', null); out.again = hits.splice(0);
""")
        self.assertEqual(r["open"], ["a +5", "a +9", "a -1", "a -2", "a +6"])                    # fenêtre ouverte : les anciens traits laissent la place aux nouveaux
        self.assertEqual(r["closed"], [])
        self.assertEqual(r["again"], ["b +7", "b -4"])


class LibraryTest(unittest.TestCase):
    """La bibliothèque graphique (web/vendor) porte une correction : remplacée par la version d'origine, ce test échoue."""

    def test_a_lone_curve_filled_twice_keeps_a_good_index(self):
        r = node(r"""
const src = fs.readFileSync(process.argv[1] + '/vendor/lightweight-charts.standalone.production.js', 'utf8'), i = src.indexOf('function Ys(t,i,n,s){'), j = src.indexOf('function ae(t){');
const first = (a, v, less) => { let k = 0; while (k < a.length && less(a[k], v)) k++; return k; }, sure = v => { if (v === undefined) throw new Error('Value is undefined'); return v; };
const Layer = new Function('Rt', 'd', 'qs', src.slice(i, j) + ';return he;')(first, sure, () => ({}));                          // la vraie classe, telle qu'elle est livrée
const scale = {key: t => t, createConverterToInternalObj: () => t => t, preprocessData() {}, fillWeightsForPoints() {}}, curve = kind => ({Qh: () => kind, Ca: () => null, Ta: () => null});
const END = 1797779520, times = (n, per) => Array.from({length: n}, (_, k) => END - END % per - (n - 1 - k) * per), bars = ts => ts.map(time => ({time, open: 1, high: 2, low: 0, close: 1})), pts = ts => ts.map(time => ({time, value: 1}));
const run = f => { const D = new Layer(scale), C = curve('Candlestick'), L = curve('Line'); let got = null; const set = (s, rows) => { const u = D.Kb(s, rows); got = u.ew.get(C) ? u.ew.get(C).$e : got; }; f(set, C, L); const x = got.map(q => q.ee);
  return [x.length, x.every((v, k) => !k || v > x[k - 1]), x[0], x[x.length - 1]]; };
const m3 = times(1500, 180), h1 = times(1500, 3600);
out.plain = run((set, C, L) => { set(C, bars(m3)); set(L, pts(m3)); set(C, bars(h1)); set(L, []); });
out.twice = run((set, C, L) => { set(C, bars(m3)); set(C, bars(m3)); set(L, pts(m3)); set(C, bars(h1)); set(L, []); });      // deux paires de suite dans la même unité, les VWAP, puis une autre unité
out.head = src.slice(0, 1200).includes('Fichier modifié pour ce terminal (V72)');
""")
        self.assertEqual(r["plain"], [1500, True, 0, 1499])
        self.assertEqual(r["twice"], [1500, True, 0, 1499])
        self.assertTrue(r["head"])                                                               # la licence demande de dire qu'on a modifié le fichier


class RailTest(unittest.TestCase):
    """Panneau « Idées » à droite du graphique."""

    def test_waves(self):
        r = node(PAGE + WORDS + r"""
load('viz.js', 'rail.js'); const R = get('Rail'), els = {};
const el = id => els[id] || (els[id] = {id, innerHTML: '', scrollTop: 0, querySelector: () => null, querySelectorAll: () => [], addEventListener: (k, f) => { els[id].click = f; }});
ctx.document = Object.assign(ctx.document, {getElementById: el, querySelector: () => null, querySelectorAll: () => []});
const LT = LTF({st: {symbol: 'BTCUSDT', tf: '1h', rail: 'ideas', planHide: [], planShow: [], cfg: {symbols: ['BTCUSDT']}, data: {symbol: 'BTCUSDT', price: 100, candles: [[NOW / 1000, 1, 1, 1, 1, 1]], levels: [], zones: []}, ov: {symbols: []},
  sig: {on: true, symbols: {}, radar: {waves: {acheteurs: {n: 6, need: 5}, cassure: {n: 2, need: 6}}}, desk: {trades: [], pace: {sent: 1, cap: 5}}}}, livePrice: d => d.price, byId: () => ({}), planVisible: () => true, savePrefs: () => {}, api: () => new Promise(() => {})});
R.init(LT, el('box')); R.show('ideas'); out.html = words(el('box').innerHTML); out.bad = bad(el('box').innerHTML);
""")
        self.assertEqual(r["bad"], "")
        self.assertIn("vague : 6", r["html"])
        self.assertIn("2 sur 6", r["html"])

    # ce que montre le panneau « Idées », mot pour mot, et ce que fait chaque bouton
    PANEL = PAGE + DOM + WORDS + r"""
load('viz.js', 'rail.js'); const R = get('Rail'), T0 = Date.now(), did = []; app.setAttribute('id', 'side'); const box = app.appendChild(new Elem('div')), nav = body.appendChild(new Elem('div', {id: 'rail'})); nav.innerHTML = '<button data-rail="ideas"></button><button data-rail="agenda"></button><button data-rail="market"></button>';
ctx.window = Object.assign(ctx.window || {}, {addEventListener() {}}); ctx.Desk = {setTab: x => did.push('paire ' + x)};
const idea = o => ({id: 'a', kind: 'swing', symbol: 'BTCUSDT', side: 'short', entry: 100, stop: 104, tp1: 96, tp2: 92, rr1: 1, rr2: 2, status: 'active', created: T0 - 9 * H1, filledAt: T0 - 9 * H1, until: T0 + 5 * D1 + H1, ...o}), over = (id, r, result, o) => idea({id, status: 'closed', r, result, ...o});
const waves = (a, b) => ({waves: {acheteurs: {n: a, need: 5}, ...(b == null ? {} : {cassure: {n: b, need: 6}})}}), st = {symbol: 'BTCUSDT', tf: '1h', planOn: true, data: {symbol: 'BTCUSDT', candles: []}, ov: {symbols: [{symbol: 'SOLUSDT', price: 210}]}, sig: null}, vis = {a: true};
const LT = LTF({st, livePrice: () => 98, planVisible: t => !!vis[t.id], togglePlan: id => { vis[id] = !vis[id]; did.push('plan ' + id); }, openRail: k => did.push('fermer ' + k)}), say = () => words(box.innerHTML), badge = k => txt(nav.querySelector(`[data-rail="${k}"] .rb`));
R.init(LT, box);
"""

    def test_ideas(self):
        r = node(self.PANEL + r"""
R.show('ideas'); out.none = [say(), badge('ideas')];
st.sig = {desk: {trades: [], pace: {}}, radar: waves(5, 5)}; R.onSignals(); out.quiet = say();
st.sig = {desk: {trades: [idea(), idea({id: 'b', symbol: 'SOLUSDT', side: 'long', entry: 200, stop: 190, tp1: 210, tp2: 220, status: 'tp1'}), idea({id: 'c', status: 'pending', filledAt: null}), idea({id: 'alerte', mode: 'alerte'}),
  over('g', 2, 'tp2', {side: 'long'}), over('h', -1, 'stop', {symbol: 'SOLUSDT'}), over('jamais', 0, 'expired'), over('sans', null, null), over('i', 0.5, 'timeout'), over('j', -0.25, 'timeout'), over('k', 0, 'late'), over('trop', 2, 'tp2')], pace: {sent: 3, cap: 5}}, radar: waves(7)};
R.onSignals(); out.full = say(); out.bad = bad(box.innerHTML); out.badge = badge('ideas'); out.cards = box.querySelectorAll('.tr').map(txt); out.done = box.querySelectorAll('.kv').map(k => [txt(k.querySelector('span')), txt(k.querySelector('b')), k.querySelector('em') ? txt(k.querySelector('em')) : null, k.querySelector('b').className]);
const press = s => { box.querySelector(s).click(); return did.splice(0).join(); };
out.hide = [press('[data-plan="a"]'), txt(box.querySelector('[data-plan="a"]'))]; out.show = [press('[data-plan="a"]'), txt(box.querySelector('[data-plan="a"]'))]; st.planOn = false; R.paint(true); out.off = txt(box.querySelector('[data-plan="a"]')); out.other = press('[data-plan="b"]'); out.close = press('[data-railx]');
delete st.sig.radar; st.sig.desk.trades = st.sig.desk.trades.slice(0, 1); R.onSignals(); out.bare = say(); st.sig.desk.trades = []; R.onSignals(); out.gone = badge('ideas');
""")
        self.assertEqual(r["none"], ["Idées de trade × Lecture des idées…", None])
        self.assertIn("Aucune idée en cours", r["quiet"])
        self.assertIn("▼ Vente vague : 5 ▲ Achat 5 sur 6", r["quiet"])                              # au besoin pile : la vague est là ; un de moins : elle n'y est pas
        self.assertNotIn("en 30 jours", r["quiet"])
        self.assertNotIn("Dernières terminées", r["quiet"])
        self.assertTrue(r["full"].startswith("Idées de trade 3 en 30 jours × "), r["full"][:80])
        self.assertIn("▼ Vente vague : 7 ▲ Achat –", r["full"])
        self.assertEqual((r["bad"], r["badge"], len(r["cards"])), ("", "3", 3))                      # l'alerte n'est pas une idée ; les trois idées ouvertes comptent
        a, b, c = r["cards"]
        self.assertTrue(a.startswith("▼ VenteBTCil y a 9 h+2,0 %"), a)                               # vendu à 100, prix à 98
        self.assertIn("104stop −4,0 %", a)
        self.assertIn("96objectif 1 +4,0 %", a)
        self.assertIn("92objectif 2 +8,0 %", a)
        self.assertTrue(a.endswith("Dessinée"), a)
        self.assertTrue(b.startswith("▲ AchatSOLil y a 9 h+5,0 %"), b)                               # acheté à 200, prix à 210
        self.assertIn("200entrée, et stop", b)
        self.assertIn("210touché : moitié sortie", b)
        self.assertTrue(b.endswith("Voir SOL"), b)
        self.assertTrue(c.startswith("▼ VenteBTCordre à poser, en attente"), c)
        self.assertTrue(c.endswith("Dessiner"), c)
        rows = r["done"][2:]                                                                         # après les deux lignes du radar : quatre idées finies, jamais celle qui n'a pas été exécutée
        self.assertEqual([[x[0].split()[0], x[0].split()[1], x[1], x[2], x[3]] for x in rows],
                         [["Achat", "BTC", "Objectif 2 atteint", "+8,0 %", "up"], ["Vente", "SOL", "Stop touché", "−4,0 %", "dn"], ["Vente", "BTC", "Durée écoulée", "+2,0 %", "up"], ["Vente", "BTC", "Durée écoulée", "−1,0 %", "dn"]])
        self.assertEqual((r["hide"], r["show"], r["off"]), (["plan a", "Dessiner"], ["plan a", "Dessinée"], "Dessiner"))
        self.assertEqual((r["other"], r["close"], r["gone"]), ("paire SOLUSDT", "fermer ideas", None))
        self.assertNotIn("Radar", r["bare"])
        self.assertNotIn("Dernières terminées", r["bare"])

    def test_vwap_tab(self):
        r = node(self.PANEL + r"""
let L = []; ctx.Vwaps = {rows: () => L.map(x => ({...x})), stars: n => '★'.repeat(n), color: k => '#' + k, day: t => 'jour ' + t, HELP: 'aide', RULE: 'règle'}; const rowOf = (key, v, stars, days, above, o) => ({key, short: key, v, stars, days, above, anchor: 1, ...o});
st.data = {symbol: 'BTCUSDT', zones: [], ladder: {above: [], below: [], inside: []}, candles: []}; LT.byId = () => ({}); R.show('levels'); box.querySelector('[data-lev="vwap"]').click(); out.wait = say();
L = [rowOf('bas', 90, 3, 12, true), rowOf('pile', 98, 2, 4, false), rowOf('haut', 110, 3, 7, false), rowOf('monte', 95, 2, 5, false), rowOf('jour', 97, 1, null, true), rowOf('neuf', 99, 1, 0, false), rowOf('chute', 105, 2, 9, true)]; R.paint(true);
const head = () => { const p = box.querySelector('p[data-help="aide"]'), b = p.querySelector('b'); return [txt(p), b && b.className]; }; out.head = head(); out.list = box.querySelectorAll('.lv, .lvp').map(txt); out.color = box.querySelector('.vwc').getAttribute('style'); out.title = box.querySelector('.lv').getAttribute('title');
const only = (...S) => { L = S.map(([v, s], i) => rowOf('v' + i, v, s, 3, 98 > v)); R.paint(true); return head(); }; out.under = only([110, 2], [111, 3], [90, 2]); out.over = only([90, 2], [91, 3], [110, 2]); out.even = only([90, 2], [110, 2]); out.weak = only([90, 1], [110, 1]);
""")
        self.assertIn("Lecture des VWAP…", r["wait"])
        self.assertEqual(r["head"], ["Le prix est au-dessus de 2 VWAP sur 5 parmi celles qui comptent (★★ et plus).", "dn"])      # ce qui n'a qu'une étoile ne compte pas ; au prix pile : pas au-dessus
        self.assertEqual(r["list"], ["110haut en dessous depuis 7 j+12,2 %★★★".replace("haut en", "hauten"), "105chutepassé dessous aujourd'hui+7,1 %★★", "99neufpassé dessous aujourd'hui+1,0 %★", "98pileen dessous depuis 4 j0,0 %★★", "98prix",
                                     "97jourau-dessus−1,0 %★", "95montepassé au-dessus aujourd'hui−3,1 %★★", "90basau-dessus depuis 12 j−8,2 %★★★"])
        self.assertEqual((r["color"], r["title"]), ("background:#haut", "Départ : jour 1"))
        self.assertEqual(r["under"], ["Le prix est au-dessus de 1 VWAP sur 3 parmi celles qui comptent (★★ et plus).", "dn"])
        self.assertEqual(r["over"], ["Le prix est au-dessus de 2 VWAP sur 3 parmi celles qui comptent (★★ et plus).", "up"])
        self.assertEqual(r["even"][1], "")
        self.assertEqual(r["weak"], ["Aucune VWAP importante en ce moment.", None])


if __name__ == "__main__":
    unittest.main()
