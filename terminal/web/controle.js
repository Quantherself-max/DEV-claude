// V70 : « Tes données », dans le menu d'état en haut à droite. Chaque source est-elle à jour, les chiffres sont-ils justes ? C'est le terminal qui
// contrôle, en permanence (data/checkup.py) ; ce module le montre : une phrase, ce qui cloche s'il y en a, puis le détail par groupe à déplier.
var Controle = (() => {                                                  // rechargeable (voir app.js, loadMissing)
  'use strict';
  let LT = null, box = null, last = null, err = '', timer = null, html = '', busy = false;
  const open = new Set(), {esc} = VIZ;
  const S = () => LT.st, base = s => String(s || '').replace('USDT', '');
  const pop = () => document.getElementById('hStatusPop'), shown = () => { const p = pop(); return !!p && !p.hidden; };
  const MARK = {ok: '✓', late: '!', down: '!', wait: '…', off: '–', warn: '!', bad: '✕', info: '✓'};
  const TONE = {ok: 'ok', info: 'ok', warn: 'warn', late: 'warn', down: 'warn', bad: 'bad', wait: 'wait', off: 'off'};
  const many = (n, w) => `${n} ${w}${n > 1 ? 's' : ''}`;
  const ago = s => s == null ? '' : 'il y a ' + (s < 90 ? Math.round(s) + ' s' : s < 5400 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' j');
  const mark = s => `<i class="ckm ${TONE[s] || 'off'}" aria-hidden="true">${MARK[s] || '–'}</i>`;

  // une source : son nom, une précision, et à droite l'âge de sa dernière donnée (ou ce qui se passe)
  function row(r) {
    const right = r.state === 'off' ? 'en veille' : r.state === 'wait' && r.age == null ? 'en attente' : r.text || (r.age == null ? 'rien reçu' : ago(r.age));
    const sub = r.why || r.note;
    return `<div class="ckr"${r.error ? ` title="${esc(r.error)}"` : ''}>${mark(r.state)}<span>${esc(r.name)}${sub ? `<small>${esc(sub)}</small>` : ''}</span><em>${esc(right)}</em></div>`;
  }
  const fold = (id, state, name, right, rows) => `<details class="ckg" data-ck="${id}"${open.has(id) ? ' open' : ''}><summary>${mark(state)}<span>${esc(name)}</span><em>${esc(right)}</em></summary>${rows}</details>`;

  function view(d) {
    const tone = TONE[d.state] || 'wait', done = d.checkList.filter(c => c.ok !== null), good = done.filter(c => c.ok).length;
    const issues = d.issues.slice(0, 3).map(x => `<div class="cki ${x.group === 'opt' || x.group === 'macro' || x.group === 'hist' ? '' : tone}"><b>${esc(x.name)}</b> : ${esc(x.text)}${x.why ? `<small>${esc(x.why)}</small>` : ''}</div>`).join('');
    const more = d.issues.length > 3 ? `<div class="ckmore">et ${many(d.issues.length - 3, 'autre')}, dans le détail ci-dessous</div>` : '';
    const others = d.others.map(o => `<div class="cki ${o.state === 'bad' ? 'bad' : 'warn'}"><b>${esc(base(o.symbol))}</b> : ${esc(o.text)}</div>`).join('');
    return `<div class="ckh ${tone}">${mark(d.state)}<div><b>${esc(d.text)}</b><small>${esc(base(d.symbol))} : ${many(d.sources, 'source')} suivie${d.sources > 1 ? 's' : ''}, ${many(done.length, 'recoupement')}</small></div></div>` +
      issues + more + others +
      d.groups.map(g => fold(g.id, g.state, g.name, g.state === 'late' ? `${g.ok} sur ${g.of}` : g.state === 'wait' ? 'en cours' : 'à jour', g.rows.map(row).join(''))).join('') +
      fold('chk', good < done.length ? 'late' : done.length ? 'ok' : 'wait', 'Chiffres recoupés', done.length ? `${good} sur ${done.length}` : 'en cours',
        d.checkList.map(c => `<div class="ckr">${mark(c.ok === null ? 'wait' : c.ok ? 'ok' : 'late')}<span>${esc(c.name)}<small>${esc(c.text)}</small></span></div>`).join('') +
        '<p class="ckn">Le même chiffre est calculé par deux chemins différents : il doit être le même. Des bougies manquantes ou qui ne collent pas sont relues toutes seules.</p>');
  }
  function paint() {
    if (!box || !shown()) return;
    const d = last && last.symbol === S().symbol ? last : null;
    const h = d ? view(d) : `<div class="ckh wait">${mark('wait')}<div><b>${err ? 'Contrôle indisponible' : 'Contrôle des données…'}</b><small>${esc(err || 'lecture en cours')}</small></div></div>`;
    if (h !== html) { html = h; box.innerHTML = h; }
  }
  async function poll() {
    clearTimeout(timer);
    const wait = () => { clearTimeout(timer); timer = setTimeout(poll, shown() ? 5000 : 60000); };
    if (busy || document.hidden || !S().symbol) return wait();
    busy = true;
    const sym = S().symbol;
    try { const d = await LT.api('/api/checkup?symbol=' + sym, undefined, 9000); err = ''; if (sym === S().symbol) last = d; }
    catch (e) { err = e && e.name === 'AbortError' ? 'le terminal met trop de temps à répondre' : String((e && e.message) || e).slice(0, 120); last = null; }
    finally { busy = false; paint(); wait(); }
  }
  // lu par headStatus (app.js) : l'état d'ensemble et la phrase, pour la pastille et sa bulle. Un contrôle de plus de 3 minutes ne compte plus.
  function state() {
    const d = last && last.symbol === S().symbol ? last : null;
    return d && Math.abs(LT.serverNow() - d.t) < 180000 ? {state: d.state, text: d.text, why: d.issues.slice(0, 2).map(x => `${x.name} : ${x.text}`).join('\n')} : null;
  }
  function init(lt) {
    LT = lt; box = document.getElementById('ckBox');
    if (!box) return;
    box.addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.ck; if (k) { if (e.target.open) open.add(k); else open.delete(k); html = ''; } }, true);
    timer = setTimeout(poll, 4000);
  }
  return {init, state, poll, show: () => { html = ''; paint(); poll(); }, onSymbol: () => { last = null; html = ''; paint(); clearTimeout(timer); timer = setTimeout(poll, 1500); }};
})();
