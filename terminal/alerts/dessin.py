"""V69 : petite boite a dessin en Python pur (aucune bibliotheque a installer) pour les bilans macro envoyes en image sur Telegram.
Une toile de pixels, des formes lissees (polygones, traits, arcs, textes) et l'ecriture en PNG. Les lettres sont les contours de la police
Inter (alerts/inter.json, licence SIL Open Font License 1.1, texte dans web/vendor/LICENSE-inter.txt)."""
from __future__ import annotations
import json
import math
import re
import struct
import zlib
from functools import lru_cache
from itertools import accumulate
from pathlib import Path

SUB = 4                                             # lignes d'essai par pixel : bords lisses
FULL = 256 // SUB
_LEVEL = bytes(min(255, i) for i in range(1024))    # couverture 0..256 -> 0..255
_RUNS = re.compile(rb"\xff+|[^\x00\xff]+")


def rgb(c) -> tuple:
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(c, str) else c


@lru_cache(maxsize=512)
def _mix(c: int, a: int) -> bytes:
    """Table de melange d'une composante : ancien -> nouveau, pour une opacite a (0 a 255)."""
    return bytes((v * (255 - a) + c * a + 127) // 255 for v in range(256))


@lru_cache(maxsize=1)
def _font() -> dict:
    return json.loads((Path(__file__).parent / "inter.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1024)
def _glyph(ch: str, bold: bool) -> tuple:
    """(avance, contours) d'une lettre, en millieme-24 de corps ; les courbes sont decoupees en petits segments."""
    f = _font()["b" if bold else "r"]
    adv, path = f.get(ch) or f.get({"\u00a0": " ", "\u202f": " ", "\u2009": " "}.get(ch, "?"))
    if ch in "\u202f\u2009":
        adv = adv * 7 // 10                         # espace fine des milliers
    out, cur, pts = [], (0, 0), []
    for op, nums in re.findall(r"([MLQ])([-\d ]+)", path):
        v = [int(x) for x in nums.split()]
        if op == "M":
            if pts:
                out.append(pts)
            pts = [(v[0], v[1])]
        elif op == "L":
            pts.append((v[0], v[1]))
        else:
            (x0, y0), (x1, y1, x2, y2) = cur, v
            n = 5 if abs(x2 - x0) + abs(y2 - y0) > 60 else 3
            pts += [((1 - t) ** 2 * x0 + 2 * t * (1 - t) * x1 + t * t * x2, (1 - t) ** 2 * y0 + 2 * t * (1 - t) * y1 + t * t * y2) for t in (i / n for i in range(1, n + 1))]
        cur = pts[-1]
    if pts:
        out.append(pts)
    return adv, out


class Toile:
    def __init__(self, w: int, h: int, bg):
        self.w, self.h = w, h
        self.rows = [bytearray(bytes(rgb(bg)) * w) for _ in range(h)]

    # ---------- remplissage : regle « non nul », bords lisses ----------
    def fill(self, polys, color, alpha=1.0) -> None:
        """Remplit un ou plusieurs contours fermes [[(x, y), ...], ...]. alpha : nombre, ou (haut, bas) pour un degrade vertical."""
        edges = []
        for p in polys:
            for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
                if y0 != y1:
                    edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), 1) if y0 < y1 else (y1, y0, x1, (x0 - x1) / (y0 - y1), -1))
        if not edges:
            return
        edges.sort()
        xs = [x for p in polys for x, _ in p]
        left, right = max(0, math.floor(min(xs))), min(self.w, math.ceil(max(xs)) + 1)
        top, bot = edges[0][0], max(e[1] for e in edges)
        if right <= left:
            return
        col, n, live, k, W = rgb(color), len(edges), [], 0, right - left
        for y in range(max(0, math.floor(top)), min(self.h, math.ceil(bot))):
            while k < n and edges[k][0] < y + 1:
                live.append(edges[k])
                k += 1
            live = [e for e in live if e[1] > y]
            if not live:
                continue
            acc = [0.0] * (W + 2)
            for s in range(SUB):
                yy = y + (s + 0.5) / SUB
                wind, a = 0, 0.0
                for x, d in sorted((x0 + (yy - y0) * q, d) for y0, y1, x0, q, d in live if y0 <= yy < y1):
                    if wind == 0:
                        a = x
                    wind += d
                    if wind == 0:
                        xa, xb = max(0.0, a - left), min(float(W), x - left)
                        if xb > xa:
                            i, j = int(xa), int(xb)
                            acc[i] += FULL * (1 - xa + i)
                            acc[i + 1] += FULL * (xa - i)
                            acc[j] -= FULL * (1 - xb + j)
                            acc[j + 1] -= FULL * (xb - j)
            op = alpha if not isinstance(alpha, tuple) else alpha[0] + (alpha[1] - alpha[0]) * (y - top) / max(1.0, bot - top)
            self._row(y, left, bytes(_LEVEL[max(0, round(v))] for v in accumulate(acc[:W])), col, op)

    def _row(self, y, left, cov, col, op) -> None:
        row, a = self.rows[y], max(0, min(255, round(op * 255)))
        for m in _RUNS.finditer(cov):
            i, j = m.span()
            if cov[i] == 255 and (j - i > 2 or cov[i:j] == b"\xff" * (j - i)):
                p, q = 3 * (left + i), 3 * (left + j)
                if a == 255:
                    row[p:q] = bytes(col) * (j - i)
                else:
                    for c in range(3):
                        row[p + c:q:3] = row[p + c:q:3].translate(_mix(col[c], a))
            else:
                for x in range(i, j):
                    t, p = cov[x] * a // 255, 3 * (left + x)
                    for c in range(3):
                        row[p + c] += (col[c] - row[p + c]) * t // 255

    # ---------- formes ----------
    def rect(self, x, y, w, h, color, r=0, alpha=1.0) -> None:
        if w <= 0 or h <= 0:
            return
        r = min(r, w / 2, h / 2)
        if r <= 0:
            p = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        else:
            p = [(cx + r * math.cos(t), cy + r * math.sin(t)) for cx, cy, q in ((x + w - r, y + r, 3), (x + w - r, y + h - r, 0), (x + r, y + h - r, 1), (x + r, y + r, 2))
                 for t in (math.pi / 2 * (q + i / 6) for i in range(7))]
        self.fill([p], color, alpha)

    def card(self, x, y, w, h, fill, line, r=20) -> None:
        self.rect(x, y, w, h, line, r)
        self.rect(x + 2, y + 2, w - 4, h - 4, fill, r - 2)

    def circle(self, x, y, r, color, alpha=1.0) -> None:
        n = max(12, int(r * 1.6))
        self.fill([[(x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n)) for i in range(n)]], color, alpha)

    def arc(self, cx, cy, r, width, a0, a1, color, alpha=1.0) -> None:
        """Arc de couronne, angles en radians (0 a droite, sens inverse des aiguilles d'une montre)."""
        n, ro, ri = 40, r + width / 2, r - width / 2
        A = [a0 + (a1 - a0) * i / n for i in range(n + 1)]
        self.fill([[(cx + ro * math.cos(a), cy - ro * math.sin(a)) for a in A] + [(cx + ri * math.cos(a), cy - ri * math.sin(a)) for a in reversed(A)]], color, alpha)

    def line(self, pts, width, color, alpha=1.0, dash=None) -> None:
        """Trait continu ou pointille (dash = (plein, vide)), jointures rondes."""
        if dash:
            on, off = dash
            seg, left, draw = [pts[0]], on, True
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                d, pos = math.hypot(x1 - x0, y1 - y0), 0.0
                while d - pos > left:
                    pos += left
                    q = (x0 + (x1 - x0) * pos / d, y0 + (y1 - y0) * pos / d)
                    if draw:
                        self.line(seg + [q], width, color, alpha)
                    seg, draw = [q], not draw
                    left = on if draw else off
                left -= d - pos
                seg.append((x1, y1))
            if draw and len(seg) > 1:
                self.line(seg, width, color, alpha)
            return
        r, polys = width / 2, []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            d = math.hypot(x1 - x0, y1 - y0)
            if d:
                nx, ny = -(y1 - y0) / d * r, (x1 - x0) / d * r
                polys.append([(x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny)])
        if width > 2:
            polys += [[(x + r * math.cos(-t), y + r * math.sin(-t)) for t in (math.pi * i / 5 for i in range(10))] for x, y in pts[1:-1]]
        for i, p in enumerate(polys):                # tous dans le meme sens : les morceaux qui se recouvrent s'ajoutent
            if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1])) < 0:
                polys[i] = p[::-1]
        self.fill(polys, color, alpha)

    def tri(self, x, y, s, up, color) -> None:
        """Petit triangle plein (hausse ou baisse), centre sur (x, y)."""
        k = -1 if up else 1
        self.fill([[(x - s / 2, y - k * s * 0.42), (x + s / 2, y - k * s * 0.42), (x, y + k * s * 0.46)]], color)

    # ---------- textes ----------
    @staticmethod
    def width(s: str, size: float, bold=False) -> float:
        return sum(_glyph(c, bold)[0] for c in s) * size / 1024

    def text(self, x, y, s, size, color, bold=False, anchor="l") -> float:
        """Ecrit s, y = ligne de base ; anchor : l (gauche), m (milieu), r (droite). Rend la position de fin."""
        w = self.width(s, size, bold)
        x -= w if anchor == "r" else w / 2 if anchor == "m" else 0
        k = size / 1024
        for c in s:
            adv, cont = _glyph(c, bold)
            if cont:
                self.fill([[(x + px * k, y - py * k) for px, py in p] for p in cont], color)
            x += adv * k
        return x

    def rich(self, x, y, parts, size, anchor="l") -> float:
        """Suite de (texte, couleur, gras) sur une ligne."""
        w = sum(self.width(t, size, b) for t, _, b in parts)
        x -= w if anchor == "r" else w / 2 if anchor == "m" else 0
        for t, c, b in parts:
            x = self.text(x, y, t, size, c, b)
        return x

    def fit(self, s, size, bold, room) -> str:
        """Coupe un texte trop long pour la place, avec des points de suspension."""
        if self.width(s, size, bold) <= room:
            return s
        while s and self.width(s.rstrip() + "…", size, bold) > room:
            s = s[:-1]
        return s.rstrip(" ,;:") + "…"

    def wrap(self, s, size, bold, room, lines=2) -> list:
        out, cur, words = [], "", s.split(" ")
        for i, w in enumerate(words):
            t = f"{cur} {w}".strip()
            if cur and self.width(t, size, bold) > room:
                if len(out) == lines - 1:
                    return out + [self.fit(" ".join([cur] + words[i:]), size, bold, room)]
                out.append(cur)
                cur = w
            else:
                cur = t
        return out + ([cur] if cur else [])

    # ---------- fichier ----------
    def png(self) -> bytes:
        def part(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        raw = b"".join(b"\x00" + bytes(r) for r in self.rows)
        return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw, 7)) + part(b"IEND", b"")
