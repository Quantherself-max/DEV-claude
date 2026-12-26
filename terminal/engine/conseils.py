"""V76 : page « Mes trades » : ce qui se change. Chaque conseil est un essai refait sur les vrais trades de la personne : « avec ce changement, tu aurais eu
tant au lieu de tant ». Il n'est donné que s'il aurait aidé dans la première moitié de l'historique ET dans la seconde, sur assez de trades.
Ce que valent ces conseils ensuite a été mesuré sur des comptes publics (PROOF) : la page le dit."""
from __future__ import annotations

from engine import compte as cp
from engine.bilan import fr, held, mean, median, name, span, usd

HOUR, DAY = cp.HOUR, cp.DAY
NEED, GROUP = 20, 8                      # trades au moins pour un conseil ; trades au moins que le changement touche
WORTH = 0.08                             # un conseil doit rapporter au moins 8 % de ce que la personne a perdu sur ses trades perdants
STOPS = (2, 3, 5, 8, 12, 20)             # stops essayés, en % de la position
MOVES = (1, 2, 3, 5, 8, 12)              # gains à partir desquels on essaie de remonter le stop à l'entrée
SHOWN = 3
APO = ("de ", "d'")
PROOF = "Vérifié sur 40 comptes publics : un conseil trouvé dans le début de l'historique a encore aidé dans la suite 64\u00a0% du temps. C'est une piste à essayer, pas une garantie."


# ---------- les essais : le résultat du trade avec le changement, ou None s'il n'y change rien ----------
def with_stop(x: float):
    """Fermé dès que x % sont perdus. Un trade sans bougies est laissé tel quel : on ne saurait dire quels gagnants ce stop aurait coupés."""
    def f(t, p, ctx):
        return -x / 100 * t.usd if (p.get("lo") or 0.0) <= -x else None
    return f


def with_even(y: float):
    """Stop remonté à l'entrée une fois y % de gain atteint : si le trade est ensuite repassé par zéro, il se ferme là."""
    def f(t, p, ctx):
        return -min(t.fees, t.usd * 0.001) if (p.get("bk") or 0.0) >= y and not t.down else None
    return f


def first_only(t, p, ctx):
    """Seulement la première mise : pas de renfort quand le trade perd."""
    if not t.down or not t.exit:
        return None
    a = t.ins[0]
    share = min(1.0, a[1] * a[2] / t.usd)
    return a[2] * (t.exit - a[1]) * t.side - (t.fees - t.funding) * share


def capped(t, p, ctx):
    """Une taille ramenée à la taille habituelle."""
    return t.net * ctx["size"] / t.usd if t.usd > 2 * ctx["size"] else None


def no_rush(t, p, ctx):
    """Pas de nouveau trade dans l'heure qui suit une perte."""
    return 0.0 if t.id in ctx["rush"] else None


def without(key, k):
    return lambda t, p, ctx: 0.0 if key(t) == k else None


def context(L: list) -> dict:
    """Ce que les essais ont besoin de savoir de tout l'historique, sans regarder l'avenir d'un trade."""
    ends = [(t.t1, t.net) for t in L]
    rush, j, last = set(), 0, None
    for t in sorted(L, key=lambda t: t.t0):
        while j < len(ends) and ends[j][0] <= t.t0:
            last, j = ends[j], j + 1
        if last and last[1] < 0 and t.t0 - last[0] <= HOUR:
            rush.add(t.id)
    return {"size": median([t.usd for t in L]) or 1.0, "rush": rush}


def trial(L: list, paths: dict, f, ctx: dict) -> tuple:
    """(gain du changement en dollars, trades touchés, dont trades gagnants abîmés)."""
    gain, n, hurt = 0.0, 0, 0
    for t in L:
        v = None if t.cut else f(t, paths.get(t.id) or {}, ctx)           # début inconnu : il compte dans le résultat, mais on n'y essaie rien
        if v is not None:
            gain, n, hurt = gain + v - t.net, n + 1, hurt + (t.net > 0 and v < t.net)
    return gain, n, hurt


