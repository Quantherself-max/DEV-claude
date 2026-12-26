"""V75 · Vérité : une nouvelle n'est montrée (page Actualité, idées, Telegram) qu'une fois vérifiée. Calcul pur.

Quatre fausses nouvelles ont fixé les règles :
  - 13 septembre 2021 : un faux communiqué annonce que Walmart accepte le Litecoin ; de grands journaux le reprennent. +30 %, puis tout est rendu ;
  - 16 octobre 2023 : Cointelegraph annonce l'ETF de BlackRock, d'autres journaux le répètent. Le Bitcoin prend 2 000 $, puis les rend. Les démentis paraissent en
    une quarantaine de minutes ;
  - 9 janvier 2024 : le compte X de la SEC, piraté, annonce les ETF. Démenti en un quart d'heure : un réseau social, même officiel, ne prouve rien ;
  - 7 avril 2025 : CNBC puis Reuters reprennent la même rumeur sur les droits de douane. Démenti en 25 minutes : le nombre de journaux ne prouve rien s'ils
    ont tous la même source.

Une nouvelle est donc vérifiée si, au choix :
  - l'organisme concerné l'a publiée sur son propre site (la Fed, la SEC, une fondation) ;
  - deux sources indépendantes la donnent, dont une rédaction reconnue. Un journal qui en cite un autre ne compte pas. Une annonce sensible (piratage, justice,
    Fed, ETF, politique…) attend en plus une heure sans démenti, un partenariat ou un rachat deux heures ;
  - une rédaction reconnue est reprise par deux autres journaux connus, ou quatre journaux connus la donnent chacun de leur côté, sans démenti pendant deux heures.
Un démenti, un journal connu qui écrit le contraire, ou tes prix qui ne montrent pas ce que dit le titre la retirent aussitôt. Dans le doute, elle reste dehors : c'est voulu."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from urllib.parse import urlsplit

MIN, HOUR, DAY = 60_000, 3_600_000, 86_400_000
HOLD = HOUR                                       # mise à l'épreuve d'une annonce sensible : les démentis de 2023, 2024 et 2025 sont parus en 15 à 40 minutes
LONG = 2 * HOUR                                   # partenariat, rachat, ou une seule source reprise partout : deux heures sans démenti
DENY_H = 48                                       # un démenti vise une nouvelle parue depuis moins de 48 heures
FRAGILE = {"piratage", "retrait", "fed", "eco", "etf", "justice", "geo", "cotation"}
DEAL = re.compile(r"\bpartner(?:s|ed|ship)?\b|\bto (?:accept|integrate|adopt|acquire|buy)\b|\b(?:accept|integrate|adopt|acquire)s\b|\bacquisition\b|\bmerger\b|\bpartenariat\b|\b(?:accepte|intègre|adopte|rachète|acquiert)\b|\bfusionn", re.I)

# ---------- qui parle ? ----------
OFFICIAL, PRESS, KNOWN = 3, 2, 1                  # l'organisme lui-même ; rédaction reconnue ; journal connu, qui reprend souvent les autres ; 0 : inconnu
# site -> (clé, rang). Deux sites du même groupe ont la même clé : ils ne se confirment pas l'un l'autre.
SITES: dict = {}
for _rank, _list in ((OFFICIAL, """federalreserve.gov sec.gov cftc.gov treasury.gov whitehouse.gov justice.gov bls.gov bea.gov europa.eu ecb.europa.eu ethereum.org electriccoin.co zfnd.org z.cash
                         solana.com hyperliquid.xyz hyperfoundation.org bitcoincore.org anthropic.com"""),
                     (PRESS, """bloomberg.com reuters.com apnews.com afp.com ft.com cnbc.com nytimes.com washingtonpost.com bbc.com=bbc bbc.co.uk=bbc theguardian.com economist.com axios.com
                         wsj.com=dowjones barrons.com=dowjones marketwatch.com=dowjones politico.com=politico politico.eu=politico npr.org cnn.com cbsnews.com nbcnews.com foxbusiness.com=fox foxnews.com=fox
                         fortune.com techcrunch.com wired.com arstechnica.com bleepingcomputer.com semafor.com nikkei.com scmp.com businessinsider.com coindesk.com theblock.co decrypt.co dlnews.com
                         blockworks.co=blockworks blockworks.com=blockworks thedefiant.io protos.com unchainedcrypto.com bitcoinmagazine.com lesechos.fr lemonde.fr lefigaro.fr latribune.fr bfmtv.com
                         capital.fr franceinfo.fr leparisien.fr france24.com rfi.fr agefi.fr thebigwhale.io cryptoast.fr journalducoin.com"""),
                     (KNOWN, """cointelegraph.com beincrypto.com crypto.news cryptobriefing.com cryptoslate.com bitcoin.com cryptopolitan.com cryptopotato.com newsbtc.com bitcoinist.com u.today
                         ambcrypto.com coinpedia.org cointribune.com cryptoactu.com actucrypto.info coinacademy.fr journaldutoken.com financefeeds.com financemagnates.com fxstreet.com investinglive.com
                         benzinga.com investing.com forbes.com coinspeaker.com coingape.com dailyhodl.com cryptonews.com coinjournal.net blockonomi.com thestreet.com seekingalpha.com economictimes.com
                         thecoinrepublic.com coinpaper.com incrypted.com tokenpost.com fool.com 247wallst.com""")):
    for _x in _list.split():
        _site, _, _key = _x.partition("=")
        SITES[_site] = (_key or _site.rsplit(".", 1)[0], _rank)
RANK = {k: r for k, r in SITES.values()}
_TWO = {"co", "com", "org", "gov", "net", "ac", "go"}


@lru_cache(maxsize=4000)
def base(host: str) -> str:
    """« fr.beincrypto.com » -> « beincrypto.com » ; « news.bbc.co.uk » -> « bbc.co.uk »."""
    p = [x for x in (host or "").lower().split(".") if x]
    return ".".join(p[-3:] if len(p) > 2 and len(p[-1]) == 2 and p[-2] in _TWO else p[-2:])


def host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def known(site: str) -> tuple:
    """(clé, rang) d'un site ; un site inconnu est sa propre clé, au rang 0. Le nom complet passe d'abord : « ecb.europa.eu » n'est pas tout « europa.eu »."""
    b = base(site)
    return SITES.get(site) or SITES.get(b) or (b or "?", 0)


