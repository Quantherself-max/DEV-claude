"""Flux d'options (V71) : les calculs, sans réseau ni fichier.

Un échange d'options dit trois choses : QUI est pressé (le « preneur », celui qui accepte le prix affiché : Deribit donne son sens, achat ou
vente), COMBIEN il paie (la prime) et À QUOI il s'expose. Cette exposition se mesure avec le modèle de Black, celui de Deribit :
  delta   ce que le pari vaut en Bitcoin : acheter un call de delta 0,30 sur 10 BTC, c'est comme acheter 3 BTC tout de suite ;
  gamma   de combien ce delta change quand le prix bouge : c'est lui qui oblige les vendeurs d'options à racheter ou revendre du Bitcoin ;
  vega    ce que le pari gagne si le marché s'attend à plus de mouvement.

Le prix À TERME de chaque échéance (et pas le prix du moment) entre dans le modèle. Vérifié sur une vraie journée complète de Deribit
(11 septembre 2026, 9 788 échanges) : avec le bon prix à terme, nos volatilités retombent sur celles de Deribit à 0,01-0,10 point près ;
avec le prix du moment, l'erreur montait à 4,3 points et 0,04 de delta sur les échéances lointaines (c'était le cas jusqu'à la V70)."""
from __future__ import annotations
import bisect
import math
import statistics

from . import options as qo
from . import whales as qw

DAY, HOUR = 86_400_000, 3_600_000
FAMS = ("cb", "cs", "pb", "ps")                                          # calls achetés, calls vendus, puts achetés, puts vendus
TENOR_DAYS = (2.0, 10.0, 45.0)                                           # aujourd'hui et demain / cette semaine / ce mois-ci / plus loin
LEAN = 0.10                                                              # en dessous de 10 % de delta par option, un pari n'a pas de sens
N, YEARS = qo.norm_cdf, qo.years


def fam(kind: str, d: int) -> int:
    return (0 if kind == "C" else 2) + (0 if d > 0 else 1)


def tenor(expiry: int, t: int) -> int:
    x = (expiry - t) / DAY
    return next((i for i, lim in enumerate(TENOR_DAYS) if x <= lim), len(TENOR_DAYS))


