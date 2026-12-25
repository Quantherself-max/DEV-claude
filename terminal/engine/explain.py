"""Heure de Paris, sans base de fuseaux : règle européenne de l'heure d'été (dernier dimanche de mars, dernier dimanche d'octobre, à 1 h UTC)."""
from __future__ import annotations
import calendar
from datetime import datetime, timezone


def _last_sunday(y: int, m: int) -> int:
    d = calendar.monthrange(y, m)[1]
    while calendar.weekday(y, m, d) != 6:
        d -= 1
    return d


def paris_offset_h(ms: int) -> int:
    """+2 en heure d'ete (du dernier dimanche de mars 01:00 UTC au dernier dimanche d'octobre 01:00 UTC), +1 sinon."""
    d = datetime.fromtimestamp(ms / 1000, timezone.utc)
    start = datetime(d.year, 3, _last_sunday(d.year, 3), 1, tzinfo=timezone.utc)
    end = datetime(d.year, 10, _last_sunday(d.year, 10), 1, tzinfo=timezone.utc)
    return 2 if start <= d < end else 1


def paris(ms: int, with_day: bool = True) -> str:
    d = datetime.fromtimestamp(ms / 1000 + paris_offset_h(ms) * 3600, timezone.utc)
    return d.strftime("%d/%m %Hh%M" if with_day else "%Hh%M")
