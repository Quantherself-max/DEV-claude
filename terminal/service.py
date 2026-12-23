"""Service de marche : relie les donnees, les moteurs (niveaux, poches, confluences, probabilites) et
fabrique l'etat JSON envoye a l'interface et aux alertes."""
from __future__ import annotations
import base64
import hashlib
import json
import math
import threading
import time
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone
from pathlib import Path

from config import Config, ROOT
from data import reports as reports_mod
from data.store import DataStore, H1, M5, DAY, OI_DAYS
from engine.atr import CALENDAR, INTERVAL_MS, avg_price, resample, resample_cal, rma_atr
from engine import bias as bias_engine
from engine import cvd as cvd_engine
from engine import fine, liqsweep, pocketrank, rollvwap, sessionvp
from engine import absorption as absorb_engine
from engine import tpo as tpo_engine
from engine import tpostudy
from engine import zoneprec
from engine import dominance as dominance_engine
from engine import macro as macro_engine
from engine import macromonth, macroview, macroweek
from engine import signals as signals_engine
from engine import flowstrat
from engine import sigtest
from engine import synth as synth_engine
from engine import trend as trend_engine
from engine import vpx, vwapx
from engine import lecture as lecture_engine
from engine import gamma as gamma_engine
from engine import squeeze as squeeze_engine
from engine import swingavwap, vwapstrat
from engine.confluence import Level, find_zones, grade as confluence_grade
from engine.liquidity import LiqEngine
from engine.periods import AnchoredVWAP, KINDS, NakedPocs, PeriodTracker
from engine.stats import atr_series, reach_prob, reach_table, reaction_stats, round_step, sweep_outcomes

TFS = ("1m", "3m", "5m", "15m", "1h", "4h", "1d", "1w", "1M")       # V36 : 1 minute, semaine et mois en plus ; V54 : 3 minutes
ALERT_TFS = ("5m", "15m", "1h", "4h", "1d")                    # unités possibles pour les alertes (inchangées)
NAMES = {"D": "d", "W": "w", "M": "m", "Y": "y"}
PREV_HL = {"D": ("PDH", "PDL"), "W": ("PWH", "PWL"), "M": ("PMH", "PML"), "Y": ("PYH", "PYL")}
BASELINE = "Hasard (témoin)"
SWEEP_FAMILY = "Poches balayées (OI)"
HOUR_MS = 3_600_000
AUTO_NOTE = {tf: list(v) for tf, v in vpx.AUTO_BY_TF.items()}


def family_of(lv: Level):
    """Famille statistique d'un niveau (None si non mesuree dans l'historique)."""
    n, k = lv.name, lv.kind
    if k == "vwap":
        return "VWAP" if n[0] in "dwm" else None
    if k == "band":
        return "Bandes VWAP 2σ" if n[0] in "dwm" else None
    if k == "open":
        return "Opens" if n[0] in "dwm" else None
    if k == "hl":
        return {"PD": "Haut/bas veille", "PW": "Haut/bas semaine préc.", "PM": "Haut/bas mois préc."}.get(n[:2])
    if k == "vp" and n.startswith("p") and n[1] in "dwm":
        return "POC précédent" if n.endswith("POC") else "VAH/VAL précédent" if n[-3:] in ("VAH", "VAL") else None
    if k == "npoc":
        return "POC nus"
    if k == "round":
        return "Nombres ronds"
    if k == "liq":
        return None if (lv.extra.get("pool") or {}).get("src") else SWEEP_FAMILY      # poche visible dans le prix : pas de famille OI
    return None


def pct(a, b):
    return (a / b - 1.0) * 100.0 if a is not None and b else None


def bisect_left_t(candles, t_ms):
    """Index de la premiere bougie dont l'ouverture est >= t_ms."""
    lo, hi = 0, len(candles)
    while lo < hi:
        mid = (lo + hi) // 2
        if candles[mid].t < t_ms:
            lo = mid + 1
        else:
            hi = mid
    return lo


CHART_BARS = {"1d": 3000, "1w": 3000, "1M": 3000}  # V33 : bougies envoyées au graphique : tout l'historique en journalier (depuis 2019 pour le BTC), 1 500 ailleurs
CHART_DEFAULT = 1500       # (250 jours en 4 heures, 2 mois en 1 heure, 15 jours en 15 minutes, 5 jours en 5 minutes)


def chart_bars(tf: str) -> int:
    return CHART_BARS.get(tf, CHART_DEFAULT)

