"""V72 : le bureau des idées. Une idée née terminal éteint part au démarrage si elle se prend encore, en ordre si le prix est déjà parti, et sinon une ligne
dit pourquoi ; aucune ne part deux fois, aucune ne se perd ; le suivi applique la règle mesurée, y compris à ce qui s'est passé terminal éteint."""
from __future__ import annotations
import json
import os
import random
import tempfile
import unittest
from pathlib import Path

from alerts import ideacard, journal
from alerts.trades import MISSED, PNG_KEEP, TradeDesk, plan_end, r_of
from config import Config
from engine import flowstrat
from engine import signals as sg
from engine import swing as sw
from tests.anciennes import Phone
from tests.idees_v72 import DAY, H, M5, T0, path, swing_idea
from tests.test_signals import BANNED

OFF = "URLError: <urlopen error timed out>"
ABBR = (" R ", "TP1", "TP2", " SL ", "MFE", "MAE", " OI ", "CVD")


class DeskCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cfg = Config(source="binance", data_dir=tmp.name, signal_direction="both")
        self.n, self.logs, self.cs, self.step, self.asked = Phone(), [], {}, M5, []
        self.draw = lambda tr, now: (b"PNG" + tr["id"].encode(), "LÉGENDE " + tr["id"], "TEXTE " + tr["id"])
        self.desk = self.make()

    def make(self):
        """Un terminal (re)démarré sur le même dossier."""
        return TradeDesk(self.cfg, self.n, log=self.logs.append, candles=self.bars, compose=lambda tr, now: self.draw(tr, now))

    def bars(self, sym, since):
        self.asked.append((sym, since))
        return [c for c in self.cs.get(sym, []) if c[0] >= since - self.step], self.step

    def price(self, points, sym="BTCUSDT", start=T0, first=100.0, **kw):
        """Donne le trajet du prix depuis la naissance de l'idée ; rend l'heure d'après la dernière bougie."""
        self.cs[sym] = path(points, start, first, **kw)
        return self.cs[sym][-1][0] + self.step

    def follow(self, sym="BTCUSDT", now=None):
        cs = self.cs[sym]
        self.desk.track(sym, cs, now or cs[-1][0] + M5)


