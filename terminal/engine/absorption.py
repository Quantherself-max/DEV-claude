"""Absorptions : beaucoup d'ordres AGRESSIFS arrivent à un bout de la bougie, et le prix revient quand même. En face, des ordres posés ont tout encaissé.

Jusqu'à la V71, une absorption était une bougie dont le delta TOTAL allait contre son sens. Deux défauts : on ne savait pas à quel prix les ordres
avaient été encaissés, et la règle ne se déclenchait presque jamais sur les grandes unités (une vingtaine de fois en sept ans en 4 heures).

LA RÈGLE DE LA V72 (bougies fermées, vrai volume acheteur et vendeur agressif de Binance, jamais estimé) :
  - VENTES ABSORBÉES (« bull ») : dans le quart le plus bas de la bougie, les ventes agressives dépassent les achats d'au moins Z_MIN fois
    l'habitude (racine de la moyenne des carrés des N_NORM bougies précédentes, rien du futur), et la bougie finit dans sa moitié haute ;
  - ACHATS ABSORBÉS (« bear ») : la même chose à l'envers, dans le quart le plus haut, et la bougie finit dans sa moitié basse ;
  - FORTE : Z_STRONG fois l'habitude, avec un volume d'au moins STRONG_VR fois la normale ;
  - CASSÉE : une bougie suivante a clôturé au-delà du bout de la bougie : le prix défendu n'a pas tenu.
Où, dans la bougie, les ordres sont-ils arrivés ? D'après chaque transaction (engine/footprint.py) quand on les a, sinon d'après les bougies plus
fines qui la composent, chacune comptée à son prix typique.

MESURE (study) : après chaque absorption, sur les H bougies suivantes, le prix va-t-il dans son sens, et le bout de la bougie tient-il ? Face à des
bougies SEMBLABLES (même amplitude et même volume à 30 % près, même distance entre la clôture et le bout testé, même position au plus bas ou au plus
haut des EXT bougies) dont le flux au même endroit est ORDINAIRE (moins d'une fois l'habitude). On isole ainsi ce qu'ajoutent les ordres. Moitiés de
la période pour la stabilité, comme les autres mesures du terminal. Module PUR."""
from __future__ import annotations
import math
from bisect import bisect_left
from collections import deque

VERSION = 4              # V72 : le flux est lu au bout de la bougie, plus sur toute la bougie
PART = 0.25              # le quart le plus bas (le plus haut) de la bougie
N_NORM = 96              # bougies précédentes pour l'habitude du flux et du volume
Z_MIN = 2.0
Z_STRONG = 3.0
STRONG_VR = 1.3
EXT = 12                 # « au plus bas / au plus haut » des 12 bougies précédentes
CLUSTER = 3              # une seule absorption affichée (la plus forte) par grappe de 3 bougies du même côté
HORIZONS = (1, 4, 12, 24, 72)
PRIMARY = 4              # horizon de référence des verdicts : les 4 bougies suivantes (fixé avant toute mesure)
NCONT = 20
MISFIT = 0.02            # part du volume de l'empreinte tolérée hors de la bougie
WIN = 10000              # écart maximal (en bougies) pour chercher des bougies semblables ; les NCONT plus proches dans le temps
SIDE_TXT = {"bull": "Ventes absorbées", "bear": "Achats absorbés"}


def has_real_delta(candles) -> bool:
    """Au moins 80 % des bougies récentes portent un volume acheteur agressif : donnée réelle de la bourse (sinon pas d'absorption)."""
    xs = [k for k in candles[-300:] if k.v > 0]
    return bool(xs) and sum(1 for k in xs if k.tb > 0) >= 0.8 * len(xs)


# ---------- où les ordres agressifs sont arrivés dans la bougie ----------
def quarters(lo: float, hi: float) -> tuple:
    """Limites du quart le plus bas et du quart le plus haut, bord compris : un prix pile dessus compte toujours (l'arrondi des nombres à virgule le
    comptait ou l'oubliait au hasard ; une bougie de PUMP n'a parfois qu'une vingtaine de prix)."""
    w = PART * (hi - lo) + 1e-9 * hi
    return lo + w, hi - w


