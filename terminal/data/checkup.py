"""V70 : contrôle permanent des données. Deux questions, posées en continu à tout ce que le terminal affiche :

À JOUR ? L'âge de la dernière donnée de chaque source, comparé à SON rythme (une minute de retard compte pour les bougies ; pas pour l'inflation).
JUSTE ? Le même chiffre obtenu par deux chemins différents doit être le même : une bougie d'une heure et ses douze bougies de 5 minutes, le volume
des transactions et celui des bougies, le profil dessiné et le volume de la période, l'historique livré et les bougies de Binance...

Rien n'est demandé au réseau ni au disque : tout vient de ce que le terminal a déjà en mémoire (quelques millisecondes par paire). Le résultat est
montré dans le menu d'état, en haut à droite de la page, et lu par la commande /etat de Telegram. Les fonctions du haut sont pures
(testées seules) ; gather() lit l'application."""
from __future__ import annotations
import time
from bisect import bisect_left, bisect_right

from . import fred as fred_mod

MIN, M5, H1, DAY = 60_000, 300_000, 3_600_000, 86_400_000
GROUPS = (("px", "Prix et bougies"), ("flow", "Flux et positions"), ("opt", "Options et autres bourses"), ("macro", "Macro et marché"),
          ("hist", "Historique"))
# jeux relus par data/external.py : (groupe, nom affiché, ((nom interne, âge maximal en secondes), ...))
EXT = (("opt", "Options et contrats datés (Deribit)", (("options", 1200), ("dvol", 2400), ("futures", 1200))),
       ("opt", "Funding et positions des autres bourses", (("perps", 900),)),
       ("macro", "Calendrier économique", (("calendar", 3 * 3600),)),
       ("macro", "Dollar, taux, actions, or", (("cross5", 1800), ("crossD", 4 * 3600))),
       ("macro", "Dominance du bitcoin", (("cg", 3600),)),
       ("macro", "Indice peur et avidité", (("fng", 4 * 3600),)),
       ("macro", "Altcoins contre bitcoin", (("alt", 3600), ("altD", 14 * 3600))),
       ("macro", "Chiffres officiels américains (FRED)", (("fred", 12 * 3600),)),
       ("macro", "Banque centrale américaine", (("fed", 12 * 3600),)),
       ("macro", "Prévisions du FMI", (("imf", 3 * 86400),)),
       ("macro", "Réseau bitcoin et historiques libres", (("opendata", 24 * 3600),)))
NEED = {"options": "derivs", "dvol": "derivs", "futures": "derivs", "perps": "derivs", "opendata": "derivs", "fed": "fed_text", "imf": "imf"}
VENUE = {"binance_perp": "Binance perpétuel", "binance_spot": "Binance comptant", "coinbase": "Coinbase", "bitstamp": "Bitstamp", "okx_perp": "OKX perpétuel",
         "okx_spot": "OKX comptant", "bybit_perp": "Bybit perpétuel", "bybit_spot": "Bybit comptant", "liq:binance": "liquidations Binance",
         "liq:bybit": "liquidations Bybit", "liq:okx": "liquidations OKX"}
FREQ_DAYS = {"D": 1, "W": 7, "M": 31, "Q": 92}            # écart normal entre deux chiffres officiels


def plain(error) -> str | None:
    """Une erreur technique dite simplement (le texte d'origine reste dans la bulle)."""
    e = str(error or "")
    if not e:
        return None
    low, part = e.lower(), "une partie seulement : " if "partiel" in e else ""
    for keys, text in ((("418",), "la bourse a mis l'adresse en pause quelques minutes ; reprise automatique"),
                       (("429", "too many"), "trop de demandes à la fois ; nouvel essai automatique"),
                       (("451", "403", "restricted"), "accès refusé par le site depuis ta connexion"),
                       (("404",), "page introuvable sur le site"),
                       (("injoignable", "urlerror", "timeout", "timed out", "connection", "getaddrinfo", "reset", "refused", "eof", "handshake"),
                        "le site ne répond pas ; nouvel essai automatique"),
                       (("500", "502", "503", "504"), "le site est en panne ; nouvel essai automatique")):
        if any(k in low for k in keys):
            return part + text
    return e.split(": ", 1)[-1][:110]