class Market:
    def __init__(self, source, symbol: str, cfg: Config):
        self.symbol, self.cfg, self.source = symbol, cfg, source
        self.store = DataStore(source, symbol, cfg.anchor_ms, cfg.history_years,
                               cfg.data_dir if getattr(source, 'name', '') == 'binance' else None)
        self.trackers = {k: PeriodTracker(k) for k in KINDS}
        self.avwap = AnchoredVWAP(cfg.anchor_ms)
        self.naked = {"D": NakedPocs(30), "W": NakedPocs(12)}
        self.liq = LiqEngine()
        self.rank_error = None       # derniere erreur du classement des poches (V14), affichee dans « liquidity.rankError »
        self._sess = {}              # profils de la seance / semaine / mois (V15, V17) : periode -> (cle, resultat)
        self._tpo_cache = {}         # seances TPO terminees (V17)
        self.absorb_study: dict = {}  # V21 : mesure des absorptions par unite de temps (rapport de l'outil, sinon calcul du terminal)
        self._fed_h1 = -1
        self._fed_m5 = -1
        self._liq_due: list = []     # V68 : bougies 5 min fermees dont l'interet ouvert n'est pas encore publie : (bougie, niveaux eteints)
        self.ready = False
        self.feed = None             # flux temps reel (prix exact, vraies liquidations), optionnel
        self.trades = None           # V23 : transactions exactes (data/trades.py), empreinte au prix pres ; None sans Binance
        self.stats = None            # probabilites mesurees (calculees en tache de fond)
        self.reach = None
        self.stats_at = 0.0
        self.vp_cfg = {"specs": [{"kind": "auto"}], "anchors": []}      # volume profiles choisis + ancrages VWAP (partages)
        self._vp_cache: dict = {}
        self._ser_cache: dict = {}
        self.bias = None             # biais statistique valide hors echantillon (calcule en tache de fond)
        self.bias_fund: list = []
        self._atr_cache = (0, [])
        self.sigval = None            # rejeu historique des idees (structure seule), calcule en tache de fond
        self._avs: dict[int, AnchoredVWAP] = {}      # VWAP ancrees supplementaires (dates choisies + extremes automatiques)
        self._sw_cache = (None, [])
        self._fvp: dict = {}                    # profils de volume fins (bougies 5 min) : (type de periode, debut, derniere bougie) -> niveaux
        self._pl = (None, None)                 # poches visibles dans le prix : (nombre de bougies 1 h, PriceLiquidity)
        self._psw_cache = (None, [])

    @property
    def fp(self):
        """V23 : empreinte exacte des transactions (engine/footprint.py), None tant qu'elle n'existe pas (ou sans Binance)."""
        return self.trades.fp if self.trades is not None else None

    def fp_sig(self, unit: int = H1):
        """Signature de la couverture de l'empreinte (change quand elle grandit, au plus une fois par `unit`) : cle des caches des profils."""
        fp = self.fp
        if fp is None:
            return None
        with fp.lock:
            cov = fp.cov
            return (len(cov), cov[0][0] if cov else 0, cov[-1][1] // unit if cov else 0)

    def vwap_exact(self, start: int, acc=None):
        """(VWAP, ecart-type, exact) de [start, maintenant]. VWAP : chaque bougie a son prix moyen EXACT (volume en dollars / volume),
        bougies 5 min quand elles couvrent la periode (sinon le cumul 1 h `acc`). Ecart-type : EXACT au pas pres par l'empreinte des transactions
        quand elle couvre toute la periode (cumuls gardes, seule la tranche en cours est recalculee), sinon d'apres les prix moyens des bougies."""
        vw, sd = acc.vwap() if acc is not None else (None, None)
        fine = self.store.fine_m5()
        if fine and fine[0].t <= start:
            v = pv = p2v = 0.0
            for k in fine[bisect_left_t(fine, start):]:
                if k.v > 0:
                    ap = avg_price(k)
                    v += k.v
                    pv += ap * k.v
                    p2v += ap * ap * k.v
            if v > 0:
                vw = pv / v
                sd = math.sqrt(max(p2v / v - vw * vw, 0.0))
        fp, exact = self.fp, False
        now = self.source.now_ms()
        if fp is not None and vw is not None and fp.complete(start, now - 5000):
            cut = now - now % M5
            mom = getattr(self, "_mom", {})
            c = mom.get(start)
            if c is None or c[0] > cut:
                c = (start, 0.0, 0.0, 0.0)
            if c[0] < cut:
                v, pv, p2v = fp.moments(c[0], cut)
                c = (cut, c[1] + v, c[2] + pv, c[3] + p2v)
            mom = {k2: v2 for k2, v2 in mom.items() if k2 >= start - 62 * DAY}
            mom[start] = c
            self._mom = mom
            v, pv, p2v = fp.moments(cut, cut + M5)
            V, PV, P2V = c[1] + v, c[2] + pv, c[3] + p2v
            if V > 0:
                m = PV / V
                sd = math.sqrt(max(P2V / V - m * m, 0.0))
                exact = True
        return vw, sd, exact

    def naked_list(self, kd: str):
        """POC vierges (V23) : pour chaque periode passee que l'empreinte des transactions couvre entierement, POC recalcule sur ce qui s'est
        reellement echange, puis « vierge » si aucune bougie 1 h fermee ne l'a retraverse depuis ; ailleurs, ceux des bougies 1 h."""
        nk = self.naked[kd]
        base = nk.active()
        fp, tr = self.fp, self.trackers[kd]
        if fp is None or tr.acc.start is None:
            return base
        h1 = self.store.closed_h1()
        key = (kd, len(h1), self.fp_sig())
        hit = getattr(self, "_naked_cache", {}).get(kd)
        if hit and hit[0] == key:
            return hit[1]
        fine = self.store.fine_m5()
        by_end = {x["t_end"]: x for x in base}
        out = []
        e = self._prev_start(kd, tr.acc.start)                  # la periode juste terminee est exclue (c'est le POC precedent)
        for _ in range(nk.keep):
            s0 = self._prev_start(kd, e)
            if fine and fine[0].t <= s0 and fp.complete(s0, e):
                r = vpx.build(fine, s0, e, rows_cap=160, hvn_n=1, fp=fp, span=M5)
                poc = r["poc"] if r else None
                if poc is not None and not any(k.l <= poc <= k.h for k in h1[bisect_left_t(h1, e):]):
                    out.append({"poc": poc, "t_end": e, "exact": True})
            elif e in by_end:
                out.append(by_end[e])
            e = s0
        out.sort(key=lambda x: x["t_end"])
        cache = getattr(self, "_naked_cache", {})
        cache[kd] = (key, out)
        self._naked_cache = cache
        return out

    def update(self, lock=None) -> None:
        """V46 : les echanges avec Binance se font AVANT de prendre le verrou du service ; le verrou ne couvre plus que la mise en
        memoire et le calcul des niveaux. Avant, chaque graphique attendait la fin des requetes reseau de chaque instrument."""
        fresh = self.store.fetch()
        if lock is None:
            self._apply(fresh)
        else:
            with lock:
                self._apply(fresh)
        self.store.refresh_context()                             # reseau, hors verrou (simples affectations)

    def _apply(self, fresh: dict) -> None:
        self.store.apply(fresh)
        now = self.source.now_ms()
        for k in self.store.h1:
            if k.t > self._fed_h1 and k.t + H1 <= now:       # bougies FERMEES uniquement, dans l'ordre
                prev = {kd: self.trackers[kd].prev for kd in ("D", "W")}
                for tr in self.trackers.values():
                    tr.feed(k)
                self.avwap.feed(k)
                for av in self._avs.values():
                    av.feed(k)
                for kd, nk in self.naked.items():
                    p = self.trackers[kd].prev
                    if p is not prev[kd] and p:
                        nk.on_rollover(p["vp"]["poc"] if p["vp"] else None, k.t)
                    nk.feed(k)
                self._fed_h1 = k.t
        self._feed_liq(now)
        self.ready = bool(self.store.h1)

    def _feed_liq(self, now: int) -> None:
        """Poches de liquidation : chaque bougie 5 min fermee, dans l'ordre.
        V68 : Binance publie l'interet ouvert d'une bougie quelques minutes APRES sa cloture. La bougie eteint tout de suite les niveaux qu'elle a
        touches (les alertes de balayage n'attendent pas) ; ses nouveaux niveaux sont crees quand son interet ouvert arrive. Avant, elle etait
        classee « sans interet ouvert » pour toujours : plus aucune poche ne se creait jusqu'au redemarrage.
        S'il arrive apres la cloture de la bougie suivante (retard, panne), tout est rejoue dans l'ordre, comme au demarrage (0,1 seconde)."""
        s, due = self.store, self._liq_due
        known = s.oi_t[-1] if s.oi_t else -1                      # derniere bougie dont l'interet ouvert est publie : avant elle, un manque est un vrai trou
        if due and due[0][0].t <= known:
            if len(due) == 1:
                self._liq_grow(*due.pop())
            else:
                self.liq, self._fed_m5 = LiqEngine(), -1
                due.clear()
        for k in s.m5:
            if k.t > self._fed_m5 and k.t + M5 <= now:
                hits = self.liq.touch(k.h, k.l, k.t + M5)
                self._fed_m5 = k.t
                if k.t <= known:
                    self._liq_grow(k, hits)
                else:
                    due.append((k, hits))

    def _liq_grow(self, k, hits: int) -> None:
        self.liq.grow(self.store.oi.get(k.t), k.h, k.l, k.c, k.v, k.tb if k.tb > 0 else None, hits)

    # ---------- donnees pour un timeframe ----------
    def chart_candles(self, tf: str):
        s = self.store
        if tf == "1m":                                           # V36 : les 1 500 dernières minutes (25 heures)
            return s.m1[-CHART_DEFAULT:]
        if tf == "3m":                                           # V54 : bougies de 3 minutes faites avec les bougies d'une minute (3 jours)
            return resample(s.m1, INTERVAL_MS["3m"])
        if tf in CALENDAR:                                       # V36 : semaine (lundi 00 h UTC) et mois calendaire
            return resample_cal(s.h1, tf)
        if tf == "5m":
            return s.m5
        if tf == "15m":
            return resample(s.m5, INTERVAL_MS["15m"])
        if tf == "1h":
            return s.h1
        return resample(s.h1, INTERVAL_MS[tf])

    def price(self) -> float:
        lp = self.feed.last_price(self.symbol) if self.feed else None
        if lp:
            return lp[0]                      # dernier prix echange (flux temps reel) plutot que la cloture 5 min
        s = self.store
        return s.m5[-1].c if s.m5 else s.h1[-1].c

    def h1_atrs(self):
        h1 = self.store.closed_h1()
        if self._atr_cache[0] != len(h1):
            self._atr_cache = (len(h1), atr_series(h1))
        return h1, self._atr_cache[1]

    # ---------- niveaux ----------
    def base_levels(self) -> list[Level]:
        forming = self.store.forming_h1()
        out: list[Level] = []
        seen: dict[str, int] = {}

        def add(name, price, group, kind, **extra):
            if price is None:
                return
            n = seen.get(group + name, 0)
            seen[group + name] = n + 1
            out.append(Level(f"{group}|{name}{'' if n == 0 else n}", name, float(price), group, kind, extra))

        for kind in KINDS:
            p = NAMES[kind]
            s = self.trackers[kind].snapshot(forming)
            try:
                fv = self._fine_vp(kind, s)
            except Exception:
                fv = None
            if fv:                                                   # profils plus precis quand les bougies 5 min couvrent la periode
                if fv["cur"]:
                    s = {**s, "vp": fv["cur"]}
                if fv["prev"] and s["prev"]:
                    s = {**s, "prev": {**s["prev"], "vp": fv["prev"]}}
            if kind in ("D", "W", "M") and s.get("start"):
                try:
                    vw, sd, _ = self.vwap_exact(s["start"])          # V23 : bougies 5 min au prix moyen exact, ecart-type par les transactions
                    if vw is not None:
                        s = {**s, "vwap": vw, "sd": sd}
                except Exception:
                    pass
            add(f"{p}VWAP", s["vwap"], f"{p}VWAP", "vwap", sd=s["sd"])
            if kind != "Y" and s["vwap"] is not None and s["sd"]:
                add(f"{p}VWAP+2σ", s["vwap"] + 2 * s["sd"], f"{p}VWAP", "band")
                add(f"{p}VWAP-2σ", s["vwap"] - 2 * s["sd"], f"{p}VWAP", "band")
            add(f"{p}Open", s["open"], f"{p}Open", "open")
            if s["vp"]:
                add(f"{p}POC", s["vp"]["poc"], f"{p}VP", "vp")
                for h in s["vp"]["hvn"]:
                    add(f"{p}HVN", h, f"{p}VP", "vp")
            prev = s["prev"]
            if prev:
                hi, lo = PREV_HL[kind]
                add(hi, prev["high"], f"{hi[:2]}HL", "hl")
                add(lo, prev["low"], f"{hi[:2]}HL", "hl")
                if prev["vp"]:
                    g = f"p{p}VP"
                    add(f"p{p}POC", prev["vp"]["poc"], g, "vp")
                    add(f"p{p}VAH", prev["vp"]["vah"], g, "vp")
                    add(f"p{p}VAL", prev["vp"]["val"], g, "vp")
                    for h in prev["vp"]["hvn"]:
                        add(f"p{p}HVN", h, g, "vp")
        now = self.source.now_ms()
        for kd, nk in self.naked.items():
            unit, span = ("J", DAY) if kd == "D" else ("S", 7 * DAY)
            try:
                items = self.naked_list(kd)
            except Exception:
                items = nk.active()
            for x in items:
                if abs(x["poc"] / self.price() - 1.0) > 0.15:      # trop loin pour compter
                    continue
                age = max(2, math.ceil((now - x["t_end"]) / span) + 1)
                add(f"nPOC {unit}-{age}", x["poc"], "nPOC", "npoc")
        a = self.avwap.snapshot(forming)
        add(f"AVWAP {self.cfg.anchor_date}", a["vwap"], "aVWAP", "avwap", sd=a["sd"], anchor=self.cfg.anchor_ms)
        keep = set()
        for lab, ms in self.anchors():
            if ms == self.cfg.anchor_ms:
                continue
            keep.add(ms)
            av = self._avs.get(ms)
            if av is None:
                av = self._avs[ms] = AnchoredVWAP(ms)
                for k in self.store.h1:
                    if k.t <= self._fed_h1:
                        av.feed(k)
            sn = av.snapshot(forming)
            add(lab, sn["vwap"], f"aVWAP:{ms}", "avwap", sd=sn["sd"], anchor=ms)
        for ms in [m for m in self._avs if m not in keep]:
            del self._avs[ms]
        return out

    # ---------- contexte (OI, prix, CVD, funding, base, ratios, Coinbase) ----------
    def _oi_at(self, t):
        s = self.store
        q = bisect_right(s.oi_t, t) - 1
        return s.oi_v[q] if q >= 0 else None

    def _price_at(self, t):
        m5 = self.store.m5
        lo, hi = 0, len(m5)
        while lo < hi:
            mid = (lo + hi) // 2
            if m5[mid].t <= t:
                lo = mid + 1
            else:
                hi = mid
        return m5[lo - 1].c if lo > 0 else None

    def squeeze_view(self, hours: int = 72) -> dict | None:
        """Delta, CVD, interet ouvert et prix heure par heure sur 29 jours (engine/squeeze.py) : configuration du moment (shorts / longs qui s'accumulent, squeeze en cours,
        divergences) et trois mini-series (prix, OI, CVD) comme sur Velo. Delta reel (volume acheteur agressif) quand la source le fournit."""
        s, now = self.store, self.source.now_ms()
        key = (s.m5[-1].t if s.m5 else 0, s.oi_t[-1] if s.oi_t else 0, hours)
        hit = getattr(self, "_sq_cache", None)
        if hit and hit[0] == key:
            return hit[1]
        out = self._squeeze_view(s, now, hours)
        self._sq_cache = (key, out)
        return out

    def _squeeze_view(self, s, now, hours):
        m5 = [k for k in s.m5[-int(29 * DAY / M5) - 12:] if k.v is not None]
        if len(m5) < 12 * 120:
            return None
        hb = fine.resample(fine.from_candles(m5, M5), H1)
        lo_i, hi_i = (1 if len(hb) else 0), len(hb)                           # la premiere heure est entamee : ignoree
        while hi_i > lo_i and hb.t[hi_i - 1] + H1 > now:                      # l'heure en cours n'est pas finie
            hi_i -= 1
        if hi_i - lo_i < 120:
            return None
        t0 = int(hb.t[lo_i])
        n = (int(hb.t[hi_i - 1]) - t0) // H1 + 1
        c, v, d = [None] * n, [None] * n, [None] * n                          # grille horaire reguliere : un trou reste un trou (None), il ne decale pas les fenetres
        for i in range(lo_i, hi_i):
            k = (int(hb.t[i]) - t0) // H1
            c[k], v[k], d[k] = hb.c[i], hb.v[i], hb.d[i]
        oi = None
        if s.oi_t and not s.oi_stale():                                       # V68 : interet ouvert en panne : la configuration se lit sans lui
            oi = [None] * n
            for t, x in zip(s.oi_t, s.oi_v):
                k = (t - t0) // H1
                if 0 <= k < n:
                    oi[k] = x
            if not any(x is not None for x in oi):
                oi = None
        snap = squeeze_engine.snapshot(c, v, d, oi)
        if snap is None:
            return None
        st = squeeze_engine.classify(snap)
        cap = squeeze_engine.captions(snap)
        tail = slice(max(0, n - hours), n)
        cvd, run = [], 0.0
        for x in d[tail]:
            run += x or 0.0
            cvd.append(run)
        oi_t = squeeze_engine.ffill(oi)[tail] if oi else None
        return {"state": st, "captions": cap, "hasOi": snap["hasOi"], "t": t0 + n * H1,
                "values": {"ret24": snap["ret24"], "imb24": snap["imb24"], "imb72": snap["imb72"], "oi24": snap.get("oi24"), "oi72": snap.get("oi72")},
                "z": {k: snap.get(k) for k in ("zr24", "zi24", "zo24", "zv24", "zr6", "zo6")},
                "spark": {"t": [t0 + k * H1 for k in range(n)][tail], "price": [None if x is None else round(x, 6) for x in c[tail]], "oi": [None if x is None else round(x, 3) for x in oi_t] if oi_t else None,
                          "cvd": [round(x, 3) for x in cvd]},
                "realDelta": any(k.tb > 0 for k in m5[-24:])}

    def context(self) -> dict:
        s, now, price = self.store, self.source.now_ms(), self.price()
        oi_now = s.oi_v[-1] if s.oi_v else None
        t_last = s.oi_t[-1] if s.oi_t else now
        ctx = {"oi": {"now": oi_now}, "price": {}, "errors": dict(s.ctx["errors"])}
        old = s.oi_stale()                                       # V68 : releves en panne : ni variation ni regime sur un interet ouvert d'il y a des heures
        if s.oi_error or old:
            ctx["errors"]["intérêt ouvert"] = s.oi_error or "derniers relevés trop anciens"
        for lab, dt in (("1h", H1), ("4h", 4 * H1), ("24h", DAY)):
            ctx["oi"]["d" + lab] = pct(oi_now, self._oi_at(t_last - dt)) if oi_now and not old else None
            ctx["price"]["d" + lab] = pct(price, self._price_at(now - dt))
        dp, doi = ctx["price"]["d4h"], ctx["oi"]["d4h"]
        if dp is not None and doi is not None:
            up, dn = dp > 0.3, dp < -0.3
            oiu, oid = doi > 0.5, doi < -0.5
            if up and oiu:
                code, lab = "up_up", "Hausse alimentée par de nouvelles positions (acheteurs agressifs)"
            elif up and oid:
                code, lab = "up_down", "Hausse par rachat de shorts : moins solide"
            elif dn and oiu:
                code, lab = "down_up", "Baisse avec nouvelles positions (vendeurs agressifs)"
            elif dn and oid:
                code, lab = "down_down", "Baisse par fermeture / liquidation de longs (purge)"
            elif oiu:
                code, lab = "flat_up", "Prix stable, OI en hausse : des positions s'accumulent (risque de mouvement brusque)"
            elif oid:
                code, lab = "flat_down", "Prix stable, OI en baisse : désengagement"
            else:
                code, lab = "flat_flat", "Calme : prix et OI stables"
            ctx["regime"] = {"code": code, "label": lab}
        # CVD reel (volume acheteur agressif - vendeur) sur les bougies 5 min
        m5 = s.m5
        for lab, dt in (("4h", 4 * H1), ("24h", DAY)):
            sub = [k for k in m5[-int(dt / M5) - 1:] if k.t >= now - dt and k.v > 0]
            buy = sum(k.tb for k in sub)
            vol = sum(k.v for k in sub)
            ctx.setdefault("cvd", {})["d" + lab] = (2 * buy - vol) if vol else None
            ctx["cvd"]["buy" + lab] = buy / vol * 100.0 if vol else None
        cvd4, p4 = ctx["cvd"].get("d4h"), ctx["price"].get("d4h")
        if cvd4 is not None and p4 is not None:
            if p4 > 0.3 and cvd4 < 0:
                ctx["cvd"]["div"] = "baissière : le prix monte sans acheteurs agressifs"
            elif p4 < -0.3 and cvd4 > 0:
                ctx["cvd"]["div"] = "haussière : le prix baisse malgré des acheteurs agressifs (absorption)"
        try:                                   # flux d'ordres detaille (volume acheteur agressif reel) : divergence sur pivots et absorption
            if len(m5) > 400:
                b15 = fine.resample(fine.from_candles(m5[-3 * 288:], M5), 900_000)
                j = len(b15) - 1 - (1 if b15.t[-1] + 900_000 > now else 0)
                an = cvd_engine.analyse(b15, j)
                ctx.setdefault("cvd", {}).update(swingDiv=an["div"], swingDivStrength=an["divStrength"], absorb=an["absorb"],
                                                 imb1=an["imb1"], imb4=an["imb4"], imb24=an["imb24"])
        except Exception as e:
            ctx["errors"]["cvd detaille"] = f"{type(e).__name__}: {str(e)[:100]}"
        pr = s.ctx["premium"]
        if pr:
            from engine.subcharts import period_hours
            hours = period_hours(s.ctx["funding"])                        # V69 : ramené à 8 heures (le PUMP est payé toutes les 4 heures)
            f = pr["funding"] * 100 * 8.0 / hours
            hist = [r for _, r in s.ctx["funding"]]
            avg = sum(hist) / len(hist) * 100 * 8.0 / hours if hist else None
            lab = ("élevé : les longs paient cher (foule acheteuse)" if f > 0.03 else
                   "négatif : les shorts paient (foule vendeuse)" if f < -0.005 else "neutre")
            ctx["funding"] = {"now": f, "avg7d": avg, "label": lab, "next": pr["next_funding"], "hours": hours}
            ctx["basis"] = pct(pr["mark"], pr["index"])
        for key in ("ls_global", "ls_top"):
            ser = s.ctx[key]
            if ser:
                r_now = ser[-1][1]
                r_24 = next((r for t, r, _ in reversed(ser) if t <= ser[-1][0] - DAY), None)
                ctx.setdefault("ls", {})[key[3:]] = {"now": r_now, "d24h": (r_now - r_24) if r_24 else None,
                                                    "long": ser[-1][2]}
        if s.ctx["coinbase"] and s.ctx["spot"]:
            prem = pct(s.ctx["coinbase"], s.ctx["spot"])
            ctx["coinbase"] = {"premium": prem,
                               "label": ("demande US plus forte" if prem > 0.05 else
                                         "demande US plus faible" if prem < -0.05 else "neutre")}
        if self.feed:
            ctx["liqReal"] = self.feed.liq_summary(self.symbol)           # vraies liquidations vues par le terminal
        tl, ts = self.liq.totals()
        if tl + ts > 0:
            ctx["liq"] = {"long": tl / (tl + ts) * 100.0, "short": ts / (tl + ts) * 100.0,
                          "taker": self.liq.taker_steps / max(1, self.liq.steps) * 100.0}
        try:                                   # delta, CVD, interet ouvert : shorts / longs qui s'accumulent, squeezes, divergences
            sv = self.squeeze_view()
            if sv:
                ctx["squeeze"] = sv
        except Exception as e:
            ctx["errors"]["squeeze"] = f"{type(e).__name__}: {str(e)[:100]}"
        return ctx

    # ---------- probabilites ----------
    def _prob_for(self, side, dist_price, n_groups):
        st, tab = self.stats, self.reach
        if not st or not tab:
            return None
        h1, atrs = self.h1_atrs()
        a = atrs[-1] if atrs else None
        if not a:
            return None
        d = abs(dist_price) / a
        sd = {"above": "resistance", "below": "support"}.get(side)
        direction = "up" if side == "above" else "down"
        reach = {str(H): (1.0 if side == "in" else reach_prob(tab, d, direction, H)) for H in (4, 24, 72)}
        bucket = "3+" if n_groups >= 3 else str(max(1, n_groups))
        sc = st["score"].get(bucket, {}).get(sd or "all")
        base = st["family"].get(BASELINE, {}).get(sd or "all")
        return {"reach": reach, "distAtrH1": d, "bounce": sc, "base": base, "bucket": bucket, "side": sd}

    @staticmethod
    def _prev_start(kind: str, start: int) -> int:
        if kind == "D":
            return start - DAY
        if kind == "W":
            return start - 7 * DAY
        d = datetime.fromtimestamp(start / 1000, timezone.utc)
        m = d.year * 12 + d.month - 2
        return int(datetime(m // 12, m % 12 + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)

    def _fine_vp(self, kind: str, snap: dict):
        """Profils de volume du jour / de la semaine / du mois (courant et precedent) recalcules sur des bougies 5 min plutot que 1 h :
        sur l'historique, le POC hebdomadaire sur bougies 1 h s'ecarte en moyenne de 1,2 ATR du profil reel (minute par minute), 0,7 ATR sur 5 min.
        Renvoie {'cur': niveaux ou None, 'prev': niveaux ou None} ; None quand les bougies fines ne couvrent pas toute la periode (repli sur 1 h)."""
        if kind not in ("D", "W", "M") or not snap.get("start"):
            return None
        m5 = self.store.fine_m5()
        if not m5:
            return None
        last = self.store.m5[-1].t if self.store.m5 else 0
        key = (kind, snap["start"], last, self.fp_sig(M5))
        hit = self._fvp.get(key)
        if hit is not None:
            return hit
        now = self.source.now_ms()
        closed = [k for k in m5 if k.t + M5 <= now]
        out = {"cur": None, "prev": None}
        fp = self.fp
        if closed and closed[0].t <= snap["start"] + M5:
            r = vpx.build(closed, snap["start"], now + M5, rows_cap=160, hvn_n=1, fp=fp, span=M5)
            if r:
                out["cur"] = {"poc": r["poc"], "vah": r["vah"], "val": r["val"], "hvn": r["hvn"][:1]}
        ps = self._prev_start(kind, snap["start"])
        if closed and closed[0].t <= ps + M5 and snap.get("prev"):
            r = vpx.build(closed, ps, snap["start"], rows_cap=160, hvn_n=1, fp=fp, span=M5)
            if r:
                out["prev"] = {"poc": r["poc"], "vah": r["vah"], "val": r["val"], "hvn": r["hvn"][:1]}
        if len(self._fvp) > 60:
            self._fvp.clear()
        self._fvp[key] = out
        return out

    def strategy_view(self) -> dict:
        """Ta strategie en direct : niveaux (VWAP et VWAP ancres de la semaine et du mois), derniere bougie 1 h et 4 h FERMEE (touche + cote de la cloture),
        zone de valeur des profils (semaine / mois), position de la cloture, poches de liquidite au-dessus et en dessous (objectifs)."""
        now = self.source.now_ms()
        closed = self.store.closed_h1()
        if len(closed) < 24 * 40:
            return {"ready": False}
        forming = self.store.forming_h1()
        price = self.price()
        atr = rma_atr(closed[-300:], 14) or price * 0.005
        ws, ms_ = vwapstrat.week_start(now), vwapstrat.month_start(now)

        def vwap_from(anchor):
            pv = v = 0.0
            for k in closed[bisect_left_t(closed, anchor):] + ([forming] if forming else []):
                tp = (k.h + k.l + k.c) / 3.0
                pv, v = pv + tp * k.v, v + k.v
            return pv / v if v > 0 else None

        def swing(days, low):
            seg = closed[-days * 24:]
            if len(seg) < days * 12:
                return None
            k = min(seg, key=lambda x: x.l) if low else max(seg, key=lambda x: x.h)
            return k.t
        anchors = {"VWAP du mois": ms_, "VWAP de la semaine": ws, "VWAP ancré au début du mois dernier": vwapstrat.month_start(now, 1),
                   "VWAP ancré au début de la semaine dernière": ws - 7 * DAY, "VWAP ancré sur le plus bas de 30 jours": swing(30, True),
                   "VWAP ancré sur le plus haut de 30 jours": swing(30, False), "VWAP ancré sur le plus bas de 7 jours": swing(7, True),
                   "VWAP ancré sur le plus haut de 7 jours": swing(7, False)}
        vals = {}
        for name, a in anchors.items():
            v = vwap_from(a) if a is not None else None
            if v:
                vals[name] = v
        # profils : zone de valeur courante / precedente (bougies 5 min quand elles couvrent la periode)
        vps = {}
        for kind, cur_key, prev_key in (("W", "cw", "pw"), ("M", "cm", "pm")):
            s = self.trackers[kind].snapshot(forming)
            try:
                fv = self._fine_vp(kind, s)
            except Exception:
                fv = None
            cur = (fv or {}).get("cur") or s["vp"]
            prev = (fv or {}).get("prev") or ((s["prev"] or {}).get("vp"))
            vps[cur_key], vps[prev_key] = cur, prev
        bars = {}
        for tf, step in (("1h", H1), ("4h", 4 * H1)):
            end = now - now % step                                   # fin de la derniere bougie fermee
            sel = [k for k in closed if end - step <= k.t < end]
            prv = [k for k in closed if end - 2 * step <= k.t < end - step]
            hist = [k for k in closed if end - 25 * step <= k.t < end - step]
            if len(sel) < step // H1 or not prv:
                continue
            o, h, l, c, v = sel[0].o, max(k.h for k in sel), min(k.l for k in sel), sel[-1].c, sum(k.v for k in sel)
            pc = prv[-1].c
            avg = sum(k.v for k in hist) / max(1, len(hist) // (step // H1)) if hist else 0.0
            vol = v / avg if avg > 0 else None
            trig = vwapstrat.triggers(vals, l, h, c, pc)
            ctx = vwapstrat.vp_context({k: x for k, x in vps.items() if x}, c, pc)
            bars[tf] = {"t": end - step, "o": o, "h": h, "l": l, "c": c, "pc": pc, "volr": vol,
                        "triggers": [{"name": n, "level": lv, "dir": d, "type": typ} for d, lst in trig.items() for n, lv, typ in lst],
                        "pos": ctx["pos"], "posPrev": ctx["posPrev"]}
        pools = self.price_pools(price, atr)
        up = sorted([p for p in pools if p["price"] > price], key=lambda p: p["price"])[:6]
        dn = sorted([p for p in pools if p["price"] < price], key=lambda p: -p["price"])[:6]
        tdef = {n: (g, f) for n, g, f in vwapstrat.LEVELS}
        swing = self.swing_view(closed, price, atr)
        return {"ready": True, "symbol": self.symbol, "now": now, "price": price, "atr": atr, "atrPct": atr / price * 100.0,
                "levels": sorted([{"name": n, "grp": tdef[n][0], "fam": tdef[n][1], "value": v, "distAtr": (price - v) / atr, "side": "below" if v < price else "above"}
                                  for n, v in vals.items()], key=lambda x: -x["value"]),
                "bars": bars, "swing": swing, "vp": {k: ({"val": x.get("val"), "poc": x.get("poc"), "vah": x.get("vah")} if x else None) for k, x in vps.items()},
                "pools": {"up": [{k: p[k] for k in ("price", "lo", "hi", "score", "src")} | {"distAtr": (p["price"] - price) / atr} for p in up],
                          "dn": [{k: p[k] for k in ("price", "lo", "hi", "score", "src")} | {"distAtr": (price - p["price"]) / atr} for p in dn]}}

    def swing_view(self, closed, price: float, atr: float, pct: float = 0.05) -> dict:
        """VWAP ancres sur un mouvement d'au moins 5 % (voir engine/swingavwap.py) encore suivis (30 jours) : sommet de la baisse (resistance) et creux (support),
        valeur actuelle, distance, et ce que la derniere bougie 1 h fermee fait face a chacun. Calcule sur les 120 derniers jours de bougies 1 h fermees."""
        seg = closed[-24 * 120:]
        if len(seg) < 24 * 30:
            return {"pct": pct, "anchors": []}
        key = (seg[-1].t, len(seg), pct)
        cache = getattr(self, "_swing_cache", None)
        if cache and cache[0] == key:
            piv, b = cache[1], cache[2]
        else:
            b = fine.from_candles(seg, H1)
            piv = swingavwap.zigzag(b, pct)
            self._swing_cache = (key, piv, b)
        n = len(b.t)
        last = n - 1
        out = []
        for a_k, p in enumerate(piv):
            ia, ic = p["i"], p["ic"]
            age = (b.t[last] + H1 - b.t[ia]) / DAY
            if age > swingavwap.MAX_AGE_DAYS or ic >= last:
                continue
            v = swingavwap.avwap_at(b, ia, last)
            if v is None:
                continue
            if p["kind"] == "H":
                depth = (p["px"] - min(b.l[ia:ic + 1] + b.l[ic + 1:last + 1])) / p["px"]
            else:
                prev = piv[a_k - 1] if a_k > 0 and piv[a_k - 1]["kind"] == "H" else None
                depth = (prev["px"] - p["px"]) / prev["px"] if prev else None
            lo, hi, cl, pc = b.l[last], b.h[last], b.c[last], b.c[last - 1]
            touch = None
            if lo <= v <= hi and cl != v:
                touch = {"dir": 1 if cl > v else -1, "type": "cross" if (pc - v) * (cl - v) < 0 else "bounce"}
            out.append({"kind": p["kind"], "t": int(b.t[ia]), "tc": int(b.t[ic] + H1), "px": p["px"], "value": v, "distAtr": (price - v) / atr, "side": "below" if v < price else "above",
                        "ageD": age, "depth": depth, "touch": touch})
        out.sort(key=lambda x: -x["t"])
        return {"pct": pct, "maxAgeDays": swingavwap.MAX_AGE_DAYS, "anchors": out[:10]}

    def price_pools(self, price: float, atr: float):
        """Poches d'ordres d'arret VISIBLES dans le prix (plus hauts / plus bas de la veille, de la semaine, du mois ; creux et sommets recents ;
        niveaux egaux) : elles existent sur tout l'historique, donc elles se testent (voir le rapport Backtest)."""
        h1 = self.store.closed_h1()
        if not h1:
            return []
        key = (len(h1), h1[-1].t)
        if self._pl[0] != key:
            self._pl = (key, liqsweep.PriceLiquidity(fine.from_candles(h1[-24 * 120:], H1)))
        ext = liqsweep.extremes_from_trackers(self.trackers, self.source.now_ms())
        return self._pl[1].pools(price, atr, self.source.now_ms(), ext, forming=self.store.forming_h1())

    def price_sweeps(self, pools):
        """Balayages recents de ces poches (bougies 15 min fermees) : meche qui perce la poche puis cloture qui la reprend."""
        m5 = self.store.m5
        now = self.source.now_ms()
        if len(m5) < 200:
            return []
        key = (m5[-1].t, len(pools))
        if self._psw_cache[0] == key:
            return self._psw_cache[1]
        b15 = fine.resample(fine.from_candles(m5[-4 * 288:], M5), 900_000)
        i = len(b15) - 1
        if b15.t[i] + 900_000 > now:
            i -= 1                                           # la bougie en formation n'est pas fermee
        out = liqsweep.detect_sweeps([p for p in pools if p["score"] >= 60], b15, i, now, hours=8) if i > 4 else []
        self._psw_cache = (key, out)
        return out

    def sweeps(self):
        h1, atrs = self.h1_atrs()
        summ, res = sweep_outcomes(self.liq.events, h1, atrs, self.cfg.stats_horizon, self.cfg.stats_k)
        return {"stats": summ, "recent": list(reversed(res[-10:]))}

    # ---------- etat complet pour un timeframe ----------
    def state(self, tf: str, tpo: bool = True) -> dict:
        """Etat complet du graphique. tpo=False : sans les marques TPO dans les confluences (calcul des idees de trade, inchange)."""
        cfg = self.cfg
        cs = self.chart_candles(tf)
        price = self.price()
        atr = rma_atr(cs[-300:], 14) or price * 0.005
        win = max(cfg.dist_atr * atr, cfg.min_dist_pct / 100.0 * price)
        liq = self.liq.pools(price, win, cfg.clust_pct, cfg.keep_pct, cfg.per_side, cfg.magnet_pct)
        levels = self.base_levels()
        base_lv = [(lv.name, lv.group, lv.price) for lv in levels]
        step = round_step(price)
        for m in range(math.floor((price - win) / step), math.ceil((price + win) / step) + 1):
            v = m * step
            if v > 0 and abs(v - price) <= win:
                levels.append(Level(f"ROUND|{v:g}", f"Rond {v:,.0f}".replace(",", " ") if v >= 1000 else f"Rond {v:.10g}".replace(".", ","),
                                    float(v), "ROUND", "round"))
        vps = self.vp_profiles(tf)
        for pf in vps:                                           # volume profiles supplementaires = sources de confluence
            gp = f"xVP:{pf['id']}"
            for nm, val in (("POC", pf["poc"]), ("VAH", pf["vah"]), ("VAL", pf["val"])) + tuple(("HVN", h) for h in pf["hvn"][:1]):
                if val and abs(val - price) <= win * 1.5:
                    levels.append(Level(f"{gp}|{nm}", f"{pf['label']} {nm}", float(val), gp, "xvp", {"vp": pf["id"]}))
        for i, p in enumerate(liq["pools"]):
            pr = self._prob_for("above" if p["price"] > price else "below", p["price"] - price, 1)
            p["reach"] = pr["reach"] if pr else None
            nm = f"Liq {'longs' if p['side'] == 'long' else 'shorts'}"
            levels.append(Level(f"LIQ|{p['side']}{i}", nm, p["price"], "LIQ", "liq", {"pool": p}))
        try:
            pprices = self.price_pools(price, atr)
        except Exception:                                        # un probleme ici ne doit pas bloquer le reste de l'etat
            pprices = []
        try:
            self._rank_pools(liq["pools"], pprices, base_lv, price)
            self.rank_error = None
        except Exception as e:                                   # idem : sans classement, les poches restent affichees
            self.rank_error = f"{type(e).__name__}: {e}"
        for i, p in enumerate(pprices):
            pr = self._prob_for("above" if p["price"] > price else "below", p["price"] - price, 1)
            p["reach"] = pr["reach"] if pr else None
            levels.append(Level(f"LIQ|P{p['side']}{i}", f"Stops {'acheteurs' if p['side'] == 'long' else 'vendeurs'} (prix)", p["price"], "LIQ", "liq", {"pool": p}))
        tmarks = None
        if tpo:                                                  # V17 : single prints non comblees et poor highs / lows actifs (1 jour et 4 h ; V20 : semaine et mois)
            try:
                tmarks = self.tpo_marks()
                TXT = {"D": "1 j", "4h": "4 h", "W": "semaine", "M": "mois"}
                for kd in ("M", "W", "D", "4h"):
                    for ss in tmarks.get(kd, []):
                        for i, (a, b, filled) in enumerate(ss["singles"]):
                            mid = (a + b) / 2
                            if not filled and abs(mid - price) <= win * 1.5:
                                levels.append(Level(f"TPO|{kd}|S{ss['start']}|{i}", f"Single prints {TXT[kd]}", mid, "TPO", "tpo", {"tpo": {"lo": a, "hi": b, "kind": kd, "start": ss["start"]}}))
                        for side, nm in (("poorHigh", "Poor high"), ("poorLow", "Poor low")):
                            pm = ss.get(side)
                            if pm and pm["active"] and abs(pm["price"] - price) <= win * 1.5:
                                levels.append(Level(f"TPO|{kd}|{side}{ss['start']}", f"{nm} {TXT[kd]}", pm["price"], "TPO", "tpo", {"tpo": {"kind": kd, "start": ss["start"]}}))
            except Exception as e:                               # sans TPO, le reste de l'etat reste juste
                self.rank_error = f"TPO : {type(e).__name__}: {e}"
        tol = max(cfg.conf_atr * atr, cfg.conf_min_pct / 100.0 * price)
        sweeps = self.sweeps()
        zones = []
        for k, z in enumerate(find_zones(levels, tol)):
            gr = confluence_grade(z["members"])                  # V28 : note sur 14 (sept piliers), seuil d'affichage du graphique
            inside = z["lo"] <= price <= z["hi"]
            edge = 0.0 if inside else (z["lo"] - price if z["lo"] > price else z["hi"] - price)
            has_mag = any(m.kind == "liq" and m.extra["pool"]["magnet"] for m in z["members"])
            side = "in" if inside else ("above" if z["mid"] > price else "below")
            zones.append({
                "id": f"z{k}", "mid": z["mid"], "lo": z["lo"], "hi": z["hi"], "side": side,
                "distPct": edge / price * 100.0, "distAtr": abs(edge) / atr, "groups": z["groups"],
                "score": len(z["groups"]) + (1 if has_mag else 0), "hasMagnet": has_mag,
                "grade": gr["grade"], "gradeMax": gr["max"], "gradeParts": gr["parts"],
                "members": [m.id for m in z["members"]],
                "prob": self._prob_for(side, edge, len(z["groups"])),
            })
        in_zone = {mid: z["id"] for z in zones for mid in z["members"]}
        fam_stats = self.stats["family"] if self.stats else {}
        lv_out = []
        for lv in levels:
            fam = family_of(lv)
            sd = "support" if lv.price < price else "resistance"
            if fam == SWEEP_FAMILY:
                fst = sweeps["stats"]
            else:
                fst = fam_stats.get(fam, {}).get(sd) if fam else None
            lv_out.append({"id": lv.id, "name": lv.name, "price": lv.price, "group": lv.group, "kind": lv.kind,
                           "distPct": (lv.price / price - 1.0) * 100.0, "distAtr": abs(lv.price - price) / atr,
                           "inWindow": abs(lv.price - price) <= win, "zone": in_zone.get(lv.id),
                           "pool": lv.extra.get("pool"), "sd": lv.extra.get("sd"), "family": fam, "famStat": fst,
                           "anchor": lv.extra.get("anchor"), "vpid": lv.extra.get("vp")})
        # importance : sources distinctes, aimant, type de niveau meilleur que le hasard, proximite
        base = fam_stats.get(BASELINE, {}).get("all") if fam_stats else None
        lvd = {l["id"]: l for l in lv_out}
        try:                                                     # V19 : precision des zones (prix cle, coeur, prix le plus echange) ; membres inchanges
            fine = self._fine_profile(price)
            now_ms = self.source.now_ms()
            for z in zones:
                mem = [lvd[i] for i in z["members"] if i in lvd]
                if mem:
                    z.update(zoneprec.refine(z, mem, [(signals_engine.classify(lv, now_ms).get("w") or 0.5) for lv in mem], atr, fine))
        except Exception as e:                                   # la precision est un plus : jamais au prix de l'etat
            self.rank_error = f"précision des zones : {type(e).__name__}: {e}"
        for z in zones:
            edge = 0
            for i in z["members"]:
                f = (lvd.get(i) or {}).get("famStat")
                if f and f.get("n", 0) >= 30 and base and base.get("n"):
                    edge += 1 if f["lo"] > base["hi"] else -1 if f["hi"] < base["lo"] else 0
            z["edge"] = max(-2, min(2, edge))
            z["imp"] = round(z["score"] * 2 + (1.5 if z["hasMagnet"] else 0) + 0.7 * z["edge"] - 0.35 * min(z["distAtr"], 12)
                             - (2.0 if z["score"] < 3 else 0.0), 2)
        essential = []
        for sd in ("above", "below"):
            cand = sorted([z for z in zones if z["side"] == sd], key=lambda z: -z["imp"])
            good = [z for z in cand if z["score"] >= 3][:2] or [z for z in cand if z["score"] >= 2][:1]
            essential += [z["id"] for z in good]
        essential += [z["id"] for z in zones if z["side"] == "in" and z["score"] >= 2]
        ess_set = set(essential)
        above = sorted([z for z in zones if z["side"] == "above"], key=lambda z: z["lo"])
        below = sorted([z for z in zones if z["side"] == "below"], key=lambda z: -z["hi"])
        above = [z for k, z in enumerate(above) if k < 3 or z["id"] in ess_set]         # les zones essentielles sont toujours listees
        below = [z for k, z in enumerate(below) if k < 3 or z["id"] in ess_set]
        inside = [z for z in zones if z["side"] == "in"]
        try:                                                     # V21 : absorptions (delta fort contre le sens de la bougie)
            absorb = self.absorptions(tf, zones, tol, cs)
        except Exception as e:                                   # jamais au prix de l'etat
            absorb = {"real": False, "events": [], "error": f"{type(e).__name__}: {e}"}
        t = self.store
        return {
            "symbol": self.symbol, "tf": tf, "source": self.source.name, "now": self.source.now_ms(), "absorb": absorb,
            "price": price, "atr": atr, "atrPct": atr / price * 100.0, "window": win, "tol": tol,
            "candles": [[k.t // 1000, k.o, k.h, k.l, k.c, k.v] for k in cs[-chart_bars(tf):]],
            "levels": lv_out, "zones": zones,
            "ladder": {"above": [z["id"] for z in reversed(above)], "inside": [z["id"] for z in inside],
                       "below": [z["id"] for z in below], "essential": essential},
            "liquidity": {"pools": liq["pools"], "extraPools": self._extra_pools(liq["pools"], price), "rankError": self.rank_error, "pricePools": pprices, "total": liq["total"], "sumLong": liq["sum_long"],
                          "sumShort": liq["sum_short"], "steps": self.liq.steps, "oiPoints": len(t.oi)},
            "sweeps": sweeps, "context": self.context(), "session": self.session_profile(), "profiles": self.profiles(), "tpo": tmarks,
            "vp": [{k: pf[k] for k in ("id", "label", "kind", "start", "end", "poc", "vah", "val", "hvn", "bars")} for pf in vps],
            "stats": self.stats_summary(),
        }

    def _rank_pools(self, pools, pprices, base_lv, price):
        """Importance des poches (V14, engine/pocketrank.py) : taille, confluences autour, fraicheur. Calculee sur une reference FIXE
        (fenetre et amplitude d'une bougie d'une heure) : une poche garde le meme score et le meme rang en 15 min, 1 h ou 4 h."""
        cfg, now = self.cfg, self.source.now_ms()
        a1 = rma_atr(self.chart_candles("1h")[-300:], 14) or price * 0.005           # exactement la fenetre de la vue 1 h
        win1 = max(cfg.dist_atr * a1, cfg.min_dist_pct / 100.0 * price)
        ref = self.liq.pools(price, win1, cfg.clust_pct, 0.0, 10 ** 6, cfg.magnet_pct)["pools"]   # TOUTES les poches de la fenetre 1 h
        mx = max((p["size"] for p in ref), default=0.0)
        tol = pocketrank.tolerance(price, a1)
        step = round_step(price)
        hl = ("PDHL", "PWHL", "PMHL", "PYHL")

        def score(p, rel, extra, own=None):
            near = round(p["price"] / step) * step
            lv = [x for x in base_lv if not (own is not None and x[1] in hl and abs(x[2] - own) <= own * 1e-9)]
            lo, hi = (p["lo"], p["hi"]) if own is None else (own, own)          # poche visible : le niveau lui-meme (sa bande depend de l'unite de temps)
            cf = pocketrank.confluences(lo, hi, lv + extra + [(f"nombre rond {near:g}", "ROUND", near)], tol)
            age = (now - p["born"]) / H1 if p.get("born") else None
            imp = pocketrank.importance(rel, cf, age)
            imp.update(ageH=age, nConf=len(cf), conf=[{"name": c["name"], "what": c["what"], "price": c["price"], "w": c["w"]} for c in cf[:6]])
            return imp

        stops = [(q["src"], "STOPS", q["price"]) for q in pprices]
        for p in ref:
            p["imp"] = score(p, min(1.0, p["size"] / mx) if mx else 0.0, stops)
        pocketrank.rank(ref)
        for p in pools:                                          # meme poche que dans la reference : meme score, meme rang
            twin = next((r for r in ref if r["side"] == p["side"] and r["lo"] == p["lo"] and r["hi"] == p["hi"]), None)
            if twin is None:
                twin = next((r for r in ref if r["side"] == p["side"] and r["lo"] <= p["price"] <= r["hi"]), None)
            if twin is None:
                twin = next((r for r in ref if r["side"] == p["side"] and abs(r["price"] / p["price"] - 1) <= cfg.clust_pct / 100.0), None)
            if twin is not None:
                p["imp"], p["rank"] = twin["imp"], twin["rank"]
            else:                                                # au-dela de la fenetre d'une heure (vue 4 h ou jour) : score sans rang
                p["imp"], p["rank"] = score(p, min(1.0, p["size"] / mx) if mx else 1.0, stops), None
        self._ref_pools = ref
        liqs = [(f"poche de liquidations de {'longs' if r['side'] == 'long' else 'shorts'}", "LIQ", r["price"]) for r in ref]
        for q in pprices:
            q["imp"] = score(q, q.get("score", 50) / 100.0, liqs, own=q["price"])
        pocketrank.rank(pprices)

    PROFILE_TXT = {"D": "séance du jour (depuis 00 h UTC)", "W": "semaine en cours (depuis lundi 00 h UTC)", "M": "mois en cours (depuis le 1er, 00 h UTC)"}

    def _fine_profile(self, price: float):
        """Profil de volume fin des 14 derniers jours autour du prix (precision des zones), recalcule a chaque nouvelle bougie 5 min ou si le prix
        s'eloigne de plus de 6 % du centre du profil."""
        m5 = self.store.m5
        if not m5:
            return None
        key = (len(m5), m5[-1].t, self.fp_sig(M5))
        hit = getattr(self, "_zone_fine", None)
        if hit and hit[0] == key and abs(price / hit[1] - 1.0) < 0.06:
            return hit[2]
        fp = zoneprec.FineProfile([k for k in m5[-288 * 14:] if k.v > 0], price, fp=self.fp, now=self.source.now_ms())
        self._zone_fine = (key, price, fp)
        return fp

    def session_profile(self, kind: str = "D"):
        """Profil de volume de la periode en cours (D = jour depuis 00 h UTC, W = semaine, M = mois) avec part acheteuse, plus haut / bas,
        ouverture, cloture de la periode precedente, VWAP de la periode et son ecart-type. Bougies 5 min quand elles couvrent la periode,
        sinon 1 h (mois : l'historique 5 min ne remonte qu'a ~29 jours). Bougie en cours comprise. None tant qu'il n'y a pas de volume."""
        m5, h1 = self.store.m5, self.store.h1
        if not m5 and not h1:
            return None
        now = self.source.now_ms()
        tr = self.trackers[kind]
        start = now // DAY * DAY if kind == "D" else (tr.acc.start if tr.acc.n else None)
        if start is None:
            return None
        src = m5 if m5 and m5[0].t <= start else h1
        if not src:
            return None
        last = src[-1]
        key = (start, len(src), last.t, last.v, last.c, self.fp_sig(M5))
        hit = self._sess.get(kind)
        if hit and hit[0] == key:
            return hit[1]
        bars = [k for k in src if k.t >= start]
        label = self.PROFILE_TXT[kind]
        if kind == "D" and len(bars) < 24:                       # moins de 2 h de seance : on garde aussi la veille, plus lisible
            start -= DAY
            bars = [k for k in m5 if k.t >= start]
            label = "depuis hier 00 h UTC (la séance du jour vient de commencer)"
        memo = self.__dict__.setdefault("_sess_memo", {}).setdefault((kind, src is m5), {})
        res = sessionvp.build(bars, fp=self.fp, span=M5 if src is m5 else H1, now=now, memo=memo, memo_sig=self.fp_sig(M5))
        if res is not None:
            res["label"] = label
            vw, sd, sd_exact = self.vwap_exact(start, tr.acc)
            res.update(kind=kind, start=start, open=tr.acc.open, prevClose=(tr.prev or {}).get("close"), vwap=vw, sd=sd, sdExact=sd_exact,
                       source="5 min" if src is m5 else "1 h")
        self._sess[kind] = (key, res)
        return res

    def profiles(self):
        return {k: self.session_profile(k) for k in ("D", "W", "M")}

    # V50 : profils de volume longs, demandés à part (/api/profiles) quand ils sont affichés : trimestre et année en cours, mois et année
    # précédents, tout l'historique. Bougies d'une heure (historique depuis 2019), avec le volume acheteur agressif de chaque bougie : la
    # colonne delta (acheteurs moins vendeurs à chaque prix) en vient. Plus de lignes que les profils courts : un profil d'un an couvre
    # une large fourchette de prix, il lui faut plus de lignes pour rester précis.
    EXTRA_PROFILES = {"Q": ("trimestre en cours (depuis le 1er jour du trimestre, 00 h UTC)", "quarter", 0, 150),
                      "PM": ("mois précédent (mois calendaire complet, UTC)", "month", 1, 120),
                      "Y": ("année en cours (depuis le 1er janvier, 00 h UTC)", "year", 0, 200),
                      "PY": ("année précédente (année calendaire complète, UTC)", "year", 1, 200),
                      "A": ("tout l'historique chargé", None, 0, 300)}

    def extra_profile(self, kind: str):
        label, per, back, rows = self.EXTRA_PROFILES[kind]
        h1 = self.store.h1
        if not h1:
            return None
        now = self.source.now_ms()
        if per is None:
            start, end = h1[0].t, now + H1
            label = f"{label} (depuis le {datetime.fromtimestamp(h1[0].t / 1000, timezone.utc).strftime('%d/%m/%Y')})"
        else:
            start, end = vpx.period_bounds(per, back, now)
        i0, i1 = bisect_left_t(h1, start), bisect_left_t(h1, end)
        if i1 - i0 < 3:
            return None
        last = h1[i1 - 1]
        key = (start, end, i1 - i0, last.t, last.v, last.c, self.fp_sig())
        cache = self.__dict__.setdefault("_xprof", {})
        hit = cache.get(kind)
        if hit and hit[0] == key:
            return hit[1]
        memo = self.__dict__.setdefault("_sess_memo", {}).setdefault(("x" + kind, start), {})
        res = sessionvp.build(h1[i0:i1], target_rows=rows, developing=False, fp=self.fp, span=H1, now=now, memo=memo, memo_sig=self.fp_sig())
        if res is not None:
            res.update(kind=kind, label=label, start=start, end=min(end, now), source="1 h")
            res.pop("developing", None)
        cache[kind] = (key, res)
        return res

    def tpo(self, kind: str, n: int | None = None, rows: int | None = None):
        """Profils TPO des dernieres seances (engine/tpo.py) : 1 jour, 4 heures et 1 heure sur bougies 5 min ; semaine et mois (V20) sur
        bougies 1 h (la bougie en cours comprise), a partir du debut de la plus ancienne seance utile."""
        spec = tpo_engine.KINDS[kind]
        now = self.source.now_ms()
        if spec["bars"] == "h1":
            h1 = self.store.h1
            s = tpo_engine.session_start(kind, now)
            for _ in range(max(n or spec["n"], spec["comp"]) + 1):
                s = tpo_engine.session_start(kind, s - 1)
            bars = h1[bisect_left_t(h1, s):]
        else:
            bars = self.store.m5
        return tpo_engine.sessions(bars, kind, now, n, rows, self._tpo_cache, fp=self.fp)

    def rolling_vwap(self, since_ms: int) -> dict:
        """V59 : VWAP glissants 7, 30, 90, 180 et 365 jours, un point par jour depuis since_ms (bougies 1 h, la bougie en cours comprise),
        gardés tant que la dernière bougie ne change pas."""
        h1 = self.store.h1
        if not h1:
            return {}
        key = (len(h1), h1[-1].t, h1[-1].c, h1[-1].v, since_ms - since_ms % rollvwap.DAY)
        c = getattr(self, "_rv_cache", None)
        if c and c[0] == key:
            return c[1]
        r = rollvwap.rolling(h1, since_ms)
        self._rv_cache = (key, r)
        return r

    TPO_MARK_KINDS = ("D", "4h", "1h", "W", "M")
    # mesure affichee a cote des absorptions de chaque unite de temps (la plus proche disponible)
    ABS_STUDY_TF = {"5m": ("5m", "15m", "1h"), "15m": ("15m", "1h"), "1h": ("1h",), "4h": ("4h", "1h"), "1d": ("1d", "4h")}

    def absorptions(self, tf: str, zones=None, tol: float = 0.0, cs=None) -> dict:
        """Absorptions des bougies FERMEES de l'unite de temps (V21, engine/absorption.py), avec la zone de confluence ou elles se sont
        produites (bougies recentes) et ce qu'en dit la mesure faite sur ce marche. Rien sans vrai volume acheteur agressif."""
        cs = self.chart_candles(tf) if cs is None else cs
        step = INTERVAL_MS[tf]
        closed = cs[:-1] if cs and cs[-1].t + step > self.source.now_ms() else cs
        real = absorb_engine.has_real_delta(closed)
        evs = absorb_engine.detect(closed[-(400 + absorb_engine.N_NORM + absorb_engine.EXT + 40):], last=400) if real else []
        if zones and closed:
            recent = closed[max(0, len(closed) - 48)].t
            for e in evs:
                if e["t"] >= recent:
                    z = next((z for z in zones if z["lo"] - tol <= e["price"] <= z["hi"] + tol), None)
                    if z:
                        e["zone"] = {"id": z["id"], "score": z["score"], "key": z.get("key") or z["mid"]}
        key = next((k for k in self.ABS_STUDY_TF.get(tf, ("1h",)) if (self.absorb_study.get(k) or {}).get("ready")), None)
        return {"real": real, "events": evs, "studyTf": key, "study": absorb_engine.compact(self.absorb_study.get(key)) if key else None,
                "simulated": getattr(self.source, "name", "") != "binance"}

    def tpo_marks(self):
        """Marques TPO pour les graphiques : single prints non comblees, poor highs / lows non repares, par type de seance. Gardees tant que
        les bougies n'ont pas change (la page en redemande a chaque rafraichissement)."""
        s = self.store
        key = (len(s.m5), s.m5[-1].t if s.m5 else 0, s.m5[-1].c if s.m5 else 0, len(s.h1), s.h1[-1].c if s.h1 else 0, self.source.now_ms() // 60_000)
        if getattr(self, "_tmarks", (None,))[0] == key:
            return self._tmarks[1]
        out = {}
        for kind in self.TPO_MARK_KINDS:                          # V30 : marques épurées (bords exacts, partie non retraversée, pas de séance en cours)
            r = self.tpo(kind)
            out[kind] = [{"start": x["start"], "end": x["end"], "current": x["marks"]["current"], **x["marks"]["chart"]} for x in r["sessions"]]
        self._tmarks = (key, out)
        return out

    def _extra_pools(self, shown, price):
        """Poches N°1 et N°2 de chaque cote (reference 1 h) absentes de la liste affichee : ajoutees a l'AFFICHAGE seulement
        (la liste « pools » sert aussi aux idees, qui restent calculees comme avant)."""
        ids = {(p["side"], p["lo"], p["hi"]) for p in shown}
        out = [{**r, "extra": True} for r in getattr(self, "_ref_pools", []) if (r.get("rank") or 99) <= 2 and (r["side"], r["lo"], r["hi"]) not in ids]
        for p in out:
            pr_ = self._prob_for("above" if p["price"] > price else "below", p["price"] - price, 1)
            p["reach"] = pr_["reach"] if pr_ else None
        return out

    # ---------- volume profiles choisis et series VWAP ----------
    def vp_profiles(self, tf: str):
        now = self.source.now_ms()
        wins = vpx.resolve(self.vp_cfg["specs"], tf, now)
        h1, m5 = self.store.closed_h1(), self.store.m5
        out = []
        for w in wins:
            use_m5 = bool(m5) and (w["end"] - w["start"]) <= 5 * DAY and w["start"] >= m5[0].t
            key = (w["id"], w["start"], w["end"], len(h1), len(m5) // 12 if use_m5 else 0, self.fp_sig())
            if key not in self._vp_cache:
                if len(self._vp_cache) > 120:
                    self._vp_cache.clear()
                self._vp_cache[key] = vpx.build(m5 if use_m5 else h1, w["start"], w["end"], fp=self.fp, span=M5 if use_m5 else H1)
            res = self._vp_cache[key]
            if res:
                out.append({**w, **res})
        return out

    def swing_anchors(self):
        h1 = self.store.h1
        key = (len(h1), self.source.now_ms() // DAY)
        if self._sw_cache[0] != key:
            self._sw_cache = (key, vwapx.swing_anchors(self.store.closed_h1(), self.source.now_ms()))
        return self._sw_cache[1]

    def anchors(self):
        now = self.source.now_ms()
        seen, out = set(), []
        for lab, ms in [(f"AVWAP {self.cfg.anchor_date}", self.cfg.anchor_ms)] + \
                [(f"AVWAP {d}", int(datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)) for d in self.vp_cfg["anchors"]] + \
                vwapx.auto_anchors(now) + self.swing_anchors():
            if ms not in seen and ms < now:
                seen.add(ms)
                out.append((lab, ms))
        return out

    def vwap_series(self, tf: str, bands=()):
        """Courbes des VWAP du graphique. V61 : bands = clés des VWAP ancrés avec bandes demandés (vwapx.BAND_KEYS), calculés seulement
        quand le graphique les affiche."""
        cs = self.chart_candles(tf)[-chart_bars(tf):]
        if not cs:
            return {"ready": False}
        h1 = self.store.h1
        anchors = self.anchors()
        bkeys = tuple(k for k in vwapx.BAND_KEYS if k in set(bands or ()))
        ban = [b for b in vwapx.band_anchors(self.source.now_ms()) if b[0] in bkeys]
        key = (tf, len(h1), cs[-1].t, cs[-1].v, tuple(anchors), bkeys, int(time.time() // 10))
        if key in self._ser_cache:
            return self._ser_cache[key]
        t0 = min([a for _, a in anchors] + [b[2] for b in ban] + [vwapx._start_of("Y", cs[0].t)])
        fine = self.store.fine_m5() if tf in ("5m", "15m") else []
        if fine:                                                   # V23 : bougies 1 h jusqu'aux bougies 5 min, puis 5 min (VWAP a jour toutes les 5 min)
            cut = fine[0].t
            sub = [k for k in h1 if t0 - HOUR_MS <= k.t < cut] + [k for k in fine if k.t >= t0 - HOUR_MS]
            res = vwapx.series(sub, [k.t for k in cs], INTERVAL_MS[tf], anchors, fine_from=cut, fine_ms=M5)
            if ban:
                res["bands"] = vwapx.bands(sub, [k.t for k in cs], INTERVAL_MS[tf], ban, fine_from=cut, fine_ms=M5)
        else:
            sub = [k for k in h1 if k.t >= t0 - HOUR_MS]
            res = vwapx.series(sub, [k.t for k in cs], INTERVAL_MS[tf], anchors)
            if ban:
                res["bands"] = vwapx.bands(sub, [k.t for k in cs], INTERVAL_MS[tf], ban)
        if not ban:
            res["bands"] = []
        res.update(ready=True, symbol=self.symbol, tf=tf, times=[k.t // 1000 for k in cs])
        if len(self._ser_cache) > 6:
            self._ser_cache.clear()
        self._ser_cache[key] = res
        return res

    def heat(self, hours: float | None = None) -> dict:
        """Carte de chaleur des poches de liquidation estimees (une colonne par heure, bandes de 0,15 %)."""
        now, price = self.source.now_ms(), self.price()
        since = now - int((hours or OI_DAYS * 24) * H1)
        sub = [k for k in self.store.m5 if k.t >= since] or self.store.m5[-12:]
        p_lo = max(min(k.l for k in sub) * 0.985, price * 0.6)
        p_hi = min(max(k.h for k in sub) * 1.015, price * 1.4)
        h = self.liq.heat(p_lo, p_hi, since, now)
        if not h:
            return {"ready": False}
        n, m, b0 = h["n"], h["m"], h["b0"]
        vals = sorted(v for _, a, b in h["cols"] for d in (a, b) for bb, v in d.items() if 0 <= bb - b0 < m)
        if not vals:
            return {"ready": False}
        ref = vals[min(len(vals) - 1, int(len(vals) * 0.985))] or vals[-1]
        out = []
        for side in (1, 2):
            buf = bytearray(n * m)
            for ci, col in enumerate(h["cols"]):
                for bb, v in col[side].items():
                    j = bb - b0
                    if 0 <= j < m:
                        r = v / ref
                        if r >= 0.05:                              # seules les poches notables s'allument
                            buf[j * n + ci] = min(255, int(255 * min(1.0, r) ** 0.85))
            out.append(base64.b64encode(bytes(buf)).decode("ascii"))
        evs = [{"t": e["t"], "side": e["side"], "price": e["price"], "frac": e["frac"]}
               for e in self.liq.events if e["t"] >= since]
        return {"ready": True, "symbol": self.symbol, "t0": h["t0"], "dt": h["dt"], "n": n, "m": m, "b0": b0,
                "step": h["step"], "ref": ref, "long": out[0], "short": out[1], "price": price, "now": now,
                "sweeps": evs}

    def stats_summary(self):
        if not self.stats:
            return {"ready": False}
        st = self.stats
        return {"ready": True, "meta": st["meta"], "family": st["family"], "score": st["score"], "flow": st["flow"],
                "computedAt": self.stats_at, "k": self.cfg.stats_k, "horizon": self.cfg.stats_horizon}


class Service:
    """Un Market par symbole, rafraichis en tache de fond ; get_state() est protege par un verrou."""

    def __init__(self, source, cfg: Config):
        self.cfg, self.source = cfg, source
        self.markets = {s: Market(source, s, cfg) for s in cfg.symbols}
        self.lock = threading.Lock()
        self.errors: dict[str, str] = {}
        self.last_update = 0.0
        self.listeners = []            # fonctions appelees apres chaque rafraichissement : f(service)
        self._stats_running: set[str] = set()
        self.feed = None
        self.trades: dict = {}
        self.ext = None                # donnees externes : calendrier, actifs de reference, dominance (V3)
        self._ext_running = False
        self.vp_state = {"specs": [{"kind": "auto"}], "anchors": []}
        self._an_cache: dict = {}
        self._an_state: dict = {}
        self._sig_cache: dict = {}
        self._flow_rep: dict = {}
        self.oi_extra: dict = {}           # V31 : symbole -> fonction rendant l'intérêt ouvert archivé (carte des liquidations)
        self._fp_cache: dict = {}
        self._regime_cache: dict = {}
        self._ev_cache: dict = {}
        self._mw_cache: dict = {}                    # bilans macro hebdomadaires (V18) : semaine -> (instant, bilan)
        self._mw_study = None                        # mesure historique des moteurs macro sur le bitcoin (recalculee toutes les 6 h)
        self._mw_lock = threading.Lock()
        self.mw_archive: dict = self._mw_load()
        self._mm_cache: dict = {}                    # analyses macro du mois (V25) : mois -> (instant, analyse, empreinte des sources)
        self._rg_study = None                        # mesure du bitcoin par regime macro (recalculee toutes les 6 h)
        self._wd_study = None                        # V69 : mesure du bitcoin apres un vent macro favorable, neutre ou defavorable (toutes les 6 h)
        self.mm_archive: dict = self._mm_load()
        self.load_vp()

    def attach_ext(self, hub) -> None:
        self.ext = hub
        if not getattr(hub, "symbols", None):
            hub.symbols = tuple(self.cfg.symbols)          # financement / OI multi-bourses des paires suivies

    # ---------- volume profiles choisis (sauvegardes sur le disque) ----------
    @property
    def vp_file(self) -> Path:
        return Path(self.cfg.data_dir) / "vps.json"

    def load_vp(self) -> None:
        try:
            d = json.loads(self.vp_file.read_text(encoding="utf-8"))
            cfg = {"specs": vpx.normalize_specs(d.get("specs")), "anchors": vpx.normalize_anchors(d.get("anchors"))}
        except Exception:
            cfg = {"specs": [{"kind": "auto"}], "anchors": []}
        self._apply_vp(cfg)

    def _apply_vp(self, cfg) -> None:
        for m in self.markets.values():
            m.vp_cfg = cfg
            m._vp_cache.clear()
            m._ser_cache.clear()
        self.vp_state = cfg
        self._an_cache.clear()

    def set_vp(self, specs, anchors) -> dict:
        cfg = {"specs": vpx.normalize_specs(specs), "anchors": vpx.normalize_anchors(anchors)}
        try:
            self.vp_file.parent.mkdir(parents=True, exist_ok=True)
            self.vp_file.write_text(json.dumps(cfg), encoding="utf-8")
        except OSError:
            pass
        with self.lock:
            self._apply_vp(cfg)
        return cfg

    def get_vp(self, symbol: str, tf: str) -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"ready": False}
        with self.lock:
            profs = m.vp_profiles(tf)
        return {"ready": True, "symbol": symbol, "tf": tf, "specs": self.vp_state["specs"], "anchors": self.vp_state["anchors"],
                "auto": AUTO_NOTE, "profiles": profs}

    def get_profiles(self, symbol: str, kinds) -> dict:
        """V50 : profils longs demandés par la page (Q, PM, Y, PY, A) ; les inconnus sont ignorés."""
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready:
            return {"ready": False, "symbol": symbol}
        want = [k for k in dict.fromkeys(kinds) if k in Market.EXTRA_PROFILES]
        with self.lock:
            out = {k: m.extra_profile(k) for k in want}
        return {"ready": True, "symbol": symbol, "profiles": out}

    def get_series(self, symbol: str, tf: str, bands=()) -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"ready": False}
        with self.lock:
            return m.vwap_series(tf, bands)

    KEY_LEVELS = {"PDH": "haut veille", "PDL": "bas veille", "PWH": "haut semaine dern.", "PWL": "bas semaine dern.",
                  "PMH": "haut mois dernier", "PML": "bas mois dernier"}

    def get_mtf(self, symbol: str, tf: str) -> dict:
        """Graphique leger pour la grille multi-unites (V16) : bougies de l'unite, VWAP du jour et de la semaine (+ ecart-type du jour),
        profil de la seance et niveaux cles independants de l'unite (plus hauts / bas de la veille, de la semaine, du mois precedents)."""
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"symbol": symbol, "tf": tf, "ready": False}
        with self.lock:
            cs = m.chart_candles(tf)[-400:]
            ser = m.vwap_series(tf)
            sess = m.session_profile()
            profs = m.profiles()
            tmarks = m.tpo_marks()
            levels = [{"name": self.KEY_LEVELS[l.name], "price": l.price} for l in m.base_levels() if l.name in self.KEY_LEVELS and l.price]
            price = m.price()
            atr = rma_atr(cs[-300:], 14)
        try:                                                        # V21 : absorptions de cette unite de temps
            with self.lock:
                absorb = m.absorptions(tf)["events"]
        except Exception:
            absorb = []
        out = {"symbol": symbol, "tf": tf, "ready": True, "price": price, "atr": atr, "now": self.source.now_ms(),
               "candles": [[k.t // 1000, k.o, k.h, k.l, k.c, k.v] for k in cs], "session": sess, "profiles": profs, "tpo": tmarks, "levels": levels,
               "absorb": absorb}
        if ser.get("ready"):
            k = len(cs)                                                 # V33 : la serie couvre tout le graphique, la grille ses 400 dernieres bougies
            cut = lambda a: a[-k:] if a else a
            out.update(times=ser["times"][-k:], vwapD=cut(ser["vwap"].get("D")), sdD=cut(ser["sd"].get("D")), vwapW=cut(ser["vwap"].get("W")))
        return out

    def get_tpo(self, symbol: str, kind: str, n: int | None = None, rows: int | None = None) -> dict:
        """Profils TPO complets (lettres par prix) pour la vue TPO (V17)."""
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if kind not in tpo_engine.KINDS:
            raise KeyError(f"type de séance TPO inconnu : {kind}")
        if not m.ready:
            return {"symbol": symbol, "kind": kind, "ready": False}
        with self.lock:
            r = m.tpo(kind, max(1, min(60, n)) if n else None, max(6, min(240, rows)) if rows else None)
            price = m.price()
            ss = r.get("sessions") or []
            rv = m.rolling_vwap(ss[0]["start"]) if ss else {}                 # V59 : VWAP glissants de la vue TPO
        base = symbol[:-4] if symbol.endswith("USDT") else symbol
        rep = reports_mod.load(self.report_dirs, base, "tpo")
        study = tpostudy.compact(rep or reports_mod.load(self.report_dirs, "BTC", "tpo"), kind)   # mesure sur l'historique (BTC par defaut)
        if study and not rep and base != "BTC":
            study["proxy"] = True                                  # mesure faite sur le bitcoin, pas sur cette paire
        return {"symbol": symbol, "ready": True, "price": price, "now": self.source.now_ms(), **r, "study": study, "rolling": rv}

    def schedule_external(self, wait: bool = False) -> None:
        if not self.ext or self._ext_running:
            return
        self._ext_running = True

        def run():
            try:
                self.ext.refresh()
            except Exception as e:
                self.errors["externe"] = f"{type(e).__name__}: {e}"
            finally:
                self._ext_running = False
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    def attach_feed(self, feed) -> None:
        self.feed = feed
        for m in self.markets.values():
            m.feed = feed

    def attach_trades(self, trades: dict) -> None:
        """V23 : transactions exactes par paire (data/trades.py) ; chaque marche lit son empreinte (None tant qu'elle n'existe pas)."""
        self.trades = trades or {}
        for sym, m in self.markets.items():
            m.trades = self.trades.get(sym)

    def refresh_all(self) -> None:
        for sym, m in self.markets.items():
            try:
                m.update(self.lock)                        # V46 : le reseau hors du verrou (voir Market.update)
                self.errors.pop(sym, None)
                if m.store.oi_error:                       # V68 : une panne de l'interet ouvert ne bloque plus les bougies, mais elle se voit
                    self.errors[f"intérêt ouvert {sym}"] = f"{m.store.oi_error} (les prix sont à jour ; poches et divergences attendent son retour)"
                else:
                    self.errors.pop(f"intérêt ouvert {sym}", None)
            except Exception as e:                     # une panne reseau ne doit pas arreter le terminal
                self.errors[sym] = f"{type(e).__name__}: {e}"
        self.last_update = time.time()
        for f in self.listeners:
            try:
                f(self)
            except Exception as e:
                self.errors["listener"] = f"{type(e).__name__}: {e}"
        self.schedule_stats()
        self.schedule_external()

    # ---------- probabilites : recalcul en tache de fond (quelques secondes) ----------
    def compute_stats(self, sym: str) -> None:
        m = self.markets[sym]
        try:
            with self.lock:
                candles = list(m.store.closed_h1())
            atrs = atr_series(candles)
            st = reaction_stats(candles, horizon=self.cfg.stats_horizon, kb=self.cfg.stats_k, kx=self.cfg.stats_k,
                                atrs=atrs)
            tab = reach_table(candles, atrs)
            with self.lock:
                m.stats, m.reach, m.stats_at = st, tab, time.time()
            self.errors.pop(f"stats {sym}", None)
            try:                                                # biais statistique : un echec ici n'efface pas les probabilites
                try:
                    fund = self.source.funding_history(sym, candles[0].t, self.source.now_ms())
                except Exception:
                    fund = m.bias_fund
                path = Path(self.cfg.data_dir) / f"bias_{sym}.json" if getattr(self.source, "name", "") == "binance" else None
                b = bias_engine.load(path) if path else None
                fresh = b and b["since"] == candles[0].t and b["bars"] >= len(candles) - 72 \
                    and time.time() * 1000 - b["computedAt"] < 24 * 3_600_000
                if not fresh:                                    # le modele valide est recalcule au plus une fois par jour
                    b = bias_engine.analyse(candles, fund)
                    if path and b.get("ready"):
                        path.parent.mkdir(parents=True, exist_ok=True)
                        bias_engine.save(b, path)
                with self.lock:
                    m.bias, m.bias_fund = b, fund
                self.errors.pop(f"biais {sym}", None)
            except Exception as e:
                self.errors[f"biais {sym}"] = f"{type(e).__name__}: {e}"
            try:                                                # V21 : mesure des absorptions sur l'historique du terminal
                self.compute_absorb(sym, candles)
                self.errors.pop(f"absorptions {sym}", None)
            except Exception as e:
                self.errors[f"absorptions {sym}"] = f"{type(e).__name__}: {e}"
        except Exception as e:
            self.errors[f"stats {sym}"] = f"{type(e).__name__}: {e}"
        finally:
            self._stats_running.discard(sym)

    def compute_absorb(self, sym: str, candles) -> None:
        """Mesure des absorptions (V21) : si tu as lance tools/run_absorption_study.py (historique 1 minute de Binance, plusieurs unites de
        temps), son rapport est utilise ; sinon le terminal mesure lui-meme sur son historique 1 h (vrai volume acheteur agressif de
        Binance, depuis 2019) et en 4 h, au plus une fois par jour, et ecrit data_local/reports/absorption_<ACTIF>.json (page Backtest)."""
        m = self.markets[sym]
        base = sym[:-4] if sym.endswith("USDT") else sym
        binance = getattr(self.source, "name", "") == "binance"
        path = Path(self.cfg.data_dir) / "reports" / f"absorption_{base}.json"

        def read(p):
            try:
                return json.loads(p.read_text(encoding="utf-8")) if binance and p.exists() else None
            except (OSError, ValueError):
                return None
        rep = read(path)
        own = rep is not None and rep.get("origin") == "outil" and rep.get("version") == absorb_engine.VERSION
        mine = rep if rep is not None and rep.get("origin") == "terminal" and rep.get("version") == absorb_engine.VERSION \
            and time.time() * 1000 - (rep.get("computedAt") or 0) < 24 * 3_600_000 and (rep.get("bars1h") or 0) >= len(candles) - 48 else None
        if not own:                                              # V22 : rapport de l'outil livre avec le terminal (Binance 1 minute, de 5 min a 4 h)
            shipped = read(ROOT / "reports" / f"absorption_{base}.json")
            if shipped is not None and shipped.get("origin") == "outil" and shipped.get("version") == absorb_engine.VERSION:
                if rep is not None and rep.get("origin") == "terminal":
                    try:
                        path.unlink()                            # ta mesure 1 h / 4 h, plus courte, masquerait le rapport livre dans la page Backtest
                    except OSError:
                        pass
                rep, own, mine = shipped, True, None
        if not own and mine is None:
            if not absorb_engine.has_real_delta(candles):
                with self.lock:
                    m.absorb_study = {}
                return
            t0 = time.time()
            h4 = resample(candles, INTERVAL_MS["4h"])
            if h4 and h4[-1].t + INTERVAL_MS["4h"] > candles[-1].t + H1:
                h4 = h4[:-1]                                     # derniere bougie de 4 h incomplete
            tfs = {"1h": absorb_engine.study(candles), "4h": absorb_engine.study(h4)}
            mine = absorb_engine.report(base, tfs, "Binance (bougies 1 h du terminal, vrai volume acheteur agressif)" if binance else "données simulées",
                                        "terminal", int(time.time() * 1000), round(time.time() - t0, 1))
            mine["bars1h"] = len(candles)
            if binance and any(st.get("ready") for st in tfs.values()):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
        study = dict((mine or {}).get("tfs") or {})
        if own:                                                  # le rapport de l'outil (plus long, plus fin) l'emporte
            study.update({k: v for k, v in (rep.get("tfs") or {}).items() if v and v.get("ready")})
        with self.lock:
            m.absorb_study = study

    def compute_sigval(self, sym, candles, atrs) -> None:
        m = self.markets[sym]
        path = Path(self.cfg.data_dir) / f"signals_{sym}.json" if getattr(self.source, "name", "") == "binance" else None
        params = {"min_struct": self.cfg.signal_min_struct, "valid_hours": self.cfg.signal_valid_hours}
        v = None
        if path and path.exists():
            try:
                v = json.loads(path.read_text(encoding="utf-8"))
                if not (v.get("version") == sigtest.VERSION and v.get("ready") and v["bars"] >= len(candles) - 96
                        and time.time() * 1000 - v["computedAt"] < 24 * 3_600_000
                        and v["params"]["minStruct"] == params["min_struct"] and v["params"]["validHours"] == params["valid_hours"]
                        and v.get("cap") == self.cfg.signal_max_week):
                    v = None
            except (OSError, ValueError, KeyError):
                v = None
        if v is None:
            v = sigtest.replay(candles, atrs, params, max_week=self.cfg.signal_max_week)
            if path and v.get("ready"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(v), encoding="utf-8")
        with self.lock:
            m.sigval = v

    def schedule_stats(self, wait: bool = False) -> None:
        for sym, m in self.markets.items():
            due = time.time() - m.stats_at > self.cfg.stats_refresh_hours * 3600
            if m.ready and due and sym not in self._stats_running and len(m.store.h1) > 24 * 40:
                self._stats_running.add(sym)
                if wait:
                    self.compute_stats(sym)
                else:
                    threading.Thread(target=self.compute_stats, args=(sym,), daemon=True).start()

    # ---------- analyse complete (biais, macro, dominance) ----------
    @staticmethod
    def _daily(candles):
        """Cloture quotidienne UTC a partir de bougies 1h : [(debut du jour en ms, derniere cloture du jour)]."""
        out = {}
        for k in candles:
            out[k.t // DAY * DAY] = k.c
        return sorted(out.items())

    def analysis(self, symbol: str) -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready:
            return {"ready": False}
        hit = self._an_cache.get(symbol)
        if hit and time.time() - hit[0] < 4.0:
            return hit[1]
        now = self.source.now_ms()
        btc = self.markets.get("BTCUSDT")
        with self.lock:
            state = m.state("1h", tpo=False)                        # idees : confluences sans TPO (non mesurees sur l'historique)
            self._an_state[symbol] = (time.time(), state)
            h1 = list(m.store.closed_h1())
            c5 = list(m.store.m5[-288 * 29:])
            c5b = list(btc.store.m5[-288 * 29:]) if btc else []
            h1b = list(btc.store.closed_h1()) if btc else []
            bias_res, fund = m.bias, m.bias_fund
        if bias_res and bias_res.get("ready") and h1 and bias_res["t"] != h1[-1].t:
            try:
                bias_res = bias_engine.repredict(bias_res, h1, fund)
                with self.lock:
                    m.bias = bias_res
            except Exception as e:
                self.errors[f"biais {symbol}"] = f"{type(e).__name__}: {e}"
        snap = self.ext.snapshot() if self.ext else {"calendar": {}, "cross5": {}, "crossD": {}, "fng": [], "cg": None,
                                                     "cg_hist": [], "alt": {}, "altD": {}, "errors": {}, "updated": {}}
        macro_state, new = macro_engine.analyse(now, snap, c5, c5b, symbol, self._daily(h1b))
        macroweek.read_past(macro_state["past"])
        if new and self.ext:
            with self.ext.lock:
                for k, v in new.items():
                    if k in self.ext.calendar:
                        self.ext.calendar[k]["reaction"] = v
            self.ext.save()
        dom = dominance_engine.analyse(snap, (h1b or h1)[-24 * 400:], h1[-24 * 400:], symbol)
        bpub = bias_engine.public(bias_res)
        syn = synth_engine.synthesize(symbol, state["price"], bpub, macro_state, dom, state["context"], state["zones"],
                                      set(state["ladder"]["essential"]))
        c24 = next((k.c for k in reversed(h1) if k.t <= now - DAY), None)
        out = {"ready": True, "symbol": symbol, "t": now, "price": state["price"], "synth": syn, "bias": bpub,
               "context": state["context"], "atrPct": state["atrPct"], "change24": pct(state["price"], c24),
               "spark": [round(k.c, 6) for k in h1[-72:]],
               "macro": macro_state, "dom": dom, "sources": {"errors": snap["errors"], "updated": snap.get("updated", {})},
               "statsReady": bool(m.stats), "biasPending": bias_res is None}
        self._an_cache[symbol] = (time.time(), out)
        return out

    # ---------- bilan macro de la semaine (V18) ----------
    MW_KEEP = 104                                    # semaines gardees dans l'archive (deux ans)
    MW_BACK = 8                                      # semaines passees reconstruites a la demande quand elles ne sont pas archivees

    def _mw_file(self):
        return Path(self.cfg.data_dir) / "macro_weeks.json" if getattr(self.source, "name", "") == "binance" else None

    def _mw_load(self) -> dict:
        f = self._mw_file()
        try:
            d = json.loads(f.read_text(encoding="utf-8")) if f else {}
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _mw_save(self) -> None:
        f = self._mw_file()
        if not f:
            return
        keep = dict(sorted(self.mw_archive.items())[-self.MW_KEEP:])
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def _btc_long(self, snap) -> list:
        """Clotures quotidiennes du bitcoin sur tout l'historique garde par le terminal (bougies 1 h depuis 2019), sinon Binance spot."""
        m = self.markets.get("BTCUSDT")
        if m is not None and m.ready:
            with self.lock:
                h1 = list(m.store.h1)
            return self._daily(h1)
        return [(t // DAY * DAY, c) for t, c in (snap.get("altD") or {}).get("BTCUSDT") or []]

    def _measure(self, slot: str, n: int, fn) -> dict:
        """V69 : mesure historique gardee 6 h, ou jusqu'a l'arrivee d'un nouveau chiffre. Pas prete (page ouverte pendant que l'historique
        du bitcoin se charge encore), elle est retentee au bout d'une minute : avant, elle restait vide pendant 6 h."""
        st = getattr(self, slot)
        if st is None or st[1] != n or time.time() - st[0] > (6 * 3600 if st[2].get("ready") else 60):
            try:
                res = fn()
            except Exception as e:
                res = {"ready": False, "rows": [], "note": f"mesure impossible : {type(e).__name__}"}
            st = (time.time(), n, res)
            setattr(self, slot, st)
        return st[2]

    def _drivers_study(self, snap, crypto, now) -> dict:
        """Le bitcoin dans la semaine qui suit un moteur macro favorable ou defavorable (V18) ; le meme pour le bilan de la semaine et celui du mois."""
        fred = snap.get("fred") or {}
        return self._measure("_mw_study", len(fred.get("WALCL") or []), lambda: macroweek.drivers_study(fred, crypto.get("BTC") or [], now))

    def _regime_study(self, snap, now) -> dict:
        """Ce qu'a fait le bitcoin le mois suivant dans chaque regime macro (V25), recalcule quand l'emploi est publie."""
        fred = snap.get("fred") or {}
        return self._measure("_rg_study", len(fred.get("PAYEMS") or []), lambda: macroview.regime_study(macroview.Data(fred), self._btc_long(snap), now))

    def _wind_study(self, snap, now) -> dict:
        """V69 : ce qu'a fait le bitcoin 1 a 13 semaines apres un vent macro favorable, neutre ou defavorable."""
        fred = snap.get("fred") or {}
        return self._measure("_wd_study", len(fred.get("WALCL") or []), lambda: macroweek.wind_study(fred, self._btc_long(snap), now))

    def _impact(self, snap, now, rep, end) -> dict | None:
        """V69 : pour un bilan, ce qu'a fait le bitcoin apres un vent comme le sien, avec ses cours des trois mois precedents (pour le graphique)."""
        try:
            imp = macroweek.impact(self._wind_study(snap, now), rep["verdict"]["score"])
            if imp:
                px = [x for x in self._btc_long(snap) if x[0] < end][-92:]
                imp.update({"past": [[t, p] for t, p in px], "price": px[-1][1] if px else None, "t": min(now, end)})
            return imp
        except Exception as e:
            self.errors["impact macro"] = f"{type(e).__name__}: {str(e)[:120]}"
            return None

    def _with_impact(self, rep, now, end) -> dict:
        """V69 : un bilan archive avant la V69 n'a pas la mesure de moyen terme : ajoutee a la lecture, l'archive reste telle quelle."""
        if rep.get("impact") or not (rep.get("verdict") or {}).get("label"):
            return rep
        return {**rep, "impact": self._impact(self.ext.snapshot() if self.ext else {}, now, rep, end)}

    def _crypto_daily(self, snap) -> dict:
        """Clotures quotidiennes du bitcoin, de l'ether et de solana : paires suivies par le terminal (a jour), sinon paires alt/BTC de Binance."""
        out = {}
        for name, sym in (("BTC", "BTCUSDT"), ("ETH", "ETHUSDT"), ("SOL", "SOLUSDT")):
            m = self.markets.get(sym)
            if m is not None and m.ready:
                with self.lock:
                    h1 = list(m.store.h1[-24 * 1200:])
                out[name] = self._daily(h1)
        altD, alt = snap.get("altD") or {}, snap.get("alt") or {}
        if "BTC" not in out and altD.get("BTCUSDT"):
            out["BTC"] = [(t // DAY * DAY, c) for t, c in altD["BTCUSDT"]]
        btc = dict(out.get("BTC") or [])
        for name, pair in (("ETH", "ETHBTC"), ("SOL", "SOLBTC")):
            if name in out or not altD.get(pair):
                continue
            d = {t // DAY * DAY: c for t, c in altD[pair]}
            d.update({t // DAY * DAY: c for t, c in alt.get(pair) or []})          # heures recentes : la journee en cours
            out[name] = sorted((t, c * btc[t]) for t, c in d.items() if t in btc)
        return out

    def macro_week(self, key: str | None = None) -> dict:
        """Bilan d'une semaine (cle = lundi « AAAA-MM-JJ », semaine en cours par defaut). Semaine en cours : recalculee au plus toutes les
        5 minutes et archivee. Semaine passee : l'archive si elle existe (version finale), sinon reconstruite apres coup (au plus MW_BACK semaines)."""
        now = self.source.now_ms()
        cur = macroweek.week_start(now)
        ws = macroweek.parse_week(key) if key else cur
        if ws > cur:
            raise ValueError("semaine à venir : pas encore de bilan")
        k = macroweek.week_key(ws)
        arch = self.mw_archive.get(k)
        if arch and arch.get("final"):
            return self._with_impact(arch, now, ws + macroweek.WEEK)
        if ws < cur - self.MW_BACK * macroweek.WEEK and not arch:
            raise KeyError(f"pas de bilan archivé pour la semaine du {k}")
        stamp = tuple(sorted((self.ext.updated or {}).items())) if self.ext else ()   # une source s'est mise a jour : on recalcule
        hit = self._mw_cache.get(k)
        if hit and time.time() - hit[0] < (300 if hit[1].get("impact") else 60) and hit[2] == stamp:
            return hit[1]
        with self._mw_lock:
            snap = self.ext.snapshot() if self.ext else {}
            crypto = self._crypto_daily(snap)
            study = self._drivers_study(snap, crypto, now)
            rot = (snap.get("indicators") or {}).get("rotation")
            rtext = ""
            if rot:
                try:
                    from engine import rotation
                    rtext = rotation.reading(rot)["text"]
                except Exception:
                    rtext = ""
            rep = macroweek.build(ws, now, snap.get("fred") or {}, snap.get("calendar") or {}, snap.get("crossD") or {}, crypto,
                                  snap.get("cg_hist"), snap.get("fng"), rot, rtext, study,
                                  reconstructed=None if ws == cur or arch is None else bool(arch.get("reconstructed")))
            try:                                     # V25 : vision d'ensemble (regime, surprises, Fed, semaine a venir), en tete du bilan
                tv = min(now, ws + macroweek.WEEK)
                rep["view"] = macroview.build(tv, snap.get("fred") or {}, snap.get("calendar") or {}, snap.get("fed") or {}, crypto, rep["verdict"],
                                              study, self._regime_study(snap, now), lagged=ws != cur)
                rep["summary"] = macroweek.summary_text(rep)
            except Exception as e:
                rep["view"] = None
                self.errors["vision macro"] = f"{type(e).__name__}: {str(e)[:120]}"
            rep["impact"] = self._impact(snap, now, rep, ws + macroweek.WEEK)
            rep["sources"] = {"fredErrors": snap.get("fredErrors") or {}, "errors": {k2: v for k2, v in (snap.get("errors") or {}).items()
                                                                                      if k2 in ("fred", "calendar", "crossD", "cg", "fng")},
                              "fredUpdated": (snap.get("updated") or {}).get("fred")}
            if arch:                                 # garder le commentaire de Claude et l'etat d'envoi deja enregistres
                for f in ("comment", "sentAt"):
                    if arch.get(f):
                        rep[f] = arch[f]
            self._freeze_actuals(rep)
            self._mw_cache[k] = (time.time(), rep, stamp)
            if not rep["reconstructed"] or arch:
                self.mw_archive[k] = rep
                self._mw_save()
            return rep

    def _freeze_actuals(self, rep) -> None:
        """Les chiffres publies retrouves sont gardes dans l'archive du calendrier : ils ne changeront plus avec les revisions ulterieures."""
        if not self.ext:
            return
        with self.ext.lock:
            for e in rep["events"]:
                if e.get("actual") and e["id"] in self.ext.calendar and not self.ext.calendar[e["id"]].get("actual"):
                    self.ext.calendar[e["id"]]["actual"] = e["actual"]

    # ---------- analyse macro du mois (V25) ----------
    MM_KEEP = 36                                     # mois gardes dans l'archive (trois ans)
    MM_BACK = 3                                      # mois passes reconstruits a la demande quand ils ne sont pas archives

    def _mm_file(self):
        return Path(self.cfg.data_dir) / "macro_months.json" if getattr(self.source, "name", "") == "binance" else None

    def _mm_load(self) -> dict:
        f = self._mm_file()
        try:
            d = json.loads(f.read_text(encoding="utf-8")) if f else {}
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _mm_save(self) -> None:
        f = self._mm_file()
        if not f:
            return
        keep = dict(sorted(self.mm_archive.items())[-self.MM_KEEP:])
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def macro_month(self, key: str | None = None) -> dict:
        """Analyse d'un mois (cle « AAAA-MM », mois en cours par defaut) : recalculee au plus toutes les 10 minutes et archivee ;
        mois passe : l'archive si elle est finale, sinon reconstruite apres coup (au plus MM_BACK mois)."""
        now = self.source.now_ms()
        cur = macromonth.month_start(now)
        ms = macromonth.parse_month(key) if key else cur
        if ms > cur:
            raise ValueError("mois à venir : pas encore d'analyse")
        k = macromonth.month_key(ms)
        arch = self.mm_archive.get(k)
        if arch and arch.get("final"):
            return self._with_impact(arch, now, macromonth.next_month(ms))
        back = cur
        for _ in range(self.MM_BACK):
            back = macromonth.parse_month(macromonth.month_key(back - DAY))
        if ms < back and not arch:
            raise KeyError(f"pas d'analyse archivée pour {macromonth.month_label(ms)}")
        stamp = tuple(sorted((self.ext.updated or {}).items())) if self.ext else ()
        hit = self._mm_cache.get(k)
        if hit and time.time() - hit[0] < (600 if hit[1].get("impact") else 60) and hit[2] == stamp:
            return hit[1]
        with self._mw_lock:
            snap = self.ext.snapshot() if self.ext else {}
            crypto = self._crypto_daily(snap)
            study = self._drivers_study(snap, crypto, now)              # V69 : avant, vide tant que la page de la semaine n'avait pas ete ouverte
            rep = macromonth.build(ms, now, snap.get("fred") or {}, snap.get("calendar") or {}, snap.get("fed") or {}, snap.get("imf") or {},
                                   snap.get("crossD") or {}, crypto, study, self._regime_study(snap, now),
                                   reconstructed=None if ms == cur or arch is None else bool(arch.get("reconstructed")))
            rep["impact"] = self._impact(snap, now, rep, macromonth.next_month(ms))
            rep["sources"] = {"fredErrors": snap.get("fredErrors") or {}, "fedErrors": (snap.get("fed") or {}).get("errors") or [],
                              "calendarSource": (snap.get("fed") or {}).get("calSrc") or "",
                              "errors": {k2: v for k2, v in (snap.get("errors") or {}).items() if k2 in ("fred", "calendar", "crossD", "fed", "imf")},
                              "updated": {k2: v for k2, v in (snap.get("updated") or {}).items() if k2 in ("fred", "calendar", "fed", "imf")}}
            if arch:                                 # recherche de Claude (rapports des banques) et etat d'envoi deja enregistres
                for f in ("banks", "sentAt"):
                    if arch.get(f):
                        rep[f] = arch[f]
                if rep.get("banks"):
                    rep["summary"] = macromonth.summary_text(rep)
            self._mm_cache[k] = (time.time(), rep, stamp)
            if not rep["reconstructed"] or arch:
                self.mm_archive[k] = rep
                self._mm_save()
            return rep

    def macro_months(self) -> dict:
        """Mois disponibles : archives, plus les MM_BACK derniers (reconstructibles), du plus recent au plus ancien."""
        now = self.source.now_ms()
        cur = macromonth.month_start(now)
        keys, m = set(self.mm_archive), cur
        for _ in range(self.MM_BACK + 1):
            keys.add(macromonth.month_key(m))
            m = macromonth.parse_month(macromonth.month_key(m - DAY))
        out = []
        for k in sorted(keys, reverse=True):
            a = self.mm_archive.get(k) or {}
            out.append({"month": k, "label": macromonth.month_label(macromonth.parse_month(k)), "current": k == macromonth.month_key(cur),
                        "archived": k in self.mm_archive, "final": bool(a.get("final")), "tone": (a.get("medium") or {}).get("label"), "banks": bool(a.get("banks"))})
        return {"months": out, "current": macromonth.month_key(cur)}

    def macro_month_banks(self, key: str, banks: dict) -> None:
        """Recherche de Claude (rapports des banques, discussion de la Fed) rangee avec l'analyse du mois."""
        rep = self.macro_month(key)
        rep["banks"] = banks
        rep["summary"] = macromonth.summary_text(rep)
        k = rep["month"]
        self.mm_archive[k] = rep
        hit = self._mm_cache.get(k)
        if hit:
            hit[1]["banks"] = banks
        self._mm_save()

    def macro_month_mark_sent(self, key: str, t: float) -> None:
        rep = self.mm_archive.get(key)
        if rep is not None:
            rep["sentAt"] = t
            self._mm_save()

    def macro_weeks(self) -> dict:
        """Semaines disponibles : archivees, plus les MW_BACK dernieres (reconstructibles), de la plus recente a la plus ancienne."""
        now = self.source.now_ms()
        cur = macroweek.week_start(now)
        keys = set(self.mw_archive) | {macroweek.week_key(cur - i * macroweek.WEEK) for i in range(self.MW_BACK + 1)}
        out = []
        for k in sorted(keys, reverse=True):
            a = self.mw_archive.get(k) or {}
            v = a.get("verdict") or {}
            out.append({"week": k, "current": k == macroweek.week_key(cur), "archived": k in self.mw_archive, "final": bool(a.get("final")),
                        "label": v.get("label"), "score": v.get("score"), "comment": bool(a.get("comment"))})
        return {"weeks": out, "current": macroweek.week_key(cur)}

    def macro_week_comment(self, key: str, comment: dict) -> None:
        rep = self.macro_week(key)
        rep["comment"] = comment
        k = rep["week"]
        self.mw_archive[k] = rep
        hit = self._mw_cache.get(k)
        if hit:
            hit[1]["comment"] = comment
        self._mw_save()

    def macro_week_mark_sent(self, key: str, t: float) -> None:
        rep = self.mw_archive.get(key)
        if rep is not None:
            rep["sentAt"] = t
            self._mw_save()

    # ---------- idees de trade ----------
    def trade_candles(self, symbol: str, a: int, b: int):
        """Bougies (t, ouverture, haut, bas, cloture) entre a et b pour la fiche d'une idee (page Historique) : 5 min si elles couvrent encore
        la periode (70 jours gardes), sinon 1 h. Renvoie (resolution en ms, liste)."""
        m = self.markets.get(symbol)
        if m is None or not m.ready:
            return 300_000, []
        with self.lock:
            fine = m.store.fine_m5()
            if fine and fine[0].t <= a:
                lo = bisect_left([k.t for k in fine], a)
                return 300_000, [(k.t, k.o, k.h, k.l, k.c) for k in fine[lo:] if k.t <= b]
            return 3_600_000, [(k.t, k.o, k.h, k.l, k.c) for k in m.store.h1 if a <= k.t <= b]

    def last_price(self, symbol: str):
        m = self.markets.get(symbol)
        if m is None or not m.ready or not m.store.m5:
            return None
        return m.store.m5[-1].c

    def all_m5(self, symbol: str) -> list:
        """Toutes les bougies 5 min gardees [(t, haut, bas, cloture)] (journal detaille des idees d'avant V24)."""
        m = self.markets.get(symbol)
        if m is None or not m.ready:
            return []
        with self.lock:
            return [(k.t, k.h, k.l, k.c) for k in m.store.fine_m5()]

    def recent_m5(self, symbol: str, since_ms: int) -> list:
        """Bougies 5 min [(t, haut, bas, cloture)] depuis since_ms (suivi des idees ouvertes). V68 : au-dela des 29 jours de bougies recentes
        (terminal reste eteint longtemps), les bougies plus anciennes gardees (70 jours) completent."""
        m = self.markets.get(symbol)
        if m is None or not m.ready:
            return []
        out = []
        with self.lock:
            src = m.store.m5
            if src and src[0].t > since_ms - 300_000:
                src = m.store.fine_m5()
            for k in reversed(src):
                if k.t < since_ms - 300_000:
                    break
                out.append((k.t, k.h, k.l, k.c))
        return out[::-1]

    def _idea_probs(self, symbol, idea, zp, h1, atrs, tab):
        out = {}
        if tab and idea["entryType"] == "limite":
            d, direction = idea["distAtr"], "down" if idea["side"] == "long" else "up"
            out["fill"] = {"p24": reach_prob(tab, d, direction, 24), "p72": reach_prob(tab, d, direction, 72)}
        a, e = idea["atr"], idea["entry"]
        tp_a, sl_a = max(0.1, round(abs(idea["tp1"] - e) / a, 1)), max(0.1, round(abs(e - idea["stop"]) / a, 1))
        key = (symbol, idea["side"], tp_a, sl_a)
        hit = self._fp_cache.get(key)
        if hit is None or time.time() - hit[0] > 6 * 3600:
            a_pct = a / idea["price"] * 100.0
            res = bias_engine.plan(h1, atrs, idea["side"], tp_a * a_pct, sl_a * a_pct, 72, idea["price"], a)
            if len(self._fp_cache) > 200:
                self._fp_cache.clear()
            hit = self._fp_cache[key] = (time.time(), res)
        out["plan"] = hit[1]
        if zp:
            out["bounce"], out["baseBounce"] = zp.get("bounce"), zp.get("base")
        return out

    @property
    def report_dirs(self):
        return [ROOT / "reports", Path(self.cfg.data_dir) / "reports"]

    def regime(self, symbol: str):
        """Tendance de fond (moyennes 50 j / 200 j sur les clotures horaires fermees), mise en memoire tant qu'une nouvelle bougie n'est pas fermee."""
        m = self.markets.get(symbol)
        if m is None or not m.ready:
            return None
        with self.lock:
            h1 = m.store.closed_h1()
            key = (len(h1), h1[-1].t if h1 else 0)
            hit = self._regime_cache.get(symbol)
            if hit and hit[0] == key:
                return hit[1]
            st = trend_engine.state([k.c for k in h1[-trend_engine.SLOW_DAYS * 24:]])
        self._regime_cache[symbol] = (key, st)
        return st

    def evidence(self, symbol: str):
        hit = self._ev_cache.get(symbol)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
        ev = reports_mod.evidence(self.report_dirs, symbol)
        self._ev_cache[symbol] = (time.time(), ev)
        return ev

    def div_report(self):
        """Rapport des divergences V32 (tools/run_div_study.py : SOL, BTC, ETH ensemble), ou None."""
        hit = self._flow_rep.get("div")
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        rep = reports_mod.load(self.report_dirs, "ALL", "div")
        self._flow_rep["div"] = (time.time(), rep)
        return rep

    def signals(self, symbol: str) -> dict:
        """Idées de trade du moment (V32) : DIVERGENCES prix / intérêt ouvert / CVD sur 1 jour, 4 heures et 1 heure (engine/flowstrat.py),
        mêmes règles que la mesure. Seules les unités de temps que la mesure ne rejette pas envoient des idées."""
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready or not self.cfg.signal_on:
            return {"ready": False, "symbol": symbol, "on": self.cfg.signal_on}
        with self.lock:
            h1 = list(m.store.closed_h1()[-24 * 120:])
            key = (h1[-1].t if h1 else 0, m.store.oi_t[-1] if m.store.oi_t else 0)
            price = m.store.h1[-1].c if m.store.h1 else None
        hit = self._sig_cache.get(symbol)
        if hit and hit[0] == key and time.time() - hit[1] < 60:
            return {**hit[2], "price": price}
        cfg = self.cfg
        rep = self.div_report()
        status = {tf: flowstrat.tf_status(rep, tf) for tf in flowstrat.DIV_TFS}
        out = {"ready": True, "on": True, "symbol": symbol, "t": self.source.now_ms(), "price": price, "ideas": [], "rejected": [], "minScore": cfg.signal_min_score,
               "maxWeek": cfg.signal_max_week, "leverage": cfg.signal_leverage, "warm": False, "strategy": "divergences",
               "validated": any(v["send"] for v in status.values()), "status": status, "tfs": {}, "recent": [], "table": self.flow_table(rep)}
        try:
            with self.lock:
                live_oi = dict(m.store.oi)
            if not h1:
                raise ValueError("bougies manquantes")
            b1h = fine.from_candles(h1, H1)
            extra = self.oi_extra.get(symbol)
            oi = flowstrat.live_oi(b1h, live_oi, extra() if extra else {})
            sig = flowstrat.live_signals(flowstrat.LiveData(b1h, None), oi)
            if not sig.get("ready"):
                out["why"] = sig.get("why")
            else:
                out["warm"] = True
                rec = []
                for tf, v in sig["tfs"].items():
                    last = v["events"][-1] if v["events"] else None
                    out["tfs"][tf] = {"t": v["t"], "next": v["next"], "last": self._div_brief(last)}
                    for e in v["latest"]:
                        i = flowstrat.idea(e, symbol, price, status[tf], cfg.signal_leverage)
                        if i:
                            out["ideas"].append(i)
                    rec += [self._div_brief(e) for e in v["events"][-6:]]
                out["ideas"].sort(key=lambda i: (0 if i["eligible"] else 1, -i["score"]))
                out["recent"] = sorted(rec, key=lambda r: r["t"])[-18:]
            self.errors.pop(f"idées {symbol}", None)
        except Exception as e:
            self.errors[f"idées {symbol}"] = f"{type(e).__name__}: {e}"
            out["why"] = f"calcul indisponible ({type(e).__name__})"
        self._sig_cache[symbol] = (key, time.time(), out)
        return out

    @staticmethod
    def _div_brief(e):
        if not e:
            return None
        return {"t": e["t"], "tf": e["tf"], "state": flowstrat.skey(e["st"]), "name": flowstrat.STATES[e["st"]][0],
                "side": {1: "long", -1: "short", 0: None}[flowstrat.reaction(e["st"])], "level": e["lvl"], "src": e["src"], "price": e["price"],
                "oiChg": e["oiChg"], "cvdImb": e["cvdImb"]}

    def flow_table(self, rep) -> list:
        """Les 8 combinaisons, leur lecture, la réaction retenue et ce qu'elle a donné (SOL, BTC, ETH ensemble), unité de temps par unité de temps."""
        out = []
        for st in flowstrat.ORDER:
            k = flowstrat.skey(st)
            react = flowstrat.react_of(st)
            meas = {}
            for tf in flowstrat.DIV_TFS:
                r = next((x for x in (((rep or {}).get("tfs") or {}).get(tf) or {}).get("matrix", []) if x["state"] == k), None)
                if r and react:
                    meas[tf] = {"is": r[react]["is"], "oos": r[react]["oos"]}
            out.append({"state": k, "name": flowstrat.STATES[st][0], "reading": flowstrat.STATES[st][1], "action": flowstrat.ACTION[st],
                        "side": {1: "long", -1: "short"}.get(flowstrat.reaction(st)), "react": react, "measure": meas})
        return out

    def _trend_brief(self, sym):
        r = self.regime(sym)
        return {"regime": r["regime"], "label": r["label"], "distFast": r["distFast"], "distSlow": r["distSlow"]} if r and r.get("ready") else None

    def _idea_brief(self, sym):
        """Meilleure idee du moment (resume pour la vue d'ensemble)."""
        try:
            sg = self.signals(sym)
        except Exception:
            return None
        if not sg.get("ready") or not sg["ideas"]:
            return {"n": 0} if sg.get("ready") else None
        best = sg["ideas"][0]
        return {"n": sum(1 for i in sg["ideas"] if i["eligible"]), "key": best["key"], "atr": best.get("atr"), "warm": sg.get("warm"),
                "side": best["side"], "score": best["score"], "entry": best["entry"],
                "stop": best["stop"], "tp1": best["tp1"], "eligible": best["eligible"], "hold": best["hold"][:1], "gates": [str(g) for g in (best.get("gates") or [])][:2],
                "kind": best.get("kind"), "tf": best.get("tf"), "signalT": best.get("signalT"), "price": sg.get("price"),      # V68 : « trop tard » se juge pareil partout
                "align": best.get("align"), "minScore": sg["minScore"], "direction": getattr(self.cfg, "signal_direction", "both")}

    def _absorb_brief(self, symbol: str):
        """Absorption FORTE la plus recente en 4 h (3 dernieres bougies) ou en 1 h (6 dernieres), avec la mesure faite sur ce marche (V21)."""
        m = self.markets.get(symbol)
        if m is None or not m.ready:
            return None
        with self.lock:
            for tf, back in (("4h", 3), ("1h", 6)):
                a = m.absorptions(tf)
                if not a["real"]:
                    return {"real": False}
                step = INTERVAL_MS[tf]
                last = max((e for e in a["events"] if e.get("strong") and e["t"] >= self.source.now_ms() - (back + 1) * step), key=lambda e: e["t"], default=None)
                if last:
                    return {"real": True, "tf": tf, "event": last, "study": a["study"], "studyTf": a["studyTf"], "simulated": a["simulated"],
                            "base": symbol[:-4] if symbol.endswith("USDT") else symbol, "now": self.source.now_ms()}
        return {"real": True, "event": None}

    def gex_brief(self, symbol: str, levels, price, atr, scope: str = "all", src: str = "all"):
        """V26 : exposition gamma des options BTC (Deribit) et ses confluences avec les VWAP et VWAP ancres ; BTC seulement (le marche des
        options sur SOL est trop petit pour peser)."""
        if symbol != "BTCUSDT" or not self.ext:
            return None
        try:
            opt = ((self.ext.snapshot().get("derivs") or {}).get("options") or {}).get("BTC")
            return gamma_engine.brief(opt, levels or [], price, atr, self.source.now_ms(), scope, src)
        except Exception as e:                                           # le gamma ne doit jamais empecher l'affichage du graphique
            return {"error": f"{type(e).__name__}: {e}"}

    def gex_page(self, scope: str = "all", src: str = "all") -> dict:
        """V40 : onglet GEX : le gamma des options BTC en entier pour une page a part (profil par strike, niveaux, regime, flux de
        couverture, mouvement attendu, echeances, bourses, comparaison des choix d'echeances). BTC seulement : c'est le seul marche
        d'options assez gros ; il sert aussi de repere pour SOL."""
        if not self.ext:
            return {"ok": False, "why": "dérivés désactivés (réglage du terminal)"}
        try:
            snap = self.ext.snapshot()
            dv = snap.get("derivs") or {}
            opt = (dv.get("options") or {}).get("BTC")
            if not opt:
                errs = snap.get("errors") or {}
                return {"ok": False, "why": "options BTC pas encore chargées" + (f" ({errs.get('options')})" if errs.get("options") else "")}
            m = self.markets.get("BTCUSDT")
            price = m.price() if m is not None and m.ready else None
            ast = self._an_state.get("BTCUSDT")
            b = gamma_engine.brief(opt, ast[1]["levels"] if ast else [], price, ast[1]["atr"] if ast else None, self.source.now_ms(), scope, src)
            if not b or b.get("error"):
                return {"ok": False, "why": (b or {}).get("error") or "gamma indisponible"}
            sets = (opt.get("gexSets") or {}).get(b["src"]) or {}
            keep = ("total", "flip", "callWall", "putWall", "absGamma", "n", "expiries", "frontExpiry", "nearShare")
            compare = {sc: ({k: g.get(k) for k in keep} | {"flow2": next((f for f in g.get("flows") or [] if f["pct"] == 2.0), None)} if g else None)
                       for sc, g in sets.items()}
            exps = [{k: e.get(k) for k in ("expiry", "daysLeft", "maxPain", "putCall", "oiUsd", "calls", "puts")} for e in opt.get("expiries") or []]
            dvol = (dv.get("dvol") or {}).get("BTC")
            return {"ok": True, "brief": b, "compare": compare, "expiries": exps, "putCall": opt.get("putCall"), "oiUsd": opt.get("oiUsd"),
                    "dvol": {k: dvol.get(k) for k in ("value", "chg24h", "chg7d", "rank")} if dvol else None, "price": price or b["spot"],
                    "regime": gamma_engine.regime_text(b), "note": gamma_engine.chip_value(b)[1]}
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ok": False, "why": f"{type(e).__name__}: {e}"}

    def lecture(self, symbol: str) -> dict:
        """L'essentiel du marche pour cette paire en une page (engine/lecture.py) : tendance, idee, ce qui arrive, positionnement, derives, macro, liquidite."""
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready:
            return {"ready": False}
        an = self.analysis(symbol)
        now = self.source.now_ms()
        snap = self.ext.snapshot() if self.ext else {}
        dv = snap.get("derivs") or {}
        base = symbol[:-4] if symbol.endswith("USDT") else symbol
        ocoin = base if base in ("BTC", "ETH") else "BTC"            # options et base : Deribit ne cote que le BTC et l'ETH ; sinon le BTC sert de repere au marche crypto
        rep = reports_mod.load(self.report_dirs, "BTC", "indicators")
        levels = {r["key"]: r["level"] for r in (rep or {}).get("rows", [])}
        macro = an.get("macro") or {}
        d = {"symbol": symbol, "price": an["price"], "change24": an.get("change24"), "now_ms": now, "ctx": an["context"], "synth": an["synth"], "macro": macro,
             "fng": macro.get("fng"), "dom": {"btc_d": ((an["dom"].get("cg") or {}).get("btc_d")), "regime": (an["dom"].get("regime") or {}).get("name")},
             "trend": self._trend_brief(symbol), "idea": self._idea_brief(symbol), "perps": ((dv.get("perps") or {}).get(symbol) or {}).get("rows"),
             "options": (dv.get("options") or {}).get(ocoin), "optionsCoin": ocoin, "dvol": (dv.get("dvol") or {}).get(ocoin),
             "futures": ((dv.get("futures") or {}).get(ocoin) or {}).get("rows"), "indicators": snap.get("indicators"), "indicatorLevels": levels, "rotationReport": reports_mod.load(self.report_dirs, "BTC", "rotation"),
             "squeezeReport": reports_mod.load(self.report_dirs, base, "squeeze") or reports_mod.load(self.report_dirs, "BTC", "squeeze"), "sources": an.get("sources"),
             "macroWeek": self.mw_archive.get(macroweek.week_key(macroweek.week_start(now))), "absorb": self._absorb_brief(symbol)}
        ast = self._an_state.get(symbol)
        d["gex"] = self.gex_brief(symbol, ast[1]["levels"] if ast else [], an["price"], ast[1]["atr"] if ast else None)
        out = lecture_engine.build(d)
        out["symbol"] = symbol
        return out

    def prices(self) -> dict:
        """V69 : prix et variation sur 24 h de chaque paire (pastilles de la barre du haut) : aucune analyse, réponse de quelques octets."""
        now, out = self.source.now_ms(), []
        for sym, m in self.markets.items():
            if not m.ready:
                out.append({"symbol": sym, "ready": False})
                continue
            p = m.price()
            c24 = next((k.c for k in reversed(m.store.h1) if k.t <= now - DAY), None)          # même calcul que la page (analysis)
            out.append({"symbol": sym, "ready": True, "price": p, "change24": pct(p, c24)})
        return {"ready": True, "t": now, "symbols": out}

    def overview(self) -> dict:
        """Vue d'ensemble : une carte par paire (prix, biais, niveaux essentiels, contexte) + macro, dominance, sentiment."""
        syms, first = [], None
        for sym, m in self.markets.items():
            if not m.ready:
                syms.append({"symbol": sym, "ready": False})
                continue
            an = self.analysis(sym)
            first = first or an
            ctx = an["context"]
            sy = an["synth"]
            syms.append({"symbol": sym, "ready": True, "price": an["price"], "change24": an["change24"], "atrPct": an["atrPct"],
                         "spark": an["spark"], "synth": {k: sy[k] for k in ("direction", "label", "score", "confidence", "validated", "pUp24", "pUp4", "base24", "levels", "invalidation")},
                         "regime": (ctx.get("regime") or {}).get("label"), "funding": (ctx.get("funding") or {}).get("now"),
                         "oi24": (ctx.get("oi") or {}).get("d24h"), "buy24": (ctx.get("cvd") or {}).get("buy24h"),
                         "ls": ((ctx.get("ls") or {}).get("global") or {}).get("now"),
                         "history": {"bars": (an["bias"] or {}).get("bars"), "since": (an["bias"] or {}).get("since")},
                         "idea": self._idea_brief(sym), "trend": self._trend_brief(sym)})
        g = {}
        if first:
            m = first["macro"]
            g = {"macro": {"score": m["score"], "label": m["label"], "risk": m["risk"], "lines": [l for l in m["lines"][:3]],
                           "upcoming": [{k: e[k] for k in ("id", "t", "label", "impact", "forecast", "previous")} for e in m["upcoming"][:4]]},
                 "fng": m.get("fng") and {k: m["fng"][k] for k in ("value", "label", "d7")},
                 "dom": {"btc_d": ((first["dom"].get("cg") or {}).get("btc_d")), "regime": (first["dom"].get("regime") or {}).get("name"),
                         "tone": (first["dom"].get("regime") or {}).get("tone")},
                 "sources": first["sources"]}
        return {"ready": True, "t": self.source.now_ms(), "symbols": syms, **g}

    def get_heat(self, symbol: str, hours: float | None = None) -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready:
            return {"ready": False}
        with self.lock:
            return m.heat(hours)

    def strategy(self, symbol: str) -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if not m.ready:
            return {"ready": False, "symbol": symbol}
        with self.lock:
            out = m.strategy_view()
        out["regime"] = self.regime(symbol)
        out["report"] = reports_mod.strategy_summary(self.report_dirs, symbol)
        out["avwapReport"] = reports_mod.strategy_summary(self.report_dirs, symbol, "avwap")
        return out

    def get_state(self, symbol: str, tf: str, gex_scope: str = "all", gex_src: str = "all") -> dict:
        m = self.markets.get(symbol)
        if m is None:
            raise KeyError(f"symbole inconnu : {symbol}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"symbol": symbol, "tf": tf, "ready": False, "error": self.errors.get(symbol, "chargement des donnees...")}
        with self.lock:
            st = m.state(tf)
        st["ready"] = True
        st["error"] = self.errors.get(symbol)
        st["gex"] = self.gex_brief(symbol, st.get("levels"), st.get("price"), st.get("atr"), gex_scope, gex_src)
        st["lastUpdate"] = self.last_update
        return st
