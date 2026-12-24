"""Flux d'options (V51, refait en V71) : lecture chez Deribit, première bourse d'options sur le Bitcoin. Aucune clé.

Deux fils, légers, qui tournent même page fermée (une journée manquée ne se devine pas) :
- le direct : TOUS les échanges d'options, avec leur sens (toutes les 5 minutes ; toutes les 20 secondes quand la page Options est ouverte),
  et le carnet entier (volatilités, intérêt ouvert) toutes les 5 minutes, partagé avec le gamma et la page Quant : un seul téléchargement ;
- les archives, une demande à la fois : les jours passés (l'adresse habituelle de Deribit oublie tout après 24 heures ; ses archives remontent
  plus loin), les échanges plus anciens des options encore vivantes (pour connaître la position de chacune), les prix de règlement et
  l'indice de volatilité depuis 2021. Rien n'est lu deux fois, même après un redémarrage.

Tout est rangé par engine/optdesk.py. Restent ici les relevés de la V51 (gros ordres sur 24 heures, photos horaires de l'intérêt ouvert) et de
la V54.1 (historique DEX et GEX), que la page Quant utilise.

Fichiers de ces relevés (dossier de données, sous-dossier « options ») :
  oi_BTC.json       photos horaires {instrument: contrats ouverts}, 3 jours au plus ;
  expo_BTC.json     relevés horaires [heure, indice, DEX, GEX, DEX des calls, DEX des puts] (dollars), 120 jours au plus ;
  whales_BTC.json   ordres d'au moins 1 million de dollars, 3 jours au plus, et l'heure de la dernière transaction lue ;
  dvol_BTC.json     indice de volatilité de Deribit, un par jour depuis mars 2021 (V71).

Rien n'est inventé : sans photo assez ancienne, la page dit l'écart réel entre les deux photos comparées."""
from __future__ import annotations
import json
import os
import threading
import time
from pathlib import Path

from engine.optdesk import Desk
from quant import options as qopt
from quant import whales as qw
from .core import IngestError
from .venues import Deribit

HOUR, DAY = 3_600_000, 86_400_000
KEEP_MS = 3 * DAY
EXPO_KEEP = 120 * DAY                                                    # V54.1 : historique DEX / GEX
SURE = 23 * HOUR                                                         # Deribit garde « environ 24 heures » : au-delà de 23, on ne compte pas dessus
OPEN_S = 180.0                                                           # la page Options est ouverte : elle a demandé quelque chose il y a moins de 3 minutes
DVOL_START = 1_616_544_000_000                                           # 24 mars 2021 : premier jour de l'indice de volatilité
DEEP = 730                                                               # le plus loin qu'on lise : deux ans d'échanges, à la demande
KNOWN_ENOUGH = 0.985                                                     # au-delà, les options restantes ne pèsent plus rien


