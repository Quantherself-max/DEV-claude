"""Source SIMULEE : marche synthetique deterministe (meme historique a chaque lancement), pour tester le
terminal sans reseau. Les prix ne sont PAS reels."""
from __future__ import annotations
import math
import random

from engine.atr import Candle, INTERVAL_MS, resample
from .base import Source

M5 = 300_000
SIM_START = 1_704_067_200_000          # 2024-01-01 00:00 UTC
TARGET = {"BTCUSDT": 85000.0, "SOLUSDT": 190.0, "ETHUSDT": 3300.0, "PUMPUSDT": 0.0042, "ZECUSDT": 780.0, "HYPEUSDT": 70.0}
OI_BASE = {"BTCUSDT": 80_000.0, "SOLUSDT": 35_000_000.0, "ETHUSDT": 2_500_000.0, "PUMPUSDT": 60_000_000_000.0,
           "ZECUSDT": 1_200_000.0, "HYPEUSDT": 12_000_000.0}


class SimulatedSource(Source):
    name = "simulated"

    def __init__(self, now_ms: int | None = None):
        self._now = now_ms
        self._m5: dict[str, list[Candle]] = {}
        self._oi: dict[str, list[tuple[int, float]]] = {}
        self._rs: dict[tuple[str, str], list[Candle]] = {}

    def now_ms(self) -> int:
        return self._now if self._now is not None else super().now_ms()

    def set_now(self, now_ms: int) -> None:
        self._now = now_ms

    # --- generation deterministe : le chemin de prix est un prefixe fixe, quelle que soit l'heure ---
    def _gen(self, symbol: str):
        if symbol in self._m5:
            return
        rnd = random.Random(sum(map(ord, symbol)) * 7919)
        end_bucket = self.now_ms() - self.now_ms() % M5
        n = (end_bucket - SIM_START) // M5 + 1
        px, vol_regime = 1.0, 1.0
        raw, closes = [], []
        for k in range(n):
            if k % 600 == 0:
                vol_regime = rnd.choice((0.7, 0.9, 1.0, 1.3, 1.8))
            r = rnd.gauss(0.000004, 0.0011 * vol_regime)
            o, c = px, px * math.exp(r)
            h = max(o, c) * (1 + abs(rnd.gauss(0, 0.0004 * vol_regime)))
            l = min(o, c) * (1 - abs(rnd.gauss(0, 0.0004 * vol_regime)))
            hour = ((SIM_START + k * M5) // 3_600_000) % 24
            v = (1 + abs(r) / 0.0011) * (0.6 + 0.8 * math.sin(math.pi * hour / 24) ** 2) * rnd.uniform(0.6, 1.4)
            tb = v * min(0.9, max(0.1, 0.5 + 0.35 * math.tanh(r / 0.0011) + rnd.gauss(0, 0.05)))
            # V21 : de temps en temps, des ordres passifs absorbent le flux (heure entiere ou bougie isolee) : delta CONTRE le prix.
            # Calcule sans nouveau tirage aleatoire : le chemin des prix reste le meme.
            hk = ((k // 12) * 2654435761 + 12345) % 160
            if hk in (0, 80):                                   # une heure de ventes (achats) agressives massives, avec plus de volume
                v *= 1.8
                tb = v * (0.1 if hk == 0 else 0.9)
            elif (k * 40503) % 400 == 0:                        # une bougie isolee au flux inverse
                v *= 1.6
                tb = v * (0.5 - 0.45 * (1 if r > 0 else -1))
            raw.append((o, h, l, c, v, tb))
            px = c
        scale = TARGET.get(symbol, 100.0) / raw[-1][3]
        qty = 85000.0 / TARGET.get(symbol, 85000.0)        # volumes en coin : plus nombreux quand le prix est bas
        out = []
        for k, (o, h, l, c, v, tb) in enumerate(raw):
            vv = v * 40 * qty
            avg = (o + h + l + c) / 4 * scale
            buy_px = avg * (1 + 0.15 * (c - o) / max(o, 1e-12))         # V37 : les achats agressifs se font un peu plus haut quand la bougie monte
            out.append(Candle(SIM_START + k * M5, o * scale, h * scale, l * scale, c * scale, vv, tb * 40 * qty,
                              vv * avg, tb * 40 * qty * buy_px))    # V23 : volume en dollars (prix moyen dans la bougie) ; V37 : acheteurs en dollars
        self._m5[symbol] = out
        # Open Interest sur 30 jours (comme l'API Binance) : tendance + rafales de nouvelles positions + purges
        base = OI_BASE.get(symbol, 1e5)
        oi, series = base, []
        first = max(0, len(out) - 30 * 288)
        for k in range(first, len(out)):
            d = rnd.gauss(0.00002, 0.0004) * base
            if rnd.random() < 0.02:
                d += rnd.uniform(0.002, 0.009) * base
            if rnd.random() < 0.012:
                d -= 0.004 * oi
            oi = max(base * 0.3, oi + d)
            series.append((out[k].t + M5, oi))       # horodatage = fin de la bougie 5 min
        self._oi[symbol] = series

    def candles(self, symbol, interval, start_ms, end_ms):
        self._gen(symbol)
        if interval == "5m":
            data = self._m5[symbol]
        elif interval == "3m":                                   # V54 : 3 minutes = 3 bougies d'une minute
            return [k for k in resample(self.candles(symbol, "1m", start_ms - start_ms % 180_000, end_ms), 180_000) if start_ms <= k.t <= end_ms]
        elif interval == "1m":                                   # V36 : chaque bougie 5 min découpée en 5 bougies d'une minute (même plus haut, plus bas)
            out = []
            for k in self._m5[symbol]:
                if k.t + M5 <= start_ms or k.t > end_ms:
                    continue
                up = k.c >= k.o
                path = [k.o, k.l if up else k.h, (k.o + k.c) / 2, k.h if up else k.l, ((k.h if up else k.l) + k.c) / 2, k.c]
                for i in range(5):
                    a, b = path[i], path[i + 1]
                    t = k.t + i * 60_000
                    if start_ms <= t <= end_ms:
                        out.append(Candle(t, a, max(a, b), min(a, b), b, k.v / 5, k.tb / 5, k.q / 5, k.bq / 5))
            return out
        else:
            key = (symbol, interval)
            if key not in self._rs:
                self._rs[key] = resample(self._m5[symbol], INTERVAL_MS[interval])
            data = self._rs[key]
        return [k for k in data if start_ms <= k.t <= end_ms]

    def open_interest(self, symbol, period, start_ms, end_ms):
        self._gen(symbol)
        return [(t, v) for t, v in self._oi[symbol] if start_ms <= t <= end_ms]

    def open_interest_now(self, symbol):
        """V37 : le dernier relevé, prolongé jusqu'à l'instant (petite dérive déterministe)."""
        self._gen(symbol)
        t, v = self._oi[symbol][-1]
        now = self.now_ms()
        return now, v * (1 + 0.0004 * math.sin(now / 4e5))

    def spot_candles(self, symbol, interval, start_ms, end_ms):
        """V37 : spot simulé : même prix, 40 % du volume du perpétuel, acheteurs agressifs un peu différents (CVD du spot distinct)."""
        if interval in ("1w", "1M"):
            from engine.atr import resample_cal
            base = resample_cal(self.candles(symbol, "1h", start_ms - 32 * 86_400_000, end_ms), interval)
            base = [k for k in base if start_ms <= k.t <= end_ms]
        else:
            base = self.candles(symbol, interval, start_ms, end_ms)
        out = []
        for k in base:
            share = k.tb / k.v if k.v > 0 else 0.5
            r = min(0.95, max(0.05, 0.5 + 0.7 * (share - 0.5) + 0.06 * math.sin(k.t / 7.3e6)))
            v = 0.4 * k.v
            px = k.q / k.v if k.v > 0 else k.c
            out.append(Candle(k.t, k.o, k.h, k.l, k.c, v, v * r, v * px, v * r * px))
        return out

    # --- contexte derives (V2), deterministes et plausibles ---
    def _last_close(self, symbol):
        self._gen(symbol)
        return self._m5[symbol][-1].c

    def premium_index(self, symbol):
        now = self.now_ms()
        c = self._last_close(symbol)
        basis = 0.0004 * math.sin(now / 3.6e7) + 0.0001
        return {"mark": c * (1 + basis), "index": c, "funding": 0.0001 + 0.00015 * math.sin(now / 9e7),
                "next_funding": now - now % 28_800_000 + 28_800_000}

    def funding_history(self, symbol, start_ms, end_ms):
        t = start_ms - start_ms % 28_800_000 + 28_800_000
        out = []
        while t <= end_ms:
            out.append((t, 0.0001 + 0.00015 * math.sin(t / 9e7)))
            t += 28_800_000
        return out

    def long_short(self, symbol, period, start_ms, end_ms, kind="global"):
        step = INTERVAL_MS[period]
        t = start_ms - start_ms % step + step
        out = []
        while t <= end_ms:
            r = (1.6 if kind == "global" else 1.1) + 0.35 * math.sin(t / 5e7 + (0 if kind == "global" else 1.3))
            out.append((t, r, r / (1 + r)))
            t += step
        return out

    def spot_price(self, symbol):
        return self._last_close(symbol) * (1 - 0.0002)

    def last_price(self, symbol):
        return self._last_close(symbol), self.now_ms()

    def coinbase_price(self, product):
        sym = product.replace("-USD", "USDT")
        return self.spot_price(sym) * (1 + 0.0005 * math.sin(self.now_ms() / 4e7))
