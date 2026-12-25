"""V72 : le radar (ingest/radar.py) avec un faux Binance. L'essentiel : un terminal qui n'était pas allumé retrouve exactement les mêmes idées, dans
l'ordre, sans jamais les donner deux fois ; une panne n'invente rien et ne bloque rien."""
from __future__ import annotations
import gzip
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import swing as sw
from ingest import radar as rd
from tests.idees_v72 import DAY, DVOL, H, MARKET, SPX, T0, Binance, market, path

TMP_KW = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}   # Python 3.9 (Mac) : option absente
MIN = 60_000


class RadarCase(unittest.TestCase):
    PAIRS = ("BTCUSDT", "SOLUSDT", "PUMPUSDT")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(**TMP_KW)
        self.addCleanup(tmp.cleanup)
        self.dir, self.clock, self.hours = tmp.name, [T0 + 2 * MIN], []
        self.net = Binance(market(), self.clock)
        self.spx, self.dvol = SPX, DVOL

    def source(self, name):
        def read(since):
            rows = getattr(self, name)
            if rows is None:
                raise RuntimeError("HTTP 503")
            return [x for x in rows if x[0] >= since and x[0] + DAY <= self.clock[0]]
        return read

    def make(self, folder=None, pairs=PAIRS):
        return rd.Radar(folder or self.dir, pairs, self.net, lambda s, a: [x for x in self.hours if x[0] >= a and x[0] + H <= self.clock[0]], self.source("spx"), self.source("dvol"),
                        now=lambda: self.clock[0] / 1000, universe=MARKET)

    def at(self, ms):
        self.clock[0] = T0 + int(ms)


