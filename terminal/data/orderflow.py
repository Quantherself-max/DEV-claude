"""Flux d'ordres en direct (V15), cote serveur : carnet d'ordres, nombre d'ordres par prix, ruban des transactions.

- Carnet Binance futures (profondeur reelle) : flux des differences a 100 ms (route /public de fstream) + photo REST de 1000 niveaux,
  synchronises selon la regle publiee par Binance (lastUpdateId de la photo, puis U / u / pu de chaque evenement) ; au moindre trou,
  nouvelle photo. Taille en pieces (SOL, BTC) par prix.
- Nombre d'ordres par prix : Binance ne publie pas le detail ordre par ordre (« L3 »). Le carnet OKX du meme perpetuel USDT donne, pour
  chaque prix, la taille ET le NOMBRE d'ordres ; continuite controlee par seqId et somme de controle (CRC32 des 25 premiers niveaux).
- Ruban (transactions agregees Binance, recues par LiveFeed) : vitesse (transactions par seconde), part acheteuse, gros ordres executes
  (engine/gros.py), volume echange par prix de la derniere heure, latence (heure de l'evenement chez Binance -> reception ici).
V72 : plus d'absorptions « en direct » (une minute d'echanges a un prix). Mesurees sur 48 journees de 2026 (BTC et SOL, chaque transaction) : le prix
passait au travers dans les minutes suivantes trois fois sur quatre, et parmi celles d'ou il repartait, une sur trois seulement tenait une heure. Il reste une
seule definition, celle des bougies (engine/absorption.py), mesuree sur sept ans.
SimFlow fabrique les memes donnees en mode simule (prix fictifs) pour que l'ecran fonctionne hors ligne."""
from __future__ import annotations
import json
import math
import random
import threading
import time
import zlib
from collections import deque

from engine import gros
from . import okxct
from .ws import WSClient, port_fallbacks

OKX_DEPTH_CHECK = 25
FOOT_MIN = 60                                            # V72 : volume echange affiche a cote du carnet : la derniere heure


def base_of(sym: str) -> str:
    return sym[:-4] if sym.upper().endswith("USDT") else sym


def okx_inst(sym: str) -> str:
    return f"{base_of(sym.upper())}-USDT-SWAP"


def okx_checksum(bids, asks) -> int:
    """bids / asks : [(prix_texte, taille_texte)] du meilleur au moins bon. Entier signe 32 bits comme celui d'OKX."""
    parts = []
    for i in range(OKX_DEPTH_CHECK):
        if i < len(bids):
            parts += [bids[i][0], bids[i][1]]
        if i < len(asks):
            parts += [asks[i][0], asks[i][1]]
    return _signed(zlib.crc32(":".join(parts).encode()))


def _signed(c: int) -> int:
    c &= 0xFFFFFFFF
    return c - (1 << 32) if c >= 1 << 31 else c


