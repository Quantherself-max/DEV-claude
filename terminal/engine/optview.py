"""Page « Options » (V71) : une question par onglet, d'après le carnet de bord des options (engine/optdesk.py).

  flux        les options penchent-elles vers la hausse ou vers la baisse ? achète-t-on du mouvement ?
  paris       où sont les gros paris, qui les a pris, gagnent-ils ?
  niveaux     à quels prix les vendeurs d'options vont-ils freiner ou accélérer le Bitcoin ?
  amplitude   jusqu'où le Bitcoin peut-il aller, et avec quelles chances ?
  echeances   que se passe-t-il aux prochaines échéances ?

Conventions
- Sens d'un échange : celui du preneur, le plus pressé des deux (Deribit le donne). Acheter un call ou vendre un put = parier sur la hausse ; acheter
  un put ou vendre un call = parier sur la baisse. Poids : le delta en dollars (ce que le pari vaut en Bitcoin), pas le nombre de contrats.
- Vendeurs d'options (les professionnels qui affichent les prix) : l'inverse exact de la position nette des preneurs, option par option, sur
  TOUS ses échanges depuis sa création. C'est une mesure, là où la convention habituelle suppose (acheteurs de tous les calls, vendeurs de tous
  les puts). Tant que les échanges lus ne couvrent pas l'essentiel du gamma, la page le dit et garde l'ancienne convention.
- Les chances viennent des prix des options (volatilité de chaque prix visé), puis sont corrigées par ce qui est arrivé depuis 2021."""
from __future__ import annotations
import bisect
import heapq
import math

from data.derivs import FLOW_PCTS, FRONT_MIN_MS, _flips, _hedge, _scales, max_pain
from quant import optlab as ol
from quant import whales as qw
from . import optdesk as od
from . import optstudy

DAY, HOUR = ol.DAY, ol.HOUR
SQ = math.sqrt(2.0 * math.pi)
KNOWN = 0.80                                                             # part du gamma à connaître pour préférer la mesure à la convention
RANGES = {4: 600_000, 24: 1_800_000, 72: 7_200_000, 168: 14_400_000, 720: 86_400_000}       # fenêtre (heures) -> largeur d'une barre
APART, BACK = 9.5, 30                                                    # une fenêtre est comparée au passé s'il en contient au moins 10 séparées ; aux 30 dernières (35 jours au moins)
MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
BIG = 50_000.0                                                           # bilan des gros paris : prime échangée d'au moins 50 000 $
MARK = 100_000.0                                                         # gros paris montrés sur le graphique : prime échangée d'au moins 100 000 $


def r3(x, n: int = 3):
    """Nombre à n chiffres significatifs (réponses plus légères)."""
    return None if x is None or x != x or x in (math.inf, -math.inf) else 0.0 if x == 0 else round(x, n - 1 - int(math.floor(math.log10(abs(x)))))


def money(x: float) -> str:
    a = abs(x)
    s = f"{a / 1e9:.2f} Md$" if a >= 1e9 else f"{a / 1e6:.{0 if a >= 1e8 else 1 if a >= 1e7 else 2}f} M$" if a >= 1e6 else f"{a / 1e3:.0f} k$" if a >= 1e3 else f"{a:.0f} $"
    return ("−" if x < 0 else "") + s.replace(".", ",")


def px(x: float) -> str:
    return f"{x:,.0f} $".replace(",", " ")


