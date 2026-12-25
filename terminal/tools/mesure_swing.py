#!/usr/bin/env python3
"""V72 : mesure de la règle des idées (engine/swing.py) sur 31 cryptos, de 2022 à aujourd'hui, avec le MÊME code que le direct.

  python tools/mesure_swing.py --telecharge     # une fois : archives publiques de Binance (environ 60 000 petits fichiers, une à deux heures),
                                                # bourse et peur (FRED), volatilité des options (Deribit). Aucune clé.
  python tools/mesure_swing.py                  # refait le rapport (quelques minutes) -> data_local/reports/swing_ALL.json

Deux lectures, sur tes paires (Bitcoin, Solana, PUMP, Ether, ZEC) :
  strict   « Sans tricher » : chaque 1er janvier, les faits, leurs seuils et la note à réunir sont réappris seulement avec les années d'avant
           (24 mesures candidates, rien de choisi à la main), puis joués sur l'année qui vient. Le résultat dépend un peu de la façon d'apprendre :
           75 sont essayées, les messages citent leur moyenne, et la page montre celle du milieu.
  finale   la règle du terminal, jouée sur toute la période : flattée, puisqu'elle a été choisie en connaissant ces années.
Compris partout : frais (0,05 % à l'entrée et à la sortie), glissement (0,02 % sur Bitcoin et Ether, 0,04 % ailleurs), funding réel, et le stop
compté d'abord quand stop et objectif sont touchés dans la même heure.
Comparaison au hasard : les mêmes trades (paire, sens, règle de sortie), placés à des clôtures tirées au sort dans la même période."""
from __future__ import annotations
import argparse
import csv
import gzip
import http.client
import io
import json
import math
import random
import sys
import time
import zipfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.files import write_text  # noqa: E402
from engine import swing as sw  # noqa: E402

H1, DAY, H4 = sw.HOUR, sw.DAY, sw.H4
PAIRS = ["BTCUSDT", "SOLUSDT", "PUMPUSDT", "ETHUSDT", "ZECUSDT"]
ALONE = ("ZECUSDT", "HYPEUSDT")                         # V74 : hors des 31 cryptos : mesurées seules, sur la vague des 31, sans rien leur faire apprendre ni compter
FEE = 0.0005                                            # par côté
VARIANTS = [(nf, keep, gap) for nf in (5, 6, 7, 8, 9) for keep in (0.3, 0.35, 0.4, 0.45, 0.5) for gap in (0, 168, 336)]
# nombre de faits gardés ; part des signaux gardée ; écart entre deux signaux d'une même crypto pour apprendre (heures, 0 : durée réelle du trade)
KEYS = ("mom14", "mom30", "fund", "crowd", "crowdZ", "vwW", "vwM", "vwQ", "vw30", "vw90", "oi1", "oi7", "oi14", "vol1", "cvd7", "cvd30", "rng55",
        "bMom30", "bVwW", "bVwM", "spx5", "vix5", "dvr", "dvol")
LATES = (4, 8, 12, 24, 36, 48, 72)                      # heures de retard à l'ouverture du terminal
DRAWS = 400
ms = lambda y, m=1, d=1: int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)
year = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).year
slip = lambda sym: 0.0002 if sym in ("BTCUSDT", "ETHUSDT") else 0.0004


