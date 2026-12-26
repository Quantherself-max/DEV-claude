"""V76 : « Mes trades », la lecture d'une adresse (ingest/compte.py) avec un faux Hyperliquid : rien d'autre à donner que l'adresse, tout l'historique, le suivi
des nouveaux trades, ce qui est gardé sur le PC, et ce qui ne doit jamais l'être (une clé privée, une phrase secrète)."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import fakecompte as fc
from engine import bilan as b
from engine import compte as cp
from ingest import compte as ic
from ingest.core import IngestError, RateLimiter
from ingest.hyper import Link

NOW = 1_780_000_000_000 // fc.DAY * fc.DAY + 15 * fc.HOUR
MARKET = fc.Market(NOW, days=60)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.t = [NOW]
        self.a = fc.Account(MARKET)
        self.srv = fc.Server(self.a)
        self.addCleanup(self.srv.close)

    def wallet(self, **k):
        w = ic.Wallet(self.dir.name, lambda: self.t[0], link=lambda: Link(self.srv.base), sleep=lambda s: None)
        for x in (w.limiter, w.quick):
            x.rate = 1e9
        return w

    def run_all(self, w, n=400):
        """Lit jusqu'à ce qu'il n'y ait plus rien à lire."""
        link = w.link()
        try:
            for _ in range(n):
                s = w.step(link)
                if s:
                    return s
        finally:
            link.close()
        self.fail("la lecture ne finit pas")

    def busy(self, n=30):
        for i in range(n):
            t = MARKET.t0 + fc.DAY + i * 40 * fc.HOUR
            if t + 30 * fc.HOUR > NOW - 3 * fc.DAY:
                break
            c = ("BTC", "ETH", "SOL")[i % 3]
            self.a.trade(c, 1 if i % 4 else -1, t, t + (3 + i % 27) * fc.HOUR, 1000, [(t + fc.HOUR, 500)] if i % 5 == 0 else (), stop=MARKET.px(c, t) * 0.9, how="Stop Market" if i % 6 == 1 else "Market", parts=1 + i % 3)


class AddressTest(unittest.TestCase):
    A = "0x" + "aB" * 20

    def test_what_people_paste(self):
        for x in (self.A, f"  {self.A}\n", self.A.lower(), self.A[2:], f"https://app.hyperliquid.xyz/explorer/address/{self.A}", f"Mon adresse : {self.A}.", f"{self.A} {self.A.lower()}"):
            self.assertEqual(ic.clean(x), self.A.lower())

    def test_what_is_refused(self):
        for x, word in (("", "0x"), ("bonjour", "pas une adresse"), ("0x1234", "pas une adresse"), (self.A + "1", "pas une adresse"), ("0x" + "0" * 40, "vide"), (f"{self.A} 0x{'cd' * 20}", "plusieurs"),
                        ("0x" + "ab" * 32, "clé privée"), ("ab" * 32, "clé privée"), (" ".join(["maison"] * 12), "phrase secrète"), (" ".join(["maison"] * 24), "phrase secrète"), (None, "0x")):
            with self.assertRaises(ValueError) as e:
                ic.clean(x)
            self.assertIn(word, str(e.exception))
            self.assertNotIn("ab" * 20, str(e.exception))                 # le secret n'est jamais répété


