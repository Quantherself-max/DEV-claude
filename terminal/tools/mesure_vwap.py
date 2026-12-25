#!/usr/bin/env python3
"""V72 : ce que valent les étoiles des VWAP (engine/vwapx.WEIGHT), mesuré sur le Bitcoin depuis 2012 et sur 31 cryptos depuis fin 2021.

  python tools/mesure_swing.py --telecharge     # une fois : les archives publiques de Binance (les mêmes que pour la règle des idées)
  python tools/mesure_vwap.py                   # refait le rapport (une minute environ) -> data_local/reports/vwap_ALL.json

Deux questions, une lecture par jour à 0 h UTC :
  1. le prix est au-dessus ou en dessous d'une VWAP : est-ce que cela change la suite (7 et 14 jours) ? Mesuré selon l'ÂGE de la VWAP, c'est-à-dire
     le nombre de jours depuis son départ : c'est lui qui compte, pas son nom (le 5 janvier, celle de l'année n'a que cinq jours de volume) ;
  2. quand le prix revient sur une VWAP, est-il repoussé plus souvent que par la même ligne décalée, posée n'importe où ?
Les étoiles : l'effet de chaque âge rapporté au plus fort, moyenné sur les deux jeux de données et les deux durées. À partir de 10 % : une étoile ;
un tiers : deux ; deux tiers : trois."""
from __future__ import annotations
import argparse
import csv
import gzip
import json
import math
import random
import sys
import time
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.files import write_text  # noqa: E402
from data.longhist import LongHistory  # noqa: E402
from engine import vwapx  # noqa: E402

DAY, HOUR = 86_400_000, 3_600_000
AGES = (1, 3, 7, 14, 30, 45, 60, 90, 120, 180, 270, 365, 545, 730)
HZ = (7, 14)                                            # durées regardées : celles des idées du terminal
BLOCK = 28                                              # jours : les lectures d'un même mois lunaire se ressemblent, elles comptent ensemble dans l'incertitude
BTC_FROM = 15340                                        # 1er janvier 2012 (numéro du jour) : avant, le marché tenait dans une poche
DRAWS, FAR, BACK = 300, 0.5, 0.5                        # tirages au hasard ; contacts : écart avant le retour, et recul à faire (en amplitudes d'une journée)
SHIFTS = (-2.0, -1.0, 1.0, 2.0)
NAMES = {"D": "jour", "W": "semaine", "M": "mois", "Q": "trimestre", "Y": "année"}
year = lambda d: datetime.fromtimestamp(d * 86400, timezone.utc).year


def hours(folder: Path, sym: str) -> list:
    """Bougies d'une heure sans trou : [(ouverture, plus haut, plus bas, clôture, volume, dollars)]."""
    B = []
    with gzip.open(folder / f"{sym}.csv.gz", "rt", encoding="utf-8") as f:
        for r in csv.reader(f):
            if r[0][:1].isdigit():
                t, h, l, c, v, q = int(r[0]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[6])
                while B and t > B[-1][0] + HOUR:
                    x = B[-1]
                    B.append((x[0] + HOUR, x[3], x[3], x[3], 0.0, 0.0))
                B.append((t, h, l, c, v, q))
    return B


def daily(B: list) -> list:
    """Jours entiers : [(jour, clôture, volume, dollars)]."""
    out = []
    for t, _, _, c, v, q in B:
        d = t // DAY
        if not out or out[-1][0] != d:
            out.append([d, c, 0.0, 0.0, 0])
        x = out[-1]
        x[1], x[2], x[3], x[4] = c, x[2] + v, x[3] + q, x[4] + 1
    return [tuple(x[:4]) for x in out if x[4] == 24]


def bitcoin() -> list:
    """Jours du Bitcoin livrés avec le terminal, une série par bourse : des volumes de deux bourses ne s'additionnent pas."""
    D, out, src = LongHistory("BTCUSDT").days, [], None
    for d, s, c, v, q in zip(D.d, D.src, D.c, D.v, D.q):
        if d < BTC_FROM or v <= 0:
            continue
        if s != src or out[-1][-1][0] != d - 1:
            out.append([])
            src = s
        out[-1].append((d, c, v, q))
    return [x for x in out if len(x) > 60]


def sides(S: list) -> dict:
    """{âge : [(jour, au-dessus ?, rendement 7 j, rendement 14 j)]} pour une série de jours."""
    V, Q = [0.0], [0.0]
    for _, _, v, q in S:
        V.append(V[-1] + v)
        Q.append(Q[-1] + q)
    n, out = len(S), {a: [] for a in AGES}
    for i in range(n - max(HZ)):
        d, c = S[i][0], S[i][1]
        R = [100 * math.log(S[i + h][1] / c) for h in HZ]
        for a in AGES:
            if a <= i + 1 and V[i + 1] > V[i + 1 - a]:
                w = (Q[i + 1] - Q[i + 1 - a]) / (V[i + 1] - V[i + 1 - a])
                if c != w:
                    out[a].append((d, c > w, *R))
    return out