def day(t: int, now: int | None = None) -> str:
    y, m, d = (int(v) for v in od.iso(t // DAY).split("-"))
    far = now is not None and abs(t - now) > 300 * DAY
    return f"{d} {MONTHS[m - 1]}" + (f" {y}" if far else "")


def need(zones: list) -> str:
    """Ce qu'il faut au pari pour gagner, en une phrase."""
    if not zones:
        return "Perd dans tous les cas à cette échéance"
    if zones == [[None, None]]:
        return "Gagne dans tous les cas à cette échéance"
    if len(zones) == 2 and zones[0][0] is None and zones[1][1] is None:
        return f"Gagne si le Bitcoin sort de {px(zones[0][1])} – {px(zones[1][0])}"
    out = []
    for a, b in zones:
        out.append(f"finit sous {px(b)}" if a is None else f"finit au-dessus de {px(a)}" if b is None else f"finit entre {px(a)} et {px(b)}")
    return "Gagne si le Bitcoin " + " ou ".join(out)


def title(o: dict, now: int) -> str:
    """Nom court d'un ordre : « Achat de put 79 000 · 25 sept. »."""
    ks = []
    for g in o["legs"]:
        if g["strike"] not in ks:
            ks.append(g["strike"])
    es = sorted({g["expiry"] for g in o["legs"]})
    strikes = " / ".join(f"{k:,.0f}".replace(",", " ") for k in ks[:4]) + (" …" if len(ks) > 4 else "")
    return f"{o['name']} {strikes} · " + " → ".join(day(e, now) for e in es[:2])


# =====================================================================================================
#  Gamma des vendeurs d'options
# =====================================================================================================
def gamma_levels(rows: list, now: int, spot: float, band: float = 0.25) -> dict:
    """rows : [(strike, échéance, prix à terme, volatilité, position des vendeurs en BTC, intérêt ouvert, "C" ou "P")]. Positif : au contact de ce prix, ils
    vendent la hausse et achètent la baisse (frein) ; négatif : ils courent après le prix (accélérateur). Dollars pour un mouvement de 1 %."""
    scales = _scales(band, 81)
    i1, lg = scales.index(1.0), [math.log(x) for x in scales]
    far = max(abs(lg[0]), abs(lg[-1]))
    curve, by_k, by_e, grid = [0.0] * len(scales), {}, {}, {}
    for k, e, f, iv, pos, oi, kind in rows:
        s = iv * math.sqrt(max((e - now) / (365.0 * DAY), 1.0 / 8760.0))
        base = math.log(f / k) + 0.5 * s * s
        if abs(base) / s - far / s > 9.0:
            continue
        amp = f * 0.01 / (SQ * s)
        g0 = amp * math.exp(-0.5 * (base / s) ** 2)
        if pos:
            for i, l in enumerate(lg):
                z = (base + l) / s
                if z * z < 80:
                    curve[i] += pos * amp * scales[i] * math.exp(-0.5 * z * z)
        a = by_k.setdefault(k, [0.0, 0.0, 0.0, 0.0, 0.0])
        b = by_e.setdefault(e, [0.0, 0.0])
        a[0] += pos * g0
        a[1] += oi * g0
        a[2] += oi
        a[3 if kind == "C" else 4] += pos * g0
        b[0] += pos * g0
        b[1] += oi * g0
        grid[(e, k)] = grid.get((e, k), 0.0) + pos * g0
    pts = [(spot * x, v) for x, v in zip(scales, curve)]
    flips = _flips(pts)
    ks = [[k, r3(v[0]), r3(v[1]), r3(v[2])] for k, v in sorted(by_k.items()) if spot * (1 - band) <= k <= spot * (1 + band)]
    top = max((abs(x[1]) for x in ks), default=0.0)
    strong = [x for x in ks if abs(x[1]) >= 0.2 * top > 0]
    return {"total": curve[i1], "flip": min(flips, key=lambda x: abs(x - spot)) if flips else None, "flips": flips, "strikes": ks,
            "brakes": [x[0] for x in sorted(strong, key=lambda x: -x[1])[:3] if x[1] > 0], "accels": [x[0] for x in sorted(strong, key=lambda x: x[1])[:3] if x[1] < 0],
            "curve": [[round(p, 1), r3(v, 4)] for p, v in pts], "flows": [{"pct": p, "up": r3(_hedge(pts, spot, spot * (1 + p / 100))), "down": r3(_hedge(pts, spot, spot * (1 - p / 100)))} for p in FLOW_PCTS],
            "expiries": [[e, r3(v[0]), r3(v[1])] for e, v in sorted(by_e.items())], "grid": grid,
            "split": [(k, v[3], v[4], v[1]) for k, v in sorted(by_k.items()) if spot * (1 - band) <= k <= spot * (1 + band)]}


def gex_set(rows: list, x: dict, now: int, spot: float, known: float, front: int | None) -> dict:
    """Le résultat de gamma_levels sous la forme de data.derivs.gex_sets, que le graphique, la vue Gamma et la Lecture savent lire. Avec des positions
    mesurées, plafond et plancher sont les prix où les vendeurs d'options FREINENT le plus, au-dessus et en dessous du cours, et il n'y en a pas quand
    ce frein ne pèse pas le cinquième du plus gros effet ; `accels` : ceux où ils accélèrent le mouvement (au moins un tiers, un de chaque côté au plus)."""
    S = [{"strike": k, "calls": c, "puts": p, "net": c + p, "gross": g} for k, c, p, g in x["split"]]
    top = max((abs(s["net"]) for s in S), default=0.0)
    up = max((s for s in S if s["strike"] >= spot and s["net"] > top / 5), key=lambda s: s["net"], default=None)
    dn = max((s for s in S if s["strike"] <= spot and s["net"] > top / 5), key=lambda s: s["net"], default=None)
    ag = max(S, key=lambda s: s["gross"], default=None)
    acc = [min(L, key=lambda s: s["net"]) for L in ([s for s in S if s["strike"] < spot], [s for s in S if s["strike"] >= spot]) if L]
    tot = sum(r[5] for r in rows)
    near = sum(e[2] for e in x["expiries"] if e[0] - now <= 7 * DAY)
    every = sum(e[2] for e in x["expiries"])
    return {"spot": spot, "total": x["total"], "calls": sum(s["calls"] for s in S), "puts": sum(s["puts"] for s in S), "flip": x["flip"], "flips": x["flips"],
            "callWall": up and up["strike"], "callWallGex": up and up["net"], "putWall": dn and dn["strike"], "putWallGex": dn and dn["net"],
            "absGamma": ag["strike"] if ag and ag["gross"] > 0 else None, "absGammaGex": ag and ag["gross"],
            "accels": [{"strike": s["strike"], "net": s["net"]} for s in acc if s["net"] < 0 and abs(s["net"]) >= top / 3],
            "top": [{"strike": s["strike"], "net": s["net"]} for s in sorted(sorted(S, key=lambda s: -abs(s["net"]))[:6], key=lambda s: s["strike"])],
            "flows": x["flows"], "strikes": S, "curve": x["curve"], "nearShare": near / every if every else None, "n": len(rows), "expiries": len(x["expiries"]),
            "frontExpiry": front, "sources": [{"ex": "Deribit", "oi": tot, "share": 1.0}], "measured": True, "known": round(known, 3)}


class OptView:
    def __init__(self, flow, market=None):
        """flow : ingest.optflow.OptionsFlow ; market() : service.Market du Bitcoin (ou None), pour le prix en direct et les bougies."""
        self.f, self.desk = flow, flow.desk
        self.market = market or (lambda: None)
        self._memo: dict = {}
        self._vol = (0, 0.0, 0.0)
        self._study = (None, None)

    # ---------- prix ----------
    def spot(self):
        m = self.market()
        try:
            if m is not None and m.ready:
                return m.price()
        except (AttributeError, IndexError):
            pass
        return self.desk.surf.spot if self.desk.surf else None

    def ref(self):
        """Prix auquel le gamma est calculé : le prix en direct, pour que plafond et plancher soient toujours du bon côté ; sinon celui de la dernière
        photo du carnet (gardé aussi quand les deux s'écartent de plus de 10 % : l'un des deux est faux)."""
        s, live = self.desk.surf.spot if self.desk.surf else None, self.spot()
        return live if s and live and abs(live / s - 1) <= 0.10 else s

    def _near(self):
        """Ce qui oblige à refaire le gamma : un nouvel échange, un nouveau carnet, ou un prix qui a bougé de 250 $."""
        return self.desk.stamp, int((self.ref() or 0) // 250)

    def price_at(self, t: int):
        """Prix du Bitcoin à l'heure t : bougies de 5 minutes, sinon d'une heure, sinon l'indice du dernier échange d'option avant t."""
        m = self.market()
        s = getattr(m, "store", None)
        for L, step in ((getattr(s, "m5", None), 300_000), (getattr(s, "h1", None), HOUR)):
            if L and L[0].t <= t:
                i = bisect.bisect_right(_Times(L), t - step)                # dernière bougie fermée à t
                if i and t - L[i - 1].t <= 3 * step:
                    return L[i - 1].c
        x = self.desk.total(t - HOUR, t) if t > HOUR else None
        return x[od.PX] or None if x else None

    def memo(self, key, fn, ttl: float = 15.0, of=None):
        """Un calcul par changement de données, et au plus un toutes les `ttl` secondes ; refait tout de suite quand le carnet arrive pour la première
        fois. `of` : ce dont le résultat dépend, si ce n'est pas l'ensemble des données ; il est alors refait dès que ça change."""
        now, hit = self.f.now(), self._memo.get(key)
        dep = (self.desk.stamp if of is None else of, self.desk.surf is None)
        if hit:
            age, same = now - hit[0], hit[1] == dep
            if same and age < (max(ttl, 120.0) if of is None else ttl) or of is None and age < ttl and hit[1][1] == dep[1]:
                return hit[2]
        out = fn()
        self._memo[key] = (now, dep, out)
        while len(self._memo) > 40:
            self._memo.pop(next(iter(self._memo)))
        return out

    def _pace(self) -> float:
        """Première lecture des archives : un jour de plus toutes les quelques secondes, les chiffres suivent le bandeau « 9 jours sur 30 »."""
        return 4.0 if self.f.left() > 1 else 15.0

    # ---------- état ----------
    def state(self) -> dict:
        d, now = self.desk, self.desk.now_ms()
        days = sum(1 for x in d.long if any(a <= x * DAY and b >= (x + 1) * DAY - 1 for a, b in d.read))
        return {"t": now, "spot": r3(self.spot(), 7), "chainT": d.chain_t or None, "tradeT": d.last_t() or None, "cover": round(d.coverage(now - DAY, now), 3), "days": days, "left": self.f.left(),
                "depth": self.f.depth, "known": round(d.known(), 3), "past": {k: self.f.past[k] for k in ("state", "error", "days", "options")}, "error": self.f.error or d.error,
                "ready": bool(d.rows), "ibit": bool(self.f.ibit and self.f.ibit.data)}

    # ---------- flux ----------
    def _hours(self) -> list:
        """[(heure, net, brut, prix, vega net, vega brut)] : une case par heure depuis le premier jour connu, None dans une case sans échange."""
        d = self.desk
        with d.lock:
            if not d.long:
                return []
            a, b = min(d.long), max(d.long)
            out = []
            for x in range(a, b + 1):
                H = d.long.get(x)
                for h in range(24):
                    r = h * od.NF
                    if H is None or not H[r + od.NTR]:
                        out.append(None)
                        continue
                    out.append((x * DAY + h * HOUR, H[r + od.UP] + H[r + od.DN], H[r + od.UP] - H[r + od.DN], H[r + od.PX], H[r + od.VEGA], H[r + od.VGROSS]))
        while out and out[-1] is None:
            out.pop()
        return out

    def _usual(self, h: int) -> dict:
        """Penchants (net / brut) des paris et du vega dans les fenêtres de h heures du passé connu : de quoi dire si celui d'aujourd'hui sort de
        l'ordinaire. `apart` : combien de fenêtres SÉPARÉES ce passé contient ; trente jours ne disent pas si une période de trente jours est rare."""
        H = self.memo("hours", self._hours, 300.0, len(self.desk.long))[-max(od.KEEP_DAYS * 24, BACK * h):]
        n, k = len(H), max(1, h)
        S = [[0.0], [0.0], [0.0], [0.0], [0.0]]
        for x in H:
            for s, v in zip(S, (x[1], x[2], x[4], x[5], 1.0) if x else (0.0,) * 5):
                s.append(s[-1] + v)
        T, V = [], []
        for i in range(k, n - 1):
            net, gr, ve, vg, ok = (s[i] - s[i - k] for s in S)
            if ok >= 0.9 * k and gr > 0:
                T.append(abs(net) / gr)
                V.append(abs(ve) / vg if vg else 0.0)
        known = S[4][-1]
        return {"tilt": sorted(T), "vega": sorted(V), "days": round(known / 24, 1), "apart": known / k}

    @staticmethod
    def _rank(sorted_values: list, x: float, apart: float):
        """Part des fenêtres passées moins déséquilibrées ; jamais plus que ce que le nombre de fenêtres séparées permet de dire."""
        if len(sorted_values) < 100 or apart < APART:
            return None
        return min(bisect.bisect_left(sorted_values, x) / len(sorted_values), 1.0 - 1.0 / (apart + 1.0))

    @staticmethod
    def _level(tilt: float, rank) -> int:
        """0 équilibre, 1 un peu, 2 nettement, 3 très nettement. Un écart doit se VOIR (part du total) et être RARE (rang dans le passé, s'il est connu)."""
        a = abs(tilt)
        size = 0 if a < 0.05 else 1 if a < 0.12 else 2 if a < 0.25 else 3
        return size if rank is None or not size else min(size + 1, 0 if rank < 0.5 else 1 if rank < 0.8 else 2 if rank < 0.95 else 3)

    def flux(self, h: int = 24) -> dict:
        h = h if h in RANGES else 24
        return self.memo(("flux", h), lambda: self._flux(h), self._pace())

    def _flux(self, h: int) -> dict:
        d, now, step = self.desk, self.desk.now_ms(), RANGES[h]
        end = now - now % step + step
        times = [end - step * (i + 1) for i in range(h * HOUR // step)][::-1]
        a = now - h * HOUR
        x = d.total(max(a, 0), now + 1)
        up, dn = x[od.UP], x[od.DN]
        net, gross = up + dn, up - dn
        tilt, vtilt = net / gross if gross else 0.0, x[od.VEGA] / x[od.VGROSS] if x[od.VGROSS] else 0.0
        U = self._usual(h)
        rk, vk = self._rank(U["tilt"], abs(tilt), U["apart"]), self._rank(U["vega"], abs(vtilt), U["apart"])
        level, vlev = self._level(tilt, rk), self._level(vtilt, vk)
        B = d.bars(times, now + 1)
        series, cum = [], 0.0
        for t, b in zip(times, B):
            if b:
                cum += b[0]
            p = self.price_at(min(t + step, now))
            series.append([t, r3(p, 7), r3(b[0]) if b else None, r3(b[1]) if b else None, r3(b[2]) if b else None, r3(cum, 4)])
        big = heapq.nlargest(5, (o for o in d.walk(a, now) if not o["hedged"] and abs(o["delta"]) >= 0.02 * gross), key=lambda o: abs(o["delta"]))
        return {"h": h, "step": step, "net": r3(net, 4), "gross": r3(gross, 4), "up": r3(up, 4), "down": r3(dn, 4), "tilt": round(tilt, 4), "rank": rk, "level": level,
                "dir": 0 if not level else 1 if tilt > 0 else -1, "usualDays": U["days"], "needDays": max(math.ceil(APART * h / 24), math.ceil((100 + h) / 24)), "cover": round(d.coverage(max(a, 0), now), 3), "n": int(x[od.NTR]),
                "prem": [r3(v, 4) for v in x[od.PREM:od.PREM + 4]], "vol": [r3(v, 4) for v in x[od.VOL:od.VOL + 4]], "vega": r3(x[od.VEGA], 4), "vegaTilt": round(vtilt, 4), "vegaRank": vk, "vegaLevel": vlev,
                "blocks": {"net": r3(x[od.BNET]), "gross": r3(x[od.BGROSS])}, "screen": {"net": r3(net - x[od.BNET]), "gross": r3(gross - x[od.BGROSS])},
                "tenors": [r3(v) for v in x[od.TEN:od.TEN + 4]], "hedged": r3(x[od.HEDGED]), "series": series,
                "why": [{"t": o["t"], "title": title(o, now), "delta": r3(o["delta"]), "block": o["block"], "lean": o["lean"], "id": o.get("id")} for o in big],
                "study": self.study()}

    def study(self) -> list:
        """Le flux annonce-t-il la suite ? Mesuré sur les échanges lus par ce terminal ; refait une fois par heure."""
        n = len(self.desk.long)
        key = (max(self.desk.long, default=0), n if n < 60 else n // 30, self.desk.now_ms() // HOUR)
        if self._study[0] != key:
            H = [x[:4] if x else None for x in self._hours()]
            self._study = (key, [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in optstudy.flow(H, w).items()} for w in (4, 24)])
        return self._study[1]

    # ---------- gros paris ----------
    def value(self, o: dict, now: int):
        """(gain ou perte en dollars, terminé) : les options encore vivantes au prix du carnet, les autres à leur prix de règlement. None : inconnu."""
        d, tot, live = self.desk, 0.0, False
        marks = self.memo("marks", lambda: {r["name"]: r for r in d.rows}, 600.0, d.chain_t)
        for g in o["legs"]:
            q = g["dir"] * g["amount"]
            if g["expiry"] <= now:
                s = d.marks.get(g["expiry"])
                if not s:
                    return None, False
                tot += q * (max(0.0, s - g["strike"]) if g["kind"] == "C" else max(0.0, g["strike"] - s))
                continue
            live = True
            r = marks.get(g["name"])
            if r is None or r.get("mark") is None or not r.get("index"):
                return None, False
            tot += q * r["mark"] * r["index"]
        return tot - o["prem"], not live

    def order(self, o: dict, now: int, full: bool = False) -> dict:
        p = ol.payoff(o, self.desk.basis, 41 if full else 25)
        gain, done = self.value(o, now)
        out = {"id": o.get("id"), "t": o["t"], "title": title(o, now), "name": o["name"], "need": need(p["zones"]), "block": o["block"], "hedged": o["hedged"], "liq": o["liq"], "lean": o["lean"],
               "oc": o.get("oc"), "size": o["size"], "prem": r3(o["prem"], 4), "gross": r3(o["gross"], 4), "notional": r3(o["notional"]), "delta": r3(o["delta"]), "vega": r3(o["vega"]), "exp": p["expiry"],
               "index": o["index"], "gain": r3(gain, 4), "done": done, "pay": {"x": p["x"], "y": [r3(y) for y in p["y"]], "zones": p["zones"], "best": r3(p["best"]), "worst": r3(p["worst"]), "openUp": p["openUp"], "openDown": p["openDown"]},
               "legs": [[g["dir"], g["kind"], g["strike"], g["expiry"], g["amount"], round((g["iv"] or 0) * 100, 1), r3(g["prem"])] for g in o["legs"][:8]]}
        return out

    def paris(self, h: int = 24) -> dict:
        h = h if h in RANGES else 24
        return self.memo(("paris", h), lambda: self._paris(h), self._pace())

    def _paris(self, h: int) -> dict:
        d, now = self.desk, self.desk.now_ms()
        a, spot = now - h * HOUR, self.spot()
        count = 0

        def each():
            nonlocal count
            for o in d.walk(a, now):
                count += 1
                yield o
        top = heapq.nlargest(30, each(), key=lambda o: o["gross"])
        cells: dict = {}
        for n, (b, s, _, delta, gross) in d.by_name(a, now + 1).items():
            m = qw.parse_name(n)
            if m and m["expiry"] > now:
                c = cells.setdefault((m["expiry"], m["strike"]), [0.0, 0.0, 0.0, 0.0])
                c[0] += gross
                c[1] += delta
                c[2 if m["kind"] == "C" else 3] += b - s
        px0 = spot or (d.surf.spot if d.surf else 0)
        L = sorted(((v[0], k, v) for k, v in cells.items() if px0 and 0.45 * px0 < k[1] < 2.2 * px0), reverse=True)[:140]
        cone = self.cone() if d.surf and d.surf.ok() else []
        return {"h": h, "spot": r3(spot, 7), "orders": [self.order(o, now) for o in top], "count": count, "cover": round(d.coverage(a, now), 3),
                "map": [[e, k, r3(v[0]), r3(v[1]), r3(v[2]), r3(v[3])] for _, (e, k), v in L], "cone": cone, "path": self.path(a, now), "past": self.bilan()}

    def path(self, a: int, b: int, n: int = 70) -> list:
        """Le prix du Bitcoin de a à b en n points au plus : [heure, plus bas, plus haut, clôture]."""
        s = getattr(self.market(), "store", None)
        L = getattr(s, "m5", None) or []
        if (b - a > 20 * DAY or not L or L[0].t > a) and getattr(s, "h1", None):
            L = s.h1
        i = bisect.bisect_left(_Times(L), a) if L else 0
        L = L[i:] if L else []
        if not L:
            return []
        k = max(1, -(-len(L) // n))
        return [[c[-1].t, min(x.l for x in c), max(x.h for x in c), c[-1].c] for c in (L[j:j + k] for j in range(0, len(L), k))]

    def bilan(self) -> dict | None:
        """Les gros paris des 30 derniers jours gagnent-ils ? Au moins 50 000 $ de prime, tenus depuis au moins un jour. `days` : jours vraiment lus."""
        def make():
            d, now = self.desk, self.desk.now_ms()
            fam: dict = {}
            n = win = 0
            tot = paid = 0.0
            for o in d.walk(now - 30 * DAY, now - DAY):
                if o["gross"] < BIG:
                    continue
                g, _ = self.value(o, now)
                if g is None:
                    continue
                n, win, tot, paid = n + 1, win + (g > 0), tot + g, paid + o["gross"]
                f = fam.setdefault(o["lean"], [0, 0, 0.0])
                f[0] += 1
                f[1] += g > 0
                f[2] += g
            return {"days": max(1, round(30 * d.coverage(now - 30 * DAY, now))), "n": n, "win": win, "gain": r3(tot), "paid": r3(paid), "lean": {k: [v[0], v[1], r3(v[2])] for k, v in fam.items()}} if n >= 5 else None
        return self.memo("bilan", make, 600.0, len(self.desk.long))

    # ---------- niveaux ----------
    def _gamma(self) -> dict:
        d, now = self.desk, self.desk.now_ms()
        with d.lock:
            rows = [r for r in d.rows if r["oi"] > 0 and r["expiry"] > now]
            net = {r["name"]: d.net(r["name"]) for r in rows}
        spot = self.ref()
        if not rows or not spot:
            return {}
        real = gamma_levels([self._sold(r, net) for r in rows], now, spot)
        usual = gamma_levels([(r["strike"], r["expiry"], r["f"], r["iv"], r["oi"] if r["kind"] == "C" else -r["oi"], r["oi"], r["kind"]) for r in rows], now, spot)
        known = d.known()
        return {"spot": spot, "known": known, "measured": known >= KNOWN, "real": real, "usual": usual}

    @staticmethod
    def _sold(r: dict, net: dict) -> tuple:
        """Une option vue de ses vendeurs : l'inverse de la position nette des preneurs, jamais plus que l'intérêt ouvert ; 0 si elle n'est pas connue."""
        q = net[r["name"]]
        return r["strike"], r["expiry"], r["f"], r["iv"], -max(-r["oi"], min(r["oi"], q)) if q is not None else 0.0, r["oi"], r["kind"]

    def gamma(self) -> dict:
        return self.memo("gamma", self._gamma, 30.0, self._near())

    def gex(self) -> dict | None:
        """Le gamma des vendeurs d'options avec leurs positions MESURÉES, pour les trois choix d'échéances de la vue Gamma ; un choix dont moins de 80 % du
        gamma est connu vaut None : le terminal garde alors la convention habituelle (engine/gamma.py)."""
        return self.memo("gex", self._gex, 30.0, self._near())

    def _gex(self) -> dict | None:
        d, now = self.desk, self.desk.now_ms()
        with d.lock:
            rows = [r for r in d.rows if r["oi"] > 0 and r["expiry"] > now]
            net = {r["name"]: d.net(r["name"]) for r in rows}
            w = d._weights()
        spot = self.ref()
        if not rows or not spot:
            return None
        exps = sorted({r["expiry"] for r in rows})
        front = next((e for e in exps if e - now >= FRONT_MIN_MS), exps[0])
        out = {"t": d.chain_t, "known": {}}
        for scope, sel in (("all", rows), ("week", [r for r in rows if r["expiry"] - now <= 7 * DAY]), ("front", [r for r in rows if r["expiry"] == front])):
            tot = sum(w[r["name"]] for r in sel)
            known = sum(w[r["name"]] for r in sel if net[r["name"]] is not None) / tot if tot else 0.0
            out["known"][scope] = round(known, 3)
            L = [self._sold(r, net) for r in sel]
            out[scope] = gex_set(L, gamma_levels(L, now, spot), now, spot, known, front if scope == "front" else None) if known >= KNOWN else None
        return out

    def levels(self) -> dict | None:
        """Niveaux pour le graphique, les confluences et l'assistant : la mesure si elle est prête, sinon la convention (measured : faux)."""
        g = self.gamma()
        if not g:
            return None
        x = g["real"] if g["measured"] else g["usual"]
        return {"measured": g["measured"], "known": round(g["known"], 3), "spot": g["spot"], "total": r3(x["total"]), "flip": r3(x["flip"], 6), "brakes": x["brakes"], "accels": x["accels"], "flows": x["flows"]}

    def niveaux(self) -> dict:
        return self.memo("niveaux", self._niveaux)

    def _niveaux(self) -> dict:
        g = self.gamma()
        if not g:
            return {}
        now, spot = self.desk.now_ms(), g["spot"]
        main = g["real"] if g["measured"] else g["usual"]
        E = [e[0] for e in sorted(main["expiries"], key=lambda e: -abs(e[2]))[:10]]
        ks = sorted({k for (e, k) in main["grid"] if e in E and abs(k / spot - 1) <= 0.16})
        grid = [[e, k, r3(v)] for (e, k), v in main["grid"].items() if e in E and k in ks and v]
        out = {"spot": r3(self.spot() or spot, 7), "known": round(g["known"], 3), "measured": g["measured"], "enough": KNOWN, "grid": {"exp": sorted(E), "k": ks, "cells": grid}}
        for name in ("real", "usual"):
            out[name] = {k: (r3(v, 6) if isinstance(v, float) else v) for k, v in g[name].items() if k not in ("grid", "split")}
        ib = self.f.ibit
        rows = ib.rows(now) if ib else []
        if rows:
            step = 1000.0 if spot > 20_000 else 100.0
            by: dict = {}
            for k, kind, e, oi, vol, iv in rows:
                b = round(k / step) * step
                if abs(b / spot - 1) <= 0.25:
                    s = max(iv, 0.05) * math.sqrt(max((e - now) / (365 * DAY), 1 / 8760))
                    c = by.setdefault(b, [0.0, 0.0, 0.0])
                    c[0 if kind == "C" else 1] += oi
                    c[2] += oi * spot * 0.01 / (SQ * s) * math.exp(-0.5 * ((math.log(spot / k) + 0.5 * s * s) / s) ** 2)
            dk: dict = {}
            for r in self.desk.rows:
                b = round(r["strike"] / step) * step
                if r["oi"] > 0 and abs(b / spot - 1) <= 0.25:
                    c = dk.setdefault(b, [0.0, 0.0])
                    c[0 if r["kind"] == "C" else 1] += r["oi"]
            out["ibit"] = {"t": ib.data["t"], "oi": r3(sum(r[3] for r in rows), 4), "vol": r3(sum(r[4] for r in rows), 4), "deribit": r3(sum(r["oi"] for r in self.desk.rows), 4),
                           "strikes": [[k, r3(v[0]), r3(v[1]), r3(v[2])] for k, v in sorted(by.items())], "deribitStrikes": [[k, r3(v[0]), r3(v[1])] for k, v in sorted(dk.items())]}
        elif ib is not None:
            out["ibitError"] = ib.error or "pas encore lu"
        return out

    # ---------- amplitude ----------
    def cone(self) -> list:
        """[échéance, 10 %, 25 %, 50 %, 75 %, 90 %] : prix sous lequel le Bitcoin finit avec cette probabilité, d'après les options."""
        S, now = self.desk.surf, self.desk.now_ms()
        ts = [now + int(x * DAY) for x in (0.5, 1, 2, 3, 5, 7, 10, 14, 21, 30, 45, 60, 90, 120, 180, 240, 300, 365)]
        return [[t] + [round(S.quantile(p, t)) for p in (0.10, 0.25, 0.50, 0.75, 0.90)] for t in [x for x in ts if x < S.exp[-1]] + [S.exp[-1]]]

    def touch(self, price: float, t: int) -> dict:
        """« Quelles chances de toucher ce prix avant cette date ? » : d'après les options, puis corrigées par ce qui est arrivé depuis 2021."""
        S, now = self.desk.surf, self.desk.now_ms()
        if S is None or not S.ok():
            return {"error": "volatilités pas encore lues"}
        if not (0.05 * S.spot < price < 20 * S.spot) or not (now + HOUR <= t <= now + 400 * DAY):
            return {"error": "prix ou date hors de portée"}
        p, days, up = S.touch(price, t), (t - now) / DAY, price > S.spot
        end = S.above(price, t)
        return {"price": price, "t": t, "days": round(days, 2), "up": up, "touch": round(p, 4), "lived": round(optstudy.lived(p, days, up), 4), "end": round(end if up else 1 - end, 4), "spot": S.spot}

    def amplitude(self) -> dict:
        return self.memo("amplitude", self._amplitude)

    def _amplitude(self) -> dict:
        d, now = self.desk, self.desk.now_ms()
        S = d.surf
        if S is None or not S.ok():
            return {}
        spot = S.spot
        step = next(x for x in (50, 100, 250, 500, 1000, 2000, 2500, 5000, 10000) if x >= spot * 0.018)
        ks = sorted({round(spot * (1 + s * m) / step) * step for m in (0.03, 0.06, 0.10, 0.15, 0.20, 0.30) for s in (-1, 1)} - {round(spot / step) * step})
        dates = [now + int(x * DAY) for x in (1, 3, 7, 14, 30, 90) if now + x * DAY <= S.exp[-1] + 5 * DAY]
        grid = []
        for k in ks:
            row = []
            for t in dates:
                p = S.touch(k, t)
                row.append([round(p, 3), round(optstudy.lived(p, (t - now) / DAY, k > spot), 3)])
            grid.append([k, row])
        t30 = now + 30 * DAY
        iv30 = S.iv(0.0, t30) * 100
        dv = [x[1] for x in self.f.dvol[-366:]]
        cur = dv[-1] if dv else None
        rv = self._realised(30)
        hist = [[h[0], r3(h[4], 4), r3(h[6], 3), r3(h[7], 3)] for h in d.hist[::max(1, len(d.hist) // 200)]] if d.hist else []
        F = ol.fear(S)
        C = od.HIST.index
        live = {k: optstudy.held_live(d.hist, self.price_at, now, n, C(a), C(b)) for k, n, a, b in (("1", 1, "d10", "d90"), ("7", 7, "w10", "w90"))}
        return {"spot": r3(self.spot() or spot, 7), "cone": self.cone(), "path": self.path(now - 30 * DAY, now), "dates": dates, "grid": grid, "iv30": round(iv30, 1),
                "term": [[e, round(S.iv(0.0, e) * 100, 1)] for e in S.exp], "dvol": {"last": cur, "t": self.f.dvol[-1][0], "rank": round(sum(1 for x in dv if x < cur) / len(dv), 3), "n": len(dv), "min": min(dv), "max": max(dv),
                                                                                    "series": [[t, v] for t, v in self.f.dvol[-366:][::3]]} if cur and len(dv) >= 60 else None,
                "real30": r3(rv, 3), "fear": {k: r3(v, 4) for k, v in F.items()}, "hist": hist, "held": {str(k): list(v) for k, v in optstudy.HELD.items()}, "heldLive": live,
                "since": optstudy.SINCE, "until": optstudy.UNTIL,
                "ranges": {str(n): [round(S.quantile(p, now + n * DAY)) for p in (0.10, 0.25, 0.75, 0.90)] for n in (1, 3, 7, 30)}}

    def _realised(self, days: int):
        """Volatilité réelle des derniers jours, en % par an (clôtures d'une heure), à comparer à celle que les options font payer."""
        L = getattr(getattr(self.market(), "store", None), "h1", None) or []
        L = L[-days * 24 - 1:]
        if len(L) < days * 20:
            return None
        v = [math.log(b.c / a.c) for a, b in zip(L, L[1:]) if a.c > 0 and b.c > 0]
        return math.sqrt(sum(x * x for x in v) / len(v) * 8760) * 100

    # ---------- échéances ----------
    def echeances(self) -> dict:
        return self.memo("echeances", self._echeances)

    def _echeances(self) -> dict:
        d, now = self.desk, self.desk.now_ms()
        g = self.gamma()
        if not g:
            return {}
        spot, main = g["spot"], g["real"] if g["measured"] else g["usual"]
        ge = {e[0]: e for e in main["expiries"]}
        gross = sum(e[2] for e in main["expiries"]) or 1.0
        by: dict = {}
        for r in d.rows:
            if r["oi"] > 0 and r["expiry"] > now:
                e = by.setdefault(r["expiry"], {"c": 0.0, "p": 0.0, "k": {}})
                e["c" if r["kind"] == "C" else "p"] += r["oi"]
                c = e["k"].setdefault(r["strike"], [0.0, 0.0])
                c[0 if r["kind"] == "C" else 1] += r["oi"]
        out = []
        for e, x in sorted(by.items()):
            inside = sum(c if k < spot else 0 for k, (c, _) in x["k"].items()) + sum(p if k > spot else 0 for k, (_, p) in x["k"].items())
            out.append({"t": e, "days": round((e - now) / DAY, 2), "calls": r3(x["c"], 4), "puts": r3(x["p"], 4), "usd": r3((x["c"] + x["p"]) * spot, 4), "pain": max_pain({k: tuple(v) for k, v in x["k"].items()}),
                        "share": round(ge[e][2] / gross, 4) if e in ge else 0.0, "gamma": ge[e][1] if e in ge else 0.0, "inside": round(inside / (x["c"] + x["p"]), 3),
                        "top": [[k, r3(v[0]), r3(v[1])] for k, v in sorted(x["k"].items(), key=lambda kv: -sum(kv[1]))[:3]]})
        ib = self.f.ibit
        us: dict = {}
        for k, kind, e, oi, vol, iv in (ib.rows(now) if ib else []):
            c = us.setdefault(e, [0.0, 0.0])
            c[0 if kind == "C" else 1] += oi
        return {"spot": r3(self.spot() or spot, 7), "measured": g["measured"], "list": out, "total": r3(sum(x["usd"] for x in out), 4),
                "ibit": [[e, r3(v[0], 4), r3(v[1], 4)] for e, v in sorted(us.items()) if v[0] + v[1] > 0][:40], "ibitT": ib.data["t"] if ib and ib.data else None,
                "pain": {str(k): list(v) for k, v in optstudy.PAIN.items()}}

    # ---------- sur le graphique ----------
    def candles(self, times: list, end: int) -> dict:
        """Flux d'options de chaque bougie du graphique (ouvertures en ms), en dollars : net, haussier, baissier ; None : rien de lu à cette heure-là.
        La bougie en cours compte dès le premier échange ; avant le premier jour lu, rien n'est inventé."""
        if not times:
            return self._candles(times, end)
        of = (self.desk.stamp, times[0], times[-1], len(times), self.f.past["state"])      # une seule réponse gardée par unité de temps
        return self.memo(("bougies", times[-1] - times[-2] if len(times) > 1 else 0), lambda: self._candles(times, end), 600.0, of)

    def _candles(self, times: list, end: int) -> dict:
        B = self.desk.bars(times, end)
        fine = len(times) > 1 and times[1] - times[0] < HOUR              # le détail plus fin que l'heure n'est gardé que 35 jours
        with self.desk.lock:
            first = min(self.desk.days if fine else self.desk.long, default=None)
            read = [list(x) for x in self.desk.read]
        last = self.desk.last_t()
        out = {"optNet": [], "optUp": [], "optDn": []}
        for i, (t, b) in enumerate(zip(times, B)):
            if b is None and first is not None and t >= first * DAY:       # période lue en entier, sans un seul échange : zéro, pas un trou
                e = times[i + 1] if i + 1 < len(times) else min(end, max(t + 1, last))      # la bougie en cours est lue jusqu'à la dernière lecture, pas jusqu'à cette seconde
                b = [0.0, 0.0, 0.0] if any(x <= t and y >= e - 1 for x, y in read) else None
            for k, j in (("optNet", 0), ("optUp", 1), ("optDn", 2)):
                out[k].append(r3(b[j]) if b else None)
        out.update(optOk=any(x is not None for x in out["optNet"]), optSince=first * DAY if first is not None else None, optPast=self.f.past["state"], optT=self.desk.last_t() or None)
        return out

    def graphe(self) -> dict:
        """Ce que le graphique du Bitcoin dessine par-dessus les bougies : l'éventail des prix attendus et les gros paris des 35 derniers jours."""
        def make():
            d, now = self.desk, self.desk.now_ms()
            S = d.surf
            L = heapq.nlargest(600, (o for o in d.walk(now - od.KEEP_DAYS * DAY, now) if o["gross"] >= MARK), key=lambda o: o["gross"])
            bets = []
            for o in sorted(L, key=lambda o: o["t"]):
                gain, done = self.value(o, now)
                bets.append([o["t"], r3(o["index"], 7), o["lean"], r3(o["gross"]), r3(o["delta"]), title(o, now), max(g["expiry"] for g in o["legs"]), r3(gain), 1 if o["block"] else 0, 1 if done else 0])
            return {"t": d.chain_t or None, "spot": r3(S.spot, 7) if S and S.ok() else None, "cone": self.cone() if S and S.ok() else [], "bets": bets, "min": MARK}
        return self.memo("graphe", make, 60.0)

    # ---------- contrôle ----------
    def volumes(self) -> tuple | None:
        """(volume lu, volume annoncé par Deribit) sur 24 heures, en bitcoins, pour les options du carnet : le même chiffre par deux chemins. None : pas
        encore de quoi comparer. Refait quand les échanges sont lus au moins jusqu'à l'heure du carnet."""
        d = self.desk
        with d.lock:
            t, rows, last = d.chain_t, d.rows, d.last_t()
        if rows and t != self._vol[0] and last >= t and d.coverage(t - DAY, t) > 0.999:
            got = d.by_name(t - DAY, t)
            self._vol = (t, sum(sum(got[r["name"]][:2]) for r in rows if r["name"] in got), sum(r["vol"] for r in rows))
        return self._vol[1:] if d.now_ms() - self._vol[0] < 2 * HOUR else None

    # ---------- relevé de chaque heure ----------
    def record(self) -> bool:
        """Après une lecture du carnet : un relevé par heure (volatilités, prix de la peur, fourchettes, gamma), pour vérifier plus tard."""
        d, now = self.desk, self.desk.now_ms()
        S = d.surf
        if S is None or not S.ok() or (d.hist and now // HOUR <= d.hist[-1][0] // HOUR):
            return False
        g, F = self._gamma(), ol.fear(S)
        q = [S.quantile(p, now + n * DAY) for n in (1, 7) for p in (0.10, 0.25, 0.75, 0.90)]
        oi = [sum(r["oi"] for r in d.rows if r["kind"] == k) for k in "CP"]
        x = g["real"] if g else {}
        with d.lock:
            d.hist.append([now, S.spot, *(S.iv(0.0, now + n * DAY) * 100 for n in (1, 7, 30, 90)), F["rr"], F["ratio"], *oi, x.get("total"), g.get("known"), x.get("flip"), *q])
        return True

    # ---------- résumé (accueil, graphique, assistant, alertes) ----------
    def brief(self) -> dict | None:
        """L'essentiel en quelques nombres, sans rien relire : ce que la page Quant, le graphique et l'assistant affichent."""
        d = self.desk
        if not d.rows and not d.long:
            return None

        def make():
            f, now = self.flux(24), d.now_ms()
            S = d.surf
            out = {"t": now, "flux": {k: f[k] for k in ("h", "net", "gross", "up", "down", "tilt", "rank", "level", "dir", "vega", "vegaLevel", "prem", "why", "cover", "n")}, "levels": self.levels()}
            if S is not None and S.ok():
                out["ranges"] = {str(n): [round(S.quantile(p, now + n * DAY)) for p in (0.10, 0.25, 0.75, 0.90)] for n in (1, 7)}
                out["iv30"] = round(S.iv(0.0, now + 30 * DAY) * 100, 1)
                nxt = [e for e in self.echeances().get("list", []) if e["days"] > 0.02]
                out["next"] = {k: nxt[0][k] for k in ("t", "usd", "share", "pain")} if nxt else None
                big = max(nxt[:12], key=lambda e: e["usd"], default=None)
                out["biggest"] = {k: big[k] for k in ("t", "usd", "share", "pain")} if big else None
            return out
        return self.memo("brief", make, 20.0)


class _Times:
    """Les heures d'une liste de bougies, vues comme une suite triée (bisect sans copie ; bisect n'accepte pas de clé en Python 3.9)."""

    def __init__(self, L):
        self.L = L

    def __len__(self):
        return len(self.L)

    def __getitem__(self, i):
        return self.L[i].t
