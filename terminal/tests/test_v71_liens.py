"""V71, cinquième partie : le flux d'options relié au reste du terminal : alerte Telegram, assistant, contrôle des données, adresses de la page, réglages,
gamma mesuré dans le service. Et toujours : si le lecteur d'options manque ou tombe en panne, tout le reste marche comme avant."""
from __future__ import annotations
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import server
from alerts import optalert as oa
from alerts import terminaltools as TT
from config import Config, load_config
from data import checkup
from data.simulated import SimulatedSource
from engine import optview as ov
from tests.test_v71 import DAY, HOUR, NOW, Bourse, ms, nom
from tests.test_v71_carnet import marche
from tests.test_v71_page import marche_btc, tout_connu, vue

MIN = 60_000


class Facteur:
    """Telegram inventé."""

    def __init__(self, ok=True):
        self.ok, self.sent = ok, []

    def send(self, text):
        if isinstance(self.ok, Exception):
            raise self.ok
        if self.ok:
            self.sent.append(text)
        return self.ok, "" if self.ok else "HTTP 500"


class AlertTest(unittest.TestCase):
    """Deux événements rares, coupés au départ, jamais un conseil."""

    def setUp(self):
        self.b = Bourse()
        self.v = vue(self.b)
        self.cfg = SimpleNamespace(option_telegram=True, telegram_on=True)
        self.tg, self.err = Facteur(), {}
        self.a = self.make()
        self.v.f.on_big = self.a.big

    def make(self):
        return oa.OptAlerts(self.v, lambda: self.cfg, lambda: self.tg, self.err)

    def bet(self, amount=700.0, minutes=5, side=1, k=47_000, kind="P", **kw):
        """Un ordre passé, puis lu par le terminal `minutes` plus tard."""
        self.b.hit(self.b.exp[4], k, kind, side, amount, self.b.now, **kw)
        self.b.now += minutes * MIN
        self.v.f.poll_trades()

    def test_off_at_first(self):
        self.assertFalse(Config().option_telegram)
        self.cfg.option_telegram = False
        self.bet()
        self.assertEqual(self.tg.sent, [])
        self.cfg.option_telegram, self.cfg.telegram_on = True, False
        self.bet()
        self.assertEqual((self.tg.sent, self.err), ([], {}))

    def test_a_very_big_bet(self):
        self.bet()
        t, = self.tg.sent
        self.assertIn("Achat de put 47 000", t)
        self.assertIn("payés", t)
        self.assertIn("un pari à la baisse", t)
        self.assertIn("Il gagne si le Bitcoin finit sous", t)
        self.assertIn("Une information, pas un signal", t)
        self.assertNotRegex(t, r"\.\.|None|nan")
        self.assertLess(len(t), 900)

    def test_small_bets_are_silent(self):
        self.bet(amount=100.0)
        self.assertEqual(self.tg.sent, [])

    def test_two_a_day_at_most_and_never_twice_the_same(self):
        for _ in range(4):
            self.bet()
        self.assertEqual(len(self.tg.sent), 2)
        orders = self.v.desk.orders(NOW, self.b.now)
        self.a = self.make()                                             # redémarrage : le compte du jour est gardé
        self.a.big(orders)
        self.assertEqual(len(self.tg.sent), 2)
        self.b.now += DAY
        self.v.f.on_big = self.a.big
        self.bet()
        self.assertEqual(len(self.tg.sent), 3)

    def test_a_bet_read_late_is_not_news(self):
        self.bet(minutes=31)
        self.assertEqual(self.tg.sent, [])

    def test_a_hedged_bet_says_nothing_about_the_direction(self):
        self.bet(block_trade_id="B5", block_trade_leg_count=2)
        t, = self.tg.sent
        self.assertIn("ne dit rien du sens", t)
        self.assertNotIn("à la baisse", t)

    def test_refused_messages_come_back(self):
        self.tg.ok = False
        self.bet()
        self.assertIn("alerte options", self.err)
        self.a.tick()
        self.tg.ok = OSError("coupure")                                      # une panne de Telegram n'arrête jamais la lecture
        self.a.tick()
        self.assertIsNone(self.v.f.error)
        self.tg.ok = True
        self.a.tick()
        self.assertEqual((len(self.tg.sent), self.err), (1, {}))
        self.a.tick()
        self.assertEqual(len(self.tg.sent), 1)
        self.tg.ok = False
        self.bet()
        self.b.now += HOUR
        self.tg.ok = True
        self.a.tick()                                                        # trop tard : plus une nouvelle
        self.assertEqual(len(self.tg.sent), 1)

    def test_eve_of_a_huge_expiry(self):
        e = self.b.exp[1]                                                 # vendredi 25 décembre… plus un jour : samedi 8 h UTC
        for r in self.b.rows():
            if r["instrument_name"].startswith(nom(e, 47_000, "C")[:11]):
                self.b.oi[r["instrument_name"]] = 1000.0                          # 76 options × 1 000 BTC : 3,6 Md$
        self.b.now = e - 30 * HOUR
        self.v.f.poll_book(0)
        self.a.tick()
        self.assertEqual(self.tg.sent, [])                                    # trop tôt
        self.b.now = e - 22 * HOUR
        self.v.f.poll_book(0)
        self.a.tick()
        t, = self.tg.sent
        self.assertIn("Grosse échéance d'options demain", t)
        self.assertIn("Samedi 26 déc. à 9 h (heure de Paris)", t)
        self.assertIn("pile ou face", t)
        self.a.tick()
        self.make().tick()
        self.assertEqual(len(self.tg.sent), 1)                               # une seule fois, même après un redémarrage

    def test_paris_time(self):
        self.assertEqual(oa.when(ms(2026, 7, 31, 8)), "vendredi 31 juil. à 10 h")
        self.assertEqual(oa.when(ms(2026, 12, 25, 8, 30)), "vendredi 25 déc. à 9 h 30")


