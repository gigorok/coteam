// The whole page in node, for CoteamTest.page(): index.html as a small fake DOM, its scripts as they are, then the test's code (on stdin)
// in their scope. Before you change this, read docs/dev/tests.md.
// shortcut: no layout (sizes are 0 unless a test sets them), no CSS and only the DOM the page uses; what is missing throws, so add it here then.
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, "..");
const VOID = /^(area|base|br|col|hr|img|input|link|meta)$/;

class Target {  // what takes events: elements, document, window
  addEventListener(type, f) { (this._on ||= {})[type] = [...this._on[type] || [], f]; }
  removeEventListener(type, f) { if (this._on?.[type]) this._on[type] = this._on[type].filter(g => g !== f); }
  dispatchEvent(e) {
    e.target ||= this;
    for (let n = this; n && !e.stopped; n = e.bubbles ? n.parentNode : null) {
      e.currentTarget = n;
      for (const f of [n["on" + e.type], ...n._on?.[e.type] || []]) if (f?.call(n, e) === false) e.preventDefault();
    }
    return !e.defaultPrevented;
  }
}
class Event {
  constructor(type, more) { Object.assign(this, { type, bubbles: false, defaultPrevented: false, button: 0 }, more); }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stopped = true; }
}
// What childNodes, children, options and querySelectorAll give: an array's map or filter is missing, as in a browser, and children has
// no forEach either. Read anew each time, so a loop that removes nodes skips some, as there (querySelectorAll's list stays as it was).
const collection = (get, each) => new Proxy({}, { get(_, k) {
  if (k === Symbol.iterator) return function* () { for (let i = 0; i < get().length; i++) yield get()[i]; };
  if (k === "forEach" && each) return f => { for (let i = 0; i < get().length; i++) f(get()[i], i); };
  return k === "length" || /^\d+$/.test(String(k)) ? get()[k] : undefined;
} });
class Node extends Target {
  parentNode = null;
  _nodes = [];
  get parentElement() { return this.parentNode instanceof Element ? this.parentNode : null; }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === document; }
  get childNodes() { return collection(() => this._nodes, true); }
  get firstChild() { return this._nodes[0] || null; }
  get lastChild() { return this._nodes.at(-1) || null; }
  get _elements() { return this._nodes.filter(n => n instanceof Element); }
  get children() { return collection(() => this._elements); }
  get firstElementChild() { return this._elements[0] || null; }
  get lastElementChild() { return this._elements.at(-1) || null; }
  get nextSibling() { return this._beside("_nodes", 1); }
  get nextElementSibling() { return this._beside("_elements", 1); }
  get previousElementSibling() { return this._beside("_elements", -1); }
  _beside(list, by) { const l = this.parentNode?.[list]; return l?.[l.indexOf(this) + by] || null; }
  _put(at, kids) {  // at: the node to put them before, null for the end
    for (const k of kids.flatMap(k => k instanceof Fragment ? [...k._nodes] : [k])) {
      const n = k instanceof Node ? k : new Text(String(k));
      if (n.contains(this)) throw new Error("a node can't go into itself");
      n.remove();
      this._nodes.splice(at ? this._nodes.indexOf(at) : this._nodes.length, 0, n);
      n.parentNode = this;
    }
  }
  append(...kids) { this._put(null, kids); }
  appendChild(kid) { this._put(null, [kid]); return kid; }
  insertBefore(kid, at) { this._put(at, [kid]); return kid; }
  prepend(...kids) { this._put(this.firstChild, kids); }
  before(...kids) { this.parentNode._put(this, kids); }
  after(...kids) { const p = this.parentNode, mark = new Text(""); p._put(this.nextSibling, [mark]); p._put(mark, kids); mark.remove(); }
  replaceWith(...kids) { this.parentNode?._put(this, kids); this.remove(); }
  replaceChildren(...kids) { for (const k of [...this._nodes]) k.remove(); this._put(null, kids); }
  remove() {  // a moved or removed node loses the focus, as in a browser
    if (document.activeElement && this.contains(document.activeElement)) document.activeElement = document.body;
    const p = this.parentNode; if (p) p._nodes.splice(p._nodes.indexOf(this), 1); this.parentNode = null;
  }
  contains(n) { while (n && n !== this) n = n.parentNode; return !!n; }
  get textContent() { return this._nodes.map(n => n.textContent).join(""); }
  set textContent(v) { this.replaceChildren(...v == null || v === "" ? [] : [String(v)]); }
  querySelectorAll(sel) {
    selector(sel);  // a bad one throws even where there is nothing to match
    const all = n => n._elements.flatMap(k => [k, ...all(k)]), found = all(this).filter(n => matches(n, sel, this));
    return collection(() => found, true);
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
class Text extends Node {
  constructor(data) { super(); this.data = data; }
  get nodeType() { return 3; }
  get textContent() { return this.data; }
  get outerHTML() { return escape(this.data); }
  cloneNode() { return new Text(this.data); }
}
class Fragment extends Node {}
const escape = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
class Element extends Node {
  constructor(tag) {
    super();
    const vars = {};
    Object.assign(this, { localName: tag, tagName: tag.toUpperCase(), attrs: {}, scrollTop: 0, scrollLeft: 0, scrollHeight: 0, scrollWidth: 0, clientHeight: 0, clientWidth: 0,
      offsetTop: 0, offsetLeft: 0, offsetHeight: 0, offsetWidth: 0 });
    this.style = Object.assign(vars, { setProperty: (k, v) => { vars[k] = String(v); }, removeProperty: k => { delete vars[k]; } });
    const name = k => "data-" + k.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
    this.dataset = new Proxy({}, { get: (_, k) => this.attrs[name(k)], set: (_, k, v) => { this.attrs[name(k)] = String(v); return true; }, has: (_, k) => name(k) in this.attrs,
      deleteProperty: (_, k) => delete this.attrs[name(k)] });
    const list = () => (this.attrs.class || "").split(/\s+/).filter(Boolean), save = l => { this.attrs.class = [...new Set(l)].join(" "); };
    this.classList = { contains: c => list().includes(c), add: (...c) => save([...list(), ...c]), remove: (...c) => save(list().filter(x => !c.includes(x))),
      toggle: (c, on = !list().includes(c)) => { save(on ? [...list(), c] : list().filter(x => x !== c)); return on; } };
  }
  getAttribute(k) { return this.attrs[k] ?? null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  toggleAttribute(k, on = !(k in this.attrs)) { if (on) this.attrs[k] = ""; else delete this.attrs[k]; return on; }
  get href() { return "href" in this.attrs ? new URL(this.attrs.href, location.href).href : ""; }
  set href(v) { this.attrs.href = String(v); }
  get tabIndex() { return +(this.attrs.tabindex ?? (/^(a|button|input|select|textarea|summary)$/.test(this.localName) ? 0 : -1)); }
  set tabIndex(v) { this.attrs.tabindex = String(v); }
  get options() { return collection(() => [...this.querySelectorAll("option")]); }
  get value() {
    if (this.localName === "select") {  // what was set, while it is (still) one of the options; none that has it: ""
      const all = [...this.options], set = this._set;
      if (set && (set.option ? all.includes(set.option) : all.length === set.all.length && all.every((o, i) => o === set.all[i]))) return set.option?.value ?? "";
      return (all.find(o => o.hasAttribute("selected")) || all[0])?.value ?? "";
    }
    return this._value ?? (this.localName === "textarea" ? this.textContent : this.attrs.value ?? (this.localName === "option" ? this.textContent : this.type === "checkbox" || this.type === "radio" ? "on" : ""));
  }
  set value(v) {
    this._value = String(v ?? "");
    if (this.localName === "select") { const all = [...this.options]; this._set = { all, option: all.find(o => o.value === this._value) }; }
  }
  get checked() { return this._checked ?? "checked" in this.attrs; }
  set checked(v) { this._checked = !!v; }
  get content() { return this; }  // a template's
  get offsetParent() { for (let n = this; n; n = n.parentElement) if (n.hidden) return null; return this.isConnected ? document.body : null; }
  get innerHTML() { return this._nodes.map(n => n.outerHTML).join(""); }
  get outerHTML() {
    const attrs = Object.entries(this.attrs).map(([k, v]) => ` ${k}="${v}"`).join("");
    return `<${this.localName}${attrs}>${VOID.test(this.localName) ? "" : `${this.innerHTML}</${this.localName}>`}`;
  }
  set innerHTML(v) { throw new Error("no innerHTML: what agents write is untrusted"); }
  matches(sel) { return matches(this, sel, this); }
  closest(sel) { let n = this; while (n && !n.matches(sel)) n = n.parentElement; return n; }
  cloneNode(deep) { const n = new Element(this.localName); Object.assign(n.attrs, this.attrs); if (deep) n.append(...this._nodes.map(k => k.cloneNode(true))); return n; }
  focus() { if (!this.isConnected || this.disabled || this.closest("[inert], [hidden], dialog:not([open])")) return; document.activeElement = this; this.dispatchEvent(new Event("focus")); }
  blur() { if (document.activeElement === this) document.activeElement = document.body; this.dispatchEvent(new Event("blur")); }
  click() { if (!this.disabled) this.dispatchEvent(new Event("click", { bubbles: true })); }
  getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 }; }
  getClientRects() { return this.offsetParent ? [this.getBoundingClientRect()] : []; }
  scrollTo(to) { this.scrollTop = to.top; }
  scrollIntoView() {}
  select() {}
  reset() { for (const f of this.querySelectorAll("input, textarea, select")) { delete f._value; delete f._checked; delete f._set; } }  // a form's
  setSelectionRange() {}
  setCustomValidity() {}
  showModal() { this.open = true; }
  close() { this.open = false; this.dispatchEvent(new Event("close")); }
  showPopover() { this._popover = true; }
  hidePopover() { this._popover = false; }
}
for (const k of ["hidden", "disabled", "open", "multiple", "readOnly", "inert"])
  Object.defineProperty(Element.prototype, k, { get() { return k.toLowerCase() in this.attrs; }, set(v) { this.toggleAttribute(k.toLowerCase(), !!v); } });
