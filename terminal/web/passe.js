// V70 : remonter dans le temps. Le terminal envoie les dernières bougies (1 500, ou 3 000 en jour) ; quand on défile ou qu'on dézoome vers la
// gauche, ce module demande les plus anciennes par pages (/api/bars) et les colle devant, sans déplacer la vue. Jour, semaine et mois remontent
// à la première cotation du bitcoin (17 juillet 2010) : le terminal les lit dans son historique compact, rien n'est téléchargé.
// Aussi : l'échelle logarithmique (une même hauteur = un même pourcentage), le menu « période ou date », la bourse d'où viennent les bougies.
var Passe = (() => {
  let LT = null;
  const S = () => LT.st;
  const PAGE = 1500, BIG = 5000;                                         // bougies par demande : au fil du défilement, ou pour atteindre une date
  const CAP = 40000;                                                     // au plus sur un graphique : la mémoire du navigateur reste légère
  const TFS = ['1m', '3m', '5m', '15m', '1h', '4h', '1d', '1w', '1M'], FAST = ['1h', '4h', '1d', '1w', '1M'];      // FAST : lues sur cet ordinateur
  const o = {key: '', all: [], next: 0, more: false, busy: false, err: '', wait: 0};
  let goal = null;                                                       // vue demandée : {sym, tf, from, to} en secondes ; to = 0 : jusqu'à maintenant
  const lower = (a, t) => { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m][0] < t) lo = m + 1; else hi = m; } return lo; };
  const keyOf = d => d.symbol + '|' + d.tf;

  // ---------- bougies ----------
  // Bougies reçues précédées de celles déjà chargées. Rend false quand il manque des bougies entre les deux (ordinateur en veille très
  // longtemps) : le graphique repart alors des seules bougies reçues.
  function join(d) {
    const k = keyOf(d), cs = d.candles;
    if (!cs || !cs.length) return true;
    let ok = true;
    if (k !== o.key) { o.key = k; o.all = cs; o.err = ''; o.wait = 0; start(d); }
    else {
      const i = lower(o.all, cs[0][0]), n = o.all.length;
      if (i < n && o.all[i][0] === cs[0][0]) o.all = i ? o.all.slice(0, i).concat(cs) : cs;
      else if (i === n && n && LT.barEnd(o.all[n - 1][0], d.tf) >= cs[0][0]) o.all = o.all.concat(cs);
      else { o.all = cs; start(d); ok = false; }
    }
    d.candles = o.all;
    return ok;
  }
  function start(d) {
    o.next = d.candles[0][0];
    o.more = !!d.history && d.history.from < d.candles[0][0] - (LT.TF_SEC[d.tf] || 3600) * 0.5;
  }
  async function load(n) {
    const d = S().data, k = o.key, before = o.next;
    if (!d || o.busy || !o.more || keyOf(d) !== k || o.all.length >= CAP) return false;
    o.busy = true; paint();
    let late = false;
    try {
      const r = await LT.api(`/api/bars?symbol=${d.symbol}&tf=${d.tf}&before=${before}&n=${Math.min(n || PAGE, CAP - o.all.length + 50)}`);
      // paire ou unité de temps changée pendant la lecture. V72 : même revenue entre-temps, la suite attendue n'est plus celle-ci : collée quand même, elle laissait un trou
      if ((late = k !== o.key || before !== o.next) || !S().data || !r.ready) return false;
      const add = r.candles.filter(c => c[0] < o.all[0][0]);
      o.err = r.error || ''; o.wait = o.err ? Date.now() + 8000 : 0;
      o.more = r.more; o.next = Math.min(o.next, r.from || o.next, add.length ? add[0][0] : o.next);
      if (add.length) {
        o.all = add.concat(o.all); S().data.candles = o.all;
        const bars = add.map(c => ({time: c[0], open: c[1], high: c[2], low: c[3], close: c[4]}));
        S().hold = true;                                                 // tous les graphiques d'abord, la synchronisation des vues ensuite
        try { LT.panels().forEach(p => p.addOlder(bars)); } finally { S().hold = false; }
        LT.panels().forEach(p => { if (p.stack && p.visible()) p.stack.follow(p.chart.timeScale().getVisibleLogicalRange()); });
        S().version++;
      }
      return !o.err;
    } catch (e) {
      late = k !== o.key || before !== o.next;                           // la panne d'un graphique quitté n'est pas celle du graphique affiché
      if (!late) { o.err = e.message; o.wait = Date.now() + 8000; }
      return false;
    } finally { o.busy = false; paint(); if (late) check(); }              // on est peut-être déjà au bord gauche du nouveau graphique
  }
  // la vue approche du bord gauche : la page suivante est demandée (et encore, si on a beaucoup dézoomé)
  function onRange(r) {
    if (!r || goal || o.busy || !o.more || Date.now() < o.wait || !S().data || keyOf(S().data) !== o.key) return;
    const w = r.to - r.from;
    if (r.from > Math.max(30, w * 0.25)) return;
    if (o.all.length >= CAP) { if (o.told !== o.key) { o.told = o.key; LT.toast('Pour remonter plus loin, passe à une unité de temps plus grande (4 h, 1 jour ou 1 semaine).'); } return; }
    load(FAST.includes(S().data.tf) || w > 1500 ? BIG : PAGE).then(ok => { if (ok) check(); });
  }
  function check() { const p = main(); if (p) onRange(p.chart.timeScale().getVisibleLogicalRange()); }
  const main = () => LT && LT.panels().find(p => p.visible());

  // ---------- période, date ----------
  const PER = [['1 jour', 1, '5m'], ['1 semaine', 7, '15m'], ['1 mois', 30, '1h'], ['3 mois', 91, '4h'], ['6 mois', 182, '1d'], ['1 an', 365, '1d'], ['3 ans', 1096, '1w'], ['5 ans', 1826, '1w'], ['Tout', 0, '1w']];
  const now = () => LT.serverNow() / 1000;
  const barsSince = (t, tf) => (now() - t) / (LT.TF_SEC[tf] || 3600);
  // première bougie connue de la paire, toutes unités de temps confondues (secondes)
  const oldest = () => { const d = S().data, h = d && d.history; return h ? h.first || h.from : 0; };
  function go(from, to, tf) {
    const cfg = S().cfg, ok = t => !cfg || cfg.tfs.includes(t);
    let i = Math.max(0, TFS.indexOf(tf));
    while (i < TFS.length - 1 && (barsSince(from, TFS[i]) > CAP || !ok(TFS[i]))) i++;      // trop loin pour cette unité : la suivante
    goal = {sym: S().symbol, tf: TFS[i], from, to};
    if (TFS[i] !== S().tf || !S().data) LT.setTf(TFS[i], true); else settle();
    return TFS[i];
  }
  // les bougies de la bonne unité sont là : on complète jusqu'à la date, puis on cadre
  async function settle() {
    const g = goal, d = S().data;
    if (!g || !d || d.symbol !== g.sym || d.tf !== g.tf || keyOf(d) !== o.key) return;
    while (goal === g && o.more && o.all[0][0] > g.from) { if (o.busy) { await new Promise(r => setTimeout(r, 120)); continue; } if (!await load(BIG)) break; }
    if (goal !== g) return;
    goal = null; show(g);
    if (o.err) LT.toast('Bougies plus anciennes : ' + o.err);
  }
  function show(g) {
    LT.panels().forEach(p => {
      if (!p.visible() || !p.n) return;
      const i0 = Math.max(0, lower(o.all, g.from)), last = !g.to || g.to >= o.all[o.all.length - 1][0], i1 = last ? p.n : lower(o.all, g.to);
      p.autoPrice();
      p.chart.timeScale().setVisibleLogicalRange({from: i0 - 1, to: last ? p.n + p.rightSpace(Math.max(30, p.n - i0)) : Math.max(i0 + 10, i1)});
    });
    S().version++;
  }
  function period(days) {
    const t1 = now(), first = oldest();
    if (!days) { const y = (t1 - first) / 31557600; if (y > 4 && !isLog('1w')) setLog('1w', true); return go(first, 0, y > 3 ? '1w' : '1d'); }
    const p = PER.find(x => x[1] === days), t0 = t1 - days * 86400;
    return go(Math.max(first, t0), 0, first > t0 && p[2] === '1w' ? '1d' : p[2]);
  }
  // une date : la bougie visée au milieu de l'écran, dans l'unité de temps actuelle si elle remonte jusque-là
  function date(iso) {
    const t = Date.parse(iso + 'T00:00:00Z') / 1000, first = oldest();
    if (!Number.isFinite(t) || t > now()) { LT.toast('Cette date n\'est pas encore arrivée.'); return null; }
    if (first && t < first - 86400) LT.toast(`${(S().symbol || '').replace('USDT', '')} : première bougie le ${fr(first)}.`);
    const c = Math.max(t, first), old = S().tf;
    let i = TFS.indexOf(old); while (i < TFS.length - 1 && barsSince(c - 65 * LT.TF_SEC[TFS[i]], TFS[i]) > CAP) i++;
    const tf = TFS[i], half = 65 * LT.TF_SEC[tf], out = go(Math.max(first, c - half), c + half, tf);
    if (out !== old) LT.toast(`Unité de temps passée à ${LT.TF_LABEL[out] || out} pour atteindre cette date.`);
    return out;
  }
  const fr = t => new Date(t * 1000).toLocaleDateString('fr-FR', {timeZone: 'UTC', day: 'numeric', month: 'long', year: 'numeric'});
  // changer d'unité de temps pendant qu'on regarde le passé : la même date reste au milieu (avant : retour aux dernières bougies)
  function keep(tf) {
    const p = main(), d = S().data;
    if (goal || !p || !d || !p.n || keyOf(d) !== o.key) return;
    const r = p.chart.timeScale().getVisibleLogicalRange();
    if (!r || r.to >= p.n - 1) return;                                   // la dernière bougie est à l'écran : vue de départ, comme d'habitude
    const mid = o.all[Math.max(0, Math.min(o.all.length - 1, Math.round((r.from + r.to) / 2)))][0], half = 65 * LT.TF_SEC[tf];
    if (barsSince(mid - half, tf) > CAP) { LT.toast(`Cette date est trop loin pour l'unité ${LT.TF_LABEL[tf] || tf} : retour aux dernières bougies.`); return; }
    goal = {sym: S().symbol, tf, from: Math.max(oldest(), mid - half), to: mid + half};
  }
  const pending = d => !!(goal && d && goal.sym === d.symbol && goal.tf === d.tf);
  function drop() { goal = null; }

  // ---------- échelle logarithmique ----------
  const isLog = tf => { const l = S().logs || {}, k = tf || S().tf; return typeof l[k] === 'boolean' ? l[k] : k === '1w' || k === '1M'; };
  function setLog(tf, on) { S().logs = {...(S().logs || {}), [tf]: !!on}; LT.savePrefs(); }
  function toggleLog() { setLog(S().tf, !isLog()); applyLog(); if (LT.pollXProf) LT.pollXProf(); }
  function applyLog() { LT.panels().forEach(p => p.applyScale()); paint(); S().version++; }

  // ---------- d'où viennent les bougies ----------
  const NAME = {'Binance perpétuel': 'Binance'};
  function source(t) {
    const h = S().data && S().data.history, src = h && h.src;
    if (!src || !src.length) return 'Binance';
    let n = src[0][1]; for (const [a, k] of src) if (t >= a) n = k;
    return NAME[n] || n;
  }
  const seams = () => { const h = S().data && S().data.history, s = (h && h.src) || []; return s.slice(1).map(([t, n], i) => [t, NAME[s[i][1]] || s[i][1], NAME[n] || n]); };

  // ---------- bouton et menu ----------
  function paint() {
    const b = document.getElementById('perBtn'); if (b) b.classList.toggle('busy', o.busy || !!goal);
    document.querySelectorAll('[data-nav="log"]').forEach(x => x.classList.toggle('on', isLog()));
  }
  function menu(btn) {
    const first = oldest(), max = new Date().toISOString().slice(0, 10), min = first ? new Date(first * 1000).toISOString().slice(0, 10) : '2010-07-17';
    LT.popMenu(btn, `<h5>Afficher les derniers</h5><div class="pergrid">${PER.map(([n, d]) => `<button type="button" data-per="${d}"${d ? '' : ` class="all" title="Depuis la première bougie : ${first ? fr(first) : ''}"`}>${n}</button>`).join('')}</div>` +
      `<h5>Aller à une date</h5><div class="perdate"><input type="date" data-perdate min="${min}" max="${max}" aria-label="Date à afficher"><button type="button" data-pergo>Aller</button></div>` +
      `<small class="pernote">${first ? `Premières bougies : ${fr(first)}. ` : ''}Tu peux aussi défiler ou dézoomer vers la gauche.</small>` +
      `<h5>Échelle des prix</h5><button type="button" data-perlog class="${isLog() ? 'on' : ''}">${VIZ.icon(isLog() ? 'check' : 'plus', 15)}<span>Logarithmique<small>une même hauteur = un même pourcentage</small></span></button>`,
    b => {
      if (b.dataset.per != null) { period(+b.dataset.per); return true; }
      if (b.dataset.pergo != null) { const v = b.parentElement.querySelector('input').value; if (!v) return false; date(v); return true; }
      if (b.dataset.perlog != null) { toggleLog(); return true; }
      return false;
    }, 'permenu');
    const inp = document.querySelector('.permenu [data-perdate]');
    if (inp) inp.addEventListener('keydown', e => { if (e.key === 'Enter' && inp.value) { date(inp.value); LT.closePop(); } });
  }
  function init(lt) {
    LT = lt;
    const b = document.getElementById('perBtn'); if (b) b.onclick = () => menu(b);
  }
  return {init, join, load, onRange, check, go, period, date, settle, keep, pending, drop, isLog, setLog, toggleLog, applyLog, source, seams, paint, menu, lower, state: o, goal: () => goal, PER, CAP};
})();
