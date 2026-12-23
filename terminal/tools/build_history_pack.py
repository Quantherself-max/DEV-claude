#!/usr/bin/env python3
"""Fabrique les fichiers d'historique livrés avec le terminal (V70) : data/packs/<PAIRE>.pack. À lancer par le développeur, jamais par le terminal.

  python3 tools/build_history_pack.py BTCUSDT --perp <dossier d'archives 1m> --bitstamp <csv.gz> <csv> --gox <csv.gz>
  python3 tools/build_history_pack.py SOLUSDT --perp <dossier d'archives 1m>

Sources du bitcoin, une seule bourse par période (jamais deux volumes mélangés le même jour) :
  - Mt. Gox du 17 juillet 2010 au 30 avril 2013 : chaque transaction (bitcoincharts.com, copie de l'Internet Archive publiée par
    github.com/randypng/mtgox-history). Elle faisait 76 à 99 % des échanges en dollars. Les transactions du piratage du 19 juin 2011 (un cent),
    annulées par la bourse, n'y sont pas ; deux transactions aberrantes de 2010 (0,01 $ et 0,175 $ quand le prix était à 0,08 et 0,06 $) sont écartées.
    On quitte Mt. Gox le 1er mai 2013 : c'est le dernier moment où son prix est celui du marché (écart de 0,01 % avec Bitstamp) ; deux semaines plus
    tard, la saisie de ses comptes le fait dériver de 4 à 10 % au-dessus des autres bourses.
  - Bitstamp du 1er mai 2013 au 31 décembre 2019 : bougies d'une minute (« Bitstamp BTC/USD minute data », github.com/ff137, et Zielak,
    « Bitcoin Historical Data », Kaggle), identiques à 100 % aux transactions publiées par bitcoincharts sur les 1 981 420 minutes communes.
    La bourse a été fermée du 5 au 9 janvier 2015 (piratage) : aucun échange ces jours-là.
  - Perpétuel Binance depuis le 1er janvier 2020 : archives officielles d'une minute (data.binance.vision), sommes de contrôle vérifiées.
    Les derniers mois (--agg) sont refaits avec les archives aggTrades : le volume à chaque prix y vient de chaque transaction.
Tout est calculé avec les mêmes fonctions que le terminal (engine/vap.py, data/longhist.py) : un jour ajouté chez toi est fait comme ici."""
from __future__ import annotations
import argparse
import csv
import glob
import gzip
import io
import json
import multiprocessing
import os
import re
import sys
import time
import zipfile
from array import array
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from data import listing, longhist as lh  # noqa: E402
from data.trades import parse_day  # noqa: E402
from engine import vap  # noqa: E402
from engine.atr import Candle  # noqa: E402

DAY, HOUR, M1 = 86_400_000, 3_600_000, 60_000


