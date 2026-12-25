"""V72 : ce que Telegram montre (alerts/ideacard.py) et le pilote qui décide quand (alerts/ideas.py). Chaque chiffre du message vient de la fiche ou du
contexte ; une source absente n'est jamais remplacée ; un seul mot de démarrage ; un bilan macro manqué part une fois, à la réouverture."""
from __future__ import annotations
import json
import random
import struct
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import server
from alerts import ideacard as card
from alerts import ideas as pilot
from alerts.trades import TradeDesk
from config import Config
from engine import signals as sg
from engine import swing as sw
from service import Service
from tests.anciennes import Phone
from tests.idees_v72 import DAY, H, M5, T0, coin, path, serie, swing_idea
from tests.test_v72_regle import Hand

TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}   # Python 3.9 (Mac) : option absente
CHANCE = {"win": 59, "r": 0.18, "n": 139, "years": "2023-2026", "sides": {"short": {"win": 56, "r": 0.09, "n": 102}, "long": {"win": 68, "r": 0.42, "n": 37}},
          "late": [[4, 0], [8, -2], [12, -3], [24, -6], [48, -8], [72, -8]]}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.n, self.cs = tmp.name, Phone(), []

    def rec(self, hours=0.1, price=100.0, **kw):
        """La fiche d'une idée partie `hours` heures après sa naissance, le prix étant à `price`."""
        self.made = getattr(self, "made", 0) + 1                                                     # un dossier par fiche : le bureau n'envoie jamais deux fois la même idée
        desk = TradeDesk(Config(source="binance", data_dir=f"{self.dir}/{self.made}", signal_direction="both"), self.n, candles=lambda s, a: (self.cs, M5))
        self.cs = path([(price, max(2, int(hours * 12)))])
        tr, = desk.offer([swing_idea(**kw)], T0 + int(hours * H) + 1000)
        return tr


