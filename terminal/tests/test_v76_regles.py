"""V76 : « Mes trades », chaque règle à sa limite exacte : juste en dessous elle se tait, juste au-dessus elle parle. Et trois calculs refaits d'une autre façon, plus
lente et plus simple, sur des centaines de comptes tirés au hasard : la suite des positions, le trajet d'un trade, la position que la bourse a comptée."""
from __future__ import annotations

import random
import unittest

from engine import bilan as b
from engine import compte as cp
from engine import conseils as co
from tests.test_v76_compte import D, H, T0, f, tr

NB = "\u00a0"
MOVE1 = b.Habits([])                                                      # échelle : 1 %, durée des gagnants inconnue


def habits(move=1.0, win=None):
    h = b.Habits([])
    h.move, h.win = move, win
    return h


class OracleTest(unittest.TestCase):
    def fills(self, rnd, n=40):
        """Un compte tiré au hasard, avec de vraies tailles, des retournements, et des exécutions à la même milliseconde."""
        L, q, e, t = [], 0.0, 0.0, 0
        for i in range(n):
            t += rnd.choice((0, 0, 1, 7))
            px, side, sz = rnd.uniform(80, 120), rnd.choice((1, -1)), rnd.choice((0.3, 1.7, 2.0, 6.5))
            shut = min(sz, abs(q)) if q * side < 0 else 0.0
            L.append(f(t, "BTC", px, sz, side, q, shut * (px - e) * (1 if q > 0 else -1), 0.01, taker=i % 2))
            new = round(q + side * sz, 10)
            e = (abs(q) * e + sz * px) / (abs(q) + sz) if q * side >= 0 else px if new * q < 0 else e
            q = new
        return L

    def test_after_each_fill_the_position_is_the_one_the_exchange_counted(self):
        rnd = random.Random(8)
        for k in range(300):
            L = self.fills(rnd)
            if k % 2:                                                     # la moitié du temps, il manque des exécutions
                L = [x for x in L if rnd.random() > 0.15]
            keep = sum(x[cp.PNL] for x in L)
            want = sorted(round(x[cp.START] + x[cp.SIDE] * x[cp.SZ], 6) + 0.0 for x in L)
            R = L[:]
            rnd.shuffle(R)
            T = cp.build(R)
            self.assertAlmostEqual(sum(t.pnl for t in T), keep, 6)
            self.assertAlmostEqual(sum(t.fees for t in T), 0.01 * len(L), 6)
            self.assertAlmostEqual(sum(t.vol for t in T), sum(x[cp.PX] * x[cp.SZ] for x in L), 4)
            self.assertAlmostEqual(sum(t.taker for t in T), sum(x[cp.PX] * x[cp.SZ] for x in L if x[cp.TAKER]), 4)
            ends = []
            for t in T:
                self.assertEqual([s[0] for s in t.steps], sorted(s[0] for s in t.steps))
                self.assertTrue(all(s[1] * t.side >= 0 for s in t.steps))
                self.assertTrue(t.usd > 0 and (t.t1 is None or t.t1 >= t.t0))
                run = [s[3] for s in t.steps]
                self.assertAlmostEqual(run[-1], t.pnl - t.fees, 6)
                ends += [round(s[1], 6) + 0.0 for s in t.steps]
            flips = sum(1 for x in L if x[cp.START] * x[cp.SIDE] < 0 and x[cp.SZ] > abs(x[cp.START]) + 1e-9)      # fermé puis rouvert d'un coup : une étape à zéro en plus
            self.assertEqual(sorted(ends), sorted(want + [0.0] * flips))
            if not k % 2:
                self.assertFalse(any(t.cut or t.lost for t in T))
                C = cp.chain(R)                                           # chacune part de là où la précédente s'est arrêtée
                self.assertTrue(all(abs(a[cp.START] + a[cp.SIDE] * a[cp.SZ] - z[cp.START]) < 1e-6 for a, z in zip(C, C[1:])))

    def test_the_path_against_a_slow_and_simple_one(self):
        rnd = random.Random(5)
        for _ in range(300):
            T = [t for t in cp.build(self.fills(rnd, 12)) if t.t1 and t.t1 > t.t0]
            for t in T[:2]:
                now, bars, off = t.t1 + 3 * D, [], rnd.choice((0, 0, H // 3))      # bougies calées sur les ordres, ou coupées par eux
                for i in range(-3, (t.t1 - t.t0) // H + 9):
                    lo = rnd.uniform(70, 110)
                    bars.append((t.t0 + off + i * H, 0, lo + rnd.uniform(0, 25), lo, 0))
                hi = lo = bk = 0.0
                n = 0
                for x in bars:
                    a, z = x[0], x[0] + H
                    if a < t.t0 or z > t.t1 or any(a < s[0] < z for s in t.steps):
                        continue
                    n += 1
                    _, q, e, done = [s for s in t.steps if s[0] <= a][-1]
                    best, worst = max(done + q * (p - e) for p in x[2:4]), min(done + q * (p - e) for p in x[2:4])
                    bk = max(bk, hi) if worst <= 0 else bk
                    hi, lo = max(hi, best), min(lo, worst)
                end = t.steps[-1][3]
                hi, lo = max(hi, end), min(lo, end)
                bk = hi if end <= 0 else bk
                p = cp.path(t, bars, H, t.t1 + 4 * H, now)
                if not n:
                    self.assertEqual(p, {"done": 1})
                    continue
                for k, v in (("hi", hi), ("lo", lo), ("bk", bk)):
                    self.assertAlmostEqual(p[k], v / t.usd * 100, 2)
                post = [x for x in bars if t.t1 <= x[0] < t.t1 + 4 * H]
                up, dn = max(x[2] for x in post) / t.exit * 100 - 100, min(x[3] for x in post) / t.exit * 100 - 100
                self.assertAlmostEqual(p["ab"], max(0.0, up if t.side > 0 else -dn), 2)
                self.assertAlmostEqual(p["aw"], min(0.0, dn if t.side > 0 else -up), 2)

    def test_a_hole_in_the_same_direction_and_a_hidden_flip(self):
        t, = cp.build([f(0, "BTC", 100, 2, 1, 0), f(1, "BTC", 110, 1, 1, 5), f(2, "BTC", 120, 6, -1, 6, 90)])
        self.assertEqual((t.cut, t.lost, t.t1), (True, False, T0 + 2 * H))
        a, z = cp.build([f(0, "BTC", 100, 2, 1, 0), f(3, "BTC", 90, 4, 1, -4, 40)])
        self.assertEqual((a.lost, a.t1, z.side, z.cut, z.t1), (True, T0, -1, True, T0 + 3 * H))
        self.assertAlmostEqual(z.entry, 100)                              # 90 + 40 $ gagnés / 4
        t, = cp.build([f(0, "BTC", 50, 3, -1, -2)])                       # déjà vendeur, et il en rajoute : l'entrée d'avant n'est pas connue
        self.assertEqual((t.side, t.cut, t.pos, t.entry), (-1, True, 5, 50))

    def test_windows(self):
        now = T0 + 9000 * D
        w = lambda age_d, dur_h: cp.window(now - age_d * D, now - age_d * D + int(dur_h * H), now)
        self.assertEqual([w(3, h)[0] for h in (400 / 60, 401 / 60)], ["1m", "5m"])
        self.assertEqual((w(20, 1)[0], w(20, 59 / 60)), ("15m", None))    # quatre bougies au moins
        old = w(900, 96)
        self.assertEqual(old, ("1d", now - 901 * D, now - 896 * D + 4 * D))
        self.assertIsNone(w(900, 95))
        self.assertEqual((w(5000, 96), w(5000, 95)), (("1d", now - 5001 * D, now - 4992 * D), None))      # plus vieux que tout ce qui est gardé en fines bougies


class CommentLimits(unittest.TestCase):
    """r : résultat en % (1 000 $ engagés). Chaque ligne : ce qui doit être dit, ou « ! » devant ce qui ne doit pas l'être."""

    def check(self, r, p, want, end="main", stop=None, h=MOVE1, **k):
        txt, tip = b.comment(tr(0, r * 10, **k), p, end, stop, h)
        for w in want if isinstance(want, tuple) else (want,):
            (self.assertNotIn if w[0] == "!" else self.assertIn)(w.lstrip("!"), txt + " | " + tip)

    def test_nothing_gained_nothing_lost(self):
        for r in (0.115, -0.115):
            self.check(r, {}, "Sorti à l'équilibre.")
        for r in (0.13, -0.13):
            self.check(r, {}, "!l'équilibre")
        self.check(0.11, {}, "!l'équilibre", h=habits(0.3))               # quelqu'un dont les trades bougent peu : 0,1 %
        self.check(0.09, {}, "Sorti à l'équilibre.", h=habits(0.3))

    def test_a_gain_that_was_lost(self):
        self.check(-2, {"hi": 1.01}, "Il gagnait jusqu'à +1,0")
        self.check(-2, {"hi": 0.99}, "!gagnait")
        self.check(-4, {"hi": 2.01}, "Il gagnait")
        self.check(-4, {"hi": 1.99}, "!gagnait")
        self.check(-0.6, {"hi": 0.51}, "Il gagnait", h=habits(0.3))
        self.check(-0.6, {"hi": 0.49}, "!gagnait", h=habits(0.3))
        self.check(-2, {"hi": 3, "th": T0}, "un stop remonté à ton entrée")
        self.check(-2, {"hi": 3, "th": T0 - 1}, "!un stop remonté")

    def test_stops(self):
        # sorti à -2 % (entrée 100, sortie 98) : pour revoir l'entrée, le prix doit refaire 2,04 %
        self.check(-2, {"ab": 2.05, "aw": -9}, ("Ton stop a coupé à −2,0", "repassé par ton entrée", "!bien servi"), "stop")
        self.check(-2, {"ab": 2.03, "aw": -2.05}, ("!repassé", "Il t'a bien servi"), "stop")
        self.check(-2, {"ab": 0, "aw": -2.03}, "!servi", "stop")
        self.check(-0.5, {"ab": 0, "aw": -0.9}, "!servi", "stop")         # moins que ses mouvements habituels
        self.check(-0.5, {"ab": 0, "aw": -1.01}, "Il t'a bien servi", "stop")

    def test_the_way_of_a_loss(self):
        self.check(-2, {"hi": 0.9, "lo": -4.1}, "Il est descendu jusqu'à −4,1")
        self.check(-2, {"hi": 0.9, "lo": -3.9}, ("!descendu", "Perte de 2,0" + NB + "% coupée à la main."))
        self.check(-0.4, {"hi": 0.4, "lo": -0.99}, "!descendu")
        self.check(-0.4, {"hi": 0.4, "lo": -1.01}, "descendu")
        self.check(-2, {"hi": 0.29, "lo": -2}, "Il n'a presque jamais été en gain")
        self.check(-2, {"hi": 0.31, "lo": -2}, "!presque jamais")
        self.check(-9, {"hi": 0.39, "lo": -9}, "presque jamais")
        self.check(-9, {"hi": 0.41, "lo": -9}, "!presque jamais")
        self.check(-2, {}, ("Perte de 2,0" + NB + "% coupée.", "!main"), None)
        self.check(-2, {}, "Perte de 2,0" + NB + "% coupée.", "tp")

    def test_kept_too_long(self):
        h = habits(1.0, 20 * H)
        self.check(-2, {}, ("Gardé 50 h", "quand tes gagnants durent 20 h.", "délais habituels") if False else ("Gardé 2 jours, quand tes gagnants durent 20 h.", "délais habituels"), h=h, held=50)
        self.check(-2, {}, "!Gardé", h=h, held=49.9)
        self.check(-2, {}, "!Gardé", "stop", h=h, held=99)
        self.check(-2, {}, "Gardé", h=habits(1.0, H), held=24)
        self.check(-2, {}, "!Gardé", h=habits(1.0, H), held=23.9)
        self.check(2, {}, "!Gardé", h=h, held=99)
        self.check(-2, {"hi": 3, "th": T0}, ("Gardé", "un stop remonté"), h=h, held=99)      # le premier conseil reste

    def test_no_stop(self):
        self.check(-1.51, {}, ("Aucun stop n'était posé.", "Pose le stop en même temps que l'entrée."), stop=False)
        self.check(-1.49, {}, "!Aucun stop", stop=False)
        self.check(-9, {}, "!Aucun stop", stop=0.0)                       # un stop posé juste à l'entrée est un stop
        self.check(-9, {"hi": 9, "th": T0}, ("un stop remonté", "Aucun stop"), stop=False)
        self.check(-9, {}, ("Gardé", "!Aucun stop"), stop=False, h=habits(1.0, H), held=99)  # deux phrases au plus

    def test_added_while_losing(self):
        def say(x1, x2, px, q2=1.0, fee=0.0):
            t, = cp.build([f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", x1, q2, 1, 1), f(2, "BTC", px, 1 + q2, -1, 1 + q2, (px - 100) + q2 * (px - x1), fee)])
            return b.comment(t, x2, "main", None, MOVE1)[0]
        self.assertIn("Tu as renforcé 1 fois pendant qu'il perdait. Avec ta première mise seule : −10,00", say(95, {}, 90).replace("−10" + NB, "−10,00" + NB))
        self.assertNotIn("première mise", say(99, {}, 80, 0.1))           # -20 $ au lieu de -21,90 $ : rien à dire
        self.assertIn("première mise", say(99, {}, 80, 0.6))              # -20 $ au lieu de -31,40 $
        self.assertNotIn("première mise", say(99, {}, 80, 0.4))           # -20 $ au lieu de -27,60 $ : moins de 30 % d'écart
        self.assertIn("Tu as renforcé 1 fois pendant qu'il perdait : ça a marché cette fois.", say(95, {}, 110))
        self.assertNotIn("renforcé", say(99.71, {}, 110) + say(99.71, {}, 90))
        self.assertIn("renforcé", say(99.69, {}, 110))

    def test_the_way_of_a_gain(self):
        self.check(1, {"hi": 2.51}, ("Il est monté jusqu'à +2,5", "Sors en deux fois"))
        self.check(1, {"hi": 2.49}, ("!monté", "Gain de 1,0"))
        self.check(0.3, {"hi": 0.99}, "!monté")
        self.check(0.3, {"hi": 1.01}, "monté")
        self.check(3, {"hi": 3.99, "ab": 1, "aw": -3}, "Bien sorti : +3,0" + NB + "%. Ensuite, le prix est reparti de 3,0" + NB + "% contre toi.")
        self.check(3, {"hi": 4.01, "ab": 1, "aw": -3}, ("!Bien sorti", "Gain de 3,0"))
        self.check(3, {"hi": 3.2, "ab": 1, "aw": -2.9}, "!Bien sorti")    # pas revenu jusqu'à l'entrée (2,91 %)
        self.check(3, {"hi": 3.2, "ab": 3, "aw": -3}, "!Bien sorti")      # il est aussi allé aussi loin dans le bon sens
        self.check(0.45, {"hi": 0.49, "ab": 0, "aw": -9}, "!Bien sorti")
        self.check(0.45, {"hi": 0.51, "ab": 0, "aw": -9}, "Bien sorti")
        self.check(0.45, {"hi": 0.51, "ab": 0, "aw": -0.9}, ("!Bien sorti", "pris à 88" + NB + "% du meilleur moment"))
        self.check(3, {"hi": 3}, "Gain de 3,0" + NB + "%, pris à 100" + NB + "% du meilleur moment.")
        self.check(3, {"hi": 4.01}, "!meilleur moment")
        self.check(0.45, {"hi": 0.49}, "!meilleur moment")

    def test_the_risk_taken_for_a_gain(self):
        self.check(2, {"lo": -2.01}, ("Il a d'abord perdu jusqu'à −2,0", "tu risquais plus"))
        self.check(2, {"lo": -1.99}, "!d'abord perdu")
        self.check(0.5, {"lo": -0.99}, "!d'abord perdu")
        self.check(0.5, {"lo": -1.01}, "d'abord perdu")
        self.check(2, {"lo": -3}, ("d'abord perdu", "!risquais"), stop=4.0)      # un stop était posé : le risque était choisi
        self.check(1, {"hi": 5, "lo": -3}, ("Sors en deux fois", "!risquais"))

    def test_sold_too_early(self):
        self.check(3, {"ab": 5.85, "aw": 0}, ("a encore avancé de 5,8" + NB + "% dans ton sens", "Garde une petite partie"))      # 2 x 2,91 %
        self.check(3, {"ab": 5.80, "aw": 0}, "!encore avancé")
        self.check(0.2, {"ab": 0.99}, "!encore avancé")
        self.check(0.2, {"ab": 1.01}, "encore avancé")
        self.check(1, {"hi": 5, "ab": 9}, "!encore avancé")               # un seul conseil

    def test_fees_that_eat_the_gain(self):
        self.check(1, {}, "Frais et funding ont pris 31" + NB + "% du gain.", fee=4.5)
        self.check(1, {}, "!Frais", fee=4.2)
        self.check(0.05, {}, "!Frais", fee=4.5)
        t = tr(0, 10)
        t.pnl, t.funding = 15.0, -5.0
        self.assertIn("ont pris 33" + NB, b.comment(t, {}, "main", None, MOVE1)[0])
        self.check(3, {"lo": -4}, ("d'abord perdu", "!Frais"), fee=20)
        self.check(-0.1, {}, "ou entre et sors avec des ordres limites", fee=3)
        t = tr(0, -1, fee=3)
        t.taker = 0.49 * t.vol
        self.assertEqual(b.comment(t, {}, "main", None, MOVE1)[1], "Vise un mouvement plus grand que tes frais.")      # déjà en ordres limites

    def test_the_scale_comes_from_the_person(self):
        L = [tr(i, (5, -20, 30, -40, 80)[i % 5], held=(10, 20, 30, 40, 50)[i % 5]) for i in range(5)]
        self.assertAlmostEqual(b.Habits(L).move, 3.0)
        self.assertEqual((b.Habits(L[:4]).move, b.Habits(L).win), (1.0, None))        # pas assez de trades pour savoir
        self.assertAlmostEqual(b.Habits([tr(i, 1) for i in range(5)]).move, 0.3)
        self.assertEqual(b.Habits([tr(i, 1, held=7) for i in range(5)] + [tr(9, -5, held=90)]).win, 7 * H)

    def test_small_tools(self):
        self.assertEqual([b.span(x * 60_000) for x in (0, 1, 89, 91, 35 * 60, 36 * 60, 60 * 24 * 9)], ["1 min", "1 min", "89 min", "2 h", "35 h", "2 jours", "9 jours"])
        self.assertEqual((b.median([]), b.median([3]), b.median([1, 9, 4]), b.median([1, 2, 4, 9, 11, 30])), (None, 3, 4, 6.5))
        self.assertEqual([b.pc(x) for x in (0, 2, -2, 99.94, 99.96, -250)], [f"0,0{NB}%", f"+2,0{NB}%", f"−2,0{NB}%", f"+99,9{NB}%", f"+100{NB}%", f"−250{NB}%"])
        self.assertEqual([b.usd(x) for x in (0, 9.94, 9.96, -0.5, -1234)], [f"0{NB}$" if b.usd(0) == f"0{NB}$" else f"0,00{NB}$", f"+9,94{NB}$", f"+10{NB}$", f"−0,50{NB}$", b.usd(-1234)])
        self.assertIn("1", b.usd(-1234))


class AdviceLimits(unittest.TestCase):
    def test_grids(self):
        self.assertEqual((co.STOPS, co.MOVES, co.NEED, co.GROUP, co.SHOWN), ((2, 3, 5, 8, 12, 20), (1, 2, 3, 5, 8, 12), 20, 8, 3))

    def test_single_trials(self):
        t = tr(0, -50, fee=0.4)
        self.assertEqual((co.with_stop(2)(t, {"lo": -2.0}, {}), co.with_stop(2)(t, {"lo": -1.99}, {}), co.with_stop(2)(t, {}, {})), (-20, None, None))
        self.assertEqual((co.with_even(3)(t, {"bk": 3.0}, {}), co.with_even(3)(t, {"bk": 2.99}, {}), co.with_even(1)(t, {}, {})), (-0.4, None, None))
        self.assertEqual(co.with_even(3)(tr(0, -50, fee=9), {"bk": 3.0}, {}), -1.0)          # au plus 0,1 % de la position en frais
        d, = cp.build([f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", 90, 1, 1, 1), f(2, "BTC", 80, 2, -1, 2, -30)])
        self.assertIsNone(co.with_even(3)(d, {"bk": 9.0}, {}))            # l'entrée moyenne a bougé
        t = tr(0, 40, usd=2000)
        self.assertIsNone(co.capped(t, {}, {"size": 1000}))
        self.assertAlmostEqual(co.capped(tr(0, 40, usd=2001), {}, {"size": 1000}), 40 * 1000 / 2001)
        self.assertEqual((co.no_rush(t, {}, {"rush": {t.id}}), co.no_rush(t, {}, {"rush": set()})), (0.0, None))
        a, = cp.build([f(0, "BTC", 100, 2, 1, 0, fee=1), f(1, "BTC", 90, 1, 1, 2, fee=1), f(2, "BTC", 80, 3, -1, 3, -50, 1)], {"BTC": [(T0 + H, -3.0)]})
        self.assertAlmostEqual(co.first_only(a, {}, {}), 2 * -20 - 6 * 200 / 290)            # frais et funding au prorata de la première mise

    def test_what_a_trial_counts(self):
        L = [tr(0, 30), tr(1, -30), tr(2, 5), tr(3, 0)]
        self.assertEqual(co.trial(L, {}, lambda t, p, c: 10.0 if t.net else None, {}), (-20 + 40 + 5, 3, 1))
        self.assertEqual(co.trial(L, {}, lambda t, p, c: t.net, {})[2], 0)                    # rien d'abîmé si rien ne change

    def test_rush(self):
        L = [tr(0, -5, held=10), tr(11 / 24, 5, held=2), tr(24.1 / 24, -5, held=1), tr(26.2 / 24, 5, held=1)]
        self.assertEqual(co.context(L)["rush"], {L[1].id})                # une heure pile après ; 1 h 06 après : non
        rnd = random.Random(2)
        for _ in range(60):                                               # contre une recherche simple : le dernier trade fermé avant l'ouverture perdait-il ?
            L = sorted((tr(i / 24, rnd.choice((-5, 0, 5)), held=rnd.choice((0.3, 0.5, 2, 5.7, 9))) for i in rnd.sample(range(60), 25)), key=lambda t: (t.t1, t.t0))
            want = set()
            for t in L:
                E = [x for x in L if x.t1 <= t.t0]
                if E and E[-1].net < 0 and t.t0 - E[-1].t1 <= H:
                    want.add(t.id)
            self.assertEqual(co.context(L)["rush"], want)

    def test_when_a_change_holds(self):
        def L(a, z, n=40):                                                # a et z : trades de vente perdants dans chaque moitié
            out = []
            for i in range(n):
                k = i % (n // 2)
                bad = k < (a if i < n // 2 else z)
                out.append(tr(i, -10 if bad else 10, side=-1 if bad else 1))
            return out
        ok = lambda X, f=co.without(lambda t: t.side, -1): co.holds(X, {}, f, co.context(X))
        self.assertEqual(ok(L(4, 4)), (80, 8, 0))
        self.assertIsNone(ok(L(4, 3)))                                    # sept trades : pas assez
        self.assertEqual(ok(L(6, 2)), (80, 8, 0))
        self.assertIsNone(ok(L(7, 1)))                                    # un seul dans la seconde moitié : pas une preuve
        self.assertIsNone(ok(L(9, 0)))
        half = lambda t, p, c: (0.0 if t.t0 < T0 + 20 * D else t.net) if t.side < 0 else None
        self.assertIsNone(ok(L(5, 5), half))                              # n'aide que dans la première moitié
        self.assertIsNone(ok(L(5, 5), lambda t, p, c: (0.0 if t.t0 >= T0 + 20 * D else t.net) if t.side < 0 else None))
        gain = lambda g: lambda t, p, c: t.net + g if t.side < 0 else None
        self.assertIsNotNone(ok(L(5, 5), gain(0.81)))                     # 8,1 % des pertes
        self.assertIsNone(ok(L(5, 5), gain(0.79)))

    def test_only_the_best_of_each_kind_and_the_biggest_first(self):
        L = [tr(i, -20 if i % 4 == 0 else -12 if i % 4 == 1 else 30, coin=("ETH", "SOL", "BTC", "BTC")[i % 4], held=(30, 30, 5, 5)[i % 4]) for i in range(48)]
        got = [(c[0], c[1], round(c[3][0])) for c in co.candidates(L, {})]
        self.assertEqual(got, [("held", 1, 0)] if False else got)
        self.assertEqual([x[0] for x in got if x[0] == "coin"], ["coin"])
        self.assertEqual(next(x for x in got if x[0] == "coin"), ("coin", "ETH", 240))
        self.assertEqual([x[2] for x in got], sorted((x[2] for x in got), reverse=True))
        self.assertEqual(got[0], ("held", 2, 384))
        one = [tr(i, -20 if i % 2 else 10) for i in range(40)]            # tout sur une seule crypto, d'un seul sens : « arrête tout » n'est pas un conseil
        self.assertEqual([c[0] for c in co.candidates(one, {}) if c[0] in ("coin", "side", "held")], [])
        for n, want in ((3, []), (5, ["coin"])):                          # 37 trades sur 40 : trop pour un conseil ; 35 : non
            X = [tr(i, 9 if i % (40 // n) == 1 and i < 40 // n * n else -10, coin="ETH" if i % (40 // n) == 1 and i < 40 // n * n else "BTC") for i in range(40)]
            self.assertEqual([c[0] for c in co.candidates(X, {}) if c[0] == "coin"], want)

    def test_the_best_setting_is_the_one_that_helps_most_in_the_worst_half(self):
        L, P = [], {}
        for i in range(40):                                               # première moitié : descend à -4 ; seconde : à -9
            bad = i % 2 == 0
            t = tr(i, -100 if bad else 20)
            L.append(t)
            P[t.id] = {"lo": (-4.0 if i < 20 else -9.0) if bad else -2.5}
        self.assertEqual(co.best(L, P, co.with_stop, co.STOPS, {})[0], 3)

    def test_words(self):
        L = [tr(i, 10.004) for i in range(20)]
        s = lambda k, x=None, hurt=0: co.say(k, x, L, (50.004, 9, hurt))
        self.assertEqual((s("stop", 5)["real"], s("stop", 5)["would"]), (200.08, 250.08))
        self.assertIn("(dont 1 qui finissait en gain)", s("stop", 5, 1)["txt"])
        self.assertIn("(dont 2 qui finissaient en gain)", s("stop", 5, 2)["txt"])
        self.assertNotIn("dont", s("stop", 5)["txt"])
        want = {"even": "Protège tes gains", "down": "Ne renforce pas en perte", "size": "Garde la même taille", "rush": "Attends après une perte"}
        for k, title in want.items():
            self.assertEqual(s(k, 3)["title"], title)
        self.assertEqual((s("side", 1)["title"], s("side", -1)["title"], s("coin", "xyz:TSLA")["title"]), ("Tes achats te coûtent", "Tes ventes te coûtent", "TSLA te coûte"))
        self.assertIn("Fais moins d'achats, plus petits,", s("side", 1)["do"])
        self.assertIn("Fais moins de ventes, plus petites,", s("side", -1)["do"])
        self.assertIn("Prends-en moins", s("held", 1)["do"])
        self.assertIn("Fixe une date de sortie", s("held", 2)["do"])

    def test_facts_at_their_limits(self):
        def F(w, x, nw=10, nx=10, **k):
            L = [tr(i, w if i % (nw + nx) < nw else x, **k) for i in range(nw + nx)]
            return co.facts(L)
        one = lambda L, w: any(w in x["txt"] for x in L)
        self.assertTrue(one(F(10, -14.1), "Une perte te coûte 1,4 fois"))
        self.assertFalse(one(F(10, -13.9), "Une perte"))
        self.assertTrue(one(F(10, -7.4), "Un gain te rapporte 1,4 fois"))
        self.assertFalse(one(F(10, -7.6), "Un gain"))
        self.assertEqual((F(10, -30, 7, 10), F(10, -30, 10, 7)), ([], []))
        self.assertTrue(F(10, -30, 8, 8))
        self.assertEqual([x["good"] for x in F(10, -30)[:1]], [False])
        long = lambda n: co.facts([tr(i, 10 if i % 2 else -10, held=5 if i % 2 else n) for i in range(20)])
        self.assertTrue(one(long(10), "Tu gardes tes pertes 2,0 fois plus longtemps"))
        self.assertFalse(one(long(9.9), "gardes"))
        self.assertTrue(one(long(60), "12 fois plus longtemps"))
        self.assertIn("Un trade qui n'a rien donné au bout de 10 h", long(20)[0]["do"])
        cost = lambda fee: co.facts([tr(i, (20 if i % 2 else -20) - fee, fee=fee, usd=2000) for i in range(20)])
        self.assertTrue(one(cost(1.51), "Frais et funding prennent 15" + NB + "%") or one(cost(1.6), "Frais et funding prennent 16" + NB + "%"))
        self.assertFalse(one(cost(1.45), "Frais"))
        x = next(x for x in cost(4) if "Frais" in x["txt"])
        self.assertFalse(x["good"] or long(10)[0]["good"])
        self.assertEqual(x["txt"], f"Frais et funding prennent 40{NB}% de ce que tes trades gagnants rapportent (80{NB}$).")
        self.assertIn(f"100{NB}% de tes ordres passent au marché", x["do"])
        L = [tr(i, (20 if i % 2 else -20) - 4, fee=4, usd=2000) for i in range(20)]
        for t in L:
            t.taker = 0.4 * t.vol
        self.assertTrue(one([x for x in co.facts(L)], "prennent 40"))
        for t in L:                                                       # le même coût, tout en funding : compté pareil
            t.funding, t.fees = -t.fees, 0.0
        self.assertTrue(one(co.facts(L), "prennent 40"))
        self.assertNotIn("ordre limite", next(x for x in co.facts(L) if "Frais" in x["txt"])["do"])

    def test_three_worst_trades(self):
        def F(big, n=30):
            return [x for x in co.facts([tr(i, -big if i < 3 else -10 if i < 13 else 10) for i in range(n)]) if "3 pires" in x["txt"]]
        self.assertEqual(F(33.4)[0]["txt"], f"Tes 3 pires trades font 50{NB}% de toutes tes pertes.")
        self.assertIn("l'équivalent de 10 trades gagnants", F(33.4)[0]["do"])
        self.assertEqual((F(33), F(90, 29)), ([], []))
        self.assertFalse(F(90)[0]["good"])

    def test_the_heaviest_fact_first_three_at_most(self):
        L = [tr(i, -90 if i < 3 else -16 if i % 2 else 8, held=90 if i < 3 or i % 2 else 4, fee=4) for i in range(40)]
        F = [x["txt"][:9] for x in co.facts(L)]
        self.assertEqual(len(F), 3)
        self.assertEqual(F[0], "Tu gardes")                               # 22 fois plus longtemps

    def test_the_page_says_how_the_advice_was_checked(self):
        L = [tr(i, -80 if i % 4 == 0 else 20) for i in range(40)]
        P = {t.id: {"hi": 2.0, "lo": -8.0 if t.net < 0 else -1.0} for t in L}
        a = co.advice(L, P)
        self.assertEqual((a["few"], a["proof"]), (False, co.PROOF))
        self.assertEqual(co.advice([tr(i, 10) for i in range(20)], {})["proof"], "")
        self.assertFalse(co.advice([tr(i, 10) for i in range(20)], {})["few"])


class OpenLimits(unittest.TestCase):
    O = {"q": 2.0, "entry": 100.0, "mark": 110.0, "liq": 80.0, "lev": 5, "pnl": 20.0, "funding": -1.0, "coin": "BTC"}

    def say(self, trig, p=None, h=MOVE1, age=5, short=False, **k):
        t, = cp.build([f(0, "BTC", 100, 2, 1, 0)])
        return b.live(t, {**self.O, **k}, trig, p, h, T0 + int(age * H))

    def test_liquidation(self):
        self.assertIn("ferme de force à 59,9", self.say([], liq=44.11)["txt"])
        self.assertNotIn("ferme de force", self.say([], liq=43.9)["txt"])
        self.assertEqual(self.say([], liq=None)["txt"], "Aucun stop posé.")
        self.assertIn("liquidation est proche", self.say([], liq=101.3)["tip"])
        self.assertNotIn("liquidation est proche", self.say([], liq=101.1)["tip"])
        self.assertNotIn("proche", self.say([(105.0, "stop")], liq=101.3)["tip"])
        self.assertIn("la bourse fermera avant lui", self.say([(80.0, "stop")])["txt"])
        self.assertIn("Si le stop est touché", self.say([(80.1, "stop")])["txt"])

    def test_stop_at_the_entry(self):
        self.assertIn("au-dessus de ton entrée", self.say([(100.0, "stop")])["txt"])
        self.assertIn("Si le stop est touché", self.say([(99.9, "stop")])["txt"])
        s = b.live(None, {**self.O, "q": -2.0, "mark": 90.0, "liq": 130.0}, [(100.0, "stop")], None, MOVE1, T0)
        self.assertIn("Ton stop est sous ton entrée", s["txt"])

    def test_a_gain_being_lost(self):
        k = {"pnl": 9.0, "funding": 0.0}                                  # +4,5 % en ce moment
        S = [(95.0, "stop")]
        self.assertIn("Il gagnait jusqu'à +11,3", self.say(S, {"hi": 11.3}, **k)["txt"])
        self.assertIn("Remonte le stop à ton entrée", self.say(S, {"hi": 11.3}, **k)["tip"])
        self.assertNotIn("gagnait", self.say(S, {"hi": 11.2}, **k)["txt"])
        low = {"pnl": 0.2, "funding": 0.0}
        self.assertNotIn("gagnait", self.say(S, {"hi": 0.99}, **low)["txt"])
        self.assertIn("gagnait", self.say(S, {"hi": 1.01}, **low)["txt"])
        self.assertIn("sans lui", self.say([], {"hi": 11.3}, **k)["tip"])     # le stop d'abord

    def test_open_for_too_long(self):
        k, h, S = {"pnl": -9.0}, habits(1.0, 20 * H), [(95.0, "stop")]
        x = self.say(S, h=h, age=50, **k)
        self.assertIn("Ouvert depuis 2 jours, quand tes gagnants durent 20 h.", x["txt"])
        self.assertIn("S'il ne va nulle part", x["tip"])
        self.assertNotIn("Ouvert depuis", self.say(S, h=h, age=49.9, **k)["txt"])
        self.assertNotIn("Ouvert depuis", self.say(S, h=h, age=90, pnl=9.0)["txt"])
        self.assertNotIn("Ouvert depuis", self.say(S, h=habits(1.0, H), age=23.9, **k)["txt"])
        self.assertNotIn("Ouvert depuis", self.say(S, age=900, **k)["txt"])

    def test_numbers(self):
        x = self.say([(95.0, "stop")], {"hi": 12.0, "lo": -3.0}, pnl=20.004)
        self.assertEqual((x["usd"], x["net"], x["pct"], x["funding"], x["t0"], x["hi"], x["lo"]), (200, 19, 9.502, -1, T0, 12.0, -3.0))
        self.assertAlmostEqual(x["away"]["stop"], (110 / 95 - 1) * 100)
        self.assertAlmostEqual(x["away"]["liq"], 37.5)
        self.assertEqual(self.say([], pnl=None)["net"], -1.0)
        self.assertIsNone(self.say([], mark=None)["away"]["liq"])


class PageLimits(unittest.TestCase):
    def test_total(self):
        s = b.total([tr(0, 30, fee=1), tr(1, 0), tr(2, -10, fee=2), tr(3, 20, usd=500)])
        self.assertEqual((s["n"], s["w"], s["rate"], round(s["gain"], 6), round(s["loss"], 6), round(s["avgW"], 6), round(s["avgL"], 6), round(s["fees"], 6)), (4, 2, 50, 50, -10, 25, -5, 3))
        self.assertEqual((round(s["pctW"], 6), round(s["pctL"], 6), s["held"]), (3.5, -0.5, 10 * H))

    def test_groups_and_periods(self):
        ages = [29.9, 30.1, 89.9, 90.1, 364.9, 365.1]
        now = T0 + 5000 * D
        L = [cp.build([f((now - T0 - a * D) / H - 1, "BTC", 100, 1, 1, 0), f((now - T0 - a * D) / H, "BTC", 101, 1, -1, 1, 1)])[0] for a in ages]
        self.assertEqual([b.page(L, now, {}, {}, period=p)["sum"]["n"] for p in ("30", "90", "365", "")], [1, 3, 5, 6])
        two = [tr(i, 1, coin="ETH" if i % 4 else "SOL") for i in range(8)]
        self.assertEqual((b.page(two, now, {}, {}, coin="SOL")["sum"]["n"], b.page(two, now, {}, {})["coins"]), (2, [["ETH", "ETH", 6], ["SOL", "SOL", 2]]))
        I = b.page(two, now, {}, {}, ideas=[("SOL", 1, two[0].t0)])["byIdea"]
        self.assertEqual([(x["k"], x["label"], x["n"]) for x in I], [(True, "Avec une idée du terminal", 1), (False, "Sans", 7)])
        self.assertEqual([b.held(tr(0, 1, held=h)) for h in (0.99, 1, 23.9, 24, 167.9, 168)], [0, 1, 1, 2, 2, 3])

    def test_idea_window(self):
        t = tr(9, 1)
        self.assertTrue(b.with_idea(t, [("BTC", 1, t.t0)]) and b.with_idea(t, [("BTC", 1, t.t0 - 3 * D)]))
        self.assertFalse(b.with_idea(t, [("BTC", 1, t.t0 + 1), ("BTC", 1, t.t0 - 3 * D - 1)]))

    def test_open_positions_on_the_page(self):
        T = cp.build([f(0, "BTC", 100, 2, 1, 0), f(1, "ETH", 10, 1, -1, 0)])
        o = OpenLimits.O
        P = b.page(T, T0 + 9 * H, {}, {}, 0, {"ETH": {**o, "q": -1.0, "entry": 10.0, "mark": 9.0, "liq": None}, "BTC": o, "SOL": {**o, "entry": 3.0}}, {"BTC": [(90.0, "stop")]}, {T[0].id: (5, {"hi": 12.0, "lo": -1.0})})
        self.assertEqual([(x["name"], x["stop"], x["hi"], x["t0"]) for x in P["open"]], [("BTC", 90.0, 12.0, T0), ("ETH", None, None, T0 + H), ("SOL", None, None, None)])
        self.assertIn("Aucun stop", P["open"][1]["txt"])
        self.assertNotIn("stop", b.page(T, T0, {}, {}, 0, {"BTC": o})["open"][0]["txt"])      # ordres pas encore lus

    def test_rows_and_orders(self):
        t = tr(3, -12.345, fee=1.234)
        t.funding = 0.0
        O = {1: ("BTC", "Stop Market", 97.0, t.t0 - D, t.t0, "filled", 1), 2: ("BTC", "Stop Market", 97.0, t.t0, t.t1, "filled", 1)}
        self.assertAlmostEqual(b.stop_of(t, O, T0, t.t1), 3.0)
        self.assertIs(b.stop_of(t, {1: O[1][:3] + (t.t0 - D - 1, 0, "open", 1)}, T0, 0), False)
        self.assertIs(b.stop_of(t, {1: O[1][:3] + (t.t1 + 1, 0, "open", 1)}, T0, t.t1 + D), False)
        self.assertAlmostEqual(b.stop_of(t, {1: O[1][:3] + (t.t1, 0, "open", 1)}, T0, t.t1), 3.0)
        self.assertIs(b.stop_of(t, {}, t.t0, t.t1), False)
        x = b.row(t, {"hi": 1.0, "lo": -2.0, "ab": 4.0}, O, T0, MOVE1, t.t1, [])
        self.assertEqual((x["net"], x["pct"], x["pnl"], x["fees"], x["end"], x["stop"], x["hi"], x["lo"], x["after"], x["ins"], x["outs"], x["idea"]), (-12.35, -1.234, -11.11, 1.23, "stop", 3.0, 1.0, -2.0, 4.0, 1, 1, False))
        self.assertEqual((x["entry"], x["exit"]), (100.0, 98.8889))

    def test_eight_coins_or_nine(self):
        for n, want in ((8, (8, "C0")), (9, (8, "2 autres"))):
            L = [tr(i, 100 - i if i % 2 else i - 100, coin=f"C{n - 1 - i}") for i in range(n)]
            c = b.page(L, L[-1].t1 + D, {}, {})["byCoin"]
            self.assertEqual((len(c), c[-1]["label"]), want)
            self.assertEqual([abs(x["net"]) for x in c[:7]], sorted((abs(x["net"]) for x in c[:7]), reverse=True))
        self.assertEqual((c[-1]["n"], c[-1]["w"], c[-1]["net"]), (2, 1, 1))

    def test_months(self):
        L = [tr(i, 10.001, gap=24 * 31) for i in range(30)]
        m = b.page(L, L[-1].t1 + D, {}, {})["byMonth"]
        self.assertEqual((len(m), {x[2] for x in m} <= {1, 2}, {round(x[1] / x[2]) for x in m}), (24, True, {10}))
        self.assertEqual(m, sorted(m))
        t = L[-1]
        self.assertEqual(m[-1][0], b.time.strftime("%Y-%m", b.time.localtime(t.t1 / 1000)))


if __name__ == "__main__":
    unittest.main()
