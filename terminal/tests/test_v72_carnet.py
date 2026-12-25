"""V72 · carnet d'ordres sur le graphique : murs d'achat et de vente (un seul prix qui pèse vraiment, là depuis un moment, du bon côté), gros ordres
au marché (toutes les lignes d'un même ordre réunies, une bulle par bougie), échanges à côté du carnet, dessin sans rien empiler."""
from __future__ import annotations
import io
import json
import math
import random
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

from config import Config
from data import heatbook as hb
from data import murs, trades
from data import orderflow as of
from engine import gros
from engine.atr import Candle
from engine.footprint import from_trades
from server import App, make_handler
from tests.test_v69 import PAGE, node, read
from tests.test_v72_page import WORDS

MIN, H, D = 60_000, 3_600_000, 86_400_000
NOW = int(datetime(2026, 12, 23, 12, tzinfo=timezone.utc).timestamp() * 1000)
PX = 70_010.0


def orders(walls=(), base=100_000.0, px=PX, span=0.039, skip=()):
    """(achats, ventes) d'un carnet : `base` dollars par tranche de 20 $, plus des murs (prix, dollars). Le prix est au milieu d'une tranche."""
    bids, asks = [], []
    for k in range(math.floor(px * (1 - span) / 20), math.floor(px * (1 + span) / 20) + 1):
        p = k * 20 + 5.0
        if k not in skip:
            (bids if p < px else asks).append((p, base / p))
    for p, usd in walls:
        (bids if p < px else asks).append((p, usd / p))
    return bids, asks


def book(photos, name="binance", b=None, sym="BTCUSDT", **kw):
    """Carnet photographié : photos = [(ms, achats, ventes)]."""
    b = b or hb.HeatBook(sym, **kw)
    for t, bids, asks in photos:
        b.add(name, t, bids, asks)
    return b


def steady(walls, minutes=40, every=10_000, now=NOW, **kw):
    B = orders(walls, **kw)
    return [(t, *B) for t in range(now - minutes * MIN, now + 1, every)]


def wall(b, px=PX, now=NOW, sym="BTCUSDT"):
    return murs.Murs(sym, b, lambda: px, now=lambda: now / 1000).read()


class MursTest(unittest.TestCase):
    def test_one_wall_each_side(self):
        r = wall(book(steady([(69_000, 9e6), (71_500, 7e6)])))
        self.assertTrue(r["ready"])
        self.assertEqual([(w["side"], w["price"], w["usd"]) for w in r["walls"]], [("ask", 71_500, 7_100_000), ("bid", 69_000, 9_100_000)])      # du plus haut au plus bas
        a, b = r["walls"]
        self.assertEqual((b["lo"], b["hi"], b["ex"], b["sure"]), (69_000, 69_020, {"binance": 9_100_000}, False))
        self.assertEqual(NOW - b["from"], 40 * MIN)                               # les photos commencent avec lui : « depuis plus de 40 minutes »
        self.assertAlmostEqual(b["share"], 9.1e6 / r["depth"]["bid"], places=3)
        self.assertGreater(b["mult"], 80)
        self.assertEqual(r["seen"], {"binance": {"name": "Binance", "t": NOW}})

    def test_money_spread_everywhere_is_not_a_wall(self):
        """Les professionnels étalent des millions sur des dizaines de prix : la zone est lourde, aucun prix ne l'est."""
        zone = [(68_000 + 20 * i, 2e6) for i in range(40)]
        self.assertEqual(wall(book(steady(zone)))["walls"], [])

    def test_share_floor_and_neighbours(self):
        one = lambda usd, base: [w["usd"] for w in wall(book(steady([(69_000, usd)], base=base)))["walls"]]
        self.assertEqual(one(2.5e6, 500_000), [])                                 # 4 % de l'argent posé pour acheter : trop peu
        self.assertEqual(one(4e6, 500_000), [4_500_000])                          # 6 %, neuf fois les voisins
        thick = lambda usd: [w["usd"] for w in wall(book(steady([(68_600 + 20 * i, 6e5) for i in range(40)] + [(69_000, usd)])))["walls"]]
        self.assertEqual(thick(4.2e6), [])                                        # 13 % de l'argent, mais dans une zone déjà épaisse : sept fois ses voisins seulement
        self.assertEqual(thick(5.4e6), [6_100_000])                               # neuf fois : celui-là dépasse vraiment
        self.assertEqual(one(1.2e6, 20_000), [])                                  # énorme pour ce carnet, mais sous 1,5 M$ : pas un mur sur le Bitcoin
        self.assertEqual([murs.floor_of(s) for s in ("BTCUSDT", "btc", "ETHUSDT", "SOLUSDT", "PUMPUSDT", "XYZUSDT")], [1.5e6, 1.5e6, 8e5, 4e5, 6e4, 6e4])

    def test_neighbouring_prices_are_one_wall(self):
        r = wall(book(steady([(71_900, 3e6), (71_980, 4e6), (72_000, 8e6), (72_300, 5e6)])))
        self.assertEqual([(w["price"], w["usd"], w["lo"], w["hi"]) for w in r["walls"]], [(72_300, 5_100_000, 72_300, 72_320), (72_000, 15_300_000, 71_900, 72_020)])

    def test_three_at_most_the_biggest(self):
        r = wall(book(steady([(71_000 + 300 * i, u) for i, u in enumerate((4e6, 9e6, 5e6, 8e6, 6e6))])))
        self.assertEqual([w["price"] for w in r["walls"]], [72_200, 71_900, 71_300])
        self.assertEqual(wall(book(steady([(73_500, 9e6)], span=0.06)))["walls"], [])      # à 5 % du prix : trop loin pour compter

    def test_the_side_is_read_on_each_exchange(self):
        """Coinbase cote 300 $ plus haut : un ordre à 70 205 y attend pour ACHETER, même s'il est au-dessus du prix du graphique."""
        b = book(steady([], minutes=30))
        book([(t, *orders([(70_205, 6e6)], px=70_310.0)) for t in range(NOW - 30 * MIN, NOW + 1, 600_000)], "coinbase", b)
        self.assertEqual([(w["side"], w["price"], w["ex"]) for w in wall(b)["walls"]], [("bid", 70_200, {"coinbase": 6_100_000})])

    def test_two_exchanges_add_up(self):
        b = book(steady([(69_000, 3e6)]))
        book([(t, *orders([(69_010, 2e6)])) for t in range(NOW - 40 * MIN, NOW + 1, 30_000)], "bybit", b)
        w = wall(b)["walls"][0]
        self.assertEqual((w["usd"], w["ex"]), (5_200_000, {"binance": 3_100_000, "bybit": 2_100_000}))

    def test_age(self):
        W = [(69_000, 9e6)]
        come = lambda m: [x for x in steady([]) if x[0] < NOW - m * MIN] + [x for x in steady(W) if x[0] >= NOW - m * MIN]
        w = wall(book(come(25)))["walls"][0]
        self.assertTrue(w["sure"])                                                # on l'a vu arriver
        self.assertAlmostEqual((NOW - w["from"]) / MIN, 25, delta=1.1)
        self.assertEqual(wall(book(come(6)))["walls"], [])                        # là depuis six minutes : pas encore un mur
        half = [x for x in steady([(69_000, 4.7e6)]) if x[0] < NOW - 25 * MIN] + [x for x in steady(W) if x[0] >= NOW - 25 * MIN]
        self.assertEqual(NOW - wall(book(half))["walls"][0]["from"], 40 * MIN)    # la moitié attendait déjà : c'est le même mur
        blink = [(t, *(orders() if NOW - 20 * MIN - 30_000 < t < NOW - 20 * MIN + 30_000 else orders(W))) for t in range(NOW - 40 * MIN, NOW + 1, 10_000)]
        self.assertEqual(NOW - wall(book(blink))["walls"][0]["from"], 40 * MIN)   # une photo isolée plus maigre ne coupe pas l'âge

    def test_next_to_the_price_it_takes_half_an_hour(self):
        near = [(69_965, 9e6)]                                                    # à 0,06 % du prix : l'argent y est tout le temps
        came = lambda m: [x for x in steady([]) if x[0] < NOW - m * MIN] + [x for x in steady(near) if x[0] >= NOW - m * MIN]
        self.assertEqual(wall(book(came(20)))["walls"], [])
        self.assertEqual(len(wall(book(came(33)))["walls"]), 1)

    def test_terminal_off_for_a_while(self):
        """Vingt minutes sans aucune photo : on ne sait plus ; l'âge s'arrête là et se dit « au moins »."""
        w = wall(book([x for x in steady([(69_000, 9e6)], minutes=90) if not NOW - 50 * MIN < x[0] < NOW - 30 * MIN]))["walls"][0]
        self.assertFalse(w["sure"])
        self.assertAlmostEqual((NOW - w["from"]) / MIN, 30, delta=1.1)

    def test_one_hour_earlier(self):
        grow = [(t, *orders([(69_000, 9e6 if t > NOW - 30 * MIN else 6e6)])) for t in range(NOW - 90 * MIN, NOW + 1, 10_000)]
        self.assertAlmostEqual(wall(book(grow))["walls"][0]["hour"], 6.1e6, delta=2e4)

    def test_the_hour_before_is_the_hour_before(self):
        """« 6 M$ il y a une heure » : le montant d'il y a une heure, pas celui d'il y a 40 minutes ni d'il y a deux heures."""
        at = lambda m: 5e6 if m < 57 else 6e6 if m < 63 else 8e6
        W = [(NOW - m * MIN, *orders([(69_000, at(m))])) for m in range(150, -1, -1)]
        w = wall(book(W))["walls"][0]
        self.assertEqual((w["usd"], w["hour"]), (5_100_000, 6_100_000))
        self.assertIsNone(wall(book(W[-50:]))["walls"][0]["hour"])                 # 50 minutes de photos : on ne sait pas

    def test_age_beyond_the_first_hour(self):
        """Une mesure par minute, puis toutes les cinq minutes : l'heure d'arrivée est juste à cinq minutes près, et se dit sûre."""
        for m in (45, 61, 95, 240):
            P = [(NOW - k * MIN, *orders([(69_000, 9e6)] if k < m else ())) for k in range(300, -1, -1)]
            w = wall(book(P))["walls"][0]
            self.assertTrue(w["sure"])
            self.assertTrue(-1 <= m - (NOW - w["from"]) / MIN <= (1 if m < 60 else 5), (m, (NOW - w["from"]) / MIN))

    def test_three_thin_photos_are_a_departure_two_are_not(self):
        away = lambda n: [(NOW - k * MIN, *orders(() if 20 <= k < 20 + n else [(69_000, 9e6)])) for k in range(50, -1, -1)]
        self.assertEqual([(w["sure"], (NOW - w["from"]) / MIN) for n in (1, 2, 3) for w in wall(book(away(n)))["walls"]], [(False, 50), (False, 50), (True, 19)])

    def test_an_exchange_without_a_photo_says_nothing(self):
        """Le mur est à 80 % sur Binance. Huit minutes sans photo de Binance : ce n'est pas un départ, l'âge continue ; douze : on ne sait plus."""
        for hole, age, sure in ((8, 45, False), (12, 20, False)):
            b = book([x for x in steady([(69_000, 8e6)], minutes=45, every=MIN) if not NOW - (20 + hole) * MIN <= x[0] < NOW - 20 * MIN])
            book(steady([(69_010, 1.9e6)], minutes=45, every=30_000), "bybit", b)
            w = wall(b)["walls"][0]
            self.assertEqual((w["sure"], (NOW - w["from"]) / MIN), (sure, age), hole)
        # une photo qui ne va pas jusqu'au mur ne dit pas qu'il n'y était pas
        b = book([(t, *orders([(68_000, 9e6)])) for t in range(NOW - 30 * MIN, NOW + 1, MIN)])
        book([(t, *orders(span=0.02)) for t in range(NOW - 60 * MIN, NOW - 30 * MIN, MIN)], b=b)      # avant : les photos s'arrêtaient à 2 % du prix, le mur est à 2,9 %
        w = wall(b)["walls"][0]
        self.assertEqual((w["sure"], (NOW - w["from"]) / MIN), (False, 30))

    def test_the_same_money_is_never_counted_twice(self):
        """OKX arrive deux fois : le carnet en direct (près du prix) et la photo profonde. Là où les deux voient le même prix, un seul montant compte ; au-delà, la profonde complète."""
        b = book(steady([(69_700, 6e6)], minutes=30, span=0.006), "okx")
        book([(t, *orders([(69_700, 6e6), (68_400, 5e6)])) for t in range(NOW - 33 * MIN, NOW + 1, 3 * MIN)], "okxDeep", b)
        r = wall(b)
        self.assertEqual([(w["price"], w["usd"], w["ex"]) for w in r["walls"]], [(69_700, 6_100_000, {"okx": 6_100_000}), (68_400, 5_100_000, {"okx": 5_100_000})])
        lots = math.floor(PX / 20) - math.floor(PX * 0.961 / 20) + 1                # une tranche de base par prix, une seule fois
        self.assertAlmostEqual(r["depth"]["bid"], lots * 1e5 + 11e6, delta=2.1e5)
        self.assertEqual([round(w["hour"] or 0) for w in r["walls"]], [0, 0])
        ph = murs.Photos(b)
        k = lambda p: math.floor(p / 20)
        self.assertEqual([round(ph.zone("okx", NOW, k(p), k(q))) for p, q in ((69_700, 69_700), (69_500, 69_700), (68_400, 68_400))], [6_100_000, 6_100_000 + 10 * 100_000, 5_100_000])
        self.assertEqual((ph.zone("okx", NOW, k(60_000), k(60_100)), ph.zone("bybit", NOW, k(69_700), k(69_700))), (None, None))      # hors de la photo, ou pas de photo : inconnu, pas zéro

    def test_neighbours_near_the_price_and_at_the_edge(self):
        """Juste sous le prix, la moitié des voisins sont du côté des ventes : ils ne comptent pas pour des prix vides, sinon n'importe quel ordre y passerait pour un mur."""
        self.assertEqual([murs._median(x) for x in ([], [3], [3, 1], [5, 1, 3], [4, 1, 3, 2])], [0.0, 3, 2, 3, 2.5])
        S = lambda usd: [(t, *orders([(69_900, usd)], base=300_000)) for t in range(NOW - 40 * MIN, NOW + 1, MIN)]
        self.assertEqual([[w["mult"] for w in wall(book(S(usd)))["walls"]] for usd in (2.0e6, 2.4e6)], [[], [9.0]])      # 7,7 fois les voisins : non ; 9 fois : oui
        edge = [(67_250, usd) for usd in (2.0e6,)]                                 # à 3,94 % du prix : les voisins d'un seul côté
        self.assertEqual(wall(book(steady(edge, base=300_000, span=0.045)))["walls"], [])

    def test_silence_rather_than_old_walls(self):
        b = book(steady([(69_000, 9e6)]))
        self.assertEqual(wall(b, now=NOW + 3 * MIN), {"symbol": "BTCUSDT", "now": NOW + 3 * MIN, "ready": False, "walls": [], "why": "le carnet n'arrive plus : murs masqués", "last": NOW})
        self.assertEqual([wall(b, now=NOW + ms)["ready"] for ms in (120_000, 120_001)], [True, False])      # deux minutes sans photo, pas plus
        self.assertFalse(wall(hb.HeatBook("BTCUSDT"))["ready"])
        self.assertFalse(wall(hb.HeatBook("XYZUSDT"), sym="XYZUSDT")["ready"])

    def test_read_again_every_five_seconds(self):
        clock, b = [NOW / 1000], book(steady([(69_000, 9e6)]))
        m = murs.Murs("BTCUSDT", b, lambda: PX, now=lambda: clock[0])
        a = m.read()
        clock[0] += 3
        self.assertIs(m.read(), a)
        clock[0] += 2                                                             # cinq secondes pile
        b2 = m.read()
        self.assertIsNot(b2, a)
        clock[0] -= 60                                                            # l'horloge de l'ordinateur recule : on relit, on ne reste pas bloqué
        self.assertIsNot(m.read(), b2)

    def test_books_beyond_the_live_feed(self):
        b = book(steady([]))
        book([(NOW - 40_000, *orders([(68_000, 5e6)]))], "okxDeep", b)
        deep = murs.Murs("BTCUSDT", b, lambda: PX, now=lambda: NOW / 1000).deep()
        self.assertEqual({(ex, side) for ex, side, _, _ in deep["rows"]}, {("OKX", "bid"), ("OKX", "ask")})      # Binance arrive en direct : pas dans la photo
        self.assertEqual([round(v) for ex, side, p, v in deep["rows"] if p == 68_010], [5_100_000])

    def test_books_beyond_the_live_feed_by_hand(self):
        """Chaque ligne : la bourse, le côté lu sur SON prix, le milieu de la tranche, les dollars. Rien pour une tranche vide, une photo trop vieille ou une bourse sans prix."""
        b, clock, px = hb.HeatBook("BTCUSDT"), [NOW / 1000], [70_010.0]
        m = murs.Murs("BTCUSDT", b, lambda: px[0], now=lambda: clock[0])
        self.assertIsNone(m.deep())                                               # aucune photo encore
        book([(NOW - 99_000, [(69_990, 1), (69_950, 2)], [(70_030, 3)])], "bybit", b)
        book([(NOW - 1_200_000, [(70_290, 1)], [(70_330, 2)])], "coinbase", b)      # Coinbase cote 300 $ plus haut
        book([(NOW - 421_000, [(69_990, 5)], [(70_030, 5)])], "okxDeep", b)       # sept minutes et une seconde : trop vieille
        self.assertIsNone(m.deep())                                               # relu au plus toutes les cinq secondes
        clock[0] += 5
        read_ = lambda d: [(ex, s, p, round(v)) for ex, s, p, v in d["rows"]]
        first = m.deep()
        self.assertEqual((first["step"], read_(first)), (20.0, [("Coinbase", "bid", 70_290.0, 70_290), ("Coinbase", "ask", 70_330.0, 140_660)]))      # Bybit : 104 secondes, trop vieille aussi
        self.assertIs(m.deep(), first)
        book([(NOW + 9_000, [(69_990, 1), (69_950, 2)], [(70_030, 3)])], "bybit", b)
        clock[0] += 5
        self.assertEqual(read_(m.deep())[:3], [("Bybit", "bid", 69_950.0, 139_900), ("Bybit", "bid", 69_990.0, 69_990), ("Bybit", "ask", 70_030.0, 210_090)])
        b.mids.clear()                                                            # prix de la bourse inconnu : celui du graphique ; ni l'un ni l'autre : rien
        clock[0] += 5
        self.assertEqual([x[:2] for x in read_(m.deep())][3:], [("Coinbase", "ask"), ("Coinbase", "ask")])
        px[0], clock[0] = None, clock[0] + 5
        self.assertIsNone(m.deep())

    def test_light_photos_of_the_other_pairs(self):
        """SOL et PUMP n'ont pas d'heatmap : au-delà d'une heure, une photo toutes les cinq minutes suffit pour l'âge d'un mur."""
        S = lambda t: (t, [(150 - 0.05 * i - 0.02, 5_000 / 150) for i in range(110)] + [(148.02, 2e6 / 148)], [(150 + 0.05 * i + 0.02, 5_000 / 150) for i in range(110)])
        b = book([S(t) for t in range(NOW - 5 * H, NOW + 1, 30_000)], sym="SOLUSDT", thin=True)
        n = len(b.series["binance"])
        self.assertLess(n, 60 + 5 * 12 + 130)                                     # 600 photos lues, moins de 200 gardées
        w = wall(b, px=150.0, sym="SOLUSDT")["walls"][0]
        self.assertEqual((w["side"], w["price"], w["usd"] > 2e6), ("bid", 148.0, True))
        self.assertAlmostEqual((NOW - w["from"]) / H, 5, delta=0.1)


