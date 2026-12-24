"""V71, quatrième partie : ce que la page Options, la vue Gamma et la page Quant affichent (engine/optview.py). Chaque lecture est vérifiée contre un cas
dont on connaît la réponse. Le dessin de la page : tests/test_v71_dessin.py."""
from __future__ import annotations
import json
import math
import random
import unittest
from types import SimpleNamespace

import server
from engine import gamma as G
from engine import optdesk as od
from engine import optstudy, optview as ov
from engine.atr import Candle
from quant import optlab as ol
from quant import options as qo
from tests.test_v71 import DAY, HOUR, NOW, Bourse, nom
from tests.test_v71_carnet import marche
from tests.test_v71_lecture import lecteur, tout_lire

D0 = NOW // DAY


def bougies(price, n: int = 40 * 24, step: int = HOUR, now: int = NOW) -> list:
    """Bougies closes jusqu'à maintenant ; price(t) : clôture à l'heure t."""
    first, out = now // step * step - n * step, []
    for i in range(n):
        t = first + i * step
        o, c = price(t), price(t + step)
        out.append(Candle(t, o, max(o, c) * 1.002, min(o, c) * 0.998, c, 10.0, 5.0, 10 * c, 5 * c))
    return out


def marche_btc(price=lambda t: 47_000.0, live: float | None = None) -> SimpleNamespace:
    """service.Market réduit à ce que les vues demandent."""
    return SimpleNamespace(ready=True, price=lambda: live or price(NOW), store=SimpleNamespace(m5=bougies(price, 14 * 288, 300_000), h1=bougies(price)))


def vue(b: Bourse, depth: int = 0, market=None, **kw) -> ov.OptView:
    f = lecteur(b, depth=depth, **kw)
    tout_lire(f)
    m = market or marche_btc()
    return ov.OptView(f, lambda: m)


def tout_connu(v: ov.OptView, b: Bourse) -> None:
    """Toutes les options lues depuis leur création."""
    for r in b.rows():
        v.desk.put_past(r["instrument_name"], [], 1)


