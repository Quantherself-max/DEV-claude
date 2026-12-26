"""V76 : les trades d'une adresse Hyperliquid (page « Mes trades »). On colle une adresse publique, rien d'autre : ni clé, ni connexion. La bourse publie pour
chaque compte ses exécutions (prix, taille, gain réalisé, frais), le funding versé, ses ordres (donc ses stops) et ses positions du moment.

  1. les 2 000 dernières exécutions d'abord, pour que la page se remplisse tout de suite ; puis tout l'historique, du premier jour jusqu'à elles ;
  2. ensuite le suivi : la position est relue souvent (2 points), et les exécutions dès qu'elle change ;
  3. en arrière-plan, les bougies de chaque trade fermé : jusqu'où il est allé pour et contre, et ce que le prix a fait après la sortie. Mesuré une seule
     fois, puis gardé.

Tout reste sur ce PC (dossier de données, sous-dossier « compte ») : la bourse ne garde pas l'historique entier des comptes très actifs, ce fichier si.
L'adresse n'est envoyée qu'à Hyperliquid. Limite de la bourse : 1 200 points par minute et par adresse internet ; ingest/hyper.py en prend 800, ici 300 au plus.
Les calculs sont dans engine/compte.py."""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time
import zlib
from bisect import bisect_left
from pathlib import Path

from .core import IngestError, RateLimiter
from .hyper import BUDGET as ALL, HOUR, Link, num
from engine import compte as cp

BUDGET, CLICK = 240, 60                  # points par minute : en arrière-plan ; et à part, pour le trajet d'un trade qu'on vient d'ouvrir à l'écran (il n'attend pas derrière l'historique)
LEFT = 200                               # ce que ingest/hyper.py garde quand il prête son débit
ORDERS_W, KEEP = 120, 27                 # points que coûtent les derniers ordres ; points gardés pour voir tout de suite un trade qui s'ouvre ou se ferme
PAGE = 2000                              # exécutions par réponse, au plus
LIVE_S, IDLE_S, CHECK_S = 15.0, 120.0, 600.0     # positions relues toutes les 15 s quand la page est ouverte, sinon toutes les 2 minutes ; exécutions au moins toutes les 10 minutes
SEEN_S = 90.0                            # la page est ouverte : elle a demandé quelque chose il y a moins de 90 s
ORDERS_S, WORTH_S = 300.0, 1800.0        # ordres et gain total : pas plus souvent
BARS = 5000                              # la bourse garde les 5 000 dernières bougies de chaque unité de temps
STEPS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": HOUR, "4h": 4 * HOUR, "1d": 24 * HOUR}
FUND_MAX = 60                            # pages de funding (500 lignes) au plus : au-delà, seul le funding récent compte
_HEX = re.compile(r"0x[0-9a-fA-F]+|(?<![0-9a-zA-Z])[0-9a-fA-F]{40,}(?![0-9a-zA-Z])")


def clean(text: str) -> str:
    """L'adresse contenue dans ce qui a été collé (adresse seule, ou lien d'un explorateur). ValueError, avec une phrase pour la personne, sinon."""
    s = str(text or "").strip()
    if not s:
        raise ValueError("Colle ton adresse Hyperliquid : elle commence par 0x.")
    found = [x if x.lower().startswith("0x") else "0x" + x for x in _HEX.findall(s)]
    if any(len(x) == 66 for x in found):
        raise ValueError("Attention : ceci ressemble à une clé privée (ou à un numéro de transaction), pas à une adresse. Rien n'a été gardé. Ne colle jamais ta clé privée, nulle part.")
    if len(s.split()) in (12, 15, 18, 21, 24) and all(w.isalpha() for w in s.split()):
        raise ValueError("Attention : ceci ressemble à ta phrase secrète. Rien n'a été gardé. Ne la colle jamais, nulle part.")
    good = {x.lower() for x in found if len(x) == 42}
    if len(good) > 1:
        raise ValueError("Il y a plusieurs adresses : colle-en une seule.")
    if not good:
        raise ValueError("Ce n'est pas une adresse Hyperliquid : il faut 0x suivi de 40 caractères (chiffres et lettres de a à f).")
    a = good.pop()
    if set(a[2:]) == {"0"}:
        raise ValueError("Cette adresse est vide (que des zéros).")
    return a


def perp(coin: str) -> bool:
    """Contrat perpétuel (BTC, xyz:TSLA) ; « @107 » et « PURR/USDC » sont du comptant."""
    return not coin.startswith("@") and "/" not in coin