class MursByHandTest(unittest.TestCase):
    """Les murs recalculés une deuxième fois, sans une ligne du moteur, à partir de la définition écrite en tête de data/murs.py : des centaines de carnets inventés, quatre bourses,
    des photos qui manquent, des murs qui arrivent, partent ou s'amaigrissent. Chaque chiffre de chaque mur doit être le même."""
    AGE = {"binance": 45_000, "okx": 45_000, "okxDeep": 420_000, "bybit": 100_000, "coinbase": 1_300_000}      # une photo plus vieille ne compte plus

    def random_book(self, r):
        """Un carnet de 20 $ en 20 $ autour de 70 000 $ : du bruit, une poignée de gros ordres, chacun avec son arrivée, son départ et ses trous."""
        b, long = hb.HeatBook("BTCUSDT"), r.choice((4, 9, 10, 25, 50, 95, 190))
        b.step, px = 20.0, 70_000 + r.uniform(-500, 500)
        mid, noise, walls = int(px // 20), r.choice((30_000, 120_000, 400_000)), []
        for _ in range(r.randint(1, 9)):
            near = r.random() < 0.35
            k = mid + (r.randint(-5, 5) if near else r.randint(-150, 150))
            walls.append((k, r.choice((1.2e6, 1.6e6, 2.5e6, 4e6, 7e6, 12e6)) * r.uniform(0.9, 1.2), r.choice((1, 1, 1, 0.55, 0.45, 0.2)), r.choice((0, 0, 3, 9, 10, 11, 12, 29, 30, 31, 32, 58, 61, 70, 92)), r.randint(1, 40)))
            if r.random() < 0.4:                                                  # un voisin : même mur s'il est assez gros et assez près
                walls.append((k + r.choice((-7, -6, -5, -4, -2, -1, 1, 3, 4, 5, 6, 7)), walls[-1][1] * r.choice((0.2, 0.24, 0.27, 0.5, 0.9)), 1, walls[-1][3], 0))
        for name in self.AGE:
            if r.random() < (0.05 if name == "binance" else 0.5):
                continue
            t, step = NOW - long * MIN + r.randint(0, 40_000), {"binance": 20_000, "okx": 30_000, "okxDeep": 170_000, "bybit": 60_000, "coinbase": 590_000}[name]
            off, wide = r.choice((0, 0, 0, 40, -40, 300)), {"okx": 25}.get(name, r.choice((90, 139, 160)))
            hole, share = (r.randint(0, 80), r.choice((0, 0, 0, 2, 8, 14))), r.choice((1, 0.6, 0.3, 0.02))
            b.mids[name] = px + off if r.random() < 0.9 else None
            if b.mids[name] is None:
                del b.mids[name]
            S = b.series[name]
            while t <= NOW:
                m = (NOW - t) / MIN
                if not hole[0] < m < hole[0] + hole[1]:
                    k0 = mid - wide + r.randint(-1, 1)
                    arr = [noise * share * r.choice((0, 0.5, 1, 1, 1.5)) for _ in range(2 * wide)]
                    for k, usd, before, came, blink in walls:
                        if 0 <= k - k0 < len(arr) and not (blink and int(m) == blink):
                            arr[k - k0] += usd * share * (1 if m <= (came or 1e9) else before if before < 1 else 0)
                    S.append((t, k0, arr))
                t += step + r.randint(0, step // 4)
        return b, px

    def at(self, b, name, t, ka, kb):
        """La photo de cette série à cet instant, entre deux tranches : {tranche: dollars}, ou None."""
        old, last = [x for x in b.series[name] if x[0] <= t], max(x[0] for S in b.series.values() for x in S)
        age = max(self.AGE[name], 330_000) if t < last - 59 * MIN else self.AGE[name]         # au-delà d'une heure, une photo toutes les cinq minutes suffit
        if not old or t - old[-1][0] > age:
            return None
        k0, arr = old[-1][1:]
        return {k: arr[k - k0] for k in range(max(ka, k0), min(kb, k0 + len(arr) - 1) + 1)}

    def money(self, b, ex, t, ka, kb):
        """L'argent d'une bourse, prix par prix ; la photo profonde d'OKX ne sert que là où le carnet en direct ne va pas."""
        P = [x for x in (self.at(b, n, t, ka, kb) for n in ((ex, "okxDeep") if ex == "okx" else (ex,))) if x is not None]
        return {k: v for x in P[::-1] for k, v in x.items()} if P else None

    def by_hand(self, b, px, now, floor):
        cut = lambda p: math.floor(p / 20)
        lo, hi, T = cut(px * 0.96), cut(px * 1.04), {}
        shots = {ex: self.money(b, ex, now, 0, 10 ** 6) for ex in ("binance", "okx", "bybit", "coinbase")}
        side = {"bid": {}, "ask": {}}
        for ex, m in shots.items():
            own = next((b.mids[n] for n in ((ex, "okxDeep") if ex == "okx" else (ex,)) if n in b.mids), px)
            for k, v in (m or {}).items():
                if v and lo <= k <= hi:
                    x = side["bid" if k * 20 + 10 < own else "ask"]
                    x[k] = x.get(k, 0) + v
        for s, X in side.items():
            other, total, taken, found = side["ask" if s == "bid" else "bid"], sum(X.values()), set(), []
            for k in sorted(X, key=lambda k: -X[k]):
                if X[k] < 0.05 * total or X[k] < floor or len(found) == 12:
                    break
                if k in taken:
                    continue
                around = sorted(X.get(j, 0) for j in range(max(lo, k - 25), min(hi, k + 25) + 1) if j != k and not (j in other and j not in X))
                n = len(around)
                usual = (around[(n - 1) // 2] + around[n // 2]) / 2 if n else 0
                if usual and X[k] < 8 * usual:
                    continue
                same = [j for j in X if abs(j - k) <= int(px * 0.0015 / 20) and j not in taken and X[j] >= X[k] / 4]
                taken |= set(range(min(same), max(same) + 1))
                found.append((sum(X[j] for j in same), k, same, X[k] / usual if usual else None))
            T[s] = []
            for usd, k, same, mult in sorted(found, key=lambda x: -x[0]):
                if len(T[s]) == 3:
                    break
                who = {ex: sum(m.get(j, 0) for j in same) for ex, m in shots.items() if m}
                who = {ex: v for ex, v in who.items() if v > usd / 50}
                since, seen, hour = self.since(b, min(same), max(same), now, who)
                first = min(S[0][0] for S in b.series.values() if S)
                need = 30 * MIN if abs((k * 20 + 10) / px - 1) < 0.001 else 10 * MIN
                if now - since < need and (seen or now - first >= 10 * MIN):
                    continue                                                      # trop jeune (si les photos viennent de commencer, on ne peut pas le savoir)
                T[s].append({"side": s, "price": k * 20, "lo": min(same) * 20, "hi": max(same) * 20 + 20, "usd": round(usd), "share": round(usd / total, 4), "mult": round(mult, 1) if mult else None,
                             "from": since, "sure": seen, "hour": None if hour is None else round(hour), "ex": {ex: round(v) for ex, v in who.items()}})
            T[s].sort(key=lambda w: -w["price"])
        return T, {s: sum(X.values()) for s, X in side.items()}

    def since(self, b, ka, kb, now, who):
        """On remonte : minute par minute pendant une heure, puis toutes les cinq minutes."""
        first, total = min(S[0][0] for S in b.series.values() if S), sum(who.values())
        there = known = now
        thin, hour = 0, None
        for i in range(1, 10_000):
            t = now - (i * MIN if i <= 60 else 60 * MIN + (i - 60) * 5 * MIN)
            if t < first:
                return there, False, hour
            M = {ex: m for ex, m in ((ex, self.money(b, ex, t, ka, kb)) for ex in who) if m}      # une photo qui ne va pas jusque-là ne dit rien
            read_ = sum(who[ex] for ex in M)
            if read_ < 0.3 * total:
                if known - t > 10 * MIN:
                    return there, False, hour
                continue
            known, got = t, sum(v for m in M.values() for v in m.values())
            if hour is None and i >= 60:
                hour = got * total / read_
            if got >= read_ / 2:
                there, thin = t, 0
                continue
            thin += 1
            if thin == 3 or i >= 60:
                return there, True, hour

    def test_same_walls(self):
        r, seen = random.Random(72), {"n": 0, "none": 0, "sure": 0, "near": 0, "hour": 0, "many": 0, "young": 0}
        for i in range(420):
            b, px = self.random_book(r)
            if not any(b.series.values()):
                continue
            now, floor = NOW + r.choice((0, 0, 7_000, 60_000)), 1.5e6
            got = murs.find(murs.Photos(b), px, now, floor)
            want, depth = self.by_hand(b, px, now, floor)
            for s in ("ask", "bid"):
                self.assertEqual(len(got[s]), len(want[s]), (i, s, got[s], want[s]))
                for g, w in zip(got[s], want[s]):
                    for k in ("usd", "hour"):                                     # des sommes faites dans un autre ordre : au dollar près
                        self.assertEqual(g[k] is None, w[k] is None, (i, s, k))
                        self.assertAlmostEqual(g[k] or 0, w[k] or 0, delta=1, msg=(i, s, k))
                    self.assertAlmostEqual(g["share"], w["share"], delta=1.1e-4)
                    self.assertAlmostEqual(g["mult"] or 0, w["mult"] or 0, delta=0.11)
                    self.assertEqual(list(g["ex"].values()), sorted(g["ex"].values(), reverse=True))
                    self.assertEqual({k: abs(v - w["ex"].get(k, -9)) <= 1 for k, v in g["ex"].items()}, dict.fromkeys(w["ex"], True), (i, s))
                    self.assertEqual([g[k] for k in ("side", "price", "lo", "hi", "from", "sure")], [w[k] for k in ("side", "price", "lo", "hi", "from", "sure")], (i, s))
                    for k, v in (("n", 1), ("sure", g["sure"]), ("near", abs(g["price"] + 10 - px) < px / 1000), ("hour", g["hour"] is not None), ("young", now - g["from"] < 10 * MIN)):
                        seen[k] += bool(v)
                seen["many"] += len(got[s]) == 3
                seen["none"] += not got[s]
                self.assertAlmostEqual(got["depth"][s], depth[s], delta=1)
        for k, least in {"n": 300, "none": 100, "sure": 40, "near": 40, "hour": 60, "many": 15, "young": 10}.items():
            self.assertGreater(seen[k], least, seen)                              # les carnets inventés passent bien partout


class GrosTest(unittest.TestCase):
    def test_lines_of_one_order_are_one_order(self):
        """Un achat de 1,2 M$ qui traverse quatre prix arrive en quatre lignes : aucune ne dépasse 500 000 $, l'ordre si."""
        g = gros.Gros(500_000)
        for p, q in ((70_000, 4), (70_001, 5), (70_003, 4), (70_004, 4)):
            g.add(p, q, False, 1000)
        g.add(70_004, 3, True, 1000)                                              # une vente à la même milliseconde : un autre ordre
        g.add(70_000, 6, False, 1001)
        g.add(70_000, 9, True, 2000)
        g.flush()
        usd = 4 * 70_000 + 5 * 70_001 + 4 * 70_003 + 4 * 70_004
        self.assertEqual([(t, round(p, 3), round(u)) for t, p, u in g.after(0)], [(1000, round(usd / 17, 3), usd), (2000, 70_000, -630_000)])

    def test_one_row_per_candle(self):
        g, per = gros.Gros(100_000), 5 * MIN
        for t, p, q, sell in ((10, 100, 2000, False), (20_000, 101, 1000, True), (299_999, 99, 1500, False), (300_000, 102, 3000, True), (900_000, 100, 900, False)):
            g.add(p, q, sell, t)
        g.flush()
        got = gros.rows(g, None, None, per, 100_000)
        self.assertEqual([(b, a, v, n, lo, hi, top) for b, a, v, n, _, lo, hi, top in got], [(0, 348_500, 101_000, 3, 99, 101, 200_000), (300_000, 0, 306_000, 1, 102, 102, 306_000)])
        self.assertAlmostEqual(got[0][4], (100 * 200_000 + 101 * 101_000 + 99 * 148_500) / 449_500)      # à leur prix moyen, pesé par les dollars
        self.assertEqual([r[0] for r in gros.rows(g, None, None, per, 200_000)], [0, 300_000])
        self.assertEqual(gros.rows(g, None, None, 4 * H, 100_000), [])            # au-delà d'une heure par bougie : pas de bulles

    def test_same_as_by_hand_even_read_while_it_grows(self):
        r, g, hand, t = random.Random(3), gros.Gros(1000), {}, 0
        for i in range(4000):
            t += r.choice((0, 0, 7, 400))
            if t == getattr(self, "last", None):
                continue
            self.last = t
            p, q, sell = 100 + r.random(), r.uniform(1, 40), r.random() < 0.5
            for part in (0.3, 0.7):
                g.add(p, q * part, sell, t)
            if p * q >= 1000:
                e = hand.setdefault(t - t % MIN, [0.0, 0.0, 0])
                e[1 if sell else 0] += p * q
                e[2] += 1
            if i % 500 == 0:
                gros.rows(g, None, None, MIN, 1000)                               # la page lit pendant que les ordres arrivent : les sommes gardées restent justes
        g.flush()
        got = {b: x for b, *x in gros.rows(g, None, None, MIN, 1000, top=10 ** 6)}
        self.assertEqual(set(got), set(hand))
        for b, e in hand.items():
            self.assertAlmostEqual(got[b][0], e[0], delta=1)
            self.assertAlmostEqual(got[b][1], e[1], delta=1)
            self.assertEqual(got[b][2], e[2])

    def test_no_more_than_four_settings_in_memory(self):
        """La page change d'unité et de taille : seuls quatre réglages restent en mémoire, et chaque lecture reste juste, même d'un réglage oublié entre-temps."""
        r, g = random.Random(6), gros.Gros(100)
        for i in range(600):
            g.add(100.0, r.randint(1, 40), r.random() < 0.5, D + i * 20_000)
        g.flush()
        asks = [(per, least) for per in (MIN, 5 * MIN, 15 * MIN, H) for least in (100, 900)]
        want = {a: gros.rows(g, None, None, *a) for a in asks}
        for _ in range(60):
            a = r.choice(asks)
            self.assertEqual(gros.rows(g, None, None, *a), want[a])
            self.assertLessEqual(len(g._sum), 4)
        self.assertEqual(len(g._sum), 4)
        self.assertTrue(want[H, 100])
        self.assertEqual((gros.rows(g, None, None, H + 1, 100), gros.rows(g, None, None, 0, 100)), ([], []))      # au-delà d'une heure par bougie : rien

    def test_the_smallest_size_asked_counts(self):
        live = gros.Gros(100)
        for t, q in ((1000, 9.99), (2000, 10.0), (3000, 11.0)):
            live.add(100.0, q, False, t)
        live.flush()
        self.assertEqual([x[3] for x in gros.rows(None, live, None, MIN, 1000)], [2])      # 1 000 $ pile : compté ; 999 $ : non

    def test_archives_then_live_never_twice(self):
        main, live = gros.Gros(100), gros.Gros(100)
        for t in (1000, 2000, 3000):
            main.add(10, 20, False, t)
        for t in (2000, 3000, 4000, 5000):
            live.add(10, 20, False, t)
        main.flush(), live.flush()
        self.assertEqual(gros.rows(main, live, 3000, MIN, 100)[0][1:4], [1000, 0, 5])
        self.assertEqual(gros.rows(None, live, None, MIN, 100)[0][1:4], [800, 0, 4])      # rattrapage pas commencé : le direct seul

    def test_archive_and_live_together_like_by_hand(self):
        """Archives jusqu'à `head`, puis le direct (qui a aussi des ordres d'avant : ils ne comptent pas deux fois) : chaque chiffre de chaque bulle est refait à la main."""
        r = random.Random(12)
        for sizes in ((0, 500), (300, 500), (900, 7)):
            least, top = sizes
            main, live, all_, t = gros.Gros(100), gros.Gros(100), [], D - 40 * MIN
            for i in range(700):
                t += r.randint(1, 20_000)
                all_.append((t, 100 + r.randint(-9, 9), r.randint(2, 20), r.random() < 0.5))
            head, since = all_[450][0], all_[60][0] - all_[60][0] % MIN              # une bougie commence pile à `since`
            for t, p, q, sell in all_:
                if t <= head:
                    main.add(p, q, sell, t)
                if t >= all_[400][0]:
                    live.add(p, q, sell, t)
            main.flush()
            live.flush()
            hand = {}
            for t, p, q, sell in all_:
                if t >= since and p * q >= max(100, least):
                    hand.setdefault(t - t % MIN, []).append((p, p * q, sell))
            want = [[b, sum(u for _, u, s in x if not s), sum(u for _, u, s in x if s), len(x), sum(p * u for p, u, _ in x) / sum(u for _, u, _ in x), min(p for p, _, _ in x), max(p for p, _, _ in x),
                     max(u for _, u, _ in x)] for b, x in hand.items()]
            want = sorted(sorted(want, key=lambda x: (-(x[1] + x[2]), all_.index(next(a for a in all_ if a[0] - a[0] % MIN == x[0]))))[:top])
            for _ in range(2):                                                       # la deuxième lecture (sommes gardées) dit la même chose
                got = gros.rows(main, live, head, MIN, least, since, top)
                self.assertEqual(len(got), len(want))
                for g, w in zip(got, want):
                    self.assertEqual(g[:4] + g[5:], w[:4] + w[5:])
                    self.assertAlmostEqual(g[4], w[4])
        self.assertEqual(gros.rows(None, live, head, MIN, 0)[0][0], all_[400][0] - all_[400][0] % MIN)      # sans archive : tout le direct
        at = gros.Gros(100)
        for t in (5 * MIN - 1, 5 * MIN):
            at.add(10, 20, False, t)
        at.flush()
        self.assertEqual([[x[0] for x in gros.rows(None, at, None, MIN, 0, 5 * MIN)], [x[0] for x in gros.rows(at, None, None, MIN, 0, 5 * MIN)]], [[5 * MIN]] * 2)

    def test_only_the_biggest_are_sent_in_time_order(self):
        g = gros.Gros(1)
        for i in range(200):
            g.add(1, 10 + (i * 37) % 200, False, i * MIN)
        g.flush()
        got = gros.rows(g, None, None, MIN, 1)
        self.assertEqual(len(got), gros.SENT)
        self.assertEqual([r[0] for r in got], sorted(r[0] for r in got))
        self.assertGreaterEqual(min(r[1] for r in got), 150)

    def test_days_kept_and_saved(self):
        self.assertEqual([gros.floor_of(s) for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "PUMPUSDT", "XYZUSDT")], [5e5, 2e5, 1e5, 1e4, 1e4])
        g = gros.Gros(250)
        for t, q in ((1, 25), (2, 24.9), (3, 25)):                                 # taille pile au minimum : gardée, au milieu comme à la fin
            g.add(10, q, False, t)
        g.flush()
        self.assertEqual([t for t, _, _ in g.after(0)], [1, 3])
        g = gros.Gros(100, keep=2)
        for d in range(5):
            g.add(10, 20 + d, d % 2 == 0, d * D + 1234)
        g.flush()
        self.assertEqual(sorted(g.days), [3 * D, 4 * D])                          # le direct ne garde que deux jours
        x = json.loads(json.dumps(g.pack(4 * D)))
        h = gros.Gros(100)
        h.unpack(4 * D, x)
        self.assertEqual(h.after(0), [(4 * D + 1234, 10.0, -240.0)])
        self.assertIsNone(g.pack(9 * D))


def archive(day, rows):
    """Fichier du jour comme ceux de Binance."""
    out = io.BytesIO()
    lines = ["agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker"] + [f"{i},{p},{q},{i},{i},{t},{'true' if m else 'false'}" for i, (p, q, m, t) in enumerate(rows)]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("x.csv", "\n".join(lines) + "\n")
    return out.getvalue()


class DayFileTest(unittest.TestCase):
    """Les gros ordres d'un jour voyagent dans le fichier du jour : relus au démarrage, sans rien retélécharger."""
    DAY = NOW - NOW % D - D

    def sync(self, folder, fetch):
        return trades.TradeSync("BTCUSDT", folder, 1, get=lambda *a, **k: [], fetch=fetch, now_ms=lambda: NOW)

    def rows(self):
        r, out, t = random.Random(9), [], self.DAY
        while t < self.DAY + D - 20_000:
            t += r.randint(5_000, 20_000)
            out += [(f"{70_000 + r.randint(-500, 500) / 10:.1f}", f"{r.uniform(0.01, 0.5):.3f}", r.random() < 0.5, t)]
        out[100:100] = [("70000.0", "4.000", False, out[100][3]), ("70001.0", "4.500", False, out[100][3])]      # 595 000 $ en deux lignes
        return out

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            raw, asked = archive(self.DAY, self.rows()), []
            a = self.sync(d, lambda u: asked.append(u) or raw)
            for _ in range(20):
                if not a.history_step():
                    break
            want = a.big.after(0)
            self.assertEqual([(t, round(u)) for t, _, u in want], [(self.rows()[100][3], 595_004)])
            n = len(asked)
            b = self.sync(d, lambda u: asked.append(u) or raw)
            b.load()
            got = b.big.after(0)
            self.assertEqual([(t, u) for t, _, u in got], [(t, round(u)) for t, _, u in want])
            self.assertAlmostEqual(got[0][1], want[0][1], places=1)
            self.assertEqual(len(asked), n)
            # fichier gardé par la V71 : sans gros ordres ; il est relu tel quel, sans nouveau téléchargement
            b.big.pack = lambda day: None
            b._save_day(self.DAY, {})
            c = self.sync(d, lambda u: asked.append(u) or raw)
            c.load()
            self.assertEqual(c.big.after(0), [])
            self.assertTrue(c.fp.complete(self.DAY, self.DAY + D))
            c.history_step()
            self.assertEqual(len(asked), n)


class TapeTest(unittest.TestCase):
    def test_last_hour_only(self):
        """À côté du carnet : la dernière heure. Avant, tout ce qui s'était échangé depuis le démarrage du terminal, sans fin."""
        r, clock, T = random.Random(5), [0.0], []
        tp = of.Tape("SOLUSDT", now=lambda: clock[0])
        for i in range(9000):
            clock[0] = 1000 * 60 + i * 1.7
            p, q, sell = round(150 + r.gauss(0, 0.2), 2), r.uniform(0.1, 9), r.random() < 0.5
            T.append((clock[0], p, q, sell))
            tp.on_trade(p, q, sell, int(clock[0] * 1000), None, clock[0])
        foot, since = tp.hour()
        first = (int(clock[0] // 60) - 59) * 60
        for side, sell in ((0, False), (1, True)):
            hand = sum(q for t, _, q, s in T if t >= first and s == sell)
            self.assertAlmostEqual(sum(v[side] for v in foot.values()), hand, places=5)
        self.assertEqual(set(foot), {p for t, p, _, _ in T if t >= first})
        self.assertAlmostEqual(since / 1000, clock[0] - 3600, delta=1)
        clock[0] += 7200
        self.assertEqual(tp.hour()[0], {})                                        # plus rien depuis une heure : rien, pas de résidu

    def test_other_books_added_once(self):
        deep = {"step": 20.0, "rows": [("OKX", "bid", 100.0, 1000.0), ("OKX", "bid", 80.0, 800.0), ("Bybit", "ask", 130.0, 1300.0)]}
        b, a, names = of.more_levels(20.0, [(110.0, 5, 1), (95.0, 5, 1)], [(120.0, 2, 1)], 0.1, deep)
        self.assertEqual((b, a, names), ([(110.0, 0.5), (95.0, 0.5), (80.0, 10.0)], [(120.0, 0.2), (130.0, 10.0)], ["OKX", "Bybit"]))      # à 100, OKX est déjà en direct
        self.assertEqual(of.more_levels(5.0, [], [], 0.1, deep), ([], [], []))    # tranches plus fines que les photos : le direct seulement


class TradedTest(unittest.TestCase):
    """« Échangé, 24 h » et « 7 j » : chaque transaction de Binance, rangée au prix de la ligne."""

    @classmethod
    def setUpClass(cls):
        r, cls.rows, p = random.Random(8), [], 70_000.0
        for t in range(NOW - 8 * D, NOW, 47_000):
            p *= math.exp(r.gauss(0, 0.0006))
            cls.rows.append((round(p, 1), round(r.uniform(0.01, 3), 3), r.random() < 0.5, t))
        cls.fp = from_trades(cls.rows, 0.5, 0.1)
        cls.fp.cover(NOW - 8 * D, NOW + 1)
        m5 = {}
        for p, q, m, t in cls.rows:
            k = m5.get(t // 300_000)
            m5[t // 300_000] = (min(k[0], p), max(k[1], p)) if k else (p, p)
        cs = [Candle(a * 300_000, lo, hi, lo, hi, 1.0, 0.5) for a, (lo, hi) in sorted(m5.items())]
        cls.app = App.__new__(App)
        cls.m = SimpleNamespace(fp=cls.fp, store=SimpleNamespace(fine_m5=lambda: cs))
        cls.app.service = SimpleNamespace(markets={"BTCUSDT": cls.m}, source=SimpleNamespace(now_ms=lambda: NOW))
        cls.app._traded = {}

    def test_sums(self):
        for hours, step in ((1, 20.0), (24, 50.0), (168, 500.0)):
            got, t0 = self.app.traded("BTCUSDT", hours, step)
            self.assertEqual(t0, NOW - hours * H)
            hand = {}
            for p, q, m, t in self.rows:
                if t >= t0:
                    e = hand.setdefault((math.floor(p / step + 1e-9) + 0.5) * step, [0.0, 0.0])
                    e[1 if m else 0] += q
            self.assertEqual(set(got), set(hand), hours)
            for k, e in hand.items():
                self.assertAlmostEqual(got[k][0], e[0], places=2)
                self.assertAlmostEqual(got[k][1], e[1], places=2)

    def test_nothing_rather_than_a_part(self):
        self.app._traded.clear()
        half = from_trades(self.rows, 0.5, 0.1)
        half.cover(NOW - 5 * D, NOW + 1)                                          # rattrapage en cours : cinq jours lus sur sept
        try:
            self.m.fp = half
            self.assertIsNone(self.app.traded("BTCUSDT", 168, 500.0))
            self.assertIsNotNone(self.app.traded("BTCUSDT", 24, 50.0))
            self.m.fp = None
            self.assertIsNone(self.app.traded("BTCUSDT", 1, 20.0))
        finally:
            self.m.fp = self.fp


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App(Config(source="simulated", symbols=("BTCUSDT", "SOLUSDT"), data_dir=tempfile.mkdtemp(), port=0), env_path=None)
        cls.app.service.refresh_all()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, q):
        with urllib.request.urlopen(self.url + "/api/flow?" + q, timeout=30) as r:
            return json.load(r)

    def test_flow(self):
        step = 20
        d = self.get(f"symbol=BTCUSDT&step={step}&rows=40&hours=24&per=300000&min=1000000&walls=1")
        self.assertTrue(d["ready"])
        self.assertTrue(all(len(r) == 7 for r in d["rows"]))
        self.assertEqual(d["hours"], 1)                                           # pas de transactions exactes en simulé : la dernière heure du direct, et c'est dit
        self.assertEqual(d["bigMin"], 1_000_000)
        self.assertIsInstance(d["big"], list)
        self.assertEqual((d["walls"]["symbol"], "walls" in d["walls"]), ("BTCUSDT", True))
        e = self.get("symbol=SOLUSDT&step=0.1&rows=40&per=300000&min=1")
        self.assertNotIn("walls", e)
        self.assertEqual(e["bigMin"], 100_000)                                    # jamais sous la taille gardée
        self.assertIn("SOLUSDT", self.app.murs)                                   # toutes les paires ont des murs, pas seulement le BTC


class QuantTest(unittest.TestCase):
    def test_quant_page_shows_the_walls_of_the_chart(self):
        app = App.__new__(App)
        app.quant, app.murs = SimpleNamespace(snapshot=lambda sym, whale_min=None: {"ok": True, "book": {}}), {"BTCUSDT": SimpleNamespace(read=lambda: {"ready": True, "walls": [1]})}
        app._lever_safe = lambda sym, out: None
        self.assertEqual(app.quant_page("BTCUSDT")["walls"], {"ready": True, "walls": [1]})
        self.assertIsNone(app.quant_page("SOLUSDT")["walls"])


class HeatTest(unittest.TestCase):
    def test_archive_columns_are_marked_and_do_not_set_the_scale(self):
        """Une archive est une moyenne par tranche de 1 % du prix : son montant n'est pas celui d'un prix. Elle était peinte comme un mur géant."""
        b = book(steady([(69_000, 9e6)], minutes=60, every=60_000))
        b.long = hb.HeatLong("BTCUSDT", 10)
        for i in range(4, 40):                                                    # avant : seulement des archives, 40 M$ par tranche
            b.long.add("archive", NOW - 60 * MIN - i * hb.LT_MS, hb.lt_band(67_500), [4e7] * 70)
        q = b.query(NOW - 4 * H, NOW, 68_000, 72_000, cols=48, rows=100)
        self.assertEqual((len(q["soft"]), set(q["soft"]), q["soft"][-1], q["soft"][0]), (48, {"0", "1"}, "0", "1"))
        self.assertLess(q["ref"], 1e7)                                            # l'échelle des couleurs vient des vraies photos
        only = hb.HeatBook("BTCUSDT")
        only.long = b.long
        self.assertGreater(only.query(NOW - 6 * H, NOW - 2 * H, 68_000, 72_000, cols=48, rows=100)["ref"], 1e6)      # sans photo à soi : celle des archives


# Un faux graphique pour carnet.js : prix 70 000, un pixel = 20 $, le papier note tout ce qu'on y écrit et les rectangles qu'on y peint
FAKE = PAGE + WORDS + r"""
ctx.document = {createElement: () => ({getContext: () => ({}), style: {}}), addEventListener() {}};
load('panels.js', 'carnet.js'); const C = get('Carnet');
const paper = () => { const T = [], R = [], o = {T, R, font: '', fillStyle: '', fillText: (t, x, y) => T.push([t, x, y]), fillRect: (x, y, w, h) => R.push([x, y, w, h, o.fillStyle]), strokeRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, fill() {}, closePath() {}, arc() {},
  save() {}, restore() {}, createLinearGradient: () => ({addColorStop() {}}), measureText: t => ({width: 6 * t.length})}; return o; };
const NOWS = NOW, S = {symbol: 'BTCUSDT', tf: '1h', mainOpts: {walls: true, dom: false, big: true, absorb: true}, walls: null, flow: null, data: {symbol: 'BTCUSDT'}};
ctx.LT = LTF({st: S, TF_SEC: {'5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400}, serverNow: () => NOWS, livePrice: () => 70000, barStart: (s, tf) => s - s % 3600, rgba: (c, a) => `rgba(${c.join(',')},${a})`, fmtP: p => String(Math.round(p)).replace(/(\d)(?=(\d{3})+$)/g, '$1 ')});
const y = p => 300 - (p - 70000) / 20, L = {plotW: 1200, barW: 10, d: S.data};
const panel = (o = {}) => { const p = {ctx: paper(), hctx: paper(), side: [], rightLimit: o.right || 1200, candleBottom: () => 560, timeX: s => 1200 - (NOWS / 1000 - s) / 360, syncBigSel() {}, th: () => ({font: 'x', label: '#ccc', border: '#333', price: '#fff', priceText: '#000'}), tags: [],
  series: {priceToCoordinate: v => (o.y || y)(v), coordinateToPrice: v => 70000 - (v - 300) * 20}, placeTag: (t, x, yy) => { p.tags.push([t, x, yy]); return true; }, under: null}; return p; };
const W = (side, price, usd, o = {}) => ({side, price, lo: price, hi: price + 20, usd, share: 0.1, mult: 20, from: NOWS - 6 * 36e5, sure: true, hour: usd, ex: {binance: usd}, ...o});
const set = L2 => { S.walls = {symbol: 'BTCUSDT', now: NOWS, ready: true, price: 70000, range: 0.04, walls: L2, depth: {bid: 56e6, ask: 44e6}, seen: {binance: {name: 'Binance', t: NOWS}}}; };
"""


class DrawTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
// murs : une étiquette par mur ; deux murs d'un même côté trop serrés n'en font qu'une ; hors de l'écran, le plus proche seulement
set([W('ask', 71000, 7.5e6, {from: NOWS - 20 * 36e5}), W('ask', 71200, 3e6), W('bid', 69000, 9e6), W('bid', 63000, 5e6), W('bid', 60000, 8e6)]);
let p = panel(); C.walls(p, L, 600); out.pills = p.side.map(q => q.text); out.hits = p.wallHits.length; out.tip = words(p.wallHits[0].html); out.bad = p.wallHits.map(q => bad(q.html)).join('');
out.start = p.wallHits.map(q => Math.round(q.x0)); out.off = (S.mainOpts.walls = false, p = panel(), C.walls(p, L, 600), p.side.length); S.mainOpts.walls = true;
S.walls.ready = false; p = panel(); C.walls(p, L, 600); out.notReady = p.side.length;
set([W('bid', 69000, 9e6, {sure: false, from: NOWS - 40 * 6e4, hour: null})]); p = panel(); C.walls(p, L, 600); out.unsure = words(p.wallHits[0].html);
// carnet à droite : la ligne et l'étiquette disent le même montant
const rows = []; for (let k = 0; k < 24; k++) { const lo = 75500 - k * 500, up = lo >= 70000; rows.push([lo, up ? 0 : 40, up ? 40 : 0, 0, 0, 3, 2]); }
const flow = o => ({symbol: 'BTCUSDT', ready: true, step: 500, hours: 24, book: {synced: true, names: ['Binance', 'OKX']}, rows, ...o});
S.mainOpts.dom = true; S.flow = flow(); set([W('ask', 71000, 4e6), W('ask', 71400, 3.5e6), W('bid', 68600, 9e6), W('bid', 68400, 5e6)]);
rows.find(r => r[0] === 71000)[2] = 7.5e6 / 71250; rows.find(r => r[0] === 68500)[1] = 12e6 / 68750; rows.find(r => r[0] === 68000)[1] = 5.2e6 / 68250;
p = panel(); C.walls(p, L, 600); out.pills2 = p.side.map(q => q.text).sort(); C.ladder(p, L, 600, 1200); const T = p.ctx.T.map(t => t[0]); out.ladder = T.filter(t => /MUR/.test(t)); out.head = T.slice(0, 5); out.prices = T.includes('71 000');
const at = lo => words(p.ladderAt(1190, y(lo + 250)).html); out.row = at(71000); out.row1 = at(68500); out.top = words(p.ladderAt(1100, 20).html); out.outside = p.ladderAt(300, 200); out.badRow = rows.map(r => p.ladderAt(1190, y(r[0] + 250))).map(q => (q ? bad(q.html) : '')).join('');
rows.find(r => r[0] === 67500)[1] = 6e6 / 67750; p = panel(); C.ladder(p, L, 600, 1200); out.spreadOut = words(p.ladderAt(1190, y(67750)).html);
S.flow = flow({hours: 168}); p = panel(); C.ladder(p, L, 600, 1200); out.week = p.ctx.T[0][0]; S.flow = flow({hours: 1, since: NOWS - 20 * 6e4}); p = panel(); C.ladder(p, L, 600, 1200); out.hour = [p.ctx.T[0][0], words(p.ladderAt(1190, y(71250)).html).match(/Échangé ici ([^:]+) :/)[1]];
p = panel({right: 700}); C.ladder(p, {...L, plotW: 700}, 600, 700); out.small = p.ctx.T.slice(0, 2).map(t => t[0]); out.widths = [C.domW(700), C.domW(859), C.domW(860), C.domW(1600)];
S.flow = flow({ready: false, rows: []}); p = panel(); C.ladder(p, L, 600, 1200); out.first = p.ctx.T.map(t => t[0]); S.flow = flow({symbol: 'SOLUSDT'}); p = panel(); C.ladder(p, L, 600, 1200); out.other = [p.ctx.T.length, p.ladderAt];
out.hours = ['5m', '15m', '1h', '4h', '1d'].map(C.hoursOf); out.per = ['5m', '1h', '4h', '1d'].map(C.bigPer);
// absorptions et gros ordres : un seul repère par endroit, et les bulles laissent la place aux absorptions
S.mainOpts.dom = false; const h0 = NOWS - 20 * 36e5, ev = (dt, side, at, usd, o = {}) => ({t: h0 + dt * 36e5, end: h0 + (dt + 1) * 36e5, side, at, price: at, usd, strong: true, broken: null, exact: true, part: 0.3, z: side === 'bull' ? -4 : 4, ...o});
S.data.absorb = {unit: '1h', study: null, events: [ev(0, 'bull', 69000, 9e6), ev(1, 'bull', 69100, 12e6, {broken: NOWS - 36e5}), ev(10, 'bear', 71000, 5e6), ev(12, 'bull', 69000, 3e6, {strong: false})]};
p = panel(); let M = C.absorptions(p, L, 600); out.marks = M.map(m => [m.bull, m.usd, m.also.length, !!m.broken]); S.mainOpts.absorbMode = 'toutes'; out.all = C.absorptions(panel(), L, 600).length; S.mainOpts.absorbMode = 'fortes';
S.flow = {symbol: 'BTCUSDT', bigPer: 36e5, bigMin: 1e6, big: [[h0, 2e6, 6e6, 5, 69010, 68900, 69100, 3e6], [h0 + 6 * 36e5, 9e6, 1e6, 4, 70500, 70400, 70600, 5e6], [h0 + 14 * 36e5, 0, 3e6, 1, 70200, 70200, 70200, 3e6]]};
C.bubbles(p, L, 600, M); out.bubbles = p.bigHits.length; out.bigTip = words(p.bigHits[0].html); C.drawAbsorptions(p, L, M); out.abs = words(p.absHits.find(q => /absorbées/.test(q.html)).html); out.tags = p.tags.map(t => t[0]); out.badMark = p.absHits.concat(p.bigHits).map(q => bad(q.html)).join('');
S.tf = '4h'; p = panel(); C.bubbles(p, L, 600, []); out.big4h = p.bigHits.length; S.tf = '1h';
// deux cents absorptions au hasard : jamais deux marques du même côté l'une sur l'autre
let s = 11; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647, many = Array.from({length: 200}, () => ({bull: rnd() < 0.5, x: rnd() * 1200, y: rnd() * 560, usd: rnd() * 1e7, strong: rnd() < 0.5, broken: rnd() < 0.5}));
const G = C.gather(many, 999); out.n = G.reduce((a, g) => a + 1 + g.also.length, 0); out.touch = G.filter((a, i) => G.some((b, j) => j < i && a.bull === b.bull && Math.abs(a.x - b.x) < 24 && Math.abs(a.y - b.y) < 28)).length; out.first2 = G.slice(0, 2).map(g => [g.strong, g.broken]);
// trois cents gros ordres au hasard : jamais deux bulles l'une sur l'autre, et pas un dollar de perdu
const dots = Array.from({length: 300}, (_, i) => { const buy = Math.round(rnd() * 5e6), sell = Math.round(rnd() * 5e6), pr = 69000 + rnd() * 2000; return {t: i * 1000, t1: i * 1000 + 500, buy, sell, n: 1 + Math.floor(rnd() * 4), lo: pr, hi: pr + 10, top: Math.max(buy, sell), x: rnd() * 1200, y: rnd() * 560}; });
const tot = (a, k) => a.reduce((q, g) => q + g[k], 0), B = C.spread(dots, 1e6), was = JSON.stringify(dots);
out.dots = {less: B.length < 300 && B.length > 30, touch: B.filter((a, i) => B.some((b, j) => j < i && Math.hypot(a.x - b.x, a.y - b.y) < a.r + b.r + 1)).length, sums: ['buy', 'sell', 'n'].every(k => tot(B, k) === tot(dots, k)), size: B.every(g => g.r === C.bubbleR(g.buy + g.sell, 1e6)),
  span: B.every(g => g.t1 > g.t && g.hi > g.lo && g.top <= g.buy + g.sell) && Math.min(...B.map(g => g.t)) === 0 && Math.max(...B.map(g => g.t1)) === 299500, place: B.every(g => dots.some(d => d.x === g.x && d.y === g.y)), same: C.spread(dots, 1e6).length === B.length && JSON.stringify(dots) === was};
S.data.absorb = {unit: '1h', study: null, events: []}; S.flow = {symbol: 'BTCUSDT', bigPer: 36e5, bigMin: 1e6, big: [[h0, 3e6, 1e6, 2, 70000, 69990, 70010, 2e6], [h0 + 36e5, 1e6, 5e6, 3, 70050, 70040, 70060, 4e6]].concat(Array.from({length: 40}, (_, k) => [NOWS - (100 - k) * 36e5, 0, 1e6 + k * 1e4, 1, 65000 + (k % 8) * 1200, 65000 + (k % 8) * 1200, 65000 + (k % 8) * 1200, 1e6 + k * 1e4]))};
p = panel(); C.bubbles(p, L, 600, []); out.shown = p.bigHits.length; out.one = p.bigHits.filter(q => /surtout des ventes 4,0 M\$ achetés · 6,0 M\$ vendus entre 69 990 et 70 060/.test(words(q.html))).length;
set([W('bid', 69000, 9e6), W('ask', 71000, 7e6), W('ask', 71900, 5e6)]); out.status = [C.status('walls'), C.status('absorb')]; set([]); out.none = C.status('walls'); S.walls = null; out.reading = C.status('walls');
ctx.LT.fmtUsdShort = String; const big = t => (S.flow = {symbol: 'BTCUSDT', bigSince: t}, C.status('big').replace(/[\u00a0\u202f]/g, ' ')); out.big = [big(NOWS - 3 * 864e5), big(NOWS - 14 * 864e5), big(null), (S.tf = '4h', big(NOWS))]; S.tf = '1h'; out.lasts = [4e4, 42 * 6e4, 6 * 36e5, 80 * 36e5].map(C.lasts);
""")

    def test_wall_labels(self):
        r = self.r
        self.assertEqual(r["pills"], ["Mur d'achat 9,0 M$", "2 murs de vente 11 M$", "Mur d'achat 5,0 M$"])      # 63 000 : le plus proche des deux qui sont hors de l'écran
        self.assertEqual((r["hits"], r["off"], r["notReady"], r["start"]), (3, 0, 0, [1130, 1000, 1130]))      # le trait commence quand le mur est arrivé, et fait au moins 70 pixels
        self.assertIn("Mur d'achat : 9,0 M$ à 69 000, soit −1,43 % du prix 10 % de tous les ordres d'achat à moins de 4 % (56 M$) Là depuis 6 h, stable depuis une heure Binance 9,0 M$", r["tip"])
        self.assertIn("Il peut être retiré d'un coup", r["tip"])
        self.assertIn("Là depuis plus de 40 min Binance", r["unsure"])
        self.assertEqual(r["bad"], "")

    def test_the_ladder_says_the_same_as_the_label(self):
        r = self.r
        self.assertEqual(r["pills2"], ["2 murs de vente 7,5 M$", "Mur d'achat 5,0 M$", "Mur d'achat 9,0 M$"])
        self.assertEqual(sorted(r["ladder"]), ["2 MURS", "MUR", "MUR 9,0 M$"])    # 68 500 : 12 M$ sur la ligne, dont un mur de 9 M$ dit à part
        self.assertIn("7,5 M$ en attente pour vendre", r["row"])
        self.assertIn("2 murs de vente 7,5 M$ 4,0 M$ à 71 000, depuis 6 h 3,5 M$ à 71 400, depuis 6 h", r["row"])
        self.assertIn("D'ici là, le prix doit traverser 18 M$ d'achats", r["row1"])
        self.assertEqual((r["badRow"], r["outside"], r["prices"]), ("", None, True))

    def test_ladder_words(self):
        r = self.r
        self.assertEqual(r["head"], ["Échangé, 24 h", "Prix", "En attente, en $", "En attente : 56 % d'achats", "44 % de ventes"])
        self.assertIn("Argent posé à moins de 4 % du prix 56 M$ pour acheter · 44 M$ pour vendre Lu sur Binance.", r["top"])
        self.assertIn("Réparti sur beaucoup de prix : ce n'est pas un mur.", r["spreadOut"])
        self.assertEqual((r["week"], r["hour"]), ("Échangé, 7 j", ["Échangé, 1 h", "depuis 20 min"]))
        self.assertEqual((r["small"], r["widths"]), (["Prix", "En attente, en $"], [206, 206, 300, 300]))      # petit graphique : sans les échanges
        self.assertIn("premières lectures du carnet…", r["first"])
        self.assertEqual(r["other"], [0, None])
        self.assertEqual((r["hours"], r["per"]), ([1, 1, 24, 24, 168], [300_000, 3_600_000, 0, 0]))

    def test_one_mark_per_place(self):
        r = self.r
        self.assertEqual(r["marks"], [[True, 9e6, 1, False], [False, 5e6, 0, False]])      # celle qui tient encore passe devant la plus grosse, cassée
        self.assertEqual(r["all"], 3)
        self.assertEqual((r["n"], r["touch"], r["first2"]), (200, 0, [[True, False], [True, False]]))
        self.assertEqual(r["bubbles"], 2)                                         # la troisième est sous l'absorption : dite dans sa bulle d'aide
        self.assertIn("Ventes absorbées : 9,0 M$ Vendus au marché tout en bas d'une bougie de 1 heure (30 % de ses ventes, 4,0 fois l'habitude), et le prix est remonté : des ordres posés ont tout encaissé vers 69 000. Ce prix tient encore, depuis 19 h. Dont 5 gros ordres : 6,0 M$. 1 autre au même endroit : 12 M$", r["abs"])
        self.assertIn("4 gros ordres : surtout des achats 9,0 M$ achetés · 1,0 M$ vendus entre 70 400 et 70 600, le plus gros de 5,0 M$", r["bigTip"])
        self.assertEqual((r["badMark"], r["big4h"]), ("", 0))
        self.assertEqual(sorted(r["tags"]), ["3,0 M$", "5,0 M$", "9,0 M$", "9,0 M$"])

    def test_never_a_bubble_on_another(self):
        """Avant, des grosses bulles recouvraient des petites, vertes et rouges mélangées : illisible. Une bulle qui en toucherait une autre lui est ajoutée."""
        r = self.r
        self.assertEqual(r["dots"], {"less": True, "touch": 0, "sums": True, "size": True, "span": True, "place": True, "same": True})
        self.assertEqual((r["shown"], r["one"]), (16, 1))                         # 42 gros ordres : les 16 plus gros au plus, et les deux voisins n'en font qu'un

    def test_legend(self):
        r = self.r
        self.assertEqual(r["status"], ["1 d'achat · 2 de vente", "▲ ventes encaissées · ▼ achats encaissés"])
        self.assertEqual(r["big"], ["2,0 M$ et plus, depuis le 20 déc.", "2,0 M$ et plus", "2,0 M$ et plus", "sur 1 h et moins"])      # juste après l'installation : ce qui n'a pas été compté est dit
        self.assertEqual((r["none"], r["reading"], r["lasts"]), ("aucun en ce moment", "lecture…", ["1 min", "42 min", "6 h", "3 j"]))

    def test_wiring(self):
        html, desk, panels = read("index.html"), read("desk.js"), read("panels.js")
        self.assertIn('<script src="panels.js"></script>\n<script src="carnet.js"></script>\n<script src="vwaps.js"></script>', html)
        for s in ("walls: ['", "dom: ['", "big: ['", "absorb: ['"):
            self.assertIn(s, desk)
        for s in ("Carnet.walls(", "Carnet.absorptions(", "Carnet.bubbles(", "Carnet.drawAbsorptions(", "Carnet.ladder("):
            self.assertIn(s, panels)


class WallDetailsTest(unittest.TestCase):
    """Chaque mot et chaque trait d'un mur, un par un."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
const go = (list, o = {}, w = {}) => { set(list); Object.assign(S.walls, w); const p = panel(o), G = []; p.hctx.createLinearGradient = (...a) => { const g = {a, s: [], addColorStop: (k, c) => g.s.push([k, c])}; G.push(g); return g; }; p.G = G; if ('right' in o) p.rightLimit = o.right; C.walls(p, L, 600); return p; };
const pills = p => p.side.map(q => q.text), tip = (o, w) => words(go([W('bid', 69000, 9e6, o)], {}, w).wallHits[0].html);
out.sizes = pills(go([1.234e9, 9.96e6, 9.94e6, 1.5e6, 950e3, 940].map((v, i) => W('ask', 71000 + 600 * i, v)))).map(t => t.replace('Mur de vente ', ''));
out.hour = [6e6, 15e6, 8.9e6, 0, null].map(hour => (tip({hour}).match(/depuis 6 h(.*?) Binance/) || [])[1]);
out.wide = tip({lo: 68950, hi: 69100}).match(/à 69 000(.*?), soit/)[1]; out.thin = tip({}).match(/à 69 000(.*?), soit/)[1];
out.away = [[71500, 'ask'], [70000, 'ask'], [68950, 'bid']].map(([p, s]) => words(go([W(s, p, 9e6)]).wallHits[0].html).match(/soit (.*?) du prix/)[1]);
out.ex = tip({ex: {binance: 4e6, okx: 5e6, zzz: 1e6}}, {seen: {binance: {t: NOWS - 9e4}, okx: {t: NOWS - 12e4}}}).match(/heure (Binance.*?) Un mur/)[1];
out.share = [0.004, 0, null, 0.126].map(share => tip({share}).match(/du prix (.*?) de tous/)[1]); out.total = tip({}, {depth: null}).match(/de 4 %(.*?) Là/)[1];
// le dessin : du moment où il est arrivé jusqu'au bord droit, aussi épais qu'il pèse, et fondu à gauche quand son arrivée n'a pas été vue
const rects = p => p.hctx.R.map(r => r.map(v => (typeof v === 'number' ? +v.toFixed(2) : typeof v === 'string' ? v : v.a.concat(v.s))));
out.sure = rects(go([W('bid', 69000, 9e6, {share: 0.15, from: NOWS - 20 * 36e5})])); out.hit = (h => [h.x0, h.x1, h.y0, h.y1])(go([W('bid', 69000, 9e6, {from: NOWS - 20 * 36e5})]).wallHits[0]);
out.tall = rects(go([W('ask', 71000, 9e6, {lo: 70800, hi: 71200, share: 0.075, from: NOWS - 20 * 36e5})])).slice(0, 2); out.heavy = rects(go([W('ask', 71000, 9e6, {share: 0.4})]))[1][3];
out.fade = [20, 1].map(h => rects(go([W('ask', 71000, 9e6, {sure: false, from: NOWS - h * 36e5})])).map(r => r[4])); out.unsureTick = go([W('ask', 71000, 9e6, {sure: false})]).hctx.R.length;
out.edge = [900, 0].map(right => (h => [h.x0, h.x1])(go([W('ask', 71000, 9e6, {from: NOWS - 20 * 36e5})], {right}).wallHits[0])); out.before = go([W('ask', 71000, 9e6, {from: NOWS - 900 * 36e5})]).wallHits[0].x0;
const cut = go([W('bid', 69000, 9e6, {lo: 68000, hi: 69400})], {y: v => (v === 69400 || v === 68000 ? null : y(v))}); out.cutOff = (h => [h.y0, h.y1])(cut.wallHits[0]);
// hors de l'écran : le plus proche de chaque côté, même s'il est moins gros ; prix sans place sur l'échelle : rien
out.off = pills(go([W('ask', 79000, 9e6), W('ask', 77000, 4e6), W('bid', 62000, 3e6), W('bid', 64000, 6e6)])); out.offHits = go([W('ask', 77000, 4e6)]).wallHits.length; out.lost = go([W('ask', 71000, 4e6)], {y: () => null}).side.length;
out.near = [400, 420].map(d => pills(go([W('ask', 71000, 4e6), W('ask', 71000 + d, 3e6)]))); out.sides = pills(go([W('ask', 70100, 4e6), W('bid', 69900, 3e6)]));
out.other = (set([W('ask', 71000, 4e6)]), S.walls.symbol = 'SOLUSDT', (p => (C.walls(p, L, 600), p.side.length))(panel()));
// légende
const st = (k, o) => { Object.assign(S, o); return C.status(k); }; const bk = n => ({flow: {symbol: 'BTCUSDT', book: {names: n}}});
out.dom = [st('dom', bk(['Binance', 'OKX'])), st('dom', bk([])), st('dom', {flow: {symbol: 'SOLUSDT', book: {names: ['Binance']}}}), st('dom', {flow: null})]; out.why = [st('walls', {walls: {symbol: 'BTCUSDT', ready: false, why: 'une <minute>'}}), st('walls', {walls: {symbol: 'BTCUSDT', ready: false}}), st('walls', {walls: {symbol: 'SOLUSDT', ready: true}}), C.status('autre')];
ctx.LT.fmtUsdShort = String; const since = d => C.status('big').includes('depuis') + '|' + (S.flow = {symbol: 'BTCUSDT', bigSince: NOWS - d * 864e5}, C.status('big').includes('depuis')); out.since = [12.9, 13].map(d => since(d).split('|')[1]); S.flow.symbol = 'SOLUSDT'; S.flow.bigSince = NOWS; out.sinceOther = C.status('big').includes('depuis');
""")

    def test_words(self):
        r = self.r
        self.assertEqual(r["sizes"], ["1,23 Md$", "10 M$", "9,9 M$", "1,5 M$", "950 k$", "940 $"])
        self.assertEqual(r["hour"], [", grossi de 50 % en une heure", ", réduit de 40 % en une heure", ", stable depuis une heure", "", ""])
        self.assertEqual((r["wide"], r["thin"]), (" (de 68 950 à 69 100)", ""))
        self.assertEqual(r["away"], ["+2,14 %", "+0,00 %", "−1,50 %"])
        self.assertEqual(r["ex"], "Binance 4,0 M$ · OKX 5,0 M$ (lu il y a 2 min) · zzz 1,0 M$")
        self.assertEqual((r["share"], r["total"]), (["moins de 1 %", "0 %", "—", "13 %"], ""))

    def test_drawing(self):
        r, green = self.r, "rgba(0,214,125,%s)"
        self.assertEqual(r["sure"], [[1000, 347.5, 200, 5, green % "0.13"], [1000, 348.25, 200, 3.5, green % "0.85"], [1000, 345, 2, 10, green % "0.95"]])
        self.assertEqual(r["hit"], [1000, 1200, 343.5, 356.5])
        self.assertEqual([x[:4] for x in r["tall"]], [[1000, 240, 200, 20], [1000, 248.75, 200, 2.5]])             # la bande couvre tous les prix du mur
        self.assertEqual((r["heavy"], r["cutOff"]), (3.5, [343.5, 356.5]))
        self.assertEqual(r["fade"][0][0], [1000, 0, 1060, 0, [0, "rgba(255,72,110,0)"], [1, "rgba(255,72,110,0.13)"]])
        self.assertEqual(r["fade"][1][1][:4], [1130, 0, 1158, 0])
        self.assertEqual((r["unsureTick"], r["edge"], r["before"]), (2, [[830, 900], [1000, 1200]], 0))         # pas de petit trait d'arrivée quand elle n'a pas été vue

    def test_one_label_per_place(self):
        r = self.r
        self.assertEqual(sorted(r["off"]), ["Mur d'achat 6,0 M$", "Mur de vente 4,0 M$"])
        self.assertEqual((r["offHits"], r["lost"], r["other"]), (0, 0, 0))
        self.assertEqual(r["near"], [["2 murs de vente 7,0 M$"], ["Mur de vente 4,0 M$", "Mur de vente 3,0 M$"]])
        self.assertEqual(r["sides"], ["Mur de vente 4,0 M$", "Mur d'achat 3,0 M$"])                              # un achat et une vente ne sont jamais additionnés

    def test_legend_words(self):
        r = self.r
        self.assertEqual(r["dom"], ["Binance, OKX", "lecture…", "lecture…", "lecture…"])
        self.assertEqual(r["why"], ["une &lt;minute&gt;", "lecture…", "lecture…", ""])
        self.assertEqual((r["since"], r["sinceOther"]), (["true", "false"], False))


class MarkDetailsTest(unittest.TestCase):
    """Bulles et absorptions : la place, la forme, la couleur et les mots de chacune."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
const one = (h, buy, sell, o = {}) => [NOWS - h * H1, buy, sell, o.n || 1, o.at || 70000, o.lo || o.at || 70000, o.hi || o.at || 70000, o.top || Math.max(buy, sell)];
const big = (list, o = {}, f = {}) => { S.flow = {symbol: 'BTCUSDT', bigPer: H1, bigMin: 1e6, big: list, ...f}; const p = panel(o), T = []; p.sent = []; p.under = {set: a => p.sent.push(a)}; p.placeTag = (...a) => { T.push(a.slice(0, 5)); return true; }; p.T = T; C.bubbles(p, L, 600, o.marks || []); return p; };
const A = [one(10, 6e6, 1e6, {at: 70500, n: 3}), one(30, 0, 4e6, {at: 69500}), one(50, 3e6, 0, {at: 70200}), one(70, 2e6, 1e6, {at: 69800, n: 2})];
let p = big(A); out.under = p.sent.map(a => a.map(q => [q.time - NOWS / 1000, Math.round(q.price), q.c[0], q.c2[0], +q.mix.toFixed(3), q.fa, q.lw, +q.r.toFixed(2)]));
out.tags = p.T.map(a => [a[0], +a[1].toFixed(1), a[2], a[3], a[4][0]]); out.r = p.bigHits.map(q => +q.r.toFixed(2));
const n = (o, f, list = A) => { const q = big(list, o, f); return [q.bigHits.length, q.sent.length, q.sent[0].length]; };
out.none = [n({}, {symbol: 'SOLUSDT'}), n({}, {big: null}), n({}, {}, []), n({}, {bigPer: 3e5})]; S.mainOpts.big = false; out.none.push(n()); S.mainOpts.big = true;
S.flow = null; p = panel(); p.under = {set: a => { p.sent = a; }}; C.bubbles(p, L, 600, []); out.none.push([p.bigHits.length, 1, p.sent.length]);
const at = v => 70000 - (v - 300) * 20, xy = (x, yy) => [NOWS - (1200 - x) * 36e4, 2e6, 0, 1, at(yy), 0, 0, 2e6];                      // x tous les 10 pixels : une bougie
ctx.LT.barStart = s => s; out.inside = [[-12, 300], [-13, 300], [1198, 300], [1199, 300], [600, 6], [600, 5], [600, 572], [600, 573]].map(([x, yy]) => big([xy(x, yy)]).bigHits.length); ctx.LT.barStart = s => s - s % 3600;
out.limit = [big([one(20, 2e6, 0)], {right: 900}).bigHits.length, big([one(31, 2e6, 0)], {right: 900}).bigHits.length];
const marks = () => [{x: 900, y: 300, bull: true}], onMark = (dx, dy) => { const M = marks(); big([[NOWS - 30 * H1, 1e6, 2e6, 2, at(300 + dy), 0, 0, 2e6]], {marks: (M[0].x += dx, M)}); return M[0].big ? [M[0].big.buy, M[0].big.sell, M[0].big.n] : null; };
out.onMark = [onMark(0, 0), onMark(13, 15), onMark(14, 0), onMark(0, 16)]; const M2 = marks(); big([[NOWS - 30 * H1, 1e6, 2e6, 2, 70000, 0, 0, 2e6], [NOWS - 30 * H1, 3e6, 4e6, 5, 70000, 0, 0, 2e6]], {marks: M2}); out.sum = M2[0].big;
out.labels = ['all', 'none', 'top', 'zzz', undefined].map(v => (S.mainOpts.bigLabels = v, big(A).T.length)); const tip = (...a) => words(big([one(...a)]).bigHits[0].html);
out.tips = [tip(10, 3e6, 0), tip(10, 0, 3e6, {n: 2, lo: 69990, hi: 70010, top: 2e6}), tip(10, 3e6, 1e6), tip(10, 98e6, 2e6, {n: 9})];
// absorptions : la forme (un socle au prix exact, la flèche du côté qui a encaissé), pleine si le prix tient, creuse s'il a cassé
const rec = () => { const o = paper(), P = []; o.P = P; o.moveTo = (x, yy) => P.push(['M', x, +yy.toFixed(1)]); o.lineTo = (x, yy) => P.push(['L', x, +yy.toFixed(1)]); o.stroke = () => P.push(['trait', o.strokeStyle, o.lineWidth]); o.fill = () => P.push(['plein', o.fillStyle]); return o; };
const ev = (h, side, price, usdv, o = {}) => ({t: NOWS - h * H1, end: NOWS - (h - 1) * H1, side, at: price, price, usd: usdv, strong: true, broken: null, exact: true, part: 0.3, z: side === 'bull' ? -4 : 4, ...o});
const abs = (events, o = {}) => { S.data.absorb = {unit: '1h', study: null, events, ...o}; const q = panel(), T = []; q.ctx = rec(); q.placeTag = (...a) => { T.push(a.slice(0, 5)); return true; }; q.T = T; q.M = C.absorptions(q, L, 600); C.drawAbsorptions(q, L, q.M); return q; };
p = abs([ev(70, 'bull', 70004, 5e6)]); out.bull = p.ctx.P; out.hit = p.absHits.map(q => [q.x, +q.y.toFixed(1), q.r, q.ry]); out.tag = p.T.map(a => [a[0], a[1], +a[2].toFixed(1), a[3], a[4]]);
p = abs([ev(70, 'bear', 70004, 5e6, {broken: NOWS - H1, strong: false})]); out.fortes = p.M.length; S.mainOpts.absorbMode = 'toutes'; p = abs([ev(70, 'bear', 70004, 5e6, {broken: NOWS - H1, strong: false})]); out.bear = p.ctx.P; out.bearHit = p.absHits.map(q => +q.y.toFixed(1)); out.bearTag = p.T.map(a => [+a[2].toFixed(1), a[4]]);
out.widths = [2, 14, 40].map(barW => { const q = panel(); C.drawAbsorptions(q, {...L, barW}, C.absorptions(q, L, 600)); return q.absHits[0].r; });
const many = Array.from({length: 30}, (_, i) => ev(5 + 4 * i, i % 2 ? 'bull' : 'bear', 70000, (i + 1) * 1e6)); out.max = [abs(many).M.length]; S.mainOpts.absorbMode = 'fortes'; p = abs(many); out.max.push(p.M.length, p.T.length); out.last = p.ctx.P[0][1] !== p.M[0].x - 9 && p.absHits[p.absHits.length - 1].x === p.M[0].x;
S.mainOpts.absorb = false; out.offAbs = C.absorptions(panel(), L, 600).length; S.mainOpts.absorb = true; ctx.LT.barStart = s => s;
out.insideAbs = [[4, 300], [3, 300], [1194, 300], [1195, 300], [600, 10], [600, 9], [600, 566], [600, 567]].map(([x, yy]) => abs([ev((1200 - x) / 10, 'bull', at(yy), 1e6)]).M.length); ctx.LT.barStart = s => s - s % 3600;
const say = (o, a) => words(abs([ev(5, o.side || 'bull', 69000, 5e6, o)], a).absHits[0].html).replace(/\d+:\d\d/g, 'HH:MM').replace(/ (lun|mar|mer|jeu|ven|sam|dim)\. /g, ' ');
const study = {unit: '1h', from: Date.UTC(2020, 5), bull: {up: 0.55, upCtl: 0.5, n: 1234, verdict: 'net', strong: {up: 0.61, upCtl: 0.51, n: 321, verdict: 'instable'}}, bear: {up: 0.52, upCtl: 0.5, n: 900, verdict: 'hasard', strong: {up: null}}};
out.broken = say({broken: NOWS - H1}); out.about = say({exact: false, zone: true, part: null}, {unit: '15m', simulated: true}); S.mainOpts.absorbMode = 'toutes'; out.study = [say({}, {study}), say({strong: false}, {study}), say({side: 'bear'}, {study}), say({}, {study: {...study, bull: {up: null}}})].map(t => t.match(/HH:MM\. (.*)$/)[1]); out.unit = [say({}, {unit: '2h'}), say({}, {unit: '4h'})].map(t => t.match(/bougie de (.*?) \(/)[1]);
const group = k => words(abs(Array.from({length: k}, (_, i) => ev(20, 'bull', 69000 + i, (9 - i) * 1e6))).absHits[0].html).match(/\. (\d+ autres?) au même endroit : (.*?) Le /); out.group = [group(2), group(6)].map(m => [m[1], m[2].split(' · ').length]);
// grille multi-unités : cinq marques au plus, sans chiffre, jamais au bord
const mini = (events, xr = 400, h = 300) => { const q = rec(); C.mini(q, {priceToCoordinate: v => v}, t => t, events, xr, h); return q.P.filter(a => a[0] === 'plein').length; }, m1 = (x, yy, o = {}) => ({t: x, at: yy, side: 'bull', usd: 1, strong: true, broken: null, ...o});
S.mainOpts.absorbMode = 'fortes'; out.mini = [mini(Array.from({length: 7}, (_, i) => m1(50 * i + 20, 100))), mini(null), mini([m1(50, 100, {strong: false})]), (S.mainOpts.absorbMode = 'toutes', mini([m1(50, 100, {strong: false})]))];
out.miniEdge = [[2, 100], [3, 100], [400, 100], [399, 100], [100, 6], [100, 7], [100, 270], [100, 269], [null, 100], [100, null]].map(([x, yy]) => mini([m1(x, yy)])); const q1 = rec(); C.mini(q1, {priceToCoordinate: v => v}, t => t, [m1(50, 100, {side: 'bear'})], 400, 300); out.miniForm = q1.P.slice(0, 2).concat(q1.P.slice(3, 6));
""")

    def test_bubbles(self):
        r = self.r
        self.assertEqual(r["under"], [[[-36000, 70500, 0, 255, 0.143, 0.55, 1.6, 7.99], [-108000, 69500, 255, 0, 0, 0.55, 1.6, 6.7], [-180000, 70200, 0, 255, 0, 0.55, 1.6, 6.04], [-252000, 69800, 0, 255, 0.333, 0.28, 1.1, 6.04]]])
        self.assertEqual(r["tags"], [["6,0 M$", 1112, 275, True, 0], ["4,0 M$", 910.7, 325, True, 255], ["3,0 M$", 710, 290, True, 0]])      # les trois plus gros, à droite de leur bulle
        self.assertEqual(r["r"], [10.99, 9.7, 9.04, 9.04])
        self.assertEqual(r["none"], [[0, 1, 0]] * 6)                                                             # et ce qui était dessiné avant est effacé
        self.assertEqual((r["inside"], r["limit"]), ([1, 0, 1, 0, 1, 0, 1, 0], [0, 1]))
        self.assertEqual((r["onMark"], r["sum"]), ([[1e6, 2e6, 2], [1e6, 2e6, 2], None, None], {"buy": 4e6, "sell": 6e6, "n": 7}))
        self.assertEqual(r["labels"], [4, 0, 3, 3, 3])

    def test_bubble_words(self):
        a, b, c, d = self.r["tips"]
        self.assertIn("Un gros ordre : des achats 3,0 M$ achetés à 70 000 Le ", a)
        self.assertIn("2 gros ordres : des ventes 3,0 M$ vendus entre 69 990 et 70 010, le plus gros de 2,0 M$ Le ", b)
        self.assertIn("Un gros ordre : des achats 3,0 M$ achetés · 1,0 M$ vendus à 70 000 Le ", c)
        self.assertIn("9 gros ordres : des achats 100 M$ achetés à 70 000, le plus gros de 98 M$ Le ", d)        # 2 % de l'autre côté : pas dit

    def test_shape_of_an_absorption(self):
        r, green, red = self.r, "rgba(0,214,125,%s)", "rgba(255,72,110,%s)"
        base, up = [["M", 491, 300.5], ["L", 509, 300.5]], [["M", 500, 303.5], ["L", 506, 313.1], ["L", 494, 313.1]]
        dark = [["trait", "rgba(6,9,15,.8)", 5]]
        self.assertEqual(r["bull"], base + dark + up + [["trait", "rgba(6,9,15,.8)", 3]] + base + [["trait", green % 1, 2.4]] + up + [["plein", green % 1], ["trait", green % 1, 1.3]])
        self.assertEqual(r["hit"], [[500, 306.8, 11, 13]])
        self.assertEqual(r["tag"], [["5,0 M$", 512, 308.8, True, [0, 214, 125]]])
        down = [["M", 500, 297.5], ["L", 504.5, 290.3], ["L", 495.5, 290.3]]
        self.assertEqual(r["bear"][3:6], down)
        self.assertEqual(r["bear"][9:], [["trait", red % 0.55, 2.4]] + down + [["plein", "rgba(10,14,22,.9)"], ["trait", red % 0.65, 1.3]])     # creuse : ce prix a cassé
        self.assertEqual((r["bearHit"], r["bearTag"], r["fortes"]), ([292.8], [[290.8, [185, 102, 120]]], 0))
        self.assertEqual((r["widths"], r["max"], r["last"], r["offAbs"]), ([10, 13, 17], [24, 8, 4], True, 0))   # la plus importante est dessinée en dernier, au-dessus
        self.assertEqual(r["insideAbs"], [1, 0, 1, 0, 1, 0, 1, 0])

    def test_absorption_words(self):
        r = self.r
        self.assertIn("Ce prix a tenu 3 h, puis il a cassé le ", r["broken"])
        self.assertIn("Vendus au marché tout en bas d'une bougie de 15 minutes, et le prix est remonté : des ordres posés ont tout encaissé vers 69 000 environ. Ce prix tient encore, depuis 4 h. Il tombe sur une zone de confluence.", r["about"])
        self.assertTrue(r["about"].endswith("Données simulées."))
        self.assertEqual(r["study"], [
            "Ce qui suit d'habitude (321 cas depuis 2020, bougies de 1h) : le prix monte 61 % du temps, contre 51 % après une bougie normale : écart non confirmé.",
            "Ce qui suit d'habitude (1 234 cas depuis 2020, bougies de 1h) : le prix monte 55 % du temps, contre 50 % après une bougie normale : effet net et stable.",
            "Ce qui suit d'habitude (900 cas depuis 2020, bougies de 1h) : le prix baisse 52 % du temps, contre 50 % après une bougie normale : pas mieux que le hasard.",
            "Ce que ces absorptions annoncent n'a pas été mesuré sur cette paire."])
        self.assertEqual((r["unit"], r["group"]), (["2h", "4 heures"], [["1 autre", 1], ["5 autres", 3]]))

    def test_small_charts(self):
        r = self.r
        self.assertEqual((r["mini"], r["miniEdge"]), ([5, 0, 0, 1], [0, 1, 0, 1, 0, 1, 0, 1, 0, 0]))
        self.assertEqual(r["miniForm"], [["M", 44, 100.5], ["L", 56, 100.5], ["M", 50, 97.5], ["L", 54, 91.1], ["L", 46, 91.1]])


class LadderDetailsTest(unittest.TestCase):
    """Le carnet à droite : chaque barre, chaque montant."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
const usdRow = (lo, bid, ask, o = {}) => { const m = lo + 250; return [lo, bid / m, ask / m, o.ob || 0, o.oa || 0, (o.b || 0) / m, (o.s || 0) / m]; };
const rows = [usdRow(72000, 0, 2e4), usdRow(71500, 0, 3e6), usdRow(71000, 0, 2e6, {oa: 12, b: 1e6, s: 3e6}), usdRow(70500, 0, 1e6), usdRow(70000, 5e5, 2e5, {b: 4e6, s: 2e6}), usdRow(69500, 1e6, 0), usdRow(69000, 2e6, 0), usdRow(68500, 4e6, 0)];
const flow = o => ({symbol: 'BTCUSDT', ready: true, step: 500, hours: 24, book: {synced: true, names: ['Binance', 'OKX']}, rows, ...o}); S.mainOpts.dom = true;
const go = (o = {}, f = {}, xr = 1200, l = L) => { S.flow = flow(f); const p = panel(o); p.box = []; p.ctx.strokeRect = (...a) => p.box.push(a); p.ctx.fillText = (t, x, yy) => p.ctx.T.push([t, +x.toFixed(1), +yy.toFixed(1), p.ctx.fillStyle, p.ctx.textAlign, p.ctx.font]); C.ladder(p, l, 600, xr); p.at = (lo, k) => { const q = p.ladderAt(1190, (o.y || y)(lo + 250)); return q ? words(q.html) : null; }; return p; };
const rect = (p, f) => p.ctx.R.filter(f).map(r => r.map(v => (typeof v === 'number' ? +v.toFixed(1) : v)));
set([W('ask', 71100, 1.9e6), W('bid', 68600, 3e6)]); let p = go();
out.head = p.ctx.T.slice(0, 5); out.back = rect(p, r => r[1] === 0); out.share = rect(p, r => r[1] === 23);
out.line = lo => 0; const top = lo => y(lo + 500) + 1; out.r71 = rect(p, r => r[1] === top(71000) || r[1] === top(71000) + 1); out.r685 = rect(p, r => r[1] === top(68500)); out.cur = rect(p, r => r[1] === top(70000) || r[1] === top(70000) + 1); out.box = p.box; out.axis = rect(p, r => r[1] === 46);
const texts = lo => p.ctx.T.filter(t => t[2] === y(lo + 250)); out.t71 = texts(71000); out.t685 = texts(68500); out.t70 = texts(70000); out.t72 = texts(72000);
out.path = [71500, 71000, 70500, 70000, 69500, 68500].map(lo => (p.at(lo).match(/traverser (.*?) (d'achats|de ventes)/) || []).slice(1)); out.here = p.at(70000); out.row = p.at(71000); out.empty = p.at(69500);
// le prix hors de l'écran mais dans les lignes reçues : la somme reste entière ; plus loin que les lignes reçues : elle n'est pas donnée
const up = v => 560 - (v - 70800) / 5; p = go({y: up}); out.scrolled = [p.at(71500), p.at(70000)].map(t => t && (t.match(/traverser (.*?) de ventes/) || [])[1]); p = go({}, {rows: rows.slice(0, 3)}); out.far = [p.at(71500).includes('traverser'), p.at(71500).includes('3,0 M$ en attente pour vendre')];
const span = (f, lo = 71000) => (go({}, f).at(lo).match(/chang[ée] ici (.*?)( :|$| Mur| Lu)/) || [])[1]; out.span = [span({hours: 168}), span({hours: 24}), span({hours: 1, since: NOWS - 54 * 6e4}), span({hours: 1, since: NOWS - 55 * 6e4}), span({hours: undefined}), span({hours: 1}, 69500)];
p = go(); out.x = [889, 890, 1198, 1199].map(x => !!p.ladderAt(x, 300)); out.y = [p.ladderAt(1000, 45) !== null, p.ladderAt(1000, 200.5) !== null, p.ladderAt(1000, 174), p.ladderAt(1000, 425)];
// les murs ne sont pas lus : le partage vient des lignes affichées, et c'est dit
S.walls = null; p = go(); out.noWall = [p.ctx.T.slice(3, 5).map(t => t[0]), words(p.ladderAt(1000, 20).html), p.at(71000).match(/vendus (.*)$/)[1]]; set([]); S.walls.depth = {bid: 0, ask: 0}; p = go(); out.noDepth = p.ctx.T.slice(3, 5).map(t => t[0]);
p = go({}, {rows: rows.map(r => [r[0], 0, 0, 0, 0, 0, 0])}); out.zero = [p.ctx.T.slice(3).map(t => t[0]).filter(t => /%/.test(t)), words(p.ladderAt(1000, 20).html), p.ctx.R.some(r => r.some(v => v !== v || v === Infinity))];
set([W('ask', 71100, 1.9e6), W('bid', 68600, 3e6)]); p = go({}, {book: {synced: false, names: []}}); out.lost = p.ctx.T.slice(3, 5).map(t => [t[0], t[1], t[2], t[3]]); out.lostRows = p.ctx.T.length > 10; S.walls = null; out.names = [words(p.ladderAt(1000, 20).html).match(/Lu sur (.*?)\. Ces/)[1], words(go({}, {book: {synced: true, names: []}}).ladderAt(1000, 20).html).match(/Lu sur (.*?)\. Ces/)[1], go({}, {book: {synced: true}}).at(69500).match(/Lu sur (.*?)\./)[1]];
// lignes trop fines pour un chiffre ; lignes sous l'en-tête ou plus bas que les dates : pas dessinées
set([]); const tiny = v => 300 - (v - 70000) / 100; p = go({y: tiny}); out.tiny = [p.ctx.T.length, rect(p, r => r[0] === 989)]; out.vis = [[0.496, 300], [0.4961, 300], [0.496, 306], [0.4961, 306]].map(([k, c]) => (q => [70500, 69500].filter(lo => q.ctx.T.some(t => t[0] === ctx.LT.fmtP(lo))))(go({y: v => c - (v - 70250) * k})));
p = go({}, {rows: [usdRow(72000, 0, 1e6)]}); out.single = p.ctx.T.slice(-2).map(t => t[0]); p = go({y: () => null}); out.nowhere = [p.ctx.T.length, p.ladderAt]; p = go({}, {}, 1200, {...L, plotW: 800}); out.narrow = [p.ctx.T.slice(0, 4).map(t => t.slice(0, 3)), p.ctx.R.filter(r => r[4] === 'rgba(148,163,196,.28)').length, p.ctx.R[0].slice(0, 4)]; out.left = go({}, {}, 200).ctx.R[0][0];
""")

    def test_head(self):
        r = self.r
        self.assertEqual([t[:3] for t in r["head"]], [["Échangé, 24 h", 938, 11], ["Prix", 1023, 11], ["En attente, en $", 1129, 11], ["En attente : 56 % d'achats", 900, 31.5], ["44 % de ventes", 1188, 31.5]])
        self.assertEqual(r["back"], [[889, 0, 310, 560, "rgba(11,15,23,.86)"], [889, 0, 1, 560, "#333"]])
        self.assertEqual(r["share"], [[894, 23, 167, 16, "rgba(0,214,125,0.28)"], [1063, 23, 131, 16, "rgba(255,72,110,0.28)"]])
        self.assertEqual([t[:3] for t in r["narrow"][0]], [["Prix", 1023, 11], ["En attente, en $", 1129, 11], ["56 % d'achats", 994, 31.5], ["44 % de ventes", 1188, 31.5]])
        self.assertEqual((r["narrow"][1], r["narrow"][2], r["left"]), (0, [983, 0, 216, 560], -1))              # tout petit écran : jamais collé hors du graphique

    def test_bars(self):
        r, red, green = self.r, "rgba(255,72,110,%s)", "rgba(0,214,125,%s)"
        self.assertEqual(r["r71"], [[906.5, 227, 31.5, 21, red % 0.5], [938, 227, 10.5, 21, green % 0.5], [1064, 226, 65, 23, red % 0.26], [1064, 226, 61.8, 23, red % 0.62]])
        self.assertEqual(r["r685"], [[1064, 351, 130, 23, green % 0.26], [1064, 351, 97.5, 23, green % 0.62]])
        self.assertEqual(r["cur"], [[890, 276, 308, 23, "rgba(255,255,255,.05)"], [917, 277, 21, 21, red % 0.5], [938, 277, 42, 21, green % 0.5], [1064, 276, 16.3, 23, green % 0.26], [989, 276, 68, 23, "#fff"]])
        self.assertEqual(r["box"], [[1064.5, 226.5, 129, 22], [1064.5, 351.5, 129, 22]])
        self.assertEqual(r["axis"], [[938, 46, 1, 324.5, "rgba(148,163,196,.28)"]])

    def test_amounts(self):
        r = self.r
        self.assertEqual([[t[0], t[1], t[3], t[4], t[5].split()[0]] for t in r["t71"]], [["2,0 M$", 1189, "#fff", "right", "700"], ["MUR", 1069, "#fff", "left", "700"], ["71 000", 1023, "#ccc", "center", "500"]])
        self.assertEqual([t[0] for t in r["t685"]], ["4,0 M$", "MUR 3,0 M$", "68 500"])                         # le mur n'est qu'une partie de la ligne : dit à part
        self.assertEqual([[t[0], t[3], t[5].split()[0]] for t in r["t70"]], [["500 k$", "#ccc", "500"], ["70 000", "#000", "600"]])
        self.assertEqual([t[0] for t in r["t72"]], ["72 000"])                                                  # 20 k$ : trop peu pour encombrer

    def test_what_the_price_must_go_through(self):
        r = self.r
        self.assertEqual(r["path"], [["6,2 M$", "de ventes"], ["3,2 M$", "de ventes"], ["1,2 M$", "de ventes"], [], ["1,5 M$", "d'achats"], ["7,5 M$", "d'achats"]])
        self.assertEqual(r["scrolled"], ["6,2 M$", None])                                                       # V72 : ne comptait que les lignes visibles
        self.assertEqual(r["far"], [False, True])

    def test_row_words(self):
        r = self.r
        self.assertIn("70 000 – 70 500 le prix est ici 500 k$ en attente pour acheter Échangé ici en 24 heures : 4,0 M$ achetés · 2,0 M$ vendus Lu sur Binance, OKX.", r["here"])
        self.assertIn("71 000 – 71 500 +1,79 % 2,0 M$ en attente pour vendre (12 ordres rien que sur OKX) D'ici là", r["row"])
        self.assertIn("Mur de vente : 1,9 M$ à 71 100", r["row"])
        self.assertIn("Rien d'échangé ici en 24 heures", r["empty"])
        self.assertEqual(r["span"], ["en 7 jours", "en 24 heures", "depuis 54 min", "en une heure", "en une heure", "en une heure"])
        self.assertEqual((r["x"], r["y"]), ([False, True, True, False], [True, True, None, None]))

    def test_without_everything(self):
        r = self.r
        self.assertEqual(r["noWall"][0], ["En attente : 55 % d'achats", "45 % de ventes"])
        self.assertIn("Argent posé sur les prix affichés 7,5 M$ pour acheter · 6,2 M$ pour vendre Lu sur Binance, OKX.", r["noWall"][1])
        self.assertEqual((r["noWall"][2], r["noDepth"]), ("Lu sur Binance, OKX.", r["noWall"][0]))
        self.assertEqual(r["zero"], [[], "Le carnet n'est pas encore lu.", False])
        self.assertEqual(r["lost"][0], ["carnet de Binance : reprise en cours…", 1044, 31, "#fbb315"])
        self.assertNotIn("%", r["lost"][1][0])                                                                  # carnet troué : pas de partage achats / ventes
        self.assertEqual((r["lostRows"], r["names"]), (True, ["Binance", "Binance", "Binance"]))
        self.assertEqual(r["tiny"], [5, [[989, 296, 68, 3, "#fff"]]])
        self.assertEqual((r["vis"], r["single"], r["nowhere"]), ([[70500, 69500], [69500], [70500, 69500], [70500]], ["1,0 M$", "72 000"], [3, None]))


class SideTest(unittest.TestCase):
    """Achat ou vente : la couleur et les mots de chaque bulle d'aide disent le même côté."""

    @classmethod
    def setUpClass(cls):
        cls.r = node(FAKE + r"""
const plain = h => h.replace(/[\u00a0\u202f]/g, ' ');
const wallHit = w => { set([w]); const p = panel(); C.walls(p, L, 600); return p.wallHits[0].html; };
out.wall = [wallHit(W('bid', 69000, 9e6)), wallHit(W('ask', 71000, 9e6))].map(h => h.split('<br>').slice(0, 3).map(plain));
const bigHit = (buy, sell, n) => { S.flow = {symbol: 'BTCUSDT', bigPer: H1, bigMin: 1e6, big: [[NOWS - 9 * H1, buy, sell, n, 70000, 70000, 70000, 2e6]]}; const p = panel(); p.under = {set() {}}; C.bubbles(p, L, 600, []); return p.bigHits[0].html.split('<br>').slice(0, 2).map(plain); };
out.big = [bigHit(3e6, 0, 1), bigHit(0, 3e6, 1), bigHit(3e6, 1e6, 2), bigHit(1e6, 3e6, 2)];
const absHit = (side, big, also) => { S.data.absorb = {unit: '1h', study: null, events: [{t: NOWS - 5 * H1, end: NOWS - 4 * H1, side, at: 69000, usd: 5e6, strong: true, broken: null, exact: true, part: 0.3, z: side === 'bull' ? -4 : 4}]};
  const p = panel(); p.ctx.lineTo = () => {}; const M = C.absorptions(p, L, 600); M[0].big = big; C.drawAbsorptions(p, L, M); return plain(p.absHits[0].html.split('<br><span')[0]); };
out.abs = [absHit('bull', {buy: 1e6, sell: 2e6, n: 1}), absHit('bear', {buy: 1e6, sell: 2e6, n: 3}), absHit('bull', null)];
out.count = [[W('bid', 69000, 9e6), W('ask', 71000, 9e6)], [W('ask', 71000, 9e6)], [W('bid', 69000, 9e6)], []].map(l => { set(l); return C.status('walls'); });
// deux murs sur une même ligne du carnet, et la ligne du prix à égalité
const ladder = (list, rows, lo) => { set(list); S.mainOpts.dom = true; S.flow = {symbol: 'BTCUSDT', ready: true, step: 500, hours: 24, book: {synced: true, names: ['Binance']}, rows}; const p = panel(); C.ladder(p, L, 600, 1200); S.mainOpts.dom = false; return [p.ladderAt(1190, y(lo + 250)).html, p]; };
const two = side => { const s = side === 'bid' ? -1000 : 1000; return ladder([W(side, 70010 + s, 3e6), W(side, 70300 + s, 2e6)], [[70000 + s, side === 'bid' ? 90 : 0, side === 'ask' ? 90 : 0, 0, 0, 0, 0]], 70000 + s)[0]; };
out.two = ['bid', 'ask'].map(s => plain(two(s).match(/<br>(<b class="\w+">2 murs.*?<\/b>)/)[1])); const tie = ladder([], [[70000, 10, 10, 0, 0, 0, 0]], 70000);
out.tie = [tie[0].match(/<span class="(\w+)">[^<]*<\/span> en attente pour (\w+)/).slice(1), tie[1].ctx.R.filter(r => r[0] === 1064).map(r => r[4])];
console.log(JSON.stringify(out)); process.exit(0);
""")

    def test_walls(self):
        self.assertEqual(self.r["wall"], [['<b class="up">Mur d\'achat : 9,0 M$</b>', "à 69 000, soit −1,43 % du prix", "<b>10 %</b> de tous les ordres d'achat à moins de 4 % (56 M$)"],
                                          ['<b class="dn">Mur de vente : 9,0 M$</b>', "à 71 000, soit +1,43 % du prix", "<b>10 %</b> de tous les ordres de vente à moins de 4 % (44 M$)"]])
        self.assertEqual(self.r["count"], ["1 d'achat · 1 de vente", "0 d'achat · 1 de vente", "1 d'achat · 0 de vente", "aucun en ce moment"])
        self.assertEqual(self.r["two"], ['<b class="up">2 murs d\'achat 5,0 M$</b>', '<b class="dn">2 murs de vente 5,0 M$</b>'])
        self.assertEqual(self.r["tie"], [["up", "acheter"], ["rgba(0,214,125,0.26)"]])

    def test_big_orders(self):
        self.assertEqual(self.r["big"], [['<b class="up">Un gros ordre : des achats</b>', "3,0 M$ achetés"], ['<b class="dn">Un gros ordre : des ventes</b>', "3,0 M$ vendus"],
                                         ['<b class="up">2 gros ordres : surtout des achats</b>', '<span class="up">3,0 M$ achetés</span> · <span class="dn">1,0 M$ vendus</span>'],
                                         ['<b class="dn">2 gros ordres : surtout des ventes</b>', '<span class="up">1,0 M$ achetés</span> · <span class="dn">3,0 M$ vendus</span>']])

    def test_absorptions(self):
        bull, bear, alone = self.r["abs"]
        self.assertEqual(bull, '<b class="up">Ventes absorbées : 5,0 M$</b><br>Vendus au marché tout en bas d\'une bougie de 1 heure (30 % de ses ventes, 4,0 fois l\'habitude), et le prix est remonté : '
                               "des ordres posés ont tout encaissé vers <b>69 000</b>.<br><b>Ce prix tient encore</b>, depuis 4 h.<br>Dont 1 gros ordre : 2,0 M$.")
        self.assertEqual(bear, '<b class="dn">Achats absorbés : 5,0 M$</b><br>Achetés au marché tout en haut d\'une bougie de 1 heure (30 % de ses achats, 4,0 fois l\'habitude), et le prix est redescendu : '
                               "des ordres posés ont tout encaissé vers <b>69 000</b>.<br><b>Ce prix tient encore</b>, depuis 4 h.<br>Dont 3 gros ordres : 1,0 M$.")
        self.assertTrue(alone.endswith("depuis 4 h."))


if __name__ == "__main__":
    unittest.main()