class SellersTest(unittest.TestCase):
    """Le gamma des vendeurs d'options : la somme exacte, et le bon sens."""

    def test_total_is_the_sum_of_the_gammas(self):
        b = Bourse()
        r, rows, want = random.Random(2), [], 0.0
        for e in b.exp[1:5]:
            for k in [k for k in b.k if abs(k / b.spot - 1) < 0.24][::3]:
                q, f, iv = r.uniform(-50, 50), b.fwd(e), b.iv(e, k)
                rows.append((k, e, f, iv, q, abs(q) + 5, "C"))
                want += q * qo.greeks("C", f, k, iv, qo.years(e, NOW))["gamma"] * f * f * 0.01
        x = ov.gamma_levels(rows, NOW, b.spot)
        self.assertAlmostEqual(x["total"], want, delta=1e-6 * abs(want) + 1)
        self.assertAlmostEqual(sum(s[1] for s in x["strikes"]), want, delta=abs(want) * 0.01 + 1)
        self.assertAlmostEqual(sum(e[1] for e in x["expiries"]), want, delta=abs(want) * 0.01 + 1)

    def test_buyers_make_sellers_chase_the_price(self):
        """Les pressés ont acheté des calls 50 000 : leurs vendeurs doivent acheter la hausse. Ils ont vendu des puts 44 000 : là, le prix est freiné."""
        b = Bourse()
        b.hit(b.exp[2], 50_000, "C", 1, 90.0)
        b.hit(b.exp[2], 44_000, "P", -1, 90.0)
        b.oi = {r["instrument_name"]: 0.0 for r in b.rows()}
        b.oi.update({nom(b.exp[2], 50_000, "C"): 90.0, nom(b.exp[2], 44_000, "P"): 90.0})
        v = vue(b)
        g = v.gamma()
        self.assertTrue(g["measured"])
        self.assertEqual((g["real"]["accels"], g["real"]["brakes"]), ([50_000], [44_000]))
        x = v.gex()["all"]
        self.assertEqual((x["putWall"], x["callWall"]), (44_000, None))          # aucun frein au-dessus : pas de plafond inventé
        self.assertEqual([a["strike"] for a in x["accels"]], [50_000])
        self.assertTrue(44_000 < x["flip"] < 50_000)
        up = next(f for f in x["flows"] if f["pct"] == 5)
        self.assertGreater(up["up"], 0)                                        # + 5 % : ils achètent
        self.assertGreater(up["down"], 0)                                      # − 5 % : ils achètent aussi (frein)
        u = v.gamma()["usual"]                                                # la convention dit l'inverse : acheteurs du call, vendeurs du put
        self.assertEqual((u["brakes"], u["accels"]), ([50_000], [44_000]))

    def test_a_position_never_exceeds_what_is_open(self):
        r = {"name": "x", "strike": 1, "expiry": 2, "f": 1, "iv": 1, "oi": 40.0, "kind": "C"}
        self.assertEqual([ov.OptView._sold(r, {"x": q})[4] for q in (100.0, 30.0, -70.0, None)], [-40.0, -30.0, 40.0, 0.0])

    def test_measured_only_when_enough_is_known(self):
        b = Bourse()
        marche(b, 300, NOW - 20 * HOUR, NOW - 2000)
        v = vue(b)
        g = v.gex()
        self.assertLess(g["known"]["all"], ov.KNOWN)
        self.assertIsNone(g["all"])
        self.assertFalse(v.levels()["measured"])
        self.assertEqual(v.levels()["total"], ov.r3(v.gamma()["usual"]["total"]))       # en attendant : la convention, et c'est dit
        tout_connu(v, b)
        g = v.gex()
        self.assertEqual(set(g["known"].values()), {1.0})
        self.assertTrue(all(g[k]["measured"] for k in ("all", "week", "front")))
        self.assertTrue(v.levels()["measured"])
        self.assertLess(g["front"]["n"], g["week"]["n"])
        self.assertLess(g["week"]["n"], g["all"]["n"])

    def test_levels_stay_on_the_right_side_of_the_live_price(self):
        b = Bourse()
        marche(b, 600, NOW - 20 * HOUR, NOW - 2000)
        for live in (46_100.0, 47_000.0, 48_300.0):
            v = vue(b, market=marche_btc(live=live))
            tout_connu(v, b)
            x = v.gex()["all"]
            self.assertEqual(x["spot"], live)
            self.assertTrue(x["callWall"] is None or x["callWall"] >= live)
            self.assertTrue(x["putWall"] is None or x["putWall"] <= live)
        v = vue(b, market=marche_btc(live=90_000.0))                            # un prix qui ne peut pas être le bon n'est pas suivi
        tout_connu(v, b)
        self.assertEqual(v.gex()["all"]["spot"], 47_000)


