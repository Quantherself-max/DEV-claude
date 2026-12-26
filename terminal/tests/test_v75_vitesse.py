"""V75 : la vitesse de l'actualité (ingest/actu.py, server.py) : chaque journal relu au bon moment, un site lent qui ne retarde que lui, le tri dans la seconde,
la page prévenue aussitôt, et les sources relues de près quand une crypto bouge anormalement. Titres inventés."""
from __future__ import annotations
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import server
from config import Config
from engine import calme
from engine import nouvelles as nv
from ingest import actu
from tests.fakenews import FakeNews, plan, rss
from tests.test_v74_actu import NOW, TMP_KW

MIN, H, DAY = nv.MIN, nv.HOUR, nv.DAY


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.now = Path(tmp.name), NOW
        self.web = FakeNews()
        self.addCleanup(self.web.close)

    def make(self, bars=lambda s, a: [], price=None, clock=None, **kw):
        x = actu.Actu(self.dir, ("BTCUSDT", "ZECUSDT"), bars, clock or (lambda: self.now), base=self.web.base, price=price, **kw)
        self.addCleanup(x.stop)
        return x

    def feed(self, x, k):
        return next(f for f in x.feeds if f["key"] == k)


class RythmeTest(Base):
    def test_how_long_a_page_stays_the_same(self):
        for h, want in (({"Cache-Control": "public, max-age=60"}, 60.0), ({"Cache-Control": "max-age=60, s-maxage=20", "Age": "5"}, 15.0), ({"Cache-Control": "max-age=60", "Age": "90"}, None), ({"Cache-Control": "no-store"}, None),
                        ({"Cache-Control": "max-age=0"}, None), ({}, None), ({"Cache-Control": "max-age=60", "Age": "x"}, None), ({"Cache-Control": "no-cache, max-age=60"}, None)):
            self.assertEqual(actu.left(h), want, h)
        self.assertIsNone(actu.left(None))

    def test_each_outlet_is_read_when_its_page_changes(self):
        x = self.make()
        f = dict(self.feed(x, "coindesk"), etag="e")
        for fresh, want in ((None, 30.0), (0.0, 15.0), (5.0, 15.0), (20.0, 21.0), (59.5, 60.0), (300.0, 60.0)):
            self.assertEqual(x._delay(f, fresh), want, fresh)
        self.assertEqual(x._delay({**f, "etag": ""}, 5.0), 30.0)                                        # la page entière à chaque fois : pas plus vite que 30 secondes
        self.assertEqual(x._delay({**f, "every": 120.0}, 5.0), 120.0)                                   # il a demandé qu'on ralentisse
        self.assertEqual(x._delay(self.feed(x, "google_zec_en"), 5.0), 180.0)

    def test_the_answer_of_the_site_sets_the_next_reading(self):
        self.web.heads.update(coindesk={"Cache-Control": "public, max-age=40"}, decrypt={"Cache-Control": "max-age=5"})
        x = self.make()
        t = time.monotonic()
        x.step()
        for k, want in (("coindesk", 41), ("decrypt", 15), ("dlnews", 30), ("google_zec_en", 10)):                    # Google : deux jours, puis six heures dix secondes après
            self.assertAlmostEqual(self.feed(x, k)["next"] - t, want, delta=4, msg=k)

    def test_too_many_requests_slows_down(self):
        self.web.pages["coindesk"] = 429
        x = self.make()
        x.step()
        f = self.feed(x, "coindesk")
        self.assertEqual((f["every"], f["error"]), (60.0, "HTTP 429"))
        for _ in range(5):
            f["next"] = 0
            x.step()
        self.assertEqual(f["every"], 300.0)

    def test_the_list_of_doors(self):
        L = actu.feeds_for(("BTC",))
        self.assertEqual(len({f["key"] for f in L}), len(L))
        self.assertTrue(all(f["url"].startswith("https://") for f in L))
        self.assertTrue(all(f["search"] or f["site"] for f in L))                                       # chaque journal a son site : un lien étranger est refusé
        for f in L:
            if not f["search"]:
                self.assertTrue(actu.nv.ve.same(actu.nv.ve.host(f["url"]), f["site"]) or f["key"] in ("mw",) or f["trial"] or f["key"] == "cnbc", f["key"])
                self.assertGreater(actu.nv.ve.known(f["site"])[1], 0, f["key"])                         # et une place dans la table des sources
        self.assertEqual({f["key"] for f in actu.feeds_for(("BTC",), "http://x") if f["trial"]}, set())
        self.assertGreater(sum(f["trial"] for f in L), 20)

    def test_outlets_on_trial_stay_silent(self):
        x = self.make(feeds=[{"key": k, "name": k, "lang": "en", "url": f"{self.web.base}/{k}", "every": 30.0, "search": False, "site": "", "trial": k != "sur"} for k in ("sur", "bon", "mort")])
        self.web.pages.update(bon=rss([(NOW - H, "Zcash halving calendar", "https://a.test/1")]), mort=404)
        x.step()
        self.assertEqual([(s["name"], s["good"]) for s in x.sources()], [("sur", 1), ("bon", 1)])
        self.assertGreater(self.feed(x, "mort")["next"] - time.monotonic(), 1500)                       # retenté dans une demi-heure
        self.assertTrue(x.first_pass)
        self.feed(x, "bon")["error"] = "HTTP 503"
        self.assertEqual(x.sources()[1]["error"], "HTTP 503")                                           # une fois lu, sa panne se voit

    def test_the_delay_of_each_outlet(self):
        x = self.make()
        x.step()
        for k, late in enumerate((20, 40, 300)):
            self.now += MIN
            self.web.pages["decrypt"] = rss([(self.now - late * 1000, f"Zcash story number {'abc'[k]}", f"https://decrypt.co/{k}")])
            self.feed(x, "decrypt")["next"] = 0
            x.step()
        lag = {s["name"]: s["lag"] for s in x.sources()}
        self.assertEqual((lag["Decrypt"], lag["DL News"]), (40, None))


