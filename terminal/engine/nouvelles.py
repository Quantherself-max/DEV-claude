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
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from urllib.parse import urlsplit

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
                     r"objectif (?:de|à) [\d.,]+|\bfigure chartiste|\bshould (?:you|i|investors?)\b|\bis it (?:a|time to) buy\b|\bbetter buy\b|\bbe worth\b|\bhow (?:high|low|much) (?:can|could|must|will)\b|"
                     r"\bis \$[\d.,]+k? next\b|\bheaded (?:now|next)\b|\bprice outlook\b|^(?:prévision|prédiction)|\bfaut-il (?:acheter|vendre)|\boù acheter\b|\bmillionaire", re.I)
RECAP = re.compile(r"\bweek in review\b|\bmarché crypto du \d|\b(?:weekly|daily|morning|evening) (?:recap|round-?up|wrap|digest|minute|brief)|\b(?:asian|european|american) wrap\b|^crypto today\b|\bcryptos? today:|^key facts\b|^datos clave\b|\bwhat happened\b|"
                   r"\bbiggest stories\b|, and more$|\bthe year in\b|\bbest[- ]performing\b|\brésumé (?:crypto|du jour|de la semaine)|ce qui s.est passé|\bla semaine en revue\b|\bcryptos qui montent\b", re.I)
# pages que les moteurs de recherche rangent avec l'actualité sans en être : cours en direct, convertisseurs, codes de parrainage
JUNK = re.compile(r"live (?:exchange )?rate|\blive (?:price|chart)|\bprice (?:today|live|history|charts?)\b|\bprice, .{0,40}\bcharts?\b|\bprix .{0,40}aujourd.hui|\b(?:prix|cours) en direct\b|^prix d[eu]\b|^conver(?:t|tir|sion)\b|"
                  r"\breferral code|\bprices by market cap\b|\bmarché en direct\b|\bcode (?:de )?parrainage|\bcode promo\b|\bnetflow:|\bconverter\b|\bconvertisseur\b|\bprice range on\b|\bprice (?:at|on) .{0,20}\d ?[ap]m\b|\bprediction market$|\w-?\.\.\.$", re.I)
CRYPTO = re.compile(r"crypto|coinbase|binance|kraken|bybit|\bokx\b|stablecoin|blockchain|\bdefi\b|\btokens?\b|\bjetons?\b|\busd[tc]\b|\btether\b|\bcircle\b|\bblackrock\b|\baltcoins?\b", re.I)
# sites qui recopient surtout les articles des autres : ils ne comptent pas comme un journal de plus
RELAYS = {"tradingview", "cryptonewsnet", "cryptorank", "coinmarketcap", "pluang", "kucoin", "moomoo", "biggofinance", "yahoofinance", "yahoofinancefrance", "yahoofinancecanada", "yahoo", "msn", "weex", "mexc", "binance",
          "bybit", "bitget", "robinhood", "gate", "howllink", "bingx", "investingcomfrance", "coinbase"}
PUB = re.compile(r"\bpre-?sale\b|\bprévente\b|\bsponsor|press release|communiqué de presse|\bcasinos?\b|\bbonus\b|\bpromo\b|\bbest (?:crypto|altcoin|meme|wallet|coins?)|\bmeilleure?s? (?:crypto|altcoin|plateforme|wallet|memecoin)|"
                 r"^(?:the )?top \d{1,2}\b|\btop \d{1,2} (?:altcoins?|cryptos?|coins?|memecoins?|tokens?) (?:to|for|à|pour)\b|(?<![\d.,])\d{2,}x\b|\bhow to buy\b|\bcomment acheter\b|\bgiveaway\b|\bparis sportifs?\b|\bcloud mining\b", re.I)