def ends(bars, sub) -> list:
    """Par bougie de `bars` : (achats, ventes) agressifs du quart le plus bas, puis du quart le plus haut (en pièces), d'après les bougies plus fines
    `sub` (fine.Bars, au moins trois par bougie), chacune à son prix typique. None quand il en manque une."""
    out, need = [], int(round(bars.step / sub.step))
    if need < 3:
        return [None] * len(bars)
    T, H, L, C, V, D = sub.t, sub.h, sub.l, sub.c, sub.v, sub.d
    j, n = 0, len(T)
    for i in range(len(bars)):
        t0, lo, hi = bars.t[i], bars.l[i], bars.h[i]
        while j < n and T[j] < t0:
            j += 1
        a, b = quarters(lo, hi)
        k, got, r = j, 0, [0.0, 0.0, 0.0, 0.0]
        while k < n and T[k] < t0 + bars.step:
            p, buy = (H[k] + L[k] + C[k]) / 3.0, (V[k] + D[k]) / 2.0
            if p <= a:
                r[0] += buy
                r[1] += V[k] - buy
            if p >= b:
                r[2] += buy
                r[3] += V[k] - buy
            got += 1
            k += 1
        j = k
        out.append(tuple(r) if got == need else None)
    return out


def _trades(fp, t0: int, t1: int, lo: float, hi: float):
    """Les transactions de la bougie, par pas de prix : [(indice, prix, achats, ventes)]. None si l'empreinte ne la couvre pas en entier, ou si plus de
    MISFIT de son volume tombe hors de la bougie : les deux ne parlent alors pas de la même chose, et un faux prix vaut moins que pas de prix."""
    if fp is None or not fp.complete(t0, t1):
        return None
    out, tot, off, a, b = [], 0.0, 0.0, lo - fp.step, hi + fp.step
    for _, rows in fp._items(t0, t1):
        for i, x, y in rows:
            p = fp.price_of(i)
            tot += x + y
            if a <= p <= b:
                out.append((i, p, x, y))
            else:
                off += x + y
    return out if tot > 0 and off <= MISFIT * tot else None


def ends_exact(fp, t0: int, t1: int, lo: float, hi: float):
    """La même chose avec chaque transaction (engine/footprint.Footprint) ; None si l'empreinte ne couvre pas toute la bougie (voir _trades)."""
    got = _trades(fp, t0, t1, lo, hi)
    if got is None:
        return None
    (a, b), r = quarters(lo, hi), [0.0, 0.0, 0.0, 0.0]
    for _, p, x, y in got:
        if p <= a:
            r[0] += x
            r[1] += y
        if p >= b:
            r[2] += x
            r[3] += y
    return tuple(r)


def place(side: str, t0: int, t1: int, lo: float, hi: float, fp=None, sub=None):
    """Le prix où l'essentiel a été encaissé, dans le quart concerné : (prix, vrai si connu à la transaction près). Avec l'empreinte : le prix moyen de la
    tranche (un douzième de la bougie) où les agressifs dominent le plus ; sinon le prix moyen de leurs ordres, d'après les bougies plus fines."""
    bull = side == "bull"
    a, b = quarters(lo, hi)
    got = _trades(fp, t0, t1, lo, hi) if hi > lo else None
    if got:
        acc = {}
        for i, p, x, y in got:
            if p <= a if bull else p >= b:
                e = acc.setdefault(i, [0.0, 0.0])
                e[0] += y if bull else x                                  # les agressifs
                e[1] += x if bull else y
        if acc:
            R, best = max(1, int(round((hi - lo) / 12.0 / fp.step))), None
            for i in sorted(acc):
                win = [acc[j] for j in range(i, i + R) if j in acc]
                net = sum(e[0] - e[1] for e in win)
                if best is None or net > best[0]:
                    best = (net, i)
            js = [j for j in range(best[1], best[1] + R) if j in acc]
            q = sum(acc[j][0] for j in js)
            if q > 0:
                return sum(acc[j][0] * fp.price_of(j) for j in js) / q, True
    if sub is not None:
        q = pq = 0.0
        for k in range(sub.idx(t0), len(sub)):
            if sub.t[k] >= t1:
                break
            p = (sub.h[k] + sub.l[k] + sub.c[k]) / 3.0
            if p <= a if bull else p >= b:
                w = (sub.v[k] - sub.d[k] if bull else sub.v[k] + sub.d[k]) / 2.0
                q += w
                pq += w * p
        if q > 0:
            return pq / q, False
    return (lo if bull else hi), False


