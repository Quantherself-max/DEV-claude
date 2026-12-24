"""V54.2 : un fichier de la page qui n'arrive pas ou qui plante au chargement (onglet Quant noir, « QUANTV is not defined ») est redemandé
une fois ; s'il manque toujours, l'onglet le dit, et l'encadré rouge donne la cause exacte (fichier, ligne) grâce à un capteur posé avant
tous les fichiers de la page."""
from __future__ import annotations
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
read = lambda n: (WEB / n).read_text(encoding="utf-8")


class LoadGuardTest(unittest.TestCase):
    def test_early_capture_before_every_script(self):
        html = read("index.html")
        i, j = html.index("window.__early = [];"), html.index('<script src="vendor/lightweight-charts.standalone.production.js"></script>')
        self.assertLess(i, j)                                                      # avant tous les fichiers de la page
        self.assertIn("t.tagName === 'SCRIPT'", html)                               # fichier non reçu
        self.assertIn("e.lineno", html)                                             # erreur avec sa ligne

    def test_reload_and_guards(self):
        app = read("app.js")
        for s in ("function hasMod(name)", "function modMissing(tab, file)", "async function loadMissing()", "await loadMissing();",
                  "if (m) m.init(window.LT, el); else el.innerHTML = modMissing(PAGES[k], file);",                                              # V69 : une seule ligne pour toutes les pages
                  "if (hasMod('GEXV')) GEXV.init(window.LT, gg); else gg.innerHTML = modMissing('Gamma', 'gex.js');",
                  "if (hasMod('Rail')) Rail.init(window.LT, $('#railBox')); else $('#railBox').innerHTML = modMissing('du panneau', 'rail.js');",
                  "(window.__early || []).forEach(", "Ctrl + F5", "Cmd + Maj + R"):
            self.assertIn(s, app, s)
        mods = {"QUANTV": "qtab.js", "GEXV": "gex.js", "Rail": "rail.js", "Opt": "options.js", "Macro": "macro.js", "Ideas": "ideas.js", "Backtest": "backtest.js"}
        for name, f in mods.items():
            self.assertIn(f"['{name}', '{f}']", app, name)                                                                                      # fichier redemandé s'il n'est pas arrivé
            self.assertRegex(read(f), rf"(?m)^var {name} = \(\(\) => \{{")                                                                        # rechargeable : une seconde exécution reste possible
            for line in app.splitlines():                                                                                                       # plus aucun appel non protégé
                if re.search(rf"(?<![\w'.]){name}\.\w", line.split("//")[0]) and f"hasMod('{name}')" not in line:
                    self.fail("appel non protégé : " + line.strip()[:120])
        self.assertIn("win = WIN[localStorage.getItem(KEY)] ? localStorage.getItem(KEY) : 'd';", read("qtab.js"))                               # réglage gardé lu sans risque

    @unittest.skipUnless(shutil.which("node"), "node absent")
    def test_syntax(self):
        for f in ("app.js", "qtab.js", "gex.js"):
            self.assertEqual(subprocess.run(["node", "--check", str(WEB / f)]).returncode, 0, f)


if __name__ == "__main__":
    unittest.main()
