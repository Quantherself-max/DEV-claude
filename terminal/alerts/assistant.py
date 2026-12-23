"""Discussion avec Claude (V12) : pose une question sur Telegram ou dans le terminal (« pourquoi le BTC a perdu 2 % ? »), l'assistant rassemble tout ce que
le terminal sait a cet instant (prix, mouvements recents et ce qui les accompagne, interet ouvert, flux, liquidations reelles, financement, squeeze, options,
macro, autres marches, ou est l'argent...) et Claude repond en s'appuyant sur ces donnees, plus une recherche web d'actualites si besoin.

  - cle API Anthropic (console.anthropic.com, payante a l'usage, distincte de l'abonnement Claude) gardee dans .env ; budget mensuel plafonne ;
  - module officiel `anthropic` (installe a la demande par le terminal : python -m pip install anthropic) ;
  - Telegram : SEULS les messages de TON chat id sont lus ; les autres sont ignores.
Le contexte est construit localement : aucune donnee n'est envoyee ailleurs qu'a l'API de Claude au moment d'une question."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from data.files import write_text
from engine import explain as ex

# modele -> (nom, $ par million de jetons en entree, en sortie, lecture du cache)
MODELS = {"claude-opus-5-5": ("Claude Opus 5.5", 4.0, 20.0, 0.20), "claude-sonnet-5-5": ("Claude Sonnet 5.5", 2.0, 10.0, 0.10),
          "claude-haiku-4-5": ("Claude Haiku 4.5", 1.0, 5.0, 0.10)}
DEFAULT_MODEL = "claude-opus-5-5"
WEB_SEARCH_USD = 0.01                 # 10 $ les 1000 recherches
HISTORY_TURNS = 6                     # echanges gardes pour la suite de la conversation
MAX_CONTINUE = 3
WAIT_S = 600.0                        # V70 : attente au plus d'une réponse (avant : 3 minutes ; une longue recherche web était coupée, renvoyée deux fois et facturée trois)
MAX_TOOL_ROUNDS = 6                   # V52 : tours d'outils au plus par question (chaque tour peut lire plusieurs parties en parallele)

SYSTEM = """Tu es l'assistant du terminal de trading de l'utilisateur (« Liq Terminal »). Il trade surtout SOL et BTC avec levier ; il lit le volume profile, le CVD, les VWAP et VWAP ancrés, la liquidité (poches de liquidation), et relie le marché à la macro, à la géopolitique et aux flux institutionnels. Il cherche l'argent partout où il se trouve.

