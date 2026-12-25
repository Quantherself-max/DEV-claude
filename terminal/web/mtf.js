// Grille multi-unites (V16) : le meme actif sur plusieurs unites de temps a la fois (2 a 5 graphiques, unite au choix pour chacun).
// Chaque graphique : bougies (la bougie en cours bouge a chaque transaction), VWAP du jour (+/- 1 ecart-type) et de la semaine, profil de la
// seance colle a l'echelle des prix (POC, VAH, VAL), plus hauts / bas de la veille, de la semaine et du mois precedents.
// Le reticule est synchronise : meme instant et meme prix sur tous les graphiques. Une ligne resume l'alignement des unites (des faits,
// pas un signal : aucun de ces alignements n'a ete valide par le backtest du terminal).
// V28 : la meme grille sert l'onglet « BTC + SOL » : un graphique par instrument (meme unite de temps), les idees envoyees de chacun
// dessinees a leurs niveaux, et en tete les setups qui vont ensemble (une idee et sa couverture sur l'autre instrument).
// V69 : en tete, qui fait mieux sur 24 heures ; tendance et prix moyen en etiquettes ; noms des niveaux au bord droit, jamais superposes.
const MTF = (() => {
  'use strict';
  const TFS = ['1m', '3m', '5m', '15m', '1h', '4h', '1d', '1w', '1M'];                      // V36 : 1 minute, semaine et mois
  const SEC = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800, '1M': 2678400};
  const NAME = {'1m': '1 min', '3m': '3 min', '5m': '5 min', '15m': '15 min', '1h': '1 heure', '4h': '4 heures', '1d': '1 jour', '1w': '1 semaine', '1M': '1 mois'};
  const DEF = ['5m', '15m', '1h', '4h', '1d'];
  let LT = null, root = null, cells = null, charts = [], timer = null, on = false, raf = 0, alignAt = 0, pair = null;

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const pct = v => (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2).replace('.', ',') + ' %';
  const cap = s => String(s || '').replace('dern.', 'dernière').replace(/^./, c => c.toUpperCase());
  function ema(vals, n) {
    const k = 2 / (n + 1), out = [];
    let e = null;
    vals.forEach((v, i) => { e = e == null ? v : v * k + e * (1 - k); out.push(i >= n - 1 ? e : null); });
    return out;
  }

  class Mini {
    constructor(host, idx, sym) {
      this.host = host; this.idx = idx; this.sym = sym || null; this.data = null; this.bars = []; this.lines = []; this.marks = []; this.sig = ''; this.cdKey = '';
      host.className = 'mcell';
      host.innerHTML = `<div class="mhead">${sym ? `<b class="msym">${esc(sym.replace('USDT', ''))}</b>` : ''}<select data-mtf-tf="${idx}" aria-label="Unité de temps du graphique ${idx + 1}">${TFS.map(t => `<option value="${t}">${NAME[t]}</option>`).join('')}</select>` +
        `<span class="mfacts muted small"></span><span class="spacer"></span><span class="mcd muted small" title="Temps restant avant la clôture de la bougie en cours"></span>` +
        `<button class="mini mopen" title="Ouvrir cette unité dans le graphique principal (carnet, poches, zones…)">⤢</button></div>` +
        `<div class="mbody"><div class="chart"></div><canvas class="ov"></canvas></div>`;
      this.body = host.querySelector('.mbody');
      this.ov = host.querySelector('.ov'); this.ctx = this.ov.getContext('2d');
      this.chart = LightweightCharts.createChart(host.querySelector('.chart'), {autoSize: true, crosshair: {mode: LightweightCharts.CrosshairMode.Normal},
        rightPriceScale: {scaleMargins: {top: 0.08, bottom: 0.08}}, timeScale: {timeVisible: true, secondsVisible: false, rightOffset: 8}});
      this.series = this.chart.addCandlestickSeries({borderVisible: false, priceLineVisible: true, priceLineStyle: 2});
      const line = o => this.chart.addLineSeries({lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null, ...o});
      this.vD = line({lineWidth: 1.5}); this.uD = line({lineWidth: 1, lineStyle: 2}); this.lD = line({lineWidth: 1, lineStyle: 2}); this.vW = line({lineWidth: 1, lineStyle: 1});
      this.chart.subscribeCrosshairMove(p => sync(this, p));
      host.querySelector('select').addEventListener('change', e => { this.setTf(e.target.value); if (!this.sym) { LT.st.mtf.tfs[this.idx] = this.tf; LT.savePrefs(); } });
      host.querySelector('.mopen').onclick = () => { if (this.sym && this.sym !== LT.st.symbol) LT.switchSymbol(this.sym); LT.openTf(this.tf); };
      this.applyTheme();
    }
    th() { return Panel.TH[LT.st.theme] || Panel.TH.nuit; }
    applyTheme() {
      const t = this.th();
      this.chart.applyOptions({layout: {background: {type: 'solid', color: t.bg}, textColor: t.text, fontFamily: t.font, fontSize: Math.min(11, t.fontSize)},
        grid: {vertLines: {color: t.grid}, horzLines: {color: t.grid}}, rightPriceScale: {borderColor: t.border}, timeScale: {borderColor: t.border},
        crosshair: {vertLine: {color: t.cross, labelBackgroundColor: t.crossLabel}, horzLine: {color: t.cross, labelBackgroundColor: t.crossLabel}}});
      this.series.applyOptions({upColor: t.up, downColor: t.down, wickUpColor: t.up, wickDownColor: t.down, priceLineColor: t.price});
      this.vD.applyOptions({color: t.vwap}); this.uD.applyOptions({color: t.band}); this.lD.applyOptions({color: t.band});
      this.vW.applyOptions({color: LT.st.theme === 'nuit' ? 'rgba(242,242,242,0.45)' : 'rgba(76,175,80,0.7)'});
      this.levelLines();
      this.sig = '';
    }
    setTf(tf) {
      this.tf = SEC[tf] ? tf : '1h';
      this.host.querySelector('select').value = this.tf;
      this.data = null; this.bars = []; this.series.setData([]); [this.vD, this.uD, this.lD, this.vW].forEach(s => s.setData([]));
      this.load(true);
    }
    symbol() { return this.sym || LT.st.symbol; }
    async load(reset) {
      const sym = this.symbol(), tf = this.tf;
      if (!sym) return;
      let d;
      try { d = await LT.once('mtf' + (this.sym || this.idx), sym + '|' + tf, `/api/mtf?symbol=${sym}&tf=${tf}`); }
      catch (e) { if (!LT.quiet(e) && !this.dead) this.host.querySelector('.mfacts').textContent = 'indisponible : ' + e.message; return; }
      if (this.dead || sym !== this.symbol() || tf !== this.tf || !d.ready) return;           // V72 : réponse arrivée après la fermeture de ce graphique (autre vue, moins de graphiques)
      const first = !this.data;
      this.data = d;
      const live = this.bars.length ? this.bars[this.bars.length - 1] : null;
      this.bars = d.candles.map(c => ({time: c[0], open: c[1], high: c[2], low: c[3], close: c[4]}));
      const last = this.bars[this.bars.length - 1];
      if (live && last && live.time === last.time) { last.high = Math.max(last.high, live.high); last.low = Math.min(last.low, live.low); last.close = live.close; }
      else if (live && last && live.time > last.time) this.bars.push(live);            // la transaction en direct a deja ouvert la bougie suivante
      if (last) { const pf = LT.pxFormat(last.close); [this.series, this.vD, this.uD, this.lD, this.vW].forEach(s => s.applyOptions({priceFormat: pf})); }   // V42 : PUMP
      this.series.setData(this.bars);
      const cuts = d.cuts || {}, pts = (v, k) => LT.linePts(d.times || [], v, cuts[k]);
      this.vD.setData(pts(d.vwapD, 'D'));
      this.uD.setData(pts(d.vwapD && d.sdD ? d.vwapD.map((x, i) => x == null || d.sdD[i] == null ? null : x + d.sdD[i]) : null, 'D'));
      this.lD.setData(pts(d.vwapD && d.sdD ? d.vwapD.map((x, i) => x == null || d.sdD[i] == null ? null : x - d.sdD[i]) : null, 'D'));
      this.vW.setData(pts(d.vwapW, 'W'));
      this.levelLines();
      if (first || reset) this.resetView();
      this.facts();
      this.sig = '';
    }
    resetView() {
      const n = this.bars.length; if (!n) return;
      const w = this.chart.timeScale().width() || 400, small = w < 480, N = small ? 64 : 110, k = Math.max(1, Panel.profKinds(LT.st.mainOpts).filter(k => ['D', 'W', 'M'].includes(k)).length), f = Math.min(0.55, (k * (this.profW(w) + 8) + (small ? 60 : 28)) / w);      // petit écran : moins de bougies, la place des noms à droite
      this.chart.timeScale().setVisibleLogicalRange({from: Math.max(0, n - N), to: n + Math.ceil(N * f / (1 - f)) + 3});
      this.chart.priceScale('right').applyOptions({autoScale: true});   // V69 : l'échelle des prix se recale (échelle tirée à la main, autre paire)
    }
    profW(w) { return Math.round(Math.min(90, Math.max(40, w * 0.16))); }
    levelLines() {
      this.lines.forEach(l => this.series.removePriceLine(l)); this.lines = []; this.marks = [];
      const d = this.data; if (!d) return;
      (d.levels || []).forEach(l => this.lines.push(this.series.createPriceLine({price: l.price, color: LT.st.theme === 'nuit' ? 'rgba(170,170,170,0.55)' : 'rgba(180,184,196,0.55)',
        lineWidth: 1, lineStyle: 3, axisLabelVisible: false, title: ''})));
      if (this.sym) ideasOf(this.sym).forEach(t => {                                    // V28 : idées envoyées de cet instrument (niveaux figés)
        const L = t.side === 'long', two = t.tp2 != null && !t.solo;
        [[t.entry, L ? 'Achat' : 'Vente', L ? VIZ.C.up : VIZ.C.dn, 0, 2], [t.stop, 'Stop', VIZ.C.dn, 2, 1], [t.tp1, two ? 'Objectif 1' : 'Objectif', VIZ.C.up, 2, 1], [two ? t.tp2 : null, 'Objectif 2', VIZ.C.up, 2, 1]].forEach(([px, n, color, lineStyle, lineWidth]) => {
          if (px == null) return;
          this.lines.push(this.series.createPriceLine({price: px, color, lineWidth, lineStyle, axisLabelVisible: true, title: ''})); this.marks.push({p: px, t: n, c: color, on: lineStyle === 0});
        });
      });
    }
    // bougie en cours mise a jour a chaque transaction (meme flux que le graphique principal)
    onTick(price, tms) {
      if (!this.bars.length || (this.sym && this.sym !== LT.st.symbol)) return;
      const bt = LT.barStart(Math.floor(tms / 1000), this.tf), last = this.bars[this.bars.length - 1];
      if (bt < last.time) return;
      let b;
      if (bt === last.time) { b = last; b.high = Math.max(b.high, price); b.low = Math.min(b.low, price); b.close = price; }
      else { b = {time: bt, open: last.close, high: Math.max(last.close, price), low: Math.min(last.close, price), close: price}; this.bars.push(b); }
      try { this.series.update({...b}); } catch (e) { /* bougie hors d'ordre : la prochaine lecture remettra tout d'aplomb */ }
    }
    // faits de l'unite : variation de la bougie en cours, position face aux moyennes 20 et 50 bougies et a la VWAP du jour
    facts() {
      const b = this.bars, d = this.data;
      if (!b.length || !d) return null;
      const closes = b.map(x => x.close), e20 = ema(closes, 20), e50 = ema(closes, 50), last = b[b.length - 1];
      const m20 = e20[e20.length - 1], m50 = e50[e50.length - 1];
      const ref = d.vwapD || d.vwapW, refName = d.vwapD ? 'VWAP du jour' : 'VWAP de la semaine';    // en 1 jour, la VWAP du jour n'a pas de sens
      let vw = null; if (ref) for (let i = ref.length - 1; i >= 0; i--) if (ref[i] != null) { vw = ref[i]; break; }
      const f = {chg: (last.close / last.open - 1) * 100, ma: m20 == null || m50 == null ? 0 : last.close > m20 && last.close > m50 ? 1 : last.close < m20 && last.close < m50 ? -1 : 0,
        vwap: vw == null ? 0 : last.close > vw ? 1 : -1, poc: ((d.profiles || {}).D || {}).poc ? (last.close > d.profiles.D.poc ? 1 : -1) : 0};
      const el = this.host.querySelector('.mfacts'), tg = (v, l, yes, no, mid) => `<span class="tg ${v > 0 ? 'up' : v < 0 ? 'dn' : ''}" data-help="${esc(v > 0 ? yes : v < 0 ? no : mid)}">${v > 0 ? '▲ ' : v < 0 ? '▼ ' : ''}${l}</span>`;
      el.innerHTML = `<b class="${f.chg >= 0 ? 'up' : 'dn'}">${pct(f.chg)}</b>` + tg(f.ma, f.ma ? 'Tendance' : 'Sans tendance', 'Le prix est au-dessus de sa moyenne des 20 et des 50 dernières bougies.', 'Le prix est en dessous de sa moyenne des 20 et des 50 dernières bougies.', 'Le prix est entre ses moyennes des 20 et des 50 dernières bougies.') +
        (f.vwap ? tg(f.vwap, d.vwapD ? 'Prix moyen du jour' : 'Prix moyen de la semaine', `Le prix est au-dessus du prix moyen payé (${refName}).`, `Le prix est en dessous du prix moyen payé (${refName}).`, '') : '');
      el.title = `${NAME[this.tf]} : bougie en cours ${pct(f.chg)} ; cours ${f.ma > 0 ? 'au-dessus' : f.ma < 0 ? 'en dessous' : 'entre'} des moyennes 20 et 50 bougies ; ` +
        `${f.vwap > 0 ? 'au-dessus' : 'en dessous'} de la ${refName} ; ${f.poc > 0 ? 'au-dessus' : 'en dessous'} du POC de la séance.`;
      this.f = f;
      return f;
    }
    // dessin par-dessus le graphique : profil de la seance (gris, bout bleu / blanc = surplus acheteurs / vendeurs) et POC, VAH, VAL
    draw() {
      const dpr = window.devicePixelRatio || 1, w = this.body.clientWidth, h = this.body.clientHeight, cv = this.ov;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
      const ctx = this.ctx; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
      const t = this.th(), o = LT.st.mainOpts, d = this.data;
      if (!d) return;
      const plotW = this.chart.timeScale().width(), kinds = Panel.profKinds(o).filter(k => ['D', 'W', 'M'].includes(k)), W = Math.round(this.profW(plotW) * (kinds.length > 1 ? 0.8 : 1));
      const r = kinds.length ? Panel.drawProfiles(ctx, this.series, d.profiles || {}, kinds, plotW - 1, W, h, t, true) : {used: 0, cols: []};
      const dc = r.cols.find(c => c.k === 'D');
      if (dc) {
        ctx.font = `500 10.5px ${t.font}`; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
        [[dc.s.poc, 'POC'], [dc.s.vah, 'VAH'], [dc.s.val, 'VAL']].forEach(([px, lab]) => {
          const y = this.series.priceToCoordinate(px); if (y == null || y < 6 || y > h - 28) return;
          ctx.strokeStyle = lab === 'POC' ? 'rgba(236,236,236,.8)' : 'rgba(150,150,150,.45)'; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(dc.x - W - 2, Math.round(y) + 0.5); ctx.lineTo(dc.x, Math.round(y) + 0.5); ctx.stroke();
          ctx.fillStyle = t.label; ctx.fillText(lab, dc.x - W - 4, y);
        });
      }
      const ts = this.chart.timeScale();
      const xOf = ms => { const bt = LT.barStart(Math.floor(ms / 1000), this.tf), x = ts.timeToCoordinate(bt); return x != null ? x : (this.bars.length && bt < this.bars[0].time ? 0 : null); };
      Panel.drawTpo(ctx, this.series, xOf, d.tpo, Panel.tpoKinds(o), plotW - (r.cols.length ? r.used + 22 : 0) - 4, h, t, true);
      if (o.absorb && d.absorb) Carnet.mini(ctx, this.series, xOf, d.absorb, plotW - (r.cols.length ? r.used + 22 : 0) - 4, h);   // V21, V72
      const bot = h - this.chart.timeScale().height(), A = this.marks.map(k => ({...k})).concat((d.levels || []).filter(l => plotW > 480 || /veille/.test(l.name)).map(l => ({p: l.price, t: cap(l.name), c: '#7c879d'})))      // V69
        .map(k => ({...k, y: this.series.priceToCoordinate(k.p)})).filter(k => k.y != null && k.y > 2 && k.y < bot - 2);
      if (A.length) VIZ.pills(ctx, VIZ.spread(A, 19, 2, bot - 2), plotW - (r.cols.length ? r.used + 30 : 0) - 5, '600 11px ' + t.font);
    }
    tick() {
      if (!this.data) return;
      const s = [this.series.priceToCoordinate(this.data.price) | 0, this.body.clientWidth, this.body.clientHeight, this.chart.timeScale().width(), LT.st.theme,
        Panel.profKinds(LT.st.mainOpts).filter(k => ['D', 'W', 'M'].includes(k)).join('') + Panel.tpoKinds(LT.st.mainOpts).join('') + (LT.st.mainOpts.absorb ? 'A' + (LT.st.mainOpts.absorbMode || '') : ''),
        (() => { const r = this.chart.timeScale().getVisibleLogicalRange(); return r ? r.from.toFixed(1) + ':' + r.to.toFixed(1) : ''; })()].join();
      if (s !== this.sig) { this.sig = s; this.draw(); }
      const now = LT.serverNow() / 1000, left = Math.max(0, Math.ceil(LT.barEnd(now, this.tf) - now));
      const txt = 'clôture dans ' + LT.leftTxt(left);
      if (txt !== this.cdKey) { this.cdKey = txt; this.host.querySelector('.mcd').textContent = txt; }
    }
    destroy() { this.dead = true; this.chart.remove(); this.host.remove(); }
  }

  // reticule synchronise : l'instant survole devient, sur chaque autre graphique, la bougie de son unite qui le contient
  let syncing = false;
  function sync(src, p) {
    if (syncing) return;
    syncing = true;
    try {
      const price = p && p.point ? src.series.coordinateToPrice(p.point.y) : null, time = p && p.time;
      charts.forEach(c => {
        if (c === src) return;
        if (price == null || time == null || !c.bars.length) { c.chart.clearCrosshairPosition(); return; }
        const bt = LT.barStart(time, c.tf);
        if (bt < c.bars[0].time || bt > c.bars[c.bars.length - 1].time) { c.chart.clearCrosshairPosition(); return; }
        c.chart.setCrosshairPosition(price, bt, c.series);
      });
    } finally { syncing = false; }
  }

  // ligne d'alignement : combien d'unites sont au-dessus de leurs moyennes 20 et 50, de la VWAP du jour, du POC de la seance
  function align() {
    const el = root && root.querySelector('.mtfalign'); if (!el) return;
    const fs = charts.map(c => c.facts()).filter(Boolean), n = fs.length;
    if (!n) { el.textContent = ''; return; }
    const cnt = k => fs.filter(f => f[k] > 0).length, cntD = k => fs.filter(f => f[k] < 0).length;
    const part = (k, lab) => { const u = cnt(k), d2 = cntD(k); const cls = u === n ? 'up' : d2 === n ? 'dn' : 'amb';
      return `<b class="${cls}">${u === n ? `toutes au-dessus ${lab}` : d2 === n ? `toutes en dessous ${lab}` : `${u} sur ${n} au-dessus ${lab}`}</b>`; };
    el.innerHTML = `Alignement des ${n} unités : ${part('ma', 'de leurs moyennes 20 et 50 bougies')} · ${part('vwap', 'de la VWAP du jour (de la semaine en 1 jour)')} · ${part('poc', 'du POC de la séance')}`;
  }

  function loop() {
    if (!on) { raf = 0; return; }
    charts.forEach(c => c.tick());
    if (Date.now() - alignAt > 1000) { alignAt = Date.now(); align(); }
    raf = requestAnimationFrame(loop);
  }
  // idées envoyées encore en cours ou terminées depuis moins de 48 heures, d'un instrument
  function ideasOf(sym) {
    const S = LT.st, tr = (S.sig && S.sig.desk && S.sig.desk.trades) || [];
    return tr.filter(t => t.symbol === sym && t.mode !== 'alerte' && LT.planVisible(t)).slice(0, 3);
  }
  // setups qui vont ensemble : une idée et sa couverture (hedgeOf), ou deux idées en cours en même temps sur les deux instruments
  function linked() {
    const S = LT.st, tr = (S.sig && S.sig.desk && S.sig.desk.trades) || [], open = tr.filter(t => ['pending', 'active', 'tp1'].includes(t.status) && t.mode !== 'alerte');
    const chip = t => `<span class="tg ${t.side === 'long' ? 'up' : 'dn'}" title="Idée du ${esc(LT.parisAt(t.created))}">${t.side === 'long' ? '▲ Achat' : '▼ Vente'} ${esc(t.symbol.replace('USDT', ''))}</span>`;
    const pairs = open.filter(t => t.hedgeOf).map(t => { const o = tr.find(x => x.id === t.hedgeOf); return o ? `${chip(o)}<span class="muted">couverte par</span>${chip(t)}` : null; }).filter(Boolean);
    if (pairs.length) return pairs.join('');
    const L = open.filter(t => pair.includes(t.symbol));
    return new Set(L.map(t => t.symbol)).size > 1 ? `<span class="muted">Idées en cours</span>${L.slice(0, 4).map(chip).join('')}` : '';
  }
  // V69 : qui fait mieux sur 24 heures : deux barres sur la même échelle, et l'écart en toutes lettres
  function versus() {
    const R = pair.map(s => ({n: s.replace('USDT', ''), v: LT.change24(s)})).filter(r => VIZ.ok(r.v));
    if (R.length < 2) return '';
    const d = R[0].v - R[1].v, top = d >= 0 ? R[0].n : R[1].n;
    return VIZ.hbars(R.map(r => ({label: r.n, v: r.v, txt: pct(r.v)})), {div: true, cls: 'slim pvs'}) + `<b>${Math.abs(d) < 0.3 ? 'Les deux avancent ensemble' : `${esc(top)} fait mieux de ${Math.abs(d).toFixed(1).replace('.', ',')} point${Math.abs(d) >= 2 ? 's' : ''}`}</b><span class="muted">sur 24 heures</span>`;
  }
  function head() { const pb = root.querySelector('.pairbar'), h = pair ? versus() + '<span class="spacer"></span>' + linked() : ''; pb.hidden = !pair; if (pb._h !== h) { pb._h = h; pb.innerHTML = h; } }
  function build() {
    const st = LT.st, n = pair ? pair.length : Math.max(2, Math.min(5, st.mtf.n || 4));
    const want = pair ? pair.join() : 'tf';
    if (cells.dataset.mode !== want) { while (charts.length) charts.pop().destroy(); cells.dataset.mode = want; }
    while (charts.length > n) charts.pop().destroy();
    while (charts.length < n) {
      const el = document.createElement('section'); cells.appendChild(el);
      const c = new Mini(el, charts.length, pair ? pair[charts.length] : null); charts.push(c);
      c.setTf(pair ? (TFS.includes(st.tf) ? st.tf : '1h') : (st.mtf.tfs[c.idx] || DEF[c.idx]));
    }
    cells.className = 'mtfcells n' + n;
    root.querySelector('.mtfbar').hidden = !!pair;
    head();
    root.querySelectorAll('[data-mtf-n]').forEach(b => b.classList.toggle('on', +b.dataset.mtfN === n));
    setTimeout(() => charts.forEach(c => c.resetView()), 60);
  }
  function init(lt, host) {
    LT = lt; root = host;
    root.innerHTML = `<div class="mtfbar"><span class="muted small">Graphiques</span><span class="seg mini">${[2, 3, 4, 5].map(k => `<button data-mtf-n="${k}">${k}</button>`).join('')}</span>` +
      `<span class="mtfalign small" title="Faits, pas un signal : aucun de ces alignements n'a été validé par le backtest du terminal."></span></div>` +
      `<div class="pairbar small" hidden></div><div class="mtfcells"></div>`;
    cells = root.querySelector('.mtfcells');
    root.addEventListener('click', e => {
      const b = e.target.closest('[data-mtf-n]');
      if (b) { LT.st.mtf.n = +b.dataset.mtfN; LT.savePrefs(); build(); }
    });
  }
  function show() {
    on = true; pair = null;
    build();
    clearInterval(timer);
    timer = setInterval(() => charts.forEach((c, i) => setTimeout(() => c.load(false), i * 250)), 15000);   // bougies fermees et VWAP : toutes les 15 s
    if (!raf) raf = requestAnimationFrame(loop);
  }
  function showPair(syms) {                         // V28 : onglet « BTC + SOL »
    on = true; pair = syms && syms.length >= 2 ? syms.slice(0, 2) : null;
    build();
    clearInterval(timer);
    let k = 0; timer = setInterval(() => { if (++k % 3 === 0) charts.forEach((c, i) => setTimeout(() => { c.load(false); }, i * 250)); head(); }, 5000);
    if (!raf) raf = requestAnimationFrame(loop);
  }
  function hide() { on = false; clearInterval(timer); timer = null; }
  function refresh() { charts.forEach(c => { c.data = null; c.bars = []; c.load(true); }); }
  function onTick(price, tms) { if (on) charts.forEach(c => c.onTick(price, tms)); }
  function applyTheme() { charts.forEach(c => c.applyTheme()); }
  function redraw() { charts.forEach(c => { c.sig = ''; c.resetView(); }); }
  return {init, show, showPair, hide, refresh, onTick, applyTheme, redraw, TFS, DEF, active: () => on, charts: () => charts};
})();