for (const [k, name] of [["id"], ["title"], ["type"], ["name"], ["src"], ["alt"], ["placeholder"], ["className", "class"]])
  Object.defineProperty(Element.prototype, k, { get() { return this.attrs[name || k] ?? ""; }, set(v) { this.attrs[name || k] = String(v); } });

// Selectors: tag, #id, .class, [attr], [attr=v], [attr^=v], the pseudo-classes below, " " and ">", lists. Anything else throws.
const PSEUDO = {
  checked: n => n.checked, disabled: n => n.disabled, "popover-open": n => !!n._popover, scope: (n, _, scope) => n === scope,
  not: (n, arg, scope) => !matches(n, arg, scope), has: (n, arg) => n.querySelectorAll(":scope " + arg).length > 0,
};
const SIMPLE = /^(?:([a-zA-Z][\w-]*|\*)|#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:(\^?)=(?:"([^"]*)"|([^\]]*)))?\]|:([a-z-]+)(?:\(((?:[^()]|\([^()]*\))*)\))?)/;
function compile(sel) {  // [[combinator, [test, ...]], ...], the last compound first
  const steps = [];
  let rest = sel.trim(), comb = "";
  while (rest) {
    const tests = [];
    for (let m; rest && (m = SIMPLE.exec(rest)); rest = rest.slice(m[0].length)) {
      const [, tag, id, cls, attr, starts, quoted, plain, pseudo, arg] = m, v = quoted ?? plain;
      if (pseudo && !PSEUDO[pseudo]) throw new Error(`tests/page.js doesn't know :${pseudo}`);
      tests.push(tag ? n => tag === "*" || n.localName === tag.toLowerCase() : id ? n => n.id === id : cls ? n => n.classList.contains(cls)
        : pseudo ? (n, scope) => PSEUDO[pseudo](n, arg, scope) : n => attr in n.attrs && (v === undefined || (starts ? n.attrs[attr].startsWith(v) : n.attrs[attr] === v)));
    }
    const next = /^(?:\s*(>)\s*|\s+|$)/.exec(rest);
    if (!tests.length || !next) throw new Error(`tests/page.js can't read the selector ${sel}`);
    steps.unshift([comb, tests]);
    comb = next[1] || " ";
    rest = rest.slice(next[0].length);
  }
  if (!steps.length || comb === ">") throw new Error(`tests/page.js can't read the selector ${sel}`);
  return steps;
}
const compiled = new Map();
function selector(sel) {
  if (!compiled.has(sel)) {
    const list = sel.match(/(?:[^,("[]|\([^()]*(?:\([^()]*\)[^()]*)*\)|"[^"]*"|\[[^\]]*\])+/g) || [];
    if (list.join() !== sel) throw new Error(`tests/page.js can't read the selector ${sel}`);  // "a," or a bracket left open
    compiled.set(sel, list.map(compile));
  }
  return compiled.get(sel);
}
function matches(n, sel, scope) {
  const fits = (n, steps, i) => {
    if (!steps[i][1].every(t => t(n, scope))) return false;
    if (i === steps.length - 1) return true;
    for (let p = n.parentElement; p; p = p.parentElement) {
      if (fits(p, steps, i + 1)) return true;
      if (steps[i][0] === ">") return false;
    }
    return false;
  };
  return selector(sel).some(steps => fits(n, steps, 0));
}

const ENTITY = { amp: "&", lt: "<", gt: ">", quot: '"', nbsp: " " };
function parse(html, into) {  // our own index.html: every tag is closed, or void
  const plain = s => s.replace(/&(\w+);/g, (m, e) => ENTITY[e] ?? (() => { throw new Error(`tests/page.js doesn't know ${m}`); })());
  let at = into;
  for (const m of html.matchAll(/<!--[\s\S]*?-->|<!doctype[^>]*>|<(script|style)\b([^>]*)>([\s\S]*?)<\/\1>|<\/([\w-]+)>|<([\w-]+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*(\/?)>|[^<]+/gi)) {
    const [all, raw, , code, end, tag, attrs, closed] = m;
    if (end) { if (at.localName !== end.toLowerCase()) throw new Error(`index.html: </${end}> closes <${at.localName}>`); at = at.parentNode; }
    else if (tag) {
      const n = new Element(tag);
      for (const [, k, v] of attrs.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) n.attrs[k] = plain(v ?? "");
      at.append(n);
      if (!closed && !VOID.test(tag)) at = n;
    } else if (raw?.toLowerCase() === "script") { if (code.trim()) scripts.push(code); else scripts.push({ src: /src="\/([^"]+)"/.exec(all)[1] }); }
    else if (!raw && !all.startsWith("<!")) at.append(plain(all));
  }
  if (at !== into) throw new Error(`index.html: <${at.localName}> isn't closed`);
}

const scripts = [], document = new Node(), timers = [], store = new Map();
const location = { href: "http://localhost/", pathname: "/", search: "", hash: "", replace(v) { this.hash = v; }, reload() {} };
Object.assign(document, { hidden: false, title: "", styleSheets: [], createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag),
  getElementById: id => document.querySelector("#" + id), hasFocus: () => true, execCommand: () => true });
parse(fs.readFileSync(path.join(ROOT, "index.html"), "utf8"), document);
for (const k of ["html", "head", "body"]) document[k === "html" ? "documentElement" : k] = document.querySelector(k);
document.activeElement = document.body;
const observer = class { observe() {} unobserve() {} disconnect() {} };
const timer = again => (f, ms = 0) => { timers.push({ f, ms, again, id: ++timer.id }); return timer.id; };
timer.id = 0;
const clear = id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); };
// What a test steers. fake.answer(url, body): the server; what it returns is the JSON answer, a thrown error a 400 with its message. fake.run(): the waiting
// timeouts (not the intervals), once. fake.error(): the error line's text, taken as expected. fake.asked: the requests made by the test, [url] or [url, body]. fake.settle(): lets promises that can go on do so.
const fake = {
  timers, store, asked: [], answer: () => new Promise(() => {}),
  run() { for (const t of timers.filter(t => !t.again)) { clear(t.id); t.f(); } },
  settle: () => new Promise(r => setImmediate(() => setImmediate(r))),
};
async function fetch(url, opts = {}) {
  const body = opts.body && JSON.parse(opts.body);
  fake.asked.push(body ? [url, body] : [url]);
  const reply = (status, data) => ({ ok: status < 400, status, json: async () => data, text: async () => typeof data === "string" ? data : JSON.stringify(data) });
  try { return reply(200, await fake.answer(url, body)); } catch (e) { return reply(400, { error: e.message }); }
}
const win = { console: { ...console, log: console.error }, URL, URLSearchParams, fake, document, location, fetch, Event, Node,
  ResizeObserver: observer, MutationObserver: observer, IntersectionObserver: observer, innerWidth: 1200, innerHeight: 800,
  setTimeout: timer(false), setInterval: timer(true), clearTimeout: clear, clearInterval: clear, requestAnimationFrame: f => win.setTimeout(f),
  localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) }, navigator: { platform: "MacIntel", clipboard: { writeText: async () => {} } },
  history: { state: null, replaceState(state, _, url) { this.state = state; if (url) location.hash = url; }, pushState(state, _, url) { this.replaceState(state, _, url); }, back() {}, forward() {}, go() {} },
  getSelection: () => null, CSS: { escape: s => s, supports: () => true }, matchMedia: () => ({ matches: false, addEventListener() {} }), getComputedStyle: () => ({ lineHeight: "20px", overflowY: "visible" }), scrollTo() {} };
