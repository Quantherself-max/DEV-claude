"""V72 : l'ouverture du terminal. Ce que tu attends passe d'abord : la paire affichée, puis les idées nées terminal éteint ; les gros rattrapages d'archives
viennent après. Un site d'information muet (Coinbase) ne retarde plus rien, et l'enregistrement de l'historique ne fige plus la page."""
from __future__ import annotations
import gzip
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import server
import service as service_mod
from alerts import ideas as pilot
from alerts.trades import TradeDesk
from config import Config
from data import binance, net
from data import store as store_mod
from data.base import DataError
from data.binance import BinanceSource
from data.simulated import SimulatedSource
from data.store import CACHE_VERSION, DataStore
from engine.atr import Candle
from ingest.radar import Radar
from service import Service
from tests.anciennes import Phone
from tests.idees_v72 import DAY, H, M5, T0, path, swing_idea
from tests.test_v72_message import FakeRadar

TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}   # Python 3.9 (Mac) : option absente
THREE = ("BTCUSDT", "SOLUSDT", "PUMPUSDT")


def tmp(case) -> str:
    d = tempfile.TemporaryDirectory(**TMP_KW)
    case.addCleanup(d.cleanup)
    return d.name


class OrderTests(unittest.TestCase):
    """La paire que la page attend est lue avant les autres ; l'agenda et les autres sources se lisent pendant ce temps."""

    def service(self, on_update=None):
        s = Service(SimulatedSource(now_ms=T0), Config(source="simulated", symbols=THREE, data_dir=tmp(self)))
        self.order = []
        s.schedule_external = lambda: self.order.append("agenda")
        s.schedule_stats = lambda: None

        def update(m, lock):
            self.order.append(m.symbol)
            if on_update:
                on_update(s, m.symbol)
            m.ready = True
        for m in s.markets.values():
            m.update = lambda lock, turn, m=m: update(m, lock)
        return s

    def test_the_displayed_pair_comes_first(self):
        s = self.service()
        self.assertFalse(s.get_state("PUMPUSDT", "1d")["ready"])
        s.refresh_all()
        self.assertEqual(self.order, ["agenda", "PUMPUSDT", "BTCUSDT", "SOLUSDT"])

    def test_even_when_the_page_asks_during_the_first_reading(self):
        s = self.service(lambda s, sym: s.get_state("PUMPUSDT", "1d") if sym == "BTCUSDT" else None)      # la page s'ouvre pendant que le Bitcoin se lit
        s.refresh_all()
        self.assertEqual(self.order, ["agenda", "BTCUSDT", "PUMPUSDT", "SOLUSDT"])

    def test_reopened_pairs_are_read_together(self):
        """Terminal rouvert : il manque quelques jours à chaque paire ; elles se lisent ensemble, celle de la page lancée en premier."""
        at_once, most, lk = [0], [0], threading.Lock()

        def slow(s, sym):
            with lk:
                at_once[0] += 1
                most[0] = max(most[0], at_once[0])
            time.sleep(0.1)
            with lk:
                at_once[0] -= 1
            if sym == "BTCUSDT":
                raise DataError("panne d'une seule paire")
        s = self.service(slow)
        s.source.together, s.wanted = True, "PUMPUSDT"
        s.refresh_all()
        self.assertEqual((most[0], self.order[:2]), (1, ["agenda", "PUMPUSDT"]))                  # première installation : l'une après l'autre
        self.order.clear()
        for m in s.markets.values():
            m.store.reopened = lambda: True
        s.refresh_all()
        self.assertEqual((most[0], sorted(self.order[1:])), (3, sorted(THREE)))
        self.assertEqual((s.errors["BTCUSDT"], len(s.errors)), ("DataError: panne d'une seule paire", 1))
        s.markets["SOLUSDT"].store.reopened = lambda: False                                       # une paire ajoutée depuis : son historique est entier à lire
        most[0] = 0
        s.refresh_all()
        self.assertEqual(most[0], 1)

    def test_the_others_let_the_displayed_pair_through(self):
        """Ranger un long historique occupe le terminal plusieurs secondes : la paire que la page attend est rangée et affichée avant les autres."""
        for case in ("servie", "sans page", "panne", "page partie"):
            s = Service(SimulatedSource(now_ms=T0), Config(source="simulated", symbols=THREE, data_dir=tmp(self)))
            s.schedule_external = s.schedule_stats = lambda: None
            s.source.together, order = True, []
            for sym, m in s.markets.items():
                m.store.reopened = lambda: True
                m.store.fetch = lambda sym=sym: time.sleep(0.25 if sym == "PUMPUSDT" else 0.0) or {}         # la paire de la page répond en dernier
                m.store.save_cache = m.store.refresh_context = lambda: None

                def apply(fresh, sym=sym, m=m):
                    if case == "panne" and sym == "PUMPUSDT":
                        raise DataError("Binance ne répond pas")
                    order.append(sym)
                    m.ready = True
                m._apply = apply
            if case != "sans page":
                s.wanted = "PUMPUSDT"

            def page():                                                                            # la page redemande sa paire jusqu'à l'avoir
                for _ in range(200):
                    if s.markets["PUMPUSDT"].ready:
                        order.append("page")
                        s.wanted = None
                        return
                    time.sleep(0.01)
            if case == "servie":
                threading.Thread(target=page, daemon=True).start()
            t = time.monotonic()
            with mock.patch.object(service_mod, "PAGE_FIRST_S", 0.6 if case == "page partie" else 20.0):
                s.refresh_all()
            took = time.monotonic() - t
            with self.subTest(case=case):
                self.assertLess(took, 3.0)
                if case == "servie":
                    self.assertEqual(order[:2], ["PUMPUSDT", "page"])
                elif case == "page partie":
                    self.assertEqual((order[0], took >= 0.6), ("PUMPUSDT", True))
                elif case == "sans page":
                    self.assertEqual(order[-1], "PUMPUSDT")                                        # personne n'attend personne
                self.assertEqual(set(order) - {"page"}, set(THREE) - ({"PUMPUSDT"} if case == "panne" else set()))
                order.clear()
                s.wanted = "ETHUSDT"                                                               # paires déjà lues : leurs prix n'attendent plus jamais
                t = time.monotonic()
                s.markets["SOLUSDT"].update(s.lock, lambda: s._page_first("SOLUSDT"))
                self.assertLess(time.monotonic() - t, 0.5)

    def test_reopened_means_history_on_disk_and_nothing_read_yet(self):
        folder = tmp(self)
        st = DataStore(SimulatedSource(now_ms=T0), "BTCUSDT", T0 - 40 * DAY, 0, folder)
        self.assertFalse(st.reopened())
        st.refresh()
        st.save_cache()
        self.assertFalse(st.reopened())                                                           # déjà lu : le passage suivant est petit
        self.assertTrue(DataStore(SimulatedSource(now_ms=T0), "BTCUSDT", T0 - 40 * DAY, 0, folder).reopened())
        self.assertFalse(DataStore(SimulatedSource(now_ms=T0), "SOLUSDT", T0 - 40 * DAY, 0, folder).reopened())

    def test_nobody_waits_once_the_chart_is_served(self):
        s = Service(SimulatedSource(now_ms=T0), Config(source="simulated", symbols=("BTCUSDT",), data_dir=tmp(self)))
        s.get_state("BTCUSDT", "1h")
        self.assertEqual(s.wanted, "BTCUSDT")
        s.schedule_external = s.schedule_stats = lambda: None
        s.refresh_all()
        self.assertEqual(s.errors, {})
        self.assertTrue(s.get_state("BTCUSDT", "1h")["ready"])
        self.assertIsNone(s.wanted)


