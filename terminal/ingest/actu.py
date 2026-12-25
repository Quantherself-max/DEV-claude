"""V74 · Actualité en direct : lit les flux publics (RSS) des journaux et de Google Actualités, sans clé ni compte.

  - chaque journal est relu toutes les minutes ; une lecture sans rien de neuf ne télécharge presque rien (le serveur répond « rien de changé ») ;
  - Google Actualités est interrogé pour chaque crypto toutes les trois minutes, sur la dernière heure ; à l'ouverture, aussi sur les six dernières heures et
    les deux derniers jours, pour les nouvelles parues terminal éteint ;
  - un journal qui refuse ou qui est en panne est laissé tranquille de plus en plus longtemps, les autres continuent ;
  - seuls le titre, l'heure, le journal et le lien sont gardés, jamais l'article : on le lit sur le site du journal.

Le tri (doublons, importance, effet sur le prix) est dans engine/nouvelles.py. Fichiers : data_local/actu/AAAA-MM-JJ.jsonl, un par jour, 30 jours gardés."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from data import net
from data.files import write_text
from engine import nouvelles as nv

MIN, HOUR, DAY = nv.MIN, nv.HOUR, nv.DAY
KEEP, DISK, MOST = 7 * DAY, 30, 6000              # en mémoire : 7 jours, 6 000 articles au plus ; sur le disque : 30 jours
PLAIN_KEEP = 2 * DAY                              # une nouvelle ordinaire venue d'une recherche est oubliée au bout de deux jours
EVERY, SEARCH = 60.0, 180.0                       # secondes entre deux lectures d'un journal, d'une recherche
PAUSE = (120.0, 300.0, 900.0, 1800.0, 3600.0)     # après 1, 2, 3… échecs de suite
SORT_S = 20.0                                     # tri refait au plus toutes les 20 secondes, et chaque minute pour suivre le prix
AT_ONCE = 4
AGAIN = 10.0                                      # secondes entre la recherche sur deux jours et celle sur six heures, à l'ouverture

# (clé, nom, langue, adresse) : flux publiés par les journaux eux-mêmes pour les lecteurs de flux
FEEDS = [
    ("coindesk", "CoinDesk", "en", "https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml"),
    ("cointelegraph", "Cointelegraph", "en", "https://cointelegraph.com/rss"),
    ("theblock", "The Block", "en", "https://www.theblock.co/rss.xml"),
    ("decrypt", "Decrypt", "en", "https://decrypt.co/feed"),
    ("dlnews", "DL News", "en", "https://www.dlnews.com/arc/outboundfeeds/rss/"),
    ("bloomberg", "Bloomberg", "en", "https://feeds.bloomberg.com/markets/news.rss"),
    ("bloomberg_eco", "Bloomberg", "en", "https://feeds.bloomberg.com/economics/news.rss"),
    ("bloomberg_crypto", "Bloomberg", "en", "https://feeds.bloomberg.com/crypto/news.rss"),
    ("cnbc", "CNBC", "en", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"),
    ("fed", "Réserve fédérale", "en", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("sec", "SEC", "en", "https://www.sec.gov/news/pressreleases.rss"),
    ("cryptoast", "Cryptoast", "fr", "https://cryptoast.fr/feed/"),
    ("jdc", "Journal du Coin", "fr", "https://journalducoin.com/feed/"),
    ("beincrypto", "BeInCrypto", "fr", "https://fr.beincrypto.com/feed/"),
]
TRUST = {nv.outlet(n) for _, n, *_ in FEEDS}
GOOGLE = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lang}"
ASK = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana crypto", "HYPE": "hyperliquid", "ZEC": "zcash", "PUMP": '"pump.fun"'}


def feeds_for(coins, base: str = "") -> list:
    """Tous les flux à lire : [{key, name, lang, url, every, search}]. base : adresse de remplacement (essais) : <base>/<clé>."""
    L = [{"key": k, "name": n, "lang": g, "url": u, "every": EVERY, "search": False} for k, n, g, u in FEEDS]
    for c in coins:
        for lang, hl, gl in (("en", "en-US", "US"), ("fr", "fr", "FR")):
            q = quote(f"{ASK.get(c, c + ' crypto')} when:2d")
            L.append({"key": f"google_{c.lower()}_{lang}", "name": "Google Actualités", "lang": lang, "url": GOOGLE.format(q=q, hl=hl, gl=gl, lang=lang), "every": SEARCH, "search": True})
    return [{**f, "url": f"{base}/{f['key']}"} for f in L] if base else L


def read(url: str, etag: str = "", modified: str = "", timeout: float = 12.0) -> tuple:
    """(code, texte, etag, date) d'un flux ; 304 : rien de neuf depuis la dernière lecture."""
    h = {"User-Agent": "Mozilla/5.0 (Liq Terminal)", "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,*/*", **net.ACCEPT}
    if etag:
        h["If-None-Match"] = etag
    if modified:
        h["If-Modified-Since"] = modified
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            return 200, net.body(r, 4_000_000).decode("utf-8", "replace"), r.headers.get("ETag") or "", r.headers.get("Last-Modified") or ""
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, "", etag, modified