class ReadTest(Base):
    def test_everything_from_an_address_alone(self):
        self.busy()
        self.a.trade("HYPE", 1, NOW - 20 * fc.HOUR, None, 900, stop=20.0, goal=60.0)
        w = self.wallet()
        w.follow(fc.ME.upper().replace("0X", "0x"))
        w.seen()
        self.run_all(w)
        T, s = w.trades(), w.status()
        real = sum(float(f["closedPnl"]) - float(f["fee"]) for f in self.a.fills) + sum(float(x["delta"]["usdc"]) for x in self.a.funding)
        self.assertEqual((s["stage"], s["left"], s["error"], w.full, w.fund_full), ("ok", 0, None, True, True))
        self.assertEqual(sum(1 for t in T if t.t1), 30)
        self.assertAlmostEqual(sum(t.net for t in T), real, 2)            # chaque dollar est compté, les frais et le funding aussi
        self.assertEqual(w.check()["gap"], 0.0)
        self.assertEqual(set(w.trig), {"HYPE"})
        self.assertEqual(sorted(k for _, k in w.trig["HYPE"]), ["stop", "tp"])
        done = [t for t in T if t.t1 and t.t1 - t.t0 >= 4 * fc.HOUR]
        self.assertTrue(all("hi" in w.paths[t.id] for t in done))
        self.assertEqual({b.ended(t, w.orders) for t in T if t.t1}, {"stop", "main"})
        P = b.page(T, NOW, w.paths, w.orders, w.orders_from, w.open, w.trig, w.now_paths)
        self.assertEqual((P["open"][0]["name"], P["open"][0]["stop"], P["open"][0]["goal"]), ("HYPE", 20.0, 60.0))
        self.assertIsNotNone(P["open"][0]["hi"])

    def test_the_measured_path_is_the_market_s(self):
        t0 = NOW - 12 * fc.DAY
        self.a.trade("BTC", 1, t0, t0 + 20 * fc.HOUR, 1000)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        t, = w.trades()
        pts = [MARKET.px("BTC", x) for x in range(t0, t0 + 20 * fc.HOUR + 1, fc.GRID)]
        self.assertAlmostEqual(w.paths[t.id]["hi"], (max(pts) / t.entry - 1) * 100 - 0.045, 1)
        self.assertAlmostEqual(w.paths[t.id]["lo"], (min(pts) / t.entry - 1) * 100 - 0.045, 1)

    def test_a_long_history_is_read_from_the_first_day(self):
        for i in range(1300):                                             # 2 600 exécutions : plus que ce que la bourse donne d'un coup
            t = MARKET.t0 + fc.DAY + i * 50 * 60_000
            self.a.trade("SOL", 1, t, t + 20 * 60_000, 100)
        w = self.wallet()
        w.follow(fc.ME)
        link = w.link()
        w.step(link)
        self.assertEqual((len(w.fills), w.full, w.status()["stage"]), (2000, False, "past"))       # les derniers trades d'abord : la page se remplit tout de suite
        self.assertTrue(w.trades())
        self.run_all(w)
        link.close()
        self.assertEqual((len(w.fills), w.full), (2600, True))
        self.assertEqual(sum(1 for t in w.trades() if t.t1 and not t.cut), 1300)
        self.assertLess(sum(1 for d in self.srv.calls if d["type"] == "userFillsByTime"), 8)

    def test_a_very_long_history_takes_several_pages(self):
        for i in range(3500):                                             # 7 000 exécutions : les 2 000 dernières, puis tout le reste depuis le premier jour
            t = MARKET.t0 + fc.DAY + i * 20 * 60_000
            self.a.trade("SOL", 1, t, t + 10 * 60_000, 100)
        w = self.wallet()
        w.follow(fc.ME)
        link = w.link()
        while not w.full:
            w.step(link)
        link.close()
        self.assertEqual(len(w.fills), 7000)
        self.assertFalse(any(t.cut or t.lost for t in w.trades()))

    def test_close_trades_share_one_request_for_candles(self):
        """Dix trades de la même paire dans la même tranche : une seule lecture, et chaque trade a exactement les bougies de sa fenêtre."""
        for i in range(10):
            t = MARKET.t0 + 20 * fc.DAY + i * 12 * fc.HOUR
            self.a.trade("BTC", 1, t, t + 8 * fc.HOUR, 1000)
        self.a.trade("ETH", 1, MARKET.t0 + 20 * fc.DAY, MARKET.t0 + 20 * fc.DAY + 8 * fc.HOUR, 1000)
        w = self.wallet()
        w.follow(fc.ME)
        jobs, measure = [], w.measure
        w.measure = lambda link, job: (jobs.append(job), measure(link, job))
        self.run_all(w)
        self.assertEqual(sorted((j[0], len(j[4])) for j in jobs), [("BTC", 10), ("ETH", 1)])
        for t in w.trades():                                              # la même mesure qu'avec une lecture par trade
            step, x, y = cp.window(t.t0, t.t1, NOW)
            link = w.link()
            B = w.bars(link, t.coin, step, x, y)
            link.close()
            self.assertEqual(w.paths[t.id], cp.path(t, [z for z in B if t.t0 - ic.STEPS[step] <= z[0] < y], ic.STEPS[step], y, NOW))
            self.assertIn("hi", w.paths[t.id])

    def test_a_new_trade_arrives_by_itself(self):
        self.busy(4)
        w = self.wallet()
        w.follow(fc.ME)
        w.seen()
        self.run_all(w)
        rev, n = w.rev, len(w.trades())
        self.a.trade("BTC", -1, NOW - fc.HOUR, None, 700)
        self.t[0] += 16_000
        self.run_all(w)
        self.assertEqual(len(w.trades()), n + 1)
        self.assertGreater(w.rev, rev)
        self.assertIn("BTC", w.open)
        before = len(self.srv.calls)
        self.t[0] += 16_000
        self.run_all(w)
        kinds = [d["type"] for d in self.srv.calls[before:]]
        self.assertEqual(kinds, ["clearinghouseState"])                   # rien n'a bougé : une seule petite lecture

    def test_the_page_closed_reads_much_less(self):
        self.busy(4)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.assertGreater(self.run_all(w), 60)
        w.seen()
        self.t[0] += 16_000
        self.assertLessEqual(self.run_all(w), ic.LIVE_S)

    def test_positions_on_other_exchanges_of_hyperliquid(self):
        m = fc.Market(NOW, 60, {"BTC": (60_000.0, 0.02), "xyz:TSLA": (300.0, 0.02)})
        a = fc.Account(m)
        self.srv.a = a
        a.trade("xyz:TSLA", 1, NOW - 90 * fc.HOUR, NOW - 60 * fc.HOUR, 500)
        a.trade("xyz:TSLA", 1, NOW - 30 * fc.HOUR, None, 500)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.assertEqual((w.dexs(), list(w.open)), (["", "xyz"], ["xyz:TSLA"]))
        o = w.open["xyz:TSLA"]
        self.assertAlmostEqual(o["mark"], m.px("xyz:TSLA", NOW), 3)
        self.assertEqual((o["lev"], o["cross"]), (5, True))
        self.assertEqual(b.page(w.trades(), NOW, w.paths, w.orders)["coins"], [["xyz:TSLA", "TSLA", 1]])

    def test_spot_is_kept_apart(self):
        self.busy(3)
        x = {"coin": "@107", "px": "20", "sz": "10", "side": "B", "time": NOW - 9 * fc.HOUR, "startPosition": "0.0", "dir": "Buy", "closedPnl": "0.0", "oid": 1, "crossed": True, "fee": "0.01", "tid": 1, "feeToken": "HYPE"}
        self.a.spot = [x, {**x, "side": "A", "px": "25", "startPosition": "9.99", "dir": "Sell", "closedPnl": "50.0", "time": NOW - 8 * fc.HOUR, "tid": 2, "oid": 2, "fee": "0.2", "feeToken": "USDC"}]
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.assertEqual(len(w.trades()), 3)
        self.assertEqual(w.spot(), {"n": 1, "net": 49.8})
        self.assertAlmostEqual(ic.fill(x, fc.ME)[cp.FEE], 0.2)            # frais pris en jetons, comptés en dollars

    def test_a_liquidation_is_only_yours_if_it_is_yours(self):
        x = {"coin": "BTC", "px": "20", "sz": "10", "side": "B", "time": 5, "startPosition": "-10", "dir": "Close Short", "closedPnl": "1.0", "oid": 1, "crossed": True, "fee": "0.01", "tid": 1, "feeToken": "USDC"}
        self.assertEqual(ic.fill({**x, "liquidation": {"liquidatedUser": "0xautre", "markPx": "1", "method": "market"}}, fc.ME)[cp.LIQ], 0)
        self.assertEqual(ic.fill({**x, "liquidation": {"liquidatedUser": fc.ME, "markPx": "1", "method": "market"}}, fc.ME)[cp.LIQ], 1)
        self.assertEqual(ic.fill({**x, "dir": "Liquidated Isolated Short"}, fc.ME)[cp.LIQ], 1)
        for bad in ({**x, "px": None}, {**x, "side": "?"}, {**x, "time": "5"}, {**x, "startPosition": "abc"}, {}):
            self.assertIsNone(ic.fill(bad, fc.ME))