class ArchivesTests(unittest.TestCase):
    """Transactions exactes, tailles d'ordres, carte des liquidations : lancées une fois le graphique affiché et les idées parties, ou après l'attente la plus longue."""

    def app(self, ago=0.0):
        self.started = []
        job = lambda name: NS(start=lambda: self.started.append(name))
        a = NS(stop=threading.Event(), service=NS(last_update=0.0, wanted=None), ideas=NS(caught_up=lambda: a.done), done=True, launched=time.time() - ago,
               trades={"BTCUSDT": job("transactions"), "BTCUSDT:hist:perp": job("tailles")}, liqmaps={"BTCUSDT": job("liquidations")}, hyper=job("positions"))
        a._opening = lambda: server.App._opening(a)
        return a

    def test_opened_when_prices_chart_and_ideas_are_done(self):
        a = self.app()
        self.assertTrue(a._opening())                                                            # aucun prix encore
        a.service.last_update = 1.0
        self.assertFalse(a._opening())
        a.service.wanted = "SOLUSDT"
        self.assertTrue(a._opening())                                                            # la page attend encore son graphique
        a.service.wanted, a.done = None, False
        self.assertTrue(a._opening())                                                            # des idées restent à regarder
        a.launched -= server.OPENING_S
        self.assertFalse(a._opening())                                                           # assez attendu : une idée retenue ne bloque pas le reste
        self.assertFalse(self.app(time.time())._opening())                                       # terminal pas lancé (tests, outils) : rien à attendre

    def test_they_wait_then_all_start(self):
        a = self.app()
        t = threading.Thread(target=server.App._start_archives, args=(a,), daemon=True)
        t.start()
        time.sleep(0.4)
        self.assertEqual(self.started, [])
        a.service.last_update = 1.0
        t.join(5)
        self.assertEqual(self.started, ["transactions", "tailles", "liquidations", "positions"])

    def test_never_longer_than_the_limit_and_never_after_closing(self):
        a = self.app(server.OPENING_S - 0.3)
        server.App._start_archives(a)                                                            # prix toujours pas lus (réseau très lent) : ils partent quand même
        self.assertEqual(len(self.started), 4)
        a = self.app()
        a.stop.set()
        server.App._start_archives(a)
        self.assertEqual(self.started, [])

    def test_the_app_starts_them_by_itself(self):
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=tmp(self))
        app = server.App(cfg, env_path=Path(tmp(self)) / ".env", make_feed=lambda *a: None)
        seen, told, stats = [], threading.Event(), []
        app._start_archives = lambda: (seen.append(app._opening()), told.set())
        app.service.schedule_stats, app.service.schedule_external = lambda: stats.append(1), lambda: None
        try:
            app.service.refresh_all()
            self.assertEqual(stats, [1])                                                          # rien n'est en train de s'ouvrir : comme avant
            app.service.last_update = 0.0
            app.start_background()
            self.assertTrue(told.wait(5))
            self.assertEqual(seen, [True])
            app.service.wanted = "BTCUSDT"                                                        # la page attend : les statistiques aussi
            app.service.refresh_all()
            self.assertEqual(stats, [1])
            app.service.wanted = None
            app.service.refresh_all()
            self.assertEqual(stats, [1, 1])
        finally:
            app.shutdown()


