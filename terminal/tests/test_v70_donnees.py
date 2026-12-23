"""V70, deuxième partie : des données justes et à jour. Un test par défaut corrigé.

Prix (bougies relues, trous réparés), réglages, transactions, sources extérieures, page Quant, VWAP, poches de liquidation, chat."""
from __future__ import annotations
import csv
import functools
import gzip
import io
import json
import math
import os
import random
import re
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config as config_mod
import prefsync
import server
from alerts import assistant as A
from alerts.terminaltools import TerminalTools, _profile_summary
from config import Config
from data import cexflow, derivs, external, heatbook, oiarchive, opendata, spotprof
from data import longhist as lh
from data import trades as tr
from data.files import write_text
from data.store import DataStore, REREAD, merge
from engine import bias, fine, indicators, lecture, liqsweep, macro, sessionvp, subcharts, tpo, vpx, vwapx
from engine import signals as sg
from engine import footprint as fpm
from engine.atr import Candle, avg_price, resample
from engine.liqmap import LiqMap, Totals
from engine.liquidity import Bands, LiqEngine, band_of
from engine.periods import KINDS, PeriodTracker
from ingest.core import META_KEEP, HttpClient
from ingest.hub import QuantHub
from quant import drivers
from quant.flow import TickCvd
from quant.whales import Grouper
from service import Service
from tests.test_assistant import FakeService, cfg as chat_cfg, fake_sdk, resp
from tests.test_bias import synth as bias_synth
from tests.test_v68 import DeskCase
from tests.test_v70 import DAY, H1, M1, M5, World, hand_rows, make_pack, ms, old_days

ROOT = Path(__file__).resolve().parent.parent
K = lambda t, o, h, lo, c, v=1.0, tb=0.5: Candle(t, o, h, lo, c, v, tb, v * (h + lo + c) / 3, tb * (h + lo + c) / 3)


class CandlesTest(unittest.TestCase):
    """Une bougie peut encore changer juste après sa clôture : elle est relue, et tout ce qui en dépend suit."""

    def setUp(self):
        self.w = World(ms(2026, 3, 2), ms(2026, 3, 9, 10, 2), seed=21)
        self.st = DataStore(self.w, "BTCUSDT", ms(2026, 3, 2))
        self.st.history_start = self.w.start
        self.st.refresh()

    def test_merge(self):
        k = lambda *ts: [K(t, 1, 2, 0.5, 1) for t in ts]
        a = k(1, 2, 3, 5)
        new = [K(3, 9, 9, 9, 9), K(4, 4, 4, 4, 4), K(5, 5, 5, 5, 5), K(6, 6, 6, 6, 6)]
        merge(a, new)
        self.assertEqual([x.t for x in a], [1, 2, 3, 4, 5, 6])                       # la bougie qui manquait a pris sa place
        self.assertEqual([x.o for x in a], [1, 1, 9, 4, 5, 6])                       # les autres ont leur dernière version
        merge(a, [])
        self.assertEqual(len(a), 6)
        b = []
        merge(b, k(1, 2))
        self.assertEqual(len(b), 2)

    def test_closed_candles_are_read_again(self):
        """Transaction arrivée une seconde après la clôture : la bougie fermée est corrigée au passage suivant (avant : fausse pour toujours)."""
        t = self.w.now - self.w.now % H1 - H1                                        # la dernière heure fermée
        good = next(k for k in self.st.h1 if k.t == t).row()
        i = next(i for i, k in enumerate(self.st.h1) if k.t == t)
        self.st.h1[i] = Candle(*good[:2], good[2] - 5, *good[3:5], good[5] * 0.9, *good[6:])
        n = self.st.repaired
        self.w.calls.clear()
        self.st.refresh()
        self.assertEqual(next(k for k in self.st.h1 if k.t == t).row(), good)
        self.assertEqual(self.st.repaired, n)                                        # relecture ordinaire : rien d'ancien n'a changé
        asked = {iv: self.w.now - a for iv, a, b in self.w.calls}
        self.assertLess(asked["1h"], REREAD * H1)                                    # et seulement trois bougies redemandées
        self.assertLess(asked["5m"], REREAD * M5)
        self.assertLessEqual(asked["1m"], REREAD * M1)

    def test_a_hole_is_read_again_and_repaired(self):
        t = ms(2026, 3, 8, 14)
        for name, step in (("h1", H1), ("m5", M5)):
            setattr(self.st, name, [k for k in getattr(self.st, name) if not t <= k.t < t + 2 * H1])
        self.assertTrue(self.st.reread(t))
        self.assertFalse(self.st.reread(t))                                          # au plus une fois par heure au même endroit
        ok, self.w.candles = self.w.candles, mock.Mock(side_effect=OSError("panne"))
        with self.assertRaises(OSError):
            self.st.refresh()
        self.w.candles = ok
        n = self.st.repaired
        self.st.refresh()                                                            # après la panne, la relecture reste à faire
        self.assertGreater(self.st.repaired, n)
        for name, step in (("h1", H1), ("m5", M5)):
            ts = [k.t for k in getattr(self.st, name)]
            self.assertEqual(ts, list(range(ts[0], ts[-1] + 1, step)), name)
        self.w.calls.clear()
        self.st.refresh()
        self.assertLess(self.w.now - next(a for iv, a, b in self.w.calls if iv == "1h"), REREAD * H1)      # une seule fois
        self.w.now += H1
        self.assertTrue(self.st.reread(t))

    def test_open_interest_published_late(self):
        """Un relevé sauté par la bourse, publié plus tard : redemandé et mis à sa place (avant : trou pour toujours)."""
        real = self.w.open_interest
        gap = self.w.now - self.w.now % M5 - 40 * M5
        st = DataStore(self.w, "BTCUSDT", self.w.start)
        st.history_start = self.w.start
        self.w.open_interest = lambda s, p, a, b: [x for x in real(s, p, a, b) if x[0] != gap]
        st.refresh()
        self.assertNotIn(gap - M5, st.oi)
        self.w.open_interest = real
        for _ in range(4):                                                           # au plus une recherche par quart d'heure
            self.w.now += 6 * M1
            st.refresh()
        self.assertIn(gap - M5, st.oi)
        self.assertEqual(st.oi_t, sorted(st.oi))
        self.assertEqual(st.oi_v, [st.oi[t] for t in st.oi_t])
        self.assertTrue(all(b - a == M5 for a, b in zip(st.oi_t, st.oi_t[1:])))

    def test_old_five_minute_candles_are_given_back(self):
        """Terminal allumé des semaines : la mémoire ne grossit pas."""
        self.st.m5_old = [K(self.w.now - 90 * DAY + i * M5, 1, 1, 1, 1) for i in range(500)]
        self.st._m5_old_try = time.time()
        self.st.refresh()
        self.assertEqual(self.st.m5_old, [])
        self.assertTrue(self.st.m5)

    def test_context(self):
        """Funding relu dès qu'un versement tombe ; ratio long / short au quart d'heure ; heure de chaque lecture gardée."""
        now, paid = self.w.now, []
        self.w.premium_index = lambda s: {"mark": 50_000.0, "index": 50_000.0, "funding": 0.0001, "next_funding": self.next}
        self.w.funding_history = lambda s, a, b: paid.append(self.w.now) or [(now - 5 * H1, 0.0001)]
        ls = []
        self.w.long_short = lambda s, p, a, b, k="global": ls.append(p) or [(now, 1.2, 0.55)]
        self.w.spot_price = lambda s: 50_001.0
        self.w.coinbase_price = lambda p: (_ for _ in ()).throw(OSError("coinbase"))
        self.next = now + 3 * H1
        self.st.refresh_context()
        self.st.refresh_context()
        self.assertEqual((len(paid), set(ls)), (1, {"15m"}))
        self.assertEqual(self.st.ctx_at["funding"], now)
        self.assertNotIn("coinbase", self.st.ctx_at)
        self.assertIn("coinbase", self.st.ctx["errors"])
        self.w.now, self.next = self.next + M1, self.next + 8 * H1                      # l'heure du versement est passée
        self.st.refresh_context()
        self.assertEqual(len(paid), 2)

    def test_a_candle_is_small_and_still_a_candle(self):
        k = K(5, 1.0, 2.0, 0.5, 1.5)
        self.assertEqual(k, K(5, 1.0, 2.0, 0.5, 1.5))
        self.assertNotEqual(k, K(5, 1.0, 2.0, 0.5, 1.6))
        self.assertFalse(hasattr(k, "__dict__"))
        self.assertIn("Candle(t=5", repr(k))
        self.assertEqual(Candle(1, 2, 3, 4, 5).row(), (1, 2, 3, 4, 5, 0.0, 0.0, 0.0, 0.0))


