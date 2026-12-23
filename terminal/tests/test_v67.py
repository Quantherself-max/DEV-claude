"""V67 : profils de volume du comptant (mêmes outils que ceux des perpétuels) et niveaux clés pris sur un seul marché (comptant seul,
perpétuel seul), zones où le comptant pèse bien plus que d'habitude, POC vierges des deux marchés."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import server
from data.spotprof import SpotProfiles
from engine import sessionvp, spotvp
from engine.atr import Candle

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")
M5, H1, DAY = 300_000, 3_600_000, 86_400_000
NOW = 1_796_860_800_000 + 5 * H1 + 7 * 60_000          # mercredi 09/12/2026, 05 h 07 UTC


def prof(poc, vah, val, hvn=(), lvn=(), step=10.0):
    return {"poc": poc, "vah": vah, "val": val, "hvn": [list(x) for x in hvn], "lvn": [list(x) for x in lvn], "step": step, "rows": []}


class CompareTest(unittest.TestCase):
    def test_levels_on_one_market_only(self):
        spot = prof(100_000, 101_000, 99_000, hvn=[(98_000, 98_200, 0.4)], lvn=[(99_500, 99_600, 0.1)])
        perp = prof(100_010, 101_500, 99_005, hvn=[(100_900, 101_100, 0.3)], lvn=[(97_000, 97_100, 0.1)])
        c = spotvp.compare(spot, perp, 100_000)
        self.assertEqual(c["tol"], 50.0)                                      # 0,05 % du prix (les pas de 10 $ donneraient 15 $)
        so = {(x["type"], x["price"]) for x in c["spotOnly"]}
        po = {(x["type"], x["price"]) for x in c["perpOnly"]}
        self.assertEqual(so, {("HVN", 98_100), ("LVN", 99_550)})              # le HVN et le trou du comptant n'ont rien en face
        self.assertIn(("VAH", 101_500), po)                                    # la VAH des perpétuels n'est pas sur le comptant
        self.assertIn(("LVN", 97_050), po)
        both = {x["type"]: x["other"]["type"] for x in c["both"]}
        self.assertEqual(both["POC"], "POC")
        self.assertEqual(both["VAH"], "HVN")                                   # VAH du comptant = HVN des perpétuels : pris sur les deux
        self.assertEqual(both["VAL"], "VAL")
        self.assertEqual(spotvp.compare(None, perp)["spotOnly"], [])

    def test_lvn_only_against_lvn(self):
        spot = prof(100, 110, 90, lvn=[(104, 105)], step=1)
        perp = prof(100, 110, 90, hvn=[(104, 105, 0.5)], step=1)
        c = spotvp.compare(spot, perp)
        self.assertEqual([x["type"] for x in c["spotOnly"]], ["LVN"])
        self.assertEqual([x["type"] for x in c["perpOnly"]], ["HVN"])

    def test_heavy_zones(self):
        rows = lambda vols, extra=None: [[100 + i, v + (extra.get(i, 0) if extra else 0), None] for i, v in enumerate(vols)]
        perp = {"step": 1.0, "rows": rows([10.0] * 20)}
        spot = {"step": 1.0, "rows": rows([2.0] * 20, {12: 6.0, 13: 6.0, 14: 6.0})}
        z = spotvp.heavy_zones(spot, perp)
        self.assertEqual(len(z), 1)
        self.assertEqual((z[0]["lo"], z[0]["hi"]), (112.0, 115.0))
        self.assertGreater(z[0]["ratio"], 1.5)
        self.assertEqual(spotvp.heavy_zones({"step": 1.0, "rows": rows([2.0] * 20)}, perp), [])     # même répartition : aucune zone

    def test_naked(self):
        later = [Candle(10, 0, 105, 95, 100, 1), Candle(20, 0, 130, 120, 125, 1)]
        pocs = [{"poc": 100, "t_end": 5}, {"poc": 110, "t_end": 5}, {"poc": 125, "t_end": 15}, {"poc": 140, "t_end": 5}]
        out = spotvp.naked(pocs, lambda t: [k for k in later if k.t >= t])
        self.assertEqual([x["poc"] for x in out], [110, 140])


def candles(interval, a, b, base=50_000.0, wiggle=400.0):
    step = M5 if interval == "5m" else H1
    t = a - a % step
    out = []
    while t <= b:
        i = t // step
        mid = base + wiggle * ((i % 37) / 37 - 0.5)
        out.append(Candle(t, mid, mid + 30, mid - 30, mid + 5, 2.0, 1.1))
        t += step
    return out


class SpotProfilesTest(unittest.TestCase):
    def test_profiles_compare_and_refresh(self):
        calls = []

        def fetch(iv, a, b):
            calls.append((iv, a, b))
            return candles(iv, a, b)
        perp_bars = candles("5m", NOW - 3 * DAY, NOW, base=50_300.0)
        perp = lambda k: sessionvp.build([x for x in perp_bars if x.t >= NOW - NOW % DAY], target_rows=100) if k == "D" else None
        sp = SpotProfiles("BTCUSDT", fetch, perp=perp, perp_naked=lambda k: [{"poc": 50_310.0, "t_end": NOW - DAY}],
                          price=lambda: 50_000.0, now_ms=lambda: NOW, autostart=False)
        r = sp.snapshot(["D", "W", "M", "A"])
        self.assertTrue(r["ready"])
        self.assertEqual(r["notKinds"], ["A"])                                   # tout l'historique : perpétuels seulement
        self.assertIn("comptant Binance", r["profiles"]["W"]["label"])
        self.assertEqual(r["profiles"]["W"]["market"], "spot")
        self.assertEqual(r["profiles"]["D"]["source"], "5 min")
        self.assertIn("D", r["compare"])                                         # le jour a un profil des perpétuels en face
        self.assertNotIn("W", r["compare"])
        self.assertTrue(r["compare"]["D"]["perpOnly"] or r["compare"]["D"]["spotOnly"])   # 300 $ d'écart : des niveaux d'un seul marché
        self.assertEqual({c[0] for c in calls}, {"5m", "1h"})
        n = len(calls)
        sp.at = 0
        sp.snapshot(["D"])                                                       # rafraîchissement : seulement la fin
        tail = calls[n:]
        self.assertEqual(len(tail), 2)
        self.assertTrue(all(a >= NOW - 3 * H1 for _, a, _ in tail))               # V70 : les deux dernières bougies fermées sont relues aussi
        self.assertTrue(all(abs(x["poc"] / 50_000 - 1) <= 0.15 for x in r["naked"]["D"]["spot"]))

    def test_unreachable_spot_is_said(self):
        def boom(iv, a, b):
            raise OSError("HTTP 451")
        sp = SpotProfiles("BTCUSDT", boom, now_ms=lambda: NOW, autostart=False)
        r = sp.snapshot(["D"])
        self.assertEqual((r["ready"], r["error"]), (False, "OSError: HTTP 451"))


class AppTest(unittest.TestCase):
    def test_route_with_simulated_spot(self):
        from config import Config
        tmp = tempfile.mkdtemp()
        try:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=tmp, port=0), env_path=None)
            app.service.refresh_all()
            self.assertFalse(app.spot_profiles_page("ETHUSDT", ["D"])["ready"])           # paire non suivie
            r = app.spot_profiles_page("BTCUSDT", ["D", "W"])
            for _ in range(80):
                if r.get("ready"):
                    break
                time.sleep(0.25)
                r = app.spot_profiles_page("BTCUSDT", ["D", "W"])
            self.assertTrue(r["ready"], r)
            self.assertEqual(set(r["profiles"]), {"D", "W"})
            c = r["compare"]["W"]                                                 # comptant simulé = mêmes prix : mêmes niveaux
            self.assertEqual((c["spotOnly"], c["perpOnly"]), ([], []))
            self.assertGreater(len(c["both"]), 2)
        finally:
            shutil.rmtree(tmp, True)


class PageTest(unittest.TestCase):
    def test_wired(self):
        d, p, a = read("desk.js"), read("panels.js"), read("app.js")
        for s in ("spk: ['Comptant contre perpétuels'", "'nodes', 'dpoc', 'spk', 'npoc'", "sel('vpMkt'", "vpMkt: vpMktOf(s)"):
            self.assertIn(s, d, s)
        for s in ("drawSpotKeys(L, h) {", "this.drawSpotKeys(L, h);", "static SPOT_PAL", "ext && ext.outline && ext.outline[k]", "ext = {spot: sp}"):
            self.assertIn(s, p, s)
        self.assertIn("/api/spotprofiles?symbol=", a)
        self.assertIn('if u.path == "/api/spotprofiles":', (ROOT / "server.py").read_text(encoding="utf-8"))

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (67, 67))
        self.assertRegex(read("app.js"), r"const NEED_API = (6[7-9]|[7-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("desk.js", "panels.js", "app.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
