"""Rapports de backtest (JSON) : ceux livres avec le terminal (dossier reports/) et ceux que tu as relances sur tes donnees (data_local/reports/).
Nom des fichiers : backtest_<ACTIF>.json (BTC, SOL, ETH...)."""
from __future__ import annotations
import json
import re
from pathlib import Path

_LABEL = re.compile(r"^(swing|piege|vwap|backtest|strategy|avwap|indicators|rotation|squeeze|pockets|tpo|absorption|flow|div)_([A-Za-z0-9]+)\.json$")
KINDS = ("swing", "piege", "vwap", "div", "flow", "backtest", "strategy", "avwap", "indicators", "rotation", "squeeze", "pockets", "tpo", "absorption")           # absorption : gros ordres encaissés à un bout de la bougie (V72) ; backtest : idees du terminal ; strategy : ta strategie (VWAP / profil de volume) ; avwap : VWAP ancres sur un mouvement d'au moins 5 % ; indicators : valeur des indicateurs (en chaine, macro) sur le prix futur ; rotation : ou va le capital, or ; squeeze : delta, CVD, volume, squeezes ; pockets : importance des poches (confluences, maturite) ; tpo : reperes du profil de marche (V19)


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


def _fr(x) -> str:
    return f"{x:.1f}".replace(".", ",").replace("-", "−")


def _pt(x) -> str:
    """Un ecart en points, en francais : 0.028 -> « 2,8 points »."""
    v = f"{abs(x) * 100:.1f}".replace(".", ",")
    return f"{v} point{'s' if abs(x) >= 0.02 else ''}"


def badge(kind: str, r: dict) -> dict:
    """V69 : ce qu'une etude a donne, en un mot et une phrase, calcule a partir de ses chiffres (page Backtest).
    state : « ok » utile, « mid » a confirmer, « no » rejete."""
    v = r.get("verdict") or {}
    try:
        if kind == "swing":
            return {"state": v["level"], "short": "La règle des idées envoyées sur Telegram."}
        if kind == "piege":
            a, b = (100 * r["rows"][k]["d7"]["avg"] for k in ("long", "short"))
            fr = lambda x: f"{x:+.1f}".replace(".", ",").replace("-", "−")
            return {"state": v["level"], "short": f"Un vent, pas un signal : 7 jours après, {fr(a)} % si les acheteurs sont piégés, {fr(b)} % si ce sont les vendeurs."}
        if kind == "vwap":
            a, b = (r[k]["d14"][r["ages"].index(r["best"]["age"])][0] for k in ("btc", "all"))
            return {"state": v["level"], "short": f"Au-dessus plutôt qu'en dessous : {_fr(a)} points de mieux en 14 jours sur BTC, {_fr(b)} sur 31 cryptos."}
        if kind == "div":
            lv = {k: (r["tfs"].get(k) or {}).get("level") for k in ("1d", "4h", "1h")}
            st = "ok" if "validé" in lv.values() else "mid" if "prometteur" in lv.values() else "no"
            w = r["tfs"]["1d"]["strategy"]["all"]["win"]
            return {"state": st, "short": f"La règle des idées jusqu'à la V71 : {100 * w:.0f} trades gagnants sur 100, avec un objectif lointain."}
        if kind == "flow":
            return {"state": "ok", "short": "Gagne sur des années jamais vues, et mieux que le hasard."} if v.get("validated") else {"state": "no", "short": "Perd sur des années jamais vues."}
        if kind == "backtest":
            if v.get("edge") and v.get("recentEdge"):
                return {"state": "ok", "short": "Gagne encore sur la période récente."}
            if v.get("edge"):
                return {"state": "mid", "short": "Gagnait autrefois, plus sur les dernières années."}
            return {"state": "no", "short": "Pas mieux que des entrées au hasard."}
        if kind in ("strategy", "avwap"):
            if v.get("edge"):
                return {"state": "ok", "short": "Gagne après les frais, y compris sur des années jamais vues."}
            return {"state": "mid", "short": "Un petit avantage, qui s'efface avec le temps."} if v.get("level") == "weak" else {"state": "no", "short": "Presque rien une fois les frais payés, et aucune preuve."}
        if kind == "indicators":
            n, k = (r.get("counts") or {}).get("indicators") or len(r.get("rows") or []), (r.get("counts") or {}).get("informative") or 0
            return {"state": "ok", "short": f"{k} indicateur{'s' if k > 1 else ''} sur {n} annonce{'nt' if k > 1 else ''} vraiment la suite."} if k else {"state": "no", "short": f"Aucun des {n} indicateurs n'annonce la suite mieux que le hasard."}
        if kind == "rotation":
            return {"state": "ok", "short": "Le trajet du capital annonce une partie de la suite."} if v.get("informative") else {"state": "no", "short": "Savoir où va l'argent ne dit pas où ira le prix."}
        if kind == "squeeze":
            head = str(v.get("text") or "").split("À surveiller")[0]
            if not v.get("informative"):
                return {"state": "no", "short": "Rien de mieux que le hasard."}
            return {"state": "ok", "short": "Le flux annonce le sens du prix."} if "rendement du prix" in head else {"state": "ok", "short": "Un volume anormal annonce un gros mouvement, mais pas son sens."}
        if kind == "pockets":
            a, b = r["attraction"][0], r["reaction"][0]
            pull = a["ex"] > 0 and a["t"] >= 3 and a["oos"]["ex"] > 0
            back = b["ex"] > 0 and b["t"] >= 3 and b["oos"]["ex"] > 0
            text = ("Elles attirent le prix" if pull else "Elles n'attirent pas le prix") + (f", mais il y rebondit un peu plus souvent (+{_pt(b['ex'])})." if back and not pull else f" (+{_pt(a['ex'])})." if pull else ".")
            return {"state": "ok" if pull else "mid" if back else "no", "short": text}
        if kind == "tpo":
            net = [x for x in r.get("summary") or [] if x.get("key") == "poor" and x.get("verdict") == "net"]
            m = re.search(r"([\d,]+) % du temps, contre ([\d,]+) %", net[0]["text"]) if net else None
            return {"state": "ok", "short": f"Un sommet ou un creux sans mèche est dépassé ensuite {m.group(1)} fois sur 100, contre {m.group(2)} quand il y a une mèche."} if m else {"state": "no", "short": "Aucun repère ne ressort nettement."}
        if kind == "absorption":
            net = [x for x in r.get("summary") or [] if x.get("verdict") == "net"]
            return {"state": "mid", "short": "Un effet dans certains cas seulement."} if net else {"state": "no", "short": "Le prix ne se retourne pas plus que d'habitude."}
    except (KeyError, TypeError, IndexError, ValueError, AttributeError):
        pass
    return {"state": "mid", "short": ""}                   # rapport incomplet : pas de conclusion inventee


