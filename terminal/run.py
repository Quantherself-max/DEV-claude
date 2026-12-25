#!/usr/bin/env python3
"""Terminal de liquidite : lance le serveur local, l'interface web et les alertes Telegram.

  python run.py                  demarre (les reglages se font ensuite dans le terminal : bouton Reglages) ; le terminal se met a jour et redemarre
                                 tout seul quand une nouvelle version est publiee (Reglages -> Mises a jour), sans fermer cette fenetre
  python run.py --selftest       verifie Binance (et Telegram si configure)
  python run.py --telegram-chatid   affiche ton chat id (apres avoir ecrit un message a ton bot)
  python run.py --telegram-test  envoie un message de test
"""
from __future__ import annotations
import argparse
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if sys.version_info < (3, 9):                                       # V34.2 : message clair au lieu d'une erreur illisible
    print(f"Ce Python est trop ancien ({sys.version.split()[0]}) : le terminal demande Python 3.9 ou plus recent (https://www.python.org/downloads/).")
    sys.exit(1)


def mac_certificates() -> None:
    """V34.2 : le Python de python.org sur Mac n'a pas de certificats tant que « Install Certificates.command » n'a pas ete lance : toutes les
    connexions securisees (Binance, Telegram...) echouent alors. Dans ce cas, on reprend les certificats racine du trousseau du Mac."""
    if sys.platform != "darwin" or os.environ.get("SSL_CERT_FILE"):
        return
    import ssl
    vp = ssl.get_default_verify_paths()
    if (vp.cafile and os.path.isfile(vp.cafile)) or (vp.capath and os.path.isdir(vp.capath) and os.listdir(vp.capath)):
        return
    try:
        pem = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p", "/System/Library/Keychains/SystemRootCertificates.keychain"],
                             capture_output=True, text=True, timeout=30).stdout
        if "BEGIN CERTIFICATE" not in pem:
            return
        out = Path.home() / ".liq-terminal-certificats.pem"
        out.write_text(pem, encoding="utf-8")
        os.environ["SSL_CERT_FILE"] = str(out)                      # lu par chaque connexion securisee (et par le processus relance)
        print("Certificats de securite repris du trousseau du Mac (Python sans certificats installes).")
    except Exception as e:                                         # pas bloquant : le terminal s'ouvre, seules les donnees en ligne manqueront
        print(f"Certificats de securite introuvables ({e}) : lance « Install Certificates.command » du dossier Python dans Applications.")
# les modules du terminal sont importes plus bas, dans le processus qui fait tourner le terminal : le processus de relance (supervise) ne depend que
# d'updater.py, si bien qu'une version cassee ne peut pas l'empecher de remettre la precedente en place


def selftest(cfg) -> int:
    from alerts.notifier import TelegramNotifier
    from data.binance import BinanceSource
    bad = 0
    print("== Binance ==")
    for name, ok, detail in BinanceSource().selftest(cfg.symbols[0]):
        print(("  OK  " if ok else "  KO  ") + f"{name} : {detail}")
        bad += not ok and "optionnel" not in detail
    print("== Telegram ==")
    if cfg.telegram_on:
        ok, detail = TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base).send("✅ Test du terminal : Telegram fonctionne.")
        print(("  OK  " if ok else "  KO  ") + f"message de test : {detail}")
        bad += not ok
    else:
        print("  --  non configure : bouton Reglages dans le terminal (ou TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID dans .env)")
    return 1 if bad else 0


PORT_BUSY = 4                                                        # code de sortie : le port est deja pris par un autre terminal


