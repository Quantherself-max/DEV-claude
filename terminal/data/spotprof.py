"""V67 : profils de volume du COMPTANT (Binance), avec les mêmes outils que ceux des perpétuels, et leurs niveaux clés comparés.

Mêmes calculs que les profils des perpétuels (engine/sessionvp.build) : volume par prix le long du trajet probable de chaque bougie,
remplacé AU PRIX PRÈS par l'empreinte des transactions exactes du comptant là où elle existe (data/trades.TradeSync du marché spot,
gardée sur TERMINAL_SIZEFLOW_DAYS jours, 14 par défaut), part acheteuse (volume acheteur agressif des bougies du comptant), POC, VAH,
VAL, HVN, LVN, POC évolutifs. Périodes : jour, semaine, mois, trimestre, mois précédent, année, année précédente (bornes UTC
identiques à celles des perpétuels). « Tout l'historique » reste à l'historique long (data/longhist.py) : le comptant n'est gardé que depuis l'an dernier.
Bougies du comptant lues sur l'API publique de Binance (/api/v3/klines) : 5 minutes sur 5 semaines, 1 heure depuis le 1er janvier de
l'année précédente, une fois, puis seulement la fin toutes les minutes. Lecture en tâche de fond : la page n'attend jamais le réseau.
POC vierges du comptant : jours (10 derniers) et semaines (6 dernières) dont le POC n'a pas été retraversé depuis, comparés à ceux des
perpétuels. Comparaison des niveaux : engine/spotvp."""
from __future__ import annotations
import threading
import time
from bisect import bisect_left

from engine import sessionvp, spotvp, vpx
from .store import REREAD

M5, H1, DAY = 300_000, 3_600_000, 86_400_000
KINDS = {"D": ("day", 0, 100), "W": ("week", 0, 100), "M": ("month", 0, 100), "Q": ("quarter", 0, 150), "PM": ("month", 1, 120),
         "Y": ("year", 0, 200), "PY": ("year", 1, 200)}
LABELS = {"D": "jour (depuis 00 h UTC)", "W": "semaine (depuis lundi 00 h UTC)", "M": "mois en cours", "Q": "trimestre en cours",
          "PM": "mois précédent", "Y": "année en cours", "PY": "année précédente"}
M5_DAYS = 35
REFRESH_S = 60.0
NAKED = {"D": ("day", 10), "W": ("week", 6)}


def _bi(rows, t):
    return bisect_left([k.t for k in rows], t) if rows else 0


