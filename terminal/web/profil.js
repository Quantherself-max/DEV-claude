// V72 : profils de volume calculés dans la page (partie visible du graphique, outils de dessin), avec les mêmes règles que le moteur
// (engine/sessionvp.py ; tests/test_v72_profil.py compare les deux au chiffre près) :
//  - volume de chaque bougie réparti le long de son trajet probable, sur des lignes rondes et fines ;
//  - POC : milieu de la zone la plus échangée, haute de 4 % du profil, et non la ligne la plus longue (deux lignes à égalité le faisaient sauter) ;
//  - zone de valeur : part de cette zone, s'étend du côté où il s'est échangé le plus, contient 70 % du volume exactement.
// Profil.exact(t0, t1) demande au terminal le profil de la même période fait avec les transactions ou des bougies bien plus fines que celles
// affichées ; en attendant sa réponse, la page montre son estimation.
var Profil = (() => {
  'use strict';
  const ZONE = 0.04, VA = 0.7, FINE = 400, E = 1e-9;
  const sums = v => { const c = [0]; for (let i = 0; i < v.length; i++) c.push(c[i] + v[i]); return c; };
  // [a, b[ : tranche de lignes, haute de ZONE fois le profil, où il s'est échangé le plus
  function zone(vol) {
    const n = vol.length, m = Math.max(1, Math.min(n, Math.floor(ZONE * n + 0.5))), c = sums(vol), w = j => c[j + m] - c[j];
    let top = -1, a = 0; for (let j = 0; j + m <= n; j++) top = Math.max(top, w(j));
    top -= E * c[n];
    while (w(a) < top) a++;
    let z = a; while (z + 1 + m <= n && w(z + 1) >= top) z++;                 // plusieurs tranches voisines à égalité : celle du milieu
    a = (a + z) >> 1; return [a, a + m];
  }
  // [bas, haut] de la zone de valeur, en lignes, avec des décimales
  function limits(vol, a, b) {
    const n = vol.length, m = b - a, c = sums(vol), need = c[n] * VA; let acc = c[b] - c[a], lo = a, hi = b;
    while (acc < need && (hi < n || lo > 0)) {
      const gap = hi < n && lo > 0 ? (c[Math.min(n, hi + m)] - c[hi]) - (c[lo] - c[Math.max(0, lo - m)]) : 0;
      const up = hi >= n ? false : lo <= 0 ? true : Math.abs(gap) > E * c[n] ? gap > 0 : hi - b <= a - lo;          // à égalité : du côté le moins étendu
      const x = up ? vol[hi] : vol[lo - 1], part = acc + x < need || x <= 0 ? 1 : (need - acc) / x;
      if (up) hi += part; else lo -= part;
      acc += x;
    }
    return [lo, hi];
  }
  function points(vol, k0, step) {
    const [a, b] = zone(vol), [lo, hi] = limits(vol, a, b), r = x => +((k0 + x) * step).toPrecision(12);
    return {poc: r((a + b) / 2), vah: r(hi), val: r(lo), pocZone: [r(a), r(b)]};
  }
  // hauteur des lignes : ronde, et un nombre entier de pas de cotation (unit)
  function rowStep(height, rows, unit) {
    const raw = Math.max(height, 1e-12) / rows, k = unit > 0 ? raw / unit : 0;
    if (unit > 0 && k <= 1 + E) return unit;
    const x = unit > 0 ? k : raw, e = Math.pow(10, Math.floor(Math.log10(x) + 1e-12));
    const m = [1, 2, 2.5, 5, 10].find(q => q * e >= x * (1 - E) && (!(unit > 0) || Number.isInteger(+(q * e).toPrecision(9)))) || 10;
    return +(m * e * (unit > 0 ? unit : 1)).toPrecision(12);
  }
  const decimals = x => { const s = String(x), i = s.indexOf('.'); return s.includes('e-') ? +s.split('e-')[1] + Math.max(0, s.indexOf('e') - 2) : i < 0 ? 0 : s.length - i - 1; };
  // bars : [heure, ouverture, haut, bas, clôture, volume] ; rend un profil au format du moteur ; 3e valeur d'une ligne : volume des bougies haussières
  function build(bars) {
    let lo = Infinity, hi = -Infinity, tot = 0, dec = 0;
    bars.forEach(b => { if (b[5] > 0) { lo = Math.min(lo, b[3]); hi = Math.max(hi, b[2]); tot += b[5]; dec = Math.max(dec, decimals(b[4])); } });
    if (!(hi > lo) || !(tot > 0)) return null;
    const step = rowStep(hi - lo, FINE, bars.length >= 20 ? Math.pow(10, -dec) : 0), at = x => Math.floor(x / step + E), k0 = at(lo), n = at(hi) - k0 + 1;
    const V = new Float64Array(n), U = new Float64Array(n);
    bars.forEach(([, o, h, l, c, v]) => {
      if (!(v > 0)) return;
      const up = c >= o, P = up ? [o, l, h, c] : [o, h, l, c], add = (j, q) => { const i = Math.max(0, Math.min(n - 1, j)); V[i] += q; if (up) U[i] += q; };
      let len = 0; for (let i = 1; i < 4; i++) len += Math.abs(P[i] - P[i - 1]);
      if (!(len > 0)) { add(at(c) - k0, v); return; }
      for (let i = 1; i < 4; i++) {
        const a = Math.min(P[i], P[i - 1]), b = Math.max(P[i], P[i - 1]), j0 = at(a) - k0, j1 = at(b) - k0;
        if (a === b) continue;
        if (j0 === j1) { add(j0, v * (b - a) / len); continue; }
        for (let j = Math.max(0, j0); j <= Math.min(n - 1, j1); j++) add(j, v * Math.max(0, Math.min(b, (k0 + j + 1) * step) - Math.max(a, (k0 + j) * step)) / len);
      }
    });
    return {step, rows: Array.from(V, (v, j) => [+((k0 + j) * step).toPrecision(12), v, U[j]]), volume: tot, high: hi, low: lo, ...points(V, k0, step)};
  }
  // Lignes trop fines pour l'écran (px : leur hauteur en pixels) réunies par k ; les prix de séparation restent ronds. s.ratio : lignes égales en %
  const LIN = [1, 2, 4, 5, 10, 20, 40, 50, 100, 200, 400], LOG = [1, 2, 3, 4, 5, 6, 8, 10, 14, 20, 30, 50, 100];
  const factor = (px, log, min = 2.8) => (log ? LOG : LIN).find(q => q * px >= min) || (log ? 100 : 400);
  function pack(s, k) {
    if (k === 1) return s;
    if (s.thick && s.thick.k === k) return s.thick;
    const rows = [];
    let g0 = null, known = 0;
    s.rows.forEach(([lo, v, b], j) => {
      const g = Math.floor((s.ratio ? j : Math.round(lo / s.step)) / k);
      if (g !== g0) { g0 = g; known = 0; rows.push([s.ratio ? lo : g * k * s.step, 0, null]); }
      const q = rows[rows.length - 1];
      q[1] += v; if (b != null) { q[2] = (q[2] || 0) + b; known += v; q[3] = known; }
    });
    rows.forEach(q => { if (q[2] != null) q[2] = q[3] > 0.25 * q[1] ? q[2] / q[3] * q[1] : null; q.length = 3; });
    return s.thick = {...s, k, rows, step: s.step ? s.step * k : s.step, ratio: s.ratio ? Math.pow(s.ratio, k) : s.ratio, thick: null};
  }
  // ---------- profil exact d'une période (secondes, bougies entières), demandé au terminal ----------
  // slot : ce qui le demande (« vis » : partie visible ; sinon le dessin). Une question à la fois par demandeur, une fois que la période ne bouge
  // plus : pendant qu'on fait glisser le graphique ou qu'on trace, rien n'est demandé.
  const kept = new Map(), slots = new Map(), KEEP = 40, STILL = 350, FRESH = 60000;
  function exact(slot, t0, t1, done) {
    const sym = LT.st.symbol, key = [sym, t0, t1].join(), k = kept.get(key), q = slots.get(slot);
    if (k && ((k.p && !k.part) || Date.now() - k.at < FRESH)) return k.p;       // lu une fois la période finie : gardé ; lu avant sa fin, ou sans réponse : redemandé après une minute
    if (!q || q.key !== key) {
      if (q) clearTimeout(q.timer);
      slots.set(slot, {key, timer: setTimeout(async () => {
        const live = t1 * 1000 > LT.serverNow(); let p = null;
        try { const r = await LT.api(`/api/vprange?symbol=${sym}&from=${t0}&to=${t1}`); p = r.profile || null; } catch (e) { /* pas de réponse : le dernier profil exact reste, ou l'estimation de la page */ }
        if ((slots.get(slot) || {}).key === key) slots.delete(slot);
        kept.delete(key); kept.set(key, {p: p || (k ? k.p : null), at: Date.now(), part: live || !p});
        while (kept.size > KEEP) kept.delete(kept.keys().next().value);
        if (p && done && LT.st.symbol === sym) done();
      }, k ? 0 : STILL)});
    }
    return k ? k.p : null;
  }
  // le profil des bougies affichées `bars` : exact s'il est arrivé, sinon estimé (refait seulement quand les bougies changent)
  const made = new Map();
  function of(slot, bars, done) {
    const n = bars.length; if (!n) return null;
    const z = bars[n - 1], p = exact(slot, bars[0][0], LT.barEnd(z[0], LT.st.tf), done); if (p) return p;
    const key = [LT.st.symbol, LT.st.tf, n, bars[0][0], z[0], z[4], z[5]].join(), m = made.get(slot);
    if (m && m.key === key) return m.p;
    if (made.size > KEEP) made.clear();
    made.set(slot, {key, p: build(bars)}); return made.get(slot).p;
  }
  return {zone, limits, points, rowStep, build, factor, pack, exact, of, FINE};
})();
