"""V70 : écrire un fichier d'un seul coup. Le texte part dans un fichier voisin, qui prend ensuite la place de l'ancien : une coupure de
courant, une mise à jour ou un arrêt du terminal pendant l'écriture laisse l'ancien fichier intact. Avant, plusieurs fichiers de réglages et
d'historique étaient réécrits sur place : coupés au mauvais moment, ils devenaient illisibles et leur contenu était perdu."""
from __future__ import annotations
import os
import threading
from pathlib import Path


def write_text(path, text: str, mode: int | None = None) -> None:
    """Remplace le contenu de `path` (créé au besoin, dossier compris). `mode` : droits du fichier (0o600 pour des secrets). Lève OSError
    si l'écriture est impossible : l'ancien fichier est alors toujours là."""
    p = Path(os.path.realpath(path))                                 # un raccourci (lien) reste un raccourci
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        if mode is not None:
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        os.replace(tmp, p)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
