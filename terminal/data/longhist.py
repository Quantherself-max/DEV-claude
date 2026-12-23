"""Historique long (V70) : toute la vie du bitcoin (depuis juillet 2010) dans un petit fichier livré avec le terminal, sans téléchargement.

Jusqu'à la V69, le terminal ne connaissait que les contrats perpétuels de Binance (septembre 2019), avec des bougies d'une heure toutes gardées
en mémoire. Ici, un fichier compact par paire (data/packs/<PAIRE>.pack) contient :
  - « days » : une bougie par jour, son volume et le volume moyen de l'année qui l'entoure (pour l'activité relative) ;
  - « h1:<année> » : les bougies d'une heure d'avant les perpétuels de Binance (Mt. Gox, puis Bitstamp) ;
  - « vap:<année> » : le volume échangé à chaque prix, jour par jour, au pas de 0,03 % (engine/vap.py) ;
  - « exact:<année> » : pour les derniers mois, les achats et les ventes à chaque pas de prix, tirés de chaque transaction (engine/vap.Exact).
Chaque morceau est compressé et contrôlé à part (CRC) : un profil d'un an ne lit que son année, et presque rien ne reste en mémoire.

Sources, choisies pour être chacune LA bourse de référence de son époque (vérifications dans tools/build_history_pack.py) :
Mt. Gox jusqu'au 30 avril 2013, Bitstamp jusqu'au 31 décembre 2019, perpétuel Binance ensuite. Licences : data/packs/SOURCES.md.

Le fichier livré ne change pas : chaque jour fini est ajouté à côté (data_local/longhist/<PAIRE>.jsonl) à partir des 1 440 bougies d'une minute
de la journée, déjà en mémoire quand le terminal tourne, sinon une seule petite requête à Binance par jour manquant.

Jours EXACTS : quand le terminal possède chaque transaction d'une journée (data/trades.py), son volume à chaque prix est refait avec elles
(offer) et remplace celui des bougies d'une minute. Il donne les mêmes profils que les transactions elles-mêmes : c'est ce qui permet de ne
garder en mémoire que celles des deux dernières semaines."""
from __future__ import annotations
import base64
import json
import math
import os
import struct
import sys
import threading
import time
import zlib
from array import array
from bisect import bisect_left
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from engine import vap
from engine.atr import Candle

DAY = 86_400_000
HOUR = 3_600_000
M1 = 60_000
MAGIC = b"LTHIST1\n"
PACKS = Path(__file__).resolve().parent / "packs"
HALF = 182                       # demi-fenêtre (jours) du volume moyen qui entoure chaque jour
KEEP_YEARS = 3                   # années d'histogrammes gardées décompressées
KEEP_EXACT = 130                 # derniers jours gardés au pas de prix près en mémoire (mois en cours et précédent, 30 séances) ; les autres sur la grille
SOURCES = {0: "Mt. Gox", 1: "Bitstamp", 2: "Binance perpétuel"}
PERP = 2
RETRY = 900.0                    # nouvel essai après une erreur (secondes)
FILL_PAUSE = 0.6                 # pause entre deux jours manquants demandés à Binance
SETTLE = 10_000                  # une journée n'est rangée que 10 secondes après sa fin (dernière minute définitive)


