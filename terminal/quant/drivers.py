"""V66 : comptant contre perpétuels, à court terme : qui achète, qui vend, et surtout QUI PORTE LE PRIX (5 min, 15 min, 1 h, 4 h).

Entrées (minute par minute, en dollars exacts : entiers de 10^-16 $, voir quant.flow) :
  - Binance comptant et perpétuel de la paire : barres exactes du moteur (transaction par transaction, contrôlées contre les bougies
    officielles et rechargées d'elles au démarrage) ;
  - les autres bourses lues en direct : Coinbase, Bitstamp, Bybit et OKX (comptant et perpétuels), pour le BTC et le SOL.
« Entrées » du comptant = achats au marché (l'acheteur paie le prix des vendeurs affichés) ; « sorties » = ventes au marché.

Qui porte le prix : sur les minutes fermées de la fenêtre, régression de la variation du prix (minute par minute) sur le flux net du
comptant et sur celui des perpétuels (coefficients standardisés). La part du mouvement expliquée par chaque marché est ce qu'il ajoute
au R², en moyenne selon qu'il est compté le premier ou le second (mesure de Shapley, dite aussi LMG), divisée par la somme des deux.
V70 : elle remplace la mesure de Pratt, qui tombait à zéro dès que les deux marchés achetaient ensemble (« 0 % / 100 % » au lieu de
12 % / 88 %) ; et un marché qui vend pendant que le prix monte ne compte plus comme s'il le portait. C'est une
mesure d'INFLUENCE sur le prix, pas de volume : les perpétuels échangent presque toujours bien plus que le comptant, mais ce n'est pas
pour autant eux qui font bouger le prix.
Deux contrôles indépendants :
  - l'écart de prix perpétuel / comptant (même bourse) : quand le levier tire, les perpétuels prennent de l'avance sur le comptant (l'écart
    grandit dans le sens du mouvement) ; quand le comptant tire, c'est lui qui mène (l'écart se réduit ou s'inverse) ;
  - la prime Coinbase (Coinbase contre le comptant Binance) : sa variation mesure la demande au comptant des acheteurs américains.
Les sommes se font en entiers exacts ; la régression, les corrélations et les écarts en points de base sont des statistiques en virgule
flottante (affichage et lecture). Module PUR : aucune lecture réseau."""
from __future__ import annotations
import math

from .flow import BUYQ, C, N, QUNIT, SELLQ, UNIT

MIN = 60_000
SPOT_VENUES = ("coinbase", "bitstamp", "bybit_spot", "okx_spot")
PERP_VENUES = ("bybit_perp", "okx_perp")
NAMES = {"binance_spot": "Binance", "binance_perp": "Binance", "coinbase": "Coinbase", "bitstamp": "Bitstamp", "bybit_spot": "Bybit",
         "okx_spot": "OKX", "bybit_perp": "Bybit", "okx_perp": "OKX"}