def port_busy(port: int, no_browser: bool) -> int:
    """Le port est deja pris. Si c'est une AUTRE version du terminal (plus ancienne, ou lancee depuis un autre dossier), on le dit clairement :
    sinon on ouvrirait la page d'un ancien programme (nouvelles pages, ancien moteur : vues en « HTTP 404 »)."""
    import json
    import urllib.request
    from server import API_LEVEL, VERSION
    url = f"http://127.0.0.1:{port}/"
    try:
        with urllib.request.urlopen(url + "api/health", timeout=4) as r:
            info = json.loads(r.read())
    except Exception:
        info = None
    other_dir = bool(info and info.get("root")) and os.path.normcase(str(info["root"])) != os.path.normcase(str(HERE))
    print("=" * 64)
    if info is None:
        print(f"  Le port {port} est deja utilise par un autre programme (ou un terminal qui ne repond pas).")
        print("  Ferme l'autre fenetre du terminal (ou change TERMINAL_PORT dans .env), puis relance ce fichier.")
    elif (info.get("api") or 0) < API_LEVEL or other_dir:
        print(f"  Une AUTRE version du terminal tourne deja sur le port {port}"
              f" ({'version ' + str(info['version']) if info.get('version') else 'ancienne version'}"
              f"{', lancee depuis un autre dossier : ' + str(info['root']) if other_dir else ''}) ; celle-ci est la version {VERSION}.")
        print("  1. Ferme la fenetre noire « Liq Terminal » deja ouverte (ou Ctrl+C dedans).")
        print("  2. Relance ce fichier : la page s'ouvrira sur la bonne version.")
    else:
        print(f"  Le terminal tourne deja : ouverture de la page {url}")
        if not no_browser:
            webbrowser.open(url)
    print("=" * 64)
    return PORT_BUSY


CRASH_MIN, CRASH_MAX = 60, 3                                         # relance apres une panne : si le terminal a tenu 60 s, et trois fois par heure au plus


ASKED = {0, -1, -2, -15, 3221225786, -1073741510}                    # arrets demandes (fenetre fermee, Ctrl+C, arret du systeme) : jamais relances


def crash_trace(folder) -> None:
    """V74 : si Python lui-meme tombe (panne qui ne laisse aucun message), l'endroit exact est note dans data_local/panne.log."""
    import faulthandler
    try:
        p = Path(folder) / "panne.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        f = open(p, "a" if p.exists() and p.stat().st_size < 200_000 else "w", encoding="utf-8")
        f.write(f"-- demarrage le {time.strftime('%d/%m/%Y a %H:%M')}, Python {sys.version.split()[0]}, {sys.platform}\n")
        f.flush()
        faulthandler.enable(f, all_threads=True)
        crash_trace.file = f                                         # garde ouvert : ecrit au moment de la panne
    except (OSError, ValueError, RuntimeError):
        pass


def supervise(argv: list) -> int:
    """Lance le terminal dans un processus enfant et le relance quand il le demande (mise a jour installee). Si une version tout juste installee
    s'arrete en erreur, la version precedente est remise en place puis relancee. V74 : s'il tombe en panne apres avoir tourne, il est relance aussi
    (trois fois par heure au plus) : la nuit, un arret ne fait plus perdre les idees, les nouvelles et les zones."""
    from updater import RESTART_CODE, Updater
    env = dict(os.environ)
    env.setdefault("MALLOC_ARENA_MAX", "1")                          # V72 : Linux (serveur, Raspberry Pi) : une seule réserve de mémoire, 100 Mo de moins ; sans effet sous Windows et Mac
    fell: list = []
    while True:
        t0 = time.time()
        p = subprocess.Popen([sys.executable, str(HERE / "run.py"), "--child", *argv], env=env)
        try:
            code = p.wait()
        except KeyboardInterrupt:
            try:
                p.wait(timeout=20)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                p.kill()
            return 0
        env["LIQ_NO_BROWSER"] = "1"                                  # la page deja ouverte se recharge toute seule
        env["LIQ_RESTART"] = "1"                                     # pas de message « Terminal demarre » sur Telegram a chaque relance
        if code == RESTART_CODE:
            print("\n== Nouvelle version installée : redémarrage du terminal (la page du navigateur se recharge toute seule) ==\n", flush=True)
            continue
        if code == PORT_BUSY:                                        # un autre terminal occupe deja le port : rien a remettre en place
            return code
        u = Updater(HERE)
        if code != 0 and u.state().get("pendingVerify") and u.rollback():
            print(f"\n== La nouvelle version s'est arrêtée en erreur après {time.time() - t0:.0f} s : retour automatique à la version précédente ==\n", flush=True)
            continue
        now = time.time()
        fell = [t for t in fell if now - t < 3600]
        if code not in ASKED and now - t0 >= CRASH_MIN and len(fell) < CRASH_MAX:
            fell.append(now)
            print(f"\n== Le terminal est tombé en panne (code {code}) à {time.strftime('%H:%M')} : il redémarre tout seul. Détails : data_local/panne.log ==\n", flush=True)
            continue
        return code


