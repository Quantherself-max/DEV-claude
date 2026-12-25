"""V72 · profils de volume : des niveaux qui ne sautent plus pour rien (POC au milieu de la zone la plus échangée, zone de valeur à 70 % exactement,
lignes d'un nombre entier de pas de cotation), les bougies d'une minute à la place de celles de 5, le profil exact de n'importe quelle période, et la
page qui calcule comme le moteur."""
from __future__ import annotations
import json
import math
import random
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from decimal import Decimal
from fractions import Fraction
from http.server import ThreadingHTTPServer
from pathlib import Path

from config import Config
from data.simulated import SimulatedSource
from engine import sessionvp as vp
from engine import vpx
from engine.atr import Candle
from server import App, make_handler
from tests.test_data_server import NOW
from tests.test_v69 import PAGE, node, read

MIN, M5, H, D = 60_000, 300_000, 3_600_000, 86_400_000


def bell(n, at, wide, high):
    return [high * math.exp(-((j + 0.5 - at) / wide) ** 2) for j in range(n)]


def walk(n, seed=1, p=60_000.0, tick=0.1, vol=0.0009, span=M5, t0=0):
    """Bougies au hasard, prix sur des pas de cotation."""
    r, out, q = random.Random(seed), [], lambda x: round(round(x / tick) * tick, 10)
    for i in range(n):
        o, p = p, p * math.exp(r.gauss(0, vol))
        hi, lo, v = max(o, p) * (1 + r.random() * vol), min(o, p) * (1 - r.random() * vol), 5 + 100 * r.random() ** 3
        out.append(Candle(t0 + i * span, q(o), q(hi), q(lo), q(p), v, v * r.random(), 0.0))
    return out


def inside(vol, lo, hi):
    """Volume entre deux positions (en lignes, avec décimales)."""
    return sum(v * max(0.0, min(hi, j + 1) - max(lo, j)) for j, v in enumerate(vol))


class RuleTest(unittest.TestCase):
    def test_a_broad_zone_beats_one_tall_row(self):
        """Un seul prix très échangé (un gros ordre) ne fait pas le POC : la zone où le marché a travaillé, si."""
        vol = [a + b for a, b in zip(bell(200, 60, 12, 50), bell(200, 150, 20, 8))]
        self.assertAlmostEqual(vp.points(vol, 0, 1.0)["poc"], 60, delta=0.6)
        vol[150] = 90.0                                                                 # la ligne la plus longue est ailleurs
        self.assertEqual(max(range(200), key=lambda j: vol[j]), 150)
        x = vp.points(vol, 0, 1.0)
        self.assertAlmostEqual(x["poc"], 60, delta=0.6)
        self.assertEqual(x["pocZone"], [56, 64])                                        # 4 % de 200 lignes

    def test_two_peaks_almost_equal_do_not_flip(self):
        """Deux zones presque à égalité (8 % d'écart), 6 % de bruit sur chaque ligne : le POC reste dans la plus échangée."""
        base, r = [a + b for a, b in zip(bell(300, 80, 14, 108), bell(300, 230, 14, 100))], random.Random(2)
        rows = lambda: [v * (1 + r.gauss(0, 0.06)) for v in base]
        news = [vp.points(rows(), 0, 1.0)["poc"] for _ in range(200)]
        longest = [max(range(300), key=lambda j, q=q: q[j]) for q in (rows() for _ in range(200))]
        self.assertLessEqual(sum(abs(p - 80) > 50 for p in news), 1)
        self.assertGreater(sum(abs(p - 80) > 50 for p in longest), 4)                    # avec la ligne la plus longue : ailleurs une fois sur vingt

    def test_value_area_holds_exactly_seventy_percent(self):
        r = random.Random(4)
        for n in (1, 2, 3, 7, 40, 173, 400):
            for _ in range(30):
                vol = [r.random() ** 4 if r.random() > 0.1 else 0.0 for _ in range(n)]
                if not sum(vol):
                    continue
                a, b = vp.zone(vol)
                lo, hi = vp.limits(vol, a, b)
                got = inside(vol, lo, hi) / sum(vol)
                self.assertTrue(0 <= lo <= a < b <= hi <= n)
                if (lo, hi) == (a, b):
                    self.assertGreaterEqual(got, 0.7 - 1e-9)                             # la zone du POC tient déjà plus de 70 %
                else:
                    self.assertAlmostEqual(got, 0.7, places=9)

    def test_flat_profile_is_read_in_the_middle(self):
        x = vp.points([1.0] * 100, 1000, 0.5)
        self.assertEqual((x["poc"], x["val"], x["vah"]), (525.0, 507.5, 542.5))
        self.assertEqual(vp.points([3.0], 7, 0.5), {"poc": 3.75, "vah": 4.0, "val": 3.5, "pocZone": [3.5, 4.0]})
        self.assertEqual(vp.points([0, 0, 5.0, 0, 0], 10, 2.0)["pocZone"], [24.0, 26.0])

    def test_where_the_lines_fall_does_not_matter(self):
        """Mêmes échanges, lignes décalées d'une demi-hauteur ou deux fois plus hautes : mêmes niveaux, à 1 % de la hauteur près."""
        r = random.Random(7)
        for _ in range(25):
            m = r.choice((300, 380))
            tiny = [v * (0.7 + 0.6 * r.random()) for v in [a + b for a, b in zip(bell(4 * m, r.uniform(0.2, 0.8) * 4 * m, 0.3 * m, 10), bell(4 * m, r.uniform(0.1, 0.9) * 4 * m, 0.5 * m, 6))]]
            a = vp.points([sum(tiny[i:i + 4]) for i in range(0, 4 * m, 4)], 0, 4.0)
            b = vp.points([sum(tiny[:2])] + [sum(tiny[i:i + 4]) for i in range(2, 4 * m, 4)], 0, 4.0)       # première ligne à moitié pleine : prix - 2
            c = vp.points([sum(tiny[i:i + 8]) for i in range(0, 4 * m, 8)], 0, 8.0)
            for k in ("poc", "vah", "val"):
                self.assertLess(abs(a[k] - (b[k] - 2)), 0.012 * 4 * m, k)
                self.assertLess(abs(a[k] - c[k]), 0.012 * 4 * m, k)


