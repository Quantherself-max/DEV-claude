"""Suivi des idees de trade : quota hebdomadaire, envoi Telegram, vie de l'idee (ordre en attente, execute, objectifs,
stop) et journal. Les idees viennent de Service.signals(). Une idee n'est envoyee que si :
  - son score atteint le seuil (la derniere place de la semaine exige 8 points de plus) ;
  - la semaine (lundi 00:00 UTC) n'a pas deja `signal_max_week` idees ;
  - aucune idee n'a ete envoyee pour ce symbole depuis 12 h, et le symbole n'a pas deja 2 idees ouvertes ;
  - aucune annonce majeure n'est imminente (verrou calcule dans le score).
Sens de tes trades (V13, reglage « signal_direction ») : en « long » (achat seulement), une configuration de VENTE n'est pas envoyee comme une idee mais comme
une « alerte pour tes longs » (hors quota, une par paire et par 24 h au plus) ; son resultat est suivi comme celui d'une idee pour savoir si elle avait raison.
Idees dans l'autre sens (V25.2, a la demande de l'utilisateur) : une idee dans l'autre sens PEUT etre envoyee pendant une idee en cours, sur
n'importe quelle paire ; elle la COUVRE sans l'annuler (chaque idee garde son stop et ses objectifs, rien n'est ferme dans le journal). Son message
commence par « 🛡 COUVERTURE » : l'idee en cours (etat, gain ou perte du moment), et sur la meme paire comment les niveaux des deux idees se genent,
avec le rappel du mode couverture de la plateforme. Reglage « signal_opposite » : hedge (par defaut) | never (une seule direction a la fois : rien
dans l'autre sens tant qu'une idee est en cours). Plus de delai de 24 h (V13.1) ni d'« idee exceptionnelle » (V25.1).
Mesure (tools/run_hedge_study.py, BTC et SOL rejoues ensemble, perpetuels 2020-2026, frais compris) : avec le filtre de tendance de fond (defaut),
ces idees de couverture sont rares (39 en 6 ans, toutes sur l'autre paire) et legerement negatives (-0,10 par trade apres frais) ; sans ce filtre,
elles ont perdu (422 idees, -0,20 fois le risque par trade apres frais, contre -0,03 pour les idees envoyees seules).
Le journal est le test le plus honnete : il enregistre ce qui s'est PASSE apres chaque idee envoyee.
Journal detaille (V24) : pour chaque idee, l'heure de chaque etape (execution, objectif 1, fin), le prix le plus favorable et le plus defavorable
atteints pendant la position, le point le plus proche de l'entree pour un ordre jamais execute, et les raisons du score au moment de l'envoi.
Les idees d'avant V24 sont completees en rejouant les memes regles sur les bougies 5 min encore disponibles (sans jamais changer leur resultat).
Idees a un seul objectif (V68 ; « flux » et « divergence », toutes celles envoyees depuis la V31) : suivies avec EXACTEMENT la regle mesuree
(engine/vwapstrat.simulate_v, rapport reports/div_ALL.json) : entree au marche, toute la position sort a l'objectif, au stop, ou au prix du marche
a la fin de la duree mesuree (10 jours apres la cloture du signal pour une idee journaliere). Avant, le journal leur appliquait la gestion des
anciennes idees a deux objectifs (moitie a l'objectif, stop remonte a l'entree, arret du suivi apres 7 jours) : son resultat n'etait pas celui de
la mesure. Elles partent au prix du moment (jamais si le stop ou l'objectif a deja ete touche depuis la cloture du signal), et une idee ne compte
dans la semaine et dans le journal qu'une fois recue sur Telegram ; les autres messages attendent dans outbox.json quand Telegram ne repond pas."""
from __future__ import annotations
import json
import re
import shutil
import threading
import time
from pathlib import Path

from alerts.notifier import explain
from engine import flowstrat
from engine import signals as sg
from engine.explain import paris

