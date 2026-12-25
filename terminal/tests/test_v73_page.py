"""V73 : page Quant, cartes des vraies positions (web/qtab.js), leur adresse (/api/hyper), le contrôle des données, le réglage et le démarrage."""
from __future__ import annotations
import json
import math
import shutil
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import server
from config import Config, load_config
from data import checkup
from ingest.hyper import Compte, Hyper
from tests.fakehyper import World, order
from tests.test_v69 import PAGE, node, read
from tests.test_v72_piege import DATA
from tests.test_v73_lecteur import A, B, Wire, key

HYP = DATA + r"""
const zero = n => Array(n).fill(0), at = (n, o) => { const a = zero(n); Object.entries(o).forEach(([i, v]) => { a[i] = v; }); return a; }, M = 60;
const wing = o => ({n: 10, usd: 200e6, losing: 50e6, pain: 1e6, entry: 98000, lev: 8, far: 0, lose: at(M, {31: 50e6}), win: at(M, {20: 150e6}), ...o});
const pack = (near, far, usd, stop = 0) => ({near, far, usd, stop, move: Math.abs(near / 100000 - 1)});
const exit = o => ({usd: 200e6, hurt: 0.25, first: null, big: null, cum: [0, 10e6, 30e6], read: 0.5, stopped: 0.1, stop: zero(M), liq: zero(M), ...o});
const HB = {ready: true, symbol: 'BTCUSDT', price: 100000, window: '', dated: 1, accounts: 1234, cover: {long: 0.6, short: 0.7}, enough: true, lo: 85000, step: 500, n: M,
  long: wing({}), short: wing({usd: 732e6, losing: 718e6, entry: 96000, lose: at(M, {10: 718e6}), win: at(M, {40: 14e6})}), recent: [{w: '24h', long: {usd: 1e6, gain: 0.0123}, short: {usd: 1e6, gain: -0.0201}}, {w: '3j', long: {usd: 0, gain: null}, short: {usd: 0, gain: null}}],
  exits: {short: exit({hurt: 0.98, cum: [0, 45e6, 90e6], first: pack(104030, 104980, 45e6, 0.3), big: pack(110000, 110900, 80e6), stop: at(M, {38: 15e6}), liq: at(M, {38: 30e6, 50: 80e6})}), long: exit({first: pack(95000, 95000, 9e6), big: pack(95000, 95000, 9e6), liq: at(M, {20: 9e6})})},
  signs: {side: -1, short: [true, true, true], long: [false, false, false]}, status: {read: 5000, left: 0, error: null, board: 1, boardError: null, feed: true, feedError: null, quiet: 2}};
const show = (o, k, t = {side: -1, loss: 0.2}) => { Q.set({trap: t && {...base, ...t}, hyper: o && {...HB, ...o}}); return words(Q[k]()); };
"""


class CardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + HYP + r"""
out.real = show({}, 'realCard'); out.sq = show({}, 'squeezeCard');
out.busy = show({enough: false, status: {...HB.status, left: 3400}}, 'realCard'); out.going = show({status: {...HB.status, left: 3400}}, 'realCard'); out.late = show({status: {...HB.status, quiet: 1200, feedError: 'coupé'}}, 'realCard'); out.undated = (Q.set({hyper: {...HB, dated: 0, recent: []}}), Q.realCard());
out.pick = (Q.set({hyper: {...HB, window: '7j'}}), Q.realCard().match(/data-hwin="[^"]*" class="[^"]*">[^<]*/g));
out.noCover = show({cover: null}, 'realCard'); out.far = show({long: wing({far: 0.1}), short: wing({far: 0})}, 'realCard'); out.nobody = show({long: wing({usd: 0, losing: 0}), short: wing({usd: 0, losing: 0})}, 'realCard');
out.flat = show({signs: {side: 0, short: [false, false, false], long: [false, false, false]}}, 'squeezeCard');
out.one = show({signs: {side: 0, short: [true, false, null], long: [false, false, null]}}, 'squeezeCard', null);
out.down = show({signs: {side: 1, short: [false, false, false], long: [true, false, true]}, exits: {...HB.exits, short: exit({})}}, 'squeezeCard', {side: 1, loss: 0.8});
out.early = [{cover: {long: 0.273, short: 0.891}, status: {...HB.status, left: 3900}}, {cover: {long: 0.4, short: 1.3}}, {cover: null}].map(o => show({enough: false, ...o}, 'squeezeCard'));
out.none = show(null, 'realCard'); out.other = show({symbol: 'SOLUSDT'}, 'squeezeCard');
out.soon = (Q.set({hyper: {ready: false, symbol: 'BTCUSDT', why: 'aucune position lue', status: {error: 'Hyperliquid injoignable'}}}), words(Q.realCard())); out.off = (Q.set({hyper: {ready: false, symbol: 'BTCUSDT', why: 'pas cotée', off: true}}), words(Q.realCard()));
const kid = () => ({a: {}, setAttribute(k, v) { this.a[k] = v; }, style: {}}), make = () => { const g = kid(); return {innerHTML: '', g, querySelector: () => g, getBoundingClientRect: () => ({left: 0, top: 0})}; };
out.bad = []; const tips = []; V.tip = h => { if (h) tips.push(words(h)); }; V.touch = () => {};
[310, 640, 900].forEach(w => [{}, {long: wing({entry: null, usd: 0, lose: zero(M), win: zero(M)})}, {exits: {short: exit({}), long: exit({})}}, {price: 0.0021, lo: 0.0018, step: 0.00001}].forEach(o => { const el = make(); Q.wings(el, {D: {...HB, ...o}}, w, 470); if (/NaN|undefined|Infinity|="-\d+(\.\d+)?" height/.test(el.innerHTML)) out.bad.push([w, JSON.stringify(o)]); if (!Object.keys(o).length) out['svg' + w] = el.innerHTML;
  if (w === 900 && !Object.keys(o).length) { const y = i => 466 - (i + 0.5) * (466 - 42) / M; [10, 38, 0].forEach(i => el.onpointermove({clientX: 5, clientY: y(i)})); el.onpointermove({clientX: 5, clientY: -50}); el.onpointermove({clientX: 5, clientY: 5000}); out.bar = el.g.a; el.onpointerleave(); out.gone = el.g.style.display; } }));
out.tips = tips;
const S3 = (short, long, side = 0) => ({signs: {side, short, long}}), F = [false, false, false];
out.bin = [[S3([false, true, true], F, -1), {side: -1, loss: 0.13}], [S3(F, [false, true, true], 1), {side: 1, loss: 0.87}], [S3([false, true, false], F), {side: 0, loss: 0.36}]].map(([o, t]) => (show(o, 'squeezeCard', t).match(/(La plupart perdent s|S)ur Binance[^.]*?%/) || [''])[0]);
out.plural = [S3([true, false, false], F), S3([true, true, false], [true, true, false])].map(o => (show(o, 'squeezeCard').match(/exposé : .*? sur \S+/) || [''])[0]);
out.farAway = show({long: wing({usd: 300e6, far: 0.1}), short: wing({usd: 100e6, far: 0.5})}, 'realCard'); out.lastOne = show({enough: false, status: {...HB.status, left: 1}}, 'realCard');
{ const el = make(), stop = at(M, {29: 30e6}), liq = at(M, {29: 10e6}); Q.wings(el, {D: {...HB, exits: {short: exit({stop, liq}), long: exit({stop: at(M, {29: 20e6}), liq: zero(M)})}}}, 900, 470);
  out.same = Array.from(el.innerHTML.matchAll(/<rect x="([\d.]+)" y="[\d.]+" width="([\d.]+)"[^>]*fill-opacity="\.9"/g), m => [+m[1], +m[2]]); }
out.hidden = [true, false].map(enough => { const el = make(); Q.wings(el, {D: {...HB, enough}}, 900, 470); return (el.innerHTML.match(/squeeze · /g) || []).length; });
// phrases selon les cas
const flat = {side: 0, short: [false, false, false], long: [false, false, false]}, sq = (short, long, o = {}) => show({signs: {side: 0, short, long}, ...o}, 'squeezeCard'), raw = (o, k = 'squeezeCard') => { Q.set({hyper: {...HB, ...o}}); return Q[k](); };
out.solo = [show({long: wing({usd: 0, losing: 0})}, 'realCard'), show({short: wing({usd: 0, losing: 0})}, 'realCard')];
out.cls = [-1, 1, 0].map(side => { const h = raw({signs: {side, short: [side < 0, side < 0, side < 0], long: [side > 0, side > 0, side > 0]}}); return [h.match(/class="cd ?(\w*)"/)[1], h.match(/class="hero sq ?(\w*)"/)[1], (h.match(/<li class="on"/g) || []).length]; });
out.tie = [sq([true, false, false], [false, true, false]), sq([false, false, false], [true, false, false]), sq([true, false, false], [false, true, true])].map(x => (x.match(/exposé : (les \S+), (\S+ signes?) sur (\S+)/) || []).slice(1).join('|'));
const zone = f => show({exits: {short: exit({first: pack(104030, 104980, 40e6, f[0]), big: pack(110000, 111000, f[1])}), long: exit({})}}, 'squeezeCard').match(/45|▲.*?▼/)[0];
out.zone = [[0.0499, 50e6], [0.05, 50.1e6]].map(zone); out.near = show({exits: {short: exit({first: pack(104010, 104040, 40e6), big: pack(104010, 104040, 40e6)}), long: exit({})}}, 'squeezeCard').match(/▲.*?▼/)[0];
out.colors = raw({}).match(/<b class="(up|dn)">[^<]*/g).concat(raw({}).match(/background:#?\w+/g) || []); out.order = Array.from(raw({}).matchAll(/(monte|baisse) de 5|(rgba?\([^)]*\)|#[0-9a-f]{6})/gi), m => m[1] || m[2]);
out.tone = raw({recent: [{w: '7j', long: {usd: 1, gain: 0.0004}, short: {usd: 0, gain: null}}, {w: '3j', long: {usd: 0, gain: null}, short: {usd: 1, gain: -0.01}}]}).match(/<tbody>.*<\/tbody>/)[0]; out.noRecent = raw({recent: []}).includes('viennent d');
out.foot = [0.4, 0.5].map(p => show({long: wing({far: 0}), short: wing({usd: 200e6, far: p / 50})}, 'realCard').includes('hors du graphique')); out.full = show({cover: {long: 1.2, short: 1.4}}, 'realCard'); out.step = [250, 0.5, 0.00001].map(step => { LT.fmtP = v => (v >= 100 ? String(v) + ',00' : v >= 0.01 ? v.toFixed(2).replace('.', ',') : v.toFixed(6).replace('.', ',')); return show({step}, 'realCard').match(/tranches de (\S+) \$/)[1]; }); LT.fmtP = v => String(Math.round(v)).replace(/(\d)(?=(\d{3})+$)/g, '$1 ');
out.quiet = [900, 901, null].map(quiet => show({status: {...HB.status, quiet}}, 'realCard').includes('direct coupé')); out.failed = (Q.set({hyper: null}), Q.set({err: {hyper: 'terminal arrêté'}}), words(Q.realCard())); Q.set({err: {}});
// le dessin, au dixième de pixel : 4 tranches de 10, prix 100, tout le monde dans la tranche 1 ou 2
const tiny = {price: 100, lo: 80, step: 10, n: 4, long: wing({entry: 105, lose: [0, 0, 30, 0], win: [0, 60, 10, 0], usd: 100, losing: 30}), short: wing({entry: 95, lose: [0, 50, 0, 0], win: [0, 25, 0, 0.05], usd: 75, losing: 50}),
  exits: {long: exit({first: pack(95, 92, 7), stop: [4, 3, 0, 0], liq: [0, 5, 0, 0]}), short: exit({first: pack(112, 112, 9), stop: [0, 0, 2, 0], liq: [0, 0, 6, 1]})}};
{ const el = make(), n0 = tips.length; Q.wings(el, {D: {...HB, ...tiny}}, 700, 446); out.hover = [400, 300, 200, 100].map(y => { el.onpointermove({clientX: 5, clientY: y}); return [el.g.a.y, tips[tips.length - 1]]; });
  Q.wings(el, {D: {...HB, ...tiny, long: {...tiny.long, entry: null}, exits: {long: exit({}), short: exit({})}}}, 700, 446); out.oneArrow = (el.innerHTML.match(/<path/g) || []).length; }
out.buyers = sq([false, false, null], [false, true, null]);
out.draw = [700, 619, 620].map(w => { const el = make(); Q.wings(el, {D: {...HB, ...tiny}}, w, 446); const at = s => Object.fromEntries(Array.from(s.matchAll(/([\w-]+)="([^"]*)"/g), m => [m[1], m[2]])), h = el.innerHTML;
  return {rect: Array.from(h.matchAll(/<rect ([^>]*)>/g), m => at(m[1])), line: Array.from(h.matchAll(/<line ([^>]*)>/g), m => at(m[1])), path: Array.from(h.matchAll(/<path ([^>]*)>/g), m => at(m[1])), text: Array.from(h.matchAll(/<text ([^>]*)>([^<]*)/g), m => [at(m[1]).x, at(m[1]).y, at(m[1])['text-anchor'] || '', words(m[2])])}; });
""")

    def test_chiffres_des_phrases(self):
        self.assertEqual([x.replace("\xa0", " ").replace("\u202f", " ") for x in self.r["bin"]], ["La plupart perdent sur Binance : 87 %", "La plupart perdent sur Binance : 87 %", "Sur Binance, 64 %"])
        self.assertEqual(self.r["plural"], ["exposé : les vendeurs, un signe sur trois", "exposé : les vendeurs, deux signes sur trois"])
        self.assertRegex(self.r["farAway"], r"\b20.% de la taille est entrée hors du graphique")
        self.assertRegex(self.r["lastOne"], r"encore 1 compte à lire")

    def test_les_deux_cotes_dans_la_meme_tranche(self):
        """Acheteurs et vendeurs fermés de force au même prix : les barres se suivent, elles ne se recouvrent pas."""
        a, b = self.r["same"]
        self.assertAlmostEqual(a[0] + a[1], b[0], delta=0.11)
        self.assertAlmostEqual(a[1], 2 * b[1], delta=0.21)

    def test_rien_n_est_conclu_trop_tot(self):
        """Moins de la moitié des positions lues d'un côté : ni signe, ni zone, ni montant ; seulement où en est la lecture."""
        a, b, c = self.r["early"]
        self.assertIn("Lecture en cours", a)
        self.assertRegex(a, r"Vendeurs\s+89.%\s+Acheteurs\s+27.%")
        self.assertIn("Trop peu de positions lues", b, "tout est lu, et ça ne suffit pas")
        self.assertRegex(b, r"Vendeurs\s+100.%\s+Acheteurs\s+40.%")
        self.assertIn("Lecture en cours", c)
        self.assertNotIn("%", c, "taille du marché inconnue")
        for x in (a, b, c):
            self.assertNotRegex(x, r"signe|Zone|M\$|monte de")
        self.assertEqual(self.r["hidden"], [2, 0])

    def test_dessin_au_dixieme_de_pixel(self):
        """4 tranches de 100 pixels (de 442 en bas à 42 en haut) ; barres à l'échelle de la plus longue."""
        UP, DN = self.r["draw"][0]["rect"][0]["fill"], self.r["draw"][0]["rect"][1]["fill"]
        self.assertNotEqual(UP, DN)
        W, ew = 700, 161
        wl = (W - 66 - ew - 28) // 2                                      # 222
        xr, xe = wl + 66, wl + 66 + wl + 28
        self.assertEqual((wl, xr, xe), (222, 288, 538))
        R = [(x["x"], x.get("y"), x["width"], x["height"], x["fill"], x.get("fill-opacity")) for x in self.r["draw"][0]["rect"]]
        n = lambda v: str(int(v)) if float(v) == int(v) else str(round(v * 10) / 10 if v * 10 % 1 != 0.5 else math.floor(v * 10 + 0.5) / 10)
        bar = lambda x, i, w, c, o=None: (n(x), n(442 - (i + 1) * 100), n(w), "99", c, o)
        want = [("0", "121", "700", "7", UP, ".14"), ("0", "291", "700", "32", DN, ".14"),
                bar(xe, 0, 4 / 8 * ew, DN, ".9"),
                bar(wl - 50 / 75 * wl, 1, 50 / 75 * wl, UP), bar(0, 1, 25 / 75 * wl, UP, ".34"), bar(xr, 1, 60 / 75 * wl, DN, ".34"), bar(xe, 1, ew, DN, ".9"),
                bar(xr, 2, 30 / 75 * wl, DN), bar(xr + 30 / 75 * wl, 2, 10 / 75 * wl, DN, ".34"), bar(xe, 2, ew, UP, ".9"),
                bar(xe, 3, 1 / 8 * ew, UP, ".9"),
                ("225", "233", "60", "18", "#fff", None), ("0", None, "700", "100", "#fff", ".1")]
        self.assertEqual(R, want)
        L = [(x["x1"], x["x2"], x["y1"], x["y2"]) for x in self.r["draw"][0]["line"]]
        self.assertEqual(L, [("222", "222", "42", "442"), ("288", "288", "42", "442"), ("538", "538", "42", "442"), ("0", "700", "242", "242")])
        self.assertEqual([(x["d"], x["fill"]) for x in self.r["draw"][0]["path"]], [("M223,292l7,-4.5v9Z", UP), ("M287,192l-7,-4.5v9Z", DN)])
        T = [tuple(x) for x in self.r["draw"][0]["text"]]
        self.assertEqual(T[-3:-1], [("697", "117", "end", "Short squeeze · 9 $"), ("697", "334", "end", "Long squeeze · 7 $")], "dessinées après les barres, donc jamais barrées")
        self.assertEqual(T[:6], [("222", "14", "end", "Vendeurs · 75 $"), ("222", "30", "end", "dont 50 $ coincés"), ("288", "14", "", "Acheteurs · 100 $"), ("288", "30", "", "dont 30 $ coincés"),
                                  ("538", "14", "", "Où ils sautent"), ("538", "30", "", "stops et liquidations")])
        self.assertEqual(T[-1], ("255", "246.2", "middle", "100"))
        marks = {t[3]: float(t[1]) for t in T[6:-3]}                      # prix écrits au milieu : à leur hauteur, jamais sous l'étiquette du prix
        self.assertGreaterEqual(len(marks), 4)
        self.assertNotIn("100", marks)
        for v, y in marks.items():
            self.assertAlmostEqual(y, 442 - (float(v) - 80) * 10 + 3.5, 1)
            self.assertGreater(abs(float(v) - 100), 1.7)
            self.assertTrue(80.3 < float(v) < 119.6)
        self.assertTrue(all(t[0] == "255" for t in T[6:-3]))
        self.assertEqual([len(d["line"]) for d in self.r["draw"]], [4, 3, 4], "la colonne de droite seulement à partir de 620 pixels")
        self.assertIn(["276", "30", "end", "dont 50 $ coincés"], self.r["draw"][1]["text"])

    def test_survol(self):
        self.assertEqual(self.r["hover"], [[342, "80 à 90 (−15,0 %) Acheteurs fermés de force ici Stops 4 $"],
                                           [242, "90 à 100 (−5,0 %) Entrés ici Vendeurs coincés 50 $ Vendeurs en gain 25 $ Acheteurs en gain 60 $ Acheteurs fermés de force ici Stops 3 $ Liquidations 5 $"],
                                           [142, "100 à 110 (+5,0 %) Entrés ici Acheteurs coincés 30 $ Acheteurs en gain 10 $ Vendeurs fermés de force ici Stops 2 $ Liquidations 6 $"],
                                           [42, "110 à 120 (+15,0 %) Entrés ici Vendeurs en gain 0 $ Vendeurs fermés de force ici Liquidations 1 $"]])
        self.assertEqual(self.r["oneArrow"], 1, "pas d'entrée moyenne : pas de flèche")

    def test_phrases_selon_les_cas(self):
        r = self.r
        self.assertIn("exposé : les acheteurs, un signe sur deux Pas plus de positions à faire sauter que les vendeurs, à 5 % du prix La plupart perdent ici : 25 %", r["buyers"])
        self.assertIn("Au prix du moment, 98 % des positions vendeuses perdent.", r["solo"][0])
        self.assertIn("Au prix du moment, 25 % des positions acheteuses perdent.", r["solo"][1])
        self.assertEqual(r["cls"], [["tup", "up", 3], ["tdn", "dn", 3], ["tmid", "", 0]])
        self.assertEqual(r["tie"], ["les vendeurs|un signe|trois", "les acheteurs|un signe|trois", "les acheteurs|deux signes|trois"])
        self.assertNotIn("stop", r["zone"][0])
        self.assertNotIn("Plus loin", r["zone"][0], "à un quart de plus près, c'est le même ordre de grandeur")
        self.assertIn("dont 5 % par leur stop. Plus loin, le plus gros paquet : 50,1 M$ vers 110 500.", r["zone"][1])
        self.assertIn("dès 104 000 +4,0 % 40,0 M$ de vendeurs forcés de racheter. ▼", r["near"], "un seul prix : pas de « d'ici »")
        self.assertEqual([c[:13] for c in r["colors"][:2]], ['<b class="up"', '<b class="dn"'])
        up, dn = (r["draw"][0]["rect"][i]["fill"] for i in (0, 1))
        self.assertEqual(r["order"], ["monte", up, "baisse", dn])
        T = r["tone"].replace("\u00a0", " ")
        self.assertEqual(T.split("<tr>")[1].count("–"), 1)
        self.assertIn('class="dn"', T.split("<tr>")[1])
        self.assertNotIn('class="up"', T, "0,04 % : ni gain ni perte")
        self.assertFalse(r["noRecent"])
        self.assertEqual((r["foot"], r["quiet"]), ([False, True], [False, True, False]))
        self.assertIn("100 % des positions de la bourse lues", r["full"], "jamais plus de 100 %")
        self.assertEqual(r["step"], ["250", "0,5", "0,00001"])
        self.assertIn("Rien à montrer terminal arrêté", r["failed"])

    def test_vraies_positions(self):
        r = self.r["real"]
        for s in ("Vraies positions sur Hyperliquid", "98 % des positions vendeuses et 25 % des positions acheteuses perdent.", "24 h 3 j 7 j 30 j Toutes", "65 % des positions de la bourse lues · tranches de 500 $"):
            self.assertIn(s, r, s)
        self.assertNotIn("comptes à lire", r)
        self.assertNotIn("hors du graphique", r)
        self.assertIn("encore 3 400 comptes à lire", self.r["busy"])
        self.assertNotIn("comptes à lire", self.r["going"], "assez lu pour conclure : une mention discrète suffit")
        self.assertRegex(self.r["going"], r"65.% des positions de la bourse lues, lecture en cours · tranches")
        self.assertNotIn("lecture en cours", self.r["real"])
        self.assertIn("direct coupé", self.r["late"])
        self.assertIn("1 234 positions lues", self.r["noCover"])
        self.assertIn("5 % de la taille est entrée hors du graphique", self.r["far"])
        self.assertIn("Personne n'est entré sur cette période.", self.r["nobody"])
        self.assertNotIn("data-hwin", self.r["undated"], "sans date d'entrée, pas de choix de période")
        self.assertEqual([p.split('"')[1] for p in self.r["pick"]], ["24h", "3j", "7j", "30j", ""])
        self.assertEqual([p.split('"')[1] for p in self.r["pick"] if 'class="on"' in p], ["7j"])

    def test_squeeze(self):
        r = self.r["sq"]
        for s in ("Short squeeze : 3 signes sur 3", "Les vendeurs ont le plus de positions à faire sauter à 5 % du prix", "La plupart perdent ici : 98 %", "La plupart perdent sur Binance : 80 %",
                  "▲ Zone de short squeeze : dès 104 000 +4,0 % 45,0 M$ de vendeurs forcés de racheter d'ici 105 000, dont 30 % par leur stop. Plus loin, le plus gros paquet : 80,0 M$ vers 110 500.",
                  "▼ Zone de long squeeze : sous 95 000 −5,0 % 9,0 M$ d'acheteurs forcés de revendre.", "monte de 5 % 45,0 M$ baisse de 5 % 10,0 M$",
                  "Depuis 24 h Vendeurs −2,0 % Acheteurs +1,2 %", "pas qu'il ira."):
            self.assertIn(s, r, s)

    def test_squeeze_autres_cas(self):
        self.assertIn("Rien de net en ce moment", self.r["flat"])
        self.assertIn("Aucun des deux côtés n'est nettement en danger.", self.r["flat"])
        one = self.r["one"]
        self.assertIn("Rien de net en ce moment Le côté le plus exposé : les vendeurs, un signe sur deux", one)
        self.assertIn("Seulement 98 % perdent ici", one)
        self.assertNotIn("Binance", one, "estimation pas encore reçue : on n'en parle pas")
        down = self.r["down"]
        self.assertIn("Long squeeze : 2 signes sur 3", down)
        self.assertIn("Les acheteurs ont le plus de positions", down)
        self.assertIn("La plupart perdent sur Binance : 80 %", down)
        self.assertIn("Pas de paquet de vendeurs à moins de 15 % du prix.", down)

    def test_attente(self):
        self.assertIn("Chargement", self.r["none"])
        self.assertIn("Chargement", self.r["other"], "la lecture d'une autre paire n'est jamais montrée")
        self.assertIn("Lecture en cours aucune position lue · Hyperliquid injoignable", self.r["soon"])
        self.assertIn("Rien à montrer pas cotée", self.r["off"])

    def test_dessin(self):
        self.assertEqual(self.r["bad"], [])
        for w, side in (("310", False), ("640", True), ("900", True)):
            svg = self.r["svg" + w]
            self.assertEqual("Où ils sautent" in svg, side)
            for s in ("Short squeeze · 45,0", "Long squeeze · 9,0", "Vendeurs · 732", "718", "100 000"):
                self.assertIn(s, svg.replace("\u00a0", " ").replace("\u202f", " "))
        T = self.r["tips"]
        self.assertEqual(T[0], "90 000 à 90 500 (−9,8 %) Entrés ici Vendeurs coincés 718 M$")
        self.assertEqual(T[1], "104 000 à 104 500 (+4,2 %) Vendeurs fermés de force ici Stops 15,0 M$ Liquidations 30,0 M$")
        self.assertIn("rien ici", T[2])
        self.assertTrue(T[3].startswith("114 500 à 115 000"), "au-dessus du dessin : la dernière tranche")
        self.assertTrue(T[4].startswith("85 000 à 85 500"))
        self.assertEqual(self.r["gone"], "none")


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = server.App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=cls.tmp, port=0), env_path=None)
        cls.app.service.refresh_all()
        cls.app._dated = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        app, now = self.app, self.app.source.now_ms() / 1000
        p = app.service.last_price("BTCUSDT")
        w = World(n=0, coins={"BTC": (p, 100.0, 1e-5)}, now=lambda: now)
        w.value = {A: 5e6, B: 2e6}
        w.acc = {A: [("BTC", 40.0, p * 1.02, p * 0.9, 10, 40 * p * 1e-5 * 48)], B: [("BTC", -30.0, p * 0.98, p * 1.06, 10, -30 * p * 1e-5 * 5)]}
        w.orders = {A: [order("BTC", "A", p * 0.97, "30")]}
        self.wire = Wire(w)
        self.h = Hyper(None, app.cfg.symbols, now=lambda: now, link=lambda: self.wire)
        for u, v in w.value.items():
            self.h.accts[key(u)] = Compte(v)
        self.h.board_t = now
        self.h.limiter.rate = self.h.limiter.burst = self.h.limiter.tokens = 1e9
        app.hyper, app._dated = self.h, {}
        self.addCleanup(lambda: (setattr(app, "hyper", None), setattr(app, "_dated", {})))

    def test_avant_de_commencer(self):
        """Le lecteur ne démarre qu'une fois l'ouverture finie : la page le dit."""
        self.h.accts.clear()
        self.assertIn("dans un instant", self.app.hyper_page("BTCUSDT")["why"])
        self.h.threads = [object()]
        self.assertEqual(self.app.hyper_page("BTCUSDT")["why"], "aucune position lue pour l'instant")

    def fill(self):
        for _ in range(30):
            self.h._next["stops"] = 0.0
            self.h.step(self.wire)

    def test_page(self):
        self.fill()
        r = json.loads(json.dumps(self.app.hyper_page("BTCUSDT"), allow_nan=False))
        self.assertTrue(r["ready"], r)
        p = r["price"]
        self.assertAlmostEqual(r["long"]["usd"], 40 * p)
        self.assertEqual((r["cover"], r["enough"]), ({"long": 0.4, "short": 0.3}, False))
        self.assertAlmostEqual(r["exits"]["long"]["first"]["near"], p * 0.97)
        self.assertEqual(r["exits"]["long"]["first"]["stop"], 1.0)
        self.assertEqual((r["dated"], r["status"]["left"], r["symbol"]), (1.0, 0, "BTCUSDT"))
        self.assertIsNotNone(r["signs"]["short"][2], "l'estimation sur Binance est croisée")
        w = self.app.hyper_page("BTCUSDT", "24h")
        self.assertEqual((w["window"], w["long"]["n"], w["short"]["n"]), ("24h", 0, 1), "l'acheteur est entré il y a 48 heures, le vendeur il y a 5 heures")
        self.assertEqual(self.app.hyper_page("BTCUSDT", "3j")["long"]["n"], 1)
        self.assertEqual(self.app.hyper_page("BTCUSDT", "n'importe quoi")["window"], "")

    def test_pas_de_position_ou_pas_cotee(self):
        r = self.app.hyper_page("BTCUSDT")
        self.assertFalse(r["ready"])
        self.assertIn("status", r)
        self.fill()
        self.assertIn("SOL n'est pas cotée sur Hyperliquid", self.app.hyper_page("SOLUSDT")["why"])
        self.assertTrue(self.app.hyper_page("XRPUSDT")["off"])
        self.app.hyper = None
        self.assertIn("simulées", self.app.hyper_page("BTCUSDT")["why"])

    def test_adresse(self):
        self.fill()
        httpd = server.serve(self.app)
        import threading
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/hyper?symbol=BTCUSDT&w=3j", timeout=20) as r:
            raw = r.read()
        self.assertEqual(json.loads(raw)["window"], "3j")
        self.assertNotIn(b"0xaaaa", raw, "aucune adresse de compte ne sort du lecteur")

    def test_controle_des_donnees(self):
        row = lambda sym="BTCUSDT": next((x for g in checkup.gather(self.app, sym)["groups"] for x in g["rows"] if x["id"] == "hyper"), None)
        self.assertEqual(row()["name"], "Vraies positions (Hyperliquid)")
        self.fill()
        self.h.seen_t = self.h.now()
        x = row()
        self.assertEqual(x["state"], "ok", x)
        self.assertIsNone(row("SOLUSDT"), "paire absente de la bourse : rien à contrôler")
        self.h.ok_t -= 1000                                               # le direct marche, mais plus aucun compte n'est lu
        self.h.error = "Hyperliquid injoignable"
        x = row()
        self.assertNotEqual(x["state"], "ok")
        self.assertIn("injoignable", json.dumps(x, ensure_ascii=False))
        self.app.hyper = None
        self.assertIsNone(row())