# ---------- à jour ? ----------
def source(key: str, name: str, age, limit: float, error=None, vital: bool = False, note=None, off=None, busy: bool = False, text=None) -> dict:
    """Une source. `age` : secondes depuis sa dernière donnée (None : jamais reçue) ; `limit` : au-delà, elle est en retard ; `off` : pourquoi elle
    est arrêtée exprès ; `busy` : elle est en train de rattraper son retard (terminal rallumé après une nuit) ; `vital` : sans elle, les prix et les
    niveaux affichés ne valent plus rien ; `text` : ce qu'on montre à la place de l'âge quand tout va bien."""
    if off:
        state = "off"
    elif age is None:
        state = "down" if error else "wait"
    else:
        state = "ok" if age <= limit else "wait" if busy else "late"
    return {"id": key, "name": name, "state": state, "age": None if age is None else max(0, round(age)), "limit": round(limit), "vital": vital,
            "error": str(error)[:200] if error and state in ("down", "late") else None, "why": plain(error) if state in ("down", "late") else None,
            "note": off or note, "text": text if state == "ok" else None}


def worst(parts: list) -> dict:
    """Une seule ligne pour plusieurs lectures de la même source : la plus mal en point décide."""
    return max(parts, key=lambda p: ("off", "ok", "wait", "late", "down").index(p["state"]))


def late_series(fred: dict, now: int) -> list:
    """Chiffres officiels dont la dernière valeur est trop vieille pour leur rythme : [(série, dernière date)]. La date d'un chiffre est la période
    mesurée ; il est publié `délai` jours après, le suivant un pas plus tard : au-delà, avec dix jours de marge, il en manque un."""
    out = []
    for sid, (_, freq, lag, _u) in fred_mod.SERIES.items():
        rows, step = fred.get(sid), FREQ_DAYS.get(freq)
        if not rows or step is None:
            continue
        t = rows[-1][0]
        if now - t > (step + lag + 10) * DAY:
            out.append((sid, t))
    return out


# ---------- juste ? ----------
def check(key: str, name: str, ok, text: str) -> dict:
    """Une vérification : ok = True, False, ou None (pas encore de quoi vérifier)."""
    return {"id": key, "name": name, "ok": ok, "text": text}


