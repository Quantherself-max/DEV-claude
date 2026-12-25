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


def together(jobs) -> None:
    """V72 : lance ces lectures en meme temps et attend la derniere. La premiere erreur, dans l'ordre donne, est rendue a l'appelant (comme si elles s'etaient
    suivies). Fils « demon » : une reponse qui traine n'empeche jamais le terminal de se fermer."""
    errs = [None] * len(jobs)

    def run(i):
        try:
            jobs[i]()
        except Exception as e:
            errs[i] = e
    others = [threading.Thread(target=run, args=(i,), name="lecture", daemon=True) for i in range(1, len(jobs))]
    for t in others:
        t.start()
    if jobs:
        run(0)
    for t in others:
        t.join()
    for e in errs:
        if e is not None:
            raise e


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
