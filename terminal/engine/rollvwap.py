"""V59 : VWAP glissants sur N jours (7, 30, 90, 180, 365), pour la vue TPO (comme l'indicateur « Rolling VWAPs » de TradingView).

Chaque bougie d'une heure compte pour son volume au prix typique (plus haut + plus bas + clôture) / 3, ou à son prix moyen exact quand le
montant échangé en dollars est connu (q / v). Le VWAP glissant d'un jour est la moyenne pondérée des N jours qui finissent ce jour-là (le jour
en cours compris, en direct). Une valeur par jour UTC : la ligne est en escalier, comme sur TradingView. Rien n'est rendu pour une fenêtre
plus longue que l'historique disponible (pas de VWAP « 365 jours » calculé sur 200 jours). Module pur, bibliothèque standard."""
from __future__ import annotations
from bisect import bisect_left

DAY = 86_400_000
WINDOWS = (7, 30, 90, 180, 365)


def daily_sums(bars) -> tuple:
    """(jours UTC croissants, somme prix x volume, somme volume) des bougies, jour par jour."""
    days, pv, vv = [], [], []
    for k in bars:
        v = k.v or 0.0
        if v <= 0:
            continue
        q = getattr(k, "q", 0.0) or 0.0
        px = q / v if q > 0 else (k.h + k.l + k.c) / 3
        d = k.t - k.t % DAY
        if not days or days[-1] != d:
            days.append(d)
            pv.append(0.0)
            vv.append(0.0)
        pv[-1] += px * v
        vv[-1] += v
    return days, pv, vv


def rolling(bars, since_ms: int, windows=WINDOWS) -> dict:
    """{"7": [[début du jour (ms), vwap], ...], ...} pour les jours à partir de since_ms (le jour qui le contient compris)."""
    days, pv, vv = daily_sums(bars)
    out = {str(n): [] for n in windows}
    if not days:
        return out
    cpv, cvv = [0.0], [0.0]                                      # sommes cumulées : une fenêtre se lit en deux soustractions
    for a, b in zip(pv, vv):
        cpv.append(cpv[-1] + a)
        cvv.append(cvv[-1] + b)
    first = days[0]
    i0 = bisect_left(days, since_ms - since_ms % DAY)
    for n in windows:
        pts = out[str(n)]
        for i in range(i0, len(days)):
            d0 = days[i] - (n - 1) * DAY
            if d0 < first:                                       # historique trop court pour cette fenêtre
                continue
            j = bisect_left(days, d0)
            v = cvv[i + 1] - cvv[j]
            if v > 0:
                pts.append([days[i], round((cpv[i + 1] - cpv[j]) / v, 10)])
    return out
