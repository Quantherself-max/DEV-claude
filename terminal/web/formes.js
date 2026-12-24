// V69 : les formes des outils de dessin (dessins.js s'occupe de la souris, des réglages et de l'enregistrement).
// Chaque forme est fixée à des points « heure, prix » (it.pts) : elle garde sa place sur toutes les unités de temps. Ici : combien de points,
// ses réglages, son icône et ce qu'elle trace. Familles : canaux et fourchettes, Fibonacci et Gann, figures et vagues, mesures et volume,
// pinceaux et formes, notes et repères.
const Formes = (() => {
  'use strict';
  const NBSP = '\u00a0';
  const NF = {}, N = (v, d = 2) => (NF[d] || (NF[d] = new Intl.NumberFormat('fr-FR', {minimumFractionDigits: d, maximumFractionDigits: d}))).format(Number(v));      // V71 : gardé d'un nombre à l'autre
  const F = v => LT.fmtP(v);
  const pctS = v => (v > 0 ? '+' : v < 0 ? '−' : '') + N(Math.abs(v), Math.abs(v) >= 100 ? 0 : 2) + NBSP + '%';
  const sg = v => (v > 0 ? '+' : v < 0 ? '−' : '') + F(Math.abs(v));
  const dur = s => { s = Math.abs(s); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.round(s % 3600 / 60); return d >= 1 ? `${d} j${h ? ` ${h} h` : ''}` : h >= 1 ? `${h} h${m ? ` ${m} min` : ''}` : `${m} min`; };
  // ---------- briques : trait (l), texte (t), ellipse (e) ----------
  const ln = (p, o) => Object.assign({k: 'l', p}, o);
  const tx = (x, y, s, o) => Object.assign({k: 't', x, y, s: String(s)}, o);
  const el = (x, y, rx, ry, o) => Object.assign({k: 'e', x, y, rx, ry}, o);
  const yAt = (a, b, x) => a.y + (b.y - a.y) * (x - a.x) / ((b.x - a.x) || 1e-6);
  const mid = (a, b) => ({x: (a.x + b.x) / 2, y: (a.y + b.y) / 2});
  const xy = q => q.map(a => [a.x, a.y]);
  function ray(a, b, G, l, r) {                        // segment a → b, prolongé jusqu'aux bords à gauche et/ou à droite
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy), k = len > 0.5 ? (G.pw + G.cb) * 3 / len : 0;
    return [[l ? a.x - dx * k : a.x, l ? a.y - dy * k : a.y], [r ? b.x + dx * k : b.x, r ? b.y + dy * k : b.y]];
  }
  const LVC = {'-0.618': '#e24d8b', '-0.272': '#9887ef', 0: '#94a3b8', 0.236: '#f2415a', 0.382: '#f97316', 0.5: '#14b39c', 0.618: '#22b8cf', 0.705: '#fbb315', 0.786: '#4386f7', 0.886: '#9887ef', 1: '#94a3b8', 1.272: '#9887ef', 1.414: '#e24d8b', 1.618: '#4386f7', 2: '#14b39c', 2.618: '#e24d8b', 3.618: '#f97316', 4.236: '#9887ef', 0.25: '#f97316', 0.75: '#4386f7'};
  const lvCol = (it, l) => it.mono ? it.color : LVC[l] || it.color;
  const lvTxt = l => String(l).replace('-', '−').replace('.', ',');
  const LV = {fib: [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1], fibx: [0, 0.382, 0.618, 1, 1.272, 1.618, 2.618], fibch: [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.618], fibfan: [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1], gannbox: [0, 0.25, 0.382, 0.5, 0.618, 0.75, 1]};
  const LVALL = {fib: [-0.618, -0.272, 0, 0.236, 0.382, 0.5, 0.618, 0.705, 0.786, 0.886, 1, 1.272, 1.414, 1.618, 2, 2.618, 3.618, 4.236], fibx: [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.414, 1.618, 2, 2.618, 3.618, 4.236], fibch: [-0.618, 0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618, 2, 2.618], fibfan: [0, 0.236, 0.25, 0.382, 0.5, 0.618, 0.75, 0.786, 1], gannbox: [0, 0.25, 0.382, 0.5, 0.618, 0.75, 1]};
  const lvs = it => (Array.isArray(it.lv) && it.lv.length ? it.lv : LV[it.type]).slice().sort((a, b) => a - b);
  const PLATE = 'rgba(11,14,20,.74)';                  // fond discret sous un texte posé sur les bougies
  // lignes horizontales d'un jeu de niveaux entre x0 et x1, avec leurs bandes et leurs étiquettes
  function levels(it, L, price, x0, x1, D, G) {
    const P = [], ys = L.map(l => ({l, p: price(l)})).map(o => ({...o, y: D.py(o.p)})).filter(o => o.y != null), far = x1 > G.pw;
    if ((it.fill || 0) > 0) for (let i = 1; i < ys.length; i++) P.push(ln([[x0, ys[i - 1].y], [x1, ys[i - 1].y], [x1, ys[i].y], [x0, ys[i].y]], {close: 1, stroke: 0, fill: it.fill, c: lvCol(it, ys[i].l), hit: 0}));
    let last = -99;
    ys.forEach(o => {
      P.push(ln([[x0, o.y], [x1, o.y]], {c: lvCol(it, o.l)}));
      if (x1 < 8 || x0 > G.pw || Math.abs(o.y - last) < 13) return;            // dessin sorti de l'écran, ou deux niveaux trop serrés : pas d'étiquette
      last = o.y;
      const s = lvTxt(o.l) + (it.lp === false ? '' : ` (${F(o.p)})`), st = {c: lvCol(it, o.l), fs: 11, nohit: 1, bg: PLATE, pd: 4};
      P.push(x0 < 96 || far ? tx(Math.max(4, x0 + 4), o.y - 2, s, {bl: 'bottom', ...st}) : tx(x0 - 4, o.y, s, {al: 'right', bl: 'middle', ...st}));
    });
    return P;
  }
  const tag = (x, y, s, c, o) => tx(x, y, s, Object.assign({bg: c, c: Dessins.light(c) ? '#0b0e14' : '#fff', fs: 11, b: 1, al: 'center', bl: 'middle'}, o));
  const ratio = (a, b, c) => Math.abs(a.p - b.p) > 0 ? N(Math.abs(c.p - b.p) / Math.abs(b.p - a.p), 3) : '';
  const peak = (q, i) => { const n = [q[i - 1], q[i + 1]].filter(Boolean), m = n.reduce((s, z) => s + z.y, 0) / (n.length || 1); return q[i].y <= m; };   // ce point est-il un sommet ?
  const names = (q, L, it, ring) => q.map((z, i) => L[i] == null ? null : tag(z.x, z.y + (peak(q, i) ? -16 : 16), L[i], it.color, {ring})).filter(Boolean);
  // ---------- volume : profil et VWAP calculés sur les bougies affichées ----------
  function profile(b, it, x0, x1, D, right) {
    const rows = 56; let lo = Infinity, hi = -Infinity, tot = 0;
    b.forEach(c => { lo = Math.min(lo, c[3]); hi = Math.max(hi, c[2]); tot += c[5] || 0; });
    if (!(hi > lo) || !tot) return null;
    const st = (hi - lo) / rows, V = new Float64Array(rows), U = new Float64Array(rows);
    b.forEach(c => { const i0 = Math.max(0, Math.floor((c[3] - lo) / st)), i1 = Math.min(rows - 1, Math.floor((c[2] - lo) / st)), v = (c[5] || 0) / (i1 - i0 + 1), up = c[4] >= c[1]; for (let i = i0; i <= i1; i++) { V[i] += v; if (up) U[i] += v; } });
    let pk = 0; V.forEach((v, i) => { if (v > V[pk]) pk = i; });
    let a = pk, z = pk, s = V[pk]; const sum = V.reduce((x, y) => x + y, 0);
    while (s < sum * 0.7 && (a > 0 || z < rows - 1)) { const dn = a > 0 ? V[a - 1] : -1, up = z < rows - 1 ? V[z + 1] : -1; if (up >= dn) s += V[++z]; else s += V[--a]; }
    const W = Math.max(30, (x1 - x0) * (right || 0.62)), P = [], y = i => D.py(lo + i * st), gap = 0.6;
    for (let i = 0; i < rows; i++) {
      if (!(V[i] > 0)) continue;
      const ya = y(i + 1), yb = y(i); if (ya == null || yb == null) continue;
      const w = V[i] / V[pk] * W, u = w * (U[i] / V[i]), al = i >= a && i <= z ? 0.62 : 0.28;
      P.push(ln([[x0, ya + gap], [x0 + u, ya + gap], [x0 + u, yb], [x0, yb]], {close: 1, stroke: 0, fill: al, c: it.upc || '#14b39c', hit: 0}));
      P.push(ln([[x0 + u, ya + gap], [x0 + w, ya + gap], [x0 + w, yb], [x0 + u, yb]], {close: 1, stroke: 0, fill: al, c: it.dnc || '#f2415a', hit: 0}));
    }
    const poc = lo + (pk + 0.5) * st, yp = D.py(poc);
    if (yp != null) P.push(ln([[x0, yp], [x1, yp]], {c: '#ffffff', w: 1.4}), tx(x0 + W + 6, yp - 3, 'POC ' + F(poc), {bl: 'bottom', c: '#e8ebf2', fs: 11, nohit: 1}));
    [[z + 1, 'VAH'], [a, 'VAL']].forEach(([i, n]) => { const v = lo + i * st, yy = D.py(v); if (yy != null) P.push(ln([[x0, yy], [x1, yy]], {c: '#94a3b8', w: 1, st: 1}), tx(x0 + W + 6, yy - 3, n + ' ' + F(v), {bl: 'bottom', c: '#94a3b8', fs: 11, nohit: 1})); });
    const yh = D.py(hi), yl = D.py(lo);
    return {P, box: yh == null || yl == null ? null : [x0, yh, x0 + W, yl]};
  }
  const chanLab = (A, B) => ({x: (A[0][0] + A[1][0]) / 2, y: Math.min((A[0][1] + A[1][1]) / 2, (B[0][1] + B[1][1]) / 2) - 6, al: 'center', bl: 'bottom'});
  // boîte de mesure (prix, temps, ou les deux)
  function measure(q, it, D, G, kind) {
    const [a, b] = q, up = b.p >= a.p, c = kind === 'date' ? it.color : up ? it.upc || '#4386f7' : it.dnc || '#f2415a', l = Math.min(a.x, b.x), r = Math.max(a.x, b.x), t = Math.min(a.y, b.y), z = Math.max(a.y, b.y), P = [];
    const nb = Math.round((b.t - a.t) / D.per()), L = [];
    P.push(ln([[l, t], [r, t], [r, z], [l, z]], {close: 1, stroke: 0, fill: it.fill == null ? 0.14 : it.fill, c}));
    if (kind !== 'date') { P.push(ln([[l, a.y], [r, a.y]], {c, w: 1}), ln([[l, b.y], [r, b.y]], {c, w: 1}), ln([[(l + r) / 2, a.y], [(l + r) / 2, b.y]], {c, w: 1.4, ar: 'end'})); L.push(`${sg(b.p - a.p)} (${pctS((b.p / a.p - 1) * 100)})`); }
    if (kind !== 'price') { const m = (a.y + b.y) / 2; P.push(ln([[a.x, t], [a.x, z]], {c, w: 1}), ln([[b.x, t], [b.x, z]], {c, w: 1}), ln([[a.x, m], [b.x, m]], {c, w: 1.4, ar: 'end'})); L.push(`${Math.abs(nb)} bougie${Math.abs(nb) > 1 ? 's' : ''} · ${dur(b.t - a.t)}`); }
    if (kind === 'both') { const v = D.bars(Math.min(a.t, b.t), Math.max(a.t, b.t)).reduce((s, k) => s + (k[5] || 0), 0); if (v > 0) L.push('volume ' + LT.fmtQty(v)); }
    P.push(tag((l + r) / 2, kind === 'date' || up ? t - 10 - L.length * 7 : z + 10 + L.length * 7, L.join('\n'), c, {fs: 12}));
    return {P};
  }
  // cadre d'une note, avec sa pointe vers le point visé
  function bubble(it, D, at, cx, cy) {
    const fs = it.fs || 13, lh = Math.round(fs * 1.35), lines = String(it.text || '…').split('\n'), ctx = D.ctx;
    ctx.font = D.font(fs, it.bold);
    const w = Math.max(26, ...lines.map(s => ctx.measureText(s).width)) + 18, h = lines.length * lh + 12, x0 = cx - w / 2, y0 = cy - h / 2;
    const c = it.color, P = [], dx = at.x - cx, dy = at.y - cy, out = Math.abs(dx) > w / 2 || Math.abs(dy) > h / 2;
    if (out) {                                          // la pointe part du bord le plus proche
      const side = Math.abs(dy) / h > Math.abs(dx) / w, s = 6, bx = side ? Math.max(x0 + 14, Math.min(x0 + w - 14, at.x)) : dx > 0 ? x0 + w - 1 : x0 + 1, by = side ? (dy > 0 ? y0 + h - 1 : y0 + 1) : Math.max(y0 + 10, Math.min(y0 + h - 10, at.y));
      P.push(ln(side ? [[bx - s, by], [at.x, at.y], [bx + s, by]] : [[bx, by - s], [at.x, at.y], [bx, by + s]], {close: 1, fill: 1, c, stroke: 0}));
    }
    P.push(ln([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], {close: 1, fill: 1, c, stroke: 0, round: 7}));
    lines.forEach((s, i) => P.push(tx(x0 + 9, y0 + 6 + lh * (i + 0.5), s, {bl: 'middle', c: Dessins.light(c) ? '#0b0e14' : '#fff', fs, b: it.bold, nohit: 1, plain: 1})));
    return {P, box: [x0, y0, x0 + w, y0 + h], ed: {x: x0 + 3, y: y0 + 1}};
  }
  const poly = (L, o = {}) => ({n: L.length, geom: (q, it) => ({P: [...(it.fill > 0 && o.fill ? o.fill.map(ix => ln(ix.map(i => [q[i].x, q[i].y]), {close: 1, stroke: 0, fill: it.fill})) : []), ln(xy(q)), ...names(q, L, it, o.ring)]})});

  const DEFS = {
    cross: {n: 1, name: 'Croix', def: {color: '#94a3b8', w: 1, st: 2}, geom: (q, it, D, G) => ({P: [ln([[-2, q[0].y], [G.pw + 2, q[0].y]]), ln([[q[0].x, -2], [q[0].x, G.cb + 2]])], axis: 1})},
    // ----- canaux et fourchettes -----
    channel: {n: 3, name: 'Canal parallèle', steps: ['début de la ligne', 'fin de la ligne', 'largeur du canal'], def: {color: '#4386f7', w: 2, st: 0, fill: 0.1, mid: true}, opts: ['mid', 'extL', 'extR'],
      geom(q, it, D, G) {
        const [a, b, c] = q, vert = Math.abs(b.x - a.x) < 1, ox = vert ? c.x - a.x : 0, oy = vert ? 0 : c.y - yAt(a, b, c.x), A = ray(a, b, G, it.extL, it.extR), B = A.map(([x, y]) => [x + ox, y + oy]);
        return {P: [ln([A[0], A[1], B[1], B[0]], {close: 1, stroke: 0, fill: it.fill}), ln(A), ln(B), ...(it.mid === false ? [] : [ln(A.map(([x, y]) => [x + ox / 2, y + oy / 2]), {st: 1, w: 1})])], lab: chanLab(A, B)};
      }},
    flat: {n: 3, name: 'Sommet ou fond plat', steps: ['début de la ligne inclinée', 'fin de la ligne inclinée', 'hauteur du côté plat'], def: {color: '#f97316', w: 2, st: 0, fill: 0.1}, opts: ['extR'],
      geom(q, it, D, G) { const [a, b, c] = q, A = ray(a, b, G, false, it.extR), B = [[A[0][0], c.y], [A[1][0], c.y]]; return {P: [ln([A[0], A[1], B[1], B[0]], {close: 1, stroke: 0, fill: it.fill}), ln(A), ln(B)], lab: chanLab(A, B)}; }},
    regr: {n: 2, name: 'Canal de régression', steps: ['première bougie', 'dernière bougie'], def: {color: '#4386f7', w: 1, st: 0, fill: 0.12}, opts: ['extR'],
      geom(q, it, D, G) {                               // droite la plus proche des clôtures, et deux écarts-types de chaque côté
        const b = D.bars(Math.min(q[0].t, q[1].t), Math.max(q[0].t, q[1].t)), n = b.length; if (n < 3) return null;
        let sx = 0, sy = 0, xxs = 0, xys = 0, yys = 0; b.forEach((c, i) => { sx += i; sy += c[4]; xxs += i * i; xys += i * c[4]; yys += c[4] * c[4]; });
        const k = (n * xys - sx * sy) / (n * xxs - sx * sx || 1), m = (sy - k * sx) / n; let e = 0; b.forEach((c, i) => { e += (c[4] - m - k * i) ** 2; });
        const s = Math.sqrt(e / n), R = (n * xys - sx * sy) / (Math.sqrt((n * xxs - sx * sx) * (n * yys - sy * sy)) || 1), xa = D.tx(b[0][0], G), xb = D.tx(b[n - 1][0], G), at = (i, z) => D.py(m + k * i + z * s);
        if (xa == null || xb == null) return null;
        const line = z => { const y0 = at(0, z), y1 = at(n - 1, z); return y0 == null || y1 == null ? null : ray({x: xa, y: y0}, {x: xb, y: y1}, G, false, it.extR); }, U = line(2), M = line(0), L = line(-2); if (!U || !M || !L) return null;
        const F1 = q[0].t <= q[1].t ? [0, 1] : [1, 0];
        return {P: [ln([U[0], U[1], M[1], M[0]], {close: 1, stroke: 0, fill: it.fill, c: '#14b39c'}), ln([M[0], M[1], L[1], L[0]], {close: 1, stroke: 0, fill: it.fill, c: '#f2415a'}), ln(U), ln(M, {st: 1}), ln(L), tx(L[0][0], L[0][1] + 5, `régularité ${N(Math.abs(R) * 100, 0)}${NBSP}%`, {bl: 'top', fs: 11, nohit: 1})],
          hs: [{x: xa, y: at(0, 0), i: F1[0], c: 'ew'}, {x: xb, y: at(n - 1, 0), i: F1[1], c: 'ew'}]};
      }},
    pitch: {n: 3, name: 'Fourchette d\'Andrews', steps: ['point de départ', 'premier sommet ou creux', 'deuxième sommet ou creux'], def: {color: '#22b8cf', w: 1, st: 0, fill: 0.07, pv: 'std'}, opts: ['pv'],
      geom(q, it, D, G) {
        const [a, b, c] = q, m = mid(b, c), h = mid(a, b), o = it.pv === 'schiff' ? {x: a.x, y: h.y} : it.pv === 'msch' ? h : a, dx = m.x - o.x, dy = m.y - o.y, at = (p, k) => ({x: p.x + (k - 0) * (b.x - m.x), y: p.y + k * (b.y - m.y)});
        const go = p => ray(p, {x: p.x + dx, y: p.y + dy}, G, false, true), M = go(o), T = go(b), B = go(c), t5 = go(at(m, 0.5)), b5 = go(at(m, -0.5)), m1 = go(m);
        return {P: [ln([T[0], T[1], t5[1], t5[0]], {close: 1, stroke: 0, fill: it.fill, c: '#4386f7'}), ln([t5[0], t5[1], b5[1], b5[0]], {close: 1, stroke: 0, fill: it.fill, c: '#14b39c'}), ln([b5[0], b5[1], B[1], B[0]], {close: 1, stroke: 0, fill: it.fill, c: '#4386f7'}),
          ln([[b.x, b.y], [c.x, c.y]], {st: 1}), ...(o === a ? [] : [ln([[a.x, a.y], [b.x, b.y]], {st: 2})]), ln(M, {w: (it.w || 1) + 0.6}), ln(T), ln(B), ln(t5, {st: 1, w: 1}), ln(b5, {st: 1, w: 1})], m1};
      }},
    // ----- Fibonacci et Gann -----
    fib: {n: 2, name: 'Retracement de Fibonacci', steps: ['début du mouvement', 'fin du mouvement'], def: {color: '#94a3b8', w: 1, st: 0, fill: 0.07}, opts: ['lv', 'extR'],
      geom(q, it, D, G) { const [a, b] = q, l = Math.min(a.x, b.x), r = it.extR ? G.pw + 2 : Math.max(a.x, b.x, l + 60); return {P: [...levels(it, lvs(it), v => b.p + (a.p - b.p) * v, l, r, D, G), ln([[a.x, a.y], [b.x, b.y]], {st: 1, w: 1, c: '#94a3b8'})]}; }},
    fibx: {n: 3, name: 'Extension de Fibonacci', steps: ['début du mouvement', 'fin du mouvement', 'fin du repli'], def: {color: '#94a3b8', w: 1, st: 0, fill: 0.07}, opts: ['lv', 'extR'],
      geom(q, it, D, G) { const [a, b, c] = q, l = Math.min(b.x, c.x), r = it.extR ? G.pw + 2 : Math.max(b.x, c.x) + Math.max(90, Math.abs(b.x - a.x)); return {P: [...levels(it, lvs(it), v => c.p + (b.p - a.p) * v, l, r, D, G), ln(xy(q), {st: 1, w: 1, c: '#94a3b8'})]}; }},
    fibch: {n: 3, name: 'Canal de Fibonacci', steps: ['début de la ligne', 'fin de la ligne', 'largeur du canal'], def: {color: '#94a3b8', w: 1, st: 0, fill: 0.06}, opts: ['lv', 'extR'],
      geom(q, it, D, G) {
        const [a, b, c] = q, dy = c.y - yAt(a, b, c.x), A = ray(a, b, G, false, it.extR), L = lvs(it), at = l => A.map(([x, y]) => [x, y + dy * l]), P = [];
        if (it.fill > 0) for (let i = 1; i < L.length; i++) { const U = at(L[i - 1]), V = at(L[i]); P.push(ln([U[0], U[1], V[1], V[0]], {close: 1, stroke: 0, fill: it.fill, c: lvCol(it, L[i])})); }
        L.forEach(l => { const U = at(l); P.push(ln(U, {c: lvCol(it, l)}), tx(U[0][0] - 5, U[0][1], lvTxt(l), {al: 'right', bl: 'middle', c: lvCol(it, l), fs: 11, nohit: 1})); });
        return {P};
      }},
    fibt: {n: 2, name: 'Zones de temps de Fibonacci', steps: ['point de départ', 'première durée'], def: {color: '#4386f7', w: 1, st: 0},
      geom(q, it, D, G) { const [a, b] = q, P = [ln([[a.x, a.y], [b.x, b.y]], {st: 1, w: 1})]; [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89].forEach(k => { const x = D.tx(a.t + (b.t - a.t) * k, G); if (x == null || x < -5 || x > G.pw + 5) return; P.push(ln([[x, -2], [x, G.cb + 2]]), tx(x + 4, G.cb - 6, k, {bl: 'bottom', fs: 11, nohit: 1})); }); return {P}; }},
    fibfan: {n: 2, name: 'Éventail de Fibonacci', steps: ['point de départ', 'fin du mouvement'], def: {color: '#94a3b8', w: 1, st: 0, fill: 0.05}, opts: ['lv'],
      geom(q, it, D, G) {
        const [a, b] = q, L = lvs(it), P = [], R = L.map(l => ({l, s: ray(a, {x: b.x, y: b.y + (a.y - b.y) * l}, G, false, true)}));
        if (it.fill > 0) for (let i = 1; i < R.length; i++) P.push(ln([R[i - 1].s[0], R[i - 1].s[1], R[i].s[1]], {close: 1, stroke: 0, fill: it.fill, c: lvCol(it, R[i].l)}));
        R.forEach(o => P.push(ln(o.s, {c: lvCol(it, o.l)}), tx(b.x + 5, b.y + (a.y - b.y) * o.l, lvTxt(o.l), {bl: 'middle', c: lvCol(it, o.l), fs: 11, nohit: 1})));
        return {P};
      }},
    gannfan: {n: 2, name: 'Éventail de Gann', steps: ['point de départ', 'pente 1 pour 1'], def: {color: '#fbb315', w: 1, st: 0, fill: 0.04},
      geom(q, it, D, G) {
        const [a, b] = q, K = [[8, '8/1'], [4, '4/1'], [3, '3/1'], [2, '2/1'], [1, '1/1'], [1 / 2, '1/2'], [1 / 3, '1/3'], [1 / 4, '1/4'], [1 / 8, '1/8']], C = ['#f97316', '#f2415a', '#e24d8b', '#9887ef', '#4386f7', '#22b8cf', '#14b39c', '#0aac23', '#fbb315'], P = [], R = K.map(([k]) => ray(a, {x: b.x, y: a.y + (b.y - a.y) * k}, G, false, true));
        if (it.fill > 0) for (let i = 1; i < R.length; i++) P.push(ln([R[i - 1][0], R[i - 1][1], R[i][1]], {close: 1, stroke: 0, fill: it.fill, c: C[i]}));
        R.forEach((s, i) => { const k = K[i][0], y = a.y + (b.y - a.y) * k, inn = y > 8 && y < G.cb - 8, kx = inn ? 1 : (b.y < a.y ? a.y - 12 : G.cb - 12 - a.y) / Math.max(1, Math.abs(b.y - a.y) * k); P.push(ln(s, {c: C[i], w: k === 1 ? (it.w || 1) + 1 : it.w}), tx(a.x + (b.x - a.x) * kx + 4, a.y + (b.y - a.y) * k * kx, K[i][1], {bl: 'middle', c: C[i], fs: 11, nohit: 1})); });
        return {P};
      }},
    gannbox: {n: 2, name: 'Boîte de Gann', steps: ['premier coin', 'coin opposé'], def: {color: '#94a3b8', w: 1, st: 0, fill: 0.05}, opts: ['lv'],
      geom(q, it, D, G) {
        const [a, b] = q, L = lvs(it), P = [], X = l => a.x + (b.x - a.x) * l, Y = l => a.y + (b.y - a.y) * l;
        if (it.fill > 0) for (let i = 1; i < L.length; i++) P.push(ln([[a.x, Y(L[i - 1])], [b.x, Y(L[i - 1])], [b.x, Y(L[i])], [a.x, Y(L[i])]], {close: 1, stroke: 0, fill: it.fill, c: lvCol(it, L[i])}));
        L.forEach(l => P.push(ln([[a.x, Y(l)], [b.x, Y(l)]], {c: lvCol(it, l)}), ln([[X(l), a.y], [X(l), b.y]], {c: lvCol(it, l)}), tx(Math.min(a.x, b.x) - 5, Y(l), lvTxt(l), {al: 'right', bl: 'middle', c: lvCol(it, l), fs: 11, nohit: 1}), tx(X(l), Math.max(a.y, b.y) + 5, lvTxt(l), {al: 'center', bl: 'top', c: lvCol(it, l), fs: 11, nohit: 1})));
        P.push(ln([[a.x, a.y], [b.x, b.y]], {st: 1, w: 1}));
        return {P};
      }},
    // ----- figures et vagues -----
    xabcd: {n: 5, name: 'Figure XABCD', steps: ['X', 'A', 'B', 'C', 'D'], def: {color: '#22b8cf', w: 2, st: 0, fill: 0.14},
      geom(q, it) {
        const [x, a, b, c, d] = q, T = (m, s) => tag(m.x, m.y, s, '#2c3547');
        return {P: [ln([[x.x, x.y], [a.x, a.y], [b.x, b.y]], {close: 1, stroke: 0, fill: it.fill}), ln([[b.x, b.y], [c.x, c.y], [d.x, d.y]], {close: 1, stroke: 0, fill: it.fill}), ln(xy(q)), ln([[x.x, x.y], [b.x, b.y], [d.x, d.y]], {st: 1, w: 1}), ln([[a.x, a.y], [c.x, c.y]], {st: 1, w: 1}), ln([[x.x, x.y], [d.x, d.y]], {st: 1, w: 1}),
          T(mid(x, b), ratio(x, a, b)), T(mid(a, c), ratio(a, b, c)), T(mid(b, d), ratio(b, c, d)), T(mid(x, d), ratio(x, a, d)), ...names(q, 'XABCD', it)]};
      }},
    abcd: {n: 4, name: 'Figure ABCD', steps: ['A', 'B', 'C', 'D'], def: {color: '#22b8cf', w: 2, st: 0},
      geom(q, it) { const [a, b, c, d] = q; return {P: [ln(xy(q)), ln([[a.x, a.y], [c.x, c.y]], {st: 1, w: 1}), ln([[b.x, b.y], [d.x, d.y]], {st: 1, w: 1}), tag((a.x + c.x) / 2, (a.y + c.y) / 2, ratio(a, b, c), '#2c3547'), tag((b.x + d.x) / 2, (b.y + d.y) / 2, ratio(b, c, d), '#2c3547'), ...names(q, 'ABCD', it)]}; }},
    tripat: {n: 4, name: 'Triangle ABCD', steps: ['A', 'B', 'C', 'D'], def: {color: '#9887ef', w: 2, st: 0, fill: 0.12},
      geom(q, it, D, G) {
        const [a, b, c, d] = q, s1 = (c.y - a.y) / ((c.x - a.x) || 1e-6), s2 = (d.y - b.y) / ((d.x - b.x) || 1e-6), x = Math.abs(s1 - s2) < 1e-6 ? null : (b.y - a.y + s1 * a.x - s2 * b.x) / (s1 - s2), end = x != null && x > d.x && x < d.x + G.pw * 1.5 ? x : d.x + 60, y1 = a.y + s1 * (end - a.x), y2 = b.y + s2 * (end - b.x), l = Math.min(a.x, b.x);
        return {P: [ln([[l, a.y + s1 * (l - a.x)], [end, y1], [end, y2], [l, b.y + s2 * (l - b.x)]], {close: 1, stroke: 0, fill: it.fill}), ln([[a.x, a.y], [end, y1]]), ln([[b.x, b.y], [end, y2]]), ln(xy(q), {st: 1, w: 1}), ...names(q, 'ABCD', it)]};
      }},
    hns: {n: 7, name: 'Tête et épaules', steps: ['départ', 'épaule gauche', 'creux', 'tête', 'creux', 'épaule droite', 'arrivée'], def: {color: '#14b39c', w: 2, st: 0, fill: 0.14},
      geom(q, it, D, G) {
        const [s, ls, n1, h, n2, rs, e] = q, nk = x => yAt(n1, n2, x), A = [[s.x, nk(s.x)], [e.x, nk(e.x)]], T = (z, t) => tag(z.x, z.y + (h.y < n1.y ? -16 : 16), t, it.color);
        return {P: [...[[s, ls, n1], [n1, h, n2], [n2, rs, e]].map(z => ln(xy(z), {close: 1, stroke: 0, fill: it.fill})), ln(xy(q)), ln(A, {st: 1}), T(ls, 'Épaule'), T(h, 'Tête'), T(rs, 'Épaule'), tx(A[1][0] + 6, A[1][1], 'ligne de cou', {bl: 'middle', fs: 11, nohit: 1})]};
      }},
    ell5: Object.assign(poly(['0', '1', '2', '3', '4', '5'], {ring: 1}), {name: 'Vagues d\'Elliott 1 à 5', steps: ['0', '1', '2', '3', '4', '5'], def: {color: '#4386f7', w: 2, st: 0}}),
    ell3: Object.assign(poly(['0', 'A', 'B', 'C'], {ring: 1}), {name: 'Correction A B C', steps: ['0', 'A', 'B', 'C'], def: {color: '#f97316', w: 2, st: 0}}),
    cycl: {n: 2, name: 'Lignes de cycle', steps: ['début du cycle', 'fin du cycle'], def: {color: '#9887ef', w: 1, st: 0},
      geom(q, it, D, G) { const [a, b] = q, dt = Math.abs(b.t - a.t), t0 = Math.min(a.t, b.t), P = [ln([[a.x, a.y], [b.x, b.y]], {st: 1, w: 1})]; if (!dt) return {P}; for (let i = 0; i < 400; i++) { const x = D.tx(t0 + i * dt, G); if (x == null) break; if (x > G.pw + 2) break; if (x > -2) P.push(ln([[x, -2], [x, G.cb + 2]])); } return {P}; }},
    // ----- mesures, prévision, volume -----
    forecast: {n: 2, name: 'Prévision', steps: ['départ', 'prix et heure visés'], def: {color: '#4386f7', w: 2, st: 0},
      geom(q, it, D, G) {
        const [a, b] = q, up = b.p >= a.p, B = D.bars(a.t, b.t), hit = B.find(k => k[0] > a.t && (up ? k[2] >= b.p : k[3] <= b.p)), now = LT.serverNow ? LT.serverNow() / 1000 : Date.now() / 1000, st = hit ? 'atteint' : now > b.t ? 'raté' : '', c = hit ? '#14b39c' : st ? '#f2415a' : it.color, dx = (b.x - a.x) * 0.5;
        const C = []; for (let i = 0; i <= 24; i++) { const k = i / 24, m = 1 - k; C.push([m * m * m * a.x + 3 * m * m * k * (a.x + dx) + 3 * m * k * k * (b.x - dx) + k * k * k * b.x, m * m * m * a.y + 3 * m * m * k * a.y + 3 * m * k * k * b.y + k * k * k * b.y]); }
        return {P: [ln(C, {st: 1, ar: 'end', c}), el(a.x, a.y, 4, 4, {fill: 1, c}), tag(b.x, b.y + (up ? -26 : 26), `${F(b.p)} (${pctS((b.p / a.p - 1) * 100)})\n${dur(b.t - a.t)}${st ? ' · ' + st : ''}`, c, {fs: 12})]};
      }},
    mprice: {n: 2, name: 'Mesure du prix', steps: ['premier prix', 'deuxième prix'], def: {color: '#4386f7', w: 1, st: 0, fill: 0.14}, noline: 1, geom: (q, it, D, G) => measure(q, it, D, G, 'price')},
    mdate: {n: 2, name: 'Mesure du temps', steps: ['début', 'fin'], def: {color: '#4386f7', w: 1, st: 0, fill: 0.14}, noline: 1, geom: (q, it, D, G) => measure(q, it, D, G, 'date')},
    mboth: {n: 2, name: 'Mesure prix et temps', steps: ['premier coin', 'coin opposé'], def: {color: '#4386f7', w: 1, st: 0, fill: 0.14}, noline: 1, geom: (q, it, D, G) => measure(q, it, D, G, 'both')},
    avwap: {n: 1, name: 'VWAP ancré', steps: ['bougie de départ'], def: {color: '#fbb315', w: 2, st: 0, band: false}, opts: ['band'],
      geom(q, it, D, G) {                               // prix moyen pondéré par le volume depuis la bougie choisie
        const b = D.bars(q[0].t, Infinity); if (b.length < 1 || !b.some(k => k[5] > 0)) return null;
        let v = 0, pv = 0, p2 = 0; const L = [], U = [], W = [], step = Math.max(1, Math.floor(b.length / 1400));
        b.forEach((k, i) => { const h = (k[2] + k[3] + k[4]) / 3, w = k[5] || 0; v += w; pv += h * w; p2 += h * h * w; if (!v || (i % step && i !== b.length - 1)) return; const m = pv / v, s = Math.sqrt(Math.max(0, p2 / v - m * m)), x = D.tx(k[0], G), y = D.py(m); if (x == null || y == null) return; L.push([x, y]); if (it.band) { const a = D.py(m + s), z = D.py(m - s); if (a != null && z != null) { U.push([x, a]); W.push([x, z]); } } });
        if (!L.length) return null;
        const e = L[L.length - 1], P = [];
        if (it.band && U.length > 1) P.push(ln([...U, ...W.slice().reverse()], {close: 1, stroke: 0, fill: 0.08}), ln(U, {w: 1, st: 1}), ln(W, {w: 1, st: 1}));
        P.push(ln(L), tx(e[0] + 7, e[1], `VWAP ${F(pv / v)}`, {bl: 'middle', fs: 11, nohit: 1}));
        return {P, hs: [{x: L[0][0], y: L[0][1], i: 0, c: 'ew'}], priceNow: pv / v};
      }},
    fvp: {n: 2, name: 'Profil de volume d\'une période', steps: ['début de la période', 'fin de la période'], def: {color: '#94a3b8', w: 1, st: 0}, noline: 1,
      geom(q, it, D, G) { const t0 = Math.min(q[0].t, q[1].t), t1 = Math.max(q[0].t, q[1].t), b = D.bars(t0, t1), l = Math.min(q[0].x, q[1].x), r = Math.max(q[0].x, q[1].x), R = b.length ? profile(b, it, l, Math.max(r, l + 40), D) : null; if (!R) return null; const y0 = R.box ? R.box[1] : 0, y1 = R.box ? R.box[3] : G.cb; return {P: [ln([[l, y0], [r, y0], [r, y1], [l, y1]], {close: 1, stroke: 0, fill: 0.05, c: '#4386f7'}), ...R.P], hs: [{x: q[0].x, y: (y0 + y1) / 2, i: 0, c: 'ew'}, {x: q[1].x, y: (y0 + y1) / 2, i: 1, c: 'ew'}]}; }},
    avp: {n: 1, name: 'Profil de volume ancré', steps: ['bougie de départ'], def: {color: '#94a3b8', w: 1, st: 0}, noline: 1,
      geom(q, it, D, G) { const b = D.bars(q[0].t, Infinity), l = q[0].x, r = b.length ? D.tx(b[b.length - 1][0], G) : null, R = r != null ? profile(b, it, l, Math.max(r, l + 60), D, 0.4) : null; if (!R) return null; return {P: R.P, boxes: R.box ? [R.box] : [], hs: [{x: l, y: R.box ? (R.box[1] + R.box[3]) / 2 : G.cb / 2, i: 0, c: 'ew'}]}; }},
    // ----- pinceaux, flèches et formes -----
    brush: {n: 0, name: 'Pinceau', steps: ['glisser pour dessiner'], def: {color: '#4386f7', w: 2, st: 0, fill: 0}, geom: (q, it) => ({P: [ln(xy(q), {sm: 1, fill: it.fill, cap: 'round'})]})},
    hilite: {n: 0, name: 'Surligneur', steps: ['glisser pour surligner'], def: {color: '#fde047', w: 18, st: 0}, noline: 1, geom: (q, it) => ({P: [ln(xy(q), {sm: 1, a: 0.32, cap: 'round', w: it.w || 18})]})},
    arrow: {n: 2, name: 'Flèche', steps: ['départ', 'pointe'], def: {color: '#4386f7', w: 2, st: 0}, geom: (q) => ({P: [ln(xy(q), {ar: 'end'})], lab: {x: (q[0].x + q[1].x) / 2, y: (q[0].y + q[1].y) / 2 - 7, al: 'center', bl: 'bottom'}})},
    aup: {n: 1, name: 'Flèche vers le haut', steps: ['prix visé'], def: {color: '#14b39c'}, noline: 1, geom: q => { const {x, y} = q[0]; return {P: [ln([[x, y + 5], [x + 8, y + 15], [x + 3.2, y + 15], [x + 3.2, y + 25], [x - 3.2, y + 25], [x - 3.2, y + 15], [x - 8, y + 15]], {close: 1, stroke: 0, fill: 1})], lab: {x, y: y + 29, al: 'center', bl: 'top'}}; }},
    adn: {n: 1, name: 'Flèche vers le bas', steps: ['prix visé'], def: {color: '#f2415a'}, noline: 1, geom: q => { const {x, y} = q[0]; return {P: [ln([[x, y - 5], [x + 8, y - 15], [x + 3.2, y - 15], [x + 3.2, y - 25], [x - 3.2, y - 25], [x - 3.2, y - 15], [x - 8, y - 15]], {close: 1, stroke: 0, fill: 1})], lab: {x, y: y - 29, al: 'center', bl: 'bottom'}}; }},
    rrect: {n: 3, name: 'Rectangle incliné', steps: ['début', 'fin', 'épaisseur'], def: {color: '#14b39c', w: 1, st: 0, fill: 0.15},
      geom(q, it) { const [a, b, c] = q, dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len, d = Math.abs((c.x - a.x) * nx + (c.y - a.y) * ny); return {P: [ln([[a.x + nx * d, a.y + ny * d], [b.x + nx * d, b.y + ny * d], [b.x - nx * d, b.y - ny * d], [a.x - nx * d, a.y - ny * d]], {close: 1, fill: it.fill})], lab: {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 + 6, al: 'center', bl: 'bottom'}}; }},
    ellipse: {n: 2, name: 'Ellipse', steps: ['premier coin', 'coin opposé'], def: {color: '#9887ef', w: 2, st: 0, fill: 0.14}, geom: (q, it) => { const m = mid(q[0], q[1]); return {P: [el(m.x, m.y, Math.abs(q[1].x - q[0].x) / 2, Math.abs(q[1].y - q[0].y) / 2, {fill: it.fill, stroke: 1})], lab: {x: m.x, y: m.y + 6, al: 'center', bl: 'bottom'}}; }},
    circle: {n: 2, name: 'Cercle', steps: ['centre', 'bord'], def: {color: '#9887ef', w: 2, st: 0, fill: 0.14}, geom: (q, it) => { const r = Math.hypot(q[1].x - q[0].x, q[1].y - q[0].y); return {P: [el(q[0].x, q[0].y, r, r, {fill: it.fill, stroke: 1})], lab: {x: q[0].x, y: q[0].y + 6, al: 'center', bl: 'bottom'}}; }},
    tri: {n: 3, name: 'Triangle', steps: ['premier coin', 'deuxième coin', 'troisième coin'], def: {color: '#f97316', w: 2, st: 0, fill: 0.14}, geom: (q, it) => ({P: [ln(xy(q), {close: 1, fill: it.fill})], lab: {x: (q[0].x + q[1].x + q[2].x) / 3, y: (q[0].y + q[1].y + q[2].y) / 3 + 6, al: 'center', bl: 'bottom'}})},
    path: {n: -1, name: 'Chemin fléché', steps: ['point suivant · double-clic pour finir'], def: {color: '#4386f7', w: 2, st: 0}, geom: q => ({P: [ln(xy(q), {ar: 'end'})]})},
    poly: {n: -1, name: 'Polygone', steps: ['point suivant · double-clic pour finir'], def: {color: '#22b8cf', w: 2, st: 0, fill: 0.14}, geom: (q, it) => ({P: [ln(xy(q), {close: q.length > 2, fill: it.fill})]})},
    curve: {n: 3, name: 'Courbe', steps: ['départ', 'arrivée', 'creux de la courbe'], def: {color: '#4386f7', w: 2, st: 0, fill: 0},
      geom(q, it) { const [a, b, c] = q, k = {x: 2 * c.x - (a.x + b.x) / 2, y: 2 * c.y - (a.y + b.y) / 2}, C = []; for (let i = 0; i <= 28; i++) { const u = i / 28, m = 1 - u; C.push([m * m * a.x + 2 * m * u * k.x + u * u * b.x, m * m * a.y + 2 * m * u * k.y + u * u * b.y]); } return {P: [ln(C, {fill: it.fill})]}; }},
    // ----- notes et repères -----
    note: {n: 1, name: 'Note', text: 1, steps: ['prix à commenter'], def: {color: '#4386f7', fs: 13}, noline: 1, geom: (q, it, D) => { const fs = it.fs || 13, n = String(it.text || '').split('\n').length, h = n * fs * 1.35 + 12; return bubble(it, D, q[0], q[0].x + 4, q[0].y - 16 - h / 2); }},
    callout: {n: 2, name: 'Bulle', text: 1, steps: ['point visé', 'place du texte'], def: {color: '#9887ef', fs: 13}, noline: 1, geom: (q, it, D) => bubble(it, D, q[0], q[1].x, q[1].y)},
    plabel: {n: 1, name: 'Étiquette de prix', steps: ['prix à marquer'], def: {color: '#4386f7', fs: 12}, noline: 1, geom: (q, it, D) => bubble(Object.assign({}, it, {text: F(q[0].p) + (it.label ? '\n' + it.label : '')}), D, q[0], q[0].x + 46, q[0].y - 24)},
    flag: {n: 1, name: 'Drapeau', steps: ['endroit à marquer'], def: {color: '#f2415a'}, noline: 1, geom: q => { const {x, y} = q[0]; return {P: [ln([[x, y], [x, y - 26]], {w: 2}), ln([[x + 1, y - 26], [x + 17, y - 21], [x + 1, y - 15]], {close: 1, fill: 1, stroke: 0})], lab: {x: x + 20, y: y - 14, al: 'left', bl: 'bottom'}}; }},
    emoji: {n: 1, name: 'Symbole', steps: ['endroit à marquer'], def: {color: '#ffffff', fs: 28, em: '🎯'}, opts: ['em'], noline: 1, geom: (q, it) => ({P: [tx(q[0].x, q[0].y, it.em || '🎯', {al: 'center', bl: 'middle', fs: it.fs || 28, plain: 1})]})},
  };
  const EMOJI = ['🎯', '🚀', '🔥', '⚠️', '✅', '❌', '⭐', '💰', '📈', '📉', '🛑', '⏳', '👀', '💡', '🐂', '🐻', '🧲', '🏁'];

  // ---------- icônes (28 × 28) ----------
  const d = (x, y) => `<circle cx="${x}" cy="${y}" r="2" fill="currentColor" stroke="none"/>`, p = (s, o = '') => `<path d="${s}"${o ? ' ' + o : ''}/>`, da = 'stroke-dasharray="2.2 2.4"', so = 'fill="currentColor" stroke="none"', t = (x, y, s, z = 8) => `<text x="${x}" y="${y}" font-size="${z}" font-weight="700" fill="currentColor" stroke="none" text-anchor="middle" font-family="Inter,sans-serif">${s}</text>`;
  const ICON = {
    ext: p('M3 25L25 3') + d(10, 18) + d(18, 10), info: p('M5 22L17 9') + d(5, 22) + d(17, 9) + p('M16 15h9v8h-9z') + p('M18.5 18h4M18.5 20.5h2.5'), angle: p('M5 22h18M5 22L19 7') + p('M15 22a10 10 0 0 0-3.3-7.2') + d(5, 22),
    cross: p('M14 4v20M4 14h20') + d(14, 14), channel: p('M4 17L20 5M8 23L24 11') + p('M6 20L22 8', da) + d(4, 17) + d(20, 5) + d(24, 11), flat: p('M4 8h20M4 22L24 14') + d(4, 22) + d(24, 14) + d(24, 8), regr: p('M4 20L24 8') + p('M4 15L24 3M4 25L24 13', da) + d(4, 20) + d(24, 8),
    pitch: p('M4 14h20M10 7h14M10 21h14M10 7v14') + d(4, 14) + d(10, 7) + d(10, 21), schiff: p('M7 14h17M12 7h12M12 21h12M12 7v14') + p('M4 19L12 7', da) + d(4, 19) + d(12, 7) + d(12, 21),
    fib: p('M5 5h18M5 11h18M5 15.5h18M5 23h18') + p('M7 23L21 5', da), fibx: p('M4 22L10 12l4 6') + p('M14 18h10M14 11.5h10M14 5h10') + d(4, 22) + d(10, 12) + d(14, 18), fibch: p('M4 16L19 5M6 20L21 9M9 25L24 14') + d(4, 16) + d(19, 5), fibt: p('M5 4v20M8.5 4v20M13.5 4v20M22 4v20') + d(5, 14) + d(8.5, 14), fibfan: p('M5 23L24 5M5 23L24 12M5 23L24 18M5 23h19') + d(5, 23),
    gannfan: p('M5 23L12 4M5 23L23 5M5 23L24 16M5 23h19') + d(5, 23), gannbox: p('M5 5h18v18H5zM5 14h18M14 5v18') + p('M5 23L23 5', da),
    xabcd: p('M4 21L9 7l5 9 5-7 5 14') + d(4, 21) + d(9, 7) + d(14, 16) + d(19, 9) + d(24, 23), abcd: p('M5 21L11 8l6 9L23 5') + d(5, 21) + d(11, 8) + d(17, 17) + d(23, 5), tripat: p('M4 5L25 14L4 23') + p('M5 6l3 15 5-11 3 8', da), hns: p('M3 22l4-8 3.5 5L14 5l3.5 14 3.5-5 4 8') + p('M3 20h22', da),
    ell5: p('M3 23l5-9 3 5 6-13 3 6 5-9') + t(9, 10, '1') + t(23, 21, '5'), ell3: p('M4 8l7 12 5-8 8 12') + t(7, 23, 'A') + t(18, 9, 'B'), cycl: p('M5 5v18M11 5v18M17 5v18M23 5v18'),
    forecast: p('M5 21C12 21 14 8 22 8', da) + p('M18.5 5l4 3-4 3') + d(5, 21), mprice: p('M6 5h16M6 23h16M14 7v14') + p('M11.5 9.5L14 7l2.5 2.5M11.5 18.5L14 21l2.5-2.5'), mdate: p('M5 6v16M23 6v16M7 14h14') + p('M9.5 11.5L7 14l2.5 2.5M18.5 11.5L21 14l-2.5 2.5'), mboth: p('M5 5h18v18H5z') + p('M8 14h12M14 8v12') + p('M12 10l2-2 2 2M18 12l2 2-2 2'),
    avwap: p('M5 22c4-1 5-9 9-9s6-4 10-7') + p('M5 5v18', da) + d(5, 22), fvp: p('M5 4v20M23 4v20', da) + p('M6 7h6v3H6zM6 11h13v3H6zM6 15h9v3H6zM6 19h5v3H6z', so), avp: p('M5 4v20', da) + p('M6 7h7v3H6zM6 11h17v3H6zM6 15h11v3H6zM6 19h6v3H6z', so) + d(5, 24),
    brush: p('M22.5 5.5c-6 3-10 7.5-11.5 11l2.5 2.5c3.5-1.5 7.5-5.5 9-13.5z') + p('M10 17.5c-2.5 0-3 2-3.2 3.5-.2 1.5-1.3 2-2.3 2 1.5 1 6.5 1 7.5-2.5'), hilite: p('M8 17l9-11 5 4-9 11-4.5.5z') + p('M5 24h18', 'stroke-width="3" opacity=".55"'), arrow: p('M6 22L21 7') + p('M13.5 6.5H21.5V14.5'),
    aup: p('M14 5l7 8h-4v10h-6V13H7z', so), adn: p('M14 23l7-8h-4V5h-6v10H7z', so), rrect: p('M4 17L17 4l7 7L11 24z') + d(4, 17) + d(24, 11), ellipse: `<ellipse cx="14" cy="14" rx="10.5" ry="7"/>`, circle: `<circle cx="14" cy="14" r="9"/>` + d(14, 14), tri: p('M14 5L24 22H4z') + d(14, 5), path: p('M4 21l6-11 6 7 7-11') + p('M17.5 5.5h6v6') + d(4, 21) + d(10, 10) + d(16, 17), poly: p('M6 10l9-5 9 7-4 11H8z') + d(6, 10) + d(15, 5) + d(24, 12), curve: p('M5 21C8 4 20 4 23 21') + d(5, 21) + d(23, 21),
    note: p('M5 5h18v13h-8l-4 5v-5H5z') + p('M9 9.5h10M9 13.5h6'), callout: p('M10 5h14v11H15l-9 7 4-9z') + d(6, 23), plabel: p('M11 6h13v10H15l-8 6 4-9z') + t(18, 13.5, '$', 8), flag: p('M8 24V5') + p('M8 5.5l13 4.5-13 5z', so), emoji: `<circle cx="14" cy="14" r="9.5"/>` + d(10.5, 12) + d(17.5, 12) + p('M9.5 17c2.5 3.5 6.5 3.5 9 0'),
    ruler: p('M4 18L18 4l6 6L10 24z') + p('M8 14l3 3M11.5 10.5l2 2M15 7l3 3'), zoom: `<circle cx="12.5" cy="12.5" r="7.5"/>` + p('M18 18l6 6M12.5 9v7M9 12.5h7'), keep: p('M6 22l1.2-4.8L17 7.4l3.6 3.6L10.8 20.8z') + p('M19 19v-2a2.5 2.5 0 0 1 5 0v2M18 19h7v5h-7z'), star: p('M14 4.5l3 6.2 6.700.9-4.900 4.700 1.2 6.700-6-3.2-6 3.2 1.2-6.700L4.3 11.6l6.700-.9z'), starOn: p('M14 4.5l3 6.2 6.700.9-4.900 4.700 1.2 6.700-6-3.2-6 3.2 1.2-6.700L4.3 11.6l6.700-.9z', so), clock: `<circle cx="14" cy="14" r="9"/>` + p('M14 9v5l3.5 2.5'),
  };

  // ---------- tracé et clic, communs à toutes les formes ----------
  function textBox(o, D) {
    const fs = o.fs || 12, lh = Math.round(fs * 1.25), L = o.s.split('\n'), pad = o.bg ? (o.ring ? 0 : o.pd || 7) : 0, ctx = D.ctx;
    ctx.font = D.font(fs, o.b);
    let w = Math.max(...L.map(s => ctx.measureText(s).width)) + pad * 2, h = L.length * lh + (o.bg ? o.pd ? 2 : 6 : 0);
    if (o.ring) w = h = Math.max(w + 6, h, 20);
    const x0 = o.al === 'center' ? o.x - w / 2 : o.al === 'right' ? o.x - w : o.x, y0 = o.bl === 'middle' ? o.y - h / 2 : o.bl === 'top' ? o.y : o.y - h;
    return {x0, y0, w, h, L, lh, fs, pad};
  }
  function head(ctx, a, b, w, c) {                    // pointe de flèche en b
    const an = Math.atan2(b[1] - a[1], b[0] - a[0]), s = 7 + w * 2.2;
    ctx.beginPath(); ctx.moveTo(b[0], b[1]); ctx.lineTo(b[0] - s * Math.cos(an - 0.42), b[1] - s * Math.sin(an - 0.42)); ctx.lineTo(b[0] - s * Math.cos(an + 0.42), b[1] - s * Math.sin(an + 0.42)); ctx.closePath(); ctx.fillStyle = c; ctx.fill();
  }
  function trace(ctx, p, o) {
    ctx.beginPath();
    if (o.round && ctx.roundRect) { const [a, , b] = p; ctx.roundRect(a[0], a[1], b[0] - a[0], b[1] - a[1], o.round); return; }
    ctx.moveTo(p[0][0], p[0][1]);
    if (o.sm && p.length > 2) { for (let i = 1; i < p.length - 1; i++) ctx.quadraticCurveTo(p[i][0], p[i][1], (p[i][0] + p[i + 1][0]) / 2, (p[i][1] + p[i + 1][1]) / 2); ctx.lineTo(p[p.length - 1][0], p[p.length - 1][1]); }
    else for (let i = 1; i < p.length; i++) ctx.lineTo(p[i][0], p[i][1]);
    if (o.close) ctx.closePath();
  }
  function paint(D, P, it, strong) {
    const ctx = D.ctx, base = it.w || 1;
    P.forEach(o => {
      const c = o.c || it.color || '#4386f7';
      if (o.k === 't') {
        const B = textBox(o, D), x = o.al === 'center' ? B.x0 + B.w / 2 : o.al === 'right' ? B.x0 + B.w - B.pad : B.x0 + B.pad;
        if (o.bg) { ctx.fillStyle = o.bg; ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(B.x0, B.y0, B.w, B.h, o.ring ? B.h / 2 : 5); else ctx.rect(B.x0, B.y0, B.w, B.h); ctx.fill(); }
        ctx.font = D.font(B.fs, o.b); ctx.textAlign = o.al || 'left'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
        B.L.forEach((s, i) => { const y = B.y0 + (o.bg ? (B.h - B.L.length * B.lh) / 2 : 0) + B.lh * (i + 0.5) + 0.5; if (!o.bg && !o.plain) { ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(8,10,14,.8)'; ctx.strokeText(s, x, y); } ctx.fillStyle = c; ctx.fillText(s, x, y); });
        return;
      }
      ctx.save();
      if (o.a != null) ctx.globalAlpha = o.a;
      const w = (o.w || base) + (strong && !o.w ? 0.6 : 0), st = o.st != null ? o.st : it.st || 0;
      if (o.k === 'e') { ctx.beginPath(); ctx.ellipse(o.x, o.y, Math.max(0.5, o.rx), Math.max(0.5, o.ry), 0, 0, Math.PI * 2); } else trace(ctx, o.p, o);
      if (o.fill > 0) { ctx.fillStyle = o.fill >= 1 ? c : Dessins.rgba(c, o.fill); ctx.fill(); }
      if (o.stroke !== 0 && !(o.k === 'e' && !o.stroke)) { ctx.lineWidth = w; ctx.strokeStyle = c; ctx.lineJoin = 'round'; ctx.lineCap = o.cap || (st === 2 ? 'round' : 'butt'); ctx.setLineDash(Dessins.dash(st, w)); ctx.stroke(); ctx.setLineDash([]); }
      if (o.ar === 'end' && o.p.length > 1) { const n = o.p.length; let j = n - 2; while (j > 0 && Math.hypot(o.p[n - 1][0] - o.p[j][0], o.p[n - 1][1] - o.p[j][1]) < 6) j--; head(ctx, o.p[j], o.p[n - 1], w, c); }
      ctx.restore();
    });
  }
  function inside(p, x, y) { let r = false; for (let i = 0, j = p.length - 1; i < p.length; j = i++) { const [xi, yi] = p[i], [xj, yj] = p[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) r = !r; } return r; }
  function hit(D, P, pt, tol) {
    return P.some(o => {
      if (o.k === 't') { if (o.nohit) return false; const B = textBox(o, D); return pt.x >= B.x0 - 2 && pt.x <= B.x0 + B.w + 2 && pt.y >= B.y0 - 2 && pt.y <= B.y0 + B.h + 2; }
      if (o.k === 'e') { const u = Math.hypot((pt.x - o.x) / Math.max(1, o.rx), (pt.y - o.y) / Math.max(1, o.ry)), r = Math.min(o.rx, o.ry); return o.fill > 0 ? u <= 1 + tol / Math.max(1, r) : Math.abs(u - 1) * r <= tol; }
      if (o.hit === 0) return false;
      if (o.close && o.fill > 0 && inside(o.p, pt.x, pt.y)) return true;
      if (o.stroke === 0) return false;
      const t2 = Math.max(tol, (o.w || 0) / 2 + 2), n = o.p.length;
      for (let i = 1; i < n + (o.close ? 1 : 0); i++) { const a = o.p[i - 1], b = o.p[i % n]; if (Dessins.dseg(pt.x, pt.y, a[0], a[1], b[0], b[1]) <= t2) return true; }
      return false;
    });
  }
  return {DEFS, ICON, EMOJI, LV, LVALL, LVC, lvTxt, paint, hit, textBox, dur, pctS, sg, F, N, ln, tx, tag};
})();
