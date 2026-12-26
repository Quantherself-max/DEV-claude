"""V74 · Actualité en direct, V75 · au plus vite : lit les flux publics des journaux et de Google Actualités, sans clé ni compte.

  - chaque journal dit combien de temps sa page reste la même : elle est relue juste quand elle change, entre toutes les 15 secondes et toutes les minutes ; une
    lecture sans rien de neuf ne télécharge presque rien (le serveur répond « rien de changé ») ;
  - les lectures sont indépendantes : un site lent ne retarde que lui ; le tri suit chaque article neuf dans la seconde, et la page est prévenue aussitôt ;
  - les « plans des nouvelles » que les journaux publient pour les moteurs de recherche servent de deuxième porte, souvent plus complète que leur flux ;
  - des journaux à l'essai sont tentés en silence : ceux qui répondent sur ton PC s'ajoutent, les autres ne comptent pas ;
  - Google Actualités est interrogé pour chaque crypto toutes les trois minutes, sur la dernière heure (à l'ouverture, aussi sur six heures et deux jours), et pour
    Reuters, AP, le Wall Street Journal et d'autres rédactions sans flux ouvert : ce sont elles qui permettent de recouper ;
  - quand une de tes cryptos bouge anormalement, ses sources sont relues toutes les 30 secondes pendant dix minutes, pour trouver ce qui vient de paraître ;
  - un journal qui refuse ou qui est en panne est laissé tranquille de plus en plus longtemps, les autres continuent ;
  - seuls le titre, l'heure, le journal, le lien et la source citée sont gardés, jamais l'article : on le lit sur le site du journal.

Le tri (doublons, importance, effet sur le prix) est dans engine/nouvelles.py, la vérification dans engine/verite.py. Fichiers : data_local/actu/AAAA-MM-JJ.jsonl,
un par jour, 30 jours gardés."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from data import net
from data.files import write_text
from engine import nouvelles as nv
from engine import verite as ve

MIN, HOUR, DAY = nv.MIN, nv.HOUR, nv.DAY
KEEP, DISK, MOST = 7 * DAY, 30, 6000              # en mémoire : 7 jours, 6 000 articles au plus ; sur le disque : 30 jours
PLAIN_KEEP = 2 * DAY                              # une nouvelle ordinaire venue d'une recherche est oubliée au bout de deux jours
EVERY, SEARCH = 30.0, 180.0                       # secondes entre deux lectures d'un journal qui ne dit pas quand sa page change ; d'une recherche
FLOOR, CEIL = 15.0, 60.0                          # au plus vite, au plus lent, pour un journal qui le dit
PAUSE = (120.0, 300.0, 900.0, 1800.0, 3600.0)     # après 1, 2, 3… échecs de suite
TRIAL = (1800.0, 6 * 3600.0, 24 * 3600.0)         # journal à l'essai qui n'a encore jamais répondu
SORT_S, LOAD = 1.0, 6                             # tri dans la seconde qui suit un article ; mais jamais plus d'un sixième du temps à trier
SLOTS, SAME_SITE = 6, 2                           # lectures en même temps, au plus ; sur un même site
AGAIN = 10.0                                      # secondes entre la recherche sur deux jours et celle sur six heures, à l'ouverture
FRESH, FORGET = HOUR, 2 * DAY                      # « vérifiées à l'instant » : depuis moins d'une heure ; une nouvelle retirée reste annoncée deux jours
HOT, HOT_EVERY = 10 * MIN, 30.0                   # une crypto bouge anormalement : durée de la recherche rapprochée, secondes entre deux lectures

# (clé, nom, langue, adresse, site) : flux publiés par les journaux eux-mêmes pour les lecteurs de flux. Un lien qui sort du site n'est pas pris.
FEEDS = [
    ("coindesk", "CoinDesk", "en", "https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml", "coindesk.com"),
    ("cointelegraph", "Cointelegraph", "en", "https://cointelegraph.com/rss", "cointelegraph.com"),
    ("theblock", "The Block", "en", "https://www.theblock.co/rss.xml", "theblock.co"),
    ("decrypt", "Decrypt", "en", "https://decrypt.co/feed", "decrypt.co"),
    ("dlnews", "DL News", "en", "https://www.dlnews.com/arc/outboundfeeds/rss/", "dlnews.com"),
    ("bloomberg", "Bloomberg", "en", "https://feeds.bloomberg.com/markets/news.rss", "bloomberg.com"),
    ("bloomberg_eco", "Bloomberg", "en", "https://feeds.bloomberg.com/economics/news.rss", "bloomberg.com"),
    ("bloomberg_crypto", "Bloomberg", "en", "https://feeds.bloomberg.com/crypto/news.rss", "bloomberg.com"),
    ("cnbc", "CNBC", "en", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258", "cnbc.com"),
    ("fed", "Réserve fédérale", "en", "https://www.federalreserve.gov/feeds/press_all.xml", "federalreserve.gov"),
    ("sec", "SEC", "en", "https://www.sec.gov/news/pressreleases.rss", "sec.gov"),
    ("cryptoast", "Cryptoast", "fr", "https://cryptoast.fr/feed/", "cryptoast.fr"),
    ("jdc", "Journal du Coin", "fr", "https://journalducoin.com/feed/", "journalducoin.com"),
    ("beincrypto", "BeInCrypto", "fr", "https://fr.beincrypto.com/feed/", "beincrypto.com"),
]
# plans des nouvelles : listes officielles des derniers articles, que ces journaux annoncent aux robots (robots.txt)
MAPS = [
    ("bloomberg_plan", "Bloomberg", "en", "https://www.bloomberg.com/sitemaps/news/latest.xml", "bloomberg.com"),
    ("theblock_plan", "The Block", "en", "https://www.theblock.co/sitemap_tbco_news.xml", "theblock.co"),
    ("decrypt_plan", "Decrypt", "en", "https://decrypt.co/news-sitemap.xml", "decrypt.co"),
    ("cryptoast_plan", "Cryptoast", "fr", "https://cryptoast.fr/news-sitemap.xml", "cryptoast.fr"),
    ("beincrypto_plan", "BeInCrypto", "fr", "https://fr.beincrypto.com/sitemaps/sitemap_news.xml", "beincrypto.com"),
]
# à l'essai : adresses relevées dans des listes ouvertes, pas encore vérifiées une par une ; elles ne comptent qu'une fois qu'elles ont répondu
TRY = [
    ("whitehouse", "Maison-Blanche", "en", "https://www.whitehouse.gov/news/feed/", "whitehouse.gov"),
    ("whitehouse_actes", "Maison-Blanche", "en", "https://www.whitehouse.gov/presidential-actions/feed/", "whitehouse.gov"),
    ("ecb", "Banque centrale européenne", "en", "https://www.ecb.europa.eu/rss/press.html", "europa.eu"),
    ("cftc", "CFTC", "en", "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", "cftc.gov"),
    ("ethereum", "Fondation Ethereum", "en", "https://blog.ethereum.org/feed.xml", "ethereum.org"),
    ("ecc", "Electric Coin Co. (Zcash)", "en", "https://electriccoin.co/blog/feed/", "electriccoin.co"),
    ("zfnd", "Fondation Zcash", "en", "https://zfnd.org/feed/", "zfnd.org"),
    ("marketwatch", "MarketWatch", "en", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "marketwatch.com"),
    ("marketwatch_direct", "MarketWatch", "en", "https://feeds.content.dowjones.io/public/rss/mw_realtimeheadlines", "marketwatch.com"),
    ("axios", "Axios", "en", "https://api.axios.com/feed/", "axios.com"),
    ("nyt", "The New York Times", "en", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml", "nytimes.com"),
    ("bbc", "BBC", "en", "https://feeds.bbci.co.uk/news/business/rss.xml", "bbc.com"),
    ("politico", "Politico", "en", "https://rss.politico.com/economy.xml", "politico.com"),
    ("thedefiant", "The Defiant", "en", "https://thedefiant.io/feed", "thedefiant.io"),
    ("thedefiant_api", "The Defiant", "en", "https://thedefiant.io/api/feed", "thedefiant.io"),
    ("blockworks", "Blockworks", "en", "https://blockworks.co/feed", "blockworks.co"),
    ("unchained", "Unchained", "en", "https://unchainedcrypto.com/feed/", "unchainedcrypto.com"),
    ("protos", "Protos", "en", "https://protos.com/feed/", "protos.com"),
    ("btcmag", "Bitcoin Magazine", "en", "https://bitcoinmagazine.com/feed", "bitcoinmagazine.com"),
    ("bitcoincom", "Bitcoin News", "en", "https://news.bitcoin.com/feed/", "bitcoin.com"),
    ("cryptoslate", "CryptoSlate", "en", "https://cryptoslate.com/feed/", "cryptoslate.com"),
    ("cryptobriefing", "Crypto Briefing", "en", "https://cryptobriefing.com/feed/", "cryptobriefing.com"),
    ("cryptonews", "Crypto News", "en", "https://crypto.news/feed/", "crypto.news"),
    ("cryptopolitan", "Cryptopolitan", "en", "https://www.cryptopolitan.com/feed/", "cryptopolitan.com"),
    ("beincrypto_en", "BeInCrypto", "en", "https://beincrypto.com/feed/", "beincrypto.com"),
    ("investinglive", "investingLive", "en", "https://investinglive.com/feed/", "investinglive.com"),
    ("investinglive_bc", "investingLive", "en", "https://investinglive.com/feed/centralbank", "investinglive.com"),
    ("bfm", "BFM Business", "fr", "https://www.bfmtv.com/rss/economie/", "bfmtv.com"),
    ("cryptoactu", "CryptoActu", "fr", "https://cryptoactu.com/en-direct/feed.xml", "cryptoactu.com"),
    ("coinacademy", "Coin Academy", "fr", "https://coinacademy.fr/actu?feed=gn", "coinacademy.fr"),
    ("cointribune", "Cointribune", "fr", "https://www.cointribune.com/feed/", "cointribune.com"),
]
WIDE = {"bloomberg_plan", "whitehouse", "whitehouse_actes", "marketwatch", "marketwatch_direct", "axios", "nyt", "bbc", "politico", "bfm"}      # généralistes : seuls les titres sur tes cryptos ou l'économie sont gardés
TRUST = {nv.outlet(n) for _, n, *_ in FEEDS}
GOOGLE = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}"
ASK = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana crypto", "HYPE": "hyperliquid", "ZEC": "zcash", "PUMP": '"pump.fun"'}
# rédactions sans flux ouvert, lues par Google : ce sont les meilleures pour recouper une nouvelle
DESKS = {"agences": "site:reuters.com OR site:apnews.com", "finance": "site:wsj.com OR site:ft.com OR site:cnbc.com OR site:axios.com OR site:politico.com",
         "crypto": "site:thedefiant.io OR site:blockworks.co OR site:unchainedcrypto.com OR site:protos.com OR site:bitcoinmagazine.com OR site:coindesk.com"}


def feeds_for(coins, base: str = "") -> list:
    """Tous les flux à lire : [{key, name, lang, url, every, search, site, wide, trial, coin}]. base : adresse de remplacement (essais) : <base>/<clé> ; les journaux à l'essai
    et le contrôle du site n'y sont pas."""
    L = [{"key": k, "name": n, "lang": g, "url": u, "every": EVERY, "search": False, "site": w, "wide": k in WIDE, "trial": trial, "coin": ""}
         for trial, F in ((False, FEEDS + MAPS), (not base, [] if base else TRY)) for k, n, g, u, w in F]
    look = lambda key, q, lang, hl, gl, coin="": {"key": key, "name": "Google Actualités", "lang": lang, "url": GOOGLE.format(q=quote(f"{q} when:2d"), hl=hl, gl=gl, lang=lang), "every": SEARCH, "search": True,
                                                  "site": "", "wide": False, "trial": False, "coin": coin}
    for c in coins:
        for lang, hl, gl in (("en", "en-US", "US"), ("fr", "fr", "FR")):
            L.append(look(f"google_{c.lower()}_{lang}", ASK.get(c, c + " crypto"), lang, hl, gl, c))
    L += [look(f"google_{k}", f"({q})", "en", "en-US", "US") for k, q in DESKS.items()]
    return [{**f, "url": f"{base}/{f['key']}", "site": ""} for f in L] if base else L


