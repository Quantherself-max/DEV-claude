"""V65 : flux des ETF au comptant américains (bitcoin, ether, solana) : ce que les institutions achètent ou vendent par les ETF.

Sources :
  Farside Investors (farside.co.uk/btc/, /eth/, /sol/) : le tableau de référence, cité par la presse et repris par DefiLlama. Une ligne
    par séance de Wall Street, une colonne par fonds (IBIT de BlackRock, FBTC de Fidelity, GBTC de Grayscale…), en millions de dollars,
    sorties entre parenthèses, « - » pour un fonds qui n'a pas encore publié. Publié après la clôture de New York (dans la nuit, heure
    de Paris ; certains émetteurs le lendemain matin). Sans clé. Le site est protégé par Cloudflare : selon le réseau, il peut refuser
    les lectures automatiques (HTTP 403) ; le terminal ne contourne pas cette protection, il le dit et passe à la source suivante.
  SoSoValue (openapi.sosovalue.com/openapi/v1, en-tête x-soso-api-key) : utilisé quand Farside refuse et qu'une clé est enregistrée
    (TERMINAL_SOSOVALUE_API_KEY dans .env, ou Réglages → « Flux des ETF ») : total quotidien de chaque actif (/etfs/summary-history,
    le dernier mois) et détail par fonds (/etfs/{ticker}/history), en dollars.
Les séances lues sont gardées sur le disque (data_local/etf_flows.json) : la dernière photo s'affiche dès le démarrage et l'historique
s'allonge à chaque lecture (une séance corrigée par la source remplace l'ancienne).

Fenêtres, comptées en séances (la bourse américaine est fermée le week-end et les jours fériés : il n'y a pas de flux ces jours-là) :
  24 h      la dernière séance publiée
  48 h      les deux dernières séances publiées
  semaine   les séances des 7 derniers jours (5 en temps normal)
  mois      les séances des 30 derniers jours (une vingtaine)
Rien n'est inventé : une séance pas encore publiée n'est pas comptée, un fonds en retard est nommé, une fenêtre que l'historique ne
couvre pas en entier le dit (« depuis le … »)."""
from __future__ import annotations
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

from quant.num import D
from .core import HttpClient, IngestError

FARSIDE = "https://farside.co.uk"
SOSO = "https://openapi.sosovalue.com/openapi/v1"
ASSETS = ("BTC", "ETH", "SOL")
NAMES = {"BTC": "Bitcoin", "ETH": "Ether", "SOL": "Solana"}
PATHS = {"BTC": "/btc/", "ETH": "/eth/", "SOL": "/sol/"}
# fonds connus (tableau Farside de novembre 2026) : liste de secours pour SoSoValue quand sa propre liste ne répond pas
KNOWN = {"BTC": (("IBIT", "BlackRock"), ("FBTC", "Fidelity"), ("BITB", "Bitwise"), ("ARKB", "Ark"), ("BTCO", "Invesco"), ("EZBC", "Franklin"),
                 ("BRRR", "Valkyrie"), ("HODL", "VanEck"), ("BTCW", "WisdomTree"), ("MSBT", "Morgan Stanley"), ("GBTC", "Grayscale"), ("BTC", "Grayscale")),
         "ETH": (("ETHA", "BlackRock"), ("FETH", "Fidelity"), ("ETHW", "Bitwise"), ("TETH", "21Shares"), ("ETHV", "VanEck"), ("QETH", "Invesco"),
                 ("EZET", "Franklin"), ("ETHE", "Grayscale"), ("ETH", "Grayscale")),
         "SOL": (("BSOL", "Bitwise"), ("VSOL", "VanEck"), ("FSOL", "Fidelity"), ("TSOL", "21Shares"), ("SOEZ", "Franklin"), ("MSOL", "Morgan Stanley"),
                 ("GSOL", "Grayscale"))}
