"""V68 : six défauts corrigés. 1) le journal suit exactement la règle mesurée (ici celle des divergences, que les fiches d'avant la V72 gardent) ; 2) une idée
en retard part au prix du moment, ou pas du tout (V72 : test_v72_bureau.py) ; 3) une idée n'est comptée qu'une fois reçue sur Telegram, et aucun message ne se perd ; 4) les poches de liquidation se créent en continu, même quand
l'intérêt ouvert arrive en retard ; 5) une panne de l'intérêt ouvert ne fige plus les bougies ; 6) la mise à jour n'installe jamais plus ancien."""
from __future__ import annotations
import io
import json
import random
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import service as service_mod
from alerts import journal
from alerts.notifier import TelegramNotifier
from alerts.rules import AlertEngine
from alerts.trades import TradeDesk, plan_end, r_of
from config import Config
from data.simulated import SimulatedSource
from engine import fine
from engine import flowstrat as fs
from engine.liqmap import LiqMapKeeper
from engine.liquidity import LIQ_GRID, LiqEngine
from server import API_LEVEL, VERSION, App
from tests.anciennes import Phone, divergence, idea, put
from tests.idees_v72 import swing_idea
from tests.test_signals import BANNED
from tests.test_updater import BASE_FILES, TOKEN, FakeGitHub, install_v1
from updater import Updater, UpdateError, version_key, version_of

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
M5 = 300_000
H = 3_600_000
DAY = 24 * H
T0 = 1_790_000_000_000 // DAY * DAY                     # clôture journalière (00:00 UTC) du signal
OFF = "URLError: <urlopen error timed out>"


def path(points, start=T0, first=100.0, wick=0.0):
    """points : [(prix, nombre de bougies 5 min)] -> bougies (t, haut, bas, clôture) en ligne droite d'un prix au suivant."""
    out, t, p = [], start, first
    for goal, n in points:
        a = p
        for k in range(n):
            c = a + (goal - a) * (k + 1) / n
            out.append((t, max(p, c) + wick, min(p, c) - wick, c))
            t, p = t + M5, c
    return out


class DeskCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(source="binance", data_dir=self.tmp.name, signal_direction="both")
        self.n, self.logs, self.cs = Phone(), [], []
        self.desk = self.make()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self):
        return TradeDesk(self.cfg, self.n, log=self.logs.append, candles=lambda sym, since: ([c for c in self.cs if c[0] >= since - M5], M5))

    def send(self, side="long"):
        """Une divergence journalière partie à la clôture de son signal, telle que la V71 l'écrivait."""
        i = divergence(side, T0)
        return put(self.desk, i, T0), i

    def live(self, cs, step=3):
        """Fait vivre le terminal bougie après bougie, comme en vrai (la bougie en cours est lue plusieurs fois)."""
        for k in range(0, len(cs), step):
            self.desk.track("BTCUSDT", cs[max(0, k - 2):k + step], cs[min(len(cs), k + step) - 1][0] + M5)


# ---------------------------------------------------------------- défaut 1 : le journal suit la règle mesurée


