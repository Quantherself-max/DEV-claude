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
// V69 : une cinquantaine d'outils rangés par famille comme sur TradingView (formes.js donne leur tracé) : canaux, fourchettes, Fibonacci,
// Gann, figures, vagues d'Elliott, prévision, mesures, VWAP ancré, profils de volume, pinceau, flèches, formes, notes. Favoris (étoile),
// rester en mode dessin, tout verrouiller, visibilité selon l'unité de temps, copier-coller, annuler et rétablir (une seule pile pour tous
// les graphiques), mesure rapide (Maj + clic) et loupe. Les anciens dessins restent valables.
class Dessins {
  static get KEY() { return 'liqDraw'; }
  static get TOOLS() {
    return [
      ['cur', 'Curseur : choisir un dessin, le glisser, l\'étirer par ses poignées (Échap)'],
      ['trend', 'Ligne de tendance'], ['ray', 'Demi-droite'], ['hline', 'Ligne horizontale'], ['hray', 'Demi-droite horizontale'], ['vline', 'Ligne verticale'],
      ['rect', 'Rectangle'], ['text', 'Texte'], ['long', 'Position longue'], ['short', 'Position courte'],
    ];
  }
  // V69 : les familles de la barre de gauche : [clé, nom, [[sous-titre, outils]]]
  static get GROUPS() {
    return [
      ['line', 'Lignes', [['Lignes', ['trend', 'ray', 'ext', 'info', 'angle']], ['Repères', ['hline', 'hray', 'vline', 'cross']]]],
      ['chan', 'Canaux et fourchettes', [['Canaux', ['channel', 'flat', 'regr']], ['Fourchettes', ['pitch', 'schiff']]]],
      ['fib', 'Fibonacci et Gann', [['Fibonacci', ['fib', 'fibx', 'fibch', 'fibfan', 'fibt']], ['Gann', ['gannfan', 'gannbox']]]],
      ['pat', 'Figures et vagues', [['Figures', ['xabcd', 'abcd', 'tripat', 'hns']], ['Vagues et cycles', ['ell5', 'ell3', 'cycl']]]],
      ['pos', 'Positions, mesures et volume', [['Positions', ['long', 'short', 'forecast']], ['Mesures', ['mprice', 'mdate', 'mboth']], ['Volume', ['avwap', 'fvp', 'avp']]]],
      ['shape', 'Pinceaux et formes', [['Pinceaux', ['brush', 'hilite']], ['Flèches', ['arrow', 'aup', 'adn']], ['Formes', ['rect', 'rrect', 'ellipse', 'circle', 'tri', 'curve', 'path', 'poly']]]],
      ['txt', 'Textes et repères', [['Textes', ['text', 'note', 'callout']], ['Repères', ['plabel', 'flag', 'emoji']]]],
    ];
  }
  // outils qui posent une forme existante avec un réglage de départ
  static get VAR() {
    return {ray: ['trend', {extR: true}, 'Demi-droite'], ext: ['trend', {extL: true, extR: true}, 'Droite prolongée'], info: ['trend', {stats: true}, 'Ligne avec mesures'], angle: ['trend', {ang: true}, 'Ligne avec angle'],
      schiff: ['pitch', {pv: 'schiff'}, 'Fourchette de Schiff']};
  }
  static get KEYS() { return {trend: 'Alt+T', hline: 'Alt+H', hray: 'Alt+J', vline: 'Alt+V', cross: 'Alt+C', rect: 'Alt+R', text: 'Alt+X', long: 'Alt+L', short: 'Alt+S', fib: 'Alt+F', channel: 'Alt+P', brush: 'Alt+B', arrow: 'Alt+A', avwap: 'Alt+W', ruler: 'Maj + clic'}; }
  static get HOW() {
    return {trend: 'deux points', ray: 'deux points, prolongée vers la droite', ext: 'deux points, prolongée des deux côtés', info: 'deux points, avec l\'écart en %, le nombre de bougies et la durée', angle: 'deux points, avec son angle', hline: 'un prix (Alt+H : tout de suite au prix pointé)', hray: 'part d\'une bougie et va vers la droite',
      vline: 'une heure', rect: 'deux coins opposés', text: 'clic à l\'endroit voulu, puis écrire', long: 'clic au prix d\'entrée ; objectif et stop se règlent par leurs poignées', short: 'clic au prix d\'entrée ; objectif et stop se règlent par leurs poignées'};
  }
  static form(type) { return typeof Formes !== 'undefined' && Formes.DEFS[type] || null; }   // forme à points de formes.js
  static known(k) { return k === 'cur' || !!Dessins.NAME[k] || !!Dessins.form(k) || !!(Dessins.VAR[k] && (Dessins.NAME[Dessins.VAR[k][0]] || Dessins.form(Dessins.VAR[k][0]))); }
  static nameOf(k) { const v = Dessins.VAR[k], f = Dessins.form(k); return v ? v[2] : Dessins.NAME[k] || (f && f.name) || {ruler: 'Mesure rapide', zoom: 'Loupe'}[k] || k; }
  static icon(k) { return Dessins.ICON[k] || (typeof Formes !== 'undefined' && Formes.ICON[k] ? `<svg viewBox="0 0 28 28" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${Formes.ICON[k]}</svg>` : ''); }
  static get NAME() { return {trend: 'Ligne de tendance', hline: 'Ligne horizontale', hray: 'Demi-droite horizontale', vline: 'Ligne verticale', rect: 'Rectangle', text: 'Texte', long: 'Position longue', short: 'Position courte'}; }
  static get COLORS() { return ['#4386f7', '#22b8cf', '#14b39c', '#0aac23', '#a3d92b', '#fde047', '#fbb315', '#f97316', '#f2415a', '#e24d8b', '#9887ef', '#6366f1', '#ffffff', '#cbd5e1', '#94a3b8', '#64748b', '#334155', '#0b0e14']; }
  static get DEF() {
    return {trend: {color: '#4386f7', w: 2, st: 0}, hline: {color: '#fbb315', w: 1, st: 0}, hray: {color: '#fbb315', w: 1, st: 0},
      vline: {color: '#94a3b8', w: 1, st: 2}, rect: {color: '#4386f7', w: 1, st: 0, fill: 0.15}, text: {color: '#ffffff', fs: 14, bg: false},
      long: {color: '#b0b0b0', tpColor: '#14b39c', slColor: '#f2415a', fill: 0.22}, short: {color: '#b0b0b0', tpColor: '#14b39c', slColor: '#f2415a', fill: 0.22}};
  }
  static get STYLE() { return ['color', 'w', 'st', 'fill', 'fs', 'bg', 'tpColor', 'slColor', 'risk', 'mid', 'lv', 'band', 'pv', 'em', 'mono']; }
  static isPos(it) { return !!it && (it.type === 'long' || it.type === 'short'); }
  static get FONT() { return 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'; }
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
    this.pop = null; this.eat = {}; this.undoS = Dessins.U || (Dessins.U = []); this.sym = null; this.pt = null; this.barKey = ''; this.tmp = null;   // V69 : une seule pile d'annulation
    this.store = Dessins.shared || (Dessins.shared = Dessins.load());   // V59 : une seule liste pour tous les graphiques
    (Dessins.all = Dessins.all || []).push(this);
    this.bar = document.createElement('div'); this.bar.className = 'dtbar'; this.host.appendChild(this.bar);
    this.opener = document.createElement('button'); this.opener.type = 'button'; this.opener.className = 'dtopen';
    this.opener.title = 'Outils de dessin'; this.opener.innerHTML = Dessins.ICON.pen; this.host.appendChild(this.opener);
    this.fl = document.createElement('div'); this.fl.className = 'dtfloat'; this.fl.hidden = true; this.body.appendChild(this.fl);
    this.hint = document.createElement('div'); this.hint.className = 'dthint'; this.hint.hidden = true; this.body.appendChild(this.hint);
    this.fav = document.createElement('div'); this.fav.className = 'dtfav'; this.fav.hidden = true; this.body.appendChild(this.fav);
    this.host.classList.add('dt-on');
    this.host.classList.toggle('dt-fold', !!this.store.fold);
    if (this.store.fold == null && window.innerWidth < 700) this.host.classList.add('dt-fold');   // petit écran : barre repliée au départ
    this.buildBar(); this.buildFav();
    this.listen();
  }

