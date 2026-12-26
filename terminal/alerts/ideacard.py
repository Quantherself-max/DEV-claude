"""V72 : le message d'une idée de trade : une image (le graphique avec le plan, les faits, la vague, les chances mesurées) et une légende courte qui
dit quoi faire et pourquoi. Aussi les messages de suivi, le récapitulatif des idées manquées et le mot de démarrage.

Rien n'est inventé : chaque ligne vient de la fiche de l'idée (alerts/trades.py) ou du contexte lu au moment de l'envoi (`gather`) ; ce qui n'a pas
pu être lu n'est pas affiché. « À savoir », hors de la note : les flux des ETF (104 idées depuis 2024 : 61 % de gagnants quand ils vont dans le même
sens, 64 % quand ils vont contre), le côté piégé (effet trop faible), les chances d'après les options et les annonces à venir (pas mesurées : aucun
historique complet). Heures : Paris. Dessin en Python pur (alerts/dessin.py)."""
from __future__ import annotations
from bisect import bisect_left
from datetime import datetime, timezone

from alerts.macrocard import ACC, AMB, BG, DN, DN_T, GREY, JOURS, LINE, LINE2, MOIS, MUT, PANEL, RAISE, TEXT, TEXT2, UP, UP_T, ev_name, nb
from engine import signals as sg
from engine import swing as sw
from engine.explain import paris_offset_h

from .dessin import Toile

H1, H4, DAY = sw.HOUR, sw.H4, sw.DAY
WORD = {"long": "achat", "short": "vente"}
DOT = {"long": "🟢", "short": "🔴"}
LATE_SAY = 30 * 60_000                   # au-delà, le message dit que l'idée est née plus tôt
SEEN_SAY = 15 * 60_000                   # au-delà, une étape de suivi est datée
VIOLET = "#a78bfa"
BACK_DAYS = 26                           # passé montré sur le graphique
W, X0, CW = 1080, 36, 1008               # largeur de l'image, marge, largeur des cartes
VW = (("W", "semaine", ACC), ("M", "mois", VIOLET), ("Q", "trimestre", AMB))
FAMILY = {"Quant": ACC, "VWAP": AMB, "Tendance": VIOLET, "Macro": UP_T, "Options": DN_T}
ETF = {"BTCUSDT": "BTC", "ETHUSDT": "ETH", "SOLUSDT": "SOL"}


# ---------- petits formats ----------
def base(sym: str) -> str:
    return str(sym).replace("USDT", "")


def px(x) -> str:
    return sg.fmt_price(x) + " $"


def pct(x, d=1) -> str:
    return nb(x, d, sign=True) + " %"


def when(ms, hour=True) -> str:
    """« mer. 24 déc. à 17 h », heure de Paris."""
    d = datetime.fromtimestamp(ms / 1000 + paris_offset_h(int(ms)) * 3600, timezone.utc)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}" + (f" à {d.hour} h{f' {d.minute:02d}' if d.minute else ''}" if hour else "")


def ago(ms) -> str:
    h = ms / H1
    return f"{max(1, round(h * 60))} min" if h < 1 else f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} jours"


def usd(v) -> str:
    """Montant en dollars, signé : « +412 M$ », « −1,3 Md$ »."""
    return nb(v / 1e9, 1, sign=True) + " Md$" if abs(v) >= 9.95e8 else nb(v / 1e6, 0, sign=True) + " M$"


def accounts(ratio) -> float:
    """Rapport comptes acheteurs / vendeurs -> part des comptes à l'achat, en %."""
    return ratio / (1.0 + ratio) * 100.0


def move(t, p) -> float:
    """Gain (+) ou perte (−) en % du prix entre l'entrée et p, dans le sens de l'idée."""
    return (p / t["entry"] - 1.0) * 100.0 * (1 if t["side"] == "long" else -1)


def name(t) -> str:
    return f"{WORD[t['side']].upper()} {base(t['symbol'])}"


