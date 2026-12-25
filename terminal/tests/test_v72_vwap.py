"""V72 · VWAP : le trimestre, les étoiles (mesurées, selon l'âge de la ligne), de quel côté est le prix et depuis combien de jours, une ligne par
départ, étiquettes jamais l'une sur l'autre, anciens réglages repris une fois."""
from __future__ import annotations
import json
import math
import random
import shutil
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path

from config import Config
from data import reports
from engine import vwapx
from engine.atr import Candle, avg_price
from engine.periods import period_key
from server import App
from tests.test_v69 import PAGE, node, read
from tests.test_v72_page import WORDS
from tools import mesure_vwap as M

ROOT = Path(__file__).resolve().parent.parent
H, D = 3_600_000, 86_400_000


def ms(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp() * 1000)


def day(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc)


def hours_of(a, b, seed=5, p=100.0):
    """Bougies d'une heure au hasard, avec les dollars exacts (différents du prix typique)."""
    r, out = random.Random(seed), []
    for t in range(a, b, H):
        o, p = p, p * math.exp(r.gauss(0, 0.004))
        v, hi, lo = 100 + 50 * r.random(), max(o, p) * 1.002, min(o, p) * 0.998
        out.append(Candle(t, o, hi, lo, p, v, v / 2, v * (lo + (hi - lo) * r.random())))
    return out


class StarsTest(unittest.TestCase):
    def test_stars_are_the_shipped_measure(self):
        r = json.loads((ROOT / "reports" / "vwap_ALL.json").read_text(encoding="utf-8"))
        self.assertEqual(tuple(zip(r["ages"], r["score"])), vwapx.WEIGHT)
        self.assertEqual(r["stars"], [vwapx.stars_of(a) for a in r["ages"]])
        self.assertEqual(r["verdict"]["level"], "mid")                                 # une tendance, pas une preuve : l'effet change d'une année à l'autre
        self.assertGreaterEqual(r["coins"], 30)
        self.assertLess(max(abs(x["hold"] - x["chance"]) for x in r["contact"].values()), 0.02)       # aucune VWAP n'arrête le prix mieux qu'une ligne au hasard

    def test_stars_follow_the_age(self):
        want = {0: 1, 1: 1, 3: 1, 4: 2, 7: 2, 12: 2, 14: 3, 45: 3, 90: 3, 180: 3, 200: 2, 365: 2, 480: 2, 545: 1, 730: 1, 731: 0, 3000: 0}
        self.assertEqual({a: vwapx.stars_of(a) for a in want}, want)
        w = [vwapx.weight(a / 4) for a in range(1, 2920)]
        self.assertLess(max(abs(a - b) for a, b in zip(w, w[1:])), 0.03)               # pas de saut d'un jour à l'autre
        self.assertEqual((vwapx.weight(0.1), vwapx.weight(45), vwapx.weight(731)), (0.287, 0.936, 0.0))

    def test_the_name_does_not_matter(self):
        """Le 5 janvier, la VWAP de l'année n'a que cinq jours ; fin décembre, celle du mois est l'une des plus importantes."""
        a = {k: vwapx.rank(x, ms(2027, 1, 5)) for k, _, x in vwapx.band_anchors(ms(2027, 1, 5))}
        self.assertEqual([a[k]["stars"] for k in ("D", "W", "M", "Q", "Y", "pM", "pQ", "pY")], [1, 1, 2, 2, 2, 3, 3, 2])
        self.assertEqual((a["Y"]["age"], a["pQ"]["age"]), (4.0, 96.0))
        b = {k: vwapx.rank(x, ms(2026, 12, 24)) for k, _, x in vwapx.band_anchors(ms(2026, 12, 24))}
        self.assertEqual([b[k]["stars"] for k in ("D", "W", "pW", "M", "pM", "Q", "pQ", "Y", "pY")], [1, 1, 2, 3, 3, 3, 3, 2, 1])


class QuarterTest(unittest.TestCase):
    def test_key(self):
        self.assertEqual(period_key("Q", ms(2026, 1, 1)), period_key("Q", ms(2026, 3, 31, 23)))
        self.assertEqual(period_key("Q", ms(2026, 4, 1)), period_key("Q", ms(2026, 3, 31, 23)) + 1)
        self.assertEqual(period_key("Q", ms(2027, 1, 1)), period_key("Q", ms(2026, 12, 31)) + 1)

    def test_anchors(self):
        A = {k: a for k, _, a in vwapx.band_anchors(ms(2026, 2, 10, 5))}
        self.assertEqual((A["D"], A["Q"], A["pQ"], A["Y"]), (ms(2026, 2, 10), ms(2026, 1, 1), ms(2025, 10, 1), ms(2026, 1, 1)))
        A = {k: a for k, _, a in vwapx.band_anchors(ms(2026, 12, 24))}
        self.assertEqual((A["Q"], A["pQ"]), (ms(2026, 10, 1), ms(2026, 7, 1)))
        self.assertEqual(vwapx.KEY_VWAPS, ("D", "W", "pW", "M", "pM", "Q", "pQ", "Y", "pY"))

    def test_value_and_reset(self):
        """La VWAP du trimestre repart le 1er avril à 0 h, avec le prix moyen exact de chaque bougie (dollars / volume), pas (haut + bas + clôture) / 3."""
        h1 = hours_of(ms(2026, 3, 28), ms(2026, 4, 5))
        r = vwapx.series(h1, [k.t for k in h1], H, [])
        i = next(i for i, k in enumerate(h1) if k.t == ms(2026, 4, 1))
        self.assertEqual(r["cuts"]["Q"], [i])
        for j in (i, i + 1, len(h1) - 1):
            S = h1[i:j + 1]
            self.assertAlmostEqual(r["vwap"]["Q"][j], sum(k.q for k in S) / sum(k.v for k in S), places=9)
        S = h1[:i]
        self.assertAlmostEqual(r["vwap"]["Q"][i - 1], sum(k.q for k in S) / sum(k.v for k in S), places=9)
        typical = sum((k.h + k.l + k.c) / 3 * k.v for k in S) / sum(k.v for k in S)
        self.assertGreater(abs(r["vwap"]["Q"][i - 1] - typical), 1e-6)


