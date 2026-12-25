// Vue TPO (profil de marché) : sur UN graphique, le prix en ligne et un profil par séance posé à son début (une case par tranche de temps
// à chaque prix touché, plus claire dans la zone de valeur), le POC en rouge, la zone de valeur en pointillés jusqu'au profil suivant, la
// première heure (barre blanche au bord gauche), les VWAP glissants 7 à 365 jours en escalier. Séances d'1 heure et de 4 heures (tranches
// de 5 minutes), d'1 jour (30 minutes), d'1 semaine (4 heures), d'1 mois (1 jour). V59 : comme le TPO de TradingView.
// Molette : zoom ; glisser : déplacer (le temps et les prix, comme le graphique principal) ; double-clic : recadrer. Clic sur un profil :
// le choisir (Maj + clic : tous ceux entre deux, Ctrl + clic : un de plus), puis « Fusionner » : un seul profil pour plusieurs séances de
// suite (POC, zone de valeur et volume recalculés) ; clic droit : menu. Fusions gardées par paire et type de séance. Les outils de dessin
// (dessins.js) sont aussi là, avec les mêmes dessins que le graphique principal.
// V69 : une seule rangée de réglages (la durée, puis le menu « Affichage ») ; la séance en cours en bleu ; les noms seulement sur elle (au
// bord droit, avec le prix) et sur le profil choisi ou survolé ; sous le graphique, la séance en quelques cases ; les taux mesurés sur
// l'historique en barres, repliés.
const TPO = (() => {
  'use strict';
  const KINDS = [['1h', '1 heure', '5 minutes'], ['4h', '4 heures', '5 minutes'], ['D', '1 jour', '30 minutes'], ['W', '1 semaine', '4 heures'], ['M', '1 mois', '1 jour']];
  const N = {M: 24, W: 26, D: 30, '4h': 42, '1h': 48};
  const SHOW = {D: 12, W: 10, M: 8, '4h': 10, '1h': 14};                 // séances visibles à l'ouverture
  const BPS = {D: 48, W: 42, M: 30, '4h': 48, '1h': 12};                 // tranches par séance (largeur d'une séance)
  const RV = [[7, '#d28e05'], [30, '#9887ef'], [90, '#00a888'], [180, '#338ced'], [365, '#e24d8b']];
  const COL = {line: '#22b8cf', va: '#7f8ba3', out: '#434d63', nowVa: '#4f86e8', nowOut: '#2a4577', selVa: '#e0a93a', selOut: '#7d6128', poc: '#f2415a', pocExt: 'rgba(242,65,90,.5)',
    vaLine: 'rgba(170,180,199,.55)', nowLine: 'rgba(134,179,255,.8)', lab: '#dfe5f1', ib: '#f4f6fb', hl: 'rgba(124,135,157,.6)', hlTag: '#2c3547'};
  let LT = null, root = null, on = false, timer = null, raf = 0, lastTick = 0, tc = null, fitKey = '', lgKey = '';
  const data = {}, sel = {ids: []};
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const th = () => Panel.TH[LT.st.theme] || Panel.TH.nuit;
  const pct = (v, d = 0) => v == null ? '—' : (v * 100).toFixed(d).replace('.', ',') + ' %';
  const num = (v, d = 1) => v == null ? '—' : v.toFixed(d).replace('.', ',').replace('-', '−');
  const PARIS = new Intl.DateTimeFormat('fr-FR', {timeZone: 'Europe/Paris', weekday: 'short', day: '2-digit', month: '2-digit'});
  const HOUR = new Intl.DateTimeFormat('fr-FR', {timeZone: 'Europe/Paris', hour: '2-digit', minute: '2-digit'});
  const DM = new Intl.DateTimeFormat('fr-FR', {timeZone: 'UTC', day: '2-digit', month: '2-digit'});
  const MONTH = new Intl.DateTimeFormat('fr-FR', {timeZone: 'UTC', month: 'long', year: 'numeric'});
  const when = (k, t) => k === 'D' ? PARIS.format(new Date(t)) : k === 'W' ? 'semaine du ' + DM.format(new Date(t)) : k === 'M' ? MONTH.format(new Date(t)) : PARIS.format(new Date(t)) + ' ' + HOUR.format(new Date(t));
  // nom court d'une séance, pour l'étiquette de son POC
  const brief = (k, t) => k === 'M' ? 'de ' + MONTH.format(new Date(t)).split(' ')[0] : k === '4h' || k === '1h' ? 'de ' + HOUR.format(new Date(t)) : (k === 'W' ? 'sem. du ' : 'du ') + DM.format(new Date(t));
  // V69 : les mots du TPO en clair (le nom d'origine et l'explication complète sont dans la bulle)
  const SEANCE = {D: 'journée', W: 'semaine', M: 'mois', '4h': 'séance', '1h': 'séance'};
  const IBN = {D: ['Première heure', 'la première heure'], W: ['Lundi', 'le lundi'], M: ['Première semaine', 'la première semaine'], '4h': ['30 premières minutes', 'les 30 premières minutes'], '1h': ['10 premières minutes', 'les 10 premières minutes']};
  const TYPE = {nontrend: ['Calme', 'peu d\'activité, le marché attend'], normal: ['Bornée', 'les bornes sont fixées dès le début'], normalvar: ['Élargie d\'un côté', 'un camp pousse un peu'],
    trend: ['Tendance', 'un camp domine'], neutral: ['Indécise', 'sorties des deux côtés'], double: ['Deux zones', 'le marché a changé de niveau']};
  const OPEN = {aboveRange: 'Au-dessus de tout', belowRange: 'En dessous de tout', aboveValue: 'Au-dessus de la valeur', belowValue: 'Sous la valeur', inValue: 'Dans la valeur'};
  const opts = () => LT.st.tpoOpts;
  const kindNow = () => (KINDS.some(x => x[0] === opts().kind) ? opts().kind : 'D');
  const cur = () => { const d = data[kindNow()]; return d && d.symbol === LT.st.symbol ? d : null; };
  const frDay = x => String(x || '').slice(0, 10).split('-').reverse().join('/');
  const VERD = {net: ['ok', 'mesuré'], contraire: ['warn', 'effet contraire'], instable: ['warn', 'instable'], faible: ['warn', 'faible'], description: ['', 'fréquence'], hasard: ['', '≈ hasard'], insuffisant: ['', '—']};

  const HELP = 'Molette : zoom. Glisser : déplacer. Double-clic : recadrer. Clic sur un profil : le choisir, puis le fusionner avec ses voisins (Maj + clic pour en prendre plusieurs, clic droit pour le menu).';
  // menu « Affichage » : tout ce qui se montre ou se cache, par famille ; un clic coche ou décoche, le menu reste ouvert
  const MENU = [
    ['Prix moyen (VWAP) des derniers jours', RV.map(([n, c]) => ['rv' + n, `${n} jours`, `Prix moyen des ${n} derniers jours, pondéré par le volume, recalculé chaque jour`, c])],
    ['Sur les profils', [['va', 'Zone de valeur', 'Entre VAH et VAL : 70 % du temps passé, autour du POC'], ['ib', 'Première heure', 'Barre blanche au bord gauche : la fourchette de la première heure (le lundi pour la semaine, la première semaine pour le mois)'],
      ['oc', 'Ouverture et clôture', 'Où la séance a commencé et fini'], ['hl', 'Plus haut et plus bas affichés', 'Extrêmes de ce qui est à l\'écran'], ['fine', 'Lignes plus fines', 'Plus de détails ; les taux mesurés correspondent aux lignes normales']]],
    ['POC prolongés vers la droite', [['poc:naked', 'Ceux jamais revisités', 'Prix centraux que le marché n\'a pas retraversés depuis'], ['poc:all', 'Tous', ''], ['poc:none', 'Aucun', '']]],
  ];
  function menuHtml() {
    const o = opts();
    return MENU.map(([h, L]) => `<h5>${h}</h5>` + L.map(([key, lab, title, col]) => {
      const [k, v] = key.split(':'), act = v ? o[k] === v : !!o[k];
      return `<button type="button" data-tpo-o="${key}" class="${act ? 'on' : ''}" aria-pressed="${act}" title="${esc(title)}">${act ? VIZ.icon('check', 15) : v ? '<i class="nochk"></i>' : VIZ.icon('plus', 15)}${col ? `<i class="tpodot" style="background:${col}"></i>` : ''}${lab}</button>`;
    }).join('')).join('');
  }
  function setOpt(key) {
    const [k, v] = key.split(':'), o = opts();
    o[k] = v || !o[k];
    LT.savePrefs();
    if (k === 'fine') { delete data[kindNow()]; load(); return; }
    if (/^rv/.test(k) && cur()) tc.syncRv(cur());
    tc.sig = ''; renderLg();
  }
  function init(lt, host) {
    LT = lt; root = host;
    root.innerHTML = `<div class="vbar"><div class="pk tpokinds" role="group" aria-label="Durée d'une séance">${KINDS.map(([k, lab, br]) => `<button type="button" data-tk="${k}" title="Un profil par séance de ${lab}, une case par tranche de ${br}">${lab}</button>`).join('')}</div>` +
      `<button type="button" class="tbb txt" data-tpomenu title="Choisir ce qui est dessiné">${VIZ.icon('market', 17)}<span>Affichage</span></button><div class="lg" data-lg></div><span class="spacer"></span>${VIZ.help(HELP)}</div>` +
      `<section class="panel k-tpo tpochart"><div class="pbody"><canvas class="heat"></canvas><div class="chart"></div><canvas class="ov"></canvas><div class="tpoact" data-act></div><div class="tpomsg" hidden></div></div></section>` +
      `<div class="sts tpoctx" data-ctx></div>` +
      `<details class="mo tpostudy"><summary>${VIZ.icon('right', 14)}Ce que valent ces repères, mesuré sur l'historique</summary><div class="tpostudybody"></div></details>`;
    syncKinds();
    root.querySelector('[data-tpomenu]').addEventListener('click', e => LT.popMenu(e.currentTarget, menuHtml(), b => { const el = b.closest('.umenu'); setOpt(b.dataset.tpoO); el.innerHTML = menuHtml(); return false; }));
    root.querySelector('.tpokinds').addEventListener('click', e => {
      const b = e.target.closest('[data-tk]'); if (!b || b.dataset.tk === kindNow()) return;
      opts().kind = b.dataset.tk; LT.savePrefs(); syncKinds(); sel.ids = []; renderAct();
      if (cur()) { tc.setData(cur(), kindNow()); renderCtx(kindNow()); renderStudy(); } else tc.clear();
      load();
    });
    tc = new TChart(root.querySelector('.tpochart'));
  }
  function syncKinds() {
    root.querySelectorAll('[data-tk]').forEach(b => { const act = b.dataset.tk === kindNow(); b.classList.toggle('on', act); b.setAttribute('aria-pressed', act); });
  }
  // valeur des VWAP affichés, à côté du menu (avant : une légende posée sur les profils)
  function renderLg() {
    const el = root && root.querySelector('[data-lg]'), h = !cur() || !tc.n ? '' : RV.map(([n, col]) => { const v = tc.rvLast(n); return v == null ? '' : `<span><i class="li" style="background:${col}"></i>VWAP ${n} j <b>${LT.fmtP(v)}</b></span>`; }).join('');
    if (el && h !== lgKey) { lgKey = h; el.innerHTML = h; }
  }

  // ---------- le graphique : prix en ligne, profils, VWAP glissants (bibliothèque du graphique principal) ----------
  class TChart {
    constructor(host) {
      this.host = host; this.body = host.querySelector('.pbody');
      this.under = host.querySelector('canvas.heat'); this.uctx = this.under.getContext('2d');
      this.over = host.querySelector('canvas.ov'); this.octx = this.over.getContext('2d');
      this.hov = null; this.tipOn = false;
      this.times = []; this.n = 0; this.lastBar = 0; this.perS = 1800; this.bars = new Map(); this.rv = {}; this.rvV = {}; this.geo = []; this.sig = ''; this.hlKey = ''; this.hl = null;
      const t = th();
      this.chart = LightweightCharts.createChart(host.querySelector('.chart'), {
        autoSize: true,
        layout: {background: {type: 'solid', color: 'rgba(0,0,0,0)'}, textColor: t.text, fontSize: 11, fontFamily: t.font},
        grid: {vertLines: {visible: false}, horzLines: {visible: false}},
        rightPriceScale: {borderColor: t.border, scaleMargins: {top: 0.06, bottom: 0.06}},
        timeScale: {borderColor: t.border, timeVisible: true, secondsVisible: false, rightOffset: 0},
        crosshair: {mode: LightweightCharts.CrosshairMode.Normal, vertLine: {color: t.cross, labelBackgroundColor: t.crossLabel}, horzLine: {color: t.cross, labelBackgroundColor: t.crossLabel}},
        localization: Panel.LOCAL,
      });
      this.series = this.chart.addLineSeries({color: COL.line, lineWidth: 1, priceLineVisible: true, priceLineColor: COL.line, priceLineStyle: 2, lastValueVisible: true,
        crosshairMarkerVisible: true, crosshairMarkerRadius: 3, autoscaleInfoProvider: o => this.autoscale(o)});
      this.bind();
      if (typeof Dessins !== 'undefined') {                                // V59 : les outils de dessin, mêmes dessins que le graphique principal
        try { this.tr = new Dessins(this); } catch (e) { this.tr = null; setTimeout(() => LT.showErr && LT.showErr(e, 'outils de dessin (TPO)'), 0); }
      }
    }
    // --- ce que demandent les outils de dessin (dessins.js) ---
    visible() { return on && this.host.offsetParent !== null; }
    dReady() { return !!cur() && this.n > 0; }
    dPer() { return this.perS; }
    dBar(t) { return this.bars.get(t) || null; }
    dScan(t0, t1, fn) {                                                  // V60 : tranches de t0 à t1, pour les positions longues et courtes
      const T = this.times;
      let lo = 0, hi = T.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (T[m] + this.perS <= t0) lo = m + 1; else hi = m; }
      for (let i = lo; i < T.length && T[i] <= t1; i++) { const b = this.bars.get(T[i]); if (b && fn(T[i], b[0], b[1], b[2])) return; }   // V64 : avec la clôture (suivi du trade)
    }
    plotWidth() {
      const w = this.chart.timeScale().width();
      if (w > 0) return w;
      return Math.max(0, this.body.clientWidth - (this.chart.priceScale('right').width() || 0));
    }
    candleBottom(h) { return Math.max(40, h - 26); }
    layout() {
      if (!this.n) return null;
      const ts = this.chart.timeScale(), xr = ts.logicalToCoordinate(this.n - 1), xp = ts.logicalToCoordinate(this.n - 2);
      return {d: null, xr: xr == null ? this.plotWidth() - 60 : xr, plotW: this.plotWidth(), barW: xr != null && xp != null ? Math.max(0.05, xr - xp) : 6};
    }
    timeX(t) { return this.xOf(t); }
    // heure (secondes) → pixel, entre deux tranches ou au-delà des données (heures à venir)
    xOf(t) {
      const T = this.times, n = this.n, ts = this.chart.timeScale();
      if (!n) return null;
      let lg;
      if (t >= T[n - 1]) lg = n - 1 + (t - T[n - 1]) / this.perS;
      else if (t <= T[0]) lg = (t - T[0]) / this.perS;
      else {
        let lo = 0, hi = n - 1;
        while (hi - lo > 1) { const m = (lo + hi) >> 1; if (T[m] <= t) lo = m; else hi = m; }
        lg = lo + (t - T[lo]) / ((T[hi] - T[lo]) || 1);
      }
      const x = ts.logicalToCoordinate(lg);
      return x == null || !isFinite(x) ? null : x;
    }
    applyTheme() {
      const t = th();
      this.chart.applyOptions({layout: {textColor: t.text, fontFamily: t.font}, rightPriceScale: {borderColor: t.border}, timeScale: {borderColor: t.border},
        crosshair: {vertLine: {color: t.cross, labelBackgroundColor: t.crossLabel}, horzLine: {color: t.cross, labelBackgroundColor: t.crossLabel}}});
      this.sig = '';
    }
    clear() {
      this.series.setData([]); Object.keys(this.rv).forEach(n => { this.chart.removeSeries(this.rv[n]); delete this.rv[n]; });
      this.times = []; this.n = 0; this.lastBar = 0; this.bars = new Map(); this.geo = []; this.sig = '';
    }
    // la ligne du prix : la clôture de chaque tranche de chaque séance
    setData(d, k) {
      const ss = d.sessions || [], bms = d.bracketMs || (ss[0] && ss[0].bracketMs) || 1800000, pts = [], bars = new Map();
      this.perS = bms / 1000;
      ss.forEach(s => (s.br || []).forEach(([i, h, l, c]) => { const t = (s.start + i * bms) / 1000; pts.push({time: t, value: c}); bars.set(t, [h, l, c]); }));
      pts.sort((a, b) => a.time - b.time);
      const u = [];
      pts.forEach(p => { if (u.length && u[u.length - 1].time === p.time) u[u.length - 1] = p; else u.push(p); });
      const last = ss[ss.length - 1];
      if (u.length && d.price > 0 && last && last.marks && last.marks.current) u[u.length - 1] = {time: u[u.length - 1].time, value: d.price};
      this.times = u.map(p => p.time); this.n = u.length; this.lastBar = this.n ? this.times[this.n - 1] : 0; this.bars = bars;
      if (d.price > 0) this.series.applyOptions({priceFormat: LT.pxFormat(d.price)});
      this.series.setData(u);
      this.syncRv(d);
      const fk = LT.st.symbol + '|' + k;
      if (fk !== fitKey && this.n) { fitKey = fk; this.fit(k); }
      this.hlKey = ''; this.sig = '';
    }
    // vue de départ : autant de séances que la largeur en laisse lire, et la place des noms à droite
    fit(k) {
      const b = BPS[k] || 48, w = this.plotWidth() || 900, bars = Math.max(4, Math.round(SHOW[k] * Math.min(1, w / 900))) * b, free = Math.min(0.42, 132 / w);
      this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, this.n - bars), to: this.n + Math.round(bars * free / (1 - free))});
      this.chart.priceScale('right').applyOptions({autoScale: true});
    }
    // VWAP glissants : un point par jour, en escalier, prolongé jusqu'à la dernière tranche
    syncRv(d) {
      const o = opts(), first = this.times[0], last = this.lastBar, R = d.rolling || {};
      RV.forEach(([n, col]) => {
        const src = R[n] || R[String(n)] || [];
        let s = this.rv[n];
        if (!o['rv' + n] || !src.length || !this.n) { if (s) { this.chart.removeSeries(s); delete this.rv[n]; } delete this.rvV[n]; return; }
        if (!s) s = this.rv[n] = this.chart.addLineSeries({color: col, lineWidth: 2, lineType: 1, priceLineVisible: false, lastValueVisible: true,
          crosshairMarkerVisible: false, autoscaleInfoProvider: () => null});
        s.applyOptions({priceFormat: this.series.options().priceFormat});
        const pts = [];
        src.forEach(([day, v]) => {
          const t = Math.max(day / 1000, first);
          if (t > last) return;
          if (pts.length && pts[pts.length - 1].time >= t) pts[pts.length - 1] = {time: pts[pts.length - 1].time, value: v}; else pts.push({time: t, value: v});
        });
        if (pts.length && pts[pts.length - 1].time < last) pts.push({time: last, value: pts[pts.length - 1].value});
        s.setData(pts); this.rvV[n] = pts.length ? pts[pts.length - 1].value : null;
      });
    }
    rvLast(n) { return this.rv[n] && this.rvV[n] != null ? this.rvV[n] : null; }
    // échelle des prix : la ligne, mais aussi les profils (mèches comprises) de ce qui est affiché
    visHL() {
      const r = this.chart.timeScale().getVisibleLogicalRange();
      if (!r || !this.n) return null;
      const i0 = Math.max(0, Math.floor(r.from)), i1 = Math.min(this.n - 1, Math.ceil(r.to)), key = i0 + ':' + i1 + ':' + this.n;
      if (key === this.hlKey) return this.hl;
      let lo = Infinity, hi = -Infinity;
      for (let i = i0; i <= i1; i++) { const b = this.bars.get(this.times[i]); if (b) { if (b[0] > hi) hi = b[0]; if (b[1] < lo) lo = b[1]; } }
      this.hlKey = key; this.hl = hi > lo ? [lo, hi] : null;
      return this.hl;
    }
    autoscale(orig) {
      const r = orig(), v = this.visHL();
      if (r && v) { r.priceRange.minValue = Math.min(r.priceRange.minValue, v[0]); r.priceRange.maxValue = Math.max(r.priceRange.maxValue, v[1]); }
      return r;
    }
    bind() {
      const b = this.body;
      let down = null;
      b.addEventListener('mousedown', e => { down = {x: e.clientX, y: e.clientY}; });
      b.addEventListener('click', e => {
        if (!down || Math.abs(e.clientX - down.x) > 4 || Math.abs(e.clientY - down.y) > 4 || !e.target.closest('.chart')) return;
        const p = this.rel(e);
        if (p.x > this.plotWidth()) return;
        pick(p.x, p.y, e.shiftKey, e.ctrlKey || e.metaKey);
      });
      b.addEventListener('contextmenu', e => { if (!e.target.closest('.chart')) return; e.preventDefault(); const p = this.rel(e); menu(p.x, p.y, e.clientX, e.clientY); });
      b.addEventListener('dblclick', e => { if (!e.target.closest('.chart') || this.rel(e).x > this.plotWidth()) return; this.fit(kindNow()); });
      b.addEventListener('mousemove', e => this.hover(e));
      b.addEventListener('mouseleave', () => this.out());
    }
    rel(e) { const r = this.body.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; }
    // profil sous le pointeur : entre son début et la fin de sa séance (ou de ses cases si elles vont plus loin)
    hit(x, y) {
      const c = this.geo.filter(g => x >= g.x0 - 2 && x <= Math.max(g.x0 + g.w, g.xe));
      if (!c.length) return null;
      return c.find(g => y >= g.top - 4 && y <= g.bot + 4) || c[c.length - 1];
    }
    out() { if (this.hov != null) { this.hov = null; this.sig = ''; } if (this.tipOn) { this.tipOn = false; VIZ.tip(null); } }
    hover(e) {
      if (e.buttons || menuEl || !e.target.closest('.chart')) { this.out(); return; }      // menu du clic droit ouvert : pas de bulle par-dessus
      const p = this.rel(e), g = p.x <= this.plotWidth() ? this.hit(p.x, p.y) : null;
      if (!g || p.y < g.top - 4 || p.y > g.bot + 4) { this.out(); return; }
      if (this.hov !== g.it.id) { this.hov = g.it.id; this.sig = ''; }
      const s = g.s, k = kindNow(), f = LT.fmtP, c = s.ctx || {}, live = !!(s.marks && s.marks.current), row = (col, n, v) => `<div class="r">${col ? `<i style="background:${col}"></i>` : ''}<span>${n}</span><b>${v}</b></div>`;
      const ty = c.dayType ? TYPE[c.dayType.code] : null;
      VIZ.tip(`<div class="hd">${esc(g.it.merged ? `${g.it.n} séances, depuis ${when(k, s.start)}` : when(k, s.start))}${live ? ' · en cours' : ''}</div>` +
        row(COL.poc, s.marks && s.marks.poc && s.marks.poc.naked ? 'POC, jamais revisité' : 'POC', f(s.poc)) + row(COL.va, 'zone de valeur', `${f(s.val)} – ${f(s.vah)}`) +
        row('', 'plus bas – plus haut', `${f(s.low)} – ${f(s.high)}`) + row('', live ? 'ouverture' : 'ouverture → clôture', live ? f(s.open) : `${f(s.open)} → ${f(s.close)}`) +
        (g.ib ? row('', esc(IBN[k][0].toLowerCase()), `${f(g.ib[0])} – ${f(g.ib[1])}`) : '') + (ty ? `<div class="nt">${esc(ty[0])} : ${esc(ty[1])}</div>` : ''), e.clientX, e.clientY);
      this.tipOn = true;
    }
    tick() {
      if (!this.visible()) return;
      const ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange(), d = cur(), pr = d && d.price > 0 ? d.price : 1;
      const s = [r ? r.from.toFixed(2) + ':' + r.to.toFixed(2) : '', this.series.priceToCoordinate(pr), this.series.priceToCoordinate(pr * 1.01), this.body.clientWidth, this.body.clientHeight,
        this.n, sel.ids.join(), this.hov, LT.st.theme, JSON.stringify(opts())].join('|');
      if (s !== this.sig) { this.sig = s; this.draw(); }
    }
    draw() {
      const dpr = window.devicePixelRatio || 1, w = this.body.clientWidth, h = this.body.clientHeight;
      for (const cv of [this.under, this.over]) if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
      const U = this.uctx, O = this.octx;
      U.setTransform(dpr, 0, 0, dpr, 0, 0); O.setTransform(dpr, 0, 0, dpr, 0, 0); U.clearRect(0, 0, w, h); O.clearRect(0, 0, w, h);
      this.geo = [];
      const d = cur();
      if (d && this.n && d.step) this.paint(d, w, h);
      renderLg();
      if (this.tr) { try { this.tr.render(); } catch (e) { if (LT.showErr) LT.showErr(e, 'outils de dessin (TPO)'); } }
    }
    paint(d, w, h) {
      const U = this.uctx, O = this.octx, o = opts(), k = kindNow(), step = d.step, pw = this.plotWidth(), cb = this.candleBottom(h), f = LT.fmtP;
      const Y = p => this.series.priceToCoordinate(p), ref = d.price > 0 ? d.price : d.sessions[d.sessions.length - 1].close;
      const ya = Y(ref), yb = Y(ref + step);
      if (ya == null || yb == null) return;
      const rowPx = Math.abs(ya - yb), eps = step * 1e-6;
      const its = items(k, d, d.sessions || []);
      const geo = its.map(it => {
        const s = it.s, x0 = this.xOf(s.start / 1000), xe = this.xOf(s.end / 1000);
        let maxC = 0; s.rows.forEach(r => { if (r[1] > maxC) maxC = r[1]; });
        const top = Y(s.rows[s.rows.length - 1][0] + step), bot = Y(s.rows[0][0]);
        const ib = it.merged ? ((d.sessions.find(x => x.start === s.members[0]) || {}).ib || null) : s.ib || null;
        return {it, s, x0: x0 == null ? -1e6 : Math.round(x0), xe: xe == null ? -1e6 : xe, maxC, top, bot, ib, sel: sel.ids.includes(it.id)};
      });
      // largeur d'une case : carrée (la hauteur d'une ligne), mais un profil ordinaire tient dans la largeur de sa séance (comme sur le
      // modèle : les profils ne se recouvrent pas quand on dézoome)
      const fits = geo.filter(g => !g.it.merged && g.maxC > 0 && g.xe > g.x0 && !(g.s.marks && g.s.marks.current)).map(g => (g.xe - g.x0) / g.maxC).sort((a, b) => a - b);
      const cap = fits.length ? fits[Math.floor(fits.length / 2)] * 1.05 : 16, bw = Math.max(1, Math.min(16, rowPx, cap));
      geo.forEach(g => { g.w = g.maxC * bw; });
      geo.forEach((g, i) => { g.xn = i + 1 < geo.length ? geo[i + 1].x0 : pw; });
      this.geo = geo;
      const last = geo[geo.length - 1], live = last && last.s.marks && last.s.marks.current ? last : null, font = `500 11px ${th().font}`, R = [];
      const naked = g => !!(g.s.marks && g.s.marks.poc && g.s.marks.poc.naked), line = (y, a, b, col, dash) => { U.setLineDash(dash || []); U.strokeStyle = col; U.lineWidth = 1; U.beginPath(); U.moveTo(a, Math.round(y) + 0.5); U.lineTo(b, Math.round(y) + 0.5); U.stroke(); U.setLineDash([]); };
      U.save(); U.beginPath(); U.rect(0, 0, pw, cb); U.clip();
      O.save(); O.beginPath(); O.rect(0, 0, pw, cb); O.clip();
      O.font = font; O.textBaseline = 'middle';
      // 1. POC prolongés vers la droite (sous les profils) ; celui de la séance en cours l'est toujours
      geo.forEach(g => {
        if (g !== live && !(o.poc === 'all' || (o.poc === 'naked' && naked(g)))) return;
        const y = Y(g.s.poc); if (y == null || y < 0 || y > cb) return;
        line(y, Math.max(0, g.x0 + g.w), pw, COL.pocExt, g === live ? null : [6, 4]);
      });
      // 2. les profils : une case par tranche à chaque prix (plus claire dans la zone de valeur) ; la séance en cours en bleu
      geo.forEach(g => {
        const s = g.s, cA = g.sel ? COL.selVa : g === live ? COL.nowVa : COL.va, cB = g.sel ? COL.selOut : g === live ? COL.nowOut : COL.out;
        if (g.x0 > pw || g.x0 + g.w < 0) return;
        const gap = bw >= 4;
        s.rows.forEach(r => {
          if (!r[1]) return;
          const yt = Math.round(Y(r[0] + step)), yb2 = Math.round(Y(r[0]));
          if (yb2 < 0 || yt > cb) return;
          const inVA = r[0] >= s.val - eps && r[0] + step <= s.vah + eps, hh = Math.max(1, yb2 - yt);
          U.fillStyle = inVA ? cA : cB;
          if (gap && hh >= 3) for (let c = 0; c < r[1]; c++) U.fillRect(g.x0 + c * bw, yt, bw - 1, hh - 1);
          else U.fillRect(g.x0, yt, r[1] * bw, hh >= 3 ? hh - 1 : hh);
        });
        const y = Y(s.poc);
        if (y != null) { const row = s.rows.find(r => r[0] <= s.poc + eps && s.poc < r[0] + step - eps); U.fillStyle = COL.poc; U.fillRect(g.x0, Math.round(y) - 1, Math.max(bw, (row ? row[1] : 1) * bw), 2); }
        if (o.ib && g.ib) { const a = Y(g.ib[1]), b = Y(g.ib[0]); if (a != null && b != null) { U.fillStyle = COL.ib; U.fillRect(g.x0 - 2, Math.round(a), 2, Math.max(2, Math.round(b - a))); } }
        if (g.sel) { U.setLineDash([4, 3]); U.strokeStyle = 'rgba(251,179,21,.9)'; U.lineWidth = 1; U.strokeRect(g.x0 - 3.5, Math.round(g.top) - 3.5, Math.max(g.w, g.xe - g.x0) + 7, Math.round(g.bot - g.top) + 7); U.setLineDash([]); }
      });
      // 3. zone de valeur : pointillés jusqu'au profil suivant ; noms à gauche du profil choisi ou survolé seulement
      geo.forEach(g => {
        const s = g.s;
        if (g.xn < 0 || g.x0 > pw) return;
        if (o.va) [s.vah, s.val].forEach(p => { const y = Y(p); if (y != null) line(y, g.x0, g.xn, g === live ? COL.nowLine : COL.vaLine, [2, 3]); });
        const full = g.sel || (g.it.id === this.hov && g !== live);
        if (g.x0 < 8 || (!full && !(g === live && o.oc && g.x0 < pw - 120))) return;
        const nm = (t, p) => g.sel ? `${t} ${f(p)}` : t, L = [];
        if (full) { L.push({y: Y(s.poc), t: nm('POC ▸', s.poc), c: '#ff7a8a'}); if (o.va) L.push({y: Y(s.vah), t: nm('VAH ▸', s.vah), c: COL.lab}, {y: Y(s.val), t: nm('VAL ▸', s.val), c: COL.lab}); }
        if (o.oc) L.push({y: Y(s.open), t: nm('Ouverture ▸', s.open), c: COL.lab});
        O.textAlign = 'right';
        VIZ.spread(L.filter(l => l.y != null && l.y > 0 && l.y < cb), 14, 2, cb - 2).forEach(l => { const tw = O.measureText(l.t).width; O.fillStyle = 'rgba(10,13,20,.72)'; O.fillRect(g.x0 - 8 - tw, l.ly - 7, tw + 5, 14); O.fillStyle = l.c; O.fillText(l.t, g.x0 - 6, l.ly + 0.5); });
        if (o.oc && full && g !== live) {
          const y = Y(s.close), row = s.rows.find(r => r[0] <= s.close + eps && s.close < r[0] + step - eps);
          if (y != null && y > 0 && y < cb) { const x = g.x0 + (row ? row[1] : 1) * bw + 5, t = g.sel ? `◂ Clôture ${f(s.close)}` : '◂ Clôture'; O.textAlign = 'left'; O.fillStyle = 'rgba(10,13,20,.72)'; O.fillRect(x - 2, y - 7, O.measureText(t).width + 5, 14); O.fillStyle = COL.lab; O.fillText(t, x, y + 0.5); }
        }
      });
      // 4. plus haut et plus bas de ce qui est affiché
      const hl = o.hl ? this.visHL() : null;
      if (hl) hl.forEach((p, i) => { const y = Y(p); if (y == null) return; line(y, 0, pw, COL.hl, [1, 3]); R.push({y, t: i ? 'Plus haut' : 'Plus bas', c: COL.hl}); });
      U.restore();
      // 5. noms au bord droit : la séance en cours et les VWAP, écartés les uns des autres ; les POC jamais revisités s'il reste de la place
      if (live) { R.push({y: Y(live.s.poc), t: `POC ${f(live.s.poc)}`, c: COL.poc}); if (o.va) R.push({y: Y(live.s.vah), t: `VAH ${f(live.s.vah)}`, c: COL.nowVa}, {y: Y(live.s.val), t: `VAL ${f(live.s.val)}`, c: COL.nowVa}); }
      RV.forEach(([n, col]) => { const v = this.rvLast(n); if (v != null) R.push({y: Y(v), t: `VWAP ${n} j`, c: col}); });
      const seen = r => r.y != null && r.y > 4 && r.y < cb - 4, A = VIZ.spread(R.filter(seen), 19, 2, cb - 2);
      if (o.poc !== 'none') geo.filter(g => g !== live && naked(g)).map(g => ({y: Y(g.s.poc), t: `POC ${g.it.merged ? g.it.n + ' séances' : brief(k, g.s.start)}`, c: COL.poc})).filter(seen).reverse()
        .forEach(r => { if (r.y > 11 && r.y < cb - 11 && A.every(a => Math.abs(a.ly - r.y) >= 19)) { r.ly = r.y; A.push(r); } });
      VIZ.pills(O, A, pw - 6, `600 11px ${th().font}`);
      O.restore();
      // prix du plus haut et du plus bas sur l'échelle
      const aw = w - pw;
      if (hl && aw > 30) {
        O.font = `600 11px ${th().font}`; O.textBaseline = 'middle'; O.textAlign = 'center';
        hl.forEach(p => { const y = Y(p); if (y == null || y < 0 || y > cb) return; O.fillStyle = COL.hlTag; O.fillRect(pw + 1, Math.round(y) - 9, aw - 1, 18); O.fillStyle = COL.lab; O.fillText(f(p), pw + aw / 2, Math.round(y) + 1); });
      }
    }
  }

  // ---------- choisir, fusionner, séparer (V34, gardé) ----------
  function groups(k) {
    const key = LT.st.symbol + '|' + k;
    return (LT.st.tpoGroups[key] = LT.st.tpoGroups[key] || {merge: [], exp: []});
  }
  const placed = () => (tc ? tc.geo : []).map(g => ({id: g.it.id, first: g.it.first, last: g.it.last, n: g.it.n, merged: g.it.merged, current: !!(g.s.marks && g.s.marks.current)}));
  function pick(x, y, range, add) {
    const g = tc.hit(x, y), ids = placed().map(c => c.id), cs = sel.ids;
    if (!g) sel.ids = [];
    else if (range && cs.length) {
      const a = ids.indexOf(cs[cs.length - 1]), b = ids.indexOf(g.it.id);
      sel.ids = a < 0 ? [g.it.id] : ids.slice(Math.min(a, b), Math.max(a, b) + 1);
    } else if (add) sel.ids = cs.includes(g.it.id) ? cs.filter(i => i !== g.it.id) : [...cs, g.it.id];
    else sel.ids = cs.length === 1 && cs[0] === g.it.id ? [] : [g.it.id];
    renderAct(); tc.sig = '';
  }
  function chosen() { return placed().filter(c => sel.ids.includes(c.id)); }
  function renderAct() {
    const box = root && root.querySelector('[data-act]');
    if (!box) return;
    const k = kindNow(), ch = chosen(), gr = groups(k), btn = (act, lab, title) => `<button type="button" class="tpobtn" data-a="${act}" title="${esc(title)}">${lab}</button>`;
    const b = [];
    if (ch.length) {
      const n = ch.reduce((a, c) => a + c.n, 0), all = placed(), i = all.findIndex(c => c.id === ch[0].id);
      if (ch.length > 1) b.push(btn('merge', `Fusionner (${n})`, 'Un seul profil pour ces séances et toutes celles entre elles : POC, zone de valeur et volume recalculés'));
      else {                                                             // V69 : aussi au doigt, sans clavier ni clic droit
        if (i > 0) b.push(btn('prev', '← Fusionner avec la précédente', 'Un seul profil pour les deux séances'));
        if (i >= 0 && i < all.length - 1) b.push(btn('next', 'avec la suivante →', 'Un seul profil pour les deux séances'));
      }
      if (ch.some(c => c.merged)) b.push(btn('split', 'Séparer', 'Revenir aux séances une par une'));
      b.push(btn('clear', '✕', 'Ne plus rien choisir'));
    } else if (gr.merge.length) b.push(btn('splitall', 'Tout séparer', 'Défaire toutes les fusions de ce type de séance'));
    const html = b.join('');
    if (box.dataset.h !== html) { box.innerHTML = html; box.dataset.h = html; }
    box.onclick = ev => { const t = ev.target.closest('[data-a]'); if (t) act(t.dataset.a); };
  }
  function act(a, list) {
    const k = kindNow(), gr = groups(k), ch = list || chosen();
    if ((a === 'prev' || a === 'next') && ch.length) {
      const all = placed(), o = all[all.findIndex(c => c.id === ch[0].id) + (a === 'prev' ? -1 : 1)];
      if (o) act('merge', [ch[0], o]);
      return;
    }
    if (a === 'merge' && ch.length) {
      const lo = Math.min(...ch.map(c => c.first)), hi = Math.max(...ch.map(c => c.last));
      gr.merge = gr.merge.filter(([x, y]) => y < lo || x > hi);
      gr.merge.push([lo, hi]);
      sel.ids = [lo];
    } else if (a === 'split') {
      const ids = ch.filter(c => c.merged).map(c => c.first);
      gr.merge = gr.merge.filter(([x]) => !ids.includes(x));
      sel.ids = [];
    } else if (a === 'splitall') gr.merge = [];
    else if (a === 'clear') sel.ids = [];
    gr.merge = gr.merge.slice(-40);
    LT.savePrefs(); tc.sig = ''; setTimeout(renderAct, 0); requestAnimationFrame(() => { tc.draw(); renderAct(); });
  }
  // ---------- menu du clic droit (V34.1, gardé) ----------
  let menuEl = null;
  function closeMenu() { if (menuEl) { menuEl.remove(); menuEl = null; } }
  window.addEventListener('mousedown', ev => { if (menuEl && !menuEl.contains(ev.target)) closeMenu(); }, true);
  window.addEventListener('keydown', ev => { if (ev.key === 'Escape') closeMenu(); });
  window.addEventListener('wheel', closeMenu, {passive: true});
  window.addEventListener('resize', closeMenu);
  function menu(x, y, cx, cy) {
    closeMenu();
    const k = kindNow(), all = placed(), gr = groups(k), g = tc.hit(x, y), hit = g ? all.find(c => c.id === g.it.id) : null;
    if (hit && !sel.ids.includes(hit.id)) { sel.ids = [hit.id]; renderAct(); tc.sig = ''; }
    const ch = chosen(), i = hit ? all.findIndex(c => c.id === hit.id) : -1, prev = i > 0 ? all[i - 1] : null, next = i >= 0 && i < all.length - 1 ? all[i + 1] : null;
    const rows = [];
    const add = (lab, fn, title = '') => rows.push({lab, fn, title});
    if (ch.length > 1) add(`Fusionner les ${ch.reduce((a, c) => a + c.n, 0)} séances choisies`, () => act('merge', ch), 'Un seul profil : POC, zone de valeur et volume recalculés');
    if (hit) {
      if (prev) add('Fusionner avec la séance précédente', () => act('merge', [prev, hit]));
      if (next) add('Fusionner avec la séance suivante', () => act('merge', [hit, next]));
      if (next) add(`Fusionner jusqu'à la séance ${all[all.length - 1].current ? 'en cours' : 'la plus récente'} (${all.slice(i).reduce((a, c) => a + c.n, 0)} séances)`, () => act('merge', [hit, all[all.length - 1]]),
        'Toutes les séances depuis celle-ci, en un seul profil qui se met à jour en direct');
      if (i > 0) add(`Fusionner depuis la plus ancienne (${all.slice(0, i + 1).reduce((a, c) => a + c.n, 0)} séances)`, () => act('merge', [all[0], hit]));
      if (hit.merged) { rows.push(null); add('Séparer cette fusion', () => act('split', [hit])); }
    }
    if (gr.merge.length) { if (rows.length) rows.push(null); add('Tout séparer', () => act('splitall')); }
    if (!rows.length) return;
    if (tc) tc.out();
    const el = menuEl = document.createElement('div');
    el.className = 'umenu tpomenu';
    el.innerHTML = rows.map((r, j) => r ? `<button type="button" data-m="${j}" title="${esc(r.title)}">${esc(r.lab)}</button>` : '<hr>').join('') +
      '<h5>Maj + clic : choisir plusieurs séances</h5>';
    el.addEventListener('click', ev => { const b = ev.target.closest('[data-m]'); if (!b) return; const r = rows[+b.dataset.m]; closeMenu(); r.fn(); });
    el.addEventListener('contextmenu', ev => ev.preventDefault());
    document.body.appendChild(el);
    const r = el.getBoundingClientRect();
    el.style.left = Math.max(4, Math.min(cx, window.innerWidth - r.width - 4)) + 'px';
    el.style.top = Math.max(4, Math.min(cy, window.innerHeight - r.height - 4)) + 'px';
  }
  // une séance ou une fusion de séances de suite (même grille de prix : le pas est commun à toutes les séances renvoyées)
  function items(k, d, visible) {
    const gr = groups(k), all = d.sessions, out = [];
    for (let i = 0; i < visible.length; i++) {
      const s = visible[i], m = gr.merge.find(([a, b]) => s.start >= a && s.start <= b);
      const mem = [s];
      if (m) while (i + 1 < visible.length && visible[i + 1].start <= m[1]) mem.push(visible[++i]);
      if (mem.length === 1) { out.push({s, id: s.start, first: s.start, last: s.start, n: 1, merged: false}); continue; }
      const id = mem[0].start, ck = id + ':' + mem.length;
      d._merged = d._merged || {};
      const ms = d._merged[ck] = d._merged[ck] || merge(mem, d.step, all.slice(all.indexOf(mem[mem.length - 1]) + 1), d.price);
      out.push({s: ms, id, first: id, last: mem[mem.length - 1].start, n: mem.length, merged: true});
    }
    return out;
  }
  function vaOf(c, poc) {
    const n = c.length, tot = c.reduce((a, x) => a + x, 0);
    let acc = c[poc], up = poc, dn = poc;
    while (acc < tot * 0.7 && (up < n - 1 || dn > 0)) {
      const u = up < n - 1 ? c[up + 1] : -1, dd = dn > 0 ? c[dn - 1] : -1;
      if (u >= dd) acc += c[++up]; else acc += c[--dn];
    }
    return [up, dn];
  }
  function merge(mem, step, after, price) {
    const cnt = new Map(), vol = new Map(), dl = new Map(), seg = new Map(), br = [], cuts = [];
    let cols = 0, hasD = false;
    const add = (m, q, x) => m.set(q, (m.get(q) || 0) + x);
    mem.forEach((s, j) => {
      s.rows.forEach(r => {
        const q = Math.round(r[0] / step);
        add(cnt, q, r[1]); add(vol, q, r[3] || 0);
        if (r[4] != null) { hasD = true; add(dl, q, r[4]); }
        if (r[1]) { if (!seg.has(q)) seg.set(q, []); seg.get(q).push([j, r[1]]); }
      });
      cuts.push(cols);
      (s.br || []).forEach(([i, h, l, c]) => br.push([cols + i, h, l, c, j, i]));
      cols += s.br && s.br.length ? s.br[s.br.length - 1][0] + 1 : 1;
    });
    const ks = [...cnt.keys()].sort((a, b) => a - b), k0 = ks[0], n = ks[ks.length - 1] - k0 + 1;
    const c = Array.from({length: n}, (_, j) => cnt.get(k0 + j) || 0), vv = Array.from({length: n}, (_, j) => vol.get(k0 + j) || 0);
    const mid = (n - 1) / 2;
    let poc = 0;
    c.forEach((x, j) => { if (x > c[poc] || (x === c[poc] && Math.abs(j - mid) < Math.abs(poc - mid))) poc = j; });
    const [up, dn] = vaOf(c, poc);
    let vpoc = null;
    vv.forEach((x, j) => { if (x > 0 && (vpoc == null || x > vv[vpoc])) vpoc = j; });
    // single prints : prix touchés par une seule tranche de toute la fusion, à l'intérieur du profil (queues exclues), au moins 2 lignes
    let top = 0, bot = 0;
    while (top < n && c[n - 1 - top] === 1) top++;
    while (bot < n && c[bot] === 1) bot++;
    const singles = [];
    for (let j = bot; j < n - top;) {
      if (c[j] !== 1) { j++; continue; }
      const s0 = j;
      while (j < n - top && c[j] === 1) j++;
      if (j - s0 >= 2) singles.push([(k0 + s0) * step, (k0 + j) * step]);
    }
    const last = mem[mem.length - 1], cur = !!(last.marks && last.marks.current);
    let alo = Infinity, ahi = -Infinity;                               // fourchette du prix depuis la fin de la fusion
    after.forEach(s => { alo = Math.min(alo, s.low); ahi = Math.max(ahi, s.high); });
    if (after.length && price > 0) { alo = Math.min(alo, price); ahi = Math.max(ahi, price); }
    const poP = (k0 + poc + 0.5) * step;
    return {merged: true, nMem: mem.length, members: mem.map(s => s.start), start: mem[0].start, end: last.end, step, bracketMs: mem[0].bracketMs,
      high: Math.max(...mem.map(s => s.high)), low: Math.min(...mem.map(s => s.low)), open: mem[0].open, close: last.close,
      poc: poP, vah: (k0 + up + 1) * step, val: (k0 + dn) * step, vpoc: vpoc == null ? null : (k0 + vpoc + 0.5) * step,
      rows: c.map((x, j) => [(k0 + j) * step, x, '', vv[j], hasD ? (dl.get(k0 + j) || 0) : null]), segs: c.map((_, j) => seg.get(k0 + j) || []),
      br, cols, cuts, brackets: br.length, singles, tailHigh: top >= 2 ? [(k0 + n - top) * step, (k0 + n) * step] : null,
      tailLow: bot >= 2 ? [k0 * step, (k0 + bot) * step] : null, poorHigh: false, poorLow: false, ctx: {},
      exact: mem.every(s => s.exact != null) ? mem.reduce((a, s) => a + (s.exact || 0) * (s.volume || 0), 0) / Math.max(1e-12, mem.reduce((a, s) => a + (s.volume || 0), 0)) : null,
      marks: {current: cur, singles: singles.map(([a, b]) => [a, b, !cur && alo <= a && ahi >= b]),
        poc: {price: poP, naked: !cur && after.length > 0 && !(alo <= poP && poP <= ahi)}}};
  }
  // ---------- V69 : la séance en cours en quelques cases, et ce que valent les repères du TPO (mesuré), en barres ----------
  function renderCtx(k) {
    const d = data[k], el = root && root.querySelector('[data-ctx]');
    if (!el || !d || !d.sessions || !d.sessions.length) return;
    const s = d.sessions[d.sessions.length - 1], c = s.ctx || {}, st = d.study || {}, T = [], part = (o, ks) => o ? ks.reduce((a, q) => a + (o[q] || 0), 0) : null, w = SEANCE[k];
    if (c.dayType) {
      const [nm, sub] = TYPE[c.dayType.code] || [c.dayType.label, ''], f = st.dayTypes ? part(st.dayTypes, Object.keys(st.dayTypes).filter(g => g.split('_')[0] === c.dayType.code)) : null;
      T.push(VIZ.stat({label: `Type de ${w}${c.dayType.provisional ? ', pour l\'instant' : ''}`, value: esc(nm), sub: esc(sub) + (f ? ` · ${pct(f)} des cas` : ''),
        help: `${c.dayType.label} : ${c.dayType.text}${s.shapeText ? ' Profil : ' + s.shapeText + '.' : ''}`}));
    }
    if (c.open) {
      const og = st.openSame && st.openSame.groups ? st.openSame.groups[c.open.code] : null, okN = og && og.n >= 20;
      T.push(VIZ.stat({label: 'Ouverture', value: OPEN[c.open.code] || esc(c.open.code), sub: okN ? `${pct(og.up)} de hausses ensuite, ${pct(st.openSame.base)} d'habitude` : 'par rapport à la séance d\'avant',
        help: `${c.open.text}${c.va ? ' ' + c.va.text : ''}${okN ? ` Mesuré sur ${og.n} séances semblables.` : ''}`}));
    }
    if (s.ibStats && s.ibStats.complete) {
      const up = s.ibStats.extUp > 0, dn = s.ibStats.extDn > 0, key = up && dn ? 'both' : up ? 'upOnly' : dn ? 'downOnly' : 'none', f = st.ib ? st.ib[key] : null;
      T.push(VIZ.stat({label: IBN[k][0], value: up && dn ? 'Cassée des 2 côtés' : up ? 'Cassée par le haut' : dn ? 'Cassée par le bas' : 'Pas encore cassée', sub: f ? `comme ${pct(f)} des ${k === 'M' ? 'mois' : w + 's'}` : 'fourchette du début de séance',
        help: `La fourchette tracée pendant ${IBN[k][1]} (barre blanche) : ${LT.fmtP(s.ibStats.low)} – ${LT.fmtP(s.ibStats.high)}.${st.ib ? ` Après une cassure, le prix va jusqu'à 1,5 fois sa hauteur ${pct(st.ib.ext15)} du temps, et 2 fois ${pct(st.ib.ext2)}. La cassure ne dit presque rien du sens de la clôture.` : ''}`}));
    }
    const n = Math.max(2, s.brackets || 2), rot = s.rotation || 0, tA = s.tpoAbove || 0, tB = s.tpoBelow || 0;
    T.push(VIZ.stat({label: 'Qui mène ?', value: rot > 3 ? 'Les acheteurs' : rot < -3 ? 'Les vendeurs' : 'Personne', tone: rot > 3 ? 'up' : rot < -3 ? 'dn' : '',
      sub: rot > 3 ? 'le prix monte par paliers' : rot < -3 ? 'le prix descend par paliers' : 'va-et-vient sans direction', spark: VIZ.scale(50 + rot / (2 * (n - 1)) * 50, {cls: 'who'}),
      help: `Rotation ${rot > 0 ? '+' : ''}${rot} : à chaque tranche, +1 si le plus haut (ou le plus bas) monte, −1 s'il descend.${tA + tB ? ` Le prix a passé ${Math.round(tA / (tA + tB) * 100)} % du temps au-dessus du POC.` : ''}`}));
    const e8 = c.eighty;
    if (['D', 'W', 'M'].includes(k) && e8 && e8.trigger) T.push(VIZ.stat({label: 'Retour dans la valeur', value: LT.fmtP(e8.target), sub: e8.reached ? 'objectif atteint' : st.eighty && st.eighty.rate != null ? `objectif, atteint ${pct(st.eighty.rate)} du temps` : 'objectif',
      help: `« Règle des 80 % » : ouverture hors de la valeur précédente, puis deux tranches clôturées dedans ; le prix viserait l'autre bord.${st.eighty && st.eighty.rate != null ? ` Mesuré : ${pct(st.eighty.rate)} du temps sur ${st.eighty.n} cas, pas 80 %.` : ''}`}));
    el.innerHTML = T.join('');
  }
  // chaque repère : ce qu'il donne (barre) et ce que donne un prix ordinaire au même endroit (repère blanc)
  function studyRows(st) {
    const R = [], add = (label, v, m, sub) => { if (v != null) R.push({label, sub, v: v * 100, mark: m == null ? null : m * 100, txt: `${pct(v)}${m == null ? '' : `<small>contre ${pct(m)}</small>`}`, color: VIZ.C.acc}); };
    const og = st.openSame && st.openSame.groups, bv = og && og.belowValue, av = og && og.aboveValue;
    if (st.poc) add('POC retraversé', st.poc.rate, st.poc.control, 'dès la séance suivante');
    if (st.poor) add('Extrême plat dépassé', st.poor.rate, st.poor.excess, 'contre un extrême pointu');
    if (st.singles) add('Trou de profil comblé', st.singles.rate, st.singles.control, 'dès la séance suivante');
    if (bv && bv.n >= 20) add('Hausse après une ouverture sous la valeur', bv.up, st.openSame.base);
    if (av && av.n >= 20) add('Hausse après une ouverture au-dessus', av.up, st.openSame.base);
    if (st.eighty) add('« Règle des 80 % »', st.eighty.rate, st.eighty.control, 'autre bord de la valeur atteint');
    return R;
  }
  function renderStudy() {
    const body = root.querySelector('.tpostudybody'), st = data[kindNow()] && data[kindNow()].study;
    if (!st) { body.innerHTML = VIZ.empty('Pas encore de mesure pour cette paire'); return; }
    const R = studyRows(st), gap = R.filter(r => r.mark != null).reduce((a, r) => Math.max(a, Math.abs(r.v - r.mark)), 0), L = st.summary || [];
    VIZ.swap(body, `<p class="rd">${gap ? `Au mieux ${num(gap, 0)} point${gap >= 1.5 ? 's' : ''} d'écart avec un prix ordinaire : ces repères aident à lire la séance, ils ne donnent pas d'entrée à eux seuls.` : 'Ces repères aident à lire la séance, ils ne donnent pas d\'entrée à eux seuls.'}</p>` +
      `${VIZ.hbars(R, {max: 100, markText: 'un prix ordinaire', cls: 'slim'})}<div class="lg"><span><i style="background:${VIZ.C.acc}"></i>le repère</span><span><i class="wm"></i>un prix ordinaire au même endroit</span></div>` +
      `<p class="muted small">Mesuré sur ${esc(st.symbol)}${st.proxy ? ' (pas encore de mesure propre à cette paire)' : ''}, du ${esc(frDay(st.from))} au ${esc(frDay(st.to))}, ${VIZ.num(st.n)} séances.</p>` +
      (L.length ? VIZ.more('Chaque mesure en détail', `<ul>${L.map(x => { const v = VERD[x.verdict] || VERD.insuffisant; return `<li><span class="pill ${v[0]}">${v[1]}</span> ${esc(x.text)}</li>`; }).join('')}</ul>`) : ''));
  }
  // ---------- donnees ----------
  function message(html) {
    const m = root && root.querySelector('.tpomsg');
    if (!m) return;
    m.innerHTML = html || ''; m.hidden = !html;
  }
  async function load() {
    const sym = LT.st.symbol, k = kindNow();
    if (!sym || !on) return;
    if (LT.serverOld()) {                                             // nouvelles pages, ancien programme : /api/tpo n'existe pas encore
      message(`<b>Le programme du terminal qui tourne est une ancienne version</b> : il ne sait pas encore calculer le TPO.<br>` +
        `Ferme la fenêtre noire « Liq Terminal » (ou Ctrl+C dedans), puis relance <b>${esc(LT.LAUNCHER)}</b>.`);
      return;
    }
    const fine = opts().fine, rowsOf = {M: 120, W: 120, D: 120, '4h': 72, '1h': 40};
    try {
      const d = await LT.once('tpo', [sym, k, !!fine].join('|'), `/api/tpo?symbol=${sym}&kind=${k}&n=${N[k]}${fine ? '&rows=' + rowsOf[k] : ''}`);
      if (sym !== LT.st.symbol || k !== kindNow() || !on) return;
      if (!d.ready) { message('Données en cours de chargement…'); return; }
      message(!(d.sessions || []).length ? 'Pas encore de séance à afficher pour cette paire.' : '');
      data[k] = d;
      tc.setData(d, k); renderAct(); renderCtx(k); renderStudy();
    } catch (e) {
      if (LT.quiet(e)) return;                                          // V72 : lecture d'une autre paire, abandonnée
      message(/^HTTP 404$/.test(e.message) ? `Le programme du terminal ne connaît pas encore le TPO : ferme la fenêtre noire « Liq Terminal » puis relance <b>${esc(LT.LAUNCHER)}</b>.`
        : `TPO indisponible pour le moment : ${esc(e.message)}`);
    }
  }
  function loop() {
    raf = 0;
    if (!on) return;
    try { tc.tick(); } catch (e) { if (LT.showErr) LT.showErr(e, 'vue TPO'); }
    raf = requestAnimationFrame(loop);
  }
  function show() {
    const was = on;
    on = true;
    syncKinds();
    if (cur()) { tc.sig = ''; renderAct(); renderCtx(kindNow()); }
    renderStudy();
    if (!was) { load(); clearInterval(timer); timer = setInterval(load, 20000); }
    if (!raf) raf = requestAnimationFrame(loop);
  }
  function hide() { closeMenu(); on = false; clearInterval(timer); timer = null; if (raf) cancelAnimationFrame(raf); raf = 0; if (tc) tc.out(); }
  function refresh() {
    Object.keys(data).forEach(k => delete data[k]); fitKey = ''; sel.ids = [];
    if (tc) tc.clear();
    if (on) { renderAct(); load(); }
  }
  // prix en direct : la dernière tranche suit le prix (au plus deux fois par seconde)
  function onTick(price) {
    const d = cur();
    if (!on || !d || !(price > 0) || !tc || !tc.n) return;
    d.price = price;
    const now = Date.now();
    if (now - lastTick < 500) return;
    lastTick = now;
    const last = d.sessions && d.sessions[d.sessions.length - 1];
    if (last && last.marks && last.marks.current) { try { tc.series.update({time: tc.lastBar, value: price}); } catch (e) { /* tranche déjà dépassée : rechargée bientôt */ } }
  }
  function redraw() { if (tc) { tc.applyTheme(); tc.draw(); } }
  return {init, show, hide, refresh, onTick, redraw, active: () => on, _merge: merge};          // _merge : pour les tests
})();