class MeasuredGammaTest(unittest.TestCase):
    """engine/gamma.py : la mesure prend la place de la convention, et le signe suit le prix en direct."""
    CURVE = [[40_000.0, -8e6], [44_000.0, -4e6], [48_000.0, 4e6], [52_000.0, 8e6]]

    def opt(self) -> dict:
        s = {"spot": 47_000.0, "total": 2e6, "flip": 46_000.0, "flips": [46_000.0], "callWall": 50_000, "callWallGex": 1e6, "putWall": 44_000, "putWallGex": -1e6, "absGamma": 48_000,
             "absGammaGex": 2e6, "top": [], "flows": [], "strikes": [], "curve": self.CURVE, "nearShare": 0.4, "n": 10, "expiries": 3, "frontExpiry": None, "sources": [{"ex": "Deribit"}, {"ex": "OKX"}]}
        return {"gex": s, "t": NOW, "gexSets": {"all": {k: dict(s) for k in G.SCOPE_NAMES}, "deribit": {k: dict(s) for k in G.SCOPE_NAMES}}, "expiries": []}

    def real(self) -> dict:
        s = {**self.opt()["gex"], "callWall": 49_000, "accels": [{"strike": 45_000, "net": -3e6}], "measured": True, "known": 0.97}
        return {"all": s, "week": None, "front": s, "known": {"all": 0.97, "week": 0.5, "front": 1.0}}

    def test_source_choice(self):
        for scope, src, want in (("all", "all", "mes"), ("week", "all", "all"), ("all", "conv", "all"), ("all", "deribit", "deribit"), ("front", "all", "mes")):
            b = G.brief(self.opt(), [], 47_000.0, 100.0, NOW, scope, src, self.real())
            self.assertEqual(b["src"], want, (scope, src))
            self.assertEqual(bool(b.get("measured")), want == "mes")
        self.assertEqual(G.brief(self.opt(), [], 47_000.0, 100.0, NOW)["src"], "all")      # lecteur d'options coupé : comme avant

    def test_accelerators_are_levels(self):
        b = G.brief(self.opt(), [], 47_000.0, 100.0, NOW, "all", "all", self.real())
        k = {x["kind"]: x for x in b["levels"]}
        self.assertEqual((k["accel"]["price"], k["accel"]["label"]), (45_000, "Accélérateur (mesuré)"))
        self.assertEqual(k["callwall"]["label"], "Plafond (frein mesuré)")
        self.assertNotIn("accel", {x["kind"] for x in G.brief(self.opt(), [], 47_000.0, 100.0, NOW)["levels"]})

    def test_sign_follows_the_live_price(self):
        """Le prix a traversé la bascule depuis la dernière lecture du carnet : le signe est celui du prix d'aujourd'hui."""
        self.assertAlmostEqual(G.at(self.CURVE, 46_000), 0.0)
        self.assertIsNone(G.at(self.CURVE, 60_000))
        for px, sign in ((47_000.0, 1), (45_000.0, -1), (47_000.5, 1)):
            b = G.brief(self.opt(), [], px, 100.0, NOW)
            self.assertEqual(b["sign"], sign, px)
        self.assertAlmostEqual(G.brief(self.opt(), [], 45_000.0, 100.0, NOW)["total"], -2e6)


class FluxTest(unittest.TestCase):
    def test_everybody_bets_on_the_rise(self):
        b = Bourse()
        for i in range(12):
            b.hit(b.exp[2], 50_000, "C", 1, 40.0, NOW - i * HOUR - 60_000)
        v = vue(b)
        f = v.flux(24)
        self.assertEqual((f["dir"], f["level"], f["tilt"], f["down"]), (1, 3, 1.0, 0.0))
        self.assertAlmostEqual(f["net"], sum(ol.risk(g, v.desk.basis.ratio(g["expiry"], g["t"]))["delta"] for g in map(ol.leg, b.trades)), delta=1e-3 * f["net"])
        self.assertGreater(f["vega"], 0)
        self.assertEqual(f["series"][-1][5], f["net"])                          # la courbe finit sur le total affiché
        self.assertEqual(len(f["series"]), 48)
        self.assertEqual(f["why"][0]["lean"], "up")
        self.assertEqual(sum(x > 0 for x in f["prem"]), 1)
        self.assertEqual(v.flux(24)["n"], 12)

    def test_balanced_bets_say_nothing(self):
        b = Bourse()
        for i in range(10):
            b.hit(b.exp[2], 47_000, "C", 1 if i % 2 else -1, 20.0, NOW - i * HOUR - 60_000)
        f = vue(b).flux(24)
        self.assertEqual((f["dir"], f["level"]), (0, 0))
        self.assertLess(abs(f["tilt"]), 0.02)

    def test_a_rank_needs_a_past(self):
        b = Bourse(step=2000.0)
        marche(b, 2600, NOW - 12 * DAY, NOW - 2000, 4)
        v = vue(b, depth=11)
        f = v.flux(4)
        self.assertTrue(0 <= f["rank"] <= 1)
        self.assertGreater(f["usualDays"], 10)
        self.assertEqual(f["level"], v._level(f["tilt"], f["rank"]))
        self.assertIsNotNone(v.flux(24)["rank"])                               # onze jours : assez pour comparer des journées, pas des semaines
        self.assertEqual([v.flux(h)["rank"] for h in (72, 168, 720)], [None] * 3)
        self.assertEqual([v.flux(h)["needDays"] for h in (4, 24, 72, 168, 720)], [5, 10, 29, 67, 285])
        self.assertEqual([s["ready"] for s in f["study"]], [False, False])       # moins de 14 jours : la page ne conclut pas
        for h in ov.RANGES:
            self.assertEqual(v.flux(h)["h"], h)
        self.assertEqual(v.flux(5)["h"], 24)
        self.assertIsNone(vue(Bourse()).flux(24)["rank"])