class RowsTest(unittest.TestCase):
    def test_rows_hold_a_whole_number_of_ticks(self):
        r = random.Random(9)
        for _ in range(3000):
            unit, h = r.choice((0.1, 0.01, 1e-6, 0.5, 5.0)), 10 ** r.uniform(-4, 5)
            s = vp.row_step(h, unit=unit)
            k = s / unit
            self.assertAlmostEqual(k, round(k), places=6)                                # ni 2,5 pas (2 prix puis 3), ni un demi-pas (une ligne sur deux vide)
            self.assertGreaterEqual(round(k), 1)
            self.assertLessEqual(h / s, vp.FINE * (1 + 1e-9))
            if k > 1.5:
                self.assertGreater(h / s, vp.FINE / 2.6)
        self.assertEqual([vp.row_step(h, 100, 1.0) for h in (240, 250, 260, 900)], [5, 5, 5, 10])        # 2,5 sauté
        self.assertEqual((vp.row_step(100, 100), vp.row_step(240, 100)), (1, 2.5))        # sans pas connu : l'ancienne règle

    def test_every_price_of_a_regular_market_weighs_the_same(self):
        """Autant de transactions à chaque pas de cotation : toutes les lignes sont égales (avec 2,5 pas, elles alternaient de 50 %)."""
        for ticks in (900, 1100, 1700, 2400):
            step = vp.row_step(ticks * 0.1, unit=0.1)
            n = int(round(ticks * 0.1 / step))
            count = [0] * (n + 1)
            for i in range(ticks):
                count[int((i * 0.1 + 0.05) / step)] += 1
            self.assertEqual(len(set(count[:ticks // round(step / 0.1)])), 1)

    def test_grouped_rows_keep_every_unit_on_round_prices(self):
        r = random.Random(3)
        for n in (30, 100, 101, 399, 777, 4100):
            vol, k0 = [r.random() for _ in range(n)], r.randrange(5000)
            g, a, k = vp.group(vol, k0)
            self.assertAlmostEqual(sum(g), sum(vol), places=8)
            self.assertLessEqual(len(g), 101)
            self.assertIn(k, vp.PACKS)
            self.assertAlmostEqual(g[3], sum(v for j, v in enumerate(vol) if (k0 + j) // k == a + 3), places=9)
            self.assertLessEqual(a * k, k0)

    def test_the_profile_that_is_sent(self):
        ks = walk(288)
        p = vp.build(ks, unit=0.1)
        self.assertGreater(len(p["rows"]), 150)
        self.assertEqual(len(p["rows"][0]), 3)
        self.assertEqual(p["coarse"] / p["step"], round(p["coarse"] / p["step"]))
        self.assertAlmostEqual(sum(r[1] for r in p["rows"]) / sum(k.v for k in ks), 1, places=4)
        self.assertAlmostEqual(p["volume"], sum(k.v for k in ks), places=6)
        self.assertTrue(all(len(("%.9g" % r[1]).replace(".", "").replace("-", "").split("e")[0].strip("0")) <= 5 for r in p["rows"]))
        self.assertEqual(p["developing"][-1], [ks[-1].t, p["poc"], p["vah"], p["val"]])   # le tracé dans la journée finit sur les niveaux affichés
        x = vpx.build(ks, 0, ks[-1].t + M5, unit=0.1)
        self.assertEqual([x[k] for k in ("poc", "vah", "val", "pocZone", "step")], [p[k] for k in ("poc", "vah", "val", "pocZone", "step")])
        self.assertEqual(len(x["rows"][0]), 3)


class OtherWayTest(unittest.TestCase):
    """Les mêmes calculs écrits d'une autre façon, au plus simple, comparés sur des centaines de profils tirés au hasard. Les volumes sont des nombres
    entiers, souvent à égalité : c'est là que les niveaux se trompent."""

    def profiles(self, count, sizes, high=9, seed=5):
        r = random.Random(seed)
        for _ in range(count):
            n = r.choice(sizes)
            hills = [(r.random() * n, 1 + r.random() * n / 6, r.random()) for _ in range(r.choice((0, 1, 2, 3, 4)))]
            yield [int(high * min(1.0, sum(h * math.exp(-((j - at) / w) ** 2) for at, w, h in hills) + r.random() * r.choice((0.1, 0.5)))) for j in range(n)]
        yield from ([1] * 40, [5] + [0] * 39, [0] * 39 + [5], [0] * 20 + [3] * 2 + [0] * 18, [3] * 10 + [0] * 30, [7, 0, 0, 7] * 10)

    def test_round_steps(self):
        round_ = sorted(m * 10.0 ** e for e in range(-9, 12) for m in (1, 2, 2.5, 5))
        r = random.Random(3)
        for x in [10 ** r.uniform(-6, 8) for _ in range(300)] + [1, 2, 2.5, 5, 10, 0.001, 0.05, 25000, 3, 7.5]:
            self.assertAlmostEqual(vp.nice_step(x) / next(s for s in round_ if s >= x * (1 - 1e-9)), 1, places=9, msg=x)
        self.assertEqual([vp.nice_step(x) for x in (0, -3)], [1.0, 1.0])
        whole = sorted(m * 10 ** e for e in range(12) for m in (1, 2, 5)) + [25 * 10 ** e for e in range(11)]
        for _ in range(500):
            unit, rows, h = r.choice((0.1, 0.01, 1e-6, 5.0)), r.choice((1, 4, 100, 400)), 10 ** r.uniform(-3, 5)
            k = h / max(4, rows) / unit
            n = 1 if k <= 1 + 1e-9 else min(x for x in whole if x >= k * (1 - 1e-9))
            self.assertAlmostEqual(vp.row_step(h, rows, unit) / (n * unit), 1, places=9, msg=(h, rows, unit))
        for k, n in ((1, 1), (1.01, 2), (2, 2), (2.01, 5), (2.4, 5), (5, 5), (5.1, 10), (10, 10), (11, 20), (20, 20), (21, 25), (25, 25), (26, 50), (101, 200), (201, 250)):
            self.assertAlmostEqual(vp.row_step(k * 400 * 0.1, 400, 0.1), n * 0.1, places=9, msg=k)
        self.assertEqual([vp.row_step(400, 400, u) for u in (None, 0, -1)], [1.0] * 3)
        self.assertEqual(vp.row_step(0, 400, 0.1), 0.1)
        self.assertEqual(vp.PACKS[:10] + vp.PACKS[-1:], (1, 2, 4, 5, 10, 20, 40, 50, 100, 200, 5_000_000))

    def test_volume_follows_the_path(self):
        """Chaque pas de prix traversé reçoit la même part, autant de fois que le prix y passe ; un pas appartient à une seule ligne."""
        r = random.Random(8)
        for i in range(400):
            per, k0 = r.choice((1, 2, 5, 7)), r.randrange(50, 90)
            lo = k0 * per + r.randrange(per)
            o, c = (lo + r.randrange(12) for _ in range(2))
            h, l = max(o, c) + r.randrange(6), max(lo, min(o, c) - r.randrange(6))
            for path in (True, False):
                turns = ((o, l, h, c) if c >= o else (o, h, l, c)) if path else (l, h)
                cells = [x for a, b in zip(turns, turns[1:]) for x in range(min(a, b), max(a, b))] or [c]
                n = (h // per) - k0 + 1
                want = [0.0] * n
                for x in cells:
                    want[x // per - k0] += 8.0 / len(cells)
                vol, buy, unit = [1.0] * n, [2.0] * n, r.choice((1.0, 0.1, 25.0))
                vp.spread(Candle(0, o * unit, h * unit, l * unit, c * unit, 8.0, 3.0), k0, n, per * unit, vol, buy, path)
                for a, b, w in zip(vol, buy, want):
                    self.assertAlmostEqual(a - 1, w, places=6, msg=(i, path, o, h, l, c, per))
                    self.assertAlmostEqual(b - 2, w * 3 / 8, places=6)
        for v in (0.0, -1.0):
            vol = [0.0] * 3
            vp.spread(Candle(0, 1, 3, 1, 2, v, 0.0), 0, 3, 1.0, vol, [0.0] * 3)
            self.assertEqual(vol, [0.0] * 3)
        vol, buy = [0.0] * 3, [0.0] * 3                                                 # hors des lignes : contre le bord, rien ne se perd
        for p in (2.0, 90.0):
            vp.spread(Candle(0, p, p, p, p, 4.0, 1.0), 10, 3, 1.0, vol, buy)
        vp.spread(Candle(0, 50.2, 50.8, 50.2, 50.8, 5.0, 2.0), 10, 3, 1.0, vol, buy)
        self.assertEqual((vol, buy), ([4.0, 0.0, 9.0], [1.0, 0.0, 3.0]))
        vol = [0.0] * 3
        vp.spread(Candle(0, 5.5, 5.5, 5.5, 5.5, 0.25, 0.0), 10, 3, 0.5, vol, [0.0] * 3)        # moins d'une pièce échangée compte aussi
        self.assertEqual(vol, [0.0, 0.25, 0.0])
        vol = [0.0] * 3
        vp.spread(Candle(0, 5.0, 20.0, 5.0, 20.0, 15.0, 0.0), 10, 3, 1.0, vol, [0.0] * 3)      # bougie plus haute que les lignes : seule sa part à l'intérieur
        self.assertEqual(vol, [1.0, 1.0, 1.0])

    def test_zone_and_value_area(self):
        """La tranche la plus lourde parmi toutes, puis l'extension ligne par ligne, en fractions exactes."""
        for vol in self.profiles(500, (1, 2, 3, 12, 13, 40, 100, 137, 400)):
            n, tot = len(vol), sum(vol)
            if not tot:
                continue
            m = min(n, max(1, math.floor(Fraction(4, 100) * n + Fraction(1, 2))))
            w = [sum(vol[j:j + m]) for j in range(n - m + 1)]
            first = last = w.index(max(w))
            while last + 1 < len(w) and w[last + 1] == w[first]:
                last += 1
            a = (first + last) // 2
            self.assertEqual(vp.zone(vol), (a, a + m), msg=vol)
            lo, hi, need = Fraction(a), Fraction(a + m), Fraction(7, 10) * tot - sum(vol[a:a + m])
            while need > 0:
                i, j = int(lo), int(hi)
                over, under = sum(vol[j:j + m]), sum(vol[max(0, i - m):i])
                up = j < n and (i == 0 or over > under or (over == under and hi - (a + m) <= a - lo))
                x = vol[j] if up else vol[i - 1]
                part = Fraction(1) if x < need or not x else need / x
                lo, hi, need = (lo, hi + part, need - x) if up else (lo - part, hi, need - x)
            got = vp.limits(vol, a, a + m)
            self.assertAlmostEqual(got[0], float(lo), places=7, msg=vol)
            self.assertAlmostEqual(got[1], float(hi), places=7, msg=vol)
            self.assertAlmostEqual(inside(vol, *got), max(0.7 * tot, sum(vol[a:a + m])), places=6)

    def test_old_value_area_by_whole_rows(self):
        """Profil de tout l'historique : 70 % autour du POC, une ligne après l'autre, du côté le plus lourd (en haut à égalité)."""
        for vol in [*self.profiles(300, (1, 2, 7, 40)), [7, 3], [3, 7], [1, 7, 2]]:
            poc, tot = vol.index(max(vol)), sum(vol)
            rows = {poc}
            while sum(vol[j] for j in rows) < 0.7 * tot and len(rows) < len(vol):
                out = [j for j in (max(rows) + 1, min(rows) - 1) if 0 <= j < len(vol)]
                rows.add(max(out, key=lambda j: (vol[j], j)))
            self.assertEqual(vp.value_area(vol, poc), (max(rows), min(rows)), msg=vol)

    def test_volume_nodes(self):
        """Pics (acceptation) et creux (rejet), d'après leur définition."""
        seen = [0, 0, 0]
        for vol in self.profiles(400, (9, 12, 25, 50, 60, 87, 100), high=60, seed=11):
            n, tot = len(vol), sum(vol)
            r, w = max(1, n // 25), max(2, n // 12)
            near = lambda i, d: range(max(0, i - d), min(n, i + d + 1))
            sm = [Fraction(sum(vol[j] for j in near(i, r)), len(near(i, r))) for i in range(n)]
            peaks = []
            for i in range(n):
                if tot and sm[i] >= Fraction(45, 100) * max(sm) and sm[i] == max(sm[j] for j in near(i, w)) and not any(i - w <= p for p in peaks):
                    peaks.append(i)
            pits = []
            for a, b in zip(peaks, peaks[1:]):
                low = [j for j in range(a + 1, b) if sm[j] <= Fraction(102, 100) * min(sm[a + 1:b])]
                pits.append(low[len(low) // 2])
            reach = lambda i, ok: (next((j + 1 for j in range(i - 1, -1, -1) if not ok(j)), 0), next((j for j in range(i + 1, n) if not ok(j)), n))
            hv = [reach(i, lambda j, i=i: abs(j - i) <= 2 * w and j not in pits and sm[j] >= Fraction(7, 10) * sm[i]) for i in peaks]
            lv = []
            for (a, b), m in zip(zip(peaks, peaks[1:]), pits):
                top = min(sm[a], sm[b])
                if 2 * sm[m] <= top:
                    lv.append(reach(m, lambda j, a=a, b=b, m=m, top=top: a < j < b and sm[j] <= sm[m] + (top - sm[m]) / 5))
            got = vp.nodes(vol, 30, 0.5)
            for x, want in zip(got, (hv, lv)):
                self.assertEqual([[a, b] for a, b, _ in x], [[(30 + a) * 0.5, (30 + b) * 0.5] for a, b in want], msg=vol)
                for (_, _, share), (a, b) in zip(x, want):
                    self.assertAlmostEqual(share, sum(vol[a:b]) / tot, places=9)
            seen = [seen[0] + len(hv), seen[1] + len(lv), seen[2] + (len(hv) > 2)]
        self.assertTrue(seen[0] > 400 and seen[1] > 100 and seen[2] > 30, seen)          # assez de cas pour que la comparaison dise quelque chose
        self.assertEqual([vp.nodes([1] * 8, 0, 1.0), vp.nodes([0] * 50, 0, 1.0)], [([], [])] * 2)
        self.assertEqual(vp.nodes([1] * 9, 0, 1.0)[1], [])

    def test_lines_of_a_profile(self):
        """Traits : le POC, la zone de valeur et le milieu de la tranche la plus échangée de chaque autre pic, le plus gros d'abord."""
        n_out = 0
        for vol in self.profiles(200, (100, 200, 400), high=400, seed=21):
            if not sum(vol):
                continue
            n, m = len(vol), max(1, math.floor(0.04 * len(vol) + 0.5))
            p = {"step": 0.5, "rows": [[(200 + j) * 0.5, v, None] for j, v in enumerate(vol)], **vp.read(vol, 200, 0.5)}
            want = []
            for a, b, _ in p["hvn"]:
                rows = [j for j in range(n) if a <= (200.5 + j) * 0.5 <= b]                # lignes dont le milieu est dans le pic
                if a <= p["poc"] < b:
                    continue
                h = min(m, len(rows))
                heavy = max(sum(vol[j:j + h]) for j in rows[:len(rows) - h + 1])
                at = next(j for j in rows if sum(vol[j:j + h]) == heavy)
                want.append((heavy, (200 + at + h / 2) * 0.5))
            want.sort(reverse=True)
            for top in (0, 1, 2, 9):
                got = vp.levels_of(p, top)
                self.assertEqual(got, {"poc": p["poc"], "vah": p["vah"], "val": p["val"], "hvn": [x for _, x in want[:top]]}, msg=(vol, top))
            self.assertEqual(vp.levels_of(p)["hvn"], [x for _, x in want[:1]])
            n_out += len(want)
        self.assertGreater(n_out, 100)
        self.assertEqual((vp.levels_of(None), vp.levels_of({})), (None, None))

    def test_shape_does_not_depend_on_the_direction(self):
        """« P » (volume en haut) et « b » (volume en bas) se répondent : le même profil retourné change de lettre, jamais de nature."""
        flip, seen = {"P": "b", "b": "P", "D": "D", None: None}, set()
        for vol in self.profiles(600, (5, 6, 10, 40, 100, 401)):
            n, tot = len(vol), sum(vol)
            for poc in {n * f for f in (0.05, 0.3, 0.39, 0.4, 0.41, 0.5, 0.59, 0.6, 0.61, 0.8)}:
                s, m = vp.shape(vol, poc - 0.5), n - int(n * 0.6)
                want = None if n < 6 or not tot else "P" if poc / n >= 0.6 and 2 * sum(vol[n - m:]) >= tot else "b" if poc / n <= 0.4 and 2 * sum(vol[:m]) >= tot else "D"
                self.assertEqual(s, want, msg=(vol, poc))
                if min(abs(poc / n - f) for f in (0.4, 0.6)) > 1e-9:
                    self.assertEqual(vp.shape(vol[::-1], n - poc - 0.5), flip[s], msg=(vol, poc))
                seen.add(s)
        self.assertEqual(seen, {"P", "b", "D", None})

    def test_exact_when_every_trade_is_known(self):
        asked = []

        class Fp:
            step = 0.5

            def __init__(self, ok):
                self.ok = ok

            def complete(self, a, b):
                asked.append((a, b))
                return self.ok

            def add_rows(self, a, b, k0, n, step, vol, buy):
                asked.append((a, b, k0, n, step))
                vol[0] += 1
        k, minutes = Candle(M5 * 4, 1.0, 1.0, 1.0, 1.0, 6.0, 2.0), []

        def fill(fp, now=None, mins=None):
            asked.clear()
            vol = [0.0, 0.0]
            return vp.fill(k, 1, 2, 1.0, vol, [0.0, 0.0], True, fp, M5, now, mins), vol, asked[:]
        a, z = k.t, k.t + M5
        self.assertEqual(fill(Fp(True)), (True, [1, 0], [(a, z), (a, z, 1, 2, 1.0)]))             # bougie finie : toute la bougie doit être connue
        self.assertEqual(fill(Fp(False)), (False, [6, 0], [(a, z)]))
        self.assertEqual(fill(None), (False, [6, 0], []))
        self.assertEqual(fill(Fp(True), now=a + 60_000), (True, [1, 0], [(a, a + 55_000), (a, z, 1, 2, 1.0)]))      # bougie en cours : jusqu'à cinq secondes avant
        self.assertEqual(fill(Fp(True), now=a + 2000)[2][0], (a, a + 1))
        self.assertEqual(fill(Fp(True), now=z + 60_000)[2][0], (a, z))
        half = Candle(a, 2.0, 2.0, 2.0, 2.0, 3.0, 1.0)
        self.assertEqual(fill(Fp(False), mins=lambda x, span: minutes.append((x.t, span)) or [half, half]), (False, [0, 6], [(a, z)]))
        self.assertEqual((minutes, fill(None, mins=lambda x, span: None)[1]), ([(a, M5)], [6, 0]))      # une minute manque : la bougie de 5 minutes
        days = [Candle(t, 1, 1, 1, 1, 1, 0) for t in (0, D - 1, D, D + 1, 3 * D)]
        self.assertEqual([vp.last_of_day(days, i) for i in range(5)], [False, True, False, True, True])
        self.assertEqual([vp.last_of_day(days[2:4], i) for i in range(2)], [False, True])

    def test_enough_lines_for_the_eye(self):
        """Entre 160 et 400 lignes par profil (avant la V72 : une centaine), quel que soit le prix."""
        for seed, (p, tick, vol) in enumerate(((60_000, 0.1, 0.002), (150, 0.01, 0.003), (0.0051, 1e-7, 0.004))):
            p = vp.build(walk(288, seed, p, tick, vol), unit=tick, developing=False)
            self.assertTrue(160 <= len(p["rows"]) <= 402, len(p["rows"]))


class MinutesTest(unittest.TestCase):
    """Une bougie de 5 minutes ne dit pas où le volume s'est fait : ses cinq bougies d'une minute, bien mieux."""

    def setUp(self):
        self.m1 = walk(300, seed=8, span=MIN, vol=0.0004)
        self.m5 = [Candle(ks[0].t, ks[0].o, max(k.h for k in ks), min(k.l for k in ks), ks[-1].c, sum(k.v for k in ks), sum(k.tb for k in ks), 0.0)
                   for ks in (self.m1[i:i + 5] for i in range(0, 300, 5))]

    def test_minutes_replace_the_five_minute_candle(self):
        mins = lambda k, span: self.m1[k.t // MIN:(k.t + span) // MIN]
        p, by_min, by_five = vp.build(self.m5, unit=0.1, mins=mins), vp.build(self.m1, unit=0.1, span=MIN), vp.build(self.m5, unit=0.1)
        self.assertEqual(p["rows"], by_min["rows"])
        self.assertNotEqual(p["rows"], by_five["rows"])
        self.assertAlmostEqual(p["volume"], by_five["volume"], places=6)

    def test_a_missing_minute_falls_back(self):
        p = vp.build(self.m5, unit=0.1, mins=lambda k, span: None)
        self.assertEqual(p["rows"], vp.build(self.m5, unit=0.1)["rows"])


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp.name, port=0)
        cls.app = App(cfg, env_path=Path(cls.tmp.name) / ".env", make_source=lambda c: SimulatedSource(now_ms=NOW))
        cls.svc = cls.app.service
        cls.svc.refresh_all()
        cls.m = cls.svc.markets["BTCUSDT"]
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.srv.server_address[1]}{path}", timeout=20) as r:
            return json.loads(r.read())

    def test_minutes_of_a_candle(self):
        m1, m5 = self.m.store.m1, self.m.store.m5
        if not m1:
            self.skipTest("source simulée sans bougies d'une minute")
        k = next(k for k in reversed(m5) if k.t + M5 <= m1[-1].t)
        ks = self.m.minutes(k)
        if ks is not None:
            self.assertEqual([x.t for x in ks], [k.t + i * MIN for i in range(5)])
        self.assertIsNone(self.m.minutes(Candle(m1[0].t - M5, 1, 1, 1, 1, 1, 0)))        # avant la première minute gardée
        self.assertIsNone(self.m.minutes(Candle(m1[-1].t, 1, 1, 1, 1, 1, 0)))            # bougie en cours : pas encore ses cinq minutes
        self.assertIsNone(self.m.minutes(Candle(k.t, k.o, k.h, k.l, k.c, k.v * 2, 0)))   # volumes qui ne se recoupent pas : on garde la bougie de 5 minutes

    def test_any_period(self):
        now = self.m.source.now_ms()
        a, b = now - 3 * D, now - 2 * D
        p = self.svc.get_range("BTCUSDT", a, b)["profile"]
        ks = [k for k in self.m.store.fine_m5() if a // M5 * M5 <= k.t < b]
        by = vp.build(ks, unit=self.m.tick(), developing=False)
        self.assertEqual((p["bars"], p["poc"], p["vah"], p["val"], p["step"]), (len(ks), by["poc"], by["vah"], by["val"], by["step"]))
        self.assertAlmostEqual(p["volume"], sum(k.v for k in ks), places=4)
        long = self.svc.get_range("BTCUSDT", now - 60 * D, now)["profile"]                 # deux mois : encore des bougies de 5 minutes (avant : 1 h au-delà de 5 jours)
        self.assertGreater(long["bars"], 50 * 288)
        year = self.svc.get_range("BTCUSDT", now - 300 * D, now)["profile"]
        self.assertGreater(year["bars"], 200 * 24)
        self.assertLess(year["bars"], 301 * 24)
        self.assertIsNone(self.svc.get_range("BTCUSDT", now - 2 * M5, now - M5)["profile"])       # moins de trois bougies de 5 minutes : rien à lire
        self.assertIsNone(self.svc.get_range("BTCUSDT", now, now - D)["profile"])                 # à l'envers

    def test_route(self):
        now = self.m.source.now_ms()
        a, b = (now - 2 * D) // 1000, (now - D) // 1000
        d = self.get(f"/api/vprange?symbol=BTCUSDT&from={a}&to={b}")
        self.assertEqual((d["ready"], d["symbol"], d["start"], d["end"]), (True, "BTCUSDT", a * 1000, b * 1000))
        self.assertEqual(d["profile"]["poc"], self.svc.get_range("BTCUSDT", a * 1000, b * 1000)["profile"]["poc"])
        self.assertIsNone(self.get("/api/vprange?symbol=BTCUSDT")["profile"])
        for bad in ("symbol=XXX&from=1&to=2", "symbol=BTCUSDT&from=abc&to=2", "symbol=BTCUSDT&from=inf&to=2"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.get("/api/vprange?" + bad)
            self.assertIn(e.exception.code, (400, 404, 500))
            e.exception.close()

    def test_nothing_is_sent_twice(self):
        for u in ("state?symbol=BTCUSDT&tf=1h", "mtf?symbol=BTCUSDT"):
            d = self.get("/api/" + u)
            self.assertNotIn("session", d)                                                # le profil du jour est déjà dans « profiles »
            self.assertIn("D", d["profiles"])

    def test_same_levels_everywhere(self):
        """Traits du graphique et profil dessiné : les mêmes prix, pour chaque période."""
        lv = {l["name"]: l["price"] for l in self.svc.get_state("BTCUSDT", "1h")["levels"]}
        pr = self.svc.get_state("BTCUSDT", "1h")["profiles"]
        for k, n in (("D", "d"), ("W", "w"), ("M", "m")):
            for x in ("POC", "VAH", "VAL"):
                if n + x in lv:
                    self.assertAlmostEqual(lv[n + x], pr[k][x.lower()], places=6, msg=n + x)


class PageByHandTest(unittest.TestCase):
    """web/profil.js face au moteur sur des bougies quelconques, regroupement des lignes refait à la main, et ce qui est demandé au terminal, image par image."""

    @staticmethod
    def candles(i):
        """Huit sortes de bougies : ordinaires, écrasées sur quelques pas de cotation, peu nombreuses, prix minuscules, trous de volume, plates, sans volume, une à trois."""
        r, kind = random.Random(i), i % 8
        n, p, tick, vol = {0: (r.randrange(20, 200), 60_000, 0.1, 0.002), 1: (r.randrange(20, 60), 60_000, 0.1, 2e-6), 2: (r.randrange(4, 20), 150, 0.01, 0.004), 3: (r.randrange(20, 90), 3.2e-7, 1e-10, 0.02),
                           4: (r.randrange(20, 90), 0.0051, 1e-6, 0.004), 5: (25, 100, 0.01, 0.0), 6: (25, 100, 0.01, 0.01), 7: (r.randrange(1, 4), 60_000, 0.1, 0.002)}[kind]
        out = [[k.t // 1000, k.o, k.h, k.l, k.c, round(k.v, 3)] for k in walk(n, i, p, tick, vol)]
        if kind == 3:
            out = [[b[0], *(float(f"{x:.4g}") for x in b[1:5]), b[5]] for b in out]
        for b in out:
            if kind == 6 or kind == 4 and r.random() < 0.2:
                b[5] = 0
            elif kind == 4 and r.random() < 0.3:
                b[1:5] = [b[4]] * 4
            elif kind == 5:
                b[1:5] = [100.0] * 4
        return out

    @classmethod
    def setUpClass(cls):
        cls.bars, r = [cls.candles(i) for i in range(160)], random.Random(5)
        cls.packs = []
        for i in range(40):
            step, k0, n = r.choice((0.1, 25.0, 1e-6)), r.randrange(5000), r.randrange(1, 90)
            rows = []
            for j in range(n):
                v = round(r.random() * 100, 3)
                rows.append([round((k0 + j) * step, 10) if i % 2 else round(100 * 1.01 ** (k0 % 50 + j), 8), v, None if r.random() < (0.8 if i % 3 else 0.2) else round(v * r.random(), 3)])
            cls.packs.append({"step": step if i % 2 else None, "ratio": None if i % 2 else 1.01, "rows": rows, "k": r.choice((1, 2, 3, 5, 10, 40))})
        cls.px = [0.0001, 0.02, 0.0279, 0.028, 0.5, 0.7, 0.9333, 0.9334, 1.39, 1.4, 2.79, 2.8, 9]
        with tempfile.TemporaryDirectory() as d:                                         # trop long pour une ligne de commande
            f = Path(d) / "bougies.json"
            f.write_text(json.dumps([cls.bars, cls.packs, cls.px]), encoding="utf-8")
            cls.r = node(PAGE + "const [BARS, PACKS, PX] = JSON.parse(fs.readFileSync(" + json.dumps(str(f)) + ", 'utf8'));\n" + r"""
const timers = [], calls = [], open = []; let now = 1e12, drawn = 0;
ctx.setTimeout = (f, d) => { timers.push([f, now + d]); return timers.length; }; ctx.clearTimeout = i => { if (i) timers[i - 1] = null; };
const run = async d => { now += d; for (let i = 0; i < timers.length; i++) { const t = timers[i]; if (t && t[1] <= now) { timers[i] = null; t[0](); } } await null; await null; };
vm.runInContext('Date.now = () => NOWMS();', Object.assign(ctx, {NOWMS: () => now}));
ctx.LT = LTF({serverNow: () => now, barEnd: t => t + 300, api: u => { calls.push(u.match(/from=(\d+)/)[1] - 0); return new Promise((ok, ko) => open.push([ok, ko])); }}); ctx.LT.st.tf = '5m';
const settle = async () => { for (let i = 0; i < 6; i++) await null; }, answer = async (p, i = open.length - 1) => { const o = open.splice(i, 1)[0]; if (p === 'panne') o[1](new Error('coupé')); else o[0]({profile: p}); await settle(); };
load('profil.js'); const P = get('Profil'), took = () => calls.splice(0);
out.build = BARS.map(b => { const p = P.build(b); return p && {step: p.step, rows: p.rows, volume: p.volume, high: p.high, low: p.low, poc: p.poc, vah: p.vah, val: p.val}; });
out.packs = PACKS.map(({k, ...s}) => { const g = P.pack(s, k); return {rows: g.rows, step: g.step, ratio: g.ratio}; }); out.factor = [false, true].map(log => PX.map(px => P.factor(px, log)));
(async () => {
  const S = now / 1000, X = {poc: 1}, Y = {poc: 2}, Z = {poc: 3}, done = () => { drawn++; }, ask = (from, to = from + 300, slot = 'vis') => P.exact(slot, from, to, done), frames = async (ms, f) => { for (let t = 0; t < ms; t += 16) { f(); await run(16); } };
  // l'image se redessine sans arrêt sur la même période : une seule demande, 350 ms après l'arrêt du mouvement
  await frames(320, () => ask(1000)); out.still = [took()]; await frames(300, () => ask(1000)); out.still.push(took()); await answer(X); out.still.push(ask(1000), drawn, took());
  // la réponse d'une période quittée arrive en retard : elle est gardée, sans faire redemander la nouvelle
  ask(2000); await run(350); out.late = [took()]; ask(3000); await run(100); await answer(Y); await frames(600, () => ask(3000)); out.late.push(took(), ask(2000), ask(3000)); await answer(Z); out.late.push(ask(3000), took());
  // deux demandeurs à la fois (la partie visible et un dessin) ne se gênent pas
  ask(4000); P.exact('dessin', 5000, 5300, done); await run(350); out.two = took().sort(); await answer(X, 0); await answer(Y, 0); out.two.push(ask(4000), ask(5000));
  // période lue pendant qu'elle court : relue une fois finie, puis gardée pour toujours
  const a = S - 200; now = S * 1000; ask(a, a + 260); await run(350); await answer(X); out.part = [ask(a, a + 260), took()]; await run(59000); out.part.push(ask(a, a + 260), took()); await run(2000); out.part.push(ask(a, a + 260)); await run(0); out.part.push(took()); await answer(Y); await run(9e8); out.part.push(ask(a, a + 260)); await run(400); out.part.push(took());
  // relecture ratée d'une période en cours : le dernier profil exact reste, nouvel essai une minute plus tard et pas à chaque image
  const b = now / 1000 - 100, e = b + 9000; ask(b, e); await run(350); await answer(Z); await run(61000); ask(b, e); await run(0); await answer('panne'); took(); await frames(900, () => ask(b, e)); out.kept = [ask(b, e), took()]; await run(61000); ask(b, e); await run(0); out.kept.push(took()); await answer(X); out.kept.push(ask(b, e));
  // sans aucune réponse : rien d'exact, un essai par minute
  ask(6000); await run(350); await answer('panne'); took(); await frames(900, () => ask(6000)); out.none = [ask(6000), took()]; await run(60000); ask(6000); await run(0); out.none.push(took()); await answer(null); out.none.push(ask(6000));
  // changement de paire pendant la demande : la page ne se redessine pas pour l'ancienne, et la même période se redemande pour la nouvelle
  drawn = 0; ask(7000); await run(350); took(); ctx.LT.st.symbol = 'SOLUSDT'; await answer(X); out.sym = [drawn, ask(7000)]; await run(350); out.sym.push(took()); await answer(Y); out.sym.push(ask(7000), drawn); ctx.LT.st.symbol = 'BTCUSDT'; out.sym.push(ask(7000));
  // quarante profils gardés, le plus ancien oublié d'abord
  for (let i = 0; i < 41; i++) { ask(20000 + i); await run(350); await answer(X); } took(); ask(20001); ask(20040); await run(400); out.many = [took()]; ask(20000); await run(400); out.many.push(took()); await answer(Y);
  // l'estimation : la même tant que les bougies ne bougent pas
  const B = BARS[0].map(x => x.slice()), of = () => P.of('est', B); const one = of(); out.est = [P.of('est', []), of() === one, one.poc === P.build(B).poc]; B[B.length - 1][5] += 50; const two = of(); out.est.push(two !== one, two.volume - one.volume, of() === two); ctx.LT.st.tf = '1h'; out.est.push(of() !== two);
  process.stdout.write(JSON.stringify(out) + '\n', () => process.exit(0));            // longue réponse : attendre qu'elle soit partie
})().catch(e => { console.error(e.stack); process.exit(1); });
""")

    def test_any_candles(self):
        kinds = set()
        for i, (bars, js) in enumerate(zip(self.bars, self.r["build"])):
            dec = max((max(0, -Decimal(repr(b[4])).normalize().as_tuple().exponent) for b in bars if b[5] > 0), default=0)      # décimales du prix tel qu'il s'écrit
            py = vp.build([Candle(b[0] * 1000, *b[1:5], b[5], b[5] if b[4] >= b[1] else 0.0) for b in bars], unit=10.0 ** -dec if len(bars) >= 20 else None, developing=False)
            if i % 8 in (5, 6):                                                          # un seul prix, ou aucun volume : pas de profil
                self.assertIsNone(js, i)
                continue
            kinds.add(i % 8)
            top = max(r[1] for r in py["rows"])
            self.assertAlmostEqual(js["step"] / py["step"], 1, places=11, msg=i)
            self.assertEqual(len(js["rows"]), len(py["rows"]), i)
            for a, b in zip(js["rows"], py["rows"]):
                self.assertLessEqual(abs(a[0] - b[0]), 1e-9 * b[0] + 6e-11, i)
                self.assertLessEqual(max(abs(a[1] - b[1]), abs(a[2] - (b[2] or 0))), 1e-4 * b[1] + 1e-7 * top, (i, a, b))
            for k in ("poc", "vah", "val", "high", "low", "volume"):
                self.assertLessEqual(abs(js[k] - py[k]), 1e-7 * py[k] + 6e-11, (i, k))              # le moteur arrondit à 10 décimales
            self.assertAlmostEqual(sum(r[1] for r in js["rows"]) / js["volume"], 1, places=9)       # tout le volume est rangé quelque part
        self.assertEqual(kinds, {0, 1, 2, 3, 4, 7})

    def test_narrow_and_wide_markets(self):
        """Marché écrasé : une ligne par pas de cotation, jamais plus fin. Moins de 20 bougies : le pas de cotation ne se devine pas."""
        self.assertEqual({self.r["build"][i]["step"] for i in range(1, 160, 8)}, {0.1})
        self.assertTrue(all(200 <= len(self.r["build"][i]["rows"]) <= 402 for i in range(0, 160, 8)))
        self.assertTrue(all(len(self.r["build"][i]["rows"]) >= 160 for i in range(2, 160, 8)))

    def test_grouped_rows_by_hand(self):
        for s, js in zip(self.packs, self.r["packs"]):
            k, want = s["k"], []
            for j, (lo, v, b) in enumerate(s["rows"]):
                g = (j if s["ratio"] else round(lo / s["step"])) // k
                if not want or want[-1][0] != g:
                    want.append([g, lo if s["ratio"] else g * k * s["step"], 0.0, 0.0, 0.0])
                want[-1][2] += v
                if b is not None:
                    want[-1][3] += b
                    want[-1][4] += v
            if k == 1:
                want = [[0, lo, v, b if b is not None else 0, v if b is not None else 0] for lo, v, b in s["rows"]]
            self.assertEqual(len(js["rows"]), len(want))
            for (lo, v, b), (_, a, w, buy, known) in zip(js["rows"], want):
                self.assertAlmostEqual(lo, a, places=6)
                self.assertAlmostEqual(v, w, places=6)
                if known > 0.25 * w or k == 1 and known:                                 # sens connu pour plus du quart du volume : la part des acheteurs ; sinon rien
                    self.assertAlmostEqual(b, buy / known * w, places=6)
                else:
                    self.assertIsNone(b)
            self.assertAlmostEqual(js["step"] or 0, (s["step"] or 0) * k, places=9)
            self.assertAlmostEqual(js["ratio"] or 0, (s["ratio"] or 0) and s["ratio"] ** k, places=9)

    def test_rows_high_enough_for_the_eye(self):
        for log, got in zip((False, True), self.r["factor"]):
            L = (1, 2, 3, 4, 5, 6, 8, 10, 14, 20, 30, 50, 100) if log else (1, 2, 4, 5, 10, 20, 40, 50, 100, 200, 400)
            self.assertEqual(got, [next((q for q in L if q * px >= 2.8), L[-1]) for px in self.px])

    def test_one_question_per_period(self):
        r = self.r
        X, Y, Z = {"poc": 1}, {"poc": 2}, {"poc": 3}
        self.assertEqual(r["still"], [[], [1000], X, 1, []])
        self.assertEqual(r["late"], [[2000], [3000], Y, None, Z, []])
        self.assertEqual(r["two"], [4000, 5000, X, Y])
        self.assertEqual(r["sym"], [0, None, [7000], Y, 1, X])

    def test_a_period_read_before_its_end_is_read_again(self):
        X, Y, Z = {"poc": 1}, {"poc": 2}, {"poc": 3}
        a = 10 ** 9 - 200
        self.assertEqual(self.r["part"], [X, [a], X, [], X, [a], Y, []])
        b = (10 ** 12 + 350 + 59000 + 2000 + 9 * 10 ** 8 + 400) / 1000 - 100
        self.assertEqual(self.r["kept"], [Z, [], [int(b)], X])                           # la relecture ratée ne fait pas disparaître ce qui était connu
        self.assertEqual(self.r["none"], [None, [], [6000], None])

    def test_what_is_kept(self):
        self.assertEqual(self.r["many"], [[], [20000]])
        none, same, right, moved, more, again, tf = self.r["est"]
        self.assertEqual((none, same, right, moved, round(more, 6), again, tf), (None, True, True, True, 50, True, True))


class PageTest(unittest.TestCase):
    """web/profil.js : les mêmes règles que le moteur, le profil exact demandé au bon moment ; web/panels.js : lignes, étiquettes et survol."""

    @classmethod
    def setUpClass(cls):
        r, cls.vols, cls.bars, cls.steps = random.Random(12), [], [], []
        for n in (1, 2, 5, 30, 200, 400, 400, 400):
            cls.vols.append(([round(r.random() ** 3 * 100, 3) if r.random() > 0.05 else 0.0 for _ in range(n)], r.randrange(1000), r.choice((0.1, 5.0, 25.0))))
        cls.vols.append(([1.0] * 100, 1000, 0.5))
        for seed, n, p, tick, vol in ((1, 60, 60_000, 0.1, 0.002), (2, 288, 60_000, 0.1, 0.0009), (3, 40, 0.0051, 1e-6, 0.004), (4, 500, 150, 0.01, 0.003)):
            cls.bars.append([[k.t // 1000, k.o, k.h, k.l, k.c, k.v] for k in walk(n, seed, p, tick, vol)])
        for _ in range(300):
            cls.steps.append((10 ** r.uniform(-3, 5), r.choice((100, 400)), r.choice((0, 0.1, 0.01, 1e-6, 5.0))))
        cls.r = node(PAGE + "const VOLS = " + json.dumps(cls.vols) + ", BARS = " + json.dumps(cls.bars) + ", STEPS = " + json.dumps(cls.steps) + ";\n" + r"""
const lines = [], calls = [], timers = []; let now = 1e12, answer = null;
ctx.setTimeout = (f, d) => { timers.push([f, now + d]); return timers.length; }; ctx.clearTimeout = i => { if (i) timers[i - 1] = null; };
const run = async d => { now += d; for (let i = 0; i < timers.length; i++) { const t = timers[i]; if (t && t[1] <= now) { timers[i] = null; await t[0](); } } };
vm.runInContext('Date.now = () => NOWMS();', Object.assign(ctx, {NOWMS: () => now}));
ctx.LT = LTF({serverNow: () => now, barEnd: t => t + 300, rgba: (c, a) => c + '|' + a, fmtP: p => String(Math.round(p * 100) / 100), fmtQty: v => v.toFixed(0),
  api: async u => { calls.push(u); if (answer === 'panne') throw new Error('coupé'); return {profile: answer}; }});
ctx.LT.st.tf = '5m'; ctx.LT.st.mainOpts = {};
load('profil.js', 'panels.js'); const P = get('Profil'), Panel = get('Panel');
out.points = VOLS.map(([v, k0, s]) => P.points(v, k0, s)); out.steps = STEPS.map(([h, n, u]) => P.rowStep(h, n, u)); out.build = BARS.map(b => P.build(b));

// ---- le profil exact : demandé une fois la période immobile, gardé, redemandé s'il le faut
const bars = BARS[1].map(b => [b[0] + 9e8, ...b.slice(1)]), last = bars[bars.length - 1][0] + 300, A = {poc: 1, rows: []}, B = {poc: 2, rows: []}, est = P.build(bars).poc, seen = () => (P.of('vis', bars, () => { out.drawn = (out.drawn || 0) + 1; }) || {}).poc;
(async () => {
  now = last * 1000 + 5e6; answer = A;
  out.life = [seen() === est]; await run(200); P.of('vis', bars.slice(1)); await run(200); out.life.push(calls.length);                     // la vue bouge : rien n'est demandé
  seen(); await run(400); out.life.push(calls.length, calls[0], out.drawn, seen()); answer = B; now += 1e8; out.life.push(seen(), calls.length);     // période finie : gardé
  answer = 'panne'; const other = bars.slice(5), q = () => P.of('autre', other).poc; q(); await run(400); out.fail = [calls.length, q() === P.build(other).poc, calls.length];
  now += 30000; q(); await run(400); out.fail.push(calls.length); now += 61000; answer = A; q(); await run(1); out.fail.push(calls.length, q());                                       // sans réponse : une minute après
  now = last * 1000 - 100000; answer = A; const live = bars.slice(9), l = () => P.of('live', live).poc; l(); await run(400); out.live = [l(), calls.length]; answer = B; await run(59000); l(); await run(1); out.live.push(calls.length);
  now += 2000; l(); await run(1); out.live.push(calls.length, l());
})().then(() => {
  // ---- regrouper les lignes
  const s = {step: 25, rows: Array.from({length: 60}, (_, j) => [1000 + j * 25, 10 + j, j % 7 ? (10 + j) * 0.6 : null]), poc: 1510, val: 1200, vah: 2000, pocZone: [1450, 1575], volume: 2370};
  const g = P.pack(s, 4); out.pack = {sum: [s, g].map(x => x.rows.reduce((a, r) => a + r[1], 0)), step: g.step, first: g.rows.slice(0, 2), same: P.pack(s, 4) === g, one: P.pack(s, 1) === s, share: g.rows[1][2] / g.rows[1][1]};
  out.factor = [[5, false], [1.5, false], [0.7, false], [0.09, false], [0.7, true], [0.001, false]].map(([px, log]) => P.factor(px, log)); out.unknown = P.pack({step: 1, rows: [[0, 5, null], [1, 5, null]]}, 2).rows[0];
  // ---- étiquettes : nom et prix, jamais l'une sur l'autre, le POC d'abord
  const say = (tags, W, small, px = 1) => { const got = [], c = {measureText: t => ({width: t.length * 5}), fillText: (t, x, y) => got.push([t, x, Math.round(y)]), fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, setLineDash() {}};
    Panel.profTags(c, {priceToCoordinate: p => 600 - p * px}, tags, 500, W, 700, {font: 'x', label: '#ccc'}, '#fff', small); return got; };
  const T = [[300, 'POC', 1], [350, 'VAH'], [250, 'VAL'], [303, 'Haut du jour']];
  out.tags = [say(T, 90, false), say(T, 30, false), say(T, 90, true), say([[300, 'POC', 1], [302, 'VAH'], [298, 'VAL'], [301, 'Haut du jour'], [299, 'Bas du jour']], 120, false), say([[null, 'POC', 1], [590, 'VAH']], 90, false)];
  // ---- survol d'une ligne du profil
  const pan = Object.create(Panel.prototype), at = (p, x = 460) => { const h = pan.profAt(x, 5000 - p); return h && clean(h.html.replace(/<br>/g, ' / ')); };
  pan.series = {coordinateToPrice: y => 5000 - y}; pan.profCols = [{k: 'D', x: 500, left: 400, s: {...g, exact: 1}}, {k: 'W', x: 390, left: 300, spot: true, s: {...s, exact: 0.4}}, {k: 'A', x: 290, left: 200, s: {...s, volume: 0, exact: 0}}];
  out.hover = [at(1510), at(1310), at(1050), at(1510, 350), at(1510, 250), at(1510, 150), at(999)];
  // ---- les lignes du jour se regroupent aussi quand elles sont trop fines
  out.thick = [3, 0.4, 0.08].map(px => Panel.thickRows(s, {coordinateToPrice: () => 1500, priceToCoordinate: p => 900 - p / 25 * px}, 600).step);
  out.few = Panel.thickRows({step: 1, rows: s.rows.slice(0, 20)}, {}, 600).rows.length;
  console.log(JSON.stringify(out)); process.exit(0);
});
""")

    def test_same_rule_as_the_engine(self):
        for (vol, k0, step), js in zip(self.vols, self.r["points"]):
            py = vp.points(vol, k0, step)
            for k in ("poc", "vah", "val"):
                self.assertAlmostEqual(js[k], py[k], delta=1e-9 * max(1.0, abs(py[k])), msg=(k, len(vol)))
            for a, b in zip(js["pocZone"], py["pocZone"]):
                self.assertAlmostEqual(a, b, delta=1e-9 * max(1.0, b))
        for (h, n, u), js in zip(self.steps, self.r["steps"]):
            self.assertAlmostEqual(js / vp.row_step(h, n, u or None), 1, places=9, msg=(h, n, u))

    def test_same_profile_from_candles(self):
        for bars, tick, js in zip(self.bars, (0.1, 0.1, 1e-6, 0.01), self.r["build"]):
            py = vp.build([Candle(b[0] * 1000, *b[1:5], b[5], b[5] if b[4] >= b[1] else 0.0) for b in bars], unit=tick, developing=False)
            self.assertAlmostEqual(js["step"], py["step"], places=12)
            self.assertEqual(len(js["rows"]), len(py["rows"]))
            for a, b in zip(js["rows"], py["rows"]):
                self.assertAlmostEqual(a[0], b[0], places=8)
                self.assertLessEqual(abs(a[1] - b[1]), 1e-4 * b[1] + 1e-9)
                self.assertLessEqual(abs(a[2] - b[2]), 1e-4 * b[1] + 1e-9)
            for k in ("poc", "vah", "val"):
                self.assertAlmostEqual(js[k] / py[k], 1, places=7)

    def test_exact_profile_is_asked_once_the_view_is_still(self):
        first, asked, n, url, drawn, poc, kept, same = self.r["life"]
        self.assertTrue(first)                                                           # en attendant : l'estimation de la page
        self.assertEqual((asked, n, drawn, poc, kept, same), (0, 1, 1, 1, 1, 1))
        a, b = self.bars[1][0][0] + 900_000_000, self.bars[1][-1][0] + 900_000_300
        self.assertEqual(url, f"/api/vprange?symbol=BTCUSDT&from={a}&to={b}")

    def test_no_answer_means_the_estimate_then_another_try(self):
        self.assertEqual(self.r["fail"], [2, True, 2, 2, 3, 1])

    def test_a_running_period_is_refreshed_every_minute(self):
        self.assertEqual(self.r["live"], [1, 4, 4, 5, 2])

    def test_grouped_rows(self):
        p = self.r["pack"]
        self.assertAlmostEqual(*p["sum"], places=6)
        self.assertEqual((p["step"], p["same"], p["one"]), (100, True, True))
        self.assertEqual([r[0] for r in p["first"]], [1000, 1100])                       # des prix ronds, pas « 1 000 puis 1 075 »
        self.assertAlmostEqual(p["share"], 0.6, places=6)                                # la part des acheteurs, là où elle est connue
        self.assertEqual(self.r["factor"], [1, 2, 4, 40, 4, 400])
        self.assertEqual(self.r["unknown"], [0, 10, None])
        self.assertEqual(self.r["thick"], [25, 250, 1000])
        self.assertEqual(self.r["few"], 20)

    def test_labels(self):
        wide, narrow, small, crowd, none = self.r["tags"]
        self.assertEqual([t[0] for t in wide], ["POC 300", "VAH 350", "VAL 250", "Haut du jour 303"][:len(wide)])
        self.assertTrue(all(x == 497 for _, x, _ in wide))                               # contre l'échelle, à droite de la colonne
        self.assertEqual([t[0] for t in narrow], ["POC"])
        self.assertEqual([t[0] for t in small], ["POC"])
        self.assertEqual(crowd[0][0], "POC 300")
        ys = sorted(t[2] for t in crowd)
        self.assertTrue(all(b - a >= 12 for a, b in zip(ys, ys[1:])), ys)
        self.assertEqual(none, [])                                                       # sans prix, ou caché par l'en-tête

    def test_hover_says_what_a_row_is(self):
        a, b, c, spot, act, out, below = self.r["hover"]
        self.assertTrue(a.startswith("Profil du jour / 1500 – 1600 $ / "), a)
        for x in (a, b, c, spot):
            self.assertIn("du volume", x)
        self.assertIn("zone la plus échangée : son milieu est le POC", a)
        self.assertIn("dans la zone de valeur (70 % du volume)", b)
        self.assertIn("hors de la zone de valeur", c)
        self.assertIn("acheteurs 60 % · vendeurs 40 %", a)
        self.assertIn("chaque transaction à son prix", a)
        self.assertIn("Profil de la semaine (comptant)", spot)
        self.assertIn("40 % du volume à son prix exact, le reste d'après les bougies", spot)
        self.assertIn("de l'activité", act)                                              # historique compté en activité relative : pas de quantité à annoncer
        self.assertIn("estimé d'après les bougies", act)
        self.assertEqual((out, below), (None, None))

    def test_wiring(self):
        html, app, panels, formes, mtf = read("index.html"), read("app.js"), read("panels.js"), read("formes.js"), read("mtf.js")
        self.assertLess(html.index('src="profil.js"'), html.index('src="panels.js"'))
        self.assertIn("'profil.js'", app)
        self.assertIn("Profil.of('vis',", panels)
        self.assertIn("Profil.of(it.id || 'new', b,", formes)
        self.assertNotIn("d.session", mtf)
        self.assertNotIn("aimants classiques", (Path(__file__).resolve().parent.parent / "engine" / "periods.py").read_text(encoding="utf-8").lower())


if __name__ == "__main__":
    unittest.main()
