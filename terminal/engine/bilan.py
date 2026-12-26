"""V76 : page « Mes trades », la lecture : ce qu'il faut retenir de chaque trade, le bilan d'une période, et ce qui se change. Tout est mesuré sur les trades
de la personne (engine/compte.py) ; rien n'est dit d'un groupe trop petit, et une différence doit se retrouver dans les deux moitiés de l'historique."""
from __future__ import annotations

import time
from collections import defaultdict

from engine import compte as cp

HOUR, DAY = cp.HOUR, cp.DAY
SHORT = {"liq": "liquidé", "stop": "stop", "tp": "objectif", "main": "à la main", None: ""}


def fr(x: float, d: int = 1) -> str:
    s = f"{abs(round(x, d)):,.{d}f}".replace(",", "\u202f").replace(".", ",")
    return s


def pc(x: float, sign: bool = True) -> str:
    d = 1 if abs(x) < 99.95 else 0
    r = round(x, d)
    return ("+" if r > 0 else "−" if r < 0 else "") * sign + fr(x, d) + "\u00a0%"


def usd(x: float, sign: bool = True) -> str:
    d = 0 if abs(x) >= 9.95 else 2
    r = round(x, d)
    return ("+" if r > 0 else "−" if r < 0 else "") * sign + fr(x, d) + "\u00a0$"


def span(ms: float) -> str:
    m = ms / 60_000
    if m < 90:
        return f"{max(1, round(m))} min"
    h = m / 60
    return f"{round(h)} h" if h < 36 else f"{round(h / 24)} jours"