def same(a: str, b: str) -> bool:
    """Deux adresses du même journal : « bbc.co.uk » et « bbc.com »."""
    return base(a) == base(b) or known(a)[1] > 0 and known(a)[0] == known(b)[0]


# noms sous lesquels un journal est cité par les autres
NAMES = {"bloomberg": r"Bloomberg(?: News| Law| Intelligence)?", "reuters": r"Reuters", "apnews": r"Associated Press|(?<![\w.])AP(?![\w.])", "afp": r"AFP", "dowjones": r"(?:The )?Wall Street Journal|WSJ|Barron's|MarketWatch",
         "ft": r"(?:The )?Financial Times", "cnbc": r"CNBC", "nytimes": r"(?:The )?New York Times", "washingtonpost": r"(?:The )?Washington Post", "axios": r"Axios", "politico": r"Politico", "fox": r"Fox (?:Business|News)",
         "cnn": r"CNN", "fortune": r"Fortune", "semafor": r"Semafor", "nikkei": r"Nikkei", "businessinsider": r"Business Insider", "coindesk": r"CoinDesk", "theblock": r"The Block", "decrypt": r"Decrypt",
         "dlnews": r"DL News", "blockworks": r"Blockworks", "thedefiant": r"The Defiant", "cointelegraph": r"Cointelegraph", "beincrypto": r"BeInCrypto", "economist": r"The Economist", "lesechos": r"Les [ÉE]chos",
         "lemonde": r"Le Monde", "thebigwhale": r"The Big Whale", "cryptoast": r"Cryptoast", "journalducoin": r"Journal du Coin", "benzinga": r"Benzinga"}
_ANY = "|".join(f"(?P<{k}>{v})" for k, v in NAMES.items())
_CITED = [re.compile(p) for p in (
    rf"(?i:\b(?:according to|report(?:ed)? (?:by|from)|first reported by|citing|cites|as cited by|via|per|told|tells|selon|d'après|rapporté par|citant|confié à|indiqué à|déclaré à|repris de)) (?i:(?:an? |the |un |une |le |l')?(?:(?:report|story|article|interview|rapport|enquête|article) (?:by|from|in|with|de|du|d') )?)(?:{_ANY})\b",
    rf"\b(?:{_ANY})(?i:'s)? (?i:reports?|reported|has reported|had reported|rapporte|a rapporté|révèle|a révélé|affirme)\b",
    rf"[-–—|:(]\s*(?:{_ANY})\)?\s*$", rf"^(?:{_ANY})\s*:")]
SOCIAL = re.compile(r"\b(?:in|on|via|from|dans|sur|depuis) (?:an? |the |its |his |her |their |un |une |le |la |son |sa )?(?:now[- ]deleted |official |brief |recent |social[- ]media )*(?:x |twitter )?(?:post|tweet|thread|posts|tweets|publication)\b|"
                    r"\b(?i:on|via|sur) (?:X|Twitter|Telegram|Truth Social|Discord)\b|\bX (?:account|post|thread)\b|\b(?:tweeted|tweets that|a tweeté)\b|\bcompte (?:X|Twitter)\b")


# article écrit et payé par la société dont il parle, même sur le site d'un grand journal : son adresse, son titre ou son résumé le disent
_PAID = re.compile(r"/(?:press-?releases?|pressreleases?|sponsored(?:-\w+)*|partner-?content|paid(?:-\w+)+|advertorials?|branded?-?(?:content|voice)|chainwire|publi-?redactionnels?|communiques?(?:-de-presse)?|contenus?-sponsorises?|promoted)(?:/|$)", re.I)
_WIRE = re.compile(r"^\W*(?:(?:paid |sponsored )?press release|communiqué(?: de presse)?|sponsored(?: (?:post|content))?|sponsorisé|publi-?rédactionnel|PR)\s*[\]):|–-]|[\[(](?:press release|communiqué(?: de presse)?|sponsored|sponsorisé|PR)[\])]|"
                   r"\b(?:PR ?Newswire|GLOBE ?NEWSWIRE|Business ?Wire|Chainwire|ACCESS(?:WIRE| Newswire)|EIN Presswire)\b|\b(?:paid|sponsored) (?:press release|post|article)\b|\bsponsored content\b|\b(?:article|contenu) sponsorisé\b", re.I)


def cited(title: str, summary: str = "", me: str = "") -> str:
    """Source que l'article cite : la clé d'un journal, « x » pour un réseau social, « pr » pour un communiqué payé, ou rien. me : clé du journal qui écrit (il ne se cite pas lui-même)."""
    if _WIRE.search(title or "") or _WIRE.search(summary or ""):
        return "pr"
    for s in (title or "", summary or ""):
        s = s.replace("’", "'")
        for p in _CITED:
            m = p.search(s)
            k = m and next((k for k, v in m.groupdict().items() if v), "")
            if k and k != me:
                return k
    return "x" if any(SOCIAL.search((s or "").replace("’", "'")) for s in (title, summary)) else ""


_URL_DAY = re.compile(r"/(20[0-3]\d)[/-](0[1-9]|1[0-2])(?:[/-](0[1-9]|[12]\d|3[01]))?(?=[/-])|[-/](20[0-3]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?=/|$|\.)")


