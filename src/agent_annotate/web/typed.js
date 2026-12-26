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
const DAY = 864e5, CUT = 20;
const TAB = Math.random().toString(36).slice(2, 8);
const records = new Map(); // id → record, as stored; a refused one is only here
const proofs = new Map();  // id → what became of that text (tell)
const refused = new Set(); // ids the device's storage did not take
const live = new Map();    // box → { id, text, peak, gone, cut }: the record this tab is typing in
const saving = new Map();  // id → since when its save is on its way; the page asks until it is answered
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
  const of = id.replace(/~$/, '');
  try {
    const x = JSON.parse(json);
    if (id !== of) proofs.set(of, x); else if (x && typeof x.text === 'string') records.set(id, x);
  } catch { /* not a record */ }
  const r = records.get(of), p = proofs.get(of);
  if (r && p && p.at === r.at) Object.assign(r, { had: p.had, saved: p.saved, sent: p.sent, cut: p.cut });
}
// What became of a text, under a key of its own and only for that last key press (`at`): a tab that saves
// or sends never writes over words another tab has typed since. Refused by a full device: shown as not saved.
function tell(r, news) {
  Object.assign(r, news);
  const p = { at: r.at, had: r.had, saved: r.saved, sent: r.sent, cut: r.cut };
  proofs.set(r.id, p);
  try { localStorage.setItem(PAGE + r.id + '~', JSON.stringify(p)); } catch { /* full */ }
}
function store(r) {
  try { localStorage.setItem(PAGE + r.id, JSON.stringify(r)); refused.delete(r.id); return true; } catch { refused.add(r.id); return false; }
}
// Off the device, still known in this tab. False: it was not there, so it made no room.
function free(r) {
  try { if (localStorage.getItem(PAGE + r.id) === null) return false; localStorage.removeItem(PAGE + r.id); localStorage.removeItem(PAGE + r.id + '~'); return true; } catch { return false; }
}
const retry = () => { for (const id of [...refused]) if (!store(records.get(id))) return; };
// What the server has makes room first: the sent ones, then the saved ones, the oldest first.
const spare = not => [...records.values()].filter(x => x !== not && (x.sent || x.saved)).sort((a, b) => !a.sent - !b.sent || a.at - b.at);
function write(r) {
  records.set(r.id, r);
  if (store(r) || spare(r).some(x => free(x) && store(r))) { blocked = false; retry(); }
}
// The device refused the draft `key` of this text in `doc` (`again` writes it): records of words the server has make room.
// Of the unsaved ones only this tab's own record of this very text, which begins the new one and is written again.
function room(again, doc, key, text) {
  const done = () => { try { again(); return true; } catch { return false; } };
  if (spare().some(x => free(x) && done())) return;
  for (const { id } of live.values()) {
    const r = records.get(id);
    if (!r || 'annotate:drafts:' + location.pathname + ':' + r.doc !== doc || ({ say: 'say:' + r.card, reply: r.card, edit: 'edit:' + r.card, note: 'note:' + r.card + '|' + r.part }[r.kind] || r.kind) !== key) continue;
    try {
      const was = localStorage.getItem(PAGE + id);
      if (!was || !text.startsWith(JSON.parse(was).text)) continue;
      free(r);
      refused.add(id);
      if (!done()) localStorage.setItem(PAGE + id, was);
    } catch { /* blocked */ }
  }
  soon();
}
function remove(id) {
  records.delete(id);
  refused.delete(id);
  proofs.delete(id);
  try { localStorage.removeItem(PAGE + id); localStorage.removeItem(PAGE + id + '~'); } catch { /* refused */ }
}
// Sent ones stay a day; of the others the newest 200, and all of the last 7 days.
function prune() {
  const now = Date.now();
  for (const id of [...proofs.keys()]) if (!records.has(id)) remove(id);
  const all = [...records.values()].sort((a, b) => b.at - a.at);
  all.filter(r => r.sent && now - r.sent > DAY).forEach(r => remove(r.id));
  all.filter(r => !r.sent).slice(200).filter(r => now - r.at > 7 * DAY).forEach(r => remove(r.id));
}
window.addEventListener('storage', e => {
  if (!e.key || !e.key.startsWith(PAGE)) return;
  const id = e.key.slice(PAGE.length);
  if (e.newValue) take(id, e.newValue); else if (!id.endsWith('~')) { records.delete(id); refused.delete(id); }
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

// ── The id of a text ──
// The first key in an empty box makes an id, and the text keeps it in every tab whose box was filled with it. A save
// carries it with a mark of the very words, so the server knows a second try. An id stands for one state of the words
// only: typed on after a save was tried, the text has a new one. A box whose text has no known id saves without one.
const pins = new Map(); // box → { id, text, tried }: the text in it
// agent-annotate-0gxn: general feedback of a plan is known by its id. Equal words prove nothing: they may have been typed
// on two of its versions. So its id is noted for a reload, with the mark of its words: in sessionStorage the text in this
// tab's box, in localStorage the text of the stored draft, which all tabs share. Without a mark: the last one, which has left.
const ofPlan = key => key.startsWith('gf|plan:');
const NOTE = 'annotate:typed-box:' + location.pathname + ':';
function noted(where, key) { try { return JSON.parse(window[where].getItem(NOTE + key)) || {}; } catch { return {}; } }
function note(where, key, p) {
  try { window[where].removeItem(NOTE + key); if (p) window[where].setItem(NOTE + key, JSON.stringify({ id: p.id, mark: p.text && markOf(p.text) })); } catch { /* blocked or full: not known */ }
}
function pin(key, p, stored = true) {
  pins.set(key, p);
  if (!ofPlan(key)) return;
  note('sessionStorage', key, p);
  if (stored) note('localStorage', key, p);
}
function unpin(key) {
  const p = pins.get(key);
  pins.delete(key);
  if (!ofPlan(key)) return;
  note('sessionStorage', key);
  if (p && [p.id, p.from].includes(noted('localStorage', key).id)) note('localStorage', key, { id: p.id });
}
const newId = () => TAB + '-' + (++made) + '-' + Date.now().toString(36);
const idOf = r => r.typed || r.id;
// Without an id a save stands for such a text only when no other open one has the same words.
const byId = r => ofPlan(keyOf(r)) && !r.cut;
const twins = r => [...records.values()].filter(o => byId(o) && !o.saved && same(o, r) && words(o.text) === words(r.text) && idOf(o) !== idOf(r));
function isIt(r, typed) {
  if (!byId(r)) return true;
  const ids = (typed || []).filter(t => t.mark !== 'save');
  return ids.length ? ids.some(t => t.id === idOf(r)) : !twins(r).length;
}
const markOf = t => { let h = 0x811c9dc5; for (let i = 0; i < t.length; i++) h = Math.imul(h ^ t.charCodeAt(i), 0x01000193); return t.length + ':' + (h >>> 0).toString(36); };
// Which text a stored draft with these words is, now in `box`: the one this tab had there while that is open, else the one noted
// beside the draft, else (none is, or that one went) the only open text with these words. In every other case
// it is a text of its own, never one that was sent. Its id is worked out from what all tabs of this device read: the box, the
// words, the id noted last (`from`), and the texts typed there that these words are or were joined from; their ids are of
// this device only. So two tabs have one id without waiting for each other, and once it went, it is the one noted last:
// a later draft with the same words gets another.
// shortcut: sent texts are forgotten after a day (prune): a tab opened after that may work out another id for the same draft.
function draftOf(box, text) {
  const key = keyOf(box), mark = markOf(text), mine = noted('sessionStorage', key), its = noted('localStorage', key);
  const all = [...records.values()].filter(r => same(r, box) && words(r.text) && holds(text, words(r.text))), only = list => [...new Set(list.map(idOf))].sort();
  const open = only(all.filter(r => !r.saved && !r.cut && words(r.text) === text));
  if (mine.mark === mark && open.includes(mine.id)) return { id: mine.id };
  const went = all.some(r => r.saved && idOf(r) === its.id); // sent by a tab of an older release, which leaves the note as it is
  if (its.mark === mark && !went && open.every(id => id === its.id)) return { id: its.id };
  if ((its.mark !== mark || went) && open.length === 1) return { id: open[0] };
  return { id: 'draft-' + markOf(JSON.stringify([key, text, its.id, only(all)])).replace(':', '-'), from: its.id, own: true };
}
// The box a draft key names.
function boxFor({ key, doc }) {
  const [, kind, rest] = /^(say|edit|note):(.*)$/s.exec(key) || [null, /^(gf|pop)$/.test(key) ? key : 'reply', key], at = kind === 'note' ? rest.indexOf('|') : -1;
  return /^(gf|pop)$/.test(kind) ? { kind, doc } : { kind, card: at < 0 ? rest : rest.slice(0, at), part: at < 0 ? undefined : rest.slice(at + 1), doc };
}
// After a key: the box read `was` before it (null: not known) and reads `now`.
function typedOn(key, was, now) {
  const p = pins.get(key), from = words(was), text = words(now);
  if (!text) return unpin(key);
  const goesOn = p && from && p.text === from && (text === from || !(p.own || p.tried || [...records.values()].some(r => r.saved && idOf(r) === p.id)));
  pin(key, goesOn ? Object.assign(p, { text }) : { id: newId(), text });
  return pins.get(key).id;
}

let before = null; // the box as it was just before the key
function onBefore(e) { if (boxOf(e.target)) before = { ta: e.target, value: e.target.value }; }
function onInput(e) { // after the page's own handlers: the draft comes first, the record takes what room is left
  const ta = e.target, box = boxOf(ta);
  if (!box) return;
  const was = before && before.ta === ta ? before.value : null;
  before = null;
  const s = shell(), now = Date.now(), v = ta.value;
  box.doc = (s && s.doc()) || 'review';
  const key = keyOf(box);
  const make = (text, more) => {
    const r = Object.assign({ id: TAB + '-' + (++made) + '-' + now.toString(36), text, start: now, at: now, tab: TAB }, box, more);
    r.framed = ta.ownerDocument !== document;
    if (box.card && s) Object.assign(r, { n: s.number(box.card), q: s.question(box.card) });
    if (box.kind === 'pop' && s) r.where = s.popAt();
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
  const keepCut = text => { if (text.trim()) write(make(text, { cut: true, start: r.base ? 0 : r.start })); };
  if (added) {
    if (out > CUT) keepCut(a);
    Object.assign(c, { peak: v, gone: 0, cut: false });
  } else {
    c.gone += out;
    if (!c.cut && (c.gone > CUT || !v.trim())) { keepCut(c.peak); c.cut = true; }
  }
  c.text = v;
  const typed = typedOn(key, was, v);
  if (v.trim()) write(Object.assign(r, { text: v, typed, at: Math.max(now, r.at + 1), had: undefined })); // `at` names these very words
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
    boxes = new Map();
    drawn = new Map();
    for (const r of [...records.values()]) {
      const p = pins.get(keyOf(r)), other = byId(r) && (p ? p.id !== idOf(r) : twins(r).length > 0); // the same words typed on another version of the plan are not cancelled with it
      if (r.kind === CANCEL[sel] && !r.saved && !r.cut && (!b.dataset.id || r.card === b.dataset.id) && !other && inBox(r, t.ownerDocument)) tell(r, { cut: true });
    }
    for (const [key, c] of live) if ((records.get(c.id) || {}).cut) live.delete(key);
  }
}
// ── The box stays where it is on the screen ──
// Called before a read draws again in `root`; the function returned scrolls `scroller` by what the box moved meanwhile.
// The box: the one with the cursor, else the one typed in last, and only one in view. What he scrolls himself is not in
// the difference: before and after are measured in the same step.
function hold(root, scroller) {
  const doc = root.ownerDocument, all = () => [...root.querySelectorAll('textarea')].filter(boxOf), topOf = t => t.getBoundingClientRect().top;
  const view = scroller === doc.scrollingElement ? { top: 0, bottom: doc.defaultView.innerHeight } : scroller.getBoundingClientRect();
  const typedAt = t => Math.max(0, ...[...records.values()].filter(r => same(r, boxOf(t))).map(r => r.at));
  const seen = all().filter(t => (t === doc.activeElement || t.value.trim()) && t.getClientRects().length && topOf(t) < view.bottom && t.getBoundingClientRect().bottom > view.top);
  const box = seen.find(t => t === doc.activeElement) || seen.sort((a, b) => typedAt(b) - typedAt(a))[0];
  if (!box) return () => {};
  const top = topOf(box), was = boxOf(box);
  return () => {
    const now = box.isConnected ? box : all().find(t => same(boxOf(t), was));
    const by = now && now.getClientRects().length ? topOf(now) - top : 0;
    if (Math.abs(by) < 1) return 0;
    scroller.scrollBy({ top: by, behavior: 'instant' }); // never for nothing: it can stop a swipe that runs on
    return topOf(now) - top; // what is left, at the end of what can be scrolled
  };
}
// In the list, the Send window and the document. Around what comes by itself, never around what he pressed.
function holdAll() {
  const at = id => document.getElementById(id), view = frame();
  const held = [[at('comment-list'), at('drawer-body')], [at('sum-list'), at('sum-list')], [view?.body, view?.scrollingElement]]
    .map(([root, scroller]) => root && scroller && hold(root, scroller));
  return () => {
    const [, left] = held.map(release => release?.());
    if (Math.abs(left) >= 1) window.AA.send.takeUp(left);
  };
}
const heard = new WeakSet();
function listen(win) {
  try {
    if (!win || heard.has(win.document)) return;
    heard.add(win.document);
    win.addEventListener('beforeinput', onBefore, true);
    win.addEventListener('input', onInput);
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
// A text still being typed in its box is looked at once the keys rest: on its way it can equal an earlier one.
const typing = r => r.tab === TAB && Date.now() - r.at < 2000 && [...live.values()].some(c => c.id === r.id)
  && [document, frame()].some(d => d && inBox(r, d));
function settle() {
  const s = shell();
  if (!s) return;
  for (const r of [...records.values()]) {
    const text = words(r.text);
    if (r.sent || !text || typing(r)) continue;
    let saved = false, sent = false, pending = false;
    for (const w of s.words(r, r.tab === TAB && Date.now() - r.at < 60000)) {
      // Saved after its last key: an older "OK" never stands for a new one. A cut text may have been saved before the cut.
      const after = Date.parse(w.ts) - s.ahead() - (r.cut ? r.start : r.at); // the clocks agree within 3 s
      if (!(after >= -3000) || !holds(words(w.text), text) || !isIt(r, w.typed)) continue;
      if (w.pending) { pending = true; continue; }
      // Within those 3 s only words that came after its own save left (`had`: what the server had by then).
      if (!r.saved && after < 3000 && !(r.had && !r.had.includes(w.ts))) continue;
      saved = true; sent = sent || w.sent;
      if (!r.card) r.n = r.n || w.n;
    }
    if (pending && !saved) { if (!saving.has(r.id)) saving.set(r.id, Date.now()); } else saving.delete(r.id);
    if (saved && (!r.saved || sent)) tell(r, { saved: r.saved || Date.now(), sent: sent ? Date.now() : undefined });
  }
}

// ── What is shown ──
const ids = r => !r.card ? [r.kind + '|' + (r.part || '')] : (shell() ? shell().ids(r) : [r.card]);
// Every box of a document by its card, read in one go: the list can hold tens of thousands of cards.
let boxes = new Map();
function boxesIn(doc) {
  if (!boxes.has(doc)) {
    const at = new Map();
    for (const ta of doc.getElementsByTagName('textarea')) {
      const b = boxOf(ta);
      if (!b) continue;
      const k = b.card || b.kind + '|' + (b.part || '');
      if (at.has(k)) at.get(k).push(ta); else at.set(k, [ta]);
    }
    boxes.set(doc, at);
  }
  return boxes.get(doc);
}
const CARDS = { list: '#comment-list .citem[data-comment-id]', document: '[data-strip-item]' };
let drawn = new Map();
function cardsIn(doc) {
  if (!drawn.has(doc)) drawn.set(doc, new Map([...doc.querySelectorAll(doc === document ? CARDS.list : CARDS.document)].map(n => [n.dataset.commentId || n.dataset.stripItem, n])));
  return drawn.get(doc);
}
// The text is in a box of its card, in the list or in the document. In the one it was typed in, its own box must have it.
function inBox(r, doc) {
  const text = words(r.text), all = [document, frame()].filter(Boolean).flatMap(d => ids(r).flatMap(id => boxesIn(d).get(id) || []));
  const own = all.filter(b => boxOf(b).kind === r.kind), holding = all.filter(b => within(b.value, text) && (r.kind !== 'pop' || b.closest('.vis')));
  const here = b => b.ownerDocument === doc;
  if (holding.length) return !(r.tab === TAB && r.framed === (doc !== document) && own.some(here) && !holding.some(here));
  if (r.tab === TAB && (own.length || (r.card && ids(r).some(id => cardsIn(document).has(id))))) return false;
  // No box is drawn: in the draft the box will be filled from.
  return !!shell() && ids(r).some(id => shell().drafts(r, id).some(d => within(d, text)));
}
// The reviewer went on from it: a later record of the same box holds it, or started from it.
const wentOn = r => [...records.values()].some(o => o !== r && o.at >= r.at && o.start > r.start && same(o, r)
  && (within(o.text, words(r.text)) ||(o.base && words(o.base) === words(r.text))));
const onItsWay = r => saving.has(r.id) || !!shell() && shell().onWay(r);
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
  settle(); // a late save may have come in since the button was drawn
  r = records.get(r.id) || r;
  if (shell() && !r.saved && !onItsWay(r)) shell().putBack(r, inFrame);
  draw();
}
// "You typed this at 05:46. Not saved." on the card, wherever the card is drawn.
const put = new WeakMap(); // document → record id → what is drawn there
function drawOnCards(doc, cls) {
  const was = put.get(doc) || new Map(), now = new Map();
  const lost = [...records.values()].filter(r => r.card && isLost(r, doc));
  for (const r of lost) {
    const card = ids(r).map(id => cardsIn(doc).get(id)).find(Boolean);
    if (!card) continue;
    let box = was.get(r.id);
    const can = shell().canPutBack(r);
    if (!box || box.parentNode !== card || box.dataset.text !== r.text || box.dataset.can !== String(can)) {
      box = el(doc, 'div', cls.box);
      box.dataset.typedLost = r.id;
      box.dataset.text = r.text;
      box.dataset.can = can;
      box.append(el(doc, 'div', cls.say, `You typed this at ${clock(r.at)}. Not saved.`), el(doc, 'div', cls.words, r.text));
      if (can) box.append(button(doc, cls.btn, 'Put it back', () => putBack(r, doc !== document)));
      card.append(box);
    }
    now.set(r.id, box);
  }
  for (const box of was.values()) if (![...now.values()].includes(box)) box.remove();
  put.set(doc, now);
}
function drawList() {
  const host = document.getElementById('typed-here'), full = document.getElementById('typed-full');
  if (!host || !full) return;
  const bad = blocked || refused.size > 0;
  full.hidden = !bad;
  const hasRow = shell() ? shell().hasRow() : () => false;
  const rows = [...records.values()].filter(r => words(r.text) && (r.saved || (!wentOn(r) && !hasRow(r)))).sort((a, b) => b.at - a.at);
  // Drafts from before this list, in no box any more. Hidden when the server has these words on the card, or a row has them.
  const old = !shell() ? [] : shell().hidden().filter(d => !shell().words(d).some(w => holds(words(w.text), words(d.text)))
    && !rows.some(r => (r.card === d.card || (d.n && r.n === d.n)) && holds(words(r.text), words(d.text))));
  const lost = rows.filter(r => isLost(r, document)).length;
  const now = JSON.stringify([bad, isOpen, lost, rows.length, old, isOpen && rows.map(r => [r.id, r.text, r.n, stateOf(r), canPutBack(r), canShow(r)])]);
  if (host.dataset.drawn === now) return;
  host.dataset.drawn = now;
  host.hidden = !rows.length && !old.length && !bad;
  const row = button(document, 'gf-row' + (lost ? ' has-text' : ''), 'Typed on this device', () => { isOpen = !isOpen; draw(); });
  row.setAttribute('aria-expanded', String(isOpen));
  row.append(el(document, 'span', 'typed-n', lost ? lost + ' not saved' : String(rows.length + old.length)));
  const list = el(document, 'div', 'typed-list');
  if (isOpen) for (const r of rows) {
    const it = el(document, 'div', 'typed-item');
    const foot = el(document, 'div', 'gf-ft');
    if (canPutBack(r)) foot.append(button(document, 'btn btn-ghost btn-xs', 'Put it back', () => putBack(r, false)));
    else if (canShow(r)) foot.append(button(document, 'btn btn-ghost btn-xs', 'Show', () => show(r)));
    foot.append(copyButton(r.text));
    it.append(el(document, 'div', 'typed-say', [r.n ? '#' + r.n : '', r.label, clock(r.at), stateOf(r)].filter(Boolean).join(' · ')),
      el(document, 'div', 'typed-words', r.text), foot);
    list.append(it);
  }
  if (isOpen) for (const d of old) {
    const it = el(document, 'div', 'typed-item'), foot = el(document, 'div', 'gf-ft');
    foot.append(copyButton(d.text));
    it.append(el(document, 'div', 'typed-say', '#' + d.n + ' · typed earlier, not known whether it was sent'), el(document, 'div', 'typed-words', d.text), foot);
    list.append(it);
  }
  host.replaceChildren(...(bad ? [Object.assign(el(document, 'div', 'decision-feedback is-error', full.textContent.trim()), { role: 'alert' })] : []), row, ...(isOpen ? [list] : []));
}
// Below the general feedback of a plan, while it stands there: the same words went, and nothing proves they are these.
// Typed after that they are new. The box above it does not move.
function drawSentToo() {
  const doc = shell() && shell().doc() || '';
  for (const id of ['gf-ta', 'sum-gf-ta']) {
    const ta = document.getElementById(id), say = document.getElementById(id + '-say');
    if (!ta || !say) continue;
    const box = { kind: 'gf', doc }, all = !byId(box) || !words(ta.value) || shell().planTextWent() ? [] : [...records.values()].filter(r => byId(r) && same(r, box) && words(r.text) === words(ta.value));
    const typed = Math.max(0, ...all.filter(r => !r.saved).map(r => r.at));
    const gone = all.filter(r => r.sent && r.saved > typed).sort((a, b) => b.saved - a.saved)[0];
    const text = gone ? `The same words were sent at ${clock(gone.saved)}. These are still here because they may be another text.` : say.dataset.hint;
    if (say.textContent !== text) say.textContent = text;
  }
}
const canShow = r => isOpenText(r) && !!inList(r);
const canPutBack = r => !r.saved && !onItsWay(r) && !inBox(r, document) && !!shell() && shell().canPutBack(r);
const copyButton = text => button(document, 'btn btn-ghost btn-xs', 'Copy', b => copy(text).then(ok => { b.textContent = ok ? 'Copied' : 'Could not copy'; }));
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* asks for https or a permission */ }
  const ta = document.body.appendChild(Object.assign(el(document, 'textarea'), { value: text }));
  ta.select();
  try { return document.execCommand('copy'); } finally { ta.remove(); }
}
// ── After Refresh: the reviewer's text is out of view (agent-annotate-ky7t) ──
// The page never scrolls to it by itself. Once the new version stands, the line beside Send tells of the last text that is not
// sent, if every place that has it was off the screen for a second; Show brings it in the list. Not certain: nothing is said.
// Only a text that stood in a box of this tab at the press, and once for the same words: after that it is in the list below.
let away = null, stood = null; // { id, text, doc, since, say }; the last text in a box at the press
const TOLD = 'annotate:typed-told:' + location.pathname, told = new Set();
try { JSON.parse(sessionStorage.getItem(TOLD) || '[]').forEach(t => told.add(t)); } catch { /* blocked */ }
const textOf = r => r.id + ' ' + markOf(words(r.text));
const isOpenText = r => !!r && !r.saved && !r.cut && !!words(r.text) && !/^(f-|pop)/.test(r.kind) && !onItsWay(r) && !wentOn(r);
// Where this very text is: in a box or a row above the list that is known to hold it by its id (pins), or offered on its card.
// Equal words can be another text, and the number of its card can be another question's by now, where the offer is drawn too.
const cardAt = e => { const d = e?.closest('[data-comment-id], [data-strip-item]')?.dataset; return d ? d.commentId || d.stripItem : ''; };
const isOwn = (r, id) => id === r.card || shell().sameQuestion(id, r.card);
function placesOf(r) {
  if (r.doc !== shell().doc()) return [];
  const its = (box, value) => { const p = pins.get(keyOf({ doc: r.doc, ...box })); return !!p && p.id === idOf(r) && p.text === words(value) && p.text === words(r.text); };
  const rows = [...document.querySelectorAll('.kept-draft:has([data-kept-delete])')].filter(n => its(boxFor({ key: n.querySelector('[data-kept-delete]').dataset.keptDelete, doc: r.doc }), n.querySelector('p').textContent));
  return [document, frame()].filter(Boolean).flatMap(d => [...ids(r).flatMap(id => boxesIn(d).get(id) || []).filter(b => its(boxOf(b), b.value)).map(b => b.closest('#gf') || b),
    ...[...d.querySelectorAll(`[data-typed-lost="${r.id}"]`)].filter(e => isOwn(r, cardAt(e)))]).concat(rows);
}
const inList = r => placesOf(r).find(e => e.closest('#drawer-body'));
// true: on the screen; null: it should be, but something lies over it.
function onScreen(e) {
  const d = e.ownerDocument, f = d !== document && document.getElementById('content-frame').getBoundingClientRect(), at = e.getBoundingClientRect();
  const all = [at, { left: 0, top: 0, right: d.defaultView.innerWidth, bottom: d.defaultView.innerHeight }, e.closest('#drawer-body, #sum-list')?.getBoundingClientRect() || at];
  const edge = (side, pick) => pick(...all.map(r => r[side])), x = [edge('left', Math.max), edge('right', Math.min)], y = [edge('top', Math.max), edge('bottom', Math.min)];
  if (x[0] >= x[1] || y[0] >= y[1]) return false;
  const mx = (x[0] + x[1]) / 2, my = (y[0] + y[1]) / 2;
  return (e.contains(d.elementFromPoint(mx, my)) && (!f || document.elementFromPoint(f.left + mx, f.top + my)?.id === 'content-frame')) || null;
}
// The text of the press, if it is still that one, not sent, and its document is on the screen.
function stillIt(t) {
  const r = t && records.get(t.id);
  return isOpenText(r) && textOf(r) === t.text && shell().doc() === t.doc ? r : null;
}
function lookAway() {
  if (!away) return;
  const r = stillIt(away), said = away.say;
  if (!r) away = null;
  else if (shell().stands()) {
    const seen = placesOf(r).map(onScreen), at = inList(r);
    if (seen.includes(true) || (said ? !at : seen.includes(null))) away = null;
    else if (!at) away.since = 0; // its card is still being read
    else if (!said && Date.now() - (away.since = away.since || Date.now()) >= 1000) away.say = 'Your text is still here.'; // no number: another question can have it by now
  }
  if (said !== away?.say) window.AA.send.refresh();
}
function show(r) {
  away = null;
  settle(); // it may have been sent since the button was drawn
  boxes = new Map();
  const at = isOpenText(r) && inList(r);
  if (at) {
    const phone = shell().openList(cardAt(at), r.kind === 'gf');
    draw(); // the list was drawn again
    const to = inList(r);
    to?.scrollIntoView({ block: 'center', behavior: 'instant' });
    const box = to?.querySelector('textarea') || to; // the box or the words, never a button beside them: one of them deletes
    if (box && !box.matches('textarea')) box.tabIndex = -1;
    if (!phone) box?.focus({ preventScroll: true }); // on a phone the keyboard would cover it
  }
  window.AA.send.refresh();
}
let took = 0; // ms of the last draw: with a very long list the next one waits ten times that, 2 s at most
function draw() {
  clearTimeout(timer);
  timer = 0;
  const t = performance.now(), doc = frame();
  boxes = new Map();
  drawn = new Map();
  if (shell() && shell().store() !== seen) { seen = shell().store(); look = true; } // a save was confirmed since: first what the server has
  if (look) { look = false; settle(); }
  drawOnCards(document, { box: 'typed-lost', say: 'typed-say', words: 'typed-words', btn: 'btn btn-xs' });
  if (doc) drawOnCards(doc, { box: 'annotate-answer-note annotate-typed-lost', say: 'annotate-typed-say', words: 'annotate-answer-note-txt annotate-typed-words', btn: 'annotate-decision-btn annotate-note-add' });
  drawList();
  drawSentToo();
  if (shell()) lookAway();
  boxes = new Map();
  drawn = new Map();
  took = performance.now() - t;
}
function soon() { if (!timer) timer = setTimeout(() => { const held = holdAll(); draw(); held(); }, Math.min(2000, Math.max(150, took * 10))); }
// A redraw of the page's cards asks for a look; the timer sees a box changed by script, and a new store read.
function watch(root) {
  new root.ownerDocument.defaultView.MutationObserver(list => {
    if (records.size && list.some(m => ![...m.addedNodes, ...m.removedNodes].every(n => n.dataset && (n.dataset.typedLost || n.closest('#typed-here'))))) { look = true; soon(); }
  }).observe(root, { childList: true, subtree: true });
}
listen(window);
// For the page's own code: a text it takes out of a box itself is offered again, on its card and in the list.
window.AnnotateTyped = {
  sentToo: drawSentToo,
  // Refresh is pressed; its check can already take a box away.
  pressed() {
    boxes = new Map();
    stood = [...records.values()].filter(r => isOpenText(r) && placesOf(r).some(e => !e.dataset.typedLost && !e.matches('.kept-draft')))
      .sort((a, b) => b.at - a.at).map(r => ({ id: r.id, text: textOf(r), doc: r.doc }))[0];
    boxes = new Map();
  },
  // It opened a new version: that text is looked for.
  refreshed() { away = stillIt(stood) && !told.has(stood.text) ? { ...stood } : null; },
  // Asked only when the line can be shown, so from then on it counts as said.
  away() {
    if (!away?.say || !stillIt(away)) return '';
    if (!told.has(away.text)) {
      told.add(away.text);
      try { sessionStorage.setItem(TOLD, JSON.stringify([...told])); } catch { /* full */ }
    }
    return away.say;
  },
  showAway: () => show(stillIt(away)),
  room,
  hold,
  holdAll,
  // The page filled the box `key` with `text`: it goes on under its id. Who knows which text it is says so with `id` (one put
  // back, one of a refused save: `tried`); without it `text` is the stored draft, or several texts joined. The words alone
  // name the only record that has them; for a plan's general feedback, whose id can empty the box, see draftOf().
  shows({ key, doc, text, id, tried }) {
    const box = boxFor({ key, doc }), at = keyOf(box), of = words(text), was = pins.get(at);
    if (!of) return unpin(at);
    const found = id || ofPlan(at) ? [] : [...new Set([...records.values()].filter(r => !r.saved && !r.cut && same(r, box) && words(r.text) === of).map(idOf))];
    const it = id ? { id, tried } : ofPlan(at) ? draftOf(box, of) : { id: found.length === 1 && found[0] };
    if (!it.id) return unpin(at);
    const p = was && was.id === it.id && was.text === of ? was : { ...it, text: of };
    pin(at, p, !p.own && (!!id || noted('localStorage', at).mark !== markOf(of)));
  },
  // The id and mark of the words in this box, as a save would carry them; undefined when they are not known for certain.
  named({ key, doc, text }) {
    const p = pins.get(keyOf(boxFor({ key, doc })));
    return p && p.text === words(text) ? { id: p.id, mark: markOf(p.text) } : undefined;
  },
  // Whether the stored draft of this box is still wanted when one tab empties it: another open text there has the same words.
  shared: ({ key, doc, text }) => { const box = boxFor({ key, doc }), p = pins.get(keyOf(box)); return byId(box) && twins({ ...box, text, id: p && p.id }).length > 0; },
  // The id and mark a save of this box's text takes along, as [{ id, mark }].
  typed({ key, doc, text }) {
    const p = pins.get(keyOf(boxFor({ key, doc })));
    if (!p || p.text !== words(text)) return undefined;
    p.tried = true;
    return [{ id: p.id, mark: markOf(p.text) }];
  },
  // A save with this text leaves now; the function returned is called when the server has it.
  going({ kind, card, doc, text, typed = [] }) {
    if (!shell() || !words(text)) return () => {};
    const mine = [...records.values()].filter(r => !r.saved && (card ? !!r.card && ids(r).includes(card) : r.kind === kind && r.doc === doc) && holds(words(text), words(r.text)) && isIt(r, typed));
    for (const r of mine) tell(r, { had: shell().words(r).filter(w => !w.pending && holds(words(w.text), words(r.text))).map(w => w.ts) });
    const as = mine.map(r => r.at);
    return () => {
      for (const [key, p] of [...pins]) if (typed.some(t => t.id === p.id)) unpin(key); // its id is closed
      // The record as it is now: another tab may have replaced it, and newer words typed since are not saved.
      mine.map(r => records.get(r.id)).forEach((r, i) => { if (r && r.at === as[i]) tell(r, { saved: Date.now() }); });
      look = true;
      soon();
    };
  },
  // Whether this very text, as last typed in this box, is on the server. Without a record of it: not known, so no.
  posted({ key, card, doc, text }) {
    boxes = new Map();
    drawn = new Map();
    settle();
    const kind = key === 'gf' ? 'gf' : key.startsWith('say:') ? 'say' : key.startsWith('edit:') ? 'edit' : key.startsWith('note:') ? 'note' : 'reply';
    const last = [...records.values()].filter(r => r.kind === kind && (kind === 'gf' ? r.doc === doc : ids(r).includes(card)) && words(r.text) === words(text)).sort((a, b) => b.at - a.at)[0];
    return !!last && !!last.saved && !last.cut; // the newest one: deleted by hand in the other tab is not posted
  },
  // Whether a text typed on this card is kept here and not saved.
  unsaved: card => [...records.values()].some(r => r.card && !r.saved && !r.cut && !!words(r.text) && ids(r).includes(card) && !wentOn(r)),
};
setInterval(() => {
  const f = document.getElementById('content-frame');
  if (f) listen(f.contentWindow);
  if (refused.size) { retry(); if (!refused.size) soon(); } // room again
  if (document.hidden || (!records.size && !blocked)) return;
  const open = [...records.values()].filter(r => !r.saved && !r.cut);
  if (saving.size || open.some(r => r.tab === TAB && Date.now() - r.at < 5000)) look = true;
  if (look || open.length || (shell() && shell().store() !== seen)) soon();
}, 1000);
document.addEventListener('DOMContentLoaded', soon);
document.addEventListener('annotate:store', soon); // also with no record at all: old drafts
})();
