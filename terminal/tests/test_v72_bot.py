"""V72 : « Discussion avec Claude » et « Avis sur X » sont retirés du terminal ; le bot Telegram garde ses commandes (/etat, /idees, /aide)."""
from __future__ import annotations
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from alerts.bot import HELP, TelegramBot
from config import Config, load_config
from engine import explain as ex

ROOT = Path(__file__).resolve().parent.parent
ME = {"id": 42, "first_name": "Moi"}


class Tg:
    """Faux Telegram : garde les envois ; getUpdates rend les paquets de messages préparés, puis arrête l'écoute."""

    def __init__(self, batches=(), bot=None):
        self.sent, self.batches, self.asked, self.bot = [], list(batches), [], bot

    def _call(self, method, payload=None):
        if method != "getUpdates":
            self.sent.append((method, payload))
            return {"ok": True}
        self.asked.append(payload.get("offset"))
        b = self.batches.pop(0) if self.batches else None
        if b is None:
            self.bot.stop.set()
            return {"ok": True, "result": []}
        if isinstance(b, Exception):
            raise b
        return {"ok": True, "result": b}


def msg(uid, text, chat=None, age=0):
    return {"update_id": uid, "message": {"chat": chat or ME, "text": text, "date": time.time() - age}}


class BotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def make(self, batches=(), commands=None):
        tg = Tg(batches)
        cfg = Config(telegram_token="1:abc", telegram_chat_id="42")
        b = TelegramBot(cfg, self.dir, commands=commands or {"etat": lambda: "ÉTAT", "idees": lambda: "IDÉES"}, make_notifier=lambda timeout: tg)
        tg.bot = b
        return b, tg

    def test_commands(self):
        b, tg = self.make()
        for text, want in (("/etat", "ÉTAT"), ("/etat@mon_bot", "ÉTAT"), ("état", "ÉTAT"), ("/idées", "IDÉES"), ("/start", HELP), ("aide", HELP)):
            self.assertEqual(b.handle({"chat": ME, "text": text}), want, text)
        self.assertEqual([p["chat_id"] for _, p in tg.sent], ["42"] * 6)
        self.assertIsNone(b.handle({"chat": ME, "photo": []}))                                   # une photo, un vocal : rien à répondre

    def test_no_word_about_a_paid_key(self):
        b, _ = self.make()
        out = b.handle({"chat": ME, "text": "pourquoi le BTC baisse ?"})
        self.assertIn("/idees", out)
        for w in ("Claude", "clé"):
            self.assertNotIn(w, out + HELP)

    def test_a_broken_command_says_so(self):
        def boom():
            raise KeyError("x")
        b, tg = self.make(commands={"etat": boom})
        self.assertIn("indisponible", b.handle({"chat": ME, "text": "/etat"}))
        self.assertEqual(len(tg.sent), 1)

    def test_a_long_answer_is_cut_without_losing_anything(self):
        text = "\n".join(f"ligne {i}" for i in range(1500))
        b, tg = self.make(commands={"etat": lambda: text})
        b.handle({"chat": ME, "text": "/etat"})
        parts = [p["text"] for _, p in tg.sent]
        self.assertTrue(len(parts) > 1 and all(len(p) <= 4096 for p in parts))
        self.assertTrue(all(f"ligne {i}" in "\n".join(parts) for i in range(1500)))

    def test_only_the_owner_gets_data(self):
        b, tg = self.make()
        self.assertIsNone(b.handle({"chat": {"id": 7, "first_name": "Autre"}, "text": "/etat"}))
        self.assertIsNone(b.handle({"chat": {"id": 7}, "text": "/idees"}))
        self.assertEqual(len(tg.sent), 1)                                                        # son propre chat id, une fois par jour
        self.assertIn("Ton chat id est : 7", tg.sent[0][1]["text"])
        self.assertNotIn("ÉTAT", tg.sent[0][1]["text"])
        self.assertEqual((b.ignored, b.seen["7"]), (2, "Autre"))                                 # « Trouver mon chat id »

    def run_bot(self, b):
        b.run()
        for t in threading.enumerate():
            if t is not threading.current_thread() and t.daemon and t.name.startswith("Thread-"):
                t.join(2)

    def test_reading_goes_on_where_it_stopped(self):
        b, tg = self.make([[msg(10, "/etat", age=4000), msg(11, "/etat")], OSError("coupure"), [msg(12, "/idees")]])
        b.stop.wait = lambda s: None                                                             # pas d'attente de 15 s après la coupure
        self.run_bot(b)
        self.assertEqual(sorted(p["text"] for _, p in tg.sent), ["IDÉES", "ÉTAT"])               # premier lancement : le vieux message n'a pas de réponse
        self.assertEqual(tg.asked, [None, 12, 12, 13])
        self.assertEqual(json.loads((self.dir / "telegram_offset.json").read_text())["offset"], 13)
        self.assertIsNone(b.last_error)
        b2, tg2 = self.make([[msg(13, "/etat", age=4000)]])                                      # terminal rouvert plus tard : la demande en attente est servie
        self.run_bot(b2)
        self.assertEqual((tg2.asked[0], [p["text"] for _, p in tg2.sent]), (13, ["ÉTAT"]))


class ParisTest(unittest.TestCase):
    def test_summer_and_winter_time(self):
        jan, jul = 1_767_268_800_000, 1_782_907_200_000                                          # 01/01/2026 et 01/07/2026, 12 h UTC
        self.assertEqual((ex.paris_offset_h(jan), ex.paris_offset_h(jul)), (1, 2))
        self.assertEqual((ex.paris(jan), ex.paris(jul, False)), ("01/01 13h00", "14h00"))
        change = 1_774_746_000_000                                                               # 29/03/2026, 1 h UTC : passage à l'heure d'été
        self.assertEqual((ex.paris_offset_h(change - 1), ex.paris_offset_h(change)), (1, 2))


class RemovedTest(unittest.TestCase):
    def test_nothing_is_left_of_the_chat_and_of_x(self):
        for f in ("alerts/assistant.py", "alerts/terminaltools.py", "data/social.py", "engine/stance.py"):
            self.assertFalse((ROOT / f).exists(), f)
        text = "\n".join(p.read_text(encoding="utf-8") for d in ("alerts", "data", "engine", "ingest", "quant", "web") for p in (ROOT / d).rglob("*")
                         if p.suffix in (".py", ".js", ".html") and "vendor" not in p.parts and "__pycache__" not in p.parts)
        text += "\n".join((ROOT / f).read_text(encoding="utf-8") for f in ("server.py", "service.py", "config.py", "run.py", "config.example.env"))
        for w in ("api.anthropic", "anthropic-version", "ANTHROPIC",                              # V74 : le nom seul reste permis, le tri de l'actualité le connaît
                  "influenc", "TERMINAL_X_", "/api/chat", "Demander à Claude", "Avis sur X", "Discussion Claude"):
            self.assertNotIn(w, text, w)

    def test_an_old_settings_file_is_still_read(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            p.write_text("TERMINAL_SOURCE=binance\nTERMINAL_X_ON=1\nTERMINAL_X_ACCOUNTS=a,b\nTERMINAL_CHAT_MODEL=x\nTERMINAL_CHAT_BUDGET=20\nTERMINAL_CHAT_TELEGRAM=0\n", encoding="utf-8")
            c = load_config(p)
        self.assertEqual((c.source, c.bot_on), ("binance", False))                               # « ne pas répondre au bot » choisi avant la V72 : gardé
        self.assertTrue(Config().bot_on)


if __name__ == "__main__":
    unittest.main()