class SpotCandlesTest(unittest.TestCase):
    def test_closed_candles_are_read_again(self):
        """Profils du comptant : mêmes règles que les perpétuels, les trois dernières bougies fermées sont relues."""
        now, calls = ms(2026, 3, 9, 10, 2), []

        def get(iv, a, b):
            calls.append((iv, a))
            step = M5 if iv == "5m" else H1
            return [Candle(t, 100.0, 101.0, 99.0, 100.5, 10.0 + t // step % 7, 4.0, 1_000.0) for t in range(a - a % step, b + 1, step)]
        sp = spotprof.SpotProfiles("BTCUSDT", get, now_ms=lambda: now, autostart=False)
        sp.refresh()
        want = {n: [k.row() for k in getattr(sp, n)] for n in ("m5", "h1")}
        for n in want:
            a = getattr(sp, n)
            a[-2] = Candle(*a[-2].row()[:5], 0.5, 0.1, 50.0)                              # bougie fermée, lue une seconde trop tôt
        calls.clear()
        sp.refresh()
        self.assertEqual({n: [k.row() for k in getattr(sp, n)] for n in want}, want)
        asked = {iv: now - a for iv, a in calls}
        self.assertLess(asked["5m"], REREAD * M5)
        self.assertLess(asked["1h"], REREAD * H1)


class SpotCurveTest(unittest.TestCase):
    def test_closed_candles_are_read_again(self):
        """Delta et CVD du comptant sous le graphique : la dernière bougie fermée, lue trop tôt, est corrigée au passage suivant."""
        now, wall, asked = ms(2026, 3, 9, 10, 2), [1_000.0], []
        rows = lambda a, b: [Candle(t, 100.0, 101.0, 99.0, 100.5, 10.0 + t // H1 % 7, 4.0, 1_000.0) for t in range(a - a % H1, b + 1, H1)]
        app = server.App.__new__(server.App)
        app.source = SimpleNamespace(now_ms=lambda: now, spot_candles=lambda sym, tf, a, b: asked.append(a) or rows(a, b))
        app.fund_lock, app._spot = threading.Lock(), {}
        with mock.patch.object(server.time, "time", lambda: wall[0]):
            want = [k.row() for k in app.spot_rows("BTCUSDT", "1h", now - DAY)[0]]
            got = app._spot[("BTCUSDT", "1h")]["rows"]
            got[-2] = Candle(*got[-2].row()[:5], 0.5, 0.1, 50.0)
            wall[0] += 21
            self.assertEqual([k.row() for k in app.spot_rows("BTCUSDT", "1h", now - DAY)[0]], want)
        self.assertLess(now - asked[-1], REREAD * H1)


class RecountTest(unittest.TestCase):
    """Bougie ancienne corrigée : tous les niveaux sont recomptés, et valent ceux d'un terminal qui vient de démarrer."""

    def market(self, w):
        m = Service(w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=self.tmp.name)).markets["BTCUSDT"]
        m.store.history_start = w.start
        m.update()
        return m

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.w = World(ms(2026, 2, 20), ms(2026, 3, 9, 10, 2), seed=22)

    def levels(self, m):
        out = {}
        for k, x in m.trackers.items():
            s = x.snapshot(m.store.forming_h1())
            out[k] = (s["open"], s["high"], s["low"], s["vwap"], s["prev"] and {a: s["prev"][a] for a in ("open", "high", "low", "close")})
        out["avwap"], out["naked"] = m.avwap.snapshot(m.store.forming_h1()), m.naked_list("D")
        out["day"] = [k.row() for k in m.chart_candles("1d")]
        out["liq"] = m.liq.totals()
        return out

    def test_after_a_repair_like_a_fresh_start(self):
        m, t = self.market(self.w), ms(2026, 3, 8, 14)
        for name in ("h1", "m5"):                                                   # une vieille bougie fausse : plus haut d'hier inventé
            a = getattr(m.store, name)
            i = next(i for i, k in enumerate(a) if k.t == t)
            r = a[i].row()
            a[i] = Candle(r[0], r[1], r[2] + 9_000, *r[3:5], r[5] * 3, *r[6:])
        m.recount()
        m.update()
        wrong = self.levels(m)
        self.assertGreater(wrong["D"][4]["high"], 55_000)
        m.store.reread(t)
        m.update()                                                                  # la relecture la corrige, et tout suit dans le même passage
        self.assertEqual(self.levels(m), self.levels(self.market(self.w)))
        self.assertLess(self.levels(m)["D"][4]["high"], 55_000)

    def test_last_trade_of_the_day_after_midnight(self):
        """Dernière transaction d'hier reçue après la première lecture de minuit : la clôture d'hier est corrigée partout."""
        self.w.now = ms(2026, 3, 9) + 2_000
        real, last = self.w.candles, ms(2026, 3, 8, 23)

        def early(s, iv, a, b):
            return [Candle(k.t, k.o, k.h, k.l, k.c - 7.0, k.v, k.tb, k.q, k.bq) if iv == "1h" and k.t == last else k for k in real(s, iv, a, b)]
        self.w.candles = early
        m = self.market(self.w)
        good = resample(self.w.minutes(last, last + H1), H1)[0].c
        close = lambda: (m.trackers["D"].snapshot(m.store.forming_h1())["prev"]["close"], m.chart_candles("1d")[-2].c)
        self.assertEqual(close(), (good - 7.0, good - 7.0))
        self.w.candles = real
        self.w.now += 5_000
        m.update()
        self.assertEqual(close(), (good, good))

    def test_same_change_over_24_hours_everywhere(self):
        """Le « 24 h » de la barre du haut et celui du contexte : un seul calcul, au prix d'il y a 24 heures exactement."""
        svc = Service(self.w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=self.tmp.name))
        m = svc.markets["BTCUSDT"]
        m.store.history_start = self.w.start
        m.update()
        m.ready = True
        p0 = m._price_at(self.w.now - DAY)
        k = self.w.minutes(self.w.now - DAY - self.w.now % M5, self.w.now - DAY + M5)
        self.assertTrue(min(x.l for x in k) <= p0 <= max(x.h for x in k))
        want = (m.price() / p0 - 1) * 100
        self.assertAlmostEqual(m.context()["price"]["d24h"], want, places=9)
        one = svc.prices()["symbols"][0]
        self.assertAlmostEqual(one["change24"], want, places=9)
        seen = self.w.minutes(self.w.now - DAY, self.w.now)                               # plus bas et plus haut des mêmes 24 heures, à 5 minutes près
        self.assertTrue(min(x.l for x in seen[5:]) >= one["lo24"] >= min(x.l for x in seen))
        self.assertTrue(max(x.h for x in seen[5:]) <= one["hi24"] <= max(x.h for x in seen))
        app = server.App.__new__(server.App)                                              # intérêt ouvert : panneau Marché et page Quant
        app.service, app.source = svc, self.w
        oi, st = app.lever_view("BTCUSDT")["oi"], m.store
        want = (st.oi_v[-1] / next(v for t, v in reversed(list(zip(st.oi_t, st.oi_v))) if t <= st.oi_t[-1] - DAY) - 1) * 100
        self.assertNotEqual(want, 0.0)
        self.assertAlmostEqual(m.context()["oi"]["d24h"], want, places=9)
        self.assertAlmostEqual(oi["chg24h"] * 100, want, places=9)
        self.assertIsNone(m.oi_change(3_000 * DAY))                                       # avant le premier relevé
        # le prix vient de traverser la poche de vendeurs la plus proche : plus nulle part « menacée »
        short = min((p for p in m.liq.pools(m.price(), m.price() * 0.1, keep_pct=0.0, per_side=99)["pools"] if p["side"] == "short"), key=lambda p: p["price"])
        k = st.m5[-1]
        st.m5[-1] = Candle(k.t, k.o, short["hi"] * 1.0001, k.l, k.c, k.v, k.tb)
        seen = m.state("1h")["liquidity"]["pools"], app.lever_view("BTCUSDT")["stops"]["shorts"]["top"]
        self.assertTrue(all(p["price"] > short["hi"] for ps in seen for p in ps if p.get("side", "short") == "short"), seen)


class VwapTest(unittest.TestCase):
    """VWAP et bandes : comparés à un calcul direct sur les transactions."""

    @classmethod
    def setUpClass(cls):
        cls.w = World(ms(2026, 2, 25), ms(2026, 3, 6), seed=23, wild=25.0)
        cls.h1, cls.m5 = cls.w.big["1h"], cls.w.big["5m"]

    def direct(self, a, b):
        v = pv = p2 = 0.0
        for _, p, q, _ in self.w.trades(a, b):
            v, pv, p2 = v + q, pv + p * q, p2 + p * p * q
        return pv / v, math.sqrt(p2 / v - (pv / v) ** 2)

    def test_day_week_month_and_anchor(self):
        end = ms(2026, 3, 5, 15)
        hs = [k for k in self.h1 if k.t < end]
        times = [k.t for k in hs]
        r = vwapx.series(hs, times, H1, [("ancre", ms(2026, 3, 1, 7))])
        for kind, start in (("D", ms(2026, 3, 5)), ("W", ms(2026, 3, 2)), ("M", ms(2026, 3, 1))):
            vw, sd = self.direct(start, end)
            self.assertAlmostEqual(r["vwap"][kind][-1], vw, places=4)
            self.assertAlmostEqual(r["sd"][kind][-1] / sd, 1.0, delta=0.03)                       # bandes justes même sur des bougies d'une heure
        self.assertAlmostEqual(r["avwap"][0]["v"][-1], self.direct(ms(2026, 3, 1, 7), end)[0], places=4)
        i = times.index(ms(2026, 3, 5))
        self.assertIn(i, r["cuts"]["D"])                                                         # la page coupe la ligne à chaque remise à zéro
        self.assertAlmostEqual(r["vwap"]["D"][i], self.direct(ms(2026, 3, 5), ms(2026, 3, 5, 1))[0], places=4)       # et repart de la première bougie
        self.assertAlmostEqual(r["vwap"]["D"][i - 1], self.direct(ms(2026, 3, 4), ms(2026, 3, 5))[0], places=4)

    def test_bands_were_too_narrow(self):
        """Sans les mouvements à l'intérieur des bougies, l'écart-type du jour était trop petit."""
        a, b = ms(2026, 3, 4), ms(2026, 3, 5)
        ks = [k for k in self.h1 if a <= k.t < b]
        v = sum(k.v for k in ks)
        vw = sum(avg_price(k) * k.v for k in ks) / v
        old = math.sqrt(sum(avg_price(k) ** 2 * k.v for k in ks) / v - vw * vw)
        new = math.sqrt(sum((avg_price(k) ** 2 + vwapx.INNER * (k.h - k.l) ** 2) * k.v for k in ks) / v - vw * vw)
        true = self.direct(a, b)[1]
        self.assertLess(old, true)
        self.assertLess(abs(new / true - 1), abs(old / true - 1))

    def test_one_minute_chart_moves_every_minute(self):
        """Graphique 1 minute : la VWAP du jour avance à chaque minute (avant : une fois par heure, jusqu'à 3,7 % d'écart)."""
        w = World(ms(2026, 2, 25), ms(2026, 3, 6, 9, 40), seed=24)
        with tempfile.TemporaryDirectory() as tmp:
            m = Service(w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=tmp)).markets["BTCUSDT"]
            m.store.history_start = w.start
            m.update()
            for tf in ("1m", "5m", "1h"):
                r = m.vwap_series(tf)
                d = [x for x in r["vwap"]["D"][-30:] if x is not None]
                if tf == "1m":
                    self.assertEqual(len(set(d)), len(d))
                v = pv = 0.0
                for _, p, q, _ in w.trades(ms(2026, 3, 6), w.now):
                    v, pv = v + q, pv + p * q
                self.assertAlmostEqual(d[-1], pv / v, delta=0.5, msg=tf)

    def test_months_have_28_to_31_days(self):
        self.assertEqual(vwapx._ends([ms(2026, 1, 1), ms(2026, 2, 1), ms(2026, 3, 1)], 30 * DAY)[:2], [ms(2026, 2, 1), ms(2026, 3, 1)])
        self.assertEqual(vwapx._ends([0, M5], M5), [M5, 2 * M5])


class FilesAndSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = self.dir / ".env"
        env = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith("TERMINAL_")}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_a_file_is_replaced_at_once(self):
        p = self.dir / "sous" / "x.json"
        write_text(p, "un")
        with mock.patch("os.replace", side_effect=OSError("disque plein")):
            with self.assertRaises(OSError):
                write_text(p, "deux")
        self.assertEqual(p.read_text(encoding="utf-8"), "un")                          # l'ancien est toujours là
        self.assertEqual([f.name for f in p.parent.iterdir()], ["x.json"])             # et rien ne traîne
        write_text(p, "trois", 0o600)
        self.assertEqual(p.read_text(encoding="utf-8"), "trois")
        if os.name == "posix":
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_numbers_written_by_hand(self):
        n = lambda s: config_mod.number(s, 7)
        for text, want in (("10,5", 10.5), ("20 $", 20), ("1 000", 1000), ("1.000.000", 1_000_000), ("1,234.5", 1234.5), ("1.234,5", 1234.5), ("-3", -3),
                           ("", 7), ("abc", 7), (12, 12.0), ("1\u202f500", 1500)):
            self.assertEqual(n(text), want, text)
        self.assertEqual([config_mod.day_text(x, "2024-01-01") for x in ("2025-03-04", "04/03/2025", "mars")], ["2025-03-04", "2025-03-04", "2024-01-01"])

    def test_a_typo_no_longer_stops_the_terminal(self):
        self.env.write_text('TERMINAL_PORT=8770   # mon port\nTERMINAL_REFRESH_SECONDS=10,5\nTERMINAL_CHAT_BUDGET="25 $"\nTERMINAL_ANCHOR_DATE=01/02/2025\n'
                            f"TERMINAL_DATA_DIR={self.dir}/mes données #2\nTERMINAL_WHALE_USD=deux millions\n", encoding="utf-8")
        c = config_mod.load_config(self.env)
        self.assertEqual((c.port, c.refresh_seconds, c.chat_budget, c.anchor_date), (8770, 10, 25.0, "2025-02-01"))
        self.assertTrue(str(c.data_dir).endswith("#2"))                                 # un nom de dossier peut contenir #
        self.assertEqual(c.whale_usd, Config().whale_usd)
        self.env.write_text("TERMINAL_ALERT_TF=4h   # plus calme\nTERMINAL_CHAT_MODEL='a # b'  \nTERMINAL_SIGNALS=0 # en pause\n", encoding="utf-8")
        c = config_mod.load_config(self.env)
        self.assertEqual((c.alert_tf, c.chat_model, c.signal_on), ("4h", "a # b", False))      # le commentaire n'est pas dans la valeur, sauf entre guillemets

    def test_every_number_can_be_mistyped(self):
        """Chaque réglage chiffré, un par un : « abc » garde la valeur d'usine, et un nombre avec son unité est compris."""
        names = sorted(set(re.findall(r'num\("(TERMINAL_\w+)"', (Path(config_mod.__file__)).read_text(encoding="utf-8"))))
        self.assertGreater(len(names), 20)
        first = config_mod.load_config(self.env)
        for n in names:
            self.env.write_text(f"{n}=abc\n", encoding="utf-8")
            self.assertEqual(config_mod.load_config(self.env), first, n)
            self.env.write_text(f"{n}=50,0 jours\n", encoding="utf-8")
            config_mod.load_config(self.env)

    def test_env_written_by_the_notepad(self):
        """Un .env enregistré en ANSI par le Bloc-notes : les réglages s'enregistrent toujours."""
        self.env.write_bytes("# réglages\nTERMINAL_PORT=8765\nAUTRE=é\n".encode("cp1252"))
        config_mod.write_env(self.env, {"TERMINAL_PORT": "8800"})
        text = self.env.read_text(encoding="utf-8")
        self.assertIn("# réglages", text)
        self.assertIn("TERMINAL_PORT=8800", text)
        self.assertIn("AUTRE=é", text)

    def test_shared_settings_of_a_notepad_file(self):
        """Réglages recopiés entre deux ordinateurs : un fichier enregistré en ANSI par le Bloc-notes est lu comme au démarrage."""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            p.write_bytes("# réglés à la main\nTERMINAL_SIGNAL_MAX_WEEK=3\nTERMINAL_PORT=9000\nTELEGRAM_TOKEN=secret\n".encode("cp1252"))
            self.assertEqual(prefsync.read_env(p), {"TERMINAL_SIGNAL_MAX_WEEK": "3"})

    def test_62_days_of_trades_become_15_once(self):
        self.env.write_text("TERMINAL_FOOTPRINT_DAYS=62\n", encoding="utf-8")
        self.assertTrue(config_mod.migrate_env(self.env, self.dir / "data"))
        self.assertEqual(config_mod.load_config(self.env).footprint_days, 15)
        config_mod.write_env(self.env, {"TERMINAL_FOOTPRINT_DAYS": "62"})               # remis à la main : gardé
        config_mod.migrate_env(self.env, self.dir / "data")
        self.assertEqual(config_mod.load_config(self.env).footprint_days, 62)
        other = self.dir / "b.env"
        other.write_text("TERMINAL_FOOTPRINT_DAYS=30\n", encoding="utf-8")              # un choix à toi : gardé
        config_mod.migrate_env(other, self.dir / "data2")
        self.assertEqual(config_mod.load_config(other).footprint_days, 30)
        self.assertEqual(Config().footprint_days, 15)

    def two(self):
        cloud = self.dir / "cloud"
        cloud.mkdir()
        out = []
        for name in ("pc", "mac"):
            d = self.dir / name
            d.mkdir()
            env = d / ".env"
            env.write_text("TERMINAL_PORT=8765\nTERMINAL_REFRESH_SECONDS=5\nTERMINAL_FOOTPRINT_DAYS=15\nTELEGRAM_BOT_TOKEN=secret\n", encoding="utf-8")
            out.append(prefsync.PrefSync(d / "data", env, str(cloud)))
        return out

    def test_a_setting_changed_by_hand_is_kept(self):
        """Tu changes .env à la main sur le PC : le Mac le reçoit. Avant, son ancien réglage revenait effacer le tien."""
        pc, mac = self.two()
        mac.push_env()
        self.assertFalse(pc.pull(config_mod.write_env))
        time.sleep(0.02)
        config_mod.write_env(pc.env_path, {"TERMINAL_REFRESH_SECONDS": "9", "TERMINAL_PORT": "9000"})
        self.assertEqual(pc.by_hand(), {"TERMINAL_REFRESH_SECONDS"})
        self.assertFalse(pc.pull(config_mod.write_env))
        self.assertEqual(prefsync.read_env(pc.env_path)["TERMINAL_REFRESH_SECONDS"], "9")
        self.assertEqual(pc.by_hand(), set())
        self.assertTrue(mac.pull(config_mod.write_env))
        got = prefsync.read_env(mac.env_path)
        self.assertEqual(got["TERMINAL_REFRESH_SECONDS"], "9")
        self.assertIn("TERMINAL_PORT=8765", mac.env_path.read_text(encoding="utf-8"))   # le port reste propre à chaque ordinateur
        shared = "".join(p.read_text(encoding="utf-8") for p in (self.dir / "cloud").rglob("*") if p.is_file())
        self.assertNotIn("secret", shared)                                              # jamais un mot de passe

    def test_an_older_computer_does_not_bring_62_back(self):
        """Le Mac encore en V69 envoie « 62 jours » : la valeur remplacée par la V70 ne revient pas ; un vrai choix, si."""
        pc, mac = self.two()
        pc.pull(config_mod.write_env)
        old = {"TERMINAL_REFRESH_SECONDS": "5", "TERMINAL_FOOTPRINT_DAYS": "62"}
        mac.put("env", dict(old))
        for f in (self.dir / "cloud").rglob("*"):                                        # comme une V69 : sans numéro de version
            if f.is_file():
                f.write_text(f.read_text(encoding="utf-8").replace(f'"m": {prefsync.LEVEL}', '"m": 0').replace(f'"m":{prefsync.LEVEL}', '"m":0'), encoding="utf-8")
        pc.pull(config_mod.write_env)
        self.assertEqual(prefsync.read_env(pc.env_path)["TERMINAL_FOOTPRINT_DAYS"], "15")
        config_mod.write_env(mac.env_path, {"TERMINAL_FOOTPRINT_DAYS": "62"})
        mac.push_env()
        pc.pull(config_mod.write_env)
        self.assertEqual(prefsync.read_env(pc.env_path)["TERMINAL_FOOTPRINT_DAYS"], "62")