def stale(url: str, t: int) -> bool:
    """Vieil article remis au goût du jour : son adresse porte une date bien antérieure à la parution annoncée."""
    from datetime import datetime, timezone
    m = _URL_DAY.search(urlsplit(url).path + "/") if url else None
    if not m:
        return False
    y, mo, d = (m[1], m[2], m[3]) if m[1] else (m[4], m[5], m[6])
    try:
        w = datetime(int(y), int(mo), int(d or 28), tzinfo=timezone.utc).timestamp() * 1000
    except ValueError:
        return False
    return t - w > (5 if d else 12) * DAY


# ---------- démentis ----------
# « denies » seul ne suffit pas : un juge qui rejette une demande ne dément rien ; « fake » non plus : un faux bot est une arnaque, pas un démenti.
_SAID = r"(?:\w+[- ]){0,4}?(?:reports?|posts?|tweets?|news|headlines?|rumou?rs?|claims?|stor(?:y|ies)|announcements?|approvals?|information|allegations?|statement)"
DENY = re.compile(rf"\b(?:fake|false|bogus|erroneous|inaccurate|unfounded|baseless|debunked)\b {_SAID}\b|\b(?:den(?:y|ies|ied|ying)|dismiss(?:es|ed)?|refut(?:es?|ed|ing)|debunk(?:s|ed|ing)?|reject(?:s|ed)?|disput(?:es?|ed)|push(?:es|ed) back on|disavow(?:s|ed)?) {_SAID}\b|"
                  rf"\bden(?:y|ies|ied) (?:being|having|any|that|it|he|she|(?:\w+[- ]){{0,3}}?(?:hack|breach|exploit|involvement|links?|ties|wrongdoing|merger|plans?|partnership|delisting|insolvency|bankruptcy)\b)|"
                  r"\bden(?:y|ies|ied) (?=\w)|\bnie(?:nt)? (?!pas\b)(?=\w)|\bréfut(?:e|ent|é)\b|\bretracts?\b|\bretracted\b|\bretraction\b|\bhoax\b|\b(?:is|are|was|were) (?:fake|false|not true|untrue)\b|\bnot true\b|\bfake news\b|"
                  r"\baccount (?:was |has been |is )?(?:hacked|compromised)\b|\b(?:hacked|compromised) (?:\w+ )?(?:x |twitter )?account\b|\bha(?:s|ve) not (?:yet )?(?:been )?(?:approved|granted|decided)\b|\bnot yet approved\b|\bstill under (?:\w+ ){0,2}review\b|"
                  r"\bdément(?:i|is|ie|ent|it)?\b|\bfausse?s? (?:annonce|information|nouvelle|rumeur|déclaration)s?\b|\bfaux (?:tweet|message|communiqué|post)s?\b|\bn'a pas (?:encore )?(?:approuvé|validé)|\bcompte .{0,20}pirat[ée]\b|\brumeurs? infondée", re.I)
_NOT = re.compile(r"\b(?:den(?:y|ies|ied)|reject(?:s|ed)?|dismiss(?:es|ed)?) (?!(?:\w+[- ]){0,3}?(?:reports?|rumou?rs?|claims?|stor(?:y|ies))\b)(?:\w+[- ]){0,5}?(?:motion|request|bail|appeal|application|petition|bid|lawsuit|case|charges?|licen[sc]e|charter|order|etfs?|listing|entry|access|visa|permit|exemption|relief|injunction|parole|clemency|extension|refund|stay|dismissal|funding|loan|coverage)\b|"
                  r"\b(?:is|are|was|were|been|be) denied\b|\b(?:judges?|courts?|juges?|tribunal|panel|lawmakers|regulators?) (?:\w+ ){0,3}?(?:den(?:y|ies|ied)|reject(?:s|ed)?|dismiss(?:es|ed)?|rejette)\b|\b(?:SEC|CFTC|DOJ|senate|regulators?) (?:den(?:y|ies|ied)|reject(?:s|ed)?) (?!(?:\w+[- ]){0,3}?(?:reports?|rumou?rs?|claims?|stor)\w*)(?:\w+[- ]){0,3}?(?:plans?|merger|delisting|bankruptcy|partnership)\b", re.I)
_DWORDS = {"fake", "false", "bogus", "deny", "denie", "denied", "dismiss", "refute", "debunk", "report", "post", "tweet", "rumor", "rumors", "claim", "account", "hack", "comprom", "retract", "hoax", "story", "fausse", "faux", "dementi",
           "dement", "reject", "twitter", "annonce", "informa", "announc", "stateme", "true", "alleged", "allegat", "headlin", "white", "house", "compte"}


@lru_cache(maxsize=9000)
def denies(title: str) -> bool:
    s = title.replace("’", "'")
    return bool(DENY.search(s)) and not _NOT.search(s)


