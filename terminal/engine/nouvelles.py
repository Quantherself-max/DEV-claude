"""V74 · Actualité : lire les flux des journaux, reconnaître les cryptos et les sujets, réunir les articles qui racontent la même chose, mesurer ce que le
prix a fait, et n'en garder que l'important. Calcul pur : la lecture sur internet est dans ingest/actu.py.

Ce qui fait l'importance d'une nouvelle, dans cet ordre :
  - ce que le prix a fait autour de la publication, comparé à ses mouvements habituels d'une heure (et, pour une altcoin, à celui du Bitcoin) ;
  - le nombre de journaux différents qui en parlent ;
  - le sujet (un piratage, la Fed ou un ETF pèsent plus qu'un partenariat).
Les prévisions de prix, les avis et les articles sponsorisés sont mis de côté. Un mouvement « autour de » la nouvelle n'est jamais présenté comme causé
par elle : le terminal voit deux choses en même temps, pas leur lien."""
from __future__ import annotations

import hashlib
import html
import math
import re
import time
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from urllib.parse import urlsplit

from engine import verite as ve

MIN, HOUR, DAY = 60_000, 3_600_000, 86_400_000
JOIN_H = 36                                       # deux articles sur le même fait : publiés à moins de 36 heures d'écart
SAME, LOOSE, CROSS = 0.45, 0.33, 0.40             # part des mots (pesés par leur rareté) en commun : même langue ; même crypto et trois mots ; deux langues
LOOK = 60                                         # articles regardés, au plus, pour chaque mot d'un titre
NEAR = (30 * MIN, 20 * MIN)                      # « au moment de la parution » : d'une demi-heure avant à 20 minutes après
BEFORE, WINDOW = 10 * MIN, HOUR                   # l'effet part de 10 minutes avant la publication et se mesure une heure
Z_BIG, Z_HUGE = 4.0, 6.0                          # mouvement anormal, en fois le mouvement habituel d'une heure (à 3 fois, le hasard y suffit une fois sur dix)
LEVELS = {3: "majeure", 2: "importante", 1: "ordinaire", 0: "à part"}

# ---------- cryptos ----------
# (motif quelle que soit la casse, motif en majuscules exactes : « sol » et « hype » sont aussi des mots courants)
COINS = {
    "BTC": (r"\bbitcoins?\b|\bxbt\b", r"\bBTC\b"),
    "ETH": (r"\bethereum\b|\bether\b", r"\bETH\b"),
    "SOL": (r"\bsolana\b", r"\bSOL\b"),
    "HYPE": (r"\bhyperliquid\b|\$hype\b", r"\bHYPE\b"),
    "ZEC": (r"\bzcash\b|\$zec\b", r"\bZEC\b"),
    "PUMP": (r"\bpump[\s.]?fun\b|\$pump\b", r"\bPUMP token\b|\btoken PUMP\b"),
}
_COINS = {k: (re.compile(a, re.I), re.compile(b)) for k, (a, b) in COINS.items()}


def learn(base: str) -> None:
    """Une paire de l'utilisateur qui n'est pas dans la liste : reconnue par son sigle écrit en majuscules."""
    if base not in _COINS and re.fullmatch(r"[A-Z0-9]{2,12}", base):
        _COINS[base] = (re.compile(rf"\${base}\b", re.I), re.compile(rf"\b{base}\b"))
        coins.cache_clear()


def who(base: str) -> str:
    """Motif des noms d'une crypto, pour savoir si un prix écrit dans un titre est bien le sien (engine/verite.py)."""
    return "|".join(p.pattern for p in _COINS.get(base, ()))

# ---------- sujets : (clé, nom affiché, poids, motif) ; le premier trouvé donne le nom ----------
THEMES = [
    ("piratage", "Piratage ou faille", 3, r"\bhack(?:s|ed|er|ers|ing)?\b|\bexploit(?:ed|s)?\b|\bstolen\b|\bdrained?\b|\bbreach|\bvulnerabilit|\bphishing\b|\bpiratage|\bpirat[ée]e?s?\b|\bfaille|\bdérob"),
    ("retrait", "Retrait d'une plateforme", 3, r"\bdelist|\bradi(?:é|ée|ation)\b|\bretire (?:le|la|les) .{0,30}(?:cote|cotation)"),
    ("fed", "Fed et taux", 3, r"\bfed\b|\bfederal reserve\b|\bfomc\b|\bpowell\b|\brate (?:cut|hike|decision)|\binterest rates?\b|\becb\b|\bbce\b|\bbaisse des taux|\btaux (?:directeur|d'intérêt)|\bbank of japan\b|\bboj\b"),
    ("eco", "Économie", 2, r"\binflation\b|\bcpi\b|\bppi\b|\bpce\b|\bpayrolls?\b|\bjobs report\b|\bunemployment\b|\bjobless\b|\bgdp\b|\brecession\b|\btariffs?\b|\bshutdown\b|\bchômage\b|\bpib\b|\brécession\b|\bdroits de douane\b"),
    ("etf", "ETF", 2, r"\betfs?\b|\betps?\b"),
    ("justice", "Justice et régulation", 2, r"\bsec\b(?!ond)|\bcftc\b|\blawsuit|\bsues?\b|\bsued\b|\bcharged?\b|\bconvict|\bsentenced\b|\bsettle(?:s|ment)\b|\bban(?:s|ned)?\b|\bregulat|\bsenate\b|\bcongress\b|\bcrypto bill\b|\bmica\b|\bsanction|\brégulat|\binterdi|\bprocès\b|\bplainte\b|\bjustice\b|\bcondamn|\bprojet de loi\b"),
    ("techno", "Technique et sécurité", 2, r"\bquantum\b|\bquantique|\bcryptograph|\bhard fork\b|\bupgrade\b|\bmainnet\b|\boutage\b|\bhalted\b|\baudit\b|\bmise à (?:jour|niveau) (?:du réseau|majeure)|\bsoft fork\b|\bemergency\b|\burgence\b|\burges users\b|\bpanne\b|\banthropic\b|\bopenai\b"),
    ("geo", "Géopolitique", 2, r"\bwar\b|\bmissiles?\b|\bceasefire\b|\bairstrikes?\b|\binvasion\b|\bguerre\b|\bcessez-le-feu\b|\bfrappes?\b"),
    ("cotation", "Nouvelle cotation", 2, r"\blistings?\b|\bto list\b|\blists\b|\bnow (?:live|available) on (?:binance|coinbase|robinhood)|\bcotation\b"),
    ("jetons", "Jetons : déblocage ou rachat", 2, r"\btoken unlock|\bunlocks?\b|\bbuybacks?\b|\btoken burn|\bunstak|\bdéblo(?:cage|que)|\brachats? de (?:jetons|tokens)"),
    ("adoption", "Banques et adoption", 1, r"\bbanks?\b|\bbanques?\b|\bvisa\b|\bmastercard\b|\bpaypal\b|\bpension funds?\b|\bstrategic (?:bitcoin )?reserve\b|\bréserve stratégique\b|\bcentral banks?\b"),
    ("achat", "Gros achats ou ventes", 1, r"\btreasury\b|\bbuys?\b|\bbought\b|\bacquires?\b|\bpurchases?\b|\bwhales?\b|\bsells?\b|\bsold\b|\bach[èe]te|\bbaleines?\b|\btrésorerie\b|\binflows?\b|\boutflows?\b"),
    ("liquidations", "Liquidations", 1, r"\bliquidat"),
    ("prix", "Mouvement du prix", 0, r"\bsurg|\bsoar|\brall(?:y|ies|ied)\b|\bjumps?\b|\bplung|\bcrash|\btumbl|\bslump|\bdrops?\b|\brecord high\b|\ball-time high\b|\bbondit|\bs'envole|\bchute|\bgrimpe|\bs'effondre|\bplonge"),
]
_THEMES = [(k, n, w, re.compile(p, re.I)) for k, n, w, p in THEMES]
THEME_NAME = {k: n for k, n, *_ in THEMES}
BAD = ("piratage", "retrait")                     # mauvaises pour la crypto concernée, quel que soit le reste