# ---------- détection ----------
def features(bars, flow, n: int = N_NORM, ext: int = EXT):
    """Par bougie : z du quart bas (négatif : ventes) et du quart haut (positif : achats), volume relatif, amplitude en ATR, ATR, plus bas / plus haut des
    `ext` bougies précédentes. None ou False tant que l'habitude n'est pas connue ou que le flux de la bougie manque (elle ne compte alors pas)."""
    h, l, c, v = bars.h, bars.l, bars.c, bars.v
    N = len(c)
    zl, zh, vr, rr, atr = ([None] * N for _ in range(5))
    lo_ext, hi_ext = [False] * N, [False] * N
    past: deque = deque()
    s = [0.0, 0.0, 0.0]
    a = None
    for i in range(N):
        f = flow[i]
        if f is not None:
            x, y = f[0] - f[1], f[2] - f[3]
            if len(past) >= n and a:
                if i % 2000 == 0:                                        # recalcul exact de temps en temps (erreurs d'arrondi des sommes glissantes)
                    s = [sum(p[k] for p in past) for k in range(3)]
                r0, r1, mv = math.sqrt(max(s[0], 0.0) / n), math.sqrt(max(s[1], 0.0) / n), s[2] / n
                if r0 > 0 and r1 > 0 and mv > 0:
                    zl[i], zh[i], vr[i], rr[i], atr[i] = x / r0, y / r1, v[i] / mv, (h[i] - l[i]) / a, a
                    lo_ext[i] = l[i] <= min(l[max(0, i - ext):i])
                    hi_ext[i] = h[i] >= max(h[max(0, i - ext):i])
            e = (x * x, y * y, v[i])
            past.append(e)
            for k in range(3):
                s[k] += e[k]
            if len(past) > n:
                e = past.popleft()
                for k in range(3):
                    s[k] -= e[k]
        tr = h[i] - l[i] if i == 0 else max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        a = tr if a is None else (a * 13 + tr) / 14
    return zl, zh, vr, rr, atr, lo_ext, hi_ext


def _clv(h, l, c) -> float:
    return (2 * c - h - l) / (h - l) if h > l else 0.0


def side_of(zl, zh, clv, z_min: float = Z_MIN):
    """Ventes encaissées en bas (« bull »), achats encaissés en haut (« bear »), ou None. Les deux dans la même bougie : la plus forte."""
    bull = zl is not None and zl <= -z_min and clv >= 0
    bear = zh is not None and zh >= z_min and clv <= 0
    if bull and bear:
        return "bull" if -zl >= zh else "bear"
    return "bull" if bull else "bear" if bear else None


def is_strong(z, vr) -> bool:
    return z is not None and abs(z) >= Z_STRONG and vr is not None and vr >= STRONG_VR


