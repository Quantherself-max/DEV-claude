"""V73 : positions coincées et sorties forcées (engine/coinces.py). Petits marchés écrits à la main, résultats calculés à la main."""
from __future__ import annotations
import math
import random
import unittest

from engine import coinces as co
from engine.coinces import HOUR, Dates, entries, exits, forced, nice, packs, read, scale, signs

NOW = 1_798_000_000_000 // HOUR * HOUR


def dates(rate=1e-5, price=50_000.0, n=768, bars=None):
    """n heures de funding ; rate et price : nombre fixe ou fonction de l'ancienneté en heures."""
    f, g = (x if callable(x) else (lambda k, x=x: x) for x in (rate, price))
    rates = {NOW - k * HOUR: f(k) for k in range(n)}
    B = bars or [(NOW - (k + 1) * HOUR, g(k) * 1.001, g(k) * 0.999, g(k)) for k in range(n)]
    return Dates(rates, sorted(B))


class Age(unittest.TestCase):
    def test_age_exact(self):
        """0,5 $ payés par pièce et par heure : 24 $ payés = 48 heures."""
        d = dates()
        for h in (1, 24, 48, 700):
            self.assertAlmostEqual(d.age_h(0.5 * h, 50_000.0), h, delta=1)
        self.assertEqual(d.age_h(0.0, 50_000.0), 0.5, "pas encore de versement : ouverte dans l'heure")

    def test_trop_vieille_ou_inconnue(self):
        d = dates()
        self.assertEqual(d.age_h(0.5 * 2000, 50_000.0), math.inf, "plus d'un mois")
        self.assertIsNone(d.age_h(-20.0, 50_000.0), "le funding n'a jamais été négatif : ce montant ne peut pas être daté")
        self.assertIsNone(d.age_h(None, 50_000.0))
        self.assertIsNone(Dates({NOW: 1e-5}, [(NOW - HOUR, 1, 1, 1)]).age_h(1.0, 1.0), "pas assez de relevés")
        self.assertEqual(len(Dates({}, [])), 0)

    def test_le_prix_d_entree_departage(self):
        """Le funding a changé de signe : le même montant a été atteint deux fois. Le prix d'entrée dit laquelle."""
        rate = lambda k: -1e-5 if 40 <= k < 80 else 1e-5                  # payé : monte 40 h, redescend 40 h, puis remonte
        price = lambda k: 50_000.0 if k < 60 else 60_000.0
        d = dates(rate, price)
        paid = 20 * 0.5                                                   # atteint après 20 h ; et de nouveau vers 100 h
        self.assertAlmostEqual(d.age_h(paid, 50_000.0), 20, delta=1)
        self.assertGreater(d.age_h(paid, 60_000.0), 80)

    def test_vendeurs_et_acheteurs_meme_signe(self):
        """La bourse donne ce que la position a payé ; divisé par la taille signée, acheteur et vendeur ouverts ensemble ont le même montant."""
        d = dates()
        self.assertEqual(d.age_h(12.0 / 2.0, 50_000.0), d.age_h(-12.0 / -2.0, 50_000.0))

    def test_age_sur_un_marche_agite(self):
        """Positions prises en une fois, prix et funding agités : la bonne période au moins 95 fois sur 100."""
        rnd = random.Random(4)
        P, R = [50_000.0], []
        for _ in range(900):
            P.append(P[-1] * math.exp(rnd.gauss(0, 0.005)))
            R.append(1.25e-5 if rnd.random() < 0.7 else rnd.gauss(0.6e-5, 1.2e-5))
        bars = [(NOW - (k + 1) * HOUR, max(P[k], P[k + 1]) * 1.002, min(P[k], P[k + 1]) * 0.998, P[k]) for k in range(899)]
        d = Dates({NOW - k * HOUR: R[k] for k in range(768)}, sorted(bars))
        ok = n = 0
        for _ in range(1500):
            a = int(math.exp(rnd.uniform(0, math.log(760)))) + 1
            paid = sum(R[k] * bars[k][3] for k in range(a))
            e = rnd.uniform(bars[a][2], bars[a][1])
            got = d.age_h(paid, e)
            w = lambda x: next((k for k in (24, 72, 168, 720) if x <= k), 0)
            n, ok = n + 1, ok + (got is not None and w(got) == w(a))
        self.assertGreater(ok / n, 0.95)