class CatchUpTests(RadarCase):
    def test_an_idea_is_born_at_the_close(self):
        r, told = self.make(), []
        r.on_judged = told.append
        self.at(-10 * MIN)
        self.assertEqual(r.step(), [])                                                # quatre cryptos seulement : pas de vague
        self.at(2 * MIN)
        x, = r.step()
        self.assertEqual((x["id"], x["sym"], x["side"], x["t"], x["born"]), (f"SOLUSDT-{T0}", "SOLUSDT", -1, T0, T0 + 2 * MIN))
        self.assertEqual([[y["id"] for y in b] for b in told], [[], [x["id"]]])
        self.assertEqual((r.cursor, r.state, r.status()["ok"], r.status()["n"], r.status()["next"]), (T0, "à jour", 8, 8, T0 + sw.H4))
        w = r.waves()["acheteurs"]
        self.assertEqual((w["n"], w["need"], w["coins"][-1]), (5, 5, ["SOLUSDT", T0]))
        p = r.pair("SOLUSDT")
        self.assertEqual((p["acheteurs"]["pts"], p["acheteurs"]["max"], p["acheteurs"]["need"], p["cassure"]["max"]), (7, 7, 4, 8))
        self.assertEqual((p["acheteurs"]["known"], set(p["acheteurs"]["facts"].values()), len(p["acheteurs"]["facts"])), (7, {True}, 7))
        self.assertIsNone(r.pair("AAAUSDT"))                                          # seules les paires suivies restent en mémoire
        self.assertEqual(set(r.series), set(self.PAIRS))

    def test_opened_days_later_it_finds_the_same_ideas(self):
        """Terminal toujours allumé, ouvert 2 jours après, ou allumé par moments : la même idée, le même plan, la même vague."""
        self.net.data = market(more=20)
        on = self.make(self.dir + "/a")
        for h in range(-24, 50, 4):
            self.at(h * H + 2 * MIN)
            on.step()
        late = self.make(self.dir + "/b")
        late.step()
        self.at(-20 * H)
        self.make(self.dir + "/c").step()
        self.at(48 * H + 2 * MIN)
        self.make(self.dir + "/c").step()
        some = self.make(self.dir + "/c")

        def key(r):
            """Tout ce qui fait l'idée. L'amplitude moyenne garde une trace infime des plus vieilles bougies lues : 4 chiffres suffisent."""
            flat = lambda v: float(f"{v:.4g}") if isinstance(v, float) else {k: flat(x) for k, x in v.items()} if isinstance(v, dict) else list(map(flat, v)) if isinstance(v, (list, tuple)) else v
            return [{k: flat(v) for k, v in x.items() if k not in ("born", "end", "how", "r", "t1")} for x in r.ideas]
        self.assertEqual([(x["sym"], x["t"]) for x in on.ideas], [("SOLUSDT", T0), ("BTCUSDT", T0 + 12 * H)])      # la cassure journalière de SOL finit à minuit : SOL est déjà prise
        self.assertEqual(key(on), key(late))
        self.assertEqual(key(on), key(some))
        self.assertEqual({(s["sym"], s["t"]) for s in on.signals} & {(s["sym"], s["t"]) for s in late.signals}, {(s["sym"], s["t"]) for s in late.signals})

    def test_a_close_is_never_judged_twice(self):
        r = self.make()
        self.assertEqual(len(r.step()), 1)
        n = len(self.net.calls)
        self.assertEqual(r.step(), [])
        self.assertEqual(len(self.net.calls), n)                                      # rien de nouveau : aucune demande
        again = self.make()                                                           # terminal relancé dix minutes après
        self.at(12 * MIN)
        self.assertEqual((again.step(), len(again.ideas), len(self.net.calls)), ([], 1, n))
        self.assertEqual((set(again.series), again.state, again.status()["ok"]), (set(self.PAIRS), "à jour", 8))     # relues sur le disque, sans réseau
        self.assertEqual(again.pair("SOLUSDT")["acheteurs"]["pts"], 7)

    def test_small_downloads_after_the_first_one(self):
        self.net.data = market(more=8)
        r = self.make()
        r.step()
        self.assertEqual({(c[0], c[2]) for c in self.net.calls if c[0] == "klines"}, {("klines", rd.KEEP)})
        self.net.calls.clear()
        self.at(4 * H + 2 * MIN)
        r.step()
        self.assertEqual({c[0] for c in self.net.calls}, {"klines", "openInterestHist", "globalLongShortAccountRatio", "fundingRate"})
        self.assertTrue(all(c[2] <= 3 for c in self.net.calls if c[0] != "fundingRate"), self.net.calls[:5])
        self.assertEqual(len(self.net.calls), 4 * len(MARKET))
        self.assertLess(sum(p.stat().st_size for p in (Path(self.dir) / "radar").iterdir()), 600_000)

    def test_the_candle_in_progress_is_never_read(self):
        r = self.make()
        self.at(-10 * MIN)
        r.step()
        self.assertEqual(r.cursor, T0 - sw.H4)
        self.assertEqual(max(k[0] for k in r._read("SOLUSDT")["k"]), T0 - 2 * sw.H4)
        told, n = [], len(self.net.calls)
        r.on_judged = told.append
        self.at(30_000)                                                               # 30 secondes après la clôture : les relevés ne sont pas encore là
        self.assertEqual((r.step(), r.cursor), ([], T0 - sw.H4))
        self.at(rd.READY_S * 1000 - 1)
        self.assertEqual((r.step(), told, len(self.net.calls)), ([], [], n))          # rien n'est demandé pour rien, et personne n'est prévenu
        self.at(rd.READY_S * 1000)
        self.assertEqual((len(r.step()), len(told), r.cursor), (1, 1, T0))

    def test_the_candle_in_progress_is_left_out_even_if_binance_gives_it(self):
        """La demande s'arrête à la clôture jugée ; si Binance rend quand même la bougie qui vient de commencer, elle n'est pas gardée."""
        self.net.data = market(more=8)
        ask, more = self.net.get, []

        def loose(path, p, **kw):
            if path.endswith("klines"):
                p = {**p, "endTime": p["endTime"] + 2 * sw.H4}
            out = ask(path, p, **kw)
            more.extend(x for x in out if path.endswith("klines") and x[0] >= T0)
            return out
        r = self.make()
        with mock.patch.object(self.net, "get", loose):
            x, = r.step()
        self.assertEqual(len(more), len(MARKET))                                      # elle a bien été rendue, pour chaque crypto
        self.assertEqual({max(k[0] for k in r._read(s)["k"]) for s in MARKET}, {T0 - sw.H4})
        self.assertEqual((x["id"], x["t"]), (f"SOLUSDT-{T0}", T0))

    def test_the_place_is_free_again_when_the_idea_ends(self):
        """SOL signale une deuxième fois à minuit : si sa première idée est finie, elle est reprise ; sinon c'est l'autre paire (test précédent)."""
        self.net.data = market(more=20)
        r = self.make()
        r.step()
        x = r.ideas[0]
        self.hours = path([(x["stop"] + 1, 10)], first=x["entry"], step=H)
        self.at(11 * H)
        r.step()
        self.assertEqual((x["how"], x["r"], x["end"]), ("stop", -1.0, T0 + 7 * H))
        self.assertEqual((r.live(), [y["id"] for y in r.recent(1)]), ([], [x["id"]]))
        self.at(12 * H + 2 * MIN)
        self.assertEqual([y["sym"] for y in r.step()], ["SOLUSDT"])
        self.assertEqual([y["t"] for y in r.live()], [T0 + 12 * H])
        late = self.make(self.dir + "/tard")                                          # terminal ouvert seulement après : la place s'est libérée à la même heure
        late.step()
        self.assertEqual([(y["sym"], y["t"], y["how"]) for y in late.ideas], [("SOLUSDT", T0, "stop"), ("SOLUSDT", T0 + 12 * H, None)])

    def test_end_without_candles_is_unknown_never_invented(self):
        r = self.make(pairs=("SOLUSDT",))
        r.step()
        x = r.ideas[0]
        r.series, r.h1 = {}, None
        r._settle(x["until"] + DAY)
        self.assertIsNone(x["end"])
        r._settle(x["until"] + 2 * DAY)
        self.assertEqual((x["how"], x["r"], x["end"]), ("inconnu", None, x["until"]))


