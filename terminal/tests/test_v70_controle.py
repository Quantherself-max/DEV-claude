"""V70, troisième partie : le contrôle permanent des données (data/checkup.py).

Deux questions posées en continu à tout ce qui est affiché : est-ce À JOUR, est-ce JUSTE ? Ici, on abîme exprès les données d'un terminal
complet (bougie fausse, trou, source arrêtée, calcul en erreur) : il doit le dire en clair, et réparer seul ce qui peut l'être."""
from __future__ import annotations
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from alerts.terminaltools import TerminalTools
from config import Config
from data import checkup as ck
from data import fred as fred_mod
from data import longhist as lh
from engine.atr import Candle, resample
from server import App, make_handler
from tests.test_v70 import DAY, H1, M1, M5, World, make_pack, ms


class Bourse(World):
    """Le marché inventé de test_v70, avec tout ce qui l'entoure (prix de référence, comptant, funding, comptes) au même prix."""

    def last(self):
        return self.candles("BTCUSDT", "1m", self.now - 2 * M1, self.now)[-1].c

    def premium_index(self, symbol):
        return {"mark": self.last() * 1.0002, "index": self.last(), "funding": 0.0001, "next_funding": self.now - self.now % (8 * H1) + 8 * H1}

    def spot_price(self, symbol):
        return self.last() * 0.9998

    def coinbase_price(self, product):
        return self.last()

    def last_price(self, symbol):
        return self.last(), self.now


def row(state="ok", group="px", vital=False, age=10, name="Source", key="s", why=None):
    return {"id": key, "name": name, "state": state, "age": age, "vital": vital, "group": group, "why": why}


