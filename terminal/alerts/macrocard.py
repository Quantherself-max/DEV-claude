"""V69 : le bilan macro (semaine ou mois) en une image et quelques lignes, a la place des trois longs messages d'avant.
L'image reprend la page Macro : la jauge du vent macro, les themes qui poussent ou freinent, ce que le bitcoin a fait apres un vent pareil,
les suites possibles, les chiffres sortis et la Fed. Les prochains rendez-vous sont dans la legende, avec leur heure (et dans l'image quand presque
rien n'est sorti). Dessin en Python pur (alerts/dessin.py)."""
from __future__ import annotations
import math
import re
from datetime import datetime

from engine.macroview import SIZE

from .dessin import Toile

BG, PANEL, RAISE, LINE, LINE2 = "#0a0d14", "#10141d", "#171d29", "#232c3e", "#2c3547"
TEXT, TEXT2, MUT = "#e8ebf2", "#b4bdcf", "#8b96ab"
UP, DN, UP_T, DN_T, ACC, AMB, GREY, BRAND = "#14b39c", "#f2415a", "#35d0b4", "#ff7a8a", "#4386f7", "#fbb315", "#4a5468", "#19c37d"
TONE = {1: UP_T, 0: TEXT, -1: DN_T}
JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
MOIS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
BANKS = {"USD": "Fed", "EUR": "BCE (zone euro)", "GBP": "Banque d'Angleterre", "JPY": "Banque du Japon", "CHF": "Banque nationale suisse",
         "CAD": "Banque du Canada", "AUD": "Banque d'Australie", "NZD": "Banque de Nouvelle-Zélande", "CNY": "Banque de Chine"}
SIDE = {1: "favorable", 0: "neutre", -1: "défavorable"}
SCEN = (("favorable", 1, "L'inflation ralentit, l'emploi tient", "hausse aidée"),
        ("inflation", -1, "L'inflation repart", "baisse probable"),
        ("recession", -1, "L'emploi casse", "baisse, puis rebond"))

# chiffres americains montres dans « Sorti cette semaine », du plus important au moins important
OUT = {"FOMC": "Taux de la Fed", "CORE_CPI": "Inflation sous-jacente", "CPI": "Inflation", "CORE_PCE": "Inflation PCE sous-jacente", "NFP": "Créations d'emplois",
       "UNRATE": "Taux de chômage", "GDP": "Croissance (PIB)", "RETAIL": "Ventes au détail", "AHE": "Salaires", "PCE": "Inflation PCE", "PMI": "Activité (PMI)",
       "CORE_PPI": "Prix à la production", "PPI": "Prix à la production", "CLAIMS": "Inscriptions au chômage", "JOLTS": "Offres d'emploi", "ADP": "Emploi privé (ADP)"}
DECIDED = {-1: "baissé", 0: "inchangé", 1: "relevé"}                             # decision de la Fed, face au taux d'avant


# ---------- mots et chiffres ----------
def nb(v, d=0, sign=False) -> str:
    """1234.5 -> « 1 234,5 » (espace fine), avec le vrai signe moins."""
    if v is None:
        return "–"
    if round(abs(v), d) == 0:
        v = 0.0
    s = f"{abs(v):,.{d}f}".replace(",", "\u202f").replace(".", ",")
    return ("−" if v < 0 else "+" if sign and v > 0 else "") + s


def val(s) -> str:
    """Valeur du calendrier en francais : « 0.3% » -> « 0,3 % », « 175K » -> « 175 000 »."""
    s = re.sub(r"(\d+(?:\.\d+)?)K\b", lambda m: nb(float(m.group(1)) * 1000), str(s or "").strip())
    s = re.sub(r"(\d)([MBT])\b", lambda m: m.group(1) + "\u00a0" + {"M": "millions", "B": "milliards", "T": "billions"}[m.group(2)], s)
    s = re.sub(r"(\d)\.(\d)", r"\1,\2", s)
    return re.sub(r"(^|\s|\()-(?=\d)", r"\1−", re.sub(r"(\d)\s*%", "\\1\u00a0%", s))


