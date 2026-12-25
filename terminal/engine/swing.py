"""V72 : idées de trade tenues de 3 jours à 2 semaines, sur tes paires, décidées par un radar qui écoute 31 cryptos.

Deux situations, vues à la clôture d'une bougie de 4 heures (jamais rien du futur) :
  acheteurs  VENTE  Acheteurs piégés : le prix casse son dernier creux (4 heures ou journalier), des positions se sont ouvertes depuis ce creux,
                    les vendeurs agressifs dominent, et ce sont encore les acheteurs qui paient le funding : ils sont du mauvais côté.
  cassure    ACHAT  Cassure portée : le prix casse son dernier sommet avec des acheteurs agressifs.
Chaque crypto reçoit une NOTE : le nombre de faits réunis (foule, funding, VWAP, tendance du Bitcoin, bourse, options), à poids égaux.

Une crypto seule ne suffit pas : la première qui signale est la moins bonne (mesuré chaque année de 2022 à 2025). Il faut une VAGUE : au moins
5 cryptos différentes dans la même situation en 72 heures. Le trade est alors pris sur une paire de l'utilisateur, si elle réunit elle-même
au moins 4 faits. Stop à 1,5 fois l'amplitude quotidienne moyenne ; moitié sortie à 1 fois le risque puis stop à l'entrée, le reste à 2 fois
le risque, sinon au prix du marché après 14 jours.

Mesure (2022-2026, frais et funding compris) : rapport reports/swing_ALL.json, avec deux lectures : la règle réapprise chaque année seulement sur
les années d'avant (« sans tricher », celle que les messages citent) et la règle finale, flattée puisqu'elle a été choisie en connaissant ces
années. Deux autres situations essayées (vendeurs piégés à l'achat, repli sur un VWAP) n'ont pas tenu : elles ne donnent aucune idée.
Le même code sert à la mesure (tools/mesure_swing.py) et au direct (ingest/radar.py, alerts/trades.py). Module PUR (bibliothèque standard)."""
from __future__ import annotations
import math
from array import array
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta, timezone

HOUR, H4, DAY = 3_600_000, 14_400_000, 86_400_000
PER_DAY = 6                              # bougies de 4 heures par jour
NAN = float("nan")

# cryptos écoutées : celles de la mesure (perpétuels Binance)
UNIVERSE = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT", "ADAUSDT", "TRXUSDT", "LINKUSDT", "AVAXUSDT", "SUIUSDT", "LTCUSDT", "BCHUSDT", "DOTUSDT",
            "UNIUSDT", "NEARUSDT", "AAVEUSDT", "XLMUSDT", "ETCUSDT", "FILUSDT", "ICPUSDT", "ALGOUSDT", "ATOMUSDT", "APTUSDT", "ARBUSDT", "OPUSDT", "CRVUSDT",
            "1000PEPEUSDT", "1000SHIBUSDT", "WIFUSDT", "PUMPUSDT")
GUESTS = ("ZECUSDT",)                    # V74 : paire tradée sur la vague des 31 sans compter dedans (la règle mesurée ne bouge pas) ; elle doit signaler elle-même
TRIED = {"HYPEUSDT": "la règle a été essayée sur HYPE et elle y perd (rapport du backtest) : aucune idée n'est envoyée dessus"}      # V74 : mesurée, écartée
MARKET = ("BTCUSDT", "SOLUSDT", "ETHUSDT")   # paires mesurées sur une vague même sans signal propre ; les autres doivent signaler elles-mêmes

STOP_ATR = 1.5                           # stop : fois l'amplitude quotidienne moyenne (ATR 14 jours)
TP1_R, TP2_R = 1.0, 2.0                  # moitié à 1 fois le risque (puis stop à l'entrée), le reste à 2 fois
HOLD_H = 336                             # 14 jours au plus
SWING_N, SWING_LOOK = 3, 60              # sommet ou creux : extrême sur 3 bougies de chaque côté, valable 60 bougies
REF_DAYS = 29                            # âge maximal du repère cassé : au-delà, Binance ne donne plus l'intérêt ouvert
OI_FLAT, CVD_FLAT = 0.005, 0.01          # mêmes seuils que la mesure des divergences (engine/flowstrat.py)
WARM = PER_DAY * 45                      # bougies nécessaires avant le premier calcul

