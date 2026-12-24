"""V71, première partie : les calculs du flux d'options (quant/optlab.py, engine/optstudy.py).

Tout est vérifié contre un marché inventé dont on connaît la réponse : delta, gamma et vega contre la variation du prix lui-même, les chances
contre la pente des prix d'options, la mesure « le flux annonce-t-il la suite ? » contre des séries où il l'annonce et d'autres où il ne dit rien.
`Bourse` (un Deribit inventé) sert aussi aux autres fichiers test_v71_*.py."""
from __future__ import annotations
import math
import random
import time
import unittest
from datetime import datetime, timezone

from engine import optstudy
from quant import optlab as ol
from quant import options as qo

DAY, HOUR = ol.DAY, ol.HOUR
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def ms(y, mo, d, h=0, mi=0, s=0) -> int:
    return int(datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp() * 1000)


NOW = ms(2026, 12, 24, 10)                                               # un jeudi, 10 h UTC


def nom(exp: int, k: float, kind: str) -> str:
    """« BTC-8JAN27-48000-P »."""
    d = datetime.fromtimestamp(exp / 1000, timezone.utc)
    return f"BTC-{d.day}{MON[d.month - 1]}{d.year % 100:02d}-{int(k)}-{kind}"


def smile(k: float, y: float) -> float:
    """Volatilité inventée : plus chère en dessous du prix, comme en vrai."""
    return 0.55 - 0.12 * k + 0.25 * k * k


def plat(k: float, y: float) -> float:
    return 0.60