class OutageTests(RadarCase):
    def test_bitcoin_silent(self):
        self.net.down = {"BTCUSDT"}
        r = self.make()
        self.assertEqual((r.step(), r.cursor, r.state), ([], None, "Binance ne répond pas"))
        self.assertIn("503", r.status()["error"])
        self.net.down = set()
        self.assertEqual(len(r.step()), 1)
        self.assertIsNone(r.status()["error"])

    def test_too_few_coins(self):
        self.net.down = {"AAAUSDT", "EEEUSDT"}                                        # 6 sur 8 : moins de 80 %
        r = self.make()
        self.assertEqual((r.step(), r.cursor), ([], None))
        self.assertEqual(r.status()["error"], "6 cryptos sur 8 ont répondu")
        self.net.down = set()
        self.assertEqual(len(r.step()), 1)

    def test_a_late_coin_is_waited_for_a_quarter_of_an_hour(self):
        self.net.late = {"EEEUSDT": 5 * H}                                            # ses relevés n'arrivent pas
        r = self.make()
        self.assertEqual((r.step(), r.cursor, r.state), ([], T0 - sw.H4, "attend 1 crypto(s) en retard"))      # les clôtures d'avant n'attendent pas
        self.assertLessEqual(max(x["t"] for x in r.signals), r.cursor)               # les signaux de la clôture qui attend ne sont pas encore comptés
        told = []
        r.on_judged = told.append
        self.at(8 * MIN)
        self.assertEqual((r.step(), r.cursor, told), ([], T0 - sw.H4, []))
        self.at(16 * MIN)
        self.assertEqual((len(r.step()), r.cursor), (1, T0))
        self.assertEqual(len({(x["sym"], x["t"], x["setup"]) for x in r.signals}), len(r.signals))      # aucun signal compté deux fois

    def test_a_missing_coin_is_read_again_later(self):
        """Une crypto muette quand la clôture est jugée : son signal n'est pas perdu pour la vague suivante."""
        self.net.data = market(more=4)
        self.net.down = {"DDDUSDT"}
        r = self.make()
        self.assertEqual(r.step(), [])                                                # on l'attend
        self.at(16 * MIN)
        self.assertEqual((r.step(), r.waves()["acheteurs"]["n"]), ([], 4))
        self.net.down = set()
        self.at(4 * H + 2 * MIN)
        r.step()
        self.assertEqual(r.waves()["acheteurs"]["n"], 5)

    def test_silent_context_waits_then_judges_without_it(self):
        self.spx = None
        r = self.make()
        self.assertEqual((r.step(), r.state), ([], "attend la bourse (S&P 500)"))
        self.at(5 * MIN)
        self.assertEqual(r.step(), [])
        self.at(18 * MIN)
        x, = r.step()
        self.assertEqual((x["pts"], x["known"], x["facts"]["spx"]), (6, 6, None))     # le fait manque, il ne compte pas
        self.assertIn("503", r.status()["bad"]["spx"])

    def test_context_back_in_time(self):
        self.dvol = None
        r = self.make()
        self.assertEqual(r.step(), [])
        self.dvol = DVOL
        self.at(3 * MIN + 30_000)                                                     # connexion revenue : nouvel essai une minute plus tard
        self.assertEqual([x["pts"] for x in r.step()], [7])

    def test_damaged_files_are_read_again(self):
        r = self.make()
        r.step()
        d = Path(self.dir) / "radar"
        (d / "SOLUSDT.json.gz").write_bytes(b"pas une archive")
        with gzip.open(d / "BTCUSDT.json.gz", "wt") as f:
            f.write("[1, 2")
        (d / "journal.json").write_text("{", encoding="utf-8")
        (d / "contexte.json").write_text("[]", encoding="utf-8")
        again = self.make()
        self.assertEqual((again.cursor, again.ideas), (None, []))
        self.assertEqual([x["id"] for x in again.step()], [f"SOLUSDT-{T0}"])          # même numéro : le bureau ne l'enverra pas deux fois

    def test_replaced_radar_writes_nothing(self):
        r = self.make()
        fetch = r.fetch

        def stopped(sym, T):
            out = fetch(sym, T)
            if sym == "EEEUSDT":
                r.stop()
            return out
        r.fetch = stopped
        self.assertEqual((r.step(), r.cursor, (Path(self.dir) / "radar" / "journal.json").exists()), ([], None, False))

    def test_radar_replaced_at_the_very_end_of_its_reading(self):
        """Réglages enregistrés pendant que la dernière crypto est jugée : la dernière vérification se fait journal en main."""
        r, signal = self.make(), sw.signal

        def last(S, i, B, ctx):
            if S.sym == "EEEUSDT" and i == len(S) - 1:
                r.stop()
            return signal(S, i, B, ctx)
        with mock.patch.object(sw, "signal", last):
            self.assertEqual((r.step(), r.cursor, r.ideas, (Path(self.dir) / "radar" / "journal.json").exists()), ([], None, [], False))

    def test_every_coin_is_compared_with_bitcoin(self):
        """Les faits « Bitcoin » de la note se lisent sur le Bitcoin, pour chaque crypto du marché, jamais sur elle-même."""
        r, signal, against = self.make(), sw.signal, {}

        def seen(S, i, B, ctx):
            against.setdefault(S.sym, set()).add(B.sym)
            return signal(S, i, B, ctx)
        with mock.patch.object(sw, "signal", seen):
            r.step()
        self.assertEqual(against, {k: {"BTCUSDT"} for k in MARKET})

    def test_unknown_pairs_are_left_aside(self):
        r = self.make(pairs=("SOLUSDT", "INCONNUUSDT"))
        self.assertEqual(r.pairs, ["SOLUSDT"])
        self.assertEqual(r.step()[0]["sym"], "SOLUSDT")


