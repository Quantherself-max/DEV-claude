"""Gros ordres au marche (V72), d'apres CHAQUE transaction de Binance.

Un ordre au marche qui traverse plusieurs prix arrive de Binance en plusieurs lignes, une par prix, a la meme milliseconde et dans le meme sens.
Jusqu'a la V71, chaque ligne comptait seule : le 20 decembre 2026, le terminal voyait 174 ordres d'au moins 1 M$ sur le BTC, il y en avait 452. Ici, les
lignes d'un meme ordre sont reunies avant de regarder sa taille (deux ordres differents dans la meme milliseconde et le meme sens comptent pour un :
Binance ne permet pas de les separer).

Sur le graphique : une seule bulle par bougie, la somme de ses gros ordres, posee a leur prix moyen. Avant, une bougie de 4 heures empilait des
dizaines de bulles de couleurs differentes. Module PUR (un verrou : ecrit par le fil des transactions, lu par la page)."""
from __future__ import annotations
import threading
from array import array

DAY = 86_400_000
FLOOR = {"BTC": 500_000.0, "ETH": 200_000.0, "SOL": 100_000.0, "ZEC": 50_000.0, "HYPE": 25_000.0, "PUMP": 10_000.0}      # taille minimale gardee ; la page choisit ensuite la sienne
FLOOR_ELSE = 10_000.0
PER_MAX = 3_600_000                                       # au-dela d'une heure par bougie, les gros ordres ne font que redire le volume
SENT = 60                                                 # au plus tant de bougies envoyees a la page : les plus grosses


def floor_of(symbol: str) -> float:
    return FLOOR.get(symbol.upper().replace("USDT", ""), FLOOR_ELSE)


class Gros:
    """Les gros ordres d'une paire, par jour UTC : heure (ms), prix moyen, dollars (negatif : une vente). `add` a la meme forme que l'empreinte."""

    def __init__(self, floor: float, keep: int = 0):
        self.floor, self.keep, self.lock = float(floor), keep, threading.Lock()      # keep : jours gardes (0 : c'est l'appelant qui efface)
        self.days: dict = {}                              # jour (ms) -> [heures, prix, dollars]
        self.cur = None                                   # ordre en cours : [heure, vente ?, dollars, pieces]
        self._sum: dict = {}                              # (bougie, taille minimale) -> {jour: [ordres deja comptes, {bougie: somme}]}

    # ---------- ecriture ----------
    def add(self, price: float, qty: float, maker: bool, t: int) -> None:
        """Une ligne de Binance ; `maker` : l'acheteur attendait dans le carnet, donc c'est une vente au marche."""
        c = self.cur
        if c is not None and c[0] == t and c[1] == maker:
            c[2] += price * qty
            c[3] += qty
            return
        if c is not None and c[2] >= self.floor:
            self._push(c)
        self.cur = [t, maker, price * qty, qty]

    def _push(self, c) -> None:
        day = c[0] - c[0] % DAY
        if self.keep and day not in self.days:
            self.drop_before(day - (self.keep - 1) * DAY)
        with self.lock:
            d = self.days.setdefault(day, [array("q"), array("d"), array("d")])
            d[0].append(c[0])
            d[1].append(c[2] / c[3])
            d[2].append(-c[2] if c[1] else c[2])

    def flush(self) -> None:
        """Range l'ordre en cours (fin d'une archive)."""
        c, self.cur = self.cur, None
        if c is not None and c[2] >= self.floor:
            self._push(c)

    def put_day(self, day: int, got) -> None:
        """Remplace un jour entier (archive lue)."""
        with self.lock:
            self.days[day] = got or [array("q"), array("d"), array("d")]
            for x in self._sum.values():
                x.pop(day, None)

    def drop_before(self, day: int) -> None:
        with self.lock:
            for d in [d for d in self.days if d < day]:
                del self.days[d]
                for x in self._sum.values():
                    x.pop(d, None)

    def reset(self) -> None:
        with self.lock:
            self.days, self._sum, self.cur = {}, {}, None

    # ---------- disque (dans le fichier du jour de l'empreinte) ----------
    def pack(self, day: int):
        """{heures depuis minuit, prix, dollars} du jour, ou None s'il n'est pas connu."""
        with self.lock:
            d = self.days.get(day)
            return None if d is None else {"t": [t - day for t in d[0]], "p": [float(f"{p:.7g}") for p in d[1]], "u": [round(u) for u in d[2]]}

    def unpack(self, day: int, x: dict) -> None:
        n = min(len(x["t"]), len(x["p"]), len(x["u"]))
        self.put_day(day, [array("q", [day + int(t) for t in x["t"][:n]]), array("d", x["p"][:n]), array("d", x["u"][:n])])

    # ---------- lecture ----------
    def since(self):
        """Premier jour connu (ms), None s'il n'y en a pas."""
        with self.lock:
            return min(self.days, default=None)

    def after(self, t0: int) -> list:
        """Ordres venus apres t0 (les plus recents : pas encore dans l'autre source)."""
        with self.lock:
            return [(t, p, u) for d in sorted(self.days) if d + DAY > t0 for t, p, u in zip(*self.days[d]) if t > t0]

    def bars(self, per: int, least: float, since: int = 0) -> dict:
        """{debut de bougie: [achats, ventes, ordres, somme prix x dollars, prix bas, prix haut, plus gros ordre]} des ordres d'au moins `least` $.
        Les sommes sont gardees : seuls les ordres arrives depuis la derniere lecture sont ajoutes."""
        out = {}
        with self.lock:
            if (per, least) not in self._sum and len(self._sum) >= 4:       # une page, deux tailles : pas plus de quatre reglages gardes
                self._sum.pop(next(iter(self._sum)))
            memo = self._sum.setdefault((per, least), {})
            for d, (T, P, U) in self.days.items():
                if d + DAY <= since:
                    continue
                m = memo.setdefault(d, [0, {}])
                for i in range(m[0], len(T)):
                    if abs(U[i]) >= least:
                        put(m[1], T[i], P[i], U[i], per)
                m[0] = len(T)
                out.update((b, list(x)) for b, x in m[1].items() if b >= since)
        return out


def put(acc: dict, t: int, p: float, u: float, per: int) -> None:
    b, a = t - t % per, abs(u)
    x = acc.get(b)
    if x is None:
        x = acc[b] = [0.0, 0.0, 0, 0.0, p, p, 0.0]
    x[0 if u > 0 else 1] += a
    x[2] += 1
    x[3] += p * a
    x[4], x[5], x[6] = min(x[4], p), max(x[5], p), max(x[6], a)


def rows(main, live, head_t, per: int, least: float, since: int = 0, top: int = SENT) -> list:
    """Ce que la page dessine : [[bougie, achats $, ventes $, ordres, prix moyen, prix bas, prix haut, plus gros ordre $]], les `top` plus grosses, dans
    l'ordre du temps. `main` : les gros ordres de chaque transaction sans trou (data/trades.py), jusqu'a `head_t` ; `live` : ceux recus en direct depuis
    (tout, si `main` n'existe pas)."""
    if not 0 < per <= PER_MAX:
        return []
    acc = main.bars(per, least, since) if main is not None else {}
    if live is not None:
        for t, p, u in live.after(max(since - 1, (head_t or 0) if main is not None else 0)):
            if abs(u) >= least:
                put(acc, t, p, u, per)
    best = sorted(acc.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:top]
    return [[b, round(x[0]), round(x[1]), x[2], x[3] / (x[0] + x[1]), x[4], x[5], round(x[6])] for b, x in sorted(best)]