class RulesTest(unittest.TestCase):
    def test_errors_in_plain_words(self):
        for text, want in (("HTTPError: HTTP Error 418: teapot", "pause"), ("HTTP 429 Too Many Requests", "trop de demandes"), ("HTTP 451", "refusé"),
                           ("HTTP Error 404: Not Found", "introuvable"), ("URLError: <urlopen error timed out>", "ne répond pas"),
                           ("Binance injoignable (URLError: [Errno 11001] getaddrinfo failed)", "ne répond pas"), ("HTTP Error 503", "en panne")):
            self.assertIn(want, ck.plain(text), text)
        self.assertTrue(ck.plain("DataError: partiel : HTTP Error 503").startswith("une partie seulement"))
        self.assertIsNone(ck.plain(None))
        self.assertEqual(ck.plain("ValueError: fichier vide"), "fichier vide")

    def test_state_of_a_source(self):
        s = lambda age, **k: ck.source("x", "X", age, 60, **k)
        self.assertEqual([s(a)["state"] for a in (0, 60, 61, None)], ["ok", "ok", "late", "wait"])
        self.assertEqual(s(None, error="URLError: timed out")["state"], "down")
        self.assertEqual(s(5000, busy=True)["state"], "wait")                               # elle rattrape son retard : ce n'est pas une panne
        self.assertEqual(s(5000, off="en veille")["state"], "off")
        self.assertIsNone(s(5, error="vieille erreur")["error"])                            # tout va bien : une ancienne erreur n'est pas montrée
        self.assertEqual(s(5, text="connecté")["text"], "connecté")
        self.assertIsNone(s(500, text="connecté")["text"])
        parts = [s(5), s(500), s(None)]
        self.assertEqual(ck.worst(parts)["state"], "late")
        self.assertEqual(ck.worst(parts[::2])["state"], "wait")

    def test_words_for_an_age(self):
        self.assertEqual([ck.ago(x) for x in (None, 12, 240, 3 * 3600, 5 * 86400)], ["jamais", "12 s", "4 min", "3 h", "5 j"])
        self.assertEqual((ck.num(10224), ck.num(48), ck.signed(-0.012), ck.signed(0.0012, 3)), ("10\u202f224", "48", "\u22120,01", "+0,001"))

    def test_verdict(self):
        good = [ck.check("a", "A", True, ""), ck.check("b", "B", None, "")]
        v = ck.verdict([row(), row("off")], good)
        self.assertEqual((v["state"], v["text"], v["sources"], v["checks"], v["issues"]), ("ok", "Données à jour et justes", 1, 1, []))
        self.assertEqual(ck.verdict([row("wait")], good)["state"], "wait")
        self.assertEqual(ck.verdict([row("wait", "macro")], good)["state"], "ok")
        v = ck.verdict([row("late", "macro", name="FMI", age=9 * 86400)], good)               # une source d'ambiance : ce n'est pas grave
        self.assertEqual((v["state"], v["text"]), ("info", "À jour, sauf 1 source secondaire"))
        v = ck.verdict([row("late", "macro", name="FMI"), row("down", "flow", name="Funding", age=None), row()], [ck.check("c", "Profil", False, "écart de 3 %")])
        self.assertEqual((v["state"], [i["name"] for i in v["issues"]]), ("warn", ["Funding", "Profil", "FMI"]))      # la plus grave d'abord
        self.assertEqual((v["text"], v["issues"][0]["text"]), ("3 points à surveiller", "rien reçu pour l'instant"))
        v = ck.verdict([row("late", vital=True, name="Bougies", age=400)], good)
        self.assertEqual((v["state"], v["text"], v["issues"][0]["text"]), ("bad", "Prix arrêtés", "dernière donnée il y a 7 min"))

    def test_two_sizes_of_candles(self):
        w = World(ms(2026, 3, 3), ms(2026, 3, 5, 10), seed=31)
        h1, m5, now = list(w.big["1h"][:58]), list(w.big["5m"][:58 * 12]), ms(2026, 3, 5, 10, 5)
        self.assertEqual(ck.bars_agree(h1, m5, H1, M5, now, 48), (48, []))
        k = h1[-3].row()
        for i, what in ((1, "ouverture"), (2, "plus haut"), (3, "plus bas"), (4, "clôture"), (5, "volume"), (6, "achats")):
            r = list(k)
            r[i] *= 1.001
            h1[-3] = Candle(*r)
            seen, bad = ck.bars_agree(h1, m5, H1, M5, now, 48)
            self.assertEqual((seen, [(b[0], b[1]) for b in bad]), (48, [(k[0], what)]))
        h1[-3] = Candle(*k)
        r = list(h1[-1].row())
        r[4] += 9
        h1[-1] = Candle(*r)
        self.assertEqual(ck.bars_agree(h1, m5, H1, M5, h1[-1].t + H1 + M1, 48)[1], [])          # fermée depuis une minute : la bourse peut encore la corriger
        self.assertEqual(len(ck.bars_agree(h1, m5, H1, M5, now, 48)[1]), 1)
        self.assertEqual(ck.bars_agree(h1[:10], m5[60:], H1, M5, now, 48)[0], 5)                # des petites bougies manquent : pas comparé ici

    def test_missing_candles(self):
        ks = [Candle(i * H1, 1, 1, 1, 1) for i in range(100)]
        self.assertEqual(ck.holes(ks, H1, 0, 0), (100, 0, None))
        self.assertEqual(ck.holes(ks[:40] + ks[43:], H1, 0, 0), (100, 3, 40 * H1))
        self.assertEqual(ck.holes(ks[:40] + ks[43:], H1, 50 * H1, 0), (50, 0, None))
        self.assertEqual(ck.holes([], H1, 0, 0), (0, 0, None))

    def test_trades_against_candles(self):
        now = ms(2026, 3, 4, 6)
        w = World(ms(2026, 3, 3), now, seed=32)
        fp, m5 = w.print_of(ms(2026, 3, 3), now), w.big["5m"][:360]
        n, gap = ck.flow_agree(fp, m5, now)
        self.assertEqual(n, 24)
        self.assertAlmostEqual(gap, 0.0, places=9)
        fp.add(w.m1[-1].c, sum(k.v for k in m5[-24 * 12:]) * 0.01, True, now - 3 * H1)
        self.assertAlmostEqual(ck.flow_agree(fp, m5, now)[1], 1.0, delta=0.1)
        fp.uncover(ms(2026, 3, 4), ms(2026, 3, 4, 1))                                          # heure incomplète : pas comparée
        self.assertEqual(ck.flow_agree(fp, m5, now)[0], 23)

    def test_history_against_candles(self):
        h1 = World(ms(2026, 3, 1), ms(2026, 3, 9), seed=33).big["1h"]
        D = [(k.t // DAY, k.c, k.v) for k in resample(h1, DAY)][:7]
        now = ms(2026, 3, 8)
        self.assertEqual(ck.long_agree(D, h1, now), (7, []))
        d = D[4][0]
        self.assertEqual(ck.long_agree(D[:4] + [(d, D[4][1] * 1.01, D[4][2])] + D[5:], h1, now), (7, [(d, "clôture")]))
        self.assertEqual(ck.long_agree(D[:4] + [(d, D[4][1], D[4][2] * 1.01)] + D[5:], h1, now), (7, [(d, "volume")]))
        self.assertEqual(ck.long_agree(D, h1[30:], now)[0], 5)                                  # il manque des heures : ces jours-là ne sont pas comparés

    def test_an_official_figure_that_stopped(self):
        """Chiffre officiel américain qui n'est plus publié : signalé au rythme de SA série, pas avant."""
        now, rows = ms(2026, 12, 1), {}
        for sid, (_, freq, lag, _u) in fred_mod.SERIES.items():
            step = ck.FREQ_DAYS.get(freq)
            if step:
                rows[sid] = [(now - (step + lag) * DAY, 1.0)]
        self.assertEqual(ck.late_series(rows, now), [])
        sid = next(iter(rows))
        rows[sid] = [(rows[sid][0][0] - 40 * DAY, 1.0)]
        self.assertEqual([x[0] for x in ck.late_series(rows, now)], [sid])


class WholeTerminalTest(unittest.TestCase):
    """Un terminal entier sur une bourse inventée, dont on abîme les données."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.start, cls.now = ms(2026, 2, 1), ms(2026, 3, 11, 10, 7)
        cls.world = Bourse(cls.start, cls.now + DAY, seed=34)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.w = w = self.world
        w.now = self.now
        w.__dict__.pop("candles", None)
        d = Path(self.tmp.name) / self.id().rsplit(".", 1)[1]
        self.app = App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=str(d), port=0), env_path=d / ".env", make_source=lambda c: w,
                       make_hub=lambda c, s: None)
        self.app.started -= 600                                                               # allumé depuis dix minutes
        for sym, m in self.app.service.markets.items():
            m.store.history_start = self.start
        self.refresh()
        self.m = self.app.service.markets["BTCUSDT"]
        self.fp = w.print_of(self.now - 25 * H1 - self.now % H1, self.now, 5.0)
        self.m.trades = SimpleNamespace(fp=self.fp, status=lambda: {})
        make_pack(d / "packs", w, ms(2026, 3, 10) // DAY)
        self.m.long = lh.LongHistory("BTCUSDT", None, packs=d / "packs")
        self.app.heat = {"BTCUSDT": SimpleNamespace(loop_error="", status=lambda: {k: {"name": n, "last": self.heat[k], "error": None} for k, n in (("binance", "Binance"), ("okx", "OKX"))})}
        self.app.liqmaps = {"BTCUSDT": SimpleNamespace(map=SimpleNamespace(fed=self.now - self.now % H1 - H1), state={})}
        self.clear()

    def refresh(self):
        self.app.service.refresh_all()
        for m in self.app.service.markets.values():
            m.store._ctx_due["px"] = 0.0
            m.store.refresh_context()
        self.heat = {"binance": self.w.now - 20_000, "okx": self.w.now - 30_000}
        self.clear()

    def clear(self):
        self.app._checks.clear()

    def look(self, sym="BTCUSDT"):
        self.clear()
        return self.app.checkup(sym)

    def ok(self, c):
        return {k["id"]: k["ok"] for k in c["checkList"]}

    def spoil(self, name, t, **kw):
        a = getattr(self.m.store, name)
        i = next(i for i, k in enumerate(a) if k.t == t)
        r = dict(zip(("t", "o", "h", "l", "c", "v", "tb", "q", "bq"), a[i].row()))
        a[i] = Candle(*{**r, **{k: r[k] + v for k, v in kw.items()}}.values())

    def test_all_is_well(self):
        c = self.look()
        self.assertEqual((c["state"], c["issues"], c["redo"], c["others"]), ("ok", [], None, []))
        ok = self.ok(c)
        self.assertEqual([k for k, v in ok.items() if v is not True], [])
        self.assertTrue({"h1m5", "m5m1", "holes", "flow", "prof", "px", "oi", "long", "calc"} <= set(ok))
        self.assertTrue(all(r["state"] in ("ok", "off") for g in c["groups"] for r in g["rows"]))
        json.dumps(c)
        self.assertEqual(self.app.data_line(), f"à jour et justes ({c['sources']} sources suivies, {c['checks']} recoupements)."
                         if c["checks"] >= self.look("SOLUSDT")["checks"] else self.app.data_line())

    def test_a_wrong_candle_is_found_and_repaired_alone(self):
        t = ms(2026, 3, 10, 14)
        good = [k.row() for k in self.m.store.h1]
        self.spoil("h1", t, h=700.0)
        c = self.look()
        self.assertEqual((c["state"], c["redo"], self.ok(c)["h1m5"]), ("warn", t, False))
        self.assertIn("relues automatiquement", next(k["text"] for k in c["checkList"] if k["id"] == "h1m5"))
        self.app._watched = 0.0
        self.app.watch_data()                                                                 # le contrôle de fond (toutes les 5 minutes, page fermée ou non)
        self.assertEqual(self.m.store._redo, t)
        self.refresh()
        self.assertEqual([k.row() for k in self.m.store.h1], good)
        c = self.look()
        self.assertEqual((c["state"], c["redo"]), ("ok", None))
        self.assertEqual(self.m.trackers["D"].snapshot(self.m.store.forming_h1())["prev"]["high"], max(k.h for k in self.w.minutes(ms(2026, 3, 10), ms(2026, 3, 11))))

    def test_missing_candles_come_back(self):
        t = ms(2026, 3, 9, 8)
        self.m.store.m5 = [k for k in self.m.store.m5 if not t <= k.t < t + 6 * M5]
        c = self.look()
        self.assertEqual((self.ok(c)["holes"], c["redo"], c["state"]), (False, t, "warn"))
        self.assertIn("6 bougies manquantes", next(k["text"] for k in c["checkList"] if k["id"] == "holes"))
        self.app.watch_data(0)
        self.refresh()
        c = self.look()
        self.assertEqual((c["state"], self.ok(c)["holes"]), ("ok", True))

    def test_minutes_the_exchange_never_had(self):
        """Maintenance de Binance : ces minutes n'existent nulle part. Redemandées une fois, puis dites absentes, sans alarme permanente."""
        t, real = ms(2026, 3, 9, 8), World.candles
        self.w.candles = lambda s, iv, a, b: [k for k in real(self.w, s, iv, a, b) if not (iv == "5m" and t <= k.t < t + 6 * M5)]
        self.m.store.m5 = [k for k in self.m.store.m5 if not t <= k.t < t + 6 * M5]
        self.app.watch_data(0)
        self.refresh()
        self.app.watch_data(0)
        c = self.look()
        hole = next(k for k in c["checkList"] if k["id"] == "holes")
        self.assertTrue(hole["ok"])
        self.assertIn("absentes chez Binance aussi", hole["text"])
        self.assertEqual(c["state"], "ok")

    def test_prices_that_stop(self):
        self.w.now += 4 * M1                                                                   # plus rien ne se relit depuis 4 minutes
        self.app.service.errors["BTCUSDT"] = "URLError: <urlopen error timed out>"
        c = self.look()
        self.assertEqual((c["state"], c["text"], c["issues"][0]["name"]), ("bad", "Prix arrêtés", "Bougies"))
        self.assertIn("ne répond pas", c["issues"][0]["why"])
        self.assertIn("prix arrêtés", self.app.data_line())
        o = self.look("SOLUSDT")["others"]
        self.assertEqual([x["symbol"] for x in o], ["BTCUSDT"])
        self.app.service.errors.clear()
        self.refresh()
        self.assertEqual(self.look()["state"], "ok")

    def test_maps_that_stop(self):
        """Carnet en couleurs et carte des liquidations : une bourse absente est nommée, une boucle arrêtée se voit."""
        rows = lambda c: {r["id"]: r for g in c["groups"] for r in g["rows"]}
        self.assertEqual((rows(self.look())["heat"]["state"], rows(self.look())["heat"]["note"]), ("ok", None))
        self.heat["okx"] = self.now - 2 * H1
        self.assertEqual((self.look()["state"], rows(self.look())["heat"]["note"]), ("ok", "sans OKX"))
        self.heat["binance"] = self.now - 10 * M1
        self.app.heat["BTCUSDT"].loop_error = "résumé : ValueError"
        c = self.look()
        self.assertEqual((c["state"], [i["id"] for i in c["issues"]], c["issues"][0]["text"]), ("warn", ["heat"], "dernière donnée il y a 10 min"))
        self.heat["binance"] = self.now
        self.app.liqmaps["BTCUSDT"].map.fed -= 5 * H1
        self.assertEqual([i["id"] for i in self.look()["issues"]], ["liqmap"])

    def test_a_calculation_in_error(self):
        """Avant, une erreur de calcul était avalée : la partie restait vide sans un mot."""
        m = self.m
        self.assertEqual(m.attempt("profil", lambda: 7), 7)
        self.assertIsNone(m.attempt("profil", lambda: 1 / 0))
        c = self.look()
        self.assertFalse(self.ok(c)["calc"])
        self.assertIn("ZeroDivisionError", next(k["text"] for k in c["checkList"] if k["id"] == "calc"))
        m.attempt("profil", lambda: 7)
        self.assertTrue(self.ok(self.look())["calc"])

    def test_figures_that_disagree(self):
        def bad(**kw):
            return [k for k, v in self.ok(self.look()).items() if v is False]
        self.assertEqual(bad(), [])
        self.fp.add(50_000.0, sum(k.v for k in self.m.store.m5[-288:]) * 0.02, True, self.now - 5 * H1)          # 2 % de transactions en trop
        self.assertEqual(bad(), ["flow"])
        self.m.trades.fp = self.w.print_of(self.now - 3 * H1, self.now, 5.0)
        with mock.patch.dict(self.m.store.ctx, {"spot": self.m.price() * 1.03}):
            self.assertEqual(bad(), ["px"])
        D = self.m.long.days
        i, v = len(D) - 3, D.v[len(D) - 3]
        D.v[i] = v * 1.05
        self.assertEqual(bad(), ["long"])
        D.v[i] = v
        oi_t = self.m.store.oi_t
        self.m.store.oi_t = oi_t[:-200] + oi_t[-150:]
        self.assertEqual(bad(), ["oi"])
        self.m.store.oi_t = oi_t
        real = self.m.session_profile

        def half(kind, *a, **k):
            p = dict(real(kind, *a, **k))
            p["rows"] = [[r[0], r[1] * 0.9, *r[2:]] for r in p["rows"]]
            return p
        with mock.patch.object(self.m, "session_profile", half):
            self.assertEqual(bad(), ["prof"])
        self.assertEqual(bad(), [])

    def test_the_background_check_is_gentle(self):
        """Au plus toutes les 5 minutes ; une erreur du contrôle lui-même n'arrête rien et se lit dans l'état du terminal."""
        self.app.watch_data(0)
        with mock.patch.object(ck, "gather", side_effect=AssertionError("ne doit pas être appelé")) as g:
            self.app.watch_data()
            g.assert_not_called()
        self.clear()
        with mock.patch.object(ck, "gather", side_effect=ValueError("abîmé")):
            self.app.watch_data(0)
        self.assertIn("ValueError: abîmé", self.app.service.errors["contrôle BTCUSDT"])
        self.app.watch_data(0)
        self.assertNotIn("contrôle BTCUSDT", self.app.service.errors)

    def test_one_reading_every_five_seconds(self):
        with mock.patch.object(ck, "gather", wraps=ck.gather) as g:
            for _ in range(5):
                self.app.checkup("BTCUSDT")
            self.assertEqual(g.call_count, 2)                                                 # une fois par paire
            with mock.patch.object(time, "time", return_value=time.time() + 6):
                self.app.checkup("BTCUSDT")
            self.assertEqual(g.call_count, 3)                                                 # l'autre paire : toutes les 30 secondes
        with self.assertRaises(KeyError):
            self.app.checkup("DOGEUSDT")

    def test_page_telegram_and_chat(self):
        """La même lecture partout : menu d'état de la page, commande /etat, discussion avec Claude."""
        self.spoil("m5", ms(2026, 3, 11, 9), v=5.0)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{httpd.server_address[1]}/api/checkup"
            c = json.loads(urllib.request.urlopen(url + "?symbol=btcusdt", timeout=10).read())
            self.assertEqual((c["symbol"], c["state"]), ("BTCUSDT", "warn"))
            self.assertEqual({g["id"] for g in c["groups"]} & {"px", "flow", "hist"}, {"px", "flow", "hist"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url + "?symbol=DOGE", timeout=10)
            self.assertIn(e.exception.code, (400, 404))
        finally:
            httpd.shutdown()
            httpd.server_close()
        line = next(x for x in self.app.bot_status().split("\n") if x.startswith("Données : "))
        self.assertIn("à surveiller (BTC)", line)
        self.assertIn("écart", line)
        r = json.loads(TerminalTools(self.app).run("controle_des_donnees", {"paire": "BTCUSDT"}))
        self.assertIn("à surveiller", r["conclusion"])
        self.assertTrue(any(v.startswith("ÉCART") for v in r["recoupements"].values()))
        self.assertIn("Prix et bougies", r["sources"])

    def test_the_first_seconds(self):
        """Juste après le démarrage : « chargement », pas « erreur »."""
        d = Path(self.tmp.name) / "neuf"
        app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=str(d), port=0), env_path=d / ".env", make_source=lambda c: self.w, make_hub=lambda c, s: None)
        c = app.checkup("BTCUSDT")
        self.assertEqual((c["state"], c["ready"], c["issues"]), ("wait", False, []))
        self.assertEqual(app.data_line(), "chargement en cours.")
        app.watch_data(0)
        self.assertEqual(app.service.errors, {})


if __name__ == "__main__":
    unittest.main()