def denials(groups: list, words, coins, themes) -> dict:
    """{rang du groupe: démenti (article)}. Un démenti vise la nouvelle, déjà parue, dont il reprend les mots : deux mots propres au moins, hors ceux du démenti
    lui-même ; ou un seul avec la même crypto et le même sujet si la nouvelle a moins de six heures (la plus récente seulement). Seul un journal connu, ou l'organisme, compte."""
    out: dict = {}
    first = [next((x for x in g if not denies(x["title"])), None) for g in groups]
    L = sorted((x for g in groups for x in g if denies(x["title"]) and rank(x) >= KNOWN), key=lambda x: (x["t"], x["id"]))
    if not L:
        return out
    W = [set().union(*(words(x["title"]) for x in g if not denies(x["title"]))) if f else set() for g, f in zip(groups, first)]
    for d in L:
        cs, dw = set(coins(d["title"])), {w for w in words(d["title"]) if w not in _DWORDS}
        real, th, loose = {w for w in dw if w not in cs and not w.isupper()}, set(themes(d["title"])), None
        for i, f in enumerate(first):
            if f is None or f["id"] == d["id"] or not 0 <= d["t"] - f["t"] <= DENY_H * HOUR:
                continue
            gc = {c for x in groups[i] for c in coins(x["title"])}
            if cs and gc and not cs & gc or _apart(d["title"], f["title"], ("société", "pays")):      # Kraken dément pour elle-même, pas pour Coinbase
                continue
            both = real & W[i]
            if len(both) >= 2 and len(both) * 3 >= len(real):
                out.setdefault(i, d)
            elif both and cs & gc and th & set(themes(f["title"])) & FRAGILE and d["t"] - f["t"] <= 6 * HOUR and (loose is None or f["t"] > first[loose]["t"]):
                loose = i
        if loose is not None and d not in out.values():
            out.setdefault(loose, d)
    return out


