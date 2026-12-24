// Page « Quant » (V69) : trois questions, toujours dans le même ordre.
//   1. Qui achète, qui vend ?    pression du marché, prix et achats nets, qui fait bouger le prix, carnet d'ordres
//   2. Où est le levier ?        positions ouvertes, funding et foule, qui ouvre et qui ferme, liquidations, positions menacées
//   3. Que font les gros ?       ETF, gros ordres au marché, options, puis (replié) détenteurs, gros ordres d'options, bourse par bourse
// Une seule période pour tous les graphiques (24 h, 7 jours, 30 jours). Les séries viennent de /api/indicators (historique), l'instant présent
// de /api/quant (moteur exact, il ne tourne que tant que cette page est ouverte), de /api/etf, de /api/gex et de /api/cexflow (V44 : gros
// ordres et liquidations du Bitcoin bourse par bourse, venus de l'ancien onglet Gamma).
var QUANTV = (() => {                                                    // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, usd, day, until, ago, icon, help, tiltPos, tiltWord} = V;
  const WIN = {
    d: {l: '24 h', say: 'sur 24 heures', tf: '15m', per: 9e5, n: 96, g: 4, k: 16, bar: 'par heure', pt: 'un point = 4 heures'},
    w: {l: '7 jours', say: 'sur 7 jours', tf: '1h', per: 36e5, n: 168, g: 6, k: 24, bar: 'par tranche de 6 heures', pt: 'un point = 1 jour'},
    m: {l: '30 jours', say: 'sur 30 jours', tf: '1h', per: 36e5, n: 720, g: 24, k: 120, bar: 'par jour', pt: 'un point = 5 jours'}};
  const KEY = 'lt.quantWin';
  let LT = null, box = null, on = false, win = 'd', q = null, etf = null, gex = null, cex = null, opts = null, err = {}, tm = {};
  const ind = {}, sig = {}, KEEP = ['open', 'exl', 'wex', 'fund'];                                              // ind : 'BTCUSDT|1h' → séries du serveur
  try { win = WIN[localStorage.getItem(KEY)] ? localStorage.getItem(KEY) : 'd'; } catch (e) { win = 'd'; }
  const sym = () => LT.st.symbol, base = s => String(s || '').replace('USDT', ''), isBtc = () => sym() === 'BTCUSDT', fp = v => LT.fmtP(v);
  const live = () => (q && q.symbol === sym() ? q : null), lev = () => (q && q._sym === sym() && q.lever && !q.lever.error ? q.lever : null);
  const tone = (v, z = 0) => !ok(v) || Math.abs(v) <= z ? '' : v > 0 ? 'up' : 'dn', clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const sum = a => a.reduce((s, v) => s + (ok(v) ? v : 0), 0), wait = t => V.card({title: t, body: V.load()});

  // ---------- séries ----------
  function cut(w) {                                                      // la période choisie, dans la série déjà reçue
    const d = ind[sym() + '|' + w.tf]; if (!d || !d.ready) return null;
    const s = a => (a || []).slice(-w.n), b = a => { const v = (a || [])[(a || []).length - w.n - 1]; return ok(v) ? v : null; };      // b : juste avant la période (V70)
    return {x: s(d.times).map(t => t * 1000), px: s(d.close), perp: s(d.deltaUsd), spot: d.spotOk ? s(d.spotDeltaUsd) : null, oi: s(d.oi).map(c => (c ? c[3] : null)), px0: b(d.close), oi0: b((d.oi || []).map(c => (c ? c[3] : null))), fund: s(d.funding), ll: d.liqOk ? s(d.liqLong) : null, ls: d.liqOk ? s(d.liqShort) : null, d};
  }
  const cum = a => { let t = 0; return a.map(v => (t += ok(v) ? v : 0)); };
  function pack(x, step, cols) {                                         // regroupe des bougies par tranches calées sur l'horloge
    const X = [], out = cols.map(() => []); let key = null;
    x.forEach((t, i) => { const k = Math.floor(t / step) * step; if (k !== key) { key = k; X.push(k); out.forEach(o => o.push(null)); } cols.forEach((c, j) => { const v = c[i]; if (ok(v)) out[j][X.length - 1] = (out[j][X.length - 1] || 0) + v; }); });
    return {x: X, cols: out};
  }
  // force d'un achat net, de −100 à +100 : son signe, et la part des périodes de l'historique où il se passait moins de choses. C'est ce qui
  // rend comparables deux paires, ou le comptant et les perpétuels.
  function force(h, v) { const a = h.filter(ok), z = Math.abs(v); return a.length < 100 || !ok(v) ? null : Math.sign(v) * a.filter(x => Math.abs(x) < z).length / a.length * 100; }
  function roll(a, k) { const out = []; let s = 0; a.forEach((v, i) => { s += ok(v) ? v : 0; if (i >= k) s -= ok(a[i - k]) ? a[i - k] : 0; if (i >= k - 1) out.push(s); }); return out; }

  // ---------- 1. qui achète, qui vend ----------
  function press() {                                                     // pression : comptant, perpétuels, carnet, chacun de −100 (vendeurs) à +100 (acheteurs)
    const d = ind[sym() + '|1h'], b = live() && live().book, P = [], H = [];
    if (!d || !d.ready) return null;
    const one = (label, sub, a) => { const r = roll(a.slice(-724), 4), v = r[r.length - 1], k = force(r, v); if (k == null) return;
      P.push({label, sub, v: k, txt: usd(v, true), help: `${label} : ${v >= 0 ? 'achats' : 'ventes'} nets plus forts que ${pc(Math.abs(k))} des périodes de 4 heures du dernier mois.`}); H.push(r.slice(-48).map(z => force(r, z))); };
    if (d.spotOk) one('Comptant', 'argent réel', d.spotDeltaUsd);
    one('Perpétuels', 'levier', d.deltaUsd);
    const o = b && b.obi && b.obi['0.005'];
    if (ok(o)) P.push({label: 'Carnet', sub: 'ordres en attente', v: clamp(o / 0.4 * 100, -100, 100), txt: pc((1 + o) * 50) + ' achat', help: `À moins de 0,5 % du prix, ${pc((1 + o) * 50)} des ordres en attente sont des achats.`});
    return P.length ? {P, v: sum(P.map(p => p.v)) / P.length, x: d.times.slice(-48).map(t => t * 1000), h: H.length ? H[0].map((_, i) => sum(H.map(a => a[i])) / H.length) : null} : null;
  }
  const word = v => (Math.abs(v) < 20 ? 'Équilibre' : (Math.abs(v) >= 55 ? 'Nettement ' : 'Plutôt ') + (v > 0 ? 'acheteur' : 'vendeur')).replace(/^\w/, c => c.toUpperCase());
  function sayFlow(P) {
    const s = P.find(p => p.label === 'Comptant'), l = P.find(p => p.label === 'Perpétuels'), z = p => (!p ? 0 : p.v >= 30 ? 1 : p.v <= -30 ? -1 : 0), a = z(s), b = z(l);
    if (!s) return b > 0 ? 'Le levier achète.' : b < 0 ? 'Le levier vend.' : 'Personne ne prend la main.';
    if (a && a === b) return a > 0 ? 'Argent réel et levier achètent ensemble.' : 'Argent réel et levier vendent ensemble.';
    if (a && b) return a > 0 ? 'L\'argent réel achète, le levier vend.' : 'L\'argent réel vend, le levier achète : mouvement plus fragile.';
    if (a) return a > 0 ? 'L\'argent réel achète, le levier ne suit pas encore.' : 'L\'argent réel vend, le levier ne suit pas encore.';
    if (b) return b > 0 ? 'Seul le levier achète, l\'argent réel ne suit pas.' : 'Seul le levier vend, l\'argent réel ne suit pas.';
    return 'Achats et ventes s\'équilibrent.';
  }
  function pressCard() {
    const p = press(); if (!p) return wait('Pression du marché');
    return V.card({title: 'Pression du marché', cls: p.v >= 20 ? 'tup' : p.v <= -20 ? 'tdn' : 'tmid', right: '<span class="muted small">4 dernières heures</span>',
      help: 'Moyenne de trois mesures, de −100 (vendeurs) à +100 (acheteurs). Comptant et perpétuels : achats moins ventes au prix du marché, rapportés à ce qui se passe d\'habitude sur 4 heures. Carnet : ordres en attente à moins de 0,5 % du prix.',
      body: V.gauge(p.v, {word: word(p.v)}) + `<div class="hero ${tone(p.v, 19.9)}">${word(p.v)}</div><p class="rd ctr">${sayFlow(p.P)}</p>` + V.hbars(p.P, {div: true, max: 100}) +
        (p.h ? `<div class="qh">Comptant et perpétuels, 48 dernières heures</div>` + V.slot({h: 118, x: p.x, series: [{name: 'Pression', color: C.acc, y: p.h, split: true}], zero: true, yMin: -100, yMax: 100, ends: false, fmtY: v => sgn(v), aria: 'Pression sur 48 heures'}) : ''),
      foot: 'Une photo du moment, pas une prévision.'});
  }
  function kpis() {
    const L = lev(), o = L && L.oi, S = L && L.stops, A = etfOf(), out = [], w7 = A && A.windows.find(x => x.k === 'w'), rk = o && o.rank30;
    out.push(o ? V.stat({label: 'Levier en place', value: rk == null ? usd(o.usd) : rk >= 80 ? 'Élevé' : rk <= 20 ? 'Bas' : 'Normal', tone: rk >= 80 ? 'amb' : '', sub: rk == null ? 'positions ouvertes' : `plus haut que ${pc(rk)} du mois`,
      help: 'Total des positions à levier ouvertes sur Binance, comparé aux 30 derniers jours. Élevé : un choc de prix fait sauter plus de monde.'}) : V.stat({label: 'Levier en place', value: '–', sub: 'lecture…'}));
    const T = S ? S.longs.top.concat(S.shorts.top).filter(t => Math.abs(t.dist) < 0.06).sort((a, b) => b.usd - a.usd)[0] : null;
    out.push(T ? V.stat({label: 'Zone la plus chargée', value: fp(T.price), sub: `à ${pct(T.dist * 100)} · ${usd(T.usd)} ${T.dist < 0 ? 'd\'acheteurs' : 'de vendeurs'}`, help: 'Prix où le plus de positions à levier seraient fermées de force (estimation, à moins de 6 % du prix).'}) : V.stat({label: 'Zone la plus chargée', value: '–', sub: S ? 'rien de gros à moins de 6 %' : 'lecture…'}));
    out.push(w7 ? V.stat({label: `ETF ${A.asset}, 7 jours`, value: usd(w7.usd, true), tone: tone(w7.usd), sub: w7.usd > 0 ? 'les fonds achètent' : w7.usd < 0 ? 'les fonds vendent' : 'à l\'équilibre', help: 'Entrées moins sorties des ETF américains au comptant sur 7 jours.'}) : V.stat({label: 'ETF, 7 jours', value: '–', sub: etf && etf.ok === false ? 'pas de données ici' : 'lecture…'}));
    return `<div class="sts qk">${out.join('')}</div>`;
  }
  function flowCard() {
    const w = WIN[win], s = cut(w); if (!s) return wait('Prix et achats nets');
    const a = s.spot ? cum(s.spot) : null, b = cum(s.perp), p0 = s.px0 || s.px.find(ok), p1 = s.px[s.px.length - 1], day = win === 'd', mv = day ? LT.change24(sym()) : p0 ? (p1 / p0 - 1) * 100 : null, last = v => (v ? v[v.length - 1] : null);
    const T = [], add = (n, v) => { if (ok(v)) T.push(`${n} <b class="${tone(v)}">${usd(v, true)}</b>`); };
    add('argent réel', last(a)); add('levier', last(b));
    return V.card({title: 'Prix et achats nets', right: `<span class="tg ${tone(mv)}"${day ? ' data-c24' : ''}>${pct(mv)}</span>`, read: `Achats moins ventes ${w.say} : ${T.join(', ')}.`,
      help: 'En bas : achats moins ventes au prix du marché, cumulés depuis le début de la période. Une hausse portée par l\'argent réel (comptant) tient mieux qu\'une hausse portée par le seul levier.',
      body: V.slot({h: 168, x: s.x, series: [{name: 'Prix', color: C.line, y: s.px, area: true, areaOp: 0.14}], fmtY: fp, sync: 'quant', xAxis: false, mr: 76, aria: 'Prix'}) +
        V.legend([[C.spot, 'Comptant (argent réel)'], [C.perp, 'Perpétuels (levier)']].slice(a ? 0 : 1)) +
        V.slot({h: 176, x: s.x, series: [a && {name: 'Comptant', color: C.spot, y: a}, {name: 'Perpétuels', color: C.perp, y: b}].filter(Boolean), zero: true, fmtY: v => usd(v), fmtTip: v => usd(v, true), sync: 'quant', mr: 76, aria: 'Achats nets cumulés'})});
  }
  // V70 : la variation sur 24 h suit celle de la barre du haut, sans attendre que la carte se redessine
  function prices() {
    const e = on && win === 'd' && box.querySelector('[data-c24]'), v = e ? LT.change24(sym()) : null; if (!ok(v)) return;
    e.textContent = pct(v); e.className = 'tg ' + tone(v);
  }
  const offWhy = () => (q && q.ok === false ? V.empty('Mesuré seulement en direct', q.why || '') : V.load(q && q.warming ? 'Le moteur démarre, compte 30 secondes…' : 'Lecture…'));
  const WHO = {spot: 'l\'argent réel', perp: 'le levier', both: 'les deux'}, SAY = {spot1: 'De l\'argent réel achète : le mouvement est plus solide.', 'spot-1': 'De l\'argent réel vend : la pression est de fond, pas seulement du levier.', perp1: 'Le levier tire le prix : plus fragile tant que l\'argent réel ne suit pas.',
    'perp-1': 'Le levier pousse à la baisse : si l\'argent réel ne suit pas, les vendeurs devront racheter.', both1: 'Argent réel et levier achètent ensemble : le mouvement est solide.', 'both-1': 'Argent réel et levier vendent ensemble : la pression est forte.'};
  const drive = R => (R.driver === 'none' || !WHO[R.driver] ? '' : R.dir ? `${R.dir > 0 ? 'Hausse portée' : 'Baisse portée'} par ${WHO[R.driver]}` : `Prix stable, ${R.driver === 'both' ? 'les deux s\'équilibrent' : WHO[R.driver] + ' domine'}`);
  function moversCard() {
    const D = live() && live().drivers, W = D && D.windows, t = 'Qui fait bouger le prix ?';
    if (!W) return V.card({title: t, body: D && D.error ? V.empty('Pas encore mesuré', D.error) : offWhy()});
    const rows = [['15m', '15 min'], ['1h', '1 heure'], ['4h', '4 heures']].map(([k, l]) => {
      const x = W[k] || {}, R = x.read || {}, L = x.lead, yes = L && ok(L.spot) && L.r2 >= 0.08;
      return `<div class="qm"><span class="muted">${l}</span><div>${yes ? V.seg([{label: 'Comptant', v: L.spot, color: C.spot}, {label: 'Perpétuels', v: L.perp, color: C.perp}], {legend: false}) : `<div class="sg no"><i>${L ? 'les achats et ventes n\'expliquent pas le prix' : 'mesure en cours'}</i></div>`}</div><b class="${tone(R.driver === 'none' ? 0 : R.dir)}">${esc(yes ? drive(R) : ok(x.move) ? pct(x.move * 100, 2) : '')}</b></div>`; }).join('');
    const R1 = (W['1h'] && W['1h'].read) || {};
    return V.card({title: t, help: 'Minute par minute, on compare le prix aux achats nets du comptant et à ceux des perpétuels : la part de chacun est la part du mouvement qu\'il explique. Toutes les grandes bourses sont additionnées.',
      read: SAY[R1.driver + R1.dir] ? 'Dernière heure : ' + SAY[R1.driver + R1.dir].replace(/^./, c => c.toLowerCase()) : 'Part du mouvement expliquée par l\'argent réel et par le levier.', body: `<div class="qms">${rows}</div>` + V.legend([[C.spot, 'Comptant (argent réel)'], [C.perp, 'Perpétuels (levier)']])});
  }
  function bookCard() {
    const b = live() && live().book, t = 'Carnet d\'ordres';
    if (!b || !b.depth) return V.card({title: t, body: b && b.error ? V.empty('Carnet pas encore lu', b.error) : offWhy()});
    const R = [['0.001', '0,1 %'], ['0.005', '0,5 %'], ['0.01', '1 %']].filter(([k]) => b.depth[k]).map(([k, l]) => ({label: 'à ' + l, a: b.depth[k].bid, b: b.depth[k].ask, ta: usd(b.depth[k].bid), tb: usd(b.depth[k].ask)}));
    const m = R[1] || R[0], sh = m ? m.a / (m.a + m.b) * 100 : null, W = b.walls || {}, wl = ['bid', 'ask'].map(k => (W[k] || [])[0] && {...W[k][0], k}).filter(Boolean);
    return V.card({title: t, help: 'Ordres d\'achat et de vente posés autour du prix sur Binance, pas encore exécutés. Ils peuvent être retirés à tout moment.',
      read: ok(sh) ? (Math.abs(sh - 50) < 4 ? 'Autant d\'acheteurs que de vendeurs en attente.' : `<b class="${sh > 50 ? 'up' : 'dn'}">${pc(sh > 50 ? sh : 100 - sh)}</b> des ordres proches sont ${sh > 50 ? 'des achats : le prix a du soutien.' : 'des ventes : le prix a de la résistance.'}`) : '',
      body: (ok(sh) ? V.seg([{label: 'Achats en attente', v: sh, color: C.up}, {label: 'Ventes en attente', v: 100 - sh, color: C.dn}], {legend: false}) + '<div class="qh">Par distance au prix</div>' : '') + V.fly(R, {left: 'achats en attente', right: 'ventes en attente'}) + (wl.length ? wl.map(x => `<div class="kv"><span>${x.k === 'bid' ? 'Mur d\'achat' : 'Mur de vente'} ${help('Un ordre bien plus gros que ses voisins : le prix ralentit souvent en arrivant dessus, s\'il n\'est pas retiré avant.')}</span><b>${fp(x.price)}</b><em class="muted">${usd(x.usd)}</em></div>`).join('') : '')});
  }

  // ---------- 2. le levier ----------
  function oiCard() {
    const w = WIN[win], s = cut(w), L = lev(), o = L && L.oi, t = 'Positions ouvertes'; if (!s) return wait(t);
    const lo = s.oi.filter(ok).pop(), chg = o ? {d: o.chg24h, w: o.chg7d}[win] : null;                     // V70 : même variation que le panneau Marché
    const a0 = ok(chg) && ok(lo) ? lo / (1 + chg) : s.oi0 || s.oi.find(ok), y = s.oi.map(v => (ok(v) && a0 ? (v / a0 - 1) * 100 : null)), e = y.filter(ok).pop(), rk = o && o.rank30;
    if (!ok(e)) return V.card({title: t, body: V.empty('Pas encore de relevé')});
    return V.card({title: t, right: o ? `<b>${usd(o.usd)}</b>` : '', read: `${Math.abs(e) < 0.5 ? 'Stable' : e > 0 ? 'Du levier entre' : 'Du levier sort'} : <b>${pct(e)}</b> ${w.say}.`,
      help: 'Total des positions à levier encore ouvertes. Quand il monte, de nouveaux paris arrivent ; quand il baisse, des positions se ferment.',
      body: V.slot({h: 166, x: s.x, series: [{name: 'Variation', color: C.perp, y, area: true, areaOp: 0.18}], zero: true, fmtY: v => pct(v, Math.abs(e) < 3 ? 1 : 0), fmtTip: v => pct(v, 2), aria: t}) +
        (rk != null ? `<div class="qh">Par rapport au dernier mois</div>` + V.scale(rk, {left: 'au plus bas', right: 'au plus haut', txt: pc(rk)}) : '')});
  }
  function crowdCard() {
    const d = ind[sym() + '|1h'], L = lev(), Q = live(), t = 'De quel côté est la foule ?'; if (!d || !d.ready) return wait(t);
    const wk = win === 'm' ? 720 : 168, per = Math.max(1, d.fundHours || 8), step = (win === 'm' ? 24 : 8) * 36e5, x = d.times.slice(-wk).map(z => z * 1000), f = d.funding.slice(-wk), X = [], S = [], N = [];
    x.forEach((z, i) => { const k = Math.floor(z / step) * step; if (X[X.length - 1] !== k) { X.push(k); S.push(0); N.push(0); } if (ok(f[i])) { S[S.length - 1] += f[i]; N[N.length - 1]++; } });
    const y = S.map((v, i) => (N[i] ? v / N[i] : null)), now = d.fundNow, share = L && ok(L.longShare) ? L.longShare * 100 : null, O = (Q && Q.derivs && Q.derivs.others) || {};
    const hot = ok(now) ? (now >= 0.03 ? 'Les acheteurs paient cher : trop de monde à l\'achat.' : now <= -0.01 ? 'Les vendeurs paient : trop de monde à la vente.' : 'Le coût du levier est normal.') : '';
    const ex = [['Bybit', O.bybit], ['OKX', O.okx]].filter(z => z[1] && ok(z[1].funding)).map(([n, z]) => `${n} ${sgn(z.funding * 800 / (z.hours || 8), 3)} %`);       // V69 : ramenés à 8 heures, comme le chiffre du dessus
    return V.card({title: t, read: hot, help: 'Funding : ce que les acheteurs à levier paient aux vendeurs (l\'inverse s\'il est négatif), ici ramené à 8 heures. Très haut ou très bas, tout le monde est du même côté et le retour fait mal.',
      body: `<div class="qcr">${share != null ? V.ring(share, {size: 104, color: share >= 65 || share <= 40 ? C.warn : C.acc, sub: 'à l\'achat', label: 'Comptes à l\'achat'}) : ''}<div>${V.stat({label: 'Funding maintenant', value: ok(now) ? sgn(now, 3) + ' %' : '–', tone: ok(now) && (now >= 0.03 || now <= -0.01) ? 'amb' : '', sub: ok(now) ? `≈ ${pct(now * 3 * 365, 0)} par an` : 'pas encore lu'})}</div></div>` +
        `<div class="qh">Funding, ${win === 'm' ? '30 jours' : '7 jours'}</div>` + V.slot({type: 'bars', h: 112, x: X, y, name: 'Funding', colorOf: v => (v >= 0.03 || v <= -0.01 ? C.warn : C.perp), time: true, fmtY: v => num(v, Math.max(...y.filter(ok).map(Math.abs), 0.001) < 0.02 ? 3 : 2) + ' %', fmtTip: v => sgn(v, 4) + ' %', fmtX: z => day(z, win === 'm' ? 'wdm' : 'full'), empty: d.fundErr || 'Funding pas encore lu', aria: 'Funding'}),
      foot: [per !== 8 ? `payé toutes les ${num(per)} h sur Binance` : '', ex.join(' · ')].filter(Boolean).join(' · ')});
  }
  const QD = [[1, 1, 'Nouveaux acheteurs', 'le prix monte, du levier entre', 'up', 'De nouveaux acheteurs poussent le prix.'], [-1, 1, 'Vendeurs qui sortent', 'le prix monte, du levier sort', 'up', 'La hausse vient de vendeurs qui rachètent : souvent moins durable.'],
    [1, -1, 'Nouveaux vendeurs', 'le prix baisse, du levier entre', 'dn', 'De nouveaux vendeurs poussent le prix.'], [-1, -1, 'Acheteurs qui sortent', 'le prix baisse, du levier sort', 'dn', 'La baisse vient d\'acheteurs qui ferment leurs positions.']];
  function quadCard() {
    const w = WIN[win], s = cut(w), t = 'Qui ouvre, qui ferme ?'; if (!s) return wait(t);
    const P = []; for (let i = s.x.length - 1; i - w.k >= -1 && P.length < (win === 'w' ? 7 : 6); i -= w.k) { const j = Math.max(0, i - w.k), p = s.px, o = s.oi; if (ok(p[i]) && ok(p[j]) && ok(o[i]) && ok(o[j]) && o[j]) P.unshift({x: (o[i] / o[j] - 1) * 100, y: (p[i] / p[j] - 1) * 100, label: day(s.x[j], 'full') + ' → ' + day(s.x[i], w.k * w.per > 5e7 ? 'dm' : 'hm')}); }
    if (P.length < 2) return V.card({title: t, body: V.empty('Pas encore assez de relevés')});
    const e = P[P.length - 1], flat = Math.abs(e.x) < 0.15 && Math.abs(e.y) < 0.15, k = QD.find(z => (e.x >= 0) === (z[0] > 0) && (e.y >= 0) === (z[1] > 0));
    return V.card({title: t, read: flat ? 'Rien de net pour le moment.' : `<b>${k[2]}</b>. ${k[5]}`, help: 'À droite, des positions s\'ouvrent ; à gauche, elles se ferment. En haut le prix monte, en bas il baisse. Le gros point blanc est la dernière période.',
      body: V.slot({type: 'quad', h: 262, pts: P, quads: QD.map(z => ({x: z[0], y: z[1], name: z[2], sub: z[3], color: z[4] === 'up' ? C.up : C.dn, on: !flat && z === k})), xName: 'levier', yName: 'prix', tip: i => `<div class="r"><span>prix</span><b>${pct(P[i].y, 2)}</b></div><div class="r"><span>positions</span><b>${pct(P[i].x, 2)}</b></div>`}), foot: w.pt});
  }
  function liqCard() {
    const w = WIN[win], s = cut(w), t = 'Positions fermées de force'; if (!s) return wait(t);
    if (!s.ll) return V.card({title: t, body: V.empty('Pas encore de liquidation notée', 'Le terminal les enregistre dès qu\'il tourne.')});
    const g = pack(s.x, w.per * w.g, [s.ls, s.ll.map(v => (ok(v) ? -v : null))]), A = sum(s.ll), B = sum(s.ls), since = s.d.liqSince, part = since && since > s.x[0] + 36e5;
    if (A + B <= 0) return V.card({title: t, body: V.empty('Aucune liquidation sur la période', since ? 'Notées depuis le ' + day(since, 'full') : '')});
    return V.card({title: t, right: `<b>${usd(A + B)}</b>`, help: 'Liquidations : la bourse ferme d\'office les positions à levier qui n\'ont plus assez de garantie. Des acheteurs liquidés font baisser le prix, des vendeurs liquidés le font monter. Binance, Bybit et OKX.',
      read: Math.max(A, B) / (A + B) < 0.54 ? `Autant d'acheteurs que de vendeurs ${w.say}.` : `Surtout des <b>${A > B ? 'acheteurs' : 'vendeurs'}</b> ${w.say} : ${pc(Math.max(A, B) / (A + B) * 100)} du total.`,
      body: V.seg([{label: 'Vendeurs liquidés (poussent le prix vers le haut)', v: B, color: C.up}, {label: 'Acheteurs liquidés (vers le bas)', v: A, color: C.dn}]) +
        V.slot({type: 'bars', h: 176, x: g.x, groups: [{name: 'Vendeurs liquidés', color: C.up, y: g.cols[0]}, {name: 'Acheteurs liquidés', color: C.dn, y: g.cols[1]}], stack: true, time: true, fmtY: v => usd(Math.abs(v)), fmtX: z => day(z, w.g * w.per >= 864e5 ? 'wdm' : 'full'), aria: t}) + exLiq(),
      foot: w.bar.replace(/^\w/, c => c.toUpperCase()) + (part ? ' · notées depuis le ' + day(since, 'full') : '')});
  }
  function exLiq() {
    const L = isBtc() && cex && cex.ok !== false && cex.liq && cex.liq['24'], X = cex && cex.liqEx; if (!L || !X || L.long + L.short <= 0) return '';
    const top = (L.top || [])[0], nm = id => esc((X.find(e => e.id === id) || {}).name || id), low = X.filter(e => (L.ex[e.id] || {}).cover < 0.9).map(e => e.name);
    return V.more('Bourse par bourse, 24 heures', V.fly(X.map(e => { const a = L.ex[e.id]; return {label: e.name, a: a.short, b: a.long, ta: usd(a.short), tb: usd(a.long)}; }), {left: 'vendeurs liquidés', right: 'acheteurs liquidés'}) +
      (top ? `<p class="rd">La plus grosse : <b>${usd(top.usd)}</b> ${top.side === 'long' ? 'd\'acheteurs' : 'de vendeurs'} vers ${num(top.px, 0)} sur ${nm(top.ex)}, ${ago(top.t)}.</p>` : '') +
      `<p class="muted small">Binance n'envoie qu'une liquidation par seconde au plus : son total est un minimum.${low.length ? ` Enregistrement incomplet pour ${esc(low.join(', '))} : le terminal n'a pas tourné toute la journée.` : ''}</p>`, sig.exl);
  }
  function stopsCard() {
    const L = lev(), S = L && L.stops, t = 'Positions menacées'; if (!S) return q ? V.card({title: t, body: V.empty('Pas encore estimées', (q.lever && q.lever.error) || '')}) : wait(t);
    const R = S.longs.top.slice(0, 3).map(z => ({...z, side: 'long'})).concat(S.shorts.top.slice(0, 3).map(z => ({...z, side: 'short'}))).filter(z => z.usd > 0);
    if (!R.length) return V.card({title: t, body: V.empty('Aucun gros paquet proche du prix')});
    const lo = sum(S.longs.bands.slice(0, 4).map(b => b.usd)), hi = sum(S.shorts.bands.slice(0, 4).map(b => b.usd)), n = R.slice().sort((a, b) => Math.abs(a.dist) - Math.abs(b.dist))[0];
    return V.card({title: t, right: '<span class="muted small">estimation</span>', help: 'Prix où des positions à levier seraient fermées de force. Estimé à partir des positions ouvertes et des leviers courants (10x à 100x) : ni les vrais leviers ni les vrais prix d\'entrée ne sont publics.',
      read: `Le plus proche : <b>${fp(n.price)}</b> (${pct(n.dist * 100)}), ${usd(n.usd)} ${n.side === 'long' ? 'd\'acheteurs qui seraient vendus de force' : 'de vendeurs qui seraient rachetés de force'}.`,
      body: V.slot({type: 'ladder', h: 210, rows: R.map(z => ({price: z.price, v: z.usd, color: z.side === 'long' ? C.dn : C.up, name: z.side === 'long' ? 'Acheteurs à levier' : 'Vendeurs à levier'})), price: S.price, fmtP: fp, fmtV: v => usd(v)}) +
        (lo + hi > 0 ? `<div class="qh">À moins de 5 % du prix</div>` + V.seg([{label: 'Vendeurs, au-dessus', v: hi, color: C.up}, {label: 'Acheteurs, en dessous', v: lo, color: C.dn}]) : '')});
  }

  // ---------- 3. les gros acteurs ----------
  function etfOf() { const A = etf && etf.ok && etf.assets, a = A && (A[base(sym())] || A.BTC); return a && a.windows && a.windows.length ? a : null; }
  function etfCard() {
    const A = etfOf(), t = `Flux des ETF ${A ? A.name || A.asset : ''}`.trim();
    if (!A) return V.card({title: 'Flux des ETF', body: etf ? V.empty(etf.loading ? 'Première lecture en cours…' : 'Flux des ETF indisponibles', etf.why || Object.values(etf.assets || {}).map(a => a.error).filter(Boolean)[0] || '') : V.load()});
    const D = A.daily, s = A.streak, W = k => A.windows.find(z => z.k === k) || {}, st = (k, l) => V.stat({label: l, value: usd(W(k).usd, true), tone: tone(W(k).usd)});
    const f = (A.funds || []).filter(z => ok(z.w) && z.w !== 0).sort((a, b) => Math.abs(b.w) - Math.abs(a.w)).slice(0, 6);
    return V.card({title: t, right: s && s.sign && s.n > 1 ? V.tag(`${s.n} séances ${s.sign > 0 ? 'd\'entrées' : 'de sorties'}`, s.sign > 0 ? 'up' : 'dn') : '', read: esc(String((A.verdict || {}).label || '').split(' ; ')[0]) + '.',
      help: 'Argent qui entre ou sort chaque jour de bourse des ETF américains au comptant. Quand il entre, les fonds achètent de vraies pièces.',
      body: V.slot({type: 'bars', h: 186, x: D.map(z => Date.parse(z.d + 'T12:00:00Z')), y: D.map(z => z.usd), name: 'Net du jour', time: false, xAxis: false, fmtY: v => usd(v), fmtTip: v => usd(v, true), fmtX: z => day(z, 'wdm'), aria: t}) + `<div class="qx"><span>${day(Date.parse(D[0].d), 'dm')}</span><span>${day(Date.parse(D[D.length - 1].d), 'dm')}</span></div>` +
        `<div class="sts s3">${st('d1', 'Dernière séance')}${st('w', '7 jours')}${st('m', '30 jours')}</div>` + (f.length ? V.more('Fonds par fonds, 7 jours', V.hbars(f.map(z => ({label: z.ticker, sub: z.issuer, v: z.w, txt: usd(z.w, true)})), {div: true}), sig.fund) : ''),
      foot: [A.src ? 'Source : ' + A.src : '', A.stale ? 'dernière lecture ratée, chiffres du ' + day(Date.parse(A.last), 'dm') : A.fetched ? 'lu ' + ago(A.fetched) : ''].filter(Boolean).join(' · ')});
  }
  // les ordres d'au moins un million de dollars, exécutés au prix du marché (Bitcoin, huit marchés lus en direct, 48 heures gardées)
  const BIGMIN = 1e6;
  function bigs(h) {                                                     // par marché : achats, ventes et nombre d'ordres d'au moins BIGMIN
    const o = cex && cex.ok !== false && cex.orders && cex.orders[h], k = cex && (cex.classes || []).findIndex(c => c >= BIGMIN); if (!o || k < 0) return null;
    return (cex.venues || []).filter(v => o.venues[v.id]).map(v => { const c = o.venues[v.id].c.slice(k), b = sum(c.map(a => a[0])), s = sum(c.map(a => a[1])); return {...v, buy: b, sell: s, net: b - s, n: sum(c.map(a => a[2] + a[3])), cover: o.venues[v.id].cover}; });
  }
  function whaleCard() {
    const t = 'Gros ordres sur le Bitcoin', V24 = bigs('24'), H = (cex && cex.windows) || [];
    if (!V24) return V.card({title: t, body: cex ? V.empty('Gros ordres indisponibles', cex.why || '') : V.load()});
    const net = (L, m) => sum(L.filter(v => !m || v.market === m).map(v => v.net)), N = net(V24), n = sum(V24.map(v => v.n)), all = sum(V24.map(v => v.buy + v.sell)), s = net(V24, 'spot'), p = net(V24, 'perp');
    if (!n) return V.card({title: t, body: V.empty('Aucun ordre d\'un million de dollars ou plus en 24 heures')});
    const who = Math.abs(N) < all * 0.03 ? 'autant d\'achats que de ventes' : `<b class="${N > 0 ? 'up' : 'dn'}">${usd(Math.abs(N))}</b> d${N > 0 ? '\'achats' : 'e ventes'} de plus que ${N > 0 ? 'de ventes' : 'd\'achats'}`;
    const say = Math.abs(N) < all * 0.03 ? '' : (s > 0) === (p > 0) ? ' Argent réel et levier vont dans le même sens.' : s > 0 ? ' L\'argent réel achète, le levier vend.' : ' L\'argent réel vend, le levier achète.';
    const nm = id => { const v = cex.venues.find(z => z.id === id) || {name: id}; return `${v.name} ${v.market === 'perp' ? 'perpétuel' : 'comptant'}`; }, top = ((cex.orders['24'] || {}).top || []).filter(o => o.usd >= BIGMIN).slice(0, 4), low = V24.filter(v => v.cover < 0.9).length;
    return V.card({title: t, right: '<span class="muted small">1 M$ et plus</span>', read: `Sur 24 heures, ${who}.${say}`,
      help: 'Ordres d\'au moins un million de dollars exécutés au prix du marché : celui qui les passe est pressé d\'entrer ou de sortir. Les morceaux d\'un même ordre sont regroupés. Huit marchés lus en direct : Binance, Coinbase, Bitstamp, OKX et Bybit.',
      body: V.slot({type: 'bars', h: 158, x: H.map(h => h + ' h'), groups: [['spot', 'Comptant', C.spot], ['perp', 'Perpétuels', C.perp]].map(([m, name, color]) => ({name, color, y: H.map(h => { const L = bigs(String(h)); return L ? net(L, m) : null; })})), fmtY: v => usd(v), fmtTip: v => usd(v, true), fmtX: h => 'Dernières ' + h.replace(' h', ' heures'), aria: t}) + V.legend([[C.spot, 'Comptant (argent réel)'], [C.perp, 'Perpétuels (levier)']]) +
        (top.length ? `<div class="qh">Les plus gros, 24 heures</div>` + top.map(o => `<div class="kv"><span><i class="dot" style="background:${o.s > 0 ? C.up : C.dn}"></i>${o.s > 0 ? 'Achat' : 'Vente'}<small>${esc(nm(o.v))}</small></span><b>${usd(o.usd)}</b><em class="muted">${ago(o.t)}</em></div>`).join('') : '') +
        V.more('Bourse par bourse, 24 heures', V.hbars(V24.filter(v => v.n).sort((a, b) => b.net - a.net).map(v => ({label: v.name, sub: v.market === 'perp' ? 'perpétuel' : 'comptant', v: v.net, txt: usd(v.net, true), help: `${num(v.n)} ordres : ${usd(v.buy)} d'achats, ${usd(v.sell)} de ventes`})), {div: true}), sig.wex),
      foot: low ? 'Lus seulement quand le terminal tourne : la journée est incomplète' : isBtc() ? '' : 'Le Bitcoin sert de repère pour ' + base(sym())});
  }
  // V71 : l'essentiel des options en une carte, le reste sur la page Options ; sans flux lu (réglage coupé), l'effet de chaque prix comme avant
  function optCard() {
    const B = gex && gex.ok !== false && gex.brief, t = 'Options sur le Bitcoin', R = opts && opts.ok && opts.d, F = R && R.flux && R.flux.n ? R.flux : null;
    if (!B) return V.card({title: t, body: gex && !gex.wait ? V.empty('Options indisponibles', gex.why || gex.error || '') : V.load('Lecture des options…')});
    if (F) {
      const A = (B.accels || []).map(a => a.strike), q = B.price || B.spot, r = (R.ranges || {})['1'], lv = (n, v, help) => V.stat({label: n, value: ok(v) ? num(v, 0) : '–', sub: ok(v) ? pct((v / q - 1) * 100) : '', help}), w = tiltWord(F);
      const wall = (n, v, side) => (ok(v) ? lv(n + ' probable', v, 'Là où les vendeurs d\'options freinent le plus : le prix a du mal à passer tant qu\'ils sont là.') : lv('Accélérateur', A.find(a => (side > 0 ? a >= q : a < q)), 'De ce côté, les vendeurs d\'options ne freinent pas : ils suivent le mouvement. Une cassure peut aller vite.'));
      return V.card({title: t, right: '<a class="lk" href="#/options">page Options</a>', help: 'Celui qui est pressé achète un call ou vend un put s\'il croit à la hausse, l\'inverse s\'il croit à la baisse. Les vendeurs d\'options, eux, achètent et vendent du Bitcoin pour se couvrir : ils freinent ou accélèrent le prix.',
        read: `Sur 24 heures, les paris ${F.dir ? `penchent <b class="${F.dir > 0 ? 'up' : 'dn'}">${esc(w.toLowerCase())}</b>` : 's\'équilibrent'}. Les vendeurs d'options ${B.sign >= 0 ? '<b>freinent</b> les mouvements' : '<b>accélèrent</b> les mouvements'}${ok(B.flip) ? ` ; ça s'inverse vers <b>${num(B.flip, 0)}</b>` : ''}.`,
        body: `<div class="ctr" style="margin-bottom:10px">${V.gauge(tiltPos(F), {left: 'baisse', right: 'hausse', word: w})}</div>` + V.seg([{label: 'À la hausse', v: F.up, color: C.up, txt: usd(F.up)}, {label: 'À la baisse', v: Math.abs(F.down), color: C.dn, txt: usd(Math.abs(F.down))}]) +
          `<div class="sts s3">${wall('Plancher', B.putWall, -1)}${wall('Plafond', B.callWall, 1)}${V.stat({label: 'D\'ici demain', value: r ? `${num(r[0] / 1000, 1)}–${num(r[3] / 1000, 1)}\u00a0k` : '–', sub: '8 chances sur 10', help: r ? `Entre ${num(r[0], 0)} et ${num(r[3], 0)} $, d'après le prix des options.` : ''})}</div>`,
        foot: `Échanges de Deribit, ${B.measured ? 'positions mesurées' : 'positions supposées'}${isBtc() ? '' : ' · le Bitcoin sert de repère pour ' + base(sym())} · <button type="button" class="lk" data-gamma>vue Gamma</button>`});
    }
    const p = B.price || B.spot, S = (B.strikes || []).filter(z => Math.abs(z.strike / p - 1) <= 0.13), up = B.callWall, dn = B.putWall, em = (B.em || {}).day, ref = B.zones || [];
    const at = v => { const i = S.findIndex(z => z.strike >= v); if (i < 0) return null; if (!i) return 0.5; const a = S[i - 1].strike, b = S[i].strike; return i - 0.5 + (v - a) / (b - a); };   // position d'un prix entre deux barres
    return V.card({title: t, right: '<button type="button" class="lk" data-gamma>vue Gamma complète</button>', help: 'Les vendeurs d\'options doivent acheter et vendre du Bitcoin pour se couvrir. Là où les barres sont bleues, ils freinent le prix ; là où elles sont orange, ils accélèrent ses mouvements.',
      read: `${B.sign >= 0 ? 'Les vendeurs d\'options <b>freinent</b> les mouvements' : 'Les vendeurs d\'options <b>accélèrent</b> les mouvements'}${ok(B.flip) ? ` ; ça s'inverse vers <b>${num(B.flip, 0)}</b>` : ''}.`,
      body: V.slot({type: 'bars', h: 186, x: S.map(z => num(z.strike / 1000, z.strike % 1000 ? 1 : 0) + 'k'), y: S.map(z => z.net), name: 'Effet', axis: false, colorOf: v => (v >= 0 ? C.acc : '#e76624'), fmtTip: v => (v >= 0 ? 'freine' : 'accélère') + ' · ' + usd(Math.abs(v)), fmtX: (z, i) => 'Prix ' + num(S[i].strike, 0), vrefs: [{i: at(p), label: 'prix', color: '#fff'}], aria: t}) +
        V.legend([]).replace('</div>', `<span><i style="background:${C.acc}"></i>freine le prix</span><span><i style="background:#e76624"></i>accélère le prix</span></div>`) +
        `<div class="sts s3">${V.stat({label: 'Plafond probable', value: ok(up) ? num(up, 0) : '–', sub: ok(up) ? pct((up / p - 1) * 100) : '', help: 'Prix qui concentre le plus d\'options d\'achat : le prix a du mal à le dépasser tant qu\'elles sont là.'})}${V.stat({label: 'Plancher probable', value: ok(dn) ? num(dn, 0) : '–', sub: ok(dn) ? pct((dn / p - 1) * 100) : '', help: 'Prix qui concentre le plus d\'options de vente : souvent un appui.'})}${V.stat({label: 'Attendu en 24 h', value: em ? '± ' + num(em.pct, 1) + ' %' : '–', sub: em ? `${num(em.down, 0)} à ${num(em.up, 0)}` : '', help: 'Mouvement d\'une journée que le prix des options anticipe (deux fois sur trois à l\'intérieur).'})}</div>`,
      foot: `Estimation à partir des positions de ${(B.sources || []).map(z => z.ex).join(', ') || 'Deribit'}${isBtc() ? '' : ' · le Bitcoin sert de repère pour ' + base(sym())}`});
  }
  function moreCards() {                                                 // replié : utile à qui veut creuser
    const Q = live(), out = []; if (!Q) return '';
    const oc = Q.onchain && Q.onchain.coinmetrics && Q.onchain.coinmetrics.last, mv = oc && oc.CapMVRVCur;
    if (isBtc() && ok(mv)) { const g = (mv - 1) * 100, fl = ok(oc.FlowInExNtv) && ok(oc.FlowOutExNtv) ? oc.FlowInExNtv - oc.FlowOutExNtv : null;
      out.push(V.card({title: 'Détenteurs de Bitcoin', help: 'Compare le prix au prix moyen payé par tous les détenteurs (MVRV). Sous 0 %, la plupart perdent de l\'argent : c\'est arrivé aux creux de 2018-2019 et de 2022.', read: `En moyenne, ils ${g >= 0 ? 'gagnent' : 'perdent'}`, body: `<div class="num ${tone(g)}">${pct(g, 0)}</div>` + (ok(fl) ? `<div class="kv"><span>${fl < 0 ? 'Pièces sorties des bourses' : 'Pièces arrivées sur les bourses'}</span><b>${num(Math.abs(fl))} BTC</b></div><p class="rd">${fl < 0 ? 'Moins de pièces prêtes à être vendues.' : 'Plus de pièces prêtes à être vendues.'}</p>` : ''), foot: 'Mesure du jour, publiée avec un ou deux jours de retard'})); }
    const w = Q.drivers && Q.drivers.windows && Q.drivers.windows['4h'], ven = ((w && w.venues) || []).filter(a => ok(a.netUsd)).slice(0, 8);
    if (ven.length) out.push(V.card({title: 'Bourse par bourse, 4 heures', help: 'Achats moins ventes au prix du marché sur chaque bourse. Coinbase : surtout des clients américains.', body: V.hbars(ven.map(a => ({label: a.name, sub: a.market === 'spot' ? 'comptant' : 'perpétuel', v: a.netUsd, txt: usd(a.netUsd, true), help: a.partial ? 'Lue seulement depuis ' + (a.since ? day(a.since, 'hm') : 'peu') : ''})), {div: true}), foot: ven.some(a => a.partial) ? 'Certaines bourses ne sont lues que depuis l\'ouverture du terminal' : ''}));
    return out.length ? V.more('Plus de détails', `<div class="gr">${out.map(h => `<div class="c4">${h}</div>`).join('')}</div>`, sig.open) : '';
  }

  // ---------- montage ----------
  function put(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el) return;
    let h; try { h = fn(); } catch (e) { LT.showErr(e, 'page Quant'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const key = h.replace(/data-vz="\d+"/g, ''); if (sig[k] === key && !force) return;
    if (!force && el.matches(':hover') && el.querySelector('.vz:hover')) return;                    // la souris lit une valeur : on ne redessine pas dessous
    sig[k] = key; el.innerHTML = h; V.paint(el);
  }
  const SER = {flow: flowCard, oi: oiCard, crowd: crowdCard, quad: quadCard, liqs: liqCard}, NOW = {press: pressCard, kpi: kpis, movers: moversCard, book: bookCard, stops: stopsCard}, BIG = {etf: etfCard, whale: whaleCard, opt: optCard, more: moreCards};
  function head() {
    const Q = live(), bad = Q ? Object.keys(Q.errors || {}) : [], e = err.ind || err.q;
    const say = e ? `<span class="tg amb" title="${esc(e)}">lecture en retard, nouvel essai…</span>` : bad.length ? `<span class="tg amb" data-help="${esc('Sans réponse : ' + bad.join(', '))}">${bad.length} source${bad.length > 1 ? 's' : ''} sans réponse</span>` : '';
    return `<h1>Quant</h1><span class="s">Qui achète, où est le levier, que font les gros · ${esc(base(sym()))}</span><div class="rt">${say}${V.pick('Période', Object.entries(WIN).map(([k, w]) => [k, w.l]), win, 'win')}</div>`;
  }
  const SKEL = '<div class="ph" data-part="head"></div><div class="gr"><div class="c4" data-part="press"></div><div class="c8 qcol"><div data-part="kpi"></div><div class="qfill" data-part="flow"></div></div><div class="c6" data-part="movers"></div><div class="c6" data-part="book"></div></div>' +
    '<h2 class="sec">Le levier <small>les positions à crédit : elles amplifient les mouvements, et sautent quand le prix va trop loin</small></h2><div class="gr"><div class="c4" data-part="oi"></div><div class="c4" data-part="crowd"></div><div class="c4" data-part="quad"></div><div class="c6" data-part="liqs"></div><div class="c6" data-part="stops"></div></div>' +
    '<h2 class="sec">Les gros acteurs <small>fonds, gros ordres et vendeurs d\'options</small></h2><div class="gr"><div class="c4" data-part="etf"></div><div class="c4" data-part="whale"></div><div class="c4" data-part="opt"></div></div><div class="qmore" data-part="more"></div>';
  function render(which, force) {
    if (!on) return;
    if (!box.querySelector('[data-part]')) { Object.keys(sig).forEach(k => { if (!KEEP.includes(k)) delete sig[k]; }); box.innerHTML = SKEL; which = null; }
    put('head', head, force); Object.entries(which || {...NOW, ...SER, ...BIG}).forEach(([k, f]) => put(k, f, force));
  }
  const later = (k, f, s) => { clearTimeout(tm[k]); if (on) tm[k] = setTimeout(f, s * 1000); };
  async function pullInd() {                                             // historique : l'heure (30 jours) toujours, le quart d'heure pour la vue 24 h
    const s = sym(), L = win === 'd' ? ['1h', '15m'] : ['1h'];
    try {
      const R = await Promise.all(L.map(tf => LT.api(`/api/indicators?symbol=${s}&tf=${tf}&fund=1&spot=1&liq=1`)));
      if (!on || s !== sym()) return;
      R.forEach((r, i) => { ind[s + '|' + L[i]] = r; }); err.ind = ''; render({...SER, press: pressCard});
      later('ind', pullInd, R.every(r => r.ready) ? 30 : 4);
    } catch (e) { err.ind = e.message; render(SER); later('ind', pullInd, 8); }
  }
  async function pullQuant() {
    const s = sym(), first = !lev();
    try { const r = await LT.api('/api/quant?symbol=' + s); if (!on || s !== sym()) return; r._sym = s; q = r; err.q = ''; render({...NOW, more: moreCards, ...(first ? {oi: oiCard, crowd: crowdCard} : {})}); prices(); } catch (e) { err.q = e.message; put('head', head); }
    later('q', pullQuant, q && q.ok === false ? 20 : 5);
  }
  async function pullBig() {
    const [a, b, c, o] = await Promise.all(['etf', 'gex', 'cexflow', 'options?part=resume'].map(u => LT.api('/api/' + u).catch(e => ({ok: false, why: e.message}))));
    if (!on) return; etf = a; gex = b; cex = c; opts = o; render({...BIG, kpi: kpis, liqs: liqCard}); later('big', pullBig, a.loading || (b.ok === false && /pas encore/.test(b.why || b.error || '')) ? 6 : 60);
  }
  function pull() { pullInd(); pullQuant(); pullBig(); }
  function init(lt, el) {
    LT = lt; box = el; if (!box) return;
    box.addEventListener('click', e => {
      const b = e.target.closest('[data-win]');
      if (b) { win = b.dataset.win; try { localStorage.setItem(KEY, win); } catch (x) { /* navigateur sans stockage */ } render({...SER}, true); pullInd(); return; }
      if (e.target.closest('[data-gamma]')) { if (!isBtc()) Desk.setTab('BTCUSDT'); Desk.restoreTab('gex'); }
    });
    box.addEventListener('toggle', e => {                                 // un détail ouvert le reste quand la carte se redessine
      const d = e.target, k = d.closest && d.matches('.mo') && (d.closest('[data-part]') || {dataset: {}}).dataset.part, f = {more: d.matches('.qmore>.mo') && 'open', liqs: 'exl', whale: 'wex', etf: 'fund'}[k];
      if (f) { sig[f] = d.open; if (d.open) V.paint(d); }
    }, true);
  }
  return {init, show: () => { on = true; render(); pull(); }, hide: () => { on = false; Object.values(tm).forEach(clearTimeout); }, refresh: () => { q = null; render(null, true); pull(); }, prices, _: {force, roll, pack, cum, word, sayFlow, set: o => { if (o.LT) LT = o.LT; if (o.ind) Object.assign(ind, o.ind); if ('q' in o) q = o.q; if ('etf' in o) etf = o.etf; if ('cex' in o) cex = o.cex; if ('gex' in o) gex = o.gex; if ('opts' in o) opts = o.opts; if (o.win) win = o.win; }, press, etfOf, bigs, whaleCard, optCard, exLiq, flowCard, oiCard, moversCard}};
})();
if (typeof module !== 'undefined') module.exports = QUANTV;
