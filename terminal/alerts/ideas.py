"""V72 : pilote des idées de trade. Il relie le radar (ingest/radar.py, qui les trouve), le bureau (alerts/trades.py, qui décide si elles se prennent
encore, les envoie et les suit) et le message (alerts/ideacard.py).

Terminal qui démarre : le radar rattrape d'abord les clôtures passées pendant qu'il était éteint ; une idée trouvée attend que ce qui l'accompagne
soit lu (flux des ETF, options, agenda), 2 minutes au plus ; puis un seul mot de démarrage dit ce qui a été rattrapé et où en est le marché. Rien de
tout cela n'arrête le terminal en cas de panne : une source muette manque dans le message, l'idée part quand même."""
from __future__ import annotations
import os
import time

from alerts import ideacard, newsalert
from alerts.trades import OPEN, is_alert
from data import reports as reports_mod
from engine import nouvelles as nv
from engine import swing as sw

HOLD_S = 120                             # attente la plus longue des informations du message
NEWS_DAYS = 3                            # V74 : une nouvelle plus vieille n'est plus citée
HELLO_S = 900                            # mot de démarrage : au plus tard un quart d'heure après l'ouverture
FRESH_MS = sw.H4 + 180_000               # dernière clôture jugée plus vieille : le radar n'a pas fini son rattrapage