class MeasuredRuleTests(DeskCase):
    def test_whole_position_exits_at_the_target(self):
        tr, i = self.send()
        self.assertEqual((tr["v"], tr["tf"], tr["signalT"], tr["until"]), (3, "1d", T0, T0 + 240 * H))
        self.live(path([(i["tp1"] + 0.5, 60), (99.0, 60)]))                                        # touche l'objectif, puis revient sous l'entrée
        self.assertEqual((tr["status"], tr["result"]), ("closed", "tp"))
        self.assertEqual(r_of(tr), 3.0)                                                            # avant : 1,5 (moitié encaissée, reste sorti à l'entrée)
        self.assertEqual(len(self.n.sent), 1)
        self.assertIn("🏁 Objectif atteint", self.n.sent[-1])
        self.assertIn("Toute la position sort ici : gain d'environ 3,00 fois le risque", self.n.sent[-1])
        self.assertEqual((self.desk.stats()["tp"], self.desk.stats()["r"]), (1, 3.0))

    def test_exit_at_market_after_ten_days_not_seven(self):
        tr, i = self.send()
        cs = path([(101.0, 12 * 24 * 8), (103.0, 12 * 24 * 3)])                                    # ni stop ni objectif pendant 11 jours
        week = [c for c in cs if c[0] < T0 + 8 * DAY]
        self.desk.track("BTCUSDT", week, week[-1][0] + M5)
        self.assertEqual(tr["status"], "active")                                                   # avant : « suivi arrêté après 7 jours », non compté
        rest = [c for c in cs if c[0] >= T0 + 8 * DAY - 2 * M5]
        self.live(rest)
        last = [c for c in cs if c[0] < T0 + 240 * H][-1]
        self.assertEqual((tr["result"], tr["endAt"], tr["exitPx"]), ("timeout", T0 + 240 * H, last[3]))
        self.assertAlmostEqual(r_of(tr), (last[3] - 100.0) / (100.0 - i["stop"]))
        self.assertIn("⌛ Fin de la durée prévue · BTCUSDT achat : 10 jours sans toucher ni le stop ni l'objectif", self.n.sent[-1])
        self.assertIn("ferme la position au prix du marché", self.n.sent[-1])
        self.assertEqual(journal.outcome(tr), "win")
        self.assertEqual(journal.summary(self.desk.trades)["decided"], 1)

    def test_same_result_as_the_measure_on_random_paths(self):
        """La preuve : sur des chemins au hasard, le journal donne le même résultat que la fonction de la mesure (engine/vwapstrat.simulate_v)."""
        seen = set()
        for seed in range(80):
            rnd = random.Random(seed)
            side = "long" if seed % 2 else "short"
            self.desk.trades, self.n.sent = [], []
            tr, i = self.send(side)
            vol = rnd.choice((0.05, 0.12, 0.3))
            b, cs, p = fine.Bars(M5), [], 100.0
            for k in range(12 * 24 * 10 + 6):
                c = p + rnd.gauss(0, vol)
                h, l = max(p, c) + abs(rnd.gauss(0, vol / 2)), min(p, c) - abs(rnd.gauss(0, vol / 2))
                b.append(T0 + k * M5, p, h, l, c, 1.0, 0.0)
                cs.append((T0 + k * M5, h, l, c))
                p = c
            m = fs.play(b.build_cum(), T0, 1 if side == "long" else -1, "marché", 100.0, i["stop"], i["tp1"], 24, fs.HOLD["1d"])
            self.live(cs, step=1 if seed < 4 else rnd.choice((25, 90, 500)))                       # allumé en continu, ou éteint pendant de longues heures
            self.assertEqual(tr["result"], m["result"], seed)
            self.assertAlmostEqual(r_of(tr), max(m["r_gross"], -1.0), delta=0.01, msg=str(seed))
            self.assertEqual(tr["endAt"] if tr["result"] == "timeout" else tr["endAt"] + M5, m["exit_t"], seed)
            seen.add(tr["result"])
        self.assertEqual(seen, {"tp", "stop", "timeout"})

    def test_entry_candle_and_order_inside_a_candle(self):
        tr, i = self.send()
        up, dn = i["tp1"], i["stop"]
        self.desk.track("BTCUSDT", [(T0, up + 1, 99.9, 100.0)], T0 + M5)                           # objectif dans la bougie de l'entrée : pas compté
        self.assertEqual(tr["status"], "active")
        self.desk.track("BTCUSDT", [(T0, up + 1, 99.9, 100.0), (T0 + M5, up + 1, dn - 1, 100.0)], T0 + 2 * M5)
        self.assertEqual((tr["result"], r_of(tr)), ("stop", -1.0))                                 # les deux dans la même bougie : stop d'abord
        self.desk.trades = []
        tr, i = self.send("short")
        self.desk.track("BTCUSDT", [(T0, i["stop"] + 0.1, 99.0, 100.0)], T0 + M5)                  # stop dans la bougie de l'entrée : compté
        self.assertEqual(tr["result"], "stop")

    def test_terminal_off_at_the_planned_end(self):
        tr, i = self.send()
        cs = path([(103.0, 12 * 24 * 10), (i["tp1"] + 2, 12 * 24)])                                # l'objectif n'est touché qu'après la fin prévue
        self.desk.track("BTCUSDT", cs, cs[-1][0] + M5)                                             # rallumé un jour après la fin
        self.assertEqual(tr["result"], "timeout")
        self.assertAlmostEqual(tr["exitPx"], 103.0)
        self.assertIn("Le terminal ne tournait pas à ce moment-là", self.n.sent[-1])
        self.assertIn("ferme-la au prix du moment", self.n.sent[-1])

    def test_missing_candles_are_waited_for_then_never_invented(self):
        tr, i = self.send()
        late = path([(100.5, 24)], start=T0 + 30 * DAY)
        self.desk.track("BTCUSDT", late, late[-1][0] + M5)                                         # les bougies plus anciennes peuvent encore arriver
        self.assertEqual(tr["status"], "active")
        late = path([(100.5, 24)], start=T0 + 75 * DAY)
        self.desk.track("BTCUSDT", late, late[-1][0] + M5)
        self.assertEqual((tr["result"], r_of(tr)), ("nodata", None))
        s = journal.summary(self.desk.trades)
        self.assertEqual((s["decided"], s["uncounted"], s["r"]), (0, 1, 0))

    def test_story_tells_the_measured_rule_in_plain_words(self):
        i = divergence(t=T0)
        for points, res in (([(i["tp1"] + 1, 90)], "tp"), ([(i["stop"] - 1, 60)], "stop"), ([(101.0, 12 * 24 * 10 + 3)], "timeout")):
            self.desk.trades = []
            tr, i = self.send()
            self.live(path(points), step=40)
            self.assertEqual(tr["result"], res)
            st = journal.story(tr, lev=10)
            txt = " ".join(x if isinstance(x, str) else x["text"] for v in st.values() for x in v)
            self.assertIn("toute la position sort là", txt)
            self.assertIn("10 jours après la clôture du signal", txt)
            for bad in ("objectif 1", "moitié", "7 jours", " R ", "TP", " h "):
                self.assertNotIn(bad, txt + " ")
            self.assertIsNone(BANNED.search(txt))
            for row in self.desk.history(T0 + 12 * DAY, lev=10)["trades"]:
                self.assertTrue(row["solo"])
                json.dumps(row)
            rows = [(t, c, h, l, c) for t, h, l, c in path(points + [(108.0, 200)])]
            p = journal.path(tr, rows, M5, T0 + 14 * DAY)
            self.assertIn(p["events"][-1]["kind"], ("end", "best", "worst"))
            self.assertEqual(len(p["after"]), 1)

    def test_pages_describe_the_rule(self):
        """V72 : la page Idées et les réglages disent la règle du moment ; les mots des fiches d'avant existent toujours."""
        ideas, page, viz = ((WEB / f).read_text(encoding="utf-8") for f in ("ideas.js", "index.html", "viz.js"))
        self.assertIn("Stop à 1,5 fois l\\'amplitude d\\'une journée. La moitié sort à 1 fois le risque et le stop remonte à l\\'entrée ; le reste vise 2 fois. Tout est fermé au bout de 14 jours.", ideas)
        self.assertIn("de 3 jours à 2 semaines", page)
        for k in ("tp:", "tp2:", "tp1_be:", "timeout:", "late:", "nodata:"):
            self.assertIn(k, viz)


