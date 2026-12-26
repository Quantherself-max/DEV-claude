"""V75 : la vérité des nouvelles (engine/verite.py). Une fausse nouvelle ne doit jamais entrer dans les analyses. Quatre vraies affaires (2021, 2023, 2024, 2025) sont
rejouées minute par minute avec des titres du même genre ; les autres titres sont inventés."""
from __future__ import annotations
import json
import tempfile
import unittest
from types import SimpleNamespace as NS

from alerts import newsalert as na
from engine import nouvelles as nv
from engine import verite as ve
from ingest import actu
from tests.fakenews import FakeNews, google, plan, rss
from tests.test_v74_actu import NOW, TMP_KW, prices, story

MIN, H, DAY = nv.MIN, nv.HOUR, nv.DAY


def a(m, title, site, summary="", src=None, lang="en"):
    """Article paru `m` minutes après NOW sur ce site."""
    return {"id": f"{site}|{m}|{title}", "t": int(NOW + m * MIN), "title": title, "url": f"https://{site}/a{abs(hash(title))}", "src": src or site, "lang": lang, "site": site, "cite": ve.cited(title, summary, ve.known(site)[0])}


def at(L, m, P=None):
    """Nouvelles telles que le terminal les voit `m` minutes après NOW."""
    t = int(NOW + m * MIN)
    return nv.stories(nv.group([x for x in L if x["t"] <= t]), P or {}, t)


def state(L, m, P=None):
    """État de l'histoire la plus ancienne."""
    return min(at(L, m, P), key=lambda g: g["t"])["truth"]["s"]


FAUX = {
    "Walmart et le Litecoin, 13 septembre 2021": [
        a(0, "Walmart announces major partnership with Litecoin", "cryptoslate.com"), a(4, "Walmart to accept Litecoin payments at all online stores", "cnbc.com"), a(6, "Walmart partners with Litecoin, coin jumps 30%", "reuters.com"),
        a(9, "Litecoin soars on Walmart partnership", "coindesk.com"), a(75, "Walmart says Litecoin partnership press release is fake", "cnbc.com"), a(90, "Litecoin tumbles after fake Walmart partnership announcement", "reuters.com")],
    "ETF de BlackRock, 16 octobre 2023": [
        a(0, "SEC approves BlackRock's iShares spot Bitcoin ETF", "cointelegraph.com"), a(3, "SEC Approves BlackRock Spot Bitcoin ETF: Cointelegraph", "benzinga.com"), a(6, "Bitcoin jumps as SEC approves BlackRock spot bitcoin ETF", "fxstreet.com"),
        a(9, "SEC approves iShares spot bitcoin ETF, Cointelegraph reports", "reuters.com"), a(38, "BlackRock says its spot bitcoin ETF application is still under review, denies report of approval", "coindesk.com"),
        a(45, "Bitcoin spikes 10% on false report of BlackRock ETF approval", "decrypt.co")],
    "compte X de la SEC, 9 janvier 2024": [
        a(0, "SEC approves spot bitcoin ETFs for listing on national securities exchanges", "coindesk.com"), a(1, "SEC approves bitcoin ETFs in watershed for crypto market", "reuters.com"), a(2, "US SEC approves spot bitcoin ETFs for the first time", "bloomberg.com"),
        a(4, "SEC approves spot bitcoin ETFs", "theblock.co"), a(15, "SEC's X account compromised to post fake spot bitcoin ETF approval", "theblock.co"), a(20, "SEC says has not yet granted approval of spot bitcoin ETFs", "bloomberg.com")],
    "pause des droits de douane, 7 avril 2025": [
        a(0, "Trump considering 90-day pause in tariffs for all countries except China, Hassett says", "benzinga.com"), a(4, "Trump is considering a 90-day tariff pause for all countries except China, Hassett says", "cnbc.com"),
        a(8, "Trump considering 90-day pause on tariffs for all countries except China, CNBC reports", "reuters.com"), a(24, "White House calls report of 90-day tariff pause 'fake news'", "cnbc.com"),
        a(40, "Reuters retracts bogus report that Trump was considering tariffs pause", "axios.com")]}


class FaussesTest(unittest.TestCase):
    def test_the_four_great_fakes_never_enter(self):
        """À chaque minute, aucune des quatre fausses nouvelles n'est donnée pour vraie ; et chacune finit démentie."""
        for name, L in FAUX.items():
            for m in list(range(0, 180, 2)) + [400, 1000, 2000]:
                for g in at(L, m):
                    first = min(x["t"] for x in L if x["id"] in g["ids"])
                    if not ve.denies(g["title"]):
                        self.assertFalse(g["sure"], (name, m, g["title"], g["truth"], first))
            self.assertEqual(state(L, 180), "den", name)

    def test_the_denial_is_shown(self):
        g = min(at(FAUX["ETF de BlackRock, 16 octobre 2023"], 60), key=lambda g: g["t"])
        self.assertEqual((g["truth"]["label"], g["truth"]["den"]["src"]), ("Démentie", "coindesk.com"))
        self.assertIn("denies report", g["truth"]["den"]["title"])
        self.assertFalse(ve.denies(g["title"]))                                                       # l'histoire garde son titre à elle, pas celui du démenti


class RegleTest(unittest.TestCase):
    T = "Zcash foundation unveils halving calendar"

    def test_who_is_enough(self):
        """La table de la vérification, une ligne par cas."""
        T, S = self.T, "Kraken hacked for $40 million in Zcash"
        same = lambda *sites, t=T, step=1: [a(k * step, t + " " + "abcdefgh"[k] * 4, s) for k, s in enumerate(sites)]
        for name, L, m, want in (
                ("un journal reconnu", same("coindesk.com"), 600, "one"), ("deux rédactions", same("coindesk.com", "decrypt.co"), 2, "ok"), ("une rédaction et un journal connu", same("coindesk.com", "u.today"), 2, "ok"),
                ("deux journaux connus sans rédaction", same("u.today", "newsbtc.com"), 600, "one"), ("un inconnu", same("blog-inconnu.com"), 600, "none"), ("dix inconnus", same(*[f"site{k}.com" for k in range(8)]), 600, "none"),
                ("une rédaction et des inconnus", same("coindesk.com", "x1.com", "x2.com", "x3.com"), 600, "one"), ("deux sites du même groupe", same("wsj.com", "barrons.com"), 600, "one"),
                ("quatre journaux connus, tôt", same("u.today", "newsbtc.com", "crypto.news", "bitcoinist.com"), 60, "held"), ("quatre journaux connus, deux heures après", same("u.today", "newsbtc.com", "crypto.news", "bitcoinist.com"), 121, "ok"),
                ("annonce sensible, deux rédactions, tôt", same("coindesk.com", "decrypt.co", t=S), 59, "held"), ("annonce sensible, une heure après", same("coindesk.com", "decrypt.co", t=S), 60, "ok"),
                ("publiée par l'organisme", [a(0, "Federal Reserve issues FOMC statement", "federalreserve.gov")], 0, "off")):
            self.assertEqual(state(L, m), want, name)

    def test_repeating_is_not_confirming(self):
        """Dix journaux qui citent le même n'en font qu'un ; un titre recopié mot pour mot aussi."""
        T = "Grayscale plans a Zcash trust"
        L = [a(0, T, "bloomberg.com"), a(3, T + ", Bloomberg reports", "decrypt.co"), a(5, T + " (Bloomberg)", "coindesk.com")]
        self.assertEqual(ve.roots(L), {"bloomberg": ve.PRESS})
        self.assertEqual(len(ve.roots([a(0, self.T, "coindesk.com"), a(9, self.T.upper(), "decrypt.co")])), 1)
        g = at(L[:2], 30)[0]
        self.assertEqual((g["truth"]["s"], g["truth"]["n"]), ("one", 1))
        self.assertIn("une seule source", g["truth"]["why"])
        self.assertEqual((state(L, 119), state(L, 121)), ("held", "ok"))                              # reprise par trois journaux : deux heures sans démenti

    def test_a_social_network_proves_nothing(self):
        L = [a(0, "Solana founder announces retirement in X post", "coindesk.com"), a(5, "Solana founder announces retirement on X", "decrypt.co")]
        g = at(L, 60)[0]
        self.assertFalse(g["sure"])
        self.assertIn("réseau social", g["truth"]["why"])

    def test_conditional_titles_need_more(self):
        L = [a(0, "Zcash could join Coinbase index, sources say", "coindesk.com"), a(2, "Zcash may join Coinbase index", "decrypt.co")]
        self.assertFalse(at(L, 600)[0]["sure"])

    def test_the_reason_is_in_plain_words(self):
        S = "Kraken hacked for $40 million in Zcash"
        L = [a(0, S, "coindesk.com", src="CoinDesk"), a(1, S + " by thieves", "decrypt.co", src="Decrypt")]
        g = at(L, 20)[0]
        self.assertEqual((g["truth"]["why"], g["truth"]["until"]), ("2 sources indépendantes, mais l'annonce est sensible : encore 40 min sans démenti avant de compter dans les analyses.", NOW + H))
        self.assertEqual(at(L, 61)[0]["truth"]["why"], "2 sources indépendantes : CoinDesk, Decrypt. Aucun démenti.")
        self.assertEqual(at(L[:1], 61)[0]["truth"]["why"], "Seul CoinDesk la donne pour l'instant.")
        self.assertEqual((ve.names(["A"]), ve.names(list("ABC")), ve.names(list("ABCD")), ve.names(list("ABCDE"))), ("A", "A, B, C", "A, B, C et 1 autre", "A, B, C et 2 autres"))

    def test_words_while_waiting(self):
        four = [a(k, self.T + " " + w, s) for k, (w, s) in enumerate((("today", "u.today"), ("now", "newsbtc.com"), ("soon", "crypto.news"), ("again", "bitcoinist.com")))]
        why = lambda L, m: at(L, m)[0]["truth"]["why"]
        self.assertEqual(why(four, 30), "4 journaux connus, mais pas encore deux rédactions reconnues : encore 1,5 h sans démenti avant de compter dans les analyses.")
        self.assertEqual(why(four, 31), "4 journaux connus, mais pas encore deux rédactions reconnues : encore 89 min sans démenti avant de compter dans les analyses.")
        self.assertEqual(why(four, 121), "4 journaux connus, aucun démenti en plus de deux heures : u.today, newsbtc.com, crypto.news et 1 autre.")
        self.assertEqual(why(four[:2], 30), "2 journaux connus, mais aucune rédaction reconnue ne la confirme encore.")
        T = "Grayscale plans a Zcash trust"
        one = [a(0, T, "bloomberg.com"), a(0, T + ", Bloomberg reports", "decrypt.co"), a(0, T + " (Bloomberg)", "coindesk.com")]
        self.assertEqual((why(one, 0), why(one[:2], 0)), ("3 journaux, mais une seule source : encore 2 h sans démenti avant de compter dans les analyses.", "2 journaux, mais une seule source."))
        self.assertEqual(at(one, 0)[0]["truth"]["until"], NOW + 2 * H)
        self.assertEqual(why([a(0, "Zcash could join Coinbase index", "coindesk.com"), a(2, "Zcash may join Coinbase index", "decrypt.co")], 9), "Seul coindesk.com la donne pour l'instant.")       # un conditionnel ne confirme rien
        mix = lambda n: [a(k, "Visa to integrate Zcash payments " + "xyzvw"[k] * 4 if k < n else "Visa Zcash payments " + "xyzvw"[k] * 4, s) for k, s in enumerate(("coindesk.com", "decrypt.co", "theblock.co", "dlnews.com"))]
        self.assertEqual((state(mix(2), 70), state(mix(1), 70), state(mix(1)[:3], 70)), ("held", "ok", "held"))        # partenariat : si un titre sur trois au moins le dit
        soft = [a(k, "Zcash could join Coinbase index " + "xyzv"[k] * 4, s) for k, s in enumerate(("coindesk.com", "decrypt.co", "theblock.co"))]
        self.assertEqual((state(soft[:2], 200), state(soft, 200)), ("one", "one"))                       # rien que du conditionnel : jamais un fait établi, même à trois
        firm = lambda n: soft[:2] + [a(5 + k, "Zcash joins Coinbase index " + "xyz"[k] * 4, s) for k, s in enumerate(("theblock.co", "dlnews.com", "bloomberg.com")[:n])]
        self.assertEqual([state(firm(n), 200) for n in (1, 2, 3)], ["one", "ok", "ok"])                  # il faut deux journaux qui l'affirment
        self.assertEqual(at(firm(2), 200)[0]["title"], "Zcash joins Coinbase index xxxx")
        L = [soft[0], a(5, "Zcash joins Coinbase index", "theblock.co"), a(6, "Zcash joins Coinbase index list", "blog-inconnu.com")]
        self.assertEqual((state(L, 200), why(L, 200)), ("one", "Titre au conditionnel, en forme de question, ou qui mélange deux nouvelles dont une seule est recoupée : rien d'établi."))
        two = [a(0, "Zcash halving calendar, Cointelegraph reports", "decrypt.co"), a(1, "Zcash halving calendar out", "cointelegraph.com"), a(2, "Zcash halving calendar set", "u.today")]
        self.assertEqual(why(two, 30), "3 journaux connus, mais pas encore deux rédactions reconnues : encore 1,5 h sans démenti avant de compter dans les analyses.")

    def test_a_partnership_waits_two_hours(self):
        L = [a(0, "Visa to integrate Zcash payments", "coindesk.com"), a(1, "Visa to integrate Zcash in wallets", "decrypt.co")]
        self.assertEqual((state(L, 119), state(L, 120)), ("held", "ok"))


