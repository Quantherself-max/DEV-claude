"""Profil de volume de la seance (V15, affine en V19) : volume echange par tranche de prix depuis 00 h UTC (ou la semaine, le mois), avec la part des
acheteurs agressifs, comme le profil colle a l'echelle des prix des terminaux d'order flow. Bougies 5 min (volume acheteur agressif reel de Binance).

V19 : le volume d'une bougie n'est plus etale uniformement entre son plus bas et son plus haut, il suit le TRAJET probable du prix dans la bougie
(haussiere : ouverture -> plus bas -> plus haut -> cloture ; baissiere : ouverture -> plus haut -> plus bas -> cloture). Les prix traverses deux fois
recoivent deux fois plus de volume, ce qui rapproche le profil du temps reellement passe a chaque prix. S'y ajoutent les noeuds de volume fort
(HVN, zones d'acceptation) et faible (LVN, zones de rejet que le prix traverse vite) et le POC / VAH / VAL EVOLUTIFS (leur valeur au fil de la
seance).

V72 : la précision. Trois choses faisaient bouger les niveaux pour rien.
1. Le POC était la ligne la plus longue. Or deux prix sont souvent à égalité (un jour sur trois, une autre ligne, loin de là, pèse plus de 90 % de
   la première) : un rien le faisait sauter ailleurs. C'est maintenant le MILIEU DE LA ZONE la plus échangée, une tranche haute de 4 % du profil.
   Mesuré sur 175 journées et 17 semaines refaites transaction par transaction (BTC et SOL, 2024 et 2026) : calculé avec les seules bougies d'une
   minute, il tombe ailleurs 3 jours sur 100 (avant : 9) et aucune semaine (avant : 6 sur 100). Il ne dépend plus de l'endroit où tombent les lignes.
2. La zone de valeur s'arrêtait à une ligne entière et regardait une seule ligne de chaque côté. Elle s'étend maintenant en comparant les deux
   tranches voisines de même hauteur et s'arrête à 70 % du volume exactement : deux à dix fois moins d'écart, et plus proche de TradingView.
3. Les lignes n'étaient pas toujours un nombre entier de pas de cotation : des lignes de 2,5 pas contiennent tantôt 2 prix, tantôt 3 (row_step).
Les profils ont aussi des lignes quatre fois plus fines (FINE) ; la page regroupe celles qui seraient trop minces pour l'écran. Module PUR."""
from __future__ import annotations
import math
from itertools import accumulate

VA_PCT = 0.70
ZONE = 0.04                # hauteur de la zone la plus échangée (son milieu est le POC), en part de la hauteur du profil
FINE = 400                 # lignes calculées par profil
COARSE = 100               # lignes sur lesquelles on cherche les nœuds de volume, la forme et les plus gros deltas
PACKS = tuple(m * 10 ** e for e in range(7) for m in (1, 2, 4, 5))       # lignes regroupées par 1, 2, 4, 5, 10, 20, 40…


def nice_step(raw: float) -> float:
    """Pas « rond » (1, 2, 2,5 ou 5 fois une puissance de 10) au moins egal a raw."""
    if raw <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= raw * (1 - 1e-12):
            return m * e
    return 10 * e


def row_step(height: float, rows: int = FINE, unit: float | None = None) -> float:
    """V72 : pas des lignes d'un profil haut de `height` : rond, et toujours un nombre ENTIER de pas de prix (`unit` : pas de cotation, ou pas des
    transactions gardées). Une ligne plus fine que lui serait vide une fois sur deux ; une ligne de 2,5 pas contiendrait tantôt 2 prix, tantôt 3."""
    raw = max(height, 1e-12) / max(4, rows)
    if not unit or unit <= 0:
        return nice_step(raw)
    k = raw / unit
    if k <= 1 + 1e-9:
        return unit
    e = 10 ** math.floor(math.log10(k) + 1e-12)
    n = next(m * e for m in (1, 2, 2.5, 5, 10) if m * e >= k * (1 - 1e-9) and m * e == int(m * e))
    return float("%.12g" % (n * unit))