def holds(L: list, paths: dict, f, ctx: dict):
    """L'essai sur tout l'historique, s'il aide aussi dans chacune des deux moitiés. None sinon."""
    k = len(L) // 2
    a, b = trial(L[:k], paths, f, ctx), trial(L[k:], paths, f, ctx)
    if a[0] <= 0 or b[0] <= 0 or a[1] + b[1] < GROUP or min(a[1], b[1]) < 2:
        return None
    lost = -sum(t.net for t in L if t.net < 0)
    r = tuple(x + y for x, y in zip(a, b))
    return r if r[0] >= WORTH * lost else None


def best(L: list, paths: dict, make, grid, ctx: dict):
    """Le réglage qui aide le plus dans la moins bonne des deux moitiés."""
    k, top = len(L) // 2, None
    for x in grid:
        f = make(x)
        r = holds(L, paths, f, ctx)
        if r:
            low = min(trial(L[:k], paths, f, ctx)[0], trial(L[k:], paths, f, ctx)[0])
            if top is None or low > top[0]:
                top = (low, x, f, r)
    return top and top[1:]


def candidates(L: list, paths: dict) -> list:
    """Tous les changements qui tiennent : [(sorte, réglage, essai, (gain, touchés, abîmés))]."""
    ctx, out = context(L), []
    for kind, make, grid in (("stop", with_stop, STOPS), ("even", with_even, MOVES)):
        r = best(L, paths, make, grid, ctx)
        if r:
            out.append((kind, r[0], r[1], r[2]))
    for kind, f in (("down", first_only), ("size", capped), ("rush", no_rush)):
        r = holds(L, paths, f, ctx)
        if r:
            out.append((kind, None, f, r))
    for kind, key in (("side", lambda t: t.side), ("coin", lambda t: t.coin), ("held", lambda t: held(t))):
        G = []
        for k in {key(t) for t in L}:
            r = holds(L, paths, without(key, k), ctx) if sum(1 for t in L if key(t) == k) < 0.9 * len(L) else None
            if r:
                G.append((kind, k, without(key, k), r))
        out += sorted(G, key=lambda x: -x[3][0])[:1]
    return sorted(out, key=lambda x: -x[3][0])


# ---------- les mots ----------
def say(kind: str, x, L: list, r: tuple) -> dict:
    """Le conseil en clair : ce que l'essai a donné, puis quoi faire."""
    gain, n, hurt = r
    real = sum(t.net for t in L)
    out = {"k": kind, "n": n, "real": round(real, 2), "would": round(real + gain, 2)}
    cut = f" (dont {hurt} qui {'finissaient' if hurt > 1 else 'finissait'} en gain)" if hurt else ""
    if kind == "stop":
        return {**out, "title": f"Un stop à {x}\u00a0%", "txt": f"{n} trades ont perdu {x}\u00a0% ou plus en route{cut}. Coupés là, voilà ce que ça aurait donné.", "do": f"Pose un stop à {x}\u00a0% au plus de ton entrée, en même temps que l'ordre d'achat ou de vente."}
    if kind == "even":
        return {**out, "title": "Protège tes gains", "txt": f"{n} trades ont gagné {x}\u00a0% ou plus, puis tout rendu{cut}.", "do": f"Dès +{x}\u00a0%, remonte ton stop à ton prix d'entrée."}
    if kind == "down":
        return {**out, "title": "Ne renforce pas en perte", "txt": f"{n} trades ont été renforcés pendant qu'ils perdaient. Avec ta première mise seule, voilà ce que ça aurait donné.", "do": "Garde ta première mise. Si l'idée est mauvaise, le stop coupe ; si elle est bonne, tu gagnes quand même."}
    if kind == "size":
        return {**out, "title": "Garde la même taille", "txt": f"{n} trades faisaient plus du double de ta taille habituelle. Ramenés à ta taille habituelle, voilà ce que ça aurait donné.", "do": "Prends la même taille à chaque fois : aucun trade ne doit pouvoir effacer dix autres."}
    if kind == "rush":
        return {**out, "title": "Attends après une perte", "txt": f"{n} trades ont été ouverts dans l'heure qui suivait une perte. Sans eux, voilà ce que ça aurait donné.", "do": "Après une perte, attends au moins une heure avant le trade suivant."}
    if kind == "side":
        what = "achats" if x > 0 else "ventes"
        return {**out, "title": f"Tes {what} te coûtent", "txt": f"Sans tes {n} {what}, voilà ce que ça aurait donné.", "do": f"Fais moins {APO[x > 0]}{what}, plus petit{'s' if x > 0 else 'es'}, ou seulement quand le terminal va dans le même sens."}
    if kind == "coin":
        return {**out, "title": f"{name(x)} te coûte", "txt": f"Sans tes {n} trades sur {name(x)}, voilà ce que ça aurait donné.", "do": f"Laisse {name(x)} de côté un moment, ou divise ta taille par deux dessus."}
    where = {0: "de moins d'une heure", 1: "d'une heure à un jour", 2: "d'un à sept jours", 3: "de plus de sept jours"}[x]
    return {**out, "title": f"Tes trades {where}", "txt": f"Sans tes {n} trades {where}, voilà ce que ça aurait donné.", "do": "Prends-en moins : attends une vraie occasion, à tenir plus longtemps." if x < 2 else "Fixe une date de sortie dès l'entrée, et tiens-la."}