class SourceTest(unittest.TestCase):
    def test_who_owns_a_site(self):
        for site, want in (("www.coindesk.com", ("coindesk", 2)), ("fr.beincrypto.com", ("beincrypto", 1)), ("news.bbc.co.uk", ("bbc", 2)), ("federalreserve.gov", ("federalreserve", 3)), ("coindesk.com.evil.io", ("evil.io", 0)),
                           ("coindesk-news.com", ("coindesk-news.com", 0)), ("", ("?", 0))):
            self.assertEqual(ve.known(site), want, site)
        self.assertEqual([ve.base(h) for h in ("www.bbc.co.uk", "bbc.co.uk", "a.b.exemple.com", "exemple.co", "x.exemple.fr", "WWW.Exemple.com")], ["bbc.co.uk", "bbc.co.uk", "exemple.com", "exemple.co", "exemple.fr", "exemple.com"])
        self.assertTrue(ve.same("www.bbc.co.uk", "bbc.com"))
        self.assertFalse(ve.same("coindesk.com", "decrypt.co") or ve.same("a.com", "b.com"))

    def test_the_cited_outlet(self):
        for t, s, want in (("BlackRock ETF approved, Cointelegraph reports", "", "cointelegraph"), ("Fed to cut rates: WSJ", "", "dowjones"), ("Fed set to cut", "The move was first reported by the Financial Times.", "ft"), ("Selon Bloomberg, la Fed hésite", "", "bloomberg"),
                           ("Coinbase buys a bank", "", ""), ("Fed set to cut", "In a post on X, the chair said", "x"), ("CoinDesk wins a prize", "", "")):
            self.assertEqual(ve.cited(t, s, "decrypt"), want, t)
        self.assertEqual(ve.cited("Fed to cut rates, Reuters reports", "", "reuters"), "")                  # il ne se cite pas lui-même

    def test_a_borrowed_name_or_a_foreign_link_is_refused(self):
        """« Bloomberg » sur un site qui n'est pas le sien ; un lien qui sort du site du journal ; un vieil article remis en avant."""
        S = {"key": "g", "name": "Google Actualités", "lang": "en", "search": True}
        L = nv.parse(google([(NOW - H, "Zcash approved by the bank", "https://news.google.com/1", "Bloomberg", "bloomberg-crypto.io"), (NOW - H, "Zcash upgrade is live now", "https://news.google.com/2", "Bloomberg", "www.bloomberg.com")]), S, NOW)
        self.assertEqual([(x["title"], x["site"]) for x in L], [("Zcash upgrade is live now", "bloomberg.com")])
        F = {"key": "coindesk", "name": "CoinDesk", "lang": "en", "search": False, "site": "coindesk.com"}
        L = nv.parse(rss([(NOW - H, "Bon lien", "https://www.coindesk.com/a"), (NOW - H, "Lien étranger", "https://evil.io/a"), (NOW - H, "Vieil article", "https://www.coindesk.com/2023/10/16/old/")]), F, NOW)
        self.assertEqual([x["title"] for x in L], ["Bon lien"])

    def test_old_articles_put_back(self):
        t = 1_798_200_000_000                                                                          # 25 décembre 2026
        for u, want in (("https://a.com/2026/12/25/x", False), ("https://a.com/2026/12/24/x", False), ("https://a.com/2026/12/01/x", True), ("https://a.com/2025/12/25/x", True), ("https://a.com/2026/12/x", False), ("https://a.com/2026/11/x", True),
                        ("https://a.com/x-20231016.html", True), ("https://a.com/x", False), ("https://a.com/2026/13/40/x", False), ("", False)):
            self.assertEqual(ve.stale(u, t), want, u)
        from datetime import datetime, timezone
        ms = lambda *d: int(datetime(*d, tzinfo=timezone.utc).timestamp() * 1000)
        for u, d, days in (("https://a.com/2026/12/10/x", (2026, 12, 10), 5), ("https://a.com/2026/11/x", (2026, 11, 28), 12), ("https://a.com/x/20261210", (2026, 12, 10), 5)):      # cinq jours, douze si l'adresse ne dit que le mois
            self.assertEqual([ve.stale(u, ms(*d) + days * DAY + k) for k in (0, 1)], [False, True], u)

    def test_an_article_without_its_site(self):
        """Google ne dit pas toujours le site ; un lien direct le montre."""
        x = {**a(0, "Zcash halving calendar", "coindesk.com"), "site": ""}
        self.assertEqual((ve.rank(x), ve.roots([x])), (ve.PRESS, {"coindesk": ve.PRESS}))
        g = {**x, "url": "https://news.google.com/rss/1"}
        self.assertEqual((ve.rank(g), ve.roots([g]), ve.rank({**g, "site": "coindesk.com"})), (0, {}, ve.PRESS))
        self.assertEqual(ve.roots([a(0, "SEC statement on Zcash, Reuters reports", "sec.gov")]), {"sec": ve.OFFICIAL})     # l'organisme reste sa propre source
        self.assertEqual(at([x, {**a(1, "Zcash calendar for halving", "decrypt.co"), "site": ""}], 5)[0]["truth"]["why"], "2 sources indépendantes : coindesk.com, decrypt.co.")


class DementiTest(unittest.TestCase):
    def test_what_is_a_denial(self):
        for t in ("Ripple denies report of a sale", "Tether refutes FUD claims", "False report of ETF approval lifts bitcoin", "Exchange says hack rumor is not true", "SEC's X account was hacked", "Binance dément une fausse annonce", "Gemini denies Zcash hack", "Kraken denies merger with Bitstamp", "Binance nie avoir été piraté", "Tether réfute une enquête", "SEC denies report of ETF approval", "Binance denies plans to delist Monero", "Reuters retracts story on tariffs",
                  "BlackRock application still under review", "Zcash developers deny halving calendar released", "Indonesia denies planning to buy air defence from Turkey", "White House denies tariff pause", "Tether nie avoir gelé des fonds", "SEC denies story of an ETF listing"):
            self.assertTrue(ve.denies(t), t)
        for t in ("Judge denies motion to dismiss Tornado case", "SEC rejects Grayscale application", "Court denies bail to founder", "Fake trading bot steals $2 million", "Bitcoin rejected at $90,000", "Fed holds rates", "Senate rejects the bill",
                  "Judge dismisses fraud claims against Coinbase", "Court denies Celsius bankruptcy plan", "SEC denies Solana ETF listing", "SEC rejects merger plan", "Appeals court has rejected claims by Ripple investors", "Founder was denied parole", "SEC denies spot Zcash ETF", "Regulators deny Kraken a licence", "La Fed ne nie pas le risque"):
            self.assertFalse(ve.denies(t), t)

    def test_a_denial_only_hits_its_story(self):
        L = [a(0, "Kraken hacked for $40 million in Zcash", "coindesk.com"), a(1, "Kraken loses $40 million Zcash in hack", "decrypt.co"), a(2, "Solana upgrade Alpenglow is live", "coindesk.com"), a(3, "Alpenglow upgrade live on Solana", "decrypt.co"),
             a(90, "Kraken denies reports of Zcash hack", "theblock.co")]
        S = {g["coins"][0]: g["truth"]["s"] for g in at(L, 100) if not ve.denies(g["title"])}
        self.assertEqual(S, {"ZEC": "den", "SOL": "ok"})

    def test_the_right_story_is_denied(self):
        zec, sol = [a(0, "Kraken hacked for $40 million in Zcash", "coindesk.com"), a(1, "Kraken loses $40 million Zcash in hack", "decrypt.co")], "Kraken denies report of $40 million Solana hack"
        self.assertNotEqual(state(zec + [a(90, sol, "theblock.co")], 100), "den")                        # une autre crypto
        self.assertEqual(state(zec + [a(90, "Kraken denies report of $40 million Zcash hack", "cointelegraph.com")], 100), "den")        # un journal connu suffit
        far = "Kraken denies report that board chairman planned secret Dubai merger with Bitstamp, Gemini and $40 million payout"
        self.assertNotEqual(state(zec + [a(90, far, "theblock.co")], 100), "den")                        # deux mots en commun sur beaucoup d'autres
        L = [a(0, "Gemini hacked, Zcash users locked out", "coindesk.com"), a(60, "Gemini exploit drains Zcash vault", "decrypt.co"), a(90, "Gemini denies Zcash hack", "theblock.co")]
        S = {g["title"]: g["truth"]["s"] for g in at(L, 100)}
        self.assertEqual(sum(s == "den" for t, s in S.items() if not ve.denies(t)), 1, S)                # un seul mot propre : la plus récente seulement
        self.assertEqual(S.get("Gemini hacked, Zcash users locked out", "den") if len(S) == 3 else "one", "one", S)
        late = [a(0, "Kraken denies report of $40 million Zcash hack", "theblock.co"), a(5, "Kraken hacked for $40 million in Zcash", "coindesk.com")]
        self.assertEqual(state(late, 100), "one")                                                        # le démenti d'abord : il ne compte pas comme une source de plus
        self.assertEqual(state(late[:1] + [a(1, "Kraken denies report of Zcash hack, $40 million claim false", "decrypt.co")], 100), "ok")        # les démentis entre eux, si

    def test_a_denial_for_someone_else(self):
        L = [a(0, "Kraken hot wallet drained overnight", "coindesk.com"), a(4, "Kraken hot wallet drained, users warned", "decrypt.co")]
        self.assertEqual([state(L + [a(90, t, "theblock.co")], 100) for t in ("Kraken denies hot wallet drained", "KuCoin denies hot wallet drained")], ["den", "ok"])
        L = [a(0, "Trump considers tariff pause for 90 days", "cnbc.com"), a(4, "Trump tariff pause of 90 days considered", "reuters.com")]
        self.assertEqual(state(L + [a(25, "White House denies 90 days tariff pause", "bloomberg.com")], 100), "den")      # celui qui dément n'est pas toujours celui dont on parle

    def test_a_stranger_cannot_deny(self):
        L = [a(0, "Kraken hacked for $40 million in Zcash", "coindesk.com"), a(1, "Kraken loses $40 million Zcash in hack", "decrypt.co"), a(90, "Kraken denies reports of Zcash hack", "blog-inconnu.com")]
        self.assertNotEqual(state(L, 100), "den")

    def test_a_denial_does_not_reach_back_forever(self):
        L = [a(0, "Kraken hacked for $40 million in Zcash", "coindesk.com"), a(1, "Kraken loses $40 million Zcash in hack", "decrypt.co")]
        full, short = "Kraken denies report of $40 million Zcash hack", "Kraken denies reports of Zcash hack"
        for t, h, want in ((full, 47, "den"), (full, 49, "ok"), (short, 5, "den"), (short, 7, "one"), (short, 49, "ok")):          # un seul mot propre en commun : démentie pendant six heures, retirée faute de preuve ensuite
            self.assertEqual(state(L + [a(h * 60, t, "theblock.co")], 50 * 60), want, (t, h))