def path_of(k):
    """Trajet probable dans la bougie : points successifs (ouverture, extremes, cloture)."""
    if k.c >= k.o:
        return (k.o, k.l, k.h, k.c)
    return (k.o, k.h, k.l, k.c)


def spread(k, k0: int, n: int, step: float, vol, buy, path: bool = True) -> None:
    """Ajoute le volume (et le volume acheteur) de la bougie k aux lignes [k0, k0 + n) d'un pas `step`.
    path=True : le long du trajet probable ; sinon uniforme entre le plus bas et le plus haut (ancienne methode)."""
    v, tb = k.v, k.tb
    if v <= 0:
        return
    segs = []
    if path:
        p = path_of(k)
        segs = [(min(a, b), max(a, b)) for a, b in zip(p, p[1:]) if b != a]
    elif k.h > k.l:
        segs = [(k.l, k.h)]
    total = sum(b - a for a, b in segs)
    if total <= 0:                                           # bougie sans amplitude : tout a la cloture
        j = max(0, min(n - 1, math.floor(k.c / step + 1e-9) - k0))
        vol[j] += v
        buy[j] += tb
        return
    for a, b in segs:
        w = (b - a) / total
        j0, j1 = math.floor(a / step + 1e-9) - k0, math.floor(b / step + 1e-9) - k0
        if j0 == j1:
            j = max(0, min(n - 1, j0))
            vol[j] += v * w
            buy[j] += tb * w
            continue
        span = b - a
        for j in range(max(0, j0), min(n - 1, j1) + 1):
            r0, r1 = (k0 + j) * step, (k0 + j + 1) * step
            f = max(0.0, min(b, r1) - max(a, r0)) / span * w
            vol[j] += v * f
            buy[j] += tb * f


def fill(k, k0: int, n: int, step: float, vol, buy, path: bool = True, fp=None, span: int = 300_000, now=None, mins=None) -> bool:
    """V23 : volume de la bougie k aux lignes. EXACT (chaque transaction, engine/footprint.py) quand l'empreinte couvre toute la bougie
    (la bougie en cours : jusqu'a 5 s avant `now`), sinon reparti selon le trajet (spread). Renvoie True si le volume est exact.
    V72 : `mins(k, span)` : ses bougies d'une minute (None s'il en manque) ; elles la remplacent en attendant les transactions."""
    if fp is not None:
        end = k.t + span
        upto = end if now is None else max(k.t + 1, min(end, now - 5000))
        if (upto >= end or now is not None) and fp.complete(k.t, upto):
            fp.add_rows(k.t, end, k0, n, step, vol, buy)
            return True
    for x in (mins(k, span) if mins is not None else None) or (k,):
        spread(x, k0, n, step, vol, buy, path)
    return False


def last_of_day(sel, i: int) -> bool:
    """V70 : la bougie i est la dernière de sa journée (UTC) dans la liste."""
    return i + 1 >= len(sel) or sel[i + 1].t // 86_400_000 != sel[i].t // 86_400_000


def value_area(vol, poc: int):
    """(haut, bas) de la zone de valeur (70 % du volume) en indices de ligne, en ajoutant a chaque fois le cote le plus fourni."""
    n, tot = len(vol), sum(vol)
    acc, up, dn = vol[poc], poc, poc
    while acc < tot * VA_PCT and (up < n - 1 or dn > 0):
        u = vol[up + 1] if up < n - 1 else -1.0
        d = vol[dn - 1] if dn > 0 else -1.0
        if u >= d:
            up += 1
            acc += vol[up]
        else:
            dn -= 1
            acc += vol[dn]
    return up, dn


def zone(vol) -> tuple:
    """V72 : (a, b) : la tranche de lignes [a, b[, haute de ZONE fois le profil, où il s'est échangé le plus."""
    n = len(vol)
    m, c = max(1, min(n, int(ZONE * n + 0.5))), list(accumulate(vol, initial=0.0))
    w = [c[j + m] - c[j] for j in range(n - m + 1)]
    top = max(w) - 1e-9 * c[n]
    a = next(j for j, x in enumerate(w) if x >= top)
    z = a
    while z + 1 < len(w) and w[z + 1] >= top:                # plusieurs tranches voisines à égalité : celle du milieu
        z += 1
    return (a + z) // 2, (a + z) // 2 + m