class RoleTest(Base):
    def test_an_address_that_never_traded(self):
        w = self.wallet()
        w.follow("0x" + "12" * 20)
        self.run_all(w)
        self.assertIn("n'a jamais rien fait sur Hyperliquid", w.fatal)
        n = len(self.srv.calls)
        self.assertEqual(self.run_all(w), 3600.0)
        self.assertEqual(len(self.srv.calls), n)                          # plus rien n'est demandé

    def test_an_api_wallet_leads_to_its_owner(self):
        self.busy(3)
        api, real = "0x" + "34" * 20, self.a.answer
        self.a.answer = lambda d: {"role": "agent", "data": {"user": fc.ME}} if d.get("user") == api and d["type"] == "userRole" else real(d)
        w = self.wallet()
        w.follow(api)
        w.start()
        self.addCleanup(w.stop)
        end = time.time() + 20
        while time.time() < end and not (w.addr == fc.ME and w.status()["stage"] == "ok"):
            time.sleep(0.02)
        self.assertEqual((w.addr, len([t for t in w.trades() if t.t1])), (fc.ME, 3))
        self.assertIn("clé d'API", w.note)

    def test_sub_accounts_and_vaults(self):
        self.busy(3)
        self.a.role = {"role": "subAccount", "data": {"master": "0x" + "99" * 20}}
        self.a.subs = [{"name": "test", "subAccountUser": "0x" + "77" * 20, "master": fc.ME}]
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.assertIn("sous-compte", w.note)
        self.assertEqual(w.subs, [{"name": "test", "address": "0x" + "77" * 20}])