class ContraireTest(unittest.TestCase):
    """Deux titres qui partagent presque tous leurs mots, mais disent le contraire ou parlent d'un autre : ils ne se confirment pas."""
    PAIRS = (("SEC approves Zcash ETF", "SEC rejects Zcash ETF"), ("SEC approves spot Zcash ETF", "SEC delays spot Zcash ETF decision"), ("Fed cuts rates by 25 basis points", "Fed holds rates steady"), ("Fed raises rates", "Fed cuts rates"), ("Kraken lists Zcash", "Kraken delists Zcash"),
             ("Kraken halts Zcash withdrawals", "Kraken resumes Zcash withdrawals"), ("Zcash halving calendar released", "Zcash developers deny halving calendar released"), ("Zcash halving calendar released", "Zcash halving calendar was not released"),
             ("Senate passes crypto market bill", "Senate blocks crypto market bill"), ("Judge dismisses Pump.fun lawsuit", "Judge lets Pump.fun lawsuit proceed"), ("BlackRock buys Zcash treasury firm", "BlackRock sells Zcash treasury firm"), ("La SEC approuve l'ETF Zcash", "La SEC rejette l'ETF Zcash"),
             ("Spot Zcash ETFs see $40M inflows", "Spot Zcash ETFs see $40M outflows"), ("Hyperliquid validators approve buyback plan", "Hyperliquid validators reject buyback plan"), ("Coinbase hacked, funds stolen", "Coinbase was not hacked, funds safe"), ("Russia agrees to Ukraine ceasefire", "Russia rejects Ukraine ceasefire"),
             ("Trump imposes tariffs on China", "Trump lifts tariffs on China"), ("Tornado founder found guilty", "Tornado founder acquitted"), ("Zcash upgrade activated on mainnet", "Zcash upgrade postponed on mainnet"), ("Tether freezes Zcash wallet", "Tether unfreezes Zcash wallet"),
             ("US jobless claims rise", "US jobless claims fall"), ("Inflation slows in November", "Inflation accelerates in November"), ("Kraken wins Zcash licence", "Kraken loses Zcash licence"), ("China bans Bitcoin mining", "China lifts ban on Bitcoin mining"))
    OTHERS = (("SEC sues Kraken over staking program", "SEC sues Coinbase over staking program"), ("BlackRock files for spot Zcash ETF", "Fidelity files for spot Zcash ETF"), ("Russia bans crypto mining nationwide", "China bans crypto mining nationwide"),
              ("Bank of England opens stablecoin consultation", "Bank of Japan opens stablecoin consultation"), ("Senate passes stablecoin bill", "House passes stablecoin bill"), ("SEC delays Zcash ETF ruling", "CFTC delays Zcash ETF ruling"), ("Binance lists Zcash perpetuals", "Bybit lists Zcash perpetuals"),
              ("Germany sells seized bitcoin stash", "Iran sells seized bitcoin stash"), ("Trump signs crypto executive order", "Putin signs crypto executive order"), ("Hackers drain wallets of the Zorblax exchange", "Hackers drain wallets of the Quuxel exchange"))

    def test_never_a_proof(self):
        for x, y in self.PAIRS + self.OTHERS:
            for p, q in ((x, y), (y, x)):
                self.assertEqual([g["title"] for g in at([a(0, p, "coindesk.com"), a(5, q, "decrypt.co")], 600) if g["sure"]], [], (p, q))

    def test_the_same_fact_in_other_words(self):
        """Ni contraire, ni autre acteur : la preuve compte."""
        for x, y in (("SEC rejects Zcash ETF", "SEC denies Zcash ETF"), ("Solana network suffers outage", "Solana network restored after outage"), ("Fed holds rates steady, Powell signals patience on cuts", "Fed leaves rates unchanged"), ("Bitcoin ETFs draw $282M, reversing weekly outflows", "Les ETF Bitcoin attirent 282 M$"),
                     ("China lifts ban on mining", "China removes ban on mining"), ("Fed cuts rates", "La Fed baisse ses taux"), ("Oil falls as Bitcoin rises", "Bitcoin climbs"), ("Not only Bitcoin: Zcash is up", "Zcash is up"), ("Tornado founder not guilty", "Tornado founder acquitted, court says not guilty"), ("SEC sues Kraken", "Kraken sued by SEC")):
            self.assertEqual((ve.against(x, y), ve.other(x, y)), ("", False), (x, y))
        for x, y in (("Kraken hacked", "Hackers drain exchange"), ("U.S. and China sign deal", "China signs trade deal"), ("They tell us Zcash is up", "Russia says Zcash is up"), ("Le marché a eu peur", "La Chine a peur"), ("White House backs bill", "Maison Blanche : soutien au texte"), ("Federal Reserve holds", "Fed holds"), ("Zcash rose for 30 sec", "CFTC on Zcash"),
                     ("New strategy for Kraken", "Kraken plan"), ("Zcash Halving Calendar Unveiled Today", "Zcash Halving Calendar Released Today"), ("Regulators approve the new rules", "Officials approve the new rules")):
            self.assertFalse(ve.other(x, y), (x, y))
        self.assertTrue(ve.other("Strategy buys more bitcoin", "Metaplanet buys more bitcoin"))
        self.assertTrue(ve.other("J.P. Morgan opens desk", "Goldman opens desk"))
        for x, y, want in (("Shares of Zorblax fall", "Shares of Quuxel fall", True), ("Pay with Zorblax", "Pay with Quuxel", False), ("Shares of Zorblax Corp fall", "Shares of Quuxel Bank fall", True), ("Shares of Zorblax Big Corp fall", "Shares of Quuxel New Bank fall", False)):
            self.assertEqual(ve.other(x, y), want, (x, y))                                                # un nom que la table ne connaît pas : la même phrase, à un nom près

    def test_against_names_the_question(self):
        for x, y, want in (("SEC approves ETF", "SEC rejects ETF", "décision"), ("Fed cuts rates", "Fed hikes rates", "taux"), ("Founder found guilty", "Founder found not guilty", "jugement"), ("Zcash is out", "Zcash is not out", "négation"), ("Kraken halts trading", "Kraken resumes trading", "marche"), ("Oil rises", "Oil falls", "sens"),
                           ("Kraken cuts fees", "Kraken raises fees", ""), ("La Fed baisse ses taux", "Fed cuts rates, stocks rise", "")):
            self.assertEqual((ve.against(x, y), ve.against(y, x)), (want, want), (x, y))

    def test_a_known_outlet_says_the_opposite(self):
        """Deux journaux d'un côté, un de l'autre : rien n'est montré. Il faut deux fois plus de sources, et une de plus."""
        yes = [a(k, "Hyperliquid validators approve buyback plan " + w, s) for k, (w, s) in enumerate((("today", "coindesk.com"), ("at last", "decrypt.co"), ("in vote", "bloomberg.com"), ("overnight", "dlnews.com"), ("after debate", "cointelegraph.com")))]
        no = lambda m, *S: [a(m + k, "Hyperliquid validators reject buyback plan " + "xyz"[k] * 4, s) for k, s in enumerate(S)]
        go = lambda L: [(g["sure"], g["truth"]["n"]) for g in at(L, 600) if "approve" in g["title"]]
        self.assertEqual(go(yes[:2]), [(True, 2)])
        g = at(yes[:2] + no(30, "theblock.co"), 600)[0]
        self.assertEqual((g["sure"], g["truth"]["s"], g["truth"]["label"], g["truth"]["why"]), (False, "one", "À confirmer", "theblock.co écrit le contraire : « Hyperliquid validators reject buyback plan xxxx »."))
        self.assertEqual(go(yes[:3] + no(30, "theblock.co")), [(True, 3)])
        self.assertEqual((go(yes[:4] + no(30, "theblock.co", "reuters.com")), go(yes + no(30, "theblock.co", "reuters.com"))), ([(False, 4)], [(True, 5)]))
        self.assertEqual(go(yes[:2] + no(30, "blog-inconnu.com")), [(True, 2)])                           # un inconnu ne contredit personne
        self.assertEqual(go(yes[:2] + no(30, "coindesk.com")), [(True, 2)])                               # la même source dans les deux camps
        self.assertEqual([any(g["sure"] for g in at(yes[:2] + no(m, "theblock.co"), 600)) for m in (-359, -361)], [False, True])      # paru bien avant : la décision a changé depuis
        halt = [a(0, "Kraken halts Zcash withdrawals", "coindesk.com"), a(4, "Kraken halts Zcash withdrawals for now", "decrypt.co"), a(90, "Kraken resumes Zcash withdrawals", "theblock.co")]
        g = at(halt, 600)[0]
        self.assertEqual((g["sure"], g["truth"]["n"], len(g["more"])), (True, 2, 1))                      # les deux sont vrais, l'un après l'autre : pas une preuve, pas un démenti