def median(L: list):
    L = sorted(L)
    n = len(L)
    return None if not n else L[n // 2] if n % 2 else (L[n // 2 - 1] + L[n // 2]) / 2


def mean(L: list) -> float:
    return sum(L) / len(L) if L else 0.0


def name(coin: str) -> str:
    """BTC ; xyz:TSLA -> TSLA."""
    return coin.split(":")[-1]


def closed(T: list) -> list:
    """Trades fermés dont on connaît le résultat, dans l'ordre des fermetures."""
    return sorted((t for t in T if t.t1 and not t.lost and t.usd > 0), key=lambda t: t.t1)


def whole(T: list) -> list:
    """Ceux dont on connaît aussi le début."""
    return [t for t in closed(T) if not t.cut]


# ---------- comment il s'est fermé, avec quel stop ----------
def ended(t, orders: dict):
    """liq, stop, tp, main ; None : la bourse ne donne plus cet ordre."""
    if t.liq:
        return "liq"
    kinds = [orders[o[3]][1] for o in t.outs if o[3] in orders]
    if not kinds:
        return None
    last = kinds[-1]
    return "stop" if "Stop" in last else "tp" if "Take" in last else "main"


def stop_of(t, orders: dict, since: int, now: int):
    """Le premier stop posé pour ce trade : son écart à l'entrée moyenne en % (négatif : déjà en gain). False : aucun. None : pas connu (ordres trop anciens)."""
    end, L = t.t1 or now, []
    for coin, kind, px, put, done, _state, shuts in orders.values():
        if coin == t.coin and shuts and px and "Stop" in kind and put <= end and (not done or done >= t.t0) and put >= t.t0 - DAY:
            L.append((put, px))
    if L:
        return (t.entry - min(L)[1]) / t.entry * 100 * t.side
    return False if since and since <= t.t0 else None


# ---------- le commentaire d'un trade ----------
class Habits:
    """Ce qui est habituel pour cette personne : la taille d'un résultat, la durée de ses gagnants. Sert d'échelle aux commentaires."""

    def __init__(self, T: list):
        W = whole(T)
        self.move = max(0.3, median([abs(t.pct) for t in W]) or 1.0) if len(W) >= 5 else 1.0
        win = [t.t1 - t.t0 for t in W if t.net > 0]
        self.win = median(win) if len(win) >= 5 else None


def comment(t, p: dict, end, stop, h: Habits) -> tuple:
    """(ce qui s'est passé, ce qui se change ou ""). p : engine/compte.path ; end : ended ; stop : stop_of."""
    out, tip, r, m = [], "", t.pct, h.move
    hi, lo, ab, aw = p.get("hi"), p.get("lo"), p.get("ab"), p.get("aw")
    cost = t.fees - t.funding
    flat = abs(r) < max(0.1, 0.12 * m)                                    # ni gain ni perte
    late = max((o[0] for o in t.ins), default=0)                          # dernière entrée : après elle, l'entrée moyenne ne bouge plus
    back = abs(t.entry / t.exit - 1) * 100 if t.exit else None            # chemin à refaire pour revenir à l'entrée
    if t.net < 0 < t.pnl:
        return (f"Le prix t'a donné raison ({usd(t.pnl)}), mais les frais et le funding ({usd(-cost)}) ont tout pris.", "Vise un mouvement plus grand que tes frais" + (", ou entre et sors avec des ordres limites." if t.market else "."))
    if t.net < 0:
        if end == "liq":
            out.append(f"Fermé de force par la bourse : {pc(r)} de la position.")
            tip = "Pose un stop avant le prix de liquidation : la perte est plus petite, et c'est toi qui décides."
        elif hi is not None and hi >= max(m, 0.5) and hi >= 0.5 * abs(r):
            out.append(f"Il gagnait jusqu'à {pc(hi)}, puis il a fini à {pc(r)}.")
            if (p.get("th") or 0) >= late:
                tip = "Une fois ce gain atteint, un stop remonté à ton entrée l'aurait fermé près de zéro."
        elif t.down:
            first = t.ins[0]
            alone = first[2] * (t.exit - first[1]) * t.side if t.exit else None
            out.append(f"Tu as renforcé {t.down} fois pendant qu'il perdait.")
            if alone is not None and alone > t.pnl * 0.7:
                out.append(f"Avec ta première mise seule : {usd(alone)} au lieu de {usd(t.pnl)}.")
            tip = "Ne renforce que si le trade est déjà en gain."
        elif end == "stop":
            out.append(f"Ton stop a coupé à {pc(r)}.")
            if ab is not None and back is not None and ab >= back:
                out.append("Ensuite, le prix est repassé par ton entrée.")
                tip = "Le stop était peut-être trop près : mets-le plus loin, avec une taille plus petite."
            elif aw is not None and aw <= -max(back or 0, m):
                out.append(f"Il t'a bien servi : le prix a encore fait {pc(aw)} contre toi.")
        elif lo is not None and lo <= 2 * r and lo <= -m:
            out.append(f"Il est descendu jusqu'à {pc(lo)}, et tu es sorti à {pc(r)}.")
        elif hi is not None and hi < min(0.15 * abs(r), 0.4 * m):
            out.append(f"Il n'a presque jamais été en gain, et finit à {pc(r)}.")
            tip = "L'entrée était trop tôt ou à contre-sens : attends que le prix parte dans ton sens."
        else:
            out.append("Sorti à l'équilibre." if flat else f"Perte de {pc(r, False)} coupée{' à la main' if end == 'main' else ''}.")
        if h.win and t.t1 - t.t0 >= max(2.5 * h.win, DAY) and end != "stop" and len(out) < 2:
            out.append(f"Gardé {span(t.t1 - t.t0)}, quand tes gagnants durent {span(h.win)}.")
            tip = tip or "Si rien ne se passe dans tes délais habituels, sors."
        if stop is False and abs(r) >= 1.5 * m and end != "liq" and len(out) < 2:
            out.append("Aucun stop n'était posé.")
            tip = tip or "Pose le stop en même temps que l'entrée."
    else:
        share = r / hi if hi else None
        if end == "tp":
            out.append(f"Ton objectif a été touché : {pc(r)}.")
        elif share is not None and hi >= m and share < 0.4:
            out.append(f"Il est monté jusqu'à {pc(hi)}, tu en as gardé {pc(r)}.")
            tip = "Sors en deux fois : la moitié à ton premier objectif, le reste avec un stop qui suit le prix."
        elif share is not None and hi >= 0.5 * m and share >= 0.75 and aw is not None and aw <= -max(back or 0, m) and ab < abs(aw):
            out.append(f"Bien sorti : {pc(r)}. Ensuite, le prix est reparti de {pc(aw, False)} contre toi.")
        elif share is not None and hi >= 0.5 * m and share >= 0.75 and not flat:
            out.append(f"Gain de {pc(r, False)}, pris à {round(min(share, 1) * 100)}\u00a0% du meilleur moment.")
        else:
            out.append("Sorti à l'équilibre." if flat else f"Gain de {pc(r, False)}.")
        if lo is not None and lo <= -max(r, m):
            out.append(f"Il a d'abord perdu jusqu'à {pc(lo)}.")
            tip = tip or ("Il a tenu, mais tu risquais plus que ce que tu as gagné." if not stop else "")
        elif ab is not None and ab >= max(2 * back, m) and not tip:
            out.append(f"Après ta sortie, le prix a encore avancé de {pc(ab, False)} dans ton sens.")
            tip = "Garde une petite partie, avec un stop à ton entrée, pour profiter de la suite."
        elif t.down and len(out) < 2:
            out.append(f"Tu as renforcé {t.down} fois pendant qu'il perdait : ça a marché cette fois.")
        if len(out) < 2 and not flat and t.pnl > 0 and cost >= 0.3 * t.pnl:
            out.append(f"Frais et funding ont pris {round(cost / t.pnl * 100)}\u00a0% du gain.")
    if t.cut:
        out.append("Le début de ce trade est plus ancien que l'historique lu.")
    return " ".join(out[:3]), tip


# ---------- le bilan ----------
def total(L: list) -> dict:
    """Résultat d'une liste de trades fermés."""
    W, X = [t for t in L if t.net > 0], [t for t in L if t.net <= 0]
    run = peak = dd = 0.0
    for t in sorted(L, key=lambda t: t.t1):
        run += t.net
        peak = max(peak, run)
        dd = max(dd, peak - run)
    return {"n": len(L), "w": len(W), "net": run, "rate": len(W) / len(L) * 100 if L else None, "dd": dd, "gain": sum(t.net for t in W), "loss": sum(t.net for t in X),
            "avgW": mean([t.net for t in W]) if W else None, "avgL": mean([t.net for t in X]) if X else None, "pctW": mean([t.pct for t in W]) if W else None, "pctL": mean([t.pct for t in X]) if X else None,
            "fees": sum(t.fees for t in L), "funding": sum(t.funding for t in L), "pnl": sum(t.pnl for t in L), "held": median([t.t1 - t.t0 for t in L if not t.cut])}


# ---------- la page ----------
HELD = ((HOUR, "Moins d'1 h"), (DAY, "1 h à 1 jour"), (7 * DAY, "1 à 7 jours"), (float("inf"), "Plus de 7 jours"))
PERIODS = {"30": 30, "90": 90, "365": 365}
ROWS, POINTS = 400, 400                  # trades envoyés à la page ; points de la courbe


def held(t) -> int:
    d = t.t1 - t.t0
    return next(i for i, (top, _) in enumerate(HELD) if d < top)


def parts(L: list, key, names) -> list:
    """Le résultat par groupe : [{label, n, w, net}]."""
    by = defaultdict(list)
    for t in L:
        by[key(t)].append(t)
    return [{"k": k, "label": label, "n": len(by[k]), "w": sum(1 for t in by[k] if t.net > 0), "net": round(sum(t.net for t in by[k]), 2)} for k, label in names if k in by]


def with_idea(t, ideas: list) -> bool:
    """Le terminal avait envoyé une idée dans ce sens, sur cette paire, dans les trois jours d'avant."""
    return any(c == t.coin and s == t.side and 0 <= t.t0 - at <= 3 * DAY for c, s, at in ideas)


def row(t, p: dict, orders: dict, since: int, h: Habits, now: int, ideas: list) -> dict:
    end, stop = ended(t, orders) if t.t1 else None, stop_of(t, orders, since, now)
    txt, tip = comment(t, p, end, stop, h)
    r = lambda x, d=6: None if x is None else float(f"{x:.{d}g}")
    return {"id": t.id, "coin": t.coin, "name": name(t.coin), "side": t.side, "t0": t.t0, "t1": t.t1, "entry": r(t.entry), "exit": r(t.exit), "usd": round(t.usd, 2), "net": round(t.net, 2),
            "pct": round(t.pct, 3), "pnl": round(t.pnl, 2), "fees": round(t.fees, 2), "funding": round(t.funding, 2), "hi": p.get("hi"), "lo": p.get("lo"), "after": p.get("ab"), "end": SHORT[end],
            "stop": round(stop, 2) if isinstance(stop, float) else stop, "down": t.down, "ins": len(t.ins), "outs": len(t.outs), "cut": t.cut, "idea": with_idea(t, ideas), "txt": txt, "tip": tip}


def live(t, o: dict, trig, p: dict, h: Habits, now: int) -> dict:
    """Une position ouverte. o : ce que dit la bourse ; trig : [(prix, stop ou tp)] posés, None s'ils ne sont pas lus."""
    side, mark, entry, liq = (1 if o["q"] > 0 else -1), o["mark"], o["entry"], o["liq"]
    size = abs(o["q"]) * entry
    net = (o["pnl"] or 0.0) + o["funding"]
    pct = net / size * 100
    away = lambda px: (mark / px - 1) * 100 * side if mark and px else None    # chemin que le prix peut encore faire avant ce niveau (positif)
    stops = sorted((x for x, k in trig or () if k == "stop"), reverse=side > 0)
    goals = sorted((x for x, k in trig or () if k == "tp"), reverse=side < 0)
    stop, goal = stops[0] if stops else None, goals[0] if goals else None
    txt, tip, hi = [], "", (p or {}).get("hi")
    far = abs((liq / mark - 1) * 100) if liq and mark else None
    if trig is not None and stop is None:
        txt.append("Aucun stop posé." + (f" La bourse ferme de force à {fr(far)}\u00a0% d'ici." if far is not None and far < 60 else ""))
        tip = "Pose un stop : sans lui, une nuit agitée décide à ta place."
    elif stop is not None and liq and (stop - liq) * side <= 0:
        txt.append("Ton stop est au-delà du prix de liquidation : la bourse fermera avant lui.")
        tip = "Rapproche le stop, ou baisse le levier."
    elif stop is not None and (stop - entry) * side >= 0:
        txt.append("Ton stop est au-dessus de ton entrée : ce trade ne peut presque plus perdre." if side > 0 else "Ton stop est sous ton entrée : ce trade ne peut presque plus perdre.")
    elif stop is not None:
        txt.append(f"Si le stop est touché : {usd(abs(o['q']) * (stop - entry) * side)}.")
    if far is not None and far < 8 and stop is None:
        tip = "La liquidation est proche : pose un stop avant elle, ou allège."
    if hi is not None and hi >= max(h.move, 1.0) and pct < 0.4 * hi:
        txt.append(f"Il gagnait jusqu'à {pc(hi)}.")
        tip = tip or "Remonte le stop à ton entrée pour ne plus rien perdre dessus."
    elif t is not None and h.win and pct < 0 and now - t.t0 >= max(2.5 * h.win, DAY):
        txt.append(f"Ouvert depuis {span(now - t.t0)}, quand tes gagnants durent {span(h.win)}.")
        tip = tip or "S'il ne va nulle part, sortir libère ton argent pour une meilleure entrée."
    return {"coin": o["coin"], "name": name(o["coin"]), "side": side, "entry": entry, "mark": mark, "liq": liq, "stop": stop, "goal": goal, "lev": o["lev"], "usd": round(size, 2), "net": round(net, 2), "pct": round(pct, 3),
            "funding": round(o["funding"], 2), "t0": t.t0 if t is not None and not t.cut else None, "hi": hi, "lo": (p or {}).get("lo"), "away": {"stop": away(stop), "liq": away(liq)}, "txt": " ".join(txt), "tip": tip}


def page(T: list, now: int, paths: dict, orders: dict, since: int = 0, opens: dict = None, trig=None, now_paths: dict = None, ideas: list = (), period: str = "", coin: str = "") -> dict:
    """Tout ce que la page montre, pour une période (30, 90, 365 jours, ou tout) et une paire (ou toutes)."""
    from engine.conseils import advice
    A, h = closed(T), Habits(T)
    cut = now - PERIODS[period] * DAY if period in PERIODS else 0
    names = defaultdict(int)
    for t in A:
        if t.t1 >= cut:
            names[t.coin] += 1
    L = [t for t in A if t.t1 >= cut and (not coin or t.coin == coin)]
    s = total(L)
    run, curve = 0.0, []
    for t in L:
        run += t.net
        curve.append([t.t1, round(run, 2), t.id])
    if len(curve) > POINTS:                                               # le premier et le dernier points restent
        k = (len(curve) - 1) / (POINTS - 1)
        curve = [curve[round(i * k)] for i in range(POINTS)]
    byc = sorted(parts(L, lambda t: t.coin, [(c, name(c)) for c in names]), key=lambda x: -abs(x["net"]))
    if len(byc) > 8:
        rest = byc[7:]
        byc = byc[:7] + [{"k": "", "label": f"{len(rest)} autres", "n": sum(x["n"] for x in rest), "w": sum(x["w"] for x in rest), "net": round(sum(x["net"] for x in rest), 2)}]
    W, months = [t for t in L if not t.cut], defaultdict(lambda: [0.0, 0])
    for t in L:                                                           # mois de fermeture, à l'heure du PC
        k = time.strftime("%Y-%m", time.localtime(t.t1 / 1000))
        months[k][0] += t.net
        months[k][1] += 1
    hows = parts([t for t in L if ended(t, orders)], lambda t: ended(t, orders), [("tp", "Objectif touché"), ("main", "Fermé à la main"), ("stop", "Stop touché"), ("liq", "Liquidé")])
    side = parts(L, lambda t: t.side, [(1, "Achats"), (-1, "Ventes")])
    idea = parts(L, lambda t: with_idea(t, ideas), [(True, "Avec une idée du terminal"), (False, "Sans")]) if ideas else []
    tid = {t.coin: t for t in T if t.t1 is None}
    now_paths = now_paths or {}
    O = [live(tid.get(c), {**o, "coin": c}, trig.get(c, []) if trig is not None else None, (now_paths.get(tid[c].id) or (0, None))[1] if c in tid else None, h, now) for c, o in (opens or {}).items()]
    O.sort(key=lambda x: -x["usd"])
    R = [row(t, paths.get(t.id) or {}, orders, since, h, now, ideas) for t in reversed(L[-ROWS:])]
    r2 = lambda x: None if x is None else round(x, 3)
    return {"coins": [[c, name(c), n] for c, n in sorted(names.items(), key=lambda x: (-x[1], x[0]))], "all": len(A), "sum": {k: r2(v) for k, v in s.items()}, "curve": curve, "byCoin": byc, "bySide": side,
            "byMonth": [[k, round(v, 2), n] for k, (v, n) in sorted(months.items())[-24:]], "byHeld": parts(W, held, [(i, x[1]) for i, x in enumerate(HELD)]), "byEnd": hows, "byIdea": idea if len(idea) > 1 else [], "advice": advice(L, paths), "open": O, "trades": R, "more": max(0, len(L) - ROWS)}