class LevelTest(unittest.TestCase):
    """« Très nettement à la baisse » : un écart doit se voir ET être rare."""

    def test_a_small_gap_is_never_called_large(self):
        L, R = ov.OptView._level, ov.OptView._rank
        self.assertEqual([L(-0.0415, r) for r in (None, 0.2, 0.97, 1.0)], [0] * 4)                       # 48 contre 52 : équilibré, même si c'est un record
        self.assertEqual([L(0.08, r) for r in (None, 0.3, 0.7, 0.9, 1.0)], [1, 0, 1, 2, 2])
        self.assertEqual([L(-0.40, r) for r in (None, 0.3, 0.7, 0.9, 0.96)], [3, 0, 1, 2, 3])            # gros, mais habituel : rien à signaler
        past = [i / 1000 for i in range(840)]
        self.assertIsNone(R(past, 0.9, 1.2))                                   # un mois ne dit pas si une période d'un mois est rare
        self.assertAlmostEqual(R(past, 0.9, 11.7), 1 - 1 / 12.7)               # et douze périodes séparées ne permettent pas de dire « 100 % »
        self.assertAlmostEqual(R(past, 0.42, 200.0), 0.5)

    def test_a_month_of_balanced_bets_is_balanced(self):
        """35 jours de paris presque équilibrés : la fenêtre de 30 jours annonçait « très nettement », comparée à elle-même."""
        b = Bourse(step=2000.0)
        marche(b, 5200, NOW - 34 * DAY, NOW - 2000, 8)
        f = vue(b, depth=33).flux(720)
        self.assertLess(abs(f["tilt"]), 0.05)
        self.assertEqual((f["rank"], f["level"], f["dir"]), (None, 0, 0))
        self.assertGreater(f["usualDays"], 30)


