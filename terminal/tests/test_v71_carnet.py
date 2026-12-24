"""V71, deuxième partie : le carnet de bord des options (engine/optdesk.py). Rien ne se perd, rien ne compte deux fois, une position n'est donnée
que si tous ses échanges ont été lus, et une coupure ou un fichier abîmé ne coûtent qu'une relecture."""
from __future__ import annotations
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from engine import optdesk as od
from quant import optlab as ol
from tests.test_v71 import DAY, HOUR, NOW, Bourse, nom

D0 = NOW // DAY
D, V = od.DELTA, od.VOL


class Horloge:
    def __init__(self, t: int = NOW):
        self.t = t

    def __call__(self) -> float:
        return self.t / 1000


def marche(b: Bourse, n: int, a: int, z: int, seed: int = 1) -> list:
    """n échanges au hasard entre a et z, en ordre de temps ; renvoie ces échanges."""
    r, first = random.Random(seed), len(b.trades)
    ts = sorted(r.randint(a, z) for _ in range(n))
    alive = [e for e in b.exp if e > z]
    for t in ts:
        e = r.choice(alive)
        k = r.choice([k for k in b.k if abs(k / b.spot - 1) < 0.25])
        b.hit(e, k, r.choice("CP"), r.choice((1, -1)), round(r.choice([0.1, 0.5, 1, 2, 5, 25]) * r.uniform(0.5, 2), 1), t, b.spot * (1 + r.uniform(-0.01, 0.01)))
    return b.trades[first:]


def carnet(folder=None, t: int = NOW) -> od.Desk:
    return od.Desk(folder or tempfile.mkdtemp(), "BTC", Horloge(t))


def pareil(self, a: list, b: list, tol: float = 1e-6):
    for x, y in zip(a, b):
        self.assertAlmostEqual(x, y, delta=tol * max(1.0, abs(x)))


class NumbersTest(unittest.TestCase):
    def test_every_number_is_counted_once_in_any_order(self):
        for seed in range(30):
            r = random.Random(seed)
            L = list(range(1, 41))
            r.shuffle(L)
            iv, seen = [], set()
            for s in L + r.sample(L, 10):
                self.assertEqual(od.cover(iv, s), s not in seen)
                seen.add(s)
                self.assertEqual(iv, sorted(iv))
                self.assertEqual({x for a, b in iv for x in range(a, b + 1)}, seen)
                self.assertTrue(all(b[0] > a[1] + 1 for a, b in zip(iv, iv[1:])))       # séparés : deux périodes qui se touchent n'en font qu'une
            self.assertEqual(iv, [[1, 40]])

    def test_periods_read(self):
        iv = []
        for a, b in ((10, 20), (30, 40), (21, 25), (24, 31), (50, 60)):
            od.span(iv, a, b)
        self.assertEqual(iv, [[10, 40], [50, 60]])