class PrixTest(unittest.TestCase):
    P = {"BTC": prices(base=50_000.0, moves=[(NOW - 3 * H, 1.03)]), "ZEC": prices(base=100.0, moves=[(NOW - 2 * H, 1.25)])}

    def test_what_a_title_claims(self):
        for t, want in (("Bitcoin tops $90,000 as traders cheer", ("up", 90000.0)), ("Bitcoin falls to $44,200", ("down", 44200.0)), ("Bitcoin back above $90K", ("up", 90000.0)), ("Le Bitcoin repasse au-dessus de 90 000 $", ("up", 90000.0)), ("Zcash surges 25%", ("+%", 25.0)),
                        ("Zcash chute de 12,5 %", ("-%", 12.5)), ("Bitcoin could hit $200,000", None), ("Bitcoin ETFs hit $11B in assets", None), ("Zcash surges 300% this year", None), ("Bitcoin nears $90,000", None), ("Fed holds rates", None)):
            self.assertEqual(ve.claim(t), want, t)
        self.assertIsNone(ve.claim("Zcash up as Anthropic tops $160", nv.who("ZEC")))                    # ce niveau n'est pas celui de Zcash
        self.assertEqual(ve.claim("Anthropic up as Zcash tops $160", nv.who("ZEC")), ("up", 160.0))

    def test_your_prices_confirm_or_contradict(self):
        one = lambda t: at([a(0, t, "coindesk.com")], 5, self.P)[0]["truth"]["s"]
        self.assertEqual([one(t) for t in ("Bitcoin tops $51,000", "Bitcoin tops $90,000", "Bitcoin falls to $30,000", "Zcash surges 25%", "Zcash plunges 40%")], ["one", "con", "con", "one", "con"])      # tes prix écartent le faux ; seuls, ils ne prouvent rien
        both = lambda T, *W: at([a(k, T + " " + w, s) for k, (w, s) in enumerate(zip(W, ("coindesk.com", "decrypt.co")))], 5, self.P)[0]
        self.assertEqual([both("Bitcoin tops $51,000", "today", "as traders cheer")["truth"].get(k) for k in ("s", "px")], ["ok", 51000.0])
        self.assertNotIn("px", at([a(0, "Zcash halving calendar out", "coindesk.com")], 5, self.P)[0]["truth"])
        self.assertEqual(at([a(0, "Zcash surges 25% on halving calendar", "coindesk.com"), a(2, "Zcash halving calendar released", "decrypt.co")], 5, {"ZEC": self.P["ZEC"]})[0]["title"], "Zcash surges 25% on halving calendar")      # chiffre confirmé par tes prix : il reste
        self.assertEqual(one("Bitcoin tops $52,500"), "one")                                            # pas assez net : ni confirmé, ni contredit
        self.assertFalse(at([a(k, f"Bitcoin tops $90,000 {w}", s) for k, (w, s) in enumerate((("today", "coindesk.com"), ("again", "decrypt.co"), ("now", "reuters.com")))], 600, self.P)[0]["sure"])     # même à trois

    @staticmethod
    def flat(base=100.0, days=9.0, **at):
        """Prix plat, sauf aux heures données : h3=117 met 117 pendant dix minutes, trois heures avant ; p25 : vingt-cinq minutes après."""
        t = list(range(int(NOW - days * DAY), NOW + 2 * H, 5 * MIN))
        spot = {NOW + (int(k[1:]) * MIN if k[0] == "p" else -int(k[1:]) * H): v for k, v in at.items()}
        return NS(t=t, c=[next((v for a, v in spot.items() if a <= x < a + 10 * MIN), base) for x in t])

    def test_the_table_of_levels(self):
        """Un niveau annoncé, une ligne par limite : vrai, faux, ou « pas assez net »."""
        f = self.flat
        for title, P, want in (("Bitcoin tops $100", f(90, h3=98.6), True), ("Bitcoin tops $100", f(90, h3=98.4), None), ("Bitcoin tops $100", f(90, h3=96.1), None), ("Bitcoin tops $100", f(90, h3=95.9), False),
                               ("Bitcoin tops $100", f(124.9), True), ("Bitcoin tops $100", f(125.1), None), ("Bitcoin tops $100", f(149.9), None), ("Bitcoin tops $100", f(150.1), False),
                               ("Bitcoin falls to $100", f(110, h3=101.4), True), ("Bitcoin falls to $100", f(110, h3=101.6), None), ("Bitcoin falls to $100", f(110, h3=103.9), None), ("Bitcoin falls to $100", f(110, h3=104.1), False),
                               ("Bitcoin falls to $100", f(80.1), True), ("Bitcoin falls to $100", f(79.9), None), ("Bitcoin falls to $100", f(66.8), None), ("Bitcoin falls to $100", f(66.5), False),
                               ("Bitcoin tops $100", f(90, h25=100), True), ("Bitcoin tops $100", f(90, h27=100), False), ("Bitcoin tops $100", f(90, p25=100), True), ("Bitcoin tops $100", f(90, p35=100), False),       # 26 heures avant, une demi-heure après
                               ("Bitcoin tops $100", f(90, days=0.2), None)):
            self.assertIs(ve.by_price(title, ("BTC",), {"BTC": P}, NOW, NOW + H), want, (title, P.c[-1], max(P.c), min(P.c)))
        self.assertIs(ve.by_price("Bitcoin tops $100", ("BTC",), {"BTC": f(90, p25=100)}, NOW, NOW + 10 * MIN), False)                                    # jamais une bougie du futur
        self.assertIsNone(ve.by_price("Bitcoin tops $100", ("BTC", "ETH"), {"BTC": f(100)}, NOW, NOW))
        self.assertIsNone(ve.by_price("Bitcoin tops $100", ("BTC",), {}, NOW, NOW))

    def test_the_table_of_moves(self):
        f = self.flat
        for title, P, want in (("Bitcoin surges 20%", f(h3=117.1), True), ("Bitcoin surges 20%", f(h3=116.9), None), ("Bitcoin surges 20%", f(h3=110.1), None), ("Bitcoin surges 20%", f(h3=109.9), False), ("Bitcoin surges 20%", f(h72=111), None),
                               ("Bitcoin surges 8%", f(), False), ("Bitcoin surges 7%", f(), None), ("Bitcoin surges 20%", f(days=3), None), ("Bitcoin surges 90%", f(h3=120), False),
                               ("Bitcoin drops 20%", f(h3=82.9), True), ("Bitcoin drops 20%", f(h3=83.1), None), ("Bitcoin drops 20%", f(h3=90.1), False), ("Bitcoin drops 20%", f(h3=89.9), None)):
            self.assertIs(ve.by_price(title, ("BTC",), {"BTC": P}, NOW, NOW + H), want, (title, max(P.c), min(P.c), len(P.c)))

    def test_the_price_never_proves_the_cause(self):
        """« Zcash bondit de 25 % après un partenariat » : le prix confirme la hausse, pas le partenariat."""
        g = at([a(0, "Zcash surges 25% after hack of rival coin", "coindesk.com")], 5, self.P)[0]
        self.assertFalse(g["sure"])
        self.assertFalse(g["sure"])