OPINION = re.compile(r"price predict|price analysis|price forecast|technical analysis|price target|\bprediction\b(?! markets?)|elliott|chart pattern|bull(?:ish)? flag|death cross|golden cross|"
                     r"\banalysts? (?:says?|sees?|eyes?|warns?|predicts?)|could (?:hit|reach|surge|soar|rally|drop|fall|crash|explode)|(?:hit|reach) \$[\d.,]+k? (?:by|in)\b|to the moon|next target|"
                     r"\bprévisions?\b.{0,20}\b(?:prix|cours|btc|bitcoin|eth|sol|zec|hype)|\bprédiction|analyse technique|\banalyse (?:du )?(?:cours|prix|btc|bitcoin|crypto)|pourrait (?:atteindre|exploser|chuter|grimper)|"
                     r"objectif (?:de|à) [\d.,]+|\bfigure chartiste|\bshould (?:you|i|investors?)\b|\bis it (?:a|time to) buy\b|\bbetter buy\b|\bbe worth\b|\bhow (?:high|low|much) (?:can|could|must|will)\b|\bwhat price (?:can|could|will)\b|"
                     r"\bis \$[\d.,]+k? next\b|\bheaded (?:now|next)\b|\bprice outlook\b|^(?:prévision|prédiction)|\bfaut-il (?:acheter|vendre)|\boù acheter\b|\bmillionaire", re.I)
RECAP = re.compile(r"\bweek in review\b|\bmarché crypto du \d|\b(?:weekly|daily|morning|evening) (?:recap|round-?up|wrap|digest|minute|brief)|\b(?:asian|european|american) wrap\b|^crypto today\b|\bcryptos? today:|^key facts\b|^datos clave\b|\bwhat happened\b|"
                   r"\bbiggest stories\b|, and more$|\bthe year in\b|\bbest[- ]performing\b|\brésumé (?:crypto|du jour|de la semaine)|ce qui s.est passé|\bla semaine en revue\b|\bcryptos qui montent\b|"
                   r"\b(?:year|month) in review\b|\b(?:\d{1,2} (?:best|biggest|worst|top|most|key|major|defining|wildest)|top \d{1,2})\b.{0,80}\bof 20[2-4]\d\b|\brétrospective\b|\bbilan (?:de l.année|20[2-4]\d)|\btemps forts\b|\btop \d{1,2}\b.{0,80}\b20[2-4]\d$|"
                   r"\b\d{1,2} (?:événements|moments|actus|actualités|tendances|histoires|grands|plus)\b.{0,50}\b20[2-4]\d\b|"
                   r"\bactualités? (?:crypto )?(?:de )?20[2-4]\d\b|\b(?:story|stories|news|events?|person|people) of the year\b|\b20[2-4]\d in (?:crypto|review|bitcoin|numbers)\b", re.I)
# pages que les moteurs de recherche rangent avec l'actualité sans en être : cours en direct, convertisseurs, codes de parrainage
JUNK = re.compile(r"live (?:exchange )?rate|\blive (?:price|chart)|\bprice (?:today|live|history|charts?)\b|\bprice, .{0,40}\bcharts?\b|\bprix .{0,40}aujourd.hui|\b(?:prix|cours) en direct\b|^prix d[eu]\b|^conver(?:t|tir|sion)\b|"
                  r"\breferral code|\bprices by market cap\b|\bmarché en direct\b|\bcode (?:de )?parrainage|\bcode promo\b|\bnetflow:|\bconverter\b|\bconvertisseur\b|\bprice range on\b|\bprice (?:at|on) .{0,20}\d ?[ap]m\b|\bprediction market$|\w-?\.\.\.$|\bstock price & latest news\b|\bsearch - rust$", re.I)
CRYPTO = re.compile(r"crypto|coinbase|binance|kraken|bybit|\bokx\b|stablecoin|blockchain|\bdefi\b|\btokens?\b|\bjetons?\b|\busd[tc]\b|\btether\b|\bcircle\b|\bblackrock\b|\baltcoins?\b", re.I)
# sites qui recopient surtout les articles des autres : ils ne comptent pas comme un journal de plus
RELAYS = {"tradingview", "cryptonewsnet", "cryptorank", "coinmarketcap", "pluang", "kucoin", "moomoo", "biggofinance", "yahoofinance", "yahoofinancefrance", "yahoofinancecanada", "yahoo", "msn", "weex", "mexc", "binance",
          "bybit", "bitget", "robinhood", "gate", "howllink", "bingx", "investingcomfrance", "coinbase"}
PUB = re.compile(r"\bpre-?sale\b|\bprévente\b|\bsponsor|press release|communiqué de presse|\bcasinos?\b|\bbonus\b|\bpromo\b|\bbest (?:crypto|altcoin|meme|wallet|coins?)|\bmeilleure?s? (?:crypto|altcoin|plateforme|wallet|memecoin)|"
                 r"^(?:the )?top \d{1,2}\b|\btop \d{1,2} (?:altcoins?|cryptos?|coins?|memecoins?|tokens?) (?:to|for|à|pour)\b|(?<![\d.,])\d{2,}x\b|\bhow to buy\b|\bcomment acheter\b|\bgiveaway\b|\bparis sportifs?\b|\bcloud mining\b", re.I)
DOUBT = re.compile(r"\b(?:could|might|rumou?rs?|rumou?red|reportedly|allegedly|unconfirmed|pourr(?:ait|aient)|aur(?:ait|aient)|ser(?:ait|aient)|rumeurs?)\b|(?<!\bin )(?<!\bby )(?<!\bon )(?<!since )(?<!until )(?<!early )(?<!late )(?<!mid-)\bmay\b(?! \d)|\?\s*$", re.I)


# =====================================================================================================
#  Lecture d'un flux
# =====================================================================================================
def clean(s: str, n: int = 300) -> str:
    """Texte lisible : sans balise ni code HTML, une seule ligne, `n` caractères au plus."""
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    s = html.unescape(re.sub(r"<[^>]*>", " ", html.unescape(s)))
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", re.sub(r"[\x00-\x1f\x7f\s]+", " ", s)).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _tag(block: str, *names) -> str:
    for name in names:
        m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}\s*>", block, re.S | re.I)
        if m and m.group(1).strip():
            return m.group(1)
    return ""