class FilTest(Base):
    def test_a_slow_site_delays_only_itself(self):
        self.web.slow["coindesk"] = 2.0
        self.web.pages["decrypt"] = plan([(int(time.time() * 1000) - H, "Zcash halving calendar", "https://decrypt.co/1")])
        x, t = self.make(clock=lambda: int(time.time() * 1000)), time.monotonic()
        x.start()
        while not x.stories and time.monotonic() - t < 10:
            time.sleep(0.02)
        self.assertLess(time.monotonic() - t, 1.8)
        self.assertEqual(x.stories[0]["title"], "Zcash halving calendar")

    def test_never_too_many_at_once(self):
        busy, top, lock = [0], [0], threading.Lock()

        def fetch(url, etag, modified):
            with lock:
                busy[0] += 1
                top[0] = max(top[0], busy[0])
            time.sleep(0.02)
            with lock:
                busy[0] -= 1
            return 200, rss([]), "", "", None
        x = self.make(fetch=fetch)
        x.step()
        self.assertLessEqual(top[0], actu.SLOTS)
        self.assertGreater(top[0], 1)
        for f in x.feeds:
            f.update(next=0, url="https://www.exemple.test/" + f["key"])
        self.assertEqual(len(x.launch()), actu.SAME_SITE)                                               # deux lectures au plus sur un même site

    def test_one_reading_at_a_time_and_proven_outlets_first(self):
        """Un journal qui répond lentement n'est jamais lu deux fois en même temps, et les journaux à l'essai ne prennent que deux places."""
        go, seen = threading.Event(), []

        def fetch(url, etag, modified):
            seen.append(url.rsplit("/", 1)[-1])
            go.wait(5)
            return 200, rss([]), "", "", None
        F = lambda k, trial: {"key": k, "name": k, "lang": "en", "url": f"{self.web.base}/{k}", "every": 30.0, "search": False, "site": "", "trial": trial}
        x = self.make(fetch=fetch, feeds=[F("e1", True), F("e2", True), F("e3", True), F("j1", False), F("j2", False)])
        first = x.launch()
        self.assertEqual((len(first), all(t.daemon for t in first), sorted(f["key"] for f in x.feeds if f["busy"])), (4, True, ["e1", "e2", "j1", "j2"]))
        self.assertEqual(x.launch(), [])                                                                # rien de plus tant que ça lit
        go.set()
        for t in first:
            t.join(5)
        self.assertEqual((sorted(seen), any(f["busy"] for f in x.feeds)), (["e1", "e2", "j1", "j2"], False))
        for t in x.launch():
            t.join(5)
        self.assertEqual(seen[4:], ["e3"])                                                              # les autres viennent d'être lus
        big = self.make(fetch=lambda *a: go.wait(5) and (200, rss([]), "", "", None), feeds=[F("e", True)] + [F(f"j{k}", False) for k in range(actu.SLOTS)])
        self.assertEqual([len(big.launch()), next(f["busy"] for f in big.feeds if f["key"] == "e")], [actu.SLOTS, False])                    # toutes les places aux journaux qui répondent

    def test_the_page_hears_within_a_second(self):
        """Du journal à la page : l'article qui confirme une nouvelle la fait apparaître dès sa lecture ; un article seul ne dérange personne. Le journal dit que sa page change chaque seconde ; ici le plancher est baissé."""
        clock = lambda: int(time.time() * 1000)
        with mock.patch.multiple(actu, FLOOR=0.4, AGAIN=0.3):
            self.web.heads["decrypt"] = {"Cache-Control": "max-age=0, s-maxage=1", "Age": "1"}
            self.web.pages["coindesk"] = rss([(clock() - 5 * MIN, "Zcash halving calendar unveiled", "https://coindesk.com/1")])
            x = self.make(clock=clock)
            x.start()
            t = time.monotonic()
            while not x.first_pass and time.monotonic() - t < 10:
                time.sleep(0.02)
            time.sleep(1.2)
            rev, got = x.rev, []
            th = threading.Thread(target=lambda: got.append((x.wait(rev, 10), time.monotonic())))
            th.start()
            time.sleep(0.2)
            t = time.monotonic()
            self.web.pages["decrypt"] = rss([(clock() - 1000, "Zcash halving calendar released", "https://decrypt.co/1")])
            th.join(12)
        self.assertNotEqual(got[0][0], rev)
        self.assertLess(got[0][1] - t, 3.5)
        self.assertEqual([(g["title"], g["n"]) for g in x.page("ZEC")["items"]], [("Zcash halving calendar unveiled", 2)])

    def test_waiting_ends_when_it_must(self):
        x = self.make()
        x.step()
        t = time.monotonic()
        self.assertEqual(x.wait(x.rev, 0.3), x.rev)                                                     # rien de neuf : la durée demandée
        self.assertGreater(time.monotonic() - t, 0.25)
        t = time.monotonic()
        self.assertEqual(x.wait(x.rev - 1, 9), x.rev)                                                   # déjà en retard : tout de suite
        x.waiting = 24
        self.assertEqual(x.wait(x.rev, 9), x.rev)                                                       # trop de pages ouvertes : tout de suite
        self.assertLess(time.monotonic() - t, 1)
        x.waiting, th = 0, threading.Thread(target=x.wait, args=(x.rev, 30))
        th.start()
        time.sleep(0.1)
        x.stop()
        th.join(3)
        self.assertFalse(th.is_alive())                                                                 # l'arrêt du terminal libère tout le monde
        self.assertEqual(x.waiting, 0)

    def test_the_number_only_changes_with_the_news(self):
        self.web.pages["decrypt"] = rss([(NOW - H, "Zcash halving calendar", "https://decrypt.co/1")])
        x = self.make()
        x.step()
        r = x.rev
        x.sort()
        self.assertEqual(x.rev, r)
        self.web.pages["decrypt"] = rss([(NOW - H, "Zcash halving calendar", "https://decrypt.co/1"), (NOW - H, "Kraken hacked for $40 million", "https://decrypt.co/2")])
        self.feed(x, "decrypt")["next"] = 0
        x._sorted = 0.0
        x.step()
        self.assertEqual((x.rev, len(x.stories)), (r, 2))                                               # un article seul ne s'affiche pas : la page n'a pas à se réveiller
        self.web.pages["dlnews"] = rss([(NOW - H, "Zcash halving calendar is out", "https://dlnews.com/1")])        # recoupée : elle devient vérifiée
        self.feed(x, "dlnews")["next"] = 0
        x._sorted = 0.0
        x.step()
        self.assertEqual((x.rev, sorted(g["sure"] for g in x.stories)), (r + 1, [False, True]))

    def test_a_corrected_title_does_not_come_back(self):
        """Un journal corrige son titre ; son autre page montre encore l'ancien : pas de va-et-vient."""
        self.web.pages["decrypt"] = rss([(NOW - H, "Zcash halving calender", "https://decrypt.co/1")])
        x = self.make()
        x.step()
        self.web.pages["decrypt"] = rss([(NOW - H, "Zcash halving calendar", "https://decrypt.co/1")])
        self.web.pages["decrypt_plan"] = plan([(NOW - H, "Zcash halving calender", "https://decrypt.co/1")])
        for _ in range(3):
            for k in ("decrypt", "decrypt_plan"):
                self.feed(x, k).update(next=0, etag="")
                x._sorted = 0.0
                x.step()
                self.assertEqual([y["title"] for y in x.items.values()], ["Zcash halving calendar"])

    def test_a_long_sort_never_eats_the_machine(self):
        x = self.make()
        x._sorted, x._cost, x._new, x.blind = time.monotonic() - 3, 1.0, True, False
        with mock.patch.object(x, "sort") as s:
            x.tidy()
            self.assertEqual(s.call_count, 0)
            x._sorted -= 4
            x.tidy()
            self.assertEqual(s.call_count, 1)


