"""Fiches du journal telles que les versions 24 à 71 les écrivaient. Le terminal n'en crée plus (V72), mais le journal de la personne en contient : leur
suivi, leur récit et leurs statistiques doivent rester justes. Ce module sert aux tests, il n'en contient aucun."""
from __future__ import annotations

from alerts.trades import RECORD_V, plan_end, signal_t, solo
from engine import flowstrat as fs

H = 3_600_000
M5 = 300_000
MON = 1_759_104_000_000 + 12 * H              # lundi 29 septembre 2025, 12:00 UTC


class Phone:
    """Faux Telegram : garde ce qu'il reçoit ; « down » : raison du refus (None : tout passe) ; « limit » : messages acceptés avant de refuser."""

    def __init__(self):
        self.sent, self.photos, self.tries, self.down, self.limit = [], [], 0, None, None

    def _take(self) -> bool:
        self.tries += 1
        if self.down and (self.limit is None or self.limit <= 0):
            return False
        if self.limit is not None:
            self.limit -= 1
        return True

    def send(self, text):
        if not self._take():
            return False, self.down
        self.sent.append(text)
        return True, "envoye"

    def send_photo(self, png, caption):
        if not self._take():
            return False, self.down
        self.photos.append((png, caption))
        self.sent.append(caption)
        return True, "envoye"


def idea(sym="BTCUSDT", side="long", score=80.0, entry=100.0, stop=98.0, tp1=104.0, tp2=108.0, key=None, kind="rebond", etype="limite", atr=1.0, **kw):
    """Idée de l'ancien moteur (deux objectifs, au plus 7 jours de suivi)."""
    risk = abs(entry - stop)
    return {"symbol": sym, "side": side, "kind": kind, "score": score, "entry": entry, "entryType": etype, "stop": stop, "tp1": tp1, "tp2": tp2, "rr1": abs(tp1 - entry) / risk,
            "rr2": abs(tp2 - entry) / risk if tp2 else None, "atr": atr, "validHours": 48, "zone": {"lo": 99.9, "hi": 100.0, "mid": 99.95, "side": "below"},
            "key": key or f"{sym}-{side}-{entry}", "title": f"{sym} : ACHAT", **kw}


def divergence(side="long", t=0, price=100.0, risk=2.0, sym="BTCUSDT", tf="1d"):
    """Idée des versions 32 à 71 : divergence journalière, stop derrière la bougie, un seul objectif à 3 fois le risque, 10 jours au plus."""
    d = 1 if side == "long" else -1
    stop, tp, _ = fs.geometry(d, price, 2.0, price + risk, price - risk, [], [])
    tp = price + d * 3 * abs(price - stop)
    return idea(sym, side, 85.0, price, stop, tp, None, f"{sym}{side}{tf}{t}", "divergence", "marché", 2.0, tf=tf, signalT=t, sigPx=price, validHours=fs.TF_H[tf],
                zone={"lo": price, "hi": price}, title=f"{sym} : {'ACHAT' if d > 0 else 'VENTE'} · divergence en journalier")


def record(i: dict, now: int, **kw) -> dict:
    """La fiche écrite au moment de l'envoi."""
    market = i["entryType"] == "marché"
    rec = {"id": f"{i['symbol']}-{now}", **{k: i[k] for k in ("key", "symbol", "side", "kind", "score", "entry", "entryType", "stop", "tp1", "tp2", "rr1", "rr2", "atr", "zone", "title", "validHours")},
           "created": now, "validUntil": now + i["validHours"] * H, "status": "active" if market else "pending", "result": None, "checked": now, "filledAt": now if market else None,
           "closedAt": None, "n": 1, "v": 2, "px0": i.get("price"), "align": None, "comps": [], "warn": [], "lev": 10, "sent": True, "text": f"Idée de trade 1/5 · {i['title']}"}
    if solo(i):
        rec.update(v=RECORD_V, tf=i["tf"], signalT=i["signalT"], sigPx=i["sigPx"], seen=True)
        rec["signalT"] = signal_t(rec)
        rec["until"] = plan_end(rec)
    return {**rec, **kw}


def put(desk, i: dict, now: int, **kw) -> dict:
    """Ajoute au journal une idée d'une ancienne version, comme si elle venait de partir."""
    tr = record(i, now, **kw)
    desk.trades.append(tr)
    desk._save()
    return tr