def when(s: str):
    """Date d'un flux (RSS ou Atom) en ms ; None si illisible. Une date sans fuseau est prise pour de l'UTC."""
    s = clean(s, 60)
    for f in (parsedate_to_datetime, lambda x: datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", r"\1", x.replace("Z", "+00:00")))):
        try:
            d = f(s)
            return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp() * 1000)
        except (TypeError, ValueError, IndexError, OverflowError, AttributeError):
            continue
    return None


def outlet(name: str) -> str:
    """Nom d'un journal ramené à une forme unique : « CoinDesk », « www.coindesk.com » -> coindesk."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^(?:www|fr|en|feeds)\.", "", re.sub(r"^https?://", "", s).split("/")[0])
    s = re.sub(r"\.(?:com|co|fr|io|org|net|news|info)$", "", s) if s != "cryptonews.net" else s          # « Cryptonews.net » recopie, « Crypto News » écrit
    return re.sub(r"[^a-z0-9]", "", s) or "?"


# nom d'un journal reconnu -> sa clé : personne d'autre n'a le droit de signer de ce nom
OWN = {outlet(n): k for k, n in (("bloomberg", "Bloomberg"), ("bloomberg", "Bloomberg.com"), ("reuters", "Reuters"), ("apnews", "AP News"), ("cnbc", "CNBC"), ("ft", "Financial Times"), ("dowjones", "WSJ"), ("dowjones", "The Wall Street Journal"),
                                 ("dowjones", "Barron's"), ("dowjones", "MarketWatch"), ("nytimes", "The New York Times"), ("coindesk", "CoinDesk"), ("theblock", "The Block"), ("decrypt", "Decrypt"), ("dlnews", "DL News"),
                                 ("thedefiant", "The Defiant"), ("blockworks", "Blockworks"), ("cointelegraph", "Cointelegraph"), ("beincrypto", "BeInCrypto"), ("axios", "Axios"), ("fortune", "Fortune"), ("sec", "SEC.gov"),
                                 ("federalreserve", "Federal Reserve Board"), ("cryptoast", "Cryptoast"), ("journalducoin", "Journal du Coin"))}


def url_ok(u: str) -> str:
    u = html.unescape(re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", u or "", flags=re.S)).strip()
    try:
        p = urlsplit(u)
    except ValueError:
        return ""
    return u.split("#")[0] if p.scheme in ("http", "https") and p.hostname and not re.search(r"[\s<>\"']", u) and len(u) < 900 else ""


def vague(x: dict) -> bool:
    """Article dont Google ne connaît que le jour : daté de minuit pile à l'heure de Californie (8 h, ou 7 h l'été, en temps universel). Son heure ne veut rien dire."""
    return "news.google." in x["url"] and x["t"] % DAY in (7 * HOUR, 8 * HOUR)


def parse(text: str, src: dict, now: int, keep_ms: int = 10 * DAY) -> list:
    """Articles d'un flux RSS ou Atom, ou d'un « plan des nouvelles » (sitemap) : [{id, t, title, url, src, lang, site, cite}], du plus récent au plus ancien. Lecture par
    motifs, sans analyseur XML (texte venu d'internet) ; seuls le titre, la date, le journal et le lien sont gardés, jamais l'article. src : {"name", "lang",
    "search": vrai pour une recherche, "site": site du journal}. V75 : site = site du journal ; cite = la source que l'article dit reprendre (engine/verite.py).
    Écartés : un lien qui sort du site du journal, un nom de journal connu sur un site qui n'est pas le sien, un vieil article redaté."""
    out = []
    tag = "url" if "<urlset" in (text or "")[:3000] else "(?:item|entry)"
    for block in re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}\s*>", text or "", re.S | re.I)[:200]:
        t, title = when(_tag(block, "pubDate", "published", "news:publication_date", "dc:date", "updated")), clean(_tag(block, "title", "news:title"))
        url = url_ok(_tag(block, "link", "loc"))
        if not url:
            m = re.search(r"<link\b(?![^>]*rel=[\"'](?:self|enclosure|replies)[\"'])[^>]*href=[\"']([^\"']+)[\"']", block, re.I)
            url = url_ok(m.group(1)) if m else url_ok(_tag(block, "guid"))
        if t is None or not title or not url or t > now + 15 * MIN or t < now - keep_ms:
            continue
        name, site = src["name"], ve.host(url)
        if src.get("site") and not ve.same(site, src["site"]) or ve.stale(url, t):
            continue
        if src.get("search"):                                             # une recherche donne le journal à part, et le répète au bout du titre
            name = clean(_tag(block, "source"), 60) or name
            m = re.search(r"<source\b[^>]*\burl=[\"']([^\"']+)[\"']", block, re.I)
            site = ve.host(html.unescape(m.group(1))) if m else ""
            if outlet(name) in OWN and ve.known(site)[0] != OWN[outlet(name)]:                  # « Bloomberg » sur un site qui n'est pas celui de Bloomberg
                continue
            title = re.sub(r"\s+[-–|]\s+" + re.escape(name) + r"\s*$", "", title)
            if re.fullmatch(r"[\w.-]+\.\w{2,6}|TOKENPOST", name):               # Google ne donne que l'adresse : le nom, s'il est connu
                name = ve.NICE.get(ve.known(site)[0], name)
            if JUNK.search(title) or len(re.findall(r"\w[\w'’.-]*", title)) < 3 or re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", title):      # pas un article, ou pas dans une langue lisible ici
                continue
        url = re.sub(r"[?&]+$", "", re.sub(r"([?&])&+", r"\1", re.sub(r"([?&])(?:utm_[a-z]+|ref|cmpid|srnd)=[^&]*", r"\1", url)))      # sans les marques de suivi
        about = "" if src.get("search") else clean(_tag(block, "description", "summary"), 500)       # lu pour y trouver la source citée, jamais gardé
        out.append({"id": hashlib.sha1(f"{outlet(name)}|{title.lower()}".encode()).hexdigest()[:12], "t": min(t, now), "title": title, "url": url, "src": name, "lang": src.get("lang", "en"),
                    "site": re.sub(r"^www\.", "", site), "cite": ve.cited(title, about, ve.known(site)[0])})
    return sorted(out, key=lambda x: -x["t"])


# =====================================================================================================
#  De quoi parle un titre
# =====================================================================================================
# Un titre ne change pas : ce qu'on y lit est retenu, le tri est refait chaque minute sur des milliers d'articles.
@lru_cache(maxsize=9000)
def coins(title: str) -> tuple:
    """Cryptos citées, dans l'ordre du titre."""
    shout = title.isupper()                                               # TITRE TOUT EN MAJUSCULES : « HYPE » n'y désigne pas forcément la crypto
    at = {k: min((m.start() for m in (a.search(title), None if shout else b.search(title)) if m), default=None) for k, (a, b) in _COINS.items()}
    return tuple(sorted((k for k in at if at[k] is not None), key=lambda k: at[k]))


@lru_cache(maxsize=9000)
def themes(title: str) -> tuple:
    return tuple(k for k, _, _, p in _THEMES if p.search(title))