class ReglageTest(unittest.TestCase):
    def test_reglage(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / ".env"
            for text, want in (("", True), ("TERMINAL_HYPER=0\n", False), ("TERMINAL_HYPER=1\n", True)):
                p.write_text(text)
                self.assertEqual(load_config(p).hyper_on, want)

    def test_seulement_en_donnees_reelles(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(server.default_hyper(Config(source="simulated", data_dir=t), None))
            self.assertIsNone(server.default_hyper(Config(source="binance", data_dir=t, hyper_on=False), None))
            h = server.default_hyper(Config(source="binance", symbols=("BTCUSDT", "PUMPUSDT"), data_dir=t), None)
            self.assertEqual(h.coins, {"BTCUSDT": "BTC", "PUMPUSDT": "PUMP"})
            self.assertEqual(h.path, Path(t) / "hyper" / "comptes.json.gz")

    def test_demarre_apres_l_ouverture_et_s_arrete(self):
        """Les prix, le graphique et les idées d'abord ; un changement de réglages arrête l'ancien lecteur et lance le nouveau."""
        made = []

        class Fake:
            def __init__(self):
                self.log, self.coins = [], {}
                made.append(self)

            def start(self):
                self.log.append("start")

            def stop(self):
                self.log.append("stop")
        old, server.default_hyper = server.default_hyper, lambda cfg, service: Fake()
        self.addCleanup(lambda: setattr(server, "default_hyper", old))
        with tempfile.TemporaryDirectory() as t:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=t, port=0), env_path=None)
            opening = [True]
            app._opening = lambda: opening[0]
            app.start_background()
            time.sleep(0.4)
            self.assertEqual(made[0].log, [])
            opening[0] = False
            end = time.time() + 10
            while not made[0].log and time.time() < end:
                time.sleep(0.05)
            self.assertEqual(made[0].log, ["start"])
            app._install(app.cfg)
            self.assertEqual((made[0].log, made[1].log), (["start", "stop"], ["start"]))
            app.shutdown()
            self.assertEqual(made[1].log, ["start", "stop"])

    def test_un_lecteur_en_panne_n_empeche_pas_l_ouverture(self):
        old = server.default_hyper
        self.addCleanup(lambda: setattr(server, "default_hyper", old))

        def broken(cfg, service):
            raise OSError("disque plein")
        server.default_hyper = broken
        with tempfile.TemporaryDirectory() as t:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=t, port=0), env_path=None)
            self.assertIsNone(app.hyper)
            self.assertIn("disque plein", app.hyper_page("BTCUSDT")["why"])

    def test_version(self):
        self.assertGreaterEqual(int(server.VERSION), 73)
        self.assertIn(f"NEED_API = {server.API_LEVEL};", read("app.js"))
        self.assertIn("## V73", (Path(server.__file__).parent / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
