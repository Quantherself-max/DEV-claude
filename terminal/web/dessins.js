// V58 : outils de dessin sur le graphique principal, comme TradingView.
// Barre verticale à gauche du graphique : curseur, ligne de tendance, demi-droite, ligne horizontale, demi-droite horizontale, ligne
// verticale, rectangle, texte ; aimant (colle le point au plus haut, au plus bas, à l'ouverture ou à la clôture de la bougie), masquer
// les dessins, tout effacer, replier la barre.
// Un dessin choisi (clic dessus) a sa barre : couleur, épaisseur et style du trait, remplissage du rectangle, texte (sur n'importe quel
// dessin), taille du texte, fond du texte, prolonger, prix sur l'échelle, verrouiller, dupliquer, supprimer. On le déplace en le
// glissant et on l'étire par ses poignées. Clavier : Suppr (supprimer), Échap (lâcher l'outil ou le dessin), Ctrl+Z (annuler),
// double-clic (écrire), Alt+T, Alt+H, Alt+J, Alt+V, Alt+R, Alt+X (outils). Double-clic sur un outil : il reste actif.
// Chaque dessin est fixé à un prix et à une heure : il garde sa place sur toutes les unités de temps. Gardés par symbole dans les
// réglages de la page (clé liqDraw), donc copiés sur le disque du terminal et partagés entre ordinateurs comme les autres réglages.
// V60 : positions longue et courte comme sur TradingView : une zone d'objectif et une zone de stop autour du prix d'entrée, chacune avec sa
// couleur ; étiquettes : prix et écart en %, ratio risque / rendement, quantité et gains / pertes en dollars pour le montant risqué (repris
// du réglage « je risque … $ par idée » de la page Historique), et ce qu'est devenue la position sur les bougies (en attente de l'entrée,
// en cours, objectif atteint, stop touché). Poignées : entrée, objectif, stop, largeur.
// V62 : ces chiffres ne s'écrivent plus sur le graphique par défaut (seulement les deux zones) : double-clic sur la position (ou bouton
// « ⓘ Infos » de sa barre) pour les afficher, encore un double-clic pour les cacher. Gardé pour chaque position (champ info).
// V64 : suivi du trade comme sur TradingView : dès que le prix touche l'entrée, une zone plus foncée et un trait pointillé vont de la
// bougie d'entrée au prix actuel (couleur de l'objectif si le trade gagne, du stop s'il perd), et s'arrêtent sur la bougie où l'objectif
// ou le stop est touché. Le résultat en cours (en % et en dollars) s'ajoute aux chiffres du double-clic.
// V59 : aussi sur le graphique de la vue TPO (mêmes dessins : une seule liste partagée par tous les graphiques). Un graphique autre que le
// principal donne ses bougies par dReady() (données prêtes), dPer() (secondes par bougie) et dBar(t) (plus haut, plus bas, clôture).
class Dessins {
  static get KEY() { return 'liqDraw'; }
  static get TOOLS() {
    return [
      ['cur', 'Curseur : choisir un dessin, le glisser, l\'étirer par ses poignées (Échap)'],
      ['trend', 'Ligne de tendance : deux points (Alt+T)'],
      ['ray', 'Demi-droite : deux points, prolongée vers la droite'],
      ['hline', 'Ligne horizontale : un prix (Alt+H : tout de suite au prix pointé)'],
      ['hray', 'Demi-droite horizontale : part d\'une bougie et va vers la droite (Alt+J)'],
      ['vline', 'Ligne verticale : une heure (Alt+V)'],
      ['rect', 'Rectangle : deux coins opposés (Alt+R)'],
      ['text', 'Texte : clic à l\'endroit voulu, puis écrire (Alt+X)'],
      ['long', 'Position longue : clic au prix d\'entrée ; objectif au-dessus, stop en dessous, à régler par leurs poignées (Alt+L)'],
      ['short', 'Position courte : clic au prix d\'entrée ; objectif en dessous, stop au-dessus, à régler par leurs poignées (Alt+S)'],
    ];
  }
  static get NAME() { return {trend: 'Ligne de tendance', hline: 'Ligne horizontale', hray: 'Demi-droite horizontale', vline: 'Ligne verticale', rect: 'Rectangle', text: 'Texte', long: 'Position longue', short: 'Position courte'}; }
  static get COLORS() { return ['#2962ff', '#00bcd4', '#26a69a', '#4caf50', '#ffeb3b', '#ffb300', '#ff9800', '#ef5350', '#e91e63', '#ab47bc', '#ffffff', '#9e9e9e']; }
  static get DEF() {
    return {trend: {color: '#2962ff', w: 2, st: 0}, hline: {color: '#ff9800', w: 1, st: 0}, hray: {color: '#ffb300', w: 1, st: 0},
      vline: {color: '#9e9e9e', w: 1, st: 2}, rect: {color: '#2962ff', w: 1, st: 0, fill: 0.15}, text: {color: '#ffffff', fs: 14, bg: false},
      long: {color: '#b0b0b0', tpColor: '#26a69a', slColor: '#ef5350', fill: 0.22}, short: {color: '#b0b0b0', tpColor: '#26a69a', slColor: '#ef5350', fill: 0.22}};
  }
  static get STYLE() { return ['color', 'w', 'st', 'fill', 'fs', 'bg', 'tpColor', 'slColor', 'risk']; }
  static isPos(it) { return !!it && (it.type === 'long' || it.type === 'short'); }
  static get FONT() { return '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'; }
  static get ICON() {
    const s = b => `<svg viewBox="0 0 28 28" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${b}</svg>`;
    const dot = (x, y) => `<circle cx="${x}" cy="${y}" r="2.2" fill="currentColor" stroke="none"/>`;
    return {
      cur: s('<path d="M9 5.5v15.5l4-3.8 2.9 6.3 2.4-1.1-2.9-6.2h5.6z" fill="currentColor" stroke="none"/>'),
      trend: s('<path d="M7 21L21 7"/>' + dot(7, 21) + dot(21, 7)),
      ray: s('<path d="M7 21L25 4"/>' + dot(7, 21) + dot(14.5, 14)),
      hline: s('<path d="M3 14h22"/>' + dot(14, 14)),
      hray: s('<path d="M7 14h18"/>' + dot(7, 14)),
      vline: s('<path d="M14 3v22"/>' + dot(14, 14)),
      rect: s('<rect x="5" y="8" width="18" height="12" rx="1"/>' + dot(5, 8) + dot(23, 20)),
      text: s('<path d="M7 7.5h14M14 7.5V22M11 22h6" stroke-width="2"/>'),
      long: s('<rect x="5" y="6" width="18" height="16" rx="1"/><path d="M5 15h18" stroke-dasharray="2 2"/><path d="M14 13V8.5M11.5 11l2.5-2.5 2.5 2.5"/>'),
      short: s('<rect x="5" y="6" width="18" height="16" rx="1"/><path d="M5 13h18" stroke-dasharray="2 2"/><path d="M14 15v4.5M11.5 17l2.5 2.5 2.5-2.5"/>'),
      mag: s('<path d="M8 6h4v8a2 2 0 0 0 4 0V6h4v8a6 6 0 0 1-12 0z"/><path d="M8 10h4M16 10h4"/>'),
      eye: s('<path d="M3 14s4-7 11-7 11 7 11 7-4 7-11 7S3 14 3 14z"/><circle cx="14" cy="14" r="3"/>'),
      eyeOff: s('<path d="M3 14s4-7 11-7 11 7 11 7-4 7-11 7S3 14 3 14z"/><path d="M5 5l18 18"/>'),
      trash: s('<path d="M6 8.5h16M11 8.5V6h6v2.5M8 8.5l1 13.5h10l1-13.5M12 12v7M16 12v7"/>'),
      fold: s('<path d="M16.5 8l-6 6 6 6"/>'),
      lock: s('<rect x="7" y="12.5" width="14" height="10" rx="1.5"/><path d="M10 12.5V9.5a4 4 0 0 1 8 0v3"/>'),
      unlock: s('<rect x="7" y="12.5" width="14" height="10" rx="1.5"/><path d="M10 12.5V9.5a4 4 0 0 1 7.6-1.6"/>'),
      dup: s('<rect x="9" y="9" width="12" height="12" rx="1.5"/><path d="M6 17V7.5A1.5 1.5 0 0 1 7.5 6H17"/>'),
      pen: s('<path d="M6 22l1.2-4.8L18 6.4l3.6 3.6L10.8 20.8z"/><path d="M15.5 9l3.5 3.5"/>'),
      grip: '<svg viewBox="0 0 8 16" width="8" height="16" fill="currentColor"><circle cx="2" cy="3" r="1.2"/><circle cx="6" cy="3" r="1.2"/><circle cx="2" cy="8" r="1.2"/><circle cx="6" cy="8" r="1.2"/><circle cx="2" cy="13" r="1.2"/><circle cx="6" cy="13" r="1.2"/></svg>',
    };
  }