def ev_name(e) -> str:
    """Nom court d'une annonce : quelle banque centrale, quelle inflation (le meme que dans la page)."""
    if e.get("key") == "CB_OTHER":
        return BANKS.get(e.get("country"), "Banque centrale")
    s = str(e.get("label") or e.get("title") or "").replace(" (inflation préférée de la Fed)", "")
    return re.sub(r"^PCE core", "Inflation PCE sous-jacente", s)


def when(t, hour=False) -> str:
    """Date courte, heure de l'ordinateur : « mer. 23 déc. », « mer. 23 déc. à 14 h 30 »."""
    d = datetime.fromtimestamp(t / 1000)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}" + (f" à {d.hour} h{f' {d.minute:02d}' if d.minute else ''}" if hour else "")


def low(s: str) -> str:
    """Minuscule au debut d'un nom, sauf pour un sigle ou la Fed."""
    return s if s.startswith("Fed") or s[1:2].isupper() else s[:1].lower() + s[1:]


def period(rep, kind) -> str:
    if kind == "month":
        return rep["label"]
    a, b = (datetime.fromtimestamp(x / 1000) for x in (rep["start"] + 43_200_000, rep["end"] - 43_200_000))
    return f"semaine du {a.day}{'' if a.month == b.month else ' ' + MOIS[a.month - 1]} au {b.day} {MOIS[b.month - 1]}"


def fed_of(rep) -> dict:
    return (rep.get("view") or {}).get("fed") or rep.get("fed") or {}


def cuts_words(f) -> tuple:
    """(« 2,2 baisses », « 0,5 de moins cette semaine », sens) : ce que le marche attend de la Fed d'ici un an."""
    c, ch = f.get("cuts"), f.get("cutsChange")
    if c is None:
        return "", "", 0
    few = lambda v: nb(round(abs(v), 1), 0 if round(abs(v), 1) % 1 == 0 else 1)                            # « 1,9 », « 2 »
    big = "aucun changement" if abs(c) < 0.4 else f"{few(c)} {'baisse' if c > 0 else 'hausse'}{'s' if round(abs(c), 1) >= 2 else ''}"
    if ch is None or abs(ch) < 0.1:
        return big, "attente stable", 0
    lab = low(f.get("changeLabel") or "sur la semaine")
    lab = {"sur la semaine": "cette semaine", "depuis le début du mois": "ce mois-ci", "sur le mois": "ce mois-ci"}.get(lab, lab)
    return big, f"{few(ch)} de {'plus' if ch > 0 else 'moins'} {lab}", 1 if ch > 0 else -1


def trigger(s) -> str:
    """Premier signe d'un scenario, en mots : « Inflation sous-jacente mensuelle ≤ 0,2 % (…) — … » -> « inflation sous-jacente de 0,2 % par mois ou moins »."""
    t = re.sub(r"\s*\(.*?\)", "", ((s or {}).get("triggers") or [""])[0].split(" — ")[0]).strip()
    m = re.match(r"(.+?)( mensuelle)?\s*([≤≥])\s*([\d,.]+\s?%?)\s*(.*)$", t)
    if m:
        name, month, sign, v, rest = m.groups()
        t = f"{name} {'de' if month else 'à'} {v.strip()}{' par mois' if month else ''} ou {'moins' if sign == '≤' else 'plus'}{', ' + rest if rest else ''}"
    return low(t)