class Bourse:
    """Deribit inventé : un carnet et des échanges dont on connaît tous les chiffres. S'emploie à la place de ingest.venues.Deribit."""

    def __init__(self, now: int = NOW, spot: float = 47_000.0, rate: float = 0.05, vol=smile, days=(1, 2, 8, 15, 36, 92, 183), width: float = 0.40, step: float = 1_000.0):
        self.now, self.spot, self.rate, self.vol = now, spot, rate, vol
        first = now // DAY * DAY + 8 * HOUR
        self.exp = [first + d * DAY for d in days]
        self.k = [i * step for i in range(int(spot * (1 - width) // step), int(spot * (1 + width) // step) + 1)]
        self.oi: dict = {}                                                # option -> intérêt ouvert (100 si rien n'est dit)
        self.trades: list = []
        self.seq: dict = {}
        self.marks: dict = {}
        self.calls: list = []                                             # demandes reçues
        self.page = 1000
        self.fail = None                                                  # exception à lever

    # ---------- prix ----------
    def fwd(self, exp: int, t=None, s=None) -> float:
        t = self.now if t is None else t
        return (s or self.spot) * math.exp(self.rate * qo.years(exp, t))

    def iv(self, exp, k, t=None, s=None) -> float:
        t = self.now if t is None else t
        return self.vol(math.log(k / self.fwd(exp, t, s)), qo.years(exp, t))

    def mark(self, exp, k, kind, t=None, s=None) -> float:
        """Prime en bitcoins."""
        t = self.now if t is None else t
        f = self.fwd(exp, t, s)
        return qo.price(kind, f, k, self.iv(exp, k, t, s), qo.years(exp, t)) / f

    # ---------- échanges ----------
    def hit(self, exp, k, kind, side, amount, t=None, s=None, **kw) -> dict:
        """Un échange de plus : `side` +1, le pressé achète ; -1, il vend."""
        t = self.now - 60_000 if t is None else t
        n = nom(exp, k, kind)
        self.seq[n] = self.seq.get(n, 0) + 1
        x = {"trade_seq": self.seq[n], "trade_id": str(10_000 + len(self.trades)), "timestamp": t, "price": round(self.mark(exp, k, kind, t, s), 4) or 0.0001, "mark_price": round(self.mark(exp, k, kind, t, s), 6),
             "iv": round(self.iv(exp, k, t, s) * 100, 2), "instrument_name": n, "index_price": round(s or self.spot, 2), "direction": "buy" if side > 0 else "sell",
             "contracts": amount, "amount": amount, **kw}
        self.trades.append(x)
        return x

    def rows(self) -> list:
        """La réponse de get_book_summary_by_currency."""
        out = []
        for e in self.exp:
            if e <= self.now:
                continue
            for k in self.k:
                for c in "CP":
                    n = nom(e, k, c)
                    vol = sum(x["amount"] for x in self.trades if x["instrument_name"] == n and self.now - DAY <= x["timestamp"] <= self.now)
                    out.append({"instrument_name": n, "mark_iv": self.iv(e, k) * 100, "underlying_price": self.fwd(e), "estimated_delivery_price": self.spot,
                                "open_interest": self.oi.get(n, 100.0), "mark_price": self.mark(e, k, c), "volume": vol})
        return out

    def _ask(self, *what):
        self.calls.append(what)
        if self.fail is not None:
            raise self.fail

    # ---------- les demandes du terminal ----------
    def book_summary(self, cur, kind):
        self._ask("book")
        return self.rows(), self.now

    def book(self, cur, kind="option", max_age=0.0):
        return self.book_summary(cur, kind)

    def _cut(self, L):
        L = sorted(L, key=lambda x: (x["timestamp"], x["trade_seq"]))
        return [dict(x) for x in L[:self.page]], len(L) > self.page

    def option_trades(self, cur, start, end):
        self._ask("trades", start, end)
        return self._cut([x for x in self.trades if max(start, self.now - DAY) <= x["timestamp"] <= end])

    def past_trades(self, cur, start, end):
        self._ask("day", start, end)
        return self._cut([x for x in self.trades if start <= x["timestamp"] <= end])

    def option_past(self, name, a, b):
        self._ask("seq", name, a, b)
        return self._cut([x for x in self.trades if x["instrument_name"] == name and a <= x["trade_seq"] <= b])

    def settlements(self, index, count):
        self._ask("marks")
        return dict(self.marks)

    def dvol(self, cur, start, end):
        self._ask("dvol")
        return [[d * DAY, 50, 52, 48, 50 + d % 7] for d in range(start // DAY, end // DAY + 1)]


def surface(vol=smile, **kw) -> ol.Surface:
    b = Bourse(vol=vol, **kw)
    return ol.Surface(ol.chain(b.rows(), b.now), b.now)


def jambe(b: Bourse, *a, **kw) -> dict:
    return ol.leg(b.hit(*a, **kw))


class ExposureTest(unittest.TestCase):
    """Ce à quoi un échange expose, contre la variation du prix de l'option."""

    def setUp(self):
        self.b = Bourse()
        self.basis = ol.Basis.of_chain(ol.chain(self.b.rows(), NOW), NOW)

    def test_delta_gamma_and_vega_are_the_real_variations_of_the_price(self):
        b, e = self.b, self.b.exp[4]
        for kind, k, side in (("C", 52_000, 1), ("P", 41_000, 1), ("C", 47_000, -1), ("P", 55_000, -1)):
            g = jambe(b, e, k, kind, side, 10.0, NOW)
            f, y, iv = b.fwd(e), qo.years(e, NOW), g["iv"]
            r = ol.risk(g, self.basis.ratio(e, NOW))
            usd = lambda s, v=iv: side * 10.0 * qo.price(kind, f * s / b.spot, k, v, y)
            h = 1.0                                                       # un dollar de plus ou de moins sur le Bitcoin
            self.assertAlmostEqual(r["delta"] / b.spot, (usd(b.spot + h) - usd(b.spot - h)) / (2 * h) * b.spot / f, delta=1e-4 * abs(r["delta"] / b.spot) + 1e-6)
            g1 = (usd(b.spot + 50) - 2 * usd(b.spot) + usd(b.spot - 50)) / 2500 * (b.spot / f) ** 2      # par dollar de prix à terme
            self.assertAlmostEqual(r["gamma"], g1 * f * f * 0.01, delta=2e-3 * abs(r["gamma"]))
            self.assertAlmostEqual(r["vega"], (usd(b.spot, iv + 0.005) - usd(b.spot, iv - 0.005)), delta=1e-3 * abs(r["vega"]))
            self.assertAlmostEqual(r["prem"], side * 10 * g["price"] * b.spot)
            self.assertEqual((r["gamma"] > 0, r["vega"] > 0), (side > 0, side > 0))       # acheter une option, c'est acheter du mouvement

    def test_each_family_bets_on_the_right_side(self):
        b, e = self.b, self.b.exp[2]
        for kind, side, up in (("C", 1, True), ("C", -1, False), ("P", 1, False), ("P", -1, True)):
            g = jambe(b, e, 47_000, kind, side, 1.0, NOW)
            self.assertEqual(ol.risk(g)["delta"] > 0, up, (kind, side))
            self.assertEqual(ol.FAMS[ol.fam(kind, side)], ("c" if kind == "C" else "p") + ("b" if side > 0 else "s"))

    def test_expired_or_unreadable_option(self):
        g = jambe(self.b, self.b.exp[0], 47_000, "C", 1, 2.0, NOW)
        late = {**g, "t": g["expiry"]}
        self.assertEqual(ol.risk({**late, "index": 48_000.0})["delta"], 2 * 48_000.0)      # dans la monnaie à l'échéance : c'est du Bitcoin
        self.assertEqual(ol.risk({**late, "index": 46_000.0})["delta"], 0.0)
        self.assertEqual((ol.risk(late)["gamma"], ol.risk(late)["vega"]), (0.0, 0.0))
        same = ol.risk({**g, "iv": None}, self.basis.ratio(g["expiry"], NOW))                # volatilité absente : retrouvée dans le prix payé
        self.assertAlmostEqual(same["delta"], ol.risk(g, self.basis.ratio(g["expiry"], NOW))["delta"], delta=30)

    def test_unusable_trades_are_refused(self):
        x = self.b.hit(self.b.exp[1], 47_000, "C", 1, 1.0)
        self.assertIsNone(ol.leg({**x, "instrument_name": "BTC-PERPETUAL"}))
        self.assertIsNone(ol.leg({**x, "amount": 0}))
        self.assertIsNone(ol.leg({**x, "index_price": 0}))
        self.assertEqual(ol.leg({**x, "block_trade_id": "B-1", "block_trade_leg_count": 3})["nlegs"], 3)

    def test_tenors(self):
        self.assertEqual([ol.tenor(NOW + int(d * DAY), NOW) for d in (0.5, 2, 2.1, 10, 11, 45, 46, 300)], [0, 0, 1, 1, 2, 2, 3, 3])


class ForwardTest(unittest.TestCase):
    """Le prix à terme de chaque échéance : l'erreur corrigée en V71 (jusqu'à 4,3 points de volatilité)."""

    def test_from_the_book(self):
        b = Bourse(rate=0.08)
        s = ol.Basis.of_chain(ol.chain(b.rows(), NOW), NOW)
        for e in b.exp[1:]:
            self.assertAlmostEqual(s.ratio(e, NOW), b.fwd(e) / b.spot, places=9)
        mid = (b.exp[4] + b.exp[5]) // 2                                  # échéance absente du carnet : entre ses voisines
        self.assertAlmostEqual(s.ratio(mid, NOW), math.exp(0.08 * qo.years(mid, NOW)), places=6)
        self.assertEqual(s.ratio(NOW - DAY, NOW), 1.0)
        self.assertEqual(ol.Basis().ratio(b.exp[3], NOW), 1.0)

    def test_from_the_trades_alone(self):
        """Jours passés : pas de photo du carnet ; les échanges redonnent le prix à terme."""
        b, rnd = Bourse(rate=0.11), random.Random(4)
        L = [jambe(b, b.exp[4], rnd.choice([44_000, 46_000, 47_000, 49_000, 51_000]), rnd.choice("CP"), rnd.choice((1, -1)), 1.0, NOW - rnd.randint(0, 20) * HOUR) for _ in range(40)]
        s = ol.Basis.of_legs(L)
        self.assertAlmostEqual(s.rates[b.exp[4]], 0.11, delta=0.004)
        self.assertEqual(ol.Basis.of_legs(L[:3]).rates, {})                # trop peu : rien n'est inventé


class OrderTest(unittest.TestCase):
    def setUp(self):
        self.b = Bourse()
        self.basis = ol.Basis.of_chain(ol.chain(self.b.rows(), NOW), NOW)

    def order(self, *legs, **kw):
        return ol.order([jambe(self.b, *x, NOW, **kw) for x in legs], self.basis)

    def test_lean(self):
        e, f = self.b.exp[2], self.b.exp[4]
        L = {"up": self.order((e, 50_000, "C", 1, 5.0)), "down": self.order((e, 44_000, "P", 1, 5.0)), "move": self.order((e, 47_000, "C", 1, 5.0), (e, 47_000, "P", 1, 5.0), combo_trade_id="C1"),
             "calm": self.order((e, 47_000, "C", -1, 5.0), (e, 47_000, "P", -1, 5.0), combo_trade_id="C2")}
        self.assertEqual({k: o["lean"] for k, o in L.items()}, {k: k for k in L})
        self.assertGreater(L["up"]["prem"], 0)
        self.assertLess(L["calm"]["prem"], 0)                             # il encaisse
        cal = self.order((e, 47_000, "C", -1, 5.0), (f, 47_000, "C", 1, 5.0), combo_trade_id="C3")
        self.assertGreater(cal["vega"], 0)                                # un calendrier profite d'une volatilité qui monte…
        self.assertEqual(cal["lean"], "calm")                             # … mais gagne si le prix ne bouge pas d'ici la première échéance

    def test_a_bet_hedged_in_bitcoin_has_no_side(self):
        """Bloc de trois jambes dont deux options : la troisième est un contrat à terme qui annule le sens."""
        e = self.b.exp[4]
        o = self.order((e, 60_000, "C", 1, 50.0), (e, 62_000, "C", 1, 50.0), block_trade_id="B7", block_trade_leg_count=3)
        self.assertTrue(o["hedged"] and o["block"])
        self.assertEqual(o["lean"], "move")
        self.assertFalse(self.order((e, 60_000, "C", 1, 50.0), (e, 62_000, "C", 1, 50.0), block_trade_id="B8", block_trade_leg_count=2)["hedged"])

    def test_one_order_eats_several_offers(self):
        """Trois exécutions à la même milliseconde : un seul ordre, au prix moyen."""
        L = [jambe(self.b, self.b.exp[2], 50_000, "C", 1, a, NOW) for a in (1.0, 2.0, 3.0)]
        self.assertEqual(len({ol.key(g) for g in L}), 1)
        o = ol.order(L, self.basis)
        self.assertEqual((o["size"], o["n"], len(o["legs"])), (6.0, 3, 1))
        self.assertAlmostEqual(o["delta"], sum(ol.risk(g, self.basis.ratio(g["expiry"], NOW))["delta"] for g in L), delta=1.0)


class PayoffTest(unittest.TestCase):
    def setUp(self):
        self.b = Bourse()

    def pay(self, *legs):
        o = ol.order([jambe(self.b, *x, NOW, combo_trade_id="C") for x in legs], None)
        return o, ol.payoff(o)

    def test_bought_put(self):
        o, p = self.pay((self.b.exp[3], 44_000, "P", 1, 10.0))
        cost = o["prem"] / 10
        self.assertEqual(len(p["zones"]), 1)
        self.assertIsNone(p["zones"][0][0])
        self.assertAlmostEqual(p["zones"][0][1], 44_000 - cost, delta=2)     # gagne sous le strike moins la prime
        self.assertAlmostEqual(p["worst"], -o["prem"], delta=1)
        self.assertEqual((p["openDown"], p["openUp"]), (True, False))

    def test_call_spread_is_bounded_on_both_sides(self):
        o, p = self.pay((self.b.exp[3], 48_000, "C", 1, 1.0), (self.b.exp[3], 52_000, "C", -1, 1.0))
        self.assertAlmostEqual(p["best"], 4_000 - o["prem"], delta=1)
        self.assertAlmostEqual(p["worst"], -o["prem"], delta=1)
        self.assertEqual((p["openUp"], p["openDown"]), (False, False))
        self.assertAlmostEqual(p["zones"][0][0], 48_000 + o["prem"], delta=2)

    def test_straddle_wins_outside_and_its_sale_inside(self):
        e = self.b.exp[2]
        o, p = self.pay((e, 47_000, "C", 1, 1.0), (e, 47_000, "P", 1, 1.0))
        (a, lo), (hi, b) = p["zones"]
        self.assertEqual((a, b), (None, None))
        self.assertAlmostEqual(47_000 - lo, o["prem"], delta=2)
        self.assertAlmostEqual(hi - 47_000, o["prem"], delta=2)
        q = self.pay((e, 47_000, "C", -1, 1.0), (e, 47_000, "P", -1, 1.0))[1]
        self.assertAlmostEqual(q["zones"][0][0], lo, delta=3)
        self.assertAlmostEqual(q["zones"][0][1], hi, delta=3)

    def test_calendar_is_priced_at_its_first_expiry(self):
        e, f = self.b.exp[2], self.b.exp[4]
        o, p = self.pay((e, 47_000, "C", -1, 1.0), (f, 47_000, "C", 1, 1.0))
        self.assertEqual(p["expiry"], e)
        i = max(range(len(p["x"])), key=lambda j: p["y"][j])
        self.assertAlmostEqual(p["x"][i], 47_000, delta=700)                 # le mieux : ne pas avoir bougé
        self.assertGreater(p["best"], 0)
        self.assertGreaterEqual(p["worst"], -o["prem"] - 1)


class SurfaceTest(unittest.TestCase):
    """Les chances qu'on tire du prix des options."""

    def test_flat_volatility_gives_the_textbook_odds(self):
        s = surface(plat, rate=0.0)
        for days, k in ((8, 50_000), (15, 42_000), (36, 60_000)):
            t = NOW + days * DAY
            y = qo.years(t, NOW)
            sd = 0.60 * math.sqrt(y)
            d2 = (math.log(47_000 / k) - 0.5 * sd * sd) / sd
            self.assertAlmostEqual(s.above(k, t), qo.norm_cdf(d2), places=6)
            up = k > 47_000                                                # toucher : principe de réflexion, sans tendance
            d1 = d2 + sd
            want = qo.norm_cdf(d2) + math.exp(-math.log(k / 47_000)) * qo.norm_cdf(d1) if up else qo.norm_cdf(-d2) + math.exp(-math.log(k / 47_000)) * qo.norm_cdf(-d1)
            self.assertAlmostEqual(s.touch(k, t), want, places=6)

    def test_odds_are_the_slope_of_option_prices(self):
        """Avec un sourire, finir au-dessus de K = la vitesse à laquelle le prix du call baisse quand K monte."""
        s = surface()
        for t in (s.exp[3], s.exp[5]):
            for k in (40_000, 45_000, 47_500, 52_000, 58_000):
                h = 5.0
                slope = -(s.premium("C", k + h, t) - s.premium("C", k - h, t)) / (2 * h) * s.fwd(t) / s.spot
                self.assertAlmostEqual(s.above(k, t), slope, delta=0.012)

    def test_quantiles_are_the_inverse_and_never_cross(self):
        s = surface()
        for t in (NOW + DAY, NOW + 7 * DAY, NOW + 30 * DAY, NOW + 90 * DAY):
            q = [s.quantile(p, t) for p in (0.10, 0.25, 0.50, 0.75, 0.90)]
            self.assertEqual(q, sorted(q))
            for p, x in zip((0.10, 0.25, 0.50, 0.75, 0.90), q):
                self.assertAlmostEqual(1 - s.above(x, t), p, places=3)

    def test_touching_is_likelier_than_ending_there(self):
        s = surface()
        for t in (NOW + 3 * DAY, NOW + 30 * DAY):
            last = 1.0
            for k in (47_500, 49_000, 52_000, 56_000, 62_000):
                p = s.touch(k, t)
                self.assertGreater(p, s.above(k, t))
                self.assertLess(p, last)                                   # plus loin : moins probable
                last = p
            self.assertGreater(s.touch(43_000, t), 1 - s.above(43_000, t))
        self.assertGreater(s.touch(52_000, NOW + 30 * DAY), s.touch(52_000, NOW + 7 * DAY))
        self.assertEqual((s.touch(47_000.0, NOW + DAY), s.touch(50_000, NOW)), (1.0, 0.0))

    def test_between_two_expiries_the_variance_is_shared(self):
        s = surface(lambda k, y: 0.80 if y < 0.03 else 0.50)
        a, b = s.exp[2], s.exp[3]
        t = (a + b) // 2
        y0, y1, y = (qo.years(x, NOW) for x in (a, b, t))
        va, vb = s.iv(0.0, a), s.iv(0.0, b)
        self.assertAlmostEqual(s.iv(0.0, t) ** 2 * y, va ** 2 * y0 + (vb ** 2 * y1 - va ** 2 * y0) * (y - y0) / (y1 - y0), places=9)

    def test_no_slope_is_invented_beyond_the_last_strike(self):
        s = surface()
        far = math.log(200_000 / 47_000)
        self.assertEqual(s.iv(far, s.exp[3]), s.iv(far * 2, s.exp[3]))

    def test_strike_of_a_delta(self):
        s = surface()
        t = NOW + 30 * DAY
        for kind in "CP":
            k, v = s.by_delta(kind, 0.25, t)
            self.assertAlmostEqual(abs(qo.greeks(kind, s.fwd(t), k, v, qo.years(t, NOW))["delta"]), 0.25, places=4)
            self.assertEqual(k > s.fwd(t), kind == "C")

    def test_price_of_fear(self):
        x = ol.fear(surface(plat))
        self.assertAlmostEqual(x["ratio"], x["fair"], places=6)              # volatilité plate : aucune peur de plus d'un côté
        self.assertAlmostEqual(x["rr"], 0.0, places=6)
        y = ol.fear(surface(lambda k, _: 0.6 - 0.3 * k))
        self.assertGreater(y["ratio"], y["fair"] * 1.1)                      # se protéger d'une baisse coûte plus cher
        self.assertLess(y["rr"], -2)

    def test_empty_or_poor_book(self):
        self.assertFalse(ol.Surface([], NOW).ok())
        b = Bourse()
        few = [r for r in b.rows() if r["instrument_name"].endswith("-47000-C")]
        self.assertFalse(ol.Surface(ol.chain(few, NOW), NOW).ok())            # moins de quatre strikes par date : pas de sourire
        self.assertEqual(ol.chain([{"instrument_name": "BTC-PERPETUAL"}, {**b.rows()[0], "mark_iv": 0}, {**b.rows()[0], "mark_iv": None}], NOW), [])


class StudyTest(unittest.TestCase):
    """Ce que les options annoncent, contre ce qui arrive."""

    def test_calibration_reads_its_own_table(self):
        for days, T in optstudy.CALIB.items():
            for p, (up, dn) in zip(optstudy.CALIB_P, T):
                self.assertAlmostEqual(optstudy.lived(p, days, True) * 100, up, places=6)
                self.assertAlmostEqual(optstudy.lived(p, days, False) * 100, dn, places=6)
        self.assertEqual((optstudy.lived(0.0, 7, True), optstudy.lived(1.0, 7, True)), (0.0, 1.0))
        a, m, b = (optstudy.lived(0.3, d, True) for d in (7, 10, 14))
        self.assertTrue(a <= m <= b)
        self.assertEqual(optstudy.lived(0.3, 200, True), optstudy.lived(0.3, 30, True))       # au-delà de 30 jours : la dernière mesure
        for up in (True, False):                                          # plus une chance est haute, plus elle arrive
            v = [optstudy.lived(i / 50, 12, up) for i in range(51)]
            self.assertEqual(v, sorted(v))

    @staticmethod
    def serie(n, seed, lead):
        """n heures de flux et de prix ; `lead` : part du flux qui passe dans le prix des heures SUIVANTES."""
        r, px, f, slow, out = random.Random(seed), 50_000.0, [], 0.0, []
        for i in range(n):
            slow = 0.97 * slow + r.gauss(0, 1)                               # les paris penchent du même côté plusieurs heures de suite
            f.append(slow + r.gauss(0, 1))
            pull = lead * sum(f[-25:-1]) / 24
            px *= math.exp(r.gauss(0, 0.004) + pull * 0.004)
            out.append((NOW - (n - i) * HOUR, f[-1] * 1e6, (abs(f[-1]) + 2) * 1e6, px))
        return out

    def test_a_flow_that_leads_is_seen_and_chance_is_not(self):
        x = optstudy.flow(self.serie(60 * 24, 1, 1.0), 24)
        self.assertEqual((x["ready"], x["verdict"]), (True, "annonce"))
        self.assertGreater(x["hit"], x["hi"])
        back = [(t, -f, g, p) for t, f, g, p in self.serie(60 * 24, 1, 1.0)]
        self.assertEqual(optstudy.flow(back, 24)["verdict"], "inverse")
        said = sum(optstudy.flow(self.serie(40 * 24, 100 + i, 0.0), w)["verdict"] != "rien" for i in range(12) for w in (4, 24))
        self.assertLessEqual(said, 4)                                     # 24 essais au hasard : 5 % de fausses alertes attendues

    def test_not_enough_days_gives_no_figure(self):
        x = optstudy.flow(self.serie(10 * 24, 2, 1.0), 24)
        self.assertFalse(x["ready"])
        self.assertNotIn("hit", x)
        holes = [h if i % 3 else None for i, h in enumerate(self.serie(60 * 24, 3, 0.0))]
        self.assertFalse(optstudy.flow(holes, 24)["ready"])                  # un tiers des heures manque

    def test_two_years_are_measured_in_a_few_seconds(self):
        t0 = time.perf_counter()
        optstudy.flow(self.serie(730 * 24, 5, 0.0), 24)
        self.assertLess(time.perf_counter() - t0, 12)

    def test_ranges_kept_by_this_terminal(self):
        price = lambda t: 100.0
        hist = [[NOW - i * HOUR, 100.0, 90.0, 110.0 if i % 4 else 95.0] for i in range(400, 0, -1)]
        x = optstudy.held_live(hist, price, NOW, 1, 2, 3)
        self.assertEqual(x["n"], 377)                                       # les 23 derniers relevés n'ont pas encore leur jour
        self.assertAlmostEqual(x["ok"] / x["n"], 0.75, delta=0.01)
        self.assertIsNone(optstudy.held_live(hist[-60:], price, NOW, 1, 2, 3))       # moins de cinq périodes séparées : rien


if __name__ == "__main__":
    unittest.main()