class TextTests(Case):
    def test_small_formats(self):
        self.assertEqual([card.ago(x) for x in (60_000, 40 * 60_000, 5 * H, 47 * H, 2 * DAY, 3 * DAY)], ["1 min", "40 min", "5 h", "47 h", "2 jours", "3 jours"])
        born = lambda late: card.text(self.rec(), {}, T0 + late).splitlines()[1]
        self.assertEqual([", il y a" in born(m * 60_000) for m in (30, 31)], [False, True])                    # à l'heure, ou presque : le message ne parle pas de retard
        self.assertEqual([card.usd(x) for x in (412e6, -1.3e9, 9.96e8)], ["+412 M$", "−1,3 Md$", "+1,0 Md$"])
        self.assertEqual((card.when(T0), card.when(T0 + 5 * 60_000), card.when(T0, False)), ("lun. 21 sept. à 14 h", "lun. 21 sept. à 14 h 05", "lun. 21 sept."))
        self.assertAlmostEqual(card.accounts(3.0), 75.0)

    def test_plan_of_a_sell_and_of_a_buy(self):
        t = card.text(self.rec(), {}, T0 + 60_000)
        self.assertTrue(t.startswith("🔴 VENTE BTC · acheteurs piégés\nNée le lun. 21 sept. à 14 h · 5 faits sur 7\n"))
        for x in ("➡️ Entrée : maintenant, vers 100,00 $", "🛑 Stop : 103,00 $ (−3,0 %)", "🎯 Objectif 1 : 97,00 $ (+3,0 %) → ferme la moitié, stop à l'entrée",
                  "🏁 Objectif 2 : 94,00 $ (+6,0 %) → ferme le reste", "⏳ Sinon, sors au prix du marché le lun. 5 oct. à 14 h", "La vague : AVAX, LINK, ADA, XRP, BTC."):
            self.assertIn(x, t)
        t = card.text(self.rec(side=1, sym="SOLUSDT"), {}, T0 + 60_000)
        self.assertTrue(t.startswith("🟢 ACHAT SOL · cassure portée\n"))
        self.assertIn("🛑 Stop : 97,00 $ (−3,0 %)", t)
        self.assertIn("🎯 Objectif 1 : 103,00 $ (+3,0 %)", t)

    def test_born_earlier_and_order_at_the_original_price(self):
        t = card.text(self.rec(30, 100.2), {}, T0 + 30 * H)
        self.assertIn("Née le lun. 21 sept. à 14 h, il y a 30 h", t)
        self.assertIn("➡️ Entrée : maintenant, vers 100,20 $", t)
        t = card.text(self.rec(30, 98.5), {}, T0 + 30 * H)
        self.assertIn("➡️ Ordre à poser : vente limite à 100,00 $", t)
        self.assertIn("Le prix est déjà à 98,50 $ : ne cours pas après. Ordre valable jusqu'au lun. 28 sept. à 14 h ; retire-le si 97,00 $ est touché avant.", t)

    def test_facts_say_what_is_true_even_when_missing(self):
        r = self.rec()
        r["facts"] = {"crowd": True, "fund": False, "btc30": True, "btcW": None, "spx": False, "vwQ": True, "dvol": True}
        r["m"].update(crowd=3.0, fund=4.0, spx5=1.4)
        F = {what: (ok, fam, v) for ok, fam, what, v in card.facts(r)}
        self.assertEqual(F["La foule est à l'achat"], (True, "Quant", "75 % des comptes"))
        self.assertEqual(F["Les acheteurs paient peu pour tenir"], (False, "Quant", "+4 % par an"))
        self.assertEqual(F["La bourse américaine monte"], (False, "Macro", "+1,4 % en 5 séances"))
        self.assertEqual(F["Bitcoin sous sa VWAP de la semaine"][0], None)
        self.assertEqual(F["Prix sous la VWAP du trimestre"][2], "−2,4 %")
        self.assertEqual(F["Les options sont encore calmes"][2], "plus calmes que 69 % de l'année")
        del r["m"]["bpW"]
        self.assertIn("▫️ Bitcoin sous sa VWAP de la semaine (pas lu)", card.text(r, {}, T0))
        b = self.rec(side=1)
        self.assertEqual([f[1] for f in card.facts(b)], ["VWAP", "VWAP", "Tendance", "VWAP", "Quant", "Quant", "Quant", "Macro"])

    def test_why(self):
        own = card.reason(self.rec())
        self.assertEqual(own, "BTC vient de casser son creux (101,00 $) pendant que de nouvelles positions s'ouvraient (+3,1 %) : ces acheteurs sont piégés. En fermant, ils vendent, "
                              "et le prix descend encore.")
        self.assertTrue(card.reason(self.rec(ev=None)).startswith("5 cryptos sur 31 ont cassé leur creux en 3 jours"))
        b = self.rec(side=1)
        b["facts"]["oi7"] = True
        self.assertTrue(card.reason(b).endswith("avec des acheteurs pressés : le marché entier pousse dans le même sens, sans excès de levier."))

    def test_measured_odds_follow_the_side_and_the_delay(self):
        c = {"chance": CHANCE}
        self.assertEqual(card.chance(self.rec(), c), "Sur 100 ventes comme celle-ci, 56 ont gagné (2023-2026, sans tricher sur le passé).")
        self.assertEqual(card.chance(self.rec(side=1), c), "Sur 100 achats comme celui-ci, 68 ont gagné (2023-2026, sans tricher sur le passé).")
        self.assertEqual(card.chance(self.rec(25), c), "Sur 100 ventes comme celle-ci, 56 ont gagné (2023-2026, sans tricher sur le passé) ; prise 25 h après, compte plutôt 50.")
        self.assertNotIn("compte plutôt", card.chance(self.rec(30, 98.5), c))                       # ordre au prix d'origine : ce n'est pas une entrée en retard
        cut = lambda h: card.odds({"entryType": "marché", "side": "short", "created": T0 + h * H, "signalT": T0}, c)["cut"]
        self.assertEqual([cut(h) for h in (0, 4, 8, 11, 12, 23, 24, 48, 100)], [0, 0, 2, 2, 3, 3, 6, 8, 8])
        self.assertEqual(card.chance(self.rec(), {}), "")                                            # pas de mesure livrée : rien d'inventé

    def test_size_keeps_the_liquidation_far(self):
        r = self.rec()
        self.assertEqual(card.size_line(r), "Levier 15 au plus. Pour risquer 1 % de ton capital : position de 33 % du capital.")
        r["stop"] = 140.0
        self.assertTrue(card.size_line(r).startswith("Levier 1 au plus."))

    def test_caption_fits_the_picture(self):
        ctx = {"chance": CHANCE, "etf": {"name": "Bitcoin", "sum": -412e6, "days": [(0, 0)] * 5}, "opt": {"tp1": 0.47, "stop": 0.32},
               "events": [{"t": T0 + DAY, "name": "Emploi américain (NFP) avec un nom vraiment très long " * 4}, {"t": T0 + 2 * DAY, "name": "Inflation CPI " * 20}]}
        c = card.caption(self.rec(30, 98.5), ctx, T0 + 30 * H)
        self.assertLessEqual(sg.size16(c), 1024)
        self.assertIn("ETF Bitcoin : −412 M$ en 5 séances.", c)
        self.assertNotIn("Emploi", c)                                                                # ce qui déborde part en premier, jamais le plan
        self.assertIn("🏁 Objectif 2", c)
        full = card.text(self.rec(), ctx, T0)
        self.assertIn("À savoir (pas compté dans la note) :", full)
        self.assertIn("• Options : 47 % de chances de voir l'objectif 1 d'ici la fin, 32 % de voir le stop.", full)

    def test_a_long_caption_is_cut_at_the_end_of_a_line(self):
        """Au-delà de 1 024 caractères (un émoji en vaut deux), Telegram refuse l'image : la légende est coupée proprement, et c'est vrai de tout envoi."""
        L = [f"{k} 🎯 " + "x" * 40 for k in range(40)]
        c = sg.clip("\n".join(L))
        self.assertTrue(900 < sg.size16(c) <= 1024)
        self.assertEqual(c.split("\n"), L[:len(c.split("\n")) - 1] + ["…"])                         # des lignes entières, dans l'ordre
        self.assertEqual((sg.clip("court"), sg.size16(sg.clip("🎯" * 900)) <= 1024), ("court", True))    # une seule ligne sans fin : coupée quand même
        self.assertEqual(sg.clip("x" * 1024), "x" * 1024)
        from alerts.notifier import TelegramNotifier
        tn, got = TelegramNotifier("1:a", "2"), []
        with mock.patch.object(tn, "call", lambda method, data: got.append((method, data)) or (True, {})), mock.patch("alerts.notifier._remember", lambda *a: None):
            tn.send_photo(b"PNG", "\n".join(L))
        sent = got[0][1][0].decode("utf-8").split('name="caption"')[1].split("\r\n\r\n")[1].split("\r\n--")[0]
        self.assertEqual((got[0][0], sent), ("sendPhoto", c))

    def test_missed_ideas_in_one_message(self):
        a, b = swing_idea(), swing_idea("SOLUSDT", side=1, t=T0 + 4 * H)
        one = card.recap([(a, {"code": "stop", "price": 104.0, "at": T0 + 9 * H})], T0 + DAY)
        self.assertTrue(one.startswith("📋 Une idée est née sans toi, trop tard pour entrer\n• Vente BTC à 100,00 $, née le lun. 21 sept. à 14 h : stop (103,00 $) touché le lun. 21 sept. à 23 h."))
        two = card.recap([(a, {"code": "vieux", "price": 99.0}), (b, {"code": "contre", "price": 97.5})], T0 + 4 * DAY)
        self.assertTrue(two.startswith("📋 2 idées nées sans toi, trop tard pour entrer\n"))
        self.assertIn("plus de 3 jours, le prix est à 99,00 $", two)
        self.assertIn("• Achat SOL à 100,00 $, née le lun. 21 sept. à 18 h : le prix (97,50 $) est presque au stop (97,00 $).", two)

    def test_warning_when_you_only_take_the_other_side(self):
        t = card.warning(self.rec(), T0, [{"created": T0 - DAY, "stop": 90.0}])
        self.assertTrue(t.startswith("🛡 Prudence sur tes longs BTC\n"))
        self.assertIn("Tu ne trades qu'à l'achat : ce n'est pas une idée pour toi", t)
        self.assertIn("garde son stop (90,00 $), ne le recule pas", t)
        self.assertNotIn("Entrée", t)

    def test_follow_up_says_what_to_do_and_when_it_happened(self):
        r = {**self.rec(), "tp1At": T0 + 5 * H, "status": "tp1"}
        t = card.follow(r, ["tp1"], T0 + 5 * H + 60_000, 96.5)
        self.assertEqual(t, "🎯 Objectif 1 touché · VENTE BTC (97,00 $, +3,0 %)\nÀ faire : ferme la moitié et mets le stop à ton entrée (100,00 $). Ce trade ne peut plus te faire perdre. "
                            "Le reste vise 94,00 $, au plus tard le lun. 5 oct. à 14 h.")
        t = card.follow(r, ["tp1"], T0 + 15 * H, 96.5)
        self.assertIn("C'était le lun. 21 sept. à 19 h, terminal éteint.\nÀ faire maintenant, si ce n'est pas déjà fait : ferme la moitié et mets le stop à ton entrée (100,00 $) (prix actuel : 96,50 $).", t)
        r.update(status="closed", result="stop", endAt=T0 + 7 * H)
        t = card.follow({**r, "tp1At": None}, ["stop"], T0 + 7 * H, 103.4)
        self.assertEqual(t, "🛑 Stop touché · VENTE BTC (103,00 $, −3,0 %)\nL'idée était fausse : tout sort ici. Perte prévue : −1,00 fois le risque, soit −3,0 % sur le prix.")

    def test_every_follow_up_word_for_word(self):
        r = {**self.rec(), "filledAt": T0 + 2 * H, "tp1At": T0 + 5 * H, "status": "closed"}
        say = lambda kinds, result, end, late=0, **kw: card.follow({**r, "result": result, "endAt": T0 + end * H, **kw}, kinds, T0 + end * H + late, 98.5)
        self.assertEqual(card.follow({**r, "status": "active", "tp1At": None}, ["fill"], T0 + 2 * H + card.SEEN_SAY, 99.0),
                         "✅ Ordre exécuté · VENTE BTC à 100,00 $\nÀ faire : pose le stop à 103,00 $, une sortie de la moitié à 97,00 $ et du reste à 94,00 $. Fin au plus tard le lun. 5 oct. à 14 h.")
        self.assertEqual(say(["fill", "tp1", "tp2"], "tp2", 30, card.SEEN_SAY + 1),
                         "🏁 Objectif 2 touché · VENTE BTC (94,00 $, +6,0 %)\nC'était le mar. 22 sept. à 20 h, terminal éteint.\nAvant ça :\n• Ordre exécuté le lun. 21 sept. à 16 h\n"
                         "• Objectif 1 touché le lun. 21 sept. à 19 h\nLe reste sort ici (prix actuel : 98,50 $). Idée terminée : +1,50 fois le risque, soit +4,5 % sur le prix.")
        self.assertEqual(say(["tp1_be"], "tp1_be", 30), "↩️ Retour à l'entrée · VENTE BTC (100,00 $)\nLe reste sort à ton entrée, sans perte. Idée terminée : +0,50 fois le risque, soit +1,5 % sur le prix.")
        self.assertEqual(say(["timeout"], "timeout", 336, tp1At=None, exitPx=98.5),
                         "⌛ Fin des 14 jours · VENTE BTC\nNi le stop ni le dernier objectif : ferme au prix du marché, vers 98,50 $. Idée terminée : +0,50 fois le risque, soit +1,5 % sur le prix.")
        self.assertEqual(say(["missed"], "missed", 30, tp1At=None),
                         "➖ Ordre à retirer · VENTE BTC\nL'objectif 1 (97,00 $) a été touché sans revenir à ton ordre (100,00 $). Retire-le, ne cours pas après le prix.")
        self.assertEqual(say(["expired"], "expired", 168, tp1At=None), "➖ Ordre à retirer · VENTE BTC\nLe prix n'est pas revenu à ton ordre (100,00 $) en 7 jours. Retire-le.")
        self.assertEqual(say(["nodata"], "nodata", 336, 99 * H, tp1At=None),
                         "❔ Fin inconnue · VENTE BTC\nLe terminal est resté éteint trop longtemps : les bougies de la fin ne sont plus disponibles. Fin prévue : le lun. 5 oct. à 14 h. Ce trade ne compte pas.")

    def test_start_message_word_for_word(self):
        waves = {"acheteurs": {"n": 5, "need": 5}, "cassure": {"n": 1, "need": 5}}
        st, r, top = {"cursor": T0, "ok": 31, "next": T0 + 4 * H, "waves": waves}, self.rec(), "✅ Terminal démarré · lun. 21 sept. à 15 h\n"
        radar = ("\nRadar : vague de ventes en cours (5 cryptos, il en faut 5), 1 crypto sur 5 pour un achat. Une idée peut naître si une de tes paires réunit assez de faits. "
                 "Prochaine lecture à 18 h.")
        live = "\nEn cours :\n• VENTE BTC : +2,0 % · stop 103,00 $, objectif 97,00 $, fin au plus tard le lun. 5 oct. à 14 h"
        self.assertEqual(card.hello(st, [r], T0 + H, {"BTCUSDT": 98.0}), top + "31 cryptos lues jusqu'au lun. 21 sept. à 14 h. Pas de nouvelle idée." + live + radar)
        self.assertEqual(card.hello(st, [], T0 + H, {}, made=1), top + "31 cryptos lues jusqu'au lun. 21 sept. à 14 h. 1 idée envoyée juste avant ce message." + radar)
        self.assertEqual(card.hello(st, [], T0 + H, {}, made=2), top + "31 cryptos lues jusqu'au lun. 21 sept. à 14 h. 2 idées envoyées juste avant ce message." + radar)
        self.assertEqual(card.hello({**st, "waves": {**waves, "acheteurs": {"n": 4, "need": 5}}}, [], T0 + H, {}).splitlines()[-1],
                         "Radar : 4 cryptos sur 5 pour une vente, 1 crypto sur 5 pour un achat. Prochaine lecture à 18 h.")
        self.assertEqual(card.hello(st, [r], T0 + H, {"BTCUSDT": 98.0}, error="Binance ne répond pas"), top +
                         "⚠️ Les cryptos n'ont pas encore pu être lues (Binance ne répond pas). Nouvel essai chaque minute : une idée née entre-temps partira dès que ça repasse." + live)
        self.assertEqual(card.hello(st, [], T0 + H, {}, on=False), top + "Idées de trade coupées (Réglages, rubrique Idées de trade).")
        self.assertEqual(card.hello({}, [], T0 + H, {}), top[:-1])                                   # rien n'a encore été lu : rien n'est dit

    def test_what_to_know_word_for_word(self):
        r, say = self.rec(), lambda **c: card.context(c, r)
        self.assertEqual(say(trap={"side": 1, "loss": 0.82, "entry": 104.0}), ["Levier : acheteurs piégés, 82 % de leurs positions du mois perdent (entrée moyenne 104,00 $)."])
        self.assertEqual(say(trap={"side": -1, "loss": 0.12, "entry": 95.0}), ["Levier : vendeurs piégés, 88 % de leurs positions du mois perdent (entrée moyenne 95,00 $)."])
        self.assertEqual(say(trap={"side": 0, "loss": 0.5, "entry": 101.0}), ["Levier : personne n'est piégé, l'entrée moyenne du mois est à 101,00 $."])
        self.assertEqual(say(events=[{"t": T0 + k * DAY, "name": n} for k, n in ((1, "Fed (taux)"), (2, "CPI"), (3, "PCE"))]), ["Annonces : Fed (taux) mar. 22 sept., CPI mer. 23 sept."])
        self.assertEqual(say(events=[]), [])

    def test_every_value_of_the_facts(self):
        """Une vente et un achat dont chaque mesure est connue : la valeur écrite à côté de chaque fait, avec son unité et son signe."""
        m = {"crowd": 1.5, "fund": 12.4, "pQ": -0.12, "bpW": -9.96, "bpM": 10.4, "bMove30": -0.034, "spx5": -0.4, "dvr": 0.62, "cvd7": 0.013, "oi7": 0.156}
        val = lambda side: {k: f[3] for (k, *_), f in zip(sw.FACTS["acheteurs" if side < 0 else "cassure"], card.facts({**self.rec(side=side), "m": m}))}
        sell, buy = val(-1), val(1)
        self.assertEqual({**sell, **buy}, {"crowd": "60 % des comptes", "fund": "+12 % par an", "cvd7": "+1,3 % du volume", "oi7": "+16 % en 7 jours", "vwQ": "−0,1 %", "btcW": "−10,0 %", "btcM": "+10 %",
                                           "btc30": "−3,4 % en 30 jours", "spx": "−0,4 % en 5 séances", "dvol": "plus agitées que 62 % de l'année"})
        self.assertEqual({len(sell), len(buy)}, {7, 8})
        half = lambda d: card.facts({**self.rec(), "m": {**m, "dvr": d}})[-1][3]
        self.assertEqual([half(d) for d in (0.5, 0.49)], ["plus agitées que 50 % de l'année", "plus calmes que 51 % de l'année"])

    def test_one_line_per_open_idea(self):
        r = self.rec()
        self.assertEqual(card.line(r, 98.0), "• VENTE BTC : +2,0 % · stop 103,00 $, objectif 97,00 $, fin au plus tard le lun. 5 oct. à 14 h")
        self.assertEqual(card.line({**r, "status": "tp1"}, 96.0), "• VENTE BTC : +4,0 %, moitié déjà sortie · stop 100,00 $, objectif 94,00 $, fin au plus tard le lun. 5 oct. à 14 h")
        self.assertIn("ordre en attente à 100,00 $", card.line({**r, "status": "pending"}, 96.0))

    def test_waves_in_one_sentence(self):
        st = lambda a, b: {"next": T0 + 4 * H, "waves": {"acheteurs": {"n": a, "need": 5}, "cassure": {"n": b, "need": 5}}}
        self.assertEqual(card.wave_lines(st(2, 0)), ["Radar : 2 cryptos sur 5 pour une vente, 0 crypto sur 5 pour un achat. Prochaine lecture à 18 h."])
        self.assertEqual(card.wave_lines(st(10, 1)), ["Radar : vague de ventes en cours (10 cryptos, il en faut 5), 1 crypto sur 5 pour un achat. Une idée peut naître si une de tes paires réunit "
                                                      "assez de faits. Prochaine lecture à 18 h."])
        self.assertEqual(card.wave_lines({}), [])