class Sorties(unittest.TestCase):
    P = 50_000.0

    def test_stop_puis_liquidation(self):
        self.assertEqual(exits((2.0, 51_000.0, 45_000.0, 10, 0, [(48_000.0, 0.5)]), self.P), [(48_000.0, 0.5, "stop"), (45_000.0, 1.5, "liq")])
        self.assertEqual(exits((-2.0, 49_000.0, 55_000.0, 10, 0, [(52_000.0, 9.0)]), self.P), [(52_000.0, 2.0, "stop")], "le stop couvre tout")
        self.assertEqual(exits((2.0, 51_000.0, 45_000.0, 10, 0, None), self.P), [(45_000.0, 2.0, "liq")])
        self.assertEqual(exits((2.0, 51_000.0, None, 2, 0, []), self.P), [], "ni stop ni liquidation : rien ne la force")

    def test_stop_inutile_ou_deja_passe(self):
        self.assertEqual(exits((2.0, 51_000.0, 45_000.0, 10, 0, [(44_000.0, 2.0)]), self.P), [(45_000.0, 2.0, "liq")], "stop plus loin que la liquidation")
        self.assertEqual(exits((2.0, 51_000.0, 45_000.0, 10, 0, [(50_500.0, 2.0)]), self.P), [(45_000.0, 2.0, "liq")], "stop déjà passé")
        self.assertEqual(exits((2.0, 51_000.0, 50_100.0, 10, 0, []), self.P), [], "liquidation déjà passée : la position n'existe plus")
        self.assertEqual(exits((-2.0, 49_000.0, 55_000.0, 10, 0, [(51_000.0, 1.0), (52_000.0, 5.0)]), self.P), [(51_000.0, 1.0, "stop"), (52_000.0, 1.0, "stop")])

    def test_paquets(self):
        ev = [(51_000.0, 4e6, "liq"), (51_300.0, 4e6, "stop"), (54_000.0, 12e6, "liq"), (54_500.0, 2e6, "liq"), (59_000.0, 99e6, "liq")]
        first, big = packs(ev, self.P, 100e6)
        self.assertEqual((first["near"], first["far"], first["usd"], first["stop"]), (51_000.0, 51_300.0, 8e6, 0.5))
        self.assertAlmostEqual(first["move"], 0.02)
        self.assertEqual((big["near"], big["far"], big["usd"]), (54_000.0, 54_500.0, 14e6))
        self.assertEqual(packs([(51_000.0, 0.9e6, "liq")], self.P, 100e6), (None, None), "moins de 1 % des positions")
        self.assertEqual(packs([(59_000.0, 50e6, "liq")], self.P, 100e6), (None, None), "à plus de 15 % : trop loin")
        self.assertEqual(packs([], self.P, 100e6), (None, None))
        down = packs([(49_000.0, 5e6, "liq"), (48_900.0, 1e6, "stop")], self.P, 100e6)[0]
        self.assertEqual((down["near"], down["far"], down["usd"]), (49_000.0, 48_900.0, 6e6), "vers le bas : le plus proche d'abord")

    def test_paquets_contre_calcul_lent(self):
        rnd = random.Random(9)
        for _ in range(60):
            ev = [(self.P * (1 + rnd.uniform(0.001, 0.16)), rnd.expovariate(1e-6), "liq") for _ in range(rnd.randrange(1, 40))]
            near = sorted((p / self.P - 1, u) for p, u, _ in ev if p / self.P - 1 <= co.REACH)
            slow = max((sum(u for m, u in near if a <= m <= a + co.WIDE) for a, _ in near), default=0.0)
            big = packs(ev, self.P, 1.0)[1]
            self.assertAlmostEqual(big["usd"] if big else 0.0, slow, delta=1e-3)

    def test_forces(self):
        rows = [(10.0, 51_000.0, 48_600.0, 20, 0, []), (10.0, 52_000.0, 46_000.0, 10, 0, [(49_000.0, 4.0)]), (-5.0, 49_000.0, 52_000.0, 15, 0, None)]
        lo, step, n = 45_000.0, 500.0, 20
        L, S = forced(rows, 1, self.P, lo, step, n), forced(rows, -1, self.P, lo, step, n)
        self.assertEqual((L["usd"], S["usd"]), (1_000_000.0, 250_000.0))
        self.assertEqual({i: v for i, v in enumerate(L["liq"]) if v}, {7: 486_000.0, 2: 276_000.0}, "en dollars au prix de la sortie")
        self.assertEqual({i: v for i, v in enumerate(L["stop"]) if v}, {8: 196_000.0})
        self.assertEqual(L["cum"], [682_000.0, 682_000.0, 958_000.0])
        self.assertEqual(S["cum"], [0.0, 260_000.0, 260_000.0])
        self.assertEqual((L["read"], S["read"], L["stopped"], L["hurt"], S["hurt"]), (1.0, 0.0, 0.2, 1.0, 1.0))


