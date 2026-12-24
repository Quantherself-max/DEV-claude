// Panneaux graphiques (V4) : un meme jeu de bougies, trois lectures.
//   main : confluences (mode Essentiel / Confluences / Tous), poches, zones
//   liq  : carte de chaleur des poches de liquidation, balayages, vraies liquidations, profil
//   vp   : VWAP jour / semaine / mois / annee (+ bandes), VWAP ancrees, volume profiles (TF et plage visible)
// Les panneaux partagent l'etat de app.js (window.LT.st) et sont synchronises (zoom, defilement, croix).
// V53 : les sous-fenêtres du graphique principal (intérêt ouvert, delta et CVD, funding, flux par taille) ont chacune leur graphique sous
// les bougies (panes.js) ; l'échelle des prix se manie librement ; boutons de navigation en bas du graphique.
// V24.1 : couche SOUS les bougies (primitive de Lightweight Charts) : les bulles des gros ordres sont dessinees derriere les bougies,
// qui restent toujours entieres et lisibles par-dessus. Ancrees en temps et en prix : elles suivent le defilement et le zoom.
class FlowUnder {
  constructor() {
    this.items = []; this.sig = ''; this.req = null; this.chart = null; this.series = null;
    this.view = {zOrder: () => 'bottom', renderer: () => ({draw: target => this.draw(target)})};
  }
  attached(p) { this.chart = p.chart; this.series = p.series; this.req = p.requestUpdate; }
  detached() { this.req = null; this.chart = null; }
  updateAllViews() {}
  paneViews() { return [this.view]; }
  set(items) {
    const sig = items.map(b => `${b.time}|${b.price.toFixed(6)}|${b.r.toFixed(1)}|${b.dx.toFixed(1)}|${b.fa}`).join(';');
    if (sig === this.sig) return;
    this.sig = sig; this.items = items;
    if (this.req) this.req();
  }
  draw(target) {
    if (!this.items.length || !this.chart || !this.series) return;
    target.useMediaCoordinateSpace(({context: ctx}) => {
      const ts = this.chart.timeScale(), rgba = LT.rgba;
      for (const b of this.items) {
        const xc = ts.timeToCoordinate(b.time), y = this.series.priceToCoordinate(b.price);
        if (xc == null || y == null) continue;
        ctx.beginPath(); ctx.arc(xc + b.dx, y, b.r, 0, Math.PI * 2);
        ctx.fillStyle = rgba(b.c, b.fa); ctx.fill();
        ctx.lineWidth = b.lw; ctx.strokeStyle = rgba(b.c, b.sa); ctx.stroke();
      }
    });
  }
}

class Panel {
  constructor(host, kind) {
    this.host = host; this.kind = kind;
    const T = {main: 'Graphique', liq: 'Liquidité', vp: 'VWAP et profils de volume'}[kind];
    host.classList.add('panel', 'k-' + kind);
    host.innerHTML = `<div class="phead"><span class="ptitle">${T}</span><span class="ptools">${Panel.tools(kind)}</span>` +
      `<button class="pmax" title="Agrandir / revenir à la mise en page">⤢</button></div>` +
      `<div class="pbody"><canvas class="heat"></canvas><div class="chart"></div><canvas class="ov"></canvas><div class="ptag" hidden></div><div class="cdwn" hidden title="Temps restant avant la clôture de la bougie en cours"></div><div class="tip" hidden></div>` +
      (kind === 'main' ? '<div class="legend" hidden></div>' + Panel.NAV : '') + '</div>';
    this.body = host.querySelector('.pbody');
    this.heatCv = host.querySelector('.heat'); this.hctx = this.heatCv.getContext('2d');
    this.ov = host.querySelector('.ov'); this.ctx = this.ov.getContext('2d');
    this.tipEl = host.querySelector('.tip');
    this.cd = host.querySelector('.cdwn'); this.cdKey = ''; this.ptag = host.querySelector('.ptag');
    this.lines = []; this.layers = {}; this.sig = ''; this.n = 0; this.lastBar = 0; this.key = null; this.stamp = '';
    this.chart = LightweightCharts.createChart(host.querySelector('.chart'), {
      autoSize: true,
      layout: {background: {type: 'solid', color: 'rgba(0,0,0,0)'}, textColor: '#b2b5be', fontSize: 12},
      grid: {vertLines: {color: 'rgba(40,46,64,.35)'}, horzLines: {color: 'rgba(40,46,64,.35)'}},
      rightPriceScale: {borderColor: '#2a2e39', scaleMargins: {top: 0.08, bottom: 0.08}},
      timeScale: {borderColor: '#2a2e39', timeVisible: true, secondsVisible: false, rightOffset: 16, minBarSpacing: Panel.MIN_BAR},
      crosshair: {mode: LightweightCharts.CrosshairMode.Normal},
      localization: Panel.LOCAL,
    });
    this.series = this.chart.addCandlestickSeries({upColor: '#14b39c', downColor: '#f2415a', borderVisible: false,
      wickUpColor: '#14b39c', wickDownColor: '#f2415a', priceLineColor: '',
      autoscaleInfoProvider: o => this.autoscale(o)});
    if (kind === 'main' && this.series.attachPrimitive) { this.under = new FlowUnder(); this.series.attachPrimitive(this.under); }
    if (kind === 'main' && typeof PaneStack !== 'undefined' && !/[?&]secours\b/.test(location.search)) {   // V53 : fenêtres sous les bougies
      try { this.stack = new PaneStack(this); } catch (e) { this.stack = null; setTimeout(() => LT.showErr && LT.showErr(e, 'fenêtres sous le graphique'), 0); }
    }
    if (kind === 'main') this.chart.subscribeCrosshairMove(p => {          // V30 : valeurs des sous-fenêtres à l'heure pointée
      const tt = p && p.time != null ? p.time : null;
      if (tt !== this.crossT) { this.crossT = tt; if (this.panes().length) this.sig = ''; }
    });
    this.applyTheme();
    if (kind === 'main' && typeof Dessins !== 'undefined') {                // V58 : outils de dessin (dessins.js)
      try { this.tr = new Dessins(this); } catch (e) { this.tr = null; setTimeout(() => LT.showErr && LT.showErr(e, 'outils de dessin'), 0); }
    }
    this.chart.subscribeClick(p => this.onClick(p));
    this.body.addEventListener('mousemove', ev => this.onMove(ev));
    this.body.addEventListener('mouseleave', () => { this.tipEl.hidden = true; });
    host.querySelector('.pmax').onclick = () => LT.maximize(kind);
    const nav = host.querySelector('.pnav');
    if (nav) nav.addEventListener('click', ev => { const b = ev.target.closest('[data-nav]'); if (b) this.nav(b.dataset.nav); });
    host.querySelector('.ptools').addEventListener('click', ev => this.onTool(ev));
    host.querySelector('.ptools').addEventListener('change', ev => this.onTool(ev));
    this.syncTools();
  }