class BetsTest(unittest.TestCase):
    """Les gros paris : ce qu'ils ont coûté, ce qu'ils valent, ce qu'il leur faut."""

    def setUp(self):
        self.b = Bourse()
        self.t = NOW - 30 * HOUR
        self.b.hit(self.b.exp[3], 44_000, "P", 1, 100.0, self.t, 49_000.0)       # acheté quand le Bitcoin valait 49 000

    def test_gain_follows_the_book(self):
        v = vue(self.b)
        self.b.trades = [t for t in self.b.trades]
        o = ol.order([ol.leg(self.b.trades[0])], v.desk.basis)
        gain, done = v.value(o, NOW)
        self.assertFalse(done)
        paid = 100 * self.b.trades[0]["price"] * 49_000
        self.assertAlmostEqual(gain, 100 * self.b.mark(self.b.exp[3], 44_000, "P") * 47_000 - paid, delta=1)
        self.assertGreater(gain, 0)                                          # le Bitcoin a baissé de 2 000 $ : le put gagne

    def test_after_the_expiry_the_settlement_decides(self):
        v = vue(self.b)
        o = ol.order([ol.leg(self.b.trades[0])], v.desk.basis)
        e = self.b.exp[3]
        self.assertEqual(v.value(o, e + 1000), (None, False))                  # prix de règlement pas encore connu : rien d'inventé
        v.desk.marks[e] = 41_500.0
        gain, done = v.value(o, e + 1000)
        self.assertTrue(done)
        self.assertAlmostEqual(gain, 100 * 2_500 - o["prem"])
        v.desk.marks[e] = 45_000.0
        self.assertAlmostEqual(v.value(o, e + 1000)[0], -o["prem"])

    def test_page_answer(self):
        b = self.b
        marche(b, 800, NOW - 22 * HOUR, NOW - 2000, 8)
        v = vue(b)
        p = v.paris(24)
        G_ = [o["gross"] for o in p["orders"]]
        self.assertEqual(G_, sorted(G_, reverse=True))
        self.assertLessEqual(len(G_), 30)
        self.assertGreaterEqual(p["count"], len(G_))
        self.assertTrue(all(o["need"].startswith(("Gagne", "Perd")) and o["title"] for o in p["orders"]))
        self.assertTrue(all(m[0] > NOW and m[2] > 0 for m in p["map"]))
        self.assertEqual(v.paris(4)["h"], 4)

    def test_what_a_bet_needs(self):
        self.assertEqual(ov.need([[None, 44_000]]), "Gagne si le Bitcoin finit sous 44 000 $")
        self.assertEqual(ov.need([[None, 44_000], [50_000, None]]), "Gagne si le Bitcoin sort de 44 000 $ – 50 000 $")
        self.assertEqual(ov.need([[44_000, 50_000]]), "Gagne si le Bitcoin finit entre 44 000 $ et 50 000 $")
        self.assertIn("Perd", ov.need([]))
        self.assertIn("tous les cas", ov.need([[None, None]]))
        self.assertEqual([ov.money(x) for x in (950, 25_300, 1_234_567, 12_300_000, 456e6, 9.15e9, -3.2e6)], ["950 $", "25 k$", "1,23 M$", "12,3 M$", "456 M$", "9,15 Md$", "−3,20 M$"])

    def test_figures_follow_the_first_reading(self):
        """Le bandeau disait « 9 jours lus » et la carte « 1 jour lu » : pendant la première lecture, les chiffres ne retardent pas de plus de 5 secondes."""
        b = Bourse(step=2000.0)
        for i in range(12 * 24):                                                # un échange par heure
            b.hit(b.exp[4], 46_000, "C", 1, 1.0, NOW - i * HOUR - 60_000)
        f = lecteur(b, depth=12)
        f.step(force=True)
        m = marche_btc()
        v, seen, t0 = ov.OptView(f, lambda: m), [], b.now
        for i in range(16):                                                     # un jour d'archive toutes les cinq secondes
            b.now = t0 + 5000 * i
            seen.append((v.state()["days"], v.flux(24)["usualDays"], v._pace()))
            job = f.next_past()
            if job:
                f.run_past(job)
        days = [x[1] for x in seen]
        self.assertEqual(days, sorted(days))
        self.assertGreater(len(set(days)), 8)                                   # la carte avance avec la lecture, pas une fois sur trois
        self.assertTrue(all(abs(d - u) < 2 for d, u, _ in seen), seen)          # les dernières heures lues comptent aussi : jamais deux jours d'écart
        self.assertEqual((seen[0][2], f.left(), v._pace()), (4.0, 0, 15.0))     # une fois tout lu : quatre calculs par minute au plus, comme avant

    def test_thirty_days_record(self):
        b = Bourse(step=2000.0)
        for i in range(26):
            b.hit(b.exp[4], 46_000, "C", 1, 0.1, NOW - i * DAY - HOUR)
        for i in range(20):
            b.hit(b.exp[4], 46_000, "P", 1 if i % 4 else -1, 100.0, NOW - (i + 2) * DAY, 53_000.0)
        v = vue(b, depth=25)
        x = v.bilan()
        self.assertEqual((x["n"], x["win"]), (20, 15))                           # le Bitcoin a baissé : les puts achetés gagnent, les vendus perdent
        self.assertEqual({k: n[:2] for k, n in x["lean"].items()}, {"down": [15, 15], "up": [5, 0]})
        self.assertEqual(x["days"], 25)                                         # jours vraiment lus : la page écrit « 25 jours », pas « 30 »
        self.assertIsNone(vue(Bourse()).bilan())