class Ideas:
    def __init__(self, app):
        self.app = app
        self.greeted, self.made = bool(os.environ.get("LIQ_RESTART")), 0    # relance après une mise à jour : pas de mot de démarrage
        self.first: dict = {}                                               # idée -> heure où elle a été vue pour la première fois
        self.judged = None                                                  # dernière clôture du radar dont les idées ont été traitées jusqu'au bout

    # ---------- à chaque passage du terminal ----------
    def due(self) -> bool:
        """Y a-t-il quelque chose à faire tout de suite ? Une clôture jugée par le radar n'a pas été traitée jusqu'au bout, ou le mot de démarrage n'est pas parti."""
        a, r = self.app, self.app.service.radar
        if r is None or r.cursor is None or not a.cfg.signal_on:
            return False
        return r.cursor != self.judged or not self.greeted

    def caught_up(self) -> bool:
        """Le radar a rattrapé toutes les clôtures passées et leurs idées sont traitées (toujours vrai si les idées sont coupées)."""
        a, r = self.app, self.app.service.radar
        return r is None or not a.cfg.signal_on or (r.cursor is not None and r.cursor == self.judged and a.source.now_ms() - r.cursor < FRESH_MS)

    def cycle(self, service, symbols) -> None:
        a, now = self.app, self.app.source.now_ms()
        if a.cfg.signal_on:
            desk, m5s, r = a.desk, {}, service.radar
            cursor = r.cursor if r is not None else None                    # noté avant la lecture : une clôture jugée pendant ce passage sera revue
            for s in symbols:
                open_ = [t["checked"] for t in desk.trades if t["symbol"] == s and t["status"] in OPEN]
                if open_:
                    m5s[s] = service.recent_m5(s, min(open_))
                if any(t["symbol"] == s and desk.outdated(t) for t in desk.trades):   # fiches d'une version d'avant : complétées (V24) ou refaites (V68)
                    desk.backfill(s, service.all_m5(s), now)
            ideas = [x for x in r.recent(30) if x["sym"] in symbols] if r is not None else []
            self.made += len(desk.run_cycle(ideas, m5s, now, self.hold([x["id"] for x in ideas if x["id"] not in desk.seen])))
            if (desk.waiting or {}).get("code") not in ("sources", "prix"):  # idée retenue pour quelques secondes : cette clôture reste à regarder (une panne de
                self.judged = cursor                                        # Telegram, elle, a son propre rythme : alerts/trades.py)
        self.hello(service, now)

    def hold(self, new: list) -> str:
        """Ce que le message d'une idée neuve attend encore, en clair ; « » : rien, ou assez attendu. Une source déjà tombée en panne n'est pas attendue."""
        t = time.time()
        for k in new:
            self.first.setdefault(k, t)
        if not new or t - min(self.first[k] for k in new) > HOLD_S:
            return ""
        a, ext, wait = self.app, self.app.service.ext, []
        if a.etf_page().get("ok") and a.etf.busy:
            wait.append("les flux des ETF")
        if a.options is not None and a.options.desk.surf is None and not a.options_error:
            wait.append("les options")
        if ext is not None and not (ext.updated or {}).get("calendar") and not (ext.errors or {}).get("calendar"):
            wait.append("l'agenda")
        if getattr(a, "actu", None) is not None and not a.actu.first_pass:
            wait.append("l'actualité")
        return "elle part dès que son message est complet (encore à lire : " + ", ".join(wait) + ")" if wait else ""

    # ---------- le message d'une idée ----------
    def chance(self):
        """La mesure affichée dans chaque message : règles apprises seulement sur les années d'avant (reports/swing.json, outil tools/mesure_swing.py)."""
        return (reports_mod.load(self.app.service.report_dirs, "ALL", "swing") or {}).get("chance")

    def news(self, tr: dict, now: int):
        """V74 : ce que le message dit de l'actualité. La nouvelle vérifiée (V75) la plus importante des trois derniers jours, celle qui va contre l'idée d'abord ;
        None si l'actualité n'est pas lue (rien n'est dit plutôt que « rien à signaler »)."""
        x = getattr(self.app, "actu", None)
        if x is None or not any(f["ok"] for f in x.feeds):
            return None
        c, way = ideacard.base(tr["symbol"]), 1 if tr["side"] == "long" else -1
        L = x.recent(c, 24 * NEWS_DAYS)
        if not L:
            return {"days": NEWS_DAYS} if x.first_pass else None
        g = max(L, key=lambda g: (g["level"], nv.sense(g, c) == -way, c in g["coins"], g["t"]))
        told = getattr(self.app, "newsalerts", None)
        if told is not None:
            told.cited(g)
        return {"title": g["title"], "who": newsalert.who(g), "ago": newsalert.old(g, now), "did": newsalert.did(g), "sense": nv.sense(g, c), "level": g["level"], "url": g["url"], "check": g["truth"]["label"].lower()}

    def compose(self, tr: dict, now: int) -> tuple:
        """(image, légende, texte) d'une idée. Chaque source est lue à part : une panne n'enlève que sa partie."""
        a, s, bad = self.app, self.app.service, []

        def get(name, fn):
            try:
                return fn()
            except Exception as e:
                bad.append(f"{name} ({type(e).__name__})")
                return None
        ctx = ideacard.gather(tr, now, serie=s.radar.series.get(tr["symbol"]) if s.radar is not None else None, etf=get("ETF", a.etf_page),
                              touch=a.options.touch if a.options is not None else None, events=get("agenda", lambda: s.macro_month().get("upcoming")),
                              chance=get("mesure", self.chance), bad=bad, trap=get("levier", lambda: a.trap_page(tr["symbol"])), news=get("actualité", lambda: self.news(tr, now)))
        if bad:
            s.errors["message de l'idée"] = "sans " + ", ".join(bad)
        else:
            s.errors.pop("message de l'idée", None)
        return ideacard.compose(tr, ctx, now)

    # ---------- mot de démarrage ----------
    def opens(self) -> list:
        return [t for t in self.app.desk.trades if t["status"] in OPEN and not is_alert(t)]

    def hello(self, service, now: int) -> None:
        """Une seule fois par ouverture, quand le rattrapage est fini (un quart d'heure au plus si une source ne répond pas)."""
        if self.greeted:
            return
        a, r, st, error = self.app, service.radar, {}, ""
        if a.cfg.signal_on and r is not None:
            st = {**r.status(), "waves": r.waves()}
            late = not st["cursor"] or now - st["cursor"] >= FRESH_MS
            if (late or a.desk.waiting) and time.time() - a.started < HELLO_S:
                return
            error = (st["error"] or st["state"]) if late else ""
        self.greeted = True
        text = ideacard.hello(st, self.opens(), now, {s: service.last_price(s) for s in service.markets}, self.made, error, a.cfg.signal_on)
        ok, detail = a.notifier.send(text)
        a.alerts._log({"t": a.alerts.now(), "symbol": "*", "kind": "startup", "text": text, "sent": ok, "detail": detail})

    # ---------- commandes du bot, page Idées ----------
    def radar_view(self) -> dict | None:
        """État du radar pour la page Idées : lecture des cryptos, vagues, prochaine clôture, et les faits de chaque paire (avec les mots du message)."""
        r = self.app.service.radar
        if r is None:
            return None
        facts = {}
        for sym in r.pairs:
            p = r.pair(sym)
            if p:
                facts[sym] = {k: {"pts": p[k]["pts"], "max": p[k]["max"], "need": p[k]["need"], "lines": [list(x) for x in ideacard.facts({"setup": k, "m": p["m"], "facts": p[k]["facts"]})]}
                              for k in sw.SIDE}
        return {**r.status(), "waves": r.waves(), "facts": facts}

    def lines(self) -> str:
        """/idees : les idées encore ouvertes, une par ligne, avec leur plan."""
        L, s = self.opens(), self.app.service
        if not L:
            return f"Aucune idée en cours. Elles sont rares ({sw.MONTH_MAX} par mois au plus) : tu les reçois ici, même si elles sont nées terminal éteint."
        return "Idées en cours :\n" + "\n".join(ideacard.line(t, s.last_price(t["symbol"])) for t in L)

    def status_lines(self, now: int) -> list:
        """/etat : le rythme, les idées en cours et où en sont les vagues."""
        d, v = self.app.desk, self.radar_view()
        if not self.app.cfg.signal_on:
            return ["Idées de trade : coupées dans les réglages."]
        p, n = d.pace(now), len(self.opens())
        L = [f"Idées : {p['sent']} reçue{'s' if p['sent'] > 1 else ''} en 30 jours ({p['cap']} au plus), {n or 'aucune'} en cours."]
        return L + (ideacard.wave_lines(v) if v and v["cursor"] else ["Radar des idées : " + (v["error"] or v["state"]) + "."] if v else [])