class Profil(unittest.TestCase):
    P = 50_000.0

    def test_entrees(self):
        rows = [(2.0, 51_000.0, None, 5, 0, None), (3.0, 49_000.0, None, 10, 0, None), (-4.0, 49_100.0, None, 20, 0, None), (1.0, 90_000.0, None, 2, 0, None)]
        L, S = entries(rows, 1, self.P, 48_000.0, 500.0, 10), entries(rows, -1, self.P, 48_000.0, 500.0, 10)
        self.assertEqual((L["n"], L["usd"], L["losing"]), (3, 300_000.0, 150_000.0))
        self.assertEqual({i: v for i, v in enumerate(L["lose"]) if v}, {6: 100_000.0})
        self.assertEqual({i: v for i, v in enumerate(L["win"]) if v}, {2: 150_000.0})
        self.assertAlmostEqual(L["entry"], (2 * 51_000 + 3 * 49_000 + 90_000) / 6)
        self.assertAlmostEqual(L["pain"], 2 * 1_000 + 40_000)
        self.assertAlmostEqual(L["far"], 1 / 6)
        self.assertAlmostEqual(L["lev"], (10 + 30 + 2) / 6)
        self.assertEqual((S["losing"], S["usd"]), (200_000.0, 200_000.0), "un vendeur perd quand le prix est au-dessus de son entrée")
        self.assertIsNone(entries([], 1, self.P, 0, 1, 1)["entry"])

    def test_pas_ronds(self):
        for x, want in ((0.9, 1.0), (1.0, 1.0), (1.1, 2.0), (2.2, 2.5), (2.6, 5.0), (7, 10.0), (180, 200.0), (0.0000031, 0.000005)):
            self.assertAlmostEqual(nice(x) / want, 1.0, 9)
        for p in (0.0021, 90.0, 50_000.0):
            rows = [(1.0, p * (1 + 0.004 * k), None, 1, 0, None) for k in range(-60, 60)]
            lo, step, n = scale(rows, p)
            self.assertTrue(lo <= p * 0.9 and lo + n * step >= p * 1.1 and n <= co.ROWS + 2, (p, lo, step, n))

    def rows(self, n=400, seed=3):
        rnd = random.Random(seed)
        out = []
        for _ in range(n):
            s, e, l = rnd.choice((1, -1)), self.P * math.exp(rnd.gauss(0, 0.05)), rnd.choice((3, 5, 10, 25))
            liq = e * (1 - s * 0.97 / l)
            if s * (self.P - liq) > 0:
                out.append((s * rnd.lognormvariate(0, 1), e, liq, l, 0.5 * rnd.randrange(1, 1000), [(e * (1 - s * 0.03), 1.0)] if rnd.random() < 0.3 else None))
        return out

    def test_total_conserve(self):
        """Tout ce qui est lu se retrouve quelque part : dans une tranche ou dans « hors du profil »."""
        rows = self.rows()
        r = read(rows, self.P, 300.0, dates())
        for k, s in (("long", 1), ("short", -1)):
            x, q = r[k], sum(abs(a[0]) for a in rows if a[0] * s > 0)
            self.assertAlmostEqual(x["usd"], q * self.P, 3)
            self.assertAlmostEqual(sum(x["lose"]) + sum(x["win"]) + x["far"] * x["usd"], x["usd"], 3)
            self.assertAlmostEqual(r["cover"][k], q / 300.0)
        self.assertEqual((r["window"], r["dated"], r["accounts"]), ("", 1.0, len(rows)))

    def test_periodes_emboitees(self):
        rows, d = self.rows(), dates()
        got = [read(rows, self.P, 300.0, d, w) for w in ("24h", "3j", "7j", "30j", "")]
        for a, b in zip(got, got[1:]):
            for k in ("long", "short"):
                self.assertLessEqual(a[k]["usd"], b[k]["usd"])
            self.assertEqual((a["lo"], a["step"], a["n"], a["exits"]), (b["lo"], b["step"], b["n"], b["exits"]), "l'échelle et les sorties forcées ne bougent pas")
        self.assertEqual(got[2]["long"]["n"], sum(1 for r in rows if r[0] > 0 and r[4] / 0.5 <= 168))

    def test_periode_sans_dates(self):
        r = read(self.rows(), self.P, 300.0, dates(n=3), "7j")
        self.assertEqual((r["window"], r["dated"]), ("", 0.0), "sans funding on ne sait pas dater : tout est montré, et la page le dit")

    def test_rien(self):
        for rows, price in (([], self.P), (self.rows(), None), (self.rows(), 0), ([(0.0, 1.0, None, 1, 0, None)], self.P)):
            self.assertFalse(read(rows, price, 1.0)["ready"])
        self.assertIsNone(read(self.rows(), self.P, None)["cover"])

    def test_trois_signes(self):
        side = lambda c5, hurt=0.1: {"usd": 100.0, "cum": [0, c5, c5], "hurt": hurt}
        S = lambda a, b, trap=None: signs({"short": a, "long": b}, trap)
        T = lambda s: {"ready": True, "side": s}
        self.assertEqual(S(side(9, 0.7), side(3), T(-1)), {"side": -1, "short": [True, True, True], "long": [False, False, False]})
        self.assertEqual(S(side(3), side(9), T(1)), {"side": 1, "short": [False, False, False], "long": [True, False, True]})
        self.assertEqual(S(side(9), side(3), T(1))["side"], 0, "un signe de chaque côté : rien de net")
        self.assertEqual(S(side(5), side(6), T(0)), {"side": 0, "short": [False, False, False], "long": [False, False, False]})
        self.assertEqual(S(side(9), side(3))["short"], [True, False, None], "estimation Binance pas encore prête")
        self.assertEqual(S(side(9), side(3), {"ready": False})["short"][2], None)
        self.assertEqual(S(side(9, 0.6), side(0))["side"], -1)
        self.assertEqual(S(side(0.9), side(0.1))["short"][0], False, "moins de 1 % des positions : trop peu")
        self.assertEqual(S({**side(0), "usd": 0.0}, side(0))["short"][0], False)
        self.assertEqual(S(side(9, 0.8), side(3, 0.8), T(1))["side"], 0, "deux signes partout : personne ne ressort")

    def test_entrees_recentes(self):
        """Gain moyen de ceux qui viennent d'entrer, au prix du moment."""
        rows = [(1.0, 49_000.0, None, 2, 0.5 * 10, None), (3.0, 51_000.0, None, 2, 0.5 * 10, None), (-2.0, 48_000.0, None, 2, 0.5 * 100, None)]
        R = read(rows, self.P, 10.0, dates())["recent"]
        self.assertEqual([x["w"] for x in R], ["24h", "3j", "7j"])
        self.assertAlmostEqual(R[0]["long"]["gain"], 50_000 / 50_500 - 1)
        self.assertEqual(R[0]["short"], {"usd": 0.0, "gain": None})
        self.assertAlmostEqual(R[2]["short"]["gain"], -(50_000 / 48_000 - 1))
        self.assertEqual(read(rows, self.P, 10.0)["recent"], [])