def limits(vol, a: int, b: int, pct: float = VA_PCT) -> tuple:
    """V72 : (bas, haut) de la zone de valeur, en lignes, avec des décimales : elle part de la zone [a, b[ du POC et s'étend, ligne par ligne, du côté
    où la tranche voisine de même hauteur pèse le plus (à égalité, du côté le moins étendu), jusqu'à contenir exactement `pct` du volume."""
    n, m, c = len(vol), b - a, list(accumulate(vol, initial=0.0))
    acc, need, lo, hi = c[b] - c[a], c[n] * pct, a, b
    while acc < need and (hi < n or lo > 0):
        if hi < n and lo > 0:
            gap = (c[min(n, hi + m)] - c[hi]) - (c[lo] - c[max(0, lo - m)])
            up = gap > 0 if abs(gap) > 1e-9 * c[n] else hi - b <= a - lo
        else:
            up = hi < n
        x = vol[hi] if up else vol[lo - 1]
        part = 1 if acc + x < need or x <= 0 else (need - acc) / x
        lo, hi, acc = (lo, hi + part, acc + x) if up else (lo - part, hi, acc + x)
    return lo, hi


def points(vol, k0: int, step: float) -> dict:
    """V72 : POC, zone la plus échangée et zone de valeur d'un profil (lignes de `step`, la première commence au prix k0 x step)."""
    a, b = zone(vol)
    lo, hi = limits(vol, a, b)
    r = lambda x: round((k0 + x) * step, 10)
    return {"poc": r((a + b) / 2), "vah": r(hi), "val": r(lo), "pocZone": [r(a), r(b)]}