  // ---------- styles (V15) : « nuit » (fond noir, bougies bleues / blanches, chiffres a chasse fixe) ou « classique » ----------
  // V55 : dates de la croix en français (heure UTC, comme les graduations du temps)
  static get LOCAL() {
    return {locale: 'fr-FR', timeFormatter: t => typeof t === 'number' ? new Date(t * 1000).toLocaleString('fr-FR', {timeZone: 'UTC', weekday: 'short', day: '2-digit', month: 'short', year: '2-digit', hour: '2-digit', minute: '2-digit'}) + ' UTC' : String(t)};
  }
  static get MIN_BAR() { return 0.03; }                                   // V70 : largeur minimale d'une bougie (pixels) : seize ans de bitcoin tiennent sur un écran
  static FONT = 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
  static TH = {
    nuit: {bg: '#0b0e15', text: '#8b95a9', fontSize: 11.5, font: Panel.FONT, grid: 'rgba(148,163,196,0.055)',          // V69 : fond de la page, police unique, bleu plus vif
      border: '#1c2433', up: '#4f93ff', down: '#e3e7f0', ownTag: true, price: '#4f93ff', priceText: '#ffffff', cd: '#171d29', cdText: '#aab4c7',
      cross: '#6b7690', crossLabel: '#2c3547', vwap: '#8fb2ff', band: 'rgba(110,160,255,0.34)', vpGrey: [84, 92, 112], vpVA: [112, 124, 152], vpPoc: [236, 240, 250],
      vpBuy: [79, 147, 255], vpSell: [236, 240, 250], label: '#97a2b8', domBg: 'rgba(8,10,16,0.12)',
      vpW: [86, 102, 138], vpWVA: [112, 132, 178], vpM: [134, 112, 88], vpMVA: [170, 142, 108],
      vpX: {Q: [[76, 122, 112], [100, 160, 146]], PM: [[108, 94, 78], [138, 120, 98]], Y: [[112, 92, 146], [146, 120, 188]], PY: [[92, 84, 116], [120, 108, 148]], A: [[122, 120, 74], [160, 158, 98]]},
      spFill: 'rgba(170,170,170,0.12)', spLine: 'rgba(190,190,190,0.30)', poor: 'rgba(255,179,0,0.75)'},
    classique: {bg: '#0b0e15', text: '#8b95a9', fontSize: 11.5, font: Panel.FONT,
      grid: 'rgba(148,163,196,0.055)', border: '#1c2433', up: '#14b39c', down: '#f2415a', ownTag: false, price: '#4c8dff', priceText: '#ffffff', cd: null, cdText: '#ffffff',
      cross: '#6b7690', crossLabel: '#2c3547', vwap: '#FFB300', band: 'rgba(255,179,0,0.4)', vpGrey: [90, 98, 120], vpVA: [112, 126, 160], vpPoc: [255, 179, 0],
      vpBuy: [20, 179, 156], vpSell: [242, 65, 90], label: '#a8acb8', domBg: 'rgba(11,14,17,0.14)',
      vpW: [70, 110, 170], vpWVA: [96, 140, 205], vpM: [150, 118, 80], vpMVA: [190, 150, 100],
      vpX: {Q: [[60, 130, 118], [84, 168, 152]], PM: [[120, 100, 76], [156, 130, 98]], Y: [[120, 90, 170], [156, 120, 214]], PY: [[100, 86, 130], [132, 114, 170]], A: [[140, 136, 70], [180, 176, 92]]},
      spFill: 'rgba(160,165,180,0.13)', spLine: 'rgba(180,184,196,0.35)', poor: 'rgba(255,179,0,0.8)'},
  };
  th() { return Panel.TH[LT.st.theme] || Panel.TH.nuit; }
  applyTheme() {
    const t = this.th();
    this.chart.applyOptions({layout: {background: {type: 'solid', color: 'rgba(0,0,0,0)'}, textColor: t.text, fontFamily: t.font, fontSize: t.fontSize},
      grid: {vertLines: {color: t.grid}, horzLines: {color: t.grid}}, rightPriceScale: {borderColor: t.border}, timeScale: {borderColor: t.border},
      crosshair: {vertLine: {color: t.cross, labelBackgroundColor: t.crossLabel}, horzLine: {color: t.cross, labelBackgroundColor: t.crossLabel}}});
    this.paintType();                                                      // V69 : couleurs des bougies, selon le type de graphique
    this.host.classList.toggle('th-nuit', LT.st.theme === 'nuit');
    this.body.style.background = t.bg === 'rgba(0,0,0,0)' ? '' : t.bg;          // V28 : fond sous la heatmap du carnet
    if (this.vol) this.vol.applyOptions({priceLineVisible: false});
    for (const k in this.layers) { this.chart.removeSeries(this.layers[k].s); delete this.layers[k]; }
    if (this.stack) { this.stack.applyTheme(); this.indKey = ''; }
    this.cdKey = ''; this.stamp = ''; this.sig = '';
  }
  // largeurs (pixels) du profil de la seance et du carnet, colles a droite du graphique principal
  static DOMW = 318;
  // V50 : du bord de l'échelle vers la gauche, du plus court au plus long (jour, semaine, mois, trimestre, mois précédent, année, année
  // précédente, tout l'historique). Les cinq derniers viennent de /api/profiles (longKinds).
  static PROF_EL = {D: 'sess', W: 'sessW', M: 'sessM', Q: 'sessQ', PM: 'sessPM', Y: 'sessY', PY: 'sessPY', A: 'sessA'};
  static PROF_NAME = {D: 'jour', W: 'semaine', M: 'mois', Q: 'trimestre', PM: 'mois préc.', Y: 'année', PY: 'année préc.', A: 'historique'};
  static PROF_SHORT = {D: 'jour', W: 'sem.', M: 'mois', Q: 'trim.', PM: 'mois-1', Y: 'an', PY: 'an-1', A: 'tout'};
  // V67 : profils du comptant (ambre) : en remplacement des profils du perpétuel (« comptant ») ou en contour sur eux (« les deux »)
  static SPOT_PAL = {g: [150, 112, 52], gva: [205, 150, 62], poc: [255, 190, 80]};
  static spotProf() { const P = LT.st.sprof; return P && P.symbol === LT.st.symbol && P.ready ? P : null; }
  static vpMkt(o) { return o && ['spot', 'both'].includes(o.vpMkt) ? o.vpMkt : 'perp'; }
  static profKinds(o) { return ['D', 'W', 'M', 'Q', 'PM', 'Y', 'PY', 'A'].filter(k => o && o[Panel.PROF_EL[k]]); }
  static longKinds(o) { return Panel.profKinds(o).filter(k => !['D', 'W', 'M'].includes(k)); }
  static deltaMode(o) { return o && ['side', 'in', 'off'].includes(o.vpDelta) ? o.vpDelta : 'side'; }
  static get FUND_UP() { return '#14b39c'; }         // V35 : funding positif (les acheteurs paient) / négatif (les vendeurs paient)
  static get FUND_DN() { return '#f2415a'; }
  // V35 : texte de la sous-fenêtre funding pour la bougie idx : taux, équivalent annuel, moyenne 7 jours, prochain versement
  static fundText(I, idx, mode) {
    const F = I.funding || [], v = F[idx], an = mode === 'an' || mode === true, f = (x, d) => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(d).replace('.', ',') + ' %';
    if (I.fundErr && !F.some(x => x != null)) return 'Funding · historique Binance injoignable pour l\'instant';
    if (v == null) return 'Funding · pas de versement pour cette bougie';
    const est = I.fundEst != null && idx >= I.fundEst, out = [];
    if (mode === 'cum') {                                                 // V37 : cumulé depuis le début du graphique
      const c = (I.fundCum || [])[idx];
      out.push(c == null ? 'Funding cumulé · -' : `Funding cumulé ${f(c, 3)} : ${c >= 0 ? 'un acheteur a payé, un vendeur a reçu' : 'un vendeur a payé, un acheteur a reçu'} cette part de sa position`);
      out.push(`bougie ${f(v, 4)} / 8 h`);
    } else out.push(an ? `Funding ${f(v * 1095, 1)} par an (${f(v, 4)} / 8 h)` : `Funding ${f(v, 4)} / 8 h (${f(v * 1095, 1)} par an)`);
    out.push(v >= 0.03 ? 'acheteurs à levier nombreux : ils paient cher' : v <= -0.01 ? 'vendeurs à levier nombreux : ils paient' : v < 0 ? 'les vendeurs paient' : 'neutre');
    if (est && I.fundNext) {
      const left = Math.max(0, I.fundNext - LT.serverNow()), hh = Math.floor(left / 3.6e6), mm = Math.floor(left % 3.6e6 / 6e4);
      out.push(`estimation en cours, versement dans ${hh} h ${String(mm).padStart(2, '0')}` + (I.fundHours && I.fundHours !== 8 ? ` (période de ${I.fundHours} h)` : ''));
    } else if (est) out.push('estimation en cours');
    if (I.fundAvg7 != null) out.push(`moyenne 7 j ${f(I.fundAvg7, 4)}`);
    return out.join(' · ');
  }
  // V37 : funding de toutes les bourses pondéré par l'intérêt ouvert, et la lecture des positions confirmée par le funding
  static fundAggText(I) {
    const g = I.fundAgg, f = x => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(4).replace('.', ',') + ' %', out = [];
    if (g && g.n > 1) out.push(`${g.n} bourses pondérées par l'intérêt ouvert ${f(g.rate8h)} / 8 h (` + g.rows.map(r => `${r.ex} ${Math.round(r.share * 100)} %`).join(', ') + ')');
    if (I.posNote) out.push({txt: I.posNote, col: '#f5c26b'});
    return out.length ? out : null;
  }
  static tpoKinds(o) { return ['M', 'W', 'D', '4h', '1h'].filter(k => o && o[{M: 'tpoM', W: 'tpoW', D: 'tpoD', '4h': 'tpo4', '1h': 'tpo1'}[k]]); }
  // V17 : profils de volume colles a droite, une colonne par periode (jour au bord de l'echelle, puis semaine, puis mois)
  // V50 : `delta` = « side » : colonne delta EN FACE du profil (à sa gauche) : à chaque prix, acheteurs agressifs moins vendeurs
  // agressifs ; barre à droite de l'axe = les acheteurs dominent, à gauche = les vendeurs ; « in » : surplus en bout de barre (V17) ;
  // « off » : profil seul. `Wd` : largeur de la colonne delta.
  // V70 : lignes trop fines pour l'écran regroupées jusqu'à 3 pixels de haut : la forme reste nette quand on dézoome, les détails reviennent
  // quand on zoome. Lignes égales en dollars : regroupées sur des prix ronds.
  static thickRows(s, series, h) {
    const R = s.rows, n = R.length, top = s.ratio ? lo => lo * s.ratio : lo => lo + s.step;
    if (n < 40) return s;
    const pm = series.coordinateToPrice(h / 2), i = Math.max(0, Math.min(n - 1, pm > 0 ? R.findIndex(r => top(r[0]) > pm) : n >> 1)), y0 = series.priceToCoordinate(R[i][0]), y1 = series.priceToCoordinate(top(R[i][0]));
    const px = y0 != null && y1 != null ? y0 - y1 : 3, k = (s.ratio ? [1, 2, 3, 4, 5, 6, 8, 10, 14, 20, 30, 50, 100] : [1, 2, 4, 5, 10, 20, 40, 50, 100]).find(q => q * px >= 2.8) || 100;
    if (k === 1) return s;
    if (s.thick && s.thick.k === k) return s.thick;
    const rows = [];
    let g0 = null, known = 0;
    R.forEach(([lo, v, b], j) => {
      const g = Math.floor((s.ratio ? j : Math.round(lo / s.step)) / k);
      if (g !== g0) { g0 = g; known = 0; rows.push([s.ratio ? lo : g * k * s.step, 0, null]); }
      const q = rows[rows.length - 1];
      q[1] += v; if (b != null) { q[2] = (q[2] || 0) + b; known += v; q[3] = known; }
    });
    rows.forEach(q => { if (q[2] != null) q[2] = q[3] > 0.25 * q[1] ? q[2] / q[3] * q[1] : null; q.length = 3; });
    return s.thick = {...s, k, rows, step: s.step ? s.step * k : s.step, ratio: s.ratio ? Math.pow(s.ratio, k) : s.ratio, thick: null};
  }
  // texte sur un fond sombre : lisible par-dessus les barres d'un profil
  static inkText(ctx, txt, x, y, col) {
    const w = ctx.measureText(txt).width;
    ctx.fillStyle = 'rgba(11,14,20,.78)'; ctx.fillRect(x - 2, y - 11, w + 4, 12); ctx.fillStyle = col; ctx.fillText(txt, x, y);
  }
  static drawProfiles(ctx, series, profs, kinds, x1, W, h, t, small = false, delta = 'in', Wd = 0, ext = null) {
    const rgba = LT.rgba, NAME = Panel.PROF_NAME, cols = [];
    const side = delta === 'side' && Wd > 6;
    let x = x1;
    kinds.forEach(k => {
      const s0 = profs && profs[k];
      if (!s0 || !s0.rows || !s0.rows.length) return;
      const s = k === 'D' ? s0 : Panel.thickRows(s0, series, h), X = (t.vpX || {})[k];
      const SP = ext && ext.spot && ext.spot[k] ? Panel.SPOT_PAL : null;    // V67 : colonne du comptant
      const g = SP ? SP.g : k === 'D' ? t.vpGrey : k === 'W' ? t.vpW : k === 'M' ? t.vpM : X ? X[0] : t.vpM;
      const gva = SP ? SP.gva : k === 'D' ? t.vpVA : k === 'W' ? t.vpWVA : k === 'M' ? t.vpMVA : X ? X[1] : t.vpMVA;
      // V50 : échelle des lignes VISIBLES (un profil d'un an ou de tout l'historique reste lisible quand on zoome sur quelques lignes)
      const top = s.ratio ? lo => lo * s.ratio : lo => lo + s.step;        // V70 : lignes égales en dollars, ou en pourcentage (échelle logarithmique)
      const vis = s.rows.filter(([lo]) => { const yt = series.priceToCoordinate(top(lo)), yb = series.priceToCoordinate(lo); return yt != null && yb != null && yb >= 0 && yt <= h; });
      const base = vis.length ? vis : s.rows, len = {};
      const mx = Math.max(...base.map(r => r[1])) || 1;
      const hasB = s.rows.some(r => r[2] != null);
      const mxD = hasB ? Math.max(...base.map(r => r[2] == null ? 0 : Math.abs(2 * r[2] - r[1]))) || 1 : 1;
      ctx.font = `500 9px ${t.font}`;
      const nm0 = ctx.measureText(NAME[k]).width <= W - 2 ? NAME[k] : Panel.PROF_SHORT[k], nm = SP ? nm0 + ' · cpt' : nm0;
      const sl = x - W - 4 - Wd, xc = sl + Wd / 2;                       // colonne delta : bord gauche, axe
      let yTop = null, yBot = null;
      s.rows.forEach(([lo, v, b]) => {
        const up = top(lo), yt = series.priceToCoordinate(up), yb = series.priceToCoordinate(lo);
        if (yt == null || yb == null || yb < 0 || yt > h) return;
        const hh = Math.max(1, yb - yt - (yb - yt > 3 ? 1 : 0)), l = v / mx * W, mid = (lo + up) / 2;
        const poc = s.poc >= lo && s.poc < up || !!s.pocZone && mid >= s.pocZone[0] && mid < s.pocZone[1], inVA = mid >= s.val && mid <= s.vah;
        len[lo] = l;
        ctx.fillStyle = rgba(poc ? (SP ? SP.poc : t.vpPoc) : inVA ? gva : g, poc ? 0.9 : inVA ? 0.8 : 0.55);
        ctx.fillRect(x - l, yt, l, hh);
        if (b == null || v <= 0) return;
        const dv = 2 * b - v;
        if (side) {
          yTop = yTop == null ? Math.max(0, yt) : Math.min(yTop, Math.max(0, yt)); yBot = Math.max(yBot == null ? 0 : yBot, Math.min(h, yb));
          const dl = Math.abs(dv) / mxD * (Wd / 2 - 1);
          if (dl >= 0.5) { ctx.fillStyle = rgba(dv >= 0 ? t.vpBuy : t.vpSell, dv >= 0 ? 0.9 : 0.8); ctx.fillRect(dv >= 0 ? xc : xc - dl, yt, Math.max(1, dl), hh); }
        } else if (delta === 'in') {
          const dl = Math.abs(dv) / mx * W;
          if (dl >= 1) { ctx.fillStyle = rgba(dv >= 0 ? t.vpBuy : t.vpSell, 0.95); ctx.fillRect(x - l, yt, dl, hh); }
        }
      });
      const O = ext && ext.outline && ext.outline[k];                     // V67 : « les deux » : profil du comptant en contour ambre
      if (O && O.rows && O.rows.length) {
        const visO = O.rows.filter(([lo]) => { const yt = series.priceToCoordinate(lo + O.step), yb = series.priceToCoordinate(lo); return yt != null && yb != null && yb >= 0 && yt <= h; });
        const mxO = Math.max(...(visO.length ? visO : O.rows).map(r => r[1])) || 1;
        ctx.strokeStyle = 'rgba(245,170,60,0.95)'; ctx.lineWidth = 1.2; ctx.beginPath();
        let started = false;
        O.rows.forEach(([lo, v]) => {
          const yt = series.priceToCoordinate(lo + O.step), yb = series.priceToCoordinate(lo);
          if (yt == null || yb == null || yb < 0 || yt > h) return;
          const xx = x - Math.min(1, v / mxO) * W;
          if (!started) { ctx.moveTo(xx, yb); started = true; } else ctx.lineTo(xx, yb);
          ctx.lineTo(xx, yt);
        });
        ctx.stroke();
        const yp = O.poc != null ? series.priceToCoordinate(O.poc) : null;
        if (yp != null && yp > 8 && yp < h - 30) {
          ctx.fillStyle = 'rgba(245,170,60,0.95)'; ctx.beginPath(); ctx.moveTo(x - W - 7, yp - 4); ctx.lineTo(x - W - 1, yp); ctx.lineTo(x - W - 7, yp + 4); ctx.fill();
        }
      }
      if (side && hasB && yTop != null) {                               // axe du delta et total de la période
        ctx.strokeStyle = 'rgba(150,150,150,.35)'; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(Math.round(xc) + 0.5, yTop); ctx.lineTo(Math.round(xc) + 0.5, yBot); ctx.stroke();
      }
      if (k !== 'D') {                                        // semaine, mois et plus longs : POC nomme, VAH et VAL en pointilles sur leur colonne
        ctx.font = `500 9px ${t.font}`; ctx.textAlign = 'left'; ctx.textBaseline = 'bottom';
        [[s.poc, true], [s.vah, false], [s.val, false]].forEach(([px, strong]) => {
          const y = series.priceToCoordinate(px); if (y == null || y < 8 || y > h - 30) return;
          ctx.strokeStyle = strong ? 'rgba(236,236,236,.75)' : rgba(gva, 0.8); ctx.lineWidth = 1; ctx.setLineDash(strong ? [] : [3, 3]);
          ctx.beginPath(); ctx.moveTo(x - W, Math.round(y) + 0.5); ctx.lineTo(x, Math.round(y) + 0.5); ctx.stroke(); ctx.setLineDash([]);
          if (strong) Panel.inkText(ctx, W >= 60 ? 'POC ' + nm : 'POC', x - W + 2, y - 2, t.label);
        });
      }
      // V19 : noeuds de volume sur le bord gauche de la colonne (bleu = HVN, zone d'acceptation ; violet = LVN, zone de rejet) et titre
      const edge = side ? sl : x - W, said = [];                          // V70 : une étiquette de nœud ne recouvre jamais la précédente
      ctx.font = `500 9px ${t.font}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'right';
      [[s.hvn, 'rgba(120,173,247,0.9)', 'HVN'], [s.lvn, 'rgba(190,120,255,0.9)', 'LVN']].forEach(([arr, col, lab]) => (arr || []).forEach(([a, b]) => {
        const ya = series.priceToCoordinate(a), yb = series.priceToCoordinate(b);
        if (ya == null || yb == null || ya < 0 || yb > h) return;
        ctx.fillStyle = col; ctx.fillRect(edge - 4, yb, 2, Math.max(2, ya - yb));
        const ym = (ya + yb) / 2, taken = k === 'D' && [s.poc, s.vah, s.val].some(px => { const y = series.priceToCoordinate(px); return y != null && Math.abs(y - ym) < 12; });   // V69 : POC, VAH et VAL gardent la place
        if (!small && !taken && W >= 60 && ym < h - 32 && (ya - yb >= 10 || lab === 'LVN') && !said.some(y => Math.abs(y - ym) < 11)) { said.push(ym); ctx.fillText(lab, edge - 7, ym); }
      }));
      // en-tête sur deux lignes, coupé à la largeur de sa colonne : nom puis forme ; au-dessus de la colonne delta, le delta de la période
      // et la part des achats
      ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = t.label; ctx.font = `500 9px ${t.font}`;
      const fit = (txt, w) => { let out = txt; while (out.length > 1 && ctx.measureText(out).width > w) out = out.slice(0, -1); return out === txt ? out : out.replace(/\s+$/, '') + '…'; };
      // V70 : profil compté en activité relative : pas de quantité à annoncer, seulement qui domine
      const dTxt = !(side && hasB) ? null : s.delta != null ? 'Δ ' + (s.delta >= 0 ? '+' : '−') + LT.fmtQty(Math.abs(s.delta)) : s.buyShare != null ? 'delta' : null;
      const dIn = dTxt && ctx.measureText(dTxt).width <= Wd + 4;          // le delta tient au-dessus de sa colonne, sinon sous le nom
      if (!small) {
        ctx.fillStyle = 'rgba(11,14,20,.78)'; ctx.fillRect(side ? sl : x - W - 2, 0, x - (side ? sl : x - W - 2), 27); ctx.fillStyle = t.label;      // V70 : en-tête lisible par-dessus les barres
        ctx.fillText(fit(nm, W - 2), x - W, 4);
        if (dTxt && !dIn && s.delta != null) { ctx.fillStyle = rgba(s.delta >= 0 ? t.vpBuy : t.vpSell, 0.95); ctx.fillText(fit(dTxt, W - 2), x - W, 15); }
        else if (s.shape && W >= 46) { ctx.fillStyle = 'rgba(150,150,150,.8)'; ctx.fillText(fit('forme ' + s.shape, W - 2), x - W, 15); }
      }
      if (dIn && !small) {
        ctx.fillStyle = s.delta == null ? t.label : rgba(s.delta >= 0 ? t.vpBuy : t.vpSell, 0.95); ctx.textAlign = 'center';
        ctx.fillText(dTxt, xc, 4);
        if (s.buyShare != null) {
          const sh = Math.round(s.buyShare * 100) + ' %', full = sh + ' ach.';
          ctx.fillStyle = t.label; ctx.fillText(ctx.measureText(full).width <= Wd + 4 ? full : ctx.measureText(sh).width <= Wd + 4 ? sh : '', xc, 15);
        }
      }
      cols.push({k, x, W, s, len, left: side ? sl : x - W});
      x -= W + 8 + (side ? Wd + 4 : 0);
    });
    return {used: x1 - x, cols};
  }
  // V67 : niveaux clés pris sur un seul marché. Ambre : le comptant seul (l'argent réel a échangé là, le levier non) ; violet : les
  // perpétuels seuls. Points (POC, VAH, VAL, POC vierges) en traits ; nœuds (HVN, LVN) en bandes pâles ; zones où le comptant pèse
  // bien plus que d'habitude en bande ambre hachurée au bord droit. Les étiquettes les plus importantes et les plus proches du prix d'abord.
  drawSpotKeys(L, h) {
    const st = LT.st, o = st.mainOpts;
    if (!o.spk) return;
    const ctx = this.ctx, t = this.th(), fmtP = LT.fmtP, xr = this.rightLimit || L.plotW, P = Panel.spotProf();
    if (!P) {
      const P0 = st.sprof && st.sprof.symbol === st.symbol ? st.sprof : null;
      ctx.font = `500 10px ${t.font}`; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = 'rgba(245,170,60,0.9)';
      ctx.fillText(P0 && P0.error && !P0.loading ? 'Niveaux comptant / perpétuel : ' + String(P0.error).slice(0, 80) : 'Niveaux comptant / perpétuel : lecture du comptant en cours…', 8, 30);
      return;
    }
    const kinds = Panel.profKinds(o).filter(k => k !== 'A'), ks = kinds.length ? kinds : ['D', 'W'];
    const AMB = '245,170,60', VIO = '167,139,250', SHORT = Panel.PROF_SHORT, last = (L.d.candles || []).length ? L.d.candles[L.d.candles.length - 1][4] : 0;
    const items = [];
    ks.forEach(k => { const c = (P.compare || {})[k]; if (!c) return;
      [['spotOnly', AMB, 'comptant seul'], ['perpOnly', VIO, 'perpétuel seul']].forEach(([key, col, who]) => (c[key] || []).forEach(x => items.push({k, x, col, who}))); });
    ['D', 'W'].forEach(k => { const N = (P.naked || {})[k]; if (!N) return;
      (N.spot || []).filter(x => !x.perpToo).forEach(x => items.push({k, x: {type: 'nPOC', price: x.poc, lo: x.poc, hi: x.poc}, col: AMB, who: 'comptant seul', back: x.back}));
      (N.perpOnly || []).forEach(y => items.push({k, x: {type: 'nPOC', price: y.poc, lo: y.poc, hi: y.poc}, col: VIO, who: 'perpétuel seul'})); });
    ks.forEach(k => ((P.zones || {})[k] || []).forEach(z => {             // zones où le comptant pèse bien plus que d'habitude
      const ya = this.series.priceToCoordinate(z.hi), yb = this.series.priceToCoordinate(z.lo);
      if (ya == null || yb == null || yb < 0 || ya > h) return;
      const y0 = Math.min(ya, yb), hh = Math.max(2, Math.abs(yb - ya));
      ctx.fillStyle = `rgba(${AMB},0.06)`; ctx.fillRect(0, y0, xr, hh);
      ctx.strokeStyle = `rgba(${AMB},0.35)`; ctx.lineWidth = 1;
      ctx.save(); ctx.beginPath(); ctx.rect(xr - 70, y0, 70, hh); ctx.clip();
      for (let xx = xr - 70 - hh; xx < xr; xx += 6) { ctx.beginPath(); ctx.moveTo(xx, y0 + hh); ctx.lineTo(xx + hh, y0); ctx.stroke(); }
      ctx.restore();
      items.push({k, x: {type: 'ZONE', price: (z.lo + z.hi) / 2, lo: z.lo, hi: z.hi}, col: AMB, who: `comptant ×${(z.ratio || 0).toFixed(1).replace('.', ',')}`, zone: true});
    }));
    const PRI = {POC: 0, VAH: 1, VAL: 1, nPOC: 2, ZONE: 2, HVN: 3, LVN: 4};
    items.forEach(it => {
      if (it.zone) return;
      const x = it.x, ya = this.series.priceToCoordinate(x.hi), yb = this.series.priceToCoordinate(x.lo);
      if (ya == null || yb == null) return;
      if (x.type === 'HVN' || x.type === 'LVN') {                          // nœud : bande pâle sur toute la largeur
        ctx.fillStyle = `rgba(${it.col},${x.type === 'HVN' ? 0.08 : 0.06})`; ctx.fillRect(0, Math.min(ya, yb), xr, Math.max(2, Math.abs(yb - ya)));
        return;
      }
      const yy = Math.round(ya) + 0.5;
      ctx.strokeStyle = `rgba(${it.col},${x.type === 'POC' ? 0.9 : 0.7})`; ctx.lineWidth = x.type === 'POC' ? 1.4 : 1;
      ctx.setLineDash(x.type === 'nPOC' ? [1, 3] : x.type === 'POC' ? [] : [4, 3]);
      ctx.beginPath(); ctx.moveTo(xr * 0.3, yy); ctx.lineTo(xr - 2, yy); ctx.stroke(); ctx.setLineDash([]);
    });
    const lab = items.map(it => ({...it, y: this.series.priceToCoordinate(it.x.price)})).filter(it => it.y != null && it.y > 10 && it.y < h - 30)
      .sort((a, b) => (PRI[a.x.type] - PRI[b.x.type]) || (Math.abs(a.x.price - last) - Math.abs(b.x.price - last))).slice(0, 12);
    ctx.font = `500 10px ${t.font}`; ctx.textBaseline = 'middle';
    LT.placeLabels(lab, 13, 10, h - 30).forEach(it => {
      const name = it.x.type === 'nPOC' ? `POC vierge ${it.k === 'D' ? 'J' : 'S'}${it.back ? '-' + it.back : ''}` : it.x.type === 'ZONE' ? 'zone du comptant' : `${it.x.type} ${SHORT[it.k] || it.k}`;
      const txt = `${name} · ${it.who} ${fmtP(it.x.price)}`, tw = ctx.measureText(txt).width + 12, xx = xr - tw - 74;
      ctx.fillStyle = 'rgba(11,14,17,.82)'; ctx.fillRect(xx, it.ly - 7, tw, 14);
      ctx.fillStyle = `rgba(${it.col},1)`; ctx.fillRect(xx, it.ly - 7, 2, 14);
      ctx.textAlign = 'left'; ctx.fillText(txt, xx + 6, it.ly + 0.5);
    });
  }
  // V19 : POC / VAH / VAL evolutifs de la seance du jour (valeur au fil de la seance), noeuds de volume en bandes, POC vierges des jours / semaines passes
  drawVpExtras(L, h) {
    const st = LT.st, o = st.mainOpts, ctx = this.ctx, t = this.th(), rgba = LT.rgba, fmtP = LT.fmtP, d = L.d;
    const SP = Panel.vpMkt(o) === 'spot' ? Panel.spotProf() : null;            // V67 : en mode comptant, ces repères sont ceux du comptant
    const D = SP ? (SP.profiles || {}).D : (d.profiles || {}).D || d.session, xr = this.rightLimit || L.plotW;
    if (o.nodes && D && o.sess) {
      [[D.hvn, 'rgba(120,173,247,0.05)'], [D.lvn, 'rgba(190,120,255,0.06)']].forEach(([arr, col]) => (arr || []).forEach(([a, b]) => {
        const ya = this.series.priceToCoordinate(a), yb = this.series.priceToCoordinate(b);
        if (ya == null || yb == null) return;
        ctx.fillStyle = col; ctx.fillRect(0, yb, xr, Math.max(1, ya - yb));
      }));
    }
    if (o.dpoc && D && D.developing && D.developing.length > 1 && !['1d', '1w', '1M'].includes(st.tf)) {
      const pts = D.developing.map(([tm, poc, vah, val]) => ({x: this.timeX(tm / 1000, L), poc, vah, val})).filter(p => p.x != null && p.x <= xr);
      const line = (key, col, dash, wdt) => {
        ctx.strokeStyle = col; ctx.lineWidth = wdt; ctx.setLineDash(dash); ctx.beginPath();
        let started = false, py = null;
        pts.forEach(p => {
          const y = this.series.priceToCoordinate(p[key]); if (y == null) return;
          if (!started) { ctx.moveTo(p.x, y); started = true; } else { ctx.lineTo(p.x, py); ctx.lineTo(p.x, y); }   // marches d'escalier
          py = y;
        });
        if (started && py != null) ctx.lineTo(Math.min(xr, pts[pts.length - 1].x + 6), py);
        ctx.stroke(); ctx.setLineDash([]);
      };
      line('vah', rgba(t.vpBuy, 0.45), [3, 3], 1);
      line('val', rgba(t.vpBuy, 0.45), [3, 3], 1);
      line('poc', 'rgba(236,236,236,0.7)', [], 1.2);
    }
    if (o.npoc) {
      const last = (d.candles || []).length ? d.candles[d.candles.length - 1][4] : 0;
      const spotN = SP ? ['D', 'W'].flatMap(k => (((SP.naked || {})[k] || {}).spot || []).map(x => ({price: x.poc, name: `nPOC ${k === 'D' ? 'J' : 'S'}-${x.back}`, distAtr: Math.abs(x.poc - last)}))) : null;
      const np = (spotN || (d.levels || []).filter(l => l.kind === 'npoc')).map(l => ({l, y: this.series.priceToCoordinate(l.price)})).filter(x => x.y != null && x.y > 8 && x.y < h - 30)
        .sort((a, b) => Math.abs(a.l.distAtr) - Math.abs(b.l.distAtr)).slice(0, 6);
      ctx.font = `500 9.5px ${t.font}`; ctx.textAlign = 'right'; ctx.textBaseline = 'bottom';
      np.forEach(({l, y}) => {
        const yy = Math.round(y) + 0.5, m = /nPOC ([JS])-(\d+)/.exec(l.name) || [], lab = `POC vierge ${m[1] || ''}-${m[2] || '?'}${SP ? ' comptant' : ''} ${fmtP(l.price)}`;
        ctx.strokeStyle = m[1] === 'S' ? rgba(t.vpWVA || [112, 132, 178], 0.75) : 'rgba(236,236,236,0.5)'; ctx.lineWidth = 1; ctx.setLineDash([1, 3]);
        ctx.beginPath(); ctx.moveTo(xr * 0.35, yy); ctx.lineTo(xr - 2, yy); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = 'rgba(200,200,200,0.85)'; ctx.fillText(lab, xr - 6, yy - 1);
      });
    }
  }
  // V17 : single prints non comblees (rectangle gris) et poor highs / lows non repares (pointilles), de la seance jusqu'a xr.
  // V20 : semaine et mois dessines en premier, trait plus epais et fond un peu plus marque (zones rares et larges).
  // V30 : marques TPO épurées (le serveur ne garde que les single prints non retraversées, aux bords exacts, et les poor highs / lows pas
  // encore dépassés) ; ici : la plus grande unité de temps d'abord, une marque déjà couverte par une plus grande n'est pas redessinée (son
  // étiquette dit « aussi 1 j »), et seulement les séances récentes de chaque unité
  static drawTpo(ctx, series, xOf, marks, kinds, xr, h, t, small) {
    if (!marks || !kinds.length) return;
    const TXT = {M: 'mois', W: 'semaine', D: '1 j', '4h': '4 h', '1h': '1 h'}, HTF = {M: true, W: true}, KEEP = {M: 6, W: 8, D: 6, '4h': 6, '1h': 4};
    const ORDER = ['M', 'W', 'D', '4h', '1h'].filter(k => kinds.includes(k));
    ctx.font = `500 ${small ? 8.5 : 9.5}px ${t.font}`;
    const taken = [], free = (x, y) => !taken.some(q => Math.abs(q[0] - x) < 110 && Math.abs(q[1] - y) < 11);  // pas d'etiquettes superposees
    const zones = [], lines = [];
    ORDER.forEach(k => (marks[k] || []).slice(-KEEP[k]).forEach(ss => {
      const x0 = Math.max(0, xOf(ss.start) == null ? 0 : xOf(ss.start));
      if (x0 >= xr - 4) return;
      (ss.singles || []).forEach(([lo, hi, filled]) => {
        if (filled) return;
        const same = zones.find(z => Math.min(hi, z.hi) - Math.max(lo, z.lo) >= 0.7 * (hi - lo));
        if (same) { if (!same.also.includes(TXT[k])) same.also.push(TXT[k]); return; }
        zones.push({lo, hi, k, x0, also: []});
      });
      [['poorHigh', 'poor high'], ['poorLow', 'poor low']].forEach(([key, lab]) => {
        const pm = ss[key];
        if (!pm || !pm.active) return;
        const same = lines.find(l => l.key === key && Math.abs(l.price - pm.price) <= pm.price * 0.0004);
        if (same) { if (!same.also.includes(TXT[k])) same.also.push(TXT[k]); return; }
        lines.push({key, lab, price: pm.price, k, x0, n: pm.n || 2, also: []});
      });
    }));
    zones.forEach(z => {
      const yt = series.priceToCoordinate(z.hi), yb = series.priceToCoordinate(z.lo);
      if (yt == null || yb == null || yb < 0 || yt > h - 26) return;
      const hh = Math.max(2, yb - yt), big = HTF[z.k];
      ctx.fillStyle = t.spFill; ctx.fillRect(z.x0, yt, xr - z.x0, hh);
      if (big) ctx.fillRect(z.x0, yt, xr - z.x0, hh);                                   // fond deux fois plus marque
      ctx.strokeStyle = t.spLine; ctx.lineWidth = big ? 1.6 : 1; ctx.strokeRect(Math.round(z.x0) + 0.5, Math.round(yt) + 0.5, Math.max(1, xr - z.x0 - 1), Math.max(1, hh - 1));
      if (hh >= 11 && free(z.x0, yt)) {
        taken.push([z.x0, yt]); ctx.fillStyle = t.label; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
        ctx.fillText(`single prints ${TXT[z.k]}${z.also.length ? ' · aussi ' + z.also.join(', ') : ''}`, z.x0 + 3, yt + 2);
      }
    });
    lines.forEach(l => {
      const y = series.priceToCoordinate(l.price);
      if (y == null || y < 4 || y > h - 26) return;
      ctx.strokeStyle = t.poor; ctx.lineWidth = HTF[l.k] ? 1.5 : 1; ctx.setLineDash([5, 4]);
      ctx.beginPath(); ctx.moveTo(l.x0, Math.round(y) + 0.5); ctx.lineTo(xr, Math.round(y) + 0.5); ctx.stroke(); ctx.setLineDash([]);
      const ly = l.key === 'poorHigh' ? y - 6 : y + 6;
      if (!free(xr - 60, ly)) return;
      taken.push([xr - 60, ly]);
      ctx.fillStyle = t.poor; ctx.textAlign = 'right'; ctx.textBaseline = l.key === 'poorHigh' ? 'bottom' : 'top';
      ctx.fillText(`${l.lab} ${TXT[l.k]}${l.n >= 3 ? ` (${l.n} tranches)` : ''}${l.also.length ? ' · aussi ' + l.also.join(', ') : ''}`, xr - 4, l.key === 'poorHigh' ? y - 1 : y + 1);
    });
    ctx.textBaseline = 'middle';
  }
  overlayW(plotW) {
    // V50 : plus de colonnes possibles (jusqu'à 8 profils) et la colonne delta : la place prise reste sous 62 % de la largeur du graphique
    const o = LT.st.mainOpts || {}, k = Panel.profKinds(o).length, side = Panel.deltaMode(o) === 'side', dr = side ? 0.5 : 0, gap = 8 + (side ? 4 : 0);
    let W = Math.round(Math.min(150, Math.max(70, plotW * 0.15)) * (k > 4 ? 0.55 : k > 2 ? 0.65 : k > 1 ? 0.8 : 1));
    if (k) W = Math.max(24, Math.min(W, Math.floor((plotW * (plotW < 600 ? 0.55 : 0.62) - 30 - k * gap) / (k * (1 + dr)))));
    const Wd = side ? Math.round(W * dr) : 0;
    return {W, Wd, sess: k ? k * (W + Wd + gap) + 30 : 0, dom: o.dom ? Panel.DOMW + 12 : 0};
  }
  // place vide a droite des bougies (en bougies) pour que le profil et le carnet ne cachent pas les dernieres bougies
  rightSpace(n = 130) {                                                  // V70 : n = bougies affichées
    if (this.kind !== 'main') return 16;
    const plotW = this.plotWidth() || Math.max(300, this.body.clientWidth - 70), ow = this.overlayW(plotW);
    const f = Math.min(0.72, (ow.sess + ow.dom + 24) / plotW);
    return Math.max(16, Math.ceil(n * f / (1 - f)) + 4);
  }
  static nice(raw) {
    if (!(raw > 0)) return 1;
    const e = Math.pow(10, Math.floor(Math.log10(raw)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * e >= raw * 0.999) return +(m * e).toPrecision(6);
    return 10 * e;
  }
  // tranche de prix du carnet : environ 15 pixels par ligne, centree sur le milieu de l'ecran
  flowGeom() {
    const h = this.body.clientHeight, s = this.series;
    const p0 = s.coordinateToPrice(h / 2), p1 = s.coordinateToPrice(h / 2 + 15), pt = s.coordinateToPrice(0), pb = s.coordinateToPrice(h);
    if (p0 == null || p1 == null || pt == null || pb == null) return null;
    return {step: Panel.nice(Math.abs(p0 - p1)), rows: Math.ceil(h / 15) + 6, center: (pt + pb) / 2};
  }

  // ---------- barre d'outils ----------
  // V28 : graphique à éléments : un seul bouton « ＋ Éléments » (menu de desk.js) ; les éléments choisis sont listés dans la légende du graphique
  static tools(kind) {
    if (kind === 'main') return '<span class="viewname"></span>';            // V69 : les boutons sont dans la barre au-dessus du graphique
    if (kind === 'liq') return `<span class="seg mini" data-hours><button data-h="24">24 h</button><button data-h="72">3 j</button><button data-h="168">7 j</button><button data-h="0">29 j</button></span>` +
      `<label><input type="checkbox" data-lq="pools"> Poches</label><label><input type="checkbox" data-lq="sweeps"> Balayages</label>` +
      `<label><input type="checkbox" data-lq="real"> Réel</label><label><input type="checkbox" data-lq="profile"> Profil</label>`;
    return `<label><input type="checkbox" data-vp="vD"> J</label><label><input type="checkbox" data-vp="vW"> S</label>` +
      `<label><input type="checkbox" data-vp="vM"> M</label><label><input type="checkbox" data-vp="vY"> A</label>` +
      `<label title="Bandes ±2σ des VWAP affichées"><input type="checkbox" data-vp="bands"> ±2σ</label>` +
      `<label><input type="checkbox" data-vp="avwap"> AVWAP</label>` +
      `<label title="Profils de volume des périodes choisies"><input type="checkbox" data-vp="profiles"> Profils</label><button type="button" class="mini" data-vpedit title="Choisir les périodes des profils">Périodes…</button>` +
      `<label title="Profil de volume de ce qui est visible à l'écran"><input type="checkbox" data-vp="range"> Plage visible</label>`;
  }
  syncTools() {
    const st = LT.st, h = this.host;
    h.querySelectorAll('[data-lq]').forEach(c => c.checked = !!st.liqOpts[c.dataset.lq]);
    h.querySelectorAll('[data-vp]').forEach(c => c.checked = !!st.vpOpts[c.dataset.vp]);
    h.querySelectorAll('[data-hours] button').forEach(b => b.classList.toggle('on', +b.dataset.h === st.liqOpts.hours));
    if (this.kind === 'main' && typeof Desk !== 'undefined') Desk.renderLegend();
  }
  onTool(ev) {
    const t = ev.target, st = LT.st;
    if (ev.type === 'click' && t.closest('[data-hours] button')) {
      st.liqOpts.hours = +t.closest('button').dataset.h; LT.savePrefs(); LT.syncAllTools(); LT.pollHeat(); return;
    }
    if (ev.type !== 'change') return;
    if (t.dataset.lq) { st.liqOpts[t.dataset.lq] = t.checked; }
    else if (t.dataset.vp) { st.vpOpts[t.dataset.vp] = t.checked; this.stamp = ''; }
    else return;
    LT.savePrefs(); LT.syncAllTools(); LT.refreshAll();
  }

  visible() { return this.host.offsetParent !== null; }

  // ---------- donnees ----------
  // V69 : les bougies gardent toujours la plus grande partie de la hauteur. Un niveau (stop, objectif, zone, poche) n'élargit l'échelle
  // que s'il est proche : au plus 35 % de la hauteur des bougies de chaque côté ; plus loin, il est annoncé au bord du graphique (▲ ▼).
  static AUTO_EXT = 0.35;
  static fitRange(lo, hi, ex, ext = Panel.AUTO_EXT, log = false) {
    if (log && lo > 0) return Panel.fitRange(Math.log(lo), Math.log(hi), (ex || []).map(v => v > 0 ? Math.log(v) : null), ext).map(Math.exp);      // V70 : échelle logarithmique
    const span = Math.max(hi - lo, Math.abs(hi) * 1e-4), a = lo - span * ext, b = hi + span * ext, near = (ex || []).filter(v => v != null && isFinite(v) && v >= a && v <= b);
    return [Math.min(lo, ...near), Math.max(hi, ...near)];
  }
  // V69 : échelle des prix de nouveau automatique (changement de paire ou d'unité de temps, bouton ⟲) : une échelle étirée à la main sur
  // le BTC (prix à 80 000) ne reste plus figée quand on passe sur SOL (prix à 190)
  autoPrice() { try { this.chart.priceScale('right').applyOptions({autoScale: true}); } catch (e) { /* graphique pas encore prêt */ } }
  autoscale(orig) {
    const r = orig(), d = LT.st.data;
    if (!r || !r.priceRange || !d) return r;
    let ex = [];
    if (this.kind === 'main') {                       // V53 : seulement ce qui est affiché (une poche masquée n'écrase plus les bougies)
      const st = LT.st;
      ex = (st.pools ? LT.shownPools(d).map(x => x.p.price) : []).concat(LT.shownZones(d).map(z => z.mid));
      if (st.planOn) (st.plans || []).filter(pl => pl.symbol === st.symbol && pl.status !== 'closed')
        .forEach(pl => { ex = ex.concat([pl.entry, pl.stop, pl.tp1].concat(pl.tp2 != null ? [pl.tp2] : [])); });
    }
    else if (this.kind === 'liq') ex = d.liquidity.pools.map(p => p.price);
    [r.priceRange.minValue, r.priceRange.maxValue] = Panel.fitRange(r.priceRange.minValue, r.priceRange.maxValue, ex, Panel.AUTO_EXT, Passe.isLog());
    return r;
  }
  // V70 : échelle normale ou logarithmique, choisie pour chaque unité de temps (passe.js)
  applyScale() {
    const mode = Passe.isLog() ? LightweightCharts.PriceScaleMode.Logarithmic : LightweightCharts.PriceScaleMode.Normal;
    if (mode !== this.scaleMode) { this.scaleMode = mode; try { this.chart.priceScale('right').applyOptions({mode}); } catch (e) { this.scaleMode = null; } }
  }
  setBars(bars, reset) {
    if (reset) {
      this.lowest = 0; this.applyScale();
      this.series.setData(bars); this.n = bars.length; this.raw = bars.slice(); this.priceForm(bars); this.feedType(); this.autoPrice();
      this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, this.n - 130), to: this.n + this.rightSpace()});
      this.lastBar = this.n ? bars[this.n - 1].time : 0; this.stamp = '';
      if (this.stack) this.stack.resetWidth();
      for (const k in this.layers) { this.chart.removeSeries(this.layers[k].s); delete this.layers[k]; }
    } else {
      this.fixClosed(bars.filter(b => b.time < this.lastBar));
      bars.filter(b => b.time >= this.lastBar).forEach(b => this.updateBar(b));
    }
  }
  // V70 : bougies déjà fermées relues sur Binance : corrigées si le flux en direct en avait gardé une autre version, ajoutées s'il en manquait
  fixClosed(bars) {
    const r = this.raw || []; let hit = false;
    bars.forEach(b => {
      let i = r.length - 1; while (i >= 0 && r[i].time > b.time) i--;
      if (i < 0) return;
      const o = r[i];
      if (o.time !== b.time) { r.splice(i + 1, 0, b); this.n++; hit = true; }
      else if (o.open !== b.open || o.high !== b.high || o.low !== b.low || o.close !== b.close) { r[i] = b; hit = true; }
    });
    if (hit) { this.series.setData(r); this.feedType(); }
  }
  // V42 : décimales selon le prix (PUMP) ; V70 : et selon le plus bas affiché (le bitcoin a valu quelques centimes)
  priceForm(bars) {
    if (!bars.length || !this.raw.length) return;
    const lo = bars.reduce((a, b) => Math.min(a, b.low), Infinity), first = !this.lowest;
    if (!first && !(lo < this.lowest)) return;
    this.lowest = first ? lo : Math.min(lo, this.lowest);
    this.series.applyOptions({priceFormat: LT.pxFormat(this.raw[this.raw.length - 1].close, this.lowest)});
    if (this.alt) this.alt.applyOptions({priceFormat: this.series.options().priceFormat});
  }
  // V70 : bougies plus anciennes collées devant (passe.js) : la bibliothèque compte depuis la dernière bougie, la vue ne bouge donc pas
  addOlder(bars) {
    if (!bars.length || !this.raw) return;
    this.raw = bars.concat(this.raw); this.n = this.raw.length;
    this.series.setData(this.raw); this.priceForm(bars); this.feedType();
    if (this.vol) this.volKey = '';
    if (this.stack && !this.stack.off) this.safePanes(() => this.stack.carriers());
    this.sig = '';
  }
  resetView() {
    this.autoPrice();
    if (this.n) this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, this.n - 130), to: this.n + this.rightSpace()});
  }
  updateBar(b) {
    if (b.time < this.lastBar) return;
    try { this.series.update(b); } catch (e) { return; }
    if (b.time > this.lastBar) this.n++;
    this.lastBar = b.time; this.typeUpdate(b);
  }
  // ---------- V69 : type de graphique (bougies, creuses, barres, ligne, aire, Heikin-Ashi) ----------
  // La série de bougies reste l'ancre de tout ce qui est dessiné (prix, croix, dessins) : pour les autres types elle devient transparente
  // et une seconde série, nourrie par les mêmes prix, est affichée.
  static TYPES = [['candles', 'Bougies', 'candles'], ['hollow', 'Bougies creuses', 'hollow'], ['bars', 'Barres', 'bars'], ['line', 'Ligne', 'lineK'], ['area', 'Aire', 'area'], ['ha', 'Heikin-Ashi', 'ha']];
  static ha(prev, b) {                                                   // bougie Heikin-Ashi : moyenne de la bougie, ouverture = milieu de la précédente
    const c = (b.open + b.high + b.low + b.close) / 4, o = prev ? (prev.open + prev.close) / 2 : (b.open + b.close) / 2;
    return {time: b.time, open: o, high: Math.max(b.high, o, c), low: Math.min(b.low, o, c), close: c};
  }
  ctype() { const k = this.kind === 'main' ? LT.st.ctype : 'candles'; return Panel.TYPES.some(x => x[0] === k) ? k : 'candles'; }
  paintType() {
    const t = this.th(), k = this.ctype(), none = 'rgba(0,0,0,0)', own = k === 'candles' || k === 'hollow';
    this.series.applyOptions(own ? {upColor: k === 'hollow' ? none : t.up, downColor: t.down, wickUpColor: t.up, wickDownColor: t.down, borderVisible: k === 'hollow', borderUpColor: t.up, borderDownColor: t.down, lastValueVisible: !t.ownTag}
      : {upColor: none, downColor: none, wickUpColor: none, wickDownColor: none, borderVisible: false, lastValueVisible: !t.ownTag});
    if (this.alt && this.altK !== k) { try { this.chart.removeSeries(this.alt); } catch (e) { /* déjà retirée */ } this.alt = null; }
    if (!own && !this.alt) {
      const base = {lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null};
      this.alt = k === 'bars' ? this.chart.addBarSeries({...base, thinBars: false}) : k === 'line' ? this.chart.addLineSeries({...base, lineWidth: 2}) : k === 'area' ? this.chart.addAreaSeries({...base, lineWidth: 2}) : this.chart.addCandlestickSeries({...base, borderVisible: false});
      this.altK = k; this.feedType();
    }
    if (this.alt) this.alt.applyOptions(k === 'line' ? {color: t.price} : k === 'area' ? {lineColor: t.price, topColor: Panel.hexA(t.price, 0.32), bottomColor: Panel.hexA(t.price, 0.02)} : {upColor: t.up, downColor: t.down, wickUpColor: t.up, wickDownColor: t.down});
  }
  altBar(b, prev) { return this.altK === 'ha' ? Panel.ha(prev, b) : this.altK === 'bars' ? b : {time: b.time, value: b.close}; }
  feedType() {
    if (!this.alt || !this.raw) return;
    let prev = null;
    this.alt.applyOptions({priceFormat: this.series.options().priceFormat});
    const out = this.raw.map(b => { const x = this.altBar(b, prev); prev = x; return x; });
    this.haPrev = out.length > 1 ? out[out.length - 2] : null; this.haLast = out[out.length - 1] || null;
    this.alt.setData(out);
  }
  typeUpdate(b) {
    const r = this.raw || (this.raw = []), last = r[r.length - 1];
    if (last && last.time === b.time) r[r.length - 1] = b; else r.push(b);
    if (!this.alt) return;
    if (!this.haLast || b.time > this.haLast.time) this.haPrev = this.haLast;
    this.haLast = this.altBar(b, this.haPrev);
    try { this.alt.update(this.haLast); } catch (e) { /* bougie plus ancienne : la prochaine lecture complète corrige */ }
  }

  // ---------- geometrie ----------
  layout() {
    const d = LT.st.data; if (!d) return null;
    const ts = this.chart.timeScale(), cs = d.candles;
    let xr = ts.timeToCoordinate(cs[cs.length - 1][0]);
    const plotW = this.plotWidth();
    if (xr == null) xr = plotW - 80;
    const prev = cs.length > 1 ? ts.timeToCoordinate(cs[cs.length - 2][0]) : null;
    return {d, xr, plotW, barW: prev != null ? Math.max(1, xr - prev) : 6};
  }
  // V56.1 : largeur de la zone des bougies. Depuis la V55, l'échelle du temps des bougies est masquée quand des fenêtres sont dessous (elle
  // passe sous la dernière) : la bibliothèque rend alors une largeur nulle, et tout ce qui est dessiné par-dessus (niveaux gamma, zones,
  // profils, étiquettes) se retrouvait écrasé à gauche. On mesure la zone du graphique, moins l'échelle des prix.
  plotWidth() {
    const w = this.chart.timeScale().width();
    if (w > 0) return w;
    try { const ps = this.chart.paneSize && this.chart.paneSize(); if (ps && ps.width > 0) return ps.width; } catch (e) { /* ancienne bibliothèque */ }
    return Math.max(0, this.body.clientWidth - (this.chart.priceScale('right').width() || 0));
  }
  timeX(tsec, L) {
    const cs = L.d.candles, n = cs.length, ts = this.chart.timeScale(), per = LT.TF_SEC[LT.st.tf] || 3600;
    if (tsec >= cs[n - 1][0]) return L.xr + (tsec - cs[n - 1][0]) / per * L.barW;
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (cs[mid][0] <= tsec) lo = mid; else hi = mid; }
    const xa = ts.timeToCoordinate(cs[lo][0]), xb = ts.timeToCoordinate(cs[Math.min(n - 1, lo + 1)][0]);
    if (tsec < cs[0][0]) return xa == null ? null : xa - (cs[0][0] - tsec) / per * L.barW;
    if (xa == null || xb == null) return null;
    return xa + (xb - xa) * (tsec - cs[lo][0]) / ((cs[Math.min(n - 1, lo + 1)][0] - cs[lo][0]) || 1);
  }
  poolRect(p, L) {
    const y1 = this.series.priceToCoordinate(p.hi), y0 = this.series.priceToCoordinate(p.lo), yc = this.series.priceToCoordinate(p.price);
    if (y1 == null || y0 == null || yc == null) return null;
    const thick = Math.max(6, Math.abs(y0 - y1));
    let x0 = p.born ? this.timeX(p.born / 1000, L) : null;
    const minLen = 36, born = x0 != null;
    if (x0 == null || L.xr - x0 < minLen) x0 = L.xr - Math.max(minLen, L.plotW * 0.12 * Math.pow(p.rel, 0.7));
    const edge = born && x0 > 0;
    x0 = Math.max(0, x0);
    return {x0, x1: L.xr, yc, thick, len: L.xr - x0, edge};
  }

  // ---------- lignes de prix (mode Tous / zones selectionnees) ----------
  rebuildLines() {
    this.lines.forEach(l => this.series.removePriceLine(l));
    this.lines = [];
    const st = LT.st, d = st.data;
    if (this.kind !== 'main' || !d) return;
    const lv = LT.byId(d.levels);
    let ids = [];
    if (st.mode === 'all') ids = d.levels.filter(l => l.kind !== 'liq' && l.inWindow).map(l => l.id);
    else {
      const set = new Set(st.mode === 'conf' ? LT.ladderZones(d).flatMap(z => z.members) : []);
      if (st.sel && st.sel.type === 'zone') (LT.byId(d.zones)[st.sel.id]?.members || []).forEach(i => set.add(i));
      ids = [...set].filter(i => lv[i] && lv[i].kind !== 'liq');
    }
    if (st.sel && st.sel.type === 'level' && lv[st.sel.id] && !ids.includes(st.sel.id)) ids.push(st.sel.id);
    const style = {vwap: 0, avwap: 0, open: 1, vp: 2, xvp: 2, hl: 4};
    ids.forEach(i => {
      const l = lv[i], sel = st.sel && st.sel.type === 'level' && st.sel.id === i;
      this.lines.push(this.series.createPriceLine({price: l.price, color: LT.levelColor(l), lineWidth: sel ? 2 : 1,
        lineStyle: style[l.kind] ?? 0, axisLabelVisible: false, title: l.name}));
    });
  }

  // ---------- VWAP / AVWAP : series de lignes ----------
  applySeries() {
    if (this.kind !== 'vp' && this.kind !== 'main') return;
    const st = LT.st, S = st.series, d = st.data, o = st.vpOpts, t = this.th();
    const ok = S && S.ready && d && S.symbol === d.symbol && S.tf === d.tf;
    const want = [], cuts = (S && S.cuts) || {};                          // V70 : où chaque VWAP repart de zéro
    if (ok && this.kind === 'main') {
      if (st.mainOpts.vwap && S.vwap.D) {
        want.push({id: 'mV', name: 'VWAP', color: t.vwap, w: 1.5, v: S.vwap.D, cut: cuts.D, mainLabel: 'VWAP'});
        for (const [id, k, lab] of [['mU', 1, '+1σ'], ['mL', -1, '−1σ']])
          want.push({id, name: 'VWAP ' + lab, color: t.band, w: 1, st: 2, v: S.vwap.D.map((x, i) => x == null || S.sd.D[i] == null ? null : x + k * S.sd.D[i]), cut: cuts.D, mainLabel: lab});
      }
      // V28 : VWAP de la semaine, du mois, de l'année et VWAP ancrés, comme éléments du graphique principal
      for (const [k, opt, lab] of [['W', 'vwapW', 'VWAP S'], ['M', 'vwapM', 'VWAP M'], ['Y', 'vwapY', 'VWAP A']])
        if (st.mainOpts[opt] && S.vwap[k]) want.push({id: 'm' + k, name: lab, color: LT.PER[k.toLowerCase()], w: 1.5, v: S.vwap[k], cut: cuts[k], mainLabel: lab});
      if (st.mainOpts.avwap) (S.avwap || []).slice(0, 4).forEach((a, i) => want.push({id: 'mA' + i, name: a.label, color: ['#E0E0E0', '#B0BEC5', '#90A4AE', '#78909C'][i], w: 1.2, st: 1, v: a.v, mainLabel: a.label}));
      // V61 : VWAP ancrés avec bandes (la ligne ici, sa bande pâle sous les bougies : drawBands) ; nom et valeur au bout, prix sur l'échelle
      if (st.mainOpts.vwapb) (S.bands || []).filter(b => (st.mainOpts.vbK || []).includes(b.key)).forEach(b => want.push({id: 'mB' + b.key, name: 'VWAP ' + b.label,
        color: Panel.BAND_COL[b.key] || '#9e9e9e', w: b.key === 'W' || b.key === 'pW' ? 1.6 : 1.3, v: b.v, mainLabel: b.label, tagVal: true, axis: true}));
    } else if (ok) {
      const PER = LT.PER, bandCol = {D: PER.d + '66', W: PER.w + '66', M: PER.m + '66', Y: PER.y + '66'};
      const NM = {D: 'VWAP J', W: 'VWAP S', M: 'VWAP M', Y: 'VWAP A'};
      for (const k of ['D', 'W', 'M', 'Y']) {
        if (!o['v' + k] || !S.vwap[k]) continue;
        want.push({id: 'v' + k, name: NM[k], color: PER[k.toLowerCase()], w: 2, v: S.vwap[k], cut: cuts[k]});
        if (o.bands) {
          want.push({id: 'u' + k, name: NM[k] + ' +2σ', color: bandCol[k], w: 1, st: 2, v: S.vwap[k].map((x, i) => x == null || S.sd[k][i] == null ? null : x + 2 * S.sd[k][i]), cut: cuts[k], noLabel: true});
          want.push({id: 'l' + k, name: NM[k] + ' −2σ', color: bandCol[k], w: 1, st: 2, v: S.vwap[k].map((x, i) => x == null || S.sd[k][i] == null ? null : x - 2 * S.sd[k][i]), cut: cuts[k], noLabel: true});
        }
      }
      const AC = ['#E0E0E0', '#B0BEC5', '#90A4AE', '#78909C', '#607D8B', '#546E7A'];
      if (o.avwap) S.avwap.forEach((a, i) => want.push({id: 'a' + i, name: a.label, color: AC[i % AC.length], w: i === 0 ? 2 : 1.5, v: a.v}));
    }
    const stamp = ok ? `${S.symbol}|${S.tf}|${S.times.length}|${S.times[S.times.length - 1]}|${S.stampN || 0}|${want.map(w => w.id).join()}` : 'none';
    if (stamp === this.stamp) return;
    this.stamp = stamp;
    for (const k in this.layers) if (!want.some(w => w.id === k)) { this.chart.removeSeries(this.layers[k].s); delete this.layers[k]; }
    want.forEach(w => {
      let L = this.layers[w.id];
      if (!L) {
        L = this.layers[w.id] = {s: this.chart.addLineSeries({color: w.color, lineWidth: w.w, lineStyle: w.st || 0, lastValueVisible: false,
          priceLineVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null, priceFormat: this.series.options().priceFormat})};
        if (w.axis) L.s.applyOptions({lastValueVisible: true});            // V61 : valeur des VWAP avec bandes sur l'échelle, comme TradingView
      }
      L.meta = w;
      L.s.setData(LT.linePts(S.times, w.v, w.cut));
    });
  }

  // ---------- dessin ----------
  tick() {
    const st = LT.st, d = st.data;
    if (!d || !this.visible()) return;
    if (this.stack && !this.stack.off) this.safePanes(() => this.stack.tick());
    const ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange();
    const s = [this.series.priceToCoordinate(d.price) | 0, this.series.priceToCoordinate(d.price * 1.03) | 0,
      ts.timeToCoordinate(d.candles[d.candles.length - 1][0]) | 0, r ? r.from.toFixed(1) + ':' + r.to.toFixed(1) : '',
      this.body.clientWidth, this.body.clientHeight, st.version, (LT.livePrice(d) / d.price).toFixed(4),
      this.side && this.side.length ? this.legendRows().map(q => Math.round(q.x1 / 12) + ':' + Math.round(q.y1)).join('.') : ''].join();   // V69 : la légende a changé de taille
    if (s !== this.sig) { this.sig = s; this.draw(); }
    this.countdown(); this.ohlc();
  }
  // V69 : ouverture, plus haut, plus bas, clôture, écart et volume de la bougie pointée (sinon de la dernière), dans la légende (comme TradingView)
  ohlc() {
    if (this.kind !== 'main') return;
    if (!this.lgO || !this.lgO.isConnected) { this.lgO = this.host.querySelector('.lg-ohlc'); this.ohKey = ''; }
    const el = this.lgO, r = this.raw || [];
    if (!el || !r.length) return;
    let i = r.length - 1;
    if (this.crossT != null) { let lo = 0, hi = i; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (r[m].time <= this.crossT) lo = m; else hi = m - 1; } i = lo; }
    const b = r[i], key = [b.time, b.high, b.low, b.close, this.host.clientWidth > 700, r.length].join('|');
    if (key === this.ohKey) return;
    this.ohKey = key;
    const f = LT.fmtP, ref = i ? r[i - 1].close : b.open, ch = (b.close / ref - 1) * 100, cs = LT.st.data ? LT.st.data.candles : [];
    const j = Passe.lower(cs, b.time), v = j < cs.length && cs[j][0] === b.time ? cs[j][5] : null;      // V70 : cherché par son heure (avant : perdu après quelques bougies)
    const src = this.host.querySelector('.lg-src'), from = Passe.source(b.time);                      // V70 : la bourse d'où vient la bougie pointée
    if (src && src.textContent !== from) { src.textContent = from; src.classList.toggle('old', from !== 'Binance'); }
    el.innerHTML = (this.host.clientWidth > 700 ? `<i>O</i>${f(b.open)}<i>H</i>${f(b.high)}<i>B</i>${f(b.low)}<i>C</i>` : '') + `${f(b.close)}<b class="${ch >= 0.005 ? 'up' : ch <= -0.005 ? 'dn' : ''}">${ch >= 0.005 ? '+' : ch <= -0.005 ? '−' : ''}${LT.num(Math.abs(ch))} %</b>` + (v != null && this.host.clientWidth > 820 ? `<i>Vol</i>${LT.fmtQty(v)}` : '');
  }
  // compte a rebours de la bougie en cours, sous l'etiquette du prix (comme TradingView) : hh:mm:ss, ou mm:ss sous une heure
  countdown() {
    const st = LT.st, lb = st.lastBarObj, el = this.cd, per = LT.TF_SEC[st.tf];
    const y = lb && per ? this.series.priceToCoordinate(lb.close) : null, t = this.th(), tag = this.ptag;
    if (y == null || !this.visible()) { if (!el.hidden) el.hidden = true; if (!tag.hidden) tag.hidden = true; return; }
    const now = LT.serverNow() / 1000, left = Math.max(0, Math.ceil(LT.barEnd(now, st.tf) - now));       // V36 : semaine du lundi, mois calendaire
    const txt = LT.leftTxt(left);
    const w = this.chart.priceScale('right').width(), top = Math.round(y + (t.ownTag ? 9 : 11)), bg = t.cd || (lb.close >= lb.open ? t.up : t.down);
    const key = [txt, w, top, bg, t.ownTag ? lb.close : ''].join('|');
    if (key === this.cdKey) return;
    this.cdKey = key;
    el.textContent = txt; el.style.width = w + 'px'; el.style.top = top + 'px'; el.style.background = bg; el.style.color = t.cdText; el.hidden = false;
    if (t.ownTag) {                                  // style nuit : etiquette de prix bleue, decompte en dessous (comme dans la video)
      tag.textContent = LT.fmtP(lb.close); tag.style.width = w + 'px'; tag.style.top = Math.round(y - 9) + 'px';
      tag.style.background = t.price; tag.style.color = t.priceText; tag.hidden = false;
    } else if (!tag.hidden) tag.hidden = true;
  }
  draw() {
    const dpr = window.devicePixelRatio || 1, w = this.body.clientWidth, h = this.body.clientHeight;
    for (const cv of [this.ov, this.heatCv]) {
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    }
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0); this.hctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.ctx.clearRect(0, 0, w, h); this.hctx.clearRect(0, 0, w, h);
    this._occ = [];
    const L = this.layout(); if (!L) { this.drawTraces(); return; }
    this._L = L;
    if (this.kind === 'liq') { this.drawHeat(L, w, h); this.drawLiq(L, w, h); }
    else if (this.kind === 'vp') { this.applySeries(); this.drawVP(L, w, h); }
    else {
      this.applySeries(); this.syncVolume(L.d);
      this.safePanes(() => this.syncSubcharts(L.d));                     // V53 : sous-fenêtres dans leurs propres graphiques
      this.drawMain(L, w, h);
      this.safePanes(() => this.headPanes(L));
      this.drawTraces();
    }
  }
  // V58 : les dessins ont leur propre calque (au-dessus de tout le reste) ; une erreur n'arrête jamais le graphique
  drawTraces() {
    if (!this.tr) return;
    try { this.tr.render(); } catch (e) { this.trErr = (this.trErr || 0) + 1; if (this.trErr <= 3 && LT.showErr) LT.showErr(e, 'outils de dessin'); }
  }
  // V53.1 : une erreur dans les fenêtres du dessous ne bloque jamais les bougies : elle est montrée, et après trois erreurs les fenêtres
  // s'arrêtent pour cette page (elles reviennent au prochain chargement). Adresse « ?secours » : page sans ces fenêtres.
  safePanes(fn) {
    if (!this.stack || this.stack.off) return;
    try { fn(); } catch (e) {
      this.paneErr = (this.paneErr || 0) + 1;
      if (typeof LT.showErr === 'function') LT.showErr(e, 'fenêtres sous le graphique' + (this.paneErr >= 3 ? ' (arrêtées pour cette page)' : ''));
      if (this.paneErr >= 3) { try { this.stack.sync([]); } catch (err) { /* rien */ } this.stack.off = true; this.stack.box.hidden = true; }
    }
  }
  // V53 : navigation du graphique des prix : zoom (ancré sur la droite), défilement, échelle des prix automatique, vue de départ
  static get NAV() {
    return '<div class="pnav" title="Molette : zoom · glisser : déplacer · glisser l\'échelle des prix : étirer les bougies en hauteur · glisser l\'échelle du temps : les élargir · double-clic sur une échelle : retour automatique">' +
      '<button type="button" data-nav="out" title="Dézoomer (ou molette)">−</button><button type="button" data-nav="in" title="Zoomer (ou molette)">+</button>' +
      '<button type="button" data-nav="left" title="Reculer dans le temps">‹</button><button type="button" data-nav="right" title="Avancer dans le temps">›</button>' +
      '<button type="button" data-nav="auto" title="Échelle des prix automatique (après l\'avoir étirée à la main)">A</button>' +
      '<button type="button" data-nav="log" title="Échelle logarithmique : une même hauteur = un même pourcentage (utile sur plusieurs années)">log</button>' +
      '<button type="button" data-nav="reset" title="Revenir à la vue de départ (dernières bougies, échelles automatiques)">⟲</button></div>';
  }
  nav(act) {
    const ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange();
    const auto = () => { this.chart.priceScale('right').applyOptions({autoScale: true}); if (this.stack) Object.values(this.stack.win).forEach(w => w.chart.priceScale('right').applyOptions({autoScale: true})); };
    if (act === 'reset') { this.resetView(); auto(); return; }
    if (act === 'auto') { auto(); return; }
    if (act === 'log') { Passe.toggleLog(); auto(); return; }              // V70
    if (!r) return;
    const wd = r.to - r.from;
    if (act === 'in' || act === 'out') { const nw = Math.max(10, Math.min(Passe.CAP * 1.3, wd * (act === 'in' ? 0.75 : 1.33))); ts.setVisibleLogicalRange({from: r.to - nw, to: r.to}); }
    else if (act === 'left' || act === 'right') { const dx = wd * 0.25 * (act === 'left' ? -1 : 1); ts.setVisibleLogicalRange({from: r.from + dx, to: r.to + dx}); }
  }
  // ---- V30 : sous-fenêtres sous les bougies (intérêt ouvert en bougies, delta en barres et CVD), chacune sur sa propre échelle ;
  // V35 : funding en barres (% par 8 h ou par an), la dernière barre plus pâle (estimation de la période en cours) ;
  // V37 : intérêt ouvert en bougies ou en variation, coloré selon QUI OUVRE ou QUI FERME (prix x intérêt ouvert x delta) ; delta en coin
  // ou en dollars exacts ; CVD du perpétuel, du spot ou des deux, cumulé sur le graphique ou remis à zéro chaque jour, semaine ou mois ;
  // funding par 8 h, par an ou cumulé ; lectures chiffrées en tête de chaque fenêtre ----
  panes() {
    const o = LT.st.mainOpts || {};
    if (this.kind !== 'main') return [];
    const sm = o.sizeMkt || 'both';                                          // V39 : flux par taille d'ordre, une fenêtre par marché
    const ks = ['delta', 'dspot', 'cvd', 'oi', 'liq', 'fund', 'optf'].filter(k => o[k]).concat(o.sizes ? ['szs', 'szp'].filter(k => sm === 'both' || sm === (k === 'szs' ? 'spot' : 'perp')) : []);   // V55 : ordre d'origine comme TradingView
    const ord = typeof Desk !== 'undefined' && Desk.paneCfg ? Desk.paneCfg().order : [];     // V53 : l'ordre choisi avec ▲ ▼
    const rank = k => { const i = ord.indexOf(k); return i < 0 ? 100 + ks.indexOf(k) : i; };
    return ks.sort((a, b) => rank(a) - rank(b));
  }
  // V39 : couleurs comme l'indicateur d'Aggr (moins de 1 000 $ rouge … plus d'un million bleu) ; en 3 groupes : petits, moyens, gros
  static get SZ_COL5() { return ['#e24d8b', '#d28e05', '#9887ef', '#00a888', '#338ced']; }       // V69 : du plus petit au plus gros
  static get SZ_COL3() { return ['#e24d8b', '#d28e05', '#338ced']; }
  static get SZ_SHORT5() { return ['< 1 k$', '1-10 k$', '10-100 k$', '100 k-1 M$', '> 1 M$']; }
  // courbes d'un marché : [{nom, couleur, delta par bougie}] en 3 groupes ou 5 tailles
  static sizeSets(Z, m) {
    const M = Z && Z[m];
    if (!M || !M.ok || !Array.isArray(M.delta)) return [];
    if ((LT.st.mainOpts || {}).sizeGroups === '5') return M.delta.map((v, c) => ({name: Panel.SZ_SHORT5[c], col: Panel.SZ_COL5[c], vals: v}));
    return (Z.groups || []).map(([name, , cls], g) => ({name, col: Panel.SZ_COL3[g],
      vals: Z.times.map((_, i) => cls.some(c => M.delta[c][i] == null) ? null : cls.reduce((a, c) => a + M.delta[c][i], 0))}));
  }
  // cumul remis à zéro au début de chaque jour / semaine / mois (UTC) ; rien avant la première bougie connue
  static sizeCum(Z, vals) {
    const r = (LT.st.mainOpts || {}).sizeReset, per = {D: ['1d', 86400], W: ['1w', 604800], M: ['1M', 2419200]}[r];
    const rs = per && (LT.TF_SEC[Z.tf] || 0) < per[1] ? per[0] : null;
    let run = null, prev = null;
    return Z.times.map((tm, i) => {
      if (rs) { const k = LT.barStart(tm, rs); if (prev !== null && k !== prev && run !== null) run = 0; prev = k; }
      const v = vals[i]; if (v != null) run = (run || 0) + v;
      return v == null && run === null ? null : run;
    });
  }
  static get POS_COL() { return {0: '#7c879d', 1: '#14b39c', 2: '#f2415a', 3: '#4f93ff', 4: '#e7903c'}; }
  static get POS_TXT() { return {0: 'intérêt ouvert stable', 1: 'acheteurs qui ouvrent', 2: 'vendeurs qui ouvrent', 3: 'vendeurs qui rachètent', 4: 'acheteurs qui sortent'}; }
  // montant court et signé : 1,2 k · 3,4 M · 1,25 Md
  static big(v, sign = true) {
    if (v == null || isNaN(v)) return '-';
    if (!v) return '0';                                                    // V71 : « +0,00 $ » n'apprend rien de plus que « 0 $ »
    const x = Math.abs(v), sg = sign ? (v >= 0 ? '+' : '−') : (v < 0 ? '−' : ''), f = (n, d) => n.toFixed(d).replace('.', ',');
    const t = x >= 1e9 ? f(x / 1e9, 2) + ' Md' : x >= 1e6 ? f(x / 1e6, x >= 1e8 ? 0 : 1) + ' M' : x >= 1e4 ? f(x / 1e3, 0) + ' k' : x >= 1e3 ? f(x / 1e3, 1) + ' k' : x >= 10 ? f(x, 0) : f(x, 2);
    return sg + t;
  }
  // V37 : CVD remis à zéro au début de chaque jour / semaine / mois (UTC) ; sans effet si la bougie est déjà aussi longue que la période
  static cvdReset(I) {
    const r = (LT.st.mainOpts || {}).cvdReset, per = {D: ['1d', 86400], W: ['1w', 604800], M: ['1M', 2419200]}[r];
    return per && (LT.TF_SEC[I.tf] || 0) < per[1] ? per[0] : null;
  }
  // V53.2 : FORCE du delta de chaque bougie = |delta| comparé à la médiane des |delta| des 100 bougies d'avant (la « normale » du moment).
  // Moins de la moitié : faible ; jusqu'à 2 fois : normal ; 2 à 4 fois : fort ; 4 fois et plus : très fort.
  static deltaPower(V, N = 100) {
    const r = new Array(V.length).fill(null), med = new Array(V.length).fill(null), win = [], q = [];
    const at = x => { let lo = 0, hi = win.length; while (lo < hi) { const m = (lo + hi) >> 1; if (win[m] < x) lo = m + 1; else hi = m; } return lo; };
    for (let i = 0; i < V.length; i++) {
      if (win.length >= 20) {
        const n = win.length, m = n % 2 ? win[(n - 1) / 2] : (win[n / 2 - 1] + win[n / 2]) / 2;
        med[i] = m; if (V[i] != null && m > 0) r[i] = Math.abs(V[i]) / m;
      }
      if (V[i] != null && !isNaN(V[i])) { const a = Math.abs(V[i]); win.splice(at(a), 0, a); q.push(a); if (q.length > N) win.splice(at(q.shift()), 1); }
    }
    return {r, med};
  }
  static powerLevel(x) { return x == null ? null : x < 0.5 ? 0 : x < 2 ? 1 : x < 4 ? 2 : 3; }
  static get POWER_TXT() { return ['faible', 'normal', 'fort', 'très fort']; }
  static get POWER_A() { return [0.38, 0.62, 0.9, 1]; }                   // pâle, moyen, vif ; très fort : vert ou rouge (V55 : barres plus lisibles)
  static get SUB_UP() { return '#14b39c'; }                                // V55 : vert et rouge des fenêtres, comme TradingView (dans les deux thèmes)
  static get SUB_DN() { return '#f2415a'; }
  static get CVD_PERP() { return '#9887ef'; }                               // V69 : perpétuels violet, comptant ambre, partout
  static get CVD_SPOT() { return '#d28e05'; }
  static get IND_PANES() { return ['oi', 'delta', 'dspot', 'cvd', 'liq', 'fund', 'optf']; }
  static get VERY_UP() { return '#2ee6c8'; }
  static get VERY_DN() { return '#ff5d73'; }
  deltaInfo(I) {                                                           // mémoire : force de chaque bougie et volume par heure
    const o = LT.st.mainOpts || {}, usd = o.deltaUnit === 'usd' && Array.isArray(I.deltaUsd), DV = usd ? I.deltaUsd : I.delta, L = I.times.length - 1, d = LT.st.data;
    const key = [I.symbol, I.tf, I.times.length, I.times[L], DV[L], usd, d && d.candles.length].join('|');
    if (this._di && this._di.key === key) return this._di;
    const vol = new Map(d && d.symbol === I.symbol && d.tf === I.tf ? d.candles.map(c => [c[0], c[5]]) : []);
    return (this._di = {key, DV, pw: Panel.deltaPower(DV), vol});
  }
  spotInfo(I) {                                                            // V55 : la même force pour le delta du comptant
    const o = LT.st.mainOpts || {}, usd = o.deltaUnit === 'usd' && Array.isArray(I.spotDeltaUsd), SV = (usd ? I.spotDeltaUsd : I.spotDelta) || [], L = SV.length - 1;
    const key = [I.symbol, I.tf, SV.length, I.times[I.times.length - 1], SV[L], usd].join('|');
    if (this._si && this._si.key === key) return this._si;
    return (this._si = {key, SV, pw: Panel.deltaPower(SV)});
  }
  optInfo(I) {                                                             // V71 : force du flux d'options de chaque bougie, et son cumul (depuis le début, ou de chaque jour)
    const V = I.optNet || [], L = V.length - 1, day = (LT.st.mainOpts || {}).optMode === 'cumD' && (LT.TF_SEC[I.tf] || 0) < 86400;
    const key = [I.symbol, I.tf, V.length, I.times[L], V[L], V[L - 1], I.optT, day].join('|');
    if (this._oi2 && this._oi2.key === key) return this._oi2;
    let run = 0, prev = null, on = false;
    const cum = I.times.map((tm, i) => {
      if (day) { const k = LT.barStart(tm, '1d'); if (prev !== null && k !== prev) run = 0; prev = k; }
      if (V[i] != null) { run += V[i]; on = true; }
      return on ? run : null;
    });
    return (this._oi2 = {key, pw: Panel.deltaPower(V), cum});
  }
  static cvdLine(I, vals) {
    const rs = Panel.cvdReset(I);
    let run = 0, prev = null;
    return I.times.map((tm, i) => {
      if (rs) { const k = LT.barStart(tm, rs); if (prev !== null && k !== prev) run = 0; prev = k; }
      const v = vals[i]; if (v != null) run += v;
      return run;
    });
  }
  candleBottom(h) { return Math.max(40, h - (this.axisOff ? 2 : 26)); }   // V53 : les sous-fenêtres ne prennent plus de place ; V55 : l'échelle du temps est sous la dernière
  // ---- V53 : chaque sous-fenêtre a son graphique (panes.js). La série principale d'une fenêtre est sur l'échelle de droite (chiffrée, elle
  // s'étire), les autres sur des échelles superposées ; les données sont limitées aux heures des bougies (même place, bougie par bougie). ----
  static subFmt(pk, v) {
    const o = LT.st.mainOpts || {}, sg = (x, d) => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(d).replace('.', ',');
    if (pk === 'oi') return Panel.big(v, o.oiMode === 'chg');
    if (pk === 'fund') return sg(v, o.fundMode === 'an' ? 1 : o.fundMode === 'cum' ? 3 : 4) + ' %';
    if (pk === 'delta' || pk === 'dspot' || pk === 'cvd') return Panel.big(v) + (o.deltaUnit === 'usd' ? ' $' : '');
    if (pk === 'liq') return Panel.big(Math.abs(v), false) + ' $';                // V55 : longs (vers le bas) affichés sans signe
    return Panel.big(v) + ' $';
  }
  closeAt(tm) {                                                          // clôture de la bougie de cette heure (pour la croix)
    const lb = LT.st.lastBarObj, d = LT.st.data, cs = d && d.candles;
    if (lb && lb.time === tm) return lb.close;
    if (!cs || !cs.length) return null;
    let lo = 0, hi = cs.length - 1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (cs[m][0] === tm) return cs[m][4]; if (cs[m][0] < tm) lo = m + 1; else hi = m - 1; }
    return null;
  }
  dropSub(k) {
    try { if (this[k + 'c']) this[k + 'c'].removeSeries(this[k]); } catch (e) { /* fenêtre déjà fermée */ }
    this[k] = null; this[k + 'c'] = null; this.indKey = ''; this.sizeKey = '';
  }
  syncSubcharts(d) {
    const st = LT.st, I = st.ind, o = st.mainOpts || {}, panes = this.panes(), S = this.stack, t = this.th();
    if (!S) return;
    S.sync(panes);
    const ok = !!(I && I.ready && d && I.symbol === d.symbol && I.tf === d.tf);
    const Z = st.size, zok = !!(Z && Z.ready && d && Z.symbol === d.symbol && Z.tf === d.tf), shared = o.sizeScale === 'shared';
    const zsets = {s: zok && panes.includes('szs') ? Panel.sizeSets(Z, 'spot') : [], p: zok && panes.includes('szp') ? Panel.sizeSets(Z, 'perp') : []};
    // V55 : une fenêtre par donnée, comme TradingView : delta perpétuel, delta comptant, CVD (perpétuel et / ou comptant), intérêt ouvert,
    // liquidations (shorts en haut, longs en bas), funding ; chacune sur sa propre échelle, avec son nom sur l'étiquette de l'échelle
    const cvdM = ['perp', 'spot', 'both'].includes(o.cvdMode) ? o.cvdMode : 'both', has = k => ok && panes.includes(k), spotIn = ok && Array.isArray(I.spotDelta);
    const oOn = has('optf') && Array.isArray(I.optNet), oCum = o.optMode === 'cum' || o.optMode === 'cumD';     // V71 : flux d'options
    const fOn = has('fund') && Array.isArray(I.funding), lOn = has('liq') && Array.isArray(I.liqLong) && Array.isArray(I.liqShort);
    const want = {oiS: has('oi') && o.oiMode !== 'chg', oiH: has('oi') && o.oiMode === 'chg', dS: has('delta'), sdS: has('dspot') && spotIn,
      cvdS: has('cvd') && cvdM !== 'spot', spS: has('cvd') && cvdM !== 'perp' && spotIn, lqS: lOn, lqL: lOn,
      fdS: fOn && o.fundMode !== 'cum', fdC: fOn && o.fundMode === 'cum' && Array.isArray(I.fundCum), ofS: oOn && !oCum, ofC: oOn && oCum};
    for (const m of ['s', 'p']) for (let j = 0; j < 5; j++) want[`sz${m}${j}`] = j < zsets[m].length;
    for (const k of ['dT2p', 'dT2n', 'dT4p', 'dT4n']) want[k] = want.dS && o.deltaThr === true;      // V53.2 : seuils qui suivent la normale (V55 : au choix)
    const prim = {oi: want.oiS ? 'oiS' : want.oiH ? 'oiH' : '', delta: want.dS ? 'dS' : '', dspot: want.sdS ? 'sdS' : '', cvd: want.cvdS ? 'cvdS' : want.spS ? 'spS' : '',
      liq: want.lqS ? 'lqS' : '', fund: want.fdS ? 'fdS' : want.fdC ? 'fdC' : '', optf: want.ofS ? 'ofS' : want.ofC ? 'ofC' : ''};
    const PK = {oiS: 'oi', oiH: 'oi', dS: 'delta', sdS: 'dspot', cvdS: 'cvd', spS: 'cvd', lqS: 'liq', lqL: 'liq', fdS: 'fund', fdC: 'fund', ofS: 'optf', ofC: 'optf', dT2p: 'delta', dT2n: 'delta', dT4p: 'delta', dT4n: 'delta'};
    const OWN = {oiS: 'oi', oiH: 'oi', dS: 'dl', sdS: 'sdl', cvdS: 'cvd', spS: 'cvds', lqS: 'lq', lqL: 'lq', fdS: 'fd', fdC: 'fd', ofS: 'of', ofC: 'of'};
    const paneOf = k => PK[k] || (k[2] === 's' ? 'szs' : 'szp');
    for (const k of Object.keys(want)) if (!want[k] && this[k]) this.dropSub(k);
    const mk = (k, sid, make) => {                                       // crée la série dans sa fenêtre (ou la recrée si la fenêtre ou l'échelle a changé)
      const pk = paneOf(k), c = S.chart(pk);
      if (!c) return null;
      if (this[k] && (this[k + 'c'] !== c || this[k + 'sid'] !== sid)) this.dropSub(k);
      if (!this[k]) { this[k] = make(c, sid); this[k + 'c'] = c; this[k + 'sid'] = sid; S.scale(pk, sid); this.indKey = ''; this.sizeKey = ''; }
      return this[k];
    };
    const sidOf = k => k[1] === 'T' ? sidOf('dS') : k === 'lqL' ? sidOf('lqS') : prim[PK[k]] === k ? 'right' : OWN[k];
    const base = (k, sid) => ({lastValueVisible: false, priceLineVisible: false, priceScaleId: sid, priceFormat: {type: 'custom', minMove: 0.0001, formatter: v => Panel.subFmt(PK[k], v)}});
    const tag = (k, title) => ({...base(k, sidOf(k)), lastValueVisible: true, title});   // V55 : le nom de la série sur son étiquette, à droite
    const UP = Panel.SUB_UP, DN = Panel.SUB_DN;
    for (const m of ['s', 'p']) zsets[m].forEach((g, j) => {
      const pk = m === 's' ? 'szs' : 'szp';
      const se = mk(`sz${m}${j}`, shared ? 'right' : `sz${m}${j}`, (c, sid) => c.addLineSeries({lastValueVisible: false, priceLineVisible: false, priceScaleId: sid, color: g.col,
        lineWidth: 1.4, crosshairMarkerVisible: false, priceFormat: {type: 'custom', minMove: 0.01, formatter: v => Panel.subFmt(pk, v)}}));
      if (se) se.applyOptions({color: g.col});
    });
    if (want.oiS) mk('oiS', sidOf('oiS'), (c, sid) => c.addCandlestickSeries({...tag('oiS', 'OI'), borderVisible: false, upColor: UP, downColor: DN, wickUpColor: UP, wickDownColor: DN}));
    if (want.oiH) mk('oiH', sidOf('oiH'), (c, sid) => c.addHistogramSeries(tag('oiH', 'OI')));
    if (want.dS) mk('dS', sidOf('dS'), (c, sid) => c.addHistogramSeries(tag('dS', 'Perp')));
    if (want.sdS) mk('sdS', sidOf('sdS'), (c, sid) => c.addHistogramSeries(tag('sdS', 'Comptant')));
    [['dT4p', 'très fort', 'rgba(38,166,154,.9)', 1], ['dT2p', 'fort', 'rgba(38,166,154,.55)', 2], ['dT2n', 'fort', 'rgba(239,83,80,.55)', 2], ['dT4n', 'très fort', 'rgba(239,83,80,.9)', 1]]
      .forEach(([k, title, color, ls]) => { if (want[k]) mk(k, sidOf(k), (c, sid) => c.addLineSeries({...base('dS', sid), color, lineWidth: 1, lineStyle: ls, lineType: 1, title,
        lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null})); });
    if (want.cvdS) mk('cvdS', sidOf('cvdS'), (c, sid) => c.addLineSeries({...tag('cvdS', 'CVD perp'), color: Panel.CVD_PERP, lineWidth: 1.6, crosshairMarkerVisible: false}));
    if (want.spS) mk('spS', sidOf('spS'), (c, sid) => c.addLineSeries({...tag('spS', 'CVD comptant'), color: Panel.CVD_SPOT, lineWidth: 1.6, crosshairMarkerVisible: false}));
    if (want.lqS) mk('lqS', sidOf('lqS'), (c, sid) => c.addHistogramSeries({...tag('lqS', 'Shorts'), color: UP}));
    if (want.lqL) mk('lqL', sidOf('lqL'), (c, sid) => c.addHistogramSeries({...tag('lqL', 'Longs'), color: DN}));
    if (want.fdS) mk('fdS', sidOf('fdS'), (c, sid) => c.addHistogramSeries(tag('fdS', 'Funding')));
    if (want.fdC) mk('fdC', sidOf('fdC'), (c, sid) => c.addLineSeries({...tag('fdC', 'Funding'), color: '#f5c26b', lineWidth: 1.5, crosshairMarkerVisible: false}));
    if (want.ofS) mk('ofS', sidOf('ofS'), (c, sid) => c.addHistogramSeries(tag('ofS', 'Options')));
    if (want.ofC) mk('ofC', sidOf('ofC'), (c, sid) => c.addBaselineSeries({...tag('ofC', 'Options'), baseValue: {type: 'price', price: 0}, topLineColor: UP, bottomLineColor: DN,
      topFillColor1: 'rgba(20,179,156,.22)', topFillColor2: 'rgba(20,179,156,.02)', bottomFillColor1: 'rgba(242,65,90,.02)', bottomFillColor2: 'rgba(242,65,90,.22)', lineWidth: 1.6, crosshairMarkerVisible: false}));
    S.zones('delta', {});
    const lk = [panes.join('/'), shared, S.carKey, ...Object.keys(want).map(k => !!this[k])].join();
    if (lk !== this.paneKey) { this.paneKey = lk; this.indKey = ''; this.sizeKey = ''; }
    const keep = p => S.has(p.time);
    const put = (k, rows, val = r => r.value) => {                      // données, et la série qui porte la croix de la fenêtre
      const se = this[k]; if (!se) return;
      se.setData(rows);
      const pk = paneOf(k);
      if (prim[pk] === k || k === 'szs0' || k === 'szp0') S.anchor(pk, se, new Map(rows.filter(r => val(r) != null).map(r => [r.time, val(r)])));
    };
    const zk = zok ? [Z.symbol, Z.tf, Z.at, o.sizeGroups, o.sizeReset, lk].join('|') : '';
    if (zok && zk !== this.sizeKey) {
      this.sizeKey = zk;
      for (const m of ['s', 'p']) zsets[m].forEach((g, j) => {
        const c = Panel.sizeCum(Z, g.vals);
        put(`sz${m}${j}`, Z.times.map((tm, i) => c[i] == null ? {time: tm} : {time: tm, value: c[i]}).filter(keep));
      });
      for (const pk of ['szs', 'szp']) if (panes.includes(pk)) this.subLevels(pk, this.paneGrid(pk, I, 0, zok, 'L'));
    }
    if (!ok) { Panel.IND_PANES.forEach(pk => this.subLevels(pk, null)); return; }
    const F = I.funding || [], an = o.fundMode === 'an', usd = o.deltaUnit === 'usd', SD = I.spotDelta || [], L = I.times.length - 1, LL = I.liqLong || [], LS = I.liqShort || [];
    const dk = [I.symbol, I.tf, I.times.length, I.times[L], JSON.stringify(I.oi[L]), I.delta[L], (I.pos || [])[L], SD.length, SD[SD.length - 1], F.length, F[F.length - 1], I.fundEst,
      I.liqRev, LL[L], LS[L], (I.optNet || []).length, (I.optNet || [])[L], I.optT, o.optMode, o.fundMode, o.oiMode, o.oiColor, o.deltaUnit, o.deltaThr, cvdM, o.cvdReset, st.theme, lk].join('|');
    if (dk === this.indKey) return;
    this.indKey = dk;
    const a = (c, al) => /^#[0-9a-f]{6}$/i.test(c) ? `rgba(${parseInt(c.slice(1, 3), 16)},${parseInt(c.slice(3, 5), 16)},${parseInt(c.slice(5, 7), 16)},${al})` : c;
    const posOn = o.oiColor === 'pos' && Array.isArray(I.pos), PC = Panel.POS_COL;
    const pcol = i => { const c = posOn ? I.pos[i] : null; return c == null ? null : PC[c]; };
    put('oiS', I.times.map((tm, i) => {
      const c = I.oi[i]; if (!c) return {time: tm};
      const col = pcol(i), b = {time: tm, open: c[0], high: c[1], low: c[2], close: c[3]};
      return col ? {...b, color: col, wickColor: col, borderColor: col} : b;
    }).filter(keep), r => r.close);
    put('oiH', I.times.map((tm, i) => {
      const c = I.oi[i]; if (!c || c[0] == null) return {time: tm};
      const v = c[3] - c[0]; return {time: tm, value: v, color: pcol(i) || (v >= 0 ? UP : DN)};
    }).filter(keep));
    const DV = usd && Array.isArray(I.deltaUsd) ? I.deltaUsd : I.delta, SV = usd && Array.isArray(I.spotDeltaUsd) ? I.spotDeltaUsd : SD;
    // V53.2 : couleur selon la force (pâle = faible … plein = très fort) ; très fort : vert ou rouge vif, bien distinct
    const bars = (V, pw) => I.times.map((tm, i) => { const v = V[i], lv = Panel.powerLevel(pw.r[i]); return v == null ? {time: tm} :
      {time: tm, value: v, color: lv === 3 ? (v >= 0 ? Panel.VERY_UP : Panel.VERY_DN) : a(v >= 0 ? UP : DN, Panel.POWER_A[lv == null ? 1 : lv])}; }).filter(keep);
    if (this.dS) {
      const pw = this.deltaInfo(I).pw;
      put('dS', bars(DV, pw));
      for (const [k, f] of [['dT2p', 2], ['dT2n', -2], ['dT4p', 4], ['dT4n', -4]])
        put(k, I.times.map((tm, i) => pw.med[i] == null ? {time: tm} : {time: tm, value: f * pw.med[i]}).filter(keep));
    }
    if (this.sdS) put('sdS', bars(SV, this.spotInfo(I).pw));
    if (this.cvdS) { const c = Panel.cvdLine(I, DV); put('cvdS', I.times.map((tm, i) => ({time: tm, value: c[i]})).filter(keep)); }
    if (this.spS) { const c = Panel.cvdLine(I, SV); put('spS', I.times.map((tm, i) => SV[i] == null && !c[i] ? {time: tm} : {time: tm, value: c[i]}).filter(keep)); }
    // V55 : liquidations : shorts liquidés (achats forcés) vers le haut, longs liquidés (ventes forcées) vers le bas ; rien avant le premier relevé
    put('lqS', I.times.map((tm, i) => LS[i] == null ? {time: tm} : {time: tm, value: LS[i]}).filter(keep));
    put('lqL', I.times.map((tm, i) => LL[i] == null ? {time: tm} : {time: tm, value: -LL[i]}).filter(keep));
    put('fdS', I.times.map((tm, i) => {                                   // fort (≥ 0,03 % ou ≤ −0,01 % par 8 h) : couleur pleine
      const v = F[i]; if (v == null) return {time: tm};
      const est = I.fundEst != null && i >= I.fundEst, strong = v >= 0.03 || v <= -0.01;
      return {time: tm, value: an ? v * 3 * 365 : v, color: a(v >= 0 ? Panel.FUND_UP : Panel.FUND_DN, est ? 0.35 : strong ? 0.95 : 0.55)};
    }).filter(keep));
    if (this.ofS) put('ofS', bars(I.optNet, this.optInfo(I).pw));             // V71
    if (this.ofC) { const c = this.optInfo(I).cum; put('ofC', I.times.map((tm, i) => c[i] == null ? {time: tm} : {time: tm, value: c[i]}).filter(keep)); }
    if (this.fdC) put('fdC', I.times.map((tm, i) => I.fundCum[i] == null ? {time: tm} : {time: tm, value: I.fundCum[i]}).filter(keep));
    // repères chiffrés (lignes « haut » / « bas » ou seuils du funding) : des lignes de prix, avec leur valeur sur l'échelle de la fenêtre
    for (const pk of Panel.IND_PANES) this.subLevels(pk, panes.includes(pk) ? this.paneGrid(pk, I, L, ok, 'L') : null);
  }
  subLevels(pk, G) {
    const P = this._pl || (this._pl = {}), cur = P[pk], se = (G && G.se) || null;
    const key = se ? G.lv.map(l => l.txt + ':' + (+l.v).toPrecision(6)).join('|') : '';
    if (cur && cur.se === se && cur.key === key) return;
    if (cur && cur.se) cur.lines.forEach(l => { try { cur.se.removePriceLine(l); } catch (e) { /* série retirée */ } });
    P[pk] = {se, key, lines: se ? G.lv.map(l => se.createPriceLine({price: l.v, color: l.col, lineWidth: 1, lineStyle: l.txt === 'zéro' ? 0 : 2, axisLabelVisible: !l.noAxis, title: l.noAxis ? '' : l.txt})) : []};
  }
  // V37 : lectures en tête de chaque fenêtre (ligne 1 : la bougie visée ; ligne 2 : le résumé)
  // V39 : lecture d'une fenêtre « flux par taille d'ordre » (ligne 1 : le cumul de chaque taille à la bougie visée ; ligne 2 : qui achète, qui vend)
  static sizeLines(k, Z, idx) {
    const m = k === 'szs' ? 'spot' : 'perp', lab = m === 'spot' ? 'Spot' : 'Perpétuel', M = Z && Z[m];
    if (!M) return [`${lab} · par taille d'ordre · chargement…`];
    if (!M.ok) return [`${lab} · par taille d'ordre · ${M.why || 'indisponible'}`];
    const sets = Panel.sizeSets(Z, m), cums = sets.map(g => Panel.sizeCum(Z, g.vals));
    const r = (LT.st.mainOpts || {}).sizeReset, rl = {D: ' du jour', W: ' de la semaine', M: ' du mois'}[r] || '';
    const first = Z.times.findIndex((_, i) => cums[0][i] != null);
    const l1 = [`${lab} · cumul${rl}${M.simulated ? ' (simulé)' : ''}`];
    sets.forEach((g, j) => l1.push({txt: `${g.name} ${cums[j][idx] == null ? '-' : Panel.big(cums[j][idx]) + ' $'}`, col: g.col}));
    if (first > 0 && !M.simulated) l1.push(`depuis le ${new Date(Z.times[first] * 1000).toLocaleDateString('fr-FR', {day: '2-digit', month: '2-digit', year: '2-digit'})}`);
    const Hs = M.hist;                                                    // V40.1 : historique à l'heure en cours de chargement
    if (Hs && Hs.days && Hs.complete < Hs.days) l1.push({txt: `historique ${Hs.complete}/${Hs.days} jours`, col: '#8a90a0'});
    // lecture sur les dernières bougies, toujours en 3 groupes (petits : moins de 10 000 $, gros : plus de 100 000 $)
    const N = Math.min(24, idx - Math.max(0, first)), D = c => { let a = 0; for (let i = idx - N + 1; i <= idx; i++) a += c.reduce((x, k2) => x + (M.delta[k2][i] || 0), 0); return a; };
    if (N < 3) return [l1];
    const big = D([3, 4]), small = D([0, 1]), mid = D([2]);
    const txt = big > 0 && small < 0 ? 'les gros achètent, les petits vendent : accumulation' : big < 0 && small > 0 ? 'les gros vendent, les petits achètent : distribution' :
      big > 0 && small > 0 ? 'gros et petits achètent ensemble' : big < 0 && small < 0 ? 'gros et petits vendent ensemble' : 'flux équilibré';
    return [l1, [`${N} bougies : ${txt}`, {txt: `gros ${Panel.big(big)} $`, col: Panel.SZ_COL3[2]}, {txt: `moyens ${Panel.big(mid)} $`, col: Panel.SZ_COL3[1]}, {txt: `petits ${Panel.big(small)} $`, col: Panel.SZ_COL3[0]}]];
  }
  static optWin(I, idx) {                                                 // V71 : les 24 dernières bougies, en ne comptant que celles dont les échanges ont été lus
    const w = {n: 0, net: 0, up: 0, dn: 0};
    for (let i = Math.max(0, idx - 23); i <= idx; i++) if (I.optNet[i] != null) { w.n++; w.net += I.optNet[i]; w.up += I.optUp[i] || 0; w.dn -= I.optDn[i] || 0; }
    w.txt = w.n > 1 ? `${w.n} bougies` : '1 bougie lue';
    return w;
  }
  static optNone(I, idx) {                                                // V71 : pourquoi cette bougie n'a pas de barre : en cours, pas encore lue, ou plus vieille que tout ce qui a été lu
    const t = I.times[idx] * 1000;
    return t > (I.optT || 0) - 6e5 ? 'bougie en cours de lecture' : I.optSince && t >= I.optSince ? 'bougie pas encore lue' : 'avant le premier échange lu';
  }
  paneLines(k, I, idx) {
    const o = LT.st.mainOpts || {}, unit = I.unit, pct = (x, d = 2) => (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(d).replace('.', ',') + ' %';
    if (k === 'fund') return [Panel.fundText(I, idx, o.fundMode), Panel.fundAggText(I)];
    if (k === 'optf') {                                                   // V71
      if (!I.optOk) return ['Flux d\'options · première lecture des échanges en cours'];
      const v = I.optNet[idx], W = Panel.optWin(I, idx);
      return [v == null ? 'Flux d\'options · ' + Panel.optNone(I, idx) : `Flux d'options ${Panel.big(v)} $ : paris à la hausse ${Panel.big(I.optUp[idx], false)} $, à la baisse ${Panel.big(-I.optDn[idx], false)} $`,
        `${W.txt} : ${Panel.big(W.net)} $`, 'Chaque pari est compté pour ce qu\'il vaut en Bitcoin (son delta), dans le sens de celui qui était pressé. Échanges de Deribit' + (I.optSince ? ` lus depuis le ${new Date(I.optSince).toLocaleDateString('fr-FR', {day: '2-digit', month: '2-digit', year: '2-digit'})}` : '')];
    }
    if (k === 'oi') {
      const c = I.oi[idx];
      if (!c) return ['Intérêt ouvert · pas de relevé pour cette bougie'];
      const px = (I.close || [])[idx], first = I.oi.find(x => x), code = (I.pos || [])[idx], cf = (I.posConf || [])[idx];
      const l1 = [`Intérêt ouvert ${Panel.big(c[3], false)} ${unit}` + (px ? ` ≈ ${Panel.big(c[3] * px, false)} $` : '')];
      if (c[0]) l1.push(`bougie ${Panel.big(c[3] - c[0])} (${pct(c[3] / c[0] - 1)})`);
      if (code != null) l1.push({txt: Panel.POS_TXT[code] + (code && cf === false ? ' (contre le delta : ordres passifs)' : ''), col: Panel.POS_COL[code]});
      if (idx === I.times.length - 1 && I.oiLive) l1.push('relevé à l\'instant');
      else if (first && idx === I.times.length - 1) l1.push(`depuis le début du graphique ${pct(c[3] / first[3] - 1, 1)}`);
      const S = I.posSum;
      if (!S || !S.bars) return [l1];
      const l2 = [`${S.bars} dernières bougies${S.oiChg != null ? ` (intérêt ouvert ${pct(S.oiChg, 1)})` : ''}`];
      [[1, S.longsOpen], [2, S.shortsOpen], [3, S.shortsClose], [4, S.longsClose]].forEach(([cd, v]) => { if (v) l2.push({txt: `${Panel.POS_TXT[cd]} ${Panel.big(v)}`, col: Panel.POS_COL[cd], strong: cd === S.dominant}); });
      return [l1, l2];
    }
    const usd = o.deltaUnit === 'usd' && Array.isArray(I.deltaUsd), su = o.deltaUnit === 'usd' && Array.isArray(I.spotDeltaUsd), u = usd ? '$' : unit, UP = '#26c281', DN = '#ff4d6d';
    const when = i => new Date(I.times[i] * 1000).toLocaleString('fr-FR', {timeZone: 'Europe/Paris', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
    if (k === 'liq') {                                                    // V55
      if (!I.liqOk) return ['Liquidations · pas encore de relevé : le terminal les note à partir de maintenant'];
      const LL = I.liqLong, LS = I.liqShort, lo = LL[idx], sh = LS[idx];
      const l1 = [lo == null ? 'Liquidations · bougie avant le premier relevé' : `Liquidations · longs liquidés ${Panel.big(lo, false)} $ (ventes forcées) · shorts liquidés ${Panel.big(sh, false)} $ (achats forcés)`];
      const NB = Math.min(24, idx + 1);
      let sl = 0, ss = 0, bi = null;
      for (let i = idx - NB + 1; i <= idx; i++) { const a = LL[i] || 0, b = LS[i] || 0; sl += a; ss += b; if (a + b > 0 && (bi == null || a + b > (LL[bi] || 0) + (LS[bi] || 0))) bi = i; }
      const l2 = [`${NB} bougies : longs ${Panel.big(sl, false)} $, shorts ${Panel.big(ss, false)} $`];
      if (bi != null) l2.push(`la plus forte à ${when(bi)}`);
      l2.push(`${(I.liqEx || []).join(' + ')} · notées par le terminal depuis le ${new Date(I.liqSince).toLocaleDateString('fr-FR', {day: '2-digit', month: '2-digit', year: '2-digit'})} (pas de barre : aucune liquidation, ou terminal éteint)`);
      if ((I.liqEx || []).includes('Binance')) l2.push('Binance n\'envoie qu\'une liquidation par seconde : pendant une cascade, son total est un minimum');
      return [l1, l2];
    }
    const rs = Panel.cvdReset(I), lab = rs ? {['1d']: ' du jour', ['1w']: ' de la semaine', ['1M']: ' du mois'}[rs] : '';
    if (k === 'cvd') {                                                    // V55 : le CVD dans sa propre fenêtre
      const cvdM = ['perp', 'spot', 'both'].includes(o.cvdMode) ? o.cvdMode : 'both', DV = usd ? I.deltaUsd : I.delta;
      const l1 = [`CVD${lab}`];
      let pc = null, sc = null;
      if (cvdM !== 'spot') { pc = Panel.cvdLine(I, DV); l1.push({txt: `perpétuel ${Panel.big(pc[idx])} ${u}`, col: Panel.CVD_PERP}); }
      if (cvdM !== 'perp') {
        if (!Array.isArray(I.spotDelta)) l1.push('comptant · chargement…');
        else if (!I.spotOk) l1.push(I.spotErr ? 'comptant · Binance comptant injoignable' : 'comptant · pas de bougie au comptant');
        else { sc = Panel.cvdLine(I, su ? I.spotDeltaUsd : I.spotDelta); l1.push({txt: `comptant ${Panel.big(sc[idx])} ${su ? '$' : unit}`, col: Panel.CVD_SPOT}); }
      }
      if (!(pc && sc) || idx < 3) return [l1];
      const N = Math.min(idx, (I.posSum && I.posSum.bars) || 24), dp = pc[idx] - pc[idx - N], ds = sc[idx] - sc[idx - N];
      const lead = dp > 0 && ds > 0 ? 'comptant et perpétuel achètent ensemble : mouvement sain' : dp < 0 && ds < 0 ? 'comptant et perpétuel vendent ensemble' :
        dp > 0 ? 'le levier achète, le comptant vend : hausse fragile' : 'le comptant achète, le levier vend : les vendeurs à levier s\'exposent';
      return [l1, [`${N} dernières bougies : ${lead}`, 'chaque courbe a sa propre échelle : on compare leurs formes']];
    }
    const spot = k === 'dspot', name = spot ? 'Delta comptant' : 'Delta perpétuel';
    if (spot && !Array.isArray(I.spotDelta)) return [name + ' · chargement…'];
    if (spot && !I.spotOk) return [name + (I.spotErr ? ' · Binance comptant injoignable' : ' · pas de bougie au comptant')];
    if (!spot && !I.realDelta) return ['Delta · volume acheteur agressif inconnu'];
    const DV = spot ? (su ? I.spotDeltaUsd : I.spotDelta) : (usd ? I.deltaUsd : I.delta), v = DV[idx], uu = (spot ? su : usd) ? '$' : unit;
    const l1 = [`${name} ${v == null ? '-' : Panel.big(v) + ' ' + uu}` + (!spot && usd ? (I.deltaExact >= 0.99 ? ' (exact)' : ` (${Math.round(I.deltaExact * 100)} % exact)`) : '')];
    // V53.2 : force de la bougie visée et part du volume, puis le compte des bougies fortes des 24 dernières
    const pw = (spot ? this.spotInfo(I) : this.deltaInfo(I)).pw, x = pw.r[idx], lv = Panel.powerLevel(x);
    if (lv != null) l1.push({txt: `${Panel.POWER_TXT[lv]} : ${x < 10 ? x.toFixed(1).replace('.', ',') : Math.round(x)} × la normale`,
      col: lv >= 2 ? (v >= 0 ? UP : DN) : lv === 1 ? '#cfd3dc' : '#8a90a0', strong: lv >= 2});
    if (!spot) { const di = this.deltaInfo(I), vo = di.vol.get(I.times[idx]), dc = I.delta[idx]; if (vo > 0 && dc != null) l1.push(`${dc >= 0 ? 'achat net' : 'vente nette'} ${Math.round(Math.abs(dc) / vo * 100)} % du volume`); }
    const NB = Math.min(24, idx + 1);
    let fb = 0, fs = 0, bb = null;
    for (let i = idx - NB + 1; i <= idx; i++) {
      const l = Panel.powerLevel(pw.r[i]); if (l == null || l < 2 || DV[i] == null) continue;
      if (DV[i] >= 0) fb++; else fs++;
      if (bb == null || Math.abs(DV[i]) > Math.abs(DV[bb])) bb = i;
    }
    const l2 = [`${NB} bougies : ${fb ? fb + ' achat' + (fb > 1 ? 's' : '') + ' fort' + (fb > 1 ? 's' : '') : 'aucun achat fort'}`, fs ? `${fs} vente${fs > 1 ? 's' : ''} forte${fs > 1 ? 's' : ''}` : 'aucune vente forte'];
    if (bb != null) l2.push({txt: `la plus forte : ${DV[bb] >= 0 ? 'achat' : 'vente'} ${Panel.big(DV[bb])} ${uu} à ${when(bb)}`, col: DV[bb] >= 0 ? UP : DN});
    l2.push({txt: 'barre pâle = faible, vive = forte, verte ou rouge vif = très forte', col: '#8a90a0'});
    return [l1, l2];
  }
  // ---- V43 : repères chiffrés des sous-fenêtres : graduations, lignes « haut » et « bas » (80 % et 20 % des valeurs du graphique) ou seuils fixes
  // du funding, et en tête de fenêtre le niveau (haut, milieu, bas) et la tendance sur 24 bougies (en hausse, stable, en baisse) ----
  static get GRID_N() { return 24; }
  paneGrid(k, I, idx, ok, slot = '') {
    const o = LT.st.mainOpts || {};
    if (k === 'szs' || k === 'szp') {                                    // flux par taille : graduations seulement sur une échelle commune
      const se = o.sizeScale === 'shared' ? this[`sz${k === 'szs' ? 's' : 'p'}0`] : null;
      return se ? {se, fmt: v => Panel.big(v) + ' $', lv: [{v: 0, txt: 'zéro', col: 'rgba(180,186,200,.55)'}], tags: []} : null;
    }
    if (!ok || idx < 1) return null;
    const L = I.times.length - 1;
    const key = [k, I.symbol, I.tf, L, I.times[L], idx, JSON.stringify(I.oi[L]), I.delta[L], (I.funding || [])[L], o.oiMode, o.cvdMode, o.deltaCvd, o.deltaUnit,
      o.cvdReset, o.fundMode, !!this.oiS, !!this.oiH, !!this.cvdS, !!this.spS, !!this.dS, !!this.fdS, !!this.fdC, !!this.sdS, !!this.lqS,
      (I.spotDelta || []).length, (I.spotDelta || [])[L], I.liqRev, !!this.ofS, !!this.ofC, (I.optNet || [])[L], I.optT, o.optMode].join('|');
    const c = this._pg || (this._pg = {}), ck = k + slot;              // V53 : une mémoire pour les lignes (dernière bougie), une pour la lecture (croix)
    if (!c[ck] || c[ck].key !== key) c[ck] = {key, g: this.computePaneGrid(k, I, idx, o)};
    const g = c[ck].g;
    if (!g) return null;
    g.se = this[g.sel];
    return g.se ? g : null;
  }
  computePaneGrid(k, I, idx, o) {
    const N = Math.min(Panel.GRID_N, idx), q = (srt, x) => srt[Math.min(srt.length - 1, Math.max(0, Math.round(x * (srt.length - 1))))];
    const sg = (x, d) => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(d).replace('.', ',');
    const hist = vals => { const h = []; for (let i = 0; i <= idx; i++) if (vals[i] != null && !isNaN(vals[i])) h.push(vals[i]); return h.sort((a, b) => a - b); };
    // niveau : part des bougies du graphique (jusqu'à la bougie visée) plus basses que la valeur visée
    const level = (vals, name) => {
      const srt = hist(vals), v = vals[idx];
      if (srt.length < 30 || v == null) return null;
      let below = 0; for (const x of srt) if (x < v) below++;
      const r = below / srt.length, w = r >= 0.8 ? 'haut' : r <= 0.2 ? 'bas' : 'milieu';
      const pc = Math.round(r * 100), where = pc <= 0 ? `au plus bas des ${srt.length} bougies` : pc >= 100 ? `au plus haut des ${srt.length} bougies` :
        `${w} : plus haut que ${pc} % des ${srt.length} bougies`;                 // V53.2 : formulé simplement
      return {p20: q(srt, 0.2), p80: q(srt, 0.8), tag: {txt: `${name} ${where}`, short: `${name} ${w}`,
        col: w === 'haut' ? '#ffb74d' : w === 'bas' ? '#6ec8ff' : '#aab0bd', strong: true}};
    };
    // tendance : variation sur N bougies comparée à la variation habituelle sur N bougies (médiane) : moins de la moitié = stable
    const trend = (chg, fmt) => {
      if (N < 3) return null;
      const now = chg(idx), abs = [];
      for (let i = N; i <= idx; i++) { const x = chg(i); if (x != null && !isNaN(x)) abs.push(Math.abs(x)); }
      if (now == null || isNaN(now) || abs.length < 20) return null;
      abs.sort((a, b) => a - b);
      const med = q(abs, 0.5), big = q(abs, 0.9);
      const w = Math.abs(now) <= 0.5 * med ? 'stable' : now > 0 ? (now >= big ? 'forte hausse' : 'en hausse') : (-now >= big ? 'forte baisse' : 'en baisse');
      return {txt: `${w} sur ${N} bougies (${fmt(now)})`, short: `${w} (${fmt(now)})`, col: w === 'stable' ? '#aab0bd' : now > 0 ? '#26c281' : '#ff4d6d'};
    };
    const tags = [], lv = [];
    const pushLevel = (Lv, lines = true) => { if (!Lv) return; tags.push(Lv.tag); if (lines) lv.push({v: Lv.p80, txt: 'haut', col: 'rgba(255,183,77,.8)'}, {v: Lv.p20, txt: 'bas', col: 'rgba(110,200,255,.8)'}); };   // V55 : sans lignes pour l'intérêt ouvert et le CVD
    if (k === 'oi') {
      const C = I.oi.map(c => c ? c[3] : null);
      const T = trend(i => C[i] && C[i - N] ? C[i] / C[i - N] - 1 : null, x => sg(x * 100, 2) + ' %');
      if (this.oiH) {                                                    // variation par bougie : seuils des 10 % plus fortes entrées et sorties
        const ch = I.oi.map(c => c && c[0] != null ? c[3] - c[0] : null), a = hist(ch.map(x => x == null ? null : Math.abs(x)));
        if (a.length >= 30) { const b = q(a, 0.9); lv.push({v: b, txt: 'forte entrée', col: 'rgba(79,195,247,.8)'}, {v: -b, txt: 'forte sortie', col: 'rgba(255,166,77,.8)'}, {v: 0, txt: 'zéro', col: 'rgba(180,186,200,.5)'}); }
        if (T) tags.push(T);
        return {sel: 'oiH', fmt: v => Panel.big(v), lv, tags};
      }
      const Lv = level(C, 'niveau');
      pushLevel(Lv, false); if (T) tags.push(T);
      return {sel: 'oiS', fmt: v => Panel.big(v, false), lv, tags};
    }
    if (k === 'delta' || k === 'dspot' || k === 'cvd') {
      const usd = o.deltaUnit === 'usd' && Array.isArray(I.deltaUsd), DV = usd ? I.deltaUsd : I.delta, u = usd ? ' $' : '';
      const SV = o.deltaUnit === 'usd' && Array.isArray(I.spotDeltaUsd) ? I.spotDeltaUsd : I.spotDelta;
      const sums = V => { const ps = [0]; for (let i = 0; i < I.times.length; i++) ps.push(ps[i] + (V[i] || 0)); return i => i >= N ? ps[i + 1] - ps[i + 1 - N] : null; };
      const fmt = v => Panel.big(v) + u;
      if (k === 'cvd') {                                                 // V55 : le CVD perpétuel en priorité, sinon le comptant
        if (!this.cvdS && !this.spS) return null;
        const perp = !!this.cvdS, V = perp ? DV : SV, line = Panel.cvdLine(I, V);
        pushLevel(level(line, perp ? 'CVD perp' : 'CVD comptant'), false);
        const T = trend(sums(V), fmt); if (T) tags.push(this.cvdS && this.spS ? {...T, txt: 'perp ' + T.txt, short: 'perp ' + T.short} : T);
        if (this.cvdS && this.spS && Array.isArray(SV)) { const T2 = trend(sums(SV), fmt); if (T2) tags.push({...T2, txt: 'comptant ' + T2.txt, short: 'comptant ' + T2.short}); }
        return {sel: perp ? 'cvdS' : 'spS', fmt, lv, tags};
      }
      const V = k === 'dspot' ? SV : DV;
      if (!Array.isArray(V)) return null;
      lv.push({v: 0, txt: 'zéro', col: 'rgba(180,186,200,.45)', noAxis: true});   // V53.2 : « fort » et « très fort » sont des lignes qui suivent la normale
      const T = trend(sums(V), fmt); if (T) tags.push(T);
      return {sel: k === 'dspot' ? 'sdS' : 'dS', fmt, lv, tags};
    }
    if (k === 'optf') {                                                    // V71 : par bougie, ou cumulé : le zéro, et la tendance sur 24 bougies
      if (!Array.isArray(I.optNet) || (!this.ofS && !this.ofC)) return null;
      const ps = [0]; I.optNet.forEach((v, i) => ps.push(ps[i] + (v || 0)));
      const T = trend(i => (i >= N && I.optNet[i - N + 1] != null ? ps[i + 1] - ps[i + 1 - N] : null), v => Panel.big(v) + ' $'); if (T) tags.push(T);
      return {sel: this.ofS ? 'ofS' : 'ofC', fmt: v => Panel.big(v) + ' $', lv: [{v: 0, txt: 'zéro', col: 'rgba(180,186,200,.45)', noAxis: true}], tags};
    }
    if (k === 'liq') return {sel: 'lqS', fmt: v => Panel.big(Math.abs(v), false) + ' $', lv: [{v: 0, txt: 'zéro', col: 'rgba(180,186,200,.45)', noAxis: true}], tags: []};
    if (k === 'fund') {
      const F = I.funding || [], an = o.fundMode === 'an', cum = o.fundMode === 'cum' && this.fdC, m = an ? 1095 : 1;
      if (cum) {
        pushLevel(level(I.fundCum || [], 'niveau'));
        return {sel: 'fdC', fmt: v => sg(v, 3) + ' %', lv, tags};
      }
      const fmt = v => sg(v, an ? 1 : 4) + ' %';
      // seuils fixes (par 8 h) : 0,01 % est le taux de base de Binance ; 0,03 % et plus : acheteurs à levier nombreux ; −0,01 % et moins : vendeurs nombreux
      lv.push({v: 0.03 * m, txt: 'élevé', col: 'rgba(38,166,154,.85)'}, {v: 0.01 * m, txt: 'normal', col: 'rgba(170,176,189,.7)', noAxis: true},   // V54 : 2 étiquettes, pas 4
        {v: 0, txt: 'zéro', col: 'rgba(170,176,189,.45)', noAxis: true}, {v: -0.01 * m, txt: 'négatif fort', col: 'rgba(239,83,80,.85)'});
      const Lv = level(F, 'niveau'); if (Lv) tags.push(Lv.tag);
      const T = trend(i => F[i] != null && F[i - N] != null ? F[i] - F[i - N] : null, x => sg(x * m, an ? 1 : 4) + ' %'); if (T) tags.push(T);
      return {sel: 'fdS', fmt, lv, tags};
    }
    return null;
  }
  // V53 : lecture chiffrée en tête de chaque fenêtre (texte de la page, plus net que le dessin) : la bougie visée par la croix et le résumé ;
  // grand écran : le niveau et la tendance dans la première ligne ; téléphone : à la place de la deuxième
  headPanes(L) {
    const S = this.stack, panes = this.panes();
    if (!S || !panes.length) return;
    const st = LT.st, I = st.ind;
    const ok = !!(I && I.ready && I.symbol === L.d.symbol && I.tf === L.d.tf);
    let idx = ok ? I.times.length - 1 : -1;
    if (ok && this.crossT != null) { const k = I.times.indexOf(this.crossT); if (k >= 0) idx = k; }
    const Z = st.size, zok = !!(Z && Z.ready && Z.symbol === L.d.symbol && Z.tf === L.d.tf);
    let zi = zok ? Z.times.length - 1 : -1;
    if (zok && this.crossT != null) { const k = Z.times.indexOf(this.crossT); if (k >= 0) zi = k; }
    panes.forEach(k => {
      const sz = k === 'szs' || k === 'szp';
      const lines = sz ? (zok ? Panel.sizeLines(k, Z, zi) : [(k === 'szs' ? 'Spot' : 'Perpétuel') + ' · par taille d\'ordre · chargement…']) :
        !ok || (k === 'fund' && !Array.isArray(I.funding)) || (k === 'liq' && !Array.isArray(I.liqLong)) || (k === 'optf' && !Array.isArray(I.optNet)) ? [Panel.HEAD_NAME[k] + ' · chargement…'] : this.paneLines(k, I, idx);
      const G = this.paneGrid(k, I, sz ? zi : idx, sz ? zok : ok, 'H');   // V43 : niveau et tendance
      // V54 : tête courte (nom, valeur, verdict ; puis une phrase), la lecture complète d'avant reste au survol
      const tx = ln => typeof ln === 'string' ? ln : (ln || []).map(p => typeof p === 'string' ? p : p.txt).join(' · ');
      const tip = lines.filter(Boolean).map(tx).concat(G && G.tags.length ? [G.tags.map(g => g.txt).join(' · ')] : []).join('\n');
      const hd = this.paneHead(k, I, idx, Z, zi, G, ok, zok);
      S.head(k, [hd.r1.filter(Boolean), (hd.r2 || []).filter(Boolean)], tip);
    });
  }
  // V54 : en tête de chaque fenêtre, l'essentiel : r1 = nom, valeur, verdict en couleur ; r2 = une phrase sur les dernières bougies
  static get HEAD_NAME() { return {delta: 'Delta perp', dspot: 'Delta comptant', cvd: 'CVD', oi: 'Intérêt ouvert', liq: 'Liquidations', fund: 'Funding', optf: 'Flux d\'options', szs: 'Flux spot', szp: 'Flux perpétuel'}; }
  deltaStrong(I, idx, DV, spot = false) {                                  // achats et ventes forts des 24 dernières bougies
    const pw = (spot ? this.spotInfo(I) : this.deltaInfo(I)).pw, NB = Math.min(24, idx + 1);
    let fb = 0, fs = 0;
    for (let i = idx - NB + 1; i <= idx; i++) { const l = Panel.powerLevel(pw.r[i]); if (l == null || l < 2 || DV[i] == null) continue; if (DV[i] >= 0) fb++; else fs++; }
    return {NB, fb, fs};
  }
  paneHead(k, I, idx, Z, zi, G, ok, zok) {
    const o = LT.st.mainOpts || {}, name = {txt: Panel.HEAD_NAME[k], k: 'name'}, UP = '#26c281', DN = '#ff4d6d', NT = '#aab0bd';
    const val = (txt, col) => ({txt, col, k: 'val'}), chip = (txt, col) => ({txt, col: col || NT, k: 'chip'});
    const tags = (G && G.tags || []).map(g => ({txt: g.short || g.txt, col: g.col}));
    const f = (x, d) => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(d).replace('.', ',') + ' %';
    if (k === 'szs' || k === 'szp') {
      const M = zok && Z[k === 'szs' ? 'spot' : 'perp'];
      if (!M) return {r1: [name, val('chargement…')]};
      if (!M.ok) return {r1: [name, val(M.why || 'indisponible')]};
      const first = Z.times.findIndex((_, i) => M.delta.some(c => c[i] != null)), N = Math.min(24, zi - Math.max(0, first));
      if (N < 3) return {r1: [name, val('pas encore assez de bougies')]};
      const D = cl => { let a = 0; for (let i = zi - N + 1; i <= zi; i++) a += cl.reduce((x, c) => x + (M.delta[c][i] || 0), 0); return a; };
      const big = D([3, 4]), mid = D([2]), small = D([0, 1]);
      const v = big > 0 && small < 0 ? ['accumulation', UP, 'les gros achètent ce que vendent les petits'] : big < 0 && small > 0 ? ['distribution', DN, 'les gros vendent aux petits'] :
        big > 0 && small > 0 ? ['tout le monde achète', UP, 'gros et petits achètent ensemble'] : big < 0 && small < 0 ? ['tout le monde vend', DN, 'gros et petits vendent ensemble'] : ['équilibré', NT, 'aucun groupe ne domine'];
      return {r1: [name, val(`gros ${Panel.big(big)} $`, big >= 0 ? UP : DN), chip(v[0], v[1])],
        r2: [`${N} bougies : ${v[2]}`, {txt: `moyens ${Panel.big(mid)} $`, col: Panel.SZ_COL3[1]}, {txt: `petits ${Panel.big(small)} $`, col: Panel.SZ_COL3[0]}]};
    }
    if (!ok) return {r1: [name, val('chargement…')]};
    if (k === 'oi') {
      const c = I.oi[idx], code = (I.pos || [])[idx], S = I.posSum;
      if (!c) return {r1: [name, val('pas de relevé pour cette bougie')]};
      return {r1: [name, val(`${Panel.big(c[3], false)} ${I.unit}`), code != null ? chip(Panel.POS_TXT[code], Panel.POS_COL[code]) : null],
        r2: [S && S.bars && S.dominant != null ? {txt: `${S.bars} bougies : ${Panel.POS_TXT[S.dominant]} dominent`, col: Panel.POS_COL[S.dominant]} : null, ...tags]};
    }
    if (k === 'optf') {                                                    // V71 : de quel côté penchent les paris de cette bougie, et des 24 dernières
      if (!Array.isArray(I.optNet)) return {r1: [name, val('chargement…')]};
      if (!I.optOk) return {r1: [name, val(I.optPast == null ? 'indisponible' : 'première lecture en cours')], r2: ['les échanges des derniers jours arrivent un par un']};
      const v = I.optNet[idx], X = this.optInfo(I), x = X.pw.r[idx], lv = Panel.powerLevel(x), W = Panel.optWin(I, idx);
      if (v == null) return {r1: [name, val(Panel.optNone(I, idx))], r2: I.optSince ? [`lus depuis le ${new Date(I.optSince).toLocaleDateString('fr-FR', {day: '2-digit', month: '2-digit'})}`] : []};
      const {net, up, dn} = W, cum = this.ofC ? X.cum[idx] : null, now = cum != null ? cum : v, lean = up + dn > 0 ? net / (up + dn) : 0;
      return {r1: [name, val(`${Panel.big(now)} $`, now > 0 ? UP : now < 0 ? DN : NT),
        lv != null && lv >= 2 && v ? chip(`${v > 0 ? 'gros paris à la hausse' : 'gros paris à la baisse'} · ${x < 10 ? x.toFixed(1).replace('.', ',') : Math.round(x)} × la normale`, v > 0 ? UP : DN) :
          chip(`${W.txt} : ${Math.abs(lean) < 0.05 ? 'les paris s\'équilibrent' : `${W.n > 1 ? 'penchent' : 'penche'} à la ${lean > 0 ? 'hausse' : 'baisse'}`}`, Math.abs(lean) < 0.05 ? NT : lean > 0 ? UP : DN)],
        r2: [`${W.txt} : ${Panel.big(up, false)} $ à la hausse, ${Panel.big(dn, false)} $ à la baisse`]};
    }
    if (k === 'fund') {
      const F = I.funding || [], v = F[idx];
      if (!Array.isArray(I.funding)) return {r1: [name, val('chargement…')]};
      if (v == null) return {r1: [name, val('pas de versement pour cette bougie')]};
      const cum = o.fundMode === 'cum' && Array.isArray(I.fundCum), an = o.fundMode === 'an';
      const main = cum ? `${f((I.fundCum[idx] || 0), 3)} cumulé` : an ? `${f(v * 1095, 1)} par an` : `${f(v, 4)} / 8 h`;
      const ch = v >= 0.03 ? chip('acheteurs à levier nombreux', '#ffb74d') : v <= -0.01 ? chip('vendeurs à levier nombreux', '#6ec8ff') : v < 0 ? chip('les vendeurs paient', '#6ec8ff') : chip('neutre');
      const est = I.fundEst != null && idx >= I.fundEst && I.fundNext ? (() => { const left = Math.max(0, I.fundNext - LT.serverNow()); return `versement dans ${Math.floor(left / 3.6e6)} h ${String(Math.floor(left % 3.6e6 / 6e4)).padStart(2, '0')}`; })() : '';
      return {r1: [name, val(main, v >= 0 ? Panel.FUND_UP : Panel.FUND_DN), ch],
        r2: [an || cum ? `${f(v, 4)} / 8 h` : `${f(v * 1095, 1)} par an`, I.fundAvg7 != null ? `moyenne 7 j ${f(I.fundAvg7, 4)}` : null, est || null]};
    }
    const usd = o.deltaUnit === 'usd' && Array.isArray(I.deltaUsd), u = usd ? '$' : I.unit;
    const sumN = (V, n) => { let x = 0; for (let i = idx - n + 1; i <= idx; i++) x += (V[i] || 0); return x; };
    if (k === 'liq') {                                                    // V55 : longs liquidés (ventes forcées) et shorts liquidés (achats forcés)
      if (!Array.isArray(I.liqLong)) return {r1: [name, val('chargement…')]};
      if (!I.liqOk) return {r1: [name, val('pas encore de relevé')], r2: ['le terminal note chaque liquidation à partir de maintenant']};
      const LL = I.liqLong, LS = I.liqShort, lo = LL[idx], sh = LS[idx];
      if (lo == null) return {r1: [name, val('avant le premier relevé')], r2: [`relevés depuis le ${new Date(I.liqSince).toLocaleDateString('fr-FR', {day: '2-digit', month: '2-digit'})}`]};
      const tot = [];                                                     // cascade : au moins 5 fois la médiane des bougies qui ont des liquidations
      for (let i = 0; i <= idx; i++) { const x = (LL[i] || 0) + (LS[i] || 0); if (x > 0) tot.push(x); }
      tot.sort((a, b) => a - b);
      const med = tot.length >= 20 ? tot[tot.length >> 1] : null, here = (lo || 0) + (sh || 0);
      const ch = med && here >= 5 * med ? chip(lo >= sh ? 'cascade de longs' : 'cascade de shorts', lo >= sh ? DN : UP) : null;
      const NB = Math.min(24, idx + 1);
      return {r1: [name, val(`longs ${Panel.big(lo, false)} $`, lo ? DN : NT), val(`shorts ${Panel.big(sh, false)} $`, sh ? UP : NT), ch],
        r2: [`${NB} bougies : longs ${Panel.big(sumN(LL, NB), false)} $, shorts ${Panel.big(sumN(LS, NB), false)} $`, {txt: (I.liqEx || []).join(' + '), col: NT}]};
    }
    if (k === 'cvd') {                                                    // V55 : le CVD a sa fenêtre ; les deux courbes, chacune sur son échelle
      const su = o.deltaUnit === 'usd' && Array.isArray(I.spotDeltaUsd), DV = usd ? I.deltaUsd : I.delta, SV = su ? I.spotDeltaUsd : I.spotDelta;
      const pc = this.cvdS ? Panel.cvdLine(I, DV) : null, sc = this.spS && I.spotOk ? Panel.cvdLine(I, SV) : null;
      if (!pc && !sc) return {r1: [name, val(this.spS || !Array.isArray(I.spotDelta) ? 'chargement…' : 'indisponible')]};
      const r1 = [name];
      if (pc) r1.push(val(`perp ${Panel.big(pc[idx])} ${u}`, Panel.CVD_PERP));
      if (sc) r1.push(val(`comptant ${Panel.big(sc[idx])} ${su ? '$' : I.unit}`, Panel.CVD_SPOT));
      if (pc && sc && idx >= 3) {
        const N = Math.min(idx, 24), dp = pc[idx] - pc[idx - N], ds = sc[idx] - sc[idx - N];
        r1.push(dp > 0 && ds > 0 ? chip('achat commun', UP) : dp < 0 && ds < 0 ? chip('vente commune', DN) : dp > 0 ? chip('le levier achète, le comptant vend', '#ffb74d') : chip('le comptant achète, le levier vend', '#6ec8ff'));
      }
      return {r1, r2: tags};
    }
    const spot = k === 'dspot', su = o.deltaUnit === 'usd' && Array.isArray(I.spotDeltaUsd);
    if (spot && !Array.isArray(I.spotDelta)) return {r1: [name, val('chargement…')]};
    if (spot && !I.spotOk) return {r1: [name, val(I.spotErr ? 'Binance comptant injoignable' : 'pas de bougie au comptant')]};
    if (!spot && !I.realDelta) return {r1: [name, val('volume acheteur agressif inconnu')]};
    const DV = spot ? (su ? I.spotDeltaUsd : I.spotDelta) : (usd ? I.deltaUsd : I.delta), v = DV[idx], uu = (spot ? su : usd) ? '$' : I.unit;
    const x = (spot ? this.spotInfo(I) : this.deltaInfo(I)).pw.r[idx], lv = Panel.powerLevel(x), cnt = this.deltaStrong(I, idx, DV, spot);
    return {r1: [name, val(v == null ? '—' : `${Panel.big(v)} ${uu}`, v == null ? NT : v >= 0 ? UP : DN),
      lv == null ? null : chip(`${Panel.POWER_TXT[lv]}${lv >= 1 ? ` · ${x < 10 ? x.toFixed(1).replace('.', ',') : Math.round(x)} × la normale` : ''}`, lv >= 2 ? (v >= 0 ? UP : DN) : lv === 1 ? '#cfd3dc' : '#8a90a0')],
      r2: [`${cnt.NB} bougies : ${cnt.fb ? cnt.fb + ' achat' + (cnt.fb > 1 ? 's' : '') + ' fort' + (cnt.fb > 1 ? 's' : '') : 'aucun achat fort'}, ${cnt.fs ? cnt.fs + ' vente' + (cnt.fs > 1 ? 's' : '') + ' forte' + (cnt.fs > 1 ? 's' : '') : 'aucune vente forte'}`, ...tags]};
  }
  syncVolume(d) {
    const on = LT.st.mainOpts.vol && d && d.candles && d.candles.length;
    if (!on) { if (this.vol) { this.chart.removeSeries(this.vol); this.vol = null; this.volKey = ''; } return; }
    const t = this.th(), hexA = (c, a) => /^#[0-9a-f]{6}$/i.test(c) ? `rgba(${parseInt(c.slice(1, 3), 16)},${parseInt(c.slice(3, 5), 16)},${parseInt(c.slice(5, 7), 16)},${a})` : c;
    if (!this.vol) {
      this.vol = this.chart.addHistogramSeries({priceScaleId: 'vol', priceFormat: {type: 'volume'}, lastValueVisible: false, priceLineVisible: false});
      this.chart.priceScale('vol').applyOptions({scaleMargins: {top: 0.84, bottom: 0}, visible: false});
      this.volKey = '';
    }
    const cs = d.candles, last = cs[cs.length - 1], base = [d.symbol, d.tf, cs[0][0], LT.st.theme].join('|'), key = [base, cs.length, last[0], last[5]].join('|');
    if (key === this.volKey) return;
    const more = this.volKey && this.volBase === base ? cs.length - this.volN : -1;       // V70 : seulement les dernières barres quand le reste n'a pas bougé
    this.volKey = key; this.volBase = base; this.volN = cs.length;
    const up = hexA(t.up, 0.34), dn = hexA(t.down, 0.22), bar = c => ({time: c[0], value: c[5] || 0, color: c[4] >= c[1] ? up : dn});
    if (more >= 0 && more < 20) { try { cs.slice(-2 - more).forEach(c => this.vol.update(bar(c))); return; } catch (e) { /* barre plus ancienne que la dernière : tout est redonné */ } }
    this.vol.setData(cs.map(bar));
  }
  // evite qu'une etiquette en recouvre une autre (zones, plus hauts / bas, noms de niveaux) : decale vers la droite, derriere celle qui gene
  place(x, y, w, h, limit) {
    const occ = this._occ || (this._occ = []);
    let x0 = x;
    for (let k = 0; k < 6; k++) {
      const hit = occ.find(r => x0 < r.x1 && x0 + w > r.x0 && y - h / 2 < r.y1 && y + h / 2 > r.y0);
      if (!hit) break;
      x0 = hit.x1 + 6;
    }
    if (limit != null && x0 + w > limit) x0 = x;                           // plus de place a droite : on garde la position d'origine
    occ.push({x0, x1: x0 + w, y0: y - h / 2, y1: y + h / 2});
    return x0;
  }
  // comme place(), mais si la ligne est pleine jusqu'au bord, essaie juste au-dessus ou en dessous (etiquettes des plus hauts / bas, V14)
  placeXY(x, y, w, h, limit) {
    const occ = this._occ || (this._occ = []);
    const hits = (x0, yy) => occ.find(r => x0 < r.x1 && x0 + w > r.x0 && yy - h / 2 < r.y1 && yy + h / 2 > r.y0);
    for (const dy of [0, h + 2, -(h + 2), 2 * (h + 2), -2 * (h + 2)]) {
      const yy = y + dy;
      let x0 = x;
      for (let k = 0; k < 6 && hits(x0, yy); k++) x0 = hits(x0, yy).x1 + 6;
      if (!hits(x0, yy) && (limit == null || x0 + w <= limit)) { occ.push({x0, x1: x0 + w, y0: yy - h / 2, y1: yy + h / 2}); return {x: x0, y: yy}; }
    }
    return {x: this.place(x, y, w, h, limit), y};
  }
  // V69 : étiquette fine : fond sombre, repère de couleur à gauche, texte clair (le texte ne porte jamais la couleur)
  pill(x, y, text, col, o = {}) {
    const ctx = this.ctx, hh = o.h || 18, rr = (a, b, w, h, r) => { ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(a, b, w, h, r); else ctx.rect(a, b, w, h); };
    ctx.font = `${o.bold ? 600 : 500} 11px ${Panel.FONT}`;
    const tw = Math.ceil(ctx.measureText(text).width) + 18;
    if (o.right) x -= tw;
    const x0 = Math.round(x), y0 = Math.round(y - hh / 2);
    ctx.fillStyle = o.bg || 'rgba(16,20,29,.93)'; rr(x0, y0, tw, hh, 4); ctx.fill();
    ctx.strokeStyle = Panel.hexA(col, 0.45); ctx.lineWidth = 1; rr(x0 + 0.5, y0 + 0.5, tw - 1, hh - 1, 4); ctx.stroke();
    ctx.fillStyle = col; rr(x0 + 5, y0 + 4, 3, hh - 8, 1.5); ctx.fill();
    ctx.fillStyle = o.fg || '#e8ebf2'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(text, x0 + 12, y0 + hh / 2 + 0.5);
    return {x: x0, w: tw};
  }
  // V69 : toutes les étiquettes du bord droit (idées, zones) ensemble, écartées les unes des autres ; un prix hors de l'écran est annoncé au
  // bord avec une flèche au lieu d'écraser les bougies
  legendRows() {                                                            // place prise par la légende (titre, puis indicateurs), relue deux fois par seconde
    const t = performance.now(), c = this._lgR;
    if (c && t - c.t < 500) return c.rows;
    const el = this.host.querySelector('.legend'), b = this.body.getBoundingClientRect();
    const rows = el && !el.hidden ? [...el.querySelectorAll('.lg-head, .lg-item, .lg-fold')].map(e => { const r = e.getBoundingClientRect(); return {x1: r.right - b.left, y0: r.top - b.top, y1: r.bottom - b.top}; }) : [];
    this._lgR = {t, rows}; return rows;
  }
  drawSide(L, h) {
    const items = this.side || [], ctx = this.ctx, bot = this.candleBottom(h) - 13, right = (this.rightLimit || L.plotW) - 8;
    if (!items.length) return;
    const off = it => it.y < 2 ? '▲ ' : it.y > bot + 11 ? '▼ ' : '';
    ctx.font = '600 11.5px ' + Panel.FONT;
    const left = right - 26 - Math.max(...items.map(it => ctx.measureText(off(it) + it.text).width));
    let top = 13;                                                           // V69 : les étiquettes se posent sous la légende quand elles tomberaient dessus
    this.legendRows().forEach(r => { if (r.x1 + 6 > left && r.y0 < top + 11 && r.y1 + 12 < h * 0.45) top = Math.max(top, r.y1 + 12); });
    LT.placeLabels(items.map(it => ({...it})), 20, top, bot).forEach(it => {
      const o = off(it);
      ctx.globalAlpha = it.fade || 1;
      const b = this.pill(right, it.ly, o + it.text, it.col, {right: true, bold: it.bold});
      if (!o && Math.abs(it.ly - it.y) > 3) { ctx.strokeStyle = Panel.hexA(it.col, 0.55); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(right, it.ly); ctx.lineTo(right + 7, it.y); ctx.stroke(); }
      (this._occ || (this._occ = [])).push({x0: b.x, x1: b.x + b.w, y0: it.ly - 9, y1: it.ly + 9});
      ctx.globalAlpha = 1;
    });
  }
  static PLAN = {entry: '#8fb2ff', stop: '#f2415a', tp: '#14b39c', mute: '#8b95a9', zone: '#fbb315'};
  tag(x, y, text, color, bg, bold, flex) {
    const ctx = this.ctx;
    ctx.font = (bold ? '700 ' : '500 ') + '11px ' + Panel.FONT;
    const tw = ctx.measureText(text).width + 12, th = 17;
    const lim = this._L ? (this.kind === 'main' && this.rightLimit ? this.rightLimit : this._L.plotW) - 6 : null;
    if (flex) ({x, y} = this.placeXY(x, y, tw, th, lim));
    else x = this.place(x, y, tw, th, lim);
    ctx.fillStyle = bg; ctx.beginPath(); (ctx.roundRect ? ctx.roundRect(x, y - th / 2, tw, th, 8) : ctx.rect(x, y - th / 2, tw, th)); ctx.fill();
    ctx.fillStyle = color; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(text, x + 6, y + 0.5);
    return tw;
  }
  drawPools(L, h) {
    const ctx = this.ctx, st = LT.st, {d, plotW} = L, pills = [];
    if (!(st.pools || this.kind === 'liq') || (this.kind === 'liq' && !st.liqOpts.pools)) return;
    const rgba = LT.rgba;
    LT.shownPools(d, this.kind === 'liq').forEach(({p, i}) => {
      const r = this.poolRect(p, L); if (!r) return;
      const col = p.side === 'long' ? LT.COL_L : LT.COL_S;
      const top = p.rank === 1, a = Math.min(0.9, 0.22 + 0.55 * Math.pow(p.rel || 0, 0.8) + (top ? 0.1 : 0));
      const g = ctx.createLinearGradient(r.x0, 0, r.x1, 0);
      g.addColorStop(0, rgba(col, r.edge ? a * 0.55 : 0.02)); g.addColorStop(r.edge ? 0.04 : 0.55, rgba(col, a * (r.edge ? 0.9 : 0.55))); g.addColorStop(1, rgba(col, a));
      ctx.fillStyle = rgba(col, a * 0.1); ctx.fillRect(r.x0, r.yc - r.thick * 0.9, r.len, r.thick * 1.8);
      ctx.fillStyle = g; ctx.fillRect(r.x0, r.yc - r.thick / 2, r.len, r.thick);
      if (r.edge) { ctx.fillStyle = rgba(col, Math.min(1, a + 0.25)); ctx.fillRect(r.x0, r.yc - r.thick / 2, 2, r.thick); }
      if (st.sel && st.sel.type === 'pool' && st.sel.id === i) { ctx.strokeStyle = rgba(col, 1); ctx.lineWidth = 1.5; ctx.strokeRect(r.x0, r.yc - r.thick / 2 - 2, r.len, r.thick + 4); }
      const dist = (p.price / LT.livePrice(d) - 1) * 100;
      const age = p.imp && p.imp.ageH != null ? (p.imp.ageH < 48 ? Math.round(p.imp.ageH) + ' h' : Math.round(p.imp.ageH / 24) + ' j') : '';
      pills.push({y: r.yc, x1: r.x1, col, magnet: top, text: (p.rank && p.rank <= 2 ? 'N°' + p.rank + ' ' : '') + LT.fmtP(p.price) + '  ' + LT.fmtPct(dist) + (p.imp ? '  ·  ' + p.imp.score + '/100' : '') + (age ? '  ·  ' + age : '')});
    });
    LT.placeLabels(pills, 19, 12, h - 30).forEach(it => {
      ctx.font = (it.magnet ? '700 ' : '500 ') + '11px ' + Panel.FONT;
      const x = Math.min(it.x1 + 10, (this.kind === 'main' && this.rightLimit ? this.rightLimit : plotW) - ctx.measureText(it.text).width - 14);
      if (Math.abs(it.ly - it.y) > 2) { ctx.strokeStyle = rgba(it.col, 0.6); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(it.x1, it.y); ctx.lineTo(x, it.ly); ctx.stroke(); }
      this.tag(x, it.ly, it.text, it.magnet ? '#0b0e11' : '#fff', rgba(it.col, it.magnet ? 0.92 : 0.55), it.magnet);
    });
  }
  drawPricePools(L, h) {
    const st = LT.st, d = st.data;
    if (!st.ppools || !d || !d.liquidity || !d.liquidity.pricePools) return;
    const ctx = this.ctx, plotW = L.plotW, price = LT.livePrice(d), items = [];
    const near = d.liquidity.pricePools.filter(p => p.score >= 65 || (p.rank && p.rank <= 2)).sort((a, b) => Math.abs(a.price - price) - Math.abs(b.price - price)).slice(0, 8);
    near.forEach(p => {
      const y = this.series.priceToCoordinate(p.price);
      if (y == null || y < 4 || y > h - 4) return;
      const col = p.side === 'long' ? LT.COL_L : LT.COL_S;
      ctx.strokeStyle = LT.rgba(col, 0.55); ctx.lineWidth = 1; ctx.setLineDash([2, 4]);
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(plotW, y); ctx.stroke(); ctx.setLineDash([]);
      const age = p.imp && p.imp.ageH != null ? (p.imp.ageH < 48 ? Math.round(p.imp.ageH) + ' h' : Math.round(p.imp.ageH / 24) + ' j') : '';
      items.push({y, col, text: `${p.rank && p.rank <= 2 ? 'N°' + p.rank + ' ' : ''}${p.src} ${LT.fmtP(p.price)}${p.imp ? ' · ' + p.imp.score + '/100' : ''}${age ? ' · ' + age : ''}`});
    });
    LT.placeLabels(items.map(it => ({...it})), 16, 12, h - 30).forEach(it => {
      this.tag(8, it.ly, it.text, '#e6e8ee', LT.rgba(it.col, 0.38), false, true);
    });
  }
  drawGex(L, h) {
    // V26 : gamma des options BTC. Barres par prix d'exercice au bord gauche (bleu : les options freinent le prix, orange : elles l'accélèrent),
    // plafond, plancher, bascule, aimant, et V38 : max pain, mouvement attendu 24 h, zones au bord droit. V69 : mêmes noms et mêmes couleurs que
    // la vue Gamma, étiquettes courtes ; la lecture (freine ou accélère) est dans la légende du graphique.
    const st = LT.st, g = L.d.gex, mo = st.mainOpts;
    if (!mo.gex || st.symbol !== 'BTCUSDT' || !g || g.error || !g.levels) return;
    const ctx = this.ctx, plotW = this.kind === 'main' && this.rightLimit ? Math.max(200, this.rightLimit) : L.plotW, Y = v => this.series.priceToCoordinate(v);
    const fade = g.stale ? 0.45 : 1, bottom = h - 30;
    // V39.1 : zones en fine bande au bord droit (en fond d'écran, elles ressemblaient à une position ouverte) ; coupées par défaut
    if (mo.gexZones === true) (g.zones || []).forEach(z => {
      if (!z.sign) return;
      const yt = Y(z.hi), yb = Y(z.lo), a = yt == null ? 0 : yt, b = yb == null ? h : yb;
      if (b < 0 || a > h) return;
      ctx.fillStyle = LT.rgba(z.sign > 0 ? [67, 134, 247] : [231, 102, 36], 0.6 * fade);
      ctx.fillRect(plotW - 7, Math.max(0, a), 5, Math.min(h, b) - Math.max(0, a));
    });
    const strikes = (g.strikes || []).map(x => ({...x, y: Y(x.strike)})).filter(x => x.y != null && x.y > 0 && x.y < h - 24);
    const split = mo.gexBars === 'split', barMax = Math.min(90, plotW * 0.12);
    const mx = Math.max(1, ...strikes.map(x => split ? Math.max(Math.abs(x.calls), Math.abs(x.puts)) : Math.abs(x.net)));
    ctx.globalAlpha = 0.75 * fade;
    strikes.forEach(x => {
      if (split) {
        [[x.calls, -3], [x.puts, 1]].forEach(([v, dy]) => { ctx.fillStyle = v > 0 ? '#4386f7' : '#e76624'; if (v) ctx.fillRect(0, x.y + dy, Math.max(1, barMax * Math.abs(v) / mx), 3); });   // V71 : la couleur suit l'effet (mesuré, un call peut accélérer)
      } else {
        ctx.fillStyle = x.net >= 0 ? '#4386f7' : '#e76624'; ctx.fillRect(0, x.y - 2, Math.max(1, barMax * Math.abs(x.net) / mx), 4);
      }
    });
    ctx.globalAlpha = fade;
    const COL = Panel.GEX_COL, ESS = ['callwall', 'putwall', 'flip', 'absgamma', 'accel', 'emup', 'emdn'], all = mo.gexLevels === 'all';
    const labels = [];
    g.levels.forEach(k => {
      if (!all && !ESS.includes(k.kind) && !(k.kind === 'strike' && k.vwap && k.vwap.length)) return;
      const y = Y(k.price);
      if (y == null || y < 0 || y > h - 24) return;
      const em = k.kind === 'emup' || k.kind === 'emdn';
      if (em && mo.optc) return;                                           // V71 : l'éventail dit la même chose, en mieux
      ctx.strokeStyle = COL[k.kind] || COL.strike; ctx.lineWidth = k.kind === 'strike' || em ? 1 : 1.4;
      ctx.setLineDash(k.kind === 'flip' ? [] : k.kind === 'strike' ? [1, 4] : em ? [2, 4] : [7, 4]);
      ctx.beginPath(); ctx.moveTo(barMax + 4, y); ctx.lineTo(plotW, y); ctx.stroke();
      if (k.kind === 'strike' && !all && !(k.vwap && k.vwap.length)) return;
      const conf = k.kind === 'strike' && k.vwap && k.vwap.length ? ` ≈ ${k.vwap[0].name}` : '';
      labels.push({y, c: COL[k.kind] || COL.strike, t: `${Panel.GEX_NAME[k.kind] || 'Palier'} ${LT.fmtP(k.price)}${conf}`});
    });
    ctx.setLineDash([]);
    // la légende du graphique (en haut à gauche) ne doit pas cacher une étiquette : celles qui tombent à sa hauteur passent à sa droite
    const lgEl = this.host && this.host.querySelector('.legend'), cv = ctx.canvas.getBoundingClientRect();
    const lg = lgEl && !lgEl.hidden && lgEl.offsetHeight ? lgEl.getBoundingClientRect() : null;
    const lgBox = lg ? {top: lg.top - cv.top - 10, bot: lg.bottom - cv.top + 10, right: lg.right - cv.left + 8} : null;
    VIZ.spread(labels, 20, 12, bottom).forEach(it => { it.x = lgBox && it.ly >= lgBox.top && it.ly <= lgBox.bot ? Math.max(barMax + 8, lgBox.right) : barMax + 8; });
    VIZ.pills(ctx, labels, 0, '600 11px ' + Panel.FONT, true);
    if (g.stale) this.tag(barMax + 8, 14, 'Options : lecture de plus de 30 minutes', '#fff', 'rgba(90,96,112,.85)', false, true);
    ctx.globalAlpha = 1;
  }
  static get GEX_COL() { return {callwall: '#22b8cf', putwall: '#22b8cf', flip: '#fbb315', strike: '#7c879d', absgamma: '#9887ef', maxpain: '#9887ef', emup: '#7c879d', emdn: '#7c879d', accel: '#e76624'}; }
  static get GEX_NAME() { return {accel: 'Accélérateur', callwall: 'Plafond', putwall: 'Plancher', flip: 'Bascule', strike: 'Palier', absgamma: 'Aimant', maxpain: 'Max pain', emup: 'Haut attendu 24 h', emdn: 'Bas attendu 24 h'}; }
  static gexLines(g) {                                                    // pour la légende du graphique : la lecture, puis le détail (au survol)
    const n = (v, d = 1) => LT.num(Math.abs(v), d), m = v => `${n(v / 1e6, 0)} M$`, s = g.sign;
    const f2 = (g.flows || []).find(f => f.pct === 2), flow = v => `${v > 0 ? 'achètent' : 'vendent'} ${m(v)}`;
    const src = (g.sources || []).map(x => x.ex).join(', '), scope = {all: 'toutes les échéances', week: 'les 7 prochains jours', front: 'la prochaine échéance'}[g.scope] || '';
    return [s > 0 ? 'freinent le prix' : s < 0 ? 'accélèrent le prix' : 'effet neutre',
      [g.flip != null && g.flipDistPct != null ? `Le prix est ${g.flipDistPct >= 0 ? 'au-dessus' : 'en dessous'} de la bascule (${n(g.flipDistPct)} %).` : '', f2 ? `S'il monte de 2 %, les vendeurs d'options ${flow(f2.up)} ; s'il baisse de 2 %, ils ${flow(f2.down)}.` : '',
        g.em && g.em.day ? `Mouvement attendu en 24 h : ± ${n(g.em.day.pct)} %.` : '', src ? `Calcul : ${scope}, ${src}.` : '',
        g.measured ? `Positions des vendeurs d'options mesurées sur tous leurs échanges (${n(g.known * 100, 0)} % connu).` : 'Sens des positions supposé (convention habituelle), pas mesuré.'].filter(Boolean).join(' '), g.measured ? 'mesuré' : 'supposé'];
  }
  // V71 : éventail des prix attendus, à droite de la dernière bougie : huit chances sur dix (clair), une sur deux (plus marqué), d'après ce que
  // paient les options pour chaque prix. Il part du prix en direct ; entre deux dates calculées, l'écart grandit comme la racine du temps.
  drawOptCone(L, h) {
    const st = LT.st, O = st.optc, ctx = this.ctx; this.coneAt = null;
    if (!st.mainOpts.optc || st.symbol !== 'BTCUSDT' || !O || !O.cone || !O.cone.length || !(O.spot > 0)) return;
    const live = LT.livePrice(L.d), k = live / O.spot, t0 = LT.serverNow(), cs = L.d.candles, last = cs[cs.length - 1][0], per = LT.TF_SEC[st.tf] || 3600, xr = (this.rightLimit || L.plotW) - 2;
    const P = [[t0, live, live, live, live, live], ...O.cone.filter(c => c[0] > t0).map(c => [c[0], ...c.slice(1).map(v => v * k)])];
    const at = t => {                                                     // [10 %, 25 %, 50 %, 75 %, 90 %] à l'heure t
      if (t <= t0) return P[0].slice(1);
      const i = P.findIndex(p => p[0] >= t); if (i < 1) return null;
      const a = P[i - 1], b = P[i], w = (Math.sqrt(t - t0) - Math.sqrt(a[0] - t0)) / (Math.sqrt(b[0] - t0) - Math.sqrt(a[0] - t0));
      return a.slice(1).map((v, j) => v + (b[j + 1] - v) * w);
    };
    const x0 = Math.max(L.xr, this.timeX(t0 / 1000, L)), T = x => (last + (x - L.xr) / L.barW * per) * 1000, pts = [];
    for (let x = x0; x < xr + 5; x += 5) { const q = at(Math.max(t0, T(Math.min(x, xr)))); if (!q) break; pts.push([Math.min(x, xr), ...q.map(v => this.series.priceToCoordinate(v))]); }
    if (pts.length < 3 || pts.some(p => p.some(v => v == null))) return;
    const band = (a, b, fill) => { ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[a]) : ctx.moveTo(p[0], p[a]))); [...pts].reverse().forEach(p => ctx.lineTo(p[0], p[b])); ctx.closePath(); ctx.fillStyle = fill; ctx.fill(); };
    const line = (a, col, d) => { ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[a]) : ctx.moveTo(p[0], p[a]))); ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.setLineDash(d); ctx.stroke(); ctx.setLineDash([]); };
    band(1, 5, 'rgba(67,134,247,.10)'); band(2, 4, 'rgba(67,134,247,.13)');
    line(1, 'rgba(134,179,255,.75)', []); line(5, 'rgba(134,179,255,.75)', []);
    const e = pts[pts.length - 1], q = at(Math.max(t0, T(e[0])));
    if (e[0] - x0 > 60 && q) [[1, q[0], 1], [5, q[4], -1]].forEach(([j, v, s]) => {                // le prix au bout de l'éventail, du côté extérieur
      const y = e[j] + s * 10; if (y < 8 || y > this.candleBottom(h) - 8) return;
      ctx.font = '600 11px ' + Panel.FONT; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(10,13,20,.85)'; ctx.strokeText(LT.fmtP(Math.round(v)), e[0] - 3, y); ctx.fillStyle = '#c9d8f5'; ctx.fillText(LT.fmtP(Math.round(v)), e[0] - 3, y);
    });
    this.coneAt = (x, y) => {                                             // bulle : la fourchette à la date pointée
      if (x <= x0 + 2 || x > xr) return null;
      const t = T(x), p = at(t); if (!p) return null;
      const f = v => LT.fmtP(Math.round(v)), a = this.series.priceToCoordinate(p[0]), b = this.series.priceToCoordinate(p[4]);
      if (a == null || b == null || y > a + 6 || y < b - 6) return null;
      return `<b>Le ${new Date(t).toLocaleString('fr-FR', {timeZone: 'Europe/Paris', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit'})}</b><br>8 chances sur 10 entre <b>${f(p[0])}</b> et <b>${f(p[4])}</b><br>1 chance sur 2 entre <b>${f(p[1])}</b> et <b>${f(p[3])}</b><br>` +
        `<span class="muted">D'après les prix des options. En vrai, depuis 2021, la fourchette « 8 sur 10 » a tenu 88 fois sur 100 à un jour, 87 à sept jours, 80 à trente jours.</span>`;
    };
  }
  // V71 : gros paris sur les options, à l'heure et au prix où ils ont été pris : losange vert sous la bougie = à la hausse, rouge au-dessus = à la
  // baisse, violet = sur un grand mouvement, gris = sur le calme. La taille suit la prime échangée ; les trois plus gros portent leur montant.
  drawOptBets(L, h) {
    const st = LT.st, O = st.optc, ctx = this.ctx, mo = st.mainOpts, min = mo.optbMin || 250000; this.betHits = [];
    if (!mo.optb || st.symbol !== 'BTCUSDT' || !O || !O.bets || !O.bets.length) return;
    const cs = L.d.candles, G = new Map(), xr = (this.rightLimit || L.plotW) - 2, WHO = Panel.BET;
    O.bets.forEach(b => {
      if (b[3] < min) return;
      const tm = LT.barStart(b[0] / 1000, st.tf), k = tm + b[2], g = G.get(k);
      if (g) { g.usd += b[3]; g.L.push(b); } else G.set(k, {tm, lean: b[2], usd: b[3], L: [b]});
    });
    const M = [];
    G.forEach(g => {
      const x = this.timeX(g.tm, L); if (x == null || x < -10 || x > xr) return;
      const j = Passe.lower(cs, g.tm), c = cs[j] && cs[j][0] === g.tm ? cs[j] : null, r = 4.5 + Math.min(6, 2 * Math.log2(Math.max(1, g.usd / min)));
      const p = g.lean === 'up' && c ? c[3] : g.lean === 'down' && c ? c[2] : g.L[0][1], y0 = this.series.priceToCoordinate(p); if (y0 == null) return;
      M.push({...g, x, r, y: g.lean === 'up' ? y0 + r + 7 : g.lean === 'down' ? y0 - r - 7 : y0});
    });
    // les plus gros d'abord : un losange qui en couvrirait un autre n'est pas dessiné (sur 1D, dix paris le même jour), 40 au plus
    const all = M.sort((a, b) => b.usd - a.usd).splice(0), bot = this.candleBottom(h);
    all.forEach(m => { if (M.length < 40 && m.y > 6 && m.y < bot - 6 && !M.some(k => Math.abs(k.x - m.x) + Math.abs(k.y - m.y) < (k.r + m.r) * 0.9)) M.push(m); });
    M.reverse();
    const gain = b => (b[7] == null ? '' : ` · ${b[9] ? 'terminé' : 'pour l\'instant'} ${b[7] >= 0 ? '+' : '−'}${LT.fmtUsdShort(Math.abs(b[7]))} $`);
    M.forEach(m => {
      const [name, col] = WHO[m.lean] || WHO.calm;
      ctx.beginPath(); ctx.moveTo(m.x, m.y - m.r); ctx.lineTo(m.x + m.r, m.y); ctx.lineTo(m.x, m.y + m.r); ctx.lineTo(m.x - m.r, m.y); ctx.closePath();
      ctx.fillStyle = Panel.hexA(col, 0.92); ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgba(10,13,20,.9)'; ctx.stroke();
      const T = [...m.L].sort((a, b) => b[3] - a[3]);
      this.betHits.push({x: m.x, y: m.y, r: m.r + 4, html: `<b><i class="dot" style="background:${col}"></i> ${T.length > 1 ? `${T.length} gros paris` : 'Gros pari'} ${name}</b><br>` +
        T.slice(0, 4).map(b => `${Panel.esc(b[5])} : <b>${LT.fmtUsdShort(b[3])} $</b><span class="muted">${gain(b)}</span>`).join('<br>') + (T.length > 4 ? `<br><span class="muted">et ${T.length - 4} autre${T.length > 5 ? 's' : ''}</span>` : '') +
        `<br><span class="muted">${T.length > 1 ? 'à partir du' : 'pris le'} ${new Date(Math.min(...T.map(b => b[0]))).toLocaleString('fr-FR', {timeZone: 'Europe/Paris', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}).replace(', ', ' à ')}. Montant : ce qui a été payé pour ces options.</span>`});
    });
    M.forEach(m => (this._tagBoxes || (this._tagBoxes = [])).push({x: m.x - m.r, y: m.y - m.r, w: 2 * m.r, h: 2 * m.r}));      // un montant ne cache pas un losange
    M.slice(-3).forEach(m => { this.placeTag(LT.fmtUsdShort(m.usd), m.x + m.r + 4, m.y, true, (WHO[m.lean] || WHO.calm)[2], this.th()); });       // les trois plus gros portent leur montant
  }
  static get BET() { return {up: ['à la hausse', '#14b39c', [20, 179, 156]], down: ['à la baisse', '#f2415a', [242, 65, 90]], move: ['sur un grand mouvement', '#9887ef', [152, 135, 239]], calm: ['sur le calme', '#7f8ba3', [160, 172, 196]]}; }
  drawPlan(L, h) {
    // V25.3 : les idées ENVOYÉES, à leurs niveaux figés, à partir de la bougie où elles sont parties ; terminées depuis moins de 48 h :
    // estompées avec leur résultat. La configuration du moment (pas envoyée) n'est dessinée que si tu la demandes, en gris, au bord droit.
    // V69 : deux zones très claires, trois traits fins, trois étiquettes courtes au bord droit ; le détail est dans le panneau « Idées ».
    const st = LT.st, plans = (st.plans || []).filter(p => p.symbol === st.symbol);
    if (!plans.length) return;
    const ctx = this.ctx, C = Panel.PLAN, plotW = this.kind === 'main' && this.rightLimit ? Math.max(200, this.rightLimit) : L.plotW, Y = v => this.series.priceToCoordinate(v);
    const fmt = LT.fmtP, pc = (v, e) => { const x = (v / e - 1) * 100; return (x > 0 ? '+' : '−') + LT.num(Math.abs(x), 1) + ' %'; };
    const RES = {stop: 'stop touché', tp: 'objectif atteint', timeout: 'fin de la durée prévue', late: 'partie trop tard', nodata: 'fin non suivie', tp1_be: 'objectif 1 puis entrée', tp2: 'objectif 2 atteint', missed: 'objectif sans exécution',
      expired: 'expirée', expired_active: 'suivi arrêté', switch: 'fermée', switch_cancel: 'annulée'};
    plans.forEach(p => {
      const ye = Y(p.entry), ys = Y(p.stop), y1 = Y(p.tp1), y2 = p.tp2 != null ? Y(p.tp2) : null;
      if (ye == null || ys == null || y1 == null) return;
      const live = p.kind === 'live', done = p.status === 'closed', buy = p.side === 'long';
      let x0, x1 = plotW;
      if (live) x0 = Math.max(40, plotW * 0.84);
      else {
        const xs = this.timeX(p.created / 1000, L);
        x0 = xs == null ? 0 : Math.max(0, Math.min(plotW - 24, xs));
        if (done && p.end) { const xe = this.timeX(p.end / 1000, L); if (xe != null) x1 = Math.max(x0 + 6, Math.min(plotW, xe)); }
      }
      if (x1 <= 0) return;                                            // terminée avant le début de la fenêtre affichée
      const a = done || live ? 0.035 : 0.07, who = buy ? 'Achat' : 'Vente';
      ctx.fillStyle = Panel.hexA(C.stop, a); ctx.fillRect(x0, Math.min(ye, ys), x1 - x0, Math.abs(ys - ye));
      ctx.fillStyle = Panel.hexA(C.tp, a); ctx.fillRect(x0, Math.min(ye, y1), x1 - x0, Math.abs(y1 - ye));
      ctx.globalAlpha = done ? 0.45 : 1;
      [[ye, C.entry, p.status === 'pending' ? [5, 4] : []], [ys, C.stop, [4, 4]], [y1, C.tp, [4, 4]]].concat(y2 != null ? [[y2, C.tp, [2, 5]]] : []).forEach(([y, col, dash]) => {
        ctx.strokeStyle = Panel.hexA(live ? C.mute : col, 0.8); ctx.lineWidth = 1; ctx.setLineDash(live ? [2, 4] : dash);
        ctx.beginPath(); ctx.moveTo(x0, Math.round(y) + 0.5); ctx.lineTo(x1, Math.round(y) + 0.5); ctx.stroke();
      });
      ctx.setLineDash([]);
      if (!live && x0 > 0) {                                          // repère d'envoi : triangle sur l'entrée, dans le sens de l'idée
        ctx.fillStyle = buy ? C.tp : C.stop; ctx.beginPath();
        if (buy) { ctx.moveTo(x0, ye - 6); ctx.lineTo(x0 - 6, ye + 4); ctx.lineTo(x0 + 6, ye + 4); } else { ctx.moveTo(x0, ye + 6); ctx.lineTo(x0 - 6, ye - 4); ctx.lineTo(x0 + 6, ye - 4); }
        ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = this.th().bg; ctx.stroke();
      }
      ctx.globalAlpha = 1;
      const put = (y, col, text, bold) => this.side.push({y, col: live ? C.mute : col, text, bold, fade: done ? 0.6 : 1});
      if (done) { put(ye, ['tp', 'tp1', 'tp2'].includes(p.result) ? C.tp : p.result === 'stop' ? C.stop : C.mute, `${who} du ${LT.parisAt(p.created).slice(0, 5)} : ${RES[p.result] || p.result}`); return; }
      put(ye, C.entry, live ? `${who} du moment ${fmt(p.entry)} · pas envoyé` : `${who} ${fmt(p.entry)}${p.status === 'pending' ? ' · en attente' : ''}${p.sentOk ? '' : ' · Telegram non confirmé'}`, true);
      put(ys, C.stop, `Stop ${fmt(p.stop)} · ${pc(p.stop, p.entry)}`);
      put(y1, C.tp, `${p.solo || p.tp2 == null ? 'Objectif' : 'Objectif 1'} ${fmt(p.tp1)} · ${pc(p.tp1, p.entry)}`);
      if (y2 != null) put(y2, C.tp, `Objectif 2 ${fmt(p.tp2)} · ${pc(p.tp2, p.entry)}`);
    });
  }
  drawMain(L, w, h) {
    const ctx = this.ctx, st = LT.st, {d, plotW} = L, byId = LT.byId, fmtP = LT.fmtP, pr = LT.pr;
    this.drawBookHeat(L, h);
    this.drawBands(L, h);                                                   // V61 : sous les bougies
    this.drawSeams(L, h);                                                   // V70 : changement de bourse dans l'historique
    const sessW = this.drawSession(L, h);
    this.rightLimit = plotW - sessW - (st.mainOpts.dom ? Panel.DOMW + 12 : 0);
    this.drawVpExtras(L, h);
    this.drawSpotKeys(L, h);                                                // V67 : niveaux clés pris sur un seul marché
    Panel.drawTpo(ctx, this.series, ms => this.timeX(ms / 1000, L), d.tpo, Panel.tpoKinds(st.mainOpts), this.rightLimit - 2, h, this.th(), false);
    const selZ = st.sel && st.sel.type === 'zone' ? st.sel.id : null;
    const zset = new Map(LT.shownZones(d).map(z => [z.id, z]));
    if (selZ && !zset.has(selZ)) { const z = byId(d.zones)[selZ]; if (z) zset.set(selZ, z); }
    this.side = [];
    zset.forEach(z => {
      const yt = this.series.priceToCoordinate(z.hi), yb = this.series.priceToCoordinate(z.lo);
      if (yt == null || yb == null) return;
      const span = Math.abs(yb - yt), hh = Math.max(6, span), y = Math.min(yt, yb) - (hh - span) / 2, sel = z.id === selZ;
      // V69 : bande très claire (le graphique reste lisible), cœur à peine plus marqué, trait du prix clé en pointillé
      const g = z.grade != null ? z.grade : z.score, gold = a => Panel.hexA(Panel.PLAN.zone, a);
      ctx.fillStyle = gold(sel ? 0.13 : 0.035 + 0.006 * Math.max(0, g - 6)); ctx.fillRect(0, y, plotW, hh);
      const yk = z.key != null ? this.series.priceToCoordinate(z.key) : null;
      if (z.core && z.key != null) {
        const ca = this.series.priceToCoordinate(z.core[1]), cb = this.series.priceToCoordinate(z.core[0]);
        if (ca != null && cb != null && Math.abs(cb - ca) >= 2 && Math.abs(cb - ca) < hh - 1) { ctx.fillStyle = gold(sel ? 0.14 : 0.05); ctx.fillRect(0, Math.min(ca, cb), plotW, Math.abs(cb - ca)); }
        if (yk != null) { ctx.strokeStyle = gold(sel ? 0.95 : 0.55); ctx.lineWidth = 1; ctx.setLineDash(sel ? [] : [6, 4]); ctx.beginPath(); ctx.moveTo(0, Math.round(yk) + 0.5); ctx.lineTo(plotW, Math.round(yk) + 0.5); ctx.stroke(); ctx.setLineDash([]); }
      }
      if (sel) { ctx.strokeStyle = gold(0.85); ctx.lineWidth = 1; ctx.strokeRect(0.5, y + 0.5, plotW - 1, hh - 1); }
      const ly = yk != null ? yk : y + hh / 2;
      if (ly > 2 && ly < this.candleBottom(h) - 2) this.side.push({y: ly, col: Panel.PLAN.zone, text: `Zone ${fmtP(z.key != null ? z.key : z.mid)} · ${g}/14`, bold: sel});
    });
    this.drawPools(L, h);
    this.drawGex(L, h);
    this.drawOptCone(L, h);
    this.drawPlan(L, h);
    const lv = byId(d.levels);
    this.drawSide(L, h);
    this.drawPricePools(L, h);                                              // apres les zones : celles-ci gardent la place, les plus hauts / bas se decalent
    const names = new Map();
    if (selZ) (byId(d.zones)[selZ]?.members || []).forEach(i => lv[i] && lv[i].kind !== 'liq' && names.set(i, lv[i]));
    if (st.sel && st.sel.type === 'level' && lv[st.sel.id]) names.set(st.sel.id, lv[st.sel.id]);
    const lab = [];
    names.forEach(l => { const y = this.series.priceToCoordinate(l.price); if (y != null) lab.push({y, l}); });
    LT.placeLabels(lab, 15, 12, h - 30).forEach(it => {
      const c = LT.levelColor(it.l);
      if (Math.abs(it.ly - it.y) > 2) { ctx.strokeStyle = 'rgba(180,184,196,.5)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, it.y); ctx.lineTo(10, it.ly); ctx.stroke(); }
      ctx.font = '500 11px ' + Panel.FONT;
      const txt = it.l.name + '  ' + fmtP(it.l.price), tw = ctx.measureText(txt).width + 22, xx = this.place(190, it.ly, tw, 16, (this.rightLimit || plotW) - 6);
      ctx.fillStyle = 'rgba(11,14,17,.88)'; ctx.fillRect(xx, it.ly - 8, tw, 16);
      ctx.fillStyle = c; ctx.fillRect(xx, it.ly - 8, 3, 16);
      ctx.fillStyle = '#d1d4dc'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(txt, xx + 9, it.ly + 0.5);
    });
    this.drawVwapTags(L, h);
    this.drawBig(L, h);
    this.drawOptBets(L, h);
    this.drawAbsorb(L, h);
    this.drawFlow(L, h, plotW - sessW);
    this.drawFooter(L, h);
  }

  // ---- V15 / V17 : profils colles a l'echelle des prix (gris = volume, bout bleu / blanc = surplus d'acheteurs / de vendeurs) ----
  drawSession(L, h) {
    const st = LT.st, t = this.th(), ctx = this.ctx, rgba = LT.rgba, fmtP = LT.fmtP, kinds = Panel.profKinds(st.mainOpts);
    const X = st.xprof && st.xprof.symbol === st.symbol ? st.xprof.profiles || {} : {};           // V50 : profils longs (/api/profiles)
    let profs = {...X, ...(L.d.profiles || {D: L.d.session})};
    if (!kinds.length) return 0;
    const ow = this.overlayW(L.plotW), W = ow.W, x1 = L.plotW - 1, dm = Panel.deltaMode(st.mainOpts);
    const mkt = Panel.vpMkt(st.mainOpts), SP = Panel.spotProf();             // V67 : perpétuel, comptant ou les deux
    let ext = null;
    if (mkt === 'spot') {
      const sp = {}, P = SP ? SP.profiles || {} : {};
      profs = {...profs};
      kinds.forEach(k => { if (k !== 'A') { profs[k] = P[k] || null; sp[k] = true; } });
      ext = {spot: sp};
    } else if (mkt === 'both' && SP) ext = {outline: SP.profiles || {}};
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, L.plotW + 2, this.candleBottom(h)); ctx.clip();       // V70 : rien par-dessus l'échelle du temps
    const r = Panel.drawProfiles(ctx, this.series, profs, kinds, x1, W, h, t, false, dm, ow.Wd, ext);
    ctx.restore();
    if (mkt !== 'perp' && !SP) {
      const P0 = st.sprof && st.sprof.symbol === st.symbol ? st.sprof : null;
      ctx.font = `500 10px ${t.font}`; ctx.textAlign = 'right'; ctx.textBaseline = 'top'; ctx.fillStyle = 'rgba(245,170,60,0.9)';
      ctx.fillText(P0 && P0.error && !P0.loading ? 'profils du comptant : ' + String(P0.error).slice(0, 60) : 'profils du comptant : lecture en cours…', x1 - 4, 28);
    }
    const d = r.cols.find(c => c.k === 'D');
    if (d) {                                                    // jour : delta chiffre, POC / VAH / VAL et reperes de la seance
      const s = d.s, len = d.len;
      ctx.font = `500 10px ${t.font}`; ctx.textBaseline = 'middle';
      if (dm === 'in') (s.marks || []).forEach(([px, dv]) => {      // V50 : avec la colonne delta, les chiffres y sont déjà lisibles
        const y = this.series.priceToCoordinate(px); if (y == null || y < 10 || y > h - 30) return;
        const lo = Math.floor(px / s.step + 1e-9) * s.step, k = Object.keys(len).find(x => Math.abs(+x - lo) < s.step / 2);
        ctx.fillStyle = dv > 0 ? rgba(t.vpBuy, 1) : rgba(t.vpSell, 0.95); ctx.textAlign = 'right';
        ctx.fillText((dv > 0 ? '+' : '−') + LT.fmtQty(Math.abs(dv)), d.x - (k != null ? len[k] : W) - 4, y);
      });
      const items = [[s.poc, 'POC', true], [s.vah, 'VAH'], [s.val, 'VAL'], [s.high, 'Haut du jour ' + fmtP(s.high)], [s.low, 'Bas du jour ' + fmtP(s.low)]];
      if (s.prevClose) items.push([s.prevClose, 'Clôture d\'hier ' + fmtP(s.prevClose)]);
      const lab = items.map(([px, text, strong]) => ({y: this.series.priceToCoordinate(px), text, strong})).filter(it => it.y != null && it.y > 8 && it.y < h - 32);
      LT.placeLabels(lab, 13, 10, h - 32).forEach(it => {
        ctx.strokeStyle = it.strong ? 'rgba(236,236,236,.85)' : 'rgba(150,150,150,.5)'; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(d.left - 4, Math.round(it.y) + 0.5); ctx.lineTo(d.x, Math.round(it.y) + 0.5); ctx.stroke();
        ctx.textAlign = 'right';
        if (it.text.length <= 4) { ctx.fillStyle = t.label; ctx.fillText(it.text, d.left - 6, it.ly); return; }
        const tw = ctx.measureText(it.text).width + 8;
        ctx.fillStyle = 'rgba(10,10,10,.45)'; ctx.fillRect(d.x - tw - 2, it.ly - 7, tw, 14);
        ctx.fillStyle = t.label; ctx.fillText(it.text, d.x - 6, it.ly);
      });
      if (s.exact != null) {                                   // V23 : precision du profil (chaque transaction ou bougies)
        const ex = s.exact, tags = ex >= 0.995 ? ['◆ au prix près', '◆ exact'] : ex > 0.005 ? [`◆ ${Math.round(ex * 100)} % au prix près`, `◆ ${Math.round(ex * 100)} %`] : ['profil estimé (bougies)', 'estimé'];
        ctx.font = `500 9px ${t.font}`;
        ctx.textAlign = 'right'; ctx.textBaseline = 'top';
        const tag = tags.find(x => ctx.measureText(x).width <= W + 2) || '';       // V69 : jamais par-dessus l'échelle des prix
        ctx.fillStyle = ex >= 0.995 ? rgba(t.vpBuy, 0.9) : t.label;
        ctx.textAlign = 'left';
        if (W >= 60) ctx.fillText(tag, d.x - W, 26);           // sous l'en-tete de la colonne (« jour », puis « forme »)
      }
    }
    return r.cols.length ? r.used + 30 : 0;
  }
  // V61 : couleurs des VWAP ancrés avec bandes : vert pour la semaine et la semaine passée (comme le modèle TradingView), gris un peu teintés
  // pour les autres (pour qu'on les distingue sans que le graphique devienne un arc-en-ciel)
  static get BAND_COL() {
    return {W: '#66bb6a', pW: '#a5d6a7', M: '#a8b8c8', pM: '#8fa1b3', Q: '#bdbdbd', pQ: '#9a9a9a', Y: '#d2c7b6', pY: '#aa9f92', ppY: '#8a8a8a', pppY: '#7f8b96'};   // V63 : pppY (il y a trois ans) gris bleuté
  }
  static hexA(c, a) { const n = parseInt(String(c).slice(1, 7), 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; }
  // V61 : bandes des VWAP ancrés (±1 ou ±2 écarts-types) : zones pâles SOUS les bougies, bords fins ; les plus longues ancres d'abord
  drawBands(L, h) {
    const st = LT.st, S = st.series, o = st.mainOpts;
    if (!o.vwapb || !S || !S.ready || !S.bands || !S.bands.length || S.symbol !== st.symbol || S.tf !== st.tf) return;
    const k = +o.vbMult || 0;
    if (!k) return;
    const ctx = this.hctx, ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange(), n = S.times.length, bot = this.candleBottom(h);
    if (!r || !n) return;
    const off = Passe.lower(L.d.candles, S.times[0]);                      // V70 : numéro de la première heure des courbes parmi les bougies affichées
    const i0 = Math.max(0, Math.floor(r.from) - off - 2), i1 = Math.min(n - 1, Math.ceil(r.to) - off + 2), xs = [];
    for (let i = i0; i <= i1; i++) xs[i] = ts.timeToCoordinate(S.times[i]);
    const order = ['pppY', 'ppY', 'pY', 'Y', 'pQ', 'Q', 'pM', 'M', 'pW', 'W'], py = v => this.series.priceToCoordinate(v);
    const show = S.bands.filter(b => (o.vbK || []).includes(b.key)).sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, L.plotW, bot); ctx.clip();
    show.forEach(b => {
      const col = Panel.BAND_COL[b.key] || '#9e9e9e', green = b.key === 'W' || b.key === 'pW';
      const a = o.vbFill === 'none' ? 0 : (green ? 0.12 : 0.06) * (o.vbFill === 'mid' ? 1.8 : 1);
      let up = [], dn = [];
      const flush = () => {
        if (up.length > 1) {
          if (a > 0) {
            ctx.fillStyle = Panel.hexA(col, a); ctx.beginPath(); ctx.moveTo(up[0][0], up[0][1]);
            for (let j = 1; j < up.length; j++) ctx.lineTo(up[j][0], up[j][1]);
            for (let j = dn.length - 1; j >= 0; j--) ctx.lineTo(dn[j][0], dn[j][1]);
            ctx.closePath(); ctx.fill();
          }
          ctx.strokeStyle = Panel.hexA(col, green ? 0.42 : 0.3); ctx.lineWidth = 1;
          for (const P of [up, dn]) { ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]); for (let j = 1; j < P.length; j++) ctx.lineTo(P[j][0], P[j][1]); ctx.stroke(); }
        }
        up = []; dn = [];
      };
      for (let i = i0; i <= i1; i++) {
        const v = b.v[i], sd = b.sd[i], x = xs[i];
        if (v == null || sd == null || x == null) { flush(); continue; }
        const yu = py(v + k * sd), yd = py(v - k * sd);
        if (yu == null || yd == null) { flush(); continue; }
        up.push([x, yu]); dn.push([x, yd]);
      }
      flush();
    });
    ctx.restore();
  }
  // V70 : là où les bougies changent de bourse (Mt. Gox, puis Bitstamp, puis Binance) : un trait fin et les deux noms, en bas
  drawSeams(L, h) {
    const ctx = this.hctx, bot = this.candleBottom(h);
    Passe.seams().forEach(([tm, a, b]) => {
      const cs = L.d.candles; if (!cs.length || tm < cs[0][0] || tm > cs[cs.length - 1][0]) return;
      const x = this.timeX(tm, L); if (x == null || x < 0 || x > (this.rightLimit || L.plotW)) return;
      ctx.strokeStyle = 'rgba(148,163,184,.35)'; ctx.lineWidth = 1; ctx.setLineDash([2, 4]); ctx.beginPath(); ctx.moveTo(Math.round(x) + 0.5, 0); ctx.lineTo(Math.round(x) + 0.5, bot); ctx.stroke(); ctx.setLineDash([]);
      ctx.font = '500 10.5px ' + Panel.FONT; ctx.fillStyle = 'rgba(160,170,190,.75)'; ctx.textBaseline = 'bottom';
      ctx.textAlign = 'right'; ctx.fillText(a, x - 6, bot - 6); ctx.textAlign = 'left'; ctx.fillText(b, x + 6, bot - 6);
    });
  }
  drawVwapTags(L, h) {
    const ctx = this.ctx, t = this.th(), fmtP = LT.fmtP, tags = [];
    for (const k in this.layers) {
      const m = this.layers[k].meta; if (!m || !m.mainLabel || (L.plotW < 420 && !m.tagVal)) continue;          // téléphone : pas de nom par-dessus les bougies (il est dans la légende)
      let v = null; for (let i = m.v.length - 1; i >= 0; i--) if (m.v[i] != null) { v = m.v[i]; break; }
      const y = v == null ? null : this.series.priceToCoordinate(v);
      if (y == null || y < 8 || y > h - 30) continue;
      const text = m.mainLabel === 'VWAP' ? 'VWAP ' + fmtP(v) : m.tagVal ? m.mainLabel + ' ' + fmtP(v) : m.mainLabel;
      tags.push({y, text, col: m.mainLabel === 'VWAP' ? t.vwap : m.tagVal ? m.color : t.label});
    }
    // V61 : noms écartés les uns des autres (les VWAP avec bandes finissent souvent à des prix voisins)
    ctx.font = `500 10px ${t.font}`; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    LT.placeLabels(tags, 12, 10, h - 30).forEach(g => {
      const tw = ctx.measureText(g.text).width;
      ctx.fillStyle = g.col; ctx.fillText(g.text, Math.min(L.xr + 8, (this.rightLimit || L.plotW) - tw - 6), g.ly);
    });
  }
  // ---- V15 : gros ordres executes ; V21.1 : regroupes par bougie, cote et prix, et filtres par taille ; V24.1 : bulles sous les bougies ----
  static bigSteps(sym) {
    const b = (sym || '').replace(/USDT$/, '');
    return b === 'BTC' ? [250e3, 5e5, 1e6, 2e6, 5e6] : b === 'ETH' ? [1e5, 2.5e5, 5e5, 1e6, 2e6] : [5e4, 1e5, 2.5e5, 5e5, 1e6];
  }
  static bigMinUsd(st) { const s = Panel.bigSteps(st.symbol); return s[Math.max(0, Math.min(s.length - 1, st.mainOpts.bigMin ?? 2))]; }
  static esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c])); }
  // tailles du menu « Gros ordres » adaptees a la paire affichee (mises a jour quand la paire change)
  syncBigSel() {
    const st = LT.st;
    this.host.querySelectorAll('[data-mosel=bigMin]').forEach(sel => {
      if (sel.dataset.sym === String(st.symbol)) return;
      sel.innerHTML = Panel.bigSteps(st.symbol).map((v, i) => `<option value="${i}">≥ ${LT.fmtUsdShort(v)} $</option>`).join('');
      sel.dataset.sym = String(st.symbol); sel.value = String(st.mainOpts.bigMin ?? 2);
    });
  }
  // somme des gros ordres d'une meme bougie, d'un meme cote, a moins de 0,05 % l'un de l'autre ; seuls les groupes >= minUsd restent
  static clusterBig(big, perMs, minUsd) {
    const m = new Map();
    (big || []).forEach(b => {
      const bt = Math.floor(b.t / perMs) * perMs, key = `${b.side}|${bt}|${Math.round(Math.log(b.price) / 0.0005)}`;
      let g = m.get(key);
      if (!g) { g = {side: b.side, bt, t: b.t, t1: b.t, usd: 0, qty: 0, n: 0, pv: 0, lo: b.price, hi: b.price}; m.set(key, g); }
      g.usd += b.usd; g.qty += b.qty; g.n += 1; g.pv += b.price * b.usd; g.t = Math.min(g.t, b.t); g.t1 = Math.max(g.t1, b.t);
      g.lo = Math.min(g.lo, b.price); g.hi = Math.max(g.hi, b.price);
    });
    return [...m.values()].map(g => ({...g, price: g.pv / g.usd})).filter(g => g.usd >= minUsd);
  }
  // ---- V24.1 : lisibilite du flux d'ordres. Couleurs propres au flux, jamais celles des bougies (le style « nuit » a des bougies
  // bleues et blanches) : vert = acheteurs agressifs / mur qui soutient, rouge = vendeurs agressifs / mur qui bloque. Une forme par
  // type : bulle = gros ordre agressif, trait horizontal avec pattes = absorption en direct (mur), triangle = absorption sur la bougie.
  // Bulles transparentes avec un lisere sombre (la bougie reste visible), fusionnees quand elles se chevauchent, chiffres seulement
  // pour les plus importants (reglage « chiffres »), le detail au survol. ----
  static FLOW = {buy: [0, 214, 125], sell: [255, 72, 110]};
  static LABELS = {top: 3, all: 1e9, none: 0};
  static bubbleR(usd, minUsd) { return Math.max(2.5, Math.min(10, 2.5 + 2 * Math.log2(Math.max(1, usd / minUsd)))); }
  // bulles a l'ecran : vendeurs un peu a gauche du centre de la bougie, acheteurs un peu a droite (comme une empreinte) ; celles d'une
  // meme bougie et d'un meme cote qui se chevauchent sont fusionnees (total, prix moyen, fourchette de prix)
  static mergeBubbles(pts, minUsd) {
    const cols = new Map(), out = [];
    pts.forEach(p => { const k = p.side + '|' + p.bt; if (!cols.has(k)) cols.set(k, []); cols.get(k).push(p); });
    cols.forEach(arr => {
      arr.sort((a, b) => a.y - b.y);
      let cur = null;
      arr.forEach(p => {
        if (cur && Math.abs(p.y - cur.y) < (p.r + cur.r) * 0.7) {
          const usd = cur.usd + p.usd;
          cur.y = (cur.y * cur.usd + p.y * p.usd) / usd; cur.price = (cur.price * cur.usd + p.price * p.usd) / usd;
          cur.qty += p.qty; cur.n += p.n; cur.t = Math.min(cur.t, p.t); cur.t1 = Math.max(cur.t1, p.t1);
          cur.lo = Math.min(cur.lo, p.lo); cur.hi = Math.max(cur.hi, p.hi); cur.usd = usd; cur.r = Panel.bubbleR(usd, minUsd); cur.merged = true;
        } else {
          if (cur) out.push(cur);
          cur = {...p};
        }
      });
      if (cur) out.push(cur);
    });
    return out;
  }
  // etiquette a cote d'une marque, sans recouvrir une autre etiquette (essaie au-dessus puis au-dessous) ; false si pas de place
  placeTag(text, x, y, right, col, t) {
    const ctx = this.ctx, boxes = this._tagBoxes || (this._tagBoxes = []);
    ctx.font = `600 10px ${t.font}`;
    const tw = ctx.measureText(text).width + 8, th = 14, x0 = right ? x : x - tw;
    for (const dy of [0, -th - 2, th + 2, -2 * th - 4, 2 * th + 4]) {
      const y0 = y - th / 2 + dy;
      if (y0 < 4 || boxes.some(b => x0 < b.x + b.w && x0 + tw > b.x && y0 < b.y + b.h && y0 + th > b.y)) continue;
      boxes.push({x: x0, y: y0, w: tw, h: th});
      if (dy) { ctx.strokeStyle = LT.rgba(col, 0.5); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(right ? x - 2 : x + 2, y); ctx.lineTo(right ? x0 : x0 + tw, y0 + th / 2); ctx.stroke(); }
      ctx.fillStyle = 'rgba(8,10,14,0.85)'; ctx.fillRect(x0, y0, tw, th);
      ctx.fillStyle = LT.rgba(col, 1); ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(text, x0 + 4, y0 + th / 2 + 0.5);
      return true;
    }
    return false;
  }
  drawBig(L, h) {
    const st = LT.st, f = st.flow, t = this.th(), ctx = this.ctx, rgba = LT.rgba;
    this.bigHits = []; this._tagBoxes = [];
    this.syncBigSel();
    if (!st.mainOpts.big || !f || f.symbol !== L.d.symbol || !f.big || !f.big.length) { if (this.under) this.under.set([]); return; }
    const esc = Panel.esc, unit = esc((L.d.symbol || '').replace(/USDT$/, ''));
    const minUsd = Panel.bigMinUsd(st), per = (LT.TF_SEC[st.tf] || 3600) * 1000, last = f.big[f.big.length - 1];
    const key = `${f.symbol}|${f.big.length}|${last.t}|${minUsd}|${per}`;
    if (this._bigKey !== key) { this._bigKey = key; this._bigGroups = Panel.clusterBig(f.big, per, minUsd); }
    const fmtT = ms => new Date(ms).toLocaleTimeString('fr-FR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
    const xr = (this.rightLimit || L.plotW) - 2, half = Math.max(2, Math.min(7, L.barW * 0.5)), pts = [];
    this._bigGroups.forEach(g => {
      const xc = this.timeX(g.bt / 1000, L), y = this.series.priceToCoordinate(g.price);
      if (xc == null || y == null || xc < -12 || xc > xr || y < 4 || y > h - 28) return;
      pts.push({...g, x: xc + (g.side === 'buy' ? half : -half), y, r: Panel.bubbleR(g.usd, minUsd)});
    });
    const bubbles = Panel.mergeBubbles(pts, minUsd).sort((a, b) => a.usd - b.usd);       // les plus gros dessines en dernier, au-dessus
    const top = new Set(bubbles.slice(-3));                                                 // les 3 plus gros visibles : pleins ; les autres : discrets
    const under = [];
    bubbles.forEach(b => {
      const c = Panel.FLOW[b.side], main = top.has(b);
      if (this.under) under.push({time: b.bt / 1000, price: b.price, dx: b.side === 'buy' ? half : -half, r: b.r, c, fa: main ? 0.6 : 0.24, sa: main ? 1 : 0.85, lw: main ? 1.6 : 1});
      else {                                                                                  // sans couche du dessous (ancienne bibliotheque) : par-dessus, transparent
        ctx.beginPath(); ctx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
        ctx.fillStyle = rgba(c, main ? 0.35 : 0.1); ctx.fill();
        ctx.lineWidth = 1.2; ctx.strokeStyle = rgba(c, 0.9); ctx.stroke();
      }
      const many = b.n > 1, who = b.side === 'buy' ? 'acheteur' : 'vendeur';
      this.bigHits.push({x: b.x, y: b.y, r: b.r + 3, html: `<b class="${b.side === 'buy' ? 'up' : 'dn'}">${many ? `${b.n} gros ordres ${who}s agressifs` : `Gros ordre ${who} agressif`}</b><br>` +
        `${LT.fmtUsdShort(b.usd)} $ au total, ${LT.fmtQty(b.qty)} ${unit}, prix moyen ${LT.fmtP(b.price)}` + (b.hi > b.lo ? ` (de ${LT.fmtP(b.lo)} à ${LT.fmtP(b.hi)})` : '') + '<br>' +
        `<span class="muted">${many ? `de ${fmtT(b.t)} à ${fmtT(b.t1)}` : fmtT(b.t)}${b.merged ? ' · réunis en une bulle car trop proches à l\'écran' : ''} · affichés à partir de ${LT.fmtUsdShort(minUsd)} $</span>`});
    });
    if (this.under) this.under.set(under);
    const nLab = Panel.LABELS[st.mainOpts.bigLabels || 'top'] ?? 3;
    bubbles.slice().reverse().slice(0, nLab).forEach(b => {
      const buy = b.side === 'buy';
      this.placeTag(LT.fmtUsdShort(b.usd), buy ? b.x + b.r + 4 : b.x - b.r - 4, b.y, buy, Panel.FLOW[b.side], t);
    });
  }
  // ---- V21 : absorptions. Sur les bougies : delta fort CONTRE le sens de la bougie (triangle vert sous la bougie = vendeurs absorbes,
  // rouge au-dessus = acheteurs absorbes ; plein = forte ou au plus bas / haut ; anneau orange = sur une zone de confluence).
  // En direct (ruban + carnet) : « mur » au prix ou le volume agressif a ete absorbe (V24.1, voir plus bas). Bulle au survol. ----
  drawAbsorb(L, h) {
    const st = LT.st, ctx = this.ctx, t = this.th(), rgba = LT.rgba, d = L.d, xr = (this.rightLimit || L.plotW) - 2;
    this.absHits = [];
    if (!st.mainOpts.absorb) return;
    const UP = [20, 179, 156], DN = [242, 65, 90], a = d.absorb || {}, sd = a.study, unit = (d.symbol || '').replace(/USDT$/, '');
    const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    const pct = v => v == null ? '—' : Math.round(v * 100) + ' %', n1 = v => v == null ? '—' : v.toFixed(1).replace('.', ',');
    const VERD = {net: 'effet net et stable', contraire: 'effet contraire', instable: 'écart non confirmé', hasard: 'pas d\'écart démontré', insuffisant: 'trop peu de cas'};
    const measured = (side, strong) => {
      const s0 = sd && sd[side], s = strong && s0 && s0.strong && s0.strong.up != null ? s0.strong : s0;
      if (!s || s.up == null) return 'Pas encore mesuré sur ce marché (calcul en tâche de fond après le démarrage).';
      return `Mesuré sur ce marché (${s === s0 ? 'toutes les absorptions' : `absorptions fortes, ${s.n} cas`}, bougies de ${sd.unit}${a.simulated ? ', données simulées' : ''}) : ` +
        `dans les ${sd.primary} bougies suivantes, le prix ${side === 'bull' ? 'monte' : 'baisse'} ${pct(s.up)} du temps, contre ${pct(s.upCtl)} après une bougie semblable au flux ordinaire : ${VERD[s.verdict] || s.verdict}.`;
    };
    const sgn = v => (v > 0 ? '+' : '−') + LT.fmtQty(Math.abs(v));
    Panel.absMarks(ctx, this.series, ms => this.timeX(ms / 1000, L), Panel.absShown(a.events, st), xr, h, t, false).forEach(({e, x, y, s}) => {
      const bull = e.side === 'bull';
      const when = new Date(e.t).toLocaleString('fr-FR', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
      this.absHits.push({x, y, r: s + 5, html: `<b class="${bull ? 'up' : 'dn'}">Absorption ${bull ? 'acheteuse (vendeurs absorbés)' : 'vendeuse (acheteurs absorbés)'}</b><br>` +
        `<span class="muted">bougie du ${esc(when)}</span><br>Delta <b>${sgn(e.delta)} ${esc(unit)}</b> (${n1(Math.abs(e.z))} écarts-types) et pourtant la bougie finit en ${bull ? 'hausse' : 'baisse'} : ` +
        `${bull ? 'les vendeurs' : 'les acheteurs'} agressifs ont été absorbés par des ordres passifs vers ${LT.fmtP(e.price)}.<br>` +
        `Volume ×${n1(e.vr)} la normale${e.extreme ? ` · au plus ${bull ? 'bas' : 'haut'} des 12 dernières bougies` : ''}${e.zone ? ' · <b>sur une zone de confluence</b>' : ''}.<br>` +
        `${e.strong ? '<b>Absorption forte</b>. ' : ''}<span class="muted">${esc(measured(e.side, e.strong))}</span>`});
    });
    const f = st.flow;                                                  // en direct : ruban et carnet
    if (!f || f.symbol !== d.symbol || !f.absorb || !f.absorb.length) return;
    const live = Panel.absLiveShown(f.absorb, st);
    const thr = f.absorbThr || 1, ST = {'en cours': 'en cours', 'confirmée': 'confirmée : le prix s\'est éloigné dans son sens', 'cassée': 'cassée : le prix est passé au travers', 'tenue': 'tenue (5 minutes sans départ)'};
    const per = (LT.TF_SEC[st.tf] || 3600) * 1000, nLab = Math.min(2, Panel.LABELS[st.mainOpts.bigLabels || 'top'] ?? 3), tags = [];
    // V24.1 : absorption en direct = « mur » au prix (trait horizontal sur la largeur de la bougie, pattes vers le cote ou le prix est
    // retenu : vers le haut = soutien, vers le bas = plafond) ; pointille = en cours, double trait = ordre reapprovisionne, pale et barre = cassee
    live.forEach(e => {
      let x = this.timeX(LT.barStart(Math.floor(e.t / 1000), st.tf), L);
      const y = this.series.priceToCoordinate(e.price + e.step / 2);
      const bull = e.side === 'bull', col = bull ? UP : DN, broken = e.status === 'cassée';
      const w = Math.max(10, Math.min(24, L.barW + 4 + 3 * Math.log2(1 + e.usd / thr))), cap = bull ? -5 : 5;   // a peine plus large que la bougie
      if (x != null && x + w / 2 > xr && x <= L.plotW + 2) x = xr - w / 2 - 2;            // bougie en cours cachee par le carnet : mur epingle au bord
      if (x == null || y == null || x < -w || x > xr || y < 6 || y > h - 30) return;
      const x0 = x - w / 2, x1 = x + w / 2;
      const wall = (dy) => { ctx.beginPath(); ctx.moveTo(x0, y + cap + dy); ctx.lineTo(x0, y + dy); ctx.lineTo(x1, y + dy); ctx.lineTo(x1, y + cap + dy); ctx.stroke(); };
      ctx.lineJoin = 'miter'; ctx.lineCap = 'butt';
      ctx.strokeStyle = 'rgba(0,0,0,0.65)'; ctx.lineWidth = 5; wall(0);                       // lisere sombre
      ctx.strokeStyle = rgba(col, broken ? 0.35 : 1); ctx.lineWidth = 2.6;
      if (e.status === 'en cours') ctx.setLineDash([4, 3]);
      wall(0);
      if (e.refill) { ctx.lineWidth = 1.4; wall(bull ? 3.5 : -3.5); }                        // ordre cache qui se recharge : double mur
      ctx.setLineDash([]);
      if (broken) { ctx.lineWidth = 1.4; ctx.beginPath(); ctx.moveTo(x - 4, y + 4); ctx.lineTo(x + 4, y - 4); ctx.stroke(); }
      if (!broken && ((e.ratio || 0) >= 2 || e.refill || e.status === 'confirmée')) tags.push({e, x1, y, col});
      const when = new Date(e.t).toLocaleTimeString('fr-FR', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
      this.absHits.push({x, y: y + cap / 2, r: w / 2 + 2, ry: 9, html: `<b class="${bull ? 'up' : 'dn'}">Absorption en direct · ${bull ? 'vendeurs absorbés (mur qui soutient)' : 'acheteurs absorbés (mur qui bloque)'}</b><br>` +
        `<span class="muted">${esc(when)} · ${LT.fmtP(e.price)} – ${LT.fmtP(e.price + e.step)}</span><br>` +
        `${LT.fmtUsdShort(e.usd)} $ ${bull ? 'vendus' : 'achetés'} agressivement à ce prix en moins d'une minute (delta ${sgn(e.delta)} ${esc(unit)}), sans que le prix passe au travers.<br>` +
        `Statut : <b>${esc(ST[e.status] || e.status)}</b>${e.refill ? '<br><b>Ordre réapprovisionné</b> (double trait) : il s\'est exécuté au moins deux fois la taille encore affichée dans le carnet (ordre caché probable).' : ''}` +
        `<br><span class="muted">Non mesuré sur l'historique (il faudrait chaque transaction et le carnet).</span>`});
    });
    tags.sort((a, b) => b.e.usd - a.e.usd).slice(0, nLab).forEach(g => this.placeTag(LT.fmtUsdShort(g.e.usd), g.x1 + 4, g.y, true, g.col, t));
  }
  // V21.1 : ce qui est affiche selon le reglage (« fortes » par defaut, « toutes »)
  static absShown(events, st) {
    return (st.mainOpts.absorbMode || 'fortes') === 'toutes' ? (events || []) : (events || []).filter(e => e.strong && e.top);
  }
  static absLiveShown(events, st) {
    if ((st.mainOpts.absorbMode || 'fortes') === 'toutes') return events || [];
    const now = LT.serverNow();                                         // horloge du serveur (celle du PC peut avoir quelques minutes d'ecart)
    return (events || []).filter(e => ((e.ratio || 0) >= 1.5 || e.refill) && now - e.t <= 3 * 3600e3 &&
      !(e.status === 'cassée' && now - (e.end || e.t) > 120e3));
  }
  // V21 : triangles d'absorption sur les bougies (graphique principal et grille multi-unites). Renvoie leurs positions.
  static absMarks(ctx, series, xOf, events, xr, h, t, small) {
    const rgba = LT.rgba, out = [], UP = [20, 179, 156], DN = [242, 65, 90];
    (events || []).forEach(e => {
      const x = xOf(e.t), yp = series.priceToCoordinate(e.price);
      if (x == null || yp == null || x < 0 || x > xr) return;
      const bull = e.side === 'bull', col = bull ? UP : DN, s = (small ? 2 : 3) + e.grade, y = bull ? yp + 6 + s : yp - 6 - s;
      if (y < 6 || y > h - 30) return;
      ctx.beginPath();
      if (bull) { ctx.moveTo(x, y - s); ctx.lineTo(x + s, y + s * 0.85); ctx.lineTo(x - s, y + s * 0.85); }
      else { ctx.moveTo(x, y + s); ctx.lineTo(x + s, y - s * 0.85); ctx.lineTo(x - s, y - s * 0.85); }
      ctx.closePath();
      ctx.fillStyle = e.grade >= 2 ? rgba(col, 0.95) : 'rgba(12,12,12,0.75)'; ctx.fill();
      ctx.strokeStyle = rgba(col, 1); ctx.lineWidth = 1.2; ctx.stroke();
      if (e.zone) { ctx.strokeStyle = 'rgba(255,179,0,0.9)'; ctx.lineWidth = 1.2; ctx.beginPath(); ctx.arc(x, y, s + 4, 0, Math.PI * 2); ctx.stroke(); }
      if (e.grade >= 2 && !small) {
        ctx.font = `600 9px ${t.font}`; ctx.fillStyle = rgba(col, 1); ctx.textAlign = 'center'; ctx.textBaseline = bull ? 'top' : 'bottom';
        ctx.fillText((e.delta > 0 ? '+' : '−') + LT.fmtQty(Math.abs(e.delta)), x, bull ? y + s + 3 : y - s - 3);
      }
      out.push({e, x, y, s});
    });
    return out;
  }
  // ---- V15 : carnet d'ordres aligne sur les prix, a gauche du profil ----
  drawFlow(L, h, xr) {
    const st = LT.st, f = st.flow, t = this.th(), ctx = this.ctx, rgba = LT.rgba, fq = LT.fmtQty;
    if (!st.mainOpts.dom || !f || f.symbol !== L.d.symbol) return;
    const C = [['bidS', 78], ['sell', 46], ['px', 70], ['buy', 46], ['askS', 78]];
    const totalW = Panel.DOMW, x0 = Math.max(4, xr - totalW - 6), X = {};
    let x = x0; C.forEach(([k, w]) => { X[k] = [x, w]; x += w; });
    ctx.fillStyle = t.domBg; ctx.fillRect(x0 - 4, 0, totalW + 8, h - 26);
    const head = (k, text, col) => { if (!X[k]) return; ctx.fillStyle = col || t.label; ctx.textAlign = 'center'; ctx.fillText(text, X[k][0] + X[k][1] / 2, 9); };
    ctx.font = `600 9.5px ${t.font}`; ctx.textBaseline = 'middle';
    head('bidS', 'ACHAT', rgba(t.vpBuy, 1)); head('sell', 'VOL'); head('px', `RUBAN ${f.tape ? String(f.tape.perSec).replace('.', ',') : '-'}/s`); head('buy', 'VOL'); head('askS', 'VENTE');
    const warn = !f.ready ? 'carnet en attente…' : !f.book.synced ? 'carnet Binance : synchronisation…' : !f.orders.synced ? 'nombre d\'ordres OKX indisponible' : '';
    if (warn) { ctx.fillStyle = '#ffb300'; ctx.textAlign = 'center'; ctx.fillText(warn, x0 + totalW / 2, 21); }
    const rows = f.rows || [];
    if (!rows.length) return;
    const mxS = Math.max(...rows.map(r => Math.max(r[1], r[2]))) || 1, px = LT.livePrice(L.d);
    const txt = (k, s, align, col) => { if (!X[k]) return; const [x, w] = X[k]; ctx.fillStyle = col; ctx.textAlign = align;
      ctx.fillText(s, align === 'right' ? x + w - 3 : align === 'left' ? x + 3 : x + w / 2, txt.y); };
    // nombre d'ordres (OKX) au bord exterieur de la colonne : le chiffre puis une barre par ordre (6 au plus)
    const ticks = (k, n, outer, col, y, rh) => {
      if (!X[k] || n <= 0) return;
      const [x, w] = X[k], m = Math.min(n, 6), bh = Math.max(4, Math.min(10, rh - 5));
      ctx.fillStyle = col;
      for (let i = 0; i < m; i++) ctx.fillRect(outer === 'left' ? x + 21 + i * 3 : x + w - 23 - i * 3, y - bh / 2, 2, bh);
      ctx.font = `500 9px ${t.font}`; ctx.textAlign = outer === 'left' ? 'left' : 'right';
      ctx.fillText(String(n), outer === 'left' ? x + 2 : x + w - 2, y);
    };
    const absNow = st.mainOpts.absorb ? Panel.absLiveShown(f.absorb, st).filter(e => e.t >= LT.serverNow() - 600000 && e.status !== 'cassée') : [];
    rows.forEach(r => {
      const [lo, bid, ask, bn, an, buy, sell] = r, hi = lo + f.step;
      const yt = this.series.priceToCoordinate(hi), yb = this.series.priceToCoordinate(lo);
      if (yt == null || yb == null) return;
      const y = (yt + yb) / 2, rh = Math.abs(yb - yt);
      if (y < 30 || y > h - 30) return;
      const cur = px >= lo && px < hi;
      const ab = absNow.find(e => e.price < hi && e.price + e.step > lo);           // V21 : absorption en direct a ce prix
      if (bid > 0) { const w = bid / mxS * X.bidS[1]; ctx.fillStyle = rgba(t.vpBuy, 0.13); ctx.fillRect(X.bidS[0] + X.bidS[1] - w, yt + 1, w, Math.max(1, rh - 2)); }
      if (ask > 0) { const w = ask / mxS * X.askS[1]; ctx.fillStyle = rgba(t.vpSell, 0.09); ctx.fillRect(X.askS[0], yt + 1, w, Math.max(1, rh - 2)); }
      if (cur) { ctx.fillStyle = t.price; ctx.fillRect(X.px[0] + 2, yt + 1, X.px[1] - 4, Math.max(1, rh - 2)); }
      if (ab) {                                                                      // apres le prix courant : toujours visible
        const ac = ab.side === 'bull' ? [20, 179, 156] : [242, 65, 90];
        if (!cur) { ctx.fillStyle = rgba(ac, 0.2); ctx.fillRect(X.px[0] + 2, yt + 1, X.px[1] - 4, Math.max(1, rh - 2)); }
        ctx.fillStyle = rgba(ac, 0.95); ctx.fillRect(X.px[0] - 2, yt + 1, 4, Math.max(1, rh - 2));
        ctx.font = `700 8px ${t.font}`; ctx.textAlign = 'left'; ctx.fillText('A', X.px[0] + 4, y);
      }
      txt.y = y; ctx.font = `500 10.5px ${t.font}`;
      ctx.shadowColor = 'rgba(0,0,0,0.85)'; ctx.shadowBlur = cur ? 0 : 3;              // fond presque transparent : un halo garde les chiffres lisibles
      txt('px', LT.fmtP(lo), 'center', cur ? t.priceText : t.label);
      ctx.shadowBlur = 3;
      if (bid > 0) txt('bidS', fq(bid), 'right', rgba(t.vpBuy, 1));
      if (ask > 0) { ctx.textAlign = 'left'; txt('askS', fq(ask), 'left', rgba(t.vpSell, 0.95)); }
      if (sell > 0) txt('sell', fq(sell), 'right', sell >= buy ? rgba(t.vpSell, 0.9) : t.label);
      if (buy > 0) txt('buy', fq(buy), 'left', buy >= sell ? rgba(t.vpBuy, 1) : t.label);
      ticks('bidS', bn, 'left', rgba(t.vpBuy, 0.75), y, rh);
      ticks('askS', an, 'right', rgba(t.vpSell, 0.7), y, rh);
      ctx.shadowBlur = 0;
    });
    ctx.shadowBlur = 0; ctx.shadowColor = 'transparent';
  }
  // ---- V15 : ligne d'etat en bas a gauche (latence, vitesse du ruban, seuil des gros ordres) ----
  drawFooter(L, h) {
    const st = LT.st, f = st.flow, t = this.th(), ctx = this.ctx;
    if (!f || f.symbol !== L.d.symbol || !(st.mainOpts.dom || st.mainOpts.big)) return;
    // V69 : la taille à partir de laquelle un ordre est « gros », et le retard du flux seulement quand il compte (à droite du logo)
    const lag = Math.max(f.latency && f.latency.trades || 0, f.latency && f.latency.book || 0), parts = [];
    if (st.mainOpts.big && f.threshold) parts.push(`gros ordres : ${LT.fmtUsdShort(f.threshold)} $ et plus`);
    if (lag > 1500) parts.push(`données en retard de ${LT.num(lag / 1000, 1)} s`);
    if (!parts.length) return;
    ctx.font = `500 10.5px ${t.font}`; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    const txt = parts.join('  ·  ');
    ctx.fillStyle = 'rgba(10,13,20,.7)'; ctx.fillRect(56, h - 45, ctx.measureText(txt).width + 12, 18);
    ctx.fillStyle = lag > 1500 ? '#fbb315' : t.label; ctx.fillText(txt, 62, h - 36);
  }

  // ---- V28 : heatmap du carnet d'ordres (couche SOUS les bougies) : une colonne par tranche de temps, une ligne par tranche de prix ----
  drawBookHeat(L, h) {                                // V29 : carte des liquidations (dessous), puis heatmap du carnet
    const st = LT.st, both = st.mainOpts.liqmap && st.mainOpts.heat;
    if (st.mainOpts.liqmap) this.drawHeatImage(L, h, st.liqMap, both ? 0.45 : 1);   // V57 : atténuée sous la heatmap du carnet
    if (st.mainOpts.heat) { this.drawHeatImage(L, h, st.bookHeat); this.drawHeatGaps(L, h, st.bookHeat); }
  }
  drawHeatImage(L, h, H, alpha = 1) {
    const hctx = this.hctx;
    if (!H || !H.img || H.symbol !== L.d.symbol) return;
    const x0 = this.timeX(H.t0 / 1000, L), x1 = this.timeX(H.t1 / 1000, L);
    const yt = this.series.priceToCoordinate(H.lo + H.rows * H.rowsz), yb = this.series.priceToCoordinate(H.lo);
    if (x0 == null || x1 == null || yt == null || yb == null || x1 <= x0) return;
    hctx.save();
    hctx.beginPath(); hctx.rect(0, 0, L.plotW, this.candleBottom(h)); hctx.clip();
    hctx.imageSmoothingEnabled = false;
    hctx.globalAlpha = alpha;
    if (!Passe.isLog()) hctx.drawImage(H.img, x0, yt, x1 - x0, yb - yt);
    else {                                                                // V70 : échelle logarithmique : par bandes de 4 lignes, chacune à sa place
      const sh = H.img.height / H.rows, y = j => this.series.priceToCoordinate(H.lo + j * H.rowsz);
      for (let a = 0; a < H.rows; a += 4) {
        const b = Math.min(H.rows, a + 4), y0 = y(a), y1 = y(b);
        if (y0 != null && y1 != null && y0 >= 0 && y1 <= h) hctx.drawImage(H.img, 0, (H.rows - b) * sh, H.img.width, (b - a) * sh, x0, y1, x1 - x0, y0 - y1 + 0.5);
      }
    }
    hctx.restore();
  }
  // V57 : moments sans photo du carnet (terminal éteint ou en redémarrage) : une bande grisée et un mot, au lieu d'un vide inexpliqué
  drawHeatGaps(L, h, H) {
    if (!H || !H.ready || !H.cover || H.symbol !== L.d.symbol) return;
    const x0 = this.timeX(H.t0 / 1000, L), x1 = this.timeX(H.t1 / 1000, L);
    if (x0 == null || x1 == null || x1 <= x0) return;
    const n = H.cover.length, cw = (x1 - x0) / n, hctx = this.hctx, bot = this.candleBottom(h), xr = Math.min(L.plotW, (L.xr || L.plotW) + 2);
    hctx.save();
    hctx.beginPath(); hctx.rect(0, 0, xr, bot); hctx.clip();
    let i = 0;
    while (i < n) {
      if (H.cover[i] === '1') { i++; continue; }
      let j = i; while (j < n && H.cover[j] !== '1') j++;
      const a = x0 + i * cw, b = x0 + j * cw;
      hctx.fillStyle = 'rgba(148,163,184,.045)'; hctx.fillRect(a, 0, b - a, bot);
      if (b - a > 120) { hctx.font = '500 10.5px ' + Panel.FONT; hctx.fillStyle = 'rgba(160,170,190,.55)'; hctx.textAlign = 'center'; hctx.textBaseline = 'bottom';
        hctx.fillText('carnet non photographié (terminal éteint)', (a + Math.min(b, xr)) / 2, bot - 6); }
      i = j;
    }
    hctx.restore();
  }
  // ---- carte de chaleur (couche SOUS le graphique) ----
  drawHeat(L, w, h) {
    const H = LT.st.heat, hctx = this.hctx; if (!H || !H.ready || !H.img) return;
    const x0 = this.timeX(H.t0 / 1000, L), x1 = this.timeX((H.t0 + H.n * H.dt) / 1000, L);
    if (x0 == null || x1 == null) return;
    hctx.save();
    hctx.beginPath(); hctx.rect(0, 0, Math.min(L.plotW, L.xr + L.barW * 1.5), h - 28); hctx.clip();
    hctx.imageSmoothingEnabled = true;
    const rowP = j => Math.exp((H.b0 + j) * H.step), K = 4;
    for (let j0 = 0; j0 < H.m; j0 += K) {
      const j1 = Math.min(H.m, j0 + K);
      const yb = this.series.priceToCoordinate(rowP(j0)), yt = this.series.priceToCoordinate(rowP(j1));
      if (yb == null || yt == null || yb < -20 || yt > h + 20) continue;
      hctx.drawImage(H.img, 0, H.m - j1, H.n, j1 - j0, x0, yt, x1 - x0, Math.max(1, yb - yt) + 0.5);
    }
    hctx.restore();
  }
  drawLiq(L, w, h) {
    const ctx = this.ctx, st = LT.st, o = st.liqOpts, {plotW} = L, H = st.heat, rgba = LT.rgba;
    if (H && H.ready && H.img && o.profile) {
      const maxLen = plotW * 0.16, i = H.n - 1;
      for (let j = 0; j < H.m; j++) {
        const vl = H.L[j * H.n + i], vs = H.S[j * H.n + i], v = Math.max(vl, vs); if (v < 40) continue;
        const yb = this.series.priceToCoordinate(Math.exp((H.b0 + j) * H.step)), yt = this.series.priceToCoordinate(Math.exp((H.b0 + j + 1) * H.step));
        if (yb == null || yt == null) continue;
        ctx.fillStyle = rgba(vs > vl ? LT.COL_S : LT.COL_L, 0.55);
        const len = v / 255 * maxLen;
        ctx.fillRect(plotW - len, yt, len, Math.max(1.2, yb - yt));
      }
    }
    this.drawPools(L, h);
    if (H && H.ready && o.sweeps) H.sweeps.forEach(s => {
      const x = this.timeX(s.t / 1000, L), y = this.series.priceToCoordinate(s.price);
      if (x == null || y == null || x < 0 || x > plotW) return;
      const r = 4 + Math.min(8, s.frac * 30);
      ctx.save(); ctx.translate(x, y); ctx.rotate(Math.PI / 4);
      ctx.fillStyle = rgba(s.side === 'long' ? LT.COL_L : LT.COL_S, 0.9); ctx.strokeStyle = '#0b0e11'; ctx.lineWidth = 2;
      ctx.fillRect(-r / 1.4, -r / 1.4, r * 1.4, r * 1.4); ctx.strokeRect(-r / 1.4, -r / 1.4, r * 1.4, r * 1.4); ctx.restore();
    });
    if (st.liqs && st.liqs.events && o.real) st.liqs.events.forEach(e => {
      const x = this.timeX(e.t / 1000, L), y = this.series.priceToCoordinate(e.price);
      if (x == null || y == null || x < 0 || x > plotW) return;
      const r = Math.max(3, Math.min(18, 2.5 + Math.sqrt(e.usd / 25000)));
      ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832);
      ctx.fillStyle = rgba(e.side === 'long' ? LT.COL_L : LT.COL_S, 0.45); ctx.fill();
      ctx.strokeStyle = rgba(e.side === 'long' ? LT.COL_L : LT.COL_S, 0.95); ctx.lineWidth = 1.5; ctx.stroke();
    });
  }

  // ---- VWAP / AVWAP / volume profiles ----
  hist(rows, poc, vah, val, side, base, maxFrac = 0.22) {
    const ctx = this.ctx, L = this._L, plotW = L.plotW;
    const maxV = Math.max(...rows.map(r => r[2])) || 1, maxLen = plotW * maxFrac;
    rows.forEach(([lo, hi, v]) => {
      const y1 = this.series.priceToCoordinate(hi), y0 = this.series.priceToCoordinate(lo);
      if (y1 == null || y0 == null) return;
      const len = v / maxV * maxLen, mid = (lo + hi) / 2, inVA = mid >= val && mid <= vah, isPoc = poc >= lo && poc <= hi;
      ctx.fillStyle = isPoc ? 'rgba(255,179,0,.75)' : LT.rgba(base, inVA ? 0.42 : 0.2);
      ctx.fillRect(side === 'right' ? plotW - len : 0, y1, len, Math.max(1, y0 - y1 - 0.6));
    });
  }
  rangeProfile(d) {
    const r = this.chart.timeScale().getVisibleLogicalRange(); if (!r) return null;
    const cs = d.candles;                                                 // V70 : la bougie n° i de la liste est la n° i du graphique
    const i0 = Math.max(0, Math.ceil(r.from)), i1 = Math.min(cs.length - 1, Math.floor(r.to));
    if (i1 - i0 < 3) return null;
    let lo = Infinity, hi = -Infinity;
    for (let i = i0; i <= i1; i++) { lo = Math.min(lo, cs[i][3]); hi = Math.max(hi, cs[i][2]); }
    const N = 90, step = (hi - lo) / N || 1, rows = new Array(N).fill(0);
    for (let i = i0; i <= i1; i++) {
      const c = cs[i], v = c[5] || 0, a = c[3], b = c[2], span = Math.max(b - a, step * 0.2);
      if (v <= 0) continue;
      const j0 = Math.max(0, Math.floor((a - lo) / step)), j1 = Math.min(N - 1, Math.floor((b - lo) / step));
      for (let j = j0; j <= j1; j++) {
        const ov = Math.min(b, lo + (j + 1) * step) - Math.max(a, lo + j * step);
        rows[j] += v * Math.max(ov, 0) / span;
      }
    }
    const tot = rows.reduce((p, q) => p + q, 0); if (!(tot > 0)) return null;
    let pocJ = 0; rows.forEach((v, j) => { if (v > rows[pocJ]) pocJ = j; });
    let acc = rows[pocJ], up = pocJ, dn = pocJ;
    while (acc < tot * 0.7 && (up < N - 1 || dn > 0)) {
      const u = up < N - 1 ? rows[up + 1] : -1, dd = dn > 0 ? rows[dn - 1] : -1;
      if (u >= dd) { up++; acc += rows[up]; } else { dn--; acc += rows[dn]; }
    }
    return {rows: rows.map((v, j) => [lo + j * step, lo + (j + 1) * step, v]), poc: lo + (pocJ + 0.5) * step, vah: lo + (up + 1) * step, val: lo + dn * step,
      bars: i1 - i0 + 1};
  }
  drawVP(L, w, h) {
    this._L = L;
    const ctx = this.ctx, st = LT.st, o = st.vpOpts, {d, plotW} = L, fmtP = LT.fmtP, labels = [];
    const vd = st.vpd && st.vpd.ready && st.vpd.symbol === d.symbol && st.vpd.tf === d.tf ? st.vpd : null;
    if (o.profiles && vd && vd.profiles.length) {
      const focus = vd.profiles.find(p => p.id === st.vpFocus) || vd.profiles[0];
      this.hist(focus.rows, focus.poc, focus.vah, focus.val, 'right', [76, 141, 255]);
      vd.profiles.forEach((p, i) => {
        const xs = Math.max(0, this.timeX(p.start / 1000, L) ?? 0), isF = p.id === focus.id;
        [['POC', p.poc, 'rgba(255,179,0,.9)', 1.5, []], ['VAH', p.vah, 'rgba(120,170,255,.8)', 1, [4, 3]], ['VAL', p.val, 'rgba(120,170,255,.8)', 1, [4, 3]]].forEach(([nm, px, col, lw, dash]) => {
          const y = this.series.priceToCoordinate(px); if (y == null) return;
          ctx.strokeStyle = col; ctx.globalAlpha = isF ? 1 : 0.55; ctx.lineWidth = lw; ctx.setLineDash(dash);
          ctx.beginPath(); ctx.moveTo(xs, y); ctx.lineTo(plotW, y); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
          if (nm === 'POC' || isF) labels.push({y, x: xs, text: `${p.label} ${nm} ${fmtP(px)}`, col});
        });
      });
    }
    if (o.range) {
      const rp = this.rangeProfile(d);
      if (rp) {
        this.hist(rp.rows, rp.poc, rp.vah, rp.val, 'left', [171, 71, 188], 0.2);
        const y = this.series.priceToCoordinate(rp.poc);
        if (y != null) labels.push({y, x: 6, text: `POC visible ${fmtP(rp.poc)}`, col: 'rgba(255,179,0,.9)', left: true});
      }
    }
    // etiquettes des VWAP / AVWAP au bord droit
    const lay = this.layers;
    for (const k in lay) {
      const m = lay[k].meta; if (!m || m.noLabel) continue;
      let v = null; for (let i = m.v.length - 1; i >= 0; i--) if (m.v[i] != null) { v = m.v[i]; break; }
      const y = v == null ? null : this.series.priceToCoordinate(v);
      if (y != null) labels.push({y, x: plotW - 4, text: `${m.name} ${fmtP(v)}`, col: m.color, right: true});
    }
    LT.placeLabels(labels.filter(l => l.y > 6 && l.y < h - 34), 16, 12, h - 30).forEach(it => {
      ctx.font = '600 11px ' + Panel.FONT;
      const tw = ctx.measureText(it.text).width + 14, x = it.right ? Math.max(4, it.x - tw - 60) : Math.min(plotW - tw - 4, Math.max(4, it.x));
      if (Math.abs(it.ly - it.y) > 2) { ctx.strokeStyle = 'rgba(180,184,196,.4)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x + tw / 2, it.y); ctx.lineTo(x + tw / 2, it.ly); ctx.stroke(); }
      ctx.fillStyle = 'rgba(11,14,17,.88)'; ctx.fillRect(x, it.ly - 8, tw, 16);
      ctx.fillStyle = it.col; ctx.fillRect(x, it.ly - 8, 3, 16);
      ctx.fillStyle = '#d1d4dc'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(it.text, x + 8, it.ly + 0.5);
    });
  }

  // ---------- interactions ----------
  onClick(p) {
    const st = LT.st, d = st.data, L = this.layout();
    if (!p.point || !d || !L) return;
    const {x, y} = p.point;
    if (this.kind === 'vp') return;
    if (this.kind === 'liq' || st.pools) {
      for (const {p: pool, i} of LT.shownPools(d, this.kind === 'liq')) {
        const r = this.poolRect(pool, L);
        if (r && x >= r.x0 - 4 && x <= r.x1 + 130 && Math.abs(y - r.yc) <= r.thick / 2 + 5) return LT.select({type: 'pool', id: i});
      }
    }
    if (this.kind === 'liq') return LT.select(null);
    const zs = LT.shownZones(d);
    for (const z of zs) {
      const a = this.series.priceToCoordinate(z.hi), b = this.series.priceToCoordinate(z.lo);
      if (a == null || b == null) continue;
      const mid = (a + b) / 2, half = Math.max(5, Math.abs(a - b) / 2 + 3);
      if (Math.abs(y - mid) <= half) return LT.select({type: 'zone', id: z.id});
    }
    let best = null, bd = 7;
    d.levels.forEach(l => {
      if (l.kind === 'liq') return;
      const visible = false;
      const yy = this.series.priceToCoordinate(l.price);
      if (visible && yy != null && Math.abs(yy - y) < bd) { bd = Math.abs(yy - y); best = l; }
    });
    LT.select(best ? {type: 'level', id: best.id} : null);
  }
  onMove(ev) {
    const st = LT.st, H = st.heat, tip = this.tipEl;
    if (this.kind === 'main') {                                         // V21 : bulle des absorptions
      const r = this.body.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
      const near = (this.absHits || []).concat(this.bigHits || [], this.betHits || []).filter(q => Math.abs(q.x - x) <= q.r && Math.abs(q.y - y) <= (q.ry || q.r));
      const hit = near.sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0];   // la marque la plus proche du pointeur
      const hh = hit ? null : (this.coneAt && this.coneAt(x, y)) || (typeof Desk !== 'undefined' ? Desk.heatTip(this, x, y) : null);                 // V71 : éventail ; V28 : montant en attente sous le pointeur
      if (hh) { tip.innerHTML = hh; tip.hidden = false; tip.style.left = Math.max(4, Math.min(r.width - 300, x + 14)) + 'px'; tip.style.top = Math.max(4, Math.min(r.height - 80, y - 30)) + 'px'; return; }
      if (!hit) { tip.hidden = true; return; }
      tip.innerHTML = hit.html; tip.hidden = false;
      tip.style.left = Math.max(4, Math.min(r.width - 340, x + 14)) + 'px'; tip.style.top = Math.max(4, Math.min(r.height - 190, y - 40)) + 'px';
      return;
    }
    if (this.kind !== 'liq' || !H || !H.ready || !st.data) { tip.hidden = true; return; }
    const r = this.body.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, L = this.layout();
    if (!L || x > L.plotW) { tip.hidden = true; return; }
    const price = this.series.coordinateToPrice(y), tt = this.chart.timeScale().coordinateToTime(x);
    if (price == null || tt == null) { tip.hidden = true; return; }
    const j = Math.floor(Math.log(price) / H.step) - H.b0, i = Math.floor((tt * 1000 - H.t0) / H.dt);
    if (j < 0 || j >= H.m || i < 0 || i >= H.n) { tip.hidden = true; return; }
    const vl = H.L[j * H.n + i], vs = H.S[j * H.n + i], v = Math.max(vl, vs);
    const lo = Math.exp((H.b0 + j) * H.step), hi = Math.exp((H.b0 + j + 1) * H.step);
    const usd = v ? H.ref * Math.pow(v / 255, 1 / 0.85) * price : 0;
    tip.innerHTML = `<b>${LT.fmtP(lo)} – ${LT.fmtP(hi)}</b><br>${new Date(tt * 1000).toLocaleString('fr-FR', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'})}<br>` +
      (v ? `<span class="${vs > vl ? 'dn' : 'up'}">${vs > vl ? 'Liquidations de shorts' : 'Liquidations de longs'}</span> ≈ <b>${LT.usdFmt(usd)}</b><br><span class="muted">estimation à partir de l'Open Interest</span>` : '<span class="muted">pas de poche estimée ici</span>');
    tip.hidden = false; tip.style.left = Math.min(r.width - 270, x + 14) + 'px'; tip.style.top = Math.max(4, y - 60) + 'px';
  }
}