# =====================================================================================================
#  Lecture : une paire en bougies d'une heure (t, ouverture, haut, bas, clôture, volume, volume $, achats agressifs, intérêt ouvert, comptes, funding)
# =====================================================================================================
class Paire:
    def __init__(self, folder: Path, sym: str):
        self.sym = sym
        T, O, B, F, rows, oi, ls, fund = [], [], [], [0.0], [], {}, {}, []
        with gzip.open(folder / f"{sym}.csv.gz", "rt", encoding="utf-8") as f:
            for r in csv.reader(f):
                if r[0][:1].isdigit():
                    t, o, h, l, c, v, q, d = int(r[0]), *(float(x) for x in r[1:8])
                    while T and t > T[-1] + H1:                          # trou : prix inchangé, aucun volume
                        T.append(T[-1] + H1); O.append(B[-1][3]); B.append((T[-1], O[-1], O[-1], O[-1])); F.append(F[-1])
                    T.append(t); O.append(o); B.append((t, h, l, c)); F.append(F[-1] + float(r[10] or 0))
                    k = t // H4 * H4
                    if rows and rows[-1][0] == k:
                        w = rows[-1]
                        w[2], w[3], w[4], w[5], w[6], w[7] = max(w[2], h), min(w[3], l), c, w[5] + v, w[6] + q, w[7] + d
                    else:
                        rows.append([k, o, h, l, c, v, q, d])
                    end = t + H1
                    if r[8]:
                        oi[end] = float(r[8])
                    if r[9]:
                        ls[end] = float(r[9])
                    if r[10]:
                        fund.append((end, float(r[10])))
        if rows and T[0] % H4:
            rows.pop(0)                                                  # première bougie de 4 heures incomplète
        if rows and (T[-1] + H1) % H4:
            rows.pop()
        near = lambda d, e: next((d[e - k * H1] for k in range(4) if e - k * H1 in d), None)      # relevé manquant : le dernier, vieux de 3 heures au plus
        E = [r[0] + H4 for r in rows]
        self.t0, self.o, self.bars, self.f = T[0], O, B, F
        self.s = sw.Serie(sym, rows, {e: near(oi, e) for e in E}, {e: near(ls, e) for e in E}, fund)

    def play(self, T: int, side: int, risk: float, mult: float = 1.0, late: int = 0):
        """Entrée à l'ouverture de l'heure T (ou `late` heures après, avec les niveaux d'origine). {r, how, end, hours} net de frais ; r None : pas fini ;
        None : impossible ; « raté » : idée trop avancée pour être reprise."""
        k = (T - self.t0) // H1
        a = k + late
        if k < 0 or a >= len(self.o):
            return None
        e, z = self.o[k], T + sw.HOLD_H * H1
        stop, tp1, tp2, ent = e - side * risk, e + side * sw.TP1_R * risk, e + side * sw.TP2_R * risk, self.o[a]
        if late:
            code = sw.late({"t": T, "side": side, "risk": risk, "entry": e, "stop": stop, "tp1": tp1}, self.bars[k:a], ent, T + late * H1)[0]
            if code != "ok":
                return "raté"
        bars = self.bars[a:k + sw.HOLD_H]
        g = sw.play(bars, side, ent, stop, tp1, tp2, z)
        if g["how"] is None:
            return {"r": None, "how": None, "end": None, "hours": None}
        x = side * (ent - stop)                                          # risque vrai de cette entrée
        paid = lambda t: side * ent * (self.f[min(len(self.f) - 1, (t - self.t0) // H1)] - self.f[a]) / x
        cost = ent * 2 * (FEE + slip(self.sym)) / x * mult + (paid(g["end"]) if g["t1"] is None else 0.5 * paid(g["t1"]) + 0.5 * paid(g["end"]))
        return {"r": g["r"] - cost, "how": g["how"], "end": g["end"], "hours": (g["end"] - T) // H1 + (0 if g["how"].endswith("temps") else 1)}


class Dehors(sw.Contexte):
    """Contexte du direct, plus la peur en bourse (VIX), candidate de l'apprentissage."""
    def __init__(self, folder: Path):
        def read(name):
            with open(folder / name, encoding="utf-8") as f:
                return [(int(r[0]), float(r[1])) for r in csv.reader(f) if r and r[0][:1].isdigit()]
        super().__init__(read("sp500.csv"), read("dvol.csv"))
        rows = sorted((t + DAY, v) for t, v in read("vix.csv"))
        self.vix = [t for t, _ in rows], [v for _, v in rows]

    def at(self, T: int) -> dict:
        k = self._k(self.vix, T)
        return {**super().at(T), "vix5": self.vix[1][k] - self.vix[1][k - 5] if k >= 5 else None}


def wide(S, i: int, B, j: int, ctx: dict) -> dict:
    """Les 24 mesures candidates : celles du terminal, plus les 7 qu'il n'a pas retenues."""
    D, m = sw.PER_DAY, sw.measures(S, i, B, j, ctx)
    logs = [math.log(x) for x in S.ls[max(0, i + 1 - 30 * D):i + 1] if x == x]
    z = None
    if S.ls[i] == S.ls[i] and len(logs) >= 15 * D:
        a = sum(logs) / len(logs)
        z = (math.log(S.ls[i]) - a) / math.sqrt(max(sum((x - a) ** 2 for x in logs) / len(logs), 1e-12))
    w, y = i + 1 - 55 * D, S.cq[i + 1] - S.cq[max(0, i + 1 - 30 * D)]
    lo, hi = (min(S.l[w:i + 1]), max(S.h[w:i + 1])) if w >= 0 else (0, 0)
    m.update(crowdZ=z, vw30=S.far(i, S.vwap(i, i + 1 - 30 * D)), vw90=S.far(i, S.vwap(i, i + 1 - 90 * D)), cvd30=S.cvd(i, 30),
             vol1=(S.cq[i + 1] - S.cq[i + 1 - D]) * 30 / y if y > 0 else None, rng55=(S.c[i] - lo) / (hi - lo) if hi > lo else None)
    return m


# =====================================================================================================
#  Tous les signaux des 31 cryptos, chacun avec le résultat du trade pris sur elle (sert seulement à apprendre)
# =====================================================================================================
G: dict = {}


def _init(folder, sigs=None, extra=()):
    G["dir"], G["ctx"], G["sigs"], G["extra"] = folder, Dehors(folder), sigs, list(extra)
    if sigs is None:
        G["btc"] = Paire(folder, "BTCUSDT").s
    else:
        G["P"] = {s: Paire(folder, s) for s in {*PAIRS, *sw.MARKET, *(x["sym"] for x in G["extra"])}}


def scan(job):
    sym, t0 = job
    p, B, C = Paire(G["dir"], sym), G["btc"], G["ctx"]
    S, out = p.s, []
    for i in range(sw.WARM, len(S)):
        T = S.end(i)
        c = sw.candidate(S, i) if T >= t0 else None
        if c:
            m = wide(S, i, B, B.at(T), C.at(T))
            n, known, facts = sw.score(c[0], m)
            g = p.play(T, sw.SIDE[c[0]], sw.STOP_ATR * S.atr[i]) or {"r": None, "hours": None}
            out.append({"sym": sym, "t": T, "setup": c[0], "side": sw.SIDE[c[0]], "pts": n, "known": known, "facts": facts, "m": m, "ev": c[1], "r": g["r"], "hours": g["hours"]})
    return out


# =====================================================================================================
#  Apprentissage « sans tricher »
# =====================================================================================================
def spaced(L: list, gap: int = 0) -> list:
    """Signaux qui ne se chevauchent pas : un trade à la fois par crypto et par sens."""
    last, out = {}, []
    for s in L:
        k = s["sym"], s["side"]
        if s["t"] >= last.get(k, 0):
            last[k] = s["t"] + (gap or s["hours"] or sw.HOLD_H) * H1
            out.append(s)
    return out


def tstat(L: list) -> tuple:
    """(gain moyen, erreur type) : les trades d'une même semaine comptent comme un seul paquet, ils se ressemblent."""
    m, g = sum(s["r"] for s in L) / len(L), defaultdict(float)
    for s in L:
        g[s["t"] // (7 * DAY)] += s["r"] - m
    return m, math.sqrt(sum(v * v for v in g.values())) / len(L)


def points(m: dict, F: list) -> int:
    return sum(1 for up, k, md in F if sw.finite(m.get(k)) and (m[k] > md) == up)


def learn(past: list, nf: int, keep: float) -> tuple:
    """(faits, note à réunir), tirés du passé seulement : seuil = médiane, sens = le côté qui a gagné, note = celle qui garde environ `keep` des signaux."""
    F = []
    for k in KEYS:
        v = [(s, s["m"].get(k)) for s in past if sw.finite(s["m"].get(k))]
        if len(v) < 60:
            continue
        md = median(x for _, x in v)
        a, b = [s for s, x in v if x > md], [s for s, x in v if x <= md]
        if len(a) >= 25 and len(b) >= 25:
            (ma, sa), (mb, sb) = tstat(a), tstat(b)
            F.append(((ma - mb) / math.hypot(sa, sb), k, md))
    F = [(t > 0, k, md) for t, k, md in sorted(F, key=lambda x: -abs(x[0]))[:nf]]
    n = [points(s["m"], F) for s in past]
    return F, next((z for z in range(nf, 0, -1) if sum(1 for x in n if x >= z) >= keep * len(n)), 1)


class Apprise(sw.Regle):
    """La règle de l'année, au même format que celle du terminal."""
    measures = staticmethod(wide)

    def __init__(self, F: dict, nf: int):
        self.F, self.need = F, (nf + 1) // 2
        self.score = lambda setup, m: (points(m, self.F[setup][0]), nf, {})


# =====================================================================================================
#  Portefeuille : sw.propose, comme en direct
# =====================================================================================================
def book(sigs: list, P: dict, C, t0: int, rule, pairs=None) -> list:
    """rule(T) : la règle en vigueur à cette date. Rend les idées données, avec leur résultat. pairs : PAIRS, ou une crypto mesurée seule."""
    pairs = pairs or PAIRS
    W, by, out, B = sw.Vague([s for s in sigs if s["sym"] not in ALONE]), defaultdict(list), [], []
    for s in sigs:
        if s["t"] >= t0 and sw.counts(s):
            by[s["t"]].append(s)
    series = {s: p.s for s, p in P.items()}
    for T in sorted(by):
        x = sw.propose(T, by[T], W, series, C, pairs, B, rule(T))
        g = P[x["sym"]].play(T, x["side"], x["risk"]) if x else None
        if g:
            B.append({"t": T, "sym": x["sym"], "side": x["side"], "end": g["end"]})
            out.append({"t": T, "sym": x["sym"], "side": x["side"], "setup": x["setup"], "risk": x["risk"], "own": x["own"], "wave": len(x["wave"]), **g})
    return out


def both(sigs: list, extra: list) -> list:
    """Les signaux des 31 et ceux des cryptos mesurées seules, dans l'ordre du temps."""
    return sorted([*sigs, *extra], key=lambda s: (s["t"], s["sym"]))


def strict(job) -> dict:
    """Une façon d'apprendre : une règle par année, tirée des années d'avant, puis le portefeuille de 2023 à aujourd'hui."""
    nf, keep, gap = job
    sigs, first = G["sigs"], ms(2023)
    done = [s for s in sigs if s["r"] is not None]
    R = {y: {k: learn(spaced([s for s in done if s["setup"] == k and s["t"] < ms(y) - 14 * DAY], gap), nf, keep) for k in sw.SIDE} for y in range(2023, year(sigs[-1]["t"]) + 1)}
    own = [{**s, "pts": 99 if points(s["m"], R[year(s["t"])][s["setup"]][0]) >= R[year(s["t"])][s["setup"]][1] else 0} for s in both(sigs, G["extra"]) if s["t"] >= first]
    rules = {y: Apprise(R[y], nf) for y in R}
    play = lambda pairs: book([s for s in own if s["sym"] not in ALONE or s["sym"] in pairs], G["P"], G["ctx"], first, lambda T: rules[year(T)], pairs)
    return {"facts": nf, "keep": keep, "gap": gap, "list": play(PAIRS), "alone": {s: play([s]) for s in ALONE if any(x["sym"] == s for x in G["extra"])},
            "rules": {str(y): {k: {"need": R[y][k][1], "facts": [[f[1], ">" if f[0] else "<", round(f[2], 4)] for f in R[y][k][0]]} for k in R[y]} for y in R}}


def brief(L: list, key="r") -> dict:
    v = [p[key] for p in L if p[key] is not None]
    if not v:
        return {"n": 0, "win": 0.0, "expR": 0.0}
    return {"n": len(v), "win": round(sum(1 for x in v if x > 0) / len(v), 4), "expR": round(sum(v) / len(v), 4)}


def delays(L: list, P: dict) -> list:
    """Le même trade pris plus tard, terminal rallumé : part des idées encore à prendre (règle sw.late), et leur résultat."""
    out, D = [], [p for p in L if p["r"] is not None]
    for h in LATES:
        seen = {}
        for p in D:
            k = p["sym"], p["t"], p["side"]
            if k not in seen:
                seen[k] = P[p["sym"]].play(p["t"], p["side"], p["risk"], late=h)
        g = [seen[(p["sym"], p["t"], p["side"])] for p in D]
        ok = [x for x in g if isinstance(x, dict) and x["r"] is not None]
        out.append({"h": h, "keep": round(len(ok) / max(1, sum(1 for x in g if x)), 4), **brief(ok)})
    return out


def view(L: list, P: dict, pool: dict, t0: int, end: int, late: list) -> dict:
    """Tout ce que la page Backtest dessine pour une lecture."""
    D = [p for p in L if p["r"] is not None]
    names = [s.replace("USDT", "") for s in PAIRS]
    fees = {"sans frais": 0.0, "frais normaux": 1.0, "frais doublés": 2.0}
    rnd, all_ = random.Random(72), []
    for _ in range(DRAWS):
        v = [rnd.choice(pool[(p["sym"], p["side"])][year(t0)]) for p in D]
        all_.append(sum(v) / len(v))
    mine, months = brief(D), (end - t0) / DAY / 30.44
    return {"start": t0, "end": end, "all": mine, "perMonth": round(len(L) / months, 2), "avgHours": round(sum(p["hours"] for p in D) / len(D), 1), "open": len(L) - len(D),
            "results": {k: sum(1 for p in D if p["how"] == k) for k in ("tp2", "tp1", "tp1temps", "temps", "stop")},
            "years": {str(y): brief([p for p in D if year(p["t"]) == y]) for y in range(year(t0), year(end) + 1)},
            "byAsset": {n: brief([p for p in D if p["sym"] == s]) for n, s in zip(names, PAIRS)},
            "bySide": {n: brief([p for p in D if p["side"] == d]) for n, d in (("long", 1), ("short", -1))},
            "bySetup": {k: brief([p for p in D if p["setup"] == k]) for k in sw.SIDE},
            "costs": {k: brief([P[p["sym"]].play(p["t"], p["side"], p["risk"], z) for p in D]) for k, z in fees.items()}, "late": late,
            "control": {"n": DRAWS, "expMean": round(sum(all_) / DRAWS, 4), "beat": round(sum(1 for x in all_ if x < mine["expR"]) / DRAWS, 4), "all": [round(x, 3) for x in sorted(all_)],
                        "win": round(sum(sum(1 for r in pool[(p["sym"], p["side"])][year(t0)] if r > 0) / len(pool[(p["sym"], p["side"])][year(t0)]) for p in D) / len(D), 4)},
            "trades": {"t0": D[0]["t"], "t": [(p["t"] - D[0]["t"]) // H1 for p in D], "hours": [p["hours"] for p in D], "asset": "".join(str(PAIRS.index(p["sym"])) for p in D),
                       "side": "".join("L" if p["side"] > 0 else "S" for p in D), "setup": "".join("a" if p["setup"] == "acheteurs" else "c" for p in D),
                       "result": "".join({"tp2": "2", "tp1": "1", "tp1temps": "d", "temps": "o", "stop": "s"}[p["how"]] for p in D), "r": [round(p["r"], 3) for p in D]}}


def study(folder: Path, workers: int, say=lambda m: None) -> dict:
    start, first = ms(2022), ms(2023)
    syms = [s for s in sw.UNIVERSE if (folder / f"{s}.csv.gz").exists()]
    missing = [s for s in (*sw.UNIVERSE, *ALONE) if not (folder / f"{s}.csv.gz").exists()]
    if missing or not all((folder / f).exists() for f in ("sp500.csv", "vix.csv", "dvol.csv")):
        raise SystemExit(f"Il manque des données dans {folder} ({', '.join(missing) or 'bourse ou volatilité'}). Lance d'abord :  python tools/mesure_swing.py --telecharge")
    say(f"signaux de {len(syms)} cryptos, à chaque clôture de 4 heures")
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(folder,)) as ex:
        sigs = sorted((s for r in ex.map(scan, [(s, start - 5 * DAY) for s in (*syms, *ALONE)]) for s in r), key=lambda s: (s["t"], s["sym"]))
    extra, sigs = [s for s in sigs if s["sym"] in ALONE], [s for s in sigs if s["sym"] not in ALONE]
    say(f"{len(sigs)} signaux")
    P, C = {s: Paire(folder, s) for s in (*PAIRS, *(m for m in sw.MARKET if m not in PAIRS))}, Dehors(folder)
    end = P["BTCUSDT"].t0 + len(P["BTCUSDT"].o) * H1
    pool = {(s, d): {y: [g["r"] for i in range(sw.WARM, len(P[s].s)) if P[s].s.end(i) >= ms(y) for g in [P[s].play(P[s].s.end(i), d, sw.STOP_ATR * P[s].s.atr[i])] if g and g["r"] is not None]
                     for y in (2022, 2023)} for s in PAIRS for d in (1, -1)}
    say("règle finale")
    final = book([s for s in both(sigs, extra) if s["sym"] in sw.UNIVERSE or s["sym"] in PAIRS], P, C, start, lambda T: sw.Regle)
    say(f"sans tricher : {len(VARIANTS)} façons d'apprendre")
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(folder, sigs, extra)) as ex:
        runs = list(ex.map(strict, VARIANTS))
    runs.sort(key=lambda r: brief(r["list"])["expR"])
    mid, every = runs[len(runs) // 2], [p for r in runs for p in r["list"]]
    m, wins, n = brief(every), sorted(brief(r["list"])["win"] for r in runs), len(runs)
    side = lambda d: {"win": round(100 * (q := brief([p for p in every if p["side"] == d]))["win"]), "r": round(q["expR"], 2), "n": round(q["n"] / n)}
    k0 = (start - P["BTCUSDT"].t0) // H1
    names = [s.replace("USDT", "") for s in PAIRS]
    V = {"strict": view(mid["list"], P, pool, first, end, delays(every, P)), "finale": view(final, P, pool, start, end, delays(final, P))}
    chance = {"win": round(100 * m["win"]), "r": round(m["expR"], 2), "n": round(m["n"] / n), "years": f"2023-{year(end)}", "lo": round(100 * wins[n // 10]), "hi": round(100 * wins[-n // 10]),
              "luck": round(100 * V["strict"]["control"]["win"]), "ways": n, "good": sum(1 for r in runs if brief(r["list"])["expR"] > 0), "sides": {"long": side(1), "short": side(-1)},
              "late": [[x["h"], round(100 * (x["win"] - m["win"]))] for x in V["strict"]["late"]]}
    def alone(sym):
        """Une crypto hors des 31, tradée seule : moyenne de toutes les façons d'apprendre, et combien d'entre elles gagnent."""
        L = [p for r in runs for p in r["alone"][sym]]
        q = brief(L)
        return {"win": round(100 * q["win"]), "r": round(q["expR"], 2), "n": round(q["n"] / n), "good": sum(1 for r in runs if brief(r["alone"][sym])["expR"] > 0), "ways": n,
                "years": f"{year(min(p['t'] for p in L))}-{year(end)}"}
    chance["alone"] = {s.replace("USDT", ""): alone(s) for s in ALONE if any(r["alone"].get(s) for r in runs)}
    fr = lambda x: f"{x:+.2f}".replace(".", ",").replace("-", "−")
    s, f = V["strict"], V["finale"]
    return {"kind": "swing", "version": 1, "label": "ALL", "assets": names, "coins": len(syms), "signals": len(sigs),
            "source": "Binance perpétuel (bougies d'une heure, intérêt ouvert, comptes, funding), S&P 500, volatilité des options",
            "period": {"start": start, "end": end, "split": first}, "hold": {"stepDays": 7, **{n: [round(P[n + "USDT"].o[k + d] / P[n + "USDT"].o[d], 4) for k in range(0, len(P[n + "USDT"].o) - d, 168)]
                                                                                               for n in ("BTC", "SOL") for d in [k0 + (P["BTCUSDT"].t0 - P[n + "USDT"].t0) // H1]}},
            "rules": {"stopAtr": sw.STOP_ATR, "tp1": sw.TP1_R, "tp2": sw.TP2_R, "holdH": sw.HOLD_H, "waveN": sw.WAVE_N, "waveH": sw.WAVE_H, "monthMax": sw.MONTH_MAX, "fee": FEE},
            "views": V, "shown": {k: mid[k] for k in ("facts", "keep", "gap", "rules")}, "chance": chance,
            "verdict": {"send": ["strict"], "level": "ok" if m["expR"] > 0 and s["control"]["beat"] >= 0.95 else "mid" if m["expR"] > 0 else "no",
                        "text": f"Règle réapprise chaque année sur le passé seulement : {chance['win']} trades gagnants sur 100 et {fr(m['expR'])} fois le risque par trade après frais, de 2023 à {year(end)}. "
                                f"Règle finale, flattée : {100 * f['all']['win']:.0f} sur 100 et {fr(f['all']['expR'])}."}}


# =====================================================================================================
#  Téléchargement
# =====================================================================================================
def download(folder: Path, syms, since: tuple, base: str, workers: int, say) -> None:
    from data import fred
    from ingest.venues import Deribit
    import urllib.error
    import urllib.request
    now = datetime.now(timezone.utc)
    day0 = datetime(*since, 1, tzinfo=timezone.utc)
    days = [day0 + timedelta(days=k) for k in range((now - day0).days)]
    months = sorted({(d.year, d.month) for d in days})

    def rows(path):
        for k in range(5):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, headers={"User-Agent": "liq-terminal/1.0"}), timeout=60) as r:
                    z = zipfile.ZipFile(io.BytesIO(r.read()))
                return [x for x in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode())) if x and x[0][:1].isdigit()]
            except urllib.error.HTTPError as e:
                if e.code in (403, 404):
                    return None
            except (OSError, http.client.HTTPException, zipfile.BadZipFile):      # V74 : téléchargement coupé au milieu : on recommence
                pass
            time.sleep(1.5 * (k + 1))
        raise SystemExit(f"Téléchargement impossible : {base}{path}")
    folder.mkdir(parents=True, exist_ok=True)
    save = lambda name, L: write_text(folder / name, "".join(f"{int(t)},{v}\n" for t, v in L))
    save("sp500.csv", fred.fetch("SP500", f"{day0:%Y-%m-%d}"))
    save("vix.csv", fred.fetch("VIXCLS", f"{day0:%Y-%m-%d}"))
    save("dvol.csv", [(r[0], r[4]) for r in Deribit().dvol("BTC", int(day0.timestamp() * 1000), int(now.timestamp() * 1000), "1D")])
    pre = "futures/um"
    with ThreadPoolExecutor(workers) as ex:
        for sym in syms:
            if (folder / f"{sym}.csv.gz").exists():
                continue
            K, M, F = {}, {}, {}
            got = dict(zip(months, ex.map(lambda ym: rows(f"{pre}/monthly/klines/{sym}/1h/{sym}-1h-{ym[0]}-{ym[1]:02d}.zip"), months)))
            late = [d for d in days if got[(d.year, d.month)] is None and (now - d).days < 70]                      # mois pas encore publié en une archive
            for L in [*got.values(), *ex.map(lambda d: rows(f"{pre}/daily/klines/{sym}/1h/{sym}-1h-{d:%Y-%m-%d}.zip"), late)]:
                for r in L or []:
                    K[int(r[0][:13])] = (*r[1:6], r[7], r[9])
            for L in ex.map(lambda d: rows(f"{pre}/daily/metrics/{sym}/{sym}-metrics-{d:%Y-%m-%d}.zip"), days):
                for r in L or []:
                    t = int(datetime.strptime(r[0][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)
                    h = -(-t // H1) * H1                                                                            # clôture de l'heure : dernier relevé connu
                    if h not in M or M[h][0] < t:
                        M[h] = (t, *(x if x not in ("", '""') and float(x) > 0 else "" for x in (r[2], r[6])))
            for L in ex.map(lambda ym: rows(f"{pre}/monthly/fundingRate/{sym}/{sym}-fundingRate-{ym[0]}-{ym[1]:02d}.zip"), months):
                for r in L or []:
                    F[round(int(r[0]) / H1) * H1] = r[2]
            tmp = folder / f"{sym}.part"
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                for t in sorted(K):
                    f.write(",".join([str(t), *K[t], *(M.get(t + H1) or (0, "", ""))[1:], F.get(t + H1, "")]) + "\n")
            tmp.replace(folder / f"{sym}.csv.gz")
            say(f"{sym} : {len(K)} heures, {len(M)} relevés, {len(F)} versements")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbols", nargs="*", help="avec --telecharge : seulement ces cryptos")
    ap.add_argument("--telecharge", action="store_true")
    ap.add_argument("--depuis", default="2021-10", help="premier mois téléchargé, AAAA-MM")
    ap.add_argument("--base", default="https://data.binance.vision/data/", help="adresse des archives (miroir)")
    ap.add_argument("--history", default=str(ROOT / "data_local" / "history" / "swing"))
    ap.add_argument("--out", default=str(ROOT / "data_local" / "reports"))
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args(argv)
    t0 = time.time()
    say = lambda m: print(f"[{time.time() - t0:5.0f} s] {m}", flush=True)
    if a.telecharge:
        y, m = (int(x) for x in a.depuis.split("-"))
        return download(Path(a.history), [s.upper() for s in a.symbols] or [*sw.UNIVERSE, *ALONE], (y, m), a.base, 4 * a.workers, say)
    rep = study(Path(a.history), a.workers, say)
    rep["computedAt"], rep["seconds"] = int(time.time() * 1000), int(time.time() - t0)
    f = Path(a.out) / "swing_ALL.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    write_text(f, json.dumps(rep, ensure_ascii=False, separators=(",", ":")))
    say(f"rapport : {f}")
    print(rep["verdict"]["text"])


if __name__ == "__main__":
    main()