def gap(L: list, k: int) -> tuple:
    """Rendement moyen au-dessus moins en dessous (en %), et son incertitude : les lectures d'un même bloc de jours varient ensemble."""
    up, dn = [x for x in L if x[1]], [x for x in L if not x[1]]
    if len(up) < 30 or len(dn) < 30:
        return None, None
    a, b = sum(x[2 + k] for x in up) / len(up), sum(x[2 + k] for x in dn) / len(dn)
    E = {}
    for x in L:
        g = x[0] // BLOCK
        E[g] = E.get(g, 0.0) + ((x[2 + k] - a) / len(up) if x[1] else -(x[2 + k] - b) / len(dn))
    return a - b, math.sqrt(sum(e * e for e in E.values()))


def curve(series: list) -> dict:
    """Pour chaque âge : écart à 7 et 14 jours avec son incertitude."""
    T = [sides(S) for S in series]
    L = {a: [x for t in T for x in t[a]] for a in AGES}
    return {"n": [len(L[a]) for a in AGES], **{f"d{h}": [[round(v, 3) if v is not None else None for v in gap(L[a], k)] for a in AGES] for k, h in enumerate(HZ)}}, T


def chance(T: list, age: int, k: int, real: float) -> float:
    """Part des tirages où les mêmes côtés, décalés dans le temps (toutes les séries du même pas), font moins bien que la mesure."""
    rng, worse = random.Random(72), 0
    for _ in range(DRAWS):
        f, U, N, D, M = rng.uniform(0.05, 0.95), 0.0, 0, 0.0, 0
        for t in T:
            L = t[age]
            s = int(f * len(L))
            for i, x in enumerate(L):
                if L[i - s][1]:
                    U, N = U + x[2 + k], N + 1
                else:
                    D, M = D + x[2 + k], M + 1
        worse += U / max(N, 1) - D / max(M, 1) < real
    return worse / DRAWS


def contacts(job) -> dict:
    """{période : [[repoussés, contacts] de la VWAP, les mêmes pour les lignes décalées]} d'une crypto."""
    folder, sym = job
    B = hours(Path(folder), sym)
    ends = [t + HOUR for t, *_ in B]
    A = [0.0] * len(B)                                  # amplitude moyenne des 14 derniers jours finis
    rng, hi, lo, d0 = [], -1e99, 1e99, B[0][0] // DAY
    for i, (t, h, l, *_ ) in enumerate(B):
        if t // DAY != d0:
            rng.append(hi - lo)
            hi, lo, d0 = -1e99, 1e99, t // DAY
        hi, lo = max(hi, h), min(lo, l)
        A[i] = sum(rng[-14:]) / len(rng[-14:]) if len(rng) >= 5 else 0.0
    out = {}
    for kind in NAMES:
        W, V, Q, key = [], 0.0, 0.0, None               # VWAP de la période à la fin de chaque heure
        for t, _, _, c, v, q in B:
            x = vwapx.period_key(kind, t)
            if x != key:
                key, V, Q = x, 0.0, 0.0
            V, Q = V + v, Q + q
            W.append(Q / V if V > 0 else c)
        P = [vwapx.period_key(kind, t) for t, *_ in B]
        first = bisect_right([1 if p != P[0] else 0 for p in P], 0)     # la première période est incomplète : elle ne compte pas
        res = [[0, 0], [0, 0]]
        for sh in (0.0,) + SHIFTS:
            a, b = walk(B, W, A, P, sh, first)
            res[sh != 0][0] += a
            res[sh != 0][1] += b
        out[kind] = res
    assert len(ends) == len(B)
    return out


def walk(B, W, A, P, shift: float, i: int) -> tuple:
    """Contacts avec la ligne W + shift x amplitude : (repoussés, contacts). Le prix s'en était écarté d'au moins FAR ; il est repoussé s'il repart
    de BACK avant de la traverser d'autant."""
    n, armed, won, tot = len(B), 0, 0, 0
    i += 1
    while i < n:
        u = A[i - 1]
        if u <= 0 or P[i - 1] != P[max(i - 2, 0)]:
            armed = 0
        if u <= 0:
            i += 1
            continue
        a, c = W[i - 1] + shift * u, B[i - 1][3]
        gone = c - a
        if armed and (B[i][2] <= a <= B[i][1] or (gone > 0) != (armed > 0)):
            up, top, low, j = armed > 0, a + BACK * u, a - BACK * u, i
            while j < n and j < i + 720:
                _, h, l, x, *_ = B[j]
                bad = l <= low if up else h >= top
                good = (h >= top if up else l <= low) if j > i else (x >= top if up else x <= low)
                if bad or good:
                    won, tot = won + (not bad), tot + 1
                    break
                j += 1
            armed, i = 0, j + 1
            continue
        if abs(gone) >= FAR * u:
            armed = 1 if gone > 0 else -1
        i += 1
    return won, tot