MILLION = Decimal(1_000_000)
REFRESH_S = 1800.0            # une lecture toutes les 30 minutes au plus (les chiffres ne changent qu'une fois par séance)
RETRY_S = 600.0               # après une erreur : nouvel essai 10 minutes plus tard
FARSIDE_PAUSE_S = 6 * 3600.0  # Farside a refusé (protection Cloudflare) : on le laisse tranquille 6 heures
FUNDS_S = 3 * 3600.0          # SoSoValue : détail par fonds relu toutes les 3 heures (une requête par fonds)
KEEP_DAYS = 400
WINDOWS = (("d1", "24 h", "dernière séance"), ("d2", "48 h", "2 dernières séances"), ("w", "Semaine", "7 derniers jours"), ("m", "Mois", "30 derniers jours"))
DATE_RE = re.compile(r"^(\d{1,2}) ([A-Za-z]{3}) (\d{4})$")
TICKER_RE = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
NOT_TICKER = {"ETF", "US", "USD", "FEE", "TOTAL", "SEED", "MS"}
ISSUERS = {"blackrock": "BlackRock", "ms": "Morgan Stanley", "wtree": "WisdomTree", "vaneck": "VanEck", "21shares": "21Shares"}   # noms complets


# ---------------------------------------------------------------- Farside : lecture du tableau HTML
class _Tables(HTMLParser):
    """Toutes les tables d'une page : liste de tables, chaque table une liste de lignes, chaque ligne une liste de textes de cellule
    (une cellule fusionnée sur n colonnes est répétée n fois, pour garder l'alignement des colonnes)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack = [], []
        self.row = self.cell = None
        self.span = 1

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append([])
        elif tag == "tr" and self.stack:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            try:
                self.span = max(1, min(50, int(dict(attrs).get("colspan") or 1)))
            except ValueError:
                self.span = 1
        elif tag == "br" and self.cell is not None:
            self.cell.append(" / ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            txt = re.sub(r"\s+", " ", "".join(self.cell).replace("\xa0", " ")).strip()
            self.row.extend([txt] * self.span)
            self.cell = None
        elif tag == "tr" and self.row is not None and self.stack:
            if self.row:
                self.stack[-1].append(self.row)
            self.row = None
        elif tag == "table" and self.stack:
            self.tables.append(self.stack.pop())

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _date(txt: str):
    m = DATE_RE.match(txt.strip())
    if not m:
        return None
    try:
        return datetime.strptime(f"{int(m.group(1)):02d} {m.group(2).title()} {m.group(3)}", "%d %b %Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _num(txt: str):
    """« 1,169.4 » -> 1169.4 ; « (7.1) » -> -7.1 ; « - » ou vide -> None (pas encore publié). Texte illisible : ValueError."""
    t = txt.strip().replace(",", "").replace(" ", "").replace("$", "")
    if t in ("", "-", "–", "—", "n/a", "N/A"):
        return None
    neg = t.startswith("(") and t.endswith(")")
    if neg:
        t = t[1:-1]
    if t.startswith("-") and len(t) > 1:
        neg, t = True, t[1:]
    v = Decimal(t)                                    # lève une erreur sur un texte qui n'est pas un nombre
    return -v if neg else v


def _ticker(texts):
    """Le symbole boursier d'une colonne : le dernier mot en capitales (« Blackrock / IBIT / 0.25% » -> IBIT ; « MS / MSBT » -> MSBT)."""
    words = [w for t in texts for w in re.split(r"[^A-Za-z0-9]+", t) if w]
    caps = [w for w in words if TICKER_RE.match(w) and w not in NOT_TICKER]
    return caps[-1] if caps else None