def left(h) -> float | None:
    """Secondes avant que la page change, d'après le site lui-même : durée de la copie moins son âge. None s'il ne le dit pas, ou si la copie est déjà dépassée."""
    c = (h.get("Cache-Control") or "").lower() if h is not None else ""
    m = re.search(r"s-maxage=(\d+)", c) or re.search(r"max-age=(\d+)", c)
    if not m or "no-store" in c or "no-cache" in c:
        return None
    try:
        v = int(m[1]) - int(h.get("Age") or 0)
    except ValueError:
        return None
    return float(v) if v >= 0 and int(m[1]) > 0 else None


def read(url: str, etag: str = "", modified: str = "", timeout: float = 12.0) -> tuple:
    """(code, texte, etag, date, secondes avant le prochain changement) d'un flux ; 304 : rien de neuf depuis la dernière lecture."""
    h = {"User-Agent": "Mozilla/5.0 (Liq Terminal)", "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,*/*", **net.ACCEPT}
    if etag:
        h["If-None-Match"] = etag
    if modified:
        h["If-Modified-Since"] = modified
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            return 200, net.body(r, 4_000_000).decode("utf-8", "replace"), r.headers.get("ETag") or "", r.headers.get("Last-Modified") or "", left(r.headers)
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, "", etag, modified, left(e.headers)