class OddsTest(unittest.TestCase):
    def test_touch(self):
        v = vue(Bourse())
        t = NOW + 7 * DAY
        a = v.touch(50_000, t)
        self.assertTrue(a["up"])
        self.assertAlmostEqual(a["lived"], optstudy.lived(a["touch"], 7, True), places=3)
        self.assertGreater(a["touch"], a["end"])
        d = v.touch(44_000, t)
        self.assertFalse(d["up"])
        self.assertAlmostEqual(d["end"], 1 - v.desk.surf.above(44_000, t), places=3)
        for price, when in ((0, t), (1e9, t), (50_000, NOW), (50_000, NOW + 500 * DAY)):
            self.assertIn("error", v.touch(price, when))
        self.assertIn("error", ov.OptView(lecteur(Bourse())).touch(50_000, t))       # rien de lu

    def test_amplitude_page(self):
        b = Bourse()
        v = vue(b, market=marche_btc(lambda t: 47_000 * (1 + 0.004 * math.sin(t / 7e6))))
        a = v.amplitude()
        self.assertTrue(all(row[1:] == sorted(row[1:]) for row in a["cone"]))
        self.assertTrue(all(0 <= p <= 1 and 0 <= q <= 1 for _, row in a["grid"] for p, q in row))
        self.assertAlmostEqual(a["iv30"], v.desk.surf.iv(0.0, NOW + 30 * DAY) * 100, places=1)
        self.assertGreater(a["real30"], 1)
        self.assertEqual(a["dvol"]["n"], 366)
        self.assertEqual(a["dvol"]["last"], v.f.dvol[-1][1])
        self.assertLess(a["ranges"]["1"][3] - a["ranges"]["1"][0], a["ranges"]["7"][3] - a["ranges"]["7"][0])
        self.assertEqual(a["held"]["7"][2], 78.1)

    def test_expiries_page(self):
        b = Bourse(days=(1, 8), step=1000.0)
        b.oi = {r["instrument_name"]: 0.0 for r in b.rows()}
        b.oi.update({nom(b.exp[1], 46_000, "C"): 300.0, nom(b.exp[1], 50_000, "C"): 100.0, nom(b.exp[1], 45_000, "P"): 200.0, nom(b.exp[0], 47_000, "C"): 50.0})
        x = vue(b).echeances()
        self.assertEqual([e["t"] for e in x["list"]], b.exp)
        e = x["list"][1]
        self.assertEqual((e["calls"], e["puts"], e["usd"]), (400.0, 200.0, 600 * 47_000))
        pay = {k: 300 * max(0, k - 46_000) + 100 * max(0, k - 50_000) + 200 * max(0, 45_000 - k) for k in (45_000, 46_000, 50_000)}
        self.assertEqual(e["pain"], min(pay, key=lambda k: (pay[k], k)))
        self.assertAlmostEqual(e["inside"], 0.5)                               # seuls les calls 46 000 sont dans la monnaie
        self.assertAlmostEqual(sum(z["share"] for z in x["list"]), 1.0, places=3)
        self.assertEqual(x["total"], 650 * 47_000)


