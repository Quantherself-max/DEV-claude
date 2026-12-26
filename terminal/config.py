"""Configuration : variables d'environnement, completees par un fichier .env (voir config.example.env)."""
from __future__ import annotations
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from data.files import write_text

ROOT = Path(__file__).resolve().parent


def _read_text(path: Path) -> str:
    """Texte d'un fichier de reglages ecrit a la main : UTF-8 avec ou sans BOM (Bloc-notes de Windows), sinon Windows-1252."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _load_env_file(path: Path) -> dict:
    out = {}
    if path.exists():
        for line in _read_text(path).splitlines():
            line = line.strip().lstrip("\ufeff")
            if line.startswith("export "):                          # « export CLE=valeur » (habitude des shells)
                line = line[7:].lstrip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k not in FOLDERS and v[:1] not in ("\"", "'"):
                    v = re.split(r"\s#", v, maxsplit=1)[0].rstrip()    # V70 : « 8765   # mon port » : le commentaire ne fait plus partie de la valeur
                out[k] = v.strip('"').strip("'")
    return out


FOLDERS = ("TERMINAL_DATA_DIR", "TERMINAL_SYNC_DIR")                # un nom de dossier peut contenir « # »


def day_text(raw, default: str) -> str:
    """V70 : date « 2024-01-31 » ou « 31/01/2024 » -> « 2024-01-31 » ; la valeur par defaut si elle est illisible."""
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(raw).strip(), f).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return default


def number(raw, default) -> float:
    """V70 : nombre ecrit a la main dans .env : « 10,5 », « 20 $ », « 1 000 ». Ce qui n'est pas un nombre donne la valeur par defaut : avant,
    une virgule ou une unite empechait le terminal de demarrer."""
    if isinstance(raw, (int, float)):
        return float(raw)
    m = re.search(r"[+-]?\d[\d.,]*", re.sub(r"[\s\u00a0\u202f'_]", "", str(raw)))
    if not m:
        return float(default)
    t = m.group(0).rstrip(".,")
    if "." in t and "," in t:                                       # les deux signes : le dernier est la virgule, l'autre separe les milliers
        t = t.replace("," if t.rfind(".") > t.rfind(",") else ".", "").replace(",", ".")
    elif t.count(",") > 1 or t.count(".") > 1:
        t = t.replace(",", "").replace(".", "")
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return float(default)


def env_sources(env_path: Path) -> list:
    """Fichiers de reglages lus, du moins prioritaire au plus prioritaire : « .env.txt » (Windows cache les extensions : un « .env » cree
    avec le Bloc-notes devient souvent « .env.txt »), puis « .env », qui l'emporte."""
    p = Path(env_path)
    return [f for f in (p.with_name(p.name + ".txt"), p) if f.is_file()]


# ---------- Telegram (V25) : token et chat id tels qu'on les colle, remis en forme ----------
def clean_token(tok) -> str:
    """Token du bot : sans espaces ni retours a la ligne, sans le prefixe « bot » ni l'adresse de l'API si on les a colles avec."""
    t = re.sub(r"\s+", "", str(tok or "")).strip("\"'")
    m = re.search(r"api\.telegram\.org/bot([^/?#]+)", t)
    if m:
        t = m.group(1)
    if re.match(r"(?i)^bot\d+:", t):
        t = t[3:]
    return t


def token_ok(tok: str) -> bool:
    return bool(re.fullmatch(r"\d{3,15}:[A-Za-z0-9_-]{20,60}", tok or ""))


def clean_chat(cid) -> str:
    """Chat id : un nombre (negatif pour un groupe ou un canal) ou @nom_du_canal ; un lien t.me/nom devient @nom."""
    c = re.sub(r"\s+", "", str(cid or "")).strip("\"'")
    m = re.fullmatch(r"(?:https?://)?t\.me/([A-Za-z][A-Za-z0-9_]{3,31})", c)
    if m:
        c = "@" + m.group(1)
    return c


def chat_ok(cid: str) -> bool:
    return bool(re.fullmatch(r"-?\d{1,20}", cid or "") or re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,31}", cid or ""))


def chat_is_bot(cid: str, tok: str) -> bool:
    """Erreur classique : le numero au debut du token (celui du bot lui-meme) colle a la place de son propre chat id."""
    return bool(cid and tok and ":" in tok and cid.lstrip("-") == tok.split(":", 1)[0])


