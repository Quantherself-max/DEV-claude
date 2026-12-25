"""V70, première partie : tout l'historique du bitcoin dans un petit fichier, et des profils de volume qui donnent partout les mêmes niveaux.

Le « Monde » ci-dessous est un petit marché inventé où CHAQUE transaction est connue : toutes les bougies en sont déduites, et chaque résultat du
terminal peut être comparé à un calcul direct, fait ici, transaction par transaction. Les fichiers livrés (data/packs) sont vérifiés pour de vrai."""
from __future__ import annotations
import math
import random
import tempfile
import threading
import unittest
from array import array
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from config import Config
from data import listing
from data import longhist as lh
from data import recentpack
from data.oiarchive import OiArchive, Points
from data.simulated import SimulatedSource
from data.sizehist import SizeHistory
from engine import macroview, macroweek, sessionvp, tpo, vap, vp, vpx
from engine.atr import Candle, resample
from engine.footprint import Footprint
from service import Service

ROOT = Path(__file__).resolve().parent.parent
M1, M5, H1, DAY = 60_000, 300_000, 3_600_000, 86_400_000
UNIT = {"1m": M1, "3m": 3 * M1, "5m": M5, "15m": 3 * M5, "1h": H1, "4h": 4 * H1}


def ms(y, m, d, h=0, mn=0):
    return int(datetime(y, m, d, h, mn, tzinfo=timezone.utc).timestamp() * 1000)


