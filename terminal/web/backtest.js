// Page « Backtest » (V69, refaite en V72) : la règle des idées rejouée sur les vrais prix de Binance. Deux lectures : « sans tricher » (la règle est
// réapprise chaque année sur les années d'avant, puis jugée sur la suivante) et la règle finale, flattée. Dans l'ordre : est-ce que ça gagne, ce que
// devient le capital, comment, contre quoi, à quoi s'attendre ; puis toutes les autres pistes testées, une phrase chacune.
var Backtest = (() => {                                                  // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, num, pct, pc, day, icon} = V;
  const H1 = 3.6e6, D1 = 864e5, VIEWS = [['strict', 'Sans tricher'], ['finale', 'Règle finale']], RES = {2: 'tp2', 1: 'tp1', d: 'tp1', o: 'time', s: 'stop'}, KEY = 'lt.btView';
  const K4 = ['tp2', 'tp1', 'time', 'stop'], COL = {tp2: C.up, tp1: '#7fcfc0', time: '#5c7bb8', stop: C.dn}, NAME = {tp2: 'Objectif 2', tp1: 'Objectif 1 seulement', time: 'Fin des 14 jours', stop: 'Stop'};
  let LT = null, box = null, on = false, rep = null, list = null, err = '', lerr = '', vw = 'strict', seq = 0;
  const notes = {}, opened = new Set(), shown = {};
  try { vw = localStorage.getItem(KEY) || 'strict'; } catch (e) { /* navigateur sans stockage */ }
  if (!VIEWS.some(x => x[0] === vw)) vw = 'strict';

  // ---------- calculs : r = résultat en nombre de fois le risque, donc le % du capital gagné ou perdu quand on risque 1 % ----------
  function trades(R, k) {
    const q = R && R.views && R.views[k] && R.views[k].trades; if (!q || !q.t || !q.t.length) return null;
    return q.t.map((h, i) => ({t: q.t0 + h * H1, end: q.t0 + (h + q.hours[i]) * H1, asset: R.assets[+q.asset[i]], side: q.side[i] === 'L' ? 'long' : 'short', res: RES[q.result[i]], hours: q.hours[i], r: q.r[i]})).sort((x, y) => x.end - y.end);
  }
  function measure(T, t0) {                                              // le capital, trade après trade : base 100, 1 % du capital du moment risqué à chaque fois
    let c = 100, top = 100, tTop = t0, run = 0; const m = {cap: [], fall: [], x: [], dd: 0, streak: 0, dry: 0, years: {}};
    T.forEach(t => {
      const was = c; c *= 1 + t.r / 100; const y = new Date(t.end).getUTCFullYear(), z = m.years[y] || (m.years[y] = {k: 1, n: 0, w: 0}); z.k *= c / was; z.n++; if (t.r > 0) z.w++;
      if (c > top) { m.dry = Math.max(m.dry, t.end - tTop); top = c; tTop = t.end; } else m.dry = Math.max(m.dry, t.end - tTop);
      run = t.r > 0 ? 0 : run + 1; m.streak = Math.max(m.streak, run); const f = (c / top - 1) * 100; if (f < m.dd) { m.dd = f; m.ddAt = t.end; }
      m.cap.push(c); m.fall.push(f); m.x.push(t.end);
    });
    m.total = c - 100; return m;
  }
  const mean = a => a.length ? a.reduce((s, v) => s + v, 0) / a.length : 0, sum = a => a.reduce((s, v) => s + v, 0);
  const grow = L => (L.reduce((c, t) => c * (1 + t.r / 100), 1) - 1) * 100;
  const COIN = {BTC: 'Bitcoin', ETH: 'Ethereum', SOL: 'Solana', ZEC: 'Zcash'}, LIST = new Intl.ListFormat('fr', {type: 'conjunction'});
  function hold(R, k) {                                                  // les mêmes cryptos achetées à parts égales au début de la période, et gardées
    const H = R.hold; if (!H) return null;
    const i0 = Math.max(0, Math.round((R.views[k].start - R.period.start) / D1 / (H.stepDays || 7)));
    const S = R.assets.map(a => H[a]).filter(a => a && a.length > i0 + 1).map(a => a.slice(i0).map(v => v / a[i0])); if (!S.length) return null;
    const n = Math.min(...S.map(a => a.length)); let top = 0, dd = 0, v = 1;
    for (let i = 0; i < n; i++) { v = mean(S.map(a => a[i])); top = Math.max(top, v); dd = Math.min(dd, v / top - 1); }
    return {total: (v - 1) * 100, dd: dd * 100};
  }
  const S = () => rep.views[vw], span = R => ({a: R.views[vw].start, b: R.views[vw].end}), months = ms => Math.round(ms / D1 / 30.4), strict = () => vw === 'strict';
  const yrs = p => new Date(p.a).getUTCFullYear() + ' à ' + new Date(p.b).getUTCFullYear();

  // ---------- la règle des idées ----------
  function verdict() {
    const c = rep.chance, z = rep.views.strict, f = rep.views.finale, b = z.control.beat * 100, w = c.win, st = strict() ? {ok: 'ok', mid: 'mid'}[rep.verdict.level] || 'no' : 'mid';
    const say = !strict() ? `${pc(f.all.win * 100)} de trades gagnants, mais ces années ont servi à la choisir. Compte plutôt sur ${pc(w)}.`
      : st === 'ok' ? `Oui : ${num(w)} trades gagnants sur 100 sur des années jamais vues, et mieux que le hasard.` : st === 'mid' ? 'Elle gagne un peu sur des années jamais vues. Pas assez nettement pour écarter la chance.' : 'Non : elle ne gagne pas sur les années jamais vues.';
    const L = s => s === 'long' ? 'achats' : 'ventes', exam = [['Gagne sur des années jamais vues', c.r > 0.05 ? 'ok' : c.r > 0 ? 'mid' : 'no', pct(c.r, 2), `Gain moyen par trade, frais compris, pour 1 % du capital risqué. La règle est réapprise au début de chaque année, seulement sur les années d'avant : elle ne connaît jamais l'année où elle est jugée.`],
      ['Fait mieux que le hasard', b >= 90 ? 'ok' : b >= 60 ? 'mid' : 'no', pc(b, b < 100 && b > 99 ? 1 : 0), `Part des tirages au hasard qu'elle dépasse : mêmes paires, même sens, même sortie, à des dates tirées au sort. Au hasard, ${num(c.luck)} trades sur 100 gagnent.`],
      ['Tient si on l\'apprend autrement', c.good / c.ways >= 0.9 ? 'ok' : c.good / c.ways >= 0.6 ? 'mid' : 'no', `${c.good} sur ${c.ways}`, `La règle a été apprise de ${c.ways} façons différentes. Nombre de façons où elle gagne. Les gagnants vont de ${c.lo} à ${c.hi} sur 100.`]];
    return V.card({title: 'La règle marche-t-elle ?', cls: {ok: 'tup', mid: 'tmid', no: 'tdn'}[st], right: V.state(st, strict() ? {ok: 'Validée', mid: 'À confirmer', no: 'Rejetée'}[st] : 'Chiffres flattés'), read: `<b>${say}</b>`,
      body: `<div class="exs">${exam.map(([n, k, v, h]) => `<div class="ex ${k}" data-help="${esc(h)}">${icon(k === 'ok' ? 'ok' : k === 'mid' ? 'warn' : 'cross', 20)}<span>${n}</span><b>${v}</b></div>`).join('')}</div>`,
      foot: `Moyenne de ${c.ways} façons d'apprendre la règle (${['long', 'short'].filter(k => c.sides[k]).map(k => `${L(k)} : <b>${pc(c.sides[k].win)}</b>`).join(', ')}).${strict() ? ' Les autres cartes montrent celle du milieu.' : ''}`});
  }
  function capital(T, m) {
    if (!T) return V.card({title: 'Ton capital, trade après trade', body: V.empty('Pas de courbe dans cette mesure', 'Pour la refaire, ouvre la dernière ligne de cette page.')});
    const p = span(rep), h = hold(rep, vw), X = [p.a, ...m.x], cap = [100, ...m.cap], fall = [0, ...m.fall], one = i => i ? T[i - 1] : null;
    const tip = i => { const t = one(i); return t ? V.tipRow(COL[t.res], `${t.asset} · ${t.side === 'long' ? 'achat' : 'vente'} · ${NAME[t.res].toLowerCase()}`, pct(t.r, 1)) : ''; };
    return V.card({title: 'Ton capital, trade après trade', help: 'Pour 100 au départ, en risquant 1 % du capital à chaque trade, frais et funding compris. En bas : de combien tu serais sous ton meilleur niveau.', right: '<span class="muted small hm">1 % risqué par trade, frais compris</span>',
      read: `<span class="big ${m.total >= 0 ? 'up' : 'dn'}">${pct(m.total, 0)}</span> en ${num((p.b - p.a) / D1 / 365.25, 1)} ans : <b>10 000 $</b> seraient devenus <b>${num(Math.round((100 + m.total) * 100 / 10) * 10)} $</b>.`,
      body: V.slot({h: 232, x: X, sync: 'bt', series: [{name: 'Capital', color: C.acc, y: cap, area: true, w: 2}], fmtY: v => num(v, 0), refs: [{y: 100, fit: true}], xAxis: false, mr: 46, tip}) +
        V.slot({h: 104, x: X, sync: 'bt', series: [{name: 'Sous le plus haut', color: C.dn, y: fall, area: true, areaOp: 0.02, end: false}], fmtY: v => pc(v, 0), zero: true, yMax: 0, top: 6, mr: 46, ends: false}),
      foot: `Pire chute : <b>${pc(m.dd, 0)}</b> (${day(m.ddAt, 'my')}).` + (h ? ` Garder du Bitcoin et du Solana aurait donné <b>${pct(h.total, 0)}</b>, avec une chute de <b>${pc(h.dd, 0)}</b>.` : '')});
  }
  function ends(T) {
    const r = S().results, n = S().all.n, cnt = {tp2: r.tp2 || 0, tp1: (r.tp1 || 0) + (r.tp1temps || 0), time: r.temps || 0, stop: r.stop || 0}, avg = T && Object.fromEntries(K4.map(k => [k, mean(T.filter(t => t.res === k).map(t => t.r))]));
    const help = {tp2: 'La moitié sort à 1 fois le risque, le reste à 2 fois.', tp1: 'La moitié est sortie à 1 fois le risque ; le reste sort à l\'entrée, ou au prix du moment le 14e jour.', time: 'Ni objectif ni stop en 14 jours : tout est fermé au prix du moment.', stop: 'Le prix touche le stop : perte d\'une fois le risque, plus les frais.'};
    return V.card({title: 'Comment les trades finissent', cls: 'spread tall', body: V.seg(K4.map(k => ({label: NAME[k], v: cnt[k], color: COL[k], txt: pc(cnt[k] / n * 100)})), {legend: false}) +
      (avg ? `<p class="rd lead">Ce que chaque fin rapporte, en moyenne :</p>` + V.hbars(K4.map(k => ({label: NAME[k], v: avg[k], color: COL[k], txt: pct(avg[k], 1), help: help[k]})), {div: true, cls: 'slim'}) : V.legend(K4.map(k => [COL[k], NAME[k]])))});
  }
  function balance(T) {
    if (!T) { const w = S().all.win * 100; return V.card({title: 'Gagnants et perdants', body: V.seg([{label: 'Gagnants', v: w, color: C.up, txt: pc(w)}, {label: 'Perdants', v: 100 - w, color: C.dn, txt: pc(100 - w)}])}); }
    const W = T.filter(t => t.r > 0).map(t => t.r), L = T.filter(t => t.r <= 0).map(t => t.r), w = W.length / T.length * 100, gw = mean(W), gl = Math.abs(mean(L)), mx = Math.max(gw, gl), pf = sum(W) / (Math.abs(sum(L)) || 1);
    const blk = (c, share, size, n, v) => `<div class="mb ${c}" style="width:${share.toFixed(1)}%"><i style="height:${(size / mx * 100).toFixed(1)}%"><b>${v}</b><small>par trade</small></i><span><b>${pc(share)}</b> ${n}</span></div>`;
    return V.card({title: 'Gains et pertes', help: 'Largeur : combien de fois. Hauteur : combien à chaque fois. La surface, c\'est donc l\'argent gagné (vert) ou perdu (rouge).',
      body: `<div class="mos">${blk('up', w, gw, 'gagnants', pct(gw, 1))}${blk('dn', 100 - w, gl, 'perdants', pct(-gl, 1))}</div>`,
      foot: `<b>${num(pf, 2)} $</b> gagné pour 1 $ perdu${pf >= 1 ? '' : ' : la surface rouge l\'emporte'}.`});
  }
  function luck() {
    const c = S().control, o = S().all.expR, A = c.all, p = c.beat * 100, why = 'Mêmes paires, même sens, même sortie, mais à des dates tirées au sort. Si la règle ne faisait pas mieux, elle ne servirait à rien.', st = V.state(p >= 90 ? 'ok' : p >= 60 ? 'mid' : 'no', `mieux que ${pc(p, p < 100 && p > 99 ? 1 : 0)}`);
    const lo = Math.min(...A, o), hi = Math.max(...A, o), n = 13, step = (hi - lo) / (n - 1) || 0.01, bin = v => Math.max(0, Math.min(n - 1, Math.round((v - lo) / step))), Y = Array(n).fill(0); A.forEach(v => { Y[bin(v)]++; });
    const mine = bin(o), k = Math.round(p / 100 * A.length);
    return V.card({title: 'Contre le hasard', help: why, right: st, read: `${A.length} tirages au sort : la règle en bat <b>${k}</b>. Au hasard, <b>${pc(c.win * 100)}</b> des trades gagnent ; avec la règle, <b>${pc(S().all.win * 100)}</b>.`,
      body: V.slot({type: 'bars', h: 172, x: Y.map((_, i) => lo + i * step), y: Y, name: 'Tirages', colorOf: (v, i) => i < mine ? '#5a6b8c' : '#36425a', axis: false, top: 22, fmtX: v => `Autour de ${pct(v, 2)} par trade`, vrefs: [{i: mine === n - 1 ? mine : mine + 0.5, label: `la règle ${pct(o, 2)}`, color: '#ffffff'}], xAxis: false}) +
        '<div class="ends"><span>perd plus</span><span>gain moyen par trade</span><span>gagne plus</span></div>'});
  }
  // V72 : l'utilisateur n'ouvre pas le terminal jour et nuit ; que reste-t-il d'une idée prise plus tard ?
  function late() {
    const s = S(), z = s.late || [], L = [{h: 0, keep: 1, win: strict() ? rep.chance.win / 100 : s.all.win}, ...z.filter(x => x.h >= 12)], lab = h => h ? h < 48 ? `${h} h après` : `${h / 24} jours après` : 'À l\'heure', q = L[L.length - 1];
    return V.card({title: 'Et si tu ouvres le terminal plus tard ?', cls: 'spread', help: 'Une idée née terminal éteint est reprise au démarrage si ni le stop ni l\'objectif 1 n\'ont été touchés et si le prix est resté proche. Barre : part de trades gagnants. Trait blanc : le hasard.',
      read: `Une idée s'use lentement : prise un jour plus tard, <b>${pc((L.find(x => x.h === 24) || q).win * 100)}</b> gagnent encore. Au-delà de 3 jours, le terminal ne te l'envoie plus.`,
      body: V.hbars(L.map(x => ({label: lab(x.h), sub: x.h ? `${pc(x.keep * 100)} encore prenables` : 'dès sa naissance', v: x.win * 100, txt: pc(x.win * 100), color: C.acc, mark: s.control.win * 100, markText: 'au hasard'})), {max: 100})});
  }
  function years(T, m) {
    if (!T) { const Y = Object.entries(S().years); return V.card({title: 'Année par année', body: V.slot({type: 'bars', h: 190, x: Y.map(y => y[0]), y: Y.map(y => y[1].n * y[1].expR), name: 'Résultat', fmtY: v => pct(v, 0), vals: true, axis: false})}); }
    const Y = Object.entries(m.years), good = Y.filter(y => y[1].k > 1).length;
    return V.card({title: 'Année par année', read: `<b>${good}</b> année${good > 1 ? 's' : ''} sur ${Y.length} dans le vert.`, body: V.slot({type: 'bars', h: 196, x: Y.map(y => y[0]), y: Y.map(y => (y[1].k - 1) * 100), name: 'Résultat', fmtY: v => pct(v, 0), vals: true, axis: false, top: 14,
      tip: i => V.tipRow(Y[i][1].k > 1 ? C.up : C.dn, 'Résultat', pct((Y[i][1].k - 1) * 100, 1)) + V.tipRow('#5a6b8c', 'Trades', num(Y[i][1].n)) + V.tipRow('#5a6b8c', 'Gagnants', pc(Y[i][1].w / Y[i][1].n * 100))})});
  }
  function who(T) {
    const s = S(), val = (L, st) => T ? grow(L) : st.n * st.expR, few = n => n < 10 ? ', trop peu pour juger' : '';
    const A = rep.assets.filter(a => s.byAsset[a]).map(a => ({label: a, v: val((T || []).filter(t => t.asset === a), s.byAsset[a]), n: s.byAsset[a].n, w: s.byAsset[a].win}));
    const D = [['Achats', 'long'], ['Ventes', 'short']].filter(x => s.bySide[x[1]]).map(([n, k]) => ({label: n, v: val((T || []).filter(t => t.side === k), s.bySide[k]), n: s.bySide[k].n, w: s.bySide[k].win})), row = x => ({label: x.label, sub: `${pc(x.w * 100)} sur ${num(x.n)} trades${few(x.n)}`, v: x.v, txt: pct(x.v, 0)});
    const mx = Math.max(...A.concat(D).map(x => Math.abs(x.v))), up = D.find(x => x.label === 'Achats'), dn = D.find(x => x.label === 'Ventes');
    return V.card({title: 'D\'où vient le résultat', read: up && dn ? `Les achats gagnent <b>${pc(up.w * 100)}</b> du temps, les ventes <b>${pc(dn.w * 100)}</b>.` : '', body: V.hbars(A.map(row), {div: true, max: mx}) + '<hr class="hrl">' + V.hbars(D.map(row), {div: true, max: mx}),
      foot: Object.entries(rep.chance.alone || {}).filter(([, x]) => x.r <= 0).map(([a, x]) => `<b>${esc(a)}</b> : la règle a été essayée et elle y perd (${pc(x.win)} de gagnants sur ${num(x.n)} trades). Aucune idée n'est envoyée dessus.`).join(' ')});
  }
  function expect(T, m) {
    const s = S(), h = s.avgHours, long = v => v >= 48 ? `${num(v / 24, v < 240 ? 1 : 0)} jours` : `${num(v, 0)} h`;
    const st = [V.stat({label: 'Idées par mois', value: num(s.perMonth, 1), sub: `${rep.rules.monthMax} au plus`}), V.stat({label: 'Durée d\'un trade', value: long(h), sub: '14 jours au plus'})];
    if (T) st.push(V.stat({label: 'Pire série', value: `${m.streak} pertes`, sub: 'd\'affilée'}), V.stat({label: 'Plus longue attente', value: `${months(m.dry)} mois`, sub: 'sans nouveau record'}));
    return V.card({title: 'À quoi t\'attendre', read: T ? 'Même une bonne règle passe par là. Risque peu à chaque fois.' : '', body: `<div class="sts two">${st.join('')}</div>`});
  }
  function last(T) {
    const L = (T || []).slice(-60), w = L.filter(t => t.r > 0).length;
    return V.card({title: `Les ${L.length} derniers trades`, right: `<span class="muted small">${w} gagnants, ${L.length - w} perdants</span>`,
      body: V.slot({type: 'bars', h: 178, x: L.map(t => t.end), y: L.map(t => t.r), name: 'Résultat', colorOf: (v, i) => COL[L[i].res], fmtY: v => pct(v, 0), time: true, fmtX: (v, i) => `${L[i].asset} · ${L[i].side === 'long' ? 'achat' : 'vente'} · ${day(L[i].t, 'dmy')}`,
        tip: i => V.tipRow(COL[L[i].res], NAME[L[i].res], pct(L[i].r, 1)) + V.tipRow('#5a6b8c', 'Durée', L[i].hours >= 48 ? `${num(L[i].hours / 24, 0)} jours` : `${num(L[i].hours, 0)} h`)}) + V.legend(K4.map(k => [COL[k], NAME[k]]))});
  }
  function fees() {
    const c = S().costs, K = [['Sans frais', 'sans frais'], ['Frais réels', 'frais normaux'], ['Frais doublés', 'frais doublés']].filter(k => c[k[1]]), d = c['frais doublés'], a = c['sans frais'], b = c['frais normaux'];
    return V.card({title: 'Le poids des frais', cls: 'spread', help: 'Commission, glissement du prix et financement, en % du capital par trade, pour 1 % risqué.', read: d && d.expR > 0 ? 'Même doublés, elle reste gagnante.' : b && b.expR > 0 ? 'Gagnante, mais des frais doublés l\'effacent.' : a && a.expR > 0 ? 'Ce sont les frais qui la font perdre.' : 'Perdante, même sans frais.',
      body: V.hbars(K.map(([n, k], i) => ({label: n, v: c[k].expR, txt: pct(c[k].expR, 2), color: c[k].expR >= 0 ? (i === 1 ? C.up : '#2b7f75') : (i === 1 ? C.dn : '#94404f')})), {div: true}), foot: 'Gain moyen par trade.'});
  }

  // ---------- tout ce qui a été testé d'autre ----------
  const STUDY = {piege: ['Qui est piégé ?', 'Quand un côté du marché à levier perd presque partout et qu\'il est plus nombreux que d\'habitude, il devra fermer, et pousserait le prix contre lui.'],
    vwap: ['De quel côté des VWAP', 'Au-dessus d\'une VWAP, le prix monterait plus qu\'en dessous. C\'est cette mesure qui donne les étoiles du graphique : l\'âge de la ligne compte plus que son nom.'],
    div: ['Divergences en journalier', 'Le prix casse un sommet ou un creux : suivre ceux qui apportent de l\'argent neuf, avec un objectif lointain. C\'était la règle des idées jusqu\'à la V71.'],
    flow: ['Niveaux et flux, en 4 heures', 'Suivre les acheteurs ou les vendeurs quand le prix touche une poche de liquidation ou un VWAP et que l\'intérêt ouvert monte.'],
    tpo: ['Profil de marché (TPO)', 'Un sommet ou un creux de séance sans mèche serait « inachevé » : le prix reviendrait le dépasser.'],
    squeeze: ['Volume anormal et squeeze', 'Un volume, un flux ou un intérêt ouvert anormal annoncerait un mouvement violent.'],
    pockets: ['Poches de liquidation', 'Les zones où beaucoup de positions seraient liquidées attireraient le prix comme un aimant.'],
    strategy: ['Clôture face au VWAP', 'Suivre le prix quand une bougie clôture au-dessus ou en dessous du VWAP de la semaine ou du mois. Ici, la meilleure variante sur 252.'],
    backtest: ['Anciennes idées du terminal', 'Entrer sur un niveau fort, dans le sens de la tendance de fond : la règle d\'avant les divergences.'],
    avwap: ['VWAP ancré sur un mouvement', 'Suivre le prix quand il clôture d\'un côté du VWAP ancré au dernier grand sommet ou creux. Ici, la meilleure variante sur 156.'],
    indicators: ['25 indicateurs connus', 'Momentum, moyennes mobiles, stablecoins, mineurs… annonceraient la suite du bitcoin.'],
    rotation: ['Rotation du capital', 'L\'argent qui passe du bitcoin à l\'or ou aux altcoins annoncerait la suite.'],
    absorption: ['Absorptions', 'De gros ordres encaissés tout en bas (ou tout en haut) d\'une bougie annonceraient que le prix repart dans l\'autre sens.']};
  const RANK = {ok: 0, mid: 1, no: 2}, WORD = {ok: 'Utile', mid: 'À confirmer', no: 'Rejeté'};
  const lab = r => r.label !== 'ALL' ? r.label : r.kind === 'piege' ? '31 cryptos' : r.kind === 'vwap' ? 'BTC et 31 cryptos' : 'BTC, SOL, ETH';
  function merged() {                                                    // une ligne par étude : le meilleur état de ses cryptos, chacune avec sa pastille
    const by = {}; (list || []).forEach(r => { if (STUDY[r.kind] && r.badge) (by[r.kind] || (by[r.kind] = [])).push(r); });
    return Object.entries(by).map(([k, L]) => { const S2 = [...L].sort((a, b) => RANK[a.badge.state] - RANK[b.badge.state]), top = S2[0].badge, split = L.some(r => r.badge.state !== top.state); return {k, L, state: split && top.state === 'ok' ? 'mid' : top.state, short: split && top.state === 'ok' ? `Marche sur ${S2.filter(r => r.badge.state === 'ok').map(lab).join(' et ')} seulement.` : top.short}; })
      .sort((a, b) => RANK[a.state] - RANK[b.state]);
  }
  function others() {
    if (!list) return V.card({title: 'Les autres pistes testées', body: V.load()});
    const M = merged(); if (!M.length) return V.card({title: 'Les autres pistes testées', body: V.empty('Aucune autre étude à montrer', lerr)});
    const n = k => M.filter(x => x.state === k).length, P = [['ok', '#14b39c', 'Utiles'], ['mid', '#d28e05', 'À confirmer'], ['no', '#4a5468', 'Rejetées']];
    return V.card({title: 'Les autres pistes testées', cls: 'stu', right: `<span class="muted small hm">${M.length} idées, sur de vraies données</span>`, read: 'La plupart des idées connues ne battent pas le hasard. Autant le savoir avant de risquer son argent.',
      body: V.seg(P.map(([k, c, l]) => ({label: l, v: n(k), color: c, txt: num(n(k))}))) + `<div class="stl">${M.map(x => `<details class="stx" data-stu="${x.k}"${opened.has(x.k) ? ' open' : ''}><summary>${V.state(x.state, WORD[x.state])}<div><b>${esc(STUDY[x.k][0])}</b><p>${esc(x.short)}</p></div><span class="stc">${x.L.map(r => `<i class="${r.badge.state}" title="${esc(lab(r))} : ${esc(r.badge.short)}">${esc(lab(r))}</i>`).join('')}</span>${icon('right', 16)}</summary><div class="std">${detail(x)}</div></details>`).join('')}</div>`});
  }
  function figure(r) {                                                   // un petit dessin par étude : gain moyen, comparaison à la normale, ou nombre de mesures qui battent le hasard
    const g = r.figure; if (!g) return '';
    if (g.form === 'gain') return V.hbars(g.rows.map(([l, v, n]) => ({label: l, sub: `${num(n)} trades`, v, txt: pct(v, 2)})), {div: true, max: Math.max(0.1, ...g.rows.map(q => Math.abs(q[1])))});
    if (g.form === 'move') return V.hbars(g.rows.map(([l, v, n]) => ({label: l, sub: `${num(n)} moments`, v, txt: pct(v, 1)})).concat({label: 'D\'habitude', v: g.base, txt: pct(g.base, 1), color: '#4a5468'}), {div: true});
    if (g.form === 'side') {                                              // V72 : l'écart entre au-dessus et en dessous, selon l'âge de la VWAP
      const mx = Math.max(...g.rows.flatMap(q => [Math.abs(q[1]), Math.abs(q[2])]));
      return [['Bitcoin', 1, C.acc], ['31 cryptos', 2, C.mut]].map(([n, i, c]) => `<h5>${n}</h5>` + V.hbars(g.rows.map(q => ({label: q[0], v: q[i], txt: num(q[i], 1), color: c})), {div: true, max: mx})).join('') + `<p class="muted">Écart entre au-dessus et en dessous, en points, sur les ${g.days} jours suivants, selon l'âge de la VWAP.</p>`;
    }
    if (g.form === 'dots') return `<div class="dts" role="img" aria-label="${g.k} sur ${g.n}">${Array.from({length: g.n}, (_, i) => `<i class="${i < g.k ? 'on' : ''}"></i>`).join('')}</div><p>${g.k ? `<b>${g.k}</b> ${esc(g.what)} sur ${g.n} ${g.k > 1 ? 'battent' : 'bat'}` : `Sur ${g.n} ${esc(g.what)}, <b>aucun${g.what === 'mesures' ? 'e' : ''}</b> ne bat`} le hasard.</p>`;
    return g.rows.map(([l, a, b]) => V.hbars([{label: l, v: a, color: C.acc, txt: pc(a, a % 1 ? 1 : 0)}, {label: `Pour ${/^(avec|après)/.test(g.ref) ? 'comparer, ' + g.ref : g.ref}`, v: b, color: '#4a5468', txt: pc(b, b % 1 ? 1 : 0)}], {max: 100, cls: 'slim'})).join('');
  }
  function detail(x) {
    const N = notes[x.k], idea = `<p class="idea"><b>L'idée :</b> ${esc(STUDY[x.k][1])}</p>`; if (!N) return idea + (opened.has(x.k) ? V.load('Lecture de l\'étude…') : '');
    const gain = N.some(r => r.figure && r.figure.form === 'gain');
    return idea + `<div class="stg">${N.map(r => r.err ? `<div><h4>${esc(lab(r))}</h4><p>${esc(r.err)}</p></div>` : `<div><h4>${esc(lab(r))} <small>${day(r.period.start, 'my')} à ${day(r.period.end, 'my')}</small></h4>${figure(r)}${r.badge.short === x.short ? '' : `<p>${esc(r.badge.short)}</p>`}</div>`).join('')}</div>${gain ? '<p class="muted">Gain moyen par trade, frais compris, pour 1 % du capital risqué.</p>' : ''}`;
  }
  async function open(k) {
    if (notes[k]) return; const L = (list || []).filter(r => r.kind === k);
    notes[k] = await Promise.all(L.map(r => LT.api(`/api/backtest?brief=1&kind=${encodeURIComponent(k)}&label=${encodeURIComponent(r.label)}`).catch(e => ({label: r.label, err: e.message}))));
    put('others', others, true);
  }
  const redo = () => {
    const own = (list || []).find(r => r.kind === 'swing'), u = rep.rules;
    return V.more('D\'où viennent ces chiffres, et comment les refaire', `<p>${esc(rep.source)}. ${num(rep.coins)} cryptos lues, ${num(rep.signals)} signaux, trades sur ${LIST.format(rep.assets.map(a => COIN[a] || a))}. Stop à ${num(u.stopAtr, 1)} fois l'amplitude d'une journée, moitié sortie à ${num(u.tp1, 0)} fois le risque, le reste à ${num(u.tp2, 0)} fois. ` +
      `Commission de ${pc(u.fee * 100, 2)} à l'entrée et à la sortie, glissement du prix et funding compris. Dans une même heure, le stop compte avant l'objectif. Mesure du ${day(rep.computedAt, 'dmy')}${own && own.own ? ', faite sur ce PC' : ', livrée avec le terminal'}.</p>` +
      `<p>Pour la refaire sur ton PC, dans le dossier du terminal :</p><pre>python tools/mesure_swing.py --telecharge\npython tools/mesure_swing.py</pre><p class="muted">Un résultat passé ne garantit rien pour la suite.</p>`);
  };

  // ---------- la page ----------
  function put(k, fn, force) {
    const el = box.querySelector(`[data-k="${k}"]`); if (!el) return;
    let h; try { h = fn(); } catch (e) { h = V.card({title: 'Bloc indisponible', body: V.empty('Ce bloc n\'a pas pu s\'afficher', e.message)}); if (window.console) console.error('backtest', k, e); }
    if (!force && shown[k] === h) return; shown[k] = h; V.swap(el, h, force);
  }
  const head = () => `<div class="ph"><h1>Backtest</h1><span class="s">La règle des idées, rejouée sur de vrais prix${rep ? ' de ' + yrs(span(rep)) : ''}</span><div class="rt">${V.pick('Lecture', VIEWS, vw, 'view')}</div></div>` +
    (rep ? `<p class="btn1">${strict() ? '<b>Sans tricher :</b> la règle est réapprise au début de chaque année sur les années d\'avant seulement, puis jugée sur l\'année qui suit. C\'est à ça qu\'il faut t\'attendre.'
      : '<b>Règle finale :</b> celle du terminal, rejouée sur toutes les années. Elle a été choisie en les connaissant : ces chiffres sont flattés.'}</p>` : '');
  function render(force) {
    if (!box) return;
    if (!box.querySelector('[data-k]')) { box.innerHTML = '<div data-k="head"></div><div data-k="body"></div><div data-k="others" class="btm"></div><div data-k="redo"></div>'; Object.keys(shown).forEach(k => delete shown[k]); }
    put('head', head, force);
    if (!rep) put('body', () => err ? V.card({title: 'Mesure indisponible', body: V.empty('Le rapport n\'a pas pu être lu', err)}) : V.load('Lecture de la mesure…'), true);
    else if (!rep.views || !rep.views[vw]) put('body', () => V.card({title: 'Pas mesurée', body: V.empty('Cette lecture n\'est pas dans le rapport')}), true);
    else {
      const T = trades(rep, vw), m = T && measure(T, span(rep).a), safe = (fn, ...a) => { try { return fn(...a); } catch (e) { if (window.console) console.error('backtest', e); return V.card({title: 'Bloc indisponible', body: V.empty('Ce bloc n\'a pas pu s\'afficher', e.message)}); } };
      put('body', () => `<div class="gr"><div class="c4">${safe(verdict, T, m)}</div><div class="c8">${safe(capital, T, m)}</div><div class="c4">${safe(ends, T)}</div><div class="c4">${safe(balance, T)}</div><div class="c4">${safe(luck)}</div>` +
        `<div class="c4">${safe(late)}</div><div class="c4">${safe(years, T, m)}</div><div class="c4">${safe(who, T)}</div><div class="c4">${safe(expect, T, m)}</div><div class="c4">${safe(last, T)}</div><div class="c4">${safe(fees)}</div></div>`, force);
    }
    put('others', others, force); put('redo', () => rep ? redo() : '', force);
  }
  async function load() {
    const id = ++seq;
    const [r, l] = await Promise.all(['/api/backtest?label=ALL&kind=swing', '/api/backtest'].map(u => LT.api(u).then(v => ({v}), e => ({e: e.message}))));      // l'un peut manquer sans bloquer l'autre
    if (id !== seq) return;
    if (r.v) { rep = r.v; err = ''; } else err = r.e; list = l.v ? l.v.reports || [] : list || []; lerr = l.e || '';
    render(true);
  }
  function init(lt, el) {
    LT = lt; box = el; if (!box) return;
    box.addEventListener('click', e => { const b = e.target.closest('[data-view]'); if (b && VIEWS.some(x => x[0] === b.dataset.view)) { vw = b.dataset.view; try { localStorage.setItem(KEY, vw); } catch (x) { /* rien */ } render(true); } });
    box.addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.stu; if (!k) return; if (e.target.open) { if (!opened.has(k)) { opened.add(k); if (!notes[k]) { e.target.querySelector('.std').innerHTML = detail(merged().find(x => x.k === k)); open(k); } } } else opened.delete(k); }, true);
  }
  function show(sub) { on = true; if (sub && VIEWS.some(x => x[0] === sub)) vw = sub; render(true); if (!rep || !list || lerr) load(); }
  const hide = () => { on = false; };
  return {init, show, hide, _: {trades, measure, hold, merged, set: o => { if ('rep' in o) rep = o.rep; if ('list' in o) list = o.list; if ('view' in o) vw = o.view; }, part: k => ({verdict, capital, ends, balance, luck, late, years, who, expect, last, fees, others, redo, head, figure}[k])}};
})();
