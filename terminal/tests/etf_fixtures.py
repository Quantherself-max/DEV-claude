"""V65 : pages Farside de test, faites avec de VRAIS chiffres du tableau Farside (extrait lu le 20/11/2026 pour le bitcoin, le 23/10/2026 pour
le solana : en millions de dollars, sorties entre parenthèses). Deux mises en page HTML différentes pour vérifier que la lecture ne dépend
pas du balisage (émetteurs de FSOL et TSOL : Fidelity et 21Shares) : en-tête en une ligne (émetteur, symbole et frais séparés par des retours à la ligne), ou en-tête sur trois lignes."""
from __future__ import annotations

BTC_HEAD = [("Blackrock", "IBIT", "0.25%"), ("Fidelity", "FBTC", "0.25%"), ("Bitwise", "BITB", "0.20%"), ("Ark", "ARKB", "0.21%"),
            ("Invesco", "BTCO", "0.25%"), ("Franklin", "EZBC", "0.19%"), ("Valkyrie", "BRRR", "0.25%"), ("VanEck", "HODL", "0.20%"),
            ("WTree", "BTCW", "0.25%"), ("MS", "MSBT", "0.14%"), ("Grayscale", "GBTC", "1.50%"), ("Grayscale", "BTC", "0.15%")]
BTC_ROWS = [
    ("09 Nov 2026", "(213.2) | 0.0 | 0.0 | (9.9) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 22.1 | 0.0 | 0.0 | (201.0)"),
    ("10 Nov 2026", "(78.2) | (36.8) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 20.0 | 0.0 | 0.0 | (95.0)"),
    ("11 Nov 2026", "(269.7) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 9.0 | (39.1) | 0.0 | (299.8)"),
    ("12 Nov 2026", "(203.8) | (32.6) | (26.4) | (18.5) | 0.0 | 0.0 | 0.0 | (6.1) | 0.0 | 3.3 | 0.0 | 0.0 | (284.1)"),
    ("13 Nov 2026", "(143.5) | (41.9) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (185.4)"),
    ("16 Nov 2026", "76.5 | (11.3) | 0.0 | (4.3) | (6.5) | (3.8) | 0.0 | 0.0 | 0.0 | (1.5) | (34.6) | (6.6) | 7.9"),
    ("17 Nov 2026", "(209.5) | 0.0 | 0.0 | (13.1) | 0.0 | 0.0 | (3.6) | 0.0 | 0.0 | 2.9 | (17.7) | 1.1 | (239.9)"),
    ("18 Nov 2026", "(148.7) | (69.3) | (36.6) | (19.3) | 0.0 | 0.0 | 0.0 | (1.8) | 0.0 | 0.0 | (20.3) | (10.5) | (306.5)"),
    ("19 Nov 2026", "(541.1) | (45.9) | 0.0 | (31.3) | 0.0 | 0.0 | 0.0 | 0.0 | 0.3 | 49.6 | (13.9) | 0.0 | (582.3)"),
    ("20 Nov 2026", "(544.7) | (72.4) | (7.0) | 0.0 | 0.0 | (1.7) | 0.0 | 0.0 | 0.0 | 2.3 | (32.8) | (12.9) | (669.2)"),
]
BTC_FOOT = [("Minimum", "(544.7) | (356.6) | (280.7) | (327.9) | (62.0) | (74.1) | (74.8) | (38.4) | (53.8) | (5.3) | (642.5) | (318.2) | (1,113.7)")]

SOL_HEAD = [("Bitwise", "BSOL", "0.20% / 6%"), ("VanEck", "VSOL", "0.30% / 25%"), ("Fidelity", "FSOL", "0.25% / 15%"), ("21Shares", "TSOL", "0.21% / 10%+"),
            ("Franklin", "SOEZ", "0.19% / 8%"), ("ms", "MSOL", "0.14% / 5%"), ("Grayscale", "GSOL", "0.19% / 7%")]