for (const k of ["addEventListener", "removeEventListener", "dispatchEvent"]) win[k] = Target.prototype[k].bind(win);  // the page calls them bare too
win.window = win.self = win;
vm.createContext(win);
scripts.pop();  // the last one starts the page: the first route and the polls. A test calls what it is about
for (const s of scripts) vm.runInContext(s.src ? fs.readFileSync(path.join(ROOT, s.src), "utf8") : s, win, { filename: s.src || "index.html" });
fake.asked.length = 0;  // not what the scripts ask for as they load

// What the page caught and only showed on its error line (guard, poll) fails the test too, unless the test took it with fake.error().
// Only that: the page reads the line itself.
let shown = "";
const err = document.getElementById("err"), line = Object.getOwnPropertyDescriptor(Node.prototype, "textContent");
Object.defineProperty(err, "textContent", { get: line.get, set(v) { shown ||= v; line.set.call(this, v); } });
fake.error = () => { shown = ""; return err.textContent; };

let done = false;
process.on("exit", code => {  // here, so an error shown after the test's code returned counts too
  if (!done && !code) console.error("the test's code never ended: it waits for an answer fake.answer doesn't give, or a timer fake.run() didn't run");
  else if (shown) console.error(`the page showed an error the test didn't take with fake.error(): ${shown}`);
  else return;
  process.exitCode = 1;
});
vm.runInContext(`(async () => {${fs.readFileSync(0, "utf8")}\n})()`, win, { filename: "the test's code" }).then(
  out => { done = true; fs.writeSync(1, JSON.stringify(out) ?? "null"); },
  e => { done = true; console.error(e); process.exitCode = 1; });
