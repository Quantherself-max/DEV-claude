"""V72 · page Quant, « Qui est piégé ? » : positions à levier du mois, prix où elles perdent, prix où elles sont fermées de force
(engine/piege.py), ce que ça annonce (tools/mesure_piege.py) et les trois cartes de la page."""
from __future__ import annotations
import gzip
import json
import math
import random
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from config import Config
from data import reports as reports_mod
from engine import piege as pg
from server import App
from tests.test_v69 import PAGE, node, read
from tools import mesure_piege as mp

ROOT = Path(__file__).resolve().parent.parent
H, T0 = pg.HOUR, 1_790_000_000_000 // pg.HOUR * pg.HOUR


def flat(prices, t0=T0):
    """Bougies d'une heure sans mèche."""
    return [(t0 + i * H, p, p, p) for i, p in enumerate(prices)]


def seen(values, t0=T0):
    """Intérêt ouvert connu à la fin de chaque heure (None : pas de relevé)."""
    d = {t0 + (i + 1) * H: v for i, v in enumerate(values) if v is not None}
    return d.get


def walk(n, seed=5):
    """Marché au hasard : bougies avec mèches et intérêt ouvert, quelques relevés manquants."""
    r, p, oi, B, O = random.Random(seed), 100.0, 1000.0, [], []
    for i in range(n):
        q = p * math.exp(r.gauss(0, 0.01))
        B.append((T0 + i * H, max(p, q) * (1 + abs(r.gauss(0, 0.003))), min(p, q) * (1 - abs(r.gauss(0, 0.003))), q))
        p, oi = q, oi * math.exp(r.gauss(0, 0.012))
        O.append(None if r.random() < 0.03 or 300 <= i < 310 else oi)
    return B, O


class EntryTest(unittest.TestCase):
    """À quel prix ils sont entrés, et qui perd à chaque prix."""

    def test_average_entry_and_share_in_loss(self):
        P = pg.Positions(flat([10, 10, 20, 20]), seen([100, 110, 140, 140]))           # 10 pièces prises à 10, 30 à 20
        self.assertEqual(list(P.add), [0, 10, 30, 0])
        self.assertAlmostEqual(P.entry(), 17.5)
        self.assertEqual([P.losing(x) for x in (9, 15, 25)], [1.0, 0.75, 0.0])          # part des acheteurs en perte ; les vendeurs : le reste
        self.assertEqual((P.price_of(0.7), P.price_of(0.3)), (20, 20))                  # sous 20, trois acheteurs sur quatre perdent
        self.assertIsNone(pg.Positions(flat([10, 10]), seen([100, 90])).entry())        # aucune position prise : rien à dire
        self.assertIsNone(pg.Positions(flat([10, 10]), seen([None, None])).last_oi())

    def test_a_long_hole_adds_nothing(self):
        near = pg.Positions(flat([10] * 6), seen([100] + [None] * 4 + [150]))
        far = pg.Positions(flat([10] * 9), seen([100] + [None] * 7 + [150]))
        self.assertEqual((sum(near.add), sum(far.add)), (50, 0))                        # au-delà de six heures, on ne sait plus à quel prix ils sont entrés
        for k, want in ((5, 90), (6, 0)):                                               # six heures entre deux relevés : oui ; sept : non ; et le compte repart à chaque relevé
            O = [100] + [None] * k + [150] + [None] * k + [190]
            self.assertEqual(sum(pg.Positions(flat([10] * len(O)), seen(O)).add), want, k)

    def test_entry_at_the_very_price_and_nothing_to_say(self):
        P = pg.Positions(flat([10, 10, 20, 20]), seen([100, 110, 140, 140]))
        self.assertEqual([(P.losing(x), P.losing_at(3, x)) for x in (10, 20)], [(0.75, 0.75), (0.0, 0.0)])      # entré pile à ce prix : ni gagnant ni perdant, donc pas en perte
        void = pg.Positions(flat([10, 10]), seen([100, 90]))
        self.assertEqual((void.losing(10), void.losing_at(1, 10), void.price_of(0.5)), (None, None, None))
        tiny = pg.Positions(flat([10, 10, 20]), seen([100, 100.2, 100.5]))              # moins d'une pièce prise en tout : le calcul est le même
        self.assertEqual([round(x, 6) for x in (tiny.losing(15), tiny.losing_at(2, 15), tiny.entry(), tiny.price_of(0.5))], [0.6, 0.6, 16.0, 20])

    def test_same_as_a_naive_count(self):
        B, O = walk(1500)
        P, at = pg.Positions(B, seen(O)), {}
        last = age = None
        for i, (t, h, l, c) in enumerate(B):                                            # recalcul bête, position par position
            v = O[i]
            if v is not None:
                if last is not None and age < pg.GAP_H:
                    at[i] = max(0.0, v - last)
                last, age = v, 0
            elif age is not None:
                age += 1
        px = [(h + l + c) / 3 for _, h, l, c in B]
        for i in list(range(690, 1500, 13)) + [1499]:                                   # la fenêtre d'un mois avance : rien d'oublié, rien de trop aux deux bouts
            W = [(px[k], q) for k, q in at.items() if i - pg.MONTH < k <= i]
            n = sum(q for _, q in W)
            self.assertAlmostEqual(P.entry(i), sum(p * q for p, q in W) / n, places=8)
            self.assertAlmostEqual(P.losing_at(i, B[i][3]), sum(q for p, q in W if p > B[i][3]) / n, places=8)
        for x in (0.9, 0.97, 1.0, 1.04):
            self.assertAlmostEqual(P.losing(B[-1][3] * x), P.losing_at(1499, B[-1][3] * x), places=8)
        for s in (0.3, 0.5, 0.7):                                                       # sous ce prix, au moins cette part des acheteurs perd ; au-dessus, moins
            v = P.price_of(s)
            self.assertGreaterEqual(P.losing(v * (1 - 1e-9)), s - 1e-9)
            self.assertLess(P.losing(v * (1 + 1e-9)), s)

    def test_leverage_added_and_its_rank(self):
        P = pg.Positions(flat([10] * (24 * 100)), seen([100 * 1.001 ** i for i in range(24 * 99)] + [100 * 1.001 ** (24 * 99) * 1.05 ** (i / 6) for i in range(24)]))
        d7, rank = P.lever_rank()
        self.assertAlmostEqual(d7, P.oi[-1] / P.oi[-1 - 168] - 1)
        self.assertEqual(rank, 1.0)                                                     # jamais autant de levier ajouté en une semaine
        self.assertIsNone(pg.Positions(flat([10] * 300), seen([100 + i for i in range(300)])).lever_rank()[1])      # trop peu d'histoire pour un rang
        self.assertEqual(pg.Positions(flat([10] * 100), seen([100] * 100)).lever_rank(), (None, None))

    def test_leverage_by_hand(self):
        """Relevé absent : celui des six heures d'avant ; rang : sur les 180 derniers jours seulement."""
        n = 24 * 230
        r, O = random.Random(4), [1000.0]
        for _ in range(n - 1):
            O.append(O[-1] * math.exp(r.gauss(0, 0.004)))
        O = [v * (3 if k < 24 * 30 and k % 400 < 30 else 1) for k, v in enumerate(O)]      # il y a plus de 180 jours : des semaines folles, qui ne comptent plus
        for k in (n - 1, n - 2, n - 3, n - 1 - 168, n - 5 - 168):
            O[k] = None
        P = pg.Positions(flat([10] * n), seen(O))
        back = lambda k, h=6: next((O[j] for j in range(k, k - h, -1) if j >= 0 and O[j] is not None), None)
        lev = lambda k: None if k < 168 else back(k) / back(k - 168) - 1
        self.assertEqual(P.lever(n - 1), O[n - 4] / O[n - 170] - 1)
        old = [lev(k) for k in range(n - 1 - 4, n - 1 - 180 * 24 - 1, -4)]
        now, rank = P.lever_rank()
        self.assertAlmostEqual(now, lev(n - 1))
        self.assertAlmostEqual(rank, sum(x < now for x in old) / len(old))
        self.assertNotAlmostEqual(rank, sum(x < now for x in old + [lev(k) for k in range(168, n - 1 - 180 * 24, 4)]) / (len(old) + len(range(168, n - 1 - 180 * 24, 4))), places=3)
        for k, ok in ((5, True), (6, False)):                                           # cinq relevés absents : le sixième sert ; six : on ne sait plus
            Q = pg.Positions(flat([10] * 200), seen([100.0] * (200 - k) + [None] * k))
            self.assertEqual(Q.lever(199) is not None, ok, k)
        Q = pg.Positions(flat([10] * 169), seen([100.0] + [None] * 167 + [130.0]))      # le premier relevé de tous, sept jours pile avant
        self.assertAlmostEqual(Q.lever(168), 0.3)
        self.assertIsNone(Q.lever(167))


