"""V74 · Carnet des zones de squeeze (Hyperliquid), tenu en arrière-plan pour répondre un jour à « est-ce que ça marche ? » (engine/preuve.py).

Une fois par heure et par crypto, la lecture du moment est notée ; toutes les cinq minutes, les cas ouverts avancent avec les bougies de 5 minutes que le
terminal a déjà. Rien n'est téléchargé en plus. Terminal éteint : les cas en cours reprennent où ils en étaient à la réouverture, avec les bougies relues.

Fichiers (dossier de données, sous-dossier « zones ») :
  2026-12.jsonl   relevés du mois [heure, crypto, prix, côté annoncé, zone des vendeurs, zone des acheteurs] ; les mois finis sont compressés ;
  cas.jsonl       cas jugés [crypto, genre, sens, début, fin, réponse] ;
  suivi.json      cas en cours, premier relevé, nombre d'heures notées.
Poids : environ 0,5 Mo par mois avec six cryptos, quatre fois moins une fois le mois fini."""
from __future__ import annotations

import gzip
import json
import threading
import time
from pathlib import Path

from data.files import write_text
from engine import preuve as pv

HOUR, M5, DAY = 3_600_000, pv.M5, pv.DAY
AGAIN = 60_000                                    # lecture qui ne permet pas encore de conclure : on repasse une minute plus tard
HOLE = 30 * 60_000                                # trou de plus d'une demi-heure dans les bougies : le cas ne peut plus être jugé


