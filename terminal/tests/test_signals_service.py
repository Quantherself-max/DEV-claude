from __future__ import annotations
import json
import re
import tempfile
import unittest

from config import Config
from data.simulated import SimulatedSource
from engine import signals as sg
from server import App
from tests.test_data_server import NOW


class ServiceSignalsTests(unittest.TestCase):
    """Le service sur les donnees simulees (instant fixe) : niveaux, poches, profils, lecture de la strategie. Les idees viennent du radar (V72), qui ne
    lit que les donnees reelles : elles ont leurs propres tests (test_v72_regle.py, test_v72_radar.py, test_v72_bureau.py)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp.name, port=0)
        cls.app = App(cfg, env_path=__import__("pathlib").Path(cls.tmp.name) / ".env", make_source=lambda c: SimulatedSource(now_ms=NOW))
        cls.svc = cls.app.service
        cls.svc.refresh_all()
        cls.svc.compute_stats("BTCUSDT")                         # synchrone : probabilites, biais et rejeu historique

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_without_real_data_the_page_says_why_there_is_no_idea(self):
        s = self.svc.signals("BTCUSDT")
        json.dumps(s)
        self.assertEqual((s["ready"], s["on"], s["covered"], s["facts"], s["ideas"]), (False, True, False, None, []))
        self.assertEqual(s["why"], "le radar des idées ne lit que les données réelles")
        with self.assertRaises(KeyError):
            self.svc.signals("XXX")

    def test_price_pools_sweeps_and_detailed_cvd_are_in_the_state(self):
        st = self.svc.get_state("BTCUSDT", "1h")
        pp = st["liquidity"]["pricePools"]
        self.assertTrue(pp, "des poches visibles dans le prix existent toujours (plus haut / plus bas de la veille, creux, sommets)")
        for p in pp:
            self.assertIn(p["side"], ("long", "short"))
            self.assertGreater(p["hi"], p["lo"])
            self.assertTrue(p["src"])
            self.assertFalse(p["magnet"])
        self.assertTrue(any(l["name"].endswith("(prix)") for l in st["levels"]))
        self.assertTrue(all(l["family"] is None for l in st["levels"] if l["name"].endswith("(prix)")))
        cv = st["context"]["cvd"]
        for k in ("swingDiv", "absorb", "imb1", "imb4", "imb24"):
            self.assertIn(k, cv)
        json.dumps(st["context"])
        names = " ".join(p["src"] for p in pp)
        self.assertIsNone(re.search(r"\b(PDL|PDH|PWL|PWH|PML|PMH)\b", names), names)

    def test_period_profiles_use_five_minute_candles_when_they_cover_the_period(self):
        """V70 : les traits POC, VAH, VAL sont ceux des profils dessinés, faits sur bougies de 5 minutes."""
        from engine import sessionvp
        m = self.svc.markets["BTCUSDT"]
        self.assertTrue(m.store.m5_old, "les bougies 5 min plus anciennes (70 jours) sont chargees")
        m5 = m.store.fine_m5()
        self.assertTrue(all(m5[i].t < m5[i + 1].t for i in range(len(m5) - 1)))
        self.assertGreater(m5[-1].t - m5[0].t, 60 * 86_400_000)
        st = self.svc.get_state("BTCUSDT", "1h")
        now = self.svc.source.now_ms()
        ws = sg.week_start(now)
        lv = {l["name"]: l["price"] for l in st["levels"]}
        w = m.session_profile("W")
        self.assertEqual((w["source"], w["start"]), ("5 min", ws))
        self.assertAlmostEqual(lv["wPOC"], w["poc"], places=6)
        day = [k for k in m5 if k.t >= now // 86_400_000 * 86_400_000]
        if len(day) >= 3:                                        # (pas de POC du jour pendant le premier quart d'heure)
            self.assertAlmostEqual(lv["dPOC"], sessionvp.build(day, fp=m.fp, now=now, unit=m.tick(), mins=m.minutes)["poc"], places=6)
        pw = sessionvp.build([k for k in m5 if ws - 7 * 86_400_000 <= k.t < ws], unit=m.tick(), mins=m.minutes)
        pm = m.extra_profile("PM")
        self.assertEqual(pm["source"], "5 min")
        for name, p in (("pw", pw), ("pm", pm), ("py", m.extra_profile("PY"))):
            for k in ("POC", "VAH", "VAL"):
                self.assertAlmostEqual(lv[name + k], p[k.lower()], places=6, msg=name + k)

    def test_live_view_of_the_users_strategy(self):
        v = self.svc.strategy("BTCUSDT")
        self.assertTrue(v["ready"])
        json.dumps(v)
        self.assertGreaterEqual(len(v["levels"]), 6)
        names = {l["name"] for l in v["levels"]}
        self.assertIn("VWAP du mois", names)
        self.assertIn("VWAP de la semaine", names)
        for l in v["levels"]:
            self.assertEqual(l["side"], "below" if l["value"] < v["price"] else "above")
            self.assertIn(l["grp"], ("W", "M"))
        self.assertTrue(set(v["bars"]) <= {"1h", "4h"} and "1h" in v["bars"])
        b = v["bars"]["1h"]
        self.assertLessEqual(b["l"], b["h"])
        self.assertEqual(b["t"] % 3_600_000, 0)
        for t in b["triggers"]:
            self.assertTrue(b["l"] <= t["level"] <= b["h"])
            self.assertEqual(t["dir"], 1 if b["c"] > t["level"] else -1)
        for k in ("cw", "pw", "cm", "pm"):
            self.assertIn(k, v["vp"])
        self.assertTrue(all(p["price"] > v["price"] for p in v["pools"]["up"]))
        self.assertTrue(all(p["price"] < v["price"] for p in v["pools"]["dn"]))
        self.assertTrue(all(p["distAtr"] > 0 for p in v["pools"]["up"] + v["pools"]["dn"]))
        sw = v["swing"]
        self.assertEqual(sw["pct"], 0.05)
        for a in sw["anchors"]:
            self.assertIn(a["kind"], ("H", "L"))
            self.assertLessEqual(a["ageD"], 30.01)
            self.assertGreater(a["tc"], a["t"])
            self.assertEqual(a["side"], "below" if a["value"] < v["price"] else "above")
            if a["touch"]:
                self.assertIn(a["touch"]["dir"], (-1, 1))
        self.assertEqual([a["t"] for a in sw["anchors"]], sorted((a["t"] for a in sw["anchors"]), reverse=True))
        with self.assertRaises(KeyError):
            self.svc.strategy("XXX")

    def test_new_anchored_vwaps_are_levels_with_anchor_and_group(self):
        st = self.svc.get_state("BTCUSDT", "1h")
        av = [l for l in st["levels"] if l["kind"] == "avwap"]
        names = {l["name"] for l in av}
        self.assertTrue(any(n.startswith("AVWAP bas") or n.startswith("AVWAP haut") for n in names), names)
        for l in av:
            self.assertTrue(l["anchor"])
            self.assertTrue(l["group"].startswith("aVWAP"))
        self.assertEqual(len({l["group"] for l in av}), len(av))


if __name__ == "__main__":
    unittest.main()
