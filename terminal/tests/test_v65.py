"""V65 : flux des ETF au comptant (bitcoin, ether, solana) dans l'onglet Quant : entrées et sorties sur 24 heures (dernière séance),
48 heures, la semaine et le mois, détail par fonds. Source Farside (sans clé), puis SoSoValue avec une clé enregistrée dans .env.
Les pages Farside de test reprennent de vrais chiffres du tableau (tests/etf_fixtures.py)."""
from __future__ import annotations
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import server
from ingest import etf as E
from ingest.core import HttpClient
from tests import etf_fixtures as F

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")
M = Decimal(1_000_000)
TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}
NOW = 1_763_715_600.0                     # vendredi 21/11/2026, 09:00 UTC : la séance du 20/11 est publiée


class Net:
    """Faux réseau : adresse -> (statut, corps) ; garde les adresses et les en-têtes demandés."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        for k, v in self.routes.items():
            if k in url:
                st, body = v(url) if callable(v) else v
                return st, {}, body.encode("utf-8") if isinstance(body, str) else body
        return 404, {}, b"not found"


def flows(tmp, routes, key=""):
    net = Net(routes)
    fs = HttpClient("Farside", E.FARSIDE, transport=net, sleep=lambda s: None, retries=1)
    so = HttpClient("SoSoValue", E.SOSO, transport=net, sleep=lambda s: None, retries=1)
    price = {"BTC": 91_000.0, "SOL": 140.0}
    f = E.EtfFlows(tmp, key=lambda: key, price=lambda a: price.get(a), farside=fs, soso=so, now=lambda: NOW, autostart=False)
    return f, net


class FarsideTest(unittest.TestCase):
    def test_both_layouts_read_the_same(self):
        a, b = E.parse_farside(F.BTC_HTML), E.parse_farside(F.BTC_HTML_3)
        self.assertEqual(a["days"], b["days"])
        self.assertEqual([f["ticker"] for f in a["funds"]], ["IBIT", "FBTC", "BITB", "ARKB", "BTCO", "EZBC", "BRRR", "HODL", "BTCW", "MSBT", "GBTC", "BTC"])
        self.assertEqual([f["issuer"] for f in b["funds"]][:3], ["BlackRock", "Fidelity", "Bitwise"])
        self.assertEqual(a["funds"][9]["issuer"], "Morgan Stanley")
        d = a["days"]["2026-11-20"]
        self.assertEqual((d["t"], d["f"]["IBIT"], d["f"]["MSBT"]), (Decimal("-669.2") * M, Decimal("-544.7") * M, Decimal("2.3") * M))
        self.assertEqual(len(a["days"]), 10)                              # « Minimum » et l'autre tableau ne sont pas des séances

    def test_solana_seed_pending_and_cumul(self):
        s = E.parse_farside(F.SOL_HTML)
        self.assertEqual(len(s["days"]), 14)                              # ligne « Seed » (avec « 102.7* ») ignorée
        self.assertEqual(s["pending"], ["2026-10-23"])                    # « - » partout : séance pas encore publiée
        self.assertNotIn("2026-10-23", s["days"])
        self.assertEqual((s["cum"]["BSOL"], s["cumTotal"]), (Decimal("1169.4") * M, Decimal(1532) * M))
        self.assertEqual(s["days"]["2026-10-21"]["f"]["MSOL"], Decimal("0.6") * M)

    def test_late_fund_and_bad_pages(self):
        rows = F.BTC_ROWS[:-1] + [("20 Nov 2026", "- | (72.4) | (7.0) | 0.0 | 0.0 | (1.7) | 0.0 | 0.0 | 0.0 | 2.3 | (32.8) | (12.9) | (124.5)")]
        p = E.parse_farside(F.page_one_header(F.BTC_HEAD, rows, []))
        self.assertIsNone(p["days"]["2026-11-20"]["f"]["IBIT"])           # BlackRock pas encore publié : la séance compte, IBIT est nommé
        with self.assertRaises(E.IngestError) as c:
            E.parse_farside(F.CLOUDFLARE)
        self.assertEqual(c.exception.kind, "blocked")
        with self.assertRaises(E.IngestError):
            E.parse_farside("<table><tr><td>05 Oct 2026</td><td>1</td><td>2</td></tr></table>")      # pas d'en-tête Total : rien de deviné
        with self.assertRaises(E.IngestError):
            E.parse_farside(F.page_one_header(F.BTC_HEAD, [("20 Nov 2026", "abc" + F.BTC_ROWS[-1][1][7:])], []))


class WindowsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = E.parse_farside(F.BTC_HTML)
        cls.v = E.build_view("BTC", p["days"], p["funds"], 91_000.0)
        cls.W = {w["k"]: w for w in cls.v["windows"]}

    def test_the_four_windows(self):
        W = self.W
        self.assertEqual((W["d1"]["from"], W["d1"]["usd"]), ("2026-11-20", Decimal("-669.2") * M))
        self.assertEqual((W["d2"]["from"], W["d2"]["usd"]), ("2026-11-19", Decimal("-1251.5") * M))
        self.assertEqual((W["w"]["from"], W["w"]["n"], W["w"]["usd"], W["w"]["complete"]), ("2026-11-16", 5, Decimal("-1790.0") * M, True))
        self.assertEqual((W["m"]["from"], W["m"]["n"], W["m"]["usd"]), ("2026-11-09", 10, Decimal("-2855.3") * M))
        self.assertFalse(W["m"]["complete"])                               # le tableau lu commence le 09/11 : le mois n'est pas entier, on le dit
        self.assertAlmostEqual(float(W["d1"]["coin"]), -669.2e6 / 91_000, places=6)

    def test_streak_pace_and_funds(self):
        s = self.v["streak"]
        self.assertEqual((s["sign"], s["n"], s["since"], s["usd"]), (-1, 4, "2026-11-17", Decimal("-1797.9") * M))
        self.assertEqual((self.v["pace"]["week"], self.v["pace"]["month"]), (Decimal("-358") * M, Decimal("-285.53") * M))
        f = {r["ticker"]: r for r in self.v["funds"]}
        self.assertEqual(self.v["funds"][0]["ticker"], "IBIT")             # rangés par poids sur le mois
        self.assertEqual((f["IBIT"]["w"], f["MSBT"]["m"]), (Decimal("-1367.5") * M, Decimal("107.7") * M))   # Morgan Stanley achète quand les autres vendent
        self.assertEqual((f["BTCO"]["d1"], f["BTCO"]["w"]), (Decimal(0), Decimal("-6.5") * M))       # zéro publié : zéro, pas « inconnu »
        v = E.verdict(self.v)
        self.assertEqual(v["bias"], -2)
        self.assertIn("4 séances de sorties d'affilée", v["label"])

    def test_week_counts_calendar_days(self):
        days = {d: {"t": Decimal(1), "f": {}} for d in ("2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10")}
        W = {w["k"]: w for w in E.build_view("BTC", days, [])["windows"]}
        self.assertEqual((W["w"]["from"], W["w"]["n"]), ("2026-11-04", 5))     # 7 jours avant le 10/11 : du 04 au 10, week-end sans séance
        self.assertTrue(W["w"]["complete"])
        self.assertEqual(E.build_view("BTC", {}, [])["windows"], [])


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def test_farside_snapshot_and_archive(self):
        f, net = flows(self.tmp, {"/btc/": (200, F.BTC_HTML), "/sol/": (200, F.SOL_HTML), "/eth/": (200, F.CLOUDFLARE)})
        s = f.snapshot()
        b, sol, eth = s["assets"]["BTC"], s["assets"]["SOL"], s["assets"]["ETH"]
        self.assertEqual((b["src"], b["last"], b["windows"][2]["usd"]), ("Farside", "2026-11-20", -1790e6))
        self.assertEqual(sol["pending"], ["2026-10-23"])
        self.assertIn("Cloudflare", eth["error"])                          # refus dit tel quel, rien d'inventé
        self.assertIn("aucune clé SoSoValue", " ".join(eth["errors"]))
        self.assertEqual(eth["windows"], [])
        real = E.EtfFlows(None, autostart=False).farside.headers
        self.assertTrue(real["User-Agent"].startswith("liq-terminal/65") and real["Accept"] == "text/html")   # pas de déguisement en navigateur
        json.dumps(s)                                                      # prêt pour la page (plus de Decimal)
        g, net2 = flows(self.tmp, {})                                      # redémarrage : la photo revient du disque, sans réseau
        g.next_t, g.used_key = NOW + 999, ""
        s2 = g.snapshot()
        self.assertEqual(s2["assets"]["BTC"]["windows"][2]["usd"], -1790e6)
        self.assertEqual(s2["assets"]["SOL"]["cum"], 1532e6)
        self.assertEqual(net2.calls, [])

    def test_blocked_farside_waits_and_old_days_are_kept(self):
        f, net = flows(self.tmp, {"/btc/": (200, F.BTC_HTML)})
        f.refresh()
        net.routes = {"farside": (403, F.CLOUDFLARE)}
        f.refresh()
        n = len(net.calls)
        f.refresh()
        self.assertEqual(len(net.calls), n)                                # Farside a refusé : on le laisse tranquille quelques heures
        s = f.snapshot()
        self.assertTrue(s["assets"]["BTC"]["stale"])                       # ancienne photo gardée, et dite comme telle
        self.assertEqual(s["assets"]["BTC"]["windows"][0]["usd"], -669.2e6)
        # une lecture plus courte ne fait pas oublier les séances plus anciennes
        f.farside_pause = {}
        net.routes = {"/btc/": (200, F.page_one_header(F.BTC_HEAD, F.BTC_ROWS[-3:], []))}
        f.refresh()
        self.assertEqual(len(f.data["BTC"]["days"]), 10)

    def test_sosovalue_with_a_key(self):
        summ = {"code": 0, "message": "success", "data": [
            {"date": "2026-11-20", "total_net_inflow": -669200000, "total_value_traded": 5e9, "total_net_assets": 98000000000, "cum_net_inflow": 51000000000},
            {"date": "2026-11-19", "total_net_inflow": "-582300000", "total_net_assets": 1, "cum_net_inflow": 1}]}
        fund = {"code": 0, "data": {"list": [{"date": "2026-11-20", "net_inflow": -544700000}, {"date": "2026-11-19", "net_inflow": -541100000}]}}
        routes = {"farside": (403, F.CLOUDFLARE), "summary-history": (200, json.dumps(summ)), "/etfs/IBIT/history": (200, json.dumps(fund)),
                  "/etfs?": (200, json.dumps({"code": 0, "data": [{"ticker": "IBIT", "institute": "BlackRock"}]}))}
        f, net = flows(self.tmp, routes, key="SOSO-secret-key-123456")
        s = f.snapshot()
        b = s["assets"]["BTC"]
        self.assertEqual((b["src"], b["windows"][1]["usd"], b["aum"], b["cum"]), ("SoSoValue", -1251.5e6, 98e9, 51e9))
        self.assertEqual(b["funds"][0], {**b["funds"][0], "ticker": "IBIT", "issuer": "BlackRock", "d1": -544.7e6})
        soso = [h for u, h in net.calls if "sosovalue" in u]
        self.assertTrue(soso and all(h.get("x-soso-api-key") == "SOSO-secret-key-123456" for h in soso))
        self.assertTrue(any("symbol=BTC" in u and "country_code=US" in u for u, _ in net.calls))
        self.assertNotIn("secret", json.dumps(s))                          # la clé ne sort jamais vers la page
        self.assertTrue(s["keySet"])

    def test_sosovalue_refusals_are_explained(self):
        routes = {"farside": (403, F.CLOUDFLARE), "sosovalue": (401, '{"code":401,"message":"invalid api key"}')}
        f, _ = flows(self.tmp, routes, key="bad-key-0000")
        b = f.snapshot()["assets"]["BTC"]
        self.assertIn("SoSoValue refuse la clé", " ".join(b["errors"]))
        f2, _ = flows(tempfile.mkdtemp(dir=self.tmp), {"farside": (403, F.CLOUDFLARE), "sosovalue": (200, '{"code": 40001, "message": "quota"}')}, key="k-123456789")
        self.assertIn("quota", " ".join(f2.snapshot()["assets"]["SOL"]["errors"]))


class HttpTextTest(unittest.TestCase):
    def test_text_mode_and_retry_keep_json(self):
        seq = [(503, {}, b"busy"), (200, {}, b'{"a": 1.5}')]
        c = HttpClient("x", "https://x", transport=lambda u, h, t: seq.pop(0), sleep=lambda s: None, retries=2)
        self.assertEqual(c.get("/j"), {"a": Decimal("1.5")})               # après une erreur, la réponse est toujours lue en JSON
        c2 = HttpClient("x", "https://x", transport=lambda u, h, t: (200, {}, b"<table></table>"), sleep=lambda s: None)
        self.assertEqual(c2.get("/p", text=True), "<table></table>")


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from data.simulated import SimulatedSource
        from server import App
        from tests.test_assistant import cfg
        from tests.test_data_server import NOW as SNOW
        cls.tmp = tempfile.TemporaryDirectory(**TMP_KW)
        c = cfg(data_dir=cls.tmp.name, port=0, telegram_token="", telegram_chat_id="")
        cls.app = App(c, env_path=Path(cls.tmp.name) / ".env", make_source=lambda c: SimulatedSource(now_ms=SNOW), make_hub=lambda c, s: None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_page_and_settings(self):
        out = self.app.etf_page()
        self.assertEqual(out["ok"], False)                                 # données simulées : jamais de flux inventés
        f, _ = flows(tempfile.mkdtemp(dir=self.tmp.name), {"/btc/": (200, F.BTC_HTML)})
        self.app.etf = f
        self.assertEqual(self.app.etf_page()["assets"]["BTC"]["last"], "2026-11-20")
        s = self.app.save_settings({"etfKey": "SOSO-abcdef123456"})
        env = (Path(self.tmp.name) / ".env").read_text()
        self.assertIn("TERMINAL_SOSOVALUE_API_KEY=SOSO-abcdef123456", env)
        self.assertEqual((s["etf"]["configured"], s["etf"]["keyHint"]), (True, "...3456"))
        self.assertNotIn("abcdef", json.dumps(s))
        self.assertEqual(self.app.cfg.etf_key, "SOSO-abcdef123456")
        from prefsync import SKIP_RE
        self.assertTrue(SKIP_RE.search("TERMINAL_SOSOVALUE_API_KEY"))     # jamais recopiée dans le dossier synchronisé
        with self.assertRaises(ValueError):
            self.app.save_settings({"etfKey": "clé avec espaces"})


class PageTest(unittest.TestCase):
    def test_wired(self):
        q = read("qtab.js")
        for s in ("function etfCard()", "['etf', 'gex', 'cexflow', 'options?part=resume'].map(u => LT.api('/api/' + u)", "Flux des ETF", "Fonds par fonds, 7 jours", "Dernière séance"):
            self.assertIn(s, q, s)
        h, a = read("index.html"), read("app.js")
        self.assertIn('id="etfKey" type="password"', h)
        self.assertIn("body.etfKey = $('#etfKey').value.trim()", a)
        self.assertIn('data-set="etf"', h)                               # V69 : sa propre rubrique dans les réglages
        self.assertIn('if u.path == "/api/etf":', (ROOT / "server.py").read_text(encoding="utf-8"))

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (65, 65))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[5-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("qtab.js", "app.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
