"""V72 : le radar des idées de trade. Il écoute 31 cryptos chez Binance (adresses publiques, sans clé), à chaque clôture de 4 heures, et applique la
règle mesurée (engine/swing.py) : signaux de chaque crypto, vague, choix de la paire, limites, sortie.

Le terminal n'a pas besoin de tourner jour et nuit. Au démarrage, le radar télécharge ce qui manque et rejoue DANS L'ORDRE chaque clôture passée
pendant que le terminal était fermé, comme s'il avait été ouvert : mêmes vagues, mêmes limites, mêmes idées. Il ne juge rien deux fois.

Poids : environ 3 Mo au tout premier démarrage (150 jours de bougies de 4 heures), puis quelques dizaines de Ko par jour. Seules les paires de
l'utilisateur et le Bitcoin restent en mémoire ; les autres cryptos sont relues sur le disque quand il faut les juger.

Fichiers (dossier de données, sous-dossier « radar ») :
  <PAIRE>.json.gz   bougies de 4 heures, intérêt ouvert, comptes acheteurs / vendeurs, funding ;
  contexte.json     S&P 500 (Réserve fédérale de Saint-Louis) et volatilité des options Bitcoin (Deribit) ;
  journal.json      dernière clôture jugée, signaux des 45 derniers jours, idées données par la règle.

Une donnée absente n'est jamais remplacée : le fait correspondant ne compte pas. Si moins de 8 cryptos sur 10 répondent, la clôture attend."""
from __future__ import annotations
import gzip
import json
import threading
import time
from pathlib import Path

from data.files import write_text
from data.net import together
from engine import swing as sw

HOUR, H4, DAY = sw.HOUR, sw.H4, sw.DAY
KEEP = 900                               # bougies gardées par crypto : 150 jours (VWAP du trimestre et amplitude moyenne bien installés)
FIRST_DAYS = 7                           # tout premier démarrage : les idées de la dernière semaine sont encore prenables
BACK_DAYS = 29                           # au-delà, Binance ne donne plus l'intérêt ouvert : la suite des clôtures est coupée
READY_S = 75                             # Binance publie l'intérêt ouvert une minute environ après la clôture
WAIT_S = 900                             # crypto en retard : on l'attend un quart d'heure, puis la clôture est jugée sans elle
ENOUGH = 0.8                             # part des cryptos qui doivent répondre pour juger une clôture
HANDS = 6                                # cryptos lues en même temps : l'une après l'autre, le temps de réponse de Binance seul prendrait trois quarts de minute
SIG_DAYS = 45
NAMES = {"spx": "la bourse (S&P 500)", "dvol": "la volatilité des options"}


def _rows(d) -> dict:
    return {int(t): float(v) for t, v in d or []}


