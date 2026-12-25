#!/usr/bin/env python3
"""Absorptions (V72 : beaucoup d'ordres agressifs encaisses a un bout de la bougie, qui revient quand meme) : le prix va-t-il ensuite dans leur
sens, et le bout de la bougie tient-il, face a des bougies semblables au flux ordinaire ? Mesure sur l'historique 1 minute de Binance (vrai volume
acheteur agressif), en bougies de 5 minutes, 15 minutes, 1 heure et 4 heures. Rapport affiche dans la page Backtest (« absorptions ») et cite dans la
bulle des absorptions du graphique.

  python tools/fetch_history.py SOLUSDT          # une fois : historique 1 minute de SOL (Binance Vision, sans cle)
  python tools/run_absorption_study.py SOLUSDT   # une a quelques minutes

Aucune cle, aucun acces reseau. Refuse un historique au delta estime (Bitstamp) : une absorption n'a de sens qu'avec le vrai delta."""
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.reports import base_of  # noqa: E402
from engine import absorption, fine  # noqa: E402

TFS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
SUB = {"5m": "b1m", "15m": "b1m", "1h": "b5m", "4h": "b5m"}      # bougies fines qui disent ou, dans la bougie : comme le terminal en 1 h et en 4 h


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbol", help="ex. SOLUSDT (dossier data_local/history/<SYMBOLE> cree par tools/fetch_history.py)")
    ap.add_argument("--folder", help="dossier avec b1m.bin, b5m.bin et meta.json (defaut : data_local/history/<SYMBOLE>)")
    ap.add_argument("--out", default=str(ROOT / "data_local" / "reports"))
    ap.add_argument("--tfs", default="5m,15m,1h,4h", help="unites de temps a mesurer, parmi 5m, 15m, 1h, 4h")
    a = ap.parse_args(argv)
    sym = a.symbol.upper()
    folder = Path(a.folder) if a.folder else ROOT / "data_local" / "history" / sym
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if "binance" not in str(meta.get("source", "")).lower():
        raise SystemExit(f"Il faut l'historique Binance (vrai volume acheteur agressif) dans {folder}.\n"
                         f"Lance d'abord :  python tools/fetch_history.py {sym}")
    have, wanted = {}, [x.strip() for x in a.tfs.split(",") if x.strip()]
    for tf in wanted:
        if tf not in TFS:
            raise SystemExit(f"Unite de temps inconnue : {tf} (5m, 15m, 1h, 4h)")
        name = SUB[tf]
        if name not in have:
            f = folder / f"{name}.bin"
            if not f.exists():
                raise SystemExit(f"Historique introuvable : {f}. Lance :  python tools/fetch_history.py {sym}")
            have[name] = fine.Bars.load(f)
    t0 = time.time()
    tfs = {}
    for tf in wanted:
        t1 = time.time()
        sub = have[SUB[tf]]
        bars = fine.resample(sub, TFS[tf])
        tfs[tf] = absorption.study(bars, absorption.ends(bars, sub))
        st = tfs[tf]
        print(f"  {tf} : {st.get('bars')} bougies, ventes absorbees {st.get('bull', {}).get('n')}, achats absorbes {st.get('bear', {}).get('n')} "
              f"({time.time() - t1:.0f} s)", flush=True)
    label = base_of(sym)
    rep = absorption.report(label, tfs, meta.get("source", "Binance"), "outil", int(time.time() * 1000), round(time.time() - t0, 1))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"absorption_{label}.json"
    path.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    print(f"Rapport ecrit : {path}")
    for x in rep["summary"]:
        print(" -", x["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