def figure(kind: str, r: dict):
    """V69 : ce qu'il faut dessiner pour comprendre l'etude d'un coup d'oeil, ou None.
    gain : gain moyen par trade, en % du capital pour 1 % risque ; share : [quoi, mesure, reference], en % des cas ; dots : k mesures sur n ;
    move : variation moyenne du prix en 7 jours, en %, a cote de celle d'habitude ; side (V72) : [age du VWAP, ecart au-dessus moins en dessous,
    en points, pour Bitcoin puis pour les 31 cryptos]."""
    text = str((r.get("verdict") or {}).get("text") or "")
    try:
        if kind in ("div", "flow", "strategy", "avwap"):
            m = r["tfs"]["1d"]["strategy"] if kind == "div" else r["strategy"] if kind == "flow" else r["best"]
            return {"form": "gain", "rows": [["Années d'étude", m["is"]["expR"], m["is"]["n"]], ["Années jamais vues", m["oos"]["expR"], m["oos"]["n"]]]}
        if kind == "backtest":
            return {"form": "gain", "rows": [[e["label"].replace("-", " à "), e["expR"], e["n"]] for e in r["terminal"]["eras"]]}
        if kind == "piege":
            R = r["rows"]
            return {"form": "move", "ref": "d'habitude", "base": 100 * R["long"]["d7"]["base"], "rows": [[n, 100 * R[k]["d7"]["avg"], R[k]["n"]] for k, n in (("long", "Acheteurs piégés"), ("short", "Vendeurs piégés"))]}
        if kind == "vwap":
            at = r["ages"].index
            return {"form": "side", "days": 14, "rows": [[n, r["btc"]["d14"][at(a)][0], r["all"]["d14"][at(a)][0]] for a, n in ((1, "1 jour"), (7, "7 jours"), (45, "45 jours"), (180, "6 mois"), (730, "2 ans"))]}
        if kind == "pockets":
            a, b = r["attraction"][0], r["reaction"][0]
            return {"form": "share", "ref": "un niveau au hasard", "rows": [["Touchée dans les 24 h", a["p"] * 100, a["exp"] * 100], ["Rebond au premier contact", b["p"] * 100, b["exp"] * 100]]}
        if kind == "tpo":
            m = re.search(r"([\d,]+) % du temps, contre ([\d,]+) %", next(x["text"] for x in r["summary"] if x.get("key") == "poor"))
            return {"form": "share", "ref": "avec une mèche", "rows": [["Dépassé à la séance suivante"] + [float(v.replace(",", ".")) for v in m.groups()]]}
        if kind == "absorption":
            rows = []
            for x in r["summary"]:
                m = re.search(r"le prix (monte|baisse) ([\d,]+) % du temps, contre ([\d,]+) %", x["text"])
                if m and len(rows) < 2 and m.group(1) not in [q[0] for q in rows]:
                    rows.append([m.group(1)] + [float(v.replace(",", ".")) for v in m.groups()[1:]])
            return {"form": "share", "ref": "après une bougie normale", "rows": [[f"Le prix {k} ensuite", a, b] for k, a, b in rows]} if rows else None
        if kind == "indicators":
            return {"form": "dots", "k": r["counts"]["informative"], "n": r["counts"]["indicators"], "what": "indicateurs"}
        if kind == "rotation":
            return {"form": "dots", "k": r["verdict"]["informative"], "n": int(re.search(r"Sur (\d+) mesures", text).group(1)), "what": "mesures"}
        if kind == "squeeze":
            return {"form": "dots", "k": r["verdict"]["informative"], "n": int(re.search(r"sur (\d+) dépassent", text).group(1)), "what": "mesures"}
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, StopIteration):
        pass
    return None


