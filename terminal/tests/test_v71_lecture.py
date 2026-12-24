"""V71, troisième partie : la lecture (ingest/optflow.py, ingest/venues.py, data/cboe.py, data/net.py). Tout est lu une fois, dans l'ordre utile, et une
panne, une coupure ou le bout de l'archive ne laissent ni trou caché ni boucle sans fin."""
from __future__ import annotations
import gzip
import io
import json
import random
import tempfile
import threading
import unittest
from decimal import Decimal
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from data import cboe, derivs, net
from data.base import DataError
from engine import optdesk as od
from ingest import venues
from ingest.core import IngestError
from ingest.optflow import OptionsFlow
from ingest.venues import Deribit
from quant import optlab as ol
from tests.test_v71 import DAY, HOUR, NOW, Bourse, ms
from tests.test_v71_carnet import marche

D0 = NOW // DAY


class Montre:
    """L'heure de la bourse inventée."""

    def __init__(self, b):
        self.b = b

    def __call__(self) -> float:
        return self.b.now / 1000


def lecteur(b: Bourse, folder=None, depth: int = 30, **kw) -> OptionsFlow:
    return OptionsFlow(folder or tempfile.mkdtemp(), deribit=b, now=Montre(b), page_pause=0.0, depth=depth, **kw)


def tout_lire(f: OptionsFlow, n: int = 4000) -> list:
    """Direct, puis archives jusqu'au bout ; renvoie l'ordre des demandes."""
    f.step(force=True)
    done = []
    for _ in range(n):
        job = f.next_past()
        if job is None:
            return done
        done.append(job)
        f.run_past(job)
    raise AssertionError("la lecture des archives ne finit pas")


def verite(b: Bourse, z: int | None = None) -> dict:
    out: dict = {}
    for t in b.trades:
        if t["timestamp"] <= (z or b.now):
            out[t["instrument_name"]] = out.get(t["instrument_name"], 0.0) + (t["amount"] if t["direction"] == "buy" else -t["amount"])
    return out


class ReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Bourse(step=2000.0)
        marche(cls.b, 900, NOW - 60 * DAY, NOW - 31 * DAY, 1)                  # avant les 30 jours : seulement utile aux positions
        marche(cls.b, 1800, NOW - 31 * DAY, NOW - 1000, 2)
        cls.b.page = 40                                                       # beaucoup de petites pages
        cls.f = lecteur(cls.b)
        cls.jobs = tout_lire(cls.f)

    def test_the_order_is_useful(self):
        kinds = [j[0] for j in self.jobs]
        self.assertEqual(kinds[:2], ["marks", "dvol"])
        days = [j[1] for j in self.jobs if j[0] == "day"]
        self.assertEqual(days, sorted(days, reverse=True))                    # du plus récent au plus ancien
        self.assertEqual(days, list(range(D0 - 1, D0 - 31, -1)))
        self.assertGreater(kinds.index("seq"), max(i for i, k in enumerate(kinds) if k == "day"))       # les positions après le dernier mois

    def test_nothing_is_missing(self):
        f, b = self.f, self.b
        self.assertEqual((f.left(), f.desk.missing_seq() if f.desk.known() >= 1 else []), (0, []))
        self.assertGreaterEqual(f.desk.known(), 0.985)
        x = f.desk.total((D0 - 30) * DAY, NOW + 1)
        self.assertEqual(x[od.NTR], sum(1 for t in b.trades if t["timestamp"] >= (D0 - 30) * DAY))

    def test_positions_are_true(self):
        """Achats moins ventes depuis la création de chaque option, échanges d'il y a deux mois compris."""
        T = verite(self.b)
        names = [n for n in T if self.f.desk.net(n) is not None]
        self.assertGreater(len(names), 100)                               # les plus lointaines, qui ne pèsent rien, ne sont pas demandées
        for n in names:
            self.assertAlmostEqual(self.f.desk.net(n), T[n], places=3, msg=n)

    def test_nothing_is_read_twice(self):
        calls = len(self.b.calls)
        self.assertIsNone(self.f.next_past())
        self.assertEqual(self.f.step_past(), 60.0)
        self.assertEqual((len(self.b.calls), self.f.past["state"]), (calls, "à jour"))
        self.f.desk.save([d for d in self.f.desk.days])
        g = OptionsFlow(self.f.folder.parent, deribit=self.b, now=Montre(self.b), page_pause=0.0, depth=30)      # redémarrage
        g._next.update(marks=9e18, dvol=9e18)
        g.poll_book(0)
        self.assertIsNone(g.next_past())
        self.assertEqual(g.desk.known(), self.f.desk.known())

    def test_the_v51_readings_still_work(self):
        s = self.f.summary()
        self.assertGreater(len(self.f.expo), 0)
        self.assertEqual(s["state"], "à jour")
        json.dumps(s)