H = 3_600_000


def slow_age(rates, bars, paid, entry):
    """Le même calcul que Dates.age_h, écrit naïvement : tous les moments sont essayés un par un."""
    T, last = [], None
    for h in sorted(rates):
        last = next((b for b in bars if b[0] + H == h), last)
        if last:
            T.append((rates[h] * last[3], last[2], last[1]))
    T.reverse()                                                           # du plus récent au plus ancien
    n = len(T)
    if paid is None or n < 24:
        return None
    if abs(paid) <= 1e-9 * entry:
        return 0.5
    back = [0.0]
    for t in T:                                                           # pas sum() : il arrondit autrement depuis Python 3.12
        back.append(back[-1] + t[0])
    s = 1 if paid > 0 else -1
    k = next((k for k in range(n + 1) if s * back[k] >= s * paid), None)
    if k is None:
        return math.inf if s * back[-1] > 0 else None
    if abs(back[k - 1] - paid) < abs(back[k] - paid):
        k -= 1
    seen = lambda k: any(T[j][1] <= entry <= T[j][2] for j in (k - 1, k, k + 1) if 0 <= j < n)
    if not seen(k):
        far = max(j for j in range(n + 1) if min(back[j:]) <= paid <= max(back[j:]))
        if seen(far):
            k = far
    return max(0.5, k)


def slow_packs(events, price, total):
    """Le même calcul que packs : chaque sortie essayée comme bord lointain d'un paquet."""
    E = sorted((abs(p / price - 1.0), p, u, k) for p, u, k in events if abs(p / price - 1.0) <= 0.15)
    sums = [sum(x[2] for x in E[:b + 1] if E[b][0] - x[0] <= 0.012) for b in range(len(E))]
    if not sums or max(sums) < 0.01 * total:
        return None, None

    def say(P):
        u = sum(x[2] for x in P)
        return {"near": P[0][1], "far": P[-1][1], "usd": u, "stop": sum(x[2] for x in P if x[3] == "stop") / u, "move": P[0][0]}
    b = sums.index(max(sums))
    f = next(i for i, x in enumerate(sums) if x >= 0.5 * max(sums))
    near = next(x[0] for x in E if E[f][0] - x[0] <= 0.012)
    return say([x for x in E if x[0] >= near and x[0] - near <= 0.012]), say([x for x in E[:b + 1] if E[b][0] - x[0] <= 0.012])