# ---------- titres contraires, ou qui parlent d'un autre ----------
# « La SEC approuve » et « La SEC rejette » partagent tous leurs mots : sans cette table, ils se confirmeraient l'un l'autre. Une ligne par question, ses camps ; deux titres dans des camps différents ne se prouvent pas.
_GOES = r"launch(?:es|ed)?|activat(?:es|ed)|goes live|resum(?:e|es|ed)|restor(?:e|es|ed)|reopen(?:s|ed)?|unfreez(?:e|es)|unfroze|unfrozen|lists|listed|lance|relance|reprend(?:ent)?|retabli(?:t|e)?|rouvre|deploie|degele|adds"
_HALT = r"halt(?:s|ed)?|suspend(?:s|ed)?|paus(?:e|es|ed)|cancel(?:s|led|ed)?|postpon(?:e|es|ed)|delay(?:s|ed)?|shut(?:s|ting)? down|delist(?:s|ed)?|scrap(?:s|ped)?|freez(?:e|es)|froze|frozen|removes|outage|annul(?:e|ee)|reporte|arrete|gele|ferme|retire|repousse|panne"
_AXES = [(n, [(k, re.compile(rf"\b(?:{r})\b")) for k, r in camps]) for n, camps in (
    ("décision", (("oui", r"approv(?:e|es|ed|al|als)|pass(?:es|ed)|clear(?:s|ed)|green-?light(?:s|ed)?|back(?:s|ed)|adopt(?:s|ed)|agree(?:s|d)?|accept(?:s|ed)|authori[sz](?:e|es|ed)|grant(?:s|ed)|allow(?:s|ed)|support(?:s|ed)|approuv(?:e|es|ee|ent)|adopte|autorise|accepte|valide|feu vert"),
                  ("non", r"reject(?:s|ed)?|den(?:y|ies|ied)|block(?:s|ed)|veto(?:es|ed)?|delay(?:s|ed)?|postpon(?:e|es|ed)|oppos(?:e|es|ed)|turn(?:s|ed) down|vot(?:e|es|ed) down|fail(?:s|ed)? to|stall(?:s|ed)?|refus(?:e|es|ed|ent)|rejett(?:e|ent)|bloque|reporte|repousse|retarde|s'oppose"))),
    ("taux", (("baisse", r"cut(?:s|ting)?|lower(?:s|ed)?|slash(?:es|ed)?|baiss(?:e|es|er)|abaisse|redui(?:t|re)"), ("hausse", r"hik(?:e|es|ed)|rais(?:e|es|ed)|relev(?:e|er|ement)|hausse|augmente|remonte"), ("rien", r"hold(?:s|ing)?|held|steady|unchanged|paus(?:e|es|ed)|maintien(?:t|nent)|inchanges?"))),
    ("sens", (("haut", r"ris(?:e|es|ing)|rose|jump(?:s|ed)?|surg(?:e|es|ed)|gain(?:s|ed)?|climb(?:s|ed)?|soar(?:s|ed)?|rall(?:y|ies|ied)|rebound(?:s|ed)?|accelerat(?:e|es|ed)|gr(?:ow|ows|ew)|increas(?:e|es|ed)|hausse|grimp(?:e|ent)|bondi(?:t|ssent)|mont(?:e|ent)|progresse(?:nt)?|accelere|depasse(?:nt)?|envole(?:nt)?|tops|above|record high"),
              ("bas", r"falls?|fell|drop(?:s|ped)?|plung(?:e|es|ed)|slid(?:e|es)?|slip(?:s|ped)?|tumbl(?:e|es|ed)|s[iau]nks?|crash(?:es|ed)?|declin(?:e|es|ed)|slow(?:s|ed)?|shr[iau]nks?|contracts|decreas(?:e|es|ed)|below|baiss(?:e|ent)|chut(?:e|ent)|recul(?:e|ent)|plong(?:e|ent)|ralenti(?:t|ssent)|repasse sous"))),
    ("flux", (("entrées", r"inflows?|attract(?:s|ed)?|draw(?:s|n)?|drew|entrees|attir(?:e|ent)|afflux"), ("sorties", r"outflows?|bleed(?:s|ing)?|bled|shed(?:s|ding)?|sorties|retraits nets"))),
    ("échange", (("achat", r"buys?|bought|buying|acquir(?:e|es|ed)|purchas(?:e|es|ed)|accumulat(?:e|es|ed)|achet(?:e|ent|er)|rachete|acquiert"), ("vente", r"sells?|sold|selling|dump(?:s|ed)?|offload(?:s|ed)?|vend(?:ent|re|u)?|cede"))),
    ("marche", (("va", _GOES), ("arrêt", _HALT))),
    ("mesure", (("levée", r"lift(?:s|ed)?|remov(?:e|es|ed)|repeal(?:s|ed)?|exempt(?:s|ed)?|roll(?:s|ed)? back|scrap(?:s|ped)?|unban(?:s|ned)?|legali[sz](?:e|es|ed)|leve|supprime|exempte|legalise|abroge"), ("prise", r"impos(?:e|es|ed)|slap(?:s|ped)?|levies|levied|ban(?:s|ned)?|sanction(?:s|ed)?|outlaw(?:s|ed)?|tariffs? on|interdi(?:t|re|ction)|impose|sanctionne"))),
    ("jugement", (("libre", r"not guilty|acquit(?:s|ted|tal)?|cleared|overturn(?:s|ed)?|pardon(?:s|ed)?|exonerat(?:ed|es)|acquitte|relaxe|gracie"), ("coupable", r"guilty|convict(?:s|ed|ion)?|sentenced|jailed|coupable|condamne"))),
    ("procès", (("fini", r"dismiss(?:es|ed|al)?|toss(?:es|ed)|throws? out|threw out|settl(?:e|es|ed|ement)|(?:drop(?:s|ped)?|clos(?:e|es|ed)|end(?:s|ed)?) (?:\w+ ){0,4}(?:case|lawsuit|charges|suit|probe|investigation|inquiry)|abandonne|classe sans suite"),
                 ("ouvert", r"sues?|sued|proceeds?|move(?:s)? forward|advance(?:s)?|reviv(?:e|es|ed)|charges|charged|indict(?:s|ed)|(?:open(?:s|ed)?|launch(?:es|ed)?|files?|filed|fac(?:e|es|ing)) (?:\w+ ){0,4}(?:case|lawsuit|suit|probe|investigation|inquiry)|poursuit|porte plainte|ouvre une enquete"))),
    ("issue", (("gagné", r"wins?|won|secur(?:e|es|ed)|obtain(?:s|ed)|beats?|gagne|remporte|obtient"), ("perdu", r"los(?:e|es|ing)|lost|miss(?:es|ed)?|perd|echoue")))
)]
# dans ces questions, le premier camp l'emporte : « lève l'interdiction », « non coupable » contiennent aussi le mot de l'autre camp
_FIRST = {"mesure", "jugement", "procès"}
_RATE = re.compile(r"\brates?\b|\btaux\b")
_NEG = re.compile(r"\b(?:not(?! only)|no(?!\.)|never|cannot|false|falsely|fake|hoax|untrue|den(?:y|ies|ied|ying)|refut(?:e|es|ed)|debunk(?:s|ed)?|disput(?:es|ed)|thwart(?:s|ed)?|foil(?:s|ed)?|avert(?:s|ed)?|attempted|attempt|tentative|dejoue(?:e|nt)?|pas|aucune?|jamais|dement(?:i|ie|is|ent)?|nie(?:nt)?|faux|fausse)\b|n't\b")
# les mêmes mots, mais un autre acteur : « la SEC poursuit Kraken » ne prouve pas « la SEC poursuit Coinbase ». Un nom par ligne et par famille, ses écritures.
_WHO = {f: re.compile(r"\b(?:" + "|".join(f"(?P<{f[0]}{i}>{r})" for i, r in enumerate(L)) + r")\b") for f, L in {
    "société": """coinbase|base app;binance;kraken|payward;bybit;okx|okex;kucoin;upbit|dunamu;bithumb;bitget;gemini;bitfinex;htx|huobi;robinhood;paribu;crypto\\.com;bitstamp;mexc;gate\\.io|gateio;coincheck;bitflyer;deribit;ftx;bitmex;tether;circle;paxos;ripple;bitgo;galaxy;consensys|metamask;ledger;trezor;
        uniswap;aave;lido;curve;makerdao|maker|sky protocol;opensea;polymarket;kalshi;jupiter;raydium;blackrock|ishares|ibit;fidelity|fbtc;grayscale;bitwise;vaneck;ark invest|21shares;franklin templeton;wisdomtree;invesco;j\\.?p\\.? ?morgan|jpm;goldman;morgan stanley;citigroup|citi|citibank;wells fargo;bank of america|bofa;hsbc;
        standard chartered;deutsche bank;bnp paribas|bnp;societe generale|socgen;ubs;santander;sberbank;vtb;visa;mastercard;paypal;stripe;revolut;block inc|cash app;square;nvidia;openai;anthropic;google|alphabet;apple;meta|facebook;microsoft;amazon;tesla;spacex;microstrategy|strategy(?= (?:buys|adds|acquires|sells|stock|shares|holds|bought|sold));metaplanet;bitmine;sharplink;
        marathon|mara;riot;cleanspark;hut 8;core scientific;a16z|andreessen;paradigm;jump trading|jump crypto;wintermute;cumberland;alameda;celsius;blockfi;genesis;terraform""",
    "pays": """u\\.?s\\.?|united states|america|american|americaine?s?|etats-unis;china|chinese|chine|chinoise?s?|beijing|pekin;russia|russian|russie|russes?|moscow|moscou|kremlin;ukraine|ukrainian|ukrainienn?e?s?|kyiv|kiev;iran|iranian|iranienn?e?s?|tehran;israel|israeli|israelienn?e?s?;japan|japanese|japon|japonaise?s?|tokyo;
        south korea|south korean|coree du sud|seoul;north korea|north korean|coree du nord;india|indian|inde|indienn?e?s?;u\\.?k\\.?|britain|british|england|royaume-uni|britannique|angleterre;france|french|francaise?s?;germany|german|allemagne|allemande?s?;italy|italian|italie|italienn?e?s?;spain|spanish|espagne|espagnole?s?;
        netherlands|dutch|pays-bas|neerlandaise?s?;switzerland|swiss|suisse;brazil|brazilian|bresil|bresilienn?e?s?;argentina|argentine;mexico|mexican|mexique;canada|canadian|canadienn?e?s?;australia|australian|australie|australienn?e?s?;turkey|turkish|turquie|turque?s?;singapore|singapour;hong kong;taiwan;vietnam;
        thailand|thai|thailande;indonesia|indonesie;philippines;pakistan;kazakhstan;dubai|uae|emirates|emirats;saudi arabia|saudi|arabie saoudite;qatar;nigeria;south africa|afrique du sud;el salvador|salvador;venezuela;poland|polish|pologne|polonaise?s?;finland|finnish|finlande|finlandaise?s?;sweden|swedish|suede;norway|norwegian|norvege;
        bhutan|bhoutan;european union|eu|europe|european|ue|europeenn?e?s?""",
    "autorité": """sec;cftc;federal reserve|fed|fomc|reserve federale;ecb|bce|lagarde;boe|bank of england;boj|bank of japan;pboc;doj|justice department|department of justice|departement de la justice;fbi;treasury department|us treasury|treasury secretary|tresor americain;fdic;occ;finra;esma;amf;fca;mas;irs;
        senate|senat;house|house of representatives|chambre des representants;supreme court|cour supreme;white house|maison blanche""",
    "personne": """trump;biden;putin|poutine;zelensky|zelenskyy;xi jinping;macron;musk;saylor;buterin|vitalik;changpeng|cz;armstrong;bankman-fried|sbf;do kwon|kwon;gensler;atkins;hayes;garlinghouse;yakovenko;ardoino;novogratz;cathie wood;larry fink|fink;dimon;warsh;bessent;lutnick;hassett;milei;bukele""",
}.items() for L in [[x.strip() for x in L.split(";")]]}
_CASE = {k: re.compile(rf"\b{p}\b") for k, p in {"us": r"U\.?S", "eu": "EU", "ue": "UE", "cz": "CZ", "sec": "SEC", "fed": "F(?:ed|ED)"}.items()}      # « tell us », « il a eu », « 30 sec » ne nomment personne


