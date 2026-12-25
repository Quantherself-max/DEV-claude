// Desk : les vues du graphique et leurs indicateurs. Rien n'est dessiné sans avoir été choisi dans la fenêtre « Indicateurs » (raccourci : /) ;
// chaque indicateur choisi apparaît dans la légende en haut à gauche (œil : masquer, croix : retirer). Chaque paire garde ses vues et leurs
// indicateurs. Les zones ne sont dessinées qu'à partir d'une note sur 14 (9 par défaut). La heatmap du carnet (/api/heatmap) et la carte des
// liquidations (/api/liqmap) sont peintes sous les bougies.
// V35 : TES VUES : « ＋ » dans la barre ajoute un graphique vierge (ou une copie de celui affiché), que tu nommes ; il garde ses indicateurs et
// son unité de temps, les mêmes sur toutes les paires.
// V53 : les indicateurs « fenêtre » (intérêt ouvert, delta, CVD, funding, liquidations, flux par taille) s'affichent sous le graphique, chacun
// avec son ordre, sa hauteur, sa lecture chiffrée et son état réduit, gardés avec la vue.
// V69 : pastilles de paires avec leur prix, fenêtre « Indicateurs » (recherche, familles, modèles), légende comme sur TradingView.
const Desk = (() => {
  'use strict';
  let LT = null, chooser = null, veil = null, chooserBtn = null, heatTimer = null, legendMin = null;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const EX = [['binance', 'Binance'], ['okx', 'OKX'], ['bybit', 'Bybit'], ['coinbase', 'Coinbase']];
  // catalogue : clé -> [nom, explication, famille, réservé au BTC]
  const EL = {
    zones: ['Confluences', 'zones où plusieurs niveaux se superposent, notées sur 14', 'Niveaux'],
    ppools: ['Plus hauts / plus bas', 'de la veille, de la semaine et du mois : des stops y attendent', 'Niveaux'],
    pools: ['Poches de liquidation', 'estimées avec l\'intérêt ouvert : où des positions à levier seraient fermées de force', 'Niveaux'],
    liqmap: ['Carte des liquidations', 'les mêmes positions, en carte de chaleur depuis décembre 2021 (estimation)', 'Niveaux'],
    npoc: ['POC vierges', 'prix les plus échangés des jours et semaines passés, jamais retouchés : des repères, pas des aimants (mesuré)', 'Niveaux'],
    vwapk: ['VWAP importants', 'les prix moyens payés qui comptent le plus, avec leurs étoiles : semaine, mois, trimestre, année', 'VWAP'],
    vwap: ['VWAP du jour', 'prix moyen du jour pondéré par le volume, avec sa bande ±1 écart-type', 'VWAP'],
    vwapW: ['VWAP de la semaine', '', 'VWAP'],
    vwapM: ['VWAP du mois', '', 'VWAP'],
    vwapQ: ['VWAP du trimestre', '', 'VWAP'],
    vwapY: ['VWAP de l\'année', '', 'VWAP'],
    avwap: ['VWAP ancrés', 'début d\'année, mois précédent et tes ancres', 'VWAP'],
    vwapb: ['VWAP ancrés avec bandes', 'semaine, mois, trimestre et années, chacun avec sa bande pâle', 'VWAP'],
    sess: ['Profil du jour', 'volume échangé à chaque prix ; POC : milieu de la zone la plus échangée ; VAH et VAL : bords de la zone qui contient 70 % du volume', 'Profils de volume'],
    sessW: ['Profil de la semaine', '', 'Profils de volume'],
    sessM: ['Profil du mois', '', 'Profils de volume'],
    sessQ: ['Profil du trimestre', '', 'Profils de volume'],
    sessPM: ['Profil du mois précédent', '', 'Profils de volume'],
    sessY: ['Profil de l\'année', '', 'Profils de volume'],
    sessPY: ['Profil de l\'année précédente', '', 'Profils de volume'],
    sessA: ['Profil de tout l\'historique', 'depuis juillet 2010 pour le BTC : les grandes zones de valeur', 'Profils de volume'],
    nodes: ['Nœuds de volume', 'prix acceptés (bleu) et rejetés (violet) du jour', 'Profils de volume'],
    dpoc: ['POC, VAH et VAL évolutifs', 'leur trajet pendant la journée', 'Profils de volume'],
    spk: ['Comptant contre perpétuels', 'niveaux clés pris sur un seul des deux marchés', 'Profils de volume'],
    tpoM: ['TPO du mois', 'passages rapides et extrêmes non réparés', 'TPO'],
    tpoW: ['TPO de la semaine', '', 'TPO'],
    tpoD: ['TPO du jour', '', 'TPO'],
    tpo4: ['TPO des séances de 4 heures', '', 'TPO'],
    tpo1: ['TPO des séances d\'1 heure', 'beaucoup de marques : en 5 ou 15 minutes', 'TPO'],
    vol: ['Volume', 'barres sous les bougies', 'Volume et delta'],
    delta: ['Delta perpétuel', 'acheteurs moins vendeurs agressifs de chaque bougie, marché à levier', 'Volume et delta'],
    dspot: ['Delta comptant', 'la même chose avec l\'argent réel, sans levier', 'Volume et delta'],
    cvd: ['CVD', 'le cumul du delta : qui mène, le comptant ou les perpétuels', 'Volume et delta'],
    sizes: ['Flux par taille d\'ordre', 'petits ordres (particuliers), moyens et gros (institutions)', 'Volume et delta'],
    oi: ['Intérêt ouvert', 'total des positions à levier ouvertes', 'Dérivés'],
    fund: ['Funding', 'ce que les acheteurs à levier paient aux vendeurs (ou l\'inverse)', 'Dérivés'],
    liq: ['Liquidations', 'positions fermées de force : shorts en haut, longs en bas', 'Dérivés'],
    heat: ['Heatmap du carnet', 'les gros ordres en attente, dans le temps', 'Carnet et gros ordres', true],
    walls: ['Murs d\'achat et de vente', 'les plus gros paquets d\'ordres en attente, à leur prix exact : vert, pour acheter ; rouge, pour vendre', 'Carnet et gros ordres'],
    dom: ['Carnet d\'ordres', 'à droite : ce qui attend à chaque prix, et ce qui s\'y est échangé (1 heure, 24 heures ou 7 jours selon l\'unité)', 'Carnet et gros ordres'],
    big: ['Gros ordres', 'bulles : vert, surtout des achats ; rouge, surtout des ventes', 'Carnet et gros ordres'],
    absorb: ['Absorptions', '▲ de grosses ventes encaissées à ce prix ; ▼ de gros achats', 'Carnet et gros ordres'],
    gex: ['Niveaux des options (gamma)', 'plafond, plancher, accélérateur, bascule : où les vendeurs d\'options pèsent sur le prix', 'Options', true],
    optc: ['Éventail des prix attendus', 'à droite du prix : jusqu\'où le Bitcoin peut aller, d\'après les options', 'Options', true],
    optb: ['Gros paris d\'options', 'losanges : vert, un gros pari à la hausse ; rouge, à la baisse', 'Options', true],
    optf: ['Flux d\'options', 'de quel côté penchent les paris de chaque bougie', 'Options', true],
    plan: ['Idées envoyées', 'entrée, stop et objectif des idées parties sur Telegram', 'Idées'],
  };
  // V69 : fenêtre « Indicateurs » : recherche, familles à gauche, modèles prêts à l'emploi ; les réglages apparaissent sous un indicateur allumé
  const CATS = ['Niveaux', 'VWAP', 'Profils de volume', 'TPO', 'Volume et delta', 'Dérivés', 'Carnet et gros ordres', 'Options', 'Idées'];
  // V61 : VWAP ancrés avec bandes : ancres proposées (celles de ton modèle TradingView cochées au départ)
  const YR = new Date().getUTCFullYear();
  const VB = [['W', 'semaine'], ['pW', 'semaine passée'], ['M', 'mois'], ['pM', 'mois passé'], ['Q', 'trimestre'], ['pQ', 'trimestre passé'], ['Y', 'année ' + YR], ['pY', String(YR - 1)], ['ppY', String(YR - 2)], ['pppY', String(YR - 3)]];   // V63 : les années écrites en chiffres, et une de plus
  const VB_DEF = ['W', 'pW', 'M', 'Q', 'pQ', 'Y', 'pY', 'ppY', 'pppY'];
  // V63 : une liste choisie avant la V63 reçoit l'année d'il y a trois ans en plus (une fois : dès qu'on coche ou décoche, la liste est la sienne)
  const vbKeys = s => Array.isArray(s.vbK) ? VB.map(v => v[0]).filter(k => s.vbK.includes(k) || (k === 'pppY' && !s.vbV)) : VB_DEF.slice();
  const OPTB = [100000, 250000, 500000, 1000000];                 // V71 : gros paris d'options : seuils proposés (dollars échangés)
  const VIEWS = {main: 'Graphique', blank: 'Vierge', heat: 'Heatmap'};
  const PRESET = {main: {zones: true, vwapk: true, vol: true, walls: true, plan: true}, blank: {}, heat: {heat: true, liqmap: false, walls: true, big: true, vol: true, plan: true},
    flow: {vwapk: true, vol: true, walls: true, big: true, absorb: true, plan: true, delta: true, cvd: true, oi: true}, volume: {vwapk: true, vol: true, sess: true, sessW: true, npoc: true, plan: true},
    liqs: {vol: true, pools: true, ppools: true, liqmap: true, oi: true, liq: true, plan: true}, opts: {vol: true, gex: true, optc: true, optb: true, optf: true, plan: true}};
  const MODELS = [['main', 'Conseillé', 'zones, VWAP, volume et idées'], ['flow', 'Order flow', 'murs, gros ordres, absorptions, delta, CVD'], ['volume', 'Volume', 'profils du jour et de la semaine, POC vierges'],
    ['liqs', 'Liquidations', 'poches, carte, intérêt ouvert'], ['opts', 'Options', 'niveaux, éventail, gros paris, flux'], ['blank', 'Graphique nu', 'tout retirer']];
  const OLD_MAIN = ['zones', 'sess', 'vwap', 'vol', 'plan'];           // réglage d'origine avant la V69 : remplacé par le nouveau (plus léger) s'il n'a jamais été changé
  const VIEW_TF = {heat: '5m'};                                   // unité de temps de départ d'une vue (ensuite : la dernière choisie dans cette vue)
  const MO_KEYS = ['sess', 'sessW', 'sessM', 'sessQ', 'sessPM', 'sessY', 'sessPY', 'sessA', 'nodes', 'dpoc', 'spk', 'npoc', 'tpoM', 'tpoW', 'tpoD', 'tpo4', 'tpo1', 'vwapk', 'vwap', 'vwapW', 'vwapM', 'vwapQ', 'vwapY', 'avwap', 'vwapb',
    'vol', 'heat', 'liqmap', 'oi', 'fund', 'delta', 'dspot', 'cvd', 'liq', 'sizes', 'walls', 'dom', 'big', 'absorb', 'gex', 'optc', 'optb', 'optf', 'zones'];
  const freshSet = view => ({els: {...PRESET[view]}, minGrade: 9, bigMin: 2, absorbMode: 'fortes', bigLabels: 'top', heatEx: EX.map(e => e[0]), tf: VIEW_TF[view] || null});

  // ---------- espaces par instrument ----------
  const st = () => LT.st;
  const MAX_TABS = 12;
  const userTab = id => typeof id === 'string' && /^u\d{1,4}$/.test(id) ? (st().utabs || []).find(u => u.id === id) || null : null;
  const isView = l => !!(VIEWS[l] || userTab(l));
  const viewName = v => VIEWS[v] || (userTab(v) || {}).name || 'Graphique';
  function wsOf(sym) {
    const S = st();
    S.ws = S.ws || {};
    if (!S.ws[sym]) S.ws[sym] = {layout: 'main', sets: {}};
    const w = S.ws[sym];
    if (/^u\d/.test(w.layout || '') && !userTab(w.layout)) w.layout = 'main';      // onglet personnel supprimé depuis
    if (BUILTIN && hiddenTabs().includes(w.layout)) w.layout = firstTab();             // V35.1 : onglet d'origine retiré de la barre
    Object.keys(VIEWS).forEach(v => { if (!w.sets[v] || typeof w.sets[v].els !== 'object') w.sets[v] = freshSet(v); });
    if (!w.v29) {                                     // V29 : la carte des liquidations apparaît (masquée) dans la légende de la vue Heatmap
      if (!('liqmap' in w.sets.heat.els)) w.sets.heat.els.liqmap = false;
      w.v29 = 1;
    }
    if (!w.v69) {                                     // V69 : vue Graphique allégée, seulement si ses éléments étaient encore ceux d'origine
      const e = w.sets.main.els, ks = Object.keys(e);
      if (ks.length === OLD_MAIN.length && OLD_MAIN.every(k => e[k] === true)) w.sets.main.els = {...PRESET.main};
      w.v69 = 1;
    }
    if (!w.v72) {                                     // V72 : murs d'achat et de vente ; VWAP importants là où une VWAP était affichée
      ['main', 'heat'].forEach(v => { if (!('walls' in w.sets[v].els)) w.sets[v].els.walls = true; });
      Object.keys(VIEWS).forEach(v => vwap72(w.sets[v].els)); w.v72 = 1;
    }
    return w;
  }
  const heatSyms = () => (st().cfg && st().cfg.heatmapSymbols) || ['BTCUSDT'];
  const isBtc = sym => /^BTC/.test(sym || '');
  const viewOf = layout => isView(layout) ? layout : 'main';
  function curSet() { const S = st(), u = userTab(S.layout); if (u) return migrate72(migrate55(u.set)); return migrate72(migrate55(wsOf(S.symbol || (S.cfg && S.cfg.symbols[0]) || 'BTCUSDT').sets[viewOf(S.layout)])); }
  // V55 : une vue qui avait des fenêtres sous le graphique passe une fois à la disposition « comme TradingView » : delta perpétuel, delta
  // comptant, CVD dans sa propre fenêtre, intérêt ouvert, liquidations, hauteurs égales. Le funding et le flux par taille restent dans la
  // légende, masqués (un clic sur l'œil les remet). Les autres vues ne changent pas.
  function migrate55(s) {
    if (!s || s.v55) return s;
    s.v55 = 1;
    const e = s.els || (s.els = {});
    if (!['oi', 'delta', 'fund', 'sizes'].some(k => e[k] === true)) return s;
    const cvd = cvdOf(s);
    Object.assign(e, {delta: true, dspot: true, cvd: true, oi: true, liq: true});
    if (e.fund === true) e.fund = false;
    if (e.sizes === true) e.sizes = false;
    s.cvdMode = cvd === 'off' ? 'both' : cvd;
    s.paneOrder = ['delta', 'dspot', 'cvd', 'oi', 'liq'];
    ['paneH', 'paneMin', 'paneRead', 'deltaBars'].forEach(k => delete s[k]);
    return s;
  }
  // V72 : une vue qui montrait déjà le carnet, les gros ordres ou les absorptions reçoit une fois les murs d'achat et de vente ; une vue qui
  // montrait des VWAP reçoit « VWAP importants », et les anciennes restent dans la légende, masquées (un clic sur l'œil les remet)
  function migrate72(s) {
    if (s && !s.v72) { s.v72 = 1; if (!('walls' in s.els) && ['dom', 'big', 'absorb'].some(k => s.els[k] === true)) s.els.walls = true; vwap72(s.els); }
    return s;
  }
  const OLD_VWAP = ['vwap', 'vwapW', 'vwapM', 'vwapY', 'vwapb'];
  function vwap72(e) { if (!e || 'vwapk' in e || !OLD_VWAP.some(k => e[k] === true)) return; e.vwapk = true; OLD_VWAP.forEach(k => { if (e[k] === true) e[k] = false; }); }
  const allowed = k => !(EL[k] && EL[k][3]) || (k === 'heat' ? heatSyms().includes(st().symbol) : isBtc(st().symbol));
  // éléments du jeu courant -> anciens réglages lus par le dessin (panels.js)
  const cvdOf = s => ['off', 'perp', 'spot', 'both'].includes(s.cvdMode) ? s.cvdMode : s.deltaCvd === false ? 'off' : 'perp';   // V37 (avant : deltaCvd oui / non)
  const PROF_KEYS = ['sess', 'sessW', 'sessM', 'sessQ', 'sessPM', 'sessY', 'sessPY', 'sessA'];
  const vpDeltaOf = s => ['side', 'in', 'off'].includes(s.vpDelta) ? s.vpDelta : 'side';       // V50 : colonne delta en face de chaque profil
  const vpMktOf = s => ['perp', 'spot', 'both'].includes(s.vpMkt) ? s.vpMkt : 'perp';            // V67 : profils du perpétuel, du comptant ou des deux
  const vpCountOf = s => s.vpCount === 'usd' ? 'usd' : 'rel';                                   // V70 : profil de tout l'historique : activité relative ou dollars
  function apply() {
    const S = st(), s = curSet(), on = k => s.els[k] === true && allowed(k);
    S.pools = on('pools'); S.ppools = on('ppools'); S.planOn = on('plan'); S.mode = 'ess';
    MO_KEYS.forEach(k => { S.mainOpts[k] = on(k); });
    const cvd = cvdOf(s);
    Object.assign(S.mainOpts, {bigMin: s.bigMin, absorbMode: s.absorbMode, bigLabels: s.bigLabels, deltaCvd: cvd !== 'off', cvdMode: cvd === 'off' ? 'both' : cvd,   // V55 : le CVD a sa fenêtre
      cvdReset: ['D', 'W', 'M'].includes(s.cvdReset) ? s.cvdReset : 'all', deltaUnit: s.deltaUnit === 'usd' ? 'usd' : 'coin',
      oiMode: s.oiMode === 'chg' ? 'chg' : 'candles', oiColor: s.oiColor === 'pos' ? 'pos' : 'dir', fundMode: ['an', 'cum'].includes(s.fundMode) ? s.fundMode : '8h',   // V55 : vert / rouge par défaut
      gexScope: ['week', 'front'].includes(s.gexScope) ? s.gexScope : 'all', gexSrc: ['deribit', 'conv'].includes(s.gexSrc) ? s.gexSrc : 'all', gexLevels: s.gexLevels === 'all' ? 'all' : 'ess',
      gexZones: s.gexZones === 'on', gexBars: s.gexBars === 'split' ? 'split' : 'net', optMode: ['cum', 'cumD'].includes(s.optMode) ? s.optMode : 'bars', optbMin: OPTB.includes(s.optbMin) ? s.optbMin : 250000,      // V71
      sizeMkt: ['spot', 'perp'].includes(s.sizeMkt) ? s.sizeMkt : 'both', sizeGroups: s.sizeGroups === '5' ? '5' : '3',
      sizeReset: ['D', 'W', 'M'].includes(s.sizeReset) ? s.sizeReset : 'all', sizeScale: s.sizeScale === 'shared' ? 'shared' : 'own',
      vpDelta: vpDeltaOf(s), vpMkt: vpMktOf(s), vpCount: vpCountOf(s), deltaBars: true, deltaThr: s.deltaThr === true,
      heatContrast: ['fort', 'normal', 'doux'].includes(s.heatContrast) ? s.heatContrast : 'fort', heatScale: s.heatScale === 'col' ? 'col' : 'img',   // V57
      vwapSel: s.vwapSel === 'all' ? 'all' : 'top', vbK: vbKeys(s), vbMult: ['0', '2'].includes(s.vbMult) ? s.vbMult : '1', vbFill: ['none', 'mid'].includes(s.vbFill) ? s.vbFill : 'pale'});   // V61
    S.minGrade = s.minGrade; S.heatEx = s.heatEx;
  }
  function changed(reset) {
    apply(); LT.savePrefs(); LT.syncAllTools(); LT.refreshAll(); LT.updatePlan();
    if (typeof MTF !== 'undefined') MTF.redraw();
    LT.pollFlow();
    if (reset) LT.panels().forEach(p => p.kind === 'main' && p.resetView());
    renderLegend(); if (chooser && !chooser.hidden) fillChooser();
    pollHeat(true);
  }
  function setEl(k, val) {                            // true : visible ; false : masqué (gardé dans la légende) ; null : retiré
    const s = curSet();
    if (val == null) delete s.els[k]; else s.els[k] = !!val;
    changed([...PROF_KEYS, 'dom'].includes(k));
  }
  // ---------- V53 : fenêtres sous le graphique ----------
  const PANE_KEYS = ['delta', 'dspot', 'cvd', 'oi', 'liq', 'fund', 'optf', 'szs', 'szp'];          // V55 : l'ordre d'origine, comme TradingView
  const PANE_EL = ['delta', 'dspot', 'cvd', 'oi', 'liq', 'fund', 'optf', 'sizes'];                // éléments qui sont des fenêtres sous le graphique
  const PANE_NAMES = {delta: 'Delta perpétuel', dspot: 'Delta comptant', cvd: 'CVD', oi: 'Intérêt ouvert', liq: 'Liquidations', fund: 'Funding', optf: 'Flux d\'options',
    szs: 'Flux par taille d\'ordre · spot', szp: 'Flux par taille d\'ordre · perpétuel'};
  const PANE_SUB = {delta: 'barres du perpétuel Binance, couleur selon la force', dspot: 'barres du comptant Binance', cvd: 'cumul du delta : perpétuel, comptant ou les deux',
    oi: 'en bougies ou en variation', liq: 'shorts liquidés en haut, longs liquidés en bas', fund: '% par 8 h, par an ou cumulé', optf: 'paris à la hausse moins paris à la baisse, en dollars',
    szs: 'petits, moyens et gros ordres du spot Binance', szp: 'petits, moyens et gros ordres du perpétuel Binance'};
  function paneCfg() {
    const s = curSet(), obj = (x, ok) => Object.fromEntries(Object.entries(x && typeof x === 'object' ? x : {}).filter(([k, v]) => PANE_KEYS.includes(k) && ok(v)));
    return {order: Array.isArray(s.paneOrder) ? s.paneOrder.filter((k, i, a) => PANE_KEYS.includes(k) && a.indexOf(k) === i) : [],
      h: obj(s.paneH, v => typeof v === 'number' && v > 0.02 && v < 0.8), min: obj(s.paneMin, v => v === true), read: obj(s.paneRead, v => [0, 1, 2].includes(v))};
  }
  function paneShown() {
    const s = curSet(), on = k => s.els[k] === true, m = ['spot', 'perp'].includes(s.sizeMkt) ? s.sizeMkt : 'both';
    return {delta: on('delta'), dspot: on('dspot'), cvd: on('cvd'), oi: on('oi'), liq: on('liq'), fund: on('fund'), optf: on('optf') && allowed('optf'), szs: on('sizes') && m !== 'perp', szp: on('sizes') && m !== 'spot'};
  }
  function setPane(k, on) {                           // le flux par taille est UN élément : ses deux fenêtres passent par « sizeMkt »
    const s = curSet();
    if (k === 'szs' || k === 'szp') {
      const cur = paneShown(); cur[k] = on;
      if (!cur.szs && !cur.szp) delete s.els.sizes;
      else { s.els.sizes = true; s.sizeMkt = cur.szs && cur.szp ? 'both' : cur.szs ? 'spot' : 'perp'; }
    } else if (on) s.els[k] = true; else delete s.els[k];
    changed(false);
  }
  const mainPanel = () => LT && LT.panels().find(p => p.kind === 'main');
  function relayout() { const p = mainPanel(); if (p && p.stack) { p.stack.layout(); p.sig = ''; } }
  function paneAct(k, a, val) {
    const s = curSet(), c = paneCfg();
    if (a === 'x') { setPane(k, false); return; }
    if (a === 'h') { s.paneH = {...c.h, ...val}; LT.savePrefs(); return; }
    if (a === 'resetH') { delete s.paneH; delete s.paneMin; LT.savePrefs(); relayout(); return; }
    if (a === 'resetAll') { ['paneH', 'paneMin', 'paneOrder', 'paneRead'].forEach(x => delete s[x]); }
    else if (a === 'min') { s.paneMin = {...c.min}; if (s.paneMin[k]) delete s.paneMin[k]; else s.paneMin[k] = true; }
    else if (a === 'read') { const r = c.read[k] == null ? 1 : c.read[k]; s.paneRead = {...c.read, [k]: (r + 2) % 3}; }      // V55 : 1 ligne (d'origine) → nom seul → 2 lignes
    else if (a === 'up' || a === 'down') {
      const p = mainPanel(), shown = p ? p.panes() : [], i = shown.indexOf(k), j = i + (a === 'up' ? -1 : 1);
      if (i < 0 || j < 0 || j >= shown.length) return;
      [shown[i], shown[j]] = [shown[j], shown[i]];
      s.paneOrder = shown.concat(c.order.filter(x => !shown.includes(x)));
    } else return;
    LT.savePrefs(); relayout();
  }
  function paneOpts(k) {                              // ⚙ d'une fenêtre : ses réglages, dans « Indicateurs »
    openChooser('on', k === 'szs' || k === 'szp' ? 'sizes' : k);
  }
  function preset(name) {
    const s = curSet();
    s.els = {...(PRESET[name] || {})};
    changed(true);
  }

  // ---------- légende dans le graphique ----------
  const EYE = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M1 8s2.6-4.5 7-4.5S15 8 15 8s-2.6 4.5-7 4.5S1 8 1 8z" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="8" cy="8" r="2" fill="currentColor"/></svg>';
  const EYE_OFF = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M1 8s2.6-4.5 7-4.5S15 8 15 8s-2.6 4.5-7 4.5S1 8 1 8z" fill="none" stroke="currentColor" stroke-width="1.3" opacity=".5"/><path d="M2.5 13.5l11-11" stroke="currentColor" stroke-width="1.4"/></svg>';
  function zoneStatus() {
    const d = st().data, s = curSet();
    if (!d || !d.zones) return '';
    const g = z => z.grade || 0, shown = d.zones.filter(z => g(z) >= s.minGrade).length, best = Math.max(0, ...d.zones.map(g));
    return shown ? `${shown} zone${shown > 1 ? 's' : ''}` : `aucune en ce moment · meilleure ${best}/14`;
  }
  const dayFmt = t => new Date(t).toLocaleDateString('fr-FR', {timeZone: 'Europe/Paris', day: '2-digit', month: '2-digit', year: '2-digit'});
  const minFmt = t => new Date(t).toLocaleString('fr-FR', {timeZone: 'Europe/Paris', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
  function heatStatus() {
    const H = st().bookHeat;
    if (!heatSyms().includes(st().symbol)) return 'BTC seulement';
    if (!H) return 'chargement…';
    if (H.off) return esc(H.why || 'désactivée');
    const lg = H.long || {}, a = lg.archive || {}, own = [H.since, lg.since].filter(Boolean);
    const txt = own.length ? `depuis le ${minFmt(Math.min(...own))}` : 'premières photos en cours';       // V69 : une date ; le détail des archives au survol
    const why = lg.archiveSince ? `Avant tes propres photos du carnet : archives publiques de Binance depuis le ${dayFmt(lg.archiveSince)}, montant en attente par tranches de 1 % du prix (perpétuel Binance seulement)`
      : a.running ? 'Archives de Binance : téléchargement en cours' : a.error ? 'Archives de Binance injoignables pour l\'instant' : 'Photos du carnet d\'ordres prises par ton terminal';
    return `<span title="${esc(why)}">${txt}</span>`;
  }
  function liqStatus() {
    const H = st().liqMap;
    if (!H) return 'chargement…';
    if (H.off || !H.ready) return esc(H.why || 'en préparation');
    const s = H.status || {}, out = ['estimée'];
    if (s.oiSince) out.push(`depuis le ${dayFmt(s.oiSince)}`);
    if (s.error) out.push('archives injoignables pour l\'instant');
    return out.join(' · ');
  }
  function legendItem(k, vis, s) {
    const [name] = EL[k], ok = allowed(k);
    let extra = '';
    if (k === 'zones') extra = `<label class="lg-sel" title="Note minimale pour qu'une zone soit dessinée">≥ <select data-lgrade>${[5, 6, 7, 8, 9, 10, 11, 12].map(v => `<option value="${v}"${v === s.minGrade ? ' selected' : ''}>${v}</option>`).join('')}</select>/14</label><span class="lg-st">${zoneStatus()}</span>`;
    else if (k === 'heat') extra = ok ? `${EX.map(([e, n]) => `<button class="lg-ex${s.heatEx.includes(e) ? ' on' : ''}" data-lex="${e}" title="Afficher ou retirer ${n}">${n}</button>`).join('')}${vis ? `<span class="lg-st">${heatStatus()}</span>` : ''}` : '<span class="lg-st">BTC seulement</span>';
    else if (k === 'liqmap') extra = vis ? `<span class="lg-st">${liqStatus()}</span>` : '';
    else if (!ok) extra = '<span class="lg-st">BTC seulement</span>';
    else if (k === 'gex' && vis) { const g = (st().data || {}).gex, r = g && !g.error && g.levels ? Panel.gexLines(g) : null; extra = `<span class="lg-st"${r ? ` title="${esc(r[1])}"` : ''}>${r ? `<i class="dot" style="background:${g.sign > 0 ? '#4386f7' : g.sign < 0 ? '#e76624' : '#7c879d'}"></i>${r[0]} · ${r[2]}` : g && g.error ? 'indisponible' : 'lecture…'}</span>`; }   // V69
    else if (k === 'optc' && vis) { const O = st().optc, q = O && O.cone && O.cone.find(c => c[0] - (O.t || 0) >= 0.9 * 864e5); extra = `<span class="lg-st" title="Zone claire : 8 chances sur 10. Zone marquée : 1 chance sur 2.">${q ? `en 24 h : ${LT.fmtP(Math.round(q[1]))} à ${LT.fmtP(Math.round(q[5]))}` : 'lecture…'}</span>`; }   // V71
    else if (['walls', 'dom', 'big', 'absorb'].includes(k) && vis) extra = `<span class="lg-st">${Carnet.status(k)}</span>`;                                  // V72
    else if ((k === 'vwapk' || Object.values(Vwaps.SOLO).includes(k)) && vis) extra = `<span class="lg-st">${Vwaps.status(k)}</span>`;
    else if (k === 'optb' && vis) extra = `<span class="lg-st">≥ ${LT.fmtUsdShort(OPTB.includes(s.optbMin) ? s.optbMin : 250000)} $</span>`;
    return `<div class="lg-item${vis ? '' : ' off'}${ok ? '' : ' na'}" data-lk="${k}"><span class="lg-name">${esc(name)}</span>${extra}` +
      `<span class="lg-act"><button class="lg-eye" data-leye="${k}" title="${vis ? 'Masquer' : 'Afficher'}">${vis ? EYE : EYE_OFF}</button><button class="lg-x" data-lx="${k}" title="Retirer du graphique">✕</button></span></div>`;
  }
  // V69 : comme sur TradingView : paire, unité de temps, prix de la bougie (panels.js, ohlc), puis la liste des indicateurs, dont les boutons
  // (masquer, retirer) n'apparaissent qu'au survol
  function renderLegend() {
    if (!LT) return;
    const p = LT.panels().find(x => x.kind === 'main'); if (!p) return;
    const el = p.host.querySelector('.legend'); if (!el) return;
    const s = curSet(), keys = Object.keys(EL).filter(k => k in s.els && !PANE_EL.includes(k)), view = viewOf(st().layout);   // V55 : les fenêtres ont leur propre tête
    if (legendMin === null) legendMin = window.innerWidth < 700;           // replié d'office sur un petit écran
    const n = keys.length;
    el.innerHTML = `<div class="lg-head"><b>${esc((st().symbol || '').replace('USDT', ''))} / USDT</b><span class="lg-tf">${esc((LT.TF_LABEL || {})[st().tf] || st().tf)}</span><span class="lg-src">Binance</span><span class="lg-ohlc"></span></div>` +
      (n ? '' : `<div class="lg-empty">${view === 'blank' || userTab(view) ? 'Graphique vierge : ' : 'Aucun indicateur : '}<button type="button" class="lk" data-elbtn>ajouter un indicateur</button></div>`) +
      (n && !legendMin ? keys.map(k => legendItem(k, s.els[k] === true, s)).join('') : '') +
      (n ? `<button class="lg-fold" data-lfold title="${legendMin ? 'Déplier la liste des indicateurs' : 'Replier la liste des indicateurs'}">${legendMin ? `▾ ${n} indicateur${n > 1 ? 's' : ''}` : '▴'}</button>` : '');
    el.hidden = false; p.lgO = null;
    if (!el.dataset.wired) {
      el.dataset.wired = '1';
      el.addEventListener('click', e => {
        const eye = e.target.closest('[data-leye]'), x = e.target.closest('[data-lx]'), ex = e.target.closest('[data-lex]');
        if (e.target.closest('[data-lfold]')) { legendMin = !legendMin; renderLegend(); }
        else if (eye) { const k = eye.dataset.leye; setEl(k, !(curSet().els[k] === true)); }
        else if (x) setEl(x.dataset.lx, null);
        else if (ex) { const s = curSet(), e2 = ex.dataset.lex; s.heatEx = s.heatEx.includes(e2) ? s.heatEx.filter(v => v !== e2) : [...s.heatEx, e2]; changed(false); }
      });
      el.addEventListener('change', e => { if (e.target.matches('[data-lgrade]')) { curSet().minGrade = +e.target.value; changed(false); } });
    }
    const vn = p.host.querySelector('.viewname'); if (vn) vn.textContent = viewName(view);
    const cnt = document.querySelector('#indBtn .cnt'); if (cnt) { const all = Object.keys(EL).filter(k => s.els[k] === true && allowed(k)).length; cnt.textContent = all || ''; }
  }

  // V72 : l'état des murs, du carnet et des VWAP dans la légende, sans la redessiner
  function restate(keys, say) {
    const p = LT.panels().find(x => x.kind === 'main');
    if (p) keys.forEach(k => p.host.querySelectorAll(`.legend [data-lk=${k}] .lg-st`).forEach(e => { const h = say(k); if (e.said !== h) { e.said = h; e.innerHTML = h; } }));
  }
  const flowStatus = () => restate(['walls', 'dom', 'big'], Carnet.status), vwapStatus = () => restate(['vwapk', ...Object.values(Vwaps.SOLO)], Vwaps.status);

  // ---------- fenêtre « Indicateurs » ----------
  function optsHtml(k, s) {
    if (k === 'zones') return `<select class="mini" data-copt="minGrade" title="Note minimale (sur 14) pour qu'une zone soit dessinée">${[5, 6, 7, 8, 9, 10, 11, 12].map(v => `<option value="${v}"${v === s.minGrade ? ' selected' : ''}>≥ ${v}/14</option>`).join('')}</select>`;
    if (k === 'big') return `<select class="mini" data-copt="bigMin" title="Taille minimale d'une bulle">${Panel.bigSteps(st().symbol).map((v, i) => `<option value="${i}"${i === s.bigMin ? ' selected' : ''}>≥ ${LT.fmtUsdShort(v)} $</option>`).join('')}</select>`;
    const sel = (key, title, opts, cur) => `<select class="mini" data-copt="${key}" title="${esc(title)}">${opts.map(([v, n]) => `<option value="${v}"${v === cur ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
    const unit = esc((st().symbol || '').replace('USDT', '')) || 'coin';
    if (k === 'oi') return '<span class="ddopts">' +
      sel('oiMode', 'Bougies de l\'intérêt ouvert, ou sa variation pendant chaque bougie (en barres)', [['candles', 'bougies'], ['chg', 'variation']], s.oiMode === 'chg' ? 'chg' : 'candles') +
      sel('oiColor', 'Couleur selon qui ouvre et qui ferme (prix et intérêt ouvert ensemble), ou simplement hausse / baisse', [['dir', 'hausse / baisse'], ['pos', 'qui ouvre / ferme']], s.oiColor === 'pos' ? 'pos' : 'dir') + '</span>';
    const uSel = () => sel('deltaUnit', 'Delta en coin, ou en dollars (exact : volume acheteur en dollars de Binance). Vaut pour le delta perpétuel, le delta comptant et le CVD.', [['coin', `en ${unit}`], ['usd', 'en dollars']], s.deltaUnit === 'usd' ? 'usd' : 'coin');
    if (k === 'delta') return '<span class="ddopts">' + uSel() +
      sel('deltaThr', 'Lignes « fort » (2 fois la normale) et « très fort » (4 fois) qui suivent la normale des 100 dernières bougies', [['0', 'sans seuils'], ['1', 'seuils fort / très fort']], s.deltaThr === true ? '1' : '0') + '</span>';
    if (k === 'dspot') return '<span class="ddopts">' + uSel() + '</span>';
    if (k === 'heat') return '<span class="ddopts">' +                   // V57 : lisibilité de la heatmap du carnet
      sel('heatContrast', 'Contraste fort : seuls les gros murs ressortent (le fond du carnet est caché) ; normal ; doux : tout le carnet est visible, comme avant', [['fort', 'contraste fort'], ['normal', 'contraste normal'], ['doux', 'contraste doux']], ['normal', 'doux'].includes(s.heatContrast) ? s.heatContrast : 'fort') +
      sel('heatScale', 'Toute l\'image : chaque mur se compare au plus gros mur affiché ; chaque instant : chaque colonne se compare à son propre carnet, un mur ressort même quand le carnet entier est mince', [['img', 'échelle de toute l\'image'], ['col', 'échelle de chaque instant']], s.heatScale === 'col' ? 'col' : 'img') + '</span>';
    if (k === 'cvd') return '<span class="ddopts">' + uSel() +
      sel('cvdMode', 'CVD (cumul du delta) : celui du perpétuel, celui du comptant Binance, ou les deux pour voir qui mène le mouvement', [['both', 'perpétuel + comptant'], ['perp', 'perpétuel'], ['spot', 'comptant']], cvdOf(s) === 'off' ? 'both' : cvdOf(s)) +
      sel('cvdReset', 'Le CVD repart de zéro au début de chaque jour, semaine ou mois (UTC), ou cumule tout le graphique', [['all', 'cumul du graphique'], ['D', 'CVD du jour'], ['W', 'CVD de la semaine'], ['M', 'CVD du mois']], ['D', 'W', 'M'].includes(s.cvdReset) ? s.cvdReset : 'all') + '</span>';
    if (k === 'fund') return sel('fundMode', 'Taux par période de 8 heures, ramené à une année, ou cumulé depuis le début du graphique (ce qu\'un acheteur a réellement payé)',
      [['8h', '% par 8 h'], ['an', '% par an'], ['cum', 'cumulé']], ['an', 'cum'].includes(s.fundMode) ? s.fundMode : '8h');
    if (k === 'sizes') return '<span class="ddopts">' +
      sel('sizeMkt', 'Marché : spot, perpétuel, ou les deux (une fenêtre chacun)', [['both', 'spot et perpétuel'], ['spot', 'spot'], ['perp', 'perpétuel']], ['spot', 'perp'].includes(s.sizeMkt) ? s.sizeMkt : 'both') +
      sel('sizeGroups', '3 groupes (petits ordres de moins de 10 000 $, moyens de 10 000 à 100 000 $, gros de plus de 100 000 $) ou les 5 tailles d\'Aggr', [['3', 'petits, moyens, gros'], ['5', '5 tailles d\'ordre']], s.sizeGroups === '5' ? '5' : '3') +
      sel('sizeReset', 'Le cumul repart de zéro au début de chaque jour, semaine ou mois (UTC), ou cumule tout le graphique', [['all', 'cumul du graphique'], ['D', 'cumul du jour'], ['W', 'cumul de la semaine'], ['M', 'cumul du mois']], ['D', 'W', 'M'].includes(s.sizeReset) ? s.sizeReset : 'all') +
      sel('sizeScale', 'Chaque courbe sur sa propre échelle (on compare les formes : qui achète, qui vend), ou toutes sur la même (on compare les montants)', [['own', 'une échelle par courbe'], ['shared', 'même échelle']], s.sizeScale === 'shared' ? 'shared' : 'own') + '</span>';
    if (k === 'gex') return '<span class="ddopts">' +
      sel('gexScope', 'Options prises en compte : toutes les échéances (niveaux de fond), les 7 prochains jours, ou seulement la prochaine échéance (niveaux du jour)',
        [['all', 'toutes les échéances'], ['week', '7 prochains jours'], ['front', 'prochaine échéance']], ['week', 'front'].includes(s.gexScope) ? s.gexScope : 'all') +
      sel('gexSrc', 'Positions mesurées : le terminal a lu tous les échanges de chaque option sur Deribit et compté de quel côté était le pressé. Convention : le calcul le plus répandu, qui suppose le sens des positions.', [['all', 'positions mesurées (conseillé)'], ['conv', 'convention, trois bourses'], ['deribit', 'convention, Deribit seul']], ['deribit', 'conv'].includes(s.gexSrc) ? s.gexSrc : 'all') +
      sel('gexLevels', 'Niveaux essentiels (plafond, plancher, bascule, palier principal, mouvement attendu), ou aussi le max pain et les autres paliers', [['ess', 'niveaux essentiels'], ['all', 'tous les niveaux']], s.gexLevels === 'all' ? 'all' : 'ess') +
      sel('gexZones', 'Une fine bande au bord droit du graphique : bleue là où les options freinent le prix, orange là où elles l\'accélèrent', [['off', 'sans bande'], ['on', 'bande à droite']], s.gexZones === 'on' ? 'on' : 'off') +
      sel('gexBars', 'Barres au bord gauche : l\'effet net à chaque prix, ou les options d\'achat et de vente séparées', [['net', 'effet net'], ['split', 'achat et vente séparés']], s.gexBars === 'split' ? 'split' : 'net') +
      '<a class="ddlink" href="/docs/guide_gamma.pdf" target="_blank" rel="noopener">Les options en images (guide PDF) →</a></span>';
    if (k === 'optf') return sel('optMode', 'Paris de chaque bougie, ou leur somme : depuis le début du graphique, ou depuis minuit (UTC)', [['bars', 'par bougie'], ['cum', 'cumulé'], ['cumD', 'cumulé du jour']], ['cum', 'cumD'].includes(s.optMode) ? s.optMode : 'bars');      // V71
    if (k === 'optb') return sel('optbMin', 'Montant minimal échangé pour ces options (la prime)', OPTB.map(v => [String(v), `≥ ${LT.fmtUsdShort(v)} $`]), String(OPTB.includes(s.optbMin) ? s.optbMin : 250000));
    if (PROF_KEYS.includes(k)) return '<span class="ddopts">' + sel('vpMkt', 'Marché des profils (V67) : perpétuel Binance, comptant Binance (mêmes outils : POC, VAH, VAL, nœuds, POC évolutifs et vierges, delta par prix), ou les deux (le profil du comptant en contour ambre sur celui du perpétuel). Le réglage vaut pour tous les profils de ce graphique ; « tout l\'historique » reste au perpétuel.',
      [['perp', 'perpétuel'], ['spot', 'comptant'], ['both', 'perpétuel + comptant']], vpMktOf(s)) + sel('vpDelta', 'Delta à chaque prix (acheteurs agressifs moins vendeurs agressifs) : dans une colonne en face du profil (à droite : les acheteurs dominent, à gauche : les vendeurs), en bout de barre du profil (comme avant), ou sans delta. Le réglage vaut pour tous les profils de ce graphique.',
      [['side', 'delta en face du profil'], ['in', 'delta en bout de barre'], ['off', 'sans delta']], vpDeltaOf(s)) +
      (k === 'sessA' ? sel('vpCount', 'Comment compter seize ans de volume. Activité relative : chaque jour est comparé au volume habituel de son époque, sur la même bourse, et chaque année pèse autant. Dollars : les montants bruts, donc presque rien d\'avant 2020, quand les bourses étaient minuscules.',
        [['rel', 'chaque année pèse autant (conseillé)'], ['usd', 'dollars bruts']], vpCountOf(s)) : '') + '</span>';
    if (k === 'vwapk') return '<span class="ddopts">' + sel('vwapSel', 'Les plus importantes : cinq lignes au plus, celles qui ont deux étoiles ou trois. Toutes : du jour jusqu\'à l\'année passée.', [['top', 'les plus importantes'], ['all', 'toutes']], s.vwapSel === 'all' ? 'all' : 'top') + `<span class="ddnote">${esc(Vwaps.RULE)}</span></span>`;      // V72
    if (k === 'vwapb') { const on = vbKeys(s); return '<span class="ddopts ddvb">' +            // V61 : quelles ancres, quelle bande, quelle couleur
      VB.map(([key, n]) => `<label class="ddchk"><input type="checkbox" data-vbk="${key}"${on.includes(key) ? ' checked' : ''}>${esc(n)}</label>`).join('') + '<br>' +
      sel('vbMult', 'Largeur de la bande autour de chaque VWAP : ±1 écart-type (comme ton modèle), ±2, ou la ligne seule', [['1', 'bande ±1 écart-type'], ['2', 'bande ±2 écarts-types'], ['0', 'ligne seule']], ['0', '2'].includes(s.vbMult) ? s.vbMult : '1') +
      sel('vbFill', 'Couleur des bandes : pâle (les bougies restent bien visibles), moyenne, ou seulement les bords', [['pale', 'couleur pâle'], ['mid', 'couleur moyenne'], ['none', 'bords seuls']], ['none', 'mid'].includes(s.vbFill) ? s.vbFill : 'pale') + '</span>'; }
    if (k === 'avwap') {                                                // V69 : tes dates d'ancrage (avant : onglet VP)
      const V = st().vpd, A = V && V.anchors;
      if (!A) setTimeout(() => { if (!chooser.hidden && st().vpd) fillChooser(); }, 900);
      return '<span class="ddopts ddanc">' + (A || []).map((a, i) => `<span class="tg">${esc(String(a).split('-').reverse().join('/'))}<button type="button" data-anrm="${i}" title="Retirer cette ancre" aria-label="Retirer">×</button></span>`).join('') +
        `<label class="ddchk">Ancrer au <input type="date" data-anadd min="2019-09-08" max="${new Date().toISOString().slice(0, 10)}"></label><span class="ddnote">Pour ancrer d'un clic sur une bougie : outil « VWAP ancré », à gauche du graphique.</span></span>`;
    }
    if (k === 'absorb') return `<select class="mini" data-copt="absorbMode"><option value="fortes"${s.absorbMode === 'fortes' ? ' selected' : ''}>les plus fortes</option><option value="toutes"${s.absorbMode === 'toutes' ? ' selected' : ''}>toutes</option></select>`;
    return '';
  }
  function planList() {
    const S = st(), sym = S.symbol;
    const trades = ((S.sig && S.sig.desk && S.sig.desk.trades) || []).filter(t => t.symbol === sym && t.mode !== 'alerte').slice(0, 8);
    if (!trades.length) return `<div class="ddnote">Aucune idée envoyée sur ${esc(String(sym || '').replace('USDT', ''))} pour l'instant.</div>`;
    const OPEN = ['pending', 'active', 'tp1'];
    const hidden = trades.filter(t => S.planHide.includes(t.id)).length;
    return trades.map(t => `<label class="sub"><input type="checkbox" data-ptog="${esc(t.id)}"${LT.planVisible(t) ? ' checked' : ''}><span class="${t.side === 'long' ? 'up' : 'dn'}">${t.side === 'long' ? 'Achat' : 'Vente'} du ${esc(LT.parisAt(t.created))}` +
      `<small>${OPEN.includes(t.status) ? 'en cours' : 'terminée'} · entrée ${esc(LT.fmtP(t.entry))}, stop ${esc(LT.fmtP(t.stop))}${t.hedgeOf ? ' · couverture' : ''}</small></span></label>`).join('') +
      (hidden ? `<button class="mini" data-pall="reset">Réafficher ${hidden > 1 ? `les ${hidden} idées masquées` : 'l\'idée masquée'}</button>` : '');
  }
  let chCat = 'all', chQ = '';
  const fold = t => String(t || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  function rowHtml(k, s) {
    const ok = allowed(k), [name, sub] = EL[k], on = k in s.els;
    return `<div class="ch-r${on ? ' on' : ''}${ok ? '' : ' na'}" data-row="${k}"><label><span class="ch-t"><b>${esc(name)}</b>${PANE_EL.includes(k) ? '<em>fenêtre</em>' : ''}${ok ? '' : '<em>BTC seulement</em>'}${sub ? `<small>${esc(sub)}</small>` : ''}</span>` +
      `<input type="checkbox" class="sw" data-chel="${k}"${on ? ' checked' : ''}${ok ? '' : ' disabled'} aria-label="${esc(name)}"></label>${on && ok ? optsHtml(k, s) : ''}${k === 'plan' && on ? `<div class="ddplans">${planList()}</div>` : ''}</div>`;
  }
  function listHtml() {
    const s = curSet(), all = Object.keys(EL), q = fold(chQ).trim();
    let html = '';
    if (q) {
      const ks = all.filter(k => fold(EL[k].slice(0, 3).join(' ')).includes(q));
      html = ks.length ? ks.map(k => rowHtml(k, s)).join('') : `<div class="ch-e">Rien ne correspond à « ${esc(chQ)} ».</div>`;
    } else if (chCat === 'on') {
      const ks = all.filter(k => k in s.els);
      html = (ks.length ? ks.map(k => rowHtml(k, s)).join('') : '<div class="ch-e">Le graphique est nu. Choisis une famille à gauche, ou un modèle.</div>') +
        (ks.some(k => PANE_EL.includes(k)) ? '<div class="ch-e"><button type="button" class="mini" data-wreset>Remettre les fenêtres dans l\'ordre et aux hauteurs d\'origine</button></div>' : '');
    } else html = CATS.filter(c => chCat === 'all' || c === chCat).map(c => `<h4>${esc(c)}</h4>` + all.filter(k => EL[k][2] === c).map(k => rowHtml(k, s)).join('')).join('');
    return html;
  }
  function fillChooser() {
    const s = curSet(), n = Object.keys(EL).filter(k => k in s.els).length, view = viewOf(st().layout), ae = document.activeElement, typing = ae && ae.matches && ae.matches('.chooser [data-chq]');
    const top = chooser.querySelector('.ch-l') ? chooser.querySelector('.ch-l').scrollTop : 0;
    const nav = (k, t, c) => `<button type="button" data-cat="${esc(k)}" class="${!chQ && chCat === k ? 'on' : ''}">${esc(t)}${c ? `<i>${c}</i>` : ''}</button>`;
    chooser.innerHTML = `<div class="ch-h"><b>Indicateurs</b><input type="search" data-chq placeholder="Rechercher : VWAP, liquidations, delta…" value="${esc(chQ)}" autocomplete="off" spellcheck="false"><button type="button" class="ch-x" data-chx title="Fermer (Échap)">✕</button></div>` +
      '<div class="ch-b"><nav class="ch-n">' + nav('on', 'Sur le graphique', n) + nav('all', 'Tous') + '<span>Familles</span>' + CATS.map(c => nav(c, c, Object.keys(EL).filter(k => EL[k][2] === c && k in s.els).length)).join('') +
      '<span>Modèles</span>' + MODELS.filter(m => m[0] !== 'opts' || isBtc(st().symbol)).map(([k, t, d]) => `<button type="button" data-preset="${view === 'heat' && k === 'main' ? 'heat' : k}" title="Remplacer les indicateurs de cette vue : ${esc(d)}">${esc(t)}<small>${esc(d)}</small></button>`).join('') + '</nav>' +
      `<div class="ch-l">${listHtml()}</div></div>`;
    chooser.querySelector('.ch-l').scrollTop = top;
    if (typing) { const i = chooser.querySelector('[data-chq]'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  }
  function placeChooser() { /* V69 : fenêtre centrée par la feuille de style */ }
  function closeChooser() { if (chooser) { chooser.hidden = true; if (veil) veil.hidden = true; } if (chooserBtn) chooserBtn.classList.remove('open'); }
  function openChooser(cat, row) {
    if (cat) chCat = cat;
    chQ = ''; chooserBtn = document.getElementById('indBtn');
    chooser.hidden = false; veil.hidden = false; if (chooserBtn) chooserBtn.classList.add('open');
    fillChooser();
    const r = row && chooser.querySelector(`[data-row="${row}"]`);
    if (r) { r.scrollIntoView({block: 'center'}); r.classList.add('flash'); setTimeout(() => r.classList.remove('flash'), 1400); }
    else if (window.innerWidth > 900) chooser.querySelector('[data-chq]').focus();
  }
  function toggleChooser() { if (chooser.hidden) openChooser(Object.keys(curSet().els).length ? null : 'all'); else closeChooser(); }
  function wireChooser() {
    veil = document.createElement('div'); veil.className = 'ch-veil'; veil.hidden = true; document.body.appendChild(veil);
    chooser = document.createElement('div');
    chooser.className = 'chooser'; chooser.hidden = true; chooser.setAttribute('role', 'dialog'); chooser.setAttribute('aria-label', 'Indicateurs du graphique');
    document.body.appendChild(chooser);
    chooser.addEventListener('change', e => {
      const t = e.target, s = curSet();
      if (t.dataset.vbk) { const cur = vbKeys(s); s.vbK = t.checked ? [...cur, t.dataset.vbk] : cur.filter(x => x !== t.dataset.vbk); s.vbV = 2; changed(); return; }   // V61 ; V63 : vbV
      if (t.dataset.chel) { if (t.checked) s.els[t.dataset.chel] = true; else delete s.els[t.dataset.chel]; changed([...PROF_KEYS, 'dom'].includes(t.dataset.chel)); }
      else if (t.dataset.copt) { s[t.dataset.copt] = ['vpMkt', 'absorbMode', 'fundMode', 'oiMode', 'oiColor', 'deltaUnit', 'cvdMode', 'cvdReset', 'gexScope', 'gexSrc', 'gexLevels', 'gexZones', 'gexBars', 'optMode', 'sizeMkt', 'sizeGroups', 'sizeReset', 'sizeScale', 'vpDelta', 'heatContrast', 'heatScale', 'vpCount', 'vbMult', 'vbFill', 'vwapSel'].includes(t.dataset.copt) ? t.value : ['deltaCvd', 'deltaBars', 'deltaThr'].includes(t.dataset.copt) ? t.value === '1' : +t.value; changed(t.dataset.copt === 'vpDelta' || t.dataset.copt === 'vpMkt'); }
      else if (t.dataset.ptog != null) { LT.togglePlan(t.dataset.ptog); fillChooser(); }
      else if (t.dataset.anadd != null) { const V = st().vpd; if (V && t.value) LT.saveVP(V.specs, [...V.anchors, t.value]).then(fillChooser); }
    });
    chooser.addEventListener('input', e => { if (e.target.matches('[data-chq]')) { chQ = e.target.value; fillChooser(); } });
    chooser.addEventListener('click', e => {
      const pr = e.target.closest('[data-preset]'), cat = e.target.closest('[data-cat]');
      if (e.target.closest('[data-chx]')) closeChooser();
      else if (e.target.closest('[data-wreset]')) { paneAct(null, 'resetAll'); fillChooser(); }
      else if (cat) { chCat = cat.dataset.cat; chQ = ''; fillChooser(); chooser.querySelector('.ch-l').scrollTop = 0; }
      else if (pr) { chCat = 'on'; chQ = ''; preset(pr.dataset.preset); fillChooser(); }
      else if (e.target.closest('[data-pall]')) { LT.planReset(); fillChooser(); }
      else if (e.target.closest('[data-anrm]')) { const V = st().vpd, i = +e.target.closest('[data-anrm]').dataset.anrm; if (V) LT.saveVP(V.specs, V.anchors.filter((a, j) => j !== i)).then(fillChooser); }
      else if (e.target.closest('.ddlink')) closeChooser();
    });
    veil.addEventListener('mousedown', closeChooser);
    document.addEventListener('click', e => { if (e.target.closest('[data-elbtn]') && !e.target.closest('.pwin')) toggleChooser(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !chooser.hidden) { e.stopPropagation(); closeChooser(); } });
  }

  // ---------- paires (barre du haut) ----------
  // V69 : une pastille par paire dans la barre du haut : nom, prix en direct, variation sur 24 h
  const base = s => s.replace('USDT', '');
  function renderTabs() {
    const S = st(), box = document.getElementById('instTabs');
    if (!box || !S.cfg) return;
    const ov = {}; ((S.ov && S.ov.symbols) || []).forEach(x => { ov[x.symbol] = x; });
    document.querySelectorAll('#layouts [data-layout]').forEach(b => { const no = !tabOk(b.dataset.layout); if (b.hidden !== no) b.hidden = no; });   // les vues possibles suivent la paire, dès le démarrage
    const key = S.cfg.symbols.join();
    if (box.dataset.key !== key) {
      box.dataset.key = key;
      box.innerHTML = S.cfg.symbols.map(s => `<button type="button" data-inst="${esc(s)}" title="Voir ${esc(base(s))}"><span class="pn">${esc(base(s))}</span><span class="pp"></span><span class="pc"></span></button>`).join('');
    }
    box.querySelectorAll('[data-inst]').forEach(b => {
      const s = b.dataset.inst, cur = s === S.symbol;
      b.classList.toggle('on', cur);
      tabText(b, cur && S.data && S.data.symbol === s ? LT.livePrice(S.data) : (ov[s] || {}).price, LT.change24(s));
    });
  }
  function tabText(b, px, ch) {
    const t = px ? LT.fmtP(px) : '', s = ch >= 0.005 ? 'up' : ch <= -0.005 ? 'dn' : '', c = ch == null ? '' : (s === 'up' ? '+' : s ? '−' : '') + LT.num(Math.abs(ch), 2) + ' %', pp = b.children[1], pc = b.children[2];
    if (pp.textContent !== t) pp.textContent = t;
    if (pc.textContent !== c) { pc.textContent = c; pc.className = 'pc ' + s; }
  }
  // V70 : à chaque transaction, la pastille de la paire affichée : son prix et sa variation bougent ensemble
  function tickTab(px) { const b = document.querySelector('#instTabs button.on'); if (b && b.dataset.inst === st().symbol) tabText(b, px, LT.change24(st().symbol)); }
  // V69 : changer de paire garde la vue et l'unité de temps affichées (comme TradingView) ; les vues réservées au BTC repassent au graphique
  function setTab(tab) {
    const S = st();
    if (!S.cfg || !S.cfg.symbols.includes(tab)) return;
    if (S.page === 'desk' && tab === S.symbol && S.layout !== 'pair') return;
    rememberTf(S.tf);
    const lost = S.layout === 'heat' && !heatSyms().includes(tab), back = lost && wsOf(S.symbol).sets.main.tf;
    if (S.layout === 'pair' || (S.layout === 'gex' && !isBtc(tab)) || lost) S.layout = 'main';
    if (back) S.tf = back;                             // les 5 minutes de la Heatmap ne suivent pas sur le graphique de l'autre paire
    S.instTab = tab;
    const w = wsOf(tab); w.layout = S.layout;
    if (isView(S.layout)) { const u = userTab(S.layout), set = u ? u.set : w.sets[viewOf(S.layout)]; if (set) set.tf = S.tf; }
    if (tab !== S.symbol) LT.switchSymbol(tab); else { apply(); LT.applyLayout(); }
    if (back) LT.setTf(back);                          // le bouton de l'unité de temps suit
    renderBar(); renderTabs();
  }
  function onLayout(layout) {                         // une vue choisie dans la barre : retenue pour l'instrument, avec son unité de temps
    const S = st();
    if (S.symbol) wsOf(S.symbol).layout = layout;
    apply();
    const tf = viewTf();
    if (tf && tf !== S.tf) LT.setTf(tf);
  }
  function rememberTf(tf) {
    const S = st(); if (isView(S.layout)) { curSet().tf = tf; return; }
    if (S.layout === 'pair' && S.symbol) { const w = wsOf(S.symbol); if (tf === w.sets.main.tf) delete w.pairTf; else w.pairTf = tf; }     // V72 : « BTC + SOL » garde la sienne (avant : 1 heure à chaque ouverture)
  }
  // unité de temps de la vue en cours : la sienne ; à défaut, celle du graphique
  const viewTf = () => { const S = st(); return (S.layout === 'pair' && S.symbol && wsOf(S.symbol).pairTf) || curSet().tf; };

  // ---------- V35 : les vues de la barre du graphique, celles d'origine et les tiennes ----------
  // V35.1 : toutes se déplacent (glisser-déposer, clic droit, ou menu « ＋ ») et se retirent ; une vue d'origine retirée se remet depuis le
  // menu « ＋ » ; l'ordre et les vues retirées sont gardés avec les réglages.
  let BUILTIN = null;                                  // vues d'origine, lues dans la page au démarrage : [{id, name, title}]
  const builtin = id => (BUILTIN || []).find(x => x.id === id) || null;
  const heatOk = () => heatSyms().includes(st().symbol);
  const tabOk = id => id === 'heat' ? heatOk() : id === 'gex' ? isBtc(st().symbol) : id === 'pair' ? !st().cfg || st().cfg.symbols.length >= 2 : true;   // V69 : une vue sans données pour la paire n'est pas proposée
  // V69 : une seule fois : « Vierge » (si elle est vide) et « Grille » sont rangées derrière « ＋ » ; elles se remettent de là
  function tidy69() {
    const S = st();
    if (S.nav === 69) return;
    S.nav = 69;
    const used = Object.values(S.ws || {}).some(w => w && w.sets && w.sets.blank && Object.keys(w.sets.blank.els || {}).length), hide = [...(used ? [] : ['blank']), '3'];
    S.tabHide = [...new Set([...(S.tabHide || []), ...hide])];
    Object.values(S.ws || {}).forEach(w => { if (w && (w.layout === 'quant' || S.tabHide.includes(w.layout))) w.layout = 'main'; });
    if (S.layout === 'quant' || S.tabHide.includes(S.layout)) S.layout = 'main';
  }
  const hiddenTabs = () => (st().tabHide || []).filter(id => builtin(id));
  function tabOrder() {                               // ordre de la barre : l'ordre gardé, puis ce qui manque (nouvelles vues à la fin)
    const S = st(), ids = [...(BUILTIN || []).map(x => x.id), ...(S.utabs || []).map(u => u.id)];
    const out = (S.tabOrder || []).filter((id, i, arr) => ids.includes(id) && arr.indexOf(id) === i);
    ids.forEach(id => { if (!out.includes(id)) out.push(id); });
    S.tabOrder = out;
    return out;
  }
  const shownTabs = () => { const hid = hiddenTabs(); return tabOrder().filter(id => !hid.includes(id) && tabOk(id)); };
  const firstTab = () => shownTabs()[0] || 'main';
  const tabName = id => (userTab(id) || {}).name || (builtin(id) || {}).name || id;
  function renderBar() {
    const box = document.getElementById('layouts'); if (!box || !LT || !BUILTIN) return;
    const S = st(), hid = hiddenTabs(), tabs = S.utabs || [];
    box.innerHTML = '';
    tabOrder().forEach(id => {
      if (hid.includes(id)) return;
      const u = userTab(id), bi = builtin(id), b = document.createElement('button');
      b.dataset.layout = id; b.draggable = true;
      b.className = (u ? 'utab' : 'btab') + (S.layout === id ? ' on' : '');
      b.title = (u ? `${u.name} : ton graphique · double-clic : renommer` : bi.title) + ' · clic droit : déplacer ou retirer';
      b.innerHTML = `<span class="uname">${esc(u ? u.name : bi.name)}</span>` + (u ? `<span class="uact" data-uren="${id}" title="Renommer">✎</span>` : '') +
        `<span class="uact" data-udel="${id}" title="${u ? 'Supprimer cette vue' : 'Retirer cette vue de la barre (elle se remet avec « ＋ »)'}">✕</span>`;
      if (!tabOk(id)) b.hidden = true;
      box.appendChild(b);
    });
    const add = document.createElement('button');
    add.className = 'uadd'; add.dataset.uadd = '1'; add.textContent = '＋';
    add.title = 'Ajouter une vue, remettre une vue retirée, ranger la barre';
    box.appendChild(add);
    if (tabs.length >= MAX_TABS) add.title += ` · ${MAX_TABS} vues personnelles au plus`;
  }
  const renderUserTabs = renderBar;
  function addTab(copy) {
    const S = st(), tabs = S.utabs = S.utabs || [];
    if (tabs.length >= MAX_TABS) return null;
    let n = 1; while (tabs.some(u => u.id === 'u' + n)) n++;
    let k = tabs.length + 1; while (tabs.some(u => u.name === `Mon graphique ${k}`)) k++;
    const src = copy && isView(S.layout) ? curSet() : null;
    const set = src ? JSON.parse(JSON.stringify(src)) : freshSet('blank');
    set.tf = S.tf;
    const u = {id: 'u' + n, name: src ? `${viewName(viewOf(S.layout))} (copie)`.slice(0, 24) : `Mon graphique ${k}`, set};
    tabs.push(u);
    openTab(u.id);
    if (!src) setTimeout(() => {                       // graphique vierge : le menu des éléments s'ouvre tout de suite
      if (chooser.hidden) openChooser('all');
    }, 250);
    return u;
  }
  function openTab(id) {
    const S = st();
    if (S.page !== 'desk') location.hash = '#/desk';
    rememberTf(S.tf);
    S.layout = id; onLayout(id); renderBar(); LT.applyLayout();
  }
  function renameTab(id, name) {
    const u = userTab(id); if (!u) return;
    const v = String(name == null ? '' : name).replace(/\s+/g, ' ').trim().slice(0, 24);
    if (!v) return;
    u.name = v; renderBar(); renderLegend(); LT.applyLayout();
  }
  function leave(id) {                                // la vue ouverte disparaît : on passe à la première de la barre
    const S = st();
    Object.values(S.ws || {}).forEach(w => { if (w && w.layout === id) w.layout = firstTab(); });
    if (S.layout === id) openTab(firstTab()); else { renderBar(); LT.applyLayout(); }
  }
  function deleteTab(id) {
    const S = st(), u = userTab(id);
    if (!u) return hideTab(id);
    S.utabs = S.utabs.filter(x => x !== u);
    S.tabOrder = tabOrder().filter(x => x !== id);
    leave(id);
    return true;
  }
  function hideTab(id) {                              // vue d'origine : retirée de la barre, remise depuis « ＋ »
    const S = st();
    if (!builtin(id) || hiddenTabs().includes(id)) return false;
    if (shownTabs().filter(x => x !== id).length < 1) { window.alert('Garde au moins une vue dans la barre.'); return false; }
    S.tabHide = [...hiddenTabs(), id];
    leave(id);
    return true;
  }
  function restoreTab(id) {
    const S = st();
    S.tabHide = hiddenTabs().filter(x => x !== id);
    openTab(id);
  }
  function moveTab(id, to, after) {                   // to : une autre vue (avant elle, ou après si after), ou -1 / +1 (voisin visible)
    const order = tabOrder().filter(x => x !== id), vis = shownTabs();
    if (to === -1 || to === 1) {
      const i = vis.indexOf(id), t = vis[i + to];
      if (i < 0 || !t) return false;
      after = to === 1; to = t;
    } else if (to === 'first' || to === 'last') { after = to === 'last'; to = to === 'first' ? vis[0] : vis[vis.length - 1]; }
    if (!to || to === id) return false;
    const j = order.indexOf(to); if (j < 0) return false;
    order.splice(after ? j + 1 : j, 0, id);
    st().tabOrder = order;
    renderBar(); LT.applyLayout();
    return true;
  }
  function resetBar() { const S = st(); S.tabOrder = []; S.tabHide = []; renderBar(); LT.applyLayout(); }
  let pop = null, popFor = null;
  function closeAddMenu() { if (pop) pop.hidden = true; popFor = null; }
  function showPop(html, x, y, key) {
    if (!pop) {
      pop = document.createElement('div'); pop.className = 'ddp umenu'; pop.hidden = true;
      document.body.appendChild(pop);
      pop.addEventListener('click', e => {
        const b = e.target.closest('button'); if (!b || b.disabled) return;
        const d = b.dataset, keep = d.tm === 'left' || d.tm === 'right';
        if (d.unew) { closeAddMenu(); addTab(d.unew === 'copy'); }
        else if (d.urest) { closeAddMenu(); restoreTab(d.urest); }
        else if (d.ureset != null) { closeAddMenu(); resetBar(); }
        else if (d.tm) {
          const id = d.tid;
          if (!keep) closeAddMenu();
          if (d.tm === 'open') openTab(id);
          else if (d.tm === 'left' || d.tm === 'right') { moveTab(id, d.tm === 'left' ? -1 : 1); if (popFor === 'add') fillAdd(); }
          else if (d.tm === 'first' || d.tm === 'last') moveTab(id, d.tm);
          else if (d.tm === 'ren') { const u = userTab(id); if (u) renameTab(id, window.prompt('Nom de la vue (24 caractères au plus) :', u.name)); }
          else if (d.tm === 'del') askDelete(id);
        }
      });
      document.addEventListener('mousedown', e => { if (pop && !pop.hidden && !pop.contains(e.target) && !e.target.closest('[data-uadd]')) closeAddMenu(); });
      document.addEventListener('keydown', e => { if (e.key === 'Escape') closeAddMenu(); });
      window.addEventListener('resize', closeAddMenu);
    }
    pop.innerHTML = html; pop.hidden = false; popFor = key;
    pop.style.maxHeight = Math.max(200, window.innerHeight - y - 12) + 'px';
    pop.style.top = y + 'px';
    pop.style.left = Math.max(6, Math.min(x, window.innerWidth - pop.offsetWidth - 6)) + 'px';
  }
  function askDelete(id) {
    const u = userTab(id);
    if (u) { if (window.confirm(`Supprimer la vue « ${u.name} » et ses éléments ?`)) deleteTab(id); }
    else hideTab(id);
  }
  function addHtml() {
    const S = st(), canCopy = isView(S.layout), full = (S.utabs || []).length >= MAX_TABS, hid = hiddenTabs(), vis = shownTabs();
    return '<div class="ddh">Nouvelle vue</div>' +
      `<button class="mini" data-unew="blank"${full ? ' disabled' : ''}>Graphique vierge<small>${full ? `${MAX_TABS} vues personnelles au plus : supprimes-en une` : 'rien de dessiné : tu ajoutes tes indicateurs'}</small></button>` +
      (canCopy ? `<button class="mini" data-unew="copy"${full ? ' disabled' : ''}>Copie de « ${esc(viewName(viewOf(S.layout)))} »<small>les mêmes indicateurs, que tu modifies ensuite</small></button>` : '') +
      (hid.length ? '<div class="ddh">Vues retirées</div>' + hid.map(id => `<button class="mini" data-urest="${id}">Remettre « ${esc(tabName(id))} »</button>`).join('') : '') +
      '<div class="ddh">Ranger la barre</div><div class="uorder">' + vis.map((id, i) =>
        `<div class="urow"><span>${esc(tabName(id))}</span><button class="mini" data-tm="left" data-tid="${id}" title="Vers la gauche"${i ? '' : ' disabled'}>◀</button>` +
        `<button class="mini" data-tm="right" data-tid="${id}" title="Vers la droite"${i < vis.length - 1 ? '' : ' disabled'}>▶</button>` +
        `<button class="mini" data-tm="del" data-tid="${id}" title="${userTab(id) ? 'Supprimer' : 'Retirer de la barre'}"${vis.length > 1 ? '' : ' disabled'}>✕</button></div>`).join('') + '</div>' +
      '<button class="mini" data-ureset title="Toutes les vues d\'origine, dans leur ordre d\'origine (tes vues restent, à la fin)">Remettre la barre d\'origine</button>' +
      '<div class="ddnote">Tu peux aussi glisser une vue pour la déplacer, ou faire un clic droit dessus.</div>';
  }
  let addBtn = null;
  function fillAdd() { if (pop && !pop.hidden && popFor === 'add' && addBtn) { const r = addBtn.getBoundingClientRect(); showPop(addHtml(), r.left, r.bottom + 4, 'add'); } }
  function showAddMenu(btn) {
    if (pop && !pop.hidden && popFor === 'add') { closeAddMenu(); return; }
    addBtn = btn;
    const r = btn.getBoundingClientRect();
    showPop(addHtml(), r.left, r.bottom + 4, 'add');
  }
  function showTabMenu(id, x, y) {
    const vis = shownTabs(), i = vis.indexOf(id), u = userTab(id), nm = esc(tabName(id));
    const btn = (tm, label, off) => `<button class="mini" data-tm="${tm}" data-tid="${id}"${off ? ' disabled' : ''}>${label}</button>`;
    showPop(`<div class="ddh">Vue « ${nm} »</div>` + btn('open', 'Ouvrir', st().layout === id) +
      btn('left', 'Déplacer à gauche', i <= 0) + btn('right', 'Déplacer à droite', i < 0 || i >= vis.length - 1) +
      btn('first', 'Mettre en premier', i <= 0) + btn('last', 'Mettre en dernier', i < 0 || i >= vis.length - 1) +
      (u ? btn('ren', 'Renommer') : '') + btn('del', u ? 'Supprimer cette vue' : 'Retirer de la barre', vis.length <= 1) +
      (u ? '' : '<div class="ddnote">Une vue retirée se remet avec le « ＋ ».</div>'), x, y, 'tab');
  }
  function wireUserTabs() {
    const box = document.getElementById('layouts'); if (!box) return;
    BUILTIN = [...box.querySelectorAll('button[data-layout]')].map(b => ({id: b.dataset.layout, name: b.textContent.trim(), title: b.title}));
    box.addEventListener('click', e => {                // avant le clic de vue de app.js : ✎, ✕ et ＋ ne changent pas de vue
      const ren = e.target.closest('[data-uren]'), del = e.target.closest('[data-udel]'), add = e.target.closest('[data-uadd]');
      if (!ren && !del && !add) return;
      e.stopPropagation(); e.preventDefault();
      if (add) { showAddMenu(add); return; }
      if (ren) { const u = userTab(ren.dataset.uren); if (u) renameTab(u.id, window.prompt('Nom de la vue (24 caractères au plus) :', u.name)); return; }
      askDelete(del.dataset.udel);
    }, true);
    box.addEventListener('dblclick', e => {
      const b = e.target.closest('.utab'); const u = b && userTab(b.dataset.layout);
      if (u) renameTab(u.id, window.prompt('Nom de la vue (24 caractères au plus) :', u.name));
    });
    box.addEventListener('contextmenu', e => {
      const b = e.target.closest('button[data-layout]'); if (!b) return;
      e.preventDefault(); showTabMenu(b.dataset.layout, e.clientX, e.clientY + 4);
    });
    // glisser-déposer : la vue se pose avant ou après celle qu'elle survole (moitié gauche / moitié droite)
    let drag = null;
    const clear = () => box.querySelectorAll('.dropl,.dropr,.dragging').forEach(x => x.classList.remove('dropl', 'dropr', 'dragging'));
    const side = (b, e) => { const r = b.getBoundingClientRect(); return e.clientX > r.left + r.width / 2; };
    box.addEventListener('dragstart', e => {
      const b = e.target.closest && e.target.closest('button[data-layout]'); if (!b) return;
      drag = b.dataset.layout; b.classList.add('dragging');
      try { e.dataTransfer.setData('text/plain', drag); e.dataTransfer.effectAllowed = 'move'; } catch (err) { /* rien */ }
    });
    box.addEventListener('dragover', e => {
      const b = e.target.closest('button[data-layout]'); if (!drag || !b || b.dataset.layout === drag) return;
      e.preventDefault();
      box.querySelectorAll('.dropl,.dropr').forEach(x => x.classList.remove('dropl', 'dropr'));
      b.classList.add(side(b, e) ? 'dropr' : 'dropl');
    });
    box.addEventListener('drop', e => {
      const b = e.target.closest('button[data-layout]'); if (!drag || !b) return;
      e.preventDefault();
      const id = drag; drag = null; clear();
      if (b.dataset.layout !== id) moveTab(id, b.dataset.layout, side(b, e));
    });
    box.addEventListener('dragend', () => { drag = null; clear(); });
  }

  // ---------- couches sous les bougies : heatmap du carnet et carte des liquidations ----------
  // une palette par couche : carnet = bleu nuit, bleu, cyan, jaune, orange, rouge (comme les écrans de carnet) ; liquidations = violet,
  // bleu, vert d'eau, vert, jaune (comme les cartes de liquidation des sites spécialisés)
  const cmapOf = stops => {
    const out = new Uint8ClampedArray(256 * 4);
    for (let q = 0; q < 256; q++) {
      let a = stops[0], b = stops[stops.length - 1];
      for (let i = 0; i < stops.length - 1; i++) if (q >= stops[i][0] && q <= stops[i + 1][0]) { a = stops[i]; b = stops[i + 1]; break; }
      const f = b[0] === a[0] ? 0 : (q - a[0]) / (b[0] - a[0]);
      for (let c = 0; c < 3; c++) out[q * 4 + c] = Math.round(a[1][c] + (b[1][c] - a[1][c]) * f);
      out[q * 4 + 3] = q === 0 ? 0 : Math.round(255 * (a[1][3] + (b[1][3] - a[1][3]) * f));
    }
    return out;
  };
  // V57 : heatmap du carnet plus lisible. L'octet reçu vaut 255 × racine(montant ÷ 99e centile de l'image) : on revient au montant relatif
  // f = (octet ÷ 255)², on cache le fond (sous un seuil), puis une palette sombre → bleu → cyan → jaune → orange → BLANC pour les plus gros
  // murs (avant : une racine carrée et une palette où une case à 6 % d'un mur était déjà bien bleue : tout le carnet se colorait).
  // Contraste : fort (seuls les murs ressortent), normal, doux (tout le carnet visible). Échelle : toute l'image, ou chaque instant (chaque
  // colonne comparée à son propre carnet : un mur ressort même quand le carnet entier est mince, par exemple la nuit).
  const HEAT_PAL = [[0, [28, 40, 110], 0.28], [0.18, [30, 80, 200], 0.55], [0.38, [20, 160, 235], 0.74], [0.55, [0, 225, 215], 0.85],
    [0.7, [250, 230, 60], 0.93], [0.85, [255, 135, 0], 0.98], [1, [255, 255, 255], 1]];
  const HEAT_CT = {fort: [0.1, 0.8], normal: [0.035, 0.65], doux: [0, 0.5]};       // [seuil sous lequel la case est transparente, courbe]
  function heatLut(contrast) {
    const [t0, gm] = HEAT_CT[contrast] || HEAT_CT.fort, out = new Uint8ClampedArray(256 * 4);
    for (let q = 1; q < 256; q++) {
      const f = (q / 255) ** 2;
      if (f < t0) continue;                                                       // fond : transparent
      const x = Math.pow(t0 >= 1 ? 1 : (f - t0) / (1 - t0), gm);
      let a = HEAT_PAL[0], b = HEAT_PAL[HEAT_PAL.length - 1];
      for (let i = 0; i < HEAT_PAL.length - 1; i++) if (x >= HEAT_PAL[i][0] && x <= HEAT_PAL[i + 1][0]) { a = HEAT_PAL[i]; b = HEAT_PAL[i + 1]; break; }
      const k = b[0] === a[0] ? 0 : (x - a[0]) / (b[0] - a[0]);
      for (let c = 0; c < 3; c++) out[q * 4 + c] = Math.round(a[1][c] + (b[1][c] - a[1][c]) * k);
      out[q * 4 + 3] = Math.round(255 * (a[2] + (b[2] - a[2]) * k));
    }
    return out;
  }
  const CMAP = heatLut('fort');
  const CMAP_LIQ = cmapOf([[0, [68, 1, 84, 0]], [13, [72, 20, 110, 0.4]], [70, [59, 82, 139, 0.6]], [130, [33, 145, 140, 0.75]], [190, [94, 201, 98, 0.88]], [255, [253, 231, 37, 0.97]]]);
  // V72 : colonnes d'archives (par tranches de 1 % du prix) : un voile bleu, jamais les couleurs des murs, sur leur propre échelle
  function softLut(bytes, n, m, soft) {
    let top = 0;
    for (let i = 0; i < n; i++) if (soft[i] === '1') for (let j = 0; j < m; j++) top = Math.max(top, bytes[j * n + i]);
    return q => q && top ? Math.round(255 * 0.3 * Math.pow(q / top, 2)) : 0;
  }
  function heatImage(h, cmap, scale) {
    const bytes = Uint8Array.from(atob(h.data), c => c.charCodeAt(0)), n = h.cols, m = h.rows, soft = h.soft || '', veil = soft.includes('1') ? softLut(bytes, n, m, soft) : null;
    const cv = document.createElement('canvas'); cv.width = n; cv.height = m;
    const cx = cv.getContext('2d'), img = cx.createImageData(n, m);
    let show = bytes;
    if (scale === 'col') {                            // V57 : chaque colonne comparée à son propre carnet (99e centile de ses cases)
      show = new Uint8Array(bytes.length);
      for (let i = 0; i < n; i++) {
        const col = [];
        for (let j = 0; j < m; j++) { const q = bytes[j * n + i]; if (q) col.push(q); }
        if (!col.length) continue;
        col.sort((a, b) => a - b);
        const ref = (col[Math.min(col.length - 1, Math.floor(col.length * 0.99))] / 255) ** 2 || 1;
        for (let j = 0; j < m; j++) { const q = bytes[j * n + i]; if (q) show[j * n + i] = Math.max(1, Math.min(255, Math.round(255 * Math.sqrt(Math.min(1, (q / 255) ** 2 / ref))))); }
      }
    }
    for (let j = 0; j < m; j++) for (let i = 0; i < n; i++) {
      const q = show[j * n + i], o = ((m - 1 - j) * n + i) * 4;
      if (veil && soft[i] === '1') { img.data[o] = 74; img.data[o + 1] = 116; img.data[o + 2] = 196; img.data[o + 3] = veil(bytes[j * n + i]); continue; }
      img.data[o] = cmap[q * 4]; img.data[o + 1] = cmap[q * 4 + 1]; img.data[o + 2] = cmap[q * 4 + 2]; img.data[o + 3] = cmap[q * 4 + 3];
    }
    cx.putImageData(img, 0, 0);
    h.bytes = bytes; h.img = cv;
    return h;
  }
  // une couche : sa clé d'élément, où elle est rangée, son adresse, sa palette, son rythme de rafraîchissement (selon l'unité de temps)
  const LAYERS = [
    {el: 'heat', slot: 'bookHeat', cmap: () => heatLut(st().mainOpts.heatContrast), scale: () => st().mainOpts.heatScale,
      url: (sym, q) => `/api/heatmap?symbol=${sym}&${q}&ex=${encodeURIComponent((st().heatEx || []).join(','))}`,
      every: tf => ({'5m': 8000, '15m': 15000, '1h': 30000}[tf] || 60000), extra: () => [(st().heatEx || []).join(','), st().mainOpts.heatContrast, st().mainOpts.heatScale].join('|')},
    {el: 'liqmap', slot: 'liqMap', cmap: CMAP_LIQ, url: (sym, q) => `/api/liqmap?symbol=${sym}&${q}`, every: () => 60000, extra: () => ''},
  ];
  const layerState = {heat: {key: '', busy: ''}, liqmap: {key: '', busy: ''}};      // V72 : « busy » : la lecture en route ; celle d'une autre paire ou d'une autre unité de temps ne fait plus attendre
  function mainVisible() {
    const S = st();
    return S.page === 'desk' && LT.panels().some(p => p.kind === 'main' && p.visible());
  }
  function heatWanted() { return mainVisible() && LAYERS.some(l => st().mainOpts[l.el]); }
  function heatQuery() {
    try { return heatQuery0(); } catch (e) { return null; }
  }
  function heatQuery0() {
    const S = st(), p = LT.panels().find(x => x.kind === 'main'), d = S.data;
    if (!p || !d || !d.candles || !d.candles.length) return null;
    const ts = p.chart.timeScale(), r = ts.getVisibleLogicalRange(), cs = d.candles, n = cs.length, per = LT.TF_SEC[S.tf] || 3600;
    if (!r) return null;
    const i0 = Math.max(0, Math.min(n - 1, Math.floor(r.from)));
    const t0 = (cs[i0][0] + (r.from < 0 ? r.from * per : 0)) * 1000;
    const t1 = Math.min(LT.serverNow(), (r.to >= n - 1 ? cs[n - 1][0] + (r.to - (n - 1) + 1) * per : cs[Math.max(0, Math.ceil(r.to))][0]) * 1000);
    const h = p.body.clientHeight, w = (p.plotWidth ? p.plotWidth() : ts.width()) || p.body.clientWidth;   // V56.1 : échelle du temps masquée possible
    const hi = p.series.coordinateToPrice(0), lo = p.series.coordinateToPrice(Math.max(20, p.candleBottom ? p.candleBottom(h) : h - 28));
    if (hi == null || lo == null || !(t1 > t0)) return null;
    return {t0: Math.round(t0), t1: Math.round(t1), lo, hi, cols: Math.max(60, Math.min(600, Math.round(w / 2))), rows: Math.max(60, Math.min(400, Math.round(h / 2)))};   // V57 : image deux fois plus fine
  }
  async function pollLayer(L, q, force) {
    const S = st(), ls = layerState[L.el], sym = S.symbol, want = [sym, S.tf, L.extra()].join('|');
    if (!S.mainOpts[L.el] || ls.busy === want) return;
    const key = [sym, L.extra(), Math.round(q.t0 / 5000), Math.round(q.t1 / 5000), q.lo.toPrecision(6), q.hi.toPrecision(6), q.cols, q.rows].join('|');
    const cur = S[L.slot];
    if (!force && key === ls.key && cur && Date.now() - (cur.at || 0) < L.every(S.tf) - 500) return;
    ls.busy = want;
    try {
      const h = await LT.once('image ' + L.el, want, L.url(sym, `t0=${q.t0}&t1=${q.t1}&lo=${q.lo}&hi=${q.hi}&cols=${q.cols}&rows=${q.rows}`));
      if (sym !== S.symbol) return;
      ls.key = key;
      h.at = Date.now();
      S[L.slot] = h.ready && !h.empty && h.data ? heatImage(h, typeof L.cmap === 'function' ? L.cmap() : L.cmap, L.scale ? L.scale() : 'img') : h;
      S.version++;
      renderLegend();
    } catch (e) { /* le prochain passage reessaiera */ } finally { if (ls.busy === want) ls.busy = ''; }
  }
  // V30 : intérêt ouvert en bougies, delta et CVD (sous-fenêtres) ; V35 : funding : relus à chaque nouvelle bougie, et toutes les 30 secondes
  const indState = {key: '', busy: ''};
  // V72 : après un échec, la même lecture attend cinq secondes. Terminal fermé et page laissée ouverte, elle repartait à chaque image : cinquante fois par seconde
  const held = (x, want) => x.busy === want || (x.bad === want && Math.abs(Date.now() - x.badAt) < 5000);
  const missed = (x, want, e) => { if (!LT.quiet(e)) { x.bad = want; x.badAt = Date.now(); } };
  async function pollInd(force) {
    const S = st(), d = S.data;
    const O = S.mainOpts;
    if (!mainVisible() || !(O.oi || O.delta || O.fund || O.dspot || O.cvd || O.liq || O.optf) || !d || !d.candles || !d.candles.length) return;
    // V55 : comptant pour la fenêtre « Delta comptant » ou le CVD du comptant ; liquidations pour leur fenêtre (relues toutes les 15 secondes)
    const wSpot = () => !!O.dspot || (!!O.cvd && ['spot', 'both'].includes(O.cvdMode));
    const fund = !!O.fund, spot = wSpot(), liq = !!O.liq, opt = !!O.optf, want = [S.symbol, S.tf, fund, spot, liq, opt].join('|');
    if (held(indState, want)) return;
    const key = d.candles[d.candles.length - 1][0] + '|' + want;
    if (!force && key === indState.key && S.ind && Date.now() - (S.ind.at || 0) < (liq || opt ? 15000 : 30000)) return;
    indState.busy = want;
    try {
      const r = await LT.once('ind', want, `/api/indicators?symbol=${S.symbol}&tf=${S.tf}${fund ? '&fund=1' : ''}${spot ? '&spot=1' : ''}${liq ? '&liq=1' : ''}${opt ? '&opt=1' : ''}`);   // V71 : flux d'options ; V35 : funding ; V37 : spot ; V55 : liquidations
      if (r.symbol !== S.symbol || r.tf !== S.tf || fund !== !!O.fund || spot !== wSpot() || liq !== !!O.liq || opt !== !!O.optf) return;
      r.at = Date.now(); indState.key = key; S.ind = r; S.version++;
    } catch (e) { missed(indState, want, e); } finally { if (indState.busy === want) indState.busy = ''; }
  }
  // V39 : flux par taille d'ordre (adresse /api/sizeflow), toutes les 15 secondes au plus
  const sizeState = {key: '', busy: ''};
  async function pollSize(force) {
    const S = st(), d = S.data;
    const want = S.symbol + '|' + S.tf;
    if (!mainVisible() || !S.mainOpts.sizes || !d || !d.candles || !d.candles.length || held(sizeState, want)) return;
    const key = want + '|' + d.candles[d.candles.length - 1][0];
    if (!force && key === sizeState.key && S.size && Date.now() - (S.size.at || 0) < 15000) return;
    sizeState.busy = want;
    try {
      const r = await LT.once('sizes', want, `/api/sizeflow?symbol=${S.symbol}&tf=${S.tf}`);
      if (r.symbol !== S.symbol || r.tf !== S.tf) return;
      r.at = Date.now(); sizeState.key = key; S.size = r; S.version++;
    } catch (e) { missed(sizeState, want, e); } finally { if (sizeState.busy === want) sizeState.busy = ''; }
  }
  // V71 : éventail des prix attendus et gros paris (options du Bitcoin), une fois par minute quand l'un des deux est affiché
  const optState = {busy: false, at: 0};
  async function pollOpt() {
    const S = st(), O = S.mainOpts;
    if (!mainVisible() || !(O.optc || O.optb) || !isBtc(S.symbol) || optState.busy || Date.now() - optState.at < (S.optc && S.optc.cone && S.optc.cone.length ? 60000 : 5000)) return;
    optState.busy = true; optState.at = Date.now();
    try {
      const r = await LT.api('/api/options?part=graphe');
      if (r.ok) { S.optc = r.d; S.version++; renderLegend(); }
    } catch (e) { /* le prochain passage reessaiera */ } finally { optState.busy = false; }
  }
  async function pollHeat(force) {
    clearTimeout(heatTimer);
    heatTimer = setTimeout(() => pollHeat(false), 8000);
    pollInd(force); pollSize(force); pollOpt();
    if (!heatWanted()) return;
    const q = heatQuery();
    if (!q) return;
    LAYERS.forEach(L => pollLayer(L, q, force));
  }
  // appelé à chaque image : si la vue a bougé (défilement, zoom), nouvelle image une demi-seconde après
  let viewSig = '', viewT = 0;
  function tick() {
    try {                                             // jamais d'erreur ici : la boucle d'affichage du terminal s'arrêterait
      pollInd(false); pollSize(false); pollOpt();
      if (!heatWanted()) return;
      const q = heatQuery(); if (!q) return;
      const s = [Math.round(q.t0 / 60000), Math.round(q.t1 / 60000), q.lo.toPrecision(4), q.hi.toPrecision(4), q.cols, q.rows].join();
      if (s !== viewSig) { viewSig = s; viewT = Date.now(); }
      else if (viewT && Date.now() - viewT > 500) { viewT = 0; pollHeat(true); }
    } catch (e) { /* vue pas encore prête */ }
  }
  // bulle : montant en attente (carnet) et positions estimées à liquider (carte) sous le pointeur
  function cellAt(H, panel, x, y) {
    if (!H || !H.img || !H.bytes) return null;
    const price = panel.series.coordinateToPrice(y), tt = panel.chart.timeScale().coordinateToTime(x);
    if (price == null) return null;
    const j = Math.floor((price - H.lo) / H.rowsz), L = panel._L;
    let tms = tt != null ? tt * 1000 : null;
    if (tms == null && L) { const x1 = L.xr; tms = H.t1 - Math.max(0, x1 - x) / Math.max(1, x1) * (H.t1 - H.t0); }
    if (tms == null) return null;
    const i = Math.floor((tms - H.t0) / ((H.t1 - H.t0) / H.cols));
    if (j < 0 || j >= H.rows || i < 0 || i >= H.cols) return null;
    const q = H.bytes[j * H.cols + i];
    return q ? {q, lo: H.lo + j * H.rowsz, hi: H.lo + (j + 1) * H.rowsz, soft: !!H.soft && H.soft[i] === '1'} : null;
  }
  function heatTip(panel, x, y) {
    const S = st(), out = [];
    if (S.mainOpts.heat) {
      const c = cellAt(S.bookHeat, panel, x, y);
      if (c) out.push(`<b>${LT.usdFmt(S.bookHeat.ref * Math.pow(c.q / 255, 2))}</b> en attente entre ${LT.fmtP(c.lo)} et ${LT.fmtP(c.hi)}<div class="muted small">${c.soft ? 'archives de Binance : moyenne d\'une tranche de 1 % du prix, les murs ne s\'y voient pas' : `${c.q >= 255 ? 'au plus fort de l\'image (99e centile ou plus) · ' : ''}carnet : achats et ventes additionnés, bourses choisies`}</div>`);
    }
    if (S.mainOpts.liqmap) {
      const c = cellAt(S.liqMap, panel, x, y);
      if (c) {
        const H = S.liqMap, px = (c.lo + c.hi) / 2, amt = H.ref * Math.pow(c.q / 255, 1 / 0.85) * (H.real || 1), coins = H.usd ? amt / px : amt;   // V47 : la carte est en dollars ; V72 : ramenée à l'échelle des vraies liquidations
        out.push(`≈ <b>${LT.fmtQty(coins)} ${esc(H.unit || '')}</b> (${LT.usdFmt(coins * px)}) de positions à fermer de force entre ${LT.fmtP(c.lo)} et ${LT.fmtP(c.hi)}<div class="muted small">${c.q >= 255 ? 'au plus fort de l\'image · ' : ''}carte des liquidations : ordre de grandeur, calé sur les vraies liquidations</div>`);
      }
    }
    return out.length ? out.join('<div style="height:6px"></div>') : null;
  }

  function init(lt) {
    LT = lt;
    wireChooser(); wireUserTabs(); tidy69(); renderBar();
  }
  return {init, apply, curSet, wsOf, rememberTf, viewTf, isView, userTab, viewName, addTab, renameTab, deleteTab, hideTab, restoreTab, moveTab, resetBar, renderBar, renderUserTabs, firstTab, shownTabs, renderLegend, flowStatus, vwapStatus, toggleChooser, closeChooser, renderTabs, setTab, openTab, onLayout, pollHeat, tick, tickTab, heatTip, viewOf, VIEWS, EL, PRESET, freshSet,
    paneCfg, paneShown, setPane, paneAct, paneOpts, openChooser, setEl, MODELS, tidy69};
})();
