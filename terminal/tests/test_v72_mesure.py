"""V72 : l'outil qui mesure la règle des idées (tools/mesure_swing.py) et le rapport livré. La mesure utilise le même code que le direct, compte les frais
et le funding, n'apprend que du passé ; les chiffres cités sur Telegram et dans la page Backtest sont ceux du rapport, sans contradiction entre eux."""
from __future__ import annotations
import csv
import gzip
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from alerts import ideacard
from data import reports as reports_mod
from engine import swing as sw
from tests.idees_v72 import DAY, DVOL, H, SPX, T0, market, serie
from tools import mesure_swing as tool

ROOT = Path(__file__).resolve().parent.parent
REP = json.loads((ROOT / "reports" / "swing_ALL.json").read_text(encoding="utf-8"))


def write(folder: Path, sym: str, bars, oi=None, ls=None, fund=None) -> None:
    """bars : [(t, ouverture, haut, bas, clôture)] d'une heure, au format de l'outil."""
    with gzip.open(folder / f"{sym}.csv.gz", "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        for t, o, h, l, c in bars:
            end = t + H
            w.writerow([t, o, h, l, c, 1000, 1000 * (o + c) / 2, 480, (oi or {}).get(end, ""), (ls or {}).get(end, ""), (fund or {}).get(end, "")])


class PlayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def pair(self, closes, sym="BTCUSDT", wick=0.0, **kw):
        bars, p = [], closes[0]
        for k, c in enumerate(closes):
            bars.append((T0 + k * H, p, max(p, c) + wick, min(p, c) - wick, c))
            p = c
        write(self.dir, sym, bars, **kw)
        return tool.Paire(self.dir, sym)

    def test_costs_and_funding_are_paid(self):
        p = self.pair([100.0] * 10 + [97.0] * 400, fund={T0 + 8 * H: 0.001})               # vente à 100, stop 103 : objectif 1 à la 11e heure, puis fin des 14 jours
        g = p.play(T0, -1, 3.0)
        cost = 100 * 2 * (0.0005 + 0.0002) / 3                                              # deux côtés, frais et glissement du Bitcoin
        self.assertEqual((g["how"], g["end"], g["hours"]), ("tp1temps", T0 + 336 * H, 336))
        self.assertAlmostEqual(g["r"], 1.0 - cost + 100 * 0.001 / 3)                        # le funding versé par les acheteurs revient au vendeur
        self.assertAlmostEqual(p.play(T0, -1, 3.0, 2.0)["r"], 1.0 - 2 * cost + 100 * 0.001 / 3)
        self.assertAlmostEqual(p.play(T0, -1, 3.0, 0.0)["r"], 1.0 + 100 * 0.001 / 3)

    def test_same_exit_as_the_live_rule(self):
        rnd = random.Random(4)
        for k in range(12):
            closes = [100.0]
            for _ in range(420):
                closes.append(closes[-1] * (1 + rnd.gauss(0, 0.006)))
            p, side = self.pair(closes, wick=0.1), rnd.choice((-1, 1))
            lv = sw.levels(side, p.o[0], 2.0)
            live = sw.play(p.bars[:sw.HOLD_H], side, lv["entry"], lv["stop"], lv["tp1"], lv["tp2"], T0 + sw.HOLD_H * H)
            g = p.play(T0, side, lv["risk"], 0.0)
            self.assertEqual((g["how"], g["end"]), (live["how"], live["end"]))
            self.assertAlmostEqual(g["r"], live["r"])

    def test_taken_later_or_not_at_all(self):
        p = self.pair([100.0] * 5 + [100.6] * 5 + [96.5] * 400)
        g = p.play(T0, -1, 3.0, late=8)                                                      # 8 h après : vendu à 100,60 avec le stop et les objectifs d'origine
        self.assertEqual(g["how"], "tp1temps")
        self.assertGreater(g["r"], p.play(T0, -1, 3.0)["r"])
        self.assertEqual(p.play(T0, -1, 3.0, late=12), "raté")                               # l'objectif 1 a été touché avant
        self.assertIsNone(p.play(T0 - H, -1, 3.0))
        self.assertEqual(self.pair([100.0] * 50).play(T0, -1, 3.0)["r"], None)               # pas fini : pas de résultat

    def test_holes_are_flat_candles(self):
        bars = [(T0 + k * H, 100.0, 101.0, 99.0, 100.0 + k) for k in range(24) if k not in (5, 6)]
        write(self.dir, "SOLUSDT", bars)
        p = tool.Paire(self.dir, "SOLUSDT")
        self.assertEqual((len(p.bars), p.bars[5], p.bars[6][1:]), (24, (T0 + 5 * H, 104.0, 104.0, 104.0), (104.0, 104.0, 104.0)))
        self.assertEqual(len(p.s), 6)


class LearnTests(unittest.TestCase):
    def rules(self, sigs, extra=()):
        """La règle de chaque année, telle que l'outil la joue (tool.strict), et ce qui est donné au portefeuille."""
        given = {}

        def book(own, P, C, t0, rule, pairs=None):
            given.setdefault("own", own), given.setdefault("t0", t0), given.setdefault("rule", rule), given.setdefault("pairs", []).append(pairs)
            return []
        with mock.patch.dict(tool.G, {"sigs": sigs, "extra": list(extra), "P": {}, "ctx": None}), mock.patch.object(tool, "book", book):
            return tool.strict((3, 0.4, 0))["rules"], given

    def test_nothing_is_learnt_from_the_years_to_come(self):
        """Tout ce qui se passe à partir de quinze jours avant le 1er janvier (un trade dure jusqu'à quatorze jours : son résultat n'était pas encore connu), et
        toutes les années suivantes, peut changer du tout au tout : la règle de l'année reste la même. Un seul trade d'avant qui change, et elle bouge."""
        rnd, sigs, t = random.Random(9), [], tool.ms(2021)
        while t < tool.ms(2025, 6):
            sell = rnd.random() < 0.5
            sigs.append({"sym": f"C{rnd.randrange(12)}", "side": -1 if sell else 1, "setup": "acheteurs" if sell else "cassure", "t": t, "hours": 60, "r": rnd.gauss(0.1, 1),
                         "m": {k: rnd.gauss(0, 1) for k in ("fund", "crowd", "vwQ", "oi7", "spx5")}})
            t += rnd.randrange(4, 60) * H
        base, given = self.rules(sigs)
        self.assertEqual(list(base), ["2023", "2024", "2025"])
        self.assertTrue(all(len(base[y][k]["facts"]) == 3 for y in base for k in sw.SIDE))
        for y in (2023, 2024, 2025):
            cut = tool.ms(y) - 14 * DAY
            other = [s if s["t"] < cut else {**s, "r": rnd.gauss(-1, 3), "m": {k: rnd.gauss(5, 9) for k in s["m"]}} for s in sigs]
            self.assertGreater(sum(1 for a, b in zip(sigs, other) if a is not b and a["t"] < tool.ms(y)), 2)          # des trades encore ouverts au 1er janvier
            got = self.rules(other)[0]
            self.assertEqual({k: v for k, v in got.items() if int(k) <= y}, {k: v for k, v in base.items() if int(k) <= y}, y)
            past = [{**s, "m": {k: v + 1 for k, v in s["m"].items()}} if s["t"] < cut else s for s in sigs]
            self.assertNotEqual(self.rules(past)[0][str(y)], base[str(y)])                    # l'épreuve voit bien un changement quand il y en a un
        # chaque idée est jugée par la règle de son année, et le portefeuille commence en 2023
        self.assertEqual((given["t0"], min(s["t"] for s in given["own"]) >= tool.ms(2023)), (tool.ms(2023), True))
        for s in given["own"][::25]:
            facts = base[str(tool.year(s["t"]))][s["setup"]]
            n = sum(1 for k, way, md in facts["facts"] if (s["m"][k] > md) == (way == ">"))
            self.assertEqual(s["pts"], 99 if n >= facts["need"] else 0)

    def test_a_coin_measured_alone_teaches_nothing(self):
        """V74 : ZEC et HYPE, hors des 31, sont jugées par la règle ; leurs trades ne la changent pas, et elles n'ont leur propre rejeu que si elles ont des signaux."""
        rnd = random.Random(4)
        one = lambda k, sym: {"sym": sym, "side": -1, "setup": "acheteurs", "t": tool.ms(2021) + k * 40 * H, "hours": 60, "r": rnd.gauss(0, 1), "m": {q: rnd.gauss(0, 1) for q in ("fund", "crowd", "vwQ", "oi7", "spx5")}}
        sigs = [one(k, f"C{k % 12}") for k in range(700)]
        base, plain = self.rules(sigs)
        got, given = self.rules(sigs, [{**one(k, "ZECUSDT"), "r": 9.0} for k in range(700)])
        self.assertEqual(got, base)
        self.assertEqual((plain["pairs"], given["pairs"]), ([tool.PAIRS], [tool.PAIRS, ["ZECUSDT"]]))
        self.assertTrue(any(s["sym"] == "ZECUSDT" for s in given["own"]) and not any(s["sym"] == "ZECUSDT" for s in plain["own"]))

    def test_what_is_learnt(self):
        """Le passé donne les seuils, le sens de chaque fait et la note à réunir."""
        rnd = random.Random(1)
        past = [{"sym": f"C{k % 9}", "side": -1, "t": T0 + k * 20 * H, "hours": 30, "r": rnd.gauss(0, 1) + (0.8 if k % 2 else 0), "m": {"fund": 10.0 if k % 2 else 1.0, "crowd": rnd.random()}} for k in range(200)]
        F, need = tool.learn(past, 5, 0.4)
        self.assertEqual((F[0][1], F[0][0]), ("fund", True))                                  # le fait qui gagne vraiment arrive en tête, dans le bon sens
        self.assertGreaterEqual(sum(1 for s in past if tool.points(s["m"], F) >= need), 0.4 * len(past))
        self.assertEqual(tool.points({}, F), 0)                                               # donnée absente : le fait ne compte pas

    def test_a_week_counts_as_one(self):
        one = [{"t": T0 + k * H, "r": 1.0 if k % 2 else -1.0} for k in range(40)]
        same = [{"t": T0 + k * H, "r": 1.0} for k in range(20)] + [{"t": T0 + (k + 24 * 7) * H, "r": -1.0} for k in range(20)]
        self.assertLess(tool.tstat(one)[1], tool.tstat(same)[1])

    def test_signals_of_one_coin_do_not_overlap(self):
        L = [{"sym": "A", "side": -1, "t": T0 + h * H, "hours": 10} for h in (0, 5, 10, 30)] + [{"sym": "A", "side": 1, "t": T0 + 31 * H, "hours": 10}]
        self.assertEqual([(s["t"] - T0) // H for s in tool.spaced(L)], [0, 10, 30, 31])
        self.assertEqual([(s["t"] - T0) // H for s in tool.spaced(L, 168)], [0, 31])


class BookTests(unittest.TestCase):
    def test_the_book_gives_the_same_ideas_as_the_radar(self):
        S = {s: serie(s, d) for s, d in market(more=30).items()}
        ctx, B = sw.Contexte(SPX, DVOL), S["BTCUSDT"]
        sigs = sorted((s for X in S.values() for i in range(sw.WARM, len(X)) for s in [sw.signal(X, i, B, ctx)] if s), key=lambda s: (s["t"], s["sym"]))

        class P:
            def __init__(self, s):
                self.s = s

            def play(self, T, side, risk, mult=1.0, late=0):
                return {"r": 1.0, "how": "tp2", "end": T + 2 * DAY, "hours": 48}
        out = tool.book(sigs, {s: P(S[s]) for s in tool.PAIRS if s in S}, ctx, T0 - DAY, lambda T: sw.Regle)
        self.assertEqual([(p["sym"], p["t"], p["side"], p["own"]) for p in out], [("SOLUSDT", T0, -1, True), ("BTCUSDT", T0 + 12 * H, -1, False)])


class ShippedReportTests(unittest.TestCase):
    """Le rapport livré : ses parties disent la même chose, et c'est lui que citent les messages."""

    def test_views_add_up(self):
        for k, v in REP["views"].items():
            t, n = v["trades"], v["all"]["n"]
            self.assertTrue(all(len(t[x]) == n for x in ("t", "hours", "asset", "side", "setup", "result", "r")), k)
            self.assertAlmostEqual(sum(t["r"]) / n, v["all"]["expR"], places=2)
            self.assertAlmostEqual(sum(1 for r in t["r"] if r > 0) / n, v["all"]["win"], places=3)
            self.assertEqual(sum(v["results"].values()), n)
            for part in ("years", "byAsset", "bySide", "bySetup"):
                self.assertEqual(sum(x["n"] for x in v[part].values()), n, (k, part))
            self.assertEqual(v["costs"]["frais normaux"]["expR"], v["all"]["expR"])
            self.assertTrue(v["costs"]["sans frais"]["expR"] > v["all"]["expR"] > v["costs"]["frais doublés"]["expR"])
            self.assertEqual(len(v["control"]["all"]), v["control"]["n"])
            self.assertTrue(all(0 < h <= sw.HOLD_H for h in t["hours"]))
            self.assertTrue(all(b > a for a, b in zip(t["t"], t["t"][1:])))

    def test_limits_were_applied(self):
        for v in REP["views"].values():
            t = v["trades"]
            for i, a in enumerate(t["t"]):
                live = [j for j in range(i) if t["t"][j] + t["hours"][j] > a + 1]
                self.assertLess(len(live), sw.SAME_MAX)
                self.assertTrue(all(t["side"][j] == t["side"][i] and t["asset"][j] != t["asset"][i] for j in live))
                self.assertLessEqual(sum(1 for b in t["t"][:i + 1] if b > a - 30 * 24), sw.MONTH_MAX)
                self.assertLessEqual(sum(1 for b in t["t"][:i + 1] if b > a - 7 * 24), sw.WEEK_MAX)
        self.assertEqual((REP["rules"]["stopAtr"], REP["rules"]["tp1"], REP["rules"]["tp2"], REP["rules"]["holdH"], REP["rules"]["waveN"], REP["rules"]["waveH"], REP["rules"]["monthMax"]),
                         (sw.STOP_ATR, sw.TP1_R, sw.TP2_R, sw.HOLD_H, sw.WAVE_N, sw.WAVE_H, sw.MONTH_MAX))

    def test_the_honest_reading_is_the_one_that_is_quoted(self):
        c, s, f = REP["chance"], REP["views"]["strict"]["all"], REP["views"]["finale"]["all"]
        self.assertLess(c["win"], 100 * f["win"])                                                # la règle finale est flattée : elle n'est jamais citée dans un message
        self.assertTrue(c["lo"] <= c["win"] <= c["hi"] and c["luck"] < c["lo"])
        self.assertAlmostEqual(c["win"], 100 * s["win"], delta=4)                                # la page montre la façon d'apprendre du milieu, proche de la moyenne
        self.assertEqual((c["good"], c["ways"]), (len(tool.VARIANTS), len(tool.VARIANTS)))
        self.assertTrue(all(b <= 0 for _, b in c["late"]))
        self.assertEqual([h for h, _ in c["late"]], list(tool.LATES))
        self.assertIn(f"{c['win']} trades gagnants sur 100", REP["verdict"]["text"])
        got = (reports_mod.load([ROOT / "reports"], "ALL", "swing") or {})["chance"]
        t = {"symbol": "BTCUSDT", "side": "short", "created": T0, "signalT": T0, "entryType": "marché"}
        self.assertEqual(ideacard.odds(t, {"chance": got})["win"], c["sides"]["short"]["win"])
        # une paire qui a trop peu de trades est comparée à toutes les paires, avec le même pourcentage que partout ailleurs
        few, own = reports_mod.swing_expect([ROOT / "reports"], "PUMPUSDT"), reports_mod.swing_expect([ROOT / "reports"], "BTCUSDT")
        self.assertEqual((few["proxy"], few["winRate"], few["expR"], few["n"]), (True, c["win"] / 100, c["r"], c["n"]))
        self.assertEqual((own["proxy"], own["winRate"]), (False, REP["views"]["strict"]["byAsset"]["BTC"]["win"]))


if __name__ == "__main__":
    unittest.main()
