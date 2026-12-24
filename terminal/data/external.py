"""Donnees externes (V3), toutes gratuites et sans cle : calendrier economique (consensus), actifs de reference
(dollar, taux US, indices, or, VIX via Yahoo), dominance du Bitcoin (CoinGecko, repli CoinPaprika), indice
Fear & Greed, et paires alt/BTC de Binance spot (historique reel de la force des altcoins face au BTC).
Chaque element peut tomber en panne sans arreter les autres : l'erreur est gardee et affichee."""
from __future__ import annotations
import hashlib
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .base import DataError
from . import fed as fed_mod
from . import fred as fred_mod
from . import imf as imf_mod
from . import net
from .derivs import BYBIT, DERIBIT, HYPER, OKX, DerivMixin, SimDerivMixin, compare_view
from .files import write_text
from .opendata import OpenData

FF_URL = "https://nfs.faireconomy.media"
YAHOO = "https://query1.finance.yahoo.com"
COINGECKO = "https://api.coingecko.com"
PAPRIKA = "https://api.coinpaprika.com"
ALTERNATIVE = "https://api.alternative.me"
SPOT = "https://api.binance.com"

# nom affiche -> symbole Yahoo (futures / indices : ils cotent presque 24 h, utile autour des annonces)
CROSS = {"DXY": "DX-Y.NYB", "US10Y": "^TNX", "SPX": "ES=F", "NDX": "NQ=F", "VIX": "^VIX", "GOLD": "GC=F"}
ALT_PAIRS = ("ETHBTC", "SOLBTC", "BNBBTC", "XRPBTC", "ADABTC", "DOGEBTC", "AVAXBTC", "LINKBTC")
IMPACT = {"high": 3, "medium": 2, "low": 1}