class World(SimulatedSource):
    """Marché inventé : quatre transactions par minute (ouverture, extrêmes, clôture), prix au dixième de dollar. `now` peut avancer."""
    TICK = 0.1

    def __init__(self, start, now, seed=3, base=50_000.0, wild=6.0):
        super().__init__(now)
        self.now, rnd, c = now, random.Random(seed), round(base * 10)
        self.start, self.m1, self.nb, self.calls = start, [], {}, []
        for t in range(start, now + 3 * DAY, M1):
            o = c + rnd.randint(-2, 2)
            c = o + round(rnd.gauss(0, wild) * 10)
            h, lo = max(o, c) + rnd.randint(0, 40), min(o, c) - rnd.randint(0, 40)
            v, nb = rnd.randint(1, 60) * 4 / 10.0, rnd.randint(0, 4)
            p = [x / 10.0 for x in ((o, lo, h, c) if c >= o else (o, h, lo, c))]
            self.m1.append(Candle(t, p[0], h / 10.0, lo / 10.0, p[3], v, v * nb / 4, sum(p) * v / 4, sum(p[:nb]) * v / 4))
            self.nb[t] = nb
        self.big = {iv: resample(self.m1, u) for iv, u in UNIT.items() if iv != "1m"}

    def now_ms(self):
        return self.now

    def minutes(self, a, b):
        i = (a - self.start) // M1
        return self.m1[max(0, i):max(0, (b - self.start + M1 - 1) // M1)]

    def trades(self, a, b):
        """(heure, prix, quantité, vendeur agressif) de [a, b[."""
        for k in self.minutes(a, b):
            p, nb = (k.o, k.l, k.h, k.c) if k.c >= k.o else (k.o, k.h, k.l, k.c), self.nb[k.t]
            for i in range(4):
                t = k.t + i * 15_000
                if t < b:
                    yield t, p[i], k.v / 4, i >= nb

    def candles(self, symbol, interval, start_ms, end_ms):
        self.calls.append((interval, start_ms, end_ms))
        u = UNIT[interval]
        if interval == "1m":
            src = self.minutes(start_ms, min(end_ms, self.now) + 1)
        else:
            src = self.big[interval]
            i = max(0, (start_ms - src[0].t + u - 1) // u)
            src = src[i:max(i, (min(end_ms, self.now) - src[0].t) // u + 1)]
        src = [k for k in src if start_ms <= k.t <= end_ms and k.t <= self.now]
        if src and src[-1].t + u > self.now:                                   # bougie en cours : ce qui s'est échangé jusqu'à maintenant
            src = src[:-1] + self.partial(src[-1].t, self.now, u)
        return src

    def partial(self, a, b, u):
        rows = list(self.trades(a, b))
        if not rows:
            return []
        ps = [p for _, p, _, _ in rows]
        return [Candle(a, ps[0], max(ps), min(ps), ps[-1], sum(q for _, _, q, _ in rows), sum(q for _, _, q, s in rows if not s),
                       sum(p * q for _, p, q, _ in rows), sum(p * q for _, p, q, s in rows if not s))]

    def open_interest(self, symbol, period, start_ms, end_ms):
        return [(t, 80_000.0 + (t // M5) % 97) for t in range(-(-start_ms // M5) * M5, min(end_ms, self.now) + 1, M5)]

    def open_interest_now(self, symbol):
        return None

    def print_of(self, a, b, step=1.0):
        """Empreinte (engine/footprint.py) de toutes les transactions de [a, b[."""
        f = Footprint(step, self.TICK)
        for t, p, q, maker in self.trades(a, b):
            f.add(p, q, maker, t)
        f.cover(a, b)
        return f

    def day(self, d):
        """(bougie, histogramme) du jour d fait avec ses minutes, comme dans le fichier livré."""
        return lh.day_from_minutes(d, self.minutes(d * DAY, (d + 1) * DAY))


def hand_rows(trades, step):
    """Volume échangé par ligne de `step` dollars, transaction par transaction."""
    out = defaultdict(float)
    for _, p, q, _ in trades:
        out[math.floor(p / step + 1e-9)] += q
    return out


def hand_levels(r: dict, step: float) -> dict:
    """V72 : POC et zone de valeur refaits bêtement, sans rien reprendre au moteur : la tranche de 4 % de la hauteur où il s'est échangé le plus (son
    milieu est le POC), puis 70 % du volume en avançant du côté où la tranche voisine pèse le plus. r : {ligne : volume}."""
    lo, hi = min(r), max(r)
    m = max(1, int(0.04 * (hi - lo + 1) + 0.5))
    v = lambda a, b: sum(r.get(i, 0.0) for i in range(a, b))
    w = {a: v(a, a + m) for a in range(lo, hi - m + 2)}
    a = min(x for x in w if w[x] >= max(w.values()) - 1e-9 * sum(r.values()))
    b, need = a + m, 0.7 * sum(r.values())
    poc, got, up, dn = (a + b) / 2, w[a], b, a
    while got < need:
        x, y = (v(up, up + m) if up <= hi else -1), (v(dn - m, dn) if dn > lo else -1)
        one = r.get(up, 0.0) if x >= y else r.get(dn - 1, 0.0)
        f = (need - got) / one if one > need - got else 1
        up, dn, got = (up + f, dn, got + one) if x >= y else (up, dn - f, got + one)
        if f < 1:
            break
    return {"poc": poc * step, "vah": up * step, "val": dn * step}


def old_days(first, n, price=300.0, vol=1_000.0, busy=()):
    """n jours inventés d'une bourse plus ancienne (Bitstamp) autour de `price`. busy : jours deux fois plus actifs."""
    out = []
    for i in range(n):
        d, v = first + i, vol * (2.0 if i in busy else 1.0)
        rows = [(price, price * 1.01, price * 0.99, price, v, 0.0)]
        out.append((Candle(d * DAY, price, price * 1.01, price * 0.99, price, v, 0.0, v * price, 0.0), vap.pack_day(d, vap.spread(rows))))
    return out


def make_pack(folder, world, last, old=(), exact=0, symbol="BTCUSDT", hours=()):
    """Petit fichier livré : `old` (jours d'une autre bourse), puis les jours du monde jusqu'à `last` compris, les `exact` derniers à la transaction près."""
    days, vaps, ex = lh.Days(), defaultdict(list), defaultdict(list)
    for k, x in old:
        days.append(x.d, 1, k.o, k.h, k.l, k.c, k.v, k.q, k.tb, k.bq)
        vaps[lh.year_of(x.d)].append(x)
    for d in range(world.start // DAY, last + 1):
        k, x = world.day(d)
        if d > last - exact:
            e = vap.exact_day(d, world.print_of(d * DAY, (d + 1) * DAY))
            ex[lh.year_of(d)].append(e)
            x = e.day()
            x.v = k.v
        days.append(d, lh.PERP, k.o, k.h, k.l, k.c, k.v, k.q, k.tb, k.bq)
        vaps[lh.year_of(d)].append(x)
    n = len(old)
    if n:                                                                  # volume moyen de l'année qui entoure chaque jour : par bourse
        for i, r in enumerate(lh.references(list(days.d[:n]), list(days.v[:n]))):
            days.ref[i] = r
    sec = {"days": days.blob(), **{f"vap:{y}": lh.encode_vap(xs) for y, xs in vaps.items()}, **{f"exact:{y}": lh.encode_exact(xs) for y, xs in ex.items()}}
    dec = {}
    for y in sorted({lh.year_of(k.t // DAY) for k in hours}):
        sec[f"h1:{y}"] = lh.encode_hours([(k.t, k.o, k.h, k.l, k.c, k.v, k.q) for k in hours if lh.year_of(k.t // DAY) == y], 2)
        dec[str(y)] = 2
    Path(folder).mkdir(parents=True, exist_ok=True)
    lh.write_pack(Path(folder) / f"{symbol}.pack", {"v": 1, "symbol": symbol, "dec": dec}, sec)


class CodecTest(unittest.TestCase):
    """Rangement compact : ce qui entre ressort, et un fichier abîmé se voit."""

    def test_columns_come_back(self):
        rnd = random.Random(1)
        cols = [("B", [rnd.randint(0, 255) for _ in range(300)]), ("H", [rnd.randint(0, 65535) for _ in range(300)]), ("i", [rnd.randint(-10 ** 9, 10 ** 9) for _ in range(300)]),
                ("q", [rnd.randint(-10 ** 17, 10 ** 17) for _ in range(300)]), ("d", [rnd.uniform(-1e9, 1e9) for _ in range(300)]), ("I", [])]
        back = lh.unpack_columns(lh.pack_columns(cols))
        self.assertEqual([(a.typecode, list(a)) for a in back], cols)

    def test_hours_come_back_to_the_cent(self):
        rnd, rows, c = random.Random(2), [], 45_000
        for i in range(900):
            if i % 97 == 5:
                continue                                                       # heure sans échange : elle manque aussi au retour
            o = c + rnd.randint(-30, 30)
            c = o + rnd.randint(-900, 900)
            h, lo, v = max(o, c) + rnd.randint(0, 400), min(o, c) - rnd.randint(0, 400), 10 ** rnd.uniform(-3, 5)
            rows.append((ms(2015, 1, 1) + i * H1, o / 100, h / 100, lo / 100, c / 100, v, v * rnd.uniform(lo, h) / 100))
        got = lh.decode_hours(lh.unpack_columns(lh.encode_hours(rows, 2)), 2015, 2)
        self.assertEqual([(k.t, k.o, k.h, k.l, k.c) for k in got], [r[:5] for r in rows])
        self.assertLess(max(abs(k.v / r[5] - 1) for k, r in zip(got, rows)), 0.0003)                     # volume : 0,03 % près
        self.assertLess(max(abs(k.q / k.v - r[6] / r[5]) / max(0.01, r[2] - r[3]) for k, r in zip(got, rows)), 0.003)      # prix moyen : à 0,3 % de l'amplitude

    def test_a_damaged_file_is_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.pack"
            lh.write_pack(p, {"v": 1}, {"a": lh.pack_columns([("B", [1, 2, 3])]), "b": lh.pack_columns([("H", list(range(500)))])})
            self.assertEqual(lh.Pack(p).check(), [])
            raw = bytearray(p.read_bytes())
            raw[-4] ^= 0xFF
            p.write_bytes(raw)
            pack = lh.Pack(p)
            self.assertEqual(pack.check(), ["b"])
            self.assertEqual([list(x) for x in pack.columns("a")], [[1, 2, 3]])
            with self.assertRaises(ValueError):
                pack.columns("b")
            p.write_bytes(b"autre chose")
            with self.assertRaises(ValueError):
                lh.Pack(p)
            L = lh.LongHistory("X", None, packs=tmp)                            # fichier illisible : pas d'historique long, et on sait pourquoi
            self.assertFalse(L.ready)


class ShippedFilesTest(unittest.TestCase):
    """Les fichiers livrés avec le terminal, pour de vrai."""

    @classmethod
    def setUpClass(cls):
        cls.L = {s: lh.LongHistory(s, None) for s in ("BTCUSDT", "SOLUSDT", "PUMPUSDT")}

    def test_files_are_whole_and_small(self):
        size = 0
        for s, L in self.L.items():
            self.assertTrue(L.ready, s)
            self.assertEqual(L.pack.check(), [], s)
            size += L.pack.size
        rec = recentpack.Recent()
        self.assertEqual((rec.error, rec.pack.check()), (None, []))
        self.assertLess(size + rec.pack.size, 7_000_000)                         # moins de 7 Mo : la mise à jour reste légère
        self.assertTrue((lh.PACKS / "SOURCES.md").exists())

    def test_bitcoin_since_2010_without_a_hole(self):
        L = self.L["BTCUSDT"]
        self.assertLessEqual(L.first_day(), ms(2010, 7, 31) // DAY)              # plus de seize ans
        D = L.days
        holes = [lh.iso(a + 1) for a, b in zip(D.d, D.d[1:]) if b != a + 1]
        self.assertEqual(holes, ["2011-06-20", "2015-01-06"])                    # les deux seules pannes : piratages de Mt. Gox, puis de Bitstamp
        self.assertEqual(D.d[-1] - D.d[0] + 1 - len(D), 6 + 3)
        self.assertEqual([n for _, n in L.spans()], ["Mt. Gox", "Bitstamp", "Binance perpétuel"])
        self.assertTrue(all(0 < lo <= min(o, c) <= max(o, c) <= h for o, h, lo, c in zip(D.o, D.h, D.l, D.c)))
        self.assertTrue(all(v > 0 for v in D.v))

    def test_known_prices(self):
        """Repères connus de tous : le premier dollar, le sommet de 2013, celui de fin 2017, le krach de mars 2020, le sommet de 2021."""
        L = self.L["BTCUSDT"]
        at = lambda y, m, d: L.candles(ms(y, m, d), ms(y, m, d) + DAY)[0]
        self.assertAlmostEqual(at(2011, 2, 9).h, 1.10, delta=0.15)                # parité avec le dollar
        self.assertAlmostEqual(at(2011, 6, 8).h, 31.9, delta=1.0)
        self.assertAlmostEqual(at(2013, 11, 30).h, 1_163, delta=15)
        self.assertAlmostEqual(at(2017, 12, 17).h, 19_666, delta=5)
        self.assertLess(at(2020, 3, 13).l, 4_000)
        self.assertAlmostEqual(at(2021, 11, 10).h, 69_000, delta=250)

    def test_each_day_keeps_its_volume_and_its_range(self):
        for s, L in self.L.items():
            D = L.days
            for y in (lh.year_of(D.d[0]), lh.year_of(D.d[-1])):
                xs = L._year(y)
                self.assertGreater(len(xs), 50, (s, y))
                for x in xs[::17]:
                    k = D.candle(D.at(x.d))
                    v, pv, _ = x.moments()
                    self.assertAlmostEqual(v / k.v, 1.0, places=5)
                    self.assertGreaterEqual(vap.edge(x.lo + 1) * 1.0001, k.l)                # le volume est entre le plus bas et le plus haut du jour
                    self.assertLessEqual(vap.edge(x.lo + len(x.q) - 1) * 0.9999, k.h)
                    if k.q:
                        self.assertAlmostEqual(pv / v / (k.q / k.v), 1.0, delta=0.004)       # même prix moyen que la bougie

    def test_hours_before_binance_agree_with_the_days(self):
        L = self.L["BTCUSDT"]
        self.assertEqual(L.hours_end(), ms(2020, 1, 1))
        for y in (2012, 2016, 2019):
            days = {k.t: k for k in L.candles(ms(y, 3, 1), ms(y, 4, 1))}
            hours = resample(L.hours(ms(y, 3, 1), ms(y, 4, 1)), DAY)
            self.assertEqual(len(hours), len(days))
            for k in hours:
                d = days[k.t]
                self.assertEqual((k.o, k.h, k.l, k.c), tuple(round(x, 5) for x in (d.o, d.h, d.l, d.c)))
                self.assertAlmostEqual(k.v / d.v, 1.0, delta=0.001)

    def test_the_other_two_since_their_first_day(self):
        self.assertEqual(lh.iso(self.L["PUMPUSDT"].first_day()), "2025-07-10")                 # jamais l'autre jeton qui portait ce nom
        self.assertLess(self.L["PUMPUSDT"].days.h[0], 0.02)
        self.assertTrue(lh.iso(self.L["SOLUSDT"].first_day()).startswith("2020-09"))

    def test_recent_readings(self):
        rec = recentpack.Recent()
        for s in ("BTCUSDT", "SOLUSDT", "PUMPUSDT"):
            for market in ("perp", "spot"):
                days = rec.sizes(market, s)
                self.assertGreaterEqual(len(days), 85, (s, market))
                self.assertTrue(all(len(v) == recentpack.SLOTS and sum(v) > 0 for v in days.values()))
            p5, d5 = rec.oi(s, "oi5")
            p1, d1 = rec.oi(s, "oi1h")
            self.assertGreaterEqual(len(d5), 175)
            self.assertGreater(len(p5), 0.97 * 288 * len(d5))
            self.assertGreater(len(d1), len(d5))
            self.assertTrue(all(v > 0 for v in p1.series()[1]))
        self.assertEqual(rec.sizes("perp", "DOGEUSDT"), {})
        self.assertEqual(rec.oi("DOGEUSDT"), (None, set()))
        self.assertIsNotNone(recentpack.Recent(ROOT / "absent.pack").error)


class VolumeAtPriceTest(unittest.TestCase):
    """Volume échangé à chaque prix, jour par jour."""

    @classmethod
    def setUpClass(cls):
        cls.w = World(ms(2026, 3, 2), ms(2026, 3, 5))
        cls.d = ms(2026, 3, 3) // DAY
        cls.a, cls.b = cls.d * DAY, (cls.d + 1) * DAY
        cls.fp = cls.w.print_of(cls.a, cls.b)
        cls.candle, cls.x = cls.w.day(cls.d)
        cls.ex = vap.exact_day(cls.d, cls.fp)

    def test_nothing_is_lost(self):
        total = sum(q for _, _, q, _ in self.w.trades(self.a, self.b))
        self.assertAlmostEqual(self.candle.v, total, places=4)
        self.assertAlmostEqual(sum(v for _, v, _ in self.x.cells()), total, delta=total * 1e-9)
        for step in (50.0, 100.0, 7.0):
            s = vap.total([self.x])
            k0, vol, buy, known = vap.linear_rows(s, step)
            self.assertAlmostEqual(sum(vol), total, delta=total * 1e-6)
            _, v2, _, _ = vap.log_rows(s, 12)
            self.assertAlmostEqual(sum(v2), total, delta=total * 1e-6)
            self.assertAlmostEqual(sum(buy) / sum(known), self.candle.tb / total, delta=0.01)        # part des acheteurs

    def test_exact_day_is_the_transactions_themselves(self):
        self.assertAlmostEqual(self.ex.v, self.candle.v, places=4)
        for step in (10.0, 50.0):
            hand = hand_rows(self.w.trades(self.a, self.b), step)
            k0, n = min(hand), max(hand) - min(hand) + 1
            vol, buy = [0.0] * n, [0.0] * n
            self.ex.add_rows(k0, n, step, vol, buy)
            for k, v in hand.items():
                self.assertAlmostEqual(vol[k - k0], v, delta=1e-4 * self.ex.v, msg=(step, k))
            self.assertEqual(k0 + max(range(n), key=vol.__getitem__), max(hand, key=hand.get))         # donc le même POC
        v, pv, p2v = self.ex.moments()
        self.assertAlmostEqual(pv / v, self.candle.q / self.candle.v, delta=0.5)
        a, b = vp.Profile(), vp.Profile()
        self.ex.add_profile(a)
        self.fp.add_profile(self.a, self.b, b)
        self.assertEqual((a.lo, a.hi), (b.lo, b.hi))
        self.assertLess(max(abs(a.bins.get(i, 0) - b.bins.get(i, 0)) for i in range(a.lo, a.hi + 1)), 1e-3 * self.ex.v)

    def test_an_incomplete_day_is_never_exact(self):
        f = self.w.print_of(self.a, self.b - 60_000)
        self.assertIsNone(vap.exact_day(self.d, f))

    def test_long_sums_give_the_same_profile(self):
        """Somme gardée au serré (freeze) puis recopiée, et somme d'une seule traite : mêmes niveaux."""
        days = [self.w.day(self.d + i)[1] for i in (-1, 0, 1)]
        s = vap.total(days)
        t = vap.Sum(days[1].lo, len(days[1].q))
        for x in (days[1], days[0], days[2]):
            t.room(x.lo, x.lo + len(x.q) - 1)
            t.add(x)
        t = t.freeze().copy()
        a, b = vap.profile(s, 100), vap.profile(t, 100)
        for k in ("poc", "vah", "val", "step", "hvn", "lvn"):
            self.assertEqual(a[k], b[k])
        self.assertAlmostEqual(a["volume"], sum(x.v for x in days), delta=1e-3)
        self.assertEqual(a["days"], 3)

    def test_whole_history_levels_do_not_depend_on_the_scale(self):
        """Échelle des prix normale ou logarithmique : les niveaux affichés sont les mêmes."""
        s = vap.total([x for _, x in old_days(100, 40, 300.0)] + [x for _, x in old_days(200, 40, 3_000.0, vol=900)])
        a, b = vap.long_profile(s, 300, False), vap.long_profile(s, 300, True)
        for k in ("poc", "vah", "val", "hvn", "lvn", "high", "low"):
            self.assertEqual(a[k], b[k])
        self.assertIsNone(a["ratio"])
        self.assertIsNone(b["step"])


class LongHistoryTest(unittest.TestCase):
    """Le fichier livré se complète tout seul, un jour fini à la fois."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.w = World(ms(2026, 3, 2), ms(2026, 3, 9, 1))
        self.d = ms(2026, 3, 5) // DAY                                           # dernier jour livré : le 5 mars ; aujourd'hui : le 9
        make_pack(self.tmp / "packs", self.w, self.d, old_days(self.w.start // DAY - 400, 400), exact=2)

    def open(self):
        return lh.LongHistory("BTCUSDT", self.tmp / "local", packs=self.tmp / "packs")

    def day(self, d):
        return self.w.minutes(d * DAY, (d + 1) * DAY)

    def test_days_are_added_and_found_again(self):
        L = self.open()
        self.assertEqual((L.last_day(), L.missing(self.w.now)), (self.d, [self.d + 1, self.d + 2, self.d + 3]))
        self.assertFalse(L.grow(self.d + 2, self.day(self.d + 2)))                              # pas de trou : le jour d'avant manque encore
        self.assertFalse(L.grow(self.d + 1, self.day(self.d + 1)[:-1]))                         # il manque une minute : pas rangé
        n = L.stamp
        self.assertTrue(L.grow(self.d + 1, self.day(self.d + 1)))
        self.assertTrue(L.grow(self.d + 2, self.day(self.d + 2)))
        self.assertGreater(L.stamp, n)
        again = self.open()                                                                    # le terminal redémarre
        self.assertEqual(again.last_day(), self.d + 2)
        k = again.candles((self.d + 1) * DAY, (self.d + 2) * DAY)[0]
        o = self.w.day(self.d + 1)[0]
        self.assertEqual((k.o, k.h, k.l, k.c), (o.o, o.h, o.l, o.c))
        self.assertAlmostEqual(k.v, o.v, delta=o.v * 1e-6)
        self.assertEqual(again.day(self.d + 1).q, L.day(self.d + 1).q)

    def test_a_power_cut_only_costs_one_day(self):
        L = self.open()
        for d in (self.d + 1, self.d + 2):
            L.grow(d, self.day(d))
        p = L.path
        text = p.read_text(encoding="utf-8")
        p.write_text(text[:-90], encoding="utf-8")                                            # coupure au milieu de l'écriture du dernier jour
        again = self.open()
        self.assertEqual(again.last_day(), self.d + 1)
        self.assertTrue(again.grow(self.d + 2, self.day(self.d + 2)))
        self.assertEqual(self.open().last_day(), self.d + 2)

    def test_a_damaged_line_in_the_middle_is_repaired_once(self):
        """Une ligne abîmée au milieu du fichier : son jour et les suivants sont redemandés UNE fois et écrits plus bas ; ensuite, chaque démarrage
        retrouve tout (avant, la lecture s'arrêtait là, et les mêmes jours étaient retéléchargés à chaque démarrage)."""
        L = self.open()
        for d in range(self.d + 1, self.d + 4):
            L.grow(d, self.day(d))
        first, *rest = L.path.read_text(encoding="utf-8").splitlines(True)
        L.path.write_text(first[:60] + "\n" + "".join(rest), encoding="utf-8")
        again, asked = self.open(), []
        self.assertEqual(again.last_day(), self.d)
        while again.step(self.w.now, [], lambda a, b: asked.append(a // DAY) or self.w.minutes(a, b + 1)):
            pass
        self.assertEqual((again.last_day(), asked), (self.d + 3, [self.d + 1, self.d + 2, self.d + 3]))
        for _ in range(2):
            L = self.open()
            self.assertEqual((L.last_day(), L.missing(self.w.now), L.day(self.d + 2).q), (self.d + 3, [], again.day(self.d + 2).q))

    def test_exact_days_stay_few_in_memory(self):
        """Le détail à la transaction près n'est gardé que pour les derniers jours, y compris quand il arrive avant la bougie du jour."""
        with mock.patch.object(lh, "KEEP_EXACT", 1):
            L = self.open()
            for d in range(self.d + 1, self.d + 4):
                self.assertTrue(L.offer(d, self.w.print_of(d * DAY, (d + 1) * DAY)))
                self.assertTrue(L.grow(d, self.day(d)))
            self.assertEqual((sorted(L.fine), L.day(self.d + 1).x), ([self.d + 2, self.d + 3], True))

    def test_a_day_appears_all_at_once(self):
        """Le numéro du jour est rangé en dernier : une autre tâche qui lit au même instant voit la journée entière, ou pas encore."""
        D, order = lh.Days(), []
        for k in D.COLS:
            setattr(D, k, SimpleNamespace(append=lambda x, k=k: order.append(k)))
        D.append(1, 2, 3.0, 4.0, 5.0, 6.0, 7.0)
        self.assertEqual((sorted(order), order[-1]), (sorted(D.COLS), "d"))

    def test_background_task_uses_memory_first(self):
        """Une journée déjà en mémoire ne demande rien à Binance ; sinon une seule requête ; une panne est réessayée plus tard."""
        L, asked = self.open(), []

        def fetch(a, b):
            asked.append(lh.iso(a // DAY))
            return self.w.minutes(a, b + 1)
        mem = self.w.minutes((self.d + 1) * DAY, self.w.now)
        self.assertTrue(L.step(self.w.now, mem, fetch))
        self.assertEqual((L.last_day(), asked), (self.d + 1, []))
        L.step(self.w.now, [], fetch)
        self.assertEqual((L.last_day(), asked), (self.d + 2, [lh.iso(self.d + 2)]))
        self.assertFalse(L.step(self.w.now, [], lambda a, b: self.w.minutes(a, b + 1)[:900]))     # réponse incomplète : pas rangée, dite, et redemandée plus tard
        self.assertIn("incomplète", L.error)
        self.assertFalse(L.step(self.w.now, [], fetch))
        self.assertEqual(len(asked), 1)                                                         # pas tout de suite
        L._due = 0.0
        L.step(self.w.now, [], fetch)
        self.assertEqual((L.last_day(), L.error, L.missing(self.w.now)), (self.d + 3, None, []))
        self.assertFalse(L.step(self.w.now, [], fetch))

    def test_a_day_without_any_trade_is_skipped(self):
        L = self.open()
        L.step(self.w.now, [], lambda a, b: [])
        self.assertEqual(L.next_day(), self.d + 2)
        self.assertEqual(self.open().next_day(), self.d + 2)                                    # et on s'en souvient

    def test_every_transaction_replaces_the_minutes(self):
        """Dès que toutes les transactions d'une journée sont là, son volume à chaque prix devient exact."""
        L, d = self.open(), self.d + 1
        self.assertTrue(L.grow(d, self.day(d)))
        self.assertEqual((L.day(d).x, L.wants(d), L.exacts(d, d + 1)), (False, True, {}))
        self.assertFalse(L.offer(d, self.w.print_of(d * DAY, (d + 1) * DAY - 1000)))            # il manque une seconde
        n = L.stamp
        self.assertTrue(L.offer(d, self.w.print_of(d * DAY, (d + 1) * DAY)))
        self.assertGreater(L.stamp, n)
        for q in (L, self.open()):
            self.assertTrue(q.day(d).x)
            self.assertFalse(q.wants(d))
            hand = hand_rows(self.w.trades(d * DAY, (d + 1) * DAY), 10.0)
            k0, m = min(hand), max(hand) - min(hand) + 1
            vol, buy = [0.0] * m, [0.0] * m
            q.exacts(d, d + 1)[d].add_rows(k0, m, 10.0, vol, buy)
            self.assertEqual(k0 + max(range(m), key=vol.__getitem__), max(hand, key=hand.get))
        self.assertEqual(self.open().last_day(), d)                                             # deux lignes pour un même jour : compté une fois

    def test_transactions_that_do_not_match_the_day_are_refused(self):
        L, d = self.open(), self.d + 1
        L.grow(d, self.day(d))
        f = self.w.print_of(d * DAY, (d + 1) * DAY)
        f.add(self.day(d)[0].c, L.days.v[-1] * 0.02, True, d * DAY + 1000)                       # 2 % de trop : quelque chose ne va pas
        self.assertFalse(L.offer(d, f))
        self.assertAlmostEqual(L.odd[d], 2.0, delta=0.01)
        self.assertFalse(L.wants(d))
        self.assertEqual(L.status()["odd"], {lh.iso(d): L.odd[d]})

    def test_transactions_that_come_first_wait_for_the_day(self):
        L, d = self.open(), self.d + 1
        self.assertTrue(L.offer(d, self.w.print_of(d * DAY, (d + 1) * DAY)))
        self.assertEqual(L.last_day(), self.d)
        L.grow(d, self.day(d))
        self.assertTrue(L.day(d).x)

    def test_an_update_that_already_has_the_days(self):
        """Mise à jour : le nouveau fichier contient les jours ajoutés ici : rien ne compte deux fois."""
        L = self.open()
        for d in (self.d + 1, self.d + 2):
            L.grow(d, self.day(d))
        before = L.total(self.w.start // DAY, self.d + 3).total
        make_pack(self.tmp / "packs", self.w, self.d + 1, old_days(self.w.start // DAY - 400, 400))
        L = self.open()
        self.assertEqual((L.last_day(), sorted(L.local)), (self.d + 2, [self.d + 2]))
        self.assertAlmostEqual(L.total(self.w.start // DAY, self.d + 3).total, before, delta=before * 1e-6)

    def test_relative_activity(self):
        """Un jour ordinaire pèse 1 quelle que soit son époque ; un jour deux fois plus actif pèse 2. En pièces, l'ancienne bourse écraserait tout."""
        first = self.w.start // DAY - 400
        make_pack(self.tmp / "packs", self.w, self.d, old_days(first, 400, vol=1_000_000.0, busy={200}))
        L = self.open()
        w = L.weight("rel")
        self.assertIsNone(L.weight("coin"))
        self.assertAlmostEqual(w(L.day(first + 100)), 1.0, delta=0.01)
        self.assertAlmostEqual(w(L.day(first + 200)), 2.0, delta=0.02)
        s = L.total(first, self.d + 1, "rel")
        self.assertAlmostEqual(s.total, 401 + 4, delta=1.5)                                     # 400 jours (dont un double) + 4 jours du monde
        self.assertGreater(L.total(first, self.d + 1).total, 4e8)
        a = L.total(first, self.d + 1, "rel")
        a.vol[0] += 1e9                                                                        # la copie rendue ne touche pas celle gardée
        self.assertAlmostEqual(L.total(first, self.d + 1, "rel").total, s.total)
        self.assertLess(max(L.total(first, self.d + 1, "rel").vol), 1e6)

    def test_keeper_fills_everything(self):
        L = self.open()
        m = SimpleNamespace(ready=True, store=SimpleNamespace(m1=self.w.minutes((self.d + 3) * DAY, self.w.now)), fp=self.w.print_of((self.d + 2) * DAY, self.w.now - self.w.now % M5))
        asked = []
        k = lh.LongKeeper({"BTCUSDT": L}, lambda s: m, lambda s, a, b: asked.append((s, a // DAY)) or self.w.minutes(a, b + 1), self.w.now_ms)
        while k.turn():
            pass
        self.assertEqual(asked, [("BTCUSDT", self.d + 1), ("BTCUSDT", self.d + 2)])              # le dernier jour était en mémoire
        self.assertEqual([L.day(self.d + i).x for i in (1, 2, 3)], [False, True, True])         # et les jours dont on a toutes les transactions sont exacts


class PointsTest(unittest.TestCase):
    """Relevés à pas régulier : se comportent comme le dictionnaire qu'ils remplacent, avec dix fois moins de mémoire."""

    def test_like_a_dictionary(self):
        rnd, p, d = random.Random(4), Points(M5), {}
        for _ in range(4_000):
            t = 1_790_000_100_000 // M5 * M5 + rnd.randint(-3_000, 3_000) * M5 + (rnd.random() < 0.01) * 1_000
            v = rnd.uniform(1, 9)
            p.put(t, v)
            d[t] = v
            q = t + rnd.randint(-3, 3) * M5
            self.assertEqual(p.get(q), d.get(q))
        self.assertEqual((len(p), dict(p.items()), list(p)), (len(d), d, sorted(d)))
        self.assertEqual(p.first(), min(d))
        lo = sorted(d)[len(d) // 2]
        self.assertEqual(p.series(lo), ([t for t in sorted(d) if t >= lo], [d[t] for t in sorted(d) if t >= lo]))
        c = Points(M5, p)
        c.put(min(d) - M5, 5.0)
        self.assertNotIn(min(d) - M5, p)                                                       # une copie est une copie
        with self.assertRaises(KeyError):
            p[1]
        self.assertEqual((len(Points(M5)), Points(M5).first(), list(Points(M5))), (0, None, []))

    def test_packed_readings_come_back_exact(self):
        rnd, t0 = random.Random(5), 1_790_000_000_000 // DAY * DAY
        ts = [t0 + i * M5 for i in range(3_000) if i % 41 != 7]                                 # avec des trous
        vs = [round(80_000 + rnd.uniform(-900, 900), 3) for _ in ts]
        blob, meta = recentpack.pack_points(ts, vs, M5, [t0 // DAY])
        p, days = recentpack.unpack_points(lh.unpack_columns(blob), meta)
        self.assertEqual((p.series(), days), ((ts, vs), {t0}))
        with self.assertRaises(ValueError):
            recentpack.pack_points([t0, t0 + M5 + 1], [1.0, 2.0], M5, [])

    def test_shipped_days_are_not_downloaded(self):
        """Installation neuve : les jours livrés avec le terminal ne sont pas demandés à Binance."""
        now = ms(2026, 6, 30, 6)
        days = [now // DAY * DAY - i * DAY for i in range(1, 21)]
        pts = Points(M5)
        for d in days[4:]:
            for i in range(288):
                pts.put(d + i * M5, 100.0 + i)
        asked = []

        def http(url, *a, **k):
            asked.append(url)                                                                   # archive pas encore publiée : None
        with tempfile.TemporaryDirectory() as tmp:
            a = OiArchive("BTCUSDT", tmp, 20, now=lambda: now / 1000, http_bytes=http, seed=(pts, set(days[4:])))
            self.assertEqual(a.points().get(days[10] + 5 * M5), 105.0)
            a.fetch()
            miss = {u[-14:-4] for u in asked}
            self.assertEqual(miss, {lh.iso(d // DAY) for d in days[:4]})                        # seulement les quatre jours plus récents que le fichier
            sizes = {d: array("I", [7] * recentpack.SLOTS) for d in days[4:]}
            h = SizeHistory("BTCUSDT", "perp", tmp, 20, minute=None, fetch=http, now_ms=lambda: now, pause=0, seed=lambda: sizes)
            h.load()
            self.assertEqual(h.done & set(days), set(days[4:]))


class PeriodsTest(unittest.TestCase):
    """Un seul POC par période : le trait, le profil dessiné et le calcul à la main donnent le même prix."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        tmp = Path(cls.dir.name)
        cls.now = ms(2026, 3, 11, 9, 30)                                             # mercredi 11 mars, 09 h 30 UTC
        cls.w = World(ms(2025, 12, 1), cls.now, seed=11)
        cls.today = cls.now // DAY
        old = old_days(ms(2024, 6, 1) // DAY, ms(2025, 12, 1) // DAY - ms(2024, 6, 1) // DAY)
        hours = [Candle(ms(2024, 6, 1) + i * H1, 300.0, 303.0, 297.0, 300.0, 41.7, 0.0, 41.7 * 300) for i in range(24 * 5)]
        make_pack(tmp / "packs", cls.w, cls.today - 1, old, exact=45, hours=hours)
        cls.m = cls.market(Config(symbols=("BTCUSDT",), source="simulated", data_dir=str(tmp)), tmp)
        cls.h1 = cls.m.store.h1

    @classmethod
    def market(cls, cfg, tmp, days=9):
        svc = Service(cls.w, cfg)
        m = svc.markets["BTCUSDT"]
        m.long = lh.LongHistory("BTCUSDT", None, packs=tmp / "packs")
        cls.fp = cls.w.print_of((cls.today - days) * DAY, cls.now - cls.now % M1)
        m.trades = SimpleNamespace(fp=cls.fp, status=lambda: {})
        m.update()
        m.ready, cls.svc = True, svc
        return m

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def hand(self, a, b, step):
        r = hand_rows(self.w.trades(a, b), step)
        return hand_levels(r, step), sum(r.values())

    def same(self, p, hand, msg=None):
        """V72 : POC, haut et bas de la zone de valeur, au centième de ligne près."""
        for k in ("poc", "vah", "val"):
            self.assertAlmostEqual(p[k], hand[k], delta=0.01 * p["step"], msg=(msg, k))

    def test_the_lines_are_the_drawn_profile(self):
        """POC du jour, de la semaine, du mois et de l'année, en cours et précédents : trait = profil dessiné, au centime."""
        for kind in ("D", "W", "M", "Y"):
            snap = self.m.trackers[kind].snapshot(self.m.store.forming_h1())
            got = self.m._fine_vp(kind, snap)
            cur = self.m.extra_profile("Y") if kind == "Y" else self.m.session_profile(kind)
            self.assertEqual({k: got["cur"][k] for k in ("poc", "vah", "val")}, {k: cur[k] for k in ("poc", "vah", "val")}, kind)
            if kind in ("M", "Y"):
                prev = self.m.extra_profile("P" + kind)
                self.assertEqual({k: got["prev"][k] for k in ("poc", "vah", "val")}, {k: prev[k] for k in ("poc", "vah", "val")}, kind)

    def test_poc_and_volume_by_hand(self):
        """Contre un calcul transaction par transaction : jour en cours, semaine en cours, mois en cours (l'empreinte n'en garde que neuf jours)."""
        d0 = self.today * DAY
        for kind, a in (("D", d0), ("W", ms(2026, 3, 9)), ("M", ms(2026, 3, 1))):
            p = self.m.session_profile(kind)
            at, v = self.hand(a, self.now, p["step"])
            self.same(p, at, kind)
            self.assertAlmostEqual(p["volume"], v, delta=v * 1e-3, msg=kind)
            self.assertEqual(p["start"], a)
        pm = self.m.extra_profile("PM")
        at, v = self.hand(ms(2026, 2, 1), ms(2026, 3, 1), pm["step"])
        self.assertAlmostEqual(pm["volume"], v, delta=v * 1e-3)
        for k in ("poc", "vah", "val"):
            self.assertAlmostEqual(pm[k], at[k], delta=0.01 * (pm["high"] - pm["low"]), msg=k)      # février n'est exact qu'en partie : à 1 % de sa hauteur près

    def test_previous_day_and_virgin_pocs(self):
        """La veille et l'avant-veille : le POC « vierge » d'un jour est le POC de ce jour-là, sur les mêmes lignes."""
        ref = self.m._bars_profile((self.today - 1) * DAY, self.today * DAY)
        at, v = self.hand((self.today - 1) * DAY, self.today * DAY, ref["step"])
        self.same(ref, at)
        self.assertAlmostEqual(self.m.period_poc((self.today - 1) * DAY, self.today * DAY)[0], ref["poc"], places=6)
        self.assertTrue(self.m.period_poc((self.today - 1) * DAY, self.today * DAY)[1])
        self.assertIsNone(self.m.period_poc(self.today * DAY, (self.today + 1) * DAY))         # aujourd'hui n'est pas fini
        self.assertIsNone(self.m.period_poc((self.today - 1) * DAY + H1, self.today * DAY))
        closed = self.m.store.closed_h1()
        for x in self.m.naked_list("D"):
            self.assertAlmostEqual(x["poc"], self.m.period_poc(x["t_end"] - DAY, x["t_end"])[0], places=6)
            self.assertFalse(any(k.l <= x["poc"] <= k.h for k in closed if k.t >= x["t_end"]))
            self.assertLessEqual(x["t_end"], (self.today - 1) * DAY)

    def test_without_the_pack_the_levels_stay_close(self):
        """Une paire sans fichier livré : mêmes périodes, sur ses bougies de 5 minutes et d'une heure."""
        long, trades = self.m.long, self.m.trades
        try:
            ref = {k: self.m.session_profile(k) for k in ("D", "W", "M")}
            self.m.long = self.m.trades = None
            for kind in ("D", "W", "M"):
                p = self.m.session_profile(kind)
                self.assertAlmostEqual(p["volume"], ref[kind]["volume"], delta=ref[kind]["volume"] * 1e-3)
                self.assertLessEqual(abs(p["poc"] - ref[kind]["poc"]), 0.35 * (p["high"] - p["low"]))
        finally:
            self.m.long, self.m.trades = long, trades
            self.m._sess.clear()

    def test_chart_goes_back_to_the_first_day(self):
        cs = self.m.chart_candles("1d")
        self.assertEqual((cs[0].t, cs[-1].t), (ms(2024, 6, 1), self.today * DAY))
        self.assertEqual([k.t for k in cs], list(range(cs[0].t, cs[-1].t + 1, DAY)))
        ref = resample(self.w.minutes(self.w.start, self.today * DAY), DAY)
        got = {k.t: k for k in cs}
        for k in ref:
            g = got[k.t]
            self.assertEqual((g.o, g.h, g.l, g.c), (k.o, k.h, k.l, k.c))
            self.assertAlmostEqual(g.v, k.v, delta=k.v * 1e-6)
        wk = self.m.chart_candles("1w")
        self.assertEqual(wk[-1].t, ms(2026, 3, 9))
        self.assertAlmostEqual(sum(k.v for k in wk), sum(k.v for k in cs), delta=1e-3 * sum(k.v for k in cs))
        self.assertEqual(self.m.perp_candles("1d")[0].t, self.w.start)                          # delta, intérêt ouvert, VWAP : pas avant le perpétuel
        h = self.m.history("1d")
        self.assertEqual([n for _, n in h["src"]], ["Bitstamp", "Binance perpétuel"])
        self.assertEqual(h["from"] * 1000, ms(2024, 6, 1))

    def test_macro_measures_use_the_whole_history(self):
        """Vent macro, moteurs, régimes, peur et avidité : le bitcoin depuis le premier jour connu, plus seulement les bougies d'une heure."""
        px = self.svc._btc_long({})
        self.assertEqual((px[0], px[-1]), ((ms(2024, 6, 1), 300.0), (self.today * DAY, self.m.store.h1[-1].c)))
        self.assertEqual([t for t, _ in px], list(range(px[0][0], px[-1][0] + 1, DAY)))
        cut = self.m.store.h1[0].t
        close = {}
        for k in self.w.minutes(cut, self.today * DAY):
            close[k.t // DAY * DAY] = k.c
        self.assertEqual({t: c for t, c in px if cut <= t < self.today * DAY}, close)
        with mock.patch.object(macroweek, "drivers_study", return_value={"ready": True}) as d, mock.patch.object(macroweek, "wind_study", return_value={"ready": True}) as w, \
                mock.patch.object(macroview, "regime_study", return_value={"ready": True}) as r:
            self.svc._drivers_study({"fred": {}}, self.now), self.svc._wind_study({"fred": {}}, self.now), self.svc._regime_study({"fred": {}}, self.now)
        self.assertEqual([m.call_args.args[1][0][0] for m in (d, w, r)], [ms(2024, 6, 1)] * 3)

    def test_older_candles_page_by_page(self):
        """En remontant le graphique : jour après jour jusqu'au début, sans trou ni doublon ; les petites unités viennent de Binance."""
        seen, before = [], self.now
        while True:
            r = self.svc.get_bars("BTCUSDT", "1d", before, 200)
            seen = r["candles"] + seen
            if not r["more"]:
                break
            before = r["candles"][0][0] * 1000
        self.assertEqual([c[0] for c in seen], [t // 1000 for t in range(ms(2024, 6, 1), self.today * DAY + 1, DAY)])
        self.w.calls.clear()
        r = self.svc.get_bars("BTCUSDT", "5m", ms(2025, 12, 20), 300)
        self.assertEqual((len(r["candles"]), r["candles"][-1][0] * 1000, r["error"]), (300, ms(2025, 12, 20) - M5, None))
        self.assertEqual(len(self.w.calls), 1)                                                 # une seule demande
        r = self.svc.get_bars("BTCUSDT", "4h", ms(2024, 6, 4), 60)                              # avant les perpétuels : bougies d'une heure livrées
        self.assertEqual(r["candles"][0][0] * 1000, ms(2024, 6, 1))
        self.assertEqual((len(r["candles"]), r["more"]), (18, False))
        with self.assertRaises(KeyError):
            self.svc.get_bars("BTCUSDT", "7m", self.now)
        with self.assertRaises(KeyError):
            self.svc.get_bars("ETHUSDT", "1d", self.now)

    def test_whole_history_profile(self):
        """« Tout l'historique » : chaque époque compte selon son activité ; en dollars, l'ancienne bourse disparaît."""
        rel = self.svc.get_profiles("BTCUSDT", ["A"])["profiles"]["A"]
        usd = self.svc.get_profiles("BTCUSDT", ["A"], "usd")["profiles"]["A"]
        self.assertEqual((rel["count"], usd["count"], rel["start"]), ("rel", "usd", ms(2024, 6, 1)))
        self.assertIsNone(rel["volume"])                                                       # une activité relative n'est pas une quantité
        self.assertLess(rel["poc"], 400)                                                       # 548 jours autour de 300 $ contre 101 vers 50 000 $
        self.assertGreater(usd["poc"], 40_000)
        lin, log = rel, self.svc.get_profiles("BTCUSDT", ["A"], "rel", True)["profiles"]["A"]
        self.assertEqual([lin[k] for k in ("poc", "vah", "val")], [log[k] for k in ("poc", "vah", "val")])
        self.assertEqual((rel["high"], rel["low"]), (max(k.h for k in self.w.minutes(self.w.start, self.now) if k.t + M1 <= self.now), 300.0 * 0.99))

    def test_chosen_windows_before_the_hourly_candles(self):
        """Un profil « 2 ans » commence avant les bougies d'une heure en mémoire : lu dans le fichier livré, jours entiers."""
        self.m.vp_cfg = {"specs": [{"kind": "rolling", "days": 600}, {"kind": "rolling", "days": 30}], "anchors": []}
        ps = self.m.vp_profiles("1d")
        self.assertEqual(len(ps), 2)
        self.assertEqual(ps[0]["t0"] % DAY, 0)
        self.assertLess(ps[0]["t0"], self.w.start)
        v = sum(k.v for k in self.w.minutes(ps[1]["start"], ps[1]["end"]))
        self.assertAlmostEqual(ps[1]["volume"], v, delta=0.02 * v)

    def test_rows_in_dollars(self):
        """Lignes de même hauteur en dollars, d'un pas rond, comme sur TradingView ; avant, elles étaient égales en pourcentage."""
        for days in (3, 60):                                                                   # au pas fin (jusqu'à 45 jours) et au-delà
            a = self.now - days * DAY
            p = vpx.build(self.h1, a, self.now)
            hs = {round(b[0] - a[0], 6) for a, b in zip(p["rows"], p["rows"][1:])}
            self.assertEqual(hs, {p["step"]})
            self.assertEqual(p["step"], sessionvp.nice_step(p["step"]))
            z = p["pocZone"]                                                                   # V72 : le POC est le milieu de la zone la plus échangée, haute de 4 % du profil
            self.assertAlmostEqual(p["poc"], sum(z) / 2, places=6)
            self.assertAlmostEqual((z[1] - z[0]) / p["step"], 0.04 * len(p["rows"]), delta=0.51)
            inside = lambda a, b: sum(r[1] for r in p["rows"] if a - 1e-6 <= r[0] and r[0] + p["step"] <= b + 1e-6)
            self.assertTrue(all(inside(*z) >= inside(r[0], r[0] + z[1] - z[0]) * (1 - 1e-6) for r in p["rows"]))
            self.assertAlmostEqual(sum(r[1] for r in p["rows"]), p["volume"], delta=1e-3 * p["volume"])
        p = {"step": 1.0, "poc": 5.5, "vah": 8, "val": 2, "hvn": [[5, 6, 1], [1, 3, 1], [8, 9, 1]], "rows": [[i, v, None] for i, v in enumerate([1, 4, 7, 1, 2, 9, 3, 2, 5, 1])]}
        self.assertEqual(sessionvp.levels_of(p, 2), {"poc": 5.5, "vah": 8, "val": 2, "hvn": [2.5, 8.5]})     # pas celui du POC, le plus gros d'abord
        self.assertIsNone(sessionvp.levels_of(None))

    def test_first_minutes_of_a_period(self):
        """00 h 20 : l'ouverture est celle du jour, la clôture précédente celle d'hier. Avant, la première heure les montrait avec un jour de retard."""
        now, self.w.now = self.w.now, self.today * DAY + 20 * M1
        try:
            tmp = Path(self.dir.name)
            svc = Service(self.w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=str(tmp)))
            m = svc.markets["BTCUSDT"]
            m.update()
            p = m.session_profile("D")
            day = self.w.minutes(self.today * DAY, self.today * DAY + M1)[0]
            self.assertEqual((p["open"], p["prevClose"]), (day.o, self.w.minutes(self.today * DAY - M1, self.today * DAY)[0].c))
        finally:
            self.w.now = now


class TpoTest(unittest.TestCase):
    def test_first_session_is_whole_or_absent(self):
        """La plus ancienne séance commençait parfois avant les bougies : plus haut, plus bas et POC faux. Elle n'est plus montrée."""
        w = World(ms(2026, 3, 2), ms(2026, 3, 8, 12), seed=5)
        now, bars = w.now, [k for k in w.big["5m"] if ms(2026, 3, 3, 7) <= k.t < w.now]
        r = tpo.sessions(bars, "D", now, n=10)["sessions"]
        self.assertEqual(r[0]["start"], ms(2026, 3, 4))
        for s in r[:-1]:
            day = [k for k in bars if s["start"] <= k.t < s["start"] + DAY]
            self.assertEqual((s["high"], s["low"]), (max(k.h for k in day), min(k.l for k in day)))

    def test_listing_month_stays(self):
        """Une paire cotée en cours de mois : son premier mois est complet, même s'il ne commence pas le 1er."""
        born = ms(2026, 3, 10)
        w = World(born, ms(2026, 5, 10), seed=6)
        bars = [k for k in w.big["1h"] if k.t < w.now]
        self.assertEqual(tpo.sessions(bars, "M", w.now)["sessions"][0]["start"], ms(2026, 4, 1))
        self.assertEqual(tpo.sessions(bars, "M", w.now, born=born)["sessions"][0]["start"], ms(2026, 3, 1))
        self.assertEqual(listing.first_ms("PUMPUSDT"), ms(2025, 7, 10))

    def test_past_days_count_as_their_transactions(self):
        w = World(ms(2026, 3, 2), ms(2026, 3, 6), seed=7)
        d = ms(2026, 3, 4) // DAY
        bars = [k for k in w.big["5m"] if d * DAY <= k.t < (d + 1) * DAY]
        fp = w.print_of(d * DAY, (d + 1) * DAY)
        spec = tpo.KINDS["D"]
        a = tpo.profile(bars, d * DAY, (d + 1) * DAY, spec["bracket"], 25.0, fp=fp)
        b = tpo.profile(bars, d * DAY, (d + 1) * DAY, spec["bracket"], 25.0, past={d: vap.exact_day(d, fp)})
        self.assertEqual([r[:3] for r in a["rows"]], [r[:3] for r in b["rows"]])
        for x, y in zip(a["rows"], b["rows"]):
            self.assertAlmostEqual(x[3], y[3], delta=1e-3 * sum(r[3] for r in a["rows"]))


class ThreadsTest(unittest.TestCase):
    def test_reading_while_a_day_is_added(self):
        """La page lit l'historique pendant que la tâche de fond range un jour : jamais d'erreur, jamais de moitié de jour."""
        w = World(ms(2026, 3, 2), ms(2026, 3, 20))
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(tmp, w, ms(2026, 3, 4) // DAY)
            L, bad, stop = lh.LongHistory("BTCUSDT", None, packs=tmp), [], threading.Event()

            def read():
                try:
                    while not stop.is_set():
                        s = L.total(w.start // DAY, L.next_day())
                        if s.days < 3:
                            bad.append(s.days)
                        L.candles(0, 1 << 50)
                except Exception as e:
                    bad.append(repr(e))
            ts = [threading.Thread(target=read) for _ in range(2)]
            [t.start() for t in ts]
            for d in range(ms(2026, 3, 5) // DAY, ms(2026, 3, 19) // DAY):
                self.assertTrue(L.grow(d, w.minutes(d * DAY, (d + 1) * DAY)))
            stop.set()
            [t.join(20) for t in ts]
            self.assertEqual(bad, [])
            self.assertEqual(L.total(w.start // DAY, L.next_day()).days, 17)


if __name__ == "__main__":
    unittest.main()
