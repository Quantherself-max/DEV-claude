"""V73 : les vraies positions ouvertes sur Hyperliquid. Sur cette bourse, tout est public : pour n'importe quel compte, on peut lire la
taille de sa position, son prix d'entrée, son prix de liquidation et ses ordres stop. Aucune clé, rien n'est estimé.

La bourse ne donne pas la liste des positions d'une paire : il faut lire les comptes un par un. Pour que ce soit rapide et léger :
  1. le classement public de la bourse (environ 40 Mo, une fois par jour, lu au fil de l'eau : rien n'est gardé en entier) donne ce que chaque compte
     a gagné ou perdu depuis 24 heures. On lit d'abord ceux chez qui ça bouge le plus, et on s'arrête quand GROUP comptes de plus n'apportent presque
     rien. Mesuré sur la vraie bourse (25 décembre 2026, 4 757 comptes lus) : après 800 lectures, 57 % des positions contre 44 % en partant des
     comptes les plus riches, dont beaucoup ne tiennent aucune position ; et sur 1 162 comptes sans gain ni perte, un seul en avait une ;
  2. le direct des transactions nomme l'acheteur et le vendeur : ensuite, seuls les comptes qui ont bougé sont relus. Un compte inconnu qui échange
     assez entre dans la liste. Une coupure de plus de GAP_S secondes : tout est relu, les plus grosses positions d'abord ;
  3. les ordres stop coûtent dix fois plus cher à lire : seulement pour les STOPS_N plus grosses positions.

Limite de la bourse : 1 200 points par minute et par adresse internet (2 points par compte, 20 pour des ordres). On en prend les deux tiers au plus.

Fichier (dossier de données, sous-dossier « hyper ») : comptes.json.gz, comptes lus et leurs positions sur les paires suivies.
Les calculs sont dans engine/coinces.py."""
from __future__ import annotations
import gzip
import heapq
import http.client
import json
import os
import re
import threading
import time
import urllib.request
import zlib
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from data import net
from data.ws import WSClient, proxy_for
from .core import IngestError, RateLimiter

API, FEED = "https://api.hyperliquid.xyz", "wss://api.hyperliquid.xyz/ws"
BOARD = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
HOUR = 3_600_000
BUDGET = 800                             # points par minute (la bourse en accepte 1 200)
HANDS = 2                                # lectures en même temps : la bourse est loin, une réponse met un quart de seconde
W_STATE, W_LIST = 2, 20                  # points d'une lecture : un compte ; tout le reste
BOARD_N, BOARD_S = 12_000, 86_400        # comptes gardés du classement, et son âge maximal
BOARD_MAX = 400_000_000                  # au-delà, ce n'est plus le fichier attendu
GROUP, GAIN, FIRST = 400, 0.004, 1_600   # on s'arrête quand GROUP comptes de plus font moins de 0,4 % des positions du marché (pas avant FIRST comptes)
FLOW = 20_000.0                          # dollars échangés pour qu'un compte mérite une lecture
QUIET, AGAIN = 5.0, 600.0                # un compte qui vient d'échanger est lu 5 s après, puis au plus toutes les 10 minutes
FRESH_S, BLIND_S = 3 * 3600, 1200        # une position qui n'a pas bougé est relue toutes les 3 heures (son prix de liquidation dépend du reste du compte) ; sans le direct, 20 min
KEEP_S = 4 * 3600                        # au-delà, elle ne compte plus
GAP_S = 600.0                            # coupure du direct à partir de laquelle on ne sait plus qui a bougé
STOPS_N, STOPS_S, STOPS_EVERY = 200, 2 * 3600, (6.0, 10.0)      # combien, relus quand, et une lecture toutes les 6 s (10 s tant que des comptes attendent)
CTX_S = 120.0
RATE_DAYS = 32                           # funding gardé : de quoi dater une position d'un mois
SAVE_S, SKIP_S = 300.0, 1800.0
_KEY = b'"ethAddress"'                                          # une ligne du classement commence là
_WHO, _DAY = re.compile(rb'\s*:\s*"0x([0-9a-fA-F]{40})"'), re.compile(rb'"day"\s*,\s*\{[^{}]*?"pnl"\s*:\s*"(-?[0-9.]+)"')


