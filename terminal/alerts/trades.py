"""Bureau des idées de trade : ce qui part sur Telegram, quand, et ce qui est arrivé ensuite (journal).

V72 : les idées viennent du radar (ingest/radar.py), qui applique la règle mesurée (engine/swing.py) à chaque clôture de 4 heures, y compris à
celles passées pendant que le terminal était éteint. Une idée se tient de 3 jours à 2 semaines : elle garde sa valeur plusieurs jours après sa
naissance. Au démarrage, puis à chaque passage, le bureau regarde chaque idée pas encore traitée :
  - le prix est resté près de l'entrée (engine/swing.late) : elle part au prix du moment, avec son stop et ses objectifs d'origine ;
  - le prix est déjà parti dans le bon sens : elle part en ORDRE EN ATTENTE au prix d'origine, valable 7 jours après sa naissance. Il se pose une
    fois sur la bourse et marche même terminal éteint ;
  - le stop ou l'objectif 1 est déjà touché, le prix est presque au stop, ou plus de 3 jours ont passé : trop tard, une ligne dans un récapitulatif.
Aucune idée ne part deux fois, aucune ne se perd : l'état de chacune est gardé (idees.json) et une idée n'est notée qu'une fois reçue sur Telegram.
Quand Telegram ne répond pas, les messages attendent (outbox.json, avec leur image) et repartent dans l'ordre.

Suivi, sur les bougies de 5 minutes, avec la règle mesurée : moitié à l'objectif 1 puis stop à l'entrée, reste à l'objectif 2, sinon sortie au prix
du marché 14 jours après la naissance. Dans une même bougie, le pire compte d'abord. Ce qui s'est passé terminal éteint est retrouvé et daté.
Sens de tes trades (réglage « signal_direction ») : une idée dans l'autre sens part comme une alerte de prudence, suivie mais jamais comptée.

Idées des versions d'avant (journal) : elles gardent leur règle. « flux » et « divergence » (V31 à V71) : un seul objectif, stop, ou sortie au prix
du marché à la fin de la durée mesurée (V68, engine/vwapstrat.simulate_v). Plus anciennes : deux objectifs, suivi arrêté après 7 jours. Celles d'avant
la V24 sont complétées en rejouant leurs règles sur les bougies de 5 minutes encore disponibles, sans jamais changer leur résultat."""
from __future__ import annotations
import json
import re
import shutil
import threading
import time
from pathlib import Path

from alerts.notifier import explain
from data.files import write_text
from engine import flowstrat
from engine import signals as sg
from engine import swing as sw
from engine.explain import paris

SIDE_WORD = {"long": "achat", "short": "vente"}
OPEN = ("pending", "active", "tp1")
DECIDED = ("stop", "tp", "timeout", "tp1_be", "tp2", "switch")      # resultats comptes (switch, V25.1 : fermee au prix du moment, sur conseil)
UNCOUNTED = ("expired_active", "late", "nodata")                     # position suivie sans resultat compte
MAX_HOLD_H = 7 * 24          # anciennes idees (deux objectifs) seulement ; les autres suivent la duree mesuree (plan_end)
SOLO = ("flux", "divergence")             # V68 : un seul objectif, regle mesuree
RECORD_V = 3                              # V68 : version des fiches suivies avec une regle mesuree
M5 = 300_000
H1 = 3_600_000
DAY = 86_400_000
RETRY_S = (15, 30, 60, 120, 300, 600)     # V68 : pauses entre deux essais quand Telegram ne repond pas
OUT_MAX, OUT_KEEP_MS = 50, 7 * DAY        # messages gardes en attente, au plus
LATE_MSG_MS = 2 * 60_000                  # au-dela, un message parti en retard le dit
STALE_MS = 15 * 60_000                    # derniere bougie plus vieille (au-dela de sa propre duree) : la bourse ne repond pas, rien ne part sur ces prix-la
TELL_MS = 30 * DAY                        # V72 : une idee manquee plus vieille n'est meme plus signalee
PACE_DAYS = 30                            # V72 : le rythme se compte sur 30 jours glissants, comme dans la regle (engine/swing.MONTH_MAX)
PNG_KEEP = 60                             # V72 : images gardees sur le disque (une centaine de Ko chacune)
FACT_KEYS = ("best", "worst", "near", "tp1At", "endAt", "exitPx")
REPLAY_KEEP_MS = 70 * DAY                 # bougies 5 min gardees par le terminal (data/store.py M5_FINE_DAYS)
RESULT_WORD = {"stop": "stop touché", "tp1_be": "objectif 1 atteint puis sortie à l'équilibre", "tp2": "objectif 2 atteint", "missed": "objectif atteint sans exécution",
               "expired": "expirée sans exécution", "expired_active": "suivi arrêté après 7 jours", "tp": "objectif atteint",
               "timeout": "fermée à la fin de la durée prévue", "late": "envoyée trop tard, non comptée", "nodata": "fin non suivie, non comptée",
               "switch": "fermée pour changer de sens",          # (V25.1, quelques heures : resultats encore lus)
               "switch_cancel": "annulée pour changer de sens", None: "en cours"}
MISSED = {"stop": "le stop avait déjà été touché", "tp1": "l'objectif 1 avait déjà été touché", "contre": "le prix était presque au stop",
          "vieux": f"elle avait plus de {sw.LATE_H // 24} jours", "ignoree": "elle était dans l'autre sens que tes trades", "ancienne": "elle avait plus de 30 jours"}


def is_alert(t: dict) -> bool:
    return t.get("mode") == "alerte"


def swing(t: dict) -> bool:
    """V72 : idée tenue de 3 jours à 2 semaines (moitié à l'objectif 1, reste à l'objectif 2, 14 jours au plus)."""
    return t.get("kind") == "swing"


# --- idees a un seul objectif (V68) : la regle mesuree ---
def solo(t: dict) -> bool:
    return t.get("kind") in SOLO


def tf_of(t: dict) -> str:
    """Unite de temps du signal (les fiches d'avant V68 ne l'ont pas : elle se lit dans la duree de validite, 24, 4 ou 1 heure)."""
    if t.get("tf") in flowstrat.HOLD:
        return t["tf"]
    vh = t.get("validHours") or (round((t["validUntil"] - t["created"]) / H1) if t.get("validUntil") else 24)
    return {1: "1h", 4: "4h"}.get(vh, "1d")