# =====================================================================================================
#  Prix à terme de chaque échéance
# =====================================================================================================
class Basis:
    """Rapport prix à terme / indice de chaque échéance, gardé sous forme de taux annuel : il reste valable quelques jours."""

    def __init__(self, rates: dict | None = None):
        self.rates = dict(rates or {})                                   # échéance -> ln(terme / indice) par an
        self._k = sorted(self.rates)

    def ratio(self, expiry: int, t: int) -> float:
        k, y = self._k, YEARS(expiry, t)
        if not k or y <= 0:
            return 1.0
        r = self.rates.get(expiry)
        if r is None:                                                    # échéance inconnue : entre ses deux voisines, ou la plus proche
            i = bisect.bisect_left(k, expiry)
            if i == 0 or i == len(k):
                r = self.rates[k[0 if i == 0 else -1]]
            else:
                a, b = k[i - 1], k[i]
                r = self.rates[a] + (self.rates[b] - self.rates[a]) * (expiry - a) / (b - a)
        return math.exp(r * y)

    @staticmethod
    def _rates(ratios: dict, t: int) -> dict:
        """À moins d'un jour de l'échéance, un écart de quelques dollars donnerait un taux absurde : écarté."""
        return {e: math.log(r) / YEARS(e, t) for e, r in ratios.items() if r > 0 and e - t >= DAY and abs(r - 1) < 0.5}

    @classmethod
    def of_chain(cls, rows: list, t: int):
        out = {}
        for r in rows:
            if r.get("index") and r["expiry"] not in out:
                out[r["expiry"]] = r["f"] / r["index"]
        return cls(cls._rates(out, t))

    @classmethod
    def of_legs(cls, legs: list, per: int = 40):
        """Sans photo du carnet (jours passés) : le prix à terme qui, avec la volatilité donnée par Deribit, redonne le prix payé. Médiane
        des échanges proches du prix, échéance par échéance."""
        by: dict = {}
        for g in legs:
            if g["iv"] and g["iv"] > 0.05 and g["index"] > 0 and g["expiry"] - g["t"] >= DAY and abs(math.log(g["strike"] / g["index"])) < 0.12:
                by.setdefault(g["expiry"], []).append(g)
        rates = {}
        for e, L in by.items():
            got = []
            for g in L[::max(1, len(L) // per)]:
                y = YEARS(e, g["t"])
                x = _forward(g, y)
                if x:
                    got.append(math.log(x / g["index"]) / y)
            if len(got) >= 5:
                rates[e] = statistics.median(got)
        return cls(rates)


def _forward(g: dict, y: float):
    """Prix à terme F tel que prime de Black(F) / F = prix en pièces de l'échange (dichotomie) ; None s'il n'y en a pas."""
    def diff(f):
        return qo.price(g["kind"], f, g["strike"], g["iv"], y) / f - g["price"]
    a, b = g["index"] * 0.85, g["index"] * 1.25
    da = diff(a)
    if da * diff(b) > 0:
        return None
    for _ in range(40):
        m = 0.5 * (a + b)
        if da * diff(m) <= 0:
            b = m
        else:
            a = m
    return 0.5 * (a + b)


# =====================================================================================================
#  Un échange, un ordre
# =====================================================================================================
def leg(raw: dict):
    """Échange de Deribit -> jambe (quant.whales.leg_of) avec en plus : seq (numéro de suite de l'échange dans son option), block (négocié en
    privé), nlegs (jambes annoncées du bloc, contrats à terme compris). None s'il est inexploitable."""
    g = qw.leg_of(raw)
    if g is None or g["amount"] <= 0 or g["index"] <= 0:
        return None
    g["seq"] = int(raw.get("trade_seq") or 0)
    g["block"] = bool(raw.get("block_trade_id"))
    g["nlegs"] = int(raw.get("block_trade_leg_count") or 0)
    return g


def risk(g: dict, ratio: float = 1.0) -> dict:
    """Exposition de la jambe entière, vue du preneur : delta et gamma en dollars (gamma : pour un mouvement de 1 %), vega en dollars par
    point de volatilité, prime en dollars. Achat positif, vente négative. Une option dans la monnaie sans volatilité lisible vaut un
    delta de 1 (ou -1) ; à l'échéance, gamma et vega sont nuls."""
    y, f, k = YEARS(g["expiry"], g["t"]), g["index"] * ratio, g["strike"]
    s = g["dir"] * g["amount"]
    iv = g["iv"] if g["iv"] and g["iv"] > 0.01 else qo.implied_vol(g["kind"], f, k, y, g["price"] * f) if y > qo.MIN_T else None
    out = {"prem": s * g["price"] * g["index"], "delta": 0.0, "gamma": 0.0, "vega": 0.0}
    if y <= qo.MIN_T or not iv:
        itm = f > k if g["kind"] == "C" else f < k
        out["delta"] = s * (1.0 if g["kind"] == "C" else -1.0) * g["index"] if itm else 0.0
        return out
    x = qo.greeks(g["kind"], f, k, iv, y)
    out["delta"], out["gamma"], out["vega"] = s * x["delta"] * g["index"], s * x["gamma"] * f * f * 0.01, s * x["vega"]
    return out


def key(g: dict) -> str:
    """Les jambes d'un bloc ou d'une combinaison portent le même numéro ; au carnet, un ordre qui mange plusieurs offres donne plusieurs
    échanges à la même milliseconde."""
    return "G:" + str(g["group"]) if g["group"] else f"O:{g['name']}:{g['dir']}:{g['t']}"


def order(legs: list, basis: Basis | None = None) -> dict:
    """Ordre complet (une ou plusieurs jambes) : son coût, son exposition, son nom, et `lean` : hausse, baisse, mouvement ou calme.
    `hedged` : le bloc annonce plus de jambes que d'options, il contient donc un contrat à terme ; son delta est déjà compensé et ne
    dit rien du sens. Mouvement ou calme : le signe du gamma, donc ce que l'ordre veut d'ici sa première échéance (un calendrier acheté gagne si
    le prix ne bouge pas, même s'il profite d'une volatilité qui monte)."""
    t = min(g["t"] for g in legs)
    lg = qw.merge_legs(legs)
    tot = {"prem": 0.0, "delta": 0.0, "gamma": 0.0, "vega": 0.0}
    gross = size = 0.0
    out = []
    for g in lg:
        r = risk({**g, "t": t}, basis.ratio(g["expiry"], t) if basis else 1.0)
        for k in tot:
            tot[k] += r[k]
        gross += abs(r["prem"])
        size += g["amount"]
        out.append({"name": g["name"], "kind": g["kind"], "strike": g["strike"], "expiry": g["expiry"], "dir": g["dir"], "amount": round(g["amount"], 4),
                    "price": g["price"], "iv": g["iv"], "delta": r["delta"], "gamma": r["gamma"], "vega": r["vega"], "prem": r["prem"]})
    c = qw.classify(lg)
    idx = lg[0]["index"]
    d = tot["delta"] / (size * idx) if size else 0.0
    hedged = legs[0]["block"] and legs[0]["nlegs"] > len({g["name"] for g in legs})
    lean = ("move" if (tot["gamma"] or tot["vega"]) > 0 else "calm") if hedged or abs(d) < LEAN else "up" if d > 0 else "down"
    return {"t": t, "block": legs[0]["block"], "combo": bool(legs[0]["group"]) and not legs[0]["block"], "hedged": hedged, "index": idx, "size": round(size, 4),
            "gross": gross, "notional": size * idx, "legs": out, "name": c["name"], "lean": lean, "liq": any(g["liq"] for g in lg), "n": len(legs), **tot}


# =====================================================================================================
#  Ce que l'ordre gagne ou perd
# =====================================================================================================
def _value(g: dict, s: float, t: int, ratio: float) -> float:
    """Valeur en dollars d'UN contrat si le Bitcoin vaut s à l'instant t."""
    intr = max(0.0, s - g["strike"]) if g["kind"] == "C" else max(0.0, g["strike"] - s)
    y = YEARS(g["expiry"], t)
    if y <= qo.MIN_T or not g.get("iv"):
        return intr
    f = s * ratio
    return qo.price(g["kind"], f, g["strike"], g["iv"], y) / ratio


def payoff(o: dict, basis: Basis | None = None, points: int = 41) -> dict:
    """Gain ou perte de l'ordre selon le prix du Bitcoin le jour de sa PREMIÈRE échéance (dollars), sur une plage qui contient tous ses strikes ;
    zones : où il gagne, [bas, haut], None = sans limite ; best / worst : bornés sur la plage, `openUp` / `openDown` : ça continue au-delà."""
    legs, idx = o["legs"], o["index"]
    e = min(g["expiry"] for g in legs)
    ks = [g["strike"] for g in legs if 0.4 * idx < g["strike"] < 2.2 * idx]
    iv = max([g["iv"] or 0 for g in legs] + [0.3])
    w = max(0.06, min(0.45, 2.2 * iv * math.sqrt(max(YEARS(e, o["t"]), 1 / 365))))
    lo, hi = min([idx * (1 - w)] + [k * 0.96 for k in ks]), max([idx * (1 + w)] + [k * 1.04 for k in ks])
    cost = sum(g["dir"] * g["amount"] * g["price"] * idx for g in legs)
    ratios = [basis.ratio(g["expiry"], e) if basis else 1.0 for g in legs]

    def pnl(s):
        return sum(g["dir"] * g["amount"] * _value(g, s, e, r) for g, r in zip(legs, ratios)) - cost
    xs = sorted({lo + (hi - lo) * i / (points - 1) for i in range(points)} | set(ks))
    ys = [pnl(x) for x in xs]
    cross = []
    for (a, ya), (b, yb) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        if (ya > 0) != (yb > 0):
            for _ in range(30):
                m = 0.5 * (a + b)
                if (pnl(m) > 0) == (ya > 0):
                    a = m
                else:
                    b = m
            cross.append(0.5 * (a + b))
    zones, start, on = [], None, ys[0] > 0
    for c in cross:
        if on:
            zones.append([start, c])
        on, start = not on, c
    if on:
        zones.append([start, None])
    top = max(abs(y) for y in ys) or 1.0
    return {"x": [round(x, 1) for x in xs], "y": [round(y) for y in ys], "zones": [[None if a is None else round(a, 1), None if b is None else round(b, 1)] for a, b in zones],
            "expiry": e, "best": max(ys), "worst": min(ys), "openUp": abs(ys[-1] - ys[-2]) > 0.002 * top, "openDown": abs(ys[1] - ys[0]) > 0.002 * top}


# =====================================================================================================
#  La surface de volatilité et les probabilités
# =====================================================================================================
def chain(raw: list, t: int) -> list:
    """Résumé du carnet de Deribit -> lignes utiles : name, strike, kind, expiry, oi (BTC), iv (fraction), f, index, mark (BTC), vol (BTC, 24 h).
    Les options sans intérêt ouvert sont gardées : leur volatilité sert."""
    out = []
    for s in raw:
        m = qw.parse_name(s.get("instrument_name"))
        iv, f = s.get("mark_iv"), s.get("underlying_price")
        if m is None or not iv or not f or iv <= 0 or f <= 0 or m["expiry"] <= t:
            continue
        out.append({"name": s["instrument_name"], "strike": m["strike"], "kind": m["kind"], "expiry": m["expiry"], "oi": float(s.get("open_interest") or 0),
                    "iv": float(iv) / 100.0, "f": float(f), "index": float(s.get("estimated_delivery_price") or 0) or None,
                    "mark": float(s["mark_price"]) if s.get("mark_price") is not None else None, "vol": float(s.get("volume") or 0)})
    return out


class Surface:
    """Volatilité selon le prix visé et la date, d'après toutes les options cotées. Entre deux échéances : la variance totale (volatilité² ×
    durée) est interpolée à distance égale du prix à terme, la méthode habituelle. Entre deux strikes : interpolation simple, sans
    prolonger la pente au-delà du dernier strike coté."""

    def __init__(self, rows: list, now: int):
        self.now = now
        idx = sorted(r["index"] for r in rows if r.get("index"))
        self.spot = idx[len(idx) // 2] if idx else None
        self.basis = Basis.of_chain(rows, now)
        by: dict = {}
        for r in rows:
            if r["expiry"] - now >= HOUR and abs(math.log(r["strike"] / r["f"])) < 1.6:
                by.setdefault(r["expiry"], {}).setdefault(r["strike"], []).append((r["iv"], r["f"]))
        self.exp, self.sm = [], []
        for e in sorted(by):
            pts = sorted((math.log(k / v[0][1]), sum(x[0] for x in v) / len(v)) for k, v in by[e].items())
            if len(pts) >= 4:
                self.exp.append(e)
                self.sm.append(([p[0] for p in pts], [p[1] for p in pts]))

    def ok(self) -> bool:
        return bool(self.exp and self.spot)

    def fwd(self, t: int) -> float:
        return self.spot * self.basis.ratio(t, self.now)

    @staticmethod
    def _at(sm, k: float) -> float:
        ks, vs = sm
        i = bisect.bisect_left(ks, k)
        if i == 0:
            return vs[0]
        if i == len(ks):
            return vs[-1]
        a, b = ks[i - 1], ks[i]
        return vs[i - 1] + (vs[i] - vs[i - 1]) * (k - a) / (b - a)

    def iv(self, k: float, t: int) -> float:
        """Volatilité annuelle (fraction) pour ln(prix visé / prix à terme) = k et l'échéance t."""
        i = bisect.bisect_left(self.exp, t)
        if i == 0:
            return self._at(self.sm[0], k)
        if i == len(self.exp):
            return self._at(self.sm[-1], k)
        e0, e1 = self.exp[i - 1], self.exp[i]
        y0, y1, y = YEARS(e0, self.now), YEARS(e1, self.now), YEARS(t, self.now)
        w0, w1 = self._at(self.sm[i - 1], k) ** 2 * y0, self._at(self.sm[i], k) ** 2 * y1
        return math.sqrt(max(w0 + (w1 - w0) * (y - y0) / (y1 - y0), 1e-9) / y)

    def above(self, price: float, t: int) -> float:
        """Chances que le Bitcoin soit au-dessus de `price` à la date t, dans les prix des options (pente du sourire comprise)."""
        y = YEARS(t, self.now)
        if y <= 0:
            return 1.0 if self.spot > price else 0.0
        f = self.fwd(t)
        k = math.log(price / f)
        v = self.iv(k, t)
        s = v * math.sqrt(y)
        h = max(0.25 * s, 0.004)
        slope = (self.iv(k + h, t) - self.iv(k - h, t)) / (2 * h)         # par unité de ln(prix)
        d1 = (-k + 0.5 * s * s) / s
        p = N(d1 - s) - f / price * qo.norm_pdf(d1) * math.sqrt(y) * slope
        return min(1.0, max(0.0, p))

    def touch(self, price: float, t: int) -> float:
        """Chances que le Bitcoin TOUCHE `price` au moins une fois d'ici la date t : principe de réflexion, sans tendance, puis pente du sourire
        reportée en COTES (p / (1 - p)), la même correction que celle de finir au-delà. Comparée à des marchés simulés dont la volatilité monte
        quand le prix baisse : à 1 ou 2 points près avec la pente d'aujourd'hui, là où un simple rapport des chances se trompait de 5 à 10."""
        y = YEARS(t, self.now)
        if y <= 0:
            return 0.0
        k = math.log(price / self.spot)
        if abs(k) < 1e-6:
            return 1.0
        s = self.iv(math.log(price / self.fwd(t)), t) * math.sqrt(y)
        d1 = (-k + 0.5 * s * s) / s
        if k > 0:
            end, hit, got = N(d1 - s), N(d1 - s) + math.exp(-k) * N(d1), self.above(price, t)
        else:
            end, hit, got = N(s - d1), N(s - d1) + math.exp(-k) * N(-d1), 1.0 - self.above(price, t)
        lo, hi = 1e-9, 1.0 - 1e-9
        end, hit, got = (min(hi, max(lo, x)) for x in (end, hit, got))
        odds = hit / (1.0 - hit) * got / (1.0 - got) * (1.0 - end) / end
        return odds / (1.0 + odds)

    def quantile(self, p: float, t: int) -> float:
        """Prix sous lequel le Bitcoin finit avec la probabilité p à la date t."""
        y = YEARS(t, self.now)
        s = self.iv(0.0, t) * math.sqrt(max(y, 1e-6))
        f = self.fwd(t)
        a, b = f * math.exp(-6 * s), f * math.exp(6 * s)
        for _ in range(44):
            m = math.sqrt(a * b)
            if 1.0 - self.above(m, t) < p:
                a = m
            else:
                b = m
        return math.sqrt(a * b)

    def by_delta(self, kind: str, target: float, t: int) -> tuple:
        """(strike, volatilité) de l'option dont le delta vaut target (0,25 : une option « assez loin du prix »)."""
        y = YEARS(t, self.now)
        f, want = self.fwd(t), target if kind == "C" else 1.0 - target     # N(d1) cherché
        a, b = -3.0, 3.0
        for _ in range(44):
            m = 0.5 * (a + b)
            s = self.iv(m, t) * math.sqrt(y)
            if N((-m + 0.5 * s * s) / s) > want:
                a = m
            else:
                b = m
        k = 0.5 * (a + b)
        return f * math.exp(k), self.iv(k, t)

    def premium(self, kind: str, strike: float, t: int) -> float:
        """Prix de l'option en dollars, au prix du moment."""
        f = self.fwd(t)
        return qo.price(kind, f, strike, self.iv(math.log(strike / f), t), YEARS(t, self.now)) * self.spot / f


def fear(s: Surface, days: float = 30.0) -> dict:
    """Le prix de la peur : à 30 jours, se protéger d'une baisse de 10 % coûte combien de fois plus (ou moins) que parier sur une hausse de 10 % ?
    rr : volatilité du call 25 delta moins celle du put 25 delta (points)."""
    t = s.now + int(days * DAY)
    f = s.fwd(t)
    put, call = s.premium("P", f * 0.9, t), s.premium("C", f * 1.1, t)
    (_, vp), (_, vc) = s.by_delta("P", 0.25, t), s.by_delta("C", 0.25, t)
    flat = qo.price("P", f, f * 0.9, s.iv(0.0, t), YEARS(t, s.now)) / qo.price("C", f, f * 1.1, s.iv(0.0, t), YEARS(t, s.now))
    return {"put": put, "call": call, "ratio": put / call if call > 0 else None, "fair": flat, "rr": (vc - vp) * 100.0}
