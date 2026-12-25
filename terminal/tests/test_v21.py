"""Absorptions, règle de la V72 : beaucoup d'ordres agressifs arrivent à un BOUT de la bougie et le prix revient quand même. Où sont-ils arrivés (chaque
transaction, ou les bougies plus fines), détection, prix montré, cassure, mesure appariée, service, outil. (Avant la V72 : le delta de toute la bougie.)"""
from __future__ import annotations
import json
import math
import random
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from engine import absorption as ab
from engine import fine
from engine.atr import Candle
from engine.footprint import from_trades

H, M5 = 3_600_000, 300_000
DAY0 = int(datetime(2026, 3, 2, tzinfo=timezone.utc).timestamp() * 1000)


def market(n, seed=2, rate=0.0, effect=0.0):
    """(bougies d'une heure, flux aux deux bouts) : flux ordinaire, jamais deux fois l'habitude ; une part `rate` de bougies où de gros ordres sont
    encaissés, suivies d'un mouvement `effect` dans le sens de l'absorption."""
    r, b, flow, p, drift = random.Random(seed), fine.Bars(H), [], 100.0, 0.0
    for i in range(n):
        o, p = p, p * math.exp(r.gauss(drift, 0.003))
        drift *= 0.6
        hi, lo, v = max(o, p) * (1 + 0.002 * r.random()), min(o, p) * (1 - 0.002 * r.random()), 100 * (1 + 0.3 * r.random())
        x, y = r.uniform(-3, 3), r.uniform(-3, 3)
        if rate and r.random() < rate:
            if 2 * p - hi - lo >= 0:
                x, drift = -20.0, effect
            else:
                y, drift = 20.0, -effect
        flow.append((15 + x / 2, 15 - x / 2, 15 + y / 2, 15 - y / 2))
        b.append(DAY0 + i * H, o, hi, lo, p, v, x + y)
    return b, flow


def add(b, flow, o, h, l, c, v, low=(5, 5), high=(5, 5)):
    b.append(b.t[-1] + H, o, h, l, c, v, low[0] - low[1] + high[0] - high[1])
    flow.append((*low, *high))


class DetectTests(unittest.TestCase):
    def test_only_orders_taken_at_one_end_of_a_candle_that_comes_back(self):
        b, flow = market(200)
        self.assertEqual(ab.detect(b, flow), [])                                 # flux ordinaire : rien
        p = b.c[-1]
        add(b, flow, p, p + 0.3, p - 1, p + 0.2, 200, low=(2, 60))               # vendeurs encaissés tout en bas, la bougie finit en haut
        add(b, flow, p, p + 0.3, p - 1, p - 0.9, 200, low=(2, 60))               # les mêmes ventes, mais la bougie finit en bas : elles ont fait baisser le prix
        add(b, flow, p, p + 1, p - 0.3, p - 0.2, 200, high=(60, 2))              # acheteurs encaissés tout en haut
        add(b, flow, p, p + 1, p - 0.3, p - 0.2, 200, low=(60, 2))               # les mêmes achats, mais en bas : ce n'est pas une absorption
        ev = ab.detect(b, flow)
        self.assertEqual([(e["side"], e["t"]) for e in ev], [("bull", b.t[200]), ("bear", b.t[202])])
        s, a = ev
        self.assertEqual((s["price"], a["price"]), (b.l[200], b.h[202]))
        self.assertEqual((s["qty"], a["qty"]), (60, 60))
        self.assertTrue(s["z"] <= -3 and s["strong"] and s["extreme"] and s["vr"] > 1.3)
        self.assertEqual(s["end"], s["t"] + H)

    def test_strong_needs_volume_and_three_times_the_usual(self):
        self.assertEqual([ab.is_strong(*x) for x in ((-3.0, 1.3), (3.2, 1.2), (2.9, 2.0), (None, 2.0), (4.0, None))], [True, False, False, False, False])
        b, flow = market(200)
        p = b.c[-1]
        add(b, flow, p, p + 0.3, p - 1, p + 0.2, 115, low=(2, 60))               # gros flux, volume ordinaire
        self.assertEqual([e["strong"] for e in ab.detect(b, flow)], [False])

    def test_broken_only_by_a_close_beyond_the_edge(self):
        b, flow = market(200)
        p = b.c[-1]
        add(b, flow, p, p + 0.3, p - 1, p + 0.2, 200, low=(2, 60))
        add(b, flow, p, p + 0.3, p - 1.5, p, 110)                                # passée dessous puis revenue : elle tient encore
        self.assertIsNone(ab.detect(b, flow)[0]["broken"])
        add(b, flow, p, p, p - 1.5, p - 1.2, 110)                                # clôture dessous : cassée, à l'heure de cette clôture
        self.assertEqual(ab.detect(b, flow)[0]["broken"], b.t[202] + H)

    def test_one_mark_per_cluster(self):
        b, flow = market(200)
        p = b.c[-1]
        for sold in (30, 80, 40):
            add(b, flow, p, p + 0.3, p - 1, p + 0.2, 200, low=(2, sold))
        ev = ab.detect(b, flow)
        self.assertEqual([(e["qty"], e["top"]) for e in ev], [(30, False), (80, True), (40, False)])
        self.assertEqual(len(ab.detect(b, flow, last=1)), 1)

    def test_nothing_from_the_future(self):
        """Une absorption déjà vue ne change plus quand de nouvelles bougies arrivent (sauf si elle casse)."""
        b, flow = market(900, 7, 0.02)
        seen = {e["t"]: e for e in ab.detect(b, flow)}
        for n in (300, 500, 700):
            cut = fine.Bars(H)
            for i in range(n):
                cut.append(b.t[i], b.o[i], b.h[i], b.l[i], b.c[i], b.v[i], b.d[i])
            got = ab.detect(cut, flow[:n])
            self.assertEqual([e["t"] for e in got], [t for t in seen if t < b.t[0] + n * H])
            for e in got:
                for k in ("side", "price", "z", "vr", "strong", "extreme", "qty"):
                    self.assertEqual(e[k], seen[e["t"]][k], k)

    def test_missing_flow_is_not_zero_flow(self):
        b, flow = market(300, 3, 0.03)
        self.assertTrue(ab.detect(b, flow))
        self.assertEqual(ab.detect(b, [None] * len(b)), [])                      # rien de lu : rien de montré
        holes = [None if 40 <= i < 60 else f for i, f in enumerate(flow)]
        first = [i for i, z in enumerate(ab.features(b, holes)[0]) if z is not None][0]
        self.assertEqual(first, ab.N_NORM + 20)                                  # l'habitude se compte sur 96 bougies vraiment lues