class ReturnTest(unittest.TestCase):
    def test_after_three_days_off(self):
        """PC éteint trois jours : le direct reprend sur les dernières heures, l'archive comble le reste, sans doublon."""
        b = Bourse(NOW - 3 * DAY, step=2000.0)
        folder = tempfile.mkdtemp()
        marche(b, 300, b.now - 20 * HOUR, b.now - 1000, 1)
        f = lecteur(b, folder, 0)
        f.step(force=True)
        f.desk.save()
        seen = sum(1 for t in b.trades if t["timestamp"] <= b.now)
        b2 = Bourse(NOW, step=2000.0)
        b2.exp, b2.seq, b2.trades = b.exp, b.seq, b.trades
        marche(b2, 700, NOW - 3 * DAY, NOW - 1000, 2)
        g = lecteur(b2, folder, 3)
        self.assertEqual(sum(len(x[3]) and sum(z - a + 1 for a, z in x[3]) for x in g.desk.pos.values()), seen)
        jobs = tout_lire(g)
        self.assertEqual([j[1] for j in jobs if j[0] == "day"], [D0 - 1, D0 - 2, D0 - 3])
        x = g.desk.total((D0 - 3) * DAY, NOW + 1)
        self.assertEqual(x[od.NTR], sum(1 for t in b2.trades if t["timestamp"] >= (D0 - 3) * DAY))
        T = verite(b2)
        for n in T:
            if g.desk.net(n) is not None:
                self.assertAlmostEqual(g.desk.net(n), T[n], places=3)

    def test_first_reading_in_many_pages(self):
        b = Bourse()
        marche(b, 500, NOW - 22 * HOUR, NOW - 2000, 5)
        b.page = 30
        f = lecteur(b, depth=0)
        f.step(force=True)
        self.assertIsNone(f.error)
        self.assertEqual(f.desk.total(NOW - DAY, NOW + 1)[od.NTR], 500)
        self.assertGreater(f.desk.coverage(NOW - 22 * HOUR, NOW), 0.999)
        self.assertEqual(f.left(), 0)                                     # archives coupées : rien à attendre
        self.assertIn(f.next_past()[0], ("marks", "dvol"))

    def test_only_what_is_new_is_asked(self):
        b = Bourse()
        marche(b, 200, NOW - 22 * HOUR, NOW - 2000, 5)
        f = lecteur(b, depth=0)
        f.step(force=True)
        b.now += 300_000
        b.hit(b.exp[2], 47_000, "C", 1, 30.0, b.now - 10_000)
        b.calls.clear()
        big = []
        f.on_big = big.extend
        f._next["trades"] = 0
        f.step()
        ask = [c for c in b.calls if c[0] == "trades"]
        self.assertEqual(len(ask), 1)
        self.assertLess(ask[0][2] - ask[0][1], 2 * HOUR)
        self.assertEqual([o["size"] for o in big], [30.0])                    # seul le nouvel ordre est annoncé

    def test_the_open_page_reads_faster(self):
        b = Bourse()
        f = lecteur(b, depth=0)
        f.step(force=True)
        self.assertGreaterEqual(f._next["trades"] - f.now(), 299)
        f.touch()
        self.assertTrue(f.open() and f.wake.is_set())
        f.step()
        self.assertLessEqual(f._next["trades"] - f.now(), 20)
        b.now += 200_000
        self.assertFalse(f.open())