class IdeasThreadTests(unittest.TestCase):
    """Les idées ont leur fil : elles n'attendent ni la fin des calculs de la page, ni le passage suivant de la boucle principale."""

    def pilot(self, radar, now=T0 + 10 * 60_000):
        self.n, self.now = Phone(), now
        a = NS(cfg=Config(source="binance", data_dir=tmp(self), signal_direction="both"), source=NS(now_ms=lambda: self.now), started=time.time(), notifier=self.n, options=None,
               options_error=None, alerts=NS(_log=lambda x: None, now=time.time), trap_page=lambda s: {"ready": False}, etf=NS(busy=False), etf_page=lambda: {"ok": False},
               stop=threading.Event(), ideas_lock=threading.Lock(), wake=threading.Event())
        a.service = NS(ext=None, errors={}, radar=radar, markets={"BTCUSDT": NS(ready=True)}, last_price=lambda s: 99.0, report_dirs=[], recent_m5=lambda s, t: [],
                       macro_month=lambda: {}, last_update=0.0)
        a.desk = TradeDesk(a.cfg, self.n, candles=lambda s, t: (path([(100.0, 6)]), M5))
        a.ideas = pilot.Ideas(a)
        a.trade_cycle = lambda service, symbols: server.App.trade_cycle(a, service, symbols)
        return a

    def test_when_something_is_due(self):
        a = self.pilot(FakeRadar([swing_idea()]))
        r = a.service.radar
        self.assertTrue(a.ideas.due())
        self.assertFalse(a.ideas.caught_up())
        a.trade_cycle(a.service, ["BTCUSDT"])
        self.assertEqual(len(a.desk.trades), 1)
        self.assertEqual((a.ideas.due(), a.ideas.caught_up()), (False, True))                     # tout est parti, mot de démarrage compris
        r.cursor += 4 * H                                                                         # nouvelle clôture jugée
        self.assertTrue(a.ideas.due())
        self.now += 8 * H                                                                         # le radar n'a pas fini son rattrapage
        a.ideas.judged = r.cursor
        self.assertFalse(a.ideas.caught_up())
        r.cursor = None
        self.assertFalse(a.ideas.due())                                                           # rien de jugé encore
        b = self.pilot(None)
        self.assertEqual((b.ideas.due(), b.ideas.caught_up()), (False, True))                     # sans radar, rien à attendre
        c = self.pilot(FakeRadar([swing_idea()]))
        c.cfg.signal_on = False
        self.assertEqual((c.ideas.due(), c.ideas.caught_up()), (False, True))                     # idées coupées

    def test_held_idea_is_looked_at_again_quickly(self):
        a = self.pilot(FakeRadar([swing_idea()]))
        a.etf.busy, a.etf_page = True, lambda: {"ok": True}
        a.trade_cycle(a.service, ["BTCUSDT"])
        a.ideas.greeted = True
        self.assertEqual((a.desk.waiting["code"], a.ideas.due(), a.ideas.caught_up()), ("sources", True, False))
        a.etf.busy = False
        a.trade_cycle(a.service, ["BTCUSDT"])
        self.assertEqual((len(a.desk.trades), a.ideas.due(), a.ideas.caught_up()), (1, False, True))
        real = a.desk.run_cycle
        a.ideas.judged = T0 - 4 * H

        def sending(*x):
            self.assertFalse(a.ideas.caught_up())                                                 # pendant l'envoi, rien d'autre ne prend le processeur
            return real(*x)
        a.desk.run_cycle = sending
        a.trade_cycle(a.service, ["BTCUSDT"])
        self.assertEqual((a.service.errors, a.ideas.caught_up()), ({}, True))
        a.desk.waiting = {"code": "telegram"}
        self.assertEqual((a.ideas.due(), a.ideas.caught_up()), (False, True))                     # Telegram en panne : il a son propre rythme, le reste avance

    def test_the_loop_sends_without_the_main_loop(self):
        a = self.pilot(FakeRadar([swing_idea()]))
        t = threading.Thread(target=server.App.ideas_loop, args=(a, 0.02), daemon=True)
        t.start()
        time.sleep(0.2)
        self.assertEqual(self.n.sent, [])                                                         # les prix ne sont pas lus : rien ne part
        a.service.last_update = time.time()
        end = time.time() + 20
        while len(self.n.sent) < 2 and time.time() < end:
            time.sleep(0.02)
        a.stop.set()
        t.join(5)
        self.assertIn("VENTE BTC", self.n.sent[0])
        self.assertIn("Terminal démarré", self.n.sent[1])

    def test_two_threads_never_send_twice(self):
        a = self.pilot(FakeRadar([swing_idea()]))
        real, inside, most = a.ideas.cycle, [], []

        def slow(service, symbols):
            inside.append(1)
            most.append(len(inside))
            time.sleep(0.05)
            real(service, symbols)
            inside.pop()
        a.ideas.cycle = slow
        ts = [threading.Thread(target=a.trade_cycle, args=(a.service, ["BTCUSDT"]), daemon=True) for _ in range(6)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        self.assertEqual((max(most), len(a.desk.trades), len([x for x in self.n.sent if x.startswith("🔴 VENTE BTC")])), (1, 1, 1))
        a.ideas.cycle = lambda *x: 1 / 0
        a.trade_cycle(a.service, ["BTCUSDT"])
        self.assertIn("ZeroDivisionError", a.service.errors["idees"])
        self.assertFalse(a.ideas_lock.locked())                                                   # une erreur rend toujours la main

    def test_new_settings_wait_for_the_idea_being_sent(self):
        """Réglages enregistrés pendant l'envoi : le nouveau bureau relit le journal APRÈS l'idée, sinon elle partirait deux fois."""
        a = self.pilot(FakeRadar([swing_idea()]))
        a.service.since, went = None, []
        a.ideas_lock.acquire()

        def ends():
            time.sleep(0.3)
            a.desk.offer([swing_idea()], self.now)
            went.append(time.time())
            a.ideas_lock.release()
        threading.Thread(target=ends, daemon=True).start()
        server.App._new_desk(a, a.cfg)
        self.assertEqual((len(went), [t["symbol"] for t in a.desk.trades]), (1, ["BTCUSDT"]))
        self.assertFalse(a.ideas_lock.locked())


class UnusedWorkTests(unittest.TestCase):
    def app(self, **kw):
        cfg = Config(source="binance", data_dir=tmp(self), **kw)
        self.calls = []
        a = NS(cfg=cfg, alerts=server.AlertEngine(cfg, Phone()), trade_cycle=lambda s, ready: self.calls.append(("idées", ready)), watch_data=lambda: self.calls.append("contrôle"),
               reading_cycle=lambda s, ready: self.calls.append("lectures"), keep_ready=lambda s, ready: self.calls.append(("prêtes", ready)))
        a.alerts.run_cycle = lambda states, macro: self.calls.append(("alertes", sorted(states), macro))
        a.service = NS(markets={"BTCUSDT": NS(ready=True), "SOLUSDT": NS(ready=False)}, get_state=lambda s, tf: self.calls.append(("état", s)) or {"symbol": s},
                       analysis=lambda s: {"macro": "analyse"})
        return a

    def test_no_state_is_computed_when_only_ideas_are_sent(self):
        a = self.app()
        server.App.alert_cycle(a, a.service)
        self.assertEqual(self.calls, [("idées", ["BTCUSDT"]), "contrôle", "lectures", ("prêtes", ["BTCUSDT"])])       # les idées d'abord, la préparation des pages en dernier
        a = self.app(alert_mode="all", alert_zones=False, alert_sweep=False, alert_macro=False)
        server.App.alert_cycle(a, a.service)
        self.assertNotIn(("état", "BTCUSDT"), self.calls)

    def test_other_alerts_still_get_their_states(self):
        a = self.app(alert_mode="all", alert_zones=True, alert_sweep=False, alert_macro=True)
        server.App.alert_cycle(a, a.service)
        self.assertEqual(self.calls[2:4], [("état", "BTCUSDT"), ("alertes", ["BTCUSDT"], "analyse")])


class SilentSiteTests(unittest.TestCase):
    def test_no_wait_after_the_last_try(self):
        naps = []

        def down(*a, **k):
            raise urllib.error.URLError("refusé")
        with mock.patch.object(urllib.request, "urlopen", down), mock.patch("data.binance.time.sleep", naps.append):
            s = BinanceSource()
            with self.assertRaises(DataError):
                s._get("/x")
            self.assertEqual(naps, [1.0, 2.0])                                                    # trois essais, deux attentes (avant : six secondes)
            for ask in (lambda: s.coinbase_price("BTC-USD"), lambda: s.spot_price("BTCUSDT")):
                naps.clear()
                with self.assertRaises(DataError):
                    ask()
                self.assertEqual(naps, [])                                                        # contexte : un seul essai

    def test_coinbase_silent_is_asked_every_five_minutes(self):
        asked, wall = [], [1_000_000.0]
        src = SimulatedSource(now_ms=T0)
        src.spot_price = lambda s: asked.append("comptant") or 100.0
        ok = [False]

        def coinbase(p):
            asked.append("coinbase")
            if not ok[0]:
                raise DataError("injoignable")
            return 100.1
        src.coinbase_price = coinbase
        st = DataStore(src, "BTCUSDT", T0 - 40 * DAY)
        with mock.patch("data.store.time.time", lambda: wall[0]):
            for _ in range(10):                                                                   # cinquante secondes à un passage toutes les cinq secondes
                st.refresh_context()
                wall[0] += 5
            self.assertEqual((asked.count("coinbase"), asked.count("comptant")), (1, 4))
            self.assertIsNone(st.ctx["coinbase"])
            self.assertIn("injoignable", st.ctx["errors"]["coinbase"])                            # la page Contrôle le dit
            ok[0] = True
            wall[0] += 300
            st.refresh_context()
            self.assertEqual((st.ctx["coinbase"], "coinbase" in st.ctx["errors"]), (100.1, False))
            wall[0] += 16
            st.refresh_context()
            self.assertEqual(asked.count("coinbase"), 3)                                          # revenu : de nouveau à chaque lecture


class QuotaTests(unittest.TestCase):
    """Binance compte les demandes à la minute et annonce son compteur dans chaque réponse : près de la limite, les pages d'historique attendent la minute suivante."""
    BASE = 1_800_000_000 - 1_800_000_000 % 60

    def setUp(self):
        self.wall, self.naps, self.used, self.asked = [self.BASE + 20.0], [], "150", []
        test = self

        class Answer(io.BytesIO):
            def __init__(self, url):
                q = dict(urllib.parse.parse_qsl(url.partition("?")[2]))
                test.asked.append(int(q.get("limit", 0)))
                n, t, step = int(q.get("limit", 0)), int(q.get("startTime", 0)), H
                rows = [[t + i * step, "1", "2", "0.5", "1.5", "10", 0, "15", 5, "4", "6"] for i in range(n) if t + i * step <= int(q.get("endTime", 0))]
                super().__init__(json.dumps(rows or {"price": "7"}).encode())
                self.headers = {"X-MBX-USED-WEIGHT-1M": test.used} if test.used else {}

        def nap(s):
            self.naps.append(s)
            self.wall[0] += s
        for m in (mock.patch.object(urllib.request, "urlopen", lambda req, timeout=None: Answer(req.full_url)), mock.patch("data.binance.time.sleep", nap),
                  mock.patch("data.binance.time.time", lambda: self.wall[0])):
            m.start()
            self.addCleanup(m.stop)
        self.s = BinanceSource()

    def pages(self, n):
        end = T0 + n * H
        return self.s.candles("BTCUSDT", "1h", T0, end)

    def test_far_from_the_limit_nothing_waits(self):
        self.assertEqual(len(self.pages(4000)), 4001)
        self.assertEqual((self.asked, set(self.naps)), ([1500, 1500, 1500], {0.12}))
        self.assertEqual(self.s.used, (self.BASE // 60, 150))

    def test_near_the_limit_big_pages_wait_for_the_next_minute(self):
        self.used = str(binance.WEIGHT_STOP)
        self.assertEqual(len(self.pages(3000)), 3001)
        self.assertEqual(self.asked, [1500, 1500, 99])                                            # la première page ignorait encore le compteur, la dernière est petite
        self.assertEqual([round(x, 2) for x in self.naps], [0.12, 40.38, 0.12])                   # une seule attente, jusqu'à la minute suivante
        self.assertEqual(int(self.wall[0]) // 60, self.BASE // 60 + 1)

    def test_small_readings_and_other_sites_never_wait(self):
        self.used = "2399"
        self.pages(3)
        self.naps.clear()
        self.assertEqual(len(self.pages(3)), 4)                                                   # les dernières bougies, à chaque passage : 1 point
        self.assertEqual(self.naps, [])
        self.s.used = (0, 0)
        self.assertEqual(self.s.spot_price("BTCUSDT"), 7.0)                                       # le comptant a son propre compteur (6 000)
        self.assertEqual(self.s.used, (0, 0))
        self.used = None
        self.assertEqual(len(self.pages(200)), 201)                                               # pas d'annonce : comme avant
        self.assertEqual(self.s.used, (0, 0))


class Four(SimulatedSource):
    """Source qui accepte plusieurs lectures à la fois, et compte celles qui se chevauchent."""
    together = True

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.at_once, self.most, self.fail, self.lk = 0, 0, {}, threading.Lock()

    def _busy(self, name, fn):
        with self.lk:
            self.at_once += 1
            self.most = max(self.most, self.at_once)
        time.sleep(0.05)
        try:
            if name in self.fail:
                raise DataError(self.fail[name])
            with self.lk:                                                                         # le marché inventé, lui, se calcule un à la fois
                return fn()
        finally:
            with self.lk:
                self.at_once -= 1

    def candles(self, symbol, interval, a, b):
        return self._busy(interval, lambda: SimulatedSource.candles(self, symbol, interval, a, b))

    def open_interest(self, *a, **k):
        return self._busy("oi", lambda: SimulatedSource.open_interest(self, *a, **k))


class TogetherTests(unittest.TestCase):
    NOW = T0 + 7 * 60_000

    def store(self, src, hours=True):
        st = DataStore(src, "BTCUSDT", self.NOW - 400 * DAY)
        if hours:                                                                                 # terminal rouvert : l'historique horaire vient du disque
            st.h1 = SimulatedSource(now_ms=self.NOW).candles("BTCUSDT", "1h", st.history_start, self.NOW - 3 * DAY)[:-1]
        return st

    def test_same_data_as_one_after_the_other(self):
        one, src = SimulatedSource(now_ms=self.NOW), Four(now_ms=self.NOW)
        a, b = self.store(one), self.store(src)
        a.refresh()
        b.refresh()
        self.assertGreater(src.most, 1)
        for k in ("h1", "m5", "m5_old", "m1"):
            self.assertEqual([c.row() for c in getattr(a, k)], [c.row() for c in getattr(b, k)], k)
            self.assertGreater(len(getattr(a, k)), 1000, k)
        self.assertEqual((a.oi, a.oi_t, a.oi_now), (b.oi, b.oi_t, b.oi_now))
        src.most = 0
        b.refresh()                                                                               # passages suivants : quelques bougies, l'une après l'autre
        self.assertEqual(src.most, 1)

    def test_a_first_installation_stays_gentle(self):
        """Tout l'historique à lire : l'une après l'autre, pour rester loin de la limite de Binance."""
        src = Four(now_ms=self.NOW)
        self.store(src, hours=False).refresh()
        self.assertEqual(src.most, 1)

    def test_failures_behave_as_before(self):
        src = Four(now_ms=self.NOW)
        src.fail = {"oi": "relevés en panne", "1m": "minutes en panne"}
        st = self.store(src)
        st.refresh()                                                                              # ni l'un ni l'autre n'arrête les bougies
        self.assertTrue(st.m5 and st.h1)
        self.assertIn("relevés en panne", st.oi_error)
        self.assertIn("minutes en panne", st.m1_error)
        src.fail = {"1h": "heures en panne", "5m": "cinq minutes en panne"}
        st = self.store(src)
        n = len(st.h1)
        st.reread(self.NOW - DAY)
        with self.assertRaisesRegex(DataError, "heures en panne"):                                # la première, dans l'ordre
            st.refresh()
        self.assertEqual((len(st.h1), st.m5), (n, []))
        self.assertIsNotNone(st._redo)                                                            # la relecture demandée reste à faire


class RadarTests(unittest.TestCase):
    """Les 31 cryptos se lisent par groupes de six : l'une après l'autre, le temps de réponse de Binance seul prenait trois quarts de minute."""
    COINS = tuple(f"C{i}USDT" for i in range(13))

    def radar(self, fetch):
        r = Radar(tmp(self), ["BTCUSDT"], universe=self.COINS)
        r.fetch = fetch
        return r

    def test_order_errors_and_number_at_once(self):
        now, most, lk = [0], [0], threading.Lock()

        def fetch(sym, T):
            with lk:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.02 if sym != "C1USDT" else 0.1)                                          # une lente ne change pas l'ordre
            with lk:
                now[0] -= 1
            if sym == "C2USDT":
                raise ValueError("panne")
            return {"k": sym, "T": T}
        got = list(self.radar(fetch)._each(list(self.COINS), T0))
        self.assertEqual([s for s, _ in got], list(self.COINS))
        self.assertEqual(most[0], 6)
        self.assertIsInstance(got[2][1], ValueError)
        self.assertEqual([d for s, d in got if s != "C2USDT"], [{"k": s, "T": T0} for s in self.COINS if s != "C2USDT"])

    def test_nothing_more_is_read_once_closed(self):
        seen = []
        r = self.radar(lambda sym, T: seen.append(sym) or {})
        for i, _ in enumerate(r._each(list(self.COINS), T0)):
            if i == 2:
                r.stop_ev.set()
        self.assertEqual(len(seen), 6)

    def test_together_returns_the_first_error_after_all_are_done(self):
        done = []

        def bad(x, s):
            time.sleep(s)
            done.append(x)
            raise ValueError(x)
        with self.assertRaisesRegex(ValueError, "un"):
            net.together([lambda: done.append("zéro"), lambda: bad("un", 0.1), lambda: bad("deux", 0.0)])
        self.assertEqual(sorted(done), ["deux", "un", "zéro"])
        net.together([])


class SaveTests(unittest.TestCase):
    def store(self, n, folder):
        st = DataStore(SimulatedSource(now_ms=n * H), "BTCUSDT", 0, 0, folder)
        st.h1 = [Candle(i * H, 100.0 + i, 101.5 + i, 99.25 + i, 100.1 + i, 1.0 + i / 7, 0.5, 100.0, 50.0) for i in range(n)]
        return st

    def test_same_file_as_before_whatever_the_size(self):
        folder = tmp(self)
        for n in (100, 3999, 4000, 4001, 8000, 9001):
            st = self.store(n, folder)
            st.save_cache()
            raw = gzip.decompress(Path(st.cache).read_bytes()).decode()
            rows = [[k.t, k.o, k.h, k.l, k.c, k.v, k.tb, k.q, k.bq] for k in st.h1]
            self.assertEqual(raw, json.dumps({"v": CACHE_VERSION, "symbol": "BTCUSDT", "start": st.history_start, "rows": rows}), n)
            back = DataStore(SimulatedSource(now_ms=n * H), "BTCUSDT", 0, 0, folder)
            back._load_cache()
            self.assertEqual([k.row() for k in back.h1], [k.row() for k in st.h1])

    def test_written_without_the_service_lock(self):
        """Sous le verrou, la page restait figée le temps de l'écriture, à l'ouverture puis à chaque nouvelle heure."""
        s = Service(SimulatedSource(now_ms=T0), Config(source="simulated", symbols=("BTCUSDT",), data_dir=tmp(self)))
        s.schedule_external = s.schedule_stats = lambda: None
        real, seen = store_mod.DataStore.save_cache, []
        with mock.patch.object(store_mod.DataStore, "save_cache", lambda st: (seen.append(s.lock.locked()), real(st))[1]):
            s.refresh_all()
        self.assertEqual((s.errors, seen), ({}, [False]))


if __name__ == "__main__":
    unittest.main()
