// V72 : ce que montre le carnet d'ordres sur le graphique principal. Avant, tout se mélangeait : bulles empilées les unes sur les autres, triangles,
// traits à pattes, trois couleurs, et aucun mur. Maintenant, une forme par idée, et jamais deux marques l'une sur l'autre :
//   bande      un mur : beaucoup d'argent en attente à un prix (vert : pour acheter, rouge : pour vendre)
//   bulle      un gros ordre exécuté ; sa couleur est celle du côté qui domine, l'arc de l'autre couleur est la part de l'autre côté
//   socle ▲ ▼  une absorption : de gros ordres encaissés à ce prix, et le prix est revenu (plein : ce prix tient encore ; creux : il a cassé)
// Vert = les acheteurs, rouge = les vendeurs, partout. Les chiffres : pour les plus importants seulement, le reste au survol.
const Carnet = (() => {
  'use strict';
  const BUY = [0, 214, 125], SELL = [255, 72, 110];
  const hex = c => '#' + c.map(v => v.toString(16).padStart(2, '0')).join('');
  const NAMES = {binance: 'Binance', okx: 'OKX', bybit: 'Bybit', coinbase: 'Coinbase'};
  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const fr = (v, d) => v.toFixed(d).replace('.', ',');
  const usd = v => v >= 1e9 ? fr(v / 1e9, 2) + ' Md$' : v >= 9.95e6 ? Math.round(v / 1e6) + ' M$' : v >= 1e6 ? fr(v / 1e6, 1) + ' M$' : v >= 1e3 ? Math.round(v / 1e3) + ' k$' : Math.round(v || 0) + ' $';
  const n1 = v => v == null ? '—' : fr(v, 1);
  const pc = v => v == null ? '—' : v > 0 && v < 0.01 ? 'moins de 1 %' : Math.round(v * 100) + ' %';
  const when = ms => new Date(ms).toLocaleString('fr-FR', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
  // durée en un mot : « 42 min », « 6 h », « 3 j »
  function lasts(ms) {
    const m = Math.max(0, ms) / 60000;
    return m < 90 ? `${Math.round(m)} min` : m < 48 * 60 ? `${Math.round(m / 60)} h` : `${Math.floor(m / 1440)} j`;
  }
  const away = (price, px) => px > 0 ? `${price >= px ? '+' : '−'}${fr(Math.abs((price / px - 1) * 100), 2)} %` : '';

  // ---------- murs ----------
  // Une étiquette par mur ; deux murs du même côté trop serrés pour deux étiquettes (grandes unités) n'en font qu'une, avec leur somme ; à côté du carnet
  // d'ordres, ce sont ceux d'une même ligne : l'étiquette et la ligne disent alors le même montant. Hors de l'écran, seul le plus proche est annoncé (▲ ▼)
  const wallName = (buy, n, v) => `${n > 1 ? `${n} murs` : 'Mur'} ${buy ? 'd\'achat' : 'de vente'} ${usd(v)}`;
  function walls(p, L, h) {
    const st = LT.st, W = st.walls;
    p.wallHits = [];
    if (!st.mainOpts.walls || !W || W.symbol !== L.d.symbol || !W.ready) return;
    const ctx = p.hctx, right = p.rightLimit || L.plotW, bot = p.candleBottom(h), px = LT.livePrice(L.d), off = {}, named = [], step = st.mainOpts.dom && st.flow && st.flow.symbol === W.symbol ? st.flow.step : 0, line = w => Math.floor(w.price / step + 1e-9);
    W.walls.slice().sort((a, b) => b.usd - a.usd).forEach(w => {
      const buy = w.side === 'bid', c = buy ? BUY : SELL, y = p.series.priceToCoordinate(w.price);
      if (y == null) return;
      const label = {y, col: hex(c), bold: true, text: wallName(buy, 1, w.usd)};
      if (y < 2 || y > bot) { const o = off[w.side]; if (!o || Math.abs(y - h / 2) < Math.abs(o.y - h / 2)) off[w.side] = label; return; }
      const ya = p.series.priceToCoordinate(w.hi), yb = p.series.priceToCoordinate(w.lo);
      const top = Math.min(ya ?? y, y - 2.5), low = Math.max(yb ?? y, y + 2.5);
      let x0 = p.timeX(LT.barStart(Math.floor(w.from / 1000), st.tf), L);
      if (x0 == null || x0 < 0) x0 = 0;
      x0 = Math.min(x0, right - 70);
      const fade = w.sure ? 0 : Math.min(60, (right - x0) * 0.4), paint = a => {
        if (!fade) return LT.rgba(c, a);
        const g = ctx.createLinearGradient(x0, 0, x0 + fade, 0);
        g.addColorStop(0, LT.rgba(c, 0)); g.addColorStop(1, LT.rgba(c, a)); return g;
      };
      ctx.fillStyle = paint(0.13); ctx.fillRect(x0, top, right - x0, low - top);
      const lw = 1.5 + 2 * Math.min(1, w.share / 0.15);                    // trait d'autant plus épais que le mur pèse lourd de son côté
      ctx.fillStyle = paint(0.85); ctx.fillRect(x0, Math.round(y) - lw / 2, right - x0, lw);
      if (w.sure) { ctx.fillStyle = LT.rgba(c, 0.95); ctx.fillRect(x0, Math.round(y) - 5, 2, 10); }
      const g = named.find(q => q.buy === buy && (step ? q.line === line(w) : Math.abs(q.label.y - y) < 21));
      if (g) { g.n++; g.usd += w.usd; g.label.text = wallName(buy, g.n, g.usd); } else { named.push({buy, n: 1, usd: w.usd, label, line: line(w)}); p.side.push(label); }
      p.wallHits.push({x0, x1: right, y0: top - 4, y1: low + 4, html: wallTip(w, W, px)});
    });
    Object.values(off).forEach(o => p.side.push(o));
  }
  const LIMITS = '<br><span class="muted">Un mur montre où l\'argent attend. Il peut être retiré d\'un coup : sur trois jours de vrais carnets, le prix y a rebondi une fois sur deux, à peine plus qu\'ailleurs.</span>';
  const wallList = (L, W) => `<b class="${L[0].side === 'bid' ? 'up' : 'dn'}">${wallName(L[0].side === 'bid', L.length, L.reduce((a, w) => a + w.usd, 0))}</b><br>` + L.map(w => `${usd(w.usd)} à ${LT.fmtP(w.price)}, depuis ${w.sure ? '' : 'plus de '}${lasts(W.now - w.from)}`).join('<br>') + LIMITS;
  function wallTip(w, W, px) {
    const buy = w.side === 'bid', side = buy ? 'd\'achat' : 'de vente', total = W.depth && W.depth[w.side], ch = w.hour != null && w.hour > 0 ? w.usd / w.hour - 1 : null;
    const ex = Object.entries(w.ex || {}).map(([k, v]) => { const s = (W.seen || {})[k], old = s ? W.now - s.t : 0; return `${NAMES[k] || k} ${usd(v)}${old > 90000 ? ` (lu il y a ${lasts(old)})` : ''}`; }).join(' · ');
    return `<b class="${buy ? 'up' : 'dn'}">Mur ${side} : ${usd(w.usd)}</b><br>` +
      `à ${LT.fmtP(w.price)}${w.hi - w.lo > (w.price * 0.0004) ? ` (de ${LT.fmtP(w.lo)} à ${LT.fmtP(w.hi)})` : ''}, soit ${away(w.price, px)} du prix<br>` +
      `<b>${pc(w.share)}</b> de tous les ordres ${side} à moins de ${Math.round(W.range * 100)} %${total ? ` (${usd(total)})` : ''}<br>` +
      `Là depuis ${w.sure ? '' : 'plus de '}${lasts(W.now - w.from)}${ch != null && Math.abs(ch) >= 0.1 ? `, ${ch > 0 ? 'grossi' : 'réduit'} de ${pc(Math.abs(ch))} en une heure` : ch != null ? ', stable depuis une heure' : ''}<br>${esc(ex)}` + LIMITS;
  }

  // ---------- gros ordres (bulles) ----------
  // Le serveur envoie UNE somme par bougie (engine/gros.py) : [bougie, achats, ventes, ordres, prix moyen, prix bas, prix haut, plus gros ordre]
  const LABELS = {top: 3, all: 1e9, none: 0};
  const SHOWN = 16, BIG_MAX = 3600;                                          // au plus tant de bulles à l'écran : les plus grosses ; au-delà d'une heure par bougie, elles ne font que redire le volume
  const bubbleR = (v, min) => Math.max(3.5, Math.min(12, 3.5 + 1.6 * Math.log2(Math.max(1, v / min))));
  const total = g => g.buy + g.sell, lead = g => g.buy >= g.sell ? 'buy' : 'sell';
  // Jamais deux bulles l'une sur l'autre : du plus gros au plus petit, une bulle qui en toucherait une autre lui est ajoutée (elle garde sa place)
  function spread(pts, min) {
    let list = pts.map(q => ({...q, r: bubbleR(total(q), min)}));
    for (let k = 0; k < 8; k++) {
      list.sort((a, b) => total(b) - total(a));
      const out = [];
      list.forEach(q => {
        const g = out.find(o => Math.hypot(o.x - q.x, o.y - q.y) < o.r + q.r + 1);
        if (!g) { out.push(q); return; }
        g.buy += q.buy; g.sell += q.sell; g.n += q.n; g.t = Math.min(g.t, q.t); g.t1 = Math.max(g.t1, q.t1);
        g.lo = Math.min(g.lo, q.lo); g.hi = Math.max(g.hi, q.hi); g.top = Math.max(g.top, q.top); g.r = bubbleR(total(g), min); g.merged = true;
      });
      if (out.length === list.length) return out;
      list = out;
    }
    return list;
  }
  function bigTip(b, min) {
    const buy = lead(b) === 'buy', both = Math.min(b.buy, b.sell) > 0.02 * total(b), minute = ms => new Date(ms).toLocaleTimeString('fr-FR', {hour: '2-digit', minute: '2-digit'});
    return `<b class="${buy ? 'up' : 'dn'}">${b.n > 1 ? `${b.n} gros ordres` : 'Un gros ordre'} : ${b.n > 1 && both ? 'surtout ' : ''}${buy ? 'des achats' : 'des ventes'}</b><br>` +
      (both ? `<span class="up">${usd(b.buy)} achetés</span> · <span class="dn">${usd(b.sell)} vendus</span><br>` : `${usd(total(b))} ${buy ? 'achetés' : 'vendus'}<br>`) +
      `${b.hi > b.lo ? `entre ${LT.fmtP(b.lo)} et ${LT.fmtP(b.hi)}` : `à ${LT.fmtP(b.lo)}`}${b.n > 1 ? `, le plus gros de ${usd(b.top)}` : ''}<br>` +
      `<span class="muted">Le ${new Date(b.t).toLocaleDateString('fr-FR', {day: 'numeric', month: 'long'})}, de ${minute(b.t)} à ${minute(b.t1)}. Ordres passés au prix du marché, à partir de ${usd(min)}, posés à leur prix moyen.</span>`;
  }
  const bigPer = tf => { const s = LT.TF_SEC[tf] || 3600; return s <= BIG_MAX ? s * 1000 : 0; };      // 0 : pas de bulles sur cette unité
  function bubbles(p, L, h, marks) {
    const st = LT.st, f = st.flow, ctx = p.ctx, per = bigPer(st.tf);
    p.bigHits = [];
    p.syncBigSel();
    if (!st.mainOpts.big || !per || !f || f.symbol !== L.d.symbol || !f.big || !f.big.length || f.bigPer !== per) { if (p.under) p.under.set([]); return; }
    const min = f.bigMin, xr = (p.rightLimit || L.plotW) - 2, pts = [];
    f.big.forEach(([bt, buy, sell, n, price, lo, hi, top]) => {
      const x = p.timeX(LT.barStart(Math.floor(bt / 1000), st.tf), L), y = p.series.priceToCoordinate(price);
      if (x == null || y == null || x < -12 || x > xr || y < 6 || y > h - 28) return;
      const m = marks.find(q => Math.abs(q.x - x) < 14 && Math.abs(q.y - y) < 16);   // sous une absorption : ce sont les ordres encaissés, dits dans sa bulle
      if (m) { m.big = {buy: (m.big ? m.big.buy : 0) + buy, sell: (m.big ? m.big.sell : 0) + sell, n: (m.big ? m.big.n : 0) + n}; return; }
      pts.push({t: bt, t1: bt + per, buy, sell, n, lo, hi, top, x, y});
    });
    const shown = spread(pts, min).slice(0, SHOWN), under = [];
    shown.forEach((b, i) => {
      const side = lead(b), c = side === 'buy' ? BUY : SELL, c2 = side === 'buy' ? SELL : BUY, mix = Math.min(b.buy, b.sell) / total(b), main = i < 3;
      const it = {time: LT.barStart(Math.floor(b.t / 1000), st.tf), price: p.series.coordinateToPrice(b.y), dx: 0, r: b.r, c, c2, mix, fa: main ? 0.55 : 0.28, sa: 0.95, lw: main ? 1.6 : 1.1};
      if (p.under) under.push(it); else FlowUnder.disc(ctx, b.x, b.y, it);           // ancienne bibliothèque sans couche du dessous
      p.bigHits.push({x: b.x, y: b.y, r: b.r + 3, html: bigTip(b, min)});
    });
    if (p.under) p.under.set(under);
    shown.slice(0, LABELS[st.mainOpts.bigLabels || 'top'] ?? 3).forEach(b => { const buy = lead(b) === 'buy'; p.placeTag(usd(Math.max(b.buy, b.sell)), b.x + b.r + 4, b.y, true, buy ? BUY : SELL, p.th()); });
  }

  // ---------- absorptions ----------
  const strongOnly = st => (st.mainOpts.absorbMode || 'fortes') !== 'toutes';
  // marques à l'écran, une seule par endroit : les plus proches d'une plus importante lui sont jointes
  function gather(items, max) {
    const imp = m => (m.broken ? 0 : 2) + (m.strong ? 1 : 0), out = [];
    items.sort((a, b) => imp(b) - imp(a) || b.usd - a.usd).forEach(m => {
      const g = out.find(o => o.bull === m.bull && Math.abs(o.x - m.x) < 24 && Math.abs(o.y - m.y) < 28);
      if (g) g.also.push(m); else out.push({...m, also: []});
    });
    return out.slice(0, max);
  }
  // le dessin d'une marque : un socle au prix exact, et la flèche derrière lui (▲ dessous : les ventes ont été encaissées ; ▼ dessus : les achats)
  function mark(ctx, m, w, s) {
    const c = m.bull ? BUY : SELL, d = m.bull ? 1 : -1, y = Math.round(m.y) + 0.5, tri = k => { ctx.beginPath(); ctx.moveTo(m.x, y + d * 3); ctx.lineTo(m.x + s * k, y + d * (3 + 1.6 * s * k)); ctx.lineTo(m.x - s * k, y + d * (3 + 1.6 * s * k)); ctx.closePath(); };
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    ctx.strokeStyle = 'rgba(6,9,15,.8)'; ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(m.x - w / 2, y); ctx.lineTo(m.x + w / 2, y); ctx.stroke();
    ctx.lineWidth = 3; tri(1); ctx.stroke();
    ctx.strokeStyle = LT.rgba(c, m.broken ? 0.55 : 1); ctx.lineWidth = 2.4; ctx.beginPath(); ctx.moveTo(m.x - w / 2, y); ctx.lineTo(m.x + w / 2, y); ctx.stroke();
    tri(1); ctx.fillStyle = m.broken ? 'rgba(10,14,22,.9)' : LT.rgba(c, 1); ctx.fill();
    ctx.lineWidth = 1.3; ctx.strokeStyle = LT.rgba(c, m.broken ? 0.65 : 1); ctx.stroke();
    ctx.lineCap = 'butt'; ctx.lineJoin = 'miter';
  }
  function absorptions(p, L, h) {
    const st = LT.st, d = L.d, a = d.absorb || {}, xr = (p.rightLimit || L.plotW) - 6, items = [];
    if (!st.mainOpts.absorb) return [];
    const put = m => { if (m.x != null && m.y != null && m.x >= 4 && m.x <= xr && m.y >= 10 && m.y <= h - 34) items.push(m); };
    (a.events || []).filter(e => e.strong || !strongOnly(st)).forEach(e => put({bull: e.side === 'bull', x: p.timeX(LT.barStart(Math.floor(e.t / 1000), st.tf), L), y: p.series.priceToCoordinate(e.at),
      usd: e.usd, strong: e.strong, broken: e.broken != null, e}));
    return gather(items, strongOnly(st) ? 8 : 24);
  }
  function drawAbsorptions(p, L, marks) {
    const w = Math.max(16, Math.min(30, L.barW + 8)), t = p.th();
    p.absHits = [];
    marks.slice().reverse().forEach(m => { mark(p.ctx, m, w, m.strong ? 6 : 4.5); p.absHits.push({x: m.x, y: m.y + (m.bull ? 7 : -7), r: w / 2 + 2, ry: 13, html: absTip(m, L.d.absorb || {})}); });
    const dim = c => c.map(v => Math.round(v * 0.45 + 70));                    // cassée : le chiffre s'efface un peu, comme la marque
    marks.slice(0, 4).forEach(m => { const c = m.bull ? BUY : SELL; p.placeTag(usd(m.usd), m.x + w / 2 + 3, m.y + (m.bull ? 9 : -9), true, m.broken ? dim(c) : c, t); });
  }
  const VERD = {net: 'effet net et stable', contraire: 'effet contraire', instable: 'écart non confirmé', hasard: 'pas mieux que le hasard', insuffisant: 'trop peu de cas pour conclure'};
  function measured(side, strong, a) {
    const sd = a.study, s0 = sd && sd[side], s = strong && s0 && s0.strong && s0.strong.up != null ? s0.strong : s0;
    if (!s || s.up == null) return 'Ce que ces absorptions annoncent n\'a pas été mesuré sur cette paire.';
    return `Ce qui suit d'habitude (${s.n.toLocaleString('fr-FR')} cas depuis ${new Date(sd.from).getFullYear()}, bougies de ${sd.unit}) : le prix ${side === 'bull' ? 'monte' : 'baisse'} ${pc(s.up)} du temps, contre ${pc(s.upCtl)} après une bougie normale : ${VERD[s.verdict] || s.verdict}.`;
  }
  function absTip(m, a) {
    const bull = m.bull, verb = bull ? 'vendus' : 'achetés', head = `<b class="${bull ? 'up' : 'dn'}">${bull ? 'Ventes' : 'Achats'} absorbé${bull ? 'e' : ''}s : ${usd(m.usd)}</b><br>`;
    const big = m.big ? `<br>Dont ${m.big.n} gros ordre${m.big.n > 1 ? 's' : ''} : ${usd(bull ? m.big.sell : m.big.buy)}.` : '';
    const more = m.also.length ? `<br><span class="muted">${m.also.length} autre${m.also.length > 1 ? 's' : ''} au même endroit : ${m.also.slice(0, 3).map(q => `${usd(q.usd)} le ${when(q.e.t)}`).join(' · ')}</span>` : '';
    const e = m.e, u = {'5m': '5 minutes', '15m': '15 minutes', '1h': '1 heure', '4h': '4 heures'}[a.unit] || a.unit;
    return head + `${verb[0].toUpperCase() + verb.slice(1)} au marché tout en ${bull ? 'bas' : 'haut'} d'une bougie de ${u}${e.part ? ` (${pc(e.part)} de ses ${bull ? 'ventes' : 'achats'}, ${n1(Math.abs(e.z))} fois l'habitude)` : ''}, et le prix est ${bull ? 'remonté' : 'redescendu'} : des ordres posés ont tout encaissé ` +
      `vers <b>${LT.fmtP(e.at)}</b>${e.exact ? '' : ' environ'}.<br>` +
      (e.broken ? `Ce prix a tenu ${lasts(e.broken - e.end)}, puis il a cassé le ${when(e.broken)}.` : `<b>Ce prix tient encore</b>, depuis ${lasts(LT.serverNow() - e.end)}.`) + (e.zone ? ' Il tombe sur une zone de confluence.' : '') + big + more +
      `<br><span class="muted">Le ${when(e.t)}. ${esc(measured(e.side, e.strong, a))}${a.simulated ? ' Données simulées.' : ''}</span>`;
  }
  // grille multi-unités : les mêmes marques, en petit, sans chiffre
  function mini(ctx, series, xOf, events, xr, h) {
    const items = (events || []).filter(e => e.strong || !strongOnly(LT.st)).map(e => ({bull: e.side === 'bull', x: xOf(e.t), y: series.priceToCoordinate(e.at), usd: e.usd, strong: e.strong, broken: e.broken != null}))
      .filter(m => m.x != null && m.y != null && m.x > 2 && m.x < xr && m.y > 6 && m.y < h - 30);
    gather(items, 5).forEach(m => mark(ctx, m, 12, 4));
  }

  // ---------- carnet d'ordres à droite du graphique ----------
  const HEAD = 46;
  // [début, largeur] de chaque colonne ; petit graphique : sans les échanges, pour laisser la place aux bougies
  const WIDE = {w: 300, traded: [0, 88], px: [94, 70], wait: [170, 130]}, SMALL = {w: 206, px: [0, 70], wait: [76, 130]};
  const cols = plotW => plotW < 860 ? SMALL : WIDE, domW = plotW => cols(plotW).w;
  // durée des échanges affichés, à la mesure de l'unité : une heure ne dit rien sur un graphique en 4 heures
  const hoursOf = tf => { const s = LT.TF_SEC[tf] || 3600; return s < 3600 ? 1 : s < 86400 ? 24 : 168; };
  const spanOf = n => n >= 168 ? '7 j' : `${n} h`;
  function ladder(p, L, h, xr) {
    const st = LT.st, f = st.flow, t = p.th(), ctx = p.ctx, rgba = LT.rgba;
    p.ladderAt = null;
    if (!st.mainOpts.dom || !f || f.symbol !== L.d.symbol) return;
    const COL = cols(L.plotW), DOMW = COL.w, x0 = Math.max(4, xr - DOMW - 6), bot = p.candleBottom(h), W = st.walls && st.walls.symbol === f.symbol && st.walls.ready ? st.walls : null, X = k => x0 + COL[k][0], font = (w, s) => { ctx.font = `${w} ${s}px ${t.font}`; };
    ctx.fillStyle = 'rgba(11,15,23,.86)'; ctx.fillRect(x0 - 5, 0, DOMW + 10, bot);
    ctx.fillStyle = t.border; ctx.fillRect(x0 - 5, 0, 1, bot);
    ctx.textBaseline = 'middle'; ctx.textAlign = 'center'; ctx.fillStyle = t.label; font(500, 10.5);
    if (COL.traded) ctx.fillText(`Échangé, ${spanOf(f.hours || 1)}`, X('traded') + COL.traded[1] / 2, 11);
    ctx.fillText('Prix', X('px') + COL.px[1] / 2, 11); ctx.fillText('En attente, en $', X('wait') + COL.wait[1] / 2, 11);
    const rows = f.rows || [], px = LT.livePrice(L.d), vis = [];
    const why = !f.ready ? 'premières lectures du carnet…' : !f.book.synced ? 'carnet de Binance : reprise en cours…' : '';
    if (why) { ctx.fillStyle = '#fbb315'; ctx.fillText(why, x0 + DOMW / 2, 31); }
    if (!rows.length) return;
    rows.forEach(r => {
      const yt = p.series.priceToCoordinate(r[0] + f.step), yb = p.series.priceToCoordinate(r[0]);
      if (yt == null || yb == null) return;
      const y = (yt + yb) / 2, mid = r[0] + f.step / 2;
      if (y < HEAD + 6 || y > bot - 6) return;
      vis.push({lo: r[0], y, yt, rh: Math.abs(yb - yt), bid: r[1] * mid, ask: r[2] * mid, orders: r[3] + r[4], bought: r[5] * mid, sold: r[6] * mid, cur: px >= r[0] && px < r[0] + f.step});
    });
    if (!vis.length) return;
    // qui a le plus d'argent posé : à moins de 4 % du prix si les murs sont lus, sinon sur les lignes affichées
    const dep = W && W.depth.bid + W.depth.ask > 0 ? W.depth : {bid: vis.reduce((a, r) => a + r.bid, 0), ask: vis.reduce((a, r) => a + r.ask, 0)}, tot = dep.bid + dep.ask;
    if (tot > 0 && !why) {
      const s = dep.bid / tot, w1 = Math.round((DOMW - 2) * s);
      ctx.fillStyle = rgba(BUY, 0.28); ctx.fillRect(x0, 23, w1, 16); ctx.fillStyle = rgba(SELL, 0.28); ctx.fillRect(x0 + w1 + 2, 23, DOMW - w1 - 2, 16);
      font(600, 10.5); ctx.fillStyle = '#e8ebf2'; ctx.textAlign = 'left'; ctx.fillText(`${COL.traded ? 'En attente : ' : ''}${Math.round(s * 100)} % d'achats`, x0 + 6, 31.5);
      ctx.textAlign = 'right'; ctx.fillText(`${100 - Math.round(s * 100)} % de ventes`, x0 + DOMW - 6, 31.5);
    }
    const mxW = Math.max(...vis.map(r => Math.max(r.bid, r.ask))) || 1, mxT = Math.max(...vis.map(r => Math.max(r.bought, r.sold))) || 1, half = COL.traded ? COL.traded[1] / 2 : 0, ax = half ? X('traded') + half : 0;
    // murs d'une ligne : souvent un, parfois plusieurs dans les grandes unités (une ligne y couvre 500 $)
    const wallsOf = r => W ? W.walls.filter(w => w.price >= r.lo - 1e-9 && w.price < r.lo + f.step - 1e-9 && (w.side === 'bid') === (r.cur ? r.bid >= r.ask : r.bid > r.ask)) : [], sumOf = L => L.reduce((a, w) => a + w.usd, 0);
    vis.forEach(r => {
      const hh = Math.max(1, r.rh - 2), top = r.yt + 1, ws = wallsOf(r), w = ws.length, wu = sumOf(ws);
      if (r.cur) { ctx.fillStyle = 'rgba(255,255,255,.05)'; ctx.fillRect(x0 - 4, top, DOMW + 8, hh); }
      // échangé : vendu à gauche de l'axe, acheté à droite
      if (half) {
        const s = r.sold / mxT * (half - 2), b = r.bought / mxT * (half - 2);
        ctx.fillStyle = rgba(SELL, 0.5); ctx.fillRect(ax - s, top + 1, s, Math.max(1, hh - 2)); ctx.fillStyle = rgba(BUY, 0.5); ctx.fillRect(ax, top + 1, b, Math.max(1, hh - 2));
      }
      // en attente : une seule barre, verte sous le prix, rouge au-dessus (sur la ligne du prix : le plus gros des deux côtés)
      const buy = r.cur ? r.bid >= r.ask : r.bid > r.ask, amt = Math.max(r.bid, r.ask), c = buy ? BUY : SELL, len = amt / mxW * COL.wait[1];
      ctx.fillStyle = rgba(c, 0.26); ctx.fillRect(X('wait'), top, len, hh);
      if (w) { ctx.fillStyle = rgba(c, 0.62); ctx.fillRect(X('wait'), top, Math.min(len, wu / mxW * COL.wait[1]), hh); }      // la part du mur dans la ligne
      if (w) { ctx.strokeStyle = rgba(c, 1); ctx.lineWidth = 1; ctx.strokeRect(X('wait') + 0.5, Math.round(top) + 0.5, COL.wait[1] - 1, Math.max(2, Math.round(hh) - 1)); }
      if (hh >= 9) {
        ctx.textAlign = 'right';
        const alone = w && wu >= 0.85 * amt, name = w > 1 ? `${w} MURS` : 'MUR';                             // ligne large : le mur n'en est qu'une partie, dite à part
        if (amt >= 0.04 * mxW || w) { font(alone ? 700 : 500, 10.5); ctx.fillStyle = alone ? '#fff' : t.label; ctx.fillText(usd(amt), X('wait') + COL.wait[1] - 5, r.y); }
        if (w) { ctx.textAlign = 'left'; font(700, 9.5); ctx.fillStyle = '#fff'; ctx.fillText(alone ? name : `${name} ${usd(wu)}`, X('wait') + 5, r.y); }
        if (r.cur) { ctx.fillStyle = t.price; ctx.fillRect(X('px') + 1, top, COL.px[1] - 2, hh); }
        ctx.textAlign = 'center'; font(r.cur ? 600 : 500, 10.5); ctx.fillStyle = r.cur ? t.priceText : t.label; ctx.fillText(LT.fmtP(r.lo), X('px') + COL.px[1] / 2, r.y);
      } else if (r.cur) { ctx.fillStyle = t.price; ctx.fillRect(X('px') + 1, top, COL.px[1] - 2, hh); }
    });
    if (half) { ctx.fillStyle = 'rgba(148,163,196,.28)'; ctx.fillRect(ax, HEAD, 1, Math.max(...vis.map(r => r.y)) + 8 - HEAD); }
    p.ladderAt = (x, y) => {
      if (x < x0 - 4 || x > x0 + DOMW + 4) return null;
      if (y < HEAD) {
        const ex = W ? Object.values(W.seen).map(s => s.name) : f.book.names || [];
        return {x: x0, html: tot > 0 ? `<b>Argent posé ${W ? `à moins de ${Math.round(W.range * 100)} % du prix` : 'sur les prix affichés'}</b><br><span class="up">${usd(dep.bid)} pour acheter</span> · <span class="dn">${usd(dep.ask)} pour vendre</span>` +
          `<br><span class="muted">Lu sur ${esc(ex.join(', ')) || 'Binance'}. Ces ordres peuvent être retirés à tout moment.</span>` : 'Le carnet n\'est pas encore lu.'};
      }
      const r = vis.find(q => y >= q.yt && y < q.yt + q.rh);
      if (!r) return null;
      const buy = r.cur ? r.bid >= r.ask : r.bid > r.ask, ws = wallsOf(r), side = q => buy ? q.bid : q.ask;
      const n = f.hours || 1, span = n >= 168 ? 'en 7 jours' : n > 1 ? `en ${n} heures` : f.since && LT.serverNow() - f.since < 3300e3 ? `depuis ${lasts(LT.serverNow() - f.since)}` : 'en une heure';
      const least = W ? Math.min(...W.walls.filter(q => (q.side === 'bid') === buy).map(q => q.usd)) : Infinity;      // aussi lourd qu'un mur, mais réparti
      // du prix jusqu'ici, lignes hors de l'écran comprises ; rien si le prix est plus loin que les lignes reçues : la somme serait trop petite
      const here = rows.some(q => px >= q[0] && px < q[0] + f.step), path = rows.filter(q => buy ? q[0] >= r.lo && q[0] <= px : q[0] <= r.lo && q[0] + f.step > px).reduce((a, q) => a + q[buy ? 1 : 2] * (q[0] + f.step / 2), 0);
      return {x: x0, html: `<b>${LT.fmtP(r.lo)} – ${LT.fmtP(r.lo + f.step)}</b> <span class="muted">${r.cur ? 'le prix est ici' : away(r.lo + f.step / 2, px)}</span><br>` +
        `<span class="${buy ? 'up' : 'dn'}">${usd(side(r))}</span> en attente pour ${buy ? 'acheter' : 'vendre'}${r.orders ? ` (${r.orders} ordres rien que sur OKX)` : ''}<br>` +
        (r.cur || !here ? '' : `D'ici là, le prix doit traverser <b>${usd(path)}</b> ${buy ? 'd\'achats' : 'de ventes'}<br>`) +
        (r.bought + r.sold > 0 ? `Échangé ici ${span} : <span class="up">${usd(r.bought)} achetés</span> · <span class="dn">${usd(r.sold)} vendus</span>` : `Rien d'échangé ici ${span}`) +
        (ws.length ? '<br>' + (ws.length > 1 ? wallList(ws, W) : wallTip(ws[0], W, px)) : `<br><span class="muted">${side(r) >= least ? 'Réparti sur beaucoup de prix : ce n\'est pas un mur. ' : ''}Lu sur ${esc((f.book.names || ['Binance']).join(', '))}.</span>`)};
    };
  }

  // état court dans la légende du graphique
  function status(k) {
    const st = LT.st;
    if (k === 'absorb') return '▲ ventes encaissées · ▼ achats encaissés';
    if (k === 'big') {
      const f = st.flow, t = f && f.symbol === st.symbol && f.bigSince;                      // juste après l'installation, les jours d'avant n'ont pas été comptés : dit, plutôt qu'un vide
      return !bigPer(st.tf) ? 'sur 1 h et moins' : `${usd(Panel.bigMinUsd(st))} et plus${t && LT.serverNow() - t < 13 * 864e5 ? `, depuis le ${new Date(t).toLocaleDateString('fr-FR', {day: 'numeric', month: 'short', timeZone: 'UTC'})}` : ''}`;
    }
    if (k === 'dom') { const f = st.flow; return f && f.symbol === st.symbol && f.book && f.book.names && f.book.names.length ? esc(f.book.names.join(', ')) : 'lecture…'; }
    if (k !== 'walls') return '';
    const W = st.walls;
    if (!W || W.symbol !== st.symbol) return 'lecture…';
    if (!W.ready) return esc(W.why || 'lecture…');
    const a = W.walls.filter(w => w.side === 'bid').length, b = W.walls.length - a;
    return a + b ? `${a} d'achat · ${b} de vente` : 'aucun en ce moment';
  }
  return {BUY, SELL, domW, LABELS, bubbleR, bigPer, hoursOf, spread, gather, lasts, walls, absorptions, bubbles, drawAbsorptions, mini, ladder, status};
})();