def _low(title: str) -> str:
    return unicodedata.normalize("NFKD", title.replace("’", "'")).encode("ascii", "ignore").decode().lower()


@lru_cache(maxsize=9000)
def camps(title: str) -> dict:
    """Le camp d'un titre pour chaque question : « SEC rejects Zcash ETF » -> {"décision": {"non"}}."""
    s, out = _low(title), {}
    for n, L in _AXES:
        if n == "taux" and not _RATE.search(s):
            continue
        C = [k for k, r in L if r.search(s)]
        if C:
            out[n] = frozenset(C[:1] if n in _FIRST else C)
    if "taux" in out:                                                     # « la Fed baisse ses taux » ne dit pas que quelque chose chute
        out.pop("sens", None)
    if _NEG.search(s):
        out["négation"] = frozenset({"non"})
    return out


@lru_cache(maxsize=9000)
def actors(title: str) -> dict:
    """Qui agit dans ce titre, par famille : « SEC sues Kraken » -> {"société": {...}, "autorité": {...}}."""
    s = _low(title)
    for k, r in _CASE.items():
        if k in s and not r.search(title):
            s = re.sub(rf"\b{k}\b", "", s)
    return {f: frozenset(m.lastgroup for m in r.finditer(s)) for f, r in _WHO.items() if r.search(s)}


def _apart(a: str, b: str, families: tuple) -> bool:
    A, B = actors(a), actors(b)
    return any(f in A and f in B and not A[f] & B[f] for f in families)


def other(a: str, b: str) -> bool:
    """Les deux titres nomment-ils des acteurs différents (Kraken et Coinbase, la Russie et la Chine) ? Alors ce n'est pas le même fait, même raconté avec les mêmes mots."""
    if _apart(a, b, tuple(_WHO)):
        return True
    x, y = a.split(), b.split()                                           # la même phrase à un nom près, un nom que la table ne connaît pas
    if len(x) != len(y) or len(x) < 4 or not all(any(len(w) > 3 and w.islower() for w in z) for z in (x, y)):
        return False
    D = [(p, q) for p, q in zip(x[1:], y[1:]) if p.lower() != q.lower()]
    return 0 < len(D) <= 2 and all(p[:1].isupper() and q[:1].isupper() for p, q in D)


def against(a: str, b: str) -> str:
    """La question sur laquelle les deux titres se contredisent (« décision », « négation »…), ou ""."""
    A, B = camps(a), camps(b)
    for n in A:
        if n != "négation" and n in B and not A[n] & B[n]:
            return n
    if ("négation" in A) != ("négation" in B) and not ("non" in A.get("décision", ()) and "non" in B.get("décision", ())):
        return "négation"
    return ""


HARD = {"décision", "taux", "jugement", "négation"}                      # les deux ne peuvent pas être vrais le même jour ; « suspend » puis « reprend », ou « monte » puis « baisse », si


