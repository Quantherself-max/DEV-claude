// Vue TPO. V59 : refaite comme le TPO de TradingView, sur UN graphique : le prix en ligne, un profil TPO par séance posé à son début (une
// case grise par tranche de temps à chaque prix touché, plus claire dans la zone de valeur), le POC en rouge prolongé vers la droite (les
// POC vierges, ou tous, ou aucun), la zone de valeur (VAH, VAL en pointillés jusqu'au profil suivant), la première heure (barre blanche
// au bord gauche), l'ouverture et la clôture, les VWAP glissants 7, 30, 90, 180 et 365 jours en escalier, le plus haut et le plus bas de
// ce qui est affiché. Séances d'1 jour (tranches de 30 minutes), d'1 semaine (4 heures), d'1 mois (1 jour), de 4 heures et d'1 heure
// (5 minutes). Molette : zoom ; glisser : déplacer (le temps et les prix, comme le graphique principal) ; double-clic : recadrer.
// Clic sur un profil : le choisir (Maj + clic : tous ceux entre deux, Ctrl + clic : un de plus), puis « Fusionner » : un seul profil pour
// plusieurs séances de suite (POC, zone de valeur et volume recalculés), comme sur TradingView ; clic droit : menu (fusionner avec la
// précédente, la suivante, jusqu'à la séance en cours, séparer). Fusions gardées par paire et type de séance. Les outils de dessin
// (dessins.js) sont aussi là, avec les mêmes dessins que le graphique principal.
// Avant (V17 à V58) : une colonne par type de séance, profils serrés côte à côte sans échelle du temps, lettres. Les mesures sur
// l'historique (type de journée, ouverture, règle des 80 %…) restent sous le graphique.
const TPO = (() => {
  'use strict';
  const KINDS = [['D', '1 jour', '30 minutes'], ['W', '1 semaine', '4 heures'], ['M', '1 mois', '1 jour'], ['4h', '4 heures', '5 minutes'], ['1h', '1 heure', '5 minutes']];
  const N = {M: 24, W: 26, D: 30, '4h': 42, '1h': 48};
  const SHOW = {D: 12, W: 10, M: 8, '4h': 10, '1h': 14};                 // séances visibles à l'ouverture
  const BPS = {D: 48, W: 42, M: 30, '4h': 48, '1h': 12};                 // tranches par séance (largeur d'une séance)
  const BR = Object.fromEntries(KINDS.map(([k, , b]) => [k, b]));
  const RV = [[7, '#5bd16a'], [30, '#3a9f52'], [90, '#e2c25a'], [180, '#e08a3c'], [365, '#c26be0']];
  const COL = {line: '#2b95a3', va: '#8d8d8d', out: '#5d5d5d', selVa: '#c9a64e', selOut: '#8a7238', poc: '#d23c3c', pocExt: 'rgba(210,60,60,0.42)',
    vaLine: 'rgba(230,230,230,0.72)', lab: '#cfcfcf', ib: '#f2f2f2', hl: 'rgba(150,165,190,0.6)', hlTag: '#25344f'};
  let LT = null, root = null, on = false, timer = null, raf = 0, lastTick = 0, tc = null, fitKey = '';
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
  const units = st => (st && st.units) || {next: 'la séance suivante', mid: '5 séances'};
  const ibRange = d => ((d && d.ibRange) || 'la fourchette de la première heure').replace(/^la /, '');
  const opts = () => LT.st.tpoOpts;
  const kindNow = () => (KINDS.some(x => x[0] === opts().kind) ? opts().kind : 'D');
  const kinds = () => KINDS.filter(([k]) => k === kindNow());
  const cur = () => { const d = data[kindNow()]; return d && d.symbol === LT.st.symbol ? d : null; };
  const SHAPE_SHORT = {P: 'P', b: 'b', D: 'D', I: 'I', B: 'B'};
  const VERD = {net: ['ok', 'mesuré'], contraire: ['warn', 'effet contraire'], instable: ['warn', 'instable'], faible: ['warn', 'faible'], description: ['', 'fréquence'], hasard: ['', '≈ hasard'], insuffisant: ['', '—']};

  function init(lt, host) {
    LT = lt; root = host;
    const o = opts(), cb = (key, lab, title) => `<label class="small" title="${esc(title)}"><input type="checkbox" data-tpo-o="${key}"> ${lab}</label>`;
    root.innerHTML = `<div class="tpobar"><span class="seg mini tpokinds">${KINDS.map(([k, lab, br]) => `<button type="button" data-tk="${k}" title="Une séance de ${lab}, tranches de ${br}">${lab}</button>`).join('')}</span>` +
      `<span class="tpsep"></span><span class="muted small">VWAP glissants</span>` +
      RV.map(([n, c]) => `<label class="small" title="VWAP des ${n} derniers jours (prix moyen pondéré par le volume), recalculé chaque jour"><input type="checkbox" data-tpo-o="rv${n}"><i class="tpodot" style="background:${c}"></i>${n} j</label>`).join('') +
      `<span class="tpsep"></span>` + cb('va', 'zone de valeur', 'VAH et VAL (70 % des tranches autour du POC), en pointillés jusqu\'au profil suivant') +
      cb('ib', 'première heure', 'Barre blanche au bord gauche du profil : la fourchette de la première heure (le lundi pour la semaine, la première semaine pour le mois)') +
      cb('oc', 'ouverture et clôture', 'Prix d\'ouverture (à gauche du profil) et de clôture (à droite de sa ligne)') +
      `<label class="small" title="POC prolongés vers la droite : ceux que le prix n'a jamais retraversés (vierges), tous, ou aucun">POC prolongés <select data-tpo-o="poc"><option value="naked">vierges</option><option value="all">tous</option><option value="none">aucun</option></select></label>` +
      cb('hl', 'plus haut et plus bas', 'Plus haut et plus bas de ce qui est affiché, en pointillés, avec leur prix sur l\'échelle') +
      cb('fine', 'lignes fines', 'Lignes de prix plus fines : plus de détails, mais les taux mesurés correspondent aux lignes normales') +
      `<span class="spacer"></span><span class="muted small">clic : choisir un profil · Maj + clic : plusieurs · clic droit : fusionner · molette : zoom · double-clic : recadrer</span></div>` +
      `<section class="panel k-tpo tpochart"><div class="phead"><span class="ptitle" data-title>TPO</span><span class="ptools">` +
      `<button type="button" class="ddb elbtn drawbtn" data-drawbtn title="Outils de dessin : lignes de tendance, lignes horizontales et verticales, rectangles, texte (les mêmes dessins que sur le graphique principal)">✎ Dessin</button></span></div>` +
      `<div class="pbody"><canvas class="heat"></canvas><div class="chart"></div><canvas class="ov"></canvas><div class="tpoact" data-act></div><div class="tip" hidden></div><div class="tpomsg" hidden></div></div></section>` +
      `<div class="tpoinfo"><div class="tpoctx" data-ctx></div><div class="tpofoot muted small" data-foot></div></div>` +
      `<details class="tpostudy"><summary>Ce que dit l'historique sur ces repères</summary><div class="tpostudybody muted small">Chargement…</div></details>`;
    root.querySelectorAll('[data-tpo-o]').forEach(el => { const key = el.dataset.tpoO; if (el.type === 'checkbox') el.checked = !!o[key]; else el.value = o[key]; });
    syncKinds();
    root.addEventListener('change', e => {
      const t = e.target.closest('[data-tpo-o]');
      if (!t) return;
      const key = t.dataset.tpoO;
      opts()[key] = t.type === 'checkbox' ? t.checked : t.value;
      LT.savePrefs();
      if (key === 'fine') { delete data[kindNow()]; load(); }
      else { if (/^rv/.test(key) && cur()) tc.syncRv(cur()); tc.sig = ''; }
    });
    root.querySelector('.tpokinds').addEventListener('click', e => {
      const b = e.target.closest('[data-tk]'); if (!b || b.dataset.tk === kindNow()) return;
      opts().kind = b.dataset.tk; LT.savePrefs(); syncKinds(); sel.ids = []; renderAct();
      if (cur()) { tc.setData(cur(), kindNow()); renderCtx(kindNow()); renderStudy(); } else tc.clear();
      load();
    });
    root.querySelector('[data-drawbtn]').addEventListener('click', () => {
      if (tc && tc.tr) tc.tr.fold(!tc.tr.store.fold);
      else if (LT.toast) LT.toast('Les outils de dessin n\'ont pas pu se charger (fichier dessins.js) : recharge la page');
    });
    tc = new TChart(root.querySelector('.tpochart'));
  }
  function syncKinds() {
    root.querySelectorAll('[data-tk]').forEach(b => b.classList.toggle('on', b.dataset.tk === kindNow()));
    const k = KINDS.find(x => x[0] === kindNow());
    root.querySelector('[data-title]').textContent = `TPO · séances de ${k[1]} · tranches de ${k[2]}`;
  }

  // ---------- le graphique : prix en ligne, profils, VWAP glissants (bibliothèque du graphique principal) ----------
  class TChart {
    constructor(host) {
      this.host = host; this.body = host.querySelector('.pbody');
      this.under = host.querySelector('canvas.heat'); this.uctx = this.under.getContext('2d');
      this.over = host.querySelector('canvas.ov'); this.octx = this.over.getContext('2d');
      this.tip = host.querySelector('.tip');
      this.leg = document.createElement('div'); this.leg.className = 'legend tpoleg'; this.body.appendChild(this.leg); this.legKey = '';
      this.times = []; this.n = 0; this.lastBar = 0; this.perS = 1800; this.bars = new Map(); this.rv = {}; this.geo = []; this.sig = ''; this.hlKey = ''; this.hl = null;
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
    fit(k) {
      const b = BPS[k] || 48;
      this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, this.n - SHOW[k] * b), to: this.n + Math.round(b * 1.6)});
      this.chart.priceScale('right').applyOptions({autoScale: true});
    }
    // VWAP glissants : un point par jour, en escalier, prolongé jusqu'à la dernière tranche
    syncRv(d) {
      const o = opts(), first = this.times[0], last = this.lastBar, R = d.rolling || {};
      RV.forEach(([n, col]) => {
        const src = R[n] || R[String(n)] || [];
        let s = this.rv[n];
        if (!o['rv' + n] || !src.length || !this.n) { if (s) { this.chart.removeSeries(s); delete this.rv[n]; } return; }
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
        s.setData(pts);
      });
    }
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
      b.addEventListener('mouseleave', () => { this.tip.hidden = true; });
    }
    rel(e) { const r = this.body.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; }
    // profil sous le pointeur : entre son début et la fin de sa séance (ou de ses cases si elles vont plus loin)
    hit(x, y) {
      const c = this.geo.filter(g => x >= g.x0 - 2 && x <= Math.max(g.x0 + g.w, g.xe));
      if (!c.length) return null;
      return c.find(g => y >= g.top - 4 && y <= g.bot + 4) || c[c.length - 1];
    }
    hover(e) {
      const tip = this.tip;
      if (e.buttons || !e.target.closest('.chart')) { tip.hidden = true; return; }
      const p = this.rel(e), g = p.x <= this.plotWidth() ? this.hit(p.x, p.y) : null;
      if (!g || p.y < g.top - 4 || p.y > g.bot + 4) { tip.hidden = true; return; }
      const s = g.s, k = kindNow(), f = LT.fmtP, c = s.ctx || {};
      tip.innerHTML = `<b>${esc(g.it.merged ? `${g.it.n} séances fusionnées, depuis ${when(k, s.start)}` : when(k, s.start))}</b>${s.marks && s.marks.current ? ' · en cours' : ''}<br>` +
        `POC <b>${f(s.poc)}</b>${s.marks && s.marks.poc && s.marks.poc.naked ? ' (vierge)' : ''} · zone de valeur ${f(s.val)} – ${f(s.vah)}<br>` +
        `ouverture ${f(s.open)} · clôture ${f(s.close)} · ${f(s.low)} – ${f(s.high)}<br>` +
        (g.ib ? `première heure ${f(g.ib[0])} – ${f(g.ib[1])}<br>` : '') +
        (c.dayType ? `<span class="muted">${esc(c.dayType.label)}${c.dayType.provisional ? ' (en cours)' : ''}${s.shape ? ' · forme ' + esc(SHAPE_SHORT[s.shape] || s.shape) : ''}</span><br>` : '') +
        '<span class="muted">clic : choisir · clic droit : fusionner</span>';
      tip.hidden = false;
      const r = this.body.getBoundingClientRect();
      tip.style.left = Math.max(4, Math.min(r.width - 270, p.x + 16)) + 'px'; tip.style.top = Math.max(4, Math.min(r.height - 130, p.y - 20)) + 'px';
    }
    tick() {
      if (!this.visible()) return;
      const ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange(), d = cur(), pr = d && d.price > 0 ? d.price : 1;
      const s = [r ? r.from.toFixed(2) + ':' + r.to.toFixed(2) : '', this.series.priceToCoordinate(pr), this.series.priceToCoordinate(pr * 1.01), this.body.clientWidth, this.body.clientHeight,
        this.n, sel.ids.join(), LT.st.theme, JSON.stringify(opts())].join('|');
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
      this.legend(d);
      if (this.tr) { try { this.tr.render(); } catch (e) { if (LT.showErr) LT.showErr(e, 'outils de dessin (TPO)'); } }
    }
    // légende en haut à gauche : le symbole, le prix et la valeur de chaque VWAP glissant affiché (comme TradingView)
    legend(d) {
      const f = LT.fmtP, k = KINDS.find(x => x[0] === kindNow()), parts = [];
      if (d) {
        parts.push(`<b>${esc(LT.st.symbol.replace(/USDT$/, ''))}</b> <span class="muted">TPO ${esc(k[1])} · ${esc(k[2])}</span> <b class="tpolp">${f(d.price)}</b>`);
        RV.forEach(([n, col]) => {
          const s = this.rv[n], pts = s && s.data ? s.data() : null, v = pts && pts.length ? pts[pts.length - 1].value : null;
          if (v != null) parts.push(`<span style="color:${col}">VWAP ${n} j ${f(v)}</span>`);
        });
      }
      const html = parts.join('');
      if (html !== this.legKey) { this.legKey = html; this.leg.innerHTML = html; this.leg.hidden = !html; }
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
      const font = `500 10px ${th().font}`;
      U.save(); U.beginPath(); U.rect(0, 0, pw, cb); U.clip();
      O.save(); O.beginPath(); O.rect(0, 0, pw, cb); O.clip();
      O.font = font; O.textBaseline = 'middle';
      // 1. POC prolongés vers la droite (sous les profils)
      geo.forEach(g => {
        const s = g.s, naked = !!(s.marks && s.marks.poc && s.marks.poc.naked);
        if (!(o.poc === 'all' || (o.poc === 'naked' && naked))) return;
        const y = Y(s.poc); if (y == null || y < 0 || y > cb) return;
        U.strokeStyle = COL.pocExt; U.lineWidth = 1; U.beginPath(); U.moveTo(Math.max(0, g.x0 + g.w), Math.round(y) + 0.5); U.lineTo(pw, Math.round(y) + 0.5); U.stroke();
      });
      // 2. les profils : une case par tranche à chaque prix (plus claire dans la zone de valeur)
      geo.forEach(g => {
        const s = g.s;
        if (g.x0 > pw || g.x0 + g.w < 0) return;
        const gap = bw >= 4;
        s.rows.forEach(r => {
          if (!r[1]) return;
          const yt = Math.round(Y(r[0] + step)), yb2 = Math.round(Y(r[0]));
          if (yb2 < 0 || yt > cb) return;
          const inVA = r[0] >= s.val - eps && r[0] + step <= s.vah + eps, hh = Math.max(1, yb2 - yt);
          U.fillStyle = g.sel ? (inVA ? COL.selVa : COL.selOut) : inVA ? COL.va : COL.out;
          if (gap && hh >= 3) for (let c = 0; c < r[1]; c++) U.fillRect(g.x0 + c * bw, yt, bw - 1, hh - 1);
          else U.fillRect(g.x0, yt, r[1] * bw, hh >= 3 ? hh - 1 : hh);
        });
        // POC : trait rouge sur toute la ligne du profil
        const y = Y(s.poc);
        if (y != null) { const row = s.rows.find(r => r[0] <= s.poc + eps && s.poc < r[0] + step - eps); U.fillStyle = COL.poc; U.fillRect(g.x0, Math.round(y) - 1, Math.max(bw, (row ? row[1] : 1) * bw), 2); }
        // première heure : barre blanche au bord gauche
        if (o.ib && g.ib) { const a = Y(g.ib[1]), b = Y(g.ib[0]); if (a != null && b != null) { U.fillStyle = COL.ib; U.fillRect(g.x0 - 2, Math.round(a), 2, Math.max(2, Math.round(b - a))); } }
        if (g.sel) { U.setLineDash([4, 3]); U.strokeStyle = 'rgba(255,196,64,0.9)'; U.lineWidth = 1; U.strokeRect(g.x0 - 3.5, Math.round(g.top) - 3.5, Math.max(g.w, g.xe - g.x0) + 7, Math.round(g.bot - g.top) + 7); U.setLineDash([]); }
      });
      // 3. zone de valeur : pointillés jusqu'au profil suivant ; étiquettes à gauche de chaque profil, clôture à droite de sa ligne
      geo.forEach(g => {
        const s = g.s;
        if (g.xn < 0 || g.x0 > pw) return;
        if (o.va) {
          U.setLineDash([2, 3]); U.strokeStyle = COL.vaLine; U.lineWidth = 1;
          [s.vah, s.val].forEach(p => { const y = Y(p); if (y == null) return; U.beginPath(); U.moveTo(g.x0, Math.round(y) + 0.5); U.lineTo(g.xn, Math.round(y) + 0.5); U.stroke(); });
          U.setLineDash([]);
        }
        if (g.x0 < 8 || g.x0 > pw) return;
        const labs = [[Y(s.poc), 'POC ▸', COL.poc]];
        if (o.va) labs.push([Y(s.vah), 'VAH ▸', COL.lab], [Y(s.val), 'VAL ▸', COL.lab]);
        if (o.oc) labs.push([Y(s.open), 'Ouverture ▸', COL.lab]);
        const L = labs.filter(l => l[0] != null && l[0] > 0 && l[0] < cb).sort((a, b) => a[0] - b[0]);
        for (let i = 1; i < L.length; i++) if (L[i][0] - L[i - 1][0] < 11) L[i][0] = L[i - 1][0] + 11;   // jamais l'une sur l'autre
        O.textAlign = 'right';
        L.forEach(([y, txt, col]) => { O.fillStyle = 'rgba(10,10,10,0.55)'; const tw = O.measureText(txt).width; O.fillRect(g.x0 - 6 - tw, y - 6, tw + 3, 12); O.fillStyle = col; O.fillText(txt, g.x0 - 5, y + 0.5); });
        if (o.oc) {
          const y = Y(s.close), row = s.rows.find(r => r[0] <= s.close + eps && s.close < r[0] + step - eps);
          if (y != null && y > 0 && y < cb) { O.textAlign = 'left'; O.fillStyle = COL.lab; O.fillText('◂ Clôture', g.x0 + (row ? row[1] : 1) * bw + 4, y + 0.5); }
        }
      });
      U.restore();
      // 4. plus haut et plus bas de ce qui est affiché
      const hl = o.hl ? this.visHL() : null;
      if (hl) {
        U.save(); U.beginPath(); U.rect(0, 0, pw, cb); U.clip();
        U.setLineDash([1, 3]); U.strokeStyle = COL.hl; U.lineWidth = 1;
        hl.forEach(p => { const y = Y(p); if (y == null) return; U.beginPath(); U.moveTo(0, Math.round(y) + 0.5); U.lineTo(pw, Math.round(y) + 0.5); U.stroke(); });
        U.setLineDash([]); U.restore();
      }
      // 5. noms des VWAP glissants au bout de leur ligne
      const xr = this.xOf(this.lastBar), tags = [];
      RV.forEach(([n, col]) => {
        const s = this.rv[n]; if (!s) return;
        const pts = s.data ? s.data() : null, last = pts && pts.length ? pts[pts.length - 1] : null;
        const v = last && last.value != null ? last.value : null, y = v == null ? null : Y(v);
        if (y != null && y > 6 && y < cb - 6) tags.push([y, `VWAP ${n} j`, col]);
      });
      tags.sort((a, b) => a[0] - b[0]);
      for (let i = 1; i < tags.length; i++) if (tags[i][0] - tags[i - 1][0] < 12) tags[i][0] = tags[i - 1][0] + 12;
      O.textAlign = 'left'; O.font = `600 10px ${th().font}`;
      tags.forEach(([y, txt, col]) => { if (xr == null) return; const x = Math.min(pw - O.measureText(txt).width - 4, xr + 10); O.fillStyle = col; O.fillText(txt, x, y - 7); });
      O.restore();
      // étiquettes du plus haut et du plus bas sur l'échelle des prix
      if (hl) {
        const aw = w - pw;
        O.font = `600 10px ${th().font}`; O.textBaseline = 'middle';
        [[hl[1], 'Haut'], [hl[0], 'Bas']].forEach(([p, nm]) => {
          const y = Y(p); if (y == null || y < 0 || y > cb) return;
          if (aw > 30) { O.fillStyle = COL.hlTag; O.fillRect(pw, Math.round(y) - 8, aw, 16); O.fillStyle = '#dfe6f5'; O.textAlign = 'center'; O.fillText(f(p), pw + aw / 2, Math.round(y) + 0.5); }
          O.textAlign = 'right'; const tw = O.measureText(nm).width; O.fillStyle = COL.hlTag; O.fillRect(pw - tw - 8, Math.round(y) - 8, tw + 8, 16); O.fillStyle = '#dfe6f5'; O.fillText(nm, pw - 4, Math.round(y) + 0.5);
        });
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
    const k = kindNow(), ch = chosen(), gr = groups(k), btn = (act, lab, title) => `<button class="tpobtn" data-a="${act}" title="${esc(title)}">${lab}</button>`;
    const b = [];
    if (ch.length) {
      const n = ch.reduce((a, c) => a + c.n, 0);
      if (ch.length > 1) b.push(btn('merge', `Fusionner (${n})`, 'Un seul profil pour ces séances et toutes celles entre elles : POC, zone de valeur et volume recalculés'));
      if (ch.some(c => c.merged)) b.push(btn('split', 'Séparer', 'Revenir aux séances une par une'));
      b.push(btn('clear', '✕', 'Ne plus rien choisir'));
    } else if (gr.merge.length) b.push(btn('splitall', 'Tout séparer', 'Défaire toutes les fusions de ce type de séance'));
    const html = b.join('');
    if (box.dataset.h !== html) { box.innerHTML = html; box.dataset.h = html; }
    box.onclick = ev => { const t = ev.target.closest('[data-a]'); if (t) act(t.dataset.a); };
  }
  function act(a, list) {
    const k = kindNow(), gr = groups(k), ch = list || chosen();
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
    const el = menuEl = document.createElement('div');
    el.className = 'tpomenu';
    el.innerHTML = rows.map((r, j) => r ? `<button data-m="${j}" title="${esc(r.title)}">${esc(r.lab)}</button>` : '<hr>').join('') +
      '<div class="muted small">Maj + clic : choisir plusieurs séances</div>';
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
  // ---------- contexte de la seance en cours et chiffres mesures (HTML) ----------
  function renderCtx(k) {
    const sec = root, d = data[k];
    if (!sec || !d || !d.sessions || !d.sessions.length) return;
    const s = d.sessions[d.sessions.length - 1], c = s.ctx || {}, st = d.study, chips = [];
    const chip = (txt, title, cls = '') => chips.push(`<span class="tpochip ${cls}" title="${esc(title)}">${esc(txt)}</span>`);
    if (c.dayType) {
      const f = st && st.dayTypes ? Object.entries(st.dayTypes).filter(([g]) => g.split('_')[0] === c.dayType.code).reduce((a, [, v]) => a + v, 0) : null;
      chip(c.dayType.label + (c.dayType.provisional ? ' (en cours)' : ''), c.dayType.text + (f ? ` Fréquence sur l'historique : ${pct(f)} des séances.` : ''), 'type');
    }
    if (s.shape) chip('forme ' + SHAPE_SHORT[s.shape], s.shapeText || '');
    if (c.va) chip({higher: 'valeur ↑', lower: 'valeur ↓', inside: 'valeur intérieure', outside: 'valeur extérieure', overlapHigher: 'valeur ↗', overlapLower: 'valeur ↘'}[c.va.code] || c.va.code, c.va.text);
    const e8 = c.eighty, rate8 = st && st.eighty && st.eighty.rate != null ? ` Mesuré sur l'historique : objectif atteint ${pct(st.eighty.rate)} du temps (${st.eighty.n} cas), pas 80 %.` : '';
    const has80 = ['D', 'W', 'M'].includes(k), u = units(st), ibr = ibRange(d);
    if (c.open) {
      const og = st && st.openSame && st.openSame.groups ? st.openSame.groups[c.open.code] : null;
      chip({aboveRange: 'ouverture hors fourchette ↑', belowRange: 'ouverture hors fourchette ↓', aboveValue: 'ouverture au-dessus de la valeur', belowValue: 'ouverture sous la valeur', inValue: 'ouverture dans la valeur'}[c.open.code] || c.open.code,
        c.open.text + (og ? ` Mesuré : ces séances finissent en hausse ${pct(og.up)} du temps (moyenne ${pct(st.openSame.base)}), amplitude ×${num(og.rangeX, 2)}.` : '') +
        (has80 && e8 && !e8.trigger ? ` Si deux tranches de ${BR[k]} clôturent dans la valeur précédente, la « règle des 80 % » visera ${LT.fmtP(e8.target)}.` + rate8 : ''),
        c.open.code === 'belowValue' || c.open.code === 'belowRange' ? 'up' : c.open.code === 'aboveValue' || c.open.code === 'aboveRange' ? 'dn' : '');
    }
    if (has80 && e8 && e8.trigger) chip(`règle des 80 % : ${e8.reached ? 'objectif atteint' : 'objectif ' + LT.fmtP(e8.target)}`,
      `Ouverture hors de la valeur précédente puis deux tranches clôturées dedans : objectif l'autre bord (${LT.fmtP(e8.target)}).` + rate8, e8.reached ? 'ok' : 'warn');
    if (s.ibStats && s.ibStats.complete) chip(`${ibr} ${s.ibStats.extUp > 0 && s.ibStats.extDn > 0 ? 'cassée des deux côtés' : s.ibStats.extUp > 0 ? 'cassée par le haut' : s.ibStats.extDn > 0 ? 'cassée par le bas' : 'intacte'}`,
      `« Première heure » de la séance (initial balance) : ${d.ibName || 'première heure'}. Hauteur : ${LT.fmtP(s.ibStats.range)}. Extensions : haut ×${num(1 + s.ibStats.extUp, 2)}, bas ×${num(1 + s.ibStats.extDn, 2)}.` +
      (st && st.ib ? ` Mesuré : une cassure atteint ×1,5 ${pct(st.ib.ext15)} du temps et ×2 ${pct(st.ib.ext2)}.` : ''));
    chip(`rotation ${s.rotation > 0 ? '+' : ''}${s.rotation}`, 'Facteur de rotation : +1 / −1 par plus haut et plus bas plus hauts / plus bas que la tranche précédente. Positif : les acheteurs mènent la séance.', s.rotation > 3 ? 'up' : s.rotation < -3 ? 'dn' : '');
    const tA = s.tpoAbove || 0, tB = s.tpoBelow || 0;
    if (tA + tB) chip(`lettres ${Math.round(tA / (tA + tB) * 100)} % au-dessus du POC`, 'Répartition des lettres de part et d\'autre du POC : beaucoup au-dessus = la séance a surtout échangé plus haut que son prix central.');
    sec.querySelector('[data-ctx]').innerHTML = chips.join('');
    const foot = [];
    if (st) {
      foot.push(`<span title="Mesuré sur ${esc(st.symbol)} (${esc(st.from)} → ${esc(st.to)}, ${st.n} séances)${st.proxy ? ' : mesure du bitcoin, pas de cette paire' : ''}">Mesuré :</span>`);
      foot.push(`<span class="pr">━</span> poor high / low dépassé dès ${u.next} ${pct(st.poor.rate)} (extrême avec queue : ${pct(st.poor.excess)})`);
      foot.push(`POC retraversé ${pct(st.poc.rate)} (témoin ${pct(st.poc.control)})`);
      const sg = st.singles, rc = sg.reaction;
      foot.push(`<span class="tsp">▭</span> <span title="Témoin : la même bande au même endroit de séances semblables où ces prix ont été échangés. Au premier retour du prix, la zone tient (rebond d'au moins sa hauteur avant d'être traversée)${rc && rc.rate != null ? ` ${pct(rc.rate)} du temps, contre ${pct(rc.control)} pour les témoins` : ''}.">single prints comblés dès ${u.next} ${pct(sg.rate)} (témoin ${pct(sg.control)})${sg.verdict === 'contraire' ? ' : pas un aimant' : ''}</span>`);
    }
    sec.querySelector('[data-foot]').innerHTML = foot.join(' · ');
  }
  function renderStudy() {
    const body = root.querySelector('.tpostudybody');
    const items = [], seen = new Set();
    let src = null, from = null, to = null;
    kinds().forEach(([k]) => {
      const st = data[k] && data[k].study;
      if (!st) return;
      src = st;
      if (!from || st.from < from) from = st.from;
      if (!to || st.to > to) to = st.to;
      (st.summary || []).forEach(x => { if (!seen.has(x.text)) { seen.add(x.text); items.push(x); } });
    });
    if (!src) { body.innerHTML = 'Pas encore de mesure disponible pour cette paire.'; return; }
    body.innerHTML = `<p>Mesure faite avec exactement le moteur du terminal sur ${esc(src.symbol)} (${esc(src.source || '')}), ${esc(from)} → ${esc(to)}` +
      `${src.proxy ? ' — mesure du bitcoin, pas encore de rapport pour cette paire (outil : tools/run_tpo_study.py)' : ''}. Les single prints sont comparées à la même bande placée au même endroit ` +
      `de séances semblables ; les autres repères à un témoin placé à la même distance du prix. « Mesuré » = écart net et de même sens sur les deux moitiés de la période.</p><ul>` +
      items.map(x => { const v = VERD[x.verdict] || VERD.insuffisant; return `<li><span class="pill ${v[0]}">${v[1]}</span> ${esc(x.text)}</li>`; }).join('') + '</ul>';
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
      const d = await LT.api(`/api/tpo?symbol=${sym}&kind=${k}&n=${N[k]}${fine ? '&rows=' + rowsOf[k] : ''}`);
      if (sym !== LT.st.symbol || k !== kindNow() || !on) return;
      if (!d.ready) { message('Données en cours de chargement…'); return; }
      message(!(d.sessions || []).length ? 'Pas encore de séance à afficher pour cette paire.' : '');
      data[k] = d;
      tc.setData(d, k); renderAct(); renderCtx(k); renderStudy();
    } catch (e) {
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
  function hide() { closeMenu(); on = false; clearInterval(timer); timer = null; if (raf) cancelAnimationFrame(raf); raf = 0; if (tc) tc.tip.hidden = true; }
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
