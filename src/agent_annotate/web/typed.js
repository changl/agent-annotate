// ── What the reviewer typed, kept apart from everything else (#40118) ──
// Every text typed on this page is written to the device at each key, as its
// own record under its own storage key: no redraw, draft, Refresh or other tab
// can change it. A text that is in no box and not on the server is shown on
// its card with "Put it back"; all of them are listed in the rail. Nothing
// here ever changes a box by itself or sends anything.
// The page is read through AnnotateDocs.typed (shell.js); typing is recorded
// without it, so it also works while the page loads or if the shell fails.
(function () {
'use strict';
const PAGE = 'annotate:typed:' + location.pathname + ':';
const DAY = 864e5, CUT = 20, SAVING = 20000;
const TAB = Math.random().toString(36).slice(2, 8);
const records = new Map(); // id → record, as stored; a refused one is only here
const refused = new Set(); // ids the device's storage did not take
const live = new Map();    // box → { id, text, peak, gone, cut }: the record this tab is typing in
const saving = new Map();  // id → since when its save is on its way
let blocked = false, made = 0, isOpen = false, seen = null, timer = 0;
let look = true; // the store may have changed since settle() last read it

const shell = () => window.AnnotateDocs && window.AnnotateDocs.typed;
const words = s => String(s || '').replace(/\r\n/g, '\n').trim();

// ── Storage ──
try {
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k.startsWith(PAGE)) take(k.slice(PAGE.length), localStorage.getItem(k));
  }
} catch { blocked = true; }
prune();
function take(id, json) {
  try { const r = JSON.parse(json); if (r && typeof r.text === 'string') records.set(id, r); } catch { /* not a record */ }
}
function write(r) {
  records.set(r.id, r);
  const put = x => { localStorage.setItem(PAGE + x.id, JSON.stringify(x)); refused.delete(x.id); };
  try { put(r); } catch {
    // Full: the sent ones make room first.
    for (const x of [...records.values()]) if (x.sent && x !== r) remove(x.id);
    try { put(r); } catch { refused.add(r.id); }
  }
  if (!refused.has(r.id)) { blocked = false; try { for (const id of refused) put(records.get(id)); } catch { /* still full */ } }
}
function remove(id) {
  records.delete(id);
  refused.delete(id);
  try { localStorage.removeItem(PAGE + id); } catch { /* refused */ }
}
// Sent ones stay a day; of the others the newest 200, and all of the last 7 days.
function prune() {
  const now = Date.now();
  const all = [...records.values()].sort((a, b) => b.at - a.at);
  all.filter(r => r.sent && now - r.sent > DAY).forEach(r => remove(r.id));
  all.filter(r => !r.sent).slice(200).filter(r => now - r.at > 7 * DAY).forEach(r => remove(r.id));
}
window.addEventListener('storage', e => {
  if (!e.key || !e.key.startsWith(PAGE)) return;
  const id = e.key.slice(PAGE.length);
  if (e.newValue) take(id, e.newValue); else records.delete(id);
  soon();
});

// ── Typing ──
function boxOf(ta) {
  const d = (ta && ta.dataset) || {};
  if (d.decisionSayTa) return { kind: 'say', card: d.decisionSayTa, label: 'Answer or note' };
  if (d.replyFor) return { kind: 'reply', card: d.replyFor, label: 'Reply' };
  if (d.noteEdit) return { kind: 'note', card: d.noteEdit, part: d.key, label: 'Note' };
  if (d.editFor) return { kind: 'edit', card: d.editFor, label: 'Comment' };
  if (ta.id === 'gf-ta' || ta.id === 'sum-gf-ta') return { kind: 'gf', label: 'General feedback' };
  if (ta.id === 'pop-ta') return { kind: 'pop', label: 'Comment' };
  if (ta.id === 'f-compose' || ta.id === 'f-reopen-ta') return { kind: ta.id, part: ta.getAttribute('aria-label'), label: ta.getAttribute('aria-label') };
  return null;
}
const keyOf = b => [b.kind, b.card || b.doc, b.part || ''].join('|');
// The same box, also on the question's copy in another version (it keeps its number).
const same = (a, b) => a.kind === b.kind && (a.part || '') === (b.part || '')
  && (a.card ? a.card === b.card || (!!a.n && a.n === b.n) : a.doc === b.doc);