def day_no(ms: int) -> int:
    return int(ms // DAY)


def iso(d: int) -> str:
    return datetime.fromtimestamp(d * 86400, timezone.utc).strftime("%Y-%m-%d")


def year_of(d: int) -> int:
    return datetime.fromtimestamp(d * 86400, timezone.utc).year


# ---------- écriture et lecture du fichier ----------
def planes(a: array) -> bytes:
    """Octets d'un tableau rangés par poids (tous les octets faibles, puis les suivants…) : se compresse bien mieux."""
    if sys.byteorder == "big":
        a = array(a.typecode, a)
        a.byteswap()
    raw, k = a.tobytes(), a.itemsize
    return b"".join(raw[i::k] for i in range(k))


def unplanes(code: str, b: bytes) -> array:
    a = array(code)
    k = a.itemsize
    n = len(b) // k
    raw = bytearray(len(b))
    for i in range(k):
        raw[i::k] = b[i * n:(i + 1) * n]
    a.frombytes(bytes(raw))
    if sys.byteorder == "big":
        a.byteswap()
    return a


def pack_columns(cols) -> bytes:
    """cols : [(code, tableau)] ; en-tête : nombre de colonnes, puis (code, nombre d'octets) de chacune. Codes de taille fixe seulement
    (B = 1 octet, H = 2, i et I = 4, f = 4, d = 8), les mêmes sur tous les ordinateurs."""
    parts = [planes(a if isinstance(a, array) else array(code, a)) for code, a in cols]
    head = struct.pack(">B", len(cols)) + b"".join(struct.pack(">cI", code.encode(), len(p)) for (code, _), p in zip(cols, parts))
    return zlib.compress(head + b"".join(parts), 9)


def unpack_columns(blob: bytes) -> list:
    raw = zlib.decompress(blob)
    n, pos, out = raw[0], 1, []
    heads = []
    for _ in range(n):
        code, size = struct.unpack_from(">cI", raw, pos)
        heads.append((code.decode(), size))
        pos += 5
    for code, size in heads:
        out.append(unplanes(code, raw[pos:pos + size]))
        pos += size
    return out


def write_pack(path, head: dict, sections: dict) -> int:
    """Écrit le fichier : sections = {nom: octets déjà compressés}. Renvoie sa taille."""
    index, off = {}, 0
    for name, blob in sections.items():
        index[name] = [off, len(blob), zlib.crc32(blob)]
        off += len(blob)
    h = json.dumps({**head, "sections": index}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    data = MAGIC + struct.pack(">I", len(h)) + h + b"".join(sections.values())
    tmp = Path(str(path) + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return len(data)


class Pack:
    """Lecture d'un fichier : l'en-tête d'abord, chaque section seulement quand on en a besoin."""

    def __init__(self, path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            if f.read(len(MAGIC)) != MAGIC:
                raise ValueError(f"{self.path.name} : ce n'est pas un historique du terminal")
            n = struct.unpack(">I", f.read(4))[0]
            self.head = json.loads(f.read(n).decode("utf-8"))
            self.base = f.tell()
        self.size = self.path.stat().st_size

    def raw(self, name: str) -> bytes:
        off, n, crc = self.head["sections"][name]
        with open(self.path, "rb") as f:
            f.seek(self.base + off)
            b = f.read(n)
        if len(b) != n or zlib.crc32(b) != crc:
            raise ValueError(f"{self.path.name} : section {name} abîmée")
        return b

    def columns(self, name: str) -> list:
        return unpack_columns(self.raw(name))

    def names(self, prefix: str) -> list:
        return [k for k in self.head["sections"] if k.startswith(prefix)]

    def check(self) -> list:
        """Sections abîmées (liste vide : tout va bien)."""
        bad = []
        for k in self.head["sections"]:
            try:
                self.raw(k)
            except (OSError, ValueError):
                bad.append(k)
        return bad


# ---------- bougies d'une heure : prix en multiples du pas de cotation, écarts d'une bougie à la suivante ----------
def vol16(v: float) -> int:
    """Volume sur deux octets, à 0,02 % près (échelle logarithmique, de 0,0001 à 2 millions de pièces par heure)."""
    return max(0, min(65535, int(round((math.log2(max(v, 1e-4)) + 13.3) * 1900))))


def vol_of16(x: int) -> float:
    return 2.0 ** (x / 1900 - 13.3)


def encode_hours(rows, dec: int) -> bytes:
    """rows : (heure ms, o, h, l, c, volume, volume en dollars) d'une même année."""
    t0 = int(datetime(datetime.fromtimestamp(rows[0][0] / 1000, timezone.utc).year, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    k = 10 ** dec
    H, O, U, L, C, V, W = array("H"), array("i"), array("i"), array("i"), array("i"), array("H"), array("B")
    prev = 0
    for t, o, h, l, c, v, q in rows:
        o_, h_, l_, c_ = (int(round(x * k)) for x in (o, h, l, c))
        H.append((t - t0) // HOUR)
        O.append(o_ - prev)
        U.append(h_ - max(o_, c_))
        L.append(min(o_, c_) - l_)
        C.append(c_ - o_)
        V.append(vol16(v))
        W.append(0 if h <= l or v <= 0 else max(0, min(255, int(round((q / v - l) / (h - l) * 255)))))
        prev = c_
    return pack_columns([("H", H), ("i", O), ("i", U), ("i", L), ("i", C), ("H", V), ("B", W)])


def decode_hours(cols, year: int, dec: int) -> list:
    t0 = int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    k, out, prev = 10 ** dec, [], 0
    for h_, o_, u, d, c_, v, w in zip(*cols):
        v = vol_of16(v)
        o = prev + o_
        c = o + c_
        hi, lo = max(o, c) + u, min(o, c) - d
        prev = c
        H, L = hi / k, lo / k
        out.append(Candle(t0 + h_ * HOUR, o / k, H, L, c / k, v, 0.0, v * (L + (H - L) * w / 255), 0.0))
    return out


# ---------- table des jours ----------
class Days:
    """Une ligne par jour : numéro, bourse, o h l c, volume, volume en dollars, volumes acheteurs, volume moyen de l'année qui l'entoure."""
    COLS = ("d", "src", "o", "h", "l", "c", "v", "q", "tb", "bq", "ref")
    CODES = ("H", "B", "d", "d", "d", "d", "f", "f", "f", "f", "f")

    def __init__(self, cols=None):
        for i, (k, code) in enumerate(zip(self.COLS, self.CODES)):
            setattr(self, k, cols[i] if cols else array(code))

    def __len__(self):
        return len(self.d)

    def blob(self) -> bytes:
        return pack_columns([(code, getattr(self, k)) for k, code in zip(self.COLS, self.CODES)])

    def append(self, d, src, o, h, l, c, v, q=0.0, tb=0.0, bq=0.0, ref=0.0):
        for k, x in zip(self.COLS[1:], (src, o, h, l, c, v, q, tb, bq, ref)):
            getattr(self, k).append(x)
        self.d.append(d)                             # en dernier : un autre fil qui lit au même instant voit le jour entier, ou pas encore

    def at(self, d: int) -> int:
        """Indice du premier jour >= d."""
        return bisect_left(self.d, d)

    def candle(self, i: int) -> Candle:
        return Candle(self.d[i] * DAY, self.o[i], self.h[i], self.l[i], self.c[i], self.v[i], self.tb[i], self.q[i], self.bq[i])


def references(d, v) -> list:
    """Volume quotidien moyen de l'année centrée sur chaque jour (fenêtre tronquée aux deux bouts : les jours les plus récents sont comparés
    aux six mois qui les précèdent). d : numéros de jour croissants, v : volumes, d'UNE même bourse."""
    acc = [0.0]
    for x in v:
        acc.append(acc[-1] + x)
    out = []
    for x in d:
        a, b = bisect_left(d, x - HALF), bisect_left(d, x + HALF + 1)
        out.append((acc[b] - acc[a]) / max(1, b - a))
    return out


def encode_vap(days) -> bytes:
    """Histogrammes d'une année (engine/vap.Day)."""
    D, L, N, S = array("H"), array("I"), array("H"), array("B")
    q, b = bytearray(), bytearray()
    for x in days:
        D.append(x.d)
        L.append(x.lo)
        N.append(len(x.q))
        S.append((1 if x.b is not None else 0) + (2 if x.x else 0))  # 1 : part des acheteurs connue ; 2 : fait avec chaque transaction
        q += x.q
        if x.b is not None:
            b += x.b
    return pack_columns([("H", D), ("I", L), ("H", N), ("B", S), ("B", array("B", bytes(q))), ("B", array("B", bytes(b)))])


def decode_vap(cols, vol_of) -> list:
    D, L, N, S, q, b = cols
    q, b, out, i, j = q.tobytes(), b.tobytes(), [], 0, 0
    for d, lo, n, s in zip(D, L, N, S):
        side = None
        if s & 1:
            side = b[j:j + n]
            j += n
        out.append(vap.Day(d, lo, q[i:i + n], side, vol_of(d), bool(s & 2)))
        i += n
    return out


def encode_exact(days) -> bytes:
    """Journées connues à la transaction près (engine/vap.Exact)."""
    D, P, T, I, N, B, S = array("H"), array("d"), array("d"), array("I"), array("H"), array("H"), array("H")
    for x in days:
        D.append(x.d)
        P.append(x.step)
        T.append(x.tick)
        I.append(x.i0)
        N.append(len(x.buy))
        B.extend(x.buy)
        S.extend(x.sell)
    return pack_columns([("H", D), ("d", P), ("d", T), ("I", I), ("H", N), ("H", B), ("H", S)])


def decode_exact(cols, vol_of) -> list:
    D, P, T, I, N, B, S = cols
    out, i = [], 0
    for d, p, t, i0, n in zip(D, P, T, I, N):
        out.append(vap.Exact(d, p, t, i0, B[i:i + n], S[i:i + n], vol_of(d)))
        i += n
    return out


def day_from_minutes(d: int, rows):
    """(bougie du jour, histogramme) à partir des bougies d'une minute du jour ; None s'il n'y a aucun volume."""
    rows = [k for k in rows if k.v > 0]
    if not rows:
        return None
    day = vap.pack_day(d, vap.spread([(k.o, k.h, k.l, k.c, k.v, k.tb) for k in rows]))
    if day is None:
        return None
    c = Candle(d * DAY, rows[0].o, max(k.h for k in rows), min(k.l for k in rows), rows[-1].c, sum(k.v for k in rows), sum(k.tb for k in rows),
               sum(k.q for k in rows), sum(k.bq for k in rows))
    return c, day


class LongHistory:
    """Historique long d'une paire : fichier livré + jours ajoutés sur cet ordinateur. Peut n'avoir ni l'un ni l'autre (autre paire, mode
    simulé) : alors `ready` est faux et le terminal garde ses calculs d'avant."""

    def __init__(self, symbol: str, folder=None, packs=PACKS, first_ms: int = 0):
        self.symbol = symbol.upper()
        self.pack = None
        self.error = None
        self.days = Days()
        self.local: dict[int, vap.Day] = {}          # jours ajoutés ici
        self.path = Path(folder) / f"{self.symbol}.jsonl" if folder else None
        self.first_ms = first_ms
        self.lock = threading.RLock()
        self._years: OrderedDict = OrderedDict()     # année -> histogrammes (les dernières consultées)
        self._hours: OrderedDict = OrderedDict()
        self._sums: dict = {}
        self._ref: dict[int, float] = {}
        self._due = 0.0
        self.stamp = 0                               # change à chaque jour ajouté : clé des caches
        self.skipped: set[int] = set()               # jours sans aucune donnée (bourse fermée), notés pour ne pas les redemander
        self.fine: dict[int, vap.Exact] = {}         # jours ajoutés ici et connus à la transaction près
        self._packed = None                          # ceux du fichier livré : {jour : Exact}, lus à la première demande
        self.waiting: dict[int, vap.Exact] = {}      # jours exacts reçus avant d'être rangés (leur bougie du jour n'est pas encore là)
        self.odd: dict[int, float] = {}              # jours dont les transactions et la bougie du jour ne donnent pas le même volume (écart en %)
        self.filling = 0                             # jours encore à compléter
        self._cut = False                            # la dernière ligne du fichier local a été coupée par une coupure de courant
        self._read_pack(Path(packs) / f"{self.symbol}.pack" if packs else None)
        self._read_local()

    # ---------- lecture ----------
    def _read_pack(self, path) -> None:
        if path is None or not path.exists():
            return
        try:
            self.pack = Pack(path)
            self.days = Days(self.pack.columns("days"))
        except (OSError, ValueError, KeyError, struct.error, zlib.error) as e:
            self.pack, self.days, self.error = None, Days(), f"historique livré illisible : {e}"

    def _read_local(self) -> None:
        if self.path is None or not self.path.exists():
            return
        last = self.last_day()
        try:
            text = self.path.read_text(encoding="utf-8")
            self._cut = bool(text) and not text.endswith("\n")
            for ln in text.splitlines():
                try:
                    x = json.loads(ln)
                    d = int(x["d"])
                    if self.last_day() is not None and d <= self.last_day() and not (x.get("x") and d in self.local):
                        continue                                     # déjà dans le fichier livré (mise à jour), ou ligne en double
                    if x.get("skip"):
                        if d == self.next_day():
                            self.skipped.add(d)
                        continue
                    q = base64.b64decode(x["p"])
                    b = base64.b64decode(x["b"]) if x.get("b") else None
                    o, h, l, c, v, dq, tb, bq = (float(y) for y in x["k"])
                    if not q or (b is not None and len(b) != len(q)) or not 0 < l <= h or v <= 0:
                        continue
                except (ValueError, KeyError, TypeError):
                    continue                                         # ligne coupée par une coupure de courant : le jour sera refait
                try:
                    ex = self._exact_of(d, x["e"], v) if x.get("e") else None
                except (ValueError, KeyError, TypeError, zlib.error):
                    ex = None
                if d in self.local:                                  # le même jour, refait avec toutes ses transactions
                    self.local[d] = vap.Day(d, int(x["lo"]), q, b, v, True)
                elif d != self.next_day():
                    continue                                         # il en manque un avant : redemandé, puis écrit plus bas dans le fichier
                else:
                    self.days.append(d, PERP, o, h, l, c, v, dq, tb, bq)
                    self.local[d] = vap.Day(d, int(x["lo"]), q, b, v, bool(x.get("x")))
                if ex is not None:
                    self.fine[d] = ex
        except OSError as e:
            self.error = f"historique local : {e}"
        self._trim()
        if self.last_day() != last:
            self.stamp += 1

    def _trim(self) -> None:
        """Les jours exacts les plus anciens ne servent plus qu'aux longues sommes : leur histogramme compact suffit."""
        old = (self.last_day() or 0) - KEEP_EXACT
        for d in [d for d in self.fine if d < old]:
            del self.fine[d]

    @staticmethod
    def _exact_of(d: int, e: dict, v: float):
        """Jour exact d'une ligne du fichier local."""
        n, raw = int(e["n"]), zlib.decompress(base64.b64decode(e["z"]))
        if len(raw) != 4 * n or n <= 0:
            return None
        return vap.Exact(d, float(e["s"]), float(e["t"]), int(e["i"]), unplanes("H", raw[:2 * n]), unplanes("H", raw[2 * n:]), v)

    @property
    def ready(self) -> bool:
        return len(self.days) > 0

    def first_day(self):
        return self.days.d[0] if len(self.days) else None

    def last_day(self):
        return self.days.d[-1] if len(self.days) else None

    def next_day(self):
        """Premier jour qui manque après le dernier connu."""
        d = self.last_day()
        if d is None:
            return None
        d += 1
        while d in self.skipped:
            d += 1
        return d

    def source_at(self, ms: int):
        """Nom de la bourse d'où vient ce jour."""
        i = self.days.at(day_no(ms))
        return SOURCES.get(self.days.src[i]) if i < len(self.days) else None

    def spans(self) -> list:
        """[(début en ms, bourse)] : qui a donné les bougies de chaque époque, de la plus ancienne à la plus récente."""
        return [(self.days.d[i] * DAY, SOURCES[s]) for s, i, _ in self._spans()]

    def perp_start(self) -> int:
        """Premier jour (ms) lu sur le perpétuel de Binance."""
        i = next((i for i, s in enumerate(self.days.src) if s == PERP), None)
        return self.days.d[i] * DAY if i is not None else 0

    # ---------- bougies ----------
    def candles(self, a_ms: int, b_ms: int) -> list:
        """Bougies d'un jour dont l'ouverture est dans [a, b)."""
        i, j = self.days.at(-(-a_ms // DAY)), self.days.at(-(-b_ms // DAY))
        return [self.days.candle(k) for k in range(i, j)]

    def hours(self, a_ms: int, b_ms: int) -> list:
        """Bougies d'une heure d'avant les perpétuels dont l'ouverture est dans [a, b)."""
        if self.pack is None or b_ms <= a_ms:
            return []
        out = []
        for y in range(year_of(max(0, day_no(a_ms))), year_of(max(0, day_no(b_ms - 1))) + 1):
            name = f"h1:{y}"
            if name not in self.pack.head["sections"]:
                continue
            with self.lock:
                rows = self._hours.get(y)
                if rows is None:
                    rows = decode_hours(self.pack.columns(name), y, self.pack.head["dec"][str(y)])
                    self._hours[y] = rows
                    while len(self._hours) > 2:
                        self._hours.popitem(last=False)
            out += [k for k in rows if a_ms <= k.t < b_ms]
        return out

    def hours_end(self) -> int:
        """Fin (ms) des bougies d'une heure livrées ; 0 s'il n'y en a pas."""
        ys = [int(k[3:]) for k in self.pack.names("h1:")] if self.pack else []
        return int(datetime(max(ys) + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000) if ys else 0

    # ---------- volume à chaque prix ----------
    def _year(self, y: int) -> list:
        with self.lock:
            rows = self._years.get(y)
            if rows is None:
                rows = []
                if self.pack is not None and f"vap:{y}" in self.pack.head["sections"]:
                    D = self.days
                    rows = decode_vap(self.pack.columns(f"vap:{y}"), lambda d: D.v[D.at(d)])
                self._years[y] = rows
                while len(self._years) > KEEP_YEARS:
                    self._years.popitem(last=False)
            else:
                self._years.move_to_end(y)
            return rows

    def vaps(self, a: int, b: int):
        """Histogrammes des jours a à b (numéros de jour, b exclu), dans l'ordre."""
        if not len(self.days) or b <= a:
            return
        a, b = max(a, self.days.d[0]), min(b, self.days.d[-1] + 1)
        if b <= a:
            return
        for y in range(year_of(a), year_of(b - 1) + 1):
            for x in self._year(y):
                if a <= x.d < b:
                    yield x
        for d in range(a, b):
            x = self.local.get(d)
            if x is not None:
                yield x

    def exacts(self, a: int, b: int) -> dict:
        """{jour : engine/vap.Exact} des jours a à b (b exclu) connus à la transaction près."""
        with self.lock:
            if self._packed is None:
                D, self._packed = self.days, {}
                for name in self.pack.names("exact:") if self.pack is not None else []:
                    try:
                        self._packed.update((x.d, x) for x in decode_exact(self.pack.columns(name), lambda d: D.v[D.at(d)]))
                    except (OSError, ValueError, struct.error, zlib.error) as e:
                        self.error = f"historique livré illisible : {e}"
            return {d: x for d in range(a, b) for x in (self.fine.get(d) or self._packed.get(d),) if x is not None}

    def grid(self):
        """(pas de prix, pas de cotation) du dernier jour connu à la transaction près ; None s'il n'y en a pas."""
        z = self.last_day()
        ex = self.exacts(z - KEEP_EXACT, z + 1) if z is not None else {}
        return (ex[max(ex)].step, ex[max(ex)].tick) if ex else None

    def day(self, d: int):
        """Histogramme du jour d, None s'il n'y est pas."""
        return next(iter(self.vaps(d, d + 1)), None)

    def sources(self, a: int, b: int) -> list:
        """Bourses qui couvrent les jours a à b (b exclu), dans l'ordre."""
        i, j = self.days.at(a), self.days.at(b)
        return sorted(set(self.days.src[i:j]))

    def ref(self, d: int) -> float:
        """Volume quotidien moyen de l'année qui entoure le jour d (même bourse)."""
        i = self.days.at(d)
        if i >= len(self.days) or self.days.d[i] != d:
            return 0.0
        if self.days.ref[i] > 0:
            return self.days.ref[i]
        with self.lock:
            if not self._ref:                                        # derniers six mois : fenêtre encore ouverte, recalculée à chaque nouveau jour
                D = self.days
                k = next((n for n in range(len(D)) if D.ref[n] <= 0), len(D))
                k0 = max(0, k - 2 * HALF - 2)
                idx = [n for n in range(k0, len(D)) if D.src[n] == D.src[-1]]
                self._ref = dict(zip((D.d[n] for n in idx), references([D.d[n] for n in idx], [D.v[n] for n in idx])))
            return self._ref.get(d, 0.0)

    def ref_now(self) -> float:
        """Volume quotidien moyen des six derniers mois : ce à quoi se compare la journée en cours."""
        return self.ref(self.days.d[-1]) if len(self.days) else 0.0

    def weight(self, mode: str):
        """Poids d'un jour : None (volume en pièces) ou l'activité relative (jours d'activité moyenne de son époque)."""
        if mode != "rel":
            return None

        def w(x):
            r = self.ref(x.d) or self.ref_now()                       # jour pas encore rangé (aujourd'hui) : comparé aux six derniers mois
            return x.v / r if r > 0 else 0.0
        return w

    def total(self, a: int, b: int, mode: str = "coin"):
        """Somme (engine/vap.Sum) des jours finis a à b (b exclu). Les longues sommes sont gardées tant qu'aucun jour ne s'ajoute."""
        key = (a, b, mode == "rel")
        with self.lock:
            hit = self._sums.get(key)
            if hit is not None and hit[0] == self.stamp:
                return hit[1].copy() if hit[1] is not None else None
        s, w = None, self.weight(mode)
        for x in self.vaps(a, b):
            if not x.s:
                continue
            if s is None:
                s = vap.Sum(x.lo, len(x.q))
            s.room(x.lo, x.lo + len(x.q) - 1)
            s.add(x, None if w is None else w(x))
        with self.lock:
            if len(self._sums) > 12:
                self._sums.clear()
            self._sums[key] = (self.stamp, s.freeze() if s is not None else None)
            return s.copy() if s is not None else None

    # ---------- jours ajoutés sur cet ordinateur ----------
    def missing(self, now_ms: int) -> list:
        """Jours finis qui manquent, du plus ancien au plus récent."""
        d, today = self.next_day(), day_no(now_ms)
        return [] if d is None else list(range(d, today))

    def _write(self, line: dict) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(("\n" if self._cut else "") + json.dumps(line, separators=(",", ":")) + "\n")      # jamais à la suite d'une ligne coupée
            self._cut = False
        except OSError as e:
            self.error = f"historique local : {e}"

    def grow(self, d: int, minutes, need: int = 1440) -> bool:
        """Ajoute le jour d (il doit suivre le dernier) à partir de ses bougies d'une minute. Un jour incomplet n'est pas ajouté (sauf si la
        bourse elle-même n'a pas ces minutes : `need` plus petit)."""
        rows = [k for k in minutes if d * DAY <= k.t < (d + 1) * DAY]
        if d != self.next_day() or len({k.t for k in rows}) < need:
            return False
        r = day_from_minutes(d, rows)
        if r is None:
            return False
        c, x = r
        ex = self._same(self.waiting.pop(d, None), c.v)
        x = ex.day() or x if ex is not None else x
        with self.lock:
            self.days.append(d, PERP, c.o, c.h, c.l, c.c, c.v, c.q, c.tb, c.bq)
            self.local[d] = x
            if ex is not None:
                self.fine[d] = ex
                self._trim()
            self._ref = {}
            self.stamp += 1
        self._save(d, x)
        return True

    def _save(self, d: int, x) -> None:
        D, i, e = self.days, self.days.at(d), self.fine.get(d)
        more = {} if e is None else {"x": 1, "e": {"s": e.step, "t": e.tick, "i": e.i0, "n": len(e.buy),
                                                   "z": base64.b64encode(zlib.compress(planes(e.buy) + planes(e.sell), 9)).decode()}}
        self._write({"d": d, "date": iso(d), "k": [D.o[i], D.h[i], D.l[i], D.c[i], x.v, D.q[i], D.tb[i], D.bq[i]], "lo": x.lo,
                     "p": base64.b64encode(x.q).decode(), "b": base64.b64encode(x.b).decode() if x.b else None, **more})

    def _same(self, x, v: float):
        """Jour exact x si ses transactions donnent bien le volume v de la bougie du jour (à 0,5 % près), sinon None (il en manque)."""
        if x is None or v <= 0:
            return None
        gap = (x.v / v - 1.0) * 100.0
        if abs(gap) > 0.5:
            self.odd[x.d] = round(gap, 2)
            return None
        x.v = v
        return x

    def wants(self, d: int) -> bool:
        """Vrai si le résumé exact du jour d serait utile : jour ajouté ici (ou pas encore rangé) et fait avec des bougies."""
        if not self.ready or d in self.odd or d in self.waiting or d in self.skipped:
            return False
        x = self.local.get(d)
        return not x.x if x is not None else d > self.last_day()

    def offer(self, d: int, fp) -> bool:
        """Refait le jour d avec toutes ses transactions (engine/footprint.Footprint), si l'empreinte a la journée entière. True si c'est fait."""
        if not self.wants(d):
            return False
        x = vap.exact_day(d, fp)
        if x is None:
            return False
        if d not in self.local:                                      # sa bougie du jour n'est pas encore là : servira dans grow()
            self.waiting[d] = x
            return True
        x = self._same(x, self.local[d].v)
        day = x.day() if x is not None else None
        if day is None:
            return False
        with self.lock:
            self.local[d], self.fine[d] = day, x
            self._trim()
            self.stamp += 1
        self._save(d, day)
        return True

    def step(self, now_ms: int, minutes, fetch) -> bool:
        """Un jour manquant : avec les bougies d'une minute en mémoire si elles couvrent la journée, sinon `fetch(début, fin)` (une requête).
        Appelé en tâche de fond. Renvoie True s'il en reste."""
        if time.time() < self._due:
            return False
        todo = self.missing(now_ms)
        self.filling = len(todo)
        if not todo:
            return False
        d = todo[0]
        if now_ms < (d + 1) * DAY + SETTLE:
            return True
        # la liste du terminal ne sert que si elle contient déjà une minute du lendemain : la dernière minute du jour est alors définitive
        rows = [k for k in minutes if d * DAY <= k.t < (d + 1) * DAY] if minutes and minutes[-1].t >= (d + 1) * DAY else []
        try:
            ok = self.grow(d, rows)
            if not ok:
                got = fetch(d * DAY, (d + 1) * DAY - M1)
                old = now_ms - (d + 1) * DAY > 2 * DAY               # deux jours plus tard, ce qui manque encore manquera toujours
                ok = self.grow(d, got, 60 if old else 1440)
                if not ok and old and not got:                       # aucune transaction ce jour-là (bourse fermée) : on passe au suivant
                    self.skipped.add(d)
                    self._write({"d": d, "date": iso(d), "skip": 1})
                elif not ok:
                    raise ValueError(f"{iso(d)} : journée incomplète ({len(got)} minutes sur 1440)")
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:140]}"
            self._due = time.time() + RETRY
            return False
        self.filling = len(todo) - 1
        return self.filling > 0

    def status(self) -> dict:
        n = len(self.days)
        return {"symbol": self.symbol, "ready": self.ready, "first": iso(self.days.d[0]) if n else None, "last": iso(self.days.d[-1]) if n else None,
                "days": n, "added": len(self.local), "exact": sum(x.x for x in self.local.values()), "odd": {iso(d): g for d, g in self.odd.items()},
                "missing": self.filling, "error": self.error, "sizeMb": round(self.pack.size / 1e6, 2) if self.pack else 0,
                "sources": [{"name": SOURCES[s], "from": iso(self.days.d[i]), "to": iso(self.days.d[j])} for s, i, j in self._spans()]}

    def _spans(self):
        out, i, S, n = [], 0, self.days.src, len(self.days)
        for j in range(1, n + 1):
            if j == n or S[j] != S[i]:
                out.append((S[i], i, j - 1))
                i = j
        return out


class LongKeeper:
    """Complète en tâche de fond l'historique long de chaque paire : un jour fini à la fois, sans rien demander à Binance quand la journée est
    déjà en mémoire, puis refait avec toutes ses transactions dès qu'elles y sont. market(symbole) -> Market ou None ; fetch(symbole, début,
    fin) -> bougies d'une minute."""

    def __init__(self, longs: dict, market, fetch, now_ms):
        self.longs, self.market, self.fetch, self.now_ms = longs, market, fetch, now_ms
        self.stop_ev = threading.Event()
        self.thread = None

    def turn(self) -> bool:
        """Un passage sur toutes les paires. Renvoie True s'il reste des jours à compléter."""
        more = False
        for sym, L in self.longs.items():
            m = self.market(sym)
            if not L.ready or m is None or not m.ready:
                continue
            self.exact(L, m)
            more = L.step(self.now_ms(), list(m.store.m1), lambda a, b, s=sym: self.fetch(s, a, b)) or more
        return more

    def exact(self, L, m) -> None:
        """Jours finis dont toutes les transactions sont là : leur résumé exact remplace celui des bougies."""
        fp = getattr(m, "fp", None)
        if fp is None or fp.first_covered() is None:
            return
        today = day_no(self.now_ms())
        for d in range(max(day_no(fp.first_covered()), today - 400), today):
            if L.wants(d) and L.offer(d, fp) and self.stop_ev.is_set():
                return

    def _loop(self):
        while not self.stop_ev.wait(5.0):
            try:
                while self.turn():
                    if self.stop_ev.wait(FILL_PAUSE):
                        return
            except Exception as e:                                   # une erreur ici ne doit jamais arrêter le terminal
                for L in self.longs.values():
                    L.error = f"{type(e).__name__}: {str(e)[:140]}"
            if self.stop_ev.wait(25.0):
                return

    def start(self):
        if self.thread is None and self.longs:
            self.thread = threading.Thread(target=self._loop, name="historique-long", daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_ev.set()
