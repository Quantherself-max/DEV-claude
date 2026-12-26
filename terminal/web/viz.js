// V69 : bibliothèque de graphiques des pages du terminal (Quant, Macro, Idées, Backtest, panneaux du graphique).
// Tout est dessiné en SVG à la vraie largeur de la carte (le texte n'est jamais étiré), se redessine quand la fenêtre change de taille,
// et répond au survol (croix + bulle, partagées entre les graphiques d'un même groupe). Une seule échelle par graphique, traits de 2 px,
// barres arrondies côté valeur, légende dès deux séries, valeurs lisibles sans survol au bout des courbes.
const VIZ = (() => {
  'use strict';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  // ---------- couleurs (vérifiées sur le fond des cartes, y compris pour les daltoniens) ----------
  const C = {panel: '#10141d', up: '#14b39c', dn: '#f2415a', upT: '#35d0b4', dnT: '#ff7a8a', acc: '#4386f7', spot: '#d28e05', perp: '#9887ef', line: '#c3c9d6', mut: '#7c879d',
    grid: '#1c2433', axis: '#2c3547', bg: '#10141d', warn: '#fbb315', cyan: '#22b8cf',
    cat: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b']};

  // ---------- nombres et dates en français ----------
  const ok = v => v != null && isFinite(v);
  const NF = {}, nf = d => NF[d] || (NF[d] = new Intl.NumberFormat('fr-FR', {minimumFractionDigits: d, maximumFractionDigits: d}));         // V71 : gardé, en refaire un à chaque nombre prenait 35 fois plus de temps
  // V72 : l'arrondi se décide sur la valeur sans signe (Math.round(-0,5) vaut 0 : « −0,5 » devenait « 1 », sans son signe)
  const nil = (v, d) => Math.round(Math.abs(v) * 10 ** d) === 0;
  const num = (v, d = 0) => ok(v) ? nf(d).format(nil(v, d) ? 0 : v).replace('-', '−') : '–';
  const sgn = (v, d = 0) => !ok(v) ? '–' : (nil(v, d) ? '' : v > 0 ? '+' : '−') + num(Math.abs(v), d);
  const pct = (v, d = 1) => ok(v) ? sgn(v, d) + '\u00a0%' : '–';               // V71 : espace insécable, le signe ne passe jamais seul à la ligne
  const pc = (v, d = 0) => ok(v) ? num(v, d) + '\u00a0%' : '–';
  function usd(v, sign) {
    if (!ok(v)) return '–';
    const a = Math.abs(v), t = a >= 1e9 ? num(a / 1e9, a >= 1e11 ? 0 : a >= 1e10 ? 1 : 2) + ' Md$' : a >= 1e6 ? num(a / 1e6, a >= 1e8 ? 0 : 1) + ' M$' : a >= 1e3 ? num(a / 1e3, 0) + ' k$' : num(a, 0) + ' $';
    return (v < 0 ? '−' : sign && v > 0 ? '+' : '') + t;
  }
  const TZ = 'Europe/Paris';
  const DF = {
    hm: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, hour: '2-digit', minute: '2-digit'}),
    dm: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, day: 'numeric', month: 'short'}),
    dmy: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, day: 'numeric', month: 'short', year: 'numeric'}),
    wdm: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short'}),
    full: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}),
    my: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, month: 'short', year: '2-digit'}),
    m: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, month: 'short'}),
    y: new Intl.DateTimeFormat('fr-FR', {timeZone: TZ, year: 'numeric'}),
  };
  const day = (ms, k = 'dm') => ok(ms) ? DF[k].format(new Date(ms)) : '–';
  const ago = ms => { const m = Math.max(0, (Date.now() - ms) / 6e4); return m < 1 ? 'à l\'instant' : m < 60 ? `il y a ${Math.round(m)} min` : m < 2880 ? `il y a ${Math.round(m / 60)} h` : `il y a ${Math.round(m / 1440)} j`; };
  // valeurs du calendrier (« 0.3% ») écrites à la française (« 0,3 % »)
  const val = s => s == null ? '' : String(s).trim().replace(/(\d+(?:\.\d+)?)K\b/g, (m, v) => num(parseFloat(v) * 1000, 0)).replace(/(\d)([MBT])\b/g, (m, a, u) => `${a}\u00a0${{M: 'millions', B: 'milliards', T: 'billions'}[u]}`)
    .replace(/(\d)\.(\d)/g, '$1,$2').replace(/(\d)\s*%/g, '$1\u00a0%').replace(/(^|\s|\()-(?=\d)/g, '$1−');
  // nom court d'une annonce du calendrier : quelle banque centrale, quelle enquête
  const BANKS = {USD: 'Fed', EUR: 'BCE (zone euro)', GBP: 'Banque d\'Angleterre', JPY: 'Banque du Japon', CHF: 'Banque nationale suisse', CAD: 'Banque du Canada', AUD: 'Banque d\'Australie', NZD: 'Banque de Nouvelle-Zélande', CNY: 'Banque de Chine'};
  const evName = e => (e.key === 'CB_OTHER' ? BANKS[e.country] || 'Banque centrale' : String(e.label || e.title || '').replace(' (inflation préférée de la Fed)', '').replace(/^PCE core/, 'Inflation PCE sous-jacente'));
  // le même, en deux ou trois mots, pour la barre du haut
  const BRIEF = {FOMC: 'Fed : taux', FOMC_PC: 'Fed : conférence', MINUTES: 'Fed : compte rendu', FED_SPEECH: 'Fed : discours', CORE_CPI: 'Inflation US', CPI: 'Inflation US', CORE_PCE: 'Inflation PCE', PCE: 'Inflation PCE', CORE_PPI: 'Prix producteurs', PPI: 'Prix producteurs', AHE: 'Salaires US', NFP: 'Emploi US', UNRATE: 'Chômage US', CLAIMS: 'Chômage US', ADP: 'Emploi US', JOLTS: 'Emploi US', RETAIL: 'Ventes au détail', GDP: 'PIB US', PMI: 'Activité US', SENTIMENT: 'Confiance US', AUCTION: 'Dette US'};
  const evBrief = e => (!e.country || e.country === 'USD' ? BRIEF[e.key] : null) || evName(e);
  function until(ms) {
    const m = Math.round((ms - Date.now()) / 6e4);
    if (m < 0) return 'passé';
    return m < 60 ? `dans ${m} min` : m < 1440 ? `dans ${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}` : `dans ${Math.round(m / 1440)} j`;
  }

  // ---------- icônes (trait de 1,6 px, couleur du texte) ----------
  const I = {
    chart: '<path d="M4 19V9M4 6V4M9 20v-5M9 12V5M14 17v-6M14 8V4M19 20v-8M19 9V5"/><path d="M2.6 9h2.8v7H2.6zM7.6 12h2.8v5H7.6zM12.6 8h2.8v6h-2.8zM17.6 9h2.8v5h-2.8z" fill="currentColor" stroke="none" opacity=".9"/>',
    quant: '<path d="M3 20h18"/><path d="M5 16l4-5 4 3 6-8"/><circle cx="19" cy="6" r="1.8" fill="currentColor" stroke="none"/>',
    macro: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.6 2.4 3.8 5.2 3.8 8.5s-1.2 6.1-3.8 8.5c-2.6-2.4-3.8-5.2-3.8-8.5S9.4 5.9 12 3.5z"/>',
    options: '<path d="M3 20h18" opacity=".55"/><path d="M3 15.5h7.5L20 5"/><circle cx="10.5" cy="15.5" r="1.7" fill="currentColor" stroke="none"/>',
    ideas: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.6"/><circle cx="12" cy="12" r="1.2" fill="currentColor" stroke="none"/>',
    trades: '<rect x="3" y="6" width="18" height="13.5" rx="2.6"/><path d="M3.4 8.2C4 5.8 5 5 7 4.6l8.6-1.4c1.4-.2 2.4.6 2.4 2V6"/><path d="M21 10.6h-4.2a2.2 2.2 0 000 4.4H21"/>',
    test: '<path d="M4 4v16h16"/><path d="M7 14.5l3-3.4 3 2.2 5-6.3"/><path d="M14.6 7H18v3.4"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.6M12 18.6v2.6M2.8 12h2.6M18.6 12h2.6M5.5 5.5l1.8 1.8M16.7 16.7l1.8 1.8M18.5 5.5l-1.8 1.8M7.3 16.7l-1.8 1.8"/>',
    market: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2" fill="var(--bg)"/><circle cx="15" cy="12" r="2" fill="var(--bg)"/><circle cx="7" cy="18" r="2" fill="var(--bg)"/>',
    levels: '<path d="M3 5h18M3 12h12M3 19h18"/><path d="M18 9l3 3-3 3"/>',
    agenda: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 2.8v4M16 2.8v4"/><path d="M8 14h3M8 17h6"/>',
    objects: '<path d="M12 3.5l8.5 4.6-8.5 4.6-8.5-4.6z"/><path d="M3.5 12.2L12 16.8l8.5-4.6M3.5 16.2l8.5 4.6 8.5-4.6"/>',
    fx: '<path d="M5 20c3.2 0 3-3.6 3.8-8S10 4 13.2 4"/><path d="M5.5 10.5h7"/><path d="M14 12.5l6 7M20 12.5l-6 7"/>',
    camera: '<path d="M4 8h3l1.6-2.4h6.8L17 8h3a1 1 0 011 1v9a1 1 0 01-1 1H4a1 1 0 01-1-1V9a1 1 0 011-1z"/><circle cx="12" cy="13" r="3.4"/>',
    full: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    undo: '<path d="M8 5L4 9l4 4"/><path d="M4.5 9H14a5.5 5.5 0 010 11h-3"/>',
    redo: '<path d="M16 5l4 4-4 4"/><path d="M19.5 9H10a5.5 5.5 0 000 11h3"/>',
    eye: '<path d="M2.5 12s3.5-6.3 9.5-6.3S21.5 12 21.5 12s-3.5 6.3-9.5 6.3S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.7"/>',
    eyeoff: '<path d="M2.5 12s3.5-6.3 9.5-6.3S21.5 12 21.5 12s-3.5 6.3-9.5 6.3S2.5 12 2.5 12z" opacity=".5"/><path d="M4 20L20 4"/>',
    lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 018 0v3"/>',
    unlock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 017.6-1.7"/>',
    trash: '<path d="M4.5 6.5h15M9 6.5V4.2h6v2.3M6.5 6.5l.9 13h9.2l.9-13M10 10.5v5.5M14 10.5v5.5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>', close: '<path d="M6 6l12 12M18 6L6 18"/>', search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20.5 20.5"/>',
    up: '<path d="M6 15l6-6 6 6"/>', down: '<path d="M6 9l6 6 6-6"/>', right: '<path d="M9 6l6 6-6 6"/>', left: '<path d="M15 6l-6 6 6 6"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', warn: '<path d="M12 4L2.8 20h18.4z"/><path d="M12 10v4.5M12 17.2v.3"/>', cross: '<circle cx="12" cy="12" r="8.5"/><path d="M9 9l6 6M15 9l-6 6"/>',
    ok: '<circle cx="12" cy="12" r="8.5"/><path d="M8 12.3l2.8 2.8L16 9.5"/>', clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.2V12l3.2 2"/>', info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.6v.3"/>',
    star: '<path d="M12 3.8l2.5 5.2 5.7.8-4.1 4 1 5.7-5.1-2.7-5.1 2.7 1-5.7-4.1-4 5.7-.8z"/>', bell: '<path d="M6 16.5V11a6 6 0 0112 0v5.5l1.5 2h-15z"/><path d="M10 21h4"/>',
    candles: '<path d="M7 3v4M7 16v5M17 3v3M17 14v7"/><rect x="4.5" y="7" width="5" height="9" rx=".8" fill="currentColor"/><rect x="14.5" y="6" width="5" height="8" rx=".8"/>',
    hollow: '<path d="M7 3v4M7 16v5M17 3v3M17 14v7"/><rect x="4.5" y="7" width="5" height="9" rx=".8"/><rect x="14.5" y="6" width="5" height="8" rx=".8"/>',
    bars: '<path d="M7 4v16M7 8H4M7 16h3M17 4v16M17 7h-3M17 14h3"/>', lineK: '<path d="M3 17l5-6 4 3 8-9"/>',
    area: '<path d="M3 17l5-6 4 3 8-9v15H3z" fill="currentColor" fill-opacity=".25" stroke="none"/><path d="M3 17l5-6 4 3 8-9"/>', ha: '<rect x="4" y="11" width="4.5" height="6" rx=".8" fill="currentColor"/><rect x="10" y="8" width="4.5" height="6" rx=".8" fill="currentColor"/><rect x="16" y="5" width="4.5" height="6" rx=".8" fill="currentColor"/><path d="M12.2 14v3M18.2 11v3"/>',
    layout: '<rect x="3.5" y="4" width="17" height="16" rx="2"/><path d="M12 4v16M12 12h8.5"/>', share: '<path d="M12 15V4M8 7.5L12 3.5l4 4"/><path d="M5 12v7a1.5 1.5 0 001.5 1.5h11A1.5 1.5 0 0019 19v-7"/>',
  };
  const icon = (n, s = 18) => `<svg class="ic" viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${I[n] || ''}</svg>`;

  // ---------- échelles ----------
  function ticks(lo, hi, n = 4) {
    const span = hi - lo; if (!(span > 0)) return [lo];
    const raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), f = raw / p, s = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p, out = [];
    for (let v = Math.ceil(lo / s - 1e-9) * s; v <= hi + s * 1e-6; v += s) out.push(Math.abs(v) < s * 1e-6 ? 0 : v);
    return out;
  }
  const tzOff = t => { const d = new Date(t), s = d.toLocaleString('en-US', {timeZone: TZ, hour12: false, year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric'}); const m = /(\d+)\/(\d+)\/(\d+), (\d+):(\d+)/.exec(s); return m ? Date.UTC(+m[3], m[1] - 1, +m[2], +m[4] % 24, +m[5]) - Math.floor(t / 6e4) * 6e4 : 0; };
  function timeTicks(t0, t1, w) {
    const H = 3.6e6, D = 864e5, maxN = Math.max(2, Math.floor(w / 78)), span = t1 - t0, out = [];
    const s = [H, 2 * H, 3 * H, 4 * H, 6 * H, 12 * H, D, 2 * D, 3 * D, 7 * D, 14 * D].find(x => span / x <= maxN);
    if (s && span < 75 * D) {
      const off = tzOff(t1);
      for (let t = Math.ceil((t0 + off) / s) * s - off; t <= t1; t += s) out.push({t, l: s < D ? (((t + off) % D) === 0 ? day(t) : DF.hm.format(new Date(t)).replace(/^0?(\d+):00$/, '$1 h')) : day(t)});
      return out;
    }
    const d0 = new Date(t0), d1 = new Date(t1), months = (d1.getUTCFullYear() - d0.getUTCFullYear()) * 12 + d1.getUTCMonth() - d0.getUTCMonth();
    const st = [1, 2, 3, 6, 12, 24, 60].find(x => months / x <= maxN) || 120;
    let m = Math.ceil((d0.getUTCFullYear() * 12 + d0.getUTCMonth() + (d0.getUTCDate() > 1 ? 1 : 0)) / st) * st;
    for (let i = 0; i < 60; i++, m += st) { const t = Date.UTC(Math.floor(m / 12), m % 12, 1); if (t > t1) break; out.push({t, l: st >= 12 ? DF.y.format(new Date(t + D)) : DF.my.format(new Date(t + D))}); }
    return out;
  }

  // ---------- bulle commune ----------
  let tipEl = null;
  // box : l'élément expliqué ; la bulle se met à côté de lui (à droite, sinon à gauche, sinon dessous), jamais par-dessus
  function tip(html, x, y, box) {
    if (!tipEl) { tipEl = document.createElement('div'); tipEl.className = 'vztip'; tipEl.setAttribute('role', 'tooltip'); document.body.appendChild(tipEl); }
    if (!html) { tipEl.hidden = true; return; }
    tipEl.innerHTML = html; tipEl.hidden = false;
    const w = tipEl.offsetWidth, h = tipEl.offsetHeight, vw = window.innerWidth, vh = window.innerHeight;
    const room = x + 16 + w <= vw, side = box ? box.left - w - 14 : x - w - 14, under = box && !room && side < 6;
    tipEl.style.left = Math.max(6, room ? x + 16 : under ? Math.min(vw - w - 6, box.left) : side) + 'px';
    tipEl.style.top = Math.max(6, Math.min(vh - h - 6, under ? (box.bottom + 8 + h > vh ? box.top - h - 8 : box.bottom + 8) : y - h / 2)) + 'px';
  }
  const tipRow = (c, name, v) => `<div class="r"><i style="background:${c}"></i><span>${esc(name)}</span><b>${v}</b></div>`;
  // bulles d'explication (« ? », lignes et tuiles avec data-help) : même style que les graphiques. Au doigt, la bulle s'ouvre au toucher et reste
  // jusqu'au toucher suivant (sinon elle se fermait dès que le doigt se lève) ; elle se ferme aussi quand on change de page.
  let touchAt = 0, shut = null, helpEl = null;
  const closeTips = () => { if (shut) shut(); shut = helpEl = null; tip(null); };
  if (typeof document !== 'undefined') {
    document.addEventListener('mouseover', e => {
      const q = e.target.closest && e.target.closest('[data-help]');
      if (q) { const r = q.getBoundingClientRect(); tip(`<div class="hp">${esc(fine(q.dataset.help))}</div>`, r.right, r.top + r.height / 2, r); helpEl = q; }
      else if (helpEl && Date.now() - touchAt > 800) { helpEl = null; tip(null); }          // l'élément expliqué a été redessiné sous la souris
    });
    document.addEventListener('mouseout', e => { if (Date.now() - touchAt < 800 || !helpEl || helpEl.contains(e.relatedTarget)) return; helpEl = null; tip(null); });
    document.addEventListener('pointerdown', e => { if (e.pointerType === 'touch') { touchAt = Date.now(); closeTips(); } }, true);
    window.addEventListener('hashchange', closeTips);
  }
  function touch(el) { const leave = el.onpointerleave; el.onpointerdown = el.onpointermove; el.onpointerleave = ev => { if (ev && ev.pointerType === 'touch') shut = leave; else leave(); }; }

  // ---------- emplacements : la page pose des cases, puis VIZ.paint() dessine ----------
  let seq = 0;
  const specs = new Map(), groups = new Map();
  function slot(spec) {
    const id = String(++seq); specs.set(id, spec);
    return `<div class="vz" data-vz="${id}" style="height:${spec.h || 180}px"${spec.aria ? ` role="img" aria-label="${esc(spec.aria)}"` : ''}></div>`;
  }
  const seen = new WeakMap();
  let ro = null;
  function paint(root) {
    if (!root) return;
    root.querySelectorAll('.vz[data-vz]').forEach(el => {
      const s = specs.get(el.dataset.vz); if (!s) return;
      if (!ro && typeof ResizeObserver !== 'undefined') ro = new ResizeObserver(es => es.forEach(e => {
        const w = Math.round(e.contentRect.width), o = seen.get(e.target);
        if (o && w > 0 && Math.abs(w - o.w) > 1) draw(e.target, o.s);
      }));
      draw(el, s);
      if (ro) ro.observe(el);
    });
    for (const id of [...specs.keys()]) if (+id < seq - 600) specs.delete(id);          // les anciennes pages ne s'accumulent pas
  }
  // V72 : redessine un bloc sans défaire ce que la personne vient d'y faire : un repli ouvert le reste, ce qu'elle a fait défiler ne revient pas en arrière,
  // une image déjà reçue n'est pas redemandée. `fresh` : elle a changé d'onglet, de filtre ou de ligne, on repart de zéro.
  const rolled = new Set();                                              // ce qu'elle a fait défiler
  if (typeof document !== 'undefined') document.addEventListener('scroll', e => { if (e.target.nodeType === 1) rolled.add(e.target); }, true);
  const NAME = {details: d => d.querySelector('summary').textContent, img: i => i.src, '*': x => x.tagName + x.className};
  function swap(el, h, fresh) {
    const tell = q => { const n = {}; return [...el.querySelectorAll(q)].map(x => { const k = NAME[q](x); n[k] = (n[k] || 0) + 1; return [k + ' ' + n[k], x]; }); };      // son nom, et son rang parmi ceux du même nom
    let folds = [], pics = [], rolls = [];
    if (!fresh) {
      folds = tell('details').map(([k, d]) => [k, d.open]); pics = tell('img').filter(([, i]) => i.complete && i.naturalWidth);
      for (const x of rolled) if (!x.isConnected) rolled.delete(x);
      if ([...rolled].some(x => el.contains(x))) rolls = tell('*').filter(([, x]) => rolled.has(x)).map(([k, x]) => [k, x.scrollLeft, x.scrollTop]);
    }
    el.innerHTML = h;
    if (folds.length) { const m = new Map(folds); tell('details').forEach(([k, d]) => { if (m.has(k)) d.open = m.get(k); }); }
    if (pics.length) { const m = new Map(pics); tell('img').forEach(([k, i]) => { if (m.has(k)) i.replaceWith(m.get(k)); }); }
    paint(el);
    if (rolls.length) { const m = new Map(tell('*')); rolls.forEach(([k, x, y]) => { const n = m.get(k); if (n) { n.scrollLeft = x; n.scrollTop = y; rolled.add(n); } }); }
  }
  function draw(el, s) {
    const w = Math.round(el.clientWidth);
    seen.set(el, {s, w});
    if (w < 40) return;
    try { (s.draw || {bars, quad, ladder, candles}[s.type] || lines)(el, s, w, s.h || 180); }                       // V71 : une page peut fournir son propre dessin
    catch (e) { el.innerHTML = `<div class="vzerr">Graphique indisponible (${esc(e.message)})</div>`; if (window.LT && LT.showErr) LT.showErr(e, 'graphique'); }
  }

  // ---------- courbes (une ou plusieurs), aires, marches, repères, zones ----------
  const area = (pts, y0) => { let d = '', run = []; const flush = () => { if (run.length > 1) d += `M${run[0][0]},${y0}L${run.map(p => p.join(',')).join('L')}L${run[run.length - 1][0]},${y0}Z`; run = []; }; pts.forEach(p => { if (p) run.push(p); else flush(); }); flush(); return d; };
  const path = (pts, step) => { let d = '', pen = false; pts.forEach((p, i) => { if (!p) { pen = false; return; } if (!pen) { d += `M${p[0]},${p[1]}`; pen = true; } else d += step ? `H${p[0]}V${p[1]}` : `L${p[0]},${p[1]}`; }); return d; };
  const r1 = v => Math.round(v * 10) / 10;

  const short = t => String(t).replace(/,0+(?=\D*$)/, '');                 // « 50,0 M$ » devient « 50 M$ » sur les axes
  // titre d'une plage grisée : en haut, ou juste sous la première ligne de la grille si elle passerait à travers
  const bandY = (y, grid) => { const g = grid.find(v => Math.abs(v - y + 4) < 10); return r1(g == null ? y : g + 13); };
  function lines(el, s, W, H) {
    const S = s.series.filter(q => q && q.y && q.y.length), X = s.x, n = X.length;
    if (!S.length || n < 2) { el.innerHTML = `<div class="vzerr">${esc(s.empty || 'Pas encore assez de données')}</div>`; return; }
    const fy = s.fmtY || (v => num(v, 0)), isT = s.time !== false, end = s.ends !== false;
    let lo = Infinity, hi = -Infinity;
    S.forEach(q => q.y.forEach(v => { if (ok(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
    (s.refs || []).forEach(r => { if (r.fit !== false && ok(r.y)) { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); } });
    (s.ranges || []).forEach(r => r.lo.concat(r.hi).forEach(v => { if (ok(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
    if (s.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (ok(s.yMin)) lo = s.yMin; if (ok(s.yMax)) hi = s.yMax;
    if (!isFinite(lo)) { el.innerHTML = `<div class="vzerr">${esc(s.empty || 'Pas encore assez de données')}</div>`; return; }
    if (hi - lo < 1e-12) { const p = Math.abs(hi) * 0.02 || 1; hi += p; lo -= p; }
    const pad = (hi - lo) * 0.08; if (!ok(s.yMax)) hi += pad; if (!ok(s.yMin) && !(s.zero && lo === 0)) lo -= pad;
    const T = ticks(lo, hi, Math.max(2, Math.round(H / 52))), lab = T.map(v => short(fy(v)));
    const lasts = end ? S.map(q => { let k = n - 1; while (k >= 0 && !ok(q.y[k])) k--; return k < 0 ? '' : String(fy(q.y[k])); }) : [];
    const mr = s.mr || (s.axis === false ? 6 : Math.min(84, Math.max(34, Math.max(...lab.concat(lasts).map(t => t.length)) * 6.3 + 12))), mb = s.xAxis === false ? 6 : 20, mt = s.top || 8, ml = 4;
    const pw = W - ml - mr, ph = H - mt - mb, x0 = X[0], x1 = X[n - 1] + (s.padX || 0);
    const px = t => ml + (t - x0) / ((x1 - x0) || 1) * pw, py = v => mt + (hi - v) / (hi - lo) * ph;
    let h = '', defs = '', names = '';                                 // le titre d'une plage se pose par-dessus les courbes, avec un contour sombre
    (s.bands || []).forEach(b => { const a = Math.max(ml, px(b.x0)), c = Math.min(ml + pw, px(b.x1)); if (c > a) h += `<rect x="${r1(a)}" y="${mt}" width="${r1(c - a)}" height="${ph}" fill="${b.color || '#8fa3c8'}" fill-opacity="${b.op || 0.07}"/>`; if (c > a && b.label) names += `<text x="${r1(a + 6)}" y="${bandY(mt + 12, T.map(py))}" class="lb">${esc(b.label)}</text>`; });
    const tags = [], near = [];                                          // étiquettes de fin de courbe : dans la marge, ou à côté du point si la courbe s'arrête avant
    if (end && s.axis !== false) {
      S.forEach(q => { let k = n - 1; while (k >= 0 && !ok(q.y[k])) k--; if (k < 0 || q.end === false) return; const x = r1(px(X[k])), z = {x, y: r1(py(q.y[k])), q, v: q.y[k]}; if (x < ml + pw - 40) near.push(z); else tags.push(z); }); tags.sort((a, b) => a.y - b.y);
      let prev = -99; tags.forEach(z => { z.ly = Math.max(z.y, prev + 17); prev = z.ly; });
      if (prev > H - mb - 4) for (let i = tags.length - 1, nx = 1e9; i >= 0; i--) { tags[i].ly = Math.min(tags[i].ly, nx, H - mb - 4); nx = tags[i].ly - 17; }
    }
    if (s.axis !== false) T.forEach((v, i) => { const y = r1(py(v)); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" class="${v === 0 && s.zero ? 'zr' : 'gl'}"/>` + (tags.some(z => Math.abs(z.ly - y) < 17) ? '' : `<text x="${W - mr + 7}" y="${y + 3.5}" class="ax">${esc(lab[i])}</text>`); });
    if (s.xAxis !== false) (isT ? timeTicks(x0, x1, pw) : (s.xt || [])).forEach(k => { const x = r1(px(k.t)); if (x > ml + 14 && x < ml + pw - 10) h += `<text x="${x}" y="${H - 5}" class="ax" text-anchor="middle">${esc(k.l)}</text>`; });
    (s.ranges || []).forEach(r => { const K = X.map((_, i) => i).filter(i => ok(r.lo[i]) && ok(r.hi[i])); if (K.length > 1) h += `<path d="M${K.map(i => `${r1(px(X[i]))},${r1(py(r.hi[i]))}`).join('L')}L${K.reverse().map(i => `${r1(px(X[i]))},${r1(py(r.lo[i]))}`).join('L')}Z" fill="${r.color}" fill-opacity="${r.op || 0.15}"/>`; });
    const P = S.map(q => q.y.map((v, i) => ok(v) ? [r1(px(X[i])), r1(py(v))] : null));
    const y0 = r1(Math.min(mt + ph, Math.max(mt, py(s.zero || (lo < 0 && hi > 0) ? 0 : lo))));
    S.forEach((q, i) => {
      if (q.area) { const g = 'g' + (++seq); defs += `<linearGradient id="${g}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${q.color}" stop-opacity="${q.areaOp || 0.2}"/><stop offset="1" stop-color="${q.color}" stop-opacity=".02"/></linearGradient>`; h += `<path d="${area(P[i], y0)}" fill="url(#${g})"/>`; }
      if (q.split) {                                                    // au-dessus de zéro en vert, en dessous en rouge
        const a = 'k' + (++seq), b = 'k' + (++seq); defs += `<clipPath id="${a}"><rect x="0" y="0" width="${W}" height="${y0}"/></clipPath><clipPath id="${b}"><rect x="0" y="${y0}" width="${W}" height="${H}"/></clipPath>`;
        const d = path(P[i], q.step), ar = area(P[i], y0);
        h += `<g clip-path="url(#${a})"><path d="${ar}" fill="${C.up}" fill-opacity=".16"/><path d="${d}" class="ln" stroke="${C.up}"/></g><g clip-path="url(#${b})"><path d="${ar}" fill="${C.dn}" fill-opacity=".16"/><path d="${d}" class="ln" stroke="${C.dn}"/></g>`;
      } else h += `<path d="${path(P[i], q.step)}" class="ln" stroke="${q.color}"${q.w ? ` style="stroke-width:${q.w}"` : ''}${q.dash ? ` stroke-dasharray="${q.dash}"` : ''}${q.op ? ` stroke-opacity="${q.op}"` : ''}/>`;
    });
    h += names;
    (s.refs || []).forEach(r => { if (!ok(r.y) || r.y < lo || r.y > hi) return; const y = r1(py(r.y)); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" stroke="${r.color || C.mut}" stroke-width="1.5" stroke-dasharray="5 4"/>` + (r.label ? `<text x="${ml + 6}" y="${y - 5}" class="lb" >${esc(r.label)}</text>` : ''); });
    (s.vrefs || []).forEach(r => { const x = r1(px(r.x)); if (x < ml || x > ml + pw) return; h += `<line x1="${x}" x2="${x}" y1="${mt}" y2="${mt + ph}" stroke="${r.color || C.mut}" stroke-width="1" stroke-dasharray="3 4"/>` + (r.label ? `<text x="${x > ml + pw * 0.8 ? x - 5 : x + 5}" y="${mt + 10}" class="lb"${x > ml + pw * 0.8 ? ' text-anchor="end"' : ''}>${esc(r.label)}</text>` : ''); });
    (s.marks || []).forEach(m => { if (!ok(m.x) || !ok(m.y)) return; const x = r1(px(m.x)), y = r1(py(m.y)); h += `<circle cx="${x}" cy="${y}" r="${m.r || 4.5}" fill="${m.color}" class="dt"/>` + (m.label ? `<text x="${x}" y="${y - 9}" class="lb" text-anchor="middle">${esc(m.label)}</text>` : ''); });
    if (end) {                                                           // valeur au bout de chaque courbe, sans chevauchement
      const L = S.map((q, i) => { let k = P[i].length - 1; while (k >= 0 && !P[i][k]) k--; return k < 0 ? null : {p: P[i][k], v: q.y[k], q}; }).filter(Boolean);
      L.forEach(e => { h += `<circle cx="${e.p[0]}" cy="${e.p[1]}" r="4" fill="${e.q.split ? (e.v >= 0 ? C.up : C.dn) : e.q.color}" class="dt"/>`; });
      near.forEach(z => { const t = String(fy(z.v)), w = t.length * 6.5 + 10; h += `<rect x="${z.x + 9}" y="${r1(z.y - 8)}" width="${r1(w)}" height="16" rx="3" fill="${C.bg}" stroke="${z.q.color}"/><text x="${r1(z.x + 9 + w / 2)}" y="${r1(z.y + 3.6)}" class="vv" text-anchor="middle">${esc(t)}</text>`; });
      tags.forEach(z => { const c = z.q.split ? (z.v >= 0 ? C.up : C.dn) : z.q.color; h += `<rect x="${W - mr + 2}" y="${r1(z.ly - 8)}" width="${mr - 3}" height="16" rx="3" fill="${C.bg}" stroke="${c}"/><text x="${W - mr / 2 + 0.5}" y="${r1(z.ly + 3.6)}" class="vv" text-anchor="middle">${esc(fy(z.v))}</text>`; });
    }
    h += `<g class="hv" style="display:none"><line y1="${mt}" y2="${mt + ph}" class="ch"/>${S.map(q => `<circle r="4.5" fill="${q.color || C.up}" class="dt"/>`).join('')}</g></svg>`;
    el.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${defs ? `<defs>${defs}</defs>` : ''}${h}`;
    const g = el.querySelector('.hv'), ln = g.querySelector('.ch'), dots = [...g.querySelectorAll('circle')];
    const at = t => { let a = 0, b = n - 1; while (b - a > 1) { const m = (a + b) >> 1; if (X[m] <= t) a = m; else b = m; } return Math.abs(X[a] - t) <= Math.abs(X[b] - t) ? a : b; };
    const show = t => { if (t == null) { g.style.display = 'none'; return null; } const i = at(t), x = r1(px(X[i])); g.style.display = ''; ln.setAttribute('x1', x); ln.setAttribute('x2', x); dots.forEach((d, k) => { const p = P[k][i]; d.style.display = p ? '' : 'none'; if (p) { d.setAttribute('cx', p[0]); d.setAttribute('cy', p[1]); if (S[k].split) d.setAttribute('fill', S[k].y[i] >= 0 ? C.up : C.dn); } }); return i; };
    const rows = i => S.map(q => ok(q.y[i]) ? tipRow(q.split ? (q.y[i] >= 0 ? C.up : C.dn) : q.color, q.name || '', (q.fmt || s.fmtTip || fy)(q.y[i], i)) : '').join('');
    el._vz = {show, rows, X, sync: s.sync, head: i => s.fmtX ? s.fmtX(X[i], i) : isT ? day(X[i], x1 - x0 > 60 * 864e5 ? 'dmy' : 'full') : X[i]};
    if (s.sync) { if (!groups.has(s.sync)) groups.set(s.sync, new Set()); groups.get(s.sync).add(el); }
    const peers = () => s.sync ? [...groups.get(s.sync)].filter(e => { if (e.isConnected) return true; groups.get(s.sync).delete(e); return false; }) : [el];
    el.onpointermove = ev => {
      const r = el.getBoundingClientRect(), t = x0 + (ev.clientX - r.left - ml) / pw * (x1 - x0), i = at(Math.max(x0, Math.min(x1, t)));
      let html = `<div class="hd">${esc(el._vz.head(i))}</div>`;
      peers().forEach(e => { const k = e._vz.show(X[i]); if (k != null) html += e._vz.rows(k); });
      if (s.tip) html += s.tip(i) || '';
      tip(html, ev.clientX, ev.clientY);
    };
    el.onpointerleave = () => { peers().forEach(e => e._vz.show(null)); tip(null); }; touch(el);
  }

  // ---------- barres verticales (simples, deux couleurs autour de zéro, ou empilées) ----------
  function barPath(x, y, w, h, up, r) { r = Math.min(r, w / 2, h); return h < 0.5 ? `M${r1(x)},${r1(y)}h${r1(w)}v.8h${r1(-w)}z` : up ? `M${r1(x)},${r1(y + h)}v${r1(-(h - r))}q0,${-r} ${r},${-r}h${r1(w - 2 * r)}q${r},0 ${r},${r}v${r1(h - r)}z` : `M${r1(x)},${r1(y)}v${r1(h - r)}q0,${r} ${r},${r}h${r1(w - 2 * r)}q${r},0 ${r},${-r}v${r1(-(h - r))}z`; }
  function bars(el, s, W, H) {
    const X = s.x, n = X.length, G = s.groups || [{y: s.y, name: s.name, color: s.color, colorOf: s.colorOf}], fy = s.fmtY || (v => num(v, 0));
    if (!n || !G.some(g => g.y.some(ok))) { el.innerHTML = `<div class="vzerr">${esc(s.empty || 'Pas encore assez de données')}</div>`; return; }
    let lo = 0, hi = 0;
    for (let i = 0; i < n; i++) { if (s.stack) { let a = 0, b = 0; G.forEach(g => { const v = g.y[i]; if (ok(v)) { if (v > 0) a += v; else b += v; } }); hi = Math.max(hi, a); lo = Math.min(lo, b); } else G.forEach(g => { if (ok(g.y[i])) { hi = Math.max(hi, g.y[i]); lo = Math.min(lo, g.y[i]); } }); }
    (s.refs || []).forEach(r => { hi = Math.max(hi, r.y); lo = Math.min(lo, r.y); });
    if (ok(s.yMax)) hi = s.yMax; if (ok(s.yMin)) lo = s.yMin;
    if (hi === lo) hi = lo + 1;
    const pad = (hi - lo) * (s.vals ? 0.16 : 0.07); if (hi > 0 && !ok(s.yMax)) hi += pad; if (lo < 0 && !ok(s.yMin)) lo -= pad;
    const T = ticks(lo, hi, Math.max(2, Math.round(H / 55))), lab = T.map(v => short(fy(v)));
    const mr = s.axis === false ? 6 : Math.min(84, Math.max(34, Math.max(...lab.map(t => t.length)) * 6.3 + 12)), mb = s.xAxis === false ? 6 : 20, mt = s.top || 8, ml = 4, pw = W - ml - mr, ph = H - mt - mb;
    const py = v => mt + (hi - v) / (hi - lo) * ph, band = pw / n, k = s.stack ? 1 : G.length, bw = Math.max(1, Math.min(24, (band * (n > 40 ? 0.78 : 0.62) - (k - 1) * 2) / k)), z = py(0);
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
    let names = '';
    (s.bands || []).forEach(b => { const a = ml + b.i0 * band, c = ml + b.i1 * band; h += `<rect x="${r1(a)}" y="${mt}" width="${r1(c - a)}" height="${ph}" fill="#8fa3c8" fill-opacity=".07"/>`; if (b.label) names += `<text x="${r1(a + 6)}" y="${bandY(mt + 11, T.map(py))}" class="lb">${esc(b.label)}</text>`; });
    if (s.axis !== false) T.forEach((v, i) => { const y = r1(py(v)); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" class="${v === 0 ? 'zr' : 'gl'}"/><text x="${W - mr + 7}" y="${y + 3.5}" class="ax">${esc(lab[i])}</text>`; });
    const col = (g, v, i) => g.colorOf ? g.colorOf(v, i) : g.color || (v >= 0 ? C.up : C.dn);
    for (let i = 0; i < n; i++) {
      const cx = ml + (i + 0.5) * band; let a = 0, b = 0;
      h += `<g class="bg" data-i="${i}">`;
      G.forEach((g, j) => {
        const v = g.y[i]; if (!ok(v) || v === 0) return;
        const last = !s.stack || !G.slice(j + 1).some(q => ok(q.y[i]) && q.y[i] !== 0 && (q.y[i] > 0) === (v > 0));
        const from = s.stack ? (v > 0 ? a : b) : 0, y1 = py(from + v), y0 = py(from), x = s.stack || k === 1 ? cx - bw / 2 : cx - (k * bw + (k - 1) * 2) / 2 + j * (bw + 2);
        const gap = s.stack && from !== 0 ? 2 : 0, hh = Math.max(0, Math.abs(y0 - y1) - gap);
        h += `<path d="${barPath(x, v > 0 ? y1 : y0 + gap, bw, hh, v > 0, last ? Math.min(4, bw / 2) : 0)}" fill="${col(g, v, i)}"${s.dim && s.dim(i) ? ' fill-opacity=".45"' : ''}/>`;
        if (v > 0) a += v; else b += v;
      });
      if (s.vals && (s.vals === true || s.vals(i))) { const v = s.stack ? a + b : G[0].y[i]; if (ok(v)) h += `<text x="${r1(cx)}" y="${r1(v >= 0 ? py(s.stack ? a : v) - 5 : py(s.stack ? b : v) + 13)}" class="vl" text-anchor="middle">${esc((s.fmtV || fy)(v, i))}</text>`; }
      h += `<rect x="${r1(cx - band / 2)}" y="${mt}" width="${r1(band)}" height="${ph}" fill="transparent"/></g>`;
    }
    if (s.axis === false) h += `<line x1="${ml}" x2="${ml + pw}" y1="${r1(z)}" y2="${r1(z)}" class="zr"/>`;
    h += names;
    (s.vrefs || []).forEach(r => { if (!ok(r.i)) return; const x = r1(ml + r.i * band), e = x > ml + pw * 0.8; h += `<line x1="${x}" x2="${x}" y1="${mt}" y2="${mt + ph}" stroke="${r.color || C.mut}" stroke-width="1.5" stroke-dasharray="5 4"/>` + (r.label ? `<text x="${e ? x - 5 : x + 5}" y="${mt + 10}" class="lb"${e ? ' text-anchor="end"' : ''}>${esc(r.label)}</text>` : ''); });
    (s.refs || []).forEach(r => { const y = r1(py(r.y)); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" stroke="${r.color || C.mut}" stroke-width="1.5" stroke-dasharray="5 4"/>` + (r.label ? `<text x="${ml + pw - 4}" y="${y - 5}" text-anchor="end" class="lb">${esc(r.label)}</text>` : ''); });
    if (s.xAxis !== false) {
      if (s.time) timeTicks(X[0], X[n - 1], pw).forEach(q => { const x = ml + band / 2 + (q.t - X[0]) / ((X[n - 1] - X[0]) || 1) * (pw - band); if (x > 14 && x < ml + pw - 10) h += `<text x="${r1(x)}" y="${H - 5}" class="ax" text-anchor="middle">${esc(q.l)}</text>`; });
      else { const every = Math.max(1, Math.ceil(n * (Math.max(...X.map(q => String(q).length)) * 6.2 + 8) / pw)); X.forEach((q, i) => { if (i % every === 0) h += `<text x="${r1(ml + (i + 0.5) * band)}" y="${H - 5}" class="ax" text-anchor="middle">${esc(q)}</text>`; }); }
    }
    el.innerHTML = h + '</svg>';
    let cur = null;
    el.onpointermove = ev => {
      const r = el.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - r.left - ml) / band)));
      if (cur !== i) { el.querySelectorAll('.bg.on').forEach(q => q.classList.remove('on')); const q = el.querySelector(`.bg[data-i="${i}"]`); if (q) q.classList.add('on'); cur = i; }
      const head = s.fmtX ? s.fmtX(X[i], i) : s.time ? day(X[i], 'wdm') : X[i];
      tip(`<div class="hd">${esc(head)}</div>` + (s.tip ? s.tip(i) : G.map(g => ok(g.y[i]) ? tipRow(col(g, g.y[i], i), g.name || s.name || '', (s.fmtTip || fy)(g.y[i], i)) : '').join('')), ev.clientX, ev.clientY);
    };
    el.onpointerleave = () => { cur = null; el.querySelectorAll('.bg.on').forEach(q => q.classList.remove('on')); tip(null); }; touch(el);
  }

  // ---------- quatre régimes (croissance × inflation) avec la trace des derniers mois ----------
  function quad(el, s, W, H) {
    const m = 2, mt = 22, pw = W - m * 2, ph = H - mt * 2, lim = Math.max(0.6, ...s.pts.map(p => Math.max(Math.abs(p.x), Math.abs(p.y)))) * 1.18, px = v => m + (v / lim + 1) / 2 * pw, py = v => mt + (1 - v / lim) / 2 * ph, cx = r1(px(0)), cy = r1(py(0));
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
    [1, -1].forEach(sy => {
      const Q = s.quads.filter(q => q.y === sy), len = f => Q.reduce((a, q) => a + q.name.length * 7.6 + (f(q) ? (q.sub || '').length * 5.7 + 7 : 0), 0), all = len(() => true) < W - 24, one = len(q => q.on) < W - 24;
      Q.forEach(q => {
        h += `<rect x="${r1((q.x > 0 ? cx : m) + (q.x > 0 ? 1 : 0))}" y="${r1(sy > 0 ? mt : cy + 1)}" width="${r1(pw / 2 - 1)}" height="${r1(ph / 2 - 1)}" rx="6" fill="${q.color}" fill-opacity="${q.on ? 0.24 : 0.08}"/>`;
        h += `<text x="${q.x > 0 ? m + pw - 2 : m + 2}" y="${sy > 0 ? 14 : H - 6}" text-anchor="${q.x > 0 ? 'end' : 'start'}"><tspan class="${q.on ? 'qn' : 'qt'}">${esc(q.name)}</tspan>${q.sub && (all || (one && q.on)) ? `<tspan dx="6" class="ax">${esc(q.sub)}</tspan>` : ''}</text>`;
      });
    });
    const P = s.pts.map(p => [r1(px(p.x)), r1(py(p.y))]), busy = (x0, x1, y0, y1) => P.some((p, i) => p[0] + (i === P.length - 1 && p[0] <= W * 0.7 ? 90 : 9) > x0 && p[0] - 9 < x1 && p[1] + 9 > y0 && p[1] - 9 < y1);      // V70 : le nom d'un axe change de côté s'il tombe sur un point
    const under = busy(m + pw - 66, m + pw, cy - 18, cy), spots = [[1, mt], [-1, mt], [1, mt + ph - 22], [-1, mt + ph - 22]], yn = spots.find(([d, y]) => !busy(d > 0 ? cx + 4 : cx - 46, d > 0 ? cx + 46 : cx - 4, y, y + 18)) || spots[0];      // V72 : les deux côtés du haut pris, il descend au bas de l'axe
    h += `<text x="${m + pw - 7}" y="${cy + (under ? 15 : -6)}" class="ax" text-anchor="end">${esc(s.xName)} →</text><text x="${cx + 7 * yn[0]}" y="${yn[1] + 14}" class="ax"${yn[0] < 0 ? ' text-anchor="end"' : ''}>↑ ${esc(s.yName)}</text>`;
    h += `<path d="M${P.map(p => p.join(',')).join('L')}" class="ln" stroke="${C.line}" stroke-opacity=".4" stroke-dasharray="2 4" style="stroke-width:1.5"/>`;
    P.forEach((p, i) => { const last = i === P.length - 1; h += `<circle cx="${p[0]}" cy="${p[1]}" r="${last ? 7 : 3}" fill="${last ? '#fff' : C.line}" fill-opacity="${last ? 1 : 0.25 + 0.5 * i / P.length}" class="${last ? 'dt' : ''}"/>`; });
    const e = P[P.length - 1]; if (e && s.now !== false) h += `<g class="qg"><text x="${e[0] + (e[0] > W * 0.7 ? -12 : 12)}" y="${e[1] + 4}" class="vv" text-anchor="${e[0] > W * 0.7 ? 'end' : 'start'}">${esc(s.now || 'maintenant')}</text></g>`;
    el.innerHTML = h + '</svg>';
    el.onpointermove = ev => { const r = el.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top; let b = -1, bd = 1e9; P.forEach((p, i) => { const d = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (d < bd) { bd = d; b = i; } }); tip(bd < 900 ? `<div class="hd">${esc(s.pts[b].label)}</div>${s.tip ? s.tip(b) : ''}` : null, ev.clientX, ev.clientY); };
    el.onpointerleave = () => tip(null); touch(el);
  }

  // ---------- bougies avec un plan (entrée, stop, objectif), une période colorée et des repères ----------
  function candles(el, s, W, H) {
    const B = s.bars || [], n = B.length;
    if (n < 2) { el.innerHTML = `<div class="vzerr">${esc(s.empty || 'Pas de bougies pour cette période')}</div>`; return; }
    const fy = s.fmtY || (v => num(v, 0)), refs = (s.refs || []).filter(r => ok(r.y)), step = s.step || B[1][0] - B[0][0], blue = document.body.classList.contains('theme-nuit');
    let lo = Infinity, hi = -Infinity;
    B.forEach(b => { lo = Math.min(lo, b[3]); hi = Math.max(hi, b[2]); }); refs.forEach(r => { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); });
    const pad = (hi - lo) * 0.06 || hi * 0.002; lo -= pad; hi += pad;
    const T = ticks(lo, hi, Math.max(2, Math.round(H / 60))), lab = T.map(v => fy(v)), mr = Math.max(...lab.concat(refs.map(r => fy(r.y))).map(t => t.length)) * 6.3 + 14, mt = 8, mb = 20, ml = 4, pw = W - ml - mr, ph = H - mt - mb;
    const x0 = B[0][0], x1 = B[n - 1][0] + step, px = t => ml + (t - x0) / (x1 - x0) * pw, py = v => mt + (hi - v) / (hi - lo) * ph, cw = Math.max(1, Math.min(11, step / (x1 - x0) * pw * 0.68));
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
    T.forEach((v, i) => { const y = r1(py(v)), hid = refs.some(r => Math.abs(py(r.y) - y) < 17); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" class="gl"/>${hid ? '' : `<text x="${W - mr + 7}" y="${y + 3.5}" class="ax">${esc(lab[i])}</text>`}`; });      // prix sous une étiquette : pas écrit
    timeTicks(x0, x1, pw).forEach(k => { const x = r1(px(k.t)); if (x > ml + 14 && x < ml + pw - 10) h += `<text x="${x}" y="${H - 5}" class="ax" text-anchor="middle">${esc(k.l)}</text>`; });
    (s.boxes || []).forEach(b => { const a = Math.max(ml, px(b.x0)), c = Math.min(ml + pw, px(b.x1)), y = py(Math.max(b.y0, b.y1)); if (c > a) h += `<rect x="${r1(a)}" y="${r1(y)}" width="${r1(c - a)}" height="${r1(Math.abs(py(b.y0) - py(b.y1)))}" fill="${b.color}" fill-opacity="${b.op || 0.13}"/>`; });
    B.forEach(b => { const x = px(b[0] + step / 2), up = b[4] >= b[1], c = up ? (blue ? C.acc : C.up) : blue ? '#dfe5f1' : C.dn, y = py(Math.max(b[1], b[4])); h += `<path d="M${r1(x)},${r1(py(b[2]))}V${r1(py(b[3]))}" stroke="${c}"/><rect x="${r1(x - cw / 2)}" y="${r1(y)}" width="${r1(cw)}" height="${r1(Math.max(1, Math.abs(py(b[1]) - py(b[4]))))}" fill="${c}"/>`; });
    refs.forEach(r => { const y = r1(py(r.y)); h += `<line x1="${ml}" x2="${ml + pw}" y1="${y}" y2="${y}" stroke="${r.color}" stroke-width="1.5" stroke-dasharray="5 4"/><text x="${ml + 6}" y="${y - 5}" class="lb">${esc(r.label)}</text><rect x="${r1(W - mr + 2)}" y="${y - 8}" width="${r1(mr - 3)}" height="16" rx="3" fill="${C.bg}" stroke="${r.color}"/><text x="${r1(W - mr / 2 + 0.5)}" y="${y + 4}" text-anchor="middle" class="ev">${esc(fy(r.y))}</text>`; });
    (s.marks || []).forEach(m => { if (!ok(m.x) || !ok(m.y)) return; h += `<circle cx="${r1(px(m.x))}" cy="${r1(py(m.y))}" r="5" fill="${m.color}" class="dt"/>`; });
    el.innerHTML = h + `<line class="ch hv" style="display:none" y1="${mt}" y2="${mt + ph}"/></svg>`;
    const ln = el.querySelector('.hv');
    el.onpointermove = ev => {
      const r = el.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - r.left - ml) / pw * (x1 - x0) / step))), b = B[i], x = r1(px(b[0] + step / 2)), near = (s.marks || []).filter(m => m.label && Math.abs(px(m.x) - (ev.clientX - r.left)) < 9);
      ln.style.display = ''; ln.setAttribute('x1', x); ln.setAttribute('x2', x);
      tip(`<div class="hd">${esc(day(b[0], 'full'))}</div>${near.map(m => `<div class="r"><i style="background:${m.color}"></i><span>${esc(m.label)}</span><b>${esc(fy(m.y))}</b></div>`).join('')}<div class="r"><span>plus haut</span><b>${esc(fy(b[2]))}</b></div><div class="r"><span>plus bas</span><b>${esc(fy(b[3]))}</b></div><div class="r"><span>clôture</span><b>${esc(fy(b[4]))}</b></div>`, ev.clientX, ev.clientY);
    };
    el.onpointerleave = () => { ln.style.display = 'none'; tip(null); }; touch(el);
  }

  // ---------- échelle de prix : où sont les stops, les murs, les niveaux (barres vers la gauche ou la droite, prix au centre) ----------
  function ladder(el, s, W, H) {
    const R = s.rows, px0 = s.price, all = R.map(r => r.price).concat(px0), lo0 = Math.min(...all), hi0 = Math.max(...all), pd = (hi0 - lo0) * 0.05 || px0 * 0.01, lo = lo0 - pd, hi = hi0 + pd, py = v => 12 + (hi - v) / (hi - lo) * (H - 24), mx = Math.max(...R.map(r => r.v)) || 1, ax = 66, w = W - ax - 74, fy = s.fmtP, fv = s.fmtV;
    // étiquettes écartées du prix et entre elles ; la ligne du prix laisse toujours la place à celles de son côté
    const L = R.map(r => ({...r, y: py(r.price)})).sort((a, b) => a.y - b.y), up = L.filter(r => r.price >= px0).reverse(), dn = L.filter(r => r.price < px0), G = 19;
    const pyy = Math.max(9 + G * up.length + 2, Math.min(H - 9 - G * dn.length - 2, py(px0)));
    up.forEach((r, i) => { r.ly = Math.max(9 + G * (up.length - 1 - i), Math.min(r.y, (i ? up[i - 1].ly : pyy - 2) - G)); });
    dn.forEach((r, i) => { r.ly = Math.min(H - 9 - G * (dn.length - 1 - i), Math.max(r.y, (i ? dn[i - 1].ly : pyy + 2) + G)); });
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
    L.forEach((r, i) => { const bw = Math.max(3, r.v / mx * w), y1 = r1(Math.max(9, Math.min(H - 9, r.ly))); h += `<g class="bg" data-i="${i}"><text x="${ax - 8}" y="${y1 + 4}" text-anchor="end" class="vl">${esc(fy(r.price))}</text><path d="M${ax},${r1(y1 - 7)}h${r1(bw - 4)}q4,0 4,4v6q0,4 -4,4h${r1(-(bw - 4))}z" fill="${r.color}"/><text x="${r1(ax + bw + 7)}" y="${y1 + 4}" class="ax">${esc(fv(r.v))}</text><rect x="0" y="${r1(y1 - 9)}" width="${W}" height="18" fill="transparent"/></g>`; });
    h += `<line x1="${ax}" x2="${W}" y1="${r1(pyy)}" y2="${r1(pyy)}" stroke="#fff" stroke-opacity=".55" stroke-width="1.5" stroke-dasharray="5 4"/><rect x="0" y="${r1(pyy - 9)}" width="${ax - 4}" height="18" rx="4" fill="#fff"/><text x="${ax / 2 - 2}" y="${r1(pyy + 4)}" text-anchor="middle" class="pp">${esc(fy(px0))}</text></svg>`;
    el.innerHTML = h;
    el.onpointermove = ev => { const g = ev.target.closest && ev.target.closest('.bg'); if (!g) { tip(null); return; } const r = L[+g.dataset.i]; tip(`<div class="hd">${esc(r.name || '')}</div>${tipRow(r.color, fy(r.price), fv(r.v))}${ok(r.price) ? `<div class="r"><span>distance</span><b>${pct((r.price / px0 - 1) * 100, 1)}</b></div>` : ''}`, ev.clientX, ev.clientY); };
    el.onpointerleave = () => tip(null); touch(el);
  }

  // ---------- petites formes en texte (HTML / SVG) ----------
  function spark(v, o = {}) {
    const a = (v || []).filter(ok); if (a.length < 2) return '<span class="spk"></span>';
    const w = o.w || 96, h = o.h || 28, lo = Math.min(...a), hi = Math.max(...a), P = a.map((q, i) => [r1(1 + i / (a.length - 1) * (w - 5)), r1(3 + (hi - q) / ((hi - lo) || 1) * (h - 6))]), c = o.color || (a[a.length - 1] >= a[0] ? C.up : C.dn), g = 'g' + (++seq), l = P[P.length - 1];
    return `<svg class="spk" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><defs><linearGradient id="${g}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${c}" stop-opacity=".25"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient></defs><path d="M${P[0][0]},${h}L${P.map(p => p.join(',')).join('L')}L${l[0]},${h}Z" fill="url(#${g})"/><path d="M${P.map(p => p.join(',')).join('L')}" fill="none" stroke="${c}" stroke-width="1.6" stroke-linejoin="round"/><circle cx="${l[0]}" cy="${l[1]}" r="2.4" fill="${c}"/></svg>`;
  }
  // jauge en demi-cercle, de « vendeurs » à « acheteurs » (comme le compteur technique de TradingView)
  function gauge(v, o = {}) {
    const mx = o.max || 100, R = 88, cx = 110, cy = 104, ang = q => Math.PI * (1 - (Math.max(-mx, Math.min(mx, q)) / mx + 1) / 2), pt = (r, a) => `${r1(cx + r * Math.cos(a))},${r1(cy - r * Math.sin(a))}`;
    const cols = o.colors || [C.dn, '#a8505f', '#4a5468', '#3a8d83', C.up], k = cols.length;
    let h = `<svg class="gauge" viewBox="0 0 220 122" role="img" aria-label="${esc((o.word || '') + ' ' + num(v, 0))}">`;
    cols.forEach((c, i) => { const a0 = Math.PI * (1 - i / k) - (i ? 0.018 : 0), a1 = Math.PI * (1 - (i + 1) / k) + (i < k - 1 ? 0.018 : 0), on = ok(v) && Math.min(k - 1, Math.floor((Math.max(-mx, Math.min(mx, v)) / mx + 1) / 2 * k)) === i; h += `<path d="M${pt(R, a0)}A${R},${R} 0 0 1 ${pt(R, a1)}" fill="none" stroke="${c}" stroke-width="${on ? 15 : 10}" stroke-opacity="${on ? 1 : 0.42}"/>`; });
    if (ok(v)) { const a = ang(v); h += `<path d="M${pt(R - 17, a)}L${pt(7, a + Math.PI / 2)}L${pt(7, a - Math.PI / 2)}Z" fill="#eef1f7"/><circle cx="${cx}" cy="${cy}" r="8" fill="#eef1f7"/><circle cx="${cx}" cy="${cy}" r="3.5" fill="${C.bg}"/>`; }
    return h + `<text x="14" y="121" class="ax">${esc(o.left || 'vendeurs')}</text><text x="206" y="121" class="ax" text-anchor="end">${esc(o.right || 'acheteurs')}</text></svg>`;
  }
  function ring(p, o = {}) {                                             // part en pourcentage : anneau épais et valeur au centre
    const s = o.size || 96, r = s / 2 - 7, c = 2 * Math.PI * r, q = Math.max(0, Math.min(100, p || 0));
    return `<svg class="ring" width="${s}" height="${s}" viewBox="0 0 ${s} ${s}" role="img" aria-label="${esc(o.label || '')} ${pc(p)}"><circle cx="${s / 2}" cy="${s / 2}" r="${r}" fill="none" stroke="#222a39" stroke-width="9"/><circle cx="${s / 2}" cy="${s / 2}" r="${r}" fill="none" stroke="${o.color || C.acc}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${r1(c * q / 100)} ${r1(c)}" transform="rotate(-90 ${s / 2} ${s / 2})"/>` +
      `<text x="${s / 2}" y="${s / 2 + (o.sub ? 1 : 6)}" text-anchor="middle" class="rv" style="font-size:${r1(s * 0.2)}px">${esc(o.txt || pc(p))}</text>${o.sub ? `<text x="${s / 2}" y="${s / 2 + 16}" text-anchor="middle" class="ax">${esc(o.sub)}</text>` : ''}</svg>`;
  }
  // barres horizontales : simples (de 0 à max) ou divergentes (autour de zéro)
  function hbars(rows, o = {}) {
    const f = o.fmt || (v => num(v, 0)), neg = o.div || rows.some(r => r.v < 0), mx = o.max || Math.max(1e-12, ...rows.map(r => Math.abs(r.v || 0)));
    return `<div class="hb${neg ? ' div' : ''}${o.cls ? ' ' + o.cls : ''}">` + rows.map(r => {
      const w = ok(r.v) ? Math.min(100, Math.abs(r.v) / mx * 100) : 0, c = r.color || o.color || (neg ? (r.v >= 0 ? C.up : C.dn) : C.acc);
      const bar = neg ? `<i style="${r.v >= 0 ? 'left:50%' : `right:50%`};width:${r1(w / 2)}%;background:${c}" class="${r.v >= 0 ? 'p' : 'n'}"></i><u></u>` : `<i style="left:0;width:${r1(w)}%;background:${c}" class="p"></i>`;
      const mark = ok(r.mark) ? `<s style="left:${r1(neg ? 50 + r.mark / mx * 50 : r.mark / mx * 100)}%" title="${esc(r.markText || o.markText || '')}"></s>` : '';
      return `<div class="hr"${r.help ? ` data-help="${esc(r.help)}"` : ''}><span class="hl">${r.icon || ''}${esc(r.label)}${r.sub ? `<small>${esc(r.sub)}</small>` : ''}</span><span class="ht">${bar}${mark}</span><b class="hv2">${r.txt != null ? r.txt : ok(r.v) ? esc(f(r.v)) : '–'}</b></div>`;
    }).join('') + '</div>';
  }
  // barre segmentée haute : une répartition à 100 %
  function seg(parts, o = {}) {
    const P = parts.filter(p => p.v > 0), tot = P.reduce((a, p) => a + p.v, 0) || 1, f = o.fmt || ((v, t) => pc(v / t * 100));
    return `<div class="sg">${P.map(p => { const q = p.v / tot * 100; return `<i style="flex:${r1(q)} 1 0;background:${p.color}" data-help="${esc(p.label + ' : ' + (p.txt || f(p.v, tot)))}">${q > 11 ? `<b>${esc(p.in || f(p.v, tot))}</b>` : ''}</i>`; }).join('')}</div>` +
      (o.legend === false ? '' : `<div class="lg">${P.map(p => `<span><i style="background:${p.color}"></i>${esc(p.label)}${p.txt ? ` <b>${esc(p.txt)}</b>` : ''}</span>`).join('')}</div>`);
  }
  // V69 : étiquettes posées à leur hauteur (y), écartées juste ce qu'il faut : chaque paquet reste centré sur ses prix (écrit ly)
  function spread(rows, gap, lo, hi) {
    const cl = (y, h) => Math.max(lo + h / 2, Math.min(hi - h / 2, y)), A = [...rows].sort((a, b) => a.y - b.y), B = A.map(r => ({m: [r], h: gap, y: cl(r.y, gap)}));
    for (let i = 1; i < B.length;) {
      const a = B[i - 1], b = B[i];
      if (a.y + a.h / 2 <= b.y - b.h / 2 + 1e-6) { i++; continue; }
      a.m = a.m.concat(b.m); a.h = gap * a.m.length; a.y = cl(a.m.reduce((s, r) => s + r.y, 0) / a.m.length, a.h); B.splice(i, 1); i = Math.max(1, i - 1);
    }
    B.forEach(b => b.m.forEach((r, j) => { r.ly = b.y - b.h / 2 + gap * (j + 0.5); }));
    return A;
  }
  // noms au bord droit d'un graphique dessiné : pastille sombre, trait de couleur, petit lien vers la vraie hauteur si elle a été écartée
  // left : posées à partir d'un bord gauche (x de la ligne, sinon x)
  function pills(ctx, rows, x, font, left) {
    ctx.save(); ctx.font = font; ctx.textBaseline = 'middle'; ctx.textAlign = 'left'; ctx.lineWidth = 1;
    rows.forEach(r => {
      const w = Math.ceil(ctx.measureText(r.t).width) + 17, l = left ? (r.x != null ? r.x : x) : x - w, y = Math.round(r.ly);
      if (Math.abs(r.ly - r.y) > 3) { ctx.strokeStyle = r.c; ctx.globalAlpha = 0.7; ctx.beginPath(); ctx.moveTo(left ? l + w + 1 : l - 1, y + 0.5); ctx.lineTo(left ? l + w + 11 : l - 11, Math.round(r.y) + 0.5); ctx.stroke(); ctx.globalAlpha = 1; }
      ctx.fillStyle = r.on ? r.c : 'rgba(23,29,41,.95)'; ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(l, y - 8, w, 17, 4); else ctx.rect(l, y - 8, w, 17); ctx.fill();
      if (!r.on) { ctx.fillStyle = r.c; ctx.fillRect(l + 4, y - 4, 3, 9); }
      ctx.fillStyle = r.on ? (r.ink || '#0a0d14') : '#e8ebf2'; ctx.fillText(r.t, l + (r.on ? 8 : 11), y + 1);
      r.x0 = l; r.w = w;
    });
    ctx.restore();
  }
  const legend = items => `<div class="lg">${items.map(([c, n, dash]) => `<span><i class="${dash ? 'da' : 'li'}" style="${dash ? 'border-color' : 'background'}:${c}"></i>${esc(n)}</span>`).join('')}</div>`;
  // une position entre deux extrêmes, de 0 à 100
  const scale = (p, o = {}) => `<div class="sc${o.cls ? ' ' + o.cls : ''}"><div class="st2"><i style="left:${r1(Math.max(0, Math.min(100, p)))}%"></i></div><div class="sl"><span>${esc(o.left || '')}</span>${o.txt ? `<b>${esc(o.txt)}</b>` : ''}<span>${esc(o.right || '')}</span></div></div>`;
  // deux côtés face à face (achats à gauche, ventes à droite) pour chaque ligne
  function fly(rows, o = {}) {
    const mx = Math.max(1e-12, ...rows.flatMap(r => [r.a, r.b])), w = q => r1(Math.min(100, q / mx * 100));
    return `<div class="fl">${o.left ? `<div class="fh"><span>${esc(o.left)}</span><span>${esc(o.right)}</span></div>` : ''}${rows.map(r => `<div class="fr"><b>${esc(r.ta)}</b><u><i style="width:${w(r.a)}%;background:${o.ca || C.up}"></i></u><span>${esc(r.label)}</span><u><i style="width:${w(r.b)}%;background:${o.cb || C.dn}"></i></u><b>${esc(r.tb)}</b></div>`).join('')}</div>`;
  }
  // nous contre le hasard : bande du hasard (90 % des tirages) et notre point
  function versus(v, lo, hi, mean, o = {}) {
    const f = o.fmt || (q => sgn(q, 2)), a = Math.min(lo, v, 0), b = Math.max(hi, v, 0), pd = (b - a) * 0.12, x = q => r1((q - a + pd) / (b - a + 2 * pd) * 100), out = v > hi || v < lo;
    return `<div class="vs"><div class="vt"><i style="left:${x(lo)}%;width:${r1(x(hi) - x(lo))}%"></i><u style="left:${x(mean)}%"></u><s style="left:${x(0)}%"></s><b style="left:${x(v)}%;background:${v >= hi ? C.up : v <= lo ? C.dn : C.warn}"></b></div>` +
      `<div class="vl2">${Math.abs(x((lo + hi) / 2) - x(v)) < 26 ? '' : `<span style="left:${x((lo + hi) / 2)}%">hasard</span>`}<span class="me" style="left:${Math.max(9, Math.min(91, x(v)))}%">${esc(o.name || 'nous')} ${esc(f(v))}</span></div></div>`;     // les deux noms ne se marchent pas dessus
  }
  // tableau mois × années en couleurs (rouge → gris → vert)
  function months(cells, o = {}) {
    const ys = [...new Set(cells.map(c => c.y))].sort(), M = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'], mx = o.max || Math.max(1, ...cells.map(c => Math.abs(c.v))), by = new Map(cells.map(c => [c.y + '-' + c.m, c])), f = o.fmt || (v => sgn(v, 1));
    const tint = v => { const k = Math.min(1, Math.abs(v) / mx); return `background:color-mix(in srgb, ${v >= 0 ? C.up : C.dn} ${Math.round(14 + k * 66)}%, #1a2130)`; };
    return `<table class="mh"><tr><th></th>${M.map(m => `<th>${m}</th>`).join('')}<th>Année</th></tr>` + ys.map(y => { const row = M.map((_, m) => by.get(y + '-' + m)), t = row.reduce((a, c) => a + (c ? c.v : 0), 0); return `<tr><th>${y}</th>${row.map((c, m) => c ? `<td style="${tint(c.v)}" data-help="${esc(DF.m.format(new Date(Date.UTC(2020, m, 15))) + ' ' + y + ' : ' + f(c.v) + (o.unit || '') + (c.n ? ` · ${c.n} trade${c.n > 1 ? 's' : ''}` : ''))}">${esc(f(c.v))}</td>` : '<td class="no"></td>').join('')}<td class="${t >= 0 ? 'up' : 'dn'}"><b>${esc(f(t))}</b></td></tr>`; }).join('') + '</table>';
  }
  // une annonce économique : jour et heure, nom, attendu et précédent, effet habituel (page Macro et panneau Agenda)
  const imp = n => `<span class="imp i${n}" title="${['', 'Peu d\'effet', 'Effet moyen', 'Gros mouvement possible'][n] || ''}"><i></i><i></i><i></i></span>`;
  const impOf = e => e.impact >= 3 ? 3 : e.impact >= 2 ? 2 : 1;
  function evRow(e, one) {
    const f = e.forecast && e.forecast !== '-' ? `attendu <b>${esc(val(e.forecast))}</b>` : '', q = e.previous && e.previous !== '-' ? `avant ${esc(val(e.previous))}` : '';
    return `<div class="ev"><time><b>${day(e.t, 'dm')}</b>${DF.hm.format(new Date(e.t))}</time><div class="t"><b>${esc(evName(e))}</b><small>${[f, q].filter(Boolean).join(' · ') || 'pas de chiffre attendu'}</small></div><span>${imp(impOf(e))}${one || e.t - Date.now() < 2 * 864e5 ? `<small class="muted">${until(e.t)}</small>` : ''}</span></div>`;
  }
  // ---------- idée de trade : où est le prix entre le stop, l'entrée et l'objectif (à gauche on perd, à droite on gagne, achat comme vente) ----------
  const RES = {tp: ['Objectif atteint', 'up'], tp2: ['Objectif 2 atteint', 'up'], tp1_be: ['Objectif 1, puis entrée', 'up'], stop: ['Stop touché', 'dn'], timeout: ['Durée écoulée', ''], switch: ['Fermée', ''], expired: ['Jamais exécutée', ''], missed: ['Jamais exécutée', ''],
    switch_cancel: ['Annulée', ''], late: ['Partie trop tard', ''], nodata: ['Fin inconnue', ''], expired_active: ['Suivi arrêté', '']};
  const DECIDED = ['tp', 'tp2', 'tp1_be', 'stop', 'timeout', 'switch'];
  const riskOf = t => t.entry && t.stop ? Math.abs(t.entry - t.stop) / t.entry * 100 : null;          // distance du stop, en % du prix d'entrée
  function resultOf(t) {
    const rk = riskOf(t), x = RES[t.result] || ['Terminée', ''], counted = DECIDED.includes(t.result), p = counted && ok(t.r) && rk ? t.r * rk : null;
    return {word: x[0], tone: x[1] || (ok(p) ? (p > 0 ? 'up' : p < 0 ? 'dn' : '') : ''), pct: p, r: counted ? t.r : null, counted};
  }
  function trade(t, px, o = {}) {
    const f = o.fmtP || (v => num(v, 2)), buy = t.side === 'long', tp = t.solo ? t.tp1 : t.tp2 || t.tp1, span = tp - t.stop, side = buy ? 1 : -1;
    const pos = v => Math.max(0, Math.min(100, (v - t.stop) / span * 100)), e = r1(pos(t.entry)), wait = t.status === 'pending', g = ok(px) && !wait ? (px / t.entry - 1) * 100 * side : null;
    const dist = v => pct((v / t.entry - 1) * 100 * side), left = t.until ? t.until - Date.now() : null, two = t.kind === 'swing' && tp !== t.tp1, m = two ? r1(pos(t.tp1)) : 0, half = t.status === 'tp1';   // V72 : deux objectifs
    return `<article class="tr ${buy ? 'long' : 'short'}"><div class="h">${tag(buy ? 'Achat' : 'Vente', buy ? 'up' : 'dn')}<b>${esc(String(t.symbol).replace('USDT', ''))}</b><small class="muted">${wait ? 'ordre à poser, en attente' : ago(t.filledAt || t.created)}</small>${ok(g) ? `<span class="r ${Math.abs(g) < 0.05 ? '' : g >= 0 ? 'up' : 'dn'}">${pct(g)}</span>` : ''}</div>` +
      `<div class="trk"><span class="l" style="left:0;width:${e}%"></span><span class="g" style="left:${e}%;right:0"></span><span class="e" style="left:${e}%"></span>${two ? `<span class="e t" style="left:${m}%"></span>` : ''}${ok(px) ? `<span class="p" style="left:${r1(pos(px))}%" title="prix : ${esc(f(px))}"></span>` : ''}</div>` +
      `<div class="trl"><span style="left:0">${esc(f(t.stop))}<small>stop ${dist(t.stop)}</small></span><span style="left:max(${e}%,92px)">${esc(f(t.entry))}<small>${half ? 'entrée, et stop' : 'entrée'}</small></span>${two ? `<span class="o1${half ? ' ok' : ''}" style="left:${m}%">${esc(f(t.tp1))}<small>${half ? 'touché : moitié sortie' : `objectif 1 ${dist(t.tp1)}`}</small></span>` : ''}<span style="right:0;text-align:right">${esc(f(tp))}<small>objectif ${two ? '2 ' : ''}${dist(tp)}</small></span></div>` +
      `<div class="f">${left != null && !wait ? `<span>${left > 0 ? `sortie au plus tard ${until(t.until)}` : 'durée écoulée'}</span>` : ''}${o.buttons || ''}</div></article>`;
  }
  const point = () => typeof matchMedia !== 'undefined' && matchMedia('(hover: none)').matches ? 'Touche' : 'Survole';
  // V71 : aucune ligne ne commence par « ; », « : », « ? », « ! », « % » ou un guillemet fermant (espace insécable) ; les balises ne sont pas touchées
  const fine = s => String(s).replace(/(<[^>]*>)|« | (?=[;:?!%»])/g, (m, tag) => tag || (m[0] === '«' ? '«\u00a0' : '\u00a0'));
  const help = t => t ? `<button class="q" type="button" data-help="${esc(t)}" aria-label="Explication : ${esc(t)}">?</button>` : '';
  // carte : titre, explication courte (« ? »), contenu, phrase de lecture
  const card = o => fine(`<section class="cd${o.cls ? ' ' + o.cls : ''}"${o.id ? ` id="${o.id}"` : ''}>${o.title ? `<header><h3>${o.title}</h3>${help(o.help)}${o.right ? `<div class="rt">${o.right}</div>` : ''}</header>` : ''}${o.read ? `<p class="rd">${o.read}</p>` : ''}${o.body || ''}${o.foot ? `<footer>${o.foot}</footer>` : ''}</section>`);
  const stat = o => fine(`<${o.href ? `a href="${esc(o.href)}"` : 'div'} class="st${o.tone ? ' ' + o.tone : ''}"${o.help ? ` data-help="${esc(o.help)}"` : ''}><span>${esc(o.label)}</span><b>${o.value}</b>${o.sub ? `<small>${o.sub}</small>` : ''}${o.spark || ''}</${o.href ? 'a' : 'div'}>`);      // V71 : href, la tuile mène à la page qui l'explique
  // V71 : penchant des paris d'options (engine/optview.py, flux) : place sur la jauge, de −100 (baisse) à +100 (hausse), et mots. La case suit toujours le
  // mot écrit dessous (équilibré, légèrement ou nettement, très nettement) ; dans la case, l'aiguille suit le rang dans le passé, ou la taille de l'écart
  const TILT = [[0, 18, 0, 0.5, 0, 0.05], [22, 39, 0.5, 0.8, 0.05, 0.12], [41, 58, 0.8, 0.95, 0.12, 0.25], [62, 98, 0.95, 1, 0.25, 0.5]];
  const lean = (tilt, rank, level) => {
    const [p, q, r0, r1, a0, a1] = TILT[level] || TILT[0], a = Math.abs(tilt), f = ok(rank) && (level || a >= 0.05) ? (rank - r0) / (r1 - r0) : (a - a0) / (a1 - a0);
    return Math.sign(tilt) * (p + (q - p) * Math.max(0, Math.min(1, f)));
  };
  const tiltPos = d => (!d || !d.gross ? null : lean(d.tilt, d.rank, d.level));
  const tiltWord = d => (!d.dir ? 'Équilibré' : ['', 'Légèrement ', 'Nettement ', 'Très nettement '][d.level] + (d.dir > 0 ? 'à la hausse' : 'à la baisse'));
  const tag = (t, tone) => `<span class="tg ${tone || ''}">${tone === 'up' ? '▲ ' : tone === 'dn' ? '▼ ' : ''}${esc(t)}</span>`;
  const state = (k, t) => `<span class="ss ${k}">${icon(k === 'ok' ? 'ok' : k === 'no' ? 'cross' : 'warn', 16)}${esc(t)}</span>`;
  const more = (t, html, open) => `<details class="mo"${open ? ' open' : ''}><summary>${icon('right', 14)}${esc(t)}</summary><div>${html}</div></details>`;
  const pick = (name, items, cur, attr) => `<div class="pk" role="group" aria-label="${esc(name)}">${items.map(([k, l]) => `<button type="button" data-${attr}="${esc(k)}" class="${k === cur ? 'on' : ''}">${esc(l)}</button>`).join('')}</div>`;
  const empty = (t, sub) => `<div class="em">${esc(t)}${sub ? `<small>${esc(sub)}</small>` : ''}</div>`;
  const load = t => `<div class="ld"><i></i>${esc(t || 'Chargement…')}</div>`;

  return {fine, scale, fly, spread, pills, point, touch, C, esc, ok, num, sgn, pct, pc, usd, val, evName, evBrief, evRow, imp, impOf, day, ago, until, DF, icon, ticks, timeTicks, tip, tipRow, slot, paint, swap, spark, gauge, ring, hbars, seg, legend, versus, months, card, stat, lean, tiltPos, tiltWord, tag, state, more, pick, empty, load, help, trade, resultOf, riskOf, DECIDED};
})();
if (typeof module !== 'undefined') module.exports = VIZ;
