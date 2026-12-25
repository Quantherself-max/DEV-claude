"""V67 : niveaux clés du COMPTANT comparés à ceux des PERPÉTUELS : lesquels sont pris sur un marché et pas sur l'autre.

Un profil de volume (engine/sessionvp.build) donne ses niveaux clés : POC (prix le plus échangé), VAH et VAL (bornes des 70 % du
volume), HVN (noeuds de fort volume : zones d'acceptation) et LVN (noeuds de faible volume : zones de rejet). Le même calcul sur le
comptant et sur les perpétuels ne donne pas toujours les mêmes prix : un POC du comptant sans rien en face sur les perpétuels est un prix
où l'argent réel a échangé sans que le levier y prête attention, et l'inverse.

Correspondance (tolérance = 1,5 fois la plus haute ligne regroupée des deux profils, soit environ 1 % de leur hauteur, au moins 0,05 % du prix) :
  - POC, VAH, VAL et HVN d'un marché sont « pris aussi sur l'autre » quand l'autre a un POC, une VAH, une VAL ou un HVN à portée
    (pour un HVN : bandes qui se recouvrent, élargies de la tolérance) ;
  - un LVN ne se compare qu'aux LVN de l'autre (un trou de volume n'a de sens que face à un autre trou).
Zones où le comptant pèse le plus : les deux profils ramenés sur une même grille de prix ; à chaque prix, part du comptant dans le
volume des deux marchés, comparée à sa part sur tout le profil ; les plages où elle dépasse 1,5 fois la normale (au moins 2 lignes de
suite, et un volume du comptant notable) sont les zones où le comptant a échangé bien plus que d'habitude par rapport au levier.
Module PUR."""
from __future__ import annotations
import math

POINT_TYPES = ("POC", "VAH", "VAL")
HEAVY_RATIO = 1.5            # part du comptant au moins 1,5 fois sa part habituelle
HEAVY_MIN_ROWS = 2
HEAVY_MIN_VOL = 0.25         # volume du comptant de la ligne : au moins 25 % de la ligne moyenne du comptant (pas de zone faite de rien)


def key_levels(p: dict | None) -> list:
    """Niveaux clés d'un profil : [{'type', 'price', 'lo', 'hi'}] (lo = hi pour un point)."""
    if not p:
        return []
    out = []
    for t in POINT_TYPES:
        v = p.get(t.lower())
        if v is not None:
            out.append({"type": t, "price": float(v), "lo": float(v), "hi": float(v)})
    for t, key in (("HVN", "hvn"), ("LVN", "lvn")):
        for x in p.get(key) or []:                           # [bas, haut] ou [bas, haut, force]
            lo, hi = min(x[0], x[1]), max(x[0], x[1])
            out.append({"type": t, "price": (lo + hi) / 2, "lo": float(lo), "hi": float(hi), "strength": float(x[2]) if len(x) > 2 else None})
    return out


def _line(p: dict) -> float:
    """V72 : hauteur des lignes à comparer : celles, regroupées, où l'on cherche les nœuds (les lignes dessinées sont quatre fois plus fines)."""
    return float(p.get("coarse") or p["step"])


def tolerance(a: dict | None, b: dict | None, price: float | None) -> float:
    steps = [_line(x) for x in (a, b) if x and x.get("step")]
    tol = 1.5 * max(steps) if steps else 0.0
    if price:
        tol = max(tol, abs(price) * 0.0005)
    return tol


def _near(x: dict, y: dict, tol: float) -> bool:
    return x["lo"] - tol <= y["hi"] and y["lo"] - tol <= x["hi"]


def _match(x: dict, others: list, tol: float):
    pool = [o for o in others if (o["type"] == "LVN") == (x["type"] == "LVN")]
    best = None
    for o in pool:
        if _near(x, o, tol):
            d = abs(o["price"] - x["price"])
            if best is None or d < best[0]:
                best = (d, o)
    return best[1] if best else None