class ForcedTest(unittest.TestCase):
    """À quel prix elles sont fermées de force, et combien."""

    def test_liquidation_price(self):
        self.assertAlmostEqual(pg.liq_price(100, 1, 10), 90.4)                          # un acheteur ×10 : 10 % moins la marge de maintenance
        self.assertAlmostEqual(pg.liq_price(100, -1, 10), 109.6)
        self.assertAlmostEqual(pg.liq_price(100, 1, 25), 96.4)

    def test_scale_of_the_real_liquidations(self):
        for m, want in ((0.03, 0.24), (0.05, 0.44), (0.10, 1.0)):
            self.assertAlmostEqual(100 * pg.forced_share(m), want, delta=0.02)
        self.assertEqual(pg.forced_share(-0.1), 0.0)

    def test_the_map_of_the_chart_is_brought_back_to_real_amounts(self):
        """La carte des liquidations du graphique suppose que toute position finit liquidée. Sur des trajets au hasard, elle annonce environ dix fois ce que
        les vraies liquidations ferment pour un mouvement de 10 % : MAP_REAL la ramène à cette échelle."""
        from engine.atr import Candle
        from engine.liqmap import LiqMap, band_price
        got = []
        for seed in range(4):
            r, p, oi, bars, seen_oi = random.Random(seed), 100.0, 1e6, [], {}
            for i in range(24 * 60):
                o, p = p, p * math.exp(r.gauss(0, 0.006))
                oi, v = max(5e5, oi * math.exp(r.gauss(0, 0.008))), oi * r.uniform(0.05, 0.2)
                bars.append(Candle(i * H, o, max(o, p) * 1.0015, min(o, p) * 0.9985, p, v, v * r.uniform(0.45, 0.55), v * p))
                seen_oi[(i + 1) * H] = oi
            m = LiqMap(days=90)
            m.feed(bars, seen_oi.get)
            down, up = m.eng._bands_now()
            got += [sum(v for b, v in down.items() if band_price(b) >= p * 0.9) / oi, sum(v for b, v in up.items() if band_price(b) <= p * 1.1) / oi]
        raw = sorted(got)[len(got) // 2] / pg.forced_share(0.1)
        self.assertTrue(6 <= raw <= 20, raw)
        self.assertTrue(0.5 <= raw * pg.MAP_REAL <= 2.0, raw * pg.MAP_REAL)

    def test_levels_same_as_a_naive_count(self):
        B, O = walk(600, 9)
        P = pg.Positions(B, seen(O))
        L, now = P.levels(), P.keep[-1]
        want = {1: [], -1: []}
        for i in range(600):
            if P.add[i] > 0:
                low, high = min(b[2] for b in B[i:]), max(b[1] for b in B[i:])
                for lev, part in pg.PARTS:
                    a, b, q = pg.liq_price(P.px[i], 1, lev), pg.liq_price(P.px[i], -1, lev), P.add[i] * now / P.keep[i] * part
                    if a < low:
                        want[1].append((a, q))
                    if b > high:
                        want[-1].append((b, q))
        for s in (1, -1):
            self.assertEqual(len(L[s]), len(want[s]))
            for (p, q), (u, v) in zip(sorted(L[s]), sorted(want[s])):
                self.assertAlmostEqual(p, u, places=8)
                self.assertAlmostEqual(q, v, places=8)
        px = B[-1][3]
        for t in (0.9, 0.97, 1.03, 1.1):
            s, x = (1 if t < 1 else -1), px * t
            hit = sum(q for p, q in want[s] if (p >= x if s > 0 else p <= x))
            self.assertAlmostEqual(P.forced(px, [x])[0], 0.5 * P.last_oi() * pg.forced_share(abs(t - 1)) + 0.5 * hit, places=6)
        far = P.forced(px, [px * (1 + k / 100) for k in range(-15, 16)])
        self.assertEqual(far[15], 0.0)
        self.assertEqual((far[:16], far[15:]), (sorted(far[:16], reverse=True), sorted(far[15:])))      # plus le prix va loin, plus il en ferme

    def test_cheap_coins_have_levels_on_both_sides(self):
        """PUMP vaut un quart de centime : les vendeurs ont aussi leurs prix de fermeture."""
        L = pg.Positions(flat([0.0025] * 12), seen([100, 200] + [200] * 10)).levels()
        self.assertEqual((len(L[1]), len(L[-1])), (len(pg.PARTS), len(pg.PARTS)))
        self.assertEqual(pg.Positions([], seen([])).levels(), {1: [], -1: []})

    def test_positions_closed_do_not_come_back_when_others_open(self):
        """100 pièces prises à 100, puis la moitié de tout se ferme, puis 100 autres sont prises à 104 : il reste 50 des premières et 100 des nouvelles."""
        P = pg.Positions(flat([100, 100, 100, 104, 104]), seen([100, 200, 100, 200, 200]))
        got = {}
        for p, q in P.levels()[1]:
            for entry in (100, 104):
                for lev, part in pg.PARTS:
                    if abs(p - pg.liq_price(entry, 1, lev)) < 1e-9:
                        got.setdefault(entry, set()).add(round(q / part, 6))
        self.assertEqual(got, {100: {50.0}, 104: {100.0}})

    def test_shares_come_from_the_real_liquidations(self):
        """Réglage lu dans l'étude : 13 % des positions prises finissent fermées de force, surtout les moins risquées (elles sont bien plus nombreuses)."""
        self.assertAlmostEqual(sum(p for _, p in pg.PARTS), 0.1290, places=4)
        self.assertEqual([lev for lev, _ in pg.PARTS], [50, 25, 10, 5, 3])
        self.assertAlmostEqual(sum(p / lev for lev, p in pg.PARTS), 0.02978, places=4)

    def test_a_level_already_touched_is_gone(self):
        O = [100, 200] + [200] * 10
        calm, dip = flat([100] * 12), flat([100] * 12)
        dip[6] = (dip[6][0], 100, 95, 100)                                              # une mèche à −5 % : les leviers ×25 et ×50 ont sauté
        at = lambda B: {round(p, 1) for p, _ in pg.Positions(B, seen(O)).levels()[1]}
        self.assertEqual(at(calm) - at(dip), {98.4, 96.4})

    def test_closed_positions_leave_the_map(self):
        B, half = flat([100] * 12), [100, 200] + [200] * 5 + [100] * 5
        full, less = (sum(q for _, q in pg.Positions(B, seen(o)).levels()[1]) for o in ([100, 200] + [200] * 10, half))
        self.assertAlmostEqual(less, full / 2)


class VerdictTest(unittest.TestCase):
    def test_words(self):
        # (part des acheteurs en perte, écart de la foule) : un côté perd nettement, et il est ou non plus nombreux que d'habitude
        for loss, crowd, want in ((0.8, 0.2, "fort"), (0.8, 0.0, "simple"), (0.8, -0.2, "peu"), (0.8, None, "simple"), (0.5, 0.3, "non"), (0.2, -0.2, "fort"), (0.2, 0.2, "peu"), (None, 0.2, "non")):
            self.assertEqual(pg.verdict(loss, crowd), want, (loss, crowd))
        self.assertEqual([pg.side_of(x) for x in (0.7, 0.69, 0.31, 0.3, None)], [1, 0, 0, -1, 0])
        self.assertEqual([pg.share_of(x) for x in (None, 0.0, 1.0, 3.0)], [None, None, 0.5, 0.75])      # trois comptes acheteurs pour un vendeur : 75 %

    def test_crowd_is_compared_to_its_own_month(self):
        gap, usual = pg.crowd_gap([1.5] * 100 + [1.8])
        self.assertAlmostEqual(gap, math.log(1.8 / usual))
        self.assertGreater(gap, 0.17)
        self.assertEqual(pg.crowd_side(pg.crowd_gap([3.0] * 100)[0]), 0)                # trois acheteurs pour un vendeur, comme toujours : rien à en dire
        self.assertEqual(pg.crowd_gap([1.5] * 30), (None, None))                        # moins d'une semaine
        self.assertEqual(pg.crowd_gap([1.5] * 100 + [pg.NAN]), (None, None))            # relevé du moment absent

    def test_reading(self):
        n = 24 * 40
        P = pg.Positions(flat([101 - i / 1000 for i in range(n - 48)] + [110] * 48), seen([1000 + i for i in range(n)]))      # une lente baisse, puis un saut
        r = pg.read(P, 110.0, [1.0] * 180 + [0.7])
        self.assertEqual((r["ready"], r["side"], r["verdict"]), (True, -1, "fort"))     # le prix a sauté au-dessus de presque toutes les entrées : vendeurs piégés
        self.assertAlmostEqual(r["entry"], (sum(101 - i / 1000 for i in range(n - 720, n - 48)) + 110 * 48) / 720)
        self.assertAlmostEqual(r["loss"], 0.0)                                          # aucun acheteur n'est entré plus haut
        self.assertEqual(r["since"], P.t[n - 48])                                       # depuis le saut
        self.assertEqual((r["crowd"]["side"], round(r["crowd"]["share"], 3)), (-1, 0.412))
        m = r["map"]
        self.assertEqual((len(m["loss"]), len(m["cum"]), len(m["usd"])), (61, 61, 60))
        self.assertAlmostEqual(m["lo"] + 30 * m["step"], 110.0)                         # le prix est au milieu de la carte
        self.assertEqual(m["loss"], sorted(m["loss"], reverse=True))
        self.assertTrue(all(v >= 0 for v in m["usd"]))
        self.assertEqual([t["lev"] for t in r["tiers"]], [25, 10, 5])
        self.assertFalse(pg.read(pg.Positions(flat([1] * 50), seen([1] * 50)), 1.0)["ready"])
        self.assertFalse(pg.read(P, 0.0)["ready"])


    def test_every_figure_of_the_page_by_hand(self):
        B, O = walk(1400, 21)
        P, px = pg.Positions(B, seen(O)), B[-1][3] * 1.013
        r = pg.read(P, px, [1.1] * 60 + [1.3])
        W = [((h + l + c) / 3, P.add[k]) for k, (_, h, l, c) in enumerate(B) if k > 1399 - 720 and P.add[k] > 0]
        n = sum(q for _, q in W)
        e = sum(p * q for p, q in W) / n
        lose = lambda x: sum(q for p, q in W if p > x) / n
        last = next(v for v in reversed(O) if v is not None)
        self.assertAlmostEqual(r["entry"], e)
        self.assertAlmostEqual(r["gap"], (px - e) / e)
        self.assertAlmostEqual(r["loss"], lose(px))
        self.assertAlmostEqual(r["oi"], last * px)
        self.assertEqual((r["price"], r["days"], r["asOf"]), (px, 30.0, B[-1][0] + H))
        for key, share in (("trapLong", 0.7), ("half", 0.5), ("trapShort", 0.3)):        # sous ce prix, au moins cette part des acheteurs perd
            self.assertGreaterEqual(lose(r[key] * 0.999999) + 1e-9, share, key)
            self.assertLess(lose(r[key]), share, key)
        self.assertLess(r["trapLong"], r["half"])
        self.assertLess(r["half"], r["trapShort"])
        self.assertEqual([(t["lev"], round(t["long"] / e, 6), round(t["short"] / e, 6)) for t in r["tiers"]], [(25, 0.964, 1.036), (10, 0.904, 1.096), (5, 0.804, 1.196)])
        m, L = r["map"], P.levels()
        grid = [m["lo"] + k * m["step"] for k in range(61)]
        self.assertAlmostEqual(m["step"], px * 0.005)
        closed = lambda x: P.forced(px, [x], L)[0]                                      # pièces fermées si le prix va jusque-là
        for k, x in enumerate(grid):
            self.assertAlmostEqual(m["loss"][k], lose(x), places=6)
            self.assertAlmostEqual(m["cum"][k], closed(x) * (px + x) / 2, delta=1e-6 * last * px)      # en dollars, au prix moyen du chemin
        for k in range(60):                                                             # chaque barre : ce que ferme cette tranche-là, au prix atteint, en s'éloignant du prix des deux côtés
            far, near = (grid[k], grid[k + 1]) if k < 30 else (grid[k + 1], grid[k])
            self.assertAlmostEqual(m["usd"][k], (closed(far) - closed(near)) * far, delta=1e-6 * last * px)
        self.assertGreater(min(sum(m["usd"][:30]), sum(m["usd"][30:])), 0)

    def test_young_pair(self):
        """Une paire suivie depuis dix jours : la page dit dix jours, pas un mois ; il en faut sept."""
        for n, ready in ((167, False), (168, True)):
            P = pg.Positions(flat([10] * n), seen([100 + i for i in range(n)]))
            r = pg.read(P, 10.0)
            self.assertEqual((r["ready"], r.get("since")), (ready, None), n)
        for n in range(168, 200):                                                       # une paire toute neuve qui perd depuis le début : la carte ne plante pas, à aucune heure
            P = pg.Positions(flat([200 - i / 10 for i in range(n)]), seen([100 + i for i in range(n)]))
            r = pg.read(P, 150.0)
            self.assertEqual((r["ready"], r["side"], r["since"]), (True, 1, P.t[180] if n > 180 else None), n)
        P = pg.Positions(flat([0.002] * 300), seen([None] * 59 + [100 + i for i in range(241)]))      # premier relevé à la 60e heure : premières positions à la 61e
        r = pg.read(P, 0.002)                                                           # et un prix bien sous un dollar (PUMP)
        self.assertEqual((r["ready"], r["days"], r["crowd"]), (True, 240 / 24, None))
        self.assertEqual([pg.read(P, x)["ready"] for x in (None, 0, -1.0)], [False] * 3)
        self.assertFalse(pg.read(pg.Positions(flat([10] * 300), seen([100 - i / 10 for i in range(300)])), 10.0)["ready"])      # aucune position prise : pas de prix d'entrée

    def test_since_when(self):
        """Depuis quand ce côté perd, à l'heure près, quel que soit le côté."""
        n = 1000
        for gone in (1, 2, 9, 10, 57):
            for jump, side in ((90.0, 1), (110.0, -1)):
                C = [100 + side * k / 1000 for k in range(n - gone)] + [jump] * gone      # jusque-là, ce côté gagnait
                P = pg.Positions(flat(C), seen([1000 + k for k in range(n)]))
                self.assertEqual(pg.since(P, side, jump), P.t[n - gone], (gone, side))
        # la moitié pile perd : c'est encore « en perte » ; et si ça n'a jamais été autrement, la date est celle du début de ce qu'on sait lire
        slope = pg.Positions(flat([200 - k / 10 for k in range(n)]), seen([1000 + k for k in range(n)]))
        self.assertEqual(pg.since(slope, 1, 100.0), slope.t[pg.MONTH // 4])
        self.assertEqual((pg.since(slope, 0, 100.0), pg.since(pg.Positions([], seen([])), 1, 1.0)), (None, None))
        self.assertEqual(pg.since(slope, -1, 100.0), slope.t[-1])                       # les vendeurs, eux, ne perdent pas
        half = [10, 10] + [20, 10] * 400                                                # une heure à 20, une heure à 10 : au prix de 10, la moitié des acheteurs perd
        P = pg.Positions(flat(half), seen([1000 + k for k in range(len(half))]))
        self.assertAlmostEqual(P.losing_at(len(half) - 1, 10), 0.5)
        self.assertLess(pg.since(P, 1, 10), P.t[len(half) - 3])

    def test_history_drawn(self):
        B, O = walk(3000, 4)
        P = pg.Positions(B, seen(O))
        h = pg.history(P)
        want = sorted(range(2999, 3000 - 24 * 90 - 1, -4))
        self.assertEqual((h["t"], h["px"]), ([int(P.t[i]) for i in want], [B[i][3] for i in want]))      # 90 jours, un point toutes les quatre heures, le dernier est le dernier
        self.assertEqual(h["e"], [P.entry(i) for i in want])
        young = pg.history(pg.Positions(B[:400], seen(O)))
        self.assertEqual((len(young["t"]), young["t"][0]), (len(range(399, 179, -4)), int(P.t[399 - 4 * (219 // 4)])))      # il faut une semaine de positions pour une moyenne
        for n in (401, 402, 404):                                                       # la 180e heure compte quand elle tombe juste
            self.assertEqual(pg.history(pg.Positions(B[:n], seen(O)))["t"], [int(P.t[i]) for i in range(180, n) if (n - 1 - i) % 4 == 0])

    def test_crowd_needs_a_week_and_ignores_holes(self):
        self.assertEqual([pg.crowd_gap([1.0] * n)[0] is None for n in (41, 42)], [True, False])      # un relevé toutes les quatre heures : 42 par semaine
        gap, usual = pg.crowd_gap([2.0] * 20 + [pg.NAN, 0.0, -1.0] + [2.0] * 40)
        self.assertAlmostEqual(gap, 0.0)
        self.assertAlmostEqual(usual, 2.0)
        old, _ = pg.crowd_gap([50.0] * 100 + [1.0] * 180)                               # il y a plus d'un mois : oublié
        self.assertAlmostEqual(old, 0.0)
        self.assertEqual(pg.crowd_gap([1.0] * 60 + [0.0]), (None, None))


class FollowTest(unittest.TestCase):
    """La lecture servie à la page : refaite à chaque heure fermée, jamais avec des bougies à venir."""

    def test_the_hour_that_just_closed_counts(self):
        B, O = walk(1200)
        clock = [T0 + 1000 * H - 1]
        s = pg.Suivi(lambda since: B, lambda: seen(O), lambda: [1.2] * 60, lambda: clock[0])
        a = s.page(100.0)["asOf"]
        clock[0] += 1                                                                   # 10:00:00.000 pile : la bougie de 9 h est fermée
        b = s.page(100.0)
        self.assertEqual((a, b["asOf"], b["hist"]["t"][-1]), (T0 + 999 * H, T0 + 1000 * H, T0 + 1000 * H))

    def test_rebuilt_only_when_something_can_have_changed(self):
        B, O = walk(1200)
        clock, asked = [T0 + 1000 * H + 60_000], []
        s = pg.Suivi(lambda since: asked.append(since) or [b for b in B if b[0] >= since], lambda: seen(O), lambda: [1.2] * 60, lambda: clock[0])
        a = s.page(B[999][3])
        self.assertTrue(a["ready"])
        self.assertEqual(a["asOf"], T0 + 1000 * H)                                      # les 200 bougies d'après l'horloge sont ignorées
        self.assertEqual(s.page(B[999][3])["entry"], a["entry"])
        clock[0] += 13 * 60_000 + 59_000                                                # dans le même quart d'heure : rien n'est refait
        s.page(B[999][3])
        self.assertEqual(len(asked), 1)
        clock[0] -= 13 * 60_000 + 59_000
        clock[0] += 900_000
        s.page(B[999][3])
        self.assertEqual(len(asked), 2)                                                 # un quart d'heure plus tard : un relevé en retard a pu arriver
        clock[0] += H
        self.assertEqual(s.page(B[1000][3])["asOf"], T0 + 1001 * H)
        self.assertEqual(len(a["hist"]["t"]), len(a["hist"]["e"]))
        self.assertEqual(a["hist"]["t"][-1], a["asOf"])

    def test_the_crowd_is_compared_to_thirty_days(self):
        """Un relevé toutes les quatre heures : 180 font un mois. Les vingt plus anciens du mois comptent, ceux d'avant non."""
        B, O = walk(1200)
        s = pg.Suivi(lambda since: B, lambda: seen(O), lambda: [9.0] * 50 + [math.e] * 20 + [1.0] * 160, lambda: T0 + 1200 * H)
        self.assertAlmostEqual(s.page(100.0)["crowd"]["gap"], -20 / 180)

    def test_a_failure_does_not_stay(self):
        B, O = walk(1200)
        up = [False]

        def bars(since):
            if not up[0]:
                raise OSError("panne")
            return B
        s = pg.Suivi(bars, lambda: seen(O), list, lambda: T0 + 1200 * H)
        self.assertRaises(OSError, s.page, 100.0)
        up[0] = True
        self.assertTrue(s.page(100.0)["ready"])


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=cls.tmp, port=0, heatmap_days=40), env_path=None)
        cls.app.service.refresh_all()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_page(self):
        r = json.loads(json.dumps(self.app.trap_page("BTCUSDT"), allow_nan=False))
        self.assertTrue(r["ready"], r)
        self.assertEqual(r["symbol"], "BTCUSDT")
        self.assertLess(r["trapLong"], r["trapShort"])
        self.assertLess(sum(r["map"]["usd"]), 0.05 * r["oi"])                           # jamais plus que ce que les vraies liquidations montrent
        self.assertEqual(sorted(r["after"]["rows"]), ["long", "short"])
        self.assertIsNone(r["crowd"])                                                   # deux jours de relevés seulement ici : on ne dit pas de quel côté est la foule
        self.assertFalse(self.app.trap_page("XRPUSDT")["ready"])

    def test_works_without_the_liquidation_map(self):
        full, self.app.liqmaps, self.app.traps = self.app.liqmaps, {}, {}
        try:
            r = self.app.trap_page("SOLUSDT")
            self.assertTrue(r["ready"], r)
        finally:
            self.app.liqmaps, self.app.traps = full, {}

    def test_crowd_comes_from_the_radar_and_the_last_reading(self):
        m = self.app.service.markets["BTCUSDT"]
        old, self.app.radar, self.app.traps = m.store.ctx.get("ls_global"), SimpleNamespace(series={"BTCUSDT": SimpleNamespace(ls=[1.0] * 180)}), {}
        try:
            m.store.ctx["ls_global"] = [(0, 1.0, 0.5), (1, 1.5, 0.6)]
            c = self.app.trap_page("BTCUSDT")["crowd"]
            self.assertEqual((c["side"], round(c["share"], 3)), (1, 0.6))
        finally:
            m.store.ctx["ls_global"], self.app.radar, self.app.traps = old, None, {}

    def test_amounts_of_the_old_card_are_gone(self):
        self.assertNotIn("stops", self.app.lever_view("BTCUSDT"))                       # elle supposait que toute position finit liquidée : 6 à 15 fois trop
        self.assertIn("real=MAP_REAL", (ROOT / "server.py").read_text(encoding="utf-8"))
        self.assertIn("* (H.real || 1)", read("desk.js"))


class StudyTest(unittest.TestCase):
    """La mesure : même code que la page, sur des données fabriquées, puis le rapport livré."""

    def test_tool_on_made_up_data(self):
        with tempfile.TemporaryDirectory() as d:
            r = random.Random(3)
            for sym in ("AAAUSDT", "BBBUSDT"):
                p, oi, ls = 100.0, 1000.0, 1.5
                with gzip.open(Path(d) / f"{sym}.csv.gz", "wt", encoding="utf-8") as f:
                    for i in range(24 * 260):
                        q = p * math.exp(r.gauss(0, 0.008))
                        oi, ls = oi * math.exp(r.gauss(0, 0.01)), max(0.4, ls * math.exp(r.gauss(0, 0.02)))
                        f.write(f"{T0 + i * H},{p},{max(p, q) * 1.002},{min(p, q) * 0.998},{q},1,1,1,{oi},{ls},\n")
                        p = q
            rep = mp.study(Path(d), 1)
        self.assertEqual((rep["kind"], rep["coins"]), ("piege", 2))
        self.assertGreater(rep["rows"]["long"]["n"] + rep["rows"]["short"]["n"], 50)
        self.assertEqual(rep["rules"], {"loss": pg.LOSS, "crowd": pg.CROWD, "month": pg.MONTH})
        json.dumps(rep, allow_nan=False)

    def test_shipped_report(self):
        rep = reports_mod.load([ROOT / "reports"], "ALL", "piege")
        self.assertEqual(rep["rules"], {"loss": pg.LOSS, "crowd": pg.CROWD, "month": pg.MONTH})      # les seuils de la page sont ceux qui ont été mesurés
        a, b = rep["rows"]["long"]["d7"], rep["rows"]["short"]["d7"]
        self.assertLess(a["avg"], a["base"])
        self.assertGreater(b["avg"], b["base"])
        x = reports_mod.brief([ROOT / "reports"], "ALL", "piege")
        self.assertEqual((x["badge"]["state"], x["figure"]["form"]), ("mid", "move"))
        self.assertIn("Un vent, pas un signal", x["badge"]["short"])
        self.assertIn("piege: ['Qui est piégé ?'", read("backtest.js"))


DATA = r"""
load('viz.js', 'qtab.js'); const Q = get('QUANTV')._, V = get('VIZ'), N = 61;
const words = h => String(h).replace(/<svg[\s\S]*?<\/svg>/g, '').replace(/<[^>]*>/g, ' ').replace(/[\u00a0\u202f\s]+/g, ' ').replace(/ ([.,)])/g, '$1').trim();
const loss = Array.from({length: N}, (_, i) => Math.max(0, Math.min(1, 1.2 - i / 35))), cum = loss.map((_, i) => Math.abs(i - 30) * 2.6e6);
const base = {ready: true, symbol: 'BTCUSDT', price: 100000, entry: 102000, gap: -0.0196, loss: 0.73, half: 101500, trapLong: 100500, trapShort: 104000, days: 30, side: 1, verdict: 'fort', since: Date.now() - 72 * 36e5, oi: 9e9, asOf: Date.now(),
  crowd: {side: 1, gap: 0.3, share: 0.64, usual: 0.56}, lever: {d7: 0.062, rank: 0.84}, map: {lo: 85000, step: 500, loss, cum, usd: loss.slice(1).map(() => 2.6e6)}, tiers: [{lev: 25, long: 98328, short: 105672}, {lev: 10, long: 92208, short: 111792}, {lev: 5, long: 101000, short: 99000}],
  hist: {t: [1, 2, 3].map(k => Date.now() - (4 - k) * 864e5), px: [99000, 103000, 101000], e: [100000, 101000, 102000]},
  after: {coins: 31, period: {start: Date.UTC(2021, 10, 1)}, rows: {long: {d7: {avg: -0.0085, base: 0.0021, right: 0.547}}, short: {d7: {avg: 0.022, base: 0.0021, right: 0.49}}}, lever: {hot: {oi: -0.028}, cold: {oi: 0.004}}}};
const LT = {st: {symbol: 'BTCUSDT'}, fmtP: v => String(Math.round(v)).replace(/(\d)(?=(\d{3})+$)/g, '$1 '), change24: () => 0}; Q.set({LT});
const see = (o, k) => { Q.set({trap: o && {...base, ...o}}); return words(Q[k]()); };
"""


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + DATA + r"""
out.fort = see({}, 'trapCard'); out.simple = see({verdict: 'simple', crowd: {side: 0, share: 0.56, usual: 0.56}}, 'trapCard'); out.short = see({side: -1, loss: 0.2, verdict: 'peu'}, 'trapCard');
out.none = see({side: 0, loss: 0.5, verdict: 'non', since: null}, 'trapCard'); out.blind = see({crowd: null, verdict: 'simple'}, 'trapCard');
out.stops = see({}, 'stopsCard'); out.entry = see({}, 'entryCard'); out.kpi = see({}, 'kpis'); out.kpi0 = see({side: 0, loss: 0.5}, 'kpis');
out.wait = see(null, 'trapCard'); out.soon = see({ready: false, why: 'il faut une semaine'}, 'stopsCard'); out.other = (Q.set({trap: {...base, symbol: 'SOLUSDT'}}), words(Q.trapCard()));
// le dessin : aucune coordonnée illisible, à toutes les tailles, et la bulle au survol
const make = () => { const kid = () => ({a: {}, setAttribute(k, v) { this.a[k] = v; }, style: {}}); const g = {style: {}, children: [kid(), kid(), kid()]}; return {innerHTML: '', g, querySelector: () => g, getBoundingClientRect: () => ({left: 0, top: 0})}; };
out.bad = []; const tips = []; V.tip = h => { if (h) tips.push(words(h)); }; V.touch = () => {};
[320, 700, 1000].forEach(w => [{}, {trapLong: 80000, trapShort: 130000}, {price: 100000, entry: 114000}].forEach(o => { const el = make(); Q.scissors(el, {T: {...base, ...o}}, w, 316); if (/NaN|undefined|Infinity/.test(el.innerHTML)) out.bad.push([w, JSON.stringify(o)]); out.svg = el.innerHTML; el.onpointermove({clientX: 10, clientY: 5}); el.onpointermove({clientX: w - 70, clientY: 5}); }));
out.tips = tips.slice(0, 2);
""")

    def test_verdict_card(self):
        r = self.r
        for s in ("Acheteurs piégés", "ils sont plus nombreux que d'habitude", "Acheteurs en perte 73 %", "Vendeurs en perte 27 %", "102 000 prix −2,0 %", "64 % à l'achat d'habitude 56 %", "+6,2 % exposés", "En perte depuis 3 jours",
                  "Mesuré sur 31 cryptos depuis 2021 : dans ce cas, le prix a fait −0,9 % en moyenne sur 7 jours, contre +0,2 % d'habitude. Mais il n'a baissé que 55 fois sur 100 : un vent, pas un signal."):
            self.assertIn(s, r["fort"], s)
        self.assertIn("ils ne sont pas plus nombreux que d'habitude", r["simple"])
        self.assertNotIn("Et ensuite", r["simple"])                                     # seul le cas mesuré est annoncé
        self.assertIn("Vendeurs piégés", r["short"])
        self.assertIn("moins nombreux", r["short"])
        self.assertIn("Personne n'est piégé", r["none"])
        self.assertIn("Aucun des deux côtés ne perd nettement. Le plus proche : les acheteurs, sous 100 500 (+0,5 %).", r["none"])
        self.assertNotIn("En perte depuis", r["none"])
        self.assertIn("On ne sait pas encore s'ils sont plus nombreux", r["blind"])
        self.assertNotIn("La foule", r["blind"])

    def test_prices_where_they_must_close(self):
        r = self.r["stops"]
        for s in ("Acheteurs : déjà piégés (sous 100 500).", "Vendeurs : piégés au-dessus de 104 000 (+4,0 %).", "environ 26 M$ d'acheteurs fermés de force en baisse, 26 M$ de vendeurs en hausse",
                  "Acheteur fermé de force à 98 328 −1,7 % 92 208 −7,8 % déjà passé", "Vendeur fermé de force à 105 672 +5,7 % 111 792 +11,8 % déjà passé"):
            self.assertIn(s, r, s)

    def test_entry_card_and_tile(self):
        self.assertIn("Le prix est 2,0 % en dessous : les acheteurs du mois perdent en moyenne.", self.r["entry"])
        self.assertIn("Qui est piégé ? Les acheteurs 73 % de leurs positions perdent", self.r["kpi"])
        self.assertIn("Qui est piégé ? Personne gains et pertes partagés", self.r["kpi0"])
        self.assertNotIn("Zone la plus chargée", read("qtab.js"))

    def test_waiting_and_missing(self):
        self.assertIn("Chargement", self.r["wait"])
        self.assertIn("Chargement", self.r["other"])                                    # la lecture d'une autre paire n'est jamais montrée
        self.assertIn("il faut une semaine", self.r["soon"])

    def test_drawing(self):
        self.assertEqual(self.r["bad"], [])
        self.assertIn("Acheteurs piégés", self.r["svg"])
        self.assertRegex(self.r["tips"][0], r"^8\d \d{3} \(−1\d,\d %\) Vendeurs en perte 0 % Acheteurs en perte 100 % Acheteurs fermés de force ≈ \d\d,\d M\$$")
        self.assertIn("Vendeurs fermés de force", self.r["tips"][1])


class CardDetailsTest(unittest.TestCase):
    """Carte « Qui est piégé ? » : chaque phrase, chaque seuil et chaque trait du dessin, calculés à la main."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + DATA + r"""
const plain = h => h.replace(/[\u00a0\u202f]/g, ' '), html = (o, k = 'trapCard') => { Q.set({trap: {...base, ...o}}); return plain(Q[k]()); }, cut = (o, re) => (words(html(o)).match(re) || [])[1] ?? null, H36 = 36e5;
const look = o => { const h = html(o); return [h.match(/class="cd ?(\w*)"/)[1], h.match(/class="hero ?(\w*)">([^<]*)/).slice(1).join('|'), words(h.match(/class="rd ctr">(.*?)<\/p>/)[1])]; };
out.look = [{}, {verdict: 'simple'}, {verdict: 'peu'}, {side: -1, verdict: 'fort'}, {side: 0, verdict: 'non'}, {crowd: null}].map(look);
out.near = [102000, 102300, 103000].map(price => look({side: 0, verdict: 'non', price, trapLong: 100500, trapShort: 104000})[2].split('proche : ')[1]);
out.bars = [0.73, 0.2].map(loss => html({loss}).match(/Vendeurs en perte.*?Acheteurs en perte.*?<\/div>/)[0].match(/\d+ %/g).join());
const rank = r => { const h = html({lever: {d7: 0.062, rank: r}}); return [words(h).match(/7 jours \?? ?(.*?) En perte/)[1], (h.match(/data-help="(Plus que[^"]*|Variation[^"]*)"/) || [])[1]]; };
out.rank = [0.8, 0.79, 0.21, 0.2, 0, null].map(rank); out.noLever = words(html({lever: {d7: null, rank: 0.9}})).includes('Levier ajouté'); out.down = cut({lever: {d7: -0.031, rank: 0.5}}, /7 jours \?? ?(\S+ %)/); out.noStudy = html({after: null}).match(/data-help="(Plus que[^"]*)"/)[1];
out.since = [0.2, 1.6, 47.9, 48, 60, 90].map(h => cut({since: Date.now() - h * H36}, /En perte depuis (\d+ \w+)/)); out.sinceNone = [cut({since: null}, /En perte depuis (.*)/), cut({side: 0, verdict: 'non'}, /En perte depuis (.*)/)];
out.days = [30, 29, 28.9, 9.2].map(days => cut({days}, /prises sur Binance(.*?)\. Est/)); const next = o => { const h = html(o).match(/class="qh">Et ensuite \?<\/div><p class="rd">(.*?)<\/p>/); return h && h[1]; };
out.next = [next({}), next({side: -1}), next({verdict: 'simple'}), next({after: {...base.after, rows: {short: {}}}}), next({after: {coins: 3}})];
// fermetures forcées : ce qui est déjà passé, et l'ordre de grandeur
const st = (o, re) => { const m = words(html(o, 'stopsCard')).match(re); return m && m.slice(1).join('|'); }, M = base.map;
out.stop = [{}, {price: 100500}, {price: 104000}, {price: 102000}].map(o => st(o, /estimation (.*?)\. (Vendeurs.*?)\. /)); out.near5 = [5e6, 9.94e6, 1e7, 123.4e6].map(v => st({map: {...M, cum: M.cum.map((c, i) => (i === 20 ? v : i === 40 ? v * 2 : 0))}}, /environ (.*?) d'acheteurs fermés de force en baisse, (.*?) de vendeurs/));
out.at = st({price: 105672, trapLong: 90000, trapShort: 120000}, /Acheteur fermé de force à (.*?) Vendeur fermé de force à (.*)$/); out.gap = [0.0099, -0.0099, 0.011, -0.011].map(gap => { Q.set({trap: {...base, gap}}); return words(Q.entryCard()).match(/90 jours \?? ?(.*?\.)(?: |$)/)[1]; });
// le dessin
const make = () => { const kid = () => ({a: {}, setAttribute(k, v) { this.a[k] = v; }, style: {}}); const g = {style: {}, children: [kid(), kid(), kid()]}; return {innerHTML: '', g, querySelector: () => g, getBoundingClientRect: () => ({left: 5, top: 0})}; };
const tips = []; V.tip = h => tips.push(h && words(h)); V.touch = () => {}; out.T = {loss: M.loss, usd: M.usd, cum: M.cum};
const draw = (o, w = 700) => { const el = make(); Q.scissors(el, {T: {...base, ...o}}, w, 316); const s = plain(el.innerHTML), all = re => [...s.matchAll(re)].map(m => m.slice(1)); return {el, rects: all(/<rect x="([-\d.]+)" y="([\d.]+)" width="([-\d.]+)" height="([\d.]+)"/g).map(a => a.map(Number)), texts: all(/<text x="([-\d.]+)" y="([\d.]+)"[^>]*>([^<]*)/g), curves: all(/<path d="M([^"Z]*)" class="ln" stroke="([^"]*)"/g).map(([d, c]) => [d.split('L').map(q => q.split(',').map(Number)), c]),
  bars: all(/<path d="M([\d.]+),292V([\d.]+)h([\d.]+)V292Z" fill="([^"]*)"/g), dash: all(/<line x1="([\d.]+)"[^>]*stroke-dasharray/g).flat().map(Number), anchor: /text-anchor="end">entrée/.test(s), white: all(/<line x1="([\d.]+)"[^>]*stroke="#fff"/g).flat().map(Number)}; };
const d = draw({}); out.svg = {...d, el: 0}; out.small = [480, 320].map(w => draw({trapLong: 90000, trapShort: 110000}, w).texts.map(t => t[2]).filter(t => /iégés|^Ache|^Vend/.test(t))); out.none = draw({trapLong: 80000, trapShort: 130000}).rects.length; out.entries = [102000, 98000, 100100, 113500].map(entry => { const q = draw({entry}); return [q.dash.length, q.anchor]; });
out.ends = [[60000, 1], [140000, 1]].map(([price]) => draw({price}).white[0]); out.nothing = draw({map: {...M, usd: M.usd.map(() => 0)}}).bars.length;
const el = d.el, at = i => { el.onpointermove({clientX: 5 + 2 + i / 60 * 640, clientY: 9}); return [tips.pop(), el.g.children.map(k => [k.a.x1 ?? k.a.cx, k.a.cy])]; }; out.tip = [at(20), at(30), at(40), at(-9), at(99)]; el.onpointerleave(); out.off = [el.g.style.display, tips.pop()]; out.C = [V.C.dn, V.C.up];
console.log(JSON.stringify(out)); process.exit(0);
""")

    def test_verdict(self):
        r = self.r
        self.assertEqual(r["look"], [
            ["tdn", "dn|Acheteurs piégés", "Ils perdent, et ils sont plus nombreux que d'habitude : c'est là que leur sortie peut pousser le prix."],
            ["tdn", "dn|Acheteurs piégés", "Ils perdent, mais ils ne sont pas plus nombreux que d'habitude."],
            ["tdn", "dn|Acheteurs piégés", "Ils perdent, mais ils sont moins nombreux que d'habitude."],
            ["tup", "up|Vendeurs piégés", "Ils perdent, et ils sont plus nombreux que d'habitude : c'est là que leur sortie peut pousser le prix."],
            ["tmid", "|Personne n'est piégé", "Aucun des deux côtés ne perd nettement. Le plus proche : les acheteurs, sous 100 500 (+0,5 %)."],
            ["tdn", "dn|Acheteurs piégés", "Ils perdent. On ne sait pas encore s'ils sont plus nombreux que d'habitude."]])
        self.assertEqual(r["near"], ["les acheteurs, sous 100 500 (−1,5 %).", "les vendeurs, au-dessus de 104 000 (+1,7 %).", "les vendeurs, au-dessus de 104 000 (+1,0 %)."])
        self.assertEqual(r["bars"], ["27 %,73 %", "80 %,20 %"])

    def test_facts(self):
        r = self.r
        more = " Quand il est très haut, une baisse de 5 à 12 % fait fermer 2,8 % des positions en trois jours ; le reste du temps, presque aucune."
        self.assertEqual(r["rank"], [["+6,2 % exposés", "Plus que 80 % des 180 derniers jours." + more], ["+6,2 % normal", "Plus que 79 % des 180 derniers jours." + more], ["+6,2 % normal", "Plus que 21 % des 180 derniers jours." + more],
                                     ["+6,2 % peu exposés", "Plus que 20 % des 180 derniers jours." + more], ["+6,2 % peu exposés", "Plus que 0 % des 180 derniers jours." + more], ["+6,2 %", "Variation des positions ouvertes." + more]])
        self.assertEqual((r["noLever"], r["down"], r["noStudy"]), (False, "−3,1 %", "Plus que 84 % des 180 derniers jours."))
        self.assertEqual(r["since"], ["1 h", "2 h", "48 h", "2 jours", "3 jours", "4 jours"])
        self.assertEqual((r["sinceNone"], r["days"]), ([None, None], ["", "", ", 29 jours de relevés", ", 9 jours de relevés"]))
        say = ("Mesuré sur 31 cryptos depuis 2021 : dans ce cas, le prix a fait <b class=\"%s\">%s</b> en moyenne sur 7 jours, contre +0,2 %% d'habitude. Mais il n'a %s que %s fois sur 100 : un vent, pas un signal.")
        self.assertEqual(r["next"], [say % ("dn", "−0,9 %", "baissé", 55), say % ("up", "+2,2 %", "monté", 49), None, None, None])

    def test_forced_exits(self):
        r = self.r
        self.assertEqual(r["stop"], ["Acheteurs : déjà piégés (sous 100 500)|Vendeurs : piégés au-dessus de 104 000 (+4,0 %)", "Acheteurs : déjà piégés (sous 100 500)|Vendeurs : piégés au-dessus de 104 000 (+3,5 %)",
                                     "Acheteurs : piégés sous 100 500 (−3,4 %)|Vendeurs : déjà piégés (au-dessus de 104 000)", "Acheteurs : piégés sous 100 500 (−1,5 %)|Vendeurs : piégés au-dessus de 104 000 (+2,0 %)"])
        self.assertEqual(r["near5"], ["5,0 M$|10 M$", "9,9 M$|20 M$", "10 M$|20 M$", "123 M$|247 M$"])
        self.assertEqual(r["at"], "98 328 −6,9 % 92 208 −12,7 % 101 000 −4,4 %|déjà passé 111 792 +5,8 % déjà passé")
        self.assertEqual(r["gap"], ["Le prix est revenu à l'entrée moyenne : personne n'a d'avance."] * 2 + ["Le prix est 1,1 % au-dessus : les vendeurs du mois perdent en moyenne.", "Le prix est 1,1 % en dessous : les acheteurs du mois perdent en moyenne."])

    def test_drawing(self):
        """Tout suit le même axe des prix : zones, courbes, barres, trait du prix et repères."""
        r, s, (dn, up) = self.r, self.r["svg"], self.r["C"]
        x = lambda price: 2 + (price - 85_000) / 30_000 * 640
        near = lambda a, b, d=0.11: self.assertLessEqual(max(abs(p - q) for p, q in zip(a, b)), d, (a, b))
        near(s["rects"][0], [2, 4, x(100_500) - 2, 21])                                  # acheteurs piégés : de la gauche jusqu'à leur prix
        near(s["rects"][1], [2, 30, x(100_500) - 2, 262])
        near(s["rects"][2], [x(104_000), 4, 642 - x(104_000), 21])
        (buyers, c1), (sellers, c2) = s["curves"]
        self.assertEqual((c1, c2, len(buyers), len(sellers)), (dn, up, 61, 61))
        for i, v in enumerate(r["T"]["loss"]):
            near(buyers[i], [x(85_000 + 500 * i), 34 + (1 - v) * (177 - 34)])
            near(sellers[i], [x(85_000 + 500 * i), 34 + v * (177 - 34)])
        self.assertEqual((len(s["bars"]), [b[3] for b in s["bars"]]), (60, [dn] * 30 + [up] * 30))
        for i, b in enumerate(s["bars"]):
            near([float(v) for v in b[:3]], [x(85_000 + 500 * i), 292 - 85, 640 / 60 - 1.5], 0.21)
        self.assertEqual((r["nothing"], r["none"]), (0, 1))                               # aucune zone à l'écran : il ne reste que l'étiquette du prix
        near(s["white"], [x(100_000)])
        near(s["dash"], [x(102_000)])
        self.assertEqual(r["entries"], [[1, False], [1, True], [0, False], [1, True]])    # à gauche du prix, ou trop près du bord droit : écrit à gauche
        self.assertEqual(r["ends"], [2, 642])                                             # un prix hors du dessin reste contre le bord
        self.assertEqual(r["small"], [["Acheteurs", "Vendeurs"], []])                     # pas la place : un mot, ou rien
        ticks = [(float(a), t) for a, b, t in s["texts"] if float(b) == 310]
        self.assertGreaterEqual(len(ticks), 3)
        for a, t in ticks:
            near([a], [x(float(t.replace(" ", "")))])
            self.assertGreater(abs(a - x(100_000)), 40)                                   # jamais sous l'étiquette du prix
        self.assertIn([str(s["white"][0]).rstrip("0").rstrip("."), "308.5", "100 000"], s["texts"])

    def test_hover(self):
        r = self.r
        want = [("95 000 (−5,0 %) Vendeurs en perte 37 % Acheteurs en perte 63 % Acheteurs fermés de force ≈ 26,0 M$", 20), ("100 000 (0,0 %) Vendeurs en perte 66 % Acheteurs en perte 34 %", 30),
                ("105 000 (+5,0 %) Vendeurs en perte 94 % Acheteurs en perte 6 % Vendeurs fermés de force ≈ 26,0 M$", 40)]
        for (text, dots), (t, i) in zip(r["tip"], want):
            self.assertEqual(text, t)
            for (x, _), y in zip(dots, (None, self.r["svg"]["curves"][0][0][i], self.r["svg"]["curves"][1][0][i])):
                self.assertAlmostEqual(x, self.r["svg"]["curves"][0][0][i][0], places=6)
            self.assertEqual([d[1] for d in dots[1:]], [self.r["svg"]["curves"][k][0][i][1] for k in (0, 1)])
        self.assertTrue(r["tip"][3][0].startswith("85 000") and r["tip"][4][0].startswith("115 000"))
        self.assertEqual(r["off"], ["none", None])


class QuantFiguresTest(unittest.TestCase):
    """Les chiffres de la page Quant autour de « Qui est piégé ? » : pression, barres, entrée moyenne, place du prix parmi les options."""

    @classmethod
    def setUpClass(cls):
        r = random.Random(11)
        cls.spot, cls.perp = ([None if r.random() < 0.02 else round(r.gauss(0, 1e6), 2) for _ in range(900)] for _ in range(2))
        cls.r = node(PAGE + DATA + "const SPOT = " + json.dumps(cls.spot) + ", PERP = " + json.dumps(cls.perp) + ";\n" + r"""
const plain = h => String(h).replace(/[\u00a0\u202f]/g, ' '), hours = n => Array.from({length: n}, (_, i) => 1772000400 + i * 3600);
const ser = (n, o) => ({ready: true, times: hours(n), close: hours(n), oi: [], funding: [], spotOk: true, spotDeltaUsd: SPOT.slice(-n), deltaUsd: PERP.slice(-n), ...o}), press = d => { Q.set({q: null, ind: {'BTCUSDT|1h': d}}); const p = Q.press(); return p && {v: p.v, x: p.x, h: p.h, P: p.P.map(z => ({label: z.label, v: z.v, txt: plain(z.txt), help: plain(z.help)}))}; };
out.press = [900, 730, 160].map(n => press(ser(n))); out.neg = press(ser(900, {spotDeltaUsd: SPOT.map(v => (v == null ? null : -v))})); out.perp = press(ser(900, {spotOk: false})); out.short = press(ser(102)); out.still = press(ser(900, {deltaUsd: PERP.map(() => 0)})).P[1];
// ce qui est donné à dessiner
const slots = [], bars = [], slot0 = V.slot, bars0 = V.hbars; V.slot = o => { slots.push(o); return slot0(o); }; V.hbars = (a, o) => { bars.push(a.map(z => [z.label, z.v])); return bars0(a, o); };
see({}, 'trapCard'); out.bars = bars.splice(0)[0]; see({}, 'entryCard'); const e = slots.splice(0)[0]; out.entry = {x: e.x.length, now: Date.now() - e.x[3], y: e.series.map(s => s.y), up: [e.ranges[0].lo, e.ranges[0].hi], dn: [e.ranges[1].lo, e.ranges[1].hi], colors: e.ranges.map(z => z.color), C: [V.C.up, V.C.dn]};
see({hist: {t: [1, 2, 3], px: [null, 5, 7], e: [4, null, 6]}}, 'entryCard'); const g = slots.splice(0)[0]; out.gaps = [g.ranges[0].hi, g.ranges[1].lo]; out.soon = see({ready: false, why: 'il faut une semaine'}, 'entryCard');
const opt = (price, ks) => { Q.set({opts: null, gex: {brief: {price, sign: 1, strikes: ks.map(k => ({strike: k, net: 1e6})), callWall: null, putWall: null}}}); Q.optCard(); const s = slots.splice(0)[0]; return [s.y.length, s.vrefs[0].i]; };
const K = [92000, 94000, 95000, 100000, 101000, 108000]; out.at = [90000, 92000, 93000, 94000, 94250, 97500, 100000, 104500, 108000, 109000].map(p => opt(p, K)); out.far = opt(100000, [80000, 87000, 88000, 113000, 114000]);
""")

    def test_pressure_by_hand(self):
        """Achats nets de 4 heures, comparés à toutes les périodes de 4 heures du dernier mois : part de celles qui étaient plus calmes, avec le signe du moment."""
        def one(series, n):
            a = [v or 0 for v in series[-n:]][-724:]
            four = [sum(a[i - 3:i + 1]) for i in range(3, len(a))]
            strength = lambda v: math.copysign(sum(abs(x) < abs(v) for x in four) / len(four) * 100, v)
            return four[-1], strength(four[-1]), [strength(v) for v in four[-48:]]
        flip = lambda s: [None if v is None else -v for v in s]
        for got, spot, perp, n in [(g, self.spot, self.perp, n) for g, n in zip(self.r["press"], (900, 730, 160))] + [(self.r["neg"], flip(self.spot), self.perp, 900), (self.r["perp"], None, self.perp, 900)]:
            want = [one(s, n) for s in (spot, perp) if s]
            self.assertEqual([p["label"] for p in got["P"]], ["Comptant", "Perpétuels"][-len(want):])
            for p, (usd, force, _) in zip(got["P"], want):
                self.assertAlmostEqual(p["v"], force, places=9)
                self.assertEqual(p["txt"][0], "+" if usd > 0 else "−")
                self.assertEqual(p["help"], f"{p['label']} : {'achats' if usd > 0 else 'ventes'} nets plus forts que {abs(force):.0f} % des périodes de 4 heures du dernier mois.")
            self.assertAlmostEqual(got["v"], sum(w[1] for w in want) / len(want), places=9)
            self.assertEqual((len(got["x"]), len(got["h"])), (48, 48))
            for i, v in enumerate(got["h"]):
                self.assertAlmostEqual(v, sum(w[2][i] for w in want) / len(want), places=9)
        self.assertIsNone(self.r["short"])                                               # moins de cent périodes : rien à comparer, donc rien d'affiché
        self.assertEqual((self.r["still"]["v"], self.r["still"]["help"][:20]), (0, "Perpétuels : achats "))

    def test_losing_bars(self):
        self.assertEqual([(a, round(v, 9)) for a, v in self.r["bars"]], [("Vendeurs en perte", 27), ("Acheteurs en perte", 73)])

    def test_who_loses_against_the_average_entry(self):
        """Vert entre l'entrée moyenne et le prix quand il est au-dessus (les vendeurs perdent), rouge quand il est en dessous."""
        e = self.r["entry"]
        px, avg = [99000, 103000, 101000, 100000], [100000, 101000, 102000, 102000]
        self.assertEqual((e["x"], e["y"], e["colors"]), (4, [px, avg], e["C"]))
        self.assertLess(e["now"], 60_000)                                                # le dernier point est le prix de maintenant
        self.assertEqual(e["up"], [avg, [max(a, b) for a, b in zip(px, avg)]])
        self.assertEqual(e["dn"], [[min(a, b) for a, b in zip(px, avg)], avg])
        self.assertEqual(self.r["gaps"], [[None, None, 7, 102000], [None, None, 6, 100000]])
        self.assertIn("il faut une semaine", self.r["soon"])

    def test_place_of_the_price_between_the_options(self):
        """Le trait du prix tombe entre les deux barres qui l'entourent, au prorata ; seules celles à moins de 13 % sont dessinées."""
        self.assertEqual(self.r["at"], [[5, 0.5], [5, 0.5], [5, 1], [5, 1.5], [5, 1.75], [6, 3], [6, 3.5], [6, 5], [5, 4.5], [4, None]])
        self.assertEqual(self.r["far"], [3, 1.5 + 12 / 25])


class BookShareTest(unittest.TestCase):
    """La part des acheteurs dans le carnet est le même chiffre partout dans la page Quant (jauge « Pression du marché » et carte « Carnet d'ordres »)."""

    def test_one_figure_for_the_book(self):
        r = node(PAGE + DATA + r"""
const n = 800, wave = k => Array.from({length: n}, (_, i) => Math.sin(i * k) * 1e6), T0 = 1772000400, ser = {ready: true, times: Array.from({length: n}, (_, i) => T0 + i * 3600), close: wave(0.01), deltaUsd: wave(0.7), spotOk: true, spotDeltaUsd: wave(1.3), oi: [], funding: []};
const book = (bid, ask, obi) => ({depth: {'0.001': {bid: bid / 5, ask: ask / 9}, '0.005': {bid, ask}, '0.01': {bid: bid * 3, ask: ask * 2}}, obi: {'0.005': obi}});      // obi : l'ancienne part pondérée, d'un autre avis
const say = b => { Q.set({q: {symbol: 'BTCUSDT', _sym: 'BTCUSDT', book: b}, ind: {'BTCUSDT|1h': ser}}); const P = Q.press().P.find(p => p.label === 'Carnet'); return {gauge: P ? P.txt.replace(/[\u00a0\u202f]/g, ' ') : null, v: P ? P.v : null, press: words(Q.pressCard()), card: words(Q.bookCard())}; };
out.buy = say(book(64e6, 36e6, -0.5)); out.sell = say(book(30e6, 70e6, 0.6)); out.even = say(book(51e6, 49e6, 0.9)); out.none = say(book(0, 0, 0.4));
""")
        self.assertEqual((r["buy"]["gauge"], round(r["buy"]["v"])), ("64 % achat", 70))
        self.assertIn("64 % achat", r["buy"]["press"])
        self.assertIn("64 % des ordres proches sont des achats : le prix a du soutien.", r["buy"]["card"])
        self.assertEqual((r["sell"]["gauge"], round(r["sell"]["v"])), ("30 % achat", -100))
        self.assertIn("70 % des ordres proches sont des ventes : le prix a de la résistance.", r["sell"]["card"])
        self.assertEqual(r["even"]["gauge"], "51 % achat")
        self.assertIn("autant d'achats que de ventes en attente", r["even"]["card"])
        self.assertIsNone(r["none"]["gauge"])                                           # carnet vide : pas de part inventée


if __name__ == "__main__":
    unittest.main()
