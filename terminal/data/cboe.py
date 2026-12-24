"""Options sur l'ETF Bitcoin de BlackRock, IBIT (V71) : à peu près autant de paris ouverts que sur Deribit, mais ailleurs, à New York. Source : la page publique
de cotations de la bourse d'options Cboe (cdn.cboe.com), sans clé, en différé de 15 minutes.

Un strike d'IBIT est en dollars par part de l'ETF. On le traduit en prix du Bitcoin avec le rapport entre les deux au MÊME instant : le dernier
échange de l'ETF et le Bitcoin à cette seconde (pas le Bitcoin d'aujourd'hui, l'ETF étant fermé la nuit et le week-end). 1 contrat = 100 parts.

Ce que cette source ne dit pas : le sens des échanges. On sait donc OÙ sont les gros paris, pas qui les a achetés ; la page n'en tire aucun
sens. L'intérêt ouvert est celui de la veille au soir (la règle du marché américain)."""
from __future__ import annotations
import calendar
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .base import DataError
from .fed import us_summer
from .files import write_text

URL, PATH = "https://cdn.cboe.com", "/api/global/delayed_quotes/options/IBIT.json"
OSI = re.compile(r"^([A-Z]+)(\d{2})(\d{2})(\d{2})([CP])(\d{8})$")
DAY, HOUR = 86_400_000, 3_600_000
SHARES = 100.0
RATIO = (0.0003, 0.0012)                                                 # bitcoins par part de l'ETF : 0,00057 environ en 2026


def ny_ms(y: int, m: int, d: int, h: int, mi: int = 0, s: int = 0) -> int:
    """Heure de New York -> ms UTC."""
    return (calendar.timegm((y, m, d, h, mi, s)) + (4 if us_summer(y, m, d) else 5) * 3600) * 1000


def session(now_ms: int) -> tuple:
    """(marché américain ouvert, dernière clôture passée) ; les jours fériés ne sont pas connus : une lecture de trop ces jours-là."""
    n = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
    ny = n - timedelta(hours=4 if us_summer(n.year, n.month, n.day) else 5)
    a, b = ny_ms(ny.year, ny.month, ny.day, 9, 30), ny_ms(ny.year, ny.month, ny.day, 16)
    on = ny.weekday() < 5 and a <= now_ms <= b
    d = ny.replace(tzinfo=None)
    while True:
        close = ny_ms(d.year, d.month, d.day, 16)
        if d.weekday() < 5 and close <= now_ms:
            return on, close
        d -= timedelta(days=1)


def parse(doc: dict, price_at) -> dict:
    """Réponse de Cboe -> {t, px, ratio, rows: [[prix du Bitcoin visé, 'C' / 'P', échéance ms, intérêt ouvert, volume du jour (en bitcoins), volatilité]]}.
    price_at(ms) : prix du Bitcoin à cette heure."""
    d = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(d, dict) or not isinstance(d.get("options"), list) or not d["options"]:
        raise DataError("options IBIT : réponse inattendue")
    px = float(d.get("current_price") or d.get("close") or 0)
    when = re.match(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)", str(d.get("last_trade_time") or ""))
    if px <= 0 or not when:
        raise DataError("options IBIT : prix de l'ETF absent")
    t = ny_ms(*(int(x) for x in when.groups()))
    btc = price_at(t)
    if not btc:
        raise DataError("options IBIT : prix du Bitcoin inconnu à l'heure de la cotation")
    ratio = px / btc
    if not RATIO[0] < ratio < RATIO[1]:
        raise DataError(f"options IBIT : rapport avec le Bitcoin invraisemblable ({ratio:.6f})")
    rows = []
    for o in d["options"]:
        m = OSI.match(str(o.get("option") or ""))
        if not m or m.group(1) != "IBIT":
            continue
        exp = ny_ms(2000 + int(m.group(2)), int(m.group(3)), int(m.group(4)), 16)
        k, oi, vol, iv = int(m.group(6)) / 1000.0, float(o.get("open_interest") or 0), float(o.get("volume") or 0), float(o.get("iv") or 0)
        if exp <= t or k <= 0 or (oi <= 0 and vol <= 0):
            continue
        rows.append([round(k / ratio, 1), m.group(5), exp, round(oi * SHARES * ratio, 4), round(vol * SHARES * ratio, 4), round(iv, 4)])
    if not rows:
        raise DataError("options IBIT : aucune option exploitable")
    return {"t": t, "px": px, "ratio": ratio, "btc": btc, "rows": rows}


class Ibit:
    def __init__(self, folder, price_at, http=None, now=time.time):
        from ingest.core import HttpClient
        self.path, self.price_at, self.now = Path(folder) / "options" / "ibit.json", price_at, now
        self.http = http or HttpClient("Cboe", URL, rate=0.5, burst=2.0, timeout=40.0, retries=2)
        self.data, self.read_t, self.error = None, 0, None
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.data, self.read_t = d["data"], int(d["read"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def due(self, now_ms: int, watched: bool) -> bool:
        """Une lecture pèse quelques centaines de Ko : toutes les 15 minutes quand la page est ouverte et New York aussi ; sinon une fois après chaque
        clôture."""
        on, close = session(now_ms)
        if self.read_t < close + 20 * 60_000 <= now_ms:
            return True
        return watched and on and now_ms - self.read_t >= 15 * 60_000

    def refresh(self, now_ms: int) -> None:
        try:
            self.data = parse(self.http.get(PATH, floats=True), self.price_at)
            self.read_t, self.error = now_ms, None
        except DataError as e:
            self.error = str(e)[:160]
            raise
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.path, json.dumps({"read": self.read_t, "data": self.data}, separators=(",", ":")))

    def rows(self, now_ms: int) -> list:
        """Options encore vivantes."""
        return [r for r in (self.data or {}).get("rows", []) if r[2] > now_ms]