def name_of(symbol: str) -> str:
    """Nom de la paire sur Hyperliquid : BTCUSDT -> BTC, 1000PEPEUSDT -> kPEPE."""
    s = symbol.upper()
    for q in ("USDT", "USDC", "USD"):
        if s.endswith(q):
            s = s[:-len(q)]
            break
    return "k" + s[4:] if s.startswith("1000") else s


def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def positions(d, coins) -> dict:
    """{paire: (taille signée, entrée, liquidation ou None, levier, funding payé par pièce depuis l'ouverture ou None)} d'un compte."""
    if not isinstance(d, dict) or not isinstance(d.get("assetPositions"), list):
        raise IngestError("Hyperliquid : positions illisibles", "format")
    out = {}
    for a in d["assetPositions"]:
        p = a.get("position") or {}
        if p.get("coin") not in coins:
            continue
        q, e = num(p.get("szi")), num(p.get("entryPx"))
        if not q or not e or e <= 0:
            continue
        liq, f = num(p.get("liquidationPx")), num((p.get("cumFunding") or {}).get("sinceOpen"))
        out[p["coin"]] = (q, e, liq if liq is not None and liq > 0 else None, num((p.get("leverage") or {}).get("value")) or 0.0, f / q if f is not None else None)
    return out


def stops(orders, pos: dict) -> dict:
    """{paire: [(prix, pièces)]} : ordres stop qui ferment la position, du plus proche de l'entrée du marché au plus lointain. Les prises de profit et les ordres
    d'entrée ne comptent pas ; un stop posé sur toute la position est publié avec une taille nulle."""
    if not isinstance(orders, list):
        raise IngestError("Hyperliquid : ordres illisibles", "format")
    out = {c: [] for c in pos}
    for o in orders:
        c = o.get("coin")
        if c not in pos or not o.get("isTrigger") or "Stop" not in str(o.get("orderType")) or not (o.get("reduceOnly") or o.get("isPositionTpsl")):
            continue                                                     # « Stop Market », « Stop Limit », et les stops suiveurs (« Trailing Stop Market »)
        q, px, sz = pos[c][0], num(o.get("triggerPx")), num(o.get("sz"))
        if not px or px <= 0 or o.get("side") != ("A" if q > 0 else "B"):
            continue
        out[c].append((px, min(abs(q), sz) if sz else abs(q)))
    for c, L in out.items():
        L.sort(reverse=pos[c][0] > 0)                                    # un acheteur est touché en descendant, un vendeur en montant
    return out


class Link:
    """Une connexion gardée ouverte : refaire la poignée de main à chaque compte prendrait plus de temps que la réponse."""

    def __init__(self, base: str = API, timeout: float = 15.0):
        u = urlsplit(base)
        self.host, self.tls, self.port, self.timeout, self.c = u.hostname, u.scheme == "https", u.port, timeout, None
        self.path = u.path.rstrip("/") + "/info"

    def _open(self):
        px = proxy_for(self.host, self.tls)
        kind = http.client.HTTPSConnection if self.tls else http.client.HTTPConnection
        if px and self.tls:
            c = kind(px[0], px[1], timeout=self.timeout)
            c.set_tunnel(self.host, self.port or 443, {"Proxy-Authorization": px[2]} if px[2] else None)
        else:
            c = kind(self.host, self.port, timeout=self.timeout)
        self.c = c

    def close(self):
        c, self.c = self.c, None
        if c is not None:
            c.close()

    def post(self, doc: dict):
        """(statut, contenu). Une connexion gardée que le serveur a refermée entre-temps est rouverte une fois."""
        body = json.dumps(doc).encode()
        for last in (False, True):
            kept = self.c is not None
            try:
                if not kept:
                    self._open()
                self.c.request("POST", self.path, body, {"Content-Type": "application/json", "User-Agent": "liq-terminal/73", **net.ACCEPT})
                r = self.c.getresponse()
                r.url = f"http{'s' if self.tls else ''}://{self.host}{self.path}"
                raw = net.body(r)
                if r.will_close:
                    self.close()
                return r.status, raw
            except (http.client.HTTPException, OSError) as e:
                self.close()
                if last or not kept:
                    raise ConnectionError(f"{type(e).__name__}: {str(e)[:80]}") from e


