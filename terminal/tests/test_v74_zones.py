"""V74 : carnet des zones de squeeze (data/zones.py), leur mesure (engine/preuve.py), leur adresse et leur volet dans la page Quant."""
from __future__ import annotations
import gzip
import json
import math
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from data.zones import Zones
from engine import preuve as pv
from tests.test_v69 import PAGE, node
from tests.test_v73_page import HYP

M5, H, DAY = pv.M5, 3_600_000, pv.DAY
T0 = 1_798_300_800_000 // H * H                     # une heure ronde de décembre 2026


def lecture(px=100.0, up=(104.0, 105.0), dn=(97.0, 96.0), side=0, enough=True):
    """Ce que rend la page des vraies positions, réduit à ce qui sert ici."""
    f = lambda z: {"first": {"near": z[0], "far": z[1], "usd": 45e6, "stop": 0.31234} if z else None}
    return {"ready": True, "enough": enough, "price": px, "signs": {"side": side}, "exits": {"short": f(up), "long": f(dn)}}


def bougies(t, *rows):
    """Bougies de 5 minutes qui se suivent à partir de t : (haut, bas, clôture)."""
    return [(t + i * M5, *r) for i, r in enumerate(rows)]


class MesureTest(unittest.TestCase):
    def test_releve(self):
        s = pv.snap(lecture(px=100.123456789, side=-1))
        self.assertEqual(s, [100.1235, -1, [104.0, 105.0, 45000000, 0.31], [97.0, 96.0, 45000000, 0.31]])
        self.assertEqual(pv.snap(lecture(up=None))[2], 0)
        self.assertIsNone(pv.snap(lecture(enough=False)))                 # moins de la moitié des positions lues : rien n'est noté
        self.assertIsNone(pv.snap({"ready": False}))

    def test_cas_ouverts(self):
        z = [104.0, 105.0, 1, 0]
        self.assertEqual(pv.wanted("BTC", [100.0, 0, z, 0]), [("zone", 1, 104.0, 105.0)])
        self.assertEqual(pv.wanted("BTC", [100.0, -1, z, [97.0, 96.0, 1, 0]]), [("zone", 1, 104.0, 105.0), ("annonce", 1, 104.0, 105.0), ("zone", -1, 97.0, 96.0)])
        self.assertEqual([x[:2] for x in pv.wanted("BTC", [100.0, 1, z, [97.0, 96.0, 1, 0]])], [("zone", 1), ("zone", -1), ("annonce", -1)])
        self.assertEqual(pv.wanted("BTC", [100.0, -1, [100.3, 101.0, 1, 0], [99.7, 99.0, 1, 0]]), [])   # déjà dans la zone

    def test_prix_en_face(self):
        c = pv.open_case("BTC", "zone", 1, 104.0, 105.0, 100.0, T0)
        self.assertAlmostEqual(c["yes"] / 100.0, 100.0 / c["no"])         # même rapport de prix des deux côtés
        self.assertLess(c["no"], 100.0)
        c = pv.open_case("BTC", "zone", -1, 97.0, 96.0, 100.0, T0)
        self.assertGreater(c["no"], 100.0)
        self.assertIsNone(pv.open_case("BTC", "zone", 1, 100.2, 105.0, 100.0, T0))

    def test_suite(self):
        c = pv.open_case("BTC", "zone", 1, 100.0, 103.0, 96.0, T0)
        r = pv.run_case(c, 100.0, T0)
        self.assertAlmostEqual(r["yes"], 103.0)                           # la largeur de la zone
        self.assertAlmostEqual(r["no"], 100 / 1.03)
        r = pv.run_case({**c, "far": 100.1, "w": -1}, 100.0, T0)
        self.assertAlmostEqual(r["yes"], 100 / 1.01)                      # au moins 1 % du prix, vers le bas
        self.assertAlmostEqual(r["no"], 101.0)

    def test_marche(self):
        def go(way, *rows):
            c = pv.open_case("BTC", "zone", way, 104.0 if way > 0 else 97.0, 105.0, 100.0, T0)
            return pv.walk(c, bougies(T0, *rows)), c
        (r, t, px), _ = go(1, (101, 99, 100), (104, 100, 103))
        self.assertEqual((r, t, px), (1, T0 + 2 * M5, 103))
        self.assertEqual(go(1, (101, 96.1, 97))[0][0], 0)                 # 100 × 100 / 104 = 96,15
        self.assertEqual(go(1, (101, 96.2, 97))[0][0], None)
        self.assertEqual(go(1, (104, 96, 100))[0][0], -1)                 # les deux dans la même bougie : on ne sait pas
        self.assertEqual(go(-1, (101, 97, 98))[0][0], 1)
        self.assertEqual(go(-1, (103.1, 99, 103))[0][0], 0)
        self.assertEqual(go(-1, (103.0, 97.1, 99))[1]["seen"], T0 + M5)
        c = pv.open_case("BTC", "zone", 1, 104.0, 105.0, 100.0, T0)
        self.assertEqual(pv.walk(c, bougies(T0 - M5, (110, 90, 100)))[0], None)   # avant le cas : ne compte pas
        self.assertEqual(pv.walk(c, bougies(T0 + 14 * DAY, (110, 99, 100)))[0], -2)
        self.assertEqual(pv.walk(c, bougies(T0 + 14 * DAY - M5, (110, 99, 100)))[0], 1)

    def test_bilan(self):
        self.assertEqual(pv.rate([])["say"], "tot")
        ind = lambda n, k: [(i % 30, 1 if i < k else 0) for i in random.Random(1).sample(range(n), n)]
        self.assertEqual(pv.rate(ind(39, 39))["say"], "tot")
        self.assertEqual(pv.rate([(i % 19, 1) for i in range(200)])["say"], "tot")        # pas assez de jours
        self.assertEqual(pv.rate(ind(300, 200))["say"], "oui")
        self.assertEqual(pv.rate(ind(300, 100))["say"], "non")
        r = pv.rate(ind(300, 160))
        self.assertEqual(r["say"], "pareil")
        self.assertAlmostEqual(r["p"], 160 / 300)
        self.assertTrue(r["lo"] < 0.5 < r["p"] < r["hi"])
        a = pv.rate([(d, 1) for d in range(60)])                          # tout oui, jours différents
        self.assertEqual((a["say"], round(a["lo"], 2)), ("oui", round(1 / (1 + pv.Z ** 2 / 60), 2)))

    def test_cas_du_meme_jour(self):
        """Dix cas d'un même jour qui disent tous pareil ne font qu'une preuve : la marge s'élargit."""
        seul = pv.rate([(i, 1 if i % 3 else 0) for i in range(300)])
        rnd = [(i // 10, 1 if (i // 10) % 3 else 0) for i in range(300)]
        self.assertEqual(seul["say"], "oui")
        b = pv.rate(rnd)
        self.assertAlmostEqual(b["p"], seul["p"])
        self.assertEqual(b["say"], "pareil")
        self.assertGreater(b["hi"] - b["lo"], 2.5 * (seul["hi"] - seul["lo"]))

    def test_pile_ou_face(self):
        """Prix au hasard : la mesure doit répondre 50 %, pour les trois questions."""
        rnd, got = random.Random(74), {"zone": [], "suite": []}
        for n in range(1500):
            c = pv.open_case("X", "zone", rnd.choice((1, -1)), 1.0, 1.0, 1.0 / (1 + rnd.choice((1, -1)) * 0.02), T0)
            c = c or pv.open_case("X", "zone", -1, 1.0, 1.0, 1.0 / 0.98, T0)
            x, t, r = math.log(c["p"]), T0, None
            while r is None:
                a = x
                x += rnd.gauss(0, 0.003)
                r, end, px = pv.walk(c, [(t, math.exp(max(a, x)), math.exp(min(a, x)), math.exp(x))])
                t += M5
            got["zone"].append(r)
            if r == 1:
                s, r = pv.run_case(c, px, end), None
                while r is None:
                    a = x
                    x += rnd.gauss(0, 0.003)
                    r, end, _ = pv.walk(s, [(t, math.exp(max(a, x)), math.exp(min(a, x)), math.exp(x))])
                    t += M5
                got["suite"].append(r)
        for k, v in got.items():
            v = [r for r in v if r >= 0]
            self.assertLess(abs(sum(v) / len(v) - 0.5), 3.3 * 0.5 / math.sqrt(len(v)), k)

    def test_attente(self):
        b = {"say": "tot", "n": 10, "days": 5}
        self.assertEqual(pv.left_days(b, 5.0), 15)                        # il manque 30 cas à 2 par jour, et 15 jours à 1 par jour
        self.assertEqual(pv.left_days({**b, "n": 4}, 5.0), 45)
        self.assertEqual(pv.left_days({**b, "say": "oui"}, 5.0), 0)
        self.assertIsNone(pv.left_days(b, 0.5))
        self.assertIsNone(pv.left_days({**b, "n": 2}, 5.0))
        self.assertEqual((pv.left_days(b, 1.0), pv.left_days({**b, "n": 3, "days": 3}, 6.0)), (3, 74))    # un jour et trois cas suffisent pour un rythme
        self.assertEqual(pv.left_days({**b, "n": 39, "days": 39}, 39.0), 1)

    def test_limites_exactes(self):
        z = lambda a: [a, a * 1.01, 1, 0]
        self.assertEqual([len(pv.wanted("X", [1000.0, 0, z(p), 0])) for p in (1004.1, 1003.9)], [1, 0])
        self.assertEqual([len(pv.wanted("X", [1000.0, 0, 0, z(p)])) for p in (995.9, 996.1)], [1, 0])
        self.assertEqual([pv.open_case("X", "zone", 1, p, p, 1000.0, T0) is None for p in (1004.1, 1003.9)], [False, True])
        jours = lambda n, d: pv.rate([(i % d, 1) for i in range(n)])["say"]
        self.assertEqual([jours(40, 40), jours(39, 39), jours(80, 20), jours(80, 19)], ["oui", "tot", "oui", "tot"])
        c = pv.open_case("X", "zone", 1, 104.0, 105.0, 100.0, T0)
        self.assertEqual(pv.walk(dict(c), [(T0 + pv.MAX_DAYS * DAY - M5, 101, 99, 100)])[0], None)
        self.assertEqual(pv.walk(dict(c), [(T0 + pv.MAX_DAYS * DAY, 200, 99, 100)])[0], -2)
        d = pv.open_case("X", "zone", -1, 80.0, 79.0, 100.0, T0)
        self.assertEqual((d["no"], pv.walk(dict(d), [(T0, 125.0, 99, 100)])[0]), (125.0, 0))              # prix touché pile : compté
        e = pv.open_case("X", "zone", 1, 125.0, 126.0, 100.0, T0)
        self.assertEqual((e["no"], pv.walk(dict(e), [(T0, 101, 80.0, 100)])[0]), (80.0, 0))

    def test_bilan_par_question(self):
        """Refait à la main : les cas sans réponse sont comptés à part, les jours sont ceux de l'ouverture."""
        C = [{"c": "BTC", "k": "zone", "w": 1, "t": T0 + d * DAY, "r": r} for d, r in ((0, 1), (0, 0), (1, 1), (2, -1), (3, -2), (4, -3))] + [{"c": "SOL", "k": "zone", "w": 1, "t": T0, "r": 0}]
        a, b = pv.bilan(C), pv.bilan(C, "BTC")
        self.assertEqual((a["zone"]["n"], a["zone"]["days"], a["zone"]["p"], a["zone"]["lost"], a["suite"]["n"], a["suite"]["lost"]), (4, 2, 0.5, 3, 0, 0))
        self.assertEqual((b["zone"]["n"], b["zone"]["days"], round(b["zone"]["p"], 3)), (3, 2, 0.667))


class CarnetTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now, self.rows, self.see, self.asked = T0 + 120_000, {"BTCUSDT": [], "SOLUSDT": []}, {"BTCUSDT": lecture(), "SOLUSDT": lecture(up=None, dn=None)}, []

    def make(self, coins=None):
        def read(s):
            self.asked.append(s)
            return self.see[s]
        return Zones(self.dir, coins or {"BTCUSDT": "BTC", "SOLUSDT": "SOL"}, read, lambda s, since: [b for b in self.rows[s] if b[0] >= since - M5], lambda: self.now)

    def lines(self, name):
        return [json.loads(x) for x in (self.dir / "zones" / name).read_text(encoding="utf-8").splitlines()]

    def test_un_releve_par_heure(self):
        z = self.make()
        for k in range(5):
            z.tick()
            self.now += 60_000
        self.assertEqual(self.asked, ["BTCUSDT", "SOLUSDT"])              # une seule lecture par crypto et par heure
        L = self.lines("2026-12.jsonl")
        self.assertEqual([x[1] for x in L], ["BTC", "SOL"])
        self.assertEqual(L[0], [T0 + 120_000, "BTC", 100.0, 0, [104.0, 105.0, 45000000, 0.31], [97.0, 96.0, 45000000, 0.31]])
        self.now = T0 + H
        z.tick()
        self.assertEqual((z.hours, len(self.lines("2026-12.jsonl"))), (2, 4))
        self.assertEqual(set(z.open), {"BTC|zone|1", "BTC|zone|-1"})      # toujours les mêmes cas : pas de doublon
        self.assertEqual(z.open["BTC|zone|1"]["t"], T0 + 120_000)

    def test_lecture_incomplete(self):
        self.see = {s: lecture(enough=False) for s in self.see}
        z = self.make()
        for k in range(120):                                              # deux minutes à un battement par seconde
            z.tick()
            self.now += 1000
        self.assertEqual(len(self.asked), 4)                              # une fois par minute, pas à chaque seconde
        self.assertFalse((self.dir / "zones").exists())
        self.assertIsNone(z.page("BTCUSDT")["since"])
        self.see["BTCUSDT"] = lecture()
        self.now += 60_000
        z.tick()
        self.assertEqual(z.hours, 1)

    def test_cas_juge_puis_suite(self):
        self.see["BTCUSDT"] = lecture(side=-1)
        z = self.make()
        z.tick()
        self.assertEqual(set(z.open), {"BTC|zone|1", "BTC|annonce|1", "BTC|zone|-1"})
        a = T0 + M5
        self.rows["BTCUSDT"] = [(T0, 200, 50, 100)] + bougies(a, (101, 99, 100), (104.5, 100, 104.2))    # la bougie en cours au moment du relevé ne compte pas
        self.now = a + 2 * M5 - 1000
        z.tick()
        self.assertEqual(len(z.done), 0)                                  # la bougie qui touche la zone n'est pas finie
        self.now = a + 2 * M5 + 1000
        z.tick()
        self.assertEqual({(x["k"], x["w"], x["r"]) for x in z.done}, {("zone", 1, 1), ("annonce", 1, 1), ("zone", -1, 0)})     # 104,5 : aussi loin de l'autre côté que 97
        self.assertEqual({x["end"] for x in z.done}, {a + 2 * M5})
        s = z.open["BTC|suite|1"]
        self.assertAlmostEqual(s["p"], 104.2)
        self.assertEqual(s["t"], a + 2 * M5)
        self.rows["BTCUSDT"] += bougies(a + 2 * M5, (104.2, 102, 102.1), (104, 103, 103.5))
        self.now += 2 * M5
        z.tick()
        self.assertEqual([(x["k"], x["r"]) for x in z.done[3:]], [("suite", 0)])
        self.assertEqual(len(self.lines("cas.jsonl")), 4)
        p = z.page("BTCUSDT")
        self.assertEqual((p["all"]["zone"]["n"], p["all"]["zone"]["p"], p["one"]["suite"]["n"], p["coin"]), (2, 0.5, 1, "BTC"))
        self.assertEqual(z.page("SOLUSDT")["one"]["zone"]["n"], 0)

    def test_reouverture(self):
        z = self.make()
        z.tick()
        self.rows["BTCUSDT"] = bougies(T0, *[(100.5, 99.5, 100)] * 40, (104, 100, 104))
        self.now = T0 + 20 * M5
        z.tick()
        z = self.make()                                                   # relancé : les cas en cours, le premier relevé et les heures sont là
        self.assertEqual((z.since, z.hours, set(z.open)), (T0 + 120_000, 2, {"BTC|zone|1", "BTC|zone|-1"}))
        self.now = T0 + 60 * M5
        z.tick()
        self.assertEqual({(x["k"], x["w"], x["r"], x["end"]) for x in z.done}, {("zone", 1, 1, T0 + 41 * M5), ("zone", -1, 0, T0 + 41 * M5)})
        self.assertEqual(len(self.make().done), 2)

    def test_arret_brutal(self):
        """Arrêt entre l'écriture du cas jugé et celle du suivi, ligne coupée : rien n'est compté deux fois."""
        z = self.make()
        z.tick()
        keep = (self.dir / "zones" / "suivi.json").read_text(encoding="utf-8")
        self.rows["BTCUSDT"] = bougies(T0 + M5, (104, 100, 104))
        self.now = T0 + 2 * M5
        z.tick()
        (self.dir / "zones" / "suivi.json").write_text(keep, encoding="utf-8")
        with open(self.dir / "zones" / "cas.jsonl", "a", encoding="utf-8") as f:
            f.write((self.dir / "zones" / "cas.jsonl").read_text(encoding="utf-8") + '["BTC","zo')
        z = self.make()
        self.assertEqual(len(z.done), 2)
        self.assertEqual(set(z.open), set())
        (self.dir / "zones" / "suivi.json").write_text("{", encoding="utf-8")
        self.assertEqual(len(self.make().done), 2)

    def test_trou_dans_les_bougies(self):
        """Terminal éteint trop longtemps : les bougies manquent, le cas est fermé sans réponse et le dit."""
        z = self.make()
        z.tick()
        self.rows["BTCUSDT"] = bougies(T0 + M5, (101, 99, 100)) + bougies(T0 + 10 * M5, (110, 99, 100))
        self.now = T0 + 12 * M5
        z.tick()
        self.assertEqual([x["r"] for x in z.done], [-3, -3])
        self.assertEqual(z.page("BTCUSDT")["all"]["zone"]["lost"], 2)
        self.assertEqual(z.page("BTCUSDT")["all"]["zone"]["n"], 0)

    def test_mois_fini(self):
        z = self.make()
        z.tick()
        old = (self.dir / "zones" / "2026-12.jsonl").read_bytes()
        self.now = 1_798_761_600_000 + 60_000                             # 1er janvier 2027
        z.tick()
        self.assertFalse((self.dir / "zones" / "2026-12.jsonl").exists())
        self.assertEqual(gzip.decompress((self.dir / "zones" / "2026-12.jsonl.gz").read_bytes()), old)
        self.assertEqual(len(self.lines("2027-01.jsonl")), 2)

    def test_mois_deja_ferme_intact(self):
        """Seuls les mois d'avant sont compressés ; un mois écrit avec une horloge en avance reste où il est."""
        z = self.make()
        d = self.dir / "zones"
        d.mkdir()
        (d / "2027-05.jsonl").write_text("[1]\n", encoding="utf-8")
        (d / "2026-11.jsonl").write_text("[2]\n", encoding="utf-8")
        z.tick()
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["2026-11.jsonl.gz", "2026-12.jsonl", "2027-05.jsonl", "suivi.json"])
        (d / "2026-10.jsonl").write_text("[3]\n", encoding="utf-8")
        self.now += H
        z.tick()
        self.assertTrue((d / "2026-10.jsonl").exists())                                               # rien à refaire tant que le mois ne change pas

    def test_suivi_abime(self):
        """Un cas illisible sur le disque est laissé de côté, les autres restent."""
        z = self.make()
        z.tick()
        f = self.dir / "zones" / "suivi.json"
        good = json.loads(f.read_text(encoding="utf-8"))
        for bad in ({"k": "autre"}, {"yes": 0}, {"no": 0}, {"yes": -1}, {"seen": good["open"][0]["t"] - 1}):
            f.write_text(json.dumps({**good, "open": [{**good["open"][0], **bad}, good["open"][1]]}), encoding="utf-8")
            y = self.make()
            self.assertEqual((list(y.open.values()), y.hours, y.since, y.noted), ([good["open"][1]], 1, self.now, {"BTC": self.now // H, "SOL": self.now // H}), bad)
        f.write_text(json.dumps({**good, "open": [{k: v for k, v in good["open"][0].items() if k != "far"}, good["open"][1]]}), encoding="utf-8")
        self.assertEqual(len(self.make().open), 1)

    def test_demi_heure_de_trou(self):
        for gap, r in ((6, 1), (7, -3)):                                                              # une demi-heure pile passe, cinq minutes de plus non
            shutil.rmtree(self.dir / "zones", True)
            self.now = T0
            z = self.make()
            z.tick()
            self.rows["BTCUSDT"] = bougies(T0, (101, 99, 100)) + bougies(T0 + (1 + gap) * M5, (104, 99, 104))
            self.now = T0 + (3 + gap) * M5
            z.tick()
            self.assertEqual({x["r"] for x in z.done if x["w"] == 1 and x["k"] == "zone"}, {r}, gap)

    def test_bougies_relues_une_fois_par_cinq_minutes(self):
        z, n = self.make(), []
        z.tick()
        bars = z.bars
        z.bars = lambda s, since: n.append(s) or bars(s, since)
        for _ in range(5 * 60):
            self.now += 1000
            z.tick()
        self.assertEqual(n, ["BTCUSDT"])

    def test_crypto_retiree(self):
        z = self.make()
        z.tick()
        z = self.make({"SOLUSDT": "SOL"})
        self.now += H
        z.tick()
        self.assertEqual(set(z.open), {"BTC|zone|1", "BTC|zone|-1"})      # il attend, sans gêner

    def test_panne_d_ecriture(self):
        z = self.make()
        (self.dir / "zones").write_text("un fichier à la place du dossier", encoding="utf-8")
        z.tick()
        self.assertIn("Error", z.error)
        self.assertEqual(z.page("BTCUSDT")["error"], z.error)
        (self.dir / "zones").unlink()
        self.now += 60_000
        z.tick()
        self.assertIsNone(z.error)
        self.assertEqual(z.hours, 1)


class VoletTest(unittest.TestCase):
    """Le volet « Est-ce que ça marche ? » de la page Quant : rien tant qu'on n'appuie pas, puis une réponse par question, jamais plus sûre que la mesure."""
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + HYP + r"""
const bi = o => ({n: 0, p: null, lo: null, hi: null, say: 'tot', left: null, ...o}), B = {zone: bi({n: 210, p: 0.6, lo: 0.51, hi: 0.68, say: 'oui', left: 0}), annonce: bi({n: 12, p: 0.25, lo: 0.05, hi: 0.6, left: 40}), suite: bi({n: 160, p: 0.4, lo: 0.3, hi: 0.49, say: 'non', left: 0})};
const PF = o => ({ready: true, since: NOW - 30 * D1, hours: 200, span: 720, open: 3, coins: ['BTC', 'ZEC'], all: B, coin: 'BTC', one: {zone: bi({n: 1, p: 1}), annonce: bi({}), suite: bi({})}, need: 100, needDays: 20, error: null, ...o});
const look = (o, more = {}) => { Q.set({hyper: HB, trap: {...base, side: -1, loss: 0.2}, proof: o, pone: false, err: {proof: ''}, ...more}); Q.set({openProof: true}); return words(Q.squeezeCard()); };
Q.set({openProof: false, hyper: HB, trap: {...base, side: -1, loss: 0.2}, proof: PF({})}); out.shut = words(Q.squeezeCard());
out.full = look(PF({})); out.html = Q.squeezeCard(); out.one = look(PF({}), {pone: true}); out.wait = look(null); out.down = look(null, {err: {proof: 'coupé'}}); out.off = look({ready: false, why: 'pas lues'}); out.start = look(PF({since: null}));
out.none = look(PF({all: {zone: bi({}), annonce: bi({}), suite: bi({})}, hours: 1, span: 1})); out.broken = look(PF({error: 'disque plein'}));
out.sure = look(PF({all: {zone: B.zone, annonce: {...B.suite, say: 'pareil'}, suite: B.suite}}));
""")

    def test_nothing_until_you_press(self):
        self.assertIn("Est-ce que ça marche ?", self.r["shut"])
        self.assertNotIn("Noté chaque heure", self.r["shut"])

    def test_one_answer_per_question(self):
        t = self.r["full"]
        for x in ("200 heures, 382 cas jugés", "60 % Mieux que le hasard 210 cas, vrai chiffre entre 51 et 68 %", "25 % Trop tôt 12 cas ", "40 % Moins bien que le hasard 160 cas, vrai chiffre entre 30 et 49 %",
                  "Il faut 100 cas nés sur 20 jours différents pour répondre, soit encore 40 jours environ.", "Le carnet ne note que quand le terminal est ouvert."):
            self.assertIn(x, t)
        self.assertIn('<em class="up">Mieux', self.r["html"])
        self.assertIn('<em class="dn">Moins', self.r["html"])
        self.assertIn("La marge est large exprès : 99 % de certitude.", self.r["sure"])
        self.assertIn("Comme le hasard", self.r["sure"])

    def test_for_this_coin_only(self):
        self.assertIn("1 cas jugé", self.r["one"])
        self.assertIn("100 % Trop tôt 1 cas", self.r["one"])
        self.assertNotIn("soit encore", self.r["one"])

    def test_each_state_is_said(self):
        for k, x in (("wait", "Lecture du carnet"), ("down", "Carnet illisible pour"), ("off", "pas lues"), ("start", "Le carnet commence"), ("none", "aucun cas jugé pour l'instant"), ("broken", "Écriture en panne : disque plein")):
            self.assertIn(x, self.r[k], k)
        self.assertNotIn("Le carnet ne note que", self.r["none"])


if __name__ == "__main__":
    unittest.main()