  constructor(panel) {
    this.p = panel; this.body = panel.body; this.host = panel.host;
    this.cv = document.createElement('canvas'); this.cv.className = 'dcv'; this.body.appendChild(this.cv);
    this.ctx = this.cv.getContext('2d');
    this.tool = 'cur'; this.keep = false; this.sel = null; this.hov = null; this.curK = ''; this.mk = null; this.drag = null; this.ed = null;
    this.pop = null; this.eat = {}; this.undoS = []; this.sym = null; this.pt = null; this.barKey = '';
    this.store = Dessins.shared || (Dessins.shared = Dessins.load());   // V59 : une seule liste pour tous les graphiques
    (Dessins.all = Dessins.all || []).push(this);
    this.bar = document.createElement('div'); this.bar.className = 'dtbar'; this.host.appendChild(this.bar);
    this.opener = document.createElement('button'); this.opener.type = 'button'; this.opener.className = 'dtopen';
    this.opener.title = 'Outils de dessin'; this.opener.innerHTML = Dessins.ICON.pen; this.host.appendChild(this.opener);
    this.fl = document.createElement('div'); this.fl.className = 'dtfloat'; this.fl.hidden = true; this.body.appendChild(this.fl);
    this.host.classList.add('dt-on');
    this.host.classList.toggle('dt-fold', !!this.store.fold);
    this.headBtn();
    this.buildBar();
    this.listen();
  }

  // ---------- réglages gardés ----------
  static load() {
    let s = null;
    try { s = JSON.parse(localStorage.getItem(Dessins.KEY) || 'null'); } catch (e) { s = null; }
    if (!s || typeof s !== 'object' || !s.s || typeof s.s !== 'object') s = {v: 1, s: {}};
    if (!s.def || typeof s.def !== 'object') s.def = {};
    for (const k of Object.keys(s.s)) {
      if (Array.isArray(s.s[k])) s.s[k] = s.s[k].filter(Dessins.valid); else delete s.s[k];
    }
    return s;
  }
  static valid(it) {
    if (!it || typeof it !== 'object' || typeof it.id !== 'string' || !Dessins.NAME[it.type]) return false;
    const need = {trend: ['t1', 'p1', 't2', 'p2'], rect: ['t1', 'p1', 't2', 'p2'], hline: ['p'], vline: ['t'], hray: ['t', 'p'], text: ['t', 'p'],
      long: ['t1', 't2', 'p', 'tp', 'sl'], short: ['t1', 't2', 'p', 'tp', 'sl']}[it.type];
    return need.every(k => typeof it[k] === 'number' && isFinite(it[k]));
  }
  save() {
    for (const k of Object.keys(this.store.s)) if (!this.store.s[k].length) delete this.store.s[k];
    try { localStorage.setItem(Dessins.KEY, JSON.stringify(this.store)); } catch (e) { /* stockage indisponible */ }
    if (LT.syncSoon) LT.syncSoon();
  }
  list() { const s = LT.st.symbol; return this.store.s[s] || (this.store.s[s] = []); }
  get(id) { return id ? this.list().find(it => it.id === id) || null : null; }
  style(type) {
    const o = Object.assign({}, Dessins.DEF[type], this.store.def[type] || {}), r = {};
    Dessins.STYLE.forEach(k => { if (o[k] !== undefined) r[k] = o[k]; });
    return r;
  }
  remember(it) {
    const d = {};
    Dessins.STYLE.forEach(k => { if (it[k] !== undefined) d[k] = it[k]; });
    if (Dessins.isPos(it)) { this.store.def.long = Object.assign({}, d); this.store.def.short = Object.assign({}, d); }   // V60 : mêmes couleurs et même risque pour les deux sens
    else this.store.def[it.type] = d;
  }
  pushUndo(before) {
    this.undoS.push({sym: LT.st.symbol, j: before || JSON.stringify(this.list())});
    if (this.undoS.length > 80) this.undoS.shift();
  }
  undo() {
    const u = this.undoS.pop(); if (!u) return;
    try { this.store.s[u.sym] = JSON.parse(u.j).filter(Dessins.valid); } catch (e) { return; }
    if (!this.get(this.sel)) this.sel = null;
    this.save(); this.render(); this.showFloat();
    if (LT.toast) LT.toast('Dessin : dernière modification annulée');
  }