let before = null; // the box as it was just before the key
function onBefore(e) { if (boxOf(e.target)) before = { ta: e.target, value: e.target.value }; }
function onInput(e) {
  const ta = e.target, box = boxOf(ta);
  if (!box) return;
  const was = before && before.ta === ta ? before.value : null;
  before = null;
  const s = shell(), now = Date.now(), v = ta.value;
  box.doc = (s && s.doc()) || 'review';
  const key = keyOf(box);
  const make = (text, more) => {
    const r = Object.assign({ id: TAB + '-' + (++made) + '-' + now.toString(36), text, start: now, at: now, tab: TAB }, box, more);
    if (box.card && s) r.n = s.number(box.card);
    if (box.kind === 'pop' && s) r.where = s.popAt();
    write(r);
    return r;
  };
  let c = live.get(key), r = c && records.get(c.id);
  // The page changed the box since the last key, or its text is on the server: that record stays as it is.
  if (c && (!r || r.saved || (was !== null && was !== c.text))) c = null;
  if (!c) {
    r = make(was || '', { base: was || undefined });
    c = { id: r.id, text: was || '', peak: was || '', gone: 0, cut: false };
    live.set(key, c);
  }
  // One key changes one stretch of the text: what it took out and what it put in.
  const a = c.text;
  let i = 0, j = 0;
  while (i < a.length && i < v.length && a[i] === v[i]) i++;
  while (j < a.length - i && j < v.length - i && a[a.length - 1 - j] === v[v.length - 1 - j]) j++;
  const out = a.length - i - j, added = v.length - i - j;
  const keepCut = text => { if (text.trim()) make(text, { cut: true, start: r.base ? 0 : r.start }); };
  if (added) {
    if (out > CUT) keepCut(a);
    Object.assign(c, { peak: v, gone: 0, cut: false });
  } else {
    c.gone += out;
    if (!c.cut && (c.gone > CUT || !v.trim())) { keepCut(c.peak); c.cut = true; }
  }
  c.text = v;
  if (v.trim()) write(Object.assign(r, { text: v, at: now }));
  else { remove(r.id); live.delete(key); }
  if (made % 20 === 0) prune();
  soon();
}
// Cancel is the reviewer's own: the text stays in the list, not on the card.
const CANCEL = { '[data-note-action="cancel"]': 'note', '[data-action="edit-cancel"]': 'edit', '#gf-cancel': 'gf', '#pop-cancel': 'pop', '#f-reopen-cancel': 'f-reopen-ta' };
function onClick(e) {
  const t = e.target && e.target.closest ? e.target : null;
  for (const sel of t ? Object.keys(CANCEL) : []) {
    const b = t.closest(sel);
    if (!b) continue;
    for (const r of [...records.values()]) {
      if (r.kind === CANCEL[sel] && !r.saved && !r.cut && (!b.dataset.id || r.card === b.dataset.id) && inBox(r, t.ownerDocument)) write(Object.assign(r, { cut: true }));
    }
    for (const [key, c] of live) if ((records.get(c.id) || {}).cut) live.delete(key);
  }
}
const heard = new WeakSet();
function listen(win) {
  try {
    if (!win || heard.has(win.document)) return;
    heard.add(win.document);
    win.addEventListener('beforeinput', onBefore, true);
    win.addEventListener('input', onInput, true);
    win.addEventListener('click', onClick, true);
    watch(win.document.documentElement);
  } catch { /* another origin */ }
}
const frame = () => { const f = document.getElementById('content-frame'); try { return f && f.contentDocument; } catch { return null; } };
document.addEventListener('load', e => { if (e.target && e.target.tagName === 'IFRAME') listen(e.target.contentWindow); }, true);

// ── What the server has ──
// The whole text is in an answer, note or comment of the reviewer's written since:
// alone, or as its own part of a longer one (a choice and a note, two answers joined).
const holds = (whole, text) => ('\n\n' + whole + '\n\n').includes('\n\n' + text + '\n\n');
// Its words are all in a box or a later text; a short one ("no") only as its own part, never inside "not now".
const within = (whole, text) => holds(words(whole), text) || (text.length > CUT && words(whole).includes(text));
// A text still being typed is looked at once the keys rest: on its way it can equal an earlier one.
const typing = r => r.tab === TAB && Date.now() - r.at < 2000 && [...live.values()].some(c => c.id === r.id);
function settle() {
  const s = shell(), open = [...records.values()].filter(r => !r.sent && words(r.text) && !typing(r));
  if (!s || !open.length) return;
  const cards = s.cards(new Set(open.map(r => r.card)), new Set(open.map(r => r.n).filter(Boolean)), Math.min(...open.map(r => r.start)));
  for (const r of open) {
    const text = words(r.text);
    let saved = false, sent = false, pending = false, at = null;
    for (const c of cards) {
      if (r.card ? c.id !== r.card && !(r.n && c.n === r.n) : !c.own) continue;
      for (const w of c.words) {
        if (!(Date.parse(w.ts) >= r.start - 120000) || !holds(words(w.text), text)) continue;
        if (w.pending) { pending = true; continue; }
        saved = true; sent = sent || w.sent; at = c;
      }
    }
    if (pending && !saved) { if (!saving.has(r.id)) saving.set(r.id, Date.now()); } else saving.delete(r.id);
    if (saved && (!r.saved || sent)) {
      if (!r.card && (r.kind === 'gf' || r.kind === 'pop')) r.n = r.n || at.n;
      write(Object.assign(r, { saved: r.saved || Date.now(), sent: sent ? Date.now() : undefined }));
    }
  }
}