class Compte:
    __slots__ = ("value", "t", "moved", "last", "flow", "pos", "ts", "stops")

    def __init__(self, value: float = 0.0):
        self.value, self.t = value, 0.0                                    # dollars gagnés ou perdus en 24 h d'après le classement (0 : vu dans le direct) ; heure de lecture
        self.moved, self.last, self.flow = 0.0, 0.0, 0.0                   # premier et dernier échange depuis la lecture ; dollars échangés depuis
        self.pos, self.ts, self.stops = {}, 0.0, {}                        # positions ; heure de lecture des stops ; stops


class Hyper:
    def __init__(self, folder, symbols, now=time.time, link=Link, feed=FEED, board=BOARD, sleep=None):
        self.path = Path(folder) / "hyper" / "comptes.json.gz" if folder else None
        self.each = None                                                  # V74 : appelé à chaque battement (carnet des zones, data/zones.py)
        self.coins = {s: name_of(s) for s in symbols}
        self.names = set(self.coins.values())
        self.now, self.link, self.feed, self.board_url = now, link, feed, board
        self.lock = threading.RLock()
        self.stop_ev = threading.Event()
        self.limiter = RateLimiter(BUDGET / 60.0, 60.0, sleep=sleep or self._nap)
        self.turn = threading.Lock()          # une main à la fois devant le limiteur : sinon les petites demandes passent toujours devant une grosse (45 points)
        self.accts: dict = {}                 # adresse (20 octets) -> Compte
        self.flows: dict = {}                 # comptes inconnus -> dollars échangés
        self.hot: set = set()                 # comptes connus qui ont échangé depuis leur lecture
        self.px: dict = {}                    # paire -> (dernier prix échangé, heure)
        self.ctx: dict = {}                   # paire -> (heure, intérêt ouvert en pièces, prix de référence) ; absente de la bourse : None
        self.rates: dict = {}                 # paire -> {heure (ms): funding de l'heure}
        self.board_t = 0.0                    # heure du classement lu
        self.floor = 0.0                      # plus petit compte du classement qui vaille une lecture (0 : pas encore trouvé)
        self.since = 0.0                      # depuis quand on voit passer toutes les transactions
        self.seen_t = 0.0                     # dernière transaction vue
        self.ok_t = 0.0                       # dernière réponse reçue
        self.error = self.board_error = None
        self.reads = self.fails = 0
        self._busy: set = set()               # comptes en cours de lecture
        self._skip: dict = {}                 # comptes dont la réponse est illisible -> pas avant cette heure
        self._plan: deque = deque()
        self._next = {"plan": 0.0, "ctx": 0.0, "board": 0.0, "stops": 0.0, "save": 0.0, "rates": 0.0, "ping": 0.0}
        self._group = [0, 0]                  # comptes du classement lus : dans ce groupe, et depuis le début du passage
        self._part: dict = {}                 # part du marché apportée par ce groupe, par paire
        self.ws = None
        self.threads: list = []
        self._load()

    # ---------- disque ----------
    def _load(self) -> None:
        if self.path is None:
            return
        try:
            d = json.loads(gzip.decompress(self.path.read_bytes()))
            same = set(d["coins"]) >= self.names                          # une paire vient d'être ajoutée : ses positions n'ont jamais été gardées
            for h, value, t, *more in d["accounts"]:
                a = self.accts[bytes.fromhex(h)] = Compte(float(value))
                if same:
                    a.t = float(t)
                    if more:
                        a.pos = {c: tuple(p) for c, p in more[0].items() if c in self.names}
                        a.ts, a.stops = float(more[1]), {c: [tuple(x) for x in L] for c, L in more[2].items() if c in self.names}
            self.board_t, self.floor, self.seen_t = float(d["board"]), float(d["floor"]) if same else 0.0, float(d["seen"])
            self.rates = {c: {int(k): float(v) for k, v in r.items()} for c, r in d["rates"].items() if c in self.names}
        except FileNotFoundError:
            return
        except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, zlib.error) as e:      # fichier abîmé : on repart de zéro
            self.accts, self.rates, self.board_t, self.floor, self.seen_t = {}, {}, 0.0, 0.0, 0.0
            self.error = f"fichier des comptes illisible ({type(e).__name__}) : relu en entier"

    def save(self) -> None:
        if self.path is None:
            return
        with self.lock:
            rows = [[k.hex(), round(a.value, 2), round(a.t)] + ([a.pos, round(a.ts), a.stops] if a.pos else []) for k, a in self.accts.items()]
            doc = {"coins": sorted(self.names), "board": self.board_t, "floor": self.floor, "seen": self.seen_t, "accounts": rows,
                   "rates": {c: dict(r) for c, r in self.rates.items()}}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
            tmp.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 5))
            os.replace(tmp, self.path)
        except OSError as e:
            self.error = f"enregistrement impossible : {e}"

    def _nap(self, s: float) -> None:
        if self.stop_ev.wait(s):
            raise IngestError("arrêt", "stop")

    # ---------- le direct ----------
    def _on_open(self, ws) -> None:
        for c in sorted(self.names):
            ws.send_text(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))

    def on_message(self, text: str) -> None:
        d = json.loads(text)
        if d.get("channel") != "trades":
            return
        now = self.now()
        with self.lock:
            if now - self.seen_t > GAP_S:                                 # première transaction après une longue coupure : n'importe qui a pu bouger
                self.since = now
            for t in d.get("data") or ():
                c, px, sz = t.get("coin"), num(t.get("px")), num(t.get("sz"))
                if c not in self.names or not px or not sz:
                    continue
                self.px[c], self.seen_t = (px, now), now
                for u in t.get("users") or ():
                    self._saw(u, c, px * sz, now)

    def _saw(self, user, coin: str, usd: float, now: float) -> None:
        try:
            k = bytes.fromhex(user[2:])
        except (TypeError, ValueError):
            return
        if len(k) != 20:                                                  # pas une adresse de compte
            return
        a = self.accts.get(k)
        if a is None:
            f = self.flows.get(k, 0.0) + usd
            if f < FLOW:
                self.flows[k] = f
                if len(self.flows) > 20_000:                              # beaucoup de petits comptes : on garde ceux qui comptent
                    self.flows = {x: v / 2 for x, v in self.flows.items() if v >= FLOW / 10}
                return
            self.flows.pop(k, None)
            a = self.accts[k] = Compte()
            a.flow = f
        else:
            a.flow += usd
        p = a.pos.get(coin)
        if a.flow >= (min(FLOW, 0.05 * abs(p[0]) * p[1]) if p else FLOW):  # assez pour changer quelque chose à sa position
            a.moved, a.last = a.moved or now, now
            self.hot.add(k)

    # ---------- ce qu'il faut lire, dans l'ordre ----------
    def mark(self, coin: str):
        """Prix sur Hyperliquid : la dernière transaction, sinon le prix de référence."""
        p, c = self.px.get(coin), self.ctx.get(coin)
        return p[0] if p and self.now() - p[1] < 2 * CTX_S else c[2] if c else p[0] if p else None

    def _weight(self, a: Compte) -> float:
        """Poids d'un compte : sa plus grande part du marché d'une paire (une position de 5 M$ pèse plus sur PUMP que sur le Bitcoin)."""
        out = 0.0
        for c, p in a.pos.items():
            x = self.ctx.get(c)
            if x and x[1]:
                out = max(out, abs(p[0]) / x[1])
        return out

    def _crossed(self, a: Compte, marks: dict) -> bool:
        """Le prix a passé son prix de liquidation : la position n'existe sans doute plus."""
        for c, p in a.pos.items():
            m = marks.get(c)
            if m and p[2] is not None and (m <= p[2] if p[0] > 0 else m >= p[2]):
                return True
        return False

    def _new(self, a: Compte) -> bool:
        """Compte du classement, sans position connue, pas encore lu (ou pas depuis la dernière longue coupure)."""
        return not a.pos and a.value > 0 and a.value >= self.floor and (not a.t or a.t < self.since)

    def left(self) -> int:
        """Comptes du classement qu'il reste à lire."""
        with self.lock:
            return sum(1 for a in self.accts.values() if self._new(a))

    def plan(self) -> None:
        """Les prochaines lectures : trois comptes qui viennent de bouger pour deux autres (positions à rafraîchir, puis classement)."""
        now, marks = self.now(), {c: self.mark(c) for c in self.names}
        with self.lock:
            hot, old, new = [], [], []
            fresh = now - (FRESH_S if now - self.seen_t < GAP_S else BLIND_S)
            for k in list(self.hot):
                a = self.accts.get(k)
                if a is None:
                    self.hot.discard(k)
                elif now >= max(a.moved + QUIET, a.t + AGAIN):
                    hot.append((-max(a.flow, sum(abs(p[0]) * p[1] for p in a.pos.values())), k))
            for k, a in self.accts.items():
                if a.pos and (a.t < fresh or a.t < self.since or (a.t < now - 30 and self._crossed(a, marks))):
                    old.append((-self._weight(a), k))
                elif self._new(a):
                    new.append((-a.value, k))
            hot.sort()
            rest = [("old", k) for _, k in sorted(old)] + [("new", k) for _, k in heapq.nsmallest(600, new)]
            hot = [("hot", k) for _, k in hot]
            out = deque()
            while (hot or rest) and len(out) < 600:
                out.extend(hot[:3] + rest[:2])
                hot, rest = hot[3:], rest[2:]
            self._plan = out

    def _pick(self):
        """(genre, adresse) de la prochaine lecture, ou None : rien à lire pour l'instant."""
        now = self.now()
        with self.lock:
            if not self._plan and now >= self._next["plan"]:
                self._next["plan"] = now + 5.0
                self.plan()
            if now >= self._next["stops"]:
                k = self._stop_due(now)
                self._next["stops"] = now + STOPS_EVERY[1 if self._plan else 0]
                if k is not None:
                    self._busy.add(k)
                    return "stops", k
            while self._plan:
                kind, k = self._plan.popleft()
                if k not in self._busy and k in self.accts and self._skip.get(k, 0.0) <= now:
                    self._busy.add(k)
                    return kind, k
        return None

    def _stop_due(self, now: float):
        """La plus grosse position dont les ordres stop n'ont pas été lus depuis STOPS_S secondes."""
        big = heapq.nlargest(STOPS_N, ((self._weight(a), k) for k, a in self.accts.items() if a.pos and a.t >= now - KEEP_S))
        return next((k for w, k in big if w > 0 and self.accts[k].ts < now - STOPS_S and k not in self._busy and self._skip.get(k, 0.0) <= now), None)

    # ---------- lectures ----------
    def _ask(self, link, doc: dict, weight: float):
        with self.turn:
            self.limiter.acquire(weight)
        if self.stop_ev.is_set():
            raise IngestError("arrêt", "stop")
        try:
            status, raw = link.post(doc)
        except (ConnectionError, TimeoutError, OSError) as e:
            raise IngestError(f"Hyperliquid injoignable ({str(e)[:90]})", "network") from e
        if status != 200:
            kind = "rate" if status == 429 else "blocked" if status in (403, 451) else "http"
            raise IngestError("Hyperliquid : trop de demandes, pause d'une minute" if kind == "rate" else f"Hyperliquid : refus (HTTP {status})", kind, status)
        try:
            d = json.loads(raw)
        except ValueError as e:
            raise IngestError("Hyperliquid : réponse illisible", "format", 200) from e
        self.ok_t = self.now()
        return d

    def read(self, link, k: bytes, kind: str = "hot") -> None:
        """Positions d'un compte."""
        t = self.now()
        d = self._ask(link, {"type": "clearinghouseState", "user": "0x" + k.hex()}, W_STATE)
        pos = positions(d, self.names)
        with self.lock:
            a = self.accts.get(k)
            if a is None:
                return
            if {c: p[0] > 0 for c, p in pos.items()} != {c: p[0] > 0 for c, p in a.pos.items()}:
                a.ts, a.stops = 0.0, {}                                   # position ouverte, fermée ou retournée : ses stops sont à relire
            a.pos, a.t = pos, t
            if a.last <= t:
                a.moved = a.last = a.flow = 0.0
                self.hot.discard(k)
            else:                                                         # il a échangé pendant la lecture
                a.moved = a.last
            if not pos and not a.value:                                   # compte vide venu du direct : on l'oublie, le direct le ramènera
                self.accts.pop(k)
                self.hot.discard(k)
            if kind == "new" and not self.floor:
                self._count(a)

    def _count(self, a: Compte) -> None:
        """Tous les GROUP comptes du classement : ont-ils apporté quelque chose ?"""
        for c, p in a.pos.items():
            x = self.ctx.get(c)
            if x and x[1]:
                self._part[c] = self._part.get(c, 0.0) + abs(p[0]) / (2.0 * x[1])
        self._group[0] += 1
        self._group[1] += 1
        if self._group[0] >= GROUP:
            if self._group[1] >= FIRST and any(self.ctx.values()) and max(self._part.values(), default=0.0) < GAIN:
                self.floor = a.value
                self._plan = deque(x for x in self._plan if x[0] != "new")
            self._group[0], self._part = 0, {}

    def read_stops(self, link, k: bytes) -> None:
        t = self.now()
        with self.lock:
            a = self.accts.get(k)
            if a is None or not a.pos:
                return
            pos = dict(a.pos)
        got = stops(self._ask(link, {"type": "frontendOpenOrders", "user": "0x" + k.hex()}, W_LIST), pos)
        with self.lock:
            a.ts, a.stops = t, {c: L for c, L in got.items() if c in a.pos}

    def read_ctx(self, link) -> None:
        d = self._ask(link, {"type": "metaAndAssetCtxs"}, W_LIST)
        try:
            ix = {u["name"]: i for i, u in enumerate(d[0]["universe"])}
            now = self.now()
            got = {}
            for c in self.names:
                x = d[1][ix[c]] if c in ix else None
                # la bourse additionne les acheteurs et les vendeurs : un côté fait la moitié. Vérifié le 25 décembre 2026 sur 170 paires : les positions
                # lues d'un même côté montent jusqu'à 49,7 % de ce total, jamais au-dessus
                got[c] = (now, (num(x["openInterest"]) or 0.0) / 2, num(x["markPx"])) if x else None
        except (KeyError, IndexError, TypeError) as e:
            raise IngestError("Hyperliquid : marchés illisibles", "format") from e
        with self.lock:
            self.ctx = got

    def read_rates(self, link, coin: str) -> None:
        """Funding heure par heure depuis un mois (500 heures par demande)."""
        now = int(self.now() * 1000)
        r = self.rates.setdefault(coin, {})
        first = now - RATE_DAYS * 24 * HOUR
        start = max(max(r) + HOUR // 2 if r and min(r) <= first + 26 * HOUR else first, first)
        for _ in range(4):
            rows = self._ask(link, {"type": "fundingHistory", "coin": coin, "startTime": start}, W_LIST + 25)
            if not isinstance(rows, list):
                raise IngestError("Hyperliquid : funding illisible", "format")
            got = {int(x["time"]) // HOUR * HOUR: num(x["fundingRate"]) for x in rows}
            with self.lock:
                r.update({h: v for h, v in got.items() if v is not None})
                for h in [h for h in r if h < first - 26 * HOUR]:
                    del r[h]
            if len(rows) < 400 or not got or max(got) + HOUR // 2 <= start:
                return
            start = max(got) + HOUR // 2

    def read_board(self) -> int:
        """Classement public : on garde les BOARD_N comptes qui ont le plus gagné ou perdu depuis 24 heures (un compte sans position ne gagne et ne perd
        rien). Lu par petits morceaux, jamais entier en mémoire."""
        req = urllib.request.Request(self.board_url, headers={"User-Agent": "liq-terminal/73", **net.ACCEPT})
        top, seen, tail, size = [], 0, b"", 0
        with urllib.request.urlopen(req, timeout=60) as r:
            unzip = zlib.decompressobj(31) if "gzip" in str(r.headers.get("Content-Encoding") or "").lower() else None
            while not self.stop_ev.is_set():
                raw = r.read(65_536)
                data = tail + (unzip.decompress(raw) if unzip and raw else raw)
                size += len(data) - len(tail)
                if size > BOARD_MAX:
                    raise IngestError("Hyperliquid : classement trop gros", "format")
                rows = data.split(_KEY)
                tail = _KEY + rows.pop() if raw and len(rows) > 1 else data   # la dernière ligne n'est peut-être pas finie
                if len(tail) > 1_000_000:
                    break                                                 # une ligne fait moins d'un kilo-octet
                for x in rows[1:]:
                    who, day = _WHO.match(x), _DAY.search(x)
                    if who and day:
                        seen, v = seen + 1, abs(num(day[1]) or 0.0)
                        if v:
                            (heapq.heappush if len(top) < BOARD_N else heapq.heappushpop)(top, (v, bytes.fromhex(who[1].decode())))
                if not raw:
                    break
        if self.stop_ev.is_set():
            return 0
        if not seen or not b"".join(tail[-300:].split()).endswith(b"]}"):          # le vrai fichier est mis en page : des espaces et des retours à la ligne partout
            raise IngestError("Hyperliquid : classement coupé en route" if seen else "Hyperliquid : classement illisible (format changé ?)", "format")
        with self.lock:
            kept = {k for _, k in top}
            for k in [k for k, a in self.accts.items() if not a.pos and k not in kept and k not in self.hot]:
                del self.accts[k]                                         # ni position, ni gros compte : le direct le ramènera s'il revient
            for k, a in self.accts.items():
                a.value = 0.0
            for v, k in top:
                self.accts.setdefault(k, Compte()).value = v
            self.board_t, self.floor, self._group, self._part = self.now(), 0.0, [0, 0], {}
            self._plan.clear()
            self._next["plan"] = 0.0
        return len(top)

    # ---------- fils ----------
    def step(self, link, chief: bool = True) -> float:
        """Une lecture ; rend le temps à attendre avant la suivante. `chief` : ce fil lit aussi ce qui est commun à tous les comptes."""
        now = self.now()
        if chief:
            if now >= self._next["ctx"]:
                self._next["ctx"] = now + CTX_S
                self.read_ctx(link)
            if now >= self._next["rates"]:
                self._next["rates"] = now + 600.0
                for c in sorted(self.names):
                    if self.ctx.get(c) and (not self.rates.get(c) or now * 1000 - max(self.rates[c]) >= HOUR):
                        self.read_rates(link, c)
                self._next["rates"] = (now // 3600 + 1) * 3600 + 120.0    # le funding de l'heure est publié au début de la suivante
            if now >= self._next["save"]:
                if self._next["save"]:
                    self.save()
                self._next["save"] = now + SAVE_S
        job = self._pick()
        if job is None:
            return 1.0
        kind, k = job
        try:
            if kind == "stops":
                self.read_stops(link, k)
            else:
                self.read(link, k, kind)
            self.reads += 1
        except Exception as e:
            if getattr(e, "kind", "") not in ("network", "rate", "blocked", "stop"):      # ce compte-là pose problème : aux suivants
                with self.lock:
                    self._skip = {x: t for x, t in self._skip.items() if t > now}
                    self._skip[k] = now + SKIP_S
            raise
        finally:
            with self.lock:
                self._busy.discard(k)
        return 0.0

    def _run(self, chief: bool) -> None:
        link, bad = self.link(), 0
        while not self.stop_ev.is_set():
            try:
                wait = self.step(link, chief)
                if wait == 0.0:
                    self.error, bad = None, 0
            except IngestError as e:
                if e.kind == "stop":
                    break
                bad += 1
                self.fails += 1
                self.error = str(e)
                wait = {"rate": 60.0, "blocked": 900.0}.get(e.kind, min(60.0, 2.0 ** bad))
                if e.kind == "rate":                                      # un autre programme demande aussi depuis cette adresse : on ralentit pour de bon
                    self.limiter.penalize(60.0)
                    self.limiter.rate = max(BUDGET / 240.0, self.limiter.rate * 0.7)
            except Exception as e:                                        # une réponse inattendue ne doit jamais arrêter la lecture
                bad += 1
                self.fails += 1
                self.error, wait = f"{type(e).__name__}: {str(e)[:120]}", min(60.0, 2.0 ** bad)
            if wait:
                self.stop_ev.wait(wait)
        link.close()

    def _watch(self) -> None:
        """Classement et battement du direct."""
        bad = 0
        while not self.stop_ev.is_set():
            now = self.now()
            if now - self.board_t > BOARD_S and now >= self._next["board"]:
                try:
                    self.read_board()
                    self.board_error, bad = None, 0
                except Exception as e:
                    self.board_error = str(e) if isinstance(e, IngestError) else f"classement d'Hyperliquid : {type(e).__name__}: {str(e)[:90]}"
                    bad += 1
                self._next["board"] = now + min(1800.0, 60.0 * 2 ** bad)      # sans classement il n'y a rien à lire : on réessaie vite, puis de moins en moins (40 Mo)
            if self.each is not None:
                try:
                    self.each()
                except Exception:                                         # le carnet dit lui-même ce qui ne va pas ; la lecture continue
                    pass
            if self.ws is not None and self.ws.connected and now >= self._next["ping"]:
                self._next["ping"] = now + 30.0
                self.ws.send_text('{"method":"ping"}')
            self.stop_ev.wait(1.0)

    def start(self) -> None:
        if self.stop_ev.is_set() or any(t.is_alive() for t in self.threads):      # arrêté : le reste (réglages changés pendant l'ouverture), sinon deux lecteurs se partageraient la limite de la bourse
            return
        self.ws = WSClient(self.feed, self.on_message, "hyperliquid", idle_timeout=90.0, on_open=self._on_open)
        self.ws.start()
        self.threads = [threading.Thread(target=self._watch, name="hyper-liste", daemon=True)] + \
            [threading.Thread(target=self._run, args=(i == 0,), name=f"hyper-{i + 1}", daemon=True) for i in range(HANDS)]
        for t in self.threads:
            t.start()

    def stop(self) -> None:
        ran = bool(self.threads)
        self.stop_ev.set()
        if self.ws is not None:
            self.ws.stop()
        if ran:
            self.save()

    # ---------- pour les calculs ----------
    def rows(self, coin: str) -> list:
        """Positions connues : [(taille signée, entrée, liquidation, levier, funding par pièce, stops ou None s'ils n'ont pas été lus)]."""
        now = self.now()
        with self.lock:
            return [(*a.pos[coin], a.stops.get(coin) if a.ts else None) for a in self.accts.values() if coin in a.pos and a.t >= now - KEEP_S]

    def status(self) -> dict:
        now = self.now()
        with self.lock:
            read = sum(1 for a in self.accts.values() if a.t and a.t >= self.since)
            left = self.left()
        return {"read": read, "left": left, "error": self.error, "board": self.board_t or None, "boardError": self.board_error,
                "feed": bool(self.ws and self.ws.connected), "feedError": self.ws.last_error if self.ws and not self.ws.connected else None,
                "quiet": now - self.seen_t if self.seen_t else None, "age": now - self.ok_t if self.ok_t else None}