  // ---------- réglages gardés ----------
  static load() {
    let s = null;
    try { s = JSON.parse(localStorage.getItem(Dessins.KEY) || 'null'); } catch (e) { s = null; }
    if (!s || typeof s !== 'object' || !s.s || typeof s.s !== 'object') s = {v: 1, s: {}};
    if (!s.def || typeof s.def !== 'object') s.def = {};
    if (!Array.isArray(s.fav)) s.fav = [];
    if (!s.last || typeof s.last !== 'object') s.last = {};
    for (const k of Object.keys(s.s)) {
      if (Array.isArray(s.s[k])) s.s[k] = s.s[k].filter(Dessins.valid); else delete s.s[k];
    }
    return s;
  }
  static valid(it) {
    if (!it || typeof it !== 'object' || typeof it.id !== 'string') return false;
    if (!Dessins.NAME[it.type]) {                                     // V69 : formes à points
      const f = Dessins.form(it.type), P = it.pts;
      if (!Array.isArray(P) || !P.length || !P.every(q => Array.isArray(q) && typeof q[0] === 'number' && isFinite(q[0]) && typeof q[1] === 'number' && isFinite(q[1]))) return false;
      return f ? f.n > 0 ? P.length === f.n : P.length >= 2 : typeof Formes === 'undefined' && typeof it.type === 'string';   // formes.js absent : le dessin est gardé sans être montré
    }
    const need = {trend: ['t1', 'p1', 't2', 'p2'], rect: ['t1', 'p1', 't2', 'p2'], hline: ['p'], vline: ['t'], hray: ['t', 'p'], text: ['t', 'p'],
      long: ['t1', 't2', 'p', 'tp', 'sl'], short: ['t1', 't2', 'p', 'tp', 'sl']}[it.type];
    return need.every(k => typeof it[k] === 'number' && isFinite(it[k]));
  }
  save() {
    for (const k of Object.keys(this.store.s)) if (!this.store.s[k].length) delete this.store.s[k];
    try { localStorage.setItem(Dessins.KEY, JSON.stringify(this.store)); } catch (e) { /* stockage indisponible */ }
    if (LT.syncSoon) LT.syncSoon();
    Dessins.say('dessins-change');
  }
  static say(name, detail) { if (typeof window !== 'undefined' && window.dispatchEvent && typeof CustomEvent !== 'undefined') window.dispatchEvent(new CustomEvent(name, {detail})); }
  static pile() { Dessins.say('dessins-pile', {u: (Dessins.U || []).length, r: (Dessins.R || []).length}); }
  static each(fn) { (Dessins.all || []).forEach(fn); }
  list() { const s = LT.st.symbol; return s ? this.store.s[s] || (this.store.s[s] = []) : []; }
  get(id) { return id ? this.list().find(it => it.id === id) || null : null; }
  style(type) {
    const o = Object.assign({}, Dessins.DEF[type] || (Dessins.form(type) || {}).def, this.store.def[type] || {}), r = {};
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
    if (this.undoS === Dessins.U) { Dessins.R = []; Dessins.pile(); }
  }
  // V69 : annuler et rétablir, communs à tous les graphiques ; sur une autre paire, le terminal y va pour que tu voies ce qui change
  static step(from, to, word) {
    const u = from.pop(), D = (Dessins.all || [])[0]; if (!u || !D) return false;
    to.push({sym: u.sym, j: JSON.stringify(D.store.s[u.sym] || [])});
    try { D.store.s[u.sym] = JSON.parse(u.j).filter(Dessins.valid); } catch (e) { return false; }
    D.save(); Dessins.pile();
    Dessins.each(d => { d.tmp = null; if (!d.get(d.sel)) d.sel = null; d.closePop(); d.render(); d.showFloat(); });
    if (LT.toast) LT.toast(word + (u.sym !== LT.st.symbol ? ` (${String(u.sym).replace('USDT', '')})` : ''));
    return true;
  }
  static undo() { return Dessins.step(Dessins.U || [], Dessins.R || (Dessins.R = []), 'Dessin : dernière modification annulée'); }
  static redo() { return Dessins.step(Dessins.R || [], Dessins.U || (Dessins.U = []), 'Dessin : modification rétablie'); }
  undo() { Dessins.undo(); }
  // V69 : ce que demandent la barre du haut et le panneau « Objets »
  static get main() { return (Dessins.all || []).find(d => d.p.visible && d.p.visible()) || (Dessins.all || [])[0] || null; }
  static where(it) {
    const dd = t => new Date(t * 1000).toLocaleDateString('fr-FR', {timeZone: 'UTC', day: 'numeric', month: 'short'}), t = it.pts ? it.pts[0][0] : it.t1 != null ? it.t1 : it.t;
    return it.type === 'hline' ? LT.fmtP(it.p) : it.label || it.type === 'text' || it.text ? String(it.label || it.text || '').split('\n')[0].slice(0, 26) : t != null ? dd(t) : '';
  }
  static list(sym) {
    const D = Dessins.main; if (!D) return [];
    return (D.store.s[sym] || []).map(it => ({id: it.id, name: Dessins.itemName(it), where: Dessins.where(it), color: it.tpColor || it.color || '#94a3b8', off: !!it.off, lock: !!it.lock, sel: D.sel === it.id})).reverse();
  }
  static itemName(it) { const f = Dessins.form(it.type); return it.type === 'trend' ? it.stats ? 'Ligne avec mesures' : it.ang ? 'Ligne avec angle' : it.extL && it.extR ? 'Droite prolongée' : it.extR ? 'Demi-droite' : 'Ligne de tendance' : Dessins.NAME[it.type] || (f && f.name) || 'Dessin'; }
  static hidden() { const D = Dessins.main; return !!(D && D.store.hide); }
  static toggleHidden() { const D = Dessins.main; if (D) D.toggleHide(); }
  static clearAll() { const D = Dessins.main; if (D) D.clear(); }
  static focus(id) {                                  // choisit le dessin et amène le graphique à sa date s'il est hors de l'écran
    const D = Dessins.main, it = D && D.get(id); if (!it) return;
    if (D.store.hide) D.toggleHide();
    const t = it.pts ? it.pts[0][0] : it.t1 != null ? it.t1 : it.t, G = D.geo(), ts = D.p.chart.timeScale(), r = ts.getVisibleLogicalRange && ts.getVisibleLogicalRange();
    if (t != null && G && r) { const x = D.tx(t, G); if (x == null || x < 20 || x > G.pw - 40) { const lg = ts.coordinateToLogical(x == null ? 0 : x), w = r.to - r.from; if (lg != null) ts.setVisibleLogicalRange({from: lg - w * 0.35, to: lg + w * 0.65}); } }
    D.setTool('cur'); D.select(id);
  }
  static act(id, what) {
    const D = Dessins.main, it = D && D.get(id); if (!it) return;
    if (what === 'del') { D.remove(id); return; }
    D.pushUndo(); it[what] = !it[what]; if (what === 'off' && it.off && D.sel === id) D.sel = null;
    D.save(); Dessins.each(d => { d.render(); d.showFloat(); });
  }
  toggleHide() { this.store.hide = !this.store.hide; if (this.store.hide) { this.setTool('cur'); this.select(null); } this.save(); Dessins.each(d => { d.syncBar(true); d.render(); }); }
  clear() {
    const n = this.list().length;
    if (!n || !window.confirm(`Effacer les ${n} dessin${n > 1 ? 's' : ''} de ${String(LT.st.symbol).replace('USDT', '')} ? (la flèche « annuler » les remet)`)) return;
    this.pushUndo(); this.store.s[LT.st.symbol] = []; this.sel = null; this.save(); this.render(); this.showFloat();
  }
  // V69 : un dessin peut ne se montrer que sur certaines unités de temps : it.vt = ['eq' | 'le' | 'ge', unité]
  shown(it) {
    if (it.off) return false;
    if (!Array.isArray(it.vt)) return true;
    const S = LT.TF_SEC || {}, a = S[LT.st.tf], b = S[it.vt[1]];
    return !a || !b || (it.vt[0] === 'eq' ? a === b : it.vt[0] === 'le' ? a <= b : a >= b);
  }
  locked(it) { return !!(it && (it.lock || this.store.lockAll)); }
  // bougies [heure, ouverture, haut, bas, clôture, volume] entre deux heures (V69 : profils, VWAP ancré, régression, mesures)
  bars(t0, t1) {
    if (this.p.dScan) { const out = []; this.p.dScan(t0, Math.min(t1, 1e11), (t, h, l, c) => { if (t >= t0) out.push([t, c, h, l, c, 0]); return false; }); return out; }
    const st = LT.st, cs = st.data ? st.data.candles : [], lb = st.lastBarObj; let lo = 0, hi = cs.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (cs[m][0] < t0) lo = m + 1; else hi = m; }
    let e = lo, z = cs.length; while (e < z) { const m = (e + z) >> 1; if (cs[m][0] <= t1) e = m + 1; else z = m; }
    const out = cs.slice(lo, e), n = out.length;
    if (lb && n && out[n - 1][0] === lb.time) out[n - 1] = [lb.time, lb.open, Math.max(lb.high, out[n - 1][2]), Math.min(lb.low, out[n - 1][3]), lb.close, out[n - 1][5]];
    return out;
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
  // V69 : Maj enfoncée : le trait se cale à l'horizontale, à la verticale ou à 45°
  snapTo(pt, e, a, G) {
    if (e && e.shiftKey && a && G) {
      const ax = this.tx(a.t, G), ay = this.py(a.p);
      if (ax != null && ay != null) { const dx = pt.x - ax, dy = pt.y - ay, L = Math.hypot(dx, dy), an = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * Math.PI / 4, s = this.snap({x: ax + L * Math.cos(an), y: ay + L * Math.sin(an)}); if (Math.abs(Math.sin(an)) < 1e-6) s.p = a.p; if (Math.abs(Math.cos(an)) < 1e-6) s.t = a.t; return s; }
    }
    return this.snap(pt);
  }
  rel(e) { const r = this.body.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; }
  inPlot(pt, G) { return pt.x >= 0 && pt.x < G.pw && pt.y >= 0 && pt.y < G.cb; }
  font(fs, bold) { return `${bold ? 600 : 500} ${fs}px ${Dessins.FONT}`; }
  // segments (trait), boîtes (zones à cliquer), poignées et place du texte de chaque dessin, en pixels
  geom(it, G) {
    const W = G.pw, B = G.cb, T = it.type, g = {segs: [], boxes: [], hs: []}, form = it.pts && Dessins.form(T);
    if (!Dessins.NAME[T] && !form) return null;
    if (form) {                                                       // V69 : forme à points (formes.js)
      const q = it.pts.map(([t, v]) => ({x: this.tx(t, G), y: this.py(v), t, p: v}));
      if (q.some(z => z.x == null || z.y == null)) return null;
      const free = form.n === 0;
      let r = form.n > 0 && q.length < form.n ? null : form.geom(q, it, this, G);
      if (!r) r = {P: q.length > 1 ? [Formes.ln(q.map(z => [z.x, z.y]), {st: 1})] : []};   // tracé pas fini, ou pas assez de bougies
      g.P = r.P; g.box = null; g.boxes = r.boxes || []; g.lab = r.lab || null; g.ed = r.ed || null;
      g.hs = r.hs ? r.hs.filter(h => h.y != null) : free ? [] : q.map((z, i) => ({x: z.x, y: z.y, i}));
      if (r.axis) g.axis = [q[0].p];
    } else if (T === 'hline') {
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
      if ((it.stats || it.ang) && typeof Formes !== 'undefined') {     // V69 : ligne avec mesures, ligne avec angle
        const deg = -Math.atan2(dy, dx) * 180 / Math.PI, up = it.p2 >= it.p1, nb = Math.abs(Math.round((it.t2 - it.t1) / this.per()));
        g.P = [Formes.tag(bx + (dx >= 0 ? 14 : -14), by, it.stats ? `${Formes.sg(it.p2 - it.p1)} (${Formes.pctS((it.p2 / it.p1 - 1) * 100)})\n${nb} bougie${nb > 1 ? 's' : ''} · ${Formes.dur(it.t2 - it.t1)}` : `${Formes.N(deg, 1)}°`, '#2c3547', {al: dx >= 0 ? 'left' : 'right', bl: up ? 'bottom' : 'top', fs: 11.5})];
        if (it.ang) g.P.push(Formes.ln([[ax, ay], [ax + Math.min(90, Math.abs(dx) || 60), ay]], {st: 2, w: 1}));
      }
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
      if (h && !this.locked(sel) && this.shown(sel)) return {id: sel.id, h};
    }
    for (let i = L.length - 1; i >= 0; i--) {
      const it = L[i], g = this.shown(it) ? this.geom(it, G) : null; if (!g) continue;
      const tol = Math.max(5, (it.w || 1) / 2 + 4);
      if (g.P && Formes.hit(this, g.P, pt, tol)) return {id: it.id};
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
    if (w !== this.lastW) { this.lastW = w; if (this.fav && !this.fav.hidden) this.placeFav(); if (this.sel && !this.fl.hidden) this.placeFloat(); }   // V69 : panneau ouvert ou fermé : les barres restent visibles
    const G = this.geo();
    if (!G || this.store.hide) { if (!this.fl.hidden) this.fl.hidden = true; return; }
    const items = this.list().filter(it => this.shown(it)), prev = this.preview();
    if (prev) items.push(prev);
    if (this.tmp && this.tmp.sym === LT.st.symbol) items.push(this.tmp);
    const axis = [], times = [];
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, G.pw, G.cb); ctx.clip();
    items.forEach(it => {
      const g = this.geom(it, G); if (!g) return;
      const on = it.id === this.sel || it === prev, hov = !on && it.id === this.hov;
      this.paint(it, g, on || hov);
      if (it.type === 'hline' && it.axis !== false) axis.push([it.p, it.color, on]);
      else if (g.axis) g.axis.forEach(v => axis.push([v, it.color, on]));
      if (on) {
        g.hs.forEach(q => { if (q.pk && it.type !== 'hline') axis.push([it[q.pk], q.col || it.color, true]); if (q.tk) times.push([it[q.tk], q.x, q.col || it.color]); });
        if (g.P && it.pts && g.hs.length < 8) g.hs.forEach(q => { const z = it.pts[q.i]; if (z) { if (q.c !== 'ew') axis.push([z[1], it.color, true]); times.push([z[0], q.x, it.color]); } });
        if (g.box) { ctx.setLineDash([3, 3]); ctx.lineWidth = 1; ctx.strokeStyle = Dessins.rgba(it.color, 0.8); ctx.strokeRect(Math.round(g.box[0]) + 0.5, Math.round(g.box[1]) + 0.5, Math.round(g.box[2] - g.box[0]), Math.round(g.box[3] - g.box[1])); ctx.setLineDash([]); }
      }
      if ((on || hov) && !this.locked(it)) this.handles(it, g, on);
    });
    times.forEach(([t, x, c]) => this.timeTag(t, x, c, G));
    ctx.restore();
    const seen = new Set();
    axis.forEach(([p, c, strong]) => { const k = LT.fmtP(p); if (seen.has(k)) return; seen.add(k); this.axisTag(p, c, strong, G); });
    if (this.sel && !this.get(this.sel)) { this.sel = null; this.showFloat(); }
  }
  preview() {
    const m = this.mk;
    if (!m || m.q.some(s => s.t == null) || m.b.t == null) return null;
    const it = Object.assign(this.style(m.type), {id: '_mk', type: m.type}, m.o);
    if (m.type === 'trend' || m.type === 'rect') return Object.assign(it, {t1: m.q[0].t, p1: m.q[0].p, t2: m.b.t, p2: m.b.p});
    const form = Dessins.form(m.type); if (!form) return null;
    it.pts = (form.n === 0 ? m.q : [...m.q, m.b]).map(s => [s.t, s.p]);
    if (form.text) it.text = 'Ton texte';
    return it;
  }
  paint(it, g, strong) {
    const ctx = this.ctx, c = it.color || '#2962ff', lw = it.w || 1;
    ctx.lineJoin = 'miter'; ctx.lineWidth = strong && it.type !== 'text' ? lw + 0.6 : lw; ctx.strokeStyle = c;
    ctx.setLineDash(Dessins.dash(it.st, lw)); ctx.lineCap = it.st === 2 ? 'round' : 'butt';
    const crisp = v => lw % 2 ? Math.round(v) + 0.5 : Math.round(v);
    if (g.pos) { this.paintPos(it, g, strong); return; }
    if (g.P && !(this.ed && this.ed.it === it && Dessins.form(it.type) && Dessins.form(it.type).text)) Formes.paint(this, g.P, it, strong && !!it.pts);   // V69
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
    ctx.font = this.font(11.5, true); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(LT.fmtP(p), x + w / 2, Math.round(y) + 0.5);
  }
  timeTag(t, x, c, G) {
    if (x < 0 || x > G.pw) return;
    const ctx = this.ctx, s = new Date(t * 1000).toLocaleString('fr-FR', {timeZone: 'UTC', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'});
    ctx.font = this.font(11.5, true);
    const tw = ctx.measureText(s).width + 12, x0 = Math.max(0, Math.min(G.pw - tw, x - tw / 2)), y0 = G.cb - 19;
    ctx.fillStyle = c; ctx.fillRect(x0, y0, tw, 17);
    ctx.fillStyle = Dessins.light(c) ? '#0b0b0b' : '#ffffff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(s, x0 + tw / 2, y0 + 9);
  }
  symCheck() {
    if (this.sym === LT.st.symbol) return;
    this.sym = LT.st.symbol; this.sel = null; this.hov = null; this.mk = null; this.drag = null; this.tmp = null;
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
    this.bar.addEventListener('contextmenu', e => { const g = e.target.closest('[data-g]'); if (g) { e.preventDefault(); this.openFly(g.dataset.g, g); } });
    this.fav.addEventListener('click', e => { const t = e.target.closest('[data-dt]'); if (t) this.setTool(this.tool === t.dataset.dt ? 'cur' : t.dataset.dt); });
    this.fav.addEventListener('pointerdown', e => this.gripDown(e, this.fav, 'favpos', () => this.placeFav()));
    this.fav.addEventListener('mousedown', e => e.stopPropagation());
    this.opener.addEventListener('click', () => this.fold(false));
    document.addEventListener('pointerdown', e => { if (Dessins.fly && !(e.target.closest && e.target.closest('.dtfly, .dtmenu, .dtmore'))) Dessins.closeFly(); }, true);
    this.fl.addEventListener('click', e => this.flClick(e));
    this.fl.addEventListener('input', e => this.flInput(e));
    this.fl.addEventListener('change', e => this.flInput(e, true));
    this.fl.addEventListener('pointerdown', e => this.gripDown(e, this.fl, 'fpos', () => this.placeFloat()));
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
    if (this.tmp) { this.tmp = null; this.render(); if (this.tool === 'cur' && !e.shiftKey) { this.eatIt(e); return; } }   // la mesure rapide s'efface au clic suivant
    if (this.mk) { this.eatIt(e); this.mkPoint(pt, e); return; }
    if (this.tool !== 'cur') { this.eatIt(e); this.begin(pt, e); return; }
    if (e.shiftKey && typeof Formes !== 'undefined') { this.eatIt(e); this.tool = 'ruler'; this.syncBar(true); this.begin(pt, e); return; }
    const hit = this.hit(pt, G);
    if (!hit) { if (this.sel) this.select(null); return; }
    if (hit.id !== this.sel) this.select(hit.id);
    const it = this.get(hit.id);
    if (!it || this.locked(it)) return;                              // verrouillé : choisi, mais le graphique se déplace quand même
    this.eatIt(e);
    this.drag = {id: it.id, h: hit.h || null, x0: pt.x, y0: pt.y, orig: JSON.parse(JSON.stringify(it)), before: JSON.stringify(this.list()), moved: false};
    this.winOn();
  }
  wmove(e) {
    const pt = this.rel(e);
    if (this.mk) { this.mkMove(pt, e); return; }
    const d = this.drag, G = this.geo(); if (!d || !G) return;
    if (!d.moved && Math.abs(pt.x - d.x0) + Math.abs(pt.y - d.y0) < 3) return;
    d.moved = true;
    const it = this.get(d.id); if (!it) return;
    if (d.h && d.h.i != null) {                                       // V69 : poignée d'une forme à points
      const other = it.pts[d.h.i ? d.h.i - 1 : 1], s = this.snapTo(pt, e, other ? {t: other[0], p: other[1]} : null, G), z = it.pts[d.h.i];
      if (s.t != null && s.p != null) it.pts[d.h.i] = [s.t, d.h.c === 'ew' ? z[1] : s.p];
    } else if (d.h) {
      const an = it.type === 'trend' ? d.h.tk === 't1' ? {t: it.t2, p: it.p2} : {t: it.t1, p: it.p1} : null, s = this.snapTo(pt, e, an, G);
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
    if (o.pts) { it.pts = o.pts.map(([t, v]) => { const y = this.py(v), n = y == null ? null : this.yp(y + dy); return [t + nb * per, n == null ? v : n]; }); return; }   // V69
    for (const [tk, pk] of [['t1', 'p1'], ['t2', 'p2'], ['t', 'p']]) {
      if (typeof o[tk] === 'number') it[tk] = o[tk] + nb * per;
      if (typeof o[pk] === 'number') { const y = this.py(o[pk]), v = y == null ? null : this.yp(y + dy); if (v != null) it[pk] = v; }
    }
    for (const pk of ['tp', 'sl']) if (typeof o[pk] === 'number') { const y = this.py(o[pk]), v = y == null ? null : this.yp(y + dy); if (v != null) it[pk] = v; }
  }
  move(e) {
    if (this.drag) return;
    const pt = this.rel(e); this.pt = pt;
    if (this.mk) { if (!this.mk.down) { this.mk.b = this.snapTo(pt, e, this.mk.q[this.mk.q.length - 1], this.geo()); this.render(); } return; }
    if (this.tool !== 'cur' || this.store.hide) { this.cursor(); return; }
    const G = this.geo(); if (!G) return;
    const hit = this.onChart(e) && this.inPlot(pt, G) ? this.hit(pt, G) : null, id = hit ? hit.id : null;
    const it = this.get(id), k = !hit ? '' : hit.h ? (hit.h.c || 'pt') : it && this.locked(it) ? 'pt' : 'move';
    if (id !== this.hov || k !== this.curK) { this.hov = id; this.curK = k; this.cursor(); this.render(); }
  }
  cursor() {
    const k = this.mk || this.tool !== 'cur' ? (this.tool === 'text' ? 'text' : 'draw') : this.curK || '', cl = this.body.classList;
    ['draw', 'text', 'move', 'pt', 'ns', 'ew'].forEach(c => cl.toggle('dt-' + c, c === k));
    cl.toggle('drawing', !!(this.mk || this.tool !== 'cur'));
    this.showHint();
  }
  // V69 : le geste attendu, écrit sous le graphique tant qu'un outil est pris
  showHint() {
    if (!this.hint) return;
    const k = this.tool, m = this.mk;
    if (k === 'cur' && !m) { if (!this.hint.hidden) this.hint.hidden = true; return; }
    const v = Dessins.VAR[k], f = Dessins.form(m ? m.type : v ? v[0] : k), S = f && f.steps, i = m ? m.q.length : 0, base = {trend: ['premier point', 'deuxième point'], rect: ['premier coin', 'coin opposé'], hline: ['prix voulu'], vline: ['bougie voulue'], hray: ['point de départ'], text: ['endroit du texte'], long: ['prix d\'entrée'], short: ['prix d\'entrée'], ruler: ['premier coin', 'coin opposé'], zoom: ['début de la période', 'fin de la période']}[v ? v[0] : k];
    const L = S || base || [], s = L[Math.min(i, L.length - 1)] || '', n = f ? f.n : L.length;
    this.hint.innerHTML = `<b>${Dessins.nameOf(k)}</b> : ${s}${n > 1 ? ` (${Math.min(i + 1, n)} sur ${n})` : ''} · Échap pour annuler`;
    this.hint.hidden = false;
  }
  dbl(e) {
    if (this.mk && Dessins.form(this.mk.type) && Dessins.form(this.mk.type).n < 0) { e.preventDefault(); e.stopPropagation(); this.mkEnd(); return; }   // V69 : fin d'un chemin ou d'un polygone
    if (!this.onChart(e) || this.tool !== 'cur' || this.store.hide) return;
    const G = this.geo(); if (!G) return;
    const pt = this.rel(e), hit = this.inPlot(pt, G) ? this.hit(pt, G) : null;
    if (!hit) return;
    e.preventDefault(); e.stopPropagation();
    const it = this.get(hit.id); if (!it) return;
    this.select(it.id);
    if (it.type === 'emoji') return;
    if (Dessins.isPos(it)) this.change(it, 'info', !it.info);         // V62 : double-clic sur une position : ses chiffres apparaissent ou disparaissent
    else this.edit(it);
  }
  ctxMenu(e) {
    if (!this.onChart(e) || this.store.hide) return;
    const G = this.geo(); if (!G) return;
    if (this.mk) { e.preventDefault(); if (Dessins.form(this.mk.type) && Dessins.form(this.mk.type).n < 0 && this.mk.q.length > 1) { this.mkEnd(); return; } this.mk = null; this.setTool('cur'); return; }
    const pt = this.rel(e), hit = this.inPlot(pt, G) ? this.hit(pt, G) : null;
    if (hit) { e.preventDefault(); e.stopPropagation(); this.select(hit.id); this.menu(e.clientX, e.clientY); }
  }
  key(e) {
    const tg = e.target;
    if (tg && tg.closest && tg.closest('input, textarea, select, [contenteditable="true"]')) return;
    if (LT.st.page !== 'desk' || !this.p.visible()) return;
    const mod = e.ctrlKey || e.metaKey;
    if (this !== Dessins.main) return;                                // un seul graphique répond au clavier
    if (mod && !e.altKey && /^[zy]$/i.test(e.key)) { e.preventDefault(); if (e.shiftKey || /y/i.test(e.key)) Dessins.redo(); else Dessins.undo(); return; }
    if (mod && !e.altKey && !e.shiftKey && /^c$/i.test(e.key) && this.sel && !String(window.getSelection && window.getSelection() || '')) { const it = this.get(this.sel); if (it) { Dessins.clip = {sym: LT.st.symbol, j: JSON.stringify(it)}; if (LT.toast) LT.toast('Dessin copié : Ctrl+V pour le coller, sur cette paire ou une autre'); } return; }
    if (mod && !e.altKey && !e.shiftKey && /^v$/i.test(e.key) && Dessins.clip) { e.preventDefault(); this.paste(); return; }
    if (e.key === 'Enter' && this.mk && Dessins.form(this.mk.type) && Dessins.form(this.mk.type).n < 0) { e.preventDefault(); this.mkEnd(); return; }
    if (e.key === 'Escape') {
      if (Dessins.fly) { Dessins.closeFly(); return; }
      if (this.tmp) this.tmp = null;
      if (this.mk) { this.mk = null; this.winOff(); }
      if (this.pop) this.closePop();
      else if (this.tool !== 'cur') this.setTool('cur');
      else if (this.sel) this.select(null);
      this.render(); return;
    }
    if ((e.key === 'Delete' || e.key === 'Backspace') && this.sel && !mod) { e.preventDefault(); this.remove(this.sel); return; }
    if (e.altKey && !mod) {
      const t = {KeyT: 'trend', KeyH: 'hline', KeyJ: 'hray', KeyV: 'vline', KeyR: 'rect', KeyX: 'text', KeyL: 'long', KeyS: 'short', KeyC: 'cross', KeyF: 'fib', KeyP: 'channel', KeyB: 'brush', KeyA: 'arrow', KeyW: 'avwap'}[e.code];
      if (!t || !Dessins.known(t)) return;
      e.preventDefault();
      const G = this.geo();
      if (t === 'hline' && this.pt && G && this.inPlot(this.pt, G)) { const s = this.snap(this.pt); if (s.p != null) { if (this.store.hide) this.store.hide = false; this.add(Object.assign(this.style('hline'), {type: 'hline', p: s.p})); return; } }
      this.setTool(t);
    }
  }

  // ---------- création ----------
  begin(pt, e) {
    const T = this.tool, s = this.snap(pt), V = Dessins.VAR[T], type = V ? V[0] : T === 'ruler' ? 'mboth' : T === 'zoom' ? 'rect' : T, form = Dessins.form(type), o = V ? V[1] : {};
    if (s.t == null || s.p == null) return;
    if (form && form.n === 1) {
      const it = Object.assign(this.style(type), {type, pts: [[s.t, s.p]]}, o);
      if (!form.text) return this.add(it);
      if (!this.keeping()) this.setTool('cur');
      it.text = ''; return this.openEd(it, 'text', true);
    }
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
      if (!this.keeping()) this.setTool('cur');
      return this.openEd(it, 'text', true);
    }
    // plusieurs points : chaque clic en pose un ; pour deux points on peut aussi glisser puis lâcher ; pinceau : le trait suit la souris
    this.mk = {type, tool: T, o, q: [s], b: Object.assign({}, s), n: form ? form.n : 2, x0: pt.x, y0: pt.y, down: true, dragged: false};
    this.winOn(); this.cursor(); this.render();
  }
  keeping() { return this.keep || !!this.store.keep; }
  mkMove(pt, e) {
    const m = this.mk;
    if (m.n === 0) {                                                  // pinceau : heures au pixel près, sans se caler sur les bougies
      const G = this.geo(), x = Math.max(0, Math.min(pt.x, G ? G.pw : pt.x)), p = this.yp(pt.y), t = this.xtf(x), l = m.lp || {x: m.x0, y: m.y0};
      if (p != null && t != null && Math.hypot(x - l.x, pt.y - l.y) >= 2.5 && m.q.length < 1500) { m.q.push({t, p}); m.b = {t, p}; m.lp = {x, y: pt.y}; }
      this.render(); return;
    }
    m.b = this.snapTo(pt, e, m.q[m.q.length - 1], this.geo());
    if (Math.abs(pt.x - m.x0) + Math.abs(pt.y - m.y0) > 6) m.dragged = true;
    this.render();
  }
  // heure exacte sous x, entre deux bougies (l'inverse de tx)
  xtf(x) {
    const ts = this.p.chart.timeScale(), lg = ts.coordinateToLogical(x); if (lg == null) return null;
    const i = Math.floor(lg), xa = ts.logicalToCoordinate(i), xb = ts.logicalToCoordinate(i + 1), a = xa == null ? null : this.xt(xa), b = xb == null ? null : this.xt(xb);
    return a == null || b == null ? this.xt(x) : a + (b - a) * (x - xa) / ((xb - xa) || 1);
  }
  mkUp() {
    const m = this.mk; if (!m) return; m.down = false;
    if (m.n === 0) { this.mkEnd(); return; }
    if (m.dragged) this.mkNext();
  }
  mkPoint(pt, e) {
    const m = this.mk;
    if (Math.abs(pt.x - m.x0) + Math.abs(pt.y - m.y0) < 4) return;     // même endroit : on attend le point suivant
    m.b = this.snapTo(pt, e, m.q[m.q.length - 1], this.geo()); m.x0 = pt.x; m.y0 = pt.y; m.dragged = false;
    if (m.n < 0 && m.q.length > 2) {                                  // retour sur le premier point : le chemin se ferme
      const G = this.geo(), x = this.tx(m.q[0].t, G), y = this.py(m.q[0].p);
      if (x != null && y != null && Math.hypot(pt.x - x, pt.y - y) < 9) { this.mkEnd(); return; }
    }
    this.mkNext();
  }
  mkNext() {                                          // le point courant est posé : le suivant, ou la fin
    const m = this.mk; if (!m || m.b.t == null || m.b.p == null) return;
    m.q.push(Object.assign({}, m.b));
    if (m.n > 0 && m.q.length >= m.n) { this.mkEnd(); return; }
    m.dragged = false; this.showHint(); this.render();
  }
  mkEnd() {
    const m = this.mk; this.mk = null; this.winOff();
    if (!m || m.q.length < 2 || m.q.some(s => s.t == null || s.p == null)) { this.cursor(); this.render(); return; }
    const [a, b] = m.q;
    if (m.tool === 'zoom') {                                          // V69 : loupe : la période choisie remplit l'écran
      const ts = this.p.chart.timeScale(), G = this.geo(), x1 = this.tx(Math.min(a.t, b.t), G), x2 = this.tx(Math.max(a.t, b.t), G);
      if (x1 != null && x2 != null && x2 - x1 > 8) { const l1 = ts.coordinateToLogical(x1), l2 = ts.coordinateToLogical(x2); ts.setVisibleLogicalRange({from: l1 - 1, to: l2 + 1}); this.p.chart.priceScale('right').applyOptions({autoScale: true}); }
      this.setTool('cur'); return;
    }
    if (m.tool === 'ruler') { this.setTool('cur'); this.tmp = Object.assign(this.style('mboth'), {id: '_tmp', type: 'mboth', sym: LT.st.symbol, pts: [[a.t, a.p], [b.t, b.p]]}); this.render(); return; }
    let it = Object.assign(this.style(m.type), {type: m.type}, m.o);
    if (m.type === 'trend' || m.type === 'rect') {
      if (m.type === 'rect' && (a.t === b.t || a.p === b.p)) { this.cursor(); this.render(); return; }
      Object.assign(it, {t1: a.t, p1: a.p, t2: b.t, p2: b.p});
    } else {
      let q = m.q;
      if (m.n < 0) q = q.filter((s, i) => !i || s.t !== q[i - 1].t || s.p !== q[i - 1].p);   // le double-clic pose deux fois le dernier point
      if (m.n === 0) q = Dessins.thin(q.map(s => [s.t, s.p, this.tx(s.t, this.geo()), this.py(s.p)]), 0.9).map(z => ({t: z[0], p: z[1]}));
      if (q.length < 2) { this.cursor(); this.render(); return; }
      it.pts = q.map(s => [Math.round(s.t), s.p]);
      if (Dessins.form(m.type).text) { if (!this.keeping()) this.setTool('cur'); it.text = ''; this.openEd(it, 'text', true); return; }
    }
    this.add(it);
  }
  // moins de points pour un trait au pinceau, sans changer sa forme (Douglas-Peucker, en pixels)
  static thin(q, eps) {
    if (q.length < 3 || q.some(z => z[2] == null || z[3] == null)) return q;
    const keep = new Uint8Array(q.length), S = [[0, q.length - 1]]; keep[0] = keep[q.length - 1] = 1;
    while (S.length) { const [a, b] = S.pop(); let k = -1, m = eps; for (let i = a + 1; i < b; i++) { const d = Dessins.dseg(q[i][2], q[i][3], q[a][2], q[a][3], q[b][2], q[b][3]); if (d > m) { m = d; k = i; } } if (k > 0) { keep[k] = 1; S.push([a, k], [k, b]); } }
    return q.filter((z, i) => keep[i]);
  }
  add(it) {
    it.id = 'd' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    it.at = Date.now(); it.tf = LT.st.tf;
    if (!Dessins.valid(it)) return;
    this.pushUndo(); this.list().push(it); this.save();
    if (!this.keeping()) { this.setTool('cur'); this.select(it.id); } else { this.cursor(); this.render(); }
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
  paste() {                                           // V69 : sur la même paire, juste à côté ; sur une autre, au même endroit de l'écran si son prix est hors de vue
    const C = Dessins.clip, G = this.geo(); if (!C || !G) return;
    let it; try { it = JSON.parse(C.j); } catch (e) { return; }
    delete it.id; delete it.off;
    if (C.sym === LT.st.symbol) { const o = JSON.parse(JSON.stringify(it)); this.shift(it, o, 5 * G.L.barW, -24, G); }
    else {
      const top = this.yp(G.cb * 0.35), bot = this.yp(G.cb * 0.65), P = it.pts ? it.pts.map(q => q[1]) : ['p1', 'p2', 'p', 'tp', 'sl'].map(k => it[k]).filter(v => typeof v === 'number'), lo = Math.min(...P), hi = Math.max(...P);
      if (top == null || bot == null) return;
      const f = v => hi > lo ? bot + (v - lo) / (hi - lo) * (top - bot) : (top + bot) / 2;
      if (it.pts) it.pts = it.pts.map(([t, v]) => [t, f(v)]); else ['p1', 'p2', 'p', 'tp', 'sl'].forEach(k => { if (typeof it[k] === 'number') it[k] = f(it[k]); });
      Dessins.fixPos(it);
    }
    this.add(it);
  }
  setTool(k) {
    if (this.ed) this.commitEdit();
    if (this.mk) { this.mk = null; this.winOff(); }
    this.tool = k; this.keep = false; this.tmp = null;
    if (k !== 'cur') Dessins.each(d => { if (d !== this && d.tool !== 'cur') { d.tool = 'cur'; d.mk = null; d.syncBar(true); d.cursor(); } });
    const gr = Dessins.GROUPS.find(g => g[2].some(s => s[1].includes(k))); if (gr && this.store.last && this.store.last[gr[0]] !== k) { this.store.last[gr[0]] = k; this.save(); Dessins.each(d => d.buildBar()); }
    if (k !== 'cur') { if (this.store.hide) { this.store.hide = false; this.save(); } this.select(null); }
    this.cursor(); this.syncBar(true); this.render();
  }
  select(id) {
    const ch = this.sel !== id;
    this.sel = id; this.closePop();
    this.showFloat(); this.render();
    if (ch) Dessins.say('dessins-change');
  }

  // ---------- barre d'outils (à gauche) ----------
  buildBar() {
    const I = Dessins.ICON, more = '<svg viewBox="0 0 8 8" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 1l3 3-3 3"/></svg>', full = typeof Formes !== 'undefined', last = this.store.last || {};
    const tip = k => `${Dessins.nameOf(k)}${Dessins.HOW[k] ? ' : ' + Dessins.HOW[k] : ''}${Dessins.KEYS[k] ? ` (${Dessins.KEYS[k]})` : ''}`.replace(/"/g, '&quot;');
    this.bar.innerHTML = `<div class="dtg"><button type="button" data-dt="cur" title="Curseur : choisir un dessin, le glisser, l'étirer par ses poignées (Échap)">${I.cur}</button></div>` +
      Dessins.GROUPS.map(([g, name, S]) => {
        const all = [].concat(...S.map(s => s[1])).filter(Dessins.known); if (!all.length) return '';
        const k = all.includes(last[g]) ? last[g] : all[0];
        return `<div class="dtg" data-g="${g}"><button type="button" data-dt="${k}" title="${tip(k)} · double-clic : l'outil reste actif">${Dessins.icon(k)}</button>${all.length > 1 ? `<button type="button" class="dtmore" data-more="${g}" title="${name}" aria-label="${name}">${more}</button>` : ''}</div>`;
      }).join('') + '<span class="dtsep"></span>' +
      (full ? `<div class="dtg"><button type="button" data-dt="ruler" title="Mesure rapide : prix, %, bougies et durée entre deux points (Maj + clic). S'efface au clic suivant">${Dessins.icon('ruler')}</button></div><div class="dtg"><button type="button" data-dt="zoom" title="Loupe : choisis une période, elle remplit l'écran">${Dessins.icon('zoom')}</button></div><span class="dtsep"></span>` : '') +
      `<button type="button" data-dx="mag" title="Aimant : les points se collent à l'ouverture, au plus haut, au plus bas ou à la clôture de la bougie">${I.mag}</button>` +
      (full ? `<button type="button" data-dx="keep" title="Rester en mode dessin : l'outil ne se referme pas après chaque dessin">${Dessins.icon('keep')}</button>` : '') +
      `<button type="button" data-dx="lock">${I.unlock}</button>` +
      `<button type="button" data-dx="hide">${I.eye}</button>` +
      `<button type="button" data-dx="clear">${I.trash}</button>` +
      '<span class="dtgrow"></span>' +
      `<button type="button" data-dx="fold" title="Replier la barre de dessin">${I.fold}</button>`;
    this.barKey = ''; this.syncBar(true);
  }
  // V69 : le volet d'une famille d'outils : nom, raccourci, étoile pour le mettre en favori
  openFly(g, btn) {
    if (Dessins.fly && Dessins.fly.g === g) { Dessins.closeFly(); return; }
    Dessins.closeFly();
    const G = Dessins.GROUPS.find(x => x[0] === g), el = document.createElement('div'); if (!G) return;
    const fill = () => { el.innerHTML = G[2].map(([t, L]) => { const K = L.filter(Dessins.known); return K.length ? `<h5>${t}</h5>` + K.map(k => `<div class="dtr${this.tool === k ? ' on' : ''}"><button type="button" data-ft="${k}">${Dessins.icon(k)}<span>${Dessins.nameOf(k)}</span>${Dessins.KEYS[k] ? `<kbd>${Dessins.KEYS[k]}</kbd>` : ''}</button><button type="button" class="dtst${this.store.fav.includes(k) ? ' on' : ''}" data-star="${k}" title="${this.store.fav.includes(k) ? 'Retirer des favoris' : 'Ajouter aux favoris (petite barre sur le graphique)'}">${Dessins.icon(this.store.fav.includes(k) ? 'starOn' : 'star')}</button></div>`).join('') : ''; }).join(''); };
    el.className = 'dtfly'; fill(); document.body.appendChild(el);
    const r = btn.getBoundingClientRect(); el.style.left = r.right + 10 + 'px'; el.style.top = Math.max(8, Math.min(r.top - 6, window.innerHeight - el.offsetHeight - 8)) + 'px';
    el.addEventListener('click', e => {
      const s = e.target.closest('[data-star]'), t = e.target.closest('[data-ft]');
      if (s) { const k = s.dataset.star, F = this.store.fav; this.store.fav = F.includes(k) ? F.filter(x => x !== k) : [...F, k].slice(0, 14); this.save(); Dessins.each(d => d.buildFav()); fill(); }
      else if (t) { Dessins.closeFly(); this.setTool(t.dataset.ft); }
    });
    Dessins.fly = {g, el};
  }
  static closeFly() { if (Dessins.fly) { Dessins.fly.el.remove(); Dessins.fly = null; } }
  buildFav() {
    const F = (this.store.fav || []).filter(Dessins.known);
    this.fav.hidden = !F.length; if (!F.length) return;
    this.fav.innerHTML = `<span class="dtgrip" title="Glisser pour déplacer les favoris">${Dessins.ICON.grip}</span>` + F.map(k => `<button type="button" data-dt="${k}" title="${Dessins.nameOf(k)}" class="${this.tool === k ? 'on' : ''}">${Dessins.icon(k)}</button>`).join('');
    this.placeFav();
  }
  placeFav() {
    const f = this.store.favpos, W = this.body.clientWidth, H = this.body.clientHeight, w = this.fav.offsetWidth || 200, h = this.fav.offsetHeight || 34, pw = (this.p.plotWidth && this.p.plotWidth()) || W;
    const x = f && typeof f.x === 'number' ? f.x : pw - w - 14, y = f && typeof f.y === 'number' ? f.y : 8;
    this.fav.style.left = Math.max(4, Math.min(W - w - 4, x)) + 'px'; this.fav.style.top = Math.max(4, Math.min(H - h - 4, y)) + 'px';
  }
  // V69 : clic droit sur un dessin
  menu(x, y) {
    Dessins.closeFly();
    const it = this.get(this.sel); if (!it) return;
    const f = Dessins.form(it.type), el = document.createElement('div'), b = (k, t, o = '') => `<button type="button" data-m="${k}"${o}>${t}</button>`;
    el.className = 'umenu dtmenu';
    el.innerHTML = `<h5>${Dessins.itemName(it)}</h5>` + (it.type === 'emoji' ? '' : b('txt', it.type === 'text' || f && f.text ? 'Modifier le texte' : 'Écrire dessus')) + b('dup', 'Dupliquer') + b('copy', 'Copier (Ctrl+C)') + b('lock', it.lock ? 'Déverrouiller' : 'Verrouiller') + b('off', 'Masquer') + b('front', 'Mettre au premier plan') + b('back', 'Mettre à l\'arrière-plan') + b('del', 'Supprimer (Suppr)');
    document.body.appendChild(el);
    el.style.left = Math.min(x, window.innerWidth - el.offsetWidth - 8) + 'px'; el.style.top = Math.min(y, window.innerHeight - el.offsetHeight - 8) + 'px';
    el.addEventListener('click', e => {
      const m = e.target.closest('[data-m]'); if (!m) return;
      Dessins.closeFly(); const a = m.dataset.m;
      if (a === 'txt') this.edit(it); else if (a === 'dup') this.dup(it); else if (a === 'copy') Dessins.clip = {sym: LT.st.symbol, j: JSON.stringify(it)}; else if (a === 'del') this.remove(it.id);
      else if (a === 'lock' || a === 'off') Dessins.act(it.id, a);
      else { this.pushUndo(); const L = this.list().filter(z => z !== it); if (a === 'front') L.push(it); else L.unshift(it); this.store.s[LT.st.symbol] = L; this.save(); this.render(); }
    });
    Dessins.fly = {g: '_menu', el};
  }
  syncBar(force) {
    const n = this.list().length, key = [this.tool, this.keep, this.store.mag, this.store.hide, this.store.keep, this.store.lockAll, n, LT.st.symbol].join();
    if (!force && key === this.barKey) return;
    this.barKey = key;
    this.bar.querySelectorAll('[data-dt]').forEach(b => { b.classList.toggle('on', b.dataset.dt === this.tool); b.classList.toggle('keep', b.dataset.dt === this.tool && this.keep); });
    if (this.fav) this.fav.querySelectorAll('[data-dt]').forEach(b => b.classList.toggle('on', b.dataset.dt === this.tool));
    const kp = this.bar.querySelector('[data-dx="keep"]'), lk = this.bar.querySelector('[data-dx="lock"]');
    if (kp) kp.classList.toggle('on', !!this.store.keep);
    if (lk) { lk.classList.toggle('on', !!this.store.lockAll); lk.innerHTML = this.store.lockAll ? Dessins.ICON.lock : Dessins.ICON.unlock; lk.title = this.store.lockAll ? 'Dessins verrouillés : cliquer pour pouvoir les bouger' : 'Verrouiller tous les dessins : le graphique se déplace sans risque de les bouger'; }
    const mag = this.bar.querySelector('[data-dx="mag"]'), hide = this.bar.querySelector('[data-dx="hide"]'), clr = this.bar.querySelector('[data-dx="clear"]');
    mag.classList.toggle('on', !!this.store.mag);
    hide.classList.toggle('on', !!this.store.hide);
    hide.innerHTML = this.store.hide ? Dessins.ICON.eyeOff : Dessins.ICON.eye;
    hide.title = this.store.hide ? `Afficher les dessins (${n} sur ${LT.st.symbol})` : `Masquer les dessins (${n} sur ${LT.st.symbol})`;
    clr.disabled = !n;
    clr.title = n ? `Effacer les ${n} dessin${n > 1 ? 's' : ''} de ${LT.st.symbol} (Ctrl+Z pour revenir)` : 'Aucun dessin sur cette paire';
  }
  barClick(e) {
    const m = e.target.closest('[data-more]'); if (m) { this.openFly(m.dataset.more, m.parentNode); return; }
    const t = e.target.closest('[data-dt], [data-dx]'); if (!t) return;
    Dessins.closeFly();
    if (t.dataset.dt) { this.setTool(t.dataset.dt === this.tool && t.dataset.dt !== 'cur' ? 'cur' : t.dataset.dt); return; }
    const a = t.dataset.dx, S = this.store, say = x => { if (LT.toast) LT.toast(x); }, all = () => Dessins.each(d => { d.syncBar(true); d.render(); });
    if (a === 'mag') { S.mag = !S.mag; this.save(); all(); say(S.mag ? 'Aimant : les points se collent aux bougies' : 'Aimant coupé'); }
    else if (a === 'keep') { S.keep = !S.keep; this.save(); all(); say(S.keep ? 'Mode dessin gardé : Échap pour lâcher l\'outil' : 'L\'outil se referme après chaque dessin'); }
    else if (a === 'lock') { S.lockAll = !S.lockAll; this.save(); all(); say(S.lockAll ? 'Tous les dessins sont verrouillés' : 'Dessins déverrouillés'); }
    else if (a === 'hide') this.toggleHide();
    else if (a === 'clear') this.clear();
    else if (a === 'fold') this.fold(true);
  }
  fold(on) {
    this.store.fold = !!on; this.save();
    (Dessins.all || [this]).forEach(d => { d.host.classList.toggle('dt-fold', !!on); if (on) d.setTool('cur'); });
    LT.st.version++;
  }

  // ---------- barre du dessin choisi ----------
  showFloat() {
    const it = this.get(this.sel);
    if (!it || this.store.hide) { this.fl.hidden = true; this.pop = null; return; }
    const T = it.type, I = Dessins.ICON, F = Dessins.form(T), line = F ? !F.noline : T !== 'text', on = v => v ? ' on' : '', O = F && F.opts || [], fill = F ? F.def.fill != null : T === 'rect';
    const pos = Dessins.isPos(it), nm = Dessins.itemName(it) + (T === 'hline' || T === 'hray' || pos ? ' · ' + LT.fmtP(it.p) : '');
    const btn = (a, inner, title, cls = '') => `<button type="button" data-fa="${a}" class="${cls}" title="${title}">${inner}</button>`;
    const VT = {eq: '= ', le: '≤ ', ge: '≥ '}, PV = {std: 'Andrews', schiff: 'Schiff', msch: 'Schiff modifiée'};
    this.fl.innerHTML = `<span class="dtgrip" title="Glisser pour déplacer cette barre">${I.grip}</span><span class="dtfn">${nm}</span>` +
      (pos ? btn('tpColor', `<i class="dtsw" data-k="tpColor" style="background:${it.tpColor}"></i> Objectif`, 'Couleur de la zone d\'objectif (take profit)') +
        btn('slColor', `<i class="dtsw" data-k="slColor" style="background:${it.slColor}"></i> Stop`, 'Couleur de la zone de stop') +
        btn('fill', `▧ ${Math.round((it.fill != null ? it.fill : 0.22) * 100)} %`, 'Opacité des deux zones') +
        btn('risk', it.risk > 0 ? 'Risque ' + Dessins.money(it.risk) : 'Risque $', 'Montant risqué (perte au stop) : donne la quantité à prendre et les gains et pertes en dollars') +
        btn('flip', '⇅', T === 'long' ? 'Passer en position courte (objectif et stop inversés autour de l\'entrée)' : 'Passer en position longue (objectif et stop inversés autour de l\'entrée)') +
        btn('info', 'ⓘ Infos', it.info ? 'Cacher les chiffres sur le graphique (double-clic sur la position aussi)' : 'Afficher les chiffres : objectif, stop, ratio, quantité (double-clic sur la position aussi)', on(it.info)) :
        O.includes('em') ? btn('em', it.em || '🎯', 'Changer de symbole') : btn('color', `<i class="dtsw" data-k="color" style="background:${it.color}"></i>`, 'Couleur')) +
      ((line || T === 'hilite') && !pos ? btn('w', `<i class="dtlw" style="height:${Math.min(8, it.w || 1)}px"></i>`, 'Épaisseur du trait') : '') + (line && !pos ? btn('st', Dessins.stIcon(it.st), 'Style du trait : plein, tirets, pointillés') : '') +
      (fill && !pos ? btn('fill', `▧ ${Math.round((it.fill || 0) * 100)} %`, 'Remplissage') : '') +
      (O.includes('lv') ? btn('lv', 'Niveaux', 'Niveaux affichés') : '') + (O.includes('pv') ? btn('pv', PV[it.pv] || PV.std, 'Type de fourchette') : '') +
      (O.includes('mid') ? btn('mid', 'Milieu', 'Ligne du milieu du canal', on(it.mid !== false)) : '') + (O.includes('band') ? btn('band', '±1σ', 'Bande d\'un écart-type autour du VWAP', on(it.band)) : '') +
      (T === 'emoji' || F && F.n === 0 ? '' : btn('txt', T === 'text' || F && F.text ? 'Modifier' : 'T ' + (it.label ? 'Texte ✓' : 'Texte'), T === 'text' || F && F.text ? 'Modifier le texte (double-clic aussi)' : pos ? 'Écrire sur cette position' : 'Écrire sur ce dessin (double-clic aussi)')) +
      (pos || F && !F.text && !it.label && T !== 'emoji' && T !== 'plabel' ? '' : btn('fs', `${it.fs || (T === 'text' ? 14 : 12)} px`, 'Taille du texte')) +
      (T === 'text' ? btn('bg', 'Fond', 'Fond sombre derrière le texte', on(it.bg)) : '') + (T === 'text' || F && F.text ? btn('bold', '<b>G</b>', 'Texte en gras', on(it.bold)) : '') +
      (T === 'trend' ? btn('stats', '%', 'Mesures au bout de la ligne : écart, bougies, durée', on(it.stats)) : '') +
      (T === 'trend' || O.includes('extL') ? btn('extL', '⇤', 'Prolonger vers la gauche', on(it.extL)) : '') +
      (T === 'trend' || T === 'rect' || O.includes('extR') ? btn('extR', '⇥', T === 'rect' ? 'Prolonger le rectangle vers la droite (zone toujours visible)' : 'Prolonger vers la droite', on(it.extR)) : '') +
      (T === 'hline' ? btn('axis', 'Prix', 'Prix de la ligne sur l\'échelle de droite', on(it.axis !== false)) : '') +
      (LT.TF_SEC && typeof Formes !== 'undefined' ? btn('vt', Array.isArray(it.vt) ? VT[it.vt[0]] + it.vt[1] : Dessins.icon('clock'), 'Unités de temps où ce dessin est visible', on(Array.isArray(it.vt))) : '') +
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
    // place par défaut : en haut, à droite du titre du graphique, sinon juste sous lui et à droite des indicateurs ; jamais sur l'échelle des prix
    const pw = this.p.plotWidth() || W, lg = this.body.querySelector('.legend');
    let x = Math.round((pw - fw) / 2), y = 8;
    if (lg && !lg.hidden && lg.offsetWidth) {
      const b = this.body.getBoundingClientRect(), hd = lg.querySelector('.lg-head') || lg, end = els => Math.max(0, ...[...els].map(e => e.getBoundingClientRect().right - b.left));
      const r1 = end(hd === lg ? [lg] : hd.children) + 12, r2 = end(lg.querySelectorAll('.lg-item > *, .lg-fold')) + 14;
      if (x < r1) { if (r1 + fw <= pw - 6) x = r1; else { x = Math.max(x, r2); y = Math.round(hd.getBoundingClientRect().bottom - b.top + 6); } }
    }
    x = Math.max(4, Math.min(pw - fw - 6, x));
    if (this.fav && !this.fav.hidden) {                               // V69 : jamais sur la barre des favoris
      const fx = this.fav.offsetLeft, fy = this.fav.offsetTop;
      if (x + fw > fx - 6 && x < fx + this.fav.offsetWidth + 6 && y < fy + this.fav.offsetHeight + 6 && y + fh > fy - 6) y = fy + this.fav.offsetHeight + 8;
    }
    this.fl.style.left = x + 'px'; this.fl.style.top = Math.max(4, Math.min(H - fh - 4, y)) + 'px'; this.fl.style.transform = 'none';
  }
  gripDown(e, el, key, place) {
    if (!e.target.closest('.dtgrip')) return;
    e.preventDefault(); e.stopPropagation();
    const r = el.getBoundingClientRect(), b = this.body.getBoundingClientRect(), ox = e.clientX - r.left, oy = e.clientY - r.top;
    const mv = ev => { this.store[key] = {x: Math.round(ev.clientX - b.left - ox), y: Math.round(ev.clientY - b.top - oy)}; place(); };
    const up = () => { window.removeEventListener('pointermove', mv, true); window.removeEventListener('pointerup', up, true); this.save(); };
    window.addEventListener('pointermove', mv, true); window.addEventListener('pointerup', up, true);
  }
  popHtml(a, it) {
    if (a === 'color' || a === 'tpColor' || a === 'slColor') {
      const cur = it[a] || '#4386f7', pos = Dessins.isPos(it);
      return (pos ? `<div class="dtpt">${a === 'tpColor' ? 'Zone d\'objectif' : 'Zone de stop'}</div>` : '') +
        '<div class="dtcols">' + Dessins.COLORS.map(c => `<button type="button" data-set="${a}:${c}" class="${c === cur ? 'on' : ''}" style="background:${c}" title="${c}"></button>`).join('') + '</div>' +
        `<label class="dtcust">Autre couleur <input type="color" data-cc data-k="${a}" value="${/^#[0-9a-f]{6}$/i.test(cur) ? cur : '#4386f7'}"></label>` +
        (['fib', 'fibx', 'fibch', 'fibfan', 'gannbox'].includes(it.type) ? `<label class="dtcust">Une seule couleur <input type="checkbox" data-ck="mono"${it.mono ? ' checked' : ''}></label>` : '') +
        (it.type === 'rect' || pos ? '<div class="dtrow"><span>Remplissage</span>' + [0, 0.08, 0.15, 0.25, 0.4].map(v => `<button type="button" data-set="fill:${v}" class="${Math.abs((it.fill || 0) - v) < 0.005 ? 'on' : ''}">${Math.round(v * 100)} %</button>`).join('') + '</div>' : '');
    }
    if (a === 'lv') return `<div class="dtpt">Niveaux affichés</div>` + (Formes.LVALL[it.type] || []).map(v => `<label class="dtcust"><span>${Formes.lvTxt(v)}</span><input type="checkbox" data-lv="${v}"${(it.lv || Formes.LV[it.type]).includes(v) ? ' checked' : ''}></label>`).join('') + (['fib', 'fibx'].includes(it.type) ? `<label class="dtcust"><span>Écrire les prix</span><input type="checkbox" data-ck="lp"${it.lp === false ? '' : ' checked'}></label>` : '');
    if (a === 'pv') return [['std', 'Andrews'], ['schiff', 'Schiff'], ['msch', 'Schiff modifiée']].map(([v, n]) => `<button type="button" class="dtli${(it.pv || 'std') === v ? ' on' : ''}" data-set="pv:${v}">${n}</button>`).join('');
    if (a === 'em') return '<div class="dtcols">' + Formes.EMOJI.map(x => `<button type="button" data-set="em:${x}" class="${it.em === x ? 'on' : ''}" style="font-size:17px">${x}</button>`).join('') + '</div>';
    if (a === 'vt') { const tf = Array.isArray(it.vt) ? it.vt[1] : LT.st.tf, n = (LT.TF_LABEL || {})[tf] || tf, c = Array.isArray(it.vt) ? it.vt[0] : ''; return [['', 'Toutes les unités'], ['eq', `Seulement ${n}`], ['le', `${n} et plus petites`], ['ge', `${n} et plus grandes`]].map(([v, t]) => `<button type="button" class="dtli${c === v ? ' on' : ''}" data-set="vt:${v ? v + ',' + tf : ''}">${t}</button>`).join(''); }
    if (a === 'w' && it.type === 'hilite') return [8, 12, 18, 26, 36].map(v => `<button type="button" class="dtli${(it.w || 18) === v ? ' on' : ''}" data-set="w:${v}"><i style="height:${Math.round(v / 3)}px"></i>${v} px</button>`).join('');
    if (a === 'w') return [1, 2, 3, 4].map(v => `<button type="button" class="dtli${(it.w || 1) === v ? ' on' : ''}" data-set="w:${v}"><i style="height:${v}px"></i>${v} px</button>`).join('');
    if (a === 'st') return [[0, 'Plein'], [1, 'Tirets'], [2, 'Pointillés']].map(([v, n]) => `<button type="button" class="dtli${(it.st || 0) === v ? ' on' : ''}" data-set="st:${v}">${Dessins.stIcon(v)} ${n}</button>`).join('');
    if (a === 'risk') {
      return `<div class="dtpt">Montant risqué (perte au stop)</div><label class="dtcust"><input type="number" min="0" step="10" data-risk value="${it.risk > 0 ? it.risk : ''}" placeholder="montant"> $</label>` +
        '<div class="dtrow">' + [50, 100, 250, 500, 1000].map(v => `<button type="button" data-set="risk:${v}" class="${it.risk === v ? 'on' : ''}">${v} $</button>`).join('') +
        `<button type="button" data-set="risk:0" class="${it.risk > 0 ? '' : 'on'}">aucun</button></div>` +
        '<div class="dtnote">Donne la quantité à prendre et les gains et pertes en dollars. Par défaut : le montant de « je risque … $ par idée », page Idées.</div>';
    }
    if (a === 'fill') return [0, 0.08, 0.15, 0.25, 0.4].map(v => `<button type="button" class="dtli${Math.abs((it.fill || 0) - v) < 0.005 ? ' on' : ''}" data-set="fill:${v}">${v ? Math.round(v * 100) + ' %' : 'Aucun'}</button>`).join('');
    if (a === 'fs') { const cur = it.fs || (it.type === 'text' ? 14 : 12); return (it.type === 'emoji' ? [18, 28, 40, 56, 80] : [10, 12, 14, 18, 24, 32]).map(v => `<button type="button" class="dtli${cur === v ? ' on' : ''}" data-set="fs:${v}">${v} px</button>`).join(''); }
    return '';
  }
  togglePop(a, btn, it) {
    if (this.pop && this.pop.a === a) { this.closePop(); return; }
    this.closePop();
    const el = document.createElement('div'); el.className = 'dtpop' + (['color', 'tpColor', 'slColor', 'risk', 'em', 'lv'].includes(a) ? ' dtpop-c' : '');
    el.innerHTML = this.popHtml(a, it);
    this.fl.appendChild(el);
    el.style.left = Math.max(0, btn.offsetLeft - 4) + 'px';
    const fr = this.fl.getBoundingClientRect(), br = this.body.getBoundingClientRect();
    if (fr.bottom + el.offsetHeight + 8 > br.bottom && fr.top - el.offsetHeight - 6 > br.top) { el.style.top = 'auto'; el.style.bottom = 'calc(100% + 4px)'; }
    this.pop = {a, el};
  }
  closePop() { if (this.pop) { this.pop.el.remove(); this.pop = null; } }
  flClick(e) {
    const it = this.get(this.sel); if (!it) return;
    const ck = e.target.closest('input[data-lv], input[data-ck]');
    if (ck) {                                                         // V69 : niveaux affichés, une seule couleur, prix écrits
      const a = this.pop && this.pop.a; this.pushUndo();
      if (ck.dataset.ck) it[ck.dataset.ck] = ck.checked; else { const v = +ck.dataset.lv, L = (it.lv || Formes.LV[it.type]).filter(x => x !== v); if (ck.checked) L.push(v); if (L.length) it.lv = L.sort((x, y) => x - y); else ck.checked = true; }
      this.remember(it); this.save(); this.render(); if (a) this.pop.a = a; return;
    }
    const b = e.target.closest('[data-fa], [data-set]'); if (!b) return;
    if (b.dataset.set) {
      const s = b.dataset.set, i = s.indexOf(':'), k = s.slice(0, i), v = s.slice(i + 1);
      if (k === 'vt') { this.pushUndo(); if (v) it.vt = v.split(','); else delete it.vt; this.save(); this.showFloat(); this.render(); return; }
      this.change(it, k, /color$/i.test(k) || k === 'pv' || k === 'em' ? v : +v);
      return;
    }
    const a = b.dataset.fa;
    if (['color', 'tpColor', 'slColor', 'risk', 'w', 'st', 'fill', 'fs', 'lv', 'pv', 'em', 'vt'].includes(a)) return this.togglePop(a, b, it);
    if (a === 'flip') return this.flip(it);
    if (a === 'info') return this.change(it, 'info', !it.info);
    if (a === 'txt') return this.edit(it);
    if (a === 'mid') return this.change(it, 'mid', it.mid === false);
    if (['extL', 'extR', 'lock', 'bg', 'bold', 'stats', 'band'].includes(a)) return this.change(it, a, !it[a]);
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
  edit(it) { const f = Dessins.form(it.type); if (f && f.n === 0) return; this.openEd(it, it.type === 'text' || f && f.text ? 'text' : 'label', false); }
  openEd(it, field, isNew) {
    this.cancelEdit(); this.closePop();
    const G = this.geo(); if (!G) return;
    const probe = Object.assign({}, it); if (field === 'text') probe.text = it.text || 'X'; else probe.label = it.label || 'X';
    const g = this.geom(probe, G); if (!g) return;
    const fs = it.fs || (field === 'text' ? 14 : 12), ta = document.createElement('textarea');
    ta.className = 'dted'; ta.value = it[field] || ''; ta.spellcheck = false; ta.rows = 1;
    ta.placeholder = field === 'text' ? 'Écris ici… (Entrée : valider, Maj+Entrée : nouvelle ligne)' : 'Texte sur ce dessin… (Entrée : valider)';
    ta.style.fontSize = fs + 'px'; ta.style.color = it.pts ? '#e8ebf2' : it.color; ta.style.fontWeight = field === 'label' || it.bold ? '600' : '500';
    let x, y;
    if (g.ed && field === 'text') { x = g.ed.x; y = g.ed.y; }
    else if (field === 'text') { x = g.text.x - 5; y = g.text.y - g.text.lh / 2 - 5; }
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
    if (E.isNew) { if (v) { E.it.text = v; this.add(E.it); } else { this.cursor(); this.render(); } return; }
    const it = this.get(E.it.id);
    if (it && (it[E.field] || '') !== v) {
      if (E.field === 'text' && !v) { this.remove(it.id); return; }
      this.pushUndo(); it[E.field] = v; this.save();
    }
    this.showFloat(); this.render();
  }
  cancelEdit() { const E = this.ed; if (!E) return; this.ed = null; E.ta.remove(); this.render(); }
}
