"""Rapports de backtest (JSON) : ceux livres avec le terminal (dossier reports/) et ceux que tu as relances sur tes donnees (data_local/reports/).
Nom des fichiers : backtest_<ACTIF>.json (BTC, SOL, ETH...)."""
from __future__ import annotations
import json
import re
from pathlib import Path

_LABEL = re.compile(r"^(backtest|strategy|avwap|indicators|rotation|squeeze|pockets|tpo|absorption|flow|div)_([A-Za-z0-9]+)\.json$")
KINDS = ("div", "flow", "backtest", "strategy", "avwap", "indicators", "rotation", "squeeze", "pockets", "tpo", "absorption")           # absorption : delta fort contre le sens de la bougie (V21) ; backtest : idees du terminal ; strategy : ta strategie (VWAP / profil de volume) ; avwap : VWAP ancres sur un mouvement d'au moins 5 % ; indicators : valeur des indicateurs (en chaine, macro) sur le prix futur ; rotation : ou va le capital, or ; squeeze : delta, CVD, volume, squeezes ; pockets : importance des poches (confluences, maturite) ; tpo : reperes du profil de marche (V19)


def base_of(symbol: str) -> str:
    return symbol[:-4] if symbol.endswith("USDT") else symbol


def _files(dirs, kind: str = "backtest"):
    seen = {}
    for d in dirs:                                   # les dossiers suivants l'emportent (tes propres rapports avant ceux livres)
        d = Path(d)
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            m = _LABEL.match(f.name)
            if m and m.group(1) == kind:
                seen[m.group(2).upper()] = f
    return seen


def load(dirs, label: str, kind: str = "backtest"):
    f = _files(dirs, kind).get(label.upper())
    if not f:
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summaries(dirs):
    out = []
    for kind in KINDS:
        for lab, f in _files(dirs, kind).items():
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"kind": kind, "label": lab, "computedAt": r.get("computedAt"), "period": r.get("period"), "verdict": (r.get("verdict") or {}).get("text"),
                        "source": r.get("source"), "own": "data_local" in str(f)})
    return sorted(out, key=lambda x: (KINDS.index(x["kind"]), x["label"]))


def strategy_summary(dirs, symbol: str, kind: str = "strategy"):
    """Resume du rapport « ta strategie » (kind « strategy ») ou « VWAP ancres sur un mouvement » (kind « avwap ») pour ce symbole (a defaut celui du BTC, indique comme tel)."""
    base = base_of(symbol).upper()
    rep, proxy = load(dirs, base, kind), False
    if rep is None:
        rep, proxy = load(dirs, "BTC", kind), True
    if not rep:
        return None
    b = rep.get("best") or {}
    return {"label": rep.get("label"), "proxy": proxy, "verdict": (rep.get("verdict") or {}).get("text"), "bestName": b.get("name"), "bestCfg": b.get("cfg"),
            "all": b.get("all"), "oos": b.get("oos"), "period": rep.get("period")}


def evidence(dirs, symbol: str):
    """Chiffres qui appuient le filtre de tendance pour ce symbole : son propre rapport sinon celui de BTC (indique comme tel)."""
    base = base_of(symbol).upper()
    rep, proxy = load(dirs, base), False
    if rep is None:
        rep, proxy = load(dirs, "BTC"), True
    if not rep or "trend" not in rep:
        return None
    try:
        a, c = rep["trend"]["aligned"], rep["trend"]["counter"]
        y0 = __import__("time").gmtime(rep["period"]["start"] / 1000).tm_year
        y1 = __import__("time").gmtime(rep["period"]["end"] / 1000).tm_year
        lab = f"{rep['label']} {y0}-{y1}" + (" (rapport BTC : pas encore de rapport pour ce symbole)" if proxy else "")
        return {"label": lab, "aligned": a["expR"], "counter": c["expR"], "n": a["n"], "proxy": proxy}
    except (KeyError, TypeError):
        return None


def div_expect(dirs, symbol: str, tf: str = "1d"):
    """V68 : ce que la mesure des divergences (la strategie envoyee depuis la V32) attend de l'unite de temps envoyee : part de trades gagnants et
    resultat moyen par trade apres frais, sur tout l'historique et sur la periode de test. Une paire absente de la mesure (PUMP) est comparee aux trois
    paires mesurees ensemble (indique comme tel)."""
    try:
        t = load(dirs, "ALL", "div")["tfs"][tf]["strategy"]
        base = base_of(symbol).upper()
        own = t["byAsset"].get(base)
        a = own or t
        return {"label": f"divergences en journalier, {base if own else 'SOL, BTC et ETH ensemble'}, depuis 2022", "proxy": own is None, "kind": "div", "n": a["all"]["n"],
                "winRate": a["all"]["win"], "expR": a["all"]["expR"],
                "recent": {"label": "période de test", "n": a["oos"]["n"], "winRate": a["oos"]["win"], "expR": a["oos"]["expR"]}}
    except (KeyError, TypeError):
        return None


def terminal_expect(dirs, symbol: str):
    """Ce que le backtest attendait des idees du terminal (regle actuelle) pour ce symbole : part d'idees gagnantes et resultat moyen
    par idee apres frais, sur tout l'historique et sur la periode la plus recente. Rapport du BTC a defaut (indique comme tel)."""
    base = base_of(symbol).upper()
    rep, proxy = load(dirs, base), False
    if rep is None:
        rep, proxy = load(dirs, "BTC"), True
    try:
        t = rep["terminal"]
        a = t["all"]
        y0 = __import__("time").gmtime(rep["period"]["start"] / 1000).tm_year
        y1 = __import__("time").gmtime(rep["period"]["end"] / 1000).tm_year
        last = (t.get("eras") or [None])[-1]
        return {"label": f"{rep['label']} {y0}-{y1}", "proxy": proxy, "n": a["n"], "winRate": a["winRate"], "expR": a["expR"],
                "recent": {"label": last["label"], "n": last["n"], "winRate": last["winRate"], "expR": last["expR"]} if last else None}
    except (KeyError, TypeError, IndexError):
        return None