def detect(bars, flow, last: int | None = None, n: int = N_NORM, z_min: float = Z_MIN, ext: int = EXT) -> list:
    """Absorptions des bougies données (toutes FERMÉES : l'appelant retire la bougie en cours), au plus sur les `last` dernières.
    [{t, end, side, price (le bout défendu), open, close, high, low, qty (pièces encaissées), part (part de tous les ordres du même sens de la
    bougie), z, vr, clv, extreme, strong, top, broken (heure de clôture de la bougie qui a cassé, ou None)}]
    top : la plus forte de sa grappe (CLUSTER bougies de part et d'autre, même côté) : une seule marque par grappe à l'affichage."""
    t, o, h, l, c, v, d = bars.t, bars.o, bars.h, bars.l, bars.c, bars.v, bars.d
    zl, zh, vr, _, _, lo_ext, hi_ext = features(bars, flow, n, ext)
    out, idx, N = [], [], len(c)
    for i in range(max(n, N - last if last else 0), N):
        clv = _clv(h[i], l[i], c[i])
        side = side_of(zl[i], zh[i], clv, z_min)
        if not side:
            continue
        bull = side == "bull"
        z, qty, same = (zl[i], flow[i][1], (v[i] - d[i]) / 2) if bull else (zh[i], flow[i][2], (v[i] + d[i]) / 2)
        edge = l[i] if bull else h[i]
        cut = next((j for j in range(i + 1, N) if (c[j] < edge if bull else c[j] > edge)), None)
        out.append({"t": int(t[i]), "end": int(t[i] + bars.step), "side": side, "price": edge, "open": o[i], "close": c[i], "high": h[i], "low": l[i],
                    "qty": qty, "part": round(min(1.0, qty / same), 3) if same > 0 else None, "z": round(z, 2), "vr": round(vr[i], 2), "clv": round(clv, 3),
                    "extreme": bool(lo_ext[i] if bull else hi_ext[i]), "strong": is_strong(z, vr[i]),
                    "broken": int(t[cut] + bars.step) if cut is not None else None})
        idx.append(i)
    key = lambda e: (e["strong"], abs(e["z"]))
    for e, i in zip(out, idx):                                 # à égalité, la plus ancienne de la grappe l'emporte
        e["top"] = not any(f["side"] == e["side"] and j != i and abs(j - i) <= CLUSTER and (key(f) > key(e) or (key(f) == key(e) and j < i))
                           for f, j in zip(out, idx))
    return out


# ---------- mesure ----------
def _paired(groups):
    """groups : par événement, liste de couples (résultat 0/1 ou réel, moyenne des témoins). Taux, écart et statistique t."""
    xs = [(x, y) for g in groups for x, y in g]
    n = len(xs)
    if n < 30:
        return {"n": n, "rate": None, "control": None, "diff": None, "t": None}
    rx, ry = sum(x for x, _ in xs) / n, sum(y for _, y in xs) / n
    dd = rx - ry
    var = sum((sum(x - y for x, y in g) - dd * len(g)) ** 2 for g in groups if g)
    se = math.sqrt(var) / n
    return {"n": n, "rate": rx, "control": ry, "diff": dd, "t": dd / se if se > 0 else None}


def _future_extremes(h, l, horizons):
    """{h: (plus bas, plus haut) des bougies i+1 .. i+h} (None au-delà de la fin)."""
    N = len(h)
    out = {}
    for hz in horizons:
        lo, hi = [None] * N, [None] * N
        qa, qb = deque(), deque()
        for j in range(N):                                     # fenêtre [j - hz + 1, j] = bougies i+1 .. i+hz pour i = j - hz
            while qa and l[qa[-1]] >= l[j]:
                qa.pop()
            qa.append(j)
            while qb and h[qb[-1]] <= h[j]:
                qb.pop()
            qb.append(j)
            if qa[0] <= j - hz:
                qa.popleft()
            if qb[0] <= j - hz:
                qb.popleft()
            i = j - hz
            if i >= 0:
                lo[i], hi[i] = l[qa[0]], h[qb[0]]
        out[hz] = (lo, hi)
    return out


