"""Relevés récents livrés avec le terminal (V70) : data/packs/recent.pack, pour qu'une nouvelle installation n'ait presque rien à télécharger.

Jusqu'à la V69, une installation neuve téléchargeait 5 Go d'archives de Binance, dont l'essentiel pour en tirer quelques nombres par heure :
  - « size:<marché>:<PAIRE> » : le volume acheté et vendu par taille d'ordre, heure par heure, sur 90 jours (engine/sizeflow.py, 240 nombres par
    jour en dollars) ; 3,9 Go d'archives à lire pour un tiers de mégaoctet utile ;
  - « oi5:<PAIRE> » : l'intérêt ouvert toutes les 5 minutes sur 180 jours, et « oi1h:<PAIRE> » : une valeur par heure depuis décembre 2021
    (data/oiarchive.py) ; 4 200 petites archives.
Ces nombres, calculés par le terminal lui-même à partir des archives officielles (tools/build_recent_pack.py), sont maintenant dans le fichier,
exacts (aucun arrondi). Ce qui vient après la date du fichier est téléchargé comme avant ; ce qui est déjà sur ton disque passe devant."""
from __future__ import annotations
import struct
import zlib
from array import array

from .longhist import PACKS, Pack, pack_columns, write_pack

DAY = 86_400_000
PATH = PACKS / "recent.pack"
HOLE = -1                       # relevé absent
SLOTS = 240                     # valeurs par jour du flux par taille (24 heures x 10)


def pack_sizes(days: dict) -> bytes:
    """{jour (ms) : 240 valeurs en dollars}."""
    ds = sorted(days)
    return pack_columns([("H", array("H", [d // DAY for d in ds])), ("I", array("I", [int(v) for d in ds for v in days[d]]))])


def scale_of(values) -> int:
    """Nombre de décimales qui garde chaque valeur exacte (0 à 6)."""
    for dec in range(7):
        k = 10 ** dec
        if all(round(v * k) / k == v for v in values):
            return dec
    raise ValueError("valeurs à plus de six décimales")


def pack_points(ts, vs, step: int, days) -> tuple:
    """Relevés à pas régulier : (octets, réglages de lecture). `days` : numéros des jours dont l'archive a été lue."""
    dec, k = scale_of(vs), 0
    k = 10 ** dec
    n = (ts[-1] - ts[0]) // step + 1
    full = array("q", [HOLE]) * n
    for t, v in zip(ts, vs):
        i, r = divmod(t - ts[0], step)
        if r:
            raise ValueError(f"relevé hors du pas : {t}")
        full[i] = round(v * k)
    prev, out = 0, array("q")
    for x in full:                                                   # écart avec le relevé précédent ; un trou est noté à part
        if x == HOLE:
            out.append(-(1 << 62))
        else:
            out.append(x - prev)
            prev = x
    return pack_columns([("H", array("H", sorted(days))), ("q", out)]), {"t0": ts[0], "step": step, "dec": dec}


def unpack_points(cols, meta: dict):
    """(data/oiarchive.Points, ensemble des jours couverts en ms)."""
    from .oiarchive import Points
    days, diff = cols
    k, prev, vals = 10 ** meta["dec"], 0, array("d")
    hole, n = float("nan"), 0
    for x in diff:
        if x == -(1 << 62):
            vals.append(hole)
        else:
            prev += x
            vals.append(prev / k)
            n += 1
    p = Points(meta["step"])
    p.t0, p.a, p.n = meta["t0"], vals, n
    return p, {d * DAY for d in days}


class Recent:
    """Lecture : chaque partie seulement quand on la demande ; tout est vide si le fichier manque ou est abîmé (le terminal télécharge alors)."""

    def __init__(self, path=PATH):
        self.pack, self.error = None, None
        try:
            self.pack = Pack(path)
        except (OSError, ValueError, KeyError, struct.error) as e:
            self.error = f"relevés livrés illisibles : {e}"

    def _columns(self, name: str):
        if self.pack is None or name not in self.pack.head["sections"]:
            return None
        try:
            return self.pack.columns(name)
        except (OSError, ValueError, struct.error, zlib.error) as e:
            self.error = f"relevés livrés illisibles : {e}"
            return None

    def sizes(self, market: str, symbol: str) -> dict:
        """{jour (ms) : 240 valeurs}."""
        cols = self._columns(f"size:{market}:{symbol.upper()}")
        if cols is None or len(cols[1]) != len(cols[0]) * SLOTS:
            return {}
        return {d * DAY: cols[1][i * SLOTS:(i + 1) * SLOTS] for i, d in enumerate(cols[0])}

    def oi(self, symbol: str, kind: str = "oi5"):
        """(relevés, jours couverts) de « oi5 » (5 minutes) ou « oi1h » (une heure) ; (None, set()) s'il n'y en a pas."""
        name = f"{kind}:{symbol.upper()}"
        cols = self._columns(name)
        if cols is None:
            return None, set()
        try:
            return unpack_points(cols, self.pack.head["points"][name])
        except (KeyError, ValueError, TypeError):
            return None, set()


def write(path, made: str, sizes: dict, points: dict) -> int:
    """sizes : {(marché, paire) : {jour : 240 valeurs}} ; points : {(sorte, paire) : (temps, valeurs, pas, jours)}. Renvoie la taille."""
    sec, meta = {}, {}
    for (market, sym), days in sizes.items():
        sec[f"size:{market}:{sym}"] = pack_sizes(days)
    for (kind, sym), (ts, vs, step, days) in points.items():
        name = f"{kind}:{sym}"
        sec[name], meta[name] = pack_points(ts, vs, step, days)
    return write_pack(path, {"v": 1, "made": made, "points": meta}, sec)