class LinkedTest(unittest.TestCase):
    """Le vrai serveur, avec un lecteur d'options branché sur une bourse inventée."""

    @classmethod
    def setUpClass(cls):
        cls.app = server.App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=tempfile.mkdtemp(), port=0), env_path=None, make_source=lambda c: SimulatedSource())
        cls.app.service.refresh_all()
        cls.httpd = server.serve(cls.app)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        m, now = cls.app.service.markets["BTCUSDT"], cls.app.source.now_ms()
        cls.b = Bourse(now, spot=m.price(), step=max(1, round(m.price() / 47)))
        marche(cls.b, 900, now - 22 * HOUR, now - 2000, 3)
        cls.v = vue(cls.b, market=m)
        tout_connu(cls.v, cls.b)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        self.app.options = self.app.service.options = self.v
        self.app._ind_cache.clear()

    def tearDown(self):
        self.app.options = self.app.service.options = None

    def get(self, path, body=None, token=True):
        h = {"Content-Type": "application/json", **({"X-Terminal-Token": self.app.token} if token else {})}
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=None if body is None else json.dumps(body).encode(), headers=h if body is not None else {})
        try:
            with urllib.request.urlopen(q, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_the_option_bars_do_not_recompute_the_rest(self):
        """Fenêtre « Flux d'options » ouverte : un échange lu toutes les 20 secondes ne refait que les barres d'options, pas l'intérêt ouvert ni le CVD."""
        from engine import subcharts
        n, real = [], subcharts.oi_candles
        subcharts.oi_candles = lambda *a, **k: n.append(1) or real(*a, **k)
        self.addCleanup(setattr, subcharts, "oi_candles", real)
        a = self.app.indicators("BTCUSDT", "1h", opt=True)
        self.assertEqual((len(n), len(a["optNet"]), len(a["oi"])), (1, len(a["times"]), len(a["times"])))
        self.assertTrue(a["optOk"])
        m, now = [], self.v._candles
        self.v._candles = lambda *a: m.append(1) or now(*a)
        self.addCleanup(self.v.__dict__.pop, "_candles", None)
        b = self.app.indicators("BTCUSDT", "1h", opt=True)
        self.assertEqual((len(n), len(m)), (1, 0))                             # rien de nouveau : rien n'est refait
        self.v.desk.stamp += 1                                                 # de nouveaux échanges, mêmes bougies
        c = self.app.indicators("BTCUSDT", "1h", opt=True)
        self.assertEqual((len(n), len(m), c["optNet"], b["optNet"], c["cvd"]), (1, 1, a["optNet"], a["optNet"], a["cvd"]))
        self.assertNotIn("optNet", self.app.indicators("BTCUSDT", "1h"))       # rien ne se mélange dans la copie gardée
        self.assertFalse(self.app.indicators("SOLUSDT", "1h", opt=True)["optOk"])

    def test_every_tab_answers(self):
        for part in ("flux", "paris", "niveaux", "amplitude", "echeances"):
            code, r = self.get(f"/api/options?part={part}&h=24")
            self.assertEqual((code, r["ok"], r["part"]), (200, True, part))
            self.assertTrue(r["state"]["ready"] and r["d"])
        self.assertTrue(self.v.f.open())                                      # page regardée : lecture rapprochée
        self.assertTrue(self.get("/api/options?part=graphe")[1]["d"]["cone"])
        self.assertIn("levels", self.get("/api/options?part=resume")[1]["d"])
        x = self.get(f"/api/options?part=touche&price={self.b.spot * 1.05}&t={self.b.now + 7 * DAY}")[1]["d"]
        self.assertTrue(0 < x["lived"] < 1)
        self.assertFalse(self.get("/api/options?part=xyz")[1]["ok"])

    def test_depth_needs_the_page(self):
        self.assertEqual(self.get("/api/options/depth", {"days": 730}, token=False)[0], 403)
        self.assertFalse(self.get("/api/options/depth", {"days": 730})[1]["ok"])        # archives coupées (0 jour)
        self.v.f.depth = self.v.f.base = 30
        try:
            r = self.get("/api/options/depth", {"days": 730})[1]
            self.assertEqual((r["ok"], r["state"]["depth"]), (True, 730))
            self.assertEqual(self.get("/api/options/depth", {"days": 30})[1]["state"]["depth"], 30)
        finally:
            self.v.f.depth = self.v.f.base = 0

    def test_a_failure_stays_in_its_page(self):
        with mock.patch.object(self.v, "flux", side_effect=RuntimeError("boum")):
            code, r = self.get("/api/options?part=flux")
            self.assertEqual((code, r["ok"]), (200, False))
            self.assertIn("boum", r["why"])
            self.v._memo.clear()
            self.assertIsNone(self.app.service.options_line())                       # le graphique continue sans elle
        self.v._memo.clear()
        self.assertEqual(self.get("/api/state?symbol=BTCUSDT&tf=1h")[0], 200)

    def test_a_failure_stays_in_its_pane(self):
        with mock.patch.object(self.v, "candles", side_effect=RuntimeError("boum")):
            r = self.get("/api/indicators?symbol=BTCUSDT&tf=1h&opt=1")[1]
        self.assertTrue(r["ready"] and len(r["times"]) > 100)                        # l'intérêt ouvert, le delta... sont toujours là
        self.assertEqual((r["optOk"], r["optNet"]), (False, []))
        self.assertIn("boum", self.app.service.errors.pop("options"))

    def test_the_terminal_opens_even_if_the_reader_cannot_start(self):
        """Disque refusé, fichier abîmé, module illisible : seule la page Options le dit."""
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=tempfile.mkdtemp(), port=0)
        with mock.patch.object(server, "default_options", side_effect=PermissionError("accès refusé")):
            app = server.App(cfg, make_source=lambda c: SimulatedSource(now_ms=NOW))
        self.assertIsNone(app.options)
        self.assertIsNone(app.service.options)
        app.service.refresh_all()
        self.assertTrue(app.state_page("BTCUSDT", "1h")["ready"])
        r = app.options_page("flux")
        self.assertFalse(r["ok"])
        self.assertIn("n'a pas démarré (PermissionError: accès refusé)", r["why"])
        rows = {x["id"]: x for g in checkup.gather(app, "BTCUSDT")["groups"] for x in g["rows"]}
        self.assertEqual((rows["optflow"]["state"], rows["optflow"]["error"]), ("down", "PermissionError: accès refusé"))
        self.assertIsNone(server.App(cfg, make_source=lambda c: SimulatedSource(now_ms=NOW)).options_error)

    def test_without_the_reader_everything_else_works(self):
        self.app.options = self.app.service.options = None
        self.assertEqual(self.get("/api/options?part=flux")[1], {"ok": False, "why": "le flux d'options ne se lit que sur les données réelles"})
        self.assertFalse(self.app.options_depth(730)["ok"])
        self.assertIsNone(self.app.service.gex_measured())
        self.assertIsNone(self.app.service.options_line())
        r = self.get("/api/indicators?symbol=BTCUSDT&tf=1h&opt=1")[1]
        self.assertEqual((r["optOk"], r["optNet"]), (False, []))
        json.loads(TT.TerminalTools(self.app).run("options_btc", {}))

    def test_pane_under_the_chart(self):
        r = self.get("/api/indicators?symbol=BTCUSDT&tf=1h&opt=1")[1]
        self.assertTrue(r["optOk"])
        self.assertEqual(len(r["optNet"]), len(r["times"]))
        self.assertGreater(sum(x is not None for x in r["optNet"]), 15)
        self.assertNotIn("optNet", self.get("/api/indicators?symbol=BTCUSDT&tf=1h")[1])
        self.assertFalse(self.get("/api/indicators?symbol=SOLUSDT&tf=1h&opt=1")[1]["optOk"])

    def test_market_panel_line(self):
        x = self.app.service.options_line()
        self.assertTrue(x["lo"] < self.b.spot < x["hi"])
        self.assertTrue(-1 <= x["tilt"] <= 1)
        st = self.get("/api/state?symbol=BTCUSDT&tf=1h")[1]
        self.assertEqual(st["opt"]["dir"], x["dir"])
        self.assertNotIn("opt", self.get("/api/state?symbol=SOLUSDT&tf=1h")[1])

    def test_measured_gamma_in_the_service(self):
        s = self.app.service
        g = s.gex_measured("all")
        self.assertTrue(g["all"]["measured"])
        self.assertIsNone(s.gex_measured("conv"))
        self.assertIsNone(s.gex_measured("deribit"))
        with mock.patch.object(self.v, "gex", side_effect=ValueError("x")):
            self.assertIsNone(s.gex_measured("all"))                              # la convention prend le relais

    def test_assistant(self):
        T = TT.TerminalTools(self.app)
        a = json.loads(T.run("options_btc", {}))
        self.assertEqual(sorted(k for k in a if k in ("flux", "niveaux")), ["flux", "niveaux"])
        self.assertIn("mesurées", a["niveaux"]["positions"])
        self.assertIn("pas encore assez de jours lus", a["flux"]["ce_flux_annonce_t_il_la_suite"][0])
        t = T.run("options_btc", {"parties": ["flux", "paris", "niveaux", "amplitude", "echeances"], "heures": 72})
        self.assertLessEqual(len(t), TT.LIMIT + 40)
        day = ov.od.iso((self.b.now + 5 * DAY) // DAY)
        x = json.loads(T.run("options_btc", {"prix": round(self.b.spot * 0.95), "avant_le": day}))["chances_de_toucher"]
        self.assertTrue(0 < x["en_vrai_depuis_2021_pct"] < 100)
        self.assertIn("23:59", x["avant"])                                        # jusqu'à la fin de ce jour-là, heure de Paris
        self.assertIn("erreur", json.loads(T.run("options_btc", {"prix": 1}))["chances_de_toucher"])
        self.assertIn("erreur", T.run("options_btc", {"prix": 50_000, "avant_le": "demain"}))       # date illisible : dit, sans casser la conversation

    def test_data_check(self):
        self.v.f.past.update(error=None)
        self.b.now += 3 * HOUR
        self.b.hit(self.b.exp[2], self.b.k[len(self.b.k) // 2], "C", 1, 60.0, self.b.now - 5000)
        self.v.f.poll_book(0)
        self.b.now += MIN
        self.v.f.poll_trades()
        with mock.patch.object(self.app.source, "now_ms", return_value=self.b.now):
            g = checkup.gather(self.app, "BTCUSDT")
        rows = {r["id"]: r for x in g["groups"] for r in x["rows"]}
        self.assertEqual(rows["optflow"]["state"], "ok")
        self.assertNotIn("optpast", rows)                                     # archives coupées ici : rien à surveiller
        c = next(x for x in g["checkList"] if x["id"] == "optvol")
        self.assertTrue(c["ok"], c)
        gone = self.b.trades.pop()                                          # un échange que Deribit compte et que le terminal n'a pas
        self.v._vol = (0, 0.0, 0.0)
        with mock.patch.object(self.v.desk, "by_name", return_value={}):
            with mock.patch.object(self.app.source, "now_ms", return_value=self.b.now):
                g = checkup.gather(self.app, "BTCUSDT")
        self.assertFalse(next(x for x in g["checkList"] if x["id"] == "optvol")["ok"])
        self.b.trades.append(gone)
        self.v._vol = (0, 0.0, 0.0)
        self.assertNotIn("optflow", json.dumps(checkup.gather(self.app, "SOLUSDT")))


class SettingsTest(unittest.TestCase):
    def test_from_the_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            for text, want in (("", (30, True, False)), ("TERMINAL_OPTIONS_DAYS=5000\nTERMINAL_OPTIONS_IBIT=0\nTERMINAL_OPTION_TELEGRAM=1\n", (760, False, True)), ("TERMINAL_OPTIONS_DAYS=0\n", (0, True, False))):
                p.write_text(text, encoding="utf-8")
                with mock.patch.dict("os.environ", {}, clear=False):
                    c = load_config(p)
                self.assertEqual((c.options_days, c.options_ibit, c.option_telegram), want)

    def test_the_box_in_the_settings(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=d, port=0), env_path=p, make_source=lambda c: SimulatedSource())
            self.assertFalse(app.settings()["optionTelegram"])
            app.save_settings({"optionTelegram": True})
            self.assertIn("TERMINAL_OPTION_TELEGRAM=1", p.read_text(encoding="utf-8"))
            self.assertTrue(app.cfg.option_telegram and app.settings()["optionTelegram"])


class StartTest(unittest.TestCase):
    """Ce que le programme branche avec les vraies sources, sans rien demander au réseau."""

    def make(self, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(symbols=("BTCUSDT",), source="binance", data_dir=tmp.name, **kw)
        svc = SimpleNamespace(markets={"BTCUSDT": marche_btc()}, ext=SimpleNamespace(p=SimpleNamespace(book=None)), options=None)
        return cfg, svc, server.default_options(cfg, svc)

    def test_one_download_of_the_book(self):
        cfg, svc, v = self.make()
        self.assertIs(svc.options, v)
        self.assertEqual(svc.ext.p.book, v.f.deribit.book)
        self.assertEqual((v.f.depth, v.f.min_usd), (30, cfg.whale_usd))
        self.assertIsNotNone(v.f.ibit)
        self.assertEqual(v.spot(), 47_000.0)
        self.assertIsNone(v.f.thread)                                         # rien ne démarre tout seul

    def test_can_be_cut(self):
        self.assertIsNone(self.make(whales_on=False)[2])
        self.assertIsNone(self.make(options_ibit=False)[2].f.ibit)
        self.assertIsNone(server.default_options(Config(source="simulated"), SimpleNamespace()))


if __name__ == "__main__":
    unittest.main()