@lru_cache(maxsize=9000)
def marks(title: str) -> str:
    """Lettres : a (avis), r (résumé), p (publicité), d (doute), c (parle de crypto)."""
    return "".join(k for k, p in (("a", OPINION), ("r", RECAP), ("p", PUB), ("d", DOUBT), ("c", CRYPTO)) if p.search(title))


def worth(title: str) -> bool:
    """Article d'une recherche à garder : il cite une crypto suivie ou un sujet connu, et ce n'est ni un avis, ni un résumé, ni une publicité."""
    return bool(coins(title) or themes(title)) and not set(marks(title)) & set("arp")


WEIGHT = {k: w for k, _, w, _ in THEMES}
STOP = set("""the and for with from that this after before into over amid will has have was were are its his her their they than then but not now new out off per via who why how what when where says said say
more most less just been being about against under between while also all any can could may might would should still first last week month year day today crypto cryptos cryptocurrency token tokens coin coins market
markets price prices news les des une dans pour par sur avec aux est son ses leur leurs que qui quoi plus moins apres avant sans sous entre vers chez mais donc car cette ces cet elle ils elles ont etait sont fait
hour hours heure heures aujourd 24 urges users user net record records sees days weeks years annees here voici passe top network reseau mise lors puis
faire nouveau nouvelle nouveaux jour jours semaine mois annee cours prix marche marches jeton jetons million millions billion billions milliard milliards dollar dollars usd""".split())
# mots français ramenés à l'anglais : un même fait se reconnaît d'une langue à l'autre
WORDS = {"quantique": "quantum", "quantiques": "quantum", "piratage": "hack", "breach": "hack", "exploit": "hack", "hacke": "hack", "detournes": "stolen", "noel": "christmas", "niveau": "upgrade", "janvier": "january", "fevrier": "february", "decembre": "december", "pirate": "hack", "pirates": "hack", "piratee": "hack", "piratees": "hack", "bourse": "exchange", "plateforme": "exchange", "hacked": "hack", "hackers": "hack", "hacker": "hack", "faille": "hack", "exploited": "hack",
         "vole": "stolen", "voles": "stolen", "derobes": "stolen", "taux": "rate", "rates": "rate", "baisse": "cut", "cuts": "cut", "banque": "bank", "achete": "buy", "buys": "buy", "bought": "buy", "acheter": "buy",
         "acquires": "buy", "vend": "sell", "sells": "sell", "sold": "sell", "plainte": "lawsuit", "sues": "lawsuit", "sued": "lawsuit", "poursuit": "lawsuit", "loi": "bill", "senat": "senate", "congres": "congress",
         "bondit": "jump", "envole": "jump", "grimpe": "jump", "jumps": "jump", "soars": "jump", "surges": "jump", "surge": "jump", "rallies": "jump", "rally": "jump", "spikes": "jump", "explose": "jump", "rises": "jump",
         "chute": "drop", "plonge": "drop", "plunges": "drop", "drops": "drop", "falls": "drop", "slides": "drop", "tumbles": "drop", "effondre": "drop", "crashes": "drop", "lance": "launch", "launches": "launch",
         "depose": "file", "files": "file", "approuve": "approve", "approves": "approve", "approved": "approve", "approval": "approve", "approvals": "approve", "approbation": "approve", "tarifs": "tariff", "suspension": "pause", "retraits": "outflow", "sorties": "outflow", "outflows": "outflow", "entrees": "inflow", "inflows": "inflow", "reserve": "reserve",
         "guerre": "war", "accord": "deal", "douane": "tariff", "tariffs": "tariff", "chomage": "unemployment", "emploi": "jobs", "etats": "states", "unis": "united", "deblocage": "unlock", "unlocks": "unlock",
         "rachat": "buyback", "buybacks": "buyback", "russie": "russia", "chine": "china", "japon": "japan", "coree": "korea", "inde": "india", "allemagne": "germany", "bresil": "brazil", "turquie": "turkey", "singapour": "singapore", "finlande": "finland", "suisse": "switzerland", "panne": "outage", "note": "note", "notes": "note"}
COIN_WORDS = {"bitcoin": "BTC", "btc": "BTC", "ethereum": "ETH", "ether": "ETH", "eth": "ETH", "solana": "SOL", "sol": "SOL", "hyperliquid": "HYPE", "hype": "HYPE", "zcash": "ZEC", "zec": "ZEC", "pumpfun": "PUMP", "pump": "PUMP"}
COMMON = 0.25                                                            # le nom d'une crypto suivie ne suffit pas à rapprocher deux articles


# une date dit quand, pas quoi : deux articles du même jour ne racontent pas la même chose pour autant
MONTHS = (r"(?:jan(?:uary|vier)?|feb(?:ruary)?|fevr?(?:ier)?|mar(?:ch|s)?|apr(?:il)?|avr(?:il)?|may|mai|june?|juin|july?|juil(?:let)?|aug(?:ust)?|aout|"
          r"sept?(?:ember|embre)?|oct(?:ober|obre)?|nov(?:ember|embre)?|dec(?:ember|embre)?)")
DATE = re.compile(rf"\b{MONTHS}\.? \d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:er)? {MONTHS}\b")


@lru_cache(maxsize=9000)
def words(title: str) -> frozenset:
    s = unicodedata.normalize("NFKD", title.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"(\d)[,\s](?=\d{3}\b)", r"\1", re.sub(r"pump[\s.]fun", "pumpfun", re.sub(r"'s\b", "", s)))
    out = set()
    for w in re.findall(r"[a-z0-9]+(?:\.\d+)?", DATE.sub(" ", s)):
        if w in STOP or re.fullmatch(r"20[2-4]\d", w) or (len(w) < 3 and not (w.isdigit() and len(w) == 2)):
            continue
        w = COIN_WORDS.get(w) or WORDS.get(w) or (w[:-2] if w.endswith(("sses", "ches", "shes", "xes")) else w[:-1] if len(w) > 3 and w[-1] == "s" and w[-2] != "s" else w)
        out.add(w if w in COINS or w[0].isdigit() else w[:7])
    return frozenset(out)


_SUM = re.compile(r"([$€£]\s?)?(\d{1,3}(?:[ ,\u202f\u00a0]\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)\s?(millions?|milliards?|billions?|mds?|bn|mn|[mb])(?![a-zà-ü])(?:\s?([$€£])|\s(?:de |d')?(dollars|euros))?", re.I)
# mots qu'une somme et un autre mot commun ne suffisent pas à rapprocher : ils disent quoi, pas qui
KINDS = set(("hack stolen buy sell inflow outflow liquida etf fund whale transfe raise funding launch drop jump lawsuit fine stake unstake buyback unlock treasur bank exchang network wallet user loss lose profit short long positio regulat politic predict crypto market "
           "safe pause paused warn warning alert confirm reveal announc plan report christm holiday overnig weekend monday tuesday wednesd thursda friday company compani firm group platfor protoco bridge vault drain drained attack custome client investo trader global major update").split())
# ce qui se répète tous les jours : deux articles sur « les ETF Bitcoin » ou « une baleine qui achète » ne parlent du même jour que si la somme est la même
ROUTINE = set("etf inflow outflow fund buy sell whale transfe liquida short long positio profit loss lose treasur market crypto".split())