def span(f: dict, now: int) -> str:
    """Période demandée à Google. Une recherche rend cent articles au plus, choisis par lui et non les plus récents : sur deux jours, elle en laisse passer
    beaucoup de la dernière heure (2 trouvés sur 17 pour le Bitcoin, le 25 décembre 2026). D'où trois périodes : deux jours puis six heures à l'ouverture ou
    après une coupure, la dernière heure ensuite, et six heures une fois sur vingt pour les articles que Google range en retard."""
    gap = now - (f["ok"] or 0)
    if not f["reads"] or gap > 5 * HOUR:
        return "2d"
    return "6h" if f["reads"] == 1 or gap > 50 * MIN or f["reads"] % 20 == 0 else "1h"


class Actu:
    def __init__(self, folder, pairs, bars, now_ms, base: str = "", feeds: list | None = None, fetch=read, price=None):
        """pairs : paires de l'utilisateur ; bars(paire, depuis) : bougies de 5 minutes [(heure, haut, bas, clôture)] ; price(paire) : dernier prix, pour repérer un mouvement anormal."""
        self.dir, self.bars, self.now_ms, self.fetch = Path(folder) / "actu", bars, now_ms, fetch
        self.pairs = {p[:-4] if p.endswith("USDT") else p: p for p in pairs}
        for c in self.pairs:
            nv.learn(c)
        self.price = price
        self.feeds = [{"trial": False, "wide": False, "coin": "", **f, "next": 0.0, "fails": 0, "etag": "", "modified": "", "at": None, "ok": None, "error": None, "n": 0, "reads": 0, "span": "", "busy": False, "lag": deque(maxlen=30)}
                      for f in (feeds if feeds is not None else feeds_for(self.pairs, base))]
        self.lock, self.disk = threading.Lock(), threading.Lock()
        self.wake, self.news = threading.Event(), threading.Condition()       # un article neuf réveille le tri ; un tri qui change quelque chose réveille les pages ouvertes
        self.rev, self._sig, self.waiting = int(time.time()), None, 0          # numéro de l'actualité affichée : jamais le même après un redémarrage
        self.dead: dict = {}                      # titres corrigés depuis par leur journal : {ancien identifiant: heure}
        self.hot: dict = {}                       # crypto qui bouge anormalement -> {"until", "since", "move"}
        self.P, self._heat, self._cost = {}, 0, 0.0
        self.items: dict = {}                     # identifiant -> article
        self.urls: dict = {}                      # adresse -> identifiant (un titre corrigé remplace l'ancien)
        self.stories: list = []
        self.shown: list = []                     # nouvelles montrées comme vérifiées : depuis quand, et si elles ont été retirées depuis (voir _track)
        self.pend: set = set()                    # articles vus dans une nouvelle pas encore vérifiée
        self.born = 0                             # heure du premier tri
        self._trimmed = 0                         # heure du dernier ménage
        self._groups = None                       # articles réunis par histoire, gardés tant que rien n'arrive : seul le prix est alors relu
        self.on_sorted = None                     # appelé après chaque tri, avec toutes les nouvelles (alerts/newsalert.py)
        self._new, self._sorted, self.first_pass = False, 0.0, False
        self.blind = True                         # prix d'une paire pas encore lus (ouverture du terminal) : l'effet des nouvelles est recalculé dès qu'ils arrivent
        self.thread, self.stop_ev, self.error = None, threading.Event(), None
        self._load()

    # ---------- disque ----------
    def _file(self, t: int) -> Path:
        return self.dir / (datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%d") + ".jsonl")

    @staticmethod
    def _line(x: dict) -> str:
        return json.dumps([x["id"], x["t"], x["title"], x["url"], x["src"], x["lang"], x.get("site", ""), x.get("cite", "")], ensure_ascii=False)

    def _load(self) -> None:
        now = self.now_ms()
        for d in range(KEEP // DAY + 1, -1, -1):
            try:
                lines = self._file(now - d * DAY).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for ln in lines:
                try:
                    i, t, title, url, src, lang, *more = json.loads(ln)                  # avant la V75 : ni site, ni source citée
                    site, cite = [str(v) for v in more[:2]] if len(more) >= 2 else ("", "")
                    x = {"id": str(i), "t": int(t), "title": str(title), "url": nv.url_ok(str(url)), "src": str(src), "lang": str(lang), "site": site, "cite": cite}
                except (ValueError, TypeError):                          # ligne coupée par un arrêt brutal
                    continue
                if x["url"]:
                    self._put(x, now)
        self._new = bool(self.items)
        try:
            for r in json.loads((self.dir / "vues.json").read_text(encoding="utf-8")):
                r = {**r, "ids": [str(i) for i in r["ids"]], "proofs": [str(i) for i in r["proofs"]], "at": int(r["at"]), "t": int(r["t"]), "title": str(r["title"]), "url": nv.url_ok(str(r["url"])), "level": int(r["level"]),
                     "coins": [str(c) for c in r["coins"]], "themes": [str(k) for k in r["themes"]], "wide": bool(r["wide"])}
                o = r.get("gone")
                r["gone"] = {**{k: str(o[k]) for k in ("s", "label", "why")}, "at": int(o["at"]), "den": o.get("den") if isinstance(o.get("den"), dict) and nv.url_ok(str(o["den"].get("url"))) else None} if isinstance(o, dict) else None
                if r["url"] and r["t"] >= now - KEEP:
                    self.shown.append(r)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):    # pas encore de fichier, ou abîmé : on repart de zéro
            pass

    def _save(self, L: list) -> None:
        by: dict = {}
        for x in L:
            by.setdefault(self._file(x["t"]), []).append(self._line(x))
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.disk:
                for p, rows in by.items():
                    with open(p, "a", encoding="utf-8") as f:
                        f.write("\n".join(rows) + "\n")
            old = self._file(self.now_ms() - DISK * DAY).name
            for p in self.dir.glob("????-??-??.jsonl"):
                if p.name < old:
                    p.unlink()
            self.error = None
        except OSError as e:
            self.error = f"actualité pas enregistrée ({type(e).__name__})"

    def _trim(self, now: int) -> None:
        """Ménage, une fois par heure : les nouvelles ordinaires venues d'une recherche et vieilles de deux jours sont oubliées, en mémoire et sur le disque.
        Celles des journaux suivis et tout ce qui est important restent. Verrou déjà pris."""
        if self.blind or now - self._trimmed < HOUR:                      # sans les prix, l'importance n'est pas encore connue
            return
        self._trimmed = now
        gone = [self.items.pop(i) for g in self.stories if g["level"] < 2 and g["last"] < now - PLAIN_KEEP for i in g["ids"] if i in self.items and "news.google." in self.items[i]["url"]]
        days = {self._file(x["t"]): [] for x in gone}
        for x in self.items.values() if days else ():
            if self._file(x["t"]) in days:
                days[self._file(x["t"])].append(self._line(x))
        try:
            with self.disk:
                for p, rows in days.items():
                    write_text(p, "".join(r + "\n" for r in rows))
        except OSError as e:
            self.error = f"actualité pas enregistrée ({type(e).__name__})"

    def _put(self, x: dict, now: int) -> bool:
        """Range un article ; vrai s'il est nouveau (ou corrigé)."""
        if x["t"] < now - KEEP or x["id"] in self.dead:                  # trop vieux, ou titre que son journal a corrigé depuis (une autre de ses pages le montre encore)
            return False
        have, via = self.items.get(x["id"]), "news.google."
        if have:                                                          # le même par Google puis par le journal : le lien direct est gardé, et ce qu'il dit de sa source
            if via in have["url"] and via not in x["url"]:
                self.items[x["id"]] = {**have, "url": x["url"], "t": x["t"] if nv.vague(have) else min(have["t"], x["t"]), "site": x.get("site") or have.get("site", ""), "cite": x.get("cite") or have.get("cite", "")}
                self.urls[x["url"]] = x["id"]
                return True
            more = {k: x[k] for k in ("site", "cite") if x.get(k) and not have.get(k)}
            if more:                                                      # rangé avant la V75, ou vu d'abord par une page sans résumé
                self.items[x["id"]] = {**have, **more}
            return bool(more)
        was = self.urls.get(x["url"])
        if was in self.items:
            o = self.items.pop(was)
            self.dead[was] = o["t"]
            x = {**x, "t": min(x["t"], o["t"]), "cite": x.get("cite") or o.get("cite", "")}
        self.items[x["id"]] = x
        self.urls[x["url"]] = x["id"]
        return True

    # ---------- lecture ----------
    def _read(self, f: dict) -> None:
        now, t = self.now_ms(), time.monotonic()
        try:
            w = span(f, now) if f["search"] else ""
            if w != f["span"]:                                            # autre période, autre page : « rien de neuf » ne vaudrait plus
                f.update(span=w, etag="", modified="")
            code, text, etag, modified, *more = self.fetch(f["url"].replace("when%3A2d", "when%3A" + w) if w else f["url"], f["etag"], f["modified"])
            if code == 429 and not f["search"]:                           # « trop de lectures » : ce journal sera lu moins souvent
                f["every"] = min(300.0, f["every"] * 2)
            if code not in (200, 304):
                raise OSError(f"HTTP {code}")
            if code == 200:
                L = nv.parse(text, f, now)
                if not L and not text.strip():
                    raise OSError("réponse vide")
                if not L and not any(k in text[:3000].lower() for k in ("<rss", "<feed", "<rdf", "<urlset")):
                    raise OSError("ce n'est pas un flux")
                if w or f["wide"]:
                    L = [x for x in L if nv.worth(x["title"])]
                with self.lock:
                    had = {x["id"] for x in L if x["id"] in self.items or self.urls.get(x["url"]) in self.items}
                    new = [x for x in L if self._put(x, now)]
                    f["n"] = len(L)
                    self._new = self._new or bool(new)
                    keep = [self.items.get(x["id"], x) for x in new]
                if f["reads"] and w != "2d":                               # temps entre la parution et la lecture, pour les articles arrivés pendant que le terminal tournait
                    f["lag"].extend(round((now - x["t"]) / 1000) for x in new if x["id"] not in had and now - x["t"] < 2 * HOUR and not nv.vague(x))
                if new:
                    self.wake.set()
                    self._save(keep)
                f["etag"], f["modified"] = etag, modified
            f.update(ok=now, error=None, fails=0, next=t + (AGAIN if w == "2d" else self._delay(f, more[0] if more else None)), reads=1 if w == "2d" else f["reads"] + 1)
        except Exception as e:                                            # un journal en panne n'arrête jamais les autres
            wait = TRIAL if f["trial"] and not f["ok"] else PAUSE
            f["next"] = t + wait[min(f["fails"], len(wait) - 1)]
            f.update(fails=f["fails"] + 1, error=str(e)[:80] if isinstance(e, OSError) and str(e) else type(e).__name__)
        f["at"] = now

    def _delay(self, f: dict, fresh: float | None) -> float:
        """Secondes avant de relire ce flux. fresh : dans combien de temps le site dit que sa page change."""
        now = self.now_ms()
        if f["search"]:
            return HOT_EVERY if self.hot.get(f["coin"], {}).get("until", 0) > now else f["every"]
        if fresh is None or f["every"] > EVERY:
            return f["every"]
        return min(CEIL, max(FLOOR if f["etag"] or f["modified"] else EVERY, fresh + 1))        # sans « rien de changé », chaque lecture pèse : pas plus vite que toutes les 30 secondes

    def _job(self, f: dict) -> None:
        try:
            self._read(f)
        finally:
            f["busy"] = False
            self.wake.set()

    def launch(self) -> list:
        """Lance ce qui est dû, chaque lecture dans son fil, sans attendre : un site lent ne retarde que lui. Rend les fils lancés."""
        t, out = time.monotonic(), []
        busy = [f for f in self.feeds if f["busy"]]
        for f in sorted((f for f in self.feeds if f["next"] <= t and not f["busy"]), key=lambda f: (f["trial"] and not f["ok"], f["next"])):
            at, new = urlsplit(f["url"]).netloc, f["trial"] and not f["ok"]
            if len(busy) >= SLOTS or sum(urlsplit(x["url"]).netloc == at for x in busy) >= (SAME_SITE if not at.startswith("127.") else SLOTS) or new and sum(x["trial"] and not x["ok"] for x in busy) >= 2:
                continue
            f["busy"] = True
            busy.append(f)
            out.append(threading.Thread(target=self._job, args=(f,), name="actu-lecture", daemon=True))
            out[-1].start()
        return out

    def step(self) -> None:
        """Un passage complet : lit tout ce qui est dû, attend, puis trie. Le terminal n'attend jamais ainsi (voir _run) ; les essais, si."""
        while not self.stop_ev.is_set():
            L = self.launch()
            if not L:
                break
            for x in L:
                x.join()
        self.tidy()

    def tidy(self) -> None:
        """Trie s'il y a du neuf (dans la seconde), ou si le prix a eu le temps de bouger (chaque minute)."""
        if all(f["at"] and (not f["search"] or f["reads"] > 1 or f["fails"]) for f in self.feeds if not f["trial"]):
            self.first_pass = True
        t = time.monotonic() - self._sorted
        if not self._sorted or self._new and t >= max(SORT_S, LOAD * self._cost) or t >= (10 if self.blind else 60):
            self.sort()

    def heat(self) -> None:
        """Une crypto bouge anormalement (un quart d'heure comme on en voit trois ou quatre par semaine) : ses sources sont relues tout de suite, puis de près pendant dix minutes."""
        now = self.now_ms()
        if self.price is None or now - self._heat < 5000:
            return
        self._heat = now
        for c, p in self.pairs.items():
            P = self.P.get(c)
            a, lim = (P.at(now - 15 * MIN), P.jolt(now)) if P is not None else (None, None)
            if not a or not lim:
                continue
            try:
                q = self.price(p)
            except Exception:
                q = None
            v, h = (q / a - 1) * 100 if q else 0.0, self.hot.get(c)
            if abs(v) >= lim:
                if h is None or h["until"] <= now:                        # le début : tout est relu sans attendre, sauf ce qui est en panne
                    self.hot[c] = {"until": now + HOT, "since": now, "move": round(v, 2)}
                    for f in self.feeds:
                        if not f["fails"] and f["ok"] and (f["coin"] == c or not f["coin"]):
                            f["next"] = 0.0
                    self._tell(True)
                else:
                    h.update(until=now + HOT, move=round(v, 2))
            elif h is not None and h["until"] <= now:
                del self.hot[c]
                self._tell(True)

    # ---------- pages ouvertes ----------
    def _tell(self, force: bool = False) -> None:
        """Prévient les pages ouvertes si ce qu'elles montrent a changé : une nouvelle vérifiée de plus, ou une de retirée."""
        a = self.now_ms() - 2 * DAY
        sig = [(g["id"], g["n"], g["title"], g["level"], g["truth"]["s"]) for g in self.stories if g["sure"] and g["last"] >= a] + [(r["ids"], r["gone"]["s"]) for r in self.shown if r["gone"]]
        with self.news:
            if force or sig != self._sig:
                self._sig, self.rev = sig, self.rev + 1
                self.news.notify_all()

    def wait(self, since: int, seconds: float) -> int:
        """Attend que l'actualité change (numéro différent de `since`), `seconds` au plus. Rend le numéro du moment."""
        with self.news:
            if self.waiting < 24:                                         # au-delà, on répond tout de suite : jamais une armée de fils qui attendent
                self.waiting += 1
                try:
                    self.news.wait_for(lambda: self.rev != since or self.stop_ev.is_set(), seconds)
                finally:
                    self.waiting -= 1
            return self.rev

    def prices(self) -> dict:
        out, since = {}, self.now_ms() - KEEP - 8 * DAY
        for c, p in {"BTC": "BTCUSDT", **self.pairs}.items():
            try:
                cs = self.bars(p, since)
            except Exception:
                cs = None
            if cs:
                out[c] = nv.Prix([k[0] for k in cs], [k[3] for k in cs])
        return out

    def sort(self) -> None:
        now, t = self.now_ms(), time.monotonic()
        with self.lock:
            fresh, self._new, self._sorted = self._new, False, time.monotonic()
            many = len(self.items)
            self._trim(now)
            for k in [k for k, x in self.items.items() if x["t"] < now - KEEP]:
                del self.items[k]
            if len(self.items) > MOST:
                for x in sorted(self.items.values(), key=lambda x: x["t"])[:len(self.items) - MOST]:
                    del self.items[x["id"]]
            self.urls = {u: i for u, i in self.urls.items() if i in self.items}
            self.dead = {i: t0 for i, t0 in self.dead.items() if t0 >= now - KEEP}
            L = list(self.items.values()) if fresh or self._groups is None or len(self.items) != many else None
        P = self.P = self.prices()
        self.blind = any(c not in P for c in self.pairs)
        if L is not None:
            self._groups = nv.rejoin(nv.group(L), [r["proofs"] for r in self.shown if not r["gone"]])
        S = nv.stories(self._groups, P, now, TRUST, {i for r in self.shown if not r["gone"] for i in r["proofs"]})
        for g in S:                                                       # le titre annonce un prix, et les tiens ne sont pas encore lus : impossible de voir s'il dit vrai
            c = g["coins"][0] if len(g["coins"]) == 1 else ""
            if g["sure"] and c in self.pairs and c not in P and ve.claim(g["title"], nv.who(c)):
                g.update(sure=False, truth={**g["truth"], "s": "held", "label": ve.LABEL["held"], "why": "Le titre annonce un prix, et tes prix ne sont pas encore lus."})
        self._track(S, now)
        self.stories = S
        self._cost = time.monotonic() - t
        self._tell()
        if self.on_sorted:
            self.on_sorted(S)

    def _track(self, S: list, now: int) -> None:
        """V75 : rien n'est montré avant d'être vérifié ; ce qui l'a été est donc suivi. g["sure_at"] : depuis quand cette nouvelle est vérifiée (l'heure de parution si on ne l'a pas vu arriver).
        Une nouvelle montrée, puis démentie, contredite ou plus assez prouvée, est retirée : r["gone"] le dit, avec la raison, à l'écran (À oublier) et sur Telegram."""
        self.born = self.born or now
        blind = self.blind and now - self.born < 10 * MIN                 # les prix d'une paire manquent : normal à l'ouverture, pas plus longtemps
        old = [dict(r) for r in self.shown if r["t"] >= now - KEEP]
        by = {k: r for r in reversed(old) for k in (*r["ids"], r["url"])}
        keep, lost = {}, {}                                              # par numéro de fiche : encore vérifiée ; plus vérifiée
        for g in S:
            R = list({id(by[k]): by[k] for k in (*g["ids"], g["url"], *(x["url"] for x in g["more"])) if k in by}.values())
            if not g["sure"]:
                for r in R:
                    lost.setdefault(id(r), (r, g))
                if not blind:                                            # sans les prix, on ne sait pas encore tout ce qui est vérifié
                    self.pend |= g["ids"]
                continue
            if not R:
                seen = bool(g["ids"] & self.pend) or now - g["t"] < HOUR
                R = [{"ids": [], "at": now if seen else g["t"], "gone": None}]
                old.append(R[0])
            r = min(R, key=lambda r: r["at"])
            r.update(ids=sorted({*r["ids"], *g["ids"]})[:80], proofs=g["proofs"][:40], t=g["t"], title=g["title"], url=g["url"], src=g["src"], lang=g["lang"], level=g["level"], coins=list(g["coins"]), themes=list(g["themes"]), wide=g["wide"])
            g["sure_at"] = r["at"]
            for r in R:
                keep[id(r)] = r
        for r in keep.values():
            r["gone"] = None
        for k, (r, g) in lost.items():
            if k in keep or blind or r["level"] < 1:
                continue
            t, bad = g["truth"], g["truth"]["s"] in ("den", "con")
            if r["gone"] or bad or now - r["t"] < 2 * DAY:                # une vieille nouvelle dont les articles s'effacent un à un n'est pas une fausse nouvelle
                r["gone"] = {"at": r["gone"]["at"] if r["gone"] else now, "s": t["s"] if bad else "less", "label": t["label"] if bad else "Plus confirmée", "why": t["why"], "den": t.get("den")}
                g["gone"] = {**r["gone"], "title": r["title"], "ids": r["ids"]}
        live = {i for g in S for i in g["ids"]}
        self.pend &= live
        old.sort(key=lambda r: -r["at"])
        if old != self.shown:
            self.shown = old
            try:
                with self.disk:
                    write_text(self.dir / "vues.json", json.dumps(old, ensure_ascii=False))
            except OSError as e:
                self.error = f"actualité pas enregistrée ({type(e).__name__})"

    # ---------- fil ----------
    def start(self) -> None:
        if self.thread is None or not self.thread.is_alive():
            self.stop_ev.clear()
            self.thread = threading.Thread(target=self._run, daemon=True, name="actu")
            self.thread.start()

    def stop(self) -> None:
        self.stop_ev.set()
        self.wake.set()
        with self.news:
            self.news.notify_all()

    def _run(self) -> None:
        while not self.stop_ev.is_set():
            self.wake.wait(0.5)
            self.wake.clear()
            try:
                self.heat()
                self.launch()
                self.tidy()
            except Exception as e:                                        # l'actualité ne doit jamais arrêter le terminal
                self.error = f"{type(e).__name__}: {str(e)[:120]}"
                self.stop_ev.wait(30)

    # ---------- ce que le terminal en lit ----------
    def sources(self) -> list:
        """Une ligne par journal : lu, ou pourquoi pas. Les recherches de Google n'en font qu'une."""
        out: dict = {}
        for f in self.feeds:
            if f["trial"] and not f["ok"]:                                # à l'essai et jamais lu : il ne compte pas
                continue
            o = out.setdefault(f["name"], {"name": f["name"], "ok": None, "error": None, "of": 0, "good": 0, "lag": []})
            o["lag"] += f["lag"]
            o["of"] += 1
            if f["ok"] and not f["error"]:
                o["good"] += 1
                o["ok"] = max(o["ok"] or 0, f["ok"])
            elif f["error"]:
                o["error"] = f["error"]
        for o in out.values():                                            # temps entre la parution et l'arrivée ici, en secondes : la médiane des derniers articles
            o["lag"] = sorted(o["lag"])[len(o["lag"]) // 2] if len(o["lag"]) >= 3 else None
        return list(out.values())

    def recent(self, coin: str, hours: float, least: int = 2) -> list:
        """Nouvelles vérifiées d'au moins ce niveau qui concernent cette crypto, publiées depuis `hours` heures, de la plus récente à la plus ancienne. C'est ce que lisent
        les analyses : une nouvelle pas encore vérifiée, démentie ou contredite n'y est jamais."""
        a = self.now_ms() - hours * HOUR
        return [g for g in self.stories if g["sure"] and g["t"] >= a and g["level"] >= least and nv.about(g, coin)]

    def _for(self, coin: str) -> list:
        """Nouvelles vérifiées pour ce filtre : une crypto, « ECO » (Fed, économie, géopolitique) ou rien (tout ce qui touche tes cryptos ou l'économie, et le reste si c'est important)."""
        return [g for g in self.stories if g["sure"] and g["level"] and self._fits(g, coin)]

    @staticmethod
    def _fits(g: dict, coin: str) -> bool:
        return nv.macro(g) if coin == "ECO" else nv.about(g, coin) if coin else bool(g["coins"]) or g["level"] >= 2 or nv.macro(g)

    def live(self, coin: str = "", n: int = 1) -> list:
        """Ce qui vient d'être vérifié (moins d'une heure), le plus récent d'abord."""
        now = self.now_ms()
        return sorted((g for g in self._for(coin) if now - g.get("sure_at", g["t"]) < FRESH and (g["weight"] >= 2 or g["level"] >= 2)), key=lambda g: (-g.get("sure_at", g["t"]), -g["t"]))[:n]

    def gone(self, coin: str = "") -> list:
        """Nouvelles montrées comme vérifiées, puis retirées depuis moins de deux jours : à oublier, avec la raison."""
        now = self.now_ms()
        return [{**{k: r[k] for k in ("t", "title", "url", "src", "lang", "level")}, "id": r["ids"][0], **r["gone"]} for r in sorted((r for r in self.shown if r["gone"]), key=lambda r: -r["gone"]["at"])
                if now - r["gone"]["at"] < FORGET and self._fits(r, coin)][:5]

    def top(self, n: int, coin: str = "") -> dict:
        """Les `n` nouvelles les plus fortes des 48 dernières heures (Synthèse de la page Macro, volet du graphique). Vérifiées seulement."""
        S = self.recent(coin, 48) if coin else [g for g in self.stories if g["sure"] and g["level"] >= 2 and g["t"] >= self.now_ms() - 48 * HOUR]
        S, cut = sorted(S, key=lambda g: (-g["level"], -g["t"]))[:n], lambda g: {k: v for k, v in g.items() if k not in ("ids", "proofs", "more")}
        return {"now": self.now_ms(), "rev": self.rev, "coins": list(self.pairs), "coin": coin, "items": [cut(g) for g in S], "live": [cut(g) for g in self.live(coin, 1)], "gone": self.gone(coin)[:1]}

    def page(self, coin: str = "") -> dict:
        """Page Macro, onglet Actualité : seulement ce qui est vérifié. Le reste ne quitte jamais le serveur ; `wait` dit seulement combien d'articles des dernières 24 heures n'ont pas encore de preuve."""
        S, now = self._for(coin), self.now_ms()
        wait = sum(not g["sure"] and g["level"] > 0 and g["truth"]["s"] not in ("den", "con") and g["t"] >= now - DAY and self._fits(g, coin) for g in self.stories)
        big, rest = [g for g in S if g["level"] >= 2][:60], [g for g in S if g["level"] < 2][:80]
        ok = [f["ok"] for f in self.feeds if f["ok"]]
        cut = lambda g: {k: ({a: b for a, b in v.items() if a != "path"} if k == "move" and v and g["level"] < 2 else v) for k, v in g.items() if k not in ("ids", "proofs")}
        hot = [{"coin": c, "since": h["since"], "move": h["move"]} for c, h in list(self.hot.items()) if h["until"] > now and (not coin or c == coin)]
        return {"now": now, "rev": self.rev, "hot": hot, "read": max(ok) if ok else None, "first": self.first_pass, "coins": list(self.pairs), "coin": coin, "items": sorted([cut(g) for g in big + rest], key=lambda g: -g["t"]),
                "gone": self.gone(coin), "wait": wait, "sources": self.sources(), "days": KEEP // DAY, "error": self.error}
