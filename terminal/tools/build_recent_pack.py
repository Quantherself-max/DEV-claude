#!/usr/bin/env python3
"""Fabrique data/packs/recent.pack (V70, voir data/recentpack.py) à partir du dossier de données d'un terminal qui a déjà tout lu : à lancer par
le développeur, jamais par le terminal.

  python3 tools/build_recent_pack.py <dossier data_local> [fichier de sortie]

Rien n'est recalculé ici : ce sont les nombres que le terminal a tirés des archives officielles de Binance (data.binance.vision)."""
from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from data import oiarchive, recentpack  # noqa: E402

DAY = 86_400_000
SYMBOLS = ("BTCUSDT", "SOLUSDT", "PUMPUSDT")


def day_ms(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else recentpack.PATH
    sizes, points = {}, {}
    for sym in SYMBOLS:
        for market in ("perp", "spot"):
            days = {}
            for f in sorted((src / "sizehist" / market / sym).glob("*.json")):
                x = json.loads(f.read_text(encoding="utf-8"))
                if x.get("v") == 1 and len(x.get("h", [])) == recentpack.SLOTS:
                    days[day_ms(f.name[:10])] = x["h"]
            sizes[(market, sym)] = days
            print(f"  flux par taille {market} {sym} : {len(days)} jours")
        folder = str(src / "history" / sym / "raw_metrics")
        arch, deep = oiarchive.OiArchive(sym, folder, 180), oiarchive.DeepOi(sym, folder)
        for kind, p, step, have in (("oi5", arch.points(), 300_000, [d for d in arch._wanted() if os.path.exists(arch._file(d))]),
                                    ("oi1h", deep.points(), 3_600_000, [d for d in deep.arch._wanted() if os.path.basename(deep.arch._file(d)) in deep._done])):
            ts, vs = p.series()
            if p.odd:
                print(f"  {kind} {sym} : {len(p.odd)} relevés hors du pas, laissés de côté : {sorted(p.odd)[:5]}")
                keep = [(t, v) for t, v in zip(ts, vs) if t not in p.odd]
                ts, vs = [t for t, _ in keep], [v for _, v in keep]
            points[(kind, sym)] = (ts, vs, step, [d // DAY for d in have])
            print(f"  {kind} {sym} : {len(ts)} relevés, {len(have)} jours")
    n = recentpack.write(out, time.strftime("%Y-%m-%d", time.gmtime()), sizes, points)
    print(f"{out} : {n / 1e6:.2f} Mo")
    r = recentpack.Recent(out)                                        # relecture : tout doit être identique
    for (market, sym), days in sizes.items():
        got = r.sizes(market, sym)
        assert {d: list(v) for d, v in got.items()} == {d: [int(x) for x in v] for d, v in days.items()}, (market, sym)
    for (kind, sym), (ts, vs, step, days) in points.items():
        p, ds = r.oi(sym, kind)
        assert p.series() == (ts, vs) and ds == {d * DAY for d in days} and len(p) == len(ts), (kind, sym)
    print("relecture : identique")


if __name__ == "__main__":
    main()