def archive(rows) -> bytes:
    """Archive aggTrades de Binance : (numéro, prix écrit, quantité, premier, dernier, heure, vendeur)."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", "agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    return b.getvalue()


class TradesTest(unittest.TestCase):
    """Transactions exactes : le bon pas de prix, et un rythme commun aux trois paires."""

    def rows(self, n=400, start=ms(2026, 3, 3), price=0.0022):
        rnd = random.Random(8)
        return [(i + 1, "0.0022" if i == 0 else f"{price + rnd.randint(-40, 40) * 1e-6:.6f}".rstrip("0"), 1000, i + 1, i + 1, start + i * 1000, "true" if i % 2 else "false") for i in range(n)]

    def test_the_price_step_is_read_on_many_prices(self):
        """Binance écrit 0.0022 pour 0.002200 : le premier prix seul donnait un pas cent fois trop gros."""
        self.assertEqual(fpm.tick_of("0.0022"), 0.0001)
        self.assertAlmostEqual(tr.archive_tick(archive(self.rows()))[1], 1e-6)
        self.assertAlmostEqual(fpm.finest(["0.0022"] * 150 + ["0.002213"]), 1e-6)
        self.assertAlmostEqual(fpm.finest(["109.5", "109.56"]), 0.01)
        self.assertIsNone(tr.archive_tick(archive([])))
        fp = tr.parse_day(archive(self.rows()))[0] if isinstance(tr.parse_day(archive(self.rows())), tuple) else tr.parse_day(archive(self.rows()))
        self.assertAlmostEqual(fp.tick, 1e-6)

    def sync(self, d, **kw):
        now = ms(2026, 3, 4, 1)
        return tr.TradeSync("PUMPUSDT", d, 3, get=lambda *a, **k: [], fetch=lambda u: archive(self.rows()) if "2026-03-03" in u else None, now_ms=lambda: now, rest_pause=0.0, **kw)

    def test_a_coarse_installation_repairs_itself(self):
        """Une installation d'avant, avec le mauvais pas : tout est relu une fois, au bon pas."""
        with tempfile.TemporaryDirectory() as d:
            ts = self.sync(d)
            ts.fp = fpm.Footprint(0.0001, 0.0001)
            ts.done.add(ms(2026, 3, 2))
            self.assertTrue(ts._finer(0.0022, 1e-6))
            self.assertAlmostEqual(ts.fp.tick, 1e-6)
            self.assertEqual((ts.done, ts.catching_up), (set(), True))
            self.assertFalse(ts._finer(0.0022, 1e-6))
            meta = json.loads((ts.dir / "meta.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(meta["tick"], 1e-6)

    def test_every_reading_finds_the_right_step(self):
        """Archive d'un jour, page de l'API ou première transaction du jour : le mauvais pas est vu dès la première lecture, et tout est relu."""
        rows, day = self.rows(), ms(2026, 3, 3)
        page = lambda a: [{"a": r[0], "p": r[1], "q": str(r[2]), "m": r[6] == "true", "T": r[5]} for r in rows if r[0] >= a]
        with tempfile.TemporaryDirectory() as d:
            a = self.sync(d + "/a")
            a.fp = fpm.Footprint(0.0001, 0.0001)
            a._load_day(day, archive(rows))
            self.assertAlmostEqual(a.fp.tick, 1e-6)
            self.assertIn(day, a.done)
            self.assertAlmostEqual(sum(b + s for _, xs in a.fp._items(day, day + DAY) for _, b, s in xs), 400 * 1000)
            b = self.sync(d + "/b")
            b.fp, b.head_id, b.head_t = fpm.Footprint(0.0001, 0.0001), 0, day
            b.get = lambda path, q: page(q["fromId"])
            self.assertTrue(b._rest_page())
            self.assertAlmostEqual(b.fp.tick, 1e-6)
            self.assertEqual((b.head_id, b.catching_up), (None, True))
            c = self.sync(d + "/c")
            c.get = lambda path, q: page(1)
            c._anchor_rest(day)
            self.assertAlmostEqual(c.fp.tick, 1e-6)
            self.assertEqual((c.head_id, c.tail_start), (0, day))

    def test_old_files_are_compared_once_with_the_shipped_history(self):
        """Fichiers d'une version d'avant : un pas cent fois trop gros est vu tout de suite, un bon pas est noté comme vérifié."""
        with tempfile.TemporaryDirectory() as d:
            for tick, good in ((1e-4, False), (1e-6, True)):
                ts = self.sync(f"{d}/{tick}")
                ts.dir.mkdir(parents=True, exist_ok=True)
                meta = ts.dir / "meta.json"
                meta.write_text(json.dumps({"step": tick, "tick": tick, "symbol": "PUMPUSDT"}), encoding="utf-8")
                ts.long = SimpleNamespace(grid=lambda: (1e-6, 1e-6), wants=lambda n: False)
                ts.load()
                self.assertEqual(ts.fp is not None, good)
                self.assertEqual(json.loads(meta.read_text(encoding="utf-8")).get("v"), 70 if good else None)
                if good:
                    ts.long = SimpleNamespace(grid=mock.Mock(side_effect=AssertionError("déjà vérifié")), wants=lambda n: False)
                    ts.load()

    def test_one_page_at_a_time_for_all_pairs(self):
        g = tr.Gate(1.0)
        with mock.patch.object(tr.time, "time", return_value=1000.0):
            self.assertEqual([g.book() for _ in range(3)], [1000.0, 1001.0, 1002.0])
            with tempfile.TemporaryDirectory() as d:
                a, b = self.sync(d, gate=tr.Gate(1.0)), None
                b = self.sync(d, gate=a.gate)
                self.assertEqual((a._my_turn(), b._my_turn(), b._my_turn()), (True, False, False))
                self.assertEqual(b.rest_at, 1001.0)
        with mock.patch.object(tr.time, "time", return_value=1001.5):
            self.assertTrue(b._my_turn())                                              # sa place est gardée, même après un premier refus

    def test_a_day_leaves_its_summary(self):
        """Une journée qui sort de la fenêtre des 15 jours laisse son volume exact à chaque prix dans l'historique long."""
        w = World(ms(2026, 3, 2), ms(2026, 3, 6), seed=9)
        with tempfile.TemporaryDirectory() as d:
            make_pack(Path(d) / "p", w, ms(2026, 3, 2) // DAY)
            L, day = lh.LongHistory("BTCUSDT", Path(d) / "l", packs=Path(d) / "p"), ms(2026, 3, 3)
            L.grow(day // DAY, w.minutes(day, day + DAY))
            ts = tr.TradeSync("BTCUSDT", d, 3, get=None, fetch=None, now_ms=lambda: w.now)
            ts.fp, ts.long = w.print_of(day, day + DAY), L
            f = Path(d) / "jour.json.gz"
            f.write_bytes(gzip.compress(ts.fp.day_blob(day)))
            ts._summary(day, f)
            self.assertTrue(L.day(day // DAY).x)
            f.write_bytes(b"abime")
            ts._summary(day + DAY, f)                                                   # fichier illisible : on garde le résumé des minutes, sans erreur

    def test_a_computer_off_for_two_weeks_keeps_its_days(self):
        """Terminal rallumé plus tard : les jours sortis de la fenêtre sont résumés AVANT d'être effacés."""
        w = World(ms(2026, 3, 2), ms(2026, 3, 6), seed=9)
        with tempfile.TemporaryDirectory() as d:
            make_pack(Path(d) / "p", w, ms(2026, 3, 2) // DAY)
            L, day = lh.LongHistory("BTCUSDT", Path(d) / "l", packs=Path(d) / "p"), ms(2026, 3, 3)
            L.grow(day // DAY, w.minutes(day, day + DAY))
            self.assertFalse(L.day(day // DAY).x)
            ts = tr.TradeSync("BTCUSDT", d, 3, get=None, fetch=None, now_ms=lambda: ms(2026, 3, 20))
            ts.fp, ts.long = w.print_of(day, day + DAY), L
            ts.dir.mkdir(parents=True, exist_ok=True)
            ts._save_meta()
            f = ts._path(day)
            f.write_bytes(gzip.compress(ts.fp.day_blob(day)))
            ts.load()
            self.assertFalse(f.exists())
            self.assertTrue(L.day(day // DAY).x)


class SourcesTest(unittest.TestCase):
    def hub(self, tmp, now):
        p = SimpleNamespace(opendata_refresh=lambda od: self.status)
        h = external.ExternalHub(p, lambda: now, tmp)
        h.sync_opendata = True
        return h

    def test_open_files_are_asked_again_soon(self):
        """Pas d'internet au démarrage : nouvel essai après 15 minutes, puis 30, 60... (avant : six heures)."""
        with tempfile.TemporaryDirectory() as d:
            h, self.status = self.hub(d, ms(2026, 3, 3)), {"btc": "indisponible (réseau)", "vix": "copie locale (réseau)"}
            waits = []
            for _ in range(7):
                h._opendata()
                waits.append(round((h._od_retry - time.time()) / 60))
            self.assertEqual(waits[:4], [15, 30, 60, 120])
            self.assertLessEqual(max(waits), h.DUE["opendata"] / 60 + 1)
            self.status = {"btc": "à jour"}
            h._opendata()
            self.assertEqual((h._od_retry, h._od_fails), (0.0, 0))

    def test_the_new_try_starts_by_itself(self):
        """C'est la boucle qui relance la lecture manquée, à l'heure prévue, pas avant."""
        with tempfile.TemporaryDirectory() as d:
            h, self.status, asked = self.hub(d, ms(2026, 3, 3)), {"btc": "indisponible (réseau)"}, []
            h.derivs_on = True
            h.p.opendata_refresh = lambda od: asked.append(1) or self.status
            h.refresh()
            h.refresh()
            self.assertEqual(len(asked), 1)
            h._od_retry = time.time() - 1                                                  # les 15 minutes sont passées
            h.refresh()
            self.assertEqual(len(asked), 2)
            self.assertIn("jeux libres indisponibles", h.errors["opendata_work"])
            self.status, h._od_retry = {"btc": "ok"}, time.time() - 1
            h.refresh()
            h.refresh()
            self.assertEqual((len(asked), h.errors.get("opendata_work")), (3, None))

    def test_saving_while_the_calendar_grows(self):
        """Le calendrier est copié sous verrou avant d'être écrit : il peut grandir pendant l'écriture."""
        with tempfile.TemporaryDirectory() as d:
            h = self.hub(d, ms(2026, 3, 3))
            h.calendar = {str(i): {"t": ms(2026, 3, 3) + i, "title": "x"} for i in range(3_000)}
            bad, stop = [], threading.Event()

            def grow():
                i = 10_000
                while not stop.is_set():
                    with h.lock:
                        h.calendar[str(i)] = {"t": ms(2026, 3, 3), "title": "y"}
                    i += 1
            t = threading.Thread(target=grow)
            t.start()
            try:
                for _ in range(15):
                    h.save()
            except Exception as e:
                bad.append(repr(e))
            stop.set()
            t.join(10)
            self.assertEqual(bad, [])
            self.assertGreaterEqual(len(json.loads((Path(d) / "macro_events.json").read_text(encoding="utf-8"))), 3_000)

    def test_a_damaged_archive_of_the_book_is_skipped(self):
        """Une archive illisible du carnet : ce jour attend, les plus anciens sont lus quand même."""
        with tempfile.TemporaryDirectory() as d:
            now = ms(2026, 3, 20, 12)
            b = heatbook.HeatBook("BTCUSDT")
            b.long = heatbook.HeatLong("BTCUSDT", 30, d)
            asked = []

            def archive(day):
                asked.append(day // DAY)
                if len(asked) == 1:
                    raise EOFError("fichier coupé")
                return None
            r = heatbook.HeatRecorder(b, {}, prices=lambda: (lambda t: 50_000.0), archive=archive, now=lambda: now / 1000)
            r.fetch_archives()
            self.assertGreater(len(asked), 5)
            self.assertIn("illisible (EOFError)", r.arch["error"])

    def test_open_files_stay_small_in_memory(self):
        """Seules les colonnes demandées restent en mémoire, serrées ; mêmes valeurs."""
        with tempfile.TemporaryDirectory() as d:
            od = opendata.OpenData(Path(d))
            lines = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [f"{2000 + i // 336}-{1 + i // 28 % 12:02d}-{1 + i % 28:02d},1,2,0.5,{10 + i % 50}.5" for i in range(3_000)]
            od.path("vix").parent.mkdir(parents=True, exist_ok=True)
            od.path("vix").write_text("\n".join(lines), encoding="utf-8")
            with open(od.path("vix"), encoding="utf-8", newline="") as f:
                want = opendata.column(csv.DictReader(f), "DATE", "CLOSE")
            got = od.macro("vix")
            self.assertEqual(got, want)
            self.assertGreater(len(got), 2_000)
            self.assertTrue(all(hasattr(a, "typecode") for hit in od._cache.values() for a in hit))

    def test_an_announcement_that_moves(self):
        """Annonce reportée : l'ancienne heure disparaît ; une annonce passée avec sa réaction est gardée."""
        now = ms(2026, 3, 3)
        ev = lambda i, t: {"id": f"e{i}", "t": t, "label": f"annonce {i}", "impact": 3, "country": "USD"}
        old = {e["id"]: e for e in (ev(1, now + 2 * DAY), ev(2, now + 3 * DAY), ev(3, now + H1), ev(9, now + 40 * DAY))}
        old["e3"]["reaction"] = {"BTCUSDT": 1.2}
        with tempfile.TemporaryDirectory() as d:
            h = self.hub(d, now)
            h.calendar = {k: dict(v) for k, v in old.items()}
            h.p.calendar = lambda: [ev(10, now), ev(11, now + 100 * H1)]                          # réponse presque vide de la source : on ne retire rien
            h._calendar()
            self.assertEqual(set(h.calendar), {"e1", "e2", "e3", "e9", "e10", "e11"})
            h.calendar = {k: dict(v) for k, v in old.items()}
            h.p.calendar = lambda: [ev(20 + i, now + 20 * H1 * i) for i in range(6)] + [ev(2, now + 3 * DAY + H1)]
            h._calendar()
            self.assertEqual(set(h.calendar), {"e2", "e3", "e9"} | {f"e{20 + i}" for i in range(6)})      # e1 n'existe plus ; e9 est hors de la période reçue
            self.assertEqual(h.calendar["e2"]["t"], now + 3 * DAY + H1)

    def test_dated_futures(self):
        """Base annualisée : plus de chiffre absurde la veille de l'échéance."""
        now = ms(2026, 3, 25, 12)
        rows = [{"instrument_name": "BTC-27MAR26", "mark_price": 50_050.0, "estimated_delivery_price": 50_000.0, "underlying_index": "x", "open_interest": 1.0},
                {"instrument_name": "BTC-26JUN26", "mark_price": 50_600.0, "estimated_delivery_price": 50_000.0, "open_interest": 1.0}]
        out = {r["name"]: r for r in derivs.futures_basis(rows, now)}
        self.assertIsNone(out["BTC-27MAR26"]["annualized"])
        self.assertAlmostEqual(out["BTC-26JUN26"]["annualized"], 0.012 * 365 / out["BTC-26JUN26"]["daysLeft"], places=6)

    def test_exchange_errors_go_away(self):
        """Connexion revenue : l'ancienne erreur ne reste plus affichée."""
        sent = []
        cx, c = cexflow.CexFeeds(cexflow.CexFlow()), SimpleNamespace(send_text=sent.append)
        cx.errors.update(bybit_perp="x", bybit_spot="x", okx="x", coinbase="x")
        cx._open_bybit(c, "perp")
        self.assertEqual(set(cx.errors), {"bybit_spot", "okx", "coinbase"})
        cx._open_bybit(c, "spot")
        cx._open_okx(c)
        cx._open_coinbase(c)
        self.assertEqual((cx.errors, len(sent)), ({}, 4))

    def test_heatmap_loop_survives(self):
        """Une archive abîmée ou un disque plein n'arrête plus la boucle de la carte du carnet ; l'erreur est notée puis effacée."""
        r = heatbook.HeatRecorder(heatbook.HeatBook("BTCUSDT") if hasattr(heatbook, "HeatBook") else mock.MagicMock(), {})
        r._guard("résumé", mock.Mock(side_effect=ValueError("abîmé")))
        self.assertIn("résumé : ValueError", r.loop_error)
        r._guard("ménage", lambda: None)
        self.assertTrue(r.loop_error)                                                    # l'erreur d'une autre étape reste
        r._guard("résumé", lambda: None)
        self.assertEqual(r.loop_error, "")

    def test_background_loop_of_the_heatmap(self):
        """La boucle elle-même : un résumé qui échoue n'empêche ni le ménage ni les archives ; elle continue jusqu'à l'arrêt."""
        book = heatbook.HeatBook("BTCUSDT") if hasattr(heatbook, "HeatBook") else mock.MagicMock()
        r = heatbook.HeatRecorder(book, {})
        done = []
        r.book = SimpleNamespace(long=SimpleNamespace(prune=lambda t: done.append("ménage"), dirty=True, save=lambda: done.append("sauvegarde")))
        r.archive, r.prefill, r._lt_saved = (lambda day: None), True, 0.0
        r.summarize = mock.Mock(side_effect=ValueError("photo abîmée"))
        r.fetch_archives = mock.Mock(side_effect=ValueError("archive abîmée"))
        turns = iter([False, False, True])
        r.stop_ev = SimpleNamespace(wait=lambda s: next(turns))
        r._long_loop()
        self.assertEqual((r.summarize.call_count, r.fetch_archives.call_count), (2, 1))
        self.assertEqual(done, ["ménage", "sauvegarde"])

    def test_a_new_file_replaces_the_old_values(self):
        """Fichier libre retéléchargé : les courbes gardées en mémoire suivent."""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            src.mkdir()
            od = opendata.OpenData(Path(d) / "local", base=src.as_uri(), files={"vix": "v.csv", "btc": "b.csv"})
            for last in (20.5, 31.25):
                (src / "v.csv").write_text("DATE,OPEN,HIGH,LOW,CLOSE\n" + "".join(f"2026-03-{i:02d},1,2,0.5,{last if i == 9 else 15}\n" for i in range(1, 10)), encoding="utf-8")
                self.assertEqual(od.refresh(["vix"], force=True)["vix"], "ok")
                self.assertEqual(od.macro("vix")[-1][1], last)

    def test_the_futures_line_skips_the_perpetual(self):
        """La base annuelle se lit sur le premier contrat à échéance qui en a une : ni le perpétuel, ni un contrat qui expire demain."""
        rows = [{"name": "BTC-PERPETUAL", "perp": True, "annualized": 0.9, "daysLeft": 0.0}, {"name": "BTC-27MAR26", "annualized": None, "daysLeft": 1.0},
                {"name": "BTC-26JUN26", "annualized": 0.052, "daysLeft": 93.0}]
        chips = {c["key"]: c["value"] for c in lecture.options_chips({"futures": rows})}
        self.assertEqual(chips, {"basis": "+5,2 %/an (93 j)"})

    def test_words_are_whole_words(self):
        """« Capital Flows » contient « api » : cette annonce américaine disparaissait du calendrier."""
        self.assertIsNone(macro.NOISE.search("TIC Net Long-Term Capital Flows"))
        self.assertIsNotNone(macro.NOISE.search("API Weekly Crude Stock"))

    def test_puell_multiple(self):
        """1 = la moyenne d'un an (il s'affichait diminué de 1)."""
        days = [ms(2024, 1, 1) + i * DAY for i in range(500)]
        name = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t / 1000))
        with tempfile.TemporaryDirectory() as d:
            od = opendata.OpenData(Path(d))
            od.path("btc").parent.mkdir(parents=True, exist_ok=True)
            od.path("btc").write_text("time,PriceUSD,IssTotUSD\n" + "".join(f"{name(t)},100,{40 if i < 499 else 80}\n" for i, t in enumerate(days)), encoding="utf-8")
            _, ind, _ = indicators.build(od, days[0], days[-1])
        self.assertIsNone(ind["puell"][300])                                              # moins d'un an de recul
        self.assertAlmostEqual(ind["puell"][450], 1.0)
        self.assertAlmostEqual(ind["puell"][-1], 80 / ((364 * 40 + 80) / 365))


class DriverTest(unittest.TestCase):
    """« Qui fait bouger le prix ? » : la part du comptant et celle des perpétuels."""

    def flows(self, n=240, seed=4):
        r = random.Random(seed)
        return [r.gauss(0, 1) for _ in range(n)], [r.gauss(0, 1) for _ in range(n)], [r.gauss(0, 1) for _ in range(n)]

    def test_both_markets_buying_together(self):
        """Les perpétuels mènent et le comptant achète avec eux : il garde une petite part (avant : 0 % contre 100 %)."""
        a, b, noise = self.flows()
        perp, spot = a, [0.6 * x + 0.8 * y for x, y in zip(a, b)]
        price = [x - 0.05 * s + 0.5 * z for x, s, z in zip(perp, spot, noise)]
        L = drivers.lead(price, spot, perp)
        self.assertLess(L["betaSpot"], 0)
        self.assertTrue(0.05 < L["spot"] < 0.3, L)
        self.assertAlmostEqual(L["spot"] + L["perp"], 1.0, places=12)
        self.assertEqual(drivers.read(0.01, L, None, 1.0, 1.0)["driver"], "perp")

    def test_a_market_that_goes_against_the_price_does_not_carry_it(self):
        """Le prix monte avec le comptant pendant que les perpétuels vendent : c'est le comptant qui porte, à 100 %."""
        a, b, noise = self.flows(seed=5)
        spot, perp = a, [-0.8 * x + 0.6 * y for x, y in zip(a, b)]
        L = drivers.lead([x + 0.3 * z for x, z in zip(spot, noise)], spot, perp)
        self.assertLess(L["corrPerp"], -0.5)
        self.assertEqual((L["spot"], L["perp"]), (1.0, 0.0))
        self.assertAlmostEqual(L["r2"], L["corrSpot"] ** 2, places=12)
        L = drivers.lead([-x - y for x, y in zip(a, b)], a, b)                              # les deux vont contre le prix : pas de moteur
        self.assertEqual((L["spot"], L["r2"]), (None, 0.0))
        got = drivers.read(0.01, L, None, 1.0, 1.0)
        self.assertEqual((got["driver"], got["label"]), ("none", "Hausse sans moteur net"))

    def test_the_same_flow_in_both_markets(self):
        a, _, noise = self.flows(seed=6)
        L = drivers.lead([x + z for x, z in zip(a, noise)], a, [2 * x for x in a])
        self.assertAlmostEqual(L["spot"], 0.5, places=9)
        self.assertAlmostEqual(L["r2"], L["corrSpot"] ** 2, places=9)                       # pas compté deux fois


class QuantTest(unittest.TestCase):
    NOW = ms(2026, 3, 3, 12)

    def hub(self, **kw):
        return QuantHub(["BTCUSDT", "PUMPUSDT"], now=lambda: self.NOW / 1000, **kw)

    def test_funding_per_eight_hours(self):
        """Le PUMP est payé toutes les 4 heures : ramené à 8 heures, l'unité des seuils."""
        h = self.hub(fund_hours=lambda s: 4 if s == "PUMPUSDT" else 8)
        self.assertEqual(h._funding_8h("PUMPUSDT", {"funding": Decimal("0.0001")}), Decimal("0.0002"))
        self.assertEqual(h._funding_8h("BTCUSDT", {"funding": Decimal("0.0001")}), Decimal("0.0001"))
        self.assertIsNone(h._funding_8h("BTCUSDT", None))
        self.assertEqual(self.hub(fund_hours=mock.Mock(side_effect=ValueError))._funding_8h("PUMPUSDT", {"funding": Decimal("0.0001")}), Decimal("0.0001"))

    def test_price_and_orders_over_the_same_window(self):
        """Régime du marché : le prix est mesuré sur la fenêtre des achats et ventes, pas une minute plus loin ; financement ramené à 8 heures."""
        h = self.hub(fund_hours=lambda s: 4)
        c = h.cvd[("PUMPUSDT", "perp")]
        for i in range(-300, 1):
            c.add(self.NOW + i * M1 + 1_000, 100 if i < 0 else 130, 5, 1)                 # la minute en cours s'envole : elle ne compte pas encore
        h.premium["PUMPUSDT"] = {"funding": Decimal("0.0001"), "mark": Decimal(1), "index": Decimal(1), "nextFunding": self.NOW + H1}
        r = h._regimes("PUMPUSDT", self.NOW)
        self.assertEqual({k: float(x["inputs"]["dp"]) for k, x in r.items()}, {"15m": 0.0, "1h": 0.0, "4h": 0.0})
        self.assertEqual({x["inputs"]["funding"] for x in r.values()}, {Decimal("0.0002")})
        h.autostart = False
        self.assertAlmostEqual(h.snapshot("PUMPUSDT")["derivs"]["funding"], 0.0002, places=12)      # la page Quant montre le même

    def test_a_hole_is_filled_without_a_restart(self):
        """Coupure d'une heure : l'historique d'intérêt ouvert est redemandé et rebouché (avant : trou jusqu'au redémarrage)."""
        h, full = self.hub(), [(self.NOW - DAY + i * M5, Decimal(1)) for i in range(289)]
        h.wanted = {"BTCUSDT"}
        h.binance, h.bybit, h.okx = mock.MagicMock(), mock.MagicMock(), mock.MagicMock()
        h.binance.open_interest_hist.return_value = [(t, v, None) for t, v in full]
        h.oi["BTCUSDT"].extend(full[:100] + full[112:])
        h.poll_slow()
        self.assertEqual([t for t, _ in h.oi["BTCUSDT"]], [t for t, _ in full])
        h.poll_slow()
        self.assertEqual(h.binance.open_interest_hist.call_count, 1)                      # complet : plus rien à demander

    def test_funding_period_of_each_pair(self):
        """La durée de la période vient des versements reçus de Binance (toutes les 4 heures pour le PUMP)."""
        pay = lambda h: SimpleNamespace(store=SimpleNamespace(ctx={"funding": [(self.NOW - i * h * H1, 0.0001) for i in range(20, -1, -1)]}))
        svc = SimpleNamespace(markets={"PUMPUSDT": pay(4), "BTCUSDT": pay(8)}, trades={})
        with tempfile.TemporaryDirectory() as d:
            hub = server.default_quant(Config(symbols=("BTCUSDT", "PUMPUSDT"), source="binance", data_dir=d, whales_on=False), None, svc, None, None, None)
        self.assertEqual([hub.fund_hours(s) for s in ("PUMPUSDT", "BTCUSDT", "SOLUSDT")], [4, 8, 8.0])

    def test_open_interest_hole_is_seen(self):
        h, full = self.hub(), [(self.NOW - DAY + i * M5, Decimal(1)) for i in range(289)]
        h.oi["BTCUSDT"].extend(full)
        self.assertFalse(h._oi_holes("BTCUSDT"))
        h.oi["BTCUSDT"].clear()
        h.oi["BTCUSDT"].extend(full[:100] + full[110:])                                  # 50 minutes de coupure
        self.assertTrue(h._oi_holes("BTCUSDT"))
        h.oi["BTCUSDT"].clear()
        self.assertTrue(h._oi_holes("BTCUSDT"))

    def test_bar_after_a_cut(self):
        """Première transaction après une coupure : la barre vide prend ce prix (son plus bas restait à 0)."""
        c = TickCvd(M1)
        c.add(self.NOW + 1_000, 100, 5, 1)
        c.gap(self.NOW + 2_000, self.NOW + 3 * M1 + 5_000)
        c.add(self.NOW + 3 * M1 + 6_000, 120, 5, 1)
        c.add(self.NOW + 3 * M1 + 7_000, 118, 5, -1)
        b = c.bars[self.NOW + 3 * M1]
        self.assertEqual(b[1:5], [120, 120, 118, 118])

    def test_block_trades_are_never_counted_twice(self):
        """Mémoire des transactions déjà vues : les plus RÉCENTES sont gardées (avant : 50 000 au hasard)."""
        g = Grouper(1.0)
        g.seen = {str(i): None for i in range(200_050)}
        g._flush(lambda legs: False)
        self.assertEqual((len(g.seen), min(int(k) for k in g.seen)), (50_000, 150_050))

    def test_a_copy_tells_its_age(self):
        """Réponse gardée en mémoire : son heure est celle où elle a été reçue, et une copie servie pendant une panne le dit."""
        clock, answers = [1000.0], [(200, {}, b'{"a": 1}'), (500, {}, b"")]
        c = HttpClient("essai", "https://x", rate=1e9, burst=1e9, retries=1, transport=lambda u, h, t: answers.pop(0), sleep=lambda s: None, now=lambda: clock[0])
        c.get("/p", ttl=60)
        self.assertEqual(c.meta("/p"), {"t": 1000.0, "cached": False, "stale": False})
        clock[0] += 30
        c.get("/p", ttl=60)
        self.assertEqual(c.meta("/p"), {"t": 1000.0, "cached": True, "stale": False})
        clock[0] += 60
        self.assertEqual(c.get("/p", ttl=60, stale_ok=True)["a"], 1)
        m = c.meta("/p")
        self.assertEqual((m["t"], m["cached"], m["stale"]), (1000.0, True, True))
        self.assertIn("500", m["error"])

    def test_memory_of_addresses_is_bounded(self):
        """Des semaines allumé : ni les pages de bougies, ni l'origine de chaque réponse ne s'accumulent."""
        c = HttpClient("Essai", "https://x.test", rate=1e9, burst=1e9, sleep=lambda x: None,
                       transport=lambda u, h, t: (200, {}, b'{"a": 1}' if "petit" in u else json.dumps([[1.0] * 12] * 900).encode()))
        for i in range(META_KEEP + 60):
            c.get("/petit", {"n": i})
        self.assertEqual(len(c._meta), META_KEEP)
        self.assertIn(f"n={META_KEEP + 59}", list(c._meta)[-1])                            # les dernières sont gardées
        c.get("/gros")
        kept = {k: v for k, v in c.cache.d.items()}
        self.assertFalse([k for k in kept if "gros" in k])                                 # une page de 900 bougies n'est pas gardée en mémoire
        self.assertTrue([k for k in kept if "petit" in k])


class PastDaysTest(unittest.TestCase):
    """Journées sorties de la fenêtre des transactions : leur volume à chaque prix est connu, il remplace l'estimation des bougies."""

    def setUp(self):
        self.d0 = ms(2026, 3, 3)
        self.bars = [Candle(self.d0 + i * M5, 100.0, 110.0, 90.0, 100.0, 1.0, 0.5, 100.0) for i in range(576)]      # deux jours plats
        self.calls = []

        def rows(k0, n, step, vol, buy):
            self.calls.append(n)
            j = int(107.0 / step + 1e-9) - k0
            vol[j] += 288.0
            buy[j] += 200.0
        self.past = {self.d0 // DAY: SimpleNamespace(x=True, add_rows=rows)}

    def test_volume_profile(self):
        p = sessionvp.build(self.bars, 20, past=self.past)
        self.assertEqual(len(self.calls), 1)                                              # la journée est ajoutée une fois, pas à chaque bougie
        self.assertTrue(107.0 <= p["poc"] + p["step"] / 2 and p["poc"] - p["step"] / 2 <= 107.0, p["poc"])
        self.assertAlmostEqual(p["volume"], 576.0, places=6)
        self.assertAlmostEqual(p["exact"], 0.5)
        self.assertNotAlmostEqual(sessionvp.build(self.bars, 20)["poc"], p["poc"])

    def test_market_profile(self):
        p = tpo.profile(self.bars, self.d0, self.d0 + 2 * DAY, 30 * M1, 1.0, past=self.past)
        self.assertEqual(len(self.calls), 1)
        vol = {r[0]: r[3] for r in p["rows"]}
        self.assertEqual(max(vol, key=vol.get), 107.0)
        self.assertAlmostEqual(sum(vol.values()), 576.0, places=6)

    def test_first_archive_wins_and_old_points_are_skipped(self):
        """Intérêt ouvert : le relevé en direct passe devant les archives, la première archive devant la suivante."""
        t = self.d0
        ts, vs = subcharts.merge_points({t + 2 * M5: 9.0}, [{t + M5: 2.0, t + 3 * M5: 2.0}, {t: 1.0, t + M5: 1.0, t + 2 * M5: 1.0}], since=t + M5)
        self.assertEqual((ts, vs), ([t + M5, t + 2 * M5, t + 3 * M5], [2.0, 1.0, 9.0]))

    def test_profiles_go_back_to_2010(self):
        """Un profil peut commencer à la première cotation du bitcoin, et couvrir vingt ans."""
        ok = [{"kind": "rolling", "days": 7300}, {"kind": "since", "date": "2010-07-17"}, {"kind": "period", "period": "year", "back": 16}]
        self.assertEqual(vpx.normalize_specs(ok), ok)
        for bad in ({"kind": "rolling", "days": 7301}, {"kind": "since", "date": "2010-07-16"}, {"kind": "period", "period": "year", "back": 21}):
            with self.assertRaises(ValueError):
                vpx.normalize_specs([bad])


class LiquidityTest(unittest.TestCase):
    """Poches de liquidation et stops : ce qui est déjà parti est dit."""

    def bars(self, n=400, seed=5):
        rnd, out, p, t0 = random.Random(seed), [], 100.0, ms(2026, 2, 1)
        for i in range(n):
            o, c = p, p * (1 + rnd.gauss(0, 0.006))
            out.append(K(t0 + i * H1, o, max(o, c) * (1 + rnd.random() * 0.004), min(o, c) * (1 - rnd.random() * 0.004), c, 10.0, 5.0))
            p = c
        return out

    def test_passed_and_live_extremes(self):
        cs = self.bars()
        pl = liqsweep.PriceLiquidity(fine.from_candles(cs, H1))
        rnd = random.Random(6)
        for _ in range(300):
            i, up = rnd.randrange(len(cs) - 1), rnd.random() < 0.5
            lvl = cs[i].h * (1 + rnd.random() * 0.03) if up else cs[i].l * (1 - rnd.random() * 0.03)
            after = cs[i + 1:]
            want = any(k.h > lvl for k in after) if up else any(k.l < lvl for k in after)
            self.assertEqual(pl.passed(lvl, "high" if up else "low", cs[i].t), want)
        self.assertFalse(pl.passed(cs[-1].h * 1.01, "high", cs[-1].t))
        f = K(cs[-1].t + H1, cs[-1].c, cs[-1].h * 1.05, cs[-1].c, cs[-1].c)
        self.assertTrue(pl.passed(cs[-1].h * 1.01, "high", cs[-1].t, f))                    # la bougie en cours compte
        trk = {k: PeriodTracker(k) for k in KINDS}
        for k in cs:
            for x in trk.values():
                x.feed(k)
        ext, crossed = liqsweep.live_extremes(trk, f, f.t + 1)
        old = liqsweep.extremes_from_trackers(trk, f.t + 1)
        self.assertEqual({x[0] for x in ext}, set(crossed))
        self.assertTrue({x[0] for x in old} <= {x[0] for x in ext})
        names = {x[0]: x[1] for x in ext}
        hi = next(n for n in names if n.startswith("plus haut") and ("hier" in n or "veille" in n))
        self.assertEqual(crossed[hi], f.h > names[hi] or trk["D"].snapshot(f)["high"] > names[hi])

    def test_a_pool_already_hit_is_gone_at_once(self):
        """Poches estimées : ce que la bougie en cours a touché n'est plus « menacé », sans attendre sa clôture (jusqu'à 5 minutes)."""
        def engine():
            e, r = LiqEngine(), random.Random(3)
            for i in range(400):
                p = 100 + 2 * math.sin(i / 40) + r.uniform(-0.2, 0.2)
                e.step(1e6 + i * 500 + r.uniform(0, 400), p + 0.05, p - 0.05, p, 10.0, r.uniform(3, 7), ms(2026, 3, 1) + i * M5)
            return e
        e, sides = engine(), lambda q: [(p["side"], p["lo"], p["hi"], p["price"], p["size"]) for p in q["pools"]]
        every = sides(e.pools(100.0, 12.0, 0.25, 0.0, 99))
        up, down = (sorted(x[3] for x in every if x[0] == s) for s in ("short", "long"))
        h, l = up[2] * 1.0005, down[-3] * 0.9995                                          # trois poches traversées de chaque côté
        now = sides(e.pools(100.0, 12.0, 0.25, 0.0, 99, live=(h, l)))
        self.assertTrue(all(x[1] > h * 0.999 if x[0] == "short" else x[2] < l * 1.001 for x in now))
        self.assertLess(len(now), len(every))
        self.assertEqual(sides(e.pools(100.0, 12.0, 0.25, 0.0, 99)), every)               # rien n'est effacé avant la clôture : la bougie peut encore être corrigée
        e.touch(h, l)
        self.assertEqual(sides(e.pools(100.0, 12.0, 0.25, 0.0, 99)), now)                 # à la clôture : exactement la même liste

    def test_the_measured_rules_do_not_move(self):
        """Les études et les règles mesurées appellent `pools` sans `crossed` : mêmes poches qu'avant, sans marque « déjà pris »."""
        cs = self.bars()
        pl, now = liqsweep.PriceLiquidity(fine.from_candles(cs, H1)), cs[-1].t + H1
        a = pl.pools(cs[-1].c, 1.0, now, [])
        b = pl.pools(cs[-1].c, 1.0, now, [], crossed={})
        self.assertTrue(a)
        self.assertTrue(all("taken" not in x for x in a))
        self.assertEqual([{k: v for k, v in x.items() if k != "taken"} for x in b], a)
        self.assertTrue(all(isinstance(x["taken"], bool) for x in b))

    def feed(self, e, cs, seed=3):
        rnd, oi = random.Random(seed), 1000.0
        for k in cs:
            oi *= 1 + rnd.gauss(0, 0.004)
            e.touch(k.h, k.l, k.t + H1)
            d = oi * rnd.gauss(0.002, 0.004)
            if d > 0:
                for side, f in (("long", 0.97), ("short", 1.03)):
                    e._add(side, k.c * (f + rnd.gauss(0, 0.004)), d)
            e._scale_down(0.999)

    def test_running_totals_equal_a_full_count(self):
        """La carte tient ses totaux à jour au fil de l'eau : toujours ceux d'un recomptage complet."""
        a, b, cs = Totals(), LiqEngine(max_snaps=2), self.bars(900)
        for i in range(0, 900, 60):
            self.feed(a, cs[i:i + 60], i)
            self.feed(b, cs[i:i + 60], i)
            for x, y in zip(a._bands_now(), b._bands_now()):
                x, y = {k: v for k, v in x.items() if v > 1e-9}, {k: v for k, v in dict(y.items()).items() if v > 1e-9}
                self.assertEqual(set(x), set(y))
                self.assertTrue(all(abs(x[k] - y[k]) <= 1e-6 * max(1.0, y[k]) for k in x))

    def test_snapshots_come_back(self):
        """Photos de la carte rangées par blocs compressés : elles ressortent telles quelles, et se rangent moins serrées après un an."""
        m, t0, rnd = LiqMap.__new__(LiqMap), ms(2026, 1, 1), random.Random(2)
        m.blocs, m.tail = [], []
        photos = [(t0 + i * H1, 1.0 + i / 1000, {100 + j: float(rnd.randint(1, 9)) for j in range(rnd.randint(0, 6))}, {200 + j: float(rnd.randint(1, 9)) for j in range(rnd.randint(0, 6))}) for i in range(150)]
        for p in photos:
            m._push(p)
        self.assertEqual((len(m.blocs), len(m.tail)), (2, 22))
        self.assertEqual(m.times, [p[0] for p in photos])
        for (t, x, y), (t2, g, a, b) in zip(m.snaps, photos):
            self.assertEqual((t, x, y), (t2, {k: v * g for k, v in a.items()}, {k: v * g for k, v in b.items()}))
        cut = t0 + 100 * H1
        m._thin(cut)
        self.assertEqual(m.times, [p[0] for p in photos if p[0] >= cut or p[0] % (4 * H1) == 0])
        m._drop(t0 + 60 * H1)
        self.assertGreater(m.blocs[0].t[-1], t0 + 60 * H1 - 1)

    def test_bands_are_a_small_dictionary(self):
        d = {band_of(100.0): 5.0, band_of(103.0): 2.5}
        b = Bands(d)
        self.assertEqual((dict(b.items()), sum(b.values()), len(b)), (d, 7.5, 2))
        self.assertEqual(b, Bands(d))
        self.assertNotEqual(b, Bands({1: 1.0}))


class BiasTest(unittest.TestCase):
    def test_training_sets_are_rebuilt(self):
        """Les jeux d'apprentissage (25 Mo par paire) ne restent plus en mémoire ; mêmes tableaux qu'avec eux."""
        with mock.patch.object(bias, "HORIZONS", (24,)):
            cs = bias_synth(4_100, 9)
            res = bias.analyse(cs)
        self.assertTrue(res["ready"])
        info = res["horizons"]["24"]
        self.assertFalse([k for k in info if k in ("_X", "_ys")])
        again = bias.repredict(res, cs)["horizons"]["24"]
        self.assertAlmostEqual(again["pRaw"], info["pRaw"])
        self.assertEqual(again["tables"], info["tables"])
        one_more = bias_synth(4_101, 9)
        self.assertEqual(bias.repredict(res, one_more)["bars"], 4_101)


class ChatTest(unittest.TestCase):
    """Discussion avec Claude : une question n'est jamais facturée trois fois."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.calls, self.responses = tmp.name, [], []
        p = mock.patch.dict(sys.modules, {"anthropic": fake_sdk(self.responses, self.calls)})
        p.start()
        self.addCleanup(p.stop)
        s = mock.patch.object(A.time, "sleep", lambda x: self.slept.append(x))
        self.slept = []
        s.start()
        self.addCleanup(s.stop)
        self.mod = sys.modules["anthropic"]
        self.mod.APITimeoutError = type("APITimeoutError", (self.mod.APIConnectionError,), {})
        self.a = A.Assistant(chat_cfg(), FakeService, self.tmp)

    def sent(self):
        return sum("model" in c for c in self.calls)

    def test_profile_rows_told_to_the_chat(self):
        """Le profil de tout l'historique a des lignes de 1 %, les autres un pas en dollars : la bonne ligne est lue dans les deux cas, avec son unité."""
        rows = [[100.0, 5.0, 4.0], [101.0, 9.0, 3.0], [102.01, 2.0, 1.0]]                 # bas de la ligne, volume, achats
        r = _profile_summary({"rows": rows, "ratio": 1.01, "count": "rel", "poc": 101.5}, 101.9)
        self.assertEqual([x["de"] for x in r["vendeurs_dominants"]], [101.0])
        self.assertAlmostEqual(r["vendeurs_dominants"][0]["a"], 102.01, places=9)
        self.assertEqual([(x["de"], round(x["a"], 9), x["delta"]) for x in r["acheteurs_dominants"]], [(100.0, 101.0, 3.0)])
        self.assertEqual((r["au_prix_actuel"]["de"], r["au_prix_actuel"]["part_du_volume_max"]), (101.0, 1.0))
        self.assertIn("activité relative", r["unite_volume"])
        r = _profile_summary({"rows": [[100.0, 5.0, 4.0], [105.0, 9.0, 3.0]], "step": 5.0}, 104.9)
        self.assertEqual((r["au_prix_actuel"]["de"], r["au_prix_actuel"]["a"], r["unite_volume"]), (100.0, 105.0, "pièces"))
        self.assertEqual(_profile_summary({"rows": rows, "ratio": 1.01, "count": "usd"}, None)["unite_volume"], "dollars")
        old = [[100.0, 5.0, None], [101.0, 9.0, None], [102.01, 2.0, 1.5]]                   # avant 2020, le sens des échanges est inconnu
        r = _profile_summary({"rows": old, "ratio": 1.01, "count": "rel", "poc": 101.5}, 101.9)
        self.assertIsNone(r["au_prix_actuel"]["delta"])
        self.assertEqual([x["de"] for x in r["acheteurs_dominants"]], [102.01])

    def test_overload_is_retried_but_a_long_wait_is_not(self):
        self.responses[:] = [self.mod.APIStatusError("surcharge", 529), self.mod.APIConnectionError("coupure"), resp("Voilà.")]
        self.assertEqual(self.a.ask("x")["answer"], "Voilà.")
        self.assertEqual((self.sent(), self.slept), (3, [1.0, 2.0]))
        self.calls.clear()
        self.responses[:] = [self.mod.APITimeoutError("trop long"), resp("jamais lue")]
        r = self.a.ask("x")
        self.assertFalse(r["ok"])
        self.assertIn("10 minutes", r["answer"])
        self.assertEqual(self.sent(), 1)                                                   # envoyée une seule fois
        self.calls.clear()
        self.responses[:] = [self.mod.BadRequestError("mauvaise demande", 400), resp("jamais lue")]
        self.assertFalse(self.a.ask("x")["ok"])
        self.assertEqual(self.sent(), 1)

    def test_no_text_beside_the_results_of_a_web_search(self):
        """Dernier tour d'outils : la consigne « réponds maintenant » est ajoutée, sauf si Claude a aussi cherché sur le web dans le même tour
        (l'API refuse alors tout ce qui n'est pas un résultat d'outil)."""
        self.a.tools = SimpleNamespace(defs=lambda: [{"name": "quant"}], label=lambda n, a: n, run=lambda n, a: "{}")
        for web in (False, True):
            use = [types.SimpleNamespace(type="tool_use", id="u", name="quant", input={})] + ([types.SimpleNamespace(type="server_tool_use", id="w", name="web_search", input={})] if web else [])
            turns = [resp("", stop="tool_use") for _ in range(A.MAX_TOOL_ROUNDS)]
            for t in turns:
                t.content = use
            self.calls.clear()
            self.responses[:] = turns + [resp("Voilà.")]
            self.assertEqual(self.a.ask("x")["answer"], "Voilà.")
            last = [c for c in self.calls if "model" in c][-1]["messages"][-1]["content"]
            self.assertEqual([b["type"] for b in last], ["tool_result"] if web else ["tool_result", "text"])

    def test_money_already_spent_is_counted(self):
        """Première réponse reçue (facturée), panne ensuite : le budget du mois en tient compte."""
        before = self.a.spent()
        self.responses[:] = [resp("", stop="pause_turn"), self.mod.BadRequestError("mauvaise demande", 400)]
        r = self.a.ask("x")
        self.assertFalse(r["ok"])
        self.assertAlmostEqual(self.a.spent() - before, 10_000 * 4 / 1e6 + 800 * 20 / 1e6, places=6)

    def test_an_old_module_still_works(self):
        """Module « anthropic » installé il y a longtemps : il ne connaît pas les nouveaux réglages, qui partent alors tels quels."""
        real = self.mod.Anthropic

        class Old(real):
            def __init__(s, **kw):
                super().__init__(**kw)
                new = s.beta.messages.create

                def create(**kw):
                    if "output_config" in kw or "fallbacks" in kw:
                        raise TypeError("create() got an unexpected keyword argument 'output_config'")
                    return new(**kw)
                s.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
        self.mod.Anthropic = Old
        self.responses[:] = [resp("ok")]
        self.assertEqual(self.a.ask("x")["answer"], "ok")
        self.assertEqual(self.calls[-1]["extra_body"], {"output_config": {"effort": "medium"}, "fallbacks": "default"})

    def test_monthly_report_comments_stay_out_of_the_conversation(self):
        self.a.state["history"] = [{"role": "user", "content": "bilan", "src": "mois"}, {"role": "assistant", "content": "long bilan", "src": "mois"}]
        self.responses[:] = [resp("ok")]
        self.a.ask("bonjour")
        self.assertEqual(len(self.calls[-1]["messages"]), 1)

    def test_candles_of_another_time(self):
        """« Que faisait le bitcoin en mars 2026 ? » : le chat lit l'historique long, avec le nom de la bourse."""
        w = World(ms(2026, 3, 2), ms(2026, 3, 20, 5), seed=13)
        with tempfile.TemporaryDirectory() as d:
            make_pack(d, w, ms(2026, 3, 19) // DAY)
            svc = Service(w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=d))
            m = svc.markets["BTCUSDT"]
            m.store.history_start = w.start
            m.update()
            m.ready, m.long = True, lh.LongHistory("BTCUSDT", None, packs=d)
            t = TerminalTools.__new__(TerminalTools)
            t.app = SimpleNamespace(source=w, service=svc)
            r = t.t_bougies("BTCUSDT", "1d", 5, jusqu_au="2026-03-10")
            r = json.loads(r) if isinstance(r, str) else r
            self.assertEqual((r["bourse"], len(r["bougies"])), ("Binance perpétuel", 5))
            self.assertTrue(r["bougies"][-1][0].startswith("10/03"))
            self.assertAlmostEqual(r["bougies"][-1][4], w.minutes(ms(2026, 3, 11) - M1, ms(2026, 3, 11))[0].c, delta=5)


class DeskTest(DeskCase):
    def test_measured_ideas_are_not_filtered_by_the_old_grade(self):
        """Les divergences ont une note fixe : un seuil de qualité réglé trop haut les bloquait toutes, sans rien dire."""
        self.cfg.signal_min_score = 95.0
        tr_, i = self.send()
        self.assertLess(i["score"], 95.0)
        self.assertIsNotNone(tr_)
        self.assertEqual(len(self.n.sent), len(sg.split_message(tr_["text"])))

    def test_a_warning_is_sent_in_time_or_not_at_all(self):
        """Tu ne prends que les achats : une divergence de vente devient une alerte de prudence. Elle part même si sa note est sous le seuil, mais
        plus rien si le prix a déjà dépassé son stop."""
        self.cfg.signal_direction, self.cfg.signal_min_score = "long", 95.0
        late, _ = self.send("short", late=2 * H1, price=150.0)
        self.assertIsNone(late)
        self.assertEqual(self.n.sent, [])
        tr_, _ = self.send("short")
        self.assertTrue(tr_ is not None and self.n.sent)


class WiringTest(unittest.TestCase):
    """Ce que le programme branche au démarrage, avec les vraies sources (sans rien demander au réseau)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = ms(2026, 12, 23, 10)
        self.asked = []
        self.src = SimpleNamespace(_get=lambda *a, **k: self.asked.append(a) or [], spot_base="https://comptant", now_ms=lambda: self.now)
        self.cfg = Config(symbols=("BTCUSDT", "SOLUSDT", "PUMPUSDT"), source="binance", data_dir=tmp.name)
        self.svc = Service(self.src, self.cfg)

    def test_shipped_history_reaches_every_part(self):
        trades = server.default_trades(self.cfg, self.src, None)
        for s in self.cfg.symbols:
            self.svc.markets[s].trades = trades[s]
        longs = server.default_longs(self.cfg, self.src, self.svc)
        self.assertEqual(sorted(longs), sorted(self.cfg.symbols))
        self.assertEqual(longs["BTCUSDT"].first_day() * DAY, ms(2010, 7, 17))
        for s in self.cfg.symbols:
            self.assertIs(self.svc.markets[s].long, longs[s])
            self.assertIs(trades[s].long, longs[s])                                         # un jour qui sort des transactions y laisse son résumé
        self.assertEqual(self.svc.errors, {})
        self.assertEqual(len({id(trades[s].gate) for s in self.cfg.symbols}), 1)             # une seule file d'attente pour l'API
        self.assertEqual(self.asked, [])

    def test_shipped_readings_are_not_downloaded_again(self):
        """Intérêt ouvert et volume par taille d'ordre : tout ce qui est livré avec le terminal compte comme déjà lu."""
        at = {"now": lambda: self.now / 1000}
        with mock.patch.object(oiarchive, "OiArchive", functools.partial(oiarchive.OiArchive, **at)), mock.patch.object(oiarchive, "DeepOi", functools.partial(oiarchive.DeepOi, **at)):
            maps = server.default_liqmaps(self.cfg, self.src, self.svc)
        for s, k in maps.items():
            self.assertIn(ms(2026, 12, 21), k.archive.seeded)
            self.assertLess(len([d for d in k.archive._wanted() if d not in k.archive.seeded]), 5, s)
            self.assertGreater(len(k.archive.points()), 160 * 280)                           # un relevé toutes les 5 minutes
            self.assertGreater(len(k.deep.points()), 24 * 300)                                # un par heure, sur toute la vie de la paire
        self.assertLess(maps["BTCUSDT"].deep.points().first(), ms(2021, 12, 3))
        trades = server.default_trades(self.cfg, self.src, None)
        for s in self.cfg.symbols:
            for market in ("perp", "spot"):
                h = trades[f"{s}:hist:{market}"]
                h.now_ms = lambda: self.now
                h.load()
                self.assertLess(len(set(h.wanted_days()) - h.done), 5, (s, market))

    def test_a_payment_that_just_fell_is_asked_at_once(self):
        """Funding versé il y a quelques secondes : demandé sans attendre les 5 minutes habituelles."""
        rows = [(ms(2026, 12, 22) + i * 8 * H1, 0.0001 * (i + 1)) for i in range(5)]        # le cinquième : 23/12 à 08:00
        self.src.funding_history = lambda s, a, b: self.asked.append((a, b)) or [r for r in rows if a <= r[0] <= min(b, self.now)]
        app = server.App.__new__(server.App)
        app.source, app.fund_lock, app._fund = self.src, threading.Lock(), {}
        self.now = ms(2026, 12, 23, 7, 59)
        with mock.patch.object(server.time, "time", lambda: self.now / 1000):
            self.assertEqual(len(app.funding_rows("BTCUSDT", rows[0][0])[0]), 4)
            self.now += 90_000                                                               # 08:00:30 : le versement vient de tomber
            self.assertEqual(app.funding_rows("BTCUSDT", rows[0][0])[0][-1], rows[4])
            n = len(self.asked)
            self.now += 200_000                                                              # rien de neuf avant 16 h : pas de demande inutile
            app.funding_rows("BTCUSDT", rows[0][0])
            self.assertEqual(len(self.asked), n)


class ShownFiguresTest(unittest.TestCase):
    """Ce que la page montre sort bien des calculs vérifiés plus haut. Un 31 du mois, à 13 h 07 : le mois dépasse les bougies de 5 minutes « récentes »."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        tmp = Path(cls.dir.name)
        cls.now = ms(2026, 12, 31, 13, 7)
        cls.w, cls.today = World(ms(2026, 10, 25), cls.now, seed=31, wild=9.0), cls.now // DAY
        first = ms(2025, 6, 1) // DAY
        make_pack(tmp / "packs", cls.w, cls.today - 1, old_days(first, cls.w.start // DAY - first), exact=66)
        cls.m = Service(cls.w, Config(symbols=("BTCUSDT",), source="simulated", data_dir=str(tmp))).markets["BTCUSDT"]
        cls.m.long = lh.LongHistory("BTCUSDT", None, packs=tmp / "packs")
        cls.m.trades = SimpleNamespace(fp=cls.w.print_of((cls.today - 9) * DAY, cls.now - cls.now % M1), status=lambda: {})
        cls.m.update()
        cls.m.ready = True

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def alone(self):
        """La même paire sans historique livré ni transactions."""
        for k in ("long", "trades"):
            q = mock.patch.object(self.m, k, None)
            q.start()
            self.addCleanup(q.stop)
        self.m._sess.clear()
        self.addCleanup(self.m._sess.clear)

    def hand(self, a, b, step):
        r = hand_rows(self.w.trades(a, b), step)
        return (max(r, key=r.get) + 0.5) * step, sum(r.values())

    def test_the_31st_of_the_month(self):
        """Profil du mois : bougies de 5 minutes du premier au dernier jour, et transactions exactes même pour les jours sortis de l'empreinte."""
        self.assertGreater(self.m.store.m5[0].t, ms(2026, 12, 1))
        p = self.m.session_profile("M")
        poc, v = self.hand(ms(2026, 12, 1), self.now, p["step"])
        self.assertEqual((p["source"], p["start"]), ("5 min", ms(2026, 12, 1)))
        self.assertAlmostEqual(p["poc"], poc, places=6)
        self.assertAlmostEqual(p["volume"], v, delta=v * 1e-3)
        self.assertGreater(p["exact"], 0.99)

    def test_last_month_without_the_shipped_history(self):
        self.alone()
        p = self.m.extra_profile("PM")
        self.assertEqual((p["source"], p["start"], p["end"]), ("5 min", ms(2026, 11, 1), ms(2026, 12, 1)))
        self.assertAlmostEqual(p["volume"], self.hand(p["start"], p["end"], p["step"])[1], delta=1.0)

    def test_a_chosen_window_uses_every_transaction(self):
        """« VP du mois dernier » : l'empreinte ne garde que neuf jours, les autres viennent de l'historique livré, à la transaction près."""
        with mock.patch.dict(self.m.vp_cfg, specs=[{"kind": "period", "period": "month", "back": 1}]):
            p = self.m.vp_profiles("4h")[0]
        poc, v = self.hand(ms(2026, 11, 1), ms(2026, 12, 1), p["step"])
        self.assertAlmostEqual(p["poc"], poc, places=6)
        self.assertGreater(p["exact"], 0.99)

    def test_the_band_of_the_level_is_the_band_of_the_chart(self):
        """VWAP du jour : l'écart-type des niveaux et des zones est celui de la bande dessinée."""
        self.alone()
        r = self.m.vwap_series("15m")
        for start, k in ((self.today * DAY, "D"), (ms(2026, 12, 28), "W"), (ms(2026, 12, 1), "M")):
            vw, sd, _ = self.m.vwap_exact(start)
            self.assertAlmostEqual(vw, r["vwap"][k][-1], places=6, msg=k)
            self.assertAlmostEqual(sd, r["sd"][k][-1], places=6, msg=k)

    def test_age_of_a_virgin_poc(self):
        """« nPOC J-2 » est le POC d'avant-hier, pas celui du jour d'avant."""
        got = {x.name: x.price for x in self.m.base_levels() if x.name.startswith("nPOC J-")}
        self.assertTrue(got)
        for name, price in got.items():
            d = self.today - int(name.split("-")[1])
            self.assertAlmostEqual(price, self.m.period_poc(d * DAY, (d + 1) * DAY)[0], places=6, msg=name)

    def test_stops_taken_during_the_hour(self):
        """Un sommet dépassé par la bougie en cours : ses stops sont partis, il n'est plus montré. Les règles mesurées, elles, gardent leur liste."""
        ids = lambda q: {(x["side"], x["lo"], x["hi"]) for x in q}
        k, price = self.m.store.h1[-1], self.m.price()
        self.assertEqual(k.t, ms(2026, 12, 31, 13))
        up = min((x for x in self.m.price_pools(price, 300.0) if x["lo"] > k.h), key=lambda x: x["lo"])
        with mock.patch.object(k, "h", up["hi"] + 1.0):
            self.assertFalse(ids([up]) & ids(self.m.price_pools(price, 300.0)))
            self.assertTrue(ids([up]) & ids(self.m.price_pools(price, 300.0, live=False)))
        self.assertTrue(ids([up]) & ids(self.m.price_pools(price, 300.0)))

    def test_absorptions_only_where_the_side_is_known(self):
        """Avant les perpétuels de Binance, on ne sait pas qui achetait : ces jours ne servent pas à chercher des absorptions."""
        from engine import absorption
        seen, first = [], self.m.store.h1[0].t
        self.assertLess(self.m.chart_candles("1d")[0].t, first)
        with mock.patch.object(absorption, "detect", side_effect=lambda cs, last=0: seen.append(cs[0].t) or []):
            self.m.absorptions("1d")
        self.assertGreaterEqual(seen[0], first - first % DAY)

    def test_open_interest_of_the_whole_life(self):
        """Intérêt ouvert sous le graphique : la page sait depuis quand il est connu, même si le graphique commence bien plus tard."""
        app, t0 = server.App.__new__(server.App), ms(2022, 1, 1)
        app.service, app.source, app._ind_cache = SimpleNamespace(markets={"BTCUSDT": self.m}, lock=threading.RLock()), self.w, {}
        app.liqmaps = {"BTCUSDT": SimpleNamespace(archive=SimpleNamespace(points=lambda: {t0 + i * H1: 50.0 for i in range(48)}), deep=None)}
        r = app.indicators("BTCUSDT", "1h")
        self.assertEqual(r["oiSince"], t0)
        self.assertEqual(r["times"][0] * 1000, self.m.perp_candles("1h")[0].t)
        self.assertGreaterEqual([x for x in r["oi"] if x][0][0], 80_000.0)                     # et pas un vieux relevé de 2022 collé à la première bougie

if __name__ == "__main__":
    unittest.main()
