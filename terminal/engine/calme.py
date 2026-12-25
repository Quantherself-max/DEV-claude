"""V72 : la page d'abord. Python ne mène qu'un calcul à la fois. Dans la minute qui suit l'ouverture, six gros calculs de fond tournaient ensemble (trois
cartes de liquidation, trois jeux de statistiques, sans compter les archives) et la page n'avait plus qu'un septième du processeur : jusqu'à sept
secondes pour changer de paire sur le banc d'essai, contre moins d'une seconde au calme. Désormais un seul gros calcul à la fois (`tour`), et il
s'écarte un instant quand une demande de la page est en route (`souffle`)."""
from __future__ import annotations

import threading
import time

tour = threading.RLock()                                             # « with calme.tour: » autour d'un gros calcul de fond : chacun son tour


class Page:
    """Les demandes de la page en route : « with calme.page: » autour de chaque réponse (server.py)."""

    def __init__(self):
        self.lock, self.n = threading.Lock(), 0

    def __enter__(self):
        with self.lock:
            self.n += 1
        return self

    def __exit__(self, *exc):
        with self.lock:
            self.n -= 1
        return False


page = Page()


def souffle(most: float = 0.05, sleep=time.sleep, now=time.monotonic) -> None:
    """À appeler toutes les dix millisecondes environ dans un gros calcul : laisse passer la page, `most` secondes au plus à chaque fois (une demande qui
    attend le réseau ralentit donc le calcul, sans jamais l'arrêter)."""
    if page.n:
        end = now() + most
        while page.n and now() < end:
            sleep(0.004)