WINDOWS = (("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240))
LEAD_WINDOWS = ("15m", "1h", "4h")        # 5 minutes : trop peu de points pour une régression
SPAN = 300                                # minutes lues : 4 heures + l'heure d'avant
BUCKET = 5                                # minutes par barre de la frise
MIN_POINTS = 10                           # régression : au moins 10 minutes avec un prix avant et après
R2_MIN = 0.08                             # en dessous, les flux n'expliquent presque rien du prix : pas de « moteur »
LEAD_CUT = 0.6                            # au moins 60 % du mouvement expliqué : ce marché porte le prix (sinon : les deux)
MOVE_MIN = 0.0005                         # 0,05 % : en dessous, le prix n'a pas bougé (5 minutes)
MOVE_BY = {5: 0.0005, 15: 0.0008, 60: 0.0015, 240: 0.003}   # seuil du « prix plat » selon la longueur de la fenêtre (minutes)
BASIS_MIN = 0.5                           # 0,5 point de base : en dessous, l'écart perpétuel / comptant n'a pas bougé
PRICE_SOURCES = ("binance_perp", "bybit_perp", "okx_perp", "binance_spot", "coinbase")
BASIS_PAIRS = (("binance_perp", "binance_spot"), ("bybit_perp", "bybit_spot"), ("okx_perp", "okx_spot"))


def _bar(src, t):
    b = src.bars.get(t) if src is not None else None
    return b if b is not None and b[N] > 0 else None


def _corr(x: list, y: list):
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sxx * syy)


def lead(r: list, s: list, p: list) -> dict | None:
    """Part du mouvement du prix expliquée par le flux net du comptant (s) et des perpétuels (p), minute par minute.
    None : pas assez de minutes, ou une série sans variation."""
    if len(r) < MIN_POINTS:
        return None
    rs, rp, sp = _corr(r, s), _corr(r, p), _corr(s, p)
    if rs is None or rp is None:                    # un marché sans flux (ou un prix immobile) : on ne compare pas
        return None
    ps, pp = max(0.0, rs) ** 2, max(0.0, rp) ** 2       # ce que chaque marché explique seul ; rien s'il va contre le prix
    if sp is None or 1 - sp * sp < 1e-6:          # flux identiques : régression impossible, corrélations simples
        bs, bp, r2 = rs, rp, max(ps, pp)
    else:
        d = 1 - sp * sp
        bs, bp = (rs - rp * sp) / d, (rp - rs * sp) / d
        r2 = max(ps, pp, min(1.0, bs * rs + bp * rp)) if ps and pp else max(ps, pp)
    cs, cp = (ps + r2 - pp) / 2, (pp + r2 - ps) / 2     # moyenne des deux ordres : jamais négatif, et la somme fait le R²
    tot = cs + cp
    return {"n": len(r), "r2": r2, "corrSpot": rs, "corrPerp": rp, "corrFlows": sp, "betaSpot": bs, "betaPerp": bp,
            "spot": cs / tot if tot > 0 else None, "perp": cp / tot if tot > 0 else None}


def _sign(v, eps=0.0) -> int:
    return 1 if v > eps else -1 if v < -eps else 0


def read(move, ld, basis, spot_net: float, perp_net: float, move_min: float = MOVE_MIN) -> dict:
    """Lecture d'une fenêtre : moteur du prix (comptant, perpétuels, les deux, aucun), sens, contrôle par l'écart perpétuel / comptant.
    `move_min` : variation en dessous de laquelle le prix est dit plat (plus large sur une heure ou quatre que sur 15 minutes)."""
    up = _sign(move or 0.0, move_min)
    if ld is None:
        driver, why = "none", "pas encore assez de minutes pour mesurer qui mène"
    elif ld.get("spot") is None or ld["r2"] < R2_MIN:
        driver, why = "none", f"les flux expliquent peu le prix (R² {ld['r2'] * 100:.0f} %)"
    else:
        driver = "spot" if ld["spot"] >= LEAD_CUT else "perp" if ld["spot"] <= 1 - LEAD_CUT else "both"
        why = f"comptant {ld['spot'] * 100:.0f} % du mouvement expliqué, perpétuels {ld['perp'] * 100:.0f} % (R² {ld['r2'] * 100:.0f} %)"
    says = None
    if basis is not None and up and abs(basis["chg"]) >= BASIS_MIN:
        says = "perp" if _sign(basis["chg"]) == up else "spot"   # les perpétuels prennent de l'avance dans le sens du mouvement : le levier tire
    who = {"spot": "le comptant", "perp": "les perpétuels", "both": "les deux marchés"}
    if ld is None:                                    # rien de mesuré : on ne prétend pas qu'il n'y a « pas de moteur »
        label = ("Hausse" if up > 0 else "Baisse" if up < 0 else "Prix plat") + " · qui mène : mesure en cours"
        tone = ""
    elif not up:
        label = "Prix plat" + (f" : {who[driver]} domine{'nt' if driver != 'spot' else ''} les flux" if driver != "none" else "")
        tone = ""
    elif driver == "none":
        label = ("Hausse" if up > 0 else "Baisse") + " sans moteur net"
        tone = "Les flux au marché expliquent mal ce mouvement : souvent le carnet qui se vide, des stops ou des liquidations."
    else:
        label = ("Hausse" if up > 0 else "Baisse") + " portée par " + who[driver]
        tone = {("spot", 1): "De l'argent réel achète : le mouvement est plus solide.",
                ("spot", -1): "De l'argent réel vend : pression de fond, pas seulement du levier.",
                ("perp", 1): "Le levier tire le prix : plus fragile tant que le comptant ne suit pas (risque de purge des longs).",
                ("perp", -1): "Le levier pousse à la baisse : si le comptant ne suit pas, les shorts devront racheter.",
                ("both", 1): "Comptant et levier achètent ensemble : conviction forte.",
                ("both", -1): "Comptant et levier vendent ensemble : conviction vendeuse forte."}[(driver, up)]
    check = None
    if says is not None and driver in ("spot", "perp", "both"):
        check = ("l'écart perpétuel / comptant le confirme" if says == driver else
                 f"l'écart perpétuel / comptant montre plutôt {who[says]}" if driver != "both" else f"l'écart perpétuel / comptant penche pour {who[says]}")
    return {"driver": driver, "dir": up, "label": label, "tone": tone, "why": why, "basisSays": says, "check": check,
            "bias": up if driver != "none" else 0, "spotNetSign": _sign(spot_net), "perpNetSign": _sign(perp_net)}


def build(now_ms: int, spot, perp, vflow=None) -> dict:
    """Tout le court terme d'une paire. `spot`, `perp` : TickCvd Binance ; `vflow` : VenueFlow des autres bourses (ou None)."""
    cur = now_ms - now_ms % MIN                       # minute en cours (pas encore fermée)
    end = cur + MIN
    t0 = end - SPAN * MIN
    ext = dict(vflow.venues) if vflow is not None else {}
    srcs = {"binance_spot": spot, "binance_perp": perp, **{k: v for k, v in ext.items() if k in SPOT_VENUES + PERP_VENUES}}
    mins = list(range(t0, end, MIN))
    rows = {}
    for t in mins:
        sb = sv = pb = pv = 0
        for k, src in srcs.items():
            b = _bar(src, t)
            if b is None:
                continue
            if k == "binance_spot" or k in SPOT_VENUES:
                sb, sv = sb + b[BUYQ], sv + b[SELLQ]
            else:
                pb, pv = pb + b[BUYQ], pv + b[SELLQ]
        rows[t] = (sb, sv, pb, pv)
    # source du prix : une seule pour toute la lecture (mélanger deux bourses fabriquerait des variations)
    last4 = mins[-240:]
    have = {k: sum(1 for t in last4 if _bar(srcs.get(k), t) is not None) for k in PRICE_SOURCES if k in srcs}
    psrc = max(have, key=lambda k: (have[k], -PRICE_SOURCES.index(k)), default=None) if have else None
    if psrc is not None and have[psrc] == 0:
        psrc = None
    px = {t: _bar(srcs[psrc], t)[C] for t in mins if psrc and _bar(srcs[psrc], t) is not None}
    pair = next(((a, b) for a, b in BASIS_PAIRS if a in srcs and b in srcs and
                 sum(1 for t in last4 if _bar(srcs[a], t) is not None and _bar(srcs[b], t) is not None) >= 3), None)
    cb_ref = next((k for k in ("binance_spot", "bybit_spot", "okx_spot") if k in srcs and "coinbase" in srcs and
                   sum(1 for t in last4 if _bar(srcs[k], t) is not None and _bar(srcs["coinbase"], t) is not None) >= 3), None)

    def gap_series(a, b, sel):
        out = []
        for t in sel:
            x, y = _bar(srcs[a], t), _bar(srcs[b], t)
            if x is not None and y is not None and y[C] > 0:
                out.append((t, (x[C] - y[C]) / y[C] * 1e4))
        return out

    def gap(a, b, sel):
        g = gap_series(a, b, sel)
        if len(g) < 2:
            return None
        k = max(1, min(3, len(g) // 4))                # moyenne de 3 minutes à chaque bout : une seule transaction ne fait pas l'écart
        s0, s1 = sum(v for _, v in g[:k]) / k, sum(v for _, v in g[-k:]) / k
        return {"start": s0, "end": s1, "chg": s1 - s0, "n": len(g)}

    def window(sel_all: list, closed_only: bool, minutes: int) -> dict:
        sel = [t for t in sel_all if t < cur] if closed_only else sel_all
        sb = sum(rows[t][0] for t in sel)
        sv = sum(rows[t][1] for t in sel)
        pb = sum(rows[t][2] for t in sel)
        pv = sum(rows[t][3] for t in sel)
        closes = [px[t] for t in sel if t in px]
        prev = next((px[t] for t in range(sel[0] - MIN, sel[0] - 6 * MIN, -MIN) if t in px), None) if sel else None
        base = prev if prev is not None else (closes[0] if closes else None)
        move = (closes[-1] - base) / base if closes and base else None
        r, s, p = [], [], []
        for t in sel:
            if t >= cur or t not in px or (t - MIN) not in px or not px[t - MIN]:
                continue
            r.append((px[t] - px[t - MIN]) / px[t - MIN])
            s.append((rows[t][0] - rows[t][1]) / QUNIT)
            p.append((rows[t][2] - rows[t][3]) / QUNIT)
        ld = lead(r, s, p)
        basis = gap(*pair, sel) if pair else None
        cbp = gap("coinbase", cb_ref, sel) if cb_ref else None
        sn, pn = (sb - sv) / QUNIT, (pb - pv) / QUNIT
        venues = []
        for k, src in srcs.items():
            w = src.window(sel[0], sel[-1] + MIN) if sel else None
            if not w:
                continue
            first = getattr(src, "first_tick", None)
            partial = (k.startswith("binance") and w["cover"] < 1) or (not k.startswith("binance") and (first is None or first > sel[0]))
            if not (w["buyq"] or w["sellq"]) and not k.startswith("binance"):
                continue
            venues.append({"id": k, "name": NAMES.get(k, k), "market": "spot" if k == "binance_spot" or k in SPOT_VENUES else "perp",
                           "buyUsd": w["buyq"] / QUNIT, "sellUsd": w["sellq"] / QUNIT, "netUsd": w["deltaq"] / QUNIT,
                           "since": first, "partial": partial, "cover": float(w["cover"]) if k.startswith("binance") else None})
        venues.sort(key=lambda v: -(v["buyUsd"] + v["sellUsd"]))
        tot_s, tot_p = (sb + sv) / QUNIT, (pb + pv) / QUNIT
        return {"from": sel[0] if sel else None, "to": (sel[-1] + MIN) if sel else None, "minutes": len(sel),
                "spot": {"buyUsd": sb / QUNIT, "sellUsd": sv / QUNIT, "netUsd": sn, "volUsd": tot_s, "imb": (sn / tot_s) if tot_s else None},
                "perp": {"buyUsd": pb / QUNIT, "sellUsd": pv / QUNIT, "netUsd": pn, "volUsd": tot_p, "imb": (pn / tot_p) if tot_p else None},
                "spotShareVol": tot_s / (tot_s + tot_p) if tot_s + tot_p else None, "move": move,
                "price": closes[-1] / UNIT if closes else None, "lead": ld, "basis": basis, "cbPremium": cbp,
                "read": read(move, ld, basis, sn, pn, MOVE_BY.get(minutes, MOVE_MIN)), "venues": venues}

    out = {"now": now_ms, "priceSrc": psrc, "basisSrc": pair[0].split("_")[0] if pair else None, "cbRef": cb_ref, "windows": {}}
    for name, m in WINDOWS:
        out["windows"][name] = window(mins[-m:], False, m)
        if name not in LEAD_WINDOWS:
            out["windows"][name]["lead"] = None
            out["windows"][name]["read"] = read(out["windows"][name]["move"], None, None, out["windows"][name]["spot"]["netUsd"],
                                                out["windows"][name]["perp"]["netUsd"], MOVE_BY.get(m, MOVE_MIN))
    out["prev1h"] = window(mins[-120:-60], True, 60)   # l'heure d'avant : pour voir le changement
    # frise : barres de 5 minutes calées sur l'horloge, sur 4 heures (la dernière, en cours, se complète)
    groups: dict = {}
    for t in mins[-240:]:
        groups.setdefault(t - t % (BUCKET * MIN), []).append(t)
    tl = []
    for k in sorted(groups)[-48:]:
        sel = groups[k]
        sb, sv = sum(rows[t][0] for t in sel), sum(rows[t][1] for t in sel)
        pb, pv = sum(rows[t][2] for t in sel), sum(rows[t][3] for t in sel)
        cl = next((px[t] for t in reversed(sel) if t in px), None)
        tl.append([k, (sb - sv) / QUNIT, (pb - pv) / QUNIT, cl / UNIT if cl else None, (sb + sv) / QUNIT, (pb + pv) / QUNIT])
    out["timeline"] = tl
    # depuis quand chaque marché achète ou vend : flux net glissant sur 15 minutes (3 barres), à chaque barre
    flips = {}
    for k, col in (("spot", 1), ("perp", 2)):
        roll = [sum(x[col] for x in tl[max(0, i - 2):i + 1]) for i in range(len(tl))]
        sg = [_sign(v) for v in roll]
        if not sg:
            flips[k] = None
            continue
        i = len(sg) - 1
        while i > 0 and sg[i - 1] == sg[-1]:
            i -= 1
        vol = 4 if k == "spot" else 5
        flips[k] = {"sign": sg[-1], "since": tl[i][0] if i > 0 else None, "net15": roll[-1], "bars": len(sg) - i,
                    "dataStart": i > 0 and not tl[i - 1][vol]}       # avant « depuis », rien n'était lu : c'est le début de la lecture
    out["flips"] = flips
    out["live"] = {k: getattr(v, "first_tick", None) for k, v in ext.items()}
    return out
