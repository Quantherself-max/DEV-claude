"""V72 : la règle des idées de 3 jours à 2 semaines (engine/swing.py). Rien du futur, une donnée absente ne compte jamais, la vague, le choix de la paire,
les limites, la sortie et la reprise d'une idée née terminal éteint."""
from __future__ import annotations
import math
import random
import unittest
from datetime import datetime, timedelta, timezone

from engine import swing as sw
from tests.idees_v72 import DAY, DVOL, H, SPX, T0, coin, market, path, serie, slope, swing_idea


def noise(seed, n=700, end=T0, px=100.0, tick=None, size=1.0):
    """Une crypto au hasard, avec des trous dans l'intérêt ouvert et les comptes. tick : pas de prix (des sommets et des creux égaux, comme sur PUMP) ;
    size : grosseur des volumes."""
    rnd, p, rows, oi, ls, fund, o_i = random.Random(seed), px, [], {}, {}, [], 1e6
    near = (lambda x: round(round(x / tick) * tick, 12)) if tick else (lambda x: x)
    for i in range(n):
        t, o = end - (n - i) * sw.H4, p
        p = near(p * math.exp(rnd.gauss(0, 0.012)))
        v = rnd.uniform(500, 1500) * size
        rows.append([t, o, near(max(o, p) * (1 + rnd.random() * 0.004)), near(min(o, p) * (1 - rnd.random() * 0.004)), p, v, v * (o + p) / 2, v * rnd.uniform(0.40, 0.60)])
        o_i *= math.exp(rnd.gauss(0, 0.01))
        if rnd.random() > 0.03:
            oi[t + sw.H4], ls[t + sw.H4] = o_i, rnd.uniform(0.5, 4.0)
        if (t + sw.H4) % (8 * H) == 0:
            fund.append((t + sw.H4 + 5, rnd.uniform(-0.0002, 0.0004)))
    return {"k": rows, "oi": oi, "ls": ls, "fund": fund}


def signals(series: dict, ctx) -> list:
    B = series["BTCUSDT"]
    return sorted((s for S in series.values() for i in range(sw.WARM, len(S)) for s in [sw.signal(S, i, B, ctx)] if s), key=lambda s: (s["t"], s["sym"]))