class ContextTests(Case):
    def test_only_what_was_read_is_shown(self):
        now, bad = T0 + 3 * H, []
        daily = [{"d": card.datetime.fromtimestamp((T0 - k * DAY) / 1000, card.timezone.utc).strftime("%Y-%m-%d"), "usd": 1e8 * k} for k in range(12, 0, -1)]
        ev = [{"t": now + k * DAY, "impact": i, "title": f"annonce {k}", "name": f"annonce {k}"} for k, i in ((1, 3), (2, 2), (3, 3), (20, 3), (-1, 3))]
        S = serie("BTCUSDT", coin())
        c = card.gather(self.rec(), now, S, {"assets": {"BTC": {"name": "Bitcoin", "daily": daily}}}, lambda p, t: {"lived": 0.4 if p < 100 else 0.3}, ev, CHANCE, bad)
        self.assertEqual((bad, c["etf"]["sum"], len(c["etf"]["days"]), c["opt"], len(c["events"])), ([], 1.5e9, 5, {"tp1": 0.4, "stop": 0.3}, 2))
        self.assertEqual(set(c["vw"]), {"W", "M", "Q"})
        self.assertEqual(c["bars"][-1][4], S.c[-1])
        self.assertGreater(len(c["vw"]["W"]), 2)                                                     # une ligne par semaine, pas une seule qui saute

    def test_limits_of_each_source(self):
        now, r = T0 + 3 * H, self.rec()
        S, read = serie("BTCUSDT", coin(after=[96.0] * 3)), lambda **kw: card.gather(r, now, **kw)
        # bougies et VWAP : 26 jours, et une VWAP refaite à la main depuis le lundi, le 1er du mois ou le 1er du trimestre
        c = read(serie=S)
        first = next(i for i in range(len(S)) if S.t[i] >= now - 26 * DAY)
        self.assertEqual([b[0] for b in c["bars"]], [int(t) for t in S.t[first:]])
        self.assertEqual(c["bars"][0][1:], (S.o[first], S.h[first], S.l[first], S.c[first]))
        hand = Hand(coin(after=[96.0] * 3))
        for k in "WMQ":
            got = [p for seg in c["vw"][k] for p in seg]
            self.assertEqual([t for t, _ in got], [b[0] + 4 * H for b in c["bars"]])
            for (_, v), i in zip(got, range(first, len(S))):
                self.assertAlmostEqual(v, hand.vwap(i, k), places=8)
            cuts = [seg[0][0] - 4 * H for seg in c["vw"][k]][1:]                                     # une nouvelle ligne à chaque nouveau départ, exactement
            starts = [int(S.t[i]) for i in range(first + 1, len(S)) if hand.start(i, k) != hand.start(i - 1, k)]
            self.assertEqual(cuts, starts, k)
        # « Qui est piégé ? » : seulement s'il est prêt, et seulement ce que le message en dit
        trap = {"ready": True, "side": 1, "loss": 0.7, "entry": 101.0, "map": {}}
        self.assertEqual((read(trap=trap)["trap"], "trap" in read(trap={**trap, "ready": False}), "trap" in read()), ({"side": 1, "loss": 0.7, "entry": 101.0}, False, False))
        # ETF : cinq séances au moins, la dernière à moins de sept jours ; quinze au plus sur le dessin
        etf = lambda n, last: {"assets": {"BTC": {"name": "Bitcoin", "daily": [{"d": (datetime(2026, 9, 21) - timedelta(days=last + k)).strftime("%Y-%m-%d"), "usd": 10 ** k} for k in range(n)][::-1]}}}
        self.assertEqual([("etf" in read(etf=etf(n, last))) for n, last in ((5, 0), (4, 0), (9, 6), (9, 7))], [True, False, True, False])
        e = read(etf=etf(20, 0))["etf"]
        self.assertEqual((e["sum"], len(e["days"]), len(e["all"]), e["name"]), (11111, 5, 15, "Bitcoin"))
        # options : le Bitcoin seulement, à la date de fin de l'idée, et plus de six heures avant ; un seul des deux chiffres ne suffit pas
        asked = []
        touch = lambda p, t: asked.append((p, t)) or {"lived": 0.4}
        self.assertEqual((read(touch=touch)["opt"], asked), ({"tp1": 0.4, "stop": 0.4}, [(97.0, r["until"]), (103.0, r["until"])]))
        self.assertEqual(["opt" in card.gather(r, r["until"] - k * H, touch=touch) for k in (6, 7)], [False, True])
        self.assertNotIn("opt", read(touch=lambda p, t: {"lived": 0.4 if p < 100 else None}))
        # annonces : fortes, à venir, avant la fin de l'idée, dans l'ordre, quatre au plus
        ev = lambda *ks: [{"t": now + k * H, "impact": 3, "title": f"a{k}", "name": f"a{k}"} for k in ks]
        name = lambda k: card.ev_name(ev(k)[0])
        end = (r["until"] - now) // H
        self.assertEqual([x["name"] for x in read(events=ev(end + 1, end, 5, 0, -1))["events"]], [name(5), name(end)])
        self.assertEqual([x["name"] for x in read(events=ev(9, 8, 7, 6, 5))["events"]], [name(k) for k in (5, 6, 7, 8)])

    def test_old_or_broken_sources_are_left_out_and_named(self):
        now, bad = T0 + 3 * H, []
        old = [{"d": f"2026-08-{k:02d}", "usd": 1e8} for k in range(1, 11)]
        c = card.gather(self.rec(), now, None, {"assets": {"BTC": {"name": "Bitcoin", "daily": old}}}, lambda p, t: 1 / 0, [{"impact": 3}], None, bad)
        self.assertEqual((c.get("etf"), c.get("opt"), c["events"], c.get("bars")), (None, None, [], None))
        self.assertEqual(bad, ["options (ZeroDivisionError)", "agenda (KeyError)"])
        sol = card.gather(self.rec(sym="SOLUSDT"), now, None, None, lambda p, t: {"lived": 0.5}, None, None, bad)
        self.assertNotIn("opt", sol)                                                                 # les options ne parlent que du Bitcoin