# ---------- ce que tes prix en disent ----------
_N = r"(?:US)?\$ ?(\d[\d,]*(?:\.\d+)?) ?([kK]\b)?|(\d{1,3}(?:[ ,.\u202f\u00a0]\d{3})+|\d{2,}(?:[.,]\d+)?) ?(?:\$|dollars\b)"
_UP = r"(?:back )?(?:above|over|past|tops?|topped|crosses|crossed|breaks?|broke|hits?|reaches|reached|reclaims?|reclaimed|surpass(?:es|ed)|au-dessus (?:de|des|du)|dépasse|franchit|atteint|repasse|touche)"
_DOWN = r"(?:back )?(?:below|under|(?:falls?|fell|drops?|dropped|slips?|slipped|sinks?|sank|plunges?|tumbles?) to|sous|en dessous (?:de|des)|tombe à|chute à|retombe à)"
_LEVEL = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN})) (?:the |les |la barre des |the key |key )?(?P<n>{_N})(?!\d|[.,]\d| ?(?:[mbt]\b|bn\b|mn\b|million|billion|trillion|milliard|M\$))", re.I)
_UPV, _DNV = r"surg(?:es|ed)|jump(?:s|ed)|soar(?:s|ed)|rall(?:ies|ied)|spik(?:es|ed)|rises|rose|gains|climb(?:s|ed)|bondit|s'envole|grimpe|explose|prend|gagne", r"drop(?:s|ped)|falls|fell|plung(?:es|ed)|crash(?:es|ed)|tumbl(?:es|ed)|slump(?:s|ed)|sinks|sank|slid(?:es)?|chute|plonge|perd|recule|s'effondre"
_PCT = re.compile(rf"^\W*(?:le |the )?(?:cours d[eu] |prix d[eu] )?(?:[\w.]+ ?)(?:\((?:\$?\w+)\) ?)?(?:(?:price|token|coin) )?(?:(?P<up>{_UPV})|(?P<down>{_DNV})) (?:\w+ ){{0,2}}?(?P<n>\d{{1,3}}(?:[.,]\d+)?) ?%", re.I)
_SOFT = re.compile(r"\?|\b(?:could|may|might|would|if|unless|until|target|support|resistance|strike|options?|nears?|near|eyes?|toward|towards|before|by|may|bets?|odds|chance|pourrait|si|vers|objectif|résistance|avant|d'ici|volume|open interest|dominance|"
                   r"hash ?rate|holdings?|treasury|per share|shares?|stock|miners?|etfs?|funds?|fees?|inflows?|outflows?|liquidat\w+|market cap|capitalisation|gas)\b", re.I)
_SPAN = re.compile(r"\b(?:weeks?|weekly|months?|monthly|years?|yearly|ytd|quarter|since|semaines?|mois|années?|ans?|depuis|20[12]\d|november|december|january|october|q[1-4])\b", re.I)


_OTHER = re.compile(r"\b(?:as|after|while|when|amid|with|since|because|alors|après|quand|tandis|comme|avec)\b", re.I)        # ce qui suit parle peut-être d'autre chose


@lru_cache(maxsize=9000)
def claim(title: str, who: str = r"\w"):
    """Ce qu'un titre affirme du prix : ("up" ou "down", niveau en $) ou ("+%" ou "-%", pourcentage) ; None s'il n'affirme rien de vérifiable.
    who : motif du nom de la crypto ; le niveau doit venir juste après elle, dans la même phrase (« ZEC monte ; Anthropic dépasse 160 $ » ne dit rien du prix de ZEC)."""
    s = title.replace("’", "'")
    if _SOFT.search(s):
        return None
    m = _LEVEL.search(s)
    near = m and re.search(rf"(?:{who})([^;:|,.?!]{{0,45}})$", s[:m.start()], re.I)
    if m and (not near or _OTHER.search(near[near.lastindex])):
        m = None
    if m:
        a = m["n"]
        q = re.search(r"\d[\d., \u202f\u00a0]*", a)[0].strip(" .,\u202f\u00a0")
        q = re.sub(r"[ \u202f\u00a0,](?=\d{3}(?:\D|$))", "", q)
        q = re.sub(r"\.(?=\d{3}(?:\D|$))", "", q) if not a.lstrip().startswith(("$", "U")) else q
        try:
            v = float(q.replace(",", ".")) * (1000 if re.search(r"\d ?[kK]\b", a) else 1)
        except ValueError:
            return None
        return ("up" if m["up"] else "down", v) if v > 0 else None
    m = _PCT.search(s)
    if m and not _SPAN.search(s) and re.search(who, s[:m.start("n")], re.I):
        return ("+%" if m["up"] else "-%", float(m["n"].replace(",", ".")))
    return None