def span(f: dict, now: int) -> str:
    """Période demandée à Google. Une recherche rend cent articles au plus, choisis par lui et non les plus récents : sur deux jours, elle en laisse passer
    beaucoup de la dernière heure (2 trouvés sur 17 pour le Bitcoin, le 25 décembre 2026). D'où trois périodes : deux jours puis six heures à l'ouverture ou
    après une coupure, la dernière heure ensuite, et six heures une fois sur vingt pour les articles que Google range en retard."""
    gap = now - (f["ok"] or 0)
    if not f["reads"] or gap > 5 * HOUR:
        return "2d"
    return "6h" if f["reads"] == 1 or gap > 50 * MIN or f["reads"] % 20 == 0 else "1h"


class Actu:
    def __init__(self, folder, pairs, bars, now_ms, base: str = "", feeds: list | None = None, fetch=read):
        """pairs : paires de l'utilisateur ; bars(paire, depuis) : bougies de 5 minutes [(heure, haut, bas, clôture)]."""
        self.dir, self.bars, self.now_ms, self.fetch = Path(folder) / "actu", bars, now_ms, fetch
        self.pairs = {p[:-4] if p.endswith("USDT") else p: p for p in pairs}
        for c in self.pairs:
            nv.learn(c)
        self.feeds = [{**f, "next": 0.0, "fails": 0, "etag": "", "modified": "", "at": None, "ok": None, "error": None, "n": 0, "reads": 0, "span": ""} for f in (feeds if feeds is not None else feeds_for(self.pairs, base))]
        self.lock = threading.Lock()
        self.items: dict = {}                     # identifiant -> article
        self.urls: dict = {}                      # adresse -> identifiant (un titre corrigé remplace l'ancien)
        self.stories: list = []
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
        return json.dumps([x["id"], x["t"], x["title"], x["url"], x["src"], x["lang"]], ensure_ascii=False)

    def _load(self) -> None:
        now = self.now_ms()
        for d in range(KEEP // DAY + 1, -1, -1):
            try:
                lines = self._file(now - d * DAY).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for ln in lines:
                try:
                    i, t, title, url, src, lang = json.loads(ln)
                    x = {"id": str(i), "t": int(t), "title": str(title), "url": nv.url_ok(str(url)), "src": str(src), "lang": str(lang)}
                except (ValueError, TypeError):                          # ligne coupée par un arrêt brutal
                    continue
                if x["url"]:
                    self._put(x, now)
        self._new = bool(self.items)

    def _save(self, L: list) -> None:
        by: dict = {}
        for x in L:
            by.setdefault(self._file(x["t"]), []).append(self._line(x))
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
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
            for p, rows in days.items():
                write_text(p, "".join(r + "\n" for r in rows))
        except OSError as e:
            self.error = f"actualité pas enregistrée ({type(e).__name__})"

    def _put(self, x: dict, now: int) -> bool:
        """Range un article ; vrai s'il est nouveau (ou corrigé)."""
        if x["t"] < now - KEEP:
            return False
        have = self.items.get(x["id"])
        if have:                                                          # le même par Google puis par le journal : le lien direct est gardé
            if "news.google." in have["url"] and "news.google." not in x["url"]:
                self.items[x["id"]] = {**have, "url": x["url"], "t": x["t"] if nv.vague(have) else min(have["t"], x["t"])}
                self.urls[x["url"]] = x["id"]
                return True
            return False
        was = self.urls.get(x["url"])
        if was in self.items:
            x = {**x, "t": min(x["t"], self.items.pop(was)["t"])}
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
            code, text, etag, modified = self.fetch(f["url"].replace("when%3A2d", "when%3A" + w) if w else f["url"], f["etag"], f["modified"])
            if code not in (200, 304):
                raise OSError(f"HTTP {code}")
            if code == 200:
                L = nv.parse(text, f, now)
                if not L and not text.strip():
                    raise OSError("réponse vide")
                if not L and "<rss" not in text[:3000].lower() and "<feed" not in text[:3000].lower() and "<rdf" not in text[:3000].lower():
                    raise OSError("ce n'est pas un flux")
                if w:
                    L = [x for x in L if nv.worth(x["title"])]
                with self.lock:
                    new = [x for x in L if self._put(x, now)]
                    f["n"] = len(L)
                    self._new = self._new or bool(new)
                if new:
                    self._save([self.items.get(x["id"], x) for x in new])
                f["etag"], f["modified"] = etag, modified
            f.update(ok=now, error=None, fails=0, next=t + (AGAIN if w == "2d" else f["every"]), reads=1 if w == "2d" else f["reads"] + 1)
        except Exception as e:                                            # un journal en panne n'arrête jamais les autres
            f["next"] = t + PAUSE[min(f["fails"], len(PAUSE) - 1)]
            f.update(fails=f["fails"] + 1, error=str(e)[:80] if isinstance(e, OSError) and str(e) else type(e).__name__)
        f["at"] = now

    def step(self) -> None:
        """Un passage : lit ce qui est dû (quatre à la fois), puis trie s'il y a du neuf ou si le prix a eu le temps de bouger."""
        t = time.monotonic()
        due = sorted((f for f in self.feeds if f["next"] <= t), key=lambda f: f["next"])
        for i in range(0, len(due), AT_ONCE):
            if self.stop_ev.is_set():
                return
            net.together([lambda f=f: self._read(f) for f in due[i:i + AT_ONCE]])
        if all(f["at"] and (not f["search"] or f["reads"] > 1 or f["fails"]) for f in self.feeds):
            self.first_pass = True
        t = time.monotonic()
        if (self._new and t - self._sorted >= SORT_S) or t - self._sorted >= (10 if self.blind else 60) or not self._sorted:
            self.sort()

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
        now = self.now_ms()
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
            L = list(self.items.values()) if fresh or self._groups is None or len(self.items) != many else None
        P = self.prices()
        self.blind = any(c not in P for c in self.pairs)
        if L is not None:
            self._groups = nv.group(L)
        S = [nv.story(g, P, now, TRUST) for g in self._groups]
        self.stories = S
        if self.on_sorted:
            self.on_sorted(S)

    # ---------- fil ----------
    def start(self) -> None:
        if self.thread is None or not self.thread.is_alive():
            self.stop_ev.clear()
            self.thread = threading.Thread(target=self._run, daemon=True, name="actu")
            self.thread.start()

    def stop(self) -> None:
        self.stop_ev.set()

    def _run(self) -> None:
        while not self.stop_ev.wait(1.0):
            try:
                self.step()
            except Exception as e:                                        # l'actualité ne doit jamais arrêter le terminal
                self.error = f"{type(e).__name__}: {str(e)[:120]}"
                self.stop_ev.wait(30)

    # ---------- ce que le terminal en lit ----------
    def sources(self) -> list:
        """Une ligne par journal : lu, ou pourquoi pas. Les recherches de Google n'en font qu'une."""
        out: dict = {}
        for f in self.feeds:
            o = out.setdefault(f["name"], {"name": f["name"], "ok": None, "error": None, "of": 0, "good": 0})
            o["of"] += 1
            if f["ok"] and not f["error"]:
                o["good"] += 1
                o["ok"] = max(o["ok"] or 0, f["ok"])
            elif f["error"]:
                o["error"] = f["error"]
        return list(out.values())

    def recent(self, coin: str, hours: float, least: int = 2) -> list:
        """Nouvelles d'au moins ce niveau qui concernent cette crypto, publiées depuis `hours` heures, de la plus récente à la plus ancienne."""
        a = self.now_ms() - hours * HOUR
        return [g for g in self.stories if g["t"] >= a and g["level"] >= least and nv.about(g, coin)]

    def top(self, n: int, coin: str = "") -> dict:
        """Les `n` nouvelles les plus fortes des 48 dernières heures (Synthèse de la page Macro, volet du graphique)."""
        S = self.recent(coin, 48) if coin else [g for g in self.stories if g["level"] >= 2 and g["t"] >= self.now_ms() - 48 * HOUR]
        S = sorted(S, key=lambda g: (-g["level"], -g["t"]))[:n]
        return {"now": self.now_ms(), "coins": list(self.pairs), "coin": coin, "items": [{k: v for k, v in g.items() if k not in ("ids", "more")} for g in S]}

    def page(self, coin: str = "") -> dict:
        """Page Macro, onglet Actualité. coin : une crypto, « ECO » (Fed, économie, géopolitique) ou rien (tout)."""
        S = self.stories
        if coin == "ECO":
            S = [g for g in S if nv.macro(g)]
        elif coin:
            S = [g for g in S if nv.about(g, coin)]
        else:                                                             # sans filtre : une nouvelle qui ne touche ni une de tes cryptos ni l'économie passe seulement si elle compte
            S = [g for g in S if g["coins"] or g["level"] >= 2 or nv.macro(g)]
        big, rest = [g for g in S if g["level"] >= 2][:60], [g for g in S if g["level"] < 2][:80]
        ok = [f["ok"] for f in self.feeds if f["ok"]]
        cut = lambda g: {k: ({a: b for a, b in v.items() if a != "path"} if k == "move" and v and g["level"] < 2 else v) for k, v in g.items() if k != "ids"}
        return {"now": self.now_ms(), "read": max(ok) if ok else None, "first": self.first_pass, "coins": list(self.pairs), "coin": coin, "items": sorted([cut(g) for g in big + rest], key=lambda g: -g["t"]),
                "sources": self.sources(), "days": KEEP // DAY, "error": self.error}