@lru_cache(maxsize=9000)
def sums(title: str) -> tuple:
    """Sommes d'argent d'un titre, en unités : « 84,6 M$ détournés » -> (84600000.0,)."""
    out = []
    for m in _SUM.finditer(title.replace("’", "'")):
        if m[1] or m[4] or m[5]:
            q = re.sub(r"[ ,\u202f\u00a0](?=\d{3}(?:\D|$))", "", m[2]).replace(",", ".")
            out.append(float(q) * (1e9 if m[3][0] in "bB" or m[3].lower().startswith(("milliard", "md")) else 1e6))
    return tuple(out)


_FIG = re.compile(r"(?P<v>(?<![\w.,/:])(?<!\w-)(?:(?:US|CA?|A|HK)?[$€£¥]\s?)?(?:\d+(?:[.,]\d+)?\s?[-–]\s?)?(?P<q>\d{1,3}(?:[ ,.\u202f\u00a0]\d{3})+(?![\d])(?:\.\d+)?|\d+(?:[.,]\d+)?)\+?"
                  r"(?:\s?(?P<u>%|percent\b|pour cent\b|millions?\b|milliards?\b|billions?\b|trillions?\b|mds?\b|bn\b|mn\b|[kmbt]\b))?(?:\s?(?P<c>[$€£]|dollars?\b|euros?\b))?)(?![\w/]|:\d)", re.I)
_TIME = re.compile(r"\s?-?(?:h\b|hours?|heures?|min|days?|jours?|weeks?|semaines?|months?|mois|years?|ans?\b|[ap]\.?m\b|utc|st\b|nd\b|rd\b|th\b|er\b|e\b)", re.I)
_DAY = re.compile(DATE.pattern.replace("|dec(", "|d[ée]c(").replace("|fevr?(", "|f[ée]vr?(").replace("|aout", "|ao[uû]t"), re.I)
UNIT = {"k": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "millions": 1e6, "b": 1e9, "bn": 1e9, "md": 1e9, "mds": 1e9, "billion": 1e9, "billions": 1e9, "milliard": 1e9, "milliards": 1e9, "t": 1e12, "trillion": 1e12, "trillions": 1e12}


@lru_cache(maxsize=4000)
def figures(title: str) -> tuple:
    """Chiffres d'un titre : (début, fin, « % » ou « n », valeur). Ni les dates, ni les années, ni les durées, ni les petits nombres sans unité (« trois banques », « le G7 »)."""
    out, days = [], [m.span() for m in _DAY.finditer(title)]
    for m in _FIG.finditer(title):
        q, u, a = m["q"], (m["u"] or "").lower(), m["v"][:1]
        money = not a.isdigit() or bool(m["c"])
        if any(i < m.end() and m.start() < j for i, j in days) or not money and not u and (re.fullmatch(r"(?:19|20)\d\d", q) or _TIME.match(title, m.end())):
            continue
        q = re.sub(r"[ ,.\u202f\u00a0](?=\d{3}(?!\d))", "", q) if re.fullmatch(r"\d{1,3}(?:[ ,.\u202f\u00a0]\d{3})+(?:\.\d+)?", q) else q
        v = float(q.replace(",", ".")) * UNIT.get(u, 1)
        if v < 10 and not money and not u:
            continue
        out.append((m.start(), m.end(), "%" if u in ("%", "percent", "pour cent") else "n", v))
    return tuple(out)


def alone(h: dict, proofs: list, px: float = 0) -> list:
    """Chiffres du titre de cet article qu'aucune autre source connue ne donne (à 8 % près, ou à un point près pour un pourcentage). px : le chiffre que tes prix confirment déjà.
    Un journal qui recopie ou qui cite celui-ci ne confirme pas son chiffre."""
    F = figures(h["title"])
    if not F or ve.rank(h) == ve.OFFICIAL:
        return []
    key = lambda x: x.get("cite") or ve.voice(x)[0]
    have = [(k, v) for x in proofs if x is not h and key(x) != key(h) and x["title"].lower() != h["title"].lower() and ve.rank(x) and outlet(x["src"]) not in RELAYS for *_, k, v in figures(x["title"])]
    return [f for f in F if not (px and abs(f[3] - px) <= 0.02 * px) and not any(k == f[2] and abs(v - f[3]) <= max(0.08 * max(v, f[3]), 1.0 if k == "%" and f[3] >= 5 else 0) for k, v in have)]


SPLIT = re.compile(r"\s*;\s*|\s+\|\s+|\s+//\s+|,?\s+(?:but|mais|while|whereas|tandis que|alors que)\s+", re.I)


def stray(h: dict, proofs: list) -> bool:
    """Le titre annonce-t-il deux choses (« Bitcoin à 50 000 $ ; la Russie exempte l'USDT de TVA »), dont une que personne d'autre ne raconte ?"""
    S = [{w for w in words(s) if w not in COINS and not w[0].isdigit()} for s in SPLIT.split(h["title"])]
    if len(S) < 2 or ve.rank(h) == ve.OFFICIAL:
        return False
    W = set().union(*(words(x["title"]) for x in proofs if x is not h and ve.rank(x) and outlet(x["src"]) != outlet(h["src"])))
    return any(len(s) >= 2 and not s & W for s in S)


def veil(title: str, spots: list) -> str:
    """Le titre, ses chiffres pas confirmés remplacés par […]."""
    for i, j, *_ in sorted(spots, reverse=True):
        title = title[:i] + "[…]" + title[j:]
    return title


# =====================================================================================================
#  Réunir ce qui raconte la même chose
# =====================================================================================================
# un vol raconté de loin (hameçonnage de clients, faille corrigée, procès, affaire d'une autre année) ne prouve pas qu'une société vient d'être piratée
_AFAR = re.compile(r"\bphish|\bhameçonnage|\bscam|\barnaque|\bvulnerab|\bvulnérab|\bpatch|\bbount(?:y|ies)\b|\bformer\b|\bex-|\bfix(?:es|ed)?\b|\bcorrig|\blawsuit|\bsue[sd]?\b|\bprocès\b|\bplainte\b|\bsentenced\b|\bcondamn|\bsettle|\bcourt\b|\btribunal\b|"
                   r"\banniversa|\byears?\b|\bans\b|\bsince\b|\bdepuis\b|\blast (?:month|week)\b|\b(?:user|customer) (?:loses?|lost)\b|\b(?:users|customers|clients) (?:targeted|visés)\b|\bemploye", re.I)


def afar(x: dict) -> bool:
    y = str(time.gmtime(x["t"] / 1000).tm_year)
    return bool(_AFAR.search(x["title"])) or any(k != y for k in re.findall(r"\b20[12]\d\b", x["title"]))


