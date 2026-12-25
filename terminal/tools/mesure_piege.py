#!/usr/bin/env python3
"""V72 : ce qu'annonce « Qui est piégé ? » (engine/piege.py), mesuré sur 31 cryptos depuis fin 2021 avec le MÊME code que la page Quant.

  python tools/mesure_swing.py --telecharge     # une fois : les archives publiques de Binance (les mêmes que pour la règle des idées)
  python tools/mesure_piege.py                  # refait le rapport (une minute environ) -> data_local/reports/piege_ALL.json

Deux questions, toutes les 8 heures, sans rien régler (les seuils sont ceux de la page) :
  1. un côté est piégé et nombreux (au moins 70 % de ses positions du mois perdent, et la foule est de son côté) : où va le prix ensuite ?
  2. beaucoup de levier vient d'être ajouté : combien de positions se ferment quand le prix baisse ?
Comparaison au hasard : les mêmes états, décalés dans le temps (400 tirages)."""
from __future__ import annotations
import argparse
import csv
import gzip
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.files import write_text  # noqa: E402
from engine import piege as pg  # noqa: E402

DAYS = (3, 7, 14)
EVERY = 8                                               # heures entre deux points
RUN_H = 72                                              # une baisse est suivie 72 heures
DRAWS = 400
year = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).year
mean = lambda L: sum(L) / len(L) if L else None


def load(folder: Path, sym: str):
    """Bougies d'une heure sans trou, intérêt ouvert et rapport des comptes à la clôture de chacune."""
    B, oi, ls = [], {}, {}
    with gzip.open(folder / f"{sym}.csv.gz", "rt", encoding="utf-8") as f:
        for r in csv.reader(f):
            if r[0][:1].isdigit():
                t, h, l, c = int(r[0]), float(r[2]), float(r[3]), float(r[4])
                while B and t > B[-1][0] + pg.HOUR:
                    B.append((B[-1][0] + pg.HOUR, B[-1][3], B[-1][3], B[-1][3]))
                B.append((t, h, l, c))
                if r[8]:
                    oi[t + pg.HOUR] = float(r[8])
                if r[9]:
                    ls[t + pg.HOUR] = float(r[9])
    return B, oi, ls