class BinanceBook:
    """Carnet local d'une paire. fetch() -> photo REST {"lastUpdateId", "bids", "asks"}. Appeler on_event(dict) pour chaque depthUpdate."""

    def __init__(self, sym: str, fetch, threaded: bool = True, now=time.time):
        self.sym, self.fetch, self.threaded, self.now = sym, fetch, threaded, now
        self.lock = threading.Lock()
        self.bids: dict = {}
        self.asks: dict = {}
        self.buffer: list = []
        self.lid = None                  # lastUpdateId de la photo
        self.last_u = None
        self.need_first = True
        self.synced = False
        self.loading = False
        self.resyncs = 0
        self.error = ""
        self.last_event = 0.0
        self.lat = deque(maxlen=200)

    def on_event(self, ev: dict, recv_s: float | None = None):
        recv_s = recv_s or self.now()
        self.last_event = recv_s
        if ev.get("E"):
            self.lat.append(recv_s * 1000 - float(ev["E"]))
        start = False
        with self.lock:
            if not self.synced:
                self.buffer.append(ev)
                if len(self.buffer) > 2000:
                    self.buffer = self.buffer[-2000:]
                if not self.loading:
                    self.loading = start = True
            else:
                if not self._apply_locked(ev):
                    self._reset_locked()
                    self.buffer = [ev]
                    self.loading = start = True
        if start:
            if self.threaded:
                threading.Thread(target=self._load, name=f"carnet-{self.sym}", daemon=True).start()
            else:
                self._load()

    def _reset_locked(self):
        self.synced, self.need_first, self.lid, self.last_u = False, True, None, None
        self.resyncs += 1

    def _apply_locked(self, ev) -> bool:
        """Applique un evenement synchronise. False = trou dans la sequence : il faut une nouvelle photo."""
        U, u = int(ev["U"]), int(ev["u"])
        if self.need_first:
            if u < self.lid:
                return True                                  # plus ancien que la photo : ignore
            if U > self.lid:
                return False                                 # la photo est trop vieille
            self.need_first = False
        elif int(ev.get("pu", -1)) != self.last_u:
            return False
        for side, book in (("b", self.bids), ("a", self.asks)):
            for p, q in ev.get(side, ()):
                pf, qf = float(p), float(q)
                if qf == 0.0:
                    book.pop(pf, None)
                else:
                    book[pf] = qf
        self.last_u = u
        return True

    def _load(self):
        try:
            snap = self.fetch(self.sym)
            with self.lock:
                self.bids = {float(p): float(q) for p, q in snap["bids"] if float(q) > 0}
                self.asks = {float(p): float(q) for p, q in snap["asks"] if float(q) > 0}
                self.lid, self.need_first, self.last_u = int(snap["lastUpdateId"]), True, None
                buf, self.buffer = self.buffer, []
                ok = True
                for ev in buf:
                    if not self._apply_locked(ev):
                        ok = False
                        break
                self.synced = ok
                self.error = "" if ok else "photo trop ancienne, nouvel essai"
                if not ok:
                    self.need_first, self.lid = True, None
        except Exception as e:                               # reseau, format : on reessaiera au prochain evenement
            with self.lock:
                self.error = f"{type(e).__name__}: {e}"
                self.synced = False
        finally:
            with self.lock:
                self.loading = False

    def levels(self):
        with self.lock:
            if not self.synced:
                return [], []
            return list(self.bids.items()), list(self.asks.items())

    def latency(self):
        return _median(self.lat)


class OkxBook:
    """Carnet OKX « books » d'un perpetuel : prix -> (taille, nombre d'ordres). bad = True quand il faut se reabonner."""

    def __init__(self, inst: str):
        self.inst = inst
        self.lock = threading.Lock()
        self.bids: dict = {}            # prix_texte -> (taille_texte, nb_ordres)
        self.asks: dict = {}
        self.seq = None
        self.synced = False
        self.bad = False
        self.check = True               # somme de controle verifiee (desactivee si elle ne correspond jamais : format change ?)
        self.mismatch = 0
        self.mismatch_fresh = 0
        self.last_event = 0.0
        self.resub_at = 0.0
        self.error = ""

    def on_data(self, action: str, d: dict, recv_s: float):
        with self.lock:
            self.last_event = recv_s
            if action == "snapshot":
                self.bids = {x[0]: (x[1], int(x[3]) if len(x) > 3 else 0) for x in d.get("bids", ())}
                self.asks = {x[0]: (x[1], int(x[3]) if len(x) > 3 else 0) for x in d.get("asks", ())}
                self.synced, self.bad = True, False
                fresh = True
            else:
                if not self.synced or (self.seq is not None and int(d.get("prevSeqId", -1)) != self.seq):
                    self.synced, self.bad, self.error = False, True, "trou dans la sequence"
                    return
                for side, book in (("bids", self.bids), ("asks", self.asks)):
                    for x in d.get(side, ()):
                        if float(x[1]) == 0.0:
                            book.pop(x[0], None)
                        else:
                            book[x[0]] = (x[1], int(x[3]) if len(x) > 3 else 0)
                fresh = False
            self.seq = int(d["seqId"]) if d.get("seqId") is not None else self.seq
            if self.check and d.get("checksum") is not None:
                b = sorted(self.bids.items(), key=lambda kv: -float(kv[0]))[:OKX_DEPTH_CHECK]
                a = sorted(self.asks.items(), key=lambda kv: float(kv[0]))[:OKX_DEPTH_CHECK]
                if okx_checksum([(p, v[0]) for p, v in b], [(p, v[0]) for p, v in a]) != int(d["checksum"]):
                    self.mismatch += 1
                    if fresh:
                        self.mismatch_fresh += 1
                    if self.mismatch_fresh >= 3:                  # meme une photo neuve ne correspond pas : on cesse de verifier
                        self.check, self.error = False, "somme de contrôle OKX non reconnue : vérification désactivée"
                    else:
                        self.synced, self.bad, self.error = False, True, "somme de contrôle différente"

    def levels(self):
        """[(prix, taille, nb_ordres)] de chaque cote."""
        with self.lock:
            if not self.synced:
                return [], []
            return ([(float(p), float(v[0]), v[1]) for p, v in self.bids.items()],
                    [(float(p), float(v[0]), v[1]) for p, v in self.asks.items()])


