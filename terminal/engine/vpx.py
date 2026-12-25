"""Volume profiles choisis (V4) : profils glissants (N derniers jours), depuis une date, ou sur une periode
calendaire (jour / semaine / mois / trimestre / annee, courante ou precedente). Chaque profil donne POC, VAH,
VAL et HVN : ce sont des niveaux supplementaires pour les confluences, en plus des profils automatiques
(jour, semaine, mois, annee courants et precedents).

« Selon la timeframe » : le choix « auto » prend trois fenetres glissantes adaptees a l'echelle du graphique
(5 min -> 3, 7, 14 jours ; 1 h -> 30, 90, 180 jours ; 1 j -> 1, 2 et 4 ans...)."""
from __future__ import annotations
from bisect import bisect_left
from datetime import datetime, timedelta, timezone

from . import sessionvp, vap, vp

DAY = 86_400_000
HOUR = 3_600_000
PERIODS = {"day": "jour", "week": "semaine", "month": "mois", "quarter": "trimestre", "year": "année"}
AUTO_BY_TF = {"1m": (1, 3, 7), "3m": (2, 5, 10), "1w": (730, 1460, 2920), "1M": (1460, 2920, 4380), "5m": (3, 7, 14), "15m": (7, 14, 30), "1h": (30, 90, 180), "4h": (90, 180, 365), "1d": (365, 730, 1460)}
MAX_SPECS = 8
MAX_ANCHORS = 6
MAX_DAYS = 7300                                            # V70 : profil glissant de 20 ans au plus (avant : 2 500 jours)
FIRST_DATE = datetime(2010, 7, 17, tzinfo=timezone.utc)    # V70 : première cotation du bitcoin (historique livré avec le terminal)
BACK_MAX = {"day": 400, "week": 900, "month": 240, "quarter": 80, "year": 20}


def _utc(ms):
    return datetime.fromtimestamp(ms / 1000.0, timezone.utc)


def _ms(dt):
    return int(dt.timestamp() * 1000)


