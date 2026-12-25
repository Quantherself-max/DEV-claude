"""V25.3 : l'écran dit de chaque idée si elle est partie sur Telegram (et quand, à ses niveaux figés) ou la raison exacte qui la retient ; le serveur ajoute
cet état sans toucher à ce que le service garde. V72 : les idées viennent du radar ; les règles d'envoi sont testées dans test_v72_bureau.py."""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path

from alerts.trades import TradeDesk
from config import Config
from tests.anciennes import Phone
from tests.idees_v72 import M5, T0, path, swing_idea

TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}   # Python 3.9 (Mac) : option absente


class ServerStateTests(unittest.TestCase):
    def test_states_are_added_without_touching_what_the_service_keeps(self):
        from data.simulated import SimulatedSource
        from server import App
        from tests.test_data_server import NOW
        with tempfile.TemporaryDirectory(**TMP_KW) as tmp:
            cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=tmp, port=0)
            app = App(cfg, env_path=Path(tmp) / ".env", make_source=lambda c: SimulatedSource(now_ms=NOW), make_hub=lambda c, s: None)
            cs = path([(100.2, 30)])
            app.desk = TradeDesk(Config(source="binance", data_dir=tmp + "/x"), Phone(), candles=lambda sym, since: (cs, M5))
            sent, late, wait, new = (swing_idea(t=T0 + k * 4 * 3_600_000) for k in range(4))
            tr, = app.desk.offer([sent], cs[-1][0] + M5)
            app.desk.seen[late["id"]] = {"s": "manquee", "t": T0, "why": "tp1", "at": T0 + 5 * M5}
            app.desk.waiting = {"id": wait["id"], "code": "telegram", "why": "Telegram n'a pas pris le message"}
            kept = {"ready": True, "symbol": "BTCUSDT", "ideas": [new, wait, late, sent]}
            app.service.signals = lambda sym: kept
            out = app.signals_with_state("BTCUSDT")
            json.dumps(out)
            S = [x["send"] for x in out["ideas"]]
            self.assertEqual([s["state"] for s in S], ["next", "wait", "missed", "sent"])
            self.assertEqual((S[3]["created"], S[3]["entry"], S[3]["status"]), (tr["created"], tr["entry"], "active"))
            self.assertEqual((S[2]["code"], S[2]["at"], S[2]["text"]), ("tp1", T0 + 5 * M5, "l'objectif 1 avait déjà été touché"))
            self.assertEqual(S[1]["text"], "Telegram n'a pas pris le message")
            self.assertTrue(all("send" not in x for x in kept["ideas"]))                                    # ce que le service garde n'est pas modifié


if __name__ == "__main__":
    unittest.main()
