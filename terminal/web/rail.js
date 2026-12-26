// V69 : panneau de droite du graphique. Une colonne d'icônes, un sujet à la fois : Marché (l'essentiel de la paire), Idées (en cours, avec
// leur avancée entre le stop et l'objectif), Niveaux (au-dessus et en dessous du prix), Agenda (prochaines annonces) et Objets (tes dessins).
// Il remplace les huit anciens onglets de texte (Lecture, Niveaux, Ma stratégie, Contexte, Stats, Liquidité, VP, Alertes).
var Rail = (() => {                                                      // rechargeable (voir app.js, loadMissing)
  'use strict';
  let LT = null, box = null, cur = null, html = '', levTab = 'zones', levAll = false;
  const {esc, ok, num, sgn, pct, pc, icon, day, help, C} = VIZ;
  const st = () => LT.st, base = s => String(s || '').replace('USDT', '');
  const OPEN = ['pending', 'active', 'tp1'];
  const price = () => { const d = st().data; return d ? LT.livePrice(d) : null; };
  const pxOf = sym => { const S = st(); if (sym === S.symbol && S.data) return LT.livePrice(S.data); const o = ((S.ov && S.ov.symbols) || []).find(x => x.symbol === sym); return o ? o.price : null; };
  const head = (t, right) => `<h2>${t}${right || ''}<button type="button" class="x" data-railx title="Fermer le panneau" aria-label="Fermer le panneau">×</button></h2>`;
  const none = (t, sub) => `<div class="em">${esc(t)}${sub ? `<small>${esc(sub)}</small>` : ''}</div>`;

  // ---------- Marché ----------
  // plus bas et plus haut des dernières 24 heures ; V70 : donnés par le serveur, les mêmes sur toutes les unités de temps
  function dayRange(p) {
    const S = st(), o = ((S.ov && S.ov.symbols) || []).find(x => x.symbol === S.symbol) || {};
    return ok(o.lo24) && ok(o.hi24) ? [Math.min(p, o.lo24), Math.max(p, o.hi24)] : [p, p];
  }
  // les quatre chiffres qui disent qui tient le marché ; le mot dit le sens, la couleur ne fait que l'appuyer
  function pulse(c) {
    const f = c.funding || {}, oi = c.oi || {}, cv = c.cvd || {}, g = (c.ls && c.ls.global) || {}, out = [];
    if (ok(cv.buy24h)) out.push(VIZ.stat({label: 'Acheteurs pressés', value: pc(cv.buy24h), sub: cv.buy24h > 51 ? 'ils mènent, 24 h' : cv.buy24h < 49 ? 'les vendeurs mènent' : 'à l\'équilibre, 24 h', tone: cv.buy24h > 51 ? 'up' : cv.buy24h < 49 ? 'dn' : '',
      help: 'Part des achats au prix du marché dans le volume des perpétuels sur 24 heures. Au-dessus de 51 %, les acheteurs sont les plus pressés.'}));
    if (ok(oi.d24h)) out.push(VIZ.stat({label: 'Positions ouvertes', value: pct(oi.d24h), sub: oi.d24h > 1 ? 'du levier entre' : oi.d24h < -1 ? 'du levier sort' : 'stable, 24 h',
      help: 'Variation de l\'intérêt ouvert sur 24 heures : le total des positions à levier. S\'il monte avec le prix, de nouveaux acheteurs arrivent ; s\'il baisse, des positions se ferment.'}));
    if (ok(f.now)) out.push(VIZ.stat({label: 'Funding', value: sgn(f.now, 3) + ' %', sub: f.now > 0.03 ? 'acheteurs trop chargés' : f.now < -0.005 ? 'vendeurs trop chargés' : 'normal', tone: f.now > 0.03 || f.now < -0.005 ? 'amb' : '',
      help: 'Ce que les acheteurs à levier paient aux vendeurs, ramené à 8 heures (l\'inverse s\'il est négatif). Très haut : trop d\'acheteurs, une purge devient possible.'}));
    if (ok(g.long)) out.push(VIZ.stat({label: 'Comptes à l\'achat', value: pc(g.long * 100), sub: g.long > 0.65 ? 'la foule est acheteuse' : g.long < 0.45 ? 'la foule est vendeuse' : 'partagés', tone: g.long > 0.65 || g.long < 0.45 ? 'amb' : '',
      help: 'Part des comptes Binance positionnés à la hausse. Quand presque tout le monde est du même côté, le mouvement inverse fait mal.'}));
    const o = st().symbol === 'BTCUSDT' && (st().data || {}).opt;            // V71 : les options du Bitcoin, et leur page au clic
    if (o) {
      out.push(VIZ.stat({label: 'Paris d\'options', value: o.dir > 0 ? 'Hausse' : o.dir < 0 ? 'Baisse' : 'Partagés', sub: (o.dir ? ['', 'un peu', 'nettement', 'très nettement'][o.level] : 'à l\'équilibre') + ', 24 h', tone: o.dir > 0 ? 'up' : o.dir < 0 ? 'dn' : '', href: '#/options/flux',
        help: 'De quel côté penchent les options achetées et vendues depuis 24 heures sur Deribit, d\'après celui qui était pressé à chaque échange. Ce n\'est pas un signal : clique pour le détail et ce que ça a valu.'}));
      if (ok(o.lo) && ok(o.hi)) out.push(VIZ.stat({label: 'D\'ici demain', value: `${num(o.lo / 1000, 1)} à ${num(o.hi / 1000, 1)} k`, sub: '8 chances sur 10', href: '#/options/amplitude', help: `Entre ${num(o.lo, 0)} et ${num(o.hi, 0)} $ : la fourchette que paient les options. En vrai, depuis 2021, le prix y a fini 88 fois sur 100.`}));
    }
    return out.length ? `<div class="sts s2">${out.join('')}</div>` : '';
  }
  function near(d, p) {                                // deux zones au-dessus, deux en dessous
    const z = LT.byId(d.zones), pick = a => a.map(i => z[i]).filter(Boolean), up = pick(d.ladder.above).slice(-2), dn = pick(d.ladder.below).slice(0, 2);
    if (!up.length && !dn.length) return '';
    return `<h4>Niveaux les plus proches</h4>${up.map(q => zoneRow(q, d, p)).join('')}<div class="lvp">${LT.fmtP(p)}<span>prix</span></div>${dn.map(q => zoneRow(q, d, p)).join('')}`;
  }
  // V74 : la nouvelle la plus forte des 48 dernières heures sur cette crypto (page Macro, onglet Actualité), relue chaque minute
  // V75 : prévenue par le terminal (fil.js) dès que l'actualité change ; vérifiées seulement. live : tout juste vérifiée ; gone : montrée, puis démentie
  const news = {sym: '', at: 0, g: null, live: null, gone: null};
  function pullNews() {
    const S = st().symbol, t = Date.now(); if (news.sym === S && t - news.at < 6e4) return;
    if (news.sym !== S) news.g = news.live = news.gone = null;
    news.sym = S; news.at = t;
    LT.api('/api/news?top=1&coin=' + base(S)).then(r => { if (news.sym === S) { const at = L => (L && L[0] ? {...L[0], skew: Date.now() - r.now} : null), k = () => [news.g, news.live, news.gone].map(x => x ? x.id + x.title : '').join('|'), was = k(); news.g = at(r.items); news.live = at(r.live); news.gone = at(r.gone); if (k() !== was && cur === 'market') paint(); } }, () => {});
  }
  function newsRow() {
    pullNews(); if (news.sym !== st().symbol) return '';
    const g = news.g, l = news.live && !(g && g.id === news.live.id) ? news.live : null, x = news.gone;
    return (x ? `<h4>À oublier</h4><a class="nwr bad" href="#/macro/news"><b>${esc(x.title)}</b><small><em class="vr no" title="${esc(x.why)}">${icon('cross', 12)}${esc(x.label)}</em>${VIZ.ago(x.at + x.skew)}</small></a>` : '') + (l ? newsOne(l, 'Tout juste vérifié') : '') + (g ? newsOne(g, g.level === 3 ? 'Nouvelle majeure' : 'Dernière nouvelle importante') : '');
  }
  // V75 : une nouvelle majeure, vérifiée depuis moins de trois heures, ou une nouvelle à oublier : dite une fois, quelle que soit la page ouverte
  function once(id, text) {
    let L = []; try { L = JSON.parse(localStorage.getItem('lt.majeures') || '[]'); } catch (e) { /* navigateur sans stockage */ }
    if (L.includes(id)) return;
    try { localStorage.setItem('lt.majeures', JSON.stringify([...L, id].slice(-30))); } catch (e) { /* idem */ }
    LT.toast(text);
  }
  function major() {
    LT.api('/api/news?top=1').then(r => {
      const g = (r.items || [])[0], x = (r.gone || [])[0], late = t => r.now - t > 108e5;
      if (x && x.level > 1 && !late(x.at)) once('x' + x.id, `À oublier : « ${x.title} ». ${x.label}.`);
      if (g && g.level === 3 && !late(Math.max(g.t, g.sure_at || 0))) once(g.id, 'Nouvelle majeure : ' + g.title);
    }, () => {});
  }
  function newsOne(g, name) {
    const m = g.move, v = m ? m[m.k] : null, hot = m && m.odd, t = g.truth;
    return `<h4>${name}</h4><a class="nwr l${g.level}" href="#/macro/news"><b>${esc(g.title)}</b><small>${t ? `<em class="vr ok" title="${esc(t.why)}">${icon('ok', 12)}${esc(t.label)}</em>` : ''}${esc(g.src)}${g.n > 1 ? ` et ${g.n - 1} autre${g.n > 2 ? 's' : ''}` : ''} · ${VIZ.ago(g.t + g.skew)}${ok(v) ? ` · ${esc(g.on)} <em class="${hot ? v >= 0 ? 'up' : 'dn' : ''}">${pct(v)}</em>` : ''}</small></a>`;
  }
  function market() {
    const S = st(), d = S.data, an = S.an && S.an.symbol === S.symbol ? S.an : null, p = price();
    if (!d || p == null) return head(`${esc(base(S.symbol))} / USDT`) + VIZ.load('Lecture du marché…');
    const [lo, hi] = dayRange(p), ch = LT.change24(S.symbol), c = an ? an.context || {} : {}, g = LT.cbGap && LT.cbGap();
    const up = an && an.macro && (an.macro.upcoming || []).find(e => e.t > Date.now() && e.impact >= 2);
    return head(`${esc(base(S.symbol))} / USDT`, `<span class="muted small">perpétuel Binance</span>`) +
      `<div class="mk"><div><div class="big" data-big>${LT.fmtP(p)}</div>${ok(ch) ? `<span class="tg ${ch >= 0 ? 'up' : 'dn'}">${ch >= 0 ? '▲' : '▼'} ${num(Math.abs(ch), 2)} % en 24 h</span>` : ''}</div>${an ? VIZ.spark(an.spark.slice(-25), {w: 118, h: 46}) : ''}</div>` +
      (hi > lo ? `<div class="rng" title="Où est le prix entre le plus bas et le plus haut des 24 dernières heures"><i style="left:${num((p - lo) / (hi - lo) * 100, 1).replace(',', '.')}%"></i></div><div class="rl"><span>${LT.fmtP(lo)}</span><span>24 heures</span><span>${LT.fmtP(hi)}</span></div>` : '') +
      (c.regime && c.regime.label ? `<p class="say">${icon('info', 16)}<span>${esc(c.regime.label)}</span></p>` : '') + pulse(c) +
      (g ? `<div class="kv"><span>Coinbase ${help('Prix en dollars sur Coinbase, surtout des clients américains. Plus cher que Binance : l\'argent américain achète.')}</span><b>${LT.fmtP(g.price)}</b><em class="${g.pct > 0.02 ? 'up' : g.pct < -0.02 ? 'dn' : 'muted'}">${pct(g.pct, 2)}</em></div>` : '') +
      near(d, p) + newsRow() + (up ? `<h4>Prochaine annonce</h4>${VIZ.evRow(up, true)}` : '');
  }

  // ---------- Niveaux ----------
  const gradeCol = g => g >= 11 ? C.warn : g >= 9 ? '#d9a441' : '#5d6a83';
  // noms de niveaux en français courant : « PDH » devient « haut d'hier », « pwVAH » devient « haut de valeur, semaine dernière »
  const NOW = {d: 'du jour', w: 'de la semaine', m: 'du mois', y: 'de l\'année'}, PREV = {d: 'd\'hier', w: 'de la semaine dernière', m: 'du mois dernier', y: 'de l\'année dernière'};
  const WHAT = {POC: 'Volume max', VAH: 'Haut de valeur', VAL: 'Bas de valeur', HVN: 'Zone de gros volume'};
  function plain(n) {
    let m;
    if ((m = /^P([DWMY])([HL])$/.exec(n))) return [0, `${m[2] === 'H' ? 'Haut' : 'Bas'} ${PREV[m[1].toLowerCase()]}`];
    if ((m = /^(p?)([dwmy])(POC|VAH|VAL|HVN)$/.exec(n))) return [m[3] === 'POC' ? 1 : 3, `${WHAT[m[3]]} ${(m[1] ? PREV : NOW)[m[2]]}`];
    if ((m = /^([dwmy])VWAP(\+2σ|-2σ)?$/.exec(n))) return [m[2] ? 4 : 2, `Prix moyen ${NOW[m[1]]}${m[2] ? m[2][0] === '+' ? ', bande haute' : ', bande basse' : ''}`];
    if ((m = /^([dwmy])Open$/.exec(n))) return [4, `Ouverture ${NOW[m[1]]}`];
    if ((m = /^VP (\d+)j (POC|VAH|VAL|HVN)$/.exec(n))) return [m[2] === 'POC' ? 1 : 3, `${WHAT[m[2]]} sur ${m[1]} jours`];
    if ((m = /^nPOC ([JS])-(\d+)$/.exec(n))) return [2, `Volume max pas revu depuis ${m[2]} ${m[1] === 'J' ? 'jours' : 'semaines'}`];
    if ((m = /^Poor (high|low) (.+)$/.exec(n))) return [5, `${m[1] === 'high' ? 'Sommet' : 'Creux'} mal terminé (${m[2]})`];
    if ((m = /^Single prints (.+)$/.exec(n))) return [5, `Prix traversé très vite (${m[1]})`];
    if ((m = /^AVWAP (.+)$/.exec(n))) return [3, `Prix moyen depuis ${{'année préc.': 'l\'année dernière', 'mois préc.': 'le mois dernier', 'bas 1 an': 'le plus bas d\'un an', 'haut 1 an': 'le plus haut d\'un an', 'bas 3 mois': 'le plus bas de 3 mois', 'haut 3 mois': 'le plus haut de 3 mois'}[m[1]] || 'le ' + m[1].split('-').reverse().join('/')}`];
    if (n === 'Liq longs') return [3, 'Acheteurs à levier liquidés'];
    if (n === 'Liq shorts') return [3, 'Vendeurs à levier liquidés'];
    if (/^Stops acheteurs/.test(n)) return [3, 'Stops d\'acheteurs'];
    if (/^Stops vendeurs/.test(n)) return [3, 'Stops de vendeurs'];
    if (/^Rond /.test(n)) return [4, 'Chiffre rond'];
    return [6, n];
  }
  // un sommet (ou un creux) que le prix a déjà dépassé : ses stops sont pris, il ne reste qu'un repère
  const passed = (q, p) => !!q && ok(p) && (q.side === 'short' ? q.price < p : q.side === 'long' && q.price > p);
  function names(z, d) {
    const L = LT.byId(d.levels), px = price(), of = x => /^Stops /.test(x.name) && passed(x.pool, px) ? [5, x.pool.side === 'short' ? 'Ancien sommet' : 'Ancien creux'] : plain(x.name);
    const n = z.members.map(i => L[i]).filter(Boolean).map(x => ({raw: x.name, p: of(x)})).sort((a, b) => a.p[0] - b.p[0]);
    return {short: n.length ? n[0].p[1] : '', plus: n.length - 1, all: n.map(x => x.raw), long: n.map(x => ({raw: x.raw, txt: x.p[1]}))};
  }
  function zoneRow(z, d, p) {
    const g = z.grade || 0, k = z.key != null ? z.key : z.mid, n = names(z, d), sel = st().sel && st().sel.type === 'zone' && st().sel.id === z.id;
    return `<div class="lv${sel ? ' sel' : ''}" data-zone="${esc(z.id)}" title="${esc(n.long.map(x => x.txt).join(' + '))}"><span class="p">${LT.fmtP(k)}</span><span class="n"><span>${esc(n.short)}${n.plus > 0 ? ` <small>+${n.plus}</small>` : ''}</span><u title="Note ${g} sur 14"><i style="width:${Math.min(100, g / 14 * 100).toFixed(0)}%;background:${gradeCol(g)}"></i></u></span>` +
      `<span class="d">${z.side === 'in' ? 'dedans' : pct((k / p - 1) * 100, 1)}</span></div>${sel ? zoneMore(z, d) : ''}`;
  }
  function zoneMore(z, d) {
    const P = z.prob || {}, r = P.reach || {}, b = P.bounce, base0 = P.base, e = LT.edgeOf(b, base0), n = names(z, d);
    const rows = [];
    if (z.side !== 'in' && ok(r['24'])) rows.push({label: 'Touchée d\'ici 24 h', v: r['24'] * 100, txt: pc(r['24'] * 100), color: C.acc});
    if (b && b.n) rows.push({label: 'Rebond si touchée', v: b.p * 100, txt: pc(b.p * 100), color: e && e.cls === 'pos' ? C.up : e && e.cls === 'neg' ? C.dn : '#6f7f9d', mark: base0 && base0.n ? base0.p * 100 : null, markText: 'n\'importe quel prix'});
    return `<div class="lvm">${rows.length ? VIZ.hbars(rows, {max: 100}) : '<span class="muted small">Probabilités en cours de calcul…</span>'}` +
      (e ? `<p class="small">${e.cls === 'pos' ? '<span class="ss ok">' + icon('ok', 14) + 'Tient mieux</span> qu\'un prix au hasard' : e.cls === 'neg' ? '<span class="ss no">' + icon('cross', 14) + 'Tient moins bien</span> qu\'un prix au hasard' : '<span class="muted">Pas mieux qu\'un prix au hasard (repère blanc)</span>'}</p>` : '') +
      `<p class="small muted">${LT.fmtP(z.lo)} – ${LT.fmtP(z.hi)} · ${n.long.map(x => `<span title="${esc(x.raw + ' : ' + (LT.explain(x.raw) || x.txt))}">${esc(x.txt)}</span>`).join(' · ')}</p></div>`;
  }
  function poolRow(q, i, p, kind) {
    const s = (q.imp && q.imp.score) || q.score || 0, long = q.side === 'long', sel = st().sel && st().sel.type === kind && st().sel.id === i, SRC = {day: 'veille', week: 'semaine', month: 'mois'};
    const nm = kind === 'pool' ? (long ? 'acheteurs liquidés ici' : 'vendeurs liquidés ici') : esc(q.src || (long ? 'stops sous un plus bas' : 'stops au-dessus d\'un plus haut'));
    return `<div class="lv${sel ? ' sel' : ''}" data-${kind}="${i}"><span class="p">${LT.fmtP(q.price)}</span><span class="n"><span>${kind === 'pool' ? nm : SRC[q.src] || nm}</span><u title="Importance ${num(s)} sur 100"><i style="width:${Math.min(100, s).toFixed(0)}%;background:${long ? C.dn : C.up}"></i></u></span><span class="d">${pct((q.price / p - 1) * 100, 1)}</span></div>`;
  }
  // V72 : où est le prix face à chaque VWAP, avec les étoiles : du plus haut au plus bas, le prix au milieu
  function vwaps(p) {
    const R = Vwaps.rows().sort((a, b) => b.v - a.v); if (!R.length) return VIZ.load('Lecture des VWAP…');
    const big = R.filter(r => r.stars >= 2), up = big.filter(r => p > r.v).length, says = r => { const over = p > r.v, w = over ? 'au-dessus' : 'en dessous'; return r.days == null ? w : r.above !== over || r.days === 0 ? `passé ${over ? 'au-dessus' : 'dessous'} aujourd'hui` : `${w} depuis ${r.days} j`; };
    const row = r => `<div class="lv vw" title="Départ : ${esc(Vwaps.day(r.anchor))}"><span class="p">${LT.fmtP(r.v)}</span><span class="n"><span><i class="vwc" style="background:${Vwaps.color(r.key)}"></i>${esc(r.short)}</span><small>${says(r)}</small></span><span class="d">${pct((r.v / p - 1) * 100, 1)}${Vwaps.stars(r.stars)}</span></div>`;
    return `<p class="small" data-help="${esc(Vwaps.HELP)}">${big.length ? `Le prix est <b class="${up * 2 > big.length ? 'up' : up * 2 < big.length ? 'dn' : ''}">au-dessus de ${up} VWAP sur ${big.length}</b> parmi celles qui comptent (★★ et plus).` : 'Aucune VWAP importante en ce moment.'}</p>` +
      R.filter(r => r.v >= p).map(row).join('') + `<div class="lvp">${LT.fmtP(p)}<span>prix</span></div>` + R.filter(r => r.v < p).map(row).join('') + `<p class="small muted">${esc(Vwaps.RULE)}</p>`;
  }
  function levels() {
    const S = st(), d = S.data, p = price();
    if (!d || p == null) return head('Niveaux') + VIZ.load('Lecture des niveaux…');
    const TABS = [['zones', 'Zones'], ['pools', 'Liquidations'], ['ppools', 'Stops'], ['vwap', 'VWAP']], n = levAll ? 60 : 5;
    if (levTab === 'vwap') return head('Niveaux') + VIZ.pick('Type de niveaux', TABS, levTab, 'lev') + vwaps(p);                // V72
    let up = [], dn = [], inn = [], row, txt;
    if (levTab === 'zones') {
      const z = LT.byId(d.zones), get = a => a.map(i => z[i]).filter(Boolean); up = get(d.ladder.above); dn = get(d.ladder.below); inn = get(d.ladder.inside); row = q => zoneRow(q, d, p);
      txt = 'Prix où plusieurs niveaux se superposent. La barre donne leur solidité (sur 14).';
    } else {
      const src = levTab === 'pools' ? d.liquidity.pools : d.liquidity.pricePools || [], kind = levTab === 'pools' ? 'pool' : 'ppool';
      const L = src.map((q, i) => ({q, i})).filter(x => levTab === 'pools' || !passed(x.q, p)).sort((a, b) => b.q.price - a.q.price); up = L.filter(x => x.q.price >= p); dn = L.filter(x => x.q.price < p); row = x => poolRow(x.q, x.i, p, kind);
      txt = levTab === 'pools' ? 'Prix où des positions à levier seraient fermées de force (estimation). Des repères : rien ne montre que le prix y soit attiré.' : 'Plus hauts et plus bas visibles de tous : beaucoup de stops sont posés juste derrière. Le prix n\'y est pas attiré (mesuré sur 12 ans de Bitcoin).';
    }
    const more = up.length > n || dn.length > n;
    return head('Niveaux') + VIZ.pick('Type de niveaux', TABS, levTab, 'lev') + `<p class="small muted">${txt}</p>` +
      (up.length || dn.length || inn.length ? up.slice(-n).map(row).join('') + inn.map(row).join('') + `<div class="lvp">${LT.fmtP(p)}<span>prix</span></div>` + dn.slice(0, n).map(row).join('') : none('Rien à cette distance', 'La liste se remplit avec les données.')) +
      (more || levAll ? `<button type="button" class="wide" data-levall>${levAll ? 'Seulement les plus proches' : `Tout voir (${up.length + dn.length + inn.length})`}</button>` : '');
  }

  // ---------- Idées ----------
  function ideas() {
    const S = st(), D = S.sig && S.sig.desk;
    if (!D) return head('Idées de trade') + VIZ.load('Lecture des idées…');
    const T = (D.trades || []).filter(t => t.mode !== 'alerte'), live = T.filter(t => OPEN.includes(t.status)), done = T.filter(t => t.status === 'closed' && t.result && t.result !== 'expired').slice(0, 4), p = D.pace || {}, W = (S.sig.radar || {}).waves || {}, wv = k => W[k] ? (W[k].n >= W[k].need ? `vague : ${W[k].n}` : `${W[k].n} sur ${W[k].need}`) : '–';
    return head('Idées de trade', ok(p.sent) ? `<span class="tg">${p.sent} en 30 jours</span>` : '') +
      (live.length ? live.map(t => VIZ.trade(t, pxOf(t.symbol), {fmtP: LT.fmtP, buttons: `<button type="button" data-plan="${esc(t.id)}">${icon(shown(t) ? 'eye' : 'eyeoff', 15)}${t.symbol === S.symbol ? (shown(t) ? 'Dessinée' : 'Dessiner') : 'Voir ' + esc(base(t.symbol))}</button>`})).join('')
        : none('Aucune idée en cours', 'Une idée part quand au moins 5 cryptos donnent le même signal en 3 jours. Tu la reçois sur Telegram, même si elle est née terminal éteint.')) +
      (S.sig.radar ? `<h4>Radar : cryptos qui signalent</h4><div class="kv"><span>${VIZ.tag('Vente', 'dn')}</span><b>${wv('acheteurs')}</b></div><div class="kv"><span>${VIZ.tag('Achat', 'up')}</span><b>${wv('cassure')}</b></div>` : '') +
      (done.length ? `<h4>Dernières terminées</h4>${done.map(t => { const r = VIZ.resultOf(t); return `<div class="kv"><span>${t.side === 'long' ? 'Achat' : 'Vente'} ${esc(base(t.symbol))} <small>${day(t.created)}</small></span><b class="${r.tone}">${esc(r.word)}</b><em class="${r.tone}">${ok(r.pct) ? pct(r.pct) : ''}</em></div>`; }).join('')}` : '') +
      `<a class="wide" href="#/ideas">Tout le journal et les résultats</a>`;
  }
  const shown = t => t.symbol === st().symbol && st().planOn && LT.planVisible(t);

  // ---------- Agenda ----------
  function agenda() {
    const an = st().an, m = an && an.macro, U = m ? (m.upcoming || []).filter(e => e.t > Date.now() - 18e5) : null;
    if (!U) return head('Agenda') + VIZ.load('Lecture du calendrier…');
    return head('Agenda') + (U.length ? `<p class="small muted">Heure de Paris. Trois traits rouges : le bitcoin bouge souvent fort.</p>${U.slice(0, 14).map(e => VIZ.evRow(e)).join('')}` : none('Aucune annonce importante en vue', 'Le calendrier se remplit chaque semaine.')) + `<a class="wide" href="#/macro">Ce que ça change pour le bitcoin</a>`;
  }

  // ---------- Objets (dessins de la paire) ----------
  function objects() {
    const D = typeof Dessins !== 'undefined' && Dessins.list ? Dessins : null, L = D ? D.list(st().symbol) : [], hid = D && D.hidden && D.hidden();
    return head('Tes dessins', L.length ? `<span class="tg">${L.length}</span>` : '') +
      (L.length ? `<div class="obh"><button type="button" data-oball="hide">${icon(hid ? 'eyeoff' : 'eye', 15)}${hid ? 'Afficher' : 'Masquer'}</button><button type="button" data-oball="del">${icon('trash', 15)}Tout effacer</button></div>` +
        L.map(o => `<div class="ob${o.off ? ' off' : ''}${o.sel ? ' sel' : ''}" data-ob="${esc(o.id)}"><span class="cl" style="background:${esc(o.color)}"></span><span class="on" title="Y aller">${esc(o.name)} <small>${esc(o.where)}</small></span>` +
          `<button type="button" data-oba="off" title="${o.off ? 'Afficher' : 'Masquer'}">${icon(o.off ? 'eyeoff' : 'eye', 16)}</button><button type="button" data-oba="lock" class="${o.lock ? 'act' : ''}" title="${o.lock ? 'Déverrouiller' : 'Verrouiller'}">${icon(o.lock ? 'lock' : 'unlock', 16)}</button><button type="button" data-oba="del" title="Supprimer">${icon('trash', 16)}</button></div>`).join('')
        : none('Aucun dessin sur ' + base(st().symbol), 'Les outils sont dans la barre à gauche du graphique.'));
  }

  const PANELS = {market, ideas, levels, agenda, objects};
  function paint(force) {
    if (!cur || !box) return;
    let h;
    try { h = PANELS[cur](); } catch (e) { LT.showErr(e, 'panneau ' + cur); h = head('Panneau') + none('Ce panneau a rencontré une erreur', 'Le reste du terminal continue.'); }
    if (h === html && !force) return;
    html = h; VIZ.swap(box, `<div class="rp" data-rp="${cur}">${h}</div>`, force);
  }
  function badges() {
    const S = st(), live = ((S.sig && S.sig.desk && S.sig.desk.trades) || []).filter(t => t.mode !== 'alerte' && OPEN.includes(t.status)).length;
    const r = S.an && S.an.macro && S.an.macro.risk, soon = r && r.t - Date.now() < 864e5 && r.t > Date.now(), set = (k, v) => {
      const b = document.querySelector(`#rail [data-rail="${k}"]`); if (!b) return;
      let e = b.querySelector('.rb'); if (!v) { if (e) e.remove(); return; }
      if (!e) { e = document.createElement('i'); e.className = 'rb'; b.appendChild(e); }
      if (e.textContent !== String(v)) e.textContent = v;
    };
    set('ideas', live || ''); set('agenda', soon ? '!' : '');
  }
  function init(lt, el) {
    LT = lt; box = el;
    if (typeof Fil !== 'undefined') Fil.on(() => { news.at = 0; if (cur === 'market') pullNews(); major(); });
    window.addEventListener('dessins-change', () => { if (cur === 'objects') paint(); });
    box.addEventListener('click', e => {
      const q = s => e.target.closest(s), S = st();
      if (q('[data-railx]')) LT.openRail(cur);
      else if (q('[data-lev]')) { levTab = q('[data-lev]').dataset.lev; levAll = false; paint(true); }
      else if (q('[data-levall]')) { levAll = !levAll; paint(true); }
      else if (q('[data-plan]')) { const t = S.sig.desk.trades.find(x => x.id === q('[data-plan]').dataset.plan); if (t && t.symbol !== S.symbol) Desk.setTab(t.symbol); else if (t) { LT.togglePlan(t.id); paint(true); } }
      else if (q('[data-oball]')) { if (q('[data-oball]').dataset.oball === 'hide') Dessins.toggleHidden(); else Dessins.clearAll(S.symbol); paint(true); }
      else if (q('[data-ob]')) { const id = q('[data-ob]').dataset.ob, a = q('[data-oba]'); if (!a) Dessins.focus(id); else Dessins.act(id, a.dataset.oba); paint(true); }
    });
  }
  const show = name => { cur = PANELS[name] ? name : 'market'; html = ''; paint(true); badges(); document.getElementById('side').scrollTop = 0; };
  const hide = () => { cur = null; if (LT) badges(); };
  return {init, show, hide, paint, plain, _: {vwaps, set: o => { LT = o.LT; }},
    onData: () => { if (cur === 'market' || cur === 'levels') paint(); }, onAnalysis: () => { badges(); if (cur === 'market' || cur === 'agenda') paint(); }, onSignals: () => { badges(); if (cur === 'ideas') paint(); },
    onSelect: sel => { if (cur === 'market' || cur === 'levels') { if (sel && cur === 'levels') levTab = sel.type === 'pool' ? 'pools' : sel.type === 'ppool' ? 'ppools' : 'zones'; paint(true); } },
    onPrice: p => { const b = box && cur === 'market' && box.querySelector('[data-big]'); if (b) { const t = LT.fmtP(p); if (b.textContent !== t) b.textContent = t; } },
    tick: () => { if (cur && st().page === 'desk') { if (cur !== 'objects') paint(); } badges(); }};
})();