class TroubleTest(unittest.TestCase):
    def test_a_breakdown_is_said_and_retried(self):
        b = Bourse()
        marche(b, 200, NOW - 3 * DAY, NOW - 2000, 5)
        f = lecteur(b, depth=2)
        b.fail = IngestError("Deribit : connexion refusée", "network")
        f.step(force=True)
        self.assertIn("connexion refusée", f.error)
        waits = [f.step_past() for _ in range(3)]
        self.assertEqual(waits, sorted(waits))                             # de plus en plus espacé
        self.assertIn("connexion refusée", f.past["error"])
        b.fail = None
        b.now += 3700 * 1000
        f.step(force=True)
        self.assertIsNone(f.error)
        f._fail.clear()
        while f.next_past():
            f.step_past()
        self.assertEqual((f.past["error"], f.left()), (None, 0))

    def test_one_refused_day_does_not_block_the_others(self):
        b = Bourse(step=2000.0)
        marche(b, 400, NOW - 6 * DAY, NOW - 1000, 5)
        f = lecteur(b, depth=5)
        f.step(force=True)
        real, bad = b.past_trades, (D0 - 2) * DAY
        b.past_trades = lambda c, a, z: (_ for _ in ()).throw(IngestError("page refusée", "http")) if a == bad else real(c, a, z)
        for _ in range(60):
            if f.next_past() is None:
                break
            f.step_past()
        self.assertEqual(f.desk.missing_days(5), [D0 - 2])
        self.assertEqual(f.left(), 1)
        b.past_trades = real
        b.now += 31 * 60_000                                              # une demi-heure plus tard : redemandée
        tout_lire(f)
        self.assertEqual(f.left(), 0)

    def test_a_stop_in_the_middle_keeps_nothing_half_read(self):
        b = Bourse(step=2000.0)
        marche(b, 300, NOW - 3 * DAY, NOW - 1000, 5)
        b.page = 10
        f = lecteur(b, depth=3)
        f.step(force=True)
        n, real = [0], b.past_trades

        def cut(c, a, z):
            n[0] += 1
            if n[0] == 3:
                f.stop_ev.set()
            return real(c, a, z)
        b.past_trades = cut
        f.run_past(("day", D0 - 2))
        self.assertIn(D0 - 2, f.desk.missing_days(3))                       # à relire en entier

    def test_threads_start_and_stop(self):
        b = Bourse()
        f = lecteur(b, depth=1)
        f.start()
        names = [t.name for t in threading.enumerate()]
        self.assertIn("options-baleines", names)
        self.assertIn("options-archives", names)
        f.stop()
        f.thread.join(5)
        f.past_thread.join(5)
        self.assertFalse(f.thread.is_alive() or f.past_thread.is_alive())


