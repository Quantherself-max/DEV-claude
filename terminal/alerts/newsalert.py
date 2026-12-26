"""V74 : l'actualité dans Telegram. Deux cas seulement, trois messages par jour au plus :

- une nouvelle majeure touche la crypto d'une idée en cours : le message dit si le prix va avec ou contre l'idée ;
- une nouvelle majeure et un mouvement anormal du prix en même temps sur une de tes cryptos, même sans idée en cours.

Le message dit ce qui est paru et ce que le prix a fait autour. Il ne dit jamais que la nouvelle est la cause, ni d'acheter ou de vendre.
V75 : seules les nouvelles vérifiées partent (engine/verite.py). Si l'une d'elles est démentie ensuite, un rectificatif part aussitôt, en plus des trois par jour.
Une case des réglages les coupe (« Telegram, ce que je reçois »)."""
from __future__ import annotations

import json
from pathlib import Path

from alerts.ideacard import ago, base, pct, px, when
from data.files import write_text
from engine import nouvelles as nv

HOUR, DAY = nv.HOUR, nv.DAY
TOO_OLD = 12 * HOUR                                # V75 : parue depuis plus longtemps : trop tard, même si elle vient d'être vérifiée
MAX_DAY, LATE, GAP = 3, 3 * HOUR, HOUR // 2        # par jour ; nouvelle trop vieille pour prévenir ; écart entre deux messages sur la même crypto
SAME = DAY                                         # la même histoire racontée autrement (un mot propre en commun, même crypto) : pas deux fois dans la journée
PLAIN = nv.words("jump drop liquidation etf bitcoin ethereum solana zcash hyperliquid pump.fun buy sell analyst investor network research report") | set(nv.COINS)


def proper(g: dict) -> set:
    """Mots propres à une histoire : ni le nom des cryptos, ni ce que disent tous les titres."""
    return {w for w in nv.words(g["title"]) if not w[0].isdigit()} - PLAIN - {b.lower()[:7] for b in g["coins"]}


def who(g: dict) -> str:
    """« CoinDesk », « CoinDesk et 5 autres journaux »."""
    n = g["n"] - 1
    return g["src"] + (f" et {n} autre{'s' if n > 1 else ''} journa{'ux' if n > 1 else 'l'}" if n > 0 else "")


def old(g: dict, now: int) -> str:
    """« il y a 10 min », ou seulement le jour quand l'heure de parution n'est pas connue."""
    return f"le {when(g['t'], False)}" if g.get("vague") else f"il y a {ago(now - g['t'])}"


def did(g: dict) -> str:
    """Ce que le prix a fait autour de la publication, en clair ; vide si ce n'est pas mesuré."""
    m = g.get("move")
    if not m:
        return ""
    if m["k"] == "near":
        return f"{g['on']} {pct(m['near'])} au moment de la parution (d'habitude ±{pct(m['usual']).lstrip('+')} en une heure)"
    if m["k"] == "before":
        return f"{g['on']} avait déjà fait {pct(m['before'])} dans les 3 heures d'avant"
    return f"{g['on']} {pct(m['h1'])} {'dans l’heure' if m['done'] else 'depuis'} (d'habitude ±{pct(m['usual']).lstrip('+')} en une heure)".replace("’", "'")


