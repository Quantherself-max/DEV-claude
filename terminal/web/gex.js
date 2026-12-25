// Vue « Gamma » : ce que les options sur le Bitcoin (Deribit, Bybit, OKX) font au prix. Ceux qui ont vendu les options achètent et vendent du
// Bitcoin pour se couvrir : là où le gamma est positif ils freinent le prix, là où il est négatif ils accélèrent ses mouvements.
// À gauche, le prix à la verticale et une barre par prix d'exercice (bleu à droite : freine ; orange à gauche : accélère), avec les niveaux
// utiles : plafond, plancher, bascule, palier principal, max pain, fourchette attendue sur 24 heures. Survol : le détail. Molette : zoom sur les prix.
// À droite, trois cartes : où est le prix entre plancher et plafond, ce que ces vendeurs devraient faire si le prix bouge, le mouvement
// attendu. Le reste (tous les niveaux, échéance par échéance, bourses, hypothèse) est replié.
// Même calcul que sur le graphique (engine/gamma.py). V71 : par défaut, les positions des vendeurs d'options sont MESURÉES sur tous leurs échanges
// chez Deribit ; la convention habituelle (« les teneurs de marché ont acheté les calls et vendu les puts ») reste au choix, et sert tant que la
// mesure n'est pas prête. Un contexte, pas un signal : l'effet sur le prix n'est pas démontré.
// V40 : créée ; V44 : liquidations et gros ordres des bourses ; V69 : refaite, options seulement (les liquidations par bourse et les gros
// ordres ont rejoint leurs semblables sur la page Quant).
var GEXV = (() => {                                                    // V54.2 : rechargeable (voir app.js, loadMissing)
  'use strict';
  let LT = null, root = null, on = false, timer = null, data = null, err = null, busy = false, hover = null, livePx = null, sig = '', open = false, sideAt = 0;
  const V = VIZ, {C, esc, ok, num, pct, pc, usd} = V, BRAKE = C.acc, PUSH = '#e76624';
  const O = () => LT.st.gexView, fp = v => num(v, 0), now = () => livePx || data.price || data.brief.spot;
  const DAY = new Intl.DateTimeFormat('fr-FR', {timeZone: 'UTC', weekday: 'short', day: '2-digit', month: '2-digit'});
  const SCOPES = [['all', 'Toutes les échéances', 'Niveaux de fond : ils tiennent plusieurs jours'], ['week', '7 jours', 'Seulement les options des 7 prochains jours'], ['front', 'La prochaine', 'Seulement la prochaine échéance : niveaux du jour, plus proches du prix']];
  const LV = {                                                         // nom court, ce que c'est, couleur
    callwall: ['Plafond', 'Le prix qui concentre le plus d\'options d\'achat : résistance probable', C.cyan],
    putwall: ['Plancher', 'Le prix qui concentre le plus d\'options de vente : appui probable', C.cyan],
    flip: ['Bascule', 'Le prix où l\'effet des options s\'inverse', C.warn],
    accel: ['Accélérateur', 'Ici, les vendeurs d\'options suivent le mouvement : une cassure peut aller vite', PUSH],
    absgamma: ['Palier principal', 'Le prix le plus chargé en options', '#9887ef'],
    maxpain: ['Max pain', 'Le prix où le plus d\'options expirent sans valeur. Il n\'attire pas le prix : pile ou face sur 38 échéances de fin 2026', '#9887ef'],
    emup: ['Haut attendu 24 h', 'Le prix finit entre les deux bornes 8 jours sur 10 (mesuré depuis 2021)', '#7c879d'],
    emdn: ['Bas attendu 24 h', 'Le prix finit entre les deux bornes 8 jours sur 10 (mesuré depuis 2021)', '#7c879d'],
    strike: ['Palier', 'Beaucoup d\'options à ce prix', '#5c6880']};
  const MES = {callwall: 'Au-dessus du prix, l\'endroit où les vendeurs d\'options freinent le plus : résistance probable', putwall: 'En dessous du prix, l\'endroit où ils freinent le plus : appui probable'};   // V71 : mesuré, le mur n'est plus « beaucoup de calls » mais « le plus gros frein »
  const say = k => (data && data.brief.measured && MES[k]) || (LV[k] || LV.strike)[1];
  const HELP = 'Une option, c\'est un pari sur le prix. Ceux qui vendent ces paris se couvrent en achetant ou en vendant du Bitcoin. Barres bleues : ils freinent le prix. Barres orange : ils accélèrent ses mouvements. Molette sur le graphique : zoom.';
  const MENU = [['Prix affichés', [5, 10, 15, 25].map(v => ['range:' + v, `± ${v} % autour du prix`])],
    ['Barres', [['bars:net', 'Effet net à chaque prix'], ['bars:split', 'Options d\'achat et de vente séparées']]],
    ['En plus', [['total', 'Courbe de l\'effet total', 'L\'effet qu\'auraient toutes les options si le prix allait à cette hauteur']]],
    ['Qui a vendu quoi ?', [['src:all', 'Positions mesurées', 'Le terminal a lu tous les échanges de chaque option sur Deribit et compté de quel côté était le pressé. Conseillé.'],
      ['src:conv', 'Convention, trois bourses', 'Le calcul le plus répandu : il suppose que les teneurs de marché ont acheté les calls et vendu les puts. Deribit, Bybit et OKX.'], ['src:deribit', 'Convention, Deribit seul', 'La même supposition, avec les seules options de Deribit']]]];
  function menuHtml() {
    const o = O();
    return MENU.map(([h, L]) => `<h5>${h}</h5>` + L.map(([key, lab, title]) => {
      const [k, v] = key.split(':'), act = v ? String(o[k]) === v : !!o[k];
      return `<button type="button" data-gx="${key}" class="${act ? 'on' : ''}" aria-pressed="${act}" title="${esc(title || '')}">${act ? V.icon('check', 15) : v ? '<i class="nochk"></i>' : V.icon('plus', 15)}${lab}</button>`;
    }).join('')).join('');
  }
  function setOpt(key) {
    const [k, v] = key.split(':'), o = O();
    o[k] = v == null ? !o[k] : k === 'range' ? +v : v;
    LT.savePrefs();
    if (k === 'src' || k === 'scope') load(true); else draw();
  }

  function init(lt, host) {
    LT = lt; root = host;
    root.innerHTML = `<div class="vbar"><div class="pk gexsc" role="group" aria-label="Échéances">${SCOPES.map(([k, l, t]) => `<button type="button" data-gx="scope:${k}" title="${esc(t)}">${l}</button>`).join('')}</div>` +
      `<button type="button" class="tbb txt" data-gxmenu title="Choisir ce qui est affiché">${V.icon('market', 17)}<span>Affichage</span></button>` +
      `<div class="lg"><span><i style="background:${BRAKE}"></i>freine le prix</span><span><i style="background:${PUSH}"></i>accélère le prix</span></div><span class="spacer"></span><span class="gexmeta muted small"></span>` +
      `<a class="lk" href="/docs/guide_gamma.pdf" target="_blank" rel="noopener" title="Les options du Bitcoin expliquées en dix pages d\'images">Guide (PDF)</a>${V.help(HELP)}</div>` +
      `<div class="gexmain"><div class="gexchart"><canvas aria-label="Effet des options à chaque prix"></canvas></div><div class="gexside"></div></div>`;
    scopes();
    root.querySelector('.gexsc').addEventListener('click', e => { const b = e.target.closest('[data-gx]'); if (b) { setOpt(b.dataset.gx); scopes(); } });
    root.querySelector('[data-gxmenu]').addEventListener('click', e => LT.popMenu(e.currentTarget, menuHtml(), b => { const el = b.closest('.umenu'); setOpt(b.dataset.gx); el.innerHTML = menuHtml(); return false; }));
    root.addEventListener('toggle', e => { if (e.target.matches && e.target.matches('.gexside>.mo')) { open = e.target.open; V.paint(e.target); } }, true);
    const cv = root.querySelector('canvas');
    cv.addEventListener('mousemove', e => { const r = cv.getBoundingClientRect(); hover = {y: e.clientY - r.top, cx: e.clientX, cy: e.clientY}; draw(); });
    cv.addEventListener('mouseleave', () => { hover = null; V.tip(null); draw(); });
    cv.addEventListener('wheel', e => {
      e.preventDefault();
      const o = O(), S = [3, 5, 7.5, 10, 15, 20, 25];
      let i = S.findIndex(x => x >= o.range); if (i < 0) i = S.length - 1;
      o.range = S[Math.max(0, Math.min(S.length - 1, i + (e.deltaY > 0 ? 1 : -1)))];
      LT.savePrefs(); draw();
    }, {passive: false});
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(() => draw()).observe(root.querySelector('.gexchart'));
  }
  function scopes() { root.querySelectorAll('.gexsc [data-gx]').forEach(b => { const act = b.dataset.gx === 'scope:' + O().scope; b.classList.toggle('on', act); b.setAttribute('aria-pressed', act); }); }

  async function load(force) {
    if (!on || (busy && !force)) return;
    busy = true;
    try {
      const o = O(), r = await LT.api(`/api/gex?scope=${o.scope}&src=${o.src}`);
      if (r.ok) { data = r; err = null; livePx = null; } else err = r.wait ? null : r.why || 'options indisponibles';
      if (r.wait) setTimeout(() => load(false), 4000);                         // V71 : premières secondes du terminal : « Lecture des options… », puis elles s'affichent
    } catch (e) { err = 'terminal injoignable'; } finally { busy = false; }
    render();
  }

  // ---------- le graphique : prix à la verticale, effet de chaque prix d'exercice en barres ----------
  function draw() {
    if (!on || !root) return;
    const cv = root.querySelector('canvas'), box = root.querySelector('.gexchart'), W = box.clientWidth, H = box.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!W || !H) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.width = W + 'px'; cv.style.height = H + 'px'; }
    const x = cv.getContext('2d'), F = Panel.FONT; x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H); x.textBaseline = 'middle';
    if (!data) { x.font = '13px ' + F; x.fillStyle = C.mut; x.textAlign = 'center'; x.fillText(err ? err : 'Lecture des options…', W / 2, H / 2, W - 24); return; }
    const b = data.brief, o = O(), px = now(), split = o.bars === 'split', lo = px * (1 - o.range / 100), hi = px * (1 + o.range / 100);
    const small = W < 520, L = small ? 50 : 62, R = W - (small ? 112 : 168), T = 12, B = H - 44, mid = (L + R) / 2, Y = p => T + (hi - p) / (hi - lo) * (B - T);
    const S = (b.strikes || []).filter(k => k.strike >= lo && k.strike <= hi), mx = Math.max(1, ...S.map(k => (split ? Math.max(Math.abs(k.calls), Math.abs(k.puts)) : Math.abs(k.net)))), X = v => mid + v / mx * (R - mid) * 0.95;
    const hl = (p, a, c, w, d) => { const y = Math.round(Y(p)) + 0.5; x.strokeStyle = c; x.lineWidth = w || 1; x.setLineDash(d || []); x.beginPath(); x.moveTo(a, y); x.lineTo(R, y); x.stroke(); x.setLineDash([]); };
    // fond : où les options freinent, où elles accélèrent ; bande claire : fourchette attendue sur 24 heures
    (b.zones || []).forEach(z => { if (!z.sign || z.hi < lo || z.lo > hi) return; const a = Y(Math.min(hi, z.hi)), c = Y(Math.max(lo, z.lo)); x.fillStyle = z.sign > 0 ? 'rgba(67,134,247,.05)' : 'rgba(231,102,36,.055)'; x.fillRect(L, a, R - L, c - a); });
    const em = b.em && b.em.day;
    if (em) { const a = Y(Math.min(hi, em.up)), c = Y(Math.max(lo, em.down)); if (c > a) { x.fillStyle = 'rgba(148,163,196,.075)'; x.fillRect(L, a, R - L, c - a); } }
    // prix : des chiffres ronds
    const step = [50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000].find(s => (hi - lo) / s <= (B - T) / 34) || 20000;
    x.font = '11.5px ' + F; x.textAlign = 'right';
    for (let p = Math.ceil(lo / step) * step; p <= hi; p += step) { hl(p, L, 'rgba(148,163,196,.07)'); if (Math.abs(Y(p) - Y(px)) > 12) { x.fillStyle = C.mut; x.fillText(fp(p), L - 8, Y(p)); } }
    x.fillStyle = 'rgba(148,163,196,.4)'; x.fillRect(mid - 0.5, T, 1, B - T);
    // barres : arrondies du côté de la valeur
    const gap = S.length > 1 ? Math.min(...S.slice(1).map((k, i) => Math.abs(Y(k.strike) - Y(S[i].strike)))) : 12, th = Math.max(2, Math.min(16, gap - 2, gap * 0.7));
    let hv = null, hd = Math.max(th, gap / 2) + 1;
    if (hover) S.forEach(k => { const d = Math.abs(hover.y - Y(k.strike)); if (d < hd) { hd = d; hv = k; } });
    S.forEach(k => {
      const y = Y(k.strike), r = Math.min(4, th / 2);
      const both = split && k.calls * k.puts > 0;                       // V71 : mesurés, calls et puts peuvent peser du même côté : une demi-barre chacun (calls en haut)
      (split ? [k.calls, k.puts] : [k.net]).forEach((v, i) => {
        if (!v) return;
        const w = Math.max(1, Math.abs(X(v) - mid)), l = v > 0 ? mid : mid - w, t = both ? Math.max(1, th / 2 - 0.5) : th, y0 = both && i ? y + 0.5 : y - th / 2, q = Math.min(r, t / 2);
        x.fillStyle = v > 0 ? BRAKE : PUSH; x.globalAlpha = !hv || hv === k ? 1 : 0.55; x.beginPath();
        if (x.roundRect && w > q) x.roundRect(l, y0, w, t, v > 0 ? [0, q, q, 0] : [q, 0, 0, q]); else x.rect(l, y0, w, t);
        x.fill();
      });
    });
    x.globalAlpha = 1;
    if (o.total) {
      const P = (b.curve || []).filter(([p]) => p >= lo && p <= hi), cm = Math.max(1, ...P.map(([, v]) => Math.abs(v)));
      x.strokeStyle = '#dfe5f1'; x.lineWidth = 1.6; x.beginPath(); P.forEach(([p, v], i) => { const a = mid + v / cm * (R - mid) * 0.9; if (i) x.lineTo(a, Y(p)); else x.moveTo(a, Y(p)); }); x.stroke(); x.lineWidth = 1;
    }
    // niveaux : un trait fin, le nom à droite ; deux niveaux au même prix partagent une étiquette
    const M = new Map();
    (b.levels || []).forEach(k => { if (k.kind === 'strike' || k.price < lo || k.price > hi) return; const q = Math.round(k.price), e = M.get(q); if (e) e.n.push(k); else M.set(q, {p: k.price, n: [k]}); });
    const tags = [...M.values()].map(e => {
      const k = e.n[0], m = LV[k.kind] || LV.strike;
      hl(e.p, L, m[2], k.kind === 'flip' ? 2 : 1.3, k.kind === 'flip' ? null : k.kind.startsWith('em') ? [2, 4] : [7, 4]);
      return {y: Y(e.p), t: `${e.n.map((z, i) => { const s = (LV[z.kind] || LV.strike)[0].replace(small ? 'attendu ' : '\n', ''); return i ? s.toLowerCase() : s; }).join(', ')}${small ? '' : ' ' + fp(e.p)}`, c: m[2]};
    });
    hl(px, L, '#fff', 1.3, [4, 3]);
    x.font = '600 11.5px ' + F; x.fillStyle = '#fff'; x.beginPath(); if (x.roundRect) x.roundRect(1, Y(px) - 9, L - 5, 18, 4); else x.rect(1, Y(px) - 9, L - 5, 18); x.fill();
    x.fillStyle = '#0a0d14'; x.textAlign = 'center'; x.fillText(fp(px), (L - 3) / 2, Y(px) + 0.5);
    // étiquettes à droite des barres, reliées à leur trait
    x.font = '600 11.5px ' + F;
    V.spread(tags, 20, T, B).forEach(r => {
      const l = R + 14, w = Math.min(W - l - 4, x.measureText(r.t).width + 18);
      x.strokeStyle = r.c; x.beginPath(); x.moveTo(R, Math.round(r.y) + 0.5); x.lineTo(l, r.ly); x.stroke();
      x.fillStyle = '#171d29'; x.beginPath(); if (x.roundRect) x.roundRect(l, r.ly - 9, w, 18, 4); else x.rect(l, r.ly - 9, w, 18); x.fill();
      x.fillStyle = r.c; x.fillRect(l + 4, r.ly - 5, 3, 10); x.fillStyle = '#e8ebf2'; x.textAlign = 'left'; x.fillText(r.t, l + 11, r.ly + 0.5, w - 15);
    });
    // échelle du bas : dollars à acheter ou à vendre quand le prix bouge de 1 %
    x.font = '11.5px ' + F; x.fillStyle = C.mut; x.textAlign = 'center';
    [-mx, 0, mx].forEach(v => x.fillText(v ? usd(Math.abs(v)) : '0', X(v), B + 13));
    x.fillStyle = '#aab4c7'; x.textAlign = 'left'; x.fillText('← accélère', L, B + 31); x.textAlign = 'right'; x.fillText('freine →', R, B + 31);
    if (!small) { x.textAlign = 'center'; x.fillStyle = C.mut; x.fillText('pour 1 % de mouvement', mid, B + 31); }
    if (hv && hover) {
      const near = [...M.values()].filter(e => Math.abs(e.p - hv.strike) < 1).flatMap(e => e.n);
      V.tip(`<div class="hd">Prix ${fp(hv.strike)} · ${pct((hv.strike / px - 1) * 100)}</div>${near.map(k => `<div class="nt">${esc(LV[k.kind][0])} : ${esc(say(k.kind).replace(/^./, c => c.toLowerCase()))}</div>`).join('')}` +
        V.tipRow(hv.net >= 0 ? BRAKE : PUSH, hv.net >= 0 ? 'freine' : 'accélère', usd(Math.abs(hv.net))) + [['options d\'achat', hv.calls || 0], ['options de vente', hv.puts || 0]].map(([n, v]) => `<div class="r"><span>${n}${v ? `, ${v > 0 ? 'freinent' : 'accélèrent'}` : ''}</span><b>${usd(Math.abs(v))}</b></div>`).join(''), hover.cx, hover.cy);
    } else if (hover) V.tip(null);
  }

  // ---------- les cartes ----------
  // piste : bleue là où les options freinent, orange là où elles accélèrent ; repères plancher, bascule, plafond ; le prix en blanc
  // V71 : le total vaut pour le prix auquel il a été calculé (g.price, sinon g.spot) ; le prix en direct a pu passer la bascule depuis
  const signOf = (g, px) => { const s = Math.sign(g.total || 0), at = g.price || g.spot || px; return !ok(g.flip) ? [s, s] : at >= g.flip ? [-s, s] : [s, -s]; };          // [en dessous, au-dessus] de la bascule
  const signAt = (b, px) => { const z = (b.zones || []).find(q => px >= q.lo && px < q.hi); return z ? z.sign : b.sign; };
  function domain(L, px) { const A = L.flatMap(g => [g.putWall, g.callWall, g.flip]).concat(px).filter(ok), a = Math.min(...A), b = Math.max(...A), p = (b - a) * 0.08 || px * 0.01; return [a - p, b + p]; }
  function track(g, D, px, tag) {
    const at = p => Math.max(0, Math.min(100, (p - D[0]) / (D[1] - D[0]) * 100)), [lo, hi] = signOf(g, px), f = ok(g.flip) ? at(g.flip) : 0, col = s => (s > 0 ? BRAKE : s < 0 ? PUSH : '#3b465c');
    const mk = (p, k) => (ok(p) ? `<u style="left:${at(p).toFixed(1)}%;background:${LV[k][2]}" title="${LV[k][0]} ${fp(p)}"></u>` : '');
    return `<div class="gk${tag ? '' : ' bare'}">${tag ? `<span class="gp" style="left:${Math.max(12, Math.min(88, at(px))).toFixed(1)}%">prix ${fp(px)}</span>` : ''}<div class="gt"><i style="left:0;width:${f.toFixed(1)}%;background:${col(lo)}"></i><i style="left:${f.toFixed(1)}%;right:0;background:${col(hi)}"></i>` +
      `${mk(g.putWall, 'putwall')}${mk(g.callWall, 'callwall')}${mk(g.flip, 'flip')}<b style="left:${at(px).toFixed(1)}%"></b></div></div>`;
  }
  function regime(b, px) {
    const s = signAt(b, px), T = s > 0 ? ['Les options freinent le prix', 'Les vendeurs d\'options vendent les hausses et achètent les baisses : le prix tend à rester entre ses bornes.'] : s < 0 ? ['Les options accélèrent le prix', 'Les vendeurs d\'options suivent le mouvement : une cassure peut aller plus loin.'] : ['Effet neutre', 'Freins et accélérateurs s\'équilibrent au prix actuel.'];
    const A = (b.accels || []).map(a => a.strike), P = [ok(b.putWall) ? ['putwall', b.putWall] : ['accel', A.find(p => p < px)], ['flip', b.flip], ok(b.callWall) ? ['callwall', b.callWall] : ['accel', A.find(p => p >= px)]]
      .filter(z => ok(z[1])).sort((a, c) => a[1] - c[1]);                 // V71 : pas de plancher (ou de plafond) mesuré de ce côté : on montre l'accélérateur
    return V.card({title: 'En ce moment', cls: s > 0 ? 'tacc' : s < 0 ? 'tmid' : '', right: b.measured ? V.state('ok', 'mesuré') : V.state('mid', 'supposé'),
      help: b.measured ? `Le terminal a lu les échanges de chaque option encore ouverte sur Deribit, avec le côté du pressé : c\'est compté, pas supposé (${pc(b.known * 100)} du total). Un contexte, pas un signal : l'effet sur le prix n'est pas démontré.`
        : 'Supposition habituelle : les teneurs de marché auraient acheté les options d\'achat et vendu les options de vente. Elle peut se tromper ; le terminal passe aux positions mesurées dès qu\'il a lu assez d\'échanges. Un contexte, pas un signal.',
      body: `<div class="hero" style="color:${s > 0 ? C.accT || '#86b3ff' : s < 0 ? '#ff9c66' : ''}">${T[0]}</div><p class="rd">${T[1]}</p>${track(b, domain([b], px), px, true)}` +
        `<div class="sts s3">${P.map(([k, p]) => `<div class="st" data-help="${esc(say(k))}."><span><i class="dot" style="background:${LV[k][2]}"></i>${LV[k][0]}</span><b>${fp(p)}</b><small>${pct((p / px - 1) * 100)}</small></div>`).join('')}</div>`});
  }
  function flows(b) {
    const F = [...(b.flows || [])].sort((a, c) => a.pct - c.pct); if (!F.length) return '';
    const R = [...F].reverse().map(f => [f.pct, f.up]).concat(F.map(f => [-f.pct, f.down])), word = v => (v < 0 ? 'vendent' : 'achètent'), brake = (p, v) => p > 0 === v < 0, m = F.find(f => f.pct === 2) || F[0];
    const say = (p, v) => `${p > 0 ? 'S\'il monte' : 'S\'il baisse'} de ${num(Math.abs(p), Math.abs(p) % 1 ? 1 : 0)} %, ils ${word(v)} ${usd(Math.abs(v))} : ça ${brake(p, v) ? 'freine' : 'accélère'}.`;
    return V.card({title: 'Si le prix bouge', help: 'Bitcoin que les vendeurs d\'options devraient acheter ou vendre pour rester couverts, estimé pour plusieurs mouvements. Vendre dans la hausse ou acheter dans la baisse freine le prix ; l\'inverse l\'accélère.',
      read: `${say(m.pct, m.up)} ${say(-m.pct, m.down)}`,
      body: '<div class="fh gfh"><span>ils vendent</span><span>ils achètent</span></div>' + V.hbars(R.map(([p, v]) => ({label: `${p > 0 ? '+' : '−'}${num(Math.abs(p), Math.abs(p) % 1 ? 1 : 0)} %`, v, color: brake(p, v) ? BRAKE : PUSH, txt: usd(Math.abs(v))})), {div: true, cls: 'slim gfl'})});
  }
  function moves(b, px) {
    const e = b.em || {}, d = data.dvol, W = [['24 heures', e.day], ['7 jours', e.week]].filter(z => z[1]), mx = Math.max(...W.map(z => z[1].pct), 1) * 1.04;
    if (!W.length) return '';
    return V.card({title: 'Mouvement attendu', help: 'Fourchette que le prix des options anticipe. Mesuré depuis 2021 : le prix finit dedans 80 fois sur 100 à un jour, 78 fois à sept jours.',
      body: W.map(([n, z]) => { const w = z.pct / mx * 50; return `<div class="rg"><div class="rh"><span>${n}</span><b>± ${num(z.pct, 1)} %</b></div><div class="rb"><i style="left:${(50 - w).toFixed(1)}%;width:${(2 * w).toFixed(1)}%"></i><s></s></div><div class="rl" style="padding:0 ${(50 - w).toFixed(1)}%"><span>${fp(z.down)}</span><span>${fp(z.up)}</span></div></div>`; }).join('') +
        (d && ok(d.rank) ? `<div class="qh">Nervosité, sur 14 jours ${V.help('DVOL : la volatilité à 30 jours que paient les options sur Deribit, comparée à ses 14 derniers jours.')}</div>${V.scale(d.rank * 100, {left: 'calme', right: 'nerveux', txt: `DVOL ${num(d.value, 0)}`})}` : '')});
  }
  function details(b, px) {
    const K = (b.levels || []).filter(k => k.kind !== 'strike' || (k.vwap && k.vwap.length)), row = k => `<div class="gl" title="${esc(say(k.kind))}"><i class="dot" style="background:${(LV[k.kind] || LV.strike)[2]}"></i><span>${(LV[k.kind] || LV.strike)[0]}${k.vwap && k.vwap.length ? `<small>≈ ${esc(k.vwap.map(v => v.name).join(', '))}</small>` : ''}</span><b>${fp(k.price)}</b><em>${pct((k.price / px - 1) * 100)}</em></div>`;
    const A = K.slice().sort((a, c) => c.price - a.price), out = [];
    out.push(V.card({title: 'Tous les niveaux', body: `<div class="gls">${A.filter(k => k.price > px).map(row).join('')}<div class="lvp">${fp(px)}<span>prix</span></div>${A.filter(k => k.price <= px).map(row).join('')}</div>`}));
    const G = SCOPES.map(([k, l]) => [k, l, (data.compare || {})[k]]).filter(z => z[2]);
    if (G.length) { const D = domain(G.map(z => z[2]), px); out.push(V.card({title: 'Selon l\'échéance', help: 'Mêmes repères : plancher et plafond en bleu ciel, bascule en jaune, prix en blanc.', body: G.map(([k, l, g]) => `<div class="gr1${k === b.scope ? ' on' : ''}"><span>${l}</span>${track(g, D, px)}</div>`).join('')})); }
    const E = data.expiries || [];
    if (E.length) out.push(V.card({title: 'Options ouvertes par échéance', help: 'Max pain : le prix où le plus d\'options de cette échéance expireraient sans valeur. Les échéances tombent à 8 h UTC.', body: V.hbars(E.map(e => ({label: DAY.format(new Date(e.expiry)), sub: `max pain ${fp(e.maxPain)}`, v: e.oiUsd, color: '#9887ef', txt: usd(e.oiUsd), help: ok(e.putCall) ? `${num(e.putCall, 2)} option de vente pour une option d'achat${e.putCall > 1.15 ? ' : surtout des protections' : e.putCall < 0.85 ? ' : surtout des paris sur la hausse' : ''}` : ''})), {cls: 'slim'})}));
    if ((b.sources || []).length) out.push(V.card({title: 'Bourses lues', body: V.seg(b.sources.map((s, i) => ({label: s.ex, v: s.share, color: ['#338ced', '#e76624', '#00a888'][i] || C.mut, txt: pc(s.share * 100)}))) + (b.othersError ? `<p class="dn small">${esc(b.othersError)}</p>` : ''), foot: b.measured ? 'Deribit est lu échange par échange : c\'est là que se traite l\'essentiel des options des bourses crypto. Bybit et OKX ne comptent que dans le calcul habituel.' : 'Le CME n\'est pas lu. Les options de l\'ETF de BlackRock sont sur la page Options, onglet Niveaux.'}));
    return '<a class="lk gxl" href="#/options/niveaux">Niveaux date par date, sur la page Options →</a>' + V.more('Plus de détails', out.join(''), open);
  }
  function side() {
    const el = root.querySelector('.gexside'); sideAt = Date.now();
    if (!data) { const h = V.card({title: 'En ce moment', body: err ? V.empty('Options indisponibles', err) : V.load('Lecture des options…')}); if (h !== sig) { sig = h; el.innerHTML = h; } return; }
    let h; const b = data.brief, px = now();
    try { h = regime(b, px) + flows(b) + moves(b, px) + details(b, px); } catch (e) { LT.showErr(e, 'vue Gamma'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    if (h !== sig) { const y = el.scrollTop; sig = h; el.innerHTML = h; el.scrollTop = y; }
  }
  function render() {
    if (!on || !root) return;
    draw(); side();
    const b = data && data.brief, age = b && b.t ? Math.max(0, Math.round((LT.serverNow() - b.t) / 60000)) : null;
    root.querySelector('.gexmeta').textContent = [age != null ? (age < 1 ? 'options lues à l\'instant' : `options lues il y a ${age} min`) : '', b && b.measured ? `positions connues à ${pc(b.known * 100)}` : b && data.options && O().src === 'all' ? 'positions en cours de lecture' : '', b && b.stale ? 'lecture ancienne' : '', data && err ? err : ''].filter(Boolean).join(' · ');
  }

  function show() {
    const was = on; on = true; scopes(); render();
    if (!was) { load(true); clearInterval(timer); timer = setInterval(() => load(false), 20000); }
    setTimeout(draw, 120);
  }
  function hide() { if (on) V.tip(null); on = false; hover = null; clearInterval(timer); timer = null; }
  let lastTick = 0;
  function onTick(price, sym) {                                       // prix en direct du BTC : la ligne du prix suit ; les cartes toutes les 5 secondes
    if (!on || !data || sym !== 'BTCUSDT' || !(price > 0)) return;
    livePx = price;
    const t = Date.now();
    if (t - lastTick < 700) return;
    lastTick = t; draw(); if (t - sideAt > 5000) side();
  }
  return {init, show, hide, onTick, redraw: draw, active: () => on, _: {track, domain, flows, signOf, signAt, set: (lt, d) => { LT = lt; data = d; }}};
})();