  // ---------- géométrie ----------
  geo() {
    const p = this.p, st = LT.st, d = st.data;
    if (p.dReady ? !p.dReady() : (!d || d.symbol !== st.symbol || !p.n)) return null;
    const L = p.layout(); if (!L) return null;
    const w = this.body.clientWidth, h = this.body.clientHeight;
    return {L, w, h, pw: p.plotWidth() || L.plotW, cb: p.candleBottom(h)};
  }
  per() { return this.p.dPer ? this.p.dPer() : LT.TF_SEC[LT.st.tf] || 3600; }
  py(v) { const y = this.p.series.priceToCoordinate(v); return y == null || !isFinite(y) ? null : y; }
  yp(y) { const v = this.p.series.coordinateToPrice(y); return v == null || !isFinite(v) ? null : v; }
  tx(t, G) {
    const x = this.p.chart.timeScale().timeToCoordinate(t);
    if (x != null && isFinite(x)) return x;
    const v = this.p.timeX(t, G.L);
    return v == null || !isFinite(v) ? null : v;
  }
  // heure de la bougie sous x (au-delà de la dernière : heures à venir, une bougie d'écart à chaque fois)
  xt(x) {
    const ts = this.p.chart.timeScale(), lg = ts.coordinateToLogical(x);
    if (lg == null) return null;
    const i = Math.round(lg), c = ts.logicalToCoordinate(i), t = c == null ? null : ts.coordinateToTime(c);
    if (typeof t === 'number') return t;
    const last = this.p.lastBar, xl = ts.timeToCoordinate(last), il = xl == null ? null : ts.coordinateToLogical(xl);
    if (!last || il == null) return null;
    return last + (i - Math.round(il)) * this.per();
  }
  barAt(t) {
    if (this.p.dBar) return this.p.dBar(t);
    const st = LT.st, lb = st.lastBarObj;
    if (lb && lb.time === t) return [lb.open, lb.high, lb.low, lb.close];
    const cs = st.data ? st.data.candles : [];
    let lo = 0, hi = cs.length - 1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (cs[m][0] === t) return cs[m].slice(1, 5); if (cs[m][0] < t) lo = m + 1; else hi = m - 1; }
    return null;
  }
  // point sous le pointeur ; aimant : prix collé à l'ouverture, au plus haut, au plus bas ou à la clôture la plus proche (40 pixels au plus)
  snap(pt) {
    const t = this.xt(pt.x); let p = this.yp(pt.y);
    if (this.store.mag && t != null && p != null) {
      const b = this.barAt(t);
      let bd = 40;
      (b || []).forEach(v => { const y = this.py(v); if (y != null && Math.abs(y - pt.y) < bd) { bd = Math.abs(y - pt.y); p = v; } });
    }
    return {t, p};
  }
  rel(e) { const r = this.body.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; }
  inPlot(pt, G) { return pt.x >= 0 && pt.x < G.pw && pt.y >= 0 && pt.y < G.cb; }
  font(fs, bold) { return `${bold ? 600 : 500} ${fs}px ${Dessins.FONT}`; }
  // segments (trait), boîtes (zones à cliquer), poignées et place du texte de chaque dessin, en pixels
  geom(it, G) {
    const W = G.pw, B = G.cb, T = it.type, g = {segs: [], boxes: [], hs: []};
    if (T === 'hline') {
      const y = this.py(it.p); if (y == null) return null;
      g.segs.push([-2, y, W + 2, y]); g.hs.push({x: Math.round(W / 2), y, pk: 'p', c: 'ns'});
      g.lab = {x: W - 12, y: y - 5, al: 'right', bl: 'bottom'};
    } else if (T === 'vline') {
      const x = this.tx(it.t, G); if (x == null) return null;
      g.segs.push([x, -2, x, B + 2]); g.hs.push({x, y: Math.round(B / 2), tk: 't', c: 'ew'});
      g.lab = {x: x - 5, y: 12, rot: true};
    } else if (T === 'hray') {
      const x = this.tx(it.t, G), y = this.py(it.p); if (x == null || y == null) return null;
      g.segs.push([x, y, Math.max(x, W + 2), y]); g.hs.push({x, y, tk: 't', pk: 'p'});
      g.lab = {x: Math.max(x, 0) + 10, y: y - 5, al: 'left', bl: 'bottom'};
    } else if (T === 'trend') {
      const ax = this.tx(it.t1, G), ay = this.py(it.p1), bx = this.tx(it.t2, G), by = this.py(it.p2);
      if (ax == null || ay == null || bx == null || by == null) return null;
      const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy), k = len > 0.5 ? (W + B) * 3 / len : 0;
      g.segs.push([it.extL ? ax - dx * k : ax, it.extL ? ay - dy * k : ay, it.extR ? bx + dx * k : bx, it.extR ? by + dy * k : by]);
      g.hs.push({x: ax, y: ay, tk: 't1', pk: 'p1'}, {x: bx, y: by, tk: 't2', pk: 'p2'});
      g.lab = {x: (ax + bx) / 2, y: (ay + by) / 2 - 7, al: 'center', bl: 'bottom'};
    } else if (T === 'rect') {
      const x1 = this.tx(it.t1, G), y1 = this.py(it.p1), x2 = this.tx(it.t2, G), y2 = this.py(it.p2);
      if (x1 == null || y1 == null || x2 == null || y2 == null) return null;
      const l = Math.min(x1, x2), r = it.extR ? Math.max(x1, x2, W + 2) : Math.max(x1, x2), t = Math.min(y1, y2), b = Math.max(y1, y2);
      g.rect = [l, t, r, b];
      g.segs.push([l, t, r, t], [r, t, r, b], [l, b, r, b], [l, t, l, b]);
      if ((it.fill || 0) > 0) g.boxes.push([l, t, r, b]);
      g.hs.push({x: x1, y: y1, tk: 't1', pk: 'p1'}, {x: x2, y: y1, tk: 't2', pk: 'p1'}, {x: x1, y: y2, tk: 't1', pk: 'p2'}, {x: x2, y: y2, tk: 't2', pk: 'p2'});
      g.lab = {x: l + 7, y: t + 5, al: 'left', bl: 'top'};
    } else if (T === 'long' || T === 'short') {
      const x1 = this.tx(it.t1, G), x2 = this.tx(it.t2, G), ye = this.py(it.p), yt = this.py(it.tp), ys = this.py(it.sl);
      if (x1 == null || x2 == null || ye == null || yt == null || ys == null) return null;
      const l = Math.min(x1, x2), r = Math.max(x1, x2, l + 6);
      g.pos = {l, r, ye, yt, ys};
      g.boxes.push([l, Math.min(ye, yt), r, Math.max(ye, yt)], [l, Math.min(ye, ys), r, Math.max(ye, ys)]);
      g.segs.push([l, ye, r, ye]);
      g.hs.push({x: x1, y: ye, tk: 't1', pk: 'p', col: '#d6d6d6'}, {x: x1, y: yt, pk: 'tp', c: 'ns', col: it.tpColor}, {x: x1, y: ys, pk: 'sl', c: 'ns', col: it.slColor},
        {x: x2, y: ye, tk: 't2', c: 'ew', col: '#d6d6d6'});
      this.posLabels(it, g);
      g.track = this.track(it, g, G);
    } else if (T === 'text') {
      const x = this.tx(it.t, G), y = this.py(it.p); if (x == null || y == null) return null;
      const fs = it.fs || 14, lh = Math.round(fs * 1.3), lines = String(it.text || '').split('\n'), pad = it.bg ? 6 : 3;
      this.ctx.font = this.font(fs, it.bold);
      const tw = Math.max(8, ...lines.map(s => this.ctx.measureText(s).width)), top = y - lh / 2;
      g.text = {x, y, fs, lh, lines, tw};
      g.box = [x - pad, top - pad, x + tw + pad, top + lines.length * lh + pad];
      g.boxes.push(g.box);
    }
    if (T !== 'text' && !g.pos && it.label && g.lab) {
      const fs = it.fs || 12, lh = Math.round(fs * 1.3), lines = String(it.label).split('\n'), A = g.lab;
      this.ctx.font = this.font(fs, true);
      const tw = Math.max(...lines.map(s => this.ctx.measureText(s).width)), H = lines.length * lh;
      let x0, y0, x1, y1;
      if (A.rot) { x0 = A.x - H; x1 = A.x; y0 = A.y; y1 = A.y + tw; }
      else {
        x0 = A.al === 'right' ? A.x - tw : A.al === 'center' ? A.x - tw / 2 : A.x; x1 = x0 + tw;
        if (A.bl === 'bottom') { y1 = A.y; y0 = y1 - H; } else { y0 = A.y; y1 = y0 + H; }
      }
      g.lb = {x0, y0, x1, y1, fs, lh, lines, rot: !!A.rot};
      g.boxes.push([x0, y0, x1, y1]);
    }
    return g;
  }
  // V60 : chiffres d'une position (ratio, écarts, quantité et dollars pour le montant risqué, ce qu'elle est devenue sur les bougies)
  posInfo(it) {
    const long = it.type === 'long', risk = it.risk > 0 ? it.risk : 0, dS = Math.abs(it.p - it.sl), dT = Math.abs(it.tp - it.p);
    const qty = risk && dS > 0 ? risk / dS : 0;
    let active = false, st = 'wait', at = null, inAt = null, last = null, cur = null;
    this.scan(it.t1, it.t2, (t, h, l, c) => {
      if (!active) { if (l <= it.p && it.p <= h) { active = true; st = 'open'; inAt = t; } else return false; }
      last = t; cur = c != null && isFinite(c) ? c : (h + l) / 2;                     // V64 : bougie et prix actuels pendant le trade
      if (long ? l <= it.sl : h >= it.sl) { st = 'stop'; at = t; return true; }          // stop et objectif dans la même bougie : le stop d'abord (prudent)
      if (long ? h >= it.tp : l <= it.tp) { st = 'tp'; at = t; return true; }
      return false;
    });
    // V64 : où en est le trade : prix de sortie (objectif, stop) ou prix actuel, résultat par unité, en % et en dollars pour le montant risqué
    const out = st === 'tp' ? it.tp : st === 'stop' ? it.sl : st === 'open' ? cur : null, d = out == null ? null : (out - it.p) * (long ? 1 : -1);
    return {long, rr: dS > 0 ? dT / dS : 0, tpPct: (it.tp - it.p) / it.p * 100, slPct: (it.sl - it.p) / it.p * 100, qty, risk, gain: qty * dT, st, at,
      inAt, last, out, pnlPct: d == null ? null : d / it.p * 100, pnl: d == null ? null : d * qty};
  }
  // bougies de t0 à t1 (secondes) : fn(heure, plus haut, plus bas, clôture) jusqu'à ce qu'elle rende true
  scan(t0, t1, fn) {
    if (this.p.dScan) return this.p.dScan(t0, t1, fn);
    const st = LT.st, cs = st.data ? st.data.candles : [], lb = st.lastBarObj, per = this.per();
    let lo = 0, hi = cs.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (cs[m][0] + per <= t0) lo = m + 1; else hi = m; }
    let lastT = null;
    for (let i = lo; i < cs.length && cs[i][0] <= t1; i++) {
      const c = cs[i], live = lb && lb.time === c[0];
      lastT = c[0];
      if (fn(c[0], live ? lb.high : c[2], live ? lb.low : c[3], live ? lb.close : c[4])) return;
    }
    if (lb && lb.time > (lastT == null ? -Infinity : lastT) && lb.time + per > t0 && lb.time <= t1) fn(lb.time, lb.high, lb.low, lb.close);
  }
  static money(v) { return Math.round(Math.abs(v)).toLocaleString('fr-FR') + ' $'; }
  static qtyTxt(q) { return (q >= 100 ? q.toFixed(0) : q >= 1 ? q.toFixed(2) : q.toPrecision(3)).replace('.', ','); }
  static pctTxt(v) { return (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2).replace('.', ',') + ' %'; }
  posLabels(it, g) {
    const P = g.pos, I = this.posInfo(it), f = LT.fmtP, ctx = this.ctx, base = String(LT.st.symbol || '').replace(/USDT$/, '');
    const ST = {wait: 'en attente de l\'entrée', open: 'en cours', tp: 'objectif atteint ✓', stop: 'stop touché ✗'};
    const mk = (lines, cx, y, below, bg) => {
      ctx.font = this.font(11, true);
      const w = Math.max(...lines.map(t => ctx.measureText(t).width)) + 12, h = lines.length * 14 + 6;
      const x0 = Math.round(cx - w / 2), y0 = Math.round(below ? y + 3 : y - 3 - h);
      return {x0, y0, x1: x0 + w, y1: y0 + h, lines, bg};
    };
    const cx = (P.l + P.r) / 2, upT = P.yt < P.ye;
    g.pinfo = I;
    if (!it.info) {                                                   // V62 : rien d'écrit sur le graphique tant qu'on ne double-clique pas sur la position
      g.plabs = it.label ? [mk([String(it.label).split('\n')[0]], cx, P.ye - 10, true, 'rgba(18,21,28,0.92)')] : [];   // seulement le texte qu'on y a écrit soi-même
      g.plabs.forEach(b => g.boxes.push([b.x0, b.y0, b.x1, b.y1]));
      return;
    }
    const tl = mk([`Objectif ${f(it.tp)} (${Dessins.pctTxt(I.tpPct)})${I.qty ? ' · +' + Dessins.money(I.gain) : ''}`], cx, P.yt, !upT, it.tpColor);
    const sl = mk([`Stop ${f(it.sl)} (${Dessins.pctTxt(I.slPct)})${I.qty ? ' · −' + Dessins.money(I.risk) : ''}`], cx, P.ys, upT, it.slColor);
    const mid = [];
    if (it.label) mid.push(String(it.label).split('\n')[0]);
    const res = I.st === 'open' && I.pnlPct != null ? ` ${Dessins.pctTxt(I.pnlPct)}${I.qty ? ' · ' + (I.pnl >= 0 ? '+' : '−') + Dessins.money(I.pnl) : ''}` : '';   // V64
    mid.push(`Ratio ${I.rr.toFixed(2).replace('.', ',')}${I.qty ? ` · ${Dessins.qtyTxt(I.qty)} ${base} (${Dessins.money(I.qty * it.p)})` : ''}`, ST[I.st] + res);
    const ml = mk(mid, cx, P.ye - (mid.length * 14 + 6) / 2 - 3, true, 'rgba(18,21,28,0.92)');
    g.plabs = [tl, sl, ml];
    g.plabs.forEach(b => g.boxes.push([b.x0, b.y0, b.x1, b.y1]));
  }
  // V60 : l'objectif reste du bon côté de l'entrée, le stop de l'autre (au moins 0,01 % d'écart)
  static fixPos(it) {
    if (!Dessins.isPos(it)) return;
    const e = Math.abs(it.p) * 1e-4 || 1e-9, up = it.type === 'long' ? 1 : -1;
    if ((it.tp - it.p) * up < e) it.tp = it.p + up * e;
    if ((it.p - it.sl) * up < e) it.sl = it.p - up * e;
  }
  static dseg(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1, l2 = dx * dx + dy * dy;
    const t = l2 ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2)) : 0;
    return Math.hypot(px - x1 - t * dx, py - y1 - t * dy);
  }
  hit(pt, G) {
    const L = this.list(), sel = this.get(this.sel);
    if (sel) {
      const g = this.geom(sel, G), h = g && g.hs.find(q => Math.hypot(q.x - pt.x, q.y - pt.y) <= 7);
      if (h && !sel.lock) return {id: sel.id, h};
    }
    for (let i = L.length - 1; i >= 0; i--) {
      const it = L[i], g = this.geom(it, G); if (!g) continue;
      const tol = Math.max(5, (it.w || 1) / 2 + 4);
      if (g.segs.some(s => Dessins.dseg(pt.x, pt.y, ...s) <= tol)) return {id: it.id};
      if (g.boxes.some(b => pt.x >= b[0] - 3 && pt.x <= b[2] + 3 && pt.y >= b[1] - 3 && pt.y <= b[3] + 3)) return {id: it.id};
    }
    return null;
  }

  // ---------- dessin ----------
  static rgba(c, a) {
    let h = String(c || '#2962ff').replace('#', '');
    if (h.length === 3) h = h.split('').map(x => x + x).join('');
    const n = parseInt(h.slice(0, 6), 16);
    return isNaN(n) ? `rgba(41,98,255,${a})` : `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`;
  }
  static light(c) {
    const h = String(c || '').replace('#', ''), n = parseInt(h.length === 3 ? h.split('').map(x => x + x).join('') : h.slice(0, 6), 16);
    return !isNaN(n) && (0.299 * (n >> 16 & 255) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255)) / 255 > 0.62;
  }
  static dash(st, w) { const k = Math.max(1, w || 1); return st === 1 ? [6 * k, 4 * k] : st === 2 ? [1, 3 * k] : []; }
  render() {
    const dpr = window.devicePixelRatio || 1, w = this.body.clientWidth, h = this.body.clientHeight, cv = this.cv;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const ctx = this.ctx;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    this.symCheck();
    this.syncBar();
    const G = this.geo();
    if (!G || this.store.hide) { if (!this.fl.hidden) this.fl.hidden = true; return; }
    const items = this.list().slice(), prev = this.preview();
    if (prev) items.push(prev);
    const axis = [], times = [];
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, G.pw, G.cb); ctx.clip();
    items.forEach(it => {
      const g = this.geom(it, G); if (!g) return;
      const on = it.id === this.sel || it === prev, hov = !on && it.id === this.hov;
      this.paint(it, g, on || hov);
      if (it.type === 'hline' && it.axis !== false) axis.push([it.p, it.color, on]);
      if (on) {
        g.hs.forEach(q => { if (q.pk && it.type !== 'hline') axis.push([it[q.pk], q.col || it.color, true]); if (q.tk) times.push([it[q.tk], q.x, q.col || it.color]); });
        if (g.box) { ctx.setLineDash([3, 3]); ctx.lineWidth = 1; ctx.strokeStyle = Dessins.rgba(it.color, 0.8); ctx.strokeRect(Math.round(g.box[0]) + 0.5, Math.round(g.box[1]) + 0.5, Math.round(g.box[2] - g.box[0]), Math.round(g.box[3] - g.box[1])); ctx.setLineDash([]); }
      }
      if ((on || hov) && !it.lock) this.handles(it, g, on);
    });
    times.forEach(([t, x, c]) => this.timeTag(t, x, c, G));
    ctx.restore();
    const seen = new Set();
    axis.forEach(([p, c, strong]) => { const k = LT.fmtP(p); if (seen.has(k)) return; seen.add(k); this.axisTag(p, c, strong, G); });
    if (this.sel && !this.get(this.sel)) { this.sel = null; this.showFloat(); }
  }
  preview() {
    const m = this.mk;
    if (!m || m.a.t == null || m.b.t == null) return null;
    return Object.assign(this.style(m.type), {id: '_mk', type: m.type, t1: m.a.t, p1: m.a.p, t2: m.b.t, p2: m.b.p, extR: !!m.ext});
  }
  paint(it, g, strong) {
    const ctx = this.ctx, c = it.color || '#2962ff', lw = it.w || 1;
    ctx.lineJoin = 'miter'; ctx.lineWidth = strong && it.type !== 'text' ? lw + 0.6 : lw; ctx.strokeStyle = c;
    ctx.setLineDash(Dessins.dash(it.st, lw)); ctx.lineCap = it.st === 2 ? 'round' : 'butt';
    const crisp = v => lw % 2 ? Math.round(v) + 0.5 : Math.round(v);
    if (g.pos) { this.paintPos(it, g, strong); return; }
    if (g.rect) {
      const [l, t, r, b] = g.rect;
      if ((it.fill || 0) > 0) { ctx.fillStyle = Dessins.rgba(c, it.fill); ctx.fillRect(l, t, r - l, b - t); }
      ctx.strokeRect(crisp(l), crisp(t), Math.round(r - l), Math.round(b - t));
    } else {
      g.segs.forEach(([x1, y1, x2, y2]) => {
        if (y1 === y2) { y1 = y2 = crisp(y1); } else if (x1 === x2) { x1 = x2 = crisp(x1); }
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
      });
    }
    ctx.setLineDash([]); ctx.lineCap = 'butt';
    const editing = this.ed && this.ed.id === it.id;
    if (g.text && !editing) {
      const tx = g.text;
      if (it.bg) { ctx.fillStyle = 'rgba(12,14,20,0.82)'; ctx.fillRect(g.box[0], g.box[1], g.box[2] - g.box[0], g.box[3] - g.box[1]); ctx.fillStyle = c; ctx.fillRect(g.box[0], g.box[1], 3, g.box[3] - g.box[1]); }
      ctx.font = this.font(tx.fs, it.bold); ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      tx.lines.forEach((s, i) => {
        const yy = tx.y + i * tx.lh;
        if (!it.bg) { ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(8,10,14,0.75)'; ctx.lineJoin = 'round'; ctx.strokeText(s, tx.x, yy); }
        ctx.fillStyle = c; ctx.fillText(s, tx.x, yy);
      });
    }
    if (g.lb && !editing) {
      const b = g.lb;
      ctx.font = this.font(b.fs, true); ctx.textBaseline = 'top'; ctx.lineJoin = 'round';
      ctx.save();
      if (b.rot) { ctx.translate(b.x1, b.y0); ctx.rotate(-Math.PI / 2); ctx.textAlign = 'right'; }
      else { ctx.translate(b.x0, b.y0); ctx.textAlign = 'left'; }
      b.lines.forEach((s, i) => {
        const yy = b.rot ? -b.lh * (b.lines.length - i) : i * b.lh;
        ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(8,10,14,0.8)'; ctx.strokeText(s, 0, yy + 1);
        ctx.fillStyle = c; ctx.fillText(s, 0, yy + 1);
      });
      ctx.restore();
    }
  }
  paintPos(it, g, strong) {
    const ctx = this.ctx, P = g.pos, a = it.fill != null ? it.fill : 0.22, I = g.pinfo || {}, w = P.r - P.l;
    ctx.setLineDash([]);
    ctx.fillStyle = Dessins.rgba(it.tpColor, Math.min(0.9, a + (I.st === 'tp' ? 0.14 : 0)));
    ctx.fillRect(P.l, Math.min(P.ye, P.yt), w, Math.abs(P.ye - P.yt));
    ctx.fillStyle = Dessins.rgba(it.slColor, Math.min(0.9, a + (I.st === 'stop' ? 0.14 : 0)));
    ctx.fillRect(P.l, Math.min(P.ye, P.ys), w, Math.abs(P.ye - P.ys));
    if (strong) { ctx.lineWidth = 1; ctx.strokeStyle = Dessins.rgba(it.tpColor, 0.9); ctx.strokeRect(Math.round(P.l) + 0.5, Math.round(Math.min(P.ye, P.yt)) + 0.5, Math.round(w), Math.round(Math.abs(P.ye - P.yt)));
      ctx.strokeStyle = Dessins.rgba(it.slColor, 0.9); ctx.strokeRect(Math.round(P.l) + 0.5, Math.round(Math.min(P.ye, P.ys)) + 0.5, Math.round(w), Math.round(Math.abs(P.ye - P.ys))); }
    ctx.strokeStyle = '#cfcfcf'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(P.l, Math.round(P.ye) + 0.5); ctx.lineTo(P.r, Math.round(P.ye) + 0.5); ctx.stroke();
    const tr = g.track;
    if (tr) {                                                         // V64 : suivi du trade, comme sur TradingView
      ctx.fillStyle = Dessins.rgba(tr.col, Math.min(0.85, a + 0.3)); ctx.fillRect(tr.l, Math.min(P.ye, tr.y), tr.r - tr.l, Math.abs(tr.y - P.ye));
      ctx.setLineDash([4, 3]); ctx.lineWidth = 1.2; ctx.strokeStyle = 'rgba(235,235,235,0.9)';
      ctx.beginPath(); ctx.moveTo(tr.xa, P.ye); ctx.lineTo(tr.xb, tr.y); ctx.stroke(); ctx.setLineDash([]);
      const dot = (x, y, f, r) => { ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = f; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = '#0f1116'; ctx.stroke(); };
      dot(tr.xa, P.ye, '#f0f0f0', 3.5);                              // entrée touchée
      dot(tr.xb, tr.y, tr.done ? tr.col : '#f0f0f0', tr.done ? 4.5 : 3); // sortie (objectif ou stop) ou prix actuel
    }
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.font = this.font(11, true);
    (g.plabs || []).forEach(b => {
      ctx.fillStyle = b.bg.startsWith('#') ? Dessins.rgba(b.bg, 0.92) : b.bg; ctx.fillRect(b.x0, b.y0, b.x1 - b.x0, b.y1 - b.y0);
      ctx.fillStyle = b.bg.startsWith('#') && Dessins.light(b.bg) ? '#0b0b0b' : '#ffffff';
      b.lines.forEach((t, i) => ctx.fillText(t, (b.x0 + b.x1) / 2, b.y0 + 10 + i * 14));
    });
  }
  // V64 : zone du trade depuis la bougie où l'entrée a été touchée jusqu'à la bougie actuelle (prix actuel) ou jusqu'à la bougie de sortie
  // (objectif ou stop) ; couleur de l'objectif quand le trade gagne, du stop quand il perd. Rien tant que l'entrée n'est pas touchée.
  track(it, g, G) {
    const I = g.pinfo, P = g.pos;
    if (!I || I.inAt == null || I.out == null || !G) return null;
    const done = I.st === 'tp' || I.st === 'stop', xa0 = this.tx(I.inAt, G), xb0 = this.tx(done ? I.at : I.last, G), y = this.py(I.out);
    if (xa0 == null || xb0 == null || y == null) return null;
    const xa = Math.max(P.l, Math.min(P.r, xa0)), xb = Math.max(xa, Math.min(P.r, xb0)), win = (I.out - it.p) * (I.long ? 1 : -1) >= 0;
    return {xa, xb, y, l: xa, r: Math.max(xb, xa + 3), done, col: win ? it.tpColor : it.slColor};
  }
  handles(it, g, strong) {
    const ctx = this.ctx;
    g.hs.forEach(q => {
      ctx.beginPath(); ctx.arc(q.x, q.y, strong ? 4.5 : 3.5, 0, Math.PI * 2);
      ctx.fillStyle = '#0f1116'; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = q.col || it.color || '#2962ff'; ctx.stroke();
    });
  }
  axisTag(p, c, strong, G) {
    const y = this.py(p), ctx = this.ctx, x = G.pw, w = G.w - G.pw;
    if (y == null || y < 0 || y > G.cb || w < 24) return;
    ctx.fillStyle = c; ctx.globalAlpha = strong ? 1 : 0.9;
    ctx.fillRect(x, Math.round(y) - 9, w, 18); ctx.globalAlpha = 1;
    ctx.fillStyle = Dessins.light(c) ? '#0b0b0b' : '#ffffff';
    ctx.font = '600 11px ui-monospace, "SF Mono", Menlo, Consolas, monospace'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(LT.fmtP(p), x + w / 2, Math.round(y) + 0.5);
  }
  timeTag(t, x, c, G) {
    if (x < 0 || x > G.pw) return;
    const ctx = this.ctx, s = new Date(t * 1000).toLocaleString('fr-FR', {timeZone: 'UTC', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'});
    ctx.font = '600 11px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    const tw = ctx.measureText(s).width + 12, x0 = Math.max(0, Math.min(G.pw - tw, x - tw / 2)), y0 = G.cb - 19;
    ctx.fillStyle = c; ctx.fillRect(x0, y0, tw, 17);
    ctx.fillStyle = Dessins.light(c) ? '#0b0b0b' : '#ffffff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(s, x0 + tw / 2, y0 + 9);
  }
  symCheck() {
    if (this.sym === LT.st.symbol) return;
    this.sym = LT.st.symbol; this.sel = null; this.hov = null; this.mk = null; this.drag = null;
    this.cancelEdit(); this.closePop(); this.fl.hidden = true; this.winOff();
  }

  // ---------- souris et clavier ----------
  listen() {
    const b = this.body;
    this.wm = e => this.wmove(e); this.wu = e => this.wup(e);
    b.addEventListener('pointerdown', e => this.down(e), true);
    // la bibliothèque du graphique écoute mousedown et touchstart : quand un dessin prend le clic, le graphique ne bouge pas
    b.addEventListener('mousedown', e => { if (this.eat.m) { this.eat.m = false; e.stopPropagation(); e.preventDefault(); } }, true);
    b.addEventListener('touchstart', e => { if (this.eat.t) { this.eat.t = false; e.stopPropagation(); e.preventDefault(); } }, {capture: true, passive: false});
    b.addEventListener('click', e => { if (this.eat.c) { this.eat.c = false; e.stopPropagation(); } }, true);
    b.addEventListener('dblclick', e => this.dbl(e), true);
    b.addEventListener('contextmenu', e => this.ctxMenu(e), true);
    b.addEventListener('pointermove', e => this.move(e));
    b.addEventListener('pointerleave', () => { this.pt = null; if (this.hov && !this.drag) { this.hov = null; this.curK = ''; this.cursor(); this.render(); } });
    document.addEventListener('keydown', e => this.key(e));
    document.addEventListener('pointerdown', e => { if (this.pop && !(e.target.closest && e.target.closest('.dtfloat'))) this.closePop(); }, true);
    this.bar.addEventListener('click', e => this.barClick(e));
    this.bar.addEventListener('dblclick', e => {
      const t = e.target.closest('[data-dt]');
      if (t && t.dataset.dt !== 'cur') { this.setTool(t.dataset.dt); this.keep = true; this.syncBar(true); }
    });
    this.opener.addEventListener('click', () => this.fold(false));
    this.fl.addEventListener('click', e => this.flClick(e));
    this.fl.addEventListener('input', e => this.flInput(e));
    this.fl.addEventListener('change', e => this.flInput(e, true));
    this.fl.addEventListener('pointerdown', e => this.gripDown(e));
  }
  winOn() { window.addEventListener('pointermove', this.wm, true); window.addEventListener('pointerup', this.wu, true); window.addEventListener('pointercancel', this.wu, true); }
  winOff() { if (!this.wm) return; window.removeEventListener('pointermove', this.wm, true); window.removeEventListener('pointerup', this.wu, true); window.removeEventListener('pointercancel', this.wu, true); }
  eatIt(e) { e.preventDefault(); e.stopPropagation(); this.eat = {m: true, t: true, c: true}; }
  onChart(e) { return !!(e.target && e.target.closest && e.target.closest('.chart')); }
  down(e) {
    this.eat = {};
    if (this.ed && !(e.target.closest && e.target.closest('.dted'))) this.commitEdit();
    if (!this.onChart(e) || e.button !== 0 || this.store.hide) return;
    const G = this.geo(); if (!G) return;
    const pt = this.rel(e);
    if (!this.inPlot(pt, G)) return;
    if (this.mk) { this.eatIt(e); this.mkPoint(pt); return; }
    if (this.tool !== 'cur') { this.eatIt(e); this.begin(pt); return; }
    const hit = this.hit(pt, G);
    if (!hit) { if (this.sel) this.select(null); return; }
    if (hit.id !== this.sel) this.select(hit.id);
    const it = this.get(hit.id);
    if (!it || it.lock) return;                                      // verrouillé : choisi, mais le graphique se déplace quand même
    this.eatIt(e);
    this.drag = {id: it.id, h: hit.h || null, x0: pt.x, y0: pt.y, orig: JSON.parse(JSON.stringify(it)), before: JSON.stringify(this.list()), moved: false};
    this.winOn();
  }
  wmove(e) {
    const pt = this.rel(e);
    if (this.mk) { this.mkMove(pt); return; }
    const d = this.drag, G = this.geo(); if (!d || !G) return;
    if (!d.moved && Math.abs(pt.x - d.x0) + Math.abs(pt.y - d.y0) < 3) return;
    d.moved = true;
    const it = this.get(d.id); if (!it) return;
    if (d.h) {
      const s = this.snap(pt);
      if (d.h.tk && s.t != null) it[d.h.tk] = s.t;
      if (d.h.pk && s.p != null) it[d.h.pk] = s.p;
      Dessins.fixPos(it);
    } else this.shift(it, d.orig, pt.x - d.x0, pt.y - d.y0, G);
    this.render();
  }
  wup(e) {
    this.winOff();
    if (this.mk) { this.mkUp(); return; }
    const d = this.drag; this.drag = null;
    if (d && d.moved) { this.pushUndo(d.before); this.save(); }
    this.render(); this.showFloat();
  }
  // déplacement d'un dessin entier : un nombre entier de bougies en temps, le même écart en pixels en prix
  shift(it, o, dx, dy, G) {
    const nb = Math.round(dx / Math.max(0.5, G.L.barW)), per = this.per();
    for (const [tk, pk] of [['t1', 'p1'], ['t2', 'p2'], ['t', 'p']]) {
      if (typeof o[tk] === 'number') it[tk] = o[tk] + nb * per;
      if (typeof o[pk] === 'number') { const y = this.py(o[pk]), v = y == null ? null : this.yp(y + dy); if (v != null) it[pk] = v; }
    }
    for (const pk of ['tp', 'sl']) if (typeof o[pk] === 'number') { const y = this.py(o[pk]), v = y == null ? null : this.yp(y + dy); if (v != null) it[pk] = v; }
  }
  move(e) {
    if (this.drag) return;
    const pt = this.rel(e); this.pt = pt;
    if (this.mk) { if (!this.mk.down) { this.mk.b = this.snap(pt); this.render(); } return; }
    if (this.tool !== 'cur' || this.store.hide) { this.cursor(); return; }
    const G = this.geo(); if (!G) return;
    const hit = this.onChart(e) && this.inPlot(pt, G) ? this.hit(pt, G) : null, id = hit ? hit.id : null;
    const it = this.get(id), k = !hit ? '' : hit.h ? (hit.h.c || 'pt') : it && it.lock ? 'pt' : 'move';
    if (id !== this.hov || k !== this.curK) { this.hov = id; this.curK = k; this.cursor(); this.render(); }
  }
  cursor() {
    const k = this.mk || this.tool !== 'cur' ? (this.tool === 'text' ? 'text' : 'draw') : this.curK || '', cl = this.body.classList;
    ['draw', 'text', 'move', 'pt', 'ns', 'ew'].forEach(c => cl.toggle('dt-' + c, c === k));
  }
  dbl(e) {
    if (!this.onChart(e) || this.tool !== 'cur' || this.store.hide) return;
    const G = this.geo(); if (!G) return;
    const pt = this.rel(e), hit = this.inPlot(pt, G) ? this.hit(pt, G) : null;
    if (!hit) return;
    e.preventDefault(); e.stopPropagation();
    const it = this.get(hit.id); if (!it) return;
    this.select(it.id);
    if (Dessins.isPos(it)) this.change(it, 'info', !it.info);         // V62 : double-clic sur une position : ses chiffres apparaissent ou disparaissent
    else this.edit(it);
  }
  ctxMenu(e) {
    if (!this.onChart(e) || this.store.hide) return;
    const G = this.geo(); if (!G) return;
    if (this.mk) { e.preventDefault(); this.mk = null; this.setTool('cur'); return; }
    const pt = this.rel(e), hit = this.inPlot(pt, G) ? this.hit(pt, G) : null;
    if (hit) { e.preventDefault(); e.stopPropagation(); this.select(hit.id); }
  }
  key(e) {
    const tg = e.target;
    if (tg && tg.closest && tg.closest('input, textarea, select, [contenteditable="true"]')) return;
    if (LT.st.page !== 'desk' || !this.p.visible()) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.shiftKey && !e.altKey && (e.key === 'z' || e.key === 'Z')) { if (this.undoS.length) { e.preventDefault(); this.undo(); } return; }
    if (e.key === 'Escape') {
      if (this.mk) { this.mk = null; this.winOff(); }
      if (this.pop) this.closePop();
      else if (this.tool !== 'cur') this.setTool('cur');
      else if (this.sel) this.select(null);
      this.render(); return;
    }
    if ((e.key === 'Delete' || e.key === 'Backspace') && this.sel && !mod) { e.preventDefault(); this.remove(this.sel); return; }
    if (e.altKey && !mod) {
      const t = {KeyT: 'trend', KeyH: 'hline', KeyJ: 'hray', KeyV: 'vline', KeyR: 'rect', KeyX: 'text', KeyL: 'long', KeyS: 'short'}[e.code];
      if (!t) return;
      e.preventDefault();
      const G = this.geo();
      if (t === 'hline' && this.pt && G && this.inPlot(this.pt, G)) { const s = this.snap(this.pt); if (s.p != null) { if (this.store.hide) this.store.hide = false; this.add(Object.assign(this.style('hline'), {type: 'hline', p: s.p})); return; } }
      this.setTool(t);
    }
  }

  // ---------- création ----------
  begin(pt) {
    const T = this.tool, s = this.snap(pt);
    if (s.t == null || s.p == null) return;
    if (T === 'hline') return this.add(Object.assign(this.style('hline'), {type: 'hline', p: s.p}));
    if (T === 'vline') return this.add(Object.assign(this.style('vline'), {type: 'vline', t: s.t}));
    if (T === 'hray') return this.add(Object.assign(this.style('hray'), {type: 'hray', t: s.t, p: s.p}));
    if (T === 'long' || T === 'short') {                       // V60 : stop à environ 7 % de la hauteur affichée, objectif à deux fois le risque
      const G = this.geo(); if (!G) return;
      const span = Math.abs((this.yp(0) || s.p) - (this.yp(G.cb) || s.p)), dist = Math.max(span * 0.07, Math.abs(s.p) * 0.002), up = T === 'long' ? 1 : -1;
      const nb = Math.max(10, Math.round(G.pw * 0.16 / Math.max(0.5, G.L.barW)));
      const it = Object.assign(this.style(T), {type: T, t1: s.t, t2: s.t + nb * this.per(), p: s.p, tp: s.p + up * 2 * dist, sl: s.p - up * dist});
      if (!(it.risk > 0)) { let r = 0; try { r = parseFloat(localStorage.getItem('lt.histRiskUsd')) || 0; } catch (e) { r = 0; } if (r > 0) it.risk = r; }
      return this.add(it);
    }
    if (T === 'text') {
      const it = Object.assign(this.style('text'), {type: 'text', t: s.t, p: s.p, text: ''});
      if (!this.keep) this.setTool('cur');
      return this.openEd(it, 'text', true);
    }
    // deux points : glisser puis lâcher, ou cliquer deux fois
    this.mk = {type: T === 'rect' ? 'rect' : 'trend', ext: T === 'ray', a: s, b: Object.assign({}, s), x0: pt.x, y0: pt.y, down: true, dragged: false};
    this.winOn(); this.cursor(); this.render();
  }
  mkMove(pt) {
    const m = this.mk;
    m.b = this.snap(pt);
    if (Math.abs(pt.x - m.x0) + Math.abs(pt.y - m.y0) > 6) m.dragged = true;
    this.render();
  }
  mkUp() { const m = this.mk; if (!m) return; m.down = false; if (m.dragged) this.mkFinish(); }
  mkPoint(pt) {
    const m = this.mk;
    if (Math.abs(pt.x - m.x0) + Math.abs(pt.y - m.y0) < 4) return;     // même endroit : on attend le second point
    m.b = this.snap(pt);
    this.mkFinish();
  }
  mkFinish() {
    const m = this.mk; this.mk = null; this.winOff();
    if (!m || m.b.t == null || m.b.p == null) { this.render(); return; }
    if (m.type === 'rect' && (m.a.t === m.b.t || m.a.p === m.b.p)) { this.render(); return; }
    const it = Object.assign(this.style(m.type), {type: m.type, t1: m.a.t, p1: m.a.p, t2: m.b.t, p2: m.b.p});
    if (m.ext) it.extR = true;
    this.add(it);
  }
  add(it) {
    it.id = 'd' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    it.at = Date.now(); it.tf = LT.st.tf;
    if (!Dessins.valid(it)) return;
    this.pushUndo(); this.list().push(it); this.save();
    if (!this.keep) { this.setTool('cur'); this.select(it.id); } else this.render();
  }
  remove(id) {
    if (!this.get(id)) return;
    this.pushUndo();
    this.store.s[LT.st.symbol] = this.list().filter(it => it.id !== id);
    if (this.sel === id) this.sel = null;
    if (this.hov === id) this.hov = null;
    this.closePop(); this.save(); this.render(); this.showFloat();
  }
  dup(it) {
    const G = this.geo(); if (!G) return;
    const c = JSON.parse(JSON.stringify(it));
    this.shift(c, it, 5 * G.L.barW, -24, G);
    delete c.id; this.add(c);
  }
  setTool(k) {
    if (this.ed) this.commitEdit();
    if (this.mk) { this.mk = null; this.winOff(); }
    this.tool = k; this.keep = false;
    if (k !== 'cur') { if (this.store.hide) { this.store.hide = false; this.save(); } this.select(null); }
    this.cursor(); this.syncBar(true); this.render();
  }
  select(id) {
    this.sel = id; this.closePop();
    this.showFloat(); this.render();
  }

  // ---------- barre d'outils (à gauche) ----------
  buildBar() {
    const I = Dessins.ICON;
    this.bar.innerHTML = Dessins.TOOLS.map(([k, t]) => `<button type="button" data-dt="${k}" title="${t}${k === 'cur' ? '' : ' · double-clic : l\'outil reste actif'}">${I[k]}</button>`).join('') +
      '<span class="dtsep"></span>' +
      `<button type="button" data-dx="mag" title="Aimant : les points se collent à l'ouverture, au plus haut, au plus bas ou à la clôture de la bougie">${I.mag}</button>` +
      `<button type="button" data-dx="hide">${I.eye}</button>` +
      `<button type="button" data-dx="clear">${I.trash}</button>` +
      '<span class="dtgrow"></span>' +
      `<button type="button" data-dx="fold" title="Replier la barre de dessin">${I.fold}</button>`;
  }
  syncBar(force) {
    const n = this.list().length, key = [this.tool, this.keep, this.store.mag, this.store.hide, n, LT.st.symbol].join();
    if (!force && key === this.barKey) return;
    this.barKey = key;
    this.bar.querySelectorAll('[data-dt]').forEach(b => { b.classList.toggle('on', b.dataset.dt === this.tool); b.classList.toggle('keep', b.dataset.dt === this.tool && this.keep); });
    const mag = this.bar.querySelector('[data-dx="mag"]'), hide = this.bar.querySelector('[data-dx="hide"]'), clr = this.bar.querySelector('[data-dx="clear"]');
    mag.classList.toggle('on', !!this.store.mag);
    hide.classList.toggle('on', !!this.store.hide);
    hide.innerHTML = this.store.hide ? Dessins.ICON.eyeOff : Dessins.ICON.eye;
    hide.title = this.store.hide ? `Afficher les dessins (${n} sur ${LT.st.symbol})` : `Masquer les dessins (${n} sur ${LT.st.symbol})`;
    clr.disabled = !n;
    clr.title = n ? `Effacer les ${n} dessin${n > 1 ? 's' : ''} de ${LT.st.symbol} (Ctrl+Z pour revenir)` : 'Aucun dessin sur ce symbole';
  }
  barClick(e) {
    const t = e.target.closest('[data-dt], [data-dx]'); if (!t) return;
    if (t.dataset.dt) { this.setTool(t.dataset.dt === this.tool && t.dataset.dt !== 'cur' ? 'cur' : t.dataset.dt); return; }
    const a = t.dataset.dx;
    if (a === 'mag') { this.store.mag = !this.store.mag; this.save(); this.syncBar(true); if (LT.toast) LT.toast(this.store.mag ? 'Aimant : les points se collent aux bougies' : 'Aimant coupé'); }
    else if (a === 'hide') { this.store.hide = !this.store.hide; if (this.store.hide) { this.setTool('cur'); this.select(null); } this.save(); this.syncBar(true); this.render(); }
    else if (a === 'clear') {
      const n = this.list().length;
      if (!n || !window.confirm(`Effacer les ${n} dessin${n > 1 ? 's' : ''} de ${LT.st.symbol} ? (Ctrl+Z pour revenir)`)) return;
      this.pushUndo(); this.store.s[LT.st.symbol] = []; this.sel = null; this.save(); this.render(); this.showFloat();
    } else if (a === 'fold') this.fold(true);
  }
  fold(on) {
    this.store.fold = !!on; this.save();
    (Dessins.all || [this]).forEach(d => { d.host.classList.toggle('dt-fold', !!on); d.headBtn(); if (on) d.setTool('cur'); });
    LT.st.version++;
  }
  // V58.1 : le bouton « ✎ Dessin » en haut du graphique est allumé quand la barre est ouverte
  headBtn() { const b = this.host.querySelector('[data-drawbtn]'); if (b) b.classList.toggle('on', !this.store.fold); }

  // ---------- barre du dessin choisi ----------
  showFloat() {
    const it = this.get(this.sel);
    if (!it || this.store.hide) { this.fl.hidden = true; this.pop = null; return; }
    const T = it.type, I = Dessins.ICON, line = T !== 'text', on = v => v ? ' on' : '';
    const pos = Dessins.isPos(it), nm = Dessins.NAME[T] + (T === 'hline' || T === 'hray' || pos ? ' · ' + LT.fmtP(it.p) : '');
    const btn = (a, inner, title, cls = '') => `<button type="button" data-fa="${a}" class="${cls}" title="${title}">${inner}</button>`;
    this.fl.innerHTML = `<span class="dtgrip" title="Glisser pour déplacer cette barre">${I.grip}</span><span class="dtfn">${nm}</span>` +
      (pos ? btn('tpColor', `<i class="dtsw" data-k="tpColor" style="background:${it.tpColor}"></i> Objectif`, 'Couleur de la zone d\'objectif (take profit)') +
        btn('slColor', `<i class="dtsw" data-k="slColor" style="background:${it.slColor}"></i> Stop`, 'Couleur de la zone de stop') +
        btn('fill', `▧ ${Math.round((it.fill != null ? it.fill : 0.22) * 100)} %`, 'Opacité des deux zones') +
        btn('risk', it.risk > 0 ? 'Risque ' + Dessins.money(it.risk) : 'Risque $', 'Montant risqué (perte au stop) : donne la quantité à prendre et les gains et pertes en dollars') +
        btn('flip', '⇅', T === 'long' ? 'Passer en position courte (objectif et stop inversés autour de l\'entrée)' : 'Passer en position longue (objectif et stop inversés autour de l\'entrée)') +
        btn('info', 'ⓘ Infos', it.info ? 'Cacher les chiffres sur le graphique (double-clic sur la position aussi)' : 'Afficher les chiffres : objectif, stop, ratio, quantité (double-clic sur la position aussi)', on(it.info)) :
        btn('color', `<i class="dtsw" data-k="color" style="background:${it.color}"></i>`, 'Couleur')) +
      (line && !pos ? btn('w', `<i class="dtlw" style="height:${it.w || 1}px"></i>`, 'Épaisseur du trait') + btn('st', Dessins.stIcon(it.st), 'Style du trait : plein, tirets, pointillés') : '') +
      (T === 'rect' ? btn('fill', `▧ ${Math.round((it.fill || 0) * 100)} %`, 'Remplissage du rectangle') : '') +
      btn('txt', T === 'text' ? 'Modifier' : 'T ' + (it.label ? 'Texte ✓' : 'Texte'), T === 'text' ? 'Modifier le texte (double-clic aussi)' : pos ? 'Écrire sur cette position' : 'Écrire sur ce dessin (double-clic aussi)') +
      (pos ? '' : btn('fs', `${it.fs || (T === 'text' ? 14 : 12)} px`, 'Taille du texte')) +
      (T === 'text' ? btn('bg', 'Fond', 'Fond sombre derrière le texte', on(it.bg)) + btn('bold', '<b>G</b>', 'Texte en gras', on(it.bold)) : '') +
      (T === 'trend' ? btn('extL', '⇤', 'Prolonger vers la gauche', on(it.extL)) + btn('extR', '⇥', 'Prolonger vers la droite', on(it.extR)) : '') +
      (T === 'rect' ? btn('extR', '⇥', 'Prolonger le rectangle vers la droite (zone toujours visible)', on(it.extR)) : '') +
      (T === 'hline' ? btn('axis', 'Prix', 'Prix de la ligne sur l\'échelle de droite', on(it.axis !== false)) : '') +
      btn('lock', it.lock ? I.lock : I.unlock, it.lock ? 'Verrouillé : ne bouge plus (cliquer pour déverrouiller)' : 'Verrouiller : le dessin ne bouge plus', on(it.lock)) +
      btn('dup', I.dup, 'Dupliquer') +
      btn('del', I.trash, 'Supprimer (Suppr)', 'dtdel');
    this.pop = null;
    this.fl.hidden = false;
    this.placeFloat();
  }
  static stIcon(st) { return `<svg viewBox="0 0 28 10" width="26" height="10"><path d="M2 5h24" stroke="currentColor" stroke-width="2" stroke-dasharray="${st === 1 ? '6 3' : st === 2 ? '1.5 3' : 'none'}" stroke-linecap="${st === 2 ? 'round' : 'butt'}"/></svg>`; }
  placeFloat() {
    const f = this.store.fpos, W = this.body.clientWidth, H = this.body.clientHeight, fw = this.fl.offsetWidth || 400, fh = this.fl.offsetHeight || 32;
    if (f && typeof f.x === 'number' && typeof f.y === 'number') {
      this.fl.style.left = Math.max(4, Math.min(W - fw - 4, f.x)) + 'px'; this.fl.style.top = Math.max(4, Math.min(H - fh - 4, f.y)) + 'px'; this.fl.style.transform = 'none';
      return;
    }
    // place par défaut : en haut, à droite de la légende du graphique (sinon sous elle), jamais sur l'échelle des prix
    const pw = this.p.plotWidth() || W, lg = this.body.querySelector('.legend');
    let x = Math.round((pw - fw) / 2), y = 8;
    if (lg && !lg.hidden && lg.offsetWidth) {
      const r = lg.getBoundingClientRect(), b = this.body.getBoundingClientRect(), lr = r.right - b.left + 12;
      if (x < lr) { if (lr + fw <= pw - 6) x = lr; else { x = 8; y = Math.round(r.bottom - b.top + 8); } }
    }
    this.fl.style.left = Math.max(4, Math.min(pw - fw - 6, x)) + 'px'; this.fl.style.top = Math.max(4, Math.min(H - fh - 4, y)) + 'px'; this.fl.style.transform = 'none';
  }
  gripDown(e) {
    if (!e.target.closest('.dtgrip')) return;
    e.preventDefault(); e.stopPropagation();
    const r = this.fl.getBoundingClientRect(), b = this.body.getBoundingClientRect(), ox = e.clientX - r.left, oy = e.clientY - r.top;
    const mv = ev => { this.store.fpos = {x: Math.round(ev.clientX - b.left - ox), y: Math.round(ev.clientY - b.top - oy)}; this.placeFloat(); };
    const up = () => { window.removeEventListener('pointermove', mv, true); window.removeEventListener('pointerup', up, true); this.save(); };
    window.addEventListener('pointermove', mv, true); window.addEventListener('pointerup', up, true);
  }
  popHtml(a, it) {
    if (a === 'color' || a === 'tpColor' || a === 'slColor') {
      const cur = it[a] || '#2962ff', pos = Dessins.isPos(it);
      return (pos ? `<div class="dtpt">${a === 'tpColor' ? 'Zone d\'objectif' : 'Zone de stop'}</div>` : '') +
        '<div class="dtcols">' + Dessins.COLORS.map(c => `<button type="button" data-set="${a}:${c}" class="${c === cur ? 'on' : ''}" style="background:${c}" title="${c}"></button>`).join('') + '</div>' +
        `<label class="dtcust">Autre couleur <input type="color" data-cc data-k="${a}" value="${/^#[0-9a-f]{6}$/i.test(cur) ? cur : '#2962ff'}"></label>` +
        (it.type === 'rect' || pos ? '<div class="dtrow"><span>Remplissage</span>' + [0, 0.08, 0.15, 0.25, 0.4].map(v => `<button type="button" data-set="fill:${v}" class="${Math.abs((it.fill || 0) - v) < 0.005 ? 'on' : ''}">${Math.round(v * 100)} %</button>`).join('') + '</div>' : '');
    }
    if (a === 'w') return [1, 2, 3, 4].map(v => `<button type="button" class="dtli${(it.w || 1) === v ? ' on' : ''}" data-set="w:${v}"><i style="height:${v}px"></i>${v} px</button>`).join('');
    if (a === 'st') return [[0, 'Plein'], [1, 'Tirets'], [2, 'Pointillés']].map(([v, n]) => `<button type="button" class="dtli${(it.st || 0) === v ? ' on' : ''}" data-set="st:${v}">${Dessins.stIcon(v)} ${n}</button>`).join('');
    if (a === 'risk') {
      return `<div class="dtpt">Montant risqué (perte au stop)</div><label class="dtcust"><input type="number" min="0" step="10" data-risk value="${it.risk > 0 ? it.risk : ''}" placeholder="montant"> $</label>` +
        '<div class="dtrow">' + [50, 100, 250, 500, 1000].map(v => `<button type="button" data-set="risk:${v}" class="${it.risk === v ? 'on' : ''}">${v} $</button>`).join('') +
        `<button type="button" data-set="risk:0" class="${it.risk > 0 ? '' : 'on'}">aucun</button></div>` +
        '<div class="dtnote">Donne la quantité à prendre et les gains et pertes en dollars. Par défaut : « je risque … $ par idée » de la page Historique.</div>';
    }
    if (a === 'fill') return [0, 0.08, 0.15, 0.25, 0.4].map(v => `<button type="button" class="dtli${Math.abs((it.fill || 0) - v) < 0.005 ? ' on' : ''}" data-set="fill:${v}">${v ? Math.round(v * 100) + ' %' : 'Aucun'}</button>`).join('');
    if (a === 'fs') { const cur = it.fs || (it.type === 'text' ? 14 : 12); return [10, 12, 14, 18, 24, 32].map(v => `<button type="button" class="dtli${cur === v ? ' on' : ''}" data-set="fs:${v}">${v} px</button>`).join(''); }
    return '';
  }
  togglePop(a, btn, it) {
    if (this.pop && this.pop.a === a) { this.closePop(); return; }
    this.closePop();
    const el = document.createElement('div'); el.className = 'dtpop' + (['color', 'tpColor', 'slColor', 'risk'].includes(a) ? ' dtpop-c' : '');
    el.innerHTML = this.popHtml(a, it);
    this.fl.appendChild(el);
    el.style.left = Math.max(0, btn.offsetLeft - 4) + 'px';
    const fr = this.fl.getBoundingClientRect(), br = this.body.getBoundingClientRect();
    if (fr.bottom + el.offsetHeight + 8 > br.bottom && fr.top - el.offsetHeight - 6 > br.top) { el.style.top = 'auto'; el.style.bottom = 'calc(100% + 4px)'; }
    this.pop = {a, el};
  }
  closePop() { if (this.pop) { this.pop.el.remove(); this.pop = null; } }
  flClick(e) {
    const b = e.target.closest('[data-fa], [data-set]'); if (!b) return;
    const it = this.get(this.sel); if (!it) return;
    if (b.dataset.set) {
      const s = b.dataset.set, i = s.indexOf(':'), k = s.slice(0, i), v = s.slice(i + 1);
      this.change(it, k, /color$/i.test(k) ? v : +v);
      return;
    }
    const a = b.dataset.fa;
    if (['color', 'tpColor', 'slColor', 'risk', 'w', 'st', 'fill', 'fs'].includes(a)) return this.togglePop(a, b, it);
    if (a === 'flip') return this.flip(it);
    if (a === 'info') return this.change(it, 'info', !it.info);
    if (a === 'txt') return this.edit(it);
    if (['extL', 'extR', 'lock', 'bg', 'bold'].includes(a)) return this.change(it, a, !it[a]);
    if (a === 'axis') return this.change(it, 'axis', it.axis === false);
    if (a === 'dup') return this.dup(it);
    if (a === 'del') return this.remove(it.id);
  }
  // couleur au choix : suivie en direct pendant qu'on la choisit, gardée quand on la lâche
  flInput(e, done) {
    const tg = e.target, it = this.get(this.sel);
    if (!tg.matches || !it) return;
    if (tg.matches('[data-risk]')) { if (done) { const v = parseFloat(String(tg.value).replace(',', '.')); this.change(it, 'risk', v > 0 ? v : 0); } return; }
    if (!tg.matches('[data-cc]')) return;
    const k = tg.dataset.k || 'color';
    if (!this.ccUndo) { this.pushUndo(); this.ccUndo = true; }
    it[k] = tg.value;
    const sw = this.fl.querySelector(`.dtsw[data-k="${k}"]`); if (sw) sw.style.background = it[k];
    this.render();
    if (done) { this.ccUndo = false; this.remember(it); this.save(); }
  }
  // V60 : longue ↔ courte, objectif et stop inversés autour de l'entrée
  flip(it) {
    this.pushUndo();
    it.type = it.type === 'long' ? 'short' : 'long';
    it.tp = 2 * it.p - it.tp; it.sl = 2 * it.p - it.sl;
    Dessins.fixPos(it); this.save(); this.showFloat(); this.render();
  }
  change(it, k, v) {
    this.pushUndo();
    it[k] = v;
    if (Dessins.STYLE.includes(k)) this.remember(it);        // le prochain dessin de ce type reprend ce style
    this.save(); this.showFloat(); this.render();
  }

  // ---------- écrire ----------
  edit(it) { this.openEd(it, it.type === 'text' ? 'text' : 'label', false); }
  openEd(it, field, isNew) {
    this.cancelEdit(); this.closePop();
    const G = this.geo(); if (!G) return;
    const probe = Object.assign({}, it); if (field === 'text') probe.text = it.text || 'X'; else probe.label = it.label || 'X';
    const g = this.geom(probe, G); if (!g) return;
    const fs = it.fs || (field === 'text' ? 14 : 12), ta = document.createElement('textarea');
    ta.className = 'dted'; ta.value = it[field] || ''; ta.spellcheck = false; ta.rows = 1;
    ta.placeholder = field === 'text' ? 'Écris ici… (Entrée : valider, Maj+Entrée : nouvelle ligne)' : 'Texte sur ce dessin… (Entrée : valider)';
    ta.style.fontSize = fs + 'px'; ta.style.color = it.color; ta.style.fontWeight = field === 'label' || it.bold ? '600' : '500';
    let x, y;
    if (field === 'text') { x = g.text.x - 5; y = g.text.y - g.text.lh / 2 - 5; }
    else if (g.lb && !g.lb.rot) { x = g.lb.x0 - 5; y = g.lb.y0 - 5; }
    else { const h = g.hs[0] || {x: G.pw / 2, y: G.cb / 2}; x = h.x + 8; y = h.y - fs - 14; }
    x = Math.max(4, Math.min(G.pw - 180, x)); y = Math.max(4, Math.min(G.cb - fs * 2 - 10, y));
    ta.style.left = x + 'px'; ta.style.top = y + 'px';
    this.body.appendChild(ta);
    this.ed = {id: isNew ? null : it.id, it, field, isNew, ta};
    const fit = () => {
      const lines = ta.value.split('\n');
      this.ctx.font = this.font(fs, true);
      ta.rows = Math.max(1, lines.length);
      ta.style.width = Math.max(200, Math.min(G.pw - x - 8, Math.max(...lines.map(s => this.ctx.measureText(s).width)) + 30)) + 'px';
    };
    fit();
    ta.addEventListener('input', fit);
    ta.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.commitEdit(); }
      else if (e.key === 'Escape') { e.preventDefault(); this.cancelEdit(); }
    });
    ta.addEventListener('blur', () => setTimeout(() => { if (this.ed && this.ed.ta === ta) this.commitEdit(); }, 0));
    ta.focus();                                                        // tout de suite : les premières lettres tapées ne se perdent pas
    setTimeout(() => { if (this.ed && this.ed.ta === ta && document.activeElement !== ta) ta.focus(); }, 0);
    this.render();
  }
  commitEdit() {
    const E = this.ed; if (!E) return;
    this.ed = null;
    const v = E.ta.value.replace(/\s+$/, '');
    E.ta.remove();
    if (E.isNew) { if (v) { E.it.text = v; this.add(E.it); } else this.render(); return; }
    const it = this.get(E.it.id);
    if (it && (it[E.field] || '') !== v) {
      if (E.field === 'text' && !v) { this.remove(it.id); return; }
      this.pushUndo(); it[E.field] = v; this.save();
    }
    this.showFloat(); this.render();
  }
  cancelEdit() { const E = this.ed; if (!E) return; this.ed = null; E.ta.remove(); this.render(); }
}