SIDE_WORD = {"long": "achat", "short": "vente"}
THE_SIDE = {"long": "l'achat", "short": "la vente"}
YOUR = {"long": "Ton achat", "short": "Ta vente"}
OPEN = ("pending", "active", "tp1")
DECIDED = ("stop", "tp", "timeout", "tp1_be", "tp2", "switch")      # resultats comptes (switch, V25.1 : fermee au prix du moment, sur conseil)
UNCOUNTED = ("expired_active", "late", "nodata")                     # position suivie sans resultat compte
MAX_HOLD_H = 7 * 24          # anciennes idees (deux objectifs) seulement ; les idees a un seul objectif suivent la duree mesuree (plan_end)
SOLO = ("flux", "divergence")             # V68 : un seul objectif, regle mesuree
RECORD_V = 3                              # V68 : version des fiches des idees a un seul objectif
M5 = 300_000
H1 = 3_600_000
RETRY_S = (15, 30, 60, 120, 300, 600)     # V68 : pauses entre deux essais quand Telegram ne repond pas
OUT_MAX, OUT_KEEP_MS = 50, 7 * 24 * H1    # messages gardes en attente, au plus
LATE_MSG_MS = 2 * 60_000                  # au-dela, un message parti en retard le dit
STALE_MS = 15 * 60_000                    # derniere bougie 5 min plus vieille : la bourse ne repond pas, rien ne part sur ces prix-la
COOLDOWN_H = 12
ALERT_EVERY_H = 24           # une alerte de prudence par paire et par 24 h au plus
FACT_KEYS = ("best", "worst", "near", "tp1At", "endAt", "exitPx")
REPLAY_KEEP_MS = 70 * 24 * 3_600_000      # bougies 5 min gardees par le terminal (data/store.py M5_FINE_DAYS)
RESULT_WORD = {"stop": "stop touché", "tp1_be": "objectif 1 atteint puis sortie à l'équilibre", "tp2": "objectif 2 atteint", "missed": "objectif atteint sans exécution",
               "expired": "expirée sans exécution", "expired_active": "suivi arrêté après 7 jours", "tp": "objectif atteint",
               "timeout": "fermée à la fin de la durée prévue", "late": "envoyée trop tard, non comptée", "nodata": "fin non suivie, non comptée",
               "switch": "fermée pour changer de sens",          # (V25.1, quelques heures : resultats encore lus)
               "switch_cancel": "annulée pour changer de sens", None: "en cours"}