class OldRecordTests(DeskCase):
    """Fiches écrites avant la V68 : leur suivi est refait avec la règle mesurée, l'ancien résultat et l'ancien journal sont gardés."""

    def old(self, **kw):
        """Une fiche telle que la V67 l'écrivait (sans unité de temps ni heure du signal), envoyée 20 minutes après la clôture."""
        i = divergence(t=T0)
        t = {"id": "BTCUSDT-1", "key": i["key"], "symbol": "BTCUSDT", "side": "long", "kind": "divergence", "created": T0 + 4 * M5, "score": 85.0, "entry": 100.0,
             "entryType": "marché", "stop": i["stop"], "tp1": i["tp1"], "tp2": None, "rr1": 3.0, "rr2": None, "atr": 2.0, "zone": i["zone"], "validUntil": T0 + 4 * M5 + DAY,
             "status": "active", "result": None, "checked": T0 + 4 * M5, "filledAt": T0 + 4 * M5, "closedAt": None, "n": 1, "title": "x", "v": 2, "px0": 100.1,
             "validHours": 24, "sent": True, "text": "x"}
        t.update(kw)
        return t

    def load(self, *ts):
        f = Path(self.tmp.name) / "trades.json"
        f.write_text(json.dumps(list(ts)), encoding="utf-8")
        self.desk = self.make()
        return self.desk.trades

    def test_half_at_the_target_becomes_the_whole_position(self):
        i = divergence(t=T0)
        cs = path([(i["tp1"] + 1, 60), (99.0, 60), (100.0, 60)])
        t, = self.load(self.old(status="closed", result="tp1_be", tp1At=T0 + 50 * M5, endAt=T0 + 90 * M5, closedAt=T0 + 90 * M5))
        self.assertTrue(self.desk.outdated(t))
        self.assertEqual(self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5), 1)
        self.assertEqual((t["result"], r_of(t), t["until"]), ("tp", 3.0, T0 + 240 * H))
        self.assertEqual((t["was"]["result"], t["was"]["r"]), ("tp1_be", 1.5))
        self.assertEqual(self.n.sent, [])                                                         # une idée terminée reste terminée : aucun message
        self.assertFalse(self.desk.outdated(t))
        self.assertEqual(self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5), 0)
        before = json.loads((Path(self.tmp.name) / "trades.avant-v68.json").read_text(encoding="utf-8"))
        self.assertEqual(before[0]["result"], "tp1_be")                                            # le journal d'avant est gardé tel quel
        facts = " ".join(journal.story(t)["facts"])
        self.assertIn("Avant la version 68, le journal la notait « objectif 1 atteint puis sortie à l'équilibre » (+1,50 fois le risque)", facts)

    def test_half_open_position_is_closed_and_said_so(self):
        i = divergence(t=T0)
        cs = path([(i["tp1"] + 1, 60), (103.0, 60)])
        t, = self.load(self.old(status="tp1", tp1At=T0 + 50 * M5, checked=cs[-1][0]))
        self.desk.track("BTCUSDT", cs, cs[-1][0] + M5)                                             # pas touchée tant que son suivi n'est pas refait
        self.assertEqual(t["status"], "tp1")
        self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5)
        self.assertEqual((t["status"], t["result"]), ("closed", "tp"))
        self.assertEqual(len(self.n.sent), 1)
        self.assertIn("Le suivi applique maintenant la règle exacte de la mesure", self.n.sent[0])

    def test_follow_up_stopped_after_seven_days_resumes_until_ten(self):
        cs = path([(101.0, 12 * 24 * 8)])
        gone = dict(status="closed", result="expired_active", endAt=T0 + 7 * DAY, closedAt=T0 + 7 * DAY, exitPx=100.9)
        t, = self.load(self.old(**gone))
        self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5)                                          # au 8e jour : la règle mesurée court encore
        self.assertEqual((t["status"], t["result"]), ("active", None))
        self.assertIn("▶ Suivi repris", self.n.sent[-1])
        self.n.sent = []
        cs = path([(101.0, 12 * 24 * 12)])
        t, = self.load(self.old(**gone))
        self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5)                                          # au 12e jour : terminée au prix du 10e jour
        self.assertEqual((t["result"], t["endAt"]), ("timeout", T0 + 240 * H))
        self.assertAlmostEqual(r_of(t), (t["exitPx"] - 100.0) / (100.0 - t["stop"]))
        self.assertEqual(self.n.sent, [])

    def test_idea_sent_after_its_stop_was_already_touched_is_not_counted(self):
        i = divergence(t=T0)
        cs = path([(i["stop"] - 0.5, 20), (101.0, 40), (i["tp1"] + 1, 60)])                         # stop touché, puis envoi 2 h après la clôture, puis objectif
        t, = self.load(self.old(created=T0 + 26 * M5, filledAt=T0 + 26 * M5, checked=T0 + 26 * M5, status="closed", result="tp1_be"))
        self.desk.backfill("BTCUSDT", cs, cs[-1][0] + M5)
        self.assertEqual((t["result"], t["lateHit"], r_of(t)), ("late", "stop", None))
        self.assertEqual(journal.summary(self.desk.trades)["uncounted"], 1)
        self.assertIn("le prix avait déjà touché le stop", " ".join(journal.story(t)["result"]))

    def test_candles_gone_keeps_what_is_known(self):
        now = T0 + 90 * DAY
        cs = path([(100.0, 24)], start=now - 2 * H)
        base = self.old()
        ts = self.load({**base, "id": "a", "status": "closed", "result": "tp1_be", "tp1At": T0 + 5 * H, "endAt": T0 + 9 * H},
                       {**base, "id": "b", "status": "closed", "result": "stop", "endAt": T0 + 9 * H},
                       {**base, "id": "c", "status": "closed", "result": "expired_active", "endAt": T0 + 7 * DAY, "exitPx": 103.0})
        self.assertEqual(self.desk.backfill("BTCUSDT", cs, now), 3)
        self.assertEqual([(t["result"], r_of(t)) for t in ts], [("tp", 3.0), ("stop", -1.0), ("nodata", None)])
        self.assertEqual(ts[0]["endAt"], T0 + 5 * H)

    def test_old_two_target_ideas_keep_their_rule(self):
        tr = put(self.desk, idea(etype="marché"), T0)
        self.assertEqual((tr["v"], plan_end(tr)), (2, None))
        self.desk.track("BTCUSDT", path([(104.5, 30), (99.0, 30)]), T0 + 60 * M5)
        self.assertEqual((tr["result"], r_of(tr)), ("tp1_be", 1.0))