class OfferTests(DeskCase):
    def test_idea_born_while_the_terminal_was_off_leaves_at_startup_at_the_price_of_the_moment(self):
        now = self.price([(100.9, 25 * 12)])                                     # née il y a 25 heures ; le prix est monté d'un tiers du risque contre l'idée de vente
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual((tr["status"], tr["entryType"], tr["side"], tr["created"], tr["signalT"]), ("active", "marché", "short", now, T0))
        self.assertAlmostEqual(tr["entry"], 100.9)                                # le prix du moment, pas celui de la naissance
        self.assertEqual((tr["sigPx"], tr["stop"], tr["tp1"], tr["tp2"]), (100.0, 103.0, 97.0, 94.0))      # stop et objectifs d'origine
        self.assertAlmostEqual(tr["rr1"], 3.9 / 2.1)
        self.assertEqual(plan_end(tr), T0 + 14 * DAY)                             # la fin compte depuis la naissance
        self.assertEqual(self.n.photos, [(b"PNG" + tr["id"].encode(), "LÉGENDE " + tr["id"])])
        self.assertEqual(self.desk.png(tr["id"]), b"PNG" + tr["id"].encode())
        self.assertEqual((tr["text"], tr["sent"], self.desk.pace(now)["sent"]), ("TEXTE " + tr["id"], True, 1))
        self.assertEqual(self.asked[0], ("BTCUSDT", T0))                          # le trajet est lu depuis la naissance

    def test_never_sent_twice_even_after_a_restart_or_a_lost_state_file(self):
        now = self.price([(100.2, 30)])
        x = swing_idea()
        self.assertEqual(len(self.desk.offer([x], now)), 1)
        self.assertEqual(self.desk.offer([x], now + 60_000), [])
        self.desk = self.make()
        self.assertEqual(self.desk.offer([x], now + 120_000), [])
        (self.dir / "idees.json").unlink()
        self.desk = self.make()                                                  # l'état est perdu : le journal suffit
        self.assertEqual(self.desk.offer([x], now + 180_000), [])
        self.assertEqual((len(self.n.sent), len(self.desk.trades)), (1, 1))

    def test_price_already_gone_becomes_an_order_at_the_original_price(self):
        now = self.price([(98.8, 60)])                                           # 0,4 fois le risque dans le bon sens : ne pas courir après
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual((tr["status"], tr["entryType"], tr["entry"], tr["filledAt"]), ("pending", "limite", 100.0, None))
        self.assertEqual(tr["validUntil"], T0 + sw.ORDER_H * H)
        self.assertAlmostEqual(tr["px0"], 98.8)
        self.assertEqual((tr["rr1"], tr["rr2"]), (1.0, 2.0))

    def test_too_late_ideas_make_one_recap_and_are_never_asked_again(self):
        """Stop touché, objectif 1 touché, prix presque au stop, plus de trois jours : trop tard, avec la raison exacte de chacune."""
        born = {"BTCUSDT": T0, "SOLUSDT": T0 + H, "PUMPUSDT": T0 + 2 * H}
        end = T0 + 30 * H
        n = lambda s: (end - born[s]) // M5
        self.price([(103.5, 24), (100.0, n("BTCUSDT") - 24)], "BTCUSDT")
        self.price([(96.5, 24), (100.0, n("SOLUSDT") - 24)], "SOLUSDT", born["SOLUSDT"])
        self.price([(102.2, n("PUMPUSDT"))], "PUMPUSDT", born["PUMPUSDT"])
        X = [swing_idea(s, t=t) for s, t in born.items()]
        self.assertEqual(self.desk.offer(X, end), [])
        self.assertEqual(len(self.n.sent), 1)
        msg = self.n.sent[0]
        self.assertTrue(msg.startswith("📋 3 idées nées sans toi, trop tard pour entrer"))
        self.assertIn("Vente BTC à 100,00 $, née le ", msg)
        self.assertRegex(msg, r"BTC .*stop \(103,00 \$\) touché le \w+\. \d+ \w+\.? à \d+ h")
        self.assertRegex(msg, r"SOL .*objectif 1 \(97,00 \$\) déjà touché le ")
        self.assertRegex(msg, r"PUMP .*le prix \(102,20 \$\) est presque au stop \(103,00 \$\)")
        self.assertEqual([self.desk.state_of(x["id"])["code"] for x in X], ["stop", "tp1", "contre"])
        self.assertEqual(self.desk.state_of(X[0]["id"])["state"], "missed")
        self.assertEqual(self.desk.offer(X, end + H), [])
        self.desk = self.make()
        self.assertEqual(self.desk.offer(X, end + H), [])
        self.assertEqual((len(self.n.sent), self.desk.trades), (1, []))

    def test_lateness_limits_are_those_of_the_rule(self):
        x = swing_idea()
        for hours, code in ((sw.LATE_H - 1, "ok"), (sw.LATE_H + 1, "vieux")):
            now = self.price([(100.1, hours * 12)])
            self.assertEqual(self.desk.look(x, now)["code"], code, hours)
        self.assertIn(f"{sw.LATE_H // 24} jours", MISSED["vieux"])
        self.assertIn(f"plus de {sw.LATE_H // 24} jours", ideacard.recap([(x, self.desk.look(x, now))], now))
        now = self.price([(100.1, 31 * 24 * 12)])                                # terminal éteint plus d'un mois : même plus signalée
        self.assertEqual(self.desk.offer([x], now), [])
        self.assertEqual((self.n.sent, self.desk.state_of(x["id"])["code"]), ([], "ancienne"))

    def test_nothing_is_decided_on_doubtful_prices(self):
        x = swing_idea()
        self.price([(100.2, 60)])
        now = T0 + 9 * H                                                          # dernière bougie vieille de 4 heures : bourse injoignable
        self.assertEqual(self.desk.offer([x], now), [])
        self.assertEqual((self.desk.waiting["code"], self.desk.state_of(x["id"])["state"]), ("prix", "wait"))
        self.price([(100.2, 60)], start=T0 + 4 * H)                               # les bougies ne remontent pas à la naissance : on ne sait pas si le stop a été touché
        self.assertEqual(self.desk.offer([x], T0 + 9 * H), [])
        self.assertEqual((self.n.sent, self.desk.seen), ([], {}))
        now = self.price([(100.2, 108)])
        self.assertEqual(len(self.desk.offer([x], now)), 1)                        # les prix sont là : elle part

    def test_candles_of_one_hour_are_enough_after_a_long_stop(self):
        self.step = H
        now = self.price([(100.4, 40)], step=H)
        self.assertEqual(len(self.desk.offer([swing_idea()], now)), 1)

    def test_hold_keeps_the_ideas_for_the_next_pass(self):
        now = self.price([(100.2, 12)])
        x = swing_idea()
        self.assertEqual(self.desk.offer([x], now, "les flux des ETF sont en cours de lecture"), [])
        self.assertEqual(self.desk.waiting, {"id": x["id"], "code": "sources", "why": "les flux des ETF sont en cours de lecture"})
        self.assertEqual(self.desk.state_of("autre")["state"], "next")
        self.assertEqual(len(self.desk.offer([x], now + 15_000)), 1)

    def test_oldest_first_and_numbered_over_thirty_days(self):
        a, b = swing_idea("BTCUSDT"), swing_idea("SOLUSDT", t=T0 + 4 * H)
        self.price([(100.1, 12 * 6)])
        now = self.price([(100.1, 12 * 2)], "SOLUSDT", T0 + 4 * H)
        self.assertEqual([(t["symbol"], t["n"]) for t in self.desk.offer([b, a], now)], [("BTCUSDT", 1), ("SOLUSDT", 2)])
        self.assertEqual(self.desk.pace(now), {"days": 30, "sent": 2, "cap": 5, "last": now})
        self.assertEqual(self.desk.pace(now + 31 * DAY)["sent"], 0)

    def test_an_old_opposite_position_is_said_in_the_message(self):
        from tests.anciennes import divergence, put
        put(self.desk, divergence("long", T0 - 2 * DAY), T0 - 2 * DAY)
        now = self.price([(100.1, 12)])
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual(tr["side"], "short")
        self.assertIn(ideacard.against([self.desk.trades[0]]), self.n.sent[-1])
        draw, self.draw = self.draw, lambda tr, now: (b"PNG", "LÉGENDE " + "\n".join("ligne 🎯 " * 6 for _ in range(18)), "TEXTE")
        x = swing_idea("SOLUSDT", t=T0 + 4 * H)                                     # légende déjà presque pleine : avec l'avertissement, elle doit encore tenir
        self.price([(100.0, 60)], "SOLUSDT", T0 + 4 * H)
        self.assertEqual(len(self.desk.offer([x], T0 + 4 * H + 10 * 60_000)), 1)
        cap, self.draw = self.n.photos[-1][1], draw
        self.assertTrue(cap.startswith(ideacard.against([self.desk.trades[0]])))
        self.assertTrue(900 < sg.size16(cap) <= 1024 and cap.endswith("…"), sg.size16(cap))
        self.assertEqual(self.desk.trades[0]["status"], "active")                  # l'ancienne garde ses niveaux


