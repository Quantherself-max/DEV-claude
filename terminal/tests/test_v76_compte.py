"""V76 : « Mes trades », les calculs : un trade va d'une position nulle à une position nulle, avec son vrai résultat ; le trajet du prix, le commentaire et les
conseils. Données inventées. Chaque montant attendu est calculé à la main dans le test."""
from __future__ import annotations

import math
import random
import unittest

from engine import bilan as b
from engine import compte as cp
from engine import conseils as co

H, D, T0 = 3_600_000, 86_400_000, 1_780_000_000_000 // 3_600_000 * 3_600_000


def f(t, coin, px, sz, side, start, pnl=0.0, fee=0.0, oid=None, taker=1, liq=0, n=[0]):
    n[0] += 1
    return (T0 + int(t * H), coin, px, sz, side, start, pnl, fee, oid or 10_000 + n[0], taker, liq, n[0])


class BuildTest(unittest.TestCase):
    def test_one_simple_trade(self):
        t, = cp.build([f(0, "BTC", 100, 2, 1, 0, 0, 0.1), f(5, "BTC", 110, 2, -1, 2, 20, 0.11)], {"BTC": [(T0 - 1, 9.0), (T0 + H, -0.5), (T0 + 5 * H, -0.25), (T0 + 6 * H, 7.0)]})
        self.assertEqual((t.coin, t.side, t.t0, t.t1, t.entry, t.exit, t.usd, t.pnl), ("BTC", 1, T0, T0 + 5 * H, 100, 110, 200, 20))
        self.assertAlmostEqual(t.fees, 0.21)
        self.assertAlmostEqual(t.funding, -0.75)                          # seulement le funding versé pendant le trade
        self.assertAlmostEqual(t.net, 20 - 0.21 - 0.75)
        self.assertAlmostEqual(t.pct, t.net / 200 * 100)
        self.assertFalse(t.cut or t.lost or t.liq)

    def test_adding_partial_exits_and_the_average_entry(self):
        t, = cp.build([f(0, "SOL", 100, 1, -1, 0), f(1, "SOL", 104, 1, -1, -1), f(2, "SOL", 90, 1, -1, -2), f(3, "SOL", 95, 1, 1, -3, 3.0), f(4, "SOL", 92, 2, 1, -2, 12.0)])
        self.assertEqual((t.side, t.down, t.up, len(t.ins), len(t.outs)), (-1, 1, 1, 3, 2))
        self.assertAlmostEqual(t.entry, 98)                               # (100 + 104 + 90) / 3 : sortir ne change pas l'entrée moyenne
        self.assertAlmostEqual(t.usd, 294)
        self.assertAlmostEqual(t.exit, (95 + 2 * 92) / 3)
        self.assertAlmostEqual(t.pnl, 15)

    def test_adding_at_almost_the_same_price_is_not_averaging_down(self):
        t, = cp.build([f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", 99.8, 1, 1, 1), f(2, "BTC", 101, 2, -1, 2, 2.2)])
        self.assertEqual((t.down, t.up), (0, 0))

    def test_fills_of_one_order_count_once(self):
        t, = cp.build([f(0, "BTC", 100, 1, 1, 0, oid=7), f(0, "BTC", 101, 3, 1, 1, oid=7), f(2, "BTC", 99, 4, -1, 4, -7, oid=8)])
        self.assertEqual((len(t.ins), t.down, t.up), (1, 0, 0))
        self.assertAlmostEqual(t.ins[0][1], 100.75)
        self.assertEqual(t.ins[0][2], 4)

    def test_a_flip_closes_one_trade_and_opens_the_other(self):
        a, z = cp.build([f(0, "BTC", 100, 1, 1, 0, 0, 0.1), f(1, "BTC", 120, 3, -1, 1, 20, 0.3), f(2, "BTC", 110, 2, 1, -2, 20, 0.2)])
        self.assertEqual((a.side, a.t1, z.side, z.t0, z.entry), (1, T0 + H, -1, T0 + H, 120))
        self.assertAlmostEqual(a.fees, 0.1 + 0.1)                         # un tiers des frais ferme, deux tiers ouvrent
        self.assertAlmostEqual(z.fees, 0.2 + 0.2)
        self.assertAlmostEqual(a.net + z.net, 40 - 0.6)

    def test_same_millisecond_is_put_back_in_order(self):
        L = [f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", 101, 1, -1, 2, 0.5), f(1, "BTC", 101, 1, 1, 1), f(1, "BTC", 102, 1, -1, 1, 1.5)]
        for seed in range(6):
            random.Random(seed).shuffle(L)
            T = cp.build(L)
            self.assertEqual([(t.t1 is not None, t.cut, t.lost) for t in T], [(True, False, False)])
            self.assertEqual([x[cp.START] for x in cp.chain(L)], [0, 1, 2, 1])

    def test_a_start_that_was_not_seen_is_said_not_invented(self):
        t, = cp.build([f(0, "BTC", 110, 1, -1, 2, 10), f(1, "BTC", 120, 1, -1, 1, 20)])
        self.assertTrue(t.cut)
        self.assertAlmostEqual(t.entry, 100)                              # déduit du gain que la bourse a compté
        self.assertAlmostEqual(t.pnl, 30)

    def test_an_end_that_was_not_seen(self):
        a, z = cp.build([f(0, "BTC", 100, 1, 1, 0), f(9, "BTC", 90, 1, -1, 0), f(10, "BTC", 80, 1, 1, -1, 10)])
        self.assertEqual((a.lost, a.side, z.lost, z.side, z.pnl), (True, 1, False, -1, 10))
        self.assertEqual([t.side for t in b.closed([a, z])], [-1])        # un résultat inconnu ne compte pas

    def test_open_trades_and_order_of_the_list(self):
        T = cp.build([f(0, "ETH", 10, 1, 1, 0), f(1, "BTC", 100, 1, 1, 0), f(2, "BTC", 100, 1, -1, 1), f(3, "SOL", 5, 1, 1, 0), f(4, "ETH", 11, 1, -1, 1, 1)])
        self.assertEqual([(t.coin, t.t1 is None) for t in T], [("BTC", False), ("ETH", False), ("SOL", True)])

    def test_liquidation(self):
        t, = cp.build([f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", 80, 1, -1, 1, -20, liq=1)])
        self.assertTrue(t.liq)
        self.assertEqual(b.ended(t, {}), "liq")

    def test_random_accounts_keep_every_dollar(self):
        rnd = random.Random(3)
        for _ in range(60):
            L, q, e, tot = [], 0.0, 0.0, 0.0
            for i in range(60):
                px, side, sz = rnd.uniform(80, 120), rnd.choice((1, -1)), rnd.choice((0.1, 0.5, 1.0))
                shut = min(sz, abs(q)) if q * side < 0 else 0.0
                pnl = shut * (px - e) * math.copysign(1, q)
                L.append(f(i // 2, "BTC", px, sz, side, q, pnl, 0.01))
                new = round(q + side * sz, 10)
                e = (abs(q) * e + sz * px) / (abs(q) + sz) if q * side >= 0 else px if new * q < 0 else e
                q, tot = new, tot + pnl
            T = cp.build(L)
            self.assertFalse(any(t.cut or t.lost for t in T))
            self.assertAlmostEqual(sum(t.pnl for t in T), tot, 6)
            self.assertAlmostEqual(sum(t.fees for t in T), 0.6, 6)
            live = [t for t in T if t.t1 is None]
            self.assertAlmostEqual(live[0].entry if live else 0.0, e if live else 0.0, 6)
            self.assertAlmostEqual(sum(t.pos * t.side for t in live), q, 6)


class PathTest(unittest.TestCase):
    def trade(self, *more):
        return cp.build([f(0, "BTC", 100, 1, 1, 0), *more])[0]

    def bars(self, *hl, a=0.0):
        return [(T0 + int((a + i) * H), 0, h, lo, 0) for i, (h, lo) in enumerate(hl)]

    def test_the_best_and_the_worst(self):
        t = self.trade(f(5, "BTC", 102, 1, -1, 1, 2.0, 0.2))
        p = cp.path(t, self.bars((101, 99), (108, 100), (104, 93), (103, 97), (103, 101)), H, T0 + 9 * H, T0 + 20 * H)
        self.assertEqual((p["hi"], p["lo"], p["th"], p["tl"]), (8.0, -7.0, T0 + H, T0 + 2 * H))
        self.assertEqual(p["bk"], 8.0)                                    # après +8, il est repassé par zéro

    def test_a_gain_never_given_back(self):
        t = self.trade(f(4, "BTC", 104, 1, -1, 1, 4.0))
        p = cp.path(t, self.bars((103, 99), (108, 101), (107, 102), (105, 101)), H, T0 + 8 * H, T0 + 20 * H)
        self.assertEqual((p["hi"], p["bk"]), (8.0, 0.0))                  # la première bougie n'avait encore rien gagné avant de repasser sous zéro

    def test_only_whole_candles_inside_the_trade(self):
        t = self.trade(f(3.5, "BTC", 101, 1, -1, 1, 1.0))
        p = cp.path(t, self.bars((150, 50), (102, 99), (103, 98), (102, 99), (150, 50), a=-1), H, T0 + 7 * H, T0 + 20 * H)
        self.assertEqual((p["hi"], p["lo"]), (3.0, -2.0))                 # la bougie d'avant et celle coupée par la sortie ne comptent pas

    def test_a_partial_exit_is_part_of_the_path(self):
        t = self.trade(f(2, "BTC", 110, 0.5, -1, 1, 5.0), f(6, "BTC", 90, 0.5, -1, 0.5, -5.0))
        p = cp.path(t, self.bars((104, 100), (110, 101), (110, 100), (100, 80), (95, 88), (92, 90)), H, T0 + 12 * H, T0 + 30 * H)
        self.assertEqual((p["hi"], p["lo"]), (10.0, -5.0))                # 5 $ encaissés, puis la moitié restante : 5 - 0,5 x 20 = -5

    def test_after_the_exit(self):
        t = self.trade(f(2, "BTC", 100, 1, -1, 1))
        z = self.bars((100, 100), (100, 100), (109, 99), (120, 60))
        self.assertEqual([round(cp.path(t, z, H, T0 + 3 * H, T0 + 9 * H)[k], 6) for k in ("ab", "aw")], [9.0, -1.0])
        p = cp.path(t, z, H, T0 + 3 * H, T0 + 3 * H)
        self.assertNotIn("ab", p)                                         # l'après-sortie n'est pas fini : il sera mesuré plus tard
        self.assertEqual(p["next"], T0 + 4 * H)
        self.assertNotIn("done", p)

    def test_a_short_sale_reads_the_other_way(self):
        t, = cp.build([f(0, "BTC", 100, 1, -1, 0), f(2, "BTC", 95, 1, 1, -1, 5.0)])
        p = cp.path(t, self.bars((104, 97), (99, 94), (105, 90)), H, T0 + 3 * H, T0 + 9 * H)
        self.assertEqual((p["hi"], p["lo"]), (6.0, -4.0))
        self.assertAlmostEqual(p["ab"], (1 - 90 / 95) * 100, 2)

    def test_no_candle_no_measure(self):
        self.assertEqual(cp.path(self.trade(f(2, "BTC", 100, 1, -1, 1)), [], H, T0 + 3 * H, T0 + 9 * H), {"done": 1})

    def test_an_open_trade(self):
        p = cp.path(self.trade(), self.bars((103, 99), (101, 95), (110, 90)), H, None, T0 + int(2.5 * H))
        self.assertEqual((p["hi"], p["lo"]), (3.0, -5.0))                 # la bougie en cours n'est pas finie

    def test_window_picks_the_finest_candles_still_kept(self):
        now = T0 + 400 * D
        w = lambda age_h, dur_h: cp.window(now - int(age_h * H), now - int((age_h - dur_h) * H), now)
        self.assertEqual(w(10, 3)[0], "1m")
        self.assertEqual(w(100, 3)[0], "5m")                              # la bourse ne garde plus les bougies d'une minute aussi loin
        self.assertEqual(w(60, 24)[0], "5m")                              # 1 440 bougies d'une minute : trop
        self.assertEqual(w(30 * 24, 20)[0], "15m")
        self.assertEqual(w(100 * 24, 20)[0], "1h")
        self.assertIsNone(w(100 * 24, 3))                                 # trop court pour des bougies d'une heure
        self.assertEqual(w(380 * 24, 60)[0], "4h")
        step, a, z = w(100 * 24, 20)
        self.assertEqual((now - 2400 * H - a, z - (now - 2380 * H)), (H, 20 * H))      # une bougie avant, et l'après-sortie aussi long que le trade
        self.assertEqual((cp.after(0, H), cp.after(0, 90 * D)), (4 * H, 14 * D))


def tr(i, net=10.0, usd=1000.0, coin="BTC", side=1, held=10.0, gap=24.0, fee=0.0, **k):
    """Un trade fermé inventé : ouvert à l'heure i x gap."""
    a = T0 + int(i * gap * H)
    e = 100.0
    x = e * (1 + (net + fee) / usd * side)
    t, = cp.build([(a, coin, e, usd / e, side, 0.0, 0.0, 0.0, 1, 1, 0, 1), (a + int(held * H), coin, x, usd / e, -side, side * usd / e, net + fee, fee, 2, 1, k.get("liq", 0), 2)])
    return t


class CommentTest(unittest.TestCase):
    H0 = b.Habits([])

    def say(self, t, p=None, end="main", stop=None, h=None):
        return b.comment(t, p or {}, end, stop, h or self.H0)

    def test_liquidated(self):
        txt, tip = self.say(tr(0, -300, liq=1), {}, "liq", False)
        self.assertIn("Fermé de force par la bourse : −30,0\u00a0%", txt)
        self.assertIn("stop avant le prix de liquidation", tip)
        self.assertNotIn("Aucun stop", txt)

    def test_a_winner_that_became_a_loser(self):
        txt, tip = self.say(tr(0, -20), {"hi": 5.0, "lo": -3.0, "bk": 5.0, "th": T0 + 5 * H})
        self.assertEqual(txt, "Il gagnait jusqu'à +5,0\u00a0%, puis il a fini à −2,0\u00a0%.")
        self.assertIn("stop remonté à ton entrée", tip)
        self.assertEqual(self.say(tr(0, -20), {"hi": 5.0, "lo": -3.0, "th": T0 - 1})[1], "")      # sommet d'avant le dernier renfort : l'entrée n'était pas la même

    def test_right_about_the_price_but_eaten_by_the_fees(self):
        t = tr(0, -1, fee=4)
        self.assertIn("Le prix t'a donné raison (+3,00\u00a0$), mais les frais et le funding (−4,00\u00a0$)", self.say(t)[0])

    def test_averaging_down_says_what_the_first_stake_alone_gave(self):
        t, = cp.build([f(0, "BTC", 100, 1, 1, 0), f(1, "BTC", 90, 3, 1, 1), f(2, "BTC", 80, 4, -1, 4, -50.0)])
        txt, tip = self.say(t, {"hi": 0.1, "lo": -20.0})
        self.assertIn("renforcé 1 fois pendant qu'il perdait. Avec ta première mise seule : −20\u00a0$ au lieu de −50\u00a0$.", txt)
        self.assertIn("Ne renforce que si", tip)

    def test_a_stop_that_was_too_close_and_one_that_helped(self):
        txt, tip = self.say(tr(0, -20), {"hi": 0.1, "lo": -2.0, "ab": 6.0, "aw": -1.0}, "stop", 2.0)
        self.assertIn("Ensuite, le prix est repassé par ton entrée.", txt)
        self.assertIn("trop près", tip)
        txt, tip = self.say(tr(0, -20), {"hi": 0.1, "lo": -2.0, "ab": 0.5, "aw": -9.0}, "stop", 2.0)
        self.assertIn("Il t'a bien servi : le prix a encore fait −9,0\u00a0% contre toi.", txt)
        self.assertEqual(tip, "")

    def test_a_big_loss_without_a_stop(self):
        self.assertIn("Aucun stop n'était posé.", self.say(tr(0, -90), {}, "main", False)[0])
        self.assertNotIn("stop", self.say(tr(0, -90), {}, "main", None)[0])                     # pas connu : rien n'est affirmé

    def test_winners(self):
        self.assertIn("Ton objectif a été touché : +3,0\u00a0%.", self.say(tr(0, 30), {"hi": 3.0, "lo": 0.0}, "tp")[0])
        txt, tip = self.say(tr(0, 10), {"hi": 8.0, "lo": 0.0})
        self.assertIn("Il est monté jusqu'à +8,0\u00a0%, tu en as gardé +1,0\u00a0%.", txt)
        self.assertIn("Sors en deux fois", tip)
        self.assertIn("Bien sorti : +3,0\u00a0%. Ensuite, le prix est reparti de 7,0\u00a0% contre toi.", self.say(tr(0, 30), {"hi": 3.1, "lo": 0.0, "ab": 1.0, "aw": -7.0})[0])
        txt, tip = self.say(tr(0, 30), {"hi": 3.1, "lo": 0.0, "ab": 12.0, "aw": -1.0})
        self.assertNotIn("Bien sorti", txt)                               # le prix a encore beaucoup avancé : ce n'était pas la meilleure sortie
        self.assertIn("le prix a encore avancé de 12,0\u00a0%", txt)
        self.assertIn("Garde une petite partie", tip)
        self.assertIn("Il a d'abord perdu jusqu'à −9,0\u00a0%.", self.say(tr(0, 30), {"hi": 3.0, "lo": -9.0})[0])

    def test_flat_and_unknown_start(self):
        self.assertEqual(self.say(tr(0, 0.1))[0], "Sorti à l'équilibre.")
        self.assertEqual(self.say(tr(0, -0.1))[0], "Sorti à l'équilibre.")
        t, = cp.build([f(0, "BTC", 110, 1, -1, 1, 10)])
        self.assertIn("Le début de ce trade est plus ancien", self.say(t)[0])

    def test_every_comment_is_short_and_clean(self):
        rnd, h = random.Random(4), b.Habits([tr(i, 10 if i % 2 else -10) for i in range(12)])
        for _ in range(3000):
            net = rnd.choice((-1, 1)) * rnd.choice((0, 0.5, 5, 40, 300))
            t = tr(0, net, held=rnd.choice((0.2, 9, 90, 900)), fee=rnd.choice((0, 1, 20)), liq=int(rnd.random() < 0.05))
            hi, lo = max(0.0, t.pct, rnd.uniform(0, 30)), min(0.0, t.pct, -rnd.uniform(0, 30))
            p = rnd.choice(({}, {"hi": hi, "lo": lo, "bk": hi if net <= 0 else 0.0, "th": T0 + H, "tl": T0 + H}, {"hi": hi, "lo": lo, "th": T0 + H, "ab": rnd.uniform(0, 30), "aw": -rnd.uniform(0, 30)}))
            txt, tip = b.comment(t, p, rnd.choice(("main", "stop", "tp", None)) if not t.liq else "liq", rnd.choice((None, False, 2.0, -1.0)), h)
            self.assertTrue(10 < len(txt) < 230, txt)
            self.assertLess(len(tip), 150)
            for w in ("None", " nan", "  ", "−−", "+-", "+−", "--"):
                self.assertNotIn(w, txt + tip)
            if t.net > 0:
                self.assertNotIn("Perte", txt)


class StopTest(unittest.TestCase):
    def test_the_first_stop_of_the_trade(self):
        t = tr(1, -20)
        O = {1: ("BTC", "Stop Market", 96.0, t.t0 + 1000, t.t1, "filled", 1), 2: ("BTC", "Stop Market", 99.0, t.t0 + 9000, t.t1, "canceled", 1)}
        self.assertAlmostEqual(b.stop_of(t, O, T0, t.t1), 4.0)
        self.assertIs(b.stop_of(t, {}, T0, t.t1), False)
        self.assertIsNone(b.stop_of(t, {}, t.t0 + 1, t.t1))               # ordres connus seulement après l'entrée : on ne sait pas
        self.assertIsNone(b.stop_of(t, {}, 0, t.t1))
        no = {1: ("ETH", "Stop Market", 96.0, t.t0, 0, "open", 1), 2: ("BTC", "Take Profit Market", 110.0, t.t0, 0, "open", 1), 3: ("BTC", "Stop Market", 96.0, t.t0 - 9, t.t0 - 5, "canceled", 1),
              4: ("BTC", "Stop Limit", 96.0, t.t0, 0, "open", 0), 5: ("BTC", "Stop Market", 96.0, t.t1 + 1, 0, "open", 1)}
        self.assertIs(b.stop_of(t, no, T0, t.t1), False)                  # autre paire, objectif, retiré avant, entrée par stop, posé après

    def test_how_it_ended(self):
        t = tr(1, 5)
        for kind, want in (("Stop Market", "stop"), ("Stop Limit", "stop"), ("Take Profit Market", "tp"), ("Limit", "main"), ("Market", "main")):
            self.assertEqual(b.ended(t, {2: ("BTC", kind, 0.0, 0, 0, "filled", 0)}), want)
        self.assertIsNone(b.ended(t, {}))


class AdviceTest(unittest.TestCase):
    def test_a_stop_is_only_tried_where_the_path_is_known(self):
        L = [tr(i, -80 if i % 4 == 0 else 20) for i in range(40)]
        self.assertNotIn("stop", [c[0] for c in co.candidates(L, {})])    # sans trajet, on couperait les perdants en oubliant les gagnants descendus aussi bas
        P = {t.id: {"hi": 2.0, "lo": -8.0 if t.net < 0 else -1.0} for t in L}
        kind, x, _, (gain, n, hurt) = co.candidates(L, P)[0]
        self.assertEqual((kind, x, n, hurt), ("stop", 2, 10, 0))
        self.assertAlmostEqual(gain, 10 * (80 - 20))
        for t in L:
            P[t.id]["lo"] = -8.0                                          # tous descendent : un stop couperait aussi les gagnants
        self.assertNotIn("stop", [c[0] for c in co.candidates(L, P)])

    def test_a_change_must_help_in_both_halves(self):
        good = [tr(i, 20) for i in range(20)]
        bad = [tr(i, -60 if i % 2 else 20, side=-1 if i % 2 else 1) for i in range(20, 40)]
        self.assertEqual(co.candidates(good + bad, {}), [])               # les ventes ne perdent que dans la seconde moitié
        both = [tr(i, -60 if i % 2 else 20, side=-1 if i % 2 else 1) for i in range(40)]
        c = co.candidates(both, {})[0]
        self.assertEqual((c[0], c[1], c[3][0]), ("side", -1, 1200))

    def test_gain_rendu_en_entier(self):
        L = [tr(i, -30 if i % 3 == 0 else 20) for i in range(45)]
        P = {t.id: {"hi": 6.0, "lo": -3.0, "bk": 6.0} if t.net < 0 else {"hi": 6.0, "lo": 0.0, "bk": 0.0} for t in L}
        got = {c[0]: c for c in co.candidates(L, P)}
        self.assertEqual(got["even"][3][1:], (15, 0))
        self.assertAlmostEqual(got["even"][3][0], 15 * 30)
        t = L[0]
        self.assertIsNone(co.with_even(8)(t, P[t.id], {}))                # n'avait jamais gagné 8 %

    def test_first_stake_only(self):
        t, = cp.build([f(0, "BTC", 100, 1, 1, 0, fee=1.0), f(1, "BTC", 90, 1, 1, 1, fee=1.0), f(2, "BTC", 80, 2, -1, 2, -30.0, 2.0)])
        self.assertAlmostEqual(co.first_only(t, {}, {}), -20 - 4 * 100 / 190)
        self.assertIsNone(co.first_only(tr(0, 5), {}, {}))

    def test_size_brought_back_to_the_usual_one(self):
        L = [tr(i, -100 if i % 5 == 0 else 10, usd=5000 if i % 5 == 0 else 1000) for i in range(40)]
        ctx = co.context(L)
        self.assertEqual(ctx["size"], 1000)
        self.assertAlmostEqual(co.capped(L[0], {}, ctx), -20)
        self.assertIsNone(co.capped(L[1], {}, ctx))

    def test_trades_opened_right_after_a_loss(self):
        L = [tr(0, -10, held=10, gap=1), tr(10.5, 5, held=2, gap=1), tr(13, 5, held=1, gap=1), tr(15, -5, held=5, gap=1), tr(21.5, 5, held=1, gap=1)]
        self.assertEqual(co.context(L)["rush"], {L[1].id})                # seul le deuxième part dans l'heure qui suit une perte

    def test_a_trade_with_an_unknown_start_is_counted_but_not_tried(self):
        t, = cp.build([f(0, "BTC", 110, 1, -1, 1, -50)])
        self.assertTrue(t.cut)
        self.assertEqual(co.trial([t], {}, lambda *a: 0.0, {}), (0.0, 0, 0))

    def test_what_the_page_gets(self):
        L = [tr(i, -80 if i % 4 == 0 else 20) for i in range(40)]
        P = {t.id: {"hi": 2.0, "lo": -8.0 if t.net < 0 else -1.0} for t in L}
        a = co.advice(L, P)
        x = a["list"][0]
        self.assertEqual((x["real"], x["would"], x["n"]), (-200, 400, 10))
        self.assertEqual(x["real"], round(b.total(L)["net"], 2))          # le même total qu'en haut de la page
        self.assertLessEqual(len(a["list"]), co.SHOWN)
        self.assertEqual(co.advice(L[:19], P)["few"], True)
        self.assertEqual(co.advice(L[:19], P)["list"], [])

    def test_every_kind_has_its_words(self):
        L = [tr(i, 10) for i in range(20)]
        for kind, x in (("stop", 5), ("even", 3), ("down", None), ("size", None), ("rush", None), ("side", 1), ("side", -1), ("coin", "xyz:TSLA"), ("held", 0), ("held", 1), ("held", 2), ("held", 3)):
            d = co.say(kind, x, L, (50.0, 9, 1))
            self.assertEqual((d["real"], d["would"]), (200, 250))
            for w in ("None", "xyz", "de achats", "d'ventes"):
                self.assertNotIn(w, d["title"] + d["txt"] + d["do"])

    def test_facts(self):
        L = [tr(i, -60 if i % 3 == 0 else 20, held=90 if i % 3 == 0 else 10) for i in range(30)]
        F = [x["txt"] for x in co.facts(L)]
        self.assertIn("Une perte te coûte 3,0 fois ce que te rapporte un gain.", F)
        self.assertIn("Tu gardes tes pertes 9,0 fois plus longtemps que tes gains.", F)
        good = co.facts([tr(i, -10 if i % 3 == 0 else 40) for i in range(30)])
        self.assertEqual((good[0]["good"], good[0]["txt"]), (True, "Un gain te rapporte 4,0 fois ce que te coûte une perte."))
        self.assertEqual(co.facts([tr(i, 10) for i in range(30)]), [])
        fees = co.facts([tr(i, -12 if i % 2 else 8, fee=4) for i in range(30)])
        self.assertTrue(any(x["txt"].startswith("Frais et funding prennent") for x in fees))


class PageTest(unittest.TestCase):
    def test_the_page_adds_up(self):
        L = [tr(i, 30 if i % 3 else -40, coin="BTC" if i % 2 else "ETH", side=1 if i % 5 else -1, held=(0.5, 9, 60, 300)[i % 4], gap=400) for i in range(60)]
        now = L[-1].t1 + 20 * D
        P = b.page(L, now, {}, {})
        net = sum(t.net for t in L)
        self.assertEqual((P["sum"]["n"], P["sum"]["w"], P["all"]), (60, 40, 60))
        self.assertAlmostEqual(P["sum"]["net"], net)
        self.assertAlmostEqual(P["curve"][-1][1], net)
        for k in ("byCoin", "bySide", "byHeld"):
            self.assertAlmostEqual(sum(x["net"] for x in P[k]), net)
            self.assertEqual(sum(x["n"] for x in P[k]), 60)
        self.assertAlmostEqual(sum(m[1] for m in P["byMonth"][-24:]), sum(t.net for t in L if b.time.strftime("%Y-%m", b.time.localtime(t.t1 / 1000)) >= P["byMonth"][0][0]))
        self.assertEqual([r["t1"] for r in P["trades"]], sorted((t.t1 for t in L), reverse=True))
        one = b.page(L, now, {}, {}, coin="ETH")
        self.assertEqual((one["sum"]["n"], [c[0] for c in one["coins"]]), (30, ["BTC", "ETH"]))
        near = b.page(L, now, {}, {}, period="30")
        self.assertEqual(near["sum"]["n"], sum(1 for t in L if t.t1 >= now - 30 * D))
        self.assertTrue(0 < near["sum"]["n"] < 60)

    def test_drawdown_and_long_curves(self):
        self.assertEqual(b.total([tr(0, 50), tr(1, -30), tr(2, -40), tr(3, 90), tr(4, -10)])["dd"], 70)
        L = [tr(i, 1) for i in range(1500)]
        P = b.page(L, L[-1].t1 + D, {}, {})
        self.assertEqual((len(P["curve"]), P["curve"][0][1], P["curve"][-1][1]), (b.POINTS, 1, 1500))
        self.assertEqual((len(P["trades"]), P["more"], P["sum"]["n"]), (b.ROWS, 1500 - b.ROWS, 1500))

    def test_many_coins_are_folded(self):
        L = [tr(i, i + 1, coin=f"C{i}") for i in range(12)]
        c = b.page(L, L[-1].t1 + D, {}, {})["byCoin"]
        self.assertEqual((len(c), c[-1]["label"], c[-1]["n"]), (8, "5 autres", 5))
        self.assertAlmostEqual(sum(x["net"] for x in c), 78)

    def test_trades_taken_with_an_idea(self):
        L = [tr(i, 10) for i in range(6)]
        ideas = [("BTC", 1, L[1].t0 - 2 * D), ("BTC", -1, L[4].t0 - H), ("ETH", 1, L[5].t0 - H)]
        got = [b.with_idea(t, ideas) for t in L]
        self.assertEqual(got, [True, True, True, False, False, False])    # un trade par jour : un, deux et trois jours après l'idée ; pas quatre, ni l'autre sens, ni l'autre paire
        self.assertEqual([x["n"] for x in b.page(L, L[-1].t1, {}, {}, ideas=ideas)["byIdea"]], [3, 3])
        self.assertEqual(b.page(L, L[-1].t1, {}, {})["byIdea"], [])

    def test_nothing_yet(self):
        P = b.page([], T0, {}, {})
        self.assertEqual((P["sum"]["n"], P["curve"], P["trades"], P["open"], P["advice"]["few"]), (0, [], [], [], True))

    def test_open_positions(self):
        o = {"q": 2.0, "entry": 100.0, "mark": 110.0, "liq": 80.0, "lev": 5, "pnl": 20.0, "funding": -1.0, "coin": "BTC"}
        h, now = b.Habits([]), T0 + 5 * H
        say = lambda trig, **k: b.live(None, {**o, **k}, trig, None, h, now)
        x = say([(95.0, "stop"), (90.0, "stop"), (130.0, "tp"), (120.0, "tp")])
        self.assertEqual((x["stop"], x["goal"], x["net"], x["pct"], x["txt"]), (95.0, 120.0, 19.0, 9.5, "Si le stop est touché : −10\u00a0$."))
        self.assertIn("Aucun stop posé. La bourse ferme de force à 27,3\u00a0% d'ici.", say([])["txt"])
        self.assertNotIn("Aucun stop", say(None)["txt"])                  # pas encore lus : rien n'est affirmé
        self.assertIn("ne peut presque plus perdre", say([(101.0, "stop")])["txt"])
        self.assertIn("la bourse fermera avant lui", say([(70.0, "stop")])["txt"])
        self.assertIn("La liquidation est proche", say([], liq=105.0)["tip"])
        s = b.live(None, {**o, "q": -2.0, "mark": 90.0, "liq": 120.0, "pnl": 20.0}, [(104.0, "stop"), (110.0, "stop"), (70.0, "tp"), (80.0, "tp")], None, h, now)
        self.assertEqual((s["side"], s["stop"], s["goal"]), (-1, 104.0, 80.0))


if __name__ == "__main__":
    unittest.main()