SIDE = {"acheteurs": -1, "cassure": 1}
NAME = {"acheteurs": "Acheteurs piégés", "cassure": "Cassure portée"}
NEED = {"acheteurs": 5, "cassure": 6}    # faits réunis pour qu'une crypto compte dans la vague
WAVE_H, WAVE_N = 72, 5                   # vague : au moins 5 cryptos différentes en 72 heures
PAIR_NEED = 4                            # faits que la paire tradée doit réunir elle-même
SHOCK = 1.5                              # V74 : choc contraire (la trace d'une grosse nouvelle) : le prix a bougé en 24 h d'au moins 1,5 fois son amplitude quotidienne contre l'idée
WEEK_MAX, MONTH_MAX, SAME_MAX = 2, 5, 2  # idées par 7 jours, par 30 jours, ouvertes en même temps (toutes dans le même sens)
LATE_H = 72                              # une idée née terminal éteint se reprend jusqu'à 3 jours plus tard (au-delà, plus aucun avantage mesuré)...
ORDER_H = 168                            # prix déjà parti dans le bon sens : ordre au prix d'origine, valable 7 jours après la naissance
LATE_DOWN, LATE_UP = -0.6, 0.3           # ... si ni le stop ni l'objectif 1 n'ont été touchés et si le prix est resté là (en fois le risque, dans le sens du trade)


def finite(x) -> bool:
    return x is not None and x == x and abs(x) != float("inf")


