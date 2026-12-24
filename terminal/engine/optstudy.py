"""Ce que les options annoncent, et ce qui est vraiment arrivé (V71).

1. Mesures faites une fois, livrées avec le terminal (période, nombre de cas et méthode écrits à côté de chaque chiffre) :
   HELD   la fourchette annoncée par l'indice de volatilité de Deribit contre le prix réel, 2 098 jours du 25 mars 2021 au 22 décembre 2026 ;
   CALIB  chances annoncées de TOUCHER un prix contre fréquence réelle, sur les mêmes jours (bougies d'une heure, plus haut et plus bas) ;
   PAIN   le « max pain » de 38 vraies échéances (novembre et décembre 2026) : attire-t-il le prix ?
2. Mesures faites sur ce PC, avec les échanges que TON terminal a lus : le flux d'options annonce-t-il la suite ? (flow)
Une mesure sans assez de cas répond « pas encore », jamais un chiffre au hasard."""
from __future__ import annotations
import bisect
import math

HOUR = 3_600_000
SINCE, UNTIL = "2021-03-25", "2026-12-22"
# horizon en jours -> (départs, périodes séparées, fin dans la fourchette de 68 %, fin dans celle de 80 %, mouvement réel / annoncé : médiane), en %
HELD = {1: (2098, 2098, 80.3, 87.7, 72), 7: (2092, 299, 78.1, 86.6, 80), 30: (2069, 69, 71.1, 79.6, 84)}
CALIB_P = (0.05, 0.10, 0.20, 0.30, 0.50, 0.70, 0.85, 0.95)
# horizon en jours -> pour chaque chance annoncée ci-dessus : (touché en haut, touché en bas), en % des 2 070 à 2 098 départs
CALIB = {1: ((4.7, 5.5), (6.9, 8.5), (12.5, 14.6), (19.3, 21.4), (36.8, 37.2), (58.7, 58.4), (80.1, 79.9), (94.2, 94.2)),
         3: ((3.9, 5.6), (7.0, 8.6), (13.0, 14.6), (20.4, 22.6), (39.1, 39.1), (62.5, 61.3), (81.0, 79.9), (94.8, 94.5)),
         7: ((5.1, 6.8), (7.1, 9.1), (13.1, 15.3), (20.7, 22.1), (40.0, 39.8), (63.1, 62.2), (82.3, 80.6), (93.6, 93.3)),
         14: ((5.6, 8.2), (8.4, 11.5), (14.1, 16.6), (21.4, 23.4), (41.2, 39.4), (65.4, 61.8), (83.2, 80.9), (94.2, 93.3)),
         30: ((7.0, 8.6), (9.6, 12.7), (15.9, 18.8), (23.5, 25.2), (44.2, 40.1), (68.8, 62.2), (84.3, 80.1), (94.6, 93.0))}
# heures avant l'échéance -> le prix s'est rapproché du max pain : (fois, sur)
PAIN = {24: (19, 38), 6: (20, 38), 2: (21, 38)}


def lived(p: float, days: float, up: bool) -> float:
    """Fréquence réelle d'une chance annoncée p de toucher un prix (au-dessus : up) en `days` jours : lecture de CALIB, entre ses points. Au-delà de
    30 jours, la dernière mesure est gardée."""
    hs = sorted(CALIB)
    d = min(max(days, hs[0]), hs[-1])
    i = min(max(1, bisect.bisect_left(hs, d)), len(hs) - 1)
    a, b = hs[i - 1], hs[i]
    w = (math.log(d) - math.log(a)) / (math.log(b) - math.log(a))

    def at(h):
        xs, ys = (0.0, *CALIB_P, 1.0), (0.0, *(c[0 if up else 1] / 100.0 for c in CALIB[h]), 1.0)
        j = min(max(1, bisect.bisect_left(xs, p)), len(xs) - 1)
        return ys[j - 1] + (ys[j] - ys[j - 1]) * (p - xs[j - 1]) / (xs[j] - xs[j - 1])
    return min(1.0, max(0.0, at(a) + (at(b) - at(a)) * w))


def held_live(hist: list, price_at, now: int, days: int, lo: int, hi: int) -> dict | None:
    """Fourchettes que TON terminal a relevées (une par heure) : combien ont tenu ? hist : relevés [heure, prix, ...], lo et hi : colonnes des bornes."""
    n = ok = 0
    first = None
    for h in hist:
        end = h[0] + days * 24 * HOUR
        if end > now or h[lo] is None or h[hi] is None or h[lo] != h[lo] or h[hi] != h[hi]:
            continue
        p = price_at(end)
        if not p:
            continue
        first = first or h[0]
        n += 1
        ok += h[lo] <= p <= h[hi]
    span = (now - first) / (24 * HOUR) / days if first else 0
    return {"n": n, "ok": ok, "apart": int(span), "since": first} if n and span >= 5 else None


def flow(hours: list, window: int = 24, min_days: float = 14.0) -> dict:
    """Le flux annonce-t-il la suite ? hours : [(heure ms, flux net, flux brut, prix)] à la suite, une par heure, None dans une case manquante.
    À chaque heure : le penchant des `window` dernières heures (net / brut), puis ce que le prix a fait pendant les `window` suivantes. Seuls les
    penchants marqués (le tiers le plus fort) comptent : hit = part des fois où le prix a suivi.
    Ce que donnerait le hasard (lo, hi) : les mêmes flux, face à des prix décalés dans le temps, des centaines de fois. Deux heures voisines se
    ressemblent ; ce décalage garde leur ressemblance, alors que les compter comme autant de preuves séparées ferait voir des signaux partout
    (vérifié sur 600 séries tirées au sort)."""
    n = len(hours)
    H = [h if h and h[2] and h[3] else None for h in hours]
    net, gross, holes = [0.0], [0.0], [0]
    for h in H:
        net.append(net[-1] + (h[1] if h else 0.0))
        gross.append(gross[-1] + (h[2] if h else 0.0))
        holes.append(holes[-1] + (0 if h else 1))
    S, R, B = [], [], []
    for i in range(window, n - window):
        g = gross[i] - gross[i - window]
        if g <= 0 or holes[i + window] - holes[i - window] > window // 6 or H[i - 1] is None or H[i + window - 1] is None or H[i - window] is None:
            continue
        S.append((net[i] - net[i - window]) / g)
        R.append(H[i + window - 1][3] > H[i - 1][3])
        B.append(H[i - 1][3] > H[i - window][3])
    m = len(S)
    out = {"window": window, "days": round(m / 24.0, 1), "need": min_days, "ready": m / 24.0 >= min_days}
    if not out["ready"]:
        return out
    cut = sorted(abs(x) for x in S)[int(m * 2 / 3)]
    strong = [(i, S[i] > 0) for i in range(m) if abs(S[i]) >= cut]

    def rate(col, k=0):
        return sum(1 for i, up in strong if col[(i + k) % m] == up) / len(strong)
    lo_k, hi_k = window, m - window
    null = sorted(rate(R, k) for k in range(lo_k, hi_k, max(1, (hi_k - lo_k) // 400)))
    hit, lo, hi = rate(R), null[int(0.025 * len(null))], null[min(len(null) - 1, int(0.975 * len(null)))]
    out.update(cut=cut, n=len(strong), apart=max(1, round(len(strong) / window)), hit=hit, lo=lo, hi=hi, follow=rate(B),
               verdict="annonce" if hit > hi and hit > 0.5 else "inverse" if hit < lo and hit < 0.5 else "rien")
    return out