class Precis(unittest.TestCase):
    """Chaque seuil et chaque bord, puis des milliers de cas au hasard contre la version naïve."""

    def test_reglages(self):
        self.assertEqual((co.HOUR, co.WINDOWS, co.SPAN, co.KEEP, co.ROWS, co.REACH, co.WIDE, co.FIRST, co.MIN_SHARE, co.STEPS, co.TILT, co.HURT),
                         (H, {"24h": 1, "3j": 3, "7j": 7, "30j": 30}, (0.15, 0.20), 0.98, 75, 0.15, 0.012, 0.5, 0.01, (0.03, 0.05, 0.10), 1.5, 0.6))

    def test_age_au_hasard(self):
        rnd = random.Random(3)
        kinds = {"0.5": 0, "inf": 0, "None": 0, "autre": 0, "loin": 0}
        for _ in range(150):
            n, p, rates, bars = rnd.choice((23, 24, 25, 40, 70)), 1000.0, {}, []
            for i in range(n):
                q = p * (1 + rnd.gauss(0, 0.004))
                if i > 1 and rnd.random() < 0.95:                         # premières heures et quelques autres sans bougie
                    bars.append(((i - 1) * H, max(p, q) * 1.001, min(p, q) * 0.999, q))
                rates[i * H], p = rnd.choice((1, 1, 1, -1)) * rnd.choice((0, 1, 2, 4)) / 2 ** 17, q
            d = co.Dates(rates, bars)
            for _ in range(20):
                paid = rnd.choice((0.0, rnd.uniform(-0.6, 1.2), rnd.choice(d.back), rnd.choice(d.back) * (1 + 1e-13)))
                entry = rnd.choice(bars)[rnd.choice((1, 2, 3))] * rnd.choice((1, 1, 1, 1.01))
                a, b = d.age_h(paid, entry), slow_age(rates, bars, paid, entry)
                self.assertEqual(a, b, (n, paid, entry))
                kinds["0.5" if a == 0.5 else "inf" if a == math.inf else "None" if a is None else "autre"] += 1
        self.assertGreater(min(kinds[k] for k in ("0.5", "inf", "None", "autre")), 20, kinds)

    def test_age_bords(self):
        flat = lambda r, n=30: co.Dates({(i + 1) * H: r(i) for i in range(n)}, [(i * H, 101.0, 99.0, 100.0) for i in range(n)])
        d = flat(lambda i: 0.01)                                          # 1 $ payé par heure
        self.assertEqual([d.age_h(x, 100.0) for x in (0.0, 1e-7, 0.4, 1.0, 1.4, 1.6, 30.0, 30.4, None)], [0.5, 0.5, 0.5, 1, 1, 2, 30, math.inf, None])
        self.assertEqual(d.age_h(1.1e-7, 100.0), 0.5)
        self.assertIsNone(d.age_h(-3.0, 100.0), "jamais reçu : on ne sait pas")
        self.assertIsNone(flat(lambda i: 0.01, 23).age_h(2.0, 100.0))
        self.assertEqual(flat(lambda i: 0.01, 24).age_h(2.0, 100.0), 2)
        z = flat(lambda i: 0.01 if i % 2 else -0.01)                      # la somme finit à zéro
        self.assertIsNone(z.age_h(-5.0, 100.0))
        self.assertIsNone(z.age_h(5.0, 100.0))
        self.assertEqual(len(co.Dates({H: 0.1, 2 * H: 0.1, 3 * H: 0.1}, [(H, 1, 1, 1)])), 2, "avant la première bougie : ignoré ; après la dernière : son prix")

    def test_meme_montant_vu_deux_fois(self):
        """Funding positif, négatif, puis positif : le prix d'entrée dit lequel des deux moments est le bon."""
        r = [1] * 10 + [-1] * 10 + [1] * 10                               # du plus ancien au plus récent
        bars = [(i * H, (201.0 if i < 5 else 101.0), (199.0 if i < 5 else 99.0), 100.0) for i in range(30)]
        d = co.Dates({(i + 1) * H: x / 100 for i, x in enumerate(r)}, bars)
        self.assertEqual(d.age_h(8.0, 100.0), 8)
        self.assertEqual(d.age_h(8.0, 200.0), 28, "à 200, seul le moment ancien est possible")
        self.assertEqual(d.age_h(8.0, 500.0), 8, "prix jamais vu : le plus récent")
        for x in (99.0, 101.0):
            self.assertEqual(d.age_h(8.0, x), 8, "les bords de la bougie comptent")

    def test_sorties_bords(self):
        X = lambda q, liq, S, p=100.0: co.exits((q, 100.0, liq, 5, 0.0, S), p)
        self.assertEqual(X(2.0, 100.0, None), [], "prix pile sur la liquidation : plus de position")
        self.assertEqual(X(-2.0, 100.0, None), [])
        self.assertEqual(X(2.0, 90.0, [(100.0, 1.0)]), [(90.0, 2.0, "liq")], "stop au prix du moment : déjà passé")
        self.assertEqual(X(2.0, 90.0, [(90.0, 1.0)]), [(90.0, 2.0, "liq")], "stop au prix de liquidation : inutile")
        self.assertEqual(X(2.0, 90.0, [(99.5, 0.5), (90.5, 9.0)]), [(99.5, 0.5, "stop"), (90.5, 1.5, "stop")])
        self.assertEqual(X(-2.0, 110.0, [(100.5, 0.5), (110.5, 1.0)]), [(100.5, 0.5, "stop"), (110.0, 1.5, "liq")])
        self.assertEqual(X(2.0, 0.5, None, 1.2), [(0.5, 2.0, "liq")], "petits prix (PUMP)")
        self.assertEqual(X(2.0, None, [(0.9, 1.5)], 1.2), [(0.9, 1.5, "stop")])
        self.assertEqual(X(2e9, 0.001, [(0.002, 2e9 - 1)], 0.004), [(0.002, 2e9 - 1, "stop")], "un reste d'un milliardième n'est pas une position")
        self.assertEqual(len(X(2e6, 0.001, [(0.002, 2e6 - 1)], 0.004)), 2)

    def test_paquets_au_hasard(self):
        rnd = random.Random(4)
        some = 0
        for _ in range(3000):
            side, n = rnd.choice((1, -1)), rnd.choice((1, 2, 5, 12, 30))
            E = [(100.0 * (1 + side * rnd.choice((rnd.randrange(1, 40) / 256, rnd.randrange(1, 40) / 250))), float(rnd.choice((1, 2, 4, 8, 64))), rnd.choice(("stop", "liq"))) for _ in range(n)]
            total = rnd.choice((1.0, 100.0, 1000.0, 6400.0, 100 * E[0][1]))
            a, b = co.packs(E, 100.0, total), slow_packs(E, 100.0, total)
            self.assertEqual(a, b, (E, total))
            some += a[0] is not None and a[0] != a[1]
        self.assertGreater(some, 200)

    def test_paquets_bords(self):
        self.assertEqual(co.packs([(90.0, 1.0, "liq")], 100.0, 100.0)[1]["usd"], 1.0, "pile 1 % : compte")
        self.assertEqual(co.packs([(90.0, 1.0, "liq")], 100.0, 100.1), (None, None))
        f, b = co.packs([(98.0, 5.0, "stop"), (90.0, 10.0, "liq")], 100.0, 100.0)
        self.assertEqual((f["near"], f["stop"], b["near"], b["stop"]), (98.0, 1.0, 90.0, 0.0), "pile la moitié du plus gros : c'est le premier")
        self.assertEqual(co.packs([(98.0, 4.9, "stop"), (90.0, 10.0, "liq")], 100.0, 100.0)[0]["near"], 90.0)
        self.assertEqual(co.packs([(75.0, 5.0, "liq")], 100.0, 5.0), (None, None))
        f, b = co.packs([(98.0, 5.0, "stop"), (90.0, 5.0, "liq")], 100.0, 10.0)
        self.assertEqual((f["near"], b["near"]), (98.0, 98.0), "à égalité : le plus proche")

    def test_echelle(self):
        """Au moins ±15 %, au plus ±20 %, et entre les deux 98 % des entrées."""
        S = lambda *P: co.scale([(w, e, None, 1, 0.0, None) for w, e in P], 100.0)
        near = lambda got, lo, hi: (self.assertAlmostEqual(got[0], lo), self.assertAlmostEqual(got[0] + got[1] * got[2], hi), self.assertLessEqual(got[2], co.ROWS + 2))
        near(S((1.0, 100.0)), 85.0, 115.0)
        near(S((1.0, 60.0), (-1.0, 140.0)), 80.0, 120.0)
        near(S((1.5, 60.0), (98.0, 100.0), (0.5, 140.0)), 80.0, 115.0)     # 1,5 % en bas : compté ; 0,5 % en haut : non
        near(S((0.9, 60.0), (98.2, 100.0), (0.9, 140.0)), 85.0, 115.0)
        near(S((0.5, 60.0), (3.0, 82.0), (93.0, 100.0), (3.0, 117.5), (0.5, 140.0)), 82.0, 117.5)
        near(S((2.0, 100.0), (3.0, 140.0)), 85.0, 120.0)
        near(S((3.0, 60.0), (2.0, 100.0)), 80.0, 115.0)
        self.assertEqual(S((1.0, 100.0))[1], 0.5, "30 $ en 75 tranches au plus : 0,4 $, donc un pas de 0,5 $")

    def test_quantile(self):
        P = [(10.0, 1.0), (20.0, 2.0), (30.0, 1.0)]
        self.assertEqual([co._quantile(P, 4.0, p) for p in (0.0, 0.25, 0.26, 0.75, 0.76, 1.0, 1.1)], [10.0, 10.0, 20.0, 20.0, 30.0, 30.0, 30.0])

    def test_pas(self):
        self.assertEqual([co.nice(x) for x in (0.9, 1.0, 1.1, 2.0, 2.4, 2.5, 2.6, 5.0, 5.1, 10.0, 400.0)], [1.0, 1.0, 2.0, 2.0, 2.5, 2.5, 5.0, 5.0, 10.0, 10.0, 500.0])
        self.assertEqual(co.nice(2.0 * (1 + 5e-10)), 2.0)
        self.assertEqual(co.nice(2.0 * (1 + 1.5e-9)), 2.5)

    def test_entrees_bords(self):
        R = [(1.0, 90.0, None, 2, 0, None), (2.0, 100.0, None, 4, 0, None), (4.0, 109.999, None, 6, 0, None), (8.0, 110.0, None, 8, 0, None), (16.0, 89.0, None, 10, 0, None), (-32.0, 95.0, None, 3, 0, None)]
        e = co.entries(R, 1, 100.0, 90.0, 5.0, 4)                          # tranches 90, 95, 100, 105 ; 110 est dehors
        self.assertEqual((e["n"], e["usd"], e["losing"], e["win"], e["lose"]), (5, 3100.0, 1200.0, [100.0, 0.0, 200.0, 0.0], [0.0, 0.0, 0.0, 400.0]))
        self.assertAlmostEqual(e["far"], 24 / 31)
        self.assertAlmostEqual(e["pain"], 4 * 9.999 + 80)
        self.assertAlmostEqual(e["entry"], (90 + 200 + 4 * 109.999 + 880 + 16 * 89) / 31)
        self.assertAlmostEqual(e["lev"], (2 + 8 + 24 + 64 + 160) / 31)
        v = co.entries(R, -1, 100.0, 90.0, 5.0, 4)
        self.assertEqual((v["n"], v["usd"], v["losing"], v["lose"], v["pain"]), (1, 3200.0, 3200.0, [0.0, 3200.0, 0.0, 0.0], 160.0))
        self.assertEqual(co.entries([R[1]], -1, 100.0, 90.0, 5.0, 4), {"n": 0, "usd": 0.0, "losing": 0.0, "pain": 0.0, "entry": None, "lev": None, "far": 0.0, "lose": [0.0] * 4, "win": [0.0] * 4})
        tiny = co.entries([(1.0, 100.5, None, 1, 0, None), (-1.0, 99.5, None, 1, 0, None)], 1, 100.0, 90.0, 5.0, 4)
        self.assertEqual(tiny["losing"], 100.0, "un demi-dollar de perte est une perte")

    def test_sorties_forcees_bords(self):
        R = [(1.0, 100.0, 90.0, 2, 0, None), (2.0, 100.5, 94.99, 2, 0, [(97.25, 1.0)]), (4.0, 120.0, None, 2, 0, []), (-8.0, 99.5, 110.0, 2, 0, None), (-8.0, 100.0, 105.0, 2, 0, None)]
        f = co.forced(R, 1, 100.0, 90.0, 5.0, 4)
        self.assertEqual((f["usd"], f["liq"], f["stop"]), (700.0, [90.0 + 94.99, 0.0, 0.0, 0.0], [0.0, 97.25, 0.0, 0.0]))
        for got, want in ((f["hurt"], 6 / 7), (f["read"], 6 / 7), (f["stopped"], 1 / 7), (f["cum"][0], 97.25), (f["cum"][1], 97.25), (f["cum"][2], 282.24)):
            self.assertAlmostEqual(got, want)
        v = co.forced(R, -1, 100.0, 90.0, 5.0, 4)
        self.assertEqual((v["usd"], v["hurt"], v["read"], v["stopped"], v["liq"]), (1600.0, 0.5, 0.0, 0.0, [0.0, 0.0, 0.0, 840.0]), "110 est au bord du dessin : dehors")
        self.assertEqual((v["first"]["near"], v["big"]["near"]), (105.0, 110.0))
        self.assertEqual(co.forced(R[:1], -1, 100.0, 90.0, 5.0, 4), {"usd": 0.0, "hurt": 0.0, "first": None, "big": None, "cum": [0, 0, 0], "read": 0.0, "stopped": 0.0, "stop": [0.0] * 4, "liq": [0.0] * 4})
        small = [(100.0, 100.0, None, 1, 0, None), (0.9, 100.0, 95.0, 1, 0, None)]
        self.assertIsNone(co.forced(small, 1, 100.0, 90.0, 5.0, 4)["first"], "moins de 1 % des positions du côté : pas un paquet")

    def test_signes_bords(self):
        side = lambda c5, hurt=0.0, usd=100.0: {"usd": usd, "cum": [77.0, c5, 77.0], "hurt": hurt}
        S = lambda a, b: signs({"short": a, "long": b})
        self.assertTrue(S(side(9.0), side(6.0))["short"][0], "pile une fois et demie")
        self.assertFalse(S(side(8.9), side(6.0))["short"][0])
        self.assertTrue(S(side(1.0), side(0.0))["short"][0], "pile 1 % des positions")
        self.assertTrue(S(side(0.5, usd=10.0), side(0.0))["short"][0])
        self.assertEqual([S(side(9, h), side(0))["side"] for h in (0.59, 0.6)], [0, -1])
        self.assertEqual([S(side(0), side(9, h))["side"] for h in (0.59, 0.6)], [0, 1])

    def test_lecture_complete(self):
        """Chaque champ de la page vient de la bonne source, avec les bonnes positions."""
        d = dates()
        P, day = 50_000.0, 0.5 * 24
        R = [(1.0, 49_000.0, 45_000.0, 2, day, None), (2.0, 51_000.0, 46_000.0, 3, day + 0.5, [(48_000.0, 1.0)]), (-3.0, 49_500.0, 53_000.0, 4, 0.5 * 72, None), (-4.0, 50_500.0, 56_000.0, 5, 0.5 * 73, None)]
        x = read(R, P, 20.0, d, "24h")
        grid = (P, *scale(R, P))
        self.assertEqual((x["price"], x["lo"], x["step"], x["n"]), grid)
        self.assertEqual(x["long"], co.entries(R[:1], 1, *grid), "24 h pile compte, 25 h non")
        self.assertEqual(x["short"], co.entries([], -1, *grid))
        self.assertEqual(x["exits"], {"long": co.forced(R, 1, *grid), "short": co.forced(R, -1, *grid)}, "toutes les positions, quelle que soit la période")
        self.assertEqual((x["cover"], x["accounts"], x["dated"], x["window"]), ({"long": 3 / 20, "short": 7 / 20}, 4, 1.0, "24h"))
        self.assertEqual([r["short"]["usd"] for r in x["recent"]], [0.0, 150_000.0, 350_000.0])
        self.assertEqual([r["long"]["usd"] for r in x["recent"]], [50_000.0, 150_000.0, 150_000.0])
        self.assertAlmostEqual(x["recent"][1]["long"]["gain"], 3 * P / (49_000 + 102_000) - 1)
        self.assertAlmostEqual(x["recent"][2]["short"]["gain"], -(7 * P / (3 * 49_500 + 4 * 50_500) - 1))
        self.assertEqual(x["signs"], signs(x["exits"]))
        self.assertEqual(read(R, P, 20.0, d, "24h", {"ready": True, "side": -1})["signs"], signs(x["exits"], {"ready": True, "side": -1}))
        self.assertIsNone(read(R, P, None, d)["cover"])
        self.assertEqual([read(R, P, oi, d)["enough"] for oi in (None, 0.0, 20.0, 6.01, 6.0, 3.0)], [False, False, False, False, True, True], "la moitié du côté le moins lu (3 pièces)")
        self.assertEqual([read([(-q, e, None, 1, 0, None) for q, e, *_ in R], P, oi, d)["enough"] for oi in (6.01, 6.0)], [False, True])
        self.assertIs(read(R[:2], P, 1.0, d)["enough"], False, "un seul côté lu")
        for price in (None, 0.0, -1.0):
            self.assertFalse(read(R, price, 20.0, d)["ready"])
        self.assertEqual(read(R + [(0.0, 5.0, None, 1, 0, None), (1.0, 0.0, None, 1, 0, None)], P, 20.0, d)["accounts"], 4)
        self.assertTrue(read([(1.0, 0.5, None, 1, 0.0, None)], 0.6, 1.0)["ready"], "petits prix (PUMP)")
        few = lambda n: co.Dates({(i + 1) * H: 1e-5 for i in range(n)}, [(i * H, 50_100.0, 49_000.0, P) for i in range(n)])
        self.assertEqual([read(R, P, 20.0, few(n), "24h")["window"] for n in (23, 24)], ["", "24h"])
        self.assertAlmostEqual(read(R + [(10.0, 50_000.0, None, 1, None, None)], P, 20.0, d)["dated"], 0.5)


if __name__ == "__main__":
    unittest.main()