class DirectionTests(DeskCase):
    """Réglage « achats seulement » : une vente devient une alerte de prudence, suivie mais jamais comptée."""

    def setUp(self):
        super().setUp()
        self.cfg.signal_direction = "long"

    def test_sell_idea_becomes_a_warning_tracked_in_silence(self):
        now = self.price([(100.1, 12)])
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual((tr["mode"], tr["n"], self.desk.pace(now)["sent"], self.n.photos), ("alerte", None, 0, []))
        msg = self.n.sent[-1]
        self.assertTrue(msg.startswith("🛡 Prudence sur tes longs BTC"))
        self.assertIn("ce n'est pas une idée pour toi", msg)
        self.price([(100.1, 12), (96.5, 40)])
        self.follow()
        self.assertEqual((tr["status"], len(self.n.sent)), ("tp1", 1))              # aucun message de suivi
        row = self.desk.history(now + DAY)["trades"][0]
        self.assertEqual((row["verdict"], row["r"], self.desk.stats()["alerts"]), (True, None, {"n": 1, "right": 1, "wrong": 0}))

    def test_buys_stay_ideas_and_missed_warnings_say_nothing(self):
        now = self.price([(100.1, 12)])
        tr, = self.desk.offer([swing_idea(side=1)], now)
        self.assertNotIn("mode", tr)
        self.price([(103.5, 12), (100.0, 12)], "SOLUSDT")
        x = swing_idea("SOLUSDT")
        self.assertEqual(self.desk.offer([x], T0 + 2 * H), [])
        self.assertEqual((len(self.n.sent), self.desk.state_of(x["id"])["state"]), (1, "missed"))