class Zones:
    def __init__(self, folder, coins: dict, read, bars, now_ms):
        """coins : {paire: nom sur Hyperliquid} ; read(paire) : la page des vraies positions ; bars(paire, depuis) : bougies de 5 minutes."""
        self.dir, self.coins, self.read, self.bars, self.now_ms = Path(folder) / "zones", dict(coins), read, bars, now_ms
        self.lock = threading.Lock()
        self.open: dict = {}
        self.done: list = []
        self.since, self.hours = None, 0
        self.noted: dict = {}                                             # crypto -> dernière heure notée
        self._walked, self._again, self.error = 0, {}, None
        self._load()

    # ---------- disque ----------
    def _load(self) -> None:
        try:
            d = json.loads((self.dir / "suivi.json").read_text(encoding="utf-8"))
            self.since, self.hours, self.noted = d.get("since"), int(d.get("hours") or 0), {str(c): int(h) for c, h in (d.get("noted") or {}).items()}
            self.open = {pv.key(c["c"], c["k"], c["w"]): c for c in d.get("open", []) if c["k"] in pv.KINDS and c["yes"] > 0 and c["no"] > 0 and c["seen"] >= c["t"] and "far" in c}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        seen = set()
        try:
            lines = (self.dir / "cas.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for ln in lines:
            try:
                c, k, w, t, end, r = json.loads(ln)
                x = {"c": str(c), "k": str(k), "w": int(w), "t": int(t), "end": int(end), "r": int(r)}
            except (ValueError, TypeError):                               # ligne coupée par un arrêt brutal
                continue
            if (x["c"], x["k"], x["w"], x["t"]) not in seen:
                seen.add((x["c"], x["k"], x["w"], x["t"]))
                self.done.append(x)
        for k in [k for k, c in self.open.items() if (c["c"], c["k"], c["w"], c["t"]) in seen]:      # jugé juste avant un arrêt brutal
            del self.open[k]

    def _append(self, name: str, rows: list) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / name, "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))

    def _save(self) -> None:
        write_text(self.dir / "suivi.json", json.dumps({"v": 1, "since": self.since, "hours": self.hours, "noted": self.noted, "open": list(self.open.values())}))

    def _pack(self, name: str) -> None:
        """Mois finis : compressés une fois."""
        for p in self.dir.glob("20??-??.jsonl"):
            if p.name < name:
                z = p.with_name(p.name + ".gz")
                tmp = z.with_name(z.name + ".tmp")
                tmp.write_bytes(gzip.compress(p.read_bytes(), 6))
                tmp.replace(z)
                p.unlink()

    # ---------- travail ----------
    def tick(self) -> None:
        """À appeler souvent : ne fait rien tant qu'une heure neuve ou cinq minutes ne sont pas passées. Une panne d'écriture est dite, jamais fatale."""
        now = int(self.now_ms())
        h = now // HOUR
        try:
            if now // M5 != self._walked:
                self._walked = now // M5
                self.follow(now)
            for sym, coin in self.coins.items():
                if self.noted.get(coin, 0) < h and now >= self._again.get(coin, 0):
                    self._again[coin] = now + AGAIN
                    self.note(sym, coin, now)
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:120]}"

    def note(self, sym: str, coin: str, now: int) -> bool:
        """Le relevé de l'heure, dès que la lecture permet de conclure ; il ouvre les cas qui ne le sont pas déjà."""
        s = pv.snap(self.read(sym))
        if s is None:
            return False
        name = time.strftime("%Y-%m", time.gmtime(now / 1000)) + ".jsonl"
        if not (self.dir / name).exists():
            self._pack(name)
        self._append(name, [[now, coin, *s]])
        with self.lock:
            h = now // HOUR
            self.hours += h > max(self.noted.values(), default=0)         # une heure compte une fois, quel que soit le nombre de cryptos
            self.noted[coin], self.since = h, self.since or now
            for kind, w, near, far in pv.wanted(coin, s):
                k = pv.key(coin, kind, w)
                if k not in self.open:
                    c = pv.open_case(coin, kind, w, near, far, s[0], now)
                    if c:
                        self.open[k] = c
            self._save()
        return True

    def follow(self, now: int) -> None:
        """Fait avancer chaque cas ouvert jusqu'à la dernière bougie finie."""
        with self.lock:
            todo = [(k, dict(c)) for k, c in self.open.items()]
        by, name = {}, {c: s for s, c in self.coins.items()}
        for k, c in todo:
            if c["c"] in name:                                            # crypto retirée des réglages : son cas attend
                by.setdefault(c["c"], []).append((k, c))
        for coin, L in by.items():
            first = min(c["seen"] for _, c in L)
            rows = [b for b in self.bars(name[coin], first) if b[0] + M5 <= now]
            if not rows:
                continue
            out, more, kept = [], [], []
            for k, c in L:
                start = -(-c["seen"] // M5) * M5                          # première bougie entière après le début du cas
                B = [b for b in rows if b[0] >= start]
                hole = next((i for i, b in enumerate(B) if b[0] - (B[i - 1][0] + M5 if i else start) > HOLE), None)
                r, t, px = pv.walk(c, B[:hole])
                if r is None and hole is not None:
                    r, t = -3, B[hole][0]                                 # bougies perdues : personne ne sait ce qui s'est passé
                if r is None:
                    kept.append((k, c))
                    continue
                out.append((k, {"c": coin, "k": c["k"], "w": c["w"], "t": c["t"], "end": t, "r": r}))
                if r == 1 and c["k"] == "zone":                           # dans la zone : s'emballe-t-il ?
                    n = pv.run_case(c, px, t)
                    more.append((pv.key(coin, "suite", c["w"]), n))
            if out:
                self._append("cas.jsonl", [[x["c"], x["k"], x["w"], x["t"], x["end"], x["r"]] for _, x in out])
            with self.lock:
                for k, x in out:
                    self.open.pop(k, None)
                    self.done.append(x)
                self.open.update({k: c for k, c in kept if k in self.open})
                for k, c in more:
                    self.open.setdefault(k, c)
                if out:
                    self._save()

    # ---------- la page ----------
    def page(self, sym: str = "") -> dict:
        now = self.now_ms()
        with self.lock:
            done, live, since, hours = list(self.done), len(self.open), self.since, self.hours
        days, coin = (now - since) / DAY if since else 0.0, self.coins.get(sym, "")
        B = pv.bilan(done)
        for b in B.values():
            b["left"] = pv.left_days(b, days)
        return {"since": since, "hours": hours, "span": max(hours, int(now // HOUR - since // HOUR) + 1) if since else 0, "open": live, "coins": sorted(self.coins.values()), "all": B,
                "coin": coin, "one": pv.bilan(done, coin) if coin else None, "need": pv.NEED, "needDays": pv.NEED_DAYS, "error": self.error}