def http_json(url: str, timeout: float = 15.0, retries: int = 2, headers: dict | None = None):
    last = None
    h = {"User-Agent": "Mozilla/5.0 (liq-terminal/3.0)", "Accept": "application/json", **net.ACCEPT, **(headers or {})}
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
                return json.loads(net.body(r).decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = net.error_text(e, 120)
            e.close()
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                last = f"HTTP {e.code}"
                continue
            raise DataError(f"HTTP {e.code} ({url.split('?')[0]}) {body}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
    raise DataError(f"injoignable : {url.split('?')[0]} ({last})")


def http_text(url: str, timeout: float = 20.0, retries: int = 2) -> str:
    """Page ou flux texte (site de la Fed) ; memes reprises que http_json."""
    last = None
    h = {"User-Agent": "Mozilla/5.0 (Liq Terminal)", "Accept": "text/html,application/xml,application/rss+xml,*/*", **net.ACCEPT}
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
                return net.body(r, 3_000_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            e.close()
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                last = f"HTTP {e.code}"
                continue
            raise DataError(f"HTTP {e.code} ({url.split('?')[0]})") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))
    raise DataError(f"injoignable : {url.split('?')[0]} ({last})")


def parse_num(s):
    """'0.3%' -> (0.3, '%') ; '227K' -> (227.0, 'K') ; '<0.1%' -> (0.1, '%') ; '' -> (None, '')."""
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*([%KMBT])?", "" if s is None else str(s))
    return (float(m.group(1)), m.group(2) or "") if m else (None, "")


def normalize_event(raw: dict):
    """Evenement du flux ForexFactory -> dict commun (heure en ms UTC, impact 0-3, valeurs numeriques)."""
    try:
        t = int(datetime.fromisoformat(raw["date"]).timestamp() * 1000)
    except (KeyError, ValueError):
        return None
    title, cur = str(raw.get("title", "")).strip(), str(raw.get("country", "")).strip().upper()
    imp = IMPACT.get(str(raw.get("impact", "")).lower(), 0)
    fnum, unit = parse_num(raw.get("forecast"))
    pnum, unit2 = parse_num(raw.get("previous"))
    return {"id": hashlib.sha1(f"{cur}|{title}|{t}".encode()).hexdigest()[:12], "t": t, "country": cur, "title": title,
            "impact": imp, "forecast": str(raw.get("forecast") or ""), "previous": str(raw.get("previous") or ""),
            "fnum": fnum, "pnum": pnum, "unit": unit or unit2}


class RealProviders(DerivMixin):
    def __init__(self, ff=FF_URL, yahoo=YAHOO, coingecko=COINGECKO, paprika=PAPRIKA, alt=ALTERNATIVE, spot=SPOT, deribit=DERIBIT, bybit=BYBIT, okx=OKX, hyper=HYPER,
                 fred=fred_mod.FRED, fed=fed_mod.FED, imf=imf_mod.IMF):
        self.ff, self.yahoo, self.cg, self.pp, self.alt, self.spot = (u.rstrip("/") for u in (ff, yahoo, coingecko, paprika, alt, spot))
        self.deribit, self.bybit, self.okx, self.hyper = (u.rstrip("/") for u in (deribit, bybit, okx, hyper))
        self.fred_base = fred.rstrip("/")
        self.fed_base, self.imf_base = fed.rstrip("/"), imf.rstrip("/")

    def fed_text(self, path_or_url: str) -> str:
        """Flux ou page du site de la Fed (V25). Seules les adresses de ce site sont lues (les liens viennent d'un flux externe)."""
        url = path_or_url if path_or_url.startswith("http") else self.fed_base + path_or_url
        if not url.startswith(self.fed_base + "/"):
            raise DataError("adresse hors du site de la Fed : ignorée")
        return http_text(url)

    def imf(self, indicator: str, now_ms: int) -> dict:
        return imf_mod.parse(http_json(imf_mod.url(self.imf_base, indicator, now_ms), timeout=20), indicator)

    def _get(self, url):
        return http_json(url, timeout=12, retries=2)

    def opendata_refresh(self, od):
        return od.refresh()

    def calendar(self):
        out, err = [], None
        for name in ("thisweek", "nextweek"):
            try:
                rows = http_json(f"{self.ff}/ff_calendar_{name}.json", retries=2)
            except DataError as e:
                if name == "thisweek":
                    raise
                err = e                                    # la semaine prochaine n'est pas toujours publiee
                continue
            out += [e for e in (normalize_event(r) for r in rows) if e]
        return out

    def fred_series(self, sid, start):
        return fred_mod.fetch(sid, start, self.fred_base)

    def yahoo_chart(self, symbol, interval, rng):
        from urllib.parse import quote
        d = http_json(f"{self.yahoo}/v8/finance/chart/{quote(symbol)}?interval={interval}&range={rng}&includePrePost=true")
        res = d["chart"]["result"][0]
        ts, cl = res.get("timestamp") or [], res["indicators"]["quote"][0]["close"]
        return [(int(t) * 1000, float(c)) for t, c in zip(ts, cl) if c is not None]

    def coingecko_global(self):
        try:
            d = http_json(f"{self.cg}/api/v3/global")["data"]
            return {"btc_d": float(d["market_cap_percentage"]["btc"]), "eth_d": float(d["market_cap_percentage"].get("eth", 0.0)),
                    "total": float(d["total_market_cap"]["usd"]), "chg24": float(d.get("market_cap_change_percentage_24h_usd", 0.0)),
                    "src": "CoinGecko"}
        except (DataError, KeyError, TypeError, ValueError):
            d = http_json(f"{self.pp}/v1/global")
            return {"btc_d": float(d["bitcoin_dominance_percentage"]), "eth_d": None, "total": float(d["market_cap_usd"]),
                    "chg24": float(d.get("market_cap_change_24h", 0.0)), "src": "CoinPaprika"}

    def fear_greed(self, limit=0):
        """limit=0 : tout l'historique (depuis fevrier 2018)."""
        d = http_json(f"{self.alt}/fng/?limit={limit}&format=json", timeout=25)["data"]
        return sorted([(int(r["timestamp"]) * 1000, int(r["value"]), r.get("value_classification", "")) for r in d])

    def spot_klines(self, pair, limit=720, interval="1h", end_ms=None):
        q = f"symbol={pair}&interval={interval}&limit={limit}" + (f"&endTime={int(end_ms)}" if end_ms else "")
        rows = http_json(f"{self.spot}/api/v3/klines?{q}", timeout=25)
        return [(int(r[0]), float(r[4])) for r in rows]

    def spot_history(self, pair, interval="1d", pages=3):
        """Plusieurs pages de 1000 bougies en remontant dans le temps (3 pages quotidiennes = ~8 ans)."""
        got, end = {}, None
        for _ in range(pages):
            page = self.spot_klines(pair, 1000, interval, end)
            if not page:
                break
            got.update(dict(page))
            if len(page) < 1000:
                break
            end = page[0][0] - 1
        return sorted(got.items())


class ExternalHub:
    """Rafraichit les sources a leur propre rythme (appele regulierement) et garde un instantane lisible."""
    DUE = {"calendar": 1800, "cross5": 300, "crossD": 3600, "fng": 3600, "cg": 600, "alt": 900, "altD": 21600,
           "options": 300, "dvol": 600, "futures": 300, "perps": 120, "opendata": 21600, "fred": 10800, "fed": 10800, "imf": 86400}
    DERIV_CURRENCIES = ("BTC", "ETH")                      # options et futures datees de Deribit

    def __init__(self, providers, now_ms=lambda: int(time.time() * 1000), data_dir: str | None = None, symbols=(), derivs: bool = False):
        self.p, self.now_ms = providers, now_ms
        self.symbols = tuple(symbols)
        self.derivs_on = derivs                            # derives multi-bourses + jeux libres (V9) : actives par l'application, pas par defaut
        self.dir = Path(data_dir) if data_dir else None
        self.lock = threading.Lock()
        self.calendar: dict[str, dict] = {}                 # archive des evenements (id -> evenement)
        self.cross5: dict[str, list] = {}
        self.crossD: dict[str, list] = {}
        self.fng: list = []
        self.cg: dict | None = None
        self.cg_hist: list = []                             # [(t_ms, btc_d, total)] : historique construit par le terminal
        self.alt: dict[str, list] = {}
        self.altD: dict[str, list] = {}                     # cloture quotidienne (2,7 ans) des paires alt/BTC + BTCUSDT
        self.derivs: dict = {"options": {}, "dvol": {}, "futures": {}, "perps": {}}      # derives Deribit / Bybit / OKX / Hyperliquid (V9)
        self.indicators: dict = {}                          # derniere valeur et rang percentile des indicateurs en chaine / macro (jeux libres)
        self.fred: dict[str, list] = {}                     # chiffres macro officiels americains (V18) : id FRED -> [(date d'observation, valeur)]
        self.fred_errors: dict[str, str] = {}
        self.fed: dict = {"meetings": [], "items": [], "statements": {}, "calT": 0, "calSrc": "", "errors": []}   # V25 : communication de la Fed
        self.imf: dict = {}                                 # V25 : projections du FMI, indicateur -> {zone: {annee: valeur}} (+ « t »)
        self._side_dirty = False
        self.errors: dict[str, str] = {}
        self.updated: dict[str, float] = {}
        self._due: dict[str, float] = {}
        self._rec_last: dict[str, int] = {}
        self._fred_dirty = False
        self._fred_evt = 0
        self.opendata = OpenData(Path(data_dir) / "opendata") if data_dir else None
        self._od_retry, self._od_fails = 0.0, 0             # V70 : prochain essai quand un jeu libre n'a pas pu etre lu (0 = rien a refaire)
        self._load()

    # --- persistance (calendrier + dominance) ---
    def _load(self):
        if not self.dir:
            return
        try:
            self.calendar = json.loads((self.dir / "macro_events.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        try:
            self.cg_hist = [tuple(r) for r in json.loads((self.dir / "dominance_hist.json").read_text(encoding="utf-8"))]
        except (OSError, ValueError):
            pass
        try:
            self.fred = {k: [tuple(x) for x in v] for k, v in json.loads((self.dir / "fred.json").read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            pass
        for name in ("fed", "imf"):
            try:
                d = json.loads((self.dir / f"{name}.json").read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    setattr(self, name, {**getattr(self, name), **d})
            except (OSError, ValueError):
                pass

    def save(self):
        if not self.dir:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            cut = self.now_ms() - 120 * 86_400_000
            with self.lock:
                cal, hist = json.dumps({k: v for k, v in self.calendar.items() if v["t"] >= cut}), json.dumps(self.cg_hist[-4000:])
            write_text(self.dir / "macro_events.json", cal)
            write_text(self.dir / "dominance_hist.json", hist)
            if self._fred_dirty:
                tmp = self.dir / "fred.json.tmp"
                with self.lock:
                    tmp.write_text(json.dumps(self.fred), encoding="utf-8")
                tmp.replace(self.dir / "fred.json")
                self._fred_dirty = False
            if self._side_dirty:
                for name in ("fed", "imf"):
                    tmp = self.dir / f"{name}.json.tmp"
                    with self.lock:
                        tmp.write_text(json.dumps(getattr(self, name), ensure_ascii=False), encoding="utf-8")
                    tmp.replace(self.dir / f"{name}.json")
                self._side_dirty = False
        except OSError:
            pass

    # --- rafraichissement ---
    def _run(self, name, fn, force):
        wall = time.time()
        if not force and wall < self._due.get(name, 0):
            return
        try:
            fn()
            self.errors.pop(name, None)
            self.updated[name] = wall
            self._due[name] = wall + self.DUE[name]
        except Exception as e:                                  # reseau, format inattendu... : on reessaie plus tard
            self.errors[name] = f"{type(e).__name__}: {str(e)[:160]}"
            self._due[name] = wall + min(300, self.DUE[name])

    def refresh(self, force: bool = False):
        self._run("calendar", self._calendar, force)
        self._run("cg", self._cg, force)
        self._run("fng", self._fng, force)
        self._run("cross5", lambda: self._cross("5m", "5d", self.cross5), force)
        self._run("crossD", lambda: self._cross("1d", "10y", self.crossD), force)
        self._run("alt", self._alt, force)
        self._run("altD", self._altD, force)
        self._run("fred", self._fred, force or self._fred_after_event())
        if hasattr(self.p, "fed_text"):
            self._run("fed", self._fed, force or self._fed_after_meeting())
        if hasattr(self.p, "imf"):
            self._run("imf", self._imf, force)
        if self.derivs_on:
            self._run("options", self._options, force)
            self._run("dvol", self._dvol, force)
            self._run("futures", self._futures, force)
            self._run("perps", self._perps, force)
            self._run("opendata", self._opendata, force or 0 < self._od_retry <= time.time())
        self.save()

    def _calendar(self):
        evs = self.p.calendar()
        with self.lock:
            if len(evs) >= 5:                                   # V70 : annonce reportee ou annulee : son ancienne heure ne reste plus a cote de la nouvelle
                ids, ts = {e["id"] for e in evs}, [e["t"] for e in evs]
                lo, hi = min(ts), max(ts)
                for k in [k for k, v in self.calendar.items() if k not in ids and lo <= v["t"] <= hi and not v.get("reaction") and not v.get("actual")]:
                    del self.calendar[k]
            for e in evs:
                old = self.calendar.get(e["id"], {})
                self.calendar[e["id"]] = {**old, **e}           # on garde la reaction mesuree deja enregistree

    def _fred(self):
        """Chiffres officiels (FRED) : tout l'historique depuis 2016 la premiere fois, ensuite la derniere annee (revisions comprises).
        Une serie en panne n'arrete pas les autres ; si toutes echouent (hors ligne), on garde la copie locale."""
        now, got, bad = self.now_ms(), 0, {}
        for sid in fred_mod.SERIES:
            if len(bad) >= 3 and not got:
                break                                           # FRED injoignable : inutile d'insister
            try:
                rows = self.p.fred_series(sid, fred_mod.start_for(self.fred.get(sid), now))
            except Exception as e:
                bad[sid] = str(e)[:120]
                continue
            with self.lock:
                self.fred[sid] = fred_mod.merge(self.fred.get(sid), rows)
            got += 1
        self.fred_errors = bad
        self._fred_dirty = self._fred_dirty or got > 0
        if not got:
            raise DataError("FRED : " + (next(iter(bad.values())) if bad else "aucune série"))

    def _fed(self):
        """Communication de la Fed : flux des communiques et des discours, texte des derniers communiques (une seule fois chacun),
        calendrier des reunions (chaque semaine, ou des qu'aucune reunion a venir n'est connue). Repli : liste integree des reunions 2026."""
        now = self.now_ms()
        items, errs = [], []
        for feed, path in fed_mod.FEEDS.items():
            try:
                items += fed_mod.parse_rss(self.p.fed_text(path), feed)
            except Exception as e:
                errs.append(f"flux {feed} : {str(e)[:120]}")
        old = self.fed
        meetings, cal_t, cal_src = old.get("meetings") or [], old.get("calT", 0), old.get("calSrc", "")
        reachable = bool(items) or len(errs) < len(fed_mod.FEEDS)          # site injoignable : inutile de demander le calendrier
        if reachable and (now - cal_t > 7 * 86_400_000 or not fed_mod.next_meeting(meetings, now)):
            try:
                got = fed_mod.parse_calendar(self.p.fed_text(fed_mod.CALENDAR))
                if not got:
                    raise DataError("calendrier des réunions illisible (format de la page changé ?)")
                meetings, cal_t, cal_src = got, now, "page de la Fed"
            except Exception as e:
                errs.append(f"calendrier : {str(e)[:120]}")
        if not fed_mod.next_meeting(meetings, now):
            known = {m["start"] for m in meetings}
            meetings = sorted(meetings + [m for m in fed_mod.fallback_meetings() if m["start"] not in known], key=lambda m: m["start"])
            cal_src = cal_src or "liste intégrée (2026 et 2027)"
        merged = fed_mod.merge_items(old.get("items"), items, now)
        stm = dict(old.get("statements") or {})
        for it in [x for x in merged if x["kind"] == "statement"][:3]:
            if it["link"] not in stm:
                try:
                    pars = fed_mod.statement_paragraphs(self.p.fed_text(it["link"]))
                    if pars:
                        stm[it["link"]] = {"t": it["t"], "pars": pars}
                except Exception as e:
                    errs.append(f"communiqué : {str(e)[:120]}")
        stm = dict(sorted(stm.items(), key=lambda kv: kv[1]["t"], reverse=True)[:12])
        with self.lock:
            self.fed = {"meetings": meetings, "items": merged, "statements": stm, "calT": cal_t, "calSrc": cal_src, "errors": errs, "t": now}
        self._side_dirty = True
        if not items and len(errs) >= len(fed_mod.FEEDS):
            raise DataError("site de la Fed : " + errs[0])

    def _fed_after_meeting(self) -> bool:
        """Decision de la Fed tombee il y a 20 min a 3 h et pas encore relue : le communique est lu tout de suite."""
        now = self.now_ms()
        m = fed_mod.last_meeting(self.fed.get("meetings") or [], now)
        return bool(m and 20 * 60_000 <= now - m["decision"] <= 3 * 3_600_000 and self.fed.get("t", 0) < m["decision"] + 20 * 60_000)

    def _imf(self):
        now, out, bad = self.now_ms(), {}, []
        for ind in imf_mod.INDICATORS:
            if bad and not out:
                break                                               # FMI injoignable : on reessaie plus tard
            try:
                v = self.p.imf(ind, now)
                if v:
                    out[ind] = v
            except Exception as e:
                bad.append(f"{ind} : {str(e)[:100]}")
        if not out:
            raise DataError("FMI : " + (bad[0] if bad else "aucune donnée"))
        with self.lock:
            self.imf = {**out, "t": now, "errors": bad}
        self._side_dirty = True

    def _fred_after_event(self) -> bool:
        """Une annonce americaine importante vient de tomber (entre 40 min et 4 h) et FRED n'a pas ete relu depuis : on le relit."""
        now = self.now_ms()
        if now - self._fred_evt < 1_800_000:                    # au plus une relecture par demi-heure
            return False
        last = self.updated.get("fred", 0) * 1000
        for e in list(self.calendar.values()):
            if e.get("country") == "USD" and e.get("impact", 0) >= 2 and 40 * 60_000 <= now - e["t"] <= 4 * 3_600_000 and last < e["t"] + 40 * 60_000:
                self._fred_evt = now
                return True
        return False

    def _cg(self):
        g = self.p.coingecko_global()
        t = self.now_ms()
        with self.lock:
            self.cg = {**g, "t": t}
            if not self.cg_hist or t - self.cg_hist[-1][0] >= 300_000:
                self.cg_hist.append((t, g["btc_d"], g["total"]))

    def _fng(self):
        v = self.p.fear_greed(0)
        with self.lock:
            self.fng = v

    def _cross(self, interval, rng, target):
        got, bad = {}, []
        for name, sym in CROSS.items():
            if len(bad) >= 2 and not got:
                break                                           # hors ligne : inutile d'insister sur chaque serie
            try:
                got[name] = self.p.yahoo_chart(sym, interval, rng)
            except Exception as e:
                bad.append(f"{name}: {str(e)[:60]}")
        if not got:
            raise DataError("; ".join(bad) or "aucune serie")
        with self.lock:
            target.update(got)
        if bad:
            raise DataError("partiel : " + "; ".join(bad))

    def _alt(self):
        got, bad = {}, []
        for pair in ALT_PAIRS:
            if len(bad) >= 2 and not got:
                break
            try:
                got[pair] = self.p.spot_klines(pair)
            except Exception as e:
                bad.append(f"{pair}: {str(e)[:50]}")
        if len(got) < 3:
            raise DataError("trop peu de paires alt/BTC : " + "; ".join(bad))
        with self.lock:
            self.alt = got
        if bad:
            raise DataError("partiel : " + "; ".join(bad))

    def _altD(self):
        got, bad = {}, []
        for pair in ALT_PAIRS + ("BTCUSDT",):
            if len(bad) >= 2 and not got:
                break
            try:
                got[pair] = self.p.spot_history(pair, "1d", 3)
            except Exception as e:
                bad.append(f"{pair}: {str(e)[:50]}")
        if len(got) < 4 or "BTCUSDT" not in got:
            raise DataError("historique quotidien alt/BTC incomplet : " + "; ".join(bad))
        with self.lock:
            self.altD = got
        if bad:
            raise DataError("partiel : " + "; ".join(bad))

    # --- derives et jeux libres (V9) ---
    def _each_currency(self, fn, target):
        got, bad = {}, []
        for cur in self.DERIV_CURRENCIES:
            try:
                got[cur] = fn(cur)
            except Exception as e:
                bad.append(f"{cur}: {str(e)[:70]}")
        if not got:
            raise DataError("; ".join(bad) or "aucune devise")
        with self.lock:
            target.update(got)
        if bad:
            raise DataError("partiel : " + "; ".join(bad))

    def _options(self):
        self._each_currency(lambda c: {**self.p.deribit_options(c, self.now_ms()), "t": self.now_ms()}, self.derivs["options"])

    def _dvol(self):
        self._each_currency(lambda c: self.p.deribit_dvol(c, self.now_ms()), self.derivs["dvol"])

    def _futures(self):
        self._each_currency(lambda c: {"rows": self.p.deribit_futures(c, self.now_ms()), "t": self.now_ms()}, self.derivs["futures"])

    def _perps(self):
        got, bad = {}, []
        for sym in self.symbols:
            try:
                got[sym] = {"rows": self.p.perp_others(sym), "t": self.now_ms()}
            except Exception as e:
                bad.append(f"{sym}: {str(e)[:70]}")
        if not got and self.symbols:
            raise DataError("; ".join(bad))
        with self.lock:
            self.derivs["perps"].update(got)
        for sym in got:
            self._record(sym)
        if bad:
            raise DataError("partiel : " + "; ".join(bad))

    def _opendata(self):
        """Telechargement et calcul des indicateurs en chaine dans un fil a part : une connexion lente ne doit pas bloquer le rafraichissement du reste."""
        if not self.opendata or getattr(self, "_od_busy", False):
            return
        self._od_busy, self._od_retry = True, 0.0

        def work():
            bad = ["erreur"]
            try:
                from engine import indstudy, rotation            # import tardif : le hub reste leger tant qu'on n'a pas besoin des indicateurs
                status = self.p.opendata_refresh(self.opendata)
                have = self.opendata.available()
                reading = indstudy.now_reading(self.opendata) if "btc" in have else {}
                try:
                    money = rotation.snapshot(self.opendata) if "btc" in have and "paxg" in have else None
                except Exception as e:                          # un fichier de capitalisation abime ne doit pas masquer les autres indicateurs
                    money = None
                    self.errors["opendata_rotation"] = f"{type(e).__name__}: {str(e)[:100]}"
                with self.lock:
                    self.indicators = {"readings": reading, "rotation": money, "status": status, "t": self.now_ms()}
                bad = [f"{k}: {v}" for k, v in status.items() if v.startswith(("indisponible", "copie locale"))]
                if bad and not reading:
                    raise DataError("jeux libres indisponibles : " + "; ".join(bad[:3]))
                self.errors.pop("opendata_work", None)
            except Exception as e:
                self.errors["opendata_work"] = f"{type(e).__name__}: {str(e)[:160]}"
            finally:
                # V70 : un fichier manque : nouvel essai dans 15 min, puis 30, 60... (avant : 6 heures plus tard, meme si internet revenait tout de suite)
                self._od_fails = self._od_fails + 1 if bad else 0
                self._od_retry = time.time() + min(self.DUE["opendata"], 900 * 2 ** min(self._od_fails - 1, 5)) if bad else 0.0
                self._od_busy = False
        if getattr(self, "sync_opendata", False):               # tests : pas de fil
            work()
        else:
            threading.Thread(target=work, daemon=True).start()

    def _record(self, sym: str) -> None:
        """Enregistre un instantane (au plus toutes les 15 min) pour pouvoir backtester le financement, l'OI et la base plus tard : data_local/history/derivs/<paire>.csv."""
        if not self.dir:
            return
        now = self.now_ms()
        if now - self._rec_last.get(sym, 0) < 900_000:
            return
        try:
            snap = self.derivs["perps"].get(sym)
            cmp_ = compare_view(list(snap["rows"])) if snap else None
            if not cmp_:
                return
            row = {"t": now, "meanFundingAnn": cmp_["meanAnnualized"], "spreadAnn": cmp_["spread"], "oiOthersUsd": cmp_["oiUsd"]}
            for r in cmp_["rows"]:
                row[r["ex"] + "_fundingAnn"] = r.get("annualized")
                row[r["ex"] + "_oiUsd"] = r.get("oiUsd")
            coin = sym[:-4] if sym.endswith("USDT") else sym
            if coin in self.derivs["options"]:
                o = self.derivs["options"][coin]
                row["putCall"] = o.get("putCall")
                row["maxPainNext"] = (o["expiries"][0] or {}).get("maxPain") if o.get("expiries") else None
                g = o.get("gex")                                       # V26 : niveaux de gamma gardes pour mesurer plus tard leur effet sur le prix
                if g:
                    row["gexTotal"], row["gexFlip"], row["gexCallWall"], row["gexPutWall"] = g.get("total"), g.get("flip"), g.get("callWall"), g.get("putWall")
                    ga = (o.get("gexSets") or {}).get("all") or {}      # V38 : toutes bourses, plus fort gamma, prochaine echeance, mouvement attendu
                    gall, gfr, em = ga.get("all") or {}, ga.get("front") or {}, ((o.get("gexSets") or {}).get("em") or {}).get("day") or {}
                    row["gexAllTotal"], row["gexAllFlip"], row["gexAbs"] = gall.get("total"), gall.get("flip"), gall.get("absGamma")
                    row["gexFrontCallWall"], row["gexFrontPutWall"], row["gexEmDayPct"] = gfr.get("callWall"), gfr.get("putWall"), em.get("pct")
                    f2 = next((f for f in gall.get("flows") or [] if f["pct"] == 2.0), None)
                    row["gexHedgeUp2"], row["gexHedgeDn2"] = (f2["up"], f2["down"]) if f2 else (None, None)
            if coin in self.derivs["dvol"]:
                row["dvol"] = self.derivs["dvol"][coin]["value"]
            if coin in self.derivs["futures"]:
                q = [r for r in self.derivs["futures"][coin]["rows"] if not r.get("perp") and r.get("annualized") is not None]
                row["basisAnnNear"] = q[0]["annualized"] if q else None
            path = self.dir / "history" / "derivs"
            path.mkdir(parents=True, exist_ok=True)
            f = path / f"{sym}.csv"
            keys = list(row)
            new = not f.exists()
            if not new:
                head = f.read_text(encoding="utf-8").split("\n", 1)[0].split(",")
                keys = head + [k for k in row if k not in head]        # les colonnes ajoutees apres coup restent a droite
            with f.open("a", encoding="utf-8") as fh:
                if new:
                    fh.write(",".join(keys) + "\n")
                fh.write(",".join("" if row.get(k) is None else str(row.get(k)) for k in keys) + "\n")
            self._rec_last[sym] = now
        except (OSError, KeyError, TypeError, ValueError, IndexError):
            pass

    def snapshot(self) -> dict:
        with self.lock:
            return {"derivs": {k: dict(v) for k, v in self.derivs.items()}, "indicators": dict(self.indicators), "calendar": dict(self.calendar), "cross5": dict(self.cross5), "crossD": dict(self.crossD),
                    "fred": dict(self.fred), "fredErrors": dict(self.fred_errors), "fed": dict(self.fed), "imf": dict(self.imf),
                    "fng": list(self.fng), "cg": self.cg, "cg_hist": list(self.cg_hist), "alt": dict(self.alt),
                    "altD": dict(self.altD),
                    "errors": dict(self.errors), "updated": dict(self.updated)}


class SimProviders(SimDerivMixin):
    """Donnees externes fictives mais plausibles (mode simule) : l'interface complete fonctionne hors ligne."""

    def __init__(self, now_ms=lambda: int(time.time() * 1000)):
        self.now_ms = now_ms

    def opendata_refresh(self, od):
        return {}                                            # mode simule : aucun telechargement

    def _walk(self, seed, n, step_ms, end, base, vol):
        import random
        r = random.Random(seed)
        out, px = [], base
        end -= end % step_ms                                  # bougies alignees sur le pas (comme chez Binance)
        t0 = end - n * step_ms
        for i in range(n):
            px *= 1 + r.gauss(0, vol)
            out.append((t0 + i * step_ms, px))
        return out

    def calendar(self):
        H = 3_600_000
        now = self.now_ms() // H * H                          # heures rondes : memes identifiants d'un rafraichissement a l'autre
        spec = [(-30 * H, "CPI m/m", "USD", 3, "0.3%", "0.2%"), (-52 * H, "Unemployment Claims", "USD", 2, "230K", "227K"),
                (-76 * H, "ISM Services PMI", "USD", 2, "52.1", "51.5"), (3 * H, "Core PCE Price Index m/m", "USD", 3, "0.3%", "0.2%"),
                (20 * H, "FOMC Meeting Minutes", "USD", 3, "", ""), (30 * H, "Unemployment Claims", "USD", 2, "225K", "230K"),
                (50 * H, "Non-Farm Employment Change", "USD", 3, "175K", "142K"), (50 * H, "Unemployment Rate", "USD", 3, "4.2%", "4.1%"),
                (74 * H, "Retail Sales m/m", "USD", 2, "0.4%", "0.1%"), (98 * H, "ECB Press Conference", "EUR", 3, "", "")]
        out = [normalize_event({"title": t, "country": c, "date": datetime.fromtimestamp((now + dt) / 1000, timezone.utc).isoformat(),
                                "impact": {3: "High", 2: "Medium", 1: "Low"}[i], "forecast": f, "previous": p})
               for dt, t, c, i, f, p in spec]
        return out + self._sim_past(now)

    def _sim_past(self, now):
        """V25 : 8 semaines d'annonces passees, a dates fixes, avec le chiffre publie (surprises et mois en chiffres en mode simule)."""
        import random
        D = 86_400_000
        out = []

        def add(t, title, imp, fc, act, fmt, sid):
            if not (now - 60 * D <= t <= now - 3_600_000):
                return
            r = normalize_event({"title": title, "country": "USD", "date": datetime.fromtimestamp(t / 1000, timezone.utc).isoformat(),
                                 "impact": imp, "forecast": fmt(fc), "previous": fmt(fc)})
            r["actual"] = {"value": act, "text": fmt(act), "period": "", "sid": sid}
            out.append(r)
        d0 = (now // D) * D
        for k in range(0, 63):                                 # jeudis : inscriptions au chomage
            t = d0 - k * D
            if (t // D + 3) % 7 == 3:
                rnd = random.Random(t)
                fc = 225 + rnd.randint(-8, 8)
                add(t + 12 * 3_600_000 + 1_800_000, "Unemployment Claims", "Medium", fc, fc + rnd.choice((-12, -6, 0, 5, 9, 15)), lambda v: f"{v:.0f}K", "ICSA")
        dt = datetime.fromtimestamp(now / 1000, timezone.utc)
        for back in (0, 1, 2):
            y, m = dt.year, dt.month - back
            if m <= 0:
                y, m = y - 1, m + 12
            rnd = random.Random(y * 100 + m)
            at = lambda day: int(datetime(y, m, day, 12, 30, tzinfo=timezone.utc).timestamp() * 1000)
            pct = lambda v: f"{v:.1f}%"
            fri = next(dd for dd in range(1, 8) if datetime(y, m, dd).weekday() == 4)
            add(at(fri), "Non-Farm Employment Change", "High", 150, 150 + rnd.choice((-80, -45, 10, 40, 95)), lambda v: f"{v:.0f}K", "PAYEMS")
            add(at(fri), "Unemployment Rate", "High", 4.3, 4.3 + rnd.choice((-0.1, 0.0, 0.1)), pct, "UNRATE")
            add(at(13), "CPI m/m", "High", 0.3, 0.3 + rnd.choice((-0.1, 0.0, 0.1)), pct, "CPIAUCSL")
            add(at(13), "Core CPI m/m", "High", 0.3, 0.3 + rnd.choice((-0.1, 0.0, 0.0, 0.1)), pct, "CPILFESL")
            add(at(16), "Retail Sales m/m", "High", 0.4, 0.4 + rnd.choice((-0.6, -0.2, 0.3, 0.5)), pct, "RSAFS")
            add(at(27), "Core PCE Price Index m/m", "High", 0.2, 0.2 + rnd.choice((-0.1, 0.0, 0.1)), pct, "PCEPILFE")
        return out

    def fred_series(self, sid, start):
        t = int(datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        return fred_mod.simulated(sid, self.now_ms(), t)

    def _sim_meetings(self):
        y = datetime.fromtimestamp(self.now_ms() / 1000, timezone.utc).year
        known = fed_mod.fallback_meetings()
        extra = [m for m in (fed_mod.meeting(y + 1, 1, 26, 27, False), fed_mod.meeting(y + 1, 3, 16, 17, True)) if m["start"] > known[-1]["start"]]
        return known + extra

    def fed_text(self, path_or_url):
        """Pages de la Fed fictives, au meme format que les vraies (memes analyseurs)."""
        now = self.now_ms()
        mts = self._sim_meetings()
        if path_or_url == fed_mod.CALENDAR:
            return fed_mod.sim_calendar_html(mts)
        items = fed_mod.sim_items(now, mts)
        if path_or_url in fed_mod.FEEDS.values():
            feed = next(k for k, v in fed_mod.FEEDS.items() if v == path_or_url)
            return fed_mod.sim_rss([x for x in items if x["feed"] == feed])
        st = [x["link"] for x in items if x["kind"] == "statement"]
        if path_or_url in st:
            return fed_mod.sim_statement_html(fed_mod.SIM_STATEMENTS[1 if path_or_url == st[0] else 0])
        raise DataError("page fictive inconnue")

    def imf(self, indicator, now_ms):
        return imf_mod.simulated(indicator, now_ms)

    def yahoo_chart(self, symbol, interval, rng):
        now = self.now_ms()
        seed = sum(map(ord, symbol))
        base = {"DX-Y.NYB": 104.0, "^TNX": 4.2, "ES=F": 5800.0, "NQ=F": 20500.0, "^VIX": 16.0, "GC=F": 2650.0}[symbol]
        step = 300_000 if interval == "5m" else 86_400_000
        n = 5 * 288 if interval == "5m" else 2500
        vol = {"5m": 0.0006, "1d": 0.008}[interval] * (3 if symbol == "^VIX" else 1)
        return self._walk(seed, n, step, now, base, vol)

    def coingecko_global(self):
        return {"btc_d": 58.2 + 0.4 * math.sin(self.now_ms() / 3e8), "eth_d": 12.1, "total": 3.1e12, "chg24": 0.8, "src": "simule"}

    def fear_greed(self, limit=0):
        now = self.now_ms()
        n = limit or 1500
        return [(now - (n - i) * 86_400_000, int(50 + 35 * math.sin(i / 9)), "Neutral") for i in range(n)]

    def spot_history(self, pair, interval="1d", pages=3):
        return self.spot_klines(pair, 1000 * pages, interval)

    def spot_klines(self, pair, limit=720, interval="1h", end_ms=None):
        step = 3_600_000 if interval == "1h" else 86_400_000
        base = 85000.0 if pair == "BTCUSDT" else 0.02
        return self._walk(sum(map(ord, pair)), limit, step, self.now_ms(), base, 0.003 if interval == "1h" else 0.02)