def scan(job):
    """Tous les points d'une crypto : [(heure, état, prix dans 3, 7 et 14 jours en variation)], et les baisses d'au moins 5 % qui suivent."""
    folder, sym = job
    B, oi, ls = load(Path(folder), sym)
    P = pg.Positions(B, oi.get)
    n, out, falls, K = len(P), [], [], pg.MONTH // 4
    R = [ls.get(int(P.t[i]), pg.NAN) for i in range(3, n, 4)]           # un relevé toutes les 4 heures, comme dans le terminal
    for i in range(pg.MONTH + 7, n - 24 * DAYS[0], EVERY):
        x, _ = pg.crowd_gap(R[max(0, (i - 3) // 4 + 1 - K):(i - 3) // 4 + 1])
        loss = P.losing_at(i, P.c[i])
        if x is None or loss is None:
            continue
        code, s = pg.verdict(loss, x), pg.side_of(loss)
        out.append((int(P.t[i]), code, s, [P.c[i + 24 * d] / P.c[i] - 1.0 if i + 24 * d < n else None for d in DAYS]))
        if i > pg.RANK_H and i + RUN_H < n and i % 24 == 7:
            lo = min(range(i + 1, i + RUN_H + 1), key=P.l.__getitem__)
            m, a, b = 1.0 - P.l[lo] / P.c[i], P.oi[i], P.oi[lo]
            if 0.05 <= m < 0.12 and a == a and b == b:
                _, rank = P.lever_rank(7, i)
                if rank is not None:
                    falls.append((rank, max(-0.6, min(0.6, b / a - 1.0))))
    return sym, out, falls


def side_stats(R: dict, side: int, syms, base) -> dict:
    """Après chaque moment où ce côté est piégé : variation moyenne du prix, et part des fois où il a bougé contre ce côté."""
    L = [(t, r) for s in syms for t, code, sd, r in R[s] if code == "fort" and sd == side]
    out = {"n": len(L), "share": len(L) / max(1, sum(len(R[s]) for s in syms))}
    for k, d in enumerate(DAYS):
        v = [r[k] for _, r in L if r[k] is not None]
        out[f"d{d}"] = {"avg": mean(v), "right": mean([1.0 if -side * x > 0 else 0.0 for x in v]), "base": mean(base[k]), "baseRight": mean([1.0 if -side * x > 0 else 0.0 for x in base[k]])}
    return out


def study(folder: Path, workers: int, say=lambda m: None) -> dict:
    syms = sorted(p.name[:-7] for p in folder.glob("*USDT.csv.gz"))
    if not syms:
        raise SystemExit(f"Aucune donnée dans {folder} : lance d'abord tools/mesure_swing.py --telecharge")
    R, F = {}, []
    with ProcessPoolExecutor(workers) as ex:
        for sym, out, falls in ex.map(scan, [(str(folder), s) for s in syms]):
            R[sym] = out
            F += falls
    say(f"{sum(map(len, R.values()))} moments, {len(F)} baisses de 5 à 12 %")
    pool = lambda S: [[r[k] for s in S for _, _, _, r in R[s] if r[k] is not None] for k in range(len(DAYS))]
    base = pool(syms)
    rows = {nm: side_stats(R, sd, syms, base) for nm, sd in (("long", 1), ("short", -1))}
    Y = {}
    for nm, sd in (("long", 1), ("short", -1)):
        Y[nm] = []
        for y in sorted({year(t) for s in syms for t, *_ in R[s]}):
            a = [r[1] for s in syms for t, c, d, r in R[s] if c == "fort" and d == sd and r[1] is not None and year(t) == y]
            b = [r[1] for s in syms for t, _, _, r in R[s] if r[1] is not None and year(t) == y]
            if len(a) >= 500:
                Y[nm].append([y, round(mean(a) - mean(b), 5), len(a)])
    pairs = {s[:-4]: {nm: side_stats(R, sd, [s], pool([s])) for nm, sd in (("long", 1), ("short", -1))} for s in ("BTCUSDT", "SOLUSDT", "PUMPUSDT") if s in R}
    rng, beat = random.Random(72), {"long": 0, "short": 0}
    for _ in range(DRAWS):                                              # les états de chaque crypto, décalés tous ensemble dans le temps
        f, acc = rng.uniform(0.05, 0.95), {1: [0.0, 0], -1: [0.0, 0]}
        for s in syms:
            L = R[s]
            k = int(f * len(L))
            for j, (_, c, d, _) in enumerate(L):
                if c == "fort":
                    r = L[(j + k) % len(L)][3][1]
                    if r is not None:
                        acc[d][0] += r
                        acc[d][1] += 1
        beat["long"] += rows["long"]["d7"]["avg"] < acc[1][0] / max(1, acc[1][1])
        beat["short"] += rows["short"]["d7"]["avg"] > acc[-1][0] / max(1, acc[-1][1])
    hot, cold = [x for r, x in F if r >= 0.8], [x for r, x in F if r < 0.8]
    fr = lambda x, k=1: f"{x:.{k}f}".replace(".", ",")
    a, b = rows["long"]["d7"], rows["short"]["d7"]
    ok = a["avg"] < a["base"] and b["avg"] > b["base"] and min(beat.values()) >= 0.9 * DRAWS
    return {"kind": "piege", "version": 1, "label": "ALL", "assets": [k for k in pairs], "coins": len(syms), "source": "Binance perpétuel (bougies d'une heure, intérêt ouvert, comptes)",
            "period": {"start": min(t for s in syms for t, *_ in R[s]), "end": max(t for s in syms for t, *_ in R[s])}, "rules": {"loss": pg.LOSS, "crowd": pg.CROWD, "month": pg.MONTH},
            "rows": rows, "years": Y, "pairs": pairs, "control": {"draws": DRAWS, "long": beat["long"] / DRAWS, "short": beat["short"] / DRAWS},
            "lever": {"hot": {"n": len(hot), "oi": mean(hot)}, "cold": {"n": len(cold), "oi": mean(cold)}, "rank": 0.8},
            "verdict": {"level": "mid" if ok else "no",
                        "text": f"Sur {len(syms)} cryptos : quand les acheteurs sont piégés et nombreux, le prix fait en moyenne {fr(100 * a['avg'])} % en 7 jours (d'habitude {fr(100 * a['base'])} %) ; quand ce sont les "
                                f"vendeurs, {fr(100 * b['avg'])} %. Un vent moyen, pas un signal : le prix va dans ce sens {100 * a['right']:.0f} et {100 * b['right']:.0f} fois sur 100 (d'habitude "
                                f"{100 * a['baseRight']:.0f} et {100 * b['baseRight']:.0f})."}}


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
    f = Path(a.out) / "piege_ALL.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    write_text(f, json.dumps(rep, ensure_ascii=False, separators=(",", ":")))
    say(f"rapport : {f}")
    print(rep["verdict"]["text"])


if __name__ == "__main__":
    main()
