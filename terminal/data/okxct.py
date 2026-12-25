"""V74 · Taille d'un contrat perpétuel OKX, en pièces. OKX donne ses carnets en contrats : sans cette taille, un mur de 10 ZEC et un mur de 100 ZEC ont
le même air. Les quatre premières paires sont connues ; pour toute autre, la taille est demandée une fois à OKX (adresse publique, sans clé). Tant qu'elle
n'est pas connue, le carnet d'OKX n'est pas montré pour cette paire : jusqu'à la V73, elle était supposée égale à 1, ce qui pouvait fausser dix fois."""
from __future__ import annotations

import threading

URL = "https://www.okx.com/api/v5/public/instruments?instType=SWAP&instId={}-USDT-SWAP"
KNOWN = {"BTC": 0.01, "ETH": 0.1, "SOL": 1.0, "PUMP": 1000.0}
AGAIN = (5.0, 30.0, 120.0, 600.0)                 # secondes avant un nouvel essai ; ensuite toutes les heures
_got = dict(KNOWN)


def size(base: str):
    """Pièces par contrat ; None tant qu'on ne sait pas."""
    return _got.get(base.upper())


def ask(base: str, fetch) -> bool:
    """Demande la taille d'une paire ; True quand la réponse est définitive (taille trouvée, ou paire absente d'OKX)."""
    d = fetch(URL.format(base.upper()), timeout=15)
    rows = d.get("data") if isinstance(d, dict) else None
    if not rows:
        return str(d.get("code")) in ("0", "51001") if isinstance(d, dict) else False      # 51001 : OKX ne connaît pas cette paire
    x = rows[0]
    v = float(x.get("ctVal") or 0) * float(x.get("ctMult") or 1)
    if v > 0 and str(x.get("ctValCcy") or base).upper() == base.upper():
        _got[base.upper()] = v
    return True


def learn(bases, fetch, stop: threading.Event):
    """Fil de fond : demande ce qui manque, et s'arrête quand tout est su. Rend le fil, ou None s'il n'y a rien à demander."""
    todo = [b.upper() for b in bases if b.upper() not in _got]
    if not todo:
        return None

    def run():
        k = 0
        while todo and not stop.is_set():
            for b in list(todo):
                try:
                    if ask(b, fetch):
                        todo.remove(b)
                except Exception:                                         # réseau absent, réponse illisible : au prochain tour
                    pass
            if todo:
                stop.wait(AGAIN[k] if k < len(AGAIN) else 3600.0)
                k += 1
    t = threading.Thread(target=run, daemon=True, name="okx-contrats")
    t.start()
    return t
