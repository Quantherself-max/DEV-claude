// Page « Macro » (V69) : une seule page pour l'ancienne Macro, « Biais & probabilités » et la dominance. Six onglets, une question chacun.
//   Synthèse             le vent macro, ce que le Bitcoin a fait après un vent pareil, les scénarios, les prochains rendez-vous
//   Actualité            V74 : les nouvelles importantes en direct, crypto par crypto, avec ce que le prix a fait autour (/api/news)
//   Calendrier           ce qui arrive, ce qui est sorti, et l'effet habituel sur le Bitcoin
//   Économie et Fed      le taux attendu, croissance et inflation, récession, prévisions, dernier communiqué
//   Marchés              la semaine ou le mois, ce qui suit le Bitcoin, le sentiment, Bitcoin ou altcoins
//   Tendance             biais et probabilités de la paire choisie
// Données : /api/macroweek et /api/macromonth (bilan choisi), /api/analysis (macro du moment, biais, dominance), reçue par onAnalysis().
var Macro = (() => {                                                     // rechargeable (voir app.js, loadMissing)
  'use strict';
  const V = VIZ, {C, esc, ok, num, sgn, pct, pc, val, evName, day, until, ago, icon} = V;
  const TABS = [['sum', 'Synthèse'], ['news', 'Actualité'], ['cal', 'Calendrier'], ['eco', 'Économie et Fed'], ['market', 'Marchés'], ['trend', 'Tendance']];
  const KEY = 'lt.macroTab', WEEK = 6048e5, D = 864e5;
  const SIDE = {'1': 'favorable', '0': 'neutre', '-1': 'défavorable'};
  let LT = null, box = null, on = false, tab = 'sum', per = 'w', an = null, timer = null;
  const list = {w: null, m: null}, want = {w: '', m: ''}, rep = {w: null, m: null}, err = {w: '', m: ''}, seq = {w: 0, m: 0}, sig = {};
  try { tab = TABS.some(t => t[0] === localStorage.getItem(KEY)) ? localStorage.getItem(KEY) : 'sum'; } catch (e) { tab = 'sum'; }
  const cur = () => rep[per], base = s => String(s || '').replace('USDT', ''), cap = s => (s ? s[0].toUpperCase() + s.slice(1) : ''), low = s => (/^Fed\b/.test(s) ? s : s.charAt(0).toLowerCase() + s.slice(1));
  const tone = (v, z = 0) => (!ok(v) || Math.abs(v) <= z ? '' : v > 0 ? 'up' : 'dn'), clamp = (v, a, b) => Math.max(a, Math.min(b, v)), wait = t => V.card({title: t, body: V.load()});
  const sq = L => `<div class="lg">${L.map(([c, n, op]) => `<span><i style="background:${c}${op ? `;opacity:${op}` : ''}"></i>${n}</span>`).join('')}</div>`;      // légende d'aplats
  const isNow = () => !cur() || cur().current !== false, mac = () => (an && an.macro) || {}, mv = (v, z) => `<b class="${tone(v, z)}">${pct(v)}</b>`;
  const fr = s => String(s == null ? '' : s).replace(/(\d)\.(\d)/g, '$1,$2');
  const weekName = k => { const s = Date.parse(k + 'T00:00:00Z'); return `${day(s, 'dm')} au ${day(s + 6 * D, 'dm')}`; };
  const fed = () => (per === 'm' && rep.m && rep.m.fed) || (rep.w && rep.w.view && rep.w.view.fed) || (rep.m && rep.m.fed) || {};
  const regime = () => (per === 'm' && rep.m && rep.m.regime) || (rep.w && rep.w.view && rep.w.view.regime) || (rep.m && rep.m.regime) || {};

  // ---------- synthèse ----------
  // position sur la jauge : ses cinq cases suivent les seuils du moteur (0,75 et 2)
  const windPos = s => (!ok(s) ? null : Math.sign(s) * (Math.abs(s) < 0.75 ? Math.abs(s) / 0.75 * 19 : Math.abs(s) < 2 ? 21 + (Math.abs(s) - 0.75) / 1.25 * 38 : Math.min(98, 61 + (Math.abs(s) - 2) / 3 * 37)));
  function wind() {
    const r = cur(), v = (r && r.verdict) || {}, P = v.parts || []; if (!r) return wait('Vent macro');
    if (!v.label) return V.card({title: 'Vent macro', body: V.empty('Pas encore de chiffres officiels', 'Le terminal réessaie toutes les 3 heures.')});
    const say = s => P.filter(p => Math.sign(p.score) === s).map(p => low(p.title)).join(', '), a = say(1), b = say(-1), k = v.score >= 0.75 ? 'up' : v.score <= -0.75 ? 'dn' : 'mid';
    return V.card({title: 'Vent macro', cls: 't' + k, right: `<span class="muted small">${esc(per === 'w' ? weekName(r.week) : cap(r.label))}</span>`,
      help: 'Le décor économique est-il bon ou mauvais pour les actifs à risque comme le Bitcoin ? Sept thèmes, chacun jugé avec les règles classiques des économistes : il soutient, il freine, ou il est neutre.',
      body: `<div class="ctr">${V.gauge(windPos(v.score), {left: 'défavorable', right: 'favorable', word: v.label})}<div class="gw ${k}">${esc(cap(v.label))}</div></div>` +
        `<p class="rd ctr">${[a && `Pousse : <b class="up">${esc(a)}</b>.`, b && `Freine : <b class="dn">${esc(b)}</b>.`].filter(Boolean).join(' ') || 'Rien ne pousse ni ne freine vraiment.'}</p>` +
        V.hbars(P.map(p => ({label: p.title, v: p.score, txt: p.score > 0 ? 'soutient' : p.score < 0 ? 'freine' : '<span class="muted">neutre</span>', help: fr(p.read)})), {div: true, max: 1}), foot: `${V.point()} un thème pour savoir pourquoi.`});
  }
  function cone() {
    const T = 'Et le Bitcoin, à moyen terme ?', r = cur(), I = r && r.impact; if (!r) return wait(T);
    if (!I || !I.past || I.past.length < 10 || !I.price) return V.card({title: T, body: V.empty('Mesure pas encore prête', 'Il faut l\'historique du Bitcoin et les chiffres officiels américains.')});
    const n = I.past.length, x = I.past.map(p => p[0]), W = I.weeks.filter(w => ok(w.p50)), A = I.all, t0 = x[n - 1], pad = Array(n - 1).fill(null), at = k => pad.concat([I.price], W.map(w => I.price * (1 + w[k] / 100)));
    W.forEach(w => x.push(t0 + w.h * WEEK));
    const lo80 = at('p10'), hi80 = at('p90'), lo50 = at('p25'), hi50 = at('p75'), usd = v => num(v, 0), w3 = I.weeks[12], a3 = A[12], ref = w3 && ok(w3.hit) ? w3 : W[W.length - 1], refA = A[ref.h - 1];
    const tile = (h, l) => { const w = I.weeks[h - 1], a = A[h - 1]; return !w || !ok(w.hit) ? '' : V.stat({label: 'Dans ' + l, value: `${pc(w.hit)}<em>de hausses</em>`, sub: `d'habitude ${pc(a.hit)}`, help: `${w.n} semaines comparables, soit environ ${w.neff} périodes vraiment séparées. Au milieu : ${pct(w.p50)}. Une fois sur deux, le Bitcoin a fait entre ${pct(w.p25)} et ${pct(w.p75)}.`}); };
    return V.card({title: T, help: `Pour chaque lundi depuis ${I.from}, le terminal recalcule le vent macro avec les seuls chiffres connus ce jour-là, puis regarde où était le Bitcoin 1 à 13 semaines plus tard. L'éventail part du prix ${isNow() ? 'actuel' : 'de l\'époque'}. Ce n'est pas une prévision : c'est ce qui est arrivé.`,
      right: V.state(I.verdict === 'net' ? 'ok' : 'mid', I.verdict === 'net' ? 'écart net' : I.verdict === 'hasard' ? 'proche du hasard' : 'peu de cas'),
      read: I.thin ? `Vent <b>${SIDE[I.side]}</b> trop rare pour être mesuré seul (${I.n} semaines) : voici toutes les semaines depuis ${I.from}.`
        : `Après un vent <b>${SIDE[I.side]}</b>, le Bitcoin était plus haut <b>${ref.h === 13 ? '3 mois' : ref.h + ' semaines'} plus tard</b> dans <b>${pc(ref.hit)}</b> des cas. Toutes semaines confondues : ${pc(refA.hit)}.`,
      body: V.slot({h: 232, x, padX: 0, fmtY: usd, fmtX: t => day(t, 'dmy'), aria: 'Prix du Bitcoin sur trois mois, puis éventail des évolutions passées après un vent macro comparable',
        series: [{name: 'Bitcoin', color: '#c3c9d6', end: false, y: I.past.map(p => p[1]).concat(W.map(() => null))}, {name: 'Au milieu', color: C.acc, y: at('p50'), dash: '6 4'}],
        ranges: [{lo: lo80, hi: hi80, color: C.acc, op: 0.13}, {lo: lo50, hi: hi50, color: C.acc, op: 0.24}], vrefs: [{x: t0, label: `${isNow() ? 'aujourd\'hui' : 'fin du bilan'} · ${usd(I.price)}`}],
        tip: i => (i < n ? '' : `<div class="r"><span>1 fois sur 2</span><b>${usd(lo50[i])} à ${usd(hi50[i])}</b></div><div class="r"><span>8 fois sur 10</span><b>${usd(lo80[i])} à ${usd(hi80[i])}</b></div>`)}) +
        sq([[C.acc, '1 fois sur 2', 0.6], [C.acc, '8 fois sur 10', 0.28]]) + `<div class="sts s3">${tile(1, '1 semaine')}${tile(4, '1 mois')}${tile(13, '3 mois')}</div>`,
      foot: `${I.thin ? I.of : I.n} semaines comparables sur ${I.of}, depuis ${I.from}.${I.verdict === 'hasard' ? ' L\'écart avec les autres semaines est trop petit pour y voir un avantage : la macro donne le décor, pas le signal.' : ''}`});
  }
  // « quand c'était comme aujourd'hui » : part des fois où le Bitcoin a monté ensuite, face à d'habitude
  const mix = R => { const n = R.reduce((s, r) => s + r[0], 0); return n ? R.reduce((s, r) => s + r[0] * r[1], 0) / n : null; };
  const QN = {goldilocks: 'croissance ferme, inflation en baisse', reflation: 'croissance et inflation en hausse', stagflation: 'croissance en baisse, inflation en hausse', slowdown: 'croissance et inflation en baisse'};
  function oddsRows() {
    const r = cur(), I = r && r.impact, out = [], add = (label, sub, v, b, n, net, h) => { if (ok(v) && ok(b)) out.push({label, sub, v, mark: b, color: net ? (v >= b ? C.up : C.dn) : C.acc, txt: `${pc(v)}<small>${h}</small>`, markText: `d'habitude ${pc(b)}`, help: `${n}. D'habitude : ${pc(b)}. ${net ? 'Écart net.' : 'Écart proche du hasard.'}`}); };
    if (I && !I.thin && ok(I.weeks[3].hit)) add('Vent macro', SIDE[I.side], I.weeks[3].hit, I.all[3].hit, `${I.weeks[3].n} semaines comparables`, I.t && Math.abs(I.t['4'] || 0) >= 2, 'en 1 mois');
    const q = regime().quad, S = (r && ((r.view && r.view.regimeStudy) || r.regimeStudy)) || {}, R = (S.rows || []).filter(x => x.n), g = R.find(x => x.quad === q);
    if (g) add('Économie', QN[q], g.hit, mix(R.map(x => [x.n, x.hit])), `${g.n} mois comparables`, /net/.test(g.verdict), 'en 1 mois');
    if (isNow()) {
      const F = mac().fng, z = F && F.stats && F.stats.rows.find(x => x.current);
      if (z && z['30'] && ok(z['30'].p)) add('Sentiment', low(FNG(F.value)), z['30'].p * 100, F.stats.base['30'] * 100, `${z['30'].n} jours comparables`, (ok(z['30'].lo) && z['30'].lo > F.stats.base['30']) || (ok(z['30'].hi) && z['30'].hi < F.stats.base['30']), 'en 1 mois');
      const N = {liquidite: ['Liquidité', 'en hausse', 'en baisse'], dollar: ['Dollar', 'en baisse', 'en hausse'], reel: ['Taux réels', 'en baisse', 'en hausse'], credit: ['Crédit', 'plus détendu', 'plus tendu']}, st = r && r.study;
      ((st && st.rows) || []).forEach(x => { if (N[x.key] && x.now != null) add(N[x.key][0], N[x.key][x.now ? 1 : 2], x.now ? x.hitFav : x.hitUnf, mix([[x.nFav, x.hitFav], [x.nUnf, x.hitUnf]]), `${x.now ? x.nFav : x.nUnf} semaines comparables`, /net/.test(x.verdict), 'en 1 semaine'); });
    }
    return out;
  }
  function odds() {
    if (!cur()) return wait('Quand c\'était comme aujourd\'hui');
    const R = oddsRows();
    return V.card({title: isNow() ? 'Quand c\'était comme aujourd\'hui' : 'Quand c\'était pareil', help: 'Pour chaque facteur, le terminal retrouve les périodes passées où il était dans le même état, et compte combien de fois le Bitcoin a monté ensuite. Trait blanc : ce qui arrive d\'habitude, sans regarder ce facteur.',
      read: 'Part des fois où le Bitcoin a monté ensuite. <b>Trait blanc : d\'habitude.</b>',
      body: R.length ? V.hbars(R, {max: 100, cls: 'odds'}) : V.empty('Mesure pas encore prête', 'Elle arrive avec les chiffres officiels.'),
      foot: R.length ? (R.some(x => x.color !== C.acc) ? 'En vert ou rouge : écart net. En bleu : proche du hasard.' : 'Tout est en bleu : aucun facteur, pris seul, ne bat le hasard.') : ''});
  }
  const SCEN = {central: ['Comme prévu', 'Déjà dans les prix : le Bitcoin suit surtout son propre flux.', 'mid', 'Peu d\'effet'], favorable: ['L\'inflation ralentit, l\'emploi tient', 'La Fed baisse plus vite. Dollar et taux reculent, l\'argent circule mieux.', 'up', 'Hausse aidée'],
    inflation: ['L\'inflation repart', 'La Fed arrête de baisser ses taux. Le cas le plus dur pour les cryptos.', 'dn', 'Baisse probable'], recession: ['L\'emploi casse', 'Chute avec les actions d\'abord, puis soutien des baisses de taux.', 'dn', 'Baisse, puis rebond']};
  function scen() {
    const m = rep.m; if (!m) return err.m ? V.card({title: 'Et si… ?', body: V.empty('Scénarios indisponibles', err.m)}) : wait('Et si… ?');
    const S = (m.scenarios || []).filter(s => SCEN[s.key]);
    return V.card({title: 'Et si… ?', help: 'Quatre suites possibles sur 3 à 12 mois, et le signe qui les annonce. Les effets viennent des lectures classiques des économistes, ils ne sont pas mesurés.', read: 'Les quatre suites possibles, et le signe qui les annonce.',
      body: S.length ? `<div class="scn">${S.map(s => { const x = SCEN[s.key], tr = fr((s.triggers || [])[0] || '').split(' — '); return `<div class="sn ${x[2]}" data-help="${esc(fr((s.triggers || []).join(' · ')))}">${icon(x[2] === 'up' ? 'up' : x[2] === 'dn' ? 'down' : 'right', 18)}<div><b>${esc(x[0])}</b><p>${esc(x[1])}</p><small>Signe : ${esc(low(tr[0].replace(/ \(.*?\)/g, '')))}</small></div><em>${esc(x[3])}</em></div>`; }).join('')}</div>` : V.empty('Pas de scénario pour ce mois')});
  }

  // ---------- calendrier ----------
  function events() {                                                    // à venir : l'annonce du moment, l'estimation du terminal, l'effet habituel ; un seul rendez-vous par heure
    const vw = rep.w && rep.w.current && rep.w.view, by = {}, now = LT.serverNow ? LT.serverNow() : Date.now();
    (mac().upcoming || []).forEach(e => { by[e.id] = {...e}; });
    ((vw && vw.upcoming) || []).forEach(e => { by[e.id] = {...(by[e.id] || {}), ...e, exp: (by[e.id] || {}).exp, typical: (by[e.id] || {}).typical}; });
    const L = Object.values(by).filter(e => e.t > now).sort((a, b) => a.t - b.t || (b.w || 0) - (a.w || 0)), out = [], last = {};
    L.forEach(e => {
      const k = e.country + e.title; if (last[k] && e.t - last[k] < D && !/speak/i.test(e.title || '')) return; last[k] = e.t;
      const g = out.find(o => o.t === e.t && o.country === e.country); if (g) g.also.push(e); else out.push({...e, also: []});
    });
    return out;
  }
  const move = e => { const t = e.typical; return t && ok(t.rng) ? t : null; };
  const sureOf = e => (e.lean ? `<span class="tg" data-help="Le terminal, d'après la tendance des derniers mois, attend un chiffre ${e.lean > 0 ? 'plus haut' : 'plus bas'} que les économistes.">${e.lean > 0 ? '▲ peut surprendre en haut' : '▼ peut surprendre en bas'}</span>` : '');
  function nextEv() {
    const E = events(), key = E.filter(e => e.impact >= 3 || (e.w || 0) >= 0.7), S = (key.length >= 3 ? key : E).slice(0, 4);
    return V.card({title: 'Les prochains rendez-vous', right: '<button type="button" class="lk" data-mtab="cal">tout le calendrier</button>',
      body: S.length ? `<div class="nxs">${S.map(e => { const m = move(e); return `<div class="nx"><span class="w">${until(e.t)}</span><b>${esc(evName(e))}</b><small>${esc(day(e.t, 'full'))}</small><p>${e.forecast && e.forecast !== '-' ? `attendu <b>${esc(val(e.forecast))}</b>${e.previous ? `, avant ${esc(val(e.previous))}` : ''}` : 'pas de chiffre attendu'}</p>${m && m.n > 1 ? `<small>Bitcoin : ${num(m.rng, 1)} % d'amplitude en 1 h d'habitude</small>` : ''}</div>`; }).join('')}</div>`
        : an ? V.empty('Aucune grosse annonce dans les 7 prochains jours') : V.load()});
  }
  function upc() {
    if (!isNow()) { const N = (rep.w && per === 'w' && rep.w.next) || []; return V.card({title: 'La semaine d\'après', body: N.length ? N.map(e => V.evRow(e)).join('') : V.empty('Bilan passé', 'Reviens au bilan en cours pour voir les annonces à venir.')}); }
    if (!an && !rep.w) return wait('À venir');
    const E = events().slice(0, 14);
    return V.card({title: 'À venir', help: 'Heure de Paris. Trois traits rouges : le Bitcoin bouge souvent fort. « Terminal » : estimation à partir de la tendance des derniers mois ; le risque n\'est signalé que si l\'écart avec le chiffre attendu dépasse la moitié de l\'erreur habituelle.', read: 'Clique une annonce pour voir ce qu\'elle peut changer.',
      body: E.length ? E.map(e => { const m = move(e), x = e.exp || {}, up = e.scenUp || x.scen_up, dn = e.scenDn || x.scen_dn;
        return `<details class="evd" data-ev="${esc(e.id)}"${opened.has(e.id) ? ' open' : ''}><summary><div class="ev"><time><b>${day(e.t, 'dm')}</b>${V.DF.hm.format(new Date(e.t))}</time><div class="t"><b>${esc(evName(e))}</b><small>${[e.forecast && e.forecast !== '-' ? `attendu <b>${esc(val(e.forecast))}</b>` : '', e.previous && e.previous !== '-' ? 'avant ' + esc(val(e.previous)) : '', e.also.length ? `+ ${e.also.length} chiffre${e.also.length > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · ') || 'pas de chiffre attendu'}</small></div>${sureOf(e)}<span>${V.imp(V.impOf(e))}<small class="muted">${until(e.t)}</small></span></div></summary>` +
          `<div class="evx">${up ? `<p>${icon('up', 15)}${esc(up)}</p>` : ''}${dn ? `<p>${icon('down', 15)}${esc(dn)}</p>` : ''}${e.estimateText ? `<p class="muted">Estimation du terminal : <b>${esc(e.estimateText)}</b> (${esc(e.errorText || '')}).${e.leanText ? ' ' + esc(e.leanText.replace(/ \(écart de.*?\)/, '')) : ''}</p>` : ''}${m ? `<p class="muted">Bitcoin dans l'heure, d'habitude : ${num(m.rng, 1)} % d'amplitude (${m.n} fois).</p>` : ''}${e.also.length ? `<p class="muted">Au même moment : ${e.also.map(q => esc(evName(q)) + (q.forecast ? ` (attendu ${esc(val(q.forecast))})` : '')).join(', ')}.</p>` : ''}</div></details>`; }).join('')
        : V.empty('Aucune annonce importante', 'dans les 7 prochains jours')});
  }
  // le sens d'une décision de la Fed se lit face au taux d'avant : une baisse prévue n'est pas « en dessous » de ce qui était attendu
  const WORD = {'1': 'au-dessus', '0': 'comme prévu', '-1': 'en dessous'}, RATE = {'1': 'taux relevé', '0': 'taux inchangé', '-1': 'taux baissé'};
  const bare = e => !e.actual && (!e.forecast || e.forecast === '-');
  function past() {
    const r = cur(); if (!r) return wait('Déjà publié');
    const RE = {}; (mac().past || []).forEach(e => { RE[e.id] = e.reaction; }); const seen = {};
    const L = (r.events || []).concat(isNow() ? (mac().past || []).filter(e => !(r.events || []).some(x => x.id === e.id)) : []).filter(e => e.t < Date.now() && (per === 'm' || e.past !== false)).sort((a, b) => b.t - a.t).filter(e => { const k = e.country + e.title, d = seen[k]; if (d && d - e.t < D) return false; seen[k] = e.t; return true; })
      .filter((e, _, A) => !(bare(e) && A.some(x => !bare(x) && x.t === e.t && x.country === e.country && x.key === e.key)));                 // le communiqué de la Fed, sans chiffre, à côté de sa décision
    const mx = 1, row = e => { const x = RE[e.id] || e.reaction || {}, b = (x.btc || {}).r60, dir = ok(e.dir) ? e.dir : ok(e.surprise) ? Math.sign(e.surprise) : null;
      return `<div class="evp" data-help="${esc(fr(e.read || e.reactionText || 'Le flux gratuit ne donne pas toujours le chiffre publié.'))}"><time>${day(e.t, 'dm')}</time><div><b>${esc(evName(e))}</b><small>${e.actual ? `<b>${esc(val(e.actual.text))}</b>${e.forecast ? ` pour ${esc(val(e.forecast))} attendu` : ''}` : e.forecast ? `attendu ${esc(val(e.forecast))}, chiffre non fourni` : 'sans chiffre'}</small></div>${e.actual && ok(dir) ? `<span class="tg">${dir > 0 ? '▲ ' : dir < 0 ? '▼ ' : ''}${(e.key === 'FOMC' && e.previous ? RATE : WORD)[dir]}</span>` : '<span></span>'}` +
        `<span class="rx">${ok(b) ? `<i style="${b >= 0 ? 'left:50%' : 'right:50%'};width:${Math.min(50, Math.abs(b) / mx * 50)}%;background:${b >= 0 ? C.up : C.dn}"></i><u></u>` : ''}</span><b class="${tone(b, 0.05)}">${ok(b) ? pct(b) : '–'}</b></div>`; };
    return V.card({title: 'Déjà publié', right: '<span class="muted small">Bitcoin, 1 h après</span>', body: L.length ? L.slice(0, 9).map(row).join('') + (L.length > 9 ? V.more(`Voir les ${L.length - 9} autres`, L.slice(9).map(row).join('')) : '') : V.empty('Rien de publié pour l\'instant')});
  }
  const EVN = {CPI: 'Inflation', CORE_CPI: 'Inflation sous-jacente', PCE: 'Inflation PCE', CORE_PCE: 'Inflation PCE sous-jacente', PPI: 'Prix à la production', CORE_PPI: 'Prix à la production sous-jacents', NFP: 'Créations d\'emplois', UNRATE: 'Chômage', CLAIMS: 'Inscriptions au chômage', AHE: 'Salaires', JOLTS: 'Offres d\'emploi', RETAIL: 'Ventes au détail', GDP: 'Croissance', PMI: 'Enquêtes PMI', FOMC: 'Décision de la Fed', MINUTES: 'Compte rendu de la Fed', CB_OTHER: 'Autres banques centrales', SPEECH: 'Discours de la Fed'};
  function typical() {
    const T = Object.entries(mac().typical || {}).filter(([, x]) => ok(x.rng)).map(([k, x]) => ({label: EVN[k] || k, sub: `${x.n} fois`, v: x.rng, txt: num(x.rng, 1) + ' %', color: C.acc, help: `Entre le plus haut et le plus bas de l'heure qui suit l'annonce, en moyenne. Mesuré ${x.n} fois depuis que le terminal suit le calendrier.`})).sort((a, b) => b.v - a.v).slice(0, 8);
    return V.card({title: 'Ce qui secoue le plus le Bitcoin', help: 'Amplitude moyenne du Bitcoin dans l\'heure qui suit chaque type d\'annonce, mesurée par le terminal.', read: 'Amplitude moyenne dans l\'heure qui suit l\'annonce.', body: T.length ? V.hbars(T) : an ? V.empty('Pas encore de mesure', 'Elle se construit au fil des annonces.') : V.load()});
  }
  function surp() {
    const r = cur(), s = r && ((r.view && r.view.surprises) || r.surprises); if (!r) return wait('Face aux prévisions');
    const one = (x, name, eff) => (!x || !x.n ? '' : `<div class="qh">${name} · ${x.n} chiffre${x.n > 1 ? 's' : ''}</div>${V.seg([{label: 'En dessous', v: x.below, color: '#338ced', in: String(x.below)}, {label: 'Comme prévu', v: x.inline, color: '#4a5468', in: String(x.inline)}, {label: 'Au-dessus', v: x.above, color: '#e76624', in: String(x.above)}], {legend: false, fmt: v => String(v)})}<p class="rd">${eff(x.value)}</p>`);
    const a = s && one(s.activity, 'Activité et emploi', v => (v >= 0.15 ? 'L\'économie surprend en <b>bien</b> : la Fed est moins pressée de baisser.' : v <= -0.15 ? 'L\'économie <b>déçoit</b> : plus de raisons de baisser les taux.' : 'Conforme aux prévisions : déjà dans les prix.'));
    const b = s && one(s.inflation, 'Inflation', v => (v >= 0.15 ? 'L\'inflation surprend <b class="dn">vers le haut</b> : mauvais pour le Bitcoin.' : v <= -0.15 ? 'L\'inflation surprend <b class="up">vers le bas</b> : bon pour le Bitcoin.' : 'Conforme aux prévisions : déjà dans les prix.'));
    return V.card({title: 'Face aux prévisions', help: 'Chaque chiffre publié est comparé à ce que les économistes attendaient. Ce sont les surprises, pas les chiffres, qui font bouger les prix.', right: s && s.days ? `<span class="muted small">${s.days} jours</span>` : '',
      body: a || b ? (a || '') + (b || '') + sq([['#338ced', 'en dessous'], ['#4a5468', 'comme prévu'], ['#e76624', 'au-dessus']]) : V.empty('Pas encore de chiffre comparé')});
  }

  // ---------- économie et Fed ----------
  const many = (v, w) => { const a = +Math.abs(v).toFixed(1); return `${num(a, a % 1 ? 1 : 0)} ${w}${a >= 2 ? 's' : ''}`; };                   // « 1,9 baisse », « 2 baisses »
  const cutsOf = f => (!ok(f.cuts) ? '' : Math.abs(f.cuts) < 0.4 ? 'aucun changement' : many(f.cuts, f.cuts > 0 ? 'baisse' : 'hausse'));
  function fedCard() {
    const f = fed(), P = (f.path || []).filter(p => ok(p.r)), Q = (f.dots || []).filter(d => ok(d.median) && d.m >= 0), T = 'Où va le taux de la Fed ?'; if (!cur()) return wait(T);
    if (P.length < 2) return V.card({title: T, body: V.empty('Taux pas encore lus')});
    const x = [...new Set(P.map(p => p.m).concat(Q.map(d => d.m)))].sort((a, b) => a - b), fit = (L, kx, ky) => x.map(m => { if (!L.length || m < L[0][kx] || m > L[L.length - 1][kx]) return null; let i = 0; while (i < L.length - 2 && L[i + 1][kx] < m) i++; const a = L[i], b = L[i + 1] || a; return b[kx] === a[kx] ? a[ky] : a[ky] + (b[ky] - a[ky]) * (m - a[kx]) / (b[kx] - a[kx]); });
    const n = f.next, ch = f.cutsChange, name = m => (m < 1 ? 'maintenant' : m < 12 ? `dans ${num(m, 0)} mois` : `dans ${num(m / 12, 1)} an${m >= 24 ? 's' : ''}`);
    return V.card({title: T, help: 'Bleu : ce que le marché attend, déduit des taux d\'État à 3 mois, 6 mois, 1 an et 2 ans. Orange : ce que projettent les membres de la Fed (médiane, puis du plus bas au plus haut). Un taux qui baisse aide en général le Bitcoin.',
      read: `${!ok(f.cuts) ? 'L\'attente du marché n\'est pas encore connue.' : Math.abs(f.cuts) < 0.4 ? 'Le marché n\'attend <b>aucun changement</b> de taux d\'ici un an.' : `Le marché attend <b>${esc(cutsOf(f))}</b> d'un quart de point d'ici un an.`}${ok(ch) && Math.abs(ch) >= 0.1 ? ` ${esc(f.changeLabel || 'Sur la semaine')} : <b class="${ch > 0 ? 'up' : 'dn'}">${many(ch, 'baisse')} de ${ch > 0 ? 'plus' : 'moins'}</b>.` : ''}`,
      right: n ? `<span class="tg">${n.days < 1 ? 'décision aujourd\'hui ou demain' : `décision dans ${n.days} j`}</span>` : '',
      body: V.legend([[C.acc, 'Le marché'], [C.spot, 'La Fed (projections)', true]]) + V.slot({h: 226, x, time: false, xt: [{t: 6, l: '6 mois'}, {t: 12, l: '1 an'}, {t: 18, l: '1 an et demi'}, {t: 24, l: '2 ans'}], fmtX: name, fmtY: v => num(v, 2) + ' %',
        series: [{name: 'Le marché', color: C.acc, y: fit(P, 'm', 'r')}, {name: 'La Fed', color: C.spot, y: fit(Q, 'm', 'median'), dash: '6 4'}], ranges: Q.length > 1 && Q.every(d => ok(d.low) && ok(d.high)) ? [{lo: fit(Q, 'm', 'low'), hi: fit(Q, 'm', 'high'), color: C.spot, op: 0.12}] : [],
        marks: P.map(p => ({x: p.m, y: p.r, color: C.acc})).concat(Q.map(d => ({x: d.m, y: d.median, color: C.spot}))), aria: 'Taux de la Fed attendu par le marché et projeté par la Fed'}),
      foot: ok(f.lo) ? `Aujourd'hui : ${num(f.lo, 2)} à ${num(f.hi, 2)} %${n ? ` · prochaine décision le ${day(n.decision, 'dmy')}` : ''}` : ''});
  }
  const QUADS = [{k: 'stagflation', x: -1, y: 1, name: 'Le pire', sub: 'inflation sans croissance', color: C.dn}, {k: 'reflation', x: 1, y: 1, name: 'Surchauffe', sub: 'tout accélère', color: C.warn}, {k: 'slowdown', x: -1, y: -1, name: 'Ralentissement', sub: 'tout ralentit', color: '#5c7bb8'}, {k: 'goldilocks', x: 1, y: -1, name: 'L\'idéal', sub: 'croissance sans inflation', color: C.up}];
  const QT = {goldilocks: 'La Fed peut baisser ses taux sans crainte : le meilleur décor.', reflation: 'La Fed garde des taux hauts : bon pour l\'activité, moins pour les cryptos.', stagflation: 'La Fed est coincée : le pire décor pour les actifs à risque.', slowdown: 'La Fed peut baisser ses taux, mais la peur d\'une récession peut dominer.'};
  function quad() {
    const g = regime(), T = 'Où en est l\'économie ?'; if (!cur()) return wait(T);
    const tr = (g.trail || []).filter(p => ok(p.g) && ok(p.i)).slice(-7), q = QUADS.find(z => z.k === g.quad); if (!q || !tr.length) return V.card({title: T, body: V.empty('Pas assez de chiffres officiels')});
    return V.card({title: T, help: 'À droite, la croissance accélère ; en haut, l\'inflation accélère (élan des 3 derniers mois face à un an). Le trajet montre les 6 derniers mois.', read: `<b>${q.name}</b> : ${QT[q.k]}`,
      body: V.slot({type: 'quad', h: 252, pts: tr.map((p, i) => ({x: p.g, y: p.i, label: i === tr.length - 1 ? 'maintenant' : day(p.t, 'my')})), quads: QUADS.map(z => ({...z, on: z.k === g.quad})), xName: 'croissance', yName: 'inflation', tip: i => `<div class="hd">${esc(i === tr.length - 1 ? 'Maintenant' : day(tr[i].t, 'my'))}</div><div class="r"><span>croissance</span><b>${sgn(tr[i].g, 1)}</b></div><div class="r"><span>inflation</span><b>${sgn(tr[i].i, 1)}</b></div>`}), foot: 'un point = 1 mois'});
  }
  function comp(k) {
    const g = regime(), L = g[k] || [], inf = k === 'inflation', T = inf ? 'L\'inflation ralentit-elle ?' : 'La croissance tient-elle ?'; if (!cur()) return wait(T);
    const s = inf ? g.i : g.g, w = !ok(s) ? '' : inf ? (s > 0.15 ? 'Non : elle <b class="dn">accélère</b>.' : s < -0.15 ? 'Oui : elle <b class="up">ralentit</b>.' : 'Elle est stable.') : (s > 0.15 ? 'Oui : elle <b class="up">accélère</b>.' : s < -0.15 ? 'Non : elle <b class="dn">ralentit</b>.' : 'Elle est stable.');
    return V.card({title: T, help: 'Chaque indicateur : son élan des 3 derniers mois face à sa tendance sur un an. À droite il accélère, à gauche il ralentit. Vert : plutôt bon pour le Bitcoin. Rouge : plutôt mauvais.', read: w,
      body: L.length ? V.hbars(L.map(c => ({label: c.name.replace(/\s*\(.*\)$/, ''), v: c.score, color: (inf ? -c.score : c.score) >= 0 ? C.up : C.dn, txt: Math.abs(c.score) < 0.15 ? '<span class="muted">stable</span>' : c.score > 0 ? 'accélère' : 'ralentit', help: fr(c.text)})), {div: true, max: 2}) : V.empty('Pas encore de chiffres')});
  }
  function reces() {
    const m = rep.m, R = ((m && m.medium) || {}).recession || [], T = 'Risque de récession'; if (!m) return err.m ? V.card({title: T, body: V.empty('Indisponible', err.m)}) : wait(T);
    if (R.length < 3) return V.card({title: T, body: V.empty('Pas encore de mesure')});
    const p = R[R.length - 1].prob, a = R[Math.max(0, R.length - 4)].prob;
    return V.card({title: T, help: 'Probabilité d\'une récession américaine dans les 12 mois, d\'après l\'écart entre taux longs et taux courts (modèle de la Fed de New York). Il a annoncé les récessions passées, avec de fausses alertes depuis 2022.', right: V.state(p < 20 ? 'ok' : p < 40 ? 'mid' : 'no', p < 20 ? 'faible' : p < 40 ? 'à surveiller' : 'élevé'),
      body: `<div class="hero sm">${pc(p)}</div><p class="rd">dans les 12 mois · ${sgn(p - a, 0)} points en 3 mois</p>` + V.slot({h: 128, x: R.map(z => Date.parse(z.ym + '-01T00:00:00Z')), series: [{name: 'Probabilité', color: '#e76624', y: R.map(z => z.prob), area: true}], yMin: 0, fmtY: v => pc(v), fmtX: t => day(t, 'my'), refs: [{y: 40, label: 'alerte', color: C.dn, fit: false}], aria: 'Probabilité de récession sur deux ans'})});
  }
  function proj() {
    const m = rep.m, T = 'Qui prévoit quoi ?'; if (!m) return err.m ? V.card({title: T, body: V.empty('Indisponible', err.m)}) : wait(T);
    const L = m.consensus || [], y = String(new Date(m.end || Date.now()).getUTCFullYear()), pickOf = re => L.find(c => re.test(c.name) && c.name.endsWith(y)) || L.filter(c => re.test(c.name)).pop();
    const grp = (re, title, good) => { const c = pickOf(re); if (!c) return ''; const k = c.cols, rows = [['La Fed', k.fed, C.spot], ['Le FMI', k.imf, '#00a888'], ['Le marché', k.market, C.acc], ['Les ménages', k.households, '#e24d8b'], ['Dernier chiffre', ok(k.last) ? k.last : k.now, '#7c879d']].filter(q => ok(q[1])); return rows.length < 2 ? '' : `<div class="qh">${title} ${esc((c.name.match(/\d{4}/) || [''])[0])}${good ? ` <small>· ${good}</small>` : ''}</div>` + V.hbars(rows.map(([label, v, color]) => ({label, v, color, txt: num(v, /Taux/.test(c.name) ? 2 : 1) + ' %'})), {max: Math.max(...rows.map(q => q[1])) * 1.05, cls: 'slim'}); };
    const h = grp(/^Taux de la Fed/, 'Taux de la Fed, fin', 'plus bas = mieux pour le Bitcoin') + grp(/^Inflation des/, 'Inflation', 'objectif : 2 %') + grp(/^Croissance des/, 'Croissance');
    return V.card({title: T, help: 'Projections de la Fed (médiane des membres), du Fonds monétaire international, du marché et des ménages américains. Les méthodes diffèrent un peu : regarde les écarts, pas les décimales.', body: h || V.empty('Pas encore de projections')});
  }
  function statement() {
    const s = rep.m && rep.m.statement, T = 'Dernière décision de la Fed'; if (!rep.m) return err.m ? V.card({title: T, body: V.empty('Indisponible', err.m)}) : wait(T);
    if (!s || !s.t) return V.card({title: T, body: V.empty('Communiqué pas encore lu', 'Le site de la Fed ne répond pas.')});
    const mvw = {baisse: ['Baisse du taux', 'up'], hausse: ['Hausse du taux', 'dn'], maintien: ['Taux inchangé', '']}[(s.decision || {}).move] || ['Décision non lue', ''], t = s.tone || {}, d = s.diff, H = (t.hawk || []).length, A = (t.dove || []).length;
    const word = ([k, x]) => (k === '-' ? `<del>${esc(x)}</del>` : k === '+' ? `<ins>${esc(x)}</ins>` : esc(x)), items = d ? (d.changed || []).map(c => c.map(word).join(' ')).concat((d.added || []).map(x => `<ins>${esc(x)}</ins>`), (d.removed || []).map(x => `<del>${esc(x)}</del>`)) : [];
    const link = /^https:\/\/www\.federalreserve\.gov\//.test(s.link || '') ? `<a class="lk" href="${esc(s.link)}" target="_blank" rel="noopener noreferrer">lire le communiqué</a>` : '';
    return V.card({title: T, right: `<span class="muted small">${day(s.t, 'dmy')}</span>`, help: 'Le ton est compté sur des formules typiques : celles qui préparent des baisses de taux, et celles qui les repoussent.',
      body: `<div class="dec"><b class="${mvw[1]}">${mvw[0]}</b><span>ton <b>${esc(t.label || 'non lu')}</b></span></div>` + (H + A ? V.seg([{label: 'Phrases pour des baisses', v: A, color: C.up, in: String(A)}, {label: 'Phrases contre', v: H, color: C.dn, in: String(H)}], {fmt: v => String(v)}) : '') +
        (s.toneText ? `<p class="rd">${esc(s.toneText.replace(/ \(plus de phrases.*?\)/, ''))}</p>` : '') + ((s.dissents || []).length ? `<p class="rd">${icon('warn', 15)} Des membres ont voté contre : le comité est divisé.</p>` : '') +
        (items.length ? V.more(`Ce qui a changé dans le texte (${items.length}, en anglais)`, `<ul class="dif">${items.map(i => `<li>${i}</li>`).join('')}</ul>`) : ''), foot: link});
  }
  const UNIT = {'%': ' %', point: ' pt', pb: ' pb', 'Md$': ' Md$', milliers: ' k', millions: ' M', million: ' M', '$': ' $'};
  function ecoMore() {
    const r = cur(); if (!r) return '';
    const kv = it => `<div class="kv"><span title="${esc(it.note || '')}">${esc(it.name.replace(/\s*\(.*?\)/g, ''))}</span><b>${num(it.value, it.d)}${UNIT[it.unit] || ''}</b><em class="muted">${ok(it.change) ? sgn(it.change, ok(it.cd) ? it.cd : 1) + (UNIT[it.changeUnit] || '') : ''}</em></div>`;
    const th = (r.themes || []).filter(t => (t.items || []).length), pub = ((rep.m && rep.m.comms) || []).slice(0, 10), okUrl = u => /^https:\/\/www\.federalreserve\.gov\//.test(u || '');
    return (th.length ? `<div class="qmore">${V.more('Tous les chiffres, thème par thème', `<div class="gr">${th.map(t => `<div class="c4">${V.card({title: esc(t.title), read: esc(t.read || ''), body: t.items.map(kv).join('')})}</div>`).join('')}</div>`, opened.has('nums'))}</div>` : '') +
      (pub.length ? `<div class="qmore">${V.more('Publications de la Fed', pub.map(x => `<div class="kv"><span>${okUrl(x.link) ? `<a class="lk" href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>` : esc(x.title)}</span><em class="muted">${day(x.t, 'dm')}</em></div>`).join(''))}</div>` : '');
  }

  // ---------- marchés ----------
  function markets() {
    const r = cur(), L = (r && r.markets) || [], T = per === 'w' ? 'Sur la semaine' : 'Sur le mois'; if (!r) return wait(T);
    const nm = s => s.replace(/ \(contrats à terme\)| \(indice DXY\)/, ''), P = L.filter(m => m.unit === '%' && m.key !== 'VIX' && ok(m.chg)), O = L.filter(m => m.unit !== '%' || m.key === 'VIX'), vx = m => (m.key === 'VIX' ? ['Peur sur les actions', num(m.last, 0), m.chg, 1, m.unit === '%' ? ' %' : ' pt'] : [nm(m.name), num(m.last, 2) + ' %', m.chg / 100, 2, ' pt']);
    return V.card({title: T, cls: 'spread', read: 'Variation de chaque marché, le Bitcoin en premier.', body: P.length ? V.hbars(P.map(m => ({label: nm(m.name), v: m.chg, txt: `<span class="${tone(m.chg, 0.05)}">${pct(m.chg)}</span>`})), {div: true}) : V.empty('Pas encore de cours'),
      foot: O.filter(m => ok(m.last)).map(m => { const [n, l, c, d, u] = vx(m); return `${esc(n)} ${l}${ok(c) ? ` (${sgn(c, d)}${u})` : ''}`; }).join(' · ')});
  }
  function corr() {
    const T = Object.values(mac().trends || {}).filter(t => ok(t.corr)); if (!an) return wait('Qui bouge avec le Bitcoin ?');
    const R = T.map(t => ({label: t.label.replace(/ \((futures|volatilité actions|DXY)\)/, '').replace('Taux US', 'Taux à').replace('VIX', 'Peur (VIX)'), sub: `${t.unit === 'pb' ? sgn(t.c5d, 0) + ' pb' : pct(t.c5d)} en 5 jours`, v: t.corr, color: Math.abs(t.corr) < 0.15 ? '#4a5468' : t.corr > 0 ? C.acc : '#e76624', txt: Math.abs(t.corr) < 0.15 ? '<span class="muted">sans lien</span>' : t.corr > 0 ? 'suit' : 'à l\'inverse', help: `Corrélation sur 90 jours : ${sgn(t.corr, 2)}${ok(t.corr365) ? `, sur un an : ${sgn(t.corr365, 2)}` : ''}. 1 : toujours ensemble. −1 : toujours à l'opposé. 0 : aucun lien.`})).sort((a, b) => b.v - a.v);
    const top = R.length ? R.reduce((a, b) => (Math.abs(b.v) > Math.abs(a.v) ? b : a)) : null;
    return V.card({title: 'Qui bouge avec le Bitcoin ?', cls: 'spread', help: 'Lien mesuré sur 90 jours entre les variations de chaque marché et celles du Bitcoin.', read: !top ? '' : Math.abs(top.v) < 0.15 ? 'En ce moment le Bitcoin suit sa propre route.' : `Le plus lié : <b>${esc(top.label)}</b>, ${top.v > 0 ? 'dans le même sens' : 'en sens inverse'}.`, body: R.length ? V.hbars(R, {div: true, max: 1}) : V.empty('Pas encore de mesure')});
  }
  const FNG = v => (v <= 25 ? 'Peur extrême' : v <= 45 ? 'Peur' : v <= 55 ? 'Neutre' : v <= 75 ? 'Avidité' : 'Avidité extrême');
  function fng() {
    const F = mac().fng, T = 'Peur ou avidité ?'; if (!an) return wait(T); if (!F || !ok(F.value)) return V.card({title: T, body: V.empty('Indice indisponible')});
    const s = F.stats, v = F.value, pos = v <= 25 ? v / 25 * 20 : v <= 45 ? 20 + (v - 25) / 20 * 20 : v <= 55 ? 40 + (v - 45) / 10 * 20 : v <= 75 ? 60 + (v - 55) / 20 * 20 : 80 + (v - 75) / 25 * 20;
    return V.card({title: T, help: 'Indice Fear & Greed, de 0 (panique) à 100 (euphorie). En dessous : ce que le Bitcoin a fait 30 jours après chaque zone.', right: ok(F.d7) ? `<span class="muted small">${sgn(F.d7, 0)} en 7 jours</span>` : '',
      body: `<div class="ctr">${V.gauge(clamp(pos, 2, 98) * 2 - 100, {left: 'peur', right: 'avidité', word: FNG(v), colors: ['#338ced', '#4d6f9e', '#4a5468', '#a36a45', '#e76624']})}<div class="gw">${num(v, 0)}<small>${FNG(v)}</small></div></div>` +
        (s && s.rows ? `<div class="qh">Bitcoin plus haut 30 jours après <small>· trait blanc : d'habitude</small></div>` + V.hbars(s.rows.filter(z => z['30'] && ok(z['30'].p)).map(z => ({label: z.zone.replace(/\s*\(.*\)/, ''), v: z['30'].p * 100, mark: s.base['30'] * 100, color: z.current ? C.acc : '#33415c', help: `${z['30'].n} jours, environ ${z['30'].neff} périodes vraiment séparées. D'habitude : ${pc(s.base['30'] * 100)}.`})), {max: 100, fmt: q => pc(q), cls: 'slim'}) : '')});
  }
  const domOf = () => (an && an.dom && an.dom.ready ? an.dom : null);
  function dom() {
    const d = domOf(), T = 'Part du Bitcoin'; if (!an) return wait(T); if (!d || !d.cg) return V.card({title: T, body: V.empty('Dominance indisponible', 'La source ne répond pas.')});
    const c = d.cg, sp = c.spark || [], eth = c.eth_d, others = 100 - c.btc_d - (eth || 0);
    return V.card({title: T, help: 'Part du Bitcoin dans la valeur totale des cryptos. Quand elle monte, l\'argent préfère le Bitcoin aux altcoins.', right: `<span class="muted small">${num(c.total / 1e12, 2)} T$ en tout</span>`,
      body: `<div class="hero sm">${num(c.btc_d, 1)} %</div><p class="rd">${ok(c.d24) ? `${sgn(c.d24, 2)} point en 24 h` : 'variation en cours de mesure'}${ok(c.d7) ? ` · ${sgn(c.d7, 2)} en 7 jours` : ''}</p>` + V.seg([{label: 'Bitcoin', v: c.btc_d, color: C.spot}, ...(ok(eth) ? [{label: 'Ether', v: eth, color: '#338ced'}] : []), {label: 'Autres', v: others, color: '#4a5468'}]) +
        (sp.length > 20 ? V.slot({h: 96, x: sp.map(p => p[0]), series: [{name: 'Part du Bitcoin', color: C.spot, y: sp.map(p => p[1]), area: true}], fmtY: v => num(v, 1) + ' %', fmtTip: v => num(v, 2) + ' %'}) : ''), foot: sp.length > 20 ? '' : 'La courbe se construit tant que le terminal tourne.'});
  }
  function alts() {
    const d = domOf(), R = d && d.rel && d.rel['Panier alts/BTC'], T = 'Altcoins face au Bitcoin'; if (!an) return wait(T); if (!R || !(R.spark || []).length) return V.card({title: T, body: V.empty('Pas encore de mesure')});
    const y = R.spark.map(p => p[1] - 100), l = y[y.length - 1], S = Object.entries(d.rel).filter(([k]) => k !== 'Panier alts/BTC');
    return V.card({title: T, help: 'Huit altcoins (ETH, SOL, BNB, XRP, ADA, DOGE, AVAX, LINK) face au Bitcoin sur 30 jours. Au-dessus de zéro : ils font mieux que lui.', right: `<b class="${tone(l, 0.05)}">${pct(l)}</b>`, read: `${Math.abs(l) < 0.5 ? 'Au même rythme que le Bitcoin' : l > 0 ? 'Les altcoins font <b class="up">mieux</b>' : 'Les altcoins font <b class="dn">moins bien</b>'} sur 30 jours.`,
      body: V.slot({h: 150, x: R.spark.map(p => p[0]), series: [{name: 'Altcoins contre Bitcoin', color: C.acc, y, split: true}], zero: true, fmtY: v => pct(v), aria: 'Altcoins face au Bitcoin sur 30 jours'}) + S.map(([k, s]) => `<div class="kv"><span>${esc(k.split('/')[0])} <small>contre Bitcoin, 7 jours</small></span><b class="${tone(s.c7, 0.05)}">${pct(s.c7)}</b></div>`).join('')});
  }
  function after() {
    const d = domOf(), s = d && d.stats, c = d && d.statsCurrent, b = d && d.beta, T = 'Et ensuite ?'; if (!an) return wait(T); if (!d) return V.card({title: T, body: V.empty('Pas encore de mesure')});
    const row = (l, p, lo, hi, q) => ({label: l, v: p * 100, mark: q * 100, color: lo > q ? C.up : hi < q ? C.dn : C.acc, txt: pc(p * 100), help: `D'habitude : ${pc(q * 100)}. ${lo > q || hi < q ? 'Écart net.' : 'Proche du hasard.'}`});
    return V.card({title: T, help: 'Quand le Bitcoin et les altcoins se comportaient comme ces 5 derniers jours, combien de fois les altcoins ont-ils fait mieux que lui ensuite ?', read: d.regime ? `<b>${esc(d.regime.name)}.</b> ${esc(fr(d.regime.text))}` : '',
      body: (s && c ? `<div class="qh">Les altcoins ont fait mieux que le Bitcoin <small>· trait blanc : d'habitude</small></div>` + V.hbars([row('le lendemain', c.p1, c.lo1, c.hi1, s.base1), row('3 jours après', c.p3, c.lo3, c.hi3, s.base3)], {max: 100}) + `<p class="rd muted">${c.n} jours comparables sur ${s.days}.</p>` : '') +
        (b && ok(b.beta) ? `<div class="qh">${esc(base(an.symbol))} face au Bitcoin</div><div class="hero sm">${num(b.beta, 1)}×</div><p class="rd">Quand le Bitcoin bouge de 1 %, ${esc(base(an.symbol))} bouge en moyenne de ${num(b.beta, 1)} %.</p>` : '')});
  }

  // ---------- tendance de la paire (biais et probabilités) ----------
  const syn = () => (an && an.ready !== false && an.synth) || null, hz = h => (an && an.bias && an.bias.ready ? an.bias.horizons[h] : null);
  const biasPos = s => Math.sign(s) * (Math.abs(s) < 15 ? Math.abs(s) / 15 * 19 : Math.abs(s) < 60 ? 21 + (Math.abs(s) - 15) / 45 * 38 : 61 + (Math.abs(s) - 60) / 40 * 37);
  function bias() {
    const s = syn(), T = 'Tendance ' + base(LT.st.symbol); if (!s || an.symbol !== LT.st.symbol) return wait(T);
    const k = s.direction === 'haussier' ? 'up' : s.direction === 'baissier' ? 'dn' : 'mid', inv = s.invalidation || [], lvl = inv.find(x => !/^Annonce/.test(x)), ann = /dans (\d+) min/.exec(inv.find(x => /^Annonce/.test(x)) || '');
    return V.card({title: T, cls: 't' + k, help: 'De quel côté penche le contexte sur les prochaines 24 heures. Ce n\'est pas un signal d\'entrée.',
      body: `<div class="ctr">${V.gauge(biasPos(s.score), {left: 'baisse', right: 'hausse', word: s.label})}<div class="gw ${k}">${esc(k === 'mid' ? 'Neutre' : s.label.replace(' biais', '').replace(/^Léger/, 'Légèrement').replace(/^Net\b/, 'Nettement').replace(/^Fort\b/, 'Fortement'))}</div>${V.state(s.validated && s.confidence !== 'faible' ? 'ok' : 'mid', 'confiance ' + s.confidence)}</div>`,
      foot: [lvl && `Ne tient plus : ${esc(low(fr(lvl).replace(/ \(rebond.*?\)/, '')))}.`, ann && `Grosse annonce dans ${ann[1]} min : tout peut changer.`].filter(Boolean).join(' ') || 'Un contexte, pas un signal.'});
  }
  const COMP = {stat: ['Modèle statistique', 'probabilité mesurée'], flow: ['Flux et positions', 'achats, funding, foule'], macro: ['Macro', 'dollar, taux, actions'], structure: ['Niveaux', 'zone la plus proche'], dom: ['Bitcoin ou altcoins', 'où va l\'argent']};
  function why() {
    const s = syn(), T = 'Ce qui penche'; if (!s) return wait(T);
    return V.card({title: T, help: 'Chaque famille d\'informations donne un avis, de −100 (baisse) à +100 (hausse). Le pourcentage sous le nom est son poids dans la tendance.', read: s.components.every(c => Math.abs(c.score) < 0.15) ? 'Rien ne penche vraiment.' : 'À droite : pousse à la hausse. À gauche : pousse à la baisse.',
      body: V.hbars(s.components.map(c => ({label: (COMP[c.key] || [c.label])[0], sub: `poids ${pc(c.weight * 100)}`, help: `Ce que ça regarde : ${(COMP[c.key] || ['', 'cette famille d\'informations'])[1]}. Avis : ${sgn(c.score * 100, 0)} sur 100.`, v: c.score * 100, txt: Math.abs(c.score) < 0.1 ? '<span class="muted">neutre</span>' : sgn(c.score * 100, 0)})), {div: true, max: 100}), foot: 'Détail des flux et des positions : page <a class="lk" href="#/quant">Quant</a>.'});
  }
  function prob() {
    const T = 'Chances de hausse', a = hz('4'), b = hz('24'); if (!syn()) return wait(T);
    if (!a || !b) return V.card({title: T, body: an.biasPending ? V.load('Calcul sur tout l\'historique, 1 à 2 minutes…') : V.empty('Pas encore calculées')});
    const one = (h, l) => { const p = (h.validated ? h.pUp : h.base) * 100; return `<div>${V.ring(p, {size: 112, color: !h.validated ? '#5c7bb8' : p >= 50 ? C.up : C.dn, label: l})}<b>${l}</b><small>${h.validated ? `d'habitude ${pc(h.base * 100)}` : 'comme d\'habitude'}</small></div>`; }, okk = a.validated || b.validated;
    return V.card({title: T, help: 'Le modèle apprend sur le passé puis est testé sur les 30 jours suivants, encore et encore. S\'il ne bat pas le hasard sur ces tests, le terminal n\'affiche que le taux habituel.', body: `<div class="rgs">${one(a, 'dans 4 heures')}${one(b, 'dans 24 heures')}</div>`,
      foot: okk ? V.state('ok', 'le modèle bat le hasard sur les tests') : V.state('mid', 'aucun avantage prouvé : c\'est le taux habituel')});
  }
  function lev() {
    const s = syn(), T = 'Où le prix peut aller en 24 heures'; if (!s) return wait(T);
    const L = (s.levels || []).filter(l => l.side !== 'in' && ok(l.reach24)), px = LT.livePrice && LT.st.data && LT.st.data.symbol === an.symbol ? LT.livePrice(LT.st.data) : an.price;
    if (!L.length) return V.card({title: T, body: V.empty('Pas de zone importante près du prix')});
    const best = L.reduce((a, b) => (b.reach24 > a.reach24 ? b : a));
    return V.card({title: T, help: 'Part des journées passées où le prix a parcouru au moins cette distance en 24 heures. Ce sont les zones importantes du graphique.', read: `La plus facile à atteindre : <b>${esc(LT.fmtP(best.mid))}</b>, ${pc(best.reach24 * 100)} de chances d'être touchée.`,
      body: V.slot({type: 'ladder', h: Math.max(190, 44 * L.length + 30), max: 1, price: px, fmtP: v => LT.fmtP(v), fmtV: v => pc(v * 100), rows: L.map(l => ({price: l.mid, v: l.reach24, color: l.side === 'above' ? C.up : C.dn, name: l.side === 'above' ? 'Zone au-dessus' : 'Zone en dessous'})), aria: 'Chances de toucher chaque zone en 24 heures'})});
  }
  function model() {
    const h = hz('24'), T = 'Peut-on s\'y fier ?'; if (!syn()) return wait(T); if (!h) return V.card({title: T, body: V.empty('Pas encore de test')});
    const cal = (h.calibration || []).filter(c => ok(c.p) && ok(c.freq));
    return V.card({title: T, help: 'Test sur des périodes que le modèle n\'avait jamais vues.', right: V.state(h.validated ? 'ok' : 'no', h.validated ? 'oui' : 'non, pas encore'), read: h.validated ? 'Sur des périodes jamais vues, le modèle fait mieux que le hasard.' : 'Sur des périodes jamais vues, le modèle ne fait pas mieux que le hasard.',
      body: V.hbars([{label: 'Le modèle a vu juste', v: h.acc * 100, color: h.validated ? C.up : C.acc}, {label: 'En disant toujours « hausse »', v: (h.baseOos || h.base) * 100, color: '#4a5468'}], {max: 100, fmt: v => num(v, 1) + ' %'}) +
        (cal.length > 2 ? `<div class="qh">Quand il annonce X % de chances de hausse, combien de fois ça monte</div>` + V.hbars(cal.map(c => ({label: `annonce ${num(c.p * 100, 1)} %`, v: c.freq * 100, mark: c.p * 100, markText: 'annoncé', color: '#33415c', txt: num(c.freq * 100, 0) + ' %'})), {max: 100, cls: 'slim'}) : ''), foot: `${num(h.neff, 0)} périodes de test séparées`});
  }

  // ---------- V74 : actualité ----------
  // nw.d : dernière réponse ; nw.coin : crypto choisie à la main (null : celle du graphique) ; nw.all : montrer aussi l'ordinaire
  const nw = {d: null, top: null, err: '', coin: null, sym: '', all: false, seq: 0, timer: null, fr: new Map(), tr: null, busy: false}, NM = {BTC: 'Bitcoin', ETH: 'Ethereum', SOL: 'Solana', HYPE: 'Hyperliquid', ZEC: 'Zcash', PUMP: 'Pump.fun'};
  const nwCoins = () => ((nw.d || nw.top || {}).coins) || (LT.st.cfg && LT.st.cfg.symbols || []).map(base);
  function nwCoin() {
    if (nw.sym !== LT.st.symbol) { nw.sym = LT.st.symbol; nw.coin = null; }               // autre paire sur le graphique : le filtre la suit
    return nw.coin !== null ? nw.coin : nwCoins().includes(base(LT.st.symbol)) ? base(LT.st.symbol) : '';
  }
  const now = () => (LT.serverNow ? LT.serverNow() : Date.now()), hm = t => new Intl.DateTimeFormat('fr-FR', {hour: '2-digit', minute: '2-digit'}).format(new Date(t));
  const nwDay = t => { const a = new Date(t), b = new Date(now()), d = Math.round((new Date(b.getFullYear(), b.getMonth(), b.getDate()) - new Date(a.getFullYear(), a.getMonth(), a.getDate())) / D); return d <= 0 ? 'Aujourd\'hui' : d === 1 ? 'Hier' : cap(new Intl.DateTimeFormat('fr-FR', {weekday: 'long', day: 'numeric', month: 'long'}).format(a)); };
  const raw = x => x.lang !== 'fr' && nw.tr && nw.fr.get(x.title) || x.title, title = x => esc(raw(x)), link = (x, t) => (/^https?:\/\//.test(x.url) ? `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${t}</a>` : t);
  const by = g => { const n = g.n - 1; return esc(g.src) + (n > 0 ? ` et ${n} autre${n > 1 ? 's' : ''}` : ''); };
  // ce que le prix a fait : [valeur en %, mots courts] ; le mouvement d'avant la parution passe devant quand c'est lui l'anormal
  function moved(g) { const m = g.move; if (!m) return null; return m.k === 'before' ? [m.before, 'dans les 3 h d\'avant'] : m.k === 'near' ? [m.near, 'à la parution'] : [m.h1, m.done ? 'en 1 heure' : 'depuis']; }
  const odd = g => !!(g.move && g.move.odd);
  // V75 : le serveur n'envoie que ce qui est vérifié (engine/verite.py). Vérifiée depuis moins d'une heure : la ligne dit depuis quand.
  const fresh = g => ok(g.sure_at) && now() - g.sure_at < 36e5, since = t => ago(Date.now() - (now() - t));
  const truth = g => { const t = g.truth; return t ? `<em class="vr ok" title="${esc(t.why)}">${icon('ok', 12)}${esc(t.label)}${fresh(g) && t.s !== 'off' ? ' ' + since(g.sure_at) : ''}</em>` : ''; };
  function nwRow(g, small) {
    const q = moved(g), big = odd(g), p = (g.move && g.move.path) || [], up = q && q[0] >= 0;
    const eff = !q ? '' : `<span class="nw-e${big ? up ? ' up' : ' dn' : ''}"><b>${pct(q[0])}</b><small>${esc(g.on)} ${q[1]}</small></span>`;
    const body = `<time title="${esc(day(g.t, 'dm'))}${g.vague ? ', heure inconnue' : ' à ' + hm(g.t)}">${g.vague ? '–' : hm(g.t)}</time><span class="nw-t"><b>${title(g)}</b><small>${truth(g)}${g.level === 3 ? '<em class="hot">Majeure</em>' : ''}${by(g)} · ${g.vague ? day(g.t, 'dm') : 'parue ' + since(g.t)}${g.theme ? ' · ' + esc(g.theme) : ''}</small></span>` +
      (big && p.length > 5 && !small ? V.spark(p.map(x => x[1]), {w: 74, h: 26, color: up ? C.up : C.dn}) : '<i></i>') + eff;
    const cls = `nw l${g.level}`, t = g.truth;
    if (small) return `<a class="${cls}" href="#/macro/news">${body}</a>`;
    const m = g.move, w = m && [`${esc(g.on)} : <b>${pct(m.h1)}</b> ${m.done ? 'entre 10 minutes avant la parution et une heure après' : 'depuis la parution'} ; d'habitude, ±${num(m.usual, 1)} % en une heure.`,
      ok(m.before) && Math.abs(m.before) >= 2 * m.usual ? `Dans les 3 heures d'avant : <b>${pct(m.before)}</b>.` : '', m.k === 'near' ? `D'une demi-heure avant la parution à 20 minutes après : <b>${pct(m.near)}</b>.` : '', ok(m.since) && m.done ? `Depuis la parution : <b>${pct(m.since)}</b>.` : ''].filter(Boolean).join(' ');
    return `<details class="nwd" data-ev="nw${esc(g.id)}"${opened.has('nw' + g.id) ? ' open' : ''}><summary class="${cls}">${body}</summary><div class="nw-x">${t ? `<p class="nw-v">${esc(t.why)}</p>` : ''}${w ? `<p>${w}</p>` : ''}<ul>${[g, ...g.more].map(x => `<li>${link(x, title(x))}<small>${esc(x.src)}${ok(x.at) ? ', ' + hm(x.at) : ''}</small></li>`).join('')}</ul></div></details>`;
  }
  function nwBar() {
    const c = nwCoin(), d = nw.d, S = (d && d.sources) || [], good = S.filter(s => s.good).length, live = d && d.read && now() - d.read < 3e5;
    return `<div class="nw-b">${V.pick('Crypto', [['', 'Tout'], ...nwCoins().map(k => [k, k]), ['ECO', 'Économie']], c, 'coin')}<span class="nw-s">${d && d.ready ? `<i class="${live ? 'on' : ''}"></i>${live ? `en direct · ${good} source${good > 1 ? 's' : ''} sur ${S.length}` : d.read ? `dernière lecture ${ago(Date.now() - (now() - d.read))}` : 'première lecture…'}` : ''}</span>
      ${'Translator' in window ? `<button type="button" class="ibt" data-tr aria-pressed="${!!nw.tr}" title="Traduction faite par ton navigateur, sur ton ordinateur">${nw.busy ? 'Traduction…' : nw.tr ? 'Titres d\'origine' : 'Traduire en français'}</button>` : ''}</div>`;
  }
  // montrée comme vérifiée, puis démentie, contredite ou plus assez prouvée : on le dit, au lieu de l'effacer en silence
  const nwGone = (L, small) => (L || []).slice(0, small ? 1 : 3).map(g => `<p class="say no">${icon('cross', 16)}<span><b>À oublier</b> : <s>${title(g)}</s> ${esc(g.label)} ${since(g.at)}. ${esc(g.why)}${g.den ? ` ${link(g.den, title(g.den))}` : ''}</span></p>`).join('');
  // ce qui vient d'être vérifié : moins d'une heure, le plus récent en premier
  const nwFresh = () => ((nw.d && nw.d.items) || []).filter(g => g.sure && fresh(g)).sort((a, b) => b.sure_at - a.sure_at).slice(0, 5);
  function nwNow() {
    const d = nw.d; if (!d || !d.ready) return '';
    const L = nwFresh(), G = nwGone(d.gone), H = (d.hot || []).map(h => `<p class="say">${icon('info', 16)}<span><b>${esc(NM[h.coin] || h.coin)} bouge plus que d'habitude</b> : ${pct(h.move)} en 15 minutes. Ses sources sont relues toutes les 30 secondes.</span></p>`).join('');
    if (!L.length && !H && !G) return '';
    return V.card({title: L.length ? 'Tout juste vérifié' : G ? 'Rectificatif' : 'En ce moment', cls: 'nws', help: 'Ce que le terminal a pu vérifier depuis moins d\'une heure. L\'heure à gauche est celle de la parution : une annonce sensible (piratage, justice, Fed, ETF) attend au moins une heure sans démenti avant d\'apparaître ici.',
      body: G + L.map(g => nwRow(g)).join('') + H});
  }
  function nwList() {
    const c = nwCoin(), d = nw.d, T = c === 'ECO' ? 'Fed, économie, géopolitique' : c ? NM[c] || c : 'Toute l\'actualité', tog = V.pick('Tri', [['', 'Important'], ['1', 'Tout']], nw.all ? '1' : '', 'nall');
    const help = 'Une nouvelle est « importante » d\'après trois choses : ce que le prix a fait autour de sa parution, comparé à ses mouvements habituels ; le nombre de journaux qui en parlent ; et le sujet. Seul ce qui est vérifié apparaît : l\'organisme concerné l\'a publié lui-même, ou au moins deux sources indépendantes le donnent, dont une rédaction reconnue. Dans un titre, […] remplace un chiffre qu\'un seul journal donne. Un mouvement en même temps ne prouve pas que la nouvelle en est la cause.';
    if (nw.err && !d) return V.card({title: T, body: V.empty('Actualité indisponible', nw.err)});
    if (!d) return V.card({title: T, body: V.load('Lecture des journaux…')});
    if (!d.ready) return V.card({title: T, body: V.empty('Pas d\'actualité', d.why)});
    const top = new Set(nwFresh().map(g => g.id)), A = d.items.filter(g => g.sure), L = A.filter(g => !top.has(g.id) && (nw.all || g.level >= 2)), none = A.length - top.size;
    const wait = d.wait ? ` ${d.wait} nouvelle${d.wait > 1 ? 's' : ''} des dernières 24 heures n'${d.wait > 1 ? 'ont' : 'a'} pas encore assez de preuves : ${d.wait > 1 ? 'elles ne sont pas montrées' : 'elle n\'est pas montrée'}.` : '';
    if (!L.length) return V.card({title: T, help, right: tog, foot: wait.trim(), body: !d.read && d.first ? V.empty('Aucun journal ne répond', 'Vérifie ta connexion. Le terminal réessaie tout seul.') : !d.first ? V.load('Lecture des journaux…')
      : V.empty(none > 0 || top.size ? 'Rien d\'autre d\'important, vérifié' : 'Rien de vérifié pour l\'instant', none > 0 ? `${none} nouvelle${none > 1 ? 's' : ''} ordinaire${none > 1 ? 's' : ''} vérifiée${none > 1 ? 's' : ''} : clique sur « Tout » pour les voir.` : 'Le terminal continue de chercher.')});
    let last = '';
    return V.card({title: T, cls: 'nws', help, right: tog, body: L.map(g => { const k = nwDay(g.t), h = k !== last ? `<h4>${k}</h4>` : ''; last = k; return h + nwRow(g); }).join(''), foot: `Clique sur une nouvelle pour ouvrir les articles, sur le site du journal.${wait}`});
  }
  function nwSide() {
    const d = nw.d, T = 'Ce qui a le plus bougé autour d\'une nouvelle'; if (!d || !d.ready) return '';
    const L = d.items.filter(g => g.sure && g.level >= 2 && odd(g) && moved(g)).sort((a, b) => Math.abs(moved(b)[0]) - Math.abs(moved(a)[0])).slice(0, 4), m = Math.max(...L.map(g => Math.abs(moved(g)[0])), 1);
    const src = V.more('Les journaux lus', `<div class="nw-src">${d.sources.map(s => `<span class="${s.good ? 'ok' : 'no'}">${icon(s.good ? 'ok' : 'cross', 14)}${esc(s.name)}<small>${s.good ? (ok(s.lag) ? `arrive en ${s.lag < 90 ? s.lag + ' s' : num(s.lag / 60) + ' min'}` : 'lu ' + ago(Date.now() - (now() - s.ok))) : esc(s.error || 'pas encore lu')}</small></span>`).join('')}</div>`);
    return V.card({title: T, help: 'Mouvement du prix autour de la parution, sur les sept derniers jours. Il est retenu à partir de quatre fois le mouvement habituel d\'une heure.', body: (L.length ? V.hbars(L.map(g => ({label: raw(g).length > 74 ? raw(g).slice(0, 72).trimEnd() + '…' : raw(g), sub: `${day(g.t, 'dm')}, ${g.on} ${moved(g)[1]}`, v: moved(g)[0], txt: pct(moved(g)[0])})), {div: true, max: m})
      : V.empty('Aucun mouvement anormal autour d\'une nouvelle', 'Sur les sept derniers jours, avec ce filtre.')) + src});
  }
  // une de la synthèse : les trois nouvelles les plus fortes des dernières 48 heures
  function nwTop() {
    const d = nw.top, v = d && d.ready && (d.live || [])[0], live = v && !d.items.slice(0, 3).some(g => g.id === v.id) ? v : null, G = d && d.ready ? nwGone(d.gone, true) : ''; if (!d || !d.ready || !d.items.length && !live && !G) return '';
    return V.card({title: 'À la une', cls: 'nws', right: '<a href="#/macro/news">Toute l\'actualité</a>', body: G + (live ? '<h4>Tout juste vérifié</h4>' + nwRow(live, true) + (d.items.length ? '<h4>Depuis 48 heures</h4>' : '') : '') + d.items.slice(0, 3).map(g => nwRow(g, true)).join('')});
  }
  async function pullNews() {
    const id = ++nw.seq, c = nwCoin(), mine = tab === 'news';
    try { const r = await LT.api(mine ? '/api/news?coin=' + encodeURIComponent(c) : '/api/news?top=3'); if (id !== nw.seq) return; if (mine) { if ((r.coin || '') !== c && r.ready) return; nw.d = r; } else nw.top = r; nw.err = ''; }
    catch (e) { if (id !== nw.seq) return; nw.err = e.message; }
    if (nw.tr) await translate();
    render();
  }
  async function translate() {
    for (const g of (nw.d && nw.d.items) || []) for (const x of [g, ...g.more]) if (x.lang !== 'fr' && !nw.fr.has(x.title)) { try { nw.fr.set(x.title, await nw.tr.translate(x.title)); } catch (e) { return; } }
  }
  async function toggleTr() {
    if (nw.tr) nw.tr = null;
    else {
      nw.busy = true; render(true);
      try { nw.tr = await window.Translator.create({sourceLanguage: 'en', targetLanguage: 'fr'}); await translate(); } catch (e) { nw.tr = null; LT.toast && LT.toast('Ton navigateur ne peut pas traduire ici.'); }
      nw.busy = false;
    }
    render(true);
  }

  // ---------- page ----------
  const PARTS = {
    sum: [['c4', 'wind', wind], ['c8', 'cone', cone], ['', 'top', nwTop], ['c6', 'odds', odds], ['c6', 'scen', scen], ['', 'next', nextEv]],
    news: [['', 'nbar', nwBar], ['', 'nnow', nwNow], ['c8', 'nlist', nwList], ['c4', 'nside', nwSide]],
    cal: [['c7', 'up', upc], ['c5', 'past', past], ['c6', 'typ', typical], ['c6', 'surp', surp]],
    eco: [['c7', 'fed', fedCard], ['c5', 'quad', quad], ['c4', 'grow', () => comp('growth')], ['c4', 'infl', () => comp('inflation')], ['c4', 'rec', reces], ['c6', 'proj', proj], ['c6', 'stm', statement], ['', 'more', ecoMore]],
    market: [['c4', 'mk', markets], ['c4', 'corr', corr], ['c4', 'fng', fng], ['c4', 'dom', dom], ['c4', 'alts', alts], ['c4', 'after', after]],
    trend: [['c4', 'bias', bias], ['c4', 'why', why], ['c4', 'prob', prob], ['c7', 'lev', lev], ['c5', 'model', model]]};
  const opened = new Set(), SUB = {sum: 'Le décor économique, et ce qu\'il peut changer pour le Bitcoin', news: 'Seulement ce qui est vérifié, et ce que le prix a fait', cal: 'Ce qui arrive, et ce que ça fait d\'habitude', eco: 'Où va l\'économie américaine, et la Fed avec elle', market: 'Ce que font les autres marchés, et où va l\'argent', trend: 'De quel côté penche la paire, et avec quelles preuves'};
  function head() {
    const L = list[per], I = !L ? [] : per === 'w' ? L.weeks.map(x => [x.week, weekName(x.week) + (x.current ? ' (en cours)' : '')]) : L.months.map(x => [x.month, cap(x.label) + (x.current ? ' (en cours)' : '')]), now = want[per] || (L && L.current) || '';
    return `<div class="ph"><h1>Macro</h1><span class="s">${SUB[tab]}${tab === 'trend' ? ' · ' + esc(base(LT.st.symbol)) : ''}</span><div class="rt">${tab === 'trend' || tab === 'news' ? '' : V.pick('Bilan', [['w', 'Semaine'], ['m', 'Mois']], per, 'per') + (I.length ? `<select class="sel" id="mxArch" title="Bilans précédents">${I.map(([k, n]) => `<option value="${esc(k)}"${k === now ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>` : '') +
      (tab === 'news' ? '' : `<button type="button" class="ibt" data-card title="Le bilan en image, comme sur Telegram">${icon('share', 16)}<span>Image</span></button>`)}</div></div><div class="tabs" role="tablist">${TABS.map(([k, n]) => `<button type="button" role="tab" data-mtab="${k}" class="${k === tab ? 'on' : ''}" aria-selected="${k === tab}">${n}</button>`).join('')}</div>`;
  }
  function note() {
    const r = cur(), E = []; if (err[per]) E.push(`Bilan indisponible : ${err[per]}`);
    if (r && r.hasFred === false) E.push('Les chiffres officiels américains ne sont pas encore arrivés : le bilan est incomplet, le terminal réessaie toutes les 3 heures.');
    if (r && r.reconstructed) E.push('Bilan refait après coup, avec les seuls chiffres publiés à l\'époque.');
    return E.map(t => `<p class="bnr">${icon('info', 16)}${esc(t)}</p>`).join('');
  }
  function put(k, fn, force) {
    const el = box && box.querySelector(`[data-part="${k}"]`); if (!el || (!force && el.matches(':hover') && el.querySelector('.hv:not([style*="none"])'))) return;     // pas de dessin sous la souris
    let h; try { h = fn(); } catch (e) { LT.showErr(e, 'page Macro'); h = V.card({body: V.empty('Cette partie a rencontré une erreur', e.message)}); }
    const key = h.replace(/data-vz="\d+"/g, '') + (/data-vz=/.test(h) ? stamp : ''); if (sig[k] === key && !force) return;
    sig[k] = key; V.swap(el, h, force);
  }
  let shown = '', stamp = '';
  function render(force) {
    if (!box || !on) return;
    const neu = shown !== tab;
    if (neu) { box.innerHTML = `<div data-part="head"></div><div data-part="note"></div><div class="gr" id="mxGrid">${PARTS[tab].map(([c, k]) => `<div class="${c}" data-part="${k}"></div>`).join('')}</div>`; Object.keys(sig).forEach(k => delete sig[k]); shown = tab; }
    const r = cur(); stamp = [per, r && r.built, rep.m && rep.m.built, rep.w && rep.w.built, tab === 'trend' || tab === 'market' ? an && Math.floor(an.t / 6e4) + an.symbol : ''].join('|');
    put('head', head, force); put('note', note, force);
    const tb = (neu || force) && box.querySelector('.tabs'), cu = tb && tb.querySelector('.on'); if (cu && tb.scrollWidth > tb.clientWidth) tb.scrollLeft = cu.offsetLeft - (tb.clientWidth - cu.offsetWidth) / 2;      /* téléphone : l'onglet ouvert reste visible */
    PARTS[tab].forEach(([, k, fn]) => put(k, fn, force));
  }
  async function pull(k) {                                               // la dernière demande gagne : changer de semaine pendant un chargement n'est plus ignoré
    const id = ++seq[k], key = want[k];
    try { const r = await LT.api((k === 'w' ? '/api/macroweek?week=' : '/api/macromonth?month=') + encodeURIComponent(key)); if (id !== seq[k]) return; rep[k] = r; err[k] = ''; }
    catch (e) { if (id !== seq[k]) return; err[k] = e.message; if (key) rep[k] = null; }
    render();
  }
  async function lists() {
    try { const [a, b] = await Promise.all([LT.api('/api/macroweeks'), LT.api('/api/macromonths')]); list.w = a; list.m = b; if (on) put('head', head); } catch (e) { /* le bilan en cours reste lisible */ }
  }
  function choose(t) { tab = TABS.some(x => x[0] === t) ? t : 'sum'; try { localStorage.setItem(KEY, tab); } catch (e) { /* navigateur sans stockage */ } render(); if (tab === 'news' || tab === 'sum') pullNews(); }
  function init(lt, el) {
    LT = lt; box = el; if (!box) return;
    if (typeof Fil !== 'undefined') Fil.on(() => { if (on && (tab === 'news' || tab === 'sum')) pullNews(); });              // V75 : relue dès que l'actualité change
    box.addEventListener('click', e => {
      const q = s => e.target.closest(s);
      if (q('[data-coin]')) { nw.coin = q('[data-coin]').dataset.coin; nw.d = null; render(true); pullNews(); }
      else if (q('[data-nall]')) { nw.all = !!q('[data-nall]').dataset.nall; render(true); }
      else if (q('[data-tr]')) toggleTr();
      else if (q('[data-mtab]')) { choose(q('[data-mtab]').dataset.mtab); window.scrollTo(0, 0); }
      else if (q('[data-per]')) { per = q('[data-per]').dataset.per; if (!rep[per]) pull(per); render(true); }
      else if (q('[data-card]')) LT.showCard(per === 'w' ? 'week' : 'month', want[per]);
    });
    box.addEventListener('change', e => { if (e.target.id === 'mxArch') { want[per] = e.target.value === (list[per] || {}).current ? '' : e.target.value; rep[per] = null; render(true); pull(per); } });
    box.addEventListener('toggle', e => { const d = e.target, k = d.dataset && d.dataset.ev; if (k) { if (d.open) opened.add(k); else opened.delete(k); } }, true);
  }
  function show(sub) {
    on = true; shown = ''; if (sub && TABS.some(x => x[0] === sub)) tab = sub;
    render(); if (!list.w) lists(); pull('w'); pull('m'); pullNews(); clearInterval(nw.timer); nw.timer = setInterval(() => { if (!document.hidden && (tab === 'news' || tab === 'sum')) pullNews(); }, typeof Fil !== 'undefined' ? 6e4 : 2e4); clearInterval(timer); timer = setInterval(() => { ['w', 'm'].forEach(k => { if (!want[k]) pull(k); }); }, 3e5);
  }
  return {init, show, hide: () => { on = false; clearInterval(timer); clearInterval(nw.timer); }, onAnalysis: a => { an = a; if (on && tab === 'news' && nw.sym !== LT.st.symbol) { nw.d = null; pullNews(); } render(); }, _: {windPos, biasPos, oddsRows, events, FNG, nw, nwRow, nwBar, nwNow, nwList, nwSide, nwTop, nwCoin, pullNews, setTab: t => { tab = t; on = true; }, set: o => { if (o.an) an = o.an; if (o.w) rep.w = o.w; if (o.m) rep.m = o.m; if (o.per) per = o.per; if (o.LT) LT = o.LT; }, part: k => Object.values(PARTS).flat().find(p => p[1] === k)[2]()}};
})();
if (typeof module !== 'undefined') module.exports = Macro;