def parse_farside(html: str) -> dict:
    """Tableau Farside -> {'funds': [{'ticker', 'issuer'}], 'days': {'AAAA-MM-JJ': {'t': total, 'f': {ticker: valeur ou None}}},
    'pending': [dates pas encore publiées], 'cum': {ticker: cumul depuis le lancement}, 'cumTotal': cumul}. Valeurs en dollars (Decimal).
    IngestError('format') si la page n'a pas la forme attendue : jamais de colonne devinée."""
    p = _Tables()
    try:
        p.feed(html)
        p.close()
    except Exception as e:                            # page cassée : on le dit
        raise IngestError(f"Farside : page illisible ({type(e).__name__})", "format") from None
    best = max(p.tables, key=lambda t: sum(1 for r in t if r and _date(r[0])), default=None)
    if not best or not any(r and _date(r[0]) for r in best):
        low = html[:3000].lower()
        if "just a moment" in low or "cf-chl" in low or "challenge" in low:
            raise IngestError("Farside refuse les lectures automatiques depuis ce réseau (protection Cloudflare)", "blocked")
        raise IngestError("Farside : tableau des flux introuvable dans la page", "format")
    first = next(i for i, r in enumerate(best) if r and _date(r[0]))
    n = len(best[first])
    if n < 3:
        raise IngestError("Farside : tableau sans colonne de fonds", "format")
    head = [r for r in best[:first] if len(r) == n and len(set(r)) > 1]       # une ligne de titre fusionnée sur toute la largeur ne compte pas
    cols = [[r[j] for r in head] for j in range(n)]
    if not head or "total" not in " ".join(cols[-1]).lower():
        raise IngestError("Farside : en-tête du tableau inattendu (colonne Total absente)", "format")
    funds = []
    for j in range(1, n - 1):
        tk = _ticker(cols[j])
        if not tk:
            raise IngestError(f"Farside : symbole du fonds de la colonne {j + 1} introuvable", "format")
        issuer = next((t.split(" / ")[0].strip() for t in cols[j] if t and "%" not in t.split(" / ")[0] and t.split(" / ")[0].strip() not in (tk, "Fee")), "")
        funds.append({"ticker": tk, "issuer": ISSUERS.get(issuer.lower(), issuer)})
    tks = [f["ticker"] for f in funds]
    days, pending, cum, cum_total = {}, [], {}, None
    for r in best[first:]:
        if len(r) != n:
            continue
        d = _date(r[0])
        try:
            vals = [_num(x) for x in r[1:]]
        except ArithmeticError:
            if d:
                raise IngestError(f"Farside : nombre illisible à la séance du {d}", "format") from None
            continue
        if d is None:
            if r[0].strip().lower() == "total":       # ligne « Total » : cumul de chaque fonds depuis son lancement
                cum = {tk: v * MILLION for tk, v in zip(tks, vals[:-1]) if v is not None}
                cum_total = vals[-1] * MILLION if vals[-1] is not None else None
            continue
        fv = vals[:-1]
        if all(v is None for v in fv):                # séance pas encore publiée (« - » partout)
            pending.append(d)
            continue
        tot = vals[-1] if vals[-1] is not None else sum((v for v in fv if v is not None), Decimal(0))
        days[d] = {"t": tot * MILLION, "f": {tk: (v * MILLION if v is not None else None) for tk, v in zip(tks, fv)}}
    if not days:
        raise IngestError("Farside : aucune séance publiée dans le tableau", "format")
    return {"funds": funds, "days": days, "pending": pending, "cum": cum, "cumTotal": cum_total}


# ---------------------------------------------------------------- SoSoValue : réponses JSON
def _records(r, what: str) -> list:
    if isinstance(r, dict):
        code = r.get("code")
        if code not in (None, 0, "0", 200, "200"):
            raise IngestError(f"SoSoValue : {r.get('message') or r.get('msg') or 'erreur'} (code {code}, {what})", "http")
        d = r.get("data", r)
    else:
        d = r
    if isinstance(d, dict):
        for k in ("list", "items", "records", "data", "rows"):
            if isinstance(d.get(k), list):
                d = d[k]
                break
    if not isinstance(d, list):
        raise IngestError(f"SoSoValue : liste absente de la réponse ({what})", "format")
    return d


def _pick(rec: dict, *names):
    for k in names:
        v = rec.get(k)
        if v not in (None, ""):
            return v
    return None


def _sday(v) -> str:
    if isinstance(v, (int, Decimal)) or (isinstance(v, str) and v.isdigit()):
        x = int(v)
        x = x * 1000 if x < 10 ** 11 else x
        return datetime.fromtimestamp(x / 1000, timezone.utc).strftime("%Y-%m-%d")
    s = str(v).strip()[:10]
    datetime.strptime(s, "%Y-%m-%d")
    return s