# =====================================================================================================
#  Données : une paire en bougies de 4 heures
# =====================================================================================================
class Serie:
    """Bougies de 4 heures fermées, à pas régulier (trou = bougie plate sans volume), avec, à la clôture de chacune : l'intérêt ouvert, la part
    des comptes acheteurs (rapport acheteurs / vendeurs) et le funding versé pendant la bougie. Les sommes cumulées rendent chaque calcul immédiat."""
    __slots__ = ("sym", "t", "o", "h", "l", "c", "v", "q", "d", "oi", "ls", "f", "cv", "cq", "cd", "cr", "cf", "atr", "_ev", "_anc")

    def __init__(self, sym: str, rows, oi=None, ls=None, fund=None):
        """rows : [(ouverture en ms, ouverture, haut, bas, clôture, volume, volume en dollars, volume acheteur agressif)] ; oi, ls : {heure de
        clôture en ms: valeur} ; fund : [(heure du versement en ms, taux)]."""
        self.sym = sym
        self.t, self.o, self.h, self.l, self.c, self.v, self.q, self.d = (array("d") for _ in range(8))
        last = None
        for r in sorted(rows, key=lambda x: x[0]):
            t = int(r[0])
            if t % H4 or (last is not None and t <= last):
                continue
            while last is not None and t > last + H4:                  # trou : prix inchangé, aucun volume
                last += H4
                self._push(last, self.c[-1], self.c[-1], self.c[-1], self.c[-1], 0.0, 0.0, 0.0)
            self._push(t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[6]), 2.0 * float(r[7]) - float(r[5]))
            last = t
        n = len(self.t)
        self.oi, self.ls = self._align(oi or {}, n), self._align(ls or {}, n)
        self.f = array("d", bytes(8 * n))
        if n:
            t0 = int(self.t[0])
            for ft, rate in fund or []:
                i = -(-(int(ft) - t0 - 60_000) // H4) - 1            # versé pendant la bougie qui finit à cette heure ou après (Binance date le versement à quelques ms près)
                if 0 <= i < n:
                    self.f[i] += float(rate)
        self._sums()
        self._atr()
        self._ev, self._anc = {}, {}

    def __len__(self):
        return len(self.t)

    def _push(self, *x):
        for a, y in zip((self.t, self.o, self.h, self.l, self.c, self.v, self.q, self.d), x):
            a.append(y)

    def _align(self, d: dict, n: int):
        """Valeur connue à la clôture de chaque bougie, prolongée 24 heures au plus."""
        out, val, age = array("d", [NAN]) * n, NAN, 99
        for i in range(n):
            x = d.get(int(self.t[i]) + H4)
            if x is not None and x > 0:
                val, age = float(x), 0
            else:
                age += 1
            if age <= PER_DAY:
                out[i] = val
        return out

    def _sums(self):
        self.cv, self.cq, self.cd, self.cr, self.cf = (array("d", [0.0]) for _ in range(5))
        a = b = e = r = f = 0.0
        prev = None
        for i in range(len(self.t)):
            a += self.v[i]; b += self.q[i]; e += self.d[i]; f += self.f[i]
            if prev:
                x = math.log(self.c[i] / prev)
                r += x * x
            prev = self.c[i]
            for arr, y in ((self.cv, a), (self.cq, b), (self.cd, e), (self.cr, r), (self.cf, f)):
                arr.append(y)

    def _atr(self, n: int = 14):
        """Amplitude quotidienne moyenne (Wilder, jours UTC terminés), connue dès la clôture de la dernière bougie du jour."""
        self.atr = array("d", [NAN]) * len(self.t)
        val, k, pc, hi, lo, m = 0.0, 0, None, None, None, 0
        for i in range(len(self.t)):
            if int(self.t[i]) % DAY == 0:
                hi, lo, m = self.h[i], self.l[i], 1
            elif hi is not None:
                hi, lo, m = max(hi, self.h[i]), min(lo, self.l[i]), m + 1
            if (int(self.t[i]) + H4) % DAY == 0 and hi is not None and m == PER_DAY:
                tr = hi - lo if pc is None else max(hi - lo, abs(hi - pc), abs(lo - pc))
                w = min(k, n - 1)
                val = (val * w + tr) / (w + 1)
                k, pc, hi, lo = k + 1, self.c[i], None, None
            if k >= 3:
                self.atr[i] = val

    # ---------- mesures à la clôture de la bougie i ----------
    def end(self, i: int) -> int:
        return int(self.t[i]) + H4

    def at(self, T: int) -> int:
        """Index de la bougie qui finit exactement à T, sinon -1."""
        if not len(self.t):
            return -1
        i = (int(T) - H4 - int(self.t[0])) // H4
        return i if 0 <= i < len(self.t) and int(self.t[i]) + H4 == int(T) else -1

    def vol(self, i: int):
        """Volatilité d'un jour, sur 30 jours."""
        w = 30 * PER_DAY
        return math.sqrt((self.cr[i + 1] - self.cr[i + 1 - w]) / 30.0) if i + 1 >= w else None

    def mom(self, i: int, days: int):
        """Mouvement du prix sur `days` jours, en fois ce que la volatilité rend normal."""
        k, v = days * PER_DAY, self.vol(i)
        return math.log(self.c[i] / self.c[i - k]) / (v * math.sqrt(days)) if v and i >= k else None

    def move(self, i: int, days: int):
        k = days * PER_DAY
        return self.c[i] / self.c[i - k] - 1.0 if i >= k else None

    def anchor(self, i: int, kind: str) -> int:
        """Index de la première bougie de la semaine (W), du mois (M) ou du trimestre (Q) en cours, en UTC ; -1 si l'historique commence après."""
        day = int(self.t[i]) // DAY
        hit = self._anc.get((kind, day))
        if hit is None:
            d = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
            s = d - timedelta(days=d.weekday()) if kind == "W" else d.replace(day=1) if kind == "M" else d.replace(month=(d.month - 1) // 3 * 3 + 1, day=1)
            k = (int(s.timestamp() * 1000) - int(self.t[0])) // H4
            hit = self._anc[(kind, day)] = k if k >= 0 else -1
        return hit

    def vwap(self, i: int, i0: int):
        v = self.cv[i + 1] - self.cv[i0]
        return (self.cq[i + 1] - self.cq[i0]) / v if i0 >= 0 and v > 0 else None

    def vwap_of(self, i: int, kind: str):
        k = self.anchor(i, kind)
        return self.vwap(i, k) if k >= 0 else None

    def far(self, i: int, w):
        """Écart du prix à un niveau, en amplitudes quotidiennes."""
        a = self.atr[i]
        return (self.c[i] - w) / a if w and a == a and a > 0 else None

    def off(self, i: int, kind: str):
        """Écart du prix à la VWAP de la semaine (W), du mois (M) ou du trimestre (Q), en % (affichage)."""
        w = self.vwap_of(i, kind)
        return (self.c[i] / w - 1.0) * 100.0 if w else None

    def doi(self, i: int, days: int):
        """Variation de l'intérêt ouvert (en pièces) sur `days` jours."""
        k = days * PER_DAY
        if i < k or not (self.oi[i] == self.oi[i] and self.oi[i - k] == self.oi[i - k]):
            return None
        return self.oi[i] / self.oi[i - k] - 1.0

    def funding(self, i: int, days: int = 3):
        """Funding moyen, en % par an : positif, les acheteurs paient."""
        k = days * PER_DAY
        return (self.cf[i + 1] - self.cf[i + 1 - k]) / days * 365.0 * 100.0 if i + 1 >= k else None

    def cvd(self, i: int, days: int):
        """Achats moins ventes agressifs sur `days` jours, en part du volume."""
        a = days * PER_DAY
        if i + 1 < a:
            return None
        v = self.cv[i + 1] - self.cv[i + 1 - a]
        return (self.cd[i + 1] - self.cd[i + 1 - a]) / v if v > 0 else None

    # ---------- cassures du dernier sommet ou creux ----------
    def breaks(self, tf: str) -> dict:
        """{index de la bougie de 4 heures qui finit la cassure: cassure} pour « 4h » ou « 1d ». Même définition que engine/flowstrat.py : le prix
        dépasse un sommet (ou enfonce un creux) confirmé et encore intact ; intérêt ouvert et achats nets sont comparés à la clôture de ce repère."""
        if tf in self._ev:
            return self._ev[tf]
        k = 1 if tf == "4h" else PER_DAY
        n0 = next((i for i in range(len(self.t)) if int(self.t[i]) % (k * H4) == 0), 0)
        idx = [j for j in range(n0 + k - 1, len(self.t), k)]            # dernière bougie de 4 heures de chaque bougie de l'unité de temps
        H = [max(self.h[j - k + 1:j + 1]) for j in idx]
        L = [min(self.l[j - k + 1:j + 1]) for j in idx]
        n, highs, lows, out = SWING_N, [], [], {}
        for j in range(2 * n + 1, len(idx)):
            p = j - 1 - n
            if all(H[p] > H[p - q] for q in range(1, n + 1)) and all(H[p] >= H[p + q] for q in range(1, n + 1)):
                highs.append((p, H[p]))
            if all(L[p] < L[p - q] for q in range(1, n + 1)) and all(L[p] <= L[p + q] for q in range(1, n + 1)):
                lows.append((p, L[p]))
            highs = [x for x in highs if j - x[0] <= SWING_LOOK]
            lows = [x for x in lows if j - x[0] <= SWING_LOOK]
            hi, lo = [x for x in highs if H[j] > x[1]], [x for x in lows if L[j] < x[1]]
            if bool(hi) != bool(lo):
                ref = max(hi, key=lambda x: x[1]) if hi else min(lo, key=lambda x: x[1])
                i, i0 = idx[j], idx[ref[0]]
                v = self.cv[i + 1] - self.cv[i0 + 1]
                if (i - i0) <= REF_DAYS * PER_DAY and v > 0 and self.oi[i] == self.oi[i] and self.oi[i0] == self.oi[i0]:
                    out[i] = {"dir": 1 if hi else -1, "lvl": ref[1], "t0": self.end(i0), "oi": self.oi[i] / self.oi[i0] - 1.0,
                              "cvd": (self.cd[i + 1] - self.cd[i0 + 1]) / v, "tf": tf}
            if hi:
                highs = [x for x in highs if x not in hi]
            if lo:
                lows = [x for x in lows if x not in lo]
        self._ev[tf] = out
        return out


# =====================================================================================================
#  Contexte commun : bourse, volatilité des options (seulement ce qui était publié à l'instant demandé)
# =====================================================================================================
class Contexte:
    """spx : [(date d'observation en ms, clôture)] du S&P 500, connue le lendemain ; dvol : [(jour en ms, clôture)] de l'indice de volatilité des
    options Bitcoin, connu à la fin du jour. Une donnée vieille de plus de 12 jours est traitée comme absente."""
    def __init__(self, spx=(), dvol=()):
        def known(rows):
            rows = sorted((int(t) + DAY, float(v)) for t, v in rows if finite(v))
            return [t for t, _ in rows], [v for _, v in rows]
        self.spx, self.dvol = known(spx), known(dvol)

    @staticmethod
    def _k(s, T):
        k = bisect_right(s[0], T) - 1
        return k if k >= 0 and T - s[0][k] < 12 * DAY else -1

    def at(self, T: int) -> dict:
        out = {"spx5": None, "dvr": None, "dvol": None}
        k = self._k(self.spx, T)
        if k >= 5:
            out["spx5"] = (self.spx[1][k] / self.spx[1][k - 5] - 1.0) * 100.0
        k = self._k(self.dvol, T)
        if k >= 120:
            w = self.dvol[1][max(0, k - 364):k + 1]
            out["dvol"], out["dvr"] = w[-1], sum(1 for x in w if x <= w[-1]) / len(w)
        return out


# =====================================================================================================
#  Les faits et la note
# =====================================================================================================
# (nom du fait, mesure, sens, seuil). Seuils vérifiés : les déplacer de 40 % dans un sens ou dans l'autre ne change pas le résultat.
FACTS = {
    "acheteurs": (("crowd", "crowd", ">", 2.45), ("fund", "fund", ">", 5.0), ("btc30", "bMom30", "<", 0.5), ("btcW", "bVwW", "<", 0.0), ("spx", "spx5", "<", 1.0),
                  ("vwQ", "vwQ", "<", 0.0), ("dvol", "dvr", "<", 0.5)),
    "cassure": (("btcW", "bVwW", ">", 0.1), ("btcM", "bVwM", ">", 0.1), ("btc30", "bMom30", ">", 0.0), ("vwQ", "vwQ", ">", 0.0), ("cvd7", "cvd7", ">", 0.0),
                ("crowd", "crowd", "<", 2.45), ("oi7", "oi7", "<", 0.07), ("spx", "spx5", ">", -1.0)),
}


def measures(S: Serie, i: int, B: Serie, j: int, ctx: dict) -> dict:
    """Toutes les mesures utiles à la clôture de la bougie i (j : la même heure sur le Bitcoin, -1 si absente)."""
    m = {"mom14": S.mom(i, 14), "mom30": S.mom(i, 30), "fund": S.funding(i), "crowd": S.ls[i] if S.ls[i] == S.ls[i] else None,
         "vwW": S.far(i, S.vwap_of(i, "W")), "vwM": S.far(i, S.vwap_of(i, "M")), "vwQ": S.far(i, S.vwap_of(i, "Q")), "pQ": S.off(i, "Q"),
         "oi1": S.doi(i, 1), "oi7": S.doi(i, 7), "oi14": S.doi(i, 14), "cvd7": S.cvd(i, 7)}
    m.update({"bMom30": B.mom(j, 30), "bMove30": B.move(j, 30), "bVwW": B.far(j, B.vwap_of(j, "W")), "bVwM": B.far(j, B.vwap_of(j, "M")), "bpW": B.off(j, "W"),
              "bpM": B.off(j, "M")} if j >= 0 else {"bMom30": None, "bMove30": None, "bVwW": None, "bVwM": None, "bpW": None, "bpM": None})
    m.update(ctx)
    return m


def score(setup: str, m: dict) -> tuple[int, int, dict]:
    """(faits réunis, faits connus, {fait: vrai, faux, ou None si la donnée manque}). Une donnée absente ne compte jamais comme réunie."""
    d = {}
    for name, key, op, lim in FACTS[setup]:
        x = m.get(key)
        d[name] = None if not finite(x) else (x > lim if op == ">" else x < lim)
    return sum(1 for v in d.values() if v), sum(1 for v in d.values() if v is not None), d


def candidate(S: Serie, i: int):
    """Situation présente à la clôture de la bougie i, sans sa note : (situation, détails de la cassure), ou None."""
    a = S.atr[i]
    if i < WARM or a != a or a <= 0:
        return None
    for tf in ("1d", "4h"):                                             # une cassure journalière passe avant celle de 4 heures
        e = S.breaks(tf).get(i)
        if not e:
            continue
        if e["dir"] < 0 and e["oi"] > OI_FLAT and e["cvd"] < -CVD_FLAT:
            f, m14 = S.funding(i), S.mom(i, 14)
            if f is not None and f >= 0 and m14 is not None and m14 > -1.0:   # pas après une chute déjà faite
                return "acheteurs", e
        if e["dir"] > 0 and e["cvd"] > CVD_FLAT and abs(e["oi"]) > OI_FLAT and tf == "4h":
            return "cassure", e
    return None


def signal(S: Serie, i: int, B: Serie, ctx: Contexte):
    """Signal de cette crypto à la clôture de la bougie i, avec sa note : {sym, t, setup, pts, facts, m, ev}, ou None."""
    c = candidate(S, i)
    if not c:
        return None
    T = S.end(i)
    m = measures(S, i, B, B.at(T), ctx.at(T))
    n, known, facts = score(c[0], m)
    return {"sym": S.sym, "t": T, "setup": c[0], "side": SIDE[c[0]], "pts": n, "known": known, "facts": facts, "m": m, "ev": c[1]}


# =====================================================================================================
#  La vague et le choix de la paire
# =====================================================================================================
def counts(s: dict) -> bool:
    """Ce signal compte-t-il dans une vague ?"""
    return s["pts"] >= NEED[s["setup"]]


class Vague:
    """Signaux qui comptent, par situation, dans l'ordre du temps."""
    def __init__(self, sigs=()):
        self.by = {k: [] for k in SIDE}
        for s in sigs:
            self.add(s)

    def add(self, s: dict):
        if counts(s) and s["sym"] not in GUESTS:
            L, x = self.by[s["setup"]], (s["t"], s["sym"])
            k = bisect_left(L, x)
            if k == len(L) or L[k] != x:
                L.insert(k, x)

    def at(self, setup: str, T: int) -> dict:
        """{crypto: heure de son dernier signal} sur les 72 heures qui finissent à T, T compris."""
        L = self.by[setup]
        return {sym: t for t, sym in L[bisect_left(L, (T - WAVE_H * HOUR, "")):bisect_right(L, (T, "~"))]}

    def born(self, setup: str, T: int) -> bool:
        """Un signal de cette situation est-il né exactement à T ?"""
        L = self.by[setup]
        k = bisect_left(L, (T, ""))
        return k < len(L) and L[k][0] == T


def levels(side: int, price: float, atr: float) -> dict:
    risk = STOP_ATR * atr
    return {"entry": price, "stop": price - side * risk, "tp1": price + side * TP1_R * risk, "tp2": price + side * TP2_R * risk, "risk": risk}


def room(book, T: int, side: int, sym: str):
    """Règle qui empêche une nouvelle idée, ou None. book : idées déjà données [{t, sym, side, end}] ; end : fin réelle en ms, None si en cours."""
    live = [b for b in book if b["t"] < T and (b["end"] is None or b["end"] > T)]
    if any(b["side"] != side for b in live):
        return "sens"
    if any(b["sym"] == sym for b in live):
        return "paire"
    if len(live) >= SAME_MAX:
        return "ouvertes"
    if sum(1 for b in book if T - 7 * DAY < b["t"] <= T) >= WEEK_MAX:
        return "semaine"
    if sum(1 for b in book if T - 30 * DAY < b["t"] <= T) >= MONTH_MAX:
        return "mois"
    return None


class Regle:
    """La note d'une paire : mesures, faits comptés, nombre à réunir. C'est celle du terminal ; la mesure « sans tricher » (tools/mesure_swing.py)
    en passe une autre, apprise seulement sur les années d'avant."""
    need = PAIR_NEED
    measures = staticmethod(measures)
    score = staticmethod(score)


def readings(series: dict, T: int, ctx: Contexte, pairs, rule=Regle) -> dict:
    """Lecture de chaque paire à la clôture T, pour les deux situations : {paire: {"i", "m", situation: (note, connus, faits)}}."""
    B, out = series.get("BTCUSDT"), {}
    if B is None:
        return out
    c, j = ctx.at(T), B.at(T)
    for sym in pairs:
        S = series.get(sym)
        i = S.at(T) if S is not None else -1
        if i >= WARM and S.atr[i] == S.atr[i] and S.atr[i] > 0:
            m = rule.measures(S, i, B, j, c)
            out[sym] = {"i": i, "m": m, **{k: rule.score(k, m) for k in SIDE}}
    return out


def shock(S, i: int, side: int) -> float:
    """Mouvement des dernières 24 heures dans le sens `side`, en fois l'amplitude quotidienne. Mesuré sur 31 cryptos de 2022 à 2026 (BTC, SOL, ETH pendant
    les vagues) : après un choc contraire de SHOCK ou plus, 43 trades sur 100 gagnent et la moyenne passe sous zéro, contre 56 sur 100 le reste du temps."""
    return side * (S.c[i] - S.o[i - PER_DAY + 1]) / S.atr[i]


def propose(T: int, born: list, wave: Vague, series: dict, ctx: Contexte, pairs, book: list, rule=Regle):
    """L'idée à donner à la clôture T, ou None : au plus une par clôture. born : signaux nés à T (tous) ; pairs : paires de l'utilisateur."""
    for setup in sorted({s["setup"] for s in born if counts(s)}):        # l'ordre ne compte pas : deux vagues contraires ne naissent pas ensemble en pratique
        side, W = SIDE[setup], wave.at(setup, T)
        if len(W) < WAVE_N:
            continue
        own = {s["sym"]: s for s in born if s["setup"] == setup and counts(s)}
        listed = any(p not in GUESTS for p in own)                      # V74 : ZEC qui signale seule ne donne pas d'heure d'entrée au Bitcoin
        R = readings(series, T, ctx, [p for p in pairs if p in own or listed and p in MARKET], rule)
        C = sorted((p not in own, -R[p][setup][0], pairs.index(p), p) for p in R if R[p][setup][0] >= rule.need)
        for _, _, _, p in C:
            if room(book, T, side, p):
                continue
            S, r = series[p], R[p]
            if shock(S, r["i"], side) <= -SHOCK:                        # V74 : une grosse nouvelle vient de pousser le prix dans l'autre sens
                continue
            n, known, facts = r[setup]
            return {"sym": p, "t": T, "setup": setup, "side": side, "pts": n, "max": len(FACTS[setup]), "known": known, "facts": facts, "m": r["m"], "own": p in own,
                    "ev": own[p]["ev"] if p in own else None,
                    "wave": sorted(W, key=lambda s: W[s]), "atr": S.atr[r["i"]], "until": T + HOLD_H * HOUR, **levels(side, S.c[r["i"]], S.atr[r["i"]])}
    return None


# =====================================================================================================
#  La sortie, et la reprise d'une idée née terminal éteint
# =====================================================================================================
def play(bars, side: int, entry: float, stop: float, tp1: float, tp2: float, until=None, step: int = HOUR):
    """Joue la règle de sortie sur des bougies [(t, haut, bas, clôture)] de durée `step` qui commencent à l'entrée. Dans une même bougie, le pire
    compte d'abord. Rend {"how": stop, tp1 (reste sorti à l'entrée), tp2, temps, tp1temps ou None si en cours, "r", "t1", "end", "exit"}, sans frais."""
    risk, half, last = side * (entry - stop), None, None
    gain = lambda x: side * (x - entry) / risk
    for t, h, l, c in bars:
        if until is not None and t >= until:
            break
        last = (t, c)
        worst, best = (l, h) if side > 0 else (h, l)
        if half is None:
            if side * (worst - stop) <= 0:
                return {"how": "stop", "r": -1.0, "t1": None, "end": t, "exit": stop}
            if side * (best - tp1) >= 0:
                half = t
            continue
        if side * (worst - entry) <= 0:
            return {"how": "tp1", "r": 0.5 * gain(tp1), "t1": half, "end": t, "exit": entry}
        if side * (best - tp2) >= 0:
            return {"how": "tp2", "r": 0.5 * gain(tp1) + 0.5 * gain(tp2), "t1": half, "end": t, "exit": tp2}
    if last is None or until is None or bars[-1][0] + step < until:
        return {"how": None, "r": None, "t1": half, "end": None, "exit": None}
    g = gain(last[1])
    return {"how": "tp1temps" if half else "temps", "r": 0.5 * gain(tp1) + 0.5 * g if half else g, "t1": half, "end": until, "exit": last[1]}


def late(idea: dict, bars, price: float, now: int):
    """Une idée née à idea["t"] se prend-elle encore maintenant ? bars : [(t, haut, bas, clôture)] depuis sa naissance.
    Rend (code, écart en fois le risque, heure du niveau touché ou None) ; code : ok, vieux, stop, tp1, parti (trop loin dans le bon sens), contre
    (trop près du stop)."""
    s, risk = idea["side"], idea["risk"]
    x = s * (price - idea["entry"]) / risk
    for t, h, l, _ in bars:
        if t < idea["t"]:
            continue
        worst, best = (l, h) if s > 0 else (h, l)
        if s * (worst - idea["stop"]) <= 0:
            return "stop", x, t
        if s * (best - idea["tp1"]) >= 0:
            return "tp1", x, t
    if x <= -1.0:
        return "stop", x, now
    if x >= TP1_R:
        return "tp1", x, now
    if now - idea["t"] > LATE_H * HOUR:
        return "vieux", x, None
    return ("parti" if x > LATE_UP else "contre" if x < LATE_DOWN else "ok"), x, None