def is_alert(t: dict) -> bool:
    return t.get("mode") == "alerte"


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
    """Fin prevue du trade (ms) : cloture du signal + duree maximale mesuree. None pour les anciennes idees (suivies 7 jours apres l'entree)."""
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
        return r_exit(t)                                              # fermee au prix du marche a la fin de la duree prevue (V68)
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
    def __init__(self, cfg, notifier, now=time.time, log=None, opinions=None, candles=None):
        self.cfg, self.notifier, self.now, self.log = cfg, notifier, now, log
        self.opinions = opinions                 # f(symbole, sens) -> avis d'influenceurs (facultatif, JAMAIS dans le score)
        self.candles = candles                   # V68 : f(symbole, depuis_ms) -> bougies 5 min [(t, haut, bas, cloture)], celle en cours comprise
        self.inline = False                      # tests : lire l'avis tout de suite, sans fil d'arriere-plan
        self._lock = threading.Lock()
        self._tg_lock = threading.RLock()        # V68 : un seul envoi a la fois (l'ordre des messages est garde)
        self.dir = Path(cfg.data_dir) / ("simulated" if cfg.source == "simulated" else "")
        self.file = self.dir / "trades.json"
        self.trades: list[dict] = []
        self.waiting: dict = {}                  # raison pour laquelle la meilleure idee n'est pas envoyee (affichage)
        self._quiet = False                      # rejeu du passe (journal d'avant V24) : aucun message
        self._last_px: dict = {}                 # derniere cloture 5 min vue par track(), par symbole (gain ou perte d'une idee a fermer, V25.1)
        self.out_file = self.dir / "outbox.json"
        self.outbox: list[dict] = []             # V68 : messages que Telegram n'a pas encore pris, du plus ancien au plus recent
        self._down = None                        # V68 : Telegram ne repond pas : {"tries", "next" (ms), "why"}
        self._load()

    # --- persistance ---
    def _load(self):
        try:
            self.trades = json.loads(self.file.read_text(encoding="utf-8"))
        except Exception:
            self.trades = []
        try:
            self.outbox = [m for m in json.loads(self.out_file.read_text(encoding="utf-8")) if m.get("parts")]
        except Exception:
            self.outbox = []
        keep = self.dir / "trades.avant-v68.json"
        if any(solo(t) and self.outdated(t) for t in self.trades) and not keep.exists():
            try:                                                      # V68 : le suivi de ces idees va etre refait : une copie du journal d'avant est gardee
                shutil.copy2(self.file, keep)
            except OSError:
                pass

    @staticmethod
    def outdated(tr) -> bool:
        """Fiche ecrite par une version d'avant, a completer sur les bougies 5 min (V24), ou a refaire avec la regle mesuree (V68)."""
        return tr.get("v", 1) < (RECORD_V if solo(tr) else 2)

    def _save(self):
        with self._lock:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                tmp = self.file.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.trades[-300:], ensure_ascii=False), encoding="utf-8")
                tmp.replace(self.file)
            except OSError:
                pass

    # --- envoi (V68 : rien ne se perd quand Telegram ne repond pas) ---
    def _note(self, trade, kind, text, ok, detail):
        if self.log:
            self.log({"t": self.now(), "symbol": trade["symbol"], "kind": kind, "mid": trade["entry"], "text": text, "sent": ok, "detail": detail})

    def _push(self, parts, now_ms):
        """Envoie des morceaux de message dans l'ordre. Au premier echec : arret, et heure du prochain essai (pauses de plus en plus longues, ou
        celle que Telegram demande). Renvoie (detail, morceaux qui restent a envoyer)."""
        for k, part in enumerate(parts):
            ok, detail = self.notifier.send(part)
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
        return (f"Telegram n'a pas pris le message ({why}) : nouvel essai vers {paris(self._down['next'], with_day=False)}, au prix de ce moment-là ; "
                "elle ne compte pas dans la semaine tant qu'elle n'est pas partie")

    def _send(self, trade, text, kind, now_ms=None):
        """Message de suivi, alerte ou avis : part maintenant, ou attend dans outbox.json (dans l'ordre) si Telegram ne repond pas."""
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

    def _save_out(self):
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.out_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.outbox, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.out_file)
        except OSError:
            pass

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
                    parts[0] = f"⏰ Message en retard de {dur(now_ms - m['t'])} (Telegram ne répondait pas)\n{parts[0]}"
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

    # --- semaine ---
    def week(self, now_ms):
        start = sg.week_start(now_ms)
        sent = [t for t in self.trades if t["created"] >= start and not is_alert(t)]
        cap = self.cfg.signal_max_week
        return {"start": start, "sent": len(sent), "cap": cap, "remaining": max(0, cap - len(sent))}

    # --- creation ---
    def consider(self, sigs: dict, now_ms: int):
        """sigs : {symbole: Service.signals(...)}. Envoie les nouvelles idees (meilleures d'abord), puis les alertes de prudence."""
        cfg = self.cfg
        direction = getattr(cfg, "signal_direction", "both")
        prices = {**self._last_px, **{s_: sig.get("price") for s_, sig in sigs.items() if sig.get("price")}}
        w = self.week(now_ms)
        cands = [(i["score"], s, i) for s, sig in sigs.items() if sig.get("ready") and sig.get("warm") for i in sig["ideas"] if i["eligible"]]
        cands.sort(key=lambda x: -x[0])
        self.waiting = {}
        created, against = [], []
        for score, sym, idea in cands:
            price = sigs[sym].get("price")
            if direction != "both" and idea["side"] != direction:
                against.append((score, sym, idea, price))                # pas une idee pour toi : une alerte de prudence, plus bas
                continue
            blk = self._block(sym, idea, now_ms, w, created, len(sigs), price)
            if blk:                                                      # la regle qui la retient (meme texte que dans l'onglet Idees)
                self.waiting = {"why": f"{sym} {SIDE_WORD[idea['side']]} ({score:.0f}/100) : {blk[1]}"}
                if blk[0] == "quota":
                    break
                continue
            tr = self._create(sym, self._at_price(idea, price, now_ms), now_ms, w["sent"] + len(created) + 1, prices=prices, hedge=self._opposite_open(idea))
            if tr is None:                                               # V68 : Telegram ne repond pas : rien n'est compte, nouvel essai plus tard
                self.waiting = {"why": f"{sym} {SIDE_WORD[idea['side']]} ({score:.0f}/100) : {self._down_text()}"}
                continue
            created.append(tr)
        for score, sym, idea, price in against:
            if (solo(idea) or score >= cfg.signal_min_score) and self._alert_ok(sym, idea, now_ms) and not self._late(sym, idea, now_ms, price):
                created.append(self._create_alert(sym, self._at_price(idea, price, now_ms), now_ms))
        return created

    def _at_price(self, idea, price, now_ms):
        """V68 : l'idee telle qu'elle est prise maintenant (entree au prix du moment, meme stop, meme objectif)."""
        if not solo(idea) or not idea.get("signalT") or not price:
            return idea
        return flowstrat.at_price(idea, price, now_ms, getattr(self.cfg, "signal_leverage", 10.0))

    def _late(self, sym, idea, now_ms, price=None):
        """V68 : l'idee tient-elle encore ? La mesure entre a l'ouverture qui suit la cloture du signal. Plus tard dans la journee (terminal eteint,
        Telegram injoignable), l'idee vaut autant au prix du moment (mesure, 157 idees journalieres depuis 2022), mais plus rien si son stop ou son
        objectif a deja ete touche. Garde-fou : au moins autant a gagner qu'a perdre au prix du moment. (code, raison) ou None."""
        if not solo(idea) or not idea.get("signalT"):
            return None
        px, p = price or idea.get("price"), sg.fmt_price
        if self.candles:
            cs = self.candles(sym, idea["signalT"])
            if not cs or now_ms - cs[-1][0] > STALE_MS:
                return "stale", "les derniers prix reçus sont trop vieux" + (f" ({paris(cs[-1][0])})" if cs else "") + " : rien ne part tant que la bourse ne répond pas"
            hit = touched(idea, cs, idea["signalT"])
        else:
            hit = None
        if hit:
            return "late", (f"trop tard : le prix a déjà touché {'le stop' if hit[0] == 'stop' else 'l’objectif'} "
                            f"({p(idea['stop'] if hit[0] == 'stop' else idea['tp1'])}) le {paris(hit[1])}, après la clôture du signal")
        if not px:
            return None
        up = 1 if idea["side"] == "long" else -1
        if (px - idea["stop"]) * up <= 0:
            return "late", f"trop tard : le prix ({p(px)}) a déjà dépassé le stop ({p(idea['stop'])})"
        if (idea["tp1"] - px) * up <= 0:
            return "late", f"trop tard : le prix ({p(px)}) a déjà dépassé l'objectif ({p(idea['tp1'])})"
        if abs(idea["tp1"] - px) < abs(px - idea["stop"]):
            return "late", f"trop tard : au prix du moment ({p(px)}), il reste moins à gagner ({p(idea['tp1'])}) que ce que tu risquerais (stop {p(idea['stop'])})"
        return None

    def _block(self, sym, idea, now_ms, w, created, nsyms, price=None):
        """Premiere regle d'envoi qui retient cette idee maintenant : (code, texte en clair), ou None si elle peut partir. Sert a l'envoi
        (consider) ET a l'affichage (send_state) : l'onglet Idees dit exactement pourquoi une configuration du moment n'est pas partie."""
        cfg = self.cfg
        score, sent = idea["score"], w["sent"] + len(created)
        if sent >= cfg.signal_max_week:
            return "quota", f"quota de la semaine atteint ({cfg.signal_max_week} idées sur {cfg.signal_max_week}) ; il repart lundi à 00 h UTC"
        per_sym = sum(1 for t in self.trades if t["created"] >= w["start"] and t["symbol"] == sym and not is_alert(t)) + sum(1 for c in created if c["symbol"] == sym)
        if nsyms > 1 and per_sym >= min(cfg.signal_max_per_symbol, cfg.signal_max_week):
            return "pair", f"{per_sym} idées déjà envoyées cette semaine sur {sym} (maximum {cfg.signal_max_per_symbol} par paire pour laisser de la place aux autres paires)"
        need = cfg.signal_min_score + (8.0 if cfg.signal_max_week > 1 and sent == cfg.signal_max_week - 1 else 0.0)
        if score < need and not solo(idea):                              # V70 : les divergences ont une note fixe : ce vieux filtre pouvait toutes les bloquer en silence
            return "last", f"dernière place de la semaine : il faut {need:.0f}/100, celle-ci a {score:.0f}/100"
        dup = self._duplicate_reason(sym, idea, now_ms) or self._late(sym, idea, now_ms, price)
        if dup:
            return dup
        opp = self._opposite_open(idea)
        if opp and getattr(cfg, "signal_opposite", "hedge") == "never":
            top = max(opp, key=lambda t: t["created"])
            return "never", (f"elle contredirait {THE_SIDE[top['side']]} {top['symbol']} du {paris(top['created'])}, encore en cours : "
                             "pas d'idée dans l'autre sens tant qu'elle n'est pas terminée (réglage : une seule direction à la fois)")
        if self.outbox or self._paused(now_ms):
            return "telegram", self._down_text()
        return None

    def sent_for(self, sym, idea, now_ms):
        """Idee deja envoyee qui correspond a cette configuration du moment (la plus recente) : meme paire et meme sens, encore en cours
        avec la meme cle ou une entree a moins de 1,5 fois l'amplitude horaire, ou terminee depuis moins de 48 h avec la meme cle (elle
        ne peut pas repartir avant). Ses niveaux sont ceux de l'envoi : ils ne bougent plus, contrairement a la configuration du moment."""
        atr = idea.get("atr") or 0.0
        hits = [t for t in self.trades if t["symbol"] == sym and t["side"] == idea["side"] and (
            (t["status"] in OPEN and (t.get("key") == idea.get("key") or abs(t["entry"] - idea["entry"]) < 1.5 * atr))
            or (t.get("key") == idea.get("key") and now_ms - t["created"] < 48 * 3_600_000))]
        return max(hits, key=lambda t: t["created"], default=None)

    def send_state(self, sym, idea, now_ms, nsyms=1, warm=True, price=None):
        """Ce qu'il advient de cette configuration du moment, avec la meme logique que l'envoi (rien n'est envoye ici) :
        sent / alert (deja envoyee, et quand), alertmode (sens que tu ne trades pas), filtered (filtres, seuil, annonce), warming
        (calculs de demarrage), blocked (regle d'envoi, avec la raison), next (part au prochain passage, dans les secondes qui viennent)."""
        t = self.sent_for(sym, idea, now_ms)
        if t is not None:
            ref = {"entry": t.get("sigPx") or t["entry"], "stop": t["stop"], "tp1": t["tp1"]}      # V68 : l'entree envoyee est le prix du moment ; la configuration, elle, part de la cloture du signal
            return {"state": "alert" if is_alert(t) else "sent", "id": t["id"], "created": t["created"], "n": t.get("n"), "status": t["status"],
                    "result": t.get("result"), "entry": t["entry"], "stop": t["stop"], "tp1": t["tp1"], "tp2": t.get("tp2"), "sent": t.get("sent"),
                    "solo": solo(t), "sigPx": t.get("sigPx"), "until": plan_end(t),
                    "moved": any(abs((idea.get(k) or 0) - v) > 1e-9 * max(1.0, abs(v)) for k, v in ref.items())}
        direction = getattr(self.cfg, "signal_direction", "both")
        if direction != "both" and idea["side"] != direction:
            mine = "longs" if direction == "long" else "shorts"
            return {"state": "alertmode", "text": f"tu trades {'à l’achat' if direction == 'long' else 'à la vente'} seulement : si elle passe le seuil, elle part comme « alerte pour tes {mine} », hors quota"}
        if not idea.get("eligible"):
            why = (idea.get("gates") or idea.get("hold") or [None])[0]
            return {"state": "filtered", "text": why or f"qualité sous le seuil ({getattr(self.cfg, 'signal_min_score', 0):.0f}/100)"}
        if not warm:
            return {"state": "warming", "text": "le terminal termine ses calculs de démarrage (statistiques et rejeu de l'historique) : rien ne part avant, quelques minutes après le lancement"}
        blk = self._block(sym, idea, now_ms, self.week(now_ms), [], nsyms, price)
        if blk:
            return {"state": "blocked", "code": blk[0], "text": blk[1]}
        return {"state": "next", "text": "elle passe toutes les règles : elle part sur Telegram au prochain passage du terminal (dans les secondes qui viennent)"}

    def _opposite_open(self, idea):
        """Idees dans l'autre sens encore en cours (ordre en attente, position, objectif 1 atteint), sur n'importe quelle paire."""
        return [t for t in self.trades if not is_alert(t) and t["side"] != idea["side"] and t["status"] in OPEN]

    def bias(self, now_ms):
        """Idees en cours, toutes paires confondues (ordre en attente, position, objectif 1 atteint) : sens de la plus recente, liste de
        toutes (avec leur sens) et « mixed » quand des achats et des ventes sont ouverts en meme temps (couverture). mode : hedge (une
        idee dans l'autre sens peut arriver, elle couvre sans annuler) | never (rien dans l'autre sens tant qu'une idee est en cours).
        None s'il n'y a rien en cours : la prochaine idee peut aller dans les deux sens."""
        live = [t for t in self.trades if not is_alert(t) and t["status"] in OPEN]
        if not live:
            return None
        last = max(live, key=lambda t: t["created"])
        return {"side": last["side"], "symbol": last["symbol"], "created": last["created"], "entry": last["entry"], "status": last["status"],
                "open": [{"symbol": t["symbol"], "side": t["side"], "created": t["created"], "status": t["status"], "score": t["score"]}
                         for t in sorted(live, key=lambda t: t["created"])],
                "mode": getattr(self.cfg, "signal_opposite", "hedge"), "mixed": any(t["side"] != last["side"] for t in live)}

    def _alert_ok(self, sym, idea, now_ms):
        for t in self.trades:
            if t["symbol"] == sym and is_alert(t) and (now_ms - t["created"] < ALERT_EVERY_H * 3_600_000 or (t["key"] == idea["key"] and now_ms - t["created"] < 48 * 3_600_000)):
                return False
        return True

    def _duplicate_reason(self, sym, idea, now_ms):
        """Regles anti-doublon : (code, raison en clair), ou None si aucune ne s'applique : une idee par paire toutes les 12 h (pas d'achat ET de vente
        d'un coup) ; pas deux idees dans la meme zone et le meme sens tant que la premiere est en cours ; pas deux fois la meme
        configuration en 48 h ; deux idees ouvertes par paire au plus."""
        for t in self.trades:
            if t["symbol"] != sym or is_alert(t):
                continue
            if now_ms - t["created"] < COOLDOWN_H * 3_600_000:
                return "cooldown", (f"une idée a déjà été envoyée sur {sym} le {paris(t['created'])} : une seule par paire toutes les {COOLDOWN_H} heures "
                                    f"(prochaine possible à partir du {paris(t['created'] + COOLDOWN_H * 3_600_000)})")
            if t["side"] != idea["side"]:
                continue
            if t["status"] in OPEN and abs(t["entry"] - idea["entry"]) < 1.5 * (idea.get("atr") or 0.0):
                return "zone", f"même zone que {THE_SIDE[t['side']]} {sym} du {paris(t['created'])}, encore en cours (entrée {sg.fmt_price(t['entry'])})"
            if t.get("key") == idea.get("key") and now_ms - t["created"] < 48 * 3_600_000:
                return "same", f"même configuration déjà envoyée le {paris(t['created'])} : pas deux fois en 48 heures (de nouveau possible à partir du {paris(t['created'] + 48 * 3_600_000)})"
        if sum(1 for t in self.trades if t["symbol"] == sym and t["status"] in OPEN and not is_alert(t)) >= 2:
            return "full", f"déjà 2 idées en cours sur {sym} (2 au plus par paire)"
        return None

    def _duplicate(self, sym, idea, now_ms):
        return self._duplicate_reason(sym, idea, now_ms) is not None

    def _record(self, sym, idea, now_ms, n):
        desc, probs, st = idea.get("desc") or {}, idea.get("probs") or {}, idea.get("st") or {}
        fill, plan = probs.get("fill") or {}, probs.get("plan") or {}
        rec = {"id": f"{sym}-{now_ms}", "key": idea["key"], "symbol": sym, "side": idea["side"], "kind": idea["kind"],
                "created": now_ms, "score": idea["score"], "entry": idea["entry"], "entryType": idea["entryType"],
                "stop": idea["stop"], "tp1": idea["tp1"], "tp2": idea.get("tp2"), "rr1": idea["rr1"], "rr2": idea.get("rr2"),
                "atr": idea["atr"], "zone": idea["zone"],
                "validUntil": now_ms + idea["validHours"] * 3_600_000,
                "status": "active" if idea["entryType"] == "marché" else "pending", "result": None, "checked": now_ms,
                "filledAt": now_ms if idea["entryType"] == "marché" else None, "closedAt": None, "n": n,
                "title": idea["desc"]["headline"],
                # journal detaille (V24) : contexte au moment de l'envoi
                "v": 2, "px0": idea.get("price"), "validHours": idea.get("validHours"), "align": idea.get("align"),
                "tp1Kind": idea.get("tp1Kind"), "tp2Kind": idea.get("tp2Kind"), "zoneS": st.get("S"), "zoneN": st.get("n"),
                "comps": [{"label": c.get("label"), "pts": round(float(c.get("pts") or 0.0), 1), "max": c.get("max"), "note": c.get("note") or ""}
                          for c in idea.get("comps") or []],
                "warn": [w for w in idea.get("warn") or [] if w][:6], "lev": (desc.get("leverage") or {}).get("lev"),
                "pFill": fill.get("p24") if idea["entryType"] == "limite" else None, "pTp": (plan.get("tp") or {}).get("p")}
        if solo(idea):                                                 # V68 : de quoi suivre exactement la regle mesuree
            rec.update(v=RECORD_V, tf=tf_of({**rec, "tf": idea.get("tf")}), signalT=idea.get("signalT"), sigPx=idea.get("sigPx") or idea["entry"], seen=bool(self.candles))
            rec["signalT"] = signal_t(rec)
            rec["until"] = plan_end(rec)
        return rec

    def _create(self, sym, idea, now_ms, n, prices=None, hedge=None):
        text = sg.to_text(idea, idea["desc"], n, self.cfg.signal_max_week)
        head, _, rest = text.partition("\n")                          # V25.3 : l'heure d'envoi, pour la retrouver sur le graphique
        text = f"{head}\n🕒 Envoyée le {paris(now_ms)} (heure de Paris) : ces niveaux ne bougeront plus ; sur le graphique, ils partent de cette heure.\n{rest}"
        tr = self._record(sym, idea, now_ms, n)
        if hedge:                                                       # idee dans l'autre sens pendant une idee en cours : couverture
            text = self._hedge_text(sym, idea, hedge, prices or {}) + "\n\n" + text
            tr["hedgeOf"] = [{"id": o["id"], "symbol": o["symbol"], "side": o["side"], "created": o["created"], "status": o["status"]} for o in hedge]
        tr["text"] = text
        with self._tg_lock:                                             # V68 : une idee n'est comptee (semaine, journal) qu'une fois recue
            parts = sg.split_message(text)
            detail, rest = self._push(parts, now_ms)
            if len(rest) == len(parts):
                if self._down["tries"] == 1:
                    self._note(tr, "trade", text, False, detail)
                return None
            if rest:
                self._queue(tr, "trade", rest, now_ms, True)
        tr["sent"] = not rest
        self._note(tr, "trade", text, not rest, detail)
        self.trades.append(tr)
        self._save()
        self._send_opinions(tr)
        return tr

    # --- couverture (V25.2) ---
    def _lev(self, t):
        return t.get("lev") or getattr(self.cfg, "signal_leverage", None)

    def _pnl(self, t, px):
        """Gain ou perte d'une idee executee au prix px : (variation du prix en %, multiples du risque au total)."""
        sgn = 1 if t["side"] == "long" else -1
        pct = (px / t["entry"] - 1) * 100 * sgn
        r_now = (px - t["entry"]) * sgn / abs(t["entry"] - t["stop"])
        return pct, (0.5 * t["rr1"] + 0.5 * r_now) if t["status"] == "tp1" else r_now

    def _hedge_text(self, sym, idea, opp, prices):
        """En-tete d'une idee envoyee pendant une ou plusieurs idees dans l'autre sens : elle les couvre, elle ne les annule pas."""
        px = sg.fmt_price
        word = SIDE_WORD[idea["side"]]
        pair = sym.replace("USDT", "")
        opp = sorted(opp, key=lambda t: t["created"])
        L = [f"🛡 COUVERTURE · {sym} {word.upper()}"]
        for o in opp:
            name = f"{YOUR[o['side']]} {o['symbol'].replace('USDT', '')} du {paris(o['created'])}"
            if o["status"] == "pending":
                L.append(f"{name} attend toujours son exécution (ordre à {px(o['entry'])}, stop {px(o['stop'])}) : {'il' if o['side'] == 'long' else 'elle'} reste valable.")
                continue
            p_ = prices.get(o["symbol"])
            now = ""
            if p_ is not None:
                pct, r = self._pnl(o, p_)
                lev = self._lev(o)
                now = (f" ; en ce moment {sg.fmt_pct(pct, 2, sign=True)} sur le prix" + (f", {sg.fmt_pct(pct * lev, 1, sign=True)} avec ton levier ×{lev:g}" if lev else "")
                       + f", {f'{r:+.2f}'.replace('.', ',')} fois le risque")
            state = " (objectif 1 atteint, le reste court)" if o["status"] == "tp1" else ""
            L.append(f"{name} est toujours en cours{state} : entrée {px(o['entry'])}, stop {px(o['stop'])}{now}.")
        if len(opp) == 1:
            keep = "ne l'annule pas : garde-" + ("le" if opp[0]["side"] == "long" else "la") + (" avec son stop et son objectif" if solo(opp[0]) else " avec son stop et ses objectifs")
        else:
            keep = "ne les annule pas : garde-les avec leurs stops et leurs objectifs"
        L.append(f"Cette {word} {keep} ; cette idée a les siens. Au pire, si tous les stops étaient touchés, la perte totale serait de "
                 f"{len(opp) + 1} fois le risque.")
        sgn_n = 1 if idea["side"] == "long" else -1
        for o in opp:
            if o["symbol"] != sym:
                continue
            ow = YOUR[o["side"]].lower()
            lines = []
            if (idea["tp1"] - o["stop"]) * sgn_n >= 0:
                lines.append(f"si le prix va jusqu'à l'{goal(idea)} de cette {word} ({px(idea['tp1'])}), {ow} touche son stop ({px(o['stop'])}) en route")
            if (o["tp1"] - idea["stop"]) * -sgn_n >= 0:
                lines.append(f"s'il va jusqu'à l'{goal(o)} de {ow} ({px(o['tp1'])}), cette {word} touche son stop ({px(idea['stop'])}) en route")
            if lines:
                L.append(f"Sur {pair}, les deux ne peuvent pas gagner ensemble : " + " ; ".join(lines) + ".")
        if any(o["symbol"] == sym for o in opp):
            L.append(f"Même paire : pour tenir un achat et une vente en même temps sur {pair}, ta plateforme doit être en mode couverture "
                     "(Binance : « Mode de position » réglé sur couverture, « Hedge ») ; sinon cette idée réduit ou ferme la position en cours.")
        away = [o for o in opp if o["symbol"] != sym]
        if away:
            others = sorted({o["symbol"].replace("USDT", "") for o in away})
            what = f"{YOUR[away[0]['side']].lower()} {others[0]}" if len(away) == 1 else f"tes idées sur {' et '.join(others)}"
            L.append(f"{' et '.join(others)} et {pair} bougent souvent ensemble : cette {word} {pair} compense en partie {what}.")
        return "\n".join(L)

    def _create_alert(self, sym, idea, now_ms):
        """Configuration dans l'autre sens que tes trades : message de prudence (hors quota), suivi pour savoir si elle avait raison."""
        tr = self._record(sym, idea, now_ms, None)
        tr["mode"] = "alerte"
        mine = "long" if idea["side"] == "short" else "short"
        px = sg.fmt_price
        opens = [t for t in self.trades if t["symbol"] == sym and t["side"] == mine and t["status"] in OPEN and not is_alert(t)]
        who = "longs" if mine == "long" else "shorts"
        how = "à l'achat" if mine == "long" else "à la vente"
        lines = [f"🛡 Alerte pour tes {who} · {sym}",
                 f"Le terminal voit une configuration de {SIDE_WORD[idea['side']].upper()} de qualité {idea['score']:.0f}/100 autour de {px(idea['entry'])}. "
                 f"Tu trades {how} : ce n'est pas une idée de {SIDE_WORD[idea['side']]}, c'est un signal de prudence.", ""]
        if mine == "long":
            lines += [f"• Elle est fausse si le prix repasse au-dessus de {px(idea['stop'])} ; tant qu'il reste en dessous, le marché peut aller chercher {px(idea['tp1'])}"
                      + (f", puis {px(idea['tp2'])}." if idea.get("tp2") else "."),
                      "• Si tu es long : allège, remonte ton stop, ou attends que le prix tienne au-dessus de " + px(idea["stop"]) + " avant de renforcer."]
        else:
            lines += [f"• Elle est fausse si le prix repasse sous {px(idea['stop'])} ; tant qu'il reste au-dessus, le marché peut aller chercher {px(idea['tp1'])}"
                      + (f", puis {px(idea['tp2'])}." if idea.get("tp2") else "."),
                      "• Si tu es short : allège, descends ton stop, ou attends que le prix repasse sous " + px(idea["stop"]) + " avant de renforcer."]
        for t in opens:
            kind = "d'achat" if t["side"] == "long" else "de vente"
            lines.append(f"• Ton idée {kind} du {paris(t['created'])} (entrée {px(t['entry'])}, stop {px(t['stop'])}) est toujours ouverte : garde son stop, ne le recule pas.")
        why = [x for x in idea["desc"].get("why", []) if x.strip()][:8]
        if why:
            lines += ["", "▶ POURQUOI"] + why
        text = "\n".join(lines)
        tr["text"], tr["title"] = text, f"{sym} : alerte pour tes {who}"
        tr["sent"] = self._send(tr, text, "trade-alerte", now_ms)
        self.trades.append(tr)
        self._save()
        return tr

    def _send_opinions(self, tr):
        """Avis des comptes X suivis, envoye juste apres l'idee (message separe, fin de l'analyse). Hors score, hors decision."""
        if not self.opinions:
            return

        def run():
            try:
                from engine import stance
                op = self.opinions(tr["symbol"], tr["side"])
                if not op or not op.get("on"):
                    return
                tr["x"] = op["summary"]
                self._send(tr, stance.format_block(op, tr["symbol"], tr["side"]), "trade-x")
                self._save()
            except Exception as e:                       # un echec n'a aucun effet sur l'idee
                if self.log:
                    self.log({"t": self.now(), "symbol": tr["symbol"], "kind": "trade-x", "mid": tr["entry"], "text": "avis X indisponible", "sent": False,
                              "detail": f"{type(e).__name__}: {e}"})
        if self.inline:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    # --- vie de l'idee ---
    def track(self, sym: str, candles5: list, now_ms: int):
        """candles5 : [(t, haut, bas, cloture)] bougies 5 min. Fait avancer les idees ouvertes de ce symbole."""
        changed = False
        for tr in self.trades:
            if tr["symbol"] != sym or tr["status"] not in OPEN:
                continue
            if solo(tr):                                                    # V68 : regle mesuree (une fiche d'avant attend d'abord d'etre refaite : backfill)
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
        if candles5:
            self._last_px[sym] = candles5[-1][3]
        if changed:
            self._save()

    def _follow(self, tr, candles5, now_ms) -> bool:
        """V68 : suivi d'une idee a un seul objectif, avec la regle mesuree : bougies dans l'ordre depuis l'entree ; stop compte avant l'objectif dans
        une meme bougie ; toute la position sort a l'objectif ; sinon sortie au prix du marche (derniere cloture) a la fin de la duree prevue. Ce
        qui se passe apres cette heure n'est plus dans le trade, meme si le terminal etait eteint a ce moment-la. Vrai si la fiche a change."""
        if not candles5:
            return False
        until = plan_end(tr)
        if candles5[0][0] > tr["checked"] + M5:                             # trou entre la derniere bougie vue et la premiere disponible
            if now_ms - tr["checked"] <= REPLAY_KEEP_MS:
                return False                                                # les bougies plus anciennes peuvent encore arriver
            self._close(tr, "nodata", now_ms, min(until, now_ms))
            return True
        last, over = None, False
        for t, h, l, c in candles5:
            if t + M5 <= tr["created"] or t < tr["checked"] - M5:
                continue
            if t >= until:                                                  # la bougie precedente est donc definitive
                over = True
                break
            self._step_solo(tr, t, h, l, now_ms)
            tr["checked"], last = max(tr["checked"], t), c
            if tr["status"] not in OPEN:
                return True
        if over:
            tr["exitPx"] = last
            self._close(tr, "timeout" if last is not None else "nodata", now_ms, until)
        return True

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
            "stop": f"🛑 Stop touché · {head} ({px(tr['stop'])}){self._seen_at(tr, now_ms) if solo(tr) else ''}. L'idée est fausse, perte prévue : 1 fois le risque. Pas de nouvelle entrée sur cette zone avant {COOLDOWN_H} h.",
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
    def run_cycle(self, sigs: dict, m5s: dict, now_ms: int):
        self.flush(now_ms)                                                  # V68 : d'abord les messages que Telegram n'avait pas pris
        for sym, cs in m5s.items():
            self.track(sym, cs, now_ms)
        return self.consider(sigs, now_ms)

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
                "status", "result", "filledAt", "closedAt", "endAt", "tp1At", "n", "title", "sent", "x", "mode", "flipFrom", "switchFrom", "switchTo", "rSwitch", "hedgeOf",
                "tf", "signalT", "sigPx", "exitPx")
        return {"week": self.week(now_ms), "waiting": self.waiting, "stats": self.stats(), "bias": self.bias(now_ms), "outbox": len(self.outbox),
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
                                          "endAt", "exitPx", "replay", "px0", "tf", "signalT", "sigPx", "was")}
            row["solo"], row["until"] = solo(t), plan_end(t)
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
        return {"trades": out, "stats": self.stats(), "summary": journal.summary(self.trades, expect), "week": self.week(now_ms), "bias": self.bias(now_ms)}