FULL_PAIRS, LIGHT_YEARS = 3, 3        # V74 : voir Config.light


@dataclass
class Config:
    source: str = "binance"              # binance = vraies donnees ; V45 : « simulated » n'existe plus que pour les tests automatiques
    symbols: tuple = ("BTCUSDT", "SOLUSDT", "PUMPUSDT", "ETHUSDT", "ZECUSDT", "HYPEUSDT")      # V42 : PUMP ; V74 : ETH, ZEC et HYPE (six au plus)
    host: str = "127.0.0.1"              # local uniquement : le terminal n'est pas expose sur le reseau
    port: int = 8765
    refresh_seconds: int = 5             # recalcul des niveaux / alertes ; le prix, lui, arrive en temps reel
    binance_ws: str = "wss://fstream.binance.com/market"   # flux temps reel Binance futures (route /market depuis 2026)
    coinbase_ws: str = "wss://ws-feed.exchange.coinbase.com"   # prix Coinbase en direct (meme marche que ton TradingView)
    live_ws: bool = True                 # flux temps reel cote serveur (prix exact pour les alertes, liquidations reelles)
    orderflow_on: bool = True            # V15 : carnet d'ordres Binance (route /public) + nombre d'ordres OKX + ruban (vitesse, gros ordres)
    cexflow_on: bool = True              # V44 : onglet GEX : liquidations BTC (Binance, Bybit, OKX) et gros ordres de 5 bourses (flux publics)
    quant_on: bool = True                # V45 : moteur exact (onglet Quant) : CVD tick par tick, regime de marche, carnet, options, reseau Bitcoin
    whales_on: bool = True               # V51 : baleines des options BTC et photos horaires de l'intérêt ouvert (Deribit, en continu, léger)
    etf_on: bool = True                  # V65 : flux des ETF au comptant (BTC, ETH, SOL) dans l'onglet Quant : Farside, puis SoSoValue avec une clé
    etf_key: str = ""                    # V65 : clé de l'API SoSoValue (facultative ; reste dans .env, jamais synchronisée)
    options_days: int = 30               # V71 : jours d'échanges d'options lus dans les archives de Deribit (0 : seulement le direct)
    options_ibit: bool = True            # V71 : options sur l'ETF Bitcoin de BlackRock (Cboe, différé de 15 minutes)
    news_on: bool = True                 # V74 : actualité (ingest/actu.py) : flux publics des journaux et de Google Actualités, sans clé
    news_telegram: bool = True           # V74 : message Telegram quand une nouvelle majeure touche une idée en cours ou fait bouger une de tes cryptos de façon anormale
    news_base: str = ""                  # V74 : adresse de remplacement des flux (essais)
    hyper_base: str = ""                 # V76 : adresse de remplacement d'Hyperliquid pour « Mes trades » (essais)
    hyper_on: bool = True                # V73 : vraies positions ouvertes sur Hyperliquid (page Quant, « Qui est piégé ? ») : lecture publique, sans clé
    whale_usd: float = 1_000_000.0       # V51 : notionnel minimal d'un ordre d'options pour être une baleine (dollars)
    sizeflow_days: int = 14               # V39 : jours de transactions du marche SPOT (flux par taille d'ordre) ; et jours recents du perpetuel dont l'archive est relue une fois pour ce flux ; 0 = spot desactive
    sizeflow_history_days: int = 90       # V40.1 : historique a l'heure du flux par taille (archives relues une fois, quelques Ko gardes par jour) ; 0 = coupe
    binance_spot_ws: str = "wss://stream.binance.com:9443"   # V39 : flux temps reel Binance spot (transactions)
    footprint_days: int = 15              # V23 : jours de transactions exactes (archives Binance Vision + API + direct) ; V70 : 15 au lieu de 62 (jour, semaine en cours et precedente) : les jours plus anciens gardent leur resume exact (data/longhist.py) ; 0 = desactive
    light_days: int = 3                   # V74 : même chose pour les paires au-delà de la troisième de la liste : à six, tout garder ferait 1 Go de plus à télécharger ; leurs jours plus anciens viennent des résumés exacts livrés (data/packs)
    heatmap_symbols: tuple = ("BTCUSDT",)   # V28 : heatmap du carnet (photos des carnets Binance, OKX, Bybit, Coinbase) ; () = desactivee
    heatmap_days: int = 180                 # V29 : memoire longue de la heatmap du carnet et archives Binance (jours) ; V47 : la carte des liquidations a son propre reglage (liqmap_days) ; 0 = rien de plus que les 24 h
    liqmap_days: int = 1900               # V47 : carte des liquidations (jours) : jusqu'au debut des archives d'interet ouvert de Binance (decembre 2021) ; 0 = coupee
    binance_ws_public: str = "wss://fstream.binance.com/public"   # flux a haute frequence de Binance futures (profondeur du carnet)
    okx_ws: str = "wss://ws.okx.com:8443/ws/v5/public"            # carnet OKX (nombre d'ordres par prix), public, sans cle
    anchor_date: str = "2024-01-01"      # VWAP ancree
    history_years: int = 0                # bougies 1h de Binance gardées en mémoire (statistiques, idées) : 0 = toutes (depuis septembre 2019) ; le graphique et les profils remontent plus loin (data/longhist.py)
    # fenetre autour du prix et confluences (en ATR du timeframe affiche)
    dist_atr: float = 8.0
    min_dist_pct: float = 1.5
    conf_atr: float = 0.30
    conf_min_pct: float = 0.15
    # poches de liquidite
    keep_pct: float = 35.0
    per_side: int = 3
    clust_pct: float = 0.25
    magnet_pct: float = 70.0
    # probabilites (mesurees sur l'historique 1h) : rebond = +k ATR avant -k ATR dans l'horizon
    stats_horizon: int = 24
    stats_k: float = 1.5
    stats_refresh_hours: float = 6.0
    # alertes
    alert_mode: str = "ideas"             # "ideas" = SEULEMENT les idees de trade sur Telegram | "all" = + alertes de zones, de poches et d'annonces
    alert_zones: bool = True              # (mode all) alertes « nouvelle confluence » / « le prix approche »
    alert_sweep: bool = True              # alerte quand une grosse poche de liquidation est balayee
    alert_sweep_frac: float = 0.15        # ... si elle represente >= 15 % des liquidations de ce cote
    alert_macro: bool = True              # alerte ~1 h avant une annonce majeure + bilan de la reaction du marche
    alert_tf: str = "1h"
    alert_min_score: int = 3             # nb de sources distinctes (+1 si une poche AIMANT en fait partie)
    alert_max_dist_atr: float = 6.0
    alert_approach_atr: float = 0.5
    alert_cooldown_hours: float = 6.0
    alert_max_per_hour: int = 6
    # idees de trade : quelques idees rares, avec stop et objectifs. V72 : les limites (2 par semaine, 5 par mois) font partie de la regle mesuree
    # (engine/swing.py) ; les anciens reglages de score et de quota d'un vieux .env sont ignores.
    signal_on: bool = True
    signal_leverage: float = 10.0         # levier utilise pour les calculs de liquidation affiches
    derivs_on: bool = True                # derives multi-bourses (Deribit, Bybit, OKX, Hyperliquid) et jeux libres en chaine : lecture seule, aucune cle
    signal_direction: str = "both"        # both = achats et ventes | long = achat seulement : les ventes deviennent des « alertes pour tes longs » | short
    macro_week_telegram: bool = False     # bilan macro de la semaine envoye sur Telegram le samedi matin (V18) : desactive par defaut (Telegram = idees de trade)
    option_telegram: bool = False         # V71 : très gros pari d'options (1 M$ ou plus, 2 messages par jour au plus) et veille d'une très grosse échéance : coupé au départ
    macro_month_telegram: bool = False    # analyse macro du mois envoyee sur Telegram le 1er du mois suivant (V25) : desactive par defaut
    # mise a jour automatique (V11) : nouvelle version publiee sur GitHub -> installee et terminal relance, sans fermer la fenetre
    update_auto: bool = True
    update_repo: str = "Quantherself-max/DEV-claude"
    sync_dir: str = ""                   # V36 : dossier synchronisé (iCloud, Google Drive, OneDrive, Dropbox) : mêmes réglages sur tous tes ordinateurs
    update_branch: str = "auto"           # « auto » = la branche qui porte la version la plus haute du terminal (V68)
    update_token: str = ""                # jeton GitHub en LECTURE SEULE (depot prive)
    update_minutes: int = 30
    update_api: str = "https://api.github.com"
    bot_on: bool = True                   # le bot Telegram répond à /etat, /idees et /aide (seulement depuis ton chat id)
    telegram_token: str = ""
    telegram_chat_id: str = ""
    telegram_api_base: str = "https://api.telegram.org"
    data_dir: str = str(ROOT / "data_local")

    @property
    def anchor_ms(self) -> int:
        return int(datetime.strptime(self.anchor_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)

    @property
    def telegram_on(self) -> bool:
        return bool(self.telegram_token and self.telegram_chat_id)

    @property
    def light(self) -> tuple:
        """V74 : paires légères : celles d'après la troisième de la liste. Elles gardent moins de jours de transactions (light_days) et 3 ans de bougies
        d'une heure (les années d'avant viennent des résumés livrés), pour que six paires tiennent dans un PC qui a peu de mémoire."""
        return tuple(self.symbols[FULL_PAIRS:])

    def years(self, symbol: str) -> int:
        """Années de bougies d'une heure à garder (0 : toutes)."""
        n = self.history_years
        return LIGHT_YEARS if symbol in self.light and (n <= 0 or n > LIGHT_YEARS) else n


def test_doubles() -> bool:
    """V45 : vrai seulement pendant les tests automatiques (variable LIQ_TEST_DOUBLES=1, posee par le dossier tests). Les generateurs de
    donnees fabriquees ne servent plus qu'a eux : ni les reglages, ni la ligne de commande, ni le fichier .env ne peuvent les activer."""
    return os.environ.get("LIQ_TEST_DOUBLES") == "1"


def load_config(env_path: Path | None = None) -> Config:
    env = {}
    for f in env_sources(env_path or ROOT / ".env"):
        env.update(_load_env_file(f))
    # variables du systeme : elles l'emportent sur le fichier, sauf si elles sont vides (une variable vide effacait le token du fichier)
    env.update({k: v for k, v in os.environ.items() if k.startswith(("TERMINAL_", "TELEGRAM_")) and v.strip()})
    c = Config()
    g = env.get
    num = lambda key, default: number(g(key, default), default)
    c.source = g("TERMINAL_SOURCE", c.source).lower()
    if c.source != "binance" and not test_doubles():
        c.source = "binance"                 # V45 : le terminal ne montre plus que des donnees reelles (un ancien .env « simulated » est ignore)
    c.symbols = tuple(s.strip().upper() for s in g("TERMINAL_SYMBOLS", ",".join(c.symbols)).split(",") if s.strip())
    c.host = g("TERMINAL_HOST", c.host)
    c.port = int(num("TERMINAL_PORT", c.port))
    c.refresh_seconds = max(3, int(num("TERMINAL_REFRESH_SECONDS", c.refresh_seconds)))
    c.binance_ws = g("TERMINAL_BINANCE_WS", c.binance_ws).rstrip("/")
    c.coinbase_ws = g("TERMINAL_COINBASE_WS", c.coinbase_ws).rstrip("/")
    c.live_ws = g("TERMINAL_LIVE_WS", "1").lower() not in ("0", "false", "non", "no")
    c.orderflow_on = g("TERMINAL_ORDERFLOW", "1").lower() not in ("0", "false", "non", "no")
    c.cexflow_on = g("TERMINAL_CEXFLOW", "1").lower() not in ("0", "false", "non", "no")
    c.quant_on = g("TERMINAL_QUANT", "1").lower() not in ("0", "false", "non", "no")
    c.whales_on = g("TERMINAL_OPTION_WHALES", "1").lower() not in ("0", "false", "non", "no")
    c.options_days = int(max(0, min(760, num("TERMINAL_OPTIONS_DAYS", c.options_days))))
    c.options_ibit = g("TERMINAL_OPTIONS_IBIT", "1").lower() not in ("0", "false", "non", "no")
    c.news_on = g("TERMINAL_NEWS", "1").lower() not in ("0", "false", "non", "no")
    c.news_telegram = g("TERMINAL_NEWS_TELEGRAM", "1").lower() not in ("0", "false", "non", "no")
    c.news_base = g("TERMINAL_NEWS_BASE", c.news_base).rstrip("/")
    c.hyper_base = g("TERMINAL_HYPER_BASE", c.hyper_base).rstrip("/")
    c.hyper_on = g("TERMINAL_HYPER", "1").lower() not in ("0", "false", "non", "no")
    c.etf_on = g("TERMINAL_ETF", "1").lower() not in ("0", "false", "non", "no")
    c.etf_key = g("TERMINAL_SOSOVALUE_API_KEY", "").strip()
    try:
        c.whale_usd = max(100_000.0, min(100_000_000.0, num("TERMINAL_WHALE_USD", c.whale_usd)))
    except ValueError:
        pass
    c.footprint_days = max(0, min(400, int(num("TERMINAL_FOOTPRINT_DAYS", c.footprint_days))))
    c.light_days = max(1, min(400, int(num("TERMINAL_LIGHT_DAYS", c.light_days))))
    c.sizeflow_days = max(0, min(62, int(num("TERMINAL_SIZEFLOW_DAYS", c.sizeflow_days))))
    c.sizeflow_history_days = max(0, min(1500, int(num("TERMINAL_SIZEFLOW_HISTORY_DAYS", c.sizeflow_history_days))))
    c.binance_spot_ws = g("TERMINAL_BINANCE_SPOT_WS", c.binance_spot_ws).rstrip("/")
    hm = g("TERMINAL_HEATMAP", ",".join(c.heatmap_symbols)).strip()
    c.heatmap_symbols = () if hm.lower() in ("0", "false", "non", "no", "") else tuple(x.strip().upper() for x in hm.split(",") if x.strip())
    c.heatmap_days = max(0, min(1100, int(num("TERMINAL_HEATMAP_DAYS", c.heatmap_days))))
    c.liqmap_days = max(0, min(4000, int(num("TERMINAL_LIQMAP_DAYS", c.liqmap_days))))
    c.binance_ws_public = g("TERMINAL_BINANCE_WS_PUBLIC", c.binance_ws_public).rstrip("/")
    c.okx_ws = g("TERMINAL_OKX_WS", c.okx_ws)
    c.anchor_date = day_text(g("TERMINAL_ANCHOR_DATE", c.anchor_date), c.anchor_date)
    c.history_years = max(0, min(10, int(num("TERMINAL_HISTORY_YEARS", c.history_years))))
    c.alert_tf = g("TERMINAL_ALERT_TF", c.alert_tf)
    c.alert_min_score = int(num("TERMINAL_ALERT_MIN_SCORE", c.alert_min_score))
    c.alert_cooldown_hours = num("TERMINAL_ALERT_COOLDOWN_HOURS", c.alert_cooldown_hours)
    c.alert_mode = "all" if g("TERMINAL_ALERT_MODE", c.alert_mode).lower() == "all" else "ideas"
    c.alert_zones = g("TERMINAL_ALERT_ZONES", "1").lower() not in ("0", "false", "non", "no")
    c.alert_sweep = g("TERMINAL_ALERT_SWEEP", "1").lower() not in ("0", "false", "non", "no")
    c.alert_macro = g("TERMINAL_ALERT_MACRO", "1").lower() not in ("0", "false", "non", "no")
    c.signal_on = g("TERMINAL_SIGNALS", "1").lower() not in ("0", "false", "non", "no")
    c.signal_leverage = max(1.0, min(125.0, num("TERMINAL_SIGNAL_LEVERAGE", c.signal_leverage)))
    c.signal_direction = {"long": "long", "short": "short", "both": "both"}.get(g("TERMINAL_SIGNAL_DIRECTION", c.signal_direction).strip().lower(), "both")
    c.derivs_on = g("TERMINAL_DERIVS", "1").lower() not in ("0", "false", "non", "no")
    c.stats_horizon = int(num("TERMINAL_STATS_HORIZON", c.stats_horizon))
    c.stats_k = num("TERMINAL_STATS_K", c.stats_k)
    c.update_auto = g("TERMINAL_UPDATE_AUTO", "1").lower() not in ("0", "false", "non", "no")
    c.update_repo = g("TERMINAL_UPDATE_REPO", c.update_repo).strip().strip("/") or "Quantherself-max/DEV-claude"
    c.update_branch = g("TERMINAL_UPDATE_BRANCH", c.update_branch).strip() or "auto"
    c.update_token = g("TERMINAL_GITHUB_TOKEN", "").strip()
    c.update_minutes = max(10, min(1440, int(num("TERMINAL_UPDATE_MINUTES", c.update_minutes))))
    c.update_api = g("TERMINAL_UPDATE_API", c.update_api).rstrip("/")
    c.macro_week_telegram = g("TERMINAL_MACRO_WEEK_TELEGRAM", "0").lower() in ("1", "true", "oui", "yes")
    c.option_telegram = g("TERMINAL_OPTION_TELEGRAM", "0").lower() in ("1", "true", "oui", "yes")
    c.macro_month_telegram = g("TERMINAL_MACRO_MONTH_TELEGRAM", "0").lower() in ("1", "true", "oui", "yes")
    c.bot_on = g("TERMINAL_CHAT_TELEGRAM", "1").lower() not in ("0", "false", "non", "no")
    c.telegram_token = clean_token(g("TELEGRAM_BOT_TOKEN", ""))
    c.telegram_chat_id = clean_chat(g("TELEGRAM_CHAT_ID", ""))
    c.telegram_api_base = g("TELEGRAM_API_BASE", c.telegram_api_base)
    c.sync_dir = g("TERMINAL_SYNC_DIR", c.sync_dir).strip()
    c.data_dir = g("TERMINAL_DATA_DIR", c.data_dir)
    return c


def write_env(path: Path, updates: dict) -> None:
    """Met a jour (ou cree) le fichier .env en gardant les autres lignes et les commentaires.
    V70 : un .env ecrit par le Bloc-notes en ANSI est relu comme au demarrage (avant : erreur, plus aucun reglage ne s'enregistrait), et le
    fichier est remplace d'un seul coup."""
    lines = _read_text(path).splitlines() if path.exists() else []
    done = set()
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in updates:
            out.append(f"{key}={updates[key]}")
            done.add(key)
        else:
            out.append(line)
    for k, v in updates.items():
        if k not in done:
            out.append(f"{k}={v}")
    text = "\n".join(out) + "\n"
    try:
        write_text(path, text, 0o600)    # le token Telegram n'est lisible que par toi
    except OSError:                      # dossier ou l'on ne peut rien creer : reecriture sur place, comme avant
        path.write_text(text, encoding="utf-8")


def migrate_env(path: Path, data_dir) -> bool:
    """Migrations uniques de .env (V13.1 : sens des idees ; V42 : PUMPUSDT ajoute aux paires ; V46 : historique long a 90 jours ;
    V70 : transactions exactes a 15 jours ; V74 : ETH, ZEC et HYPE ajoutes aux paires). True si .env a change."""
    a = _migrate_direction(path, data_dir)
    b = _migrate_pump(path, data_dir)
    c = _migrate_history(path, data_dir)
    d = _migrate_heatmap_back(path, data_dir)
    e = _migrate_trades(path, data_dir)
    f = _migrate_six(path, data_dir)
    return a or b or c or d or e or f


def _migrate_trades(path: Path, data_dir) -> bool:
    """Migration unique (V70) : les transactions exactes passent de 62 a 15 jours quand .env porte encore l'ancienne valeur par defaut (62) :
    quatre fois moins de memoire et de telechargement, memes profils (chaque jour plus ancien garde son resume exact). Une seule fois : si tu
    remets 62 ensuite, la valeur reste. True si .env a change."""
    mark = Path(data_dir) / ".migrated-trades15"
    if mark.exists():
        return False
    changed = False
    try:
        if path.exists() and _load_env_file(path).get("TERMINAL_FOOTPRINT_DAYS", "").strip() == "62":
            write_env(path, {"TERMINAL_FOOTPRINT_DAYS": "15"})
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V70 : transactions exactes sur 15 jours au lieu de 62, une seule fois\n", encoding="utf-8")
    except OSError:
        pass
    return changed


def _migrate_heatmap_back(path: Path, data_dir) -> bool:
    """Migration unique (V47) : la V46 avait ramene la heatmap du carnet de 180 a 90 jours ; elle revient a 180 si c'est la V46 qui
    l'avait ecrit (marque .migrated-history90 presente et valeur 90 dans .env). True si .env a change."""
    mark, v46 = Path(data_dir) / ".migrated-heatmap180", Path(data_dir) / ".migrated-history90"
    if mark.exists():
        return False
    changed = False
    try:
        cur = _load_env_file(path) if path.exists() else {}
        if v46.exists() and cur.get("TERMINAL_HEATMAP_DAYS", "").strip() == "90":
            write_env(path, {"TERMINAL_HEATMAP_DAYS": "180"})
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V47 : heatmap du carnet remise a 180 jours, une seule fois\n", encoding="utf-8")
    except OSError:
        pass
    return changed


def _migrate_history(path: Path, data_dir) -> bool:
    """Migration unique (V46) : l'historique long (heatmap, carte des liquidations, flux par taille) passe de 180 a 90 jours quand .env
    porte encore l'ancienne valeur par defaut (180). Une seule fois : si tu remets 180 ensuite, la valeur reste. True si .env a change."""
    mark = Path(data_dir) / ".migrated-history90"
    if mark.exists():
        return False
    changed = False
    try:
        cur = _load_env_file(path) if path.exists() else {}
        upd = {k: "90" for k in ("TERMINAL_SIZEFLOW_HISTORY_DAYS",) if cur.get(k, "").strip() == "180"}      # V47 : la heatmap garde 180 jours
        if upd:
            write_env(path, upd)
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V46 : historique long ramene de 180 a 90 jours, une seule fois\n", encoding="utf-8")
    except OSError:
        pass
    return changed


def _migrate_direction(path: Path, data_dir) -> bool:
    """Migration unique (V13.1) : la V13 mettait « achat seulement » par defaut et l'ecrivait dans .env a chaque enregistrement des reglages.
    Retour a « achats et ventes » une seule fois ; un choix fait ensuite (reglages ou .env) est respecte. True si .env a change."""
    mark = Path(data_dir) / ".migrated-direction"
    if mark.exists():
        return False
    changed = False
    try:
        if path.exists() and _load_env_file(path).get("TERMINAL_SIGNAL_DIRECTION", "").strip().lower() == "long":
            write_env(path, {"TERMINAL_SIGNAL_DIRECTION": "both"})
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V13.1 : TERMINAL_SIGNAL_DIRECTION remis a both une seule fois\n", encoding="utf-8")
    except OSError:
        pass
    return changed


def _migrate_pump(path: Path, data_dir) -> bool:
    """Migration unique (V42) : PUMPUSDT ajoute a la liste des paires deja ecrite dans .env (les Reglages l'y ecrivent). Une seule fois :
    si tu l'enleves ensuite, il ne revient pas. True si .env a change."""
    mark = Path(data_dir) / ".migrated-pump"
    if mark.exists():
        return False
    changed = False
    try:
        cur = _load_env_file(path).get("TERMINAL_SYMBOLS", "") if path.exists() else ""
        syms = [x.strip().upper() for x in cur.split(",") if x.strip()]
        if syms and "PUMPUSDT" not in syms and len(syms) < 6:
            write_env(path, {"TERMINAL_SYMBOLS": ",".join(syms + ["PUMPUSDT"])})
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V42 : PUMPUSDT ajoute une seule fois a TERMINAL_SYMBOLS\n", encoding="utf-8")
    except OSError:
        pass
    return changed


def _migrate_six(path: Path, data_dir) -> bool:
    """Migration unique (V74) : ETH, ZEC et HYPE ajoutes a la liste des paires deja ecrite dans .env, dans la limite de six. Une seule fois : une paire
    enlevee ensuite dans les Reglages ne revient pas. Sans liste dans .env, c'est la liste par defaut qui vaut. True si .env a change."""
    mark = Path(data_dir) / ".migrated-six"
    if mark.exists():
        return False
    changed = False
    try:
        cur = _load_env_file(path).get("TERMINAL_SYMBOLS", "") if path.exists() else ""
        syms = [x.strip().upper() for x in cur.split(",") if x.strip()]
        new = (syms + [s for s in ("ETHUSDT", "ZECUSDT", "HYPEUSDT") if s not in syms])[:max(6, len(syms))]
        if syms and new != syms:
            write_env(path, {"TERMINAL_SYMBOLS": ",".join(new)})
            changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("V74 : ETHUSDT, ZECUSDT et HYPEUSDT ajoutes une seule fois a TERMINAL_SYMBOLS\n", encoding="utf-8")
    except OSError:
        pass
    return changed