# ---------------------------------------------------------------- défaut 3 : Telegram injoignable


class TelegramTests(DeskCase):
    def test_telegram_wait_time_is_respected(self):
        body = json.dumps({"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 95", "parameters": {"retry_after": 95}}).encode()
        tn = TelegramNotifier("1:a", "2")
        with mock.patch.object(tn, "_call", side_effect=urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(body))):
            ok, detail = tn.send("x")
        self.assertFalse(ok)
        x = swing_idea(t=T0)
        self.cs, self.n.down = path([(100.0, 6)]), detail
        self.desk.run_cycle([x], {}, T0 + 60_000)
        self.n.down = None
        self.desk.run_cycle([x], {}, T0 + 60_000 + 94_000)
        self.assertEqual(self.n.tries, 1)
        self.assertEqual(len(self.desk.run_cycle([x], {}, T0 + 60_000 + 97_000)), 1)

    def test_follow_up_waits_in_order_and_survives_a_restart(self):
        tr, i = self.send()
        self.n.sent, self.n.down = [], OFF
        cs = path([(i["tp1"] + 1, 60)])
        self.desk.track("BTCUSDT", cs, cs[-1][0] + M5)                                             # objectif atteint pendant la panne
        self.assertEqual((tr["result"], self.n.sent, len(self.desk.outbox)), ("tp", [], 1))
        self.desk = self.make()                                                                   # terminal redémarré : le message est toujours là
        self.assertEqual(len(self.desk.outbox), 1)
        self.desk.flush(cs[-1][0] + M5 + 60_000)
        self.assertEqual(self.n.sent, [])
        self.n.down = None
        self.desk._send(self.desk.trades[0], "message suivant", "trade-suivi", cs[-1][0] + 3 * H)   # un nouveau message ne double pas l'ancien
        self.assertEqual(self.n.sent, [])
        self.assertEqual(self.desk.flush(cs[-1][0] + M5 + 3 * H), 2)
        self.assertTrue(self.n.sent[0].startswith("⏰ Message en retard de 3 heures (Telegram ne répondait pas)\n🏁 Objectif atteint"))
        self.assertIn("message suivant", self.n.sent[1])
        self.assertEqual(self.desk.flush(cs[-1][0] + M5 + 4 * H), 0)
        self.assertEqual(json.loads(self.desk.out_file.read_text(encoding="utf-8")), [])

    def test_half_received_idea_is_completed_never_repeated(self):
        long_ = "\n".join(["Idée"] + [f"  • fait {k} : " + "texte long " * 12 for k in range(40)] + ["FIN"])
        self.desk.compose = lambda tr, now: (None, "", long_)
        self.cs = path([(100.0, 6)])
        self.n.down, self.n.limit = OFF, 1                                                        # la première partie passe, la deuxième non
        tr = self.desk.run_cycle([swing_idea(t=T0)], {}, T0 + 60_000)[0]
        self.assertEqual((tr["sent"], len(self.n.sent), self.desk.pace(T0 + 60_000)["sent"]), (False, 1, 1))
        first = self.n.sent[0]
        self.n.down = None
        self.desk.run_cycle([], {}, T0 + 120_000)
        self.assertTrue(tr["sent"])
        self.assertEqual(self.n.sent.count(first), 1)
        self.assertTrue(self.n.sent[1].startswith("(suite 2/"))
        self.assertTrue(self.n.sent[-1].endswith("FIN"))

    def test_a_refused_message_does_not_block_the_others(self):
        tr, i = self.send()
        self.n.sent, t = [], T0 + H
        self.n.down = "HTTP 400 : Bad Request: message is too long"
        self.desk._send(tr, "refusé", "trade-suivi", t)
        for k in range(1, 80):
            self.desk.flush(t + k * 60_000)
        self.assertEqual(self.desk.outbox, [])
        self.n.down = None
        self.assertTrue(self.desk._send(tr, "suivant", "trade-suivi", t + 2 * H))
        self.assertEqual(self.n.sent, ["suivant"])