class DiskTest(Base):
    def test_everything_is_found_again(self):
        self.busy()
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        w.save()
        n = len(self.srv.calls)
        again = self.wallet()
        self.assertEqual((again.addr, again.full, again.fund_full, again.status()["stage"]), (fc.ME, True, True, "ok"))
        self.assertEqual([(t.id, t.t1, round(t.net, 6)) for t in again.trades()], [(t.id, t.t1, round(t.net, 6)) for t in w.trades()])
        self.assertEqual((again.paths, again.orders, again.check()), (w.paths, w.orders, w.check()))
        self.run_all(again)
        kinds = [d["type"] for d in self.srv.calls[n:]]
        self.assertNotIn("userFills", kinds)
        self.assertNotIn("candleSnapshot", kinds)                         # mesuré une fois, gardé

    def test_trades_closed_while_the_terminal_was_off(self):
        self.busy(4)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        w.save()
        t = NOW - 30 * fc.HOUR
        self.a.trade("BTC", 1, t, t + 9 * fc.HOUR, 400)
        again = self.wallet()
        self.run_all(again)
        self.assertEqual(len(again.trades()), 5)
        self.assertEqual(again.status()["left"], 0)

    def test_an_after_exit_not_finished_is_read_later(self):
        t = NOW - 11 * fc.HOUR
        self.a.trade("BTC", 1, t, t + 9 * fc.HOUR, 400)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        k = w.trades()[0].id
        self.assertNotIn("ab", w.paths[k])
        self.assertIn("hi", w.paths[k])
        self.srv.a.m.now, old = NOW, self.srv.a.m.now
        self.t[0] = w.paths[k]["next"] + 60_000
        with mock.patch.object(MARKET, "now", self.t[0]):
            self.run_all(w)
        self.srv.a.m.now = old
        self.assertIn("ab", w.paths[k])

    def test_another_address_then_back(self):
        self.busy(5)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        w.follow("0x" + "56" * 20)
        self.assertEqual((w.trades(), w.open, w.paths, w.total), ([], {}, {}, None))      # rien de l'ancienne ne reste à l'écran
        w.follow(fc.ME)
        self.assertEqual(len(w.trades()), 5)                              # gardés : pas besoin de tout relire

    def test_forgetting_erases_everything(self):
        self.busy(3)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        w.save()
        d = Path(self.dir.name) / "compte"
        self.assertEqual(len(list(d.iterdir())), 2)
        w.forget()
        self.assertEqual((list(d.iterdir()), w.addr, w.trades()), ([], "", []))
        self.assertEqual(self.wallet().addr, "")

    def test_a_private_key_leaves_no_trace(self):
        w, key = self.wallet(), "0x" + "5c" * 32
        with self.assertRaises(ValueError):
            w.follow(key)
        self.assertEqual((w.addr, self.srv.calls, [p for p in Path(self.dir.name).rglob("*") if p.is_file()]), ("", [], []))

    def test_a_broken_file_is_read_again(self):
        self.busy(3)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        w.save()
        p = Path(self.dir.name) / "compte" / f"{fc.ME}.json.gz"
        for raw in (b"", b"abc", p.read_bytes()[:200], fc.json.dumps({"fills": 3}).encode()):
            p.write_bytes(raw)
            again = self.wallet()
            self.assertIn("illisible", again.error)
            self.run_all(again)
            self.assertEqual(len(again.trades()), 3)