class Radar:
    def __init__(self, folder, pairs, client=None, h1=None, spx=None, dvol=None, now=time.time, universe=sw.UNIVERSE):
        """pairs : paires de l'utilisateur, dans son ordre ; h1(paire, depuis) : bougies d'1 heure finies [(t, haut, bas, clôture)] ; spx(depuis) et
        dvol(depuis) : lectures quotidiennes [(jour en ms, valeur)] (une exception = source en panne)."""
        self.dir = Path(folder) / "radar"
        self.universe = tuple(universe)
        self.guests = tuple(p for p in pairs if p in sw.GUESTS and p not in self.universe)      # V74 : ZEC, lue pour elle-même, jamais comptée dans la vague
        self.pairs = [p for p in pairs if p in self.universe or p in self.guests]
        self.client, self.h1, self.src, self.now = client, h1, {"spx": spx, "dvol": dvol}, now
        self.lock = threading.RLock()                                   # journal et séries
        self.stop_ev, self.wake, self.thread = threading.Event(), threading.Event(), None
        self.cursor = None                                              # dernière clôture jugée (ms)
        self.signals: list = []                                         # signaux de toutes les cryptos, du plus ancien au plus récent
        self.ideas: list = []                                           # idées données par la règle, envoyées ou non
        self.seen: dict = {}                                            # crypto -> dernière clôture lue
        self.series: dict = {}                                          # paires de l'utilisateur et Bitcoin : séries prêtes à dessiner
        self.data = {"spx": [], "dvol": []}
        self.got = {"spx": 0.0, "dvol": 0.0}                            # heure du dernier essai
        self.hold = None                                                # depuis quand une source du contexte muette retient le jugement
        self.passes = 0                                                 # passages allés au bout depuis le démarrage
        self.paid: dict = {}                                            # crypto -> clôture dont le funding est lu
        self.last: dict = {}                                            # crypto -> {"t": dernière clôture reçue, "full": tous les relevés y sont, "error"}
        self.error, self.state, self.bytes = None, "pas encore lu", 0
        self.on_judged = None                                           # appelé après chaque passage qui a jugé au moins une clôture
        self._load()

    def now_ms(self) -> int:
        return int(self.now() * 1000)

    # ---------- disque ----------
    def _load(self) -> None:
        def read(name):
            try:
                d = json.loads((self.dir / name).read_text(encoding="utf-8"))
                return d if isinstance(d, dict) else {}
            except (OSError, ValueError):
                return {}
        d, c = read("journal.json"), read("contexte.json")
        self.cursor, self.seen = d.get("cursor"), {k: int(v) for k, v in (d.get("seen") or {}).items()}
        self.signals = [s for s in d.get("signals", []) if isinstance(s, dict) and s.get("setup") in sw.SIDE]
        self.ideas = [x for x in d.get("ideas", []) if isinstance(x, dict) and x.get("setup") in sw.SIDE]
        self.data = {k: [[int(t), float(v)] for t, v in c.get(k, [])] for k in ("spx", "dvol")}

    def _save(self) -> None:
        cut = (self.cursor or 0) - SIG_DAYS * DAY
        self.signals = [s for s in self.signals if s["t"] >= cut]
        self.dir.mkdir(parents=True, exist_ok=True)
        write_text(self.dir / "journal.json", json.dumps({"v": 1, "cursor": self.cursor, "seen": self.seen, "signals": self.signals, "ideas": self.ideas[-200:]}, ensure_ascii=False))

    def _read(self, sym: str) -> dict:
        try:
            with gzip.open(self.dir / f"{sym}.json.gz", "rt", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) and d.get("k") else {}
        except (OSError, ValueError, EOFError):
            return {}

    def _write(self, sym: str, d: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / f"{sym}.json.gz"
        tmp = p.with_name(p.name + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
            json.dump(d, f, separators=(",", ":"))
        tmp.replace(p)

    # ---------- téléchargement ----------
    def _get(self, path: str, weight: float = 1.0, **params) -> list:
        rows = self.client.fapi.get(path, params, weight=weight, retries=3, floats=True)
        if not isinstance(rows, list):
            raise ValueError("réponse inattendue de Binance")
        return rows

    def fetch(self, sym: str, T: int) -> dict:
        """Complète une crypto jusqu'à la clôture T (ce qui est déjà sur le disque n'est pas redemandé) ; rend ses données."""
        d = self._read(sym)
        K = {int(r[0]): r for r in d.get("k", [])}
        last = max(K, default=None)
        want = KEEP if last is None or T - last > KEEP * H4 else 0 if last >= T - H4 else min(KEEP, (T - last) // H4 + 1)
        if want:
            for r in self._get("/fapi/v1/klines", 1 if want < 100 else 2 if want < 500 else 5, symbol=sym, interval="4h", endTime=T - 1, limit=int(want)):
                if int(r[0]) + H4 <= T:                                 # jamais la bougie en cours
                    K[int(r[0])] = [int(r[0])] + [float(r[j]) for j in (1, 2, 3, 4, 5, 7, 9)]
        t0 = T - KEEP * H4
        out = {"v": 1, "k": [K[t] for t in sorted(K) if t >= t0]}
        for key, path, f in (("oi", "openInterestHist", "sumOpenInterest"), ("ls", "globalLongShortAccountRatio", "longShortRatio")):
            x = _rows(d.get(key))
            n = min(180, (T - max(x, default=0)) // H4 + 1)
            if n > 1 or T not in x:
                for r in self._get("/futures/data/" + path, symbol=sym, period="4h", limit=int(max(2, n))):
                    v = float(r.get(f) or 0)
                    if v > 0 and int(r["timestamp"]) <= T and int(r["timestamp"]) % H4 == 0:
                        x[int(r["timestamp"])] = v
            out[key] = [[t, x[t]] for t in sorted(x) if t >= t0]
        F = _rows(d.get("fund"))
        if want or self.paid.get(sym) != T:                             # une seule demande par clôture
            since = max(max(F, default=0) + 1000, T - 45 * DAY)
            while since <= T:
                rows = self._get("/fapi/v1/fundingRate", symbol=sym, startTime=int(since), endTime=int(T + 60_000), limit=1000)
                F.update((int(r["fundingTime"]), float(r["fundingRate"])) for r in rows)
                since = max(F) + 1000 if len(rows) >= 1000 else T + 1    # versé toutes les heures (rare) : 45 jours ne tiennent pas dans une réponse
            self.paid[sym] = T
        out["fund"] = [[t, F[t]] for t in sorted(F) if t >= t0]
        if out != {k: d.get(k) for k in out}:
            self._write(sym, out)
        end = out["k"][-1][0] + H4 if out["k"] else None
        self.last[sym] = {"t": end, "full": end == T and out["oi"][-1:] != [] and out["oi"][-1][0] == T and out["ls"][-1:] != [] and out["ls"][-1][0] == T, "error": None}
        return out

    def _each(self, order: list, goal: int):
        """(crypto, ses données ou l'erreur), dans l'ordre, HANDS à la fois ; rien n'est lu en plus une fois le terminal fermé."""
        for i in range(0, len(order), HANDS):
            if self.stop_ev.is_set():
                return
            group, got = order[i:i + HANDS], {}

            def one(sym):
                try:
                    got[sym] = self.fetch(sym, goal)
                except Exception as e:
                    got[sym] = e
            together([lambda s=s: one(s) for s in group])
            for sym in group:
                yield sym, got.pop(sym)

    @staticmethod
    def serie(sym: str, d: dict) -> sw.Serie:
        return sw.Serie(sym, d.get("k") or [], _rows(d.get("oi")), _rows(d.get("ls")), d.get("fund") or [])

    def _context(self, T: int) -> sw.Contexte:
        """S&P 500 et volatilité des options, relus toutes les 6 heures. Source en panne : nouvel essai chaque minute tant qu'elle retient le jugement
        (un quart d'heure au plus), puis toutes les demi-heures."""
        for k, days, old in (("spx", 60, 5), ("dvol", 420, 2)):
            have, f = self.data[k], self.src[k]
            stale = not have or T - have[-1][0] >= old * DAY
            pause = 6 * 3600 if not stale else 1800 if self.hold is None or self.now() - self.hold >= WAIT_S else 55
            if f is None or self.now() - self.got[k] < pause:
                continue
            self.got[k] = self.now()
            try:
                x = {int(t): float(v) for t, v in have}
                x.update({int(t): float(v) for t, v in f(max(T - days * DAY, have[-1][0] - 5 * DAY if have else 0)) if sw.finite(v)})
                self.data[k] = [[t, x[t]] for t in sorted(x) if t >= T - days * DAY]
                self.last.pop(k, None)
            except Exception as e:                                      # source en panne : le fait ne compte pas tant qu'elle est muette
                self.last[k] = {"error": f"{type(e).__name__}: {str(e)[:120]}", "stale": stale}
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            write_text(self.dir / "contexte.json", json.dumps(self.data))
        except OSError:
            pass
        return sw.Contexte(self.data["spx"], self.data["dvol"])

    # ---------- un passage ----------
    def step(self) -> list:
        """Télécharge ce qui manque et juge, dans l'ordre, chaque clôture pas encore jugée. Rend les idées nées pendant ce passage."""
        now = self.now_ms()
        T = now // H4 * H4
        if self.cursor is not None and T <= self.cursor:
            if not self.series:
                self._warm()
            return []
        start = max(self.cursor or T - FIRST_DAYS * DAY, T - BACK_DAYS * DAY)   # première fois : la dernière semaine
        early = now - T < READY_S * 1000
        goal = T - H4 if early else T                                   # la toute dernière clôture attend une minute ses relevés
        if goal <= start:
            return []
        self.state = "lecture des 31 cryptos"
        ctx, new, kept, B = self._context(goal), [], {}, None
        mute = [NAMES[k] for k in ("spx", "dvol") if (self.last.get(k) or {}).get("stale")]
        if not mute:
            self.hold = None
        else:                                                           # ordinateur qui s'allume, connexion pas encore là : un fait manquant fausserait la note
            self.hold = self.hold or self.now()
            if self.now() - self.hold < WAIT_S:
                self.state = "attend " + " et ".join(mute)
                return []
        for sym, d in self._each(["BTCUSDT"] + [s for s in (*self.guests, *self.universe) if s != "BTCUSDT"], goal):
            if self.stop_ev.is_set():
                return []
            try:
                if isinstance(d, Exception):
                    raise d
                S = self.serie(sym, d)
            except Exception as e:
                self.last[sym] = {"t": None, "full": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
                if sym == "BTCUSDT":                                    # rien ne se juge sans le Bitcoin
                    self.error = self.last[sym]["error"]
                    self.state = "Binance ne répond pas"
                    return []
                continue
            if sym == "BTCUSDT":
                B = S
            if sym in self.pairs or sym == "BTCUSDT":
                kept[sym] = S
            a = max(self.seen.get(sym, 0), start - sw.WAVE_H * HOUR)
            for i in range(sw.WARM, len(S)):
                if S.end(i) > a:
                    s = sw.signal(S, i, B, ctx)
                    if s:
                        new.append(s)
        ok = [s for s in self.universe if (self.last.get(s) or {}).get("t") == goal]
        extra = [s for s in self.guests if (self.last.get(s) or {}).get("t") == goal]
        every = len(self.universe) + len(self.guests)
        full = [s for s in ok + extra if self.last[s]["full"]]
        if len(ok) < ENOUGH * len(self.universe):
            self.error, self.state = f"{len(ok)} cryptos sur {len(self.universe)} ont répondu", "attend plus de cryptos"
            return []
        if goal == T and len(full) < every and now - T < WAIT_S * 1000:
            self.state = f"attend {every - len(full)} crypto(s) en retard"
            goal = T - H4                                               # les clôtures d'avant, elles, n'attendent pas
            if goal <= start:
                return []
        with self.lock:
            self.series = kept
            have = {(s["sym"], s["t"], s["setup"]) for s in self.signals}
            self.signals = sorted(self.signals + [s for s in new if s["t"] <= goal and (s["sym"], s["t"], s["setup"]) not in have], key=lambda s: (s["t"], s["sym"]))
            for s in ok + extra:
                self.seen[s] = goal
            if self.stop_ev.is_set():                                   # radar remplacé pendant sa lecture : le journal appartient au suivant
                return []
            born = self._judge(start, goal, ctx)
            self.cursor, self.error, self.passes = goal, None, self.passes + 1
            if goal == T:
                self.state = "à jour"
            try:
                self._save()
            except OSError as e:
                self.error = f"enregistrement impossible : {e}"
        if self.on_judged:
            self.on_judged(born)
        return born

    def _warm(self) -> None:
        """Terminal relancé entre deux clôtures : rien à juger, mais les paires sont relues sur le disque (faits de la page Idées, graphique du message)."""
        kept = {s: self.serie(s, d) for s in {"BTCUSDT", *self.pairs} for d in [self._read(s)] if d}
        with self.lock:
            self.series, self.state = kept, "à jour"

    def _judge(self, start: int, goal: int, ctx) -> list:
        wave, by, out = sw.Vague(self.signals), {}, []
        for s in self.signals:
            if start < s["t"] <= goal and sw.counts(s):
                by.setdefault(s["t"], []).append(s)
        for T in sorted(by):
            self._settle(T)
            book = [{"t": x["t"], "sym": x["sym"], "side": x["side"], "end": x["end"]} for x in self.ideas]
            x = sw.propose(T, by[T], wave, self.series, ctx, self.pairs, book)
            if x:
                x.update(id=f"{x['sym']}-{T}", end=None, how=None, r=None, t1=None, born=self.now_ms())
                self.ideas.append(x)
                out.append(x)
        self._settle(goal)
        return out

    def _bars(self, sym: str, a: int, b: int):
        """Bougies d'1 heure finies entre a et b ; à défaut (terminal qui démarre), celles de 4 heures du radar."""
        try:
            bars = [x for x in (self.h1(sym, a) if self.h1 else []) if a <= x[0] and x[0] + HOUR <= b]
        except Exception:
            bars = []
        if bars and bars[0][0] - a < 2 * HOUR and b - bars[-1][0] <= 3 * HOUR:
            return bars, HOUR
        S = self.series.get(sym)
        return ([(int(S.t[i]), S.h[i], S.l[i], S.c[i]) for i in range(len(S)) if a <= S.t[i] and S.t[i] + H4 <= b] if S is not None else []), H4

    def _settle(self, T: int) -> None:
        """Fin des idées de la règle, à la clôture T : c'est elle qui libère la place pour la suivante."""
        for x in self.ideas:
            if x["end"] is None and x["t"] < T:
                bars, step = self._bars(x["sym"], x["t"], T)
                r = sw.play(bars, x["side"], x["entry"], x["stop"], x["tp1"], x["tp2"], x["until"], step) if bars else {"how": None, "t1": None}
                x["t1"] = r["t1"]
                if r["how"]:
                    x.update(how=r["how"], r=r["r"], end=r["end"])
                elif T >= x["until"] + 2 * DAY:                         # bougies de la fin introuvables : la place se libère, résultat inconnu
                    x.update(how="inconnu", end=x["until"])

    # ---------- lecture par le reste du terminal ----------
    def live(self) -> list:
        with self.lock:
            return [dict(x) for x in self.ideas if x["end"] is None]

    def recent(self, days: float = 14) -> list:
        cut = self.now_ms() - int(days * DAY)
        with self.lock:
            return [dict(x) for x in self.ideas if x["t"] >= cut or x["end"] is None]

    def waves(self) -> dict:
        """État des deux vagues à la dernière clôture jugée : {situation: {"n", "need", "coins": [crypto, heure de son signal]}}."""
        with self.lock:
            if not self.cursor:
                return {}
            W = sw.Vague(self.signals)
            return {k: {"n": len(c), "need": sw.WAVE_N, "coins": sorted(([s, t] for s, t in c.items()), key=lambda q: q[1])} for k in sw.SIDE for c in [W.at(k, self.cursor)]}

    def pair(self, sym: str) -> dict | None:
        """Faits de la paire à la dernière clôture jugée, pour les deux situations."""
        with self.lock:
            if sym not in self.series or not self.cursor:
                return None
            r = sw.readings(self.series, self.cursor, sw.Contexte(self.data["spx"], self.data["dvol"]), [sym]).get(sym)
        return {"m": r["m"], **{k: {"pts": r[k][0], "known": r[k][1], "facts": r[k][2], "max": len(sw.FACTS[k]), "need": sw.PAIR_NEED} for k in sw.SIDE}} if r else None

    def status(self) -> dict:
        with self.lock:
            bad = {s: x["error"] for s, x in list(self.last.items()) if x.get("error")}
            return {"state": self.state, "error": self.error, "passes": self.passes, "cursor": self.cursor, "next": (self.cursor + H4) if self.cursor else None, "n": len(self.universe),
                    "ok": sum(1 for s in self.universe if self.cursor and self.seen.get(s, 0) >= self.cursor), "bad": bad, "pairs": list(self.pairs)}

    # ---------- fil ----------
    def start(self) -> None:
        if self.thread is None or not self.thread.is_alive():
            self.stop_ev.clear()
            self.thread = threading.Thread(target=self._run, daemon=True, name="radar")
            self.thread.start()

    def stop(self) -> None:
        self.stop_ev.set()
        self.wake.set()

    def _run(self) -> None:
        while not self.stop_ev.is_set():
            try:
                self.step()
            except Exception as e:                                      # le radar ne doit jamais arrêter le terminal
                self.error, self.state = f"{type(e).__name__}: {str(e)[:160]}", "erreur"
            now = self.now_ms()
            behind = self.cursor is None or now // H4 * H4 > self.cursor
            ready = (now // H4 + (0 if behind else 1)) * H4 + READY_S * 1000
            self.wake.wait(60.0 if behind and now >= ready else max(5.0, min(120.0, (ready - now) / 1000.0)))   # au plus 2 minutes : l'ordinateur a pu dormir
            self.wake.clear()