def _dec(v) -> Decimal:
    return D(v) if isinstance(v, (Decimal, int)) and not isinstance(v, bool) else D(str(v).strip())


def _js(x):
    """Réponse lisible par la page : les Decimal deviennent des flottants (affichage seulement ; les sommes sont faites en Decimal)."""
    if isinstance(x, Decimal):
        return float(x)
    if isinstance(x, dict):
        return {k: _js(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_js(v) for v in x]
    return x


# ---------------------------------------------------------------- fenêtres et lectures
def _dt(d: str) -> datetime:
    return datetime.strptime(d, "%Y-%m-%d")


def _first_weekday(d: datetime) -> datetime:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _sign(v) -> int:
    return (v > 0) - (v < 0)


def build_view(asset: str, days: dict, funds: list, price=None) -> dict:
    """Fenêtres, séries et détail par fonds d'un actif à partir de ses séances {date: {'t': total, 'f': {ticker: valeur}}} (dollars)."""
    ds = sorted(days)
    if not ds:
        return {"windows": [], "daily": [], "funds": [], "streak": None, "pace": None, "last": None, "first": None, "lateLast": []}
    last, first = ds[-1], ds[0]
    L = _dt(last)
    spans = {"d1": ds[-1:], "d2": ds[-2:], "w": [d for d in ds if _dt(d) > L - timedelta(days=7)],
             "m": [d for d in ds if _dt(d) > L - timedelta(days=30)]}
    out = []
    for k, lab, sub in WINDOWS:
        sel = spans[k]
        usd = sum((days[d]["t"] for d in sel), Decimal(0))
        start = {"d1": None, "d2": None, "w": L - timedelta(days=6), "m": L - timedelta(days=29)}[k]
        complete = len(sel) == (1 if k == "d1" else 2) if start is None else _dt(first) <= _first_weekday(start)
        out.append({"k": k, "lab": lab, "sub": sub, "from": sel[0], "to": sel[-1], "n": len(sel), "usd": usd,
                    "coin": (usd / D(str(price))) if price else None, "complete": complete,
                    "partial": any(days[d].get("late") for d in sel), "avg": usd / len(sel)})
    # série en cours : séances de suite dans le même sens que la dernière
    s0, n, tot = _sign(days[last]["t"]), 0, Decimal(0)
    for d in reversed(ds):
        if _sign(days[d]["t"]) != s0:
            break
        n += 1
        tot += days[d]["t"]
    streak = {"sign": s0, "n": n, "usd": tot, "since": ds[-n], "all": n == len(ds)}
    # détail par fonds : dernière séance, 48 h, semaine, mois, cumul
    tks = [f["ticker"] for f in funds] or sorted({tk for d in ds for tk in days[d]["f"]})
    rows = []
    for tk in tks:
        def ssum(sel):
            vals = [days[d]["f"].get(tk) for d in sel]
            vals = [v for v in vals if v is not None]
            return sum(vals, Decimal(0)) if vals else None
        rows.append({"ticker": tk, "issuer": next((f.get("issuer", "") for f in funds if f["ticker"] == tk), ""),
                     "d1": days[last]["f"].get(tk), "d2": ssum(spans["d2"]), "w": ssum(spans["w"]), "m": ssum(spans["m"]),
                     "late": tk in (days[last].get("late") or [])})
    m_tot = sum((abs(r["m"]) for r in rows if r["m"] is not None), Decimal(0))
    for r in rows:
        r["share"] = (abs(r["m"]) / m_tot) if m_tot and r["m"] is not None else None
    rows.sort(key=lambda r: -(abs(r["m"]) if r["m"] is not None else Decimal(-1)))
    daily = [{"d": d, "usd": days[d]["t"], "late": bool(days[d].get("late"))} for d in ds[-30:]]
    W = {w["k"]: w for w in out}
    pace = None
    if W["m"]["n"] >= 10 and W["w"]["n"]:
        pace = {"week": W["w"]["avg"], "month": W["m"]["avg"]}        # moyenne par séance : semaine contre mois
    return {"windows": out, "daily": daily, "funds": rows, "streak": streak, "pace": pace, "last": last, "first": first,
            "lateLast": list(days[last].get("late") or [])}


def verdict(view: dict) -> dict:
    """Lecture en une ligne : sens de la semaine, confirmé ou non par la dernière séance et le mois."""
    W = {w["k"]: w for w in view.get("windows") or []}
    if not W:
        return {"bias": 0, "label": "pas encore de séance lue"}
    w, m, d1 = W["w"]["usd"], W["m"]["usd"], W["d1"]["usd"]
    s = view.get("streak") or {}
    if w > 0 and d1 > 0:
        lab, b = ("Les institutions achètent : entrées sur la semaine et à la dernière séance", 2 if m > 0 else 1)
    elif w < 0 and d1 < 0:
        lab, b = ("Les institutions vendent : sorties sur la semaine et à la dernière séance", -2 if m < 0 else -1)
    elif w > 0:
        lab, b = ("Entrées sur la semaine, mais sorties à la dernière séance : l'élan faiblit", 0)
    elif w < 0:
        lab, b = ("Sorties sur la semaine, mais entrées à la dernière séance : premier retour des acheteurs", 0)
    else:
        lab, b = ("Pas de flux net sur la semaine", 0)
    if s.get("n", 0) >= 3 and s.get("sign"):
        lab += f" ; {s['n']} séances " + ("de sorties" if s["sign"] < 0 else "d'entrées") + " d'affilée"
    return {"bias": b, "label": lab}


# ---------------------------------------------------------------- service
class EtfFlows:
    """Flux des ETF de BTC, ETH et SOL : lecture en tâche de fond (toutes les 30 minutes au plus), archive sur le disque, photo pour la page."""

    def __init__(self, data_dir, key=lambda: "", price=lambda asset: None, farside: HttpClient | None = None, soso: HttpClient | None = None,
                 now=time.time, autostart: bool = True):
        self.path = Path(data_dir) / "etf_flows.json" if data_dir else None
        self.key, self.price, self.now, self.autostart = key, price, now, autostart
        self.farside = farside or HttpClient("Farside", FARSIDE, rate=0.2, burst=3.0, timeout=20.0, retries=2,
                                             user_agent="liq-terminal/65 (flux des ETF, une lecture par demi-heure)")
        self.farside.headers["Accept"] = "text/html"
        self.soso = soso or HttpClient("SoSoValue", SOSO, rate=0.5, burst=3.0, timeout=20.0, retries=2)
        self.lock = threading.RLock()
        self.busy = False
        self.next_t = 0.0
        self.farside_pause: dict = {}         # actif -> heure avant laquelle Farside n'est pas relu (il a refusé)
        self.funds_t: dict = {}
        self.used_key = None
        self.data = {a: {"days": {}, "funds": [], "cum": {}, "cumTotal": None, "aum": None} for a in ASSETS}
        self.st = {a: {"src": None, "t": None, "error": None, "errors": [], "pending": []} for a in ASSETS}
        self._load()

    # ---- archive
    def _load(self):
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for a in ASSETS:
                x = (raw.get("assets") or {}).get(a) or {}
                days = {d: {"t": Decimal(v["t"]), "f": {k: (Decimal(f) if f is not None else None) for k, f in (v.get("f") or {}).items()},
                            "late": list(v.get("late") or []), "src": v.get("src")} for d, v in (x.get("days") or {}).items()}
                self.data[a].update(days=days, funds=list(x.get("funds") or []),
                                    cum={k: Decimal(v) for k, v in (x.get("cum") or {}).items()},
                                    cumTotal=Decimal(x["cumTotal"]) if x.get("cumTotal") is not None else None,
                                    aum=Decimal(x["aum"]) if x.get("aum") is not None else None)
                if x.get("src"):
                    self.st[a].update(src=x["src"], t=x.get("t"))
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            pass                                       # archive abîmée : on repart de la prochaine lecture

    def _save(self):
        if not self.path:
            return
        s = lambda v: None if v is None else str(v)
        out = {"v": 1, "assets": {}}
        for a in ASSETS:
            x, days = self.data[a], self.data[a]["days"]
            keep = sorted(days)[-KEEP_DAYS:]
            out["assets"][a] = {"src": self.st[a]["src"], "t": self.st[a]["t"], "funds": x["funds"], "cum": {k: str(v) for k, v in x["cum"].items()},
                                "cumTotal": s(x["cumTotal"]), "aum": s(x["aum"]),
                                "days": {d: {"t": str(days[d]["t"]), "f": {k: s(v) for k, v in days[d]["f"].items()}, "late": days[d].get("late") or [],
                                             "src": days[d].get("src")} for d in keep}}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    # ---- lectures
    def _farside(self, a: str) -> dict:
        if self.now() < self.farside_pause.get(a, 0.0):
            raise IngestError("Farside a refusé les lectures automatiques depuis ce réseau (protection Cloudflare) : nouvel essai plus tard", "blocked")
        try:
            html = self.farside.get(PATHS[a], text=True)
            return parse_farside(html)
        except IngestError as e:
            if e.kind == "blocked" or e.status in (401, 403):
                self.farside_pause[a] = self.now() + FARSIDE_PAUSE_S
                raise IngestError("Farside refuse les lectures automatiques depuis ce réseau (protection Cloudflare, HTTP 403)", "blocked") from None
            raise

    def _soso_get(self, path: str, params: dict, what: str):
        key = (self.key() or "").strip()
        self.soso.headers["x-soso-api-key"] = key
        try:
            return _records(self.soso.get(path, params), what)
        except IngestError as e:
            if e.status in (401, 403):
                raise IngestError(f"SoSoValue refuse la clé enregistrée (HTTP {e.status})", "blocked", e.status) from None
            raise

    def _soso(self, a: str) -> dict:
        recs = self._soso_get("/etfs/summary-history", {"symbol": a, "country_code": "US", "limit": 300}, f"total {a}")
        days, aum = {}, None
        for r in recs:
            v = _pick(r, "total_net_inflow", "totalNetInflow", "net_inflow", "netInflow")
            d = _pick(r, "date", "trade_date", "tradeDate", "data_date")
            if v is None or d is None:
                continue
            days[_sday(d)] = {"t": _dec(v), "f": {}}
        if not days:
            raise IngestError(f"SoSoValue : aucune séance pour {a} (champs date / total_net_inflow absents)", "format")
        lastrec = max(recs, key=lambda r: _sday(_pick(r, "date", "trade_date", "tradeDate", "data_date") or "1970-01-01"))
        na = _pick(lastrec, "total_net_assets", "totalNetAssets")
        cum = _pick(lastrec, "cum_net_inflow", "cumNetInflow")
        aum = _dec(na) if na is not None else None
        out = {"funds": [], "days": days, "pending": [], "cum": {}, "cumTotal": _dec(cum) if cum is not None else None, "aum": aum}
        # détail par fonds, toutes les 3 heures (une requête par fonds)
        if self.now() - self.funds_t.get(a, 0.0) >= FUNDS_S:
            funds = self._soso_funds(a)
            errs = []
            for f in funds:
                try:
                    rr = self._soso_get(f"/etfs/{f['ticker']}/history", {"limit": 300}, f["ticker"])
                except IngestError as e:
                    errs.append(f"{f['ticker']} : {e}")
                    continue
                for r in rr:
                    v, d = _pick(r, "net_inflow", "netInflow", "daily_net_inflow", "dailyNetInflow"), _pick(r, "date", "trade_date", "tradeDate", "data_date")
                    if v is not None and d is not None and _sday(d) in days:
                        days[_sday(d)]["f"][f["ticker"]] = _dec(v)
            out["funds"] = funds
            out["fundErrors"] = errs[:6]
            self.funds_t[a] = self.now()
        return out

    def _soso_funds(self, a: str) -> list:
        try:
            recs = self._soso_get("/etfs", {"symbol": a, "country_code": "US"}, f"liste {a}")
            funds = [{"ticker": str(t).upper(), "issuer": str(_pick(r, "institute", "issuer", "provider", "sponsor") or "")}
                     for r in recs if isinstance(r, dict) for t in [_pick(r, "ticker", "symbol")] if t]
            if funds:
                return funds
        except (IngestError, ValueError, TypeError):
            pass
        return self.data[a]["funds"] or [{"ticker": t, "issuer": i} for t, i in KNOWN[a]]

    def refresh(self) -> None:
        """Lit les trois actifs (Farside, puis SoSoValue si Farside refuse et qu'une clé est enregistrée) et met l'archive à jour."""
        changed = False
        for a in ASSETS:
            errors, got, src = [], None, None
            try:
                got, src = self._farside(a), "Farside"
            except (IngestError, ValueError, ArithmeticError) as e:
                errors.append(str(e))
            if got is None and (self.key() or "").strip():
                try:
                    got, src = self._soso(a), "SoSoValue"
                except (IngestError, ValueError, ArithmeticError, TypeError, KeyError) as e:
                    errors.append(str(e))
            with self.lock:
                if got is not None:
                    self._merge(a, got, src)
                    changed = True
                    self.st[a].update(src=src, t=self.now() * 1000, error=None, errors=errors + list(got.get("fundErrors") or []),
                                      pending=got.get("pending") or [])
                else:
                    if not (self.key() or "").strip():
                        errors.append("aucune clé SoSoValue enregistrée (Réglages → Flux des ETF) : pas de seconde source")
                    self.st[a].update(error=errors[0] if errors else "source indisponible", errors=errors)
        with self.lock:
            ok = any(self.st[a]["error"] is None for a in ASSETS)
            self.next_t = self.now() + (REFRESH_S if ok else RETRY_S)
            if changed:
                self._save()

    def _merge(self, a: str, got: dict, src: str) -> None:
        X = self.data[a]
        tks = [f["ticker"] for f in got.get("funds") or []]
        for d, v in got["days"].items():
            f = dict(v["f"])
            if src == "SoSoValue" and not f and d in X["days"]:
                f = X["days"][d]["f"]                  # total relu sans détail : le détail déjà connu reste
            late = [tk for tk in tks if tk in f and f[tk] is None] if src == "Farside" else []
            X["days"][d] = {"t": v["t"], "f": f, "late": late, "src": src}
        if got.get("funds"):
            X["funds"] = got["funds"]
        if got.get("cum"):
            X["cum"] = got["cum"]
        if got.get("cumTotal") is not None:
            X["cumTotal"] = got["cumTotal"]
        if got.get("aum") is not None:
            X["aum"] = got["aum"]
        for d in sorted(X["days"])[:-KEEP_DAYS]:
            X["days"].pop(d, None)

    def _kick(self) -> None:
        if self.busy:
            return
        self.busy = True

        def run():
            try:
                self.refresh()
            except Exception as e:                     # une erreur imprévue ne doit pas arrêter le terminal
                with self.lock:
                    for a in ASSETS:
                        self.st[a]["error"] = f"{type(e).__name__}: {e}"
                    self.next_t = self.now() + RETRY_S
            finally:
                self.busy = False
        if self.autostart:
            threading.Thread(target=run, name="etf-flows", daemon=True).start()
        else:
            run()

    # ---- photo pour la page
    def snapshot(self) -> dict:
        k = (self.key() or "").strip()
        if k != self.used_key:                         # clé ajoutée ou changée : nouvelle lecture tout de suite
            self.used_key, self.next_t = k, 0.0
        if self.now() >= self.next_t:
            self._kick()
        with self.lock:
            assets = {}
            for a in ASSETS:
                X, S = self.data[a], self.st[a]
                p = None
                try:
                    p = self.price(a)
                except Exception:
                    p = None
                v = build_view(a, X["days"], X["funds"], p)
                assets[a] = {"asset": a, "name": NAMES[a], "src": S["src"], "fetched": S["t"], "error": S["error"], "errors": S["errors"][:6],
                             "pending": S["pending"], "price": p, "cum": X["cumTotal"], "aum": X["aum"], "verdict": verdict(v),
                             "stale": bool(S["error"]) and bool(X["days"]), **v}
            return _js({"ok": True, "now": int(self.now() * 1000), "assets": assets, "order": list(ASSETS), "loading": self.busy and not any(
                self.data[a]["days"] for a in ASSETS), "keySet": bool(k), "next": int(self.next_t * 1000)})
