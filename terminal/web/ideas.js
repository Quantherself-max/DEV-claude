// Page « Idées » (V69) : réunit l'ancien accueil, la page des idées de trade et l'historique. De haut en bas : ce qui est en cours, ce que
// ça a donné (en % du capital, pour un risque choisi), le journal idée par idée avec le trajet du prix, puis le mode d'emploi, replié.
var Ideas = (() => {                                                     // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, day, until, ago, icon} = V;
  const base = s => String(s || '').replace('USDT', ''), H1 = 3.6e6;
  const RISK = 'lt.histRiskUsd', OPEN = ['pending', 'active', 'tp1'], TFN = {'1d': 'Journalier', '4h': '4 heures', '1h': '1 heure'};
  const RESF = [['all', 'Toutes'], ['win', 'Gagnantes'], ['loss', 'Perdantes'], ['none', 'Sans résultat']];
  let LT = null, box = null, on = false, timer = null, data = null, raw = '', err = '', log = null;
  let all = null, pair = 'all', res = 'all', openId = null, shown = 12, riskUsd = 0;
  const paths = {}, xres = {}, sig = {};
  try { riskUsd = Math.max(0, parseFloat(localStorage.getItem(RISK)) || 0); } catch (e) { riskUsd = 0; }

  // ---------- calculs : tout part du journal ; r = résultat en nombre de fois le risque, donc aussi le % du capital pour 1 % risqué ----------
  const inPair = t => pair === 'all' || t.symbol === pair;
  const sent = () => (data ? data.trades : []).filter(t => t.mode !== 'alerte' && inPair(t));
  const decided = L => L.filter(t => t.status === 'closed' && V.DECIDED.includes(t.result) && ok(t.r)).sort((a, b) => (a.endAt || a.closedAt || 0) - (b.endAt || b.closedAt || 0));
  function agg(L) {
    const D = decided(L), w = D.filter(t => t.r > 0), l = D.filter(t => t.r <= 0), sum = a => a.reduce((s, t) => s + t.r, 0);
    let c = 0, top = 0, dd = 0; const curve = D.map(t => { c += t.r; top = Math.max(top, c); dd = Math.max(dd, top - c); return c; });
    return {D, n: D.length, w: w.length, l: l.length, rate: D.length ? w.length / D.length * 100 : null, r: c, dd, curve, avgW: w.length ? sum(w) / w.length : null, avgL: l.length ? sum(l) / l.length : null,
      tp: D.filter(t => ['tp', 'tp2', 'tp1_be'].includes(t.result)).length, stop: D.filter(t => t.result === 'stop').length, end: D.filter(t => ['timeout', 'switch'].includes(t.result)).length};
  }
  // un résultat s'affiche en % du capital (1 % risqué par idée), ou en dollars si la personne a donné son risque
  const amt = (r, d = 1) => riskUsd > 0 ? sgn(r * riskUsd, 0) + ' $' : pct(r, d);
  const tone = r => Math.abs(r) < 0.005 ? '' : r > 0 ? 'up' : 'dn';
  const unit = () => riskUsd > 0 ? `${num(riskUsd, 0)} $ risqués par idée` : '1 % du capital risqué par idée';

  // ---------- en haut : la semaine, et ce qui est ouvert ----------
  function price(sym) {
    const S = LT.st, o = ((S.ov && S.ov.symbols) || []).find(x => x.symbol === sym);
    return sym === S.symbol && S.data && S.data.symbol === sym ? LT.livePrice(S.data) : o && o.price;
  }
  const deskTrades = () => ((LT.st.sig && LT.st.sig.desk && LT.st.sig.desk.trades) || []).filter(t => t.mode !== 'alerte');
  function week() {
    const S = LT.st.sig, k = S && S.desk; if (!S) return V.card({title: 'Cette semaine', body: V.load()});
    if (S.on === false) return V.card({title: 'Cette semaine', body: V.empty('Les idées de trade sont coupées', 'Réglages, rubrique Idées de trade.') + '<button type="button" class="wide" data-set="ideas">Ouvrir les réglages</button>'});
    const w = k.week || {sent: 0, cap: 5}, syms = Object.entries({...(all || {}), ...S.symbols}), d1 = syms.map(([, x]) => x.tfs && x.tfs['1d']).find(x => x && x.next), dir = S.direction || 'both';
    const dots = Array.from({length: w.cap || 5}, (_, i) => `<i class="${i < w.sent ? 'on' : ''}"></i>`).join('');
    const now = syms.flatMap(([s, x]) => (x.ideas || []).map(i => ({...i, symbol: s}))).filter(i => !(i.send && ['sent', 'alert'].includes(i.send.state))).slice(0, 3);
    const last = syms.map(([s, x]) => ({s, l: x.tfs && x.tfs['1d'] && x.tfs['1d'].last, warm: x.warm !== false, why: x.why})).slice(0, 5);
    return V.card({title: 'Cette semaine', right: `<span class="idots" title="${w.sent} idée(s) envoyée(s) sur ${w.cap} au plus">${dots}</span>`,
      read: `<b>${w.sent}</b> idée${w.sent > 1 ? 's' : ''} envoyée${w.sent > 1 ? 's' : ''} sur ${w.cap} au plus.${d1 ? ` Prochain signal possible <b>${until(d1.next)}</b>, à la clôture de la journée.` : ''}`,
      body: (k.outbox ? `<p class="idn amb">${icon('warn', 15)}${k.outbox > 1 ? `${k.outbox} messages attendent` : 'Un message attend'} : Telegram ne répond pas. Rien n'est perdu.</p>` : '') +
        (now.length ? now.map(i => `<div class="kv"><span>${V.tag(i.side === 'long' ? 'Achat' : 'Vente', i.side === 'long' ? 'up' : 'dn')} ${esc(base(i.symbol))} <small>${esc(TFN[i.tf] || '')}</small></span><em class="muted" title="${esc((i.send && i.send.text) || '')}">${esc(shortWhy(i))}</em></div>`).join('') : '') +
        `<h4 class="idh">Dernier signal journalier</h4>` + last.map(({s, l, warm, why}) => `<div class="kv"><span>${esc(base(s))}</span>${l ? `${V.tag(l.side === 'long' ? 'Achat' : l.side === 'short' ? 'Vente' : 'Rien à faire', l.side === 'long' ? 'up' : l.side === 'short' ? 'dn' : '')}<em class="muted">${day(l.t)}</em>` : `<em class="muted" title="${esc(why || '')}">${warm ? 'aucun récemment' : 'en préparation'}</em>`}</div>`).join(''),
      foot: `Sens de tes trades : ${dir === 'long' ? 'achats seulement' : dir === 'short' ? 'ventes seulement' : 'achats et ventes'} · <button type="button" class="lk" data-set="ideas">changer</button>`});
  }
  const WHY = {quota: 'quota de la semaine atteint', pair: 'maximum atteint sur cette paire', last: 'dernière place réservée', cooldown: 'une idée par paire toutes les 12 h', zone: 'même zone qu\'une idée ouverte', same: 'déjà envoyée', full: '2 idées déjà ouvertes', never: 'contredit l\'idée ouverte', late: 'trop tard', stale: 'prix pas à jour', telegram: 'Telegram ne répond pas'};
  function shortWhy(i) {
    const s = i.send || {};
    if (s.state === 'next') return 'part dans un instant';
    if (s.state === 'blocked') return 'pas envoyée : ' + (WHY[s.code] || 'filtrée');
    if (s.state === 'warming') return 'démarrage en cours';
    return i.tf && i.tf !== '1d' ? 'à titre d\'info, pas envoyée' : 'pas envoyée';
  }
  function live() {
    const S = LT.st.sig; if (!S) return V.card({title: 'En cours', body: V.load('Lecture des idées…')});
    const T = deskTrades().filter(t => OPEN.includes(t.status) && inPair(t)), both = new Set(T.filter(t => t.status !== 'pending').map(t => t.symbol + t.side)).size;
    const lat = T.map(t => { const p = price(t.symbol), rk = V.riskOf(t); return t.status !== 'pending' && ok(p) && rk ? (p / t.entry - 1) * 100 * (t.side === 'long' ? 1 : -1) / rk : null; }).filter(ok), sum = lat.reduce((a, b) => a + b, 0);
    return V.card({title: 'En cours', cls: 'idlive', help: 'Barre : à gauche le stop (sortie en perte), à droite l\'objectif (sortie en gain). Le trait blanc est le prix du moment.',
      right: lat.length ? `<span class="muted small">au prix actuel, ${riskUsd > 0 ? 'en tout' : 'sur ton capital'}</span><b class="${tone(sum)}">${amt(sum)}</b>` : '',
      body: T.length ? `<div class="idg">${T.map(t => V.trade(t, price(t.symbol), {fmtP: LT.fmtP, buttons: `<button type="button" data-see="${esc(t.id)}">${icon('chart', 15)}Voir</button>`})).join('')}</div>`
        : V.empty('Aucune idée ouverte', 'La prochaine part dès qu\'un signal journalier se confirme. Tu la reçois sur Telegram.'),
      foot: T.length > 1 && both > 1 ? 'Chaque idée garde son propre stop et son propre objectif, même quand deux se font face.' : ''});
  }

  // ---------- résultats ----------
  function verdict(a) {
    const s = data.summary || {}, n = a.n;
    if (!n) return V.state('mid', 'Pas encore de résultat');
    if (n < 30) return V.state('mid', 'Trop tôt pour juger');
    if (pair === 'all' && s.avgLo > 0) return V.state('ok', 'Avantage confirmé');
    if (pair === 'all' && s.avgHi < 0) return V.state('no', 'Perd de l\'argent');
    return V.state('mid', 'Pas mieux que le hasard, pour l\'instant');
  }
  function results() {
    const T = sent(), a = agg(T), X = a.D.map(t => t.endAt || t.closedAt), k = riskUsd > 0 ? riskUsd : 1, rows = [];
    if (!a.n) return `<div class="gr"><section class="cd">${V.empty('Pas encore d\'idée terminée' + (pair === 'all' ? '' : ' sur ' + base(pair)), 'Ici : ton taux de réussite, la courbe de résultat et le détail de chaque idée.')}</section></div>`;
    const money = `<label class="idrisk" title="Ce que tu perds si le stop est touché. Laisse vide pour rester en %.">Mon risque par idée <input id="idRisk" type="number" min="0" step="5" value="${riskUsd || ''}" placeholder="en $"> $</label>`;
    const c1 = V.card({title: 'Taux de réussite', help: 'Part des idées terminées qui ont fini en gain. Avec un objectif à 3 fois le risque, 40 % de réussite suffisent en théorie.',
      body: `<div class="idring">${V.ring(a.rate, {size: 128, color: a.r >= 0 ? C.up : C.warn, sub: `${a.w} sur ${a.n}`, label: 'Taux de réussite'})}<div class="idrt">${verdict(a)}<p class="rd">${a.n < 30 ? `Il faut une trentaine d'idées terminées pour se faire un avis.` : `Moyenne par idée : <b>${amt(a.r / a.n, 2)}</b>.`}</p></div></div>` +
        `<h4 class="idh">Comment elles ont fini</h4>` + V.seg([{label: 'Objectif', v: a.tp, color: C.up, txt: String(a.tp)}, {label: 'Durée écoulée', v: a.end, color: '#5c7bb8', txt: String(a.end)}, {label: 'Stop', v: a.stop, color: C.dn, txt: String(a.stop)}]) +
        `<h4 class="idh">Gain et perte moyens</h4>` + V.hbars([{label: 'Quand ça gagne', v: a.avgW || 0, txt: amt(a.avgW || 0), color: C.up}, {label: 'Quand ça perd', v: Math.abs(a.avgL || 0), txt: amt(a.avgL || 0), color: C.dn}])});
    const ids = a.D, c2 = V.card({title: 'Résultat cumulé', help: `Somme des idées terminées, dans l'ordre des sorties, pour ${unit()}. Les positions encore ouvertes n'y sont pas.`, right: money,
      body: `<div class="idsum"><div><span class="num ${a.r >= 0 ? 'up' : 'dn'}">${amt(a.r)}</span><small>${unit()}</small></div><div class="idmini"><span>Pire baisse</span><b>${a.dd > 0 ? amt(-a.dd) : '0'}</b></div><div class="idmini"><span>Idées terminées</span><b>${a.n}</b></div></div>` +
        V.slot({h: 236, x: [Math.min(a.D[0].created, X[0] - H1), ...X], series: [{name: 'Cumul', color: C.acc, y: [0, ...a.curve.map(v => v * k)], split: true, step: false}], zero: true, fmtY: v => riskUsd > 0 ? sgn(v, 0) + ' $' : pct(v, 1),
          fmtX: (t, i) => i ? `${ids[i - 1].side === 'long' ? 'Achat' : 'Vente'} ${base(ids[i - 1].symbol)}, sortie le ${day(t)}` : 'Départ', tip: i => i ? V.tipRow(ids[i - 1].r > 0 ? C.up : C.dn, V.resultOf(ids[i - 1]).word, amt(ids[i - 1].r)) : '', aria: 'Résultat cumulé des idées'})});
    const by = (f, names) => names.map(([key, label]) => { const g = agg(T.filter(t => f(t) === key)); return {label, sub: g.n ? `${pc(g.rate)} de réussite sur ${g.n}` : 'aucune terminée', v: g.r, txt: g.n ? amt(g.r) : '–'}; });
    const syms = [...new Set(T.map(t => t.symbol))];
    const c3 = V.card({title: pair === 'all' ? 'Par paire' : 'Par sens', body: V.hbars(pair === 'all' ? by(t => t.symbol, syms.map(s => [s, base(s)])) : by(t => t.side, [['long', 'Achats'], ['short', 'Ventes']]), {div: true})});
    const c4 = pair === 'all' ? V.card({title: 'Par sens', body: V.hbars(by(t => t.side, [['long', 'Achats'], ['short', 'Ventes']]), {div: true})}) : '';
    const E = (data.summary || {}).expect || {}, ex = Object.entries(E).filter(([s]) => pair === 'all' || s === pair).map(([s, e]) => { const g = agg(T.filter(t => t.symbol === s)); return {label: base(s), sub: `prévu ${pc(e.winRate * 100)}${e.proxy ? ' (mesuré sur SOL, BTC, ETH)' : ''}`, v: g.rate, txt: g.n ? pc(g.rate) : '–', mark: e.winRate * 100, markText: 'prévu par le backtest', color: g.n && g.rate >= e.winRate * 100 ? C.up : C.acc}; });
    const c5 = ex.length ? V.card({title: 'Réel contre backtest', help: 'Barre : taux de réussite réel de tes idées. Trait blanc : taux de réussite mesuré dans le backtest. Avec peu d\'idées, l\'écart ne veut rien dire.', body: V.hbars(ex, {max: 100})}) : '';
    rows.push(`<div class="gr"><div class="c4">${c1}</div><div class="c8">${c2}</div>${[c3, c4, c5].filter(Boolean).map((c, i, z) => `<div class="${z.length === 3 ? 'c4' : 'c6'}">${c}</div>`).join('')}</div>`);
    return rows.join('');
  }

  // ---------- journal ----------
  const outcome = t => t.status !== 'closed' ? 'open' : !V.DECIDED.includes(t.result) ? 'none' : t.r > 0 ? 'win' : 'loss';
  function mini(t) {                                                      // trajet : du stop (gauche) à l'objectif (droite), zone parcourue, et la fin
    if (!t.filledAt || !ok(t.rBest)) return '<span class="muted small">trajet non enregistré</span>';
    const hi = t.solo ? t.rr1 : t.rr2 || t.rr1, x = v => Math.max(0, Math.min(100, (v + 1) / (hi + 1) * 100)), e = ok(t.r) ? t.r : t.rNow, a = x(Math.min(0, t.rWorst || 0)), b = x(Math.max(0, t.rBest || 0));
    return `<div class="idm" data-help="${esc(`Au mieux ${amt(t.rBest)}, au pire ${amt(t.rWorst || 0)}${ok(e) ? `, ${t.status === 'closed' ? 'fin' : 'maintenant'} ${amt(e)}` : ''}. À gauche le stop, à droite l'objectif, le trait : ton entrée.`)}"><i class="l" style="left:${a}%;width:${x(0) - a}%"></i><i class="g" style="left:${x(0)}%;width:${b - x(0)}%"></i><u style="left:${x(0)}%"></u>${ok(e) ? `<b style="left:${x(e)}%;background:${Math.abs(e) < 0.05 ? '#9fb0cc' : e > 0 ? C.up : C.dn}"></b>` : ''}</div>`;
  }
  const held = ms => !ok(ms) || ms < 0 ? '–' : ms < 48 * H1 ? Math.max(1, Math.round(ms / H1)) + ' h' : Math.round(ms / 864e5) + ' jours';
  function journal() {
    const al = data.trades.filter(t => t.mode === 'alerte' && inPair(t)), all = sent(), L = all.filter(t => res === 'all' || outcome(t) === res);
    const row = t => {
      const r = V.resultOf(t), opn = t.status !== 'closed', v = opn ? t.rNow : r.r, is = openId === t.id;
      return `<tr data-id="${esc(t.id)}" class="${is ? 'on' : ''}" tabindex="0" aria-expanded="${is}"><td>${day(t.created)}</td><td>${V.tag(t.side === 'long' ? 'Achat' : 'Vente', t.side === 'long' ? 'up' : 'dn')} <b>${esc(base(t.symbol))}</b></td><td class="idmc">${mini(t)}</td>` +
        `<td>${opn ? `<span class="tg amb">${t.status === 'pending' ? 'En attente' : 'En cours'}</span>` : esc(r.word)}</td><td class="r"><b class="${ok(v) ? tone(Math.round(v * 20) / 20) : 'muted'}">${ok(v) ? amt(v) : '–'}</b></td><td class="r muted">${held(t.held)}</td><td class="r idch">${icon(is ? 'down' : 'right', 14)}</td></tr>` +
        (is ? `<tr class="iddet"><td colspan="7">${detail(t)}</td></tr>` : '');
    };
    return V.card({title: 'Journal', right: all.length ? V.pick('Résultat', RESF, res, 'res') : '',
      body: L.length ? `<div class="idw"><table class="tb idt"><thead><tr><th>Envoi</th><th>Idée</th><th>Du stop à l'objectif</th><th>Fin</th><th class="r">Résultat</th><th class="r">Durée</th><th></th></tr></thead><tbody>${L.slice(0, shown).map(row).join('')}</tbody></table></div>` +
        (L.length > shown ? `<button type="button" class="wide" data-more>Voir plus (${L.length - shown})</button>` : '') : V.empty(all.length ? 'Rien pour ce filtre' : 'Aucune idée envoyée pour l\'instant'),
      foot: (all.length ? `Résultats pour ${unit()}, avant frais. Clique sur une idée pour voir le trajet du prix et ce qu'on en retient.` : '') + (al.length ? ` ${al.length} alerte${al.length > 1 ? 's' : ''} de prudence en plus, dont ${al.filter(t => t.verdict === true).length} juste${al.filter(t => t.verdict === true).length > 1 ? 's' : ''}.` : '')});
  }
  function detail(t) {
    const p = paths[t.id], s = t.story || {}, li = a => (a || []).filter(Boolean).map(x => `<li>${esc(x)}</li>`).join(''), L = (p && p.levels) || t, tp = t.solo ? L.tp1 : L.tp2 || L.tp1, end = t.status === 'closed' ? t.endAt || t.closedAt : p && p.to;
    const chart = !p ? V.load('Lecture du trajet du prix…') : p.error ? V.empty('Trajet indisponible', p.error) : V.slot({type: 'candles', h: 300, bars: p.bars, step: p.bar, fmtY: LT.fmtP, empty: 'Bougies plus disponibles pour cette période',
      refs: [{y: L.entry, label: 'Entrée', color: '#c3c9d6'}, {y: L.stop, label: 'Stop', color: C.dn}, {y: tp, label: 'Objectif', color: C.up}],
      boxes: t.filledAt ? [{x0: t.filledAt, x1: end, y0: L.entry, y1: tp, color: C.up, op: 0.1}, {x0: t.filledAt, x1: end, y0: L.entry, y1: L.stop, color: C.dn, op: 0.1}] : [],
      marks: (p.events || []).filter(e => ['fill', 'end', 'tp1'].includes(e.kind)).map(e => ({x: e.t, y: e.p, label: e.label, color: e.kind === 'fill' ? '#fff' : ok(t.r) && t.r > 0 ? C.up : C.dn}))});
    const xs = t.x && (t.x.agree + t.x.disagree + t.x.neutral) ? `<li>Comptes X suivis : ${t.x.agree} d'accord, ${t.x.disagree} contre, ${t.x.neutral} sans avis net.</li>` : '', xk = t.symbol + '|' + t.side, xo = xres[xk];
    return `<div class="idd"><div class="idc">${chart}</div><div class="idx"><h4>Ce qui s'est passé</h4><ul>${li(s.result)}${xs}</ul>${(s.lesson || []).length ? `<h4>À retenir</h4><ul>${li(s.lesson)}</ul>` : ''}` +
      `<div class="idb"><button type="button" data-see="${esc(t.id)}">${icon('chart', 15)}Voir sur le graphique</button>${t.status !== 'closed' && !t.x ? `<button type="button" data-xop="${esc(xk)}">Avis des comptes X</button>` : ''}</div>${xo ? `<p class="small muted">${esc(xo)}</p>` : ''}` +
      V.more('Le déroulé et le plan envoyé', `<ol class="idl">${(s.events || []).map(e => `<li><time>${e.t ? day(e.t, 'full') : 'maintenant'}</time>${esc(e.text)}</li>`).join('')}</ol><h4>Plan</h4><ul>${li(s.plan)}</ul><h4>Pourquoi cette idée</h4><ul>${li(s.why)}</ul>${t.text ? `<details class="mo"><summary>${icon('right', 14)}Message Telegram</summary><pre class="idp">${esc(t.text)}</pre></details>` : ''}`) + '</div></div>';
  }
  async function openRow(id) {
    openId = openId === id ? null : id; put('journal', journal);
    if (openId && !paths[id]) { try { paths[id] = await LT.api('/api/history/trade?id=' + encodeURIComponent(id)); } catch (e) { paths[id] = {error: e.message}; } if (openId === id && on) put('journal', journal); }
  }
  async function opinions(k) {
    const [s, side] = k.split('|'); xres[k] = 'Lecture des posts…'; put('journal', journal);
    try {
      const r = await LT.api(`/api/influencers?symbol=${s}&side=${side}`), a = r.summary;
      xres[k] = !r.on ? 'Aucun compte X configuré : Réglages, rubrique « Avis sur X ».' : `${a.agree} d'accord, ${a.disagree} contre, ${a.neutral} sans avis net, ${a.none} sans post récent. Lecture automatique, à titre indicatif.`;
    } catch (e) { xres[k] = 'Indisponible : ' + e.message; }
    if (on) put('journal', journal);
  }

  // ---------- en bas : derniers messages et mode d'emploi ----------
  function foot() {
    const S = LT.st.sig, st = S && Object.values(S.symbols || {}).map(x => x.status).find(Boolean) || {}, L = (log || []).slice(-8).reverse();
    const lv = {'validé': ['ok', 'Fiable'], 'prometteur': ['mid', 'Prometteur'], 'non validé': ['no', 'Pas rentable']};
    const how = ['Le prix dépasse le dernier sommet, ou casse le dernier creux.', 'On regarde qui pousse : de l\'argent neuf entre-t-il, et ce sont des acheteurs ou des vendeurs pressés ?', 'De l\'argent neuf : on suit ceux qui l\'apportent. Sinon, on ne fait rien.', 'Entrée au prix du marché, stop derrière la bougie, objectif à 3 fois le risque, sortie au bout de 10 jours au plus.'];
    return `<div class="gr"><div class="c6">${V.card({title: 'Comment une idée naît', body: `<ol class="idhow">${how.map(x => `<li>${esc(x)}</li>`).join('')}</ol><h4 class="idh">Unités de temps surveillées</h4>` +
      ['1d', '4h', '1h'].map(k => { const q = st[k], z = q && lv[q.level]; return q ? `<div class="kv"><span>${TFN[k]}</span>${V.state(z ? z[0] : 'mid', z ? z[1] : q.level || '')}<em class="muted">${q.send ? 'envoyé sur Telegram' : 'affiché seulement'}</em></div>` : ''; }).join(''),
      foot: '<a href="#/backtest">Voir la preuve dans Backtest</a>'})}</div><div class="c6">${V.card({title: 'Derniers messages Telegram', body: log == null ? V.load() : L.length ? L.map(a => `<div class="idlog" data-help="${esc(String(a.text || '').trim().slice(0, 900))}"><time>${day((a.t || 0) * 1000, 'full')}</time><span>${esc(String(a.text || '').split('\n').find(x => x.trim()) || '')}</span>${a.sent ? '<i class="ss ok" title="reçu">' + icon('check', 14) + '</i>' : '<i class="ss mid" title="pas parti">' + icon('warn', 14) + '</i>'}</div>`).join('') : V.empty('Aucun message envoyé')})}</div></div>`;
  }

  // ---------- montage : chaque partie n'est redessinée que si elle change ----------
  function put(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el) return;
    let h; try { h = fn(); } catch (e) { LT.showErr(e, 'page Idées'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const key = h.replace(/data-vz="\d+"/g, ''); if (sig[k] === key && !force) return;
    sig[k] = key; el.innerHTML = h; V.paint(el);
  }
  function head() {
    const syms = LT.st.cfg ? LT.st.cfg.symbols : [];
    return `<h1>Idées</h1><span class="s">Ce que le terminal propose, et ce que ça donne vraiment</span><div class="rt">${V.pick('Paire', [['all', 'Toutes']].concat(syms.map(s => [s, base(s)])), pair, 'pair')}</div>`;
  }
  function render(force) {
    if (!on) return;
    if (!box.querySelector('[data-part]')) box.innerHTML = '<div class="ph" data-part="head"></div><div class="gr"><div class="c4" data-part="week"></div><div class="c8" data-part="live"></div></div><h2 class="sec">Résultats <small>idées terminées</small></h2><div data-part="results"></div><div data-part="journal" class="idj"></div><div data-part="foot"></div>';
    put('head', head, force); top();
    const wait = () => err ? V.card({body: V.empty('Journal indisponible', err)}) : V.card({body: V.load('Lecture du journal…')});
    if (document.activeElement && document.activeElement.id === 'idRisk' && !force) return;               // saisie en cours : on ne touche pas au champ
    put('results', data ? results : wait, force); put('journal', data ? journal : () => '', force); put('foot', foot, force);
  }
  function top() { put('week', week); put('live', live); }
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
      else if (q('[data-res]')) { res = q('[data-res]').dataset.res; shown = 12; put('journal', journal, true); }
      else if (q('[data-more]')) { shown += 24; put('journal', journal, true); }
      else if (q('[data-see]')) see(q('[data-see]').dataset.see);
      else if (q('[data-xop]')) opinions(q('[data-xop]').dataset.xop);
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
    if (!LT.st.planOn || !LT.planVisible(t)) { if (LT.st.planHide.includes(id) || !LT.st.planShow.includes(id)) LT.st.planHide = LT.st.planHide.filter(x => x !== id); if (!LT.st.planShow.includes(id)) LT.st.planShow.push(id); LT.st.planOn = true; LT.savePrefs(); LT.syncAllTools(); }
  }
  return {init, show: () => { on = true; render(); pull(); }, hide: () => { on = false; clearTimeout(timer); }, onSignals: () => { if (on) { top(); put('foot', foot); } }, _: {agg, get pair() { return pair; }}};
})();
if (typeof module !== 'undefined') module.exports = Ideas;