class ByHandTest(unittest.TestCase):
    """Le même calcul, naïf : toutes les bougies de la période reprises une par une, sans rien garder. Bougies au hasard, avec des heures sans volume,
    des trous, des bougies de 5 minutes à la fin et un changement d'année au milieu."""

    @classmethod
    def setUpClass(cls):
        r, t0, p = random.Random(4), ms(2025, 11, 26, 5), 90_000.0
        cls.hours, cls.fine_from = [], ms(2026, 1, 13, 7)
        step = lambda: H if t < cls.fine_from else 300_000
        t = t0
        while t < ms(2026, 1, 15, 9) + 25 * 60_000:
            o, p = p, p * math.exp(r.gauss(0, 0.004))
            k = Candle(t, o, max(o, p) * (1 + r.random() * 0.003), min(o, p) * (1 - r.random() * 0.003), p, r.choice((0.0, 1.0, 50.0)) * r.random(), 0.0)
            gone = ms(2025, 12, 6, 20) <= t < ms(2025, 12, 9, 2) or r.random() < 0.02          # deux jours et demi sans rien, et des heures qui manquent
            if not gone:
                cls.hours.append(k)
            t += step()
        cls.start = staticmethod(lambda kind, x: {"D": x // D * D, "W": (x // D - (x // D + 3) % 7) * D, "M": ms(day(x).year, day(x).month, 1), "Q": ms(day(x).year, (day(x).month - 1) // 3 * 3 + 1, 1), "Y": ms(day(x).year, 1, 1)}[kind])
        cls.tape = vwapx._tape(cls.hours, cls.fine_from)

    def ends_with(self, k):
        return k.t + (H if k.t < self.fine_from else 300_000)

    def by_hand(self, since, end):
        """(VWAP, écart-type) des bougies parties depuis `since` et finies à `end`."""
        ks = [k for k in self.hours if k.t >= since and self.ends_with(k) <= end]
        v = sum(k.v for k in ks)
        if not v:
            return None
        m = sum(avg_price(k) * k.v for k in ks) / v
        inside = 1 / (24 * math.log(2))                                                 # ce que le prix a fait à l'intérieur de chaque bougie
        return m, math.sqrt(sum(k.v * ((avg_price(k) - m) ** 2 + inside * (k.h - k.l) ** 2) for k in ks) / v)

    def charts(self):
        a, z = self.hours[0].t, self.hours[-1].t
        for tf in (300_000, H, 4 * H, D):
            first = a // tf * tf - 3 * tf if tf > 300_000 else ms(2026, 1, 13)            # trois bougies d'avant les données : rien à y tracer
            yield tf, [t for t in range(first, z + 1, tf)], None
        yield 7 * D, [t for t in range(ms(2025, 11, 24), z + 1, 7 * D)], None
        yield 30 * D, [ms(2025, 11, 1), ms(2025, 12, 1), ms(2026, 1, 1)], [ms(2025, 12, 1), ms(2026, 1, 1), 1 << 62]

    def near(self, a, b, msg):
        self.assertEqual(a is None, b is None, msg)
        if a is not None:
            self.assertAlmostEqual(a / b, 1, places=10, msg=msg)

    def test_every_period_in_every_unit(self):
        seen = 0
        for tf, times, ends in self.charts():
            ends = ends or [t + tf for t in times]
            got = vwapx.read(self.tape, times, tf, [])
            self.assertEqual(list(got["vwap"]), [k for k, n in (("D", D), ("W", 7 * D), ("M", 28 * D), ("Q", 90 * D), ("Y", 365 * D)) if n > tf])
            for kind in got["vwap"]:
                cuts, before = [], None
                for i, e in enumerate(ends):
                    last = max((k.t for k in self.hours if self.ends_with(k) <= e), default=None)
                    if last is None:
                        self.assertIsNone(got["vwap"][kind][i])
                        continue
                    since = self.start(kind, last)
                    if before is not None and since != before:
                        cuts.append(i)
                    before = since
                    if tf <= H and i % 7:                                               # assez de points dans les petites unités
                        continue
                    want = self.by_hand(since, e)
                    self.near(got["vwap"][kind][i], want and want[0], (tf, kind, i))
                    if want and want[1] > 1e-3:
                        self.assertAlmostEqual(got["sd"][kind][i] / want[1], 1, places=5, msg=(tf, kind, i))
                    seen += 1
                self.assertEqual(got["cuts"][kind], cuts, (tf, kind))
        self.assertGreater(seen, 3000)

    def test_from_any_moment(self):
        a, z = self.hours[0].t, self.hours[-1].t
        moments = [a - 3 * H, a, a + 1, a + 7 * H, ms(2025, 12, 7, 5), ms(2025, 12, 31, 23), ms(2026, 1, 1), self.fine_from, self.fine_from + 300_000, z - H, z, z + 1]
        for tf, times, ends in self.charts():
            ends = ends or [t + tf for t in times]
            got = {x["label"]: x for x in vwapx.read(self.tape, times, tf, [(str(m), m) for m in moments], ())["avwap"]}
            bands = {x["key"]: x for x in vwapx.read_bands(self.tape, times, tf, [(str(m), "nom", m) for m in moments])}
            for m in moments:
                pick = [i for i in range(len(ends)) if tf > H or i % 13 == 0 or i == len(ends) - 1]       # un point sur treize dans les petites unités
                want = {i: self.by_hand(m, ends[i]) if ends[i] > m else None for i in pick}
                if not any(want.values()):
                    self.assertNotIn(str(m), got)
                    self.assertNotIn(str(m), bands)
                    continue
                self.assertEqual(str(m) in bands, m >= a - H, m)                         # partie avant les données : aucune bande inventée
                for i, w in want.items():
                    self.near(got[str(m)]["v"][i], w and w[0], (tf, m, i))
                    if str(m) in bands:
                        self.near(bands[str(m)]["v"][i], w and w[0], (tf, m, i))
                        if w and w[1] > 1e-3:
                            self.assertAlmostEqual(bands[str(m)]["sd"][i] / w[1], 1, places=5)
                if str(m) in bands:
                    self.assertEqual((bands[str(m)]["anchor"], bands[str(m)]["age"]), (m, round((z + 300_000 - m) / D, 2)))
        self.assertEqual(vwapx.read_bands(vwapx.Tape(), [a], H, [("x", "y", a)]), [])

    def test_anchors_on_the_extremes(self):
        """Le plus bas et le plus haut de l'année puis de trois mois ; deux points à moins de quatre jours n'en font qu'un."""
        r, now = random.Random(9), ms(2026, 6, 1)
        flat = lambda t, h=110.0, l=90.0: Candle(t, 100, h, l, 100, 1, 0)
        for n in range(60):
            span = r.choice((200, 239, 240, 241, 24 * 80, 24 * 91, 24 * 200, 24 * 500))
            ks = [flat(now - i * H + r.choice((0, 7 * 60_000)), 110 + r.random() * 9, 90 - r.random() * 9) for i in range(span, 0, -1)]
            want = []
            for days, lab in ((365, "1 an"), (90, "3 mois")):
                sub = [k for k in ks if k.t >= now - days * D]
                if len(sub) < 240:
                    continue
                for name, k in (("bas", min(sub, key=lambda k: k.l)), ("haut", max(sub, key=lambda k: k.h))):
                    if not any(abs(k.t - x[1]) <= 4 * D for x in want):
                        want.append((f"AVWAP {name} {lab}", k.t))
            self.assertEqual(vwapx.swing_anchors(ks, now), [(a, t // H * H) for a, t in want], (n, span))
        ks = [flat(now - i * H) for i in range(24 * 20, 0, -1)]
        for gap, count in ((96, 1), (97, 2)):                                          # quatre jours pile : le même endroit
            ks[100], ks[100 + 96], ks[100 + 97] = flat(ks[100].t, l=50.0), flat(ks[196].t), flat(ks[197].t)
            ks[100 + gap] = flat(ks[100 + gap].t, h=200.0)
            self.assertEqual(len(vwapx.swing_anchors(ks, now)), count, gap)

    def test_the_weight_between_two_measures(self):
        """Entre deux âges mesurés, l'importance suit une droite sur l'échelle des doublements ; les étoiles tombent aux seuils exacts."""
        for (a, x), (b, y) in zip(vwapx.WEIGHT, vwapx.WEIGHT[1:]):
            self.assertAlmostEqual(vwapx.weight(math.sqrt(a * b)), (x + y) / 2, places=9)      # à mi-chemin en doublements
            self.assertEqual((vwapx.weight(a), vwapx.weight(b)), (x, y))
        self.assertEqual([vwapx.weight(a) for a in (-1, 0, 0.5, 1)], [0.287] * 4)
        for w, stars in ((0.0, 0), (0.0999, 0), (0.1, 1), (0.333, 1), (1 / 3, 2), (0.666, 2), (2 / 3, 3), (1.0, 3)):
            with unittest.mock.patch.object(vwapx, "WEIGHT", ((1, w), (2, 0.0))):
                self.assertEqual((vwapx.stars_of(1), vwapx.stars_of(3)), (stars, 0), w)
        self.assertEqual(vwapx.rank(1000, 0), {"anchor": 1000, "age": 0.0, "stars": 1, "w": 0.287})       # horloge en avance : jamais un âge négatif
        self.assertEqual(vwapx.rank(0, round(10.12345 * D)), {"anchor": 0, "age": 10.12, "stars": 2, "w": round(vwapx.weight(10.12345), 3)})


class StandingTest(unittest.TestCase):
    def setUp(self):
        self.now = ms(2026, 12, 24, 5)
        self.h1 = hours_of(ms(2026, 6, 20), self.now)
        self.A = [a for a in vwapx.band_anchors(self.now) if a[0] in vwapx.KEY_VWAPS]
        self.tape = vwapx.Tape().add(self.h1, H)
        self.closes = {k.t // D: k.c for k in self.h1}

    def naive(self, anchor, upto):
        S = [k for k in self.h1 if anchor <= k.t < upto]
        return sum(k.q for k in S) / sum(k.v for k in S)

    def test_values_sides_and_days(self):
        p = self.h1[-1].c
        R = {r["key"]: r for r in vwapx.standing(self.tape, self.A, p, self.closes)}
        self.assertEqual(set(R), {"D", "W", "pW", "M", "pM", "Q", "pQ"})                # l'année n'est pas lue en entier : rien d'inventé
        for k, r in R.items():
            self.assertAlmostEqual(r["v"], self.naive(r["anchor"], self.now), places=9, msg=k)
            self.assertEqual(r["above"], p > r["v"])
            if k == "D":
                self.assertIsNone(r["days"])                                           # née aujourd'hui : aucune clôture à compter
                continue
            n, d = 0, self.now // D - 1
            while d * D >= r["anchor"] and (self.closes[d] > self.naive(r["anchor"], (d + 1) * D)) == r["above"]:
                n, d = n + 1, d - 1
            self.assertEqual(r["days"], n, k)

    def test_most_important_first_and_crossing_today(self):
        R = vwapx.standing(self.tape, self.A, 1e9, self.closes)
        self.assertEqual([r["w"] for r in R], sorted((r["w"] for r in R), reverse=True))
        self.assertTrue(all(r["above"] for r in R))
        lo, hi = vwapx.standing(self.tape, self.A, 0.01, self.closes), {r["key"]: r["days"] for r in R}
        for r in lo:                                                                   # l'un des deux côtés vient forcément d'être passé aujourd'hui
            if r["key"] != "D":
                self.assertEqual(min(r["days"], hi[r["key"]]), 0, r["key"])
        self.assertEqual(vwapx.standing(self.tape, self.A, 0, self.closes), [])
        self.assertEqual(vwapx.standing(vwapx.Tape(), self.A, 100, {}), [])


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp, port=0), env_path=None)
        cls.app.service.refresh_all()
        cls.m = cls.app.service.markets["BTCUSDT"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_state_and_series_agree(self):
        st = json.loads(json.dumps(self.app.service.get_state("BTCUSDT", "1h"), allow_nan=False))
        R = {r["key"]: r for r in st["vwaps"]}
        self.assertLessEqual({"D", "W", "pW", "M"}, set(R))
        self.assertEqual([r["w"] for r in st["vwaps"]], sorted((r["w"] for r in st["vwaps"]), reverse=True))
        s = self.m.vwap_series("1h", bands=list(vwapx.KEY_VWAPS))
        self.assertEqual({b["key"] for b in s["bands"]}, set(R))
        for b in s["bands"]:
            self.assertAlmostEqual(b["v"][-1], R[b["key"]]["v"], places=6, msg=b["key"])
            self.assertEqual((b["anchor"], b["stars"]), (R[b["key"]]["anchor"], R[b["key"]]["stars"]))
        self.assertEqual(set(s["at"]), {"D", "W", "M", "Q", "Y"})
        for k, a in s["at"].items():
            self.assertEqual(set(a), {"anchor", "age", "stars", "w"}, k)
        self.assertTrue(all("stars" in a and "anchor" in a for a in s["avwap"]))

    def test_read_once_per_new_price(self):
        a = self.m.vwaps()
        self.assertIs(self.m.vwaps(), a)                                               # rien de neuf : pas de nouveau calcul


# Un faux terminal pour vwaps.js : neuf VWAP au 24/12, prix 47 000, graphique de 1 000 pixels où un pixel vaut 50 $
FAKE = PAGE + WORDS + r"""
const DAY = 864e5, T0 = Date.UTC(2026, 11, 24, 12), A = {D: [24, 11], W: [21, 11], pW: [14, 11], M: [1, 11], pM: [1, 10], Q: [1, 9], pQ: [1, 6], Y: [1, 0], pY: [1, 0, 2025]};
const W = {D: .287, W: .34, pW: .62, M: .8, pM: .93, Q: .85, pQ: .69, Y: .41, pY: .15}, V = {D: 47200, W: 46100, pW: 45600, M: 47900, pM: 55300, Q: 62000, pQ: 66000, Y: 69000, pY: 84000};
const st9 = k => { const w = W[k]; return (w >= .1) + (w >= 1 / 3) + (w >= 2 / 3); };
const row = k => { const a = Date.UTC(A[k][2] || 2026, A[k][1], A[k][0]); return {key: k, label: k, v: V[k], sd: 500, above: 47000 > V[k], days: k === 'D' ? null : 3, anchor: a, age: (T0 - a) / DAY, stars: st9(k), w: W[k]}; };
const S = {symbol: 'BTCUSDT', tf: '4h', mainOpts: {vwapk: true, vwapSel: 'top', vbK: ['W', 'M']}, data: {symbol: 'BTCUSDT', candles: [], vwaps: Object.keys(A).map(row)}, series: null};
ctx.LT = LTF({st: S, PER: {d: '#d28e05', w: '#00a888', m: '#338ced', q: '#8fa832', y: '#e24d8b'}, TF_SEC: {'5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800}, num: (v, d) => v.toFixed(d).replace('.', ','), fmtP: p => String(Math.round(p)), livePrice: () => 47000});
ctx.Passe = {lower: (cs, t) => { let i = 0; while (i < cs.length && cs[i][0] < t) i++; return i; }};
load('vwaps.js'); const X = get('Vwaps');
"""


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
const keys = L => L.map(b => b.key).join(' ');
out.top4h = keys(X.chosen(S)); S.tf = '5m'; out.top5m = keys(X.chosen(S)); S.tf = '1d'; out.top1d = keys(X.chosen(S)); S.tf = '1w'; out.top1w = keys(X.chosen(S));
S.tf = '4h'; S.mainOpts.vwapSel = 'all'; out.all = keys(X.chosen(S)); S.tf = '1h'; out.all1h = keys(X.chosen(S)); S.tf = '4h'; S.mainOpts.vwapSel = 'top';
S.mainOpts.vwapM = true; out.own = keys(X.chosen(S)); S.mainOpts.vwapM = false; S.mainOpts.vwapb = true; out.bands = keys(X.chosen(S)); S.mainOpts.vwapb = false; S.mainOpts.vwapk = false; out.off = keys(X.chosen(S)); S.mainOpts.vwapk = true;
// début janvier : semaine, mois, trimestre et année peuvent partir du même jour
const jan = ['M', 'Q', 'Y', 'pQ'].map(k => ({...row(k), anchor: k === 'pQ' ? 1 : 2, stars: 1, w: .3})); out.jan = X.merge(jan).map(b => [b.key, b.short, b.keys.length]);
out.apr = X.merge([{...row('pQ'), anchor: 7}, {...row('Y'), anchor: 7}]).map(b => [b.key, b.short]);
// lignes à tracer : une couleur par durée, pointillés pour la période passée, plus épaisses si elles comptent, jamais une ancrée déjà tracée
S.series = {symbol: 'BTCUSDT', times: [], bands: Object.keys(A).map(k => ({...row(k), v: [V[k]]})), avwap: [{label: 'AVWAP mois préc.', anchor: row('pM').anchor}]};
const pick = l => [l.id, l.vw, l.color, l.w, l.st]; out.lines = X.lines(S.series, S).map(pick); S.mainOpts.avwap = true; out.twin = X.lines(S.series, S).map(l => l.id); S.mainOpts.avwap = false;
out.status = X.status('vwapk'); S.data.vwaps = []; out.wait = X.status('vwapk'); S.data.vwaps = Object.keys(A).map(row);
S.series.at = {M: {stars: 3}, Y: {stars: 2}}; out.solo = [words(X.status('vwapM')), words(X.status('vwapY')), X.status('vwapQ')];
out.other = (S.data.symbol = 'SOLUSDT', X.rows().length); S.data.symbol = 'BTCUSDT';
out.names = ['AVWAP mois préc.', 'AVWAP bas 1 an', 'AVWAP 2026-03-05', 'AVWAP autre'].map(X.anchorName); out.day = [X.day(row('Q').anchor), X.day(row('pW').anchor)];
out.room = [X.room(1100), X.room(500)];
// étiquettes : 100 bougies de 4 h, la vue s'arrête à la dernière, puis dans le passé
const N = 100, t0 = T0 / 1000 - (N - 1) * 14400, times = Array.from({length: N}, (_, i) => t0 + i * 14400); S.series.times = times; S.data.candles = times.map(t => [t]);
const y = v => 300 - (v - 47000) / 50, panel = to => ({candleBottom: h => h - 30, side: [], series: {priceToCoordinate: y}, layers: Object.fromEntries(X.lines(S.series, S).map(l => [l.id, {meta: {...l, v: times.map((_, i) => V[l.id.slice(2)] - (N - 1 - i) * 10)}}])),
  chart: {timeScale: () => ({getVisibleLogicalRange: () => ({from: to - 80, to}), timeToCoordinate: t => 5 * (t - t0) / 14400})}});
const see = (to, plotW) => { const p = panel(to); X.labels(p, {d: S.data, plotW}, 800); return p.side; };
const live = see(N - 1 + 20, 1100); out.live = live.map(q => [q.text, q.stars, q.tail, q.lead]); out.tip = words(live[0].html); out.bad = live.map(q => bad(q.html)).join('');
out.past = see(60, 1100).map(q => [q.text, q.tail, q.html, Math.round(q.y - y(V[q.text.includes('mois') ? 'M' : 'pW']))]); out.small = see(N - 1, 800).map(q => q.tail); out.phone = see(N - 1, 400).length;
V.pW = V.M + 100; S.data.vwaps = Object.keys(A).map(row); out.close = see(N - 1, 1100).map(q => [q.text, q.stars, (q.html.match(/<b>VWAP/g) || []).length]);
const last = panel(N - 1); S.series = null; X.labels(last, {d: S.data, plotW: 1100}, 800); out.none = last.side.length;
""")

    def test_the_five_that_matter(self):
        r = self.r
        self.assertEqual(r["top4h"], "pM Q M pQ pW")                                   # deux étoiles et plus, cinq au plus, la plus importante d'abord
        self.assertEqual(r["top5m"], "pM Q M pQ D")                                    # sous une heure par bougie, celle du jour reste
        self.assertEqual(r["top1d"], "pM Q M pQ pW".rsplit(" ", 1)[0] + " pW")          # semaine passée : 10 jours et demi, juste assez longue
        self.assertEqual(r["top1w"], "Q pQ Y")                                         # trop courtes pour des bougies d'une semaine : absentes
        self.assertEqual(r["all"], "pM Q M pQ pW Y W pY")
        self.assertEqual(r["all1h"], "pM Q M pQ pW Y W D pY")

    def test_never_drawn_twice(self):
        r = self.r
        self.assertEqual(r["own"], "pM Q pQ pW")                                       # « VWAP du mois » affichée à part
        self.assertEqual(r["bands"], "pM Q pQ pW")                                     # déjà dans les VWAP ancrées avec bandes
        self.assertEqual(r["off"], "")
        self.assertEqual(r["twin"], ["mKQ", "mKM", "mKpQ", "mKpW"])                    # le mois passé est déjà tracé par « VWAP ancrées »

    def test_one_line_per_start(self):
        self.assertEqual(self.r["jan"], [["Y", "mois · trimestre · année", 3], ["pQ", "trimestre passé", 1]])
        self.assertEqual(self.r["apr"], [["Y", "année"]])                               # au printemps, le trimestre passé part du 1er janvier : c'est l'année

    def test_lines(self):
        self.assertEqual(self.r["lines"], [["mKpM", "mois passé", "#338ced", 2, 2], ["mKQ", "trimestre", "#8fa832", 2, 0], ["mKM", "mois", "#338ced", 2, 0],
                                           ["mKpQ", "trimestre passé", "#8fa832", 2, 2], ["mKpW", "semaine passée", "#00a888", 1.5, 2]])

    def test_legend(self):
        r = self.r
        self.assertIn("prix au-dessus de 1 sur 5", r["status"])
        self.assertIn("Au-dessus de : semaine passée. En dessous de : mois passé, trimestre, mois, trimestre passé", r["status"])
        self.assertEqual((r["wait"], r["solo"], r["other"]), ("lecture…", ["★★★", "★★ ★", ""], 0))
        self.assertEqual(r["names"], ["mois passé", "du plus bas d'un an", "du 05/03/2026", "autre"])
        self.assertEqual(r["day"], ["1er octobre 2026", "14 décembre 2026"])

    def test_labels(self):
        r = self.r
        self.assertEqual(r["live"], [["VWAP mois passé", 3, "55300", True], ["VWAP mois", 3, "47900", True], ["VWAP semaine passée", 2, "45600", True]])     # le reste est hors de l'écran
        self.assertIn("Prix moyen payé depuis le 1er novembre 2026 : 55300 Le prix est en dessous de 15,0 % depuis 3 jours, à 16,6 écarts-types", r["tip"])
        self.assertIn("C'est une tendance, pas un mur", r["tip"])
        self.assertEqual(r["bad"], "")
        self.assertEqual([x[0] for x in r["past"]], ["VWAP mois passé", "VWAP mois", "VWAP semaine passée"])
        for text, tail, html, dy in r["past"][1:]:                                     # dans le passé : au bout de la ligne qu'on voit (39 bougies plus tôt), sans le prix d'aujourd'hui
            self.assertEqual((tail, html, dy), ("", "", 8), text)
        self.assertEqual(r["small"], ["", "", ""])
        self.assertEqual((r["phone"], r["none"], r["room"]), (0, 0, [205, 155]))
        self.assertEqual(r["close"], [["VWAP mois passé", 3, 1], ["VWAP mois + semaine passée", 3, 2]])      # au même prix : une étiquette, deux lignes au survol

    def test_details(self):
        """Épaisseurs, bonne courbe sous le bon nom, et chaque phrase de l'infobulle."""
        r = node(FAKE + r"""
out.width = [0, 1, 2, 3].map(X.width); out.room = [899, 900].map(X.room);
out.curves = (S.series = {symbol: 'BTCUSDT', times: [], bands: Object.keys(A).map(k => ({...row(k), v: [V[k]]}))}, X.lines(S.series, S).map(l => [l.at.key, l.v[0] === V[l.at.key]]));
out.merge = [['Y', 'pQ'], ['pQ', 'Y'], ['pM', 'pQ']].map(K => X.merge(K.map(k => ({...row(k), anchor: 7}))).map(b => [b.key, b.short]));
// un seul départ important, deux petits : sous une heure par bougie, celle du jour s'ajoute, pas les autres
const few = ['pM', 'W', 'D', 'pY'].map(k => ({...row(k), stars: k === 'pM' ? 3 : 1, age: 30})), K = (L, all, sec) => X.top(L, all, sec).map(b => b.key).join(' ');
out.few = [300, 3600, 14400].map(s => K(few, false, s)); out.long = [9.99, 10].map(age => K([{...row('pM'), age}], false, 86400));
out.stars = [null, 0, 1, 2, 3].map(n => X.stars(n).replace(/ title="[^"]*"/, '')); out.since = [null, 0, 1, 2].map(days => X.since({days}));
const one = (q, v, px) => { S.data.vwaps = q ? [{...row('M'), ...q}] : []; const h = X.tip({name: 'VWAP mois', at: row('M')}, v, px); return [words(h), (h.match(/class="(up|dn)"/) || [])[1] || ''].join('|'); };
out.tip = [one({v: 100, sd: 5, above: true, days: 1}, 100, 103), one({v: 100, sd: 1, above: true, days: 4}, 100, 98), one({v: 100, sd: 0, above: false, days: 0}, 100, 90), one(null, 100, 104), one({v: 100, sd: 5}, 100, 0), one({v: 100, sd: 5, above: false, days: 3}, 100, 90)];
""")
        self.assertEqual((r["width"], r["room"]), ([1, 1, 1.5, 2], [155, 205]))
        self.assertEqual(r["curves"], [[k, True] for k in ("pM", "Q", "M", "pQ", "pW")])       # sous le nom « mois », la courbe du mois
        self.assertEqual(r["merge"], [[["Y", "année"]], [["Y", "année"]], [["pM", "mois passé · trimestre passé"]]])
        self.assertEqual((r["few"], r["long"]), (["pM D", "pM", "pM"], ["", "pM"]))
        self.assertEqual(r["stars"], ["", '<span class="vst"><i>★★★</i></span>', '<span class="vst">★<i>★★</i></span>', '<span class="vst">★★<i>★</i></span>', '<span class="vst">★★★</span>'])
        self.assertEqual(r["since"], ["", " depuis aujourd'hui", " depuis 1 jour", " depuis 2 jours"])
        end = [t.split(" : ", 1)[1] for t in r["tip"]]
        self.assertEqual(end, ["100 Le prix est au-dessus de 3,0 % depuis 1 jour, à 0,6 écart-type|up", "100 Le prix est en dessous de 2,0 %, à 2,0 écarts-types|dn",      # le côté vient de changer : la durée ne vaut plus
                               "100 Le prix est en dessous de 10,0 % depuis aujourd'hui|dn", "100 Le prix est au-dessus de 4,0 %|up", "100|", "100 Le prix est en dessous de 10,0 % depuis 3 jours, à 2,0 écarts-types|dn"])

    def test_wiring(self):
        html, app, panels, desk = read("index.html"), read("app.js"), read("panels.js"), read("desk.js")
        self.assertIn('<script src="vwaps.js"></script>', html)
        self.assertIn("['Vwaps','vwaps.js']", app.replace(" ", ""))
        self.assertIn("Vwaps.ask(st).join() !== st.vwAsk) pollVP();", app)              # nouvelle semaine, premier état : les courbes sont demandées tout de suite
        self.assertIn("Vwaps.labels(this, L, h)", panels)
        self.assertNotIn("drawVwapTags", panels)
        self.assertRegex(desk, r"vwapk: \['VWAP importants'")
        self.assertRegex(desk, r"vwapQ: \['VWAP du trimestre'")
        self.assertIn("['vwap', 'VWAP']", read("rail.js"))
        self.assertIn(".vst{color:#fbb315", read("style.css"))


class LabelEdgesTest(unittest.TestCase):
    """Étiquettes des VWAP au bord droit : courbe qui s'arrête, sans importance connue, au bord de l'écran, plusieurs au même prix."""

    def test_edges(self):
        r = node(FAKE + r"""
const N = 50, t0 = T0 / 1000 - (N - 1) * 14400, times = Array.from({length: N}, (_, i) => t0 + i * 14400); S.data.candles = times.map(t => [t]); S.series = {symbol: 'BTCUSDT', times, bands: [], avwap: []};
const at = (k, w) => ({...row(k), w}), line = (vw, y, o = {}) => ({vw, color: '#' + vw, at: at('M', 0.5), v: times.map(() => y), ...o});       // le prix sert directement de hauteur
const see = (metas, {to = N - 1, plotW = 1100, h = 800} = {}) => { const p = {candleBottom: x => x - 30, side: [], series: {priceToCoordinate: v => v}, layers: Object.fromEntries(metas.map((m, i) => [i, {meta: m}])), chart: {timeScale: () => ({getVisibleLogicalRange: () => to == null ? null : {from: 0, to}, timeToCoordinate: t => (t - t0) / 14400})}};
  X.labels(p, {d: S.data, plotW}, h); return p.side; }, names = (...a) => see(...a).map(q => q.text.replace('VWAP ', ''));
const stop = k => line('a', 100, {v: times.map((_, i) => (i <= N - 1 - k ? 100 + i : null))});
out.ends = [0, 1, 3, 4, 60].map(k => see([stop(k)]).map(q => [q.x, q.v, q.y])); out.edge = [7.9, 8, 764, 764.1].map(y => names([line('a', y)]).length); out.other = names([null, {v: [1]}, line('a', 100)]);
out.plain = see([line('a', 100, {at: null})]).map(q => [q.w, q.stars, q.html, q.tail, q.lead]); out.width = [419, 420, X.room ? 899 : 0, 900].map(plotW => see([line('a', 100)], {plotW}).map(q => q.tail)); out.noView = names([line('a', 100)], {to: null}).length;
out.live = [N - 1, N - 2, N - 3].map(to => see([line('a', 100)], {to}).map(q => [q.x, q.tail, !!q.html])[0]);
// de la plus importante à la moins importante ; à moins de 9 points l'une de l'autre, une seule étiquette, trois noms au plus
const L = [line('petite', 104, {at: at('W', 0.1)}), line('grande', 100, {at: at('M', 0.9)}), line('sans', 95, {at: null}), line('moyenne', 108, {at: at('Q', 0.5)}), line('loin', 109, {at: at('Y', 0.2)}), line('quatrième', 101, {at: at('pY', 0.05)})];
out.join = see(L).map(q => [q.text, q.y, q.w, (q.html.match(/<b>/g) || []).length, (q.html.match(/tendance, pas un mur/g) || []).length, q.col]); out.br = see([line('a', 100, {at: null}), line('b', 101)]).map(q => q.html.startsWith('<br>'));
S.series.times = []; out.empty = names([line('a', 100)]).length;
""")
        self.assertEqual(r["ends"], [[[49, 149, 149]], [[48, 148, 148]], [[46, 146, 146]], [], []])       # arrêtée depuis plus de trois bougies : pas d'étiquette loin de la ligne
        self.assertEqual((r["edge"], r["other"], r["noView"], r["empty"]), ([0, 1, 1, 0], ["a"], 0, 0))
        self.assertEqual(r["plain"], [[0, None, "", "100", True]])
        self.assertEqual(r["width"], [[], [""], [""], ["100"]])                           # téléphone : rien ; petit écran : sans le prix
        self.assertEqual(r["live"], [[49, "100", True], [48, "100", True], [47, "", False]])
        self.assertEqual([x[:3] for x in r["join"]], [["VWAP grande + moyenne + petite", 100, 0.9], ["VWAP loin + quatrième", 109, 0.2], ["VWAP sans", 95, 0]])
        self.assertEqual([x[3:] for x in r["join"]], [[6, 1, "#grande"], [4, 1, "#loin"], [0, 0, "#sans"]])
        self.assertEqual(r["br"], [False])


class MigrationTest(unittest.TestCase):
    """Une vue de la V71 qui montrait des VWAP reçoit « VWAP importants » ; les anciennes restent dans la légende, masquées. Une seule fois."""

    def test_old_settings(self):
        desk = read("desk.js")
        a, b = desk.index("  const OLD_VWAP = "), desk.index("  const allowed = k =>")
        r = node("const cut = " + json.dumps(desk[a:b]) + r""";
vm.runInContext('var T = (() => {' + cut + 'return vwap72; })();', ctx); const f = get('T'), go = e => { f(e); return e; };
out.day = go({vwap: true, vol: true}); out.many = go({vwapW: true, vwapb: true, vwapM: false, avwap: true}); out.none = go({vol: true, vwap: false}); out.done = go({vwapk: false, vwap: true}); f(null);
""")
        self.assertEqual(r["day"], {"vwap": False, "vol": True, "vwapk": True})
        self.assertEqual(r["many"], {"vwapW": False, "vwapb": False, "vwapM": False, "avwap": True, "vwapk": True})     # les VWAP ancrées à une date : ton choix, on n'y touche pas
        self.assertEqual(r["none"], {"vol": True, "vwap": False})
        self.assertEqual(r["done"], {"vwapk": False, "vwap": True})
        self.assertIn("if (!w.v72) {", desk)
        self.assertIn("w.v72 = 1;", desk)


class PanelTest(unittest.TestCase):
    """Panneau « Niveaux », onglet VWAP : du plus haut au plus bas, le prix au milieu."""

    def test_tab(self):
        r = node(FAKE + r"""
load('viz.js', 'rail.js'); const R = get('Rail');
out.has = typeof (R._ && R._.vwaps); if (R._ && R._.vwaps) { R._.set({LT: ctx.LT}); const h = R._.vwaps(47000); out.text = words(h); out.bad = bad(h); out.stars = (h.match(/class="vst"/g) || []).length; S.data.vwaps = []; out.empty = words(R._.vwaps(47000)); }
""")
        self.assertEqual(r["has"], "function")
        t = r["text"]
        self.assertTrue(t.startswith("Le prix est au-dessus de 2 VWAP sur 7 parmi celles qui comptent (★★ et plus)"), t[:120])
        order = ["84000", "69000", "66000", "62000", "55300", "47900", "47200", "47000", "46100", "45600"]
        self.assertEqual(sorted(order, key=t.index), order)
        self.assertIn("en dessous depuis 3 j", t)
        self.assertIn("+17,7 %", t)
        self.assertEqual((r["bad"], r["stars"]), ("", 9))
        self.assertIn("Lecture des VWAP", r["empty"])


class MeasureTest(unittest.TestCase):
    """L'outil de mesure, sur de petites séries dont on connaît la réponse."""

    def test_sides(self):
        S = [(100 + i, 100.0 + i, 1.0, 100.0 + i) for i in range(60)]                  # hausse régulière : toujours au-dessus de la moyenne des derniers jours
        out = M.sides(S)
        self.assertEqual(len(out[7]), 60 - 14 - 6)
        self.assertTrue(all(x[1] for x in out[7]))
        d, up, r7, r14 = out[3][0]
        self.assertEqual(d, 102)                                                       # le jour lu, jamais un jour d'après
        self.assertAlmostEqual(r7, 100 * math.log(109 / 102))
        self.assertAlmostEqual(r14, 100 * math.log(116 / 102))
        self.assertEqual(out[1], [])                                                   # un seul jour : prix égal à sa moyenne, ni l'un ni l'autre

    def test_gap(self):
        L = [(i, i % 2 == 0, 3.0 if i % 2 == 0 else 1.0, 0.0) for i in range(400)]
        g, e = M.gap(L, 0)
        self.assertAlmostEqual(g, 2.0)
        self.assertAlmostEqual(e, 0.0, places=9)
        self.assertEqual(M.gap(L[:40], 0), (None, None))                               # trop peu de cas : rien

    def test_walk_counts_a_bounce_and_a_break(self):
        W, A, P = [100.0] * 40, [10.0] * 40, [1] * 40
        bar = lambda h, l, c: (0, h, l, c, 1.0, c)
        far = [bar(112, 108, 110)] * 3
        self.assertEqual(M.walk(far + [bar(110, 99, 101)] + [bar(106, 101, 105)] * 36, W, A, P, 0.0, 0), (1, 1))      # touchée puis repoussée de 5
        self.assertEqual(M.walk(far + [bar(110, 99, 99)] + [bar(99, 94, 95)] * 36, W, A, P, 0.0, 0), (0, 1))          # touchée puis traversée
        self.assertEqual(M.walk(far + [bar(112, 108, 110)] * 37, W, A, P, 0.0, 0), (0, 0))                            # jamais touchée

    def test_scores(self):
        C = {f"d{h}": [[float(i), 1.0] for i in range(len(M.AGES))] for h in M.HZ}
        s = M.scores(C, C)
        self.assertEqual((s[0], s[-1], len(s)), (0.0, 1.0, len(M.AGES)))


class StudyTest(unittest.TestCase):
    def test_card(self):
        b = reports.brief([str(ROOT / "reports")], "ALL", "vwap")
        self.assertEqual(b["badge"]["state"], "mid")
        self.assertIn("4,7 points de mieux en 14 jours sur BTC, 2,1 sur 31 cryptos", b["badge"]["short"])
        self.assertTrue(10 <= len(b["badge"]["short"]) <= 120)
        self.assertEqual([x[0] for x in b["figure"]["rows"]], ["1 jour", "7 jours", "45 jours", "6 mois", "2 ans"])
        r = node(PAGE + WORDS + "const B0 = " + json.dumps(b) + r""";
load('viz.js', 'backtest.js'); const B = get('Backtest')._; ctx.LT = LTF({num: (v, d) => v.toFixed(d).replace('.', ',')}); const h = B.part('figure')(B0); out.t = words(h); out.bad = bad(h);""")
        self.assertEqual(r["bad"], "")
        self.assertIn("Bitcoin 1 jour 1,7 7 jours 3,3 45 jours 4,7 6 mois 4,9 2 ans 1,0 31 cryptos", r["t"])
        self.assertIn("vwap: ['De quel côté des VWAP'", read("backtest.js"))


if __name__ == "__main__":
    unittest.main()