def agenda(rep, now, n=3, nexts=None) -> list:
    """Prochains rendez-vous qui comptent, un par annonce et par jour, du plus proche au plus lointain. nexts : liste a jour, quand le bilan est deja clos."""
    src = nexts or (rep.get("view") or {}).get("upcoming") or rep.get("upcoming") or rep.get("next") or []
    out, seen = [], set()
    for big in (True, False):
        for e in sorted(src, key=lambda e: (e["t"], -(e.get("w") or 0))):
            k, slot = (ev_name(e), e["t"] // 86_400_000), (e["t"] // 86_400_000, e.get("country"))
            if e["t"] <= now or k in seen or (big and not ((e.get("impact") or 0) >= 3 or (e.get("w") or 0) >= 0.7)) or any(s == slot for s in (x[1] for x in out)):
                continue
            seen.add(k)
            out.append((e, slot))
        if len(out) >= n:
            break
    return sorted((e for e, _ in out[:n]), key=lambda e: e["t"])


def expected_rate(e):
    """Taux attendu avant une decision de la Fed (haut de la fourchette), ou None si le calendrier ne le donne pas."""
    q = re.findall(r"\d+(?:\.\d+)?", str(e.get("forecast") or ""))
    return float(q[-1]) if q else None


def cuts_effect(e) -> float:
    """Effet d'un chiffre sur les baisses de taux attendues, en surprises habituelles : au-dessus de zero, il les rapproche (inflation plus froide,
    emploi ou activite plus faibles que prevu) ; en dessous, il les eloigne. Une decision de la Fed se compare aussi a ce qui etait attendu : une
    baisse prevue n'est pas une surprise, une baisse prevue qui ne vient pas en est une (e["dir"], lui, la compare au taux d'avant)."""
    k, z = e["key"], e.get("z")
    if k == "FOMC" and expected_rate(e) is not None:
        return max(-3.0, min(3.0, round((expected_rate(e) - e["actual"]["value"]) * 8, 2)))         # un quart de point : deux surprises habituelles
    if z is None:
        turn = -1 if k in ("UNRATE", "CLAIMS") else 1
        z = turn * (e["surprise"] / SIZE[k] if k in SIZE and e.get("surprise") is not None else e["dir"] * (2 if k == "FOMC" else 1))
    return max(-3.0, min(3.0, -z)) if e["dir"] else 0.0


def published(rep, n=5) -> list:
    """Chiffres sortis pendant le bilan : [(nom, sorti, attendu, effet sur les baisses de taux)], le dernier de chaque annonce, du plus important au moins important."""
    last = {}
    for e in rep.get("events") or []:
        k, a = e.get("key"), (e.get("actual") or {}).get("text")
        if k not in OUT or e.get("country") != "USD" or not a or e.get("dir") is None:
            continue
        rank = (e["t"], "m/m" in str(e.get("title")).lower())                    # le meme jour, la variation sur un mois (celle que le marche regarde)
        if OUT[k] not in last or rank > last[OUT[k]][0]:
            last[OUT[k]] = (rank, list(OUT).index(k), e)
    short = lambda v: re.sub(r"\u00a0(m)illions|\u00a0(m)illiards", lambda m: "\u00a0" + ("M" if m.group(1) else "Md"), val(v))
    full = lambda name, e: f"{name} {DECIDED[e['dir']]}" if e["key"] == "FOMC" and e.get("previous") else name
    return [(full(name, e), short(e["actual"]["text"]), short(e["forecast"]) if e.get("forecast") not in (None, "", "-") else "", cuts_effect(e))
            for name, (_, _, e) in sorted(last.items(), key=lambda q: q[1][1])][:n]


def decision_words(rows) -> str:
    """La decision de la Fed tombee pendant le bilan : « taux baissé à 3,75 %, comme prévu » ; rien s'il n'y en a pas eu."""
    r = next((r for r in rows if r[0].startswith(OUT["FOMC"] + " ")), None)
    return f"taux {r[0].split()[-1]} à {r[1]}" + (", comme prévu" if r[2] and not r[3] else "") if r else ""


def surprise_words(rows) -> str:
    """La plus grosse surprise du bilan, en une phrase ; rien si tout est sorti a peu pres comme prevu."""
    big = max((r for r in rows if r[2]), key=lambda r: abs(r[3]), default=None)
    if not big or abs(big[3]) < 0.5:
        return ""
    return f"{low(big[0])} à {big[1]} au lieu de {big[2]}, ce qui {'rapproche' if big[3] > 0 else 'éloigne'} en principe les baisses de taux."


def measured(rep) -> bool:
    """La mesure « et le Bitcoin, 3 mois plus tard » est-elle prete ? Pas tout de suite apres un demarrage : elle attend l'historique du bitcoin."""
    imp = rep.get("impact") or {}
    return bool(imp.get("price") and len(imp.get("past") or []) > 9)


def reading(imp) -> str:
    """La mesure de moyen terme en une phrase honnete."""
    if not imp:
        return ""
    w, a = imp["weeks"][12].get("hit"), imp["all"][12].get("hit")
    if imp.get("thin") or w is None:
        return "Vent trop rare pour être mesuré." if a is None else f"Vent trop rare pour être mesuré. D'habitude, le Bitcoin était plus haut 3 mois plus tard dans {nb(a)} % des cas."
    return (f"Après un vent {SIDE[imp['side']]}, le Bitcoin était plus haut 3 mois plus tard dans {nb(w)} % des cas"
            + (", comme d'habitude." if abs(w - a) < 3 else f", contre {nb(a)} % d'habitude."))


# ---------- image ----------
def wind_pos(s) -> float:
    """Score du vent -> position sur la jauge (-100 a 100) : ses cinq cases suivent les seuils du moteur (0,75 et 2), comme dans la page."""
    a = abs(s)
    p = a / 0.75 * 19 if a < 0.75 else 21 + (a - 0.75) / 1.25 * 38 if a < 2 else min(98, 61 + (a - 2) / 3 * 37)
    return math.copysign(p, s) if s else 0.0


def _gauge(T, cx, cy, r, pos) -> None:
    cols = (DN, "#a8505f", GREY, "#3a8d83", UP)
    on = min(4, int((pos / 100 + 1) / 2 * 5))
    for i, c in enumerate(cols):
        a0, a1 = math.pi * (1 - i / 5) - (0.02 if i else 0), math.pi * (1 - (i + 1) / 5) + (0.02 if i < 4 else 0)
        T.arc(cx, cy, r, 36 if i == on else 24, a0, a1, c, 1.0 if i == on else 0.45)
    a = math.pi * (1 - (pos / 100 + 1) / 2)
    P = [(cx + math.cos(b) * q, cy - math.sin(b) * q) for b, q in ((a, r - 38), (a + math.pi / 2, 13), (a - math.pi / 2, 13))]
    T.fill([P], "#eef1f7")
    T.circle(cx, cy, 17, "#eef1f7")
    T.circle(cx, cy, 7, PANEL)


def _wind(T, rep, y, h) -> None:
    v, P = rep["verdict"], rep["verdict"].get("parts") or []
    side = 1 if v["score"] >= 0.75 else -1 if v["score"] <= -0.75 else 0
    T.card(36, y, 492, h, PANEL, {1: "#1c5a53", -1: "#6b2a37", 0: LINE}[side])
    T.text(66, y + 52, "Vent macro", 31, TEXT2, True)
    _gauge(T, 282, y + 260, 160, wind_pos(v["score"]))
    T.text(122, y + 300, "mauvais", 26, MUT, anchor="m")
    T.text(442, y + 300, "bon", 26, MUT, anchor="m")
    T.text(282, y + 360, v["label"][:1].upper() + v["label"][1:], 46, TONE[side], True, "m")
    T.card(552, y, 492, h, PANEL, LINE)
    T.text(842, y + 52, "freine", 27, DN_T, True, "l")
    T.text(1014, y + 52, "aide", 27, UP_T, True, "r")
    T.text(582, y + 52, "Par thème", 31, TEXT2, True)
    step = (h - 88) / max(1, len(P))
    for i, p in enumerate(P):
        yy, s = y + 72 + step * (i + 0.5), max(-1.0, min(1.0, p.get("score") or 0))
        T.text(582, yy + 10, p["title"], 30, TEXT if s else TEXT2)
        T.rect(842, yy - 10, 172, 20, "#1b2230", 6)
        if s:
            T.rect(928 if s > 0 else 928 + 86 * s, yy - 10, 86 * abs(s), 20, UP if s > 0 else DN, 5)
        T.rect(927, yy - 14, 2, 28, "#66728a")


def _cone(T, rep, y, h) -> None:
    imp = rep.get("impact")
    T.card(36, y, 1008, h, PANEL, LINE)
    T.text(66, y + 58, "Et le Bitcoin, dans 3 mois ?", 37, TEXT, True)
    if not measured(rep):
        T.text(66, y + 108, "Pas encore mesuré : l'historique du Bitcoin n'est pas chargé.", 30, MUT)
        return
    word, c = {"net": ("écart net", "#2fd06a"), "hasard": ("proche du hasard", AMB)}.get(imp["verdict"], ("peu de cas", AMB))
    T.text(1014, y + 56, word, 30, c, True, "r")
    for i, t in enumerate(T.wrap(reading(imp), 30, False, 948, 2)):
        T.text(66, y + 104 + i * 40, t, 30, TEXT2)
    past, W, px0 = imp["past"], [w for w in (imp["all"] if imp.get("thin") else imp["weeks"]) if w.get("p50") is not None], imp["price"]
    x0, x1, top, bot = 66, 912, y + 172, y + h - 226
    t0, tn = past[0][0], past[-1][0] + W[-1]["h"] * 604_800_000
    X = lambda t: x0 + (t - t0) / (tn - t0) * (x1 - x0)
    F = {k: [(X(past[-1][0]), px0)] + [(X(past[-1][0] + w["h"] * 604_800_000), px0 * (1 + w[k] / 100)) for w in W] for k in ("p10", "p25", "p50", "p75", "p90")}
    vals = [p for _, p in past] + [v for k in ("p10", "p90") for _, v in F[k]]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.05
    lo, hi = lo - pad, hi + pad
    Y = lambda v: top + (hi - v) / (hi - lo) * (bot - top)
    unit = 10 ** math.floor(math.log10((hi - lo) / 3))
    step = next(k * unit for k in (1, 2, 5, 10, 20) if (hi - lo) / (k * unit) <= 4)
    g = math.ceil(lo / step) * step
    while g < hi:
        T.rect(x0, Y(g), x1 - x0, 1.5, "#1d2536")
        T.text(1014, Y(g) + 9, nb(g), 26, MUT, anchor="r")
        g += step
    for a, b, op in (("p10", "p90", 0.2), ("p25", "p75", 0.36)):
        T.fill([[(x, Y(v)) for x, v in F[b]] + [(x, Y(v)) for x, v in reversed(F[a])]], ACC, op)
    T.line([(X(t), Y(p)) for t, p in past], 4, "#d3d8e3")
    T.line([(x, Y(v)) for x, v in F["p50"]], 4.5, "#8ab8ff", dash=(16, 10))
    xn = X(past[-1][0])
    T.line([(xn, top), (xn, bot)], 2, "#66728a", dash=(5, 7))
    T.circle(xn, Y(px0), 11, PANEL)
    T.circle(xn, Y(px0), 8, "#ffffff")
    T.text(xn, bot + 34, "aujourd'hui" if rep.get("current") else "fin du bilan", 26, TEXT2, anchor="m")
    T.text(x0, bot + 34, "il y a 3 mois", 26, MUT)
    T.text(x1, bot + 34, "dans 3 mois", 26, MUT, anchor="r")
    for i, (k, name) in enumerate(((0, "Dans 1 semaine"), (3, "Dans 1 mois"), (12, "Dans 3 mois"))):
        w, a, xx = (imp["all"] if imp.get("thin") else imp["weeks"])[k], imp["all"][k], 66 + i * 322
        T.rect(xx, bot + 58, 304, 146, RAISE, 14)
        if w.get("hit") is None:
            continue
        T.text(xx + 20, bot + 93, name, 26, TEXT2)
        e = T.text(xx + 20, bot + 147, f"{nb(w['hit'])} %", 48, TEXT, True)
        T.text(e + 12, bot + 146, "de hausses", 25, TEXT2)
        T.text(xx + 20, bot + 186, f"d'habitude {nb(a['hit'])} %", 25, MUT)


def _scen(T, scen, y, h) -> None:
    T.card(36, y, 1008, h, PANEL, LINE)
    T.text(66, y + 56, "Ce qui peut tout changer", 37, TEXT, True)
    T.text(1014, y + 54, "et le signe qui l'annonce", 26, MUT, anchor="r")
    by = {s["key"]: s for s in scen or []}
    rows = [r for r in SCEN if r[0] in by]
    if not rows:
        T.text(540, y + h / 2 + 10, "Scénarios pas encore prêts.", 30, MUT, anchor="m")
    H = (h - 96) / 3
    for i, (key, sgn, name, eff) in enumerate(rows):
        yy = y + 80 + i * H
        T.rect(66, yy, 948, H - 12, RAISE, 14)
        m, c = yy + (H - 12) / 2, UP_T if sgn > 0 else DN_T
        T.circle(110, m, 27, UP if sgn > 0 else DN, 0.2)
        T.tri(110, m, 27, sgn > 0, c)
        T.text(156, m - 8, name, 31, TEXT, True)
        T.text(994, m - 8, eff, 29, c, True, "r")
        t = trigger(by[key])
        t = t[:1].upper() + t[1:]
        z = next((q for q in (26, 25, 24) if T.width(t, q) <= 842), 24)
        T.text(156, m + 28, T.fit(t, z, False, 842), z, TEXT2)


def _out(T, rows, kind, y, h) -> None:
    T.card(36, y, 1008, h, PANEL, LINE)
    T.text(66, y + 56, "Sorti ce mois-ci" if kind == "month" else "Sorti cette semaine", 37, TEXT, True)
    T.text(1014, y + 54, "effet sur les baisses de taux", 26, MUT, anchor="r")
    T.text(590, y + 102, "sorti", 26, MUT, anchor="r")
    T.text(732, y + 102, "attendu", 26, MUT, anchor="r")
    T.text(778, y + 102, "freine", 27, DN_T, True)
    T.text(1014, y + 102, "aide", 27, UP_T, True, "r")
    for i, (name, got, exp, eff) in enumerate(rows):
        yy, s = y + 150 + i * 46, max(-1.0, min(1.0, eff / 2))
        T.text(66, yy, T.fit(name, 30, False, 504 - T.width(got, 30, True)), 30, TEXT)
        T.text(590, yy, got, 30, TEXT, True, "r")
        T.text(732, yy, exp or "–", 28, MUT, anchor="r")
        T.rect(778, yy - 20, 236, 20, "#1b2230", 6)
        if abs(eff) >= 0.05:
            w = max(10, 118 * abs(s))
            T.rect(896 if s > 0 else 896 - w, yy - 20, w, 20, UP if s > 0 else DN, 5)
        T.rect(895, yy - 24, 2, 28, "#66728a")


def _mini(T, x, y, w, h, vals, color) -> tuple:
    """Petite courbe sans axe ; rend la position de ses points."""
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    P = [(x + w * i / (len(vals) - 1), y + (hi - v) / (hi - lo) * h) for i, v in enumerate(vals)]
    T.fill([P + [(x + w, y + h + 14), (x, y + h + 14)]], color, (0.3, 0.0))
    T.line(P, 4, color)
    T.circle(*P[-1], 10, PANEL)
    T.circle(*P[-1], 7, color)
    return P


def _tag(T, P, i, x, s, color, bold=False) -> None:
    """Chiffre d'un bout de courbe (i = 0 : a gauche, -1 : a droite), au-dessus ou en dessous du point, du cote ou la courbe ne passe pas."""
    w = T.width(s, 25, bold)
    x0, x1 = (x, x + w) if i == 0 else (x - w, x)
    dots = [(a[0] + (b[0] - a[0]) * k / 20, a[1] + (b[1] - a[1]) * k / 20) for a, b in zip(P, P[1:]) for k in range(21)]
    crossed = lambda t: sum(1 for x, y in dots if x0 - 3 <= x <= x1 + 3 and t - 24 <= y <= t + 6)
    up, down = P[i][1] - 18, P[i][1] + 38
    near = P[1 if i == 0 else -2][1] < P[i][1]                                  # a egalite : du cote oppose a la courbe
    y = down if (crossed(down), not near) < (crossed(up), near) else up
    if crossed(y):                                                              # elle passe des deux cotes : un fond derriere le chiffre
        T.rect(x0 - 5, y - 24, w + 10, 32, PANEL, 6)
    T.text(x0, y, s, 25, color, bold)


def _fed(T, rep, month, y, h) -> None:
    f = fed_of(rep)
    big, ch, sgn = cuts_words(f)
    rec = ((month or {}).get("medium") or {}).get("recession") or []
    T.card(36, y, 492, h, PANEL, LINE)
    T.text(66, y + 52, "La Fed, d'ici un an", 31, TEXT2, True)
    T.text(66, y + 116, big or "pas encore lu", next((z for z in (48, 40, 32, 27) if T.width(big, z, True) < 250), 24), TEXT, True)
    if big and "changement" not in big:
        T.text(66, y + 152, f"de taux attendue{'s' if big.endswith('s') else ''}", 27, TEXT2)
    for i, t in enumerate(T.wrap(ch, 26, True, 250, 2)):
        T.text(66, y + 192 + i * 32, t, 26, TONE[sgn] if sgn else MUT, bool(sgn))
    path = [q["r"] for q in f.get("path") or [] if q.get("r") is not None]
    if len(path) > 1:
        P = _mini(T, 356, y + 112, 130, h - 188, path, "#d28e05")
        _tag(T, P, 0, 348, f"{nb(path[0], 1)} %", TEXT2)
        _tag(T, P, -1, 504, f"{nb(path[-1], 1)} %", TEXT, True)
    T.card(552, y, 492, h, PANEL, LINE)
    T.text(582, y + 52, "Risque de récession", 31, TEXT2, True)
    if not rec:
        T.text(582, y + 130, "pas encore lu", 30, MUT)
        return
    p, d = rec[-1]["prob"], rec[-1]["prob"] - rec[-4]["prob"] if len(rec) > 3 else 0
    T.text(582, y + 122, f"{nb(p)} %", 58, TEXT, True)
    T.text(582, y + 158, "dans les 12 mois", 27, TEXT2)
    word, c = ("faible", UP_T) if p < 20 else ("à surveiller", AMB) if p < 40 else ("élevé", DN_T)
    T.text(582, y + 198, word, 28, c, True)
    if abs(d) >= 1:
        T.text(582, y + 230, f"{nb(d, 0, True)} points en 3 mois", 25, MUT)
    if len(rec) > 1:
        _mini(T, 842, y + 96, 160, h - 176, [z["prob"] for z in rec], "#e76624")
        T.text(1012, y + h - 26, f"sur {len(rec)} mois", 24, MUT, anchor="r")


def _agenda(T, E, y, h) -> None:
    T.card(36, y, 1008, h, PANEL, LINE)
    T.text(66, y + 54, "À surveiller", 31, TEXT2, True)
    if any(e.get("forecast") not in (None, "", "-") for e in E):
        T.text(1014, y + 52, "attendu", 26, MUT, anchor="r")
    for i, e in enumerate(E):
        yy, q = y + 104 + i * 48, val(e["forecast"]) if e.get("forecast") not in (None, "", "-") else ""
        T.text(66, yy, when(e["t"]), 29, "#86b3ff", True)
        T.text(268, yy, T.fit(ev_name(e), 30, False, 730 - T.width(q, 30, True)), 30, TEXT)
        T.text(1014, yy, q, 30, TEXT, True, "r")
    if not E:
        T.text(66, y + 106, "Aucune grosse annonce connue pour l'instant.", 29, MUT)


def image(rep: dict, kind: str = "week", month: dict | None = None, now: int | None = None, nexts: list | None = None) -> bytes:
    """Le bilan en PNG (1080 pixels de large, textes lisibles sur un telephone). month : analyse du mois, pour les suites possibles et le risque
    de recession du bilan hebdomadaire ; nexts : annonces a venir a jour, quand le bilan est deja clos."""
    month = rep if kind == "month" else month
    E = agenda(rep, now or rep.get("built") or rep["end"], 3, nexts)
    P = published(rep)
    rows = [(_wind, (rep,), 396), (_cone, (rep,), 668 if measured(rep) else 142), (_scen, ((month or {}).get("scenarios"),), 372), (_fed, (rep, month), 262)]
    if P:
        rows.insert(3, (_out, (P, kind), 128 + 46 * len(P)))
    if len(P) < 2 and (E or rep.get("current")):     # sinon l'image serait trop longue : les dates sont dans la legende (un ancien bilan n'en a plus)
        rows.append((_agenda, (E,), 86 + 48 * max(1, len(E))))
    T = Toile(1080, 112 + sum(r[2] + 18 for r in rows) + 44, BG)
    for i, hh in enumerate((20, 36, 27)):
        T.rect(38 + i * 15, 76 - hh, 10, hh, BRAND, 3)
    T.text(96, 76, "Bilan macro", 47, TEXT, True)
    T.text(1042, 74, period(rep, kind), 32, TEXT2, anchor="r")
    y = 112
    for fn, a, h in rows:
        fn(T, *a, y, h)
        y += h + 18
    imp = rep.get("impact") or {}
    T.text(540, T.h - 24, (f"Mesuré sur {imp['of']} semaines depuis {imp['from'][-4:]}. " if imp.get("of") else "") + "Un décor, pas un signal d'achat.", 25, MUT, anchor="m")
    return T.png()


# ---------- legende (Telegram : 1 024 caracteres au plus) ----------
def caption(rep: dict, kind: str = "week", month: dict | None = None, now: int | None = None, nexts: list | None = None) -> str:
    month = rep if kind == "month" else month
    v, P = rep["verdict"], rep["verdict"].get("parts") or []
    names = lambda s: ", ".join(low(p["title"]) for p in P if (p.get("score") or 0) * s > 0)
    mark = "🟢" if v["score"] >= 0.75 else "🔴" if v["score"] <= -0.75 else "⚪"
    L = [f"📊 Bilan macro, {period(rep, kind)}", "", f"{mark} Vent {v['label']}" + (f". Pousse : {names(1)}" if names(1) else "") + (f". Freine : {names(-1)}" if names(-1) else "") + "."]
    rows = published(rep)
    sup, dec = surprise_words(rows), decision_words(rows)
    if sup:
        L.append("📌 Surprise : " + sup)
    r = reading(rep.get("impact"))
    if r:
        L.append("₿ " + r)
    big, ch, _ = cuts_words(fed_of(rep))
    if big:
        big += " attendu" if "changement" in big else " de taux attendues" if big.endswith("s") else " de taux attendue"
        big += " d'ici un an" + (f" ({ch})" if ch else "")
    if big or dec:
        L.append("🏦 Fed : " + " ; ".join(q for q in (dec, big) if q) + ".")
    by = {s["key"]: s for s in (month or {}).get("scenarios") or []}
    if "favorable" in by and "inflation" in by:
        L += ["", f"▲ Bon signe : {trigger(by['favorable'])}.", f"▼ Mauvais signe : {trigger(by['inflation'])}."]
    E = agenda(rep, now or rep.get("built") or rep["end"], 3, nexts)
    if E:
        L += ["", "📅 À surveiller :"] + [f"• {when(e['t'], True)} : {low(ev_name(e))}" + (f" (attendu {val(e['forecast'])})" if e.get("forecast") not in (None, "", "-") else "") for e in E]
    return "\n".join(L)[:1020]
