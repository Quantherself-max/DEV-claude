"""V74 · « Est-ce que ça marche ? » : les zones de squeeze (engine/coinces.py) jugées sur ce que le prix a fait APRÈS.

Hyperliquid ne donne pas le passé des positions : rien ne peut être rejoué en arrière. Le terminal note donc les zones une fois par heure, puis regarde
ce que le prix fait, et compte. Trois questions, chacune posée contre pile ou face :

  zone      la zone attire-t-elle le prix ? Le prix touche-t-il la zone avant le prix situé à la même distance de l'autre côté ? (hasard : 1 fois sur 2)
  annonce   la même question, seulement quand le terminal annonçait un squeeze de ce côté (au moins deux signes sur trois).
  suite     une fois dans la zone, le mouvement s'emballe-t-il ? Depuis la zone, le prix avance-t-il encore avant de revenir d'autant ? (1 fois sur 2)

Rien n'est compté deux fois : tant qu'une zone n'est pas jugée, les relevés suivants du même côté n'ouvrent pas de nouveau cas. Les cryptos bougent
ensemble : dix cas nés le même jour ne valent pas dix preuves, la marge d'erreur en tient compte. Elle est large exprès (99 %) : on regarde ce chiffre
souvent, et à force de regarder on finit toujours par tomber sur un hasard favorable.
Module pur (aucune lecture, aucune horloge)."""
from __future__ import annotations

import math

M5, DAY = 300_000, 86_400_000
MIN_D = 0.004                                    # zone à moins de 0,4 % du prix : déjà dedans, rien à attendre
MAX_DAYS = 14                                    # au-delà, ni l'un ni l'autre : le cas est fermé sans réponse
RUN_MIN = 0.01                                   # « le mouvement continue » : la largeur de la zone, au moins 1 % du prix
NEED, NEED_DAYS = 40, 20                         # pas de réponse avant 40 cas nés au moins 20 jours différents
Z = 2.576                                        # marge à 99 %
KINDS = ("zone", "annonce", "suite")


def snap(d: dict):
    """Ce qu'on garde d'une lecture (engine/coinces.read) : [prix, côté annoncé, zone des vendeurs, zone des acheteurs], ou None si elle ne permet pas
    de conclure. Une zone : [début, fin, dollars, part des stops] ; 0 : aucune."""
    if not d.get("ready") or not d.get("enough"):
        return None

    def zone(k):
        f = d["exits"][k]["first"]
        return [float(f"{f['near']:.7g}"), float(f"{f['far']:.7g}"), round(f["usd"]), round(f["stop"], 2)] if f else 0
    return [float(f"{d['price']:.7g}"), d["signs"]["side"], zone("short"), zone("long")]


def wanted(coin: str, s: list) -> list:
    """Cas que ce relevé peut ouvrir : [(genre, sens, début, fin)]. Sens : 1, la zone est au-dessus du prix (vendeurs forcés de racheter)."""
    px, side, up, dn = s
    out = []
    for z, w in ((up, 1), (dn, -1)):
        if z and w * (z[0] / px - 1.0) >= MIN_D:
            out.append(("zone", w, z[0], z[1]))
            if side == -w:                                                # vendeurs annoncés en danger (-1) : la zone est au-dessus (1)
                out.append(("annonce", w, z[0], z[1]))
    return out


def key(coin: str, kind: str, way: int) -> str:
    return f"{coin}|{kind}|{way}"


def open_case(coin: str, kind: str, way: int, near: float, far: float, px: float, t: int):
    """Cas neuf au prix `px` de l'instant `t`, ou None si le prix est déjà trop près de la zone. but : prix qui dit oui ; non : à la même distance,
    de l'autre côté (même rapport de prix, pour que pile ou face reste exact)."""
    if way * (near / px - 1.0) < MIN_D:
        return None
    return {"c": coin, "k": kind, "w": way, "t": int(t), "p": px, "yes": near, "no": px * px / near, "far": far, "seen": int(t)}


def run_case(c: dict, px: float, t: int) -> dict:
    """La suite d'une zone touchée : depuis le prix `px`, encore la largeur de la zone (1 % au moins) dans le même sens, ou autant dans l'autre."""
    d = 1.0 + max(RUN_MIN, abs(c["far"] / c["yes"] - 1.0))
    return {"c": c["c"], "k": "suite", "w": c["w"], "t": int(t), "p": px, "yes": px * d if c["w"] > 0 else px / d, "no": px / d if c["w"] > 0 else px * d, "far": 0, "seen": int(t)}


def walk(c: dict, bars) -> tuple:
    """Fait avancer un cas sur des bougies [(ouverture en ms, haut, bas, clôture)] de 5 minutes finies. Rend (réponse, heure, clôture) : 1 oui, 0 non, -1 les deux
    prix dans la même bougie (on ne sait pas lequel d'abord), None toujours en cours, -2 trop vieux."""
    up = c["w"] > 0
    for t, h, l, x in bars:
        if t < c["seen"]:
            continue
        if t >= c["t"] + MAX_DAYS * DAY:
            return -2, t, x
        y = h >= c["yes"] if up else l <= c["yes"]
        n = l <= c["no"] if up else h >= c["no"]
        c["seen"] = t + M5
        if y or n:
            return (-1 if y and n else 1 if y else 0), t + M5, x
    return None, None, None


def rate(rows) -> dict:
    """Bilan de cas jugés [(jour, réponse 0 ou 1)] : part de oui, marge à 99 %, nombre de jours. La marge s'élargit quand les cas d'un même jour disent tous
    la même chose (ils ne sont alors qu'une seule preuve)."""
    n = len(rows)
    if not n:
        return {"n": 0, "days": 0, "p": None, "lo": None, "hi": None, "say": "tot"}
    p, by = sum(r for _, r in rows) / n, {}
    for d, r in rows:
        by.setdefault(d, []).append(r - p)
    spread = p * (1 - p)
    deff = max(1.0, sum(sum(v) ** 2 for v in by.values()) / (n * spread)) if spread > 0 else max(len(v) for v in by.values())
    m = n / deff
    a, b, w = p + Z * Z / (2 * m), 1 + Z * Z / m, Z * math.sqrt(spread / m + Z * Z / (4 * m * m))      # intervalle de Wilson
    lo, hi = (a - w) / b, (a + w) / b
    early = n < NEED or len(by) < NEED_DAYS
    return {"n": n, "days": len(by), "p": p, "lo": lo, "hi": hi, "say": "tot" if early else "oui" if lo > 0.5 else "non" if hi < 0.5 else "pareil"}


def bilan(cases, coin: str = "") -> dict:
    """{genre: bilan} des cas fermés [{"c", "k", "w", "t", "r"}] ; `coin` : une seule crypto."""
    out = {}
    for k in KINDS:
        R = [x for x in cases if x["k"] == k and (not coin or x["c"] == coin)]
        out[k] = {**rate([(x["t"] // DAY, x["r"]) for x in R if x["r"] in (0, 1)]), "lost": sum(1 for x in R if x["r"] < 0)}
    return out


def left_days(b: dict, days: float):
    """Jours qu'il manque avant de pouvoir répondre, au rythme observé depuis `days` jours ; None : pas encore de rythme."""
    if b["say"] != "tot":
        return 0
    if days < 1 or b["n"] < 3:
        return None
    return max(1, math.ceil(max((NEED - b["n"]) * days / b["n"], (NEED_DAYS - b["days"]) * days / b["days"])))