def _nice(raw: float) -> float:
    if raw <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= raw * 0.999:
            return round(m * e, 12)
    return 10 * e


class Tape:
    """Ruban d'une paire (transactions agregees Binance)."""

    def __init__(self, sym: str, now=time.time):
        self.sym, self.now = sym, now
        self.lock = threading.Lock()
        self.recent: deque = deque()                     # (t_reception_s, cote) des 60 dernieres secondes
        self.big = gros.Gros(gros.floor_of(sym), keep=2)  # V72 : gros ordres recus en direct (data/trades.py a tous ceux des 15 derniers jours)
        self.foot: dict = {}                             # V72 : prix -> [achat agressif, vente agressive, transactions] de la derniere heure
        self.foot_step = None                            # finesse des prix : environ 0,001 % (1 $ sur le BTC)
        self.mins: deque = deque()                       # (minute, {prix: [achat, vente, transactions]}) : ce qui sortira de l'heure
        self.since = int(self.now() * 1000)
        self.lat = deque(maxlen=200)
        self.last = None

    def on_trade(self, price: float, qty: float, buyer_maker: bool, t_ms: int, e_ms: int | None = None, recv_s: float | None = None):
        recv_s = recv_s or self.now()
        side = "sell" if buyer_maker else "buy"             # acheteur « maker » = c'est le vendeur qui a frappe le carnet
        with self.lock:
            self.last = (price, t_ms)
            self.recent.append((recv_s, side))
            while self.recent and self.recent[0][0] < recv_s - 60:
                self.recent.popleft()
            if e_ms:
                self.lat.append(recv_s * 1000 - e_ms)
            self._foot_add(recv_s, price, side, qty)
            self.big.add(price, qty, buyer_maker, int(t_ms))

    def _foot_add(self, t_s: float, price: float, side: str, qty: float):
        """V72 : volume echange par prix sur une heure glissante. Avant, tout s'accumulait depuis le demarrage : illisible au bout d'une
        journee, et une memoire qui grossissait sans fin."""
        if self.foot_step is None:
            self.foot_step = _nice(price * 1e-5)
        st, m = self.foot_step, int(t_s // 60)
        p = round(math.floor(price / st + 1e-9) * st, 10)
        self._foot_cut(m)
        if not self.mins or self.mins[-1][0] < m:
            self.mins.append((m, {}))
        i = 0 if side == "buy" else 1
        for d in (self.foot, self.mins[-1][1]):
            f = d.setdefault(p, [0.0, 0.0, 0])
            f[i] += qty
            f[2] += 1

    def _foot_cut(self, m: int):
        while self.mins and self.mins[0][0] <= m - FOOT_MIN:
            for p, (b, s, n) in self.mins.popleft()[1].items():
                f = self.foot.get(p)
                if f is None:
                    continue
                f[0], f[1], f[2] = f[0] - b, f[1] - s, f[2] - n
                if f[2] <= 0:                                # plus aucune transaction de l'heure a ce prix : pas de residu d'arrondi
                    del self.foot[p]

    def hour(self) -> tuple:
        """({prix: (achats, ventes)}, debut de la fenetre en ms) : la derniere heure, ou depuis le demarrage s'il est plus recent."""
        now = self.now()
        with self.lock:
            self._foot_cut(int(now // 60))
            return {p: (f[0], f[1]) for p, f in self.foot.items()}, max(self.since, int((now - FOOT_MIN * 60) * 1000))

    def speed(self, window: float = 5.0):
        now = self.now()
        with self.lock:
            sel = [s for t, s in self.recent if t >= now - window]
        n = len(sel)
        return {"perSec": round(n / window, 1), "buyShare": (sum(1 for s in sel if s == "buy") / n) if n else None, "n60": len(self.recent)}

    def latency(self):
        return _median(self.lat)


def _median(xs):
    if not xs:
        return None
    s = sorted(xs)
    return round(s[len(s) // 2])


def ladder_rows(step: float, center: float, rows: int, bids, asks, okx_bids=(), okx_asks=(), foot=None):
    """Regroupe le carnet par tranche de prix `step` autour de `center`. Ligne : [prix_bas, taille_achat, taille_vente, ordres_achat,
    ordres_vente, echange_achat, echange_vente], du plus haut prix au plus bas."""
    k0 = math.floor(center / step)
    half = rows // 2
    lo_k, hi_k = k0 - half, k0 + half
    acc = {k: [0.0, 0.0, 0, 0, 0.0, 0.0] for k in range(lo_k, hi_k + 1)}

    def put(price, idx, val):
        k = math.floor(price / step + 1e-9)
        r = acc.get(k)
        if r is not None:
            r[idx] += val

    for p, q in bids:
        put(p, 0, q)
    for p, q in asks:
        put(p, 1, q)
    for p, _sz, n in okx_bids:
        put(p, 2, n)
    for p, _sz, n in okx_asks:
        put(p, 3, n)
    for p, (b, s) in (foot or {}).items():
        put(p, 4, b)
        put(p, 5, s)
    return [[round(k * step, 10), *v] for k, v in sorted(acc.items(), reverse=True)]


def more_levels(step: float, okx_bids, okx_asks, ct: float | None, deep: dict | None):
    """V72 : ce qui s'ajoute au carnet Binance en direct, en pieces : OKX en direct (tailles en contrats de `ct` pieces), puis les carnets
    photographies (deep["rows"] : (bourse, cote, prix, dollars)). Une photo d'OKX ne compte que la ou le direct ne va pas. Tranches plus
    fines que les photos : le direct seulement. ct None : taille du contrat pas encore connue, OKX attend. -> (achats, ventes, noms des bourses)."""
    if ct is None:
        okx_bids, okx_asks, ct = [], [], 0.0
    bids, asks = [(p, s * ct) for p, s, _ in okx_bids], [(p, s * ct) for p, s, _ in okx_asks]
    names = ["OKX"] if bids or asks else []
    if deep and deep.get("rows") and step >= 0.9 * deep["step"]:
        lo, hi = min((p for p, _ in bids), default=math.inf), max((p for p, _ in asks), default=-math.inf)
        for ex, side, p, usd in deep["rows"]:
            if ex == "OKX" and lo <= p <= hi:
                continue
            (bids if side == "bid" else asks).append((p, usd / p))
            if ex not in names:
                names.append(ex)
    return bids, asks, names


class OrderFlow:
    """Coordonne les carnets et le ruban de toutes les paires. LiveFeed lui transmet les transactions (on_trade)."""

    def __init__(self, symbols, ws_public: str, okx_ws: str, fetch_snapshot, ssl_context=None, now=time.time, threaded: bool = True):
        self.symbols = [s.upper() for s in symbols]
        self.ws_public, self.okx_ws, self.ctx, self.now = ws_public.rstrip("/"), okx_ws, ssl_context, now
        self.books = {s: BinanceBook(s, fetch_snapshot, threaded, now) for s in self.symbols}
        self.okx = {okx_inst(s): OkxBook(okx_inst(s)) for s in self.symbols}
        self.tapes = {s: Tape(s, now) for s in self.symbols}
        self.clients: dict = {}
        self._ping = 0.0
        self.okx_error = ""

    # --- messages ---
    def on_depth(self, text: str):
        m = json.loads(text)
        x = m.get("data", m)
        if x.get("e") != "depthUpdate":
            return
        b = self.books.get(x["s"].upper())
        if b:
            b.on_event(x, self.now())

    def on_okx(self, text: str):
        now = self.now()
        if now - self._ping > 20:                                 # OKX coupe une connexion muette : petit « ping » regulier
            self._ping = now
            c = self.clients.get("okx")
            if c:
                c.send_text("ping")
        if text == "pong":
            return
        m = json.loads(text)
        if m.get("event") == "error":
            self.okx_error = f"{m.get('code')}: {m.get('msg')}"
            return
        arg = m.get("arg") or {}
        bk = self.okx.get(arg.get("instId"))
        if not bk or arg.get("channel") != "books" or not m.get("data"):
            return
        bk.on_data(m.get("action", "update"), m["data"][0], now)
        if bk.bad and now - bk.resub_at >= 2.0:                      # pas plus d'un reabonnement toutes les 2 s par paire
            bk.resub_at = now
            self._resubscribe(bk.inst)

    def _subscribe_all(self, client):
        client.send_text(json.dumps({"op": "subscribe", "args": [{"channel": "books", "instId": i} for i in self.okx]}))

    def _resubscribe(self, inst):
        c = self.clients.get("okx")
        bk = self.okx[inst]
        bk.bad = False
        if c:
            arg = [{"channel": "books", "instId": inst}]
            c.send_text(json.dumps({"op": "unsubscribe", "args": arg}))
            c.send_text(json.dumps({"op": "subscribe", "args": arg}))

    def on_trade(self, sym: str, x: dict, recv_s: float | None = None):
        tp = self.tapes.get(sym.upper())
        if tp:
            tp.on_trade(float(x["p"]), float(x["q"]), bool(x.get("m")), int(x["T"]), int(x["E"]) if x.get("E") else None, recv_s)

    # --- lecture ---
    def ladder(self, sym: str, step: float, rows: int = 60, center: float | None = None, deep: dict | None = None, traded=None) -> dict:
        """V72 : tailles de Binance et d'OKX en direct, plus ce que les autres carnets photographies montrent (deep : data/murs.py) ; volumes
        echanges : `traded` ({prix: (achats, ventes)}, debut) d'apres chaque transaction, sinon le direct de la derniere heure."""
        sym = sym.upper()
        bk, ok, tp = self.books[sym], self.okx[okx_inst(sym)], self.tapes[sym]
        bids, asks = bk.levels()
        obids, oasks = ok.levels()
        bb = max((p for p, _ in bids), default=None)
        ba = min((p for p, _ in asks), default=None)
        mid = center or ((bb + ba) / 2 if bb and ba else (tp.last[0] if tp.last else None))
        foot, since = traded or tp.hour()
        out = {"symbol": sym, "ready": mid is not None, "step": step, "mid": mid, "bestBid": bb, "bestAsk": ba, "since": since,
               "book": {"source": "Binance", "synced": bk.synced, "error": bk.error, "resyncs": bk.resyncs},
               "orders": {"source": "OKX", "synced": ok.synced, "check": ok.check, "error": ok.error or self.okx_error},
               "tape": tp.speed(), "latency": {"trades": tp.latency(), "book": bk.latency()}}
        if mid is None or step <= 0:
            out["rows"] = []
            return out
        b2, a2, names = more_levels(step, obids, oasks, okxct.size(base_of(sym)), deep)
        out["book"]["names"] = [n for n, on in (("Binance", bool(bids)),) if on] + names
        out["rows"] = ladder_rows(step, mid, max(4, min(int(rows), 400)), bids + b2, asks + a2, obids, oasks, foot)
        return out

    def status(self):
        return {k: {"connected": c.connected, "lastMsg": c.last_msg, "error": c.last_error, "connects": c.connects} for k, c in self.clients.items()}

    # --- vie ---
    def start(self):
        if self.clients:
            return
        streams = "/".join(f"{s.lower()}@depth@100ms" for s in self.symbols)
        self.clients["depth"] = WSClient(f"{self.ws_public}/stream?streams={streams}", self.on_depth, "carnet", self.ctx)
        self.clients["okx"] = WSClient(self.okx_ws, self.on_okx, "okx", self.ctx, idle_timeout=45.0, on_open=self._on_okx_open,
                                       fallbacks=port_fallbacks(self.okx_ws))
        for c in self.clients.values():
            c.start()
        from .external import http_json
        self._stop = threading.Event()                            # une taille manque (OKX injoignable) : on redemande tant que le terminal tourne
        okxct.learn([base_of(s) for s in self.symbols], http_json, self._stop)       # V74 : paires dont la taille de contrat n'est pas connue d'avance

    def _on_okx_open(self, client):
        for bk in self.okx.values():
            bk.synced, bk.seq = False, None
        self._subscribe_all(client)

    def stop(self):
        if self.clients:
            self._stop.set()
        for c in self.clients.values():
            c.stop()
        self.clients = {}


class SimFlow:
    """Meme interface qu'OrderFlow, donnees fabriquees autour du prix simule (mode « donnees simulees »)."""

    def __init__(self, symbols, price_of, now=time.time, seed: int = 3):
        self.symbols = [s.upper() for s in symbols]
        self.price_of, self.now = price_of, now
        self.rnd = random.Random(seed)
        self.tapes = {s: Tape(s, now) for s in self.symbols}
        self.lock = threading.Lock()
        self._last = {s: now() for s in self.symbols}

    def _pump(self, sym):
        """Ajoute les transactions fictives ecoulees depuis le dernier appel (environ 20 par seconde)."""
        now = self.now()
        last = self._last.get(sym, now - 1)
        n = min(400, int((now - last) * 20))
        if n <= 0:
            return
        self._last[sym] = now
        px = self.price_of(sym)
        if not px:
            return
        tp = self.tapes[sym]
        dec = max(2, 6 - math.floor(math.log10(px)))                 # V42 : decimales selon le prix (PUMP a 0,004 : arrondi a 2 decimales = 0)
        for i in range(n):
            t = last + (i + 1) * (now - last) / n
            p = round(px * (1 + self.rnd.gauss(0, 0.0004)), dec)
            usd = math.exp(self.rnd.gauss(8.0, 1.6))
            if self.rnd.random() < 0.002:                            # de temps en temps, un gros ordre
                usd = tp.big.floor * math.exp(self.rnd.gauss(1.0, 0.8))
            tp.on_trade(p, usd / p, self.rnd.random() < 0.5, int(t * 1000), int(t * 1000) - 40, t)

    def ladder(self, sym: str, step: float, rows: int = 60, center: float | None = None, deep: dict | None = None, traded=None) -> dict:
        sym = sym.upper()
        with self.lock:
            self._pump(sym)
        px = self.price_of(sym)
        tp = self.tapes[sym]
        foot, since = traded or tp.hour()
        out = {"symbol": sym, "ready": bool(px), "simulated": True, "step": step, "mid": px, "since": since,
               "book": {"source": "simulé", "synced": True, "error": "", "resyncs": 0},
               "orders": {"source": "simulé", "synced": True, "check": True, "error": ""},
               "tape": tp.speed(), "latency": {"trades": 40, "book": 60}}
        if not px or step <= 0:
            out["rows"] = []
            return out
        rnd = random.Random(int(self.now() * 2))                      # le carnet bouge deux fois par seconde
        tick = max(step / 5, px * 1e-5)
        bids, asks, ob, oa = [], [], [], []
        for i in range(1, int(rows * step / tick / 2) + 2):
            for book, okx, p in ((bids, ob, px - i * tick), (asks, oa, px + i * tick)):
                q = rnd.expovariate(1.0) * 40000 / px * (3 if rnd.random() < 0.04 else 1)
                book.append((p, q))
                okx.append((p, q, max(1, int(q * px / 4000) + rnd.randint(0, 3))))
        b2, a2, names = more_levels(step, (), (), 1.0, deep)
        out["book"]["names"] = ["Binance", "OKX"] + [n for n in names if n != "OKX"]
        out["rows"] = ladder_rows(step, center or px, max(4, min(int(rows), 400)), bids + b2, asks + a2, ob, oa, foot)
        out["bestBid"], out["bestAsk"] = px - tick, px + tick
        return out

    def status(self):
        return {"simulé": {"connected": True, "lastMsg": self.now(), "error": "", "connects": 1}}

    def start(self):
        pass

    def stop(self):
        pass