class PositionTest(unittest.TestCase):
    """La position nette des preneurs : prouvée, ou pas donnée du tout."""

    def setUp(self):
        self.b, self.d = Bourse(), carnet()
        self.e, self.n = self.b.exp[3], nom(self.b.exp[3], 50_000, "C")
        self.L = [self.b.hit(self.e, 50_000, "C", s, q, NOW - (6 - i) * 40 * HOUR // 6) for i, (s, q) in enumerate(((1, 10.0), (1, 4.0), (-1, 3.0), (1, 2.0), (-1, 6.0)))]
        self.d.on_chain(self.b.rows(), NOW)

    def test_a_position_is_given_only_when_every_trade_is_read(self):
        d = self.d
        self.assertIsNone(d.net(self.n))
        self.assertIn((self.n, 1, 0), d.missing_seq())                    # rien de lu : tout depuis le premier
        d.feed(self.L[2:], NOW - DAY, NOW)
        self.assertIsNone(d.net(self.n))                                  # les deux premiers manquent
        self.assertIn((self.n, 1, 2), d.missing_seq())
        self.assertEqual(d.put_past(self.n, self.L[:2], 1, 2), 2)
        self.assertAlmostEqual(d.net(self.n), 10 + 4 - 3 + 2 - 6)
        self.assertNotIn(self.n, [m[0] for m in d.missing_seq()])
        self.assertEqual(d.pos[self.n][1:3], [16.0, 9.0])                  # achetés, vendus

    def test_the_same_trades_twice_change_nothing(self):
        d = self.d
        d.feed(self.L, NOW - 2 * DAY, NOW)
        a = (d.net(self.n), d.total(NOW - 2 * DAY, NOW + 1))
        d.feed(self.L, NOW - 2 * DAY, NOW)
        d.put_past(self.n, self.L, 1, 5)
        self.assertEqual((d.net(self.n), d.total(NOW - 2 * DAY, NOW + 1)), a)

    def test_first_trade_of_an_option_the_archive_did_not_know(self):
        """L'archive répond « aucun échange » : la position vaut zéro, et le premier échange, quand il arrive, compte."""
        d, n = self.d, nom(self.e, 60_000, "P")
        d.put_past(n, [], 1)
        self.assertEqual(d.net(n), 0.0)
        self.assertNotIn(n, [m[0] for m in d.missing_seq()])
        d.feed([self.b.hit(self.e, 60_000, "P", 1, 7.0, NOW - 1000)], NOW - HOUR, NOW)
        self.assertEqual((d.net(n), d.pos[n][3]), (7.0, [[1, 1]]))

    def test_share_of_the_market_known(self):
        """La part connue se mesure en gamma : une option près du prix pèse plus qu'une option lointaine."""
        d, b = self.d, self.b
        self.assertEqual(d.known(), 0.0)
        near, far = nom(b.exp[1], 47_000, "C"), nom(b.exp[1], 65_000, "C")
        d.put_past(far, [], 1)
        a = d.known()
        d.put_past(near, [], 1)
        self.assertGreater(d.known() - a, 50 * a)
        self.assertEqual(d.missing_seq()[0][0][4:].split("-")[1], "47000")                # la plus utile d'abord
        for r in b.rows():
            d.put_past(r["instrument_name"], [], 1)
        self.assertAlmostEqual(d.known(), 1.0)

    def test_expired_options_are_forgotten(self):
        b = Bourse()
        d = carnet()
        d.feed([b.hit(b.exp[0], 47_000, "C", 1, 1.0), b.hit(b.exp[4], 47_000, "C", 1, 1.0)], NOW - DAY, NOW)
        d.now.t = b.exp[0] + 3 * DAY
        d.tidy()
        self.assertEqual(list(d.pos), [nom(b.exp[4], 47_000, "C")])


class FlowTest(unittest.TestCase):
    """Les sommes rangées redonnent les échanges."""

    @classmethod
    def setUpClass(cls):
        cls.b = Bourse()
        cls.T = marche(cls.b, 1500, NOW - 60 * HOUR, NOW - 5000)
        cls.d = carnet()
        cls.d.on_chain(cls.b.rows(), NOW)
        cls.d.feed(cls.T, NOW - 60 * HOUR, NOW)

    def test_families_add_up(self):
        x = self.d.total(NOW - 60 * HOUR, NOW + 1)
        want = [0.0] * 4
        prem = [0.0] * 4
        for g in map(ol.leg, self.T):
            k = ol.fam(g["kind"], g["dir"])
            want[k] += g["amount"]
            prem[k] += g["amount"] * g["price"] * g["index"]
        pareil(self, x[V:V + 4], want)
        pareil(self, x[od.PREM:od.PREM + 4], prem)
        self.assertEqual(x[od.NTR], 1500)
        self.assertTrue(x[D] > 0 > x[D + 1] and x[D + 2] < 0 < x[D + 3])       # calls achetés +, vendus − ; puts achetés −, vendus +
        self.assertAlmostEqual(sum(x[od.TEN:od.TEN + 4]), sum(x[D:D + 4]), delta=1)
        self.assertEqual(x[od.HEDGED], 0)

    def test_bars_totals_and_options_agree(self):
        d, a = self.d, NOW - NOW % HOUR - 48 * HOUR
        times = [a + i * HOUR for i in range(49)]
        B, x = d.bars(times, NOW + 1), d.total(a, NOW + 1)
        got = [sum(b[j] for b in B if b) for j in range(3)]
        pareil(self, got, [x[od.UP] + x[od.DN], x[od.UP], x[od.DN]], 1e-5)
        N = d.by_name(a, NOW + 1)
        pareil(self, [sum(v[0] for v in N.values()), sum(v[1] for v in N.values())], [x[V] + x[V + 2], x[V + 1] + x[V + 3]], 1e-5)
        pareil(self, [sum(v[3] for v in N.values())], [sum(x[D:D + 4])], 1e-4)
        name = max(N, key=lambda n: N[n][0])
        want = sum(t["amount"] for t in self.T if t["instrument_name"] == name and t["direction"] == "buy" and t["timestamp"] >= a)
        self.assertAlmostEqual(N[name][0], want, places=3)

    def test_five_minutes_and_hours_say_the_same(self):
        d = self.d
        day = D0 - 1
        H = [sum(sum(d.long[day][h * od.NF + D:h * od.NF + D + 4]) for h in range(24))]
        pareil(self, H, [sum(d.total(day * DAY, (day + 1) * DAY)[D:D + 4])], 1e-5)
        full = d.bars([day * DAY + h * HOUR for h in range(24)], (day + 1) * DAY)
        old = d.days.pop(day)                                             # au-delà de 35 jours : il ne reste que les heures
        try:
            slim = d.bars([day * DAY + h * HOUR for h in range(24)], (day + 1) * DAY)
        finally:
            d.days[day] = old
        for a, b in zip(full, slim):
            self.assertEqual(a is None, b is None)
            if a:
                pareil(self, a, b, 1e-4)

    def test_one_minute_candles_get_their_own_trades(self):
        """Bougies d'une et de trois minutes : le flux tombait par paquets de cinq minutes sur la première bougie, jusqu'à quatre minutes trop tôt."""
        d, a = self.d, NOW - NOW % HOUR - 30 * HOUR
        for x in d.days.values():
            x.close(1 << 62, d.basis)
        for step in (60_000, 180_000):
            times = list(range(a, NOW, step))
            want = [None] * len(times)
            for g in map(ol.leg, self.T):
                if g["t"] >= a:
                    i = (g["t"] - a) // step
                    v = ol.risk(g, d.basis.ratio(g["expiry"], g["t"]))["delta"]
                    w = want[i] = want[i] or [0.0, 0.0, 0.0]
                    w[0] += v
                    w[1 if v > 0 else 2] += v
            got = d.bars(times, NOW + 1)
            self.assertEqual([b is None for b in got], [b is None for b in want])
            pareil(self, [x for b in want if b for x in b], [x for b in got if b for x in b], 1e-3)
        five = d.bars(list(range(a, NOW, 300_000)), NOW + 1)                   # et cinq bougies d'une minute font une bougie de cinq
        one = d.bars(list(range(a, NOW, 60_000)), NOW + 1)
        pareil(self, [b[0] if b else 0.0 for b in five], [sum(b[0] for b in one[i:i + 5] if b) for i in range(0, len(one), 5)], 1e-4)

    def test_a_spread_is_one_bet_not_two(self):
        """Call 48 000 acheté, call 52 000 vendu : un seul pari à la hausse. Compté jambe par jambe, il gonflait aussi le camp de la baisse."""
        b, d = Bourse(), carnet()
        d.on_chain(b.rows(), NOW - HOUR)
        t = NOW - 2 * HOUR
        L = [b.hit(b.exp[3], 48_000, "C", 1, 50.0, t, combo_trade_id="CS1"), b.hit(b.exp[3], 52_000, "C", -1, 50.0, t, combo_trade_id="CS1")]
        S = [b.hit(b.exp[3], 47_000, "C", 1, 30.0, t + 90_000, combo_trade_id="ST1"), b.hit(b.exp[3], 47_000, "P", 1, 30.0, t + 90_000, combo_trade_id="ST1")]      # straddle : presque aucun sens, du mouvement
        d.feed(L + S, t - HOUR, NOW)
        o = [ol.order([ol.leg(x) for x in g], d.basis) for g in (L, S)]
        x = d.total(t - HOUR, NOW)
        self.assertGreater(o[0]["delta"], 0)
        pareil(self, [x[od.UP] + x[od.DN], x[od.UP] - x[od.DN]], [o[0]["delta"] + o[1]["delta"], abs(o[0]["delta"]) + abs(o[1]["delta"])], 1e-5)
        self.assertGreater(sum(abs(g["delta"]) for y in o for g in y["legs"]), 1.5 * (x[od.UP] - x[od.DN]))                                                # ce que donnait l'ancien compte
        pareil(self, [x[od.VEGA], x[od.VGROSS]], [o[0]["vega"] + o[1]["vega"], abs(o[0]["vega"]) + abs(o[1]["vega"])], 1e-5)
        self.assertAlmostEqual(sum(x[D:D + 4]), x[od.UP] + x[od.DN], delta=1.0)                                                                            # le net, lui, ne change pas
        day = d.days[t // DAY]
        self.assertEqual([round(v) for _, v in day.nets()], [round(y["delta"]) for y in o])
        one = [b for b in d.bars([t - t % 60_000 + i * 60_000 for i in range(4)], NOW) if b]                                                               # et à la minute, pareil
        pareil(self, [sum(b[1] for b in one), sum(b[2] for b in one)], [x[od.UP], x[od.DN]], 1e-4)

    def test_short_candles_older_than_the_detail_stay_empty(self):
        """Au-delà de 35 jours il ne reste que des sommes par heure : jamais posées sur une bougie de 15 minutes."""
        d, day = self.d, D0 - 1
        old = d.days.pop(day)
        try:
            self.assertEqual(set(map(type, d.bars([day * DAY + i * 900_000 for i in range(96)], (day + 1) * DAY))), {type(None)})
            self.assertTrue(any(d.bars([day * DAY + i * HOUR for i in range(24)], (day + 1) * DAY)))
        finally:
            d.days[day] = old

    def test_nothing_read_gives_nothing(self):
        d = self.d
        self.assertEqual(d.bars([NOW - 200 * DAY, NOW - 199 * DAY], NOW - 198 * DAY), [None, None])
        self.assertEqual(d.bars([], NOW), [])
        self.assertAlmostEqual(d.coverage(NOW - 120 * HOUR, NOW), 0.5, places=3)
        self.assertEqual(d.coverage(NOW - 10 * HOUR, NOW), 1.0)


class OrdersTest(unittest.TestCase):
    def setUp(self):
        self.b, self.d = Bourse(), carnet()
        self.d.on_chain(self.b.rows(), NOW - HOUR)

    def test_a_block_split_between_two_readings_is_one_order(self):
        """Une jambe lue, la lecture s'arrête là, l'autre arrive à la suivante : un seul ordre, compté une fois."""
        b, d, e = self.b, self.d, self.b.exp[3]
        t = NOW - 600_000
        x = b.hit(e, 47_000, "C", 1, 80.0, t, block_trade_id="B1", block_trade_leg_count=2)
        y = b.hit(e, 47_000, "P", 1, 80.0, t + 200, block_trade_id="B1", block_trade_leg_count=2)
        self.assertEqual(d.feed([x], NOW - HOUR, t + 100), [])
        big = d.feed([y], t + 100, NOW)
        self.assertEqual([(o["name"], o["lean"], len(o["legs"])) for o in big], [("Achat de straddle", "move", 2)])
        self.assertEqual(len(d.orders(NOW - DAY, NOW)), 1)
        self.assertEqual(d.total(NOW - DAY, NOW + 1)[od.NTR], 2)

    def test_hedged_blocks_are_kept_out_of_the_direction(self):
        b, d, e = self.b, self.d, self.b.exp[4]
        L = [b.hit(e, 60_000, "C", 1, 200.0, NOW - 9000, block_trade_id="B2", block_trade_leg_count=2)]                # l'autre jambe est un contrat à terme
        o, = d.feed(L, NOW - HOUR, NOW)
        self.assertTrue(o["hedged"])
        x = d.total(NOW - DAY, NOW + 1)
        self.assertEqual(sum(map(abs, x[D:D + 4])), 0)
        self.assertGreater(x[od.HEDGED], 5e5)
        self.assertGreater(x[od.VEGA], 0)                                 # il achète quand même du mouvement

    def test_opened_or_closed(self):
        """L'intérêt ouvert d'avant et d'après l'ordre dit s'il ouvre une position, en ferme une, ou change de mains."""
        b, d, e = self.b, self.d, self.b.exp[3]
        names = [nom(e, k, "C") for k in (48_000, 49_000, 50_000)]
        for k in (48_000, 49_000, 50_000):
            b.hit(e, k, "C", 1, 60.0, NOW - 60_000)
        d.feed(b.trades, NOW - HOUR, NOW)
        b.oi = {names[0]: 160.0, names[1]: 40.0, names[2]: 100.0}
        d.on_chain(b.rows(), NOW + 60_000)
        got = {o["legs"][0]["name"]: o["oc"] for o in d.orders(NOW - DAY, NOW)}
        self.assertEqual([got[n] for n in names], [1, -1, 0])

    def test_small_orders_are_not_listed(self):
        b, d = self.b, self.d
        b.hit(b.exp[1], 47_000, "C", 1, 0.1)
        self.assertEqual(d.feed(b.trades, NOW - HOUR, NOW), [])
        self.assertEqual(d.total(NOW - DAY, NOW + 1)[od.NTR], 1)              # compté, sans être un gros pari


class DiskTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.b = Bourse()
        self.T = marche(self.b, 700, NOW - 50 * HOUR, NOW - 5000, 7)
        self.d = carnet(self.dir)
        self.d.on_chain(self.b.rows(), NOW)
        self.d.feed(self.T, NOW - 50 * HOUR, NOW)

    def image(self, d) -> tuple:
        return ([round(x, 3) for x in d.total(NOW - 50 * HOUR, NOW + 1)[:od.PX]], {k: [round(v[0], 3), v[3]] for k, v in d.pos.items()}, d.read, [(o["t"], o["name"], o["id"]) for o in d.orders(0, NOW)])

    def test_a_restart_changes_nothing(self):
        self.d.marks[self.b.exp[0] - 7 * DAY] = 46_000.0
        self.d.hist.append([NOW, 47_000.0] + [None] * (len(od.HIST) - 2))
        self.d.save([d for d in self.d.days])
        e = carnet(self.dir)
        a, b = self.image(self.d), self.image(e)
        pareil(self, a[0], b[0], 1e-5)
        self.assertEqual(a[1:], b[1:])
        self.assertEqual(e.marks, self.d.marks)
        self.assertEqual((e.hist[0][:2], len(e.hist[0])), ([NOW, 47_000.0], len(od.HIST)))
        self.assertIsNone(e.error)
        n = len(self.b.trades)
        self.b.hit(self.b.exp[2], 47_000, "C", 1, 3.0, NOW + 1000)              # et la suite se compte comme avant, sans doublon
        e.feed(self.b.trades[n - 40:], NOW - HOUR, NOW + 5000)
        self.assertAlmostEqual(sum(e.total(NOW - 50 * HOUR, NOW + 5000)[V:V + 4]), sum(a[0][V:V + 4]) + 3.0, delta=0.01)

    def test_an_order_cut_by_a_shutdown_is_finished_after(self):
        b = self.b
        t = NOW + 60_000
        x = b.hit(b.exp[3], 45_000, "P", 1, 90.0, t, block_trade_id="B9", block_trade_leg_count=2)
        y = b.hit(b.exp[3], 40_000, "P", -1, 90.0, t + 50, block_trade_id="B9", block_trade_leg_count=2)
        self.d.feed([x], NOW, t + 20)
        self.d.save([D0, D0 - 1, D0 - 2])
        e = carnet(self.dir, t + HOUR)
        big = e.feed([y], t + 20, t + 10 * 60_000)
        self.assertEqual([len(o["legs"]) for o in big if o["block"]], [2])

    def test_a_damaged_file_costs_only_one_reading(self):
        self.d.save([d for d in self.d.days])
        p = Path(self.dir) / "options" / "BTC" / f"{od.iso(D0 - 1)}.opt"
        raw = bytearray(p.read_bytes())
        for i in range(200, len(raw), 7):
            raw[i] ^= 0x5A
        p.write_bytes(bytes(raw))
        e = carnet(self.dir)
        self.assertNotIn(D0 - 1, e.days)
        self.assertFalse(p.exists())
        self.assertTrue(p.with_suffix(".abime").exists())
        self.assertIn(D0 - 1, e.missing_days(5))
        want = self.d.total((D0 - 1) * DAY, D0 * DAY)
        e.put_day(D0 - 1, [t for t in self.T if t["timestamp"] // DAY == D0 - 1])
        pareil(self, e.total((D0 - 1) * DAY, D0 * DAY)[V:V + 4], want[V:V + 4], 1e-5)
        self.assertNotIn(D0 - 1, e.missing_days(5))

    def test_a_file_held_by_another_program_does_not_stop_the_start(self):
        """Sous Windows, un antivirus peut tenir le fichier : ni lisible, ni renommable. Le terminal s'ouvre, et la journée se relit."""
        self.d.save([d for d in self.d.days])
        held = Path(self.dir) / "options" / "BTC" / f"{od.iso(D0 - 1)}.opt"
        load = od.Day.load

        def refuse(f, *a, **kw):
            if Path(f) == held:
                raise PermissionError("tenu")
            return load(f, *a, **kw)
        with mock.patch.object(od.Day, "load", side_effect=refuse), mock.patch.object(Path, "replace", side_effect=PermissionError("tenu")):
            e = carnet(self.dir)
        self.assertIn("illisible", e.error)
        self.assertNotIn(D0 - 1, e.days)
        self.assertIn(D0 - 1, e.missing_days(5))
        self.assertIn(D0 - 2, e.days)

    def test_a_new_formula_starts_again_from_the_trades(self):
        o = self.d.days[D0 - 2].orders[0]
        o["oc"] = 1
        self.d.save([d for d in self.d.days])
        want = self.d.total(NOW - 50 * HOUR, NOW + 1)
        old, od.VERSION = od.VERSION, od.VERSION + 1
        try:
            e = carnet(self.dir)
            got = e.total(NOW - 50 * HOUR, NOW + 1)
            self.assertEqual({x["id"]: x.get("oc") for x in e.orders(0, NOW)}[o["id"]], 1)                  # « ouvre » n'est su qu'en direct : repris
            with mock.patch.object(od.Day, "_again", side_effect=AssertionError("refaite deux fois")):
                pareil(self, carnet(self.dir).total(NOW - 50 * HOUR, NOW + 1), got, 1e-6)                # réenregistrée : plus rien à refaire au démarrage suivant
        finally:
            od.VERSION = old
        pareil(self, got[V:V + 4], want[V:V + 4], 1e-5)
        pareil(self, got[od.PREM:od.PREM + 4], want[od.PREM:od.PREM + 4], 1e-4)
        pareil(self, got[D:D + 4], want[D:D + 4], 0.02)                        # le prix à terme vient des échanges, plus du carnet : 2 % d'écart au plus

    def test_a_new_layout_reads_the_oldest_days_again(self):
        """Colonnes changées : le dernier mois se refait avec ses échanges ; les jours plus anciens, gardés heure par heure seulement, se relisent."""
        day, d = D0 - 60, self.d
        L = marche(self.b, 200, day * DAY, (day + 1) * DAY - 1, 5)
        d.put_day(day, L)
        d.hist = [[float(NOW - i * HOUR), 47_000.0, None] for i in (2, 1)]
        d.save(list(d.days))
        want, pos = d.long[day], {k: (round(v[0], 3), v[3]) for k, v in d.pos.items()}
        self.assertNotIn(day, carnet(self.dir).missing_days(90))
        with mock.patch.object(od, "VERSION", od.VERSION + 1):
            e = carnet(self.dir)
            self.assertNotIn(day, e.long)
            self.assertIn(day, e.missing_days(90))
            self.assertEqual([x for x in e.missing_days(35) if x in d.days], [x for x in d.missing_days(35) if x in d.days])        # le dernier mois n'est pas redemandé
            self.assertEqual(len(e.hist), 2)                                # les relevés de ce terminal, eux, ne se relisent nulle part : gardés
            e.put_day(day, L)
            pareil(self, e.long[day][:od.PX], want[:od.PX], 1e-4)
            self.assertEqual({k: (round(v[0], 3), v[3]) for k, v in e.pos.items()}, pos)                   # et rien n'est compté deux fois

    def test_a_full_disk_is_said(self):
        self.d.dir = Path("/dev/null/x")
        self.d.save()
        self.assertIn("enregistrement impossible", self.d.error)

    def test_past_day_joined_to_what_was_seen_live(self):
        """Le terminal n'a vu que l'après-midi ; l'archive donne la journée : même résultat que si tout avait été lu d'un coup."""
        day = D0 - 1
        L = [t for t in self.T if t["timestamp"] // DAY == day]
        noon = day * DAY + 12 * HOUR
        e = carnet()
        e.on_chain(self.b.rows(), NOW)
        e.feed([t for t in L if t["timestamp"] >= noon], noon, D0 * DAY - 1)
        self.assertIn(day, e.missing_days(5))
        e.put_day(day, L)
        f = carnet()
        f.put_day(day, L)
        pareil(self, e.total(day * DAY, D0 * DAY)[:od.PX], f.total(day * DAY, D0 * DAY)[:od.PX], 1e-9)
        self.assertEqual({k: (round(v[0], 6), v[3]) for k, v in e.pos.items()}, {k: (round(v[0], 6), v[3]) for k, v in f.pos.items()})
        self.assertEqual(e.total(day * DAY, D0 * DAY)[od.NTR], len(L))
        self.assertTrue(e.days[day].full)

    def test_two_years_keep_only_hours(self):
        """Une journée de plus de 40 jours : ses sommes par heure restent, pas ses échanges."""
        b = Bourse(NOW - 200 * DAY)
        L = marche(b, 300, b.now // DAY * DAY, b.now // DAY * DAY + DAY - 1, 3)
        day = b.now // DAY
        self.d.put_day(day, L)
        self.assertNotIn(day, self.d.days)
        self.assertIn(day, self.d.long)
        self.assertFalse((self.d.dir / f"{od.iso(day)}.opt").exists())
        self.assertAlmostEqual(sum(self.d.long[day][h * od.NF + od.NTR] for h in range(24)), 300)
        self.assertFalse([n for n in self.d.pos if n not in {t["instrument_name"] for t in self.T}])      # options échues : aucune position inventée
        self.d.save()
        self.assertIn(day, carnet(self.dir).long)

    def test_old_files_are_removed(self):
        self.d.save([d for d in self.d.days])
        self.d.now.t = NOW + 39 * DAY
        self.d.tidy()
        self.assertEqual(len(list(self.d.dir.glob("*.opt"))), 2)              # la plus ancienne des trois vient de passer 40 jours
        self.assertEqual(self.d.days, {})                                    # 35 jours en mémoire
        self.assertEqual(len(self.d.long), 3)


class RestTest(unittest.TestCase):
    """Journée finie : en mémoire, seulement ses sommes. Le reste est relu sur le disque quand on le demande, un jour à la fois."""

    setUp = DiskTest.setUp

    def repos(self):
        self.d.now.t = NOW + 3 * DAY
        self.d.tidy()                                                         # sans enregistrement avant : le PC était en veille
        self.assertEqual({x.idle for x in self.d.days.values()}, {True})

    def test_a_day_at_rest_answers_the_same(self):
        A, Z = NOW - 50 * HOUR, NOW + 1
        T = [A + i * HOUR for i in range(50)]
        see = lambda: (self.d.total(A, Z), [x for b in self.d.bars(T, Z) for x in (b or (0, 0, 0))], sorted(self.d.by_name(A, Z)), [(o["t"], o["name"], o["id"], round(o["delta"])) for o in self.d.orders(A, Z)])
        a = see()
        self.repos()
        self.assertTrue(all(not x.ids and not x.orders and not len(x.raw[0]) and x.flow.typecode == "f" for x in self.d.days.values()))
        b = see()
        pareil(self, a[0], b[0], 1e-6)
        pareil(self, a[1], b[1], 1e-5)
        self.assertEqual(a[2:], b[2:])
        self.assertTrue(a[3])

    def test_a_day_at_rest_is_never_saved_empty(self):
        want = self.d.total(NOW - 50 * HOUR, NOW + 1)
        self.repos()
        f = self.d.dir / f"{od.iso(D0 - 1)}.opt"
        a = f.read_bytes()
        self.d.save([d for d in self.d.days])
        self.assertEqual(f.read_bytes(), a)
        pareil(self, carnet(self.dir).total(NOW - 50 * HOUR, NOW + 1)[:od.PX], want[:od.PX], 1e-5)

    def test_a_full_disk_keeps_the_day_in_memory(self):
        real, self.d.dir = self.d.dir, Path("/dev/null/x")
        self.d.now.t = NOW + 3 * DAY
        self.d.tidy()
        self.assertEqual({x.idle for x in self.d.days.values()}, {False})      # rien n'est jeté tant que le disque n'a rien pris
        self.assertIn("enregistrement impossible", self.d.error)
        self.d.dir = real
        self.d.tidy()
        self.assertEqual({x.idle for x in self.d.days.values()}, {True})

    def test_a_late_trade_wakes_the_day(self):
        """Horloge du PC avancée par erreur, puis remise à l'heure : la journée reprend où elle en était, sans doublon."""
        q = sum(self.d.total(NOW - 50 * HOUR, NOW + 5000)[V:V + 4])
        self.repos()
        self.d.now.t = NOW
        t = self.b.hit(self.b.exp[2], 47_000, "C", 1, 3.0, NOW + 1000)
        self.d.feed(self.T[-60:] + [t], NOW - HOUR, NOW + 5000)
        self.assertFalse(self.d.days[D0].idle)
        self.assertAlmostEqual(sum(self.d.total(NOW - 50 * HOUR, NOW + 5000)[V:V + 4]), q + 3.0, delta=0.01)
        self.d.save()
        self.assertAlmostEqual(sum(carnet(self.dir).total(NOW - 50 * HOUR, NOW + 5000)[V:V + 4]), q + 3.0, delta=0.01)

    def test_a_busy_file_is_read_again(self):
        self.repos()
        with mock.patch.object(od.Day, "load_orders", side_effect=PermissionError("occupé par l'antivirus")):
            self.assertEqual(self.d.orders(0, NOW), [])
        self.assertTrue(self.d.orders(0, NOW))

    def test_what_was_seen_live_survives_the_archive(self):
        """« Ouvre » ou « ferme » n'est su qu'en direct : gardé quand l'archive complète une journée déjà mise au repos."""
        o = self.d.days[D0 - 1].orders[0]
        o["oc"] = 1
        self.repos()
        self.d.put_day(D0 - 1, [t for t in self.T if t["timestamp"] // DAY == D0 - 1])
        self.assertEqual({x["id"]: x.get("oc") for x in self.d.orders(0, NOW)}[o["id"]], 1)

    def test_orders_are_read_one_day_at_a_time(self):
        e, b = carnet(), Bourse()
        for i in range(3, 15):
            e.put_day(D0 - i, marche(b, 40, (D0 - i) * DAY, (D0 - i + 1) * DAY - 1, i))
        with mock.patch.object(od.Day, "load_orders", side_effect=od.Day.load_orders) as m:
            g = e.walk(NOW - 20 * DAY, NOW)
            first = next(g)
            self.assertEqual(m.call_count, 1)                                 # la plus récente d'abord ; les autres journées ne sont pas encore lues
            L = [first, *g]
            self.assertEqual(m.call_count, 12)
        self.assertEqual([o["t"] for o in L], sorted((o["t"] for o in L), reverse=True))
        self.assertEqual(e.orders(NOW - 20 * DAY, NOW), L)
        self.assertLessEqual(len(e._lru), 8)


class SpeedTest(unittest.TestCase):
    def test_a_busy_day_is_light(self):
        b = Bourse()
        L = marche(b, 10_000, (D0 - 1) * DAY, D0 * DAY - 1, 9)
        d = carnet()
        d.on_chain(b.rows(), NOW)
        t0 = time.perf_counter()
        d.put_day(D0 - 1, L)
        took = time.perf_counter() - t0
        self.assertLess(took, 12)
        self.assertLess((d.dir / f"{od.iso(D0 - 1)}.opt").stat().st_size, 600_000)
        t0 = time.perf_counter()
        d.total(NOW - 30 * DAY, NOW)
        d.by_name(NOW - 30 * DAY, NOW)
        self.assertLess(time.perf_counter() - t0, 1)


if __name__ == "__main__":
    unittest.main()
