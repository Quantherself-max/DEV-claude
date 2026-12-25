"""V24.1, refait pour la V72 : bulles des gros ordres (web/carnet.js), exécutées avec Node quand il est installé (sinon ces tests sont sautés : le reste
du terminal n'a pas besoin de Node). Une bulle par bougie, jamais deux l'une sur l'autre, dessinées SOUS les bougies."""
from __future__ import annotations
import json
import math
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def run_js(body: str):
    """Charge panels.js et carnet.js (sans page) et execute `body`, qui renvoie une valeur JSON."""
    script = ("const fs = require('fs'), src = ['panels.js', 'carnet.js'].map(f => fs.readFileSync(process.argv[1] + '/' + f, 'utf8')).join('\\n');\n"
              "const {Panel, FlowUnder, Carnet} = new Function(src + '\\nreturn {Panel, FlowUnder, Carnet};')();\n"
              f"const out = (() => {{ {body} }})();\nprocess.stdout.write(JSON.stringify(out));")
    r = subprocess.run(["node", "-e", script, str(WEB)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "Node n'est pas installé")
class BubbleTests(unittest.TestCase):
    def test_bubbles_that_would_touch_become_one(self):
        out = run_js("""
            const p = (x, y, buy, sell, n, lo, hi, top) => ({x, y, buy, sell, n, lo, hi, top, t: x, t1: x + 5});
            const pts = [p(100, 50, 4e6, 1e6, 7, 84990, 85000, 2e6), p(106, 54, 0, 2e6, 2, 84970, 84980, 1.5e6), p(100, 200, 3e6, 0, 1, 84800, 84800, 3e6)];
            return Carnet.spread(pts, 1e6).map(b => [b.x, b.y, b.buy, b.sell, b.n, b.lo, b.hi, b.top, b.t, b.t1, !!b.merged]);""")
        self.assertEqual(out, [[100, 50, 4e6, 3e6, 9, 84970, 85000, 2e6, 100, 111, True], [100, 200, 3e6, 0, 1, 84800, 84800, 3e6, 100, 105, False]])

    def test_never_one_on_another_and_nothing_lost(self):
        """Deux cents ordres au hasard sur un petit écran : aucune bulle n'en touche une autre, et la somme est la même qu'au départ."""
        out = run_js("""
            let s = 7; const r = () => (s = (s * 16807) % 2147483647) / 2147483647, pts = [];
            for (let i = 0; i < 200; i++) pts.push({x: r() * 600, y: r() * 300, buy: r() * 3e6, sell: r() * 3e6, n: 1, lo: 1, hi: 1, top: 1, t: 0, t1: 0});
            const sum = L => L.reduce((a, b) => a + b.buy + b.sell, 0), out = Carnet.spread(pts, 1e6);
            return {a: sum(pts), b: sum(out), n: out.reduce((a, b) => a + b.n, 0), pts: out.map(b => [b.x, b.y, b.r])};""")
        self.assertAlmostEqual(out["a"], out["b"], delta=1)
        self.assertEqual(out["n"], 200)
        P = out["pts"]
        self.assertGreater(len(P), 20)
        for i, a in enumerate(P):
            for b in P[:i]:
                self.assertGreaterEqual(math.hypot(a[0] - b[0], a[1] - b[1]), a[2] + b[2])

    def test_bubble_size_grows_with_the_amount_and_stays_bounded(self):
        rs = run_js("return [0.5e6, 1e6, 2e6, 4e6, 8e6, 1e9].map(u => Carnet.bubbleR(u, 1e6));")
        self.assertEqual(rs[0], rs[1])                                         # jamais plus petit que le minimum
        self.assertTrue(all(a < b for a, b in zip(rs[1:5], rs[2:5])))
        self.assertEqual(rs[-1], 12)                                           # plafond : une bulle ne mange pas le graphique
        self.assertEqual(run_js("return Carnet.LABELS;"), {"top": 3, "all": 1e9, "none": 0})

    def test_under_layer_only_redraws_when_bubbles_change(self):
        out = run_js("""
            const u = new FlowUnder(); let n = 0;
            u.attached({chart: {}, series: {}, requestUpdate: () => { n += 1; }});
            const b = [{time: 1, price: 100, r: 4, dx: 3, c: [0, 0, 0], c2: [1, 1, 1], mix: 0.2, fa: 0.6, sa: 1, lw: 1.5}];
            u.set(b); u.set(b.map(x => ({...x}))); u.set([]);
            return {n, zOrder: u.paneViews()[0].zOrder(), items: u.items.length};""")
        self.assertEqual(out, {"n": 2, "zOrder": "bottom", "items": 0})       # dessinee SOUS les bougies


if __name__ == "__main__":
    unittest.main()