class OptionsFlow:
    def __init__(self, folder, deribit: Deribit | None = None, currency: str = "BTC", min_usd: float = qw.WHALE_USD,
                 now=time.time, trade_every: float = 300.0, oi_every: float = 3600.0, page_pause: float = 0.5, depth: int = 0, ibit=None):
        self.folder = Path(folder) / "options"
        self.deribit = deribit or Deribit()
        self.cur, self.min_usd, self.now = currency, float(min_usd), now
        self.trade_every, self.oi_every, self.page_pause = trade_every, oi_every, page_pause
        self.depth = int(depth)               # V71 : jours d'échanges à lire dans les archives (0 : aucun)
        self.base = self.depth
        self.ibit = ibit                      # V71 : options sur l'ETF de BlackRock (data/cboe.py)
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.wake = threading.Event()
        self.past_wake = threading.Event()
        self.thread = self.past_thread = None
        self.snaps: list = []                 # [[heure ms, indice, {instrument: contrats}]]
        self.orders: list = []                # baleines, de la plus ancienne à la plus récente
        self.expo: list = []                  # V54.1 : [[heure ms, indice, DEX, GEX, DEX calls, DEX puts]]
        self.dvol: list = []                  # V71 : [[jour (heure d'ouverture, ms), clôture]]
        self.last_t = None                    # heure de la dernière transaction lue
        self.grouper = qw.Grouper(self.min_usd)
        self.error = None
        self.state = "pas encore lu"
        self.used = 0.0                       # V71 : dernière demande de la page Options
        self.on_big = None                    # V71 : appelé avec les gros ordres terminés (alertes) ; on_book : après chaque carnet
        self.on_book = None
        self.past = {"state": "pas encore lu", "error": None, "days": 0, "options": 0, "bytes": 0, "t": None}
        self._fail: dict = {}                 # journée que l'archive refuse -> heure du prochain essai
        self._next = {"trades": 0.0, "oi": 0.0, "book": 0.0, "save": 0.0, "marks": 0.0, "dvol": 0.0, "ibit": 0.0}
        d = self._read("profondeur")          # profondeur choisie dans la page, et premier jour que l'archive connaît (les plus anciens ne sont plus demandés)
        self._floor = int(d.get("floor") or 0)
        if self.depth:
            self.depth = max(self.depth, min(DEEP, int(d.get("days") or 0)))
        self._bad = 0
        self._load()
        self.desk = Desk(folder, currency, now)
        seen = self.desk.last_t()             # reprise au point où LES DEUX relevés sont complets ; première fois : les dernières 24 heures
        self.last_t = min(self.last_t, seen) if self.last_t and seen else None

    def now_ms(self) -> int:
        return int(self.now() * 1000)

    def touch(self) -> None:
        """La page Options est regardée : lecture plus rapprochée."""
        fresh = self.now() - self.used > OPEN_S
        self.used = self.now()
        if fresh:
            self._next["trades"] = self._next["book"] = 0.0
            self.wake.set()

    def deepen(self, days: int) -> None:
        """Lire plus loin (ou revenir à la profondeur des réglages) ; ce qui est déjà lu reste. Le bout de l'archive est revérifié à chaque demande : une
        journée vide peut n'avoir été qu'une panne du serveur."""
        self.depth, self._floor = max(self.base, min(DEEP, int(days))), 0
        self._save("profondeur", {"days": self.depth, "floor": self._floor})
        self.past_wake.set()

    def left(self) -> int:
        """Journées qu'il reste à lire dans l'archive."""
        return sum(1 for d in self.desk.missing_days(self.depth) if d >= self._floor) if self.depth else 0

    def open(self) -> bool:
        return self.now() - self.used <= OPEN_S

    # ---------- disque ----------
    def _path(self, what: str) -> Path:
        return self.folder / f"{what}_{self.cur}.json"

    def _read(self, what: str) -> dict:
        try:
            d = json.loads(self._path(what).read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _load(self) -> None:
        self.snaps = [s for s in self._read("oi").get("snaps", []) if isinstance(s, list) and len(s) == 3]
        self.expo = [e for e in self._read("expo").get("expo", []) if isinstance(e, list) and len(e) == 6 and all(isinstance(x, (int, float)) or x is None for x in e)]
        self.dvol = [e for e in self._read("dvol").get("days", []) if isinstance(e, list) and len(e) == 2]
        d = self._read("whales")
        self.orders, self.last_t = [o for o in d.get("orders", []) if isinstance(o, dict) and "t" in o], d.get("last")

    def _save(self, what: str, doc: dict) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            p = self._path(what)
            tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(doc), encoding="utf-8")
            os.replace(tmp, p)
        except OSError as e:
            self.error = f"enregistrement impossible : {e}"

    # ---------- lectures ----------
    def _book(self, max_age: float = 0.0) -> tuple:
        shared = getattr(self.deribit, "book", None)
        rows, t = shared(self.cur, "option", max_age) if shared else self.deribit.book_summary(self.cur, "option")
        return rows, t or self.now_ms()

    def snap_oi(self) -> None:
        """Photo de l'intérêt ouvert de chaque option (1 contrat = 1 BTC chez Deribit)."""
        rows, t = self._book(240.0)
        oi, index, chain = {}, None, []
        for r in rows:
            n = r.get("instrument_name")
            m = qw.parse_name(n)
            if m is None:
                continue
            oi[n] = float(r.get("open_interest") or 0.0)
            if r.get("estimated_delivery_price"):
                index = float(r["estimated_delivery_price"])
            iv, f = r.get("mark_iv"), r.get("underlying_price")             # V54.1 : de quoi calculer le DEX et le GEX
            if oi[n] > 0 and iv and f and iv > 0 and f > 0:
                chain.append({"strike": m["strike"], "kind": m["kind"], "expiry": m["expiry"], "oi": oi[n], "iv": float(iv) / 100.0, "f": float(f)})
        if not oi:
            raise IngestError("Deribit : aucune option dans le résumé du carnet", "format")
        with self.lock:
            self.snaps.append([t, index, oi])
            self.snaps = [s for s in self.snaps if s[0] >= t - KEEP_MS]
            doc = {"snaps": self.snaps}
        self._save("oi", doc)
        if chain:
            x = qopt.exposures(chain, t)
            if x["n"]:
                with self.lock:
                    if not self.expo or t > self.expo[-1][0]:
                        self.expo.append([t, index, round(x["dex"], 2), round(x["gex"], 2), round(x["dexCalls"], 2), round(x["dexPuts"], 2)])
                    self.expo = [e for e in self.expo if e[0] >= t - EXPO_KEEP]
                    edoc = {"expo": self.expo}
                self._save("expo", edoc)

    def poll_book(self, max_age: float = 240.0) -> None:
        """V71 : le carnet entier, pour les volatilités, les prix à terme, et savoir si un gros ordre a ouvert ou fermé une position."""
        rows, t = self._book(max_age)
        if t > self.desk.chain_t:
            self.desk.on_chain(rows, t)
            if self.on_book:
                self.on_book()

    def poll_trades(self) -> int:
        """Transactions depuis la dernière lecture (24 heures au plus) ; renvoie le nombre de nouvelles baleines."""
        end = self.now_ms()
        start = a = max(self.last_t or 0, end - DAY)
        if start == end - DAY:
            a = end - SURE
        found, pages, got, done = [], 0, [], False
        while not self.stop_ev.is_set():
            trades, more = self.deribit.option_trades(self.cur, start, end)
            pages += 1
            found += self.grouper.feed(trades)
            got += trades
            if trades:
                last = int(trades[-1]["timestamp"])
                self.last_t = max(self.last_t or 0, last)
                start = last if last > start else start + 1
            done = not more or not trades
            if done or pages >= 60:
                break
            if self.stop_ev.wait(self.page_pause):
                break
        found += self.grouper.finish() if not self.stop_ev.is_set() else []
        if got or done:                                                    # V71 : tout est rangé, sens et prime compris
            big = self.desk.feed(got, min(a, start), end if done else start - 1)
            if big and self.on_big:
                self.on_big(big)
        with self.lock:
            have = {(o["t"], o["legs"][0]["name"], o["contracts"]) for o in self.orders}
            for o in found:
                if (o["t"], o["legs"][0]["name"], o["contracts"]) not in have:
                    self.orders.append(o)
            self.orders.sort(key=lambda o: o["t"])
            self.orders = [o for o in self.orders if o["t"] >= end - KEEP_MS]
            doc = {"last": self.last_t, "orders": self.orders}
        if found or self.now() >= self._next["save"] or not self._path("whales").exists():
            self._save("whales", doc)
        return len(found)

    def _job(self, name: str, every: float, label: str, fn, retry: float, force: bool) -> None:
        t = self.now()
        if not force and t < self._next[name]:
            return
        self._next[name] = t + every
        try:
            fn()
            if self.error and self.error.startswith(label):
                self.error = None
        except Exception as e:                                             # quoi qu'il arrive, la lecture continue : le fil ne s'arrête pas
            self.error = f"{label} : {str(e)[:160]}"
            self._next[name] = t + min(retry, every)

    def step(self, force: bool = False) -> None:
        fast = self.open()
        self._job("oi", self.oi_every, "intérêt ouvert", self.snap_oi, 300.0, force)
        self._job("book", 60.0 if fast else 300.0, "carnet des options", lambda: self.poll_book(50.0 if fast else 240.0), 60.0, force)

        def trades():
            self.poll_trades()
            self.state = "à jour"
        self._job("trades", min(20.0, self.trade_every) if fast else self.trade_every, "transactions", trades, 60.0, force)
        self._job("save", 600.0, "rangement", lambda: (self.desk.tidy(), self.desk.save()), 600.0, False)          # une coupure de courant ne coûte qu'une relecture

    def _loop(self) -> None:
        if self.stop_ev.wait(20.0):                                         # laisse le terminal démarrer d'abord
            return
        while not self.stop_ev.is_set():
            self.step()
            self.wake.wait(5.0)
            self.wake.clear()

    # ---------- archives (V71) ----------
    def next_past(self):
        """La demande suivante au serveur d'archives : ("marks",), ("dvol",), ("ibit",), ("day", jour) ou ("seq", option, du numéro, au numéro) ; None : rien."""
        t = self.now()
        if t >= self._next["marks"]:
            return ("marks",)
        if t >= self._next["dvol"]:
            return ("dvol",)
        if self.ibit is not None and t >= self._next["ibit"] and self.ibit.due(self.now_ms(), self.open()):
            return ("ibit",)
        if self.depth <= 0:
            return None
        def day(depth):
            return next((("day", d) for d in self.desk.missing_days(depth) if d >= self._floor and self._fail.get(d, 0.0) <= t), None)
        job = day(self.base)                                               # le dernier mois d'abord, puis les positions, puis les deux ans s'ils sont demandés
        if job is None and self.desk.rows and self.desk.known() < KNOWN_ENOUGH:
            job = next((("seq", n, a, b) for n, a, b in self.desk.missing_seq() if self._fail.get(n, 0.0) <= t), None)
        return job or (day(self.depth) if self.depth > self.base else None)

    def _pages(self, read, start: int) -> list:
        """Toutes les pages d'une demande ; read(début) -> (échanges, il en reste) ; le début suivant est donné par `read.next`."""
        got = []
        for _ in range(200):
            rows, more, start = read(start)
            got += rows
            if not more or not rows or self.stop_ev.wait(self.page_pause):
                break
        return got

    def run_past(self, job) -> None:
        kind, t = job[0], self.now()
        if kind == "marks":
            self._next["marks"] = t + 3600.0 * 6
            m = self.deribit.settlements(f"{self.cur.lower()}_usd", 100)
            with self.desk.lock:
                self.desk.marks.update(m)
        elif kind == "dvol":
            self._next["dvol"] = t + 3600.0
            since = self.dvol[-1][0] - 2 * DAY if self.dvol else DVOL_START
            rows = self.deribit.dvol(self.cur, since, self.now_ms())
            days = {int(x[0]): float(x[1]) for x in self.dvol}
            days.update({int(r[0]): float(r[4]) for r in rows})
            self.dvol = [[k, days[k]] for k in sorted(days)]
            self._save("dvol", {"days": self.dvol})
            self._next["dvol"] = t + 3600.0 * 6
        elif kind == "ibit":
            self._next["ibit"] = t + 900.0
            self.ibit.refresh(self.now_ms())
        elif kind == "day":
            d = job[1]

            def page(start):
                rows, more = self.deribit.past_trades(self.cur, start, (d + 1) * DAY - 1)
                last = int(rows[-1]["timestamp"]) if rows else start
                return rows, more, last if last > start else start + 1
            self._fail[d] = t + 1800.0
            got = self._pages(page, d * DAY)
            if self.stop_ev.is_set():
                return
            if not got:
                if d < self.now_ms() // DAY - 45:                          # plus ancien que l'archive : on s'arrête là
                    self._floor = d + 1
                    self._save("profondeur", {"days": self.depth, "floor": self._floor})
                    return
                raise IngestError("archives des options : journée vide", "format")
            self.desk.put_day(d, got)
            self._fail.pop(d, None)
            self.past["days"] += 1
        else:
            _, n, a, b = job

            def page(start):
                rows, more = self.deribit.option_past(n, start, b or 10 ** 9)
                return rows, more, max([start] + [int(r.get("trade_seq") or 0) for r in rows]) + 1
            self._fail[n] = t + 1800.0
            got = self._pages(page, a)
            if self.stop_ev.is_set():
                return
            self.desk.put_past(n, got, a, b)
            self._fail.pop(n, None)
            self.past["options"] += 1
        self.past["t"] = self.now_ms()

    def step_past(self) -> float:
        """Une demande d'archives ; renvoie l'attente avant la suivante (secondes)."""
        job = self.next_past()
        if job is None:
            self.past["state"] = "à jour"
            return 60.0
        self.past["state"] = {"day": "jours passés", "seq": "positions"}.get(job[0], self.past["state"])
        try:
            self.run_past(job)
            self.past["error"] = None
            self._bad = 0
        except Exception as e:                                             # Deribit, Cboe, disque : les archives attendent un peu, puis reprennent
            self.past["error"] = str(e)[:160]
            self._bad += 1
            return min(900.0, 15.0 * 2 ** min(self._bad, 6))
        return 0.4 if self.open() else 2.0

    def _past_loop(self) -> None:
        if self.stop_ev.wait(35.0):
            return
        n = 0
        while not self.stop_ev.is_set():
            w = self.step_past()
            n += 1
            if n % 15 == 0:
                self.desk.save([])
            self.past_wake.wait(w)                                         # réveillé par stop(), ou par une nouvelle profondeur
            self.past_wake.clear()

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._loop, name="options-baleines", daemon=True)
        self.thread.start()
        if hasattr(self.deribit, "past_trades"):
            self.past_thread = threading.Thread(target=self._past_loop, name="options-archives", daemon=True)
            self.past_thread.start()

    def stop(self) -> None:
        running = self.thread is not None and self.thread.is_alive()
        self.stop_ev.set()
        self.wake.set()
        self.past_wake.set()
        if running:
            self.desk.save()

    # ---------- pour la page ----------
    def reference(self, now_ms: int, hours: float = 24.0):
        """(photo actuelle, photo de comparaison) : la plus proche de `hours` heures avant la dernière ; à défaut, la plus ancienne (au
        moins une heure d'écart). None si une seule photo."""
        with self.lock:
            snaps = list(self.snaps)
        if len(snaps) < 2:
            return (snaps[-1] if snaps else None), None
        cur = snaps[-1]
        target = cur[0] - hours * HOUR
        old = min(snaps[:-1], key=lambda s: abs(s[0] - target))
        if abs(old[0] - target) > 3 * HOUR:
            old = snaps[0]
        if cur[0] - old[0] < HOUR:
            return cur, None
        return cur, old

    def expo_summary(self, now_ms: int) -> dict | None:
        """V54.1 : pour la page : le dernier relevé, les relevés horaires des 7 derniers jours, un relevé par jour (le dernier de chaque jour
        UTC) sur 120 jours, et le rang du dernier DEX et du dernier GEX parmi les relevés horaires de 7, 30 et 90 jours (percentile, 0 à 100)."""
        with self.lock:
            ex = list(self.expo)
        if not ex:
            return None
        last = ex[-1]
        daily, seen = [], {}
        for e in ex:
            seen[e[0] // DAY] = e
        daily = [[e[0], e[2], e[3]] for _, e in sorted(seen.items())]
        hourly = [[e[0], e[2], e[3]] for e in ex if e[0] >= last[0] - 7 * DAY]
        ranks = {}
        for days in (7, 30, 90):
            win = [e for e in ex if e[0] >= last[0] - days * DAY]
            span = (last[0] - win[0][0]) / DAY
            r = {"span": span, "n": len(win)}
            for i, key in ((2, "dex"), (3, "gex")):
                vals = [e[i] for e in win if e[i] is not None]
                r[key] = round(100.0 * sum(1 for v in vals if v < last[i]) / len(vals)) if len(vals) >= 2 else None
            ranks[str(days)] = r
        return {"last": {"t": last[0], "index": last[1], "dex": last[2], "gex": last[3], "dexCalls": last[4], "dexPuts": last[5]},
                "first": ex[0][0], "n": len(ex), "hourly": hourly, "daily": daily, "ranks": ranks}

    def summary(self, now_ms: int | None = None, hours: int = 24, top: int = 12, min_usd: float | None = None) -> dict:
        """`min_usd` : seuil d'affichage (au moins celui de l'enregistrement)."""
        now = now_ms or self.now_ms()
        floor = max(self.min_usd, float(min_usd or self.min_usd))
        cur, old = self.reference(now)
        oi = None
        if cur is not None and old is not None:
            oi = qw.oi_changes(cur[2], old[2], now, cur[1], top=6)
            oi.update(t=cur[0], ref=old[0], gapH=(cur[0] - old[0]) / HOUR, index=cur[1])
        with self.lock:
            sel = [o for o in self.orders if o["t"] >= now - hours * HOUR and o["notional"] >= floor]
        biggest = sorted(sel, key=lambda o: -o["notional"])[:top]
        latest = sorted(sel, key=lambda o: -o["t"])[:top]
        return {"whales": {"sum": qw.summarize(sel, now, hours), "flows": qw.breakdown(sel, now, hours),       # V56 : calls / puts achetés et vendus, par échéance
                           "biggest": biggest, "latest": latest, "minUsd": floor, "recordUsd": self.min_usd,
                           "since": max(now - hours * HOUR, min((o["t"] for o in self.orders), default=now)), "last": self.last_t},
                "oi": oi, "snaps": len(self.snaps), "firstSnap": self.snaps[0][0] if self.snaps else None, "expo": self.expo_summary(now),
                "error": self.error, "state": self.state, "hours": hours}