class PlaceTests(unittest.TestCase):
    """Où les ordres sont arrivés : la même réponse avec chaque transaction et, à peu près, avec les bougies de 5 minutes."""

    @classmethod
    def setUpClass(cls):
        r, cls.rows, cls.sub, cls.bars = random.Random(4), [], fine.Bars(M5), fine.Bars(H)
        t = DAY0
        path = [100, 99.6, 99.2, 98.8, 98.4, 98.1, 98.05, 98.3, 98.9, 99.4, 99.8, 100.1, 100.2]
        for k in range(12):
            T = []
            for j in range(60):
                p = round(path[k] + (path[k + 1] - path[k]) * j / 60 + r.uniform(-.05, .05), 2)
                q, sell = r.uniform(1, 3), r.random() < 0.5
                if k in (4, 5, 6) and j % 3 == 0:                                # les vendeurs frappent vers 98,1
                    p, q, sell = round(98.10 + r.uniform(-.03, .03), 2), 40.0, True
                T.append((p, q, sell, t + j * 5000))
            cls.rows += T
            ps = [x[0] for x in T]
            buy = sum(q for p, q, s, _ in T if not s)
            v = sum(q for _, q, _, _ in T)
            cls.sub.append(t, ps[0], max(ps), min(ps), ps[-1], v, 2 * buy - v)
            t += M5
        S = cls.sub
        cls.bars.append(DAY0, S.o[0], max(S.h), min(S.l), S.c[-1], sum(S.v), sum(S.d))
        cls.fp = from_trades(cls.rows, 0.01, 0.01)
        cls.fp.cover(DAY0, DAY0 + H)
        cls.lo, cls.hi = cls.bars.l[0], cls.bars.h[0]

    def brute(self):
        a, b = self.lo + 0.25 * (self.hi - self.lo), self.hi - 0.25 * (self.hi - self.lo)
        s = lambda ok, sell: sum(q for p, q, m, _ in self.rows if ok(p) and m == sell)
        return s(lambda p: p <= a, False), s(lambda p: p <= a, True), s(lambda p: p >= b, False), s(lambda p: p >= b, True)

    def test_exact_flow_is_the_sum_of_the_trades(self):
        got = ab.ends_exact(self.fp, DAY0, DAY0 + H, self.lo, self.hi)
        for x, y in zip(got, self.brute()):
            self.assertAlmostEqual(x, y, places=4)
        self.assertGreater(got[1], 5 * got[0])                                   # les vendeurs dominent tout en bas

    def test_from_finer_candles(self):
        got = ab.ends(self.bars, self.sub)[0]
        self.assertGreater(got[1], 0.8 * self.brute()[1])                        # l'essentiel des ventes du bas est retrouvé
        self.assertGreater(got[1], 3 * got[0])
        short = fine.Bars(M5)
        for i in range(11):                                                      # une bougie de 5 minutes manque : pas de réponse, plutôt qu'une fausse
            short.append(*(getattr(self.sub, k)[i] for k in "tohlcvd"))
        self.assertEqual(ab.ends(self.bars, short), [None])
        same = fine.Bars(H)
        self.assertEqual(ab.ends(self.bars, same), [None])                       # bougies pas plus fines : idem

    def test_price_shown_is_where_they_hit(self):
        p, exact = ab.place("bull", DAY0, DAY0 + H, self.lo, self.hi, self.fp, self.sub)
        self.assertTrue(exact)
        self.assertAlmostEqual(p, 98.10, delta=0.06)
        q, exact = ab.place("bull", DAY0, DAY0 + H, self.lo, self.hi, None, self.sub)
        self.assertFalse(exact)
        self.assertAlmostEqual(q, 98.2, delta=0.2)
        self.assertEqual(ab.place("bear", DAY0, DAY0 + H, self.lo, self.hi, None, None), (self.hi, False))      # rien de lu : le bout de la bougie

    def test_footprint_of_another_market_is_refused(self):
        """Une empreinte qui ne parle pas de la même bougie (plus de 2 % du volume dehors) n'est jamais utilisée."""
        self.assertIsNone(ab.ends_exact(self.fp, DAY0, DAY0 + H, self.lo + 5, self.hi + 5))
        self.assertIsNone(ab.ends_exact(self.fp, DAY0, DAY0 + 2 * H, self.lo, self.hi))                          # pas lue en entier
        self.assertIsNone(ab.ends_exact(None, DAY0, DAY0 + H, self.lo, self.hi))
        self.assertEqual(ab.place("bull", DAY0, DAY0 + H, self.lo + 5, self.hi + 5, self.fp, None), (self.lo + 5, False))