class GroupeTest(unittest.TestCase):
    def test_same_name_same_sum(self):
        """Trois façons de raconter le même vol : même nom, même sujet, même somme."""
        L = [a(0, "Coinbase customers lose $80M in wallet exploit", "theblock.co"), a(20, "Hackers drain 84,6 M$ chez Coinbase", "journalducoin.com", lang="fr"), a(200, "Coinbase : piratage à 80 millions de dollars", "cryptoast.fr", lang="fr")]
        self.assertEqual(len(nv.group(L)), 1)
        far = [L[0], a(20, "Hackers drain 30 M$ chez Coinbase", "journalducoin.com", lang="fr")]
        self.assertEqual(len(nv.group(far)), 2)
        self.assertEqual([len(nv.group([L[0], a(h * 60, "Hackers drain 84,6 M$ chez Coinbase", "journalducoin.com", lang="fr")])) for h in (23, 25)], [1, 2])

    def test_an_amount_nobody_else_gives(self):
        """Le fait est recoupé, pas la somme : elle ne s'affiche pas. Un titre sans chiffre isolé passe devant."""
        T, tail = "Zcash wallet Zashi hacked, {} stolen", " […] : un chiffre que seul coindesk.com donne pour l'instant."
        for other, want in (("$9 million", T.format("[…]")), ("$66 million", T.format("[…]")), ("$84 million", T.format("$90 million")), ("funds", T.format("funds") + " today")):
            g = at([a(0, T.format("$90 million"), "coindesk.com"), a(3, T.format(other) + " today", "decrypt.co")], 90)[0]
            self.assertEqual((g["title"], g["truth"]["s"], g["truth"]["why"].endswith(tail)), (want, "ok", "[…]" in want), other)
            self.assertEqual(g["more"][0]["title"], {"$9 million": T.format("[…]") + " today", "$66 million": T.format("[…]") + " today", "$84 million": T.format("$84 million") + " today", "funds": T.format("[…]")}[other])
        g = at([a(0, T.format("$90 million"), "coindesk.com")], 90)[0]
        self.assertEqual((g["title"], g["sure"], g["truth"]["why"]), (T.format("$90 million"), False, "Seul coindesk.com la donne pour l'instant."))     # pas vérifiée : de toute façon jamais montrée

    def test_the_figures_of_a_title(self):
        for t, want in (("84,6 M$ détournés chez Coinbase", [("84,6 M$", "n", 84.6e6)]), ("Bitcoin jumps 8% above $50,000", [("8%", "%", 8), ("$50,000", "n", 5e4)]), ("au-dessus de 50 000 dollars", [("50 000 dollars", "n", 5e4)]),
                        ("près des 50.000$", [("50.000$", "n", 5e4)]), ("supply hits ¥32.5 billion", [("¥32.5 billion", "n", 32.5e9)]), ("sells 162K SOL, 35 % de moins", [("162K", "n", 162e3), ("35 %", "%", 35)]), ("loses C$102M", [("C$102M", "n", 102e6)]),
                        ("2 milliards d'euros, 3 Mds", [("2 milliards", "n", 2e9), ("3 Mds", "n", 3e9)]), ("taux à 4.25%-4.50%", [("4.25%", "%", 4.25), ("4.50%", "%", 4.5)]), ("entre 20-25% de hausse", [("20-25%", "%", 25)]), ("18 367 ETH", [("18 367", "n", 18367)]), ("a $5 fee", [("$5", "n", 5)]),
                        # ni date, ni année, ni durée, ni petit nombre, ni nom avec un chiffre
                        ("Dec. 23 missile, le 24 décembre 2026, 1er janvier, January 6, 2027", []), ("open 24/7 in 48 hours, 90-day pause, 30 jours", []), ("G7, Web3, COVID-19, top 5, trois banques", []), ("vote en mars 2027", []), ("at 11:45 p.m. ET, at 9 p.m., 14:30", [])):
            self.assertEqual([(t[i:j], k, v) for i, j, k, v in nv.figures(t)], want, t)
        self.assertEqual(nv.veil("Up 8% above $50,000", [(3, 5), (12, 19)]), "Up […] above […]")

    def test_who_confirms_a_figure(self):
        T = "Zashi wallet hacked, {} stolen"
        h = a(0, T.format("$90 million"), "coindesk.com")
        lone = lambda *P, x=h, px=0: [x["title"][i:j] for i, j, *_ in nv.alone(x, [x, *P], px)]
        for name, p, want in (("un autre journal", a(3, "$88M gone from Zashi", "u.today"), []), ("8 % d'écart", a(3, "$97.8M gone from Zashi", "u.today"), []), ("au-delà", a(3, "$98M gone from Zashi", "u.today"), ["$90 million"]),
                              ("un site inconnu", a(3, "$90M gone from Zashi", "blog-inconnu.com"), ["$90 million"]), ("un site qui recopie", a(3, "$90M gone from Zashi", "u.today", src="TradingView"), ["$90 million"]),
                              ("il cite le premier", a(3, "$90M gone from Zashi, CoinDesk reports", "u.today"), ["$90 million"]), ("le même titre", a(3, h["title"].upper(), "u.today"), ["$90 million"]), ("un pourcentage", a(3, "90% gone from Zashi", "u.today"), ["$90 million"])):
            self.assertEqual(lone(p), want, name)
        pct = a(0, "Zcash gains 10%", "coindesk.com")
        self.assertEqual([lone(a(1, f"Zcash gains {k}", "u.today"), x=pct) for k in ("11%", "9%", "11.1%")], [[], [], ["10%"]])
        rate = a(0, "Fed cuts by 0.25%", "coindesk.com")
        self.assertEqual([lone(a(1, f"Fed trims {k}", "u.today"), x=rate) for k in ("0.25%", "0.5%")], [[], ["0.25%"]])                             # un petit taux doit être le même
        self.assertEqual((lone(x=pct, px=10), lone(x=pct, px=12)), ([], ["10%"]))                                                                  # tes prix le confirment, ou pas
        self.assertEqual(lone(x=a(0, "SEC charges firm in $68 million fraud", "sec.gov")), [])                                                    # l'organisme lui-même

    def test_the_best_title_is_shown(self):
        """Vérifiée ne suffit pas : le titre affiché vient d'un journal connu, et n'est ni une question ni un conditionnel."""
        blog, press = a(0, "Zcash halving calendar unveiled", "blog-inconnu.com"), [a(4, "Zcash halving calendar is out", "coindesk.com"), a(6, "Zcash halving calendar released", "decrypt.co")]
        self.assertEqual(at([blog, *press], 60)[0]["title"], press[0]["title"])
        ask = a(0, "Is the Zcash halving calendar out?", "coindesk.com")
        self.assertEqual(at([ask, a(4, "Zcash halving calendar released", "decrypt.co"), a(5, "Zcash halving calendar published", "theblock.co")], 60)[0]["title"], "Zcash halving calendar released")
        two = [a(0, "Galaxy must pay BitGo $100 million, shares jump 8%", "theblock.co"), a(4, "Galaxy must pay BitGo $100M over $1.2B merger of 2022", "decrypt.co")]
        g = at(two, 121)[0]
        self.assertEqual((g["title"], g["more"][0]["title"]), ("Galaxy must pay BitGo $100 million, shares jump […]", "Galaxy must pay BitGo $100M over […] merger of 2022"))
        self.assertEqual((g["n"], len(g["proofs"])), (2, 2))

    def test_what_is_not_an_assertion(self):
        for t, want in (("Zcash could join the index", True), ("Zcash may join the index", True), ("SEC to rule on Zcash in May", False), ("Vote set for May 14", False), ("Powell says rates may fall in May 2027", True), ("Hackers reportedly used AI", True), ("80 millions de dollars auraient disparu", True),
                        ("Zcash rejoindrait l'indice, selon la rumeur", True), ("Le fonds serait en vente", True), ("Is Zcash ready?", True), ("Zcash joins the index", False), ("Mayor of Miami buys Zcash", False), ("Kraken allegedly hacked", True)):
            self.assertEqual("d" in nv.marks(t), want, t)
        L = [a(0, "Zcash halving calendar unveiled", "coindesk.com"), a(4, "Is the Zcash halving calendar a mistake?", "decrypt.co")]
        g = at(L, 600)[0]
        self.assertEqual((g["sure"], g["truth"]["n"]), (False, 1))                                        # une question ne confirme pas
        g = at(L + [a(6, "Zcash halving calendar released", "theblock.co")], 600)[0]
        self.assertEqual((g["sure"], [x["src"] for x in g["more"]]), (True, ["theblock.co"]))             # et n'est pas listée parmi les preuves

    def test_two_news_in_one_title(self):
        """« Bitcoin à 50 000 $ ; la Russie exempte l'USDT de TVA » : le second fait n'est recoupé par personne."""
        two, one, also = a(0, "Bitcoin tops $50K as oil slides; Russia exempts USDT from VAT", "coindesk.com"), a(4, "Oil slides, Bitcoin tops $50K", "decrypt.co"), a(6, "Russia exempts USDT from VAT, Bitcoin tops $50K as oil slides", "theblock.co")
        self.assertEqual([nv.stray(two, P) for P in ([two, one], [two, one, also], [two])], [True, False, True])
        self.assertFalse(nv.stray(one, [two, one]))
        self.assertEqual(at([two, one], 90)[0]["title"], one["title"])
        self.assertTrue(at([two, one], 90)[0]["sure"])
        self.assertEqual([nv.stray(a(0, t, "coindesk.com"), [one]) for t in ("Bitcoin tops $50K, but Glassnode warns of bottom", "Bitcoin tops $50K | Oil slides", "REALITY CHECK | Bitcoin tops $50K", "Bitcoin tops $50K mais Glassnode avertit", "Bitcoin tops $50K; oil")], [True, False, True, True, False])
        self.assertFalse(nv.stray(a(0, "Fed holds rates; Board approves merger", "federalreserve.gov"), [one]))
        self.assertTrue(nv.stray(two, [two, {**also, "site": "blog-inconnu.com", "url": "https://blog-inconnu.com/1"}, one]))                # un inconnu ne soutient rien
        three = [two, a(4, "Bitcoin tops $50K as oil slides; Tether mints new tokens", "decrypt.co")]
        self.assertEqual([(g["sure"], g["truth"]["s"]) for g in at(three, 90)], [(False, "one")])         # aucun titre propre : rien n'est montré

    def test_already_shown_does_not_wait_again(self):
        """Montrée comme vérifiée, puis un article de plus rend le sujet sensible : elle ne disparaît pas une heure. Une annonce neuve dans le même groupe, si."""
        L = [a(0, "Kraken hacked for $40 million in Zcash", "coindesk.com"), a(2, "Kraken loses $40 million Zcash in hack", "decrypt.co")]
        see = lambda known, m=20: nv.stories(nv.group(L), {}, int(NOW + m * MIN), (), known)[0]
        self.assertEqual([see(k)["truth"]["s"] for k in ((), {L[0]["id"], L[1]["id"]}, {"autre"})], ["held", "ok", "held"])
        self.assertIn("2 sources indépendantes", see({L[0]["id"], L[1]["id"]})["truth"]["why"])
        four = [a(k, RegleTest.T + " " + w, s) for k, (w, s) in enumerate((("today", "u.today"), ("now", "newsbtc.com"), ("soon", "crypto.news"), ("again", "bitcoinist.com")))]
        self.assertEqual([nv.stories(nv.group(four), {}, int(NOW + 30 * MIN), (), k)[0]["truth"]["s"] for k in ((), {x["id"] for x in four})], ["held", "ok"])

    def test_proven_articles_stay_together(self):
        x = lambda i, t=0: {"id": i, "t": t}
        G = [[x("a", 9), x("b", 10)], [x("c", 5)], [x("d", 2), x("e", 3)]]
        ids = lambda G: [[y["id"] for y in g] for g in G]
        self.assertEqual(ids(nv.rejoin(G, [])), [["a", "b"], ["c"], ["d", "e"]])
        self.assertEqual(ids(nv.rejoin(G, [["a", "b", "c"]])), [["c", "a", "b"], ["d", "e"]])                 # là où il y en a le plus, par heure ; un groupe vide s'en va
        self.assertEqual(ids(nv.rejoin(G, [["c", "e", "parti"]])), [["a", "b"], ["e", "c"], ["d"]])            # à égalité, le plus récent ; un article effacé ne gêne pas
        self.assertEqual(ids(nv.rejoin(G, [["c", "d"], ["d", "e"]])), [["a", "b"], ["d", "e", "c"]])
        self.assertEqual(ids(G), [["a", "b"], ["c"], ["d", "e"]])                                             # l'original n'est pas touché

    def test_same_amount_same_story(self):
        """À 8 % près et le même jour, sinon deux faits différents se confirmeraient l'un l'autre."""
        for x, m, want in (("$43 million", 60, 1), ("$44 million", 60, 2), ("$43 million", 23 * 60, 1), ("$43 million", 25 * 60, 2)):
            self.assertEqual(len(at([a(0, "Zorblax breach costs $40 million", "coindesk.com"), a(m, "Attackers drain " + x + " from Zorblax in exploit", "decrypt.co")], m)), want, (x, m))
        two = [a(0, "Kraken hacked for $40 million", "coindesk.com"), a(m := 30, "Attackers drain $40 million from Gemini in exploit", "decrypt.co")]
        self.assertEqual(len(at(two, m)), 2)

    def test_same_company_hacked_the_same_day(self):
        """Le vol chez Coinbase, raconté par quatre journaux avec quatre phrases : un seul fait, donc vérifié plus tôt."""
        base = a(0, "Coinbase confirms exploit on Christmas, says user funds safe", "cointelegraph.com")
        n = lambda t, m=60, x=base: len(at([x, a(m, t, "decrypt.co")], max(m, 0) + 5))
        self.assertEqual([n(t) for t in ("Coinbase drained through a deposit bug", "Coinbase piraté le jour de Noël", "Bybit freezes money tied to Coinbase exploit", "Kraken drained through a deposit bug", "Coinbase names a new chairman")], [1, 1, 2, 2, 2])
        self.assertEqual([n("Coinbase drained through a deposit bug", h * 60) for h in (23, 25)], [1, 2])
        big = a(0, "Coinbase exploited, $80 million gone", "cointelegraph.com")
        self.assertEqual([n("Coinbase drained of " + x + " through a deposit bug", 60, big) for x in ("$70 million", "$2 million")], [1, 2])          # deux sommes sans rapport : deux affaires
        g = at([base, a(60, "Coinbase drained through a deposit bug", "decrypt.co")], 130)[0]
        self.assertEqual((g["sure"], g["level"]), (True, 2))

    def test_a_theft_told_from_afar(self):
        """Hameçonnage, vieille affaire, tentative : rien de cela ne prouve qu'une société vient d'être piratée."""
        for t in ("Coinbase users targeted by phishing hackers", "Coinbase faces lawsuit over data breach", "Coinbase breach of 2025 still costly", "Former Coinbase contractor stole data in hack", "Coinbase thwarts exploit by hackers", "Coinbase patches exploit found by researchers", "Piratage de Coinbase : la plainte avance",
                  "Coinbase hack attempt fails", "Coinbase déjoue un piratage", "Coinbase user loses savings to hackers"):
            for p, q in (("coindesk.com", "decrypt.co"), ("decrypt.co", "coindesk.com")):
                self.assertEqual([g["title"] for g in at([a(0, "Coinbase hacked overnight", p), a(30, t, q)], 600) if g["sure"]], [], t)

        y = nv.time.gmtime(NOW / 1000).tm_year
        self.assertEqual([nv.afar(a(0, t, "coindesk.com")) for t in (f"Coinbase loses millions in a {y} Christmas hack", f"Coinbase hack of {y - 1}", "Coinbase hit by an exploit", "Coinbase piraté il y a deux ans")], [False, True, False, True])

    def test_generic_words_link_nothing(self):
        """« piraté », « fonds en sécurité », « pont suspendu » se disent de n'importe quel vol."""
        L = [a(0, "Zorblax exploit confirmed, customer funds safe", "coindesk.com"), a(9, "Quuxel bridge paused after exploit, funds safe", "decrypt.co")]
        self.assertEqual([(g["sure"], g["truth"]["n"]) for g in at(L, 600)], [(False, 1)] * 2)

    def test_sums(self):
        for t, want in (("Hack of $80M", (80e6,)), ("84,6 M$ détournés", (84.6e6,)), ("1.5 billion dollars", (1.5e9,)), ("2 milliards d'euros", (2e9,)), ("$1,200 million", (1.2e9,)), ("5 million users", ()), ("Bitcoin at $90,000", ()), ("20 minutes", ())):
            self.assertEqual(tuple(round(x, 2) for x in nv.sums(t)), want, t)

    def test_a_look_back_proves_nothing(self):
        """Une rétrospective, une lettre du matin ou un nom de rubrique parle de dix choses à la fois : elle ne confirme aucune nouvelle, et n'en change pas l'heure."""
        new = a(60, "Hackers breached five Kraken staff computers, but the exchange says that didn't cause the $6 billion heist", "cryptobriefing.com")
        for old in ("Crypto's 12 biggest stories of 2026: From tokenized stocks to the $6.3 billion Kraken hack", "The $6 billion Kraken hack and four other moments: 2026 year in review", "Top 10 hacks: the $6.3 billion Kraken heist and the rest of 2026",
                    "Bilan 2026 : le piratage à 6 milliards de dollars de Kraken", "Morning Minute: Kraken and the $6 billion hack"):
            G = at([a(0, old, "theblock.co"), new], 90)
            self.assertEqual(len(G), 2, old)
            g = next(g for g in G if g["title"] == new["title"])
            self.assertEqual((g["truth"]["s"], g["t"], g["truth"]["n"]), ("one", new["t"], 1), old)
        self.assertEqual(len(at([a(0, "Exchange Kraken loses $6 billion in hack", "theblock.co"), new], 90)), 1)                 # un vrai article sur le même vol : les deux se rejoignent
        for t, want in (("Solana logged 100 million daily transactions on 86 days in 2026", False), ("Fed cuts rates for the 3rd time in 2026", False), ("Bitcoin's 5 best trading days of 2026", True), ("Decrypt's Top 10 WTF Moments in Crypto and Tech 2026", True),
                        ("Les 10 événements crypto qui ont marqué 2026", True), ("Solana 2026 Year in Review: Markets Were Brutal", True), ("Fed cuts rates, and more to come", False)):
            self.assertEqual("r" in nv.marks(t), want, t)

    def test_what_happens_every_day(self):
        """Les entrées des ETF, une baleine qui achète : cela arrive tous les jours. Deux articles ne parlent du même jour que si la somme, ou un nombre précis, est la même."""
        n = lambda t, u, **k: len(at([a(0, t, "coindesk.com"), a(30, u, "decrypt.co", **k)], 60))
        T = "Bitcoin ETFs draw $282M in inflows"
        for u, want in (("Spot Bitcoin ETFs see $500M in net inflows", 2), ("Spot Bitcoin ETFs see net inflows", 2), ("Spot Bitcoin ETFs saw inflows of $281.7 million", 1), ("Bitcoin ETFs lead as funds take $281.7 million", 1), ("Whale sends $281.7 million of Bitcoin", 2)):
            self.assertEqual(n(T, u), want, u)
        self.assertEqual(n(T, "Les ETF Bitcoin attirent 282 M$ la veille des fêtes", lang="fr"), 1)
        self.assertEqual(n("Bitcoin ETFs draw $280M in inflows", "Bitcoin ETF inflows reach $280M"), 1)                      # deux mots, et la somme
        self.assertEqual(n("Bitcoin whale moves $50M", "Bitcoin short whale opens $50M bet"), 2)                            # un seul mot, somme ronde : peut-être deux baleines
        self.assertEqual(n("Ethereum whale buys 18,367 ETH", "Whale buys back 18,367 ETH on Ethereum"), 1)
        self.assertEqual(n("Ethereum whale buys 18,000 ETH", "Whale buys back 18,000 ETH on Ethereum"), 2)                   # un nombre rond ne prouve rien
        k = lambda t, u: nv.kin(a(0, t, "coindesk.com"), a(30, u, "decrypt.co"))
        self.assertEqual([k("Zcash hacked: wallet drained of $40 million", f"Zcash wallet hack costs {x}") for x in ("$90 million", "$45 million", "users")], [0, 2, 2])      # mots courants : sommes trop différentes, proches, ou pas de somme

    def test_the_limits_of_the_same_fact(self):
        """Écarts de somme et d'heure au-delà desquels deux articles ne parlent plus du même fait."""
        k = lambda t, u, m=30, **o: nv.kin(a(0, t, "coindesk.com"), a(m, u, "decrypt.co", **o))
        self.assertEqual([k("Bitcoin ETFs draw $282M", f"Les ETF Bitcoin attirent {x} M$", lang="fr") for x in (278, 286, 276, 288)], [3, 3, 0, 0])      # 1,5 %
        self.assertEqual([k("Zcash wallet hacked for $100 million", f"Zcash hack empties wallet of ${x} million") for x in (124, 126, 81, 79)], [2, 0, 2, 0])      # un quart, dans les deux sens
        T, U = "Hackers drain $80 million from Kraken", "Kraken loses $80 million in exploit"
        self.assertEqual([k(T, U, m * 60) for m in (23.9, 24.1)], [3, 2])                                                        # un jour
        self.assertEqual([k("Zcash founder resigns", "Zcash : Wilcox quitte son founder rôle", m * 60, lang="fr") for m in (11.9, 12.1)], [1, 0])

    def test_only_the_same_claim_is_a_proof(self):
        """Dans un groupe, un article arrivé par ricochet ne prouve pas le titre affiché ; si un autre titre du groupe est prouvé, c'est lui qui s'affiche."""
        A, B, C = a(0, "Kraken founder Powell leaves board after dispute", "coindesk.com"), a(10, "Powell leaves board: Kraken founder opens winery", "theblock.co"), a(20, "Powell opens winery Tuscany estate", "decrypt.co")
        self.assertEqual((nv.kin(A, B), nv.kin(B, C), nv.kin(A, C)), (2, 2, 0))
        g, = at([A, B, C], 120)
        self.assertEqual((g["title"], g["truth"]["s"], g["truth"]["n"]), (A["title"], "ok", 2))                               # trois articles, mais deux preuves pour ce titre
        self.assertNotIn("decrypt", g["truth"]["why"])
        fr = a(5, "Powell : les vignes du fondateur de Kraken en Tuscany estate", "cryptoast.fr", lang="fr")
        self.assertEqual(nv.kin(fr, A), 2)
        lone = a(25, "Powell, estate de rêve en Tuscany", "cryptoast.fr", lang="fr")                                            # le titre français passerait devant : personne ne le confirme, sauf C
        self.assertEqual((nv.kin(lone, A), nv.kin(lone, B), nv.kin(lone, C)), (0, 0, 2))
        solo = [dict(A), dict(B), a(20, "Powell opens winery Tuscany estate", "blog-inconnu.com"), lone]
        G = at(solo, 120)
        g = max(G, key=lambda g: len(g["ids"]))
        self.assertEqual((len(G), g["title"], g["src"], g["url"], g["lang"], g["truth"]["s"]), (1, A["title"], "coindesk.com", A["url"], "en", "ok"))
        self.assertEqual([x["title"] for x in g["more"]], [B["title"]])                                                        # à l'ouverture, seulement les articles qui racontent ce titre
        self.assertEqual(g["n"], 2)
        g = max(nv.stories(nv.group(solo), {}, int(NOW + 120 * MIN), {nv.outlet("theblock.co")}), key=lambda g: len(g["ids"]))
        self.assertEqual((g["src"], g["truth"]["s"]), ("theblock.co", "ok"))                                                  # à preuves égales, le journal de confiance d'abord

    def test_a_section_name_is_not_an_article(self):
        """« Regulation & Politics » : une page de rubrique rangée par Google avec les articles."""
        names = lambda t: [x["title"] for x in nv.parse(google([(NOW - H, t, "https://news.google.com/rss/articles/x", "The Defiant", "thedefiant.io")]), {"name": "Google", "lang": "en", "search": True}, NOW)]
        self.assertEqual((names("Regulation & Politics"), names("Kraken & Gemini merge")), ([], ["Kraken & Gemini merge"]))
        self.assertEqual(len(at([a(0, "SEC, CFTC face mounting political headwinds as they reshape crypto regulation", "theblock.co"), a(5, "Regulation and politics today in crypto", "thedefiant.io")], 60)), 2)

    def test_an_article_links_two_groups(self):
        L = [a(0, "Coinbase thieves emptied wallets worth $80M", "theblock.co"), a(5, "Un piratage géant frappe Coinbase", "cryptoast.fr", lang="fr"), a(9, "Coinbase hack: $80M gone", "decrypt.co")]
        G = nv.group(L)
        self.assertEqual(sorted(x["id"] for g in G for x in g), sorted(x["id"] for x in L))                 # rien ne se perd, rien en double
        self.assertTrue(all(G))


class LectureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.now = tmp.name, NOW
        self.web = FakeNews()
        self.addCleanup(self.web.close)

    def make(self):
        return actu.Actu(self.dir, ("BTCUSDT", "ZECUSDT"), lambda s, t: [], lambda: self.now, base=self.web.base)

    def test_analyses_only_read_what_is_verified(self):
        self.web.pages.update(coindesk=rss([(NOW - 10 * MIN, "Zcash wallet hacked for $90 million", "https://coindesk.com/1"), (NOW - 3 * H, "Zcash halving calendar unveiled", "https://coindesk.com/2")]),
                              decrypt=plan([(NOW - 2 * H, "Zcash halving calendar is unveiled", "https://decrypt.co/2")]))
        x = self.make()
        x.step()
        S = {g["title"]: g for g in x.stories}
        self.assertEqual({t: g["truth"]["s"] for t, g in S.items()}, {"Zcash wallet hacked for $90 million": "one", "Zcash halving calendar unveiled": "ok"})
        self.assertTrue(all(g["sure"] for g in x.recent("ZEC", 72, 1)))
        for c in ("", "ZEC", "BTC", "ECO"):                                                              # rien de ce qui n'est pas vérifié ne quitte le serveur, sauf leur nombre
            for r in (x.page(c), x.top(9, c)):
                self.assertNotIn("$90 million", json.dumps(r, ensure_ascii=False))
        self.assertEqual([(x.page(c)["wait"], [g["title"] for g in x.page(c)["items"]]) for c in ("", "ZEC", "ECO")], [(1, ["Zcash halving calendar unveiled"]), (1, ["Zcash halving calendar unveiled"]), (0, [])])
        self.now += DAY
        self.assertEqual(x.page("ZEC")["wait"], 0)                                                      # le compte ne porte que sur 24 heures

    def again(self, x):
        for f in x.feeds:
            f["next"] = 0
        x._sorted = 0.0
        x.step()

    def priced(self):
        """Avec des prix (plats) : le terminal sait alors tout ce qu'il peut vérifier."""
        P = prices([(NOW - 99 * DAY, 1.0)])
        return actu.Actu(self.dir, ("BTCUSDT", "ZECUSDT"), lambda s, t: [(t, c, c, c) for t, c in zip(P.t, P.c)], lambda: self.now, base=self.web.base)

    def test_what_was_shown_is_followed(self):
        """Attente, vérifiée, puis démentie : la page dit depuis quand elle est vérifiée, puis qu'il faut l'oublier. Même après un redémarrage."""
        S = "Kraken hacked for $90 million in Zcash"
        self.web.pages.update(coindesk=rss([(NOW - 5 * MIN, S, "https://coindesk.com/1"), (NOW - 30 * H, "Zcash halving calendar unveiled", "https://coindesk.com/2")]),
                              decrypt=rss([(NOW - 4 * MIN, "Kraken loses $90 million Zcash in hack", "https://decrypt.co/1"), (NOW - 30 * H, "Zcash halving calendar is unveiled", "https://decrypt.co/2")]))
        x = self.priced()
        x.step()
        self.assertFalse(x.blind)
        at = lambda x: {g["title"]: g["sure_at"] for g in x.page("ZEC")["items"]}
        self.assertEqual(at(x), {"Zcash halving calendar unveiled": NOW - 30 * H})                       # pas vue arriver : l'heure de parution, jamais « tout juste vérifiée »
        self.assertEqual((x.live("ZEC"), x.gone("ZEC")), ([], []))
        self.now += H
        rev = x.rev
        self.again(x)
        self.assertEqual((at(x)[S], x.rev), (NOW + H, rev + 1))
        self.assertEqual([[g["title"] for g in L] for L in (x.live("ZEC"), x.top(1, "ZEC")["live"], x.live("BTC"))], [[S], [S], []])
        self.now += H - 1
        self.assertEqual(len(x.live("ZEC")), 1)
        self.now += 1
        self.assertEqual(x.live("ZEC"), [])                                                              # une heure après, elle n'est plus « tout juste » vérifiée
        y = self.priced()                                                                                # redémarrage : l'heure de vérification est gardée
        y.step()
        self.assertEqual(at(y)[S], NOW + H)
        self.web.pages["theblock"] = rss([(self.now, "Kraken denies reports of Zcash hack", "https://theblock.co/1")])
        self.now += MIN
        rev = y.rev
        self.again(y)
        self.assertNotIn(S, at(y))
        self.assertEqual(y.rev, rev + 1)                                                                 # les pages ouvertes sont prévenues
        g, = y.gone("ZEC")
        self.assertEqual((g["title"], g["s"], g["label"], g["at"], g["den"]["url"]), (S, "den", "Démentie", self.now, "https://theblock.co/1"))
        self.assertEqual(([len(y.gone(c)) for c in ("", "ZEC", "BTC", "ECO")], y.top(1, "ZEC")["gone"], y.page("ZEC")["gone"]), ([1, 1, 0, 0], [g], [g]))
        t, self.now = self.now, self.now + 10 * H
        z = self.priced()
        z.step()
        self.assertEqual([(k["title"], k["at"]) for k in z.gone("ZEC")], [(S, t)])                       # retirée depuis t, pas depuis le redémarrage
        self.now = t + 2 * DAY - 1
        self.assertEqual(len(z.gone("ZEC")), 1)
        self.now += 1
        self.assertEqual(z.gone("ZEC"), [])

    def test_a_corrected_title_is_said(self):
        """Le journal change son titre : ce qui s'affichait n'est plus confirmé."""
        self.web.pages.update(coindesk=rss([(NOW - 3 * H, "Zcash halving calendar unveiled", "https://coindesk.com/2")]), decrypt=rss([(NOW - 3 * H, "Zcash halving calendar is unveiled", "https://decrypt.co/2")]))
        x = self.priced()
        x.step()
        self.assertEqual(len(x.page("ZEC")["items"]), 1)
        self.web.pages["coindesk"] = rss([(NOW - 3 * H, "Zcash foundation hires a new director", "https://coindesk.com/2")])
        self.now += MIN
        self.again(x)
        g, = x.gone("ZEC")
        self.assertEqual((x.page("ZEC")["items"], g["title"], g["s"], g["label"], g["den"]), ([], "Zcash halving calendar unveiled", "less", "Plus confirmée", None))
        self.assertRegex(g["why"], "^Seul (CoinDesk|Decrypt) la donne pour l'instant.$")
        self.web.pages["theblock"] = rss([(NOW - 3 * H, "Zcash halving calendar published", "https://theblock.co/2")])
        self.now += MIN
        self.again(x)
        self.assertEqual((x.gone("ZEC"), len(x.page("ZEC")["items"])), ([], 1))                          # de nouveau prouvée : elle revient, le rectificatif s'en va

    def test_never_a_false_alarm(self):
        """Pas de « à oublier » parce que les prix ne sont pas encore lus, ni parce que de vieux articles s'effacent."""
        g = lambda t, sure, s="one", **kw: {**story(id="i", ids={"i", "j"}, t=t, coins=("ZEC",), sure=sure, truth={"s": "ok" if sure else s, "label": "L", "why": "W", "n": 2}), "proofs": ["i", "j"], "themes": [], "wide": False, "url": "https://a.test/1", "more": [], **kw}
        x = self.make()
        go = lambda *S: (x._track(list(S), self.now), [r["gone"] and r["gone"]["s"] for r in x.shown])[1]
        for blind, t, s, want in ((True, NOW, "one", None), (True, NOW, "den", None), (False, NOW, "one", "less"), (False, NOW, "held", "less"), (False, NOW, "den", "den"), (False, NOW, "con", "con"), (False, NOW - 2 * DAY + 1, "one", "less"), (False, NOW - 2 * DAY, "one", None),
                                  (False, NOW - 2 * DAY, "den", "den")):
            x.shown, x.pend, x.blind = [], set(), blind
            self.assertEqual((go(g(t, True)), go(g(t, False, s))), ([None], [want]), (blind, t - NOW, s))
        x.shown, x.blind = [], True                                                                      # une paire dont les prix n'arrivent jamais ne bloque pas tout
        go(g(NOW, True))
        x.born = NOW - 10 * MIN + 1
        self.assertEqual(go(g(NOW, False)), [None])
        x.born -= 1
        self.assertEqual(go(g(NOW, False)), ["less"])
        x.shown, x.blind = [], False
        go(g(NOW, True))
        two = {**g(NOW, False), "id": "j", "ids": {"j"}, "url": "https://a.test/2"}
        self.assertEqual(go({**g(NOW, True), "ids": {"i"}}, two), [None])                                 # un article parti ailleurs, l'autre groupe toujours vérifié
        self.assertEqual((go(), x.shown[0]["title"]), ([None], "Zcash bondit"))                           # articles effacés : rien à dire
        self.assertEqual(go(g(NOW, False)), ["less"])
        at, self.now = self.now, self.now + H
        self.assertEqual((go(g(NOW, False, "den")), x.shown[0]["gone"]["at"]), (["den"], at))             # un démenti arrive ensuite : la raison change, pas l'heure
        self.now = NOW + actu.KEEP + 1
        self.assertEqual(go(), [])                                                                       # oubliée au bout de sept jours

    def test_a_price_title_waits_for_your_prices(self):
        """À l'ouverture, tes bougies ne sont pas encore lues : un titre qui annonce un prix attend, les autres non."""
        self.web.pages.update(coindesk=rss([(NOW - H, "Zcash tops $90 for the first time", "https://coindesk.com/1"), (NOW - H, "Zcash halving calendar unveiled", "https://coindesk.com/2")]),
                              decrypt=rss([(NOW - H + MIN, "Zcash tops $90, a first", "https://decrypt.co/1"), (NOW - H + MIN, "Zcash halving calendar released", "https://decrypt.co/2")]))
        have, seen = [], []
        P = prices([(NOW - 2 * H, 95.0)])
        x = actu.Actu(self.dir, ("BTCUSDT", "ZECUSDT"), lambda s, t: [(t, c, c, c) for t, c in zip(P.t, P.c)] if s in have else [], lambda: self.now, base=self.web.base)
        for more in ([], ["BTCUSDT"], ["ZECUSDT"]):
            have += more
            x._sorted = 0.0
            self.again(x)
            seen.append(sorted(g["title"] for g in x.page("ZEC")["items"]))
        self.assertEqual(seen, [["Zcash halving calendar unveiled"]] * 2 + [["Zcash halving calendar unveiled", "Zcash tops $90 for the first time"]])

    def test_when_it_was_verified(self):
        """« Tout juste vérifiée » ne se dit que si le terminal l'a vue attendre, ou si elle vient de paraître."""
        g = lambda i, t, sure: {**story(id=i, ids={i}, t=t, title=i, sure=sure), "proofs": [i], "url": f"https://a.test/{i}", "more": []}
        x = self.make()
        x.blind = False
        x._track([g("vue", NOW - 5 * H, False)], NOW)
        S = [g("vue", NOW - 5 * H, True), g("vieille", NOW - 5 * H, True), g("neuve", NOW - H + 1, True), g("juste", NOW - H, True)]
        x._track(S, NOW + 0)
        self.assertEqual([s["sure_at"] for s in S], [NOW, NOW - 5 * H, NOW, NOW - H])
        x.shown, x.pend, x.blind = [], set(), True                                                       # à l'ouverture, sans les prix : une attente ne compte pas
        x._track([g("vue", NOW - 5 * H, False)], NOW)
        x.blind, S = False, [g("vue", NOW - 5 * H, True)]
        x._track(S, NOW)
        self.assertEqual(S[0]["sure_at"], NOW - 5 * H)

    def test_a_damaged_memory_changes_nothing(self):
        from pathlib import Path
        f = Path(self.dir) / "actu" / "vues.json"
        f.parent.mkdir()
        good = {"ids": ["i"], "proofs": ["i"], "at": NOW, "t": NOW, "title": "T", "url": "https://a.test/1", "src": "S", "lang": "fr", "level": 2, "coins": ["ZEC"], "themes": [], "wide": False, "gone": None}
        for text, n in (("", 0), ("{", 0), ("[1]", 0), ("{}", 0), (json.dumps([{"ids": 3}]), 0), (json.dumps([good]), 1), (json.dumps([{**good, "url": "javascript:alert(1)"}]), 0), (json.dumps([{**good, "t": NOW - 8 * DAY}]), 0),
                        (json.dumps([{**good, "gone": {"s": "den", "label": "Démentie", "why": "W", "at": NOW, "den": {"url": "javascript:x"}}}]), 1)):
            f.write_text(text, encoding="utf-8")
            x = self.make()
            self.assertEqual(len(x.shown), n, text)
            json.dumps(x.page("ZEC"))
        self.assertIsNone(x.shown[0]["gone"]["den"])

    def test_names_and_quotes_from_a_search(self):
        """Google n'appelle parfois un journal que par son adresse ; et un journal ne se cite jamais lui-même."""
        src = {"name": "Google", "lang": "en", "search": True}
        L = nv.parse(google([(NOW, "Zcash halving calendar out", "https://news.google.com/1", "coindesk.com", "www.coindesk.com"), (NOW, "CoinDesk reports Zcash halving calendar", "https://news.google.com/2", "CoinDesk", "coindesk.com"),
                             (NOW, "CoinDesk reports Zcash halving dates", "https://news.google.com/3", "Decrypt", "decrypt.co"), (NOW, "Zcash halving calendar is out", "https://news.google.com/4", "blog-inconnu.net", "blog-inconnu.net"),
                             (NOW, "Zcash rises", "https://news.google.com/5", "Decrypt", "decrypt.co"), (NOW, "Zcash rises again", "https://news.google.com/6", "Decrypt", "decrypt.co")]), src, NOW)
        self.assertEqual({(x["title"], x["src"], x["site"], x["cite"]) for x in L},
                         {("Zcash halving calendar out", "CoinDesk", "coindesk.com", ""), ("CoinDesk reports Zcash halving calendar", "CoinDesk", "coindesk.com", ""), ("CoinDesk reports Zcash halving dates", "Decrypt", "decrypt.co", "coindesk"),
                          ("Zcash halving calendar is out", "blog-inconnu.net", "blog-inconnu.net", ""), ("Zcash rises again", "Decrypt", "decrypt.co", "")})

    def test_a_paid_release_proves_nothing(self):
        """Walmart et le Litecoin, 2021 : un communiqué payé n'est que la parole de celui qui l'a écrit, même sur le site d'un grand journal."""
        T = "Visa to accept Zcash payments worldwide"
        for t, about, url in ((T, "", "https://www.coindesk.com/press-release/2026/12/25/visa"), (T, "NEW YORK, Dec. 25, 2026 (GLOBE NEWSWIRE) -- Visa today said", "https://coindesk.com/a"), ("[Press Release] " + T, "", "https://coindesk.com/a"),
                              (T, "Dubai, UAE, December 25th, 2026, Chainwire", "https://coindesk.com/a"), (T, "This is a paid press release.", "https://coindesk.com/a"), (T, "", "https://coindesk.com/sponsored-content/visa"), (T, "Article sponsorisé par Visa", "https://coindesk.com/a")):
            X = [{**a(0, t, "coindesk.com"), "url": url, "cite": ve.cited(t, about, "coindesk")}, a(5, T + " soon", "decrypt.co")]
            self.assertEqual((ve.rank(X[0]), at(X, 180)[0]["truth"]["s"], at(X, 180)[0]["truth"]["n"]), (0, "one", 1), (t, about, url))
        alone = at([{**a(0, T, "coindesk.com"), "cite": "pr"}], 180)[0]["truth"]
        self.assertEqual((alone["s"], alone["why"]), ("none", "Un communiqué payé par la société elle-même : aucune rédaction ne l'a reprise pour l'instant."))
        for t, about in (("Visa to accept Zcash, press release says", "Visa said in a press release on Friday"), ("Grayscale PR team denies report", ""), ("Visa paid content creators in Zcash", "")):
            self.assertNotEqual(ve.cited(t, about), "pr", t)                                          # un journal qui parle d'un communiqué écrit bien son article
        fed = {**a(0, "Federal Reserve issues FOMC statement", "federalreserve.gov"), "url": "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261225a.htm", "cite": "pr"}
        self.assertEqual(ve.rank(fed), ve.OFFICIAL)

    def test_verified_later_then_denied(self):
        self.web.pages.update(coindesk=rss([(NOW - 5 * MIN, "Kraken hacked for $90 million in Zcash", "https://coindesk.com/1")]), decrypt=rss([(NOW - 4 * MIN, "Kraken loses $90 million Zcash in hack", "https://decrypt.co/1")]))
        x, seen = self.make(), []

        def again():
            for f in x.feeds:
                f["next"] = 0
            x._sorted = 0.0
            x.step()
            seen.append((x.stories[-1]["truth"]["s"], len(x.recent("ZEC", 48, 1))))
        again()
        self.now += H
        again()
        self.web.pages["theblock"] = rss([(self.now, "Kraken denies reports of Zcash hack", "https://theblock.co/1")])
        self.now += MIN
        again()
        self.assertEqual([s for s, _ in seen], ["held", "ok", "den"])
        self.assertEqual((seen[0][1], seen[1][1]), (0, 1))
        self.assertFalse(any("hacked" in g["title"] for g in x.recent("ZEC", 48, 1)))

    def test_the_same_article_by_two_doors(self):
        """Google, le plan des nouvelles, puis le flux : un seul article, avec le lien direct, l'heure la plus sûre et tout ce qu'on a appris de sa source."""
        n, day = NOW, NOW - NOW % (24 * H) + 8 * H - 24 * H                                              # 8 h pile : Google ne connaît que le jour
        x = lambda t, url, site="", cite="": {"id": "z", "t": t, "title": "Zcash halving calendar", "url": url, "src": "CoinDesk", "lang": "en", "site": site, "cite": cite}
        G, D = "https://news.google.com/1", "https://coindesk.com/1"
        for first, second, news, want in (
                (x(n - 9, G, "coindesk.com"), x(n - 5, D, "coindesk.com", "bloomberg"), True, (n - 9, D, "coindesk.com", "bloomberg")),        # lien direct, heure du premier
                (x(n - 5, G, "coindesk.com", "x"), x(n - 9, D), True, (n - 9, D, "coindesk.com", "x")),                                        # rien de perdu
                (x(day, G, "coindesk.com"), x(n - 5, D, "coindesk.com"), True, (n - 5, D, "coindesk.com", "")),                                # la vraie heure remplace le jour
                (x(n - 9, D, "coindesk.com"), x(n - 12, G, "coindesk.com"), False, (n - 9, D, "coindesk.com", "")),                            # Google après le journal : rien à apprendre
                (x(n - 9, D, "coindesk.com"), x(n - 9, D, "coindesk.com", "pr"), True, (n - 9, D, "coindesk.com", "pr")),                      # le résumé dit que c'est un communiqué payé
                (x(n - 9, D, "", "x"), x(n - 9, D, "coindesk.com", "pr"), True, (n - 9, D, "coindesk.com", "x"))):
            a = self.make()
            self.assertTrue(a._put(first, n))
            self.assertEqual(a._put(second, n), news, second)
            self.assertEqual(tuple(a.items["z"][k] for k in ("t", "url", "site", "cite")), want)
            self.assertEqual(a.urls[want[1]], "z")
        a = self.make()
        self.assertEqual([a._put({**x(n, D), "id": i, "t": t}, n) for i, t in (("a", n - actu.KEEP), ("b", n - actu.KEEP - 1))], [True, False])
        self.assertTrue(a._put({**x(n - 5, D, "coindesk.com", ""), "id": "c"}, n) and a._put({**x(n - 3, D, "coindesk.com", "x"), "id": "d"}, n))          # titre corrigé : l'ancien s'en va, l'heure reste
        self.assertEqual((sorted(a.items), a.items["d"]["t"], a.items["d"]["cite"]), (["d"], n - actu.KEEP, "x"))
        self.assertTrue(a._put({**x(n - 2, D, "coindesk.com", ""), "id": "e"}, n))
        self.assertEqual(a.items["e"]["cite"], "x")                                                      # et sa source aussi
        self.assertFalse(a._put({**x(n, G), "id": "d"}, n))                                              # l'ancien titre ne revient pas

    def test_old_files_are_still_read(self):
        """Lignes écrites par la V74 : ni site, ni source citée."""
        from pathlib import Path
        d = Path(self.dir) / "actu"
        d.mkdir()
        from datetime import datetime, timezone
        (d / (datetime.fromtimestamp((NOW - H) / 1000, timezone.utc).strftime("%Y-%m-%d") + ".jsonl")).write_text(
            json.dumps(["i1", NOW - H, "Zcash halving calendar", "https://www.coindesk.com/1", "CoinDesk", "en"]) + "\n" + json.dumps(["i2", NOW - H, "Zcash calendar for halving", "https://news.google.com/2", "Decrypt", "en"]) + "\n", encoding="utf-8")
        x = self.make()
        self.assertEqual(sorted((k, v["site"], v["cite"]) for k, v in x.items.items()), [("i1", "", ""), ("i2", "", "")])
        x.sort()
        self.assertFalse(x.stories[0]["sure"])                                                         # Google sans le site du journal : ne compte pas comme source


class RectificatifTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.sent, self.good, self.errors, self.now = [], True, {}, NOW
        send = lambda text: (self.sent.append(text) or True, "") if self.good else (False, "coupé")
        self.make = lambda: na.NewsAlerts(tmp.name, lambda: NS(news_telegram=True, telegram_on=True), lambda: NS(send=send), lambda: [], lambda s: 1.0, lambda: self.now, self.errors)

    def den(self, **kw):
        return story(sure=False, truth={"s": "den", "label": "Démentie", "why": "Un démenti a été publié par CoinDesk.", "n": 2, "den": {"t": NOW - 5 * MIN, "title": "Zcash dément", "url": "https://coindesk.com/9", "src": "CoinDesk", "lang": "fr"}}, **kw)

    def test_only_verified_news_leaves(self):
        for s in ("held", "one", "none", "con"):
            self.make().tick([story(sure=False, truth={"s": s, "label": "x", "why": "y", "n": 1})])
        self.make().tick([self.den()])                                                                 # jamais dite : pas de rectificatif
        self.assertEqual(self.sent, [])

    def test_a_denied_news_is_corrected_once(self):
        x = self.make()
        x.tick([story()])
        x.s["n"] = 3                                                                                   # même quand les trois messages du jour sont partis
        x.tick([self.den()])
        x.tick([self.den()])
        self.make().tick([self.den()])                                                                 # ni après un redémarrage
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[1].split("\n"), ["❌ Rectificatif : une nouvelle que je t'ai envoyée est démentie", "« Zcash bondit »", "Le démenti : « Zcash dément » (CoinDesk, il y a 5 min).", "",
                                                    "Dans le doute, n'en tiens plus compte. Le terminal l'a retirée de l'écran et de ses analyses.", "https://coindesk.com/9"])

    def test_a_news_that_no_longer_holds(self):
        """Sans démenti, mais le journal a changé son titre : le message reprend le titre envoyé, et la raison. L'identifiant de l'article a changé, pas la fiche."""
        x = self.make()
        x.tick([story()])
        less = story(id="neuf", ids={"neuf"}, title="Autre titre", url="https://a.test/9", sure=False, truth={"s": "one", "label": "À confirmer", "why": "Seul A la donne.", "n": 1}, gone={"title": "Zcash bondit", "ids": ["neuf", "x"], "why": "Seul A la donne pour l'instant.", "s": "less"})
        x.tick([less])
        x.tick([less])
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[1].split("\n"), ["❌ Rectificatif : une nouvelle que je t'ai envoyée ne tient plus", "« Zcash bondit »", "Seul A la donne pour l'instant.", "",
                                                    "Dans le doute, n'en tiens plus compte. Le terminal l'a retirée de l'écran et de ses analyses.", "https://a.test/9"])

    def test_verified_late_still_leaves(self):
        """Trois heures après la vérification au plus, et douze heures après la parution."""
        for t, sure_at, want in ((3 * H, None, 1), (3 * H + 1, None, 0), (5 * H, 0, 1), (8 * H, 3 * H, 1), (8 * H, 3 * H + 1, 0), (12 * H, 0, 1), (12 * H + 1, 0, 0)):
            self.sent.clear()
            g = story(t=NOW - t, ids={f"{t}{sure_at}"}, title=f"Zcash {t}{sure_at} bondit", **({} if sure_at is None else {"sure_at": NOW - sure_at}))
            x = self.make()
            x.s.update(told=[], last={}, said=[], n=0)
            x.tick([g])
            self.assertEqual(len(self.sent), want, (t / H, sure_at))

    def test_a_news_cited_in_an_idea_is_corrected_too(self):
        x = self.make()
        x.cited(story(level=2))
        x.cited(story(level=2))
        self.assertEqual((sorted(x.s["quoted"]), x.s["told"]), (["x", "y"], []))                        # retenue une fois ; elle pourra encore partir si elle devient majeure
        self.make().tick([self.den(level=2)])
        self.assertEqual(len(self.sent), 1)

    def test_a_refused_correction_leaves_later(self):
        x = self.make()
        x.tick([story()])
        self.good = False
        x.tick([self.den()])
        self.assertIn("actualité Telegram", self.errors)
        self.good = True
        x.tick([self.den()])
        self.assertEqual(len(self.sent), 2)

    def test_the_other_titles_are_verified_too(self):
        x = self.make()
        o = lambda i, **kw: story(id=i, ids={i}, title=i, src="S", n=1, **kw)
        self.assertNotIn("« rumeur »", x.text(story(), [], NOW, [story(), o("rumeur", sure=False)]))
        self.assertIn("« recoupée »", x.text(story(), [], NOW, [story(), o("recoupée")]))


if __name__ == "__main__":
    unittest.main()
