(() => {
'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// V42 : 4 décimales jusqu'à 0,01 $, en dessous 4 chiffres significatifs (PUMP : 0,004231) ; pxDec donne le nombre de décimales d'un prix
const pxDec = p => { const a = Math.abs(p || 0); return a >= 1000 ? 0 : a >= 1 ? 2 : a >= 0.01 ? 4 : a > 0 ? 3 - Math.floor(Math.log10(a)) : 2; };
const fmtP = p => p == null || isNaN(p) ? '-' : Math.abs(p) >= 1000 ? Math.round(p).toLocaleString('fr-FR') : p.toFixed(pxDec(p)).replace('.', ',');
// format des prix des graphiques (lightweight-charts) : écrits comme partout ailleurs (V69 : « 85 250 » au lieu de « 85250.00 »), 2 décimales
// de 1 à 1000 $, sinon autant que pxDec (jamais 0,00 pour PUMP)
// V70 : `low` = plus bas prix affiché : le bitcoin de 2010 à 6 centimes reste lisible sur la même échelle que celui à 100 000 $
const NF = {}, nf = d => NF[d] || (NF[d] = new Intl.NumberFormat('fr-FR', {minimumFractionDigits: d, maximumFractionDigits: d}));
const pxFormat = (p, low) => { const d = pxDec(p), k = low > 0 && low < 1000 && p >= 1000 ? Math.max(d, pxDec(low)) : d; return {type: 'custom', minMove: Math.pow(10, -k), formatter: v => low > 0 && v < 0 ? '' : nf(k > d ? Math.max(d, Math.min(k, pxDec(v))) : d).format(v)}; };
const fmtPct = v => (v > 0 ? '+' : '') + v.toFixed(2).replace('.', ',') + ' %';
const UP = '#14b39c', DN = '#f2415a', AMB = '#fbb315';
const num = (v, d = 2) => v == null ? '-' : v.toFixed(d).replace('.', ',');
const sPct = (v, d = 2) => v == null ? '-' : (v > 0 ? '+' : '') + num(v, d) + ' %';
const pr = x => x == null ? '-' : x < 0.01 ? '<1 %' : x > 0.99 ? '>99 %' : Math.round(x * 100) + ' %';
// verdict : l'intervalle de confiance a 90 % du taux de rebond est-il entierement au-dessus / en dessous du hasard ?
function edgeOf(s, b) {
  if (!s || !s.n) return null;
  if (s.n < 30) return {cls: 'neu', txt: 'peu de données'};
  if (!b || !b.n) return {cls: 'neu', txt: '-'};
  if (s.lo > b.hi) return {cls: 'pos', txt: 'mieux que le hasard'};
  if (s.hi < b.lo) return {cls: 'neg', txt: 'moins bien que le hasard'};
  return {cls: 'neu', txt: '≈ hasard'};
}
const edgeChip = e => e ? `<span class="edge ${e.cls}">${e.txt}</span>` : '';
// Idées en cours (V25.2) : une idée dans l'autre sens arrive en couverture (la première reste ouverte), sauf réglage « une seule direction à la fois ».
const PARIS_DT = new Intl.DateTimeFormat('fr-FR', {timeZone: 'Europe/Paris', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
const parisAt = ms => ms == null || !isFinite(ms) ? '-' : PARIS_DT.format(new Date(ms)).replace(',', '');      // une date absente ne casse jamais l'affichage
const sideName = o => `${o.side === 'long' ? 'achat' : 'vente'} ${o.symbol.replace('USDT', '')}`;
function biasHtml(b) {
  if (!b) return '<span class="lt">Biais du terminal</span> <b class="muted">AUCUN</b> <span class="muted small">pas d\'idée en cours : la prochaine peut être un achat ou une vente</span>';
  const open = b.open || [], names = [...new Set(open.map(sideName))];
  if (b.mixed) return `<span class="lt">Biais du terminal</span> <b class="amb">COUVERT</b> <span class="muted small">${names.join(', ')} en cours en même temps : chaque idée garde son stop et ses objectifs</span>`;
  const buy = b.side === 'long', plural = open.length > 1;
  const since = plural ? `(la plus récente depuis le ${parisAt(b.created)})` : `depuis le ${parisAt(b.created)}`;
  const rest = b.mode === 'never'
    ? `aucune idée ${buy ? 'de vente' : 'd\'achat'}, sur aucune paire, tant qu${plural ? '\'elles ne sont pas terminées' : '\'elle n\'est pas terminée'}`
    : `${buy ? 'une vente' : 'un achat'} peut quand même arriver, en couverture, sans ${plural ? 'les ' : 'l\''}annuler`;
  return `<span class="lt">Biais du terminal</span> <b class="${buy ? 'up' : 'dn'}">${buy ? 'ACHAT' : 'VENTE'}</b> <span class="muted small">${names.join(', ')} en cours ${since} · ${rest}</span>`;
}
// Une idée face aux idées en cours : null si rien n'est en cours dans l'autre sens ; sinon bloquée (réglage) ou envoyée en couverture.
function oppOf(b, side) {
  if (!b || !side) return null;
  const opp = (b.open || []).filter(o => o.side && o.side !== side);
  if (!opp.length) return null;
  const names = [...new Set(opp.map(o => (o.side === 'long' ? 'l\'achat ' : 'la vente ') + o.symbol.replace('USDT', '')))].join(' et ');
  return b.mode === 'never' ? {blocked: true, names, text: `bloquée : contredirait ${names} en cours`}
    : {blocked: false, names, text: `couverture de ${names} en cours, sans ${opp.length > 1 ? 'les ' : 'l\''}annuler`};
}
const usdFmt = v => v >= 1e9 ? (v / 1e9).toFixed(2).replace('.', ',') + ' Md$' : v >= 1e6 ? (v / 1e6).toFixed(1).replace('.', ',') + ' M$' : Math.round(v / 1e3) + ' k$';
const ageFmt = ms => { const h = ms / 3.6e6; return h < 1 ? Math.round(ms / 6e4) + ' min' : h < 48 ? Math.round(h) + ' h' : Math.round(h / 24) + ' j'; };
const timeFr = ms => new Date(ms).toLocaleString('fr-FR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
const PER = {d: '#d28e05', w: '#00a888', m: '#338ced', q: '#8fa832', y: '#e24d8b'};         // une couleur par période (jour, semaine, mois, trimestre, année)
const PN = {d:'du jour', w:'de la semaine', m:'du mois', y:"de l'année"};

const periodOf = g => { const m = /^[pP]?([dwmyDWMY])/.exec(g); return m ? m[1].toLowerCase() : 'd'; };
function levelColor(lv) {
  if (lv.kind === 'liq') return lv.pool && lv.pool.side === 'long' ? UP : DN;
  if (lv.kind === 'avwap') return '#E0E0E0';
  if (lv.kind === 'xvp') return '#8FA8FF';
  if (lv.kind === 'hl') return '#D1D4DC';
  if (lv.kind === 'tpo') return /^Poor/.test(lv.name) ? '#fbb315' : '#B8B8B8';
  return PER[periodOf(lv.group)];
}
function explain(name) {
  let m;
  if (/^Single prints/.test(name)) return 'Single prints (TPO) : prix touchés par une seule tranche de temps de la séance (4 heures pour la semaine, 1 jour pour le mois), au milieu du profil. Le prix y est passé vite, sans s\'y arrêter ; zone non comblée depuis. Mesuré sur le bitcoin : pas un aimant (le prix y revient plutôt MOINS souvent qu\'à un prix comparable) et, au retour, elles ne tiennent pas mieux qu\'un autre prix. Elles signalent un mouvement convaincu.';
  if (/^Poor (high|low)/.test(name)) return 'Poor high / poor low (TPO) : le plus haut (ou le plus bas) de la séance a été touché par au moins deux tranches de temps, sans queue : enchère mal terminée, pas encore dépassée. Mesuré : plus souvent dépassés qu\'un extrême avec queue sur 1 jour, 4 heures et 1 heure ; pas d\'effet démontré sur la semaine et le mois.';
  if (/^AVWAP/.test(name)) return 'VWAP ancrée à la date indiquée : prix moyen pondéré par le volume depuis cette date.';
  if ((m = /^([dwmy])VWAP$/.exec(name))) return `VWAP ${PN[m[1]]} en cours : prix moyen pondéré par le volume depuis le début de la période (UTC).`;
  if ((m = /^([dwmy])Open$/.exec(name))) return `Prix d'ouverture ${PN[m[1]]} en cours.`;
  if ((m = /^(p?)([dwmy])(POC|VAH|VAL|HVN)$/.exec(name))) {
    const what = {POC:'Point of Control (prix le plus échangé)', VAH:'haut de la Value Area (70 % du volume)', VAL:'bas de la Value Area (70 % du volume)', HVN:'High Volume Node (zone de fort volume)'}[m[3]];
    return `${what} du profil de volume ${m[1] ? 'précédent ' : 'en cours '}${PN[m[2]]}.`;
  }
  if ((m = /^P([DWMY])([HL])$/.exec(name))) return `Plus ${m[2] === 'H' ? 'haut' : 'bas'} ${PN[m[1].toLowerCase()].replace('du', 'du précédent').replace('de la', 'de la précédente').replace("de l'année", "de l'année précédente")} : liquidité classique (stops au-delà).`;
  if (/^VP /.test(name)) return 'Niveau d\'un profil de volume que tu as choisi : POC = prix le plus échangé, VAH / VAL = limites de la zone de valeur (70 % du volume), HVN = zone de fort volume.';
  if (/^Liq/.test(name)) return 'Poche de liquidation estimée à partir de l\'Open Interest (proxy).';
  return '';
}

const st = {logs: {}, hold: false, symbol: null, tf: '1h', data: null, mode: 'ess', pools: true, ppools: true, sel: null, key: null, version: 0, cfg: null, rail: 'market', ctype: 'candles', nav: 0, ov: null,
  lastBar: 0, okBar: 0, lastBarObj: null, heat: null, liqs: null, an: null, series: null, vpd: null, serN: 0, vpFocus: null,
  liqOpts: {hours: 168, pools: true, sweeps: true, real: true, profile: true},
  vpOpts: {vD: true, vW: true, vM: false, vY: false, bands: false, avwap: true, profiles: true, range: false},
  layout: 'main', prevLayout: null, sideOpen: true, ws: {}, instTab: null, minGrade: 9, heatEx: ['binance', 'okx', 'bybit', 'coinbase'], bookHeat: null, liqMap: null, ind: null,
  page: 'desk', sub: '', planOn: true, plans: [], planHide: [], planShow: [], planSig: '', sig: null,
  theme: 'nuit', mainOpts: {sess: true, sessW: false, sessM: false, sessQ: false, sessPM: false, sessY: false, sessPY: false, sessA: false, vpDelta: 'side', nodes: true, dpoc: true, npoc: true, tpoM: true, tpoW: true, tpoD: true, tpo4: false, tpo1: false, vwapk: true, vwapSel: 'top', vwap: false, walls: true, dom: false, big: true, bigMin: 2, bigLabels: 'top', absorb: true, absorbMode: 'fortes', gex: true, gexScope: 'all', gexSrc: 'all', gexLevels: 'ess', gexZones: false, gexBars: 'net', optf: false, optc: false, optb: false, optMode: 'bars', optbMin: 250000, sizes: false, sizeMkt: 'both', sizeGroups: '3', sizeReset: 'all', sizeScale: 'own',
    vwapW: false, vwapM: false, vwapQ: false, vwapY: false, avwap: false, vol: true, heat: false, liqmap: false, oi: false, fund: false, fundMode: '8h', delta: false, dspot: false, cvd: false, liq: false, deltaThr: false, deltaCvd: true, cvdMode: 'both', cvdReset: 'all', deltaUnit: 'coin', oiMode: 'candles', oiColor: 'dir', zones: true}, flow: null, walls: null,
  mtf: {n: 4, tfs: ['5m', '15m', '1h', '4h', '1d']}, tpoKinds: {M: true, W: true, D: true, '4h': false, '1h': false},
  tpoOpts: {mode: 'auto', fine: false, vol: true, comp: true, naked: true, ib: true, expand: false,
    kind: 'D', rv7: true, rv30: true, rv90: false, rv180: false, rv365: false, va: true, oc: true, poc: 'naked', hl: true},   // V59 : vue TPO comme TradingView (une séance, VWAP glissants)
  gexView: {scope: 'all', src: 'all', range: 10, bars: 'net', total: false},   // V40 : vue Gamma ; V69 : courbe du total en option
  tpoGroups: {}, utabs: [], tabOrder: [], tabHide: []};                                         // V35 : tes onglets de graphiques (nom, éléments, unité de temps)                                                    // V34 : séances TPO fusionnées et profils dépliés, par paire et type de séance
async function api(path, body, timeoutMs, stop) {
  const opt = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Terminal-Token': st.cfg ? st.cfg.csrf : ''}, body: JSON.stringify(body)};
  let tm = null;
  if (stop) opt.signal = stop;
  else if (timeoutMs && typeof AbortController !== 'undefined') { const ac = new AbortController(); opt.signal = ac.signal; tm = setTimeout(() => ac.abort(), timeoutMs); }   // V49
  let r;
  try { r = await fetch(path, opt); } finally { if (tm) clearTimeout(tm); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
// V72 : une seule lecture en route par sujet. Le navigateur n'en mène que six à la fois : en changeant vite de paire ou d'unité de temps, les
// anciennes faisaient attendre les bougies qu'on vient de choisir. La lecture d'une autre paire ou d'une autre unité (« key ») est donc
// abandonnée ; la même, encore en route, n'est pas envoyée deux fois : tous attendent la même réponse (une minute au plus, au cas où elle s'est perdue).
const going = {}, quiet = e => !!e && e.name === 'AbortError';           // quiet : lecture abandonnée, pas une panne
function slot(what, key, again) {
  const old = going[what];
  if (old && old.key === key && !again && Math.abs(Date.now() - old.at) < 60000) return null;
  if (old && old.ac) old.ac.abort();
  return going[what] = {key, at: Date.now(), ac: typeof AbortController !== 'undefined' ? new AbortController() : null, end() { if (going[what] === this) delete going[what]; }};
}
function once(what, key, path, again) {
  const me = slot(what, key, again);
  if (me) me.p = api(path, undefined, 0, me.ac && me.ac.signal).finally(() => me.end());
  return going[what].p;
}
// V72 : les bougies d'abord. Après un changement, le reste (VWAP, profils, analyse, idées) n'est demandé qu'une fois les bougies arrivées, ou au
// bout de trois secondes si elles tardent. Avant, tout partait ensemble et les bougies attendaient leur tour.
let afterT = null, afterFn = null;
function afterBars(fn) { afterFn = fn; clearTimeout(afterT); afterT = setTimeout(barsIn, 3000); }
function barsIn() { const f = afterFn; clearTimeout(afterT); afterFn = null; if (f) f(); }

// ---------- etat partage, aides de dessin, panneaux ----------
const TF_SEC = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800, '1M': 2678400};   // V36 : 1M = 31 jours au plus
const TF_LABEL = {'1d': '1D', '1w': '1W', '1M': '1M'};
const TF_TITLE = {'1m': '1 minute (les 25 dernières heures)', '3m': '3 minutes (les 3 derniers jours)', '5m': '5 minutes', '15m': '15 minutes', '1h': '1 heure', '4h': '4 heures', '1d': '1 jour',
  '1w': '1 semaine (du lundi 00 h UTC, comme Binance)', '1M': '1 mois (calendaire)'};
// V36 : ouverture (secondes, UTC) de la bougie qui contient sec, et sa fin : semaine du lundi, mois calendaire, sinon durée fixe
function barStart(sec, tf) {
  if (tf === '1w') return sec - (((sec - 345600) % 604800) + 604800) % 604800;
  if (tf === '1M') { const d = new Date(sec * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) / 1000; }
  const per = TF_SEC[tf] || 3600; return Math.floor(sec / per) * per;
}
function barEnd(sec, tf) {
  if (tf === '1M') { const d = new Date(sec * 1000); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) / 1000; }
  return barStart(sec, tf) + (TF_SEC[tf] || 3600);
}
// compte à rebours d'une bougie : jours et heures au-delà d'un jour, sinon hh:mm:ss ou mm:ss
function leftTxt(left) {
  const two = n => String(n).padStart(2, '0');
  if (left >= 86400) return `${Math.floor(left / 86400)} j ${two(Math.floor(left % 86400 / 3600))}:${two(Math.floor(left % 3600 / 60))}`;
  return left >= 3600 ? `${Math.floor(left / 3600)}:${two(Math.floor(left % 3600 / 60))}:${two(left % 60)}` : `${two(Math.floor(left / 60))}:${two(left % 60)}`;
}
function rgba(c, a) { return `rgba(${c[0]},${c[1]},${c[2]},${a})`; }
const COL_L = [20, 179, 156], COL_S = [242, 65, 90];
const byId = (arr, k = 'id') => Object.fromEntries(arr.map(x => [x[k], x]));
const ladderZones = d => {
  const z = byId(d.zones);
  return [...d.ladder.above, ...d.ladder.inside, ...d.ladder.below].map(i => z[i]).filter(Boolean);
};
const essentialZones = d => { const z = byId(d.zones); return (d.ladder.essential || []).map(i => z[i]).filter(Boolean); };
// V28 : seules les zones dont la note sur 14 atteint le seuil choisi (9 par défaut), quand l'élément « Confluences » est affiché
const shownZones = d => st.mainOpts.zones ? (d.zones || []).filter(z => (z.grade || 0) >= (st.minGrade || 9)) : [];
const shownPools = (d, all) => {
  const ps = d.liquidity.pools.map((p, i) => ({p, i}));
  if (st.mode !== 'ess' || all) return ps;
  const cnt = {long: 0, short: 0};
  return ps.slice().sort((a, b) => impOf(b.p) - impOf(a.p)).filter(x => cnt[x.p.side]++ < 2);
};
// Importance d'une poche (V14) : taille + confluences autour + fraicheur, sur 100 ; rang de son cote (reference 1 h, la meme quelle que soit l'unite de temps).
const impOf = p => (p && p.imp && p.imp.score) || 0;
const ageTxt = p => { const h = p.imp && p.imp.ageH; return h == null ? (p.born ? 'formée il y a ' + ageFmt(Date.now() - p.born) : 'plus ancienne que l\'historique') : 'formée il y a ' + ageFmt(h * 3.6e6); };
// Etiquettes sans chevauchement : on les repousse verticalement (ecart mini `gap`), puis on les ramene dans le cadre.
function placeLabels(items, gap, top, bottom) {
  items.sort((p, q) => p.y - q.y);
  let prev = top - gap;
  items.forEach(it => { it.ly = Math.max(it.y, prev + gap); prev = it.ly; });
  let next = bottom + gap;
  for (let i = items.length - 1; i >= 0; i--) { items[i].ly = Math.min(items[i].ly, next - gap); next = items[i].ly; }
  prev = top - gap;
  items.forEach(it => { it.ly = Math.max(it.ly, prev + gap); prev = it.ly; });
  return items;
}
// carte de chaleur : image en espace « bandes de prix x heures », peinte par tranches sous le graphique
function buildHeatImage(h) {
  const cv = document.createElement('canvas'); cv.width = h.n; cv.height = h.m;
  const c = cv.getContext('2d'), img = c.createImageData(h.n, h.m);
  for (let j = 0; j < h.m; j++) {
    const row = h.m - 1 - j;
    for (let i = 0; i < h.n; i++) {
      const vl = h.L[j * h.n + i], vs = h.S[j * h.n + i], v = Math.max(vl, vs);
      if (!v) continue;
      const col = vs > vl ? COL_S : COL_L, k = (row * h.n + i) * 4, boost = Math.max(0, (v - 190) / 65);
      img.data[k] = col[0] + (255 - col[0]) * boost * 0.45; img.data[k + 1] = col[1] + (255 - col[1]) * boost * 0.45;
      img.data[k + 2] = col[2] + (255 - col[2]) * boost * 0.45; img.data[k + 3] = Math.min(235, 235 * Math.pow(v / 255, 1.3));
    }
  }
  c.putImageData(img, 0, 0);
  return cv;
}

const panels = [];
// V28 : main = Graphique (épuré), blank = Vierge, heat = Heatmap du carnet ; les trois sont le graphique principal avec SES éléments (desk.js) ;
// 3 = Grille (principal + liquidité + VWAP·VP) ; pair = onglet « BTC + SOL » (deux instruments côte à côte, setups liés)
const LAYOUTS = {main: ['main'], blank: ['main'], heat: ['main'], '1': ['main'], liq: ['liq'], vp: ['vp'], '2': ['main', 'liq'], '3': ['main', 'liq', 'vp'], mtf: [], tpo: [], gex: [], pair: []};
const needs = k => (LAYOUTS[st.layout] || LAYOUTS.main).includes(k) && st.page === 'desk';
// ---------- V36 : mêmes réglages sur tous tes ordinateurs : la page envoie ses réglages au terminal (copie sur le disque et, si
// choisi, dans un dossier synchronisé par le cloud) et reprend la version la plus récente au démarrage et quand tu reviens sur la fenêtre ----------
const SYNC_KEYS = ['liqPrefs', 'liqTab', 'liqPage', 'liqMacroOpen', 'lt.histRiskUsd', 'liqDraw'];   // V58 : liqDraw, les dessins du graphique
const sync = {last: null, timer: null, busy: false, input: 0, state: null, ok: true};
const lsGet = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* stockage indisponible */ } };
function syncCollect() { const o = {}; SYNC_KEYS.forEach(k => { const v = lsGet(k); if (v != null) o[k] = v; }); return o; }
function syncApply(data) { SYNC_KEYS.forEach(k => { if (typeof data[k] === 'string') lsSet(k, data[k]); }); }
async function syncPull(initial) {                    // true : la page va se recharger avec les réglages venus d'ailleurs
  let r;
  try { r = await api('/api/prefs'); } catch (e) { sync.ok = false; return false; }
  sync.ok = true; sync.state = r;
  const localT = +lsGet('liqPrefsT') || 0;
  if (r.uiData && r.ui && r.ui.t > localT && JSON.stringify(r.uiData) !== JSON.stringify(syncCollect())) {
    syncApply(r.uiData); lsSet('liqPrefsT', String(r.ui.t));
    if (!initial) { toast('Réglages repris de ton autre ordinateur : rechargement…'); setTimeout(() => location.reload(), 600); return true; }
  } else if (r.ui && r.ui.t > localT) lsSet('liqPrefsT', String(r.ui.t));
  if (r.envApplied && !initial) { toast('Réglages repris de ton autre ordinateur : rechargement…'); setTimeout(() => location.reload(), 600); return true; }
  if (initial) sync.last = r.ui && r.ui.t >= localT ? JSON.stringify(syncCollect()) : '';     // réglages d'ici plus récents : envoyés
  return false;
}
async function syncPush(force) {
  if (!st.cfg || sync.busy || sync.last == null) return;
  const data = syncCollect(), cur = JSON.stringify(data);
  if (!force && cur === sync.last) return;
  sync.busy = true;
  try {
    const t = Date.now();
    const r = await api('/api/prefs', {data, t});
    sync.last = cur; lsSet('liqPrefsT', String(r.t));
    if (r.data && !r.mine && r.t > t) { syncApply(r.data); toast('Réglages plus récents sur ton autre ordinateur : rechargement…'); setTimeout(() => location.reload(), 600); }
  } catch (e) { /* le prochain passage réessaiera */ } finally { sync.busy = false; }
}
function syncSoon() { clearTimeout(sync.timer); sync.timer = setTimeout(() => syncPush(false), 1200); }
['pointerdown', 'keydown', 'wheel'].forEach(ev => window.addEventListener(ev, () => { sync.input = Date.now(); }, {passive: true, capture: true}));
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') syncPull(false); else syncPush(false); });
setInterval(() => syncPush(false), 5000);
setInterval(() => { if (document.visibilityState === 'visible' && Date.now() - sync.input > 20000 && M.hidden) syncPull(false); }, 30000);
const RAILS = ['market', 'ideas', 'levels', 'agenda', 'objects'];
function savePrefs() {
  syncSoon();
  try { localStorage.setItem('liqPrefs', JSON.stringify({mode: st.mode, pools: st.pools, ppools: st.ppools, liqOpts: st.liqOpts, vpOpts: st.vpOpts, layout: st.layout, side: st.sideOpen, rail: st.rail, ctype: st.ctype, nav: st.nav, plan: st.planOn, planHide: st.planHide.slice(-80), planShow: st.planShow.slice(-80), theme: st.theme, mainOpts: st.mainOpts, mtf: st.mtf, tpoKinds: st.tpoKinds, tpoOpts: st.tpoOpts, tpoGroups: st.tpoGroups, gexView: st.gexView, utabs: st.utabs, tabOrder: st.tabOrder, tabHide: st.tabHide, ws: st.ws, instTab: st.instTab, logs: st.logs, v: 28})); } catch (e) { /* stockage indisponible */ }
}
function loadPrefs() {
  try {
    const p = JSON.parse(localStorage.getItem('liqPrefs') || '{}');
    if (['ess', 'conf', 'all'].includes(p.mode)) st.mode = p.mode;
    if (typeof p.pools === 'boolean') st.pools = p.pools;
    if (typeof p.ppools === 'boolean') st.ppools = p.ppools;
    Object.assign(st.liqOpts, p.liqOpts || {}); Object.assign(st.vpOpts, p.vpOpts || {});
    if (LAYOUTS[p.layout]) st.layout = p.layout === '1' ? 'main' : p.layout;
    // V28 : un espace par instrument (vue et éléments de chaque vue) ; les réglages d'avant la V28 (graphique chargé) ne sont pas repris : épuré
    if (p.v >= 28 && p.ws && typeof p.ws === 'object') st.ws = p.ws;
    else st.layout = 'main';
    if (typeof p.instTab === 'string') st.instTab = p.instTab;
    if (typeof p.side === 'boolean') st.sideOpen = p.side;
    if (RAILS.includes(p.rail)) st.rail = p.rail;                                // V69 : panneau de droite, type de graphique, menu rangé une fois
    if (Panel.TYPES.some(t => t[0] === p.ctype)) st.ctype = p.ctype;
    if (Number.isFinite(p.nav)) st.nav = p.nav;
    if (p.logs && typeof p.logs === 'object') Object.keys(p.logs).forEach(k => { if (TF_SEC[k] && typeof p.logs[k] === 'boolean') st.logs[k] = p.logs[k]; });      // V70 : échelle logarithmique, par unité de temps
    if (typeof p.plan === 'boolean') st.planOn = p.plan;
    if (Array.isArray(p.planHide)) st.planHide = p.planHide.filter(x => typeof x === 'string');
    if (Array.isArray(p.planShow)) st.planShow = p.planShow.filter(x => typeof x === 'string');
    if (['nuit', 'classique'].includes(p.theme)) st.theme = p.theme;
    // V20 : TPO semaine et mois. Preferences enregistrees avant (sans semaine / mois) : semaine et mois affiches, 4 h et 1 h retires des
    // graphiques et de la vue TPO (les single prints de haute unite de temps sont moins nombreuses et plus lisibles) ; tout reste reglable.
    const v20 = p.mainOpts && typeof p.mainOpts.tpoW !== 'boolean';
    Object.assign(st.mainOpts, p.mainOpts || {});
    if (v20) Object.assign(st.mainOpts, {tpoM: true, tpoW: true, tpo4: false, tpo1: false});
    if (p.tpoOpts && typeof p.tpoOpts === 'object') Object.keys(st.tpoOpts).forEach(k => { if (typeof p.tpoOpts[k] === typeof st.tpoOpts[k]) st.tpoOpts[k] = p.tpoOpts[k]; });
    if (p.gexView && typeof p.gexView === 'object') Object.keys(st.gexView).forEach(k => { if (typeof p.gexView[k] === typeof st.gexView[k]) st.gexView[k] = p.gexView[k]; });
    if (p.tpoKinds && typeof p.tpoKinds === 'object' && typeof p.tpoKinds.W === 'boolean') ['M', 'W', 'D', '4h', '1h'].forEach(k => { if (typeof p.tpoKinds[k] === 'boolean') st.tpoKinds[k] = p.tpoKinds[k]; });
    else if (p.tpoKinds && typeof p.tpoKinds === 'object' && typeof p.tpoKinds.D === 'boolean') st.tpoKinds.D = p.tpoKinds.D;
    if (p.tpoGroups && typeof p.tpoGroups === 'object') Object.entries(p.tpoGroups).slice(-40).forEach(([key, g]) => {
      if (!g || typeof g !== 'object') return;
      const merge = (Array.isArray(g.merge) ? g.merge : []).filter(x => Array.isArray(x) && x.length === 2 && x.every(Number.isFinite)).slice(-40);
      const exp = (Array.isArray(g.exp) ? g.exp : []).filter(Number.isFinite).slice(-80);
      if (merge.length || exp.length) st.tpoGroups[key] = {merge, exp};
    });
    if (Array.isArray(p.utabs)) st.utabs = p.utabs.filter(u => u && typeof u === 'object' && /^u\d{1,4}$/.test(u.id) && typeof u.name === 'string' && u.set && typeof u.set === 'object' && u.set.els && typeof u.set.els === 'object')
      .filter((u, i, a) => a.findIndex(x => x.id === u.id) === i).slice(0, 12)
      .map(u => ({id: u.id, name: u.name.slice(0, 24) || 'Mon graphique', set: {...Desk.freshSet('blank'), ...u.set, els: Object.fromEntries(Object.entries(u.set.els).filter(([k, v]) => Desk.EL[k] && typeof v === 'boolean'))}}));
    if (Array.isArray(p.tabOrder)) st.tabOrder = p.tabOrder.filter(x => typeof x === 'string' && x.length < 12).slice(0, 40);      // V35.1 : ordre de la barre
    if (Array.isArray(p.tabHide)) st.tabHide = p.tabHide.filter(x => typeof x === 'string' && x.length < 12).slice(0, 20);        // et onglets retirés
    if (p.mtf && Array.isArray(p.mtf.tfs)) st.mtf = {n: Math.max(2, Math.min(5, +p.mtf.n || 4)), tfs: p.mtf.tfs.slice(0, 5)};
  } catch (e) { /* preferences illisibles : valeurs par defaut */ }
}
function syncAllTools() { panels.forEach(p => p.syncTools()); }
const needsSeries = () => needs('vp') || (needs('main') && ['vwapk', 'vwap', 'vwapW', 'vwapM', 'vwapQ', 'vwapY', 'avwap', 'vwapb'].some(k => st.mainOpts[k]));
function redraw() { panels.forEach(p => { p.stamp = ''; p.rebuildLines(); }); st.version++; }
function pollRest() { if (needs('liq')) { pollHeat(); pollLiqs(); } if (needsSeries()) pollVP(); pollXProf(); pollSpotProf(); }
function refreshAll() { redraw(); if (!afterFn) pollRest(); }             // V72 : les bougies sont encore attendues : le reste suivra
function syncRange() {
  const first = panels.find(p => p.visible()); if (!first) return;
  const r = first.chart.timeScale().getVisibleLogicalRange(); if (!r) return;
  panels.forEach(p => { if (p !== first && p.visible()) p.chart.timeScale().setVisibleLogicalRange(r); });
}
function applyLayout() {
  const heatOk = !st.cfg || (st.cfg.heatmapSymbols || ['BTCUSDT']).includes(st.symbol);
  if (st.layout === 'heat' && !heatOk) st.layout = Desk.firstTab();
  if (st.layout === 'pair' && st.cfg && st.cfg.symbols.length < 2) st.layout = 'main';
  if (!LAYOUTS[st.layout] && !Desk.userTab(st.layout)) st.layout = 'main';
  const want = LAYOUTS[st.layout] || LAYOUTS.main;                     // V35 : tes vues sont le graphique principal avec leurs éléments
  $('#desk').className = 'l' + (LAYOUTS[st.layout] ? st.layout : 'blank');
  Desk.apply();
  panels.forEach(p => p.host.classList.toggle('hide', !want.includes(p.kind)));
  const g = $('#mtfGrid');                                              // V16 : grille multi-unites ; V28 : aussi la vue « BTC + SOL »
  if (g) {
    const on = st.layout === 'mtf' || st.layout === 'pair';
    g.classList.toggle('hide', !on);
    if (on && st.page === 'desk') { if (st.layout === 'pair') MTF.showPair(st.cfg ? st.cfg.symbols.slice(0, 2) : []); else MTF.show(); } else MTF.hide();
  }
  Desk.renderTabs(); Desk.renderLegend(); setTimeout(() => Desk.pollHeat(true), 300);
  const tg = $('#tpoGrid');                                             // V17 : vue TPO
  if (tg) { tg.classList.toggle('hide', st.layout !== 'tpo'); if (st.layout === 'tpo' && st.page === 'desk') TPO.show(); else TPO.hide(); }
  const gg = $('#gexGrid');                                             // V40 : vue Gamma
  if (gg && hasMod('GEXV')) { gg.classList.toggle('hide', st.layout !== 'gex'); if (st.layout === 'gex' && st.page === 'desk') GEXV.show(); else GEXV.hide(); } else if (gg) gg.classList.toggle('hide', st.layout !== 'gex');
  document.querySelectorAll('#layouts button').forEach(b => b.classList.toggle('on', b.dataset.layout === st.layout || (b.dataset.layout === 'main' && st.layout === '1')));
  // V69 : les outils du graphique (type, indicateurs) ne sont proposés que sur les vues qui en ont un ; l'unité de temps aussi
  const chart = want.length > 0;
  document.body.dataset.view = LAYOUTS[st.layout] ? st.layout : 'user';
  ['#ctypeBtn', '#indBtn'].forEach(k => { $(k).hidden = !chart; });
  const tfs = chart || st.layout === 'pair', draws = chart || st.layout === 'tpo';                 // aucun séparateur sans bouton à côté
  $('#tfs').hidden = !tfs; $('#perBtn').hidden = !chart; ['#undoBtn', '#redoBtn'].forEach(k => { $(k).hidden = !draws; });
  [['tf', tfs], ['ind', chart], ['draw', draws]].forEach(([k, on]) => { document.querySelector(`#deskbar .vsep[data-sep="${k}"]`).hidden = !on; });
  applyRail();
  setTimeout(() => { panels.forEach(p => p.visible() && p.resetView()); st.version++; refreshAll(); }, 90);
  savePrefs();
}
// V69 : panneau de droite : une icône ouvre un panneau, la même icône le ferme (le graphique prend alors toute la largeur).
// Sur téléphone il se pose par-dessus le graphique : il est donc fermé au départ, sans toucher au choix fait sur l'ordinateur.
const smallQ = window.matchMedia('(max-width: 900px)');
const sideOn = () => smallQ.matches ? st.sideM === true : st.sideOpen;
function applyRail() {
  const open = sideOn();
  $('#deskwrap').classList.toggle('noside', !open);
  document.querySelectorAll('#rail button').forEach(b => { const on = open && b.dataset.rail === st.rail; b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
  if (hasMod('Rail')) { if (open && st.page === 'desk') Rail.show(st.rail); else Rail.hide(); }
}
function openRail(name) {
  if (!RAILS.includes(name)) return;
  const open = !(sideOn() && st.rail === name);
  if (smallQ.matches) st.sideM = open; else st.sideOpen = open;
  if (open) st.rail = name;
  applyRail(); st.version++; savePrefs();
}
smallQ.addEventListener('change', () => { if (st.cfg) applyRail(); });
function maximize(kind) {
  const solo = kind === 'main' ? 'main' : kind;
  if (st.layout === solo) st.layout = st.prevLayout && st.prevLayout !== solo ? st.prevLayout : '3';
  else { st.prevLayout = st.layout; st.layout = solo; }
  applyLayout();
}
function createPanels() {
  const desk = $('#desk');
  ['main', 'liq', 'vp'].forEach(k => { const el = document.createElement('section'); desk.appendChild(el); panels.push(new Panel(el, k)); });
  const g = document.createElement('section'); g.id = 'mtfGrid'; g.className = 'mtf hide'; desk.appendChild(g); MTF.init(window.LT, g);
  const tg = document.createElement('section'); tg.id = 'tpoGrid'; tg.className = 'tpo hide'; desk.appendChild(tg); TPO.init(window.LT, tg);
  const gg = document.createElement('section'); gg.id = 'gexGrid'; gg.className = 'gexv hide'; desk.appendChild(gg); if (hasMod('GEXV')) GEXV.init(window.LT, gg); else gg.innerHTML = modMissing('Gamma', 'gex.js');   // V40 : vue Gamma
  let sr = false, sx = false;
  panels.forEach(p => {
    p.chart.timeScale().subscribeVisibleLogicalRangeChange(r => {
      if (sr || st.hold || !r || !p.visible()) return;
      sr = true; panels.forEach(q => { if (q !== p && q.visible()) q.chart.timeScale().setVisibleLogicalRange(r); }); sr = false;
      Passe.onRange(r);                                            // V70 : près du bord gauche, les bougies plus anciennes sont demandées
    });
    p.chart.subscribeCrosshairMove(param => {                      // la croix suit la meme heure dans les autres graphiques
      if (sx || !p.visible()) return;
      sx = true;
      const bar = param.seriesData && param.seriesData.get(p.series);
      panels.forEach(q => {
        if (q === p || !q.visible()) return;
        if (!param.time || !bar) q.chart.clearCrosshairPosition(); else q.chart.setCrosshairPosition(bar.close, param.time, q.series);
      });
      sx = false;
    });
  });
}
// ---------- temps reel : flux des transactions Binance (WebSocket) directement dans le navigateur ----------
// Le prix et la bougie en cours bougent a chaque transaction ; le serveur, lui, recalcule niveaux, poches et
// alertes toutes les 10 s. Si le flux ne passe pas, secours : dernier prix demande au serveur chaque seconde.
const live = {ws: null, sym: null, price: null, t: 0, wsT: 0, src: '', bar: null, barDirty: false, dirty: false,
  retry: 0, retryTimer: null, opened: 0, panelT: 0, polling: false};
const liveFresh = () => live.price != null && live.sym === st.symbol && Date.now() - live.t < 5000;
const livePrice = d => liveFresh() ? live.price : d.price;
// V70 : variation sur 24 h d'une paire, la même partout dans la page : le prix du moment face à celui d'il y a 24 heures (/api/prices)
function change24(sym) {
  const o = ((st.ov && st.ov.symbols) || []).find(x => x.symbol === sym);
  if (!o || !(o.price > 0) || !Number.isFinite(o.change24)) return null;
  const px = sym === st.symbol && st.data && st.data.symbol === sym ? livePrice(st.data) : o.price;
  return px > 0 ? (px / o.price * (1 + o.change24 / 100) - 1) * 100 : o.change24;
}
// V70 : points d'une courbe ; `cuts` : rang des bougies où elle repart de zéro (nouveau jour, nouvelle semaine…). Le trait qui y mène est effacé :
// la bibliothèque relierait sinon l'ancienne VWAP à la nouvelle par une oblique qui n'existe pas
function linePts(times, v, cuts) {
  const out = times.map((t, i) => v && v[i] != null ? {time: t, value: v[i]} : {time: t}), at = new Set(cuts || []);
  let later = false, cut = false;
  for (let i = out.length - 1; i >= 0; i--) {
    if (out[i].value != null) { if (cut) { out[i].color = 'rgba(0,0,0,0)'; cut = false; } later = true; }
    if (later && at.has(i)) cut = true;
  }
  return out;
}
function onTick(price, tms, src) {
  if (!(price > 0)) return;
  live.price = price; live.t = Date.now(); live.src = src; live.dirty = true;
  if (live.sym === st.symbol) { MTF.onTick(price, tms); TPO.onTick(price); }
  if (hasMod('GEXV')) GEXV.onTick(price, live.sym);
  const d = st.data;
  if (!d || d.symbol !== live.sym || !st.lastBarObj) return;
  const bt = barStart(Math.floor(tms / 1000), st.tf);           // V36 : semaine et mois de calendrier
  if (bt < st.lastBar) return;                                  // transaction plus ancienne que la derniere bougie
  let b = live.bar && live.bar.time === bt ? live.bar : null;
  if (!b) b = st.lastBarObj.time === bt ? {...st.lastBarObj} : {time: bt, open: price, high: price, low: price, close: price};
  b.high = Math.max(b.high, price); b.low = Math.min(b.low, price); b.close = price;
  live.bar = b; live.barDirty = true;
}
function liveStop() {
  clearTimeout(live.retryTimer);
  if (live.ws) { const w = live.ws; live.ws = null; try { w.close(); } catch (e) { /* deja ferme */ } }
}
function liveConnect() {
  liveStop();
  if (live.sym !== st.symbol) { live.price = null; live.bar = null; }    // une reconnexion garde le dernier prix
  live.sym = st.symbol; live.wsT = 0;
  if (!st.cfg || !st.cfg.wsBase || !st.symbol) return;
  let ws;
  try { ws = new WebSocket(`${st.cfg.wsBase}/stream?streams=${st.symbol.toLowerCase()}@aggTrade`); }
  catch (e) { liveRetry(); return; }
  live.ws = ws; live.opened = Date.now();
  ws.onmessage = ev => {
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    const x = m.data || m;
    if (x.e === 'aggTrade' && x.s === live.sym) { live.wsT = Date.now(); live.retry = 0; onTick(+x.p, x.T, 'ws'); }
  };
  ws.onerror = () => { try { ws.close(); } catch (e) { /* rien */ } };
  ws.onclose = () => { if (live.ws === ws) { live.ws = null; liveRetry(); } };
}
function liveRetry() {
  clearTimeout(live.retryTimer);
  const wait = Math.min(30000, 1000 * Math.pow(2, live.retry++));
  live.retryTimer = setTimeout(liveConnect, wait);
}
async function livePoll() {                                     // secours, une fois par seconde
  if (!st.cfg || !st.cfg.wsBase || !st.symbol || live.polling) return;
  // flux ouvert mais muet depuis 15 s : on le relance
  if (live.ws && Date.now() - Math.max(live.wsT, live.opened) > 15000) { live.retry = 0; liveConnect(); }
  if (Date.now() - live.wsT < 2500) return;                     // le flux temps reel fonctionne
  live.polling = true;
  try {
    const sym = st.symbol, r = await (await fetch(`/api/price?symbol=${sym}`)).json();
    if (r.price && sym === st.symbol && Date.now() - live.wsT >= 2500) onTick(r.price, r.t, 'rest');
  } catch (e) { /* le serveur est peut-etre arrete : le statut l'indique deja */ }
  finally { live.polling = false; }
}
function liveBadge() {
  const b = $('#liveBadge');
  if (!st.cfg || !st.cfg.wsBase) { b.hidden = true; return; }
  b.hidden = false;
  const ws = Date.now() - live.wsT < 2500, rest = !ws && liveFresh();
  const txt = ws ? '● TEMPS RÉEL' : rest ? '● PRIX ~1 s' : '● DIFFÉRÉ';
  if (b.textContent !== txt) {
    b.textContent = txt;
    b.className = 'badge ' + (ws ? 'ok' : rest ? 'warn' : '');
    b.title = ws ? 'Prix et bougie en cours mis à jour à chaque transaction (flux Binance).' :
      rest ? 'Le flux temps réel ne passe pas : prix demandé chaque seconde (reconnexion automatique).' :
      'Prix mis à jour avec les niveaux (toutes les ' + st.cfg.refresh + ' s).';
  }
}
function liveRender() {                                          // appele a chaque image
  const d = st.data;
  if (!d || !liveFresh()) return;
  if (live.barDirty && live.bar && live.bar.time >= st.lastBar) {
    panels.forEach(p => p.updateBar(live.bar)); st.lastBar = Math.max(st.lastBar, live.bar.time);
    live.barDirty = false;
  }
  if (live.dirty) {
    live.dirty = false;
    Desk.tickTab(live.price);
    if (hasMod('Rail')) Rail.onPrice(live.price);
  }
}

// ---------- selection ----------
function select(sel) {
  st.sel = sel; st.version++;
  if (st.data) {
    panels.forEach(p => p.rebuildLines());
    if (hasMod('Rail')) Rail.onSelect(sel);
  }
}
document.addEventListener('click', e => {
  const z = e.target.closest('[data-zone]'), p = e.target.closest('[data-pool]'), q = e.target.closest('[data-ppool]');
  if (z) select({type: 'zone', id: z.dataset.zone});
  else if (p) select({type: 'pool', id: +p.dataset.pool});
  else if (q) select({type: 'ppool', id: +q.dataset.ppool});
});

// ---------- donnees ----------
function banner(kind, html) {
  const b = $('#banner');
  if (!kind) { b.hidden = true; b.innerHTML = ''; return; }
  b.className = kind; b.hidden = false;
  if (b.innerHTML !== html) b.innerHTML = html;
}
const NEED_API = 76;                                                   // niveau d'interface attendu du programme (server.py, API_LEVEL) : le détail par version est dans README.md
const LAUNCHER = /Mac/.test(navigator.platform || navigator.userAgent) ? 'Lancer-Terminal-Mac.command' : 'Lancer-Terminal-Windows.bat';
const serverOld = () => !!st.cfg && !(st.cfg.api >= NEED_API);
function updateBanner(d) {
  const c = st.cfg;
  if (!c) return;
  if (serverOld()) banner('bad', `<span>⚠ Le <b>programme</b> du terminal qui tourne sur ton PC est une <b>ancienne version</b> : les nouvelles pages sont arrivées, mais pas le moteur. ` +
    `<b>Ferme la fenêtre noire « Liq Terminal »</b> (ou Ctrl+C dedans), puis relance <b>${LAUNCHER}</b>.</span>`);
  else if (st.stale) banner(c.supervised ? 'warn' : 'bad', c.supervised ? '<span>Nouvelle version copiée dans le dossier du terminal : redémarrage automatique en cours…</span>'
    : `<span>⚠ Une <b>nouvelle version</b> a été copiée dans le dossier du terminal : <b>ferme la fenêtre noire « Liq Terminal »</b> puis relance <b>${LAUNCHER}</b> pour l'utiliser.</span>`);
  else if (d && d.error && d.source !== 'simulated') banner('bad', `<span>Problème de données Binance : ${esc(d.error)}</span><button data-open-settings>Tester la connexion</button>`);
  else if (!d && c.source === 'binance') banner('warn', '<span>Chargement de l\'historique Binance (la première fois : quelques minutes ; ensuite quelques secondes)…</span>');
  else if (c.source === 'simulated') banner('warn', '<span>⚠ Données <b>SIMULÉES</b> : les prix sont fictifs, c\'est pour découvrir le terminal.</span><button data-open-settings class="primary">Passer aux vraies données Binance</button>');
  else banner(null);
}
function header(d) {
  const sb = $('#srcBadge');
  sb.textContent = d.source === 'simulated' ? 'Données simulées' : 'Binance';
  sb.className = 'badge ' + (d.source === 'simulated' ? 'warn' : 'ok');
  const tb = $('#tgBadge'), ts = (st.cfg && st.cfg.telegramState) || {};
  tb.textContent = ts.error ? 'En erreur' : st.cfg && st.cfg.telegram ? 'Actif' : 'Non configuré';
  tb.className = 'badge ' + (ts.error ? 'bad' : st.cfg && st.cfg.telegram ? 'ok' : '');
  tb.title = (ts.reason || 'Configurer Telegram dans les réglages') + ' : clique pour le diagnostic.';
  const age = Math.max(0, Math.round(Date.now() / 1000 - d.lastUpdate));
  $('#status').textContent = d.error ? 'erreur' : d.lastUpdate ? `à jour, il y a ${age} s` : 'premier passage en cours…';       // V70 : 0 tant que le premier passage n'est pas fini
  $('#status').className = d.error ? 'bad' : 'muted';
  updateBanner(d);
}
// bougies du graphique : mise a jour douce (ne deplace pas la vue) ; la bougie en cours garde les extremes et la cloture du flux
function pushBars(d) {
  const key = d.symbol + '|' + d.tf, reset = key !== st.key, cs = d.candles, bar = c => ({time: c[0], open: c[1], high: c[2], low: c[3], close: c[4]});
  let bars;
  if (reset) {
    st.key = key; live.bar = null; bars = cs.map(bar);
    st.lastBar = bars.length ? bars[bars.length - 1].time : 0;
  } else {
    // V70 : depuis la dernière bougie de la lecture précédente (elle était en cours) : fermée depuis, elle prend ses valeurs officielles, et des
    // bougies manquées (ordinateur en veille) sont ajoutées. Avant, elle gardait pour toujours la mèche et la clôture du flux en direct
    let i = cs.length; while (i > 0 && cs[i - 1][0] >= Math.min(st.lastBar, st.okBar)) i--;
    i = Math.max(0, i - 2);                                                  // et les deux d'avant : Binance peut corriger une bougie juste après sa clôture
    bars = cs.slice(i).map(c => {
      let b = bar(c);
      const lb = live.bar;
      if (lb && lb.time === b.time && liveFresh()) { b = {...b, high: Math.max(b.high, lb.high), low: Math.min(b.low, lb.low), close: lb.close}; live.bar = b; }
      st.lastBar = Math.max(st.lastBar, b.time);
      return b;
    });
  }
  panels.forEach(p => p.setBars(bars, reset));
  const all = cs[cs.length - 1];
  st.okBar = all[0];
  st.lastBarObj = {time: all[0], open: all[1], high: all[2], low: all[3], close: all[4]};
  if (live.bar && live.bar.time === st.lastBarObj.time) st.lastBarObj = {...live.bar};
  if (reset) {
    document.body.classList.remove('swap');
    setTimeout(() => { if (Passe.pending(st.data)) Passe.settle(); else panels.forEach(p => p.visible() && p.resetView()); }, 150);      // V70 : une période ou une date demandée
  }
}
function apply(d) {
  if (d.liquidity && d.liquidity.extraPools && d.liquidity.extraPools.length) d.liquidity.pools = d.liquidity.pools.concat(d.liquidity.extraPools);   // N°1 et N°2 hors de la liste (affichage seul)
  st.data = d;
  if (d.now) st.clockOff = d.now - Date.now();
  if (!Passe.join(d)) st.key = null;                                      // V70 : bougies plus anciennes déjà chargées, gardées devant ; s'il manque des bougies entre les deux, on repart de zéro
  pushBars(d); header(d); panels.forEach(p => p.rebuildLines());
  if (hasMod('Rail')) Rail.onData(d);
  Desk.renderLegend(); Desk.renderTabs();
  if (needsSeries() && Vwaps.ask(st).join() !== st.vwAsk) pollVP();       // V72 : les VWAP à tracer ont changé (premier état, nouvelle semaine, nouveau mois…)
  st.version++;
}
// V46 : recolle les dernières bougies reçues à l'historique déjà affiché ; null s'il manque des bougies entre les deux. V70 : plus rien n'est
// coupé à gauche (chaque bougie garde son numéro, comme dans la bibliothèque graphique)
function mergeTail(prev, tail) {
  if (!prev || !prev.length || !tail || !tail.length) return null;
  const t0 = tail[0][0];
  let i = prev.length - 1;
  while (i >= 0 && prev[i][0] > t0) i--;
  if (i < 0 || prev[i][0] !== t0) return null;                     // la première bougie reçue doit exister dans l'historique
  return prev.slice(0, i).concat(tail);
}
let timer = null;
async function poll(again) {                                        // again : un réglage vient de changer, la lecture en route ne le connaît pas
  clearTimeout(timer);
  timer = setTimeout(poll, 2000);
  let d;
  // V46 : la page dit quelle version elle affiche déjà (« v ») : rien de neuf -> réponse de quelques octets ; du neuf -> seules les
  // dernières bougies reviennent, le reste est gardé ici. Avant : 310 Ko recalculés, renvoyés et redessinés toutes les 2 secondes.
  const mo = st.mainOpts || {}, reqKey = [st.symbol, st.tf, mo.gexScope || 'all', mo.gexSrc || 'all'].join('|');
  const have = st.data && st.data.v && st.stateKey === reqKey ? st.data : null, prev = have, me = slot('state', reqKey, again);
  if (!me) return;                                                 // V72 : la même lecture est encore en route
  try {
    const r = await fetch(`/api/state?symbol=${st.symbol}&tf=${st.tf}&gexScope=${mo.gexScope || 'all'}&gexSrc=${mo.gexSrc || 'all'}${have ? '&v=' + have.v : ''}`, me.ac ? {signal: me.ac.signal} : {});
    const boot = r.headers.get('X-Terminal-Boot');                 // le terminal a redemarre (mise a jour installee) : on recharge la page
    if (boot && st.boot && boot !== st.boot) { location.reload(); return; }
    if (boot) st.boot = boot;
    st.stale = r.headers.get('X-Terminal-Stale') === '1';             // V17.1 : nouvelle version copiee, ancien programme encore lance
    d = await r.json();
    const m2 = st.mainOpts || {};                                  // V70 : on a changé de paire ou d'unité de temps pendant la demande : cette réponse n'est plus la bonne
    if (reqKey !== [st.symbol, st.tf, m2.gexScope || 'all', m2.gexSrc || 'all'].join('|')) return;
  }
  catch (e) {
    if (quiet(e)) return;                                          // V72 : on est passé à une autre paire ou à une autre unité de temps
    $('#status').textContent = 'terminal injoignable : redémarrage en cours, ou la fenêtre du programme est fermée'; $('#status').className = 'bad'; return;
  } finally { me.end(); }
  try {
    if (d.same) {                                                  // rien de neuf : on ne recalcule ni ne redessine rien
      if (st.data && st.stateKey === reqKey) { st.data.error = d.error; if (d.now) st.clockOff = d.now - Date.now(); header(st.data); }
      return;
    }
    if (d.tail) {                                                  // seulement les dernières bougies : on les recolle à celles qu'on a
      const full = prev && st.stateKey === reqKey ? mergeTail(prev.candles, d.candles) : null;
      if (!full) { st.stateKey = null; clearTimeout(timer); timer = setTimeout(poll, 50); return; }      // trou : on redemande tout
      d.candles = full; delete d.tail;
    }
    if (d.ready) { st.stateKey = reqKey; apply(d); barsIn(); }
    else {
      const err = d.error && d.error !== 'chargement des donnees...';
      $('#status').textContent = err ? 'erreur' : 'chargement des données...';
      $('#status').className = 'muted';
      if (err) banner('bad', `<span>Données indisponibles : ${esc(d.error)}</span><button data-open-settings>Tester la connexion</button>`);
      else updateBanner(null);
    }
  } catch (e) { console.error(e); $('#status').textContent = 'erreur d\'affichage : ' + e.message; $('#status').className = 'bad'; }
}
// unité de temps du graphique ; V28 : retenue par la vue en cours (la Heatmap garde ses 5 minutes, le Graphique son heure)
function setTf(tf, aimed) {
  if (!st.cfg || !st.cfg.tfs.includes(tf)) return;
  const changed = tf !== st.tf;
  if (!aimed && changed) { Passe.drop(); Passe.keep(tf); }               // V70 : on regardait le passé : la même date reste au milieu de l'écran
  st.tf = tf; Desk.rememberTf(tf);
  document.querySelectorAll('#tfs button').forEach(x => x.classList.toggle('on', x.dataset.tf === tf));
  if (!changed) return;
  savePrefs();                                                           // V72 : retenue tout de suite (avant : la page rouverte revenait à l'ancienne unité si rien d'autre n'avait bougé)
  st.sel = null; st.data = null; st.series = null; st.vpd = null; st.bookHeat = null; st.liqMap = null; st.ind = null; document.body.classList.add('swap'); poll(); afterBars(pollRest); redraw();
}
function resetSymbolData() {
  Passe.drop();
  document.body.classList.add('swap');                                   // V69 : l'ancien graphique s'efface en attendant les bougies de la nouvelle paire
  st.flow = null;
  st.sel = null; st.data = null; st.heat = null; st.liqs = null; st.an = null; st.series = null; st.vpd = null; st.key = null; st.sig = null; st.planSig = ''; st.plans = [];
  st.bookHeat = null; st.liqMap = null; st.ind = null;
}
function buildControls(cfg) {
  st.cfg = cfg;
  if ($('#verTag')) $('#verTag').textContent = `V${cfg.version || '?'}`;      // V58.1 : version installée (menu d'état, en haut)
  if (!st.symbol && st.instTab && cfg.symbols.includes(st.instTab)) st.symbol = st.instTab;     // V28 : on reprend sur l'onglet d'instrument quitté
  if (!cfg.symbols.includes(st.symbol)) st.symbol = cfg.symbols[0];
  const sel = $('#symbol'); sel.innerHTML = cfg.symbols.map(s => `<option${s === st.symbol ? ' selected' : ''}>${s}</option>`).join('');
  sel.onchange = () => {
    st.symbol = sel.value; st.instTab = st.symbol; st.layout = Desk.wsOf(st.symbol).layout || 'main';      // V28 : chaque instrument garde sa vue
    resetSymbolData(); Desk.apply(); poll(); afterBars(() => { pollRest(); pollAnalysis(); pollSignals(); }); applyLayout(); redraw(); liveConnect(); cbConnect(); MTF.refresh(); TPO.refresh();
    if (st.page === 'quant' && hasMod('QUANTV')) QUANTV.refresh();
    if (window.Controle) Controle.onSymbol();
  };
  if (st.instTab === 'PAIR' && cfg.symbols.length >= 2) Desk.wsOf(st.symbol).layout = 'pair';      // V69 : « BTC + SOL » est une vue comme les autres
  st.instTab = st.symbol;
  Desk.tidy69();
  st.layout = Desk.wsOf(st.symbol).layout || 'main';
  const vt = Desk.viewTf();                                                      // la vue reprend son unité de temps
  if (vt && cfg.tfs.includes(vt)) st.tf = vt;
  Desk.renderTabs();
  const box = $('#tfs');
  box.innerHTML = cfg.tfs.map(t => `<button data-tf="${t}" class="${t === st.tf ? 'on' : ''}" title="${TF_TITLE[t] || t}">${TF_LABEL[t] || t}</button>`).join('');
  box.onclick = e => { const b = e.target.closest('button'); if (b) setTf(b.dataset.tf); };
  updateBanner(st.data);
  if (!live.ws || live.sym !== st.symbol || !cfg.wsBase) liveConnect();
  if (cfg.cbWs && (!cb.ws || cb.sym !== st.symbol)) cbConnect();
}

// ---------- V69 : les pages (barre du haut ; V71 : « Options »), panneau de droite, barre du graphique ----------
const PAGES = {desk: 'Graphique', quant: 'Quant', options: 'Options', macro: 'Macro', ideas: 'Idées', trades: 'Mes trades', backtest: 'Backtest'};
const OLD_PAGES = {overview: 'ideas', signals: 'ideas', history: 'ideas', analysis: 'macro'};           // adresses et pages retenues d'avant la V69
const PAGE_MOD = {quant: ['QUANTV', 'quantBox', 'qtab.js'], options: ['Opt', 'optBox', 'options.js'], macro: ['Macro', 'macroBox', 'macro.js'], ideas: ['Ideas', 'ideasBox', 'ideas.js'], trades: ['Trades', 'tradesBox', 'trades.js'], backtest: ['Backtest', 'btBox', 'backtest.js']};
const modOf = n => { try { return new Function('return typeof ' + n + ' !== "undefined" ? ' + n + ' : null')(); } catch (e) { return null; } };
function navigate(page, sub) {
  if (OLD_PAGES[page]) { page = OLD_PAGES[page]; sub = ''; }
  if (!PAGES[page]) page = 'desk';
  st.page = page; st.sub = sub || '';
  document.body.dataset.page = page;
  document.querySelectorAll('.page').forEach(p => p.hidden = p.dataset.page !== page);
  document.querySelectorAll('#nav a, #botnav a').forEach(a => { const on = a.dataset.nav === page; a.classList.toggle('on', on); if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  const desk = page === 'desk';
  if (desk) setTimeout(() => { syncRange(); refreshAll(); }, 60);
  if (desk && st.layout === 'mtf') MTF.show(); else if (desk && st.layout === 'pair') MTF.showPair(st.cfg ? st.cfg.symbols.slice(0, 2) : []); else MTF.hide();
  if (desk && st.layout === 'tpo') TPO.show(); else TPO.hide();
  if (hasMod('GEXV')) { if (desk && st.layout === 'gex') GEXV.show(); else GEXV.hide(); }
  applyRail();
  Object.entries(PAGE_MOD).forEach(([k, [name]]) => { const m = modOf(name); if (m) { if (k === page) m.show(st.sub); else if (m.hide) m.hide(); } });
  if (!desk) window.scrollTo(0, 0);
  try { localStorage.setItem('liqPage', page); } catch (e) { /* rien */ }
}
function routeFromHash() {
  const m = /^#\/([a-z]+)(?:\/([a-z0-9]+))?/.exec(location.hash);
  if (m) navigate(m[1], m[2]);
  else { let saved = null; try { saved = localStorage.getItem('liqPage'); } catch (e) { /* rien */ } navigate((saved || 'desk').split('/')[0]); }
}
window.addEventListener('hashchange', routeFromHash);
$('#layouts').onclick = e => { const b = e.target.closest('button[data-layout]'); if (b) { Desk.rememberTf(st.tf); st.layout = b.dataset.layout; Desk.onLayout(st.layout); applyLayout(); } };
$('#rail').onclick = e => { const b = e.target.closest('button[data-rail]'); if (b) openRail(b.dataset.rail); };
$('#instTabs').onclick = e => { const b = e.target.closest('button[data-inst]'); if (b) Desk.setTab(b.dataset.inst); };
// les icônes de la page viennent de viz.js : une seule collection, dessinée au même trait
function icons(root) { (root || document).querySelectorAll('[data-ic]:not([data-icd])').forEach(el => { el.dataset.icd = '1'; el.insertAdjacentHTML('afterbegin', VIZ.icon(el.dataset.ic, 18)); }); }
// petit menu accroché à un bouton (type de graphique…) : un clic ailleurs ou Échap le ferme
let pop = null;
function closePop() { if (!pop) return; pop.el.remove(); pop.btn.classList.remove('open'); pop = null; }
function popMenu(btn, html, onPick, cls) {
  const again = pop && pop.btn === btn; closePop(); if (again) return;
  const el = document.createElement('div'), r = btn.getBoundingClientRect();
  el.className = 'umenu ' + (cls || ''); el.innerHTML = html; document.body.appendChild(el);
  el.style.top = Math.round(r.bottom + 6) + 'px'; el.style.maxHeight = Math.max(160, Math.round(innerHeight - r.bottom - 18)) + 'px'; el.style.left = Math.round(Math.max(8, Math.min(r.left, innerWidth - el.offsetWidth - 8))) + 'px';
  el.addEventListener('click', e => { const b = e.target.closest('button'); if (b && onPick(b) !== false) closePop(); });
  btn.classList.add('open'); pop = {el, btn};
}
document.addEventListener('mousedown', e => { if (pop && !pop.el.contains(e.target) && !pop.btn.contains(e.target)) closePop(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closePop(); });
// type de graphique et couleurs des bougies
const THEMES = [['nuit', 'Bleu et blanc', '#4f93ff', '#e3e7f0'], ['classique', 'Vert et rouge', '#14b39c', '#f2415a']];
function setType(k) {
  if (!Panel.TYPES.some(t => t[0] === k)) return;
  st.ctype = k; panels.forEach(p => p.paintType()); st.version++; savePrefs(); paintTypeBtn();
}
function paintTypeBtn() { const t = Panel.TYPES.find(x => x[0] === st.ctype) || Panel.TYPES[0], b = $('#ctypeBtn'); b.innerHTML = VIZ.icon(t[2], 18); b.title = `Type de graphique : ${t[1].toLowerCase()}`; }
$('#ctypeBtn').onclick = e => popMenu(e.currentTarget, `<h5>Type de graphique</h5>${Panel.TYPES.map(([k, l, ic]) => `<button data-ct="${k}" class="${st.ctype === k ? 'on' : ''}">${VIZ.icon(ic, 18)}<span>${l}</span></button>`).join('')}` +
  `<h5>Couleurs des bougies</h5>${THEMES.map(([k, l, a, b]) => `<button data-th="${k}" class="${st.theme === k ? 'on' : ''}"><span class="duo"><i style="background:${a}"></i><i style="background:${b}"></i></span><span>${l}</span></button>`).join('')}`,
  b => { if (b.dataset.ct) setType(b.dataset.ct); else if (b.dataset.th) { st.theme = b.dataset.th; savePrefs(); applyTheme(); } }, 'tmenu');
// annuler / rétablir : la pile est celle des dessins (dessins.js prévient quand elle change)
$('#undoBtn').onclick = () => { if (hasMod('Dessins')) Dessins.undo(); };
$('#redoBtn').onclick = () => { if (hasMod('Dessins')) Dessins.redo(); };
window.addEventListener('dessins-pile', e => { $('#undoBtn').disabled = !e.detail.u; $('#redoBtn').disabled = !e.detail.r; });
// plein écran : la barre du haut disparaît, le graphique et ses outils restent
$('#fullBtn').onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => toast('Le navigateur a refusé le plein écran.')); };
document.addEventListener('fullscreenchange', () => { document.body.classList.toggle('fs', !!document.fullscreenElement); $('#fullBtn').title = document.fullscreenElement ? 'Quitter le plein écran (Échap)' : 'Plein écran'; st.version++; });
// image du graphique : tous les calques visibles réunis (bougies, éléments, dessins), avec la paire et l'heure en titre
function shotCanvas() {
  const desk = $('#desk'), R = desk.getBoundingClientRect(), k = Math.max(2, window.devicePixelRatio || 1), head = 36;
  const cv = document.createElement('canvas'); cv.width = Math.round(R.width * k); cv.height = Math.round((R.height + head) * k);
  const c = cv.getContext('2d'); c.scale(k, k); c.fillStyle = '#0b0e15'; c.fillRect(0, 0, R.width, R.height + head);
  const z = x => { let n = 0; for (let e = x; e && e !== desk; e = e.parentElement) { const v = parseInt(getComputedStyle(e).zIndex, 10); if (Number.isFinite(v)) n += v; } return n; };
  [...desk.querySelectorAll('canvas')].map((x, i) => ({x, i, r: x.getBoundingClientRect(), z: z(x)})).filter(o => o.r.width > 1 && o.r.height > 1 && getComputedStyle(o.x).visibility !== 'hidden')
    .sort((a, b) => a.z - b.z || a.i - b.i).forEach(o => { try { c.drawImage(o.x, o.r.left - R.left, o.r.top - R.top + head, o.r.width, o.r.height); } catch (e) { /* calque vide */ } });
  c.fillStyle = '#e8ebf2'; c.font = '600 15px Inter, sans-serif'; c.textBaseline = 'middle';
  const t = `${st.symbol.replace('USDT', '')} / USDT`; c.fillText(t, 14, head / 2 + 1);
  const w = c.measureText(t).width; c.fillStyle = '#8b95a9'; c.font = '500 13px Inter, sans-serif';
  c.fillText(`${TF_LABEL[st.tf] || st.tf}  ·  ${st.data ? fmtP(livePrice(st.data)) : ''}  ·  ${timeFr(Date.now())}`, 26 + w, head / 2 + 1);
  c.textAlign = 'right'; c.fillText('Liq Terminal', R.width - 14, head / 2 + 1);
  return cv;
}
$('#snapBtn').onclick = () => {
  if (!document.querySelector('#desk canvas')) return;
  shotCanvas().toBlob(b => {
    if (!b) return;
    const a = document.createElement('a'); a.href = URL.createObjectURL(b);
    a.download = `${st.symbol.replace('USDT', '')}-${st.tf}-${new Date().toISOString().slice(0, 16).replace(/[T:]/g, '-')}.png`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    toast('Image du graphique enregistrée dans tes téléchargements.');
  }, 'image/png');
};
// « / » ouvre les indicateurs, comme sur TradingView
document.addEventListener('keydown', e => {
  if (e.key !== '/' || e.ctrlKey || e.metaKey || e.altKey || st.page !== 'desk' || /^(INPUT|TEXTAREA|SELECT)$/.test((e.target || {}).tagName) || (e.target && e.target.isContentEditable) || !M.hidden) return;
  e.preventDefault(); Desk.openChooser('all');
});

// ---------- carte de chaleur, liquidations reelles, VWAP / volume profiles : recuperation ----------
let heatTimer = null, liqTimer = null, vpTimer = null;
async function pollHeat() {
  clearTimeout(heatTimer);
  if (!needs('liq')) return;
  heatTimer = setTimeout(pollHeat, 45000);
  try {
    const sym = st.symbol, h = await once('heat', sym + '|' + st.liqOpts.hours, `/api/heat?symbol=${sym}&hours=${st.liqOpts.hours}`);
    if (sym !== st.symbol || !h.ready) return;
    const dec = b64 => Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    h.L = dec(h.long); h.S = dec(h.short); h.img = buildHeatImage(h);
    st.heat = h; st.version++;
  } catch (e) { /* le serveur repondra au prochain essai */ }
}
async function pollLiqs() {
  clearTimeout(liqTimer);
  if (!needs('liq')) return;
  liqTimer = setTimeout(pollLiqs, 8000);
  try { const sym = st.symbol, r = await once('liqs', sym, `/api/liqs?symbol=${sym}&hours=24`); if (sym === st.symbol) { st.liqs = r; st.version++; } } catch (e) { /* rien */ }
}
// V72 : seules les courbes dessinées sont demandées : D, W, M, Q, Y (VWAP des périodes) et A (VWAP ancrés) selon les éléments affichés, plus les
// VWAP importants (« bands »). Avant : toutes, à chaque changement, soit 290 Ko dont rien n'était dessiné.
function curveKinds() {
  const o = st.mainOpts, g = st.vpOpts, main = needs('main'), grid = needs('vp');
  return ['D', 'W', 'M', 'Q', 'Y'].filter(k => (main && o[Vwaps.SOLO[k]]) || (grid && g['v' + k])).concat((main && o.avwap) || (grid && g.avwap) ? ['A'] : []);
}
async function pollVP(again) {
  clearTimeout(vpTimer);
  if (!needsSeries()) return;
  vpTimer = setTimeout(pollVP, 20000);
  try {
    const sym = st.symbol, tf = st.tf, want = Vwaps.ask(st), bands = [...new Set([...(st.mainOpts.vwapb ? st.mainOpts.vbK || [] : []), ...want])].join(',');      // V61 : VWAP ancrés avec bandes demandés ; V72 : et les VWAP importants
    st.vwAsk = want.join();
    const only = curveKinds().join(','), sk = [sym, tf, bands, only].join('|'), hv = st.series && st.series.v && st.seriesKey === sk ? '&v=' + st.series.v : '';   // V46 : courbes inchangées -> réponse vide
    const [S, V] = await Promise.all([bands || only ? once('series', sk, `/api/series?symbol=${sym}&tf=${tf}${hv}${bands ? '&bands=' + bands : ''}&only=${only || '-'}`, again) : null,
      once('vp', sym + '|' + tf, `/api/vp?symbol=${sym}&tf=${tf}`, again)]);
    if (sym !== st.symbol || tf !== st.tf) return;
    if (S && !S.same) { S.stampN = ++st.serN; st.series = S; st.seriesKey = sk; Desk.vwapStatus(); }
    st.vpd = V;
    if (V.ready && !V.profiles.find(p => p.id === st.vpFocus)) st.vpFocus = V.profiles[0] ? V.profiles[0].id : null;
    st.version++;
  } catch (e) { /* rien */ }
}

// V69 : profils de la vue Grille et dates d'ancrage des VWAP (avant : onglet VP du panneau de texte). Un clic ajoute ou retire.
const specKey = s => s.kind === 'auto' ? 'auto' : s.kind === 'rolling' ? 'r' + s.days : s.kind === 'since' ? 's' + s.date : `p${s.period}${s.back || 0}`;
const specText = s => s.kind === 'auto' ? 'Automatique, selon l\'unité de temps' : s.kind === 'rolling' ? (s.days >= 730 ? `${Math.round(s.days / 365.25)} dernières années` : `${s.days} derniers jours`) : s.kind === 'since' ? (s.date <= '2010-07-17' ? 'Tout l\'historique' : `Depuis le ${s.date.split('-').reverse().join('/')}`) :
  ({day: ['Aujourd\'hui', 'Veille'], week: ['Semaine en cours', 'Semaine dernière'], month: ['Mois en cours', 'Mois dernier'], quarter: ['Trimestre en cours', 'Trimestre dernier'], year: ['Année en cours', 'Année dernière']}[s.period] || [s.period, s.period])[s.back ? 1 : 0] + (s.back > 1 ? ` (−${s.back})` : '');
const VP_CHOICES = [{kind: 'auto'}, ...[7, 30, 90, 180, 365, 730, 1460, 2920].map(days => ({kind: 'rolling', days})), {kind: 'since', date: '2010-07-17'}, ...[['week', 0], ['week', 1], ['month', 0], ['month', 1], ['quarter', 0], ['year', 0], ['year', 1]].map(([period, back]) => ({kind: 'period', period, back}))];
async function saveVP(specs, anchors) {
  try { const r = await api('/api/vps', {specs, anchors}); if (st.vpd) { st.vpd.specs = r.specs; st.vpd.anchors = r.anchors; } await pollVP(true); poll(true); return true; }
  catch (e) { toast(e.message); return false; }
}
function vpMenu(btn) {
  const V = st.vpd; if (!V || !V.ready) { toast('Profils en cours de lecture…'); return; }
  const on = new Set(V.specs.map(specKey)), all = [...VP_CHOICES, ...V.specs.filter(s => !VP_CHOICES.some(c => specKey(c) === specKey(s)))];
  popMenu(btn, '<h5>Profils de volume affichés</h5>' + all.map(s => `<button type="button" data-k="${specKey(s)}" class="${on.has(specKey(s)) ? 'on' : ''}">${VIZ.icon(on.has(specKey(s)) ? 'check' : 'plus', 15)}${esc(specText(s))}</button>`).join(''), b => {
    const k = b.dataset.k, cur = st.vpd.specs, next = on.has(k) ? cur.filter(s => specKey(s) !== k) : [...cur, all.find(s => specKey(s) === k)];
    if (!next.length) { toast('Il en faut au moins un'); return; }
    saveVP(next, st.vpd.anchors);
  });
}
document.addEventListener('click', e => { const b = e.target.closest('[data-vpedit]'); if (b) vpMenu(b); });

// V50 : profils de volume longs (trimestre, année, mois et année précédents, tout l'historique), demandés seulement quand ils sont
// affichés, puis relus toutes les minutes (ils bougent lentement). Les profils du jour, de la semaine et du mois restent dans l'état.
let xprofTimer = null;
async function pollXProf() {
  clearTimeout(xprofTimer);
  const kinds = Panel.longKinds(st.mainOpts);
  if (!kinds.length || !needs('main')) { st.xprof = null; return; }
  xprofTimer = setTimeout(pollXProf, 60000);
  // V70 : « tout l'historique » : activité relative ou dollars ; lignes égales en pourcentage quand l'échelle est logarithmique
  const whole = kinds.includes('A') ? `&mode=${st.mainOpts.vpCount === 'usd' ? 'usd' : 'rel'}${Passe.isLog() ? '&log=1' : ''}` : '';
  const sym = st.symbol, key = sym + '|' + kinds.join(',') + whole;
  if (pollXProf.key === key && Date.now() - pollXProf.at < 4000) return;     // même demande il y a moins de 4 s (démarrage) : inutile
  pollXProf.key = key; pollXProf.at = Date.now();
  try {
    const r = await once('xprof', key, `/api/profiles?symbol=${sym}&kinds=${kinds.join(',')}${whole}`);
    if (sym !== st.symbol || !r.ready || pollXProf.key !== key) return;
    st.xprof = {symbol: sym, profiles: r.profiles || {}}; st.version++;
  } catch (e) { /* rien : la prochaine lecture réessaie */ }
}

// V67 : profils du comptant et niveaux clés comparés à ceux des perpétuels (/api/spotprofiles), quand le graphique les montre
let sprofTimer = null;
async function pollSpotProf() {
  clearTimeout(sprofTimer);
  const o = st.mainOpts || {}, kinds = Panel.profKinds(o).filter(k => k !== 'A');
  const ks = o.spk && !kinds.length ? ['D', 'W'] : kinds;
  if (!needs('main') || !ks.length || !(o.spk || ['spot', 'both'].includes(o.vpMkt))) { st.sprof = null; return; }
  const sym = st.symbol;
  try {
    const r = await once('sprof', sym + '|' + ks.join(), `/api/spotprofiles?symbol=${sym}&kinds=${ks.join(',')}`);
    if (sym !== st.symbol) return;
    st.sprof = {symbol: sym, ...r}; st.version++;
    sprofTimer = setTimeout(pollSpotProf, r.ready ? 30000 : 3000);          // première lecture du comptant en cours : on revient vite
  } catch (e) { if (!quiet(e)) sprofTimer = setTimeout(pollSpotProf, 10000); }
}

// ---------- V15 : flux d'ordres (carnet aligne sur les prix, gros ordres, vitesse du ruban, latence) ----------
let flowTimer = null;
async function pollFlow() {
  clearTimeout(flowTimer);
  const o = st.mainOpts, main = panels.find(p => p.kind === 'main');
  const per = o.big ? Carnet.bigPer(st.tf) : 0, flow = o.dom || per, walls = o.walls || o.dom;                   // V72 : les murs, relus toutes les 5 secondes ; les gros ordres, une somme par bougie
  if (!st.cfg || !needs('main') || !(flow || walls) || !main || !main.visible() || document.hidden) { flowTimer = setTimeout(pollFlow, 1500); return; }
  flowTimer = setTimeout(pollFlow, o.dom ? 400 : flow ? 2000 : 5000);
  const g = main.flowGeom(), sym = st.symbol;
  if (!g || !st.data) return;
  const cs = st.data.candles, since = cs.length ? cs[Math.max(0, cs.length - 3000)][0] * 1000 : 0;      // V70 : pas les bougies remontées du passé (aucun ordre n'y est connu)
  try {
    const ask = walls && (!st.walls || st.walls.symbol !== sym || Date.now() - (st.walls.at || 0) > 4500);
    const f = await once('flow', [sym, st.tf, !!o.dom, per].join('|'), `/api/flow?symbol=${sym}&step=${g.step}&rows=${o.dom ? g.rows : 4}&center=${g.center}${o.dom ? `&hours=${Carnet.hoursOf(st.tf)}` : ''}${per ? `&per=${per}&min=${Panel.bigMinUsd(st)}&since=${since}` : ''}${ask ? '&walls=1' : ''}`);
    if (sym !== st.symbol) return;
    f.bigPer = per; st.flow = f; st.version++;
    if (f.walls) st.walls = {...f.walls, at: Date.now()};
    if (f.walls || per) Desk.flowStatus();
  } catch (e) { /* le serveur repondra au prochain essai */ }
}
const fmtQty = q => q == null || isNaN(q) ? '-' : q >= 1e9 ? (q / 1e9).toFixed(1).replace('.', ',') + 'Md' : q >= 1e6 ? (q / 1e6).toFixed(1).replace('.', ',') + 'M' : q >= 1e4 ? Math.round(q / 1e3) + 'k' : q >= 1e3 ? (q / 1e3).toFixed(1).replace('.', ',') + 'k'
  : q >= 100 ? String(Math.round(q)) : q >= 10 ? q.toFixed(1).replace('.', ',') : q >= 1 ? q.toFixed(2).replace('.', ',') : q.toFixed(3).replace('.', ',');
const fmtUsdShort = v => v >= 1e6 ? (v / 1e6).toFixed(v >= 1e7 ? 0 : 1).replace('.', ',') + 'M' : v >= 1e3 ? Math.round(v / 1e3) + 'k' : String(Math.round(v || 0));
// ouvre une unite de la grille multi-unites dans le graphique principal (carnet, poches, zones…)
function openTf(tf) {
  if (!st.cfg || !st.cfg.tfs.includes(tf)) return;
  st.layout = 'main'; Desk.rememberTf(tf); Desk.onLayout('main'); applyLayout();       // V72 : la vue Graphique, avec cette unité, retenue comme si on l'avait choisie dans la barre
}
function applyTheme() {
  document.body.classList.toggle('theme-nuit', st.theme === 'nuit');
  paintTypeBtn();
  panels.forEach(p => p.applyTheme());
  MTF.applyTheme(); TPO.redraw();
  st.version++;
}

// ---------- Coinbase en direct (meme marche que le graphique TradingView en USD) ----------
const cb = {ws: null, price: null, t: 0, sym: null, retry: 0, timer: null};
function cbConnect() {
  clearTimeout(cb.timer);
  if (cb.ws) { const w = cb.ws; cb.ws = null; try { w.close(); } catch (e) { /* deja ferme */ } }
  const url = st.cfg && st.cfg.cbWs;
  if (!url || !st.symbol) return;
  if (cb.sym !== st.symbol) { cb.price = null; }
  cb.sym = st.symbol;
  const product = st.symbol.replace(/USDT$/, '') + '-USD';
  let ws;
  try { ws = new WebSocket(url); } catch (e) { return; }
  cb.ws = ws;
  ws.onopen = () => ws.send(JSON.stringify({type: 'subscribe', product_ids: [product], channels: ['ticker']}));
  ws.onmessage = ev => { try { const m = JSON.parse(ev.data); if (m.type === 'ticker' && m.product_id === product && m.price) { cb.price = +m.price; cb.t = Date.now(); cb.retry = 0; } } catch (e) { /* ignore */ } };
  ws.onerror = () => { try { ws.close(); } catch (e) { /* rien */ } };
  ws.onclose = () => { if (cb.ws === ws) { cb.ws = null; cb.timer = setTimeout(cbConnect, Math.min(30000, 1000 * Math.pow(2, cb.retry++))); } };
}
// V69 : écart entre Coinbase (dollars, clients américains) et Binance, lu par le panneau Marché ; null si rien de fiable
function cbGap() {
  if (!st.cfg || !st.cfg.cbWs || cb.price == null || Date.now() - cb.t > 20000 || !st.data) return null;
  const ref = livePrice(st.data), d = cb.price - ref;
  return Math.abs(d) / ref > 0.03 ? null : {price: cb.price, pct: d / ref * 100};                         // écart > 3 % : mauvais produit ou donnée périmée
}

// ---------- analyse (biais, macro, dominance) ----------
let anTimer = null;
async function pollAnalysis() {
  clearTimeout(anTimer);
  anTimer = setTimeout(pollAnalysis, 15000);
  if (!st.symbol) return;
  try {
    const sym = st.symbol, an = await once('analysis', sym, `/api/analysis?symbol=${sym}`);
    if (sym !== st.symbol || !an.ready) return;
    st.an = an; riskChip();
    if (hasMod('Rail')) Rail.onAnalysis(an);
    if (hasMod('Macro')) Macro.onAnalysis(an);
  } catch (e) { /* le prochain passage réessaiera ; les panneaux disent eux-mêmes ce qui manque */ }
}
// V69 : la prochaine annonce majeure, seulement quand elle approche (24 heures) ou vient de tomber (30 minutes)
function riskChip() {
  const el = $('#riskChip'), r = st.an && st.an.macro && st.an.macro.risk;
  const mins = r ? (r.t - Date.now()) / 60000 : null;
  if (mins == null || mins < -30 || mins > 1440) { el.hidden = true; return; }
  const tm = Math.round(Math.abs(mins)), name = VIZ.evBrief(r) + (mins >= 0 ? ' dans' : ' il y a'), txt = (tm >= 60 ? Math.floor(tm / 60) + ' h ' + String(tm % 60).padStart(2, '0') : tm + ' min');
  el.hidden = false; el.className = 'chipb ' + (mins <= 90 ? 'danger' : 'attention');
  if (el.dataset.t !== name + txt) { el.dataset.t = name + txt; el.innerHTML = VIZ.icon('bell', 15) + `<span><u>${esc(name)}</u> ${esc(txt)}</span>`; }
  el.title = `${VIZ.evName(r)} : annonce économique majeure, le marché bouge souvent fort autour. Clique pour ouvrir la page Macro.`;
}
$('#riskChip').onclick = () => { location.hash = '#/macro'; };

// ---------- idees de trade ----------
let sigTimer = null;
// V25.3 : sur le graphique, les idées ENVOYÉES (niveaux figés, à partir de la bougie où elles sont parties).
const OPEN_ST = ['pending', 'active', 'tp1'], RECENT_MS = 2 * 3600e3;
// V26 : chaque trait se masque ou se réaffiche, idée par idée (choix gardé). V28 (moins de bruit) : par défaut, seulement les idées en
// cours, et celles exécutées puis terminées depuis moins de 2 heures (pour voir leur résultat) ; un ordre jamais exécuté disparaît dès
// qu'il expire. Toute idée se réaffiche à la demande (élément « Idées envoyées » de la fenêtre « Indicateurs »).
function planVisible(t, now = Date.now()) {
  if (st.planHide.includes(t.id)) return false;
  return st.planShow.includes(t.id) || OPEN_ST.includes(t.status) || (!!t.filledAt && (t.endAt || t.closedAt || 0) > now - RECENT_MS);
}
function activePlans() {
  const sig = st.sig;
  if (!st.planOn || !sig || !sig.desk) return [];
  const now = Date.now();
  return (sig.desk.trades || []).filter(t => t.symbol === st.symbol && t.mode !== 'alerte' && planVisible(t, now))
    .slice(0, 8).map(t => ({kind: 'sent', key: t.id, symbol: t.symbol, side: t.side, entry: t.entry, stop: t.stop, tp1: t.tp1, tp2: t.tp2, score: t.score,
      solo: !!t.solo, until: t.until, created: t.created, n: t.n, status: t.status, result: t.result, end: t.status === 'closed' ? (t.endAt || t.closedAt) : null, sentOk: t.sent !== false}));
}
function updatePlan() {
  const ps = activePlans(), k = ps.map(p => [p.key, p.kind, p.status, p.entry, p.stop, p.tp1, p.tp2].join()).join('|');
  if (k !== st.planSig) { st.planSig = k; st.plans = ps; st.version++; panels.forEach(x => x.sig = ''); syncAllTools(); }
}
function togglePlan(id) {                                              // idée envoyée : masquer si elle est dessinée, sinon l'afficher
  const t = ((st.sig && st.sig.desk && st.sig.desk.trades) || []).find(x => x.id === id);
  const shown = st.planOn && t && planVisible(t);
  st.planHide = st.planHide.filter(x => x !== id); st.planShow = st.planShow.filter(x => x !== id);
  (shown ? st.planHide : st.planShow).push(id);
  if (!shown) st.planOn = true;
  savePrefs(); syncAllTools(); updatePlan();
}
function planReset() { st.planHide = []; st.planShow = []; st.planOn = true; savePrefs(); syncAllTools(); updatePlan(); }
// V69 : en haut, seulement une idée envoyée et encore ouverte (toutes paires confondues), avec son résultat du moment
function sigChip() {
  const el = $('#sigChip'), open = ((st.sig && st.sig.desk && st.sig.desk.trades) || []).filter(t => t.mode !== 'alerte' && OPEN_ST.includes(t.status));
  if (!open.length) { el.hidden = true; return; }
  const t = open.find(x => x.symbol === st.symbol) || open[0], buy = t.side === 'long', n = open.length;
  const o = ((st.ov && st.ov.symbols) || []).find(x => x.symbol === t.symbol), px = t.symbol === st.symbol && st.data ? livePrice(st.data) : o && o.price;
  const g = px && t.status !== 'pending' ? (px / t.entry - 1) * 100 * (buy ? 1 : -1) : null;
  el.hidden = false; el.className = 'chipb ' + (g == null || Math.abs(g) < 0.05 ? '' : g >= 0 ? 'up' : 'dn');
  el.innerHTML = VIZ.icon('ideas', 15) + `<span><u>${buy ? 'Achat' : 'Vente'} ${esc(t.symbol.replace('USDT', ''))}</u>${g == null ? ' en attente' : ' ' + VIZ.pct(g)}</span>${n > 1 ? `<i class="n">+${n - 1}</i>` : ''}`;
  el.title = `Idée envoyée le ${parisAt(t.created)} : entrée ${fmtP(t.entry)}, stop ${fmtP(t.stop)}. Clique pour la suivre.`;
}
$('#sigChip').onclick = () => { location.hash = '#/ideas'; };
// V69 : la barre du haut ne coupe jamais un prix. S'il manque de la place, elle retire dans l'ordre : la variation des autres paires, le texte
// de l'état, le prix des autres paires, le détail des pastilles, les icônes du menu, puis la pastille de l'idée (mesuré, donc juste à toutes les largeurs).
let topKey = '';
function fitTop(force) {
  const top = $('#top'), box = $('#instTabs'), gap = top && top.querySelector('.spacer');
  if (!top || !box || !gap) return;
  const key = top.clientWidth + '|' + [...top.querySelectorAll('.pairs button, .chipb, #hStatusTxt')].map(e => e.hidden ? '-' : e.textContent.length + (e.classList.contains('on') ? 'o' : '')).join();
  if (key === topKey && !force) return;
  topKey = key;
  const steps = [];
  top.dataset.fit = '';
  while (steps.length < 7 && innerWidth > 900 && (box.scrollWidth > box.clientWidth + 1 || gap.offsetWidth < 12)) { steps.push(steps.length + 1); top.dataset.fit = steps.join(' '); }
}
if (typeof MutationObserver !== 'undefined') new MutationObserver(() => requestAnimationFrame(() => fitTop())).observe($('#top'), {childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['hidden']});
window.addEventListener('resize', () => fitTop());
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => fitTop(true));
async function pollSignals(again) {
  clearTimeout(sigTimer);
  sigTimer = setTimeout(pollSignals, 6000);
  if (!st.symbol) return;
  try {
    const sym = st.symbol, r = await once('signals', sym, `/api/signals?symbol=${sym}`, again);
    if (sym !== st.symbol) return;
    st.sig = r; sigChip(); updatePlan();
    if (hasMod('Rail')) Rail.onSignals(r);
    if (hasMod('Ideas')) Ideas.onSignals(r);
  } catch (e) { /* le prochain passage reessaiera */ }
}

// ---------- reglages ----------
const M = $('#modal');
// V23 : etat des transactions exactes (une ligne par paire)
function renderFpState(tr, source) {
  const el = $('#fpState');
  if (!el) return;
  if (source !== 'binance') { el.textContent = 'Disponible avec les vraies données Binance.'; return; }
  const rows = Object.values(tr || {});
  if (!rows.length) { el.textContent = 'Désactivé.'; return; }
  el.innerHTML = rows.map(t => {
    const base = String(t.symbol || '').replace(/USDT$/, '') + (t.market === 'spot' ? ' spot' : '');
    if (t.kind === 'hist') return `<b>${base}${t.market === 'perp' ? ' perpétuel' : ''}</b> · historique du flux par taille : ${t.complete}/${t.days} jours` +
      (t.current ? ` · archive du ${t.current}` : '') + ` · ${t.mb || 0} Mo` + (t.error ? ` · <span class="dn">${String(t.error).replace(/[<>&]/g, '')}</span>` : '');
    const today = t.today != null ? Math.round(t.today * 100) + ' %' : '—';
    const err = t.error ? ` · <span class="dn">${String(t.error).replace(/[<>&]/g, '')}</span>` : '';
    return `<b>${base}</b> : ${t.complete}/${t.days} jours complets, aujourd'hui ${today}` +
      (t.current ? ` · téléchargement du ${t.current}` : '') + (t.behindSec != null && t.behindSec > 120 ? ` · rattrapage (${Math.round(t.behindSec / 60)} min de retard)` : '') +
      (t.step ? ` · pas de ${t.step} $${t.exactPrices ? ' (chaque prix exact)' : ''}` : '') + ` · ${t.mb || 0} Mo` + err;
  }).join('<br>');
}

function toast(msg) { const t = $('#toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 4500); }
// V36 : partie « Mêmes réglages sur tous tes ordinateurs » des Réglages
function renderSync(r) {
  if (!r) { $('#syncInfo').textContent = 'Le terminal lancé est trop ancien pour cette option : redémarre-le.'; return; }
  const cands = r.candidates || [], known = cands.some(c => c.path === r.syncDir);
  $('#syncPick').innerHTML = `<option value="">Aucun : seulement sur cet ordinateur</option>` +
    cands.map(c => `<option value="${esc(c.path)}"${c.path === r.syncDir ? ' selected' : ''}>${esc(c.label)} · ${esc(c.path)}</option>`).join('') +
    `<option value="__other"${r.syncDir && !known ? ' selected' : ''}>Autre dossier…</option>`;
  $('#syncOtherBox').hidden = !(r.syncDir && !known);
  if (r.syncDir && !known) $('#syncOther').value = r.syncDir;
  const when = e => e ? `le ${parisAt(e.t)} sur ${e.mine ? 'cet ordinateur' : `ton autre ordinateur (${esc(e.from || '?')})`}` : ': jamais';
  $('#syncState').textContent = !r.syncDir ? 'sur cet ordinateur seulement' : r.error || !r.syncOk ? '✗ dossier inaccessible' : '✓ synchronisé';
  $('#syncState').className = !r.syncDir ? '' : r.error || !r.syncOk ? 'dn' : 'up';
  $('#syncInfo').innerHTML = `Cet ordinateur : <b>${esc(r.device)}</b> · page modifiée ${when(r.ui)} · réglages modifiés ${when(r.env)}` +
    (r.syncFile ? `<br>Fichier partagé : <code>${esc(r.syncFile)}</code>` : '') + (r.error ? `<br><span class="dn">${esc(r.error)}</span>` : '') +
    (!cands.length ? '<br>Aucun dossier de cloud trouvé sur cet ordinateur : installe iCloud, Google Drive, OneDrive ou Dropbox, ou choisis « Autre dossier… ».' : '');
}
async function syncSettings() {
  $('#syncRes').textContent = '';
  try { await syncPush(true); renderSync(await api('/api/prefs')); } catch (e) { renderSync(null); }
}
$('#syncPick').onchange = () => { $('#syncOtherBox').hidden = $('#syncPick').value !== '__other'; };
$('#syncUse').onclick = async () => {
  const v = $('#syncPick').value, dir = v === '__other' ? $('#syncOther').value.trim() : v;
  $('#syncRes').textContent = 'enregistrement…';
  try {
    await syncPush(true);
    const r = await api('/api/prefs/syncdir', {dir});
    renderSync(r);
    $('#syncRes').textContent = dir ? 'dossier enregistré : fais la même chose sur ton autre ordinateur' : 'synchronisation arrêtée';
    if (r.uiData && r.ui && !r.ui.mine && r.ui.t > (+lsGet('liqPrefsT') || 0)) { syncApply(r.uiData); lsSet('liqPrefsT', String(r.ui.t)); toast('Réglages repris de ton autre ordinateur : rechargement…'); setTimeout(() => location.reload(), 900); }
    else if (r.envApplied) setTimeout(() => location.reload(), 900);
  } catch (e) { $('#syncRes').textContent = '✗ ' + (e.message || e); }
};
$('#syncExport').onclick = async () => {
  try {
    await syncPush(true);
    const doc = await api('/api/prefs/export'), a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], {type: 'application/json'}));
    a.download = `liq-terminal-reglages-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    $('#syncRes').textContent = 'fichier téléchargé : ouvre-le sur l\'autre ordinateur avec « Importer un fichier »';
  } catch (e) { $('#syncRes').textContent = '✗ ' + (e.message || e); }
};
$('#syncImportBtn').onclick = () => $('#syncImport').click();
$('#syncImport').onchange = async () => {
  const f = $('#syncImport').files[0]; if (!f) return;
  try {
    const doc = JSON.parse(await f.text()), r = await api('/api/prefs/import', {doc});
    if (r.uiData) { syncApply(r.uiData); lsSet('liqPrefsT', String(r.ui ? r.ui.t : Date.now())); }
    toast('Réglages importés : rechargement…'); setTimeout(() => location.reload(), 700);
  } catch (e) { $('#syncRes').textContent = '✗ fichier illisible : ' + (e.message || e); }
  $('#syncImport').value = '';
};
// V69 : une rubrique à la fois (liste à gauche de la fenêtre)
function setSection(name) {
  if (!document.querySelector(`.mbody section[data-set="${name}"]`)) name = 'data';
  document.querySelectorAll('.setnav [data-setnav]').forEach(b => b.classList.toggle('on', b.dataset.setnav === name));
  const nav = $('.setnav'), on = nav.querySelector('.on');               // téléphone : la rubrique ouverte reste visible dans la barre
  if (on && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = on.offsetLeft - nav.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2;
  document.querySelectorAll('.mbody section[data-set]').forEach(s => { s.hidden = s.dataset.set !== name; });
  $('.mbody').scrollTop = 0;
}
$('.setnav').onclick = e => { const b = e.target.closest('[data-setnav]'); if (b) setSection(b.dataset.setnav); };
async function openSettings(section) {
  M.hidden = false;
  if (typeof section === 'string') setSection(section);
  syncSettings();
  ['#binanceRes', '#chatRes', '#tgRes', '#saveRes'].forEach(k => $(k).textContent = '');
  $('#binanceList').innerHTML = '';
  try {
    const s = await api('/api/settings');
    document.querySelectorAll('input[name=source]').forEach(r => r.checked = r.value === s.source);
    $('#symbols').value = s.symbols.join(',');
    $('#histYears').value = String(s.historyYears || 0);
    { const v = String(s.footprintDays ?? 15), sel = $('#fpDays'); if (![...sel.options].some(o => o.value === v)) sel.add(new Option(v + ' jours', v)); sel.value = v; }
    if ($('#sizeHistDays')) { const v = String(s.sizeHistDays ?? 90), sel = $('#sizeHistDays'); if (![...sel.options].some(o => o.value === v)) sel.add(new Option(v + ' jours', v)); sel.value = v; }
    renderFpState(s.trades, s.source);
    $('#tgToken').value = '';
    $('#tgToken').placeholder = s.telegram.tokenHint ? `token enregistré (${s.telegram.tokenHint}) : laisse vide pour le garder` : '123456789:AA...';
    $('#tgChat').value = s.telegram.chatId || '';
    $('#tgState').textContent = s.telegram.error ? '✗ envoi refusé' : s.telegram.configured ? '✓ configuré' : 'non configuré';
    $('#tgState').className = s.telegram.error ? 'dn' : s.telegram.configured ? 'up' : '';
    $('#tgFile').textContent = s.telegram.envFile ? 'Réglages enregistrés dans : ' + s.telegram.envFile : '';
    $('#tgDiag').innerHTML = '';
    $('#aScore').value = String(s.alertMinScore);
    $('#aTf').innerHTML = (st.cfg ? st.cfg.alertTfs || st.cfg.tfs : ['1h']).map(t => `<option${t === s.alertTf ? ' selected' : ''}>${t}</option>`).join('');
    $('#aCool').value = s.alertCooldownHours;
    $('#aSweep').checked = !!s.alertSweep;
    $('#aZones').checked = s.alertZones !== false;
    $('#mwTg').checked = !!s.macroWeekTelegram; $('#optTg').checked = !!s.optionTelegram; $('#newsTg').checked = s.newsTelegram !== false;
    $('#mmTg').checked = !!s.macroMonthTelegram;
    $('#aMode').value = s.alertMode === 'all' ? 'all' : 'ideas'; $('#aExtra').hidden = $('#aMode').value !== 'all';
    $('#aMacro').checked = s.alertMacro !== false;
    $('#botOn').checked = s.botOn !== false;
    $('#sOn').checked = s.signalOn !== false; $('#sLev').value = s.signalLeverage; $('#sDir').value = s.signalDirection || 'both';
    const ef = s.etf || {}; if ($('#etfKey')) { $('#etfKey').value = ''; $('#etfKey').placeholder = ef.keyHint ? `clé enregistrée (${ef.keyHint}) : laisse vide pour la garder` : 'facultatif : clé SoSoValue';
      $('#etfState').textContent = ef.configured ? 'Farside, puis SoSoValue' : 'Farside seulement'; $('#etfState').className = ef.configured ? 'up' : ''; }   // V65
    const u = s.update || {}; $('#updAuto').checked = u.auto !== false; $('#updBranch').value = u.branch || 'auto'; $('#updRes').textContent = '';
    $('#updToken').value = ''; $('#updToken').placeholder = u.tokenHint ? `jeton enregistré (${u.tokenHint}) : laisse vide pour le garder` : 'facultatif : github_pat_...';
    renderUpdate(await api('/api/update'));
  } catch (e) { $('#saveRes').textContent = 'Erreur : ' + e.message; }
}
// ---------- mise a jour automatique ----------
const sha7 = s => s ? String(s).slice(0, 7) : '?';
function renderUpdate(u) {
  if (!u) return;
  const i = u.installed || {}, l = u.latest;
  const when = t => t ? new Date(typeof t === 'number' ? t * 1000 : t).toLocaleString('fr-FR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}) : '';
  $('#updState').textContent = u.error ? 'erreur' : u.state || '';
  $('#updState').className = u.error ? 'dn' : u.newer ? 'amb' : u.lastCheck ? 'up' : 'muted';
  const ver = x => x.version ? `V${esc(x.version)}` : '';                                       // V68 : le numéro de version décide, il est affiché en premier
  const lines = [`Version installée : <b>${[ver(i), i.sha ? sha7(i.sha) : i.version ? 'installée à la main' : 'inconnue (installée à la main)'].filter(Boolean).join(' · ')}</b>${i.message ? ' · ' + esc(i.message) : ''}${i.installedAt ? ' · le ' + when(i.installedAt) : ''}`];
  if (l) lines.push(`Dernière version publiée : <b>${[ver(l), sha7(l.sha)].filter(Boolean).join(' · ')}</b> (${esc(l.branch || '')}) · ${esc(l.message || '')} · ${when(l.date)}`);
  if (u.note) lines.push(`<span class="amb">${esc(u.note)}</span>`);
  if (u.lastCheck) lines.push(`Dernière vérification : ${when(u.lastCheck)} · état : ${esc(u.state || '')}`);
  if (u.error) lines.push(`<span class="dn">${esc(u.error)}</span>`);
  if (u.git) lines.push('Dossier géré par git : mets-le à jour avec « git pull » (la mise à jour automatique ne le touche pas).');
  if (!u.supervised) lines.push('Lancé sans la relance automatique : la nouvelle version s\'appliquera au prochain démarrage.');
  if (u.rolledBack) lines.push(`<span class="dn">La version ${sha7(u.rolledBack.sha)} s'est arrêtée en erreur au démarrage : l'ancienne a été remise en place.</span>`);
  if (u.launchers && u.launchers.length) lines.push('Nouveau lanceur disponible dans le dossier .update/lanceurs (à copier à la main, terminal fermé) : ' + u.launchers.map(esc).join(', '));
  $('#updInfo').innerHTML = lines.join('<br>');
}
$('#updCheck').onclick = () => busy($('#updCheck'), $('#updRes'), async () => {
  const u = await api('/api/update/check', {}); renderUpdate(u);
  $('#updRes').className = u.error ? 'dn' : 'up';
  $('#updRes').textContent = u.error ? '✗ ' + u.error : u.newer ? 'Nouvelle version disponible.' : u.note ? 'Rien à installer (explication ci-dessus).' : '✓ Le terminal est à jour.';
});
$('#updApply').onclick = () => busy($('#updApply'), $('#updRes'), async () => {
  const u = await api('/api/update/apply', {}); renderUpdate(u);
  const res = u.result || {};
  $('#updRes').className = u.error ? 'dn' : 'up';
  $('#updRes').textContent = u.error ? '✗ ' + u.error : res.restart ? `✓ Installée (${(res.changed || []).length} fichiers) : redémarrage, la page va se recharger…` : u.note ? 'Rien à installer (explication ci-dessus).' : '✓ Rien à installer : le terminal est à jour.';
});
async function updateNotice() {                                     // apres une mise a jour : un message, une seule fois par version
  try {
    const u = await api('/api/update'), j = u.justUpdated;
    let seen = ''; try { seen = localStorage.getItem('liqSeenUpdate') || ''; } catch (e) { /* stockage indisponible */ }
    if (j && j.sha && j.sha !== seen) {
      toast(`Terminal mis à jour (${sha7(j.sha)}) : ${j.message || 'nouvelle version'}`);
      try { localStorage.setItem('liqSeenUpdate', j.sha); } catch (e) { /* stockage indisponible */ }
    } else if (u.rolledBack && u.rolledBack.sha !== seen) {
      toast(`La nouvelle version (${sha7(u.rolledBack.sha)}) n'a pas démarré : l'ancienne a été remise en place.`);
      try { localStorage.setItem('liqSeenUpdate', u.rolledBack.sha); } catch (e) { /* stockage indisponible */ }
    }
  } catch (e) { /* ancien serveur */ }
}
const closeSettings = () => { M.hidden = true; };
$('#aMode').onchange = () => { $('#aExtra').hidden = $('#aMode').value !== 'all'; };
document.addEventListener('click', e => { const b = e.target.closest('[data-open-settings]'); if (b) openSettings(b.dataset.openSettings || 'data'); });
$('#openSettings').onclick = () => openSettings(); $('#srcBadge').onclick = () => openSettings('data');
$('#tgBadge').onclick = async () => {                                     // V25 : le badge ouvre les reglages sur Telegram et lance le diagnostic
  await openSettings('tg');
  diagTelegram();
};
$('#closeSettings').onclick = closeSettings; $('#cancelSettings').onclick = closeSettings;
M.addEventListener('mousedown', e => { if (e.target === M) closeSettings(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !M.hidden) closeSettings(); });
async function busy(btn, out, fn) {
  btn.disabled = true; const old = out.textContent; out.className = 'muted'; out.textContent = 'en cours…';
  try { await fn(); } catch (e) { out.className = 'dn'; out.textContent = 'Erreur : ' + e.message; } finally { btn.disabled = false; if (out.textContent === 'en cours…') out.textContent = old; }
}
$('#testBinance').onclick = () => busy($('#testBinance'), $('#binanceRes'), async () => {
  const r = await api('/api/test/binance', {});
  const bad = r.results.filter(x => !x.ok && !/optionnel/.test(x.detail));
  $('#binanceList').innerHTML = r.results.map(x => `<div class="${x.ok ? 'up' : /optionnel/.test(x.detail) ? 'muted' : 'dn'}">${x.ok ? '✓' : '✗'} ${esc(x.name)} <span class="muted">${esc(x.detail)}</span></div>`).join('');
  $('#binanceRes').className = bad.length ? 'dn' : 'up';
  $('#binanceRes').textContent = bad.length ? 'Binance injoignable depuis ce PC (voir détail ; un VPN peut aider)' : 'Connexion OK : tu peux choisir Binance (réel).';
});
$('#findChat').onclick = () => busy($('#findChat'), $('#chatRes'), async () => {
  const r = await api('/api/telegram/chatid', {token: $('#tgToken').value.trim()});
  if (r.chats.length) { $('#tgChat').value = r.chats[0].id; $('#chatRes').className = 'up'; $('#chatRes').textContent = '✓ trouvé : ' + r.chats.map(c => c.name || c.id).join(', '); }
  else { $('#chatRes').className = 'dn'; $('#chatRes').textContent = r.detail; }
});
$('#testTg').onclick = () => busy($('#testTg'), $('#tgRes'), async () => {
  const r = await api('/api/test/telegram', {token: $('#tgToken').value.trim(), chatId: $('#tgChat').value.trim()});
  $('#tgRes').className = r.ok ? 'up' : 'dn';
  $('#tgRes').textContent = r.ok ? '✓ message envoyé : regarde Telegram' + (r.saved ? ' · token et chat id enregistrés' : '') : '✗ ' + r.detail;
  if (r.saved) { buildControls(await api('/api/config')); $('#tgState').textContent = '✓ configuré'; $('#tgState').className = 'up'; $('#tgToken').value = ''; }
});
// V25 : diagnostic pas a pas (fichier des reglages, token, conversation, lecture des messages, dernier envoi)
async function diagTelegram() {
  $('#tgDiag').innerHTML = '<li class="muted">Vérification…</li>';
  try {
    const r = await api('/api/telegram/diagnose', {token: $('#tgToken').value.trim(), chatId: $('#tgChat').value.trim()});
    $('#tgDiag').innerHTML = r.steps.map(x => `<li class="${x.ok === true ? 'up' : x.ok === false ? 'dn' : 'amb'}"><b>${x.ok === true ? '✓' : x.ok === false ? '✗' : '•'} ${esc(x.name)}</b> : ${esc(x.detail)}` +
      (x.fix ? `<div class="fix">${esc(x.fix)}</div>` : '') + '</li>').join('') +
      `<li class="${r.ok ? 'up' : 'dn'}"><b>${r.ok ? 'Tout est en ordre.' : 'Corrige le premier point en rouge, puis relance le diagnostic.'}</b></li>`;
  } catch (e) { $('#tgDiag').innerHTML = `<li class="dn">Diagnostic impossible : ${esc(e.message)}</li>`; }
}
$('#diagTg').onclick = diagTelegram;
$('#saveSettings').onclick = () => busy($('#saveSettings'), $('#saveRes'), async () => {
  const src = (document.querySelector('input[name=source]:checked') || {}).value;
  const before = st.cfg ? st.cfg.source + '|' + st.cfg.symbols.join(',') + '|' + (st.cfg.historyYears || 0) : '';
  const body = {source: src, symbols: $('#symbols').value.split(/[\s,;]+/).filter(Boolean), telegramChatId: $('#tgChat').value.trim(),
    alertMinScore: +$('#aScore').value, alertTf: $('#aTf').value, alertCooldownHours: +$('#aCool').value, alertSweep: $('#aSweep').checked, alertMode: $('#aMode').value, alertZones: $('#aZones').checked, alertMacro: $('#aMacro').checked, macroWeekTelegram: $('#mwTg').checked, optionTelegram: $('#optTg').checked, newsTelegram: $('#newsTg').checked, macroMonthTelegram: $('#mmTg').checked, historyYears: +$('#histYears').value, footprintDays: +$('#fpDays').value, sizeHistDays: $('#sizeHistDays') ? +$('#sizeHistDays').value : undefined,
    botOn: $('#botOn').checked,
    signalOn: $('#sOn').checked, signalLeverage: +$('#sLev').value, signalDirection: $('#sDir').value};
  if ($('#tgToken').value.trim()) body.telegramToken = $('#tgToken').value.trim();
  if ($('#etfKey') && $('#etfKey').value.trim()) body.etfKey = $('#etfKey').value.trim();          // V65 : clé SoSoValue (flux des ETF)
  body.updateAuto = $('#updAuto').checked; body.updateBranch = $('#updBranch').value.trim() || 'auto';
  if ($('#updToken').value.trim()) body.updateToken = $('#updToken').value.trim();
  await api('/api/settings', body);
  buildControls(await api('/api/config'));
  const reloaded = before !== st.cfg.source + '|' + st.cfg.symbols.join(',') + '|' + (st.cfg.historyYears || 0);
  closeSettings();
  if (reloaded) { st.data = null; st.key = null; st.sel = null; }
  toast(reloaded ? (st.cfg.source === 'binance' ? 'Enregistré. Chargement des vraies données Binance (1 à 2 min)…' : 'Enregistré. Rechargement des données…') : 'Réglages enregistrés.');
  poll(true); pollPrices(); pollSignals(true);
});
// V69 : l'image du bilan macro, telle qu'elle part sur Telegram
function showCard(kind, ref) {
  const v = document.createElement('div'); v.className = 'veil shotv';
  v.innerHTML = `<figure><figcaption><b>Bilan macro ${kind === 'month' ? 'du mois' : 'de la semaine'}</b><span class="muted">tel qu'il part sur Telegram</span><button class="x" aria-label="Fermer">×</button></figcaption><div class="shotb"><p class="muted">Préparation de l'image…</p></div></figure>`;
  document.body.appendChild(v);
  const close = () => { v.remove(); document.removeEventListener('keydown', key, true); }, key = e => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
  document.addEventListener('keydown', key, true);
  v.addEventListener('click', e => { if (e.target === v || e.target.closest('.x')) close(); });
  const img = new Image(); img.alt = 'Bilan macro en image'; img.onload = () => { v.querySelector('.shotb').replaceChildren(img); };
  const url = `/api/macrocard.png?kind=${kind}${ref ? '&key=' + encodeURIComponent(ref) : ''}`;
  img.onerror = async () => { let why = 'le bilan n\'est pas encore prêt'; try { const r = await fetch(url); const j = await r.json(); why = j.error || why; } catch (e) { /* rien */ } v.querySelector('.shotb').innerHTML = `<p class="muted">Image indisponible : ${esc(why)}.</p>`; };
  img.src = url;
}
$('#mwPreview').onclick = () => showCard('week');
$('#mmPreview').onclick = () => showCard('month');


// V53.1 : la boucle de dessin ne s'arrête plus jamais : une erreur dans un graphique est montrée (encadré rouge) au lieu de tout figer
function loop() {
  requestAnimationFrame(loop);
  if (!st.data) return;
  panels.forEach(p => { try { p.tick(); } catch (e) { showErr(e, 'graphique ' + p.kind); } });
  try { liveRender(); } catch (e) { showErr(e, 'prix en direct'); }
  try { Desk.tick(); } catch (e) { showErr(e, 'bureau'); }
}
// V54.2 : un fichier de la page qui n'est pas arrivé (redémarrage du serveur, réseau, extension du navigateur) est redemandé une fois ;
// s'il manque toujours, son onglet le dit au lieu de rester noir, et l'encadré rouge donne la cause exacte (fichier, ligne).
function hasMod(name) { try { return typeof window[name] !== 'undefined' || new Function('return typeof ' + name + ' !== "undefined"')(); } catch (e) { return false; } }
// V54.3 : quand un fichier n'arrive pas, la page demande au serveur qui l'a arrêté : le serveur (il répond une erreur), le navigateur
// (le serveur envoie le fichier mais une extension l'empêche d'arriver ou de s'exécuter) ou le serveur arrêté.
const MOD_WHY = {}, MODS = [['QUANTV', 'qtab.js'], ['GEXV', 'gex.js'], ['Dessins', 'dessins.js'], ['Rail', 'rail.js'], ['Opt', 'options.js'], ['Macro', 'macro.js'], ['Ideas', 'ideas.js'], ['Trades', 'trades.js'], ['Backtest', 'backtest.js'], ['Controle', 'controle.js']];
const MOD_OF = Object.fromEntries(MODS.map(([g, f]) => [f, g]));
// V69 : fichiers dont toute la page a besoin (dessin des graphiques, icônes, formes). S'il en manque un, les fichiers suivants n'ont pas pu
// démarrer non plus : les redemander ne suffit pas. La page se recharge une fois toute seule, puis elle dit clairement ce qui manque.
const CORE = [['LightweightCharts', 'lightweight-charts.standalone.production.js', 'vendor/'], ['VIZ', 'viz.js'], ['Passe', 'passe.js'], ['Profil', 'profil.js'], ['PaneStack', 'panes.js'], ['Panel', 'panels.js'], ['Carnet', 'carnet.js'], ['Vwaps', 'vwaps.js'], ['Formes', 'formes.js'], ['Desk', 'desk.js'], ['MTF', 'mtf.js'], ['TPO', 'tpo.js']];
async function coreLost() {
  const lost = CORE.filter(([g]) => !hasMod(g)), KEY = 'lt.again';
  if (!lost.length) { try { sessionStorage.removeItem(KEY); } catch (e) { /* navigation privée */ } return false; }
  let again = true; try { again = !!sessionStorage.getItem(KEY); sessionStorage.setItem(KEY, '1'); } catch (e) { /* sans mémoire : pas de rechargement en boucle */ }
  if (!again) { setTimeout(() => location.reload(), 1200); bootNote('Un fichier de la page n\'est pas arrivé : nouvel essai…'); return true; }
  await Promise.all(lost.map(async ([, f, dir]) => { MOD_WHY[f] = await probeFile((dir || '') + f); }));
  const [, f] = lost[0], box = $('#content'); if (box) box.innerHTML = `<section class="page"><div class="pg">${modMissing('du terminal', f)}</div></section>`;
  bootNote(''); return true;
}
async function probeFile(f) {
  const t = ms => new Promise((_, no) => setTimeout(() => no(new Error('délai')), ms));
  try {
    const r = await Promise.race([fetch(f + '?p=' + Date.now(), {cache: 'no-store'}), t(6000)]);
    if (!r.ok) return {who: 'serveur', txt: `le serveur répond « erreur ${r.status} » pour ce fichier : l'installation est incomplète, relance le terminal (la mise à jour le remettra en place)`};
    return {who: 'navigateur', txt: 'le serveur envoie bien ce fichier, mais le navigateur l\'a empêché de s\'exécuter : une extension (bloqueur de publicités ou protection anti-pistage) l\'a arrêté'};
  } catch (e) {
    try { const h = await Promise.race([fetch('/api/health', {cache: 'no-store'}), t(6000)]); if (h.ok) return {who: 'navigateur', txt: 'le serveur répond normalement, mais ce fichier a été arrêté dans le navigateur avant de partir : une extension (bloqueur de publicités ou protection anti-pistage) l\'a bloqué'}; } catch (e2) { /* le serveur ne répond pas non plus */ }
    return {who: 'réseau', txt: 'le serveur ne répond pas (redémarrage en cours après une mise à jour ?) : attends une minute puis recharge la page'};
  }
}
function modMissing(tab, file) {
  const w = MOD_WHY[file], crash = (window.__early || []).filter(x => x.file === file && !x.load).map(x => x.msg + (x.line ? ` (ligne ${x.line})` : ''));
  const why = crash.length ? 'il a planté au démarrage : ' + [...new Set(crash)].join(' ; ') : w ? w.txt : 'fichier non reçu';
  const tip = w && w.who === 'navigateur'
    ? `<p>Ouvre ton extension de blocage (uBlock Origin, AdBlock, AdGuard, Ghostery, ou le bouclier de Brave) et désactive-la pour cette page (adresse <b>${esc(location.host)}</b>), puis recharge. Le terminal ne contient ni publicité ni pisteur.</p>`
    : `<p>Recharge la page sans le cache : <b>Ctrl + F5</b> (Windows) ou <b>Cmd + Maj + R</b> (Mac). Si ça revient, envoie une capture de cet encadré et de l'encadré rouge.</p>`;
  return `<section class="cd"><h3>La page ${esc(tab)} n'a pas pu s'ouvrir</h3><p>Le fichier <b>${esc(file)}</b> n'a pas pu démarrer : ${esc(why)}.</p>` + tip + '</section>';
}
async function loadMissing() {
  for (const [g, f] of MODS) {
    if (hasMod(g)) continue;
    await new Promise(res => { const s = document.createElement('script'); s.src = f + '?r=' + Date.now(); s.onload = s.onerror = res; setTimeout(res, 8000); document.head.appendChild(s); });
  }
  const lost = [...new Set((window.__early || []).filter(x => x.load && !hasMod(MOD_OF[x.file] || '-')).map(x => x.file))];
  await Promise.all(lost.map(async f => { MOD_WHY[f] = await probeFile(f); }));
}
// V53.1 : erreurs de la page affichées en bas à gauche (une ligne par erreur différente), pour savoir ce qui bloque sans console
const jsErrs = new Map();
function showErr(e, where) {
  const msg = String((e && e.message) || e || 'erreur inconnue').slice(0, 200);
  if (/ResizeObserver loop/i.test(msg)) return;
  const st0 = String((e && e.stack) || ''), at = (/\/([\w.-]+\.js):(\d+)/.exec(st0) || []);
  const key = (where || '') + '|' + msg, old = jsErrs.get(key);
  jsErrs.set(key, {msg, where: where || '', at: at[1] ? `${at[1]}:${at[2]}` : '', n: (old ? old.n : 0) + 1, t: Date.now()});
  if (old && Date.now() - old.t < 2000) return;                        // une erreur répétée à chaque image : pas de nouvel affichage
  try { console.error('[terminal]', where, e); } catch (err) { /* rien */ }
  let box = document.getElementById('jsErr');
  if (!box) {
    box = document.createElement('div'); box.id = 'jsErr'; box.className = 'jserr';
    box.addEventListener('click', ev => { if (ev.target.closest('[data-jsx]')) { box.remove(); jsErrs.clear(); } });
    document.body.appendChild(box);
  }
  const rows = [...jsErrs.values()].slice(-4).map(x => `<div>• ${esc(x.where ? x.where + ' : ' : '')}${esc(x.msg)}${x.at ? ` <small>(${esc(x.at)})</small>` : ''}${x.n > 1 ? ` <small>× ${x.n}</small>` : ''}</div>`).join('');
  box.innerHTML = `<b>Erreur dans la page du terminal</b> <button data-jsx title="Fermer">✕</button>${rows}<small>Le reste du terminal continue. Envoie une capture de cet encadré pour que l'erreur soit corrigée.</small>`;
}
window.addEventListener('error', ev => { if (ev && (ev.error || ev.message)) showErr(ev.error || ev.message, 'page'); });
window.addEventListener('unhandledrejection', ev => { const r = ev && ev.reason; if (r && r.name !== 'AbortError' && !/fetch|NetworkError|Load failed|HTTP \d/i.test(String(r.message || r))) showErr(r, 'page'); });
// V69 : prix et variation sur 24 h de chaque paire, pour les pastilles du haut (réponse de quelques octets)
let pxTimer = null;
async function pollPrices() {
  clearTimeout(pxTimer);
  pxTimer = setTimeout(pollPrices, document.hidden ? 15000 : 3000);
  try { const r = await once('prices', '', '/api/prices'); st.ov = {symbols: r.symbols || []}; Desk.renderTabs(); sigChip(); if (hasMod('QUANTV')) QUANTV.prices(); } catch (e) { /* le prochain passage réessaiera */ }
}
// V28 : un seul témoin d'état dans l'en-tête (le détail s'ouvre d'un clic) : source, prix en direct, Telegram, niveaux
function headStatus() {
  const src = $('#srcBadge'), tg = $('#tgBadge'), lv = $('#liveBadge'), stt = $('#status');
  // V70 : la classe exacte. Avant, « bad » était cherché dans tout le texte et trouvé dans « badge » : la pastille était rouge même quand tout allait bien
  const has = (el, c) => el.classList.contains(c);
  const bad = has(stt, 'bad') || has(tg, 'bad'), warn = has(lv, 'warn') || (!lv.hidden && !has(lv, 'ok') && st.cfg && st.cfg.wsBase);
  const sim = st.cfg && st.cfg.source === 'simulated';
  const [txt, dot] = /injoignable/.test(stt.textContent) ? ['Terminal injoignable', 'bad'] : /erreur/i.test(tg.textContent) ? ['Telegram en erreur', 'bad'] : sim ? ['Données simulées', 'warn'] :
    [lv.hidden || /TEMPS/.test(lv.textContent) ? 'En direct' : /DIFF/.test(lv.textContent) ? 'Différé' : 'Prix ~1 s', bad ? 'bad' : warn ? 'warn' : 'ok'];
  // V70 : le contrôle permanent des données (controle.js) compte aussi : une source utile en retard passe la pastille à l'orange, des prix arrêtés au rouge
  const ck = window.Controle && Controle.state(), t = $('#hStatusTxt'), d = $('#hDot'), b = $('#hStatus');
  const say = ck && ck.state === 'bad' && dot !== 'bad' ? ck.text : txt, col = ck && ck.state === 'bad' ? 'bad' : ck && ck.state === 'warn' && dot === 'ok' ? 'warn' : dot;
  const tip = ck ? ck.text + (ck.why ? '\n' + ck.why : '') : 'État du terminal';
  if (t.textContent !== say) t.textContent = say;
  if (d.className !== col) d.className = col;
  if (b.title !== tip) b.title = tip;
}
$('#hStatus').onclick = e => { e.stopPropagation(); const p = $('#hStatusPop'); p.hidden = !p.hidden; if (!p.hidden && window.Controle) Controle.show(); };
document.addEventListener('click', e => { const p = $('#hStatusPop'); if (!p.hidden && !e.target.closest('.hstat')) p.hidden = true; });
async function bootConfig() {
  const t0 = Date.now();
  for (;;) {
    let why;
    try { const c = await api('/api/config', undefined, 8000); bootNote(''); return c; }
    catch (e) { why = e && e.name === 'AbortError' ? 'le serveur ne répond pas' : 'serveur injoignable'; }
    const s = Math.round((Date.now() - t0) / 1000);
    const msg = s < 15 ? 'connexion au terminal…' : `${why} depuis ${s} s : nouvel essai…`;
    $('#hStatusTxt').textContent = msg; $('#status').textContent = msg;
    if (s >= 30) bootNote(`Le terminal ne répond pas depuis ${s} secondes (${why}). La page réessaie toute seule. ` +
      `S'il vient d'installer une mise à jour, il redémarre : patiente une minute. Sinon, regarde la fenêtre noire du terminal : ` +
      `une ligne « Requête lente » ou une erreur y dit ce qui bloque. Si rien ne bouge, ferme la fenêtre noire et relance le terminal.`);
    await new Promise(r => setTimeout(r, 2000));
  }
}
function bootNote(text) {
  let n = document.getElementById('bootNote');
  if (!text) { if (n) n.remove(); return; }
  if (!n) { n = document.createElement('div'); n.id = 'bootNote'; n.className = 'bootnote'; document.body.appendChild(n); }
  n.textContent = text;
}
function switchSymbol(sym) { const sel = $('#symbol'); if (!st.cfg || !st.cfg.symbols.includes(sym)) return; sel.value = sym; sel.onchange(); }
function openSymbol(sym, page) {
  if (st.cfg && st.cfg.symbols.includes(sym) && sym !== st.symbol) switchSymbol(sym);
  location.hash = '#/' + (PAGES[page] ? page : OLD_PAGES[page] || 'desk');
}
(async () => {
  // V49 : le démarrage ne peut plus rester bloqué sans rien dire. La synchronisation des réglages a 6 secondes au plus (elle est
  // facultative) ; la configuration est redemandée toutes les 2 secondes tant que le serveur ne répond pas (redémarrage après une mise à
  // jour, par exemple), et la page dit ce qui se passe au lieu d'afficher « chargement… » sans fin.
  await Promise.race([syncPull(true).catch(() => false), new Promise(r => setTimeout(r, 6000))]);
  loadPrefs();
  const cfg = await bootConfig();
  window.LT = {serverNow: () => Date.now() + (st.clockOff || 0), st, api, once, quiet, fmtP, pxDec, pxFormat, fmtPct, num, sPct, pr, edgeOf, edgeChip, TF_SEC, TF_LABEL, TF_TITLE, barStart, barEnd, leftTxt, rgba, COL_L, COL_S, byId, ladderZones, essentialZones, shownZones,
    serverOld, LAUNCHER, OPEN_ST, shownPools, impOf, fmtQty, fmtUsdShort, pollFlow, openTf, levelColor, livePrice, change24, linePts, placeLabels, usdFmt, biasHtml, oppOf, parisAt, select, savePrefs, syncAllTools, refreshAll, maximize, pollHeat, PER, openSymbol, updatePlan, togglePlan, planReset, planVisible,
    panels: () => panels, switchSymbol, applyLayout, toast, syncSoon, setTf, showErr, icons, popMenu, closePop, openRail, cbGap, explain, ageFmt, ageTxt, timeFr, showCard, openSettings, poll, pollVP, pollSignals, saveVP, pollXProf};
  // V53.1 : chaque étape du démarrage est protégée : une erreur est affichée, et le chargement des données part quand même
  const step = (name, fn) => { try { fn(); } catch (e) { showErr(e, 'démarrage (' + name + ')'); } };
  if (await coreLost()) return;                                         // V69 : fichier commun absent : un nouvel essai, puis la cause
  await loadMissing();                                                  // V54.2 : un fichier pas arrivé est redemandé une fois ; V54.3 : cause cherchée
  const early = new Map();                                              // V54.3 : un seul message par fichier (le second essai ne s'ajoute plus)
  (window.__early || []).forEach(x => { const k = x.file + '|' + x.msg + '|' + (x.line || ''); if (!early.has(k)) early.set(k, x); });
  early.forEach(x => showErr({message: x.load && MOD_WHY[x.file] ? 'fichier non reçu : ' + MOD_WHY[x.file].txt : x.msg, stack: x.line ? `/${x.file}:${x.line}` : ''},
    'chargement de ' + x.file + (hasMod(MOD_OF[x.file] || '-') ? ' (réparé : rechargé)' : '')));
  step('bureau', () => Desk.init(window.LT));
  step('icônes', () => icons());
  step('historique', () => Passe.init(window.LT));                      // V70 : bougies plus anciennes, période ou date, échelle logarithmique
  step('contrôle des données', () => { if (window.Controle) Controle.init(window.LT); });                  // V70 : menu d'état
  step('actualité', () => { if (hasMod('Fil')) Fil.init(window.LT); });                                    // V75 : prévenue dès qu'une nouvelle arrive
  step('panneau', () => { if (hasMod('Rail')) Rail.init(window.LT, $('#railBox')); else $('#railBox').innerHTML = modMissing('du panneau', 'rail.js'); });
  Object.entries(PAGE_MOD).forEach(([k, [name, box, file]]) => step(PAGES[k], () => { const m = modOf(name), el = document.getElementById(box); if (m) m.init(window.LT, el); else el.innerHTML = modMissing(PAGES[k], file); }));
  document.body.classList.toggle('theme-nuit', st.theme === 'nuit');
  step('graphiques', () => createPanels());
  step('commandes', () => buildControls(cfg));
  step('style', () => applyTheme());
  step('carnet', () => pollFlow());
  step('mise en page', () => applyLayout());
  step('navigation', () => routeFromHash());
  poll(); pollPrices(); afterBars(() => { pollRest(); pollAnalysis(); pollSignals(); }); requestAnimationFrame(loop); setTimeout(updateNotice, 2500);
  setInterval(() => {
    livePoll(); liveBadge(); riskChip(); headStatus();
    if (hasMod('Rail')) Rail.tick();
    const t = st.data ? `${fmtP(livePrice(st.data))} ${st.symbol.replace('USDT', '')} · Liq Terminal` : 'Liq Terminal';      // le prix reste visible dans l'onglet du navigateur
    if (document.title !== t) document.title = t;
  }, 1000);
  window.__term = {st, panels, select, openSettings, live, cb, navigate, maximize, applyLayout, pollSignals, setType, openRail, shotCanvas, onTick};      // pour les tests automatiques
})();
})();