class StudyTests(unittest.TestCase):
    def test_study_finds_planted_effect_and_not_noise(self):
        st = ab.study(*market(30000, 4, 0.02, 0.003))
        self.assertTrue(st["ready"])
        self.assertEqual((st["bull"]["verdict"]["up"], st["bear"]["verdict"]["up"]), ("net", "net"))
        p = st["bull"]["h"]["4"]["up"]
        self.assertGreater(p["rate"], p["control"] + 0.1)
        st0 = ab.study(*market(30000, 4, 0.02, 0.0))
        self.assertNotIn("net", (st0["bull"]["verdict"]["up"], st0["bear"]["verdict"]["up"]))
        self.assertLess(abs(st0["bull"]["h"]["4"]["up"]["diff"]), 0.06)
        self.assertEqual(set(st0["bull"]["h"]), {str(h) for h in st0["horizons"]})
        rep = ab.report("TEST", {"1h": st, "4h": {"ready": False}}, "essai", "outil", 1, 0.1)
        self.assertEqual((rep["kind"], rep["origin"], rep["version"]), ("absorption", "outil", ab.VERSION))
        self.assertTrue(rep["summary"] and all(x["tf"] == "1h" for x in rep["summary"]))
        self.assertIn("Ventes absorbées", rep["summary"][0]["text"] + rep["summary"][1]["text"])
        c = ab.compact(st)
        self.assertEqual((c["unit"], c["primary"]), ("1 heure", 4))
        self.assertIn("strong", c["bull"])
        self.assertLessEqual(st["bull"]["strong"]["n"], st["bull"]["n"])
        json.dumps(rep, allow_nan=False)
        self.assertEqual(ab.study(*market(200, 1))["ready"], False)

    def test_real_delta(self):
        cs = [Candle(i * H, 1, 1, 1, 1, 10, 4) for i in range(400)]
        self.assertTrue(ab.has_real_delta(cs))
        self.assertFalse(ab.has_real_delta([Candle(k.t, k.o, k.h, k.l, k.c, k.v, 0.0) for k in cs]))      # delta inconnu : jamais estimé


