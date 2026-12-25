"""V73 : lecture des vraies positions d'Hyperliquid (ingest/hyper.py). Formats relevés sur de vraies réponses ; le serveur est un faux, local."""
from __future__ import annotations
import gzip
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ingest import hyper
from ingest.core import IngestError
from ingest.hyper import Hyper, Link, name_of, positions, stops
from tests.fakehyper import FakeHyper, World, feed_script, order, trade
from tests.fakews import FakeWSServer

HOUR = 3_600_000
A, B, C, D = ("0x" + x * 40 for x in "abcd")
key = lambda u: bytes.fromhex(u[2:])


class Wire:
    """Faux fil : répond avec le petit marché de `world`, sans réseau, et note les demandes."""

    def __init__(self, world):
        self.world, self.asked, self.fail = world, [], {}

    def post(self, doc):
        self.asked.append(doc)
        code = self.fail.get(doc.get("user"), self.fail.get(doc["type"], 200))
        return (code, json.dumps(self.world.answer(doc)).encode()) if code == 200 else (code, b"")

    def close(self):
        pass


class Clock:
    def __init__(self, t=1_798_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def small(**k):
    """Trois comptes : A gros acheteur, B vendeur, C sans position."""
    w = World(n=0, coins={"BTC": (50_000.0, 100.0, 1e-5), "SOL": (90.0, 1000.0, 1e-5)}, **k)
    w.value = {A: 5e6, B: 2e6, C: 1e6}
    w.acc = {A: [("BTC", 40.0, 51_000.0, 45_000.0, 10, 3.0)], B: [("BTC", -30.0, 49_000.0, 53_000.0, 10, -3.0), ("SOL", 100.0, 88.0, None, 3, 0.0)], C: []}
    return w


class Base(unittest.TestCase):
    def make(self, world=None, folder=None, symbols=("BTCUSDT", "SOLUSDT")):
        self.clock = Clock()
        self.world = world or small()
        self.world.now = self.clock
        self.wire = Wire(self.world)
        h = Hyper(folder, symbols, now=self.clock, link=lambda: self.wire)
        h.limiter.rate = h.limiter.burst = h.limiter.tokens = 1e9
        for u, v in self.world.value.items():
            h.accts[key(u)] = hyper.Compte(v)
        h.board_t = self.clock.t
        return h

    def read(self, h):
        """Comptes lus maintenant."""
        return [u for t, u in self.run_all(h) if t == "clearinghouseState"]

    def run_all(self, h, n=5000):
        """Toutes les lectures dues maintenant ; rend l'ordre des comptes lus."""
        k = len(self.wire.asked)
        for _ in range(n):
            if h.step(self.wire) == 1.0:
                h._next["plan"] = 0.0
                if h.step(self.wire) == 1.0:
                    break
        return [(d["type"], d.get("user")) for d in self.wire.asked[k:]]


class Format(unittest.TestCase):
    def test_noms(self):
        self.assertEqual([name_of(s) for s in ("BTCUSDT", "PUMPUSDT", "1000PEPEUSDT", "SOLUSDC")], ["BTC", "PUMP", "kPEPE", "SOL"])

    def test_positions_reelles(self):
        """Valeurs relevées le 20 novembre 2026 sur un vrai compte, et une position sans prix de liquidation."""
        d = {"assetPositions": [{"type": "oneWay", "position": {"coin": "BTC", "szi": "-0.10023", "leverage": {"type": "cross", "value": 40}, "entryPx": "58619.0",
             "liquidationPx": "31603958.9331073165", "cumFunding": {"allTime": "-612214.905949", "sinceOpen": "-0.30763", "sinceChange": "0.0"}}},
            {"type": "oneWay", "position": {"coin": "SOL", "szi": "12.5", "leverage": {"type": "isolated", "value": 3, "rawUsd": "1"}, "entryPx": "76.2", "liquidationPx": None,
             "cumFunding": {"sinceOpen": "1.25"}}},
            {"type": "oneWay", "position": {"coin": "DOGE", "szi": "1.0", "leverage": {"value": 3}, "entryPx": "0.07", "liquidationPx": None, "cumFunding": {"sinceOpen": "0"}}}]}
        got = positions(d, {"BTC", "SOL"})
        self.assertEqual(set(got), {"BTC", "SOL"})
        q, e, liq, lev, paid = got["BTC"]
        self.assertEqual((q, e, lev), (-0.10023, 58619.0, 40.0))
        self.assertAlmostEqual(liq, 31603958.93, 1)
        self.assertAlmostEqual(paid, 0.30763 / 0.10023, 9)                # par pièce, positif : le vendeur aussi a reçu quand le funding est positif
        self.assertEqual(got["SOL"], (12.5, 76.2, None, 3.0, 0.1))

    def test_positions_abimees(self):
        for bad in (None, [], {}, {"assetPositions": None}):
            with self.assertRaises(IngestError):
                positions(bad, {"BTC"})
        d = {"assetPositions": [{"position": {"coin": "BTC", "szi": "0.0", "entryPx": "1"}}, {"position": {"coin": "SOL", "szi": "3", "entryPx": None}}]}
        self.assertEqual(positions(d, {"BTC", "SOL"}), {})
        d = {"assetPositions": [{"position": {"coin": "BTC", "szi": "2", "entryPx": "50000", "liquidationPx": "NaN"}}]}
        self.assertEqual(positions(d, {"BTC"}), {"BTC": (2.0, 50000.0, None, 0.0, None)})

    def test_stops(self):
        long, short = {"BTC": (2.0, 50_000.0, None, 5, 0.0)}, {"BTC": (-2.0, 50_000.0, None, 5, 0.0)}
        O = [order("BTC", "A", 47_000, "0.5"), order("BTC", "A", 48_000, "0.0", whole=True), order("BTC", "A", 55_000, "0.0", "Take Profit Market", whole=True),
             order("BTC", "A", 46_000, "1.0", "Stop Limit"), order("BTC", "A", 49_000, "9.0", "Trailing Stop Market"), order("BTC", "B", 52_000, "1.0"),
             order("BTC", "A", 45_000, "1.0", reduce=False), order("BTC", "A", 51_000, "1.0", "Limit", trigger=False), order("ETH", "A", 3_000, "1.0"),
             {**order("BTC", "A", 80_000, "1.0"), "triggerPx": "0.0"}]                              # stop suiveur pas encore armé : la bourse publie un prix nul
        self.assertEqual(stops(O, long), {"BTC": [(49_000.0, 2.0), (48_000.0, 2.0), (47_000.0, 0.5), (46_000.0, 1.0)]})
        self.assertEqual(stops(O, short), {"BTC": [(52_000.0, 1.0)]})
        self.assertEqual(stops([], long), {"BTC": []})
        with self.assertRaises(IngestError):
            stops({"error": 1}, long)


class Ordre(Base):
    def test_du_plus_gros_au_plus_petit(self):
        h = self.make()
        got = self.read(h)
        self.assertEqual(got, [A, B, C])
        self.assertEqual({r[0] for r in h.rows("BTC")}, {40.0, -30.0})
        self.assertEqual(h.left(), 0)
        self.assertEqual(self.run_all(h), [], "rien n'a bougé : rien à relire")

    def test_arret_quand_les_petits_comptes_n_apportent_rien(self):
        w = World(n=0, coins={"BTC": (50_000.0, 1_000.0, 1e-5)})
        for i in range(3000):
            u = "0x" + f"{i + 1:040x}"
            w.value[u], w.acc[u] = 1e6 / (i + 1), [("BTC", 1.0, 50_000.0, None, 2, 0.0)] if i < 900 else []
        h = self.make(w, symbols=("BTCUSDT",))
        old = hyper.GROUP, hyper.FIRST
        hyper.GROUP, hyper.FIRST = 100, 400
        self.addCleanup(lambda: (setattr(hyper, "GROUP", old[0]), setattr(hyper, "FIRST", old[1])))
        n = sum(t == "clearinghouseState" for t, _ in self.run_all(h))
        self.assertEqual(n, 1000, "arrêt au premier groupe de 100 comptes sans position")
        self.assertAlmostEqual(h.floor, 1e6 / 1000)
        self.assertEqual(h.left(), 0)

    def test_pas_d_arret_sans_l_interet_ouvert(self):
        """Tant que la taille du marché n'est pas lue, on ne sait pas ce qu'un groupe apporte : on ne s'arrête pas."""
        w = World(n=0, coins={"BTC": (50_000.0, 1_000.0, 1e-5)})
        for i in range(300):
            u = "0x" + f"{i + 1:040x}"
            w.value[u], w.acc[u] = 1e6 / (i + 1), []
        h = self.make(w, symbols=("BTCUSDT",))
        old = hyper.GROUP, hyper.FIRST
        hyper.GROUP, hyper.FIRST = 50, 50
        self.addCleanup(lambda: (setattr(hyper, "GROUP", old[0]), setattr(hyper, "FIRST", old[1])))
        for _ in range(300):
            h.step(self.wire, chief=False)
        self.assertEqual(h.floor, 0.0)
        self.assertEqual(h.left(), 0)

    def test_un_compte_qui_echange_est_relu(self):
        h = self.make()
        self.run_all(h)
        self.clock.t += 700
        h.on_message(trade("BTC", 50_000, 1.0, C, D))
        h.since = 0.0                                                     # (le premier message après un silence relit tout : testé plus bas)
        self.assertEqual(self.read(h), [], "on attend cinq secondes : l'ordre arrive souvent en plusieurs morceaux")
        self.world.acc[C], self.world.acc[D], self.world.value[D] = [("BTC", 1.0, 50_000.0, None, 2, 0.0)], [("BTC", -1.0, 50_000.0, 60_000.0, 5, 0.0)], 1e5
        self.clock.t += 6
        self.assertEqual(set(self.read(h)), {C, D})
        self.assertEqual(sorted(r[0] for r in h.rows("BTC")), [-30.0, -1.0, 1.0, 40.0])
        self.clock.t += 60
        h.on_message(trade("BTC", 50_000, 1.0, C, D))
        self.clock.t += 60
        self.assertEqual(self.read(h), [], "au plus une lecture toutes les dix minutes")
        self.clock.t += 500
        self.assertEqual(set(self.read(h)), {C, D})

    def test_petits_echanges_ignores(self):
        h = self.make()
        self.run_all(h)
        self.clock.t += 700
        h.since = h.seen_t = self.clock.t
        for _ in range(3):
            h.on_message(trade("BTC", 50_000, 0.1, A, D))                 # 15 000 $ en tout : rien pour une position de 2 M$, trop peu pour un inconnu
        self.clock.t += 6
        h.since = 0.0
        self.assertEqual(self.read(h), [])
        h.on_message(trade("BTC", 50_000, 0.1, A, D))
        self.clock.t += 6
        self.assertEqual(set(self.read(h)), {A, D}, "20 000 $ : les deux comptent")

    def test_compte_vide_oublie(self):
        h = self.make()
        self.run_all(h)
        self.clock.t += 700
        h.seen_t = self.clock.t
        h.on_message(trade("BTC", 50_000, 1.0, D, C))
        self.clock.t += 6
        self.run_all(h)
        self.assertNotIn(key(D), h.accts)
        self.assertIn(key(C), h.accts, "il est au classement : gardé")
        self.assertEqual(h.hot, set())

    def test_echange_pendant_la_lecture(self):
        """Un ordre passé pendant qu'on lisait le compte : la lecture ne l'a peut-être pas vu, on relira."""
        h = self.make()
        self.run_all(h)
        self.clock.t += 700
        h.seen_t = self.clock.t
        h.on_message(trade("BTC", 50_000, 3.0, A, C))
        self.clock.t += 6
        real = self.wire.post

        def post(doc):
            if doc.get("user") == A:
                self.clock.t += 1
                h.on_message(trade("BTC", 50_000, 3.0, A, C))
            return real(doc)
        self.wire.post = post
        h.read(self.wire, key(A))
        self.assertIn(key(A), h.hot)

    def test_longue_coupure_tout_est_relu(self):
        h = self.make()
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.assertEqual(len(self.run_all(h)), 8, "marchés, funding des deux paires en deux pages chacune, trois comptes (les stops attendent)")
        self.clock.t += 300
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.assertFalse(self.read(h), "cinq minutes de silence : rien de perdu")
        self.clock.t += 700
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.assertEqual(sorted(self.read(h)), [A, B, C])

    def test_positions_rafraichies_puis_perimees(self):
        h = self.make()
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.run_all(h)
        h.seen_t = self.clock.t = self.clock.t + 3 * 3600 + 60
        self.assertEqual(sorted(self.read(h)), [A, B], "une position a au plus trois heures")
        self.clock.t += 4 * 3600 + 60
        self.assertEqual(h.rows("BTC"), [], "plus de quatre heures sans lecture : on ne la montre plus")

    def test_sans_le_direct_on_relit_plus_souvent(self):
        h = self.make()
        self.run_all(h)
        self.clock.t += 1300                                              # aucune transaction vue : on ne sait pas qui a bougé
        self.assertEqual(sorted(self.read(h)), [A, B])

    def test_liquidation_touchee(self):
        """Le prix passe le prix de liquidation d'une position : elle est relue tout de suite."""
        h = self.make()
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.run_all(h)
        self.clock.t += 60
        h.on_message(trade("BTC", 53_100, 0.001, C, D))
        self.world.acc[B] = []
        self.assertEqual(self.read(h), [B])
        self.assertEqual([r[0] for r in h.rows("BTC")], [40.0])

    def test_ordres_stop_des_plus_grosses_positions(self):
        h = self.make()
        self.world.orders = {A: [order("BTC", "A", 48_000, "0.0", whole=True)], B: []}
        h._next["stops"] = 1e18
        self.run_all(h)
        self.assertEqual({r[5] for r in map(lambda r: (*r[:5], None if r[5] is None else tuple(r[5])), h.rows("BTC"))}, {None})
        h._next["stops"] = 0.0
        got = self.run_all(h)
        self.assertEqual(got, [("frontendOpenOrders", A)], "la plus grosse position d'abord, une lecture à la fois")
        self.clock.t += 11
        self.assertEqual(self.run_all(h), [("frontendOpenOrders", B)])
        by = {r[0]: r[5] for r in h.rows("BTC")}
        self.assertEqual(by, {40.0: [(48_000.0, 40.0)], -30.0: []})
        self.clock.t += 11
        self.assertEqual(self.run_all(h), [], "relus au plus toutes les deux heures")
        self.world.acc[A] = [("BTC", -5.0, 51_000.0, 58_000.0, 10, 0.0)]  # position retournée : l'ancien stop ne veut plus rien dire
        h.read(self.wire, key(A))
        self.assertEqual({r[0]: r[5] for r in h.rows("BTC")}[-5.0], None)

    def test_compte_illisible_mis_de_cote(self):
        h = self.make()
        self.wire.fail[A] = 500
        with self.assertRaises(IngestError):
            for _ in range(20):
                h.step(self.wire)
        got = self.read(h)
        self.assertEqual(got, [B, C], "les autres comptes passent")
        self.wire.fail.clear()
        self.clock.t += 1801
        self.assertIn(("clearinghouseState", A), self.run_all(h))


class Marches(Base):
    def test_interet_ouvert_et_prix(self):
        h = self.make(symbols=("BTCUSDT", "SOLUSDT", "XYZUSDT"))
        h.read_ctx(self.wire)
        self.assertEqual(h.ctx["BTC"][1:], (100.0, 50_000.0))
        self.assertIsNone(h.ctx["XYZ"], "paire absente de la bourse")
        self.assertEqual(h.mark("BTC"), 50_000.0)
        h.on_message(trade("BTC", 50_123, 0.001, C, D))
        self.assertEqual(h.mark("BTC"), 50_123.0)
        self.clock.t += 600
        self.assertEqual(h.mark("BTC"), 50_000.0, "dernière transaction trop vieille : prix de référence")

    def test_funding_un_mois_puis_heure_par_heure(self):
        h = self.make()
        h.read_ctx(self.wire)
        h.read_rates(self.wire, "BTC")
        n = sum(d["type"] == "fundingHistory" for d in self.wire.asked)
        self.assertEqual(n, 2, "500 heures par demande")
        self.assertEqual(len(h.rates["BTC"]), 32 * 24)
        hours = sorted(h.rates["BTC"])
        self.assertTrue(all(b - a == HOUR for a, b in zip(hours, hours[1:])))
        self.clock.t += 3 * 3600
        h.read_rates(self.wire, "BTC")
        last = [d for d in self.wire.asked if d["type"] == "fundingHistory"][2:]
        self.assertEqual(len(last), 1)
        self.assertGreater(last[0]["startTime"], hours[-1])
        self.assertEqual(max(h.rates["BTC"]) - hours[-1], 3 * HOUR)
        self.clock.t += 60 * 86_400
        h.read_rates(self.wire, "BTC")
        self.assertLessEqual(len(h.rates["BTC"]), 34 * 24, "le funding trop ancien est oublié")

    def test_paire_ajoutee_a_la_bourse_ou_non(self):
        h = self.make(symbols=("BTCUSDT", "XYZUSDT"))
        self.run_all(h)
        self.assertFalse([d for d in self.wire.asked if d.get("coin") == "XYZ"], "rien à demander pour une paire absente")


class Disque(Base):
    def test_reprise(self):
        with tempfile.TemporaryDirectory() as t:
            h = self.make(folder=t)
            self.world.orders = {A: [order("BTC", "A", 48_000, "0.0", whole=True)]}
            h.on_message(trade("BTC", 50_000, 0.001, C, D))
            self.run_all(h)
            self.clock.t += 11
            self.run_all(h)
            h.floor = 1234.5
            h.save()
            g = Hyper(t, ("BTCUSDT", "SOLUSDT"), now=self.clock, link=lambda: self.wire)
            self.assertEqual(sorted(g.rows("BTC"), key=lambda r: r[0]), sorted(h.rows("BTC"), key=lambda r: r[0]))
            self.assertEqual((g.floor, g.board_t, g.rates["BTC"]), (1234.5, h.board_t, h.rates["BTC"]))
            self.assertEqual({k: a.t for k, a in g.accts.items()}, {k: a.t for k, a in h.accts.items()})
            self.assertIsNone(g.error)
            less = Hyper(t, ("BTCUSDT",), now=self.clock)
            self.assertTrue(all(set(a.pos) <= {"BTC"} for a in less.accts.values()))
            self.assertTrue(less.rows("BTC"))
            more = Hyper(t, ("BTCUSDT", "SOLUSDT", "PUMPUSDT"), now=self.clock)
            self.assertEqual((more.rows("BTC"), more.floor, len(more.accts)), ([], 0.0, 3), "nouvelle paire : on connaît les comptes, il faut tous les relire")
            self.assertEqual(more.left(), 3)

    def test_fichier_abime(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "hyper" / "comptes.json.gz"
            p.parent.mkdir()
            good = gzip.compress(json.dumps({"coins": ["BTC"], "board": 1, "floor": 2, "seen": 3, "accounts": [["ab" * 20, 5, 1, {"BTC": [1, 2, None, 3, 0]}, 0, {}]], "rates": {}}).encode())
            for bad in (b"", b"pas du gzip", good[:40], gzip.compress(b"{}"), gzip.compress(b"[1]"), gzip.compress(json.dumps({"coins": 3}).encode())):
                p.write_bytes(bad)
                h = Hyper(t, ("BTCUSDT",), now=Clock())
                self.assertEqual((h.accts, h.board_t, h.floor, h.rates, h.seen_t), ({}, 0.0, 0.0, {}, 0.0), bad[:20])
                self.assertIn("illisible", h.error)
            p.write_bytes(good)
            self.assertEqual(len(Hyper(t, ("BTCUSDT",), now=Clock()).accts), 1)

    def test_sans_dossier(self):
        h = Hyper(None, ("BTCUSDT",))
        h.save()
        self.assertIsNone(h.error)


class Seuils(Base):
    """Chaque seuil et chaque bord du lecteur."""

    def test_reglages(self):
        self.assertEqual((hyper.BUDGET, hyper.HANDS, hyper.W_STATE, hyper.W_LIST, hyper.BOARD_N, hyper.BOARD_S, hyper.BOARD_MAX), (800, 2, 2, 20, 12_000, 86_400, 400_000_000))
        self.assertEqual((hyper.GROUP, hyper.GAIN, hyper.FIRST, hyper.FLOW, hyper.QUIET, hyper.AGAIN), (400, 0.004, 1_600, 20_000, 5, 600))
        self.assertEqual((hyper.FRESH_S, hyper.BLIND_S, hyper.KEEP_S, hyper.GAP_S, hyper.STOPS_N, hyper.STOPS_S, hyper.STOPS_EVERY), (10_800, 1_200, 14_400, 600, 200, 7_200, (6.0, 10.0)))
        self.assertEqual((hyper.CTX_S, hyper.RATE_DAYS, hyper.SAVE_S, hyper.SKIP_S), (120, 32, 300, 1800))
        h = Hyper(None, ("BTCUSDT",))
        self.assertAlmostEqual(h.limiter.rate, 800 / 60)
        self.assertEqual(h.limiter.burst, 60.0)
        self.assertEqual((h.since, h.seen_t, h.ok_t, h.reads, h.fails, h._group, set(h._next.values()), h.floor), (0.0, 0.0, 0.0, 0, 0, [0, 0], {0.0}, 0.0))
        c = hyper.Compte()
        self.assertEqual((c.value, c.t, c.moved, c.last, c.flow, c.pos, c.ts, c.stops), (0.0, 0.0, 0.0, 0.0, 0.0, {}, 0.0, {}))
        nap = object()
        self.assertIs(Hyper(None, ("BTCUSDT",), sleep=nap).limiter.sleep, nap)

    def test_attente_interrompue_par_l_arret(self):
        h = Hyper(None, ("BTCUSDT",))
        self.assertIsNone(h._nap(0.001))
        h.stop_ev.set()
        with self.assertRaises(IngestError) as e:
            h._nap(60)
        self.assertEqual(e.exception.kind, "stop")
        h.limiter.tokens = 1e9
        wire = Wire(small())
        with self.assertRaises(IngestError):
            h.read_ctx(wire)
        self.assertEqual(wire.asked, [], "arrêté : plus aucune demande")

    def test_noms_et_nombres(self):
        self.assertEqual([name_of(x) for x in ("BTC", "xusdusdt", "1000BONKUSDC")], ["BTC", "XUSD", "kBONK"])
        self.assertEqual([hyper.num(x) for x in ("inf", "-inf", "nan", "1e999", None, "x", "0.5")], [None] * 6 + [0.5])

    def test_petits_prix(self):
        """PUMP vaut moins d'un cent : rien ne doit comparer un prix à 1."""
        P = lambda **k: {"assetPositions": [{"position": {"coin": "PUMP", "szi": "-0.5", "entryPx": "0.004", "liquidationPx": "0.009", **k}}]}
        self.assertEqual(positions(P(), {"PUMP"})["PUMP"][:3], (-0.5, 0.004, 0.009))
        self.assertIsNone(positions(P(liquidationPx="0"), {"PUMP"})["PUMP"][2])
        self.assertIsNone(positions(P(liquidationPx="-3"), {"PUMP"})["PUMP"][2])
        self.assertEqual([positions(P(entryPx=x), {"PUMP"}) for x in ("0", "-1")], [{}, {}])
        O = [order("PUMP", "B", 0.006, "0.2"), order("PUMP", "B", 0.005, "9"), {**order("PUMP", "B", 1, "0.2"), "triggerPx": "-0.1"}, order("PUMP", "A", 0.003, "0.1"), order("PUMP", "A", 0.0035, "0.1")]
        self.assertEqual(stops(O, {"PUMP": (-0.5, 0.004, None, 1, 0)}), {"PUMP": [(0.005, 0.5), (0.006, 0.2)]}, "du plus proche au plus loin")
        self.assertEqual(stops(O, {"PUMP": (0.5, 0.004, None, 1, 0)}), {"PUMP": [(0.0035, 0.1), (0.003, 0.1)]})

    def test_direct_messages(self):
        h = self.make()
        h.on_message(json.dumps({"channel": "subscriptionResponse", "data": {"method": "subscribe"}}))
        h.on_message(json.dumps({"channel": "autre", "data": json.loads(trade("BTC", 1, 1, A, B))["data"]}))
        self.assertEqual((h.seen_t, h.px), (0.0, {}))
        T = lambda **k: {**json.loads(trade("BTC", 50_000, 1.0, D, "0x" + "e" * 40))["data"][0], **k}
        h.on_message(json.dumps({"channel": "trades", "data": [T(coin="ETH"), T(px="0"), T(sz="0"), T(px=None)]}))
        self.assertEqual((h.px, h.seen_t, len(h.accts), h.flows), ({}, 0.0, 3, {}), "autre paire, prix ou taille nuls : ignorés")
        h.on_message(json.dumps({"channel": "trades", "data": [T(coin="ETH"), T(users=None), T(users=["zz", 3, "0xabc", "0xabcd", "0x" + "g" * 40]), T()]}))
        self.assertEqual((h.px["BTC"], len(h.accts)), ((50_000.0, self.clock.t), 5), "une ligne abîmée ne fait pas perdre les suivantes")
        since = h.since
        self.clock.t += 600
        h.on_message(trade("BTC", 1, 1e-9, A, B))
        self.assertEqual(h.since, since, "dix minutes pile : pas une coupure")
        self.clock.t += 601
        h.on_message(trade("BTC", 1, 1e-9, A, B))
        self.assertEqual(h.since, self.clock.t)

    def test_direct_seuils(self):
        h = self.make()
        h.accts[key(A)].pos = {"BTC": (-2.0, 50_000.0, None, 1, 0.0)}     # 100 000 $ : 5 % font 5 000 $
        h._saw(A, "BTC", 4_999.0, 7.0)
        self.assertEqual((h.accts[key(A)].moved, h.hot), (0.0, set()))
        h._saw(A, "BTC", 1.0, 8.0)
        h._saw(A, "BTC", 1.0, 9.0)
        a = h.accts[key(A)]
        self.assertEqual((a.moved, a.last, a.flow, h.hot), (8.0, 9.0, 5_001.0, {key(A)}))
        h._saw(D, "BTC", 19_999.0, 9.0)
        self.assertEqual((h.flows, key(D) in h.accts), ({key(D): 19_999.0}, False))
        h._saw(D, "BTC", 1.0, 9.0)
        self.assertEqual((h.flows, h.accts[key(D)].flow, h.accts[key(D)].value), ({}, 20_000.0, 0.0))

    def test_direct_beaucoup_de_petits_comptes(self):
        h = self.make()
        h.flows = {i.to_bytes(20, "big"): (2_000.0 if i < 100 else 1_999.0) for i in range(19_999)}
        h._saw(D, "BTC", 5.0, 1.0)
        self.assertEqual(len(h.flows), 20_000, "vingt mille : gardés")
        h._saw("0x" + "e" * 40, "BTC", 5.0, 1.0)
        self.assertEqual((len(h.flows), set(h.flows.values())), (100, {1_000.0}), "au-delà : ceux qui comptent, et de moitié")

    def test_prix_du_moment(self):
        h = self.make()
        self.assertIsNone(h.mark("BTC"))
        h.px["BTC"], h.ctx["BTC"] = (0.5, self.clock.t), (0.0, 1.0, 0.7)
        self.assertEqual(h.mark("BTC"), 0.5)
        for dt, want in ((239.0, 0.5), (1.0, 0.7)):                       # quatre minutes pile : trop vieux
            self.clock.t += dt
            self.assertEqual(h.mark("BTC"), want)
        h.ctx["BTC"] = None
        self.assertEqual(h.mark("BTC"), 0.5, "rien d'autre : la dernière transaction")

    def test_poids_et_liquidation_passee(self):
        h = self.make()
        c = hyper.Compte()
        c.pos = {"BTC": (-2.0, 1.0, 0.9, 1, 0.0), "SOL": (0.5, 1.0, 0.3, 1, 0.0)}
        self.assertEqual(h._weight(c), 0.0)
        h.ctx = {"BTC": (0.0, 100.0, 1.0), "SOL": None}
        self.assertEqual(h._weight(c), 0.02)
        h.ctx = {"BTC": (0.0, 0.0, 1.0), "SOL": (0.0, 10.0, 1.0)}
        self.assertEqual(h._weight(c), 0.05, "la plus grande part d'un marché ; intérêt ouvert nul : inconnu")
        X = lambda **m: h._crossed(c, m)
        self.assertEqual([X(BTC=0.89), X(BTC=0.9), X(BTC=0.91), X(SOL=0.31), X(SOL=0.3), X(BTC=None), X()], [False, True, True, False, True, False, False])
        c.pos = {"BTC": (2.0, 1.0, None, 1, 0.0)}
        self.assertFalse(X(BTC=0.0001))

    def test_nouveau(self):
        h = self.make()
        N = lambda value=0.5, t=0.0, pos=None: (lambda c: (setattr(c, "t", t), setattr(c, "pos", pos or {}), h._new(c))[2])(hyper.Compte(value))
        self.assertEqual([N(), N(0.0), N(t=5.0), N(pos={"BTC": 1})], [True, False, False, False])
        h.since, h.floor = 5.0, 0.5
        self.assertEqual([N(t=4.0), N(t=5.0), N(0.5), N(0.49)], [True, False, True, False])

    def test_ordre_des_lectures(self):
        """Trois comptes qui viennent de bouger, puis deux autres ; 600 à la fois, les plus gros d'abord."""
        h = self.make()
        h.accts.clear()
        now = h.seen_t = self.clock.t
        h.ctx = {"BTC": (now, 1000.0, 1.0), "SOL": None}
        k = lambda i: i.to_bytes(20, "big")

        def put(i, **o):
            c = h.accts[k(i)] = hyper.Compte(o.pop("value", 0.0))
            for n, v in o.items():
                setattr(c, n, v)
        for i in range(1, 8):                                             # sept comptes qui ont bougé, taille croissante
            put(i, moved=now - 5, last=now - 5, flow=i * 10.0, t=now - 600)
            h.hot.add(k(i))
        h.accts[k(1)].pos = {"BTC": (-30.0, 10.0, None, 1, 0.0)}          # flux 10 $, mais 300 $ de position : le plus gros
        put(8, moved=now - 4.9, flow=9e9)
        put(9, moved=now - 5, flow=9e9, t=now - 599)
        h.hot |= {k(8), k(9), k(99)}                                      # 8 : trop tôt ; 9 : lu il y a moins de dix minutes ; 99 : oublié
        P = lambda q, liq=None: {"BTC": (q, 1.0, liq, 1, 0.0)}
        put(20, pos=P(1.0), t=now - 10_801)
        put(21, pos=P(-2.0), t=now - 10_801)
        put(22, pos=P(9.0), t=now - 10_800)                               # trois heures pile : encore fraîche
        put(23, pos=P(3.0, 1.0), t=now - 31)                              # liquidation passée
        put(24, pos=P(9.0, 1.0), t=now - 30)                              # elle aussi, mais lue il y a trente secondes
        put(25, pos=P(9.0, 0.9), t=now - 31)
        for i in range(1000, 1800):
            put(i, value=float(i))
        h.plan()
        L = list(h._plan)
        num = [(a, int.from_bytes(b, "big")) for a, b in L]
        self.assertEqual(num[:12], [("hot", 1), ("hot", 7), ("hot", 6), ("old", 23), ("old", 21), ("hot", 5), ("hot", 4), ("hot", 3), ("old", 20), ("new", 1799), ("hot", 2), ("new", 1798)])
        self.assertEqual(num[12:15], [("new", 1797), ("new", 1796), ("new", 1795)])
        self.assertTrue(600 <= len(L) < 605)
        self.assertNotIn(k(99), h.hot)
        h.seen_t = now - 600                                              # direct coupé depuis dix minutes : on relit tout ce qui a plus de vingt minutes
        h.accts[k(25)].t, h.accts[k(24)].t = now - 1200, now - 1201
        h.plan()
        old = {int.from_bytes(b, "big") for a, b in h._plan if a == "old"}
        self.assertEqual(old, {20, 21, 22, 23, 24})
        for i in range(5000, 5700):
            put(i, moved=1.0, flow=1.0)
            h.hot.add(k(i))
        h.accts = {x: a for x, a in h.accts.items() if int.from_bytes(x, "big") >= 5000}
        h.plan()
        self.assertTrue(600 <= len(h._plan) < 605)

    def test_un_plan_toutes_les_cinq_secondes(self):
        h = self.make()
        n = []
        h.plan = lambda: n.append(self.clock.t)
        t0 = self.clock.t
        h._next["stops"] = 1e18
        for dt in (0, 1, 3.9, 0.1, 2, 3):
            self.clock.t += dt
            self.assertIsNone(h._pick())
        self.assertEqual([x - t0 for x in n], [0, 5, 10])
        h._plan.extend([("hot", key(A)), ("hot", key(B)), ("hot", b"inconnu"), ("hot", key(C)), ("hot", key(A))])
        h._busy, h._skip = {key(A)}, {key(B): self.clock.t + 0.1, key(C): self.clock.t}
        self.clock.t += 60
        h._skip[key(B)] = self.clock.t + 0.1
        self.assertEqual(h._pick(), ("hot", key(C)), "en cours, mis de côté, oublié : passés")
        self.assertEqual(len(n), 3, "il reste des lectures : pas de nouveau plan")
        self.assertIn(key(C), h._busy)

    def test_stops_a_lire(self):
        h = self.make()
        now = self.clock.t
        h.ctx = {"BTC": (now, 100.0, 1.0), "SOL": None}
        for u, q in ((A, 3.0), (B, -2.0), (C, 0.5)):
            h.accts[key(u)].pos, h.accts[key(u)].t = {"BTC": (q, 1.0, None, 1, 0.0)}, now
        due = lambda: h._stop_due(now)
        self.assertEqual(due(), key(A))
        h.accts[key(A)].ts = now - 7200
        self.assertEqual(due(), key(B), "deux heures pile : pas encore")
        h.accts[key(A)].ts = now - 7201
        self.assertEqual(due(), key(A))
        h.accts[key(A)].t = now - 14_400
        self.assertEqual(due(), key(A))
        h.accts[key(A)].t = now - 14_401
        self.assertEqual(due(), key(B), "position trop vieille")
        h._skip = {key(B): now + 1}
        self.assertEqual(due(), key(C))
        h._skip = {key(B): now}
        self.assertEqual(due(), key(B))
        h._busy = {key(B), key(C)}
        self.assertIsNone(due())
        h._busy, h.ctx = set(), {"BTC": None, "SOL": None}
        self.assertIsNone(due(), "taille du marché inconnue : on attend")
        h.ctx = {"BTC": (now, 100.0, 1.0)}
        for plan, wait in ((True, 10.0), (False, 6.0)):
            h._plan.clear()
            if plan:
                h._plan.append(("new", key(C)))
            h._next.update(stops=now, plan=1e18)
            h._busy = set()
            self.assertEqual(h._pick()[0], "stops")
            self.assertEqual(h._next["stops"], now + wait)
        h._next["stops"], h._busy = now + 0.1, set()
        self.assertIsNone(h._pick())

    def test_refus(self):
        h = self.make()
        for code, kind, text in ((429, "rate", "trop de demandes"), (403, "blocked", "HTTP 403"), (451, "blocked", "HTTP 451"), (500, "http", "HTTP 500")):
            self.wire.fail["metaAndAssetCtxs"] = code
            with self.assertRaises(IngestError) as e:
                h.read_ctx(self.wire)
            self.assertEqual((e.exception.kind, e.exception.status), (kind, code))
            self.assertIn(text, str(e.exception))
        self.assertEqual(h.ok_t, 0.0)
        self.wire.fail.clear()
        h.read_ctx(self.wire)
        self.assertEqual(h.ok_t, self.clock.t)
        self.wire.post = lambda doc: (200, b"<html>")
        with self.assertRaises(IngestError) as e:
            h.read_ctx(self.wire)
        self.assertEqual((e.exception.kind, e.exception.status), ("format", 200))

        def broken(doc):
            raise TimeoutError("trop long")
        self.wire.post = broken
        with self.assertRaises(IngestError) as e:
            h.read_ctx(self.wire)
        self.assertEqual((e.exception.kind, str(e.exception)), ("network", "Hyperliquid injoignable (trop long)"))

    def test_points_depenses(self):
        h = self.make()
        got = []
        h.limiter.acquire = got.append
        h.read(self.wire, key(A))
        h.read_stops(self.wire, key(A))
        h.read_ctx(self.wire)
        h.read_rates(self.wire, "BTC")
        self.assertEqual(got, [2, 20, 20, 45, 45], "500 lignes de funding coûtent 25 points de plus")
        h.read(self.wire, key(D))
        self.assertNotIn(key(D), h.accts, "compte oublié pendant la lecture : on ne le recrée pas")
        n = len(got)
        h.read_stops(self.wire, key(D))
        h.read_stops(self.wire, key(C))
        self.assertEqual(len(got), n, "sans position, pas d'ordres à lire")

    def test_stops_gardes_tant_que_la_position_reste(self):
        h = self.make()
        self.world.orders = {A: [order("BTC", "A", 48_000, "0.0", whole=True)]}
        h.read(self.wire, key(A))
        h.read_stops(self.wire, key(A))
        a = h.accts[key(A)]
        self.world.acc[A] = [("BTC", 0.5, 51_000.0, 45_000.0, 10, 3.0)]   # réduite, toujours acheteuse
        h.read(self.wire, key(A))
        self.assertEqual((a.ts, a.stops), (self.clock.t, {"BTC": [(48_000.0, 40.0)]}))
        self.world.acc[A] = [("BTC", -0.5, 51_000.0, 55_000.0, 10, 3.0)]
        h.read(self.wire, key(A))
        self.assertEqual((a.ts, a.stops), (0.0, {}))
        a.last = a.moved = self.clock.t                                   # échange à la même seconde que la lecture : vu
        h.hot.add(key(A))
        h.read(self.wire, key(A))
        self.assertEqual((a.moved, a.last, h.hot), (0.0, 0.0, set()))

    def test_part_apportee_par_un_groupe(self):
        """Un groupe qui apporte pile 0,4 % des positions du marché : on continue ; juste en dessous : on s'arrête."""
        for size, stops_there in ((0.008, False), (0.0079, True)):
            h = self.make()
            h.ctx = {"BTC": (0.0, 400.0, 1.0), "SOL": None}
            h._group = [0, 1_199]
            c = hyper.Compte(7.0)
            c.pos = {"BTC": (-size, 1.0, None, 1, 0.0), "SOL": (9e9, 1.0, None, 1, 0.0)}
            for _ in range(399):
                h._count(c)
            self.assertEqual(h._group, [399, 1_598])
            h._count(c)
            self.assertEqual((h._group, h.floor), ([0, 1_599], 0.0), "pas avant 1 600 comptes")
            h._plan.extend([("new", key(A)), ("hot", key(B))])
            for _ in range(400):
                h._count(c)
            self.assertEqual(h.floor, 7.0 if stops_there else 0.0, size)
            self.assertEqual(len(h._plan), 1 if stops_there else 2)
        h = self.make()
        h._group = [399, 1_599]
        h.ctx = {"BTC": (0.0, 0.0, 1.0), "SOL": (0.0, 1.0, 1.0)}
        h._count(hyper.Compte(3.0))
        self.assertEqual(h.floor, 3.0, "pile 1 600 comptes, rien apporté")
        h.accts[key(A)].value = 1.0
        h.read(self.wire, key(A), "new")
        self.assertEqual(h._group[0], 0, "déjà arrêté : on ne compte plus")
        h.floor = 0.0
        h.read(self.wire, key(A), "hot")
        self.assertEqual(h._group[0], 0, "seuls les comptes du classement comptent")
        h.read(self.wire, key(A), "new")
        self.assertEqual(h._group[0], 1)

    def test_funding_pages(self):
        """Pages de 500 heures : on demande la suite une demi-heure après la dernière ligne reçue, quatre pages au plus."""
        h = self.make()
        now = int(self.clock.t * 1000)
        first = now - 32 * 24 * HOUR
        h.read_rates(self.wire, "BTC")
        S = [d["startTime"] for d in self.wire.asked]
        got = sorted(h.rates["BTC"])
        self.assertEqual(S, [first, got[499] + HOUR // 2])
        self.wire.asked.clear()
        h.rates["BTC"] = {t: 0.0 for t in got if t >= first + 26 * HOUR}  # presque un mois : il ne manque que la suite
        h.rates["BTC"][first // HOUR * HOUR + 26 * HOUR] = 0.0
        h.read_rates(self.wire, "BTC")
        self.assertEqual(self.wire.asked[0]["startTime"], got[-1] + HOUR // 2)
        self.wire.asked.clear()
        h.rates["BTC"] = {t: 0.0 for t in got if t > first + 27 * HOUR}   # il manque le début : tout est relu
        h.read_rates(self.wire, "BTC")
        self.assertEqual(self.wire.asked[0]["startTime"], first)
        keep = [first - 26 * HOUR, first - 26 * HOUR - 1]
        h.rates["BTC"].update({t: 0.0 for t in keep})
        h.read_rates(self.wire, "BTC")
        self.assertEqual([t in h.rates["BTC"] for t in keep], [True, False])
        asked = []

        def same(doc):                                                    # une bourse qui rend toujours la même page : on ne boucle pas
            asked.append(doc)
            return 200, json.dumps([{"coin": "BTC", "fundingRate": "0.1", "time": first + i * HOUR} for i in range(500)]).encode()
        self.wire.post, h.rates = same, {}
        h.read_rates(self.wire, "BTC")
        self.assertEqual(len(asked), 2)
        asked.clear()

        def slow(doc):                                                    # pages qui avancent d'une heure : quatre au plus
            asked.append(doc)
            return 200, json.dumps([{"coin": "BTC", "fundingRate": "x", "time": doc["startTime"] // HOUR * HOUR + HOUR}] * 400).encode()
        self.wire.post, h.rates = slow, {}
        h.read_rates(self.wire, "BTC")
        self.assertEqual((len(asked), h.rates["BTC"]), (4, {}))
        self.wire.post = lambda doc: (200, b'{"error": 1}')
        with self.assertRaises(IngestError):
            h.read_rates(self.wire, "BTC")

    def test_ce_qui_est_commun_est_lu_a_son_heure(self):
        h = self.make()
        h.accts.clear()
        self.clock.t = 1_798_000_200.0 // 3600 * 3600 + 1000
        t0 = self.clock.t
        log = []
        h.read_ctx = lambda link: log.append(("ctx", self.clock.t - t0)) or h.ctx.update(BTC=(0, 1.0, 1.0), SOL=None)
        h.read_rates = lambda link, c: log.append((c, self.clock.t - t0)) or h.rates.update({c: {int(self.clock.t) // 3600 * HOUR: 0.0}})
        h.save = lambda: log.append(("save", self.clock.t - t0))
        for dt in (0, 119, 1, 180, 2419, 1, 60):
            self.clock.t += dt
            self.assertEqual(h.step(self.wire, chief=False), 1.0)
            h.step(self.wire)
        self.assertEqual([t for k, t in log if k == "ctx"], [0, 120, 300, 2719])
        self.assertEqual([t for k, t in log if k == "BTC"], [0, 2720], "deux minutes après l'heure pile, quand le funding de l'heure est publié")
        self.assertEqual([t for k, t in log if k == "save"], [300, 2719])

    def test_reponse_abimee_ne_bloque_pas(self):
        h = self.make()
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.wire.fail[A] = 429
        with self.assertRaises(IngestError):
            for _ in range(5):
                h.step(self.wire, chief=False)
        self.assertEqual(h._skip, {}, "limite de la bourse : ce n'est pas la faute du compte")

    def test_etat(self):
        h = self.make()
        s = h.status()
        self.assertEqual((s["read"], s["left"], s["quiet"], s["age"], s["feed"], s["feedError"]), (0, 3, None, None, False, None))
        h.on_message(trade("BTC", 50_000, 0.001, C, D))
        self.run_all(h)
        self.clock.t += 7
        s = h.status()
        self.assertEqual((s["read"], s["left"], s["quiet"], s["age"], s["error"], s["board"]), (3, 0, 7.0, 7.0, None, h.board_t))
        h.since = self.clock.t
        self.assertEqual(h.status()["read"], 0)
        a = h.accts[key(A)]
        a.t = self.clock.t - 14_400
        self.assertEqual(len(h.rows("BTC")), 2, "quatre heures pile : encore montrée")
        a.t -= 1
        self.assertEqual(len(h.rows("BTC")), 1)

    def test_dossier_cree_et_garde(self):
        with tempfile.TemporaryDirectory() as t:
            h = self.make(folder=Path(t) / "pas" / "encore" / "la")
            h.accts[key(A)].value = 12.3456
            h.save()
            h.save()
            self.assertIsNone(h.error)
            self.assertEqual(Hyper(h.path.parent.parent, ("BTCUSDT", "SOLUSDT")).accts[key(A)].value, 12.35)
            self.assertEqual([p.name for p in h.path.parent.iterdir()], ["comptes.json.gz"])


class Classement(Base):
    """Le classement public, lu par petits morceaux (le vrai fait environ 40 Mo)."""

    def board(self, rows, cut=65_536, zipped=False, end="]}", pretty=False):
        """Une réponse qui rend au plus `cut` octets à la fois ; rend (lecteur, tailles demandées)."""
        h = self.make()
        raw = ('{"leaderboardRows":[' + ",".join(json.dumps({"ethAddress": "0x%040x" % i, "accountValue": "77.0", "windowPerformances": [["day", {"pnl": v, "roi": "0.1", "vlm": "5"}], ["week", {"pnl": "9999.0", "roi": "0.1", "vlm": "5"}]], "prize": 0, "displayName": None}) for i, v in rows) + end).encode()
        raw = json.dumps(json.loads(raw), indent=2).encode() if pretty else raw                      # comme le vrai, vu le 25 décembre 2026
        raw = gzip.compress(raw) if zipped else raw
        pos, asked = [0], []

        class R:
            headers = {"Content-Encoding": "GZIP"} if zipped else {}

            def __enter__(me):
                return me

            def __exit__(me, *a):
                pass

            def read(me, n):
                asked.append(n)
                x = raw[pos[0]:pos[0] + min(n, cut)]
                pos[0] += len(x)
                return x
        old = hyper.urllib.request.urlopen
        hyper.urllib.request.urlopen = lambda req, timeout=None: asked.append((req.full_url, timeout)) or R()
        self.addCleanup(lambda: setattr(hyper.urllib.request, "urlopen", old))
        return h, asked, len(raw)

    def test_beaucoup_de_morceaux(self):
        """Chaque ligne est lue une fois et une seule, où que tombent les coupures."""
        rows = [(i + 1, f"{'-' if i % 2 else ''}{1000 + i}.5") for i in range(1500)]      # perdre 1 000 $ en annonce autant que les gagner
        for cut, zipped, pretty in ((65_536, False, False), (997, False, False), (61, False, False), (65_536, True, False), (211, True, False), (65_536, False, True), (997, False, True), (61, False, True)):
            h, asked, size = self.board(rows, cut, zipped, pretty=pretty)
            old, hyper.BOARD_N = hyper.BOARD_N, 700
            try:
                self.assertEqual(h.read_board(), 700)
            finally:
                hyper.BOARD_N = old
            got = {int.from_bytes(k, "big"): a.value for k, a in h.accts.items()}
            self.assertEqual(got, {i + 1: 1000.5 + i for i in range(800, 1500)}, (cut, zipped))
            self.assertGreater(size, 65_536 if not zipped else 0)
            self.assertEqual(asked[0], (hyper.BOARD, 60))
            self.assertEqual(asked[1], 65_536)

    def test_valeurs_et_remise_a_zero(self):
        h, _, _ = self.board([(1, "0.5"), (2, "0.0"), (3, "-7.0"), (4, "2.0"), (5, "abc")])
        h.floor, h._group, h._part, h._next["plan"] = 5.0, [3, 9], {"BTC": 1.0}, 9e18
        h._plan.append(("new", key(A)))
        self.assertEqual(h.read_board(), 3)
        self.assertEqual({int.from_bytes(k, "big"): a.value for k, a in h.accts.items()}, {1: 0.5, 3: 7.0, 4: 2.0})
        self.assertEqual((h.floor, h._group, h._part, h._next["plan"], len(h._plan), h.board_t), (0.0, [0, 0], {}, 0.0, 0, self.clock.t))

    def test_trop_gros_coupe_ou_arrete(self):
        old = hyper.BOARD_MAX
        self.addCleanup(lambda: setattr(hyper, "BOARD_MAX", old))
        for more, ok in ((0, True), (-1, False)):
            h, _, size = self.board([(1, "1.0"), (2, "2.0")], 50)
            hyper.BOARD_MAX = size + more
            if ok:
                self.assertEqual(h.read_board(), 2)
            else:
                with self.assertRaisesRegex(IngestError, "trop gros"):
                    h.read_board()
        hyper.BOARD_MAX = old
        for rows, end, text in (([(1, "1.0")], "", "coupé en route"), ([], "]}", "illisible")):
            h, _, _ = self.board(rows, end=end)
            with self.assertRaisesRegex(IngestError, text):
                h.read_board()
            self.assertEqual(len(h.accts), 3, "rien n'est changé")
        h, _, _ = self.board([(1, "1.0")])
        h.stop_ev.set()
        self.assertEqual((h.read_board(), len(h.accts)), (0, 3), "arrêté : rien n'est changé")

    def test_plus_rien_a_voir(self):
        """Une page sans aucun compte : on arrête au premier million d'octets, sans la garder en mémoire."""
        h, asked, size = self.board([], end="]}" + "x" * 3_000_000)
        with self.assertRaisesRegex(IngestError, "illisible"):
            h.read_board()
        self.assertGreater(size, 3_000_000)
        self.assertEqual(len(asked) - 1, 1_000_000 // 65_536 + 1, "arrêté dès le premier million")

    def test_comptes_deja_connus(self):
        """Hors du nouveau classement, on garde qui a une position ou vient d'être vu dans le direct ; les autres partent."""
        h, _, _ = self.board([(1, "9.0")])
        with h.lock:
            h.accts.clear()
            for i, (pos, value) in enumerate((({}, 5.0), ({"BTC": object()}, 6.0), ({}, 7.0), ({}, 8.0))):
                a = h.accts[(i + 1).to_bytes(20, "big")] = hyper.Compte()
                a.pos, a.value = pos, value
            h.hot.add((3).to_bytes(20, "big"))
        self.assertEqual(h.read_board(), 1)
        self.assertEqual({int.from_bytes(k, "big"): a.value for k, a in h.accts.items()}, {1: 9.0, 2: 0.0, 3: 0.0})


class Boucle(Base):
    """La boucle d'un lecteur : attentes après une panne, erreur effacée dès que ça repart."""

    def run_it(self, steps):
        h = self.make()
        seq, naps, seen = list(steps), [], []

        def step(link, chief):
            x = seq.pop(0)
            seen.append(h.error)
            if isinstance(x, Exception):
                raise x
            return x
        h.step = step
        h.limiter.penalize = lambda s: naps.append(("limite", s))
        h.limiter.rate = 10.0
        h.stop_ev = type("E", (), {"is_set": lambda me: not seq, "wait": lambda me, s=None: naps.append(s)})()
        h._run(True)
        return h, naps, seen

    def test_attentes(self):
        E = IngestError
        h, naps, seen = self.run_it([E("a", "network"), E("b", "http", 500), E("c", "network"), 0.0, 1.0, E("d", "blocked", 403), ValueError("bizarre"), KeyError("x"), 0.0, E("e", "network")])
        self.assertEqual(naps, [2.0, 4.0, 8.0, 1.0, 900.0, 4.0, 8.0, 2.0])
        self.assertEqual(seen, [None, "a", "b", "c", None, None, "d", "ValueError: bizarre", "KeyError: 'x'", None])
        self.assertEqual((h.fails, h.error, h.limiter.rate), (7, "e", 10.0))
        h, naps, _ = self.run_it([E("a", "network")] * 9)
        self.assertEqual(naps, [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0, 60.0, 60.0])
        h, naps, _ = self.run_it([ValueError("a")] * 7)
        self.assertEqual(naps, [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0])
        h, naps, _ = self.run_it([1.0, E("plus rien", "network"), 1.0, 0.0])
        self.assertIsNone(h.error)
        h, naps, _ = self.run_it([E("plus rien", "network"), 1.0])
        self.assertEqual(h.error, "plus rien", "rien à lire ne veut pas dire que ça remarche")

    def test_trop_de_demandes_ralentit_pour_de_bon(self):
        h, naps, _ = self.run_it([IngestError("x", "rate", 429)] * 2)
        self.assertEqual(naps, [("limite", 60.0), 60.0, ("limite", 60.0), 60.0])
        self.assertAlmostEqual(h.limiter.rate, 4.9)
        h, _, _ = self.run_it([IngestError("x", "rate", 429)] * 9)
        self.assertAlmostEqual(h.limiter.rate, 800 / 240, 6)

    def test_arret(self):
        h, naps, seen = self.run_it([IngestError("arrêt", "stop"), 0.0])
        self.assertEqual((naps, len(seen), h.fails), ([], 1, 0))

    def test_funding_redemande_dans_dix_minutes_s_il_a_rate(self):
        h = self.make()
        h.accts.clear()
        n = []

        def rates(link, c):
            n.append(self.clock.t - t0)
            raise IngestError("raté", "http")
        h.read_rates, h.save, t0 = rates, lambda: None, self.clock.t
        for dt in (0, 599, 1):
            self.clock.t += dt
            try:
                h.step(self.wire)
            except IngestError:
                pass
        self.assertEqual(n, [0, 600])
        h.read_rates = lambda link, c: n.append(c)
        n.clear()
        h._next["rates"] = 0.0
        now = int(self.clock.t * 1000)
        h.rates = {"BTC": {now - HOUR: 0.0, now - 9 * HOUR: 0.0}, "SOL": {now - HOUR + 1: 0.0}}
        h.step(self.wire)
        self.assertEqual(n, ["BTC"], "une heure pile : la suivante est publiée")

    def test_lectures_comptees(self):
        h = self.make()
        h._next["stops"] = 1e18
        self.run_all(h)
        self.assertEqual(h.reads, 3)


class Fil(unittest.TestCase):
    """Connexion : mandataire du système, connexion fermée par le serveur, une seule nouvelle tentative."""

    def fake(self, proxy=None, fail=0, will_close=False):
        made = []

        class Conn:
            def __init__(me, host, port, timeout=None):
                me.to, me.tunnel, me.sent, me.closed = (host, port, timeout), None, [], False
                made.append(me)

            def set_tunnel(me, *a):
                me.tunnel = a

            def request(me, *a):
                me.sent.append(a)
                if len(made) <= fail:
                    raise ConnectionResetError("fermée")

            def getresponse(me):
                return type("R", (), {"status": 200, "will_close": will_close, "headers": {}, "read": lambda s, *a: b"{}"})()

            def close(me):
                me.closed = True
        old = hyper.proxy_for, hyper.http, hyper.net
        hyper.proxy_for = lambda host, tls: proxy
        hyper.http = type("H", (), {"client": type("C", (), {"HTTPSConnection": Conn, "HTTPConnection": Conn, "HTTPException": OSError})})
        hyper.net = type("N", (), {"ACCEPT": {}, "body": staticmethod(lambda r: r.read())})
        self.addCleanup(lambda: [setattr(hyper, n, v) for n, v in zip(("proxy_for", "http", "net"), old)])
        return made

    def test_mandataire(self):
        made = self.fake(("proxy.local", 3128, "Basic abc"))
        Link().post({})
        Link("https://x.test:8443/a/").post({})
        Link("http://x.test:81").post({})
        self.assertEqual([(c.to, c.tunnel) for c in made], [(("proxy.local", 3128, 15.0), ("api.hyperliquid.xyz", 443, {"Proxy-Authorization": "Basic abc"})),
                                                          (("proxy.local", 3128, 15.0), ("x.test", 8443, {"Proxy-Authorization": "Basic abc"})), (("x.test", 81, 15.0), None)])
        self.assertEqual([c.sent[0][:2] for c in made], [("POST", "/info"), ("POST", "/a/info"), ("POST", "/info")])
        made = self.fake(("proxy.local", 3128, None))
        Link().post({})
        self.assertIsNone(made[0].tunnel[2])
        made = self.fake(None)
        Link().post({})
        self.assertEqual((made[0].to, made[0].tunnel), (("api.hyperliquid.xyz", None, 15.0), None))

    def test_reprise(self):
        made = self.fake(fail=9)
        with self.assertRaises(ConnectionError):
            Link().post({})
        self.assertEqual((len(made), made[0].closed), (1, True), "connexion neuve qui échoue : pas de deuxième essai")
        made = self.fake()
        link = Link()
        link.post({})
        link.post({})
        self.assertEqual((len(made), len(made[0].sent)), (1, 2))
        made[0].request = lambda *a: (_ for _ in ()).throw(ConnectionResetError("fermée entre-temps"))
        self.assertEqual(link.post({}), (200, b"{}"))
        self.assertEqual((len(made), made[0].closed), (2, True))
        link.close()
        link.close()
        self.assertTrue(made[1].closed)
        made = self.fake(will_close=True)
        link = Link()
        link.post({})
        self.assertEqual((made[0].closed, link.c), (True, None), "le serveur ferme après sa réponse")


class Reseau(unittest.TestCase):
    """Vraies connexions, sur un faux serveur local."""

    def setUp(self):
        self.world = World(n=300)
        self.srv = FakeHyper(self.world)
        self.addCleanup(self.srv.close)

    def make(self, folder=None, feed="ws://127.0.0.1:9/ws"):
        h = Hyper(folder, ("BTCUSDT", "SOLUSDT"), link=lambda: Link(self.srv.url), board=self.srv.url + "/leaderboard", feed=feed)
        h.limiter.rate = h.limiter.burst = h.limiter.tokens = 1e6
        self.addCleanup(h.stop)
        return h

    def wait(self, cond, s=20.0):
        end = time.time() + s
        while time.time() < end and not cond():
            time.sleep(0.02)
        self.assertTrue(cond())

    def test_classement(self):
        h = self.make()
        self.assertEqual(h.read_board(), 300)
        self.assertEqual(set(h.accts), {key(u) for u in self.world.value})
        self.assertLess(max(abs(h.accts[key(u)].value - v) for u, v in self.world.value.items()), 1e-6)
        old = hyper.BOARD_N
        hyper.BOARD_N = 50
        self.addCleanup(lambda: setattr(hyper, "BOARD_N", old))
        g = self.make()
        self.assertEqual(g.read_board(), 50)
        self.assertEqual(min(a.value for a in g.accts.values()), sorted((round(v, 6) for v in self.world.value.values()), reverse=True)[49])

    def test_classement_change_ou_coupe(self):
        h = self.make()
        h.accts[key(A)] = hyper.Compte(3.0)
        for raw, word in ((b'{"rows":[]}', "format"), (b"", "format"), (self.world.board()[:-40], "coup")):
            self.world.board = lambda raw=raw: raw
            with self.assertRaises(IngestError) as e:
                h.read_board()
            self.assertIn(word, str(e.exception))
        self.assertEqual((list(h.accts), h.board_t), ([key(A)], 0.0), "l'ancienne liste reste")

    def test_classement_suivant_garde_les_positions(self):
        h = self.make()
        h.accts[key(A)], h.accts[key(B)] = hyper.Compte(3.0), hyper.Compte(3.0)
        h.accts[key(A)].pos, h.floor = {"BTC": (1.0, 5.0, None, 1, 0.0)}, 77.0
        h.read_board()
        self.assertIn(key(A), h.accts)
        self.assertNotIn(key(B), h.accts)
        self.assertEqual((h.accts[key(A)].value, h.floor), (0.0, 0.0))

    def test_connexion_gardee(self):
        link = Link(self.srv.url)
        for _ in range(20):
            self.assertEqual(link.post({"type": "metaAndAssetCtxs"})[0], 200)
        self.assertEqual(len(self.srv.conns), 1)
        link.c.sock.close()                                               # le serveur a refermé entre-temps : une nouvelle connexion, sans erreur
        self.assertEqual(link.post({"type": "metaAndAssetCtxs"})[0], 200)
        link.close()
        dead = Link("http://127.0.0.1:9")
        with self.assertRaises(ConnectionError):
            dead.post({"type": "x"})

    def test_de_bout_en_bout(self):
        ws = FakeWSServer(feed_script(self.world, 0.01))
        self.addCleanup(ws.close)
        with tempfile.TemporaryDirectory() as t:
            h = self.make(t, f"ws://127.0.0.1:{ws.port}/ws")
            h.start()
            self.wait(lambda: h.board_t and not h.left() and h.ctx and h.rates.get("SOL") and h.seen_t)
            time.sleep(0.3)
            for c in ("BTC", "SOL"):
                want = sorted(p[1] for L in self.world.acc.values() for p in L if p[0] == c)
                got = sorted(r[0] for r in h.rows(c))
                self.assertEqual(len(got), len(want))
                for a, b in zip(got, want):
                    self.assertAlmostEqual(a, b, 6)
            s = h.status()
            self.assertTrue(s["feed"])
            self.assertIsNone(s["error"])
            self.assertLessEqual(len(self.srv.conns), hyper.HANDS)
            h.stop()
            self.assertEqual(len(Hyper(t, ("BTCUSDT", "SOLUSDT")).rows("BTC")), len(h.rows("BTC")), "enregistré à l'arrêt")
            for x in h.threads:
                x.join(5)
                self.assertFalse(x.is_alive())
            h.start()
            self.assertFalse(any(x.is_alive() for x in h.threads), "arrêté : il ne repart pas (réglages changés pendant l'ouverture)")

    def test_classement_rate(self):
        """Classement en panne : on réessaie après 2, 4, 8, 16 puis 30 minutes ; réussi, on n'y revient qu'après une semaine."""
        h = Hyper(None, ("BTCUSDT",))
        t, tries, ok = [1e9], [], [False]
        h.now = lambda: t[0]

        def board():
            tries.append(t[0] - 1e9)
            if not ok[0]:
                raise OSError("coupé")
            h.board_t = t[0]
        h.read_board = board
        ends = [20_000.0]

        def wait(s=None):
            t[0] += 1.0
            return h.stop_ev.is_set()
        h.stop_ev = type("E", (), {"is_set": lambda me: t[0] - 1e9 > ends[0], "wait": lambda me, s=None: wait(s)})()
        h._watch()
        self.assertEqual([round(b - a) for a, b in zip(tries, tries[1:])][:6], [120, 240, 480, 960, 1800, 1800])
        self.assertIn("OSError: coupé", h.board_error)
        ok[0], ends[0] = True, 60_000.0
        tries.clear()
        h._watch()
        self.assertEqual((len(tries), h.board_error), (1, None))

    def test_une_grosse_demande_passe_aussi(self):
        """Vu sur la vraie bourse : la lecture des comptes (2 points) prenait chaque point dès qu'il arrivait, et le funding (45 points) attendait pour toujours."""
        h = Hyper(None, ("BTCUSDT",))
        h.limiter.rate, h.limiter.tokens = 400.0, 0.0
        n, got = [0], []

        class L:
            def post(self, doc):
                time.sleep(0.002)
                n[0] += 1
                return 200, b"{}"

        def small_ones():
            try:
                while True:
                    h._ask(L(), {}, 2)
            except IngestError:
                pass
        T = [threading.Thread(target=small_ones, daemon=True) for _ in range(2)]
        for t in T:
            t.start()
        big = threading.Thread(target=lambda: got.append(h._ask(L(), {}, 45)), daemon=True)
        time.sleep(0.05)
        big.start()
        big.join(3.0)
        done = bool(got)
        h.stop_ev.set()
        for t in T:
            t.join(2.0)
        self.assertTrue(done, "la grosse demande n'est jamais passée")
        self.assertGreater(n[0], 5, "les petites non plus ne sont pas bloquées")

    def test_trop_de_demandes(self):
        h = self.make()
        self.srv.refuse = [429]
        rate = h.limiter.rate
        naps = []
        h.stop_ev.wait = lambda s=None: naps.append(s) or len(naps) > 3
        t = threading.Thread(target=h._run, args=(True,), daemon=True)
        h.limiter.sleep = lambda s: naps.append(("limite", s)) or setattr(h.limiter, "not_before", 0.0)
        t.start()
        self.wait(lambda: naps)
        self.assertEqual(naps[0], 60.0, "une minute de pause")
        self.wait(lambda: self.srv.count("metaAndAssetCtxs") >= 1)
        self.assertAlmostEqual(h.limiter.rate, rate * 0.7)
        h.stop_ev.set()

    def test_budget(self):
        """Jamais plus de 800 points par minute, réserve de départ comprise : la limite de la bourse est de 1 200."""
        t = [0.0]
        h = Hyper(None, ("BTCUSDT",), now=lambda: 1e9 + t[0])
        lim = h.limiter
        lim.now, lim.sleep, lim.t = (lambda: t[0]), (lambda s: t.__setitem__(0, t[0] + max(s, 1e-6))), 0.0
        spent = []
        while t[0] < 300:
            lim.acquire(2)
            spent.append((t[0], 2))
            if len(spent) % 40 == 0:
                lim.acquire(20)
                spent.append((t[0], 20))
        worst = max(sum(w for x, w in spent if a <= x < a + 60) for a in range(0, 240, 5))
        self.assertLessEqual(worst, hyper.BUDGET + 60 + 20)
        self.assertGreater(worst, hyper.BUDGET * 0.95)


if __name__ == "__main__":
    unittest.main()