def close_to(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol * max(abs(a), abs(b), 1e-12)


def bars_agree(big: list, small: list, step: int, sub: int, now: int, n: int, tol: float = 1e-6) -> tuple:
    """Compare les n dernières bougies FERMÉES de `big` (pas `step`) à celles de `small` (pas `sub`) qui les composent.
    Rend (nombre comparé, écarts [(heure, quoi, grande, petites)])."""
    ts, seen, bad, k = [x.t for x in small], 0, [], step // sub
    for b in reversed(big):
        if b.t + step > now - 2 * MIN:                            # pas encore fermée, ou depuis trop peu : la bourse peut encore la corriger
            continue
        if seen >= n:
            break
        i = bisect_left(ts, b.t)
        part = small[i:i + k]
        if len(part) < k or part[0].t != b.t or part[-1].t != b.t + step - sub:
            continue                                              # des petites bougies manquent : c'est une autre vérification (holes)
        seen += 1
        for what, x, y, eps in (("ouverture", b.o, part[0].o, 1e-9), ("plus haut", b.h, max(p.h for p in part), 1e-9),
                                ("plus bas", b.l, min(p.l for p in part), 1e-9), ("clôture", b.c, part[-1].c, 1e-9),
                                ("volume", b.v, sum(p.v for p in part), tol), ("achats", b.tb, sum(p.tb for p in part), tol * 10)):
            if not close_to(x, y, eps):
                bad.append((b.t, what, x, y))
    return seen, bad


def holes(rows: list, step: int, since: int, now: int) -> tuple:
    """(bougies attendues, manquantes, heure du premier trou) depuis `since` (au plus tôt la première bougie connue)."""
    i = bisect_left([k.t for k in rows], since)
    part = rows[i:]
    if len(part) < 2:
        return 0, 0, None
    want = (part[-1].t - part[0].t) // step + 1
    miss = want - len(part)
    first = next((a.t + step for a, b in zip(part, part[1:]) if b.t - a.t > step), None) if miss > 0 else None
    return want, max(0, miss), first


def flow_agree(fp, m5: list, now: int, hours: int = 24) -> tuple:
    """Volume de l'empreinte des transactions contre celui des bougies, sur les heures finies dont toutes les transactions sont là.
    Rend (heures comparées, écart en %)."""
    ts, a, b, n = [k.t for k in m5], 0.0, 0.0, 0
    end = (now - 2 * MIN) // H1 * H1
    for h in range(end - hours * H1, end, H1):
        i = bisect_left(ts, h)
        part = m5[i:i + 12]
        if len(part) < 12 or part[0].t != h or part[-1].t != h + H1 - M5 or not fp.complete(h, h + H1):
            continue
        a, b, n = a + fp.volume(h, h + H1)[0], b + sum(k.v for k in part), n + 1
    return n, (a / b - 1.0) * 100.0 if b > 0 else 0.0


def long_agree(days: list, h1: list, now: int) -> tuple:
    """Jours de l'historique long [(numéro, clôture, volume)] contre les bougies d'une heure. Rend (jours comparés, écarts [(numéro, quoi)])."""
    ts, seen, bad = [k.t for k in h1], 0, []
    for d, c, v in days:
        i = bisect_left(ts, d * DAY)
        part = h1[i:i + 24]
        if len(part) < 24 or part[0].t != d * DAY or part[-1].t != d * DAY + 23 * H1 or (d + 1) * DAY > now:
            continue
        seen += 1
        if not close_to(part[-1].c, c, 1e-6):
            bad.append((d, "clôture"))
        elif not close_to(sum(k.v for k in part), v, 0.005):
            bad.append((d, "volume"))
    return seen, bad


# ---------- conclusion ----------
def num(n) -> str:
    """10224 -> « 10 224 » (espace fine insécable)."""
    return f"{n:,}".replace(",", "\u202f")


def signed(v: float, d: int = 2) -> str:
    """-0.012 -> « −0,01 »."""
    return f"{v:+.{d}f}".replace(".", ",").replace("-", "\u2212")


def ago(sec) -> str:
    """« 12 s », « 4 min », « 3 h », « 2 j »."""
    if sec is None:
        return "jamais"
    return f"{sec:.0f} s" if sec < 90 else f"{sec / 60:.0f} min" if sec < 5400 else f"{sec / 3600:.0f} h" if sec < 172_800 else f"{sec / 86400:.0f} j"


def verdict(sources: list, checks: list) -> dict:
    """État d'ensemble : « ok », « warn » (une donnée utile au trading manque ou ne colle pas), « info » (une source d'ambiance est en retard),
    « wait » (chargement) ou « bad » (les prix eux-mêmes sont arrêtés), avec les anomalies en clair, de la plus grave à la moins grave."""
    out = []
    for s in sources:
        if s["state"] in ("late", "down"):
            rank = 0 if s["vital"] else 1 if s["group"] in ("px", "flow") else 3
            out.append((rank, {"id": s["id"], "name": s["name"], "text": "rien reçu pour l'instant" if s["age"] is None else
                               f"dernière donnée il y a {ago(s['age'])}", "why": s["why"], "group": s["group"]}))
    for c in checks:
        if c["ok"] is False:
            out.append((2, {"id": c["id"], "name": c["name"], "text": c["text"], "why": None, "group": "check"}))
    out.sort(key=lambda x: x[0])
    top = out[0][0] if out else None
    loading = any(s["state"] == "wait" and s["group"] in ("px", "flow") for s in sources)
    state = "bad" if top == 0 else "warn" if top in (1, 2) else "wait" if loading else "info" if out else "ok"
    n = len(out)
    text = {"bad": "Prix arrêtés", "wait": "Chargement en cours", "ok": "Données à jour et justes"}.get(state) or \
        (f"{n} point{'s' if n > 1 else ''} à surveiller" if state == "warn" else f"À jour, sauf {n} source{'s' if n > 1 else ''} secondaire{'s' if n > 1 else ''}")
    return {"state": state, "text": text, "issues": [x for _, x in out], "sources": sum(1 for s in sources if s["state"] != "off"),
            "checks": sum(1 for c in checks if c["ok"] is not None)}


# ---------- lecture de l'application ----------
def gather(app, sym: str, wall: float | None = None) -> dict:
    """Contrôle complet d'une paire (et des sources communes) : {state, text, issues, groups: [{id, name, state, ok, of, rows}], checkList, redo}."""
    svc, cfg = app.service, app.cfg
    m = svc.markets[sym]
    s, now, wall = m.store, app.source.now_ms(), time.time() if wall is None else wall
    real = cfg.source == "binance"
    rows: list = []

    def add(group, key, name, age, limit, **k):
        rows.append({**source(key, name, age, limit, **k), "group": group})
    since = lambda t: None if not t else (now - t) / 1000.0        # âge d'une heure donnée par la bourse (ms)

    # --- prix et bougies ---
    feed = app.feed
    if feed is not None:
        p, c = feed.price.get(sym), (feed.clients or {}).get("trades")
        add("px", "live", "Prix en direct", wall - p[2] if p else None, 60, error=(c.last_error if c is not None and not c.connected else None) or
            ("aucune transaction reçue : le prix est lu toutes les secondes à la place" if p or wall - app.started > 60 else None))
    fresh = min(s.last_refresh, s.m1[-1].t + MIN if s.m1 else s.m5[-1].t + M5) if s.last_refresh and (s.m1 or s.m5) else None
    add("px", "bars", "Bougies", since(fresh), 90, error=svc.errors.get(sym) or s.m1_error, vital=True)
    at, errs = s.ctx_at, s.ctx["errors"]
    add("px", "spot", "Prix comptant", since(at.get("spot")), 180, error=errs.get("spot"))

    # --- flux et positions ---
    t = (app.trades or {}).get(sym)
    if t is not None:
        x = t.status()
        late = x["behindSec"] or 0
        add("flow", "trades", "Transactions une par une", x["behindSec"], 180, error=x["error"], busy=x["state"] == "rattrapage" and not x["error"],
            note=f"rattrapage en cours : encore {ago(late)} à lire" if x["state"] == "rattrapage" and late > 180 else
            f"{x['complete']} jour{'s' if x['complete'] > 1 else ''} sur {x['days']}" + ("" if x["complete"] >= x["days"] else f" ({x['state']})"))
    last5 = s.oi_t[-1] + M5 if s.oi_t else None
    good5 = last5 is not None and now - last5 <= 45 * MIN
    add("flow", "oi", "Intérêt ouvert (positions)", since(s.oi_now[0] if good5 and s.oi_now else last5), 45 * 60, error=s.oi_error)
    add("flow", "fund", "Funding", since(at.get("premium")), 300, error=errs.get("premium") or errs.get("funding"))
    ls = s.ctx["ls_global"]
    add("flow", "ls", "Comptes acheteurs et vendeurs", since(ls[-1][0]) if ls else None, 3600, error=errs.get("ls_global"))
    if feed is not None and (feed.clients or {}).get("liqs") is not None:
        c = feed.clients["liqs"]                                  # une liquidation peut se faire attendre : c'est la connexion qui compte
        add("flow", "liqs", "Liquidations en direct", 0 if c.connected else wall - c.last_msg if c.last_msg else None, 300, error=c.last_error or None, text="connecté")
    h = (app.heat or {}).get(sym)
    if h is not None:
        st = h.status()
        dead = [e["name"] for e in st.values() if not e["last"] or now - e["last"] > 1_500_000]
        main = st.get("binance") or next(iter(st.values()), {})
        add("flow", "heat", "Carnet d'ordres en couleurs", since(main.get("last")), 180, error=main.get("error") or h.loop_error,
            note="sans " + ", ".join(dead) if dead and len(dead) < len(st) else None)
    lm = (app.liqmaps or {}).get(sym)
    if lm is not None:
        fed = lm.map.fed if lm.map is not None else None
        add("flow", "liqmap", "Carte des liquidations", since(fed + H1) if fed else None, 3 * 3600, error=lm.state.get("error"))

    hy = getattr(app, "hyper", None)
    if hy is not None and hy.ctx.get(hy.coins.get(sym), 0) is not None:      # V73 : vraies positions (une paire absente d'Hyperliquid n'a rien à montrer)
        x, n = hy.status(), len(hy.rows(hy.coins[sym]))
        first = x["left"] > 0 or not x["read"]
        add("flow", "hyper", "Vraies positions (Hyperliquid)", None if x["quiet"] is None or x["age"] is None else max(x["quiet"], x["age"]), 900, error=x["error"] or (x["boardError"] if not x["board"] else None) or x["feedError"],
            busy=bool(first and x["read"] and not x["error"]), note=f"{n} positions" + (f", encore {x['left']} comptes à lire" if first and x["left"] else ""))

    nw = getattr(app, "actu", None)
    if nw is not None:                                           # V74 : actualité. Un journal muet n'empêche rien : c'est la dernière lecture réussie, toutes sources confondues, qui compte
        feeds, last = nw.sources(), max((f["ok"] or 0 for f in list(nw.feeds)), default=0)
        dead = [f["name"] for f in feeds if not f["good"]]
        add("macro", "news", "Actualité", since(last or None), 900, error=next((f["error"] for f in feeds if f["error"]), None) if len(dead) == len(feeds) else None,
            note=f"{len(feeds) - len(dead)} source{'s' if len(feeds) - len(dead) > 1 else ''} sur {len(feeds)}" if nw.first_pass and len(dead) < len(feeds) else None)

    # --- options, autres bourses, macro ---
    ext = svc.ext
    for group, name, parts in EXT if ext is not None else ():
        got = []
        for key, limit in parts:
            need, u = NEED.get(key), ext.updated.get(key)
            if need is None or (ext.derivs_on if need == "derivs" else hasattr(ext.p, need)):
                got.append(source(parts[0][0], name, wall - u if u else None, limit, error=ext.errors.get(key) or (ext.errors.get("opendata_work") if key == "opendata" else None)))
        if got:
            rows.append({**worst(got), "group": group})
    v = getattr(app, "options", None)
    if v is None and sym == "BTCUSDT" and getattr(app, "options_error", None):
        add("opt", "optflow", "Échanges d'options un par un", None, 1200, error=app.options_error)
    if v is not None and sym == "BTCUSDT":                        # V71 : flux d'options
        f, d, left = v.f, v.desk, v.f.left()
        known = d.known() if d.rows else 0.0
        add("opt", "optflow", "Échanges d'options un par un", since(d.last_t()), 1200, error=f.error or d.error)
        done = not left and known >= 0.98
        if f.depth and (done or f.past["error"] or left or d.rows):
            add("opt", "optpast", "Archives des options", 0 if done or not f.past["error"] else None, 60, error=f.past["error"], text="tout est lu" if done else "lecture en cours",
                note=f"positions connues à {100 * known:.0f} %" + (f", encore {left} jour{'s' if left > 1 else ''} à lire" if left else ""))
        if f.ibit is not None:                                     # New York ferme la nuit, le week-end et les jours fériés : quatre jours sans lecture au plus
            t = f.ibit.read_t
            add("opt", "ibit", "Options sur l'ETF de BlackRock", since(t), 4 * 86400, error=f.ibit.error)
    if app.cex is not None and sym == "BTCUSDT":
        st = app.cex.status()["sources"]
        dead = [k for k, v in st.items() if not v["alive"]]
        add("opt", "cex", "Liquidations et gros ordres par bourse", 0 if len(dead) * 2 <= len(st) else None, 300,
            error=(st[dead[0]]["error"] or "aucune connexion") if dead else None,
            note=("aucun flux" if len(dead) == len(st) else "sans " + ", ".join(VENUE.get(k, k) for k in dead)) if dead else None,
            text=f"{len(st) - len(dead)} flux sur {len(st)}")
    q = app.quant
    if q is not None:
        got = [q.fetched[k] for k in (f"intérêt ouvert {sym}", f"bougies horaires perp {sym}", f"bougies horaires spot {sym}") if k in q.fetched]
        on = q.active and sym in q.wanted
        mine = next((f"{k} : {v}" for k, v in q.errors.items() if sym in k), None)
        add("flow", "quant", "Page Quant", since(min(got)) if got else None, 300, error=mine, off=None if on else "se met à jour quand tu l'ouvres")

    # --- historique ---
    L = m.long
    if L is not None and L.ready:
        x = L.status()
        add("hist", "long", "Historique long", since((L.last_day() + 1) * DAY), 26 * 3600, error=x["error"], text="jusqu'à hier",
            note=f"{num(x['days'])} jours, depuis le {fr_date(x['first'])}")
    hist = [v.status() for k, v in (app.trades or {}).items() if k.startswith(sym + ":hist")]
    if hist:
        x = min(hist, key=lambda y: y["complete"])
        add("hist", "sizes", "Flux par taille d'ordre", 0 if x["complete"] >= x["days"] - 1 else None, 60, error=x["error"], text=f"{x['complete']} jours",
            note=None if x["complete"] >= x["days"] - 1 else f"{x['complete']} jours sur {x['days']} : lecture en cours")

    checks, redo = _checks(app, m, sym, now, wall, real)
    out = verdict(rows, checks)
    groups = []
    for gid, name in GROUPS:
        part = [{k: v for k, v in r.items() if k != "group"} for r in rows if r["group"] == gid]
        if part:
            bad = [r for r in part if r["state"] in ("late", "down")]
            groups.append({"id": gid, "name": name, "rows": part, "state": "late" if bad else "wait" if any(r["state"] == "wait" for r in part) else "ok",
                           "ok": sum(1 for r in part if r["state"] == "ok"), "of": sum(1 for r in part if r["state"] != "off")})
    return {"ready": m.ready, "symbol": sym, "t": now, **out, "groups": groups, "checkList": checks, "redo": redo}


def fr_date(iso) -> str:
    return "/".join(reversed(str(iso).split("-"))) if iso else "?"


def hour_of(t: int) -> str:
    from engine.explain import paris
    return paris(t)


def _checks(app, m, sym: str, now: int, wall: float, real: bool) -> tuple:
    """([vérifications], heure à partir de laquelle relire les bougies, ou None)."""
    s, svc, out, redo = m.store, app.service, [], []
    for key, name, big, small, step, sub, n in (("h1m5", "Bougies d'une heure = 12 bougies de 5 min", s.h1, s.m5, H1, M5, 48),
                                                ("m5m1", "Bougies de 5 min = 5 bougies d'une minute", s.m5, s.m1, M5, MIN, 288)):
        seen, bad = bars_agree(big[-n - 3:], small[-(n + 4) * (step // sub):], step, sub, now, n)
        redo += [min(b[0] for b in bad)] if bad else []
        out.append(check(key, name, (not bad) if seen else None, "pas encore de quoi comparer" if not seen else f"{num(seen)} bougies comparées, aucun écart" if not bad else
                         f"{len(bad)} écart{'s' if len(bad) > 1 else ''} sur {seen} bougies ; le dernier {hour_of(bad[0][0])} ({bad[0][1]} {bad[0][2]:g} contre {bad[0][3]:g}) : "
                         "bougies relues automatiquement"))
    want = miss = 0
    first = []
    for bars, step, since in ((s.h1, H1, now - 30 * DAY), (s.m5, M5, now - 28 * DAY), (s.m1, MIN, now - DAY)):
        a, b, f = holes(bars, step, since, now)
        want, miss = want + a, miss + b
        first += [f] if f else []
    redo += first
    known = bool(first) and all(f in s.redone for f in first)       # déjà relues : la bourse n'a rien pour ces minutes (maintenance)
    out.append(check("holes", "Aucune bougie manquante", (miss == 0 or known) if want else None, f"{num(want)} bougies attendues sur 30 jours, toutes là" if not miss else
                     f"{miss} bougie{'s' if miss > 1 else ''} absente{'s' if miss > 1 else ''} chez Binance aussi (à partir du {hour_of(min(first))})" if known else
                     f"{miss} bougie{'s' if miss > 1 else ''} manquante{'s' if miss > 1 else ''} à partir du {hour_of(min(first))} : relues automatiquement"))
    v = getattr(app, "options", None)
    if v is not None and sym == "BTCUSDT":                        # V71 : ce qui compte est qu'aucun échange ne manque : lire autant que Deribit annonce, ou plus
        x = v.volumes()
        out.append(check("optvol", "Échanges d'options : aucun ne manque", (x[0] >= 0.97 * x[1] or x[1] < 50) if x else None,
                         f"{num(round(x[0]))} BTC lus sur 24 h, {num(round(x[1]))} annoncés par Deribit" if x else "pas encore de quoi comparer"))
    fp = m.fp
    if fp is not None:
        n, gap = flow_agree(fp, s.m5[-320:], now)
        out.append(check("flow", "Transactions = volume des bougies", (abs(gap) <= 0.5) if n else None, f"{n} heure{'s' if n > 1 else ''} : écart de {signed(gap, 3)} %" if n
                         else "transactions en cours de lecture"))
    if m.ready:
        with svc.lock:
            p = m.session_profile("W")
        if p and p.get("rows"):
            v = sum(r[1] for r in p["rows"])
            vols = [sum(k.v for k in cs if k.t >= p["start"]) for cs in (s.m5[-2100:] if s.m5 and s.m5[0].t <= p["start"] else [], s.h1[-200:])]
            w = next((x for x in vols if x), 0.0)
            gap = min(((v / x - 1.0) * 100.0 for x in vols if x), key=abs, default=0.0)      # quelques minutes absentes chez Binance : les heures font foi
            late = max(0.0, (now - p["start"]) / (7 * DAY))       # le profil est refait une fois par minute : en début de semaine, une minute pèse plus
            out.append(check("prof", "Profil de la semaine = volume de la semaine", abs(gap) <= (0.5 if late > 0.1 else 3.0) if w else None,
                             f"écart de {signed(gap)} %"))
    prem, spot, px = s.ctx["premium"], s.ctx["spot"], m.price() if m.ready else None
    if px and prem and prem.get("mark"):
        far = max(abs(px / prem["mark"] - 1), abs(px / spot - 1) if spot else 0.0) * 100
        out.append(check("px", "Prix = prix de référence = comptant", far <= 1.5, f"écart de {far:.2f} % au plus".replace(".", ",")))
    if s.oi_t:
        n = len(s.oi_t) - bisect_right(s.oi_t, now - DAY)
        out.append(check("oi", "Relevés de positions sur 24 h", n >= 270, f"{n} sur 288"))
    L = m.long
    if L is not None and L.ready:
        D = L.days
        k = len(D)
        seen, bad = long_agree([(D.d[i], D.c[i], D.v[i]) for i in range(max(0, k - 30), k)], s.h1[-33 * 24:], now)
        out.append(check("long", "Historique long = bougies de Binance", (not bad) if seen else None, f"{seen} derniers jours comparés, aucun écart" if not bad else
                         f"{len(bad)} jour{'s' if len(bad) > 1 else ''} différent{'s' if len(bad) > 1 else ''} ({bad[-1][1]})"))
    q = app.quant
    if q is not None and q.active and sym in q.wanted:
        i = q.integrity[(sym, "perp")]
        if i["verified"] + i["shifted"]:
            out.append(check("cvd", "CVD en direct = bougies officielles", not i["mismatch"], i["last"] or f"{i['verified'] + i['shifted']} minutes contrôlées"))
    ext = svc.ext
    if ext is not None and real:
        with ext.lock:
            cg, fng, cross, fred = ext.cg, ext.fng[-1] if ext.fng else None, {k: v[-1] for k, v in ext.cross5.items() if v}, dict(ext.fred)
            deri = dict((ext.derivs.get("options") or {}).get("BTC") or {})
        odd = []
        if cg and not 20 <= cg["btc_d"] <= 90:
            odd.append(f"dominance de {cg['btc_d']:.1f} %")
        if fng and (now - fng[0] > 3 * DAY or not 0 <= fng[1] <= 100):
            odd.append(f"indice peur et avidité du {hour_of(fng[0])[:5]}")
        odd += [f"{k} arrêté depuis {ago((now - v[0]) / 1000)}" for k, v in cross.items() if now - v[0] > 4.3 * DAY]     # un long week-end : 4 jours
        old = late_series(fred, now)
        if cg or cross or fred:
            out.append(check("macro", "Chiffres macro récents et plausibles", not odd, ", ".join(odd[:3]) if odd else "tout est normal" if not old else
                             f"à jour ({len(old)} série{'s' if len(old) > 1 else ''} pas encore republiée{'s' if len(old) > 1 else ''} par la source)"))
        ix = deri.get("spot")
        if ix and px and sym == "BTCUSDT":
            far = abs(ix / px - 1) * 100
            out.append(check("optpx", "Prix du BTC chez Deribit = le nôtre", far <= 1.5, f"écart de {far:.2f} %".replace(".", ",")))
    now_ms = int(wall * 1000)
    down = [f"{k} : {v[1]}" for k, v in m.faults.items() if now_ms - v[0] < 15 * MIN]
    out.append(check("calc", "Calculs sans erreur", not down, down[0][:160] if down else "aucune erreur"))
    return out, min(redo) if redo else None
