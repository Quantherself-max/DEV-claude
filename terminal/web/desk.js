// Desk (V28) : un espace par instrument (onglets BTC, SOL, et « BTC + SOL » pour les setups qui vont ensemble), et un graphique à
// ÉLÉMENTS : rien n'est dessiné sans avoir été choisi dans « ＋ Éléments » ; chaque élément choisi apparaît dans la légende en haut à
// gauche du graphique (œil : masquer, croix : retirer). Trois vues par instrument, chacune avec ses propres éléments : Graphique (épuré
// par défaut), Vierge (vide, à construire) et Heatmap (carnet d'ordres, BTC). Les confluences ne sont dessinées qu'à partir d'une note
// sur 14 (9 par défaut). La heatmap du carnet (/api/heatmap) et la carte des liquidations (/api/liqmap, V29) sont dessinées sous les
// bougies, sur tout le graphique : V29, mémoire longue (archives Binance avant le premier lancement) et 6 mois de liquidations estimées.
// V35 : TES ONGLETS : « ＋ » dans la barre du Desk ajoute un graphique vierge (ou une copie du graphique affiché), que tu nommes et
// construis avec « ＋ Éléments » ; il garde ses éléments et son unité de temps, les mêmes sur BTC et SOL. Élément « Funding » en barres.
// V37 : options de l'intérêt ouvert (bougies ou variation, couleur « qui ouvre / qui ferme »), du delta (coin ou dollars exacts, CVD perpétuel,
// spot ou les deux, remis à zéro chaque jour, semaine ou mois) et du funding (par 8 h, par an ou cumulé).
// V53 : les fenêtres sous le graphique (intérêt ouvert, delta et CVD, funding, flux par taille spot et perpétuel) s'ajoutent et se retirent
// avec « ▤ Fenêtres » ; chacune garde, dans le jeu d'éléments de la vue, son ordre, sa hauteur, sa lecture chiffrée et son état réduit.
const Desk = (() => {
  'use strict';
  let LT = null, chooser = null, chooserBtn = null, chooserMode = 'el', heatTimer = null, legendMin = null;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const EX = [['binance', 'Binance'], ['okx', 'OKX'], ['bybit', 'Bybit'], ['coinbase', 'Coinbase']];
  // catalogue : clé -> [nom, explication, famille, réservé au BTC]
  const EL = {
    zones: ['Confluences', 'zones où des niveaux de sources différentes se superposent, notées sur 14', 'Niveaux'],
    pools: ['Poches de liquidation', 'estimées par l\'intérêt ouvert', 'Niveaux'],
    liqmap: ['Carte des liquidations', 'estimée depuis décembre 2021 (début des archives d\'intérêt ouvert de Binance) : où des positions à levier seraient liquidées ; une ligne s\'éteint quand le prix la touche', 'Niveaux'],
    ppools: ['Plus hauts / plus bas', 'ordres d\'arrêt visibles dans le prix : veille, semaine, mois', 'Niveaux'],
    npoc: ['POC vierges', 'des jours et semaines passés, jamais retraversés', 'Niveaux'],
    sess: ['Profil du jour', 'volume par prix depuis 00 h UTC, POC, VAH, VAL', 'Profils de volume'],
    sessW: ['Profil de la semaine', 'depuis lundi 00 h UTC', 'Profils de volume'],
    sessM: ['Profil du mois', 'depuis le 1er à 00 h UTC', 'Profils de volume'],
    sessQ: ['Profil du trimestre', 'depuis le 1er jour du trimestre, 00 h UTC (bougies d\'une heure)', 'Profils de volume'],
    sessPM: ['Profil du mois précédent', 'le mois calendaire complet d\'avant', 'Profils de volume'],
    sessY: ['Profil de l\'année', 'depuis le 1er janvier, 00 h UTC (bougies d\'une heure)', 'Profils de volume'],
    sessPY: ['Profil de l\'année précédente', 'l\'année calendaire complète d\'avant', 'Profils de volume'],
    sessA: ['Profil de tout l\'historique', 'toutes les bougies d\'une heure chargées (depuis 2019 pour le BTC) : les grandes zones de valeur', 'Profils de volume'],
    nodes: ['Nœuds de volume', 'acceptation (HVN, bleu) et rejet (LVN, violet) du jour', 'Profils de volume'],
    dpoc: ['POC, VAH et VAL évolutifs', 'du jour, tels qu\'ils ont évolué pendant la séance', 'Profils de volume'],
    spk: ['Niveaux clés comptant / perpétuel', 'POC, VAH, VAL, nœuds et POC vierges pris sur un seul marché (ambre : le comptant seul, violet : les perpétuels seuls) et zones où le comptant pèse bien plus que d\'habitude ; périodes : les profils affichés, sinon jour et semaine', 'Profils de volume'],
    tpoM: ['TPO du mois', 'single prints et poor highs / lows non réparés', 'TPO'],
    tpoW: ['TPO de la semaine', 'tranches de 4 heures', 'TPO'],
    tpoD: ['TPO du jour', 'tranches de 30 minutes', 'TPO'],
    tpo4: ['TPO des séances de 4 heures', '', 'TPO'],
    tpo1: ['TPO des séances d\'1 heure', 'beaucoup de marques : en 5 ou 15 minutes', 'TPO'],
    vwap: ['VWAP du jour', 'et bandes à ±1 écart-type', 'VWAP'],
    vwapW: ['VWAP de la semaine', '', 'VWAP'],
    vwapM: ['VWAP du mois', '', 'VWAP'],
    vwapY: ['VWAP de l\'année', '', 'VWAP'],
    avwap: ['VWAP ancrés', 'début d\'année, mois précédent et tes ancres', 'VWAP'],
    vwapb: ['VWAP ancrés avec bandes', 'comme sur TradingView : semaine, semaine passée, mois, trimestre, trimestre passé et années, chacun avec sa bande à ±1 écart-type en couleur pâle (les bougies restent visibles)', 'VWAP'],
    vol: ['Volume', 'barres de volume sous les bougies', 'Volume et delta'],
    oi: ['Intérêt ouvert', 'en bougies ou en variation, sous le graphique (Binance, relevé toutes les 5 minutes et à l\'instant pour la bougie en cours) ; en option, la couleur dit qui ouvre et qui ferme ses positions', 'Dérivés'],
    fund: ['Funding', 'en barres sous le graphique : le financement payé entre acheteurs et vendeurs à levier (Binance, % par 8 heures, pondéré par la durée ; la dernière barre est l\'estimation en cours) ; au-dessus de 0, les acheteurs paient ; en option, par an ou cumulé', 'Dérivés'],
    delta: ['Delta perpétuel', 'en barres sous le graphique : acheteurs moins vendeurs agressifs de chaque bougie sur le perpétuel Binance, en coin ou en dollars exacts ; la couleur dit la force (pâle = faible, vive = forte, verte ou rouge = très forte)', 'Volume et delta'],
    dspot: ['Delta comptant', 'la même chose sur le marché comptant (spot) Binance : l\'argent réel, sans levier', 'Volume et delta'],
    cvd: ['CVD', 'dans sa propre fenêtre : le cumul du delta du perpétuel, du comptant, ou les deux (qui mène le mouvement), remis à zéro chaque jour, semaine ou mois au choix', 'Volume et delta'],
    liq: ['Liquidations', 'en barres sous le graphique : shorts liquidés vers le haut (achats forcés), longs liquidés vers le bas (ventes forcées) ; Binance pour chaque paire, plus Bybit et OKX pour le BTC ; enregistrées par le terminal, 30 jours', 'Dérivés'],
    heat: ['Heatmap du carnet', 'ordres en attente dans le temps (Binance, OKX, Bybit, Coinbase) ; avant tes propres photos : archives Binance, par tranches de 1 %', 'Carnet et gros ordres', true],
    dom: ['Carnet d\'ordres', 'taille en attente et nombre d\'ordres à chaque prix, à droite', 'Carnet et gros ordres'],
    big: ['Gros ordres agressifs', 'bulles : vert = acheteurs, rouge = vendeurs', 'Carnet et gros ordres'],
    absorb: ['Absorptions', 'delta fort contre la bougie ; murs en direct', 'Carnet et gros ordres'],
    sizes: ['Flux par taille d\'ordre', 'delta cumulé (achats moins ventes agressifs, en dollars) des petits ordres (particuliers), des moyens et des gros (institutions), sur le spot et le perpétuel Binance, comme « Volume By Side » d\'Aggr ; 3 groupes ou 5 tailles', 'Volume et delta'],
    gex: ['Gamma des options (GEX)', 'murs de calls et de puts, bascule, plus fort gamma, max pain, mouvement attendu 24 h et zones de gamma positif / négatif (Deribit, Bybit, OKX) ; échéances et bourses au choix', 'Options', true],
    plan: ['Idées envoyées', 'entrée, stop et objectifs figés à l\'envoi', 'Idées'],
  };
  // V61 : le menu « ＋ Éléments » est rangé en cartes, une par module, sur plusieurs colonnes (avant : une seule longue colonne)
  const CATS = ['Niveaux', 'VWAP', 'Profils de volume', 'TPO', 'Volume et delta', 'Dérivés', 'Carnet et gros ordres', 'Options', 'Idées'];
  const CAT_SUB = {'Volume et delta': 'qui achète, qui vend', 'Dérivés': 'intérêt ouvert, funding, liquidations', 'Carnet et gros ordres': 'ordres en attente et exécutés'};
  // V61 : VWAP ancrés avec bandes : ancres proposées (celles de ton modèle TradingView cochées au départ)
  const YR = new Date().getUTCFullYear();
  const VB = [['W', 'semaine'], ['pW', 'semaine passée'], ['M', 'mois'], ['pM', 'mois passé'], ['Q', 'trimestre'], ['pQ', 'trimestre passé'], ['Y', 'année ' + YR], ['pY', String(YR - 1)], ['ppY', String(YR - 2)], ['pppY', String(YR - 3)]];   // V63 : les années écrites en chiffres, et une de plus
  const VB_DEF = ['W', 'pW', 'M', 'Q', 'pQ', 'Y', 'pY', 'ppY', 'pppY'];
  // V63 : une liste choisie avant la V63 reçoit l'année d'il y a trois ans en plus (une fois : dès qu'on coche ou décoche, la liste est la sienne)
  const vbKeys = s => Array.isArray(s.vbK) ? VB.map(v => v[0]).filter(k => s.vbK.includes(k) || (k === 'pppY' && !s.vbV)) : VB_DEF.slice();
  const VIEWS = {main: 'Graphique', blank: 'Vierge', heat: 'Heatmap'};
  const PRESET = {main: {zones: true, sess: true, vwap: true, vol: true, plan: true}, blank: {}, heat: {heat: true, liqmap: false, big: true, vol: true, plan: true}};
  const VIEW_TF = {heat: '5m'};                                   // unité de temps de départ d'une vue (ensuite : la dernière choisie dans cette vue)
  const MO_KEYS = ['sess', 'sessW', 'sessM', 'sessQ', 'sessPM', 'sessY', 'sessPY', 'sessA', 'nodes', 'dpoc', 'spk', 'npoc', 'tpoM', 'tpoW', 'tpoD', 'tpo4', 'tpo1', 'vwap', 'vwapW', 'vwapM', 'vwapY', 'avwap', 'vwapb',
    'vol', 'heat', 'liqmap', 'oi', 'fund', 'delta', 'dspot', 'cvd', 'liq', 'sizes', 'dom', 'big', 'absorb', 'gex', 'zones'];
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
    return w;
  }
  const heatSyms = () => (st().cfg && st().cfg.heatmapSymbols) || ['BTCUSDT'];
  const isBtc = sym => /^BTC/.test(sym || '');
  const viewOf = layout => isView(layout) ? layout : 'main';
  function curSet() { const S = st(), u = userTab(S.layout); if (u) return migrate55(u.set); return migrate55(wsOf(S.symbol || (S.cfg && S.cfg.symbols[0]) || 'BTCUSDT').sets[viewOf(S.layout)]); }
  // V55 : un onglet qui avait des fenêtres sous le graphique passe une fois à la disposition « comme TradingView » : delta perpétuel, delta
  // comptant, CVD dans sa propre fenêtre, intérêt ouvert, liquidations, hauteurs égales. Le funding et le flux par taille restent dans la
  // légende, masqués (un clic sur l'œil les remet). Les autres onglets ne changent pas.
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
  const allowed = k => !(EL[k] && EL[k][3]) || (k === 'heat' ? heatSyms().includes(st().symbol) : isBtc(st().symbol));
  // éléments du jeu courant -> anciens réglages lus par le dessin (panels.js)
  const cvdOf = s => ['off', 'perp', 'spot', 'both'].includes(s.cvdMode) ? s.cvdMode : s.deltaCvd === false ? 'off' : 'perp';   // V37 (avant : deltaCvd oui / non)
  const PROF_KEYS = ['sess', 'sessW', 'sessM', 'sessQ', 'sessPM', 'sessY', 'sessPY', 'sessA'];
  const vpDeltaOf = s => ['side', 'in', 'off'].includes(s.vpDelta) ? s.vpDelta : 'side';       // V50 : colonne delta en face de chaque profil
  const vpMktOf = s => ['perp', 'spot', 'both'].includes(s.vpMkt) ? s.vpMkt : 'perp';            // V67 : profils du perpétuel, du comptant ou des deux
  function apply() {
    const S = st(), s = curSet(), on = k => s.els[k] === true && allowed(k);
    S.pools = on('pools'); S.ppools = on('ppools'); S.planOn = on('plan'); S.mode = 'ess';
    MO_KEYS.forEach(k => { S.mainOpts[k] = on(k); });
    const cvd = cvdOf(s);
    Object.assign(S.mainOpts, {bigMin: s.bigMin, absorbMode: s.absorbMode, bigLabels: s.bigLabels, deltaCvd: cvd !== 'off', cvdMode: cvd === 'off' ? 'both' : cvd,   // V55 : le CVD a sa fenêtre
      cvdReset: ['D', 'W', 'M'].includes(s.cvdReset) ? s.cvdReset : 'all', deltaUnit: s.deltaUnit === 'usd' ? 'usd' : 'coin',
      oiMode: s.oiMode === 'chg' ? 'chg' : 'candles', oiColor: s.oiColor === 'pos' ? 'pos' : 'dir', fundMode: ['an', 'cum'].includes(s.fundMode) ? s.fundMode : '8h',   // V55 : vert / rouge par défaut
      gexScope: ['week', 'front'].includes(s.gexScope) ? s.gexScope : 'all', gexSrc: s.gexSrc === 'deribit' ? 'deribit' : 'all', gexLevels: s.gexLevels === 'all' ? 'all' : 'ess',
      gexZones: s.gexZones === 'on', gexBars: s.gexBars === 'split' ? 'split' : 'net',
      sizeMkt: ['spot', 'perp'].includes(s.sizeMkt) ? s.sizeMkt : 'both', sizeGroups: s.sizeGroups === '5' ? '5' : '3',
      sizeReset: ['D', 'W', 'M'].includes(s.sizeReset) ? s.sizeReset : 'all', sizeScale: s.sizeScale === 'shared' ? 'shared' : 'own',
      vpDelta: vpDeltaOf(s), vpMkt: vpMktOf(s), deltaBars: true, deltaThr: s.deltaThr === true,
      heatContrast: ['fort', 'normal', 'doux'].includes(s.heatContrast) ? s.heatContrast : 'fort', heatScale: s.heatScale === 'col' ? 'col' : 'img',   // V57
      vbK: vbKeys(s), vbMult: ['0', '2'].includes(s.vbMult) ? s.vbMult : '1', vbFill: ['none', 'mid'].includes(s.vbFill) ? s.vbFill : 'pale'});   // V61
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
  const PANE_KEYS = ['delta', 'dspot', 'cvd', 'oi', 'liq', 'fund', 'szs', 'szp'];          // V55 : l'ordre d'origine, comme TradingView
  const PANE_EL = ['delta', 'dspot', 'cvd', 'oi', 'liq', 'fund', 'sizes'];                // éléments qui sont des fenêtres sous le graphique
  const PANE_NAMES = {delta: 'Delta perpétuel', dspot: 'Delta comptant', cvd: 'CVD', oi: 'Intérêt ouvert', liq: 'Liquidations', fund: 'Funding',
    szs: 'Flux par taille d\'ordre · spot', szp: 'Flux par taille d\'ordre · perpétuel'};
  const PANE_SUB = {delta: 'barres du perpétuel Binance, couleur selon la force', dspot: 'barres du comptant Binance', cvd: 'cumul du delta : perpétuel, comptant ou les deux',
    oi: 'en bougies ou en variation', liq: 'shorts liquidés en haut, longs liquidés en bas', fund: '% par 8 h, par an ou cumulé',
    szs: 'petits, moyens et gros ordres du spot Binance', szp: 'petits, moyens et gros ordres du perpétuel Binance'};
  function paneCfg() {
    const s = curSet(), obj = (x, ok) => Object.fromEntries(Object.entries(x && typeof x === 'object' ? x : {}).filter(([k, v]) => PANE_KEYS.includes(k) && ok(v)));
    return {order: Array.isArray(s.paneOrder) ? s.paneOrder.filter((k, i, a) => PANE_KEYS.includes(k) && a.indexOf(k) === i) : [],
      h: obj(s.paneH, v => typeof v === 'number' && v > 0.02 && v < 0.8), min: obj(s.paneMin, v => v === true), read: obj(s.paneRead, v => [0, 1, 2].includes(v))};
  }
  function paneShown() {
    const s = curSet(), on = k => s.els[k] === true, m = ['spot', 'perp'].includes(s.sizeMkt) ? s.sizeMkt : 'both';
    return {delta: on('delta'), dspot: on('dspot'), cvd: on('cvd'), oi: on('oi'), liq: on('liq'), fund: on('fund'), szs: on('sizes') && m !== 'perp', szp: on('sizes') && m !== 'spot'};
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
    if (chooser && !chooser.hidden && chooserMode === 'win') fillChooser();
  }
  function paneOpts(k, btn) {                         // ⚙ d'une fenêtre : le menu des éléments, ouvert à sa ligne
    if (!chooser.hidden && chooserBtn === btn) { closeChooser(); return; }
    chooserMode = 'el'; chooserBtn = btn; chooser.hidden = false; btn.classList.add('open'); fillChooser(); placeChooser();
    const box = chooser.querySelector(`[data-chel="${k === 'szs' || k === 'szp' ? 'sizes' : k}"]`), row = box && box.closest('.ddrow');
    if (row) { row.scrollIntoView({block: 'center'}); row.classList.add('flash'); setTimeout(() => row.classList.remove('flash'), 1400); }
  }
  function winHtml() {
    const sh = paneShown(), c = paneCfg();
    return `<div class="chhead"><b>Fenêtres sous le graphique</b><span class="spacer"></span><button class="mini" data-wreset title="Ordre, hauteurs et lectures d'origine">Rétablir</button></div>` +
      PANE_KEYS.map(k => `<div class="ddrow"><label><input type="checkbox" data-wtog="${k}"${sh[k] ? ' checked' : ''}><span>${esc(PANE_NAMES[k])}` +
        `${c.min[k] && sh[k] ? ' <em>(réduite)</em>' : ''}<small>${esc(PANE_SUB[k])}</small></span></label></div>`).join('') +
      '<div class="ddnote">Dans la barre de chaque fenêtre : ⚙ ses réglages, ▲ ▼ son rang, ≡ sa lecture chiffrée (une ligne, le nom seul, deux lignes), − la réduire, ✕ la retirer. ' +
      'La poignée au-dessus d\'une fenêtre change sa hauteur ; double-clic sur une poignée : hauteurs d\'origine.</div>' +
      '<div class="ddnote">Graphique des prix : molette pour zoomer, glisser pour déplacer, glisser l\'échelle des prix pour étirer les bougies en hauteur, glisser l\'échelle du temps pour les élargir, double-clic sur une échelle pour revenir en automatique. Boutons − + ‹ › A ⟲ en bas du graphique.</div>';
  }
  function toggleWin(btn) {
    if (!chooser.hidden && chooserBtn === btn) { closeChooser(); return; }
    if (chooserBtn) chooserBtn.classList.remove('open');
    chooserMode = 'win'; chooserBtn = btn; chooser.hidden = false; btn.classList.add('open'); fillChooser(); placeChooser();
  }
  function preset(name) {
    const s = curSet();
    s.els = {...PRESET[name]};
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
    const out = [own.length ? `photos depuis le ${minFmt(Math.min(...own))}` : 'premières photos en cours'];
    if (lg.archiveSince) out.push(`<span title="Avant tes propres photos : archives publiques de Binance depuis le ${dayFmt(lg.archiveSince)}, montant en attente par tranches de 1 % du prix (perpétuel Binance seulement)">avant : archives Binance (1 %)</span>`);
    else if (a.running) out.push('archives Binance : téléchargement…');
    else if (a.error) out.push('archives Binance injoignables pour l\'instant');
    return out.join(' · ');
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
    if (k === 'zones') extra = ` <label class="lg-sel" title="Note minimale pour qu'une zone soit dessinée">≥ <select data-lgrade>${[5, 6, 7, 8, 9, 10, 11, 12].map(v => `<option value="${v}"${v === s.minGrade ? ' selected' : ''}>${v}</option>`).join('')}</select>/14</label> <span class="lg-st">${zoneStatus()}</span>`;
    else if (k === 'heat') extra = ok ? ` ${EX.map(([e, n]) => `<button class="lg-ex${s.heatEx.includes(e) ? ' on' : ''}" data-lex="${e}" title="Afficher ou retirer ${n}">${n}</button>`).join('')}${vis ? ` <span class="lg-st">${heatStatus()}</span>` : ''}` : ' <span class="lg-st">BTC seulement</span>';
    else if (k === 'liqmap') extra = vis ? ` <span class="lg-st">${liqStatus()}</span>` : '';
    else if (!ok) extra = ' <span class="lg-st">BTC seulement</span>';
    return `<div class="lg-item${vis ? '' : ' off'}${ok ? '' : ' na'}" data-lk="${k}"><button class="lg-eye" data-leye="${k}" title="${vis ? 'Masquer' : 'Afficher'}">${vis ? EYE : EYE_OFF}</button>` +
      `<span class="lg-name">${esc(name)}</span>${extra}<button class="lg-x" data-lx="${k}" title="Retirer du graphique">✕</button></div>`;
  }
  function renderLegend() {
    if (!LT) return;
    const p = LT.panels().find(x => x.kind === 'main'); if (!p) return;
    const el = p.host.querySelector('.legend'); if (!el) return;
    const s = curSet(), keys = Object.keys(EL).filter(k => k in s.els && !PANE_EL.includes(k)), view = viewOf(st().layout);   // V55 : les fenêtres ont leur propre tête (« ▤ Fenêtres » pour les remettre)
    if (legendMin === null) legendMin = window.innerWidth < 700;           // replié d'office sur un petit écran
    const head = `<div class="lg-head"><button class="lg-fold" data-lfold title="${legendMin ? 'Déplier la légende' : 'Replier la légende'}">${legendMin ? '▸' : '▾'}</button>` +
      `<b>${esc((st().symbol || '').replace('USDT', ''))}</b> <span>${esc(st().tf)}</span> <span class="lg-view">${esc(viewName(view))}</span>${legendMin ? ` <span class="lg-st">${keys.length} élément${keys.length > 1 ? 's' : ''}</span>` : ''}</div>`;
    el.innerHTML = head + (legendMin ? '' : keys.length ? keys.map(k => legendItem(k, s.els[k] === true, s)).join('') :
      `<div class="lg-empty">${view === 'blank' || userTab(view) ? 'Graphique vierge : ajoute ce que tu veux avec « ＋ Éléments ».' : 'Aucun élément : « ＋ Éléments » pour en ajouter.'}</div>`);
    el.hidden = false;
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
  }

  // ---------- menu « ＋ Éléments » ----------
  function optsHtml(k, s) {
    if (k === 'zones') return `<select class="mini" data-copt="minGrade" title="Note minimale (sur 14) pour qu'une zone soit dessinée">${[5, 6, 7, 8, 9, 10, 11, 12].map(v => `<option value="${v}"${v === s.minGrade ? ' selected' : ''}>≥ ${v}/14</option>`).join('')}</select>`;
    if (k === 'big') return `<select class="mini" data-copt="bigMin" title="Taille minimale d'une bulle">${Panel.bigSteps(st().symbol).map((v, i) => `<option value="${i}"${i === s.bigMin ? ' selected' : ''}>≥ ${LT.fmtUsdShort(v)} $</option>`).join('')}</select>`;
    const sel = (key, title, opts, cur) => `<select class="mini" data-copt="${key}" title="${esc(title)}">${opts.map(([v, n]) => `<option value="${v}"${v === cur ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
    const unit = esc((st().symbol || '').replace('USDT', '')) || 'coin';
    if (k === 'oi') return '<span class="ddopts">' +
      sel('oiMode', 'Bougies de l\'intérêt ouvert, ou sa variation pendant chaque bougie (en barres)', [['candles', 'bougies'], ['chg', 'variation']], s.oiMode === 'chg' ? 'chg' : 'candles') +
      sel('oiColor', 'Couleur selon qui ouvre et qui ferme (prix et intérêt ouvert ensemble), ou simplement hausse / baisse', [['pos', 'qui ouvre / ferme'], ['dir', 'hausse / baisse']], s.oiColor === 'dir' ? 'dir' : 'pos') + '</span>';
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
      sel('gexScope', 'Options prises en compte : toutes les échéances (niveaux de fond), les 7 prochains jours, ou seulement la prochaine échéance (niveaux du jour, les plus nerveux)',
        [['all', 'toutes les échéances'], ['week', '7 prochains jours'], ['front', 'prochaine échéance']], ['week', 'front'].includes(s.gexScope) ? s.gexScope : 'all') +
      sel('gexSrc', 'Bourses d\'options : Deribit, Bybit et OKX ensemble, ou Deribit seul', [['all', 'toutes les bourses'], ['deribit', 'Deribit seul']], s.gexSrc === 'deribit' ? 'deribit' : 'all') +
      sel('gexLevels', 'Niveaux essentiels (murs, bascule, plus fort gamma, mouvement attendu), ou aussi le max pain et les strikes chargés', [['ess', 'niveaux essentiels'], ['all', 'tous les niveaux']], s.gexLevels === 'all' ? 'all' : 'ess') +
      sel('gexZones', 'Une fine bande au bord droit du graphique : verte là où le gamma total est positif (marché amorti), rouge là où il est négatif (marché amplifié)', [['off', 'sans zones'], ['on', 'zones en bande à droite']], s.gexZones === 'on' ? 'on' : 'off') +
      sel('gexBars', 'Barres de gamma au bord gauche : le net de chaque strike, ou les calls et les puts séparés', [['net', 'barres nettes'], ['split', 'calls et puts']], s.gexBars === 'split' ? 'split' : 'net') +
      '<a class="ddlink" href="/docs/guide_gamma.pdf" target="_blank" rel="noopener">Comprendre chaque niveau (PDF) →</a></span>';
    if (PROF_KEYS.includes(k)) return '<span class="ddopts">' + sel('vpMkt', 'Marché des profils (V67) : perpétuel Binance, comptant Binance (mêmes outils : POC, VAH, VAL, nœuds, POC évolutifs et vierges, delta par prix), ou les deux (le profil du comptant en contour ambre sur celui du perpétuel). Le réglage vaut pour tous les profils de ce graphique ; « tout l\'historique » reste au perpétuel.',
      [['perp', 'perpétuel'], ['spot', 'comptant'], ['both', 'perpétuel + comptant']], vpMktOf(s)) + sel('vpDelta', 'Delta à chaque prix (acheteurs agressifs moins vendeurs agressifs) : dans une colonne en face du profil (à droite : les acheteurs dominent, à gauche : les vendeurs), en bout de barre du profil (comme avant), ou sans delta. Le réglage vaut pour tous les profils de ce graphique.',
      [['side', 'delta en face du profil'], ['in', 'delta en bout de barre'], ['off', 'sans delta']], vpDeltaOf(s)) + '</span>';
    if (k === 'vwapb') { const on = vbKeys(s); return '<span class="ddopts ddvb">' +            // V61 : quelles ancres, quelle bande, quelle couleur
      VB.map(([key, n]) => `<label class="ddchk"><input type="checkbox" data-vbk="${key}"${on.includes(key) ? ' checked' : ''}>${esc(n)}</label>`).join('') + '<br>' +
      sel('vbMult', 'Largeur de la bande autour de chaque VWAP : ±1 écart-type (comme ton modèle), ±2, ou la ligne seule', [['1', 'bande ±1 écart-type'], ['2', 'bande ±2 écarts-types'], ['0', 'ligne seule']], ['0', '2'].includes(s.vbMult) ? s.vbMult : '1') +
      sel('vbFill', 'Couleur des bandes : pâle (les bougies restent bien visibles), moyenne, ou seulement les bords', [['pale', 'couleur pâle'], ['mid', 'couleur moyenne'], ['none', 'bords seuls']], ['none', 'mid'].includes(s.vbFill) ? s.vbFill : 'pale') + '</span>'; }
    if (k === 'absorb') return `<select class="mini" data-copt="absorbMode"><option value="fortes"${s.absorbMode === 'fortes' ? ' selected' : ''}>fortes</option><option value="toutes"${s.absorbMode === 'toutes' ? ' selected' : ''}>toutes</option></select>`;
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
  function fillChooser() {
    chooser.classList.toggle('wide', chooserMode !== 'win');
    if (chooserMode === 'win') { chooser.innerHTML = winHtml(); return; }
    const s = curSet(), view = viewOf(st().layout);
    chooser.innerHTML = `<div class="chhead"><b>Éléments · ${esc(viewName(view))} ${esc((st().symbol || '').replace('USDT', ''))}</b><span class="spacer"></span>` +
      `<button class="mini" data-preset="${view === 'heat' ? 'heat' : 'main'}" title="Le réglage conseillé, sans bruit">Conseillé</button><button class="mini" data-preset="blank" title="Tout retirer : graphique vierge">Tout retirer</button></div>` +
      '<div class="chgrid">' + CATS.map(c => {
        const ks = Object.keys(EL).filter(k => EL[k][2] === c), n = ks.filter(k => k in s.els).length;
        return `<section class="chcat"><div class="ddh">${esc(c)}${CAT_SUB[c] ? `<small>${esc(CAT_SUB[c])}</small>` : ''}${n ? `<span class="chn">${n}</span>` : ''}</div>` + ks.map(k => {
          const ok = allowed(k), [name, sub] = EL[k], present = k in s.els;
          return `<div class="ddrow"><label class="${ok ? '' : 'off'}" title="${esc(name + (sub ? ' : ' + sub : ''))}"><input type="checkbox" data-chel="${k}"${present ? ' checked' : ''}${ok ? '' : ' disabled'}><span>${esc(name)}${!ok ? ' <em>(BTC seulement)</em>' : ''}${sub ? `<small>${esc(sub)}</small>` : ''}</span></label>${present && ok ? optsHtml(k, s) : ''}</div>` +
            (k === 'plan' && present ? `<div class="ddplans">${planList()}</div>` : '');
        }).join('') + '</section>';
      }).join('') + '</div>' +
      (userTab(view) ? '<div class="ddnote">Ton onglet garde ses éléments et son unité de temps, les mêmes sur chaque instrument. Le « ＋ » de la barre du Desk en ajoute un autre ; ✎ le renomme, ✕ le supprime.</div>' :
        '<div class="ddnote">Chaque instrument et chaque vue (Graphique, Vierge, Heatmap) gardent leurs éléments. Le « ＋ » de la barre du Desk ajoute tes propres onglets.</div>') +
      '<div class="ddnote">Dans le graphique, l\'œil masque un élément sans le retirer, la croix le retire.</div>' +
      '<a class="ddlink" href="#/signals">Page Idées de trade →</a>';
  }
  function placeChooser() {
    if (!chooserBtn || chooser.hidden) return;
    const r = chooserBtn.getBoundingClientRect(), vw = window.innerWidth, vh = window.innerHeight, below = vh - r.bottom - 12, above = r.top - 12;
    if (below < 320 && above > below) {               // V53 : bouton en bas de l'écran (fenêtre sous le graphique) : le menu s'ouvre au-dessus
      chooser.style.maxHeight = above + 'px';
      chooser.style.top = Math.max(6, r.top - 4 - Math.min(chooser.scrollHeight, above)) + 'px';
    } else {
      chooser.style.maxHeight = Math.max(200, below) + 'px';
      chooser.style.top = (r.bottom + 4) + 'px';
    }
    chooser.style.left = Math.max(6, Math.min(r.left, vw - chooser.offsetWidth - 6)) + 'px';
  }
  function closeChooser() { if (chooser) chooser.hidden = true; if (chooserBtn) chooserBtn.classList.remove('open'); }
  function toggleChooser(btn) {
    if (!chooser.hidden && chooserBtn === btn) { closeChooser(); return; }
    if (chooserBtn) chooserBtn.classList.remove('open');
    chooserMode = 'el'; chooserBtn = btn; chooser.hidden = false; btn.classList.add('open'); fillChooser(); placeChooser();
  }
  function wireChooser() {
    chooser = document.createElement('div');
    chooser.className = 'ddp chooser'; chooser.hidden = true; chooser.setAttribute('role', 'dialog'); chooser.setAttribute('aria-label', 'Éléments du graphique');
    document.body.appendChild(chooser);
    chooser.addEventListener('change', e => {
      const t = e.target, s = curSet();
      if (t.dataset.wtog) { setPane(t.dataset.wtog, t.checked); return; }
      if (t.dataset.vbk) { const cur = vbKeys(s); s.vbK = t.checked ? [...cur, t.dataset.vbk] : cur.filter(x => x !== t.dataset.vbk); s.vbV = 2; changed(); return; }   // V61 ; V63 : vbV
      if (t.dataset.chel) { if (t.checked) s.els[t.dataset.chel] = true; else delete s.els[t.dataset.chel]; changed([...PROF_KEYS, 'dom'].includes(t.dataset.chel)); }
      else if (t.dataset.copt) { s[t.dataset.copt] = ['vpMkt', 'absorbMode', 'fundMode', 'oiMode', 'oiColor', 'deltaUnit', 'cvdMode', 'cvdReset', 'gexScope', 'gexSrc', 'gexLevels', 'gexZones', 'gexBars', 'sizeMkt', 'sizeGroups', 'sizeReset', 'sizeScale', 'vpDelta', 'heatContrast', 'heatScale', 'vbMult', 'vbFill'].includes(t.dataset.copt) ? t.value : ['deltaCvd', 'deltaBars', 'deltaThr'].includes(t.dataset.copt) ? t.value === '1' : +t.value; changed(t.dataset.copt === 'vpDelta' || t.dataset.copt === 'vpMkt'); }
      else if (t.dataset.ptog != null) { LT.togglePlan(t.dataset.ptog); fillChooser(); }
    });
    chooser.addEventListener('click', e => {
      const pr = e.target.closest('[data-preset]'), all = e.target.closest('[data-pall]');
      if (e.target.closest('[data-wreset]')) paneAct(null, 'resetAll');
      else if (pr) preset(pr.dataset.preset);
      else if (all) { LT.planReset(); fillChooser(); }
      else if (e.target.closest('.ddlink')) closeChooser();
    });
    document.addEventListener('mousedown', e => { if (!chooser.hidden && !chooser.contains(e.target) && !e.target.closest('[data-elbtn],[data-winbtn]')) closeChooser(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeChooser(); });
    window.addEventListener('resize', closeChooser);
  }

  // ---------- onglets d'instrument ----------
  const base = s => s.replace('USDT', '');
  function renderTabs() {
    const S = st(), box = document.getElementById('instTabs');
    if (!box || !S.cfg) return;
    const syms = S.cfg.symbols, pair = syms.length >= 2;
    box.innerHTML = syms.map(s => `<button data-inst="${esc(s)}" class="${S.instTab === s ? 'on' : ''}" title="${esc(base(s))} : son graphique, ses idées, sa lecture">${esc(base(s))}</button>`).join('') +
      (pair ? `<button data-inst="PAIR" class="pair${S.instTab === 'PAIR' ? ' on' : ''}" title="Les deux instruments côte à côte, avec les setups qui vont ensemble (couvertures)">${esc(base(syms[0]))} + ${esc(base(syms[1]))}</button>` : '');
  }
  function setTab(tab) {
    const S = st();
    if (tab === 'PAIR') {
      rememberTf(S.tf);
      S.instTab = 'PAIR'; S.layout = 'pair';
      if (S.page !== 'desk') location.hash = '#/desk';
      renderTabs(); LT.applyLayout(); return;
    }
    if (S.instTab !== 'PAIR') rememberTf(S.tf);
    S.instTab = tab;
    const w = wsOf(tab);
    S.layout = w.layout || 'main';
    if (tab !== S.symbol) LT.switchSymbol(tab); else { apply(); LT.applyLayout(); }
    const tf = curSet().tf;
    if (tf && tf !== S.tf) LT.setTf(tf);
    renderTabs();
  }
  function onLayout(layout) {                         // une vue choisie dans la barre du Desk : retenue pour l'instrument, avec son unité de temps
    const S = st();
    if (S.instTab && S.instTab !== 'PAIR' && layout !== 'pair') wsOf(S.instTab).layout = layout;
    apply();
    const tf = curSet().tf;
    if (tf && tf !== S.tf) LT.setTf(tf);
  }
  function rememberTf(tf) { if (isView(st().layout)) curSet().tf = tf; }

  // ---------- V35 : tes onglets (graphiques vierges à construire), dans la barre du Desk ----------
  // V35.1 : TOUS les onglets de la barre (ceux d'origine et les tiens) se déplacent (glisser-déposer, clic droit, ou menu « ＋ ») et se
  // retirent ; un onglet d'origine retiré se remet depuis le menu « ＋ » ; ordre et onglets retirés gardés avec les réglages.
  let BUILTIN = null;                                  // onglets d'origine, lus dans la page au démarrage : [{id, name, title}]
  const builtin = id => (BUILTIN || []).find(x => x.id === id) || null;
  const heatOk = () => heatSyms().includes(st().symbol);
  const hiddenTabs = () => (st().tabHide || []).filter(id => builtin(id));
  function tabOrder() {                               // ordre de la barre : l'ordre gardé, puis ce qui manque (nouveaux onglets à la fin)
    const S = st(), ids = [...(BUILTIN || []).map(x => x.id), ...(S.utabs || []).map(u => u.id)];
    const out = (S.tabOrder || []).filter((id, i, arr) => ids.includes(id) && arr.indexOf(id) === i);
    ids.forEach(id => { if (!out.includes(id)) out.push(id); });
    S.tabOrder = out;
    return out;
  }
  const shownTabs = () => { const hid = hiddenTabs(); return tabOrder().filter(id => !hid.includes(id) && (id !== 'heat' || heatOk())); };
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
      b.title = (u ? `${u.name} : ton graphique (« ＋ Éléments » pour le construire) · double-clic : renommer` : bi.title) + ' · glisser pour déplacer · clic droit : déplacer ou supprimer';
      b.innerHTML = `<span class="uname">${esc(u ? u.name : bi.name)}</span>` + (u ? `<span class="uact" data-uren="${id}" title="Renommer">✎</span>` : '') +
        `<span class="uact" data-udel="${id}" title="${u ? 'Supprimer cet onglet' : 'Retirer cet onglet de la barre (il se remet avec « ＋ »)'}">✕</span>`;
      if (id === 'heat' && !heatOk()) b.hidden = true;
      box.appendChild(b);
    });
    const add = document.createElement('button');
    add.className = 'uadd'; add.dataset.uadd = '1'; add.textContent = '＋';
    add.title = 'Ajouter un onglet (graphique vierge ou copie), remettre un onglet retiré, ranger la barre';
    box.appendChild(add);
    if (tabs.length >= MAX_TABS) add.title += ` · ${MAX_TABS} onglets personnels au plus`;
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
      const p = LT.panels().find(x => x.kind === 'main'), btn = p && p.host.querySelector('[data-elbtn]');
      if (btn && chooser.hidden) toggleChooser(btn);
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
  function leave(id) {                                // l'onglet ouvert disparaît : on passe au premier de la barre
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
  function hideTab(id) {                              // onglet d'origine : retiré de la barre, remis depuis « ＋ »
    const S = st();
    if (!builtin(id) || hiddenTabs().includes(id)) return false;
    if (shownTabs().filter(x => x !== id).length < 1) { window.alert('Garde au moins un onglet dans la barre.'); return false; }
    S.tabHide = [...hiddenTabs(), id];
    leave(id);
    return true;
  }
  function restoreTab(id) {
    const S = st();
    S.tabHide = hiddenTabs().filter(x => x !== id);
    openTab(id);
  }
  function moveTab(id, to, after) {                   // to : un autre onglet (avant lui, ou après si after), ou -1 / +1 (voisin visible)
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
          else if (d.tm === 'ren') { const u = userTab(id); if (u) renameTab(id, window.prompt('Nom de l\'onglet (24 caractères au plus) :', u.name)); }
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
    if (u) { if (window.confirm(`Supprimer l'onglet « ${u.name} » et ses éléments ?`)) deleteTab(id); }
    else hideTab(id);
  }
  function addHtml() {
    const S = st(), canCopy = isView(S.layout), full = (S.utabs || []).length >= MAX_TABS, hid = hiddenTabs(), vis = shownTabs();
    return '<div class="ddh">Nouvel onglet</div>' +
      `<button class="mini" data-unew="blank"${full ? ' disabled' : ''}>Graphique vierge<small>${full ? `${MAX_TABS} onglets personnels au plus : supprimes-en un` : 'rien de dessiné : tu ajoutes tes éléments'}</small></button>` +
      (canCopy ? `<button class="mini" data-unew="copy"${full ? ' disabled' : ''}>Copie de « ${esc(viewName(viewOf(S.layout)))} »<small>les mêmes éléments, que tu modifies ensuite</small></button>` : '') +
      (hid.length ? '<div class="ddh">Onglets retirés</div>' + hid.map(id => `<button class="mini" data-urest="${id}">Remettre « ${esc(tabName(id))} »</button>`).join('') : '') +
      '<div class="ddh">Ranger la barre</div><div class="uorder">' + vis.map((id, i) =>
        `<div class="urow"><span>${esc(tabName(id))}</span><button class="mini" data-tm="left" data-tid="${id}" title="Vers la gauche"${i ? '' : ' disabled'}>◀</button>` +
        `<button class="mini" data-tm="right" data-tid="${id}" title="Vers la droite"${i < vis.length - 1 ? '' : ' disabled'}>▶</button>` +
        `<button class="mini" data-tm="del" data-tid="${id}" title="${userTab(id) ? 'Supprimer' : 'Retirer de la barre'}"${vis.length > 1 ? '' : ' disabled'}>✕</button></div>`).join('') + '</div>' +
      '<button class="mini" data-ureset title="Tous les onglets d\'origine, dans leur ordre d\'origine (tes onglets restent, à la fin)">Remettre la barre d\'origine</button>' +
      '<div class="ddnote">Tu peux aussi glisser un onglet pour le déplacer, ou faire un clic droit dessus.</div>';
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
    showPop(`<div class="ddh">Onglet « ${nm} »</div>` + btn('open', 'Ouvrir', st().layout === id) +
      btn('left', 'Déplacer à gauche', i <= 0) + btn('right', 'Déplacer à droite', i < 0 || i >= vis.length - 1) +
      btn('first', 'Mettre en premier', i <= 0) + btn('last', 'Mettre en dernier', i < 0 || i >= vis.length - 1) +
      (u ? btn('ren', 'Renommer') : '') + btn('del', u ? 'Supprimer cet onglet' : 'Retirer de la barre', vis.length <= 1) +
      (u ? '' : '<div class="ddnote">Un onglet retiré se remet avec le « ＋ ».</div>'), x, y, 'tab');
  }
  function wireUserTabs() {
    const box = document.getElementById('layouts'); if (!box) return;
    BUILTIN = [...box.querySelectorAll('button[data-layout]')].map(b => ({id: b.dataset.layout, name: b.textContent.trim(), title: b.title}));
    box.addEventListener('click', e => {                // avant le clic d'onglet de app.js : ✎, ✕ et ＋ ne changent pas de vue
      const ren = e.target.closest('[data-uren]'), del = e.target.closest('[data-udel]'), add = e.target.closest('[data-uadd]');
      if (!ren && !del && !add) return;
      e.stopPropagation(); e.preventDefault();
      if (add) { showAddMenu(add); return; }
      if (ren) { const u = userTab(ren.dataset.uren); if (u) renameTab(u.id, window.prompt('Nom de l\'onglet (24 caractères au plus) :', u.name)); return; }
      askDelete(del.dataset.udel);
    }, true);
    box.addEventListener('dblclick', e => {
      const b = e.target.closest('.utab'); const u = b && userTab(b.dataset.layout);
      if (u) renameTab(u.id, window.prompt('Nom de l\'onglet (24 caractères au plus) :', u.name));
    });
    box.addEventListener('contextmenu', e => {
      const b = e.target.closest('button[data-layout]'); if (!b) return;
      e.preventDefault(); showTabMenu(b.dataset.layout, e.clientX, e.clientY + 4);
    });
    // glisser-déposer : l'onglet se pose avant ou après celui qu'il survole (moitié gauche / moitié droite)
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
  function heatImage(h, cmap, scale) {
    const bytes = Uint8Array.from(atob(h.data), c => c.charCodeAt(0)), n = h.cols, m = h.rows;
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
  const layerState = {heat: {key: '', busy: false}, liqmap: {key: '', busy: false}};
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
    const S = st(), ls = layerState[L.el], sym = S.symbol;
    if (!S.mainOpts[L.el] || ls.busy) return;
    const key = [sym, L.extra(), Math.round(q.t0 / 5000), Math.round(q.t1 / 5000), q.lo.toPrecision(6), q.hi.toPrecision(6), q.cols, q.rows].join('|');
    const cur = S[L.slot];
    if (!force && key === ls.key && cur && Date.now() - (cur.at || 0) < L.every(S.tf) - 500) return;
    ls.busy = true;
    try {
      const h = await LT.api(L.url(sym, `t0=${q.t0}&t1=${q.t1}&lo=${q.lo}&hi=${q.hi}&cols=${q.cols}&rows=${q.rows}`));
      if (sym !== S.symbol) return;
      ls.key = key;
      h.at = Date.now();
      S[L.slot] = h.ready && !h.empty && h.data ? heatImage(h, typeof L.cmap === 'function' ? L.cmap() : L.cmap, L.scale ? L.scale() : 'img') : h;
      S.version++;
      renderLegend();
    } catch (e) { /* le prochain passage reessaiera */ } finally { ls.busy = false; }
  }
  // V30 : intérêt ouvert en bougies, delta et CVD (sous-fenêtres) ; V35 : funding : relus à chaque nouvelle bougie, et toutes les 30 secondes
  const indState = {key: '', busy: false};
  async function pollInd(force) {
    const S = st(), d = S.data;
    const O = S.mainOpts;
    if (!mainVisible() || !(O.oi || O.delta || O.fund || O.dspot || O.cvd || O.liq) || !d || !d.candles || !d.candles.length || indState.busy) return;
    // V55 : comptant pour la fenêtre « Delta comptant » ou le CVD du comptant ; liquidations pour leur fenêtre (relues toutes les 15 secondes)
    const wSpot = () => !!O.dspot || (!!O.cvd && ['spot', 'both'].includes(O.cvdMode));
    const fund = !!O.fund, spot = wSpot(), liq = !!O.liq;
    const key = [S.symbol, S.tf, d.candles[d.candles.length - 1][0], fund, spot, liq].join('|');
    if (!force && key === indState.key && S.ind && Date.now() - (S.ind.at || 0) < (liq ? 15000 : 30000)) return;
    indState.busy = true;
    try {
      const r = await LT.api(`/api/indicators?symbol=${S.symbol}&tf=${S.tf}${fund ? '&fund=1' : ''}${spot ? '&spot=1' : ''}${liq ? '&liq=1' : ''}`);   // V35 : funding ; V37 : spot ; V55 : liquidations
      if (r.symbol !== S.symbol || r.tf !== S.tf || fund !== !!O.fund || spot !== wSpot() || liq !== !!O.liq) return;
      r.at = Date.now(); indState.key = key; S.ind = r; S.version++;
    } catch (e) { /* le prochain passage reessaiera */ } finally { indState.busy = false; }
  }
  // V39 : flux par taille d'ordre (adresse /api/sizeflow), toutes les 15 secondes au plus
  const sizeState = {key: '', busy: false};
  async function pollSize(force) {
    const S = st(), d = S.data;
    if (!mainVisible() || !S.mainOpts.sizes || !d || !d.candles || !d.candles.length || sizeState.busy) return;
    const key = [S.symbol, S.tf, d.candles[d.candles.length - 1][0]].join('|');
    if (!force && key === sizeState.key && S.size && Date.now() - (S.size.at || 0) < 15000) return;
    sizeState.busy = true;
    try {
      const r = await LT.api(`/api/sizeflow?symbol=${S.symbol}&tf=${S.tf}`);
      if (r.symbol !== S.symbol || r.tf !== S.tf) return;
      r.at = Date.now(); sizeState.key = key; S.size = r; S.version++;
    } catch (e) { /* le prochain passage reessaiera */ } finally { sizeState.busy = false; }
  }
  async function pollHeat(force) {
    clearTimeout(heatTimer);
    heatTimer = setTimeout(() => pollHeat(false), 8000);
    pollInd(force); pollSize(force);
    if (!heatWanted()) return;
    const q = heatQuery();
    if (!q) return;
    LAYERS.forEach(L => pollLayer(L, q, force));
  }
  // appelé à chaque image : si la vue a bougé (défilement, zoom), nouvelle image une demi-seconde après
  let viewSig = '', viewT = 0;
  function tick() {
    try {                                             // jamais d'erreur ici : la boucle d'affichage du terminal s'arrêterait
      pollInd(false); pollSize(false);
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
    return q ? {q, lo: H.lo + j * H.rowsz, hi: H.lo + (j + 1) * H.rowsz} : null;
  }
  function heatTip(panel, x, y) {
    const S = st(), out = [];
    if (S.mainOpts.heat) {
      const c = cellAt(S.bookHeat, panel, x, y);
      if (c) out.push(`<b>${LT.usdFmt(S.bookHeat.ref * Math.pow(c.q / 255, 2))}</b> en attente entre ${LT.fmtP(c.lo)} et ${LT.fmtP(c.hi)}<div class="muted small">${c.q >= 255 ? 'au plus fort de l\'image (99e centile ou plus) · ' : ''}carnet : achats et ventes additionnés, bourses choisies</div>`);
    }
    if (S.mainOpts.liqmap) {
      const c = cellAt(S.liqMap, panel, x, y);
      if (c) {
        const H = S.liqMap, px = (c.lo + c.hi) / 2, amt = H.ref * Math.pow(c.q / 255, 1 / 0.85), coins = H.usd ? amt / px : amt;   // V47 : la carte est en dollars
        out.push(`≈ <b>${LT.fmtQty(coins)} ${esc(H.unit || '')}</b> (${LT.usdFmt(coins * px)}) de positions à liquider entre ${LT.fmtP(c.lo)} et ${LT.fmtP(c.hi)}<div class="muted small">${c.q >= 255 ? 'au plus fort de l\'image · ' : ''}carte des liquidations : estimation (intérêt ouvert Binance, leviers 10× à 100×)</div>`);
      }
    }
    return out.length ? out.join('<div style="height:6px"></div>') : null;
  }

  function init(lt) {
    LT = lt;
    wireChooser(); wireUserTabs(); renderBar();
    document.addEventListener('click', e => {
      const b = e.target.closest('#instTabs [data-inst]');
      if (b) setTab(b.dataset.inst);
    });
  }
  return {init, apply, curSet, wsOf, rememberTf, isView, userTab, viewName, addTab, renameTab, deleteTab, hideTab, restoreTab, moveTab, resetBar, renderBar, renderUserTabs, firstTab, shownTabs, renderLegend, toggleChooser, closeChooser, renderTabs, setTab, onLayout, pollHeat, tick, heatTip, viewOf, VIEWS, EL, PRESET, freshSet,
    paneCfg, paneShown, setPane, paneAct, paneOpts, toggleWin};
})();