def group(vol, k0: int, rows: int = COARSE) -> tuple:
    """V72 : lignes fines réunies en au plus `rows` lignes, sur des prix ronds : (volumes, numéro de la première, lignes fines par ligne)."""
    g = next(q for q in PACKS if len(vol) <= q * rows)
    if g == 1:
        return vol, k0, 1
    a = k0 // g
    out = [0.0] * ((k0 + len(vol) - 1) // g - a + 1)
    for j, v in enumerate(vol):
        out[(k0 + j) // g - a] += v
    return out, a, g


def nodes(vol, k0: int, step: float) -> tuple:
    """Noeuds de volume : HVN (pics du profil lisse, zones d'acceptation) et LVN (creux marques entre deux pics, zones de rejet que le prix
    traverse vite). Renvoie (hvn, lvn) : listes de [prix bas, prix haut, part du volume], sans chevauchement."""
    n = len(vol)
    tot = sum(vol)
    if n < 9 or tot <= 0:
        return [], []
    r = max(1, n // 25)                                      # lissage sur ~4 % de la hauteur du profil
    sm = [sum(vol[max(0, i - r):i + r + 1]) / (min(n, i + r + 1) - max(0, i - r)) for i in range(n)]
    mx = max(sm)
    w = max(2, n // 12)                                      # un pic doit dominer ses voisins sur ~8 % du profil
    peaks = []
    for i in range(n):
        if sm[i] >= 0.45 * mx and all(sm[i] >= sm[j] for j in range(max(0, i - w), min(n, i + w + 1))) and (not peaks or i - peaks[-1] > w):
            peaks.append(i)                                  # plateau (deux maximums voisins sont forcément égaux) : un seul pic
    troughs = []
    for a, b in zip(peaks, peaks[1:]):                      # creux : milieu du plateau le plus bas entre deux pics
        lowest = min(sm[a + 1:b])
        flat = [j for j in range(a + 1, b) if sm[j] <= lowest * 1.02 + 1e-12]
        troughs.append(flat[len(flat) // 2])
    hvn = []
    for k, i in enumerate(peaks):
        lim_lo = troughs[k - 1] + 1 if k else 0
        lim_hi = troughs[k] - 1 if k < len(troughs) else n - 1
        lo = hi = i
        while lo - 1 >= max(lim_lo, i - 2 * w) and sm[lo - 1] >= 0.7 * sm[i]:
            lo -= 1
        while hi + 1 <= min(lim_hi, i + 2 * w) and sm[hi + 1] >= 0.7 * sm[i]:
            hi += 1
        hvn.append([(k0 + lo) * step, (k0 + hi + 1) * step, sum(vol[lo:hi + 1]) / tot])
    lvn = []
    for (a, b), m in zip(zip(peaks, peaks[1:]), troughs):
        top = min(sm[a], sm[b])
        if sm[m] > 0.5 * top:
            continue                                         # creux trop peu marque : pas un noeud de rejet
        thr = sm[m] + 0.2 * (top - sm[m])                    # tout le creux, jusqu'a 20 % de la remontee vers les pics
        lo = hi = m
        while lo - 1 > a and sm[lo - 1] <= thr:
            lo -= 1
        while hi + 1 < b and sm[hi + 1] <= thr:
            hi += 1
        lvn.append([(k0 + lo) * step, (k0 + hi + 1) * step, sum(vol[lo:hi + 1]) / tot])
    return hvn, lvn


def levels_of(p: dict | None, top: int = 1) -> dict | None:
    """V70 : les traits d'un profil dessiné : POC, zone de valeur, et ses `top` plus gros pics de volume en dehors de celui du POC (V72 : milieu de leur
    tranche la plus échangée, comme le POC). Les traits et le profil donnent ainsi toujours les mêmes prix."""
    if not p:
        return None
    step, poc, out = p["step"], p["poc"], []
    m = max(1, int(ZONE * len(p["rows"]) + 0.5))
    for a, b, *_ in p["hvn"]:
        r = [r for r in p["rows"] if a - step / 2 < r[0] < b - step / 2]
        if r and not a <= poc < b:
            c, h = list(accumulate((x[1] for x in r), initial=0.0)), min(m, len(r))
            j = max(range(len(r) - h + 1), key=lambda j: c[j + h] - c[j])
            out.append((c[j + h] - c[j], round((r[j][0] + r[j + h - 1][0] + step) / 2, 10)))
    out.sort(reverse=True)
    return {"poc": poc, "vah": p["vah"], "val": p["val"], "hvn": [x for _, x in out[:top]]}


def shape(vol, poc: float):
    """Forme du profil : « P » (volume en haut : rachats / achats tardifs), « b » (volume en bas : liquidation), « D » (equilibre)."""
    n, tot = len(vol), sum(vol)
    if n < 6 or tot <= 0:
        return None
    m = n - int(n * 0.6)                                     # les 40 % du haut, et autant de lignes en bas (V72 : il y en avait une de plus en bas)
    upper, lower = sum(vol[n - m:]) / tot, sum(vol[:m]) / tot
    pos = (poc + 0.5) / n
    if pos >= 0.6 and upper >= 0.5:
        return "P"
    if pos <= 0.4 and lower >= 0.5:
        return "b"
    return "D"


def read(vol, k0: int, step: float) -> dict:
    """V72 : tout ce qui se lit sur un profil : POC, zone de valeur, nœuds de volume, forme ; « coarse » : hauteur des lignes regroupées où l'on
    cherche les nœuds (les lignes fines ont trop de petits pics)."""
    at, (gv, g0, g) = points(vol, k0, step), group(vol, k0)
    hvn, lvn = nodes(gv, g0, step * g)
    return {**at, "hvn": hvn, "lvn": lvn, "shape": shape(vol, at["poc"] / step - k0 - 0.5), "coarse": step * g}


def short(x):
    """V72 : cinq chiffres suffisent au volume d'une ligne ; les profils, quatre fois plus fins, ne pèsent pas plus lourd à envoyer à la page."""
    return None if x is None else float("%.5g" % x)


def build(bars, target_rows: int = FINE, marks: int = 3, path: bool = True, developing: bool = True, fp=None, span: int = 300_000, now=None,
          memo: dict | None = None, memo_sig=None, past: dict | None = None, unit: float | None = None, mins=None):
    """bars : bougies (t, o, h, l, c, v, tb) de la seance. Renvoie None s'il n'y a pas de volume. `fp` (V23) : empreinte des transactions,
    utilisee pour chaque bougie qu'elle couvre (volume au prix pres) ; « exact » = part du volume qui en vient. `memo` : cumul des bougies
    FERMEES garde d'un appel a l'autre (seules les nouvelles bougies sont ajoutees) tant que le pas, les lignes et `memo_sig` ne changent pas.
    `past` (V70) : {numéro du jour : engine/vap.Day}, journées entières au volume déjà connu à chaque prix, ajoutées d'un bloc à leur fin.
    V72 : `unit` : pas de cotation (sans empreinte) ; `mins` : bougies d'une minute (voir fill) ; « coarse » : pas des lignes regroupées, celles des nœuds."""
    sel = [k for k in bars if k.v > 0]
    if not sel:
        return None
    lo, hi = min(k.l for k in sel), max(k.h for k in sel)
    step = row_step(hi - lo, target_rows, fp.step if fp is not None else unit)
    k0 = math.floor(lo / step + 1e-9)
    n = math.floor(hi / step + 1e-9) - k0 + 1
    has_tb = any(k.tb > 0 for k in sel)
    every = max(1, len(sel) // 96)                           # POC / VAH / VAL evolutifs : au plus ~100 points par seance
    sig = (sel[0].t, step, k0, n, path, span, every, developing, memo_sig)
    i0 = 0
    if memo is not None and memo.get("sig") == sig and 0 < memo["done"] < len(sel) and sel[memo["done"] - 1].t == memo["last"]:
        vol, buy, dev, ex_v, i0 = memo["vol"][:], memo["buy"][:], list(memo["dev"]), memo["ex"], memo["done"]
    else:
        vol, buy, dev, ex_v = [0.0] * n, [0.0] * n, [], 0.0
    for i in range(i0, len(sel)):
        k = sel[i]
        x = past.get(k.t // 86_400_000) if past else None
        if x is not None:
            if last_of_day(sel, i):
                x.add_rows(k0, n, step, vol, buy)
            ex_v += k.v if x.x else 0.0
        elif fill(k, k0, n, step, vol, buy, path, fp, span, now, mins):
            ex_v += k.v
        if developing and (i % every == every - 1 or i == len(sel) - 1):
            x = points(vol, k0, step)
            dev.append([k.t, x["poc"], x["vah"], x["val"]])
        if memo is not None and i == len(sel) - 2:            # avant la derniere bougie (souvent en cours) : cumul garde pour le prochain appel
            memo.update(sig=sig, done=len(sel) - 1, last=k.t, vol=vol[:], buy=buy[:], dev=list(dev), ex=ex_v)
    tot = sum(vol)
    rows = [[round((k0 + j) * step, 10), short(vol[j]), short(buy[j]) if has_tb else None] for j in range(n)]
    (gv, g0, g), at = group(vol, k0), read(vol, k0, step)
    gb, big = group(buy, k0)[0], step * g
    cand = [j for j in range(len(gv)) if gv[j] >= 0.25 * max(gv)] if has_tb else []
    top = sorted(cand, key=lambda j: -abs(2 * gb[j] - gv[j]))[:marks]
    return {"step": step, "rows": rows, **at,
            "high": hi, "low": lo, "volume": tot, "buyShare": (sum(buy) / tot) if has_tb and tot else None,
            "delta": (2 * sum(buy) - tot) if has_tb else None,
            "marks": [[(g0 + j + 0.5) * big, 2 * gb[j] - gv[j]] for j in sorted(top)], "bars": len(sel),
            "developing": dev, "method": "trajet" if path else "uniforme",
            "exact": round(ex_v / max(1e-12, sum(k.v for k in sel)), 4)}