# ---------- pourquoi ----------
def facts(t: dict) -> list:
    """[(réuni : vrai, faux ou None si inconnu, famille, phrase courte, valeur)], dans l'ordre de la règle. Un fait qui manque dit ce qui est vrai à
    la place (« La bourse américaine monte »)."""
    m, sell = t.get("m") or {}, t["setup"] == "acheteurs"
    v = lambda k, f: "" if m.get(k) is None else f(m[k])
    big = lambda x: pct(x, 0 if abs(x) >= 10 else 1)
    PH = {"crowd": ("Quant", "La foule est à l'achat", "La foule n'est pas assez à l'achat") if sell else ("Quant", "La foule n'est pas encore à l'achat", "La foule est déjà à l'achat"),
          "fund": ("Quant", "Les acheteurs paient pour tenir", "Les acheteurs paient peu pour tenir"),
          "cvd7": ("Quant", "Les acheteurs sont les plus pressés", "Les vendeurs sont les plus pressés"),
          "oi7": ("Quant", "Pas trop de levier ajouté", "Beaucoup de levier ajouté"),
          "vwQ": ("VWAP", "Prix sous la VWAP du trimestre", "Prix au-dessus de la VWAP du trimestre") if sell else ("VWAP", "Prix au-dessus de la VWAP du trimestre", "Prix sous la VWAP du trimestre"),
          "btcW": ("VWAP", "Bitcoin sous sa VWAP de la semaine", "Bitcoin au-dessus de sa VWAP de la semaine") if sell else
                  ("VWAP", "Bitcoin au-dessus de sa VWAP de la semaine", "Bitcoin pas au-dessus de sa VWAP de la semaine"),
          "btcM": ("VWAP", "Bitcoin au-dessus de sa VWAP du mois", "Bitcoin pas au-dessus de sa VWAP du mois"),
          "btc30": ("Tendance", "Le Bitcoin n'a plus d'élan", "Le Bitcoin a encore de l'élan") if sell else ("Tendance", "Le Bitcoin monte", "Le Bitcoin ne monte pas"),
          "spx": ("Macro", "La bourse américaine n'aide pas", "La bourse américaine monte") if sell else ("Macro", "La bourse américaine tient", "La bourse américaine baisse"),
          "dvol": ("Options", "Les options sont encore calmes", "Les options ne sont plus calmes")}
    VAL = {"crowd": v("crowd", lambda x: f"{nb(accounts(x))} % des comptes"), "fund": v("fund", lambda x: f"{pct(x, 0)} par an"), "cvd7": v("cvd7", lambda x: f"{pct(x * 100)} du volume"),
           "oi7": v("oi7", lambda x: f"{big(x * 100)} en 7 jours"), "vwQ": v("pQ", big), "btcW": v("bpW", big), "btcM": v("bpM", big),
           "btc30": v("bMove30", lambda x: f"{big(x * 100)} en 30 jours"), "spx": v("spx5", lambda x: f"{pct(x)} en 5 séances"),
           "dvol": v("dvr", lambda x: f"plus calmes que {nb((1 - x) * 100)} % de l'année" if x < 0.5 else f"plus agitées que {nb(x * 100)} % de l'année")}
    F = t.get("facts") or {}
    return [(F.get(k), PH[k][0], PH[k][2 if F.get(k) is False else 1], VAL[k]) for k, *_ in sw.FACTS[t["setup"]]]


def reason(t: dict) -> str:
    """Pourquoi cette idée, en deux phrases."""
    n, b, ev = len(t.get("wave") or []), base(t["symbol"]), t.get("ev")
    if t["setup"] == "acheteurs":
        a = (f"{b} vient de casser son creux ({px(ev['lvl'])}) pendant que de nouvelles positions s'ouvraient ({pct(ev['oi'] * 100)})" if ev else
             f"{n} cryptos sur {len(sw.UNIVERSE)} ont cassé leur creux en 3 jours pendant que des acheteurs ajoutaient du levier")
        return a + " : ces acheteurs sont piégés. En fermant, ils vendent, et le prix descend encore."
    a = (f"{b} vient de casser son sommet ({px(ev['lvl'])}) avec des acheteurs pressés" if ev else
         f"{n} cryptos sur {len(sw.UNIVERSE)} ont cassé leur sommet en 3 jours avec des acheteurs pressés")
    calm = (t.get("facts") or {}).get("oi7")
    return a + " : le marché entier pousse dans le même sens" + (", sans excès de levier." if calm else ".")


def context(ctx: dict, t: dict) -> list:
    """« À savoir » : ce qui n'est pas compté dans la note, une phrase chacun."""
    out, e, o, p = [], ctx.get("etf"), ctx.get("opt"), ctx.get("trap")
    if e:
        out.append(f"ETF {e['name']} : {usd(e['sum'])} en {len(e['days'])} séances.")
    if o:
        out.append(f"Options : {nb(o['tp1'] * 100)} % de chances de voir l'objectif 1 d'ici la fin, {nb(o['stop'] * 100)} % de voir le stop.")
    if p:                                                                       # engine/piege.py : positions à levier prises depuis 30 jours
        lost = 100 * (p["loss"] if p["side"] > 0 else 1.0 - p["loss"])
        out.append(f"Levier : personne n'est piégé, l'entrée moyenne du mois est à {px(p['entry'])}." if not p["side"] else
                   f"Levier : {'acheteurs' if p['side'] > 0 else 'vendeurs'} piégés, {nb(lost)} % de leurs positions du mois perdent (entrée moyenne {px(p['entry'])}).")
    if ctx.get("news"):                                                          # V74 : en tête, donc la dernière retirée si le message déborde
        out.insert(0, news(ctx["news"], t))
    ev = ctx.get("events") or []
    if ev:
        out.append("Annonces : " + ", ".join(f"{x['name']} {when(x['t'], False)}" for x in ev[:2]).rstrip(".") + ".")
    return out


def news(n: dict, t: dict) -> str:
    """V74 : la nouvelle la plus importante des trois derniers jours sur cette crypto, ce que le prix a fait autour, et si elle va avec ou contre l'idée."""
    if not n.get("title"):
        return f"Actualité : aucune grosse nouvelle vérifiée sur {base(t['symbol'])} depuis {n['days']} jours."
    way = 1 if t["side"] == "long" else -1
    return f"Actualité : « {n['title']} » ({n['who']}, {n['ago']}{', ' + n['check'] if n.get('check') else ''})" + (f", {n['did']}" if n.get("did") else "") + \
        (" : elle va dans le sens de l'idée." if n["sense"] == way else " : elle va contre l'idée." if n["sense"] == -way else ".")


def alarm(ctx: dict, t: dict) -> list:
    """Avertissement en tête du message quand une nouvelle majeure va contre l'idée."""
    n = ctx.get("news") or {}
    return ["", "⚠️ Une nouvelle majeure va contre cette idée : mets moins gros, ou attends la prochaine."] if n.get("level") == 3 and n.get("sense") == (-1 if t["side"] == "long" else 1) else []