DOUBT = re.compile(r"\b(?:could|may|might|rumou?r|reportedly|pourrait|rumeur)\b|\?\s*$", re.I)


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
    """Articles d'un flux RSS ou Atom : [{id, t, title, url, src, lang}], du plus récent au plus ancien. Lecture par motifs, sans analyseur XML (texte venu
    d'internet) ; seuls le titre, la date, le journal et le lien sont gardés, jamais l'article. src : {"name", "lang", "search": vrai pour une recherche}."""
    out = []
    for block in re.findall(r"<(?:item|entry)\b[^>]*>(.*?)</(?:item|entry)\s*>", text or "", re.S | re.I)[:200]:
        t, title = when(_tag(block, "pubDate", "published", "dc:date", "updated")), clean(_tag(block, "title"))
        url = url_ok(_tag(block, "link"))
        if not url:
            m = re.search(r"<link\b(?![^>]*rel=[\"'](?:self|enclosure|replies)[\"'])[^>]*href=[\"']([^\"']+)[\"']", block, re.I)
            url = url_ok(m.group(1)) if m else url_ok(_tag(block, "guid"))
        if t is None or not title or not url or t > now + 15 * MIN or t < now - keep_ms:
            continue
        name = src["name"]
        if src.get("search"):                                             # une recherche donne le journal à part, et le répète au bout du titre
            name = clean(_tag(block, "source"), 60) or name
            title = re.sub(r"\s+[-–|]\s+" + re.escape(name) + r"\s*$", "", title)
            if JUNK.search(title) or len(title.split()) < 3 or re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", title):      # pas un article, ou pas dans une langue lisible ici
                continue
        url = re.sub(r"[?&]+$", "", re.sub(r"([?&])&+", r"\1", re.sub(r"([?&])(?:utm_[a-z]+|ref|cmpid|srnd)=[^&]*", r"\1", url)))      # sans les marques de suivi
        out.append({"id": hashlib.sha1(f"{outlet(name)}|{title.lower()}".encode()).hexdigest()[:12], "t": min(t, now), "title": title, "url": url, "src": name, "lang": src.get("lang", "en")})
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
         "depose": "file", "files": "file", "approuve": "approve", "approves": "approve", "retraits": "outflow", "sorties": "outflow", "outflows": "outflow", "entrees": "inflow", "inflows": "inflow", "reserve": "reserve",
         "guerre": "war", "accord": "deal", "douane": "tariff", "tariffs": "tariff", "chomage": "unemployment", "emploi": "jobs", "etats": "states", "unis": "united", "deblocage": "unlock", "unlocks": "unlock",
         "rachat": "buyback", "buybacks": "buyback", "panne": "outage", "note": "note", "notes": "note"}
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


# =====================================================================================================
#  Réunir ce qui raconte la même chose
# =====================================================================================================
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
        best, bv = None, 0.0
        for j in sorted(near):                                            # à égalité, le plus ancien : toujours le même
            both = W[i] & W[j]
            real = [w for w in both if w not in COINS]
            cross, ci, cj = L[j]["lang"] != x["lang"], W[i] & known, W[j] & known
            if ci and cj and not ci & cj:                                 # deux cryptos différentes : ce n'est pas le même fait, même raconté avec les mêmes mots
                continue
            if len(real) < 2 and not (cross and real and ci & cj and not real[0][0].isdigit() and x["t"] - L[j]["t"] < 12 * HOUR and df[real[0]] <= max(6, n // 50)):
                continue
            v = sum(idf[w] for w in both) / min(mass[i], mass[j])
            if v >= (CROSS if cross else LOOSE if len(real) >= 3 and ci & cj else SAME) and v > bv and x["t"] - G[of[j]][0]["t"] <= 2 * JOIN_H * HOUR:
                best, bv = j, v
        if best is None:
            of[i] = len(G)
            G.append([x])
        else:
            of[i] = of[best]
            G[of[i]].append(x)
        for w in W[i]:
            where[w].append(i)
    return sorted(G, key=lambda g: (-g[0]["t"], g[0]["id"]))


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


def story(items: list, prices: dict, now: int, trust=()) -> dict:
    """Un groupe d'articles -> la nouvelle affichée. prices : {crypto: Prix}. Le titre français passe devant s'il y en a un."""
    L = sorted(items, key=lambda x: (x["t"], x["id"]))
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
    good = [x for x in own if not set(marks(x["title"])) & set("ar")]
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
    return g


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