class TroubleTest(Base):
    def until(self, ok, s=15.0):
        end = time.time() + s
        while time.time() < end:
            if ok():
                return True
            time.sleep(0.01)
        return False

    def test_too_many_requests_then_it_goes_on(self):
        self.busy(3)
        hits = []
        self.srv.fail = lambda d: 429 if d["type"] == "userFills" and not hits.append(1) and len(hits) < 2 else None
        w = self.wallet()
        w.lender = RateLimiter(800 / 60, 60)
        w.follow(fc.ME)
        w.seen()
        with mock.patch.object(ic.threading.Event, "wait", autospec=True, side_effect=lambda ev, s=None, real=threading.Event.wait: real(ev, min(s, 0.05) if s else s)):
            w.start()
            self.assertTrue(self.until(lambda: w.error and "trop de demandes" in w.error or w.full))
            self.assertGreater(w.limiter.paused_for(), 30)
            w.limiter.not_before = 0.0
            self.assertTrue(self.until(lambda: w.status()["stage"] == "ok"))
            self.assertIsNone(w.error)
            w.stop()
            w.thread.join(5)
        self.assertAlmostEqual(w.lender.rate, 800 / 60)                   # le débit prêté est rendu

    def test_the_budget_is_lent_then_given_back(self):
        w, lender = self.wallet(), RateLimiter(800 / 60, 60)
        w.limiter.rate, w.lender = 240 / 60, lender
        w.hurry(True)
        w.hurry(True)
        self.assertAlmostEqual(lender.rate * 60, ic.LEFT)
        self.assertAlmostEqual((lender.rate + w.limiter.rate) * 60, 1040)  # le total n'augmente pas
        w.hurry(False)
        w.hurry(False)
        self.assertAlmostEqual(lender.rate * 60, 800)
        self.assertAlmostEqual(w.limiter.rate * 60, 240)
        w.hurry(True)
        w.lender = other = RateLimiter(5.0, 60)                           # un autre lecteur l'a remplacé : chacun retrouve le sien
        w.hurry(False)
        self.assertAlmostEqual(lender.rate * 60, 800)
        self.assertEqual(other.rate, 5.0)

    def test_the_share_of_a_reader_that_is_off_is_used(self):
        w = self.wallet()
        w.limiter.rate, w.lender = 240 / 60, None
        w.hurry(True)
        w.hurry(True)
        self.assertAlmostEqual(w.limiter.rate * 60, 240 + 800 - ic.LEFT)
        w.lender = RateLimiter(800 / 60, 60)                              # rallumé entre-temps : il ne reçoit pas ce qu'il n'a pas prêté
        w.hurry(False)
        self.assertAlmostEqual(w.limiter.rate * 60, 240)
        self.assertAlmostEqual(w.lender.rate * 60, 800)

    def test_positions_go_before_the_heavy_reads(self):
        """Quota presque vide : les derniers ordres (120 points) attendent, sans retarder la lecture des positions ni celle d'un trade qui se ferme."""
        self.busy(4)
        w = self.wallet()
        w.follow(fc.ME)
        w.seen()
        self.run_all(w)
        link, asked = w.link(), lambda: [d["type"] for d in self.srv.calls[n:]]
        self.addCleanup(link.close)
        w.limiter.rate, w.limiter.burst, w.limiter.tokens, w.limiter.t = 4.0, 240.0, 60.0, w.limiter.now()
        self.assertAlmostEqual(w.limiter.needs(120), 15, 0)
        self.assertEqual(w.limiter.needs(50), 0)
        n, w.t["orders"], w.t["state"] = len(self.srv.calls), 0.0, self.t[0] - 10_000
        self.assertAlmostEqual(w.step(link), 5, 3)                        # rien n'est demandé : prochain rendez-vous, les positions
        self.assertEqual(asked(), [])
        self.t[0] += 5000
        w.step(link)
        self.assertEqual(asked(), ["clearinghouseState"])
        w.limiter.tokens = 200.0
        self.assertEqual(w.step(link), 0)
        self.assertEqual(asked(), ["clearinghouseState", "historicalOrders"])

    def test_the_file_is_not_written_at_every_pause(self):
        """Première lecture : un enregistrement par minute au plus ; tout est lu : un enregistrement à la fin."""
        self.busy(6)
        w, n = self.wallet(), []
        w.save = lambda: (n.append(w.behind()), setattr(w, "dirty", False))
        real, k = w.step, []
        w.step = lambda link: real(link) or 0 if k.append(1) or len(k) % 2 else 0.01      # une pause sur deux
        w.follow(fc.ME)
        n.clear()
        w.start()
        end = time.time() + 10
        while time.time() < end and (w.behind() or w.dirty):
            time.sleep(0.02)
        seen = list(n)
        w.step = real
        w.stop()
        self.assertEqual(seen[:1], [False])                               # écrit avant l'arrêt, une fois tout lu

    def test_unreadable_answers_do_not_stop_the_thread(self):
        self.busy(3)
        real, n = self.a.answer, []
        self.a.answer = lambda d: "?" if d["type"] in ("userFills", "clearinghouseState", "userFunding", "portfolio") and (n.append(d["type"]) or n.count(d["type"]) == 1) else real(d)
        w = self.wallet()
        w.follow(fc.ME)
        w.seen()
        with mock.patch.object(ic.threading.Event, "wait", autospec=True, side_effect=lambda ev, s=None, real=threading.Event.wait: real(ev, min(s, 0.02) if s else s)):
            w.start()
            self.assertTrue(self.until(lambda: w.status()["stage"] == "ok"))
            w.stop()
        self.assertEqual(len(w.trades()), 3)

    def test_a_coin_that_no_longer_exists(self):
        self.busy(3)
        real = self.a.answer
        self.a.answer = lambda d: None if d["type"] == "candleSnapshot" and d["req"]["coin"] == "ETH" else real(d)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.assertEqual(w.status()["stage"], "ok")                       # la page n'attend pas pour toujours

    def test_an_answer_for_the_previous_address_is_thrown_away(self):
        self.busy(3)
        w = self.wallet()
        w.follow(fc.ME)
        link = w.link()
        real = link.post
        link.post = lambda d: (w.follow("0x" + "56" * 20), real(d))[1]
        with self.assertRaises(IngestError) as e:
            w.step(link)
        link.close()
        self.assertEqual((e.exception.kind, w.fills), ("moved", {}))

    def test_waiting_ends_as_soon_as_something_changes(self):
        w = self.wallet()
        w.follow(fc.ME)
        r, t = [], time.time()
        th = threading.Thread(target=lambda: r.append(w.wait(w.rev, 20)))
        th.start()
        time.sleep(0.05)
        w.changed()
        th.join(5)
        self.assertEqual(r, [w.rev])
        self.assertLess(time.time() - t, 5)
        self.assertEqual(w.wait(w.rev, 0.01), w.rev)


