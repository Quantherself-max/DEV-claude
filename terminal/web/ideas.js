// Page « Idées » (V69) : réunit l'ancien accueil, la page des idées de trade et l'historique. De haut en bas : le radar et ce qui est en cours, ce que
// ça a donné (en % du capital, pour un risque choisi), le journal idée par idée avec le trajet du prix, puis le mode d'emploi, replié.
// V72 : le radar montre où en sont les deux vagues et les faits réunis par chaque paire ; les idées de la nouvelle règle se jugent à part des anciennes.
var Ideas = (() => {                                                     // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, day, until, icon} = V;
  const base = s => String(s || '').replace('USDT', ''), H1 = 3.6e6;
  const RISK = 'lt.histRiskUsd', OPEN = ['pending', 'active', 'tp1'];
  const RESF = [['all', 'Toutes'], ['win', 'Gagnantes'], ['loss', 'Perdantes'], ['none', 'Sans résultat']];
  let LT = null, box = null, on = false, timer = null, data = null, raw = '', err = '', log = null;
  let all = null, pair = 'all', res = 'all', rule = null, openId = null, shown = 12, riskUsd = 0;
  const paths = {}, asked = {}, sig = {};
  try { riskUsd = Math.max(0, parseFloat(localStorage.getItem(RISK)) || 0); } catch (e) { riskUsd = 0; }

  // ---------- calculs : tout part du journal ; r = résultat en nombre de fois le risque, donc aussi le % du capital pour 1 % risqué ----------
  const inPair = t => pair === 'all' || t.symbol === pair, isNew = t => t.kind === 'swing';
  // V72 : la règle a changé ; ses résultats ne se mélangent pas aux anciens. Au départ : la nouvelle dès qu'elle a une idée terminée
  const both = () => { const T = (data ? data.trades : []).filter(t => t.mode !== 'alerte'); return T.some(isNew) && T.some(t => !isNew(t)); };
  const ruleNow = () => !both() ? 'all' : rule || ((data.trades || []).some(t => isNew(t) && t.status === 'closed' && V.DECIDED.includes(t.result)) ? 'new' : 'all');
  const sent = () => { const k = ruleNow(); return (data ? data.trades : []).filter(t => t.mode !== 'alerte' && inPair(t) && (k === 'all' || (k === 'new') === isNew(t))); };
  const decided = L => L.filter(t => t.status === 'closed' && V.DECIDED.includes(t.result) && ok(t.r)).sort((a, b) => (a.endAt || a.closedAt || 0) - (b.endAt || b.closedAt || 0));
  function agg(L) {
    const D = decided(L), w = D.filter(t => t.r > 0), l = D.filter(t => t.r <= 0), sum = a => a.reduce((s, t) => s + t.r, 0);
    let c = 0, top = 0, dd = 0; const curve = D.map(t => { c += t.r; top = Math.max(top, c); dd = Math.max(dd, top - c); return c; });
    return {D, n: D.length, w: w.length, l: l.length, rate: D.length ? w.length / D.length * 100 : null, r: c, dd, curve, avgW: w.length ? sum(w) / w.length : null, avgL: l.length ? sum(l) / l.length : null,
      tp: D.filter(t => ['tp', 'tp2'].includes(t.result)).length, half: D.filter(t => t.result === 'tp1_be').length, stop: D.filter(t => t.result === 'stop').length, end: D.filter(t => ['timeout', 'switch'].includes(t.result)).length};
  }
  // un résultat s'affiche en % du capital (1 % risqué par idée), ou en dollars si la personne a donné son risque
  const amt = (r, d = 1) => riskUsd > 0 ? sgn(r * riskUsd, 0) + ' $' : pct(r, d);
  const tone = r => Math.abs(r) < (riskUsd > 0 ? 0.5 / riskUsd : 0.05) ? '' : r > 0 ? 'up' : 'dn';                 // un résultat affiché « 0 » reste neutre
  const unit = () => riskUsd > 0 ? `${num(riskUsd, riskUsd % 1 ? 2 : 0)} $ risqués par idée` : '1 % du capital risqué par idée';

  // ---------- en haut : le radar, et ce qui est ouvert ----------
  function price(sym) {
    const S = LT.st, o = ((S.ov && S.ov.symbols) || []).find(x => x.symbol === sym);
    return sym === S.symbol && S.data && S.data.symbol === sym ? LT.livePrice(S.data) : o && o.price;
  }
  const deskTrades = () => ((LT.st.sig && LT.st.sig.desk && LT.st.sig.desk.trades) || []).filter(t => t.mode !== 'alerte');
  const WAVES = [['acheteurs', 'Vente', 'dn', 'Acheteurs piégés : le prix casse son creux alors que des positions s\'ouvrent encore.'], ['cassure', 'Achat', 'up', 'Cassure portée : le prix casse son sommet avec des acheteurs pressés.']];
  const coin = s => esc(base(s).replace(/^1000/, ''));
  function wave(w, [k, word, tone, help]) {
    const x = w[k]; if (!x) return '';
    const L = x.coins.slice().reverse(), n = Math.min(x.n, x.need);
    return `<div class="wv ${tone}"><div class="wvh" data-help="${esc(help)}">${V.tag(word, tone)}<b>${x.n >= x.need ? `vague en cours : ${x.n} cryptos` : `${x.n} sur ${x.need}`}</b></div><div class="wvb" role="img" aria-label="${x.n} cryptos sur ${x.need}">${Array.from({length: x.need}, (_, i) => `<i class="${i < n ? 'on' : ''}"></i>`).join('')}</div>` +
      `<p>${L.length ? L.slice(0, 7).map(([s]) => `<span>${coin(s)}</span>`).join('') + (L.length > 7 ? `<span class="more">+ ${L.length - 7}</span>` : '') : '<em class="muted">aucune crypto en ce moment</em>'}</p></div>`;
  }
  // faits réunis par chaque paire, avec les mots du message Telegram (alerts/ideacard.py) dans la bulle
  function factCell(f) {
    if (!f) return '<td class="muted">–</td>';
    const mark = o => o === true ? '✓' : o === false ? '✕' : '?', txt = f.lines.map(([o, , what, v]) => `${mark(o)} ${what}${v ? ` (${v})` : o == null ? ' (pas lu)' : ''}`).join('\n');
    return `<td><button type="button" class="fct${f.pts >= f.need ? ' ok' : ''}" data-help="${esc(txt)}"><b>${f.pts}</b> sur ${f.max}</button></td>`;
  }
  function radar() {
    const S = LT.st.sig, k = S && S.desk; if (!S) return V.card({title: 'Radar', body: V.load()});
    if (S.on === false) return V.card({title: 'Radar', body: V.empty('Les idées de trade sont coupées', 'Réglages, rubrique Idées de trade.') + '<button type="button" class="wide" data-set="ideas">Ouvrir les réglages</button>'});
    const r = S.radar, p = k.pace || {sent: 0, cap: 5}, dir = S.direction || 'both', F = (r && r.facts) || {}, pairs = Object.keys(F), W = k.waiting || {};
    const dots = Array.from({length: p.cap || 5}, (_, i) => `<i class="${i < p.sent ? 'on' : ''}"></i>`).join('');
    const note = (tone, t) => `<p class="idn ${tone}">${icon('warn', 15)}<span>${esc(t)}</span></p>`;
    const gone = Object.entries({...(all || {}), ...S.symbols}).flatMap(([s, x]) => (x.ideas || []).map(i => ({...i, symbol: s}))).filter(i => i.send && i.send.state === 'missed').sort((a, b) => b.t - a.t).slice(0, 3);
    const read = !r ? 'Les idées ne se cherchent que sur les vraies données de Binance.' : !r.cursor ? `Première lecture des ${r.n} cryptos : ${esc(r.error || r.state)}.`
      : `Une idée part quand au moins <b>5 cryptos sur ${r.n}</b> donnent le même signal en 3 jours. ${r.next > Date.now() ? `Prochaine lecture <b>${until(r.next)}</b>` : '<b>Lecture en cours</b>'}.`;
    return V.card({title: 'Radar', right: `<span class="idots" title="${p.sent} idée(s) reçue(s) en ${p.days || 30} jours, ${p.cap} au plus">${dots}</span>`, read,
      help: `À chaque clôture de 4 heures, le terminal lit ${r ? r.n : 31} cryptos. Terminal éteint : il rattrape tout au démarrage, dans l'ordre. Points bleus : idées reçues en 30 jours, 5 au plus.`,
      body: (k.outbox ? note('amb', `${k.outbox > 1 ? `${k.outbox} messages attendent` : 'Un message attend'} : Telegram ne répond pas. Rien n'est perdu.`) : '') +
        (W.why && W.code !== 'telegram' ? note('amb', `Une idée attend : ${W.why}.`) : '') + (r && r.cursor && r.error ? note('amb', `Dernière lecture incomplète : ${r.error}. Nouvel essai chaque minute.`) : '') +
        (r && r.waves ? WAVES.map(w => wave(r.waves, w)).join('') : '') +
        (pairs.length ? `<table class="tb fctt"><thead><tr><th>Faits réunis</th><th>Vente</th><th>Achat</th></tr></thead><tbody>${pairs.map(s => `<tr><td><b>${esc(base(s))}</b></td>${factCell(F[s].acheteurs)}${factCell(F[s].cassure)}</tr>`).join('')}</tbody></table><p class="muted small">Il en faut au moins 4 pour qu'une paire soit choisie. ${V.point()} un nombre pour voir lesquels.</p>` : '') +
        (gone.length ? `<h4 class="idh">Idées manquées</h4>` + gone.map(i => `<div class="kv"><span>${V.tag(i.side > 0 ? 'Achat' : 'Vente', i.side > 0 ? 'up' : 'dn')} ${esc(base(i.symbol))} <small>${day(i.t)}</small></span><em class="muted">${esc(i.send.text)}</em></div>`).join('') : ''),
      foot: `Sens de tes trades : ${dir === 'long' ? 'achats seulement' : dir === 'short' ? 'ventes seulement' : 'achats et ventes'} · <button type="button" class="lk" data-set="ideas">changer</button>`});
  }
  function live() {
    const S = LT.st.sig; if (!S) return V.card({title: 'En cours', body: V.load('Lecture des idées…')});
    const T = opened();
    const lat = T.map(t => { const p = price(t.symbol), rk = V.riskOf(t); return t.status !== 'pending' && ok(p) && rk ? (p / t.entry - 1) * 100 * (t.side === 'long' ? 1 : -1) / rk : null; }).filter(ok), sum = lat.reduce((a, b) => a + b, 0);
    return V.card({title: 'En cours', cls: 'idlive', help: 'Barre : à gauche le stop (sortie en perte), à droite le dernier objectif (sortie en gain). Le trait blanc est le prix du moment.',
      right: lat.length ? `<span class="muted small">au prix actuel, ${riskUsd > 0 ? 'en tout' : 'sur ton capital'}</span><b class="${tone(sum)}">${amt(sum)}</b>` : '',
      body: T.length ? `<div class="idg">${T.map(t => V.trade(t, price(t.symbol), {fmtP: LT.fmtP, buttons: `<button type="button" data-see="${esc(t.id)}">${icon('chart', 15)}Voir</button>`})).join('')}</div>`
        : V.empty('Aucune idée ouverte', '3 à 5 par mois, à tenir de 3 jours à 2 semaines. Tu les reçois sur Telegram, même si elles sont nées terminal éteint.'),
      foot: T.some(isNew) ? 'À l\'objectif 1 : ferme la moitié et mets le stop à ton entrée. Le reste vise l\'objectif 2.' : ''});
  }
  // V72 : le trajet du prix de chaque idée ouverte, avec son plan ; relu toutes les 5 minutes
  const opened = () => deskTrades().filter(t => OPEN.includes(t.status) && inPair(t));
  const sideOf = t => V.tag(t.side === 'long' ? 'Achat' : 'Vente', t.side === 'long' ? 'up' : 'dn') + ' <b>' + esc(base(t.symbol)) + '</b>';
  function tracks() {
    const T = opened().slice(0, 4); if (!T.length) return '';
    return V.card({title: 'Le trajet du prix', body: `<div class="idg">${T.map(t => { const p = paths[t.id], z = p && p.bars && p.bars.length ? p.bars[p.bars.length - 1] : null; return `<div data-n="${z ? p.bars.length + ':' + z[4] : ''}"><h4 class="idh">${sideOf(t)}</h4>${pathOf(t, 216)}</div>`; }).join('')}</div>`});
  }
  function loadPath(id, old = 0) {                                       // old : âge toléré, en ms (0 : un trajet déjà lu suffit)
    const p = paths[id]; if (p && (!old || Date.now() - p.at < old)) return Promise.resolve(false);
    return asked[id] = asked[id] || LT.api('/api/history/trade?id=' + encodeURIComponent(id)).then(r => { paths[id] = {...r, at: Date.now()}; }, e => { if (!p || p.error) paths[id] = {error: e.message, at: Date.now()}; }).then(() => { delete asked[id]; return true; });
  }
  async function trail() {                                               // lit les trajets qui manquent ou qui ont vieilli, dès que les idées ouvertes sont connues
    if ((await Promise.all(opened().slice(0, 4).map(t => loadPath(t.id, 3e5)))).some(Boolean) && on) put('paths', tracks);
  }

  // ---------- résultats ----------
  function verdict(a) {
    const n = a.n, m = a.r / n, sd = n > 1 ? Math.sqrt(a.D.reduce((s, t) => s + (t.r - m) ** 2, 0) / (n - 1)) : 0, e = 1.645 * sd / Math.sqrt(n);          // intervalle à 90 % de la moyenne
    if (!n) return V.state('mid', 'Pas encore de résultat');
    if (n < 30) return V.state('mid', 'Trop tôt pour juger');
    if (m - e > 0) return V.state('ok', 'Avantage confirmé');
    if (m + e < 0) return V.state('no', 'Perd de l\'argent');
    return V.state('mid', 'Pas mieux que le hasard, pour l\'instant');
  }
  function results() {
    const T = sent(), a = agg(T), X = a.D.map(t => t.endAt || t.closedAt), k = riskUsd > 0 ? riskUsd : 1, rows = [];
    if (!a.n) return `<div class="gr"><section class="cd">${V.empty('Pas encore d\'idée terminée' + (pair === 'all' ? '' : ' sur ' + base(pair)), 'Ici : ton taux de réussite, la courbe de résultat et le détail de chaque idée.')}</section></div>`;
    const money = `<label class="idrisk" title="Ce que tu perds si le stop est touché. Laisse vide pour rester en %.">Mon risque par idée <input id="idRisk" type="number" min="0" step="5" value="${riskUsd || ''}" placeholder="en $"> $</label>`;
    const c1 = V.card({title: 'Taux de réussite', help: 'Part des idées terminées qui ont fini en gain. Nouvelle règle (moitié sortie à 1 fois le risque, le reste à 2) : il faut gagner un peu plus d\'une fois sur deux. Ancienne règle (objectif à 3 fois le risque) : 40 % suffisaient.',
      body: `<div class="idring">${V.ring(a.rate, {size: 128, color: a.r >= 0 ? C.up : C.warn, sub: `${a.w} sur ${a.n}`, label: 'Taux de réussite'})}<div class="idrt">${verdict(a)}<p class="rd">${a.n < 30 ? `Il faut une trentaine d'idées terminées pour se faire un avis.` : `Moyenne par idée : <b>${amt(a.r / a.n, 2)}</b>.`}</p></div></div>` +
        `<h4 class="idh">Comment elles ont fini</h4>` + V.seg([{label: 'Dernier objectif', v: a.tp, color: C.up, txt: String(a.tp)}, {label: 'Objectif 1, puis entrée', v: a.half, color: '#5fb8a6', txt: String(a.half)}, {label: 'Durée écoulée', v: a.end, color: '#5c7bb8', txt: String(a.end)}, {label: 'Stop', v: a.stop, color: C.dn, txt: String(a.stop)}]) +
        `<h4 class="idh">Gain et perte moyens</h4>` + V.hbars([{label: 'Quand ça gagne', v: a.avgW || 0, txt: amt(a.avgW || 0), color: C.up}, {label: 'Quand ça perd', v: Math.abs(a.avgL || 0), txt: amt(a.avgL || 0), color: C.dn}])});
    const ids = a.D, c2 = V.card({title: 'Résultat cumulé', help: `Somme des idées terminées, dans l'ordre des sorties, pour ${unit()}. Les positions encore ouvertes n'y sont pas.`, right: money,
      body: `<div class="idsum"><div><span class="num ${a.r >= 0 ? 'up' : 'dn'}">${amt(a.r)}</span><small>${unit()}</small></div><div class="idmini"><span>Pire baisse</span><b>${a.dd > 0 ? amt(-a.dd) : '0'}</b></div><div class="idmini"><span>Idées terminées</span><b>${a.n}</b></div></div>` +
        V.slot({h: 236, x: [Math.min(a.D[0].created, X[0] - H1), ...X], series: [{name: 'Cumul', color: C.acc, y: [0, ...a.curve.map(v => v * k)], split: true, step: false}], zero: true, fmtY: v => riskUsd > 0 ? sgn(v, 0) + ' $' : pct(v, 1),
          fmtX: (t, i) => i ? `${ids[i - 1].side === 'long' ? 'Achat' : 'Vente'} ${base(ids[i - 1].symbol)}, sortie le ${day(t)}` : 'Départ', tip: i => i ? V.tipRow(ids[i - 1].r > 0 ? C.up : C.dn, V.resultOf(ids[i - 1]).word, amt(ids[i - 1].r)) : '', aria: 'Résultat cumulé des idées'})});
    const by = (f, names) => names.map(([key, label]) => { const g = agg(T.filter(t => f(t) === key)); return {label, sub: g.n ? `${pc(g.rate)} de réussite sur ${g.n}` : 'aucune terminée', v: g.r, txt: g.n ? amt(g.r) : '–'}; });
    const syms = [...new Set(T.map(t => t.symbol))];
    const c3 = V.card({title: pair === 'all' ? 'Par paire' : 'Par sens', body: V.hbars(pair === 'all' ? by(t => t.symbol, syms.map(s => [s, base(s)])) : by(t => t.side, [['long', 'Achats'], ['short', 'Ventes']]), {div: true})});
    const c4 = pair === 'all' ? V.card({title: 'Par sens', body: V.hbars(by(t => t.side, [['long', 'Achats'], ['short', 'Ventes']]), {div: true})}) : '';
    const E = (data.summary || {}).expect || {}, ex = Object.entries(E).filter(([s]) => pair === 'all' || s === pair).map(([s, e]) => { const g = agg(T.filter(t => t.symbol === s && isNew(t))); return {label: base(s), sub: `prévu ${pc(e.winRate * 100)}${e.proxy ? ' (mesuré sur toutes les paires)' : ''}`, v: g.rate, txt: g.n ? pc(g.rate) : '–', mark: e.winRate * 100, markText: 'prévu par le backtest', color: g.n && g.rate >= e.winRate * 100 ? C.up : C.acc}; });
    const c5 = ex.length ? V.card({title: 'Réel contre backtest', help: 'Nouvelle règle seulement. Barre : taux de réussite réel de tes idées. Trait blanc : taux de réussite mesuré dans le backtest. Avec peu d\'idées, l\'écart ne veut rien dire.', body: V.hbars(ex, {max: 100})}) : '';
    rows.push(`<div class="gr"><div class="c4">${c1}</div><div class="c8">${c2}</div>${[c3, c4, c5].filter(Boolean).map((c, i, z) => `<div class="${z.length === 3 ? 'c4' : 'c6'}">${c}</div>`).join('')}</div>`);
    return rows.join('');
  }

  // ---------- journal ----------
  const outcome = t => t.status !== 'closed' ? 'open' : !V.DECIDED.includes(t.result) ? 'none' : t.r > 0 ? 'win' : 'loss';
  function mini(t) {                                                      // trajet : du stop (gauche) à l'objectif (droite), zone parcourue, et la fin
    if (!t.filledAt || !ok(t.rBest)) return `<span class="muted small">${t.status === 'pending' ? 'ordre pas encore exécuté' : t.status !== 'closed' ? 'vient de partir' : 'pas de trajet'}</span>`;
    const hi = t.solo ? t.rr1 : t.rr2 || t.rr1, x = v => Math.max(0, Math.min(100, (v + 1) / (hi + 1) * 100)), e = ok(t.r) ? t.r : t.rNow, a = x(Math.min(0, t.rWorst || 0)), b = x(Math.max(0, t.rBest || 0));
    return `<div class="idm" data-help="${esc(`Au mieux ${amt(t.rBest)}, au pire ${amt(t.rWorst || 0)}${ok(e) ? `, ${t.status === 'closed' ? 'fin' : 'maintenant'} ${amt(e)}` : ''}. À gauche le stop, à droite l'objectif, le trait : ton entrée.`)}"><i class="l" style="left:${a}%;width:${x(0) - a}%"></i><i class="g" style="left:${x(0)}%;width:${b - x(0)}%"></i><u style="left:${x(0)}%"></u>${ok(e) ? `<b style="left:${x(e)}%;background:${Math.abs(e) < 0.05 ? '#9fb0cc' : e > 0 ? C.up : C.dn}"></b>` : ''}</div>`;
  }
  const held = ms => !ok(ms) || ms < 0 ? '–' : ms < H1 ? Math.max(1, Math.round(ms / 6e4)) + ' min' : ms < 48 * H1 ? Math.round(ms / H1) + ' h' : Math.round(ms / 864e5) + ' jours';
  function journal() {
    const al = data.trades.filter(t => t.mode === 'alerte' && inPair(t)), all = sent(), L = all.filter(t => res === 'all' || outcome(t) === res);
    const row = t => {
      const r = V.resultOf(t), opn = t.status !== 'closed', v = opn ? t.rNow : r.r, is = openId === t.id;
      return `<tr data-id="${esc(t.id)}" class="${is ? 'on' : ''}" tabindex="0" aria-expanded="${is}"><td>${day(t.created)}</td><td>${V.tag(t.side === 'long' ? 'Achat' : 'Vente', t.side === 'long' ? 'up' : 'dn')} <b>${esc(base(t.symbol))}</b></td><td class="idmc">${mini(t)}</td>` +
        `<td>${opn ? `<span class="tg amb">${t.status === 'pending' ? 'En attente' : 'En cours'}</span>` : esc(r.word)}</td><td class="r"><b class="${ok(v) ? tone(v) : 'muted'}">${ok(v) ? amt(v) : '–'}</b></td><td class="r muted">${held(t.held)}</td><td class="r idch">${icon(is ? 'down' : 'right', 14)}</td></tr>` +
        (is ? `<tr class="iddet"><td colspan="7">${detail(t)}</td></tr>` : '');
    };
    return V.card({title: 'Journal', right: all.length ? V.pick('Résultat', RESF, res, 'res') : '',
      body: L.length ? `<div class="idw"><table class="tb idt"><thead><tr><th>Envoi</th><th>Idée</th><th>Du stop à l'objectif</th><th>Fin</th><th class="r">Résultat</th><th class="r">Durée</th><th></th></tr></thead><tbody>${L.slice(0, shown).map(row).join('')}</tbody></table></div>` +
        (L.length > shown ? `<button type="button" class="wide" data-more>Voir plus (${L.length - shown})</button>` : '') : V.empty(all.length ? 'Rien pour ce filtre' : 'Aucune idée envoyée pour l\'instant'),
      foot: (all.length ? `Résultats pour ${unit()}, avant frais. Clique sur une idée pour voir le trajet du prix et ce qu'on en retient.` : '') + (al.length ? ` ${al.length} alerte${al.length > 1 ? 's' : ''} de prudence en plus, dont ${al.filter(t => t.verdict === true).length} juste${al.filter(t => t.verdict === true).length > 1 ? 's' : ''}.` : '')});
  }
  function pathOf(t, h) {
    const p = paths[t.id], L = (p && p.levels) || t, tp = t.solo ? L.tp1 : L.tp2 || L.tp1, two = !t.solo && L.tp2 && L.tp2 !== L.tp1, end = t.status === 'closed' ? t.endAt || t.closedAt : p && p.to;
    return !p ? V.load('Lecture du trajet du prix…') : p.error ? V.empty('Trajet indisponible', p.error) : V.slot({type: 'candles', h, bars: p.bars, step: p.bar, fmtY: LT.fmtP, empty: 'Bougies plus disponibles pour cette période',
      refs: [{y: L.entry, label: 'Entrée', color: '#c3c9d6'}, {y: L.stop, label: 'Stop', color: C.dn}, ...(two ? [{y: L.tp1, label: 'Objectif 1', color: C.up}] : []), {y: tp, label: two ? 'Objectif 2' : 'Objectif', color: C.up}],
      boxes: t.filledAt ? [{x0: t.filledAt, x1: end, y0: L.entry, y1: tp, color: C.up, op: 0.1}, {x0: t.filledAt, x1: end, y0: L.entry, y1: L.stop, color: C.dn, op: 0.1}] : [],
      marks: (p.events || []).filter(e => ['fill', 'end', 'tp1'].includes(e.kind)).map(e => ({x: e.t, y: e.p, label: e.label, color: e.kind === 'fill' ? '#fff' : e.kind === 'tp1' || (ok(t.r) && t.r > 0) ? C.up : C.dn}))});
  }
  function detail(t) {
    const s = t.story || {}, li = a => (a || []).filter(Boolean).map(x => `<li>${esc(x)}</li>`).join('');
    return `<div class="idd"><div class="idc">${pathOf(t, 300)}</div><div class="idx"><h4>Ce qui s'est passé</h4><ul>${li(s.result)}</ul>${(s.lesson || []).length ? `<h4>À retenir</h4><ul>${li(s.lesson)}</ul>` : ''}` +
      `<div class="idb"><button type="button" data-see="${esc(t.id)}">${icon('chart', 15)}Voir sur le graphique</button></div>` + (t.image ? V.more('L\'image envoyée sur Telegram', `<img class="idimg" loading="lazy" src="/api/ideacard.png?id=${encodeURIComponent(t.id)}" alt="Image de l\'idée envoyée sur Telegram">`) : '') +
      V.more('Le déroulé et le plan envoyé', `<ol class="idl">${(s.events || []).map(e => `<li><time>${e.t ? day(e.t, 'full') : 'maintenant'}</time>${esc(e.text)}</li>`).join('')}</ol><h4>Plan</h4><ul>${li(s.plan)}</ul><h4>Pourquoi cette idée</h4><ul>${li(s.why)}</ul>${t.text ? V.more('Message Telegram', `<pre class="idp">${esc(t.text)}</pre>`) : ''}`) + '</div></div>';
  }
  async function openRow(id) {
    openId = openId === id ? null : id; put('journal', journal, true);
    if (openId && await loadPath(id) && openId === id && on) put('journal', journal);
  }
  // ---------- en bas : derniers messages et mode d'emploi ----------
  function foot() {
    const L = (log || []).slice(-8).reverse(), E = Object.values((data && data.summary && data.summary.expect) || {}).find(e => e && e.proxy) || null;
    const how = ['Toutes les 4 heures, le terminal lit 31 cryptos : bougies, argent ajouté, qui est pressé, qui paie pour tenir.', 'Il faut une vague : au moins 5 cryptos avec le même signal en 3 jours. La première qui signale est la moins fiable.',
      'Il choisit ta paire qui réunit le plus de faits : foule, funding, VWAP, tendance du bitcoin, bourse, options. HYPE n\'en reçoit pas : la règle y perd.', 'Stop à 1,5 fois l\'amplitude d\'une journée. La moitié sort à 1 fois le risque et le stop remonte à l\'entrée ; le reste vise 2 fois. Tout est fermé au bout de 14 jours.',
      'Terminal éteint : l\'idée t\'arrive au démarrage si elle se prend encore (3 jours au plus, prix resté proche). Sinon, un mot te dit pourquoi.'];
    return `<div class="gr"><div class="c6">${V.card({title: 'Comment une idée naît', body: `<ol class="idhow">${how.map(x => `<li>${esc(x)}</li>`).join('')}</ol>`,
      foot: (E ? `Mesuré sans tricher : ${pc(E.winRate * 100)} d'idées gagnantes. ` : '') + '<a href="#/backtest">Voir la preuve dans Backtest</a>'})}</div><div class="c6">${V.card({title: 'Derniers messages Telegram', body: log == null ? V.load() : L.length ? L.map(a => `<div class="idlog" data-help="${esc(String(a.text || '').trim().slice(0, 900))}"><time>${day((a.t || 0) * 1000, 'full')}</time><span>${esc(String(a.text || '').split('\n').find(x => x.trim()) || '')}</span>${a.sent ? '<i class="ss ok" title="reçu">' + icon('check', 14) + '</i>' : '<i class="ss mid" title="pas parti">' + icon('warn', 14) + '</i>'}</div>`).join('') : V.empty('Aucun message envoyé')})}</div></div>`;
  }

  // ---------- montage : chaque partie n'est redessinée que si elle change ----------
  function put(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el) return;
    let h; try { h = fn(); } catch (e) { LT.showErr(e, 'page Idées'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const key = h.replace(/data-vz="\d+"/g, ''); if (sig[k] === key && !force) return;
    sig[k] = key; V.swap(el, h, force);
  }
  function head() {
    const syms = LT.st.cfg ? LT.st.cfg.symbols : [];
    return `<h1>Idées</h1><span class="s">Ce que le terminal propose, et ce que ça donne vraiment</span><div class="rt">${V.pick('Paire', [['all', 'Toutes']].concat(syms.map(s => [s, base(s)])), pair, 'pair')}${both() ? V.pick('Règle', [['new', 'Nouvelle règle'], ['old', 'Anciennes'], ['all', 'Toutes']], ruleNow(), 'rule') : ''}</div>`;
  }
  function render(force) {
    if (!on) return;
    if (!box.querySelector('[data-part]')) box.innerHTML = '<div class="ph" data-part="head"></div><div class="gr"><div class="c4" data-part="radar"></div><div class="c8 idcol"><div data-part="live"></div><div data-part="paths"></div></div></div><h2 class="sec">Résultats <small>idées terminées</small></h2><div data-part="results"></div><div data-part="journal" class="idj"></div><div data-part="foot"></div>';
    put('head', head, force); top();
    const wait = () => err ? V.card({body: V.empty('Journal indisponible', err)}) : V.card({body: V.load('Lecture du journal…')});
    if (document.activeElement && document.activeElement.id === 'idRisk' && !force) return;               // saisie en cours : on ne touche pas au champ
    put('results', data ? results : wait, force); put('journal', data ? journal : () => '', force); put('foot', foot, force);
  }
  function top() { put('radar', radar); put('live', live); put('paths', tracks); trail(); }
  async function pull() {
    clearTimeout(timer); if (!on) return;
    timer = setTimeout(pull, 30000);
    try {
      const [h, a, s] = await Promise.all([LT.api('/api/history'), LT.api('/api/alerts').catch(() => null), LT.api('/api/signals').catch(() => null)]);
      if (a) log = a.log || []; if (s) all = s.symbols;
      const t = JSON.stringify([h.trades.map(x => [x.id, x.status, x.result, x.r, x.rNow && x.rNow.toFixed(2)]), h.summary && h.summary.n]);
      err = ''; data = h; if (t !== raw) { raw = t; sig.results = sig.journal = ''; } render();
    } catch (e) { err = e.message; render(); }
  }
  function init(lt, el) {
    LT = lt; box = el; if (!box) return;
    box.addEventListener('click', e => {
      const q = s => e.target.closest(s);
      if (q('[data-pair]')) { pair = q('[data-pair]').dataset.pair; openId = null; shown = 12; render(true); }
      else if (q('[data-rule]')) { rule = q('[data-rule]').dataset.rule; openId = null; shown = 12; render(true); }
      else if (q('[data-res]')) { res = q('[data-res]').dataset.res; shown = 12; put('journal', journal, true); }
      else if (q('[data-more]')) { shown += 24; put('journal', journal, true); }
      else if (q('[data-see]')) see(q('[data-see]').dataset.see);
      else if (q('[data-set]')) LT.openSettings(q('[data-set]').dataset.set);
      else if (q('tr[data-id]')) openRow(q('tr[data-id]').dataset.id);
    });
    box.addEventListener('keydown', e => { const r = e.target.matches && e.target.matches('tr[data-id]') && e.target; if (r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openRow(r.dataset.id); } });
    box.addEventListener('change', e => {
      if (e.target.id !== 'idRisk') return;
      riskUsd = Math.max(0, parseFloat(String(e.target.value).replace(',', '.')) || 0);
      try { localStorage.setItem(RISK, String(riskUsd)); } catch (x) { /* navigateur sans stockage */ }
      LT.syncSoon(); e.target.blur(); render(true);
    });
  }
  function see(id) {                                                      // ouvre la paire sur le graphique, avec l'idée dessinée
    const t = (data ? data.trades : []).concat(deskTrades()).find(x => x.id === id); if (!t) return;
    if (LT.st.symbol !== t.symbol) Desk.setTab(t.symbol);
    location.hash = '#/desk';
    if (!LT.st.planOn || !LT.planVisible(t)) { LT.st.planHide = LT.st.planHide.filter(x => x !== id); if (!LT.st.planShow.includes(id)) LT.st.planShow.push(id); LT.st.planOn = true; LT.savePrefs(); LT.syncAllTools(); }
  }
  return {init, show: () => { on = true; render(); pull(); }, hide: () => { on = false; clearTimeout(timer); }, onSignals: () => { if (on) { top(); put('foot', foot); } }, 
    _: {agg, held, tone, paths, loadPath, get pair() { return pair; }, set: o => { if (o.LT) LT = o.LT; if ('data' in o) data = o.data; if ('open' in o) openId = o.open; if ('rule' in o) rule = o.rule; if ('risk' in o) riskUsd = o.risk; }, part: k => ({radar, live, tracks, results, journal, foot}[k])}};
})();
if (typeof module !== 'undefined') module.exports = Ideas;
