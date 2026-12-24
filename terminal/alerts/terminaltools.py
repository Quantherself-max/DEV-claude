"""Outils de l'assistant (V52) : Claude lit lui-même, à chaque question, les données du terminal dont il a besoin.

Au lieu d'un résumé figé joint à chaque question, l'assistant reçoit un catalogue d'outils (un par partie du terminal : niveaux et
zones, bougies avec delta et intérêt ouvert, profils de volume, TPO, Quant, options et baleines, liquidations, flux par taille, idées,
macro, divergences, stratégie, gamma). Il appelle ceux qui servent la question ; le terminal les exécute ici, sur ses données du moment,
et lui renvoie le résultat. Chaque résultat est CONDENSÉ (nombres à 6 chiffres significatifs, heures de Paris, listes raccourcies aux
éléments les plus récents, tableaux bruts retirés) pour rester lisible et peu coûteux : 24 000 caractères au plus par appel.

Rien n'est inventé : une partie indisponible renvoie {"erreur": ...}, que l'assistant doit dire."""
from __future__ import annotations
import json
import math
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:                                                     # Windows sans base de fuseaux : heure d'hiver de Paris
    PARIS = timezone(timedelta(hours=1))

LIMIT = 24_000                       # caractères au plus par résultat d'outil
HOUR = 3_600_000
DAY = 86_400_000
TIME_KEYS = {"t", "time", "times", "start", "end", "t0", "t1", "created", "known", "expiry", "since", "at", "last", "ref", "oiT", "oiAt",
             "nextFunding", "fundNext", "firstSnap", "liveSince", "lastT", "built", "computedAt", "sent", "closed", "opened", "until"}
DROP = {"candles", "developing", "spark", "csrf", "img", "image", "png"}


def paris(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, PARIS).strftime("%d/%m/%y %H:%M")


def _sig(v: float) -> float:
    if v == 0 or not math.isfinite(v):
        return v if math.isfinite(v) else None
    return float(f"{v:.6g}")


def slim(x, cap: int = 25, key: str = "", depth: int = 0, drop=DROP):
    """Copie lisible : flottants à 6 chiffres significatifs, heures en clair (heure de Paris), listes réduites à leurs `cap` derniers
    éléments (les plus récents), textes longs coupés, clés lourdes retirées."""
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, float):
        return _sig(x)
    if isinstance(x, int):
        if 1_300_000_000_000 <= x <= 2_300_000_000_000:
            return paris(x)
        if key in TIME_KEYS and 1_300_000_000 <= x <= 2_300_000_000:
            return paris(x * 1000)
        return x
    if isinstance(x, str):
        return x if len(x) <= 700 else x[:700] + "…"
    if depth > 8:
        return "…"
    if isinstance(x, dict):
        return {str(k): slim(v, cap, str(k), depth + 1, drop) for k, v in x.items() if k not in drop}
    if isinstance(x, (list, tuple)):
        lst = list(x)
        if len(lst) <= 16 and not any(isinstance(v, (list, tuple, dict)) for v in lst):
            return [slim(v, cap, key, depth + 1, drop) for v in lst]       # une ligne de valeurs (bougie, tranche) : jamais coupée
        if len(lst) > cap:
            return [f"({len(lst) - cap} éléments plus anciens omis)"] + [slim(v, cap, key, depth + 1, drop) for v in lst[-cap:]]
        return [slim(v, cap, key, depth + 1, drop) for v in lst]
    try:
        return _sig(float(x))                                           # Decimal, Fraction
    except (TypeError, ValueError):
        return str(x)[:200]


def dump(obj, cap: int = 25, drop=DROP) -> str:
    """JSON compact sous LIMIT caractères : les listes raccourcissent jusqu'à tenir, puis coupure franche signalée."""
    for c in (cap, 12, 6, 3):
        s = json.dumps(slim(obj, c, drop=drop), ensure_ascii=False, separators=(",", ":"))
        if len(s) <= LIMIT:
            return s
    return s[:LIMIT] + "…(résultat coupé : trop long)"


def _sym_prop(syms):
    return {"type": "string", "enum": list(syms), "description": "Paire : " + ", ".join(syms)}