class ByHandTests(RadarCase):
    """Les demandes à Binance, les bougies prises pour juger une fin et le contexte, refaits une deuxième fois, à la main."""

    class Strict:
        """Une crypto chez un Binance qui tient ses limites : lignes par réponse, un mois de relevés au plus, bougie en cours comprise, poids annoncé."""
        def __init__(self, rng, clock, first):
            self.clock, self.fapi, self.calls = clock, self, []
            self.k = [[t, *(round(x + i / 7, 3) for x in (100, 200, 50, 150, 1000)), t + sw.H4 - 1, str(5000 + i), 7, str(300 + i / 3), "9", "0"] for i, t in enumerate(range(first, first + 420 * DAY, sw.H4))]
            self.oi = [(t, round(1e6 + i * 3.7, 3)) for i, t in enumerate(range(first, first + 420 * DAY, sw.H4)) if rng.random() > 0.01]      # quelques relevés que Binance n'a jamais eus
            self.ls = [(t, round(1 + i / 1000, 4)) for i, t in enumerate(range(first, first + 420 * DAY, sw.H4)) if rng.random() > 0.01]
            self.fund = [(t + 3, round(i * 1e-6, 9)) for i, t in enumerate(range(first, first + 420 * DAY, rng.choice((1, 4, 8, 8)) * H))]

        def get(self, path, p, weight=1, retries=1, floats=True):
            now, most, name = self.clock[0], p["limit"], path.rsplit("/", 1)[1]
            self.calls.append(name)
            if name == "klines":
                assert p["interval"] == "4h" and weight == (1 if most < 100 else 2 if most < 500 else 5) and 0 < most <= 1000, (p, weight)
                return [r for r in self.k if r[0] <= min(p["endTime"], now)][-most:]
            if name == "fundingRate":
                assert 0 < most <= 1000 and p["startTime"] <= p["endTime"], p
                return [{"fundingTime": t, "fundingRate": str(x)} for t, x in self.fund if p["startTime"] <= t <= min(p["endTime"], now)][:most]
            assert p["period"] == "4h" and 0 < most <= 500, p
            rows, f = (self.oi, "sumOpenInterest") if "openInterest" in name else (self.ls, "longShortRatio")
            return [{"timestamp": t, f: str(v)} for t, v in rows if now - 30 * DAY <= t and t + 40_000 <= now][-most:] + [{"timestamp": now // H * H + 1, f: "77"}, {"timestamp": now // sw.H4 * sw.H4, f: "0"}][:rows is self.oi and 2]

    def test_what_is_asked_whatever_the_visits(self):
        gaps = [3 * MIN, 40 * MIN, H, 4 * H, 9 * H, DAY, 6 * DAY, 20 * DAY, 29 * DAY, 31 * DAY, 50 * DAY, 149 * DAY, 151 * DAY]
        done = 0
        for seed in range(36):
            rng, clock = random.Random(seed), [0]
            net = self.Strict(rng, clock, T0 - 380 * DAY)
            r = rd.Radar(f"{self.dir}/{seed}", ("BTCUSDT",), net, now=lambda: clock[0] / 1000, universe=("BTCUSDT",))
            clock[0], seen, end = T0 - 380 * DAY + rng.choice((3, 60, 160)) * DAY + rng.randrange(4 * H), [], T0 + 30 * DAY
            while clock[0] < end and len(seen) < 6:
                now = clock[0]
                T = now // sw.H4 * sw.H4 - (sw.H4 if now % sw.H4 < rd.READY_S * 1000 else 0)
                seen.append((now, T))
                t0, out = T - 900 * sw.H4, r.fetch("BTCUSDT", T)
                self.assertEqual(out["k"], [[x[0], *x[1:6], float(x[7]), float(x[9])] for x in net.k if t0 <= x[0] and x[0] + sw.H4 <= T], (seed, seen))
                for key, rows in (("oi", net.oi), ("ls", net.ls)):
                    self.assertEqual(out[key], [[t, v] for t, v in rows if t >= t0 and any(w - 30 * DAY <= t <= g and t + 40_000 <= w for w, g in seen)], (seed, key, seen))
                self.assertEqual(out["fund"], [[t, x] for t, x in net.fund if t >= t0 and any(g - 45 * DAY <= t <= min(g + 60_000, w) for w, g in seen)], (seed, seen))
                full = all(rows and dict(rows).get(T) and T + 40_000 <= now for rows in (net.oi, net.ls))
                self.assertEqual(r.last["BTCUSDT"], {"t": T, "full": full, "error": None}, (seed, seen))
                net.calls.clear()
                self.assertEqual((r.fetch("BTCUSDT", T), net.calls if full else []), (out, []), (seed, seen))      # tout est là : la même clôture ne redemande rien
                done += 1
                clock[0] += rng.choice(gaps) + rng.randrange(2 * H)
        self.assertGreater(done, 150)

    def test_candles_used_to_judge_the_end(self):
        """Celles d'une heure si elles couvrent toute la période (2 heures de trou au début, 3 à la fin), sinon celles de 4 heures."""
        r = self.make()
        r.step()
        a, b = T0 - 40 * H, T0
        hours = [(t, 3.0, 1.0, 2.0) for t in range(a - 5 * H, b + 5 * H, H)]
        fours = [(k[0], k[2], k[3], k[4]) for k in self.net.data["SOLUSDT"]["k"] if a <= k[0] and k[0] + sw.H4 <= b]
        self.at(9 * H)
        for lost0, lost1, step in ((0, 0, H), (1, 0, H), (2, 0, sw.H4), (0, 2, H), (0, 3, sw.H4), (40, 0, sw.H4)):
            self.hours = [x for x in hours if a + lost0 * H <= x[0] or x[0] < a and not lost0]
            self.hours = [x for x in self.hours if x[0] < b - lost1 * H or x[0] >= b]
            got, size = r._bars("SOLUSDT", a, b)
            self.assertEqual(size, step, (lost0, lost1))
            self.assertEqual([tuple(x) for x in got], fours if step == sw.H4 else [x for x in hours if a + lost0 * H <= x[0] < b - lost1 * H], (lost0, lost1))
        self.assertEqual((len(fours), r._bars("INCONNU", a, b)), (10, ([], sw.H4)))

        def broken(s, a):
            raise OSError("disque")
        r.h1 = broken
        self.assertEqual([tuple(x) for x in r._bars("SOLUSDT", a, b)[0]], fours)

    def test_how_often_the_context_is_read(self):
        """En forme : toutes les 6 heures. Muette : chaque minute tant qu'elle retient le jugement, puis toutes les demi-heures."""
        r, asked = self.make(), []

        def counted(name, read):
            return lambda since: (asked.append((name, (self.clock[0] - T0) // 1000, (T0 - since) // DAY)), read(since))[1]
        r.src = {k: counted(k, f) for k, f in r.src.items()}

        def visits(*seconds):
            asked.clear()
            for x in seconds:
                self.at(x * 1000)
                r._context(T0)
            return [(k, t) for k, t, _ in asked]
        self.assertEqual(visits(0), [("spx", 0), ("dvol", 0)])
        self.assertEqual([d for *_, d in asked], [60, 420])                            # la première fois : tout ce que la règle regarde
        self.assertEqual(visits(60, 6 * 3600 - 1, 6 * 3600), [("spx", 21600), ("dvol", 21600)])
        self.assertEqual([d for *_, d in asked], [6, 6])                              # ensuite : cinq jours avant la dernière valeur connue
        self.spx, r.data["spx"], r.got["spx"] = None, [], 0.0
        self.assertEqual(visits(30000, 31000, 31799, 31800), [("spx", 30000), ("spx", 31800)])
        r.hold = r.now()                                                              # la clôture attend cette source
        self.assertEqual(visits(31854, 31855, 31900, 31910), [("spx", 31855), ("spx", 31910)])
        self.assertEqual(visits(31800 + rd.WAIT_S - 1, 31800 + rd.WAIT_S + 60, 31800 + rd.WAIT_S + 1798, 31800 + rd.WAIT_S + 1799), [("spx", 32699), ("spx", 34499)])
        self.assertTrue(r.last["spx"]["stale"])
        r.data["spx"] = [[T0 - 5 * DAY + 1, 1.0]]                                     # une valeur de moins de cinq jours suffit : la panne ne retient rien
        self.assertEqual((visits(60000), r.last["spx"]["stale"]), ([("spx", 60000)] + [("dvol", 60000)] , False))

    def test_a_journal_with_strange_lines(self):
        r = self.make()
        r.step()
        p = Path(self.dir) / "radar" / "journal.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        n, k = len(d["signals"]), len(d["ideas"])
        d["signals"] += [None, "x", {"setup": "autre"}, {}]
        d["ideas"] += [None, 3, {"setup": "autre"}, {}]
        p.write_text(json.dumps(d), encoding="utf-8")
        again = self.make()
        self.assertEqual((len(again.signals), len(again.ideas), again.cursor), (n, k, T0))
        self.assertEqual((again.step(), [x["id"] for x in again.live()]), ([], [f"SOLUSDT-{T0}"]))


if __name__ == "__main__":
    unittest.main()