def compare(spot: dict | None, perp: dict | None, price: float | None = None) -> dict:
    """{'tol', 'spotOnly', 'perpOnly', 'both'} : chaque niveau avec son marché ; « both » dit ce qui lui répond en face."""
    ls, lp = key_levels(spot), key_levels(perp)
    ref = price or (spot or {}).get("poc") or (perp or {}).get("poc")
    tol = tolerance(spot, perp, ref)
    out = {"tol": tol, "spotOnly": [], "perpOnly": [], "both": []}
    if not ls or not lp:
        return out
    for x in ls:
        m = _match(x, lp, tol)
        if m is None:
            out["spotOnly"].append(dict(x, market="spot"))
        else:
            out["both"].append(dict(x, market="spot", other={"type": m["type"], "price": m["price"]}))
    for x in lp:
        if _match(x, ls, tol) is None:
            out["perpOnly"].append(dict(x, market="perp"))
    return out


def _grid(p: dict, step: float, k0: int, n: int) -> list:
    """Volume d'un profil réparti sur une grille commune (pas `step`, premières lignes k0) au prorata du recouvrement."""
    out = [0.0] * n
    s = float(p["step"])
    for row in p.get("rows") or []:
        lo, v = float(row[0]), float(row[1])
        if v <= 0:
            continue
        hi = lo + s
        j0, j1 = math.floor(lo / step + 1e-9) - k0, math.floor((hi - 1e-12) / step + 1e-9) - k0
        for j in range(max(0, j0), min(n - 1, j1) + 1):
            a, b = max(lo, (k0 + j) * step), min(hi, (k0 + j + 1) * step)
            if b > a:
                out[j] += v * (b - a) / s
    return out


def heavy_zones(spot: dict | None, perp: dict | None, top: int = 4) -> list:
    """Plages de prix où le comptant pèse bien plus que d'habitude par rapport aux perpétuels : [{'lo', 'hi', 'ratio', 'spotShare'}]."""
    if not spot or not perp or not spot.get("rows") or not perp.get("rows"):
        return []
    step = max(_line(spot), _line(perp))
    lo = min(float(spot["rows"][0][0]), float(perp["rows"][0][0]))
    hi = max(float(spot["rows"][-1][0]) + float(spot["step"]), float(perp["rows"][-1][0]) + float(perp["step"]))
    k0 = math.floor(lo / step + 1e-9)
    n = math.floor(hi / step + 1e-9) - k0 + 1
    vs, vp = _grid(spot, step, k0, n), _grid(perp, step, k0, n)
    ts, tp = sum(vs), sum(vp)
    if ts <= 0 or tp <= 0:
        return []
    base = ts / (ts + tp)                                    # part habituelle du comptant sur tout le profil
    mean_s = ts / max(1, sum(1 for v in vs if v > 0))
    hot = [vs[j] + vp[j] > 0 and vs[j] >= HEAVY_MIN_VOL * mean_s and vs[j] / (vs[j] + vp[j]) >= HEAVY_RATIO * base for j in range(n)]
    zones, j = [], 0
    while j < n:
        if not hot[j]:
            j += 1
            continue
        i = j
        while j < n and hot[j]:
            j += 1
        if j - i >= HEAVY_MIN_ROWS:
            s_, p_ = sum(vs[i:j]), sum(vp[i:j])
            share = s_ / (s_ + p_)
            zones.append({"lo": (k0 + i) * step, "hi": (k0 + j) * step, "ratio": share / base, "spotShare": share, "spotVol": s_})
    zones.sort(key=lambda z: -z["spotVol"])
    return zones[:top]


def naked(pocs: list, later_h1) -> list:
    """POC de périodes passées [{'poc', 't_end', ...}] gardés s'ils n'ont pas été retraversés : `later_h1(t)` rend les bougies 1 h fermées
    à partir de t."""
    out = []
    for x in pocs:
        if x.get("poc") is None:
            continue
        if not any(k.l <= x["poc"] <= k.h for k in later_h1(x["t_end"])):
            out.append(x)
    return out