def odds(t: dict, ctx: dict):
    """Chances mesurées dans le sens de cette idée (les achats tiennent mieux que les ventes), baissées si elle est prise en retard au prix du marché.
    V74 : une crypto hors des 31 (ZEC) a sa mesure à elle, les deux sens ensemble : trop peu de trades pour les séparer."""
    c = ctx.get("chance")
    if not c:
        return None
    name = base(t.get("symbol") or "")
    own = (c.get("alone") or {}).get(name)
    s, h = own or (c.get("sides") or {}).get(t["side"]) or c, (t["created"] - t["signalT"]) / H1
    cut = next((-d for a, d in reversed(c.get("late") or []) if h >= a), 0) if t["entryType"] != "limite" else 0
    return {"win": s["win"] - cut, "base": s["win"], "cut": cut, "h": h, "r": s["r"], "n": s["n"], "years": (own or c)["years"], "only": name if own else ""}


def chance(t: dict, ctx: dict) -> str:
    c = odds(t, ctx)
    if not c:
        return ""
    like = f"Sur 100 trades sur {c['only']} seule, {c['base']} ont gagné ({c['years']}, {c['n']} trades seulement, sans tricher sur le passé)" if c["only"] else \
        f"Sur 100 {WORD[t['side']]}s comme celle-ci, {c['base']} ont gagné ({c['years']}, sans tricher sur le passé)".replace("achats comme celle-ci", "achats comme celui-ci")
    return like + (
        f" ; prise {ago(c['h'] * H1)} après, compte plutôt {c['win']}." if c["cut"] else ".")


def size_line(t: dict) -> str:
    """Levier à ne pas dépasser, et taille pour risquer 1 % du capital."""
    sp = abs(t["stop"] / t["entry"] - 1.0) * 100.0
    top = max(1, int(100.0 / (2.0 * sp + 0.4)))                               # la liquidation reste deux fois plus loin que le stop
    return f"Levier {top} au plus. Pour risquer 1 % de ton capital : position de {nb(100.0 / sp)} % du capital."


# ---------- textes ----------
def _head(t: dict, now: int) -> str:
    born = t["signalT"]
    late = f", il y a {ago(now - born)}" if now - born > LATE_SAY else ""
    return f"{DOT[t['side']]} {name(t)} · {sw.NAME[t['setup']].lower()}\nNée le {when(born)}{late} · {t['pts']} faits sur {t['max']}"


def _plan(t: dict, now: int) -> list:
    order = t["entryType"] == "limite"
    word = WORD[t["side"]]
    L = ([f"➡️ Ordre à poser : {word} limite à {px(t['entry'])}", f"Le prix est déjà à {px(t['px0'])} : ne cours pas après. Ordre valable jusqu'au {when(t['validUntil'])} ; "
          f"retire-le si {px(t['tp1'])} est touché avant."] if order else [f"➡️ Entrée : maintenant, vers {px(t['entry'])}"])
    end = when(t["until"])
    return L + [f"🛑 Stop : {px(t['stop'])} ({pct(move(t, t['stop']))})",
                f"🎯 Objectif 1 : {px(t['tp1'])} ({pct(move(t, t['tp1']))}) → ferme la moitié, stop à l'entrée",
                f"🏁 Objectif 2 : {px(t['tp2'])} ({pct(move(t, t['tp2']))}) → ferme le reste",
                f"⏳ Sinon, sors au prix du marché le {end}"]


def caption(t: dict, ctx: dict, now: int) -> str:
    """Légende de l'image : 1 024 caractères au plus. Le plan d'abord ; ce qui déborde est retiré en partant de la fin."""
    know = context(ctx, t)
    tail = [chance(t, ctx), size_line(t)]
    while True:
        text = "\n".join([_head(t, now), *alarm(ctx, t), "", *_plan(t, now), "", "Pourquoi : " + reason(t)] + (["", "À savoir : " + " ".join(know)] if know else []) + ["", *[x for x in tail if x]])
        if sg.size16(text) <= 1024 or not know:
            return sg.clip(text)
        know.pop()


def text(t: dict, ctx: dict, now: int) -> str:
    """Le même message sans image, avec tous les faits : part quand l'image n'a pas pu être dessinée, et reste dans le journal."""
    mark = {True: "✅", False: "✖️", None: "▫️"}
    L = [_head(t, now), *alarm(ctx, t), "", *_plan(t, now), "", "Pourquoi : " + reason(t)]
    L += [f"{mark[ok]} {what}" + (f" ({v})" if v else " (pas lu)") for ok, _, what, v in facts(t)]
    L += ["", f"La vague : {', '.join(base(s) for s in t.get('wave') or [])}."]
    know = context(ctx, t)
    if know:
        L += ["", "À savoir (pas compté dans la note) :"] + [f"• {x}" for x in know]
    return "\n".join(L + ["", *[x for x in (chance(t, ctx), size_line(t)) if x]])