class NewsAlerts:
    def __init__(self, folder, cfg, notifier, opens, price, now_ms, errors: dict | None = None):
        """cfg(), notifier(), opens() : réglages, envoi et idées en cours du moment ; price(paire) : dernier prix."""
        self.path = Path(folder) / "actu" / "alertes.json"
        self.cfg, self.notifier, self.opens, self.price, self.now_ms, self.errors = cfg, notifier, opens, price, now_ms, errors if errors is not None else {}
        self.s = {"day": 0, "n": 0, "told": [], "last": {}, "said": [], "quoted": [], "fixed": []}        # quoted : dites dans une idée ; fixed : démentis déjà signalés ; said : [heure, crypto, mots propres]
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.s.update({k: d[k] for k, v in self.s.items() if isinstance(d.get(k), type(v))})
        except (OSError, ValueError, AttributeError):
            pass

    def on(self) -> bool:
        c = self.cfg()
        return bool(getattr(c, "news_telegram", False) and c.telegram_on)

    def _save(self) -> None:
        self.s.update({k: self.s[k][-n:] for k, n in (("told", 400), ("quoted", 200), ("fixed", 200))})
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_text(self.path, json.dumps(self.s))
        except OSError:
            pass

    def cited(self, g: dict) -> None:
        """Nouvelle déjà dite dans le message d'une idée : elle ne repart pas à part. Une nouvelle seulement importante peut encore devenir majeure : elle repartira.
        Dans les deux cas, un démenti sera signalé."""
        if not g["ids"] <= set(self.s["quoted"]):
            self.s["quoted"] += sorted(g["ids"])
            self._save()
        if g["level"] == 3 and not g["ids"] <= set(self.s["told"]):
            self.s["told"] += sorted(g["ids"])
            self._said(g["on"], g)
            self._save()

    def _said(self, coin: str, g: dict) -> None:
        now = self.now_ms()
        self.s["said"] = [x for x in self.s["said"] if now - x[0] < SAME] + [[now, coin, sorted(proper(g))]]

    def tick(self, stories: list) -> None:
        """Après chaque tri de l'actualité."""
        try:
            if not self.on():
                return
            now = self.now_ms()
            if self.s["day"] != now // DAY:
                self.s.update(day=now // DAY, n=0)
            if not self._rectify(stories, now):
                return
            opens = self.opens()
            for g in sorted((g for g in stories if g["level"] == 3 and g["sure"] and now - max(g["t"], g.get("sure_at", 0)) <= LATE and now - g["t"] <= TOO_OLD), key=lambda g: g["t"]):
                told = set(self.s["told"])
                if self.s["n"] >= MAX_DAY or g["ids"] & told:
                    continue
                mine = [t for t in opens if nv.about(g, base(t["symbol"]))]
                wild = g["on"] in g["coins"] and g["move"]["odd"] if g["move"] else False
                coin = base(mine[0]["symbol"]) if mine else g["on"]
                if not (mine or wild) or now - self.s["last"].get(coin, 0) < GAP or any(now - t < SAME and c == coin and proper(g) & set(w) for t, c, w in self.s["said"]):
                    continue
                ok, detail = self.notifier().send(self.text(g, mine, now, stories))
                if not ok:                                                # Telegram refuse : on réessaie au prochain tri, tant que la nouvelle est fraîche
                    self.errors["actualité Telegram"] = f"Telegram n'a pas pris le message : {str(detail)[:120]}"
                    return
                self.errors.pop("actualité Telegram", None)
                self.s["n"] += 1
                self.s["last"][coin] = now
                self._said(coin, g)
                self.s["told"] += sorted(g["ids"])
                self._save()
        except Exception as e:                                            # Telegram en panne n'arrête jamais la lecture de l'actualité
            self.errors["actualité Telegram"] = f"{type(e).__name__}: {str(e)[:120]}"

    def _rectify(self, stories: list, now: int) -> bool:
        """Une nouvelle déjà dite (seule, ou dans le message d'une idée) vient d'être démentie, ou n'est plus confirmée : il faut le dire. Faux si Telegram refuse le message."""
        told, done = set(self.s["told"]) | set(self.s["quoted"]), set(self.s["fixed"])
        for g in stories:
            d, o = g["truth"].get("den"), g.get("gone")
            ids = g["ids"] | set(o["ids"] if o else ())
            if not (d or o) or not ids & told or ids & done:
                continue
            ok, detail = self.notifier().send("\n".join([f"❌ Rectificatif : une nouvelle que je t'ai envoyée {'est démentie' if d else 'ne tient plus'}", f"« {o['title'] if o else g['title']} »",
                                                         f"Le démenti : « {d['title']} » ({d['src']}, il y a {ago(max(0, now - d['t']))})." if d else o["why"],
                                                         "", "Dans le doute, n'en tiens plus compte. Le terminal l'a retirée de l'écran et de ses analyses.", d["url"] if d else g["url"]]))
            if not ok:
                self.errors["actualité Telegram"] = f"Telegram n'a pas pris le message : {str(detail)[:120]}"
                return False
            self.s["fixed"] += sorted(ids & told)
            self._save()
        return True

    def text(self, g: dict, mine: list, now: int, stories=()) -> str:
        """stories : le reste de l'actualité. Les autres titres de la même heure sur la même crypto sont cités : à toi de juger lequel compte."""
        L = [f"🗞 Nouvelle majeure{' · ' + ', '.join(g['coins'][:3]) if g['coins'] else ''}", f"« {g['title']} »", f"{who(g)}, {old(g, now)}.", f"{g['truth']['label']} : {g['truth']['why'][0].lower() + g['truth']['why'][1:]}"]
        d = did(g)
        if d:
            L.append(d[0].upper() + d[1:] + ".")
        near = sorted((x for x in stories if x["id"] != g["id"] and x["sure"] and x["kind"] == "info" and g["on"] in x["coins"] and abs(x["t"] - g["t"]) <= HOUR), key=lambda x: (-x["n"], -x["t"]))[:2]
        L += ["", "Au même moment :"] + [f"« {x['title']} » ({who(x)})" for x in near] if near else []
        for t in mine[:3]:
            c, way = base(t["symbol"]), 1 if t["side"] == "long" else -1
            s, p = nv.sense(g, c), self.price(t["symbol"])
            what = f"Ton idée en cours, {'achat' if way > 0 else 'vente'} {c}"
            L += ["", f"{what} : " + ("le prix va dans ton sens." if s == way else "la nouvelle va contre toi." if s == -way else "pas de sens net pour l'instant.") +
                  (f" Prix {px(p)}, stop {px(t['stop'])}." if p else f" Stop {px(t['stop'])}.")]
        L += ["", "Une information, pas un signal. Le terminal voit la nouvelle et le mouvement en même temps, pas que l'une cause l'autre.", g["url"]]
        return "\n".join(L)