def _verdict(r, r1, r2):
    """Net : |t| >= 2 sur toute la période ET même signe sur les deux moitiés ; contraire : net mais dans l'autre sens ; instable : |t| >= 2
    sans confirmation ; hasard ; insuffisant."""
    t, dd = r.get("t"), r.get("diff")
    if t is None or dd is None:
        return "insuffisant"
    d1, d2 = r1.get("diff"), r2.get("diff")
    stable = d1 is not None and d2 is not None and (d1 > 0) == (d2 > 0) == (dd > 0)
    if abs(t) >= 2 and stable:
        return "net" if dd > 0 else "contraire"
    return "instable" if abs(t) >= 2 else "hasard"


def study(bars, flow, horizons=HORIZONS, primary: int = PRIMARY, n: int = N_NORM, z_min: float = Z_MIN, ext: int = EXT,
          ncont: int = NCONT, win: int = WIN) -> dict:
    """Mesure des absorptions sur des bougies fermées et continues. Voir l'en-tête du module."""
    t, h, l, c = bars.t, bars.h, bars.l, bars.c
    N = len(c)
    if N < n + 300 or sum(1 for f in flow if f is not None) < n + 300:
        return {"ready": False, "bars": N}
    zl, zh, vr, rr, atr, lo_ext, hi_ext = features(bars, flow, n, ext)
    clv = [_clv(h[i], l[i], c[i]) for i in range(N)]
    H = sorted(set(list(horizons) + [primary]))
    fut = _future_extremes(h, l, H)
    half = (n + N) // 2
    side = [side_of(zl[i], zh[i], clv[i], z_min) for i in range(N)]

    def outcome(k, hz, sgn):
        if k + hz >= N:
            return None
        up = int((c[k + hz] - c[k]) * sgn > 0)
        hold = int(fut[hz][0][k] > l[k]) if sgn > 0 else int(fut[hz][1][k] < h[k])
        return up, hold, (c[k + hz] / c[k] - 1.0) * 100.0 * sgn

    res = {}
    for name, sgn, z, exs in (("bull", 1, zl, lo_ext), ("bear", -1, zh, hi_ext)):
        cush = [None if atr[i] is None else ((c[i] - l[i]) if sgn > 0 else (h[i] - c[i])) / atr[i] for i in range(N)]
        pool = {x: [j for j in range(n, N - 1) if z[j] is not None and abs(z[j]) < 1.0 and clv[j] * sgn >= 0 and exs[j] == x and rr[j]] for x in (False, True)}

        def controls(i):
            js, out = pool[exs[i]], []
            a = b = bisect_left(js, i)
            tol = max(0.1, 0.3 * cush[i])
            while len(out) < ncont:                              # les plus proches dans le temps d'abord, de part et d'autre
                da = i - js[a - 1] if a > 0 else win + 1
                db = js[b] - i if b < len(js) else win + 1
                if min(da, db) > win:
                    break
                if da <= db:
                    a -= 1
                    j = js[a]
                else:
                    j = js[b]
                    b += 1
                if j != i and abs(rr[j] / rr[i] - 1) <= 0.3 and abs(vr[j] / vr[i] - 1) <= 0.3 and abs(cush[j] - cush[i]) <= tol:
                    out.append(j)
            return out

        evs = [i for i in range(n, N - 1) if side[i] == name and rr[i] and vr[i]]
        recs = []                                              # (i, au plus bas / haut, {h: (résultat, moyenne des témoins) x 3}, forte)
        for i in evs:
            ctl = controls(i)
            if len(ctl) < 3:
                continue
            per = {}
            for hz in H:
                x = outcome(i, hz, sgn)
                ys = [y for y in (outcome(j, hz, sgn) for j in ctl) if y is not None]
                if x is None or not ys:
                    continue
                per[hz] = tuple((x[q], sum(y[q] for y in ys) / len(ys)) for q in range(3))
            recs.append((i, exs[i], per, is_strong(z[i], vr[i])))

        def agg(sel, hz):
            g = [r[2][hz] for r in sel if hz in r[2]]
            ret = [x[2] for x in g]
            n_ = len(ret)
            dif = [x - y for x, y in ret]
            ok = n_ >= 30                                       # comme les taux : rien sous 30 cas
            md = sum(dif) / n_ if ok else None
            sd = math.sqrt(sum((q - md) ** 2 for q in dif) / (n_ - 1)) if ok else None
            return {"up": _paired([[x[0]] for x in g]), "hold": _paired([[x[1]] for x in g]),
                    "ret": {"n": n_, "mean": sum(x for x, _ in ret) / n_ if ok else None, "control": sum(y for _, y in ret) / n_ if ok else None,
                            "diff": md, "t": md / (sd / math.sqrt(n_)) if sd else None}}
        hs = {str(hz): agg(recs, hz) for hz in H}
        first = agg([r for r in recs if r[0] < half], primary)
        second = agg([r for r in recs if r[0] >= half], primary)
        extreme = agg([r for r in recs if r[1]], primary)
        strong = [r for r in recs if r[3]]                    # seulement les absorptions fortes (ce que montre le graphique)
        sa, s1, s2 = agg(strong, primary), agg([r for r in strong if r[0] < half], primary), agg([r for r in strong if r[0] >= half], primary)
        p = hs[str(primary)]
        res[name] = {"n": len(evs), "matched": len(recs), "extreme": sum(1 for r in recs if r[1]), "per1000": round(1000 * len(evs) / max(1, N - n), 2),
                     "h": hs, "first": first, "second": second, "extremeOnly": extreme,
                     "verdict": {"up": _verdict(p["up"], first["up"], second["up"]), "hold": _verdict(p["hold"], first["hold"], second["hold"])},
                     "strong": {"n": len(strong), "per1000": round(1000 * len(strong) / max(1, N - n), 2), "agg": sa, "first": s1, "second": s2,
                                "verdict": {"up": _verdict(sa["up"], s1["up"], s2["up"]), "hold": _verdict(sa["hold"], s1["hold"], s2["hold"])}}}
    base = {}
    for hz in H:                                              # taux de hausse de toutes les bougies (référence)
        ups = [int(c[k + hz] > c[k]) for k in range(n, N - hz)]
        base[str(hz)] = sum(ups) / len(ups) if ups else None
    return {"ready": True, "bars": N, "from": int(t[n]), "to": int(t[-1]), "step": int(bars.step), "zMin": z_min, "norm": n, "ext": ext,
            "horizons": H, "primary": primary, "bull": res["bull"], "bear": res["bear"], "base": base}