def main() -> int:
    for stream in (sys.stdout, sys.stderr):          # console Windows : pas de plantage sur un emoji
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--telegram-chatid", action="store_true")
    ap.add_argument("--telegram-test", action="store_true")
    ap.add_argument("--source", choices=("simulated", "binance") if os.environ.get("LIQ_TEST_DOUBLES") == "1" else ("binance",),
                    help=argparse.SUPPRESS)                          # V45 : donnees reelles uniquement (« simulated » : tests automatiques)
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-supervisor", action="store_true", help="sans relance automatique (ni mise a jour automatique)")
    a = ap.parse_args()
    mac_certificates()
    if not (a.child or a.no_supervisor or a.selftest or a.telegram_chatid or a.telegram_test):
        return supervise([x for x in sys.argv[1:] if x != "--child"])
    if os.environ.get("LIQ_NO_BROWSER"):
        a.no_browser = True
    from alerts.notifier import TelegramNotifier
    from config import ROOT, load_config, migrate_env
    from server import App, serve
    cfg = load_config()
    if migrate_env(ROOT / ".env", cfg.data_dir):
        cfg = load_config()                                         # V13.1 : retour une seule fois a « achats et ventes »
    if a.source:
        cfg.source = a.source
    if a.port:
        cfg.port = a.port
    if a.selftest:
        return selftest(cfg)
    if a.telegram_chatid or a.telegram_test:
        if not cfg.telegram_token:
            print("TELEGRAM_BOT_TOKEN manquant (bouton Reglages dans le terminal, ou fichier .env)")
            return 1
        tn = TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base)
        if a.telegram_chatid:
            ids = tn.find_chat_ids()
            print("Conversations vues par ton bot :", ids or "aucune : ecris d'abord un message a ton bot dans Telegram, puis relance")
            return 0
        print(tn.send("✅ Test du terminal : Telegram fonctionne."))
        return 0

    if a.child:
        crash_trace(cfg.data_dir)
    app = App(cfg, updates=a.child)
    try:
        httpd = serve(app)
    except OSError:
        return port_busy(cfg.port, a.no_browser)
    url = f"http://127.0.0.1:{cfg.port}/"
    print("=" * 64)
    print(f"  Terminal ouvert dans ton navigateur : {url}")
    print(f"  Source : {'donnees de TEST (fabriquees)' if cfg.source == 'simulated' else 'donnees reelles (Binance et sources publiques)'}"
          f" | alertes : {'Telegram' if cfg.telegram_on else 'console seulement'}")
    print("  Reglages (donnees reelles, Telegram) : bouton  Reglages  en haut a droite du terminal.")
    print("  Pour arreter : ferme cette fenetre (ou Ctrl+C).")
    print("=" * 64)
    app.httpd = httpd
    app.start_background()
    app.start_code_watch()                                           # nouvelle version copiee dans le dossier : redemarrage (ou bandeau)
    threading.Thread(target=app.refresh_loop, daemon=True).start()
    threading.Thread(target=app.ideas_loop, name="idees", daemon=True).start()     # V72 : les idées partent sans attendre la fin des gros calculs
    if a.child:
        app.start_updates()                                          # verification des nouvelles versions (Reglages -> Mises a jour)
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nArret.")
    finally:
        # V49 : l'adresse du terminal est liberee AVANT l'arret des taches de fond. Avant, si une tache tardait a s'arreter, le port restait
        # ouvert sans personne pour repondre : la page attendait sans fin (« chargement… ») et la nouvelle version ne pouvait pas demarrer.
        httpd.server_close()
        stop_within(app.shutdown, SHUTDOWN_S)
    if app.restart_requested:
        from updater import RESTART_CODE
        return RESTART_CODE
    return 0


SHUTDOWN_S = 20.0             # V49 : temps laisse aux taches de fond pour s'arreter (sauvegarde du jour en cours comprise)


def stop_within(fn, seconds: float) -> bool:
    """Lance fn dans un fil et ne l'attend pas plus de `seconds` secondes. Vrai si elle a fini a temps."""
    t = threading.Thread(target=fn, name="arret", daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        print(f"\n== L'arrêt des tâches de fond dépasse {seconds:.0f} s : fermeture forcée ==\n", flush=True)
        return False
    return True


if __name__ == "__main__":
    code = main()
    if "--child" in sys.argv:
        # V49 : le processus du terminal se termine pour de bon, meme si un fil ou un telechargement ne s'est pas arrete : sinon le
        # superviseur l'attendrait sans fin et la nouvelle version ne serait jamais lancee.
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except (OSError, ValueError):
                pass
        os._exit(code or 0)
    sys.exit(code)