def ms(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


GOX_END, STAMP_END = ms("2013-05-01"), ms("2020-01-01")


def by_day(rows):
    """Regroupe des lignes triées (t en ms d'abord) par jour UTC."""
    cur, out = None, []
    for r in rows:
        d = r[0] // DAY
        if d != cur:
            if out:
                yield cur, out
            cur, out = d, []
        out.append(r)
    if out:
        yield cur, out


def gox_trades(path):
    """(t, prix, volume), transactions aberrantes écartées (moins de la moitié ou plus du double de la médiane des dernières et prochaines)."""
    rows = []
    with gzip.open(path, "rt") as f:
        for ln in f:
            a = ln.split(",")
            p, v = float(a[1]), float(a[2])
            if p > 0 and v > 0:
                rows.append((int(a[0]) * 1000, p, v))
    rows.sort(key=lambda r: r[0])
    out, n = 0, len(rows)
    for i, r in enumerate(rows):
        a, b = max(0, i - 25), min(n, i + 26)
        near = sorted(x[1] for x in rows[a:b]) if r[1] < 0.6 * rows[a][1] or r[1] > 1.7 * rows[a][1] else None
        if near and not 0.5 <= r[1] / near[len(near) // 2] <= 2.0:
            print(f"  transaction écartée : {datetime.fromtimestamp(r[0] / 1000, timezone.utc):%Y-%m-%d %H:%M} à {r[1]} $ ({r[2]} BTC)")
            out += 1
            continue
        yield r


def stamp_minutes(paths, a, b):
    """(t, o, h, l, c, volume) des minutes où il y a eu des échanges."""
    for p in paths:
        op = gzip.open if str(p).endswith(".gz") else open
        with op(p, "rt") as f:
            rd = csv.reader(f)
            next(rd)
            for r in rd:
                t = int(float(r[0])) * 1000
                if a <= t < b and float(r[5]) > 0:
                    yield (t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))


def perp_minutes(folder, symbol):
    """(t, o, h, l, c, v, q, tb, bq) des archives officielles, dans l'ordre, sans doublon. Les archives mensuelles de SOL n'ont pas les 26 au
    28 février ni les 1er et 2 avril 2022 : les archives quotidiennes de ces jours-là, qui existent, les complètent."""
    first, months = listing.first_ms(symbol), {}
    for p in glob.glob(os.path.join(folder, "**", f"{symbol}-1m-*.zip"), recursive=True):
        months.setdefault(os.path.basename(p)[len(symbol) + 4:][:7], []).append(p)
    for m in sorted(months):
        rows = {}
        for p in sorted(months[m]):
            with zipfile.ZipFile(p) as z, z.open(z.namelist()[0]) as f:
                for ln in io.TextIOWrapper(f, "utf-8"):
                    a = ln.split(",")
                    if a[0][:1].isdigit() and int(a[0]) >= first:
                        rows[int(a[0])] = (int(a[0]), float(a[1]), float(a[2]), float(a[3]), float(a[4]), float(a[5]), float(a[7]), float(a[9]), float(a[10]))
        for t in sorted(rows):
            yield rows[t]


# Volume officiel des rares journées où l'archive d'une minute est incomplète (somme des 24 bougies d'une heure de la même archive, comparée jour
# par jour à l'archive d'un jour sur 2020-2026 : prix identiques partout, écart de volume supérieur à 0,1 % ces jours-là seulement).
FIX_VOLUME = {"BTCUSDT": {"2022-08-21": 424282.4, "2023-11-10": 299373.9, "2025-01-14": 210263.2, "2025-01-29": 169990.0},
              "SOLUSDT": {"2023-11-14": 67282542.0, "2025-01-14": 11120233.0, "2025-01-29": 19766679.0}}


STEP = {"BTCUSDT": (2.5, 0.1)}           # (pas de prix gardé, pas de cotation) ; les autres paires : leur pas de cotation


def exact_file(path):
    """Archive aggTrades d'un jour -> journée exacte (engine/vap.Exact) ; None si elle est vide."""
    d = int(datetime.strptime(re.search(r"aggTrades-(\d{4}-\d\d-\d\d)", os.path.basename(path)).group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) // 86400
    with open(path, "rb") as f:
        r = parse_day(f.read(), *STEP.get(re.search(r"([A-Z0-9]+)-aggTrades", os.path.basename(path)).group(1), (None, None)))
    if r is None:
        return None
    r[0].cover(d * DAY, (d + 1) * DAY)
    x = vap.exact_day(d, r[0])
    return x.d, x.step, x.tick, x.i0, x.buy, x.sell, x.v


def exact_days(symbol, pattern, keep):
    """{jour : histogramme fait avec chaque transaction} des archives aggTrades (une par processeur à la fois). `keep` : résultats gardés dans ce
    fichier, relus la fois suivante."""
    done = {}
    if os.path.exists(keep):
        with open(keep, encoding="utf-8") as f:
            for ln in f:
                x = json.loads(ln)
                done[x["d"]] = vap.Exact(x["d"], x["s"], x["t"], x["i"], array("H", x["b"]), array("H", x["a"]), x["v"])
    files = [p for p in sorted(glob.glob(pattern)) if f"{symbol}-aggTrades-" in os.path.basename(p)]
    todo = [p for p in files if int(datetime.strptime(re.search(r"aggTrades-(\d{4}-\d\d-\d\d)", p).group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) // 86400 not in done]
    if todo:
        with multiprocessing.Pool(max(1, (os.cpu_count() or 2) - 1)) as pool, open(keep, "a", encoding="utf-8") as f:
            for r in pool.imap_unordered(exact_file, todo):
                if r:
                    d, s, t, i, b, a, v = r
                    done[d] = vap.Exact(*r)
                    f.write(json.dumps({"d": d, "s": s, "t": t, "i": i, "b": list(b), "a": list(a), "v": v}, separators=(",", ":")) + "\n")
                    f.flush()
    return done


class Builder:
    def __init__(self, symbol, exact=None):
        self.exact, self.gaps = exact or {}, []                       # jours refaits avec chaque transaction ; écarts de volume avec la bougie du jour
        self.X = {}
        self.symbol, self.D, self.V, self.H = symbol, lh.Days(), {}, {}
        self.all = {}                                                # bourse -> [(jour, volume)] sur TOUTE sa durée (volume moyen de l'année)
        self.short = []

    def vol(self, src, d, v):
        self.all.setdefault(src, []).append((d, v))

    def day(self, src, d, ohlc, v, q, tb, bq, x):
        self.D.append(d, src, *ohlc, v, q, tb, bq)
        self.V.setdefault(lh.year_of(d), []).append(x)

    def hour(self, t, o, h, l, c, v, q):
        self.H.setdefault(datetime.fromtimestamp(t / 1000, timezone.utc).year, []).append((t, o, h, l, c, v, q))

    def gox(self, path):
        for d, rows in by_day(gox_trades(path)):
            v = sum(r[2] for r in rows)
            self.vol(0, d, v)
            if d * DAY >= GOX_END:
                continue
            x = vap.pack_day(d, vap.spread([(p, p, p, p, w, 0.0) for _, p, w in rows]))
            self.day(0, d, (rows[0][1], max(r[1] for r in rows), min(r[1] for r in rows), rows[-1][1]), v, sum(p * w for _, p, w in rows), 0.0, 0.0, x)
            hr = {}
            for r in rows:
                hr.setdefault(r[0] // HOUR, []).append(r)
            for h, rr in hr.items():
                self.hour(h * HOUR, rr[0][1], max(r[1] for r in rr), min(r[1] for r in rr), rr[-1][1], sum(r[2] for r in rr), sum(r[1] * r[2] for r in rr))

    def bitstamp(self, paths):
        for d, rows in by_day(stamp_minutes(paths, 0, STAMP_END + 183 * DAY)):
            v = sum(r[5] for r in rows)
            self.vol(1, d, v)
            if not GOX_END <= d * DAY < STAMP_END:
                continue
            x = vap.pack_day(d, vap.spread([(o, h, l, c, w, 0.0) for _, o, h, l, c, w in rows]))
            q = lambda rr: sum(r[5] * (r[1] + r[2] + r[3] + r[4]) / 4 for r in rr)
            self.day(1, d, (rows[0][1], max(r[2] for r in rows), min(r[3] for r in rows), rows[-1][4]), v, q(rows), 0.0, 0.0, x)
            hr = {}
            for r in rows:
                hr.setdefault(r[0] // HOUR, []).append(r)
            for h, rr in hr.items():
                self.hour(h * HOUR, rr[0][1], max(r[2] for r in rr), min(r[3] for r in rr), rr[-1][4], sum(r[5] for r in rr), q(rr))

    def perp(self, folder):
        for d, rows in by_day(perp_minutes(folder, self.symbol)):
            r = lh.day_from_minutes(d, [Candle(*r[:5], r[5], r[7], r[6], r[8]) for r in rows])
            if r is None:
                continue
            c, x = r
            v = FIX_VOLUME.get(self.symbol, {}).get(lh.iso(d))
            if v:                                                    # le volume manquant est réparti comme celui qu'on a
                k = v / c.v
                c.v, c.tb, c.q, c.bq, x.v = v, c.tb * k, c.q * k, c.bq * k, v
            y = self.exact.get(d)
            if y is not None:
                gap = (y.v / c.v - 1) * 100
                if abs(gap) <= 0.5:
                    y.v = c.v
                    x = y.day()
                    self.X.setdefault(lh.year_of(d), []).append(y)
                if abs(gap) > 0.001:
                    self.gaps.append([lh.iso(d), round(gap, 4)])
            if len(rows) < 1440:
                self.short.append([lh.iso(d), len(rows)])
            self.vol(2, d, c.v)
            self.day(2, d, (c.o, c.h, c.l, c.c), c.v, c.q, c.tb, c.bq, x)

    def finish(self, out):
        D = self.D
        for src, rows in self.all.items():                            # volume moyen de l'année qui entoure chaque jour, sur la même bourse
            ds = [r[0] for r in rows]
            ref = dict(zip(ds, lh.references(ds, [r[1] for r in rows])))
            open_from = ds[-1] - lh.HALF if src == 2 else 1 << 30       # six derniers mois : laissés vides, calculés par le terminal
            for i in range(len(D)):
                if D.src[i] == src:
                    D.ref[i] = ref[D.d[i]] if D.d[i] <= open_from else 0.0
        sec = {"days": D.blob()}
        dec = {}
        for y, rows in sorted(self.H.items()):
            dec[y] = 5 if y < 2013 else 2 if min(r[3] for r in rows) > 100 else 5
            sec[f"h1:{y}"] = lh.encode_hours(rows, dec[y])
        for y, days in sorted(self.V.items()):
            sec[f"vap:{y}"] = lh.encode_vap(days)
        for y, days in sorted(self.X.items()):
            sec[f"exact:{y}"] = lh.encode_exact(days)
        head = {"v": 1, "symbol": self.symbol, "made": time.strftime("%Y-%m-%d", time.gmtime()), "grid": 0.03, "first": lh.iso(D.d[0]), "last": lh.iso(D.d[-1]),
                "dec": dec, "short": self.short, "notice": "Sources et licences : data/packs/SOURCES.md (CC BY-SA 4.0 pour la partie Bitstamp)"}
        n = lh.write_pack(out, head, sec)
        for k in ("days", "h1", "vap", "exact"):
            print(f"  {k:5s} {sum(len(b) for s, b in sec.items() if s.split(':')[0] == k) / 1e6:.2f} Mo")
        ex = [x.d for v in self.V.values() for x in v if x.x]
        print(f"{self.symbol} : {len(D)} jours, du {head['first']} au {head['last']}, {n / 1e6:.2f} Mo ; journées incomplètes : {self.short}")
        if ex:
            print(f"  jours exacts (chaque transaction) : {len(ex)}, du {lh.iso(min(ex))} au {lh.iso(max(ex))} ; écarts de volume avec la bougie du jour : {self.gaps or 'aucun'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--perp", required=True)
    ap.add_argument("--bitstamp", nargs="*")
    ap.add_argument("--gox")
    ap.add_argument("--agg", help="archives aggTrades quotidiennes (motif de fichiers) : ces jours-là sont faits avec chaque transaction")
    ap.add_argument("--out", default=str(lh.PACKS))
    a = ap.parse_args()
    t, sym = time.time(), a.symbol.upper()
    os.makedirs(a.out, exist_ok=True)
    ex = exact_days(sym, a.agg, os.path.join(a.out, f"{sym}.exact.jsonl")) if a.agg else {}
    if ex:
        print(f"  {len(ex)} jours de transactions lus ({time.time() - t:.0f} s)", flush=True)
    b = Builder(sym, ex)
    if a.gox:
        b.gox(a.gox)
        print(f"  Mt. Gox lu ({time.time() - t:.0f} s)", flush=True)
    if a.bitstamp:
        b.bitstamp(a.bitstamp)
        print(f"  Bitstamp lu ({time.time() - t:.0f} s)", flush=True)
    b.perp(a.perp)
    print(f"  Binance lu ({time.time() - t:.0f} s)", flush=True)
    b.finish(os.path.join(a.out, f"{b.symbol}.pack"))


if __name__ == "__main__":
    main()