class ImageTests(Case):
    def size(self, png):
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        return struct.unpack(">II", png[16:24])

    def test_image_with_everything_and_with_nothing(self):
        S, now = serie("BTCUSDT", coin()), T0 + 3 * H
        r = self.rec()
        full = card.gather(r, now, S, {"assets": {"BTC": {"name": "Bitcoin", "daily": [{"d": f"2026-09-{k:02d}", "usd": (-1) ** k * 1e8} for k in range(8, 19)]}}},
                           lambda p, t: {"lived": 0.4}, [{"t": now + DAY, "impact": 3, "title": "Fed", "name": "Fed"}], CHANCE)
        w, h = self.size(card.image(r, full, now))
        self.assertEqual(w, card.W)
        w2, h2 = self.size(card.image(r, {"events": []}, now))                                       # aucune source : l'image existe quand même
        self.assertTrue(w2 == w and h2 < h)
        order = self.rec(30, 98.5, side=-1)
        self.size(card.image(order, {**full, "etf": None, "opt": None}, T0 + 30 * H))
        self.size(card.image(self.rec(side=1), {"events": [], "chance": CHANCE}, now))


class Paper(card.Toile):
    """La même toile, qui note ce qu'on y écrit et ce qu'on y peint au lieu de peindre : le dessin d'une idée devient vérifiable, texte par texte."""
    last = None

    def __init__(self, w, h, bg):
        super().__init__(1, 1, bg)
        self.size, self.words, self.rects, self.dots, self.lines, Paper.last = (w, h), [], [], [], [], self

    def text(self, x, y, s, size, color, bold=False, anchor="l"):
        w = self.width(s, size, bold)
        a = x - {"l": 0, "r": w, "m": w / 2}[anchor]
        self.words.append((s, a, y - size * 0.72, a + w, y + size * 0.2))
        return a + w

    def rect(self, x, y, w, h, color, r=0, alpha=1.0):
        self.rects.append((x, y, w, h, color))

    def circle(self, x, y, r, color, alpha=1.0):
        self.dots.append((x, y, r, color))

    def line(self, pts, width, color, alpha=1.0, dash=None):
        self.lines.append((list(pts), color))

    def tri(self, x, y, s, up, color):
        self.lines.append(([(x, y)], color))