def kin(x: dict, y: dict) -> int:
    """Deux articles peuvent-ils raconter le même fait ? 0 non ; 1 un seul mot commun, entre deux langues, sur la même crypto ; 2 au moins deux mots communs ; 3 la même somme en plus.
    V75 : cette règle sert deux fois, pour ranger les articles, puis pour ne garder comme preuves que ceux qui racontent vraiment le titre affiché."""
    a, b, gap, coin = words(x["title"]), words(y["title"]), abs(x["t"] - y["t"]), COINS.keys()
    both, ca, cb = a & b, a & coin, b & coin
    real, one = both - coin, ca & cb
    if not real or ca and cb and not one:                                 # deux cryptos différentes : ce n'est pas le même fait, même raconté avec les mêmes mots
        return 0
    if ("r" in marks(x["title"])) != ("r" in marks(y["title"])):          # une rétrospective ou une lettre du matin cite dix nouvelles à la fois : elle n'en confirme aucune
        return 0
    if "piratage" in themes(x["title"]) and "piratage" in themes(y["title"]) and afar(x) != afar(y):
        return 0
    if ve.other(x["title"], y["title"]):                                  # Kraken et Coinbase, la Russie et la Chine : la même phrase, mais pas la même affaire
        return 0
    name = any(not w[0].isdigit() and w not in KINDS for w in real)
    if not name and not one:                                              # « piraté » et « 40 » en commun, mais ni nom ni crypto : peut-être deux affaires
        return 0
    A, B = sums(x["title"]), sums(y["title"])
    near = lambda k: any(max(p, q) <= min(p, q) * (1 + k) for p in A for q in B)
    day = gap < 24 * HOUR and set(themes(x["title"])) & set(themes(y["title"]))
    # le même nom, le même sujet, la même somme à 8 % près, le même jour ; ou la même crypto et la même somme précise (« ETF Bitcoin », 282 millions) : le même fait, même raconté avec d'autres mots
    if day and (name and near(0.08) or one and any(not w[0].isdigit() for w in real) and near(0.015) and any(float(f"{p:.1e}") != p for p in A)):
        return 3
    # la même société, piratée le même jour : le même fait, sauf si les sommes n'ont rien à voir
    if day and "piratage" in day and not (A and B and not near(0.25)) and not afar(x) and not afar(y):
        p, q = ve.actors(x["title"]).get("société"), ve.actors(y["title"]).get("société")
        if p and p == q:
            return 3
    exact = any(re.fullmatch(r"\d{4,}", w) and not w.endswith("000") for w in real)                          # « 18 367 ETH » : un nombre pareil ne se répète pas par hasard
    if all(w[0].isdigit() or w in ROUTINE for w in real) and not exact and not (near(0.02) and sum(not w[0].isdigit() for w in real) > 1) or not name and A and B and not near(0.25):
        return 0
    return 2 if len(real) >= 2 else int(x["lang"] != y["lang"] and bool(one) and not next(iter(real))[0].isdigit() and gap < 12 * HOUR)


