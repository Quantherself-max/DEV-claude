"""Le carnet de bord des options (V71) : tous les échanges lus chez Deribit, rangés, et la position de chaque option.

- Un fichier par jour (`data_local/options/BTC/2026-12-23.opt`, environ 300 Ko, 40 jours gardés) : chaque échange tel que Deribit l'a donné (aucun arrondi),
  et ce qu'on en a tiré : flux toutes les 5 minutes, une ligne par jambe d'ordre, gros ordres. Si une version future change une formule,
  elle repart des échanges. Écriture d'un seul coup : une coupure de courant laisse l'ancien fichier intact.
- La position nette des preneurs dans chaque option vivante : achats moins ventes depuis sa création. Deribit numérote les échanges de
  chaque option à partir de 1 : la suite des numéros PROUVE qu'il n'en manque aucun. Tant qu'il en manque, la position n'est pas utilisée.
- Les relevés de chaque heure (volatilité, prix de la peur, fourchettes, gamma), gardés sans limite courte : ils servent à vérifier plus tard
  si ce que les options annonçaient est arrivé.

Ce module ne lit pas le réseau (voir ingest/optflow.py) et ne fait aucun affichage."""
from __future__ import annotations
import bisect
import json
import math
import re
import struct
import sys
import threading
import time
import zlib
from array import array
from datetime import datetime, timezone
from pathlib import Path

from data import longhist as lh
from data.files import write_text
from quant import optlab as ol
from quant import whales as qw

DAY, HOUR, STEP, MIN = ol.DAY, ol.HOUR, 300_000, 60_000
NB = DAY // STEP                                                         # cases de 5 minutes par jour
# une case : primes et volumes des quatre familles, delta (dollars) des quatre familles, vega, gamma, delta des blocs (net, brut), delta par
# durée (quatre classes), delta des blocs couverts (écarté du sens), nombre d'échanges, puis ORDRE PAR ORDRE : paris à la hausse, paris à la baisse
# (un call spread acheté est un seul pari à la hausse, pas un pari de chaque côté), vega brut ; enfin le dernier indice
PREM, VOL, DELTA, VEGA, GAMMA, BNET, BGROSS, TEN, HEDGED, NTR, UP, DN, VGROSS, PX, NF = 0, 4, 8, 12, 13, 14, 15, 16, 20, 21, 22, 23, 24, 25, 26
RAW = "IHBIIIIIHBBQ"                                                     # heure, option, achat, quantité, prix, volatilité, indice, numéro, groupe, jambes, drapeaux, id
RANGED = 4                                                               # drapeau d'un échange déjà rangé dans un ordre
LEGS = "HHfffB"                                                          # minute du jour, option, quantité signée, prime signée, delta signé, drapeaux (1 bloc, 2 couvert, 4 première jambe)
VERSION = 3
BIG_USD, BIG_NOTIONAL = 20_000.0, 1_000_000.0                             # ordre gardé avec ses jambes : prime échangée, ou montant couvert
KEEP_DAYS, RAW_DAYS = 35, 40
LATE = 1500                                                              # ms : une jambe d'un bloc peut arriver un instant après les autres
ERR = (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, zlib.error, EOFError)


def iso(d: int) -> str:
    return datetime.fromtimestamp(d * 86400, timezone.utc).strftime("%Y-%m-%d")


def cover(iv: list, s: int) -> bool:
    """Ajoute le numéro s à des intervalles [début, fin] triés et séparés ; faux s'il y était déjà."""
    for i in range(len(iv) - 1, -1, -1):
        a, b = iv[i]
        if a <= s <= b:
            return False
        if s > b:
            joined = i + 1 < len(iv) and iv[i + 1][0] == s + 1
            if s == b + 1:
                iv[i][1] = iv[i + 1][1] if joined else s
                if joined:
                    del iv[i + 1]
            elif joined:
                iv[i + 1][0] = s
            else:
                iv.insert(i + 1, [s, s])
            return True
    if iv and iv[0][0] == s + 1:
        iv[0][0] = s
    else:
        iv.insert(0, [s, s])
    return True