# ---------- textes ----------
def _pct(x):
    return "—" if x is None else f"{x * 100:.0f} %"


def _pts(x):
    return "—" if x is None else f"{x * 100:+.1f}".replace(".", ",").replace("-", "−") + " points"


def _num(x, dgt=1):
    return "—" if x is None else f"{x:.{dgt}f}".replace(".", ",").replace("-", "−")


def unit_label(step_ms: int) -> str:
    return {300_000: "5 minutes", 900_000: "15 minutes", 3_600_000: "1 heure", 14_400_000: "4 heures", 86_400_000: "1 jour"}.get(step_ms, "bougies")


VERDICT_TXT = {"net": "effet net et stable", "contraire": "effet CONTRAIRE, net et stable", "instable": "écart non confirmé sur les deux moitiés",
               "hasard": "pas d'écart démontré", "insuffisant": "trop peu de cas"}


def summary(st: dict, label: str = "") -> list:
    """Constats lisibles : [{side, verdict, text}] (verdict du sens pris sur l'horizon de référence)."""
    if not st or not st.get("ready"):
        return []
    out = []
    u = unit_label(st.get("step") or 0)
    hz = str(st["primary"])
    for side in ("bull", "bear"):
        s = st[side]
        p = s["h"][hz]
        up, hold = p["up"], p["hold"]
        mv = "monte" if side == "bull" else "baisse"
        ext = "plus bas" if side == "bull" else "plus haut"
        txt = (f"{SIDE_TXT[side]} ({label + ', ' if label else ''}bougies de {u}, {s['n']} cas) : dans les {st['primary']} bougies suivantes, le prix "
               f"{mv} {_pct(up['rate'])} du temps, contre {_pct(up['control'])} après une bougie semblable au flux ordinaire (écart {_pts(up['diff'])}, "
               f"statistique {_num(up['t'])}) : {VERDICT_TXT[s['verdict']['up']]}. Le {ext} de la bougie tient {_pct(hold['rate'])} du temps, contre "
               f"{_pct(hold['control'])} : {VERDICT_TXT[s['verdict']['hold']]}.")
        sg = s.get("strong")
        if sg and sg["agg"]["up"]["rate"] is not None:
            su = sg["agg"]["up"]
            txt += (f" Les fortes seulement ({sg['n']} cas, celles que le graphique montre par défaut) : le prix {mv} {_pct(su['rate'])} du temps, "
                    f"contre {_pct(su['control'])} : {VERDICT_TXT[sg['verdict']['up']]}.")
        out.append({"side": side, "verdict": s["verdict"]["up"], "holdVerdict": s["verdict"]["hold"], "text": txt})
    return out


