// Page « Options » (V71) : ce que font les traders d'options sur le Bitcoin. Cinq onglets, une question chacun, l'image d'abord.
//   Flux         les paris du moment penchent-ils vers la hausse ou vers la baisse ?
//   Gros paris   qui parie quoi, pour quand, et est-ce que ça gagne ?
//   Niveaux      à quels prix les vendeurs d'options vont-ils freiner ou accélérer le Bitcoin ?
//   Amplitude    jusqu'où peut-il aller, et avec quelles chances ?
//   Échéances    qu'est-ce qui expire, et quand ?
// Données : /api/options?part=… (engine/optview.py). Tout vient d'échanges réels chez Deribit, avec leur sens ; les options de l'ETF de BlackRock
// (Cboe) sont ajoutées là où leur taille compte. Chaque lecture est accompagnée de ce qu'elle a valu dans le passé.
var Opt = (() => {                                                       // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, usd, day, until, ago, icon, tiltPos, tiltWord} = V;
  const TABS = [['flux', 'Flux'], ['paris', 'Gros paris'], ['niveaux', 'Niveaux'], ['amplitude', 'Amplitude'], ['echeances', 'Échéances']];
  const SUB = {flux: 'De quel côté penchent les paris du moment', paris: 'Qui parie quoi, pour quand, et est-ce que ça gagne', niveaux: 'Où les options vont freiner ou accélérer le prix',
    amplitude: 'Jusqu\'où le Bitcoin peut aller, et avec quelles chances', echeances: 'Ce qui expire, et quand'};
  const WIN = [['4', '4 h'], ['24', '24 h'], ['72', '3 jours'], ['168', '7 jours'], ['720', '30 jours']], SAY = {4: 'Sur 4 heures', 24: 'Sur 24 heures', 72: 'Sur 3 jours', 168: 'Sur 7 jours', 720: 'Sur 30 jours'};
  const KEY = 'lt.optTab', KWIN = 'lt.optWin', D = 864e5, BRAKE = C.acc, PUSH = '#e76624', VIO = '#9887ef', CALM = '#7f8ba3';
  const LEAN = {up: ['Hausse', C.up, 'à la hausse'], down: ['Baisse', C.dn, 'à la baisse'], move: ['Mouvement', VIO, 'sur un grand mouvement'], calm: ['Calme', CALM, 'sur le calme']};
  let LT = null, box = null, on = false, tab = 'flux', win = '24', state = null, timer = null, seq = 0, err = '', pickLean = 'all', sel = null, more = false;
  const data = {}, sig = {}, calc = {price: null, days: 7, out: null, wait: 0, id: 0};
  const get = (k, d, L) => { try { const v = localStorage.getItem(k); return L.some(x => x[0] === v) ? v : d; } catch (e) { return d; } };
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* navigateur sans stockage */ } };
  tab = get(KEY, 'flux', TABS); win = get(KWIN, '24', WIN);
  const key = () => (tab === 'flux' || tab === 'paris' ? tab + win : tab), cur = () => data[key()] || null, now = () => (LT && LT.serverNow ? LT.serverNow() : Date.now());
  const sgnOf = (v, z = 0) => (!ok(v) || Math.abs(v) <= z ? '' : v > 0 ? 'up' : 'dn'), r1 = v => Math.round(v * 10) / 10, fp = v => num(v, 0) + ' $', wait = t => V.card({title: t, body: V.load()});
  const sq = L => `<div class="lg">${L.map(([c, n, s]) => `<span><i style="${s === 'o' ? `border:2px solid ${c};border-radius:50%` : s === 'c' ? `background:${c};border-radius:50%` : `background:${c}`}"></i>${n}</span>`).join('')}</div>`;
  const edate = t => day(t, Math.abs(t - now()) > 300 * D ? 'dmy' : 'dm'), dot = s => (/\.$/.test(s) ? s : s + '.').replace(/ le 1 /, ' le 1er '), nb = s => s.replace(/(\d) (?=\d{3}\b|(?:janv|févr|mars|avr|mai|juin|juil|août|sept|oct|nov|déc)\b|\$)/g, '$1\u00a0');       // « 8 janv. » porte déjà son point
  const noTrade = t => V.card({title: t, body: V.empty('Pas encore d\'échange lu', 'Le terminal lit les échanges de Deribit en continu, même page fermée.')});

  // ---------- flux ----------
  const USUAL = {4: 'des périodes de 4 heures', 24: 'des périodes de 24 heures', 72: 'des périodes de 3 jours', 168: 'des périodes de 7 jours', 720: 'des périodes de 30 jours'};
  // est-ce rare ? Une période ne se compare qu'à un passé qui en contient au moins dix séparées : sinon, c'est dit
  const low = r => Math.floor(r * 100 + 1e-9);                                 // arrondi vers le bas : « 95 % » ne s'écrit que si le mot fort est gagné
  const rare = d => (ok(d.rank) ? `Plus déséquilibré que <b>${pc(low(d.rank))}</b> ${USUAL[d.h]} ${d.usualDays < 27 ? `des ${Math.floor(d.usualDays)} derniers jours` : d.usualDays <= 45 ? 'du dernier mois' : `des ${Math.round(d.usualDays / 30.4)} derniers mois`}.` :
    `Pour dire si c'est rare, il faut ${num(d.needDays)} jours d'échanges : ${num(Math.floor(d.usualDays))} ${d.usualDays >= 2 ? 'sont lus' : 'est lu'} pour l'instant.`);
  function tilt() {
    const d = cur(), T = 'De quel côté penchent les paris ?'; if (!d) return wait(T);
    if (!d.n) return noTrade(T);
    const k = d.dir > 0 ? 'up' : d.dir < 0 ? 'dn' : 'mid', dn = Math.abs(d.down);
    return V.card({title: T, cls: 't' + k, help: 'Chaque échange d\'option a un pressé : celui qui accepte le prix de l\'autre. Acheter un call ou vendre un put, c\'est parier sur la hausse ; acheter un put ou vendre un call, sur la baisse. Chaque pari est compté pour ce qu\'il vaut en Bitcoin au moment de l\'échange (son delta), pas pour son nombre de contrats. Une stratégie à plusieurs options compte pour un seul pari.',
      body: `<div class="ctr">${V.gauge(tiltPos(d), {left: 'baisse', right: 'hausse', word: tiltWord(d)})}<div class="gw ${k}">${esc(tiltWord(d))}</div></div>` +
        V.seg([{label: 'À la hausse', v: d.up, color: C.up, txt: usd(d.up)}, {label: 'À la baisse', v: dn, color: C.dn, txt: usd(dn)}]) +
        `<p class="rd ctr" style="margin-top:10px">${rare(d)}</p>` + weigh(d),
      foot: `${num(d.n)} échanges lus${d.cover < 0.97 ? `, ${pc(d.cover * 100)} de la période couverte` : ''}`});
  }
  // les ordres qui pèsent le plus dans le penchant, ou rien si c'est une foule de petits paris
  const weigh = d => { const W = (d.why || []).slice(0, 3); return `<div class="qh">Ce qui pèse le plus</div>` + (W.length ? W.map(o => `<div class="kv" data-otab="paris" role="button" tabindex="0"><span><i class="dot" style="background:${(LEAN[o.lean] || LEAN.calm)[1]}"></i>${esc(nb(o.title))}</span><b class="${sgnOf(o.delta)}">${usd(o.delta, true)}</b></div>`).join('') : '<p class="rd muted">Aucun ordre à lui seul : une foule de petits paris.</p>'); };
  function flow() {
    const d = cur(), T = 'Le prix, et l\'argent des options'; if (!d) return wait(T); if (!d.n) return noTrade(T);
    const S = d.series, x = S.map(s => s[0] + d.step), last = S.filter(s => ok(s[5])).pop(), px = S.map(s => s[1]).filter(ok), p = px.length > 1 ? (px[px.length - 1] / px[0] - 1) * 100 : null, c = last ? last[5] : null;
    const same = ok(p) && ok(c) && Math.abs(p) >= 0.3 && d.dir ? (p > 0) === (c > 0) : null;
    const say = !d.dir ? 'Les paris s\'équilibrent : rien à en tirer.' : same == null ? `Les options penchent ${c > 0 ? 'à la hausse' : 'à la baisse'}, le prix n'a presque pas bougé.` : same ? `Le prix et les options vont dans le <b>même sens</b>.` : `Le prix ${p > 0 ? 'monte' : 'baisse'}, mais les options parient <b class="${c > 0 ? 'up' : 'dn'}">${c > 0 ? 'à la hausse' : 'à la baisse'}</b>.`;
    return V.card({title: T, read: say, help: 'En bas : la somme des paris au fil du temps (hausse moins baisse, en valeur Bitcoin). Elle part de zéro au début de la période. Quand elle monte, les pressés parient sur la hausse.',
      body: V.slot({h: 168, x, sync: 'optflux', xAxis: false, fmtY: v => num(v, 0), series: [{name: 'Bitcoin', color: C.line, y: S.map(s => s[1])}], aria: 'Prix du Bitcoin'}) + '<div class="qh">Paris cumulés, hausse moins baisse</div>' +
        V.slot({h: 150, x, sync: 'optflux', zero: true, fmtY: v => usd(v), fmtTip: v => usd(v, true), series: [{name: 'Paris cumulés', split: true, color: C.up, area: false, y: S.map(s => s[5])}], aria: 'Paris cumulés sur les options', tip: i => (ok(S[i][2]) ? `<div class="r"><span>pendant cette tranche</span><b>${usd(S[i][2], true)}</b></div>` : '')})});
  }
  function fams() {
    const d = cur(), T = 'Qui achète quoi ?'; if (!d) return wait(T); if (!d.n) return noTrade(T);
    const [cb, cs, pb, ps] = d.prem, L = [['Calls achetés', 'paient pour une hausse', cb, 1], ['Puts vendus', 'misent contre une baisse', ps, 1], ['Puts achetés', 'paient pour une baisse', pb, -1], ['Calls vendus', 'misent contre une hausse', cs, -1]], top = [...L].sort((a, b) => b[2] - a[2])[0], all = cb + cs + pb + ps;
    return V.card({title: T, right: '<span class="muted small">argent échangé</span>', help: 'La prime : l\'argent payé pour acheter l\'option. Un call gagne quand le Bitcoin monte, un put quand il baisse. Celui qui vend encaisse la prime tout de suite et espère que rien ne se passe. Acheter un put sert aussi à protéger des Bitcoins qu\'on garde.',
      read: all ? `Le plus d'argent : <b>${top[0].toLowerCase()}</b> (${pc(top[2] / all * 100)}).` : '', body: V.hbars(L.map(([label, sub, v, s]) => ({label, sub, v, color: s > 0 ? C.up : C.dn, txt: usd(v)}))), foot: 'Vert : pari à la hausse. Rouge : pari à la baisse.'});
  }
  function when() {
    const d = cur(), T = 'Des paris pour quand ?'; if (!d) return wait(T); if (!d.n) return noTrade(T);
    const N = [['Aujourd\'hui, demain', 'moins de 2 jours', 'd\'ici deux jours'], ['Cette semaine', '2 à 10 jours', 'cette semaine'], ['Ce mois-ci', '10 à 45 jours', 'ce mois-ci'], ['Plus loin', 'au-delà de 45 jours', 'à plus long terme']], i = d.tenors.map(Math.abs).indexOf(Math.max(...d.tenors.map(Math.abs))), v = d.tenors[i];
    return V.card({title: T, right: '<span class="muted small">hausse moins baisse</span>', help: 'Le même penchant, rangé par date d\'échéance des options. Les paris très courts réagissent souvent au prix ; les paris lointains sont plutôt des choix de fond.', read: Math.abs(v) > d.gross * 0.02 ? `Le pari le plus net : <b class="${sgnOf(v)}">${v > 0 ? 'hausse' : 'baisse'}</b>, ${N[i][2]}.` : 'Aucune échéance ne se détache.',
      body: V.hbars(N.map(([label, sub], j) => ({label, sub, v: d.tenors[j], txt: usd(d.tenors[j], true)})), {div: true})});
  }
  function vol() {
    const d = cur(), T = 'Du mouvement, ou du calme ?'; if (!d) return wait(T); if (!d.n) return noTrade(T);
    const l = d.vegaLevel, up = d.vega > 0, pos = 50 + V.lean(d.vegaTilt, d.vegaRank, l) / 2;
    const say = !l ? 'Autant d\'acheteurs que de vendeurs de mouvement.' : up ? `Les pressés <b>achètent du mouvement</b> : ils paient pour que ça bouge fort, dans un sens ou dans l'autre.` : 'Les pressés <b>vendent du mouvement</b> : ils encaissent de l\'argent en pariant sur le calme.';
    return V.card({title: T, help: 'Acheter une option, quelle qu\'elle soit, c\'est payer pour que le prix bouge ; en vendre, c\'est être payé pour qu\'il reste tranquille. La mesure ajoute ce que gagne ou perd chaque pari quand la volatilité monte d\'un point.', read: say, body: V.scale(pos, {cls: 'mvt', left: 'parie sur le calme', right: 'paie pour du mouvement', txt: usd(d.vega, true)}) +
      '<div class="qh">Gros comptes et carnet public : hausse moins baisse</div>' + V.hbars([{label: 'Blocs négociés', sub: 'fonds, gros comptes', v: d.blocks.net, txt: usd(d.blocks.net, true)}, {label: 'Carnet public', sub: 'tout le monde', v: d.screen.net, txt: usd(d.screen.net, true)}], {div: true})});
  }
  function deep() {                                                      // la même mesure sur deux ans : à la demande, la lecture est longue
    const s = state, two = s && s.depth >= 700; if (!s || !s.depth) return '';
    if (!two && (s.depth < 60 || !s.left)) return `<div class="dpx"><span>Avec deux ans d'échanges, la réponse serait bien plus solide.</span><button type="button" data-deep="730">Lire deux ans d'échanges</button><small>De 100 à 200 Mo chez Deribit, environ une heure en arrière-plan. Rien ne s'arrête pendant ce temps.</small></div>`;
    return s.left > 0 ? `<div class="dpx"><span>Lecture de ${two ? 'deux ans' : num(s.depth) + ' jours'} d'échanges : <b>${num(s.days)}</b> jours sur ${num(s.days + s.left)}</span><div class="pgb"><i style="width:${r1(s.days / (s.days + s.left) * 100)}%"></i></div><button type="button" data-deep="30">Arrêter</button></div>` : '';
  }
  function proof() {
    const d = cur(), T = 'Est-ce que ce flux annonce la suite ?'; if (!d) return wait(T);
    const S = d.study || [], one = s => {
      const w = s.window === 4 ? '4 heures' : '24 heures';
      if (!s.ready) return `<div class="prf"><b>${w} plus tard</b><p class="rd">Mesure en cours : ${num(s.days, 0)} jour${s.days >= 1.5 ? 's' : ''} lu${s.days >= 1.5 ? 's' : ''} sur ${num(s.need, 0)}.</p><div class="pgb"><i style="width:${r1(Math.min(100, s.days / s.need * 100))}%"></i></div></div>`;
      const v = s.verdict, t = v === 'annonce' ? ['ok', 'annonce la suite'] : v === 'inverse' ? ['mid', 'annonce l\'inverse'] : ['no', 'n\'annonce rien'];
      return `<div class="prf"><div class="pfh"><b>${w} plus tard</b>${V.state(t[0] === 'no' ? 'mid' : t[0], t[1])}</div>${V.versus((s.hit - 0.5) * 100, (s.lo - 0.5) * 100, (s.hi - 0.5) * 100, 0, {name: 'le flux', fmt: x => pc(50 + x)})}<p class="rd">Après un flux très penché, le Bitcoin est allé du même côté dans <b>${pc(s.hit * 100)}</b> des cas. Le hasard seul donne entre ${pc(s.lo * 100)} et ${pc(s.hi * 100)}.</p></div>`;
    };
    const none = S.length && S.every(s => s.ready && s.verdict === 'rien');
    return V.card({title: T, help: 'Mesuré sur les échanges lus par ce terminal, sans rien d\'extérieur : à chaque heure, le penchant des options sur la période, puis ce que le Bitcoin a fait ensuite. Le « hasard » : les mêmes flux, face à des prix décalés dans le temps, des centaines de fois.', read: none ? 'Pour l\'instant, <b>non</b>. Le flux dit ce que les gros comptes font, pas ce que le prix va faire : lis-le comme un décor.' : '', body: `<div class="prs">${S.map(one).join('')}</div>` + deep(), foot: `${S[1] && S[1].ready ? `Mesuré sur ${num(S[1].days, 0)} jours, refait` : 'Refait'} toutes les heures.`});
  }

  // ---------- gros paris ----------
  // carte des paris : le prix à gauche, l'avenir à droite (les jours proches ont plus de place), une bulle par prix visé et par échéance
  function drawMap(el, s, W, H) {
    const d = s.d, t0 = now(), spot = d.spot, small = W < 620, ml = 4, mr = 58, mt = 16, mb = 24, mid = Math.round(ml + (W - ml - mr) * (small ? 0.2 : 0.3)), M0 = d.map.filter(m => m[0] > t0 && m[2] > 0);
    if (!M0.length || !spot) { el.innerHTML = '<div class="vzerr">Pas encore assez d\'échanges lus</div>'; return; }
    const tot = M0.reduce((a, m) => a + m[2], 0), K = M0.map(m => [m[1], m[2]]).sort((a, b) => a[0] - b[0]), q = f => { let a = 0; for (const [k, v] of K) { a += v; if (a >= f * tot) return k; } return K[K.length - 1][0]; };
    const P = d.path || [], lo = Math.min(q(0.025) * 0.985, spot * 0.9, ...P.map(p => p[1])), hi = Math.max(q(0.975) * 1.015, spot * 1.1, ...P.map(p => p[2])), L0 = Math.log(lo), L1 = Math.log(hi), M = M0.filter(m => m[1] >= lo && m[1] <= hi), gone = M0.length - M.length;
    const py = v => mt + (L1 - Math.log(Math.max(1, v))) / (L1 - L0) * (H - mt - mb), a0 = P.length ? P[0][0] : t0 - d.h * 36e5, tm = Math.max(...M.map(m => m[0])), R = W - mr, fx = t => mid + Math.sqrt(Math.max(0, t - t0) / (tm - t0)) * (R - mid - 14), ppx = t => ml + (t - a0) / ((t0 - a0) || 1) * (mid - ml);
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><rect x="${ml}" y="${mt}" width="${mid - ml}" height="${H - mt - mb}" fill="#8fa3c8" fill-opacity=".045"/>`;
    V.ticks(lo, hi, 7).forEach(v => { const y = r1(py(v)); if (y < mt + 4 || y > H - mb - 2) return; h += `<line x1="${ml}" x2="${R}" y1="${y}" y2="${y}" class="gl"/>${Math.abs(y - py(spot)) < 15 ? '' : `<text x="${R + 7}" y="${y + 3.5}" class="ax">${num(v, 0)}</text>`}`; });
    // fourchettes des options : 8 chances sur 10, puis 5 sur 10
    const cone = [[t0, spot, spot, spot, spot, spot]].concat((d.cone || []).filter((c, i, A) => c[0] <= tm || (i && A[i - 1][0] < tm))), band = (i, j, op) => `<path d="M${cone.map(c => `${r1(fx(c[0]))},${r1(py(c[j]))}`).join('L')}L${[...cone].reverse().map(c => `${r1(fx(c[0]))},${r1(py(c[i]))}`).join('L')}Z" fill="${C.acc}" fill-opacity="${op}"/>`;
    if (cone.length > 1) h += `<clipPath id="mc${s.id}"><rect x="${mid}" y="${mt}" width="${R - mid}" height="${H - mt - mb}"/></clipPath><g clip-path="url(#mc${s.id})">${band(1, 5, 0.09)}${band(2, 4, 0.12)}</g>`;
    let lx = small ? mid + 4 : -99; [...new Set(M.map(m => m[0]))].sort((a, b) => a - b).forEach(e => { const x = fx(e); h += `<line x1="${r1(x)}" x2="${r1(x)}" y1="${mt}" y2="${H - mb}" class="gl"/>`; const t = edate(e), w = t.length * 6; if (x - w / 2 > lx + 8 && x + w / 2 < W - 4) { h += `<text x="${r1(x)}" y="${H - 8}" class="ax" text-anchor="middle">${esc(t)}</text>`; lx = x + w / 2; } });
    if (P.length > 1) h += `<path d="M${P.map(p => `${r1(ppx(p[0]))},${r1(py(p[3]))}`).join('L')}L${mid},${r1(py(spot))}" class="ln" stroke="${C.line}"/>`;
    h += `<line x1="${mid}" x2="${mid}" y1="${mt}" y2="${H - mb}" stroke="#5d6a84" stroke-dasharray="3 4"/><text x="${mid - 6}" y="${H - 8}" class="ax" text-anchor="end">maintenant</text><text x="${ml + 6}" y="${mt + 12}" class="lb">${small ? 'Prix' : 'Le prix'}</text><text x="${mid + 7}" y="${mt + 12}" class="lb">${small ? 'Paris' : 'Les paris, à leur prix et à leur date'}</text>`;
    const mx = Math.max(...M.map(m => m[2])), big = small ? 17 : 27, rad = v => Math.max(3, Math.sqrt(v / mx) * big), B = M.map(m => ({m, x: fx(m[0]), y: py(m[1]), r: rad(m[2]), up: m[3] >= 0, own: m[4] + m[5] >= 0})).sort((a, b) => b.r - a.r);
    B.forEach((b, i) => { const c = b.up ? C.up : C.dn; h += `<circle cx="${r1(b.x)}" cy="${r1(b.y)}" r="${r1(b.r)}" data-i="${i}" fill="${c}" fill-opacity="${b.own ? 0.62 : 0.1}" stroke="${b.own ? '#10141d' : c}" stroke-width="${b.own ? 1.2 : 1.8}"/>`; });
    B.slice(0, small ? 2 : 4).filter(b => b.r > 15).forEach(b => { h += `<text x="${r1(b.x)}" y="${r1(b.y + 4)}" class="bl" text-anchor="middle">${esc(usd(b.m[2]))}</text>`; });
    h += `<line x1="${ml}" x2="${R}" y1="${r1(py(spot))}" y2="${r1(py(spot))}" stroke="#fff" stroke-opacity=".45" stroke-dasharray="4 4"/><rect x="${R + 2}" y="${r1(py(spot) - 9)}" width="${mr - 4}" height="18" rx="4" fill="#fff"/><text x="${R + mr / 2}" y="${r1(py(spot) + 4)}" text-anchor="middle" class="pp">${num(spot, 0)}</text><g class="pin"></g></svg>`;
    el.innerHTML = h;
    const gn = el.closest('.cd') && el.closest('.cd').querySelector('.gone'); if (gn) gn.textContent = gone ? `${gone} petit${gone > 1 ? 's' : ''} pari${gone > 1 ? 's' : ''} hors du cadre` : '';
    // un ordre choisi dans la liste : ses prix visés, et la zone où il gagne à l'échéance
    const pin = el.querySelector('.pin'), mark = id => {
      const o = d.orders.find(z => z.id === id); if (!o) { pin.innerHTML = ''; return; }
      const x = fx(o.exp), col = (LEAN[o.lean] || LEAN.calm)[1]; let g = '';
      (o.pay.zones || []).forEach(([a, b]) => { const y1 = Math.max(mt, b == null ? mt : py(b)), y2 = Math.min(H - mb, a == null ? H - mb : py(a)); if (y2 > y1) g += `<rect x="${r1(x - 5)}" y="${r1(y1)}" width="10" height="${r1(y2 - y1)}" rx="4" fill="#fff" fill-opacity=".9"/><rect x="${r1(mid)}" y="${r1(y1)}" width="${r1(x - mid)}" height="${r1(y2 - y1)}" fill="#fff" fill-opacity=".05"/>`; });
      o.legs.forEach(l => { const y = Math.max(mt + 4, Math.min(H - mb - 4, py(l[2]))); g += `<circle cx="${r1(fx(l[3]))}" cy="${r1(y)}" r="8" fill="none" stroke="#fff" stroke-width="3"/><circle cx="${r1(fx(l[3]))}" cy="${r1(y)}" r="5" fill="${col}"/>`; });
      pin.innerHTML = g;
    };
    el._mark = mark; mark(sel);
    el.onpointermove = ev => {
      const r = el.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, hit = B.filter(b => (b.x - x) ** 2 + (b.y - y) ** 2 < (b.r + 4) ** 2).sort((a, b) => a.r - b.r)[0];
      if (!hit) { V.tip(null); return; }
      const m = hit.m, side = (v, n) => (Math.abs(v) < 0.05 ? '' : `<div class="r"><span>${n} ${v > 0 ? 'achetés' : 'vendus'}</span><b>${num(Math.abs(v), Math.abs(v) < 10 ? 1 : 0)} BTC</b></div>`);
      V.tip(`<div class="hd">${esc(day(m[0], 'wdm'))} · ${num(m[1], 0)} $ (${pct((m[1] / spot - 1) * 100, 0)})</div>${V.tipRow(hit.up ? C.up : C.dn, hit.up ? 'penche à la hausse' : 'penche à la baisse', usd(Math.abs(m[3])))}${side(m[4], 'Calls')}${side(m[5], 'Puts')}<div class="r"><span>argent échangé</span><b>${usd(m[2])}</b></div>`, ev.clientX, ev.clientY);
    };
    el.onpointerleave = () => V.tip(null);
  }
  let mapId = 0;
  function map() {
    const d = cur(), T = 'La carte des paris'; if (!d) return wait(T); if (!d.map.length) return noTrade(T);
    return V.card({title: T, help: 'Chaque bulle est un prix visé (à la verticale) à une date d\'échéance (à droite). Plus elle est grosse, plus il s\'est échangé d\'argent. Verte : le pari penche à la hausse ; rouge : à la baisse. Pleine : quelqu\'un a payé pour ce pari ; vide : quelqu\'un l\'a vendu et a encaissé. Zones bleues : là où les options voient le Bitcoin 5 fois sur 10, puis 8 fois sur 10.',
      read: `${SAY[d.h]}, chaque bulle montre où l'argent s'est placé. Clique un pari de la liste pour voir où il gagne.`,
      body: V.slot({h: window.innerWidth < 700 ? 330 : 430, draw: drawMap, d, id: ++mapId, aria: 'Carte des paris sur options : prix visés et échéances'}) + sq([[C.up, 'hausse, payé', 'c'], [C.up, 'hausse, encaissé', 'o'], [C.dn, 'baisse, payé', 'c'], [C.dn, 'baisse, encaissé', 'o'], ['rgba(67,134,247,.45)', 'fourchette des options']]).replace(/<\/div>$/, '<span class="gone muted"></span></div>')});
  }
  function payoff(o) {                                                   // petit dessin du pari : ce qu'il rapporte selon le prix final
    const P = o.pay, w = 104, h = 46, n = P.x.length; if (n < 2) return '';
    const lo = Math.min(0, ...P.y), hi = Math.max(0, ...P.y), cap = Math.max(-lo, hi) || 1, top = Math.min(hi, 3 * Math.max(-lo, cap / 6)) || cap / 6, bot = Math.max(lo, -3 * Math.max(hi, cap / 6)) || -cap / 6;
    const X = v => 2 + (v - P.x[0]) / (P.x[n - 1] - P.x[0]) * (w - 4), Y = v => 3 + (top - Math.max(bot, Math.min(top, v))) / ((top - bot) || 1) * (h - 6), z = r1(Y(0)); let g = '', r = '';
    for (let i = 1; i < n; i++) {                                        // coupé à zéro : vert au-dessus, rouge en dessous
      const a = P.y[i - 1], b = P.y[i], xa = X(P.x[i - 1]), xb = X(P.x[i]), xc = (a > 0) === (b > 0) ? null : xa + (xb - xa) * (a / (a - b)), seg = (x0, y0, x1, y1, up) => { const s = `M${r1(x0)},${z}L${r1(x0)},${r1(Y(y0))}L${r1(x1)},${r1(Y(y1))}L${r1(x1)},${z}Z`; if (up) g += s; else r += s; };
      if (xc == null) seg(xa, a, xb, b, a > 0 || b > 0); else { seg(xa, a, xc, 0, a > 0); seg(xc, 0, xb, b, b > 0); }
    }
    const s = cur() && cur().spot, xs = s >= P.x[0] && s <= P.x[n - 1] ? r1(X(s)) : null;
    return `<svg class="pay" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${g}" fill="${C.up}" fill-opacity=".55"/><path d="${r}" fill="${C.dn}" fill-opacity=".45"/><path d="M${P.x.map((x, i) => `${r1(X(x))},${r1(Y(P.y[i]))}`).join('L')}" fill="none" stroke="#dfe5f1" stroke-width="1.6" stroke-linejoin="round"/><line x1="2" x2="${w - 2}" y1="${z}" y2="${z}" stroke="#5d6a84"/>${xs != null ? `<line x1="${xs}" x2="${xs}" y1="1" y2="${h - 1}" stroke="#fff" stroke-dasharray="2 3"/>` : ''}</svg>`;
  }
  const OC = {'1': 'ouvre une position', '-1': 'ferme une position'};
  function bet(o) {
    const L = LEAN[o.lean] || LEAN.calm, g = o.gain, p = ok(g) && o.gross ? g / o.gross * 100 : null, tone = sgnOf(p, 2), one = o.legs.length === 1, what = one ? (o.prem > 0 ? 'payés' : 'encaissés') : Math.abs(o.prem) < o.gross * 0.05 ? 'coût presque nul' : `${o.prem > 0 ? 'coût' : 'reçu'} : ${usd(Math.abs(o.prem))}`;
    return `<button type="button" class="bet${sel === o.id ? ' on' : ''}" data-bet="${esc(o.id)}" style="--c:${L[1]}">${payoff(o)}<span class="bt"><b>${esc(nb(o.title))}</b><span>${esc(nb(dot(o.need + (o.exp ? ' le ' + edate(o.exp) : ''))))}</span><small>${ago(o.t)} · ${o.hedged ? 'pari sur la volatilité, couvert' : 'pari ' + L[2]}${o.block ? ' · bloc négocié' : ''}${OC[o.oc] ? ' · ' + OC[o.oc] : ''}${o.liq ? ' · <em class="amb">liquidation</em>' : ''}</small></span>` +
      `<span class="bv"><b>${usd(o.gross)}</b><small>${what}</small></span><span class="bv ${tone}"><b>${ok(g) ? usd(g, true) : '–'}</b><small>${ok(g) ? (o.done ? 'résultat final' : 'pour l\'instant') : 'pas encore de prix'}</small></span></button>`;
  }
  function list() {
    const d = cur(), T = 'Les plus gros paris'; if (!d) return wait(T);
    const n = {}; d.orders.forEach(o => { n[o.lean] = (n[o.lean] || 0) + 1; });
    const F = [['all', 'Tous']].concat(Object.entries(LEAN).filter(([k]) => n[k]).map(([k, x]) => [k, x[0]])); if (!F.some(f => f[0] === pickLean)) pickLean = 'all';
    const L = d.orders.filter(o => pickLean === 'all' || o.lean === pickLean), S = more ? L : L.slice(0, 5);
    return V.card({title: T, right: V.pick('Sens', F, pickLean, 'lean'), help: 'Les ordres d\'au moins 20 000 $ de prime ou 1 million de dollars de valeur, blocs et stratégies regroupés. Le petit dessin montre ce que le pari rapporte (vert) ou perd (rouge) selon le prix du Bitcoin à l\'échéance ; trait blanc : le prix actuel. À droite : l\'argent échangé, puis ce que le pari a gagné ou perdu au prix actuel des options.',
      body: S.length ? `<div class="bets">${S.map(bet).join('')}</div>` + (L.length > 5 ? `<button type="button" class="lk" data-more style="margin-top:10px">${more ? 'Voir moins' : `Voir les ${L.length - 5} suivants`}</button>` : '') : V.empty('Aucun gros pari sur cette période'), foot: d.count ? `${num(d.count)} gros ordre${d.count > 1 ? 's' : ''} sur la période${d.count > d.orders.length ? `, les ${d.orders.length} plus importants sont listés` : ''}.` : ''});
  }
  function record() {
    const d = cur(), T = 'Les gros paris gagnent-ils ?'; if (!d) return wait(T);
    const P = d.past; if (!P) return V.card({title: T, body: V.empty('Pas encore de bilan', 'Il faut au moins cinq gros paris d\'au moins un jour.')});
    const w = P.win / P.n * 100, L = Object.entries(P.lean).filter(([, v]) => v[0] >= 5).sort((a, b) => b[1][0] - a[1][0]), best = [...L].sort((a, b) => b[1][2] - a[1][2])[0];
    return V.card({title: T, right: `<span class="muted small">${num(P.days)} jour${P.days > 1 ? 's' : ''}</span>`, help: 'Tous les ordres d\'au moins 50 000 $ de prime des 30 derniers jours, tenus depuis au moins un jour, comptés comme s\'ils avaient été gardés jusqu\'à aujourd\'hui (ou jusqu\'à l\'échéance). Vendre une option gagne souvent un peu, et perd parfois beaucoup : regarde le total, pas seulement la part de gagnants.',
      read: best && best[1][2] > 0 ? `Ce qui a le mieux marché : les paris <b>${LEAN[best[0]][2]}</b>.` : 'En ce moment, aucune famille de paris ne gagne d\'argent.',
      body: `<div class="ctr">${V.ring(w, {size: 116, color: C.acc, sub: 'gagnants'})}</div><p class="rd ctr">${num(P.n)} paris, <b class="${sgnOf(P.gain)}">${usd(P.gain, true)}</b> au total pour ${usd(P.paid)} de primes.</p>` + V.hbars(L.map(([k, v]) => ({label: LEAN[k][0], sub: `${num(v[0])} paris`, v: v[1] / v[0] * 100, color: LEAN[k][1], txt: `${pc(v[1] / v[0] * 100)}<small class="${sgnOf(v[2])}">${usd(v[2], true)}</small>`})), {max: 100})});
  }

  // ---------- niveaux ----------
  // quadrillage prix × échéance : bleu = les vendeurs d'options freinent, orange = ils accélèrent ; à droite, le total de chaque prix
  function drawGrid(el, s, W, H) {
    const d = s.d, G = d.grid, E = G.exp, small = W < 560, main = d.measured ? d.real : d.usual, tot = new Map(main.strikes.map(k => [k[0], k[1]])), K = G.k.filter(k => tot.has(k)).slice().reverse(), n = K.length;
    if (!n || !E.length) { el.innerHTML = '<div class="vzerr">Pas encore assez de données</div>'; return; }
    const ml = 58, sw = small ? 70 : Math.round(W * 0.24), mt = 26, mb = 6, gw = W - ml - sw - 14, cw = gw / E.length, rh = (H - mt - mb) / n, cell = new Map(G.cells.map(c => [c[0] + '|' + c[1], c[2]])), mx = Math.max(...G.cells.map(c => Math.abs(c[2]))) || 1, tm = Math.max(...K.map(k => Math.abs(tot.get(k)))) || 1, sx = ml + gw + 14, mid = sx + sw / 2;
    const yOf = p => { if (p >= K[0]) return mt; if (p <= K[n - 1]) return H - mb; const i = K.findIndex(k => k <= p), a = K[i - 1], b = K[i]; return mt + (i - 0.5 + (a - p) / (a - b)) * rh; };
    let h = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
    const nth = Math.max(1, Math.ceil(46 / cw)); E.forEach((e, j) => { if (j % nth === 0) h += `<text x="${r1(ml + (j + 0.5) * cw)}" y="16" class="ax" text-anchor="middle">${esc(edate(e))}</text>`; });
    h += `<text x="${r1(mid)}" y="16" class="ax" text-anchor="middle">${small ? 'total' : 'toutes échéances'}</text>`;
    const every = Math.max(1, Math.ceil(15 / rh));
    K.forEach((k, i) => {
      const y = mt + i * rh; if (i % every === 0 && Math.abs(y + rh / 2 - yOf(d.spot)) > 16) h += `<text x="${ml - 8}" y="${r1(y + rh / 2 + 4)}" class="ax" text-anchor="end">${num(k, 0)}</text>`;
      E.forEach((e, j) => { const v = cell.get(e + '|' + k) || 0, a = v ? 0.1 + 0.9 * Math.sqrt(Math.abs(v) / mx) : 0; h += `<rect x="${r1(ml + j * cw + 1)}" y="${r1(y + 0.8)}" width="${r1(cw - 2)}" height="${r1(Math.max(1, rh - 1.6))}" rx="2.5" fill="${v ? (v > 0 ? BRAKE : PUSH) : '#1a2130'}" fill-opacity="${v ? r1(a * 10) / 10 || 0.1 : 0.6}"/>`; });
      const v = tot.get(k), w = Math.abs(v) / tm * (sw / 2 - 2); if (w > 0.4) h += `<rect x="${r1(v > 0 ? mid : mid - w)}" y="${r1(y + 1)}" width="${r1(w)}" height="${r1(Math.max(1, rh - 2))}" rx="2.5" fill="${v > 0 ? BRAKE : PUSH}"/>`;
    });
    h += `<line x1="${r1(mid)}" x2="${r1(mid)}" y1="${mt}" y2="${H - mb}" stroke="#4c5870"/>`;
    const y = r1(yOf(d.spot)); h += `<line x1="${ml}" x2="${W}" y1="${y}" y2="${y}" stroke="#fff" stroke-width="1.5" stroke-dasharray="5 4"/><rect x="0" y="${y - 9}" width="${ml - 5}" height="18" rx="4" fill="#fff"/><text x="${(ml - 5) / 2}" y="${y + 4}" text-anchor="middle" class="pp">${num(d.spot, 0)}</text>`;
    if (main.flip && main.flip < K[0] && main.flip > K[n - 1] && Math.abs(yOf(main.flip) - y) > 4) { const f = r1(yOf(main.flip)), wt = q => { const i = Math.floor((q - mt) / rh); return i >= 0 && i < n ? Math.abs(tot.get(K[i])) : 0; }, low = Math.abs(f - y) < 20 ? f > y : wt(f + 8) < wt(f - 8);                  // le nom se met du côté où il cache le moins
      h += `<line x1="${ml}" x2="${W}" y1="${f}" y2="${f}" stroke="${C.warn}" stroke-width="1.5" stroke-dasharray="2 3"/><text x="${W - 3}" y="${low ? f + 13 : f - 5}" text-anchor="end" class="lb">bascule ${num(main.flip, 0)}</text>`; }
    el.innerHTML = h + '<rect class="hv" fill="none" stroke="#fff" stroke-width="1.5" rx="3" style="display:none"/></svg>';
    const hv = el.querySelector('.hv');
    el.onpointermove = ev => {
      const r = el.getBoundingClientRect(), x = ev.clientX - r.left, i = Math.floor((ev.clientY - r.top - mt) / rh), j = Math.floor((x - ml) / cw); if (i < 0 || i >= n || x < ml) { hv.style.display = 'none'; V.tip(null); return; }
      const k = K[i], one = j >= 0 && j < E.length, v = one ? cell.get(E[j] + '|' + k) || 0 : tot.get(k);
      hv.style.display = ''; hv.setAttribute('x', one ? ml + j * cw : sx); hv.setAttribute('y', mt + i * rh); hv.setAttribute('width', one ? cw : sw); hv.setAttribute('height', rh);
      V.tip(`<div class="hd">${num(k, 0)} $ (${pct((k / d.spot - 1) * 100, 1)})${one ? ' · ' + esc(day(E[j], 'wdm')) : ' · toutes échéances'}</div>${v ? V.tipRow(v > 0 ? BRAKE : PUSH, v > 0 ? 'freine le prix' : 'accélère le prix', usd(Math.abs(v))) : '<div class="r"><span>rien de notable</span></div>'}`, ev.clientX, ev.clientY);
    };
    el.onpointerleave = () => { hv.style.display = 'none'; V.tip(null); };
  }
  const mainOf = d => (d.measured ? d.real : d.usual);
  function grid() {
    const d = cur(), T = 'Freins et accélérateurs'; if (!d) return wait(T); if (!d.grid) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    return V.card({title: T, right: d.measured ? V.state('ok', 'mesuré') : V.state('mid', 'supposé'), help: 'Ceux qui vendent les options se couvrent en achetant et en vendant du Bitcoin. Case bleue : près de ce prix, ils vendent quand ça monte et achètent quand ça baisse, ils freinent. Case orange : ils font l\'inverse, ils accélèrent. Plus la couleur est vive, plus ça pèse. Trait blanc : le prix. ' + (d.measured ? 'Mesuré : le sens vient de tous les échanges de chaque option depuis sa création.' : 'Supposé : en attendant d\'avoir lu tous les échanges, le terminal utilise le calcul le plus répandu.'),
      body: V.slot({h: Math.max(320, Math.min(560, 40 + d.grid.k.length * 15)), draw: drawGrid, d, aria: 'Effet des options à chaque prix et à chaque échéance'}) + sq([[BRAKE, 'freine le prix'], [PUSH, 'accélère le prix']])});
  }
  function now2() {
    const d = cur(), T = 'Et si le prix bouge ?'; if (!d) return wait(T); const m = d.grid && mainOf(d); if (!m) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const br = m.total >= 0, F = m.flows || [], row = (f, k, s) => { const v = f[k], good = s > 0 ? v < 0 : v > 0; return {label: `${s > 0 ? '+' : '−'}${num(f.pct, 0)} %`, sub: fp(d.spot * (1 + s * f.pct / 100)), v, color: good ? BRAKE : PUSH, txt: `${v >= 0 ? 'achètent' : 'vendent'}<small>${usd(Math.abs(v))}</small>`}; };
    const near = m.flip && Math.abs(m.flip / d.spot - 1) < 0.15, flat = !F.some(f => Math.abs(f.up) + Math.abs(f.down) >= 1e5);
    return V.card({title: T, cls: br && !flat ? 'tacc' : '', help: 'Ce que les vendeurs d\'options devraient acheter ou vendre en Bitcoin pour rester couverts si le prix bougeait d\'un coup. En bleu : contre le mouvement, il freine. En orange : dans le sens du mouvement, il accélère.',
      read: flat ? 'Au prix actuel, les options ne pèsent presque pas sur le Bitcoin.' : `Au prix actuel, les vendeurs d'options <b>${br ? 'freinent' : 'accélèrent'}</b> les mouvements${near ? ` ; ça s'inverse vers <b>${num(m.flip, 0)}</b>` : ''}.`, body: V.hbars([...F].reverse().map(f => row(f, 'up', 1)).concat(F.map(f => row(f, 'down', -1))), {div: true, cls: 'mvr'}) +
        `<div class="sts s2">${V.stat({label: 'Freins', value: m.brakes.length ? num(m.brakes[0], 0) : '–', sub: m.brakes.slice(1).map(k => num(k, 0)).join(', ') || 'aucun autre', help: 'Les prix où les vendeurs d\'options freinent le plus : le Bitcoin peut y ralentir.'})}${V.stat({label: 'Accélérateurs', value: m.accels.length ? num(m.accels[0], 0) : '–', sub: m.accels.slice(1).map(k => num(k, 0)).join(', ') || 'aucun autre', help: 'Les prix où ils accélèrent le plus : un passage peut y être brutal.'})}</div>`,
      foot: 'Un effet calculé. Sur les données testées, il n\'a pas prouvé à lui seul qu\'il fait bouger le prix.'});
  }
  function truthLines(d, both) {                                         // supposé (gris) et, une fois mesurée, la vraie position (bleu)
    const x = d.usual.curve.map(p => p[0]), i = x.findIndex(p => p >= d.spot), S = [{name: 'Supposé', color: '#7c879d', dash: '5 4', y: d.usual.curve.map(p => p[1])}];
    if (both) S.push({name: 'Mesuré', color: C.acc, y: d.real.curve.map(p => p[1])});
    return V.slot({h: 210, x, time: false, xt: V.ticks(x[0], x[x.length - 1], 6).map(t => ({t, l: num(t, 0)})), zero: true, ends: false, fmtY: v => usd(v), fmtX: p => `Si le Bitcoin était à ${num(p, 0)} $`, series: S, vrefs: [{x: x[Math.max(0, i)], label: 'prix', color: '#fff'}], aria: 'Effet total des options selon le prix' + (both ? ' : supposé et mesuré' : ', supposé')}) +
      V.legend((both ? [[C.acc, 'Mesuré sur les échanges']] : []).concat([['#7c879d', 'Supposé (calcul habituel)', 1]]));
  }
  function truth() {
    const d = cur(), T = 'Ce qu\'on suppose, ce qu\'on mesure'; if (!d) return wait(T); if (!d.real || !d.usual) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    if (!d.measured) return V.card({title: T, help: 'Le calcul le plus répandu suppose que les professionnels ont acheté tous les calls et vendu tous les puts. Ici, le terminal lit chaque échange de chaque option et regarde qui était pressé d\'acheter ou de vendre.', read: `Le terminal lit l'histoire de chaque option pour mesurer ce que les vendeurs ont en main. <b>${pc(d.known * 100)}</b> du poids total est déjà lu ; à ${pc(d.enough * 100)}, la mesure remplace la supposition.`,
      body: `<div class="pgb big"><i style="width:${r1(d.known * 100)}%"></i><u style="left:${r1(d.enough * 100)}%"></u></div>` + truthLines(d, false), foot: 'En attendant, le terminal garde le calcul habituel. La première lecture prend environ une demi-heure.'});
    const diff = (d.real.total >= 0) !== (d.usual.total >= 0);
    return V.card({title: T, help: 'Le calcul le plus répandu suppose que les professionnels ont acheté tous les calls et vendu tous les puts (courbe grise). Le terminal, lui, a lu chaque échange de chaque option encore vivante et compté de quel côté était le pressé : c\'est la courbe bleue. Au-dessus de zéro, ils freinent ; en dessous, ils accélèrent.', read: diff ? `Au prix actuel, le calcul habituel dit « ${d.usual.total >= 0 ? 'frein' : 'accélérateur'} ». Les échanges réels disent <b>« ${d.real.total >= 0 ? 'frein' : 'accélérateur'} »</b>.` : `Les deux disent « ${d.real.total >= 0 ? 'frein' : 'accélérateur'} » au prix actuel.`,
      body: truthLines(d, true), foot: `${pc(d.known * 100)} du poids des options est mesuré, le reste est laissé de côté.`});
  }
  function etf() {
    const d = cur(), T = 'Où sont empilées les options ?'; if (!d) return wait(T); if (!d.grid) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const I = d.ibit, st = d.spot > 20000 ? 1000 : 100, G = new Map(), A = I ? I.deribitStrikes : (d.usual.strikes.forEach(s => { const k = Math.round(s[0] / st) * st; G.set(k, (G.get(k) || 0) + s[3]); }), [...G].map(([k, v]) => [k, v, 0])), B = new Map((I ? I.strikes : []).map(s => [s[0], s[1] + s[2]])), keys = [...new Set(A.map(a => a[0]).concat([...B.keys()]))].filter(k => Math.abs(k / d.spot - 1) <= 0.2).sort((a, b) => a - b), da = new Map(A.map(a => [a[0], a[1] + a[2]])), sum = keys.map(k => (da.get(k) || 0) + (B.get(k) || 0)), top = keys[sum.indexOf(Math.max(...sum))], ip = keys.findIndex(k => k > d.spot);
    return V.card({title: T, help: 'Nombre d\'options encore ouvertes à chaque prix, en Bitcoins : chez Deribit, et sur l\'ETF Bitcoin de BlackRock à la bourse de New York (converti en prix du Bitcoin ; positions de la veille au soir). Un gros tas attire souvent le regard, mais ne dit pas dans quel sens il pousse.', read: `Le plus gros tas autour du prix : <b>${num(top, 0)} $</b>.${I ? ` L'ETF de BlackRock pèse <b>${pc(I.oi / (I.oi + I.deribit) * 100)}</b> du total des deux.` : ''}`,
      body: V.slot({type: 'bars', h: 210, stack: true, x: keys.map(k => num(k / 1000, k % 1000 ? 1 : 0) + 'k'), groups: [{name: 'Deribit', color: '#338ced', y: keys.map(k => da.get(k) || 0)}].concat(I ? [{name: 'ETF BlackRock', color: '#d28e05', y: keys.map(k => B.get(k) || 0)}] : []), fmtY: v => num(v, 0), fmtTip: v => num(v, 0) + ' BTC', fmtX: (q, i) => 'Autour de ' + num(keys[i], 0) + ' $', vrefs: [{i: ip < 0 ? null : ip, label: 'prix', color: '#fff'}], aria: T}) + (I ? V.legend([]).replace('</div>', '<span><i style="background:#338ced"></i>Deribit</span><span><i style="background:#d28e05"></i>ETF BlackRock (IBIT)</span></div>') : ''),
      foot: I ? `ETF : ${I.t ? 'cours du ' + day(I.t, 'full') : 'dernière séance'}, en Bitcoins` : 'L\'ETF de BlackRock n\'est pas encore lu' + (d.ibitError && !/pas encore/.test(d.ibitError) ? ` (${esc(d.ibitError)})` : '')});
  }

  // ---------- amplitude ----------
  let far = '30';
  function cone() {
    const d = cur(), T = 'Jusqu\'où peut-il aller ?'; if (!d) return wait(T); if (!d.cone) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const n = +far, P = d.path.filter(p => p[0] > now() - n * D), Q = d.cone.filter(c => c[0] <= now() + (n + 0.6) * D), t0 = P.length ? P[P.length - 1][0] : now(), x = P.map(p => p[0]).concat(Q.map(c => c[0])), m = Math.max(0, P.length - 1), pad = Array(m).fill(null), at = i => pad.concat([d.spot], Q.map(c => c[i])), L = Q[Q.length - 1], R = d.ranges[far] || (L ? [L[1], L[2], L[4], L[5]] : null);
    return V.card({title: T, right: V.pick('Horizon', [['7', '7 jours'], ['30', '30 jours'], ['90', '3 mois']], far, 'far'), help: 'Le prix des options contient l\'idée que le marché se fait des mouvements à venir. Zone foncée : 5 fois sur 10 à l\'intérieur ; zone claire : 8 fois sur 10. Ce n\'est pas une direction, c\'est une largeur.',
      read: R ? `Dans ${n === 90 ? '3 mois' : n + ' jours'}, les options voient le Bitcoin <b>8 fois sur 10 entre ${num(R[0], 0)} et ${num(R[3], 0)} $</b>.` : '',
      body: V.slot({h: 290, x, fmtY: v => num(v, 0), fmtX: t => day(t, 'wdm'), series: [{name: 'Bitcoin', color: C.line, end: false, y: P.map(p => p[3]).concat(Q.map(() => null))}, {name: 'Au milieu', color: C.acc, dash: '6 4', y: at(3)}], ranges: [{lo: at(1), hi: at(5), color: C.acc, op: 0.13}, {lo: at(2), hi: at(4), color: C.acc, op: 0.24}], vrefs: [{x: t0, label: 'maintenant'}],
        tip: i => (i < P.length || !Q[i - P.length] ? '' : (c => `<div class="r"><span>5 fois sur 10</span><b>${num(c[2], 0)} à ${num(c[4], 0)}</b></div><div class="r"><span>8 fois sur 10</span><b>${num(c[1], 0)} à ${num(c[5], 0)}</b></div>`)(Q[i - P.length])), aria: 'Prix du Bitcoin et fourchette attendue par les options'}) + sq([['rgba(67,134,247,.5)', '5 fois sur 10'], ['rgba(67,134,247,.2)', '8 fois sur 10']])});
  }
  const DAYS = [['1', '1 jour'], ['3', '3 j'], ['7', '7 j'], ['14', '14 j'], ['30', '30 j'], ['90', '3 mois']];
  const spotNow = () => { const d = cur() || data.amplitude; return (d && d.spot) || (state && state.spot) || null; };
  function chance() {
    const d = cur(), T = 'Quelles chances de toucher ce prix ?'; if (!d) return wait(T); if (!d.grid) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    if (!ok(calc.price)) { calc.price = Math.round(d.spot * 1.05 / 500) * 500; ask(); }
    const o = calc.out, lo = Math.round(d.spot * 0.6 / 100) * 100, hi = Math.round(d.spot * 1.5 / 100) * 100;
    return V.card({title: T, cls: 'tacc', help: 'Toucher : passer par ce prix au moins une fois avant la date. Le terminal part du prix des options, puis corrige avec ce qui est arrivé depuis mars 2021 : les options exagèrent presque toujours.',
      body: `<div class="calc"><label>Prix <input type="number" id="opPrice" step="100" value="${esc(calc.price)}" inputmode="numeric"></label><input type="range" id="opSlide" min="${lo}" max="${hi}" step="100" value="${esc(calc.price)}" aria-label="Prix visé"><div class="ctr">${V.pick('Avant', DAYS, String(calc.days), 'days')}</div></div><div id="opOut">${answer(o)}</div>`});
  }
  function answer(o) {
    if (!o) return V.load('Calcul…'); if (o.error) return V.empty('Pas de réponse', o.error);
    const p = Math.min(99, o.lived * 100), w = p < 5 ? 'Très improbable' : p < 20 ? 'Peu probable' : p < 45 ? 'Possible' : p < 65 ? 'Une chance sur deux' : p < 85 ? 'Probable' : 'Très probable';
    return `<div class="ctr">${V.ring(p, {size: 132, color: o.up ? C.up : C.dn, sub: 'de chances'})}<div class="gw mid">${w}</div></div><p class="rd ctr">Le prix des options dit <b>${pc(o.touch * 100)}</b>. Depuis 2021, quand elles ont dit ça, c'est arrivé <b>${pc(p)}</b> du temps.</p><p class="rd ctr muted">Et finir ${o.up ? 'au-dessus' : 'en dessous'} à cette date : ${pc(o.end * 100)}.</p>`;
  }
  function ask() {
    clearTimeout(calc.wait); const id = ++calc.id;
    calc.wait = setTimeout(async () => {
      try { const r = await LT.api(`/api/options?part=touche&price=${encodeURIComponent(calc.price)}&t=${Math.round(now() + calc.days * D)}`); if (id !== calc.id) return; calc.out = r.ok ? r.d : {error: r.why}; } catch (e) { if (id !== calc.id) return; calc.out = {error: e.message}; }
      const el = box && box.querySelector('#opOut'); if (el) { el.innerHTML = answer(calc.out); V.paint(el); }
    }, 160);
  }
  function table() {
    const d = cur(), T = 'Chances de toucher, prix par prix'; if (!d) return wait(T); if (!d.grid) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const rows = [...d.grid].sort((a, b) => b[0] - a[0]), tint = (p, up) => `background:color-mix(in srgb, ${up ? C.up : C.dn} ${Math.round(6 + Math.min(1, p) * 74)}%, #161c28)`, line = `<tr class="mid"><th>${num(d.spot, 0)}</th><td colspan="${d.dates.length}">prix actuel</td></tr>`; let put = false, h = '';
    rows.forEach(([k, R]) => { const up = k > d.spot; if (!up && !put) { h += line; put = true; } h += `<tr><th>${num(k, 0)}<small>${pct((k / d.spot - 1) * 100, 0)}</small></th>${R.map(([a, b], i) => `<td style="${tint(b, up)}" data-help="${esc(`Toucher ${num(k, 0)} $ avant le ${day(d.dates[i], 'dm')} : ${pc(b * 100)} de chances. Les options annoncent ${pc(a * 100)}.`)}">${b < 0.01 ? '<1' : num(Math.min(99, b * 100), 0)}</td>`).join('')}</tr>`; });
    return V.card({title: T, read: 'En pourcentage, corrigé par ce qui est arrivé depuis 2021.', help: 'Chaque case : les chances que le Bitcoin passe par ce prix au moins une fois avant cette date. Survole une case pour voir aussi ce qu\'annoncent les options, avant correction.', body: `<div class="scx"><table class="tch"><tr><th></th>${d.dates.map(t => `<th>${esc(day(t, 'dm'))}</th>`).join('')}</tr>${h}</table></div>`});
  }
  function calm() {
    const d = cur(), T = 'Le marché attend-il du mouvement ?'; if (!d) return wait(T); if (!d.grid) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const v = d.dvol, dayMove = d.iv30 / Math.sqrt(365), r = v ? low(v.rank) : null, word = r == null ? '' : r < 20 ? 'très calme' : r < 40 ? 'plutôt calme' : r < 60 ? 'normal' : r < 80 ? 'plutôt agité' : 'très agité', gap = ok(d.real30) ? d.iv30 - d.real30 : null, F = d.fear;
    return V.card({title: T, help: 'La volatilité : l\'ampleur des mouvements que les options font payer, sur un an. Divisée par la racine de 365, elle donne le mouvement d\'une journée ordinaire.', read: `Les options font payer <b>± ${num(dayMove, 1)} % par jour</b>${word ? ` : ${word} par rapport à l'année écoulée` : ''}.`,
      body: (v ? V.scale(r, {left: 'le plus calme de l\'année', right: 'le plus agité', txt: pc(r)}) + V.slot({h: 96, x: v.series.map(s => s[0]), y: null, series: [{name: 'Volatilité attendue', color: C.acc, area: true, y: v.series.map(s => s[1])}], fmtY: q => num(q, 0) + ' %', fmtX: t => day(t, 'dmy'), aria: 'Volatilité attendue sur un an'}) : '') +
        (ok(gap) ? `<p class="rd" style="margin-top:8px">Le Bitcoin a vraiment bougé de <b>± ${num(d.real30 / Math.sqrt(365), 1)} % par jour</b> depuis un mois : les options sont <b>${Math.abs(gap) < 5 ? 'au juste prix' : gap > 0 ? 'chères' : 'bon marché'}</b>.</p>` : '') +
        (F && ok(F.put) ? `<div class="qh">Le prix de la peur, à 30 jours</div>${V.hbars([{label: 'Se protéger de −10\u00a0%', v: F.put, color: C.dn, txt: fp(F.put)}, {label: 'Parier sur +10\u00a0%', v: F.call, color: C.up, txt: fp(F.call)}])}<p class="rd" style="margin-top:7px">${F.ratio > F.fair * 1.15 ? 'La protection coûte plus cher que la normale : <b>le marché a peur</b>.' : F.ratio < F.fair * 0.9 ? 'Les paris à la hausse coûtent plus cher que la normale : <b>le marché a envie de monter</b>.' : 'Ni peur ni euphorie : les deux sont à leur prix.'}</p>` : '')});
  }
  function honest() {
    const d = cur(), T = 'Peut-on croire les options ?'; if (!d) return wait(T); if (!d.held) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const N = {'1': 'Sur 1 jour', '7': 'Sur 7 jours', '30': 'Sur 30 jours'}, L = ['1', '7', '30'].filter(k => d.held[k]);
    return V.card({title: T, help: `Mesuré tous les jours du ${day(Date.parse(d.since), 'dmy')} au ${day(Date.parse(d.until), 'dmy')} : part des fois où le prix a fini dans la fourchette annoncée. Trait blanc : 68 %, ce que les options promettent. Périodes vraiment séparées : ${L.map(k => num(d.held[k][1])).join(', ')}.`, read: 'Elles voient <b>trop large</b> : le Bitcoin reste dans leur fourchette plus souvent que promis.',
      body: V.hbars(L.map(k => ({label: N[k], sub: `${num(d.held[k][0])} jours testés`, v: d.held[k][2], mark: 68.3, markText: 'promis : 68 %', color: C.acc, txt: pc(d.held[k][2])})), {max: 100}), foot: 'Trait blanc : ce que promettent les options (68 %). C\'est pourquoi le terminal corrige toutes les chances affichées ici.'});
  }

  // ---------- échéances ----------
  function dates() {
    const d = cur(), T = 'Ce qui expire, et quand'; if (!d) return wait(T); if (!d.list) return V.card({title: T, body: V.empty('Le carnet des options n\'est pas encore lu')});
    const by = new Map(), add = (t, k, v) => { const q = Math.floor(t / D); if (!by.has(q)) by.set(q, {t, c: 0, p: 0, i: 0, e: null}); by.get(q)[k] += v; };
    d.list.forEach(e => { const n = e.calls + e.puts || 1; add(e.t, 'c', e.usd * e.calls / n); add(e.t, 'p', e.usd * e.puts / n); by.get(Math.floor(e.t / D)).e = e; }); (d.ibit || []).forEach(([t, c, p]) => add(t, 'i', (c + p) * d.spot));
    const L = [...by.values()].filter(x => x.t < now() + 400 * D).sort((a, b) => a.t - b.t), big = [...L].sort((a, b) => b.c + b.p + b.i - a.c - a.p - a.i)[0], hasI = L.some(x => x.i > 0);
    return V.card({title: T, help: 'Valeur en dollars des Bitcoins visés par les options qui expirent ce jour-là. Deribit : 8 h UTC. ETF de BlackRock : fin de séance à New York.', read: `La plus grosse : <b>${esc(day(big.t, 'wdm'))}</b>, ${usd(big.c + big.p + big.i)}, ${until(big.t)}.`,
      body: V.slot({type: 'bars', h: 240, stack: true, x: L.map(x => day(x.t, x.t > now() + 300 * D ? 'my' : 'dm')), groups: [{name: 'Calls (Deribit)', color: C.up, y: L.map(x => x.c)}, {name: 'Puts (Deribit)', color: C.dn, y: L.map(x => x.p)}].concat(hasI ? [{name: 'ETF BlackRock', color: '#d28e05', y: L.map(x => x.i)}] : []), fmtY: v => usd(v), fmtX: (q, i) => day(L[i].t, 'dmy') + ' · ' + until(L[i].t), aria: T}) +
        `<div class="lg"><span><i style="background:${C.up}"></i>Calls (Deribit)</span><span><i style="background:${C.dn}"></i>Puts (Deribit)</span>${hasI ? '<span><i style="background:#d28e05"></i>ETF BlackRock</span>' : ''}</div>`});
  }
  function next() {
    const d = cur(), T = 'Les prochaines chez Deribit'; if (!d) return wait(T); if (!d.list) return '';
    const L = d.list.filter(e => e.days > 0), S = L.slice(0, 1).concat([...L.slice(1)].sort((a, b) => b.usd - a.usd).slice(0, 5)).sort((a, b) => a.t - b.t);           // la prochaine, puis les cinq plus grosses
    return V.card({title: T, help: 'Quand des options expirent, leurs vendeurs n\'ont plus rien à couvrir : l\'effet de frein ou d\'accélérateur qu\'elles avaient disparaît d\'un coup. « Max pain » : le prix où le plus d\'options finissent sans valeur.',
      body: `<div class="xps">${S.map(e => { const g = e.gamma >= 0; return `<div class="xp"><div class="xph"><b>${esc(day(e.t, 'wdm'))}</b><small>${until(e.t)}</small></div><div class="xpv">${usd(e.usd)}</div>${V.seg([{label: 'Calls', v: e.calls, color: C.up}, {label: 'Puts', v: e.puts, color: C.dn}], {legend: false})}<div class="kv"><span>${g ? 'Frein' : 'Accélérateur'} qui disparaît</span><b>${pc(e.share * 100)}</b></div><div class="kv"><span>Max pain</span><b>${e.pain ? num(e.pain, 0) : '–'}<small class="muted"> ${e.pain ? pct((e.pain / d.spot - 1) * 100, 0) : ''}</small></b></div></div>`; }).join('')}</div>`});
  }
  function pain() {
    const d = cur(), T = 'Le max pain attire-t-il le prix ?'; if (!d) return wait(T); if (!d.pain) return '';
    const N = {'24': '24 heures avant', '6': '6 heures avant', '2': '2 heures avant'}, L = ['24', '6', '2'].filter(k => d.pain[k]), n = L.length ? d.pain[L[0]][1] : 0;
    return V.card({title: T, cls: 'spread', right: V.state('mid', 'non prouvé'), help: `Mesuré sur ${n} vraies échéances de novembre et décembre 2026 : le prix s'est-il rapproché du max pain entre ce moment et l'échéance ? Trait blanc : 50 %, une pièce lancée en l'air.`, read: 'On lit partout que oui. Sur les échéances mesurées, <b>c\'est pile ou face</b>.', body: V.hbars(L.map(k => ({label: N[k], sub: `${d.pain[k][0]} fois sur ${d.pain[k][1]}`, v: d.pain[k][0] / d.pain[k][1] * 100, mark: 50, markText: 'hasard : 50 %', color: C.acc, txt: pc(d.pain[k][0] / d.pain[k][1] * 100)})), {max: 100}), foot: 'Part des fois où le prix s\'est rapproché du max pain. Trait blanc : le hasard.'});
  }

  // ---------- page ----------
  const PARTS = {
    flux: [['c4', 'tilt', tilt], ['c8', 'flow', flow], ['c4', 'fams', fams], ['c4', 'when', when], ['c4', 'vol', vol], ['', 'proof', proof]],
    paris: [['', 'map', map], ['c8', 'list', list], ['c4', 'record', record]],
    niveaux: [['c8', 'grid', grid], ['c4', 'now2', now2], ['c6', 'truth', truth], ['c6', 'etf', etf]],
    amplitude: [['c8', 'cone', cone], ['c4', 'chance', chance], ['c7 r2', 'table', table], ['c5', 'calm', calm], ['c5', 'honest', honest]],
    echeances: [['', 'dates', dates], ['c8', 'next', next], ['c4', 'pain', pain]]};
  function head() {
    const s = state, old = s && s.tradeT && now() - s.tradeT > 9e5;
    const chip = err ? `<span class="tg amb" title="${esc(err)}">lecture en retard, nouvel essai…</span>` : !s ? '' : old ? `<span class="tg amb">dernier échange lu ${ago(s.tradeT)}</span>` : s.tradeT ? `<span class="tg" data-help="Échanges de Deribit relus toutes les 20 secondes et carnet toutes les minutes quand cette page est ouverte ; toutes les 5 minutes sinon."><i class="dot" style="background:${C.up}"></i>en direct</span>` : '';
    return `<div class="ph"><h1>Options</h1><span class="s">${SUB[tab]} · BTC</span><div class="rt"><a class="lk" href="/docs/guide_gamma.pdf" target="_blank" rel="noopener" title="Les options du Bitcoin expliquées en dix pages d'images">Guide</a>${chip}${tab === 'flux' || tab === 'paris' ? V.pick('Période', WIN, win, 'owin') : ''}</div></div><div class="tabs" role="tablist">${TABS.map(([k, n]) => `<button type="button" role="tab" data-otab="${k}" class="${k === tab ? 'on' : ''}" aria-selected="${k === tab}">${n}</button>`).join('')}</div>`;
  }
  function note() {
    const s = state, E = []; if (!s) return err && !cur() ? `<p class="bnr">${icon('info', 16)}${esc(err)}</p>` : '';
    if (s.error) E.push(`Deribit ne répond pas comme prévu (${s.error}). Le terminal réessaie tout seul.`);
    if (s.left > 1) E.push(`${s.days < 30 ? 'Première lecture' : 'Lecture'} des archives : ${s.days} jour${s.days > 1 ? 's' : ''} sur ${s.days + s.left}. Les chiffres se complètent tout seuls.${s.past && s.past.error ? ` (${s.past.error})` : ''}`);
    return V.fine(E.map(t => `<p class="bnr">${icon('info', 16)}${esc(t)}</p>`).join(''));
  }
  let shown = '', stamp = '';
  function put(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el || (!force && el.matches(':hover') && el.querySelector('.vz:hover'))) return;                       // la souris lit une valeur : pas de dessin dessous
    if (!force && k === 'chance' && el.contains(document.activeElement)) return;                                                                                       // on est en train d'écrire un prix
    let h; try { h = fn(); } catch (e) { LT.showErr(e, 'page Options'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const id = h.replace(/data-vz="\d+"/g, '') + (/data-vz=/.test(h) ? stamp : ''); if (sig[k] === id && !force) return;
    sig[k] = id; V.swap(el, h, force);
  }
  function render(force) {
    if (!box || !on) return;
    const neu = shown !== tab;
    if (neu) { box.innerHTML = `<div data-part="head"></div><div data-part="note"></div><div class="gr">${PARTS[tab].map(([c, k]) => `<div class="${c}" data-part="${k}"></div>`).join('')}</div>`; Object.keys(sig).forEach(k => delete sig[k]); shown = tab; }
    const d = cur(); stamp = key() + (d ? d._at : '') + sel;
    put('head', head, force); put('note', note, force);
    const tb = (neu || force) && box.querySelector('.tabs'), cu = tb && tb.querySelector('.on'); if (cu && tb.scrollWidth > tb.clientWidth) tb.scrollLeft = cu.offsetLeft - (tb.clientWidth - cu.offsetWidth) / 2;
    PARTS[tab].forEach(([, k, fn]) => put(k, fn, force));
  }
  async function pull() {
    clearTimeout(timer); if (!on) return;
    const id = ++seq, k = key(), part = tab; let next = 20;
    try {
      const r = await LT.api(`/api/options?part=${part}&h=${win}`); if (id !== seq || !on) return;
      if (r.ok) { r.d._at = Date.now(); state = r.state; const empty = part === 'flux' ? !r.d.n : part === 'paris' ? !r.d.count && !r.d.map.length : !Object.keys(r.d).length; data[k] = r.d; err = ''; next = empty ? 4 : part === 'amplitude' || part === 'echeances' ? 60 : state.left > 1 ? 8 : 20; } else { err = r.why || 'options indisponibles'; next = 60; }
    } catch (e) { if (id !== seq || !on) return; err = e.message; next = 8; }
    render(); timer = setTimeout(pull, next * 1000);
  }
  function choose(t) { tab = TABS.some(x => x[0] === t) ? t : 'flux'; keep(KEY, tab); render(); pull(); }
  function init(lt, el) {
    LT = lt; box = el; if (!box) return;
    box.addEventListener('click', e => {
      const q = s => e.target.closest(s);
      if (q('[data-otab]')) { choose(q('[data-otab]').dataset.otab); box.parentElement.scrollTop = 0; }
      else if (q('[data-owin]')) { win = q('[data-owin]').dataset.owin; keep(KWIN, win); sel = null; more = false; render(true); pull(); }
      else if (q('[data-lean]')) { pickLean = q('[data-lean]').dataset.lean; more = false; put('list', list, true); }
      else if (q('[data-deep]')) { q('[data-deep]').disabled = true; LT.api('/api/options/depth', {days: +q('[data-deep]').dataset.deep}).then(r => { if (r.ok) state = r.state; else err = r.why; render(true); }).catch(x => { err = x.message; render(true); }); }
      else if (q('[data-more]')) { more = !more; put('list', list, true); }
      else if (q('[data-far]')) { far = q('[data-far]').dataset.far; put('cone', cone, true); }
      else if (q('[data-days]')) { calc.days = +q('[data-days]').dataset.days; put('chance', chance, true); ask(); }
      else if (q('[data-bet]')) {
        const b = q('[data-bet]'), id = b.dataset.bet; sel = String(sel) === id ? null : (cur().orders.find(o => String(o.id) === id) || {}).id;
        box.querySelectorAll('.bet').forEach(x => x.classList.toggle('on', x.dataset.bet === String(sel))); const m = box.querySelector('[data-part="map"] .vz'); if (m && m._mark) { m._mark(sel); if (sel != null) m.scrollIntoView({block: 'nearest', behavior: 'smooth'}); }
      }
    });
    box.addEventListener('input', e => {
      if (e.target.id !== 'opPrice' && e.target.id !== 'opSlide') return;
      const v = parseFloat(e.target.value); if (!(v > 0)) return; calc.price = v;
      const o = box.querySelector(e.target.id === 'opPrice' ? '#opSlide' : '#opPrice'); if (o) o.value = v; ask();
    });
  }
  function show(sub) { on = true; shown = ''; if (sub && TABS.some(x => x[0] === sub)) tab = sub; render(); pull(); }
  return {init, show, hide: () => { on = false; clearTimeout(timer); }, _: {tiltPos, tiltWord, payoff, bet, drawMap, drawGrid, answer, set: o => { if (o.LT) LT = o.LT; if (o.tab) tab = o.tab; if (o.win) win = o.win; if (o.d) data[key()] = o.d; if ('state' in o) state = o.state; if ('out' in o) calc.out = o.out; if ('price' in o) calc.price = o.price; }, part: k => Object.values(PARTS).flat().find(p => p[1] === k)[2](), head, note, PARTS}};
})();
if (typeof module !== 'undefined') module.exports = Opt;
