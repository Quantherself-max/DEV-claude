"""V72 · mémoire : une réponse déjà périmée ne reste pas en réserve (avant : douze courbes de VWAP, seize états et tous les indicateurs déjà vus), et
sous Linux une seule réserve de mémoire pour tous les fils. Une page fermée pendant une réponse ne laisse pas de trace d'erreur dans la fenêtre du terminal."""
from __future__ import annotations
import contextlib
import io
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

import run
import server
from config import Config
from data.simulated import SimulatedSource

NOW = 1_790_000_100_000
UNITS = ("5m", "15m", "1h", "4h", "1d")


class TrimTest(unittest.TestCase):
    def test_outdated_then_oldest_leave_first(self):
        c = {k: k for k in range(8)}
        server._trim(c, 3, lambda x: x in (0, 7))
        self.assertEqual(list(c), [4, 5, 6])                                     # 0 et 7 périmés, puis les plus anciens
        server._trim(c, 3)
        self.assertEqual(list(c), [4, 5, 6])
        server._trim(c, 0)
        self.assertEqual(c, {})

    def test_several_pages_at_once(self):
        c, bad, end = {}, [], time.time() + 0.6

        def page(n):
            try:
                i = 0
                while time.time() < end:
                    c[(n, i % 50)] = i
                    server._trim(c, 5, lambda x: x % 7 == 0)
                    i += 1
            except Exception as e:
                bad.append(repr(e))
        th = [threading.Thread(target=page, args=(n,)) for n in range(6)]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertEqual(bad, [])
        server._trim(c, 5)
        self.assertLessEqual(len(c), 5)


class KeptAnswersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = server.App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=cls.tmp.name, port=0), make_source=lambda c: SimulatedSource(now_ms=NOW))
        cls.app.service.refresh_all()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def later(self, s):
        real = time.time
        return mock.patch("server.time.time", side_effect=lambda: real() + s)

    def test_states(self):
        a = self.app
        a.forget_states()
        for sym in ("BTCUSDT", "SOLUSDT"):
            for tf in UNITS:
                self.assertTrue(a.state_page(sym, tf)["ready"])
        self.assertLessEqual(len(a._state_cache), 6)
        self.assertIn("1d", list(a._state_cache)[-1])
        with self.later(7):                                                      # sept secondes plus tard, plus aucun ne servirait
            last = a.state_page("BTCUSDT", "1h")
            self.assertEqual(len(a._state_cache), 1)
            self.assertIs(a.state_page("BTCUSDT", "1h"), last)                   # et une seconde demande ne recalcule rien

    def test_curves(self):
        a = self.app
        a.forget_states()
        for sym in ("BTCUSDT", "SOLUSDT"):
            for tf in UNITS:
                self.assertTrue(a.series_page(sym, tf)["ready"])
        self.assertLessEqual(len(a._series_cache), 4)
        with self.later(61):
            d = a.series_page("BTCUSDT", "1h")
            self.assertEqual(len(a._series_cache), 1)
            self.assertEqual(a.series_page("BTCUSDT", "1h", have=d["v"]).get("same"), True)

    def test_curves_of_the_market(self):
        m = self.app.service.markets["BTCUSDT"]
        with mock.patch("service.time.time", return_value=1_000_000.0):
            r = {tf: m.vwap_series(tf) for tf in UNITS}
            self.assertEqual({k[0] for k in m._ser_cache}, set(UNITS))
            self.assertIs(m.vwap_series("1h"), r["1h"])                          # même dizaine de secondes : pas de recalcul
        with mock.patch("service.time.time", return_value=1_000_010.0):
            m.vwap_series("4h")
            self.assertEqual([k[0] for k in m._ser_cache], ["4h"])

    def test_indicators(self):
        a = self.app
        for sym in ("BTCUSDT", "SOLUSDT"):
            for tf in UNITS:
                a.indicators(sym, tf)
        self.assertEqual([k[:2] for k in a._ind_cache], [("SOLUSDT", tf) for tf in UNITS[1:]])


class GoneTest(unittest.TestCase):
    def test_a_page_closed_during_the_answer_leaves_no_trace(self):
        gone, done, err = threading.Event(), threading.Event(), io.StringIO()

        def page(*a):
            gone.wait(5)
            return {"x": "y" * 3_000_000}
        app = SimpleNamespace(boot="b", code_stale=False, token="t", cfg=SimpleNamespace(symbols=["BTCUSDT"]), state_page=page)

        class Server(ThreadingHTTPServer):
            def shutdown_request(self, request):
                super().shutdown_request(request)
                done.set()
        httpd = Server(("127.0.0.1", 0), server.make_handler(app))
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with contextlib.redirect_stderr(err):
                c = socket.create_connection(("127.0.0.1", port), timeout=5)
                c.sendall(f"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                time.sleep(0.2)
                c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                c.close()                                                        # la page se ferme avant la réponse
                gone.set()
                self.assertTrue(done.wait(5))
                time.sleep(0.05)
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(err.getvalue(), "")


class SupervisorTest(unittest.TestCase):
    def envs(self, **now):
        seen = []

        class P:
            def __init__(self, *a, env=None, **k):
                seen.append(dict(env))

            def wait(self, timeout=None):
                return run.PORT_BUSY
        with mock.patch.dict(os.environ, now), mock.patch.object(run.subprocess, "Popen", P):
            if not now:
                os.environ.pop("MALLOC_ARENA_MAX", None)
            run.supervise([])
            self.assertEqual(os.environ.get("MALLOC_ARENA_MAX"), now.get("MALLOC_ARENA_MAX"))        # l'environnement de la personne ne change pas
        return seen[0]["MALLOC_ARENA_MAX"]

    def test_one_memory_pool_on_linux(self):
        self.assertEqual(self.envs(), "1")
        self.assertEqual(self.envs(MALLOC_ARENA_MAX="4"), "4")                   # réglage de la personne : respecté


if __name__ == "__main__":
    unittest.main()