def fill(x: dict, addr: str):
    """Une exécution de la bourse, au format de engine/compte.py ; None si elle est illisible."""
    px, sz, s, pnl = num(x.get("px")), num(x.get("sz")), num(x.get("startPosition")), num(x.get("closedPnl"))
    if not px or not sz or s is None or x.get("side") not in ("A", "B") or not isinstance(x.get("time"), int):
        return None
    fee, d = num(x.get("fee")) or 0.0, str(x.get("dir") or "")
    coin = str(x.get("coin") or "")
    if not perp(coin) and x["side"] == "B" and not str(x.get("feeToken") or "").upper().startswith("USD"):
        fee *= px                                                         # au comptant, les frais d'un achat sont pris en jetons
    who = (x.get("liquidation") or {}).get("liquidatedUser")              # présent aussi chez celui qui a pris l'autre côté d'une liquidation
    liq = d.startswith("Liquidated") or bool(who) and str(who).lower() == addr
    return (x["time"], coin, px, sz, 1 if x["side"] == "B" else -1, s, pnl or 0.0, fee, x.get("oid") or 0, 1 if x.get("crossed") else 0, 1 if liq else 0, x.get("tid") or 0)


class Wallet:
    def __init__(self, folder, now_ms, link=Link, sleep=None):
        self.folder = folder
        self.dir = Path(folder) / "compte" if folder else None
        self.now, self.link = now_ms, link
        self.lock = threading.RLock()
        self.stop_ev, self.wake = threading.Event(), threading.Event()
        self.limiter = RateLimiter(BUDGET / 60.0, BUDGET, sleep=sleep or self._nap)
        self.quick = RateLimiter(CLICK / 60.0, 2 * CLICK, sleep=sleep or self._nap)
        self.cond = threading.Condition(self.lock)
        self.lender, self.lent, self.lent_by = None, 0.0, None            # limiteur de ingest/hyper.py ; débit emprunté (points par seconde), et à qui
        self.thread = None
        self.seen_t = 0.0                                                 # dernière demande de la page
        self.rev = 0
        self._clear("")
        self._load()

    def _clear(self, addr: str) -> None:
        self.addr, self.note, self.error, self.fatal = addr, "", None, ""
        self.gen = getattr(self, "gen", 0) + 1                            # change avec l'adresse : une lecture en cours pour l'ancienne est jetée
        self.fills: dict = {}                                             # tid -> exécution
        self.fund: dict = {}                                              # paire -> {heure ms: dollars}
        self.orders: dict = {}                                            # ordre -> (paire, type, prix du déclencheur ou 0, posé le, fini le ou 0, état, 1 s'il ne fait que fermer)
        self.paths: dict = {}                                             # trade -> mesures (engine/compte.path)
        self.open: dict = {}                                              # paire -> position du moment
        self.trig: dict = {}                                              # paire -> [(prix, « stop » ou « tp »)] posés en ce moment
        self.trig_t = 0.0                                                 # lus quand (0 : pas encore)
        self.now_paths: dict = {}                                         # trade ouvert -> (lu quand, mesures)
        self.total = None                                                 # gain des contrats depuis toujours : (d'après la bourse, d'après nos calculs au même moment)
        self.detail_kept: dict = {}
        self.subs: list = []
        self.full = False                                                 # tout l'historique est lu
        self.head = 0                                                     # reprise de l'historique
        self.fund_t, self.fund_full = 0, False
        self.orders_from = 0                                              # les ordres sont connus depuis cette heure
        self.ok_t = 0.0
        self.t = {"state": 0.0, "fills": 0.0, "orders": 0.0, "worth": 0.0, "fund": 0.0, "role": 0.0}
        self._skip: dict = {}
        self._trades, self._key = [], None
        self.dirty = False

    # ---------- disque ----------
    def _file(self, addr: str):
        return self.dir / f"{addr}.json.gz"

    def _load(self) -> None:
        if self.dir is None:
            return
        try:
            a = clean(json.loads((self.dir / "adresse.json").read_text("utf-8")).get("address"))
        except (OSError, ValueError, AttributeError):
            return
        self._clear(a)
        self._read_file()

    def _read_file(self) -> None:
        try:
            d = json.loads(gzip.decompress(self._file(self.addr).read_bytes()))
            fills = {int(f[cp.TID]): tuple(f) for f in d["fills"]}
            fund = {c: {int(k): float(v) for k, v in r.items()} for c, r in d["fund"].items()}
            orders = {int(k): tuple(v) for k, v in d["orders"].items()}
            paths, full, head = dict(d["paths"]), bool(d["full"]), int(d["head"])
            self.fills, self.fund, self.orders, self.paths, self.full, self.head = fills, fund, orders, paths, full, head
            self.fund_t, self.fund_full, self.orders_from = int(d["fundT"]), bool(d["fundFull"]), int(d["ordersFrom"])
            self.total, self.subs = d["total"] and tuple(d["total"]), d["subs"]
        except FileNotFoundError:
            return
        except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, IndexError, zlib.error) as e:
            a = self.addr
            self._clear(a)
            self.error = f"fichier des trades illisible ({type(e).__name__}) : relu en entier"

    def save(self) -> None:
        with self.lock:
            if self.dir is None or not self.addr:
                return
            doc = {"address": self.addr, "fills": list(self.fills.values()), "fund": self.fund, "orders": self.orders, "paths": self.paths, "full": self.full, "head": self.head,
                   "fundT": self.fund_t, "fundFull": self.fund_full, "ordersFrom": self.orders_from, "total": self.total, "subs": self.subs}
            p, self.dirty = self._file(self.addr), False
            raw = json.dumps(doc, separators=(",", ":")).encode()
        self._write(p, gzip.compress(raw, 5))

    def _write(self, p, raw: bytes) -> None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, p)
        except OSError as e:
            self.error = f"enregistrement impossible : {e}"

    # ---------- adresse ----------
    def follow(self, text: str) -> str:
        """Suit cette adresse. L'ancienne reste sur le disque : la recoller retrouve son historique."""
        a = clean(text)
        with self.lock:
            if a != self.addr:
                self.save()
                self._clear(a)
                self._read_file()
            self.fatal = ""
            self.t = dict.fromkeys(self.t, 0.0)
            self.changed()
        if self.dir is not None:
            self._write(self.dir / "adresse.json", json.dumps({"address": a}).encode())
        self.wake.set()
        return a

    def forget(self) -> None:
        """Ne suit plus rien, et efface de ce PC l'adresse et ses trades."""
        with self.lock:
            a = self.addr
            self._clear("")
            self.changed()
        if self.dir is not None:
            for p in [self.dir / "adresse.json"] + ([self._file(a)] if a else []):
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
                except OSError as e:
                    self.error = f"effacement impossible : {e}"

    def changed(self) -> None:
        with self.cond:
            self.rev += 1
            self.cond.notify_all()

    # ---------- lectures ----------
    def _nap(self, s: float) -> None:
        if self.stop_ev.wait(s):
            raise IngestError("arrêt", "stop")

    def _ask(self, link, doc: dict, weight: float, user: bool = True, limiter=None):
        gen, addr = self.gen, self.addr
        (limiter or self.limiter).acquire(weight)
        if self.stop_ev.is_set():
            raise IngestError("arrêt", "stop")
        if gen != self.gen:
            raise IngestError("adresse changée", "moved")
        try:
            status, raw = link.post({**doc, "user": addr} if user else doc)
        except (ConnectionError, TimeoutError, OSError) as e:
            raise IngestError(f"Hyperliquid injoignable ({str(e)[:90]})", "network") from e
        if gen != self.gen:
            raise IngestError("adresse changée", "moved")
        if status != 200:
            kind = "rate" if status == 429 else "blocked" if status in (403, 451) else "http"
            raise IngestError("Hyperliquid : trop de demandes, pause d'une minute" if kind == "rate" else f"Hyperliquid : refus (HTTP {status})", kind, status)
        try:
            d = json.loads(raw)
        except ValueError as e:
            raise IngestError("Hyperliquid : réponse illisible", "format", 200) from e
        self.ok_t = self.now()
        return d

    def _rows(self, link, doc: dict, weight: float) -> list:
        d = self._ask(link, doc, weight)
        if not isinstance(d, list):
            raise IngestError("Hyperliquid : réponse illisible", "format", 200)
        return d

    def _keep(self, rows: list) -> int:
        new = 0
        with self.lock:
            for x in rows:
                f = fill(x, self.addr)
                if f is not None and f[cp.TID] not in self.fills:
                    self.fills[f[cp.TID]] = f
                    new += 1
            if new:
                self.dirty = True
                self.changed()
        return new

    def read_role(self, link) -> None:
        """L'adresse est-elle celle d'un compte ? Un portefeuille d'API ou un sous-compte n'a pas les trades du compte principal."""
        d = self._ask(link, {"type": "userRole"}, 60)
        role, data = str((d or {}).get("role") or ""), (d or {}).get("data") or {}
        if role == "agent" and data.get("user"):                          # clé d'API : on suit le compte à qui elle appartient
            self.follow(data["user"])
            self.note = "Cette adresse est une clé d'API : je suis le compte auquel elle appartient."
            raise IngestError("adresse changée", "moved")
        note = ""
        if role == "missing" and not self.fills:
            self.fatal = "Cette adresse n'a jamais rien fait sur Hyperliquid. Vérifie que c'est bien celle affichée en haut à droite de l'appli Hyperliquid."
        elif role == "vault":
            note = "Cette adresse est un coffre (vault) : ce sont les trades du coffre."
        elif role == "subAccount":
            note = "Cette adresse est un sous-compte : seuls ses trades sont là."
        self.note = note or self.note
        self.changed()

    def read_last(self, link) -> None:
        """Les 2 000 dernières exécutions. S'il y en a moins, c'est tout l'historique."""
        rows = self._rows(link, {"type": "userFills", "aggregateByTime": True}, 120)
        self._keep(rows)
        if len(rows) < PAGE // 2:                                         # la bourse réunit les exécutions d'un ordre après avoir coupé : une page « pleine » peut en avoir moins
            self.full = True

    def read_past(self, link) -> None:
        """Une page de plus de l'historique, en avançant depuis le premier jour."""
        rows = self._rows(link, {"type": "userFillsByTime", "startTime": self.head, "aggregateByTime": True}, 120)
        new = self._keep(rows)
        last = max((x.get("time") or 0 for x in rows), default=0)
        with self.lock:
            if not new and (last <= self.head or len(rows) < PAGE // 2) or not rows:
                self.full = True
            self.head = max(self.head + (1 if last <= self.head else 0), last)
            self.dirty = True

    def read_new(self, link) -> int:
        """Ce qui s'est passé depuis la dernière exécution connue."""
        last = max((f[cp.T] for f in self.fills.values()), default=0)
        rows = self._rows(link, {"type": "userFillsByTime", "startTime": last, "aggregateByTime": True}, 25)
        n = self._keep(rows)
        self.t["fills"] = self.now()
        if len(rows) >= PAGE // 2:                                        # longue absence : d'autres pages suivent
            self.t["fills"] = 0.0
        if n:
            self.t["orders"] = min(self.t["orders"], self.now() - (ORDERS_S - 5.0) * 1000)
        return n

    def dexs(self) -> list:
        """Bourses à lire : la principale, et celles des paires « bourse:paire » que ce compte a échangées."""
        return [""] + sorted({f[cp.COIN].split(":")[0] for f in self.fills.values() if ":" in f[cp.COIN]})

    def read_state(self, link) -> bool:
        """Positions du moment, avec leurs ordres stop et objectifs. Vrai si une position a changé."""
        out, now = {}, self.now()
        for dex in self.dexs():
            d = self._ask(link, {"type": "clearinghouseState", **({"dex": dex} if dex else {})}, 2)
            if not isinstance(d, dict) or not isinstance(d.get("assetPositions"), list):
                raise IngestError("Hyperliquid : positions illisibles", "format", 200)
            for a in d["assetPositions"]:
                p = a.get("position") or {}
                q, e = num(p.get("szi")), num(p.get("entryPx"))
                if not q or not e:
                    continue
                worth = num(p.get("positionValue"))
                out[str(p.get("coin"))] = {"q": q, "entry": e, "mark": worth / abs(q) if worth else None, "liq": num(p.get("liquidationPx")), "lev": num((p.get("leverage") or {}).get("value")),
                                           "cross": (p.get("leverage") or {}).get("type") == "cross", "pnl": num(p.get("unrealizedPnl")), "margin": num(p.get("marginUsed")),
                                           "funding": -(num((p.get("cumFunding") or {}).get("sinceOpen")) or 0.0)}
        with self.lock:
            moved = {c: p["q"] for c, p in out.items()} != {c: p["q"] for c, p in self.open.items()}
            tick = out != self.open
            self.open, self.t["state"] = out, now
            if tick:
                self.changed()
        return moved

    def read_triggers(self, link) -> None:
        """Stops et objectifs posés en ce moment sur les positions ouvertes."""
        out: dict = {}
        for dex in self.dexs():
            for o in self._rows(link, {"type": "frontendOpenOrders", **({"dex": dex} if dex else {})}, 20):
                kind, px, c = str(o.get("orderType") or ""), num(o.get("triggerPx")), str(o.get("coin"))
                shuts = o.get("reduceOnly") or o.get("isPositionTpsl")
                p = self.open.get(c)
                if not px or not shuts or not o.get("isTrigger") or p is None or o.get("side") != ("A" if p["q"] > 0 else "B"):
                    continue
                stop = "Stop" in kind
                out.setdefault(c, []).append((px, "stop" if stop else "tp"))
                if o.get("oid") and o["oid"] not in self.orders:          # gardé : il dira plus tard si un stop était posé
                    self.orders[o["oid"]] = (c, kind, px, o.get("timestamp") or self.now(), 0, "open", 1)
        with self.lock:
            if out != self.trig or not self.trig_t:
                self.trig, self.dirty = out, True
                self.changed()
            self.trig_t = self.now()

    def read_live(self, link):
        """Le chemin d'un trade encore ouvert, relu toutes les dix minutes quand la page est ouverte. Vrai s'il y avait quelque chose à lire."""
        now = self.now()
        t = next((t for t in self.trades() if t.t1 is None and not t.cut and t.coin in self.open and now - self.now_paths.get(t.id, (0, None))[0] > CHECK_S * 1000), None)
        if t is None:
            return False
        step = next((n for n, size in STEPS.items() if (now - t.t0) / size <= cp.FINE), "1d")
        self.now_paths[t.id] = (now, None)
        B = self.bars(link, t.coin, step, t.t0 - STEPS[step], now)
        with self.lock:
            self.now_paths[t.id] = (now, cp.path(t, B, STEPS[step], None, now))
            self.changed()
        return True

    def read_orders(self, link) -> None:
        """Les 2 000 derniers ordres : quel ordre a fermé le trade, et un stop était-il posé ?"""
        rows = self._rows(link, {"type": "historicalOrders"}, ORDERS_W)
        with self.lock:
            oldest = None
            for x in reversed(rows):                                      # du plus ancien au plus récent : le dernier état gagne
                o, st, at = x.get("order") or {}, str(x.get("status") or ""), x.get("statusTimestamp") or 0
                k = o.get("oid")
                if not k:
                    continue
                oldest = min(oldest or at, o.get("timestamp") or at)
                was = self.orders.get(k)
                kind, px = str(o.get("orderType") or ""), num(o.get("triggerPx")) or 0.0
                if not was and "Stop" not in kind and "Take" not in kind and "Trigger" not in str(o.get("triggerCondition")):
                    if st not in ("filled", "triggered"):
                        continue                                          # un ordre simple jamais exécuté n'apprend rien
                shuts = o.get("reduceOnly") or o.get("isPositionTpsl")
                self.orders[k] = (str(o.get("coin")), kind, px or (was[2] if was else 0.0), o.get("timestamp") or at, 0 if st in ("open", "triggered") else at, st, 1 if shuts else 0)
            if oldest:
                self.orders_from = min(self.orders_from or oldest, oldest) if len(rows) < PAGE or not self.orders_from else self.orders_from
            self.t["orders"], self.dirty = self.now(), True
            self.changed()

    def read_worth(self, link) -> None:
        """Gain total des contrats, publié par la bourse : il sert à vérifier nos calculs."""
        d = dict(x for x in self._rows(link, {"type": "portfolio"}, 20) if isinstance(x, list) and len(x) == 2)
        with self.lock:
            H = (d.get("perpAllTime") or {}).get("pnlHistory") or []
            self.total = (num(H[-1][1]), self.ours()) if H and self.full and self.fund_full else None
            self.t["worth"], self.dirty = self.now(), True
            self.changed()

    def read_subs(self, link) -> None:
        d = self._ask(link, {"type": "subAccounts"}, 20)
        self.subs = [{"name": str(x.get("name") or "")[:40], "address": str(x.get("subAccountUser"))} for x in d or [] if isinstance(x, dict) and x.get("subAccountUser")]

    def read_fund(self, link) -> None:
        """Une page de funding (500 lignes) depuis la dernière lue."""
        first = min((f[cp.T] for f in self.fills.values() if perp(f[cp.COIN])), default=0)
        if not first:
            self.fund_full, self.t["fund"] = True, self.now()
            return
        start = max(self.fund_t + 1, first - HOUR, self.now() - FUND_MAX * 500 * HOUR)
        rows = self._rows(link, {"type": "userFunding", "startTime": int(start)}, 45)
        with self.lock:
            for x in rows:
                d, v = x.get("delta") or {}, None
                v = num(d.get("usdc"))
                if d.get("coin") and v is not None:
                    self.fund.setdefault(str(d["coin"]), {})[int(x["time"])] = v
                self.fund_t = max(self.fund_t, int(x.get("time") or 0))
            self.fund_full, self.t["fund"] = len(rows) < 500, self.now()
            if self.fund_full and self.total is None:
                self.t["worth"] = 0.0                                     # tout est lu : le total de la bourse peut être comparé au nôtre
            if rows:
                self.dirty = True
                self.changed()

    @staticmethod
    def cost(step: str, a: int, b: int) -> float:
        """Points que coûtent ces bougies."""
        return 20 + min(BARS, max(1, (b - a) // STEPS[step] + 2)) / 60

    def bars(self, link, coin: str, step: str, a: int, b: int, limiter=None) -> list:
        """Bougies [heure, ouverture, plus haut, plus bas, clôture] de la bourse."""
        rows = self._ask(link, {"type": "candleSnapshot", "req": {"coin": coin, "interval": step, "startTime": int(a), "endTime": int(b)}}, self.cost(step, a, b), user=False, limiter=limiter)
        if not isinstance(rows, list):
            raise IngestError("Hyperliquid : bougies illisibles", "format", 200)
        out = [(int(x["t"]), num(x["o"]), num(x["h"]), num(x["l"]), num(x["c"])) for x in rows]
        return [x for x in out if None not in x]

    # ---------- trades ----------
    def trades(self) -> list:
        """Trades des contrats, reconstitués ; refaits seulement si quelque chose a changé."""
        with self.lock:
            key = (self.gen, len(self.fills), self.fund_t, sum(len(r) for r in self.fund.values()))
            if key != self._key:
                fund = {c: sorted(r.items()) for c, r in self.fund.items()}
                self._trades, self._key = cp.build([f for f in self.fills.values() if perp(f[cp.COIN])], fund), key
            return self._trades

    def _due(self):
        """Les prochains trades à mesurer : (paire, unité, début, fin, [(trade, fin de son après-sortie)]), ou None."""
        now = self.now()
        with self.lock:
            todo = []
            for t in reversed(self.trades()):
                if t.t1 is None or t.cut or t.lost or self._skip.get(t.id, 0) > now:
                    continue
                p = self.paths.get(t.id)
                if p is not None and (p.get("done") or now < p.get("next", 0)):
                    continue
                w = cp.window(t.t0, t.t1, now)
                if w is None:                                             # trop court, ou trop ancien pour les bougies que la bourse garde encore
                    self.paths[t.id] = {"done": 1}
                    self.dirty = True
                    continue
                todo.append((t, *w))
                if len(todo) >= 400:
                    break
            if not todo:
                return None
            t, step, a, b = todo[0]
            size = STEPS[step]
            if step != "1d":                                              # plusieurs trades de la même paire dans la même tranche : une seule lecture
                same = [x for x in todo if x[0].coin == t.coin and x[1] == step and x[3] > b - (BARS - 2) * size and x[3] <= b]
                if len(same) > 1:
                    a = min(x[2] for x in same)
                    a = max(a, b - (BARS - 2) * size)
                    return t.coin, step, a, b, [(x[0], x[3]) for x in same if x[2] >= a]
            return t.coin, step, a, b, [(t, b)]

    def measure(self, link, job) -> None:
        coin, step, a, b, L = job
        try:
            B = self.bars(link, coin, step, a, min(b, self.now()))
        except IngestError as e:
            if e.kind in ("http", "format"):                              # paire retirée de la bourse : inutile d'insister
                with self.lock:
                    for t, _ in L:
                        self._skip[t.id] = self.now() + 24 * HOUR
                return
            raise
        now, times = self.now(), [x[0] for x in B]
        with self.lock:
            for t, end in L:
                z = B[bisect_left(times, t.t0 - STEPS[step]):bisect_left(times, end)]
                self.paths[t.id] = cp.path(t, z, STEPS[step], end, now)
            self.dirty = True
            self.changed()

    # ---------- fil ----------
    def watched(self) -> bool:
        return self.now() - self.seen_t < SEEN_S * 1000

    def hurry(self, yes: bool) -> None:
        """Premier jour d'une adresse, page ouverte : le lecteur des positions de tous les comptes prête son débit, puis le reprend. Le total ne change pas. S'il est coupé, sa part est prise, puis laissée."""
        if yes and not self.lent:
            by = self.lender                                              # None : ce lecteur est coupé, sa part est libre
            self.lent, self.lent_by = max(0.0, (by.rate if by is not None else ALL / 60.0) - LEFT / 60.0), by
            self.limiter.rate += self.lent
            if by is not None:
                by.rate -= self.lent
        elif not yes and self.lent:
            self.limiter.rate -= self.lent
            if self.lent_by is not None:
                self.lent_by.rate += self.lent
            self.lent, self.lent_by = 0.0, None

    def step(self, link) -> float:
        """Une lecture ; rend le temps à attendre avant la suivante (0 : il reste à lire)."""
        now = self.now()
        self.hurry(bool(self.addr) and not self.fatal and self.watched() and self.behind())
        due = lambda k, s: now - self.t[k] >= s * 1000
        every = LIVE_S if self.watched() else IDLE_S
        until = lambda: max(0.05, (self.t["state"] + every * 1000 - now) / 1000)      # prochaine lecture des positions
        late = lambda w: self.limiter.needs(w + KEEP)                     # une grosse lecture attend son tour ailleurs que dans la file : les positions passent devant
        if not self.addr or self.fatal:
            return 3600.0
        if not self.t["role"]:
            if not self.fills:
                self.read_last(link)
            self.t["role"] = now
            self.read_role(link)
            return 0.0
        fresh = self.t["state"]
        if due("state", every):
            if self.read_state(link) or not fresh or due("fills", CHECK_S):
                self.read_new(link)
            return 0.0
        if due("fills", CHECK_S):
            self.read_new(link)
        elif self.open and now - self.trig_t >= (LIVE_S * 4 if self.watched() else CHECK_S) * 1000:
            self.read_triggers(link)
        elif due("orders", ORDERS_S) and (not self.t["orders"] or self._moved()):
            if late(ORDERS_W) > 0:
                return min(until(), late(ORDERS_W) + 0.05)
            self.read_orders(link)
        elif due("worth", WORTH_S):
            self.read_worth(link)
            if not self.subs:
                self.read_subs(link)
        elif self.watched() and self.read_live(link):
            pass
        elif not self.full:
            self.read_past(link)
        elif not self.fund_full or due("fund", 3600.0):
            self.read_fund(link)
        else:
            job = self._due()
            if job is None:
                return min(every, max(1.0, until()))
            w = self.cost(job[1], job[2], min(job[3], now))
            if late(w) > 0:
                return min(until(), late(w) + 0.05)
            self.measure(link, job)
        return 0.0

    def behind(self) -> bool:
        """Il reste du passé à lire."""
        return not (self.t["role"] and self.full and self.fund_full) or any(t.t1 and not t.cut and not t.lost and t.id not in self.paths and t.id not in self._skip for t in self.trades())

    def ours(self) -> float:
        """Gain des contrats depuis toujours, d'après les exécutions, le funding et les positions ouvertes."""
        return sum(f[cp.PNL] - f[cp.FEE] for f in self.fills.values() if perp(f[cp.COIN])) + sum(sum(r.values()) for r in self.fund.values()) + sum(p["pnl"] or 0.0 for p in self.open.values())

    def _moved(self) -> bool:
        """Une exécution est arrivée depuis la dernière lecture des ordres."""
        return max((f[cp.T] for f in self.fills.values()), default=0) > self.t["orders"] - 60_000

    def _run(self) -> None:
        link, bad, saved = self.link(), 0, self.now()
        while not self.stop_ev.is_set():
            try:
                wait = self.step(link)
                if bad or self.error:
                    self.error, bad = None, 0
                    self.changed()
            except IngestError as e:
                if e.kind == "stop":
                    break
                if e.kind == "moved":
                    continue
                bad += 1
                self.error, wait = str(e), {"rate": 60.0, "blocked": 900.0}.get(e.kind, min(120.0, 2.0 ** bad))
                if e.kind == "rate":
                    self.hurry(False)
                    self.limiter.penalize(60.0)
                self.changed()
            except Exception as e:                                        # une réponse inattendue ne doit jamais arrêter le suivi
                bad += 1
                self.error, wait = f"{type(e).__name__}: {str(e)[:120]}", min(120.0, 2.0 ** bad)
                self.changed()
            if self.dirty and (self.now() - saved > 60_000 or wait and not self.behind()):      # première lecture : une fois par minute ; ensuite, dès qu'il y a du neuf
                saved = self.now()
                self.save()
            if wait:
                self.wake.wait(wait)
                self.wake.clear()
        self.hurry(False)
        link.close()

    def start(self) -> None:
        if self.stop_ev.is_set() or self.thread is not None and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run, name="mes-trades", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        ran = self.thread is not None
        self.stop_ev.set()
        self.wake.set()
        self.changed()
        if ran and self.dirty:
            self.save()

    # ---------- pour la page ----------
    def seen(self) -> None:
        """La page est ouverte : on relit plus souvent."""
        was, self.seen_t = self.watched(), self.now()
        if not was:
            self.wake.set()

    def wait(self, since: int, seconds: float) -> int:
        """Rend le numéro de l'état dès qu'il change."""
        self.seen()
        end = time.monotonic() + seconds
        with self.cond:
            while self.rev == since and not self.stop_ev.is_set():
                left = end - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            return self.rev

    def read(self, fn):
        """fn() pendant que rien ne change."""
        with self.lock:
            return fn()

    def check(self):
        """Nos calculs et le total publié par la bourse. gap : écart en %. Sur douze comptes publics relus en entier, huit tombaient à moins de 1 %,
        deux entre 1 et 3 % ; les deux autres avaient un écart que la bourse ne détaille pas."""
        if not self.total or self.total[0] is None:
            return None
        a, b = self.total
        gap = abs(a - b)
        return {"theirs": round(a, 2), "ours": round(b, 2), "gap": 0.0 if gap <= 2.0 else round(gap / max(abs(a), abs(b)) * 100, 1)}

    def spot(self):
        """Le comptant, à part : un transfert de jetons fausse le prix d'achat que la bourse retient."""
        with self.lock:
            L = [f for f in self.fills.values() if not perp(f[cp.COIN]) and f[cp.SIDE] < 0]
        return {"n": len({f[cp.OID] for f in L}), "net": round(sum(f[cp.PNL] - f[cp.FEE] for f in L), 2)} if L else None

    def detail(self, tid: str) -> dict:
        """Le trajet du prix d'un trade, avec ses entrées et ses sorties."""
        with self.lock:
            t = next((t for t in self.trades() if t.id == tid), None)
            if t is None:
                raise KeyError(f"trade introuvable : {tid}")
            key = (tid, t.t1, len(t.steps))
            kept = self.detail_kept.get(tid)
            orders = dict(self.orders)
        now, end = self.now(), t.t1 or self.now()
        if kept and kept[0] == key and (t.t1 and kept[1] >= end + cp.after(t.t0, end) or now - kept[1] < 60_000):
            return kept[2]
        d = max(end - t.t0, 60_000)
        step = next((n for n, size in STEPS.items() if d / size <= 300 and t.t0 > now - (BARS - 100) * size), "1d")
        size = STEPS[step]
        side = max(0.15 * d, 24 * size)
        link = self.link()
        try:
            B = self.bars(link, t.coin, step, int(t.t0 - side), int(min(now, end + max(0.3 * d, 24 * size))), self.quick)
        except IngestError as e:
            return {"id": tid, "error": str(e)}
        finally:
            link.close()
        big = lambda L: sorted(sorted(L, key=lambda o: -o[1] * o[2])[:20])   # les vingt plus gros ordres
        stops = [px for coin, kind, px, put, done, _s, shuts in orders.values() if coin == t.coin and shuts and px and "Stop" in kind and t.t0 - 24 * HOUR <= put <= end and (not done or done >= t.t0)]
        out = {"id": tid, "bars": [list(x) for x in B], "step": size, "from": t.t0, "to": t.t1, "entry": t.entry, "exit": t.exit, "stop": stops[-1] if stops else None,
               "ins": [[o[0], o[1], round(o[1] * o[2], 2)] for o in big(t.ins)], "outs": [[o[0], o[1], round(o[1] * o[2], 2)] for o in big(t.outs)]}
        with self.lock:
            self.detail_kept[tid] = (key, now, out)
            while len(self.detail_kept) > 20:
                self.detail_kept.pop(next(iter(self.detail_kept)))
        return out

    def status(self) -> dict:
        with self.lock:
            T = [t for t in self.trades() if t.t1 and not t.cut and not t.lost]
            left = sum(1 for t in T if t.id not in self.paths and t.id not in self._skip)
            first = min((f[cp.T] for f in self.fills.values()), default=0)
            stage = "" if not self.addr else "first" if not self.fills and not self.t["role"] else "past" if not self.full else "fund" if not self.fund_full else "paths" if left else "ok"
            return {"stage": stage, "left": left, "first": first or None, "fills": len(self.fills), "error": self.error, "note": self.note, "age": (self.now() - self.ok_t) / 1000 if self.ok_t else None}
