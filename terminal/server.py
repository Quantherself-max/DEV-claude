"""Serveur local (bibliotheque standard uniquement) : API JSON, reglages et fichiers statiques de web/.
Securite : n'ecoute que sur 127.0.0.1, refuse les en-tetes Host etrangers (DNS rebinding) et exige un jeton
de session sur toutes les requetes qui modifient quelque chose (un autre site ne peut pas le lire)."""
from __future__ import annotations
import gzip
import hashlib
import json
import mimetypes
import os
import re
import secrets
import select
import socket
import threading
import time
from bisect import bisect_right
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from alerts import notifier as notifier_mod
from alerts.bot import TelegramBot
from alerts.ideas import Ideas
from alerts.notifier import ConsoleNotifier, TelegramNotifier
from alerts import readings as readings_mod
from alerts.rules import AlertEngine
from alerts.trades import TradeDesk
from config import ROOT, chat_is_bot, chat_ok, clean_chat, clean_token, env_sources, load_config, test_doubles, token_ok, write_env
from data import reports as reports_mod
from data import heatbook as heat_mod
from engine import calme, gros, vwapx
from engine.piege import MAP_REAL
from data.binance import BinanceSource
from data.live import LiveFeed
from data.murs import Murs
from data.orderflow import OrderFlow, SimFlow
from data.simulated import SimulatedSource
from service import ALERT_TFS, TFS, Service
from prefsync import PrefSync, env_shareable
from updater import Updater, UpdateError

mimetypes.add_type("font/woff2", ".woff2")                       # V69 : police de la page (inconnue des vieux Python)
WEB = Path(__file__).resolve().parent / "web"
VERSION = "76"                                                   # V68 : lu tel quel par updater.py (ce numero decide de la mise a jour) : garder cette forme, et l'augmenter a chaque version
API_LEVEL = 76                                                   # adresses /api que les pages web de cette version attendent (la page compare)
READY_S, SCREEN_S = 120, 600                                     # V72 : les autres paires restent prêtes (recalculées toutes les 2 minutes) tant qu'une page a été ouverte dans les 10 dernières minutes
OPENING_S = 90                                                   # V72 : à l'ouverture, les gros calculs laissent passer les prix, le graphique et les idées, ce temps au plus
CODE_SKIP = {"data_local", "__pycache__", "tests", "serveur", ".update", ".git", "node_modules"}


def code_signature(root: Path = ROOT) -> str:
    """Empreinte des fichiers Python du terminal (chemin, taille, date) : elle change quand une nouvelle version est copiee dans le dossier
    (mise a jour, ZIP extrait par-dessus, git pull) alors que l'ancien programme tourne encore."""
    h = hashlib.sha1()
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in CODE_SKIP and not x.startswith("."))
        for f in sorted(files):
            if f.endswith(".py"):
                p = Path(d) / f
                try:
                    st = p.stat()
                except OSError:
                    continue
                h.update(f"{p.relative_to(root).as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def default_source(cfg):
    return BinanceSource() if cfg.source == "binance" else SimulatedSource()


def default_hub(cfg, source):
    """Donnees externes (calendrier, actifs de reference, dominance) : reelles avec Binance, fictives en mode simule."""
    from data.external import ExternalHub, RealProviders, SimProviders
    if cfg.source == "binance":
        return ExternalHub(RealProviders(), source.now_ms, cfg.data_dir, cfg.symbols, derivs=cfg.derivs_on)
    return ExternalHub(SimProviders(source.now_ms), source.now_ms, str(Path(cfg.data_dir) / "simulated"), cfg.symbols, derivs=cfg.derivs_on)


def default_feed(cfg):
    return LiveFeed(cfg.binance_ws, cfg.symbols, cfg.data_dir, spot_ws=getattr(cfg, "binance_spot_ws", None)) \
        if cfg.source == "binance" and cfg.live_ws else None


def _sim_price(service, sym):
    m = service.markets.get(sym)
    return m.price() if m is not None and m.ready else None


def _sim_at(service, sym):
    """Prix simulé à un instant des dernières heures (bougies de 5 minutes), pour fabriquer des carnets."""
    def at(t_ms):
        m = service.markets.get(sym)
        if m is None or not m.ready or not m.store.m5:
            return None
        cs = m.store.m5[-200:]
        return cs[max(bisect_right([k.t for k in cs], t_ms) - 1, 0)].c
    return at


def default_flow(cfg, source, service, feed):
    """Flux d'ordres (V15) : carnet Binance + nombre d'ordres OKX + ruban ; donnees fabriquees en mode simule ; rien sans flux temps reel."""
    if not getattr(cfg, "orderflow_on", True):
        return None
    if cfg.source != "binance":
        return SimFlow(cfg.symbols, lambda s: _sim_price(service, s))
    if feed is None or not hasattr(source, "_get"):
        return None
    flow = OrderFlow(cfg.symbols, cfg.binance_ws_public, cfg.okx_ws,
                     lambda s: source._get("/fapi/v1/depth", {"symbol": s, "limit": 1000}, retries=2, timeout=10))
    feed.flow = flow
    return flow


def price_lookup(service, sym):
    """V29 : prix d'une paire à un instant passé (bougie 5 min si elle est encore gardée, sinon bougie d'une heure ; moyenne haut, bas,
    clôture) ; None tant que l'historique n'est pas chargé. Les listes sont copiées une fois : à rappeler pour un nouveau lot."""
    m = service.markets.get(sym)
    if m is None or not m.ready or not m.store.h1:
        return None
    m5, h1 = list(m.store.m5), list(m.store.h1)
    t5, t1 = [k.t for k in m5], [k.t for k in h1]

    def at(t_ms):
        for ts, cs, step in ((t5, m5, 300_000), (t1, h1, 3_600_000)):
            i = bisect_right(ts, t_ms) - 1
            if i >= 0 and t_ms < cs[i].t + step:
                k = cs[i]
                return (k.h + k.l + k.c) / 3
        return None
    return at


def default_heat(cfg, source, service, flow) -> dict:
    """V28 : heatmap du carnet (BTC par defaut) : carnets en direct deja suivis + adresses publiques profondes ; fabriquee en mode simule.
    V29 : memoire longue (un quart d'heure par colonne, heatmap_days jours) remplie par tes photos et, la ou il n'y en a pas, par les
    archives publiques de Binance (bookDepth) ; en mode simule, des archives fabriquees (rien n'est ecrit sur le disque)."""
    syms = [s for s in getattr(cfg, "heatmap_symbols", ()) if s in cfg.symbols]
    if not syms:
        return {}
    from data import heatbook as hb
    days = int(getattr(cfg, "heatmap_days", hb.LT_DAYS) or 0)
    out = {}
    for sym in syms:
        book = hb.HeatBook(sym)
        prices = lambda sym=sym: price_lookup(service, sym)
        if cfg.source != "binance":
            sim = hb.SimHeat(_sim_at(service, sym))
            if days:
                book.long = hb.HeatLong(sym, days)
            out[sym] = hb.HeatRecorder(book, hb.sim_sources(sim, lambda: source.now_ms() / 1000),
                                       prefill=lambda b=book, sm=sim: hb.sim_backfill(b, sm, source.now_ms()),
                                       now=lambda: source.now_ms() / 1000, prices=prices, archive_today=True,
                                       archive=(lambda day, sym=sym: hb.sim_depth_rows(sym, day, price_lookup(service, sym) or (lambda t: None),
                                                                                        source.now_ms())) if days else None)
        else:
            from data.external import http_json
            if days:
                book.long = hb.HeatLong(sym, days, str(Path(cfg.data_dir) / "heatmap" / sym))
            out[sym] = hb.HeatRecorder(book, hb.real_sources(sym, flow, http_json), str(Path(cfg.data_dir) / "heatmap" / f"{sym}.pkl"),
                                       prices=prices, archive=(lambda day, sym=sym: hb.fetch_depth(sym, day)) if days else None)
    return out


def default_shots(cfg, source, service, flow, heat) -> dict:
    """V72 : photos légères du carnet pour les paires sans heatmap (SOL, PUMP), pour y voir aussi les murs : une toutes les 30 secondes, prise
    dans les carnets en direct que le terminal suit déjà (Binance et OKX). Rien de plus à télécharger ; environ 1 Mo de mémoire par paire."""
    from data import heatbook as hb
    out = {}
    for sym in cfg.symbols:
        if sym in heat:
            continue
        book = hb.HeatBook(sym, thin=True)
        if cfg.source != "binance":
            sim = hb.SimHeat(_sim_at(service, sym))
            src = {n: f for n, f in hb.sim_sources(sim, lambda: source.now_ms() / 1000).items() if n in ("binance", "okx")}
        else:
            src = {n: f for n, f in hb.real_sources(sym, flow, None).items() if n in ("binance", "okx")}
        if src:
            out[sym] = hb.HeatRecorder(book, src, str(Path(cfg.data_dir) / "heatmap" / f"{sym}.pkl") if cfg.source == "binance" else None,
                                       now=time.time if cfg.source == "binance" else lambda: source.now_ms() / 1000, every={"binance": 30.0, "okx": 30.0})
    return out


def default_liqmaps(cfg, source, service) -> dict:
    """V29 : carte des liquidations sur plusieurs mois (affichage seulement), pour chaque paire : moteur separe rejoue sur les bougies d'une
    heure avec l'interet ouvert de l'adresse Binance (29 jours) et des archives publiques ; V47 : liqmap_days jours (depuis decembre 2021 par
    defaut), l'interet ouvert horaire des annees precedentes venant de DeepOi (deja telecharge pour les bougies d'interet ouvert)."""
    days = int(getattr(cfg, "liqmap_days", 1900) or 0)               # V47 : réglage propre à la carte (avant : celui de la heatmap)
    arch_days = max(30, int(getattr(cfg, "heatmap_days", 180) or 0))   # intérêt ouvert toutes les 5 minutes (idées) : inchangé
    if days <= 0:
        return {}
    from data import oiarchive
    from data.recentpack import Recent
    from engine.liqmap import LiqMapKeeper
    out, pack = {}, Recent()                                           # V70 : relevés livrés avec le terminal : rien à télécharger jusqu'à leur date
    for sym in cfg.symbols:
        market = lambda sym=sym: service.markets.get(sym)
        if cfg.source != "binance":
            def first(sym=sym):
                m = service.markets.get(sym)
                if m is None or not m.store.oi_t:
                    return None
                t = m.store.oi_t[0]
                return t + 300_000, m.store.oi[t]
            clock = lambda: source.now_ms() / 1000
            out[sym] = LiqMapKeeper(sym, market, oiarchive.SimOiArchive(sym, first, min(days, arch_days), now=clock), days, now=clock)
        else:
            folder = str(Path(cfg.data_dir) / "history" / sym / "raw_metrics")
            arch = oiarchive.OiArchive(sym, folder, arch_days, seed=pack.oi(sym))
            out[sym] = LiqMapKeeper(sym, market, arch, days, deep=oiarchive.DeepOi(sym, folder, seed=pack.oi(sym, "oi1h")))
    return out


def default_trades(cfg, source, feed):
    """V23 : transactions exactes de chaque paire (archives Binance Vision + API publique + flux en direct). Seulement avec Binance."""
    if cfg.source != "binance" or getattr(cfg, "footprint_days", 0) <= 0 or not hasattr(source, "_get"):
        return {}
    from data.trades import Gate, TradeSync
    get = lambda path, params: source._get(path, params, retries=2, timeout=20)
    gate = Gate()                                                # V70 : une seule file pour l'API, toutes paires réunies
    fd = getattr(cfg, "sizeflow_days", 14)
    light = set(getattr(cfg, "light", ()))                        # V74 : les paires suivantes gardent moins de jours, et ne rattrapent pas la journée par l'API
    few = lambda s, n: min(n, getattr(cfg, "light_days", 3)) if s in light else n
    out = {s: TradeSync(s, Path(cfg.data_dir) / "footprint", few(s, cfg.footprint_days), get, flow_days=few(s, fd), gate=gate, light=s in light) for s in cfg.symbols}
    spot = {}
    if fd > 0 and hasattr(source, "spot_base"):                  # V39 : transactions du marche spot, pour le flux par taille d'ordre
        sget = lambda path, params: source._get(path, params, host=source.spot_base, retries=2, timeout=20)
        spot = {s: TradeSync(s, Path(cfg.data_dir) / "footprint_spot", few(s, fd), sget, market="spot", light=s in light) for s in cfg.symbols}
    if feed is not None:
        feed.trades = out
        feed.spot_trades = spot
    out.update({f"{s}:spot": ts for s, ts in spot.items()})       # la meme liste les demarre, les arrete et affiche leur etat
    hd = getattr(cfg, "sizeflow_history_days", 0)
    if hd > 0 and fd > 0:                                        # V40.1 : historique a l'heure du flux par taille (grandes unites de temps)
        from data.recentpack import Recent
        from data.sizehist import SizeHistory
        pack = Recent()
        for s in cfg.symbols:
            for market, ts in (("perp", out.get(s)), ("spot", spot.get(s))):
                if ts is not None:
                    out[f"{s}:hist:{market}"] = SizeHistory(s, market, Path(cfg.data_dir) / "sizehist", hd, minute=ts,
                                                            seed=lambda m=market, sym=s: pack.sizes(m, sym))
    return out


def default_longs(cfg, source, service) -> dict:
    """V70 : historique long de chaque paire (data/longhist.py) : le fichier livré avec le terminal (data/packs), complété sur cet ordinateur
    un jour fini à la fois. Une paire sans fichier garde ses calculs sur les bougies d'une heure. Seulement sur les données réelles."""
    if cfg.source != "binance":
        return {}
    from data import listing
    from data.longhist import LongHistory
    out = {}
    for sym in cfg.symbols:
        L = LongHistory(sym, Path(cfg.data_dir) / "longhist", first_ms=listing.first_ms(sym))
        if L.ready:
            out[sym] = L
            service.markets[sym].long = L
            if service.markets[sym].trades is not None:
                service.markets[sym].trades.long = L
        elif L.error:
            service.errors[f"historique long {sym}"] = L.error
    return out


def default_cex(cfg, source, service, feed):
    """V44 : liquidations BTC (Binance, Bybit, OKX) et gros ordres executes (Binance, Coinbase, Bitstamp, OKX, Bybit) pour l'onglet GEX ;
    fabriques en mode simule (rien n'est ecrit sur le disque)."""
    if not getattr(cfg, "cexflow_on", True) or "BTCUSDT" not in cfg.symbols:
        return None
    from data import cexflow
    if cfg.source != "binance":
        flow = cexflow.CexFlow(None, now=lambda: source.now_ms() / 1000)
        return cexflow.SimCex(flow, prices=lambda: price_lookup(service, "BTCUSDT"), last=lambda: _sim_price(service, "BTCUSDT"))
    from data.external import http_json
    flow = cexflow.CexFlow(str(Path(cfg.data_dir) / "cexflow" / "BTC.json"))
    cx = cexflow.CexFeeds(flow, http_json=http_json, binance_spot_ws=getattr(cfg, "binance_spot_ws", None), okx_ws=cfg.okx_ws,
                          symbols=cfg.symbols)                    # V66 : le SOL aussi, pour le moteur exact de l'onglet Quant
    if feed is not None:
        cx.live = feed
        feed.cex = cx
    return cx


def _trim(cache: dict, keep: int, old=None) -> None:
    """V72 : retire d'une réserve de réponses celles qui ne servent plus (`old(valeur)` vrai), puis les plus anciennes au-delà de `keep`. La liste est
    copiée d'un coup : une autre page peut y écrire en même temps."""
    items = list(cache.items())
    gone = [k for k, x in items if old is not None and old(x)]
    left = [k for k, x in items if old is None or not old(x)]
    for k in gone + left[:max(0, len(left) - keep)]:
        cache.pop(k, None)


def _slim(x):
    """Copie d'une reponse ou chaque nombre a virgule est ramene a 8 chiffres significatifs (affichage de courbes : moitie moins lourd)."""
    if isinstance(x, float):
        return float(f"{x:.8g}") if x == x and x not in (float("inf"), float("-inf")) else x
    if isinstance(x, list):
        return [_slim(v) for v in x]
    if isinstance(x, dict):
        return {k: _slim(v) for k, v in x.items()}
    return x


def default_options(cfg, service):
    """V71 : flux d'options du Bitcoin (page Options) : lecteur (ingest/optflow.py), carnet de bord (engine/optdesk.py) et vues (engine/optview.py).
    Le gamma de la page Gamma et la page Quant partagent sa lecture du carnet : un seul téléchargement au lieu de trois."""
    if cfg.source != "binance" or not getattr(cfg, "whales_on", True):
        return None
    from data.cboe import Ibit
    from engine.optview import OptView
    from ingest.optflow import OptionsFlow
    flow = OptionsFlow(cfg.data_dir, min_usd=getattr(cfg, "whale_usd", 1_000_000.0), depth=getattr(cfg, "options_days", 30))
    view = OptView(flow, lambda: service.markets.get("BTCUSDT"))
    if getattr(cfg, "options_ibit", True):
        flow.ibit = Ibit(cfg.data_dir, view.price_at)
    service.options = view                                                # le gamma mesuré, pour le graphique, la vue Gamma et la Lecture
    p = getattr(service.ext, "p", None)
    if p is not None and hasattr(p, "book"):
        p.book = flow.deribit.book
    return view


def default_hyper(cfg, service):
    """V73 : vraies positions ouvertes sur Hyperliquid (ingest/hyper.py). Données réelles seulement : None en mode simulé."""
    if cfg.source != "binance" or not getattr(cfg, "hyper_on", True):
        return None
    from ingest.hyper import Hyper
    return Hyper(cfg.data_dir, cfg.symbols, now=lambda: service.source.now_ms() / 1000)


def default_wallet(cfg, service, old=None):
    """V76 : page « Mes trades » (ingest/compte.py). Rien n'est lu tant qu'aucune adresse n'est collée ; les réglages qui changent ne l'interrompent pas."""
    if old is not None and old.folder == cfg.data_dir:
        return old
    from ingest.compte import Wallet
    base = getattr(cfg, "hyper_base", "")
    from ingest.hyper import Link
    return Wallet(cfg.data_dir, lambda: int(time.time() * 1000), link=(lambda: Link(base)) if base else Link)


def default_actu(cfg, service):
    """V74 : actualité (ingest/actu.py) : flux publics des journaux. Données réelles seulement : None en mode simulé (sauf adresse d'essai)."""
    if not getattr(cfg, "news_on", True) or (cfg.source != "binance" and not getattr(cfg, "news_base", "")):
        return None
    from ingest.actu import Actu
    return Actu(cfg.data_dir, cfg.symbols, service.recent_m5, service.source.now_ms, base=getattr(cfg, "news_base", ""), price=service.last_price)


def default_radar(cfg, service):
    """V72 : radar des idées de trade (ingest/radar.py) : 31 cryptos lues à chaque clôture de 4 heures, rattrapées au démarrage. Il tourne même quand les
    idées sont coupées (la page Quant montre ses vagues). Données réelles seulement : None en mode simulé."""
    if cfg.source != "binance":
        return None
    from datetime import datetime, timezone

    from data import fred
    from ingest.binance import Binance
    from ingest.radar import Radar
    from ingest.venues import Deribit
    base = getattr(getattr(service.ext, "p", None), "fred_base", None) or fred.FRED
    deribit = service.options.f.deribit if service.options is not None else Deribit()

    def spx(since_ms):
        return fred.fetch("SP500", datetime.fromtimestamp(since_ms / 1000, timezone.utc).strftime("%Y-%m-%d"), base)

    def dvol(since_ms):
        return [(int(r[0]), float(r[4])) for r in deribit.dvol("BTC", since_ms, service.source.now_ms(), "1D")]
    service.radar = Radar(cfg.data_dir, cfg.symbols, Binance(), service.hours, spx, dvol, now=lambda: service.source.now_ms() / 1000)
    return service.radar


def default_quant(cfg, source, service, feed, flow, cex, options=None):
    """V45 : moteur exact (ingest/hub.py). Il se branche sur les flux deja lus par le terminal (transactions Binance de chaque paire,
    transactions BTC de Bybit, OKX, Coinbase et Bitstamp, carnet Binance synchronise) et lit les autres sources par leurs adresses
    publiques. Uniquement sur des donnees reelles."""
    if not getattr(cfg, "quant_on", True) or cfg.source != "binance":
        return None
    from ingest.hub import QuantHub

    def books(sym):
        b = (getattr(flow, "books", None) or {}).get(sym)
        return b.levels() if b is not None else ([], [])

    def footprint(sym):
        ts = service.trades.get(sym)
        return getattr(ts, "fp", None) if ts is not None else None

    def liqs(sym, since_ms):
        return feed.recent_liqs(sym, since_ms, 5000) if feed is not None else []

    def ws_clients():
        out = dict(getattr(feed, "clients", None) or {})
        out.update({"carnet:" + k: c for k, c in (getattr(flow, "clients", None) or {}).items()})
        out.update({"bourses:" + k: c for k, c in (getattr(cex, "clients", None) or {}).items()})
        return out

    def fund_hours(sym):                                             # V70 : période de funding de la paire, d'après ses derniers versements
        from engine.subcharts import period_hours
        m = service.markets.get(sym)
        return period_hours(m.store.ctx.get("funding")) if m is not None else 8.0

    optflow = options.f if options is not None else None             # V51, V71 : flux d'options du Bitcoin
    hub = QuantHub(cfg.symbols, books=books, footprint=footprint, liqs=liqs, ws_clients=ws_clients, optflow=optflow, fund_hours=fund_hours,
                   deribit=optflow.deribit if optflow is not None else None)
    if feed is not None:
        feed.quant = hub
    if cex is not None and hasattr(cex, "tap"):
        cex.tap = hub.on_venue_trade
    return hub


def build_parts(cfg, make_source=default_source, make_feed=default_feed, make_hub=default_hub):
    source = make_source(cfg)
    notifier = TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base) \
        if cfg.telegram_on else ConsoleNotifier()
    service = Service(source, cfg)
    feed = make_feed(cfg)
    if feed:
        service.attach_feed(feed)
    hub = make_hub(cfg, source)
    if hub:
        service.attach_ext(hub)
    service.attach_trades(default_trades(cfg, source, feed))
    return source, service, AlertEngine(cfg, notifier), notifier, feed, default_flow(cfg, source, service, feed)