class PictureTests(Case):
    """L'image de l'idée est ce qui se lit en premier : tout ce qui y est écrit est comparé à la fiche, sur des idées de toutes tailles."""

    def draw(self, seed):
        r = random.Random(seed)
        side, sym, px = r.choice((1, -1)), *r.choice((("BTCUSDT", r.uniform(2e4, 2.5e5)), ("SOLUSDT", r.uniform(20, 400)), ("PUMPUSDT", r.uniform(0.0008, 0.02))))
        n = len(sw.FACTS["acheteurs" if side < 0 else "cassure"])
        x = swing_idea(sym, side, price=px, atr=px * r.choice((0.008, 0.02, 0.05, 0.09)), pts=r.randint(5, n), wave=r.sample(list(sw.UNIVERSE), r.randint(5, 31)))
        if r.random() < 0.3:
            x["ev"] = None
        self.made = getattr(self, "made", 0) + 1
        hours = r.choice((0.1, 3, 25, 50))
        self.cs = path([(px + side * r.choice((0, 0.3, 0.7)) * abs(x["stop"] - x["entry"]), max(2, int(hours * 12)))], first=px)
        desk = TradeDesk(Config(source="binance", data_dir=f"{self.dir}/{self.made}", signal_direction="both"), self.n, candles=lambda s, a: (self.cs, M5))
        t, = desk.offer([x], T0 + int(hours * H) + 1000)
        for k in r.sample(sorted(t["facts"]), 2):
            t["facts"][k] = None
        now = t["created"]
        ctx = {"chance": r.choice((CHANCE, None)), "events": [{"t": now + k * DAY, "name": r.choice(("Fed (taux)", "Inflation américaine (CPI) de base sur un an, chiffres révisés du trimestre", "PCE"))}
                                                              for k in range(1, r.randint(1, 5))]}
        ctx.update({k: v for k, v in card.gather(t, now, serie(sym, coin(side=side, px=px))).items() if k in ("bars", "vw")})
        if r.random() < 0.6:
            days = [(now - (15 - k) * DAY, r.choice((-1, 1)) * r.uniform(1e6, 2.4e9)) for k in range(r.choice((5, 9, 15)))]
            ctx["etf"] = {"name": "Bitcoin", "days": days[-5:], "all": days, "sum": sum(v for _, v in days[-5:])}
        if r.random() < 0.5:
            ctx["opt"] = {"tp1": r.random(), "stop": r.random()}
        with mock.patch.object(card, "Toile", Paper):
            card.image(t, ctx, now)
        return Paper.last, t, ctx

    def test_legend_of_the_average_prices(self):
        """Le premier mois d'un trimestre, la moyenne du mois et celle du trimestre sont la même ligne : la légende le dit, et seulement ce mois-là."""
        P, t, ctx = self.draw(3)
        for month in range(1, 13):
            now = int(datetime(2026, month, 17, 12, tzinfo=timezone.utc).timestamp() * 1000)
            with mock.patch.object(card, "Toile", Paper):
                card.image({**t, "created": now, "until": now + 14 * DAY, "signalT": now - H}, {**ctx, "events": [], "bars": [[now - (90 - k) * 4 * H, *b[1:]] for k, b in enumerate(ctx["bars"][-90:])], "vw": {}}, now)
            said = [w[0] for w in Paper.last.words]
            i = said.index("Moyennes du prix payé (VWAP) :")
            self.assertEqual(said[i + 1:i + 4], ["semaine", "mois", "trimestre, et mois en cours" if month in (1, 4, 7, 10) else "trimestre"], month)

    def test_nothing_overlaps_and_everything_is_true(self):
        for seed in range(60):
            P, t, ctx = self.draw(seed)
            said = [w[0] for w in P.words]
            with self.subTest(seed=seed, idea=card.name(t)):
                for s, x0, y0, x1, y1 in P.words:
                    self.assertTrue(0 <= x0 and x1 <= P.size[0] and 0 <= y0 and y1 <= P.size[1], s)
                    self.assertFalse(any(k in s for k in ("nan", "None", "inf ", "{")), s)
                for i, a in enumerate(P.words):
                    for b in P.words[:i]:
                        self.assertFalse(min(a[3], b[3]) - max(a[1], b[1]) > 1.5 and min(a[4], b[4]) - max(a[2], b[2]) > 1.5, (a[0], b[0]))
                # le plan : chaque prix avec son nom et son pourcentage, à sa hauteur
                order, sell = t["entryType"] == "limite", t["side"] == "short"
                for k, lab in (("stop", "Stop"), ("tp1", "Objectif 1"), ("tp2", "Objectif 2"), ("entry", "Ordre à poser" if order else "Entrée")):
                    i = said.index(lab)
                    self.assertEqual(said[i + 1:i + (2 if k == "entry" else 3)], ([] if k == "entry" else [card.pct(card.move(t, t[k]))]) + [sg.fmt_price(t[k])])
                level = [next(ln for ln in P.lines if len(ln[0]) == 2 and ln[1] == c and ln[0][0][1] == ln[0][1][1]) for c in (card.DN, card.TEXT)]
                self.assertEqual(level[0][0][0][1] < level[1][0][0][1], sell)                         # à la vente, le stop est au-dessus de l'entrée
                self.assertEqual("prix actuel" in said, order)
                # les faits : une pastille verte par fait réuni, grise pour un fait absent, neutre pour un fait pas lu
                F = [ok for ok, *_ in card.facts(t)]
                marks = [d[3] for d in P.dots if d[2] == 13]
                self.assertEqual(marks, [card.UP if ok else card.LINE2 if ok is False else card.RAISE for ok in F])
                # les chances : cent carrés, autant de verts que d'idées gagnantes, après le retard
                c, squares = card.odds(t, ctx), [q for q in P.rects if q[2:4] == (17.65, 17.65) and q[4] in (card.UP, card.DN)]
                self.assertEqual((len([q for q in squares if q[4] == card.UP]), len(squares)), (c["win"], 100) if c else (0, 0))
                if c:
                    self.assertTrue({f"{c['win']} gagnent", f"{100 - c['win']} perdent"} <= set(said))
                # la vague, les ETF, les options
                wave, shown = [card.base(w).replace("1000", "") for w in t["wave"]], said[said.index(f"La vague : {len(t['wave'])} cryptos sur 31") + 1:said.index("Même signal, en 3 jours.")]
                if len(shown) != len(wave) or shown[-1].startswith("et "):
                    last = shown.pop()
                    self.assertEqual(last, f"et {len(wave) - len(shown)} autres")
                self.assertEqual(shown, wave[:len(shown)])
                if ctx.get("etf"):
                    self.assertIn(f"{card.usd(ctx['etf']['sum'])} en 5 séances", said)
                if ctx.get("opt"):
                    i = said.index("Voir l'objectif 1")
                    self.assertEqual(said[i + 1:i + 4], [f"{card.nb(ctx['opt']['tp1'] * 100)} %", "Voir le stop", f"{card.nb(ctx['opt']['stop'] * 100)} %"])


    def test_prices_close_together_keep_readable_labels(self):
        """Le mois passé a beaucoup bougé et le plan tient dans un mouchoir : les quatre prix sont presque à la même hauteur. Les étiquettes s'écartent, dans le bon ordre."""
        tight = 0
        for seed in range(40):
            r = random.Random(seed)
            side, px, spread = r.choice((1, -1)), 100.0, r.choice((0.2, 0.5, 1.2))
            t = {"id": "x", "symbol": "SOLUSDT", "side": side == 1 and "long" or "short", "setup": "cassure" if side > 0 else "acheteurs", "entryType": r.choice(("marché", "limite")), "created": T0, "signalT": T0,
                 "entry": px, "stop": px - side * spread, "tp1": px + side * spread, "tp2": px + side * 2 * spread, "until": T0 + sw.HOLD_H * H, "validUntil": T0 + 7 * DAY, "px0": px, "sigPx": px, "ev": None,
                 "pts": 6, "max": 7, "wave": list(sw.UNIVERSE)[:6], "facts": {}, "m": {}}
            low, high = r.choice(((60, 105), (95, 160), (60, 160)))                       # le plan en haut, en bas ou au milieu du dessin
            bars = [(T0 - (150 - k) * sw.H4, 100.0, high if k == 40 else 101.0, low if k == 90 else 99.0, 100.0) for k in range(150)]
            with mock.patch.object(card, "Toile", Paper):
                card.image(t, {"bars": bars, "vw": {}, "events": []}, T0)
            W = {s: (y0, y1) for s, _, y0, _, y1 in Paper.last.words}
            names = sorted(("stop", "entry", "tp1", "tp2"), key=lambda k: -t[k])
            lab = {"stop": "Stop", "entry": "Ordre à poser" if t["entryType"] == "limite" else "Entrée", "tp1": "Objectif 1", "tp2": "Objectif 2"}
            at = [(W[lab[k]][0], W[sg.fmt_price(t[k])][1]) for k in names]                   # du haut du nom au bas du prix
            with self.subTest(seed=seed):
                for a, b in zip(at, at[1:]):
                    self.assertGreater(b[0], a[1] - 1.5)                                  # l'une sous l'autre, du prix le plus haut au plus bas
                self.assertTrue(142 <= at[0][0] and at[-1][1] <= 142 + 590)               # et toujours dans le cadre du graphique
            lines = sorted(ln[0][0][1] for ln in Paper.last.lines if len(ln[0]) == 2 and ln[0][0][1] == ln[0][1][1] and ln[1] in (card.DN, card.TEXT, card.UP))
            tight += lines[-1] - lines[0] < 60
        self.assertGreater(tight, 30)

    def test_the_chart_tells_the_truth(self):
        """Le graphique relu à l'envers : l'échelle vient de deux niveaux connus, puis chaque bougie, chaque moyenne, chaque date et chaque niveau est relu sur le
        dessin et comparé aux vrais prix."""
        for seed in range(40):
            P, t, ctx = self.draw(seed)
            now, sell, order = t["created"], t["side"] == "short", t["entryType"] == "limite"
            with self.subTest(seed=seed, idea=card.name(t)):
                flat = [(ln[0], ln[1]) for ln in P.lines if len(ln[0]) == 2 and ln[0][1][0] - ln[0][0][0] > 20 and ln[1] in (card.DN, card.TEXT, card.UP)]
                self.assertEqual([c for _, c in sorted(flat, key=lambda q: q[0][0][1])], [card.DN, card.TEXT, card.UP, card.UP] if sell else [card.UP, card.UP, card.TEXT, card.DN])
                y = {k: q[0][0][1] for k, q in zip(("stop", "entry", "tp1", "tp2") if sell else ("tp2", "tp1", "entry", "stop"), sorted(flat, key=lambda q: q[0][0][1]))}
                (xn, _), (x1, _) = flat[0][0]
                price = lambda v: t["stop"] + (t["tp2"] - t["stop"]) * (v - y["stop"]) / (y["tp2"] - y["stop"])
                clock = lambda x: now + (t["until"] - now) * (x - xn) / (x1 - xn)                     # la gauche du plan est maintenant, sa droite la date de fin
                near = lambda a, b, msg: self.assertAlmostEqual(a / b, 1.0, delta=1e-7, msg=msg)
                minute = lambda a, b, msg: self.assertLess(abs(a - b), 60_000, msg)
                for k in ("entry", "tp1"):
                    near(price(y[k]), t[k], k)
                # les bougies : toutes, dans l'ordre, à leur heure, du plus haut au plus bas, vertes si elles montent
                wicks = [q for q in P.rects if q[2] == 1.5]
                bodies = [P.rects[P.rects.index(q) + 1] for q in wicks]
                self.assertEqual(len(wicks), len(ctx["bars"]))
                for (a, o, h, lo, c), w, b in zip(ctx["bars"], wicks, bodies):
                    minute(clock(w[0] + 0.75), a + 2 * H, "heure de la bougie")
                    minute(clock(b[0] + b[2] / 2), a + 2 * H, "corps centré")
                    near(price(w[1]), h, "plus haut")
                    near(price(b[1]), max(o, c), "haut du corps")
                    if w[3] > 1:
                        near(price(w[1] + w[3]), lo, "plus bas")
                    if b[3] > 1.5:
                        near(price(b[1] + b[3]), min(o, c), "bas du corps")
                    self.assertEqual((w[4], b[4]), (card.UP if c >= o else card.DN,) * 2)
                    self.assertTrue(b[2] < (x1 - xn) * 4 * H / (t["until"] - now))                    # deux bougies voisines ne se touchent pas
                # les trois moyennes, segment par segment, coupées là où elles sortent du dessin
                bars = ctx["bars"]
                lv = [t[k] for k in ("stop", "entry", "tp1", "tp2")]
                lo, hi = min([b[3] for b in bars] + lv), max([b[2] for b in bars] + lv)
                pad = (hi - lo) * 0.04
                for k, _, col in card.VW:
                    want = [[p for p in seg if lo - pad < p[1] < hi + pad] for seg in ctx["vw"][k]]
                    want = [s for s in want if len(s) > 1]
                    got = [ln[0] for ln in P.lines if ln[1] == col]
                    self.assertEqual([len(s) for s in got], [len(s) for s in want], k)
                    for a, b in zip(got, want):
                        for (x, v), (ms, vw) in zip(a, b):
                            minute(clock(x), ms, "heure de la moyenne")
                            near(price(v), vw, "moyenne")
                # les deux zones du plan : du stop à l'entrée, de l'entrée au dernier objectif, de maintenant à la fin
                zones = [q for q in P.rects if q[0] == xn and abs(q[2] - (x1 - xn)) < 1e-6]
                self.assertEqual([q[4] for q in zones], [card.DN, card.UP])
                for q, k in zip(zones, ("stop", "tp2")):
                    self.assertEqual(sorted((round(q[1], 6), round(q[1] + q[3], 6))), sorted((round(y["entry"], 6), round(y[k], 6))))
                # le creux ou le sommet cassé, la bougie du signal, le prix du moment d'un ordre, le trait « maintenant »
                broken = [ln[0] for ln in P.lines if ln[1] == card.TEXT2]
                self.assertEqual(len(broken), 1 if t.get("ev") else 0)
                for (xa, ya), (xb, yb) in broken:
                    near(price(ya), t["ev"]["lvl"], "niveau cassé")
                    self.assertEqual(ya, yb)
                    minute(clock(xa), t["ev"]["t0"], "heure du creux")
                    minute(clock(xb), t["signalT"], "heure de la cassure")
                (x, v), = next(ln[0] for ln in P.lines if len(ln[0]) == 1 and ln[1] == card.TEXT)
                minute(clock(x), t["signalT"] - 2 * H, "bougie du signal")
                near(price(v + (36 if sell else -36)), t["sigPx"], "prix du signal")                  # la flèche est du bon côté : au-dessus pour une vente
                if order:
                    (cx, cy, *_), = [d for d in P.dots if d[3] == card.AMB]
                    minute(clock(cx), now, "maintenant")
                    near(price(cy), t["px0"], "prix actuel")
                bar = [q for q in P.rects if q[2] == 2 and q[4] == card.LINE2]
                self.assertEqual([round(clock(q[0] + 1) - now) for q in bar], [0])
                # les dates : chaque lundi, à minuit
                said = {w[0]: (w[1] + w[3]) / 2 for w in P.words}
                days = {}
                d = -(-(bars[0][0]) // DAY) * DAY
                while d < t["until"]:
                    w = card.datetime.fromtimestamp(d / 1000, card.timezone.utc)
                    if w.weekday() == 0 and d > min(bars[0][0], now - 26 * DAY):
                        days[f"{w.day} {card.MOIS[w.month - 1]}"] = d
                    d += DAY
                shown = {k: v for k, v in said.items() if k in days}
                self.assertGreaterEqual(len(shown), 3)
                for k, x in shown.items():
                    minute(clock(x), days[k], k)
                self.assertIn("fin : " + card.when(t["until"], False)[5:], said)


class FakeRadar:
    def __init__(self, ideas=(), cursor=T0, **st):
        self.ideas, self.st, self.pairs, self.series = list(ideas), {"cursor": cursor, "ok": 31, "n": 31, "error": None, "state": "à jour", "next": T0 + 4 * H, **st}, ["BTCUSDT"], {}
        self.cursor = cursor

    def recent(self, days):
        return self.ideas

    def status(self):
        return dict(self.st)

    def waves(self):
        return {"acheteurs": {"n": 5, "need": 5, "coins": []}, "cassure": {"n": 0, "need": 5, "coins": []}} if self.st["cursor"] else {}

    def pair(self, sym):
        return None


class PilotTests(Case):
    def app(self, radar, now=T0 + 10 * 60_000):
        self.now, self.logs = now, []
        a = NS(cfg=Config(source="binance", data_dir=self.dir, signal_direction="both"), source=NS(now_ms=lambda: self.now), started=time.time(), notifier=self.n, options=None, options_error=None,
               alerts=NS(_log=self.logs.append, now=lambda: self.now / 1000), trap_page=lambda s: {"ready": False})
        a.etf, a.etf_page = NS(busy=False), lambda: {"ok": False}
        a.service = NS(ext=None, errors={}, radar=radar, markets={"BTCUSDT": 1}, last_price=lambda s: 99.0, report_dirs=[], recent_m5=lambda s, t: [], macro_month=lambda: {})
        self.cs = path([(100.0, 6)])
        a.desk = TradeDesk(a.cfg, self.n, candles=lambda s, t: (self.cs, M5))
        a.ideas = pilot.Ideas(a)
        return a

    def test_idea_then_one_word_at_the_start(self):
        a = self.app(FakeRadar([swing_idea()]), T0 + 30 * 60_000)
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(self.n.sent), 2)
        self.assertTrue(self.n.sent[1].startswith("✅ Terminal démarré · lun. 21 sept. à 14 h 30\n31 cryptos lues jusqu'au lun. 21 sept. à 14 h. 1 idée envoyée juste avant ce message.\nEn cours :\n• VENTE BTC"))
        self.assertEqual((self.logs[0]["kind"], self.logs[0]["sent"]), ("startup", True))
        for _ in range(3):
            a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(self.n.sent), 2)

    def test_the_word_waits_for_the_catch_up_a_quarter_of_an_hour_at_most(self):
        r = FakeRadar(cursor=None, state="Binance ne répond pas", error="HTTP 503")
        a = self.app(r)
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(self.n.sent, [])
        a.started -= pilot.HELLO_S + 1
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertIn("⚠️ Les cryptos n'ont pas encore pu être lues (HTTP 503).", self.n.sent[0])

    def test_no_word_after_an_update_and_none_when_ideas_are_off(self):
        with mock.patch.dict("os.environ", {"LIQ_RESTART": "1"}):
            a = self.app(FakeRadar())
            a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(self.n.sent, [])
        a = self.app(FakeRadar([swing_idea()]))
        a.cfg.signal_on = False
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(self.n.sent), 1)
        self.assertIn("Idées de trade coupées", self.n.sent[0])
        self.assertEqual(a.desk.trades, [])

    def test_an_idea_waits_for_what_goes_with_it_never_for_a_dead_source(self):
        a = self.app(FakeRadar([swing_idea()]))
        a.etf.busy, a.etf_page = True, lambda: {"ok": True}
        a.service.ext = NS(updated={}, errors={"calendar": "HTTP 403"})                              # l'agenda est en panne : on ne l'attend pas
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual((self.n.sent, a.desk.waiting["code"], a.desk.waiting["why"]), ([], "sources", "elle part dès que son message est complet (encore à lire : les flux des ETF)"))
        a.etf.busy = False
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(a.desk.trades), 1)
        b = self.app(FakeRadar([swing_idea("BTCUSDT", t=T0 + 4 * H)]), T0 + 4 * H + 600_000)
        b.etf.busy, b.etf_page = True, lambda: {"ok": True}
        b.desk.trades.clear()
        b.ideas.first[f"BTCUSDT-{T0 + 4 * H}"] = time.time() - pilot.HOLD_S - 1                       # deux minutes au plus
        self.cs = path([(100.0, 3)], start=T0 + 4 * H)
        b.ideas.cycle(b.service, ["BTCUSDT"])
        self.assertEqual(len(b.desk.trades), 1)

    def test_message_without_the_source_that_fails(self):
        a = self.app(FakeRadar())
        a.etf_page, a.service.macro_month, a.trap_page = lambda: 1 / 0, lambda: {}["x"], lambda s: [][0]
        png, cap, full = a.ideas.compose(self.rec(), T0 + 60_000)
        self.assertTrue(png.startswith(b"\x89PNG") and cap and full)
        self.assertEqual(a.service.errors["message de l'idée"], "sans ETF (ZeroDivisionError), agenda (KeyError), levier (IndexError)")
        a.etf_page, a.service.macro_month = lambda: {}, lambda: {}
        a.trap_page = lambda s: {"ready": s == "BTCUSDT", "side": 1, "loss": 0.73, "entry": 104.0}
        full = a.ideas.compose(self.rec(), T0 + 60_000)[2]
        self.assertNotIn("message de l'idée", a.service.errors)
        self.assertIn("• Levier : acheteurs piégés, 73 % de leurs positions du mois perdent (entrée moyenne 104,00 $).", full)      # engine/piege.py : à savoir, pas compté
        self.assertNotIn("Levier : ", a.ideas.compose(self.rec(sym="SOLUSDT"), T0 + 60_000)[2].split("Levier 15 au plus")[0])          # pas de relevé : rien d'inventé
        self.assertEqual(card.context({"trap": {"side": -1, "loss": 0.2, "entry": 99.0}}, self.rec()), ["Levier : vendeurs piégés, 80 % de leurs positions du mois perdent (entrée moyenne 99,00 $)."])
        self.assertEqual(card.context({"trap": {"side": 0, "loss": 0.5, "entry": 99.0}}, self.rec()), ["Levier : personne n'est piégé, l'entrée moyenne du mois est à 99,00 $."])

    def test_bot_answers(self):
        a = self.app(FakeRadar())
        self.assertEqual(a.ideas.lines(), "Aucune idée en cours. Elles sont rares (5 par mois au plus) : tu les reçois ici, même si elles sont nées terminal éteint.")
        self.assertEqual(a.ideas.status_lines(T0)[0], "Idées : 0 reçue en 30 jours (5 au plus), aucune en cours.")
        self.assertIn("vague de ventes en cours (5 cryptos, il en faut 5)", a.ideas.status_lines(T0)[1])
        a.desk.offer([swing_idea()], T0 + 600_000)
        self.assertTrue(a.ideas.lines().startswith("Idées en cours :\n• VENTE BTC : +1,0 % · stop 103,00 $"))
        self.assertEqual(self.app(None).ideas.status_lines(T0), ["Idées : 1 reçue en 30 jours (5 au plus), 1 en cours."])