def warning(t: dict, now: int, opens: list) -> str:
    """Idée dans l'autre sens que tes trades : alerte de prudence, pas une idée."""
    mine = "short" if t["side"] == "long" else "long"
    how = "à l'achat" if mine == "long" else "à la vente"
    L = [f"🛡 Prudence sur tes {mine}s {base(t['symbol'])}", f"Le terminal voit une {WORD[t['side']]} ({sw.NAME[t['setup']].lower()}, {t['pts']} faits sur {t['max']}). Tu ne trades qu'{how} : "
         "ce n'est pas une idée pour toi, c'est un signal de prudence.", "",
         f"Le marché peut aller chercher {px(t['tp1'])}, puis {px(t['tp2'])}. L'alerte est fausse si le prix {'repasse sous' if t['side'] == 'long' else 'repasse au-dessus de'} {px(t['stop'])}."]
    L += [f"Ton idée du {when(o['created'])} court toujours : garde son stop ({px(o['stop'])}), ne le recule pas." for o in opens]
    return "\n".join(L + ["", "Pourquoi : " + reason(t)])


def against(opens: list) -> str:
    """En tête d'une idée quand une idée d'une version d'avant court encore dans l'autre sens."""
    who = " et ".join(f"{'ton achat' if o['side'] == 'long' else 'ta vente'} {base(o['symbol'])} du {when(o['created'], False)}" for o in opens[:2])
    return f"⚠️ Dans l'autre sens que {who}, encore en cours : ne tiens pas les deux sans l'avoir décidé."


def recap(gone: list, now: int) -> str:
    """Idées nées terminal éteint (ou Telegram injoignable) et devenues trop avancées pour entrer."""
    n = len(gone)
    L = [f"📋 {n} idée{'s' if n > 1 else ''} née{'s' if n > 1 else ''} sans toi, trop tard pour entrer" if n > 1 else "📋 Une idée est née sans toi, trop tard pour entrer"]
    for x, got in gone:
        at = f" le {when(got['at'])}" if got.get("at") else ""
        end = {"stop": f"stop ({px(x['stop'])}) touché{at}", "tp1": f"objectif 1 ({px(x['tp1'])}) déjà touché{at}", "contre": f"le prix ({px(got['price'])}) est presque au stop ({px(x['stop'])})",
               "vieux": f"plus de {sw.LATE_H // 24} jours, le prix est à {px(got['price'])}"}[got["code"]]
        L.append(f"• {WORD['long' if x['side'] > 0 else 'short'].capitalize()} {base(x['sym'])} à {px(x['entry'])}, née le {when(x['t'])} : {end}.")
    return "\n".join(L + ["Rien à faire. La prochaine t'arrivera à l'heure si le terminal tourne, ou au prochain démarrage."])


def result(t: dict) -> str:
    """« +0,50 fois le risque, soit +2,6 % sur le prix »."""
    from alerts.trades import r_of
    r = r_of(t)
    if r is None:
        return ""
    return f"{nb(r, 2, sign=True)} fois le risque, soit {pct(r * abs(t['stop'] / t['entry'] - 1) * 100)} sur le prix"


def follow(t: dict, kinds: list, now: int, price=None) -> str:
    """Message de suivi : la dernière étape, ce qu'il faut faire, et les étapes d'avant si le terminal les a retrouvées en même temps."""
    k, e = kinds[-1], px(t["entry"])
    at = {"fill": t.get("filledAt"), "tp1": t.get("tp1At")}
    T = at.get(k) or t.get("endAt") or now
    late = now - T > SEEN_SAY
    cur = f" (prix actuel : {px(price)})" if price and late else ""
    head = {"fill": f"✅ Ordre exécuté · {name(t)} à {e}", "tp1": f"🎯 Objectif 1 touché · {name(t)} ({px(t['tp1'])}, {pct(move(t, t['tp1']))})",
            "tp2": f"🏁 Objectif 2 touché · {name(t)} ({px(t['tp2'])}, {pct(move(t, t['tp2']))})", "tp1_be": f"↩️ Retour à l'entrée · {name(t)} ({e})",
            "stop": f"🛑 Stop touché · {name(t)} ({px(t['stop'])}, {pct(move(t, t['stop']))})", "timeout": f"⌛ Fin des {sw.HOLD_H // 24} jours · {name(t)}",
            "missed": f"➖ Ordre à retirer · {name(t)}", "expired": f"➖ Ordre à retirer · {name(t)}", "nodata": f"❔ Fin inconnue · {name(t)}"}[k]
    L = [head]
    if late and k not in ("nodata",):
        L.append(f"C'était le {when(T)}, terminal éteint.")
    before = [f"• {'Ordre exécuté' if x == 'fill' else 'Objectif 1 touché'} le {when(at[x])}" for x in kinds[:-1] if at.get(x)]
    if before:
        L += ["Avant ça :"] + before
    now_ = "À faire maintenant, si ce n'est pas déjà fait" if late else "À faire"
    done = {"fill": f"{now_} : pose le stop à {px(t['stop'])}, une sortie de la moitié à {px(t['tp1'])} et du reste à {px(t['tp2'])}. Fin au plus tard le {when(t['until'])}.",
            "tp1": f"{now_} : ferme la moitié et mets le stop à ton entrée ({e}){cur}. Ce trade ne peut plus te faire perdre. Le reste vise {px(t['tp2'])}, au plus tard le {when(t['until'])}.",
            "tp2": f"Le reste sort ici{cur}. Idée terminée : {result(t)}.",
            "tp1_be": f"Le reste sort à ton entrée, sans perte{cur}. Idée terminée : {result(t)}.",
            "stop": f"L'idée était fausse : tout sort ici{cur}. Perte prévue : {result(t)}.",
            "timeout": f"Ni le stop ni le dernier objectif : ferme au prix du marché, vers {px(t.get('exitPx') or t['entry'])}{cur}. Idée terminée : {result(t)}.",
            "missed": f"L'objectif 1 ({px(t['tp1'])}) a été touché sans revenir à ton ordre ({e}). Retire-le, ne cours pas après le prix.",
            "expired": f"Le prix n'est pas revenu à ton ordre ({e}) en {sw.ORDER_H // 24} jours. Retire-le.",
            "nodata": f"Le terminal est resté éteint trop longtemps : les bougies de la fin ne sont plus disponibles. Fin prévue : le {when(t['until'])}. Ce trade ne compte pas."}[k]
    return "\n".join(L + [done])


