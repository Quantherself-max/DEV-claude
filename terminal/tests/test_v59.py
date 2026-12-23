"""V59 : la vue TPO refaite comme le TPO de TradingView, sur un seul graphique : prix en ligne, un profil par séance posé à son début (cases
grises, plus claires dans la zone de valeur), POC rouge prolongé, VAH / VAL en pointillés, première heure, ouverture et clôture, VWAP
glissants 7, 30, 90, 180 et 365 jours en escalier (engine/rollvwap.py), plus haut et plus bas affichés ; fusion des séances gardée ; les
outils de dessin aussi sur ce graphique, avec les mêmes dessins que le graphique principal."""
from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import server
from config import Config
from engine import rollvwap
from engine.atr import Candle
from server import App

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")
H = 3_600_000
DAY = 86_400_000
T0 = 1_790_000_000_000 - 1_790_000_000_000 % DAY


def bars(days, price=lambda d, h: 100.0 + d, vol=lambda d, h: 10.0, q=False):
    out = []
    for d in range(days):
        for h in range(24):
            p, v = price(d, h), vol(d, h)
            out.append(Candle(T0 + d * DAY + h * H, p, p + 1, p - 1, p, v, 0.0, p * v * 1.001 if q else 0.0))
    return out


class RollingVwapTest(unittest.TestCase):
    def test_window_is_the_last_n_days(self):
        b = bars(40)                                                     # jour d : prix typique 100 + d, même volume chaque jour
        r = rollvwap.rolling(b, T0 + 35 * DAY, windows=(7, 30))
        self.assertEqual([p[0] for p in r["7"]], [T0 + d * DAY for d in range(35, 40)])
        self.assertAlmostEqual(r["7"][0][1], sum(100 + d for d in range(29, 36)) / 7)
        self.assertAlmostEqual(r["30"][-1][1], sum(100 + d for d in range(10, 40)) / 30)

    def test_volume_weighted_and_exact_price_when_known(self):
        b = bars(8, vol=lambda d, h: 30.0 if d == 7 else 10.0)
        r = rollvwap.rolling(b, T0 + 7 * DAY, windows=(2,))
        self.assertAlmostEqual(r["2"][0][1], (106 * 10 + 107 * 30) / 40)  # le jour le plus échangé pèse plus
        q = rollvwap.rolling(bars(8, q=True), T0 + 7 * DAY, windows=(2,))
        self.assertAlmostEqual(q["2"][0][1], 106.5 * 1.001)               # montant en dollars connu : prix moyen exact

    def test_no_value_without_enough_history(self):
        r = rollvwap.rolling(bars(20), T0, windows=(7, 30))
        self.assertEqual(r["30"], [])                                     # 20 jours d'historique : pas de VWAP 30 jours
        self.assertEqual(r["7"][0][0], T0 + 6 * DAY)                      # le premier jour qui a 7 jours derrière lui
        self.assertEqual(rollvwap.rolling([], T0), {str(n): [] for n in rollvwap.WINDOWS})


class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=cls.tmp, port=0), env_path=None)
        cls.app.service.refresh_all()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_tpo_gives_rolling_vwaps_from_the_first_session(self):
        d = self.app.service.get_tpo("BTCUSDT", "D", 30)
        rv, first = d["rolling"], d["sessions"][0]["start"]
        self.assertEqual(sorted(rv, key=int), ["7", "30", "90", "180", "365"])
        for n in ("7", "30"):
            self.assertTrue(rv[n])
            self.assertEqual(rv[n][0][0], first - first % DAY)
            self.assertTrue(all(b[0] - a[0] == DAY for a, b in zip(rv[n], rv[n][1:])))
            self.assertTrue(all(d["sessions"][0]["low"] * 0.5 < v < d["sessions"][0]["high"] * 2 for _, v in rv[n]))
        m = self.app.service.markets["BTCUSDT"]
        self.assertIs(m.rolling_vwap(first), m.rolling_vwap(first))      # gardé tant que la dernière bougie ne change pas


class PageTest(unittest.TestCase):
    def test_one_chart_like_tradingview(self):
        js = read("tpo.js")
        for s in ("class TChart", "LightweightCharts.createChart", "addLineSeries({color: COL.line", "lineType: 1", "syncRv(d)", "data-tk=",
                  "data-tpo-o=", "'POC ▸'", "'VAH ▸'", "'VAL ▸'", "'Ouverture ▸'", "◂ Clôture", "Ceux jamais revisités",                     # V69 : les options sont rangées par famille
                  "this.tr = new Dessins(this)", "dReady()", "dPer()", "dBar(t)", "_merge: merge", "visHL()"):
            self.assertIn(s, js, s)
        for k in ("['va'", "['ib'", "['oc'", "['hl'"):                   # zone de valeur, première heure, ouverture et clôture, plus haut et plus bas
            self.assertIn(k, js, k)
        self.assertNotIn("function draw(k)", js)                         # l'ancienne vue en colonnes n'existe plus
        self.assertIn('<script src="tpo.js"></script>', read("index.html"))

    def test_drawings_shared_and_prefs(self):
        d = read("dessins.js")
        self.assertIn("this.store = Dessins.shared || (Dessins.shared = Dessins.load());", d)
        self.assertIn("if (p.dReady ? !p.dReady()", d)
        self.assertIn("(Dessins.all || [this]).forEach(d =>", d)
        app = read("app.js")
        self.assertIn("kind: 'D', rv7: true, rv30: true, rv90: false, rv180: false, rv365: false, va: true, oc: true, poc: 'naked', hl: true}", app)
        css = read("style.css")
        for s in (".tpochart{", ".tpodot{", ".panel.dt-on{position:relative;padding-left:46px}"):
            self.assertIn(s, css, s)
        self.assertNotIn(".tpocol", css)

    def test_version(self):
        self.assertGreaterEqual((int(server.VERSION), server.API_LEVEL), (59, 59))
        self.assertRegex(read("app.js"), r"const NEED_API = (59|[6-9]\d);")

    def test_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node absent")
        for f in ("tpo.js", "dessins.js", "app.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