class PilotDetailsTests(PilotTests):
    """Le pilote point par point, avec les durées écrites en clair : ce qu'une idée attend, combien de temps, et ce que le mot de démarrage et le bot disent."""

    def test_what_a_message_waits_for_one_by_one(self):
        a = self.app(FakeRadar())
        hold = lambda **kw: self.wait_of(a, **kw)
        say = lambda *x: "elle part dès que son message est complet (encore à lire : " + ", ".join(x) + ")"
        self.assertEqual(hold(), "")                                                                  # rien de branché : rien à attendre
        for etf, busy, want in ((True, True, say("les flux des ETF")), (True, False, ""), (False, True, "")):
            self.assertEqual(hold(etf=etf, busy=busy), want)                                          # flux pas suivis, ou déjà lus : l'idée part
        for surf, error, want in ((None, None, say("les options")), (object(), None, ""), (None, "HTTP 403", "")):
            self.assertEqual(hold(surf=surf, error=error), want)                                      # en panne : on ne l'attend pas
        for up, bad, want in (({}, {}, say("l'agenda")), ({"calendar": 1.0}, {}, ""), ({}, {"calendar": "HTTP 403"}, ""), (None, None, say("l'agenda")), ({"calendar": 1.0}, {"calendar": "x"}, "")):
            self.assertEqual(hold(ext=NS(updated=up, errors=bad)), want)
        self.assertEqual(hold(etf=True, busy=True, surf=None, error=None, ext=NS(updated={}, errors={})), say("les flux des ETF", "les options", "l'agenda"))
        self.assertEqual(self.wait_of(a, new=[], etf=True, busy=True), "")

    def wait_of(self, a, new=("x",), etf=False, busy=False, surf=False, error=None, ext=None):
        a.etf.busy, a.etf_page, a.service.ext = busy, lambda: {"ok": etf}, ext
        a.options, a.options_error, a.ideas.first = None if surf is False else NS(desk=NS(surf=surf)), error, {}
        return a.ideas.hold(list(new))

    def test_two_minutes_at_most_counted_from_the_first_look(self):
        a, clock = self.app(FakeRadar()), [1000.0]
        a.etf.busy, a.etf_page = True, lambda: {"ok": True}
        with mock.patch("alerts.ideas.time.time", lambda: clock[0]):
            got = []
            for dt, new in ((0, ["a"]), (60, ["a", "b"]), (59, ["b", "a"]), (1, ["a"]), (1, ["a"]), (0, ["b"]), (58, ["b"]), (3, ["b"])):
                clock[0] += dt
                got.append(bool(a.ideas.hold(new)))
        self.assertEqual(got, [True, True, True, True, False, True, True, False])                     # « a » vue à 0 s part après 120 s ; « b » vue à 60 s, après 180 s

    def test_open_ideas_are_followed_from_their_last_check(self):
        """Chaque passage relit les bougies depuis la plus ancienne vérification des idées ouvertes de la paire ; les idées finies et les autres paires n'y comptent pas."""
        a, asked, got = self.app(FakeRadar()), [], []
        a.service.recent_m5 = lambda s, t: asked.append((s, t)) or [s]
        a.service.all_m5 = lambda s: ["tout " + s]
        a.desk = NS(trades=[{"symbol": "BTCUSDT", "status": x, "checked": t, "mode": "moyen", "old": False} for x, t in (("active", 30), ("pending", 20), ("tp1", 25), ("closed", 5))]
                    + [{"symbol": "SOLUSDT", "status": "closed", "checked": 1, "mode": "moyen", "old": True}, {"symbol": "PUMPUSDT", "status": "active", "checked": 2, "mode": "moyen", "old": True}],
                    outdated=lambda t: t["old"], backfill=lambda s, m5, now: got.append(("refaite", s, m5, now)), run_cycle=lambda *x: got.append(x) or ["une", "deux"], seen={"vue"}, waiting=None)
        a.service.radar.recent = lambda days: got.append(days) or [{"id": k, "sym": s} for k, s in (("vue", "BTCUSDT"), ("neuve", "SOLUSDT"), ("ailleurs", "PUMPUSDT"))]
        new = []
        a.ideas.hold = lambda ids: new.append(ids) or "attend"
        a.ideas.greeted = True
        a.ideas.cycle(a.service, ["BTCUSDT", "SOLUSDT"])
        ideas = [{"id": "vue", "sym": "BTCUSDT"}, {"id": "neuve", "sym": "SOLUSDT"}]
        self.assertEqual((asked, new), ([("BTCUSDT", 20)], [["neuve"]]))
        self.assertEqual(got, [("refaite", "SOLUSDT", ["tout SOLUSDT"], self.now), 30, (ideas, {"BTCUSDT": ["BTCUSDT"]}, self.now, "attend")])
        self.assertEqual((a.ideas.made, a.ideas.judged), (2, T0))

    def test_which_ideas_are_open(self):
        a = self.app(FakeRadar())
        a.desk.trades = [{"id": f"{x}-{m}", "status": x, "mode": m} for x in ("pending", "active", "tp1", "closed") for m in ("moyen", "alerte")]
        self.assertEqual([t["id"] for t in a.ideas.opens()], ["pending-moyen", "active-moyen", "tp1-moyen"])

    def test_the_first_word_says_where_things_stand(self):
        """Radar en retard de plus d'une bougie de 4 h et 3 minutes : on attend, un quart d'heure au plus ; puis on le dit, avec l'erreur ou l'étape en cours."""
        late = 4 * H + 180_000
        for age, sent in ((late - 1, 1), (late, 0)):
            a = self.app(FakeRadar(), T0 + age)
            a.ideas.cycle(a.service, ["BTCUSDT"])
            self.assertEqual(len(self.n.sent), sent)
            self.n.sent.clear()
        for wait, sent in ((890, 0), (901, 1)):
            for st, word in (({"error": "HTTP 503", "state": "lecture"}, "HTTP 503"), ({"error": None, "state": "31 cryptos en cours de lecture"}, "31 cryptos en cours de lecture")):
                a = self.app(FakeRadar(**st), T0 + late)
                a.started -= wait
                a.ideas.cycle(a.service, ["BTCUSDT"])
                self.assertEqual([f"n'ont pas encore pu être lues ({word})" in x for x in self.n.sent], [True] * sent)
                self.n.sent.clear()
        a = self.app(FakeRadar())
        a.desk.waiting = {"code": "telegram"}                                                        # une idée retenue passe avant le mot de démarrage
        a.ideas.hello(a.service, self.now)
        self.assertEqual((self.n.sent, a.ideas.greeted), ([], False))
        a.desk.waiting = None
        a.ideas.hello(a.service, self.now)
        self.assertEqual((len(self.n.sent), a.ideas.greeted), (1, True))
        self.assertNotIn("n'ont pas encore", self.n.sent[0])

    def test_the_first_word_without_radar(self):
        a = self.app(None)
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(self.n.sent), 1)
        self.assertTrue(self.n.sent[0].startswith("✅ Terminal démarré"))
        self.assertNotIn("Radar", self.n.sent[0])

    def test_what_the_page_and_the_bot_read(self):
        class Radar(FakeRadar):
            def pair(self, sym):
                if sym == "SOLUSDT":
                    return None                                                                      # pas encore lue
                side = lambda k: {"pts": 2, "max": len(sw.FACTS[k]), "need": 4, "facts": {x: i < 2 for i, (x, *_) in enumerate(sw.FACTS[k])}}
                return {"m": dict(swing_idea()["m"]), **{k: side(k) for k in sw.SIDE}}
        r = Radar()
        r.pairs = ["BTCUSDT", "SOLUSDT"]
        a = self.app(r)
        v = a.ideas.radar_view()
        self.assertEqual((list(v["facts"]), v["ok"], v["waves"]["acheteurs"]["n"]), (["BTCUSDT"], 31, 5))
        sell = v["facts"]["BTCUSDT"]["acheteurs"]
        self.assertEqual((sell["pts"], sell["max"], sell["need"], [x[0] for x in sell["lines"]]), (2, 7, 4, [True, True] + [False] * 5))
        self.assertEqual(len(v["facts"]["BTCUSDT"]["cassure"]["lines"]), len(sw.FACTS["cassure"]))
        self.assertIsNone(self.app(None).ideas.radar_view())
        for st, want in (({"error": "HTTP 503"}, "Radar des idées : HTTP 503."), ({"error": None, "state": "premières lectures"}, "Radar des idées : premières lectures.")):
            self.assertEqual(self.app(FakeRadar(cursor=None, **st)).ideas.status_lines(T0), ["Idées : 0 reçue en 30 jours (5 au plus), aucune en cours.", want])
        a.cfg.signal_on = False
        self.assertEqual(a.ideas.status_lines(T0), ["Idées de trade : coupées dans les réglages."])

    def test_number_of_ideas_in_words(self):
        a = self.app(FakeRadar())
        a.desk.trades = [{"status": "active", "mode": "moyen"}] * 3
        for sent, want in ((0, "0 reçue "), (1, "1 reçue "), (2, "2 reçues ")):
            a.desk.pace = lambda now: {"sent": sent, "cap": 5}
            self.assertEqual(a.ideas.status_lines(T0)[0], f"Idées : {want}en 30 jours (5 au plus), 3 en cours.")

    def test_the_message_gets_every_source(self):
        a, got = self.app(FakeRadar()), {}
        a.service.radar.series, a.options = {"BTCUSDT": "série"}, NS(touch="chances")
        a.etf_page, a.service.macro_month, a.trap_page, a.ideas.chance = lambda: "etf", lambda: {"upcoming": "agenda"}, lambda s: "levier " + s, lambda: "mesure"
        with mock.patch.object(card, "gather", lambda tr, now, **kw: got.update(kw) or "contexte"), mock.patch.object(card, "compose", lambda *x: x):
            self.assertEqual(a.ideas.compose({"symbol": "BTCUSDT"}, 5), ({"symbol": "BTCUSDT"}, "contexte", 5))
            self.assertEqual(got, {"serie": "série", "etf": "etf", "touch": "chances", "events": "agenda", "chance": "mesure", "bad": [], "trap": "levier BTCUSDT", "news": None})
            a.options, a.service.radar = None, None
            a.ideas.compose({"symbol": "SOLUSDT"}, 5)
            self.assertEqual((got["touch"], got["serie"]), (None, None))


