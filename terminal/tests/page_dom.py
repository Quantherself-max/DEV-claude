"""V72 · Mini-navigateur pour les tests de la page : il lit le HTML que la page écrit, et permet de cliquer dessus comme le ferait la personne.
Balises (mal fermées : erreur), attributs, sélecteurs simples (balise, #id, .classe, [attribut], [attribut="valeur"], descendance, « > »), événements qui remontent, replis qui
s'ouvrent. Rien n'est dessiné à l'écran, mais les graphiques de VIZ s'écrivent vraiment (clientWidth : 600). À mettre après PRELUDE (tests/test_v69.py)."""
from __future__ import annotations

DOM = r"""
const unesc = s => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&nbsp;/g, '\u00a0').replace(/&amp;/g, '&');
const VOID = new Set(['img', 'input', 'br', 'hr', 'meta', 'link']), kebab = k => 'data-' + k.replace(/[A-Z]/g, c => '-' + c.toLowerCase());
class Elem {
  constructor(tag, at = {}) { Object.assign(this, {tagName: tag.toUpperCase(), at, kids: [], parentNode: null, on: [], nodeType: 1, scrollLeft: 0, scrollTop: 0, clientWidth: 600, offsetWidth: 600, scrollWidth: 600, offsetLeft: 0, complete: true, naturalWidth: 0, style: {}}); }
  get children() { return this.kids.filter(k => k.nodeType === 1); }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  set textContent(t) { this.kids = [{nodeType: 3, textContent: String(t)}]; }
  get className() { return this.at.class || ''; }
  set className(v) { this.at.class = v; }
  get classList() { const has = () => this.className.split(/\s+/).filter(Boolean), put = L => { this.className = L.join(' '); }; return {contains: c => has().includes(c), add: (...C) => put([...new Set([...has(), ...C])]), remove: (...C) => put(has().filter(x => !C.includes(x))), toggle: (c, f) => { const w = f === undefined ? !has().includes(c) : !!f; put(w ? [...new Set([...has(), c])] : has().filter(x => x !== c)); return w; }}; }
  get dataset() { return new Proxy(this.at, {get: (a, k) => a[kebab(k)], set: (a, k, v) => { a[kebab(k)] = String(v); return true; }, has: (a, k) => kebab(k) in a}); }
  get id() { return this.at.id || ''; }
  get src() { return this.at.src || ''; }
  get value() { return this.val ?? this.at.value ?? ''; }
  set value(v) { this.val = String(v); }
  get open() { return 'open' in this.at; }
  set open(v) { if (this.open === !!v) return; if (v) this.at.open = ''; else delete this.at.open; setTimeout(() => this.fire('toggle', {}, false), 0); }
  get hidden() { return 'hidden' in this.at; }
  set hidden(v) { if (v) this.at.hidden = ''; else delete this.at.hidden; }
  getAttribute(k) { return k in this.at ? this.at[k] : null; }
  setAttribute(k, v) { this.at[k] = String(v); }
  removeAttribute(k) { delete this.at[k]; }
  get parentElement() { return this.parentNode; }
  get isConnected() { let e = this; while (e.parentNode) e = e.parentNode; return e === body; }
  contains(x) { for (; x; x = x.parentNode) if (x === this) return true; return false; }
  get innerHTML() { return this.html || ''; }
  set innerHTML(h) { this.kids.forEach(k => { k.parentNode = null; }); this.kids = []; this.html = h; parse(this, h); this.writes = (this.writes || 0) + 1; }
  replaceWith(x) { const p = this.parentNode; if (x.parentNode) x.parentNode.kids = x.parentNode.kids.filter(k => k !== x); p.kids[p.kids.indexOf(this)] = x; x.parentNode = p; this.parentNode = null; }
  appendChild(x) { x.parentNode = this; this.kids.push(x); return x; }
  remove() { if (this.parentNode) this.parentNode.kids = this.parentNode.kids.filter(k => k !== this); this.parentNode = null; }
  all() { return this.children.flatMap(k => [k, ...k.all()]); }
  is(s) { return !s.includes(':hover') && s.match(/^[\w*-]+|[#.][\w-]+|\[[^\]]+\]/g).every(q => q === '*' || (q[0] === '#' ? this.id === q.slice(1) : q[0] === '.' ? this.classList.contains(q.slice(1)) : q[0] === '[' ? (m => m[1] in this.at && (m[2] === undefined || this.at[m[1]] === m[2]))(q.match(/^\[([\w-]+)(?:="?([^"\]]*)"?)?\]$/)) : this.tagName === q.toUpperCase())); }
  matches(sel) { return sel.split(',').some(one => { const S = one.match(/(?:\[[^\]]*\]|[^\s>\[])+|>/g); const up = (e, i) => { if (!e || !e.is || !e.is(S[i])) return false; if (!i) return true; if (S[i - 1] === '>') return up(e.parentNode, i - 2); for (let p = e.parentNode; p; p = p.parentNode) if (up(p, i - 1)) return true; return false; }; return up(this, S.length - 1); }); }
  closest(s) { for (let e = this; e; e = e.parentNode) if (e.matches(s)) return e; return null; }
  querySelectorAll(s) { return this.all().filter(e => e.matches(s)); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
  addEventListener(t, f, cap) { this.on.push([t, f, !!cap]); }
  fire(t, o = {}, bubble = true) {
    const ev = {type: t, target: this, prevented: false, preventDefault() { ev.prevented = true; }, stopPropagation() {}, clientX: 0, clientY: 0, ...o}, P = []; for (let e = this; e; e = e.parentNode) P.push(e); P.push(document);
    const run = (e, cap) => (e.on || []).forEach(([k, f, c]) => { if (k === t && c === cap) { ev.currentTarget = e; f(ev); } });
    P.slice().reverse().forEach(e => run(e, true)); (bubble ? P : [this]).forEach(e => run(e, false)); return ev;
  }
  click() { const s = this.closest('summary'); this.fire('click'); if (s && s.parentNode) s.parentNode.open = !s.parentNode.open; }
  blur() { if (document.activeElement === this) document.activeElement = body; }
  focus() { document.activeElement = this; }
  scrollIntoView() {}
  getClientRects() { return [1]; }
  getBoundingClientRect() { return {left: 0, top: 0, width: this.clientWidth, height: 200}; }
}
const body = new Elem('body'), document = ctx.document = {on: [], addEventListener(t, f, cap) { this.on.push([t, f, !!cap]); }, createElement: t => new Elem(t), body, activeElement: body, querySelector: s => body.querySelector(s), querySelectorAll: s => body.querySelectorAll(s), getElementById: i => body.querySelector('#' + i)};
function parse(root, html) {
  const at = [root], T = /<!--[\s\S]*?-->|<\/([\w-]+)\s*>|<([\w-]+)((?:\s+[^\s=>\/]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?)*)\s*(\/?)>|([^<]+)|</g; let m;
  while ((m = T.exec(html))) {
    const top = at[at.length - 1];
    if (m[1]) { if (at.length < 2 || top.tagName !== m[1].toUpperCase()) throw Error(`</${m[1]}> ferme <${top.tagName}> … ` + html.slice(Math.max(0, m.index - 90), m.index + 20)); at.pop(); }
    else if (m[2]) { const a = {}; for (const x of m[3].matchAll(/([^\s=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s]+)))?/g)) a[x[1]] = unesc(x[2] ?? x[3] ?? x[4] ?? ''); const e = new Elem(m[2], a); top.appendChild(e); if (!m[4] && !VOID.has(m[2])) at.push(e); }
    else if (m[5]) top.kids.push({nodeType: 3, textContent: unesc(m[5])});
  }
  if (at.length > 1) throw Error('balise jamais fermée : ' + at[at.length - 1].tagName + ' ' + JSON.stringify(at[at.length - 1].at).slice(0, 80));
}
// la page testée vit dans #app ; tap() clique sur ce qui est affiché, et refuse d'inventer un bouton qui n'y est pas
const app = body.appendChild(new Elem('div', {id: 'app'})), txt = e => (e ? e.textContent.replace(/[\u00a0\u202f\s]+/g, ' ').trim() : null), wait = (ms = 0) => new Promise(r => setTimeout(r, ms));
const tap = s => { const e = app.querySelector(s); if (!e) throw Error('rien à cliquer : ' + s); e.click(); return e; };
"""