def normalize_specs(raw) -> list[dict]:
    """Valide une liste de specs venant de l'interface. Leve ValueError avec un message lisible."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("liste de volume profiles vide ou invalide")
    if len(raw) > MAX_SPECS:
        raise ValueError(f"{MAX_SPECS} volume profiles au maximum")
    out, seen = [], set()
    for s in raw:
        if not isinstance(s, dict):
            raise ValueError("volume profile invalide")
        kind = s.get("kind")
        if kind == "auto":
            spec = {"kind": "auto"}
        elif kind == "rolling":
            days = int(float(s.get("days", 0)))
            if not 1 <= days <= MAX_DAYS:
                raise ValueError(f"durée du profil glissant : entre 1 et {MAX_DAYS} jours")
            spec = {"kind": "rolling", "days": days}
        elif kind == "since":
            try:
                d = datetime.strptime(str(s.get("date", "")), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                raise ValueError("date invalide (AAAA-MM-JJ attendu)")
            if d < FIRST_DATE or d > datetime.now(timezone.utc):
                raise ValueError("date hors limites : l'historique commence le 17/07/2010")
            spec = {"kind": "since", "date": d.strftime("%Y-%m-%d")}
        elif kind == "period":
            per, back = s.get("period"), int(float(s.get("back", 0)))
            if per not in PERIODS or not 0 <= back <= BACK_MAX[per]:
                raise ValueError("période invalide")
            spec = {"kind": "period", "period": per, "back": back}
        else:
            raise ValueError("type de volume profile inconnu")
        key = tuple(sorted(spec.items()))
        if key not in seen:
            seen.add(key)
            out.append(spec)
    return out


def normalize_anchors(raw) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ANCHORS:
        raise ValueError(f"{MAX_ANCHORS} dates d'ancrage au maximum")
    out = []
    for a in raw:
        try:
            d = datetime.strptime(str(a), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError("date d'ancrage invalide (AAAA-MM-JJ attendu)")
        if d < datetime(2017, 1, 1, tzinfo=timezone.utc) or d > datetime.now(timezone.utc):
            raise ValueError("date d'ancrage hors limites")
        s = d.strftime("%Y-%m-%d")
        if s not in out:
            out.append(s)
    return out


def period_bounds(period: str, back: int, now_ms: int):
    """(debut, fin) en ms de la periode calendaire UTC courante (back=0) ou de la back-ieme precedente."""
    t = _utc(now_ms)
    if period == "day":
        s = t.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=back)
        e = s + timedelta(days=1)
    elif period == "week":
        s = t.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=t.weekday() + 7 * back)
        e = s + timedelta(days=7)
    elif period == "month":
        m = t.year * 12 + t.month - 1 - back
        s = datetime(m // 12, m % 12 + 1, 1, tzinfo=timezone.utc)
        n = m + 1
        e = datetime(n // 12, n % 12 + 1, 1, tzinfo=timezone.utc)
    elif period == "quarter":
        q = t.year * 4 + (t.month - 1) // 3 - back
        s = datetime(q // 4, (q % 4) * 3 + 1, 1, tzinfo=timezone.utc)
        n = q + 1
        e = datetime(n // 4, (n % 4) * 3 + 1, 1, tzinfo=timezone.utc)
    else:
        y = t.year - back
        s, e = datetime(y, 1, 1, tzinfo=timezone.utc), datetime(y + 1, 1, 1, tzinfo=timezone.utc)
    return _ms(s), _ms(e)


def _days_label(n):
    return f"{n // 365} an{'s' if n >= 730 else ''}" if n >= 365 and n % 365 == 0 else f"{n}j"


def resolve(specs, tf: str, now_ms: int):
    """Specs -> fenetres [{id, label, kind, start, end}] ; les fenetres glissantes se terminent a l'heure ronde courante."""
    now = now_ms - now_ms % HOUR
    wins, seen = [], set()

    def add(w):
        if w["id"] not in seen:
            seen.add(w["id"])
            wins.append(w)

    for s in specs:
        k = s["kind"]
        if k == "auto":
            for n in AUTO_BY_TF.get(tf, AUTO_BY_TF["1h"]):
                add({"id": f"r{n}", "label": f"VP {_days_label(n)}", "kind": "rolling", "start": now - n * DAY, "end": now + HOUR, "auto": True})
        elif k == "rolling":
            n = s["days"]
            add({"id": f"r{n}", "label": f"VP {_days_label(n)}", "kind": "rolling", "start": now - n * DAY, "end": now + HOUR})
        elif k == "since":
            st = _ms(datetime.strptime(s["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc))
            lab = "VP tout l'historique" if s["date"] <= "2010-07-17" else f"VP depuis {s['date'][8:]}/{s['date'][5:7]}/{s['date'][2:4]}"
            add({"id": f"s{s['date']}", "label": lab, "kind": "since", "start": st, "end": now + HOUR})
        else:
            st, en = period_bounds(s["period"], s["back"], now_ms)
            nm = PERIODS[s["period"]]
            add({"id": f"{s['period']}{s['back']}", "label": f"VP {nm}" + (f" -{s['back']}" if s["back"] else ""), "kind": "period",
                 "start": st, "end": min(en, now + HOUR)})
    return wins


FINE_DAYS = 45             # V70 : jusque-là, chaque bougie est rangée au prix près ; au-delà, on additionne des journées sur la grille de 0,03 %


def build(candles, start: int, end: int, hvn_n: int = 2, fp=None, span: int | None = None, past: dict | None = None, unit: float | None = None):
    """Profil des bougies dont l'ouverture est dans [start, end). Renvoie None si trop peu de donnees.
    V23 : `fp` (empreinte des transactions) remplace la repartition uniforme de chaque bougie qu'elle couvre entierement (volume au prix pres) ;
    « exact » = part du volume qui en vient. V70 : `past` {numéro du jour : engine/vap.Day} : journées entières dont le volume à chaque prix est
    déjà connu (résumé de la journée), à la place de leurs bougies.
    V70 : lignes de même hauteur en DOLLARS, au pas rond, comme TradingView et comme les profils de séance du terminal. Avant, elles étaient égales
    en pourcentage : une ligne à 90 000 $ était deux fois plus haute qu'à 45 000 $ et ramassait deux fois plus de volume, donc le POC de 90 jours
    pouvait tomber à 83 700 $ quand TradingView donne 47 500 $. V72 : lignes fines (la page les regroupe), `unit` : pas de cotation."""
    times = [k.t for k in candles]
    i0, i1 = bisect_left(times, start), bisect_left(times, end)
    sel = [k for k in candles[i0:i1] if k.v > 0]
    if len(sel) < 3:
        return None
    if span is None:
        span = min((b.t - a.t for a, b in zip(sel, sel[1:]) if b.t > a.t), default=3_600_000)
    n = len(sel)
    if sel[-1].t - sel[0].t <= FINE_DAYS * DAY:
        r = sessionvp.build(sel, developing=False, fp=fp, span=span, past=past, unit=unit)
        exact = r["exact"]
    else:
        p = vp.Profile()
        ex_v, done = 0.0, None
        for k in sel:
            x = past.get(k.t // DAY) if past else None
            if x is not None:
                if x.d != done:
                    x.add_profile(p)
                    done = x.d
                ex_v += k.v if x.x else 0.0
            elif fp is not None and fp.complete(k.t, k.t + span):
                fp.add_profile(k.t, k.t + span, p)
                ex_v += k.v
            else:
                p.add(k.l, k.h, k.v)
        r = vap.profile(vap.of_profile(p), unit=unit)
        exact = round(ex_v / max(1e-12, sum(k.v for k in sel)), 4)
    step = r["step"]
    return {**sessionvp.levels_of(r, hvn_n), "pocZone": r["pocZone"], "rows": r["rows"], "step": step, "bars": n, "volume": r["volume"], "buyShare": r["buyShare"],
            "t0": sel[0].t, "t1": sel[-1].t + 1, "exact": exact}