# ---------------------------------------------------------------- défauts 4 et 5 : l'intérêt ouvert arrive en retard, ou plus du tout


class LiveSource(SimulatedSource):
    """Le marché simulé vu en direct : rien de futur, chaque relevé d'intérêt ouvert publié `delay` ms après la fin de sa bougie ; `broken` : panne."""

    def __init__(self, end, delay=120_000):
        super().__init__(end)
        self.delay, self.broken, self.tries = delay, False, 0
        self._gen("BTCUSDT")

    def candles(self, s, i, a, b):
        return super().candles(s, i, a, min(b, self.now_ms()))

    def open_interest(self, s, p, a, b):
        self.tries += 1
        if self.broken:
            raise RuntimeError("HTTP 503")
        return [(t, v) for t, v in super().open_interest(s, p, a, b) if t + self.delay <= self.now_ms()]


class LateOpenInterestTests(unittest.TestCase):
    END = 1_704_067_200_000 + 60 * DAY + 137_000

    def live(self, src, hours):
        """Un terminal lancé `hours` heures avant la fin : service (une paire) et carte des liquidations, sans le contexte ni les statistiques."""
        self.src, self.t = src, self.END - hours * H
        src.set_now(self.t)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sv = service_mod.Service(src, Config(source="simulated", symbols=("BTCUSDT",), data_dir=self.tmp.name))
        self.sv.schedule_stats = self.sv.schedule_external = lambda: None
        self.m = self.sv.markets["BTCUSDT"]
        self.m.store.refresh_context = lambda: None
        self.sv.refresh_all()
        self.map = LiqMapKeeper("BTCUSDT", lambda: self.m, days=60, now=lambda: src.now_ms() / 1000)
        self.map.step()

    def run_for(self, ms, step=30_000):
        end = self.t + ms
        while self.t < end:
            self.t = min(end, self.t + step)
            self.src.set_now(self.t)
            self.sv.refresh_all()
            self.map.step()

    def replay(self):
        """Ce que donnerait le même historique lu d'un trait, tout l'intérêt ouvert étant connu (la référence : un redémarrage)."""
        e, s = LiqEngine(), self.m.store
        for k in s.m5:
            if k.t + M5 <= self.t:
                if k.t <= s.oi_t[-1]:
                    e.step(s.oi.get(k.t), k.h, k.l, k.c, k.v, k.tb if k.tb > 0 else None, k.t + M5)
                else:
                    e.touch(k.h, k.l, k.t + M5)
        return e

    def assert_same_pools(self):
        a, b = self.m.liq, self.replay()
        for x, y in zip(a.totals() + (a.oi_last, a.taker_steps, a.steps), b.totals() + (b.oi_last, b.taker_steps, b.steps)):
            self.assertAlmostEqual(x, y, places=4)
        self.assertEqual([(e["t"], e["side"], round(e["frac"], 6)) for e in a.events], [(e["t"], e["side"], round(e["frac"], 6)) for e in b.events])
        self.assertEqual([s[0] for s in a.snaps], [s[0] for s in b.snaps])
        self.assertAlmostEqual(sum(a.snaps[-1][1].values()), sum(b.snaps[-1][1].values()), places=4)

    def test_pools_keep_growing_while_the_terminal_runs(self):
        for delay in (0, 120_000, 430_000):                                                       # à l'heure, 2 minutes, plus d'une bougie de retard
            self.live(LiveSource(self.END, delay), 4)
            before, since = self.m.liq.taker_steps, self.map.map.eng.taker_steps
            self.run_for(4 * H, step=60_000)
            self.assertGreater(self.m.liq.taker_steps, before + 10, delay)                         # avant : 0 création, à jamais
            self.assert_same_pools()
            fresh = LiqMapKeeper("BTCUSDT", lambda: self.m, days=60, now=lambda: self.src.now_ms() / 1000)
            fresh.step()
            self.assertEqual(self.map.map.eng.taker_steps, fresh.map.eng.taker_steps)
            self.assertGreater(self.map.map.eng.taker_steps, since)
            for x, y in zip(self.map.map.eng.totals(), fresh.map.eng.totals()):
                self.assertAlmostEqual(x, y, places=3)

    def test_touched_levels_go_out_at_the_close_without_waiting(self):
        a, b, rnd, px, oi = LiqEngine(), LiqEngine(), random.Random(3), 100.0, 1000.0
        for k in range(600):
            px, oi = px * (1 + rnd.gauss(0, 0.003)), oi * (1 + rnd.gauss(0.0005, 0.004))
            c = (px * 1.002, px * 0.998, px, 10.0, 5.0 + rnd.random())
            a.step(oi, *c, T0 + k * M5)
            hits = b.touch(c[0], c[1], T0 + k * M5)
            self.assertFalse(b.lact and LIQ_GRID.price(b.lact[-1]) >= c[1])                        # déjà éteints, avant l'intérêt ouvert de la bougie
            self.assertFalse(b.sact and LIQ_GRID.price(b.sact[0]) <= c[0])
            b.grow(oi, *c, hits)
        self.assertEqual((a.totals(), a.events, a.snaps[-1]), (b.totals(), b.events, b.snaps[-1]))
        self.assertTrue(a.events)

    def test_outage_no_longer_freezes_the_candles(self):
        self.live(LiveSource(self.END), 6)
        self.run_for(H)
        self.src.broken, tries = True, self.src.tries
        self.run_for(3 * H)
        s = self.m.store
        self.assertLess(self.t - s.m5[-1].t, M5)                                                  # avant : figées depuis 3 heures
        self.assertLess(self.t - s.h1[-1].t, H)
        self.assertGreater(self.t - s.oi_t[-1], 3 * H)
        self.assertLess(self.src.tries - tries, 45)                                               # redemandé de plus en plus rarement (360 passages)
        self.assertIn("HTTP 503", self.sv.errors["intérêt ouvert BTCUSDT"])
        self.assertNotIn("BTCUSDT", self.sv.errors)
        c = self.m.context()
        self.assertIn("intérêt ouvert", c["errors"])
        self.assertIsNone(c["oi"]["d4h"])                                                          # rien de faux : ni variation, ni régime sur de vieux relevés
        self.assertNotIn("regime", c)
        self.assertFalse(c["squeeze"]["hasOi"])
        st = self.m.state("1h")
        self.assertTrue(st["zones"])
        n = self.m.liq.taker_steps
        self.src.broken = False
        self.run_for(6 * 60_000)                                                                  # 5 minutes de pause au plus avant le nouvel essai
        self.assertEqual((s.oi_error, [k for k in self.sv.errors]), (None, []))
        self.assertEqual([t for t in range(s.oi_t[0], s.oi_t[-1], M5) if t not in s.oi], [])       # le trou s'est rempli tout seul
        self.assertGreater(self.m.liq.taker_steps, n)
        self.assert_same_pools()
        self.assertIn("regime", self.m.context())
        self.assertFalse(self.map._found_oi())                                                    # la carte aussi a été rejouée
        fresh = LiqMapKeeper("BTCUSDT", lambda: self.m, days=60, now=lambda: self.src.now_ms() / 1000)
        fresh.step()
        self.assertEqual(self.map.map.eng.totals(), fresh.map.eng.totals())

    def test_start_during_an_outage(self):
        src = LiveSource(self.END)
        src.broken = True
        self.live(src, 1)
        self.assertTrue(self.m.ready)                                                             # avant : aucune donnée affichée
        self.assertTrue(self.m.state("1h")["levels"])
        self.assertEqual(self.m.liq.totals(), (0.0, 0.0))
        src.broken = False
        self.run_for(60_000)
        self.assertGreater(self.m.liq.totals()[0], 0)
        self.assert_same_pools()

    def test_old_sweep_found_after_an_outage_is_not_an_alert(self):
        n = Phone()
        with tempfile.TemporaryDirectory() as d:
            eng = AlertEngine(Config(data_dir=d, alert_mode="all"), n)
            st = {"symbol": "BTCUSDT", "price": 100.0, "now": T0, "sweeps": {"stats": {}, "recent": []}}
            eng.sweep_alerts(st, True)
            ev = lambda late: {"t": T0 - late, "side": "long", "price": 99.0, "frac": 0.5}
            st["sweeps"]["recent"] = [ev(2 * H)]
            self.assertEqual(eng.sweep_alerts(st, False), [])
            st["sweeps"]["recent"] = [ev(M5), ev(2 * H)]
            self.assertEqual(len(eng.sweep_alerts(st, False)), 1)