def line(t: dict, price=None) -> str:
    """Une idée en cours sur une ligne : où elle en est, ce qui l'arrête, ce qu'elle vise et sa fin."""
    from alerts.trades import plan_end
    half, end = t["status"] == "tp1", plan_end(t)
    state = "ordre en attente à " + px(t["entry"]) if t["status"] == "pending" else (pct(move(t, price)) if price else "en position") + (", moitié déjà sortie" if half else "")
    goal = t["tp2"] if half and t.get("tp2") else t["tp1"]
    return f"• {name(t)} : {state} · stop {px(t['entry'] if half else t['stop'])}, objectif {px(goal)}" + (f", fin au plus tard le {when(end)}" if end else "")


def wave_lines(st: dict) -> list:
    """Où en sont les deux vagues. st : Radar.status() et Radar.waves()."""
    w = st.get("waves") or {}
    if not w:
        return []

    def say(k, wave, one):
        n, need = w[k]["n"], w[k]["need"]
        return f"{wave} en cours ({n} cryptos, il en faut {need})" if n >= need else f"{n} crypto{'s' if n > 1 else ''} sur {need} pour {one}"
    hot = any(x["n"] >= x["need"] for x in w.values())
    sell, buy = say("acheteurs", "vague de ventes", "une vente"), say("cassure", "vague d'achats", "un achat")
    return [f"Radar : {sell}, {buy}. " + ("Une idée peut naître si une de tes paires réunit assez de faits. " if hot else "") + f"Prochaine lecture à {when(st['next']).split(' à ')[-1]}."]


def hello(st: dict, trades: list, now: int, prices: dict, made: int = 0, error: str = "", on: bool = True) -> str:
    """Mot de démarrage : ce que le terminal a rattrapé, ce qui est en cours, où en sont les vagues. st : Radar.status() et Radar.waves()."""
    L = [f"✅ Terminal démarré · {when(now)}"]
    if not on:
        L.append("Idées de trade coupées (Réglages, rubrique Idées de trade).")
    elif error:
        L.append(f"⚠️ Les cryptos n'ont pas encore pu être lues ({error}). Nouvel essai chaque minute : une idée née entre-temps partira dès que ça repasse.")
    elif st.get("cursor"):
        L.append(f"{st['ok']} cryptos lues jusqu'au {when(st['cursor'])}. " + ("Pas de nouvelle idée." if not made else f"{made} idée{'s' if made > 1 else ''} envoyée{'s' if made > 1 else ''} juste avant ce message."))
    if trades:
        L += ["En cours :"] + [line(t, prices.get(t["symbol"])) for t in trades]
    return "\n".join(L + (wave_lines(st) if on and not error else []))