def by_price(title: str, coins: tuple, prices: dict, t: int, now: int, who: str = r"\w"):
    """Vrai : tes prix confirment le titre ; faux : ils disent le contraire ; None : rien à vérifier, ou pas assez net."""
    c = claim(title, who) if len(coins) == 1 and coins[0] in prices else None
    if c is None:
        return None
    P, (k, v) = prices[coins[0]], c
    day, week = ([x for a, x in zip(P.t, P.c) if t - h * HOUR <= a <= min(now, t + HOUR // 2)] for h in (26, 192))
    if len(day) < 100:
        return None
    lo, hi = min(day), max(day)
    if k in ("up", "down"):
        good = hi >= v * 0.985 and lo <= v * 1.25 if k == "up" else lo <= v * 1.015 and hi >= v / 1.25
        wrong = hi < v * 0.96 or lo > v * 1.5 if k == "up" else lo > v * 1.04 or hi < v / 1.5
        return True if good else False if wrong else None
    way = 1 if k == "+%" else -1

    def swing(L):                                                         # plus grand mouvement dans ce sens
        best, ref = 0.0, L[0]
        for x in L:
            ref = min(ref, x) if way > 0 else max(ref, x)
            best = max(best, (x / ref - 1) * 100 * way)
        return best
    if swing(day) >= v * 0.85:
        return True
    return False if v >= 8 and len(week) >= 1500 and swing(week) < v * 0.5 else None


# ---------- verdict ----------
def voice(x: dict) -> tuple:
    """Qui parle dans cet article : (clé, rang). Un communiqué payé n'engage que la société qui l'a écrit : rang 0, où qu'il soit publié. Google sans le nom du site : rang 0."""
    if not x.get("site") and "news.google." in x["url"]:
        return "?", 0
    k, r = known(x.get("site") or host(x["url"]))
    return (k, 0) if r < OFFICIAL and (x.get("cite") == "pr" or _PAID.search(urlsplit(x["url"]).path)) else (k, r)


def rank(x: dict) -> int:
    return voice(x)[1]


def _plain(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def roots(items: list) -> dict:
    """Sources réellement indépendantes : {clé: rang}. Un article qui cite un autre journal compte pour ce journal, un titre recopié mot pour mot pour le premier qui l'a publié."""
    out, seen = {}, {}
    for x in sorted(items, key=lambda x: (x["t"], x["id"])):
        k, r = voice(x)
        if r == 0:
            continue
        p = _plain(x["title"])
        if x.get("cite") and r < OFFICIAL:
            k, r = x["cite"], RANK.get(x["cite"], KNOWN)
        k, r = seen.setdefault(p, (k, r)) if len(p.split()) >= 5 else (k, r)
        out[k] = max(r, out.get(k, 0))
    return out


# nom lisible d'un site que Google n'appelle que par son adresse
NICE = {"unchainedcrypto": "Unchained", "thedefiant": "The Defiant", "blockworks": "Blockworks", "bitcoinmagazine": "Bitcoin Magazine", "protos": "Protos", "tokenpost": "TokenPost", "coindesk": "CoinDesk", "theblock": "The Block",
        "decrypt": "Decrypt", "dlnews": "DL News", "cointelegraph": "Cointelegraph", "beincrypto": "BeInCrypto", "cnbc": "CNBC", "ft": "Financial Times", "apnews": "AP", "axios": "Axios", "bitcoin": "Bitcoin News"}
SURE = ("off", "ok")
LABEL = {"off": "Officielle", "ok": "Vérifiée", "held": "En vérification", "one": "À confirmer", "none": "Source inconnue", "den": "Démentie", "con": "Contredite"}


def names(L: list) -> str:
    return ", ".join(L[:3]) + (f" et {len(L) - 3} autre{'s' if len(L) > 4 else ''}" if len(L) > 3 else "")


def verdict(items: list, themes: list, prices: dict, now: int, coins: tuple = (), title: str = "", soft: bool = False, denial: dict | None = None, who: str = r"\w", known: bool = False) -> dict:
    """{"s": état (voir LABEL), "why": la raison en clair, "n": sources indépendantes, "den": le démenti, "px": le chiffre du titre que tes prix confirment}. soft : la plupart des titres parlent au conditionnel.
    known : ce titre a déjà été montré comme vérifié ; il n'attend pas une deuxième fois parce qu'un article de plus a rendu le sujet sensible."""
    L = sorted(items, key=lambda x: (x["t"], x["id"]))
    L = [x for x in L if not denies(x["title"])] or L                    # un démenti rangé avec la nouvelle ne la confirme pas (seul, c'est lui la nouvelle)
    R, t0 = roots(L), L[0]["t"]
    n, press, age = len(R), sum(r >= PRESS for r in R.values()), now - t0
    T = title or L[0]["title"]
    real = by_price(T, coins, prices, t0, now, who)
    px = {"px": claim(T, who)[1]} if real else {}
    out = lambda s, why, **k: {"s": s, "label": LABEL[s], "why": why, "n": n, **px, **k}
    if denial is not None:
        return out("den", f"Un démenti a été publié par {denial['src']}.", den={k: denial[k] for k in ("t", "title", "url", "src", "lang")})
    if real is False:
        return out("con", "Tes prix ne montrent pas ce que dit le titre.")
    off = [x for x in L if rank(x) == OFFICIAL]
    if off:
        return out("off", f"Publiée par {off[0]['src']} sur son propre site.")
    if not n:
        return out("none", "Un communiqué payé par la société elle-même : aucune rédaction ne l'a reprise pour l'instant." if any(x.get("cite") == "pr" for x in L) else "Aucun journal connu ne l'a publiée pour l'instant.")
    who = {}
    for x in L:
        k, r = voice(x)
        if r:
            who.setdefault(k, x["src"])
    real, writers = n - ("x" in R), any(rank(x) >= PRESS for x in L)
    wait = LONG if sum(bool(DEAL.search(x["title"])) for x in L) * 3 >= len(L) else HOLD if FRAGILE & set(themes) else 0
    mins = lambda ms: f"{max(1, round(ms / MIN))} min" if ms < 90 * MIN else f"{ms / HOUR:.1f} h".replace(".0", "").replace(".", ",")
    if real >= (3 if soft else 2) and press:
        if age < wait and not known:
            return out("held", f"{n} sources indépendantes, mais l'annonce est sensible : encore {mins(wait - age)} sans démenti avant de compter dans les analyses.", until=t0 + wait)
        return out("ok", f"{n} sources indépendantes : {names(list(who.values()))}." + (" Aucun démenti." if wait else ""))
    if (writers and len(who) >= 3 or real >= 4) and not soft:
        if age < LONG and not known:
            return out("held", (f"{len(who)} journaux connus, mais pas encore deux rédactions reconnues" if real >= 2 else f"{len(who)} journaux, mais une seule source") +
                       f" : encore {mins(LONG - age)} sans démenti avant de compter dans les analyses.", until=t0 + LONG)
        return out("ok", f"{len(who)} journaux connus, aucun démenti en plus de deux heures : {names(list(who.values()))}.")
    src = " (un réseau social)" if set(R) == {"x"} else ""
    if len(who) == 1:
        return out("one", f"Seul {next(iter(who.values()))} la donne pour l'instant{', en citant un réseau social' if src else ''}.")
    return out("one", f"{len(who)} journaux, mais une seule source{src}." if real < 2 else f"{len(who)} journaux connus, mais {'au conditionnel' if soft else 'aucune rédaction reconnue ne la confirme encore'}.")
