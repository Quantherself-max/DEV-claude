"""V74 : le terminal qui tombe en panne redémarre seul, sans boucler, et laisse une trace. Une panne de Python lui-même (sans aucun message) a été vue une
fois sur un serveur d'essai, le 25 décembre 2026, et n'a pas pu être reproduite : d'où la trace."""
from __future__ import annotations
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run

TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}


class RelanceTest(unittest.TestCase):
    def play(self, runs, pending=False, rollback=False):
        """runs : [(durée en secondes, code de sortie)] ; rend (nombre de lancements, code rendu, texte affiché, environnements)"""
        clock, L, envs = [1_000_000.0], list(runs), []

        class P:
            def __init__(self, *a, env=None, **k):
                envs.append(dict(env))

            def wait(self, timeout=None):
                d, code = L.pop(0)
                clock[0] += d
                return code
        out = io.StringIO()
        with mock.patch.object(run.subprocess, "Popen", P), mock.patch.object(run.time, "time", lambda: clock[0]), contextlib.redirect_stdout(out), \
                mock.patch("updater.Updater.state", lambda s: {"pendingVerify": pending}), mock.patch("updater.Updater.rollback", lambda s: rollback):
            code = run.supervise([])
        return len(envs), code, out.getvalue(), envs

    def test_restarts_after_a_crash(self):
        n, code, out, envs = self.play([(7200, -11), (500, 0)])
        self.assertEqual((n, code), (2, 0))
        self.assertIn("tombé en panne (code -11)", out)
        self.assertIn("panne.log", out)
        self.assertEqual((envs[1]["LIQ_RESTART"], envs[1]["LIQ_NO_BROWSER"]), ("1", "1"))             # ni second message de démarrage, ni seconde page
        self.assertEqual(self.play([(60, 3221225477), (9, 0)])[0], 2)                                 # la même panne sous Windows

    def test_never_loops(self):
        self.assertEqual(self.play([(59, -11), (9, 0)])[:2], (1, -11))                                # tombe tout de suite : le message reste à l'écran
        self.assertEqual(self.play([(100, 1)] * 5)[:2], (4, 1))                                       # trois relances dans l'heure, pas plus
        self.assertEqual(self.play([(1300, 1)] * 6 + [(5, 0)])[:2], (7, 0))                           # des pannes espacées : relancé à chaque fois

    def test_a_requested_stop_is_a_stop(self):
        for code in (0, -1, -2, -15, 3221225786, -1073741510):
            self.assertEqual(self.play([(7200, code), (9, 0)])[:2], (1, code))
        self.assertEqual(self.play([(7200, run.PORT_BUSY), (9, 0)])[:2], (1, run.PORT_BUSY))

    def test_a_broken_new_version_still_goes_back(self):
        n, code, out, _ = self.play([(7200, 1), (9, 0)], pending=True, rollback=True)
        self.assertEqual((n, code), (2, 0))
        self.assertIn("retour automatique", out)
        self.assertNotIn("tombé en panne", out)


class TraceTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name) / "neuf"

    def fall(self, what="import faulthandler; faulthandler._sigsegv()"):
        code = f"import sys; sys.path.insert(0, {str(run.HERE)!r}); import run\ndef lecture_du_prix():\n    exec({what!r})\nrun.crash_trace({str(self.dir)!r}); lecture_du_prix()"
        kw = {} if os.name == "nt" else {"preexec_fn": lambda: __import__("resource").setrlimit(__import__("resource").RLIMIT_CORE, (0, 0))}
        return subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, timeout=60, **kw).returncode

    def test_the_place_of_the_crash_is_written(self):
        self.assertNotEqual(self.fall(), 0)
        s = (self.dir / "panne.log").read_text(encoding="utf-8")
        self.assertRegex(s, r"-- demarrage le \d\d/\d\d/\d{4} a \d\d:\d\d, Python 3\.\d+")
        self.assertIn("lecture_du_prix", s)
        self.assertEqual(self.fall("0"), 0)                                                           # un arrêt normal n'ajoute que la ligne de démarrage
        self.assertEqual((self.dir / "panne.log").read_text(encoding="utf-8").count("-- demarrage"), 2)

    def test_the_file_stays_small_and_never_blocks_the_start(self):
        self.dir.mkdir()
        (self.dir / "panne.log").write_text("x" * 200_001, encoding="utf-8")
        self.fall("0")
        self.assertLess((self.dir / "panne.log").stat().st_size, 200)
        self.dir = self.dir / "panne.log"                                                             # dossier impossible à créer : le terminal démarre quand même
        self.assertEqual(self.fall("0"), 0)


if __name__ == "__main__":
    unittest.main()
