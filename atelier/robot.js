// Robot : clique, trace, zoome au hasard et note chaque erreur avec les gestes d'avant. node atelier/robot.js <port> - <durée s> <graine> [largeur hauteur] [#/page]
const { chromium } = require('playwright'); const http = require('http');
const [port, heure, dur, graine, W, H, depart] = [process.argv[2], process.argv[3], +process.argv[4], +process.argv[5], +(process.argv[6] || 1600), +(process.argv[7] || 900), process.argv[8] || '#/desk'];
let s = graine * 7919 + 13; const rnd = () => { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }, pick = a => a[Math.floor(rnd() * a.length)];
const get = u => new Promise((ok, ko) => http.get(`http://127.0.0.1:${port}${u}`, r => { let b = ''; r.on('data', x => b += x); r.on('end', () => ok(JSON.parse(b))); }).on('error', ko));
const NO = /installer|mettre à jour|mise à jour|redémarrer|relancer|quitter|arrêter|rapatrier|copier|télécharger|exporter|importer|image|github|envoyer un essai|tester/i;
(async () => {
  const b = await chromium.launch(), ctx = await b.newContext({viewport: {width: W, height: H}, timezoneId: 'Europe/Paris', locale: 'fr-FR', hasTouch: W < 700}), p = await ctx.newPage();
  if (heure !== '-') { const h = await get('/api/health'), O = Math.round((Date.parse(heure + ':00Z') / 1000 + h.uptime - Date.now() / 1000) * 1000);
    await p.addInitScript(`(()=>{const O=${O},D=Date;class X extends D{constructor(...a){a.length?super(...a):super(D.now()+O)} static now(){return D.now()+O}};window.Date=X})()`); }
  // mouchard : tout appel à un graphique déjà retiré est signalé tout de suite, avec son chemin (sans lui, l'erreur ne sort que si un dessin était prévu)
  await p.addInitScript(() => {
    let L, nb = 0;
    const ops = window.__ops = []; window.__bad = [];
    const from = () => (new Error().stack || '').split('\n').slice(3, 10).map(x => x.trim().replace(/http:\/\/[^/]+\//, '').replace(/^at /, '')).join(' < ');
    const note = (c, what, name, n, t0, t1) => { ops.push([Math.round(performance.now()), 'graphique ' + c.__id, name, what, n, t0, t1, from()].join(' ; ')); if (ops.length > 400) ops.shift(); };
    const watch = (c, o, name) => {
      const sd = o.setData, up = o.update; let last = 0;
      o.setData = rows => {
        note(c, 'setData', name, rows.length, rows.length ? rows[0].time : 0, rows.length ? rows[rows.length - 1].time : 0);
        for (let i = 1; i < rows.length; i++) if (!(rows[i].time > rows[i - 1].time)) { console.error(`ORDRE ${name}.setData n° ${i} sur ${rows.length} : ${rows[i - 1].time} puis ${rows[i].time} ${from()}`); break; }
        last = rows.length ? rows[rows.length - 1].time : 0; return sd(rows);
      };
      o.update = r => { note(c, 'update', name, 1, last, r.time); if (!(r.time >= 0)) console.error(`ORDRE ${name}.update sans heure ${r.time} ${from()}`); const x = up(r); last = Math.max(last, r.time); return x; };
    };
    window.addEventListener('error', e => { if (/Value is/.test(e.message)) { const k = ops.length; if (window.__bad.length < 3) window.__bad.push({at: Math.round(performance.now()), stack: String(e.error && e.error.stack).replace(/http:\/\/[^/]+\//g, ''), ops: ops.slice(-160)}); } });
    const hook = (o, st, name) => {
      for (let q = Object.getPrototypeOf(o); q && q !== Object.prototype; q = Object.getPrototypeOf(q)) for (const k of Object.getOwnPropertyNames(q)) {
        if (k === 'constructor' || typeof o[k] !== 'function' || Object.prototype.hasOwnProperty.call(o, k)) continue;
        const f = o[k];
        Object.defineProperty(o, k, {configurable: true, writable: true, value(...a) {
          if (st.dead && k.length > 3 && !/^unsubscribe/.test(k)) console.error('APRÈS RETRAIT ' + name + '.' + k + ' ' + (new Error().stack || '').split('\n').slice(2, 6).map(x => x.trim().replace(/http:\/\/[^/]+\//, '')).join(' < '));
          const r = f.apply(o, a);
          if (r && typeof r === 'object' && !Array.isArray(r) && /^(add\w*Series|timeScale|priceScale)$/.test(k)) hook(r, st, k);
          return r;
        }});
      }
    };
    Object.defineProperty(window, 'LightweightCharts', {configurable: true, get: () => L, set: v => {
      const cc = v.createChart;
      L = Object.assign({}, v, {createChart(...a) { const c = cc(...a), st = {dead: false}, rm = c.remove.bind(c); hook(c, st, 'chart'); c.remove = () => { note(c, 'chart.remove', '', 0, 0, 0); rm(); st.dead = true; };
        const id = ++nb; c.__id = id; for (const f of ['addCandlestickSeries', 'addLineSeries', 'addHistogramSeries', 'addBarSeries', 'addAreaSeries', 'addBaselineSeries', 'addCustomSeries']) { if (typeof c[f] !== 'function') continue; const g = c[f]; c[f] = (...x) => { const q = g(...x), o = x.find(y => y && y.title); watch(c, q, `${f.slice(3)}${o ? ' « ' + o.title + ' »' : ''}`); return q; }; }
        return c; }});
    }});
  });
  if (process.env.LENT) await p.route('**/api/**', async r => { await new Promise(ok => setTimeout(ok, Math.random() * +process.env.LENT)); r.continue().catch(() => 0); });
  const log = [], errs = new Map(), seen = {}; let n = 0;
  const add = (k, t) => { t = String(t).slice(0, 420); if (/WebSocket|ERR_CONNECTION|ERR_TUNNEL|ERR_ABORTED|status of 403/.test(t)) return; const e = errs.get(k + t); if (e) e.n++; else errs.set(k + t, {k, t, n: 1, at: n, before: log.slice(-7)}); };
  p.on('console', x => { if (x.type() === 'error') add('console ', x.text()); }); p.on('pageerror', e => add('exception ', e.stack || e.message));
  p.on('response', r => { if (r.status() >= 400 && r.url().includes('127.0.0.1')) add('réponse ' + r.status() + ' ', r.url().replace(/^.*?\d+\//, '/')); });
  p.on('dialog', d => { log.push('dialogue : ' + d.message().slice(0, 60)); d.dismiss().catch(() => 0); });
  await p.goto(`http://127.0.0.1:${port}/${depart}`); await p.waitForTimeout(4000);
  const t0 = Date.now(); await p.mouse.move(W / 2, H / 2);
  while (Date.now() - t0 < dur * 1000) {
    n++; const x = rnd();
    try {
      if (x < 0.62) {
        const got = await p.evaluate(({r, NO}) => {
          const no = new RegExp(NO, 'i'), vis = [...document.querySelectorAll('button,a[href^="#"],[role=button],[role=tab],select,input,summary,[data-inst],[data-tf],[data-layout],.lg-item,[data-lk] *')].filter(e => {
            const q = e.getBoundingClientRect(); if (q.width < 4 || q.height < 4 || q.bottom < 2 || q.top > innerHeight - 2 || q.right < 2 || q.left > innerWidth - 2 || e.disabled) return false;
            const t = (e.textContent || '').trim() + ' ' + (e.title || '') + ' ' + (e.id || ''); if (no.test(t.slice(0, 160))) return false;
            const c = document.elementFromPoint(Math.min(innerWidth - 2, Math.max(1, q.left + q.width / 2)), Math.min(innerHeight - 2, Math.max(1, q.top + q.height / 2))); return c && (c === e || e.contains(c)); });
          if (!vis.length) return null;
          const e = vis[Math.floor(r * vis.length)], q = e.getBoundingClientRect(), d = Object.entries(e.dataset).slice(0, 2).map(([k, v]) => `${k}=${String(v).slice(0, 24)}`).join(' ');
          return {x: q.left + q.width / 2, y: q.top + q.height / 2, tag: e.tagName, type: e.type || '', name: `${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}[${d}] « ${(e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 34)} »`, opts: e.tagName === 'SELECT' ? [...e.options].map(o => o.value) : null, sel: e.id ? '#' + CSS.escape(e.id) : null};
        }, {r: rnd(), NO: NO.source});
        if (got) {
          log.push(got.name); seen[got.name] = 1;
          if (got.opts) await p.evaluate(({x, y, v}) => { const e = document.elementFromPoint(x, y), q = e && (e.closest('select') || e.querySelector && e.querySelector('select')); if (q) { q.value = v; q.dispatchEvent(new Event('input', {bubbles: true})); q.dispatchEvent(new Event('change', {bubbles: true})); } }, {x: got.x, y: got.y, v: pick(got.opts)});
          else { await p.mouse.click(got.x, got.y, {button: rnd() < 0.05 ? 'right' : 'left', clickCount: rnd() < 0.06 ? 2 : 1});
            if (got.tag === 'INPUT' && /text|number|search|date|time/.test(got.type) && rnd() < 0.6) { const v = pick(['1', '0', '-5', '', 'abc', '99999999', '0,5', '2024-02-30', '<b>x</b>']); log.push('écrit « ' + v + ' »'); await p.keyboard.type(v); if (rnd() < 0.7) await p.keyboard.press('Enter'); } }
        }
      } else if (x < 0.74) { const a = [80 + rnd() * (W - 200), 130 + rnd() * (H - 200)]; await p.mouse.move(...a); const d = (rnd() - 0.5) * 900; log.push('molette ' + Math.round(d)); await p.mouse.wheel(rnd() < 0.2 ? d : 0, d); }
      else if (x < 0.88) { const a = [80 + rnd() * (W - 220), 130 + rnd() * (H - 220)], z = [80 + rnd() * (W - 220), 130 + rnd() * (H - 220)]; log.push('glisse'); await p.mouse.move(...a); await p.mouse.down(); await p.mouse.move((a[0] + z[0]) / 2, (a[1] + z[1]) / 2, {steps: 3}); await p.mouse.move(...z, {steps: 3}); await p.mouse.up(); }
      else if (x < 0.94) { const k = pick(['Escape', 'Escape', 'Delete', 'ArrowLeft', 'ArrowRight', 'Control+z', 'Control+y', 'Enter', 'Tab', '+', '-']); log.push('touche ' + k); await p.keyboard.press(k); }
      else await p.mouse.move(rnd() * W, rnd() * H, {steps: 4});
    } catch (e) { add('robot ', e.message.split('\n')[0]); }
    await p.waitForTimeout(25 + rnd() * 110);
    if (n % 9 === 0) { const bad = await p.evaluate(() => { const t = document.body.innerText, m = t.match(/.{0,50}(\bNaN\b|\bundefined\b|\bnull\b|Infinity|\[object).{0,40}/); return m ? m[0] : null; }).catch(() => null); if (bad) add('texte cassé ', bad); }
    if (n % 40 === 0) { const d = await p.evaluate(() => ({h: location.hash, ok: typeof LT !== 'undefined' && !!LT.st})).catch(() => null); if (!d || !d.ok) { add('page perdue ', JSON.stringify(d)); await p.goto(`http://127.0.0.1:${port}/#/desk`); await p.waitForTimeout(2500); } }
  }
  const end = await p.evaluate(() => ({hash: location.hash, sym: LT.st.symbol, tf: LT.st.tf, bougies: LT.st.data && LT.st.data.candles ? LT.st.data.candles.length : 0}));
  console.log(`graine ${graine}, ${W}x${H} : ${n} gestes, ${Object.keys(seen).length} boutons différents, fin ${JSON.stringify(end)}`);
  if (!errs.size) console.log('  aucune erreur'); else for (const e of errs.values()) console.log(`  [${e.n} fois, geste ${e.at}] ${e.k}${e.t.replace(/\s*\n\s*/g, ' | ')}\n     avant : ${e.before.join(' > ')}`);
  const bad = await p.evaluate(() => window.__bad || []).catch(() => []);
  if (bad.length) { require('fs').writeFileSync(`bad${graine}.json`, JSON.stringify(bad, null, 1)); console.log(`  trace complète : bad${graine}.json`); }
  await b.close();
})();