def signal_t(t: dict) -> int:
    """Cloture de la bougie du signal (ms) : la mesure entre a l'ouverture qui suit."""
    step = flowstrat.TF_H[tf_of(t)] * H1
    return int(t.get("signalT") or t["created"] // step * step)


def plan_end(t: dict):
    """Fin prevue du trade (ms) : celle de l'idee (V72), ou cloture du signal + duree maximale mesuree. None pour les anciennes idees a deux
    objectifs (suivies 7 jours apres l'entree)."""
    if swing(t):
        return int(t["until"])
    if not solo(t):
        return None
    return int(t.get("until") or signal_t(t) + flowstrat.HOLD[tf_of(t)] * H1)


def goal(t: dict) -> str:
    return "objectif" if solo(t) else "objectif 1"


def r_exit(t: dict):
    """Resultat en multiples du risque d'une position entiere fermee au prix exitPx."""
    rk = abs(t["entry"] - t["stop"])
    if t.get("exitPx") is None or not rk:
        return None
    return (t["exitPx"] - t["entry"]) * (1 if t["side"] == "long" else -1) / rk


def touched(t: dict, candles, a: int, b=None):
    """Premier niveau touche (« stop » compte avant « objectif ») par les bougies [(t, haut, bas, cloture)] qui commencent a partir de a (et
    finissent au plus tard a b), avec l'heure de la bougie ; None si aucun."""
    up = t["side"] == "long"
    for k, h, l, _c in candles or []:
        if k < a:
            continue
        if b is not None and k + M5 > b:
            break
        if (l <= t["stop"]) if up else (h >= t["stop"]):
            return "stop", k
        if (h >= t["tp1"]) if up else (l <= t["tp1"]):
            return "objectif", k
    return None


def r_of(t: dict):
    """Resultat en multiples du risque (idee executee et terminee), None sinon."""
    res = t.get("result")
    if res == "stop":
        return -1.0
    if res == "tp":
        return float(t["rr1"])                                        # toute la position sort a l'objectif (V68)
    if res == "timeout":
        x = r_exit(t)                                                 # fermee au prix du marche a la fin de la duree prevue (V68)
        return 0.5 * t["rr1"] + 0.5 * x if x is not None and swing(t) and t.get("tp1At") else x      # V72 : la moitie etait deja sortie a l'objectif 1
    if res == "tp1_be":
        return 0.5 * t["rr1"]
    if res == "tp2":
        return 0.5 * t["rr1"] + 0.5 * (t["rr2"] or t["rr1"])
    if res == "switch":
        return float(t.get("rSwitch") or 0.0)                         # fermee au prix du moment sur conseil (V25.1)
    if res == "expired_active" or (res is None and t.get("status") == "tp1"):
        return None
    return 0.0 if res in ("expired", "missed", "switch_cancel") else None


def alert_verdict(t: dict):
    """Une alerte (configuration dans l'autre sens que tes trades) avait-elle raison ? True / False / None (pas tranche)."""
    if t.get("status") == "tp1" or t.get("result") in ("tp", "tp1_be", "tp2", "missed"):
        return True
    if t.get("result") == "stop":
        return False
    return None


class TradeDesk:
    def __init__(self, cfg, notifier, now=time.time, log=None, candles=None, compose=None):
        """candles : f(paire, depuis_ms) -> (bougies [(t, haut, bas, clôture)], durée d'une bougie en ms), celle en cours comprise ;
        compose : f(fiche, maintenant) -> (image PNG ou None, légende, texte complet) : le message d'une idée (alerts/ideacard.py)."""
        self.cfg, self.notifier, self.now, self.log = cfg, notifier, now, log
        self.candles, self.compose = candles, compose
        self._lock = threading.Lock()
        self._tg_lock = threading.RLock()        # V68 : un seul envoi a la fois (l'ordre des messages est garde)
        self.dir = Path(cfg.data_dir) / ("simulated" if cfg.source == "simulated" else "")
        self.file, self.out_file = self.dir / "trades.json", self.dir / "outbox.json"
        self.seen_file, self.png_dir = self.dir / "idees.json", self.dir / "idees"
        self.trades: list[dict] = []
        self.seen: dict = {}                     # V72 : idée du radar -> {"s": envoyee, manquee, prudence, ignoree ou ancienne, "t", "why"} : jamais traitée deux fois
        self.waiting: dict = {}                  # ce qui retient une idée en ce moment (affichage)
        self._quiet = False                      # rejeu du passe (journal d'avant V24) : aucun message
        self._told = None                        # V72 : étapes d'une idée retrouvées pendant un passage : un seul message pour toutes
        self._last_px: dict = {}                 # derniere cloture 5 min vue par track(), par symbole
        self.outbox: list[dict] = []             # V68 : messages que Telegram n'a pas encore pris, du plus ancien au plus recent
        self._down = None                        # V68 : Telegram ne repond pas : {"tries", "next" (ms), "why"}
        self._load()

    # --- persistance ---
    def _load(self):
        def read(path, empty):
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                return d if isinstance(d, type(empty)) else empty
            except (OSError, ValueError):
                return empty
        self.trades = read(self.file, [])
        self.outbox = [m for m in read(self.out_file, []) if m.get("parts")]
        self.seen = {k: v for k, v in (read(self.seen_file, {}).get("seen") or {}).items() if isinstance(v, dict)}
        for t in self.trades:                                         # fichier d'état perdu : le journal suffit à ne rien renvoyer
            if swing(t):
                self.seen.setdefault(t["id"], {"s": "prudence" if is_alert(t) else "envoyee", "t": t["created"]})
        keep = self.dir / "trades.avant-v68.json"
        if any(solo(t) and self.outdated(t) for t in self.trades) and not keep.exists():
            try:                                                      # V68 : le suivi de ces idees va etre refait : une copie du journal d'avant est gardee
                shutil.copy2(self.file, keep)
            except OSError:
                pass

    @staticmethod
    def outdated(tr) -> bool:
        """Fiche ecrite par une version d'avant, a completer sur les bougies 5 min (V24), ou a refaire avec la regle mesuree (V68)."""
        return not swing(tr) and tr.get("v", 1) < (RECORD_V if solo(tr) else 2)

    def _write(self, path, data) -> None:
        with self._lock:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                write_text(path, json.dumps(data, ensure_ascii=False))
            except OSError:
                pass

    def _save(self):
        self._write(self.file, self.trades[-300:])

    def _save_out(self):
        self._write(self.out_file, self.outbox)

    def _mark(self, x, state, now_ms, **more):
        """L'idée x est traitée : elle ne sera plus jamais proposée."""
        self.seen[x["id"]] = {"s": state, "t": now_ms, **more}
        if len(self.seen) > 400:
            self.seen = dict(sorted(self.seen.items(), key=lambda kv: kv[1].get("t") or 0)[-300:])
        self._write(self.seen_file, {"v": 1, "seen": self.seen})

    # --- envoi (V68 : rien ne se perd quand Telegram ne repond pas) ---
    def _note(self, trade, kind, text, ok, detail):
        if self.log:
            self.log({"t": self.now(), "symbol": trade["symbol"], "kind": kind, "mid": trade.get("entry"), "text": text, "sent": ok, "detail": detail})

    def _photo(self, name, png, caption, text) -> dict:
        """V72 : message en image. L'image est gardée sur le disque : elle peut attendre que Telegram réponde, et la page Idées la montre."""
        try:
            self.png_dir.mkdir(parents=True, exist_ok=True)
            (self.png_dir / f"{name}.png").write_bytes(png)
            for p in sorted(self.png_dir.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-PNG_KEEP]:
                p.unlink()
        except OSError:
            pass
        return {"photo": name, "caption": caption, "text": text}

    def png(self, name):
        """Image envoyée pour une idée (octets), ou None."""
        if not re.fullmatch(r"[A-Z0-9]{3,20}-\d{10,16}", str(name)):
            return None
        try:
            return (self.png_dir / f"{name}.png").read_bytes()
        except OSError:
            return None

    def _one(self, part, png=None):
        """Envoie un morceau : du texte, ou une image avec sa légende. Image perdue, ou refusée par Telegram : le texte complet part à sa place."""
        if isinstance(part, str):
            return self.notifier.send(part)
        png = png or self.png(part["photo"])
        if png and hasattr(self.notifier, "send_photo"):
            ok, detail = self.notifier.send_photo(png, part["caption"])
            if ok or not re.match(r"HTTP 4(00|13)", str(detail)) or "chat" in str(detail).lower():      # réseau coupé, mauvais réglage : l'image repartira telle quelle
                return ok, detail
        for x in sg.split_message(part["text"]):
            ok, detail = self.notifier.send(x)
            if not ok:
                return ok, detail
        return True, "envoye"

    def _push(self, parts, now_ms, png=None):
        """Envoie des morceaux de message dans l'ordre. Au premier echec : arret, et heure du prochain essai (pauses de plus en plus longues, ou
        celle que Telegram demande). Renvoie (detail, morceaux qui restent a envoyer)."""
        for k, part in enumerate(parts):
            ok, detail = self._one(part, png)
            if not ok:
                n = (self._down or {}).get("tries", 0) + 1
                ask = re.search(r"retry after (\d+)", str(detail), re.I)
                wait = max(RETRY_S[min(n, len(RETRY_S)) - 1], int(ask.group(1)) + 1 if ask else 0)
                self._down = {"tries": n, "next": now_ms + wait * 1000, "why": str(detail)}
                return str(detail), parts[k:]
        self._down = None
        return "envoye", []

    def _paused(self, now_ms) -> bool:
        return bool(self._down and now_ms < self._down["next"])

    def _down_text(self) -> str:
        if not self._down:
            return "des messages plus anciens attendent encore de partir sur Telegram : elle part juste après"
        why = explain(self._down["why"]).rstrip(". ")
        return f"Telegram n'a pas pris le message ({why}) : nouvel essai vers {paris(self._down['next'], with_day=False)}, au prix de ce moment-là"

    def _send(self, trade, text, kind, now_ms=None):
        """Message de suivi, recapitulatif ou alerte : part maintenant, ou attend dans outbox.json (dans l'ordre) si Telegram ne repond pas."""
        if self._quiet:
            return True
        now_ms = int(self.now() * 1000) if now_ms is None else now_ms
        with self._tg_lock:
            parts = sg.split_message(text)                           # un long message part en plusieurs, sans rien perdre
            if self.outbox or self._paused(now_ms):
                detail, rest = "en attente : Telegram ne répond pas", parts
            else:
                detail, rest = self._push(parts, now_ms)
            if rest:
                self._queue(trade, kind, rest, now_ms, len(rest) < len(parts))
        self._note(trade, kind, text, not rest, detail)
        return not rest

    def _queue(self, trade, kind, parts, now_ms, begun):
        """begun : le debut du message est deja parti (la suite ne porte pas la mention du retard)."""
        self.outbox.append({"t": now_ms, "id": trade.get("id"), "symbol": trade["symbol"], "kind": kind, "parts": list(parts), "begun": bool(begun)})
        del self.outbox[:-OUT_MAX]
        self._save_out()

    def flush(self, now_ms: int) -> int:
        """V68 : renvoie les messages en attente, du plus ancien au plus recent, jusqu'au premier echec. Ce qui est parti ne repart jamais ; un
        message en retard le dit. Renvoie le nombre de messages partis."""
        done = 0
        with self._tg_lock:
            while self.outbox and not self._paused(now_ms):
                m = self.outbox[0]
                if now_ms - m["t"] > OUT_KEEP_MS or m.get("bad", 0) >= 5:       # trop vieux, ou refuse cinq fois pour son contenu : il ne bloque pas les autres
                    self.outbox.pop(0)
                    self._save_out()
                    continue
                parts = list(m["parts"])
                if not m.get("begun") and now_ms - m["t"] >= LATE_MSG_MS:
                    from alerts.journal import dur
                    late = f"⏰ Message en retard de {dur(now_ms - m['t'])} (Telegram ne répondait pas)\n"
                    parts[0] = late + parts[0] if isinstance(parts[0], str) else {**parts[0], "caption": sg.clip(late + parts[0]["caption"]), "text": late + parts[0]["text"]}
                detail, rest = self._push(parts, now_ms)
                if rest:
                    if len(rest) < len(parts):
                        m["parts"], m["begun"] = rest, True
                    if detail.startswith("HTTP 400") and "chat" not in detail.lower():
                        m["bad"] = m.get("bad", 0) + 1
                    self._save_out()
                    break
                self.outbox.pop(0)
                self._save_out()
                done += 1
                for t in self.trades:
                    if t["id"] == m.get("id") and m["kind"] in ("trade", "trade-alerte") and not t.get("sent"):
                        t["sent"] = True
                        self._save()
        return done

    # --- rythme ---
    def pace(self, now_ms):
        """Idées reçues sur les 30 derniers jours, face au maximum de la règle."""
        sent = [t for t in self.trades if swing(t) and not is_alert(t) and t["created"] > now_ms - PACE_DAYS * DAY]
        return {"days": PACE_DAYS, "sent": len(sent), "cap": sw.MONTH_MAX, "last": max((t["created"] for t in sent), default=None)}

    # --- V72 : que faire de chaque idée du radar ---
    def look(self, x, now_ms):
        """L'idée x se prend-elle encore ? {"code", "gap" (chemin déjà fait, en fois le risque), "at" (heure du niveau touché)} (engine/swing.late) et
        "price" ; None si les prix ne sont pas à jour, ou ne remontent pas à sa naissance : rien ne se décide sur des prix douteux."""
        bars, step = self.candles(x["sym"], x["t"]) if self.candles else ([], M5)
        if not bars or now_ms - bars[-1][0] > step + STALE_MS or bars[0][0] > x["t"] + step:
            return None
        code, gap, at = sw.late(x, bars, bars[-1][3], now_ms)
        return {"code": code, "gap": gap, "at": at, "price": bars[-1][3]}

    def offer(self, ideas, now_ms: int, hold: str = "") -> list:
        """Traite chaque idée du radar pas encore traitée, de la plus ancienne à la plus récente. hold : raison de les faire patienter toutes. Renvoie
        les fiches créées."""
        self.waiting, made, gone = {}, [], []
        direction = getattr(self.cfg, "signal_direction", "both")
        for x in sorted(ideas, key=lambda x: x["t"]):
            if x["id"] in self.seen:
                continue
            if now_ms - x["t"] > TELL_MS:
                self._mark(x, "ancienne", now_ms)
                continue
            if hold:
                self.waiting = {"id": x["id"], "code": "sources", "why": hold}
                break
            if self.outbox or self._paused(now_ms):
                self.waiting = {"id": x["id"], "code": "telegram", "why": self._down_text()}
                break
            got = self.look(x, now_ms)
            if got is None:
                self.waiting = {"id": x["id"], "code": "prix", "why": "les derniers prix ne sont pas encore lus : rien ne part sur des prix en retard"}
                continue
            mine = direction in ("both", "long" if x["side"] > 0 else "short")
            if got["code"] in ("ok", "parti"):
                tr = self._create(x, got, now_ms, alert=not mine)
                if tr is None:                                           # V68 : Telegram ne repond pas : rien n'est compte, nouvel essai plus tard
                    self.waiting = {"id": x["id"], "code": "telegram", "why": self._down_text()}
                    break
                made.append(tr)
            elif mine:
                gone.append((x, got))
            else:
                self._mark(x, "ignoree", now_ms, why=got["code"])
        if gone:                                                         # trop tard pour celles-là : un seul récapitulatif (qui attend son tour si Telegram ne répond pas)
            from alerts import ideacard
            self._send({"id": None, "symbol": "*"}, ideacard.recap(gone, now_ms), "trade-manquee", now_ms)
            for x, got in gone:
                self._mark(x, "manquee", now_ms, why=got["code"], at=got["at"])
        return made

    def _record(self, x, got, now_ms, alert=False):
        """Fiche d'une idée du radar : au prix du moment, ou en ordre au prix d'origine quand le prix est déjà parti."""
        order = got["code"] == "parti"
        entry = x["entry"] if order else got["price"]
        rk = abs(entry - x["stop"])
        rec = {"id": x["id"], "key": x["id"], "symbol": x["sym"], "side": "long" if x["side"] > 0 else "short", "kind": "swing", "setup": x["setup"], "tf": "4h",
               "created": now_ms, "signalT": x["t"], "until": x["until"], "validUntil": x["t"] + sw.ORDER_H * H1,
               "entry": entry, "entryType": "limite" if order else "marché", "sigPx": x["entry"], "px0": got["price"], "gap": round(got["gap"], 3),
               "stop": x["stop"], "tp1": x["tp1"], "tp2": x["tp2"], "rr1": abs(x["tp1"] - entry) / rk, "rr2": abs(x["tp2"] - entry) / rk, "atr": x["atr"],
               "score": round(100.0 * x["pts"] / x["max"]), "pts": x["pts"], "max": x["max"], "known": x["known"], "facts": x["facts"],
               "m": {k: round(v, 5) if isinstance(v, float) else v for k, v in x["m"].items()}, "wave": x["wave"], "own": x["own"], "ev": x.get("ev"),
               "status": "pending" if order else "active", "result": None, "checked": now_ms, "filledAt": None if order else now_ms, "closedAt": None,
               "n": self.pace(now_ms)["sent"] + 1, "title": f"{x['sym']} : {SIDE_WORD['long' if x['side'] > 0 else 'short']}, {sw.NAME[x['setup']].lower()}",
               "v": RECORD_V, "seen": True, "lev": getattr(self.cfg, "signal_leverage", None)}
        if alert:
            rec.update(mode="alerte", n=None)
        return rec

    def _create(self, x, got, now_ms, alert=False):
        from alerts import ideacard
        tr, png = self._record(x, got, now_ms, alert), None
        if alert:
            text = ideacard.warning(tr, now_ms, [t for t in self.trades if t["symbol"] == tr["symbol"] and t["side"] != tr["side"] and t["status"] in OPEN and not is_alert(t)])
        else:
            against = [t for t in self.trades if not is_alert(t) and t["side"] != tr["side"] and t["status"] in OPEN]
            try:
                png, caption, text = self.compose(tr, now_ms) if self.compose else (None, "", ideacard.text(tr, {}, now_ms))
            except Exception as e:                                       # image ou contexte en panne : l'idée part quand même, en texte
                png, caption, text = None, "", ideacard.text(tr, {}, now_ms)
                self._note(tr, "erreur", f"image de l'idée : {type(e).__name__} : {str(e)[:160]}", False, "")
            if against:                                                  # une idée d'une version d'avant court encore dans l'autre sens
                note = ideacard.against(against)
                caption, text = sg.clip(note + "\n" + caption), note + "\n\n" + text
        tr["text"] = text
        with self._tg_lock:                                             # V68 : une idee n'est comptee (rythme, journal) qu'une fois recue
            parts = [self._photo(tr["id"], png, caption, text)] if png else sg.split_message(text)
            detail, rest = self._push(parts, now_ms, png)
            if len(rest) == len(parts):
                if self._down["tries"] == 1:
                    self._note(tr, "trade", text, False, detail)
                return None
            if rest:
                self._queue(tr, "trade-alerte" if alert else "trade", rest, now_ms, True)
        tr["sent"] = not rest
        self._note(tr, "trade-alerte" if alert else "trade", text, not rest, detail)
        self.trades.append(tr)
        self._save()
        self._mark(x, "prudence" if alert else "envoyee", now_ms)
        return tr

    def state_of(self, idea_id) -> dict:
        """Ce qu'est devenue une idée du radar : sent (envoyée), alert (alerte de prudence), missed (trop tard), wait (retenue, avec la raison) ou next."""
        t = next((t for t in self.trades if t["id"] == idea_id), None)
        if t is not None:
            return {"state": "alert" if is_alert(t) else "sent", "id": t["id"], "created": t["created"], "status": t["status"], "result": t.get("result"), "entry": t["entry"],
                    "entryType": t["entryType"], "sent": t.get("sent")}
        s = self.seen.get(idea_id)
        if s:
            return {"state": "missed", "code": s.get("why") or s["s"], "at": s.get("at"), "text": MISSED.get(s.get("why") or s["s"], "elle n'était plus prenable")}
        if self.waiting.get("id") == idea_id:
            return {"state": "wait", "code": self.waiting["code"], "text": self.waiting["why"]}
        return {"state": "next", "text": "elle part au prochain passage du terminal, dans les secondes qui viennent"}

    def bias(self, now_ms):
        """Idees en cours, toutes paires confondues (ordre en attente, position, objectif 1 atteint) : sens de la plus recente, liste de
        toutes (avec leur sens) et « mixed » quand des achats et des ventes sont ouverts en meme temps. None s'il n'y a rien en cours."""
        live = [t for t in self.trades if not is_alert(t) and t["status"] in OPEN]
        if not live:
            return None
        last = max(live, key=lambda t: t["created"])
        return {"side": last["side"], "symbol": last["symbol"], "created": last["created"], "entry": last["entry"], "status": last["status"],
                "open": [{"symbol": t["symbol"], "side": t["side"], "created": t["created"], "status": t["status"], "score": t["score"]}
                         for t in sorted(live, key=lambda t: t["created"])], "mixed": any(t["side"] != last["side"] for t in live)}

    # --- vie de l'idee ---
    def track(self, sym: str, candles5: list, now_ms: int):
        """candles5 : [(t, haut, bas, cloture)] bougies 5 min. Fait avancer les idees ouvertes de ce symbole."""
        changed = False
        if candles5:
            self._last_px[sym] = candles5[-1][3]
        for tr in self.trades:
            if tr["symbol"] != sym or tr["status"] not in OPEN:
                continue
            if solo(tr) or swing(tr):                                       # regle mesuree (une fiche d'avant la V68 attend d'abord d'etre refaite : backfill)
                changed = (not self.outdated(tr) and self._follow(tr, candles5, now_ms)) or changed
                continue
            last = None
            for t, h, l, c in candles5:
                if t < tr["created"] or t < tr["checked"] - 300_000:
                    continue
                self._step(tr, t, h, l, now_ms)
                tr["checked"] = max(tr["checked"], t)
                last = c
                if tr["status"] not in OPEN:
                    break
            self._expire(tr, now_ms, last)
            changed = True
        if changed:
            self._save()

    def _follow(self, tr, candles5, now_ms) -> bool:
        """Suivi avec la regle mesuree : bougies dans l'ordre depuis l'entree, le pire d'abord dans une meme bougie, sortie au prix du marche (derniere
        cloture) a la fin de la duree prevue. Ce qui se passe apres cette heure n'est plus dans le trade, meme si le terminal etait eteint a ce
        moment-la. V72 : toutes les etapes retrouvees dans un passage font un seul message. Vrai si la fiche a change."""
        if not candles5:
            return False
        until = plan_end(tr)
        if candles5[0][0] > tr["checked"] + M5:                             # trou entre la derniere bougie vue et la premiere disponible
            if now_ms - tr["checked"] <= REPLAY_KEEP_MS:
                return False                                                # les bougies plus anciennes peuvent encore arriver
            self._close(tr, "nodata", now_ms, min(until, now_ms))
            return True
        last, over, self._told = None, False, [] if swing(tr) else None
        try:
            for t, h, l, c in candles5:
                if t + M5 <= tr["created"] or t < tr["checked"] - M5:
                    continue
                if t >= until or (tr["status"] == "pending" and t >= tr["validUntil"]):   # la bougie precedente est donc definitive
                    over = True
                    break
                (self._step_swing if swing(tr) else self._step_solo)(tr, t, h, l, now_ms)
                tr["checked"], last = max(tr["checked"], t), c
                if tr["status"] not in OPEN:
                    break
            if over and tr["status"] == "pending":
                self._close(tr, "expired", now_ms, tr["validUntil"])
            elif over:
                tr["exitPx"] = last
                self._close(tr, "timeout" if last is not None else "nodata", now_ms, until)
        finally:
            told, self._told = self._told, None
        if told and not is_alert(tr):
            from alerts import ideacard
            self._send(tr, ideacard.follow(tr, told, now_ms, self._last_px.get(tr["symbol"])), "trade-suivi", now_ms)
        return True

    def _step_swing(self, tr, t, h, l, now_ms):
        """V72 : même règle que engine/swing.play. Dans une bougie, le pire d'abord ; après l'objectif 1, l'entrée et l'objectif 2 ne comptent qu'à
        partir de la bougie suivante ; dans la bougie de l'entrée, seul le stop compte (il était intact à l'envoi)."""
        up, e, s, t1, t2 = tr["side"] == "long", tr["entry"], tr["stop"], tr["tp1"], tr["tp2"]
        back = lambda x: (l <= x) if up else (h >= x)                       # le prix va contre l'idee, jusqu'a x
        gone = lambda x: (h >= x) if up else (l <= x)                       # le prix va dans le sens de l'idee, jusqu'a x
        if tr["status"] == "pending":
            near, nr = (l if up else h), tr.get("near")
            if nr is None or (near < nr["p"] if up else near > nr["p"]):
                tr["near"] = {"p": near, "t": t}
            if back(e):
                tr["status"], tr["filledAt"] = "active", t
                self._notify(tr, "fill", now_ms)
                self._extreme(tr, t, h, l, fav=False, cap=s if back(s) else None)
                if back(s):                                                 # execute puis stoppe dans la meme bougie
                    self._close(tr, "stop", now_ms, t)
            elif gone(t1):
                self._close(tr, "missed", now_ms, t)
        elif tr["status"] == "active":
            if back(s):
                self._extreme(tr, t, h, l, fav=False, cap=s)
                self._close(tr, "stop", now_ms, max(t, tr["filledAt"]))
            elif t <= tr["filledAt"]:
                return
            elif gone(t1):
                tr["status"], tr["tp1At"] = "tp1", t
                self._extreme(tr, t, h, l)
                self._notify(tr, "tp1", now_ms)
            else:
                self._extreme(tr, t, h, l)
        elif t <= tr["tp1At"]:
            self._extreme(tr, t, h, l, adv=False)
        elif back(e):
            self._extreme(tr, t, h, l, fav=False, cap=e)
            self._close(tr, "tp1_be", now_ms, t)
        elif gone(t2):
            self._extreme(tr, t, h, l, adv=False, cap=t2)
            self._close(tr, "tp2", now_ms, t)
        else:
            self._extreme(tr, t, h, l)

    def _step_solo(self, tr, t, h, l, now_ms):
        long_, s, t1 = tr["side"] == "long", tr["stop"], tr["tp1"]
        entry_bar = t <= tr["filledAt"]                                     # bougie de l'entree : l'objectif n'y compte pas (comme dans la mesure) ;
        if ((l <= s) if long_ else (h >= s)) and (not entry_bar or tr.get("seen")):   # le stop, si, quand on sait qu'il etait intact a l'envoi
            self._extreme(tr, t, h, l, fav=False, cap=s)                    # ordre inconnu dans la bougie : on retient le pire (comme le resultat)
            self._close(tr, "stop", now_ms, max(t, tr["filledAt"]))
        elif entry_bar:
            return
        elif (h >= t1) if long_ else (l <= t1):
            self._extreme(tr, t, h, l, adv=False, cap=t1)
            self._close(tr, "tp", now_ms, t)
        else:
            self._extreme(tr, t, h, l)

    def _expire(self, tr, now_ms, last_close=None):
        if tr["status"] == "pending" and now_ms > tr["validUntil"]:
            self._close(tr, "expired", now_ms, tr["validUntil"])
        elif tr["status"] in ("active", "tp1") and now_ms - tr["filledAt"] > MAX_HOLD_H * 3_600_000:
            if last_close is not None:
                tr["exitPx"] = last_close                                   # prix au moment ou le suivi s'arrete (resultat latent, non compte)
            self._close(tr, "expired_active", now_ms, tr["filledAt"] + MAX_HOLD_H * 3_600_000)

    def _step(self, tr, t, h, l, now_ms):
        long_ = tr["side"] == "long"
        e, s, t1, t2 = tr["entry"], tr["stop"], tr["tp1"], tr["tp2"]
        below = lambda x: l <= x                                            # achat : le prix descend jusqu'a x
        above = lambda x: h >= x
        adverse = (lambda x: below(x)) if long_ else (lambda x: above(x))   # mouvement contre l'idee
        favour = (lambda x: above(x)) if long_ else (lambda x: below(x))    # mouvement dans le sens de l'idee
        if tr["status"] == "pending":
            near = l if long_ else h                                        # point le plus proche de l'entree tant que l'ordre attend
            nr = tr.get("near")
            if nr is None or (near < nr["p"] if long_ else near > nr["p"]):
                tr["near"] = {"p": near, "t": t}
            if adverse(e):                                                  # ordre limite execute
                tr["status"], tr["filledAt"] = "active", t
                self._notify(tr, "fill", now_ms)
                if adverse(s):
                    self._extreme(tr, t, h, l, fav=False, cap=s)
                    self._close(tr, "stop", now_ms, t)                      # execute puis stoppe dans la meme bougie
                else:
                    self._extreme(tr, t, h, l, fav=False)                   # dans la bougie d'execution, seul le mouvement contraire suit surement l'entree
            elif favour(t1):
                self._close(tr, "missed", now_ms, t)                        # objectif atteint sans execution
            return
        if t <= tr["filledAt"]:
            return                                                          # bougie d'execution : on ne compte pas l'objectif
        if tr["status"] == "active":
            if adverse(s):
                self._extreme(tr, t, h, l, fav=False, cap=s)                # ordre inconnu dans la bougie : on retient le pire (comme le resultat)
                self._close(tr, "stop", now_ms, t)
            elif favour(t1):
                tr["status"], tr["tp1At"] = "tp1", t
                self._notify(tr, "tp1", now_ms)
                if t2 and favour(t2):
                    self._extreme(tr, t, h, l, adv=False, cap=t2)
                    self._close(tr, "tp2", now_ms, t)
                else:
                    self._extreme(tr, t, h, l)
            else:
                self._extreme(tr, t, h, l)
        elif tr["status"] == "tp1":
            if adverse(e):
                self._extreme(tr, t, h, l, fav=False, cap=e)
                self._close(tr, "tp1_be", now_ms, t)
            elif t2 and favour(t2):
                self._extreme(tr, t, h, l, adv=False, cap=t2)
                self._close(tr, "tp2", now_ms, t)
            else:
                self._extreme(tr, t, h, l)

    @staticmethod
    def _extreme(tr, t, h, l, fav=True, adv=True, cap=None):
        """Prix le plus favorable (« best ») et le plus defavorable (« worst ») atteints pendant la position, avec l'heure de la bougie.
        cap : prix de sortie dans la bougie qui ferme la position (stop, entree, objectif 2) ; ce qui va au-dela s'est passe apres la sortie."""
        long_ = tr["side"] == "long"
        if adv:
            p, w = (l if long_ else h), tr.get("worst")
            if cap is not None:
                p = max(p, cap) if long_ else min(p, cap)
            if w is None or (p < w["p"] if long_ else p > w["p"]):
                tr["worst"] = {"p": p, "t": t}
        if fav:
            p, b = (h if long_ else l), tr.get("best")
            if cap is not None:
                p = min(p, cap) if long_ else max(p, cap)
            if b is None or (p > b["p"] if long_ else p < b["p"]):
                tr["best"] = {"p": p, "t": t}

    def _close(self, tr, result, now_ms, at=None):
        """at : heure de la bougie ou c'est arrive (endAt) ; closedAt reste l'heure ou le terminal l'a constate."""
        tr["status"], tr["result"], tr["closedAt"] = "closed", result, now_ms
        tr["endAt"] = at if at is not None else now_ms
        self._notify(tr, result, now_ms)

    # --- journal d'avant V24 : moments cles retrouves en rejouant les memes regles ---
    def backfill(self, sym: str, candles5: list, now_ms: int, limit: int = 60) -> int:
        """candles5 : [(t, haut, bas, cloture)] toutes les bougies 5 min disponibles. Pour les idees sans journal detaille, rejoue les regles
        de suivi sur une copie, sans aucun message, et ne garde les moments cles (heure de l'objectif 1, fin, meilleur et pire prix, point
        le plus proche de l'entree) que si le rejeu retrouve exactement le deroule enregistre. Le resultat enregistre ne change jamais.
        Renvoie le nombre d'idees completees."""
        if not candles5:
            return 0
        first, done, changed = candles5[0][0], 0, False
        for tr in self.trades:
            if tr["symbol"] != sym or not self.outdated(tr):
                continue
            if done >= limit:
                break
            if solo(tr):                                                    # V68 : le suivi est refait avec la regle mesuree
                if self._convert(tr, candles5, now_ms):
                    done, changed = done + 1, True
                continue
            if tr["created"] < first:
                if now_ms - tr["created"] > REPLAY_KEEP_MS:                 # bougies 5 min plus disponibles : rien a recalculer
                    tr["v"], tr["replay"] = 2, "absent"
                    changed = True
                continue                                                    # sinon les bougies plus anciennes peuvent encore arriver
            end = tr.get("closedAt") if tr["status"] == "closed" else tr["checked"]
            if end is None or candles5[-1][0] < min(end, now_ms) - 600_000:
                continue                                                    # bougies pas encore a jour
            tr.update(self._replay(tr, candles5, end, now_ms))
            done += 1
            changed = True
        if changed:
            self._save()
        return done

    def _convert(self, tr, candles5, now_ms) -> bool:
        """V68 : une idee a un seul objectif enregistree par une version d'avant a ete suivie comme une idee a deux objectifs (moitie a l'objectif, sortie
        a l'entree si le prix revient, arret apres 7 jours). Son suivi est refait avec la regle mesuree, sur les bougies 5 min gardees (70 jours) ; plus
        ancien, d'apres les moments cles deja notes. L'ancien resultat reste dans la fiche (« was ») et le journal d'avant dans trades.avant-v68.json.
        Faux s'il faut encore attendre des bougies."""
        new = {k: v for k, v in tr.items() if k not in FACT_KEYS}
        new.update(tf=tf_of(tr), signalT=signal_t(tr), sigPx=tr.get("sigPx") or tr["entry"], seen=False)
        new.update(v=RECORD_V, until=plan_end(new))
        if tr["created"] >= candles5[0][0]:
            if candles5[-1][0] < min(now_ms, new["until"]) - 600_000:
                return False                                                # bougies pas encore a jour
            new.update(status="active", result=None, closedAt=None, endAt=None, checked=tr["created"], filledAt=tr["created"])
            now_px = [(tr["created"], tr["px0"], tr["px0"], tr["px0"])] if tr.get("px0") else []
            hit = touched(new, candles5, new["signalT"], tr["created"]) or touched(new, now_px, 0)
            self._quiet = True
            try:
                if hit:                                                     # stop ou objectif deja touche quand elle est partie : personne ne pouvait la prendre
                    new["lateHit"] = hit[0]
                    self._close(new, "late", now_ms, tr["created"])
                else:
                    self._follow(new, candles5, now_ms)
            finally:
                self._quiet = False
        elif now_ms - tr["created"] <= REPLAY_KEEP_MS:
            return False                                                    # les bougies plus anciennes peuvent encore arriver
        else:
            at, res = tr.get("tp1At"), tr.get("result")
            if at or tr["status"] == "tp1" or res in ("tp1_be", "tp2"):
                res = "tp"
            elif res != "stop":
                res = "nodata"
            end = (at if res == "tp" else None) or tr.get("endAt") or tr.get("closedAt") or min(now_ms, new["until"])
            res = "nodata" if end >= new["until"] else res                  # apres la fin prevue, ce n'etait plus le trade de la mesure
            new.update(status="closed", result=res, endAt=min(end, new["until"]), closedAt=tr.get("closedAt") or now_ms, replay="absent",
                       **{k: tr[k] for k in ("best", "worst") if tr.get(k)})
        was_open, same = tr["status"] in OPEN, (tr["status"], tr.get("result")) == (new["status"], new.get("result"))
        if not same:
            new["was"] = {"status": tr["status"], "result": tr.get("result"), "r": r_of(tr), "endAt": tr.get("endAt") or tr.get("closedAt")}
        elif tr.get("closedAt"):
            new["closedAt"] = tr["closedAt"]
        old_status = tr["status"]
        tr.clear()
        tr.update(new)
        if was_open and tr["status"] not in OPEN:
            self._notify(tr, "tp_fix" if old_status == "tp1" and tr["result"] == "tp" else tr["result"], now_ms)
        elif not was_open and tr["status"] in OPEN:
            self._notify(tr, "resume", now_ms)
        return True

    def _replay(self, tr, candles5, end, now_ms):
        cp = {k: v for k, v in tr.items() if k not in FACT_KEYS}
        market = tr["entryType"] == "marché"
        cp.update(status="active" if market else "pending", result=None, closedAt=None, endAt=None, checked=tr["created"],
                  filledAt=tr["created"] if market else None)
        self._quiet = True
        try:
            last = None
            for t, h, l, c in candles5:
                if t < cp["created"]:
                    continue
                if t > end:
                    break
                self._step(cp, t, h, l, now_ms)
                last = c
                if cp["status"] not in OPEN:
                    break
            if tr["status"] == "closed" and cp["status"] in OPEN and tr["result"] in ("expired", "expired_active"):
                self._expire(cp, max(now_ms, tr.get("closedAt") or 0), last)
        finally:
            self._quiet = False
        same = cp["status"] == tr["status"] and cp.get("result") == tr.get("result") and cp.get("filledAt") == tr.get("filledAt")
        if not same:
            return {"v": 2, "replay": "different"}                          # bougies differentes de celles du suivi en direct : on ne devine rien
        out = {k: cp[k] for k in FACT_KEYS if cp.get(k) is not None and k not in ("exitPx",)}
        if tr["status"] == "closed" and tr["result"] in ("expired", "expired_active"):
            out["endAt"] = tr["validUntil"] if tr["result"] == "expired" else tr["filledAt"] + MAX_HOLD_H * 3_600_000
        if tr.get("exitPx") is None and cp.get("exitPx") is not None:
            out["exitPx"] = cp["exitPx"]
        return {**out, "v": 2, "replay": "ok"}

    def _notify(self, tr, kind, now_ms):
        if is_alert(tr):
            return                                                          # une alerte n'est suivie que pour l'historique, sans message
        if swing(tr):
            if self._told is not None:
                self._told.append(kind)                                     # V72 : _follow les rassemble en un seul message
                return
            from alerts import ideacard
            self._send(tr, ideacard.follow(tr, [kind], now_ms, self._last_px.get(tr["symbol"])), "trade-suivi", now_ms)
            return
        w = SIDE_WORD[tr["side"]]
        head = f"{tr['symbol']} {w}"
        px = sg.fmt_price
        if solo(tr) and kind != "stop":
            msg = self._solo_text(tr, kind, head, now_ms)
            if msg:
                self._send(tr, msg, "trade-suivi", now_ms)
            return
        msg = {
            "fill": f"✅ Ordre exécuté · {head} à {px(tr['entry'])}\nStop {px(tr['stop'])} · objectif 1 {px(tr['tp1'])}" + (f" · objectif 2 {px(tr['tp2'])}" if tr["tp2"] else "") + ".\nSi tu n'as pas posé d'ordre, ne cours pas après le prix.",
            "tp1": f"🎯 Objectif 1 atteint · {head} ({px(tr['tp1'])})\nConseil : prends une partie des gains et remonte ton stop à l'entrée ({px(tr['entry'])}) : le reste ne peut plus te faire perdre." + (f"\nObjectif 2 : {px(tr['tp2'])}." if tr["tp2"] else ""),
            "tp2": f"🏁 Objectif 2 atteint · {head} ({px(tr['tp2'])}). Idée terminée.",
            "tp1_be": f"↩ {head} : le prix est revenu à l'entrée après l'objectif 1. Le reste est fermé à l'équilibre. Idée terminée.",
            "stop": f"🛑 Stop touché · {head} ({px(tr['stop'])}){self._seen_at(tr, now_ms) if solo(tr) else ''}. L'idée est fausse, perte prévue : 1 fois le risque.",
            "missed": f"➖ {head} : l'objectif 1 ({px(tr['tp1'])}) a été atteint sans que l'ordre à {px(tr['entry'])} soit exécuté. Retire ton ordre : ne cours pas après le prix.",
            "expired": f"⌛ Idée expirée · {head} : l'ordre à {px(tr['entry'])} n'a pas été exécuté dans le délai d'après mes données. Retire-le.\n"
                       f"Si tu es quand même entré (au marché ou ailleurs), je ne suis plus cette position : garde ton stop à {px(tr['stop'])} et ton objectif 1 à {px(tr['tp1'])}.",
            "expired_active": f"⌛ {head} : plus de suivi après {MAX_HOLD_H // 24} jours. À toi de gérer la position.",
        }.get(kind)
        if msg:
            self._send(tr, msg, "trade-suivi", now_ms)

    @staticmethod
    def _seen_at(tr, now_ms) -> str:
        """« le 12/12 à 14h05 » quand le terminal ne l'a vu que bien plus tard (il etait eteint) ; rien sinon."""
        at = tr.get("endAt")
        return " le " + paris(at).replace(" ", " à ") if at and now_ms - at > 15 * 60_000 else ""

    def _solo_text(self, tr, kind, head, now_ms):
        """V68 : messages de suivi d'une idee a un seul objectif (la regle mesuree)."""
        from alerts.journal import dur                                      # (journal importe ce module)
        px, x = sg.fmt_price, tr.get("exitPx")
        when, r = self._seen_at(tr, now_ms), r_of(tr)
        rr = sg.fmt_num(tr["rr1"], 2)
        end = paris(plan_end(tr)).replace(" ", " à ")
        days = dur(flowstrat.HOLD[tf_of(tr)] * H1)
        if kind == "tp":
            return (f"🏁 Objectif atteint{when} · {head} ({px(tr['tp1'])})\nToute la position sort ici : gain d'environ {rr} fois le risque. Idée terminée.")
        if kind == "tp_fix":
            return (f"🏁 Objectif atteint{when} · {head} ({px(tr['tp1'])})\nLe suivi applique maintenant la règle exacte de la mesure : toute la position sort à l'objectif, "
                    f"soit environ {rr} fois le risque. Si tu en as gardé une partie, le terminal ne la suit plus : elle n'est plus dans la règle. Idée terminée.")
        if kind == "timeout":
            res = f"{r:+.2f}".replace(".", ",").replace("-", "−")
            what = (f"Le terminal ne tournait pas à ce moment-là : si ta position est encore ouverte, ferme-la au prix du moment. Résultat compté au prix de l'heure prévue (vers {px(x)})" if when else
                    f"C'est la règle mesurée : ferme la position au prix du marché (vers {px(x)}). Résultat")
            return f"⌛ Fin de la durée prévue{when} · {head} : {days} sans toucher ni le stop ni l'objectif.\n{what} : {res} fois le risque. Idée terminée."
        if kind == "late":
            hit = "son stop" if tr.get("lateHit") == "stop" else "son objectif"
            return f"➖ {head} : quand cette idée est partie, le prix avait déjà touché {hit}. Elle n'est plus suivie et ne compte pas dans les résultats."
        if kind == "nodata":
            return (f"❔ {head} : le terminal est resté éteint trop longtemps, les bougies de la fin de ce trade ne sont plus disponibles. Résultat inconnu, non compté. "
                    f"Fin prévue : le {end}.")
        if kind == "resume":
            return (f"▶ Suivi repris · {head} : la règle mesurée dure {days}, pas 7. L'idée est suivie jusqu'au {end} : stop {px(tr['stop'])}, objectif {px(tr['tp1'])}, "
                    "sinon sortie au prix du marché à cette heure-là.")
        return None

    # --- tout en un ---
    def run_cycle(self, ideas: list, m5s: dict, now_ms: int, hold: str = "") -> list:
        """ideas : idées du radar (30 derniers jours) ; m5s : {paire: bougies de 5 minutes} des idées en cours ; hold : voir offer."""
        self.flush(now_ms)                                                  # V68 : d'abord les messages que Telegram n'avait pas pris
        for sym, cs in m5s.items():
            self.track(sym, cs, now_ms)
        return self.offer(ideas, now_ms, hold)

    # --- affichage ---
    def stats(self):
        ideas = [t for t in self.trades if not is_alert(t)]
        closed = [t for t in ideas if t["status"] == "closed" and t["result"] in DECIDED]
        out = {"ideas": len(ideas), "executed": sum(1 for t in ideas if t["filledAt"]), **{k: 0 for k in DECIDED}, "r": 0.0}
        for t in closed:
            out[t["result"]] += 1
            out["r"] += r_of(t) or 0.0
        out["tp1_open"] = sum(1 for t in ideas if t["status"] == "tp1")
        out["open"] = sum(1 for t in ideas if t["status"] in OPEN)
        al = [alert_verdict(t) for t in self.trades if is_alert(t)]
        out["alerts"] = {"n": len(al), "right": sum(1 for v in al if v is True), "wrong": sum(1 for v in al if v is False)}
        return out

    def public(self, now_ms: int):
        keys = ("id", "symbol", "side", "kind", "created", "score", "entry", "entryType", "stop", "tp1", "tp2", "rr1", "rr2", "validUntil",
                "status", "result", "filledAt", "closedAt", "endAt", "tp1At", "n", "title", "sent", "mode", "hedgeOf",
                "tf", "signalT", "sigPx", "exitPx", "setup", "pts", "max")
        return {"pace": self.pace(now_ms), "waiting": self.waiting, "stats": self.stats(), "bias": self.bias(now_ms), "outbox": len(self.outbox),
                "trades": [{**{k: t.get(k) for k in keys}, "solo": solo(t), "until": plan_end(t), "r": r_of(t)} for t in self.trades[-40:][::-1]]}

    def history(self, now_ms: int, lev=None, expect=None, prices=None) -> dict:
        """Tout le journal (texte compris) avec le resultat de chaque idee et de chaque alerte, du plus recent au plus ancien.
        V24 : recit en clair de chaque idee, meilleur et pire moment, statistiques par categorie (alerts/journal.py).
        lev : levier des reglages (si l'idee ne l'a pas enregistre) ; expect : {symbole: attendu du backtest} ; prices : {symbole: prix actuel}."""
        from alerts import journal                                          # (journal importe ce module)
        prices = prices or {}
        out = []
        for t in self.trades[::-1]:
            row = {k: t.get(k) for k in ("id", "symbol", "side", "kind", "created", "score", "entry", "entryType", "stop", "tp1", "tp2", "rr1", "rr2",
                                          "status", "result", "filledAt", "closedAt", "n", "title", "sent", "mode", "flipFrom", "switchFrom", "switchTo",
                                          "switchState", "rSwitch", "expiredNote", "hedgeOf", "text", "checked",
                                          "validUntil", "zone", "align", "zoneS", "comps", "lev", "pFill", "pTp", "best", "worst", "near", "tp1At",
                                          "endAt", "exitPx", "replay", "px0", "tf", "signalT", "sigPx", "was", "setup", "pts", "max", "wave", "own", "gap")}
            row["solo"], row["until"] = solo(t), plan_end(t)
            row["image"] = swing(t) and (self.png_dir / f"{t['id']}.png").exists()
            row["r"] = None if is_alert(t) else r_of(t)
            row["verdict"] = alert_verdict(t) if is_alert(t) else None
            row["resultText"] = RESULT_WORD.get(t.get("result"), t.get("result")) if t.get("status") == "closed" else {"pending": "ordre en attente", "active": "en position",
                                                                                                                        "tp1": "objectif 1 atteint, reste en cours"}.get(t["status"], t["status"])
            pnow = prices.get(t["symbol"]) if t["status"] in ("active", "tp1") else None
            row["outcome"] = journal.outcome(t)
            row["rBest"] = journal.r_at(t, t["best"]["p"]) if t.get("best") else None
            row["rWorst"] = journal.r_at(t, t["worst"]["p"]) if t.get("worst") else None
            row["riskPct"] = journal.risk_pct(t)
            row["rNow"] = journal.latent_r(t, pnow if pnow is not None else t.get("exitPx") if t.get("result") == "expired_active" else None)
            end = journal.end_of(t)
            row["held"] = (end if t["status"] == "closed" else now_ms) - t["filledAt"] if t.get("filledAt") and (end or t["status"] != "closed") else None
            row["story"] = journal.story(t, lev=t.get("lev") or lev, price_now=pnow)
            out.append(row)
        return {"trades": out, "stats": self.stats(), "summary": journal.summary(self.trades, expect), "pace": self.pace(now_ms), "bias": self.bias(now_ms)}