class App:
    def __init__(self, cfg, env_path: Path | None = None, make_source=default_source, make_feed=default_feed,
                 make_hub=default_hub, make_updater=None, updates: bool = False):
        self.env_path = env_path or ROOT / ".env"
        self.make_updater = make_updater or (lambda c: Updater(ROOT, c.update_repo, c.update_branch, c.update_token, api=c.update_api))
        self.updates_on = updates                      # True : lance par run.py, qui sait relancer le terminal apres une mise a jour
        self.httpd = None
        self.restart_requested = False
        self.code_sig = None                           # empreinte des fichiers Python au demarrage (start_code_watch)
        self.code_stale = False                        # True : une autre version a ete copiee dans le dossier depuis le demarrage
        self.boot = secrets.token_hex(4)               # change a chaque demarrage : la page du navigateur se recharge toute seule
        self.upd_lock = threading.Lock()
        self.upd = {"state": "pas encore vérifié", "latest": None, "newer": False, "lastCheck": None, "error": None, "result": None}
        self.tgchat = None
        self.make_source, self.make_feed, self.make_hub = make_source, make_feed, make_hub
        self.running = False
        self.feed = None
        self.token = secrets.token_hex(16)
        self.started = time.time()
        self.launched = 0.0                                          # V72 : heure de start_background (voir _opening)
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.reload_lock = threading.Lock()
        self.price_lock = threading.Lock()
        self.fund_lock = threading.Lock()
        self.prefs_lock = threading.Lock()
        self._env_check = 0.0
        self.etf = None                                # V65 : flux des ETF (ingest/etf.py), créé à la première demande de la page
        self.etf_lock = threading.Lock()
        self.trap_lock = threading.Lock()
        self.ideas_lock = threading.Lock()             # V72 : deux fils regardent les idées (la boucle principale et ideas_loop), un seul à la fois
        self.spotprof: dict = {}                       # V67 : profils du comptant (data/spotprof.py), un par paire, créés à la demande
        cfg = self._pull_env_at_start(cfg)
        self._install(cfg)

    def _install(self, cfg):
        old, old_flow, old_books = self.feed, getattr(self, "flow", None), self._books()
        old_liq = getattr(self, "liqmaps", {})
        old_cex = getattr(self, "cex", None)
        old_quant = getattr(self, "quant", None)
        old_keep = getattr(self, "keeper", None)
        old_options, old_radar = getattr(self, "options", None), getattr(self, "radar", None)
        if old_options:
            old_options.f.stop()                                 # V71 : enregistre avant que le nouveau relise les fichiers
        if old_radar:
            old_radar.stop()
        if getattr(self, "hyper", None):
            self.hyper.stop()                                    # V73 : enregistre ce qui est lu, avant que le nouveau relise le fichier
        if getattr(self, "actu", None):
            self.actu.stop()
        source, service, alerts, notifier, feed, flow = build_parts(cfg, self.make_source, self.make_feed, self.make_hub)
        self.flow = flow
        self.cex = default_cex(cfg, source, service, feed)
        self.liqbars = self._liqbars(cfg, source, feed)           # V55 : liquidations par minute (fenêtre « Liquidations »)
        self.options, self.options_error = None, None
        try:                                                      # V71 : flux d'options du Bitcoin. S'il ne démarre pas (disque, fichier abîmé), le terminal s'ouvre sans lui
            view = default_options(cfg, service)
            if view is not None:
                from alerts.optalert import OptAlerts
                self.optalerts = a = OptAlerts(view, lambda: self.cfg, lambda: self.notifier, service.errors)
                view.f.on_big = a.big
                view.f.on_book = lambda v=view, a=a: (v.record(), a.tick())
            self.options = view
        except Exception as e:
            service.options, self.options_error = None, f"{type(e).__name__}: {str(e)[:160]}"
            service.errors["options"] = self.options_error
        self.radar = None
        try:                                                      # V72 : même prudence pour le radar des idées
            self.radar = default_radar(cfg, service)
            if self.radar is not None:
                self.radar.on_judged = lambda born: self.wake.set() if born else None      # une idée vient de naître : le passage suivant est tout de suite
        except Exception as e:
            service.errors["radar des idées"] = f"{type(e).__name__}: {str(e)[:160]}"
        self.hyper, self.zones, self._dated = None, None, {}
        try:                                                      # V73 : et pour les vraies positions d'Hyperliquid
            self.hyper = default_hyper(cfg, service)
            if self.hyper is not None:                            # V74 : les zones de squeeze, notées chaque heure en arrière-plan
                from data.zones import Zones
                self.zones = Zones(cfg.data_dir, self.hyper.coins, self.hyper_page, service.recent_m5, source.now_ms)
                self.hyper.each = self.zones.tick
        except Exception as e:
            service.errors["Hyperliquid"] = f"{type(e).__name__}: {str(e)[:160]}"
        self.actu = None
        try:                                                      # V74 : l'actualité ; sans elle, le terminal s'ouvre quand même
            self.actu = default_actu(cfg, service)
            if self.actu is not None:
                from alerts.newsalert import NewsAlerts
                self.newsalerts = NewsAlerts(cfg.data_dir, lambda: self.cfg, lambda: self.notifier, lambda: self.ideas.opens(), service.last_price, source.now_ms, service.errors)
                self.actu.on_sorted = self.newsalerts.tick
        except Exception as e:
            service.errors["actualité"] = f"{type(e).__name__}: {str(e)[:160]}"
        old_wallet = getattr(self, "wallet", None)
        try:                                                      # V76 : les trades de l'adresse collée dans « Mes trades »
            self.wallet = default_wallet(cfg, service, old_wallet)
            self.wallet.hurry(False)                              # rend ce qui a été prêté par l'ancien lecteur des positions
            self.wallet.lender = getattr(self.hyper, "limiter", None)
        except Exception as e:
            self.wallet = None
            service.errors["mes trades"] = f"{type(e).__name__}: {str(e)[:160]}"
        if old_wallet is not None and old_wallet is not self.wallet:
            old_wallet.stop()
        self.quant = default_quant(cfg, source, service, feed, flow, self.cex, self.options)
        self.longs = default_longs(cfg, source, service)          # V70 : toute la vie de chaque paire, livrée avec le terminal
        from data.longhist import LongKeeper
        self.keeper = LongKeeper(self.longs, service.markets.get, lambda s, a, b: source.candles(s, "1m", a, b), source.now_ms)
        self.heat = default_heat(cfg, source, service, flow)
        self.shots = default_shots(cfg, source, service, flow, self.heat)     # V72 : photos légères des paires sans heatmap
        self._traded = {}                                            # V72 : volumes échangés affichés à côté du carnet
        self.murs = {s: Murs(s, r.book, lambda s=s: _sim_price(service, s), now=lambda: source.now_ms() / 1000) for s, r in {**self.heat, **self.shots}.items()}
        self.liqmaps = default_liqmaps(cfg, source, service)
        self.traps = {}                                           # V72 : « Qui est piégé ? », une lecture par paire (engine/piege.py)
        service.listeners.append(self.alert_cycle)
        service.opening = self._opening
        self.cfg, self.source, self.service, self.alerts, self.notifier = cfg, source, service, alerts, notifier
        self.ideas = getattr(self, "ideas", None) or Ideas(self)
        self._new_desk(cfg)
        self.feed = feed
        self.price_cache = {}
        self._ind_cache = {}
        self._fund = {}                                   # V35 : versements de funding par symbole (historique Binance)
        self._spot = {}                                   # V37 : bougies spot par (symbole, unité de temps) : CVD du spot
        self._size_cache = {}                             # V39 : flux par taille d'ordre par (symbole, unité de temps)
        self._watched = 0.0                               # V70 : heure du dernier contrôle en tâche de fond (watch_data)
        self._checks = {}                                 # V70 : dernier contrôle des données de chaque paire (checkup)
        self.readings = readings_mod.ReadingLog(cfg)
        old_trades = getattr(self, "trades", {})
        self.trades = service.trades
        if old:
            old.stop()
        if old_flow:
            old_flow.stop()
        for hr in old_books:
            hr.stop()
        for kp in old_liq.values():
            kp.stop()
        for ts in old_trades.values():
            ts.stop()
        if old_cex:
            old_cex.stop()
        if old_quant:
            old_quant.stop()
        if old_keep:
            old_keep.stop()
        if feed and self.running:
            feed.start()
        if flow and self.running:
            flow.start()
        if self.running:
            for hr in self._books():
                hr.start()
            for kp in self.liqmaps.values():
                kp.start()
            for ts in self.trades.values():
                ts.start()
            if self.cex:
                self.cex.start()
            if self.options:
                self.options.f.start()
            if self.radar:
                self.radar.start()
            if self.quant:
                self.quant.start()
            if self.hyper:
                self.hyper.start()
            if self.actu:
                self.actu.start()
            if self.wallet:
                self.wallet.start()
            self.keeper.start()
        self._bot_restart()

    def _liqbars(self, cfg, source, feed):
        """V55 : registre des liquidations par minute (data/liqbars.py), créé une fois par dossier de données (gardé quand les réglages
        changent) ; au premier démarrage, amorcé avec les liquidations déjà notées. Données simulées : en mémoire seulement."""
        from data.liqbars import LiqBars, read_jsonl
        live = cfg.source == "binance"
        key = (cfg.data_dir, cfg.source) if live else (None, id(source))   # simulé : neuf à chaque installation (l'historique simulé est refait)
        lb = getattr(self, "liqbars", None)
        if lb is None or getattr(lb, "key", None) != key:
            lb = LiqBars(cfg.data_dir if live else None, now=lambda: source.now_ms() / 1000)
            lb.key = key
            if live:
                lb.load(cfg.symbols)
                cut = time.time() * 1000 - lb.keep
                for s in cfg.symbols:                                   # Binance : chaque liquidation déjà notée, à la seconde
                    lb.seed_events(s, "binance", read_jsonl(Path(cfg.data_dir) / f"liqs_{s.upper()}.jsonl", cut))
                f = getattr(self.cex, "flow", None)
                if f is not None and f.path is not None:                # Bybit et OKX (BTC) : tranches de 5 minutes du registre des bourses
                    if not f.loaded:
                        f.load()
                    with f.lock:
                        rows = {b: dict(r) for b, r in f.liq.items()}
                    for ex in ("bybit", "okx"):
                        lb.seed_buckets("BTCUSDT", ex, {b: (r[ex][0], r[ex][1]) for b, r in rows.items() if ex in r})
                lb.maybe_save(force=True)
        lb.now = lambda: source.now_ms() / 1000
        if feed is not None:
            feed.liqbars = lb
        f = getattr(self.cex, "flow", None)
        if f is not None:
            f.tap_liq = lambda ex, t, side, usd: lb.add("BTCUSDT", ex, t, side, usd)
        return lb

    def _bot_restart(self):
        """(Re)lance l'écoute des commandes envoyées au bot Telegram, si elle est activée et configurée."""
        old = getattr(self, "tgchat", None)
        if old:
            old.close()
        self.tgchat = None
        c = self.cfg
        if self.running and c.bot_on and c.telegram_on:                 # V25 : /etat, /idees, /aide
            self.tgchat = TelegramBot(c, c.data_dir, commands={"etat": self.bot_status, "idees": self.ideas.lines})
            self.tgchat.start()

    # --- Telegram (V25) : reponses du bot, etat du badge, diagnostic pas a pas ---
    def bot_status(self) -> str:
        """/etat : le terminal en bref (prix, tendance de fond, idées et vagues du radar, état des données)."""
        now = self.source.now_ms()
        L = [f"Terminal en marche ({'données simulées' if self.cfg.source == 'simulated' else 'Binance'}), version {VERSION}."]
        from engine.signals import fmt_price
        for sym in self.cfg.symbols:
            px = self.service.last_price(sym)
            reg = self.service.regime(sym)
            L.append(f"• {sym.replace('USDT', '')} : {fmt_price(px)}" if px else f"• {sym.replace('USDT', '')} : données en chargement")
            if reg and reg.get("ready"):
                L[-1] += f" · tendance de fond {reg['label']}"
        L += self.ideas.status_lines(now)
        L.append("Données : " + self.data_line())
        return "\n".join(L)

    def data_line(self) -> str:
        """V70 : le contrôle des données en une ligne, pour /etat (la paire la plus mal en point décide)."""
        got = [self.checkup(s) for s, m in self.service.markets.items() if m.ready]
        if not got:
            return "chargement en cours."
        c = max(got, key=lambda x: ("ok", "info", "wait", "warn", "bad").index(x["state"]))
        head = c["text"][0].lower() + c["text"][1:]
        if not c["issues"]:
            return head.replace("données ", "") + f" ({c['sources']} sources suivies, {c['checks']} recoupements)."
        return f"{head} ({c['symbol'].replace('USDT', '')}) : " + " ; ".join(f"{i['name']}, {i['text']}" for i in c["issues"][:2]) + "."

    def checkup(self, sym: str) -> dict:
        """V70 : chaque source est-elle à jour, les chiffres sont-ils justes (data/checkup.py) ? Refait au plus toutes les 5 secondes par paire.
        `others` : les autres paires qui ont un problème, en une ligne chacune."""
        from data import checkup
        if sym not in self.service.markets:
            raise KeyError(f"symbole inconnu : {sym}")

        def one(s):
            c = self._checks.get(s)
            if c is None or c[0] is not self.service or time.time() - c[1] > (5 if s == sym else 30):
                self._checks[s] = c = (self.service, time.time(), checkup.gather(self, s))
            return c[2]
        out = dict(one(sym))
        out["others"] = [{"symbol": s, "state": o["state"], "text": f"{o['issues'][0]['name']} : {o['issues'][0]['text']}"} for s in self.service.markets if s != sym
                         for o in (one(s),) if o["state"] in ("bad", "warn") and o["issues"]]
        return out

    def watch_data(self, every: float = 300.0) -> None:
        """V70 : le même contrôle, même page fermée, toutes les 5 minutes : des bougies manquantes ou qui ne concordent pas sont relues aussitôt."""
        if time.time() - self._watched < every:
            return
        self._watched = time.time()
        for s, m in self.service.markets.items():
            try:
                redo = self.checkup(s)["redo"] if m.ready else None
                if redo is not None and m.store.reread(redo):
                    self._checks.pop(s, None)
                self.service.errors.pop(f"contrôle {s}", None)
            except Exception as e:                               # le contrôle ne doit jamais arrêter le terminal
                self.service.errors[f"contrôle {s}"] = f"{type(e).__name__}: {str(e)[:120]}"

    def signals_with_state(self, sym: str) -> dict:
        """Ce que le radar sait de la paire, chaque idée avec ce qu'elle est devenue (envoyée, manquée, en attente, et pourquoi)."""
        sg = self.service.signals(sym)
        return {**sg, "ideas": [{**x, "send": self.desk.state_of(x["id"])} for x in sg["ideas"]]}

    def telegram_state(self) -> dict:
        """Etat du badge : configure ou non (et pourquoi), dernier envoi, ecoute des messages."""
        c = self.cfg
        last = notifier_mod.last_for(c.telegram_token, c.telegram_chat_id)
        if not c.telegram_token and not c.telegram_chat_id:
            reason = "Ni token ni chat id enregistrés dans les réglages du terminal."
        elif not c.telegram_token:
            reason = "Token du bot manquant (Réglages → Telegram)."
        elif not c.telegram_chat_id:
            reason = "Chat id manquant (Réglages → Telegram → « Trouver mon chat id »)."
        elif last and not last.get("ok"):
            reason = "Dernier envoi refusé : " + last.get("help", "")
        else:
            reason = "Token et chat id enregistrés" + (" ; dernier envoi réussi." if last.get("ok") else ".")
        t = getattr(self, "tgchat", None)
        return {"on": c.telegram_on, "error": bool(c.telegram_on and last and not last.get("ok")), "reason": reason, "last": last,
                "listening": bool(t), "listenError": (t.last_error if t else None)}

    def telegram_diagnose(self, token: str | None = None, chat: str | None = None) -> dict:
        """Verifie chaque maillon et dit quoi faire : fichier de reglages lu, token et chat id enregistres, token accepte par Telegram,
        conversation trouvee, ecoute des messages, dernier envoi. token / chat : valeurs du formulaire (pas encore enregistrees)."""
        c, steps = self.cfg, []

        def step(name, ok, detail, fix=""):
            steps.append({"name": name, "ok": ok, "detail": detail, "fix": fix})
        files = env_sources(self.env_path)
        txt = self.env_path.with_name(self.env_path.name + ".txt")
        step("Fichier des réglages", bool(files), f"lu : {', '.join(str(f) for f in files)}" if files else f"aucun fichier de réglages : {self.env_path}",
             "Les réglages s'enregistrent avec le bouton « Enregistrer » en bas des Réglages." if not files else
             (f"Un fichier « {txt.name} » existe aussi (Windows cache les extensions) : le terminal le lit, mais « .env » l'emporte." if txt.is_file() and self.env_path.is_file() else ""))
        over = [k for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if os.environ.get(k, "").strip()]
        if over:
            step("Variables du système", None, "défini hors du fichier : " + ", ".join(over), "Ces variables l'emportent sur les Réglages : retire-les si elles sont anciennes.")
        ftok, fchat = clean_token(token) if token else "", clean_chat(chat) if chat else ""
        tok, cid = ftok or c.telegram_token, fchat or c.telegram_chat_id
        step("Token enregistré", bool(c.telegram_token), ("…" + c.telegram_token[-4:]) if c.telegram_token else "aucun",
             "" if c.telegram_token else "Colle le token donné par @BotFather, puis « Enregistrer » (ou un test réussi, qui enregistre tout seul).")
        step("Chat id enregistré", bool(c.telegram_chat_id), c.telegram_chat_id or "aucun",
             "" if c.telegram_chat_id else "Écris « bonjour » à ton bot dans Telegram, puis « Trouver mon chat id ».")
        if (ftok and ftok != c.telegram_token) or (fchat and fchat != c.telegram_chat_id):
            step("Formulaire", False, "les valeurs saisies ne sont pas encore enregistrées", "Clique sur « Enregistrer » en bas des Réglages (ou fais un test réussi).")
        if not tok:
            return {"steps": steps, "ok": False}
        if chat_is_bot(cid, tok):
            step("Chat id", False, f"{cid} est le numéro du bot lui-même (le début du token)",
                 "Il faut TON chat id : écris « bonjour » à ton bot dans Telegram, puis clique sur « Trouver mon chat id ».")
        if not token_ok(tok):
            step("Format du token", False, "ne ressemble pas à un token de bot (123456789:AA… : des chiffres, deux-points, puis environ 35 caractères)",
                 "Recopie-le depuis @BotFather : /mybots → ton bot → API Token.")
        tg = TelegramNotifier(tok, cid, c.telegram_api_base, timeout=12)
        ok, me = tg.call("getMe")
        step("Token accepté par Telegram", ok, f"bot @{me.get('username')}" if ok and isinstance(me, dict) else str(me),
             "" if ok else notifier_mod.explain(str(me)))
        if not ok:
            return {"steps": steps, "ok": False}
        okw, wh = tg.call("getWebhookInfo")
        if okw and isinstance(wh, dict) and wh.get("url"):
            step("Webhook", False, f"le bot envoie ses messages à une autre adresse ({wh['url'][:60]}…)",
                 "Les idées partent quand même, mais le bot ne peut pas lire tes messages. Supprime le webhook si tu ne l'utilises pas.")
        if cid:
            okc, ch = tg.call("getChat", {"chat_id": cid})
            name = (ch.get("username") or ch.get("title") or ch.get("first_name") or "") if okc and isinstance(ch, dict) else ""
            step("Conversation trouvée", okc, f"{ch.get('type', '')} {('@' + name) if name and ch.get('username') else name}".strip() if okc else str(ch),
                 "" if okc else notifier_mod.explain(str(ch)))
        t = getattr(self, "tgchat", None)
        if not c.bot_on:
            step("Lecture de tes messages", None, "désactivée (Réglages → Telegram : « Répondre aux commandes »)",
                 "Les idées partent quand même ; le bot ne répond simplement pas à /etat et /idees.")
        elif not (c.telegram_on and tok == c.telegram_token and cid == c.telegram_chat_id):
            pass                                                     # rien a lire tant que ces valeurs ne sont pas enregistrees
        elif not self.running:
            step("Lecture de tes messages", None, "démarre avec le terminal")
        elif t and t.last_error:
            step("Lecture de tes messages", False, t.last_error, notifier_mod.explain(t.last_error))
        else:
            step("Lecture de tes messages", bool(t), "le bot répond à /etat, /idees et /aide" if t else "pas démarrée",
                 "" if t else "Redémarre le terminal.")
        last = notifier_mod.last_for(tok, cid)
        if last:
            step("Dernier envoi", bool(last.get("ok")), ("réussi" if last.get("ok") else last.get("detail", "")) + f" ({time.strftime('%d/%m %H:%M', time.localtime(last['t']))})",
                 "" if last.get("ok") else last.get("help", ""))
        return {"steps": steps, "ok": all(x["ok"] is not False for x in steps)}

    def traded(self, sym: str, hours: int, step: float):
        """V72 : ce qui s'est échangé à chaque tranche de prix sur les dernières heures, d'après CHAQUE transaction : ({prix: (achats, ventes)}, début).
        None si elles n'y sont pas toutes (rattrapage en cours) : le carnet montre alors la dernière heure reçue en direct. Relu toutes les 2 à
        60 secondes selon la durée."""
        m = self.service.markets[sym]
        fp, now, span = m.fp, self.service.source.now_ms(), hours * 3_600_000
        if fp is None or step <= 0 or fp.covered_ms(now - span, now) < 0.98 * span:
            return None
        key, every = (sym, hours, step), 2_000 if hours <= 1 else 15_000 if hours <= 24 else 60_000
        hit = self._traded.get(key)
        if hit and hit[0] == now // every:
            return hit[1]
        t0 = (now - span) // 300_000 * 300_000
        ks = [k for k in m.store.fine_m5()[-(hours * 12 + 2):] if k.t >= t0]
        if not ks:
            return None
        lo, hi = min(k.l for k in ks), max(k.h for k in ks)
        k0 = int(lo / step + 1e-9)
        n = int(hi / step + 1e-9) - k0 + 1
        if n > 5000:
            return None
        vol, buy = [0.0] * n, [0.0] * n
        fp.add_rows(t0, now + 1, k0, n, step, vol, buy)
        got = ({(k0 + j + 0.5) * step: (buy[j], vol[j] - buy[j]) for j in range(n) if vol[j]}, t0)
        if len(self._traded) > 8:
            self._traded.clear()
        self._traded[key] = (now // every, got)
        return got

    def big_orders(self, sym: str, per: int, least: float, since: int = 0) -> dict:
        """V72 : gros ordres au marché par bougie (engine/gros.py) : ceux de CHAQUE transaction, sans trou, complétés par le direct."""
        ts, tape = self.service.trades.get(sym), self.flow.tapes.get(sym)
        main = ts.big if ts is not None and getattr(ts, "head_t", None) else None
        live = tape.big if tape is not None else None
        least = max(least, gros.floor_of(sym))
        firsts = [x for x in (main.since() if main else None, live.since() if live else None) if x is not None]
        return {"big": gros.rows(main, live, ts.head_t if main else None, per, least, since), "bigMin": least, "bigSince": min(firsts, default=None)}

    def _books(self) -> list:
        """Carnets photographiés : la heatmap (BTC) et les photos légères des autres paires."""
        return [*getattr(self, "heat", {}).values(), *getattr(self, "shots", {}).values()]

    def start_background(self):
        """Demarre les flux temps reel (apres la creation : les tests n'ouvrent aucune connexion)."""
        self.running = True
        if self.feed:
            self.feed.start()
        if self.flow:
            self.flow.start()
        for hr in self._books():
            hr.start()
        if self.cex:
            self.cex.start()
        if self.options:
            self.options.f.start()
        if self.radar:
            self.radar.start()
        if self.quant:
            self.quant.start()
        if self.actu:
            self.actu.start()                                        # V74 : tout de suite : les idées attendent sa première lecture
        if self.wallet:
            self.wallet.start()                                      # V76 : « Mes trades », si une adresse est suivie
        self.keeper.start()
        self._bot_restart()
        self.launched = time.time()
        if self._opening():
            threading.Thread(target=self._start_archives, name="rattrapage", daemon=True).start()
        else:
            self._start_archives()
        if self.cfg.signal_on:
            try:
                self.etf_page()                                  # V72 : les flux des ETF accompagnent chaque idée : lus dès l'ouverture, en tâche de fond
            except Exception as e:
                self.service.errors["ETF"] = f"{type(e).__name__}: {e}"

    def _opening(self) -> bool:
        """V72 : le terminal vient de s'ouvrir et tu attends encore quelque chose : les prix, ton graphique, ou une idée née terminal éteint. Les gros calculs
        (statistiques, archives) passent après, OPENING_S secondes plus tard au plus. Avant, tout partait en même temps et se disputait le processeur : première
        idée après plus de deux minutes, contre une vingtaine de secondes sur le même banc."""
        s = self.service
        return time.time() - self.launched < OPENING_S and not (s.last_update and s.wanted is None and self.ideas.caught_up())

    def _start_archives(self) -> None:
        """V72 : rattrapage des archives (transactions exactes, tailles d'ordres, carte des liquidations), une fois l'ouverture faite."""
        while self._opening():
            if self.stop.wait(0.25):
                return
        for x in (*self.trades.values(), *self.liqmaps.values(), *([self.hyper] if self.hyper else [])):
            x.start()                                                # sans effet si déjà lancé (paires changées entre-temps)

    def shutdown(self):
        self.stop.set()
        self.wake.set()
        if self.feed:
            self.feed.stop()
        if self.flow:
            self.flow.stop()
        for hr in self._books():
            hr.stop()
        for kp in self.liqmaps.values():
            kp.stop()
        for ts in self.trades.values():
            ts.stop()
            try:
                ts.flush()                                   # le jour en cours est sauvegarde : rien a retelecharger au redemarrage
            except Exception:
                pass
        if self.cex:
            self.cex.stop()
        if getattr(self, "quant", None):
            self.quant.stop()
        if getattr(self, "options", None):
            self.options.f.stop()
        if getattr(self, "radar", None):
            self.radar.stop()
        if getattr(self, "hyper", None):
            self.hyper.stop()
        if getattr(self, "actu", None):
            self.actu.stop()
        if getattr(self, "wallet", None):
            self.wallet.stop()                                   # V76 : enregistre les trades lus
        self.keeper.stop()
        if self.tgchat:
            self.tgchat.close()

    # ---------- V36 : mêmes réglages sur tous tes ordinateurs (prefsync.py) ----------
    def _pull_env_at_start(self, cfg):
        """Au démarrage : les réglages (sans secret) changés sur un autre ordinateur depuis la dernière fois sont repris."""
        self.prefs = PrefSync(cfg.data_dir, self.env_path, cfg.sync_dir)
        try:
            self.prefs.align()
            if self.prefs.pull(write_env):
                new = load_config(self.env_path)
                new.port, new.host, new.data_dir = cfg.port, cfg.host, cfg.data_dir
                self.prefs.align()
                return new
        except Exception:                                            # une copie illisible n'empêche jamais le démarrage
            pass
        return cfg

    def pull_env(self, force: bool = False) -> bool:
        """Réglages changés sur un autre ordinateur : appliqués ici (au plus toutes les 20 secondes). True s'il y a eu un changement."""
        if not force and time.time() - self._env_check < 20:
            return False
        self._env_check = time.time()
        with self.prefs_lock:
            if not self.prefs.pull(write_env):
                return False
        cfg = load_config(self.env_path)
        cfg.port, cfg.host, cfg.data_dir = self.cfg.port, self.cfg.host, self.cfg.data_dir
        self.reload(cfg)
        return True

    def prefs_state(self) -> dict:
        applied = False
        try:
            applied = self.pull_env()
        except Exception:
            pass
        ui = self.prefs.newest("ui")
        return {**self.prefs.status(), "envApplied": applied, "uiData": ui["data"] if ui else None}

    def prefs_put(self, body: dict) -> dict:
        data = body.get("data")
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
            raise ValueError("réglages illisibles")
        with self.prefs_lock:
            e = self.prefs.put("ui", data, body.get("t"))
        return {"t": e["t"], "from": e["from"], "mine": e["from"] == self.prefs.device, "data": None if e["from"] == self.prefs.device else e["data"]}

    def prefs_sync_dir(self, body: dict) -> dict:
        """Choix du dossier synchronisé (vide : plus de synchronisation). Les deux copies prennent ensuite la version la plus récente."""
        d = str(body.get("dir") or "").strip()
        if d:
            p = Path(os.path.expanduser(d))
            if not p.is_dir():
                raise ValueError("dossier introuvable sur cet ordinateur : vérifie le chemin (ou installe l'application de ton cloud)")
            try:
                (p / "LiqTerminal").mkdir(exist_ok=True)
            except OSError as e:
                raise ValueError(f"impossible d'écrire dans ce dossier : {e.strerror or e}")
            d = str(p)
        write_env(self.env_path, {"TERMINAL_SYNC_DIR": d})
        self.cfg.sync_dir = d
        with self.prefs_lock:
            self.prefs.sync_dir = d
            self.prefs.align()
            if d and not self.prefs.newest("env"):
                self.prefs.push_env()
        self._env_check = 0.0
        return self.prefs_state()

    def prefs_export(self) -> dict:
        ui = self.prefs.newest("ui")
        from prefsync import read_env
        return {"v": 1, "app": "Liq Terminal", "exported": int(time.time() * 1000), "from": self.prefs.device,
                "ui": ui["data"] if ui else {}, "env": read_env(self.env_path)}

    def prefs_import(self, body: dict) -> dict:
        doc = body.get("doc")
        if not isinstance(doc, dict) or not isinstance(doc.get("ui"), dict):
            raise ValueError("ce fichier n'est pas un export des réglages du terminal")
        ui = {k: v for k, v in doc["ui"].items() if isinstance(k, str) and isinstance(v, str)}
        env = {k: str(v) for k, v in (doc.get("env") or {}).items() if isinstance(k, str) and env_shareable(k) and "\n" not in str(v)}
        with self.prefs_lock:
            self.prefs.put("ui", ui)
            if env:
                write_env(self.env_path, env)
                self.prefs.push_env()
        if env:
            cfg = load_config(self.env_path)
            cfg.port, cfg.host, cfg.data_dir = self.cfg.port, self.cfg.host, self.cfg.data_dir
            self.reload(cfg)
        return self.prefs_state()

    @staticmethod
    def _paid_since(rows, now: int) -> bool:
        """V70 : un versement de funding vient de tomber (la période est finie depuis 5 secondes) et n'est pas encore dans la liste : on le
        demande sans attendre, au lieu de montrer jusqu'à 5 minutes l'estimation de la période suivante à sa place."""
        return len(rows) > 1 and now >= 2 * rows[-1][0] - rows[-2][0] + 5000

    def funding_rows(self, sym: str, t0: int) -> tuple:
        """V35 : versements de funding de Binance depuis t0 (ms), gardés en mémoire : on ne redemande que la suite (toutes les 5 minutes)
        ou le début manquant. Rend (versements, erreur)."""
        with self.fund_lock:
            c = self._fund.get(sym) or {"rows": [], "from": None, "at": 0.0, "err": None, "tried": 0.0}
            self._fund[sym] = c
            wall = time.time()
            if wall - c["tried"] < (60 if c["err"] else 0):
                return c["rows"], c["err"]
            try:
                now = self.source.now_ms()
                if c["from"] is None or t0 < c["from"]:
                    old = c["rows"]
                    got = self.source.funding_history(sym, t0, (old[0][0] - 1) if old else now)
                    c["rows"] = sorted({t: r for t, r in list(got) + list(old)}.items())
                    c["from"], c["at"] = t0, wall
                elif wall - c["at"] > (20 if self._paid_since(c["rows"], now) else 300):
                    last = c["rows"][-1][0] if c["rows"] else t0
                    got = self.source.funding_history(sym, last + 1, now)
                    c["rows"] = sorted({t: r for t, r in list(c["rows"]) + list(got)}.items())
                    c["at"] = wall
                c["err"] = None
            except Exception as e:                                   # réseau, source sans historique : on garde ce qu'on a
                c["err"] = f"{type(e).__name__}: {str(e)[:120]}"
            c["tried"] = wall
            return c["rows"], c["err"]

    def spot_rows(self, sym: str, tf: str, t0: int) -> tuple:
        """V37 : bougies SPOT de la même paire depuis t0, gardées en mémoire ; on ne redemande que la fin (au plus toutes les 20 secondes)
        ou le début manquant. Rend (bougies, erreur)."""
        from data.store import REREAD, merge
        with self.fund_lock:
            c = self._spot.get((sym, tf)) or {"rows": [], "from": None, "at": 0.0, "err": None, "tried": 0.0}
            self._spot[(sym, tf)] = c
            wall = time.time()
            if wall - c["tried"] < (60 if c["err"] else 20):
                return c["rows"], c["err"]
            c["tried"] = wall
        try:
            now = self.source.now_ms()
            rows = list(c["rows"])
            if c["from"] is None or t0 < c["from"]:
                rows = self.source.spot_candles(sym, tf, t0, now)
                frm = t0
            else:
                tail = self.source.spot_candles(sym, tf, rows[-min(REREAD, len(rows))].t if rows else t0, now)      # V70 : les dernières fermées aussi
                merge(rows, tail)
                frm = c["from"]
            rows = rows[-6000:]
            with self.fund_lock:
                c.update(rows=rows, err=None, at=wall, **{"from": frm})
        except Exception as e:                                       # spot injoignable : le perpétuel reste affiché
            with self.fund_lock:
                c["err"] = f"{type(e).__name__}: {str(e)[:120]}"
        return c["rows"], c["err"]

    def agg_funding(self, sym: str, prem: dict, oi_now, hours) -> dict | None:
        """V37 : funding en cours de Binance, Bybit, OKX et Hyperliquid, pondéré par l'intérêt ouvert (dollars) de chacune."""
        from engine import subcharts
        rows = []
        if prem.get("funding") is not None and oi_now and prem.get("mark"):
            rows.append({"ex": "Binance", "funding": prem["funding"], "intervalH": hours or 8.0, "oiUsd": oi_now[1] * prem["mark"]})
        ext = getattr(self.service, "ext", None)
        try:
            snap = ((ext.derivs.get("perps") or {}).get(sym) or {}) if ext is not None else {}
            rows += [r for r in snap.get("rows") or [] if isinstance(r, dict)]
        except Exception:
            pass
        return subcharts.aggregate_funding(rows)

    def series_page(self, sym: str, tf: str, have: str = "", bands: str = "", only: str | None = None, gone=None) -> dict:
        """V46 : courbes des VWAP pour la page. Elles ne changent vraiment qu'a chaque nouvelle bougie : tant que la page a la version
        en cours (meme derniere bougie, meme minute), la reponse tient en quelques octets au lieu de 390 Ko toutes les 20 secondes.
        Les nombres sont ecrits avec 8 chiffres significatifs (bien plus fin qu'un pixel) : la reponse pese moitie moins.
        V72 : `only` : seulement ces courbes (D, W, M, Q, Y : VWAP des périodes ; A : VWAP ancrés) ; None : toutes."""
        svc = self.service
        m = svc.markets.get(sym)
        ok = m is not None and m.ready and tf in TFS and m.store.h1
        st_ = m.store if ok else None                                # version : dernieres bougies connues (1 h, 5 min, 1 min) et minute en cours
        bk = tuple(k for k in vwapx.BAND_KEYS if k in set((bands or "").split(",")))         # V61 : VWAP ancrés avec bandes demandés
        kinds = None if only is None else tuple(k for k in (*vwapx.KIND_MS, "A") if k in set(only.split(",")))
        ver = (f"{st_.h1[-1].t}:{len(st_.h1)}:{st_.m5[-1].t if st_.m5 else 0}:{st_.m1[-1].t if tf in ('1m', '3m') and st_.m1 else 0}:"
               f"{int(time.time() // 60)}:{getattr(self, '_epoch', 0)}:{','.join(bk)}{'' if kinds is None else ':' + ''.join(kinds)}") if ok else ""
        if have and ver and have == ver:
            return {"same": True, "ready": True, "v": ver}
        cache = self.__dict__.setdefault("_series_cache", {})
        key = (id(svc), sym, tf, bk, kinds)
        c = cache.get(key)
        if c is not None and c[0] == ver and ver:
            return c[1]
        d = svc.get_series(sym, tf, bk, kinds, gone)
        if d.get("ready") and ver:
            d = _slim(d)
            d["v"] = ver
            now = time.time()                                        # V72 : une réponse ne sert plus après une minute ; douze restaient en mémoire (11 Mo)
            cache.pop(key, None)
            cache[key] = (ver, d, now)
            _trim(cache, 4, lambda x: now - x[2] > 60)
        return d

    def forget_states(self) -> None:
        """V46 : vide les etats et courbes gardes, et change la version annoncee a la page (qui redemande alors tout)."""
        self.__dict__.setdefault("_state_cache", {}).clear()
        self.__dict__.setdefault("_series_cache", {}).clear()
        self._epoch = getattr(self, "_epoch", 0) + 1

    STATE_TAIL = 80                                                  # bougies renvoyees a une page qui a deja l'historique

    def state_page(self, sym: str, tf: str, scope: str = "all", src: str = "all", have: str = "", gone=None) -> dict:
        """V46 : etat d'un graphique pour la page, sans travail inutile.
        - `have` : version que la page affiche deja (champ « v » de sa derniere reponse, pour le meme instrument et la meme unite de
          temps). Rien de neuf depuis : reponse de quelques octets {"same": true} (avant : 310 Ko recalcules et renvoyes toutes les
          2 secondes). Du neuf : seules les dernieres bougies sont renvoyees (« tail »), la page garde le reste.
        - deux demandes du meme etat entre deux rafraichissements (autre onglet, telephone, changement d'unite) : calcule une seule fois."""
        svc = self.service
        self.page_at, self.page_sym = time.monotonic(), sym          # V72 : une page est ouverte, sur cette paire (voir keep_ready)
        ver = f"{svc.last_update:.3f}.{getattr(self, '_epoch', 0)}"
        m = svc.markets.get(sym)
        ready = m is not None and m.ready
        if have and have == ver and ready:
            return {"same": True, "ready": True, "symbol": sym, "tf": tf, "v": ver, "lastUpdate": svc.last_update,
                    "now": self.source.now_ms(), "error": svc.errors.get(sym)}
        cache = self.__dict__.setdefault("_state_cache", {})
        key = (id(svc), sym, tf, scope, src)
        c = cache.get(key)
        if c is not None and c[0] == ver and time.time() - c[2] < 6.0:
            st = c[1]
        else:
            st = svc.get_state(sym, tf, scope, src, gone)
            if st.get("ready"):
                st["v"] = ver
                now = time.time()                                    # V72 : un état ne sert plus après 6 secondes ; seize restaient en mémoire
                cache.pop(key, None)
                cache[key] = (ver, st, now)
                _trim(cache, 6, lambda x: now - x[2] > 6.0)
        if have and st.get("ready") and len(st.get("candles") or ()) > self.STATE_TAIL:
            return {**st, "candles": st["candles"][-self.STATE_TAIL:], "tail": True}
        return st

    OPTIONS = ("flux", "paris", "niveaux", "amplitude", "echeances")

    def options_page(self, part: str, h: int = 24, price: float | None = None, t: int | None = None, watched: bool = True) -> dict:
        """V71 : page Options : un onglet (`part`), ou « touche » : les chances de toucher `price` avant l'heure `t` (ms)."""
        v = getattr(self, "options", None)
        if v is None:
            bad = getattr(self, "options_error", None)
            return {"ok": False, "why": f"le flux d'options n'a pas démarré ({bad}) ; le reste du terminal marche normalement" if bad else
                    "coupé dans les réglages (TERMINAL_OPTION_WHALES=0)" if self.cfg.source == "binance" else "le flux d'options ne se lit que sur les données réelles"}
        if watched and part not in ("graphe", "resume"):
            v.f.touch()                                              # page ouverte : lecture toutes les 20 secondes au lieu de 5 minutes
        try:
            if part == "touche":
                return {"ok": True, "d": v.touch(float(price or 0), int(t or 0))}
            if part == "graphe":                                     # l'éventail et les gros paris dessinés sur le graphique
                return {"ok": True, "d": v.graphe()}
            if part == "resume":                                     # l'essentiel : page Quant
                d = v.brief()
                return {"ok": True, "d": d} if d else {"ok": False, "why": "première lecture des options en cours"}
            if part not in self.OPTIONS:
                return {"ok": False, "why": "onglet inconnu"}
            d = getattr(v, part)(h) if part in ("flux", "paris") else getattr(v, part)()
            return {"ok": True, "part": part, "state": v.state(), "d": d}
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ok": False, "why": f"{type(e).__name__}: {e}"}

    def options_depth(self, days: int) -> dict:
        """V71 : profondeur du flux d'options lu dans les archives de Deribit, choisie dans la page (gardée sur ce PC seulement)."""
        v = getattr(self, "options", None)
        if v is None or not v.f.depth:
            return {"ok": False, "why": "les archives d'options sont coupées sur ce terminal"}
        v.f.deepen(days)
        return {"ok": True, "state": v.state()}

    def quant_page(self, sym: str, whale_min: float | None = None) -> dict:
        """V45 : mesures exactes d'une paire (CVD tick par tick, regime de marche, carnet, profil exact, options, reseau Bitcoin) et
        etat de sante de chaque source."""
        hub = getattr(self, "quant", None)
        if hub is None:
            return {"ok": False, "why": "coupé dans les réglages (TERMINAL_QUANT=0)" if not getattr(self.cfg, "quant_on", True)
                    else "le moteur exact ne tourne que sur les données réelles", "lever": self._lever_safe(sym, None)}
        try:
            out = hub.snapshot(sym, whale_min=whale_min)
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ok": False, "why": f"{type(e).__name__}: {e}"}
        if out.get("ok", True) is not False:
            wall = self.murs.get(sym)
            out = {**out, "lever": self._lever_safe(sym, out), "walls": wall.read() if wall else None}      # V56 : copie (la photo du moteur est gardée en mémoire) ; V72 : les murs du graphique
        return out

    def etf_page(self) -> dict:
        """V65 : flux des ETF au comptant de BTC, ETH et SOL (24 h, 48 h, semaine, mois, détail par fonds). Lecture en tâche de fond :
        la page reçoit tout de suite la dernière photo (gardée sur le disque), jamais d'attente du réseau."""
        if not getattr(self.cfg, "etf_on", True):
            return {"ok": False, "why": "coupé dans les réglages (TERMINAL_ETF=0)"}
        if self.cfg.source != "binance" and self.etf is None:
            return {"ok": False, "why": "flux des ETF : données réelles uniquement"}
        with self.etf_lock:
            if self.etf is None:
                from ingest.etf import EtfFlows

                def price(asset):
                    sym = asset + "USDT"
                    return self.service.last_price(sym) if sym in self.cfg.symbols else None
                self.etf = EtfFlows(self.cfg.data_dir, key=lambda: getattr(self.cfg, "etf_key", ""), price=price)
        try:
            return self.etf.snapshot()
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ok": False, "why": f"{type(e).__name__}: {e}"}

    def spot_profiles_page(self, sym: str, kinds) -> dict:
        """V67 : profils de volume du comptant (mêmes outils que ceux des perpétuels) et leurs niveaux clés comparés à ceux des perpétuels.
        Bougies du comptant lues en tâche de fond : la page reçoit tout de suite ce qui est prêt."""
        if sym not in self.cfg.symbols:
            return {"ready": False, "symbol": sym, "error": f"paire non suivie : {sym}"}
        if not hasattr(self.source, "spot_candles"):
            return {"ready": False, "symbol": sym, "error": "bougies du comptant indisponibles avec cette source"}
        with self.etf_lock:
            sp = self.spotprof.get(sym)
            if sp is None:
                from data.spotprof import SpotProfiles

                def perp(k, sym=sym):
                    m = self.service.markets.get(sym)
                    if m is None or not m.ready:
                        return None
                    with self.service.lock:
                        return m.session_profile(k) if k in ("D", "W", "M") else m.extra_profile(k)

                def perp_naked(k, sym=sym):
                    m = self.service.markets.get(sym)
                    if m is None or not m.ready:
                        return []
                    with self.service.lock:
                        return m.naked_list(k)
                sp = self.spotprof[sym] = SpotProfiles(
                    sym, candles=lambda iv, a, b, sym=sym: self.source.spot_candles(sym, iv, a, b),
                    fp=lambda sym=sym: getattr((self.service.trades or {}).get(sym + ":spot"), "fp", None),
                    perp=perp, perp_naked=perp_naked, price=lambda sym=sym: self.service.last_price(sym), now_ms=self.source.now_ms)
        try:
            return _slim(sp.snapshot(kinds))
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ready": False, "symbol": sym, "error": f"{type(e).__name__}: {e}"}

    def _lever_safe(self, sym: str, snap: dict | None) -> dict:
        try:
            return self.lever_view(sym, snap)
        except Exception as e:                                       # une erreur ici ne prive pas la page du reste
            return {"error": f"{type(e).__name__}: {e}"}

    def trap_page(self, sym: str) -> dict:
        """V72 : « Qui est piégé ? » (engine/piege.py) : quel côté perd, à quels prix ses positions sont fermées de force, et ce que ça annonce
        d'habitude (reports/piege_ALL.json, tools/mesure_piege.py)."""
        m = self.service.markets.get(sym)
        if m is None or not getattr(m, "ready", False):
            return {"ready": False, "symbol": sym, "why": "marché pas encore prêt" if m is not None else f"paire non suivie : {sym}"}
        from engine import piege
        with self.trap_lock:
            s = self.traps.get(sym)
            if s is None:
                def oi_at(sym=sym):
                    kp = self.liqmaps.get(sym)
                    if kp is not None:
                        return kp._oi_at()
                    live = dict(self.service.markets[sym].store.oi)            # carte des liquidations coupée : les 29 jours de Binance
                    return lambda t: live.get(t - 300_000)

                def ratios(sym=sym):
                    r, now = getattr(self, "radar", None), self.service.markets[sym].store.ctx.get("ls_global") or []
                    ser = r.series.get(sym) if r is not None else None         # un mois de relevés, toutes les 4 heures, puis celui de maintenant
                    return (list(ser.ls) if ser is not None else []) + ([float(now[-1][1])] if now else [])
                s = self.traps[sym] = piege.Suivi(lambda since, sym=sym: self.service.hours(sym, since), oi_at, ratios, self.source.now_ms)
        out = s.page(self.service.last_price(sym))
        rep = reports_mod.load(self.service.report_dirs, "ALL", "piege")
        return {**out, "symbol": sym, "after": {k: rep.get(k) for k in ("rows", "coins", "period", "lever")} if rep else None}

    def hyper_page(self, sym: str, window: str = "") -> dict:
        """V73 : les vraies positions ouvertes sur Hyperliquid (engine/coinces.py) : entrées encore ouvertes, coincées ou en gain, prix où elles sont
        fermées de force, et si l'estimation faite sur Binance (trap_page) voit les mêmes piégés."""
        h = self.hyper
        if h is None or sym not in h.coins:
            why = "lecture coupée (TERMINAL_HYPER=0)" if not getattr(self.cfg, "hyper_on", True) else self.service.errors.get("Hyperliquid") or \
                ("données simulées : pas de vraies positions" if self.cfg.source != "binance" else f"paire non suivie : {sym}")
            return {"ready": False, "symbol": sym, "why": why, "off": True}
        from engine import coinces
        coin, st = h.coins[sym], h.status()
        if coin in h.ctx and h.ctx[coin] is None:
            return {"ready": False, "symbol": sym, "why": f"{coin} n'est pas cotée sur Hyperliquid", "off": True}
        ctx, rates, now = h.ctx.get(coin), h.rates.get(coin) or {}, self.source.now_ms()
        key = (now // 3_600_000, len(rates), max(rates, default=0))
        kept = self._dated.get(sym)
        if kept is None or kept[0] != key:
            from ingest.hyper import RATE_DAYS
            with h.lock:
                rates = dict(rates)
            kept = self._dated[sym] = (key, coinces.Dates(rates, self.service.hours(sym, now - (RATE_DAYS + 2) * 86_400_000)))
        out = coinces.read(h.rows(coin), h.mark(coin) or self.service.last_price(sym), ctx[1] if ctx else None, kept[1], window, self.trap_page(sym))
        if not out["ready"] and not h.threads:                            # il démarre le dernier, pour ne pas ralentir l'ouverture
            out["why"] = "la lecture commence dans un instant, quand le terminal a fini de s'ouvrir"
        return {**out, "symbol": sym, "status": st}

    def news_page(self, coin: str = "", top: int = 0) -> dict:
        """V74 : page Macro, onglet Actualité (ingest/actu.py) ; top : seulement les plus fortes des 48 dernières heures."""
        if self.actu is None:
            why = "lecture coupée dans les réglages" if not getattr(self.cfg, "news_on", True) else self.service.errors.get("actualité") or "elle n'est lue qu'avec les données réelles"
            return {"ready": False, "why": why}
        coin = coin.upper().replace("USDT", "")
        coin = coin if coin in self.actu.pairs or (coin == "ECO" and not top) else ""
        return {"ready": True, **(self.actu.top(min(top, 10), coin) if top > 0 else self.actu.page(coin))}

    def wallet_page(self, period: str = "", coin: str = "") -> dict:
        """V76 : page « Mes trades » : les trades de l'adresse collée, leur bilan et ce qui se change (engine/bilan.py)."""
        w = self.wallet
        if w is None:
            return {"ready": False, "address": "", "why": self.service.errors.get("mes trades") or "lecture coupée"}
        w.seen()
        if not w.addr:
            return {"ready": False, "address": "", "rev": w.rev}
        from engine import bilan
        from ingest.hyper import name_of
        ideas = [(name_of(t["symbol"]), 1 if t["side"] == "long" else -1, t["created"]) for t in self.ideas_sent()]
        return {"ready": True, "address": w.addr, "rev": w.rev, "fatal": w.fatal, "status": w.status(), "subs": w.subs, "check": w.check(), "spot": w.spot(),
                **w.read(lambda: bilan.page(w.trades(), w.now(), w.paths, w.orders, w.orders_from, w.open, w.trig if w.trig_t else None, w.now_paths, ideas, period, coin))}

    def ideas_sent(self) -> list:
        """Les idées de trade du journal (sans les alertes de prudence)."""
        return [t for t in list(self.desk.trades) if t.get("mode") != "alerte" and t.get("created")]

    def wallet_trade(self, tid: str) -> dict:
        """V76 : le trajet du prix d'un trade, ses entrées et ses sorties."""
        if self.wallet is None:
            raise KeyError("lecture coupée")
        return self.wallet.detail(tid)

    def wallet_set(self, body: dict) -> dict:
        w = self.wallet
        if w is None:
            return {"ok": False, "detail": "lecture coupée"}
        if body.get("forget"):
            w.forget()
            return {"ok": True}
        try:
            return {"ok": True, "address": w.follow(str(body.get("address") or "")[:400])}
        except ValueError as e:
            return {"ok": False, "detail": str(e)}

    def news_wait(self, since: int, seconds: float = 25.0) -> dict:
        """V75 : répond dès que l'actualité change (ou au bout de 25 secondes) : la page n'a plus à demander sans arrêt. rev : numéro de l'actualité, 0 si elle n'est pas lue."""
        a = self.actu
        return {"rev": a.wait(since, seconds) if a is not None else 0}

    def zones_page(self, sym: str) -> dict:
        """V74 : « Est-ce que ça marche ? » : les zones de squeeze notées en arrière-plan, jugées sur ce que le prix a fait ensuite (data/zones.py)."""
        return {"ready": False, "why": "les vraies positions ne sont pas lues"} if self.zones is None else {"ready": True, "symbol": sym, **self.zones.page(sym)}

    def lever_view(self, sym: str, snap: dict | None = None) -> dict:
        """V56 : le LEVIER des perpétuels, mesuré : intérêt ouvert (et son rang sur 30 jours), financement, part des comptes longs (Binance),
        liquidations réelles des dernières 24 heures (notées par le terminal), intérêt ouvert rapporté au volume du comptant.
        V72 : les prix où les positions sont fermées de force viennent de trap_page (avant : toute position finissait liquidée, 6 à 15 fois trop)."""
        m = self.service.markets.get(sym)
        if m is None or not getattr(m, "ready", False):
            return {"error": "marché pas encore prêt"}
        from engine.subcharts import period_hours
        now = self.source.now_ms()
        with self.service.lock:
            price = m.price()
            oi_pts = sorted(m.store.oi.items())
            oi_now = m.store.oi_now
            d1, d7 = m.oi_change(86_400_000), m.oi_change(7 * 86_400_000)      # V70 : même mesure que le panneau Marché
            prem, fund_rows = dict(m.store.ctx.get("premium") or {}), list(m.store.ctx.get("funding") or [])
        unit = sym.replace("USDT", "")
        # intérêt ouvert : maintenant, variations, rang parmi les relevés des 30 derniers jours
        cur = (int(oi_now[0]), float(oi_now[1])) if oi_now else (oi_pts[-1] if oi_pts else None)
        oi = None
        if cur:
            hist = [v for t, v in oi_pts if t >= now - 30 * 86_400_000]
            oi = {"coins": cur[1], "usd": cur[1] * price, "t": cur[0], "unit": unit,
                  "chg24h": d1 / 100 if d1 is not None else None, "chg7d": d7 / 100 if d7 is not None else None,
                  "rank30": round(100.0 * sum(1 for v in hist if v < cur[1]) / len(hist)) if len(hist) >= 50 else None,
                  "days": (now - oi_pts[0][0]) / 86_400_000 if oi_pts else 0}
        fu, fund_h = prem.get("funding"), period_hours(fund_rows)         # V69 : période de 4 heures pour le PUMP
        drv = (snap or {}).get("derivs") or {}
        others = drv.get("others") or {}
        lb = getattr(self, "liqbars", None)
        liq24 = lb.totals(sym, now - 86_400_000) if lb is not None else None
        liq1 = lb.totals(sym, now - 3_600_000) if lb is not None else None
        sp = (((snap or {}).get("spotPerp") or {}).get("windows") or {}).get("24h") or {}
        spot_vol = (sp.get("spot") or {}).get("volUsd")
        perp_vol = (sp.get("perp") or {}).get("volUsd")
        return {"oi": oi,
                "funding": {"binance": fu, "annual": fu * 24 / fund_h * 365 if fu is not None else None, "next": prem.get("next_funding"),
                            "okx": (others.get("okx") or {}).get("funding"), "bybit": (others.get("bybit") or {}).get("funding")},
                "longShare": drv.get("longShare"), "longShort": drv.get("longShort"),
                "liq24": liq24, "liq1": liq1,
                "oiToSpot": (oi["usd"] / spot_vol) if (oi and spot_vol) else None,
                "perpToSpot": (perp_vol / spot_vol) if (perp_vol and spot_vol) else None}

    def cex_page(self) -> dict:
        """V44 : liquidations BTC sur 6, 12, 24 et 48 heures et gros ordres executes par bourse (data/cexflow.py), avec le mouvement du
        BTC sur chaque fenetre (bougies 5 minutes du terminal) pour lire les deux ensemble."""
        cx = getattr(self, "cex", None)
        if cx is None:
            why = ("coupé dans les réglages (TERMINAL_CEXFLOW=0)" if not getattr(self.cfg, "cexflow_on", True)
                   else "le BTC n'est pas dans tes paires (TERMINAL_SYMBOLS)")
            return {"ok": False, "why": why}
        try:
            out = cx.flow.summary()
            out.update(cx.status())
            now = out["now"]
            m = self.service.markets.get("BTCUSDT")
            moves = {}
            if m is not None and m.ready:
                px = m.price()
                cs = m.store.m5 if m.store.m5 and m.store.m5[0].t <= now - 48 * 3_600_000 else (m.store.h1 or m.store.m5)
                for h in out["windows"]:
                    a = now - h * 3_600_000
                    sel = [k for k in cs[-1200:] if k.t + 150_000 >= a]
                    if sel and px:
                        moves[str(h)] = {"from": sel[0].o, "to": px, "pct": (px / sel[0].o - 1) * 100 if sel[0].o else None,
                                         "hi": max(k.h for k in sel), "lo": min(k.l for k in sel)}
                out["price"] = px
            out["moves"] = moves
            return out
        except Exception as e:                                       # la page ne doit jamais casser le terminal
            return {"ok": False, "why": f"{type(e).__name__}: {e}"}

    POS_WINDOW = {"1m": 60, "3m": 40, "5m": 48, "15m": 32, "1h": 24, "4h": 18, "1d": 14, "1w": 8, "1M": 6}

    def indicators(self, sym: str, tf: str, fund: bool = False, spot: bool = False, liq: bool = False, opt: bool = False) -> dict:
        """V30 : sous le graphique, l'interet ouvert, le delta, le CVD... (voir _indicators). V71 : `opt` ajoute le flux d'options de chaque bougie ; il change toutes
        les 20 secondes et ne fait rien recalculer du reste."""
        out = self._indicators(sym, tf, fund, spot, liq)
        if not opt or not out.get("ready"):
            return out
        ov = getattr(self, "options", None) if sym == "BTCUSDT" else None
        try:
            if ov is not None:
                ov.f.touch()                                         # fenêtre affichée : lecture toutes les 20 secondes
                return {**out, **ov.candles([t * 1000 for t in out["times"]], self.source.now_ms() + 1)}
        except Exception as e:                                       # l'intérêt ouvert, le delta... ne dépendent jamais des options
            self.service.errors["options"] = f"{type(e).__name__}: {str(e)[:160]}"
        return {**out, "optOk": False, "optNet": [], "optUp": [], "optDn": [], "optSince": None, "optPast": None, "optT": None}

    def _indicators(self, sym: str, tf: str, fund: bool, spot: bool, liq: bool) -> dict:
        """V30 : sous le graphique, l'interet ouvert en bougies (releves de l'adresse Binance, 29 jours, des archives de la carte des
        liquidations, plusieurs mois, et V33 : des archives depuis decembre 2021, une valeur par heure) et le delta de chaque bougie avec son cumul (CVD), pour les memes bougies que le graphique."""
        from engine import subcharts
        from engine.atr import INTERVAL_MS
        m = self.service.markets.get(sym)
        if m is None:
            raise KeyError(f"symbole inconnu : {sym}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"symbol": sym, "tf": tf, "ready": False}
        with self.service.lock:
            cs = m.perp_candles(tf)
            live = dict(m.store.oi)
            oi_now = m.store.oi_now
            prem = dict(m.store.ctx.get("premium") or {})
        fr, ferr = self.funding_rows(sym, cs[0].t) if (fund and cs) else ([], None)
        sp, serr = self.spot_rows(sym, tf, cs[0].t) if (spot and cs) else ([], None)
        kp = self.liqmaps.get(sym)
        arch = [kp.archive.points() if kp is not None and kp.archive is not None else {},
                kp.deep.points() if kp is not None and kp.deep is not None else {}]      # V33 : années précédentes, une valeur par heure (les relevés 5 minutes passent devant)
        key = (sym, tf, len(cs), cs[-1].t if cs else 0, cs[-1].c if cs else 0, cs[-1].v if cs else 0, len(live), sum(map(len, arch)), fund, len(fr),
               prem.get("funding"), ferr, tuple(oi_now) if oi_now else None, spot, len(sp), sp[-1].v if sp else 0, serr,
               liq, self.liqbars.revision(sym) if (liq and getattr(self, "liqbars", None) is not None) else 0)
        hit = self._ind_cache.get((sym, tf, fund, spot, liq))
        if hit and hit[0] == key:
            return hit[1]
        now = self.source.now_ms()
        times = [k.t for k in cs]
        since = times[0] - 4 * INTERVAL_MS[tf] if times else 0       # V70 : seulement les relevés que le graphique montre
        ts, vs = subcharts.merge_points(live, arch, oi_now, now, since)     # V37 : + l'intérêt ouvert à l'instant
        oi = subcharts.oi_candles(times, INTERVAL_MS[tf], ts, vs)
        d, cvd = subcharts.deltas(cs)
        du, exact = subcharts.deltas_usd(cs)                         # V37 : delta en dollars (exact quand Binance le donne)
        win = self.POS_WINDOW.get(tf, 24)
        pos = subcharts.positions(cs, oi, d, win)                    # V37 : qui ouvre, qui ferme
        out = {"symbol": sym, "tf": tf, "ready": True, "unit": sym.replace("USDT", ""), "times": [t // 1000 for t in times],
               "oi": oi, "delta": d, "cvd": cvd, "deltaUsd": du, "deltaExact": exact, "close": [k.c for k in cs],
               "oiSince": min([t for t in (x.first() if hasattr(x, "first") else min(x, default=None) for x in arch + [live]) if t is not None], default=None), "realDelta": any(x is not None for x in d),
               "oiLive": bool(oi_now and ts and ts[-1] == int(oi_now[0])), "oiAt": ts[-1] if ts else None, **pos}
        if spot:                                                     # V37 : delta et CVD du marché spot (Binance)
            sd, sdu = subcharts.align_spot(times, sp)
            out.update(spotDelta=sd, spotDeltaUsd=sdu, spotErr=serr, spotOk=any(x is not None for x in sd))
        if fund:                                                     # V35 : funding de chaque bougie (% par 8 h), barre en cours estimée
            out.update(subcharts.funding_bars(times, INTERVAL_MS[tf], fr, prem.get("funding") if fr else None, now, prem.get("next_funding")))
            out.update(fundNext=prem.get("next_funding"), fundErr=ferr, fundEx="Binance",
                       fundAgg=self.agg_funding(sym, prem, oi_now, out.get("fundHours")))
            last_f = next((v for v in reversed(out["funding"]) if v is not None), None)
            out["posNote"] = subcharts.crowding(pos["posSum"], last_f)
        if liq:                                                      # V55 : liquidations de chaque bougie (longs, shorts), enregistrées par le terminal
            lb = getattr(self, "liqbars", None)
            if lb is not None:
                out.update(lb.bars(sym, times, now))
                out["liqOk"] = out["liqSince"] is not None
            else:
                out.update(liqOk=False, liqLong=[], liqShort=[], liqEx=[], liqSince=None)
        self._ind_cache.pop((sym, tf, fund, spot, liq), None)
        self._ind_cache[(sym, tf, fund, spot, liq)] = (key, out)
        _trim(self._ind_cache, 4)                                    # V72 : seulement les derniers graphiques ouverts (avant : tous ceux déjà vus)
        return out

    def size_flow(self, sym: str, tf: str) -> dict:
        """V39 : delta en dollars par TAILLE d'ordre (moins de 1 000 $ ... plus d'un million), perpetuel et spot Binance, pour les memes
        bougies que le graphique (engine/sizeflow.py). Mode simule : repartition fabriquee a partir du delta des bougies."""
        from engine import sizeflow
        from engine.atr import INTERVAL_MS
        m = self.service.markets.get(sym)
        if m is None:
            raise KeyError(f"symbole inconnu : {sym}")
        if tf not in TFS:
            raise KeyError(f"timeframe inconnu : {tf}")
        if not m.ready:
            return {"symbol": sym, "tf": tf, "ready": False}
        with self.service.lock:
            cs = m.perp_candles(tf)
        if not cs:
            return {"symbol": sym, "tf": tf, "ready": False}
        step, times = INTERVAL_MS[tf], [k.t for k in cs]
        perp, spot = self.trades.get(sym), self.trades.get(f"{sym}:spot")
        hist = {m: self.trades.get(f"{sym}:hist:{m}") for m in ("perp", "spot")}
        key = (sym, tf, len(cs), times[-1], cs[-1].v, perp.flow.version if perp else None, spot.flow.version if spot else None,
               tuple(len(h.done) if h else None for h in hist.values()), int(time.time() // 10))
        hit = self._size_cache.get((sym, tf))
        if hit and hit[0] == key:
            return hit[1]
        out = {"symbol": sym, "tf": tf, "ready": True, "times": [t // 1000 for t in times], "edges": list(sizeflow.EDGES),
               "names": sizeflow.NAMES, "groups": [[n, d, list(c)] for n, d, c in sizeflow.GROUPS]}
        if self.cfg.source != "binance":
            out["perp"] = {**sizeflow.simulated(cs, 7), "ok": True, "simulated": True}
            sp, serr = self.spot_rows(sym, tf, cs[0].t)
            if sp:
                idx = {k.t: k for k in sp}
                al = [idx.get(t) for t in times]
                sim = sizeflow.simulated([k or cs[i] for i, k in enumerate(al)], 11)
                for c in range(sizeflow.NCLS):
                    sim["delta"][c] = [v if al[i] is not None else None for i, v in enumerate(sim["delta"][c])]
                out["spot"] = {**sim, "ok": True, "simulated": True}
            else:
                out["spot"] = {"ok": False, "why": serr or "pas de bougie spot"}
        else:
            for name, ts in (("perp", perp), ("spot", spot)):
                if ts is None:
                    out[name] = {"ok": False, "why": "désactivé (réglage des jours de transactions à 0)" if name == "spot" else "transactions exactes désactivées"}
                    continue
                h = hist.get(name)
                ser = sizeflow.combined(times, step, [ts.flow, h.flow if h else None])      # V40.1 : la minute, puis l'historique a l'heure
                st = ts.status()
                ok = any(v is not None for v in ser["delta"][0])
                out[name] = {**ser, "ok": ok, "state": st.get("state"), "days": st.get("days"), "complete": st.get("complete"),
                             "error": st.get("error"), "why": None if ok else f"téléchargement des transactions en cours ({st.get('state')})",
                             "hist": h.status() if h else None}
        self._size_cache[(sym, tf)] = (key, out)
        return out

    def live_price(self, sym: str) -> dict:
        """Dernier prix (cache 0,5 s) : secours quand le flux WebSocket du navigateur ne passe pas."""
        if sym not in self.service.markets:
            raise KeyError(f"symbole inconnu : {sym}")
        now = time.time()
        with self.price_lock:
            hit = self.price_cache.get(sym)
            if hit and now - hit[0] < 0.5:
                return hit[1]
        try:
            lp = self.feed.last_price(sym, 5.0) if self.feed else None
            if lp:
                res = {"symbol": sym, "price": lp[0], "t": lp[1], "via": "ws"}
            else:
                p, t = self.source.last_price(sym)
                res = {"symbol": sym, "price": p, "t": t, "via": "rest"}
        except Exception as e:
            res = {"symbol": sym, "error": f"{type(e).__name__}: {e}"}
        with self.price_lock:
            self.price_cache[sym] = (now, res)
        return res

    def reload(self, cfg):
        """Applique de nouveaux reglages sans redemarrer le programme. Les donnees ne sont rechargees que si la
        source ou les paires changent (sinon seules les alertes / Telegram sont remplacees)."""
        with self.reload_lock:
            old = self.cfg
            if (cfg.source, tuple(cfg.symbols), cfg.anchor_date, cfg.history_years) != (old.source, tuple(old.symbols), old.anchor_date, old.history_years):
                self._install(cfg)
                self.wake.set()
            else:
                self.notifier = TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base) \
                    if cfg.telegram_on else ConsoleNotifier()
                self.alerts = AlertEngine(cfg, self.notifier)
                self._new_desk(cfg)
                self.cfg = cfg
                self.service.cfg = cfg                       # les reglages d'idees (sens, levier) s'appliquent tout de suite
                for m in self.service.markets.values():
                    m.cfg = cfg
                for k, ts in self.trades.items():                # V40.1 : jours d'historique du flux par taille, sans redemarrer
                    if ":hist:" in k:
                        ts.days = getattr(cfg, "sizeflow_history_days", ts.days)
                        if self.running:
                            ts.start()
                self._bot_restart()

    def _new_desk(self, cfg) -> None:
        """Bureau des idées refait avec les nouveaux réglages. V72 : une idée en train de partir finit d'abord (20 s au plus) ; sinon le nouveau bureau, relu
        trop tôt sur le disque, ne la connaîtrait pas et l'enverrait une deuxième fois."""
        got = self.ideas_lock.acquire(timeout=20)
        try:
            self.desk = TradeDesk(cfg, self.notifier, log=self.alerts._log, candles=self.service.since, compose=self.ideas.compose)
        finally:
            if got:
                self.ideas_lock.release()

    def alert_cycle(self, service):
        if service is not self.service:          # ancien service (apres un changement de reglages)
            return
        ready = [s for s, m in service.markets.items() if m.ready]
        if not ready:
            return
        self.trade_cycle(service, ready)                         # V72 : les idées d'abord, le reste ne doit pas les retarder
        self.watch_data()
        # V72 : l'état complet de chaque paire ne sert ici qu'aux alertes de zones, de poches et d'annonces. Avant, il était recalculé à chaque passage même
        # quand elles sont coupées (le réglage par défaut) : peu de chose ensuite, mais de 5 à 15 secondes de plus à l'ouverture.
        if any(self.alerts.extras_on(k) for k in ("alert_zones", "alert_sweep", "alert_macro")):
            states, macro = {s: service.get_state(s, self.cfg.alert_tf) for s in ready}, None
            if self.cfg.alert_macro:
                try:
                    macro = service.analysis(ready[0])["macro"]
                except Exception:
                    macro = None
            self.alerts.run_cycle(states, macro)
        self.reading_cycle(service, ready)
        self.keep_ready(service, ready)

    def keep_ready(self, service, symbols) -> None:
        """V72 : toutes les paires restent prêtes à s'afficher tant qu'une page est ouverte, celle que l'on regarde en dernier (elle l'est déjà presque)."""
        done = self.__dict__.setdefault("_warm_at", {})
        for s in sorted(symbols, key=lambda x: x == getattr(self, "page_sym", None)):
            now = time.monotonic()
            if now - getattr(self, "page_at", -1e9) > SCREEN_S or now - done.get((id(service), s), -1e9) < READY_S:
                continue
            try:
                service.warm(s)
                service.errors.pop("préparation", None)
            except Exception as e:                                   # le même calcul dira son erreur à la page si elle demande cette paire
                service.errors["préparation"] = f"{s} : {type(e).__name__}: {e}"
            done[(id(service), s)] = time.monotonic()

    def reading_cycle(self, service, symbols):
        """Une lecture par jour et par paire (historique des analyses), puis le prix 24 h / 3 j / 7 j apres les lectures passees."""
        try:
            now = self.source.now_ms()
            for s in symbols:
                if self.readings.due(s, now):
                    self.readings.record(s, now, readings_mod.snapshot(service.lecture(s)))
            self.readings.evaluate(lambda sym, t: service.markets[sym]._price_at(t) if sym in service.markets else None, now)
            service.errors.pop("lectures", None)
        except Exception as e:
            service.errors["lectures"] = f"{type(e).__name__}: {e}"

    def trade_cycle(self, service, symbols):
        """Idées de trade : suit celles qui sont ouvertes, puis envoie les nouvelles, y compris celles nées terminal éteint (alerts/ideas.py)."""
        if not self.ideas_lock.acquire(blocking=False):          # l'autre fil s'en occupe déjà
            return
        try:
            self.ideas.cycle(service, symbols)
            service.errors.pop("idees", None)
        except Exception as e:
            service.errors["idees"] = f"{type(e).__name__}: {e}"
        finally:
            self.ideas_lock.release()

    def ideas_loop(self, every: float = 2.0):
        """V72 : les idées ont leur propre fil : elles n'attendent pas la boucle principale, occupée à relire les paires. Dès que le radar et les prix sont lus,
        celle qui est née terminal éteint part ; ensuite, chaque nouvelle idée part dans les secondes qui suivent son jugement."""
        while not self.stop.wait(every):
            s = self.service
            if s.last_update and self.ideas.due():               # last_update : chaque paire a été lue au moins une fois
                self.trade_cycle(s, [k for k, m in s.markets.items() if m.ready])

    def refresh_loop(self):
        while not self.stop.is_set():
            t0 = time.time()
            self.service.refresh_all()
            self.macro_week_tick()
            self.macro_month_tick()
            self.wake.clear()
            self.wake.wait(max(1.0, self.cfg.refresh_seconds - (time.time() - t0)))

    # --- bilan macro de la semaine (V18) ---
    def macro_week_tick(self, force: bool = False) -> None:
        """Toutes les 30 minutes : le bilan de la semaine en cours est recalcule et archive (une version par semaine, meme sans ouvrir la page).
        Si l'option est cochee, il part sur Telegram le samedi a partir de 8 h UTC (les chiffres americains de la semaine sont sortis).
        V72 : terminal éteint tout le week-end, il part à la réouverture, tant que le bilan suivant n'est pas dû."""
        from engine import macroweek
        now = time.time()
        ext = self.service.ext
        fred_t = (ext.updated.get("fred"), ext.updated.get("calendar")) if ext else None
        if not force and now - getattr(self, "_mw_tick", 0) < 1800 and fred_t == getattr(self, "_mw_src", None):
            return
        self._mw_tick, self._mw_src = now, fred_t
        try:
            rep = self.service.macro_week()
        except Exception as e:
            self.service.errors["bilan macro"] = f"{type(e).__name__}: {str(e)[:120]}"
            return
        self.service.errors.pop("bilan macro", None)
        if not (self.cfg.macro_week_telegram and self.cfg.telegram_on):
            return
        if self.service.source.now_ms() < rep["start"] + 5 * 86_400_000 + 8 * 3_600_000:
            try:
                rep = self.service.macro_week(macroweek.week_key(rep["start"] - macroweek.WEEK))
            except (KeyError, ValueError):
                return
        if not self.service.macro_was_sent("week", rep) and self._macro_ready(rep, "_mw_tick"):
            self.send_macro("week", rep["week"])

    # --- bilans macro en image (V69) ---
    def _macro_ready(self, rep: dict, tick: str) -> bool:
        """Un bilan qui part tout seul attend la mesure du bitcoin (ordinateur allume un samedi matin : l'historique met un moment a se charger) :
        nouvel essai chaque minute, pendant 30 minutes au plus ; ensuite il part sans elle."""
        from alerts import macrocard
        now = time.time()
        if macrocard.measured(rep):
            return True
        self._macro_wait = getattr(self, "_macro_wait", None) or now
        if now - self._macro_wait >= 1800:
            return True
        setattr(self, tick, now - 1740)
        return False

    def macro_card(self, kind: str = "week", key: str | None = None) -> tuple:
        """(image PNG, legende) du bilan de la semaine ou du mois, tels qu'ils partent sur Telegram. Image None si le dessin echoue : la legende
        part quand meme. Un mois qui vient de se terminer reprend les dates a venir du mois en cours."""
        from alerts import macrocard
        s, now = self.service, self.service.source.now_ms()
        try:
            month = s.macro_month(key if kind == "month" else None)
        except Exception:
            if kind == "month":
                raise
            month = None
        rep = month if kind == "month" else s.macro_week(key)
        if not (rep.get("verdict") or {}).get("parts"):
            raise ValueError("les chiffres économiques ne sont pas encore arrivés")
        fresh = rep.get("current") or now - rep["end"] < 8 * 86_400_000
        nexts = s.macro_month().get("upcoming") if kind == "month" and fresh and not rep.get("current") else None
        at = now if fresh else rep.get("built") or rep["end"]
        text = macrocard.caption(rep, kind, month, at, nexts)
        try:
            png = macrocard.image(rep, kind, month, at, nexts)
            s.errors.pop("image du bilan", None)
        except Exception as e:
            png = None
            s.errors["image du bilan"] = f"{type(e).__name__}: {str(e)[:120]}"
        return png, text

    def send_macro(self, kind: str, key: str) -> bool:
        """Le bilan sur Telegram : l'image et sa legende, ou la legende seule si l'image ne passe pas. « Envoye » n'est note que si Telegram a
        accepte : sinon nouvel essai au passage suivant (avant la V69, un bilan refuse etait note comme envoye et perdu)."""
        from alerts.notifier import explain
        name = "bilan du mois sur Telegram" if kind == "month" else "bilan de la semaine sur Telegram"
        try:
            png, text = self.macro_card(kind, key)
            ok, detail = self.notifier.send_photo(png, text) if png else (False, "image non dessinée")
            if not ok:
                ok, detail = self.notifier.send(text)
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {str(e)[:120]}"
        if ok:
            (self.service.macro_month_mark_sent if kind == "month" else self.service.macro_week_mark_sent)(key, time.time())
            self.service.errors.pop(name, None)
        else:
            self.service.errors[name] = explain(detail)
        return ok

    # --- analyse macro du mois (V25) ---
    def macro_month_tick(self, force: bool = False) -> None:
        """Toutes les 30 minutes : l'analyse du mois en cours est recalculee et archivee. Si l'option est cochee, l'analyse du mois ecoule
        part sur Telegram le 1er du mois a partir de 8 h UTC (une seule fois)."""
        from engine import macromonth
        now = time.time()
        ext = self.service.ext
        src = tuple((ext.updated or {}).get(k) for k in ("fred", "fed", "imf")) if ext else None
        if not force and now - getattr(self, "_mm_tick", 0) < 1800 and src == getattr(self, "_mm_src", None):
            return
        self._mm_tick, self._mm_src = now, src
        try:
            self.service.macro_month()
        except Exception as e:
            self.service.errors["analyse du mois"] = f"{type(e).__name__}: {str(e)[:120]}"
            return
        self.service.errors.pop("analyse du mois", None)
        cur = macromonth.month_start(self.service.source.now_ms())
        if not (self.cfg.macro_month_telegram and self.cfg.telegram_on) or self.service.source.now_ms() < cur + 8 * 3_600_000:
            return
        key = macromonth.month_key(cur - 86_400_000)
        try:
            rep = self.service.macro_month(key)
        except (KeyError, ValueError):
            return
        if not self.service.macro_was_sent("month", rep) and self._macro_ready(rep, "_mm_tick"):
            self.send_macro("month", key)

    # --- mise a jour automatique (updater.py) ---
    def start_updates(self):
        """Verification periodique des nouvelles versions (premiere verification 90 s apres le demarrage)."""
        self.updates_on = True
        t = threading.Timer(45.0, self._mark_healthy)
        t.daemon = True
        t.start()
        threading.Thread(target=self.update_loop, daemon=True).start()

    def _mark_healthy(self):
        try:
            self.make_updater(self.cfg).mark_healthy()
        except OSError:
            pass

    def update_loop(self):
        if self.stop.wait(90):
            return
        while not self.stop.is_set() and not self.restart_requested:
            self.update_check()
            self.stop.wait(self.cfg.update_minutes * 60)

    def update_status(self) -> dict:
        c = self.cfg
        u = self.make_updater(c)
        st = u.state()
        just = None
        if st.get("installedAt") and st.get("previous") and st["installedAt"] >= self.started - 900:
            just = {"sha": st.get("sha"), "message": st.get("message"), "at": st.get("installedAt")}
        lan = u.dir / "lanceurs"
        return {"configured": bool(c.update_token), "auto": c.update_auto, "repo": c.update_repo, "branch": c.update_branch, "minutes": c.update_minutes,
                "tokenHint": ("..." + c.update_token[-4:]) if c.update_token else "", "installed": u.installed(), "git": u.is_git(), "supervised": self.updates_on,
                "boot": self.boot, "justUpdated": just, "rolledBack": st.get("rolledBack"), "launchers": sorted(p.name for p in lan.iterdir()) if lan.is_dir() else [],
                **{k: self.upd.get(k) for k in ("state", "latest", "newer", "note", "lastCheck", "error", "result")}}

    def update_check(self, install: bool | None = None) -> dict:
        """Verifie la derniere version ; l'installe si `install` (ou, par defaut, si la mise a jour automatique est active), puis relance le terminal."""
        if not self.upd_lock.acquire(blocking=False):
            return {**self.update_status(), "busy": True}
        try:
            u = self.make_updater(self.cfg)
            self.upd.update(state="vérification…", error=None)
            try:
                r = u.check()
                unknown = not r["installed"].get("sha")
                self.upd.update(latest=r["latest"], newer=r["newer"], note=r["note"], lastCheck=time.time(),
                                state=("version installée inconnue : à comparer" if unknown else "mise à jour disponible") if r["newer"] else
                                "dernière version mise de côté" if r["why"] == "crashed" else "à jour")
                if (r["newer"] and (self.cfg.update_auto if install is None else install)) or (r["why"] == "crashed" and install):   # V68 : un clic peut reessayer
                    self.upd["state"] = "installation…"
                    res = u.apply(r["latest"])
                    self.upd.update(result=res, newer=False, note="", state="installée : redémarrage…" if res["restart"] else "à jour")
                    if res["restart"]:
                        self.request_restart()
            except UpdateError as e:
                self.upd.update(state="erreur", error=str(e), lastCheck=time.time())
            except Exception as e:
                self.upd.update(state="erreur", error=f"{type(e).__name__}: {str(e)[:200]}", lastCheck=time.time())
        finally:
            self.upd_lock.release()
        return self.update_status()

    # --- fichiers remplaces pendant que le terminal tourne (V17.1) ---
    def start_code_watch(self, every: float = 15.0):
        """Surveille les fichiers Python : si une nouvelle version est copiee dans le dossier (ZIP extrait par-dessus, git pull...), le terminal
        redemarre tout seul quand il est lance par run.py ; sinon la page affiche un bandeau « relance le terminal »."""
        self.code_sig = code_signature()
        threading.Thread(target=self._code_watch, args=(every,), daemon=True).start()

    def code_check(self, prev: str | None) -> str | None:
        """Un passage de la surveillance. Renvoie l'empreinte vue. Il faut la meme empreinte nouvelle deux fois de suite (copie terminee)."""
        try:
            sig = code_signature()
        except OSError:
            return prev
        if sig == self.code_sig or sig != prev or self.upd_lock.locked():   # inchange, copie en cours, ou installation par updater.py
            return sig
        if not self.code_stale:
            self.code_stale = True
            print("\n== Une nouvelle version du terminal a été copiée dans le dossier"
                  + (" : redémarrage automatique ==\n" if self.updates_on else " : ferme cette fenêtre et relance le terminal pour l'utiliser ==\n"), flush=True)
        if self.updates_on:
            self.request_restart()
        return sig

    def _code_watch(self, every: float):
        prev = self.code_sig
        while not self.stop.wait(every) and not self.restart_requested:
            prev = self.code_check(prev)

    def request_restart(self, delay: float = 2.0) -> bool:
        """Arrete proprement le serveur pour que run.py le relance avec la nouvelle version. Sans run.py (lancement manuel), la version s'applique au prochain demarrage."""
        if self.restart_requested:
            return True
        if not self.updates_on:
            self.upd["state"] = "installée : relance le terminal pour l'utiliser"
            return False
        self.restart_requested = True

        def go():
            time.sleep(delay)                          # laisse partir la reponse en cours
            if self.httpd:
                self.httpd.shutdown()
        threading.Thread(target=go, daemon=True).start()
        return True

    # --- historique des idees (V24) ---
    def history(self):
        """Journal complet avec recit de chaque idee, statistiques par categorie et ce que le backtest attendait pour chaque paire."""
        syms = sorted({t["symbol"] for t in self.desk.trades} | set(self.cfg.symbols))
        expect = {}
        for s in syms:
            try:
                expect[s] = reports_mod.swing_expect(self.service.report_dirs, s)
            except Exception:
                expect[s] = None
        prices = {s: self.service.last_price(s) for s in syms}
        return self.desk.history(self.source.now_ms(), lev=self.cfg.signal_leverage, expect=expect, prices=prices)

    def trade_detail(self, tid: str):
        """Fiche d'une idee : bougies autour de l'idee (5 min tant qu'elles sont gardees, sinon 1 h), niveaux, moments cles, recit,
        et ce que le prix a fait dans les 48 heures apres la fin."""
        from alerts import journal
        tr = next((t for t in self.desk.trades if t["id"] == tid), None)
        if tr is None:
            raise KeyError(f"idée introuvable : {tid}")
        now = self.source.now_ms()
        a, b, end = journal.window(tr, now)
        finest, rows = self.service.trade_candles(tr["symbol"], a, max(b, min(now, end + journal.AFTER_H * 3_600_000)))
        p = journal.path(tr, rows, finest, now)
        pnow = self.service.last_price(tr["symbol"]) if tr["status"] in ("active", "tp1") else None
        return {"id": tid, "symbol": tr["symbol"], **p, "story": journal.story(tr, lev=tr.get("lev") or self.cfg.signal_leverage, price_now=pnow),
                "source": "5 minutes" if finest == 300_000 else "1 heure (bougies 5 minutes plus conservées pour cette période)"}

    # --- reglages ---
    def settings(self):
        c = self.cfg
        tok = c.telegram_token
        return {"source": c.source, "symbols": list(c.symbols),
                "telegram": {"configured": c.telegram_on, "tokenHint": ("..." + tok[-4:]) if tok else "",
                             "chatId": c.telegram_chat_id, "envFile": str(self.env_path), **self.telegram_state()},
                "alertMinScore": c.alert_min_score, "alertTf": c.alert_tf, "alertCooldownHours": c.alert_cooldown_hours,
                "alertMode": c.alert_mode, "alertSweep": c.alert_sweep, "alertMacro": c.alert_macro, "alertZones": c.alert_zones, "historyYears": c.history_years,
                "footprintDays": c.footprint_days, "sizeHistDays": getattr(c, "sizeflow_history_days", 90), "trades": {s: t.status() for s, t in getattr(self, "trades", {}).items()},
                "signalOn": c.signal_on, "signalLeverage": c.signal_leverage, "signalDirection": c.signal_direction,
                "macroWeekTelegram": c.macro_week_telegram, "macroMonthTelegram": c.macro_month_telegram, "optionTelegram": c.option_telegram, "newsTelegram": c.news_telegram,
                "botOn": c.bot_on,
                "etf": {"on": getattr(c, "etf_on", True), "configured": bool(getattr(c, "etf_key", "")),
                        "keyHint": ("..." + c.etf_key[-4:]) if getattr(c, "etf_key", "") else ""},
                "update": {"auto": c.update_auto, "branch": c.update_branch, "repo": c.update_repo, "configured": bool(c.update_token),
                           "tokenHint": ("..." + c.update_token[-4:]) if c.update_token else ""}}

    def save_settings(self, body: dict):
        upd = {}
        if body.get("source") == "binance" or (body.get("source") == "simulated" and test_doubles()):   # V45 : plus de mode simule dans le produit
            upd["TERMINAL_SOURCE"] = body["source"]
        if isinstance(body.get("symbols"), list):
            syms = [s.strip().upper() for s in body["symbols"] if isinstance(s, str) and s.strip().isalnum()]
            if syms:
                upd["TERMINAL_SYMBOLS"] = ",".join(syms[:6])
        if body.get("telegramToken"):
            tok = clean_token(body["telegramToken"])                 # V25 : espaces, prefixe « bot » ou adresse de l'API retires
            if not token_ok(tok):
                raise ValueError("token Telegram invalide : il ressemble à 123456789:AAH… (des chiffres, deux-points, puis environ 35 caractères), tel que donné par @BotFather")
            upd["TELEGRAM_BOT_TOKEN"] = tok
        if "telegramChatId" in body:
            cid = clean_chat(body["telegramChatId"])
            if cid and not chat_ok(cid):
                raise ValueError("chat id invalide : un nombre (123456789, ou -100… pour un groupe ou un canal) ou @nom_du_canal")
            if chat_is_bot(cid, upd.get("TELEGRAM_BOT_TOKEN") or self.cfg.telegram_token):
                raise ValueError("ce chat id est le numéro de ton bot (le début du token), pas le tien : écris « bonjour » à ton bot dans Telegram, "
                                 "puis clique sur « Trouver mon chat id »")
            upd["TELEGRAM_CHAT_ID"] = cid
        if body.get("alertMinScore") is not None:
            upd["TERMINAL_ALERT_MIN_SCORE"] = str(max(2, min(6, int(body["alertMinScore"]))))
        if body.get("alertCooldownHours") is not None:
            upd["TERMINAL_ALERT_COOLDOWN_HOURS"] = str(max(0.5, min(48.0, float(body["alertCooldownHours"]))))
        if body.get("alertTf") in ALERT_TFS:
            upd["TERMINAL_ALERT_TF"] = body["alertTf"]
        if body.get("alertSweep") is not None:
            upd["TERMINAL_ALERT_SWEEP"] = "1" if body["alertSweep"] else "0"
        if body.get("historyYears") is not None:
            upd["TERMINAL_HISTORY_YEARS"] = str(max(0, min(10, int(body["historyYears"]))))
        if body.get("sizeHistDays") is not None:
            upd["TERMINAL_SIZEFLOW_HISTORY_DAYS"] = str(max(0, min(1500, int(body["sizeHistDays"]))))
        if body.get("footprintDays") is not None:
            upd["TERMINAL_FOOTPRINT_DAYS"] = str(max(0, min(400, int(body["footprintDays"]))))
        if body.get("alertMode") in ("ideas", "all"):
            upd["TERMINAL_ALERT_MODE"] = body["alertMode"]
        if body.get("alertZones") is not None:
            upd["TERMINAL_ALERT_ZONES"] = "1" if body["alertZones"] else "0"
        if body.get("alertMacro") is not None:
            upd["TERMINAL_ALERT_MACRO"] = "1" if body["alertMacro"] else "0"
        if body.get("signalOn") is not None:
            upd["TERMINAL_SIGNALS"] = "1" if body["signalOn"] else "0"
        if body.get("signalLeverage") is not None:
            upd["TERMINAL_SIGNAL_LEVERAGE"] = str(max(1, min(125, float(body["signalLeverage"]))))
        if body.get("signalDirection") in ("long", "short", "both"):
            upd["TERMINAL_SIGNAL_DIRECTION"] = body["signalDirection"]
        if body.get("macroWeekTelegram") is not None:
            upd["TERMINAL_MACRO_WEEK_TELEGRAM"] = "1" if body["macroWeekTelegram"] else "0"
        if body.get("newsTelegram") is not None:
            upd["TERMINAL_NEWS_TELEGRAM"] = "1" if body["newsTelegram"] else "0"
        if body.get("optionTelegram") is not None:
            upd["TERMINAL_OPTION_TELEGRAM"] = "1" if body["optionTelegram"] else "0"
        if body.get("macroMonthTelegram") is not None:
            upd["TERMINAL_MACRO_MONTH_TELEGRAM"] = "1" if body["macroMonthTelegram"] else "0"
        if body.get("etfKey"):                                       # V65 : clé SoSoValue (seconde source des flux des ETF)
            key = str(body["etfKey"]).strip()
            if not re.fullmatch(r"[A-Za-z0-9_\-]{8,300}", key):
                raise ValueError("clé SoSoValue invalide (une seule chaîne de lettres, chiffres, - et _)")
            upd["TERMINAL_SOSOVALUE_API_KEY"] = key
        if body.get("etfClearKey"):
            upd["TERMINAL_SOSOVALUE_API_KEY"] = ""
        if body.get("botOn") is not None:
            upd["TERMINAL_CHAT_TELEGRAM"] = "1" if body["botOn"] else "0"
        if body.get("updateToken"):
            tok = str(body["updateToken"]).strip()
            if len(tok) > 255 or not re.fullmatch(r"[A-Za-z0-9_]+", tok):
                raise ValueError("jeton GitHub invalide (une seule chaîne de lettres, chiffres et _ : github_pat_… ou ghp_…)")
            upd["TERMINAL_GITHUB_TOKEN"] = tok
        if body.get("updateClearToken"):
            upd["TERMINAL_GITHUB_TOKEN"] = ""
        if body.get("updateAuto") is not None:
            upd["TERMINAL_UPDATE_AUTO"] = "1" if body["updateAuto"] else "0"
        if body.get("updateBranch") is not None:
            br = str(body["updateBranch"]).strip() or "auto"
            if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", br) or ".." in br:
                raise ValueError("nom de branche invalide")
            upd["TERMINAL_UPDATE_BRANCH"] = br
        write_env(self.env_path, upd)
        try:                                                         # V36 : les réglages sans secret partent vers tes autres ordinateurs
            with self.prefs_lock:
                self.prefs.push_env()
        except Exception:
            pass
        cfg = load_config(self.env_path)
        cfg.port, cfg.host, cfg.data_dir = self.cfg.port, self.cfg.host, self.cfg.data_dir
        self.reload(cfg)
        return self.settings()


class SlowRequests:
    """V49 : requêtes en cours. Une requête qui dure plus de `limit` secondes est signalée UNE fois dans la fenêtre du terminal, avec son
    adresse : si la page reste sur « chargement… », la fenêtre noire dit ce qui bloque (au lieu de rien)."""
    WAITS = {"/api/news/wait": 60.0, "/api/compte/wait": 60.0}                              # V75 : elle attend exprès (25 secondes) que l'actualité change ; signalée seulement au bout d'une minute

    def __init__(self, limit: float = 15.0, now=time.monotonic, out=print):
        self.limit, self.now, self.out = limit, now, out
        self.lock = threading.Lock()
        self.live: dict = {}
        self.n = 0
        self.thread = None

    def track(self, what: str):
        hub = self

        class _Ctx:
            def __enter__(self):
                with hub.lock:
                    hub.n += 1
                    self.k = hub.n
                    hub.live[self.k] = [what[:120], hub.now(), False, max(hub.limit, hub.WAITS.get(what.split(" ")[-1].split("?")[0], 0))]
                return self

            def __exit__(self, *exc):
                with hub.lock:
                    e = hub.live.pop(self.k, None)
                if e and e[2]:
                    hub.out(f"   (terminée après {hub.now() - e[1]:.0f} s : {e[0]})", flush=True)
                return False
        return _Ctx()

    def check(self) -> list:
        """Signale les requêtes devenues lentes (une seule fois chacune). Renvoie les adresses signalées."""
        t, said = self.now(), []
        with self.lock:
            for e in self.live.values():
                if not e[2] and t - e[1] >= e[3]:
                    e[2] = True
                    said.append((e[0], e[3]))
        for w, s in said:
            self.out(f"\n== Requête lente : {w} attend depuis plus de {s:.0f} s ==", flush=True)
        return [w for w, _ in said]

    def start(self, every: float = 5.0) -> None:
        if self.thread is None:
            def loop():
                while True:
                    time.sleep(every)
                    try:
                        self.check()
                    except Exception:
                        pass
            self.thread = threading.Thread(target=loop, name="requetes-lentes", daemon=True)
            self.thread.start()


SLOW = SlowRequests()


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "LiqTerminal/2.0"

        def log_message(self, *a):           # silence
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Terminal-Boot", app.boot)
            if app.code_stale:
                self.send_header("X-Terminal-Stale", "1")
            if len(body) > 4000 and "gzip" in self.headers.get("Accept-Encoding", ""):
                body = gzip.compress(body, 3)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _png(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def do_GET(self):
            with SLOW.track("GET " + self.path):
                return self._quiet(self._do_get)

        def _quiet(self, answer):
            """V72 : page fermée ou rechargée pendant la réponse : plus personne n'écoute. Avant, une longue trace d'erreur s'affichait dans la fenêtre du terminal."""
            try:
                if self.command == "GET" and self.path.split("?")[0] in SLOW.WAITS:
                    return answer()                                  # V75 : cette demande dort jusqu'à 25 secondes, en permanence : les calculs de fond n'ont pas à s'écarter pour elle
                with calme.page:                                     # V72 : pendant une réponse, les gros calculs de fond s'écartent
                    return answer()
            except ConnectionError:
                self.close_connection = True

        def _gone(self) -> bool:
            """V72 : la page a abandonné cette demande (paire ou unité de temps changée entre-temps) : le navigateur a fermé la connexion."""
            try:
                return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
            except OSError:
                return True
            except ValueError:                                       # trop de connexions pour select : on ne sait pas, on répond
                return False

        def _do_get(self):
            if not self._host_ok():
                return self._json({"error": "hote refuse"}, 403)
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path == "/api/state":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    tf = (q.get("tf") or ["1h"])[0]
                    return self._json(app.state_page(sym, tf, (q.get("gexScope") or ["all"])[0], (q.get("gexSrc") or ["all"])[0],
                                                     (q.get("v") or [""])[0], self._gone))
                if u.path == "/api/config":
                    c = app.cfg
                    return self._json({"symbols": list(c.symbols), "tfs": list(TFS), "alertTfs": list(ALERT_TFS), "source": c.source,
                                       "heatmapSymbols": sorted(app.heat), "liqmapSymbols": sorted(app.liqmaps), "heatmapDays": c.heatmap_days,
                                       "telegram": c.telegram_on, "telegramState": app.telegram_state(), "alertTf": c.alert_tf, "alertMinScore": c.alert_min_score,
                                       "alertMaxDistAtr": c.alert_max_dist_atr, "refresh": c.refresh_seconds,
                                       "anchor": c.anchor_date, "statsK": c.stats_k, "statsHorizon": c.stats_horizon,
                                       "historyYears": c.history_years,
                                       "csrf": app.token, "wsBase": c.binance_ws if c.source == "binance" else "",
                                       "cbWs": c.coinbase_ws if c.source == "binance" else "",
                                       "version": VERSION, "api": API_LEVEL, "supervised": app.updates_on, "stale": app.code_stale})
                if u.path == "/api/vp":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.service.get_vp(sym, (q.get("tf") or ["1h"])[0], self._gone))
                if u.path == "/api/vprange":                          # V72 : profil exact d'une période (secondes) : partie visible, outils de dessin
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    a, b = (int(float((q.get(k) or ["0"])[0] or 0)) * 1000 for k in ("from", "to"))
                    return self._json(app.service.get_range(sym, a, b))
                if u.path == "/api/profiles":                         # V50 : profils longs (trimestre, année, mois et année précédents, tout)
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    kinds = [k for k in (q.get("kinds") or [""])[0].split(",") if k][:8]
                    return self._json(_slim(app.service.get_profiles(sym, kinds, (q.get("mode") or ["rel"])[0], (q.get("log") or [""])[0] == "1")))
                if u.path == "/api/bars":                             # V70 : bougies plus anciennes que « before » (secondes), quand on remonte le graphique
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    before = int(float((q.get("before") or ["0"])[0] or 0)) * 1000 or app.source.now_ms()
                    return self._json(app.service.get_bars(sym, (q.get("tf") or ["1h"])[0], before, int(float((q.get("n") or ["1500"])[0] or 1500))))
                if u.path == "/api/spotprofiles":                     # V67 : profils du comptant et niveaux clés comparés aux perpétuels
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    kinds = [k for k in (q.get("kinds") or [""])[0].split(",") if k][:8]
                    return self._json(app.spot_profiles_page(sym, kinds))
                if u.path == "/api/vps":
                    return self._json({**app.service.vp_state, "auto": {tf: list(v) for tf, v in __import__("engine.vpx", fromlist=["x"]).AUTO_BY_TF.items()}})
                if u.path == "/api/macroweek":
                    return self._json(app.service.macro_week((q.get("week") or [None])[0] or None))
                if u.path == "/api/macroweeks":
                    return self._json(app.service.macro_weeks())
                if u.path == "/api/macromonth":
                    return self._json(app.service.macro_month((q.get("month") or [None])[0] or None))
                if u.path == "/api/macromonths":
                    return self._json(app.service.macro_months())
                if u.path == "/api/ideacard.png":                    # V72 : l'image envoyée pour une idée
                    png = app.desk.png((q.get("id") or [""])[0])
                    return self._png(png) if png else self._json({"error": "image introuvable (seules les plus récentes sont gardées)"}, 404)
                if u.path == "/api/macrocard.png":                   # V69 : l'image du bilan macro, la même que sur Telegram
                    png, _ = app.macro_card("month" if (q.get("kind") or [""])[0] == "month" else "week", (q.get("key") or [None])[0] or None)
                    return self._png(png) if png else self._json({"error": "le dessin a échoué : " + app.service.errors.get("image du bilan", "")}, 500)
                if u.path == "/api/tpo":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    gi = lambda k: int(float((q.get(k) or ["0"])[0] or 0)) or None
                    return self._json(app.service.get_tpo(sym, (q.get("kind") or ["D"])[0], gi("n"), gi("rows")))
                if u.path == "/api/mtf":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.service.get_mtf(sym, (q.get("tf") or ["1h"])[0]))
                if u.path == "/api/series":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.series_page(sym, (q.get("tf") or ["1h"])[0], (q.get("v") or [""])[0], (q.get("bands") or [""])[0], (q.get("only") or [None])[0], self._gone))
                if u.path == "/api/overview":
                    o = app.service.overview()
                    o["alerts"] = [{"t": a["t"], "text": a["text"].split("\n")[0], "sent": a.get("sent")} for a in app.alerts.log[-6:][::-1]]
                    o["feed"] = app.feed.status() if app.feed else None
                    o["flow"] = app.flow.status() if app.flow else None
                    o["trades"] = {s: t.status() for s, t in app.trades.items()}
                    o["errors"] = app.service.errors
                    d = app.desk.public(app.source.now_ms())
                    o["pace"], o["tradeStats"], o["openTrades"] = d["pace"], d["stats"], [t for t in d["trades"] if t["status"] in ("pending", "active", "tp1")]
                    o["bias"] = d["bias"]
                    for card in o.get("symbols") or []:                         # V25.3 : l'idee du moment est-elle partie ? sinon pourquoi
                        if card.get("idea") and card["idea"].get("side"):
                            card["idea"] = {**card["idea"], "send": app.desk.state_of(card["idea"]["key"])}
                    return self._json(o)
                if u.path == "/api/signals":
                    syms = [(q.get("symbol") or [""])[0].upper()] if (q.get("symbol") or [""])[0] else list(app.service.markets)
                    for sy in syms:
                        if sy not in app.service.markets:
                            raise KeyError(f"symbole inconnu : {sy}")
                    return self._json({"symbols": {sy: app.signals_with_state(sy) for sy in syms}, "desk": app.desk.public(app.source.now_ms()),
                                       "radar": app.ideas.radar_view(), "on": app.cfg.signal_on, "direction": app.cfg.signal_direction})
                if u.path == "/api/backtest":
                    lab = (q.get("label") or [""])[0]
                    if not lab:
                        return self._json({"reports": reports_mod.summaries(app.service.report_dirs)})
                    kind = (q.get("kind") or ["backtest"])[0]
                    if kind not in reports_mod.KINDS:
                        raise ValueError("type de rapport inconnu")
                    rep = (reports_mod.brief if q.get("brief") else reports_mod.load)(app.service.report_dirs, lab, kind)      # V69 : brief=1, la conclusion seule
                    if rep is None:
                        raise KeyError(f"rapport introuvable : {lab}")
                    return self._json(rep)
                if u.path == "/api/lecture":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    lec = app.service.lecture(sym)
                    idea = lec.get("idea")
                    return self._json({**lec, "deskBias": app.desk.bias(app.source.now_ms()),
                                       "ideaSend": app.desk.state_of(idea["key"]) if idea and idea.get("side") else None})
                if u.path == "/api/strategy":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.service.strategy(sym))
                if u.path == "/api/analysis":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.service.analysis(sym))
                if u.path == "/api/heatmap":                         # V28 : heatmap du carnet (temps x prix)
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    hr = app.heat.get(sym)
                    if hr is None:
                        return self._json({"ready": False, "symbol": sym, "off": True,
                                           "why": "heatmap désactivée pour cette paire (réglage TERMINAL_HEATMAP)" if sym in app.cfg.symbols else "paire inconnue"})
                    f1 = lambda k, d: float((q.get(k) or [d])[0])
                    ex = [e for e in (q.get("ex") or [",".join(heat_mod.EXCHANGES)])[0].split(",") if e in heat_mod.EXCHANGES]
                    out = hr.book.query(int(f1("t0", 0)), int(f1("t1", 0)), f1("lo", 0), f1("hi", 0), int(f1("cols", 300)), int(f1("rows", 250)), ex)
                    out.update(symbol=sym, since=hr.book.since(), step=hr.book.step, status=hr.status(), exchanges=ex, long=hr.long_status())
                    return self._json(out)
                if u.path == "/api/indicators":                      # V30 : interet ouvert en bougies, delta et CVD sous le graphique
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.indicators(sym, (q.get("tf") or ["1h"])[0], (q.get("fund") or ["0"])[0] == "1",
                                                     (q.get("spot") or ["0"])[0] == "1", (q.get("liq") or ["0"])[0] == "1", (q.get("opt") or ["0"])[0] == "1"))
                if u.path == "/api/cexflow":                         # V44 : liquidations BTC et gros ordres des bourses (onglet GEX)
                    return self._json(app.cex_page())
                if u.path == "/api/quant":                           # V45 : moteur exact (onglet Quant)
                    try:
                        wmin = float((q.get("whale") or ["0"])[0] or 0) or None       # V51 : seuil des baleines choisi dans la page
                    except ValueError:
                        wmin = None
                    return self._json(app.quant_page((q.get("symbol") or [app.cfg.symbols[0]])[0].upper(), wmin))
                if u.path == "/api/piege":                           # V72 : « Qui est piégé ? » (page Quant)
                    return self._json(_slim(app.trap_page((q.get("symbol") or [app.cfg.symbols[0]])[0].upper())))
                if u.path == "/api/news":                            # V74 : actualité (page Macro)
                    return self._json(_slim(app.news_page((q.get("coin") or [""])[0], int((q.get("top") or ["0"])[0] or 0))))
                if u.path == "/api/news/wait":                       # V75 : prévenue à la seconde
                    return self._json(app.news_wait(int((q.get("since") or ["0"])[0] or 0)))
                if u.path == "/api/compte":                          # V76 : page « Mes trades »
                    return self._json(_slim(app.wallet_page((q.get("p") or [""])[0], (q.get("coin") or [""])[0])))
                if u.path == "/api/compte/wait":
                    return self._json({"rev": app.wallet.wait(int((q.get("since") or ["0"])[0] or 0), 25.0) if app.wallet else 0})
                if u.path == "/api/compte/trade":
                    try:
                        return self._json(app.wallet_trade((q.get("id") or [""])[0]))
                    except KeyError as e:
                        return self._json({"error": str(e.args[0])}, 404)
                if u.path == "/api/hyper/zones":                     # V74 : ces zones marchent-elles ? (demandé par le bouton seulement)
                    return self._json(app.zones_page((q.get("symbol") or [app.cfg.symbols[0]])[0].upper()))
                if u.path == "/api/hyper":                           # V73 : vraies positions sur Hyperliquid (page Quant)
                    return self._json(_slim(app.hyper_page((q.get("symbol") or [app.cfg.symbols[0]])[0].upper(), (q.get("w") or [""])[0])))
                if u.path == "/api/etf":                             # V65 : flux des ETF (onglet Quant)
                    return self._json(app.etf_page())
                if u.path == "/api/options":                         # V71 : page Options (flux d'options du Bitcoin)
                    g = lambda k, d=None: (q.get(k) or [d])[0]
                    return self._json(_slim(app.options_page(g("part", "flux"), int(g("h", "24")), float(g("price", "0")), int(float(g("t", "0"))))))
                if u.path == "/api/gex":                             # V40 : onglet GEX (options BTC)
                    return self._json(app.service.gex_page((q.get("scope") or ["all"])[0], (q.get("src") or ["all"])[0]))
                if u.path == "/api/sizeflow":                        # V39 : delta par taille d'ordre, perpétuel et spot
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    return self._json(app.size_flow(sym, (q.get("tf") or ["1h"])[0]))
                if u.path == "/api/liqmap":                          # V29 : carte des liquidations sur plusieurs mois (estimée)
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    kp = app.liqmaps.get(sym)
                    if kp is None:
                        return self._json({"ready": False, "symbol": sym, "off": True,
                                           "why": "carte coupée (TERMINAL_LIQMAP_DAYS=0)" if sym in app.cfg.symbols else "paire inconnue"})
                    f1 = lambda k, d: float((q.get(k) or [d])[0])
                    mp = kp.map
                    out = mp.query(int(f1("t0", 0)), int(f1("t1", 0)), f1("lo", 0), f1("hi", 0), int(f1("cols", 300)), int(f1("rows", 250)),
                                   app.service.last_price(sym)) if mp else {"ready": False, "why": "carte en préparation"}
                    out.update(symbol=sym, status=kp.status(), unit=sym.upper().replace("USDT", ""), real=MAP_REAL)      # V72 : montants ramenés à la réalité
                    return self._json(out)
                if u.path == "/api/heat":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    hrs = float((q.get("hours") or ["0"])[0]) or None
                    return self._json(app.service.get_heat(sym, hrs))
                if u.path == "/api/liqs":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    if sym not in app.service.markets:
                        raise KeyError(f"symbole inconnu : {sym}")
                    f = app.feed
                    since = int(time.time() * 1000) - int(float((q.get("hours") or ["24"])[0]) * 3_600_000)
                    return self._json({"symbol": sym, "live": bool(f), "events": f.recent_liqs(sym, since) if f else [],
                                       "summary": f.liq_summary(sym) if f else None,
                                       "status": f.status() if f else None})
                if u.path == "/api/flow":
                    sym = (q.get("symbol") or [app.cfg.symbols[0]])[0].upper()
                    if sym not in app.service.markets:
                        raise KeyError(f"symbole inconnu : {sym}")
                    if not app.flow:
                        return self._json({"symbol": sym, "ready": False, "off": True, "rows": [], "big": [],
                                           "why": "flux d'ordres désactivé (TERMINAL_ORDERFLOW=0 ou flux temps réel coupé)"})
                    f1 = lambda k, d: float((q.get(k) or [d])[0] or d)
                    center = f1("center", 0.0) or None
                    wall = app.murs.get(sym)
                    hours = max(1, min(168, int(f1("hours", 1))))
                    got = app.traded(sym, hours, f1("step", 0.0))
                    out = app.flow.ladder(sym, f1("step", 0.0), int(f1("rows", 60)), center, wall.deep() if wall else None, got)
                    out["hours"] = hours if got else 1
                    if f1("per", 0):                                                           # V72 : gros ordres, une somme par bougie
                        out.update(app.big_orders(sym, int(f1("per", 0)), f1("min", 0.0), int(f1("since", 0))))
                    if wall and (q.get("walls") or ["0"])[0] == "1":                            # V72 : murs d'achat et de vente (relus toutes les 5 s)
                        out["walls"] = wall.read()
                    return self._json(out)
                if u.path == "/api/price":
                    return self._json(app.live_price((q.get("symbol") or [app.cfg.symbols[0]])[0].upper()))
                if u.path == "/api/prices":                          # V69 : pastilles de la barre du haut
                    return self._json(app.service.prices())
                if u.path == "/api/settings":
                    return self._json(app.settings())
                if u.path == "/api/prefs":                           # V36
                    return self._json(app.prefs_state())
                if u.path == "/api/prefs/export":
                    return self._json(app.prefs_export())
                if u.path == "/api/update":
                    return self._json(app.update_status())
                if u.path == "/api/history":
                    return self._json({**app.history(), "readings": app.readings.public(), "direction": app.cfg.signal_direction,
                                       "since": int(app.started * 1000), "source": app.cfg.source, "symbols": list(app.cfg.symbols)})
                if u.path == "/api/history/trade":
                    return self._json(app.trade_detail((q.get("id") or [""])[0]))
                if u.path == "/api/alerts":
                    return self._json({"telegram": app.cfg.telegram_on, "log": app.alerts.log[-20:][::-1],
                                       "errors": app.service.errors})
                if u.path == "/api/checkup":                         # V70 : contrôle permanent des données (menu d'état)
                    return self._json(app.checkup((q.get("symbol") or [app.cfg.symbols[0]])[0].upper()))
                if u.path == "/api/health":
                    return self._json({"ok": True, "uptime": time.time() - app.started, "version": VERSION, "api": API_LEVEL, "root": str(ROOT),
                                       "stale": app.code_stale,
                                       "ready": {s: m.ready for s, m in app.service.markets.items()},
                                       "errors": app.service.errors, "lastUpdate": app.service.last_update,
                                       "feed": app.feed.status() if app.feed else None,
                                       "history": {s: L.status() for s, L in app.longs.items()},
                                       "trades": {s: t.status() for s, t in app.trades.items()}})
            except KeyError as e:
                return self._json({"error": str(e)}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
            return self._static(u.path)

        def do_POST(self):
            with SLOW.track("POST " + self.path.split("?")[0]):
                return self._quiet(self._do_post)

        def _do_post(self):
            if not self._host_ok() or self.headers.get("X-Terminal-Token") != app.token:
                return self._json({"error": "requete refusee"}, 403)
            try:
                n = int(self.headers.get("Content-Length", "0") or 0)
                path = urlparse(self.path).path
                cap = 1_000_000 if path.startswith("/api/prefs") else 20000      # V36 : les réglages de la page peuvent dépasser 20 Ko
                body = json.loads(self.rfile.read(min(n, cap)).decode("utf-8") or "{}") if n else {}
                if path != "/api/prefs":                             # V46 : un reglage change peut changer l'etat : plus rien de garde en cache
                    app.forget_states()
                if path == "/api/settings":
                    return self._json(app.save_settings(body))
                if path == "/api/prefs":                             # V36 : réglages de la page, gardés et partagés entre ordinateurs
                    return self._json(app.prefs_put(body))
                if path == "/api/prefs/syncdir":
                    return self._json(app.prefs_sync_dir(body))
                if path == "/api/prefs/import":
                    return self._json(app.prefs_import(body))
                if path == "/api/compte":                           # V76 : suivre une adresse, ou l'oublier
                    return self._json(app.wallet_set(body))
                if path == "/api/options/depth":                     # V71 : mesurer le flux d'options sur deux ans au lieu de 30 jours
                    return self._json(app.options_depth(int(body.get("days") or 30)))
                if path == "/api/update/check":
                    return self._json(app.update_check(install=False))
                if path == "/api/update/apply":
                    return self._json(app.update_check(install=True))
                if path == "/api/vps":
                    return self._json({**app.service.set_vp(body.get("specs"), body.get("anchors", app.service.vp_state["anchors"])), "ok": True})
                if path == "/api/test/binance":
                    sym = app.cfg.symbols[0] if app.cfg.symbols else "BTCUSDT"
                    res = BinanceSource(retries=1, timeout=12).selftest(sym)
                    return self._json({"results": [{"name": a, "ok": b, "detail": c} for a, b, c in res]})
                if path == "/api/test/telegram":
                    tok = clean_token(body.get("token")) or app.cfg.telegram_token
                    cid = clean_chat(body.get("chatId")) or app.cfg.telegram_chat_id
                    if not tok or not cid:
                        return self._json({"ok": False, "detail": "token et chat id requis"})
                    ok, detail = TelegramNotifier(tok, cid, app.cfg.telegram_api_base).send(
                        "✅ Test du terminal : Telegram fonctionne.")
                    saved = False
                    if ok and (tok != app.cfg.telegram_token or cid != app.cfg.telegram_chat_id) and token_ok(tok) and chat_ok(cid):
                        app.save_settings({"telegramToken": tok, "telegramChatId": cid})      # V25 : un test reussi enregistre tout seul
                        saved = True
                    return self._json({"ok": ok, "detail": detail if ok else notifier_mod.explain(detail), "raw": detail, "saved": saved})
                if path == "/api/telegram/diagnose":
                    return self._json(app.telegram_diagnose(str(body.get("token") or "").strip() or None, str(body.get("chatId") or "").strip() or None))
                if path == "/api/telegram/chatid":
                    tok = clean_token(body.get("token")) or app.cfg.telegram_token
                    if not tok:
                        return self._json({"chats": [], "detail": "token requis"})
                    t = app.tgchat
                    if t and tok == app.cfg.telegram_token:              # le bot ecoute deja : lire Telegram en meme temps serait refuse (409)
                        return self._json({"chats": [{"id": k, "name": v} for k, v in t.seen.items()],
                                           "detail": "" if t.seen else "aucun message reçu depuis le démarrage : écris « bonjour » à ton bot, puis réessaie"})
                    try:
                        chats = TelegramNotifier(tok, "", app.cfg.telegram_api_base).find_chat_ids()
                    except Exception as e:
                        code = getattr(e, "code", None)
                        return self._json({"chats": [], "detail": notifier_mod.explain(f"HTTP {code}" if code else f"{type(e).__name__}: {e}")})
                    return self._json({"chats": [{"id": str(k), "name": v} for k, v in chats.items()],
                                       "detail": "" if chats else "aucun message reçu : ouvre ton bot dans Telegram, appuie sur Démarrer ou écris « bonjour », puis réessaie"})
                return self._json({"error": "inconnu"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def _static(self, path):
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            f = (WEB / rel).resolve()
            if WEB not in f.parents or not f.is_file():          # pas de sortie du dossier web/
                self.send_error(404)
                return
            body = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", (mimetypes.guess_type(str(f))[0] or "application/octet-stream") +
                             ("; charset=utf-8" if f.suffix in (".html", ".js", ".css") else ""))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def serve(app: App):
    httpd = ThreadingHTTPServer((app.cfg.host, app.cfg.port), make_handler(app))
    httpd.daemon_threads = True
    SLOW.start()
    return httpd