class FollowTests(DeskCase):
    def sent(self, side=-1, points=((100.0, 1),), **kw):
        now = self.price(list(points))
        tr, = self.desk.offer([swing_idea(side=side, **kw)], now)
        self.n.sent.clear()
        return tr

    def test_half_at_target_one_then_the_rest_at_target_two(self):
        tr = self.sent()
        self.price([(100.0, 1), (96.9, 30)])
        self.follow()
        self.assertEqual((tr["status"], tr["result"]), ("tp1", None))
        msg = self.n.sent[-1]
        self.assertTrue(msg.startswith("🎯 Objectif 1 touché · VENTE BTC (97,00 $, +3,0 %)"))
        self.assertIn("ferme la moitié et mets le stop à ton entrée (100,00 $)", msg)
        self.assertIn("Le reste vise 94,00 $", msg)
        self.price([(100.0, 1), (96.9, 30), (93.9, 30)])
        self.follow()
        self.assertEqual((tr["status"], tr["result"], r_of(tr)), ("closed", "tp2", 1.5))
        self.assertIn("Idée terminée : +1,50 fois le risque, soit +4,5 % sur le prix.", self.n.sent[-1])
        self.assertEqual(len(self.n.sent), 2)

    def test_back_to_the_entry_after_target_one_and_stop(self):
        tr = self.sent()
        self.price([(100.0, 1), (96.9, 30), (100.1, 30)])
        self.follow()
        self.assertEqual((tr["result"], r_of(tr)), ("tp1_be", 0.5))
        self.assertIn("Le reste sort à ton entrée, sans perte", self.n.sent[-1])
        self.assertEqual(len(self.n.sent), 1)                                      # les deux étapes retrouvées ensemble : un seul message
        self.assertIn("• Objectif 1 touché le ", self.n.sent[-1])
        self.desk.trades.clear()
        self.desk.seen.clear()
        tr = self.sent(side=1)
        self.price([(100.0, 1), (96.9, 30)])
        self.follow()
        self.assertEqual((tr["result"], r_of(tr)), ("stop", -1.0))
        self.assertIn("🛑 Stop touché · ACHAT BTC (97,00 $, −3,0 %)", self.n.sent[-1])

    def test_one_huge_candle_counts_like_in_the_measure(self):
        """Krach : une seule bougie de 5 minutes va de l'entrée à l'objectif. Elle est relue à chaque passage : son ordre intérieur est inconnu, donc le
        retour à l'entrée ne compte qu'à partir de la suivante, et l'objectif ne compte pas dans la bougie de l'entrée. Comme dans la mesure."""
        calm = lambda k, p: (T0 + k * M5, p + 0.05, p - 0.05, p)
        for name, big, after, result in (("objectif 1 puis 2", (T0 + 3 * M5, 100.4, 96.8, 97.0), [(95.5, 20), (93.8, 20)], "tp2"),
                                         ("objectif 1 puis retour", (T0 + 3 * M5, 100.4, 96.8, 97.0), [(98.0, 20), (100.2, 20)], "tp1_be")):
            with self.subTest(name):
                self.desk.trades.clear()
                self.desk.seen.clear()
                tr = self.sent()
                cs = [calm(k, 100.0) for k in range(1, 3)] + [big] + path(after, T0 + 4 * M5, 97.0)
                for k in range(1, len(cs) + 1):
                    for _ in range(2):                                             # deux passages sur la bougie en cours
                        self.desk.track("BTCUSDT", cs[max(0, k - 3):k], cs[k - 1][0] + M5 // 2)
                self.assertEqual(tr["result"], result)
                self.assertEqual(tr["tp1At"], T0 + 3 * M5)
        self.desk.trades.clear()
        self.desk.seen.clear()
        tr = self.sent(points=((98.8, 60),))                                       # ordre à 100 : exécuté dans une bougie qui touche aussi l'objectif 1
        t = tr["created"] - tr["created"] % M5 + M5
        cs = [(t, 100.1, 96.8, 98.0), (t + M5, 98.1, 97.9, 98.0)]
        for k in (1, 1, 2):
            self.desk.track("BTCUSDT", cs[:k], cs[k - 1][0] + M5 // 2)
        self.assertEqual((tr["status"], tr["filledAt"], tr.get("tp1At")), ("active", t, None))

    def test_everything_closes_after_fourteen_days(self):
        tr = self.sent()
        self.price([(100.0, 1), (98.5, 14 * 288 + 20)])
        self.follow()
        self.assertEqual((tr["result"], tr["endAt"]), ("timeout", T0 + 14 * DAY))
        self.assertAlmostEqual(r_of(tr), 0.5, delta=0.01)
        self.assertIn("⌛ Fin des 14 jours", self.n.sent[-1])
        self.assertIn("ferme au prix du marché, vers 98,5", self.n.sent[-1])
        self.assertEqual(journal.outcome(tr), "win")

    def test_what_happened_while_off_is_found_and_dated(self):
        tr = self.sent()
        cs = path([(100.0, 1), (96.9, 30), (93.9, 60), (99.0, 400)])               # objectifs touchés, puis le prix est revenu, terminal éteint
        self.desk = self.make()
        tr = self.desk.trades[0]
        self.desk.track("BTCUSDT", cs, cs[-1][0] + M5)
        self.assertEqual((tr["result"], r_of(tr)), ("tp2", 1.5))
        msg = self.n.sent[-1]
        self.assertEqual(len(self.n.sent), 1)
        self.assertRegex(msg, r"C'était le \w+\. \d+ \w+\.? à \d+ h( \d\d)?, terminal éteint\.")
        self.assertIn("(prix actuel : 99,00 $)", msg)
        self.assertLess(tr["endAt"], tr["closedAt"] - 24 * H)

    def test_order_filled_missed_or_expired(self):
        for points, status, result, word in (([(98.8, 60), (100.05, 40)], "active", None, "✅ Ordre exécuté · VENTE BTC à 100,00 $"),
                                             ([(98.8, 60), (96.9, 40)], "closed", "missed", "L'objectif 1 (97,00 $) a été touché sans revenir à ton ordre (100,00 $). Retire-le"),
                                             ([(98.8, 60), (98.7, 8 * 288)], "closed", "expired", "Le prix n'est pas revenu à ton ordre (100,00 $) en 7 jours. Retire-le.")):
            self.desk.trades.clear()
            self.desk.seen.clear()
            tr = self.sent(points=((98.8, 60),))
            self.price(points)
            self.follow()
            self.assertEqual((tr["status"], tr["result"]), (status, result))
            self.assertIn(word, self.n.sent[-1])
            self.assertEqual(len(self.n.sent), 1)
        self.assertEqual((tr["endAt"], self.desk.stats()["executed"]), (T0 + sw.ORDER_H * H, 0))

    def test_missing_candles_are_waited_for_then_never_invented(self):
        tr = self.sent()
        late = path([(100.0, 24)], T0 + 20 * DAY)
        self.desk.track("BTCUSDT", late, late[-1][0] + M5)
        self.assertEqual(tr["status"], "active")                                   # elles peuvent encore arriver
        late = path([(100.0, 24)], T0 + 75 * DAY)
        self.desk.track("BTCUSDT", late, late[-1][0] + M5)
        self.assertEqual((tr["result"], r_of(tr)), ("nodata", None))
        self.assertIn("Ce trade ne compte pas.", self.n.sent[-1])

    def test_half_sold_first_whatever_its_reward(self):
        t = {"kind": "swing", "side": "long", "entry": 100.0, "stop": 90.0, "rr1": 1.2, "rr2": 2.0, "result": "timeout", "exitPx": 106.0, "tp1At": 1}
        self.assertAlmostEqual(r_of(t), 0.5 * 1.2 + 0.5 * 0.6)                                       # moitié à 1,2 fois le risque, l'autre au prix de fin (0,6 fois)
        self.assertAlmostEqual(r_of({**t, "tp1At": None}), 0.6)
        self.assertAlmostEqual(r_of({**t, "result": "tp1_be"}), 0.6)
        self.assertAlmostEqual(r_of({**t, "result": "tp2"}), 0.5 * 1.2 + 0.5 * 2.0)

    def test_journal_gives_the_same_result_as_the_measure(self):
        """La preuve : sur des trajets au hasard, terminal allumé ou éteint, le journal donne le résultat de la fonction de la mesure (engine/swing.play)."""
        how = {"stop": "stop", "tp1": "tp1_be", "tp2": "tp2", "temps": "timeout", "tp1temps": "timeout"}
        seen = set()
        for seed in range(60):
            rnd, side = random.Random(seed), 1 if seed % 2 else -1
            vol, p, cs = rnd.choice((0.035, 0.07, 0.15)), 100.0, []
            for k in range(14 * 288 + 6):
                c = p + rnd.gauss(0, vol)
                cs.append((T0 + k * M5, max(p, c) + abs(rnd.gauss(0, vol / 2)), min(p, c) - abs(rnd.gauss(0, vol / 2)), c))
                p = c
            self.desk.trades.clear()
            self.desk.seen.clear()
            self.cs["BTCUSDT"] = [(T0 - M5, 100.0, 100.0, 100.0)]
            x = swing_idea(side=side)
            tr, = self.desk.offer([x], T0)
            jump = 1 if seed < 3 else rnd.choice((30, 200, 900, 5000))
            for k in range(0, len(cs), jump):                                      # la bougie en cours est relue à chaque passage
                self.desk.track("BTCUSDT", cs[max(0, k - 2):k + jump], cs[min(len(cs), k + jump) - 1][0] + M5)
            m = sw.play(cs, side, 100.0, x["stop"], x["tp1"], x["tp2"], x["until"], M5)
            self.assertEqual(tr["result"], how[m["how"]], seed)
            self.assertAlmostEqual(r_of(tr), m["r"], places=6, msg=str(seed))
            self.assertEqual(tr["endAt"], m["end"], seed)
            seen.add(m["how"])
        self.assertEqual(seen, set(how))


class TelegramOffTests(DeskCase):
    def test_idea_counts_once_received_and_is_retried_at_the_price_of_the_moment(self):
        x = swing_idea()
        self.price([(100.0, 400)])
        self.n.down = OFF
        t, tries = T0 + 10 * M5, []
        cut = lambda now: self.cs.update(BTCUSDT=[c for c in path([(100.0, 400)]) if c[0] < now])
        cut(t)
        self.assertEqual(self.desk.run_cycle([x], {}, t), [])
        self.assertEqual((self.desk.trades, self.desk.pace(t)["sent"], self.n.tries), ([], 0, 1))
        self.assertIn("Telegram n'a pas pris le message", self.desk.waiting["why"])
        self.assertEqual((self.desk.state_of(x["id"])["state"], self.desk.state_of(x["id"])["code"]), ("wait", "telegram"))
        for k in range(1, 240):                                                    # une heure, un passage toutes les 15 secondes
            n0 = self.n.tries
            cut(t + k * 15_000)
            self.desk.run_cycle([x], {}, t + k * 15_000)
            if self.n.tries > n0:
                tries.append(k * 15)
        gaps = [b - a for a, b in zip([0] + tries, tries)]
        self.assertEqual((gaps, gaps[0], gaps[-1]), (sorted(gaps), 15, 600))       # pauses de plus en plus longues, 10 minutes au plus
        self.n.down = None
        now = self.price([(100.0, 12), (100.6, 24)])
        tr, = self.desk.run_cycle([x], {}, now)
        self.assertAlmostEqual(tr["entry"], 100.6)
        self.assertEqual((tr["sent"], len(self.n.photos), self.desk.pace(now)["sent"]), (True, 1, 1))
        self.desk.run_cycle([x], {}, now + 60_000)
        self.assertEqual(len(self.n.photos), 1)
        self.assertEqual(len([l for l in self.logs if l["kind"] == "trade" and not l["sent"]]), 1)

    def test_idea_gone_bad_during_the_outage_is_said_too_late(self):
        x = swing_idea()
        self.n.down, now = OFF, self.price([(100.0, 3)])
        self.desk.run_cycle([x], {}, now)
        self.n.down, now = None, self.price([(103.2, 12), (100.0, 12)])
        self.assertEqual(self.desk.run_cycle([x], {}, now), [])
        self.assertEqual((self.desk.trades, len(self.n.sent), self.desk.state_of(x["id"])["code"]), ([], 1, "stop"))
        self.assertIn("trop tard pour entrer", self.n.sent[0])
        y = swing_idea("SOLUSDT")                                                  # la panne dure encore : le récapitulatif attend sur le disque
        self.n.down, now = OFF, self.price([(96.0, 12), (100.0, 12)], "SOLUSDT")
        self.desk.run_cycle([y], {}, now)
        self.assertEqual((len(self.n.sent), len(self.desk.outbox), self.desk.state_of(y["id"])["state"]), (1, 1, "missed"))
        self.n.down, self.desk = None, self.make()
        self.assertEqual((self.desk.run_cycle([y], {}, now + H), len(self.n.sent)), ([], 2))
        self.assertIn("objectif 1 (97,00 $) déjà touché", self.n.sent[1])

    def test_follow_up_waits_with_its_time_and_leaves_in_order(self):
        now = self.price([(100.0, 1)])
        self.desk.offer([swing_idea()], now)
        self.n.down = OFF
        self.price([(100.0, 1), (96.9, 30)])
        self.follow()
        self.price([(100.0, 1), (96.9, 30), (93.9, 30)])
        self.follow()
        self.assertEqual(len(self.desk.outbox), 2)
        self.desk = self.make()                                                    # terminal relancé : les messages sont toujours là
        self.n.down, self.n.sent = None, []
        self.assertEqual(self.desk.flush(now + 9 * H), 2)
        self.assertTrue(self.n.sent[0].startswith("⏰ Message en retard de "))
        self.assertIn("Objectif 1 touché", self.n.sent[0])
        self.assertIn("Objectif 2 touché", self.n.sent[1])
        self.assertEqual((self.desk.outbox, self.desk.flush(now + 9 * H)), ([], 0))

    def test_new_idea_waits_behind_older_messages(self):
        now = self.price([(100.0, 1)])
        self.desk.offer([swing_idea()], now)
        self.n.down = OFF
        self.price([(100.0, 1), (96.9, 30)])
        self.follow()
        y = swing_idea("SOLUSDT", t=T0 + 4 * H)
        now = self.price([(100.1, 3)], "SOLUSDT", T0 + 4 * H)
        self.assertEqual(self.desk.offer([y], now), [])
        self.assertEqual(self.desk.waiting["code"], "telegram")
        self.n.down = None
        self.price([(100.1, 24)], "SOLUSDT", T0 + 4 * H)
        self.assertEqual(len(self.desk.run_cycle([y], {}, T0 + 6 * H)), 1)
        self.assertIn("Objectif 1 touché", self.n.sent[-2])                         # l'ancien message d'abord

    def wait(self, n, **kw):
        """n messages de suivi en attente, nés à T0, T0 + 1 min…"""
        self.desk.outbox = [{"t": T0 + k * 60_000, "id": f"BTCUSDT-{T0}", "symbol": "BTCUSDT", "kind": "trade-suivi", "parts": [f"message {k}"], "begun": False, **kw} for k in range(n)]
        self.desk._save_out()

    def test_a_new_message_never_overtakes_the_ones_that_wait(self):
        """La pause est finie mais les anciens messages n'ont pas encore été renvoyés : le nouveau prend la file, sinon « Stop touché » arriverait avant « Objectif 1 »."""
        self.wait(2)
        self.assertFalse(self.desk._send({"id": "x", "symbol": "SOLUSDT", "entry": 1}, "le dernier", "trade-suivi", T0 + H))
        self.assertEqual((self.n.sent, len(self.desk.outbox)), ([], 3))
        self.assertEqual(self.desk.flush(T0 + H), 3)
        self.assertEqual([s.split("\n")[-1] for s in self.n.sent], ["message 0", "message 1", "le dernier"])

    def test_telegram_asks_to_wait(self):
        self.wait(1)
        self.n.down = "HTTP 429 Too Many Requests: retry after 90"
        self.assertEqual((self.desk.flush(T0 + H), self.n.tries), (0, 1))
        self.assertEqual(self.desk._down["next"], T0 + H + 91_000)                  # la durée demandée, et une seconde de plus : pas la pause habituelle de 15 secondes
        self.n.down = None
        self.assertEqual((self.desk.flush(T0 + H + 90_000), self.desk.flush(T0 + H + 91_000), self.n.tries), (0, 1, 2))

    def test_a_long_message_cut_in_the_middle_goes_on_where_it_stopped(self):
        words = [f"ligne {k:03d} " + "x" * 60 for k in range(130)]
        self.n.down, self.n.limit = OFF, 1                                          # le premier morceau passe, puis plus rien
        self.assertFalse(self.desk._send({"id": "x", "symbol": "SOLUSDT", "entry": 1}, "\n".join(words), "trade-suivi", T0))
        self.assertEqual((len(self.n.sent), len(self.desk.outbox), self.desk.outbox[0]["begun"]), (1, 1, True))
        left = list(self.desk.outbox[0]["parts"])
        self.assertGreater(len(left), 1)
        self.n.limit = 1                                                            # au nouvel essai, un seul morceau de plus
        self.assertEqual(self.desk.flush(T0 + H), 0)
        self.assertEqual(self.desk.outbox[0]["parts"], left[1:])
        self.desk = self.make()
        self.n.down = self.n.limit = None
        self.assertEqual(self.desk.flush(T0 + 2 * H), 1)
        self.assertEqual([x for x in "\n".join(self.n.sent).split("\n") if not x.startswith("(suite ")], words)                 # tout est arrivé, une seule fois, dans l'ordre, sans mention de retard au milieu
        whole = {"id": "x", "symbol": "SOLUSDT", "entry": 1}
        self.n.down, self.n.sent = OFF, []
        self.desk._send(whole, "\n".join(words), "trade-suivi", T0 + 3 * H)          # rien n'est parti : le début porte la mention du retard, pas la suite
        self.assertEqual((self.desk.outbox[0]["begun"], self.desk.flush(T0 + 4 * H)), (False, 0))
        self.assertFalse(self.desk.outbox[0]["begun"])
        self.n.down = None
        self.assertEqual(self.desk.flush(T0 + 5 * H), 1)
        self.assertEqual([s.startswith("⏰ Message en retard de 2 heures") for s in self.n.sent], [True] + [False] * (len(self.n.sent) - 1))

    def test_late_from_two_minutes(self):
        for ms, late in ((0, False), (119_000, False), (120_000, True)):
            self.wait(1)
            self.desk.flush(T0 + ms)
            self.assertEqual(self.n.sent[-1].startswith("⏰"), late, ms)

    def test_one_message_that_cannot_leave_does_not_block_the_others(self):
        """Contenu refusé cinq fois par Telegram, ou message vieux de plus de sept jours : il est laissé, les suivants partent. Un mauvais réglage (« chat not found »),
        lui, n'est pas la faute du message : rien n'est perdu, même après cent essais."""
        send, t = self.n.send, T0
        for why, tries in (("HTTP 400 Bad Request: message is too long", 5), ("HTTP 400 Bad Request: chat not found", 100), (OFF, 100)):
            self.wait(2)
            self.n.sent, tried = [], []
            self.n.send = lambda x: (tried.append(x), (False, why) if "message 0" in x or "chat" in why or why == OFF else send(x))[1]
            for k in range(100):
                t += 11 * 60_000 if why.startswith("HTTP 400 Bad Request: message") else 60_000
                self.desk._down = None
                self.desk.flush(t)
            left = [m["parts"] for m in self.desk.outbox]
            if tries == 5:
                self.assertEqual((sum("message 0" in x for x in tried), left, len(self.n.sent)), (5, [], 1))
                self.assertIn("message 1", self.n.sent[0])
            else:
                self.assertEqual((len(tried), left), (100, [["message 0"], ["message 1"]]))
            t = T0
        self.n.send = send
        self.n.sent = []
        self.wait(3)
        self.assertEqual(self.desk.flush(T0 + 7 * DAY + 60_000), 2)                 # le premier a plus de sept jours, le deuxième sept jours pile
        self.assertEqual(([s.split("\n")[-1] for s in self.n.sent], self.desk.outbox), (["message 1", "message 2"], []))
        self.assertEqual(self.make().outbox, [])                                   # et le fichier le sait

    def test_an_idea_that_waited_counts_as_received_once_it_left(self):
        now = self.price([(100.0, 2)])
        a, = self.desk.offer([swing_idea()], now)
        b, = self.desk.offer([swing_idea("SOLUSDT", t=T0)], self.price([(100.0, 2)], "SOLUSDT"))
        a["sent"] = b["sent"] = False                                              # journal d'avant : deux idées pas encore reçues
        self.desk.outbox = [{"t": now, "id": a["id"], "symbol": "BTCUSDT", "kind": k, "parts": ["m"], "begun": False} for k in ("trade-suivi", "trade")]
        self.n.down, self.n.limit = OFF, 1
        self.assertEqual((self.desk.flush(now), a["sent"]), (1, False))             # un message de suivi ne dit pas que l'idée est arrivée
        self.n.down = None
        self.assertEqual((self.desk.flush(now + H), a["sent"], b["sent"]), (1, True, False))
        self.assertEqual([t["sent"] for t in self.make().trades], [True, False])

    def test_the_words_when_the_picture_is_lost(self):
        now = self.price([(100.0, 2)])
        self.desk.offer([swing_idea(), swing_idea("SOLUSDT")], now)
        self.price([(100.0, 2)], "SOLUSDT")
        self.desk.offer([swing_idea("SOLUSDT")], now)
        names = [t["id"] for t in self.desk.trades]
        self.assertEqual([self.desk.png(n) for n in names], [b"PNG" + n.encode() for n in names])                 # chaque idée garde son image, pas seulement la première
        part = {"photo": names[0], "caption": "C", "text": "T"}
        (self.desk.png_dir / f"{names[0]}.png").unlink()
        self.n.sent.clear()
        self.assertEqual((self.desk._one(part)[0], self.n.sent), (True, ["T"]))     # image effacée du disque : le texte complet
        self.desk.notifier = type("Vieux", (), {"send": staticmethod(self.n.send)})()
        self.assertEqual((self.desk._one({**part, "photo": names[1]})[0], self.n.sent), (True, ["T", "T"]))        # messagerie qui ne prend pas les images
        self.desk.notifier, self.n.down = self.n, OFF
        self.assertEqual(self.desk._one(part), (False, OFF))                        # et si le texte ne part pas non plus, on le sait

    def test_only_the_last_pictures_are_kept_and_nothing_else_is_read(self):
        for k in range(PNG_KEEP + 3):
            self.desk._photo(f"BTCUSDT-{T0 + k}", bytes([k]), "C", "T")
            os.utime(self.desk.png_dir / f"BTCUSDT-{T0 + k}.png", (k, k))
        self.assertEqual([k for k in range(PNG_KEEP + 3) if self.desk.png(f"BTCUSDT-{T0 + k}") is None], [0, 1, 2])
        (self.dir / "secret.png").write_bytes(b"autre chose")
        self.assertIsNone(self.desk.png("../secret"))                              # un fichier qui existe, hors du dossier des images

    def test_image_refused_by_telegram_leaves_the_full_text(self):
        self.n.send_photo = lambda png, caption: (False, "HTTP 400 Bad Request: IMAGE_PROCESS_FAILED")
        now = self.price([(100.0, 2)])
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual((tr["sent"], self.n.sent), (True, ["TEXTE " + tr["id"]]))

    def test_image_that_cannot_be_drawn_never_blocks_the_idea(self):
        def boom(tr, now):
            raise ValueError("dessin")
        self.draw = boom
        now = self.price([(100.0, 2)])
        tr, = self.desk.offer([swing_idea()], now)
        self.assertEqual((tr["sent"], self.n.photos), (True, []))
        self.assertIn("🛑 Stop : 103,00 $ (−3,0 %)", self.n.sent[-1])
        self.assertTrue(any("dessin" in l["text"] for l in self.logs if l["kind"] == "erreur"))

    def test_waiting_image_survives_a_restart(self):
        """Envoi à moitié fait : le texte de prudence d'abord, l'image attend sur le disque, puis part une seule fois."""
        now = self.price([(100.0, 2)])
        tr, = self.desk.offer([swing_idea()], now)
        self.desk.outbox.append({"t": now, "id": tr["id"], "symbol": "BTCUSDT", "kind": "trade", "parts": [{"photo": tr["id"], "caption": "C", "text": "T"}], "begun": False})
        self.desk._save_out()
        self.desk = self.make()
        self.n.photos.clear()
        self.assertEqual(self.desk.flush(now + H), 1)
        self.assertEqual(self.n.photos[0][0], b"PNG" + tr["id"].encode())
        self.assertIn("⏰ Message en retard de 1 heure", self.n.photos[0][1])
        self.assertIsNone(self.desk.png("../../etc/passwd"))


class RecordTests(DeskCase):
    def test_every_result_in_risk_units(self):
        """Toutes les fins possibles, d'hier et d'aujourd'hui, en multiples du risque."""
        t = {"kind": "swing", "side": "long", "entry": 100.0, "stop": 97.0, "rr1": 1.0, "rr2": 2.0, "exitPx": 104.5, "until": T0 + 5}
        for result, extra, r in (("stop", {}, -1.0), ("tp2", {}, 1.5), ("tp1_be", {}, 0.5), ("timeout", {}, 1.5), ("timeout", {"tp1At": T0}, 0.5 + 0.75), ("timeout", {"exitPx": None}, None),
                                 ("timeout", {"side": "short", "entry": 100.0, "stop": 103.0, "exitPx": 104.5}, -1.5), ("tp", {"kind": "divergence", "rr1": 3.0}, 3.0),
                                 ("timeout", {"kind": "divergence", "tp1At": T0}, 1.5), ("tp2", {"rr2": None}, 1.0), ("switch", {"rSwitch": -0.4}, -0.4), ("switch", {}, 0.0),
                                 ("expired", {}, 0.0), ("missed", {}, 0.0), ("switch_cancel", {}, 0.0), ("expired_active", {}, None), ("late", {}, None), ("nodata", {}, None),
                                 (None, {"status": "active"}, None), (None, {"status": "tp1"}, None)):
            got = r_of({**t, "result": result, **extra})
            self.assertEqual(got is None, r is None, (result, extra))
            if r is not None:
                self.assertAlmostEqual(got, r, msg=(result, extra))
        # la fin prévue : celle de l'idée ; la durée mesurée pour les versions 68 à 71 ; aucune pour les plus anciennes
        old = {"kind": "divergence", "tf": "4h", "signalT": T0, "created": T0 + 1}
        self.assertEqual((plan_end(t), plan_end({**old, "until": 7}), plan_end(old), plan_end({**old, "kind": "rebond"})), (T0 + 5, 7, T0 + flowstrat.HOLD["4h"] * H, None))

    def test_memory_of_the_ideas_already_treated(self):
        """400 idées au plus : au-delà, les 300 dernières restent. Une idée récente ne repart jamais, dans quelque ordre qu'elles aient été vues."""
        order = list(range(401))
        random.Random(3).shuffle(order)
        for k in order[:400]:
            self.desk._mark({"id": f"i{k}"}, "envoyee", T0 + k)
        self.assertEqual(len(self.desk.seen), 400)
        self.desk._mark({"id": f"i{order[400]}"}, "envoyee", T0 + order[400])
        self.assertEqual(sorted(self.desk.seen, key=lambda i: int(i[1:])), [f"i{k}" for k in range(101, 401)])
        self.assertEqual(self.make().seen, self.desk.seen)


class JournalTests(DeskCase):
    def test_history_story_and_public_rows(self):
        now = self.price([(100.6, 24)])
        tr, = self.desk.offer([swing_idea()], now)
        self.price([(100.6, 24), (96.9, 40), (93.9, 40)])
        self.follow()
        h = self.desk.history(now + 2 * DAY, lev=10)
        json.dumps(h)
        row = h["trades"][0]
        self.assertEqual((row["solo"], row["image"], row["outcome"], row["until"]), (False, True, "win", T0 + 14 * DAY))
        self.assertAlmostEqual(row["r"], 0.5 * tr["rr1"] + 0.5 * tr["rr2"])
        txt = " ".join(x if isinstance(x, str) else x["text"] for v in row["story"].values() for x in v)
        for bad in ABBR:
            self.assertNotIn(bad, txt + " ")
        self.assertIsNone(BANNED.search(txt), BANNED.search(txt))
        self.assertIn("moitié", txt)
        pub = self.desk.public(now)
        json.dumps(pub)
        self.assertEqual(set(pub), {"pace", "waiting", "stats", "bias", "outbox", "trades"})
        for k in ("created", "endAt", "tp1At", "closedAt", "status", "n", "sent", "tp2", "until", "setup", "pts", "max"):
            self.assertIn(k, pub["trades"][0])

    def test_empty_folder_and_unreadable_files(self):
        for name in ("trades.json", "outbox.json", "idees.json"):
            (self.dir / name).write_text("{abîmé", encoding="utf-8")
        d = self.make()
        self.assertEqual((d.trades, d.outbox, d.seen), ([], [], {}))
        now = self.price([(100.0, 2)])
        self.assertEqual(len(d.offer([swing_idea()], now)), 1)

    def test_simulated_data_uses_its_own_folder(self):
        cfg = Config(source="simulated", data_dir=str(self.dir))
        d = TradeDesk(cfg, Phone(), candles=self.bars)
        now = self.price([(100.0, 2)])
        d.offer([swing_idea()], now)
        self.assertTrue((self.dir / "simulated" / "trades.json").exists())
        self.assertEqual(self.make().trades, [])


if __name__ == "__main__":
    unittest.main()