def series_of(job) -> list:
    return daily(hours(Path(job[0]), job[1]))


def scores(*curves) -> list:
    """Importance de chaque âge entre 0 et 1 : son effet rapporté au plus fort, moyenné sur les jeux de données et les durées."""
    out = [0.0] * len(AGES)
    for C in curves:
        for h in HZ:
            v = [x[0] or 0.0 for x in C[f"d{h}"]]
            top = max(v)
            for i, x in enumerate(v):
                out[i] += max(0.0, x) / top / (len(curves) * len(HZ))
    return [round(x, 3) for x in out]


def study(folder: Path, workers: int, say=lambda m: None) -> dict:
    syms = sorted(p.name[:-7] for p in folder.glob("*USDT.csv.gz"))
    if not syms:
        raise SystemExit(f"Aucune donnée dans {folder} : lance d'abord tools/mesure_swing.py --telecharge")
    jobs = [(str(folder), s) for s in syms]
    with ProcessPoolExecutor(workers) as ex:
        coins = list(ex.map(series_of, jobs))
        say(f"{len(syms)} cryptos lues")
        touch = {k: [[0, 0], [0, 0]] for k in NAMES}
        for r in ex.map(contacts, jobs):
            for k, x in r.items():
                for a, b in zip(touch[k], x):
                    a[0], a[1] = a[0] + b[0], a[1] + b[1]
    say("contacts comptés")
    btc = bitcoin()
    A, TA = curve(btc)
    C, TC = curve(coins)
    s, best = scores(A, C), {}
    i = max(range(len(AGES)), key=s.__getitem__)
    for nm, T, X in (("btc", TA, A), ("coins", TC, C)):
        best[nm] = round(chance(T, AGES[i], 1, X["d14"][i][0]), 3)
    Y = {}                                              # l'écart à 14 jours, année par année, pour la VWAP la plus importante
    for nm, T in (("btc", TA), ("coins", TC)):
        L = [x for t in T for x in t[AGES[i]]]
        Y[nm] = [[y, round(g, 2)] for y in sorted({year(x[0]) for x in L}) for g, _ in [gap([x for x in L if year(x[0]) == y], 1)] if g is not None]
    rate = lambda x: x[0] / max(1, x[1])
    fr = lambda x, k=1: f"{x:.{k}f}".replace(".", ",")
    hold = {k: {"n": x[0][1], "hold": round(rate(x[0]), 4), "chance": round(rate(x[1]), 4)} for k, x in touch.items()}
    mean = sum(h["hold"] * h["n"] for h in hold.values()) / sum(h["n"] for h in hold.values())
    good = min(best.values()) >= 0.9
    return {"kind": "vwap", "version": 1, "label": "ALL", "assets": ["BTC", "SOL", "PUMP"], "coins": len(syms), "source": "Bitcoin : Bitstamp puis Binance ; cryptos : Binance perpétuel",
            "period": {"start": btc[0][0][0] * DAY, "end": max(S[-1][0] for S in coins + btc) * DAY}, "coinsFrom": min(S[0][0] for S in coins) * DAY,
            "ages": list(AGES), "btc": A, "all": C, "score": s, "stars": [sum(x >= t for t in vwapx.THIRDS) for x in s], "best": {"age": AGES[i], "chance": best}, "years": Y, "contact": hold,
            "verdict": {"level": "mid" if good else "no",
                        "text": f"Au-dessus d'une VWAP de {AGES[i]} jours, le Bitcoin a fait en moyenne {fr(A['d14'][i][0])} points de mieux sur les 14 jours suivants qu'en dessous (depuis 2012) ; les {len(syms)} cryptos, "
                                f"{fr(C['d14'][i][0])} points (depuis 2021). Avant trois jours et après deux ans, presque rien. Aucune n'arrête le prix : il y est repoussé {100 * mean:.0f} fois sur 100, comme sur une ligne posée au hasard."}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", default=str(ROOT / "data_local" / "history" / "swing"))
    ap.add_argument("--out", default=str(ROOT / "data_local" / "reports"))
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args(argv)
    t0 = time.time()
    say = lambda m: print(f"[{time.time() - t0:5.0f} s] {m}", flush=True)
    rep = study(Path(a.history), a.workers, say)
    rep["computedAt"], rep["seconds"] = int(time.time() * 1000), int(time.time() - t0)
    f = Path(a.out) / "vwap_ALL.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    write_text(f, json.dumps(rep, ensure_ascii=False, separators=(",", ":")))
    say(f"rapport : {f}")
    print(rep["verdict"]["text"])


if __name__ == "__main__":
    main()