class HourlyTest(unittest.TestCase):
    def test_one_reading_per_hour(self):
        b = Bourse()
        v = vue(b)
        self.assertTrue(v.record())
        self.assertFalse(v.record())
        h = dict(zip(od.HIST, v.desk.hist[-1]))
        self.assertEqual((h["t"], h["px"]), (NOW, 47_000.0))
        self.assertTrue(h["d10"] < h["d25"] < 47_100 < h["d75"] < h["d90"])
        self.assertTrue(h["w10"] < h["d10"] and h["d90"] < h["w90"])
        b.now += HOUR
        v.f.poll_book(0)
        self.assertTrue(v.record())
        self.assertEqual(len(v.desk.hist), 2)

    def test_volumes_are_compared_with_the_exchange(self):
        b = Bourse()
        marche(b, 400, NOW - 20 * HOUR, NOW - 90_000, 6)
        v = vue(b)
        self.assertIsNone(v.volumes())                                        # 23 heures lues au premier démarrage : pas encore de quoi comparer
        b.now += 2 * HOUR
        b.hit(b.exp[1], 47_000, "C", 1, 5.0, b.now - 1000)
        v.f.poll_book(0)
        self.assertIsNone(v.volumes())                                        # échanges pas encore lus jusqu'à l'heure du carnet
        b.now += 60_000
        v.f.poll_trades()
        got, said = v.volumes()
        self.assertAlmostEqual(got, said, delta=0.01 * said)
        self.assertGreater(said, 50)

    def test_candles_of_the_chart(self):
        b = Bourse()
        for i in (3, 5):
            b.hit(b.exp[2], 47_000, "C", 1 if i == 3 else -1, 10.0, NOW - i * HOUR + 60_000)
        v = vue(b)
        start = NOW - 30 * HOUR
        T = [start + i * HOUR for i in range(31)]
        x = v.candles(T, NOW + 1)
        self.assertTrue(x["optOk"])
        self.assertGreater(x["optNet"][27], 0)
        self.assertLess(x["optNet"][25], 0)
        self.assertEqual(x["optNet"][26], 0.0)                                 # lue, sans échange : zéro
        self.assertIsNone(x["optNet"][2])                                      # avant le premier échange lu : rien
        b.now += 21 * 60_000                                                   # 21 minutes plus tard, sans un seul échange depuis l'ouverture de la bougie en cours
        v.f.poll_trades()
        self.assertEqual(v.candles([NOW - HOUR, NOW], b.now + 9000)["optNet"][1], 0.0)      # elle est lue (jusqu'à la dernière lecture) : zéro
        self.assertIsNone(v.candles([NOW, NOW + HOUR], NOW + HOUR + 9000)["optNet"][1])      # ouverte après la dernière lecture : rien
        g = v.graphe()
        self.assertEqual((g["min"], len(g["cone"]) > 8), (ov.MARK, True))

    def test_every_answer_is_valid_json(self):
        b = Bourse(step=2000.0)
        marche(b, 1200, NOW - 9 * DAY, NOW - 2000, 11)
        v = vue(b, depth=9)
        v.record()
        for x in [v.flux(h) for h in ov.RANGES] + [v.paris(h) for h in ov.RANGES] + [v.niveaux(), v.amplitude(), v.echeances(), v.graphe(), v.brief(), v.state(), v.gex()]:
            json.dumps(server._slim(x), allow_nan=False)

    def test_nothing_read_yet(self):
        """Premier démarrage, avant toute lecture : aucune vue ne casse, aucune n'invente."""
        v = ov.OptView(lecteur(Bourse()))
        self.assertIsNone(v.brief())
        self.assertEqual((v.niveaux(), v.amplitude(), v.echeances(), v.gex(), v.levels(), v.volumes()), ({}, {}, {}, None, None, None))
        self.assertEqual((v.flux(24)["n"], v.paris(24)["count"], v.graphe()["cone"]), (0, 0, []))
        self.assertFalse(v.state()["ready"])
        json.dumps(v.state(), allow_nan=False)


if __name__ == "__main__":
    unittest.main()
