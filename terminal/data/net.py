"""Réponses compressées (V71). Les bourses envoient les mêmes données environ dix fois plus légères quand on le leur demande : le carnet des
options de Deribit passe de 534 Ko à 47 Ko par lecture, et le terminal le relit toutes les cinq minutes. Un serveur qui ne sait pas
compresser répond comme avant."""
from __future__ import annotations
import gzip
import threading
import urllib.parse
import zlib

ACCEPT = {"Accept-Encoding": "gzip"}
_lock = threading.Lock()
USED: dict = {}                                                          # serveur -> [réponses, octets reçus, octets utiles] depuis le démarrage


def _count(r, got: int, useful: int) -> None:
    try:
        host = urllib.parse.urlsplit(r.geturl()).hostname or "?"
    except (AttributeError, TypeError, ValueError):
        return
    with _lock:
        u = USED.setdefault(host, [0, 0, 0])
        u[0] += 1
        u[1] += got
        u[2] += useful


def body(r, limit: int | None = None) -> bytes:
    """Contenu d'une réponse de urllib, décompressé s'il le faut ; `limit` : octets utiles au plus. Une réponse coupée en route lève
    ConnectionError, comme une connexion perdue : l'appelant réessaie."""
    raw = r.read() if limit is None else r.read(limit)
    out, h = raw, getattr(r, "headers", None)
    if raw and h is not None and "gzip" in str(h.get("Content-Encoding") or "").lower():
        try:
            out = gzip.decompress(raw) if limit is None else zlib.decompressobj(31).decompress(raw, limit)
        except (OSError, EOFError, zlib.error) as e:
            raise ConnectionError(f"réponse compressée abîmée ({type(e).__name__})") from e
    _count(r, len(raw), len(out))
    return out


def error_text(e, n: int = 200) -> str:
    """Début du message d'une erreur HTTP ; vide s'il est illisible (l'erreur elle-même reste connue par son code)."""
    try:
        return body(e).decode("utf-8", "replace")[:n]
    except (OSError, ValueError):
        return ""


def used() -> dict:
    with _lock:
        return {k: list(v) for k, v in USED.items()}
