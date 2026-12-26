"""V74 : faux journaux pour les tests : des flux RSS, Atom et « Google Actualités » avec des titres inventés, sur l'ordinateur seulement."""
from __future__ import annotations
import threading
import time
from datetime import datetime, timezone
from email.utils import format_datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def rss(items: list) -> str:
    """items : [(heure ms, titre, adresse)]"""
    d = lambda t: format_datetime(datetime.fromtimestamp(t / 1000, timezone.utc))
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>Journal</title><link>https://journal.test</link>' +
            "".join(f"<item><title><![CDATA[{t}]]></title><link>{escape(u)}</link><guid isPermaLink=\"false\">{k}</guid><pubDate>{d(ms)}</pubDate><description><![CDATA[<p>Texte de l'article</p>]]></description></item>"
                    for k, (ms, t, u) in enumerate(items)) + "</channel></rss>")


def atom(items: list) -> str:
    d = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Journal</title>' +
            "".join(f'<entry><title type="html">{escape(escape(t))}</title><link rel="alternate" type="text/html" href="{escape(u)}"/><id>{k}</id><published>{d(ms)}</published><updated>{d(ms + 60000)}</updated></entry>'
                    for k, (ms, t, u) in enumerate(items)) + "</feed>")


def plan(items: list) -> str:
    """Plan des nouvelles (sitemap) : [(heure ms, titre, adresse)]"""
    d = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' +
            "".join(f"<url><loc>{escape(u)}</loc><news:news><news:publication><news:name>Journal</news:name><news:language>en</news:language></news:publication><news:publication_date>{d(ms)}</news:publication_date>"
                    f"<news:title>{escape(t)}</news:title></news:news></url>" for ms, t, u in items) + "</urlset>")


def google(items: list) -> str:
    """items : [(heure ms, titre, adresse, journal)] ou, en plus, le site du journal"""
    d = lambda t: datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    return ('<?xml version="1.0"?><rss version="2.0"><channel><title>recherche</title>' +
            "".join(f'<item><title>{escape(t)} - {escape(s)}</title><link>{escape(u)}</link><guid isPermaLink="false">CBM{k}</guid><pubDate>{d(ms)}</pubDate>'
                    f'<description>&lt;a href="{escape(u)}"&gt;{escape(t)}&lt;/a&gt;</description><source url="https://{site[0] if site else s.lower().replace(" ", "") + ".com"}">{escape(s)}</source></item>'
                    for k, (ms, t, u, s, *site) in enumerate(items)) + "</channel></rss>")


class FakeNews:
    """Sert `pages` : {clé du flux: texte, ou code d'erreur}. `other` : ce que rendent les autres (vide par défaut).
    Compte les lectures et répond 304 quand rien n'a changé. `heads` : {clé: en-têtes en plus} ; `slow` : {clé: secondes d'attente}."""

    def __init__(self, pages: dict | None = None, other=None):
        self.pages, self.hits, self.same, self.agents = dict(pages or {}), {}, 0, set()
        self.heads, self.slow = {}, {}
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                k = self.path.strip("/")
                me.hits[k] = me.hits.get(k, 0) + 1
                me.agents.add(self.headers.get("User-Agent"))
                p = me.pages.get(k, other or rss([]))
                time.sleep(me.slow.get(k, 0))
                if isinstance(p, int):
                    self.send_response(p)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                tag = f'"{abs(hash(p))}"'
                if self.headers.get("If-None-Match") == tag:
                    me.same += 1
                    self.send_response(304)
                    for h, v in me.heads.get(k, {}).items():
                        self.send_header(h, v)
                    self.end_headers()
                    return
                b = p.encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml")
                self.send_header("ETag", tag)
                for h, v in me.heads.get(k, {}).items():
                    self.send_header(h, v)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