def brief(dirs, label: str, kind: str):
    """V69 : la conclusion d'une etude et son dessin, sans les tableaux (quelques Ko au lieu de presque 1 Mo)."""
    r = load(dirs, label, kind)
    if not r:
        return None
    p = r.get("period") or {}
    return {"kind": kind, "label": r.get("label") or label, "computedAt": r.get("computedAt"), "period": {"start": p.get("start") or p.get("from"), "end": p.get("end") or p.get("to")},
            "source": r.get("source"), "text": (r.get("verdict") or {}).get("text"), "badge": badge(kind, r), "figure": figure(kind, r)}


def summaries(dirs):
    out = []
    for kind in KINDS:
        for lab, f in _files(dirs, kind).items():
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"kind": kind, "label": lab, "computedAt": r.get("computedAt"), "period": r.get("period"), "verdict": (r.get("verdict") or {}).get("text"),
                        "source": r.get("source"), "own": "data_local" in str(f), "badge": badge(kind, r)})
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


def swing_expect(dirs, symbol: str):
    """V72 : ce que la mesure « sans tricher » attend des idées : part de trades gagnants et résultat moyen par trade après frais. PUMP a trop peu de
    trades mesurés pour être jugé seul : il est comparé à toutes les paires ensemble (indiqué comme tel)."""
    try:
        v = load(dirs, "ALL", "swing")
        s, base = v["views"]["strict"], base_of(symbol).upper()
        own = s["byAsset"].get(base)
        own = own if own and own["n"] >= 30 else None
        solo = (v["chance"].get("alone") or {}).get(base)                 # V74 : ZEC, hors des 31 cryptos, a sa mesure à elle
        if solo and not own:
            return {"label": f"règle réapprise chaque année sur le passé, {base} seule, {solo['years'].replace('-', ' à ')}", "proxy": False, "kind": "swing", "n": solo["n"],
                    "winRate": solo["win"] / 100, "expR": solo["r"], "recent": None}
        c = v["chance"]                                                  # toutes les paires : la moyenne des façons d'apprendre, comme dans les messages et le README
        a, y = own or {"n": c["n"], "win": c["win"] / 100, "expR": c["r"]}, c["years"].replace("-", " à ")
        return {"label": f"règle réapprise chaque année sur le passé, {base if own else 'toutes les paires'}, {y}", "proxy": own is None, "kind": "swing", "n": a["n"], "winRate": a["win"], "expR": a["expR"],
                "recent": None}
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