// ── What is shown ──
const SEL = { say: id => `[data-decision-say-ta="${id}"]`, reply: id => `[data-reply-for="${id}"]`, edit: id => `[data-edit-for="${id}"]`,
  note: (id, part) => `[data-note-edit="${id}"][data-key="${part}"]`, gf: () => '#gf-ta, #sum-gf-ta', pop: () => '#pop-ta',
  'f-compose': (id, part) => `#f-compose[aria-label="${part}"]`, 'f-reopen-ta': (id, part) => `#f-reopen-ta[aria-label="${part}"]` };
const quote = x => String(x || '').replace(/(["\\])/g, '\\$1');
const ids = r => !r.card ? [''] : (shell() ? shell().ids(r) : [r.card]);
// The text is in its box in `root`; without a box there, in the draft the box will be filled from.
function inBox(r, root) {
  const text = words(r.text), all = ids(r).flatMap(id => [...root.querySelectorAll(SEL[r.kind](quote(id), quote(r.part)))]);
  if (all.some(b => within(b.value, text) && (r.kind !== 'pop' || b.closest('.vis')))) return true;
  if (all.length && r.tab === TAB) return false;
  return !!shell() && ids(r).some(id => shell().drafts(r, id).some(d => within(d, text)));
}
// The reviewer went on from it: a later record of the same box holds it, or started from it.
const wentOn = r => [...records.values()].some(o => o !== r && o.at >= r.at && o.start > r.start && same(o, r)
  && (within(o.text, words(r.text)) ||(o.base && words(o.base) === words(r.text))));
const onItsWay = r => saving.has(r.id) && Date.now() - saving.get(r.id) < SAVING;
const isLost = (r, root) => !r.saved && !r.cut && !!words(r.text) && !r.kind.startsWith('f-') && !onItsWay(r) && !inBox(r, root) && !wentOn(r);
const clock = ms => {
  const d = new Date(ms), t = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  return d.toDateString() === new Date().toDateString() ? t : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + ', ' + t;
};
function stateOf(r) {
  if (r.sent) return 'Sent';
  if (r.saved) return 'Saved';
  if (onItsWay(r)) return 'Saving…';
  if (r.kind.startsWith('f-')) return 'Not known if saved';
  if (r.cut) return 'Not saved, removed by you';
  return inBox(r, document) ? 'Not saved yet, still in its box' : 'Not saved';
}
function el(doc, tag, cls, text) {
  const n = doc.createElement(tag);
  if (cls) n.className = cls;
  if (text) n.textContent = text;
  return n;
}
function button(doc, cls, text, run) {
  const b = el(doc, 'button', cls, text);
  b.type = 'button';
  b.addEventListener('click', e => { e.stopPropagation(); run(b); });
  return b;
}
function putBack(r, inFrame) {
  if (shell()) shell().putBack(r, inFrame);
  soon();
}
// "You typed this at 05:46. Not saved." on the card, wherever the card is drawn.
function drawOnCards(doc, find, cls) {
  const want = new Map();
  for (const r of records.values()) {
    if (!r.card || !isLost(r, doc)) continue;
    const card = ids(r).map(id => find(doc, quote(id))).find(Boolean);
    if (card) want.set(r.id, { r, card });
  }
  doc.querySelectorAll('[data-typed-lost]').forEach(n => {
    const w = want.get(n.dataset.typedLost);
    if (w && n.parentNode === w.card && n.dataset.text === w.r.text) want.delete(w.r.id); else n.remove();
  });
  for (const { r, card } of want.values()) {
    const box = el(doc, 'div', cls.box);
    box.dataset.typedLost = r.id;
    box.dataset.text = r.text;
    box.append(el(doc, 'div', cls.say, `You typed this at ${clock(r.at)}. Not saved.`), el(doc, 'div', cls.words, r.text),
      button(doc, cls.btn, 'Put it back', () => putBack(r, doc !== document)));
    card.append(box);
  }
}
function drawList() {
  const host = document.getElementById('typed-here'), full = document.getElementById('typed-full');
  if (!host || !full) return;
  const bad = blocked || refused.size > 0;
  full.hidden = !bad;
  const rows = [...records.values()].filter(r => words(r.text) && (r.saved || !wentOn(r))).sort((a, b) => b.at - a.at);
  const lost = rows.filter(r => isLost(r, document)).length;
  const now = JSON.stringify([bad, isOpen, lost, rows.length, isOpen && rows.map(r => [r.id, r.text, r.n, stateOf(r), canPutBack(r)])]);
  if (host.dataset.drawn === now) return;
  host.dataset.drawn = now;
  host.hidden = !rows.length && !bad;
  const row = button(document, 'gf-row' + (lost ? ' has-text' : ''), 'Typed on this device', () => { isOpen = !isOpen; draw(); });
  row.setAttribute('aria-expanded', String(isOpen));
  row.append(el(document, 'span', 'typed-n', lost ? lost + ' not saved' : String(rows.length)));
  const list = el(document, 'div', 'typed-list');
  if (isOpen) for (const r of rows) {
    const it = el(document, 'div', 'typed-item');
    const foot = el(document, 'div', 'gf-ft');
    if (canPutBack(r)) foot.append(button(document, 'btn btn-ghost btn-xs', 'Put it back', () => putBack(r, false)));
    foot.append(button(document, 'btn btn-ghost btn-xs', 'Copy', b => copy(r.text).then(ok => { b.textContent = ok ? 'Copied' : 'Could not copy'; })));
    it.append(el(document, 'div', 'typed-say', [r.n ? '#' + r.n : '', r.label, clock(r.at), stateOf(r)].filter(Boolean).join(' · ')),
      el(document, 'div', 'typed-words', r.text), foot);
    list.append(it);
  }
  host.replaceChildren(...(bad ? [Object.assign(el(document, 'div', 'decision-feedback is-error', full.textContent.trim()), { role: 'alert' })] : []), row, ...(isOpen ? [list] : []));
}
const canPutBack = r => !r.saved && !onItsWay(r) && !inBox(r, document) && !!shell() && shell().canPutBack(r);
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* asks for https or a permission */ }
  const ta = document.body.appendChild(Object.assign(el(document, 'textarea'), { value: text }));
  ta.select();
  try { return document.execCommand('copy'); } finally { ta.remove(); }
}
function draw() {
  timer = 0;
  if (!records.size && !blocked && !refused.size && !document.querySelector('[data-typed-lost]')) { drawList(); return; }
  if (look) { look = false; settle(); }
  drawOnCards(document, (d, id) => d.querySelector(`#comment-list [data-comment-id="${id}"]`), { box: 'typed-lost', say: 'typed-say', words: 'typed-words', btn: 'btn btn-xs' });
  const doc = frame();
  if (doc) drawOnCards(doc, (d, id) => d.querySelector(`[data-strip-item="${id}"]`), { box: 'annotate-answer-note annotate-typed-lost', say: 'annotate-typed-say', words: 'annotate-answer-note-txt annotate-typed-words', btn: 'annotate-decision-btn annotate-note-add' });
  drawList();
}
function soon() { if (!timer) timer = setTimeout(draw, 150); }
// A redraw of the page's cards asks for a look; the timer sees a box changed by script, and a new store read.
function watch(root) {
  new root.ownerDocument.defaultView.MutationObserver(list => {
    if (records.size && list.some(m => ![...m.addedNodes, ...m.removedNodes].every(n => n.dataset && (n.dataset.typedLost || n.closest('#typed-here'))))) { look = true; soon(); }
  }).observe(root, { childList: true, subtree: true });
}
listen(window);
setInterval(() => {
  const f = document.getElementById('content-frame');
  if (f) listen(f.contentWindow);
  if (document.hidden || (!records.size && !blocked)) return;
  const s = shell(), store = s && s.store();
  const open = [...records.values()].filter(r => !r.saved && !r.cut);
  if (store !== seen || saving.size || open.some(r => r.tab === TAB && Date.now() - r.at < 5000)) { seen = store; look = true; }
  if (look || open.length) soon();
}, 1000);
document.addEventListener('DOMContentLoaded', soon);
})();
