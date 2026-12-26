// Page « Mes trades » (V76) : la personne colle son adresse publique Hyperliquid, rien d'autre. Le terminal retrouve tous ses trades, les tient à jour, et montre
// le résultat, ce qui se change (essais refaits sur ses vrais trades), les positions ouvertes, puis chaque trade avec un commentaire et le trajet du prix.
var Trades = (() => {                                                     // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, day, ago, icon} = V, KEY = 'lt.tradesPeriod', NB = '\u00a0';
  const PER = [['30', '30 jours'], ['90', '3 mois'], ['365', '1 an'], ['all', 'Tout']], RES = [['all', 'Tous'], ['win', 'Gagnants'], ['loss', 'Perdants']];
  let LT = null, box = null, on = false, data = null, err = '', msg = '', busy = false, edit = false, sure = false, period = 'all', coin = '', res = 'all', openId = null, shown = 15, seq = 0, ac = null, slow = null;
  const sig = {}, paths = {}, asked = {};
  try { const p = localStorage.getItem(KEY); if (PER.some(x => x[0] === p)) period = p; } catch (e) { /* rien */ }
  const cash = v => !ok(v) ? '–' : Math.abs(v) >= 9.95 || Math.abs(v) < 0.005 ? sgn(v, 0) + NB + '$' : sgn(v, 2) + NB + '$', plain = v => cash(v).replace(/^\+/, '');
  const part = v => pct(v, Math.abs(v) >= 99.95 ? 0 : 1), tone = v => !ok(v) || Math.abs(v) < 0.005 ? '' : v > 0 ? 'up' : 'dn', many = (n, w) => `${num(n, 0)} ${w}${n > 1 ? 's' : ''}`;
  const short = a => a.slice(0, 6) + '…' + a.slice(-4), H = 3.6e6, held = ms => ms < 90 * 6e4 ? Math.max(1, Math.round(ms / 6e4)) + ' min' : ms < 36 * H ? Math.round(ms / H) + ' h' : Math.round(ms / 864e5) + ' jours';
  const sideTag = s => V.tag(s > 0 ? 'Achat' : 'Vente', s > 0 ? 'up' : 'dn');

  // ---------- coller l'adresse ----------
  function ask() {
    const now = data && data.address;
    return V.card({cls: 'mtask', title: now ? 'Changer d\'adresse' : 'Colle ton adresse Hyperliquid', body:
      `<form id="mtForm"><input id="mtAddr" type="text" inputmode="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="0x…" aria-label="Adresse publique Hyperliquid"><button type="submit" class="primary">${busy ? 'Recherche…' : 'Suivre mes trades'}</button>${now ? '<button type="button" data-cancel>Annuler</button>' : ''}</form>` +
      (msg ? `<p class="idn amb" role="alert">${icon('warn', 15)}<span>${esc(msg)}</span></p>` : '') +
      `<ol class="idhow"><li>Sur Hyperliquid, clique sur ton adresse (0x…), en haut à droite, puis copie-la.</li><li>Colle-la ici. Le lien de ton compte marche aussi.</li><li>C'est tout : tes trades arrivent, et chaque nouveau s'ajoute tout seul.</li></ol>`,
      foot: 'Seulement l\'adresse publique. Jamais de clé privée ni de phrase secrète : elles sont refusées. L\'adresse reste sur ce PC et n\'est envoyée qu\'à Hyperliquid.' + (now ? ' <button type="button" class="lk" data-forget>Ne plus suivre et effacer mes trades de ce PC</button>' : '')});
  }
  async function send(text) {
    if (busy) return; busy = true; msg = ''; draw('ask', ask, true);
    try {
      const r = await LT.api('/api/compte', {address: text});
      if (r.ok) { edit = false; coin = ''; openId = null; shown = 15; data = null; Object.keys(paths).forEach(k => delete paths[k]); }
      else msg = r.detail || 'Adresse refusée.';
    } catch (e) { msg = 'Le terminal n\'a pas répondu. Réessaie.'; }
    busy = false;
    if (msg) { draw('ask', ask, true); const i = box.querySelector('#mtAddr'); if (i) { i.value = /^(0x|https?:)/i.test(text) && text.replace(/^0x/i, '').length <= 60 ? text : ''; i.focus(); } }
    else { render(true); pull(); }
  }

  // ---------- en haut ----------
  const STAGE = {first: 'Lecture de tes derniers trades', past: 'Lecture de ton historique, jusqu\'au premier jour', fund: 'Lecture du funding payé et reçu', paths: 'Mesure du trajet du prix de chaque trade'};
  function head() {
    const d = data;
    return `<h1>Mes trades</h1><span class="s">${d && d.address ? `<button type="button" class="lk" data-edit title="${esc(d.address)}">${short(esc(d.address))}</button>` : 'Ton compte Hyperliquid, trade par trade'}</span>` +
      (d && d.ready && !edit ? `<div class="rt">${(d.coins || []).length > 1 ? `<select id="mtCoin" aria-label="Crypto"><option value="">Toutes les cryptos</option>${d.coins.map(([c, n, k]) => `<option value="${esc(c)}"${c === coin ? ' selected' : ''}>${esc(n)} (${k})</option>`).join('')}</select>` : ''}${V.pick('Période', PER, period, 'per')}</div>` : '');
  }
  function state() {
    const d = data; if (!d || !d.ready) return '';
    const s = d.status, note = (t, k = 'amb') => `<p class="idn ${k}">${icon('warn', 15)}<span>${t}</span></p>`;
    if (d.fatal) return V.card({body: V.empty('Rien à suivre à cette adresse', d.fatal) + '<button type="button" class="wide" data-edit>Changer d\'adresse</button>'});
    let h = '';
    if (s.stage !== 'ok') h += `<div class="mtprog"><i></i><span>${esc(STAGE[s.stage] || 'Lecture')}${s.stage === 'paths' ? ` : reste ${many(s.left, 'trade')}` : s.fills ? ` : ${num(s.fills, 0)} exécutions lues` : ''}</span></div>`;
    if (s.error) h += note(esc(s.error));
    if (d.status.note) h += note(esc(d.status.note));
    if (d.subs && d.subs.length) h += `<p class="idn">${icon('info', 15)}<span>Ce compte a ${many(d.subs.length, 'sous-compte')} : ${d.subs.map(([a, n]) => `<button type="button" class="lk" data-follow="${esc(a)}">${esc(n || short(a))}</button>`).join(', ')}. Clique pour suivre l'un d'eux à la place.</span></p>`;
    return h;
  }

  // ---------- le bilan ----------
  function sum() {
    const d = data, s = d.sum;
    if (!s.n) return `<div class="gr"><section class="cd">${V.empty(d.all ? 'Aucun trade terminé sur cette période' : d.status.stage === 'ok' ? 'Aucun trade terminé pour l\'instant' : 'Lecture en cours…', d.all ? 'Choisis une période plus longue.' : 'Un trade apparaît ici dès qu\'il est entièrement fermé.')}</section></div>`;
    const need = s.avgW && s.avgL ? -s.avgL / (s.avgW - s.avgL) * 100 : null, m = Math.max(Math.abs(s.avgW || 0), Math.abs(s.avgL || 0));
    const c1 = V.card({title: 'Trades gagnants', help: 'Part de tes trades fermés en gain, frais et funding compris. Dessous : ce que rapporte un trade gagnant et ce que coûte un perdant, en moyenne, en dollars et en % de la position (sans le levier).',
      body: `<div class="idring">${V.ring(s.rate, {size: 128, color: s.net >= 0 ? C.up : C.warn, sub: `${s.w} sur ${s.n}`, label: 'Trades gagnants'})}<div class="idrt"><p class="rd">${!ok(need) ? '' : s.n < 20 ? 'Peu de trades : ces chiffres vont encore bouger.' : s.rate >= need ? `Avec ces gains et ces pertes, <b>${pc(need)}</b> suffisent pour être à l'équilibre.` : `Avec ces gains et ces pertes, il en faudrait <b>${pc(need)}</b> pour être à l'équilibre.`}</p></div></div>` +
        `<h4 class="idh">En moyenne, par trade</h4>` + V.hbars([{label: 'Quand ça gagne', sub: ok(s.pctW) ? `${part(s.pctW)} de la position` : '', v: s.avgW || 0, txt: cash(s.avgW), color: C.up}, {label: 'Quand ça perd', sub: ok(s.pctL) ? `${part(s.pctL)} de la position` : '', v: Math.abs(s.avgL || 0), txt: cash(s.avgL), color: C.dn}], {max: m || 1}) +
        `<h4 class="idh">Ce que le compte a payé</h4>` + `<div class="kv"><span>Frais</span><b>${plain(-s.fees)}</b></div><div class="kv"><span>Funding</span><b>${cash(s.funding)}</b></div>`});
    const X = d.curve, T = new Map(d.trades.map(t => [t.id, t])), k = d.check;
    const c2 = V.card({title: 'Résultat cumulé', help: 'Somme de tes trades fermés, dans l\'ordre des fermetures, frais et funding compris. Les positions encore ouvertes n\'y sont pas.',
      right: k ? `<span data-help="${esc(`Depuis le premier jour, positions ouvertes comprises : ${cash(k.ours)} calculés ici, ${cash(k.theirs)} affichés par Hyperliquid.${k.gap > 5 ? ' La bourse ne publie pas le détail de cet écart.' : ''}`)}">${k.gap > 5 ? V.state('mid', 'Écart avec Hyperliquid') : V.state('ok', k.gap <= 1 ? 'Total vérifié avec Hyperliquid' : `Total vérifié à ${num(k.gap, 0)} % près`)}</span>` : '',
      body: `<div class="idsum"><div><span class="num ${tone(s.net)}">${cash(s.net)}</span><small>${many(s.n, 'trade')} ${s.n > 1 ? 'fermés' : 'fermé'}${coin ? ' sur ' + esc((d.coins.find(c => c[0] === coin) || ['', coin])[1]) : ''}</small></div><div class="idmini"><span>Pire baisse</span><b>${s.dd > 0 ? plain(-s.dd) : '0'}</b></div>${ok(s.held) ? `<div class="idmini"><span>Durée habituelle</span><b>${held(s.held)}</b></div>` : ''}</div>` +
        V.slot({h: 250, x: [X[0][0] - Math.max(H, (X[X.length - 1][0] - X[0][0]) * 0.02), ...X.map(p => p[0])], series: [{name: 'Cumul', color: C.acc, y: [0, ...X.map(p => p[1])], split: true, step: false}], zero: true, fmtY: v => cash(v), fmtX: (t, i) => i ? day(t, 'full') : 'Départ',
          tip: i => { const t = i && T.get(X[i - 1][2]); return t ? V.tipRow(t.net > 0 ? C.up : C.dn, `${t.side > 0 ? 'Achat' : 'Vente'} ${t.name}`, cash(t.net)) : ''; }, aria: 'Résultat cumulé des trades fermés'})});
    return `<div class="gr"><div class="c4">${c1}</div><div class="c8">${c2}</div></div>`;
  }

  // ---------- ce qui se change ----------
  function advice() {
    const d = data, a = d.advice; if (!a || !d.sum.n) return '';
    const card = x => { const m = Math.max(Math.abs(x.real), Math.abs(x.would)); return `<section class="cd mtad ${x.k}"><header><h3>${esc(x.title)}</h3></header><p class="rd">${esc(x.txt)}</p>${V.hbars([{label: 'Ton résultat', v: x.real, txt: cash(x.real)}, {label: 'Avec ce changement', v: x.would, txt: cash(x.would)}], {div: true, max: m})}<p class="mtdo">${icon('right', 15)}<span>${esc(x.do)}</span></p></section>`; };
    const facts = (a.facts || []).map(f => `<li class="${f.good ? 'ok' : 'no'}">${icon(f.good ? 'ok' : 'warn', 15)}<span><b>${esc(f.txt)}</b>${f.do ? `<small>${esc(f.do)}</small>` : ''}</span></li>`).join('');
    const none = a.few ? `Il faut au moins ${a.need} trades fermés pour chercher ce qui se change : tu en as ${d.sum.n}.` : 'Aucun des changements essayés n\'aurait aidé tout au long de ton historique.';
    return `<h2 class="sec">Ce que tu peux changer <small>essayé sur tes propres trades</small></h2>` + (a.list.length ? `<div class="mtads n${a.list.length}">${a.list.map(card).join('')}</div>` : '') +
      (facts || !a.list.length ? V.card({cls: 'mtfacts', body: (a.list.length ? '' : `<p class="rd">${esc(none)}</p>`) + (facts ? `<ul>${facts}</ul>` : '')}) : '') + (a.list.length && a.proof ? `<p class="muted small mtproof">${esc(a.proof)}</p>` : '');
  }

  // ---------- positions ouvertes ----------
  function levels(o) {                                                    // du pire au meilleur niveau : liquidation ou stop, entrée, prix, objectif
    const P = [['liq', 'Liquidation', o.liq, C.warn], ['stop', 'Stop', o.stop, C.dn], ['entry', 'Entrée', o.entry, '#c3c9d6'], ['goal', 'Objectif', o.goal, C.up]].filter(x => ok(x[2]) && x[2] > 0 && Math.abs(x[2] / o.mark - 1) < 0.6);
    const all = P.map(x => x[2]).concat(o.mark), lo = Math.min(...all), hi = Math.max(...all), X = p => { const v = hi > lo ? (p - lo) / (hi - lo) * 92 + 4 : 50; return o.side > 0 ? v : 100 - v; };
    return `<div class="mtlv" role="img" aria-label="${esc(P.map(x => `${x[1]} ${LT.fmtP(x[2])}`).join(', ') + `, prix ${LT.fmtP(o.mark)}`)}"><div class="mtb"><i class="${tone((o.mark - o.entry) * o.side)}" style="left:${Math.min(X(o.entry), X(o.mark))}%;width:${Math.abs(X(o.entry) - X(o.mark))}%"></i>${P.map(x => `<s style="left:${X(x[2])}%;background:${x[3]}"></s>`).join('')}<u style="left:${X(o.mark)}%"></u></div></div>` +
      `<div class="mtlg">${P.map(x => `<span><i style="background:${x[3]}"></i>${x[1]} <b>${LT.fmtP(x[2])}</b></span>`).join('')}<span><i class="now"></i>Prix <b>${LT.fmtP(o.mark)}</b></span></div>`;
  }
  function open() {
    const O = data.open; if (!O.length) return '';
    const net = O.reduce((a, o) => a + o.net, 0);
    return V.card({title: 'En cours', help: 'Résultat du moment, funding compris, avant les frais. La barre va de ce qui te ferait sortir en perte (à gauche) à ton objectif (à droite) ; le trait blanc est le prix.',
      right: O.length > 1 ? `<span class="muted small">en tout</span><b class="${tone(net)}">${cash(net)}</b>` : '', body: `<div class="idg">${O.map(o => `<article class="mtop"><header>${sideTag(o.side)}<b>${esc(o.name)}</b>${o.lev ? `<small>× ${num(o.lev, 0)}</small>` : ''}<span class="rt"><b class="${tone(o.net)}">${cash(o.net)}</b><small>${part(o.pct)}</small></span></header>${ok(o.mark) ? levels(o) : ''}` +
        `<p class="mtc">${esc(o.txt)}</p>${o.tip ? `<p class="mtdo">${icon('right', 15)}<span>${esc(o.tip)}</span></p>` : ''}<footer>${num(o.usd, 0)}${NB}$ engagés${o.t0 ? ` · ouvert depuis ${held(Date.now() - o.t0)}` : ''}</footer></article>`).join('')}</div>`});
  }

  // ---------- où ça gagne ----------
  function where() {
    const d = data; if (d.sum.n < 5) return '';
    const bars = (L, f) => V.hbars(L.map(x => ({label: x.label, sub: `${many(x.n, 'trade')}, ${pc(x.w / x.n * 100)} gagnants`, v: x.net, txt: cash(x.net), ...(f ? f(x) : {})})), {div: true});
    const A = [], M = d.byMonth, name = k => V.DF.m.format(new Date(+k.slice(0, 4), +k.slice(5) - 1, 15));
    if (M.length > 1) A.push(V.card({title: 'Mois par mois', body: V.slot({type: 'bars', h: 210, x: M.map(m => name(m[0])), y: M.map(m => m[1]), name: 'Résultat', fmtY: cash, vals: M.length <= 9, axis: M.length > 9, top: 14, fmtX: (x, i) => `${name(M[i][0])} ${M[i][0].slice(0, 4)}`, tip: i => V.tipRow('#5a6b8c', 'Trades', num(M[i][2], 0)), aria: 'Résultat de chaque mois'})}));
    if (!coin && d.byCoin.length > 1) A.push(V.card({title: 'Par crypto', body: bars(d.byCoin)}));
    A.push(V.card({title: 'Par durée', body: bars(d.byHeld)}));
    A.push(V.card({title: 'Par sens', body: bars(d.bySide) + (d.byEnd.length ? `<h4 class="idh">Comment ils se sont fermés</h4>` + bars(d.byEnd) : '')}));
    if (d.byIdea.length) A.push(V.card({title: 'Avec ou sans idée du terminal', help: 'Avec : le terminal avait envoyé une idée sur la même crypto et dans le même sens, dans les trois jours d\'avant.', body: bars(d.byIdea)}));
    return `<h2 class="sec">Où tu gagnes, où tu perds</h2><div class="gr">${A.map((c, i) => `<div class="${A.length === 3 || (A.length === 5 && i > 1) ? 'c4' : 'c6'}">${c}</div>`).join('')}</div>`;
  }

  // ---------- chaque trade ----------
  function mini(t, m) {                                                   // du plus bas au plus haut du trade, et là où il a fini
    const lo = Math.min(t.lo || 0, t.pct, 0), hi = Math.max(t.hi || 0, t.pct, 0), X = v => 50 + Math.max(-1, Math.min(1, v / m)) * 48, known = ok(t.hi);
    return `<div class="idm" data-help="${esc(known ? `Au mieux ${part(hi)}, au pire ${part(lo)}, fin ${part(t.pct)}.` : `Fin ${part(t.pct)}. Trade trop court ou trop ancien pour connaître son trajet.`)}">${known ? `<i class="l" style="left:${X(lo)}%;width:${50 - X(lo)}%"></i><i class="g" style="left:50%;width:${X(hi) - 50}%"></i>` : ''}<u style="left:50%"></u><b style="left:${X(t.pct)}%" class="${t.pct >= 0 ? 'p' : 'n'}"></b></div>`;
  }
  function list() {
    const d = data; if (!d.sum.n) return '';
    const L = d.trades.filter(t => res === 'all' || (t.net > 0) === (res === 'win')), A = d.trades.map(t => Math.abs(t.pct)).sort((a, b) => a - b), m = Math.max(1, 2.2 * (A[Math.floor(A.length * 0.8)] || 1));
    const row = t => { const is = openId === t.id; return `<article class="mtr${is ? ' on' : ''}"><button type="button" data-row="${esc(t.id)}" aria-expanded="${is}"><time>${day(t.t1)}<small>${t.cut ? '' : held(t.t1 - t.t0)}</small></time><span class="mtn">${sideTag(t.side)} <b>${esc(t.name)}</b>${t.end ? `<small>${esc(t.end)}</small>` : ''}</span>${mini(t, m)}<span class="mtv"><b class="${tone(t.net)}">${cash(t.net)}</b><small>${part(t.pct)}</small></span>${icon(is ? 'down' : 'right', 14)}<span class="mtc">${esc(t.txt)}</span></button>${is ? detail(t) : ''}</article>`; };
    return V.card({title: 'Chaque trade', right: V.pick('Résultat', RES, res, 'res'), body: L.length ? L.slice(0, shown).map(row).join('') + (L.length > shown ? `<button type="button" class="wide" data-more>Voir plus (${num(L.length - shown, 0)})</button>` : '') : V.empty('Rien pour ce filtre'),
      foot: `Barre : au plus bas et au plus haut du trade ; le point, là où il a fini. En % de la position, sans le levier.${d.more ? ` Les ${num(d.trades.length, 0)} derniers sont affichés ; les plus anciens comptent dans le bilan.` : ''}`});
  }
  function detail(t) {
    const p = paths[t.id], kv = (a, b) => `<div class="kv"><span>${a}</span><b>${b}</b></div>`;
    const chart = !p ? V.load('Lecture du trajet du prix…') : p.error ? V.empty('Trajet indisponible', p.error) : !p.bars.length ? V.empty('Bougies plus disponibles pour cette période') : V.slot({type: 'candles', h: 300, bars: p.bars, step: p.step, fmtY: LT.fmtP,
      refs: [{y: p.entry, label: p.ins.length > 1 ? 'Entrée moyenne' : 'Entrée', color: '#c3c9d6'}, ...(ok(p.stop) ? [{y: p.stop, label: 'Stop', color: C.dn}] : [])],
      boxes: ok(p.exit) ? [{x0: p.from, x1: p.to, y0: p.entry, y1: p.exit, color: t.net > 0 ? C.up : C.dn, op: 0.12}] : [],
      marks: p.ins.map((o, i) => ({x: o[0], y: o[1], label: i ? '' : 'Entrée', color: '#fff'})).concat(p.outs.map((o, i) => ({x: o[0], y: o[1], label: i === p.outs.length - 1 ? 'Sortie' : '', color: t.net > 0 ? C.up : C.dn})))});
    return `<div class="idd"><div class="idc">${chart}</div><div class="idx">${t.tip ? `<h4>À essayer</h4><p class="mtdo">${icon('right', 15)}<span>${esc(t.tip)}</span></p>` : ''}<h4>Le trade</h4>${kv('Entrée', LT.fmtP(t.entry) + (t.ins > 1 ? ` <small>en ${t.ins} fois</small>` : ''))}${kv('Sortie', LT.fmtP(t.exit) + (t.outs > 1 ? ` <small>en ${t.outs} fois</small>` : ''))}${kv('Taille', num(t.usd, 0) + NB + '$')}` +
      `${t.stop === false ? kv('Stop', 'aucun') : ok(t.stop) ? kv('Stop posé', t.stop > 0 ? `à ${pc(t.stop, 1)} de l'entrée` : 'à l\'entrée ou mieux') : ''}${kv('Gain du prix', cash(t.pnl))}${kv('Frais', plain(-t.fees))}${Math.abs(t.funding) >= 0.005 ? kv('Funding', cash(t.funding)) : ''}${t.idea ? kv('Idée du terminal', 'oui') : ''}</div></div>`;
  }
  async function openRow(id) {
    openId = openId === id ? null : id; draw('list', list, true);
    if (!openId || (paths[id] && !paths[id].error)) return;
    asked[id] = asked[id] || LT.api('/api/compte/trade?id=' + encodeURIComponent(id)).then(r => { paths[id] = r; }, e => { paths[id] = {error: e.message}; }).then(() => { delete asked[id]; });
    await asked[id]; if (openId === id && on) draw('list', list, true);
  }
  function foot() {
    const s = data.spot; return s && !coin ? `<p class="muted small mtproof">En plus, au comptant : ${many(s.n, 'vente')}, ${cash(s.net)} selon Hyperliquid. C'est à part, car un transfert de jetons fausse leur prix d'achat.</p>` : '';
  }

  // ---------- montage : chaque partie n'est redessinée que si elle change ----------
  function draw(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el) return;
    let h; try { h = V.fine(fn()); } catch (e) { LT.showErr(e, 'page Mes trades'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const key = h.replace(/data-vz="\d+"/g, ''); if (sig[k] === key && !force) return;
    sig[k] = key; V.swap(el, h, force);
  }
  const PARTS = {state, sum, open, advice, where, list, foot};
  function render(force) {
    if (!on) return;
    if (!box.querySelector('[data-part]')) box.innerHTML = '<div class="ph" data-part="head"></div>' + ['ask', ...Object.keys(PARTS)].map(k => `<div data-part="${k}"></div>`).join('');
    draw('head', head, force);
    const form = !!data && (edit || !data.address);
    if (!(form && box.querySelector('#mtAddr')) || force) draw('ask', !data ? () => V.card({body: err ? V.empty('Lecture impossible', err) : V.load('Lecture de tes trades…')}) : form ? ask : () => '', force);      // saisie en cours : on ne touche pas au champ
    const full = data && data.ready && !form;
    Object.entries(PARTS).forEach(([k, f]) => draw(k, full && (k === 'state' || !data.fatal) ? f : () => '', force));
  }
  async function pull() {                                                 // relue quand le terminal a du nouveau
    const n = ++seq; if (!on) return;
    try { const d = await LT.api(`/api/compte?p=${period === 'all' ? '' : period}&coin=${encodeURIComponent(coin)}`); if (n !== seq) return; data = d; err = ''; }
    catch (e) { if (n !== seq) return; err = e.message; }
    render();
  }
  const nap = ms => new Promise(r => { slow = setTimeout(r, ms); });
  async function follow(me) {                                             // une seule demande ouverte, tant que la page est à l'écran
    while (on && me === ac) {
      if (document.hidden || !data) { await nap(1500); if (!data) await pull(); continue; }
      const t = Date.now(), was = data.rev || 0;
      try { const r = await LT.api('/api/compte/wait?since=' + was, undefined, 0, me.signal); if (on && me === ac && r.rev !== was) { await pull(); await nap(data && data.status && data.status.stage !== 'ok' ? 2500 : 800); } else if (Date.now() - t < 1000) await nap(10000); }
      catch (e) { if (me.signal.aborted) return; await nap(5000); }
    }
  }
  function init(lt, el) {
    LT = lt; box = el;
    box.addEventListener('submit', e => { if (e.target.id !== 'mtForm') return; e.preventDefault(); const v = box.querySelector('#mtAddr').value.trim(); if (v) send(v); });
    box.addEventListener('change', e => { if (e.target.id === 'mtCoin') { coin = e.target.value; shown = 15; openId = null; pull(); } });
    box.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return; const s = b.dataset;
      if (s.row) openRow(s.row);
      else if (s.per) { period = s.per; shown = 15; openId = null; try { localStorage.setItem(KEY, period); } catch (x) { /* rien */ } draw('head', head); pull(); }
      else if (s.res) { res = s.res; shown = 15; draw('list', list, true); }
      else if ('more' in s) { shown += 30; draw('list', list, true); }
      else if ('edit' in s) { edit = !edit; msg = ''; sure = false; render(true); const i = box.querySelector('#mtAddr'); if (i) i.focus(); }
      else if ('cancel' in s) { edit = false; msg = ''; render(true); }
      else if (s.follow) send(s.follow);
      else if ('forget' in s) forget();
    });
  }
  async function forget() {
    if (!sure) { sure = true; const b = box.querySelector('[data-forget]'); if (b) b.textContent = 'Sûr ? Clique encore pour effacer'; return; }
    sure = false; try { await LT.api('/api/compte', {forget: true}); } catch (e) { msg = 'Le terminal n\'a pas répondu. Réessaie.'; }
    edit = false; data = null; coin = ''; render(true); pull();
  }
  function show() { on = true; render(); if (ac) ac.abort(); ac = new AbortController(); pull(); follow(ac); }
  function hide() { on = false; if (ac) ac.abort(); ac = null; clearTimeout(slow); }
  return {init, show, hide, _: {render, set: (d, o = {}) => { data = d; if ('edit' in o) edit = o.edit; if ('msg' in o) msg = o.msg; if ('res' in o) res = o.res; if ('open' in o) openId = o.open; }, paths, send, parts: {...PARTS, ask, head}}};
})();