def compact(st: dict):
    """Ce que le graphique et la Lecture affichent : par côté, taux à l'horizon de référence et verdicts."""
    if not st or not st.get("ready"):
        return None
    hz = str(st["primary"])
    out = {"step": st["step"], "unit": unit_label(st["step"]), "from": st["from"], "to": st["to"], "bars": st["bars"], "primary": st["primary"]}
    for side in ("bull", "bear"):
        s = st[side]
        p = s["h"][hz]
        out[side] = {"n": s["n"], "up": p["up"]["rate"], "upCtl": p["up"]["control"], "hold": p["hold"]["rate"], "holdCtl": p["hold"]["control"],
                     "verdict": s["verdict"]["up"], "holdVerdict": s["verdict"]["hold"]}
        sg = s.get("strong")
        if sg:
            a = sg["agg"]
            out[side]["strong"] = {"n": sg["n"], "up": a["up"]["rate"], "upCtl": a["up"]["control"], "hold": a["hold"]["rate"], "holdCtl": a["hold"]["control"],
                                   "verdict": sg["verdict"]["up"], "holdVerdict": sg["verdict"]["hold"]}
    return out


def _day(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


TF_ORDER = ("5m", "15m", "1h", "4h", "1d")


def report(label: str, tfs: dict, source: str, origin: str, computed_at: int, seconds: float | None = None) -> dict:
    """Rapport « absorption » (page Backtest) : une mesure par unité de temps, faite par tools/run_absorption_study.py sur l'historique 1 minute de
    Binance Vision."""
    ok = {tf: st for tf, st in tfs.items() if st and st.get("ready")}
    sums = []
    for tf in sorted(ok, key=lambda x: TF_ORDER.index(x) if x in TF_ORDER else 9):
        sums += [{**x, "tf": tf} for x in summary(ok[tf], label)]
    order = {"net": 0, "contraire": 1, "instable": 2, "hasard": 3, "insuffisant": 4}
    sums.sort(key=lambda x: (order.get(x["verdict"], 9), TF_ORDER.index(x["tf"]) if x["tf"] in TF_ORDER else 9))
    first = sums[0]["text"] if sums else "pas assez d'historique au vrai delta."
    f0 = min((st["from"] for st in ok.values()), default=None)
    f1 = max((st["to"] for st in ok.values()), default=None)
    return {"symbol": label, "kind": "absorption", "label": label, "version": VERSION, "origin": origin, "source": source,
            "computedAt": computed_at, "seconds": seconds, "period": {"from": f0, "to": f1, "text": f"{_day(f0)} → {_day(f1)}" if f0 else "—"},
            "verdict": {"text": "Absorptions (gros ordres encaissés à un bout de la bougie). " + first}, "tfs": tfs, "summary": sums}