# ---------- contexte lu au moment de l'envoi ----------
def gather(t: dict, now: int, serie=None, etf=None, touch=None, events=None, chance=None, bad=None, trap=None, news=None) -> dict:
    """Ce qui accompagne l'idée. serie : engine/swing.Serie de la paire ; etf : photo de ingest/etf.py ; touch(prix, date) : chances d'après les
    options (engine/optview.py, Bitcoin seulement) ; events : annonces à venir (engine/macroview.upcoming) ; chance : mesure (reports/swing.json) ;
    trap : « Qui est piégé ? » (server.trap_page) ; news : la nouvelle à citer (Ideas.news).
    Une source absente ou trop vieille est laissée de côté ; une source illisible aussi, et son nom s'ajoute à la liste `bad`."""
    ctx = {"chance": chance, "events": []}
    if trap and trap.get("ready"):
        ctx["trap"] = {k: trap[k] for k in ("side", "loss", "entry")}
    if news:
        ctx["news"] = news

    def lines():
        S, i0 = serie, bisect_left(serie.t, now - BACK_DAYS * DAY)
        ctx["bars"] = [(int(S.t[i]), S.o[i], S.h[i], S.l[i], S.c[i]) for i in range(i0, len(S))]
        ctx["vw"] = {}
        for k, *_ in VW:                                                       # la ligne recommence à chaque semaine, mois ou trimestre
            seg, last = [], None
            for i in range(i0, len(S)):
                a, v = S.anchor(i, k), S.vwap_of(i, k)
                if v:
                    if a != last:
                        seg.append([])
                    seg[-1].append((S.end(i), v))
                    last = a
            ctx["vw"][k] = seg

    def flows():
        a = ((etf or {}).get("assets") or {}).get(ETF.get(t["symbol"])) or {}
        days = [(datetime.strptime(x["d"], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000, float(x["usd"])) for x in (a.get("daily") or [])[-15:]]
        if len(days) >= 5 and now - days[-1][0] < 7 * DAY:
            ctx["etf"] = {"name": a["name"], "days": days[-5:], "all": days, "sum": sum(v for _, v in days[-5:])}

    def odds():
        p = {k: touch(t[k], t["until"]).get("lived") for k in ("tp1", "stop")}
        if None not in p.values():
            ctx["opt"] = p

    def dates():
        ctx["events"] = [{"t": e["t"], "name": ev_name(e)} for e in sorted(events or [], key=lambda e: e["t"]) if e.get("impact") == 3 and now < e["t"] <= t["until"]][:4]
    for name, fn, ready in (("bougies", lines, serie is not None and len(serie) > 0), ("ETF", flows, etf), ("options", odds, touch is not None and t["symbol"] == "BTCUSDT" and t["until"] - now > 6 * H1),
                            ("agenda", dates, events)):
        try:
            if ready:
                fn()
        except Exception as e:
            if bad is not None:
                bad.append(f"{name} ({type(e).__name__})")
    return ctx


# ---------- image ----------
def _spread(ys: list, gap: float, lo: float, hi: float) -> list:
    """Écarte des étiquettes triées de haut en bas pour qu'elles ne se touchent pas."""
    out = []
    for y in ys:
        out.append(max(y, out[-1] + gap) if out else max(y, lo))
    over = out[-1] - hi if out else 0
    if over > 0:
        out[-1] = hi
        for i in range(len(out) - 2, -1, -1):
            out[i] = min(out[i], out[i + 1] - gap)
    return out


def _title(T, x, y, s, sub="", room=440):
    end = T.text(x, y, s, 27, TEXT, True)
    if sub:
        T.text(end + 12, y, T.fit(sub, 22, False, room - (end - x)), 22, MUT)


def _chart(T, t, ctx, now, y, h):
    T.card(X0, y, CW, h, PANEL, LINE)
    bars = ctx.get("bars") or []
    x0, x1, y0, y1 = X0 + 22, X0 + CW - 218, y + 74, y + h - 52
    tA, tB = min(now - BACK_DAYS * DAY, bars[0][0] if bars else now), t["until"]
    lv = [t["stop"], t["entry"], t["tp1"], t["tp2"]]
    lo, hi = min([b[3] for b in bars] + lv), max([b[2] for b in bars] + lv)
    pad = (hi - lo) * 0.04
    lo, hi = lo - pad, hi + pad
    X = lambda ms: x0 + (x1 - x0) * (ms - tA) / (tB - tA)
    Y = lambda p: y1 - (y1 - y0) * (p - lo) / (hi - lo)
    # légende
    x = X0 + 24
    x = T.text(x, y + 42, "Moyennes du prix payé (VWAP) :", 22, MUT) + 16
    one = datetime.fromtimestamp(now / 1000, timezone.utc).month % 3 == 1         # premier mois du trimestre : les deux lignes se confondent, celle du trimestre est par-dessus
    for k, lab, col in VW:
        T.rect(x, y + 32, 26, 5, col, 2.5)
        x = T.text(x + 34, y + 42, "trimestre, et mois en cours" if k == "Q" and one else lab, 22, TEXT2) + 24
    # dates
    d = datetime.fromtimestamp(tA / 1000, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
    while d < tB:
        w = datetime.fromtimestamp(d / 1000, timezone.utc)
        if w.weekday() == 0 and d > tA:
            T.rect(X(d), y0, 1, y1 - y0, LINE, 0, 0.8)
            if X(d) + 40 < x1 - 150 and X(d) - 40 > x0 - 20:
                T.text(X(d), y1 + 32, f"{w.day} {MOIS[w.month - 1]}", 20, MUT, anchor="m")
        d += DAY
    T.text(x1, y1 + 32, f"fin : {when(t['until'], False)[5:]}", 20, TEXT2, anchor="r")
    # zones du plan, de maintenant à la date de fin
    xn, e = X(now), Y(t["entry"])
    for p, col, a in ((t["stop"], DN, 0.20), (t["tp2"], UP, 0.17)):
        T.rect(xn, min(e, Y(p)), x1 - xn, abs(Y(p) - e), col, 0, a)
    # VWAP, puis bougies
    for k, _, col in VW:
        for seg in (ctx.get("vw") or {}).get(k) or []:
            pts = [(X(a), Y(v)) for a, v in seg if lo < v < hi]
            if len(pts) > 1:
                T.line(pts, 3, col, 0.95)
    if bars:
        cw = max(1.5, (X(H4) - X(0)) * 0.68)
        for a, o, hh, ll, c in bars:
            col, cx = (UP if c >= o else DN), X(a + H4 / 2)
            T.rect(cx - 0.75, Y(hh), 1.5, max(1, Y(ll) - Y(hh)), col)
            T.rect(cx - cw / 2, Y(max(o, c)), cw, max(1.5, abs(Y(o) - Y(c))), col)
    ev = t.get("ev")
    if ev and lo < ev["lvl"] < hi:                                              # le creux ou le sommet cassé
        xa, xb = max(x0, X(ev["t0"])), X(t["signalT"])
        T.line([(xa, Y(ev["lvl"])), (xb, Y(ev["lvl"]))], 2.5, TEXT2, 1.0, (9, 7))
        up = t["side"] == "short"
        far = xb - xa > 135                                                     # cassure toute fraîche : le nom se place avant le trait
        T.text(xa + 2 if far else xa - 8, Y(ev["lvl"]) + ((-10 if up else 26) if far else 7), "creux cassé" if up else "sommet cassé", 20, TEXT2, anchor="l" if far else "r")
    s = 1 if t["side"] == "long" else -1                                        # la bougie du signal
    T.tri(X(t["signalT"] - H4 / 2), Y(t["sigPx"]) + s * 36, 20, s > 0, TEXT)
    # niveaux
    T.rect(xn - 1, y0, 2, y1 - y0, LINE2)
    order = t["entryType"] == "limite"
    rows = sorted((("stop", "Stop", DN, DN_T), ("entry", "Ordre à poser" if order else "Entrée", TEXT, TEXT), ("tp1", "Objectif 1", UP, UP_T), ("tp2", "Objectif 2", UP, UP_T)), key=lambda r: Y(t[r[0]]))
    ys = _spread([Y(t[r[0]]) for r in rows], 64, y0 + 18, y1 - 26)
    for (k, lab, col, ink), yy in zip(rows, ys):
        yl = Y(t[k])
        T.line([(xn, yl), (x1, yl)], 3, col, 1.0, (12, 8) if k in ("tp1",) else None)
        T.line([(x1, yl), (x1 + 16, yy)], 2, col, 0.8)
        end = T.text(x1 + 24, yy - 4, lab, 21, TEXT2)
        if k != "entry":
            T.text(end + 9, yy - 4, pct(move(t, t[k])), 20, MUT)
        T.text(x1 + 24, yy + 23, sg.fmt_price(t[k]), 25, ink, True)
    if order and bars:
        T.circle(X(now), Y(t["px0"]), 8, AMB)
        T.text(X(now) + 14, Y(t["px0"]) + 7, "prix actuel", 20, AMB)


def _mark(T, x, y, ok):
    if ok:
        T.circle(x, y, 13, UP)
        T.line([(x - 6, y + 0.5), (x - 1.5, y + 5), (x + 6.5, y - 5)], 3, "#ffffff")
    elif ok is False:
        T.circle(x, y, 13, LINE2)
        T.line([(x - 4.5, y - 4.5), (x + 4.5, y + 4.5)], 2.6, MUT)
        T.line([(x - 4.5, y + 4.5), (x + 4.5, y - 4.5)], 2.6, MUT)
    else:
        T.circle(x, y, 13, RAISE)
        T.rect(x - 6, y - 1.5, 12, 3, GREY)


def _facts(T, t, F, y, h):
    T.card(X0, y, CW, h, PANEL, LINE)
    _title(T, X0 + 24, y + 46, f"Pourquoi : {t['pts']} faits réunis sur {t['max']}", room=CW - 48)
    for i, (ok, fam, what, v) in enumerate(F):
        yy = y + 90 + i * 44
        _mark(T, X0 + 38, yy - 8, ok)
        T.rect(X0 + 68, yy - 13, 9, 9, FAMILY[fam], 4.5)
        T.text(X0 + 86, yy, fam, 21, MUT)
        T.text(X0 + 200, yy, what, 25, TEXT if ok else MUT)
        T.text(X0 + CW - 24, yy, v or "pas lu", 24, TEXT2 if ok else MUT, bool(ok), "r")


def _chance(T, t, c, x, y, w, h):
    """Cent carrés : combien d'idées de ce genre ont gagné, mesuré en apprenant seulement sur les années d'avant."""
    T.card(x, y, w, h, PANEL, LINE)
    _title(T, x + 24, y + 46, f"Sur 100 trades sur {c['only']}" if c["only"] else "Sur 100 achats comme celui-ci" if t["side"] == "long" else "Sur 100 ventes comme celle-ci", room=w - 48)
    win, step, sq = int(round(c["win"])), (w - 48 + 5) / 20.0, (w - 48 + 5) / 20.0 - 5
    for i in range(100):
        a, b = divmod(i, 5)
        T.rect(x + 24 + a * step, y + 72 + b * step, sq, sq, UP if i < win else DN, 3, 1.0 if i < win else 0.75)
    yy = y + 72 + 5 * step + 28
    T.text(x + 24, yy, f"{win} gagnent", 25, UP_T, True)
    T.text(x + w - 24, yy, f"{100 - win} perdent", 25, DN_T, True, "r")
    T.text(x + 24, yy + 38, T.fit(f"Prise à l'heure : {c['base']}. {ago(c['h'] * H1)} après : {c['cut']} de moins." if c["cut"] else f"Gain moyen : {nb(c['r'], 2, sign=True)} fois le risque.", 21, False, w - 48),
           21, MUT)
    T.text(x + 24, yy + 68, T.fit(f"Mesuré sur {c['years']}, {c['n']} trades seulement." if c["only"] else f"Mesuré sur {c['years']}, sans tricher.", 21, False, w - 48), 21, MUT)


def _wave(T, t, x, y, w, h):
    n, col = len(t.get("wave") or []), DN if t["side"] == "short" else UP
    T.card(x, y, w, h, PANEL, LINE)
    _title(T, x + 24, y + 46, f"La vague : {n} cryptos sur {len(sw.UNIVERSE)}", room=w - 48)
    a, b = x + 24, y + 74
    for k, c in enumerate(t["wave"]):
        s = base(c).replace("1000", "")
        ww = T.width(s, 22, True) + 26
        if a + ww > x + w - 24:
            a, b = x + 24, b + 48
            if b + 38 > y + h - 80:
                T.text(x + w - 24, y + h - 52, f"et {n - k} autres", 21, TEXT2, True, "r")
                break
        T.rect(a, b, ww, 38, col, 10, 0.26)
        T.text(a + 13, b + 27, s, 22, TEXT, True)
        a += ww + 9
    T.text(x + 24, y + h - 52, "Même signal, en 3 jours.", 21, MUT)
    T.text(x + 24, y + h - 22, f"Il en faut au moins {sw.WAVE_N} pour qu'une idée parte.", 21, MUT)


def _etf(T, e, x, y, w, h):
    T.card(x, y, w, h, PANEL, LINE)
    _title(T, x + 24, y + 46, f"ETF {e['name']}", f"{usd(e['sum'])} en {len(e['days'])} séances", w - 48)
    V = [v for _, v in e["all"]]
    top, y0, y1 = max(abs(v) for v in V) or 1, y + 72, y + h - 48
    mid = y0 + (y1 - y0) * (max(max(V), 0) / ((max(max(V), 0) - min(min(V), 0)) or 1))
    k = (y1 - y0) / ((max(max(V), 0) - min(min(V), 0)) or top)
    bw = (w - 48) / len(V)
    for i, v in enumerate(V):
        hh = max(2, abs(v) * k)
        T.rect(x + 24 + i * bw + 2, mid - hh if v >= 0 else mid, bw - 4, hh, UP if v >= 0 else DN, min(3, hh / 2), 1.0 if i >= len(V) - 5 else 0.45)
    T.rect(x + 24, mid - 0.5, w - 48, 1, GREY)
    T.text(x + 24, y + h - 20, when(e["all"][0][0], False), 20, MUT)
    T.text(x + w - 24, y + h - 20, when(e["all"][-1][0], False), 20, MUT, anchor="r")


def _know(T, ctx, t, x, y, w, h):
    T.card(x, y, w, h, PANEL, LINE)
    o, yy = ctx.get("opt"), y + 46
    if o:
        _title(T, x + 24, yy, "Chances d'après les options", room=w - 48)
        for lab, v, col in (("Voir l'objectif 1", o["tp1"], UP), ("Voir le stop", o["stop"], DN)):
            yy += 44
            T.text(x + 24, yy, lab, 22, TEXT2)
            T.text(x + w - 24, yy, f"{nb(v * 100)} %", 24, TEXT, True, "r")
            T.rect(x + 24, yy + 10, w - 48, 8, RAISE, 4)
            T.rect(x + 24, yy + 10, max(8, (w - 48) * v), 8, col, 4)
        yy += 54
    ev = ctx.get("events") or []
    if ev:
        if not o:
            _title(T, x + 24, yy, "Annonces pendant le trade", room=w - 48)
            yy += 42
        for e in ev[:2 if o else 4]:
            T.rect(x + 24, yy - 13, 9, 9, AMB, 4.5)
            d = when(e["t"], False)
            T.text(x + 42, yy, T.fit(e["name"], 22, False, w - 78 - T.width(d, 22)), 22, TEXT2)
            T.text(x + w - 24, yy, d, 22, MUT, anchor="r")
            yy += 34


def image(t: dict, ctx: dict, now: int) -> bytes:
    """L'idée en une image de 1 080 pixels de large : le graphique et le plan, les faits, les chances mesurées, la vague, ce qu'il faut savoir."""
    F, c = facts(t), odds(t, ctx)
    left, right = ctx.get("etf"), ctx.get("opt") or ctx.get("events")
    hc, hf, hw = 590, 72 + 44 * len(F), 298
    hk = 236 if left or ctx.get("opt") else 76 + 34 * len(ctx["events"]) if right else 0
    H = 166 + hc + 16 + hf + 16 + hw + (16 + hk if hk else 0) + 74
    T, col = Toile(W, H, BG), DN if t["side"] == "short" else UP
    # en-tête
    word = WORD[t["side"]].upper()
    pw = T.width(word, 44, True) + 92
    T.rect(X0, 42, pw, 74, col, 18)
    T.tri(X0 + 40, 79, 30, t["side"] == "long", "#ffffff")
    T.text(X0 + 68, 95, word, 44, "#ffffff", True)
    end = T.text(X0 + pw + 24, 98, base(t["symbol"]), 58, TEXT, True)
    T.text(end + 26, 74, sw.NAME[t["setup"]], 30, TEXT, True)
    T.text(end + 26, 110, f"née le {when(t['signalT'])[5:]}", 25, MUT)
    T.text(W - X0, 74, "à tenir", 24, MUT, anchor="r")
    T.text(W - X0, 110, "3 jours à 2 semaines", 25, TEXT2, True, "r")
    y = 142
    _chart(T, t, ctx, now, y, hc)
    y += hc + 16
    _facts(T, t, F, y, hf)
    y += hf + 16
    half = (CW - 16) / 2
    if c:
        _chance(T, t, c, X0, y, half, hw)
        _wave(T, t, X0 + half + 16, y, half, hw)
    else:
        _wave(T, t, X0, y, CW, hw)
    y += hw
    if hk:
        y += 16
        if left:
            _etf(T, left, X0, y, half if right else CW, hk)
        if right:
            _know(T, ctx, t, X0 + half + 16 if left else X0, y, half if left else CW, hk)
        y += hk
    T.text(W / 2, y + 46, "Pose le stop et les sorties sur la bourse : le terminal n'est pas toujours allumé.", 25, TEXT2, anchor="m")
    return T.png()


def compose(t: dict, ctx: dict, now: int) -> tuple:
    """(image, légende, texte complet) d'une idée."""
    return image(t, ctx, now), caption(t, ctx, now), text(t, ctx, now)