SOL_ROWS = [
    ("Seed", "222.9 | 7.3 | 3.0 | 111.0 | 2.4 |  | 102.7* | 449.3"),
    ("05 Oct 2026", "(7.1) | 0.0 | (2.1) | 0.0 | 0.0 | 0.0 | 0.0 | (9.2)"),
    ("06 Oct 2026", "0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (3.7) | (3.7)"),
    ("07 Oct 2026", "(4.8) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (4.8)"),
    ("08 Oct 2026", "(5.3) | 0.0 | 0.0 | 0.0 | 0.0 | 1.8 | 0.0 | (3.5)"),
    ("09 Oct 2026", "(3.8) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (3.8)"),
    ("12 Oct 2026", "0.0 | (0.7) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (0.7)"),
    ("13 Oct 2026", "(1.0) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (1.0)"),
    ("14 Oct 2026", "(1.3) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (1.3)"),
    ("15 Oct 2026", "(3.8) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (6.0) | (9.8)"),
    ("16 Oct 2026", "(12.7) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (12.7)"),
    ("19 Oct 2026", "(4.9) | 0.0 | (1.8) | 0.0 | 0.0 | 0.0 | 0.0 | (6.7)"),
    ("20 Oct 2026", "0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (2.6) | (2.6)"),
    ("21 Oct 2026", "0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.6 | 0.0 | 0.6"),
    ("22 Oct 2026", "(5.7) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (3.2) | (8.9)"),
    ("23 Oct 2026", "- | - | - | - | - | - | - | 0.0"),
]
SOL_FOOT = [("Total", "1,169.4 | 20.4 | 228.7 | (97.5) | 13.3 | 43.1 | 154.1 | 1,532"),
            ("Average", "4.7 | 0.1 | 1.0 | (0.4) | 0.1 | 0.7 | 0.6 | 6.2"),
            ("Maximum", "69.5 | 3.3 | 38.7 | 6.0 | 1.7 | 19.0 | 18.5 | 86.7"),
            ("Minimum", "(18.1) | (3.2) | (6.0) | (41.8) | 0.0 | (3.2) | (6.0) | (32.9)")]


def _cells(txt):
    return [c.strip() for c in txt.split("|")]


def _value(v):
    if v.startswith("("):                                            # Farside colore les sorties en rouge
        return f'<span class="redFont">{v}</span>'
    return f'<span class="tabletext">{v}</span>'


def page_one_header(head, rows, foot, first="Fee"):
    """En-tête sur une ligne : « Blackrock<br>IBIT<br>0.25% » dans chaque case, comme le rendu du site."""
    th = "".join(f"<th><span class='tabletext'>{a}<br>{b}<br>{c}</span></th>" for a, b, c in head)
    body = "".join(f"<tr><td><span class='tabletext'>{d}</span></td>{''.join(f'<td>{_value(v)}</td>' for v in _cells(vals))}</tr>" for d, vals in rows + foot)
    return (f"<html><head><title>Flow (US$m) – Farside Investors</title></head><body><table class='etf'><thead><tr><th>{first}</th>{th}<th>Total</th></tr>"
            f"</thead><tbody>{body}</tbody></table><table><tr><td>autre tableau</td></tr></table></body></html>")


def page_three_rows(head, rows, foot):
    """En-tête sur trois lignes (émetteur, symbole, frais), une ligne de titre fusionnée sur toute la largeur et des espaces insécables."""
    n = len(head) + 2
    r1 = "<tr><td></td>" + "".join(f"<td>{a}</td>" for a, _, _ in head) + "<td></td></tr>"
    r2 = "<tr><td></td>" + "".join(f"<td><b>{b}</b></td>" for _, b, _ in head) + "<td>Total</td></tr>"
    r3 = "<tr><td>Fee</td>" + "".join(f"<td>{c}</td>" for _, _, c in head) + "<td></td></tr>"
    body = "".join(f"<tr><td>{d.replace(' ', '&nbsp;')}</td>{''.join(f'<td>{v}</td>' for v in _cells(vals))}</tr>" for d, vals in rows + foot)
    return f"<table><tr><td colspan='{n}'>Flux en millions de dollars</td></tr>{r1}{r2}{r3}{body}</table>"


BTC_HTML = page_one_header(BTC_HEAD, BTC_ROWS, BTC_FOOT)
BTC_HTML_3 = page_three_rows(BTC_HEAD, BTC_ROWS, BTC_FOOT)
SOL_HTML = page_one_header(SOL_HEAD, SOL_ROWS, SOL_FOOT, first="Fee / Staking fee")
CLOUDFLARE = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body><div id='challenge-error-text'>Enable JavaScript</div></body></html>"