def span(iv: list, a: int, b: int) -> None:
    """Ajoute la période [a, b] à des périodes lues (triées, fusionnées si elles se touchent)."""
    iv.append([a, b])
    iv.sort()
    out = [iv[0]]
    for x in iv[1:]:
        if x[0] <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], x[1])
        else:
            out.append(x)
    iv[:] = out


class Day:
    """Une journée UTC."""

    def __init__(self, d: int):
        self.d, self.t0 = d, d * DAY
        self.flow = array("d", bytes(8 * NB * NF))
        self.legs = [array(c) for c in LEGS]
        self.raw = [array(c) for c in RAW]
        self.names, self.groups = [], []
        self._ni, self._gi = {}, {}
        self.ids: set = set()
        self.open: dict = {}                                              # ordres dont une jambe peut encore arriver
        self.orders: list = []
        self.full = False                                                 # journée lue en entier
        self.idle = False                                                 # au repos : échanges et gros ordres sur le disque seulement
        self.redone = False                                               # refaite à partir de ses échanges (formules changées)

    # ---------- remplissage ----------
    def _name(self, n: str) -> int:
        i = self._ni.get(n)
        if i is None:
            i = self._ni[n] = len(self.names)
            self.names.append(n)
        return i

    def add(self, g: dict) -> bool:
        i = int(re.sub(r"\D", "", g["id"]) or 0)
        if i in self.ids:
            return False
        self.ids.add(i)
        gi = 0
        if g["group"]:
            gi = self._gi.get(g["group"])
            if gi is None:
                self.groups.append(g["group"])
                gi = self._gi[g["group"]] = len(self.groups)
        vals = (g["t"] - self.t0, self._name(g["name"]), 1 if g["dir"] > 0 else 0, round(g["amount"] * 1e4), round(g["price"] * 1e6), round((g["iv"] or 0) * 1e4),
                round(g["index"] * 100), g["seq"], gi, min(255, g["nlegs"]), (1 if g["block"] else 0) | (2 if g["liq"] else 0), i)
        for a, v in zip(self.raw, vals):
            a.append(v)
        g["_j"] = len(self.raw[0]) - 1
        self.open.setdefault(ol.key(g), []).append(g)
        return True

    def close(self, before: int, basis) -> list:
        """Range les ordres terminés : toutes leurs jambes sont d'avant `before`. Renvoie les gros."""
        out = []
        for k in [k for k, L in self.open.items() if L[-1]["t"] < before]:
            L = self.open.pop(k)
            for g in L:
                self.raw[10][g["_j"]] |= RANGED
            o = ol.order(L, basis)
            self._store(o)
            if o["gross"] >= BIG_USD or o["notional"] >= BIG_NOTIONAL:
                o["id"] = int(re.sub(r"\D", "", L[0]["id"]) or 0)
                self.orders.append(o)
                out.append(o)
        return out

    def _store(self, o: dict) -> None:
        t = max(0, min(DAY - 1, o["t"] - self.t0))
        F, r = self.flow, t // STEP * NF
        flag, net = (1 if o["block"] else 0) | (2 if o["hedged"] else 0) | 4, 0.0
        for g in o["legs"]:
            k = ol.fam(g["kind"], g["dir"])
            F[r + PREM + k] += abs(g["prem"])
            F[r + VOL + k] += g["amount"]
            if o["hedged"]:
                F[r + HEDGED] += abs(g["delta"])
            else:
                F[r + DELTA + k] += g["delta"]
                F[r + TEN + ol.tenor(g["expiry"], o["t"])] += g["delta"]
                net += g["delta"]
            for a, v in zip(self.legs, (t // MIN, self._name(g["name"]), g["dir"] * g["amount"], g["prem"], 0.0 if o["hedged"] else g["delta"], flag)):
                a.append(v)
            flag &= 3
        F[r + (UP if net > 0 else DN)] += net
        if o["block"]:
            F[r + BNET] += net
            F[r + BGROSS] += abs(net)
        F[r + VEGA] += o["vega"]
        F[r + VGROSS] += abs(o["vega"])
        F[r + GAMMA] += o["gamma"]
        F[r + NTR] += o["n"]
        F[r + PX] = o["index"]

    def nets(self):
        """(minute, delta net) de chaque ordre de la journée : ses jambes se suivent, la première porte un drapeau."""
        m, run = None, 0.0
        for k, v, f in zip(self.legs[0], self.legs[4], self.legs[5]):
            if f & 4:
                if m is not None:
                    yield m, run
                m, run = k, 0.0
            run += v
        if m is not None:
            yield m, run

    def rest(self) -> Day:
        """Journée finie : plus rien n'y sera ajouté. Ses échanges et ses gros ordres restent sur le disque ; en mémoire, seulement les sommes et les jambes."""
        self.ids, self.raw, self.orders, self.open, self._ni, self._gi = set(), [array(c) for c in RAW], [], {}, {}, {}
        self.groups = []
        self.names = [sys.intern(n) for n in self.names]                  # les mêmes options reviennent chaque jour : un seul texte pour toutes les journées
        self.flow = array("f", self.flow)
        self.idle = True
        return self

    # ---------- fichier ----------
    def pack(self, raw: bool = True) -> tuple:
        flow = [("f", array("f", (self.flow[b * NF + j] for b in range(NB)))) for j in range(NF)]
        orders = zlib.compress(json.dumps(self.orders, separators=(",", ":")).encode("utf-8"), 6)
        sec = {"flow": lh.pack_columns(flow), "legs": lh.pack_columns(list(zip(LEGS, self.legs))), "orders": orders}
        if raw:
            sec["raw"] = lh.pack_columns(list(zip(RAW, self.raw)))
        return {"v": VERSION, "day": self.d, "names": self.names, "groups": self.groups, "n": len(self.raw[0]), "full": self.full}, sec

    def save(self, folder: Path) -> None:
        if self.idle:                                                     # le fichier en sait plus que la mémoire : jamais écrasé
            return
        folder.mkdir(parents=True, exist_ok=True)
        head, sec = self.pack()
        lh.write_pack(folder / f"{iso(self.d)}.opt", head, sec)

    @classmethod
    def load(cls, path: Path, live: bool = False):
        """`live` : la journée va encore recevoir des échanges (identifiants, gros ordres et ordres en cours relus) ; sinon elle est rendue au repos."""
        p = lh.Pack(path)
        h = p.head
        self = cls(int(h["day"]))
        self.names, self.groups, self.full = list(h["names"]), list(h["groups"]), bool(h["full"])
        self._ni, self._gi = {n: i for i, n in enumerate(self.names)}, {g: i + 1 for i, g in enumerate(self.groups)}
        if h["v"] != VERSION:                                             # formules changées : on refait la journée avec ses échanges, une fois pour toutes
            self = cls._again(p)
            try:
                self.save(path.parent)
            except OSError:
                pass
            return self if live else self.rest()
        cols = p.columns("flow")
        for j, c in enumerate(cols):
            self.flow[j::NF] = array("d", c)
        self.legs = p.columns("legs")
        if not live:
            return self.rest()
        self.orders = json.loads(zlib.decompress(p.raw("orders")).decode("utf-8"))
        self.raw = p.columns("raw")
        self.ids = set(self.raw[11])
        for g in self.trades():
            if not self.raw[10][g["_j"]] & RANGED:                        # ordre pas encore terminé quand le terminal s'est arrêté
                self.open.setdefault(ol.key(g), []).append(g)
        return self

    @classmethod
    def load_orders(cls, path: Path) -> list:
        """Les gros ordres d'une journée finie, sans relire le reste."""
        p = lh.Pack(path)
        return json.loads(zlib.decompress(p.raw("orders")).decode("utf-8")) if p.head["v"] == VERSION else cls._again(p).orders

    @classmethod
    def _again(cls, p):
        old = cls(int(p.head["day"]))
        old.names, old.groups, old.raw = list(p.head["names"]), list(p.head["groups"]), p.columns("raw")
        new = cls(old.d)
        L = list(old.trades())
        for g in L:
            new.add(g)
        new.close(1 << 62, ol.Basis.of_legs(L))
        new.full, new.redone = bool(p.head["full"]), True
        try:                                                              # « ouvre » ou « ferme » n'est su qu'en direct : repris de l'ancien fichier
            oc = {o["id"]: o.get("oc") for o in json.loads(zlib.decompress(p.raw("orders")).decode("utf-8"))}
        except ERR:
            oc = {}
        for o in new.orders:
            o["oc"] = oc.get(o["id"])
        return new

    def trades(self):
        """Les échanges gardés, sous la forme de quant.optlab.leg."""
        metas = [qw.parse_name(n) for n in self.names]
        R = self.raw
        for j in range(len(R[0])):
            m = metas[R[1][j]]
            yield {"_j": j, "t": self.t0 + R[0][j], "name": self.names[R[1][j]], "kind": m["kind"], "strike": m["strike"], "expiry": m["expiry"], "dir": 1 if R[2][j] else -1,
                   "amount": R[3][j] / 1e4, "price": R[4][j] / 1e6, "iv": R[5][j] / 1e4 or None, "index": R[6][j] / 100, "seq": R[7][j],
                   "group": self.groups[R[8][j] - 1] if R[8][j] else None, "nlegs": R[9][j], "block": bool(R[10][j] & 1), "liq": bool(R[10][j] & 2), "id": str(R[11][j])}

    def hours(self) -> array:
        """Les mêmes sommes, heure par heure (l'indice : le dernier connu de l'heure)."""
        out = array("f", bytes(4 * 24 * NF))
        for b in range(NB):
            h, r = b // 12 * NF, b * NF
            for j in range(NF - 1):
                out[h + j] += self.flow[r + j]
            if self.flow[r + PX]:
                out[h + PX] = self.flow[r + PX]
        return out


HIST = ("t", "px", "iv1", "iv7", "iv30", "iv90", "rr", "fear", "oiC", "oiP", "gex", "share", "flip", "d10", "d25", "d75", "d90", "w10", "w25", "w75", "w90")


class Desk:
    def __init__(self, folder, cur: str = "BTC", now=time.time):
        self.dir, self.cur, self.now = Path(folder) / "options" / cur, cur, now
        self.lock = threading.RLock()
        self.days: dict[int, Day] = {}
        self.long: dict[int, array] = {}                                  # jour -> sommes par heure (toutes les journées connues)
        self.pos: dict[str, list] = {}                                    # option -> [net, acheté, vendu, intervalles de numéros lus]
        self.read: list = []                                              # périodes lues en entier [de, à] (ms)
        self.hist: list = []
        self.marks: dict = {}                                             # échéance passée -> prix de règlement
        self.rows: list = []
        self.chain_t = 0
        self.basis = ol.Basis()
        self.surf = None
        self._oi: dict = {}
        self._wait: list = []                                             # gros ordres dont on attend l'effet sur l'intérêt ouvert
        self._lru: dict = {}
        self.stamp = 0
        self.error = None
        self._load()

    def now_ms(self) -> int:
        return int(self.now() * 1000)

    # ---------- disque ----------
    def _load(self) -> None:
        today = self.now_ms() // DAY
        try:
            s = json.loads((self.dir / "etat.json").read_text(encoding="utf-8"))
            self.pos = {k: [v[0], v[1], v[2], [list(x) for x in v[3]]] for k, v in s["pos"].items()}
            self.read = [list(x) for x in s["read"]]
            self.marks = {int(k): float(v) for k, v in s.get("marks", {}).items()}
        except ERR:
            self.pos, self.read, self.marks = {}, [], {}
        try:
            p = lh.Pack(self.dir / "heures.pack")
            self.hist = [list(x) for x in zip(*p.columns("hist"))] if "hist" in p.head["sections"] else []
            if p.head["v"] == VERSION:
                c = p.columns("long")
                for i, d in enumerate(c[0]):
                    self.long[d] = array("f", (c[1 + j][i * 24 + h] for h in range(24) for j in range(NF)))
            else:                                                         # colonnes changées : le dernier mois se refait avec ses échanges, plus bas ; le reste se relit
                old = (today - KEEP_DAYS) * DAY
                self.read = [[max(a, old), b] for a, b in self.read if b > old]
        except ERR:
            self.long, self.hist = {}, []
        for d in range(today - KEEP_DAYS, today + 1):
            f = self.dir / f"{iso(d)}.opt"
            if f.exists():
                try:
                    self.days[d] = Day.load(f, live=d >= today - 1)
                    if self.days[d].redone:
                        self.long[d] = self.days[d].hours()
                except ERR as e:
                    self.error = f"journée {iso(d)} illisible : {e}"
                    try:
                        f.replace(f.with_suffix(".abime"))
                    except OSError:                                       # tenu par un autre programme (antivirus) : la journée sera relue, et ce fichier remplacé
                        pass
                    self.read = [x for a, b in self.read for x in ([a, d * DAY - 1], [(d + 1) * DAY, b]) if x[0] < x[1]]

    def save(self, days=None) -> None:
        """Les journées d'abord, l'état ensuite : après une coupure, ce qui manque à l'état est simplement relu."""
        with self.lock:
            today = self.now_ms() // DAY
            try:
                for d in sorted(self.days if days is None else days):
                    if d >= today - 1 or days is not None:
                        self.days[d].save(self.dir)
                self.dir.mkdir(parents=True, exist_ok=True)
                ds = sorted(self.long)
                cols = [("I", array("I", ds))] + [("f", array("f", (self.long[d][h * NF + j] for d in ds for h in range(24)))) for j in range(NF)]
                sec = {"long": lh.pack_columns(cols)}
                if self.hist:
                    sec["hist"] = lh.pack_columns([("d", array("d", (float("nan") if x is None else x for x in c))) for c in zip(*self.hist)])
                lh.write_pack(self.dir / "heures.pack", {"v": VERSION}, sec)
                write_text(self.dir / "etat.json", json.dumps({"read": self.read, "marks": self.marks,
                                                               "pos": {k: [round(v[0], 4), round(v[1], 4), round(v[2], 4), v[3]] for k, v in self.pos.items()}}))
                self.error = None
            except OSError as e:
                self.error = f"enregistrement impossible : {e}"

    def tidy(self) -> None:
        """Ménage du jour : options échues, journées trop anciennes (leurs sommes par heure restent), vieux échanges."""
        with self.lock:
            now = self.now_ms()
            today = now // DAY
            self.pos = {k: v for k, v in self.pos.items() if (qw.parse_name(k) or {"expiry": 0})["expiry"] > now - 2 * DAY}
            for d in [d for d in self.days if d < today - KEEP_DAYS]:
                del self.days[d]
            for d, x in self.days.items():
                if d < today - 1 and not x.idle:
                    try:
                        x.save(self.dir)                                  # ses derniers échanges d'abord (PC en veille avant l'enregistrement)
                    except OSError as e:
                        self.error = f"enregistrement impossible : {e}"
                        continue
                    x.rest()
                    self._lru.pop(d, None)
            self.marks = {k: v for k, v in self.marks.items() if k > now - 90 * DAY}
            self.hist = self.hist[-24 * 800:]
            for f in self.dir.glob("*.opt"):
                try:
                    d = int(datetime.strptime(f.stem, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) // 86400
                    if d < today - RAW_DAYS:
                        f.unlink()
                except (ValueError, OSError):
                    continue

    # ---------- échanges ----------
    def last_t(self) -> int:
        return self.read[-1][1] if self.read else 0

    def _count(self, g: dict) -> bool:
        p = self.pos.get(g["name"])
        if p is None:
            p = self.pos[g["name"]] = [0.0, 0.0, 0.0, []]
        if g["seq"] and not cover(p[3], g["seq"]):
            return False
        p[0] += g["dir"] * g["amount"]
        p[1 if g["dir"] > 0 else 2] += g["amount"]
        return True

    def _wake(self, d: int) -> Day:
        self._lru.pop(d, None)
        try:
            return Day.load(self.dir / f"{iso(d)}.opt", live=True)
        except ERR:
            return Day(d)

    def feed(self, raw: list, a: int, b: int) -> list:
        """Échanges de la période [a, b], lue en entier. Renvoie les gros ordres terminés."""
        with self.lock:
            big, seen = [], set()
            for g in sorted((x for x in map(ol.leg, raw) if x), key=lambda g: g["t"]):
                d = g["t"] // DAY
                x = self.days.get(d)
                if x is None or x.idle:                                   # au repos : horloge du PC remise à l'heure
                    self.days[d] = self._wake(d) if x else Day(d)
                    seen.add(d)
                if self.days[d].add(g):
                    self._count(g)
            for d in {a // DAY, b // DAY} | seen:
                if d in self.days:
                    big += self.days[d].close(b - LATE, self.basis)
                    self.long[d] = self.days[d].hours()
            span(self.read, a, b)
            self._wait += [(o, self._oi) for o in big if self._oi]
            self.stamp += 1
            return big

    def put_day(self, d: int, raw: list) -> Day:
        """Journée passée, lue en entier dans l'archive, réunie avec ce qu'on en avait déjà."""
        L = [x for x in map(ol.leg, raw) if x and x["t"] // DAY == d]
        with self.lock:
            old = self.days.get(d)
            if old is None or old.idle:
                old = self._wake(d)
            L += list(old.trades())
        L = sorted({re.sub(r"\D", "", g["id"]): g for g in reversed(L)}.values(), key=lambda g: (g["t"], g["seq"]))       # chacun une fois, celui de l'archive d'abord
        x = Day(d)
        basis = ol.Basis.of_legs(L)
        for g in L:
            x.add(g)
        x.close(1 << 62, basis)
        x.full = True
        with self.lock:
            for g in L:
                if (qw.parse_name(g["name"]) or {"expiry": 0})["expiry"] > self.now_ms():
                    self._count(g)
            self.long[d] = x.hours()
            oc = {o["id"]: o["oc"] for o in old.orders if o.get("oc") is not None}                   # ce qui a été observé en direct (ouvre ou ferme) reste
            for o in x.orders:
                if o["id"] in oc:
                    o["oc"] = oc[o["id"]]
            today = self.now_ms() // DAY
            if d >= today - RAW_DAYS:
                x.save(self.dir)
            if d < today - 1:
                x.rest()
            if d >= today - KEEP_DAYS:
                self.days[d] = x
            self._lru.pop(d, None)
            span(self.read, d * DAY, (d + 1) * DAY - 1)
            self.stamp += 1
        return x

    def put_past(self, name: str, raw: list, lo: int, hi: int = 0) -> int:
        """Échanges anciens d'UNE option : ils ne servent qu'à sa position (les flux de ces jours-là ne sont pas connus en entier). `lo` à `hi` :
        numéros demandés (0 : jusqu'au dernier) ; ceux que l'archive ne donne pas n'existent pas, ils ne seront pas redemandés."""
        with self.lock:
            n = sum(1 for g in map(ol.leg, raw) if g and g["name"] == name and self._count(g))
            p = self.pos.setdefault(name, [0.0, 0.0, 0.0, []])
            top = hi or max([lo - 1] + [int(x.get("trade_seq") or 0) for x in raw])        # aucun échange : [1, 0], et le n° 1 comptera le jour où il arrive
            span(p[3], lo, top)
            self.stamp += 1
            return n

    def _weights(self) -> dict:
        """{option: poids} : intérêt ouvert × proximité du prix (la forme du gamma) ; ce sont ces options-là qui font bouger les vendeurs."""
        now, out = self.now_ms(), {}
        for r in self.rows:
            if r["oi"] > 0 and r["expiry"] > now:
                s = max(0.01, r["iv"] * math.sqrt(max(1e-5, ol.YEARS(r["expiry"], now))))
                out[r["name"]] = r["oi"] * math.exp(-0.5 * (math.log(r["strike"] / r["f"]) / s) ** 2) / s
        return out

    def known(self) -> float:
        """Part du gamma du marché portée par des options dont TOUS les échanges ont été lus."""
        with self.lock:
            w = self._weights()
            tot = sum(w.values())
            return sum(v for n, v in w.items() if self.net(n) is not None) / tot if tot else 0.0

    def missing_seq(self) -> list:
        """Options vivantes dont il manque des échanges : [(option, du numéro, au numéro ; 0 = jusqu'au dernier)], la plus utile d'abord."""
        with self.lock:
            w, out = self._weights(), []
            for n, x in w.items():
                iv = self.pos[n][3] if n in self.pos else []
                gaps = ([[1, iv[0][0] - 1]] if iv[0][0] > 1 else []) + [[a[1] + 1, b[0] - 1] for a, b in zip(iv, iv[1:])] if iv else [[1, 0]]
                out += [(x, n, a, b) for a, b in gaps]
            return [(n, a, b) for _, n, a, b in sorted(out, reverse=True)]

    def missing_days(self, depth: int) -> list:
        """Journées passées à lire dans l'archive, de la plus récente à la plus ancienne ; hier seulement deux heures après minuit (UTC), le temps que
        l'archive soit complète."""
        with self.lock:
            now = self.now_ms()
            today = now // DAY
            first = today - 1 if now - today * DAY >= 2 * HOUR else today - 2
            return [d for d in range(first, today - depth - 1, -1) if not any(a <= d * DAY and b >= (d + 1) * DAY - 1 for a, b in self.read)]

    # ---------- carnet ----------
    def on_chain(self, raw: list, t: int) -> None:
        rows = ol.chain(raw, t)
        if not rows:
            raise ValueError("aucune option exploitable dans le résumé du carnet")
        s = ol.Surface(rows, t)
        with self.lock:
            oi = {r["name"]: r["oi"] for r in rows}
            self.rows, self.chain_t, self.surf = rows, t, s
            self.basis = s.basis
            left = []
            for o, before in self._wait:                                  # l'intérêt ouvert d'avant et d'après l'ordre : ouvre-t-il une position ?
                if t <= o["t"] + 1000:
                    left.append((o, before))
                    continue
                q = sum(g["amount"] for g in o["legs"])
                d = sum(max(-g["amount"], min(g["amount"], oi[g["name"]] - before[g["name"]])) for g in o["legs"] if g["name"] in oi and g["name"] in before)
                known = all(g["name"] in oi and g["name"] in before for g in o["legs"])
                o["oc"] = (1 if d >= 0.6 * q else -1 if d <= -0.6 * q else 0) if known and q else None
            self._wait, self._oi = left, oi
            self.stamp += 1

    def net(self, name: str):
        """Position nette des preneurs (BTC, + acheteurs) si TOUS les échanges de l'option sont lus ; sinon None."""
        p = self.pos.get(name)
        return p[0] if p and len(p[3]) == 1 and p[3][0][0] == 1 else None

    def walk(self, a: int, b: int):
        """Gros ordres de la période, une journée à la fois et du plus récent au plus ancien : un mois entier n'est jamais en mémoire d'un coup. Les
        journées finies sont relues sur le disque (8 gardées)."""
        for d in range(b // DAY, a // DAY - 1, -1):
            with self.lock:
                x = self.days.get(d)
                if x is None:
                    continue
                L = x.orders
                if x.idle:
                    L = self._lru.pop(d, None)
                    if L is None:
                        try:
                            L = Day.load_orders(self.dir / f"{iso(d)}.opt")
                        except ERR:                                       # fichier occupé (antivirus) ou abîmé : essayé de nouveau la prochaine fois
                            continue
                    self._lru[d] = L
                    while len(self._lru) > 8:
                        self._lru.pop(next(iter(self._lru)))
                L = [o for o in L if a <= o["t"] <= b]
            yield from sorted(L, key=lambda o: -o["t"])

    def orders(self, a: int, b: int) -> list:
        return list(self.walk(a, b))

    # ---------- sommes ----------
    def total(self, a: int, b: int) -> list:
        """Somme des cases de [a, b) ; la dernière valeur (indice) est la dernière connue."""
        out = [0.0] * NF
        with self.lock:
            for d in range(a // DAY, (b - 1) // DAY + 1):
                x = self.days.get(d)
                if x is None:
                    continue
                i, j = max(0, (a - d * DAY) // STEP), min(NB, -(-(b - d * DAY) // STEP))
                F = x.flow
                for r in range(i * NF, j * NF, NF):
                    if F[r + NTR]:
                        for k in range(NF - 1):
                            out[k] += F[r + k]
                        out[PX] = F[r + PX]
        return out

    def bars(self, times: list, end: int) -> list:
        """Flux net (delta, dollars) de chaque bougie dont on donne l'heure d'ouverture : [net, haussier, baissier] ou None s'il n'y a rien sur la
        période. À la minute sur 35 jours, une heure au-delà (rien, alors, pour des bougies plus courtes)."""
        out = [None] * len(times)
        width = times[1] - times[0] if len(times) > 1 else HOUR
        with self.lock:
            if not times:
                return out
            for d in range(times[0] // DAY, end // DAY + 1):
                x = self.days.get(d)
                if x is not None and width < STEP:                        # bougies d'une ou trois minutes : ordre par ordre
                    for m, v in x.nets():
                        t = d * DAY + m * MIN
                        if times[0] <= t < end:
                            i = bisect.bisect_right(times, t) - 1
                            c = out[i]
                            if c is None:
                                c = out[i] = [0.0, 0.0, 0.0]
                            c[0] += v
                            c[1 if v > 0 else 2] += v
                    continue
                if x is None and width < HOUR:
                    continue
                F, n, step = (x.flow, NB, STEP) if x is not None else (self.long.get(d), 24, HOUR)
                if F is None:
                    continue
                for b in range(n):
                    r = b * NF
                    if not F[r + NTR]:
                        continue
                    t = d * DAY + b * step
                    i = bisect.bisect_right(times, t) - 1
                    if i < 0 or t >= end:
                        continue
                    c = out[i]
                    if c is None:
                        c = out[i] = [0.0, 0.0, 0.0]
                    c[0] += F[r + UP] + F[r + DN]
                    c[1] += F[r + UP]
                    c[2] += F[r + DN]
        return out

    def by_name(self, a: int, b: int) -> dict:
        """{option: [acheté, vendu, prime nette, delta net, prime échangée]} sur [a, b)."""
        out: dict = {}
        with self.lock:
            for d in range(a // DAY, (b - 1) // DAY + 1):
                x = self.days.get(d)
                if x is None:
                    continue
                i, j = (a - d * DAY) // MIN, -(-(b - d * DAY) // MIN)
                K, I, Q, P, D, _ = x.legs
                whole = i <= 0 and j >= DAY // MIN
                for k in range(len(K)):
                    if whole or i <= K[k] < j:
                        e = out.get(x.names[I[k]])
                        if e is None:
                            e = out[x.names[I[k]]] = [0.0, 0.0, 0.0, 0.0, 0.0]
                        q = Q[k]
                        e[0 if q > 0 else 1] += abs(q)
                        e[2] += P[k]
                        e[3] += D[k]
                        e[4] += abs(P[k])
        return out

    def coverage(self, a: int, b: int) -> float:
        """Part de [a, b] lue en entier."""
        with self.lock:
            got = sum(max(0, min(b, y) - max(a, x)) for x, y in self.read)
        return min(1.0, got / max(1, b - a))