class TerminalTools:
    """Exécute les outils sur l'application (server.App) en cours. `defs()` : le catalogue envoyé à Claude."""

    def __init__(self, app):
        self.app = app

    # ---------- catalogue ----------
    def defs(self) -> list:
        from service import TFS
        syms = list(self.app.cfg.symbols)
        S, TF = _sym_prop(syms), {"type": "string", "enum": list(TFS), "description": "Unité de temps des bougies"}

        def tool(name, desc, props=None, req=None):
            return {"name": name, "description": desc, "input_schema": {"type": "object", "properties": props or {}, "required": req or [],
                                                                        "additionalProperties": False}}
        return [
            tool("niveaux_et_zones", "Niveaux du graphique d'une paire dans une unité de temps : prix, amplitude moyenne d'une bougie, zones de "
                 "confluence notées sur 14 (niveaux de sources différentes superposés), niveaux nommés (plus hauts et plus bas de la veille, de la "
                 "semaine, du mois, VWAP, POC, VAH, VAL, POC vierges), poches de liquidation estimées, balayages récents, contexte, profils du jour, "
                 "de la semaine et du mois (sans le détail par prix), niveaux du gamma des options pour le BTC, absorptions.",
                 {"paire": S, "unite": TF}, ["paire", "unite"]),
            tool("bougies", "Bougies d'une paire (heure de Paris) avec, alignés sur chaque bougie : volume, delta (acheteurs moins "
                 "vendeurs agressifs, en pièces et en dollars), CVD, intérêt ouvert, financement, delta du comptant. Pour décrire un mouvement, "
                 "une tendance récente, qui a poussé le prix. Les dernières par défaut ; `jusqu_au` pour une autre époque (le bitcoin remonte au "
                 "17 juillet 2010 en 1h, 4h, 1d, 1w et 1M : Mt. Gox jusqu'en avril 2013, Bitstamp jusqu'à fin 2019, perpétuel Binance ensuite) : "
                 "alors prix et volumes seulement.",
                 {"paire": S, "unite": TF, "nombre": {"type": "integer", "minimum": 5, "maximum": 120, "description": "Nombre de bougies (5 à 120)"},
                  "jusqu_au": {"type": "string", "description": "Date AAAA-MM-JJ : les bougies s'arrêtent à la fin de ce jour (facultatif)"}},
                 ["paire", "unite", "nombre"]),
            tool("profils_volume", "Profils de volume d'une paire : POC, VAH, VAL, plus haut, plus bas, nœuds de volume (HVN, LVN), forme, delta "
                 "total et part des achats, et les prix où les acheteurs puis les vendeurs ont le plus dominé (delta par prix). Périodes : D jour, "
                 "W semaine, M mois, Q trimestre, PM mois précédent, Y année, PY année précédente, A tout l'historique (depuis juillet 2010 pour "
                 "le bitcoin, chaque année pesant autant).",
                 {"paire": S, "periodes": {"type": "array", "items": {"type": "string", "enum": ["D", "W", "M", "Q", "PM", "Y", "PY", "A"]},
                                           "description": "Périodes voulues"}}, ["paire", "periodes"]),
            tool("tpo", "Profils TPO (temps passé à chaque prix) des dernières séances : POC, zone de valeur, fourchette initiale, single prints, "
                 "poor highs et lows, POC vierges. Séances : D jour, 4h, 1h, W semaine, M mois.",
                 {"paire": S, "seance": {"type": "string", "enum": ["D", "4h", "1h", "W", "M"]}}, ["paire", "seance"]),
            tool("quant", "Moteur exact (onglet Quant) d'une paire : CVD transaction par transaction du perpétuel et du comptant (5 min à 24 h), "
                 "achats du comptant contre ceux des perpétuels sur 24 et 48 heures avec la lecture de conviction, régime de marché sur 15 min, "
                 "1 h et 4 h, divergences prix / CVD, absorptions, carnet d'ordres (déséquilibre, murs), intérêt ouvert et "
                 "financement (pour 8 heures) sur Binance, Bybit, OKX, et pour le BTC le CVD par bourse et le réseau Bitcoin. Le moteur démarre à la première "
                 "demande : l'historique de 24 heures peut prendre une minute.",
                 {"paire": S}, ["paire"]),
            tool("options_btc", "Flux d'options du Bitcoin (page Options), lu échange par échange chez Deribit. « flux » : de quel côté penchent les paris, "
                 "ce qui pèse, achète-t-on du mouvement, et ce flux annonce-t-il la suite (mesuré). « paris » : les plus gros ordres (stratégie, prime, "
                 "ce qu'il faut pour gagner, gain du moment) et leur bilan. « niveaux » : où les vendeurs d'options freinent ou accélèrent le prix, avec "
                 "leurs positions MESURÉES quand elles sont connues. « amplitude » : fourchettes attendues, chances de toucher chaque prix (corrigées par "
                 "ce qui est arrivé depuis 2021), prix de la peur. « echeances » : ce qui expire, max pain. Avec `prix` et `avant_le` : les chances de "
                 "toucher CE prix avant cette date.",
                 {"parties": {"type": "array", "items": {"type": "string", "enum": ["flux", "paris", "niveaux", "amplitude", "echeances"]},
                              "description": "Parties voulues (flux et niveaux par défaut)"},
                  "heures": {"type": "integer", "enum": [4, 24, 72, 168, 720], "description": "Fenêtre du flux et des paris, en heures (24 par défaut)"},
                  "prix": {"type": "number", "description": "Prix du Bitcoin en dollars dont on veut les chances d'être touché (facultatif)"},
                  "avant_le": {"type": "string", "description": "Date AAAA-MM-JJ, avec `prix` (facultatif)"}}, []),
            tool("liquidations", "Liquidations : réelles sur 1, 4 et 24 heures pour la paire (longs et shorts, plus grosses), liquidations du BTC "
                 "par bourse sur 6, 12, 24 et 48 heures avec les gros ordres exécutés, et la carte des liquidations estimée (où des positions à "
                 "levier seraient liquidées au-dessus et en dessous du prix, en dollars).",
                 {"paire": S}, ["paire"]),
            tool("flux_par_taille", "Delta cumulé en dollars par taille d'ordre (petits, moyens, gros) sur le comptant et le perpétuel Binance, "
                 "par bougie : qui achète et qui vend, particuliers ou institutions.",
                 {"paire": S, "unite": TF}, ["paire", "unite"]),
            tool("idees_et_signaux", "Idées de trade du terminal pour une paire (en cours, en attente, envoyées sur Telegram, avec entrée, stop, "
                 "objectifs, qualité), les combinaisons prix / intérêt ouvert / CVD qui les fondent, et le bilan historique des idées.",
                 {"paire": S}, ["paire"]),
            tool("macro", "Macro : la semaine (annonces américaines, surprises face au consensus, réactions mesurées des marchés, vision et "
                 "estimations du terminal, semaine prochaine) ou le mois (Fed, projections, consensus, scénarios, dates clés).",
                 {"periode": {"type": "string", "enum": ["semaine", "mois"]}}, ["periode"]),
            tool("divergences", "Divergences prix / intérêt ouvert / CVD en journalier, 4 heures et 1 heure pour chaque paire, avec ce qu'en dit "
                 "la mesure historique du terminal."),
            tool("strategie_et_regime", "Mesures historiques d'une paire : stratégie VWAP de l'utilisateur (rebonds et clôtures sur VWAP et VWAP "
                 "ancrés), régime de marché, et ce que le backtest valide ou non.",
                 {"paire": S}, ["paire"]),
            tool("gamma_options", "Vue Gamma : effet des vendeurs d'options sur le prix du BTC, strike par strike : plafond, plancher, accélérateur, bascule, "
                 "mouvement attendu, échéances. `measured` vrai : positions mesurées sur les échanges ; faux : convention habituelle (supposée)."),
            tool("controle_des_donnees", "Contrôle permanent des données du terminal pour une paire : chaque source (bougies, transactions, intérêt "
                 "ouvert, funding, options, macro, historique) est-elle à jour, et les chiffres recoupés par deux chemins sont-ils justes ? À lire quand "
                 "l'utilisateur doute d'un chiffre, demande si les données sont à jour, ou quand un autre outil rend une valeur surprenante.",
                 {"paire": S}, ["paire"]),
        ]

    # ---------- exécution ----------
    def run(self, name: str, args: dict) -> str:
        fn = getattr(self, "t_" + name, None)
        if fn is None:
            return json.dumps({"erreur": f"outil inconnu : {name}"}, ensure_ascii=False)
        try:
            return fn(**(args or {}))
        except TypeError as e:
            return json.dumps({"erreur": f"paramètres invalides : {e}"}, ensure_ascii=False)
        except KeyError as e:
            return json.dumps({"erreur": f"inconnu : {e}"}, ensure_ascii=False)
        except Exception as e:                                          # une partie en panne ne casse jamais la réponse
            return json.dumps({"erreur": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False)

    def label(self, name: str, args: dict) -> str:
        """Ce que l'outil a lu, en clair (pour la page)."""
        names = {"niveaux_et_zones": "niveaux et zones", "bougies": "bougies", "profils_volume": "profils de volume", "tpo": "TPO",
                 "quant": "Quant", "options_btc": "flux d'options", "liquidations": "liquidations", "flux_par_taille": "flux par taille",
                 "idees_et_signaux": "idées de trade", "macro": "macro", "divergences": "divergences", "strategie_et_regime": "stratégie et régime",
                 "gamma_options": "gamma des options", "controle_des_donnees": "contrôle des données", "web_search": "recherche web"}
        a = args or {}
        bits = [str(a[k]).replace("USDT", "") for k in ("paire", "unite", "seance", "periode") if a.get(k)]
        for k in ("periodes", "parties"):
            if a.get(k):
                bits.append("+".join(a[k]))
        if a.get("prix"):
            bits.append(f"{float(a['prix']):,.0f} $".replace(",", " "))
        if a.get("nombre"):
            bits.append(f"{a['nombre']} bougies")
        if a.get("query"):
            bits.append(f"« {str(a['query'])[:60]} »")
        return names.get(name, name) + (" · " + " ".join(bits) if bits else "")

    @property
    def svc(self):
        return self.app.service

    def _market(self, paire):
        m = self.svc.markets.get(str(paire).upper())
        if m is None:
            raise KeyError(f"paire non suivie : {paire}")
        if not m.ready:
            raise KeyError(f"{paire} : données en cours de chargement")
        return m

    # ---------- outils ----------
    def t_niveaux_et_zones(self, paire, unite):
        sym = str(paire).upper()
        self._market(sym)
        st = self.svc.get_state(sym, unite)
        out = {k: st.get(k) for k in ("symbol", "tf", "price", "atr", "atrPct", "levels", "zones", "liquidity", "sweeps", "context", "session",
                                       "profiles", "vp", "gex", "absorb", "error") if st.get(k) is not None}
        return dump(out, cap=20, drop=DROP | {"rows", "marks", "ladder", "tpo", "stats", "byStrike"})

    def t_bougies(self, paire, unite, nombre=40, jusqu_au=None):
        sym = str(paire).upper()
        m = self._market(sym)
        n = max(5, min(120, int(nombre)))
        if jusqu_au:                                                  # V70 : une autre époque, lue dans l'historique long
            end = int(datetime.strptime(str(jusqu_au)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000) + 86_400_000
            if end < self.app.source.now_ms():
                r = self.svc.get_bars(sym, unite, end, max(50, n))
                src = m.long.source_at(end - 1) if m.has_long else None
                return dump({"paire": sym, "unite": unite, "bourse": src or "Binance perpétuel", "erreur": r.get("error"),
                             "colonnes": ["heure de Paris (ouverture)", "ouverture", "haut", "bas", "clôture", "volume (pièces)"],
                             "bougies": [[paris(k[0] * 1000)] + [_sig(x) for x in k[1:6]] for k in (r.get("candles") or [])[-n:]]}, cap=n + 1)
        with self.svc.lock:
            cs = list(m.chart_candles(unite)[-n:])
        rows = [[paris(k.t), _sig(k.o), _sig(k.h), _sig(k.l), _sig(k.c), _sig(k.v), _sig(2 * k.tb - k.v) if k.tb else None,
                 _sig(2 * k.bq - k.q) if k.bq else None] for k in cs]
        out = {"paire": sym, "unite": unite, "colonnes": ["heure de Paris (ouverture)", "ouverture", "haut", "bas", "clôture", "volume (pièces)",
                                                          "delta (pièces)", "delta (dollars)"], "bougies": rows,
               "derniere_en_cours": bool(cs and cs[-1].t + _ms(unite) > self.app.source.now_ms())}
        try:
            ind = self.app.indicators(sym, unite, True, True)
            times = ind.get("times") or []
            for k, v in ind.items():
                if isinstance(v, list) and len(v) == len(times) and k != "times":
                    out.setdefault("par_bougie", {})[k] = v[-n:]
                elif not isinstance(v, (list, dict)) or k in ("fundAgg", "posSum"):
                    out.setdefault("indicateurs", {})[k] = v
            out.setdefault("par_bougie", {})["times"] = times[-n:]
        except Exception as e:
            out["indicateurs_erreur"] = f"{type(e).__name__}: {e}"
        return dump(out, cap=n + 1)

    def t_profils_volume(self, paire, periodes):
        sym = str(paire).upper()
        m = self._market(sym)
        price = self.svc.last_price(sym)
        out = {"paire": sym, "prix": price, "profils": {}}
        names = {"D": "jour", "W": "semaine", "M": "mois", "Q": "trimestre", "PM": "mois précédent", "Y": "année", "PY": "année précédente",
                 "A": "tout l'historique"}
        with self.svc.lock:
            for k in dict.fromkeys(periodes or []):
                if k not in names:
                    continue
                p = m.session_profile(k) if k in ("D", "W", "M") else m.extra_profile(k)
                out["profils"][names[k]] = _profile_summary(p, price) if p else {"erreur": "pas assez de données"}
        return dump(out, cap=12)

    def t_tpo(self, paire, seance):
        sym = str(paire).upper()
        self._market(sym)
        r = self.svc.get_tpo(sym, seance)
        return dump(r, cap=6, drop=DROP | {"rows", "letters", "grid", "cells", "profile", "tpos", "counts"})

    def t_quant(self, paire):
        hub = getattr(self.app, "quant", None)
        if hub is None:
            return dump({"erreur": "moteur exact indisponible (données simulées ou TERMINAL_QUANT=0)"})
        s = hub.snapshot(str(paire).upper())
        if s.get("ok") is False:
            return dump({"erreur": s.get("why")})
        s = {k: v for k, v in s.items() if k not in ("optFlow", "options", "errors")}
        if isinstance(s.get("cvd"), dict):
            s["cvd"] = {k: v for k, v in s["cvd"].items() if k not in ("series", "liveSince")}
        if isinstance(s.get("spotPerp"), dict):
            s["spotPerp"] = {**s["spotPerp"], "series": (s["spotPerp"].get("series") or [])[-12:]}
        if isinstance(s.get("book"), dict):
            s["book"] = {k: v for k, v in s["book"].items() if k not in ("tracked",)}
        if s.get("warming"):
            s["note"] = "moteur en démarrage : les fenêtres longues peuvent être incomplètes (voir « cover »)"
        return dump(s, cap=10)

    def t_options_btc(self, parties=None, heures=24, prix=None, avant_le=None):
        """V71 : la page Options, condensée ; sans elle (flux coupé), l'ancien résumé de la chaîne d'options."""
        v = getattr(self.app, "options", None)
        if v is None:
            return self._options_old()
        v.f.touch()
        st, now, h = v.state(), v.desk.now_ms(), heures if heures in (4, 24, 72, 168, 720) else 24
        if not st["ready"]:
            return dump({"erreur": st["error"] or "première lecture des options en cours, réessaie dans une minute"})
        out = {"bitcoin": st["spot"], "carnet_lu": st["chainT"], "echanges_lus_jusqu_a": st["tradeT"], "erreur_de_lecture": st["error"]}
        if prix:
            end = int(datetime.strptime(str(avant_le)[:10], "%Y-%m-%d").replace(tzinfo=PARIS).timestamp() * 1000) + DAY - 60_000 if avant_le else now + 7 * DAY
            x = v.touch(float(prix), end)
            out["chances_de_toucher"] = {"erreur": x["error"]} if x.get("error") else {
                "prix": x["price"], "avant": x["t"], "en_vrai_depuis_2021_pct": 100 * x["lived"], "annonce_par_les_options_pct": 100 * x["touch"],
                f"finir_{'au-dessus' if x['up'] else 'en dessous'}_a_cette_date_pct": 100 * x["end"]}
        for part in dict.fromkeys(parties or ([] if prix else ["flux", "niveaux"])):
            f = {"flux": self._opt_flux, "paris": self._opt_paris, "niveaux": self._opt_niveaux, "amplitude": self._opt_amplitude, "echeances": self._opt_echeances}.get(part)
            if f:
                out[part] = f(v, h) or {"erreur": "pas encore lu"}
        return dump(out, cap=30)

    @staticmethod
    def _opt_flux(v, h):
        d = v.flux(h)
        if not d["n"]:
            return None
        cb, cs, pb, ps = d["prem"]
        J = ("moins de 2 jours", "2 à 10 jours", "10 à 45 jours", "plus de 45 jours")
        words = {0: "équilibré", 1: "légèrement", 2: "nettement", 3: "très nettement"}
        return {"fenetre_heures": h, "part_lue": d["cover"], "echanges": d["n"], "penchant": words[d["level"]] + ("" if not d["dir"] else " à la hausse" if d["dir"] > 0 else " à la baisse"),
                "paris_hausse_usd_de_delta": d["up"], "paris_baisse_usd_de_delta": d["down"], "plus_desequilibre_que_pct_des_periodes_passees": f"pas assez de passé : {int(d['usualDays'])} jours lus, il en faut {d['needDays']}" if d["rank"] is None else int(100 * d["rank"] + 1e-9),
                "jours_de_passe_compares": d["usualDays"],
                "primes_usd": {"calls achetés": cb, "calls vendus": cs, "puts achetés": pb, "puts vendus": ps}, "hausse_moins_baisse_par_echeance": dict(zip(J, d["tenors"])),
                "blocs_negocies": d["blocks"], "carnet_public": d["screen"], "vega_net_usd": d["vega"], "lecture_vega": "positif : les pressés achètent du mouvement ; négatif : ils le vendent",
                "ce_qui_pese_le_plus": [{"ordre": w["title"], "delta_usd": w["delta"], "heure": w["t"], "bloc": w["block"]} for w in d["why"]],
                "ce_flux_annonce_t_il_la_suite": [f"{s['window']} h plus tard : " + (f"pas encore assez de jours lus ({s['days']} sur {s['need']:.0f})" if not s["ready"] else
                                                  f"même sens que le flux dans {100 * s['hit']:.0f} % des cas ; le hasard donne {100 * s['lo']:.0f} à {100 * s['hi']:.0f} % : "
                                                  + {"annonce": "il annonce", "inverse": "il annonce l'inverse", "rien": "il n'annonce rien"}[s["verdict"]]) for s in d["study"]]}

    @staticmethod
    def _opt_paris(v, h):
        d, lean = v.paris(h), {"up": "à la hausse", "down": "à la baisse", "move": "grand mouvement", "calm": "calme"}
        oc = {1: "ouvre une position", -1: "ferme une position"}
        return {"fenetre_heures": h, "gros_ordres": d["count"], "les_plus_gros": [
            {"heure": o["t"], "ordre": o["title"], "pari": lean.get(o["lean"]), "prime_nette_usd": o["prem"], "prime_echangee_usd": o["gross"], "gagne": o["need"], "echeance": o["exp"],
             "gain_du_moment_usd": o["gain"], "termine": o["done"], "bloc": o["block"], "couvert": o["hedged"], "position": oc.get(o["oc"])} for o in d["orders"][:12]],
            "bilan_30_jours": d["past"] and {"jours_lus": d["past"]["days"], "paris": d["past"]["n"], "gagnants": d["past"]["win"], "gain_total_usd": d["past"]["gain"], "primes_usd": d["past"]["paid"],
                                             "par_sens [nombre, gagnants, gain]": {lean.get(k, k): x for k, x in d["past"]["lean"].items()}}}

    @staticmethod
    def _opt_niveaux(v, h):
        d = v.niveaux()
        if not d:
            return None
        x, u, near = d["real"] if d["measured"] else d["usual"], d["usual"], lambda L: [s for s in L if abs(s / d["spot"] - 1) <= 0.15]
        return {"positions": f"mesurées sur les échanges ({100 * d['known']:.0f} % du poids connu)" if d["measured"] else f"supposées (convention habituelle ; {100 * d['known']:.0f} % seulement est mesuré)",
                "effet_au_prix_actuel": "freinent" if x["total"] >= 0 else "accélèrent", "usd_a_echanger_pour_1_pct": x["total"], "bascule": x["flip"], "freins": near(x["brakes"]), "accelerateurs": near(x["accels"]),
                "si_le_prix_bouge [usd, + achètent, - vendent]": {f"+{f['pct']} %": f["up"] for f in x["flows"]} | {f"-{f['pct']} %": f["down"] for f in x["flows"]},
                "ce_que_dit_le_calcul_le_plus_repandu": "freinent" if u["total"] >= 0 else "accélèrent", "etf_blackrock_interet_ouvert_btc": (d.get("ibit") or {}).get("oi"), "deribit_interet_ouvert_btc": (d.get("ibit") or {}).get("deribit"),
                "limite": "effet calculé ; sur les données testées, il n'a pas prouvé à lui seul qu'il fait bouger le prix"}

    @staticmethod
    def _opt_amplitude(v, h):
        d = v.amplitude()
        if not d:
            return None
        return {"fourchettes_8_chances_sur_10": {f"{n} j": [r[0], r[3]] for n, r in d["ranges"].items()}, "une_chance_sur_deux": {f"{n} j": [r[1], r[2]] for n, r in d["ranges"].items()},
                "en_vrai_depuis_2021": {f"{n} j": f"le prix a fini {x[3]} fois sur 100 dans la fourchette de 8 sur 10 ({x[0]} jours testés)" for n, x in d["held"].items()},
                "chances_de_toucher_pct": {"dates": d["dates"], "prix": {str(k): [round(100 * c[1]) for c in row] for k, row in d["grid"]}},
                "volatilite_30_jours_pct": d["iv30"], "bitcoin_reel_30_jours_pct": d["real30"], "rang_sur_un_an_pct": d["dvol"] and round(100 * d["dvol"]["rank"]),
                "prix_de_la_peur": {"put_a_moins_10_pct_usd": d["fear"].get("put"), "call_a_plus_10_pct_usd": d["fear"].get("call"), "rapport": d["fear"].get("ratio"), "rapport_normal": d["fear"].get("fair")}}

    @staticmethod
    def _opt_echeances(v, h):
        d = v.echeances()
        return d and {"liste": [{"date": e["t"], "usd": e["usd"], "calls_btc": e["calls"], "puts_btc": e["puts"], "max_pain": e["pain"], "part_de_l_effet_pct": round(100 * e["share"])} for e in d["list"][:12]],
                      "max_pain": f"le prix s'en est rapproché {d['pain']['24'][0]} fois sur {d['pain']['24'][1]} la veille des échéances mesurées : pile ou face"}

    def _options_old(self, seuil_baleines_usd=5_000_000):
        hub = getattr(self.app, "quant", None)
        if hub is None:
            return dump({"erreur": "options indisponibles (données simulées ou TERMINAL_QUANT=0)"})
        if hub.opt is None:
            hub.touch(hub.symbols[0], start=hub.autostart)
            hub.poll_options()                                            # une lecture de Deribit, tout de suite
        out = {"options": dict(hub.opt) if hub.opt else {"erreur": hub.errors.get("options Deribit") or "chaîne d'options pas encore lue"}}
        if isinstance(out["options"].get("gex"), dict):
            out["options"]["gex"] = {k: v for k, v in out["options"]["gex"].items() if k != "byStrike"}
        f = getattr(hub, "optflow", None)
        if f is not None:
            s = f.summary(min_usd=max(1_000_000.0, float(seuil_baleines_usd or 5_000_000)))
            w = s.get("whales") or {}
            out["baleines_24h"] = {"seuil_usd": w.get("minUsd"), "totaux": w.get("sum"), "plus_grosses": (w.get("biggest") or [])[:10],
                                   "plus_recentes": (w.get("latest") or [])[:6],
                                   "lecture": "delta net positif = l'initiateur gagne à la hausse ; vega positif = il achète de la volatilité ; "
                                              "le sens est celui de l'initiateur, on ne sait pas s'il ouvre ou ferme"}
            out["interet_ouvert_24h"] = s.get("oi") or {"note": "pas encore deux photos espacées d'au moins une heure"}
            if s.get("error"):
                out["erreur_lecteur"] = s["error"]
        return dump(out, cap=12, drop=DROP | {"legsRaw"})

    def t_liquidations(self, paire):
        sym = str(paire).upper()
        self._market(sym)
        now = self.app.source.now_ms()
        out = {"paire": sym}
        feed = getattr(self.svc, "feed", None)
        if feed is not None:
            evs = feed.recent_liqs(sym, now - DAY, 20000)
            for h in (1, 4, 24):
                sel = [e for e in evs if e.get("t", now) >= now - h * HOUR]
                out[f"reelles_{h}h"] = {"longs_usd": sum(e["usd"] for e in sel if e.get("side") == "long"),
                                        "shorts_usd": sum(e["usd"] for e in sel if e.get("side") == "short"), "nombre": len(sel)}
            out["plus_grosses_24h"] = sorted(evs, key=lambda e: -e.get("usd", 0))[:8]
        try:
            cx = self.app.cex_page()
            if cx.get("ok") is not False:
                out["btc_par_bourse"] = cx
        except Exception as e:
            out["btc_par_bourse"] = {"erreur": f"{type(e).__name__}: {e}"}
        kp = (getattr(self.app, "liqmaps", None) or {}).get(sym)
        price = self.svc.last_price(sym)
        if kp is not None and kp.map is not None and price:
            out["carte_estimee"] = _liqmap_summary(kp.map, price)
        st = self.svc.get_state(sym, "1h")
        out["poches_de_liquidation"] = st.get("liquidity")
        return dump(out, cap=10)

    def t_flux_par_taille(self, paire, unite):
        sym = str(paire).upper()
        self._market(sym)
        return dump(self.app.size_flow(sym, unite), cap=24)

    def t_idees_et_signaux(self, paire):
        sym = str(paire).upper()
        self._market(sym)
        out = {"signaux": self.svc.signals(sym), "bureau": self.app.desk.public(self.app.source.now_ms())}
        try:
            h = self.app.history()
            out["bilan"] = {k: h.get(k) for k in ("stats", "summary", "week", "bias")}
        except Exception as e:
            out["bilan"] = {"erreur": f"{type(e).__name__}: {e}"}
        return dump(out, cap=10)

    def t_macro(self, periode):
        if periode == "mois":
            r = self.svc.macro_month(None)
            keep = ("label", "summary", "verdict", "themes", "regime", "medium", "scenarios", "fed", "statement", "consensus", "upcoming", "lines",
                    "surprises", "markets")
        else:
            r = self.svc.macro_week(None)
            keep = ("week", "summary", "view", "verdict", "themes", "events", "markets", "crypto", "next")
        return dump({k: r.get(k) for k in keep if r.get(k) is not None}, cap=12)

    def t_divergences(self):
        return dump(self.svc.div_report(), cap=12)

    def t_strategie_et_regime(self, paire):
        sym = str(paire).upper()
        self._market(sym)
        out = {}
        for k, f in (("strategie", lambda: self.svc.strategy(sym)), ("regime", lambda: self.svc.regime(sym)), ("preuves", lambda: self.svc.evidence(sym))):
            try:
                out[k] = f()
            except Exception as e:
                out[k] = {"erreur": f"{type(e).__name__}: {e}"}
        return dump(out, cap=10)

    def t_gamma_options(self):
        r = self.svc.gex_page("all", "all")
        if isinstance(r, dict) and isinstance(r.get("profile"), list):
            price = r.get("price") or r.get("spot")
            if price:
                r = {**r, "profile": sorted(r["profile"], key=lambda x: abs((x.get("strike") if isinstance(x, dict) else x[0]) - price))[:30]}
        return dump(r, cap=30)

    def t_controle_des_donnees(self, paire):                          # V70
        from data.checkup import ago
        sym = str(paire).upper()
        self._market(sym)
        c, words = self.app.checkup(sym), {"ok": "à jour", "late": "EN RETARD", "down": "RIEN REÇU", "wait": "en cours de lecture", "off": "en veille"}

        def line(r):
            age = r["text"] or (f"il y a {ago(r['age'])}" if r["age"] is not None else None)
            return ", ".join(str(x) for x in (words[r["state"]], age, r["why"] or r["note"]) if x)
        return dump({"paire": sym, "conclusion": c["text"], "a_surveiller": [f"{i['name']} : {i['text']}" + (f" ({i['why']})" if i["why"] else "") for i in c["issues"]],
                     "sources": {g["name"]: {r["name"]: line(r) for r in g["rows"]} for g in c["groups"]},
                     "recoupements": {k["name"]: ("non vérifié : " if k["ok"] is None else "" if k["ok"] else "ÉCART : ") + k["text"] for k in c["checkList"]},
                     "autres_paires": [f"{o['symbol']} : {o['text']}" for o in c["others"]]}, cap=20)


def _ms(tf: str) -> int:
    from engine.atr import INTERVAL_MS
    return INTERVAL_MS.get(tf, HOUR)


def _profile_summary(p: dict, price) -> dict:
    """Profil sans le détail par prix : niveaux, nœuds, delta, et les prix où acheteurs et vendeurs ont le plus dominé."""
    out = {k: p.get(k) for k in ("label", "start", "end", "poc", "vah", "val", "high", "low", "volume", "delta", "buyShare", "shape", "hvn", "lvn",
                                 "exact", "step", "source") if p.get(k) is not None}
    rows = [r for r in p.get("rows") or [] if r[2] is not None]
    step = p.get("step") or 0
    top = lambda r: r[0] * p["ratio"] if p.get("ratio") else r[0] + step      # V70 : lignes égales en pourcentage (tout l'historique)
    if rows:
        d = sorted(rows, key=lambda r: 2 * r[2] - r[1])
        out["vendeurs_dominants"] = [{"de": r[0], "a": top(r), "delta": 2 * r[2] - r[1]} for r in d[:5] if 2 * r[2] - r[1] < 0]
        out["acheteurs_dominants"] = [{"de": r[0], "a": top(r), "delta": 2 * r[2] - r[1]} for r in d[::-1][:5] if 2 * r[2] - r[1] > 0]
        if price:
            here = [r for r in p["rows"] if r[0] <= price < top(r)]
            if here:
                r = here[0]
                out["au_prix_actuel"] = {"de": r[0], "a": top(r), "volume": r[1], "delta": (2 * r[2] - r[1]) if r[2] is not None else None,
                                         "part_du_volume_max": r[1] / max(x[1] for x in p["rows"]) if p["rows"] else None}
    unit = {"rel": "activité relative : 1 = une journée d'activité moyenne de son époque, pour que chaque année pèse autant", "usd": "dollars"}
    out["unite_volume"] = unit.get(p.get("count"), "pièces")
    out["unite_delta"] = out["unite_volume"] + " (acheteurs agressifs moins vendeurs agressifs)"
    return out


def _liqmap_summary(mp, price: float) -> dict:
    """Carte des liquidations estimée, à l'instant : les tranches les plus chargées au-dessus (shorts) et en dessous (longs) du prix."""
    from engine.liquidity import band_price
    b0l, al, b0s, as_ = mp._bands(price)
    rows = []
    for b0, arr, side in ((b0l, al, "longs"), (b0s, as_, "shorts")):
        for i, v in enumerate(arr):
            if v > 0:
                px = band_price(b0 + i)
                rows.append({"prix": px, "cote": side, "usd": v * px, "ecart_pct": (px / price - 1) * 100})
    above = sorted([r for r in rows if r["prix"] > price], key=lambda r: -r["usd"])[:6]
    below = sorted([r for r in rows if r["prix"] <= price], key=lambda r: -r["usd"])[:6]
    return {"au_dessus": sorted(above, key=lambda r: r["prix"]), "en_dessous": sorted(below, key=lambda r: -r["prix"]),
            "note": "estimation à partir de l'intérêt ouvert et des leviers usuels, pas des positions réelles"}