class ChaudTest(Base):
    """Une crypto bouge anormalement : ses sources sont relues tout de suite."""

    def bars(self, s, since):
        import random
        r, p, out = random.Random(3), 100.0, []
        for k in range(9 * 288):
            p *= 1 + r.gauss(0, 0.001)
            out.append((NOW - (9 * 288 - k) * 5 * MIN, p * 1.001, p * 0.999, p))
        return out

    def test_an_abnormal_move_wakes_the_sources(self):
        q = {}
        x = self.make(bars=self.bars, price=lambda p: q.get(p))
        x.step()
        last = x.P["ZEC"].c[-1]
        q.update(ZECUSDT=last * 1.001, BTCUSDT=x.P["BTC"].c[-1])
        x.heat()
        self.assertEqual(x.hot, {})
        self.feed(x, "theblock")["fails"] = 1
        rev, q["ZECUSDT"], self.now = x.rev, last * 1.05, self.now + 6000
        x.heat()
        self.assertEqual((list(x.hot), x.rev), (["ZEC"], rev + 1))
        now = time.monotonic()
        self.assertEqual({k: self.feed(x, k)["next"] <= now for k in ("decrypt", "google_zec_fr", "google_btc_fr", "google_agences", "theblock")},
                         {"decrypt": True, "google_zec_fr": True, "google_btc_fr": False, "google_agences": True, "theblock": False})
        self.assertEqual((x._delay(self.feed(x, "google_zec_fr"), None), x._delay(self.feed(x, "google_btc_fr"), None)), (30.0, 180.0))
        self.assertEqual([h["coin"] for h in x.page("ZEC")["hot"]], ["ZEC"])
        self.assertAlmostEqual(x.page("ZEC")["hot"][0]["move"], 5.0, delta=1.0)
        x.step()
        self.now += 6000
        x.heat()                                                                                        # toujours agitée : pas relu en boucle
        self.assertGreater(self.feed(x, "decrypt")["next"], time.monotonic())
        q["ZECUSDT"], self.now = None, self.now + 11 * MIN
        x.heat()
        self.assertEqual(x.hot, {})

    def test_a_move_of_the_last_quarter_of_an_hour(self):
        """Le mouvement se mesure sur un quart d'heure, pas depuis la dernière bougie ; tant qu'il dure, la recherche rapprochée est prolongée."""
        q = {"ZECUSDT": 105.0, "BTCUSDT": 100.0}
        flat = lambda jump: lambda s, since: [(NOW - k * 5 * MIN, v, v, v) for k in range(9 * 288, 0, -1) for v in [105.0 if s == "ZECUSDT" and k <= jump else 100.0]]
        for jump, want in ((2, ["ZEC"]), (3, ["ZEC"]), (4, []), (40, [])):                              # montée il y a 10 min, 15 min, 20 min (déjà passé), 3 h
            x = self.make(bars=flat(jump), price=q.get)
            x.step()
            x.heat()
            self.assertEqual(list(x.hot), want, jump)
        x = self.make(bars=flat(0), price=q.get)
        x.step()
        for f, v in ((0.5, {}), (0.61, {"ZEC": 0.61})):                                                  # le minimum : 0,6 % en un quart d'heure
            q["ZECUSDT"], x._heat = 100.0 + f, 0
            x.heat()
            self.assertEqual({c: h["move"] for c, h in x.hot.items()}, v)
        self.now += 6000
        q["ZECUSDT"] = 97.0
        x.heat()
        self.assertEqual((x.hot["ZEC"]["until"], x.hot["ZEC"]["since"], x.hot["ZEC"]["move"]), (self.now + actu.HOT, self.now - 6000, -3.0))

    def test_what_is_abnormal(self):
        """La marche à franchir vient des sept derniers jours de cette crypto : dépassée une fois sur deux cents, et jamais sous 0,6 %."""
        M5, n = 5 * MIN, 7 * 288

        def P(f, bars=n + 200, cut=0):
            i = list(range(bars))
            t = [NOW - (bars - k) * M5 for k in i]
            return nv.Prix(t[cut:], [f(k - (bars - n)) for k in i][cut:])                               # f(0) : la première bougie des sept jours
        self.assertEqual(P(lambda k: 100.0).jolt(NOW), 0.6)
        self.assertAlmostEqual(P(lambda k: 100.0 if (k // 3) % 2 else 102.0).jolt(NOW), 2.0, 6)          # chaque quart d'heure fait 2 %
        self.assertEqual(P(lambda k: 100.0 if k > -12 else 150.0 if k % 2 else 100.0).jolt(NOW), 0.6)    # l'agitation d'il y a plus d'une semaine ne compte plus
        self.assertEqual(P(lambda k: 100.0 if k % 700 else 103.0).jolt(NOW), 0.6)                        # trois sursauts en sept jours : rares
        self.assertGreater(P(lambda k: 100.0 if k % 48 else 103.0).jolt(NOW), 2.8)                       # six par jour : c'est sa vie normale
        self.assertIsNone(P(lambda k: 100.0, bars=n, cut=n - 500).jolt(NOW))                             # moins de deux jours de prix : on ne sait pas
        self.assertEqual(P(lambda k: 100.0, bars=n, cut=n - 510).jolt(NOW), 0.6)

    def test_no_price_no_alarm(self):
        x = self.make(bars=self.bars, price=mock.Mock(side_effect=ValueError))
        x.step()
        x.heat()
        self.assertEqual(x.hot, {})
        y = self.make()
        y.heat()
        self.assertEqual(y.hot, {})


class ServeurTest(unittest.TestCase):
    def test_waiting_on_purpose_is_not_a_slow_request(self):
        """La page qui attend l'actualité écrivait « Requête lente » toutes les 25 secondes dans la fenêtre du terminal (vu à l'essai de mise à jour)."""
        clock, said = [0.0], []
        sr = server.SlowRequests(limit=15, now=lambda: clock[0], out=lambda *a, **k: said.append(a[0]))
        with sr.track("GET /api/news/wait?since=5"), sr.track("GET /api/news?coin=ZEC"):
            clock[0] = 26.0
            self.assertEqual(sr.check(), ["GET /api/news?coin=ZEC"])
            clock[0] = 61.0
            self.assertEqual(sr.check(), ["GET /api/news/wait?since=5"])                                 # bloquée pour de vrai : on le dit
        self.assertIn("plus de 15 s", said[0])
        self.assertIn("plus de 60 s", said[1])

    def test_the_route_answers_as_soon_as_something_changes(self):
        clock = lambda: int(time.time() * 1000)
        web = FakeNews({"decrypt": rss([(clock() - H, "Zcash halving calendar", "https://decrypt.co/1")])})
        self.addCleanup(web.close)
        with tempfile.TemporaryDirectory(**TMP_KW) as d:
            app = server.App(Config(source="simulated", symbols=("BTCUSDT", "ZECUSDT"), data_dir=d, port=0, news_base=web.base), env_path=None)
            srv = server.serve(app)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                get = lambda q: json.load(urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/news/wait{q}", timeout=20))["rev"]
                self.assertIsNotNone(app.actu.price)
                app.actu.step()
                r = app.actu.rev
                self.assertEqual((get(""), get("?since=5")), (r, r))
                got, t = [], time.monotonic()
                th = threading.Thread(target=lambda: got.append(get(f"?since={r}")))
                th.start()
                time.sleep(0.3)
                self.assertEqual((app.actu.waiting, calme.page.n), (1, 0))                              # elle dort : les bougies et les calculs de fond n'ont pas à s'écarter pour elle
                web.pages["dlnews"] = rss([(clock() - 1000, "Zcash halving calendar is out", "https://dlnews.com/1")])
                for f in app.actu.feeds:
                    f["next"] = 0
                app.actu._sorted = 0.0
                app.actu.step()
                th.join(10)
                self.assertEqual(got, [r + 1])
                self.assertLess(time.monotonic() - t, 8)
                app.actu, old = None, app.actu
                self.assertEqual(get("?since=1"), 0)                                                    # actualité coupée : la page attendra une minute
                app.actu = old
            finally:
                srv.shutdown()
                srv.server_close()
                app.shutdown()


if __name__ == "__main__":
    unittest.main()