Comment répondre :
- En français, en le tutoyant, comme dans une discussion Telegram : d'abord la réponse en 2 à 4 phrases, puis le détail utile s'il en faut. Texte brut lisible sur un téléphone : pas de tableau, pas de titre, des puces « • » si besoin.
- Pas d'abréviation sans l'écrire en toutes lettres la première fois (par exemple « intérêt ouvert (Open Interest) »).
- Appuie-toi d'abord sur les données du terminal jointes au message (horodatées en heure de Paris) et cite les chiffres. N'invente jamais un chiffre : si une donnée manque, dis-le.
- Pour expliquer un mouvement de prix : donne la chronologie, puis sépare ce qui est MESURÉ (liquidations, intérêt ouvert, flux d'ordres, annonces, autres marchés au même moment) de ce qui est une HYPOTHÈSE. Si les données du terminal ne suffisent pas, cherche l'actualité du moment sur le web (annonces, géopolitique, ETF, déclarations, piratages, gros transferts) et donne tes sources.
- Niveaux de preuve du terminal : rien n'est « validé » aujourd'hui. Les idées de trade (divergences journalières) sont « prometteuses » : elles gagnent dans leur backtest, mais pas assez nettement pour écarter la chance. La tendance de fond (moyennes 50 et 200 jours) avait un avantage modeste sur tout l'historique du bitcoin, qui n'est plus démontré depuis 2022, et aucun sur SOL. Le reste (financement, intérêt ouvert, flux, squeezes, options, macro) est du contexte sans avantage démontré. Ne présente jamais un indicateur non prouvé comme prédictif.
- Si on te demande quoi faire : des scénarios avec leurs niveaux d'invalidation et ce qui ferait changer d'avis, le risque du levier en une phrase, sans moraliser. Ce n'est pas un conseil financier et tu ne passes aucun ordre."""

# V52 : ajouté au système quand l'assistant a les outils du terminal (alerts/terminaltools.py). Texte FIXE : il reste en cache d'une
# question à l'autre.
SYSTEM_TOOLS = """

Outils du terminal :
- Tu as des outils qui lisent les données du terminal À L'INSTANT : niveaux et zones, bougies avec delta et intérêt ouvert, profils de volume (du jour à tout l'historique), TPO, onglet Quant (CVD exact, comptant contre perpétuels, régime, carnet), options BTC et baleines, liquidations réelles et carte estimée, flux par taille d'ordre, idées de trade, macro, divergences, stratégie et régime, gamma, et le contrôle des données (sources à jour, chiffres recoupés).
- Le résumé joint au message ne donne que l'essentiel. Dès que la question porte sur un niveau, un flux, un chiffre précis ou une partie du terminal, appelle les outils utiles au lieu de deviner ; plusieurs à la fois si besoin, en restant sobre (deux à quatre appels suffisent d'habitude).
- La paire et l'unité de temps que l'utilisateur regarde sont indiquées : prends-les par défaut s'il n'en nomme pas.
- Un outil qui renvoie « erreur » : dis que cette donnée manque, n'invente rien. Cite les chiffres avec leur unité et leur heure (heure de Paris)."""

WEEK_PROMPT = """Écris le commentaire macro de la semaine à partir du bilan chiffré joint (chiffres officiels américains, réactions mesurées des marchés, lecture du terminal).
La « vision de la semaine » du terminal est en tête du bilan (régime de croissance et d'inflation, surprises face au consensus, ce que le marché anticipe pour la Fed, estimation du terminal pour chaque annonce à venir) : discute-la, confirme-la ou nuance-la avec ce que tu trouves.
Cherche sur le web ce qui manque au bilan : communiqué, compte rendu ou discours de la Fed ; chiffres publiés hors des États-Unis (zone euro, Chine, Japon, Royaume-Uni) ; géopolitique (conflits, sanctions, droits de douane, élections) ; flux des fonds indiciels cotés (ETF) sur le bitcoin et l'ether ; annonces réglementaires et mouvements institutionnels marquants.
Plan, en texte brut lisible sur un téléphone :
1. L'essentiel de la semaine en trois phrases.
2. Les rapports et chiffres marquants, avec ce qu'ils disent.
3. Géopolitique et institutionnels.
4. Ce que cela engendre : dollar, taux, liquidité, puis bitcoin et solana (scénarios, jamais de certitude).
5. La semaine prochaine : quoi surveiller et pourquoi.
Ne contredis pas les chiffres du bilan ; si une source donne un autre chiffre, signale l'écart. Cite tes sources."""

MONTH_PROMPT = """Écris l'analyse macro du mois à partir de l'analyse chiffrée jointe (chiffres officiels américains, projections de la Fed et du FMI, ce que le marché anticipe, communiqué de la Fed et ce qui y a changé, vision à moyen terme et scénarios du terminal).
Cherche sur le web ce qui manque :
- les rapports et perspectives publiés récemment par les grandes banques (par exemple Goldman Sachs, JPMorgan, Morgan Stanley, Bank of America, Citi, UBS, Deutsche Bank, BNP Paribas, Barclays) : leur scénario pour la Fed (nombre et calendrier des baisses), la croissance, l'inflation, le taux à 10 ans, le dollar, les actions, et ce qu'elles disent du bitcoin et des cryptos ;
- la discussion au sein de la Fed : compte rendu de la dernière réunion, discours récents des membres (qui veut baisser vite, qui freine, et pourquoi), désaccords ;
- les projections à prendre en compte : consensus des économistes, FMI, OCDE, et ce que le marché anticipe.
Plan, en texte brut lisible sur un téléphone :
1. L'essentiel du mois en cinq phrases.
2. La Fed : décision, discussion interne, ce qui a changé, ce qu'elle prépare.
3. Ce que disent les banques : accords, désaccords, avec leurs chiffres.
4. Vision à moyen terme (3 à 12 mois) : croissance, inflation, taux, dollar, liquidité.
5. Ce que cela engendre pour le bitcoin et solana : scénarios avec leurs déclencheurs, jamais de certitude.
6. Les dates clés du mois prochain.
Termine par un tableau entre les balises <banques> et </banques>, une ligne par banque trouvée (au moins trois si possible), champs séparés par « | » dans cet ordre :
banque | date du rapport (AAAA-MM-JJ) | baisses de taux de la Fed attendues d'ici 12 mois | taux de la Fed visé fin de l'année prochaine | taux à 10 ans visé en fin d'année | probabilité de récession à 12 mois | objectif du S&P 500 | vue sur le dollar | vue sur le bitcoin ou les cryptos | adresse de la source
Mets « ? » quand une information n'est pas publiée : n'invente aucun chiffre. Ne contredis pas les chiffres de l'analyse jointe ; si une source donne un autre chiffre, signale l'écart. Cite tes sources."""

HELP = ("Pose-moi n'importe quelle question sur le marché ou sur les analyses du terminal, par exemple :\n"
        "• pourquoi le BTC a perdu 2 % cet après-midi ?\n• les shorts s'accumulent sur SOL ?\n• qu'est-ce qui arrive cette semaine en macro ?\n\n"
        "Commandes : /etat (le terminal en bref), /idees (idées en cours), /reset (nouvelle conversation), /cout (dépense du mois), /aide.")
# V25 : sans cle API Claude, le bot repond quand meme (il est bien relie au terminal) ; seule la discussion libre demande la cle
HELP_NOKEY = ("Je suis bien relié à ton terminal : c'est ici que tu reçois les idées de trade (et leur suivi : ordre exécuté, objectifs, stop).\n\n"
              "Commandes : /etat (le terminal en bref), /idees (idées en cours), /aide.\n\n"
              "Pour me poser des questions libres (« pourquoi le BTC baisse ? »), ajoute une clé API Claude dans le terminal : Réglages → Discussion Claude.")
NO_KEY = ("Message bien reçu, le bot fonctionne. Pour discuter librement avec moi, il faut une clé API Claude (dans le terminal : Réglages → Discussion Claude). "
          "Sans clé : /etat (le terminal en bref) et /idees (idées en cours).")
STRANGER = ("Ce bot est privé : il ne répond qu'au chat id enregistré dans le terminal.\n"
            "Ton chat id est : {chat}\nSi ce bot est le tien, copie ce nombre dans le terminal : Réglages → Telegram → chat id, puis Enregistrer.")


RETRIES = 2                           # nouveaux essais quand le service est surchargé ou la connexion coupée


def send(anthropic, fn, pause: float = 1.0):
    """V70 : un envoi à Claude, et deux nouveaux essais après une coupure ou une surcharge, mais JAMAIS après une attente trop longue : la
    question est partie, Claude y travaille et elle est facturée (le module officiel la renvoyait alors deux fois)."""
    late = getattr(anthropic, "APITimeoutError", None)
    for k in range(RETRIES + 1):
        try:
            return fn()
        except (anthropic.APIConnectionError, anthropic.APIStatusError) as e:
            code = getattr(e, "status_code", None)
            again = code is None or code in (408, 409, 429) or code >= 500
            if k == RETRIES or not again or (late and isinstance(e, late)):
                raise
            try:
                wait = float(e.response.headers.get("retry-after"))
            except (AttributeError, TypeError, ValueError):
                wait = pause * 2 ** k
            time.sleep(max(0.0, min(30.0, wait)))


def sdk():
    """Le module officiel `anthropic`, ou None s'il n'est pas installe."""
    try:
        import anthropic
        return anthropic
    except ImportError:
        return None


def install_sdk(timeout: float = 300.0) -> tuple:
    """python -m pip install anthropic (puis --user si l'installation globale est refusee). Renvoie (ok, message)."""
    if sdk():
        return True, "déjà installé"
    last = ""
    for extra in ([], ["--user"]):
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", "anthropic", *extra],
                               capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, f"pip indisponible ({type(e).__name__})"
        if r.returncode == 0:
            import importlib
            import site
            try:
                site.addsitedir(site.getusersitepackages())             # dossier utilisateur cree pendant l'installation
            except Exception:
                pass
            importlib.invalidate_caches()
            return (True, "installé") if sdk() else (False, "installé : relance le terminal pour l'utiliser")
        last = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        last = last[0][:200]
    return False, f"échec de l'installation : {last}"


def split_text(text: str, n: int = 3900) -> list:
    """Coupe un long texte en messages Telegram (4096 caracteres au plus), de preference sur un saut de ligne."""
    out = []
    while len(text) > n:
        cut = text.rfind("\n", 0, n)
        cut = cut if cut > n // 2 else n
        out.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return out + ([text] if text else [])


# ======================================================================== contexte : tout ce que sait le terminal
def _pct(a, b):
    return (a / b - 1.0) * 100.0 if a and b else None


def _price_ago(candles, now, hours):
    t = now - hours * ex.HOUR
    prev = [k for k in candles if k.t <= t]
    return prev[-1].c if prev else None


def build_context(svc, now: int) -> str:
    """Texte (en francais) avec l'etat du marche pour chaque paire suivie, les mouvements recents et leurs faits, la macro et les autres marches."""
    lines = [f"Données du terminal au {ex.paris(now)} (heure de Paris).", ""]
    snap = svc.ext.snapshot() if svc.ext else {}
    cal = snap.get("calendar") or {}
    events = [{"t": e["t"], "label": f"{e.get('title', '?')} ({e.get('country', '')})", "impact": e.get("impact", 0)} for e in cal.values() if e.get("t")]
    cross5 = snap.get("cross5") or {}
    feed = getattr(svc, "feed", None)
    first_an = None
    for sym, m in svc.markets.items():
        if not m.ready:
            lines.append(f"{sym} : données en cours de chargement.")
            continue
        try:
            lec = svc.lecture(sym)
            an = svc.analysis(sym)
        except Exception as e:
            lines.append(f"{sym} : indisponible ({type(e).__name__}).")
            continue
        first_an = first_an or an
        h = lec.get("head") or {}
        c5 = list(m.store.m5)
        price = h.get("price")
        chg = [f"{lab} {ex.f(_pct(price, _price_ago(c5, now, hr)), 2, True)} %" for lab, hr in (("1 h", 1), ("4 h", 4), ("24 h", 24), ("7 j", 168))]
        lines.append(f"=== {sym} : {ex.f(price, 2)} ({', '.join(chg)}) ; amplitude moyenne d'une bougie d'une heure : {ex.f(an.get('atrPct'), 2)} %")
        tr = h.get("trend")
        if tr:
            lines.append(f"Tendance de fond (contexte : pas d'avantage démontré depuis 2022) : {tr['label']} ; cours {ex.f(tr['distFast'], 1, True)} % face à la moyenne 50 jours, {ex.f(tr['distSlow'], 1, True)} % face à la moyenne 200 jours.")
        bi = h.get("bias")
        if bi:
            lines.append(f"Biais statistique : {bi['label']}" + (" (validé)" if bi.get("validated") else " (non validé : ne bat pas le hasard, ignoré)") + ".")
        idea = lec.get("idea") or {}
        if idea.get("side"):
            lines.append(f"Idée de trade du terminal : {'achat' if idea['side'] == 'long' else 'vente'}, qualité {ex.f(idea.get('score'), 0)}/100, entrée {ex.f(idea.get('entry'), 2)}, stop {ex.f(idea.get('stop'), 2)}, objectif {ex.f(idea.get('tp1'), 2)}"
                         + ("" if idea.get("eligible") else " (non envoyée)") + ".")
        w = lec.get("watch") or {}
        lv = [f"au-dessus {ex.f(l['mid'], 2)} ({ex.f(l.get('distAtr'), 1)} fois l'amplitude horaire)" for l in w.get("up", [])] + \
             [f"en dessous {ex.f(l['mid'], 2)} ({ex.f(l.get('distAtr'), 1)} fois l'amplitude horaire)" for l in w.get("dn", [])]
        if lv:
            lines.append("Niveaux importants proches : " + " ; ".join(lv) + ".")
        for c in lec.get("chips", []):
            lines.append(f"- {c['title']} [{c.get('evidence', 'contexte')}] : {c['value']}" + (f" — {c['note']}" if c.get("note") else ""))
        sq = lec.get("squeeze")
        if sq:
            v = sq.get("values") or {}
            lines.append(f"- Flux et squeeze [{sq.get('evidence')}] : {sq['label']} — {sq['text']} (prix {ex.f((v.get('ret24') or 0) * 100, 2, True)} % en 24 h, "
                         f"intérêt ouvert {ex.f((v['oi24'] * 100) if v.get('oi24') is not None else None, 1, True)} % en 24 h, acheteurs agressifs {ex.f(50 * (1 + v['imb24']) if v.get('imb24') is not None else None, 0)} % du volume ; {sq.get('evidenceNote', '')})")
        liqs = feed.recent_liqs(sym, now - 26 * ex.HOUR) if feed else []
        oi_t, oi_v = list(m.store.oi_t), list(m.store.oi_v)
        mv = ex.moves(c5, now, 24.0)
        if mv:
            lines.append("Mouvements marquants des dernières 24 h :")
            for x in mv:
                lines.append(ex.move_text(sym, x, ex.window_facts(x, c5, oi_t, oi_v, liqs, cross5, events)))
        lines.append("")
    if first_an:
        mac = first_an.get("macro") or {}
        lines.append("=== Macro")
        if mac.get("label"):
            lines.append(f"Climat des marchés : {mac['label']}" + (f" (score {ex.f(mac.get('score'), 0)} sur 100)" if mac.get("score") is not None else "") + ".")
        for ln in (mac.get("lines") or [])[:6]:
            lines.append(f"- {ln if isinstance(ln, str) else ln.get('text', '')}")
        up = [e for e in mac.get("upcoming") or [] if e["t"] - now <= 3 * 24 * ex.HOUR][:8]
        if up:
            lines.append("Annonces à venir (3 jours) : " + " ; ".join(
                f"{e.get('label') or e.get('title')} le {ex.paris(e['t'])}" + (f" (prévision {e['forecast']}, précédent {e.get('previous', '?')})" if e.get("forecast") else "") for e in up) + ".")
        past = [e for e in mac.get("past") or [] if now - e["t"] <= 3 * 24 * ex.HOUR][:8]
        if past:
            lines.append("Annonces passées (3 jours) : " + " ; ".join(
                f"{e.get('label') or e.get('title')} le {ex.paris(e['t'])}" + (f" (réaction des marchés : {e['reaction']['impulseLabel']})" if (e.get("reaction") or {}).get("impulseLabel") else "") for e in past) + ".")
        crossD = snap.get("crossD") or {}
        cr = []
        for k, name in ex.CROSS_NAMES.items():
            s5, sd = cross5.get(k) or [], crossD.get(k) or []
            last = s5[-1][1] if s5 else (sd[-1][1] if sd else None)
            prev1 = ex._series_at(s5, now - 24 * ex.HOUR, 4 * 24 * ex.HOUR) if s5 else None
            prev5 = sd[-6][1] if len(sd) >= 6 else None
            chg = (lambda a, b: (a - b) if (a is not None and b is not None) else None) if k in ex.POINTS else _pct
            unit = " point" if k in ex.POINTS else " %"
            if last is not None:
                cr.append(f"{name} {ex.f(last, 2)} ({ex.f(chg(last, prev1), 2, True)}{unit} en 24 h, {ex.f(chg(last, prev5), 2, True)}{unit} en 5 séances)")
        if cr:
            lines.append("Autres marchés : " + " ; ".join(cr) + ".")
        fg = mac.get("fng")
        if fg:
            lines.append(f"Peur et avidité (Fear & Greed) : {fg['value']} ({fg['label']}).")
        lec0 = None
        try:
            lec0 = svc.lecture(next(iter(svc.markets)))
        except Exception:
            pass
        money = (lec0 or {}).get("money")
        if money:
            lines.append(f"Où est l'argent (parts du capital, 30 jours) : {money.get('reading')} Or (jeton PAXG) {ex.f(money['gold'].get('price'), 0)} $, {ex.f((money['gold'].get('d30') or 0) * 100, 1, True)} % en 30 jours.")
    return "\n".join(lines)


# ======================================================================== assistant
class Assistant:
    def __init__(self, cfg, get_service, data_dir):
        self.cfg, self.get_service = cfg, get_service
        self.path = Path(data_dir) / "assistant.json"
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.state = self._load()
        self.tools = None                     # V52 : alerts.terminaltools.TerminalTools (branché par le serveur)
        self.progress = None                  # V52 : ce que l'assistant lit pendant qu'il répond (affiché par la page)

    def _load(self) -> dict:
        try:
            st = json.loads(self.path.read_text(encoding="utf-8"))
            return {"history": list(st.get("history") or [])[-200:], "usage": dict(st.get("usage") or {})}
        except (OSError, ValueError):
            return {"history": [], "usage": {}}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    @staticmethod
    def month(now: float | None = None) -> str:
        return datetime.fromtimestamp(now or time.time(), timezone.utc).strftime("%Y-%m")

    def spent(self) -> float:
        return float(self.state["usage"].get(self.month(), 0.0))

    def status(self) -> dict:
        c = self.cfg
        m = c.chat_model if c.chat_model in MODELS else DEFAULT_MODEL
        return {"configured": bool(c.chat_key), "sdk": sdk() is not None, "model": m, "modelName": MODELS[m][0], "web": c.chat_web, "telegram": c.chat_telegram and c.telegram_on,
                "tools": self.tools is not None, "progress": dict(self.progress) if self.progress and self.busy.locked() else None,
                "telegramConfigured": c.telegram_on, "budget": c.chat_budget, "spent": round(self.spent(), 4), "busy": self.busy.locked(),
                "keyHint": ("..." + c.chat_key[-4:]) if c.chat_key else "", "models": [{"id": k, "name": v[0], "in": v[1], "out": v[2]} for k, v in MODELS.items()]}

    def history(self, n: int = 40) -> list:
        with self.lock:
            return list(self.state["history"][-n:])

    def reset(self):
        with self.lock:
            self.state["history"].append({"role": "system", "text": "Nouvelle conversation.", "t": int(time.time() * 1000), "src": "reset"})
            self._save()

    def _turns(self) -> list:
        """Derniers echanges (question, reponse) depuis le dernier /reset, en texte simple."""
        h = self.state["history"]
        cut = max((i for i, x in enumerate(h) if x["role"] == "system"), default=-1)
        msgs = [{"role": x["role"], "content": x["text"]} for x in h[cut + 1:]
                if x["role"] in ("user", "assistant") and x.get("ok", True) and x.get("src") not in ("bilan", "mois")]       # commentaires des bilans macro (semaine, V70 : et mois) : hors conversation
        msgs = msgs[-2 * HISTORY_TURNS:]
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        return msgs

    def _cost(self, model: str, usage_list: list) -> float:
        _, pin, pout, pcache = MODELS.get(model, MODELS[DEFAULT_MODEL])
        usd = 0.0
        for u in usage_list:
            g = lambda k: getattr(u, k, 0) or 0
            usd += g("input_tokens") * pin / 1e6 + g("output_tokens") * pout / 1e6
            usd += g("cache_creation_input_tokens") * pin * 1.25 / 1e6 + g("cache_read_input_tokens") * pcache / 1e6
            stu = getattr(u, "server_tool_use", None)
            usd += (getattr(stu, "web_search_requests", 0) or 0) * WEB_SEARCH_USD if stu else 0.0
        return usd

    def _request(self, client, model: str, messages: list, web_uses: int = 3, client_tools=None):
        tools = list(client_tools or [])
        if self.cfg.chat_web:
            tools.append({"type": "web_search_20250305" if model == "claude-haiku-4-5" else "web_search_20260209", "name": "web_search", "max_uses": web_uses})
        system = SYSTEM + (SYSTEM_TOOLS if client_tools else "")
        # V52 : outils et système fixes en tête, mis en cache ; le dernier bloc envoyé porte le second repère (voir _mark_cache)
        kw = {"model": model, "max_tokens": 16000, "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
              "messages": messages}
        if tools:
            kw["tools"] = tools
        if model == "claude-haiku-4-5":
            return client.messages.create(**kw)
        new = {"output_config": {"effort": "medium"}, "fallbacks": "default"}                              # refus d'un filtre : autre modele, meme appel
        betas = ["server-side-fallback-2026-07-01"]
        try:
            return client.beta.messages.create(betas=betas, **new, **kw)
        except TypeError:                                          # V70 : module installé il y a longtemps, qui ne connaît pas ces réglages : ils partent tels quels
            return client.beta.messages.create(betas=betas, extra_body=new, **kw)

    @staticmethod
    def _mark_cache(msgs: list) -> None:
        """V52 : un seul repère de cache dans les messages, sur le dernier bloc envoyé : chaque tour d'outils relit le précédent en cache."""
        for m in msgs:
            if isinstance(m.get("content"), list):
                for b in m["content"]:
                    if isinstance(b, dict):
                        b.pop("cache_control", None)
        last = msgs[-1]
        if isinstance(last.get("content"), str):
            last["content"] = [{"type": "text", "text": last["content"]}]
        blocks = [b for b in last["content"] if isinstance(b, dict)]
        if blocks:
            blocks[-1]["cache_control"] = {"type": "ephemeral"}

    def _step(self, label: str) -> None:
        if self.progress is not None:
            self.progress["steps"].append(label)

    def ask(self, question: str, src: str = "web", now_ms: int | None = None, context: str | None = None, web_uses: int = 3,
            focus: dict | None = None) -> dict:
        """Repond a une question. {ok, answer, usd, model, seconds, tools} ; ok False avec un message lisible en cas de probleme.
        context : donnees fournies a la place de celles du terminal (bilan macro), sans reprendre la conversation en cours.
        V52 : sans `context`, l'assistant a les outils du terminal (self.tools) et lit lui-meme ce qu'il lui faut ; `focus` : la paire et
        l'unite de temps que l'utilisateur regarde."""
        question = (question or "").strip()[:4000]
        c = self.cfg
        if not question:
            return {"ok": False, "answer": "Question vide."}
        if not c.chat_key:
            return {"ok": False, "answer": "Clé API Claude manquante : Réglages → Discussion Claude."}
        anthropic = sdk()
        if anthropic is None:
            return {"ok": False, "answer": "Module Claude non installé : Réglages → Discussion Claude → « Installer le module Claude »."}
        if c.chat_budget > 0 and self.spent() >= c.chat_budget:
            return {"ok": False, "answer": f"Budget du mois atteint ({ex.f(self.spent(), 2)} $ sur {ex.f(c.chat_budget, 0)} $) : augmente-le dans Réglages → Discussion Claude."}
        if not self.busy.acquire(timeout=1.0):
            return {"ok": False, "answer": "Je réponds déjà à une question, renvoie la tienne dans un instant."}
        t0 = time.time()
        model = c.chat_model if c.chat_model in MODELS else DEFAULT_MODEL
        try:
            now = now_ms or ex.now_ms()
            if context is not None:
                ctx = context
            else:
                svc = self.get_service()
                try:
                    ctx = build_context(svc, now)
                except Exception as e:
                    ctx = f"(Données du terminal indisponibles : {type(e).__name__})"
            tools = self.tools if context is None else None
            defs = tools.defs() if tools is not None else None
            with self.lock:
                msgs = self._turns() if context is None else []
                self.state["history"].append({"role": "user", "text": question, "t": now, "src": src})
            seen = ""
            if focus and focus.get("symbol"):
                seen = f"\n(L'utilisateur regarde {focus['symbol']}" + (f" en {focus['tf']}" if focus.get("tf") else "") + \
                       (f", onglet {focus['layout']}" if focus.get("layout") else "") + ".)"
            msgs.append({"role": "user", "content": f"<donnees_du_terminal>\n{ctx}\n</donnees_du_terminal>{seen}\n\n{question}"})
            client = anthropic.Anthropic(api_key=c.chat_key, timeout=WAIT_S, max_retries=0)      # les nouveaux essais : voir send()
            usages, resp, done, read = [], None, [], []

            def spend() -> float:                                  # V70 : compté aussi quand la question échoue en route : les premiers appels sont facturés
                usd = self._cost(model, usages)
                with self.lock:
                    m = self.month()
                    self.state["usage"][m] = round(self.state["usage"].get(m, 0.0) + usd, 6)
                return usd
            self.progress = {"t0": time.time(), "q": question[:200], "steps": []}
            try:
                rounds = 0
                for _ in range(MAX_TOOL_ROUNDS + MAX_CONTINUE + 1):
                    self._mark_cache(msgs)
                    resp = send(anthropic, lambda: self._request(client, model, msgs, web_uses, defs))
                    usages.append(resp.usage)
                    done.append(resp)
                    for b in resp.content:                                      # recherches web faites par le serveur
                        if getattr(b, "type", "") == "server_tool_use" and getattr(b, "name", "") == "web_search":
                            lab = "recherche web" + (f" · « {str((b.input or {}).get('query', ''))[:60]} »" if isinstance(getattr(b, "input", None), dict) else "")
                            read.append(lab)
                            self._step(lab)
                    if resp.stop_reason == "pause_turn":                       # recherche web longue : la reponse reprend la ou elle s'est arretee
                        msgs = msgs + [{"role": "assistant", "content": resp.content}]
                        continue
                    if resp.stop_reason != "tool_use" or tools is None:
                        break
                    uses = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
                    if not uses or rounds > MAX_TOOL_ROUNDS:
                        break
                    rounds += 1
                    results = []
                    for b in uses:                                              # toutes les reponses dans UN message (appels en parallele)
                        args = b.input if isinstance(b.input, dict) else {}
                        lab = tools.label(b.name, args)
                        self._step(lab)
                        read.append(lab)
                        out = tools.run(b.name, args)
                        r = {"type": "tool_result", "tool_use_id": b.id, "content": out}
                        if out.startswith('{"erreur"'):
                            r["is_error"] = True
                        results.append(r)
                    # V70 : après un tour où Claude a aussi cherché sur le web, la réponse ne doit contenir que des résultats d'outils
                    if rounds >= MAX_TOOL_ROUNDS and not any(getattr(b, "type", "") == "server_tool_use" for b in resp.content):
                        results.append({"type": "text", "text": "Tu as lu assez de données : réponds maintenant, sans appeler d'autre outil."})
                    msgs = msgs + [{"role": "assistant", "content": resp.content}, {"role": "user", "content": results}]
            except anthropic.AuthenticationError:
                return self._fail("Clé API refusée par Anthropic : vérifie-la dans Réglages → Discussion Claude.", spend())
            except anthropic.PermissionDeniedError:
                return self._fail("Cette clé API n'a pas accès à ce modèle.", spend())
            except anthropic.RateLimitError:
                return self._fail("Trop de questions d'un coup pour ton compte Anthropic : réessaie dans une minute.", spend())
            except anthropic.BadRequestError as e:
                msg = str(getattr(e, "message", e))
                return self._fail("Crédit API épuisé : recharge sur console.anthropic.com → Billing." if "credit" in msg.lower() else f"Requête refusée : {msg[:200]}", spend())
            except anthropic.APIStatusError as e:
                return self._fail("Claude est surchargé en ce moment : réessaie dans une minute." if e.status_code >= 500 else f"Erreur de l'API Claude ({e.status_code}).", spend())
            except anthropic.APIConnectionError as e:
                late = getattr(anthropic, "APITimeoutError", None)
                return self._fail(f"Claude n'a pas répondu en {WAIT_S / 60:.0f} minutes : réessaie avec une question plus courte." if late and isinstance(e, late)
                                  else "Pas de connexion à l'API Claude (internet ?).", spend())
            except TypeError as e:
                return self._fail(f"Module Claude trop ancien sur cet ordinateur : lance « python -m pip install -U anthropic », puis redémarre le terminal ({str(e)[:80]}).", spend())
            usd = spend()
            if resp.stop_reason == "refusal":
                return self._fail("Claude a refusé de répondre à cette question.", usd)
            text = "\n".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            srcs = []
            for b in (b for r in done for b in r.content):                  # sources des recherches, y compris celles d'une reponse mise en pause
                if getattr(b, "type", "") == "web_search_tool_result" and isinstance(getattr(b, "content", None), list):
                    for r in b.content[:3]:
                        if getattr(r, "url", None) and r.url not in srcs:
                            srcs.append(r.url)
            if srcs and "http" not in text:
                text += "\n\nSources : " + " ; ".join(srcs[:4])
            if resp.stop_reason == "max_tokens":
                text += "\n\n(réponse coupée : trop longue)"
            text = text or "(réponse vide)"
            with self.lock:
                self.state["history"].append({"role": "assistant", "text": text, "t": ex.now_ms(), "src": src, "usd": round(usd, 4), "model": model,
                                              **({"read": read} if read else {})})
                self._save()
            return {"ok": True, "answer": text, "usd": usd, "model": model, "seconds": round(time.time() - t0, 1), "read": read}
        finally:
            self.progress = None
            self.busy.release()

    def _fail(self, msg: str, usd: float = 0.0) -> dict:
        with self.lock:
            self.state["history"].append({"role": "assistant", "text": msg, "t": ex.now_ms(), "ok": False, "usd": round(usd, 4)})
            self._save()
        return {"ok": False, "answer": msg, "usd": usd}


# ======================================================================== Telegram : discuter avec le bot
class TelegramChat:
    """Lit les messages envoyes au bot (attente longue getUpdates) et repond avec l'assistant. Seul le chat id configure est servi."""

    def __init__(self, cfg, assistant: Assistant, data_dir, make_notifier=None, commands=None):
        from alerts.notifier import TelegramNotifier
        self.cfg, self.assistant = cfg, assistant
        mk = make_notifier or (lambda timeout: TelegramNotifier(cfg.telegram_token, cfg.telegram_chat_id, cfg.telegram_api_base, timeout=timeout))
        self.poll_api, self.send_api = mk(40), mk(20)
        self.offset_path = Path(data_dir) / "telegram_offset.json"
        self.stop = threading.Event()
        self.thread = None
        self.last_error = None
        self.last_poll = None                    # derniere lecture reussie des messages (diagnostic)
        self.ignored = 0
        self.commands = dict(commands or {})     # V25 : /etat, /idees -> fonction qui renvoie le texte (sans cle Claude)
        self.seen = {}                           # conversations vues : chat id -> nom (pour « Trouver mon chat id » pendant l'ecoute)
        self._told = {}                          # chat id inconnu -> heure du dernier message « ce bot est prive »

    def _offset(self):
        try:
            return int(json.loads(self.offset_path.read_text())["offset"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_offset(self, off: int):
        try:
            write_text(self.offset_path, json.dumps({"offset": off}))
        except OSError:
            pass

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, daemon=True, name="telegram-chat")
            self.thread.start()

    def close(self):
        self.stop.set()

    def send(self, text: str):
        for part in split_text(text):
            try:
                self.send_api._call("sendMessage", {"chat_id": self.cfg.telegram_chat_id, "text": part, "disable_web_page_preview": True})
            except Exception as e:
                self.last_error = f"envoi : {type(e).__name__}"

    def handle(self, msg: dict) -> str | None:
        """Traite un message ; renvoie la reponse envoyee (pour les tests)."""
        c = msg.get("chat") or {}
        chat = str(c.get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat:
            self.seen[chat] = c.get("username") or c.get("title") or c.get("first_name") or self.seen.get(chat, "")
        if chat != str(self.cfg.telegram_chat_id):
            self.ignored += 1
            # V25 : une fois par jour, on donne a l'inconnu son propre chat id (utile si le chat id enregistre est faux) ; aucune donnee du terminal
            if chat and time.time() - self._told.get(chat, 0) > 86400:
                self._told[chat] = time.time()
                try:
                    self.send_api._call("sendMessage", {"chat_id": chat, "text": STRANGER.format(chat=chat)})
                except Exception as e:
                    self.last_error = f"envoi : {type(e).__name__}"
            return None
        if not text:
            return None
        low = text.lower().split("@")[0]
        cmd = low.lstrip("/").replace("é", "e")
        if low in ("/start", "/aide", "/help"):
            out = HELP if self.cfg.chat_key else HELP_NOKEY
        elif low.startswith("/") and cmd in self.commands:
            try:
                out = self.commands[cmd]()
            except Exception as e:
                out = f"Commande indisponible pour l'instant ({type(e).__name__})."
        elif not self.cfg.chat_key and low not in ("/cout", "/coût", "/reset"):
            out = NO_KEY
        elif low == "/reset":
            self.assistant.reset()
            out = "C'est noté : nouvelle conversation."
        elif low in ("/cout", "/coût"):
            st = self.assistant.status()
            out = f"Dépense du mois : {ex.f(st['spent'], 2)} $ sur un budget de {ex.f(st['budget'], 0)} $ ({st['modelName']})."
        else:
            try:
                self.send_api._call("sendChatAction", {"chat_id": self.cfg.telegram_chat_id, "action": "typing"})
            except Exception:
                pass
            out = self.assistant.ask(text, src="telegram")["answer"]
        self.send(out)
        return out

    def run(self):
        off = self._offset()
        fresh = off is None
        while not self.stop.is_set():
            try:
                payload = {"timeout": 25, "allowed_updates": ["message"]}
                if off is not None:
                    payload["offset"] = off
                res = self.poll_api._call("getUpdates", payload)
                self.last_error, self.last_poll = None, time.time()
                if self.stop.is_set():                                         # remplace par un nouvel ecouteur : c'est lui qui traitera ces messages
                    return
                for u in res.get("result", []):
                    off = u["update_id"] + 1
                    self._save_offset(off)
                    m = u.get("message") or {}
                    if fresh and time.time() - m.get("date", 0) > 300:          # premier lancement : on ne repond pas aux vieux messages
                        continue
                    threading.Thread(target=self.handle, args=(m,), daemon=True).start()
                fresh = False
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {str(e)[:120]}"
                self.stop.wait(15)