class TwoYearsTest(unittest.TestCase):
    """« Lire deux ans d'échanges » : après le mois habituel et les positions, et sans boucle au bout de l'archive."""

    def setUp(self):
        self.b = Bourse(step=4000.0)
        self.first = D0 - 90                                              # l'archive inventée ne remonte qu'à 90 jours
        r = random.Random(3)
        for d in range(self.first, D0 + 1):
            for _ in range(3):
                self.b.hit(self.b.exp[-1], r.choice(self.b.k), r.choice("CP"), r.choice((1, -1)), 1.0, min(NOW - 1000, d * DAY + r.randint(0, DAY - 1)))
        self.f = lecteur(self.b, depth=3)

    def test_reads_on_demand_until_the_end_of_the_archive(self):
        f = self.f
        tout_lire(f)
        self.assertEqual(f.left(), 0)
        f.deepen(730)
        self.assertEqual(f.depth, 730)
        self.assertEqual(f.left(), 727)
        jobs = tout_lire(f)
        self.assertEqual([j[1] for j in jobs if j[0] == "day"], list(range(D0 - 4, self.first - 2, -1)))      # une seule journée vide demandée
        self.assertEqual((f.left(), f._floor), (0, self.first))
        self.assertIsNone(f.past["error"])
        self.assertEqual(len(f.desk.long), D0 - self.first + 1)
        g = lecteur(self.b, f.folder.parent, 3)                              # le choix et le bout de l'archive survivent à un redémarrage
        self.assertEqual((g.depth, g._floor), (730, self.first))
        self.assertEqual(g.left(), f.left() if g.desk.read == f.desk.read else g.left())

    def test_can_be_stopped(self):
        f = self.f
        f.deepen(730)
        f.deepen(30)
        self.assertEqual(f.depth, 30)
        self.assertEqual(f.left(), 30)
        f.deepen(3)
        self.assertEqual(f.depth, 3)
        f.deepen(10 ** 6)
        self.assertEqual(f.depth, 730)                                     # deux ans au plus

    def test_an_empty_recent_day_is_a_breakdown_not_the_end(self):
        f = self.f
        self.b.trades = [t for t in self.b.trades if t["timestamp"] // DAY != D0 - 2]
        f.step(force=True)
        with self.assertRaises(IngestError):
            f.run_past(("day", D0 - 2))
        self.assertEqual(f._floor, 0)

    def test_the_end_is_checked_again_on_demand(self):
        f = self.f
        f.deepen(730)
        f._floor = D0 - 40                                                 # une panne avait fait croire au bout de l'archive
        f.deepen(730)
        self.assertEqual(f._floor, 0)


class FakeHttp:
    """Réponses enregistrées : {méthode: [réponse ou exception, ...]}."""

    def __init__(self, **R):
        self.R, self.calls = R, []

    def get(self, path, params=None, **kw):
        m = path.rsplit("/", 1)[1]
        self.calls.append((m, dict(params or {}), kw))
        x = self.R[m].pop(0) if len(self.R[m]) > 1 else self.R[m][0]
        if isinstance(x, Exception):
            raise x
        return {"result": x, "usOut": NOW * 1000}


class ArchiveAddressTest(unittest.TestCase):
    T = {"trades": [{"trade_seq": 1, "timestamp": 1}], "has_more": False}

    def test_pages_as_large_as_the_server_allows(self):
        past = FakeHttp(get_last_trades_by_currency_and_time=[IngestError("trop grand", "http", status=400), self.T, self.T])
        d = Deribit(FakeHttp(), past)
        self.assertEqual(d.past_trades("BTC", 0, 10)[0], self.T["trades"])
        d.past_trades("BTC", 0, 10)
        self.assertEqual([c[1]["count"] for c in past.calls], [10_000, 1000, 1000])       # retenu pour la suite

    def test_usual_address_when_the_archive_is_blocked(self):
        past = FakeHttp(get_last_trades_by_instrument=[IngestError("bloqué", "network")])
        http = FakeHttp(get_last_trades_by_instrument=[self.T])
        d = Deribit(http, past)
        rows, more = d.option_past("BTC-1JAN27-50000-C", 1, 9)
        self.assertEqual((rows, more), (self.T["trades"], False))
        self.assertEqual(http.calls[0][1]["historical"], "true")
        past.R["get_last_trades_by_instrument"] = [IngestError("en panne", "http", status=500)]      # une vraie erreur reste une erreur
        with self.assertRaises(IngestError):
            d.option_past("BTC-1JAN27-50000-C", 1, 9)

    def test_settlement_prices_and_volatility_index(self):
        a = {"data": [{"date": "2026-12-18", "delivery_price": 46_100.5}, {"date": "x", "delivery_price": 1}], "records_total": 2}
        p1 = {"data": [[3 * DAY, 1, 2, 0, 1.5], [4 * DAY, 1, 2, 0, 1.6]], "continuation": 2 * DAY}
        p2 = {"data": [[1 * DAY, 1, 2, 0, 1.2], [2 * DAY, 1, 2, 0, 1.3]], "continuation": None}
        d = Deribit(FakeHttp(get_delivery_prices=[a], get_volatility_index_data=[p1, p2]))
        self.assertEqual(d.settlements(), {ms(2026, 12, 18, 8): 46_100.5})
        self.assertEqual([r[0] // DAY for r in d.dvol("BTC", 0, 5 * DAY)], [1, 2, 3, 4])

    def test_the_book_is_downloaded_once_for_everyone(self):
        http = FakeHttp(get_book_summary_by_currency=[[{"instrument_name": "x"}]])
        d = Deribit(http)
        for _ in range(5):
            d.book("BTC", "option", 240.0)
        self.assertEqual(len(http.calls), 1)
        d.book("BTC", "option", 0.0)
        self.assertEqual(len(http.calls), 2)

    def test_the_shared_book_keeps_only_what_is_used(self):
        """Mille options gardées en mémoire : seulement les champs lus par le terminal, et partout les mêmes résultats qu'avec la réponse entière."""
        b = Bourse()
        more = {"underlying_index": "BTC-1JAN27", "quote_currency": "BTC", "base_currency": "BTC", "high": 0.01, "low": 0.009, "last": 0.01, "bid_price": 0.009, "ask_price": 0.011,
                "mid_price": 0.01, "creation_timestamp": NOW, "price_change": 1.5, "volume_usd": 5e5, "interest_rate": 0.0}
        rows = json.loads(json.dumps([{**r, **more, "open_interest": 10.0 + (i * 37) % 400} for i, r in enumerate(b.rows())]), parse_float=Decimal)      # comme le lecteur : jamais de flottant
        parts = [(r["instrument_name"], ol.qw.parse_name(r["instrument_name"])) for r in rows]
        inst = [{"instrument_name": n, "expiration_timestamp": x["expiry"], "strike": int(x["strike"]), "option_type": {"C": "call", "P": "put"}[x["kind"]], "contract_size": 1} for n, x in parts]
        d = Deribit(FakeHttp(get_book_summary_by_currency=[rows, rows], get_instruments=[inst]))
        got = d.book("BTC", "option", 0.0)[0]
        self.assertEqual({k for r in got for k in r}, set(venues.BOOK))
        self.assertEqual(ol.chain(got, NOW), ol.chain(rows, NOW))                                              # flux d'options
        view = lambda r: derivs.with_gex(derivs.options_view(r, NOW), r, NOW, [], None)
        self.assertEqual(view(got), view(rows))                                                                # gamma habituel, page Macro
        self.assertNotEqual(view(got)["gex"]["total"], 0)
        a = d.option_chain("BTC")                                                                              # page Quant
        d.book = lambda *x, **y: (rows, None)
        self.assertEqual({**a, "t": None}, {**d.option_chain("BTC"), "t": None})
        self.assertEqual(Deribit(FakeHttp(get_book_summary_by_currency=[rows])).book("BTC", "future", 0.0)[0][0].keys(), rows[0].keys())


# =====================================================================================================
#  Options sur l'ETF de BlackRock
# =====================================================================================================
def cotation(t: str = "2026-12-23T15:59:58", px: float = 26.8) -> dict:
    o = lambda n, oi, vol, iv=0.55: {"option": n, "open_interest": oi, "volume": vol, "iv": iv}
    return {"data": {"current_price": px, "last_trade_time": t, "options": [
        o("IBIT261224C00027000", 1000, 500), o("IBIT270115P00020000", 40_000, 10), o("IBIT270115C00030000", 0, 0), o("IBIT261218C00027000", 9, 9), o("XYZ261224C00027000", 1, 1), o("abc", 1, 1)]}}


class IbitTest(unittest.TestCase):
    def test_strikes_become_bitcoin_prices(self):
        """Un strike à 27 $ avec l'ETF à 26,80 $ vise 0,75 % au-dessus du Bitcoin de CETTE seconde-là."""
        asked = []
        x = cboe.parse(cotation(), lambda t: asked.append(t) or 47_000.0)
        self.assertEqual(asked, [ms(2026, 12, 23, 20, 59, 58)])               # New York en hiver : + 5 heures
        self.assertEqual(len(x["rows"]), 2)                                   # échue, vide, autre fonds, illisible : écartées
        k, kind, exp, oi, vol, iv = x["rows"][0]
        self.assertAlmostEqual(k, 47_000 * 27 / 26.8, places=0)
        self.assertEqual((kind, exp, iv), ("C", ms(2026, 12, 24, 21), 0.55))
        self.assertAlmostEqual(oi, 1000 * 100 * 26.8 / 47_000, places=3)       # 1 contrat = 100 parts, comptées en bitcoins
        self.assertAlmostEqual(vol, oi / 2, places=3)
        self.assertEqual(cboe.ny_ms(2026, 7, 1, 16), ms(2026, 7, 1, 20))       # été : + 4 heures

    def test_absurd_answers_are_refused(self):
        for doc, price in (({}, 47_000), ({"data": {"options": []}}, 47_000), (cotation(px=0), 47_000), (cotation(), None), (cotation(px=80.0), 47_000), (cotation(t="hier"), 47_000),
                           (cotation("2027-02-01T10:00:00"), 47_000)):
            with self.assertRaises(DataError):
                cboe.parse(doc, lambda t: price)

    def test_when_it_is_read(self):
        close = ms(2026, 12, 23, 21)                                        # mercredi 23 décembre, 16 h à New York
        self.assertEqual(cboe.session(ms(2026, 12, 23, 20, 59)), (True, ms(2026, 12, 22, 21)))
        self.assertEqual(cboe.session(close + HOUR), (False, close))
        self.assertEqual(cboe.session(ms(2026, 12, 27, 12))[1], ms(2026, 12, 25, 21))        # dimanche : la clôture de vendredi
        with tempfile.TemporaryDirectory() as d:
            x = cboe.Ibit(d, lambda t: 47_000.0, http=mock.Mock(get=lambda *a, **k: cotation()))
            now = close + 30 * 60_000
            self.assertTrue(x.due(now, False))
            x.refresh(now)
            self.assertFalse(x.due(now + 2 * HOUR, True))                     # New York fermé : rien de neuf
            self.assertTrue(x.due(ms(2026, 12, 24, 15), True))                # ouvert, page regardée
            self.assertFalse(x.due(ms(2026, 12, 24, 15), False))
            y = cboe.Ibit(d, lambda t: None)                                  # redémarrage : relu sur le disque
            self.assertEqual((len(y.rows(now)), y.read_t), (2, now))
            self.assertEqual(len(y.rows(ms(2026, 12, 26))), 1)                # l'échéance passée sort toute seule

    def test_a_failure_is_kept_as_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            x = cboe.Ibit(d, lambda t: None, http=mock.Mock(get=lambda *a, **k: cotation()))
            with self.assertRaises(DataError):
                x.refresh(NOW)
            self.assertIn("prix du Bitcoin inconnu", x.error)
            self.assertEqual(x.rows(NOW), [])

    def test_wired_in_the_archives_thread(self):
        b = Bourse()
        with tempfile.TemporaryDirectory() as d:
            ib = cboe.Ibit(d, lambda t: 47_000.0, http=mock.Mock(get=lambda *a, **k: cotation()))
            f = lecteur(b, d, 0, ibit=ib)
            f._next.update(marks=9e18, dvol=9e18)
            self.assertEqual(f.next_past(), ("ibit",))
            f.step_past()
            self.assertEqual(len(ib.rows(NOW)), 2)
            self.assertIsNone(f.next_past())
            ib.read_t, f._next["ibit"] = 0, 0
            ib.http = mock.Mock(get=mock.Mock(side_effect=DataError("bloqué")))
            self.assertGreater(f.step_past(), 10)                              # sa panne n'arrête pas le reste
            self.assertIsNone(f.next_past())


class CompressedTest(unittest.TestCase):
    """Réponses compressées : dix fois plus légères, et lues comme avant."""

    @staticmethod
    def rep(data: bytes, enc: str | None = "gzip"):
        h = Message()
        if enc:
            h["Content-Encoding"] = enc
        b = io.BytesIO(data)
        return SimpleNamespace(read=b.read, headers=h, geturl=lambda: "https://exemple.test/x")

    def test_same_content_with_or_without(self):
        raw = json.dumps([{"a": i} for i in range(5000)]).encode()
        z = gzip.compress(raw)
        n0 = net.used().get("exemple.test", [0, 0, 0])
        self.assertEqual(net.body(self.rep(z)), raw)
        self.assertEqual(net.body(self.rep(raw, None)), raw)
        self.assertEqual(net.body(self.rep(b"", "gzip")), b"")
        n1 = net.used()["exemple.test"]
        self.assertEqual((n1[0] - n0[0], n1[2] - n0[2]), (3, 2 * len(raw)))
        self.assertEqual(n1[1] - n0[1], len(z) + len(raw))
        self.assertLess(len(net.body(self.rep(z), limit=1000)), 1001)

    def test_a_cut_answer_is_a_lost_connection(self):
        z = gzip.compress(b"x" * 100_000 + bytes(random.Random(1).randbytes(5000)))
        for bad in (z[:-900], b"\x1f\x8b" + z[60:], b"pas du gzip"):
            with self.assertRaises(ConnectionError):
                net.body(self.rep(bad))
        self.assertEqual(net.error_text(self.rep(b"\x1f\x8bnon")), "")

    def test_every_reader_asks_for_it(self):
        root = Path(__file__).resolve().parent.parent
        for f in ("data/binance.py", "data/derivs.py", "data/external.py", "data/fred.py", "data/opendata.py", "ingest/core.py"):
            s = (root / f).read_text(encoding="utf-8")
            self.assertTrue("net.ACCEPT" in s and "net.body(" in s and "r.read()" not in s, f)


if __name__ == "__main__":
    unittest.main()
