/* V75 : l'actualité à la seconde. Une seule demande reste ouverte : le terminal y répond dès qu'une nouvelle arrive ou change de statut, et les parties de la
   page qui montrent l'actualité se relisent aussitôt. Plusieurs fenêtres ouvertes : une seule attend et prévient les autres (un navigateur ne garde que six
   demandes ouvertes à la fois). Fenêtre cachée : rien n'est demandé. */
const Fil = (() => {
  'use strict';
  const subs = new Set(), NAME = 'lt-actu', nap = ms => new Promise(r => setTimeout(r, ms));
  let LT = null, rev = 0, on = false, ac = null, bus = null;
  const hidden = () => typeof document !== 'undefined' && document.hidden;
  function got(r, share) {
    if (!r || r === rev) return;
    rev = r;
    if (share && bus) bus.postMessage(r);
    subs.forEach(f => { try { f(r); } catch (e) { /* une partie en panne n'empêche pas les autres */ } });
  }
  async function ask() {                                                 // une attente ; rend le temps de repos avant la suivante
    const t = Date.now(), was = rev; ac = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const lost = setTimeout(() => ac && ac.abort(), 45000);              // connexion perdue sans le dire (ordinateur mis en veille)
    try { const r = await LT.api('/api/news/wait?since=' + rev, undefined, 0, ac && ac.signal); got(r.rev, true); return !r.rev ? 60000 : rev !== was ? 300 : Date.now() - t < 1000 ? 15000 : 0; }
    catch (e) { return hidden() ? 0 : 5000; }
    finally { clearTimeout(lost); ac = null; }
  }
  const seen = () => new Promise(r => { if (!hidden()) return r(); const f = () => { if (!hidden()) { document.removeEventListener('visibilitychange', f); r(); } }; document.addEventListener('visibilitychange', f); });
  async function lead() { while (!hidden()) await nap(await ask()); }
  async function run() {
    for (;;) {
      await seen();
      const L = typeof navigator !== 'undefined' && navigator.locks;
      try { if (L && bus) await L.request(NAME, lead); else await lead(); } catch (e) { await nap(5000); }
    }
  }
  function init(lt) {
    if (on) return; LT = lt; on = true;
    try { bus = new BroadcastChannel(NAME); bus.onmessage = e => got(+e.data || 0, false); } catch (e) { bus = null; }
    document.addEventListener('visibilitychange', () => { if (hidden() && ac) ac.abort(); });
    run();
  }
  return {init, on: f => { subs.add(f); return () => subs.delete(f); }, _: {got, ask, rev: () => rev, set: x => { LT = x; }}};
})();