class DetailTest(Base):
    def test_the_path_of_one_trade(self):
        t = NOW - 9 * fc.DAY
        self.a.trade("ETH", 1, t, t + 30 * fc.HOUR, 1000, [(t + 5 * fc.HOUR, 500)], stop=2000.0, how="Stop Market")
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        k = w.trades()[0].id
        d = w.detail(k)
        self.assertEqual((d["from"], d["to"], d["step"], len(d["ins"]), len(d["outs"]), d["stop"]), (t, t + 30 * fc.HOUR, 900_000, 2, 1, 2000.0))
        self.assertTrue(d["bars"][0][0] <= t - 4 * fc.HOUR and d["bars"][-1][0] >= t + 38 * fc.HOUR)
        n = len(self.srv.calls)
        self.assertIs(w.detail(k), d)                                     # le même trade rouvert : rien n'est redemandé
        self.assertEqual(len(self.srv.calls), n)
        with self.assertRaises(KeyError):
            w.detail("BTC-1")

    def test_a_failed_read_says_why(self):
        t = NOW - 9 * fc.DAY
        self.a.trade("ETH", 1, t, t + 30 * fc.HOUR, 1000)
        w = self.wallet()
        w.follow(fc.ME)
        self.run_all(w)
        self.srv.fail = lambda d: 500
        self.assertIn("HTTP 500", w.detail(w.trades()[0].id)["error"])
        self.srv.fail = None
        self.assertIn("bars", w.detail(w.trades()[0].id))


