"""Le bot Telegram répond à trois commandes, lues sur le terminal : /etat (le terminal en bref), /idees (idées en cours) et /aide.

Seul le chat id enregistré dans les Réglages reçoit une réponse avec des données ; un autre compte reçoit une fois par jour son propre chat id
(pratique si celui des Réglages est faux) et rien d'autre. (V72 : la discussion libre avec Claude est retirée ; le bot n'a besoin d'aucune clé.)"""
from __future__ import annotations
import json
import threading
import time
from pathlib import Path

from data.files import write_text
from engine.signals import split_message

HELP = ("Je suis relié à ton terminal : c'est ici que tu reçois les idées de trade et leur suivi (objectifs, stop, fin prévue).\n\n"
        "Commandes : /etat (le terminal en bref), /idees (idées en cours), /aide.")
OTHER = "Message bien reçu, le bot fonctionne. Commandes : /etat (le terminal en bref), /idees (idées en cours), /aide."
STRANGER = ("Ce bot est privé : il ne répond qu'au chat id enregistré dans le terminal.\n"
            "Ton chat id est : {chat}\nSi ce bot est le tien, copie ce nombre dans le terminal : Réglages → Telegram → chat id, puis Enregistrer.")


class TelegramBot:
    """Lit les messages envoyés au bot (attente longue getUpdates) et répond aux commandes."""

    def __init__(self, cfg, data_dir, commands=None, make_notifier=None):
        from alerts.notifier import TelegramNotifier
        self.cfg = cfg
        mk = make_notifier or (lambda timeout: TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base, timeout=timeout))
        self.poll_api, self.send_api = mk(40), mk(20)
        self.offset_path = Path(data_dir) / "telegram_offset.json"
        self.stop = threading.Event()
        self.thread = None
        self.last_error = None
        self.last_poll = None                    # dernière lecture réussie des messages (diagnostic)
        self.ignored = 0
        self.commands = dict(commands or {})     # nom -> fonction qui renvoie le texte
        self.seen = {}                           # conversations vues : chat id -> nom (pour « Trouver mon chat id » pendant l'écoute)
        self._told = {}                          # chat id inconnu -> heure du dernier message « ce bot est privé »

    def _offset(self):
        try:
            return int(json.loads(self.offset_path.read_text())["offset"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_offset(self, off: int) -> None:
        try:
            write_text(self.offset_path, json.dumps({"offset": off}))
        except OSError:
            pass

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, daemon=True, name="telegram-bot")
            self.thread.start()

    def close(self) -> None:
        self.stop.set()

    def _say(self, chat: str, text: str) -> None:
        for part in split_message(text):
            try:
                self.send_api._call("sendMessage", {"chat_id": chat, "text": part, "disable_web_page_preview": True})
            except Exception as e:
                self.last_error = f"envoi : {type(e).__name__}"

    def handle(self, msg: dict) -> str | None:
        """Traite un message ; renvoie la réponse envoyée (pour les tests)."""
        c = msg.get("chat") or {}
        chat = str(c.get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat:
            self.seen[chat] = c.get("username") or c.get("title") or c.get("first_name") or self.seen.get(chat, "")
        if chat != str(self.cfg.telegram_chat_id):
            self.ignored += 1
            if chat and time.time() - self._told.get(chat, 0) > 86400:                # une fois par jour ; aucune donnée du terminal
                self._told[chat] = time.time()
                self._say(chat, STRANGER.format(chat=chat))
            return None
        if not text:
            return None
        cmd = text.lower().split("@")[0].lstrip("/").replace("é", "e")
        if cmd in ("start", "aide", "help"):
            out = HELP
        elif cmd in self.commands:
            try:
                out = self.commands[cmd]()
            except Exception as e:
                out = f"Commande indisponible pour l'instant ({type(e).__name__})."
        else:
            out = OTHER
        self._say(chat, out)
        return out

    def run(self) -> None:
        off = self._offset()
        fresh = off is None
        while not self.stop.is_set():
            try:
                payload = {"timeout": 25, "allowed_updates": ["message"]}
                if off is not None:
                    payload["offset"] = off
                res = self.poll_api._call("getUpdates", payload)
                self.last_error, self.last_poll = None, time.time()
                if self.stop.is_set():                                         # remplacé par un nouvel écouteur : c'est lui qui traitera ces messages
                    return
                for u in res.get("result", []):
                    off = u["update_id"] + 1
                    self._save_offset(off)
                    m = u.get("message") or {}
                    if fresh and time.time() - m.get("date", 0) > 300:          # premier lancement : on ne répond pas aux vieux messages
                        continue
                    threading.Thread(target=self.handle, args=(m,), daemon=True).start()
                fresh = False
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {str(e)[:120]}"
                self.stop.wait(15)
