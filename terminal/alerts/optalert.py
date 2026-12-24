"""Alertes Telegram du flux d'options (V71). Coupées au départ : une case dans les réglages, « Telegram, ce que je reçois ». Deux événements, rares :

- un très gros pari : un seul ordre dont la mise atteint 1 million de dollars (environ un par jour) ; deux messages par jour au plus, et jamais un
  ordre lu en retard (terminal rallumé après une nuit) ;
- la veille d'une très grosse échéance : 3 milliards de dollars d'options ou plus qui se terminent, une seule fois par échéance.

Le message dit ce qui s'est passé et ce qu'il faut au pari pour gagner. Il ne dit jamais d'acheter ni de vendre."""
from __future__ import annotations
import json

from data.files import write_text
from engine import optview as ov
from engine.explain import paris_offset_h

DAY, HOUR = ov.DAY, ov.HOUR
BET_USD, MAX_DAY, LATE = 1_000_000.0, 2, HOUR // 2
EXPIRY_USD, EVE = 3e9, (18 * HOUR, 25 * HOUR)
LEAN = {"up": "à la hausse", "down": "à la baisse", "move": "sur un grand mouvement", "calm": "sur le calme"}
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def stake(o: dict) -> float:
    """Mise d'un ordre : la prime payée ou reçue ; pour une stratégie dont les jambes se compensent, la moitié de ce qui a changé de mains."""
    return max(abs(o["prem"]), o["gross"] / 2)


def when(t: int) -> str:
    """« vendredi 25 déc. à 9 h », heure de Paris."""
    p = t + paris_offset_h(t) * HOUR
    h, m = p % DAY // HOUR, p % HOUR // 60_000
    return f"{JOURS[(p // DAY + 3) % 7]} {ov.day(p)} à {h} h" + (f" {m:02d}" if m else "")


class OptAlerts:
    def __init__(self, view, cfg, notifier, errors: dict | None = None):
        """view : engine/optview.OptView ; cfg() et notifier() donnent les réglages et l'envoi du moment (ils changent sans redémarrage)."""
        self.view, self.cfg, self.notifier, self.errors = view, cfg, notifier, errors if errors is not None else {}
        self.path = view.f.folder / "alertes.json"
        self.wait: list = []                                              # messages refusés par Telegram : [heure limite, texte, clé]
        self.s = {"day": 0, "n": 0, "ids": [], "exp": []}
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.s.update({k: d[k] for k in self.s if k in d})
        except (OSError, ValueError, TypeError):
            pass

    def on(self) -> bool:
        c = self.cfg()
        return bool(getattr(c, "option_telegram", False) and c.telegram_on)

    def _save(self) -> None:
        self.s["ids"], self.s["exp"] = self.s["ids"][-50:], self.s["exp"][-20:]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_text(self.path, json.dumps(self.s))
        except OSError:
            pass

    def _send(self, text: str, limit: int) -> None:
        try:
            ok, detail = self.notifier().send(text)
        except Exception as e:                                            # Telegram en panne n'arrête jamais la lecture des options
            ok, detail = False, f"{type(e).__name__}: {e}"
        if ok:
            self.errors.pop("alerte options", None)
        else:
            self.errors["alerte options"] = f"Telegram n'a pas pris le message : {str(detail)[:120]}"
            self.wait.append([limit, text])

    # ---------- très gros pari ----------
    def big(self, orders: list) -> None:
        """Appelé avec les gros ordres qui viennent d'être lus."""
        try:
            now = self.view.desk.now_ms()
            if not self.on():
                return
            if self.s["day"] != now // DAY:
                self.s.update(day=now // DAY, n=0)
            for o in sorted((o for o in orders if stake(o) >= BET_USD and now - o["t"] <= LATE and o.get("id") not in self.s["ids"]), key=stake, reverse=True):
                if self.s["n"] >= MAX_DAY:
                    break
                self.s["n"] += 1
                self.s["ids"].append(o.get("id"))
                self._save()
                self._send(self.bet_text(o, now), now + LATE)
        except Exception as e:
            self.errors["alerte options"] = f"{type(e).__name__}: {str(e)[:120]}"

    def bet_text(self, o: dict, now: int) -> str:
        v = self.view.order(o, now)
        side = "payés" if o["prem"] > 0 else "encaissés"
        what = f"{ov.money(abs(o['prem']))} {side}" if abs(o["prem"]) >= 0.05 * o["gross"] else f"{ov.money(o['gross'])} d'options échangées, pour un coût presque nul"
        L = ["🎯 Gros pari d'options sur le Bitcoin", f"{v['title']} : {what}" + (", en bloc négocié." if o["block"] else ".")]
        if o["hedged"]:
            L.append("C'est un pari sur la volatilité, couvert en Bitcoin : il ne dit rien du sens.")
        else:
            L.append(f"C'est un pari {LEAN.get(o['lean'], LEAN['calm'])}. Il {v['need'][0].lower()}{v['need'][1:]}" + ("" if v["need"].endswith("échéance") else f" le {ov.day(v['exp'], now)}").rstrip(".") + ".")
        L.append(f"Bitcoin au moment du pari : {ov.px(o['index'])}.")
        rec = self.view.bilan() or {}
        past = (rec.get("lean") or {}).get(o["lean"])
        if past and past[0] >= 20 and not o["hedged"]:
            L.append(f"Sur {rec['days']} jours, les gros paris {LEAN.get(o['lean'], LEAN['calm'])} ont gagné {100 * past[1] / past[0]:.0f} fois sur 100.")
        L.append("Une information, pas un signal : un gros pari n'annonce pas la suite à lui seul.")
        return "\n".join(L)

    # ---------- veille d'une grosse échéance, et messages à renvoyer ----------
    def tick(self) -> None:
        """Après chaque lecture du carnet (toutes les 5 minutes)."""
        try:
            if not self.on():
                self.wait.clear()
                return
            now = self.view.desk.now_ms()
            again, self.wait = self.wait, []
            for limit, text in again:
                if now <= limit:
                    self._send(text, limit)
            for e in self.view.echeances().get("list", []):
                if e["usd"] >= EXPIRY_USD and EVE[0] <= e["t"] - now <= EVE[1] and e["t"] not in self.s["exp"]:
                    self.s["exp"].append(e["t"])
                    self._save()
                    self._send(self.expiry_text(e), e["t"] - 6 * HOUR)
        except Exception as e:
            self.errors["alerte options"] = f"{type(e).__name__}: {str(e)[:120]}"

    def expiry_text(self, e: dict) -> str:
        L = ["📅 Grosse échéance d'options demain", f"{when(e['t'])[0].upper()}{when(e['t'])[1:]} (heure de Paris), {ov.money(e['usd'])} d'options sur le Bitcoin se terminent chez Deribit."]
        if e["share"] >= 0.10:
            after = "le Bitcoin sera moins retenu" if e["gamma"] > 0 else "il sera moins poussé dans le sens du mouvement"
            L.append(f"Avec elles part {100 * e['share']:.0f} % de l'effet des vendeurs d'options sur le prix : ensuite, {after}.")
        n, of = ov.optstudy.PAIN[24]
        L.append(f"Le « max pain » est à {ov.px(e['pain'])}. Sur {of} échéances mesurées, le prix ne s'en est rapproché que {n} fois : pile ou face.")
        return "\n".join(L)