class ByHandTests(unittest.TestCase):
    """Tout est recalculé une deuxième fois, sans une ligne du moteur, d'après la règle écrite en tête de engine/absorption.py, et comparé chiffre par chiffre."""

    def test_flow_at_both_ends_from_finer_candles(self):
        """Le quart le plus bas et le quart le plus haut ; une bougie plus fine y compte si son prix typique y est, bord compris."""
        r, asked = random.Random(5), 0
        for ratio in (2, 3, 4, 12):
            step = H // ratio
            bars, sub, want, t = fine.Bars(H), fine.Bars(step), [], DAY0
            for i in range(120):
                part, k0 = [], r.choice((0, 0, 0, 0, 0, 1))                          # de temps en temps, la première bougie fine manque
                for k in range(ratio):
                    lo = r.randint(0, 40)
                    c = (t + k * step, lo + r.randint(0, 6), lo + 12, lo, lo + 3 * r.randint(0, 4), float(r.randint(1, 50)), float(r.randint(-40, 40)))
                    part.append(c)
                    if k >= k0:
                        sub.append(*c)
                lo, hi = min(c[3] for c in part), max(c[2] for c in part)
                bars.append(t, part[0][1], hi, lo, part[-1][4], sum(c[5] for c in part), sum(c[6] for c in part))
                x = [0.0] * 4
                for c in part:
                    typical, buys, sells = (c[2] + c[3] + c[4]) / 3, (c[5] + c[6]) / 2, (c[5] - c[6]) / 2
                    if (typical - lo) * 4 <= hi - lo:
                        x[0], x[1] = x[0] + buys, x[1] + sells
                    if (hi - typical) * 4 <= hi - lo:
                        x[2], x[3] = x[2] + buys, x[3] + sells
                want.append(tuple(x) if k0 == 0 and ratio >= 3 else None)
                t += H * r.choice((1, 1, 1, 1, 2))                                   # et de temps en temps, une bougie entière
            got = ab.ends(bars, sub)
            self.assertEqual([g is None for g in got], [w is None for w in want], ratio)
            for g, w in zip(got, want):
                if w:
                    asked += 1
                    for a, b in zip(g, w):
                        self.assertAlmostEqual(a, b, places=6)
        self.assertGreater(asked, 250)

    def test_price_shown(self):
        """Avec chaque transaction : la tranche (un douzième de la bougie) du quart concerné où les agressifs dominent le plus, à leur prix moyen. Sinon, d'après les bougies fines."""
        r = random.Random(9)
        for case in range(120):
            tick, rows, sub = r.choice((0.01, 0.1)), [], fine.Bars(M5)
            wide = r.randint(8, 90)                                                  # bougie de 8 à 90 pas
            for k in range(12):
                T = [(r.randint(1000, 1000 + wide), float(r.randint(1, 30)), r.random() < 0.5) for _ in range(r.randint(1, 6))]
                rows += [(i * tick, q, sell, DAY0 + k * M5 + 5) for i, q, sell in T]
                px, v, d = [i * tick for i, _, _ in T], sum(q for _, q, _ in T), sum(-q if sell else q for _, q, sell in T)
                sub.append(DAY0 + k * M5, px[0], max(px), min(px), px[-1], v, d)
            I = [round(p / tick) for p, *_ in rows]
            lo, hi = min(I), max(I)
            if lo == hi or (hi - lo) % 12 == 6:                                      # (un douzième pile entre deux pas : l'arrondi n'a pas de bonne réponse)
                continue
            fp = from_trades(rows, tick, tick)
            fp.cover(DAY0, DAY0 + H)
            for side in ("bull", "bear"):
                inside = (lambda i: (i - lo) * 4 <= hi - lo) if side == "bull" else (lambda i: (hi - i) * 4 <= hi - lo)
                hit = lambda i, sells: sum(q for (p, q, sell, _), j in zip(rows, I) if j == i and sell == sells and inside(j))
                n, best = max(1, round((hi - lo) / 12)), None
                for i in range(lo, hi + 1):                                          # au même solde, la tranche la plus basse
                    if any(j == i and inside(j) for j in I):
                        net = sum(hit(j, side == "bull") - hit(j, side == "bear") for j in range(i, i + n))
                        if best is None or net > best[0]:
                            best = net, i
                q = sum(hit(j, side == "bull") for j in range(best[1], best[1] + n))
                got = ab.place(side, DAY0, DAY0 + H, lo * tick, hi * tick, fp, None)
                if q:
                    self.assertTrue(got[1])
                    self.assertAlmostEqual(got[0], sum(j * tick * hit(j, side == "bull") for j in range(best[1], best[1] + n)) / q, places=5, msg=(case, side))
                a, b = lo * tick, hi * tick
                near = [(((h + l + c) / 3), (v - d) / 2 if side == "bull" else (v + d) / 2) for h, l, c, v, d in zip(sub.h, sub.l, sub.c, sub.v, sub.d)]
                near = [(p, q) for p, q in near if (p <= a + (b - a) / 4 + 1e-7 if side == "bull" else p >= b - (b - a) / 4 - 1e-7)]      # bord compris
                got = ab.place(side, DAY0, DAY0 + H, a, b, None, sub)
                q = sum(q for _, q in near)
                self.assertFalse(got[1])
                self.assertAlmostEqual(got[0], sum(p * q for p, q in near) / q if q else (a if side == "bull" else b), places=6)
        self.assertEqual(ab.place("bull", DAY0, DAY0 + H, 100.0, 100.0, fp, None), (100.0, False))      # bougie sans amplitude

    def usual(self, b, flow):
        """Par bougie : (z du bas, z du haut, volume relatif, amplitude relative, distance clôture - bas, plus bas des 12 dernières ?, plus haut ?), refaits de zéro à chaque bougie."""
        n, out, atr = len(b), [], None
        for i in range(n):
            before, row = [j for j in range(i) if flow[j] is not None][-96:], None
            if flow[i] is not None and len(before) == 96:
                rms = lambda a, c: math.sqrt(sum((flow[j][a] - flow[j][c]) ** 2 for j in before) / 96)
                prev = range(max(0, i - 12), i)
                row = ((flow[i][0] - flow[i][1]) / rms(0, 1), (flow[i][2] - flow[i][3]) / rms(2, 3), b.v[i] * 96 / sum(b.v[j] for j in before), (b.h[i] - b.l[i]) / atr,
                       (b.c[i] - b.l[i]) / atr, all(b.l[i] <= b.l[j] for j in prev), all(b.h[i] >= b.h[j] for j in prev))
            out.append(row)
            tr = max(b.h[i], b.c[i - 1]) - min(b.l[i], b.c[i - 1]) if i else b.h[0] - b.l[0]
            atr = tr if atr is None else atr + (tr - atr) / 14
        return out

    @staticmethod
    def kind(b, i, u):
        """Ventes encaissées en bas (1), achats encaissés en haut (-1), rien (0)."""
        half = b.c[i] - (b.h[i] + b.l[i]) / 2
        if not u:
            return 0
        low, high = u[0] <= -2 and half >= -1e-12, u[1] >= 2 and half <= 1e-12
        return (1 if -u[0] >= u[1] else -1) if low and high else 1 if low else -1 if high else 0

    def market(self, n, seed, rate, effect):
        """Le marché d'en haut, avec des trous dans le flux et quelques bougies où les deux bouts sont chargés."""
        b, flow = market(n, seed, rate, effect)
        r = random.Random(seed)
        for i in range(n):
            if r.random() < 0.01:
                flow[i] = None
                continue
            if r.random() < 0.15 or abs(flow[i][1] - flow[i][0]) > 10 or abs(flow[i][3] - flow[i][2]) > 10:
                b.v[i] *= r.choice((1.0, 1.7))                                       # de quoi avoir des absorptions fortes, et des bougies semblables pour les comparer
            if r.random() < 0.03:
                x, y = r.uniform(10, 25), r.uniform(10, 25)
                b.h[i], b.l[i] = math.ceil(b.h[i] * 512) / 512, math.floor(b.l[i] * 512) / 512                # des nombres ronds : la clôture est pile au milieu
                flow[i], b.c[i] = (5.0, 5.0 + x, 5.0 + y, 5.0), (b.h[i] + b.l[i]) / 2
        return b, flow

    def test_marks(self):
        for seed, n, last in ((11, 900, None), (12, 700, 150), (13, 400, 400)):
            b, flow = self.market(n, seed, 0.05, 0.001)
            U = self.usual(b, flow)
            want = [i for i in range(96, n) if self.kind(b, i, U[i])]
            got = ab.detect(b, flow, last=last)
            want = [i for i in want if last is None or i >= n - last]
            self.assertEqual([e["t"] for e in got], [b.t[i] for i in want])
            self.assertGreater(len(want), 4)
            force = {i: (abs(U[i][0 if self.kind(b, i, U[i]) > 0 else 1]) >= 3 and U[i][2] >= 1.3, abs(round(U[i][0 if self.kind(b, i, U[i]) > 0 else 1], 2))) for i in want}
            for i, e in zip(want, got):
                up, u = self.kind(b, i, U[i]) > 0, U[i]
                sold = (b.v[i] - b.d[i]) / 2 if up else (b.v[i] + b.d[i]) / 2
                broken = [b.t[j] + H for j in range(i + 1, n) if (b.c[j] < b.l[i] if up else b.c[j] > b.h[i])]
                self.assertEqual((e["side"], e["price"], e["end"], e["qty"], e["broken"], e["extreme"]),
                                 ("bull" if up else "bear", b.l[i] if up else b.h[i], b.t[i] + H, flow[i][1 if up else 2], broken[0] if broken else None, u[5 if up else 6]))
                self.assertAlmostEqual(e["z"], u[0 if up else 1], delta=0.0051)
                self.assertAlmostEqual(e["vr"], u[2], delta=0.0051)
                self.assertAlmostEqual(e["part"], min(1.0, e["qty"] / sold), delta=0.00051)
                self.assertAlmostEqual(e["clv"], (b.c[i] - (b.h[i] + b.l[i]) / 2) / ((b.h[i] - b.l[i]) / 2), delta=0.00051)
                self.assertEqual(e["strong"], force[i][0])
                around = [j for j in want if j != i and abs(j - i) <= 3 and (self.kind(b, j, U[j]) > 0) == up]
                self.assertEqual(e["top"], all(force[i] > force[j] or (force[i] == force[j] and i < j) for j in around), (seed, i))      # une seule marque par grappe

    def test_measure(self):
        """La mesure : chaque absorption face à vingt bougies semblables au flux ordinaire, les plus proches dans le temps."""
        n = 4200
        b, flow = self.market(n, 21, 0.08, 0.0012)
        U, st = self.usual(b, flow), ab.study(b, flow)
        hs = (1, 4, 12, 24, 72)
        self.assertEqual((st["ready"], st["bars"], st["from"], st["to"], st["step"], tuple(st["horizons"]), st["primary"]), (True, n, b.t[96], b.t[-1], H, hs, 4))
        for hz in hs:
            self.assertAlmostEqual(st["base"][str(hz)], sum(b.c[k + hz] > b.c[k] for k in range(96, n - hz)) / (n - hz - 96))
        for name, up in (("bull", 1), ("bear", -1)):
            z, back = 0 if up > 0 else 1, lambda i: U[i][4] if up > 0 else U[i][3] - U[i][4]                 # distance entre la clôture et le bout testé
            ends_well = lambda i: (b.c[i] - (b.h[i] + b.l[i]) / 2) * up >= -1e-12
            calm = [j for j in range(96, n - 1) if U[j] and abs(U[j][z]) < 1 and ends_well(j)]

            def after(i, hz):
                if i + hz >= n:
                    return None
                holds = min(b.l[i + 1:i + hz + 1]) > b.l[i] if up > 0 else max(b.h[i + 1:i + hz + 1]) < b.h[i]
                return float((b.c[i + hz] - b.c[i]) * up > 0), float(holds), 100 * up * (b.c[i + hz] / b.c[i] - 1)
            cases = []
            for i in (i for i in range(96, n - 1) if self.kind(b, i, U[i]) == up):
                like = [j for j in calm if j != i and U[j][5 if up > 0 else 6] == U[i][5 if up > 0 else 6] and abs(U[j][3] / U[i][3] - 1) <= 0.3 and abs(U[j][2] / U[i][2] - 1) <= 0.3
                        and abs(back(j) - back(i)) <= max(0.1, 0.3 * back(i))]
                like = sorted(like, key=lambda j: (abs(j - i), j))[:20]
                if len(like) >= 3:
                    cases.append((i, like))
            total = sum(1 for i in range(96, n - 1) if self.kind(b, i, U[i]) == up)
            got = st[name]
            self.assertEqual((got["n"], got["matched"], got["extreme"]), (total, len(cases), sum(U[i][5 if up > 0 else 6] for i, _ in cases)))
            self.assertAlmostEqual(got["per1000"], 1000 * total / (n - 96), delta=0.0051)
            strong = [(i, x) for i, x in cases if abs(U[i][z]) >= 3 and U[i][2] >= 1.3]
            half = (n + 96) // 2
            self.assertGreater(min(len(cases), len(strong)), 60)

            def same(agg, sel, hz):
                rows = []
                for i, like in sel:
                    x, ys = after(i, hz), [y for y in (after(j, hz) for j in like) if y]
                    if x and ys:
                        rows.append([(x[k], sum(y[k] for y in ys) / len(ys)) for k in range(3)])
                m = len(rows)
                for k, key in enumerate(("up", "hold", "ret")):
                    g = agg[key]
                    self.assertEqual(g["n"], m)
                    if m < 30:
                        self.assertIsNone(g["diff"])
                        continue
                    X, Y = [r[k][0] for r in rows], [r[k][1] for r in rows]
                    gap = [x - y for x, y in zip(X, Y)]
                    mean = sum(gap) / m
                    spread = math.sqrt(sum((q - mean) ** 2 for q in gap))
                    t = mean * m / spread if k < 2 else mean / (spread / math.sqrt(m - 1) / math.sqrt(m))
                    for a, want in ((g["rate" if k < 2 else "mean"], sum(X) / m), (g["control"], sum(Y) / m), (g["diff"], mean), (g["t"], t)):
                        self.assertAlmostEqual(a, want, places=7, msg=(name, key, hz))

            def word(all_, one, two):
                t, d, d1, d2 = all_["t"], all_["diff"], one["diff"], two["diff"]
                if t is None:
                    return "insuffisant"
                clear, both = abs(t) >= 2, d1 is not None and d2 is not None and min(d1, d2, d) * max(d1, d2, d) > 0
                return ("net" if d > 0 else "contraire") if clear and both else "instable" if clear else "hasard"
            for hz in hs:
                same(got["h"][str(hz)], cases, hz)
            first, second = [x for x in cases if x[0] < half], [x for x in cases if x[0] >= half]
            same(got["first"], first, 4)
            same(got["second"], second, 4)
            same(got["extremeOnly"], [x for x in cases if U[x[0]][5 if up > 0 else 6]], 4)
            S = got["strong"]
            self.assertEqual(S["n"], len(strong))
            self.assertAlmostEqual(S["per1000"], 1000 * len(strong) / (n - 96), delta=0.0051)
            same(S["agg"], strong, 4)
            same(S["first"], [x for x in strong if x[0] < half], 4)
            same(S["second"], [x for x in strong if x[0] >= half], 4)
            for k in ("up", "hold"):
                self.assertEqual(got["verdict"][k], word(got["h"]["4"][k], got["first"][k], got["second"][k]))
                self.assertEqual(S["verdict"][k], word(S["agg"][k], S["first"][k], S["second"][k]))

    def test_words(self):
        """Les verdicts : net ou contraire quand l'écart dépasse deux fois le hasard et garde son sens dans chaque moitié."""
        v = lambda t, d, a, b: ab._verdict({"t": t, "diff": d}, {"diff": a}, {"diff": b})
        self.assertEqual([v(2.0, 0.1, 0.1, 0.1), v(-2.0, -0.1, -0.1, -0.2), v(2.0, 0.1, -0.1, 0.1), v(2.0, 0.1, 0.1, None), v(1.99, 0.1, 0.1, 0.1), v(None, None, 0.1, 0.1), v(3.0, 0.1, 0.0, 0.1)],
                         ["net", "contraire", "instable", "instable", "hasard", "insuffisant", "instable"])
        few = ab._paired([[(1, 0.5)]] * 29)
        self.assertEqual((few["n"], few["rate"], few["t"]), (29, None, None))
        self.assertEqual(ab._paired([[(1, 0.5)], [(0, 0.5)]] * 15)["rate"], 0.5)
        self.assertEqual([ab.unit_label(x) for x in (M5, 3 * M5, H, 4 * H, 24 * H, 7)], ["5 minutes", "15 minutes", "1 heure", "4 heures", "1 jour", "bougies"])

    def test_report(self):
        """Le rapport : les constats les plus nets d'abord, puis par unité de temps ; la phrase des « fortes » seulement si elles sont mesurées."""
        side = lambda word, strong: {"n": 40, "verdict": {"up": word, "hold": "hasard"}, "h": {"4": {"up": {"rate": 0.6, "control": 0.5, "diff": 0.1, "t": 2.4}, "hold": {"rate": 0.7, "control": 0.65}}},
                                     "strong": {"n": 12, "verdict": {"up": "hasard", "hold": "hasard"}, "agg": {"up": {"rate": strong, "control": 0.5}, "hold": {"rate": None, "control": None}}}}
        st = lambda step, a, b, strong=None: {"ready": True, "step": step, "primary": 4, "bars": 900, "from": DAY0 + step, "to": DAY0 + 90 * step, "bull": side(a, strong), "bear": side(b, strong)}
        rep = ab.report("BTC", {"1d": st(24 * H, "hasard", "net"), "5m": st(M5, "insuffisant", "contraire", 0.61), "4h": st(4 * H, "net", "instable"), "1h": {"ready": False}, "15m": None}, "s", "o", 1)
        self.assertEqual([(x["verdict"], x["tf"], x["side"]) for x in rep["summary"]],
                         [("net", "4h", "bull"), ("net", "1d", "bear"), ("contraire", "5m", "bear"), ("instable", "4h", "bear"), ("hasard", "1d", "bull"), ("insuffisant", "5m", "bull")])
        self.assertEqual(rep["period"], {"from": DAY0 + M5, "to": DAY0 + 90 * 24 * H, "text": "2026-03-02 → 2026-05-31"})
        text = {(x["tf"], x["side"]): x["text"] for x in rep["summary"]}
        self.assertEqual(text["4h", "bull"], "Ventes absorbées (BTC, bougies de 4 heures, 40 cas) : dans les 4 bougies suivantes, le prix monte 60 % du temps, contre 50 % après une bougie semblable au flux "
                                             "ordinaire (écart +10,0 points, statistique 2,4) : effet net et stable. Le plus bas de la bougie tient 70 % du temps, contre 65 % : pas d'écart démontré.")
        self.assertTrue(text["5m", "bear"].endswith(" Les fortes seulement (12 cas, celles que le graphique montre par défaut) : le prix baisse 61 % du temps, contre 50 % : pas d'écart démontré."))
        c = ab.compact(st(4 * H, "net", "instable", 0.61))
        self.assertEqual((c["unit"], c["bars"], c["bull"]["up"], c["bull"]["upCtl"], c["bull"]["hold"], c["bull"]["holdCtl"], c["bull"]["verdict"], c["bear"]["verdict"], c["bear"]["strong"]["up"]),
                         ("4 heures", 900, 0.6, 0.5, 0.7, 0.65, "net", "instable", 0.61))
        self.assertEqual((ab.compact({"ready": False}), ab.summary(None), ab.report("X", {}, "s", "o", 1)["period"]["text"]), (None, [], "—"))


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from config import Config
        from server import App
        cls.cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=tempfile.mkdtemp(), port=0)
        cls.app = App(cls.cfg, env_path=None)
        cls.app.service.refresh_all()
        cls.m = cls.app.service.markets["BTCUSDT"]

    def test_state(self):
        found = 0
        for tf, unit in (("5m", "5m"), ("1h", "1h"), ("4h", "1h"), ("1d", "4h")):        # simulé : pas de transactions, donc bougies d'une heure sur le graphique 1 h
            a = self.m.state(tf)["absorb"]
            self.assertEqual((a["real"], a["unit"], a["simulated"]), (True, unit, True), tf)
            found += len(a["events"])
            for e in a["events"]:
                self.assertTrue((e["z"] <= -2) if e["side"] == "bull" else (e["z"] >= 2))
                self.assertTrue(e["usd"] > 0 and e["qty"] > 0 and not e["exact"])
        self.assertGreater(found, 0)
        self.assertEqual(self.m.state("1w")["absorb"]["events"], [])                     # une semaine par bougie : rien à montrer

    def test_no_report_written_by_the_terminal(self):
        self.app.service.load_absorb("BTCUSDT")
        self.assertFalse((Path(self.cfg.data_dir) / "reports").exists())
        lec = self.app.service.lecture("BTCUSDT")
        self.assertTrue(lec["ready"])
        from data import reports
        self.assertIn("absorption", reports.KINDS)


