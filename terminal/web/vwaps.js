// V72 : les VWAP du graphique et leurs étoiles. Une VWAP est le prix moyen payé depuis un départ : le début de la semaine, du mois, du trimestre…
// Toutes ne se valent pas. Les étoiles (0 à 3) viennent d'une mesure (engine/vwapx.py, WEIGHT ; tools/mesure_vwap.py) : ce que change, pour la suite,
// d'être au-dessus ou en dessous. C'est l'âge qui compte : le 5 janvier, la VWAP de l'année n'a que cinq jours de volume, donc peu d'étoiles.
// « VWAP importants » : une ligne par départ, cinq au plus, d'autant plus épaisse qu'elle compte ; pointillés : la période passée, qui continue.
const Vwaps = (() => {
  'use strict';
  const GOLD = '#fbb315', MAX = 5, LONG = 10, INTRA = 3600;                // au plus tant de lignes ; une ligne plus courte que dix bougies ne se lit pas
  const SHORT = {D: 'jour', W: 'semaine', pW: 'semaine passée', M: 'mois', pM: 'mois passé', Q: 'trimestre', pQ: 'trimestre passé', Y: 'année', pY: 'année passée'};
  const SOLO = {D: 'vwap', W: 'vwapW', M: 'vwapM', Q: 'vwapQ', Y: 'vwapY'};
  const past = k => /^p/.test(k || ''), color = k => LT.PER[String(k || '').replace(/^p+/, '').toLowerCase()] || '#9aa4b5';
  const width = n => n >= 3 ? 2 : n === 2 ? 1.5 : 1;
  const PRICE_W = 900, room = w => w >= PRICE_W ? 205 : 155;               // place laissée à droite des bougies pour les étiquettes ; le prix n'y est écrit que sur un graphique assez large
  const fr = (v, d) => LT.num(v, d);
  // Une ligne par départ : début janvier, mois, trimestre et année partent ensemble et ne font qu'une (couleur de la plus longue période)
  function merge(L) {
    const by = new Map();
    (L || []).filter(b => SHORT[b.key]).forEach(b => {
      const g = by.get(b.anchor);
      if (!g) { by.set(b.anchor, {...b, keys: [b.key]}); return; }
      g.keys.push(b.key); if (!past(b.key)) g.key = b.key;
    });
    return [...by.values()].map(b => { const now = b.keys.filter(k => !past(k)); return {...b, short: (now.length ? now : b.keys).map(k => SHORT[k]).join(' · ')}; });      // « année » plutôt que « trimestre passé · année »
  }
  // ce que le serveur dit de chaque VWAP à cet instant (étoiles, côté du prix, depuis combien de clôtures), une ligne par départ
  const rows = () => { const d = LT.st.data; return d && d.symbol === LT.st.symbol ? merge(d.vwaps) : []; };
  // les plus importantes (deux étoiles et plus), ou toutes ; sous une heure par bougie, celle du jour aussi : c'est le repère des séances
  function top(L, all, sec) {
    const out = L.filter(b => b.age * 86400 >= LONG * sec && (all || b.stars >= 2 || (b.key === 'D' && sec < INTRA))).sort((a, b) => b.w - a.w);
    if (all || out.length <= MAX) return out;
    const day = out.find(b => b.key === 'D');
    return day ? out.filter(b => b !== day).slice(0, MAX - 1).concat(day) : out.slice(0, MAX);
  }
  const secOf = tf => LT.TF_SEC[tf] || 3600;
  // celles à dessiner : jamais une qu'un autre indicateur trace déjà
  function chosen(st) {
    const o = st.mainOpts, own = k => o[SOLO[k]] || (o.vwapb && (o.vbK || []).includes(k));
    return o.vwapk ? top(rows(), o.vwapSel === 'all', secOf(st.tf)).filter(b => !b.keys.some(own)) : [];
  }
  const ask = st => chosen(st).map(b => b.key);                             // courbes à demander au serveur
  const lines = (S, st) => chosen(st).map(r => { const b = (S.bands || []).find(x => x.key === r.key), twin = st.mainOpts.avwap && (S.avwap || []).slice(0, 4).some(a => a.anchor === r.anchor); return b && !twin && {id: 'mK' + r.key, name: 'VWAP ' + r.short, color: color(r.key), w: width(r.stars), st: past(r.key) ? 2 : 0, v: b.v, vw: r.short, at: r}; }).filter(Boolean);

  // « AVWAP mois préc. » -> « mois passé » ; « AVWAP 2026-01-01 » -> « du 01/01/2026 »
  const ANC = {'année préc.': 'année passée', 'mois préc.': 'mois passé', 'bas 1 an': 'du plus bas d\'un an', 'haut 1 an': 'du plus haut d\'un an', 'bas 3 mois': 'du plus bas de 3 mois', 'haut 3 mois': 'du plus haut de 3 mois'};
  const anchorName = lab => { const t = String(lab || '').replace(/^AVWAP /, ''); return ANC[t] || (/^\d{4}-\d\d-\d\d$/.test(t) ? 'du ' + t.split('-').reverse().join('/') : t); };

  // ---------- textes ----------
  const stars = n => n == null ? '' : `<span class="vst" title="Importance : ${n} sur 3">${'★'.repeat(n)}${n < 3 ? `<i>${'★'.repeat(3 - n)}</i>` : ''}</span>`;
  const day = ms => { const d = new Date(ms); return `${d.getUTCDate() === 1 ? '1er' : d.getUTCDate()} ${d.toLocaleDateString('fr-FR', {timeZone: 'UTC', month: 'long', year: 'numeric'})}`; };
  const since = r => r.days == null ? '' : r.days === 0 ? ' depuis aujourd\'hui' : ` depuis ${r.days} jour${r.days > 1 ? 's' : ''}`;
  const RULE = 'Les étoiles disent à quel point, d\'habitude, être au-dessus ou en dessous change les deux semaines qui suivent (mesuré sur le Bitcoin depuis 2012 et 31 cryptos depuis 2021). C\'est une tendance, pas un mur : arrivé sur une VWAP, le prix est repoussé une fois sur deux, comme n\'importe où ailleurs.';
  const HELP = 'VWAP : le prix moyen payé par tous depuis une date, en comptant les volumes.\nAu-dessus : les acheteurs de la période sont en gain en moyenne. En dessous : ils sont en perte.\n' + RULE;
  function tip(m, v, px) {
    const a = m.at, r = rows().find(q => q.anchor === a.anchor), far = px > 0 && v > 0 ? (px / v - 1) * 100 : null, sd = r && r.sd > 0 ? (px - r.v) / r.sd : null, up = far >= 0;
    return `<b>${m.name}</b> ${stars(a.stars)}<br>Prix moyen payé depuis le ${day(a.anchor)} : <b>${LT.fmtP(v)}</b><br>` +
      (far == null ? '' : `Le prix est <span class="${up ? 'up' : 'dn'}">${up ? 'au-dessus' : 'en dessous'}</span> de ${fr(Math.abs(far), 1)} %${r && r.above === up ? since(r) : ''}${sd == null ? '' : `, à ${fr(Math.abs(sd), 1)} écart${Math.abs(sd) >= 2 ? 's' : ''}-type${Math.abs(sd) >= 2 ? 's' : ''}`}<br>`);
  }

  // ---------- étiquettes au bord droit ----------
  // Avec celles des zones et des idées, jamais l'une sur l'autre ; deux VWAP au même prix n'ont qu'une étiquette. Le prix lu est celui de la
  // dernière bougie VISIBLE : dans le passé, l'étiquette reste au bout de la ligne qu'on voit.
  function labels(p, L, h) {
    const S = LT.st.series, px = LT.livePrice(L.d), bot = p.candleBottom(h), out = [], ts = p.chart.timeScale(), vr = ts.getVisibleLogicalRange();
    if (!S || !S.times || !S.times.length || !vr || L.plotW < 420) return;     // téléphone : pas de nom par-dessus les bougies (il est dans la légende)
    const n = S.times.length, e = Math.min(n - 1, Math.floor(vr.to) - Passe.lower(L.d.candles, S.times[0])), live = e >= n - 2, tail = L.plotW >= PRICE_W;
    Object.values(p.layers).forEach(({meta: m}) => {
      if (!m || !m.vw) return;
      let i = e; while (i >= 0 && m.v[i] == null) i--;
      const y = i < 0 || e - i > 3 ? null : p.series.priceToCoordinate(m.v[i]);
      if (y == null || y < 8 || y > bot - 6) return;
      const v = m.v[i], k = m.at ? m.at.w : 0;
      out.push({y, v, x: ts.timeToCoordinate(S.times[i]), w: k, col: m.color, names: [m.vw], stars: m.at ? m.at.stars : null, tail: live && tail ? LT.fmtP(v) : '', html: m.at && live ? tip(m, v, px) : ''});
    });
    const put = [];
    out.sort((a, b) => b.w - a.w).forEach(it => {
      const g = put.find(q => Math.abs(q.y - it.y) < 9 && q.names.length < 3);
      if (g) { g.names.push(it.names[0]); g.html += it.html && (g.html ? '<br>' : '') + it.html; } else put.push(it);
    });
    put.forEach(it => p.side.push({...it, text: 'VWAP ' + it.names.join(' + '), html: it.html && it.html + `<span class="muted">${RULE}</span>`, lead: true}));
  }
  // état court dans la légende du graphique
  function status(k) {
    const st = LT.st, S = st.series, o = st.mainOpts;
    if (k !== 'vwapk') { const q = Object.keys(SOLO).find(x => SOLO[x] === k); return S && S.at && S.symbol === st.symbol && S.at[q] ? stars(S.at[q].stars) : ''; }
    const R = rows(); if (!R.length) return 'lecture…';
    const L = top(R, o.vwapSel === 'all', secOf(st.tf)), up = L.filter(r => r.above), dn = L.filter(r => !r.above), say = (t, A) => A.length ? `${t} : ${A.map(r => r.short).join(', ')}` : '';
    return L.length ? `<span title="${[say('Au-dessus de', up), say('En dessous de', dn)].filter(Boolean).join('. ')}">prix au-dessus de ${up.length} sur ${L.length}</span>` : 'aucun sur cette unité';
  }
  return {GOLD, MAX, SHORT, SOLO, RULE, HELP, color, past, width, room, merge, rows, top, chosen, ask, lines, anchorName, stars, since, day, tip, labels, status};
})();