# les essais de PilotTests ne sont pas refaits dans la classe du dessus
for _k in [k for k in dir(PilotTests) if k.startswith("test_")]:
    setattr(PilotDetailsTests, _k, None)


class MacroCatchUpTests(Case):
    WEEK = 7 * DAY
    MON = T0 // DAY * DAY                                                                             # le lundi de cette semaine-là, 0 h UTC

    def app(self, now, sent=None):
        from engine import macroweek
        svc = NS(errors={}, ext=None, source=NS(now_ms=lambda: now), sent=dict(sent or {}))

        def week(key=None):
            start = macroweek.week_start(now) if key is None else int(card.datetime.strptime(macroweek_key_date(key), "%Y-%m-%d").replace(tzinfo=card.timezone.utc).timestamp() * 1000)
            return {"week": macroweek.week_key(start), "start": start}
        svc.macro_week, svc.macro_was_sent = week, lambda kind, rep: rep["week"] in svc.sent
        self.out = []

        def send(kind, key):
            self.out.append((kind, key))
            svc.sent[key] = 1
        return NS(service=svc, cfg=NS(macro_week_telegram=True, telegram_on=True), _macro_ready=lambda rep, tick: True, send_macro=send)

    def test_last_week_is_sent_once_when_the_terminal_opens_again(self):
        from engine import macroweek
        last, this = macroweek.week_key(self.MON - self.WEEK), macroweek.week_key(self.MON)
        a = self.app(self.MON + 9 * H)                                                                # lundi matin : éteint tout le week-end
        for _ in range(3):
            server.App.macro_week_tick(a, force=True)
        self.assertEqual(self.out, [("week", last)])
        a = self.app(self.MON + 5 * DAY + 9 * H, a.service.sent)                                      # samedi matin : la semaine qui finit
        server.App.macro_week_tick(a, force=True)
        self.assertEqual(self.out, [("week", this)])
        a.cfg.macro_week_telegram, a.service.sent = False, {}
        server.App.macro_week_tick(a, force=True)
        self.assertEqual(len(self.out), 1)

    def test_a_report_made_afterwards_is_not_sent_every_half_hour(self):
        """Un bilan refait après coup n'est pas archivé : son envoi est noté à part, et relu après un redémarrage."""
        svc = NS(cfg=NS(data_dir=self.dir), source=NS(name="binance"))
        for k in ("_sent_file", "_sent_load", "_sent_save", "macro_was_sent"):
            setattr(svc, k, getattr(Service, k).__get__(svc))
        svc.macro_sent, svc.mm_archive = svc._sent_load(), {}
        rep = {"month": "2026-08"}
        self.assertFalse(svc.macro_was_sent("month", rep))
        Service.macro_month_mark_sent(svc, "2026-08", 123.0)
        self.assertTrue(svc.macro_was_sent("month", rep))
        svc.macro_sent = svc._sent_load()
        self.assertTrue(svc.macro_was_sent("month", rep))
        self.assertEqual(json.loads((Path(self.dir) / "macro_sent.json").read_text(encoding="utf-8")), {"week": {}, "month": {"2026-08": 123.0}})
        (Path(self.dir) / "macro_sent.json").write_text("[1]", encoding="utf-8")
        self.assertEqual(svc._sent_load(), {"week": {}, "month": {}})


def macroweek_key_date(key: str) -> str:
    """Le lundi d'une semaine, d'après son nom."""
    from engine import macroweek
    for d in range(0, 800):
        t = T0 // DAY * DAY + (30 - d) * DAY
        if macroweek.week_start(t) == t and macroweek.week_key(t) == key:
            return card.datetime.fromtimestamp(t / 1000, card.timezone.utc).strftime("%Y-%m-%d")
    raise KeyError(key)


if __name__ == "__main__":
    unittest.main()