def group(items: list) -> list:
    """Groupes d'articles sur le même fait, du plus récent au plus ancien (date du premier article). items : articles dans n'importe quel ordre."""
    L = sorted({x["id"]: x for x in items}.values(), key=lambda x: (x["t"], x["id"]))
    W = [words(x["title"]) for x in L]
    df, n = Counter(w for s in W for w in s), len(L)
    idf = {w: COMMON if w in COINS else math.log(1 + n / c) for w, c in df.items()}
    mass = [sum(idf[w] for w in s) or 1.0 for s in W]
    where, of, G, known = defaultdict(list), {}, [], set(COINS)
    for i, x in enumerate(L):
        near = Counter()
        for w in W[i]:
            if w in COINS or df[w] > max(40, n // 8):                     # mot trop courant pour chercher par lui
                continue
            for j in where[w][:-LOOK - 1:-1]:                             # les plus récents d'abord ; le temps de calcul ne s'emballe pas un jour de folie
                if x["t"] - L[j]["t"] > JOIN_H * HOUR:
                    break
                near[j] += 1
        best, bv, sure = None, 0.0, []
        for j in sorted(near):                                            # à égalité, le plus ancien : toujours le même
            k = kin(x, L[j])
            if not k or k == 1 and df[next(w for w in W[i] & W[j] if w not in COINS)] > max(6, n // 50):      # un seul mot commun, entre deux langues : il doit être rare
                continue
            both, money, cross = W[i] & W[j], k == 3, L[j]["lang"] != x["lang"]
            real, ci, cj = [w for w in both if w not in COINS], W[i] & known, W[j] & known
            v = max(sum(idf[w] for w in both) / min(mass[i], mass[j]), SAME + 0.05 if money else 0.0)
            if v >= (CROSS if cross else LOOSE if len(real) >= 3 and ci & cj else SAME) and v > bv and x["t"] - G[of[j]][0]["t"] <= 2 * JOIN_H * HOUR:
                best, bv = j, v
            if money and x["t"] - G[of[j]][0]["t"] <= 2 * JOIN_H * HOUR:
                sure.append(j)
        if best is None:
            of[i] = len(G)
            G.append([x])
        else:
            of[i] = k = of[best]
            for j in sure:                                                # l'article relie deux groupes nés à part : ils n'en font plus qu'un, le plus ancien
                a, b = sorted((k, of[j]))
                if a != b:
                    G[a], G[b], k = sorted(G[a] + G[b], key=lambda y: (y["t"], y["id"])), [], a
                    for q, g in of.items():
                        if g == b:
                            of[q] = a
            G[k].append(x)
        for w in W[i]:
            where[w].append(i)
    return sorted((g for g in G if g), key=lambda g: (-g[0]["t"], g[0]["id"]))


# =====================================================================================================
#  Ce que le prix a fait
# =====================================================================================================
class Prix:
    """Bougies de 5 minutes d'une paire : (heures de début, clôtures)."""

    def __init__(self, t: list, c: list):
        self.t, self.c, self._u = t, c, {}

    def at(self, ms: int):
        """Dernier prix connu à `ms` : clôture de la dernière bougie finie ; None s'il y a un trou de plus de 20 minutes."""
        i = bisect_right(self.t, ms - 5 * MIN) - 1
        return self.c[i] if i >= 0 and ms - self.t[i] <= 25 * MIN else None

    def jolt(self, ms: int):
        """Mouvement d'un quart d'heure, en %, que seule une bougie de 5 minutes sur 200 dépasse depuis 7 jours : au-dessus, il se passe quelque chose. Au moins 0,6 %."""
        k = ("j", ms // HOUR)
        if k not in self._u:
            a, b = bisect_right(self.t, ms - 7 * DAY), bisect_right(self.t, ms - 5 * MIN)
            m = sorted(abs(self.c[i + 3] / self.c[i] - 1) * 100 for i in range(a, b - 3) if self.t[i + 3] - self.t[i] == 15 * MIN)
            self._u[k] = max(0.6, m[int(len(m) * 0.995)]) if len(m) >= 500 else None
        return self._u[k]

    def usual(self, ms: int):
        """Mouvement habituel d'une heure (en %) sur les 7 jours d'avant `ms` : la moyenne quadratique tirée de la médiane, peu sensible aux chocs."""
        k = ms // HOUR
        if k not in self._u:
            self._u[k] = self._usual(k * HOUR)
        return self._u[k]

    def _usual(self, ms: int):
        a, b = bisect_right(self.t, ms - 7 * DAY), bisect_right(self.t, ms - 5 * MIN)
        m = sorted(abs(self.c[i + 12] / self.c[i] - 1) * 100 for i in range(a, b - 12, 3) if self.t[i + 12] - self.t[i] == HOUR)
        return max(0.02, m[len(m) // 2] * 1.4826) if len(m) >= 100 else None


def effect(P: Prix, t: int, now: int, ref: Prix | None = None) -> dict | None:
    """Prix autour d'une publication. {"h1": mouvement en % de 10 min avant à 1 h après (ou à maintenant), "done": l'heure est finie, "before": les 3 heures
    d'avant, "near": au moment de la parution, "since": depuis la publication (None sans prix récent), "usual": mouvement habituel d'une heure, "z", "zb", "zn": ces trois mouvements en
    fois l'habitude, "calm": rien d'anormal dans les 3 heures qui précèdent la parution, "k": le mouvement à montrer, "odd": il est anormal, "path": courbe}.
    ref : le Bitcoin, retiré du mouvement d'une altcoin pour juger s'il est anormal."""
    a, u = P.at(t - BEFORE), P.usual(t)
    end = min(now, t + WINDOW)
    b, c = P.at(end), P.at(now)
    if None in (a, b, u):                                                 # c peut manquer (bourse muette depuis vingt minutes) : l'effet mesuré avant reste vrai
        return None

    def move(x, y):
        """(mouvement en %, le même sans celui du Bitcoin) entre deux instants ; None s'il manque un prix."""
        p, q = P.at(x), P.at(y)
        if not p or not q:
            return None, None
        m, r, s = (q / p - 1) * 100, ref.at(x) if ref else None, ref.at(y) if ref else None
        return m, m - (s / r - 1) * 100 if r and s else m
    h1, own = move(t - BEFORE, end)
    bef, oldown = move(t - 3 * HOUR - BEFORE, t - BEFORE)
    near, nearown = move(t - NEAR[0], min(now, t + NEAR[1]))
    _, calm = move(t - 3 * HOUR - NEAR[0], t - NEAR[0])
    z, zb, zn, zc = (round(abs(v or 0) / (u * w), 1) for v, w in ((own, 1), (oldown, math.sqrt(3)), (nearown, 1), (calm, math.sqrt(3))))      # arrondis avant d'être jugés : ce qui s'affiche est ce qui compte
    show = "h1" if z >= Z_BIG else "before" if zb >= Z_BIG else "near" if zn >= Z_BIG else "h1"
    i, j = bisect_right(P.t, t - 2 * HOUR), bisect_right(P.t, min(now, t + 4 * HOUR) - 5 * MIN)
    k = max(1, (j - i) // 36)
    return {"h1": round(h1, 2), "done": now >= t + WINDOW, "before": None if bef is None else round(bef, 2), "since": None if c is None else round((c / a - 1) * 100, 2), "usual": round(u, 2), "z": z, "zb": zb,
            "near": None if near is None else round(near, 2), "zn": zn, "calm": calm is not None and zc < Z_BIG, "k": show, "odd": max(z, zb, zn) >= Z_BIG,
            "path": [[P.t[x] + 5 * MIN, P.c[x]] for x in range(i, j, k)]}


# =====================================================================================================
#  La nouvelle telle qu'elle s'affiche
# =====================================================================================================
def level(g: dict) -> int:
    """3 majeure, 2 importante, 1 ordinaire, 0 à part (avis, prévision de prix, résumé, article sponsorisé). Majeure : un mouvement anormal du prix, ou un sujet
    grave (piratage, retrait, Fed) repris par cinq journaux. Un mouvement anormal seul ne suffit pas : il peut tomber là par hasard. Pour un article seul, il ne
    compte que s'il part au moment de la parution, après trois heures calmes : sinon, l'article a juste paru pendant que le prix bougeait déjà."""
    if g["kind"] != "info":
        return 0
    m, n = g.get("move") or {}, g["n"]
    z = max(m.get("z") or 0.0, m.get("zb") or 0.0, m.get("zn") or 0.0) if n >= 2 or (m.get("zn") or 0.0) >= Z_BIG and m.get("calm") else 0.0
    s = (n >= 2) + (n >= 3) + (n >= 5) + (n >= 8) + g["weight"] + (z >= Z_BIG) * 2 + (z >= Z_HUGE) - g["doubt"]
    if s >= 5 and (z >= Z_BIG or n >= 5 and g["weight"] >= 3):
        return 3
    return 2 if s >= 4 or s >= 3 and n >= 3 else 1


def story(items: list, prices: dict, now: int, trust=(), denial: dict | None = None, known=()) -> dict:
    """Un groupe d'articles -> la nouvelle affichée. prices : {crypto: Prix}. Le titre français passe devant s'il y en a un. denial : l'article qui la dément.
    known : identifiants des articles qui prouvent une nouvelle déjà montrée."""
    L, real = sorted(items, key=lambda x: (x["t"], x["id"])), prices
    C, M = Counter(c for x in L for c in coins(x["title"])), [marks(x["title"]) for x in L]                 # jamais un ensemble : son ordre change à chaque démarrage
    cs = [c for c, k in C.most_common() if k * 2 >= len(L) or k >= 3]
    T = Counter(k for x in L for k in themes(x["title"]))
    th = sorted((k for k, v in T.items() if v * 3 >= len(L) and (v > 1 or len(L) < 3)), key=lambda k: (-WEIGHT[k], -T[k]))
    op, rc, ad, doubt, crypto = (sum(k in m for m in M) for k in "arpdc")
    own = [x for x in L if outlet(x["src"]) not in RELAYS]
    copied = not own                                                      # rien que des sites qui recopient : un doute de plus
    own = own or L[:1]
    outs = list({outlet(x["src"]): x["src"] for x in reversed(own)}.values())[::-1]
    n = min(len(outs), len({x["title"].lower() for x in own}))                 # un même titre recopié ne compte qu'une fois
    good = [x for x in own if not set(marks(x["title"])) & set("ar") and not (denial and ve.denies(x["title"]))]
    head = next((x for x in good if x["lang"] == "fr"), None) or next((x for x in good if outlet(x["src"]) in trust), None) or (good or L)[0]
    # heure de la nouvelle : celle du premier article qui n'est pas une copie et dont l'heure est connue ; aucune heure connue : ni effet mesuré, ni alerte
    sure = [x for x in own if not vague(x)] or [x for x in L if not vague(x)]
    t0, main = (sure or L)[0]["t"], cs[0] if cs else None
    if not sure:
        prices = {}
    if len(cs) > 1:                                                       # plusieurs cryptos : celle qui a le plus bougé porte l'effet
        E = {c: effect(prices[c], t0, now, prices.get("BTC") if c != "BTC" else None) for c in cs if c in prices}
        main = max((c for c in E if E[c]), key=lambda c: max(E[c]["z"], E[c]["zb"], E[c]["zn"]), default=main)
    eco = any(k in ("fed", "eco", "geo") for k in th)
    wide = not cs and not eco and any(WEIGHT[k] >= 2 for k in th) and crypto * 2 >= len(L)      # tout le marché crypto : jugée sur le Bitcoin
    p = main or ("BTC" if eco or wide else None)
    mv = effect(prices[p], t0, now, prices.get("BTC") if p != "BTC" else None) if p in prices else None
    g = {"id": L[0]["id"], "ids": {x["id"] for x in L}, "t": t0, "vague": not sure, "at": None if vague(head) else head["t"], "last": L[-1]["t"], "title": head["title"], "url": head["url"], "src": head["src"], "lang": head["lang"], "coins": cs, "themes": th, "theme": THEME_NAME[th[0]] if th else "",
         "weight": max((WEIGHT[k] for k in th), default=0), "n": n, "wide": wide, "outlets": outs[:12], "kind": "pub" if ad * 2 > len(L) else "avis" if op * 2 > len(L) else "resume" if rc * 2 > len(L) else "info",
         "doubt": int(doubt * 2 > len(L)) + copied, "on": p, "move": mv, "more": [{"t": x["t"], "at": None if vague(x) else x["t"], "title": x["title"], "url": x["url"], "src": x["src"], "lang": x["lang"]} for x in L if x is not head][:12]}
    g["level"] = level(g)
    # V75 : ne prouvent un titre que les articles qui racontent ce titre-là et l'affirment : ni ceux arrivés dans le groupe par ricochet, ni une question, ni un conditionnel. Le titre affiché est le mieux prouvé du groupe : vérifié, affirmatif
    # (ni question, ni conditionnel, ni deux nouvelles en une dont une seule est recoupée), et dont chaque chiffre est donné par une autre source. S'il en reste un que personne d'autre ne donne, il est remplacé par […].
    said = lambda h: [x for x in L if x is h or "d" not in marks(x["title"]) and not ve.against(h["title"], x["title"]) and kin(h, x)]

    def judge(h):
        P = said(h)
        w = ve.verdict(P, th, real if sure else {}, now, tuple(cs), h["title"], doubt * 2 > len(L), denial, who(cs[0]) if len(cs) == 1 else "", h["id"] in known)
        if w["s"] == "ok":                                                # un journal connu écrit le contraire : il faut deux fois plus de sources, et une de plus
            O = [x for x in L if x not in P and ve.against(h["title"], x["title"]) in ve.HARD and kin(h, x) >= 2 and -6 * HOUR <= x["t"] - h["t"] < ve.DENY_H * HOUR]      # paru bien avant : le fait a changé depuis, il n'est pas contredit
            no = {k: r for k, r in ve.roots(O).items() if k not in ve.roots(P)}
            if no and w["n"] < 2 * len(no) + 1:
                x = next(x for x in O if (x.get("cite") or ve.voice(x)[0]) in no)
                return {**w, "s": "one", "label": ve.LABEL["one"], "why": f"{x['src']} écrit le contraire : « {x['title'][:140]} »."}
        return w
    # plus petit = meilleur titre : montrable (vérifié, affirmatif, d'un seul fait) ; d'un journal connu ; sans chiffre isolé
    fit = lambda h, v: v["s"] in ve.SURE and "d" not in marks(h["title"]) and not stray(h, said(h))
    flaws = lambda h, v: (False, not ve.rank(h), len(alone(h, said(h), v.get("px", 0)))) if fit(h, v) else (True, v["s"] != "held", 0)
    v = judge(head)
    best, ideal = flaws(head, v), (False, False, 0)
    if len(L) > 1 and v["s"] not in ("den", "con") and best != ideal:
        for x in sorted((x for x in good if x is not head), key=lambda x: (x["lang"] != "fr", outlet(x["src"]) not in trust, x["t"], x["id"]))[:16]:
            w = judge(x)
            k = flaws(x, w)
            if k < best:
                head, v, best = x, w, k
            if best == ideal:
                break
    if best[0] and v["s"] in ve.SURE:
        v = {**v, "s": "one", "label": ve.LABEL["one"], "why": "Titre au conditionnel, en forme de question, ou qui mélange deux nouvelles dont une seule est recoupée : rien d'établi."}
    g["truth"], g["sure"], P = v, v["s"] in ve.SURE, said(head)
    g["proofs"] = [x["id"] for x in P]
    clear = lambda x: veil(x["title"], alone(x, P, v.get("px", 0) if x is head else 0)) if g["sure"] else x["title"]
    g.update(title=clear(head), url=head["url"], src=head["src"], lang=head["lang"], at=None if vague(head) else head["t"],
             more=[{"t": x["t"], "at": None if vague(x) else x["t"], "title": clear(x), "url": x["url"], "src": x["src"], "lang": x["lang"]} for x in (P if g["sure"] else L) if x is not head][:12])
    if g["sure"]:                                                         # à l'écran, « et 3 autres » ne compte que les journaux qui racontent ce titre
        Q = [x for x in P if x in own] or [head]
        g["n"] = max(1, min(len({outlet(x["src"]) for x in Q}), len({x["title"].lower() for x in Q})))
    if g["title"] != head["title"]:
        v["why"] += f" […] : un chiffre que seul {head['src']} donne pour l'instant."
    return g


def rejoin(groups: list, proven: list) -> list:
    """Le rangement change à chaque article neuf, et peut séparer deux articles déjà reconnus comme racontant le même fait : ils restent ensemble. proven : listes d'identifiants, une par nouvelle déjà vérifiée."""
    G, at = [list(g) for g in groups], {x["id"]: i for i, g in enumerate(groups) for x in g}
    for ids in proven:
        C = Counter(at[i] for i in ids if i in at)
        if len(C) < 2:
            continue
        to = max(C, key=lambda i: (C[i], -i))
        for i in ids:
            if at.get(i, to) != to:
                j = at[i]
                G[to] = sorted(G[to] + [x for x in G[j] if x["id"] == i], key=lambda x: (x["t"], x["id"]))
                G[j] = [x for x in G[j] if x["id"] != i]
                at[i] = to
    return sorted((g for g in G if g), key=lambda g: (-g[0]["t"], g[0]["id"]))


def stories(groups: list, prices: dict, now: int, trust=(), known=()) -> list:
    """Toutes les nouvelles, chacune avec son statut de vérité : un démenti peut être paru à part, dans un autre groupe."""
    D = ve.denials(groups, words, coins, themes)
    return [story(g, prices, now, trust, D.get(i), known) for i, g in enumerate(groups)]


def macro(g: dict) -> bool:
    return not g["coins"] and any(k in ("fed", "eco", "geo") for k in g["themes"])


def sense(g: dict, sym: str) -> int:
    """Côté de la nouvelle pour cette crypto, seulement quand il est net : +1 (le prix a nettement monté autour), -1 (baissé, ou piratage, retrait), 0 sinon."""
    m = g.get("move") or {}
    if g.get("on") == sym and m.get("odd"):
        return 1 if m[m["k"]] > 0 else -1
    return -1 if sym in g["coins"] and any(k in BAD for k in g["themes"]) else 0


def about(g: dict, sym: str) -> bool:
    """La nouvelle concerne-t-elle cette crypto ? La Fed, l'économie et ce qui touche tout le marché crypto comptent pour le Bitcoin dès qu'elles sont importantes ; pour les autres cryptos, elles et
    les nouvelles du Bitcoin comptent quand elles sont majeures."""
    return sym in g["coins"] or (g["level"] >= (2 if sym == "BTC" else 3) and (macro(g) or g["wide"] or g["level"] >= 3 and "BTC" in g["coins"]))