class SerieTests(unittest.TestCase):
    def test_candles_are_put_on_a_regular_grid(self):
        d = coin(n=60)
        rows = [r for k, r in enumerate(d["k"]) if k not in (20, 21)] + [[d["k"][5][0] + 1000, 9, 9, 9, 9, 9, 9, 9], d["k"][40]]       # deux bougies perdues, une mal datée, une en double
        S = sw.Serie("X", rows)
        self.assertEqual(len(S), 60)
        self.assertEqual({int(b - a) for a, b in zip(S.t, S.t[1:])}, {sw.H4})
        self.assertEqual((S.o[20], S.h[21], S.l[21], S.c[21], S.v[21], S.q[21], S.d[21]), (S.c[19], S.c[19], S.c[19], S.c[19], 0.0, 0.0, 0.0))    # trou : prix inchangé, aucun volume
        self.assertEqual((S.v[40], S.v[41]), (d["k"][40][5], d["k"][41][5]))
        self.assertEqual((S.at(S.end(7)), S.at(S.end(7) + H), S.at(S.end(59) + sw.H4), S.at(int(S.t[0]))), (7, -1, -1, -1))

    def test_a_missing_reading_lasts_one_day_at_most(self):
        d = coin(n=60)
        cut = d["k"][30][0]
        S = sw.Serie("X", d["k"], {t: v for t, v in d["oi"].items() if t <= cut + sw.H4}, {})
        self.assertTrue(S.oi[30 + 6] == S.oi[30])
        self.assertFalse(S.oi[30 + 7] == S.oi[30 + 7])                               # plus rien de connu : ni valeur inventée, ni zéro
        self.assertFalse(sw.finite(S.ls[10]))
        self.assertIsNone(S.doi(40, 1))

    def test_funding_goes_to_the_candle_during_which_it_was_paid(self):
        d = coin(n=60)
        end = d["k"][10][0] + sw.H4
        S = sw.Serie("X", d["k"], fund=[(end + 4, 0.001), (end + 90_000, 0.002), (end - 2 * H, 0.004)])      # versé à la clôture (à 4 ms près), après, pendant
        self.assertAlmostEqual(S.f[10], 0.005)
        self.assertAlmostEqual(S.f[11], 0.002)
        self.assertAlmostEqual(S.funding(27), 0.007 / 3 * 365 * 100)                                         # en % par an, sur 3 jours

    def test_daily_range_follows_wilder_on_finished_days(self):
        S = serie("X", noise(1, 400))
        days, i = {}, next(i for i in range(6) if int(S.t[i]) % DAY == 0)
        while i + 6 <= len(S):
            days[i + 5] = (max(S.h[i:i + 6]), min(S.l[i:i + 6]), S.c[i + 5])
            i += 6
        val, pc, k = 0.0, None, 0
        for j in sorted(days):
            h, l, c = days[j]
            tr = h - l if pc is None else max(h - l, abs(h - pc), abs(l - pc))
            val = (val * min(k, 13) + tr) / (min(k, 13) + 1)
            k, pc = k + 1, c
            if k > 3:
                self.assertAlmostEqual(S.atr[j], val, places=9)
                if j + 5 < len(S):
                    self.assertEqual(S.atr[j + 5], S.atr[j])                         # le jour en cours ne change rien avant sa clôture

    def test_vwaps_restart_on_monday_first_of_month_and_quarter(self):
        S = serie("X", noise(2, 600))
        for i in (599, 560, 480):
            now = datetime.fromtimestamp(S.t[i] / 1000, timezone.utc)
            for kind, start in (("W", lambda d: d.isocalendar()[:2] == now.isocalendar()[:2]), ("M", lambda d: (d.year, d.month) == (now.year, now.month)),
                                ("Q", lambda d: (d.year, (d.month - 1) // 3) == (now.year, (now.month - 1) // 3))):
                q = v = 0.0
                for j in range(i + 1):
                    if start(datetime.fromtimestamp(S.t[j] / 1000, timezone.utc)):
                        q, v = q + S.q[j], v + S.v[j]
                self.assertAlmostEqual(S.vwap_of(i, kind), q / v, places=6, msg=kind)
        short = sw.Serie("X", noise(2, 600)["k"][-20:])
        self.assertIsNone(short.vwap_of(19, "Q"))                                    # l'historique commence après le trimestre : pas de VWAP inventée


class Hand:
    """Les mesures de la règle refaites à la main, à partir de leur définition : ni sommes cumulées, ni mémoire, une boucle par question."""
    def __init__(self, d):
        self.d, self.k, self.c = d, d["k"], [r[4] for r in d["k"]]
        self.f = [sum(x for t, x in d["fund"] if r[0] + 60_000 < t <= r[0] + sw.H4 + 60_000) for r in self.k]
        self.days, self.known = [], [0] * len(self.k)                                 # journées UTC complètes, et leur nombre à la clôture de chaque bougie
        for i, r in enumerate(self.k):
            if (r[0] + sw.H4) % DAY == 0 and i >= 5:
                self.days.append((max(x[2] for x in self.k[i - 5:i + 1]), min(x[3] for x in self.k[i - 5:i + 1]), r[4]))
            self.known[i] = len(self.days)

    def read(self, name, i):
        """Dernier relevé connu à la clôture i, s'il a 24 heures au plus."""
        return next((self.d[name][self.k[j][0] + sw.H4] for j in range(i, max(-1, i - 7), -1) if self.k[j][0] + sw.H4 in self.d[name]), None)

    def atr(self, i):
        D = self.days[:self.known[i]]
        tr = [max(h - lo, abs(h - pc), abs(lo - pc)) if pc else h - lo for (h, lo, _), pc in zip(D, [None] + [x[2] for x in D])]
        if len(tr) < 3:
            return None
        a = sum(tr[:14]) / len(tr[:14])
        for x in tr[14:]:
            a = (13 * a + x) / 14
        return a

    def mom(self, i, days):
        if i < 6 * days or i < 179:
            return None
        day = math.sqrt(sum(math.log(self.c[j] / self.c[j - 1]) ** 2 for j in range(max(1, i - 179), i + 1)) / 30)     # un jour ordinaire du mois écoulé
        return math.log(self.c[i] / self.c[i - 6 * days]) / day / math.sqrt(days)

    def start(self, i, kind):
        """Départ de la moyenne : lundi, 1er du mois ou 1er du trimestre, à minuit UTC."""
        t = datetime.fromtimestamp(self.k[i][0] / 1000, timezone.utc).replace(hour=0)
        a = {"W": t - timedelta(days=t.weekday()), "M": t.replace(day=1), "Q": t.replace(month={1: 1, 2: 1, 3: 1, 4: 4, 5: 4, 6: 4, 7: 7, 8: 7, 9: 7}.get(t.month, 10), day=1)}[kind]
        return a.timestamp() * 1000

    def vwap(self, i, kind):
        a = self.start(i, kind)
        R = [r for r in self.k[:i + 1] if r[0] >= a]
        return sum(r[6] for r in R) / sum(r[5] for r in R) if a >= self.k[0][0] else None

    def far(self, i, kind):
        w, a = self.vwap(i, kind), self.atr(i)
        return (self.c[i] - w) / a if w and a else None

    def off(self, i, kind):
        w = self.vwap(i, kind)
        return 100 * (self.c[i] - w) / w if w else None

    def doi(self, i, days):
        a, b = self.read("oi", i), self.read("oi", i - 6 * days) if i >= 6 * days else None
        return (a - b) / b if a and b else None

    def net(self, i0, i):
        """Achats moins ventes au marché, en part du volume, des bougies i0 à i comprises."""
        R = self.k[i0:i + 1]
        return sum(r[7] - (r[5] - r[7]) for r in R) / sum(r[5] for r in R)

    def funding(self, i):
        return sum(self.f[i - 17:i + 1]) / 3 * 36_500 if i >= 17 else None

    def breaks(self, step):
        """Cassures vues à la main. step : 1 (4 heures) ou 6 (journées). {bougie: (sens, niveau, heure du repère, positions, achats nets)}"""
        a = next(i for i in range(6) if self.k[i][0] % (step * sw.H4) == 0)
        G = [(max(r[2] for r in self.k[i:i + step]), min(r[3] for r in self.k[i:i + step]), i + step - 1) for i in range(a, len(self.k) - step + 1, step)]
        out = {}
        for j in range(7, len(G)):
            hit = {}
            for side, x in ((1, 0), (-1, 1)):
                P = [side * g[x] for g in G]                                           # un creux est un sommet à l'envers
                R = [p for p in range(max(3, j - 60), j - 3) if P[p] > max(P[p - 3:p]) and P[p] >= max(P[p + 1:j]) and P[j] > P[p]]      # sommet encore intact, dépassé maintenant
                if R:
                    hit[side] = max(R, key=lambda p: P[p])
            if len(hit) != 1:
                continue
            (side, p), = hit.items()
            i, i0 = G[j][2], G[p][2]
            if i - i0 <= 29 * 6 and self.read("oi", i) and self.read("oi", i0):
                out[i] = (side, G[p][0 if side > 0 else 1], self.k[i0][0] + sw.H4, self.read("oi", i) / self.read("oi", i0) - 1, self.net(i0 + 1, i))
        return out


class ByHandTests(unittest.TestCase):
    """Chaque nombre que la règle regarde, calculé deux fois : par le terminal, et à la main."""

    @classmethod
    def setUpClass(cls):
        cls.pairs = []
        for seed, kw in ((3, {}), (4, {"px": 0.003, "tick": 0.000005, "size": 1e-4})):      # une crypto à 100 $, une autre à 0,003 $ dont les prix se répètent
            d, b = noise(seed, **kw), noise(seed + 50, 640)                             # l'historique du Bitcoin commence dix jours plus tard
            for x in (d, b):
                x["fund"] = [(x["k"][0][0] - 5 * H, 0.05), *x["fund"], (x["k"][-1][0] + 9 * H, 0.05)]     # versés avant et après les bougies connues : comptés nulle part
            cls.pairs.append((serie("X", d), serie("BTCUSDT", b), Hand(d), Hand(b)))

    def same(self, a, b, why):
        if a is None or b is None:
            return self.assertIs(a, b, why)
        self.assertAlmostEqual(a, b, delta=1e-9 * max(1.0, abs(b)), msg=why)

    def test_every_measure(self):
        for S, B, X, Y in self.pairs:
            for i in [*range(0, 60, 1), *range(78, 90), *range(170, 200), *range(200, 700, 9), 699]:
                j = i - 60
                want = {"mom14": X.mom(i, 14), "mom30": X.mom(i, 30), "fund": X.funding(i), "crowd": X.read("ls", i), "vwW": X.far(i, "W"), "vwM": X.far(i, "M"), "vwQ": X.far(i, "Q"),
                        "pQ": X.off(i, "Q"), "oi1": X.doi(i, 1), "oi7": X.doi(i, 7), "oi14": X.doi(i, 14), "cvd7": X.net(i - 41, i) if i >= 41 else None}
                want.update({"bMom30": Y.mom(j, 30), "bMove30": Y.c[j] / Y.c[j - 180] - 1 if j >= 180 else None, "bVwW": Y.far(j, "W"), "bVwM": Y.far(j, "M"), "bpW": Y.off(j, "W"),
                             "bpM": Y.off(j, "M")} if j >= 0 else dict.fromkeys(("bMom30", "bMove30", "bVwW", "bVwM", "bpW", "bpM")))
                got = sw.measures(S, i, B, B.at(S.end(i)), {"spx5": 1.0})
                self.assertEqual(got.pop("spx5"), 1.0)
                self.assertEqual(set(got), set(want))
                for k in want:
                    self.same(got[k], want[k], (k, i))

    def test_every_break_and_every_signal(self):
        n = {"acheteurs": 0, "cassure": 0}
        more = [noise(seed, px=0.003, tick=0.00001) for seed in range(5, 13)]
        for S, X in [(p[0], p[2]) for p in self.pairs] + [(serie("X", d), Hand(d)) for d in more]:
            four, day = X.breaks(1), X.breaks(6)
            self.assertTrue(len(four) > 40 and len(day) > 5)
            for tf, hand in (("4h", four), ("1d", day)):
                got = S.breaks(tf)
                self.assertEqual(sorted(got), sorted(hand), tf)
                for i, (side, lvl, t0, oi, net) in hand.items():
                    e = got[i]
                    self.assertEqual((e["dir"], e["lvl"], e["t0"], e["tf"]), (side, lvl, t0, tf))
                    self.same(e["oi"], oi, i)
                    self.same(e["cvd"], net, i)
            for i in range(len(S)):
                want = None
                for e, daily in ((day.get(i), True), (four.get(i), False)):             # la cassure journalière passe devant
                    if want or not e or i < 270:                                        # 45 jours d'historique au moins
                        continue
                    if e[0] < 0 and e[3] > 0.005 and e[4] < -0.01 and X.funding(i) >= 0 and X.mom(i, 14) > -1:
                        want = "acheteurs"                                              # creux cassé, positions ouvertes, vendeurs pressés, acheteurs qui paient, chute pas déjà faite
                    elif e[0] > 0 and not daily and e[4] > 0.01 and abs(e[3]) > 0.005:
                        want = "cassure"
                got = sw.candidate(S, i)
                self.assertEqual(got and got[0], want, i)
                if want:
                    n[want] += 1
        self.assertTrue(min(n.values()) >= 20, n)

    def test_the_market_around(self):
        """Bourse et volatilité des options, à la main : variation sur cinq séances, et rang parmi les 365 derniers jours."""
        rnd = random.Random(2)
        spx, dvol = [(T0 - k * DAY, 6000 + rnd.gauss(0, 50)) for k in range(90, 0, -1)], [(T0 - k * DAY, 45 + rnd.gauss(0, 8)) for k in range(500, 0, -1)]
        c = sw.Contexte(spx, dvol)
        for T in (T0, T0 - 3 * DAY - 2 * sw.H4, T0 - 40 * DAY + sw.H4):
            a, b = [v for t, v in spx if t + DAY <= T], [v for t, v in dvol if t + DAY <= T]
            got = c.at(T)
            self.assertAlmostEqual(got["spx5"], 100 * (a[-1] - a[-6]) / a[-6])
            self.assertAlmostEqual(got["dvr"], sum(1 for x in b[-365:] if x <= b[-1]) / min(365, len(b)))
            self.assertEqual(got["dvol"], b[-1])
        self.assertEqual([sw.Contexte(spx[-n:]).at(T0)["spx5"] is None for n in (5, 6)], [True, False])
        self.assertEqual([sw.Contexte(dvol=dvol[-n:]).at(T0)["dvr"] is None for n in (120, 121)], [True, False])
        self.assertEqual([c.at(T0 + d)["spx5"] is None for d in (12 * DAY - sw.H4, 12 * DAY)], [False, True])          # la dernière séance connue a 12 jours : trop vieux

    def test_the_facts_are_those_that_were_measured(self):
        """Les pourcentages livrés (reports/swing_ALL.json) ne valent que pour ces faits et ces seuils : en changer un demande de refaire la mesure (tools/mesure_swing.py)."""
        say = {k: " ".join(f"{key}{op}{lim:g}" for _, key, op, lim in F) for k, F in sw.FACTS.items()}
        self.assertEqual(say, {"acheteurs": "crowd>2.45 fund>5 bMom30<0.5 bVwW<0 spx5<1 vwQ<0 dvr<0.5", "cassure": "bVwW>0.1 bVwM>0.1 bMom30>0 vwQ>0 cvd7>0 crowd<2.45 oi7<0.07 spx5>-1"})
        self.assertEqual((sw.NEED, sw.PAIR_NEED, sw.WAVE_H, sw.WAVE_N, sw.OI_FLAT, sw.CVD_FLAT, sw.STOP_ATR, sw.HOLD_H), ({"acheteurs": 5, "cassure": 6}, 4, 72, 5, 0.005, 0.01, 1.5, 336))
        self.assertEqual((sw.SWING_N, sw.SWING_LOOK, sw.REF_DAYS, sw.WARM, sw.TP1_R, sw.TP2_R, sw.MARKET, len(set(sw.UNIVERSE))), (3, 60, 29, 270, 1, 2, ("BTCUSDT", "SOLUSDT", "ETHUSDT"), 31))
        self.assertEqual((sw.WEEK_MAX, sw.MONTH_MAX, sw.SAME_MAX, sw.LATE_H, sw.ORDER_H, sw.LATE_DOWN, sw.LATE_UP), (2, 5, 2, 72, 168, -0.6, 0.3))
        for k, F in sw.FACTS.items():                                                   # juste au seuil : pas réuni ; un cheveu plus loin dans le bon sens : réuni
            for name, key, op, lim in F:
                a, b = sw.score(k, {key: lim}), sw.score(k, {key: lim + (1e-6 if op == ">" else -1e-6)})
                self.assertEqual((a[0], a[1], a[2][name], b[0], b[2][name]), (0, 1, False, 1, True), (k, name))


class SignalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = sw.Contexte(SPX, DVOL)

    def test_trapped_buyers_and_carried_breakout(self):
        for side, setup, n in ((-1, "acheteurs", 7), (1, "cassure", 8)):
            S = {s: serie(s, d) for s, d in market(side=side).items()}
            got = [s for s in signals(S, self.ctx) if s["sym"] == "SOLUSDT"]
            self.assertEqual([(s["t"], s["setup"], s["side"], s["pts"], s["known"]) for s in got], [(T0, setup, side, n, n)])
            ev = got[0]["ev"]
            far = S["SOLUSDT"].h[-1] if side > 0 else S["SOLUSDT"].l[-1]
            self.assertTrue(ev["oi"] > sw.OI_FLAT and side * ev["cvd"] > sw.CVD_FLAT and side * (far - ev["lvl"]) > 0)

    def test_what_cancels_a_signal(self):
        def one(d):
            S = {"BTCUSDT": serie("BTCUSDT", slope()), "SOLUSDT": serie("SOLUSDT", d)}
            return [s["setup"] for s in signals(S, self.ctx) if s["sym"] == "SOLUSDT" and s["t"] == T0]
        self.assertEqual(one(coin()), ["acheteurs"])
        self.assertEqual(one(coin(oi_step=-0.0005)), [])                             # des positions se ferment : personne n'est piégé
        self.assertEqual(one(coin(delta=-0.04)), [])                                 # les acheteurs agressifs dominent encore
        self.assertEqual(one(coin(rate=-0.0001)), [])                                # ce sont les vendeurs qui paient
        self.assertEqual(one(coin(rate=0.0)), ["acheteurs"])                         # personne ne paie : le signal tient, le fait « funding » manquera
        self.assertEqual(one({**coin(), "oi": {}}), [])                              # intérêt ouvert inconnu : pas de signal
        crash = coin()
        for r in crash["k"][:-84]:
            r[1:5] = [x * 1.4 for x in r[1:5]]                                       # la chute est déjà faite
        self.assertEqual(one(crash), [])

    def test_a_missing_fact_never_counts(self):
        S, B = serie("X", {**coin(), "ls": {}}), serie("BTCUSDT", slope())
        n, known, facts = sw.score("acheteurs", sw.measures(S, 899, B, B.at(T0), sw.Contexte().at(T0)))
        self.assertEqual((n, known), (4, 4))
        self.assertEqual({k for k, v in facts.items() if v is None}, {"crowd", "spx", "dvol"})
        n, known, _ = sw.score("acheteurs", sw.measures(S, 899, B, -1, self.ctx.at(T0)))                          # pas de Bitcoin à cette heure
        self.assertEqual((n, known), (4, 4))

    def test_context_is_known_one_day_later_and_not_forever(self):
        c = sw.Contexte([(T0 - 10 * DAY + k * DAY, 100.0 + k) for k in range(11)], [(T0 - k * DAY, 50.0) for k in range(200)])
        self.assertAlmostEqual(c.at(T0)["spx5"], (109.0 / 104.0 - 1) * 100)          # la clôture du jour même n'est pas encore publiée
        self.assertAlmostEqual(c.at(T0 + DAY)["spx5"], (110.0 / 105.0 - 1) * 100)
        self.assertIsNone(c.at(T0 + 14 * DAY)["spx5"])                               # trop vieux : absent
        self.assertEqual(c.at(T0)["dvr"], 1.0)
        self.assertIsNone(sw.Contexte(dvol=[(T0 - k * DAY, 50.0) for k in range(100)]).at(T0)["dvr"])             # moins de 120 jours : pas de rang

    def test_nothing_comes_from_the_future(self):
        """Mêmes signaux, mêmes notes, que la suite soit connue ou non."""
        D = {"BTCUSDT": noise(10), "SOLUSDT": noise(11), "AAAUSDT": noise(12)}
        full = signals({s: serie(s, d) for s, d in D.items()}, self.ctx)
        self.assertGreater(len(full), 12)
        for s in random.Random(5).sample(full, 8) + full[-2:]:
            cut = {k: serie(k, d, end=s["t"]) for k, d in D.items()}
            ctx = sw.Contexte([x for x in SPX if x[0] + DAY <= s["t"]], [x for x in DVOL if x[0] + DAY <= s["t"]])
            S = cut[s["sym"]]
            self.assertEqual(S.end(len(S) - 1), s["t"])
            self.assertEqual(sw.signal(S, len(S) - 1, cut["BTCUSDT"], ctx), s)


class WaveTests(unittest.TestCase):
    @staticmethod
    def sig(sym, hours, pts=6, setup="acheteurs"):
        return {"sym": sym, "t": T0 + int(hours * H), "setup": setup, "pts": pts, "side": sw.SIDE[setup]}

    def test_five_different_coins_in_72_hours(self):
        W = sw.Vague([self.sig("A", -72), self.sig("B", -76), self.sig("C", -10), self.sig("C", -2), self.sig("D", 0, pts=5), self.sig("E", 4), self.sig("F", -3, pts=4)])
        self.assertEqual(W.at("acheteurs", T0), {"A": T0 - 72 * H, "C": T0 - 2 * H, "D": T0})        # la même crypto ne compte qu'une fois, 4 faits ne suffisent pas
        self.assertEqual((W.born("acheteurs", T0), W.born("acheteurs", T0 - H), W.at("cassure", T0)), (True, False, {}))
        W.add(self.sig("D", 0))
        self.assertEqual([(s, (t - T0) // H) for t, s in W.by["acheteurs"]], [("B", -76), ("A", -72), ("C", -10), ("C", -2), ("D", 0), ("E", 4)])     # dans l'ordre, et D une seule fois
        self.assertFalse(W.born("acheteurs", T0 + 8 * H))
        up = sw.Vague([self.sig("A", 0, pts=5, setup="cassure"), self.sig("B", 0, pts=6, setup="cassure")])
        self.assertEqual(up.at("cassure", T0), {"B": T0})                             # à l'achat, il faut 6 faits sur 8

    def test_limits(self):
        def idea(sym, days, side=-1, end=None):
            return {"t": T0 - int(days * DAY), "sym": sym, "side": side, "end": None if end is None else T0 - int(end * DAY)}
        room = lambda book, side=-1, sym="BTCUSDT": sw.room(book, T0, side, sym)
        self.assertIsNone(room([]))
        self.assertEqual(room([idea("SOLUSDT", 8, 1)]), "sens")                       # jamais un achat et une vente en même temps
        self.assertIsNone(room([idea("SOLUSDT", 8, 1, end=1)]))
        self.assertIsNone(room([idea("SOLUSDT", 8, 1, end=0)]))                       # finie à cette clôture même : la place est libre
        self.assertEqual(room([idea("BTCUSDT", 8)]), "paire")
        self.assertEqual(room([idea("SOLUSDT", 9), idea("PUMPUSDT", 8)]), "ouvertes")
        self.assertEqual(room([idea("SOLUSDT", 3, end=1), idea("PUMPUSDT", 6.9, end=1)]), "semaine")
        self.assertIsNone(room([idea("SOLUSDT", 3, end=1), idea("PUMPUSDT", 7, end=1)]))
        self.assertEqual(room([idea("SOLUSDT", d, end=1) for d in (8, 12, 16, 20, 29.9)]), "mois")
        self.assertIsNone(room([idea("SOLUSDT", d, end=1) for d in (8, 12, 16, 20, 30)]))


class ProposeTests(unittest.TestCase):
    PAIRS = ("BTCUSDT", "SOLUSDT", "PUMPUSDT")

    def setUp(self):
        self.ctx = sw.Contexte(SPX, DVOL)

    def idea(self, pairs=PAIRS, book=(), side=-1, drop=(), rule=sw.Regle):
        S = {s: serie(s, d) for s, d in market(side=side).items()}
        sigs = [s for s in signals(S, self.ctx) if s["sym"] not in drop]
        return sw.propose(T0, [s for s in sigs if s["t"] == T0], sw.Vague(sigs), S, self.ctx, pairs, list(book), rule), S

    def test_the_pair_that_signals_itself_comes_first(self):
        x, S = self.idea()
        a = S["SOLUSDT"].atr[899]
        self.assertEqual((x["sym"], x["side"], x["own"], x["pts"], x["max"], x["until"] - T0), ("SOLUSDT", -1, True, 7, 7, 14 * DAY))
        self.assertEqual(sorted(x["wave"]), ["AAAUSDT", "BBBUSDT", "CCCUSDT", "DDDUSDT", "SOLUSDT"])
        self.assertEqual(x["wave"][-1], "SOLUSDT")                                    # dans l'ordre d'arrivée
        self.assertAlmostEqual(x["stop"] - x["entry"], 1.5 * a)
        self.assertAlmostEqual(x["entry"] - x["tp1"], 1.5 * a)
        self.assertAlmostEqual(x["entry"] - x["tp2"], 3.0 * a)

    def test_buys_are_the_mirror(self):
        x, _ = self.idea(side=1)
        self.assertEqual((x["sym"], x["setup"], x["side"], x["max"]), ("SOLUSDT", "cassure", 1, 8))
        self.assertTrue(x["stop"] < x["entry"] < x["tp1"] < x["tp2"])

    def test_four_coins_are_not_a_wave(self):
        self.assertIsNone(self.idea(drop=("AAAUSDT",))[0])

    def test_the_wave_is_enough_only_for_measured_pairs(self):
        x, _ = self.idea(pairs=("BTCUSDT", "PUMPUSDT"))                               # SOL signale, mais n'est pas suivie
        self.assertEqual((x["sym"], x["own"], x["ev"]), ("BTCUSDT", False, None))
        self.assertIsNone(self.idea(pairs=("PUMPUSDT",))[0])                          # PUMP n'est jamais prise sans son propre signal
        D = {**market(), "PUMPUSDT": coin(px=0.004)}                                  # cette fois elle casse aussi : elle est prise, à 0,004 $
        S = {s: serie(s, d) for s, d in D.items()}
        sigs = signals(S, self.ctx)
        x = sw.propose(T0, [s for s in sigs if s["t"] == T0], sw.Vague(sigs), S, self.ctx, ["PUMPUSDT"], [])
        self.assertEqual((x["sym"], x["own"], x["entry"], round(x["entry"], 4)), ("PUMPUSDT", True, S["PUMPUSDT"].c[899], 0.0039))
        self.assertAlmostEqual(x["stop"] / x["entry"] - 1, 1.5 * S["PUMPUSDT"].atr[899] / x["entry"])

    def test_no_reading_without_enough_history(self):
        S = {s: serie(s, d) for s, d in market().items()}
        young = {"k": market()["PUMPUSDT"]["k"][-260:], "oi": {}, "ls": {}, "fund": []}        # une paire cotée depuis 43 jours
        self.assertEqual(set(sw.readings({**S, "PUMPUSDT": serie("PUMPUSDT", young)}, T0, self.ctx, ["SOLUSDT", "PUMPUSDT", "INCONNUE"])), {"SOLUSDT"})
        self.assertEqual(sw.readings({"SOLUSDT": S["SOLUSDT"]}, T0, self.ctx, ["SOLUSDT"]), {})   # sans le Bitcoin, aucune lecture

    def test_busy_pair_leaves_its_place_to_the_next_one(self):
        live = {"t": T0 - 8 * DAY, "sym": "SOLUSDT", "side": -1, "end": None}
        self.assertEqual(self.idea(book=[live])[0]["sym"], "BTCUSDT")
        self.assertIsNone(self.idea(book=[{**live, "side": 1}])[0])

    def test_choice_between_pairs(self):
        """Celle qui signale elle-même d'abord, puis celle qui réunit le plus de faits, puis l'ordre de tes paires ; quatre faits suffisent, pas trois."""
        S = {s: serie(s, d) for s, d in market().items()}
        S["ETHUSDT"] = serie("ETHUSDT", slope(px=3000.0))
        sigs = signals(S, self.ctx)
        born, wave = [s for s in sigs if s["t"] == T0], sw.Vague(sigs)

        def pick(pts, pairs=("BTCUSDT", "ETHUSDT", "SOLUSDT"), born=born):
            class Fixed(sw.Regle):
                measures = staticmethod(lambda S, i, B, j, c: {"sym": S.sym})
                score = staticmethod(lambda k, m: (pts[m["sym"]], 7, {}))
            x = sw.propose(T0, born, wave, S, self.ctx, pairs, [], Fixed)
            return x and (x["sym"], x["pts"], x["own"])
        self.assertEqual(pick({"BTCUSDT": 7, "ETHUSDT": 7, "SOLUSDT": 4}), ("SOLUSDT", 4, True))
        self.assertEqual(pick({"BTCUSDT": 4, "ETHUSDT": 6, "SOLUSDT": 3}), ("ETHUSDT", 6, False))
        self.assertEqual(pick({"BTCUSDT": 5, "ETHUSDT": 5, "SOLUSDT": 3}), ("BTCUSDT", 5, False))
        self.assertEqual(pick({"BTCUSDT": 5, "ETHUSDT": 5, "SOLUSDT": 3}, ("ETHUSDT", "BTCUSDT")), ("ETHUSDT", 5, False))
        self.assertEqual(pick({"BTCUSDT": 4, "ETHUSDT": 3, "SOLUSDT": 3}), ("BTCUSDT", 4, False))
        self.assertIsNone(pick({"BTCUSDT": 3, "ETHUSDT": 3, "SOLUSDT": 3}))
        other = {**born[0], "sym": "ZZZUSDT"}
        weak = [other, {**next(s for s in born if s["sym"] == "SOLUSDT"), "pts": 4}]       # SOL casse aussi, avec trop peu de faits pour compter : ce n'est pas son signal
        self.assertEqual(pick({"BTCUSDT": 5, "ETHUSDT": 4, "SOLUSDT": 5}, born=weak), ("BTCUSDT", 5, False))

    def test_the_pair_needs_four_facts_itself(self):
        class Hard(sw.Regle):
            need = 8
        self.assertIsNone(self.idea(rule=Hard)[0])                                    # la mesure « sans tricher » passe sa propre règle

        class Zero(sw.Regle):
            score = staticmethod(lambda k, m: (3, 7, {}))
        self.assertIsNone(self.idea(rule=Zero)[0])


class ExitTests(unittest.TestCase):
    def run_(self, points, side=-1, until=T0 + 336 * H, wick=0.0):
        lv = sw.levels(side, 100.0, 2.0)                                              # stop à 3 $, objectifs à 3 $ et 6 $
        return sw.play(path(points, wick=wick, step=H), side, lv["entry"], lv["stop"], lv["tp1"], lv["tp2"], until, H)

    def test_every_way_out(self):
        for side in (-1, 1):
            p = lambda x: 100.0 + side * x
            for points, how, r in (([(p(-3.1), 30)], "stop", -1.0), ([(p(3.1), 30), (p(-0.1), 30)], "tp1", 0.5), ([(p(3.1), 30), (p(1.0), 20), (p(6.1), 30)], "tp2", 1.5),
                                   ([(p(1.5), 336)], "temps", 0.5), ([(p(3.1), 30), (p(4.5), 306)], "tp1temps", 0.5 + 0.75), ([(p(-1.5), 336)], "temps", -0.5)):
                x = self.run_(points, side)
                self.assertEqual(x["how"], how, (side, points))
                self.assertAlmostEqual(x["r"], r, places=6, msg=str((side, points)))

    def test_the_worst_comes_first_inside_a_candle(self):
        self.assertEqual(self.run_([(100.0, 1), (100.0, 1)], wick=3.5)["how"], "stop")                            # stop et objectif dans la même bougie
        lv = sw.levels(1, 100.0, 2.0)
        x = sw.play([(T0, 103.2, 99.9, 103.0), (T0 + H, 106.5, 99.9, 106.0)], 1, 100.0, lv["stop"], lv["tp1"], lv["tp2"], None, H)
        self.assertEqual((x["how"], x["r"], x["t1"]), ("tp1", 0.5, T0))               # retour à l'entrée compté avant l'objectif 2

    def test_still_running(self):
        x = self.run_([(97.5, 100)])
        self.assertEqual((x["how"], x["r"], x["end"]), (None, None, None))
        x = self.run_([(96.9, 100)])
        self.assertEqual((x["how"], x["t1"]), (None, T0 + 96 * H))
        self.assertIsNone(sw.play([], -1, 100.0, 103.0, 97.0, 94.0, T0 + DAY, H)["how"])
        self.assertIsNone(self.run_([(99.0, 300)])["how"])                            # bougies de la fin pas encore lues : on attend

    def test_a_level_touched_exactly_is_touched(self):
        for side in (-1, 1):
            lv, p = sw.levels(side, 100.0, 2.0), lambda x: 100.0 + side * x
            calm, one = (T0, 100.1, 99.9, 100.0), lambda k, x: (T0 + k * H, max(p(x), p(1.0)), min(p(x), p(1.0)), p(1.0))
            play = lambda *bars: sw.play([calm, *bars], side, lv["entry"], lv["stop"], lv["tp1"], lv["tp2"], None, H)["how"]
            self.assertEqual((play(one(1, -3)), play(one(1, 3), one(2, 0)), play(one(1, 3), one(2, 6))), ("stop", "tp1", "tp2"), side)
            self.assertEqual((play(one(1, -2.99)), play(one(1, 2.99), one(2, 0)), play(one(1, 3), one(2, 0.01), one(3, 5.99))), (None, None, None), side)

    def test_nothing_counts_after_the_end(self):
        x = self.run_([(99.0, 48), (104.0, 10)], until=T0 + 48 * H)                   # le stop n'est touché qu'après la date de fin : l'idée était déjà fermée
        self.assertEqual((x["how"], x["end"], x["exit"]), ("temps", T0 + 48 * H, 99.0))
        self.assertAlmostEqual(x["r"], 1 / 3)
        x = self.run_([(96.9, 24), (98.5, 24), (93.0, 10)], until=T0 + 48 * H)
        self.assertEqual((x["how"], round(x["r"], 3)), ("tp1temps", 0.75))            # la moitié à l'objectif 1, le reste au prix du dernier jour


class LateTests(unittest.TestCase):
    def late(self, points, hours, side=-1, price=None):
        bars = path(points, step=H)
        return sw.late(swing_idea(side=side), bars, bars[-1][3] if price is None else price, T0 + int(hours * H))[0]

    def test_when_an_idea_can_still_be_taken(self):
        for side in (-1, 1):
            p = lambda x: 100.0 + side * x
            self.assertEqual(self.late([(p(0.8), 20)], 20, side), "ok")
            self.assertEqual(self.late([(p(1.0), 20)], 20, side), "parti")            # +0,33 fois le risque : trop tard au marché, ordre au prix d'origine
            self.assertEqual(self.late([(p(-1.7), 20)], 20, side), "ok")
            self.assertEqual(self.late([(p(-1.9), 20)], 20, side), "contre")
            self.assertEqual(self.late([(p(-3.1), 10), (p(0.0), 10)], 20, side), "stop")
            self.assertEqual(self.late([(p(3.1), 10), (p(0.0), 10)], 20, side), "tp1")
            self.assertEqual(self.late([(p(0.0), 20)], 20, side, price=p(3.2)), "tp1")        # le prix de l'instant, plus récent que les bougies
            self.assertEqual(self.late([(p(0.0), 20)], 20, side, price=p(-3.2)), "stop")
            self.assertEqual(self.late([(p(0.0), 72)], 72, side), "ok")
            self.assertEqual(self.late([(p(0.0), 73)], 73, side), "vieux")
            self.assertEqual(self.late([(p(1.5), 100)], 100, side), "vieux")          # l'ordre au prix d'origine, lui aussi, doit être donné dans les 3 jours
            for x, code in ((-3, "stop"), (3, "tp1"), (-2.9, "ok"), (2.9, "ok")):      # exactement au niveau, dès la première bougie : touché ; juste avant : non
                bar = [(T0, max(100.0, p(x)), min(100.0, p(x)), 100.0)]
                self.assertEqual(sw.late(swing_idea(side=side), bar, 100.0, T0 + H)[0], code, (side, x))
            self.assertEqual([sw.late(swing_idea(side=side), [], p(x), T0 + H)[0] for x in (-3, 3)], ["stop", "tp1"])
            old = [(T0 - 2 * H, 110.0, 90.0, 100.0), (T0 - H, 110.0, 90.0, 100.0)]    # avant sa naissance, le prix a pu toucher le stop et l'objectif : rien à voir avec elle
            self.assertEqual(sw.late(swing_idea(side=side), old + path([(100.0, 5)], step=H), 100.0, T0 + 5 * H), ("ok", 0.0, None))


if __name__ == "__main__":
    unittest.main()