class ToolTests(unittest.TestCase):
    def test_tool_needs_real_delta_and_writes_report(self):
        from tools import run_absorption_study as tool
        d, r, b, p = Path(tempfile.mkdtemp()), random.Random(7), fine.Bars(60_000), 100.0
        for i in range(12_000):
            o, p = p, p * math.exp(r.gauss(0, 0.0008))
            b.append(DAY0 + i * 60_000, o, max(o, p) * 1.0002, min(o, p) * 0.9998, p, 10 + r.random(), r.uniform(-4, 4))
        b.build_cum()
        b.save(d / "b1m.bin")
        with self.assertRaises(SystemExit):                                     # pas de meta Binance : refuse
            tool.main(["SOLUSDT", "--folder", str(d), "--out", str(d / "out"), "--tfs", "5m"])
        (d / "meta.json").write_text(json.dumps({"source": "Binance Vision (futures), volume acheteur agressif reel"}), encoding="utf-8")
        with self.assertRaises(SystemExit):                                     # bougies de 5 minutes absentes : pas de mesure en 1 h
            tool.main(["SOLUSDT", "--folder", str(d), "--out", str(d / "out"), "--tfs", "1h"])
        self.assertEqual(tool.main(["SOLUSDT", "--folder", str(d), "--out", str(d / "out"), "--tfs", "5m,15m"]), 0)
        rep = json.loads((d / "out" / "absorption_SOL.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["origin"], rep["label"], rep["version"]), ("outil", "SOL", ab.VERSION))
        self.assertTrue(rep["tfs"]["5m"]["ready"])


if __name__ == "__main__":
    unittest.main()
