"""V74 : l'actualité. Lecture des flux (engine/nouvelles.py, ingest/actu.py), importance et effet sur le prix, page Macro, volet du graphique, et ce que
Telegram en dit (alerts/newsalert.py, idées de trade). Les titres et les journaux de ces tests sont inventés."""
from __future__ import annotations
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import server
from alerts import ideacard as card
from alerts import newsalert as na
from config import Config, load_config
from data import checkup
from engine import nouvelles as nv
from ingest import actu
from tests.fakenews import FakeNews, atom, google, rss
from tests.idees_v72 import T0, swing_idea
from tests.test_v69 import PAGE, node
from tests.test_v72_message import Case, FakeRadar, PilotTests

MIN, H, DAY = nv.MIN, nv.HOUR, nv.DAY
NOW = 1_798_200_000_000
TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}
SRC = {"key": "a", "name": "Journal A", "lang": "en", "search": False}


def art(title, h=1.0, src="Journal A", lang="en", url=None, now=NOW):
    t = now - int(h * H)
    return {"id": f"{src}|{title}"[:60], "t": t, "title": title, "url": url or f"https://a.test/{abs(hash(title))}", "src": src, "lang": lang}


def prices(moves=(), base=100.0, days=9, now=NOW, wave=0.2):
    """Bougies de 5 minutes : une ondulation régulière de `wave` % par heure, et des marches [(ms, facteur)] ajoutées."""
    t0 = int(now - days * DAY)
    t = list(range(t0 - t0 % (5 * MIN), now, 5 * MIN))
    f = lambda x: base * (1 + wave / 100 * ((x // H) % 2)) * _prod(k for a, k in moves if x + 5 * MIN > a)
    return nv.Prix(t, [f(x) for x in t])


def _prod(it):
    p = 1.0
    for k in it:
        p *= k
    return p


class LectureTest(unittest.TestCase):
    def test_the_three_kinds_of_feed(self):
        a = nv.parse(rss([(NOW - H, "Zcash &amp; Bitcoin : l'accord", "https://a.test/1?utm_source=rss&x=2"), (NOW - 2 * H, "Deux", "https://a.test/2")]), SRC, NOW)
        self.assertEqual([(x["title"], x["url"], x["t"], x["src"], x["lang"]) for x in a], [("Zcash & Bitcoin : l'accord", "https://a.test/1?x=2", NOW - H, "Journal A", "en"), ("Deux", "https://a.test/2", NOW - 2 * H, "Journal A", "en")])
        b = nv.parse(atom([(NOW - H, "Fed & taux", "https://b.test/1")]), SRC, NOW)
        self.assertEqual([(x["title"], x["url"], x["t"]) for x in b], [("Fed & taux", "https://b.test/1", NOW - H)])
        c = nv.parse(google([(NOW - H, "Zcash - the big note", "https://news.google.com/x", "Coin Desk")]), {**SRC, "search": True}, NOW)
        self.assertEqual([(x["title"], x["src"]) for x in c], [("Zcash - the big note", "Coin Desk")])

    def test_what_is_refused(self):
        bad = [(NOW - H, "Lien piégé", "javascript:alert(1)"), (NOW - 11 * DAY, "Trop vieux", "https://a.test/v"), (NOW + H, "Pas encore paru", "https://a.test/f"), (NOW - H, "", "https://a.test/t"),
               (NOW - H, "Guillemet", 'https://a.test/"onclick=x')]
        self.assertEqual(nv.parse(rss(bad), SRC, NOW), [])
        self.assertEqual(nv.parse("<item><title>Sans date</title><link>https://a.test/1</link></item>", SRC, NOW), [])
        for junk in ("", None, "<html>non</html>", "<item>" * 50):
            self.assertEqual(nv.parse(junk, SRC, NOW), [])
        edge = [(NOW + 15 * MIN, "Juste assez", "https://a.test/1"), (NOW + 16 * MIN, "Trop en avance", "https://a.test/2")]
        self.assertEqual([x["title"] for x in nv.parse(rss(edge), SRC, NOW)], ["Juste assez"])
        x, = nv.parse(rss([(NOW + 5 * MIN, "Horloge du journal en avance", "https://a.test/1")]), SRC, NOW)
        self.assertEqual(x["t"], NOW)

    def test_titles_are_plain_text(self):
        self.assertEqual(nv.clean("<b>Un</b>\n <script>x</script>&lt;i&gt;deux&lt;/i&gt; \u202etrois"), "Un x deux trois")
        self.assertEqual(len(nv.clean("a" * 900)), 300)
        self.assertEqual(nv.when("Fri, 25 Dec 2026 10:00:00 GMT"), nv.when("2026-12-25T11:00:00.1234567+01:00") - 123)
        self.assertEqual(nv.when("2026-12-25T10:00:00"), nv.when("2026-12-25T10:00:00Z"))
        self.assertIsNone(nv.when("hier"))

    def test_one_name_per_outlet(self):
        self.assertEqual({nv.outlet(x) for x in ("CoinDesk", "coindesk.com", "www.coindesk.com", "https://www.coindesk.com/x")}, {"coindesk"})
        self.assertEqual(nv.outlet("Réserve fédérale"), "reservefederale")


class SujetTest(unittest.TestCase):
    def test_coins_without_traps(self):
        for title, want in (("Bitcoin et ETH montent", ["BTC", "ETH"]), ("Le prix au sol en France", []), ("Is the hype over for AI stocks?", []), ("HYPE rises as Hyperliquid grows", ["HYPE"]), ("Solana (SOL) en panne", ["SOL"]),
                            ("THE HYPE IS REAL FOR AI", []), ("Pump.fun poursuivi", ["PUMP"]), ("Fuel pump prices rise", []), ("ZEC bondit", ["ZEC"]), ("Together we win", []), ("$ZEC to the top", ["ZEC"])):
            self.assertEqual(list(nv.coins(title)), want, title)
        nv.learn("DOGE")
        self.assertEqual((nv.coins("DOGE gagne 5 %"), nv.coins("un doge de Venise")), (("DOGE",), ()))
        nv._COINS.pop("DOGE")

    def test_themes_and_what_is_put_aside(self):
        for title, want in (("Fed cuts interest rates", "fed"), ("Exchange hacked for $80 million", "piratage"), ("Binance to delist four tokens", "retrait"), ("La BCE garde ses taux", "fed"), ("SEC sues broker", "justice"),
                            ("Spot Zcash ETF filing", "etf"), ("US CPI inflation cools", "eco"), ("Post-quantum notes", "techno"), ("Second place", None)):
            self.assertEqual((nv.themes(title) or [None])[0], want, title)
        kind = lambda t: nv.story([art(t)], {}, NOW)["kind"]
        self.assertEqual([kind(t) for t in ("Bitcoin price prediction for January", "Prévision du prix du Bitcoin", "Meilleure crypto à acheter", "Token presale raises $3M", "Zcash founder leaves")], ["avis", "avis", "pub", "pub", "info"])


    def test_real_news_is_not_mistaken_for_an_opinion(self):
        """Cas relevés sur les vrais journaux le 25 décembre 2026 (titres réécrits) : à gauche ce qui n'est pas une nouvelle, à droite ce qui en est une."""
        kind = lambda t: nv.story([art(t)], {}, NOW)["kind"]
        for want, L in (("avis", ["Is Ethereum a buy? Should you wait", "How high can Zcash go in 2027?", "What $10,000 in Dogecoin would be worth", "Bitcoin tops $50,000: is $56,000 next?", "Prédiction Zcash : 900 dollars en vue", "Où acheter de l'Ethereum",
                                  "Analysts say Bitcoin is cheap", "Solana could hit $500", "This coin made a millionaire", "Where is Bitcoin headed next"]),
                        ("resume", ["Crypto today: Bitcoin rebounds", "Hack, ETFs and rates: weekly recap", "Key facts: a fund buys 40 Bitcoin", "Résumé crypto du mardi", "Voici ce qui s'est passé dans la nuit", "La semaine en revue", "A Bitcoin bottom for Christmas — Week in Review", "Marché crypto du 25 décembre 2026 : le bitcoin rebondit", "Fed, Zcash, Solana, and more"]),
                        ("pub", ["Top 5 altcoins to watch", "Top 10 crypto wallets", "New crypto casino opens", "This presale could 100x", "Comment acheter du Bitcoin"]),
                        ("info", ["China moves to expand its Bitcoin mining ban", "SEC and CFTC split over prediction markets", "Starknet enters the top 100 after 18% jump", "Zcash leads the top 20 gainers", "Volume reaches 1.47x its average", "Un prix 25.10x plus élevé",
                                  "Six ETF crypto ferment en Europe", "Exchange hacked, users urged to withdraw", "Bank opens Bitcoin trading"])):
            for t in L:
                self.assertEqual(kind(t), want, t)

    def test_search_pages_that_are_not_articles(self):
        """Google range aussi des pages de cours et des convertisseurs : écartés dans ses recherches, jamais dans le flux d'un journal."""
        bad = ["1 SOL to ASTER - Solana Live Exchange Rate", "Bitcoin price today, chart and market cap", "Prix du Bitcoin aujourd'hui en euros", "Convert 5 HYPE to USD", "Kraken referral code January", "Zcash netflow: $2M", "Zcash", "Zcash news",
               "安全な ビットコイン の ニュース", "비트코인 가격 이 상승", "Cours en direct de l'Ether", "Futures Zcash : données de marché en direct",
               "ETH price range on Dec 25, 2026 at 6pm EST Crypto Prediction Market", "Bitcoin is far below the target of the ye-...", "ZEC to BTC | Zcash to Bitcoin Converter", "BTC price at 6 PM EST on Dec 25, 2026"]
        feed = google([(NOW - H, t, f"https://news.google.com/{k}", "Un site") for k, t in enumerate(bad + ["Zcash wallet adds payments"])])
        self.assertEqual([x["title"] for x in nv.parse(feed, {**SRC, "search": True}, NOW)], ["Zcash wallet adds payments"])
        self.assertEqual(len(nv.parse(rss([(NOW - H, t, f"https://a.test/{k}") for k, t in enumerate(bad)]), SRC, NOW)), len(bad))


class GroupeTest(unittest.TestCase):
    A = [art("Zcash Rallies 17% After Anthropic Publishes Notes on Post-Quantum Cryptography", 6), art("ZEC jumps as Anthropic notes explore Zcash's post-quantum cryptography", 5, "Journal B"),
         art("Zcash (ZEC) bondit après des notes d'Anthropic sur la cryptographie post-quantique", 4, "Journal C", "fr"), art("Fed holds interest rates steady, Powell signals patience", 5, "Journal B"),
         art("La Fed laisse ses taux inchangés, Powell joue la patience", 4.5, "Journal C", "fr"), art("Ethereum Foundation sells 10,000 ETH", 3)]

    def test_same_fact_across_outlets_and_languages(self):
        G = nv.group(self.A)
        self.assertEqual(sorted(len(g) for g in G), [1, 2, 3])
        z = next(nv.story(g, {}, NOW) for g in G if len(g) == 3)
        self.assertEqual((z["coins"], z["n"], z["lang"], z["t"], z["src"]), (["ZEC"], 3, "fr", NOW - 6 * H, "Journal C"))
        self.assertEqual([x["src"] for x in z["more"]], ["Journal A", "Journal B"])
        self.assertEqual(nv.group(list(reversed(self.A))), G)                                       # l'ordre d'arrivée ne change rien

    def test_other_facts_stay_apart(self):
        L = [art("Zcash founder steps down from the board", 5), art("Zcash wallet adds card payments in Europe", 4, "Journal B"), art("Bitcoin miner opens site in Texas", 3), art("Bitcoin ETF fee war heats up", 2, "Journal B")]
        self.assertEqual(len(nv.group(L)), 4)
        far = [art("Zcash founder steps down from the board", 60), art("Zcash founder steps down from the board now", 5, "Journal B")]
        self.assertEqual(len(nv.group(far)), 2)                                                     # 55 heures d'écart

    def test_words_of_a_title(self):
        self.assertEqual(nv.words("Zcash's prices: $10,000 in the losses of banks"), {"ZEC", "10000", "loss", "bank"})
        self.assertEqual(nv.words("Une baisse des taux, une perte, un gaz"), {"cut", "rate", "perte", "gaz"})
        self.assertEqual(nv.words("gas was his bus"), {"gas", "bus"})                                  # trois lettres : le « s » final reste
        self.assertEqual(nv.words("Les prix du Bitcoin"), nv.words("Bitcoin price"))
        self.assertEqual(nv.words("Pump.fun 50 7 ab"), {"PUMP", "50"})
        for t in ("ETF inflow on Dec. 25, 2026", "ETF inflow, December 25th", "ETF inflow, 25 décembre 2026", "ETF inflow, 1er août", "ETF inflow Sept 3"):          # une date dit quand, pas quoi
            self.assertEqual(nv.words(t), {"etf", "inflow"}, t)
        self.assertEqual(nv.words("Marvell 25 march 2187 ETF"), {"marvell", "2187", "etf"})
        self.assertIn("50", nv.words("Bitcoin tops 50 marks"))
        a, b = nv.words("Bitcoin ETFs Record Net Inflow of 2,187 BTC on Dec. 25"), nv.words("TRON (TRX) sees exchange activity as Binance records 70.4 million TRX in net inflows")
        self.assertEqual(a & b, {"inflow"})                                                                 # relevé en vrai : deux entrées d'argent sans rapport étaient réunies

    def test_two_languages_need_the_same_coin_the_same_day(self):
        """Un seul mot en commun réunit un titre français et un titre anglais, si la crypto est la même, à moins de 12 heures, et que le mot est rare."""
        n = lambda *L: len(nv.group(list(L)))
        fr, en = "Hyperliquid piraté", "Hyperliquid hacked"
        self.assertEqual(n(art(fr, 5, "C", "fr"), art(en, 4)), 1)
        self.assertEqual(n(art(fr, 17, "C", "fr"), art(en, 4)), 2)                                   # treize heures d'écart
        self.assertEqual(n(art(en, 5, "C"), art("Hyperliquid wallet hacked overnight", 4)), 2)        # même langue : un mot ne suffit pas
        self.assertEqual(n(art("Kraken piraté", 5, "C", "fr"), art("Kraken hacked", 4)), 1)          # deux mots, dont un nom, sans crypto
        self.assertEqual(n(art("Bourse piratée", 5, "C", "fr"), art("Exchange hacked", 4)), 2)        # V75 : aucun nom, peut-être deux affaires : elles ne se confirment pas
        self.assertEqual(n(art("Zcash 2026", 5, "C", "fr"), art("Zcash 2026", 4)), 2)                 # un nombre n'est pas un fait

    def test_a_long_story_ends(self):
        """Une histoire ne s'étire pas sans fin : au-delà de 72 heures après le premier article, c'en est une nouvelle."""
        L = [art("Zcash founder steps down from the board", h, f"J{h}") for h in (100, 65, 30, 28, 27)]
        self.assertEqual([len(g) for g in nv.group(L)], [1, 4])                                      # 72 heures pile : encore la même ; 73 : une autre

    def test_the_same_outlet_counts_once(self):
        g = nv.story([art("Zcash note out", 3), art("Zcash note out, update", 2), art("Zcash note out again", 1, "www.journal-a.com")], {}, NOW)
        self.assertEqual((g["n"], g["outlets"]), (1, ["Journal A"]))

    def test_sites_that_copy_do_not_count(self):
        """Cinq sites qui recopient le même article ne font pas cinq journaux."""
        copy = [art("Zcash note out", 3 - k / 10, s) for k, s in enumerate(("TradingView", "Yahoo Finance", "KuCoin", "Cryptonews.net", "www.moomoo.com"), 1)]
        S = lambda *L: nv.story(list(L), {}, NOW)
        a, b = S(art("Zcash note out", 3), *copy), S(*copy)
        self.assertEqual((a["n"], a["doubt"], b["n"], b["doubt"]), (1, 0, 1, 1))                      # rien que des copies : un seul journal, le premier, et un doute de plus
        self.assertEqual(S(art("Zcash note out", 3), art("ZCASH note out", 2, "B"), art("Zcash notes are out", 1, "C"))["n"], 2)      # un communiqué repris mot pour mot ne compte qu'une fois
        self.assertEqual((nv.outlet("Cryptonews.net"), nv.outlet("Crypto News")), ("cryptonewsnet", "cryptonews"))      # l'un recopie, l'autre écrit
        g = S(copy[0], art("Zcash note is out", 2, "B"))
        self.assertEqual((g["src"], g["title"]), ("B", "Zcash note is out"))                          # le titre vient du journal, pas de la copie

    def test_two_coins_are_two_facts(self):
        """Mêmes mots, cryptos différentes : jamais la même nouvelle."""
        a, b = art("Grayscale ETF for Zcash draws $20 million after two flat days", 5), art("Grayscale ETF for Solana draws $20 million after two flat days", 4, "B")
        self.assertEqual(len(nv.group([a, b])), 2)
        self.assertEqual(len(nv.group([a, art("Grayscale ETF for Zcash and Solana draws $20 million after two flat days", 4, "B")])), 1)
        self.assertEqual(len(nv.group([a, art("Grayscale ETF draws $20 million after two flat days", 4, "B")])), 1)

    def test_an_article_without_its_hour(self):
        """Google ne donne parfois que le jour (8 h pile en temps universel) : cette heure ne sert ni à dater la nouvelle, ni à mesurer le prix."""
        day0, g8 = NOW // DAY * DAY, "https://news.google.com/a"
        self.assertEqual([nv.vague({"t": day0 + int(h * H), "url": u}) for h, u in ((8, g8), (7, g8), (8, "https://a.test/1"), (8.01, g8), (9, g8))], [True, True, False, False, False])
        t8 = day0 - DAY + 8 * H                                                                       # hier, 8 h pile
        blind = {**art("Zcash quantum notes published", 0, "Journal B", url=g8), "t": t8}
        seen = {**art("Zcash quantum notes are published", 0), "t": t8 + 12 * H}
        P = {"ZEC": prices([(t8, 1.2), (t8 + 12 * H, 0.9)]), "BTC": prices()}
        g = nv.story([blind, seen], P, NOW)
        self.assertEqual((g["t"], g["vague"], g["at"], g["src"]), (t8 + 12 * H, False, None, "Journal B"))
        self.assertLess(g["move"]["h1"], -9)                                                           # la baisse du soir, pas la hausse de 8 h
        self.assertEqual([x["at"] for x in g["more"]], [t8 + 12 * H])
        g = nv.story([blind], P, NOW)
        self.assertEqual((g["t"], g["vague"], g["move"], g["on"], g["level"]), (t8, True, None, "ZEC", 1))
        copy = {**art("Zcash quantum notes are out", 0, "TradingView"), "t": t8 + 10 * H}               # l'heure d'une copie ne passe pas avant celle du journal
        self.assertEqual([nv.story(L, {}, NOW)["t"] for L in ([copy, seen], [copy, blind])], [t8 + 12 * H, t8 + 10 * H])
        self.assertEqual((na.old(g, NOW), na.old(story(), NOW)), ("le " + card.when(t8, False), "il y a 10 min"))

    def test_the_headline_is_a_fact(self):
        """Le titre affiché : jamais un avis ni un résumé quand un vrai titre existe ; le français d'abord."""
        L = [art("Zcash hacked: should you sell?", 5, "A"), art("Zcash wallet hacked", 4, "B"), art("Zcash piraté : faut-il vendre", 3, "C", "fr")]
        self.assertEqual(nv.story(L, {}, NOW)["src"], "B")
        self.assertEqual(nv.story(L + [art("Un portefeuille Zcash piraté", 2, "D", "fr")], {}, NOW)["src"], "D")
        self.assertEqual(nv.story(L[:1], {}, NOW)["src"], "A")

    def test_words_across_languages(self):
        self.assertEqual(nv.words("Faille de Noël en 2026 : des fonds détournés"), nv.words("Christmas breach: fonds stolen"))
        self.assertEqual(nv.words("Users urged 24 hours after 2027"), {"urged"})
        self.assertEqual(nv.words("Mise à niveau en janvier, puis le réseau"), nv.words("Upgrade in January"))

    def test_a_week_of_news_is_sorted_fast(self):
        L = [art(f"mot{k % 997}x autre{k % 613}y encore{k % 409}z fin{k}w Bitcoin", (k * 7 % 1680) / 10, f"J{k % 20}") for k in range(4000)]
        t = time.process_time()
        nv.group(L)
        self.assertLess(time.process_time() - t, 5)


class EffetTest(unittest.TestCase):
    def test_move_around_the_publication(self):
        t = NOW - 5 * H
        t -= t % H
        m = nv.effect(prices([(t + 20 * MIN, 1.17)]), t, NOW)
        self.assertAlmostEqual(m["usual"], 0.2 * 1.4826, 2)
        self.assertTrue(16.5 < m["h1"] < 17.5 and m["done"] and m["z"] > 30 and m["zb"] < 2, m)
        self.assertTrue(20 < len(m["path"]) <= 74 and m["path"][0][0] <= t - 110 * MIN and m["path"][-1][0] <= t + 4 * H + 5 * MIN)
        before = nv.effect(prices([(t - 2 * H, 1.2)]), t, NOW)
        self.assertTrue(abs(before["h1"]) < 0.5 and 19 < before["before"] < 21 and before["zb"] > 30)
        now = nv.effect(prices([(NOW - 10 * MIN, 0.9)]), NOW - 20 * MIN, NOW)
        self.assertTrue(not now["done"] and -11 < now["h1"] < -9 and now["h1"] == now["since"])

    def test_an_altcoin_is_judged_against_bitcoin(self):
        t = NOW - 5 * H
        both = [(t + 20 * MIN, 0.95)]
        self.assertLess(nv.effect(prices(both), t, NOW, prices(both))["z"], 1)                       # tout le marché a baissé : rien de propre à cette crypto
        self.assertGreater(nv.effect(prices(both), t, NOW, prices())["z"], 10)
        self.assertGreater(nv.effect(prices(), t, NOW, prices(both))["z"], 10)

    def test_nothing_is_said_without_prices(self):
        self.assertIsNone(nv.effect(nv.Prix([], []), NOW - H, NOW))
        P = prices()
        cut = nv.Prix([x for x in P.t if not NOW - 7 * H < x < NOW - 5 * H], [c for x, c in zip(P.t, P.c) if not NOW - 7 * H < x < NOW - 5 * H])
        self.assertIsNone(nv.effect(cut, NOW - 6 * H, NOW))
        self.assertIsNone(nv.effect(prices(days=0.2), NOW - H, NOW))                                 # pas assez de passé pour connaître l'habitude

    def test_importance(self):
        t = NOW - 5 * H
        P = {"ZEC": prices([(t, 1.17)]), "BTC": prices()}
        z = nv.story([dict(x, t=t) for x in GroupeTest.A[:3]], P, NOW)
        self.assertEqual((z["level"], z["on"], nv.sense(z, "ZEC"), nv.sense(z, "BTC")), (3, "ZEC", 1, 0))
        level = lambda titles, P=P: nv.story([art(t, 5, f"J{k}") for k, t in enumerate(titles)], P, NOW)["level"]
        self.assertEqual(level(["Zcash opens an office"], {"BTC": P["BTC"]}), 1)
        self.assertEqual(level(["Zcash wallet hacked"], {}), 1)                                       # un seul journal, prix inconnu : pas encore
        self.assertEqual(level(["Zcash wallet hacked", "Zcash wallet hacked overnight"], {}), 2)
        self.assertEqual(level(["Bitcoin price prediction"], {"BTC": prices([(t, 1.2)])}), 0)
        self.assertEqual(level(["Could Zcash wallet be hacked?", "May Zcash wallet be hacked?"], {}), 1)   # une question n'est pas un fait
        h = nv.story([art("Zcash bridge hacked", 5)], {}, NOW)
        self.assertEqual((nv.sense(h, "ZEC"), nv.sense(h, "SOL")), (-1, 0))

    def test_one_article_needs_a_move_that_starts_with_it(self):
        """Un article seul paraît souvent pendant que le prix bouge déjà : il ne devient important que si le mouvement part avec lui, après trois heures calmes."""
        t = NOW - 5 * H
        def one(*moves, n=1):
            return nv.story([art(f"Zcash quantum audit {k}", 5, f"J{k}") for k in range(n)], {"ZEC": prices(moves), "BTC": prices()}, NOW)
        a = one((t, 1.05))
        self.assertEqual((a["level"], a["move"]["calm"], a["move"]["k"]), (3, True, "h1"))
        a = one((t - 2 * H, 1.05))                                                                     # déjà parti deux heures plus tôt
        self.assertEqual((a["level"], a["move"]["odd"], a["move"]["k"]), (1, True, "before"))
        self.assertEqual(one((t - 2 * H, 1.05), n=2)["level"], 3)                                      # deux journaux : c'est bien une affaire du moment
        a = one((t - 2 * H, 1.05), (t, 1.05))
        self.assertEqual((a["level"], a["move"]["calm"], a["move"]["zn"] > 4), (1, False, True))
        a = one((t + 40 * MIN, 1.05))                                                                  # quarante minutes après : trop tard pour être lié à un article seul
        self.assertEqual((a["level"], a["move"]["z"] > 4, a["move"]["zn"] < 4), (1, True, True))
        a = one((t - 20 * MIN, 1.05))                                                                  # vingt minutes avant : l'article arrive juste derrière
        self.assertEqual((a["level"], a["move"]["k"], a["move"]["calm"]), (3, "before", True))

    def test_a_silent_exchange_does_not_erase_the_effect(self):
        """Plus de prix depuis une demi-heure : ce qui a été mesuré avant ne disparaît pas."""
        t = NOW - 5 * H
        P = prices([(t, 1.17)])
        m, cut = nv.effect(P, t, NOW), nv.effect(nv.Prix(P.t[:-6], P.c[:-6]), t, NOW)
        self.assertEqual((cut["since"], {k: v for k, v in cut.items() if k not in ("since", "path")}), (None, {k: v for k, v in m.items() if k not in ("since", "path")}))
        self.assertIsNone(nv.effect(nv.Prix(P.t[:-6], P.c[:-6]), NOW - 10 * MIN, NOW))                   # parue pendant le silence : rien à dire

    def test_where_the_calm_hours_begin_and_end(self):
        """Trois heures calmes : de 3 h 30 à une demi-heure avant la parution, ni plus, ni moins."""
        t = NOW - 5 * H
        calm = lambda at: nv.effect(prices([(t - at * MIN, 1.05)]), t, NOW)["calm"]
        self.assertEqual([calm(m) for m in (240, 212, 205, 120, 32, 25, 0)], [True, True, False, False, False, True, True])
        P = prices()
        k = P.t.index(t - 215 * MIN)                                                                   # bougie finie 3 h 30 avant : absente, on ne sait pas si c'était calme
        cut = nv.Prix(P.t[:k - 6] + P.t[k + 1:], P.c[:k - 6] + P.c[k + 1:])
        self.assertEqual((nv.effect(cut, t, NOW)["calm"], nv.effect(P, t, NOW)["calm"]), (False, True))

    def test_what_is_abnormal_to_the_tenth(self):
        """4,0 fois l'habitude est anormal, 3,9 ne l'est pas : le même arrondi à l'écran, dans l'importance et dans les alertes."""
        t = NOW - 5 * H
        u = prices().usual(t) / 100
        e = lambda *mv: (lambda m: (m["odd"], m["k"]))(nv.effect(prices([(t + at * MIN, 1 + x * u) for at, x in mv]), t, NOW))
        self.assertEqual([e((0, 3)), e((0, 5)), e((-60, 5)), e((-60, 9))], [(False, "h1"), (True, "h1"), (False, "h1"), (True, "before")])
        self.assertEqual([e((-15, 3)), e((-15, 3), (5, 3))], [(False, "h1"), (True, "near")])             # à cheval sur la parution : anormal seulement pris en entier
        for z in (3.94, 3.96):
            P = nv.Prix([k * 5 * MIN for k in range(400)], [100.0] * 380 + [100.0 * (1 + z * 0.02 / 100)] * 20)      # prix figé : habitude de 0,02 %
            m = nv.effect(P, 380 * 5 * MIN + 5 * MIN, 399 * 5 * MIN)
            self.assertEqual((m["z"], m["odd"], m["k"]), (round(z, 1), z > 3.95, "h1"))

    def test_the_whole_crypto_market_is_judged_on_bitcoin(self):
        P = {"BTC": prices([(NOW - 5 * H, 0.95)])}
        f = lambda *T, P=P: nv.story([art(t, 5, f"J{k}") for k, t in enumerate(T)], P, NOW)
        g = f("Coinbase hacked for $80 million", "Coinbase exchange hacked")
        self.assertEqual((g["wide"], g["on"], g["coins"], g["level"], nv.about(g, "BTC"), nv.about(g, "ZEC")), (True, "BTC", [], 3, True, True))
        self.assertEqual([f(t)["wide"] for t in ("Hospital hacked", "Coinbase opens office", "Zcash token hacked", "Fed talks stablecoin rules")], [False, False, False, False])
        self.assertIsNone(f("Hospital hacked")["on"])
        self.assertEqual([f("Coinbase hacked", *["Exchange hacked"] * k)["wide"] for k in (1, 2)], [True, False])                 # la moitié des titres parle de crypto
        self.assertEqual([f(t)["wide"] for t in ("Coinbase ETF filing", "Coinbase buys a bank")], [True, False])                   # un sujet de poids 2 au moins

    def test_who_is_concerned(self):
        f = nv.story([art(f"Fed cuts rates {k}", 5, f"J{k}") for k in range(3)], {}, NOW)
        self.assertEqual((f["level"], nv.about(f, "BTC"), nv.about(f, "ZEC")), (2, True, False))
        f["level"] = 3
        self.assertTrue(nv.about(f, "ZEC"))
        s = nv.story([art("Solana outage", 5)], {}, NOW)
        self.assertEqual((nv.about(s, "SOL"), nv.about({**s, "level": 3}, "BTC")), (True, False))


class MainTest(unittest.TestCase):
    """Les mêmes mesures refaites à la main, à partir de leur définition, sur des prix au hasard : ni mémoire, ni recherche rapide."""
    @classmethod
    def setUpClass(cls):
        rnd = random.Random(74)
        cls.t = [NOW - 9 * DAY - NOW % (5 * MIN) + k * 5 * MIN for k in range(9 * 288 + 1)]
        def walk(vol):
            p, out = 100.0, []
            for _ in cls.t:
                p *= math.exp(rnd.gauss(0, vol))
                out.append(p)
            return out
        cls.c, cls.b = walk(0.003), walk(0.002)
        cls.now = cls.t[-1] + 5 * MIN

    def at(self, c, ms):
        return next((c[k] for k in range(len(c) - 1, -1, -1) if self.t[k] + 5 * MIN <= ms), None)

    def test_effect_by_hand(self):
        P, R = nv.Prix(self.t, self.c), nv.Prix(self.t, self.b)
        rnd, pct = random.Random(5), lambda a, b: (b / a - 1) * 100
        for k in range(60):
            t = self.now - (k * 97 * 1000 if k < 45 else rnd.randrange(4 * H, 30 * H))
            h0, end = t // H * H, min(self.now, t + H)
            ks = [i for i in range(len(self.t)) if h0 - 7 * DAY < self.t[i] <= h0 - 5 * MIN]
            hours = sorted(abs(pct(self.c[i], self.c[i + 12])) for i in ks[:-12][::3])
            usual = hours[len(hours) // 2] * 1.4826
            m = nv.effect(P, t, self.now, R)
            a, b, z = self.at(self.c, t - 10 * MIN), self.at(self.c, end), self.at(self.c, t - 190 * MIN)
            ra, rb, rz = self.at(self.b, t - 10 * MIN), self.at(self.b, end), self.at(self.b, t - 190 * MIN)
            x, y, w = t - 30 * MIN, min(self.now, t + 20 * MIN), t - 210 * MIN                        # au moment de la parution, et les trois heures calmes d'avant
            own = lambda p, q: abs(pct(self.at(self.c, p), self.at(self.c, q)) - pct(self.at(self.b, p), self.at(self.b, q))) / usual
            want = {"h1": round(pct(a, b), 2), "before": round(pct(z, a), 2), "since": round(pct(a, self.at(self.c, self.now)), 2), "usual": round(usual, 2), "done": self.now - t >= H,
                    "z": round(abs(pct(a, b) - pct(ra, rb)) / usual, 1), "zb": round(abs(pct(z, a) - pct(rz, ra)) / usual / 3 ** 0.5, 1),
                    "near": round(pct(self.at(self.c, x), self.at(self.c, y)), 2), "zn": round(own(x, y), 1), "calm": round(own(w, x) / 3 ** 0.5, 1) < 4}
            want["odd"] = max(want["z"], want["zb"], want["zn"]) >= 4
            want["k"] = "h1" if want["z"] >= 4 else "before" if want["zb"] >= 4 else "near" if want["zn"] >= 4 else "h1"
            self.assertEqual({x: m[x] for x in want}, want, (k, t))
            inside = [[self.t[i] + 5 * MIN, self.c[i]] for i in range(len(self.t)) if t - 2 * H < self.t[i] and self.t[i] + 5 * MIN <= min(self.now, t + 4 * H)]
            self.assertEqual(m["path"], inside[::max(1, len(inside) // 36)])

    def test_edges_of_the_price(self):
        P = nv.Prix([0, 5 * MIN, 40 * MIN], [1.0, 2.0, 3.0])
        self.assertEqual([P.at(m * MIN) for m in (4, 5, 9, 10, 30, 31, 44, 45, 65, 66)], [None, 1.0, 1.0, 2.0, 2.0, None, None, 3.0, 3.0, None])
        flat = nv.Prix(self.t, [100.0] * len(self.t))
        self.assertEqual(flat.usual(self.now), 0.02)                                                  # prix figé : jamais divisé par zéro
        n = lambda k: nv.Prix(self.t[:k], self.c[:k]).usual(self.t[k - 1] + 6 * MIN - (self.t[k - 1] + 6 * MIN) % H + H)
        self.assertTrue(n(309) is None and n(310) is not None)                                         # cent mesures d une heure au moins

    def test_level_by_the_table(self):
        g = lambda n, w, z=None, zb=0.0, zn=0.0, calm=True, doubt=0, kind="info": nv.level({"kind": kind, "n": n, "weight": w, "doubt": doubt, "move": None if z is None else {"z": z, "zb": zb, "zn": zn, "calm": calm}})
        D = {"doubt": 1}
        for want, L in ((1, [(1, 0), (1, 3), (2, 1), (2, 2), (3, 0), (4, 0), (3, 1, 0, 0, 0, True, D), (2, 0, 3.9), (2, 0, 4.0), (1, 2, 9.0), (1, 2, 0, 9.0), (1, 2, 9.0, 0, 9.0, False), (1, 2, 9.0, 0, 3.9)]),
                        (2, [(2, 3), (3, 1), (5, 0), (8, 0), (8, 1), (5, 2), (8, 2), (9, 2, 3.9), (4, 3), (2, 1, 4.0), (2, 0, 6.0), (2, 1, 5.9), (3, 0, 4.0), (1, 2, 0, 0, 4.0), (1, 1, 0, 0, 6.0), (5, 3, 3.9, 0, 0, True, {"doubt": 2}), (3, 1, 4.0, 0, 0, True, D)]),
                        (3, [(5, 3), (8, 3), (8, 9, 0), (5, 3, 3.9), (3, 1, 4.0), (2, 2, 4.0), (2, 2, 0, 4.0), (2, 2, 0, 0, 4.0), (2, 1, 6.0), (2, 1, 0, 6.0), (3, 0, 6.0), (5, 0, 4.0), (1, 3, 0, 0, 4.0), (1, 2, 0, 0, 6.0), (2, 2, 4.0, 0, 0, False)]),
                        (0, [(9, 3, 9.0, 0, 0, True, {"kind": k}) for k in ("avis", "pub", "resume")])):
            for x in L:
                kw = x[-1] if isinstance(x[-1], dict) else {}
                self.assertEqual(g(*[v for v in x if not isinstance(v, dict)], **kw), want, x)

    def test_side_by_the_table(self):
        g = lambda **m: {"on": "ZEC", "coins": ["ZEC", "ETH"], "themes": m.pop("themes", []), "move": {"h1": 0.0, "before": 0.0, "near": 0.0, "k": "h1", "odd": False, **m}}
        on = {"odd": True}
        for m, want in (({**on, "h1": 0.4}, 1), ({**on, "h1": -0.4}, -1), ({"h1": 5}, 0), ({**on, "k": "before", "before": 0.4, "h1": -1}, 1), ({**on, "k": "near", "near": -0.4, "h1": 1}, -1),
                        ({"themes": ["retrait"]}, -1), ({"themes": ["piratage"], **on, "h1": 1}, 1)):
            self.assertEqual(nv.sense(g(**m), "ZEC"), want, m)
        self.assertEqual((nv.sense(g(odd=True, h1=9), "ETH"), nv.sense(g(themes=["piratage"]), "ETH"), nv.sense(g(themes=["piratage"]), "SOL")), (0, -1, 0))
        self.assertEqual(nv.sense({"on": None, "coins": [], "themes": [], "move": None}, "ZEC"), 0)

    def test_who_is_told_by_the_table(self):
        A = lambda lv, coins=(), th=(), wide=False: tuple(nv.about({"level": lv, "coins": list(coins), "themes": list(th), "wide": wide}, s) for s in ("BTC", "ZEC"))
        self.assertEqual([A(lv, (), ("piratage",), True) for lv in (1, 2, 3)], [(False, False), (True, False), (True, True)])      # tout le marché crypto
        self.assertEqual([A(lv, (), ("fed",)) for lv in (1, 2, 3)], [(False, False), (True, False), (True, True)])
        self.assertEqual([A(lv, ("BTC",)) for lv in (1, 3)], [(True, False), (True, True)])
        self.assertEqual([A(3, ("ETH",), ("fed",)), A(3, ("ZEC",)), A(0, ("ZEC",)), A(3, (), ("etf",))], [(False, False), (False, True), (False, True), (False, False)])

    def test_what_most_articles_say(self):
        S = lambda *T, P=None, **k: nv.story([art(t, 9 - i, f"J{i}", **k) for i, t in enumerate(T)], P or {}, NOW)
        self.assertEqual(S("Zcash et Solana", "Zcash avance")["coins"], ["ZEC", "SOL"])                 # la moitié des titres suffit
        self.assertEqual(S("Zcash et Solana", "Zcash avance", "Zcash encore")["coins"], ["ZEC"])
        self.assertEqual(S("Solana", "Solana", "Solana", *["Zcash"] * 5)["coins"], ["ZEC", "SOL"])      # ou trois titres
        self.assertEqual(S("Solana", "Solana", *["Zcash"] * 5)["coins"], ["ZEC"])
        two = ("Zcash ETF hacked", "Hacked: a Zcash ETF")
        self.assertEqual([S(*two, *["Zcash"] * k)["themes"] for k in (4, 5)], [["piratage", "etf"], []])                            # un tiers ; le plus lourd d'abord
        self.assertEqual([S(two[0], *["Zcash"] * k)["themes"] for k in (0, 1, 2)], [["piratage", "etf"]] * 2 + [[]])               # dès trois articles, un seul titre ne donne pas le sujet
        self.assertEqual(S("Zcash audit SEC", "Zcash audit")["themes"], ["techno", "justice"])          # à poids égal : le plus cité
        self.assertEqual([S(*L)["kind"] for L in (("Bitcoin price prediction", "Bitcoin"), ("Bitcoin price prediction", "Bitcoin price prediction : Zcash"), ("Token presale", "Token"), ("Token presale", "Token presale : Zcash"))], ["info", "avis", "info", "pub"])
        self.assertEqual([S(*L)["kind"] for L in (("Bitcoin : weekly recap",), ("Bitcoin : weekly recap", "Bitcoin"), ("Bitcoin price prediction",), ("Token presale",))], ["resume", "info", "avis", "pub"])
        self.assertEqual([S(*L)["doubt"] for L in (("Zcash ?", "Zcash"), ("Zcash ?", "Zcash may", "Zcash"), ("Zcash ?",))], [0, 1, 1])
        L = [art("Zcash one", 5, "A"), art("Bitcoin price prediction : Zcash", 4, "B", "fr"), art("Zcash trois", 3, "C", "fr"), art("Zcash four", 2, "D")]
        self.assertEqual((nv.story(L, {}, NOW)["src"], nv.story([L[0], L[3]], {}, NOW, {"d"})["src"], nv.story([L[0], L[3]], {}, NOW)["src"]), ("C", "D", "A"))
        g = nv.story([art(f"Zcash {k}", 20 - k, f"J{k}") for k in range(15)], {}, NOW)
        self.assertEqual((g["n"], len(g["outlets"]), len(g["more"]), len(g["ids"]), g["last"] - g["t"]), (15, 12, 12, 15, 14 * H))

    def test_the_coin_that_moved_most_carries_the_effect(self):
        t = NOW - 5 * H
        P = {"BTC": prices(), "ZEC": prices([(t, 1.02)]), "SOL": prices([(t, 0.9)])}
        f = lambda title, P: nv.story([art(title, 5)], P, NOW)
        self.assertEqual([f("Zcash et Solana", P)["on"], f("Zcash et Solana", {"BTC": P["BTC"], "ZEC": P["ZEC"]})["on"], f("Zcash et Solana", {})["on"], f("Fed cuts rates", P)["on"], f("Fleurs", P)["on"]], ["SOL", "ZEC", "ZEC", "BTC", None])
        self.assertLess(f("Zcash et Solana", P)["move"]["h1"], -9)
        w = {"BTC": prices([(t, 0.9)]), "SOL": prices([(t, 0.9)]), "ZEC": prices([(t, 0.95)])}            # tout baisse avec le Bitcoin : c'est ZEC, qui résiste, qui sort de l'ordinaire
        self.assertEqual(f("Zcash et Solana", w)["on"], "ZEC")
        self.assertEqual(f("Bitcoin et Solana", w)["on"], "BTC")
        self.assertGreater(f("Fed cuts rates", w)["move"]["z"], 20)                                   # le Bitcoin se juge seul
        self.assertLess(f("Solana", w)["move"]["z"], 1)                                               # les autres, une fois le Bitcoin retiré

    def test_the_same_news_reads_the_same_after_a_restart(self):
        """L'ordre des cryptos et des sujets ne dépend pas du hasard interne de Python (il change à chaque démarrage)."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from engine import nouvelles as nv; g = nv.story([{'id': 'a', 't': 0, 'title': 'Solana, Zcash, Hyperliquid et Pump.fun : audit, SEC, listing', 'url': 'u', 'src': 's', 'lang': 'fr'}], {}, 0); "
                "print(g['coins'], g['themes'])")
        root = str(Path(server.__file__).parent)
        out = {subprocess.run([sys.executable, "-B", "-c", code, root], capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": str(k)}).stdout for k in range(4)}
        self.assertEqual(out, {"['SOL', 'ZEC', 'HYPE', 'PUMP'] ['justice', 'techno', 'cotation']\n"})


class LecteurTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.now = Path(tmp.name), NOW
        self.web = FakeNews({"coindesk": rss([(NOW - H, "Zcash note published", "https://a.test/1")]), "decrypt": atom([(NOW - 2 * H, "Bitcoin fork planned", "https://b.test/1")]), "theblock": 403,
                             "google_zec_en": google([(NOW - H, "Zcash note published", "https://news.google.com/z", "CoinDesk"), (NOW - 9 * DAY, "Vieux Zcash", "https://news.google.com/v", "X")])})
        self.addCleanup(self.web.close)

    def make(self, pairs=("BTCUSDT", "ZECUSDT"), bars=lambda s, a: []):
        return actu.Actu(self.dir, pairs, bars, lambda: self.now, base=self.web.base)

    def again(self, a):
        for f in a.feeds:
            f["next"] = 0
        a._sorted = 0.0
        a.step()

    def test_reads_everything_once_then_only_what_changed(self):
        a = self.make()
        a.step()
        self.assertFalse(a.first_pass)                                                                # Google est relu une fois de plus, sur six heures
        self.again(a)
        self.assertTrue(a.first_pass)
        self.assertEqual(sorted(x["title"] for x in a.items.values()), ["Bitcoin fork planned", "Zcash note published"])
        x = next(x for x in a.items.values() if "Zcash" in x["title"])
        self.assertEqual((x["url"], x["src"]), ("https://a.test/1", "CoinDesk"))                       # le lien du journal, pas celui de Google
        hits = dict(self.web.hits)
        a.step()
        self.assertEqual(self.web.hits, hits)                                                         # rien n'est dû : aucune lecture
        self.again(a)
        self.assertGreater(self.web.same, 5)
        self.assertEqual(self.web.hits["coindesk"], 3)
        self.assertEqual(self.web.agents, {"Mozilla/5.0 (Liq Terminal)"})                              # rien de personnel n'est envoyé

    def test_an_outlet_that_refuses_is_left_alone(self):
        a = self.make()
        f = next(f for f in a.feeds if f["key"] == "theblock")
        waits = []
        for _ in range(6):
            t = time.monotonic()
            f["next"] = 0
            a._read(f)
            waits.append(round((f["next"] - t) / 60))
        self.assertEqual(waits, [2, 5, 15, 30, 60, 60])
        self.assertEqual(f["error"], "HTTP 403")
        self.web.pages["theblock"] = rss([(NOW - H, "De retour", "https://c.test/1")])
        a._read(f)
        self.assertEqual((f["fails"], f["error"], f["n"]), (0, None, 1))
        src = {s["name"]: s for s in a.sources()}
        self.assertEqual(src["The Block"]["good"], 1)
        self.web.pages["theblock"] = "<html>page de connexion</html>"
        a._read(f)
        self.assertEqual(f["error"], "ce n'est pas un flux")

    def test_kept_on_disk_and_read_again(self):
        a = self.make()
        a.step()
        p = self.dir / "actu"
        names = sorted(x.name for x in p.glob("*.jsonl"))
        self.assertTrue(names and all(re.fullmatch(r"\d{4}-\d\d-\d\d\.jsonl", n) for n in names))
        with open(p / names[-1], "a", encoding="utf-8") as f:
            f.write('["coupé", 12')
        b = self.make()
        self.assertEqual({k: (x["title"], x["url"]) for k, x in b.items.items()}, {k: (x["title"], x["url"]) for k, x in a.items.items()})
        (p / "2026-01-01.jsonl").write_text("[]")
        self.now += 8 * DAY
        self.web.pages["coindesk"] = rss([(self.now - H, "Neuf", "https://a.test/9")])
        self.again(b)
        self.assertEqual([x["title"] for x in b.items.values()], ["Neuf"])                             # sept jours en mémoire
        self.assertFalse((p / "2026-01-01.jsonl").exists())                                           # trente sur le disque

    def test_google_is_asked_for_the_last_hour(self):
        """Sur deux jours, Google rend cent articles choisis par lui et laisse passer les plus récents (relevé le 25 décembre 2026) : deux jours, puis six heures,
        puis la dernière heure, et six heures une fois sur vingt. L'étiquette « rien de neuf » d'une période ne sert jamais pour une autre."""
        asked = []

        def fetch(url, etag, modified):
            asked.append((re.search(r"when%3A(\w+)", url)[1], etag, modified))
            return 200, google([]), "e-" + asked[-1][0], "m-" + asked[-1][0]
        L = [f for f in actu.feeds_for(["BTC"]) if f["key"] == "google_btc_en"]
        a = actu.Actu(self.dir, ("BTCUSDT",), lambda s, b: [], lambda: self.now, feeds=L, fetch=fetch)
        f, waits = a.feeds[0], []
        for _ in range(22):
            t = time.monotonic()
            a._read(f)
            waits.append(round(f["next"] - t))
            self.now += 3 * MIN
        self.assertEqual([x[0] for x in asked], ["2d", "6h"] + ["1h"] * 18 + ["6h", "1h"])
        self.assertEqual(waits, [10] + [180] * 21)
        self.assertEqual(asked[:4], [("2d", "", ""), ("6h", "", ""), ("1h", "", ""), ("1h", "e-1h", "m-1h")])
        asked.clear()
        self.now += H
        a._read(f)                                                                                    # une heure sans lecture : six heures relues
        self.now += 6 * H
        a._read(f)                                                                                    # une nuit : deux jours, puis six heures
        a._read(f)
        a._read(f)
        self.assertEqual([x[0] for x in asked], ["6h", "2d", "6h", "1h"])

    def test_a_search_keeps_only_what_matters(self):
        """Une recherche rend aussi des avis, des publicités et des articles sans rapport : ils n'entrent pas. Le flux d'un journal, lui, est gardé entier."""
        T = ["Zcash wallet adds payments", "Fed cuts interest rates", "Top 5 altcoins to watch", "Is Ethereum a buy? Should you wait", "The celebrity controversies of 2026", "Crypto today: Bitcoin rebounds"]
        self.assertEqual([nv.worth(t) for t in T], [True, True, False, False, False, False])
        self.web.pages["google_zec_en"] = google([(NOW - H, t, f"https://news.google.com/{k}", "Un site") for k, t in enumerate(T)])
        self.web.pages["coindesk"] = rss([(NOW - H, t + " today", f"https://a.test/{k}") for k, t in enumerate(T)])
        a = self.make()
        a.step()
        L = [x for x in a.items.values() if "news.google." in x["url"]]
        self.assertEqual(sorted(x["title"] for x in L), sorted(T[:2]))
        self.assertEqual(len([x for x in a.items.values() if "a.test" in x["url"]]), len(T))

    def test_ordinary_search_results_are_forgotten_after_two_days(self):
        """Une nouvelle ordinaire venue de Google sort de la mémoire et du disque après deux jours ; l'article d'un journal suivi et la nouvelle importante restent."""
        P = prices([(NOW - 5 * H, 1.17)])
        self.web.pages["coindesk"] = rss([(NOW - 5 * H, "Solana validators vote", "https://a.test/1")])
        self.web.pages["decrypt"] = rss([])
        self.web.pages["google_zec_en"] = google([(NOW - 5 * H, "Zcash wallet adds payments", "https://news.google.com/a", "Un site")])
        self.web.pages["google_btc_en"] = google([(NOW - 5 * H + k * MIN, f"Anthropic publishes cryptography notes about Zcash{w}", f"https://news.google.com/m{k}", f"Journal {k}") for k, w in enumerate(("", " privacy", " security", " upgrade"))])
        a = self.make(bars=lambda s, since: [(t, c, c, c) for t, c in zip(P.t, P.c)])
        a.step()
        self.assertEqual([g["level"] for g in a.stories if "Anthropic" in g["title"]], [2])
        disk = lambda: "".join(p.read_text(encoding="utf-8") for p in sorted((self.dir / "actu").glob("*.jsonl")))
        n = len(a.items)
        a.sort()
        self.assertEqual(len(a.items), n)                                                             # trop tôt
        a._trimmed = self.now + 2 * DAY - H + 1                                                       # ménage fait il y a moins d'une heure : rien
        a._trim(self.now + 2 * DAY)
        self.assertEqual(len(a.items), n)
        a._trimmed = self.now
        for k in ("google_zec_en", "google_btc_en"):
            self.web.pages[k] = google([])
        self.now += 2 * DAY
        a.blind = True
        a._trim(self.now)
        self.assertEqual(len(a.items), n)                                                             # sans les prix, on ne sait pas encore ce qui est important
        a.blind = False
        a.sort()
        self.assertEqual(sorted(x["title"][:20] for x in a.items.values()), ["Anthropic publishes "] * 4 + ["Solana validators vo"])
        self.assertNotIn("wallet", disk())
        self.assertIn("Solana validators vote", disk())
        self.assertEqual({k for k in self.make().items}, set(a.items))                                # relu tel quel à la prochaine ouverture
        self.assertNotIn("wallet", " ".join(g["title"] for g in a.stories))

    def test_when_the_sorting_is_done_again(self):
        """Du neuf : dans la seconde (V75), sauf si le tri est long. Rien de neuf : chaque minute, ou toutes les 10 secondes tant qu'il manque un prix. Chaque tri est transmis aux alertes."""
        a, told = self.make(), []
        a.on_sorted = lambda S: told.append(len(S))
        a.step()
        self.assertEqual(told, [2])
        for blind, new, cost, wait, want in ((False, False, 0, 55, 0), (False, False, 0, 65, 1), (False, True, 0, 0.5, 0), (False, True, 0, 1.2, 1), (False, True, 1, 5, 0), (False, True, 1, 6.5, 1),
                                             (True, False, 0, 7, 0), (True, False, 0, 12, 1), (False, False, 0, 25, 0)):
            told.clear()
            a.blind, a._new, a._cost, a._sorted = blind, new, cost, time.monotonic() - wait
            a.step()
            self.assertEqual(len(told), want, (blind, new, cost, wait))

    def test_the_oldest_leave_when_there_are_too_many(self):
        """Mémoire bornée ; et « rien de neuf » (304) n'est pas une panne."""
        self.web.pages["coindesk"] = rss([(NOW - (k + 1) * H, f"Bitcoin story number {k}", f"https://a.test/{k}") for k in range(8)])
        self.web.pages["decrypt"] = self.web.pages["google_zec_en"] = rss([])
        with mock.patch.object(actu, "MOST", 5):
            a = self.make()
            a.step()
            self.assertEqual(sorted(x["title"][-1] for x in a.items.values()), list("01234"))
            self.again(a)
        f = next(f for f in a.feeds if f["key"] == "coindesk")
        self.assertEqual((f["error"], f["fails"], f["reads"]), (None, 0, 2))

    def test_stories_are_not_rebuilt_for_nothing(self):
        """Rien de neuf : seul l'effet sur le prix est recalculé, les articles ne sont pas réunis une seconde fois."""
        a = self.make()
        a.step()
        a.sort()
        first = a._groups
        a.sort()
        self.assertIs(a._groups, first)
        self.web.pages["coindesk"] = rss([(NOW - H, "Bitcoin miners move", "https://a.test/7")])
        self.again(a)
        self.assertIsNot(a._groups, first)
        self.assertTrue(any(g["title"] == "Bitcoin miners move" for g in a.stories))

    def test_the_hour_comes_from_the_outlet(self):
        """Le même article par Google (jour seulement), puis par le journal : l'heure du journal est gardée."""
        a = self.make()
        t8 = NOW // DAY * DAY - DAY + 8 * H
        x = {"id": "i", "t": t8, "title": "T", "url": "https://news.google.com/a", "src": "A", "lang": "en"}
        self.assertTrue(a._put(x, NOW) and a._put({**x, "t": t8 + 5 * H, "url": "https://a.test/1"}, NOW))
        self.assertEqual((a.items["i"]["t"], a.items["i"]["url"]), (t8 + 5 * H, "https://a.test/1"))
        a._put({**x, "id": "j", "t": t8 + H}, NOW)
        a._put({**x, "id": "j", "t": t8 + 5 * H, "url": "https://a.test/2"}, NOW)
        self.assertEqual(a.items["j"]["t"], t8 + H)                                                    # sinon, la première des deux

    def test_a_corrected_title_replaces_the_old_one(self):
        a = self.make()
        a.step()
        self.web.pages["coindesk"] = rss([(NOW - H + MIN, "Zcash note published by Anthropic", "https://a.test/1")])
        self.web.pages["google_zec_en"] = google([])
        self.again(a)
        self.assertEqual([(x["title"], x["t"]) for x in a.items.values() if "Zcash" in x["title"]], [("Zcash note published by Anthropic", NOW - H)])

    def test_sorted_again_as_soon_as_prices_arrive(self):
        P = prices([(NOW - H, 1.17)])
        have = []
        a = self.make(bars=lambda s, since: [(t, c, c, c) for t, c in zip(P.t, P.c)] if have else [])
        a.step()
        self.assertTrue(a.blind and all(g["move"] is None for g in a.stories))
        have.append(1)
        a._sorted -= 11
        a.step()
        self.assertFalse(a.blind)
        self.assertGreater(next(g for g in a.stories if g["coins"] == ["ZEC"])["move"]["h1"], 15)

    def test_page_and_top(self):
        self.web.pages["cryptoast"] = rss([(NOW - 3 * H, "La Fed baisse ses taux", "https://cryptoast.fr/1"), (NOW - 60 * H, "La Fed parle des taux", "https://cryptoast.fr/2")])
        self.web.pages["jdc"] = rss([(NOW - 3 * H, "La Fed baisse ses taux, surprise", "https://journalducoin.com/1"), (NOW - 4 * H, "Une recette de cuisine", "https://journalducoin.com/2"), (NOW - 59 * H, "La Fed parle des taux et du dollar", "https://journalducoin.com/3"), (NOW - H, "Une rumeur sur Zcash", "https://journalducoin.com/4")])
        self.web.pages["decrypt"] = rss([(NOW - H, "Zcash note published by Anthropic", "https://decrypt.co/1")])
        self.web.pages["coindesk"] = rss([(NOW - H, "Zcash note published", "https://coindesk.com/1")])
        a = self.make()
        a.step()
        titles = lambda c: [g["title"] for g in a.page(c)["items"]]
        self.assertEqual(titles("ZEC"), ["Zcash note published"])
        self.assertEqual(titles("ECO"), ["La Fed baisse ses taux", "La Fed parle des taux"])
        self.assertIn("La Fed baisse ses taux", titles("BTC"))
        self.assertNotIn("Une recette de cuisine", titles(""))
        self.assertEqual([g["title"] for g in a.top(3)["items"]], ["La Fed baisse ses taux"])
        self.assertEqual(a.top(3, "ZEC")["items"], [])
        json.dumps(a.page(""))                                                                         # tout part tel quel vers la page
        self.assertNotIn("ids", a.page("")["items"][0])

    def test_one_broken_day_never_stops_the_thread(self):
        a = self.make()
        a.fetch = mock.Mock(side_effect=ValueError("abîmé"))
        a.step()
        self.assertEqual({f["error"] for f in a.feeds}, {"ValueError"})
        self.assertEqual(a.page("")["items"], [])

    def test_addresses(self):
        L = actu.feeds_for({"BTC": 1, "DOGE": 1})
        self.assertTrue(all(f["url"].startswith("https://") for f in L))
        self.assertIn("https://news.google.com/rss/search?q=DOGE%20crypto%20when%3A2d&hl=fr&gl=FR&ceid=FR:fr", [f["url"] for f in L])
        self.assertEqual(len({f["key"] for f in L}), len(L))


def story(level=3, h1=17.0, z=30.0, coins=("ZEC",), t=NOW - 10 * MIN, **kw):
    """odd suit z : un mouvement est anormal à partir de 4 fois l'habitude."""
    return {"id": "x", "ids": {"x", "y"}, "t": t, "title": "Zcash bondit", "url": "https://a.test/1", "src": "Cryptoast", "lang": "fr", "kind": "info", "wide": False, "coins": list(coins), "themes": ["techno"], "n": 6, "level": level, "on": coins[0] if coins else "BTC",
            "move": {"h1": h1, "done": False, "before": 0.1, "since": h1, "usual": 1.1, "z": z, "zb": 0.1, "near": 0.2, "zn": 0.1, "calm": True, "k": "h1", "odd": z >= nv.Z_BIG, "path": []},
            "sure": True, "truth": {"s": "ok", "label": "Vérifiée", "why": "2 sources indépendantes : Cryptoast, The Block.", "n": 2}, **kw}


class AlerteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.now, self.sent, self.good, self.trades, self.cfg = tmp.name, NOW, [], True, [], NS(news_telegram=True, telegram_on=True)

    def make(self):
        send = lambda text: (self.sent.append(text) or True, "") if self.good else (False, "coupé")
        self.errors = {}
        return na.NewsAlerts(self.dir, lambda: self.cfg, lambda: NS(send=send), lambda: self.trades, lambda s: 834.0, lambda: self.now, self.errors)

    def test_a_major_news_with_an_abnormal_move(self):
        a = self.make()
        a.tick([story()])
        self.assertEqual(self.sent[0].split("\n")[:5], ["🗞 Nouvelle majeure · ZEC", "« Zcash bondit »", "Cryptoast et 5 autres journaux, il y a 10 min.", "Vérifiée : 2 sources indépendantes : Cryptoast, The Block.", "ZEC +17,0 % depuis (d'habitude ±1,1 % en une heure)."])
        self.assertTrue(self.sent[0].endswith("https://a.test/1"))
        a.tick([story(ids={"y", "z"})])                                                               # même nouvelle, un article de plus
        self.make().tick([story()])                                                                   # terminal relancé
        self.assertEqual(len(self.sent), 1)

    def test_what_stays_silent(self):
        a = self.make()
        a.tick([story(level=2), story(z=1.0), story(t=NOW - 4 * H), story(move=None), story(coins=(), z=9.0)])
        self.assertEqual(self.sent, [])
        self.cfg.news_telegram = False
        a.tick([story()])
        self.cfg.news_telegram, self.cfg.telegram_on = True, False
        a.tick([story()])
        self.assertEqual(self.sent, [])

    def test_an_open_idea_is_told_which_way_it_goes(self):
        for side, h1, want in (("long", 17.0, "le prix va dans ton sens"), ("short", 17.0, "la nouvelle va contre toi"), ("long", -17.0, "la nouvelle va contre toi")):
            self.trades = [{"symbol": "ZECUSDT", "side": side, "stop": 700.0}]
            t = self.make().text(story(h1=h1), self.trades, NOW)
            self.assertIn(f"Ton idée en cours, {'achat' if side == 'long' else 'vente'} ZEC : {want}. Prix 834,00 $, stop 700,00 $.", t)
        a = self.make()
        a.tick([story(z=0.5, ids={"calme"})])                                                          # prix calme : prévenu quand même, l'idée est ouverte
        self.assertIn("pas de sens net pour l'instant", self.sent[0])

    def test_three_a_day_and_never_two_in_a_row(self):
        a = self.make()
        T = ["Zcash bondit", "Coinbase liste Zcash", "Grayscale dépose un dossier", "Une faille chez Electric", "Kraken ouvre", "Winklevoss investit", "Panne mondiale", "Miners protestent", "Genève autorise"]
        a.tick([story(ids={"1"}, title=T[0]), story(ids={"2"}, title=T[1])])
        self.assertEqual(len(self.sent), 1)
        for k in range(2, 9):
            self.now += 31 * MIN
            a.tick([story(ids={str(k)}, t=self.now, title=T[k])])
        self.assertEqual(len(self.sent), 3)
        self.now += DAY
        a.tick([story(ids={"99"}, t=self.now)])
        self.assertEqual(len(self.sent), 4)

    def test_already_said_in_an_idea(self):
        a = self.make()
        a.cited(story(level=2, ids={"petite"}))
        a.cited(story(ids={"dite"}))
        a.tick([story(ids={"dite", "autre"})])
        self.make().tick([story(ids={"dite"})])                                                       # retenu aussi après un redémarrage
        self.assertEqual(self.sent, [])
        a.tick([story(ids={"petite"})])                                                               # importante quand l'idée est partie, majeure depuis
        self.assertEqual(len(self.sent), 1)

    def test_the_same_story_told_otherwise(self):
        """Le 22 décembre 2026, six titres différents racontaient la même histoire : un seul message."""
        a = self.make()
        later = lambda title, k, **kw: (setattr(self, "now", self.now + 40 * MIN), a.tick([story(ids={k}, t=self.now, title=title, **kw)]))
        later("Zcash bondit après les notes d'Anthropic", "1")
        later("Anthropic fait grimper Zcash de 25 %", "2")
        self.assertEqual(len(self.sent), 1)
        later("Anthropic fait grimper Bitcoin", "3", coins=("BTC",))                                   # une autre crypto
        later("Zcash : une plateforme piratée", "4")                                                   # une autre histoire
        self.assertEqual(len(self.sent), 3)
        self.now += DAY - 160 * MIN + 40 * MIN
        later("Zcash : Anthropic publie la suite", "5")                                                # le lendemain
        self.assertEqual(len(self.sent), 4)
        self.sent.clear()
        b = na.NewsAlerts(self.dir + "/b", lambda: self.cfg, lambda: NS(send=lambda t: (self.sent.append(t) or True, "")), lambda: [], lambda s: 1.0, lambda: self.now)
        b.cited(story(ids={"8"}, title="Anthropic salue Zcash"))                                        # dite dans une idée : pas répétée avec d'autres mots
        b.tick([story(ids={"9"}, title="Les notes d'Anthropic et Zcash", t=self.now)])
        self.assertEqual(self.sent, [])

    def test_other_titles_of_the_same_hour(self):
        """Le terminal ne sait pas quelle nouvelle a fait bouger le prix : il cite aussi les autres titres du moment."""
        g, o = story(), lambda i, n=1, h=0.0, **kw: story(id=i, ids={i}, title=i, src="S", n=n, t=NOW - 10 * MIN - int(h * H), **kw)
        L = [g, o("petit"), o("gros", 4), o("moyen", 2), o("ancien", 9, 1.1), o("avis", 9, kind="avis"), o("Solana", 9, coins=("SOL",))]
        t = self.make().text(g, [], NOW, L).splitlines()
        self.assertEqual(t[5:9], ["", "Au même moment :", "« gros » (S et 3 autres journaux)", "« moyen » (S et 1 autre journal)"])
        self.assertNotIn("Au même moment :", self.make().text(g, [], NOW, [g]))
        self.assertIn("« pile une heure »", self.make().text(g, [], NOW, [g, o("pile une heure", 1, 1.0)]))
        L = [o("premier", 1, 0.5), o("deuxième", 1, 0.2), o("troisième", 1, 0.1)]
        self.assertEqual([x[2:-6] for x in self.make().text(g, [], NOW, L).splitlines() if x.endswith("(S)")], ["troisième", "deuxième"])      # à égalité, les plus récents ; deux au plus
        self.assertEqual(self.make().text(story(coins=("BTC", "ETH", "SOL", "ZEC")), [], NOW).splitlines()[0], "🗞 Nouvelle majeure · BTC, ETH, SOL")

    def test_exact_limits(self):
        for g, sent in ((story(z=4.0), 1), (story(z=3.9), 0), (story(t=NOW - 3 * H), 1), (story(t=NOW - 3 * H - 1), 0), (story(coins=(), z=9.0), 0)):
            self.sent.clear()
            a = self.make()
            a._save = lambda: None
            a.tick([g])
            self.assertEqual(len(self.sent), sent, g)
        quiet = story(z=0.0, h1=0.1)
        quiet["move"].update(zb=4.0, k="before", odd=True)
        a.s.update(last={}, said=[])
        a.tick([quiet])                                                                               # le prix avait déjà bougé avant la parution
        self.assertEqual(len(self.sent), 1)
        b = story(ids={"b"}, t=NOW, title="Une plateforme retire Zcash")
        a.tick([b])
        self.now += 30 * MIN - 1
        a.tick([b])
        self.assertEqual(len(self.sent), 1)
        self.now += 1
        a.tick([b])                                                                                   # une demi-heure pile
        self.assertEqual(len(self.sent), 2)

    def test_a_fed_news_touches_every_open_idea(self):
        self.trades = [{"symbol": s + "USDT", "side": "long", "stop": 1.0} for s in ("SOL", "BTC", "ETH", "ZEC")]
        g = story(coins=(), h1=-3.0)
        g.update(themes=["fed"], on="BTC")
        self.make().tick([g])
        self.assertTrue(self.sent[0].startswith("🗞 Nouvelle majeure\n"))
        self.assertEqual([x.split(" : ")[0] for x in self.sent[0].splitlines() if x.startswith("Ton idée")], ["Ton idée en cours, achat SOL", "Ton idée en cours, achat BTC", "Ton idée en cours, achat ETH"])
        self.assertIn("achat BTC : la nouvelle va contre toi", self.sent[0])
        self.assertIn("achat SOL : pas de sens net", self.sent[0])

    def test_words_for_the_outlets(self):
        self.assertEqual([na.who({"src": "A", "n": n}) for n in (1, 2, 3)], ["A", "A et 1 autre journal", "A et 2 autres journaux"])
        self.assertEqual((na.did({"on": "ZEC", "move": None}), na.did({"on": "ZEC"})), ("", ""))
        g = story()
        self.assertIn("ZEC +17,0 % depuis", na.did(g))
        g["move"].update(k="before", before=20.0)
        self.assertIn("avait déjà fait +20,0 %", na.did(g))
        g["move"].update(k="near", near=-6.0)
        self.assertEqual(na.did(g), "ZEC −6,0 % au moment de la parution (d'habitude ±1,1 % en une heure)")
        t = self.make().text(story(move=None), [{"symbol": "ZECUSDT", "side": "long", "stop": 700.0}], NOW)
        self.assertEqual(t.splitlines()[4:6], ["", "Ton idée en cours, achat ZEC : pas de sens net pour l'instant. Prix 834,00 $, stop 700,00 $."])

    def test_refused_then_sent(self):
        a, self.good = self.make(), False
        a.tick([story()])
        self.assertIn("actualité Telegram", self.errors)
        self.good = True
        a.tick([story()])
        self.assertEqual((len(self.sent), self.errors), (1, {}))

    def test_move_already_made_before_the_news(self):
        g = story(z=0.4)
        g["move"].update(before=22.0, zb=12.0, k="before", odd=True)
        self.assertEqual(na.did(g), "ZEC avait déjà fait +22,0 % dans les 3 heures d'avant")
        g["move"].update(z=9.0, done=True, k="h1")
        self.assertEqual(na.did(g), "ZEC +17,0 % dans l'heure (d'habitude ±1,1 % en une heure)")


class IdeeTest(PilotTests):
    """Le message d'une idée dit l'actualité de la crypto."""

    def news(self, *L, first=True, ok=1):
        return NS(first_pass=first, feeds=[{"ok": ok}], recent=lambda c, h: [g for g in L if nv.about(g, c)])

    def words(self, *L, **kw):
        """Les deux textes du message (sans image, et sous l'image)."""
        a = self.app(FakeRadar())
        a.actu = self.news(*L, **kw)
        png, cap, full = a.ideas.compose(self.rec(), T0 + 60_000)
        self.assertTrue(png.startswith(b"\x89PNG"))
        return cap, full

    def test_news_against_the_idea_comes_first(self):
        for t in self.words(story(coins=("BTC",), t=T0 - H, title="Le Bitcoin bondit")):
            self.assertEqual(t.split("\n")[3], "⚠️ Une nouvelle majeure va contre cette idée : mets moins gros, ou attends la prochaine.")
            self.assertIn("Actualité : « Le Bitcoin bondit » (Cryptoast et 5 autres journaux, il y a 1 h, vérifiée), BTC +17,0 % depuis (d'habitude ±1,1 % en une heure) : elle va contre l'idée.", t)
        self.assertNotIn("⚠️", self.words(story(level=2, coins=("BTC",), t=T0 - H))[1])                  # importante, pas majeure : dite, sans alarme

    def test_news_with_the_idea(self):
        t = self.words(story(coins=("BTC",), t=T0 - H, h1=-17.0))[1]
        self.assertNotIn("va contre", t)
        self.assertIn("elle va dans le sens de l'idée", t)

    def test_quiet_or_unread(self):
        self.assertIn("Actualité : aucune grosse nouvelle vérifiée sur BTC depuis 3 jours.", self.words()[1])
        self.assertNotIn("Actualité", self.words(ok=None)[1])                                         # aucun journal lu : on ne dit pas « rien »
        self.assertNotIn("Actualité", self.words(first=False)[1])

    def test_the_idea_waits_for_the_first_reading(self):
        a = self.app(FakeRadar([swing_idea()]))
        a.desk.compose = a.ideas.compose
        a.actu = self.news(first=False)
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertEqual(self.n.sent, [])
        a.actu.first_pass = True
        a.ideas.cycle(a.service, ["BTCUSDT"])
        self.assertIn("aucune grosse nouvelle", self.n.sent[0])

    def test_the_cited_news_is_marked_as_said(self):
        a, seen = self.app(FakeRadar()), []
        a.newsalerts, g = NS(cited=seen.append), story(coins=("BTC",), t=T0)
        a.actu = self.news(g)
        a.ideas.compose(self.rec(), T0 + 60_000)
        self.assertEqual(seen, [g])

    def test_the_most_important_is_cited(self):
        a = self.app(FakeRadar())
        big, bad, old = story(coins=("BTC",), h1=-9.0, title="majeure"), story(coins=("BTC",), level=2, title="contre"), story(coins=("BTC",), level=2, h1=-5.0, title="pour")
        pick = lambda *L: (setattr(a, "actu", self.news(*L)), a.ideas.news({"symbol": "BTCUSDT", "side": "short"}, NOW))[1]["title"]
        self.assertEqual((pick(bad, big, old), pick(old, bad)), ("majeure", "contre"))


for _name in [n for n in dir(PilotTests) if n.startswith("test_")]:                                    # les essais du pilote ne sont pas rejoués ici
    setattr(IdeeTest, _name, None)


class ServeurTest(unittest.TestCase):
    def test_route_settings_and_reasons(self):
        web = FakeNews({"coindesk": rss([(int(time.time() * 1000) - H, "Zcash note published", "https://coindesk.com/1")])})
        self.addCleanup(web.close)
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            env = Path(d) / ".env"
            env.write_text("")
            app = server.App(Config(source="simulated", symbols=("BTCUSDT", "ZECUSDT"), data_dir=d, port=0, news_base=web.base), env_path=env)
            srv = server.serve(app)
            import threading
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                get = lambda q: json.load(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/news{q}"))
                app.actu.step()
                r = get("?coin=zecusdt")
                self.assertEqual((r["ready"], r["coin"], [g["title"] for g in r["items"]], r["coins"], r["wait"]), (True, "ZEC", [], ["BTC", "ZEC"], 1))            # V75 : un seul journal : pas encore montrée
                web.pages["decrypt"] = rss([(int(time.time() * 1000) - H, "Zcash note published by Anthropic", "https://decrypt.co/1")])
                for f in app.actu.feeds:
                    f["next"] = 0
                app.actu._sorted = 0.0
                app.actu.step()
                self.assertEqual([(g["title"], g["n"]) for g in get("?coin=ZEC")["items"]], [("Zcash note published", 2)])
                self.assertEqual((get("?coin=INCONNU")["coin"], get("?top=2")["items"]), ("", []))
                self.assertTrue(app.get_settings()["newsTelegram"] if hasattr(app, "get_settings") else True)
                app.actu = None
                self.assertEqual(get("")["why"], "elle n'est lue qu'avec les données réelles")
                app.cfg.news_on = False
                self.assertEqual(get("")["why"], "lecture coupée dans les réglages")
            finally:
                srv.shutdown()
                srv.server_close()
                app.shutdown()

    def test_the_terminal_starts_and_stops_the_reader(self):
        web = FakeNews({"coindesk": rss([(int(time.time() * 1000) - H, "Zcash note published", "https://a.test/1")])})
        self.addCleanup(web.close)
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=d, port=0, news_base=web.base), env_path=None)
            try:
                self.assertIsNone(app.actu.thread)                                                    # à la création : aucune connexion
                app.start_background()
                end = time.time() + 20
                while time.time() < end and not app.actu.first_pass:
                    time.sleep(0.1)
                self.assertTrue(app.actu.first_pass)
                self.assertEqual(web.hits["coindesk"], 1)
                old = app.actu
                app._install(app.cfg)                                                                 # réglages changés : l'ancien s'arrête, le nouveau part
                self.assertTrue(old.stop_ev.is_set() and app.actu is not old and app.actu.thread.is_alive())
            finally:
                app.shutdown()
            app.actu.thread.join(10)
            self.assertFalse(app.actu.thread.is_alive())

    def test_the_data_check_watches_the_news(self):
        web = FakeNews({"coindesk": rss([(NOW - H, "Zcash note published", "https://a.test/1")])}, other=503)
        self.addCleanup(web.close)
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=d, port=0, news_base=web.base), env_path=None)
            try:
                row = lambda: next((x for g in checkup.gather(app, "BTCUSDT")["groups"] if g["id"] == "macro" for x in g["rows"] if x["id"] == "news"), None)
                a = app.actu
                app.actu = None
                self.assertIsNone(row())
                app.actu, a.now_ms = a, app.service.source.now_ms
                self.assertNotEqual(row()["state"], "ok")                                             # rien de lu encore
                a.step()
                x = row()
                self.assertEqual(x["state"], "ok", x)
                self.assertIn("1 source sur ", json.dumps(x, ensure_ascii=False))
                web.pages["coindesk"] = 503
                for f in a.feeds:
                    f["next"], f["ok"] = 0, f["ok"] and f["ok"] - H
                a.step()
                x = row()
                self.assertNotEqual(x["state"], "ok")
                self.assertIn("HTTP 503", json.dumps(x, ensure_ascii=False))
            finally:
                app.shutdown()

    def test_only_with_real_data(self):
        sv = NS(recent_m5=None, last_price=None, source=NS(now_ms=lambda: NOW))
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            self.assertIsNone(server.default_actu(Config(source="simulated", data_dir=d), sv))
            self.assertIsNone(server.default_actu(Config(source="binance", news_on=False, data_dir=d), sv))
            self.assertEqual(server.default_actu(Config(source="binance", data_dir=d), sv).feeds[0]["url"][:8], "https://")
            p = Path(d) / ".env"
            p.write_text("TERMINAL_NEWS=0\nTERMINAL_NEWS_TELEGRAM=non\n")
            with mock.patch.dict("os.environ", clear=False):
                c = load_config(p)
            self.assertEqual((c.news_on, c.news_telegram), (False, False))


class EcranTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(PAGE + r"""
ctx.window = ctx; load('viz.js', 'macro.js'); const M = get('Macro')._, lt = LTF({api: () => Promise.reject(new Error('non'))}); M.set({LT: lt}); M.setTab('news');
const w = h => clean(h).replace(/\s+/g, ' '), path = Array.from({length: 20}, (_, i) => [NOW - (20 - i) * 6e5, 100 + i]);
const G = o => ({id: 'a', t: NOW - 2 * H1, last: NOW, title: 'Zcash <b>bondit</b>', url: 'https://a.test/1', src: 'Cryptoast', lang: 'fr', coins: ['ZEC'], themes: ['techno'], theme: 'Technique et sécurité', n: 6, kind: 'info', on: 'ZEC', level: 3, sure: true, truth: {s: 'ok', label: 'Vérifiée', why: '2 sources indépendantes : Cryptoast, CoinDesk.', n: 2},
  move: {h1: 17.07, done: true, before: 0.5, near: 0.3, since: 12.3, usual: 1.1, z: 15, zb: 0.4, zn: 0.2, calm: true, k: 'h1', odd: true, path}, more: [{t: NOW - H1, title: 'Zcash rallies', url: 'https://b.test/2', src: 'CoinDesk', lang: 'en'}], ...o});
out.row = M.nwRow(G({})); out.words = w(out.row); out.small = M.nwRow(G({}), true);
const mv = o => ({move: {...G({}).move, h1: 0.2, z: 0.3, ...o}});
out.before = w(M.nwRow(G(mv({before: 22, zb: 9, k: 'before'})))); out.near = w(M.nwRow(G(mv({near: -6, zn: 5, k: 'near'})))); out.calm = M.nwRow(G(mv({odd: false}))); out.vague = w(M.nwRow(G({vague: true, at: null, move: null, t: NOW - 26 * H1, more: [{t: 1, at: null, title: 'Z', url: 'https://b.test/2', src: 'Google', lang: 'fr'}]}))); out.mute = w(M.nwRow(G({move: {...G({}).move, since: null}})));
out.fresh = w(M.nwRow(G({move: {h1: 4.2, done: false, before: 0.5, since: 4.2, usual: 1.1, z: 3, k: 'h1', odd: false, path: []}}))); out.noMove = w(M.nwRow(G({move: null, n: 1, level: 1}))); out.trap = M.nwRow(G({url: 'javascript:alert(1)', more: []}));
const D = o => ({ready: true, now: NOW, read: NOW - 2e4, first: true, coins: ['BTC', 'ZEC', 'HYPE'], coin: 'BTC', days: 7, items: [], sources: [{name: 'CoinDesk', ok: NOW, good: 1, of: 1, error: null}, {name: 'SEC', ok: null, good: 0, of: 1, error: 'HTTP 403'}], ...o});
const list = o => { M.nw.d = o; return w(M.nwList()); };
out.wait = list(null); out.off = list({ready: false, why: 'lecture coupée dans les réglages'}); out.none = list(D({})); out.dead = list(D({read: null})); out.first = list(D({read: null, first: false}));
const L = [G({}), G({id: 'b', level: 1, title: 'Ordinaire', t: NOW - 26 * H1})]; out.some = list(D({items: L})); out.ordinary = list(D({items: [L[1]]})); M.nw.all = true; out.all = list(D({items: L})); M.nw.all = false;
M.nw.d = D({items: L}); out.bar = w(M.nwBar()); out.side = w(M.nwSide()); M.nw.d = D({read: NOW - 36e5}); out.stale = w(M.nwBar()); out.sideNone = w(M.nwSide());
out.coin = [M.nwCoin()]; M.nw.coin = 'ZEC'; out.coin.push(M.nwCoin()); lt.st.symbol = 'HYPEUSDT'; out.coin.push(M.nwCoin()); M.nw.coin = ''; out.coin.push(M.nwCoin()); lt.st.symbol = 'DOGEUSDT'; out.coin.push(M.nwCoin());
M.nw.top = {ready: true, now: NOW, coins: ['BTC'], items: [1, 2, 3, 4].map(i => G({id: 'k' + i, more: undefined}))}; out.top = (M.nwTop().match(/href="#\/macro\/news"/g) || []).length; M.nw.top = {ready: true, items: []}; out.topNone = M.nwTop();
""")

    def test_a_line(self):
        self.assertIn("Zcash &lt;b&gt;bondit&lt;/b&gt;", self.r["row"])
        for x in ("Majeure", "Cryptoast et 5 autres", "il y a 2 h", "Technique et sécurité", "+17,1 %", "ZEC en 1 heure", "ZEC : +17,1 % entre 10 minutes avant la parution et une heure après ; d'habitude, ±1,1 % en une heure.", "Depuis la parution : +12,3 %."):
            self.assertIn(x, self.r["words"])
        self.assertEqual(self.r["row"].count('rel="noopener noreferrer"'), 2)
        self.assertRegex(self.r["row"], r"</span><svg|</span><span class=.spark")
        self.assertTrue(self.r["small"].startswith('<a class="nw l3"'))
        self.assertIn("+22,0 %ZEC dans les 3 h d'avant", self.r["before"])
        self.assertIn("−6,0 %ZEC à la parution", self.r["near"])
        self.assertTrue("+17,1 %" in self.r["mute"] and "Depuis la parution" not in self.r["mute"])
        self.assertRegex(self.r["vague"], r"^–Zcash.* · 22 déc\. · .*Cryptoast *Z *Google *$")            # jour seulement : jamais une heure inventée
        self.assertIn('class="nw-e"', self.r["calm"])                                                  # mouvement ordinaire : ni couleur, ni courbe
        self.assertIn("</small></span><i></i>", self.r["calm"])
        self.assertIn("ZEC : +4,2 % depuis la parution ; d'habitude, ±1,1 % en une heure.", self.r["fresh"])       # moins d'une heure : la phrase n'est dite qu'une fois
        self.assertNotIn("Depuis la parution", self.r["fresh"])
        self.assertNotIn("%", self.r["noMove"])
        self.assertNotIn("javascript:", self.r["trap"])

    def test_each_state_says_what_happens(self):
        r = self.r
        self.assertIn("Lecture des journaux", r["wait"])
        self.assertIn("lecture coupée dans les réglages", r["off"])
        self.assertIn("Rien de vérifié pour l'instant", r["none"])
        self.assertIn("Aucun journal ne répond", r["dead"])
        self.assertIn("Lecture des journaux", r["first"])
        self.assertIn("1 nouvelle ordinaire vérifiée : clique", r["ordinary"])
        self.assertTrue("Ordinaire" not in r["some"] and "Aujourd'hui" in r["some"] and "Hier" not in r["some"])
        self.assertTrue("Ordinaire" in r["all"] and "Hier" in r["all"])
        self.assertIn("en direct · 1 source sur 2", r["bar"])
        self.assertIn("dernière lecture il y a 1 h", r["stale"].replace("60 min", "1 h"))
        self.assertIn("HTTP 403", r["side"])
        self.assertIn("Aucun mouvement anormal", r["sideNone"])

    def test_the_filter_follows_the_chart(self):
        self.assertEqual(self.r["coin"], ["BTC", "ZEC", "HYPE", "", ""])
        self.assertEqual((self.r["top"], self.r["topNone"]), (4, ""))


if __name__ == "__main__":
    unittest.main()
