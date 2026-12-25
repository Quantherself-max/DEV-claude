"""V74 : ETH, ZEC et HYPE. Ajout unique aux paires, taille des contrats OKX demandée au lieu d'être supposée, idées de trade sur la vague des 31 cryptos
sans la changer."""
from __future__ import annotations
import http.client
import io
import tempfile
import threading
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

from config import Config, _load_env_file, load_config, migrate_env
import server
from data import listing, okxct
from data import trades as tr
from data.heatbook import real_sources
from data.orderflow import OrderFlow, more_levels
from engine import swing as sw
from tests.idees_v72 import DVOL, H, SPX, T0, coin, market, serie, slope
from tests.test_v23 import D0, DAY, TradeSyncTests as _Sync, run_until
from tests.test_v72_radar import MIN, TMP_KW, RadarCase as _Case

HOUR = 3_600_000
SIX = ("BTCUSDT", "SOLUSDT", "PUMPUSDT", "ETHUSDT", "ZECUSDT", "HYPEUSDT")


class ListeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env = self.dir / ".env"

    def symbols(self, line, name="d"):
        self.env.write_text(line, encoding="utf-8")
        migrate_env(self.env, self.dir / name)
        return _load_env_file(self.env).get("TERMINAL_SYMBOLS")

    def test_ajout_unique(self):
        self.assertEqual(self.symbols("TERMINAL_SYMBOLS=BTCUSDT,SOLUSDT,PUMPUSDT\nTELEGRAM_BOT_TOKEN=x\n"), ",".join(SIX))
        self.assertEqual(_load_env_file(self.env)["TELEGRAM_BOT_TOKEN"], "x")
        self.assertEqual(self.symbols("TERMINAL_SYMBOLS=BTCUSDT,ZECUSDT\n"), "BTCUSDT,ZECUSDT")          # HYPE et ETH enlevés ensuite : ils ne reviennent pas

    def test_jamais_plus_de_six(self):
        self.assertEqual(self.symbols("TERMINAL_SYMBOLS=btcusdt, XRPUSDT,ADAUSDT,PUMPUSDT,SOLUSDT\n", "a"), "BTCUSDT,XRPUSDT,ADAUSDT,PUMPUSDT,SOLUSDT,ETHUSDT")
        full = "BTCUSDT,XRPUSDT,ADAUSDT,PUMPUSDT,SOLUSDT,BNBUSDT"
        self.assertEqual(self.symbols(f"TERMINAL_SYMBOLS={full}\n", "b"), full)
        self.assertEqual(self.symbols(f"TERMINAL_SYMBOLS={full},LTCUSDT\n", "c"), full + ",LTCUSDT")        # une liste écrite à la main n'est jamais raccourcie

    def test_sans_liste(self):
        self.assertIsNone(self.symbols("TERMINAL_PORT=8765\n"))
        self.assertEqual(Config().symbols, SIX)
        self.assertEqual(self.symbols("TERMINAL_SYMBOLS=BTCUSDT\n"), "BTCUSDT")                               # déjà passée : plus rien n'est ajouté

    def test_premiers_jours(self):
        self.assertEqual(listing.first_ms("HYPEUSDT"), 1_748_563_200_000)                                    # 30 mai 2025
        self.assertEqual(listing.first_ms("HYPEUSDT", "spot"), 1_790_208_000_000)                            # 24 septembre 2026
        self.assertEqual((listing.first_ms("ZECUSDT"), listing.first_ms("ETHUSDT", "spot")), (0, 0))


class ContratTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(okxct._got, okxct.KNOWN, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_demande(self):
        urls = []

        def get(rep):
            return lambda url, timeout=0: urls.append(url) or rep
        self.assertIsNone(okxct.size("ZEC"))
        self.assertTrue(okxct.ask("ZEC", get({"code": "0", "data": [{"instId": "ZEC-USDT-SWAP", "ctVal": "0.1", "ctMult": "1", "ctValCcy": "ZEC"}]})))
        self.assertEqual((okxct.size("zec"), urls), (0.1, ["https://www.okx.com/api/v5/public/instruments?instType=SWAP&instId=ZEC-USDT-SWAP"]))
        okxct.ask("AAA", get({"code": "0", "data": [{"ctVal": "10", "ctMult": "0.1", "ctValCcy": "AAA"}]}))
        self.assertEqual(okxct.size("AAA"), 1.0)
        self.assertTrue(okxct.ask("BBB", get({"code": "0", "data": [{"ctVal": "100", "ctMult": "1", "ctValCcy": "USD"}]})))       # contrat en dollars : pas une taille en pièces
        self.assertTrue(okxct.ask("CCC", get({"code": "51001", "msg": "Instrument ID does not exist", "data": []})))
        self.assertFalse(okxct.ask("DDD", get({"code": "50011", "msg": "Too Many Requests", "data": []})))
        self.assertFalse(okxct.ask("DDD", get(["?"])))
        self.assertEqual([okxct.size(b) for b in ("BBB", "CCC", "DDD")], [None] * 3)

    def test_fil(self):
        n = []

        def fetch(url, timeout=0):
            n.append(url.split("instId=")[1].split("-")[0])
            if len(n) < 3:
                raise OSError("réseau absent")
            return {"code": "0", "data": [{"ctVal": "0.1", "ctMult": "1", "ctValCcy": n[-1]}]}
        stop = threading.Event()
        with mock.patch.object(okxct, "AGAIN", (0.0,) * 4):
            t = okxct.learn(["BTC", "ZEC", "HYPE"], fetch, stop)
            t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual((n, okxct.size("ZEC"), okxct.size("HYPE")), (["ZEC", "HYPE", "ZEC", "HYPE"], 0.1, 0.1))
        self.assertIsNone(okxct.learn(["BTC", "ETH", "SOL", "PUMP", "ZEC"], None, stop))                        # tout est su : aucun fil, aucune demande

    def test_taille_inconnue_le_carnet_okx_attend(self):
        """Jusqu'à la V73, une paire inconnue comptait 1 pièce par contrat : murs et échelle faux, sans le dire."""
        b, a = [(780.0, 50.0, 3)], [(781.0, 20.0, 1)]
        self.assertEqual(more_levels(1.0, b, a, None, None), ([], [], []))
        self.assertEqual(more_levels(1.0, b, a, 0.1, None), ([(780.0, 5.0)], [(781.0, 2.0)], ["OKX"]))
        flow = OrderFlow(["ZECUSDT"], "wss://x", "wss://y", lambda s: None, threaded=False)
        flow.okx["ZEC-USDT-SWAP"].levels = lambda: (b, a)
        asked = []
        src = real_sources("ZECUSDT", flow, lambda url, timeout=0: asked.append(url) or {"data": [{"bids": [["780", "50", "0", "3"]], "asks": []}]})
        self.assertEqual((src["okx"](), src["okxDeep"](), asked), (None, None, []))
        okxct._got["ZEC"] = 0.1
        self.assertEqual((src["okx"](), src["okxDeep"]()), (([(780.0, 5.0)], [(781.0, 2.0)]), ([(780.0, 5.0)], [])))


class IdeesTest(_Case):
    """ZEC et HYPE se tradent sur la vague des 31, sans jamais compter dedans."""
    PAIRS = ("PUMPUSDT", "ZECUSDT")

    def guest(self, **kw):
        self.net.data["ZECUSDT"] = coin(px=780.0, **kw)

    def make(self, folder=None, pairs=PAIRS):
        return super().make(folder, pairs)

    def test_zec_signale_pendant_la_vague(self):
        self.guest()
        x, = self.make().step()
        self.assertEqual((x["sym"], x["side"], x["own"], len(x["wave"])), ("ZECUSDT", -1, True, 5))
        self.assertNotIn("ZECUSDT", x["wave"])
        self.assertAlmostEqual(x["entry"], self.net.data["ZECUSDT"]["k"][-1][4])

    def test_sans_son_propre_signal_rien(self):
        self.net.data["ZECUSDT"] = slope(px=780.0)
        r = self.make()
        self.assertEqual(r.step(), [])
        self.assertIsNotNone(r.pair("ZECUSDT"))                                       # ses faits restent lisibles

    def test_zec_ne_fait_pas_la_vague(self):
        """Quatre cryptos et ZEC : pas de vague. La règle mesurée sur les 31 cryptos ne bouge pas."""
        self.net.data = market(lag=(40, 28, 16, None, None))
        self.guest()
        r = self.make(pairs=("SOLUSDT", "ZECUSDT"))
        self.assertEqual(r.step(), [])
        self.assertEqual(r.waves()["acheteurs"]["n"], 4)
        self.assertIn("ZECUSDT", {s["sym"] for s in r.signals})
        self.assertEqual((r.status()["n"], r.status()["ok"]), (8, 8))

    def test_zec_ne_declenche_pas_le_bitcoin(self):
        """ZEC signale seule pendant une vague et sa place est prise : le Bitcoin n'entre pas à cette heure-là, la règle mesurée n'en donne aucune."""
        d = {**market(), "ZECUSDT": coin(px=780.0)}
        S = {k: serie(k, v) for k, v in d.items()}
        ctx, j = sw.Contexte(SPX, DVOL), S["BTCUSDT"].at(T0)
        sig = {k: sw.signal(S[k], S[k].at(T0), S["BTCUSDT"], ctx) for k in ("SOLUSDT", "ZECUSDT")}
        self.assertTrue(j > 0 and all(sw.counts(x) for x in sig.values()))
        W = sw.Vague([{"sym": f"C{i}USDT", "t": T0 - 4 * H, "setup": "acheteurs", "pts": 9} for i in range(5)] + list(sig.values()))
        self.assertEqual(len(W.at("acheteurs", T0)), 6)                               # ZEC n'y est pas
        ask = lambda born, full=(): (sw.propose(T0, born, W, S, ctx, ("BTCUSDT", "ZECUSDT"), [{"t": T0 - H, "sym": s, "side": -1, "end": None} for s in full]) or {}).get("sym")
        self.assertEqual(ask([sig["SOLUSDT"]]), "BTCUSDT")
        self.assertEqual(ask([sig["ZECUSDT"]]), "ZECUSDT")
        self.assertIsNone(ask([sig["ZECUSDT"]], ["ZECUSDT"]))
        self.assertEqual(ask([sig["SOLUSDT"], sig["ZECUSDT"]], ["ZECUSDT"]), "BTCUSDT")

    def test_seulement_les_paires_suivies(self):
        self.guest()
        self.net.data["HYPEUSDT"] = coin(px=70.0)
        r = self.make(pairs=("PUMPUSDT", "ZECUSDT", "XYZUSDT"))
        r.step()
        self.assertEqual((r.pairs, r.guests), (["PUMPUSDT", "ZECUSDT"], ("ZECUSDT",)))
        self.assertEqual({c[1] for c in self.net.calls} & {"HYPEUSDT", "XYZUSDT"}, set())

    def test_zec_en_retard_est_attendue_puis_laissee(self):
        self.guest()
        self.net.down = {"ZECUSDT"}
        r = self.make()
        self.assertEqual(r.step(), [])
        self.assertEqual((r.cursor, r.state), (T0 - sw.H4, "attend 1 crypto(s) en retard"))
        self.net.down = set()
        self.at(5 * MIN)
        self.assertEqual([x["sym"] for x in r.step()], ["ZECUSDT"])
        r = self.make(self.dir + "/b")
        self.net.down = {"ZECUSDT"}
        self.at(20 * MIN)
        self.assertEqual((r.step(), r.cursor), ([], T0))                               # un quart d'heure plus tard, la clôture est jugée sans elle

    def test_la_mesure_accepte_un_telechargement_coupe(self):
        from tools import mesure_swing as ms
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.csv", "1790000000000,1,2,0.5,1.5,10,0,15,3,6\n")
        n = []

        def urlopen(req, timeout=0):
            n.append(req.full_url)
            if len(n) == 1:
                raise http.client.IncompleteRead(b"")
            if "/monthly/klines/" not in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "", {}, None)
            return io.BytesIO(z.getvalue())
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch("time.sleep"), mock.patch("data.fred.fetch", return_value=[]), \
                mock.patch("ingest.venues.Deribit") as D:
            D.return_value.dvol.return_value = []
            import datetime
            now = datetime.datetime.now(datetime.timezone.utc)
            ms.download(Path(self.dir) / "x", ["ZECUSDT"], (now.year, now.month), "https://exemple/", 1, lambda m: None)
        self.assertEqual(n[0], n[1])
        self.assertTrue((Path(self.dir) / "x" / "ZECUSDT.csv.gz").exists())