class ServerTest(Base):
    def test_the_terminal_opens_even_if_this_page_is_broken(self):
        """« Mes trades » en panne, ou un lecteur des positions sans débit à prêter : le reste du terminal s'ouvre quand même, et la page dit pourquoi."""
        import server
        from config import Config
        cfg = Config(source="simulated", symbols=("BTCUSDT",), data_dir=self.dir.name, port=0, hyper_base=self.srv.base, hyper_on=False)
        with mock.patch.object(ic, "Wallet", side_effect=OSError("disque illisible")):
            app = server.App(cfg, env_path=Path(self.dir.name) / ".env")
        self.assertIsNone(app.wallet)
        self.assertIn("disque illisible", app.wallet_page()["why"])
        self.assertEqual((app.wallet_page()["ready"], app.wallet_set({"address": fc.ME})["ok"]), (False, False))
        with mock.patch.object(server, "default_hyper", lambda c, s: mock.Mock(spec=["start", "stop"])):
            app = server.App(cfg, env_path=Path(self.dir.name) / ".env")
        self.assertIsNotNone(app.wallet)
        self.assertIsNone(app.wallet.lender)
        app.wallet.hurry(True)                                            # personne à qui emprunter : rien ne casse
        app.wallet.hurry(False)

    def test_the_whole_way_through_the_terminal(self):
        import urllib.error
        import urllib.request

        import server
        from config import Config
        self.busy(6)
        app = server.App(Config(source="simulated", symbols=("BTCUSDT",), data_dir=self.dir.name, port=0, hyper_base=self.srv.base, hyper_on=False), env_path=Path(self.dir.name) / ".env")
        http = server.serve(app)
        threading.Thread(target=http.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        base = f"http://127.0.0.1:{http.server_address[1]}"
        get = lambda p: json.loads(urllib.request.urlopen(base + p, timeout=20).read())

        def post(doc, token=None):
            r = urllib.request.Request(base + "/api/compte", json.dumps(doc).encode(), {"Content-Type": "application/json", "X-Terminal-Token": app.token if token is None else token})
            return json.loads(urllib.request.urlopen(r, timeout=20).read())
        self.assertEqual((get("/api/compte")["ready"], get("/api/compte")["address"]), (False, ""))
        with self.assertRaises(urllib.error.HTTPError) as e:              # une autre page du navigateur ne peut pas changer l'adresse
            post({"address": fc.ME}, "autre")
        self.assertEqual(e.exception.code, 403)
        e.exception.close()
        self.assertIn("clé privée", post({"address": "0x" + "5c" * 32})["detail"])
        self.assertEqual(post({"address": f"https://app.hyperliquid.xyz/explorer/address/{fc.ME}"}), {"ok": True, "address": fc.ME})
        app.wallet.now = lambda: NOW
        for x in (app.wallet.limiter, app.wallet.quick):
            x.rate = 1e9
        app.wallet.start()
        self.addCleanup(app.wallet.stop)
        rev, end = 0, time.time() + 25
        while time.time() < end:
            d = get("/api/compte")
            if d["status"]["stage"] == "ok" and d["check"]:
                break
            rev = get(f"/api/compte/wait?since={d['rev']}")["rev"]
        self.assertEqual((d["ready"], d["sum"]["n"], d["check"]["gap"], len(d["trades"])), (True, 6, 0.0, 6))
        self.assertGreater(rev, 0)
        self.assertTrue(all(len(r["txt"]) > 10 for r in d["trades"]))
        x = get("/api/compte/trade?id=" + d["trades"][0]["id"])
        self.assertEqual((x["from"], bool(x["bars"])), (d["trades"][0]["t0"], True))
        with self.assertRaises(urllib.error.HTTPError) as e:
            get("/api/compte/trade?id=BTC-1")
        self.assertEqual(e.exception.code, 404)
        e.exception.close()
        w = app.wallet
        with mock.patch.object(app, "running", False):
            app._install(app.cfg)
        self.assertIs(app.wallet, w)                                      # les réglages changent : le suivi continue
        self.assertEqual(post({"forget": True}), {"ok": True})
        self.assertEqual(get("/api/compte")["address"], "")
        self.assertEqual(list((Path(self.dir.name) / "compte").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