# ---------------------------------------------------------------- défaut 6 : la mise à jour ne recule jamais
def release(version, **files):
    """Fichiers d'une version du terminal ; `version` None : numéro absent."""
    line = f'VERSION = "{version}"                                # numero\n' if version else "VERSION = lire_ailleurs()\n"
    return dict(BASE_FILES, **{"server.py": "import os\n" + line, "service.py": f"Y = {version!r}\n", **files})


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.addCleanup(self.gh.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "terminal"
        self.root.mkdir()
        install_v1(self.root)
        self.gh.publish("claude/festive", "6" * 40, "2026-12-09T21:10:09Z", "V67", release("67"))
        self.gh.publish("main", "2" * 40, "2026-10-17T10:00:00Z", "V25.3", release("25.3"))
        u = self.up()
        u.apply()
        u.mark_healthy()
        self.assertEqual(u.version(), "67")

    def up(self, branch="auto"):
        return Updater(self.root, "o/r", branch, TOKEN, api=self.gh.url, smoke=False, timeout=10)

    def test_version_numbers(self):
        self.assertEqual(version_of((ROOT / "server.py").read_text(encoding="utf-8")), VERSION)      # le vrai fichier doit rester lisible par les mises à jour
        self.assertGreaterEqual((int(VERSION), API_LEVEL), (68, 68))
        ks = [version_key(v) for v in (None, "9", "17.1", "25", "25.3", "67", "68", "68.1", "100")]
        self.assertEqual(ks, sorted(ks))
        self.assertIsNone(version_of("# VERSION = \"12\"\nAPI_VERSION = \"3\"\n"))

    def test_commit_on_an_old_branch_never_brings_the_old_version_back(self):
        self.gh.publish("main", "3" * 40, "2026-12-23T09:00:00Z", "petite retouche du README", release("25.3"))
        r = self.up().check()
        self.assertEqual((r["newer"], r["latest"]["branch"], r["latest"]["version"]), (False, "claude/festive", "67"))       # avant : V25.3 installée
        self.gh.publish("claude/neuve", "8" * 40, "2026-12-22T08:00:00Z", "V68", release("68"))
        r = self.up().check()                                                                     # plus haute, même si main a bougé après elle
        self.assertEqual((r["newer"], r["latest"]["version"]), (True, "68"))
        self.up().apply(r["latest"])
        self.assertEqual(self.up().version(), "68")
        first = self.gh.api_calls
        self.assertFalse(self.up().check()["newer"])
        self.assertEqual(self.gh.api_calls - first, 1)                                            # toujours une seule requête quand rien n'a changé

    def test_followed_branch_with_an_older_version_is_refused_and_explained(self):
        self.gh.publish("main", "3" * 40, "2026-12-23T09:00:00Z", "retouche", release("25.3"))
        r = self.up("main").check()
        self.assertEqual((r["newer"], r["why"]), (False, "older"))
        self.assertIn("(V25.3) est plus ancienne que la tienne (V67)", r["note"])
        self.assertIn("écris « auto »", r["note"])
        with self.assertRaises(UpdateError) as e:                                                 # dernier garde-fou : les fichiers téléchargés
            self.up().apply({"sha": "3" * 40})
        self.assertIn("plus ancienne que la tienne", str(e.exception))
        self.assertEqual((self.up().version(), (self.root / "service.py").read_text()), ("67", "Y = '67'\n"))
        self.assertEqual(self.up().state()["sha"], "6" * 40)

    def test_same_version_follows_the_dates_and_unreadable_is_refused(self):
        self.gh.publish("claude/b", "4" * 40, "2026-12-01T09:00:00Z", "V67 d'avant", release("67"))
        self.assertEqual(self.up("claude/b").check()["why"], "older")
        self.gh.publish("claude/b", "5" * 40, "2026-12-12T09:00:00Z", "V67 corrigée", release("67", **{"engine/a.py": "A = 2\n"}))
        self.assertEqual((self.up().check()["newer"], self.up().latest()["sha"]), (True, "5" * 40))
        self.gh.publish("claude/b", "7" * 40, "2026-12-13T09:00:00Z", "numéro perdu", release(None))
        self.assertEqual(self.up("claude/b").check()["why"], "unreadable")
        self.assertEqual(self.up().latest()["sha"], "6" * 40)
        self.gh.publish("claude/c", "9" * 40, "2026-12-14T09:00:00Z", "autre projet", None)
        self.assertEqual(self.up("claude/c").check()["why"], "absent")

    def test_installed_by_hand_still_compares_by_version(self):
        (self.root / ".update" / "state.json").unlink()
        self.gh.publish("main", "3" * 40, "2026-12-23T09:00:00Z", "retouche", release("25.3"))
        self.assertEqual(self.up("main").check()["why"], "older")
        self.assertTrue(self.up().check()["newer"])                                               # même version : à comparer, comme avant
        self.assertFalse(self.up().apply()["restart"])                                            # identique : rien à redémarrer

    def test_version_that_crashed_is_not_installed_again_by_itself(self):
        self.gh.publish("claude/neuve", "b" * 40, "2026-12-22T08:00:00Z", "V68 qui plante", release("68"))
        self.up().apply()
        self.assertTrue(self.up().rollback())                                                     # ce que fait run.py quand la nouvelle version plante
        self.assertEqual(self.up().version(), "67")
        for _ in range(3):
            r = self.up().check()
            self.assertEqual((r["newer"], r["why"]), (False, "crashed"))                           # avant : réinstallée, en boucle
        self.assertIn("La dernière version publiée (V68) s'est arrêtée en erreur", r["note"])
        self.gh.publish("claude/neuve", "c" * 40, "2026-12-22T10:00:00Z", "V68 réparée", release("68", **{"engine/a.py": "A = 3\n"}))
        self.assertTrue(self.up().check()["newer"])

    def test_github_outage_is_not_remembered_as_a_branch_without_terminal(self):
        self.gh.publish("claude/neuve", "8" * 40, "2026-12-22T08:00:00Z", "V68", release("68"))
        self.gh.broken = True
        with self.assertRaises(UpdateError):
            self.up().check()
        self.gh.broken = False
        self.assertEqual(self.up().check()["latest"]["version"], "68")

    def test_server_keeps_the_crashed_version_aside_until_you_click(self):
        self.gh.publish("claude/neuve", "b" * 40, "2026-12-22T08:00:00Z", "V68 qui plante", release("68"))
        self.up().apply()
        self.up().rollback()
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=str(Path(self.tmp.name) / "data"), port=0, update_token=TOKEN)
        app = App(cfg, env_path=Path(self.tmp.name) / ".env", make_source=lambda c: SimulatedSource(now_ms=T0), make_hub=lambda c, s: None,
                  make_updater=lambda c: self.up(c.update_branch))
        r = app.update_check()                                                                    # vérification automatique
        self.assertEqual((r["state"], r["newer"], r["installed"]["version"]), ("dernière version mise de côté", False, "67"))
        self.assertIn("Installer maintenant", r["note"])
        self.assertIsNone(r["result"])
        r = app.update_check(install=True)                                                        # « Installer maintenant »
        self.assertEqual((r["installed"]["version"], r["note"]), ("68", ""))

    def test_settings_page_explains_the_rule(self):
        app, page = (WEB / "app.js").read_text(encoding="utf-8"), (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn("esc(u.note)", app)
        self.assertIn("Une version plus ancienne que la tienne n'est jamais installée.", page)
        self.assertIn("la branche qui porte la version la plus haute", page)


if __name__ == "__main__":
    unittest.main()