class LegerTest(_Sync):
    """Au-delà de la troisième paire : trois jours de transactions, et pas de rattrapage de la journée par l'API (le Bitcoin attendrait 2 h 30)."""

    def sync(self, light=True):
        return tr.TradeSync("TESTUSDT", self.dir, 3, self.mk.get, self.mk.fetch, now_ms=lambda: self.mk.now, rest_pause=0.0, light=light)

    def setUp(self):
        super().setUp()
        self.asked, get = [], self.mk.get
        self.mk.get = lambda path, p: self.asked.append(p) or get(path, p)
        for k, v in (("JUMP_N", 100),):
            q = mock.patch.object(tr, k, v)
            q.start()
            self.addCleanup(q.stop)

    def live(self, ts, a, b, skip=()):
        L = [x for x in self.trades if a < x[4] <= b]
        for i, (n, p, q, m, t) in enumerate(L):
            if i not in skip:
                ts.on_live({"a": n, "p": str(p), "q": str(q), "m": m, "T": t})
        self.mk.now = b
        return L

    for _n in [n for n in dir(_Sync) if n.startswith("test")]:
        locals()[_n] = None                                          # les essais de la V23 restent dans test_v23
    del _n

    def test_la_journee_commence_au_direct(self):
        ts, t0 = self.sync(), self.now
        L = self.live(ts, t0, t0 + 2 * HOUR, skip=range(300, 340))
        self.assertTrue(run_until(ts, lambda: ts.head_id == L[-1][0] and D0 - 2 * DAY in ts.done, 4000))
        self.assertEqual([p for p in self.asked if p.get("startTime")], [])
        self.assertTrue(self.asked and all(p["fromId"] > L[0][0] for p in self.asked))          # le seul trou comblé par l'API est celui de la coupure
        self.assertFalse(ts.fp.complete(D0, t0))                                                # la matinée n'est pas déclarée connue
        self.assertEqual(ts.fp.volume(D0, t0 - 300_000)[0], 0.0)
        self.check_exact(ts, D0 - 2 * DAY, D0)
        a = L[0][4] - L[0][4] % 300_000 + 300_000
        self.check_exact(ts, a, t0 + 2 * HOUR - 600_000)
        self.assertAlmostEqual(ts.status()["today"], 2 / 8, delta=0.02)
        # redémarrage le lendemain : l'archive du jour remplit le trou, sans rien compter deux fois
        ts.flush()
        self.mk.now, self.mk.published = D0 + DAY + 2 * HOUR, {D0, D0 - DAY}
        two = self.sync()
        two.load()
        self.assertEqual(two.head_id, L[-1][0])
        self.assertTrue(run_until(two, lambda: D0 in two.done, 4000))
        self.check_exact(two, D0 - DAY, D0 + DAY)

    def test_sans_direct_elle_repart_de_la_derniere_minute(self):
        ts = self.sync()
        self.assertTrue(run_until(ts, lambda: ts.head_t is not None and ts.head_t > self.now - 60_000 and not ts.catching_up, 4000))
        self.assertEqual([sorted(p) for p in self.asked][0], ["endTime", "limit", "startTime", "symbol"])
        self.assertLess(len(self.asked), 4)
        self.assertFalse(ts.fp.complete(D0, self.now - 300_000))
        full = self.sync(light=False)                                                           # les trois premières paires rattrapent tout, comme avant
        self.assertTrue(run_until(full, lambda: full.head_t is not None and full.head_t >= self.now - 60_000 and not full.catching_up))
        self.check_exact(full, D0 - 2 * DAY, D0 + 5 * HOUR)

    def test_qui_est_suivi_en_leger(self):
        class Source:
            spot_base = "x"

            def _get(self, *a, **k):
                raise OSError
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            T = server.default_trades(Config(source="binance", symbols=SIX, data_dir=d), Source(), None)
            self.assertEqual({s: (T[s].days, T[s].light, T[s + ":spot"].days, T[s + ":spot"].light) for s in SIX},
                             {**{s: (15, False, 14, False) for s in SIX[:3]}, **{s: (3, True, 3, True) for s in SIX[3:]}})
            T = server.default_trades(Config(source="binance", symbols=SIX, data_dir=d, light_days=20), Source(), None)
            self.assertEqual((T["ETHUSDT"].days, T["ETHUSDT:spot"].days), (15, 14))              # jamais plus que les premières


if __name__ == "__main__":
    unittest.main()