def facts(L: list) -> list:
    """Ce que les chiffres disent sans essai, dans l'ordre de ce qui compte : [{txt, do, good}]. Trois au plus."""
    W, X, out = [t for t in L if t.net > 0], [t for t in L if t.net < 0], []
    if len(W) < GROUP or len(X) < GROUP:
        return out
    r = mean([t.net for t in X]) / -mean([t.net for t in W])
    if r >= 1.4:
        out.append((r, {"txt": f"Une perte te coûte {fr(r)} fois ce que te rapporte un gain.", "do": "Coupe plus tôt ce qui perd, ou laisse courir plus loin ce qui gagne.", "good": False}))
    elif r <= 0.75:
        out.append((0.5, {"txt": f"Un gain te rapporte {fr(1 / r)} fois ce que te coûte une perte.", "do": "Tu peux te tromper plus souvent que tu n'as raison et gagner quand même. Garde cette façon de couper.", "good": True}))
    a, b = median([t.t1 - t.t0 for t in W if not t.cut]), median([t.t1 - t.t0 for t in X if not t.cut])
    if a and b and b >= 2 * a:
        out.append((b / a, {"txt": f"Tu gardes tes pertes {fr(b / a) if b < 9.5 * a else round(b / a)} fois plus longtemps que tes gains.", "do": f"Tes gagnants durent {span(a)}, tes perdants {span(b)}. Un trade qui n'a rien donné au bout de {span(2 * a)} mérite qu'on se pose la question.", "good": False}))
    won, cost = sum(t.pnl for t in L if t.pnl > 0), sum(t.fees - t.funding for t in L)
    if won > 0 and cost >= 0.15 * won:
        mk = sum(t.taker for t in L) / (sum(t.vol for t in L) or 1.0)
        out.append((1 + 4 * cost / won, {"txt": f"Frais et funding prennent {round(cost / won * 100)}\u00a0% de ce que tes trades gagnants rapportent ({usd(cost, False)}).", "do": "Moins de trades, tenus plus longtemps." + (f" {round(mk * 100)}\u00a0% de tes ordres passent au marché : un ordre limite coûte moins cher." if mk >= 0.5 else ""), "good": False}))
    big = sorted(X, key=lambda t: t.net)[:3]
    top = -sum(t.net for t in big)
    if len(L) >= 30 and top >= 0.5 * -sum(t.net for t in X):
        k = top / mean([t.net for t in W])
        out.append((1.5, {"txt": f"Tes 3 pires trades font {round(top / -sum(t.net for t in X) * 100)}\u00a0% de toutes tes pertes.", "do": f"Il a fallu l'équivalent de {round(k)} trades gagnants pour les effacer. Une perte maximale fixée d'avance évite ça.", "good": False}))
    return [f for _, f in sorted(out, key=lambda x: -x[0])][:3]


def advice(L: list, paths: dict) -> dict:
    """Pour la page : les changements qui tiennent, et les faits."""
    if len(L) < NEED:
        return {"few": True, "need": NEED, "list": [], "facts": []}
    C = candidates(L, paths)[:SHOWN]
    return {"few": False, "need": NEED, "list": [say(k, x, L, r) for k, x, _, r in C], "facts": facts(L), "proof": PROOF if C else ""}