class SpotProfiles:
    """Profils du comptant d'une paire. `candles(intervalle, debut_ms, fin_ms)` : bougies spot (data.binance.spot_candles) ;
    `fp()` : empreinte exacte du comptant (ou None) ; `perp(kind)` : profil des perpétuels de la même période ; `perp_naked(kind)` :
    POC vierges des perpétuels ; `price()` : dernier prix."""

    def __init__(self, symbol: str, candles, fp=lambda: None, perp=lambda k: None, perp_naked=lambda k: [], price=lambda: None,
                 now_ms=None, autostart: bool = True):
        self.symbol = symbol.upper()
        self.candles, self.fp, self.perp, self.perp_naked, self.price = candles, fp, perp, perp_naked, price
        self.now_ms = now_ms or (lambda: int(time.time() * 1000))
        self.autostart = autostart
        self.m5: list = []
        self.h1: list = []
        self.lock = threading.RLock()
        self.busy = False
        self.at = 0.0
        self.error = None
        self.cache: dict = {}
        self.memo: dict = {}

    @staticmethod
    def fp_sig(fp, unit: int):
        """Signature de la couverture de l'empreinte (comme les perpétuels) : change quand elle grandit, au plus une fois par `unit`."""
        if fp is None:
            return None
        with fp.lock:
            cov = fp.cov
            return (len(cov), cov[0][0] if cov else 0, cov[-1][1] // unit if cov else 0)

    # ---------- bougies ----------
    def _merge(self, rows: list, new: list) -> list:
        if not new:
            return rows
        if not rows:
            return list(new)
        t0 = new[0].t
        keep = rows[:_bi(rows, t0)]
        return keep + list(new)

    def refresh(self) -> None:
        now = self.now_ms()
        try:
            m5_from = min(vpx.period_bounds("month", 0, now)[0], now - M5_DAYS * DAY)
            h1_from = vpx.period_bounds("year", 1, now)[0]
            with self.lock:
                m5_last = self.m5[-min(REREAD, len(self.m5))].t if self.m5 and self.m5[0].t <= m5_from + DAY else None
                h1_last = self.h1[-min(REREAD, len(self.h1))].t if self.h1 and self.h1[0].t <= h1_from + DAY else None
            m5 = self.candles("5m", m5_last if m5_last is not None else m5_from, now)
            h1 = self.candles("1h", h1_last if h1_last is not None else h1_from, now)
            with self.lock:
                self.m5 = [k for k in (self._merge(self.m5, m5) if m5_last is not None else list(m5)) if k.t >= m5_from - DAY]
                self.h1 = [k for k in (self._merge(self.h1, h1) if h1_last is not None else list(h1)) if k.t >= h1_from]
                self.error = None
        except Exception as e:                                   # comptant injoignable : la page le dit, le reste continue
            with self.lock:
                self.error = f"{type(e).__name__}: {str(e)[:140]}"
        finally:
            with self.lock:
                self.at = time.time()

    def _kick(self) -> None:
        if self.busy:
            return
        self.busy = True

        def run():
            try:
                self.refresh()
            finally:
                self.busy = False
        if self.autostart:
            threading.Thread(target=run, name=f"spotprof-{self.symbol}", daemon=True).start()
        else:
            run()

    # ---------- profils ----------
    def _bounds(self, kind: str, now: int):
        per, back, rows = KINDS[kind]
        s, e = vpx.period_bounds(per, back, now)
        return s, min(e, now + M5), rows

    def profile(self, kind: str, now: int | None = None):
        now = self.now_ms() if now is None else now
        s, e, rows_n = self._bounds(kind, now)
        label = LABELS[kind]
        with self.lock:
            m5, h1 = self.m5, self.h1
        use_m5 = kind in ("D", "W", "M") and m5 and m5[0].t <= s
        src = m5 if use_m5 else h1
        if not src:
            return None
        if kind == "D" and len([k for k in m5 if k.t >= s]) < 24:   # moins de 2 h de séance : la veille aussi (comme les perpétuels)
            s -= DAY
            label = "depuis hier 00 h UTC (la séance du jour vient de commencer)"
        bars = src[_bi(src, s):_bi(src, e)]
        if len(bars) < 2:
            return None
        fp = self.fp()
        last = bars[-1]
        sig = self.fp_sig(fp, M5 if use_m5 else H1)
        key = (kind, s, e, len(bars), last.t, last.v, last.c, sig)
        hit = self.cache.get(kind)
        if hit and hit[0] == key:
            return hit[1]
        if len(self.memo) > 24:                                  # périodes passées : leur cumul ne sert plus
            self.memo.clear()
        memo = self.memo.setdefault((kind, s, bool(use_m5)), {})      # cumul des bougies fermées gardé d'un appel à l'autre
        res = sessionvp.build(bars, target_rows=rows_n, developing=kind in ("D", "W", "M"), fp=fp, span=M5 if use_m5 else H1, now=now,
                              memo=memo, memo_sig=sig)
        if res is not None:
            res.update(kind=kind, label=label + " · comptant Binance", start=s, end=min(e, now), source="5 min" if use_m5 else "1 h", market="spot")
        self.cache[kind] = (key, res)
        return res

    def naked(self, kind: str, now: int | None = None) -> list:
        """POC vierges du comptant : périodes passées dont le POC n'a jamais été retraversé (bougies 1 h fermées du comptant)."""
        now = self.now_ms() if now is None else now
        per, n = NAKED[kind]
        with self.lock:
            m5, h1 = self.m5, self.h1
        fp = self.fp()
        closed = [k for k in h1 if k.t + H1 <= now]
        out = []
        for back in range(2, n + 2):                             # la période juste terminée est le POC « précédent », pas un POC vierge
            s, e = vpx.period_bounds(per, back, now)
            src, span = (m5, M5) if kind == "D" and m5 and m5[0].t <= s else (h1, H1)
            bars = src[_bi(src, s):_bi(src, e)]
            if len(bars) < 3:
                continue
            r = sessionvp.build(bars, target_rows=100, developing=False, fp=fp, span=span, now=now)
            if r and r.get("poc") is not None:
                out.append({"poc": r["poc"], "t_start": s, "t_end": e, "kind": kind, "back": back})
        return spotvp.naked(out, lambda t: closed[_bi(closed, t):])

    # ---------- photo pour la page ----------
    def snapshot(self, kinds) -> dict:
        if time.time() - self.at >= REFRESH_S:
            self._kick()
        now = self.now_ms()
        with self.lock:
            have = bool(self.m5 or self.h1)
            err = self.error
        if not have:
            return {"ready": False, "symbol": self.symbol, "error": err, "loading": self.busy}
        try:
            px = self.price()
        except Exception:
            px = None
        profiles, compare, zones = {}, {}, {}
        for k in kinds:
            if k not in KINDS:
                continue
            p = self.profile(k, now)
            profiles[k] = p
            try:
                q = self.perp(k)
            except Exception:
                q = None
            if p and q:
                compare[k] = spotvp.compare(p, q, px)
                zones[k] = spotvp.heavy_zones(p, q)
        nk = {}
        for k in ("D", "W"):
            sp = self.naked(k, now)
            try:
                pp = list(self.perp_naked(k) or [])
            except Exception:
                pp = []
            if px:                                               # trop loin du prix pour compter (comme les niveaux des perpétuels)
                sp = [x for x in sp if abs(x["poc"] / px - 1) <= 0.15]
                pp = [y for y in pp if y.get("poc") and abs(y["poc"] / px - 1) <= 0.15]
            tol = (px or (sp[0]["poc"] if sp else 0)) * 0.001
            for x in sp:
                x["perpToo"] = any(abs(y.get("poc", 0) - x["poc"]) <= tol for y in pp)
            nk[k] = {"spot": sp, "perpOnly": [{"poc": y["poc"], "t_end": y.get("t_end")} for y in pp
                                              if not any(abs(y.get("poc", 0) - x["poc"]) <= tol for x in sp)]}
        fp = self.fp()
        return {"ready": True, "symbol": self.symbol, "profiles": profiles, "compare": compare, "zones": zones, "naked": nk, "price": px,
                "error": err, "exactDays": getattr(fp, "days", None) if fp is not None else None, "notKinds": [k for k in kinds if k not in KINDS]}
