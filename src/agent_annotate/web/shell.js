// ── annotate universal shell — chrome logic ──────────────────────────
// This file drives the version-stable chrome: version rail, comment
// drawer, ball-in-court badges, author identity, general feedback.
// Cross-frame communication goes through postMessage pinned to this
// page's own origin (see the "Bridge" section).
// Identical behavior across every slug/project/version.
(function () {
'use strict';

// ── Base path + API helpers ───────────────────────────────────────
// The shell is served at <public_base_path>/ ; all API calls are relative
// to that same origin+prefix so this works both on localhost and behind
// the Cloudflare tunnel's /schema (or /prem-fin, etc.) prefix.
// One page per project: this shell serves every document tab of the
// project page — Review (the page's own versions) and Plans (the selected
// plan's revisions, plans/<id>/vN.html). Both share the page's one comment
// store; a comment belongs to a document by its category and `doc`. DOC is
// the document whose version state is loaded into the variables below;
// DOC_STATE keeps the other document's, and withDoc() swaps it in for a
// synchronous read (counts, Send summary). VIEW_DOC is the document on
// screen (null while Library or Findings is shown); rendering
// only ever happens for VIEW_DOC.
let DOCS = ['review'];
let DOC = 'review';
let VIEW_DOC = null;
let PLANS = [];       // [{id, title, current, history}] from ./api/categories
let PLAN_ID = null;   // the plan the Plans tab shows
function apiUrl(path) {
  return path; // relative fetch — browser resolves against current document URL
}
const BRIDGE_ORIGIN = (() => {
  const origin = window.location.origin;
  if (/^https?:\/\//.test(origin)) return origin;
  try {
    const parentOrigin = window.parent.location.origin;
    const inherited = parentOrigin === 'null' ? window.parent.origin : parentOrigin;
    return /^https?:\/\//.test(inherited) ? inherited : null;
  } catch { return null; }
})();
function postToFrame(data) {
  const frame = document.getElementById('content-frame');
  if (frame && frame.contentWindow && BRIDGE_ORIGIN) frame.contentWindow.postMessage(data, BRIDGE_ORIGIN);
}
// The document a comment belongs to: 'review', 'plans' (the plan on
// screen), or null for Library and Findings items.
function commentCategory(c) {
  if (c.category) return c.category;
  return String(c.anchor_id || '').startsWith('copy:') ? 'library' : 'review';
}
function docOf(c) {
  const cat = commentCategory(c);
  if (cat === 'review') return 'review';
  if (cat === 'plans' && PLAN_ID && c.doc === 'plan:' + PLAN_ID) return 'plans';
  return null;
}
// The same, whatever plan is selected, as the server names it (doc_of): 'review', 'plan:<id>'.
const placeOf = c => commentCategory(c) === 'plans' ? c.doc : commentCategory(c);

let STORE = { schema_version: 2, anchors: {}, archived: {} };
let META = { current: null, history: [], content_stamps: {} };
let SEEN = {}; // { version: {ts, whole_hash} }
let READ = {}; // { commentId: {ts, sig} } — this viewer's per-comment read state
let NUM_MAP = {}; // { commentId: n } — canonical item number shared by rail, body and pin
let CURRENT_VERSION = null;
let AUTHOR = null;
let IDENTITY = null;
let SESSION_MONITOR = { active: false, monitor_count: 0, delivery: 'queued' };
// Page-specific read-only and sharing capabilities.
let CAPS = null;
// Feedback prototype: the chip filters, "All versions" and "Unread first" are
// replaced by collapsible sections (B2) and the History tab (B3).
// SECTION_OPEN[key] overrides the default open state of a section.
let SECTION_OPEN = {};
const SECTION_DEFAULT_OPEN = { later: false, needs: true, ready: true, waiting: true, done: false, earlier: false, archived: false };
let activeTab = 'feedback';
const cardExpanded = {};   // C1: answered cards shown in full instead of one line
const earlierOpen = {};    // B3: "n earlier replies" expanded
let openMenuId = null;     // C3: the card whose ⋯ menu is open
let highlightedCommentId = null;

// ── Icons (Lucide, ISC License, (c) Lucide Icons and Contributors) ──
const ICONS = {
  pencil: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  chevDown: '<path d="m6 9 6 6 6-6"/>',
  chevRight: '<path d="m9 18 6-6-6-6"/>',
  chevUp: '<path d="m18 15-6-6-6 6"/>',
  locate: '<line x1="2" x2="5" y1="12" y2="12"/><line x1="19" x2="22" y1="12" y2="12"/><line x1="12" x2="12" y1="2" y2="5"/><line x1="12" x2="12" y1="19" y2="22"/><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="3"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
};
function ico(name) {
  return '<svg class="i" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICONS[name] || '') + '</svg>';
}

// ── Theme (X1/E4): stock daisyUI dark (default) and light ──
function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
}
function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  const content = document.getElementById('content-frame');
  try { if (content && content.contentDocument) content.contentDocument.documentElement.setAttribute('data-theme', t); } catch {}
  postToFrame({ type: 'annotate:theme', theme: t });
  document.dispatchEvent(new CustomEvent('annotate:theme', { detail: t }));
  const btn = document.getElementById('theme-toggle');
  if (btn) {
    const next = t === 'dark' ? 'light' : 'dark';
    btn.innerHTML = ico(t === 'dark' ? 'sun' : 'moon');
    btn.setAttribute('aria-label', 'Switch to ' + next + ' theme');
    btn.title = 'Switch to ' + next + ' theme';
  }
}
document.getElementById('content-frame').addEventListener('load', () => { applyTheme(currentTheme()); applyTextSize(TEXT_SIZE); });
try { const t = localStorage.getItem('annotate:theme'); if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t); } catch {}

// ── Text size (Chang, 2026-10-10): all text in the shell and the document
// scales with --aa-text (content.css, shell.css); layout and images keep
// their size. Steps as in Google Docs' zoom menu, saved per browser.
const TEXT_SIZES = [0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
let TEXT_SIZE = (() => {
  try { const s = parseFloat(localStorage.getItem('annotate:text-size')); return TEXT_SIZES.includes(s) ? s : 1; } catch { return 1; }
})();
function applyTextSize(s) {
  document.documentElement.style.setProperty('--aa-text', String(s));
  const content = document.getElementById('content-frame');
  try { if (content && content.contentDocument) content.contentDocument.documentElement.style.setProperty('--aa-text', String(s)); } catch {}
  postToFrame({ type: 'annotate:text-size', size: s });
  document.getElementById('text-size-val').textContent = Math.round(s * 100) + '%';
  document.getElementById('text-size-down').disabled = s <= TEXT_SIZES[0];
  document.getElementById('text-size-up').disabled = s >= TEXT_SIZES[TEXT_SIZES.length - 1];
  document.getElementById('text-size-reset').disabled = s === 1;
}
function setTextSize(s) {
  TEXT_SIZE = s;
  try { if (s === 1) localStorage.removeItem('annotate:text-size'); else localStorage.setItem('annotate:text-size', String(s)); } catch {}
  applyTextSize(s);
}
function stepTextSize(dir) {
  const i = TEXT_SIZES.indexOf(TEXT_SIZE);
  setTextSize(TEXT_SIZES[Math.max(0, Math.min(TEXT_SIZES.length - 1, i + dir))]);
}
(() => {
  const btn = document.getElementById('text-size-btn');
  const panel = document.getElementById('text-size-panel');
  const setOpen = (open) => { panel.hidden = !open; btn.setAttribute('aria-expanded', open ? 'true' : 'false'); };
  btn.addEventListener('click', (e) => { e.stopPropagation(); setOpen(panel.hidden); });
  document.addEventListener('click', (e) => { if (!panel.hidden && !e.target.closest('#text-size')) setOpen(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) { setOpen(false); btn.focus(); } });
  window.addEventListener('blur', () => setOpen(false)); // a click in the document frame
  document.getElementById('text-size-down').addEventListener('click', () => stepTextSize(-1));
  document.getElementById('text-size-up').addEventListener('click', () => stepTextSize(1));
  document.getElementById('text-size-reset').addEventListener('click', () => setTextSize(1));
  applyTextSize(TEXT_SIZE);
})();
// T11: unposted drafts survive re-renders, VERSION SWITCHES, and reloads.
// Keys: comment id for reply boxes, 'say:<id>' for a card's comment box,
// 'gf' for general feedback, 'pop' for the comment composer
// ({anchorId, anchorLabel, target, version, text}). Drafts are kept per page
// and document, since two documents can share a version name (Review v6,
// Plans v6). v9o: every keystroke is written at once (a reload, a restart or
// a closed tab right after typing kept nothing under the old 400 ms
// debounce), and a draft is cleared only when its post succeeds.
let DRAFTS = {};
// hnc: each drafts object keeps the key it was loaded from, so a plan switch
// or a withdrawn plan (PLAN_ID changes) never files it under another plan.
const DRAFTS_KEY = new WeakMap();
const DRAFTS_OF = new Map(); // key → the object loaded last: a save or Send that waits may hold an older one
const latestDrafts = drafts => DRAFTS_OF.get(DRAFTS_KEY.get(drafts)) || drafts;
// The drafts the boxes on screen were filled from, so what the reviewer types
// goes there even while another document is entered to load: the document's
// own boxes (general feedback, composer) and the cards drawn in the rail.
let VIEW_DRAFTS = null, CARD_DRAFTS = null;
function draftsKey(doc) {
  return 'annotate:drafts:' + location.pathname + ':' + typedDoc(doc);
}
const typedDoc = doc => doc === 'plans' ? 'plan:' + PLAN_ID : doc;
function loadDrafts(doc) {
  const drafts = readDrafts(doc);
  DRAFTS_KEY.set(drafts, draftsKey(doc));
  DRAFTS_OF.set(draftsKey(doc), drafts);
  for (const [key, d] of Object.entries({ gf: '', ...drafts })) window.AnnotateTyped?.shows({ key, doc: typedDoc(doc), text: (d && d.text) || d });
  return drafts;
}
// #40118: the id of the text in a box (named by its draft key), for the save that leaves with it now. See typed.js.
const typedOf = (key, text) => window.AnnotateTyped?.typed({ key, doc: typedDoc(DOC), text });
function readDrafts(doc) {
  let drafts;
  try { drafts = JSON.parse(localStorage.getItem(draftsKey(doc)) || '{}') || {}; } catch { return {}; }
  // General feedback used to be kept per version ('gf:<version>'), so a new
  // version or a reload onto the latest showed an empty box.
  const old = Object.keys(drafts).filter(k => k.indexOf('gf:') === 0 || k.indexOf('sending:') === 0);
  for (const k of old) {
    if (k.indexOf('sending:') === 0) {
      // The page closed before a post's answer: its text goes back in its
      // box unless the server has it (the store is loaded first).
      const key = k.slice(8);
      if (!sentLanded(key, drafts[k])) drafts[key] = mergeDraft(drafts[key], drafts[k]);
    } else if (!drafts.gf && drafts[k]) drafts.gf = drafts[k];
    delete drafts[k];
  }
  if (old.length) try { localStorage.setItem(draftsKey(doc), JSON.stringify(drafts)); } catch {}
  return drafts;
}
// Two tabs on one page share the key: a write changes only its own entry in
// what is stored, so one tab never erases what the other typed.
let typedAt = -1000; // when a typed text last changed
function setDraft(key, value, drafts = DRAFTS) {
  if ((drafts[key] || '') === (value || '')) return;
  typedAt = performance.now();
  const mine = JSON.stringify(drafts[key]);
  if (value) drafts[key] = value;
  else delete drafts[key];
  try {
    const k = DRAFTS_KEY.get(drafts) || draftsKey(DOC), now = latestDrafts(drafts);
    if (!value && now !== drafts && JSON.stringify(now[key]) === mine) delete now[key]; // the plan was opened again since
    const stored = JSON.parse(localStorage.getItem(k) || '{}') || {};
    if (value) stored[key] = value; else if (JSON.stringify(stored[key]) === mine && !(key === 'gf' && window.AnnotateTyped?.shared({ key, doc: k.slice(draftsKey('').length), text: JSON.parse(mine) }))) delete stored[key]; // else another tab typed there since
    const put = () => localStorage.setItem(k, JSON.stringify(stored));
    try { put(); } catch { if (value) window.AnnotateTyped?.room(put, k, key, value.text || value); }
  } catch {}
}
// A draft the reviewer typed or cleared in a box on screen.
function typeDraft(key, value) {
  setDraft(key, value, typedDrafts(key));
}
function typedDrafts(key) {
  return ((key === 'gf' || key === 'pop' || key === 'sending:pop') ? VIEW_DRAFTS : CARD_DRAFTS) || DRAFTS;
}

// ── Compact layout detection ─────────────────────────────────────────
// Matches shell.css exactly. The rail sits inline beside the document from
// 1024px (Atlassian's aside; below that a 440px rail would leave the
// document under ~580px); narrower, it is a right-side overlay.
function isMobileLayout() {
  return window.matchMedia('(max-width: 1023px), (max-height: 480px)').matches;
}

// In the compact layout the rail is a right-side overlay (body.is-mobile-
// sheet-open, see shell.css) and, while open, a modal dialog (APG): focus
// moves in, Tab stays inside, Escape closes, focus returns to what opened
// it. This is the single place that flips it, so the edge strip, the
// rail's own close control, and any other callers stay in sync. Open-state
// and the drawer's own scroll position (renderDrawer) both survive the 8s
// poll's re-render because neither lives inside the re-rendered DOM.
let railOpener = null;
function setMobileSheetOpen(open) {
  const was = isMobileSheetOpen();
  document.body.classList.toggle('is-mobile-sheet-open', open);
  syncRailDialog();
  if (open && !was) {
    railOpener = document.activeElement;
    requestAnimationFrame(() => syncExcerptClamps(document.getElementById('comment-list')));
    if (!document.getElementById('drawer').contains(document.activeElement)) focusRailTab();
  } else if (!open && was) {
    const back = railOpener && railOpener.isConnected && railOpener.getClientRects().length ? railOpener : document.getElementById('drawer-strip');
    railOpener = null;
    if (document.getElementById('drawer').contains(document.activeElement) || document.activeElement === document.body) back.focus({ preventScroll: true });
  }
}
function isMobileSheetOpen() {
  return document.body.classList.contains('is-mobile-sheet-open');
}
function isRailModal() {
  return isMobileLayout() && isMobileSheetOpen();
}
// Inline the rail is a complementary landmark; open as the overlay it is a
// dialog that owns the phone Send bar (it stays in reach above the rail).
function syncRailDialog() {
  const drawer = document.getElementById('drawer');
  const modal = isRailModal();
  if (modal) {
    drawer.setAttribute('role', 'dialog');
    drawer.setAttribute('aria-modal', 'true');
    drawer.setAttribute('aria-labelledby', 'drawer-title');
    drawer.setAttribute('aria-owns', 'round-bar');
    drawer.removeAttribute('aria-label');
  } else {
    drawer.setAttribute('role', 'complementary');
    drawer.setAttribute('aria-label', 'Feedback');
    ['aria-modal', 'aria-labelledby', 'aria-owns'].forEach(a => drawer.removeAttribute(a));
  }
  const shown = isMobileLayout() ? modal : !isDrawerCollapsed();
  document.querySelectorAll('#rail-strip button, #drawer-collapse').forEach(b => b.setAttribute('aria-expanded', shown ? 'true' : 'false'));
}
function focusRailTab() {
  const tab = document.querySelector('#drawer-tabs [role="tab"][aria-selected="true"]');
  if (tab) tab.focus({ preventScroll: true });
}

// ── OAuth identity ─────────────────────────────────────────────────
function normalizeIdentity(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const nested = payload.identity || payload.user || {};
  const email = payload.email || nested.email || payload.author_email || null;
  const name = payload.name || payload.display_name || nested.name || nested.display_name || null;
  if (!email || email === 'anonymous') return null;
  const reviewerAuthors = Array.isArray(payload.reviewer_authors) ? payload.reviewer_authors.filter(v => typeof v === 'string') : [String(email).trim()];
  return { email: String(email).trim(), name: name ? String(name).trim() : null, reviewer_authors: reviewerAuthors };
}

function authorValue(identity) {
  if (!identity) return null;
  if (identity.email.startsWith('reviewer:')) return identity.name || 'Reviewer';
  return identity.name && identity.name !== identity.email
    ? `${identity.name} <${identity.email}>`
    : identity.email;
}

async function resolveIdentity() {
  try {
    const r = await fetch(apiUrl('./api/identity'), { cache: 'no-store' });
    if (r.ok) {
      const identity = normalizeIdentity(await r.json());
      if (identity) return identity;
    }
  } catch {}
  try {
    const r = await fetch(apiUrl('./api/seen'), { cache: 'no-store' });
    if (r.ok) {
      const j = await r.json();
      const identity = normalizeIdentity({ email: j.author });
      if (identity) return identity;
    }
  } catch {}
  return null;
}

function updateAuthorIndicator() {
  const ind = document.getElementById('author-ind');
  ind.textContent = IDENTITY
    ? '\u{1F464} ' + authorValue(IDENTITY)
    : '\u{1F512} Review access required';
  ind.title = IDENTITY ? 'Reviewer identity' : 'Open the private review link';
  // E1: the reviewer lives in the avatar menu; the button shows initials.
  const ini = document.getElementById('who-initials');
  if (ini) {
    const src = IDENTITY ? (IDENTITY.name || IDENTITY.email || '') : '';
    const words = src.replace(/[<(].*$/, '').trim().split(/\s+/).filter(Boolean);
    ini.textContent = words.length ? words.slice(0, 2).map(w => w[0].toUpperCase()).join('') : '?';
  }
}

function authorLabel(record) {
  if (!record) return 'anonymous';
  const id = record.author_email || record.author || '';
  if (id.startsWith('reviewer:')) return record.author_name || 'Reviewer';
  if (record.author_name && record.author_email && record.author_name !== record.author_email) {
    return `${record.author_name} <${record.author_email}>`;
  }
  return record.author_email || record.author || 'anonymous';
}

// Library and Findings name people the way final/ does: the reviewer's own
// records carry the reviewer's display name (as in the avatar menu), never a
// raw login; anyone else keeps their name, then their id.
function whoName(record) {
  if (!record) return 'anonymous';
  const id = String(record.author_email || record.author || record.by || '');
  const mine = IDENTITY && id && (IDENTITY.reviewer_authors || [IDENTITY.email]).includes(id);
  if (mine && IDENTITY.name) return IDENTITY.name;
  if (record.author_name && record.author_name !== id) return record.author_name;
  return authorLabel({ author: id, author_name: record.author_name });
}

// ── HTTP helpers ──────────────────────────────────────────────────
function authorQuery() {
  return AUTHOR ? ('?author=' + encodeURIComponent(AUTHOR)) : '';
}

// ── Polled reads (v9o) ──────────────────────────────────────────────
// Every read the 8 s poll repeats asks with the last answer's ETag, so an
// unchanged answer is a 304 with no body; without an ETag an identical body
// counts as unchanged too. `same` answers keep what the page already has and
// cost no parsing or rendering; `pollChanged` records whether any read in a
// poll brought something new (`quiet` reads handle their own changes).
const pollLast = {};
let pollAsked = 0;
let pollChanged = false;
// Posts not answered yet, each with how to put it on a fresh store (see
// "Optimistic posts").
const pendingEdits = new Map();
// uzd: reads the first screen needs, started together at load; the first read of each URL takes its answer.
const early = {};
function prefetch(url, read = () => pollJson(url)) { early[url] = read(); early[url].catch(() => {}); }
function takeEarly(url) { const p = early[url]; delete early[url]; return p; }
// uzd: a read shell.html started before the scripts ran; a refused or failed one is read again.
function headRead(url) {
  const reads = window.__aaReads, p = reads && reads[url];
  if (!p) return null;
  delete reads[url];
  return p.then(r => r?.ok ? r : null, () => null);
}
// uzd.10: a tab's poll asks /api/poll which of its last poll's reads changed, and makes only those.
// pollGate is set only while the poll starts its reads (see gated()): {etags, reads}.
let pollGate = null, pollReads = [], pollBatched = true;
function gated(gate, read) {
  pollGate = gate;
  try { return read(); } finally { pollGate = null; }
}
// The ETag each of the last poll's reads has now, or null to make them all (an older server: 404).
async function askPoll() {
  if (!pollBatched || !pollReads.length) return null;
  const mark = STORE.partial ? STORE.store_mark : LIVE?.store_mark;
  const got = await pollJson('./api/poll?' + pollReads.map(u => 'u=' + encodeURIComponent(u)).join('&'), true,
    mark ? { 'X-Annotate-Store-Mark': mark } : {}).catch(() => ({ ok: false }));
  if (!got.ok) { if (got.status === 404) pollBatched = false; return null; }
  return got.data && got.data.etags || null;
}
// ms the server's clock is ahead of this device's (an older server: its Date header, whole seconds). An answer takes time to
// arrive, so each one says too little: the largest of the last eight is the closest.
let serverAhead = 0, aheads = [];
async function pollJson(url, quiet, headers = {}, limit = 10000) {
  const gate = pollGate, key = url.split('?plans=')[0]; // the counts are one read, whichever plans are held (plansHeld)
  if (gate) {
    gate.reads.push(url);
    const was = pollLast[key];
    if (gate.etags && was?.etag && gate.etags[url] === was.etag) return { ok: true, same: true, data: was.data };
  }
  const asked = ++pollAsked;
  const last = pollLast[key];
  if (last?.etag) headers['If-None-Match'] = last.etag;
  // uzd: a page's first read revalidates the browser's copy (a 304 when the meta or categories are unchanged).
  const r = (!last && !Object.keys(headers).length && await headRead(url))
    || await fetch(apiUrl(url), { cache: last ? 'no-store' : 'no-cache', headers, signal: limit.aborted === undefined ? AbortSignal.timeout(limit) : limit });
  // Read the empty 304 body: an unread one ends as an aborted request.
  if (!r.ok && (r.status !== 304 || !last?.etag)) return { ok: false, status: r.status };
  const serverNow = Number(r.headers.get('X-Annotate-Now')) || Date.parse(r.headers.get('Date'));
  if (serverNow) serverAhead = Math.max(...(aheads = [serverNow - Date.now(), ...aheads].slice(0, 8)));
  const text = await r.text();
  const current = pollLast[key];
  if (current && asked < current.asked) return { ok: true, same: true, data: current.data };
  // A 304 validates the entry used by this request, even if the cache moved on.
  let answer = last;
  if (r.status !== 304) {
    const etag = r.headers.get('ETag');
    const data = current?.text === text ? current.data : JSON.parse(text);
    // Keep the raw text only when it serves as the validator.
    answer = { etag, text: etag ? null : text, data };
  }
  pollLast[key] = { ...answer, asked };
  const same = current?.data === answer.data;
  if (!quiet && !same) pollChanged = true;
  return { ok: true, same, data: answer.data };
}

// The page's one comment store, shared by every document and tab.
// `view=poll` (servers from v9o on) leaves out each comment's carry_history, which
// nothing in the browser shows (megabytes on long-lived pages); an older
// server ignores the query and sends the whole store, which works the same.
// STORE is what the page shows; LIVE is the store as the server last sent it, with this tab's own confirmed saves
// and Sends since. SERVED is LIVE without those: the very list its mark stands for, which `view=changed` goes on from.
// Polls read LIVE only (Chang, 2026-11-01: nothing changes under the reviewer).
let LIVE = null, SERVED = null;
let liveBaseMark = null;
// Store reads are numbered when asked; only the newest asked reaches LIVE. staleAfter: see readBack().
let storeAsked = 0, storeTaken = 0, staleAfter = 0;
// uzd: the page first reads `view=page`, what the latest version shows and a
// Send needs (FLD: 140 of 9,178 comments). Earlier feedback, Not in this
// Send, History, an older version or text typed on an old card read the
// whole store (`view=poll`) once, and the page keeps it from then on.
let STORE_VIEW = 'page';
// #40118: cards the short list left out that hold typed text here, or were settled elsewhere while open here (sentElsewhere).
// Each read names them (`also`), so they come with it; ALSO_READ: those a read that named them has answered, there or not.
const ALSO = new Set(), ALSO_READ = new Set();
// Cards shown here with something unsent, or still open, that the last read neither had nor named (`readNamed`): the next one does.
const WANTED = new Set();
const RESUMED = new Set(); // cards of saves this device still held after a load: they join the page when they are read
let readNamed = new Set();
let alsoFailed = false; // a read for them failed since the last one that answered
let linkWaits = null; // #40128: the id of a linked card that no read has brought yet
// `asked`: the poll's number, taken when it asked /api/poll, whose answer may stand for this read.
// `whole`: the first read of the whole list (wantFullStore). It may take a minute; polls, saves and a Send read the
// short list meanwhile. It lands unless something changed since it was asked (storeNew).
let storeNew = 0;
const holdBoxes = () => window.AnnotateTyped?.holdAll() || (() => {}); // see typed.js
async function pollStore(asked = ++storeAsked, whole = false) {
  // A tab that shows the whole list asks for what changed since the one it read last; without its mark, for all of it.
  const from = !whole && STORE_VIEW === 'poll' && !STORE.partial && SERVED && !SERVED.partial && SERVED.store_mark ? SERVED : null;
  const view = whole ? 'poll' : from ? 'changed' : STORE_VIEW;
  const baseMark = STORE.partial ? STORE.store_mark : null;
  const also = alsoNow(), names = [...goneText(), ...also];
  try {
    const got = await pollJson('./comments.json?view=' + view + (view === 'page' && names.length ? '&also=' + names.join(',') : ''), !!from,
      from || baseMark ? { 'X-Annotate-Store-Mark': from ? from.store_mark : baseMark } : {}, whole ? bigSignal() : view === 'page' ? 10000 : 60000);
    if (!got.ok) return readFailed(also);
    // The 8 s poll and a read after Save can overlap; an older read that
    // answers last would put the card back as it was before the save.
    if (asked < (whole ? storeNew : storeTaken)) return 'skipped'; // em5q: callers that need this read's data read again
    if (!whole && got.data?.partial && LIVE && !LIVE.partial) return 'skipped'; // the whole list landed since: never back to the short one
    let data = tidyList(got.data);
    if (data?.changed_from) {
      data = takeChanged(SERVED, data);
      if (!data) return SERVED === from ? pollStore(asked, true) : pollStore(); // it does not fit: all of it; another read landed first: what changed since that one
    }
    data = withHeld(data, also);
    // One short list is kept for its 304: each set of named cards is an address of its own.
    if (view === 'page') for (const url of Object.keys(pollLast)) if (url.includes('comments.json?view=page') && pollLast[url].data !== got.data) delete pollLast[url];
    storeTaken = Math.max(storeTaken, asked);
    readNamed = new Set(also);
    if (whole) STORE_VIEW = 'poll';
    liveBaseMark = baseMark;
    if (data !== LIVE) {
      LIVE = SERVED = data && data.schema_version === 2 ? data : { schema_version: 2, anchors: {}, archived: {} };
      storeNew = storeTaken;
      pollChanged = true;
    }
    if (staleAfter && asked > staleAfter) { staleAfter = 0; applyLive(); showStore(); } // see readBack()
    const lost = new Set(DOCS.flatMap(doc => withDoc(doc, lostDrafts)).map(([, id]) => id));
    const fresh = also.filter(id => (lost.has(id) || RESUMED.has(id)) && !ALSO_READ.has(id)); // cards typed text or a kept save was waiting for
    alsoFailed = false;
    also.forEach(id => ALSO_READ.add(id));
    const held = holdBoxes();
    if (fresh.length) adoptCards(fresh);
    const linked = linkWaits;
    if (ALSO_READ.has(linked) && !window.AA?.send?.locked()) {
      linkWaits = null;
      adoptCards([linked]);
      // Followed now, once: to the card, or without it to the version in the address.
      if (VIEW_DOC && cardLinkId() === linked) { takeCardLink(); window.AA.route(); }
    }
    const gone = sentElsewhere();
    // The open Send window lists what another tab saved, as it does when it opens (readUnsent).
    const more = window.AA?.send?.locked() ? [] : isRoundConfirmOpen() ? changedCards() : replacedElsewhere();
    if (more.length) adoptCards(more);
    const cleared = clearSentDrafts();
    if (fresh.length || cleared.includes('')) showStore(); // '': general feedback
    drawCards([...gone, ...more, ...cleared.filter(Boolean)]);
    if (isRoundConfirmOpen()) window.AA.send.refresh(); // at once, not with the next frame: this redraw is the read's
    else for (const at of [...OLD_LISTS.keys()]) if (at.startsWith('rest|')) OLD_LISTS.delete(at);
    trimOld();
    for (const list of OLD_LISTS.values()) if (list.kind === 'version' && list.failed && !olderServer) { list.failed = false; readOld(list, list.pages[0]); } // the line there that failed, once per poll
    held();
    return true;
  } catch { return readFailed(also); }
}
// An old card may hold text, a number or null where its replies or its answer should be. It is made whole here, where every list or saved card
// comes in, so no reader stops at it. An odd reply becomes an empty one: the others keep their places. A name or words that are no
// text become text, as the names of a Send's parts have them anyway.
function tidyList(got) {
  const row = x => !!x && typeof x === 'object' && !Array.isArray(x), rows = x => Array.isArray(x) ? x.every(row) ? x : x.map(r => row(r) ? r : {}) : [];
  const words = (x, ...fields) => fields.forEach(f => { if (x[f] && typeof x[f] !== 'string') x[f] = String(x[f]); });
  for (const area of ['anchors', 'archived']) for (const items of Object.values(got?.[area] || {})) for (const c of (Array.isArray(items) ? items : []).filter(row)) {
    if (c.replies) c.replies = rows(c.replies);
    if (c.reopened) c.reopened = rows(c.reopened);
    if (c.typed) c.typed = rows(c.typed);
    if (c.decision && !row(c.decision)) c.decision = null;
    words(c, 'author', 'edited_by');
    if (c.replies) c.replies.forEach(r => words(r, 'author', 'edited_by', 'text'));
    if (c.decision) words(c.decision, 'by', 'text');
  }
  return got;
}
// The whole list with what changed since (the server's _changed_since): each list it names is whole and in order;
// `order`: an area's anchors, when they differ. Null when it was not made for this list or leaves an anchor without cards.
function takeChanged(was, got) {
  if (got.store_mark === was.store_mark) return was;
  if (got.changed_from !== was.store_mark) return null;
  const out = Object.assign({}, got);
  for (const area of ['anchors', 'archived']) {
    const lists = Object.assign({}, was[area], got[area]), order = got.order[area];
    if (order && order.some(aid => !lists[aid])) return null;
    out[area] = order ? Object.fromEntries(order.map(aid => [aid, lists[aid]])) : lists;
  }
  delete out.changed_from;
  delete out.order;
  return out;
}
function readFailed(also) {
  if (!alsoFailed && also.some(stillLoading)) { alsoFailed = true; showStore(); }
  return false;
}
// The reviewer's own answer or note on this card has not been sent.
const unsentMine = c => isRoundPending(c) || (c.replies || []).some(r => goesNext(r) && isMine(r.author));
// x2s0: `discarded_at`: he discarded that answer. It and its message stay on the card and never go out.
const goesNext = r => r.sent_at === null && !r.discarded_at;
// What the reviewer has not sent on card `c`, each by the server's own identity: an answer (its _decision_key), a note,
// a reopened finding. Without any of them, the comment itself.
const answerKey = d => ['answer', d.id || '', d.by, d.ts, d.verdict].join('|');
const reopenKey = (c, r) => ['reopen', c.id, r.ts].join('|');
function unsentParts(c) {
  const out = (c.replies || []).filter(r => goesNext(r) && isMine(r.author)).map(noteKey);
  if (isRoundPending(c)) out.push(answerKey(c.decision));
  if (isReopenPending(c)) out.push(reopenKey(c, c.reopened.slice(-1)[0]));
  return out;
}
const commentPart = c => needsPush(c) ? ['comment|' + c.id] : [];
// #40118: what went out from another tab or computer: a card whose last Send on the server is newer than the one shown here
// (a question answered there is still open here), or what is shown as unsent here and is not waiting on the server any more.
// Such a card is shown as the server has it, with anything newer on it. Returns the ids of the cards to draw.
let sentSeen = null; // the read last looked through for them
const NEWS = new Set(); // cards that keep the question on screen while the server has another one there
function sentElsewhere() {
  if (!LIVE || LIVE === SHOWN || LIVE === sentSeen || pendingEdits.size) return [];
  if (!cardSaves.size) sentSeen = LIVE;
  const mine = c => { const parts = unsentParts(c); return parts.length ? parts : commentPart(c); };
  const live = new Map([LIVE.anchors, LIVE.archived].flatMap(area => Object.values(area || {}).flat()).map(c => [c.id, c]));
  // The short list has every open question of its version, so one that is gone from it was settled.
  const settled = LIVE.current_version === STORE.current_version;
  // Withdrawn by the agent on the version he reads. With a new version, or with anything of his on it, it waits for his Refresh.
  // `sentSeen`: one that waits is looked at again at the next poll, so it goes once an empty box is left.
  const pulled = (now, c) => settled && !!now && !!now.withdrawn && !c.withdrawn && (!inHisHands(c) || !!(sentSeen = null));
  const sent = c => { const now = live.get(c.id); return now ? (now.flagged_at !== c.flagged_at && since(now.flagged_at, c.flagged_at) > 0) || pulled(now, c) : settled && needsReviewer(c); };
  const here = flattenStore(false).filter(c => !c.pending && !cardSaves.has(c.id) && (sent(c) || mine(c).length));
  const ids = new Set(here.map(c => c.id));
  WANTED.forEach(id => ids.has(id) || WANTED.delete(id));
  if (!here.length) return [];
  const numbers = new Set(here.map(liveNumber).filter(Boolean));
  const waits = new Set([...live.values()].filter(c => ids.has(c.id) || numbers.has(liveNumber(c))).flatMap(c => [...unsentParts(c), ...commentPart(c)])), out = [], take = [];
  let ask = false;
  for (const c of here) {
    const gone = mine(c).filter(part => !waits.has(part));
    if (!gone.length && !sent(c)) continue;
    const now = live.get(c.id);
    // Replaced there by another unsent one: nothing went out, and nothing was discarded.
    if (now && !sent(c) && mine(now).length && !gone.some(part => sentParts(now).has(part) || droppedParts(now).has(part))) continue;
    if (now && now.version === c.version && (pulled(now, c) || questionKey(now) === questionKey(c))) {
      if (isUnresolvedDecision(c) && decisionAnswer(now)) ANSWERED.set(c.id, questionKey(c));
      take.push(c.id);
    }
    else if (now && !NEWS.has(c.id)) { markGone(storedComment(c.id), now, new Set(gone)); NEWS.add(c.id); out.push(c.id); }
    // The short list leaves out an older card with nothing unsent on it: the next read names it.
    else if (!now && LIVE.partial && !readNamed.has(c.id)) { ALSO.add(c.id); WANTED.add(c.id); ask = true; }
  }
  take.forEach(id => WANTED.delete(id));
  if (ask) pollStore();
  adoptCards(take);
  return [...take, ...out];
}
// Words of his on this card, typed anywhere on this page or saved and not sent, or a box of it in use, empty or not.
const inHisHands = c => unsentMine(c) || inUse(c);
const inUse = c => typingOn(c.id) || !!window.AnnotateTyped?.unsaved(c.id)
  || DOCS.some(doc => withDoc(doc, () => draftCardIds().includes(c.id)));
// Cards whose unsent answer or notes here are others on the server by now: shown as they are there, so card and Send window
// say the same. Not one with words, an open box, open choices or a save of this tab on it.
function replacedElsewhere() {
  const there = new Map(unsentThere().map(c => [c.id, c]));
  return !there.size ? [] : flattenStore(false).filter(c => {
    const now = there.get(c.id);
    return now && unsentMine(c) && !cardSaves.has(c.id) && !decisionChanging[c.id] && !DOC_CARD.changing[c.id] && now.version === c.version
      && questionKey(now) === questionKey(c) && partsOf(now) !== partsOf(c) && !inUse(c);
  }).map(c => c.id);
}
// The answers and notes on this card that the server has as sent.
const sentParts = c => new Set([...(c.replies || []).filter(r => r.sent_at).map(noteKey),
  ...[c.decision, ...(c.decision_history || [])].filter(d => d && !d.round_pending && !d.discarded).map(answerKey)]);
// Those he discarded, in any tab (a discarded reopen has no mark of its own: it only waits no more).
const droppedParts = c => new Set([...(c.replies || []).filter(r => r.discarded_at).map(noteKey),
  ...[c.decision, ...(c.decision_history || [])].filter(d => d && d.discarded_at).map(answerKey),
  ...(c.round_pending ? [] : c.reopened || []).map(r => reopenKey(c, r))]);
// Only what went out turns to sent; the rest of the card stays.
function markGone(c, now, gone) {
  const d = c.decision, sent = sentParts(now), went = part => gone.has(part) && sent.has(part);
  if (d && went(answerKey(d))) c.decision = Object.assign({}, d, { round_pending: undefined });
  c.replies = (c.replies || []).map(r => went(noteKey(r)) ? Object.assign({}, r, { sent_at: now.flagged_at }) : r);
  Object.assign(c, { flagged_for_session: now.flagged_for_session, flagged_at: now.flagged_at, edited_since: now.edited_since, delivery_id: now.delivery_id });
}
// Questions answered elsewhere while they were open here. Above words typed on one, a line says so; the box itself stays.
const ANSWERED = new Map(); // card id → that question
function answeredCard(id) {
  const c = ANSWERED.has(id) && findCommentById(id);
  return c && decisionAnswer(c) && questionKey(c) === ANSWERED.get(id) ? c : null;
}
const sayAnswered = root => root?.querySelectorAll('[data-decision-say-ta]').forEach(syncSayHint);
// The line follows the words: the very words that went out do not go again.
function syncAnswered(ta, c) {
  const at = ta.closest('.add-note, .annotate-add-note') || ta;
  let line = at.previousElementSibling?.matches('[data-answered-elsewhere]') ? at.previousElementSibling : null;
  if (!c || !ta.value.trim()) return line?.remove();
  if (!line) {
    line = ta.ownerDocument.createElement('div');
    line.dataset.answeredElsewhere = '';
    line.className = ta.ownerDocument === document ? 'decision-feedback' : 'annotate-typed-say';
    line.setAttribute('role', 'status');
    at.before(line);
  }
  const text = !sayIsNew(c) ? 'The same words were already sent from another tab or computer.'
    : 'This question was answered in another tab or on another computer. Your words here are kept and go as a note.';
  if (line.textContent !== text) line.textContent = text;
}
// These cards are drawn again, no other one. One he is typing in, or with an open editor, waits for a later read; its number is right at once.
const LATER = new Set();
function drawCards(ids) {
  ids.forEach(id => LATER.add(id));
  const now = [...LATER].filter(id => !typingOn(id));
  now.forEach(id => LATER.delete(id));
  if (LATER.size) for (const root of [document, frameDoc()].filter(Boolean)) {
    sayAnswered(root);
    recolourChips(root, [...LATER].map(id => '[data-num-for="' + cssEsc(id) + '"]').join());
  }
  if (!ids.length && !now.length) return;
  if (!VIEW_DOC) return showStore(); // Findings and the Library draw themselves on its signal
  withDoc(VIEW_DOC, () => withIdIndex(() => {
    const cards = now.map(findCommentById), here = cards.filter(c => c && docOf(c) === DOC);
    if (cards.includes(null)) renderDrawer(); // no card here: its text had a line above the list
    else if (here.length) drawInPlace(here.map(c => c.id));
    here.forEach(c => sendCommentCountsToFrame(c.anchor_id, c.id, false, true));
  }));
  document.dispatchEvent(new CustomEvent('annotate:store'));
  updateSendState();
}
// The first card in view stays where it is when one above it changes its height, also when it is drawn again itself.
// When it leaves its section, the next one in view that is not drawn again stays instead. Without `ids`: a draw of the whole list.
function drawInPlace(ids) {
  const body = document.getElementById('drawer-body'), top = body.getBoundingClientRect().top;
  const place = el => ({ id: el.dataset.commentId, top: el.getBoundingClientRect().top, section: el.closest('[data-section]')?.dataset.section });
  const inView = [...body.querySelectorAll('[data-comment-id]')].filter(el => el.getBoundingClientRect().bottom > top);
  const held = [...inView.slice(0, 1), ...inView.filter(el => !ids?.includes(el.dataset.commentId))].map(place);
  renderDrawer(ids);
  for (const was of held) {
    const el = body.querySelector('[data-comment-id="' + cssEsc(was.id) + '"]'), now = el && place(el);
    if (!now || now.section !== was.section) continue;
    if (Math.abs(now.top - was.top) >= 1) body.scrollBy({ top: now.top - was.top, behavior: 'instant' });
    return;
  }
}
function typingOn(id) {
  if (editorOn(editingNote, id) || editorOn(DOC_CARD.editing, id) || editingComment[id]) return true;
  const at = document.activeElement, box = at && at.id === 'content-frame' ? frameDoc()?.activeElement : at;
  return !!box && box.matches('textarea') && !!box.closest(`[data-comment-id="${cssEsc(id)}"], [data-strip-item="${cssEsc(id)}"], [data-sum-id="${cssEsc(id)}"]`);
}
// A publication moves an unsent answer to the question's new copy, which has the same number: that is not a Send.
const liveNumber = c => c.number || (LIVE.numbers || {})[c.id];
// Typed text whose card is not in the list: [draft key, card id, text]. Never hidden, never counted as sent.
function lostDrafts() {
  const lost = new Set(draftCardIds());
  if (!lost.size) return [];
  for (const area of [STORE.anchors, STORE.archived]) for (const items of Object.values(area || {})) for (const c of items) lost.delete(c.id);
  return Object.keys(DRAFTS).map(k => [k, draftCard(k), String(DRAFTS[k] || '').trim()]).filter(([, id, text]) => id && text && lost.has(id));
}
// agent-annotate-0bqr: the list of plans, or the plan, could not be read when the page opened. General feedback on a plan without
// its version is not in Send. A later check loads the plan if it has kept words, as the start does.
let opened = false, lateAt = 0, lateWait = 5000;
const noPlanList = () => opened && !CATEGORIES;
const planIsLate = () => opened && !pageReadOnly() && DOCS.includes('plans') && withDoc('plans', () => !CURRENT_VERSION && Object.values(DRAFTS).some(Boolean));
async function readLatePlan() {
  const url = './api/plans/' + encodeURIComponent(PLAN_ID), named = () => PLAN_ID + '|' + PLANS.find(p => p.id === PLAN_ID)?.current, asked = named();
  lateAt = Infinity; // one at a time, also when Refresh is pressed
  const got = await pollJson(url).catch(() => ({ ok: false })); // a visit meanwhile makes its own
  // Not in the middle of a Send or of a visit that still reads: until that visit has its version, the frame shows another document.
  let turn;
  do { turn = docQueue; await turn; await visitRead; } while (visitRead || turn !== docQueue);
  const same = named() === asked; // else another plan is open, or the list names a newer version: a plan loaded in time would have followed it
  if (same && got.ok && planIsLate()) { // not when his visit has loaded it
    withDoc('plans', () => {
      takePlan(got.data);
      firstVersion();
      if (VIEW_DOC === 'plans') notHisAct(() => { loadIframe(CURRENT_VERSION); renderAll(); }); // his visit could not read it: the frame is empty
    });
    askHistory(); // some states there belong to the version that is known now
    wantDraftCards();
  }
  // One that stays broken is asked for once a minute in the end; one that only came too late, with the next check.
  const late = planIsLate();
  lateAt = late && same ? Date.now() + lateWait : 0;
  lateWait = late ? same ? Math.min(60000, lateWait * 2) : lateWait : 5000;
  if (!late) window.AA.changed();
}
// Words typed on a plan that is not open: they stay in this browser until he opens it, and the Send window says so.
// `late`: those of a plan that could not be read yet. Words on its cards are counted without it.
function awayDrafts() {
  const at = draftsKey('plan:'), late = planIsLate() && draftsKey('plans'), open = late ? '' : draftsKey('plans'), noList = noPlanList();
  let keys = [];
  try { keys = Object.keys(localStorage); } catch {} // blocked: nothing is kept there
  return pageReadOnly() ? [] : keys.filter(k => k.startsWith(at) && k !== open).flatMap(k => {
    const id = k.slice(at.length), plan = PLANS.find(p => p.id === id);
    const why = noList ? 'Typed on a plan. The list of plans could not be loaded yet; your words are kept.'
      : k === late ? 'Typed on the plan “' + (plan.title || id) + '”, which could not be loaded yet. Your words are kept; they come as soon as it loads.'
      : plan ? 'Typed on the plan “' + (plan.title || id) + '”. Open that plan to send it.' : 'Typed on a plan that is no longer on this page.';
    return Object.entries(readDrafts('plan:' + id)).map(([key, d]) => [key, String((d && d.text) || d || '').trim()])
      .filter(([key, text]) => text && (k !== late || key === 'gf') && !(key.startsWith('say:') && String(findCommentById(key.slice(4))?.decision?.text || '').trim() === text)).map(([, text]) => ({ text, why, late: noList || k === late }));
  });
}
const lateWords = () => (noPlanList() || planIsLate()) && awayDrafts().some(d => d.late);
// Texts another tab on this page cleared, by document and draft key: sent there, or deleted by hand.
const CLEARED = new Map();
// agent-annotate-0gxn: general feedback of a plan leaves its box here when the server has this very text, by its id, whichever
// tab sent it. Not while the cursor is in the box: when he has left it (wireGeneralFeedback).
function clearSentPlan() {
  return DOCS.includes('plans') && withDoc('plans', () => {
    const text = DRAFTS.gf;
    if (!planTextWent()) return false;
    const at = VIEW_DOC === 'plans' ? boxesOf('gf') : [];
    if (document.hasFocus() && at.includes(document.activeElement)) return false;
    setDraft('gf', '');
    window.AnnotateTyped.shows({ key: 'gf', doc: typedDoc('plans'), text: '' });
    at.forEach(ta => { if (ta.value === text) ta.value = ''; });
    return true;
  });
}
const planText = () => DRAFTS.gf ? window.AnnotateTyped?.named({ key: 'gf', doc: typedDoc('plans'), text: DRAFTS.gf }) : undefined;
const planTextWent = () => { const it = planText(); return !!it && liveTexts().typed.has(it.id + '|' + it.mark); };
// Its stored copy is gone: another tab took it out. The read names it, for the short list leaves out what went from an older version.
function goneText() {
  const it = DOCS.includes('plans') && withDoc('plans', planText);
  try { return it && !(JSON.parse(localStorage.getItem(draftsKey('plans')) || '{}') || {}).gf ? ['t:' + it.id] : []; } catch { return []; }
}
// Such a text goes here too once the server's list shows it, and only while this tab holds exactly that text.
function clearSentDrafts() {
  const hit = clearSentPlan() ? [''] : []; // their cards, '' for general feedback
  for (const [at, { doc, key, text }] of [...CLEARED]) withDoc(doc, () => {
    if ((DRAFTS[key] || '') !== text) { CLEARED.delete(at); return; }
    const id = draftCard(key);
    if (!window.AnnotateTyped?.posted({ key, card: id, doc, text })) return;
    CLEARED.delete(at);
    delete DRAFTS[key];
    window.AnnotateTyped.shows({ key, doc: typedDoc(doc), text: '' });
    hit.push(id);
    if (key === 'gf' && doc !== VIEW_DOC) return; // the box on screen is another document's
    boxesOf(key).forEach(ta => { if (ta.value === text) ta.value = ''; });
  });
  return hit;
}
function boxesOf(key) {
  const box = key === 'gf' ? '#gf-ta, #sum-gf-ta' : key.startsWith('say:') ? '[data-decision-say-ta="' + cssEsc(key.slice(4)) + '"]' : '[data-reply-for="' + cssEsc(key) + '"]';
  return [document, frameDoc()].flatMap(root => root ? [...root.querySelectorAll(box)] : []);
}
// The server's limit is 200: cards with typed text come first, then the wanted ones (at least 50 of them have a place in each
// read, so all get their turn), then those no read has named yet, then those near the screen.
function alsoNow() {
  const all = [...new Set([...ALSO, ...OLD_HELD])];
  if (all.length <= 200) return all.sort();
  const typed = new Set(DOCS.flatMap(doc => withDoc(doc, draftCardIds)));
  const saving = [...cardSaves.keys()].filter(id => ALSO.has(id) || OLD_HELD.has(id));
  const first = new Set([linkWaits, ...saving, ...WANTED].filter(Boolean).slice(0, Math.max(50, 200 - typed.size))); // linkWaits: the card of a link
  const rank = id => first.has(id) ? -1 : typed.has(id) ? 0 : !ALSO.has(id) ? 3 : ALSO_READ.has(id) ? 2 : 1;
  return all.sort((a, b) => rank(a) - rank(b) || (a < b ? -1 : 1)).slice(0, 200);
}
const overLimit = id => !!STORE.partial && ALSO.size > 200 && !ALSO_READ.has(id) && !alsoNow().includes(id);
const stillLoading = id => !!STORE.partial && !ALSO_READ.has(id) && !overLimit(id);
const keptWhy = id => overLimit(id) ? 'More than 200 older cards have text; this one is not loaded. Kept on this device, not sent.' : stillLoading(id) ? (alsoFailed ? 'Its card is not loaded yet.' : 'Loading its card…') : 'Its card is no longer on this page.';
// Ask for their cards by id. A read that fails is asked again by the page's next poll.
function wantDraftCards() {
  if (!STORE.partial) return;
  const ids = DOCS.flatMap(doc => withDoc(doc, lostDrafts)).map(([, id]) => id).filter(id => !ALSO.has(id));
  ids.forEach(id => ALSO.add(id));
  if (ids.length) pollStore();
}
// These cards as LIVE has them join the page; every other card stays as shown.
function adoptCards(ids) {
  if (!LIVE || LIVE === SHOWN) return;
  const have = new Set(ids);
  const now = Object.values(LIVE.anchors || {}).concat(Object.values(LIVE.archived || {})).flat().filter(c => have.has(c.id));
  if (STORE.partial && LIVE.numbers) STORE.numbers = Object.assign({}, STORE.numbers, Object.fromEntries(now.filter(c => LIVE.numbers[c.id]).map(c => [c.id, LIVE.numbers[c.id]])));
  if (!now.length) return;
  if (STORE.partial && LIVE.partial && LIVE.current_version === STORE.current_version) STORE.omitted = LIVE.omitted; // without them
  takeLive(now.map(c => c.id));
}
// em5q C2: STORE has its own cards and notes lists, so a pending edit never changes a read
// (pollJson keeps it for its 304). `SHOWN`: the read STORE was last made from.
let SHOWN = null;
const ownCard = c => Object.assign({}, c, c.replies && { replies: c.replies.map(r => Object.assign({}, r)) });
function applyLive() {
  if (!LIVE || LIVE === SHOWN) return;
  waiting = null;
  NEWS.clear();
  STORE = mapCards(LIVE, ownCard);
  SHOWN = LIVE;
  heldPages();
  // Posts still on their way stay on screen (v9o).
  for (const apply of pendingEdits.values()) apply();
  computeNumbers();
}
// The pages are read again when they are near the screen. Until then each shows those of its cards that are still here.
function heldPages() {
  if (!OLD_LISTS.size) return;
  for (const list of OLD_LISTS.values()) for (const p of list.pages) {
    if (!STORE.partial) p.held = true;
    p.old = true;
  }
  if (!STORE.partial) OLD_HELD.clear();
}
// Read the store and show all of it: on load, refresh, Send and a version switch.
async function loadStore() {
  const ok = await pollStore();
  if (ok) applyLive();
  return ok;
}
// After the reviewer's own action on a card: that card as the server has it
// now; every other card stays as shown.
const adoptLive = id => takeLive([id]);
// One pass over each list and one numbering, however many cards (FLD: 26,000 in the list).
function takeLive(ids) {
  if (!LIVE || LIVE === SHOWN) return;
  waiting = null;
  const want = new Set(ids);
  const places = store => {
    const at = new Map();
    for (const area of ['anchors', 'archived']) for (const [aid, items] of Object.entries(store[area] || {})) for (const c of items) {
      if (want.has(c.id) && !at.has(c.id)) at.set(c.id, { area, aid, c });
    }
    return at;
  };
  const shown = places(STORE), live = places(LIVE);
  for (const id of want) {
    const was = shown.get(id), now = live.get(id), c = now && ownCard(now.c);
    const list = was && STORE[was.area][was.aid], i = was ? list.indexOf(was.c) : -1;
    if (was && now && was.area === now.area && was.aid === now.aid) { list[i] = c; continue; }
    if (was) {
      list.splice(i, 1);
      if (!list.length) delete STORE[was.area][was.aid];
    }
    if (now) ((STORE[now.area] = STORE[now.area] || {})[now.aid] = STORE[now.area][now.aid] || []).push(c);
  }
  for (const apply of pendingEdits.values()) apply();
  computeNumbers();
}
// The whole store, read once when something needs it (see STORE_VIEW). It
// joins the page as shown when we can compare the two snapshots.
// It gives way to a save and to a Send: one that runs is dropped, and it is asked again when they are done.
let bigRead = null, sendingNow = null;
function giveWay() {
  if (bigRead) { bigRead.dropped = true; bigRead.abort(); }
  holdTimer = holdTimer || setTimeout(holdPictures, 1000);
  clearTimeout(freeTimer);
  freeTimer = setTimeout(freePictures, 60000);
}
// #40128: on a slow line the saves and the Send waited behind the document's pictures, 26 seconds of 29. When one takes
// over a second, pictures out of view (or folded away) that are not there yet wait, a clear one in the very room
// they have, until no save or Send does; 60 seconds after the last one began at the latest. One in view is never broken off;
// one he presses is asked for at once. A blank `srcset` holds it back: `src` stays its own address for whoever reads it.
// shortcut: a document opened meanwhile asks for its pictures as ever, until the next save.
let holdTimer = 0, freeTimer = 0;
const heldPictures = new Map(), pressedPictures = new WeakSet(); // held: picture -> its style
function holdPictures() {
  holdTimer = 0;
  const doc = frameDoc(), win = doc && doc.defaultView;
  if (!win) return;
  const away = [...doc.querySelectorAll('img[loading="lazy"][src][width][height]:not([srcset])')].filter(img => {
    if (img.complete || pressedPictures.has(img)) return false;
    const at = img.getBoundingClientRect();
    return at.bottom <= 0 || at.top >= win.innerHeight;
  }).map(img => { const { width, height } = win.getComputedStyle(img); return [img, { width, height }]; });
  for (const [img, room] of away) {
    heldPictures.set(img, img.style.cssText);
    Object.assign(img.style, room); // an upright one has no height before it is there: its own size would push the page down
    img.srcset = 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${+img.getAttribute('width')}" height="${+img.getAttribute('height')}"/>`);
  }
  // The same listener again is no second one. The browser's own menu, a copy and a print take what is shown.
  for (const type of ['click', 'contextmenu']) win.addEventListener(type, pressPicture, true);
  for (const type of ['copy', 'beforeprint']) win.addEventListener(type, freePictures, true);
}
function pressPicture(e) {
  const img = e.target.closest?.('.aa-img-bar')?.previousElementSibling || e.target;
  pressedPictures.add(img);
  freePicture(img);
}
function freePicture(img) {
  if (!heldPictures.has(img)) return;
  img.style.cssText = heldPictures.get(img);
  heldPictures.delete(img);
  img.removeAttribute('srcset');
}
function freePictures() {
  clearTimeout(holdTimer);
  clearTimeout(freeTimer);
  holdTimer = 0;
  [...heldPictures.keys()].forEach(freePicture);
}
const picturesMayGo = () => { if (!pendingPosts && !sendingNow) freePictures(); };
function bigSignal() {
  const read = bigRead = new AbortController();
  setTimeout(() => read.abort(), 60000); // FLD: 12 s on a good line
  return read.signal;
}
let fullStore = null;
let fullFails = 0, fullAfter = 0; // #40118: a failed read of the whole list waits 15 s, then 30, then 60
function wantFullStore(startup = false) {
  if (!STORE.partial) return Promise.resolve(true);
  if (fullStore) return fullStore;
  if (Date.now() < fullAfter) return Promise.resolve(false);
  // A save confirmed while the read was out skips it (keepConfirmed): read again, for whatever asked, 3 tries in all.
  const read = async (tries = 3) => {
    while (pendingPosts || sendingNow) await new Promise(go => setTimeout(go, 500));
    const ok = await pollStore(undefined, true), dropped = bigRead && bigRead.dropped;
    bigRead = null;
    return !ok && dropped ? read(tries) : ok === 'skipped' && tries > 1 ? read(tries - 1) : ok;
  };
  fullStore = read().then(() => {
    if (!LIVE || LIVE.partial) {
      STORE_VIEW = 'page';
      fullStore = null;
      const wait = Math.min(60000, 15000 * 2 ** fullFails++);
      fullAfter = Date.now() + wait;
      setTimeout(() => { if (VIEW_DOC) withDoc(VIEW_DOC, renderDrawer); }, wait + 50); // asks again if it is still needed
      return false;
    }
    fullFails = 0;
    const held = heldFromPageRead();
    if (held || !STORE.partial) adoptFull(held);
    else if (startup && STORE.current_version && STORE.current_version !== LIVE.current_version) {
      // The first frame still opens on the Review version selected from the partial read.
      adoptFull(new Set());
    } else applyLive();
    if (VIEW_DOC) withDoc(VIEW_DOC, renderAll);
    document.dispatchEvent(new CustomEvent('annotate:store'));
    if (window.AA) { window.AA.changed(); if (window.AA.rail && window.AA.rail.tab === 'history') window.AA.rail.renderHistory(); }
    if (isRoundConfirmOpen()) renderSummary();
    return true;
  });
  return fullStore;
}
function heldFromPageRead() {
  if (!STORE.partial || !LIVE) return null;
  if (!STORE.store_mark || liveBaseMark !== STORE.store_mark) return null;
  if (!LIVE.snapshot_expired) return new Set(LIVE.changed_after);
  if (!LIVE.partial) return null;
  // The server was restarted and does not know this tab's mark: new is each card the tab neither has nor asked for.
  const ids = store => [store.anchors, store.archived].flatMap(area => Object.values(area || {}).flat()).map(c => c.id), has = new Set([...ids(STORE), ...ALSO]);
  return new Set(ids(LIVE).filter(id => !has.has(id)));
}
function adoptFull(held) {
  const snapshotVersion = STORE.current_version;
  const snapshotNumber = Number(snapshotVersion?.slice(1));
  const where = new Map();
  for (const area of ['anchors', 'archived']) {
    for (const [aid, items] of Object.entries(STORE[area] || {})) for (const c of items) where.set(c.id, { area, aid, c });
  }
  const out = Object.assign({}, LIVE, { anchors: {}, archived: {} });
  if (snapshotVersion) out.current_version = snapshotVersion;
  const targeted = new Set(DOCS.flatMap(doc => withDoc(doc, draftCardIds)));
  targeted.add(cardLinkId());
  const placed = new Set();
  for (const area of ['anchors', 'archived']) {
    for (const [aid, items] of Object.entries(LIVE[area] || {})) {
      const list = [];
      for (const c of Array.isArray(items) ? items : []) {
        const shown = where.get(c.id);
        if (targeted.has(c.id)) {
          list.push(ownCard(c));
          placed.add(c.id);
          continue;
        }
        if (shown) {
          if (shown.area !== area || shown.aid !== aid) continue;
          placed.add(c.id);
        } else {
          // A full read can finish after a publish. Its new Review cards wait for Refresh.
          const laterReview = docOf(c) === 'review' && typeof c.version === 'string'
            && Number(c.version.slice(1)) > snapshotNumber;
          if (laterReview || !held || held.has(c.id)) continue;
        }
        list.push(shown ? shown.c : ownCard(c));
      }
      if (list.length) out[area][aid] = list;
    }
  }
  for (const { area, aid, c } of where.values()) if (!placed.has(c.id)) (out[area][aid] = out[area][aid] || []).push(c);
  waiting = null;
  STORE = out;
  heldPages();
  for (const apply of pendingEdits.values()) apply();
  computeNumbers();
}
// view=page leaves settled Review and Plans feedback from older versions out;
// these count it, per document, for the headers that list it (Earlier
// feedback, Not in this Send).
function omitted() {
  const key = DOC === 'review' ? 'review' : DOC === 'plans' && PLAN_ID ? 'plan:' + PLAN_ID : null;
  return (STORE.partial && key && STORE.omitted && STORE.omitted[key]) || { earlier: 0, rest: 0, rest_missing: 0 };
}
// The card a draft key belongs to ('' for general feedback and the composer).
function draftCard(k) {
  return /^(say|edit):/.test(k) ? k.slice(k.indexOf(':') + 1) : k.startsWith('note:') ? k.slice(5).split('|')[0]
    : k === 'gf' || k === 'pop' || k.startsWith('sending:') ? '' : k;
}
function draftCardIds(keep = () => true) {
  return Object.keys(DRAFTS).filter(k => keep(k) && String(DRAFTS[k] || '').trim()).map(draftCard).filter(Boolean);
}
// What the reviewer is looking at needs comments view=page left out.
function needsVersion() {
  return olderShown() && !linkPending() && !oldList('version').pages[0]?.held;
}
// The card in the address is still being read: until then its version is not opened and nothing else is read for it.
const linkPending = () => !!linkWaits && cardLinkId() === linkWaits;
const olderShown = () => !!STORE.partial && (DOC === 'review' || DOC === 'plans') && !!CURRENT_VERSION && CURRENT_VERSION !== projectedVersion();
// What the banner says is waiting in LIVE for the document on screen
// (worked out once per store read: it writes out every comment).
let waiting = null;
function waitingChanges() {
  // cards: new feedback; changed: a shown card edited or gone (#136: only new items turn the button red).
  const out = { questions: 0, cards: 0, changed: 0 };
  if (!LIVE || LIVE === SHOWN) return out;
  if (waiting && waiting.live === LIVE && waiting.doc === typedDoc(DOC)) return waiting.out;
  waiting = { live: LIVE, doc: typedDoc(DOC), out };
  const held = heldFromPageRead();
  if (STORE.partial && !held) return out;
  const all = (store) => { const s = STORE; STORE = store; try { return flattenStore(true).filter(c => docOf(c) === DOC); } finally { STORE = s; } };
  const shown = new Map(all(STORE).filter(c => !c.pending).map(c => [c.id, JSON.stringify(c)]));
  for (const c of all(LIVE)) {
    const was = shown.get(c.id);
    shown.delete(c.id);
    if (was === undefined) {
      if (c.withdrawn || c.status === 'archived' || (held && !held.has(c.id))) continue;
      if (c.decision_request) out.questions++; else out.cards++;
    }
    else if (was !== JSON.stringify(c)) out.changed++;
  }
  out.changed += shown.size; // gone from the server
  return out;
}

// ── Stable page-wide item numbering ─────────────────────────────────
// Explicit `number` is canonical. Legacy cards recover an unsuffixed Q<number>
// from their prompt; everything else receives the next unused number in
// creation order over live + archived history. One map drives rail, pin and
// body order, so a response item never has three competing labels.
function computeNumbers() {
  // The server pins legacy fallback numbers before inserting or renumbering cards.
  NUM_MAP = {};
  const all = flattenStore(true);
  // Live/current cards keep canonical labels when old stores contain collisions.
  const versionNumber = c => Number((String(c.version || '').match(/^v(\d+)$/) || [0, 0])[1]);
  const inactive = c => ['archived', 'resolved_in_version'].includes(c.status) || !!c.withdrawn;
  all.sort((a, b) => Number(inactive(a)) - Number(inactive(b)) ||
    (STORE.current_version ? Number(a.version !== STORE.current_version) - Number(b.version !== STORE.current_version) : 0) ||
    versionNumber(b) - versionNumber(a) || String(a.created_at || '').localeCompare(String(b.created_at || '')) ||
    String(a.id).localeCompare(String(b.id)));
  const used = new Set();
  const reserved = new Set();
  const duplicates = new Map();
  for (const c of all) {
    const prompt = c.decision_request && c.decision_request.prompt;
    const match = typeof prompt === 'string' ? prompt.match(/^Q(\d+)(?![0-9A-Za-z])/i) : null;
    const n = Number.isInteger(c.number) && c.number > 0 ? c.number : match ? Number(match[1]) : 0;
    if (n > 0) {
      reserved.add(n);
      if (!NUM_MAP[c.id]) {
        if (used.has(n)) {
          const suffix = (duplicates.get(n) || 1) + 1;
          duplicates.set(n, suffix);
          NUM_MAP[c.id] = n + '·' + suffix;
        } else {
          NUM_MAP[c.id] = n;
          used.add(n);
        }
      }
    }
  }
  // view=page: the labels the whole store gives (a reissued #12 reads 12·2), and no reuse of a left-out number.
  if (STORE.partial && STORE.numbers) {
    Object.assign(NUM_MAP, STORE.numbers);
    for (const n of Object.values(STORE.numbers)) used.add(parseInt(n, 10));
    if (STORE.number_max > 0) reserved.add(STORE.number_max);
  }
  let next = reserved.size ? Math.max(...reserved) + 1 : 1;
  all.sort((a, b) =>
    String(a.created_at || '').localeCompare(String(b.created_at || '')) || String(a.id).localeCompare(String(b.id)));
  for (const c of all) {
    if (NUM_MAP[c.id]) continue;
    while (used.has(next)) next++;
    NUM_MAP[c.id] = next;
    used.add(next);
    next++;
  }
}

// A document's versions: the page's own (current.meta.json) for Review,
// the selected plan's revisions (./api/plans/<id>) for Plans.
// #40128: without History on screen, a long page's list comes short (history_short): the names of all versions in their
// order, and the rest of the latest only. Dates, labels and what is new in a version are History's alone (readHistory).
const VERSIONS_SHORT = './current.meta.json?view=page';
async function loadMeta() {
  const doc = DOC, of = typedDoc(doc);
  try {
    const url = doc === 'plans' ? './api/plans/' + encodeURIComponent(PLAN_ID) : VERSIONS_SHORT;
    const earlyMeta = takeEarly(url);
    const startupReview = earlyMeta && doc === 'review';
    const readMeta = () => pollJson(url).catch(() => ({ ok: false }));
    let got = earlyMeta ? await earlyMeta.catch(() => ({ ok: false })) : await readMeta();
    // Review may have published between the early meta read and the store read.
    if (startupReview && STORE.current_version && got.data?.current !== STORE.current_version) {
      const refreshed = await readMeta();
      if (refreshed.ok) got = refreshed;
      if (got.ok && got.data.current !== STORE.current_version && await loadStore() && got.data.current !== STORE.current_version) {
        const afterStore = await readMeta();
        if (afterStore.ok) got = afterStore;
      }
    }
    const version = startupReview && STORE.current_version;
    if ((!got.ok && !version) || of !== typedDoc(DOC)) return false;
    if (doc === 'review' ? META === got.data : got.same && got.data.current === META.current && (META.current || (META.history || []).length)) return true;
    let meta = got.data || {};
    // If another publish races the retry, install metadata for the store we will show.
    if (version && meta.current !== version) {
      const history = meta.history || [];
      const at = history.findIndex(h => h.version === version);
      meta = { ...meta, current: version, history: at < 0 ? [...history, { version }] : history.slice(0, at + 1) };
    }
    if (doc === 'plans') { takePlan(meta); return true; }
    const mark = m => m.history_mark || JSON.stringify(m.history || []);
    if (mark(meta) !== mark(META)) historyDirty = true;
    if (meta.project_info && meta.delivery_status) {
      HAS_SUMMARY = true;
      SUMMARY_PROJECT = meta.project_info;
      SUMMARY_DELIVERY = meta.delivery_status;
    }
    META = meta;
    return true;
  } catch { return false; }
}
function takePlan(meta) {
  META = { current: meta.current, history: meta.history || [], content_stamps: {}, title: meta.title };
}

async function loadSeen() {
  const doc = DOC;
  // ↑NEW compares Review's content stamps; plan revisions have none.
  if (doc !== 'review') { SEEN = {}; return true; }
  try {
    const url = './api/seen' + authorQuery();
    const r = await (takeEarly(url) || fetch(apiUrl(url), { cache: 'no-store' }));
    if (!r.ok) return false;
    const j = await r.json();
    if (doc !== DOC) return false;
    SEEN = j.seen || {};
    return true;
  } catch { return false; }
}

async function markSeen(version) {
  if (DOC !== 'review') return;
  try {
    await fetch(apiUrl('./api/seen'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version }),
    });
  } catch {}
}

// ── Per-comment read model ──────────────────────────────────────────
// A comment is read only while its stored sig matches its live activity sig.
// Read is set on ENGAGEMENT (opening the card, visiting its anchor, acting on
// it) — never as a side effect of page load. Any later agent activity
// (response_text, status change, new reply) shifts the sig, so the comment
// re-enters the unread queue with a "NEW reply" chip.
function commentSig(c) {
  const s = [c.status || '', c.response_text || '', String((c.replies || []).length), c.edited_at || ''].join('');
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

// 'read' | 'unread' (never engaged) | 'new-activity' (read before, agent acted since)
function readStateOf(c) {
  if (c.status === 'archived') return 'read';
  const rec = READ[c.id];
  if (!rec) return 'unread';
  return rec.sig === commentSig(c) ? 'read' : 'new-activity';
}

// Read state is per viewer and shared by every document.
async function loadReadState() {
  try {
    const got = await pollJson('./api/read-state' + authorQuery());
    if (!got.ok) return false;
    if (!got.same) READ = got.data.read || {};
    return true;
  } catch { return false; }
}

// Optimistic: READ is updated locally before the POST so the UI decrements
// instantly; the server merge is idempotent.
function markRead(comments) {
  const items = [];
  const now = new Date().toISOString();
  for (const c of comments) {
    if (!c || !c.id || c.pending) continue;
    const sig = commentSig(c);
    const rec = READ[c.id];
    if (rec && rec.sig === sig) continue; // already read at this sig
    READ[c.id] = { ts: now, sig };
    items.push({ id: c.id, sig });
  }
  return postReadItems(items);
}
// Library items are read by key ('copy:<block id>') at their latest revision.
function markReadItems(list) {
  const now = new Date().toISOString();
  const items = list.filter(it => !(READ[it.id] && READ[it.id].sig === it.sig));
  items.forEach(it => { READ[it.id] = { ts: now, sig: it.sig }; });
  return postReadItems(items);
}
// Marks on their way to the server. One that failed is still in READ: the next check reads them all, and so it does after each mark from then on.
let marksOut = 0, markFailed = false;
function postReadItems(items) {
  if (!items.length) return Promise.resolve(null);
  const asked = ++pollAsked;
  marksOut++;
  const q = authorQuery(), list = './api/read-state' + q, marks = pollLast[list]; // READ is these, with `items` in it already
  return fetch(apiUrl('./api/read-state' + q + (q ? '&' : '?') + 'counts=1' + (plansHeld() && '&' + plansHeld())), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  }).catch(() => null).then(async r => {
    marksOut--;
    if (!r?.ok) { markFailed = true; if (pollLast[list]) pollLast[list].etag = null; }
    if (!r) return null;
    // #40128: nothing but this mark is new there, so the next poll does not read them all again. A read that landed meanwhile may not have it.
    const [before, after] = (r.headers.get('X-Annotate-Marks') || '').split(' ');
    if (after && !marksOut && !markFailed && marks?.etag === before && marks === pollLast[list]) marks.etag = after;
    // uzd.10: the answer is api/categories after this mark, as a read gets it; an older server's is not.
    const data = r.ok ? await r.clone().json().catch(() => null) : null;
    const url = './api/categories', etag = r.headers.get('ETag');
    if (!data || !Array.isArray(data.categories) || !etag) refreshCountsSoon();
    else if (!pollLast[url] || pollLast[url].asked < asked) {
      pollLast[url] = { etag, text: null, data, asked };
      takeCategories(data);
      if (window.AA) window.AA.changed();
    } else if (pollLast[url].etag !== etag) {
      // A read asked later answered first, but it may have sampled before this mark landed.
      refreshCountsSoon();
    }
    return r;
  }).catch(() => null);
}
// The header's unread counts are the server's; refetch them once a burst of
// read marks has landed, so opening an item clears its count at once.
let countsRefresh = null;
function refreshCountsSoon() {
  clearTimeout(countsRefresh);
  countsRefresh = setTimeout(async () => { if (await loadCategories() && window.AA) window.AA.changed(); }, 250);
}

// A copy of the one match only: copying the whole store per call made each
// rail render O(n²) on long pages (1,418 comments on FLD).
// While one render runs, lookups use an id index built once for it.
let ID_INDEX = null;
function withIdIndex(fn) {
  if (ID_INDEX) return fn();
  ID_INDEX = new Map();
  try { return fn(); } finally { ID_INDEX = null; }
}
// #40100: a question withdrawn just before its answer or note was saved keeps its place, with its
// question, until that is sent: the server sends it (_comment_needs_push), so the page shows and counts it.
const holdsUnsent = c => isRoundPending(c) || needsPush(c);
const withQuestion = c => c.withdrawn && holdsUnsent(c) ? Object.assign({}, c, { decision_request: c.withdrawn.decision_request }) : c;
function findCommentById(id) {
  if (ID_INDEX) {
    if (!ID_INDEX.size) for (const area of [STORE.anchors, STORE.archived]) { // made for the first card asked for
      for (const [aid, items] of Object.entries(area || {})) for (const c of items) if (!ID_INDEX.has(c.id)) ID_INDEX.set(c.id, [c, aid]);
    }
    const hit = ID_INDEX.get(id);
    return hit ? withQuestion(Object.assign({}, hit[0], { anchor_id: hit[1] })) : null;
  }
  for (const area of [STORE.anchors, STORE.archived]) {
    for (const [aid, items] of Object.entries(area || {})) {
      for (const c of items) if (c.id === id) return withQuestion(Object.assign({}, c, { anchor_id: aid }));
    }
  }
  return null;
}

// `extra` carries a Library/Findings comment's category, or a Plans comment's
// plan (planFields(), taken when the text was; em5q: never the live plan).
function planFields() {
  return DOC === 'plans' ? { category: 'plans', doc: 'plan:' + PLAN_ID } : {};
}
// em5q: how long a save or a Send waits for its answer before it is asked again (askUntil), and a load of the page for its own.
const SAVE_LIMIT = 15000;
// #40118: tells typed.js which texts this save carries, then that the server has them.
const going = post => window.AnnotateTyped ? window.AnnotateTyped.going(post) : () => {};
// An edit's words stay in its box until the server has them, so nothing of it is kept apart (newSave).
const apiPutComment = (id, patch, at = Date.now()) => sure({ id: newSendId(), at, card: id, method: 'PUT', path: 'comments/' + encodeURIComponent(id), body: Object.assign(whoAmI(), { stood: finished(id), over: [(c => c && (patch.text === undefined ? c.status || 'open' : c.text))(storedComment(id))] }, patch) });

// ── A save until the server has answered it ──
// No answer is not a refusal: on a slow line the server often has the save already. So the page never calls it failed. It
// keeps the save on this device, shows it as being saved and asks again, with the same id (the server takes it once),
// until there is an answer; also after a reload. Only a refusal gives the words back, with the server's reason.
// { id, at, card, path, body, key: its box's draft key, words: the text of that box, doc: its drafts, place }
// body.over: what stood there at the press, body.stood: whether the card was closed then. Asked `again`, the server refuses
// a save when something newer stands there or the card was closed since.
const OUT = 'annotate:saves:' + location.pathname + ':', SLOW_AFTER = 10000;
const SAVES = new Map(); // every tab's, by id
const underWay = new Set(); // those this tab asks for
// The server's reason, whether something newer stands there, whether the card was closed since: read right after a refusal.
let refusedWhy = '', overtaken = false, closedSince = false;
function readSave(id, json) { try { SAVES.set(id, JSON.parse(json)); } catch { /* not one */ } }
try { for (const k of Object.keys(localStorage)) if (k.startsWith(OUT)) readSave(k.slice(OUT.length), localStorage.getItem(k)); } catch {}
window.addEventListener('storage', e => {
  if (!e.key || !e.key.startsWith(OUT)) return;
  const id = e.key.slice(OUT.length);
  if (e.newValue) readSave(id, e.newValue); else if (!underWay.has(id)) SAVES.delete(id);
});
const whoAmI = () => ({ author: AUTHOR, author_name: IDENTITY && IDENTITY.name, author_email: IDENTITY && IDENTITY.email });
// The server's _answer_names. This device's own saves for the card, still on their way, may go under a later one.
const answerId = d => !d || !d.verdict ? '' : (d.id || d.ts) + (d.discarded || d.discarded_at ? '!' : '');
// The server's _finished.
function finished(id) {
  const c = storedComment(id);
  return !c ? '' : c.withdrawn ? 'withdrawn' : ['addressed_by_agent', 'resolved_in_version', 'archived'].includes(c.status) ? c.status : isSetAside(c) ? 'later' : '';
}
function overOf(id) {
  const names = [id, ...(typedCards().copies.get(NUM_MAP[id]) || [])].map(storedComment).map((c, i) => c && (!i || c.decision) ? answerId(covered.has(c.decision) ? covered.get(c.decision) : c.decision) : null);
  return [...new Set([...names, ...[...SAVES.values()].filter(s => s.card === id).map(s => s.id)])].filter(x => x !== null);
}
function newSave(fields) {
  // `kept`: it is on the device, so its words can leave their box. Not with a full device: then the box keeps them.
  const save = Object.assign({ id: newSendId(), at: Date.now(), doc: typedDoc(DOC), kept: true }, fields);
  if (save.card) Object.assign(save.body, { over: overOf(save.card), stood: finished(save.card) });
  SAVES.set(save.id, save);
  try { localStorage.setItem(OUT + save.id, JSON.stringify(save)); } catch { save.kept = false; }
  return save;
}
// { data }: done; { error }: refused, with the server's reason. No answer, or the tunnel's own 502 to 504, is neither: asked again.
// { old }: a server that does not take repeats, put back while this page was open: it would do the same thing twice.
async function askUntil(id, path, method, ask, again, win = window) {
  for (let n = 1; ; n++) {
    if (again || n > 1) {
      const server = await askSaved(id);
      if (server && server.old) return server;
      if (!server) { await pause(n); continue; }
    }
    const body = JSON.stringify(again || n > 1 ? Object.assign({ again: true }, ask) : ask);
    const limit = Math.min(SAVE_LIMIT * n, 60000);
    const asked = win.fetch(apiUrl('./api/' + path + authorQuery()), { method, headers: { 'Content-Type': 'application/json' }, body, signal: win.AbortSignal.timeout(limit) })
      .then(async r => { const data = await r.json(); return r.ok ? { data } : r.status <= 500 && data.error ? { error: data.error, card: data.card, finished: data.finished } : null; }).catch(() => null);
    const r = await Promise.race([asked, new Promise(go => setTimeout(go, limit + 1000))]); // a document that was left never answers
    if (r) return r;
    await pause(n);
    win = window;
  }
}
const pause = n => new Promise(go => setTimeout(go, Math.min(500 * 2 ** n, 5000)));
// Does the server take repeats, and what became of the Send `id`? { sent }, { old }, or null: no answer.
async function askSaved(id) {
  try {
    const q = authorQuery(), r = await fetch(apiUrl('./api/saved' + q + (q ? '&' : '?') + 'id=' + encodeURIComponent(id || '')), { cache: 'no-store', signal: AbortSignal.timeout(SAVE_LIMIT) });
    if (r.status === 404) return { old: true }; // whatever its body: 2.43.7 answers in plain text
    const data = r.ok && await r.json();
    return data && data.repeats ? data : null;
  } catch { return null; }
}
// An older server cannot be asked again: its list says whether it has the save.
async function oldHas(save) {
  for (let n = 1; !await pollStore(); n++) await pause(n);
  const { text, verdict, anchor_id } = save.body, all = Object.values(LIVE.anchors || {}).concat(Object.values(LIVE.archived || {})).flat();
  const same = x => isMine(x.by || x.author) && String(x.text || '') === String(text || '');
  if (save.path === 'comments') return (LIVE.anchors[anchor_id] || []).find(same) || null;
  const c = all.find(c => c.id === save.card);
  return c && (/\/decision$/.test(save.path) ? [c.decision, ...(c.decision_history || [])].some(d => d && d.verdict === verdict && same(d))
    : save.method ? c.text === text || (c.replies || []).some(same) : (c.replies || []).some(same)) ? c : null;
}
async function sure(save, win) {
  const has = going({ card: save.card, kind: save.key, doc: save.doc, text: save.body.text || save.words, typed: save.body.typed });
  const body = Object.assign({}, save.body, { typed: [...(save.body.typed || []), { id: save.id, mark: 'save' }] });
  const slow = setTimeout(() => { save.slow = true; drawSaves(); }, SLOW_AFTER);
  underWay.add(save.id);
  try {
    const r = await askUntil(save.id, save.path, save.method || 'POST', body, save.again, win);
    const data = r.data || (r.old && await oldHas(save));
    if (data) {
      has();
      if (sendingNow && (save.ofSend || save.at <= sendingNow.at)) named(data); // this Send waited for it
      return data;
    }
    refusedWhy = r.error || 'the server was changed meanwhile and does not have it';
    overtaken = !!r.card;
    closedSince = !!r.finished;
    if (r.card && storedComment(r.card.id)) keepSaved(r.card); // the card shows what is newer
    return false;
  } finally {
    clearTimeout(slow);
    underWay.delete(save.id);
    forget(save);
    historyActed();
  }
}
function forget(save) {
  SAVES.delete(save.id);
  try { localStorage.removeItem(OUT + save.id); } catch {}
}
function drawSaves() {
  if (VIEW_DOC) withDoc(VIEW_DOC, () => { renderDrawer(); sendCommentCountsToFrame(); });
  updateSendState();
}
const savingText = save => save && save.slow ? 'Still saving, the line is slow' : 'Saving…';
const notSaved = (words = true) => 'Not saved: ' + refusedWhy + '.' + (words ? ' Your text is still here.' : '');
// The words of a refused save return to their box, above what was typed there since.
function giveBack(save, drafts) {
  if (!save.kept || !save.words) return;
  drafts = latestDrafts(drafts);
  if (drafts[save.key] === save.words && holdsOther(save, drafts)) return;
  setDraft(save.key, mergeDraft(drafts[save.key], save.key === 'pop' ? Object.assign({}, save.place, { text: save.words }) : save.words), drafts);
  const now = drafts[save.key], its = save.body.typed || [];
  if (its.length === 1 && (now.text || now) === save.words) window.AnnotateTyped?.shows({ key: save.key, doc: save.doc, text: save.words, id: its[0].id, tried: true });
  // The next redraw reads a box on screen back into its draft, so the box gets them as well. They go above what is in it:
  // counted from the end, the cursor stays where it was.
  if (save.key !== 'pop' && drafts === typedDrafts(save.key)) boxesOf(save.key).forEach(ta => {
    const [from, to] = [ta.value.length - ta.selectionStart, ta.value.length - ta.selectionEnd];
    ta.value = drafts[save.key];
    ta.setSelectionRange(ta.value.length - from, ta.value.length - to);
  });
}
// The box of a plan's general feedback has the words of this save, but as another text, or it is not known which one it is.
function holdsOther(save, drafts) {
  if (save.key !== 'gf' || !String(save.doc).startsWith('plan:')) return false;
  const it = window.AnnotateTyped?.named({ key: 'gf', doc: save.doc, text: drafts.gf });
  return !(it && (save.body.typed || []).some(t => t.id === it.id));
}
// After a load: the saves this device still holds go on, in their order, shown on their cards as being saved.
function resumeSaves() {
  for (const save of [...SAVES.values()].sort((a, b) => a.at - b.at)) {
    const doc = DOCS.find(d => typedDoc(d) === save.doc), drafts = doc ? withDoc(doc, () => DRAFTS) : loadDrafts(save.doc); // of a plan that is not selected
    const c = save.card && storedComment(save.card);
    if (save.card && !c) { ALSO.add(save.card); RESUMED.add(save.card); }
    if (drafts[save.key] === save.words && !holdsOther(save, drafts)) setDraft(save.key, '', drafts); // a Send saves an open box as it stands
    save.again = true;
    if (save.key === 'pop' || save.key === 'gf') carryComment(save, drafts);
    else if (/\/decision$/.test(save.path)) carryAnswer(document, save, drafts);
    else carryNote(save, drafts);
  }
  if (RESUMED.size) pollStore(); // the page's own poll waits while a save is under way
}

async function apiAccept(id) {
  try {
    const r = await fetch(apiUrl('./api/comments/' + encodeURIComponent(id) + '/accept' + authorQuery()), { method: 'POST' });
    if (r.ok) return await r.json();
  } catch {}
  return null;
}

async function apiArchive(id) {
  try {
    const r = await fetch(apiUrl('./api/comments/' + encodeURIComponent(id) + '/archive' + authorQuery()), { method: 'POST' });
    if (r.ok) return await r.json();
  } catch {}
  return null;
}

async function apiDelete(id) {
  try {
    const r = await fetch(apiUrl('./api/comments/' + encodeURIComponent(id) + authorQuery()), { method: 'DELETE' });
    if (r.ok) return await r.json();
  } catch {}
  return null;
}

async function apiRestore(id) {
  try {
    const r = await fetch(apiUrl('./api/comments/' + encodeURIComponent(id) + '/restore' + authorQuery()), { method: 'POST' });
    if (r.ok) return await r.json();
  } catch {}
  return null;
}

// ── Page capabilities + review rounds ───────────────────────────────
async function loadCapabilities() {
  CAPS = null;
  try {
    const r = await fetch(apiUrl('./api/capabilities'), { cache: 'no-store' });
    if (r.ok) {
      const j = await r.json();
      if (j && typeof j === 'object') CAPS = j;
    }
  } catch {}
  document.body.classList.toggle('page-read-only', !!(CAPS && CAPS.read_only));
  return CAPS;
}
function pageReadOnly() { return !!(CAPS && CAPS.read_only); }
function canonicalOptionId(id) {
  return (id === 'comment' || id === 'changes') ? 'changes' : id;
}
async function apiRoundDiscard() {
  try {
    const r = await fetch(apiUrl('./api/rounds/discard' + authorQuery()), {
      method: 'POST',
      signal: AbortSignal.timeout(SAVE_LIMIT),
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    if (r.ok) return await r.json();
  } catch {}
  return null;
}
// A card the agent resolved keeps the reviewer's unsent pick until Send.
function isRoundPending(c) {
  return !!(c && c.decision && c.decision.round_pending &&
    IDENTITY && (IDENTITY.reviewer_authors || [IDENTITY.email]).includes(c.decision.by) &&
    c.status !== 'archived');
}
function hasDecisionRequest(c) {
  return !!(c && c.decision_request &&
    c.status !== 'archived' && c.status !== 'resolved_in_version');
}

async function loadSessionMonitor() {
  try {
    const got = await pollJson('./api/session-monitor');
    if (got.ok && !got.same) SESSION_MONITOR = got.data;
  } catch {
    SESSION_MONITOR = { active: false, monitor_count: 0, delivery: 'queued' };
  }
  return SESSION_MONITOR;
}

// ── Ball-in-court classification ───────────────────────────────────
// needsReview  = unanswered decision card, OR (open AND last reply is the agent's)
// waitingAgent = open AND (no replies OR last reply is the reviewer's)
// done         = addressed_by_agent, user_confirmed, resolved_in_version, archived
// An item stays in front of the reviewer only while it still needs them
// (Chang, 2026-09-23). The agent addressing or withdrawing it ends that; a
// reviewer reply reopens it on the server.
function isAgentAuthor(a) {
  return !!a && a.indexOf('agent:') === 0;
}
function lastReplyAuthor(c) {
  const replies = (c.replies || []).filter(r => !r.discarded_at && Object.keys(r).length); // not the empty ones of tidyList
  return replies.length ? replies[replies.length - 1].author : null;
}
function classify(c) {
  // An unresolved decision card is by definition waiting on the REVIEWER,
  // even though the agent authored it (an agent-authored open comment would
  // otherwise read as "waiting on agent" and the "Needs my review" chip
  // would stay at 0 with nine open questions on the page). Once a verdict
  // exists the ordinary rules below apply (accept → done, reject → waiting).
  if (isUnresolvedDecision(c)) return 'review';
  if (c.status === 'open') {
    return isAgentAuthor(lastReplyAuthor(c)) ? 'review' : 'waiting';
  }
  // user_confirmed, resolved_in_version or archived
  return 'done';
}

// An open question, or an open card whose last reply is the agent's: under Needs you on every version, and always in the
// short list (the server's comment_needs_reviewer).
const needsReviewer = c => classify(c) === 'review';

// The one status text for an item, shared by the rail, the pin popover and
// the page body's baked question cards, so all three always agree.
function statusLabel(c, cls) {
  if (cls === 'review') return 'Needs my review';
  if (cls === 'waiting') return 'Waiting on agent';
  if (c.status === 'archived') return 'Archived';
  if (c.status === 'resolved_in_version') return `Resolved in ${c.resolved_in_version || 'later version'}`;
  if (c.status === 'addressed_by_agent') return 'Addressed';
  return 'Done';
}

// Every comment on the page (all documents and tabs), read-only.
// Canonical records already have their anchor; counts need no copies of them.
function flattenStore(includeArchived) {
  const all = [];
  for (const [aid, items] of Object.entries(STORE.anchors || {})) {
    for (const c of items) all.push(c.anchor_id === aid ? c : { ...c, anchor_id: aid });
  }
  if (includeArchived) {
    for (const [aid, items] of Object.entries(STORE.archived || {})) {
      for (const c of items) all.push(c.anchor_id === aid ? c : { ...c, anchor_id: aid });
    }
  }
  return all;
}
// Those on one anchor: the store keeps them together, so nobody goes through all of it for each finding or Library item.
const cardsAt = aid => (STORE.anchors?.[aid] || []).map(c => c.anchor_id === aid ? c : { ...c, anchor_id: aid });
// The comments of the document whose state is loaded (DOC).
const isListed = c => docOf(c) === DOC && (!c.withdrawn || holdsUnsent(c) || strandedSay(c) || replyDraft(c));
function flattenAll(includeArchived) {
  const all = () => flattenStore(includeArchived).filter(isListed).map(withQuestion);
  return includeArchived ? all() : counted('cards', all);
}
// vi0u: a count goes through every card (FLD: 26,885), and one key asked for a dozen of them. While `fn` runs nothing
// changes, so each is worked out once per document.
let COUNTED = null;
function countOnce(fn) {
  if (COUNTED) return fn();
  COUNTED = new Map();
  try { return fn(); } finally { COUNTED = null; }
}
function counted(what, make) {
  if (!COUNTED) return make();
  const key = [what, DOC, PLAN_ID].join('|');
  if (!COUNTED.has(key)) COUNTED.set(key, make());
  return COUNTED.get(key);
}


// ── ↑NEW detection ──────────────────────────────────────────────────
function hasNewContent(version, stamp) {
  return !!stamp && !!SEEN[version] && SEEN[version].whole_hash !== stamp; // never visited: not "new", just unvisited
}

// Persistent project modules are independent of whichever review version is open.
let PROJECT = { modules: [] };
let HAS_SUMMARY = false;
let SUMMARY_PROJECT = null;
let SUMMARY_DELIVERY = null;
let projectSnapshot = '';
function projectPreference(key, value) {
  try {
    const storageKey = 'annotate:project:' + location.pathname + DOC + ':' + key;
    if (value !== undefined) localStorage.setItem(storageKey, value ? 'open' : 'closed');
    return localStorage.getItem(storageKey);
  } catch { return null; }
}
// E2 (Chang: "we can consolidate progress and history … documents or other
// assets and decisions … can be additional tabs"): the project's progress and
// notes modules render at the top of the History tab; a links module becomes
// its own tab (named after the module) between Feedback and History.
function projectLinkItems(module) {
  return module.items.map(item => {
    let url; try { url = new URL(item.url); } catch { return ''; }
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return '';
    return `<li><a href="${escAttr(url.href)}" target="_blank" rel="noopener noreferrer">${esc(item.label)}${ico('external')}</a>${item.description ? `<span class="project-detail">${ticketsHTML(item.description)}</span>` : ''}${item.declared ? `<span class="project-detail">${esc(item.declared)}</span>` : ''}</li>`;
  }).join('');
}
// PROJECT.tabs of kind reference (F5) are listed with the project's links.
function referenceTabs() {
  return (PROJECT.tabs || []).filter(t => t && t.url && (!t.kind || t.kind === 'reference'));
}
// k5y (Chang: "let's make sure that we are referencing things by the same name
// consistently"): the project's other pages are listed once, here, each by its
// own name: the reference tabs in their order, then the declared exceptions
// with their reason. A reference that is not a registered page keeps its label.
function projectPages() {
  const related = PROJECT.related_pages || [];
  const page = (p) => ({ label: p.name, url: p.url, description: p.reason,
    declared: p.declared_by ? `Declared by ${p.declared_by} to ${p.told_to || 'the orchestrator'}${p.declared_at ? ' · ' + fmtTs(p.declared_at) : ''}` : '' });
  const items = referenceTabs().map(t => {
    const p = t.slug && related.find(r => r.slug === t.slug);
    return p ? page(p) : { label: t.name || t.label, url: t.url };
  });
  const listed = new Set(referenceTabs().map(t => t.slug));
  return items.concat(related.filter(p => !listed.has(p.slug)).map(page));
}
// Long pages: this page first, then its archive pages newest first, each with its size.
function archivePagesHtml(archives) {
  if (!archives.length) return '';
  const size = (n, shots) => `${n} section${n === 1 ? '' : 's'}${shots ? ` · ${shots} screenshot${shots === 1 ? '' : 's'}` : ''}`;
  const latest = (META.history || []).find(h => h.version === latestVersion()) || {};
  const here = `<li><a href="#view=review"><strong>${esc(PROJECT.title || PROJECT.name || 'This page')}</strong> <span class="badge badge-ghost badge-sm">this page</span></a>`
    + (latest.sections != null ? `<span class="project-detail">Now · ${esc(size(latest.sections, latest.screenshots))}</span>` : '') + '</li>';
  const sorted = archives.slice().sort((a, b) => String(b.id).localeCompare(String(a.id), undefined, { numeric: true }));
  const items = sorted.map(p => {
    const a = p.archive || {};
    return `<li><a href="#view=plans&plan=${encodeURIComponent(p.id)}">${esc(p.title || p.id)}</a>`
      + (a.sections != null ? `<span class="project-detail">Finished · ${esc(size(a.sections, a.screenshots))}</span>` : '') + '</li>';
  }).join('');
  return `<section class="hist-section"><h3 class="hist-lbl">This project's pages</h3><ul class="doc-list">${here}${items}</ul></section>`;
}
// U-01 + F2: project branding wins, then the page's stable name.
function updateProjectTitle() {
  const title = PROJECT.title || PROJECT.name || 'annotate';
  const header = document.getElementById('hdr-title');
  header.textContent = title;
  header.title = title;
  if (window.AA) window.AA.setTitle(title);
}
const PROJECT_STATE_BADGE = { done: 'badge-success', blocked: 'badge-error', in_progress: 'is-yellow', todo: 'badge-ghost' };
function renderProject() {
  // The project's links and progress belong to Review; a plan has none.
  if (DOC === 'review') updateProjectTitle();
  const panel = document.getElementById('project-panel-' + DOC);
  if (!panel) return;
  const modules = DOC === 'review' ? (PROJECT.modules || []) : [];
  const links = modules.filter(m => m.kind === 'links');
  const rest = modules.filter(m => m.kind !== 'links');
  const pages = DOC === 'review' ? projectPages() : [];
  if (pages.length) links.unshift({ id: 'project-pages', title: 'Project pages', items: pages });
  const archives = DOC === 'review' ? PLANS.filter(isArchivePlan) : [];
  // Documents tab
  const docTab = document.getElementById('tab-documents');
  const docBody = document.getElementById('documents-body');
  if (DOC !== VIEW_DOC) {
    // Only the document on screen fills the Documents tab.
  } else if (links.length || archives.length) {
    docTab.hidden = false;
    docTab.textContent = links.length === 1 && !pages.length && !archives.length ? links[0].title : 'Documents';
    docBody.innerHTML = archivePagesHtml(archives) + links.map(m => `<section class="hist-section">${links.length > 1 || archives.length ? `<h3 class="hist-lbl">${esc(m.title)}</h3>` : ''}<ul class="doc-list">${projectLinkItems(m)}</ul></section>`).join('');
  } else {
    docTab.hidden = true;
    docBody.innerHTML = '';
    if (activeTab === 'documents') setActiveTab('feedback');
  }
  // Progress (History tab)
  if (!rest.length) { panel.hidden = true; panel.innerHTML = ''; return; }
  panel.hidden = false;
  // mme: one folded row under the versions; it opened above them before.
  const notesOpen = projectPreference('project-notes') === 'open';
  const when = PROJECT.updated_at ? ', last ' + esc(fmtTs(PROJECT.updated_at).replace(/,\s*\d.*$/, '')) : '';
  panel.innerHTML = `<details class="project-notes" data-module="project-notes"${notesOpen ? ' open' : ''}><summary class="hist-lbl">The agent's progress notes (${rest.length}${when})</summary>` + rest.map((module) => {
    const preference = projectPreference(module.id);
    // 2.20: progress and notes modules start collapsed.
    const open = preference ? preference === 'open' : false;
    const items = module.items.map(item => {
      if (module.kind === 'progress') return `<li><span class="badge badge-sm badge-soft ${PROJECT_STATE_BADGE[item.status] || 'badge-ghost'} project-state">${esc(item.status.replace(/_/g, ' '))}</span>${safeHttpUrl(item.url) ? `<a href="${escAttr(safeHttpUrl(item.url))}" target="_blank" rel="noopener noreferrer">${esc(item.label)}</a>` : ticketsHTML(item.label)}${item.failed_count ? `<span class="badge badge-error badge-soft badge-sm failed-pill">failed ${esc(item.failed_count)}x</span>` : ''}${item.detail ? `<span class="project-detail">${ticketsHTML(item.detail)}</span>` : ''}</li>`;
      return `<li>${ticketsHTML(item.text)}</li>`;
    }).join('');
    return `<details class="project-module" data-module="${escAttr(module.id)}" ${open ? 'open' : ''}><summary>${esc(module.title)} (${module.items.length})</summary><ul>${items}</ul></details>`;
  }).join('') + '</details>';
  panel.querySelectorAll('details').forEach(node => {
    node.addEventListener('toggle', () => projectPreference(node.dataset.module, node.open));
  });
}
async function loadProject() {
  try {
    if (HAS_SUMMARY) {
      const snapshot = JSON.stringify(SUMMARY_PROJECT);
      if (snapshot !== projectSnapshot) { PROJECT = SUMMARY_PROJECT; projectSnapshot = snapshot; renderProject(); }
      return;
    }
    const doc = DOC;
    const got = await pollJson('./api/project');
    if (!got.ok || got.same) return;
    const data = got.data;
    if (doc !== DOC) return;
    const snapshot = JSON.stringify(data);
    if (snapshot !== projectSnapshot) { PROJECT = data; projectSnapshot = snapshot; renderProject(); }
  } catch {}
}
// The board's ready count (./api/board) for the header link. The server answers
// from its cache, so this never holds up the page; it is not awaited.
let BOARD_READY = null, BOARD_COUNTS = null;
let boardFirstTries = 0;
async function loadBoard() {
  if (!PROJECT.board) { BOARD_READY = BOARD_COUNTS = null; return; }
  try {
    // Its check time moves every minute; only the ready count matters.
    const got = await pollJson('./api/board', true);
    if (!got.ok) return;
    const data = got.data;
    // The server's first count is still running: ask again soon, a few times.
    if (!data.checked_at && boardFirstTries < 8) { boardFirstTries++; setTimeout(loadBoard, 1500); }
    const ready = typeof data.ready === 'number' ? data.ready : null;
    const counts = data.counts && typeof data.counts === 'object' ? data.counts : null;
    if (ready !== BOARD_READY || JSON.stringify(counts) !== JSON.stringify(BOARD_COUNTS)) {
      BOARD_READY = ready; BOARD_COUNTS = counts;
      if (window.AA) window.AA.changed();
    }
  } catch {}
}
function boardLink() {
  const b = PROJECT.board, url = b && safeHttpUrl(b.url);
  return url ? { url, label: b.label || 'Board', project: b.project, ready: BOARD_READY, counts: BOARD_COUNTS } : null;
}
// F17 + U-07: History lists the rounds the server recorded, newest first,
// each with its answers; the header keeps the latest one beside Send.
let HISTORY_DATA = null;
let historyDirty = true;
let historyLoading = false;
// The header and Send read only the latest round; History has an answer of its own (readHistory).
async function loadHistory() {
  if ((HISTORY_DATA && !historyDirty) || historyLoading) return;
  historyLoading = true;
  try {
    const r = await fetch(apiUrl('./api/history?latest=1'), { cache: 'no-store', signal: AbortSignal.timeout(10000) });
    const data = await r.json();
    if (!r.ok || !Array.isArray(data.rounds)) throw new Error('history');
    HISTORY_DATA = data;
    historyDirty = false;
    if (window.AA) window.AA.changed();
  } catch { /* History keeps the last rounds it had */ } finally {
    historyLoading = false;
  }
}
function roundItemText(answer) {
  const c = answer.comment_id ? findCommentById(answer.comment_id) : null;
  const n = (c && NUM_MAP[c.id]) || answer.number;
  // P5: the prompt the round recorded, even after the card's prompt changed.
  const prompt = answer.prompt ? displayPrompt({ id: answer.comment_id, decision_request: { prompt: answer.prompt } })
    : c ? displayPrompt(c) || firstLine(c.text) : '';
  const ans = answer.text ? (answer.verdict === 'select' ? answer.text.replace(/^Selected:\s*/, '') : answer.text)
    : (DECISION_VERDICT_LABEL[answer.verdict] || answer.verdict || '');
  // A plain comment is its own label; never repeat it as the answer.
  const same = ans && firstLine(ans) === prompt;
  return (n ? '#' + n + ' · ' : '') + prompt + (ans && !same ? ' → ' + firstLine(ans) : '');
}
// The rounds the server recorded, newest first, each line tagged with its
// tab (History nests each under the version it was sent on).
// One Send leaves a round record and/or a push record, tied by send_id; its
// receipt is the Send summary's lines (every tab). Older records without a
// receipt are listed from their answers and edits.
function sentRounds() {
  const groups = [], byId = {};
  for (const r of ((HISTORY_DATA && HISTORY_DATA.rounds) || [])) {
    if (r.send_id && byId[r.send_id]) { byId[r.send_id].push(r); continue; }
    const g = [r];
    if (r.send_id) byId[r.send_id] = g;
    groups.push(g);
  }
  // UI-2: the round and the push each keep the lines they carried; one Send's
  // receipt is both, in the summary's tab order.
  const tabOrder = ['review', 'library', 'findings', 'plans'];
  return groups.map(g => {
    const withReceipt = g.filter(r => Array.isArray(r.receipt) && r.receipt.length)
      .sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
    const ts = g.map(r => r.ts).sort()[0];
    // The page version the Send was made on (pushes may not record one).
    const version = (g.find(r => typeof r.version === 'string' && r.version) || {}).version || '';
    if (withReceipt.length) {
      const items = [].concat(...withReceipt.map(r => r.receipt)).map(it => ({ cat: it.cat, label: it.label, answer: it.answer || '', doc: it.doc }))
        .map((it, i) => [it, i]).sort((a, b) => (tabOrder.indexOf(a[0].cat) - tabOrder.indexOf(b[0].cat)) || (a[1] - b[1])).map(x => x[0]);
      return { ts, version, result: roundResult(items.length, g.map(r => r.id)), delivery_ids: g.map(r => r.id), items, send_id: withReceipt[0].send_id };
    }
    const legacy = legacyRound(g.find(r => r.kind !== 'push') || g[0]);
    return Object.assign(legacy, { version, result: roundResult(legacy.n, g.map(r => r.id)), delivery_ids: g.map(r => r.id) });
  }).filter(r => r.items.length);
}
// Only a matching owner receipt proves delivery, including after reload.
const WAITING_LABEL = 'Waiting for the agent';
function deliveryLabel(id) {
  if (Array.isArray(id)) return id.length && id.every(value => deliveryLabel(value) === 'Sent') ? 'Sent' : WAITING_LABEL;
  const data = SUMMARY_DELIVERY || {};
  const receipt = (data.deliveries || []).find(r => r.id === id) || (data.latest?.id === id ? data.latest : null);
  return receipt?.delivered ? 'Sent' : WAITING_LABEL;
}
function deliveryHtml(id) {
  const ids = Array.isArray(id) ? id : [id];
  return `<span data-delivery-ids="${escAttr(ids.filter(Boolean).join(','))}">${esc(deliveryLabel(id))}</span>`;
}
function roundResult(n, ids) {
  return (ids?.length && ids.every(id => deliveryLabel(id) === 'Sent') ? 'Sent' : WAITING_LABEL) + ' (' + n + ')';
}
function legacyRound(r) {
  {
    const items = (r.answers || []).map(a => {
      const c = a.comment_id ? findCommentById(a.comment_id) : null;
      const cat = a.category || (c ? commentCategory(c) : 'review');
      const text = roundItemText(a);
      const at = text.indexOf(' → ');
      return { cat, label: at === -1 ? text : text.slice(0, at), answer: at === -1 ? '' : text.slice(at + 3), doc: c ? c.doc : undefined };
    });
    (r.edits || []).forEach(e => items.push({ cat: 'library', label: e.label || e.block_id, answer: 'Edited', block: e.block_id }));
    if (r.note) items.push({ cat: 'review', label: 'General feedback', answer: r.note });
    const n = (r.answers || []).length + (r.edits || []).length;
    return { ts: r.ts, result: roundResult(n, [r.id]), items, n };
  }
}
// Where the last Send got to. av1: said in the header's Send note, which
// already names that Send; the row above the document is gone.
let DELIVERY_NOTE = null;
let deliveredIds = '';
async function loadDelivery() {
  try {
    let data = SUMMARY_DELIVERY;
    if (!HAS_SUMMARY || DOC !== VIEW_DOC || DOC !== 'review' || docBusy) {
      const got = await pollJson('./api/delivery');
      if (!got.ok || got.same) return;
      data = got.data;
    }
    data = data || {};
    SUMMARY_DELIVERY = data;
    let next = null;
    if (data.latest) {
      // Plain words (Chang, 2026-11-01); "accepted" counts as delivered only with the owner's receipt.
      const unconfirmed = 'Saved, not confirmed';
      // #97: a pending Send whose owner session is not running says so.
      const labels = {acknowledged: 'Read by the agent', pending: data.latest.owner_running === false ? "Agent's session not running" : 'Saved, agent not told yet', accepted: data.latest.delivered ? 'Delivered' : unconfirmed, started: 'Agent working on it', uncertain: unconfirmed, superseded: 'Not delivered: the page changed agents'};
      // The technical reason stays in the tooltip, out of the words he reads.
      next = { id: data.latest.id, text: labels[data.latest.state] || data.latest.state, title: data.latest.detail && ['pending', 'uncertain'].includes(data.latest.state) ? data.latest.detail : '' };
    }
    if (JSON.stringify(next) !== JSON.stringify(DELIVERY_NOTE)) { DELIVERY_NOTE = next; if (window.AA) window.AA.changed(); }
    window.AA?.send?.delivery(data.deliveries || []);
    const got = (data.deliveries || []).filter(r => r.delivered).map(r => r.id).join(',');
    const recolour = got !== deliveredIds;
    deliveredIds = got;
    if (recolour && VIEW_DOC) sendCommentCountsToFrame(undefined, undefined, true); // the cards' chips change in place, below
    const roots = [document, frameDoc()].filter(Boolean);
    if (recolour) roots.forEach(root => recolourChips(root));
    const words = roots.flatMap(root => [...root.querySelectorAll('[data-delivery-ids]')])
      .map(label => [label, deliveryLabel(label.dataset.deliveryIds.split(',').filter(Boolean))]).concat(roots.flatMap(root => [...root.querySelectorAll('[data-hist-edit]')]).map(label => [label, editDelivery(label.dataset.histEdit, label.dataset.pending)]))
      .filter(([label, text]) => label.textContent !== text);
    if (!words.length) return;
    const held = holdBoxes(); // on a phone the shorter word takes a line off its row
    words.forEach(([label, text]) => { label.textContent = text; });
    held();
  } catch {}
}

// ── Version rail ─────────────────────────────────────────────────
// final/: each document's versions sit in its own History section
// (#vrail-body-<doc>); a version of a document that is not on screen opens
// that document's tab at that version.
// yvj: one list. Each version's chevron opens what was sent on it and what
// the agent did in response; the separate Sent rounds list is gone.
let HISTORY_SHOWN = null; // the tabs History shows (app/rail.js); null = every tab
// What the agent did on a version's comments: resolved or addressed them.
function versionFolds(value) {
  const key = 'annotate:vfold:' + location.pathname + ':' + (DOC === 'plans' ? 'plan:' + PLAN_ID : DOC);
  try {
    if (value !== undefined) localStorage.setItem(key, JSON.stringify(value));
    return JSON.parse(localStorage.getItem(key) || '{}') || {};
  } catch { return {}; }
}
// #40128: all that History shows comes in one answer, made by the server from one snapshot (history_answer.py). Its states are put
// right in place. Its versions and lines are taken into the list only from a good answer that was asked for at or after something he
// did himself, or that brings a new version; every document on screen takes them in the same step, and a drawing in between shows
// what was taken last. The list keeps its place as far as the browser keeps it.
const HISTORY_PAGE = 20, historyLimit = {}; // the latest 20 versions; Show 20 earlier adds more
const HISTS = {}; // per document and tabs: the newest answer {answer, lines, gone}, the one taken into the list {shown: rows, more, lines, gone, no}, and whether its states are known now
const HIST_ON = new Set(); // the documents History shows
let histTabsOn = ''; // the tabs of the page when History was drawn
let histNo = 0, histFrom = 0, histAct = 0; // the questions have numbers: older answers than histFrom do not count; histAct: the first question after what he did last
let histBusy = false, histAgain = false, histTaking = false;
let histSent = false; // his Send arrived, and no answer has come since
const OWN_SENDS = []; // his Sends of this visit, oldest first {no, id, ts, version, items}: every answer from question `no` on has them, an earlier one perhaps
let histEdits = {}; // {revision of a Library text: whether the Send that took it has arrived}, whatever versions are listed
let histGone = null; // the mark of the withdrawn questions that stand there
const histPane = () => document.getElementById('history-body');
const histTabs = () => HISTORY_SHOWN || ['review', 'library', 'findings', 'plans'];
const pageTabs = () => [...window.AA.TABS.map(t => t.id), ...DOCS].join();
function histOf() {
  const doc = DOC === 'plans' ? 'plan:' + PLAN_ID : DOC, key = [doc, ...histTabs()].join('|');
  return HISTS[key] || (HISTS[key] = { doc, lines: {}, alone: !histTabs().includes(DOC) }); // alone: Library or Findings, with the versions their lines were sent on
}
function historyStarts() { HIST_ON.clear(); histTabsOn = pageTabs(); }
// Asked at every check while History is open, and at once after anything he did. One question at a time, for all that History shows.
async function askHistory() {
  if (histPane().hidden) return;
  histAgain = true;
  if (histBusy) return;
  histBusy = true;
  try {
    while (histAgain) {
      await null; // a drawing under way names all its documents first
      histAgain = false;
      if (HIST_ON.size) await readHistory();
    }
  } finally { histBusy = false; }
}
// A check asks for what History shows. The states of every other answer (History closed, other tabs, another plan) are not known from now on.
function historyCheck() {
  const shown = histPane().hidden ? [] : [...HIST_ON].map(doc => withDoc(doc, histOf));
  Object.values(HISTS).forEach(h => { if (!shown.includes(h)) h.blank = true; });
  askHistory();
}
// After his Send or a Refresh no state is shown until an answer comes that was asked for after it. `sent`: what his Send took is in the list at once.
function historyNews(sent) {
  histFrom = histAct = histNo + 1;
  if (sent) OWN_SENDS.push({ no: histFrom, ...sent });
  Object.values(HISTS).forEach(h => { h.blank = true; });
  if (sent && !histPane().hidden) drawHistory([...HIST_ON]);
  else HIST_ON.forEach(doc => withDoc(doc, () => showKnown(histOf())));
  askHistory();
}
// What is drawn of an answer: the versions, and their lines. Alone, a version is there for its lines only.
function histShape(h, { rows: listed, more, lines }) {
  const rows = JSON.stringify([listed.map(([v, ts, label, once]) => [v, ts, label, once]), more > 0]);
  return [h.alone ? '' : rows, rows + JSON.stringify(Object.entries(lines).map(([v, x]) => [v, x.next, x.sends.map(s => [s.ts, s.n, s.items.map(it => it.slice(0, 3))]), x.closed.map(c => c.slice(0, 2))]))];
}
// He opened History, changed the tab, picked a version or saved something: an answer asked for from now on is taken whole.
function historyActed() { histAct = histNo + 1; askHistory(); }
// Drawn again though he did nothing: what waits in History goes on waiting.
function notHisAct(draw) { const act = histAct; draw(); histAct = act; }
function drawHistory(parts) {
  histTaking = true;
  try { window.AA.rail.renderHistory(parts); } finally { histTaking = false; }
}
async function readHistory() {
  const no = ++histNo, asks = [...HIST_ON].map(doc => withDoc(doc, () => {
    const h = histOf();
    return { doc, h, body: { doc: h.doc, tabs: histTabs(), viewed: CURRENT_VERSION, rows: historyLimit[DOC] || HISTORY_PAGE,
      have: Object.fromEntries(Object.entries(h.lines).map(([v, x]) => [v, x.mark])), withdrawn: h.gone?.mark, mark: h.answer?.mark } };
  }));
  const all = await fetch(apiUrl('./api/history/now' + authorQuery()), { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: AbortSignal.timeout(10000),
    body: JSON.stringify({ asks: asks.map(a => a.body) }) }).then(r => r.ok ? r.json() : r.status === 404 ? { answers: [] } : null).catch(() => null);
  if (no < histFrom || asks.some(({ doc, body }) => withDoc(doc, () => CURRENT_VERSION !== body.viewed))) { histAgain = true; return; }
  asks.forEach(({ h, body }, i) => {
    const got = all?.answers[i], ok = got && !got.error;
    h.failed = h.blank = !ok; // what stands there may be old
    h.moved = !!all && !got; // a server from before this question (a roll back), or the plan is gone
    if (!ok) return;
    h.viewed = body.viewed;
    histSent = false;
    if (got.same) return;
    Object.assign(h, { answer: got, gone: got.withdrawn.items ? got.withdrawn : h.gone,
      lines: Object.fromEntries(Object.entries(got.lines).map(([v, x]) => [v, x.sends ? x : h.lines[v]])) });
    if (h.doc === 'review') histEdits = got.edits;
  });
  const shown = asks.filter(({ doc, h }) => HIST_ON.has(doc) && withDoc(doc, histOf) === h); // else he looks at other tabs or another plan by now
  // Good, and the first since he did something (a document whose answer failed keeps that for its next good one), or with a new version.
  const good = shown.filter(({ h }) => !h.failed), now = h => ({ rows: h.answer.rows, more: h.answer.more, lines: h.lines });
  if (good.some(({ h }) => !h.shown || no >= histAct && h.shown.no < histAct || histShape(h, h.shown)[0] !== histShape(h, now(h))[0])) {
    const parts = new Set();
    good.forEach(({ doc, h }) => {
      const was = h.shown, next = histShape(h, now(h));
      if (!was || OWN_SENDS.some(s => s.no > was.no) || histShape(h, was).some((x, i) => x !== next[i])) parts.add(doc);
      h.shown = { ...now(h), gone: h.gone, no };
      if (h.gone.mark !== histGone) parts.add('withdrawn');
    });
    if (parts.size) drawHistory([...parts]);
  }
  shown.forEach(({ doc, h }) => withDoc(doc, () => { drawHistStates(h); sayHistory(h); }));
}
// States that are not known now are blank in their room.
function showKnown(h) {
  document.getElementById('vrail-body-' + DOC).classList.toggle('is-blank', !!h.blank);
  if (DOC === 'review') histPane().classList.toggle('is-blank', !h.answer || !!h.blank);
}
// The states alone, in place.
function drawHistStates(h) {
  showKnown(h);
  if (!h.answer) return;
  const body = document.getElementById('vrail-body-' + DOC);
  const put = (el, html) => { if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; } };
  const rows = new Map(h.answer.rows.map(r => [r[0], r]));
  body.querySelectorAll('.vitem').forEach(el => {
    const r = rows.get(el.dataset.version);
    if (!r) return;
    put(el.querySelector('.vrow-dots'), histDot(r));
    put(el.querySelector('.vrow-end'), histCount(r));
  });
  const chips = new Map(Object.values(h.lines).flatMap(x => [...x.sends.flatMap(s => s.items.map(it => it.slice(2))), ...x.closed.map(([id, , ...chip]) => [id, ...chip])])
    .filter(c => c.length).map(c => [c[0], histChip(...c)]));
  body.querySelectorAll('[data-hist-chip]').forEach(el => {
    const chip = chips.get(el.dataset.histChip);
    el.style.visibility = chip ? '' : 'hidden'; // reopened elsewhere: its line goes with the next redraw
    if (chip) put(el, chip);
  });
  histPane().querySelectorAll('[data-hist-edit]').forEach(el => { const says = editDelivery(el.dataset.histEdit, el.dataset.pending); if (el.textContent !== says) el.textContent = says; });
}
// One read, so one place that says it failed: over the top of the list, where it moves nothing.
function sayHistory(h) {
  const note = document.getElementById('hist-note');
  const bad = [...HIST_ON].map(doc => withDoc(doc, histOf)).filter(x => x.failed && x.answer);
  const text = !bad.length ? '' : (histSent ? 'Your Send arrived. ' : '') + (bad.some(x => x.moved) ? reloadLine('its History')
    : histSent ? 'History is loading again…' : 'The current state could not be loaded. Trying again…');
  if (note.dataset.html !== text) note.innerHTML = (note.dataset.html = text) && `<div>${text}</div>`;
  const body = document.getElementById('vrail-body-' + DOC), more = body.querySelector('.vrail-more'), empty = body.querySelector('.vrail-empty[role]');
  if (more) more.disabled = false;
  if (more && h.failed && h.answer.rows.length < (historyLimit[DOC] || 0)) more.textContent = 'Could not be loaded. Try again';
  if (!empty || !h.failed) return;
  if (h.moved) empty.outerHTML = reloadLine('its History');
  else empty.textContent = histSent ? 'Your Send arrived. History is loading again…' : 'The versions could not be loaded. Trying again…';
}
function withdrawnQuestions() {
  const gone = [...HIST_ON].map(doc => withDoc(doc, histOf).shown?.gone).find(Boolean);
  histGone = gone?.mark;
  return gone?.items || [];
}
// Whether the Send that took a Library edit has arrived; `pending`: none had, when the page read the Library. Outside History the page knows its latest Send alone.
function editDelivery(id, pending) {
  return histEdits[id] ? 'Sent' : pending && !(id in histEdits) ? 'not sent yet' : deliveryLabel(((HISTORY_DATA?.rounds || []).find(r => (r.edits || []).some(e => e.revision_id === id)) || {}).id);
}
const editDeliveryHtml = (id, pending) => `<span data-hist-edit="${escAttr(id)}"${pending ? ' data-pending="1"' : ''}>${esc(editDelivery(id, pending))}</span>`;
// mme (Chang, card #78): each item once: what you answered, and as its chip where it stands now.
function histChip(id, words, colour) {
  const c = findCommentById(id); // words of his that have not gone out are known here alone
  const st = pageReadOnly() ? '' : c && c.status !== 'archived' && (strandedSay(c) || replyDraft(c)) ? 'pending' : colour;
  return `<span class="vact-chip${st ? ' is-' + st : ''}">${esc(words)}</span>`;
}
const histDot = ([, , , , , needs, waits]) => waits > 0 && !needs ? '<span class="vrow-dot-hollow" title="Your comments awaiting agent"></span>' : '<span class="vrow-dot"></span>';
const histCount = ([v, , , , stamp, needs]) => (hasNewContent(v, stamp) ? '<span class="vrow-new" title="Content updated since your last visit">↑NEW</span>' : '')
  + (needs > 0 ? `<span class="badge badge-error badge-xs vrow-badge">${needs}</span>` : '');
const histState = (cls, html) => `<span class="${cls}" data-html="${escAttr(html)}">${html}</span>`;
const histChipAt = chip => chip.length ? ` <span data-hist-chip="${escAttr(chip[0])}" data-html="${escAttr(histChip(...chip))}">${histChip(...chip)}</span>` : '';
function versionActivityHtml(x) {
  const tag = (cat) => cat !== DOC && window.AA && window.AA.rail ? window.AA.rail.tagHtml(cat) + ' ' : '';
  const nextHtml = x.next ? ` · next: ${esc(x.next)}` : '';
  const sent = x.sends.map((s, i) => `<div class="vact-block">
      <div class="vact-head">You sent ${s.n} · ${esc(fmtTs(s.ts))}${i === x.sends.length - 1 ? nextHtml : ''}</div>
      <ul>${s.items.map(([cat, text, ...chip]) => `<li>${tag(cat)}${esc(text)}${histChipAt(chip)}</li>`).join('')}</ul>
    </div>`).join('');
  // With no round on this version, only these (activity needs one or the other).
  return sent + (x.closed.length ? `<div class="vact-block vact-agent">
      <div class="vact-head">${x.sends.length ? 'Also closed by the agent' : 'Closed by the agent' + nextHtml}</div>
      <ul>${x.closed.map(([id, text, ...chip]) => `<li>${esc(text)}${histChipAt([id, ...chip])}</li>`).join('')}</ul>
    </div>` : '');
}
// What the list shows: the answer taken last, and his Sends since then, as the page itself knows them. Null when neither is there.
function histList(h) {
  const { rows, more, lines, no } = h.shown || { rows: [], more: 0, lines: {}, no: 0 }, list = { rows: [...rows], more, lines: { ...lines } };
  const here = it => histTabs().includes(it.cat) && (it.cat === DOC ? DOC !== 'plans' || !it.doc || it.doc === h.doc : DOC === 'review' && !window.AA.isDoc(it.cat));
  const versions = META.history?.length ? META.history : DOC === 'plans' && PLANS.find(p => p.id === PLAN_ID)?.history || []; // the list of plans has them, also when the plan is late
  const cards = Object.fromEntries(Object.entries(NUM_MAP).map(([id, n]) => [n, id])), order = versions.map(v => v.version);
  const there = new Set(Object.values(lines).flatMap(x => x.sends.map(s => s.id)));
  for (const s of OWN_SENDS.filter(s => s.no > no && !(s.id && there.has(s.id)))) {
    const items = s.items.filter(here).map(it => {
      const c = findCommentById(cards[(/^#(\d+(?:·\d+)?) · /.exec(it.label || '') || [])[1]]);
      return [it.cat, it.label + (it.answer ? ' → ' + it.answer : ''), ...(c ? [c.id, statusLabel(c, classify(c)), numState(c)] : [])];
    });
    const dated = versions.filter(v => tsOf(v.ts) <= tsOf(s.ts)).sort((a, b) => tsOf(a.ts) - tsOf(b.ts)); // a plan's lines go under the revision of their time
    const version = DOC === 'review' ? s.version : dated.pop()?.version;
    if (!items.length || !order.includes(version)) continue;
    const at = list.rows.findIndex(r => r[0] === version), x = list.lines[version], has = new Set(items.map(it => it[2]));
    if (at !== -1) list.rows[at] = [...list.rows[at].slice(0, 7), true];
    else { // Library or Findings alone, or nothing read yet
      const v = versions[order.indexOf(version)], below = list.rows.findIndex(r => order.indexOf(r[0]) < order.indexOf(version));
      list.rows.splice(below === -1 ? list.rows.length : below, 0, [version, v.ts, v.label, true, null, 0, 0, true]);
    }
    list.lines[version] = { next: null, sends: [...(x?.sends || []), { ts: s.ts, n: items.length, items }], closed: (x?.closed || []).filter(c => !has.has(c[0])) };
  }
  return h.shown || list.rows.length ? list : null;
}
function renderVersionRail(shown) {
  const body = document.getElementById('vrail-body-' + DOC);
  if (!body) return;
  if (shown !== undefined) HISTORY_SHOWN = shown;
  // Built when History is opened, never while it is hidden.
  if (body.closest('[hidden]')) { if (DOC === VIEW_DOC) renderVersionBanner(); return; }
  if (!histTaking) historyActed();
  if (shown === undefined && HIST_ON.has(DOC)) return drawHistory([DOC]); // not from renderHistory, which also sets how much of the list shows
  HIST_ON.add(DOC);
  const doc = DOC, h = histOf();
  if (h.viewed !== CURRENT_VERSION) h.blank = true; // some states belong to the version on screen
  h.viewed = CURRENT_VERSION;
  showKnown(h);
  const list = histList(h);
  if (!list) {
    if (!body.querySelector('.vrail-empty[role]')) body.innerHTML = '<div class="vrail-empty" role="status">Loading the versions…</div>';
    if (DOC === VIEW_DOC) renderVersionBanner();
    return 1; // not known yet: the section stays
  }
  // After "Show 20 earlier" the cursor goes to the first new row, unless he has gone somewhere else meanwhile.
  const at = document.activeElement, follows = !at || at === document.body || body.contains(at) && at.classList.contains('vrail-more');
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest('#vrail-body-' + doc + ' .vitem');
  const focusedVersion = focused ? focused.dataset.version : null;
  const focusedToggle = focused && document.activeElement.classList.contains('vrow-toggle');
  // The keyboard hint belongs to the document on screen only, as in final/.
  const hint = body.parentNode.querySelector('.unified-history-hint');
  if (hint) hint.hidden = doc !== VIEW_DOC;
  const { rows: history, more: left, lines } = list;
  if (!history.length) {
    body.innerHTML = '<div class="vrail-empty">No versions found</div>';
    return 0;
  }
  const folds = versionFolds();
  // Library or Findings alone: only the versions their lines were sent on.
  const sentOnly = h.alone;
  // mme: the latest round's items show without a tap.
  const latestRound = (history.find(([v]) => lines[v]?.sends.length) || [])[0];
  const says = body.querySelector('.vrail-empty[role]')?.outerHTML || '<div class="vrail-empty" role="status">Loading the versions…</div>'; // under his own Sends, until the first answer
  body.innerHTML = history.map(row => {
    const [version, ts, label, once, , , , activity] = row;
    const open = activity && (version in folds ? folds[version] : sentOnly || version === CURRENT_VERSION || version === latestRound);
    const pid = 'vact-' + doc + '-' + version;
    const isCur = version === CURRENT_VERSION;
    const toggleHtml = activity
      ? `<button type="button" class="btn btn-ghost btn-xs btn-square vrow-toggle" aria-expanded="${open}" aria-controls="${escAttr(pid)}" aria-label="What was sent and done on ${escAttr(version)}" title="What was sent and done on ${escAttr(version)}">${ico('chevRight')}</button>`
      : '';
    // mme: an agent label shared by many versions ("Round 19:00Z") tells them apart no better than nothing; every row carries its own time.
    return `<div class="vitem" role="listitem" data-version="${escAttr(version)}">
      <div class="vitem-row">
        <button type="button" aria-current="${isCur ? 'page' : 'false'}" class="vrow ${isCur ? 'current' : ''}" data-version="${escAttr(version)}" title="${escAttr(label || '')}">
          ${histState('vrow-dots', histDot(row))}
          <span class="vrow-label">${esc(version)}${label && once ? ' &middot; ' + esc(label) : ''}</span>
          ${ts ? `<span class="vrow-time">${esc(fmtTs(ts))}</span>` : ''}
          ${histState('vrow-end', histCount(row))}
        </button>
        ${toggleHtml}
      </div>
      ${activity ? `<div class="vact" id="${escAttr(pid)}"${open ? '' : ' hidden'}>${versionActivityHtml(lines[version])}</div>` : ''}
    </div>`;
  }).join('') + (h.shown ? '' : says) + (left ? `<button type="button" class="btn btn-ghost btn-xs vrail-more">Show ${Math.min(HISTORY_PAGE, left)} earlier</button>` : '');
  const more = body.querySelector('.vrail-more');
  if (more) more.addEventListener('click', () => {
    historyLimit[doc] = history.length + HISTORY_PAGE;
    h.focusAt = history.length;
    more.disabled = true;
    more.textContent = 'Loading…';
    askHistory();
  });
  Array.from(body.querySelectorAll('.vrow')).forEach(row => {
    row.addEventListener('click', () => {
      if (doc !== VIEW_DOC) { if (window.AA) window.AA.go({ view: doc, v: row.dataset.version }); return; }
      switchVersion(row.dataset.version);
      // Phone: the sheet covers the document; show the version just picked.
      if (isMobileLayout()) setMobileSheetOpen(false);
    });
  });
  Array.from(body.querySelectorAll('.vrow-toggle')).forEach(btn => {
    btn.addEventListener('click', () => {
      const open = btn.getAttribute('aria-expanded') !== 'true';
      btn.setAttribute('aria-expanded', String(open));
      document.getElementById(btn.getAttribute('aria-controls')).hidden = !open;
      withDoc(doc, () => versionFolds(Object.assign(versionFolds(), { [btn.closest('.vitem').dataset.version]: open })));
    });
  });
  // U-14: Up/Down/Home/End move between the versions; one version (and its
  // chevron) is in the Tab order, not every chevron in the list.
  const rows = [...body.querySelectorAll('.vrow')];
  const rove = (to) => rows.forEach(x => {
    x.tabIndex = x === to ? 0 : -1;
    const toggle = x.parentNode.querySelector('.vrow-toggle');
    if (toggle) toggle.tabIndex = x.tabIndex;
  });
  rove(rows.find(r => r.dataset.version === CURRENT_VERSION) || rows[0]);
  rows.forEach(r => {
    r.addEventListener('keydown', e => {
      let n = rows.indexOf(r);
      if (e.key === 'ArrowDown') n++;
      else if (e.key === 'ArrowUp') n--;
      else if (e.key === 'Home') n = 0;
      else if (e.key === 'End') n = rows.length - 1;
      else return;
      e.preventDefault();
      const next = rows[Math.max(0, Math.min(rows.length - 1, n))];
      rove(next);
      next.focus();
    });
  });
  const restore = focusedVersion && !document.getElementById('history-body').hidden && (!isMobileLayout() || isMobileSheetOpen()) && rows.find(r => r.dataset.version === focusedVersion);
  if (restore) {
    rove(restore);
    const toggle = focusedToggle && restore.parentNode.querySelector('.vrow-toggle');
    (toggle || restore).focus({ preventScroll: true }); // the answer may be late, and he has scrolled on
  }
  if (h.focusAt && rows[h.focusAt]) { if (follows) rows[h.focusAt].focus({ preventScroll: true }); h.focusAt = 0; }
  if (h.shown) drawHistStates(h); // a newer answer may know them, though its lines wait
  if (doc === VIEW_DOC) renderVersionBanner();
  return rows.length;
}
// The header's refresh button (Chang #54, #136). (a) Nothing newer, nothing
// new: a plain icon; a tap reloads the same version. (b) A newer version: its
// name in plain text. (c) New feedback or questions: a red border and their
// count. (d) The newer version fixes the one on screen: "fix" in orange.
function setFresh(n, newer, fix) {
  const btn = document.getElementById('aa-fresh');
  const set = (cls, text) => { const el = btn.querySelector(cls); el.hidden = !text; el.textContent = text || ''; };
  set('.aa-fresh-n', n ? String(n) : '');
  set('.aa-fresh-v', newer || '');
  set('.aa-fresh-fix', newer && fix ? 'fix' : '');
  btn.classList.toggle('is-waiting', !!n);
  const parts = [];
  if (newer) parts.push((fix ? newer + ' fixes this version' : 'Latest is ' + newer));
  if (n) parts.push(n + (n === 1 ? ' new item' : ' new items'));
  const say = parts.length ? parts.join(' · ') + '. Tap to show.' : 'Reload this version';
  btn.title = say;
  btn.setAttribute('aria-label', say);
  btn.dataset.state = n ? 'new' : newer ? 'newer' : 'idle';
}
function renderVersionBanner() {
  const latest = (DOC === 'review' && LIVE?.current_version) || latestVersion();
  const newer = latest && CURRENT_VERSION !== latest ? latest : '';
  const w = waitingChanges();
  const fix = !!newer && (META.history || []).some(h => h.fixes === CURRENT_VERSION);
  setFresh(w.questions + w.cards, newer, fix);
}
// One tap: check now, then show what waits: the latest version, the new
// cards, or this version again. Typed text is kept (v9o drafts).
let pollNow = async () => {};
let freshFor = null; // the document of the last tap: one opened during the check is left alone
async function freshTap() {
  freshFor = typedDoc(VIEW_DOC);
  window.AnnotateTyped?.pressed();
  const btn = document.getElementById('aa-fresh');
  if (btn.classList.contains('is-checking')) return;
  btn.classList.add('is-checking');
  historyNews();
  const named = btn.querySelector('.aa-fresh-v').textContent; // a version the page may not have yet
  const known = () => named === latestVersion() || (META.history || []).some(h => h.version === named);
  try { await pollNow(named && VIEW_DOC && !withDoc(VIEW_DOC, known)); } finally { btn.classList.remove('is-checking'); }
  if (!histPane().hidden && pageTabs() !== histTabsOn) window.AA.rail.renderHistory(); // a tab came or went
  if (typedDoc(VIEW_DOC) !== freshFor) return;
  if (!VIEW_DOC) return;
  withDoc(VIEW_DOC, () => {
    const latest = latestVersion();
    if (latest && CURRENT_VERSION !== latest) { switchVersion(latest); window.AnnotateTyped?.refreshed(); return; }
    const w = waitingChanges();
    applyLive();
    renderAll();
    document.dispatchEvent(new CustomEvent('annotate:store'));
    if (w.questions || w.cards || !CURRENT_VERSION) return;
    // (a): this version again, at the same place.
    const frame = document.getElementById('content-frame');
    const y = frame.contentWindow ? frame.contentWindow.scrollY : 0;
    frame.addEventListener('load', () => frame.contentWindow.scrollTo(0, y), { once: true });
    loadIframe(CURRENT_VERSION);
  });
}
// (The phone header's version <select> is gone: History is the one version
// picker on every layout — B3.)

function switchVersion(v) {
  if (!v || v === CURRENT_VERSION) return;
  applyLive(); // picking a version shows everything the polls brought
  CURRENT_VERSION = v;
  loadIframe(v);
  // final/: the version is part of the page's hash (#view=plans&v=v5), since
  // one URL holds several documents.
  if (window.AA) window.AA.noteVersion(DOC, v);
  renderAll();
  // v9o: one general-feedback draft per document; it goes with the version
  // on screen at Send.
  const gf = document.getElementById('gf-ta');
  if (gf) gf.value = DRAFTS.gf || '';
  renderGeneralFeedback();
  updateSendState();
  document.dispatchEvent(new CustomEvent('annotate:store'));
}

function loadIframe(v) {
  ANCHOR_ORDER = {};
  const frame = document.getElementById('content-frame');
  frame.dataset.doc = DOC;
  frame.dataset.version = v;
  const doc = DOC;
  frame.onload = () => {
    if (doc !== 'review') return;
    if (DOC === 'review') updateProjectTitle();
  };
  frame.src = doc === 'plans'
    ? './plans/' + encodeURIComponent(PLAN_ID) + '/' + encodeURIComponent(v) + '.html'
    : './content?v=' + encodeURIComponent(v);
}

// ── Drawer ───────────────────────────────────────────────────────
function esc(s) {
  s = String(s == null ? '' : s);
  return /[&<>"]/.test(s) ? s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;') : s;
}
function escAttr(s) { s = esc(s); return s.indexOf("'") === -1 ? s : s.replace(/'/g, '&#39;'); }
function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : '';
  } catch { return ''; }
}
// Escaped text with issue ids as links: ids the agent listed in
// PROJECT.issue_links (any tracker), and ids on the project's board
// (PROJECT.board, e.g. agent-annotate-w6e.4), which open that issue there.
const ISSUE_ID_RE = /(?<![A-Za-z0-9_.-])[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+(?:\.[0-9]+)*(?![A-Za-z0-9_-])/g;
function boardIssueUrl(id) {
  const b = PROJECT.board;
  if (!b || !b.prefix || id.indexOf(b.prefix + '-') !== 0 || !/^[a-z0-9]+(?:\.[0-9]+)*$/.test(id.slice(b.prefix.length + 1))) return '';
  const url = safeHttpUrl(b.url);
  return url ? url + (url.indexOf('?') === -1 ? '?' : '&') + 'bead=' + encodeURIComponent(id) : '';
}
function issueUrl(id) {
  const links = PROJECT.issue_links || {};
  const raw = Object.prototype.hasOwnProperty.call(links, id) ? links[id] : null;
  return (typeof raw === 'string' && !/[\\\u0000- \u007f]/.test(raw) && safeHttpUrl(raw)) || boardIssueUrl(id);
}
function ticketsHTML(value) {
  const text = String(value == null ? '' : value);
  let html = '', offset = 0;
  for (const match of text.matchAll(ISSUE_ID_RE)) {
    const id = match[0];
    const url = issueUrl(id);
    if (!url) continue;
    html += esc(text.slice(offset, match.index)) +
      `<a class="ticket-link" href="${escAttr(url)}" target="_blank" rel="noopener noreferrer" title="Open ${escAttr(id)}">${esc(id)}</a>`;
    offset = match.index + id.length;
  }
  return html + esc(text.slice(offset));
}
// One formatter per task: toLocaleString with options builds one per call (40 µs).
// It is dropped when the task ends, so the next draw follows a new time zone.
let tsFormat = null;
function fmtTs(iso) {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    if (isNaN(d)) return 'Invalid Date'; // as toLocaleString says it
    if (!tsFormat) {
      tsFormat = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      queueMicrotask(() => { tsFormat = null; });
    }
    return tsFormat.format(d);
  } catch { return String(iso).slice(0, 16).replace('T', ' '); }
}

// A human section name, or '' — raw anchor ids (d:q19, s:…, tbl:…) are
// internal addresses and never shown beside the #N badge.
function anchorLabel(c) {
  return (c.anchor_label && c.anchor_label !== c.anchor_id) ? c.anchor_label : '';
}
// The IMG id of the image a comment was placed on (adapter.js viewerComment).
function imageTag(target) {
  const id = target && target.image;
  return typeof id === 'string' && /^[0-9A-F]{4,64}$/.test(id) ? 'IMG ' + id : '';
}

// Drawer scope: null = every version ("All versions" toggle on), else the
// version currently shown in the iframe.
function drawerScope() {
  // B3: no "All versions" toggle; other versions are opened from History.
  return CURRENT_VERSION;
}
// Every stored verdict answers a card. `comment` is the free-text answer;
// a reviewer's reply on an unanswered card is recorded as one by the server.
function isAnswerVerdict(v) {
  return !!v;
}
function decisionAnswer(c) {
  const d = c && c.decision;
  return (d && isAnswerVerdict(d.verdict) && !d.discarded_at) ? d : null; // x2s0: one he discarded answers nothing
}
// F9: an UNRESOLVED decision card must never disappear behind the version
// filter. After a republish the reviewer lands on vN while the agent's open
// questions were posed on v1; hiding them read as "where are the decision
// options?". Such cards are always listed (origin version chip still shown)
// and always get a pin/strip on the version being viewed. Resolved and plain
// comments keep the normal per-version scope.
// Answer later: the server remembers it (comments.json); answering clears it.
function isSetAside(c) {
  return !!(c && c.answer_later) && isUnresolvedDecision(c);
}
async function setAnswerLater(id, on) {
  if (!storedComment(id)) return;
  const was = storedComment(id).answer_later;
  const key = 'later:' + id;
  delete DOC_CARD.open[id];
  addPendingEdit(key, () => { const c = storedComment(id); if (c) c.answer_later = on ? { ts: new Date().toISOString() } : undefined; });
  renderAll();
  let ok = false;
  await settlePending((async () => {
    try {
      const r = await fetch(apiUrl('./api/comments/' + encodeURIComponent(id) + '/answer-later' + authorQuery()), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: !!on }) });
      ok = r.ok;
    } catch {}
  })());
  pendingEdits.delete(key);
  if (!ok) {
    const c = storedComment(id);
    if (c) c.answer_later = was;
    setSendNote(on ? 'Could not set this question aside. Try again.' : 'Could not move this question back. Try again.', 'is-error', 4000);
  }
  refreshStore(id);
}
function isUnresolvedDecision(c) {
  return !!(c && c.decision_request && !c.withdrawn && !decisionAnswer(c) &&
    c.status !== 'archived' && c.status !== 'resolved_in_version' &&
    c.status !== 'addressed_by_agent');
}
// The prompt as shown: a legacy "Q10 …" prefix repeats the #10 badge, so it
// is dropped when it matches. One number per item.
function displayPrompt(c) {
  const p = (c && c.decision_request && c.decision_request.prompt) || '';
  const n = NUM_MAP[c.id];
  const m = p.match(/^\s*(?:Q|#)\s*(\d+)[\s:.\-—–]*/i);
  return (m && n && Number(m[1]) === n) ? p.slice(m[0].length) : p;
}
// One number chip everywhere, on the right; its colour is the item's state
// (Chang #123, #136): red needs you, orange answered but not sent (it
// replaces the Pending chip), yellow the agent has it (sent, and the owner's
// receipt came back) and has not addressed it, light green addressed, grey otherwise.
const ADDRESSED = ['addressed_by_agent', 'resolved_in_version', 'user_confirmed'];
function numState(c) {
  const s = sectionOf(c), d = decisionAnswer(c);
  if (s === 'archived') return '';
  if (s === 'ready' || (d && d.pending)) return 'pending';
  if (s === 'needs' || s === 'later') return 'needs';
  if (ADDRESSED.includes(c.status)) return 'done';
  const sent = (d && d.delivery_id) || c.delivery_id;
  return sent && deliveryLabel(sent) === 'Sent' ? 'working' : '';
}
const NUM_STATE_TEXT = { needs: 'needs you', pending: 'answered, not sent yet', working: 'the agent has it', done: 'addressed' };
function numChipHtml(c, cls) {
  const n = NUM_MAP[c.id], st = numState(c);
  if (!n) return '';
  // #172: no separate unread dot; the chip names it for screen readers.
  const unread = readStateOf(c) !== 'read' ? ', unread' : '';
  // Colour is never the only signal: the state is in its name and tooltip.
  return `<span class="${cls}${st ? ' is-' + st : ''}" data-num-for="${escAttr(c.id)}"${st || unread ? ` role="img" aria-label="#${n}${st ? ', ' + NUM_STATE_TEXT[st] : ''}${unread}"` : ''}${st ? ` title="${NUM_STATE_TEXT[st][0].toUpperCase() + NUM_STATE_TEXT[st].slice(1)}"` : ''}>#${n}</span>`;
}
// A receipt arriving turns a sent item's chip yellow where it stands; nothing else re-renders.
function recolourChips(root, chips = '[data-num-for]') {
  withIdIndex(() => root.querySelectorAll(chips).forEach(chip => {
    const c = findCommentById(chip.dataset.numFor);
    if (!c) return;
    const st = numState(c), cls = chip.className.replace(/\s*is-(needs|pending|working|done)\b/g, '') + (st ? ' is-' + st : '');
    if (chip.className === cls) return;
    chip.className = cls;
    if (st) {
      chip.setAttribute('role', 'img');
      chip.setAttribute('aria-label', '#' + NUM_MAP[c.id] + ', ' + NUM_STATE_TEXT[st] + (readStateOf(c) !== 'read' ? ', unread' : ''));
      chip.title = NUM_STATE_TEXT[st][0].toUpperCase() + NUM_STATE_TEXT[st].slice(1);
    } else ['role', 'aria-label', 'title'].forEach(a => chip.removeAttribute(a));
  }));
}
// Cards that follow the reviewer to whichever version is on screen: open
// questions, plus verdicts still pending in the current round (so the
// "Pending — not sent" chip and "Send now" stay reachable until submit).
function followsViewer(c) {
  return isUnresolvedDecision(c) || isRoundPending(c);
}
// True when the card belongs on the version being viewed: its own version,
// or any version while it follows the viewer.
function onCurrentVersion(c) {
  return c.version === CURRENT_VERSION || followsViewer(c);
}
function inScope(c) {
  const scope = drawerScope();
  return !scope || c.version === scope || followsViewer(c) || needsReviewer(c);
}
// Version the chrome should scroll/pin for: an unresolved card carried over
// from an older version is located on the CURRENT document (its anchor id
// is expected to survive a republish), not by switching back to its origin.
function gotoVersionFor(c) {
  if (isNewerThanViewed(c)) return c.version;
  return followsViewer(c) ? CURRENT_VERSION : c.version;
}
// Position in the published history, so any version label orders correctly.
// One lookup table per history list (META.history is replaced, never edited):
// Earlier feedback asks twice per card, 12k cards × 2,365 versions on FLD.
let versionPositions = { history: null, at: null };
function versionIndex(v) {
  const history = META.history || [];
  if (versionPositions.history !== history) {
    const at = new Map();
    for (let i = history.length - 1; i >= 0; i--) at.set(history[i].version, i); // first match wins, as findIndex
    versionPositions = { history, at };
  }
  const i = versionPositions.at.get(v);
  return i === undefined ? -1 : i;
}
// A card posed on a version published after the one being viewed.
function isNewerThanViewed(c) {
  const at = versionIndex(c.version), viewing = versionIndex(CURRENT_VERSION);
  return at !== -1 && viewing !== -1 && at > viewing;
}

// ── Sections (B2) and counts (B1) ────────────────────────────────────
// Four sections replace the chip filters, "Mark all read" and the per-card
// status pill: Needs you · Ready to send · Waiting on agent · Done (plus
// Archived at the bottom when there is any).
// mme (Chang, card #78): Needs you comes first, Answer later under it.
const SECTION_ORDER = ['needs', 'later', 'ready','waiting', 'done', 'earlier', 'archived'];
const SECTION_LABEL = { later: 'Answer later', needs: 'Needs you', ready: 'Ready to send', waiting: 'Waiting on agent', done: 'Done', earlier: 'Earlier feedback', archived: 'Archived' };
function sectionOpen(k) {
  return Object.prototype.hasOwnProperty.call(SECTION_OPEN, k) ? !!SECTION_OPEN[k] : !!SECTION_DEFAULT_OPEN[k];
}
function setSectionOpen(k, open) {
  SECTION_OPEN[k] = !!open;
  // #40128: Earlier feedback reads and draws every old card, so it is open for this visit only.
  try { localStorage.setItem('annotate:sections', JSON.stringify({ ...SECTION_OPEN, earlier: undefined })); } catch {}
}
// A reviewer's own comment or reply that has not gone to the agent yet.
function userNeedsSend(c) {
  return needsPush(c);
}
// A1: text typed in an unanswered card's comment box, with no option
// picked, is that card's answer once Send is pressed.
function sayDraft(c) {
  return (DRAFTS['say:' + c.id] || '').trim();
}
function replyDraft(c) {
  return (DRAFTS[c.id] || '').trim();
}
// Reissued questions keep their number. Follow the draft forward within this
// document, only to the same question (em5q): `c` is the card as it was when
// the words were taken; without a question on either side, they stay with it.
function feedbackTarget(c) {
  const current = projectedVersion();
  const source = versionIndex(c.version);
  if (!c.number || source < 0 || versionIndex(current) <= source) return c;
  return flattenAll(false).find(next => next.number === c.number &&
    next.version === current && !next.withdrawn && next.status !== 'archived' &&
    questionKey(c) && questionKey(next) === questionKey(c)) || c;
}
// The server's _same_question: prompt, options (id, label, consequence, any order), consequences, item and catalog.
function questionKey(c) {
  const dr = c.decision_request || {};
  const options = (dr.options || []).map(o => JSON.stringify(o && typeof o === 'object' ? [o.id, o.label, o.consequence] : o)).sort();
  // em5q Q1: objects stay objects (keys in one order), so they never read as arrays.
  const sorted = (k, v) => v && typeof v === 'object' && !Array.isArray(v) ? Object.fromEntries(Object.keys(v).sort().map(x => [x, v[x]])) : v;
  return String(dr.prompt || '').trim() && JSON.stringify([String(dr.prompt).trim(), options, dr.consequences, dr.item_id, dr.catalog], sorted);
}
// Clear a card's comment draft everywhere it is shown (rail, summary, body
// strip), so a re-render cannot read the old text back out of a box. em5q:
// only while the draft is exactly the `sent` text; changed in any way, it all
// stays. A box still showing older text is behind the draft: it clears too.
function clearSayDraft(id, sent, drafts = DRAFTS) {
  if (!sent || (drafts['say:' + id] || '') !== sent) return;
  setDraft('say:' + id, '', drafts);
  if (latestDrafts(drafts)['say:' + id]) return; // other words stand in the box since
  for (const doc of [document, frameDoc()]) {
    doc?.querySelectorAll('[data-decision-say-ta="' + cssEsc(id) + '"]').forEach(ta => { ta.value = ''; syncSayHint(ta); });
  }
}
// P1: text typed while an answered card's Change is open (on the card or in
// the Send summary) is that card's new answer at Send, as on an open card.
function hasSayDraft(c) {
  return isUnresolvedDecision(c) && sayIsNew(c);
}
// Change opens with the saved words in the box; only different text is new.
function sayIsNew(c) {
  const d = decisionAnswer(c);
  return !!sayDraft(c) && sayDraft(c) !== String((d && d.text) || '').trim();
}
// Text typed on a question the agent then answered, withdrew or replaced.
// The card keeps showing it, and Send posts it as a reply (Chang lost these
// as the orchestrator loaded new cards, 2026-10-30).
function strandedSay(c) {
  return sayIsNew(c) && !hasSayDraft(c) && c.status !== 'archived';
}
function strandedSayHtml(c) {
  return `<div class="decision-stranded">
    <div class="decision-feedback">${esc((decisionHint[c.id]?.error && decisionHint[c.id].msg) || 'This card changed while you were typing.')} Your text is kept and goes as a reply when you send.</div>
    <textarea class="textarea textarea-sm decision-say-ta" data-decision-say-ta="${escAttr(c.id)}" rows="2" aria-label="Your reply on #${NUM_MAP[c.id] || ''}"></textarea>
  </div>`;
}
function isChangingAnswer(c) {
  return !!(c && (decisionChanging[c.id] || sumEditing === c.id) && canChangeAnswer(c));
}
function sectionOf(c) {
  if (pageReadOnly()) return 'archived';
  if (c.status === 'archived') return 'archived';
  if (isRoundPending(c) || userNeedsSend(c) || strandedSay(c) || replyDraft(c)) return 'ready';
  if (isSetAside(c)) return 'later';
  const cls = classify(c);
  return cls === 'review' ? 'needs' : cls === 'waiting' ? 'waiting' : 'done';
}
// Everything one Send would send (A2). Spans every version, like a round.
// Exactly what one Send sends, in the same order Send sends it (High 1 /
// Medium 1 of the check): pending verdicts and typed answers go as the round;
// every other open item with unsent activity is pushed — the same rule 2.20's
// "Push to session" counted, so open cards are never stranded; general
// feedback becomes one more pushed item.
function sendPlan() { return counted('plan', sendPlanNow); }
function sendPlanNow() {
  const round = [], answers = [], push = [];
  for (const c of flattenAll(false)) {
    if (hasSayDraft(c)) answers.push(c);
    else if (isRoundPending(c)) round.push(c);
    else if (needsPush(c) || strandedSay(c) || replyDraft(c)) push.push(c);
  }
  return { round, answers, push };
}
// #40118: `elsewhere` is saved in another tab and not in this list yet; `loading`: the card of some typed text is
// still being read, so what one Send sends is not known yet.
function sendables() {
  if (pageReadOnly()) return { verdicts: 0, answers: 0, comments: 0, gf: false, total: 0 };
  const p = sendPlan();
  const gf = !!gfDraft();
  const elsewhere = savedElsewhere().length;
  return { verdicts: p.round.length, answers: p.answers.length, comments: p.push.length, gf, elsewhere, loading: lostDrafts().some(([, id]) => stillLoading(id)),
    total: p.round.length + p.answers.length + p.push.length + (gf ? 1 : 0) + elsewhere };
}
// This document's cards with something unsent on the server that the list here does not show as unsent.
let liveUnsent = null;
function unsentThere() {
  if (!LIVE || LIVE === SHOWN) return [];
  if (!liveUnsent || liveUnsent.live !== LIVE) {
    liveUnsent = { live: LIVE, cards: Object.entries(LIVE.anchors || {}).flatMap(([aid, items]) => items.filter(takes).map(c => ({ ...c, anchor_id: aid }))) };
  }
  // A comment on its way from here may be on the server already, and is shown here under another id.
  return pendingEdits.size ? liveUnsent.cards.filter(unsentMine) : liveUnsent.cards;
}
const ownUnsent = c => isMine(c.author) && needsPush(c);
// What the server takes with a Send of this reviewer.
const takes = c => isRoundPending(c) || isReopenPending(c) || needsPush(c, true);
// All that goes out with card `c`, to see whether two copies of it differ: also the words of a comment of his own.
// Something older, without a mark of its own, is named by its card.
const partsOf = c => [...unsentParts(c), ...(ownUnsent(c) && !pendingEdits.size ? ['comment|' + c.text] : [])].sort().join('\n') || (takes(c) && !pendingEdits.size ? 'card|' + c.id : '');
function savedElsewhere() {
  const cards = unsentThere();
  if (!cards.length) return [];
  const p = sendPlan(), mine = [...p.round, ...p.answers, ...p.push], here = new Set(mine.map(c => c.id));
  const numbers = new Set(mine.map(liveNumber).filter(Boolean)); // the same question's other copy: listed already
  return cards.filter(c => docOf(c) === DOC && !here.has(c.id) && !numbers.has(liveNumber(c)));
}
// Those, and the cards listed here whose unsent answer or notes are others on the server (ffbu, f53p): edited, added or
// deleted there. One that keeps another question here waits (NEWS), and one being saved here has its own words.
function changedElsewhere() {
  const out = savedElsewhere();
  const p = sendPlan(), listed = new Map([...p.round, ...p.answers, ...p.push].map(c => [c.id, c]));
  return [...out, ...unsentThere().filter(now => {
    const c = listed.get(now.id);
    return c && !cardSaves.has(c.id) && now.version === c.version && questionKey(now) === questionKey(c) && partsOf(now) !== partsOf(c);
  })];
}
// Findings and the Library: the cards there with other unsent words than the copy shown here. `unlisted`: not in the tab's list at all.
const TABS = ['findings', 'library'];
function tabElsewhere(tab, unlisted) {
  return unsentThere().filter(now => {
    if (commentCategory(now) !== tab || cardSaves.has(now.id)) return false;
    const c = findCommentById(now.id), had = c ? partsOf(c) : '';
    return unlisted ? !had : had !== partsOf(now);
  });
}
// What goes out with a Send though no tab lists it: his answer on a plan that is not open, or on a question the Library or
// Findings no longer shows. The server takes every unsent card of his, so each is counted and has its line, in its own tab.
function strays(tab) { return pageReadOnly() || tab === 'review' ? [] : counted('strays ' + tab, () => straysNow(tab)); }
function straysNow(tab) {
  const plans = tab === 'plans', listed = plans ? null : new Set((window.AA?.providers[tab]?.pending?.() || []).map(it => it.id));
  const stray = c => commentCategory(c) === tab && (plans ? docOf(c) !== tab : !listed.has(c.id)) && takes(c);
  const cards = new Map(flattenStore(false).filter(stray).map(c => [c.id, c]));
  if (plans) unsentThere().filter(c => stray(c) && !cardSaves.has(c.id)).forEach(c => cards.set(c.id, c)); // the others: tabElsewhere
  return [...cards.values()].map(c => {
    const push = needsPush(c, true), number = NUM_MAP[c.id] || c.number;
    return { id: c.id, doc: c.doc, kind: push ? 'push' : 'round', where: (PLANS.find(p => 'plan:' + p.id === c.doc) || {}).title || '',
      label: (number ? '#' + number + ' · ' : '') + (hasDecisionRequest(c) ? displayPrompt(c) : firstLine(c.text)),
      answer: push ? sendCommentText(c) : [decisionAnswer(c) ? answerLabel(c).text : '', ...goingNotes(c)].filter(Boolean).join('\n\n') };
  });
}
const changedCards = () => [...DOCS.flatMap(doc => withDoc(doc, changedElsewhere)), ...countOnce(() => [...TABS.flatMap(tab => tabElsewhere(tab)), ...tabElsewhere('plans').filter(c => !docOf(c))])].map(c => c.id);
// The Send summary opens on what the server has now: answers saved in another tab join the list.
let summaryRead = { at: 0, done: null };
async function readUnsent() {
  summaryRead = { at: Date.now(), done: pollStore() };
  await summaryRead.done;
  const ids = changedCards();
  if (!ids.length) return;
  adoptCards(ids);
  showStore();
}
function gfDraft() {
  return CURRENT_VERSION ? (DRAFTS.gf || '').trim() : '';
}

// final/: one count model for the whole page. docCounts() is what the
// header tabs, the phone menu and the rail badges read for a document.
function docCounts() {
  if (pageReadOnly()) return { needs: 0, unread: 0, waiting: 0, total: 0, pending: 0 };
  const all = flattenAll(false).filter(inScope);
  let needs = 0, unread = 0, waiting = 0;
  for (const c of all) {
    const s = sectionOf(c);
    if (s === 'needs') needs++;
    if (s === 'waiting') waiting++;
    if (readStateOf(c) !== 'read') unread++;
  }
  return { needs, unread, waiting, total: all.length, pending: sendables().total };
}
function renderCounts() {
  if (DOC !== VIEW_DOC) return;
  const k = docCounts();
  // B1: the tab badge counts only the cards that still need you.
  const tb = document.getElementById('tab-feedback-n');
  if (tb) { tb.textContent = String(k.needs); tb.hidden = k.needs === 0; }
  if (window.AA) window.AA.changed();
}

let drawerGroups = null;
function renderDrawer(id, previousId) { return withIdIndex(() => renderDrawerNow(id, previousId)); }
// `id`: the one card, or the few cards, to draw again; without it the whole list.
function renderDrawerNow(id, previousId) {
  if (DOC !== VIEW_DOC) return;
  let ids = id ? [].concat(id) : null;
  if (!drawerGroups || drawerGroups.doc !== typedDoc(DOC) || drawerGroups.version !== CURRENT_VERSION) ids = null;
  renderCounts();
  const listEl = document.getElementById('comment-list');
  const empty = document.getElementById('drawer-empty');
  const drawerBodyEl = document.getElementById('drawer-body');
  const savedScrollTop = drawerBodyEl ? drawerBodyEl.scrollTop : 0;

  // Keep half-typed text across re-renders (T11).
  let focusedTa = null;
  const unifiedCaret = document.activeElement && document.activeElement.selectionStart != null ? [document.activeElement.selectionStart, document.activeElement.selectionEnd, document.activeElement.selectionDirection] : null;
  listEl.querySelectorAll('.reply-ta').forEach(ta => {
    typeDraft(ta.dataset.replyFor, ta.value || '');
    if (ta === document.activeElement) focusedTa = '[data-reply-for="' + cssEsc(ta.dataset.replyFor) + '"]';
  });
  listEl.querySelectorAll('.decision-say-ta').forEach(ta => {
    typeDraft('say:' + ta.dataset.decisionSayTa, ta.value || '');
    if (ta === document.activeElement) focusedTa = '[data-decision-say-ta="' + cssEsc(ta.dataset.decisionSayTa) + '"]';
  });
  listEl.querySelectorAll('.note-edit-ta').forEach(ta => {
    const k = ta.dataset.noteEdit + '|' + ta.dataset.key;
    if (!editingNote[k]) return;
    typeDraft('note:' + k, ta.value || '');
    if (ta === document.activeElement) focusedTa = '[data-note-edit="' + cssEsc(ta.dataset.noteEdit) + '"][data-key="' + cssEsc(ta.dataset.key) + '"]';
  });
  listEl.querySelectorAll('.edit-ta').forEach(ta => {
    if (!editingComment[ta.dataset.editFor]) return; // just saved or cancelled
    typeDraft('edit:' + ta.dataset.editFor, ta.value || '');
    if (ta === document.activeElement) focusedTa = '[data-edit-for="' + cssEsc(ta.dataset.editFor) + '"]';
  });
  // The boxes kept above went to the drafts they were drawn from; the cards
  // drawn now are this document's (its plan's, if the one shown was withdrawn).
  ownDrafts();
  CARD_DRAFTS = DRAFTS;
  for (const k of Object.keys(DRAFTS)) if (k.startsWith('note:') && DRAFTS[k] && !notesSaving.has(k.slice(5))) editingNote[k.slice(5)] = true;
  // An edit left open survives a reload: its draft reopens the editor.
  for (const k of Object.keys(DRAFTS)) if (k.startsWith('edit:') && DRAFTS[k]) editingComment[k.slice(5)] = true;

  // v9o: a card holding unsent text stays open with its box, even after the
  // agent answered or resolved it meanwhile (its section opens too). em5q: a
  // note edit on its way is not unsent text (as above); the card's other drafts are.
  const drafted = new Set(draftCardIds(k => !(k.startsWith('note:') && notesSaving.has(k.slice(5)))));
  const hasUnsentText = c => drafted.has(c.id);
  for (const c of ids ? ids.map(findCommentById).filter(Boolean) : flattenAll(false)) {
    if (!hasUnsentText(c)) continue;
    cardExpanded[c.id] = true;
  }

  wantDraftCards();
  const partly = needsVersion(), version = partly && oldList('version');
  if (partly && !version.failed) readOld(version, version.pages[0]);
  const lost = lostDrafts();
  // Lines above the list: typed text without its card, and an older version whose cards are still being read.
  const stuck = (partly && version.failed) || (alsoFailed && lost.some(([, cid]) => stillLoading(cid)));
  const above = (partly && olderServer ? reloadLine('this version\'s feedback') : stuck ? '<div class="vrail-empty is-stuck" role="status">Older cards are not loaded. What you typed is kept on this device. The page keeps trying.</div>'
    : partly ? '<div class="vrail-empty" role="status">Loading feedback…</div>' : '')
    + lost.map(([k, cid, text]) => `<div class="kept-draft"><div class="kept-draft-say">Kept on this device, not sent. ${keptWhy(cid)}</div><p>${esc(text)}</p>${stillLoading(cid) ? '' : `<button type="button" class="btn btn-xs btn-ghost" data-kept-delete="${escAttr(k)}">Delete this text</button>`}</div>`).join('');
  if (above || listEl.querySelector('.kept-draft, :scope > .vrail-empty')) ids = null; // drawn whole
  const sectionFor = c => inScope(c) || hasUnsentText(c) || needsPush(c) ? (c.status === 'archived' ? 'archived' : sectionOf(c)) : 'earlier';
  const redrawn = new Set(ids ? [...ids, previousId] : []);
  // Earlier cards stand in their pages of 50, which only a draw of the whole list puts together.
  if (ids && (drawerGroups.groups.earlier.some(c => redrawn.has(c.id))
    || ids.map(findCommentById).some(c => c && sectionFor(c) === 'earlier'))) ids = null;
  const groups = ids ? drawerGroups.groups : { later: [], needs: [], ready: [], waiting: [], done: [], earlier: [], archived: [] };
  // Feedback given on earlier versions stays listed, collapsed under
  // "Earlier feedback", instead of vanishing when a version is published.
  const earlier = (c) => !inScope(c) && !isNewerThanViewed(c);
  if (ids) {
    for (const key of SECTION_ORDER) groups[key] = groups[key].filter(c => !redrawn.has(c.id));
    for (const c of ids.map(findCommentById)) if (c && isListed(c) && !isNewerThanViewed(c)) groups[sectionFor(c)].push(c);
  } else {
    for (const c of flattenAll(false)) {
      // Unsent text, typed or saved, stays in view after a version switch, not in Earlier feedback.
      if (inScope(c) || hasUnsentText(c) || needsPush(c)) groups[sectionOf(c)].push(c);
      else if (earlier(c)) groups.earlier.push(c);
    }
    for (const [aid, items] of Object.entries(STORE.archived || {})) {
      for (const c of items) {
        const item = Object.assign({}, c, { anchor_id: aid });
        if (docOf(item) !== DOC) continue;
        if (inScope(item)) groups.archived.push(item);
        else if (earlier(item)) groups.earlier.push(item);
      }
    }
  }
  // Above the pages of Earlier feedback: a card with his words, and one he was taken to.
  const pinned = ids ? drawerGroups.pinned : new Set(groups.earlier.filter(c => hasUnsentText(c) || OLD_PINNED.has(c.id)).map(c => c.id));
  drawerGroups = { doc: typedDoc(DOC), version: CURRENT_VERSION, groups, pinned };
  SECTION_ORDER.forEach(k => { if (!ids || groups[k].some(c => redrawn.has(c.id))) groups[k].sort(byContentOrder); });

  const count = k => k === 'earlier' ? earlierCount(groups.earlier.length) : groups[k].length;
  const anything = SECTION_ORDER.some(count) || above;
  if (!anything) {
    empty.style.display = 'flex';
    listEl.style.display = 'none';
    listEl.innerHTML = '';
    return;
  }
  empty.style.display = 'none';
  listEl.style.display = 'block';

  const sectionHtml = k => {
    const open = sectionOpen(k) || groups[k].some(hasUnsentText);
    const bodyId = 'sec-body-' + k;
    const badgeCls = k === 'needs' ? 'badge-error' : k === 'later' ? 'badge-ghost' : k === 'ready' ? 'is-orange' : 'badge-ghost';
    return `<section class="sec sec-${k}" data-section="${k}">
      <button type="button" class="sec-hdr" data-section-toggle="${k}" aria-expanded="${open ? 'true' : 'false'}" aria-controls="${bodyId}">${ico('chevDown')}<span>${SECTION_LABEL[k]}</span><span class="badge badge-sm ${badgeCls}">${count(k)}</span></button>
      <div class="sec-body" id="${bodyId}"${open ? '' : ' hidden'}>${open && !ids ? cardsHtml(k) : ''}</div>
    </section>`;
  };
  // Earlier feedback goes in pages of 50, filled by fillEarlier() while they are near the screen. Open only because of his
  // words on a card there, it shows that card and a press for the others.
  const pages = !ids && sectionOpen('earlier') ? oldList('earlier') : null;
  if (pages && pages.pages.length) { // a card that came to Earlier feedback without a Refresh: its page is read again, once
    const known = pages.known || (pages.known = new Set()), listed = new Set(pages.pages.flatMap(p => p.ids));
    const came = groups.earlier.filter(c => !listed.has(c.id) && !known.has(c.id));
    came.forEach(c => known.add(c.id));
    if (came.length) pages.pages.forEach(p => { p.old = true; });
  }
  const cardsHtml = k => k !== 'earlier' ? groups[k].map(renderCItem).join('')
    : (pages ? '<div class="earlier-top"></div>' : '') + groups[k].filter(c => pinned.has(c.id)).map(renderCItem).join('')
      + (pages ? '<div class="earlier-tail" data-key="' + escAttr(pages.key) + '"></div>'
        : '<button type="button" class="btn btn-xs btn-ghost" data-section-toggle="earlier">Show all earlier feedback</button>');
  if (!ids) {
    // The blocks themselves are kept, so each keeps its height to the fraction
    // of a pixel and the rail its place (a measured copy drifted on FLD).
    const kept = pages && listEl.querySelector('.earlier-tail')?.dataset.key === pages.key ? earlierBlocks() : [];
    const searching = oldTop && oldTop.contains(document.activeElement);
    listEl.innerHTML = above + SECTION_ORDER.filter(count).map(sectionHtml).join('');
    const tail = listEl.querySelector('.earlier-tail');
    if (tail) {
      listEl.querySelector('.earlier-top').replaceWith(earlierTop());
      if (searching) oldTop.firstChild.focus({ preventScroll: true });
      pages.pages.forEach((_, i) => {
        const b = kept[i] || earlierBlock(i);
        b.dataset.block = i;
        b.replaceChildren();
        tail.before(b);
      });
      sayOld(pages, tail);
    }
  } else {
    const old = Array.from(listEl.querySelectorAll([...redrawn].filter(Boolean).map(i => '[data-comment-id="' + cssEsc(i) + '"]').join()));
    const sectionEl = key => Array.prototype.find.call(listEl.children, el => el.dataset.section === key);
    const patched = [];
    for (const key of SECTION_ORDER) {
      let section = sectionEl(key);
      if (!count(key)) { if (section) section.remove(); continue; }
      if (!section) {
        const t = document.createElement('template');
        t.innerHTML = sectionHtml(key);
        section = t.content.firstElementChild;
        const next = SECTION_ORDER.slice(SECTION_ORDER.indexOf(key) + 1).map(sectionEl).find(Boolean);
        listEl.insertBefore(section, next || null);
      }
      section.querySelector('.sec-hdr .badge').textContent = count(key);
      const body = section.querySelector('.sec-body');
      // A card with his words opens the closed section it moves to, as in a draw of the whole list.
      const opens = body.hidden && groups[key].some(hasUnsentText);
      if (body.hidden && !opens) continue;
      if (opens) {
        body.hidden = false;
        section.querySelector('.sec-hdr').setAttribute('aria-expanded', 'true');
      }
      const drawnNow = c => opens || redrawn.has(c.id);
      // A confirmed post keeps every other card (and its focused editor) alive.
      // From the last one up, each before the nearest later card that is on screen.
      for (let i = groups[key].length - 1, left = groups[key].filter(drawnNow).length; left; i--) {
        if (!drawnNow(groups[key][i])) continue;
        left--;
        const fresh = document.createElement('div');
        fresh.innerHTML = renderCItem(groups[key][i]);
        wireRailCards(fresh, listEl);
        const card = fresh.firstElementChild;
        let next = null;
        for (let j = i + 1; j < groups[key].length && !next; j++) {
          const at = body.querySelectorAll('[data-comment-id="' + cssEsc(groups[key][j].id) + '"]');
          next = Array.prototype.find.call(at, el => !old.includes(el)) || null;
        }
        if (next) next.before(card); else body.append(card); // next may sit in an Earlier block
        patched.push(card);
      }
    }
    old.forEach(el => el.remove());
    patched.forEach(el => syncExcerptClamps(el));
  }

  if (!ids) wireRailCards(listEl);
  listEl.querySelectorAll('[data-kept-delete]').forEach(b => { b.onclick = () => {
    if (!confirm('Delete this text? It has not been sent.')) return;
    setDraft(b.dataset.keptDelete, '');
    renderDrawer();
    updateSendState();
  }; });
  if (focusedTa) {
    const ta = listEl.querySelector(focusedTa);
    if (ta && ta !== document.activeElement) {
      ta.focus({ preventScroll: true }); // the rail stays where the reviewer left it
      if (unifiedCaret) ta.setSelectionRange(...unifiedCaret); else ta.selectionStart = ta.selectionEnd = ta.value.length;
    }
  }

  listEl.querySelectorAll('[data-section-toggle]').forEach(btn => { btn.onclick = () => {
    setSectionOpen(btn.dataset.sectionToggle, !sectionOpen(btn.dataset.sectionToggle));
    if (btn.dataset.sectionToggle === 'earlier' && !sectionOpen('earlier')) closeOld();
    renderDrawer();
  }; });
  if (drawerBodyEl) drawerBodyEl.scrollTop = savedScrollTop;
  if (!ids) {
    // Earlier feedback: the pages on screen now, the ones around it with the next frame.
    const blocks = earlierBlocks();
    const view = drawerBodyEl && drawerBodyEl.getBoundingClientRect();
    const near = view && view.height ? blocks.filter(b => { const r = b.getBoundingClientRect(); return r.bottom > view.top - view.height && r.top < view.bottom + view.height; }) : [];
    fillEarlier(near);
    holdDrawn(near);
    tendOldSoon();
  }
}

// ── Older feedback, 50 cards at a time (#40128) ──────────────────────
// The short list leaves settled cards on older versions out. Earlier feedback ('earlier') and the Send window's Not in
// this Send ('rest') read them from the server (view=old), newest first, as the reviewer scrolls, searches or asks for
// more. A page of 50 is drawn while it is near the screen, and its cards are in the page's lists (OLD_HELD) no longer than
// that; a card with his words, or one he acted on, always stays.
const OLD_NEAR = 1500; // px above and below the rail's view
const OLD_LISTS = new Map(); // 'earlier|review' → { at, key, kind, doc, v, q, pages: [{ ids, from, until, held, old }], next, total, busy, failed }
const OLD_HELD = new Set();
const OLD_PINNED = new Set(); // Earlier cards he was taken to stand above the pages
let oldSearch = '';
// A server from before view=old (a roll back) answers it with the whole list, 2.5 MB on FLD, and without this header:
// the answer is not read, and nothing is asked again.
let olderServer = false;
function oldAnswer(r) {
  if (!r.ok) return null;
  if (r.headers.get('X-Annotate-View') === 'old') return r.json().then(tidyList);
  olderServer = true;
  r.body?.cancel();
  return null;
}
const reloadLine = what => `<div class="vrail-empty" role="alert">The page was changed on the server. Reload it to see ${what}; what you typed is kept. <button type="button" class="btn btn-xs btn-ghost" data-reload-page>Reload</button></div>`;
document.addEventListener('click', e => { if (e.target.closest?.('[data-reload-page]')) location.reload(); });
function oldList(kind) {
  const doc = DOC === 'plans' ? 'plan:' + PLAN_ID : 'review', at = kind + '|' + doc;
  const v = kind === 'rest' ? projectedVersion() : CURRENT_VERSION, q = kind === 'earlier' ? oldSearch : '', key = v + '|' + q;
  let list = OLD_LISTS.get(at);
  if (!list || list.key !== key) OLD_LISTS.set(at, list = { at, key, kind, doc, v, q, pages: [], next: null, total: 0, busy: false, failed: olderServer });
  return list;
}
// The next page of a list, or one read before, again: the cards between its two places (`from`, `until`), so none falls
// between two pages when a card became old or was opened again meanwhile. `old`: the list changed since it was read.
const OLD_END = ['', -1, ''];
async function readOld(list, page = null) {
  if (olderServer || list.busy || (!page && list.pages.length && !list.next)) return;
  list.busy = true;
  let moved = false;
  const from = page ? page.from : list.next, ask = { view: 'old', list: list.kind, doc: list.doc, v: list.v || '', q: list.q, after: from ? JSON.stringify(from) : '', until: page && page.until ? JSON.stringify(page.until) : '' };
  if (page) page.old = false;
  const got = await fetch(apiUrl('./comments.json?' + Object.entries(ask).filter(([, x]) => x).map(([k, x]) => k + '=' + encodeURIComponent(x)).join('&')),
    { cache: 'no-store', signal: AbortSignal.timeout(20000) }).then(oldAnswer).catch(() => null);
  list.busy = false;
  if (olderServer) for (const other of OLD_LISTS.values()) other.failed = true;
  if (OLD_LISTS.get(list.at) !== list) return; // another version or search meanwhile
  list.failed = !got;
  if (got) {
    const seen = new Set(list.pages.flatMap(p => p === page ? [] : p.ids)), ids = got.ids.filter(id => !seen.has(id));
    const here = page?.held && idsOf(STORE); // drawn already, maybe without a card that comes now
    takeOld(got, new Set(ids));
    moved = !!page && (ids.join() !== page.ids.join() || !!here && ids.some(id => !here.has(id)));
    if (page) Object.assign(page, { ids, held: true });
    else { list.pages.push({ ids, from, until: list.kind === 'version' ? null : got.next || OLD_END, held: true }); list.next = got.next; }
    list.total = got.total;
    list.earlier = got.earlier;
  } else if (page) page.old = true;
  if (list.kind === 'version') { if (got || VIEW_DOC) showStore(); }
  else if (list.kind === 'rest') { if (isRoundConfirmOpen()) renderSummary(); }
  else if (VIEW_DOC) withDoc(VIEW_DOC, () => { if (oldList('earlier') === list) { if (moved) drawInPlace(); else syncOld(); } });
}
// A short list with cards added or left out, counted in `omitted` as the server counts them.
function withOld(store, add, drop = new Set()) {
  if (!store || !store.partial || (!add.length && !drop.size)) return store;
  const out = Object.assign({}, store, { numbers: Object.assign({}, store.numbers),
    omitted: Object.fromEntries(Object.entries(store.omitted || {}).map(([doc, left]) => [doc, Object.assign({}, left)])) });
  const tally = (area, c, n) => {
    const left = out.omitted[placeOf(c)];
    if (!left) return;
    left.earlier += n;
    if (area !== 'anchors' || !c.decision_request || ['archived', 'resolved_in_version'].includes(c.status)) return;
    left.rest += n;
    if (!(c.decision && c.decision.verdict)) left.rest_missing += n;
  };
  for (const area of ['anchors', 'archived']) {
    out[area] = {};
    for (const [aid, items] of Object.entries(store[area] || {})) {
      const kept = items.filter(c => { if (drop.has(c.id)) tally(area, c, 1); return !drop.has(c.id); });
      if (kept.length || !items.length) out[area][aid] = kept;
    }
  }
  for (const { area, aid, c, number } of add) {
    (out[area][aid] = out[area][aid] || []).push(c);
    if (number != null) out.numbers[c.id] = number;
    tally(area, c, -1);
  }
  return out;
}
const idsOf = store => new Set([store?.anchors, store?.archived].flatMap(area => Object.values(area || {}).flat()).map(c => c.id));
function setOld(change) {
  const same = SHOWN === LIVE;
  STORE = change(STORE, ownCard);
  LIVE = change(LIVE, c => c);
  if (same) SHOWN = LIVE;
  waiting = null;
  for (const apply of pendingEdits.values()) apply(); // a save under way shows on a card that came just now
  computeNumbers();
}
function takeOld(got, only) {
  if (!STORE.partial) return; // the whole list is here: its pages say only which cards to draw
  let cards = ['anchors', 'archived'].flatMap(area => Object.entries(got[area]).flatMap(([aid, items]) =>
    items.filter(c => only.has(c.id)).map(c => ({ area, aid, c, number: got.numbers[c.id] }))));
  const had = idsOf(STORE);
  cards = cards.filter(({ c }) => !had.has(c.id) || OLD_HELD.has(c.id)); // one that is still shown open here waits for the Refresh
  cards.forEach(({ c }) => OLD_HELD.add(c.id));
  setOld((store, copy) => { const has = idsOf(store); return withOld(store, cards.filter(({ c }) => !has.has(c.id)).map(x => Object.assign({}, x, { c: copy(x.c) }))); });
}
// What the short list brings without being asked, by the server's rule (sync_server.py, _page_rules: hot): such a card is not
// the page of 50's to take away, and when it is gone from the list, it changed there.
function comesUnasked(c) {
  c = Object.assign({}, c, { replies: (c.replies || []).filter(r => Object.keys(r).length) }); // not the empty ones of tidyList
  const d = c.decision || {}, kind = commentCategory(c);
  const newest = kind === 'review' ? LIVE?.current_version : kind === 'plans' ? PLANS.find(p => 'plan:' + p.id === c.doc)?.current : undefined;
  return newest === undefined || c.version === newest || !!(c.round_pending || d.round_pending || d.pending) || needsReviewer(c)
    || (c.replies || []).some(r => 'sent_at' in r && !r.sent_at) || unsentParts(c).length > 0 || needsPush(c)
    || (c.status !== 'archived' && ((ownEdited(c) && !isAgentAuthor(c.author)) // words of another person, too
      || (c.replies || []).some(r => !isAgentAuthor(r.author) && !GENERATED_REPLY.test(r.text || '') && noteUnsent(c, r))));
}
// Cards of no page near the screen go, unless something of his is on them, or they stand in another section, here or after a Refresh.
function trimOld() {
  if (!STORE.partial) { OLD_HELD.clear(); return; }
  for (const doc of DOCS) withDoc(doc, () => { if (!olderShown()) for (const [at, list] of OLD_LISTS) if (list.kind === 'version' && (doc === 'review') === (list.doc === 'review')) OLD_LISTS.delete(at); });
  if (!OLD_HELD.size) return;
  const keep = new Set([...OLD_LISTS.values()].flatMap(list => list.pages.filter(p => p.held).flatMap(p => p.ids)));
  const now = new Map([LIVE?.anchors, LIVE?.archived].flatMap(area => Object.values(area || {}).flat()).filter(c => OLD_HELD.has(c.id)).map(c => [c.id, c]));
  const drop = new Set([...OLD_HELD].filter(id => {
    if (keep.has(id) || ALSO.has(id) || OLD_PINNED.has(id) || cardSaves.has(id)) return false;
    const c = storedComment(id);
    if ([c, now.get(id)].some(x => x && comesUnasked(x))) return false;
    return !c || !(c.pending || (c.decision && c.decision.pending) || (c.replies || []).some(r => r.pending) || inHisHands(c));
  }));
  if (!drop.size) return;
  drop.forEach(id => OLD_HELD.delete(id));
  setOld(store => withOld(store, [], drop));
  if (drawerGroups) drawerGroups.groups.earlier = drawerGroups.groups.earlier.filter(c => !drop.has(c.id));
}
// Held since this read was asked, or over the number a read may name: they join its answer. Not one that the server sends
// without a name: it changed there and is asked for (sentElsewhere).
function withHeld(data, named) {
  if (!data?.partial || !OLD_HELD.size || [...OLD_HELD].every(id => named.includes(id))) return data;
  const has = idsOf(data), add = [];
  for (const area of ['anchors', 'archived']) for (const [aid, items] of Object.entries(LIVE[area] || {})) for (const c of items) {
    if (OLD_HELD.has(c.id) && !named.includes(c.id) && !has.has(c.id) && !comesUnasked(c)) add.push({ area, aid, c, number: NUM_MAP[c.id] });
  }
  return withOld(data, add);
}
// What Earlier feedback holds of the cards that are here now.
function earlierCards() {
  const drafted = new Set(draftCardIds());
  const old = c => !inScope(c) && !isNewerThanViewed(c) && !drafted.has(c.id);
  return [...flattenAll(false).filter(c => old(c) && !needsPush(c)),
    ...Object.entries(STORE.archived || {}).flatMap(([aid, items]) => items.map(c => Object.assign({}, c, { anchor_id: aid }))).filter(c => docOf(c) === DOC && !inScope(c) && !isNewerThanViewed(c))];
}
const earlierBlocks = () => [...document.getElementById('sec-body-earlier')?.children || []].filter(b => b.classList.contains('earlier-block'));
function earlierBlock(i) {
  const b = document.createElement('div');
  b.className = 'earlier-block';
  b.dataset.block = i;
  return b;
}
function blockCards(i) {
  const page = oldList('earlier').pages[i], here = new Set(drawerGroups.groups.earlier.map(c => c.id));
  return page ? page.ids.filter(id => here.has(id) && !drawerGroups.pinned.has(id)).map(findCommentById) : [];
}
// The search field stays the same element through every redraw, with its words and cursor.
let oldTop = null;
function earlierTop() {
  if (!oldTop) {
    oldTop = document.createElement('div');
    oldTop.className = 'earlier-top';
    oldTop.innerHTML = '<input type="search" class="input input-sm w-full" id="earlier-search" aria-label="Search earlier feedback" autocomplete="off"><div class="earlier-say" aria-live="polite"></div>';
    let timer = 0;
    const search = () => {
      clearTimeout(timer);
      const words = oldTop.firstChild.value.trim();
      if (words === oldSearch || !VIEW_DOC) return;
      oldSearch = words;
      OLD_PINNED.clear();
      withDoc(VIEW_DOC, renderDrawer);
    };
    oldTop.firstChild.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(search, 300); });
    oldTop.firstChild.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); search(); } });
  }
  return oldTop;
}
// The short list counts what it leaves out for the newest version; an older one's own answer counts for that.
const earlierCount = here => olderShown() ? Math.max(here, oldList('version').earlier || 0) : here + omitted().earlier;
// The words above and under the pages.
function sayOld(list, tail) {
  const total = earlierCount(drawerGroups.groups.earlier.length).toLocaleString('en-US'), found = list.total.toLocaleString('en-US');
  const loading = !list.failed && (!list.pages.length || !!list.next);
  const input = earlierTop().firstChild, say = oldTop.lastChild;
  input.placeholder = 'Search all ' + total + ' older cards';
  const text = !list.q ? 'Newest first' : !list.pages.length ? (list.failed ? '' : 'Searching…')
    : list.total ? `${found} ${list.total === 1 ? 'card' : 'cards'} with “${list.q}”, newest first` : `No older card has “${list.q}”`;
  if (say.textContent !== text) say.textContent = text;
  const html = olderServer ? reloadLine('older cards') : list.failed ? '<div class="vrail-empty" role="alert">Older cards could not be loaded. <button type="button" class="btn btn-xs btn-ghost" data-old-again>Try again</button></div>'
    : loading ? '<div class="vrail-empty" role="status">Loading earlier feedback…</div>' : '';
  if (tail.innerHTML !== html) tail.innerHTML = html;
  const again = tail.querySelector('[data-old-again]');
  if (again) again.onclick = () => { list.failed = false; sayOld(list, tail); tendOldSoon(); };
}
// The rail as the list has it now, without drawing its other cards again.
function syncOld() {
  const tail = document.querySelector('#sec-body-earlier > .earlier-tail');
  if (!tail || !drawerGroups) return;
  const list = oldList('earlier');
  drawerGroups.groups.earlier = earlierCards();
  for (let i = earlierBlocks().length; i < list.pages.length; i++) tail.before(earlierBlock(i));
  sayOld(list, tail);
  tendOld();
}
// Draws the pages near the screen, empties the others, and reads what is missing or comes next.
function tendOld() {
  const tail = document.querySelector('#sec-body-earlier > .earlier-tail'), view = document.getElementById('drawer-body').getBoundingClientRect();
  if (!tail || !view.height || !drawerGroups || drawerGroups.doc !== typedDoc(DOC) || tail.parentNode.hidden) return;
  const list = oldList('earlier'), blocks = earlierBlocks();
  const near = e => { const r = e.getBoundingClientRect(); return r.bottom > view.top - OLD_NEAR && r.top < view.bottom + OLD_NEAR; };
  const close = blocks.map(near);
  blocks.forEach((b, i) => { if (!close[i]) emptyBlock(b, i); });
  fillEarlier(blocks.filter((b, i) => close[i]));
  if (STORE.partial) list.pages.forEach((p, i) => { if (!close[i - 1] && !close[i] && !close[i + 1] && blocks[i] && 'block' in blocks[i].dataset) p.held = false; });
  trimOld();
  if (list.failed) return;
  const gone = list.pages.find((p, i) => close[i] && (!p.held || p.old));
  if (gone) readOld(list, gone);
  else if (near(tail)) readOld(list);
}
let oldTending = 0;
function tendOldSoon() {
  if (!oldTending) oldTending = requestAnimationFrame(() => { oldTending = 0; if (VIEW_DOC) withDoc(VIEW_DOC, tendOld); });
}
// A page far from the screen keeps its height only. One with his cursor, his words, an open menu or the card he was taken to
// ("Back to #N" in the document looks for it) stays drawn.
function emptyBlock(b, i) {
  if ('block' in b.dataset || b.contains(document.activeElement) || b.querySelector('.citem-menu:not([hidden])')) return;
  if ([...b.querySelectorAll('.citem')].some(e => { const c = storedComment(e.dataset.commentId); return c && (c.id === highlightedCommentId || cardSaves.has(c.id) || inHisHands(c)); })) return;
  b.style.containIntrinsicSize = `auto ${b.getBoundingClientRect().height}px`;
  b.dataset.block = i;
  b.replaceChildren();
}
function closeOld() {
  oldSearch = '';
  if (oldTop) oldTop.firstChild.value = '';
  OLD_PINNED.clear();
  for (const at of [...OLD_LISTS.keys()]) if (at.startsWith('earlier|')) OLD_LISTS.delete(at);
}
function fillEarlier(blocks) {
  const pages = oldList('earlier').pages;
  blocks = blocks.filter(b => 'block' in b.dataset && pages[b.dataset.block]?.held);
  if (!blocks.length || !drawerGroups) return;
  const draft = document.createElement('div');
  withIdIndex(() => {
    for (const b of blocks) {
      const cards = blockCards(Number(b.dataset.block));
      delete b.dataset.block;
      // Wired before it is in the page, so no layout per block: the clamps are measured once below.
      draft.innerHTML = cards.map(renderCItem).join('');
      wireRailCards(draft, document.getElementById('comment-list'));
      b.replaceChildren(...draft.childNodes);
    }
  });
  keepEarlierHeights(blocks);
  // Text laid out before a web font arrived (font-display: swap) is measured again.
  if (document.fonts && document.fonts.status !== 'loaded') document.fonts.ready.then(() => keepEarlierHeights(blocks.filter(b => b.isConnected && !('block' in b.dataset))));
}
// Lay the blocks out once to measure their clamps and keep their heights.
function keepEarlierHeights(blocks) {
  blocks.forEach(b => { b.style.contentVisibility = 'visible'; });
  blocks.forEach(b => syncExcerptClamps(b, true));
  const heights = blocks.map(b => b.getBoundingClientRect().height); // fractional: rounding adds up over blocks
  blocks.forEach((b, i) => {
    b.style.contentVisibility = '';
    // Far down the rail (FLD: 500k px) a measure is off by up to 1/16 px: a block
    // drawn again unchanged keeps its height, or the rail creeps on each Refresh.
    const was = parseFloat(b.style.containIntrinsicSize.replace('auto', ''));
    if (heights[i] && !(Math.abs(heights[i] - was) < 0.5)) b.style.containIntrinsicSize = `auto ${heights[i]}px`;
  });
}
// Blocks drawn for the screen stay drawn for two frames: the browser judges a
// block it has not drawn yet off screen for its first frame, so the cards on
// screen would blink (Refresh, a jump).
function holdDrawn(blocks) {
  blocks.forEach(b => { b.style.contentVisibility = 'visible'; });
  requestAnimationFrame(() => requestAnimationFrame(() => blocks.forEach(b => { b.style.contentVisibility = ''; })));
}
// The card's element in the rail. The page of an Earlier card is drawn first, so a scroll to it lands.
function railCardEl(commentId) {
  const i = drawerGroups && !drawerGroups.pinned.has(commentId) ? oldList('earlier').pages.findIndex(p => p.ids.includes(commentId)) : -1;
  const b = i !== -1 && earlierBlocks()[i];
  if (b) {
    fillEarlier([b]);
    if (!b.style.containIntrinsicSize) keepEarlierHeights([b]); // filled while the rail was hidden
    holdDrawn([b]);
  }
  return document.querySelector('#comment-list [data-comment-id="' + cssEsc(commentId) + '"]');
}

function wireRailCards(root, scope = root) {
  root.querySelectorAll('.reply-ta').forEach(ta => {
    const draft = DRAFTS[ta.dataset.replyFor];
    if (draft) ta.value = draft;
  });
  root.querySelectorAll('.decision-say-ta').forEach(ta => {
    const draft = DRAFTS['say:' + ta.dataset.decisionSayTa];
    if (draft) ta.value = draft;
    syncSayHint(ta);
  });
  root.querySelectorAll('.note-edit-ta').forEach(ta => {
    const k = ta.dataset.noteEdit + '|' + ta.dataset.key;
    const n = cardNotes(findCommentById(ta.dataset.noteEdit) || {}).find(n => n.key === ta.dataset.key);
    ta.value = DRAFTS['note:' + k] || (n && n.text) || '';
  });
  root.querySelectorAll('.edit-ta').forEach(ta => {
    const c = findCommentById(ta.dataset.editFor);
    ta.value = DRAFTS['edit:' + ta.dataset.editFor] || (c && c.text) || '';
  });
  Array.from(root.querySelectorAll('[data-action="goto"]')).forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      markRead([findCommentById(btn.dataset.id)].filter(Boolean));
      goToCommentLocation(btn.dataset.anchor, btn.dataset.version, btn.dataset.id);
    });
  });
  root.querySelectorAll('[data-news-refresh]').forEach(btn => btn.addEventListener('click', (e) => { e.stopPropagation(); freshTap(); }));
  wireCardActions(root, scope);
  wireDecisionActions(root, scope);
  wireNoteActions(root, scope);
  sayAnswered(root);
  if (root.isConnected) syncExcerptClamps(root);
}

// ── Go-to-location: cross-version-aware, with unresolvable feedback ────
// Requirements (per user report -- click-a-comment must reveal where it was
// tagged, the old flow silently did nothing / flashed too briefly / never
// switched version for a cross-version comment):
//   1. If the comment's tagged version differs from what's currently shown,
//      switch the iframe to that version FIRST, and wait for the new
//      document's 'annotate:ready' before asking it to scroll (the iframe
//      doesn't exist yet / hasn't parsed anchors until then).
//   2. Ask adapter.js to resolve + scroll + highlight (highlight now persists
///     ~5s, see adapter.js scrollToAnchor).
//   3. adapter.js reports back whether the anchor actually resolved
//      ('annotate:scroll-result'); if not, mark the card so the user sees
//      "location unavailable in this version" instead of nothing happening.
let pendingGoto = null; // {commentId, anchorId, target} awaiting scroll-result after a version switch
const gotoUnavailable = {}; // commentId -> true, once we've heard back it can't resolve

// `opts.quiet` (D3 item 3): navigate WITHOUT re-rendering the drawer. Used
// when the trigger is focus landing in one of the card's textareas — a
// re-render would rebuild that textarea underneath the caret.
function goToCommentLocation(anchorId, version, commentId, opts) {
  // Drawer -> content is a "take me there" action; on mobile the sheet
  // covers the content entirely, so leaving it open would scroll/highlight
  // the anchor invisibly behind it. Dismiss so the result is immediately
  // visible (mirrors why goToCommentLocation exists at all — R1, "go-to
  // never a silent no-op").
  if (isMobileLayout()) setMobileSheetOpen(false);
  highlightedCommentId = commentId;
  // Granular goto: pass the comment's captured inner target (if any) so the
  // adapter highlights the exact element, not just the section container.
  const c = commentId ? findCommentById(commentId) : null;
  const target = (c && c.target) || null;
  if (version && version !== CURRENT_VERSION) {
    pendingGoto = { commentId, anchorId, target };
    switchVersion(version);
    // switchVersion() re-points the iframe's src; the actual scroll-to is
    // sent once that document announces 'annotate:ready' (see wireBridge).
  } else {
    scrollToAnchorInFrame(anchorId, target);
  }
  if (opts && opts.quiet) markActiveCardInPlace(commentId);
  else renderDrawer();
}

// Move the `hl` ring to one card without rebuilding the list (see the `quiet`
// path above).
function markActiveCardInPlace(commentId) {
  document.querySelectorAll('#comment-list .citem').forEach(el => {
    el.classList.toggle('hl', el.dataset.commentId === commentId);
  });
}

function markGotoUnavailable(commentId) {
  gotoUnavailable[commentId] = true;
  const ae = document.activeElement;
  if (ae && ae.closest && ae.closest('#comment-list textarea, #comment-list input')) return;
  renderDrawer();
}

// `general:<version>` anchor ids (minted by wireGeneralFeedback()) are not
// tied to any content-doc node -- there is nothing in the iframe to scroll
// to. Every other anchor id is a real content location.
function isGeneralAnchor(anchorId) {
  return typeof anchorId === 'string' && anchorId.indexOf('general:') === 0;
}

const DECISION_VERDICT_LABEL = { accept: 'Accepted', reject: 'Rejected', changes: 'Changes requested', comment: 'Answered in words', select: 'Selected' };
// Prior-verdict text for the rail's "Changing verdict — currently X" note,
// checkmark-prefixed to match the reply text sync_server.py generates on a
// revision (_DECISION_PRIOR_LABEL) so the card and the bus event read the
// same way.
const DECISION_VERDICT_TEXT = { accept: '✓ Accepted', reject: '✗ Rejected', changes: '↻ Changes requested', comment: 'Answered in words', select: '☑ Selected' };
// Every option id this chrome knows how to render. "comment" and "changes"
// are the same slot, shown as Request changes.
const DECISION_OPTIONS_ALL = ['accept', 'reject', 'comment', 'changes'];
const DECISION_OPTIONS_DEFAULT = ['accept', 'reject', 'changes'];
const DECISION_BTN_LABEL = { accept: '&#10003; Accept', reject: '&#10007; Reject', comment: '&#128172; Answer in words', changes: '&#8635; Request changes' };
const DECISION_BTN_CLASS = { accept: 'decision-accept', reject: 'decision-reject', comment: 'decision-comment', changes: 'decision-changes' };
// The same options without their glyphs, for the "Recommended: …" sentence.
const DECISION_PLAIN_LABEL = { accept: 'Accept', reject: 'Reject', comment: 'Answer in words', changes: 'Request changes' };
const DECISION_IMPACTS = ['low', 'medium', 'high'];

// T-verdict-reversal (user-reported: clicked Reject by mistake on decision
// D8, no way to reverse it): comment ids currently showing the change-verdict
// form instead of their resolved chip. A module-level map (not render-local
// state) so the 8s poll's re-render doesn't silently snap the card back to
// the chip mid-correction; cleared on submit or explicit Cancel.
const decisionChanging = {};
// Request-changes hint or a failed send per card ({ph, msg, error}), shown in
// both places until it is answered.
const decisionHint = {};
// Card layout state, kept across re-renders the same way: the "Evidence (n)"
// list per card, each evidence preview, and each excerpt expanded past its
// four-line clamp.
const decisionEvidenceOpen = {};
const decisionEvidenceItemOpen = {};
const decisionExcerptOpen = {};
// Text of the anchors the open cards refer to, read by adapter.js from the
// document on screen ('annotate:excerpts'); the shell never reads the iframe.
// {anchorId: {text, name, card} | {missing: true}} for EXCERPTS_VERSION.
let EXCERPTS = {};
let EXCERPTS_VERSION = null;
let ANCHOR_ORDER = {};
function byContentOrder(a, b) {
  return (ANCHOR_ORDER[a.anchor_id] ?? Infinity) - (ANCHOR_ORDER[b.anchor_id] ?? Infinity) ||
    (parseInt(NUM_MAP[a.id], 10) || 0) - (parseInt(NUM_MAP[b.id], 10) || 0);
}
// Whether the standing "Answer in words" form is open. Its text lives in DRAFTS
// under 'say:<id>', the same store as replies and verdict notes.
const decisionSayOpen = {};
// …and the same for the "Request changes" form, whose
// open state used to live in the DOM alone — so a re-render triggered while
// the reviewer was typing closed it and lost the box.
const decisionChangesOpen = {};

// v2.19 schema: dr.options may be the legacy string list or
// [{id, label, consequence, style}]; dr.consequences {accept, reject} is the
// shortcut for string options. Unknown ids are custom `select` choices.
function decisionOptions(dr) {
  const raw = (Array.isArray(dr.options) && dr.options.length) ? dr.options : DECISION_OPTIONS_DEFAULT;
  const cons = (dr.consequences && typeof dr.consequences === 'object') ? dr.consequences : {};
  const out = [];
  for (const o of raw) {
    if (typeof o === 'string') {
      if (DECISION_OPTIONS_ALL.indexOf(o) === -1) {
        out.push({id:o, labelHtml:esc(o), labelText:o, plainLabel:o, consequence:cons[o] || '', style:null, custom:true});
        continue;
      }
      const id = canonicalOptionId(o);
      const cq = typeof cons[o] === 'string' ? cons[o] : (typeof cons[id] === 'string' ? cons[id] : '');
      out.push({ id, labelHtml: DECISION_BTN_LABEL[id], labelText: id, plainLabel: DECISION_PLAIN_LABEL[id], consequence: cq, style: null, custom: false });
    } else if (o && typeof o === 'object' && typeof o.id === 'string' && o.id) {
      const id = canonicalOptionId(o.id);
      const known = DECISION_OPTIONS_ALL.indexOf(id) !== -1;
      const label = typeof o.label === 'string' && o.label.trim() ? o.label.trim() : null;
      out.push({
        id: known ? id : o.id,
        labelHtml: label ? esc(label) : (known ? DECISION_BTN_LABEL[id] : esc(o.id)),
        labelText: label || o.id,
        plainLabel: label || (known ? DECISION_PLAIN_LABEL[id] : o.id),
        consequence: typeof o.consequence === 'string' ? o.consequence : (typeof cons[o.id] === 'string' ? cons[o.id] : ''),
        style: (o.style === 'primary' || o.style === 'danger' || o.style === 'default') ? o.style : null,
        custom: !known,
      });
    }
  }
  return out;
}

// Every card offers "Answer in words" as its last choice (the skill promises
// it); the comment box holds the words. Skipped when the card already poses it.
function withAnswerInWords(opts) {
  if (opts.some(o => o.id === 'comment')) return opts;
  return opts.concat({ id: 'comment', labelHtml: DECISION_BTN_LABEL.comment, labelText: 'comment',
    plainLabel: DECISION_PLAIN_LABEL.comment, consequence: '', style: null, custom: false });
}

// Context is what the reviewer needs in order to decide, so it is always
// shown in full (NN/g: never hide what the decision depends on).
function renderDecisionContext(dr) {
  const ctx = typeof dr.context === 'string' ? dr.context.trim() : '';
  return ctx ? `<div class="${k('decision-context', 'annotate-decision-context')}">${agentText(ctx)}</div>` : '';
}
// "Recommended: <option>" — the MADR "chosen option" line, stated once.
function renderDecisionReco(opts, dr) {
  const rec = typeof dr.recommendation === 'string' ? dr.recommendation : null;
  if (!rec) return '';
  const id = canonicalOptionId(rec);
  const o = opts.find(x => x.id === id);
  // mme: in the rail the option's own Recommended tag says it; no second line.
  if (o && !S.doc) return '';
  const label = o ? o.plainLabel : (DECISION_PLAIN_LABEL[id] || rec);
  return `<div class="${k('decision-reco-line', 'annotate-decision-reco-line')}">Recommended: <b>${esc(label)}</b></div>`;
}

function idFor(key) {
  let h = 5381;
  const s = String(key);
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
  return 'dx-' + h.toString(36);
}
function evidenceList(dr) {
  return Array.isArray(dr.evidence)
    ? dr.evidence.filter(e => e && typeof e === 'object' && typeof e.anchor === 'string' && e.anchor)
    : [];
}
// Excerpts describe the document on screen; a card that belongs to another
// version gets none rather than text from the wrong page.
function excerptsFor(c) {
  if (S.doc) return S.x; // read by adapter.js from the document it draws the card in
  return (EXCERPTS_VERSION === CURRENT_VERSION && gotoVersionFor(c) === CURRENT_VERSION) ? EXCERPTS : null;
}
function evidenceExcerpt(c, anchor, excerpts) {
  return excerpts?.[c.anchor_id]?.evidence?.[anchor] || excerpts?.[anchor];
}
// The section path comes from the anchor registry, which keeps the source's
// markdown; show words only: link text, no emphasis or code marks.
function mdPlain(s) {
  return String(s || '')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    // Long names arrive cut short ("…"), which can leave a link or bold open.
    .replace(/!?\[([^\]]*)\]\([^)]*$/, '$1…')
    .replace(/!?\[([^\]]*)$/, '$1')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .replace(/\*\*(?=\S)|(?<=\S)\*\*/g, '')
    .replace(/(^|[^\w*])\*(?!\s)([^*]+?)\*(?!\w)/g, '$1$2')
    .replace(/(^|\W)_(?!\s)([^_]+?)_(?!\w)/g, '$1$2')
    .replace(/`([^`]+)`/g, '$1');
}
// A quoted excerpt clamped to four lines; "Show more" appears only when the
// text is cut off (see syncExcerptClamps).
function renderExcerptBox(key, text, source, footExtra) {
  const open = !!S.excerptOpen[key];
  const qid = idFor('q|' + key);
  const more = `<button type="button" class="${k('decision-excerpt-more', 'annotate-excerpt-more')}" data-decision-action="excerpt-more" data-key="${escAttr(key)}" aria-controls="${qid}" aria-expanded="${open ? 'true' : 'false'}" hidden>${open ? 'Show less' : 'Show more'}</button>`;
  return `<figure class="${k('decision-excerpt', 'annotate-excerpt')}${open ? ' is-open' : ''}">
      ${source ? `<figcaption class="${k('decision-excerpt-src', 'annotate-excerpt-src')}">${esc(mdPlain(source))}</figcaption>` : ''}
      <blockquote class="${k('decision-excerpt-text', 'annotate-excerpt-text')}" id="${qid}">${esc(text)}</blockquote>
      ${S.doc ? more : `<div class="decision-excerpt-ft">${more}${footExtra || ''}</div>`}
    </figure>`;
}
// The element the card is about, quoted inside the card: the first evidence
// anchor, else the card's own anchor when that is not the card itself.
// C2: the quote carries "Open in document" (the card's own location). In the
// document the card stands right after its own anchor, so only evidence is quoted.
function renderDecisionExcerpt(c, dr) {
  const x = excerptsFor(c);
  if (!x) return '';
  const link = S.doc || isGeneralAnchor(c.anchor_id) || gotoUnavailable[c.id] ? '' : openDocBtn(c, ' data-excerpt-goto="1"');
  const ev = evidenceList(dr);
  const first = ev.length ? evidenceExcerpt(c, ev[0].anchor, x) : null;
  if (first && first.text) return renderExcerptBox(c.id + '|first', first.text, first.name, link);
  const own = !S.doc && x[c.anchor_id];
  if (own && own.text && !own.card) return renderExcerptBox(c.id + '|own', own.text, own.name, link);
  return '';
}
function renderDecisionMeta(dr) {
  let h = '';
  if (typeof dr.impact === 'string' && DECISION_IMPACTS.indexOf(dr.impact) !== -1) {
    h += `<span class="${k('decision-chip decision-chip-impact-', 'annotate-decision-chip annotate-chip-impact-')}${dr.impact}" title="Impact if decided wrongly">Impact: ${dr.impact}</span>`;
  }
  if (dr.blocking === true) {
    h += `<span class="${k('decision-chip decision-chip-blocking', 'annotate-decision-chip annotate-chip-blocking')}" title="The agent cannot proceed until this is decided">Blocking</span>`;
  }
  return h ? `<div class="${k('decision-meta', 'annotate-decision-meta')}">${h}</div>` : '';
}
// "Evidence (n)", collapsed. Each item opens a preview of its target inside
// the card (Wikipedia's reference previews); "Go to" scrolls the document
// there and leaves a "Back to #N" marker that returns to this card. The
// items are built when the list is first opened (evidenceItemsHtml).
function renderDecisionEvidence(c, dr) {
  const ev = evidenceList(dr);
  if (!ev.length) return '';
  const open = !!S.evOpen[c.id];
  const listId = idFor('evl|' + c.id);
  const list = S.doc ? 'div' : 'ul';
  return `<div class="${k('decision-evidence', 'annotate-decision-evidence')}">
      <button type="button" class="${k('decision-evidence-toggle', 'annotate-decision-evidence-toggle')}" data-decision-action="evidence-toggle" data-id="${escAttr(c.id)}" aria-expanded="${open ? 'true' : 'false'}" aria-controls="${listId}">Evidence (${ev.length})</button>
      <${list} class="${k('decision-evidence-list', 'annotate-decision-evidence-list')}" id="${listId}"${open ? '' : ' hidden'}>${open ? evidenceItemsHtml(c, ev) : ''}</${list}>
    </div>`;
}
function evidenceItemsHtml(c, ev) {
  const x = excerptsFor(c);
  const item = S.doc ? 'div' : 'li';
  return ev.map((e, i) => {
    const key = c.id + '|' + e.anchor + '|' + i;
    const itemOpen = !!S.evItemOpen[key];
    const pid = idFor('evp|' + key);
    const hit = evidenceExcerpt(c, e.anchor, x);
    const preview = hit && hit.text
      ? renderExcerptBox('ev|' + key, hit.text, hit.name)
      : `<div class="${k('decision-evidence-missing', 'annotate-decision-evidence-missing')}">${hit && hit.missing ? 'Not on this version of the page.' : S.doc ? 'Nothing to quote here.' : 'No preview for this version.'}</div>`;
    const go = S.doc
      ? `<button type="button" class="annotate-decision-evidence-goto" data-decision-action="evidence" data-anchor="${escAttr(e.anchor)}" data-id="${escAttr(c.id)}" title="Scroll to ${escAttr(e.anchor)}; a &quot;Back&quot; marker there returns here"${hit && hit.missing ? ' disabled' : ''}>Go to ↓</button>`
      : `<button type="button" class="decision-evidence-goto" data-decision-action="evidence" data-anchor="${escAttr(e.anchor)}" data-id="${escAttr(c.id)}" title="Scroll the document to ${escAttr(e.anchor)}; a Back marker there returns here">Go to &rarr;</button>`;
    return `<${item} class="${k('decision-evidence-item', 'annotate-decision-evidence-item')}">
        <button type="button" class="${k('decision-evidence-link', 'annotate-decision-evidence-link')}" data-decision-action="evidence-preview" data-key="${escAttr(key)}" aria-expanded="${itemOpen ? 'true' : 'false'}" aria-controls="${pid}" title="Preview ${escAttr(e.anchor)}"><span class="${k('decision-evidence-label', 'annotate-decision-evidence-label')}">${esc(e.label || e.anchor)}</span></button>
        <div class="${k('decision-evidence-preview', 'annotate-decision-evidence-preview')}" id="${pid}"${itemOpen ? '' : ' hidden'}>
          ${preview}
          ${go}
        </div>
      </${item}>`;
  }).join('');
}
// Show "Show more" only under an excerpt the clamp actually cuts off. An
// unrendered one (collapsed rail, closed preview, an Earlier feedback card
// still off screen) is judged by its length. laidOut: root is being laid out
// on purpose (fillEarlier), so measure even inside a skipped block.
function syncExcerptClamps(root, laidOut) {
  if (!root) return;
  // Every measurement first, then every change: interleaving them forced a
  // layout per card (150 ms per render on FLD).
  const writes = [];
  // Measuring a card content-visibility skips would lay it out: 2 s for FLD's 12k.
  const drawn = t => (laidOut || t.checkVisibility?.({ contentVisibilityAuto: true }) !== false) && t.clientHeight > 0;
  root.querySelectorAll('.decision-excerpt, .annotate-excerpt').forEach(box => {
    const t = box.querySelector('.decision-excerpt-text, .annotate-excerpt-text');
    const more = box.querySelector('.decision-excerpt-more, .annotate-excerpt-more');
    if (!t || !more) return;
    if (box.classList.contains('is-open')) { writes.push([more, false]); return; }
    const text = t.textContent || '';
    writes.push([more, !(drawn(t)
      ? t.scrollHeight > t.clientHeight + 1
      : (text.length > 220 || (text.match(/\n/g) || []).length >= 4))]);
  });
  // UI-23: long comment text in a card.
  root.querySelectorAll('.citem-txt-more').forEach(more => {
    const t = document.getElementById(more.getAttribute('aria-controls'));
    if (!t) return;
    if (t.classList.contains('is-open')) { writes.push([more, false]); return; }
    writes.push([more, !(drawn(t) ? t.scrollHeight > t.clientHeight + 1 : true)]);
  });
  for (const [el, hidden] of writes) el.hidden = hidden;
}
// A2: no per-card "Pending — not sent" chip or "Send now"; a pending verdict
// sits in the "Ready to send" section until the one Send.
function verdictBadgeClass(v) {
  return v === 'accept' ? 'badge-success' : v === 'reject' ? 'badge-error' : v === 'changes' ? 'badge-warning' : 'badge-info';
}
function firstLine(s) {
  return String(s || '').split('\n').map(x => x.trim()).filter(Boolean)[0] || '';
}
// C1: the answer as one short phrase, for the one-line card and the summary.
function answerLabel(c) {
  const d = decisionAnswer(c);
  if (!d) {
    if (c.status === 'resolved_in_version') return { text: 'Resolved in ' + (c.resolved_in_version || 'later version'), muted: true };
    if (c.status === 'addressed_by_agent') return { text: 'Addressed by agent — no answer needed', muted: true };
    return { text: 'Not answered', muted: true };
  }
  // U-06-r2: show the saved answer itself, without a verdict prefix or quotes.
  // The same text feeds the rail cards, Send summary and document strips.
  return { text: answerWords(d) };
}
const answerWords = d => d.text ? (d.verdict === 'select' ? d.text.replace(/^Selected:\s*/, '') : d.text) : DECISION_VERDICT_LABEL[d.verdict] || d.verdict;
// The newest answer he discarded, until he answers again.
function discardedHtml(c) {
  const d = [...(c.decision_history || []), c.decision].filter(x => x && x.discarded_at && isMine(x.by)).pop();
  if (!d || (decisionAnswer(c) && tsOf(c.decision.ts) >= tsOf(d.ts))) return '';
  return `<div class="${k('decision-prior', 'annotate-decision-prior')}" data-discarded>Discarded, not sent: <b>${esc(answerWords(d).trim().replace(/\s*\n+\s*/g, ' — '))}</b></div>`;
}
function canChangeAnswer(c) {
  return !!(decisionAnswer(c) && c.decision_request && c.status !== 'archived' && c.status !== 'resolved_in_version');
}
function changeBtnHtml(c) {
  return `<button type="button" class="btn btn-ghost btn-xs btn-square change-btn" data-decision-action="change" data-id="${escAttr(c.id)}" aria-label="Change answer to #${NUM_MAP[c.id] || ''}" title="Change">${ico('pencil')}</button>`;
}
// Shortcut hints (E3) are drawn only on the active card, and never on phones.
function showKbd(c) {
  return c.id === highlightedCommentId && !isMobileLayout();
}

// One-click decision block (2.20 behaviour kept: one click on an option
// answers; nothing is preselected; Request changes needs text). A1: one
// optional comment box under the options replaces "Answer in words",
// "+ Add a note" and the Request-changes box.
function renderDecisionBlock(c) {
  if (!c.decision_request || c.status === 'archived') return '';
  const dr = c.decision_request;
  if (pageReadOnly()) return `<div class="decision-block decision-resolved"><div class="decision-prompt">${ticketsHTML(displayPrompt(c))}</div><span class="badge badge-ghost">Archived · read-only</span></div>`;
  if (c.status === 'resolved_in_version') {
    return `<div class="decision-block decision-resolved">
      <div class="decision-prompt">${ticketsHTML(displayPrompt(c))}</div>
      <span class="badge badge-soft badge-ghost decision-verdict-chip">Resolved in ${esc(c.resolved_in_version || 'later version')}</span>
    </div>`;
  }
  if (c.status === 'addressed_by_agent' && !decisionAnswer(c) && !c.withdrawn) {
    return `<div class="decision-block decision-resolved">
      <div class="decision-prompt">${ticketsHTML(displayPrompt(c))}</div>
      <span class="badge badge-soft badge-ghost decision-verdict-chip">Addressed by agent &mdash; no answer needed</span>
    </div>`;
  }
  if (foldsInDoc(c)) return foldedHtml(c);
  const changing = !!S.changing[c.id];
  if ((decisionAnswer(c) || c.withdrawn) && !changing) return answerBlockHtml(c);
  // Changing the choice: the options only; your notes stay as they are.
  // Changing keeps every way to answer, words included (Chang, 2026-10-31).
  const opts = withAnswerInWords(decisionOptions(dr));
  const wantsChanges = opts.some(o => o.id === 'changes');
  const hasCons = opts.some(o => !!o.consequence);
  const rec = typeof dr.recommendation === 'string' ? dr.recommendation : null;
  const kbd = !S.doc && showKbd(c);
  const id = escAttr(c.id);
  let btns = '';
  opts.forEach((o, i) => {
    const isRec = !!rec && canonicalOptionId(rec) === o.id;
    const cls = o.custom
      ? k('decision-custom', 'annotate-decision-custom') + (o.style ? k(' decision-style-', ' annotate-style-') + o.style : '')
      : k('', 'annotate-') + DECISION_BTN_CLASS[o.id];
    const action = o.custom ? 'custom' : o.id;
    const extra = o.custom ? ` data-option-id="${escAttr(o.id)}" data-option-label="${escAttr(o.labelText)}"` : '';
    const badge = isRec ? k('<span class="badge badge-ghost badge-xs decision-rec-badge">Recommended</span>', '<span class="annotate-decision-rec">Recommended</span>') : '';
    const cons = o.consequence ? `<span class="${k('decision-consequence', 'annotate-decision-consequence')}">${esc(o.consequence)}</span>` : '';
    const key = kbd && i < 9 ? `<kbd class="kbd kbd-xs">${i + 1}</kbd>` : '';
    btns += `<button type="button" class="${k('btn decision-btn', 'annotate-decision-btn annotate-opt-row')} ${cls}${isRec ? ' is-recommended' : ''}" data-decision-action="${action}" data-id="${id}"${extra}${isRec ? ' title="Recommended by the agent"' : ''}><span class="${k('decision-opt-head', 'annotate-opt-head')}">${key}<span class="${k('decision-opt-label', 'annotate-opt-label')}">${o.labelHtml}</span>${badge}</span>${cons}</button>`;
  });
  const changingNote = (c.decision && changing) ? `<div class="${k('decision-changing-note', 'annotate-decision-changing-note')}">
      <span>Pick a new answer. Your notes stay.</span>
      <button type="button" class="${k('btn btn-ghost btn-xs', 'annotate-decision-btn annotate-decision-cancel')}" data-decision-action="cancel-change" data-id="${id}">Cancel</button>
    </div>` : '';
  const hint = decisionHint[c.id];
  // A1: one optional box under the options; it goes with whichever option is
  // picked, and with none picked it is the answer at Send.
  const cmtHtml = S.doc
    ? `<textarea class="annotate-decision-ta annotate-decision-cmt" data-decision-say-ta="${id}" data-strip-say="${id}" data-wants-changes="${wantsChanges ? '1' : ''}" placeholder="${escAttr(hint && hint.ph ? hint.ph : 'Comment (optional)')}" rows="1" aria-label="Comment (optional)"></textarea>
    <div class="annotate-decision-cmt-hint" data-say-hint="${id}"></div>`
    : `<div class="decision-cmt">
      <div class="add-note">
        <textarea class="textarea textarea-sm decision-say-ta" data-decision-say-ta="${id}" data-wants-changes="${wantsChanges ? '1' : ''}" placeholder="${escAttr(hint && hint.ph ? hint.ph : 'Add a note (optional)')}" rows="1" aria-label="Note on #${NUM_MAP[c.id] || ''} (optional)"></textarea>
        <button type="button" class="btn btn-sm" data-note-action="add" data-id="${id}" title="Answer in words with this note">Add note</button>
      </div>
      ${kbd ? '<kbd class="kbd kbd-xs">C</kbd>' : ''}
      <div class="decision-cmt-hint" data-say-hint="${id}"></div>
    </div>`;
  // The document's card replaces the generated one, so it keeps the card's own
  // text when that says more than the prompt (the rail shows it above).
  const text = S.doc && typeof c.text === 'string' ? c.text.trim() : '';
  const textHtml = text && normText(text) !== normText(displayPrompt(c)) ? `<div class="annotate-decision-text">${esc(text)}</div>` : '';
  return `<div class="${k('decision-block', 'annotate-decision-item')}"${docItemAttr(c)}>
    ${S.doc ? '' : changingNote}
    ${promptHtml(c)}
    ${textHtml}
    ${changing ? '' : priorAnswerHtml(c) + discardedHtml(c)}
    ${renderDecisionMeta(dr)}
    ${S.doc ? changingNote : ''}
    ${renderDecisionContext(dr)}
    ${renderDecisionReco(opts, dr)}
    ${renderDecisionExcerpt(c, dr)}
    <div class="${k('decision-btns', 'annotate-decision-btns')}${hasCons ? ' has-consequences' : ''}" data-options>${btns}</div>
    ${S.doc ? '' : '<div class="decision-later-row">'}${decisionAnswer(c) ? '' : `<button type="button" class="${k('btn btn-ghost btn-sm decision-later', 'annotate-decision-btn annotate-decision-later')}" data-decision-action="later" data-later="${isSetAside(c) ? '0' : '1'}" data-id="${id}">${isSetAside(c) ? 'Back to Needs you' : 'Answer later'}</button>`}
    ${renderDecisionEvidence(c, dr)}${S.doc ? '' : '</div>'}
    ${looseEditorHtml(c)}
    ${cmtHtml}
    ${feedbackHtml(c)}
  </div>`;
}
// A question he has answered or set aside folds to one line at its place in
// the document, so the ones he can answer now sit close together (Chang,
// 2026-11-01). It folds only as the document is drawn from the shown store
// (load, Send, his own actions), never by a poll; a tap opens it, and a card
// with unsent typed text never folds.
function foldsInDoc(c) {
  return S.doc && !S.open[c.id] && !S.changing[c.id] && !editorOn(S.editing, c.id) && !(decisionHint[c.id] && decisionHint[c.id].error)
    && !String(DRAFTS['say:' + c.id] || '').trim() && (!!decisionAnswer(c) || isSetAside(c));
}
function foldedHtml(c) {
  const d = decisionAnswer(c), n = NUM_MAP[c.id], id = escAttr(c.id);
  const what = d ? (choiceLabel(c) || 'Answered in words') : 'Answer later';
  return `<div class="annotate-decision-item annotate-folded${d ? ' annotate-answered' : ''}" data-strip-item="${id}">
    <button type="button" class="annotate-folded-row" data-decision-action="unfold" data-id="${id}" aria-expanded="false" title="Open this question">${numChipHtml(c, 'annotate-decision-num')}<span class="annotate-folded-prompt">${esc(displayPrompt(c))}</span><span class="annotate-folded-what">${esc(what)}</span>${d && (d.save || numState(c) !== 'pending') ? stateTag(false, d) : ''}</button>
  </div>`;
}
// An agent that re-asks an answered question under a new number would make it
// read as a duplicate (Chang, 2026-11-19): the new card shows the latest sent
// answer to the same prompt, asked earlier in the same document. Copies of the
// same card already carry their answer (inherited), so they are skipped.
const promptKey = c => (c.doc || '') + '\n' + normText(displayPrompt(c)).toLowerCase();
// The answer the agent has, as submitted.py comment_view: a draft or a
// discarded pick falls back to the last sent one.
function sentAnswer(x) {
  const d = decisionAnswer(x);
  if (d && !d.round_pending && !d.discarded) return (d.delivery_id || x.delivery_id || x.flagged_for_session) ? d : null;
  return (x.decision_history || []).filter(h => h && h.verdict && !h.round_pending && !h.discarded).pop() || null;
}
// Sent answers by document and prompt, built once per rail render (ID_INDEX scope).
let PRIOR_INDEX = null;
function priorIndex() {
  if (ID_INDEX && PRIOR_INDEX && PRIOR_INDEX.scope === ID_INDEX) return PRIOR_INDEX.map;
  const map = new Map();
  for (const x of flattenStore(true)) {
    const d = x.decision_request && sentAnswer(x);
    if (!d || d.inherited || !normText(x.decision_request.prompt)) continue;
    const key = promptKey(x);
    if (!map.has(key)) map.set(key, []);
    map.get(key).push({ x, d });
  }
  PRIOR_INDEX = ID_INDEX ? { scope: ID_INDEX, map } : null;
  return map;
}
function priorAnswer(c) {
  const asked = Date.parse(c.decision_request.requested_at || c.created_at || '');
  const root = c.origin_id || c.id;
  let best = null;
  if (!normText(c.decision_request.prompt)) return null;
  for (const p of priorIndex().get(promptKey(c)) || []) {
    if (p.x.number === c.number || (p.x.origin_id || p.x.id) === root || !(Date.parse(p.d.ts) < asked)) continue;
    if (!best || Date.parse(p.d.ts) > Date.parse(best.d.ts)) best = p;
  }
  return best;
}
function priorAnswerHtml(c) {
  const p = priorAnswer(c);
  if (!p) return '';
  const when = new Date(p.d.ts).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const what = answerLabel({ ...p.x, decision: p.d }).text.trim().replace(/\s*\n+\s*/g, ' — ');
  const who = isMine(p.d.by) ? 'You' : authorLabel({ author: p.d.by });
  return `<div class="${k('decision-prior', 'annotate-decision-prior')}">${esc(who)} answered this on ${esc(when)}: <b>${esc(what)}</b></div>`;
}
function promptHtml(c) {
  if (!S.doc) return `<div class="decision-prompt">${ticketsHTML(displayPrompt(c))}</div>`;
  return `<div class="annotate-decision-prompt">${numChipHtml(c, 'annotate-decision-num')}<span class="annotate-decision-q">${esc(displayPrompt(c))}</span></div>`;
}
function docItemAttr(c) {
  return S.doc ? ` data-strip-item="${escAttr(c.id)}"` : '';
}
function feedbackHtml(c) {
  const h = decisionHint[c.id];
  return `<div class="${k('decision-feedback', 'annotate-decision-feedback')}${h && h.error ? ' is-error' : ''}" data-decision-feedback="${escAttr(c.id)}">${h && h.msg ? esc(h.msg) : ''}</div>`;
}
function normText(s) {
  return String(s || '').replace(/\s+/g, ' ').trim();
}
// The hint under the comment box says what typed text will do.
function syncSayHint(ta) {
  const answered = answeredCard(ta.dataset.decisionSayTa);
  syncAnswered(ta, answered);
  const hint = ta.closest('.decision-block, .annotate-decision-item')?.querySelector('[data-say-hint]');
  if (!hint) return;
  hint.textContent = !answered && (ta.value || '').trim()
    ? 'Saved with your choice. With no choice picked, it counts as your answer when you send.'
    : '';
}

// C3: rare actions in one ⋯ menu (Resolve, Re-open, Archive, Re-pin, …).
function cardMenuItems(c, cls) {
  const id = escAttr(c.id);
  const items = [];
  if (canEditComment(c)) items.push(`<li><button type="button" data-action="edit" data-id="${id}">${ico('pencil')} Edit</button></li>`);
  if (canDeleteComment(c)) items.push(`<li><button type="button" data-action="delete" data-id="${id}">Delete</button></li>`);
  if (c.status !== 'archived') {
    if (cls === 'review' || c.status === 'user_confirmed' || c.status === 'resolved_in_version') {
      items.push(`<li><button type="button" data-action="accept" data-id="${id}">Resolve</button></li>`);
      items.push(`<li><button type="button" data-action="reopen" data-id="${id}" data-anchor="${escAttr(c.anchor_id)}">Re-open</button></li>`);
    } else {
      items.push(`<li><button type="button" data-action="archive" data-id="${id}">Archive</button></li>`);
    }
    if (!isGeneralAnchor(c.anchor_id) && c.version === CURRENT_VERSION) {
      items.push(`<li><button type="button" data-action="repin" data-id="${id}" title="Click a new location in the document to move this comment's pin">&#128204; Re-pin</button></li>`);
    }
    if (c.status === 'resolved_in_version' && c.resolved_in_version && c.resolution_anchor_id) {
      items.push(`<li><button type="button" data-action="resolution" data-id="${id}">View resolution in ${esc(c.resolved_in_version)}</button></li>`);
    }
  } else {
    items.push(`<li><button type="button" data-action="restore" data-id="${id}">Restore</button></li>`);
  }
  return items.join('');
}
// Your own comment (not a question card) can be edited; the edit goes to the
// agent with the next Send (Chang, 2026-10-30).
const editingComment = {};
function isMine(author) {
  return !!author && (author === AUTHOR || !!(IDENTITY && (IDENTITY.reviewer_authors || [IDENTITY.email]).includes(author)));
}
function canEditComment(c) {
  return !pageReadOnly() && !c.pending && !c.decision_request && c.status !== 'archived' && isMine(c.author);
}
// Not sent and not answered: nothing to archive, so it can simply go (Chang,
// 2026-10-30). The server refuses anything else.
function canDeleteComment(c) {
  return canEditComment(c) && !c.flagged_for_session && !c.flagged_at && !(c.replies || []).length && !c.response_text && !c.round_pending;
}
function editBoxHtml(c) {
  return `<div class="comment-edit">
    <textarea class="textarea textarea-sm edit-ta" data-edit-for="${escAttr(c.id)}" rows="3" aria-label="Edit your comment"></textarea>
    <div class="comment-edit-ft">
      <button type="button" class="btn btn-ghost btn-xs" data-action="edit-cancel" data-id="${escAttr(c.id)}">Cancel</button>
      <button type="button" class="btn btn-primary btn-xs" data-action="edit-save" data-id="${escAttr(c.id)}">Save</button>
    </div>
  </div>${replyError[c.id] ? `<div class="decision-feedback is-error" role="alert">${esc(replyError[c.id])}</div>` : ''}`;
}
// ── A question card's answer: your choice and your notes ──────────────
// A second worded answer used to replace the first, and only the last one
// reached the agent (Chang, 2026-10-30, #2659 and #2671). Words are now
// notes: adding one never replaces another, each can be edited, and an
// unsent one deleted. The choice is separate and changing it keeps them.
// The first note lives in the decision; later ones are your replies.
const GENERATED_REPLY = /^(💬 Answer in words: |☑ Selected: |↻ Changes requested: |✓ Accepted|✗ Rejected|↺ Changed to )/;
const editingNote = {}; // 'id|key' while that note's editor is open
const notesSaving = new Set(); // 'id|key' while that note's edit is on its way
// #40118: the note editor is open on card `id`, here (`editing`: the list's or the document's).
const editorOn = (editing, id) => Object.keys(editing).some(k => k.startsWith(id + '|'));
// An answer whose save failed: its open note editor stays, and Save sends its choice with it.
const failedAnswer = {};
const answerOf = c => decisionAnswer(c) || failedAnswer[c.id] || { verdict: 'comment' };

// ── One question card in two places ──────────────────────────────────
// The rail and the document draw a question card with this one builder
// (renderDecisionBlock and the helpers it calls). adapter.js asks for the
// document's copy through stripCard below, so both copies share every rule and
// action. Each place keeps its own classes (the rail's daisyUI + shell.css, the
// document's adapter.js styles), and its own open, changing and editing state.
const RAIL_CARD = { doc: false, changing: decisionChanging, editing: editingNote,
  evOpen: decisionEvidenceOpen, evItemOpen: decisionEvidenceItemOpen, excerptOpen: decisionExcerptOpen };
const DOC_CARD = { doc: true, changing: {}, editing: {}, evOpen: {}, evItemOpen: {}, excerptOpen: {}, open: {}, x: null };
let S = RAIL_CARD; // the place being drawn
const k = (rail, doc) => S.doc ? doc : rail;
const surfaceOf = el => el.closest('[data-strip-item]') ? DOC_CARD : RAIL_CARD;
// Agent text: issue ids link in the rail; the document links its own (linkBoardIds).
const agentText = s => S.doc ? esc(s) : ticketsHTML(s);
const icon = name => S.doc ? ico(name).replace('<svg class="i" ', '<svg width="14" height="14" ') : ico(name);
// Redraw the place an action came from. The document's card is replaced at
// once, as the click lands; the counts message then brings the frame in line.
function redrawCard(el) {
  if (!surfaceOf(el).doc) return renderDrawer();
  const item = el.closest('[data-strip-item]');
  const fresh = item && stripCard(item.ownerDocument, item.dataset.stripItem, DOC_CARD.x);
  if (fresh) item.replaceWith(fresh);
  sendCommentCountsToFrame();
}
function withSurface(s, fn) {
  const was = S;
  S = s;
  try { return fn(); } finally { S = was; }
}
// The document's card for one question, wired to the same actions as the
// rail's; adapter.js places it. `x` is that document's excerpts.
function stripCard(doc, id, x) {
  const c = findCommentById(id);
  if (!c || !c.decision_request) return null;
  DOC_CARD.x = x || {};
  const t = doc.createElement('template');
  t.innerHTML = withSurface(DOC_CARD, () => renderDecisionBlock(c));
  const el = t.content.firstElementChild;
  if (!el) return null;
  el.querySelectorAll('[data-decision-say-ta]').forEach(ta => { ta.value = DRAFTS['say:' + id] || ''; syncSayHint(ta); });
  el.querySelectorAll('[data-note-edit]').forEach(ta => { ta.value = DOC_CARD.editing[id + '|' + ta.dataset.key] || ''; });
  wireDecisionActions(el, doc);
  wireNoteActions(el, doc);
  sayAnswered(el);
  return el;
}
// A read-only page has no questions to answer, only their answers.
function stripVerdictChip(doc, id) {
  const c = findCommentById(id);
  const d = c && decisionAnswer(c);
  if (!d) return null;
  const t = doc.createElement('template');
  t.innerHTML = `<div class="annotate-decision-item annotate-decision-resolved" data-strip-item="${escAttr(id)}"><span class="annotate-verdict-chip verdict-${escAttr(d.verdict)}">${esc(answerLabel(c).text)}</span></div>`;
  return t.content.firstElementChild;
}
function choiceLabel(c) {
  const d = decisionAnswer(c);
  if (!d || d.verdict === 'comment' || d.verdict === 'changes') return '';
  if (d.verdict === 'select') return String(d.text || '').split('\n\n')[0].replace(/^Selected:\s*/, '');
  const o = decisionOptions(c.decision_request || {}).find(o => o.id === d.verdict);
  return o ? o.labelText : (DECISION_VERDICT_LABEL[d.verdict] || d.verdict);
}
function decisionNote(c) {
  const d = decisionAnswer(c);
  if (!d || !d.text) return '';
  if (d.verdict === 'select' || /^Selected: /.test(d.text)) {
    const at = d.text.indexOf('\n\n');
    return at === -1 ? '' : d.text.slice(at + 2).trim();
  }
  return d.text.trim();
}
const tsOf = s => (typeof s === 'string' && new Date(s).getTime()) || 0; // the server's _iso_timestamp: 0 without a time
// The server's _note_unsent: new notes carry sent_at; older ones go by the card's last send.
function noteUnsent(c, r) {
  if (r.discarded_at) return false;
  if ('sent_at' in r) return !r.sent_at;
  return !c.flagged_at || tsOf(c.flagged_at) < tsOf(r.edited_at || r.ts);
}
function cardNotes(c) {
  const notes = [];
  const d = decisionAnswer(c);
  const dn = decisionNote(c);
  // 5wxh: an answer given by a reply stands in that reply's row, with its Edit and Delete.
  const inReply = dn && d.via === 'reply' && (c.replies || []).some(r => r.author === d.by && r.ts === d.ts && r.text === d.text && !r.discarded_at);
  if (dn && isMine(d.by) && !inReply) notes.push({ key: 'decision', text: dn, delivery_id: d.delivery_id, pending: !!(d.round_pending || d.pending), save: d.save });
  (c.replies || []).forEach((r, i) => {
    if (!isMine(r.author) || r.discarded_at || GENERATED_REPLY.test(r.text || '')) return;
    const pending = noteUnsent(c, r);
    notes.push({ key: 'r' + i, idx: i, ts: r.ts, text: r.text, delivery_id: r.delivery_id, pending, deletable: pending, save: r.save });
  });
  return notes;
}
// The card shows the add-note box itself, so typed text is a note, not stranded.
function hasAddNoteBox(c) {
  return !pageReadOnly() && !!c.decision_request && !!(decisionAnswer(c) || c.withdrawn) && c.status !== 'archived' && c.status !== 'resolved_in_version';
}
function stateTag(pending, c) {
  const cls = k('send-state', 'annotate-send-state');
  if (c && c.save) return `<span class="${cls} is-pending" title="The page asks until the server has it. You need not press again.">${savingText(c.save)}</span>`;
  return pending ? `<span class="${cls} is-pending" title="Saved here. Goes to the agent when you press Send.">Pending</span>`
    : `<span class="${cls}" title="Owner session delivery">${deliveryHtml(c && c.delivery_id)}</span>`;
}
// The answer's open editor while the card shows no such note (its save failed).
function looseEditorHtml(c) {
  const k = c.id + '|decision';
  return S.editing[k] !== undefined && !cardNotes(c).some(n => n.key === 'decision') ? noteHtml(c, { key: 'decision', text: '' }) : '';
}
function noteHtml(c, n) {
  const id = escAttr(c.id), key = escAttr(n.key);
  const btn = (action, rail, doc, label) => `<button type="button" class="${k(rail, 'annotate-decision-btn ' + doc)}" data-note-action="${action}" data-id="${id}" data-key="${key}"${label || ''}>`;
  if (S.editing[c.id + '|' + n.key] !== undefined) return `<div class="${k('answer-note', 'annotate-answer-note')} is-editing">
      <textarea class="${k('textarea textarea-sm note-edit-ta', 'annotate-decision-ta annotate-note-edit')}" data-note-edit="${id}" data-key="${key}" rows="3" aria-label="Edit your note"></textarea>
      <div class="${k('note-actions', 'annotate-note-actions')}">${btn('cancel', 'btn btn-ghost btn-xs', 'annotate-note-cancel')}Cancel</button>${btn('save', 'btn btn-primary btn-xs', 'annotate-note-save')}Save</button></div>
    </div>`;
  const iconBtn = (action, name, label, cls) => btn(action, 'btn btn-ghost btn-xs btn-square', 'annotate-note-icon ' + cls,
    ` aria-label="${label}" title="${k(label.split(' ')[0], label)}"`) + icon(name) + '</button>';
  return `<div class="${k('answer-note', 'annotate-answer-note')}">
      <div class="${k('answer-note-txt', 'annotate-answer-note-txt')}">${agentText(n.text)}</div>
      <div class="${k('note-actions', 'annotate-note-actions')}">${stateTag(n.pending, n)}${n.save && n.key !== 'decision' ? '' : iconBtn('edit', 'pencil', 'Edit note', 'annotate-note-edit-btn')}${n.deletable && !n.save ? iconBtn('delete', 'trash', 'Delete note', 'annotate-note-delete-btn') : ''}</div>
    </div>`;
}
function addNoteHtml(c) {
  const id = escAttr(c.id);
  return `<div class="${k('add-note', 'annotate-add-note')}">
      <textarea class="${k('textarea textarea-sm decision-say-ta', 'annotate-decision-ta annotate-decision-cmt')}" data-decision-say-ta="${id}"${S.doc ? ` data-strip-say="${id}"` : ''} rows="1" placeholder="Add a note…" aria-label="${S.doc ? 'Add a note' : 'Add a note to #' + (NUM_MAP[c.id] || '')}"></textarea>
      <button type="button" class="${k('btn btn-sm', 'annotate-decision-btn annotate-note-add')}" data-note-action="add" data-id="${id}">Add note</button>
    </div>`;
}
// An answered card: your choice (Change keeps your notes), then your notes,
// each with Pending/Sent, Edit and (while unsent) Delete, then "Add a note".
function answerBlockHtml(c) {
  const choice = choiceLabel(c);
  const notes = cardNotes(c);
  const d = decisionAnswer(c);
  const lbl = k('answer-lbl', 'annotate-answer-lbl');
  const choiceHtml = S.doc
    ? `<span class="annotate-answer-choice${choice ? '' : ' is-none'}">${esc(choice || 'None (answered in words)')}</span>`
    : `<span class="answer-choice">${choice ? esc(choice) : '<span class="answer-none">None (answered in words)</span>'}</span>`;
  return `<div class="${k('decision-block decision-answered', 'annotate-decision-item annotate-decision-resolved annotate-answered')}"${docItemAttr(c)}>
      ${promptHtml(c)}
      <div class="${k('answer-row', 'annotate-answer-row')}"><span class="${lbl}">Your choice</span>${choiceHtml}${choice ? stateTag(!!(d.round_pending || d.pending), d) : ''}${canChangeAnswer(c) ? `<button type="button" class="${k('btn btn-ghost btn-xs', 'annotate-decision-btn annotate-answer-change')}" data-decision-action="change" data-id="${escAttr(c.id)}">${choice ? 'Change' : 'Choose'}</button>` : ''}</div>
      ${discardedHtml(c)}
      ${notes.length ? `<div class="${k('answer-notes', 'annotate-answer-notes')}"><span class="${lbl}">Your notes</span>${notes.map(n => noteHtml(c, n)).join('')}</div>` : ''}${looseEditorHtml(c)}
      ${addNoteHtml(c)}
      ${feedbackHtml(c)}
      ${c.catalog_plan && !S.doc ? `<a href="#view=plans&plan=${encodeURIComponent(c.catalog_plan)}">Filed in Plans</a>` : ''}
      ${c.decision?.catalog_conflict && !S.doc ? '<p>A newer decision is current in Plans; this vote is preserved in history.</p>' : ''}
    </div>`;
}
async function apiReplyNote(id, idx, ts, text, typed, at) {
  const path = 'comments/' + encodeURIComponent(id) + '/replies/' + idx;
  if (text != null) return sure({ id: newSendId(), at, card: id, method: 'PUT', path, body: { ts, text, typed, stood: finished(id), over: [storedComment(id)?.replies?.[idx]?.text] } });
  try {
    const url = apiUrl('./api/' + path + authorQuery());
    return (await fetch(url + (url.includes('?') ? '&' : '?') + 'ts=' + encodeURIComponent(ts), { method: 'DELETE', signal: AbortSignal.timeout(SAVE_LIMIT) })).ok;
  } catch { return false; }
}
async function addNote(root, id) {
  const c = findCommentById(id);
  const text = c && sayDraft(c);
  if (!text) return;
  const drafts = DRAFTS, typed = drafts['say:' + id];
  // No answer yet: the first note answers the card in words.
  if (!decisionAnswer(c)) return submitDecision(root, id, 'comment', text, undefined, typed);
  return postNote(id, 'say:' + id, typed, drafts);
}
// A note on a question, or a reply: it shows on the card at once, and its box is free for the next one.
function postNote(id, key, typed, drafts) {
  const text = typed.trim();
  return carryNote(newSave({ card: id, path: 'comments/' + encodeURIComponent(id) + '/reply', key, words: typed,
    body: Object.assign({ text, typed: typedOf(key, text) }, whoAmI()) }), drafts);
}
async function carryNote(save, drafts) {
  const id = save.card, isSay = save.key.startsWith('say:');
  const note = Object.assign({ text: save.body.text, ts: new Date(save.at).toISOString(), pending: true, save }, whoAmI());
  const cleared = () => {
    if (isSay) clearSayDraft(id, save.words, drafts);
    else if ((drafts[id] || '') === save.words) {
      setDraft(id, '', drafts);
      document.querySelectorAll('#comment-list [data-reply-for="' + cssEsc(id) + '"]').forEach(ta => { ta.value = ''; });
    }
  };
  // A read may bring it as saved while the answer to the save is still on its way.
  addPendingEdit(note, () => {
    const cur = storedComment(id);
    if (cur && !(cur.replies || []).some(r => r === note || (r.typed || []).some(t => t.id === save.id))) (cur.replies = cur.replies || []).push(note);
  });
  if (save.kept) cleared();
  delete replyError[id];
  delete decisionHint[id];
  drawSaves();
  const saved = await saveInTurn(id, save.kept ? null : save.words, () => sure(save));
  pendingEdits.delete(note);
  const cur = storedComment(id), i = cur ? (cur.replies || []).indexOf(note) : -1;
  if (i !== -1) cur.replies.splice(i, 1);
  if (saved) {
    if (!save.kept) cleared();
    // The card as the server answered: only it is drawn, and nothing is read. The next poll brings the rest.
    keepSaved(saved);
    markReadAfterAction(id, true);
    renderVersionRail();
    updateSendState();
    document.dispatchEvent(new CustomEvent('annotate:store'));
  } else {
    if (isSay) decisionHint[id] = { msg: notSaved(), error: true }; else replyError[id] = notSaved();
    giveBack(save, drafts);
    drawSaves();
  }
}
async function saveNote(root, id, key, text) {
  const c = findCommentById(id);
  if (!c || !text) return false;
  const ids = typedOf('note:' + id + '|' + key, text);
  if (key === 'decision') {
    const d = answerOf(c);
    const verdict = d.verdict;
    const body = verdict === 'select' ? choiceLabel({ ...c, decision: d }) + '\n\n' + text : text;
    // No box text goes with it, so the add-note box keeps what it holds.
    return !!(await submitDecision(root, id, verdict, body, d.option_id, null, ids));
  }
  const n = cardNotes(c).find(n => n.key === key);
  const ok = n && await saveInTurn(id, null, at => apiReplyNote(id, n.idx, n.ts, text, ids, at));
  if (ok) { await refreshStore(id); markReadAfterAction(id); }
  return !!ok;
}
async function deleteNote(id, key) {
  const n = cardNotes(findCommentById(id) || {}).find(n => n.key === key);
  if (!n || !n.deletable || !confirm('Delete this note? It has not been sent.')) return;
  if (await saveInTurn(id, null, () => apiReplyNote(id, n.idx, n.ts, null))) await refreshStore(id);
  else { alert('Could not delete the note; it may have just been sent. Edit it instead.'); await refreshStore(id); }
}
// `scope` is where the card's boxes live: the rail list, or the document.
function wireNoteActions(root, scope = root) {
  root.querySelectorAll('[data-note-action]').forEach(btn => btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    const { id, key } = btn.dataset;
    const k = id + '|' + key;
    const action = btn.dataset.noteAction;
    if (action === 'add') return addNote(scope, id);
    if (action === 'delete') return deleteNote(id, key);
    if (surfaceOf(btn).doc) return docNoteAction(btn, scope, id, key, action);
    if (action === 'edit') {
      editingNote[k] = true;
      renderDrawer();
      const ta = document.querySelector('#comment-list [data-note-edit="' + cssEsc(id) + '"][data-key="' + cssEsc(key) + '"]');
      if (ta) { ta.focus(); ta.selectionStart = ta.selectionEnd = ta.value.length; }
      return;
    }
    if (action === 'cancel') { delete editingNote[k]; typeDraft('note:' + k, ''); return renderDrawer(); }
    if (action === 'save') {
      const ta = scope.querySelector('[data-note-edit="' + cssEsc(id) + '"][data-key="' + cssEsc(key) + '"]');
      const text = (ta && ta.value || '').trim();
      if (!text) return;
      btn.disabled = true;
      delete editingNote[k];
      // em5q N1: the editor stays shut while its save is on its way; the draft clears only if it still reads what was saved.
      const drafts = DRAFTS, typed = drafts['note:' + k];
      notesSaving.add(k);
      let ok = false;
      try { ok = await saveNote(scope, id, key, text); } finally { notesSaving.delete(k); }
      if (ok) { if (drafts['note:' + k] === typed) setDraft('note:' + k, '', drafts); else renderDrawer(); }
      else {
        setDraft('note:' + k, text);
        editingNote[k] = true;
        renderDrawer();
        setDecisionFeedback(document, id, notSaved(), true);
      }
    }
  }));
  root.querySelectorAll('[data-note-edit]').forEach(ta => ta.addEventListener('input', () => {
    const k = ta.dataset.noteEdit + '|' + ta.dataset.key;
    if (surfaceOf(ta).doc) DOC_CARD.editing[k] = ta.value;
    else typeDraft('note:' + k, ta.value);
  }));
  root.querySelectorAll('[data-action="open-card"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    cardExpanded[btn.dataset.id] = true;
    renderDrawer();
    const ta = document.querySelector('#comment-list [data-decision-say-ta="' + cssEsc(btn.dataset.id) + '"]');
    if (ta) ta.focus();
  }));
}
// A note action on the document's card: its editor state is the document's own.
async function docNoteAction(btn, scope, id, key, action) {
  const k = id + '|' + key;
  if (action === 'edit') {
    const n = cardNotes(findCommentById(id) || {}).find(n => n.key === key);
    DOC_CARD.editing[k] = n ? n.text : '';
  } else if (action === 'cancel') {
    delete DOC_CARD.editing[k];
  } else if (action === 'save') {
    const ta = btn.closest('[data-strip-item]').querySelector('[data-note-edit][data-key="' + cssEsc(key) + '"]');
    const text = (ta && ta.value || '').trim();
    if (!text) return;
    btn.disabled = true;
    if (!(await saveNote(scope, id, key, text))) {
      btn.disabled = false;
      setDecisionFeedback(scope, id, notSaved(), true);
      return;
    }
    // Words typed on while the save was on its way stay in the editor.
    if ((DOC_CARD.editing[k] || '').trim() === text) delete DOC_CARD.editing[k];
  }
  redrawCard(btn);
}
// Pending: saved here, not sent to the agent yet. Sent: in a Send (or round).
function sendStateHtml(c) {
  if (!isMine(c.author) && !(c.decision && isMine(c.decision.by))) return '';
  const save = (c.decision && c.decision.save) || ((c.replies || []).find(r => r.save) || {}).save;
  if (save) return stateTag(true, { save });
  // A numbered card says Pending with its yellow number chip.
  if (needsPush(c) || isRoundPending(c) || strandedSay(c)) return NUM_MAP[c.id] ? '' : '<span class="send-state is-pending" title="Saved here. Goes to the agent when you press Send.">Pending</span>';
  if (c.flagged_for_session || (c.decision && !c.decision.round_pending && !c.decision.discarded)) return stateTag(false, c); // a discarded one went nowhere
  return '';
}
function cardMenuHtml(c, cls) {
  const num = NUM_MAP[c.id];
  const open = openMenuId === c.id;
  return `<button type="button" class="btn btn-ghost btn-xs btn-square citem-menu-btn" data-action="menu" data-id="${escAttr(c.id)}" aria-haspopup="menu" aria-expanded="${open ? 'true' : 'false'}" aria-label="More actions${num ? ' for #' + num : ''}" title="More actions">${ico('more')}</button>`;
}
function cardMenuPanel(c, cls) {
  return `<ul class="menu menu-sm citem-menu" role="menu" data-menu-for="${escAttr(c.id)}"${openMenuId === c.id ? '' : ' hidden'}>${cardMenuItems(c, cls)}</ul>`;
}
// A1: a reply box only once the agent has said something on this item.
function agentResponded(c) {
  if (c.response_text) return true;
  if ((c.replies || []).some(r => isAgentAuthor(r.author))) return true;
  return !c.decision_request && isAgentAuthor(c.author);
}
function isLineCard(c) {
  if (cardExpanded[c.id] || decisionChanging[c.id] || strandedSay(c) || editorOn(editingNote, c.id)) return false;
  if (!c.decision_request || c.status === 'archived' || (c.withdrawn && !decisionAnswer(c))) return false;
  return !!decisionAnswer(c) || c.status === 'resolved_in_version' || c.status === 'addressed_by_agent';
}

// U-10: an open card from a newer version than the one on screen says so,
// with the way to its version; one-line cards too, as in final/ (UI-19).
function newerLocationHtml(c) {
  const news = NEWS.has(c.id) ? '<div class="citem-loc" role="status">Something new on this card — <button type="button" class="btn btn-link btn-xs" data-news-refresh>Refresh</button></div>' : '';
  return news + (isNewerThanViewed(c) && inScope(c)
    ? `<div class="citem-loc unified-newer-location">Not in ${esc(CURRENT_VERSION)} — <button type="button" class="btn btn-link btn-xs" data-action="goto" data-id="${escAttr(c.id)}" data-anchor="${escAttr(c.anchor_id)}" data-version="${escAttr(c.version)}">open ${esc(c.version)}</button></div>`
    : '');
}
// UI-23: a long comment is clamped to a few lines in its card; final/'s
// "Show more" / "Show less" (as on quoted excerpts) appears only when the
// clamp cuts the text off (see syncExcerptClamps).
const commentTextOpen = {};
// v9o: the error of a reply that failed.
const replyError = {};
function commentTextHtml(c) {
  const text = String(c.text == null ? '' : c.text);
  if (text.length < 400 && (text.match(/\n/g) || []).length < 10) return `<div class="citem-txt">${ticketsHTML(text)}</div>`;
  const open = !!commentTextOpen[c.id];
  const tid = idFor('txt|' + c.id);
  return `<div class="citem-txt is-clampable${open ? ' is-open' : ''}" id="${tid}">${ticketsHTML(text)}</div><button type="button" class="decision-excerpt-more citem-txt-more" data-action="text-more" data-id="${escAttr(c.id)}" aria-controls="${tid}" aria-expanded="${open ? 'true' : 'false'}" hidden>${open ? 'Show less' : 'Show more'}</button>`;
}
function renderCItem(c) {
  const cls = classify(c);
  const num = NUM_MAP[c.id];
  const numHtml = numChipHtml(c, 'citem-num');
  const rstate = readStateOf(c);
  const unreadCls = rstate !== 'read' ? ' is-unread' : '';
  const hl = c.id === highlightedCommentId ? ' hl' : '';

  // C1: an answered card is one line: number, question → answer, Change.
  if (isLineCard(c)) {
    const a = answerLabel(c);
    return `<div class="citem is-line${hl}${unreadCls}" data-comment-id="${escAttr(c.id)}" title="Click to show this comment's location in the document">
      <div class="citem-line">
        ${numHtml}
        <span class="citem-line-txt"><span class="citem-line-q">${ticketsHTML(displayPrompt(c))}</span><span class="citem-line-arrow" aria-hidden="true">&rarr;</span><span class="ans${a.muted ? ' is-muted' : ''}">${esc(a.text)}</span></span>
        ${sendStateHtml(c)}
        ${hasAddNoteBox(c) ? `<button type="button" class="btn btn-ghost btn-xs btn-square change-btn" data-action="open-card" data-id="${escAttr(c.id)}" aria-label="Edit your answer to #${num || ''}" title="Edit your answer">${ico('pencil')}</button>` : ''}
        ${cardMenuHtml(c, cls)}
      </div>
      ${c.catalog_plan ? `<a href="#view=plans&plan=${encodeURIComponent(c.catalog_plan)}">Filed in Plans</a>` : ''}
      ${c.decision?.catalog_conflict ? '<p>A newer decision is current in Plans; this vote is preserved in history.</p>' : ''}
      ${cardMenuPanel(c, cls)}${newerLocationHtml(c)}
    </div>`;
  }

  const decisionCls = isUnresolvedDecision(c) ? ' decision-required' : '';
  // B3: the latest reply inline; older ones behind "n earlier replies".
  // The saved answer is already rendered below. Omit only the server's
  // duplicate reply for that exact decision; keep user replies and history.
  const d = !decisionChanging[c.id] && decisionAnswer(c);
  const generatedAnswer = d && ((d.verdict === 'comment' ? '💬 Answer in words: '
    : d.verdict === 'changes' ? '↻ Changes requested: '
    : d.verdict === 'select' ? '☑ Selected: ' : '') +
    (['comment', 'changes', 'select'].includes(d.verdict) ? (d.text || '')
      : (DECISION_VERDICT_TEXT[d.verdict] || d.verdict) + (d.text ? '\n\n' + d.text : '')));
  const replies = (c.replies || []).filter(r => !r.discarded_at && !(c.decision_request && isMine(r.author) && !GENERATED_REPLY.test(r.text || ''))).filter(r => !(d && r.ts === d.ts && r.author === d.by &&
    (r.text === generatedAnswer || r.text.startsWith(generatedAnswer + '\n\n(revised verdict'))));
  const renderReply = r => `
    <div class="thread-reply${r.pending ? ' is-pending' : ''}">
      <div class="thread-reply-hdr">${esc(authorLabel(r))} &middot; ${r.pending ? savingText(r.save) : esc(fmtTs(r.ts))}</div>
      <div>${ticketsHTML(r.text)}</div>
    </div>`;
  let replyHtml = '';
  if (replies.length > 1) {
    const n = replies.length - 1;
    const open = !!earlierOpen[c.id];
    const lid = idFor('er|' + c.id);
    replyHtml += `<button type="button" class="earlier-toggle" data-action="earlier" data-id="${escAttr(c.id)}" aria-expanded="${open ? 'true' : 'false'}" aria-controls="${lid}">${ico('chevRight')}${n} earlier repl${n === 1 ? 'y' : 'ies'}</button>
      <div class="earlier-list" id="${lid}"${open ? '' : ' hidden'}>${replies.slice(0, -1).map(renderReply).join('')}</div>`;
  }
  if (replies.length) replyHtml += renderReply(replies[replies.length - 1]);
  const agentReplyHtml = c.response_text ? `
    <div class="agent-reply">
      <div class="agent-reply-hdr">Agent response</div>
      <div>${ticketsHTML(c.response_text)}</div>
    </div>` : '';

  const showReply = !pageReadOnly() && c.status !== 'archived' && agentResponded(c) && !isUnresolvedDecision(c) && !decisionChanging[c.id] && !hasAddNoteBox(c);
  const replyFormHtml = showReply ? `
    <div class="reply-form">
      <textarea class="textarea textarea-sm reply-ta" data-reply-for="${escAttr(c.id)}" placeholder="Add a reply&hellip;" rows="2"></textarea>
      <button class="btn btn-sm reply-submit" data-action="reply" data-id="${escAttr(c.id)}">Post reply</button>
    </div>${replyError[c.id] ? `<div class="decision-feedback is-error" role="alert">${esc(replyError[c.id])}</div>` : ''}` : '';

  // Location: always visible, never a silent no-op (2.20). C2: decision
  // cards carry "Open in document" on their quoted excerpt instead.
  const decisionHtml = renderDecisionBlock(c);
  const hasExcerptLink = decisionHtml.indexOf('data-excerpt-goto') !== -1;
  let locHtml = '';
  if (isGeneralAnchor(c.anchor_id)) {
    locHtml = `<div class="citem-loc unavailable">General feedback &mdash; not tied to a location</div>`;
  } else if (gotoUnavailable[c.id]) {
    locHtml = `<div class="citem-loc unavailable">Location unavailable in this version
        <button class="btn btn-ghost btn-xs err" data-action="goto" data-id="${escAttr(c.id)}" data-anchor="${escAttr(c.anchor_id)}" data-version="${escAttr(gotoVersionFor(c))}" title="Content may have been restructured since this comment was made">&#10007; Not found</button>
      </div>`;
  } else if (!hasExcerptLink) {
    locHtml = `<div class="citem-loc">${openDocBtn(c)}</div>`;
  }
  const collapseHtml = (c.decision_request && cardExpanded[c.id] && !decisionChanging[c.id] && (decisionAnswer(c) || c.status === 'resolved_in_version' || c.status === 'addressed_by_agent'))
    ? `<button type="button" class="btn btn-ghost btn-xs btn-square collapse-btn" data-action="collapse" data-id="${escAttr(c.id)}" aria-label="Collapse to one line" title="Collapse">${ico('chevUp')}</button>`
    : '';
  // U-03: the phrase the reviewer selected when commenting.
  const quote = c.target && c.target.selected_quote;
  const quoteHtml = quote ? `<blockquote class="unified-selected-quote">“${esc(quote)}”</blockquote>` : '';
  // U-10: an open card from a newer version than the one on screen.
  const newerHtml = newerLocationHtml(c);
  const navKeys = showKbd(c) ? '<span class="citem-kbd"><kbd class="kbd kbd-xs" title="Previous card">A</kbd><kbd class="kbd kbd-xs" title="Next card">F</kbd></span>' : '';

  return `<div class="citem${hl}${unreadCls}${decisionCls}${c.pending ? ' is-pending' : ''}" data-comment-id="${escAttr(c.id)}" title="Click to show this comment's location in the document">
    <div class="citem-node">
      ${numHtml}
      <span class="citem-node-name">${imageTag(c.target) ? `<span class="citem-img-id">${imageTag(c.target)}</span> ` : ''}${esc(anchorLabel(c))}</span>
      <span class="citem-meta"><span class="citem-author">${esc(authorLabel(c).replace(/^agent:/, ''))}</span>
        <span>${c.pending ? savingText(c.save) : fmtTs(c.created_at) + (c.edited_at ? ' (edited)' : '')} ${c.pending ? '' : sendStateHtml(c)}</span></span>
      ${navKeys}${collapseHtml}${c.pending ? '' : cardMenuHtml(c, cls)}
    </div>
    ${c.pending ? '' : cardMenuPanel(c, cls)}
    ${locHtml}
    ${editingComment[c.id] ? editBoxHtml(c) : sameText(c.text, c.decision_request && (c.decision_request.prompt || '')) ? '' : commentTextHtml(c)}
    ${agentReplyHtml}
    ${replyHtml}
    ${quoteHtml}${newerHtml}
    ${decisionHtml}
    ${strandedSay(c) && !hasAddNoteBox(c) ? strandedSayHtml(c) : ''}
    ${replyFormHtml}
  </div>`;
}
// The card's own text is left out when it only repeats the question (the
// body strip in adapter.js already does this).
function sameText(a, b) {
  const n = s => String(s || '').replace(/^\s*(?:Q|#)\s*\d+[\s:.\-—–]*/i, '').replace(/\s+/g, ' ').trim().toLowerCase();
  return !!b && n(a) === n(b);
}
function openDocBtn(c, extraAttr) {
  return `<button type="button" class="open-doc" data-action="goto" data-id="${escAttr(c.id)}" data-anchor="${escAttr(c.anchor_id)}" data-version="${escAttr(gotoVersionFor(c))}"${extraAttr || ''}>${ico('locate')}Open in document</button>`;
}

// The user acted on the comment, so they have unambiguously seen its current
// state: re-sync read state to the post-action sig (otherwise their own reply
// or reopen would flag the card as NEW activity). Must run AFTER the store
// refresh so the sig reflects the post-action comment, then re-render.
function markReadAfterAction(commentId, onlyCard = false) {
  const c = findCommentById(commentId);
  if (c && c.status !== 'archived') {
    markRead([c]);
    renderDrawer(onlyCard ? commentId : null);
    sendCommentCountsToFrame(onlyCard ? c.anchor_id : null, onlyCard ? commentId : null);
  }
}

function wireCardActions(root, scope = root) {
  // U-14: each card is a named, focusable group; Enter opens it.
  // U-04: hovering a card outlines what it is about in the document.
  root.querySelectorAll('.citem').forEach(card => {
    const c = findCommentById(card.dataset.commentId);
    if (!c) return;
    card.tabIndex = 0;
    card.setAttribute('role', 'group');
    card.setAttribute('aria-label', 'Feedback #' + (NUM_MAP[c.id] || '') + ' · ' + displayPrompt(c));
    card.addEventListener('keydown', e => {
      if (e.key !== 'Enter' || e.target !== card) return;
      e.preventDefault();
      card.click();
      const next = scope.querySelector('[data-comment-id="' + cssEsc(c.id) + '"]');
      if (next) next.focus();
    });
    const hover = on => {
      if (gotoVersionFor(c) !== CURRENT_VERSION || isGeneralAnchor(c.anchor_id)) return;
      postToFrame({ type: 'annotate:card-hover', anchorId: c.anchor_id, target: c.target || null, on });
    };
    // Mouse only: on a tap the highlight made iPad drop the click (see adapter.js byMouse).
    card.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') hover(true); });
    card.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') hover(false); });
  });
  // Whole-card click navigates (T1). On a one-line answered card (C1) it
  // also expands the card.
  root.querySelectorAll('.citem').forEach(card => card.addEventListener('click', (e) => {
    if (e.target.closest('button, textarea, a, input, select, .citem-menu')) return;
    const c = findCommentById(card.dataset.commentId);
    if (!c) return;
    markRead([c]);
    highlightedCommentId = c.id;
    if (card.classList.contains('is-line')) cardExpanded[c.id] = true;
    if (isGeneralAnchor(c.anchor_id)) {
      renderDrawer();
      sendCommentCountsToFrame();
      return;
    }
    // Fix (not a sheet item): rebuild the body strips BEFORE asking the
    // document to scroll. 2.20.3 did it after, so the strip the scroll was
    // aimed at was replaced mid-flight and decision cards read "Not found".
    sendCommentCountsToFrame();
    goToCommentLocation(c.anchor_id, gotoVersionFor(c), c.id);
  }));
  // D3 item 3 (2.20): focus entering a card's box navigates too, quietly.
  root.querySelectorAll('.citem').forEach(card => card.addEventListener('focusin', (e) => {
    if (!e.target.closest('textarea, input')) return;
    const c = findCommentById(card.dataset.commentId);
    if (!c || isGeneralAnchor(c.anchor_id)) return;
    if (highlightedCommentId === c.id) return;
    markRead([c]);
    sendCommentCountsToFrame();
    // Keep the phone composer reachable, and a box on a card of another version where he pressed (that version's list has
    // the card in a closed section); explicit Open in document still navigates.
    if (isMobileLayout() || gotoVersionFor(c) !== CURRENT_VERSION) {
      highlightedCommentId = c.id;
      markActiveCardInPlace(c.id);
    } else goToCommentLocation(c.anchor_id, gotoVersionFor(c), c.id, { quiet: true });
  }));
  // C3: the ⋯ menu
  root.querySelectorAll('[data-action="menu"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const id = btn.dataset.id;
    openMenuId = openMenuId === id ? null : id;
    scope.querySelectorAll('.citem-menu').forEach(m => { m.hidden = m.dataset.menuFor !== openMenuId; });
    scope.querySelectorAll('[data-action="menu"]').forEach(b => b.setAttribute('aria-expanded', b.dataset.id === openMenuId ? 'true' : 'false'));
    const first = openMenuId && scope.querySelector('.citem-menu[data-menu-for="' + cssEsc(openMenuId) + '"] button');
    if (first) first.focus();
  }));
  const closeMenuThen = (fn) => async (e) => {
    e.stopPropagation();
    openMenuId = null;
    await fn(e.currentTarget);
  };
  root.querySelectorAll('[data-action="earlier"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const open = !earlierOpen[btn.dataset.id];
    earlierOpen[btn.dataset.id] = open;
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    const list = document.getElementById(btn.getAttribute('aria-controls'));
    if (list) list.hidden = !open;
  }));
  root.querySelectorAll('[data-action="collapse"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    delete cardExpanded[btn.dataset.id];
    renderDrawer();
  }));
  root.querySelectorAll('[data-action="accept"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    await apiAccept(b.dataset.id);
    await refreshStore(b.dataset.id);
  })));
  root.querySelectorAll('[data-action="archive"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    await apiArchive(b.dataset.id);
    await refreshStore(b.dataset.id);
  })));
  root.querySelectorAll('[data-action="restore"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    await apiRestore(b.dataset.id);
    await refreshStore(b.dataset.id);
    markReadAfterAction(b.dataset.id);
  })));
  root.querySelectorAll('[data-action="reopen"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    await apiPutComment(b.dataset.id, { status: 'open' });
    await refreshStore(b.dataset.id);
    markReadAfterAction(b.dataset.id);
  })));
  root.querySelectorAll('[data-action="resolution"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    const c = findCommentById(b.dataset.id);
    if (!c || !c.resolved_in_version || !c.resolution_anchor_id) return;
    goToCommentLocation(c.resolution_anchor_id, c.resolved_in_version, null);
  })));
  root.querySelectorAll('[data-action="repin"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    renderDrawer();
    startRepin(b.dataset.id);
  })));
  root.querySelectorAll('[data-action="edit"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    editingComment[b.dataset.id] = true;
    renderDrawer();
    const ta = document.querySelector('#comment-list [data-edit-for="' + cssEsc(b.dataset.id) + '"]');
    if (ta) { ta.focus(); ta.selectionStart = ta.selectionEnd = ta.value.length; }
  })));
  root.querySelectorAll('[data-action="delete"]').forEach(btn => btn.addEventListener('click', closeMenuThen(async (b) => {
    if (!confirm('Delete this comment? It has not been sent, so the agent never sees it.')) return;
    if (await apiDelete(b.dataset.id)) {
      delete editingComment[b.dataset.id];
      setDraft('edit:' + b.dataset.id, '');
      await refreshStore(b.dataset.id);
    } else {
      alert('Could not delete this comment; it may have just been sent. Archive it instead.');
      await refreshStore(b.dataset.id);
    }
  })));
  root.querySelectorAll('.edit-ta').forEach(ta => ta.addEventListener('input', () => typeDraft('edit:' + ta.dataset.editFor, ta.value)));
  root.querySelectorAll('[data-action="edit-cancel"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    delete editingComment[btn.dataset.id];
    typeDraft('edit:' + btn.dataset.id, '');
    renderDrawer();
  }));
  root.querySelectorAll('[data-action="edit-save"]').forEach(btn => btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    const id = btn.dataset.id;
    const c = findCommentById(id);
    const ta = scope.querySelector('[data-edit-for="' + cssEsc(id) + '"]');
    const text = (ta && ta.value || '').trim();
    if (!c || !text) return;
    btn.disabled = true;
    // Saved text goes to the agent with the next Send; a closed comment re-opens.
    const patch = { text, typed: typedOf('edit:' + id, text), ...(c.status === 'open' ? {} : { status: 'open' }) };
    if (await saveInTurn(id, null, at => apiPutComment(id, patch, at))) { // em5q: a Send waits for it and holds the card if it fails
      delete editingComment[id];
      setDraft('edit:' + id, '');
      await refreshStore(id);
      markReadAfterAction(id);
    } else {
      btn.disabled = false;
      replyError[id] = notSaved();
      renderDrawer();
    }
  }));
  root.querySelectorAll('[data-action="reply"]').forEach(btn => btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    const id = btn.dataset.id;
    const ta = scope.querySelector('[data-reply-for="' + cssEsc(id) + '"]');
    const text = (ta && ta.value || '').trim();
    const c = storedComment(id);
    if (!text || !c) { if (ta) ta.focus(); return; }
    const drafts = typedDrafts(id); // the box's document, even if another is entered by the answer
    setDraft(id, ta.value, drafts);
    postNote(id, id, ta.value, drafts);
  }));
}

// ── One-click decision buttons ───────────────────────────────────────
function setDecisionFeedback(root, id, msg, isError) {
  const el = root.querySelector('[data-decision-feedback="' + cssEsc(id) + '"]');
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle('is-error', !!isError);
}
function setDecisionButtonsDisabled(root, id, disabled) {
  root.querySelectorAll('[data-options] > [data-id="' + cssEsc(id) + '"]').forEach(b => { b.disabled = disabled; });
}

// A1: the one comment box under the options. Its text goes with whichever
// option is clicked (2.20's optional note); null when empty.
function sayBoxText(root, id) {
  const ta = root.querySelector('[data-decision-say-ta="' + cssEsc(id) + '"]');
  return (ta ? ta.value : DRAFTS['say:' + id]) || '';
}
function decisionCommentText(root, id) {
  return sayBoxText(root, id).trim() || null;
}

// v9o: the answer shows at once (the card, its strip and the counts); the
// comment box keeps its draft until the server has the answer, and a failure
// puts the card back as it was, text included.
// em5q: `typed`, the box's text this save carries (its draft is cleared only
// while it still reads exactly that). Saves on one card (answers, notes, note
// edits) go one after another, so a late answer to an earlier one never covers
// a later one, and a Send waits for them (submitPage). `ids`: see typedOf.
const cardSaves = new Map(); // card id → { post, typed }
const covered = new WeakMap(); // an answer on its way → the saved one under it, which a failure puts back
async function saveInTurn(id, typed, send) {
  const at = Date.now(); // the press, also when it waits for its turn
  const save = { typed, post: Promise.resolve(cardSaves.get(id)?.post).then(() => send(at)) };
  cardSaves.set(id, save);
  try { return await settlePending(save.post); } finally { if (cardSaves.get(id) === save) cardSaves.delete(id); }
}
async function submitDecision(root, id, verdict, text, optionId, typed = null, ids = typedOf('say:' + id, typed)) {
  return carryAnswer(root, newSave({ card: id, path: 'comments/' + encodeURIComponent(id) + '/decision', key: 'say:' + id, words: typed || '',
    body: Object.assign({ verdict, text: text || undefined, typed: ids, option_id: optionId, defer_push: true,
      evidence: document.getElementById('content-frame')?.contentWindow?.__ANNOTATE_CONTENT_META__?.evidence?.[id] }, whoAmI()) }), typedDrafts('say:' + id));
}
async function carryAnswer(root, save, drafts) {
  const id = save.card, { verdict, text, option_id } = save.body;
  setDecisionButtonsDisabled(root, id, true);
  const was = { changing: decisionChanging[id], docChanging: DOC_CARD.changing[id], expanded: cardExpanded[id] };
  const optimistic = { verdict, text, option_id, by: IDENTITY ? IDENTITY.email : AUTHOR,
    ts: new Date(save.at).toISOString(), round_pending: true, pending: true, save };
  // The card it went on and what it replaced (a store read meanwhile puts
  // it on the fresh copy of the card).
  let holder = null, prior = null;
  addPendingEdit(optimistic, () => {
    const cur = storedComment(id);
    if (cur && cur.decision !== optimistic) {
      holder = cur; prior = covered.has(cur.decision) ? covered.get(cur.decision) : cur.decision; cur.decision = optimistic;
      covered.set(optimistic, prior);
    }
  });
  delete decisionChanging[id];
  delete DOC_CARD.changing[id];
  delete decisionHint[id];
  if (save.kept) clearSayDraft(id, save.words, drafts);
  drawSaves();
  const win = (root.ownerDocument || root).defaultView || window;
  const result = await saveInTurn(id, save.kept ? null : save.words, () => sure(save, win));
  pendingEdits.delete(optimistic);
  if (!result) {
    if (holder && holder.decision === optimistic) holder.decision = prior;
    if (overtaken) cardExpanded[id] = true; // folded, the card would not show the line about the refused choice
    else {
      if (was.changing) decisionChanging[id] = true;
      if (was.docChanging) DOC_CARD.changing[id] = true;
      if (was.expanded) cardExpanded[id] = true;
      failedAnswer[id] = optimistic;
    }
    // The choice stays readable: on a card that was closed meanwhile it goes in the box with the words, and goes when they
    // are sent; on one answered elsewhere the line names it.
    const choice = choiceLabel(Object.assign({}, storedComment(id), { decision: save.body }));
    if (closedSince) save.words = [choice, save.words].filter(Boolean).join('\n\n');
    // Kept as state: the document redraws its card after this returns.
    decisionHint[id] = { msg: closedSince ? refusedWhy[0].toUpperCase() + refusedWhy.slice(1) + '. Your answer was not saved.'
      : notSaved(!!save.words) + (overtaken && choice ? ' Your choice was: ' + choice + '.' : ''), error: true };
    giveBack(save, drafts);
    drawSaves();
    setDecisionFeedback(root, id, decisionHint[id].msg, true);
    setDecisionButtonsDisabled(root, id, false);
    return null;
  }
  delete decisionChanging[id];
  delete DOC_CARD.changing[id];
  delete cardExpanded[id];
  delete decisionHint[id];
  delete failedAnswer[id];
  keepSaved(result);
  if (!save.kept) clearSayDraft(id, save.words, drafts);
  drawSaves();
  await refreshStore(id);
  markReadAfterAction(id);
  updateSendState();
  return result;
}
// A save's answer is the card as stored (a reply's), or that plus how it was
// delivered (a decision's): those fields never land on the card, which keeps
// its own delivery_id.
function keepSaved(answer) {
  const card = Object.assign({}, answer);
  if ('monitor_count' in answer) {
    for (const k of ['delivery', 'monitor_count', 'monitor_owner', 'delivery_id']) delete card[k];
    const own = storedComment(card.id);
    if (own && own.delivery_id) card.delivery_id = own.delivery_id;
  }
  return keepConfirmed(card.anchor_id, card);
}

// Evidence "Go to" (2.20, unchanged).
function goToEvidence(anchorId, commentId) {
  if (!anchorId) return;
  if (isMobileLayout()) setMobileSheetOpen(false);
  const back = commentId ? { commentId, n: NUM_MAP[commentId] || 0, from: 'rail' } : null;
  scrollToAnchorInFrame(anchorId, null, back);
}

// Click on an option, from the card or from the send summary. Request
// changes still needs words (2.20); with an empty box it asks for them.
// UI-15: the comment sent with an earlier option answer, so changing the
// option without typing a new comment keeps it. A word answer (comment,
// changes) is the answer itself, not a comment beside it.
function earlierAnswerComment(c) {
  const d = decisionAnswer(c);
  if (!d || !d.text) return null;
  if (d.verdict === 'accept' || d.verdict === 'reject') return d.text;
  if (d.verdict === 'select' || (d.verdict === 'comment' && /^Selected: /.test(d.text))) {
    const at = d.text.indexOf('\n\n');
    return at === -1 ? null : (d.text.slice(at + 2).trim() || null);
  }
  return null;
}
function pickOption(root, btn) {
  const id = btn.dataset.id;
  const action = btn.dataset.decisionAction;
  const c = findCommentById(id);
  delete DOC_CARD.open[id]; // a choice folds the document's card again; editing a note does not
  const typed = decisionCommentText(root, id) && sayBoxText(root, id); // the box's words this save carries
  // A new choice on an answered card keeps the note that went with the old
  // one (a word answer included); the add-note box is left as it is.
  if (c && decisionAnswer(c)) {
    const note = [decisionNote(c), decisionCommentText(root, id)].filter(Boolean).join('\n\n') || null;
    if (action === 'accept' || action === 'reject') return submitDecision(root, id, action, note, undefined, typed);
    if (action === 'comment' || action === 'changes') {
      if (!note) { setDecisionFeedback(root, id, 'Write your answer in the box, then pick it again.', false); return null; }
      return submitDecision(root, id, action, note, undefined, typed);
    }
    const label = btn.dataset.optionLabel || btn.dataset.optionId || 'option';
    return submitDecision(root, id, 'select', label + (note ? '\n\n' + note : ''), btn.dataset.optionId, typed);
  }
  const note = decisionCommentText(root, id) ||
    (action === 'comment' || action === 'changes' ? null : earlierAnswerComment(c));
  if (action === 'accept' || action === 'reject') return submitDecision(root, id, action, note, undefined, typed);
  if (action === 'comment' || action === 'changes') {
    if (!note) {
      // Kept in state (not only in the DOM) so a re-render that lands right
      // after — e.g. the excerpts refresh that follows an earlier verdict —
      // draws the same hint again instead of wiping it.
      decisionHint[id] = action === 'changes'
        ? { ph: 'What needs to change…', msg: 'Say what needs to change in the box, then pick it again.' }
        : { ph: 'Answer in your own words…', msg: 'Write your answer in the box, then pick it again.' };
      const ta = root.querySelector('[data-decision-say-ta="' + cssEsc(id) + '"]');
      if (ta) {
        ta.placeholder = decisionHint[id].ph;
        ta.focus();
      }
      setDecisionFeedback(root, id, decisionHint[id].msg, false);
      return null;
    }
    return submitDecision(root, id, action, note, undefined, typed);
  }
  // Custom option → `select` naming the choice.
  const label = btn.dataset.optionLabel || btn.dataset.optionId || 'option';
  const text = label + (note ? '\n\n' + note : '');
  return submitDecision(root, id, 'select', text, btn.dataset.optionId, typed);
}

// `scope` is where the card's boxes and messages live: the rail list, or the
// document the card is drawn in.
function wireDecisionActions(root, scope = root) {
  root.querySelectorAll('[data-options] > [data-decision-action]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    pickOption(scope, btn);
  }));
  const toggleRegion = (btn, open) => {
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    const region = btn.ownerDocument.getElementById(btn.getAttribute('aria-controls'));
    if (region) region.hidden = !open;
    return region;
  };
  root.querySelectorAll('[data-decision-action="evidence-toggle"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const s = surfaceOf(btn);
    const id = btn.dataset.id;
    const open = !s.evOpen[id];
    s.evOpen[id] = open;
    const region = toggleRegion(btn, open);
    // Evidence is built when it is first opened.
    if (open && region && !region.firstElementChild) {
      const c = findCommentById(id);
      region.innerHTML = c ? withSurface(s, () => evidenceItemsHtml(c, evidenceList(c.decision_request || {}))) : '';
      wireDecisionActions(region, scope);
    }
    if (open) syncExcerptClamps(region);
  }));
  root.querySelectorAll('[data-decision-action="evidence-preview"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const s = surfaceOf(btn);
    const open = !s.evItemOpen[btn.dataset.key];
    s.evItemOpen[btn.dataset.key] = open;
    const region = toggleRegion(btn, open);
    if (open) syncExcerptClamps(region);
  }));
  root.querySelectorAll('[data-decision-action="excerpt-more"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const s = surfaceOf(btn);
    const open = !s.excerptOpen[btn.dataset.key];
    s.excerptOpen[btn.dataset.key] = open;
    const box = btn.closest('.decision-excerpt, .annotate-excerpt');
    if (box) box.classList.toggle('is-open', open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = open ? 'Show less' : 'Show more';
    if (box && box.parentElement) syncExcerptClamps(box.parentElement);
  }));
  root.querySelectorAll('[data-decision-action="evidence"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const id = btn.dataset.id;
    if (surfaceOf(btn).doc) scrollToAnchorInFrame(btn.dataset.anchor, null, { commentId: id, n: NUM_MAP[id] || 0, from: 'strip' });
    else goToEvidence(btn.dataset.anchor, id);
  }));
  root.querySelectorAll('[data-decision-say-ta]').forEach(ta => ta.addEventListener('input', () => {
    typeDraft('say:' + ta.dataset.decisionSayTa, ta.value || '');
    syncSayHint(ta);
    mirrorSay(ta.dataset.decisionSayTa, ta);
    updateSendState();
  }));
  root.querySelectorAll('[data-decision-action="change"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    if (surfaceOf(btn).doc) { DOC_CARD.changing[btn.dataset.id] = true; return redrawCard(btn); }
    decisionChanging[btn.dataset.id] = true;
    highlightedCommentId = btn.dataset.id;
    renderDrawer();
    updateSendState();
    const ta = railCardEl(btn.dataset.id);
    if (ta) ta.scrollIntoView({ block: 'nearest' });
  }));
  root.querySelectorAll('[data-decision-action="later"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    setAnswerLater(btn.dataset.id, btn.dataset.later === '1');
  }));
  root.querySelectorAll('[data-decision-action="unfold"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const doc = btn.ownerDocument, id = btn.dataset.id;
    DOC_CARD.open[id] = true;
    redrawCard(btn);
    const card = doc.querySelector('[data-strip-item="' + cssEsc(id) + '"]');
    if (card) { card.tabIndex = -1; card.focus({ preventScroll: true }); }
  }));
  root.querySelectorAll('[data-decision-action="cancel-change"]').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    delete surfaceOf(btn).changing[btn.dataset.id];
    delete decisionHint[btn.dataset.id];
    redrawCard(btn);
    updateSendState();
  }));
}
// A card's box shows the same draft in the rail, the Send summary and the
// document; typing in one fills the others (never the box being typed in).
function frameDoc() {
  try { return document.getElementById('content-frame').contentDocument; } catch { return null; }
}
function mirrorSay(id, from) {
  const text = DRAFTS['say:' + id] || '';
  for (const doc of [document, frameDoc()]) {
    if (!doc) continue;
    doc.querySelectorAll('[data-decision-say-ta="' + cssEsc(id) + '"]').forEach(ta => {
      if (ta === from || ta === doc.activeElement || ta.value === text) return;
      ta.value = text;
      syncSayHint(ta);
    });
  }
}
function cssEsc(s) { return String(s).replace(/(["\\\[\]\(\)])/g, '\\$1'); }

// After an action on card `id`: that card and the server's counts, then
// every tab. Without an id the whole store shows.
async function refreshStore(id) {
  const [read] = await Promise.all([pollStore(), loadCategories()]);
  if (read) { if (id) adoptLive(id); else applyLive(); } // em5q: a failed read never changes a card
  renderAll();
  document.dispatchEvent(new CustomEvent('annotate:store'));
}

// ── Rail tabs (E2: Feedback first, History last, extra tabs between) ──
// final/: the rail is shared by every tab of the page, so app/rail.js owns
// its tabs (Feedback · Documents · History); the shell asks it to switch.
function setActiveTab(tab) {
  if (!['feedback', 'documents', 'history'].includes(tab)) tab = 'feedback';
  activeTab = tab;
  if (window.AA) window.AA.rail.setTab(tab);
}
function wireTabs() {
  document.addEventListener('annotate:rail-tab', (e) => { activeTab = e.detail; });
}

// ── Popover (create/edit a comment) ────────────────────────────────
let pendingAnchor = null; // {anchorId, anchorLabel, target}
let editingCommentId = null;

// v9o: the composer's text is the 'pop' draft, saved with where it goes on
// every keystroke. A click elsewhere in the document, a re-render, a new
// version, a restart or a reload never empties it: until Save succeeds or
// Cancel is pressed, any click that would open a composer opens this one.
function popDraft() {
  const d = DRAFTS.pop;
  return d && typeof d === 'object' && d.text ? d : null;
}
function openPopoverForCreate(anchorId, anchorLabel, x, y, target) {
  if (pageReadOnly()) return;
  if (!IDENTITY) {
    updateAuthorIndicator();
    return;
  }
  const pop = document.getElementById('popover');
  const ta = document.getElementById('pop-ta');
  const kept = popDraft();
  if (kept && pop.classList.contains('vis')) { ta.focus(); return; }
  if (kept) ({ anchorId, anchorLabel, target } = kept);
  pendingAnchor = { anchorId, anchorLabel, target: target || null, version: (kept && kept.version) || CURRENT_VERSION };
  editingCommentId = null;
  const node = document.getElementById('pop-node-name');
  const quote = target && target.selected_quote;
  node.classList.toggle('unified-selection-title', !!quote);
  node.textContent = quote ? '“' + quote + '”' : [imageTag(target), anchorLabel || anchorId].filter(Boolean).join(' · ');
  node.title = node.textContent;
  ta.value = kept ? kept.text : '';
  document.getElementById('pop-err').textContent = '';
  positionPopover(x, y);
  pop.classList.add('vis');
  setMobileBackdropVisible(true);
  ta.focus();
}
function keepPopDraft() {
  const text = document.getElementById('pop-ta').value;
  typeDraft('pop', pendingAnchor && text.trim() ? Object.assign({}, pendingAnchor, { text }) : '');
}
function discardPopover() {
  typeDraft('pop', '');
  closePopover();
}
// After a reload or a restart the composer that held unsent text is open
// again, on its document.
function reopenPopDraft() {
  const d = popDraft();
  if (!d || DOC !== VIEW_DOC || document.getElementById('popover').classList.contains('vis')) return;
  openPopoverForCreate(d.anchorId, d.anchorLabel, window.innerWidth / 2, window.innerHeight / 3, d.target);
}
function positionPopover(cx, cy) {
  const pop = document.getElementById('popover');
  // Mobile: shell.css renders this as a fixed bottom sheet — leave its
  // inline left/top/bottom untouched so the stylesheet fully owns position
  // (an anchored click-point popover can otherwise land off-screen on a
  // 390px-wide viewport).
  if (isMobileLayout()) { pop.style.left = ''; pop.style.top = ''; return; }
  const pw = 332, ph = 220;
  let left = cx + 12, top = cy + 12;
  if (left + pw > window.innerWidth - 8) left = cx - pw - 12;
  if (top + ph > window.innerHeight - 8) top = cy - ph - 12;
  if (left < 8) left = 8;
  if (top < 8) top = 8;
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
}
function setMobileBackdropVisible(visible) {
  const bd = document.getElementById('mobile-dialog-backdrop');
  if (bd) bd.classList.toggle('vis', visible);
}
function closePopover() {
  document.getElementById('popover').classList.remove('vis');
  // Release focus from the hidden box so keys (E3) are not typed into it.
  const pta = document.getElementById('pop-ta');
  if (pta && document.activeElement === pta) pta.blur();
  pendingAnchor = null;
  editingCommentId = null;
  if (!document.getElementById('pin-popover').classList.contains('vis')) setMobileBackdropVisible(false);
}
// v9o: the card shows at once, marked Saving…, and the composer is free for
// the next note. A refused post takes the card away and opens the composer again
// with the text (ahead of anything typed since) and the reason.
function savePopover() {
  if (!IDENTITY) return;
  const text = document.getElementById('pop-ta').value.trim();
  if (!text || !pendingAnchor) return;
  const at = pendingAnchor, drafts = typedDrafts('pop'); // the composer's document, even if another is entered by the answer
  const save = newSave({ path: 'comments', key: 'pop', words: text, place: at,
    body: Object.assign({ anchor_id: at.anchorId, anchor_label: at.anchorLabel, text, version: at.version || CURRENT_VERSION, target: at.target || null, typed: typedOf('pop', text) }, whoAmI(), planFields()) });
  setDraft('pop', '', drafts); // with a full device the record of typed.js still has it
  closePopover();
  return carryComment(save, drafts, true);
}
async function carryComment(save, drafts, pressed) {
  const at = save.place, { anchor_label, text, version, target, category, doc } = save.body;
  const temp = addPendingComment(at.anchorId, Object.assign({ anchor_label, text, version, target, save }, category && { category, doc }));
  if (pressed) {
    setActiveTab('feedback');
    focusSidebarCard(temp.id);
  } else drawSaves();
  const created = await settlePending(sure(save));
  dropPendingComment(temp);
  if (!created) {
    giveBack(Object.assign(save, { kept: true }), drafts);
    if (save.key === 'gf') return drawSaves();
    closePopover();
    renderAll();
    openPopoverForCreate(at.anchorId, at.anchorLabel, window.innerWidth / 2, window.innerHeight / 3, at.target);
    document.getElementById('pop-err').textContent = notSaved();
    return;
  }
  keepConfirmed(at.anchorId, created, true);
  // The author has obviously "read" their own new comment.
  markRead([findCommentById(created.id)]);
  if (!pressed) return drawSaves();
  setActiveTab('feedback');
  renderVersionRail();
  highlightedCommentId = created.id;
  renderDrawer(created.id, temp.id);
  sendCommentCountsToFrame(at.anchorId, created.id);
  document.dispatchEvent(new CustomEvent('annotate:store'));
}

// ── Optimistic posts (v9o) ──────────────────────────────────────────
// A comment, reply or answer is drawn the moment it is posted, marked
// Saving…. The 8 s poll waits until the server has answered, and any store
// read in between (a poll already on its way, another action's refresh)
// gets each one again from pendingEdits, so it never leaves the screen.
let pendingPosts = 0, postsSince = 0;
const posting = new Set(); // the posts on their way, which a Send lets finish first
async function settlePending(promise) {
  if (!pendingPosts++) postsSince = Date.now();
  giveWay();
  posting.add(promise);
  try { return await promise; } finally { pendingPosts--; posting.delete(promise); picturesMayGo(); }
}
// The comment as the store holds it (findCommentById gives a copy).
function storedComment(id) {
  for (const area of [STORE.anchors, STORE.archived]) {
    for (const items of Object.values(area || {})) for (const c of items) if (c.id === id) return c;
  }
  return null;
}
function addPendingEdit(key, apply) {
  pendingEdits.set(key, apply);
  apply();
}
function addPendingComment(anchorId, fields) {
  const c = Object.assign({
    id: 'pending-' + Math.random().toString(36).slice(2), anchor_id: anchorId, status: 'open', pending: true,
    author: AUTHOR, author_name: IDENTITY && IDENTITY.name, author_email: IDENTITY && IDENTITY.email,
    created_at: new Date().toISOString(), replies: [],
  }, fields);
  addPendingEdit(c, () => {
    const list = STORE.anchors[anchorId] = STORE.anchors[anchorId] || [];
    if (!list.includes(c)) list.push(c);
  });
  computeNumbers();
  return c;
}
// A post whose text waits as a 'sending:' draft ('sending:pop' for the
// composer, 'sending:<comment id>' for a reply): what the server has of it.
function sentLanded(key, sent, store) {
  const same = x => !x.pending && String(x.text || '').trim() === String(key === 'pop' ? sent.text : sent).trim();
  const s = STORE;
  if (store) STORE = store;
  try {
    if (key === 'pop') return (STORE.anchors[sent.anchorId] || []).find(same) || null;
    const c = findCommentById(key);
    return (c && (c.replies || []).find(same)) || null;
  } finally { STORE = s; }
}
// Text that did not reach the server goes back ahead of what was typed since.
function mergeDraft(now, sent) {
  if (typeof sent === 'object') return now && (now.text || '').trim() ? Object.assign({}, sent, { text: sent.text + '\n\n' + now.text }) : sent;
  return now && now.trim() ? sent + '\n\n' + now : sent;
}
// #40118: what typed.js, which keeps every typed text on this device, asks of the page.
const typedKey = (r, id) => ({ say: 'say:' + id, reply: id, edit: 'edit:' + id, note: 'note:' + id + '|' + r.part })[r.kind] || r.kind;
// The question's copy in the version on screen first; every copy has the same number.
// One index of the document's cards for all of them (FLD: 26,000), made again when the store or version shown changes.
let typedIndex = { made: 0 }, typedLive = {};
function typedCards() {
  if (typedIndex.store !== STORE || typedIndex.version !== CURRENT_VERSION || typedIndex.doc !== typedDoc(DOC) || Date.now() - typedIndex.made > 5000) {
    const ids = new Set(), shown = new Map(), copies = new Map();
    for (const c of flattenStore(false)) {
      if (docOf(c) !== DOC) continue;
      const n = NUM_MAP[c.id];
      ids.add(c.id);
      if (c.version === CURRENT_VERSION) shown.set(n, c.id);
      if (copies.has(n)) copies.get(n).push(c.id); else copies.set(n, [c.id]);
    }
    typedIndex = { store: STORE, version: CURRENT_VERSION, doc: typedDoc(DOC), ids, shown, copies, made: Date.now() };
  }
  return typedIndex;
}
const typedIds = r => {
  const at = r.n ? typedCards() : null;
  return at ? [...new Set([at.shown.get(r.n), r.card, ...(at.copies.get(r.n) || [])])].filter(Boolean) : [r.card];
};
// The reviewer's own words the server has on a card, and those on their way (`pending`).
function myWords(c) {
  const said = [c.decision, ...(c.decision_history || [])].filter(d => d && isMine(d.by))
    .map(d => ({ text: d.text, ts: d.ts, pending: !!d.pending, sent: !d.pending && !d.round_pending && !d.discarded }));
  const notes = (c.replies || []).filter(r => isMine(r.author)).map(r => ({ text: r.text, ts: r.edited_at || r.ts, pending: !!r.pending, sent: !r.pending && !r.discarded_at && !noteUnsent(c, r) }));
  return [...said, ...notes, ...(isMine(c.author) ? [{ text: c.text, typed: Array.isArray(c.typed) ? c.typed : [], ts: c.edited_at || c.created_at, pending: !!c.pending, sent: !c.pending && !!c.flagged_for_session && !needsPush(c) }] : [])];
}
// The last read list by card id and number, the reviewer's own comments and the typed texts they came with.
function liveTexts() {
  if (typedLive.of === LIVE) return typedLive;
  typedLive = { of: LIVE, ids: new Map(), numbers: new Map(), own: [], typed: new Set() };
  for (const area of ['anchors', 'archived']) for (const [aid, items] of Object.entries((LIVE && LIVE[area]) || {})) for (const c of items) {
    typedLive.ids.set(c.id, c);
    if (typedLive.numbers.has(c.number)) typedLive.numbers.get(c.number).push(c); else if (c.number) typedLive.numbers.set(c.number, [c]);
    if (!isMine(c.author)) continue;
    typedLive.own.push(c.anchor_id ? c : { ...c, anchor_id: aid });
    if (Array.isArray(c.typed)) c.typed.forEach(t => typedLive.typed.add(t.id + '|' + t.mark));
  }
  return typedLive;
}
// A short mark of the question a text was typed on, 0 without one.
const questionMark = c => [...String((c && questionKey(c)) || '')].reduce((h, x) => (h * 31 + x.codePointAt(0)) | 0, 0);
const TYPED = {
  doc: () => VIEW_DOC === 'plans' ? 'plan:' + PLAN_ID : VIEW_DOC,
  number: id => NUM_MAP[id],
  question: id => questionMark(findCommentById(id)),
  popAt: () => pendingAnchor && Object.assign({}, pendingAnchor),
  store: () => LIVE,
  planTextWent: () => DOCS.includes('plans') && withDoc('plans', planTextWent),
  ids: typedIds,
  // A save with this very text is still being asked for (SAVES), here or in another tab, however long that takes.
  onWay: r => [...SAVES.values()].some(s => String(s.words || '').trim() === String(r.text).trim() && (s.card ? !!r.card && typedIds(r).includes(s.card) : !r.card)),
  // The reviewer's words the server has for a typed text, in the last read; `recent` ones may still be on their way.
  words(r, recent) {
    liveTexts();
    const kept = r.card ? [typedLive.ids.get(r.card), ...(typedLive.numbers.get(r.n) || [])] : typedLive.own;
    const now = !recent ? [] : r.card ? typedIds(r).map(storedComment) : flattenStore(false).filter(c => c.pending);
    // General feedback and a new comment are proved only by words in their own document and place.
    const here = c => r.card || r.kind.startsWith('f-') || ((commentCategory(c) === 'review' ? 'review' : c.doc) === r.doc
      && (r.kind === 'gf' ? c.anchor_id.startsWith('general:') : !!r.where && c.anchor_id === r.where.anchorId));
    return [...new Set([...kept, ...now])].filter(c => c && here(c)).flatMap(c => myWords(c).map(w => Object.assign(w, { n: c.number })));
  },
  drafts(r, id) {
    let stored = {};
    try { stored = JSON.parse(localStorage.getItem(draftsKey(DOC)) || '{}') || {}; } catch {}
    // A note edit counts only while the card still has that note: without it no editor opens.
    const c = r.card && storedComment(id), notes = c ? cardNotes(c).map(n => 'note:' + id + '|' + n.key) : [];
    const keys = !r.card ? [r.kind] : c && c.status === 'archived' ? ['edit:' + id] : ['say:' + id, id, 'edit:' + id, ...notes];
    return keys.flatMap(k => [DRAFTS[k], stored[k]]).map(d => (d && d.text) || d || '').filter(d => typeof d === 'string');
  },
  // Drafts of the document on screen whose card is here but draws no box for them (archived, or their note is gone),
  // and that no Send takes. Asked of the card's own markup, so it follows every rule there is for a box.
  hidden: () => !VIEW_DOC || pageReadOnly() ? [] : withDoc(VIEW_DOC, () => {
    const goes = c => (hasSayDraft(c) || strandedSay(c) || replyDraft(c)) && (STORE.anchors[c.anchor_id] || []).some(x => x.id === c.id); // sendPlan's rule
    return Object.keys(DRAFTS).filter(key => draftCard(key) && String(DRAFTS[key] || '').trim()).map(key => {
      const id = draftCard(key), c = findCommentById(id), part = key.split('|')[1];
      const box = key.startsWith('note:') ? `data-note-edit="${escAttr(id)}" data-key="${escAttr(part)}"`
        : `data-${key.startsWith('say:') ? 'decision-say-ta' : key.startsWith('edit:') ? 'edit-for' : 'reply-for'}="${escAttr(id)}"`;
      if (!c || (!/^(note|edit):/.test(key) && goes(c)) || (isListed(c) && renderCItem(c).includes(box))) return null;
      return { card: id, n: NUM_MAP[id], text: String(DRAFTS[key]).trim() };
    }).filter(Boolean);
  }),
  hasRow() { const lost = lostDrafts(); return r => !!r.card && lost.some(([, id, text]) => typedIds(r).includes(id) && text.includes(r.text.trim())); },
  ahead: () => serverAhead,
  stands: () => frameIsReady(),
  sameQuestion(a, b) { const [x, y] = [a, b].map(id => questionKey(findCommentById(id) || {})); return !!x && x === y; },
  // The list, open at this card ('': at none) or with general feedback open; the caller scrolls. True on a phone.
  openList(id, gf) { focusSidebarCard(id, true); if (gf) { gfOpen = true; renderGeneralFeedback(); } return isMobileLayout(); },
  canPutBack: r => !pageReadOnly() && (r.card ? !!TYPED.putAt(r) : r.doc === TYPED.doc() && (r.kind !== 'pop' || !!r.where)),
  // The card and box a text may return to. Its question or the note it edits has changed: only the box for a
  // new note, never an answer. null: there is no such box now, so the text stays where it is shown.
  putAt(r) {
    let c = findCommentById(typedIds(r).find(i => typedCards().ids.has(i)));
    if (!c || (c.status === 'archived' && r.kind !== 'edit')) return null;
    if (c.withdrawn) c = Object.assign({}, c, { decision_request: c.withdrawn.decision_request });
    const changed = (r.q || 0) !== questionMark(c);
    const note = r.kind === 'note' && !changed && cardNotes(c).find(n => n.key === r.part);
    // A reply on an open question is its answer (the server's reply route), so a changed one takes none either.
    const kind = (changed && r.kind === 'reply') || (r.kind === 'note' && !(note && r.base && note.text.trim() === r.base.trim())) ? 'say' : r.kind;
    if (changed && kind === 'say' && (!hasAddNoteBox(c) || decisionChanging[c.id] || DOC_CARD.changing[c.id])) return null;
    return { id: c.id, kind };
  },
  // The text returns to its box, above anything that is in it now: nothing is overwritten.
  putBack(r, inFrame) {
    const at = r.card && TYPED.putAt(r), id = at && at.id;
    if (r.card && !at) return;
    if (at) r = Object.assign({}, r, { kind: at.kind });
    const key = typedKey(r, id), was = typedDrafts(key)[key];
    const sel = r.kind === 'gf' ? '#gf-ta, #sum-gf-ta' : r.kind === 'pop' ? '#pop-ta'
      : `[data-${{ say: 'decision-say-ta', reply: 'reply-for', edit: 'edit-for', note: 'note-edit' }[r.kind]}="${cssEsc(id)}"]` + (r.kind === 'note' ? `[data-key="${cssEsc(r.part)}"]` : '');
    const boxes = [document, frameDoc()].flatMap(d => d ? [...d.querySelectorAll(sel)] : []);
    const shown = boxes.filter(b => r.kind !== 'pop' || b.closest('.vis'));
    const inDoc = b => r.kind === 'note' && b.ownerDocument !== document; // the document's note editor has words of its own
    const add = now => now.includes(r.text) ? now : now.trim() ? r.text + '\n\n' + now : r.text;
    const now = [...shown.filter(b => !inDoc(b)).map(b => b.value), (was && was.text) || was || ''].filter(t => typeof t === 'string' && t.trim()).sort((a, b) => b.length - a.length)[0] || '';
    const next = add(now);
    typeDraft(key, r.kind === 'pop' ? Object.assign({}, r.where, was && was.anchorId ? was : {}, { text: next }) : next);
    if (next !== now) window.AnnotateTyped.shows({ key, doc: TYPED.doc(), text: next, id: next === r.text ? r.typed || r.id : undefined }); // of two with the same words, the one he picked
    boxes.forEach(b => { b.value = inDoc(b) ? DOC_CARD.editing[id + '|' + r.part] = add(b.value) : next; });
    if (r.kind === 'gf') setGeneralFeedbackOpen(true);
    else if (r.kind === 'pop') { if (!shown.length) reopenPopDraft(); }
    else {
      cardExpanded[id] = true;
      if (r.kind === 'edit') editingComment[id] = true;
      if (r.kind === 'note') editingNote[id + '|' + r.part] = true;
      if (inFrame && boxes.some(b => b.ownerDocument !== document)) renderDrawer(); else focusSidebarCard(id);
    }
    updateSendState();
  },
};
// kbv: the server answers a post with the comment as stored. It goes into
// the store as the poll would bring it, instead of rereading the whole store
// (megabytes on FLD) and rendering three times; the next poll brings the rest.
// em5q: a card the server confirmed replaces that card where each store has it;
// only a new comment (`isNew`) is added, so a card archived, deleted or moved
// meanwhile is never brought back, moved or shown twice. A store read asked
// before this confirmation is skipped whenever it lands (see pollStore).
// True when the list as last read now holds the card as saved.
function keepConfirmed(anchorId, comment, isNew = false) {
  let kept = false;
  const c = tidyList({ anchors: { saved: [Object.assign({}, comment)] } }).anchors.saved[0];
  delete c.carry_history;
  waiting = null;
  storeNew = storeTaken = ++storeAsked;
  if (OLD_HELD.delete(c.id)) ALSO.add(c.id); // he acted on it: it stays
  // em5q C2: compared with the card as the server last sent it (no pending edit on top).
  let base = null;
  for (const area of ['anchors', 'archived']) for (const items of Object.values((LIVE && LIVE[area]) || {})) base = base || items.find(x => x.id === c.id);
  const put = (store, copy) => {
    let found = false;
    // A save never answers an archived card (archived here means archived since), nor covers a newer read of it.
    const out = mapCards(store, x => {
      if (x.id !== c.id) return x;
      found = true;
      const was = base || x;
      kept = was.status !== 'archived' || c.status === 'archived';
      return !kept || newer(was, c) ? copy(was) : copy(Object.assign({}, c, { anchor_id: x.anchor_id }));
    });
    if (out && !found) kept = isNew;
    if (out && !found && isNew) out.anchors[anchorId] = (out.anchors[anchorId] || []).concat([copy(c)]);
    return out;
  };
  const same = SHOWN === LIVE;
  STORE = put(STORE, ownCard);
  LIVE = put(LIVE, x => x);
  if (same) SHOWN = LIVE;
  for (const apply of pendingEdits.values()) apply();
  // Keep existing labels; only the server can assign the new post's number.
  if (Number.isInteger(c.number) && c.number > 0) {
    if (parseInt(NUM_MAP[c.id], 10) !== c.number) NUM_MAP[c.id] = c.number;
    // Concurrent posts can confirm in a different order from their provisional labels.
    for (const pending of pendingEdits.keys()) {
      if (!pending.id || NUM_MAP[pending.id] !== c.number) continue;
      NUM_MAP[pending.id] = Math.max(...Object.values(NUM_MAP).map(n => parseInt(n, 10))) + 1;
      renderDrawer(pending.id);
      sendCommentCountsToFrame(pending.anchor_id, pending.id);
    }
  } else computeNumbers();
  return kept;
}
// em5q: a copy of a store with some cards replaced; the store itself is never
// changed (a read keeps it for its 304).
function mapCards(store, fn) {
  if (!store) return store;
  const out = Object.assign({}, store);
  for (const area of ['anchors', 'archived']) {
    out[area] = Object.fromEntries(Object.entries(store[area] || {}).map(([aid, list]) => [aid, Array.isArray(list) ? list.map(fn) : list]));
  }
  return out;
}
// The newest time the server wrote on a card; a post on its way has none yet.
function stamp(c) {
  return [c.decision && !c.decision.pending && c.decision.ts, c.created_at, c.edited_at, c.flagged_at, c.resolved_at,
    ...(c.replies || []).filter(r => !r.pending).flatMap(r => [r.ts, r.edited_at])].filter(Boolean).reduce((a, b) => since(b, a) > 0 ? b : a, '');
}
function since(a, b) { return (Date.parse(a) || 0) - (Date.parse(b) || 0); }
// A card read since the confirmation `c`: it holds c's answer and replies, or
// has later activity (the server's times are whole seconds).
function newer(x, c) {
  const reply = r => [r.author, r.ts, r.text].join('|'), answer = d => d && !d.pending ? [d.by, d.ts, d.verdict, d.text].join('|') : '';
  const has = new Set((x.replies || []).map(reply));
  return since(stamp(x), stamp(c)) > 0 || (answer(x.decision) === answer(c.decision) && (c.replies || []).every(r => has.has(reply(r))));
}
function dropPendingComment(c) {
  pendingEdits.delete(c);
  const list = STORE.anchors[c.anchor_id];
  const i = list ? list.indexOf(c) : -1;
  if (i !== -1) list.splice(i, 1);
  if (list && !list.length) delete STORE.anchors[c.anchor_id];
  delete NUM_MAP[c.id];
}

// ── Re-pin: correct a mis-anchored comment ───────────────────────────
// Arms a one-shot mode: the next click in the content doc becomes the
// comment's new location (anchor + captured inner target), saved as a
// manual-repin re-anchor — the original creation record is never rewritten,
// the new fields carry their own provenance (per R2: re-anchoring is a new
// fact, not an edit of history).
let repinCommentId = null;

function startRepin(commentId) {
  repinCommentId = commentId;
  const banner = document.getElementById('repin-banner');
  if (banner) {
    banner.style.display = 'flex';
    const c = findCommentById(commentId);
    const num = c && NUM_MAP[c.id] ? '#' + NUM_MAP[c.id] + ' ' : '';
    banner.querySelector('.repin-banner-txt').textContent =
      'Re-pinning comment ' + num + '— click its correct location in the document (Esc to cancel)';
  }
}

function cancelRepin() {
  repinCommentId = null;
  const banner = document.getElementById('repin-banner');
  if (banner) banner.style.display = 'none';
}

async function completeRepin(anchorId, anchorLabel, target) {
  const id = repinCommentId;
  cancelRepin();
  if (!id) return;
  const updated = await apiPutComment(id, {
    anchor_id: anchorId,
    anchor_label: anchorLabel,
    target: target || null,
    reanchor: {
      strategy: 'manual-repin',
      confidence: 1.0,
      ts: new Date().toISOString(),
      by: AUTHOR,
    },
  });
  await refreshStore(id);
  if (updated) {
    markReadAfterAction(id);
    goToCommentLocation(anchorId, updated.version, id); // show the new spot
  }
}

// ── Pin popover (pin → comment reverse lookup, T2) ───────────────────
// Clicking a numbered pin in the content doc lists that pin's comment(s)
// here AND focuses the matching sidebar card. Clicking the anchor's own
// text/element still opens the CREATE popover — the adapter routes pin
// clicks separately ('annotate:pin-open') and they never fall through.
let pinPopoverCtx = null; // {anchorId, anchorLabel, x, y} of the open pin popover

function renderPinPopItem(c) {
  const cls = classify(c);
  const respHtml = c.response_text
    ? `<div class="pinpop-item-resp"><b>Agent:</b> ${ticketsHTML(c.response_text)}</div>`
    : '';
  return `<div class="pinpop-item" data-comment-id="${escAttr(c.id)}">
    <div class="pinpop-item-hdr">
      ${numChipHtml(c, 'citem-num')}
    </div>
    <div class="pinpop-item-txt">${ticketsHTML(c.text)}</div>
    ${respHtml}
    <div class="pinpop-item-meta">
      <span>${esc(authorLabel(c))}</span>
      <span>${esc(fmtTs(c.created_at))}</span>
    </div>
    <div class="pinpop-item-hint">Click to jump to its exact location &rarr;</div>
  </div>`;
}

// anchorIds = the pin's anchor PLUS every registered anchor nested inside its
// DOM subtree (computed by the adapter at click time): a pin on an outer box
// reveals ALL comments written within that box's area, grouped by anchor.
function openPinPopover(anchorId, anchorIds, commentIds, anchorLabelText, x, y) {
  const idSet = new Set((anchorIds && anchorIds.length ? anchorIds : [anchorId]));
  const byId = {};
  flattenAll(false).forEach(c => {
    if (idSet.has(c.anchor_id) && onCurrentVersion(c)) byId[c.id] = c;
  });
  (commentIds || []).forEach(id => {
    const c = findCommentById(id);
    if (c) byId[c.id] = c;
  });
  const comments = Object.values(byId);
  if (!comments.length) return;
  comments.sort((a, b) => (parseInt(NUM_MAP[a.id], 10) || 0) - (parseInt(NUM_MAP[b.id], 10) || 0));
  markRead(comments); // viewing the thread in the popover = reading it
  pinPopoverCtx = { anchorId, anchorLabel: anchorLabelText || comments[0].anchor_label || anchorId, x, y };

  document.getElementById('pinpop-title').textContent =
    pinPopoverCtx.anchorLabel + ' — ' + comments.length + (comments.length === 1 ? ' comment' : ' comments');
  const body = document.getElementById('pinpop-body');

  // Group by anchor: the pin's own anchor first, nested anchors after.
  const groups = [];
  const seen = {};
  for (const c of comments) {
    if (!(c.anchor_id in seen)) {
      seen[c.anchor_id] = groups.length;
      groups.push({ anchor_id: c.anchor_id, label: c.anchor_label || c.anchor_id, items: [] });
    }
    groups[seen[c.anchor_id]].items.push(c);
  }
  groups.sort((a, b) => (a.anchor_id === anchorId ? -1 : 0) - (b.anchor_id === anchorId ? -1 : 0));
  body.innerHTML = groups.map(g => {
    const lbl = groups.length > 1
      ? `<div class="cgroup-lbl">${esc(g.label)}${g.anchor_id === anchorId ? '' : ' &middot; nested'}</div>`
      : '';
    return lbl + g.items.map(renderPinPopItem).join('');
  }).join('');
  body.querySelectorAll('.pinpop-item').forEach(item => {
    item.addEventListener('click', () => {
      const c = findCommentById(item.dataset.commentId);
      if (!c) return;
      // Jump to the comment's exact location AND focus its sidebar card.
      goToCommentLocation(c.anchor_id, gotoVersionFor(c), c.id);
      focusSidebarCard(c.id);
    });
  });

  const pop = document.getElementById('pin-popover');
  pop.classList.add('vis');
  setMobileBackdropVisible(true);
  positionPinPopover(x, y);
  focusSidebarCard(comments[0].id);
}

function positionPinPopover(cx, cy) {
  const pop = document.getElementById('pin-popover');
  // Mobile: shell.css renders this as a fixed bottom sheet, clamped fully
  // on-screen by construction — an x/y-anchored placement is exactly the
  // "off-screen popover" failure mode this is meant to avoid on a phone.
  if (isMobileLayout()) { pop.style.left = ''; pop.style.top = ''; return; }
  const pw = pop.offsetWidth || 360;
  const ph = pop.offsetHeight || 300;
  let left = cx + 12, top = cy + 12;
  if (left + pw > window.innerWidth - 8) left = cx - pw - 12;
  if (top + ph > window.innerHeight - 8) top = cy - ph - 12;
  if (left < 8) left = 8;
  if (top < 8) top = 8;
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
}

function closePinPopover() {
  document.getElementById('pin-popover').classList.remove('vis');
  pinPopoverCtx = null;
  if (!document.getElementById('popover').classList.contains('vis')) setMobileBackdropVisible(false);
}

function wirePinPopover() {
  document.getElementById('pinpop-close').addEventListener('click', closePinPopover);
  document.getElementById('pinpop-add').addEventListener('click', () => {
    const ctx = pinPopoverCtx;
    closePinPopover();
    if (ctx) openPopoverForCreate(ctx.anchorId, ctx.anchorLabel, ctx.x, ctx.y);
  });
  document.getElementById('repin-cancel').addEventListener('click', cancelRepin);
}

// Scroll the drawer to a card and mark it active. If the current chip filter
// hides the card, fall back to the All filter so the focus is never a no-op.
function focusSidebarCard(commentId, still) {
  highlightedCommentId = commentId;
  // The card must be visible: Feedback tab (before the overlay opens, so
  // focus lands on it), and its section open.
  if (activeTab !== 'feedback') setActiveTab('feedback');
  if (isMobileLayout()) setMobileSheetOpen(true); // pin/card focus needs the overlay open, not just scrolled-to
  else if (isDrawerCollapsed()) setDrawerCollapsed(false); // inline: rail must be expanded
  const fc = findCommentById(commentId);
  if (fc && !sectionOpen(sectionOf(fc))) SECTION_OPEN[sectionOf(fc)] = true; // for this visit only
  renderDrawer();
  let el = railCardEl(commentId);
  if (!el && sectionOpen('earlier') && drawerGroups?.groups.earlier.some(c => c.id === commentId)) { // on no page that is here
    OLD_PINNED.add(commentId);
    renderDrawer();
    el = railCardEl(commentId);
  }
  if (el && !still) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  sendCommentCountsToFrame(); // pin unread coloring may have changed via markRead
}

// ── General feedback (A3 + X2) ─────────────────────────────────────
// One field at the top of the Feedback tab, collapsed by default (Chang:
// "it needs to be collapsible/expandable. collapsed by default as it's not a
// box that's often used"). Its text is a draft that goes out with Send; the
// send summary shows the same text (D1) — there is no second box.
let gfOpen = false;
function renderGeneralFeedback() {
  if (DOC !== VIEW_DOC) return;
  const row = document.getElementById('general-feedback-toggle');
  const box = document.getElementById('general-feedback-box');
  if (!row || !box) return;
  const text = gfDraft();
  row.classList.toggle('has-text', !!text);
  row.setAttribute('aria-expanded', gfOpen ? 'true' : 'false');
  if (text && !gfOpen) {
    row.innerHTML = `<span class="gf-preview"><b>General feedback:</b> “${esc(firstLine(text))}”</span><span class="gf-edit" title="Edit">${ico('pencil')}</span>`;
    row.setAttribute('aria-label', 'Edit general feedback');
  } else {
    row.innerHTML = `${ico(gfOpen ? 'chevDown' : 'plus')}<span>General feedback</span>`;
    row.setAttribute('aria-label', gfOpen ? 'Collapse general feedback' : 'Add general feedback');
  }
  box.hidden = !gfOpen;
}
function setGeneralFeedbackOpen(open) {
  gfOpen = !!open;
  renderGeneralFeedback();
  if (gfOpen) document.getElementById('gf-ta').focus();
}
function wireGeneralFeedback() {
  document.getElementById('general-feedback-toggle').addEventListener('click', () => setGeneralFeedbackOpen(!gfOpen));
  document.getElementById('gf-done').addEventListener('click', () => setGeneralFeedbackOpen(false));
  document.getElementById('gf-cancel').addEventListener('click', () => {
    document.getElementById('gf-ta').value = '';
    typeDraft('gf', '');
    setGeneralFeedbackOpen(false);
    updateSendState();
  });
  // T11: the general-feedback draft persists (one per document, v9o)
  document.getElementById('gf-ta').addEventListener('input', (e) => {
    typeDraft('gf', e.target.value || '');
    updateSendState();
  });
  // What another tab sent leaves the box when the cursor does (clearSentPlan), here and in the Send window.
  document.addEventListener('focusout', e => {
    if (e.target.matches?.('#gf-ta, #sum-gf-ta')) setTimeout(() => { if (clearSentPlan()) { withDoc('plans', renderGeneralFeedback); updateSendState(); if (isRoundConfirmOpen()) window.AA.send.refresh(); } });
  });
  renderGeneralFeedback();
}

// ── Collapsible rails (T7) ───────────────────────────────────────────
// Rails must never squeeze the document (user report: expanded ER diagram
// lost its rightmost portion to the comment rail — the diagram's fullscreen
// is position:fixed INSIDE the iframe, so its 100vw ends where the drawer
// begins). Commercial pattern (R1: Figma/Frame.io): collapsible panels,
// never overlap. Collapsed state persists; drawer auto-expands when a pin
// or card interaction needs it.
function setDrawerCollapsed(collapsed, persist) {
  document.getElementById('drawer').classList.toggle('collapsed', collapsed);
  if (persist !== false) {
    try { localStorage.setItem('annotate:drawerCollapsed', collapsed ? '1' : '0'); } catch {}
  }
  syncRailDialog();
  if (!collapsed) requestAnimationFrame(() => syncExcerptClamps(document.getElementById('comment-list')));
}
// (The left version rail moved into the History tab, so only the feedback
// rail collapses now.)

// P1: content fullscreen (a diagram's ⛶ overlay inside the iframe)
// auto-collapses both rails so the overlay gets the full window — the user
// must never see chrome occlusion without acting. Prior states restore on
// exit; the temporary collapse is never persisted to localStorage.
let railsBeforeFullscreen = null;
function autoCollapseForFullscreen(active) {
  if (active) {
    if (railsBeforeFullscreen) return; // already handled this overlay
    railsBeforeFullscreen = { drawer: isDrawerCollapsed() };
    setDrawerCollapsed(true, false);
  } else if (railsBeforeFullscreen) {
    setDrawerCollapsed(railsBeforeFullscreen.drawer, false);
    railsBeforeFullscreen = null;
  }
}
function isDrawerCollapsed() {
  return document.getElementById('drawer').classList.contains('collapsed');
}
// The edge strip mirrors the rail's tabs: which are shown, their names and
// (B1) the same counts as the tab badges, whoever set them (the shell for
// Review and Plans, app.js for the other tabs).
function syncRailStrip() {
  document.querySelectorAll('#rail-strip [data-rail-open]').forEach(btn => {
    const tab = document.getElementById('tab-' + btn.dataset.railOpen);
    const label = Array.from(tab.childNodes).filter(n => n.nodeType === Node.TEXT_NODE).map(n => n.textContent).join('').trim();
    const n = tab.querySelector('.tab-n');
    const count = n && !n.hidden ? n.textContent : '';
    const badge = btn.querySelector('.rail-strip-n');
    if (badge) { badge.textContent = count; badge.hidden = !count; }
    btn.hidden = tab.hidden;
    btn.title = label + (count ? ' — ' + count + ' need you' : '');
    btn.setAttribute('aria-label', btn.title);
  });
}
// Open the rail (on a tab, if given): inline it expands, compact it opens
// the overlay. Focus moves into the rail either way.
function openRail(tab) {
  if (tab) setActiveTab(tab);
  if (isMobileLayout()) setMobileSheetOpen(true);
  else { setDrawerCollapsed(false); focusRailTab(); }
}
function wireRailCollapse() {
  // In the compact layout the rail is an overlay, not a collapsible column —
  // its close control (×) closes the overlay; the panel toggle collapses
  // the inline rail, so the two mechanisms never both apply at once.
  document.getElementById('drawer-collapse').addEventListener('click', () => {
    if (isMobileLayout()) { setMobileSheetOpen(false); return; }
    setDrawerCollapsed(true);
    document.getElementById('drawer-strip').focus();
  });
  document.getElementById('drawer-strip').addEventListener('click', () => openRail());
  document.querySelectorAll('#rail-strip [data-rail-open]').forEach(btn => btn.addEventListener('click', () => openRail(btn.dataset.railOpen)));
  new MutationObserver(syncRailStrip).observe(document.getElementById('drawer-tabs'), { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
  syncRailStrip();
  try {
    // A collapsed-rail preference saved from a prior wide session must not
    // apply in the compact layout: there the overlay is owned entirely by
    // body.is-mobile-sheet-open, never by .collapsed.
    if (!isMobileLayout() && localStorage.getItem('annotate:drawerCollapsed') === '1') setDrawerCollapsed(true);
  } catch {}
  syncRailDialog();
}

// ── Compact-only chrome: the rail overlay, dialog backdrop ───────────
function wireMobileChrome() {
  // U-12: the overlay closes with ×, a tap outside it, Escape (onShellKey)
  // or a swipe toward the edge.
  document.getElementById('unified-sheet-close').addEventListener('click', () => setMobileSheetOpen(false));
  document.getElementById('unified-sheet-backdrop').addEventListener('click', () => setMobileSheetOpen(false));
  const hdr = document.querySelector('.drawer-hdr');
  let touchX = null;
  hdr.addEventListener('touchstart', e => { touchX = e.touches[0] ? e.touches[0].clientX : null; }, { passive: true });
  hdr.addEventListener('touchend', e => {
    if (touchX !== null && e.changedTouches[0].clientX - touchX > 65) setMobileSheetOpen(false);
    touchX = null;
  }, { passive: true });
  // Crossing the breakpoint (a resize, a tablet turned): the open overlay
  // stays open as the inline rail, even if it was collapsed there before;
  // the inline rail becomes the closed overlay, and focus inside it moves to
  // the edge strip rather than being lost.
  window.matchMedia('(max-width: 1023px), (max-height: 480px)').addEventListener('change', () => {
    if (!isMobileLayout() && isMobileSheetOpen()) {
      document.body.classList.remove('is-mobile-sheet-open');
      railOpener = null;
      if (isDrawerCollapsed()) setDrawerCollapsed(false);
      // The collapsed rail's style change already dropped focus from the dialog.
      if (document.activeElement === document.body) focusRailTab();
    } else if (isMobileLayout() && document.getElementById('drawer').contains(document.activeElement)) {
      document.getElementById('drawer-strip').focus({ preventScroll: true });
    }
    syncRailDialog();
  });
  // APG modal: Tab and Shift+Tab stay inside the open overlay (and the Send
  // bar it owns). Another dialog on top (Send summary, popovers) keeps its own.
  document.addEventListener('keydown', e => {
    if (e.key !== 'Tab' || !isRailModal()) return;
    const scope = [document.getElementById('drawer'), document.getElementById('round-bar')];
    const active = document.activeElement;
    if (active !== document.body && !scope.some(el => el.contains(active))) return;
    const items = scope.flatMap(el => Array.from(el.querySelectorAll('button, [href], input, select, textarea, summary, [tabindex]:not([tabindex="-1"])')))
      .filter(el => el.tabIndex >= 0 && !el.disabled && el.getClientRects().length);
    if (!items.length) return;
    // Moved by hand throughout: the edge strip sits between the two in the DOM.
    const i = items.indexOf(active), n = items.length;
    e.preventDefault();
    items[i === -1 ? (e.shiftKey ? n - 1 : 0) : (i + (e.shiftKey ? n - 1 : 1)) % n].focus();
  });
  // U-14: skip links.
  document.querySelectorAll('.unified-skip').forEach(a => a.addEventListener('click', e => {
    e.preventDefault();
    if (a.dataset.skip === 'document') {
      if (isMobileLayout()) setMobileSheetOpen(false);
      document.getElementById('content-frame').focus();
    } else {
      setActiveTab('feedback');
      setDrawerCollapsed(false, false);
      if (isMobileLayout()) setMobileSheetOpen(true);
      document.getElementById('drawer').focus();
    }
  }));
  const backdrop = document.getElementById('mobile-dialog-backdrop');
  if (backdrop) backdrop.addEventListener('click', () => { closePopover(); closePinPopover(); cancelRepin(); });
}

// ── Header: theme toggle and the avatar menu (E1) ────────────────────
function wireHeader() {
  applyTheme(currentTheme());
  // #theme=light|dark deep links (app.js router).
  document.addEventListener('annotate:set-theme', (e) => {
    if (e.detail !== 'light' && e.detail !== 'dark') return;
    applyTheme(e.detail);
    try { localStorage.setItem('annotate:theme', e.detail); } catch {}
  });
  document.getElementById('theme-toggle').addEventListener('click', () => {
    const t = currentTheme() === 'dark' ? 'light' : 'dark';
    applyTheme(t);
    try { localStorage.setItem('annotate:theme', t); } catch {}
  });
  document.getElementById('aa-fresh').addEventListener('click', freshTap);
  document.getElementById('copy-link-btn').addEventListener('click', async event => {
    const button = event.currentTarget;
    try {
      const response = await fetch(apiUrl('./api/share-link'), { cache: 'no-store' });
      const data = await response.json();
      if (!response.ok || !data.url) return;
      await navigator.clipboard.writeText(data.url);
      button.textContent = 'Copied';
      setTimeout(() => { button.textContent = 'Copy link'; }, 2000);
    } catch { button.textContent = 'Copy failed'; }
  });
  const btn = document.getElementById('who-btn');
  const panel = document.getElementById('who-panel');
  const setOpen = (open) => { panel.hidden = !open; btn.setAttribute('aria-expanded', open ? 'true' : 'false'); };
  btn.addEventListener('click', (e) => { e.stopPropagation(); setOpen(panel.hidden); });
  document.addEventListener('click', (e) => {
    if (!panel.hidden && !e.target.closest('#who')) setOpen(false);
    // C3: a click anywhere else closes an open ⋯ menu
    if (openMenuId && !e.target.closest('.citem-menu, [data-action="menu"]')) {
      openMenuId = null;
      document.querySelectorAll('.citem-menu').forEach(m => { m.hidden = true; });
      document.querySelectorAll('[data-action="menu"]').forEach(b => b.setAttribute('aria-expanded', 'false'));
    }
  });
}

// ── Send (A2: one Send for everything) ─────────────────────────────
// 2.20 had three paths: header "Push to session" (comments), the round
// bar's "Finish review" (verdicts) and a per-card "Send now". Here every
// verdict, comment and general-feedback draft waits for one Send, which
// does what those did, in one go: answers typed without an option are
// recorded, general feedback is posted, the round is submitted, and open
// comments are pushed.
// A comment needs pushing only if it's open AND has user-side activity newer
// than its last push (2.20 rule, kept).
function needsPush(c, mine) {
  // The server's _comment_needs_push: a pending reopen goes with the round. `mine`: only what a Send of this reviewer takes.
  const his = mine ? isMine : a => !isAgentAuthor(a);
  if (c.round_pending || (c.decision && c.decision.round_pending)) return false;
  if (c.status === 'archived') return false;
  const edited = isMine(c.author) && ownEdited(c);
  if (c.status !== 'open' && !edited && !cardNotes(c).some(n => n.pending)) return false;
  if (mine && !isAgentAuthor(c.author) && !isMine(c.author) && !c.flagged_for_session) return false; // the other one's own Send comes first
  const flaggedAt = c.flagged_at ? tsOf(c.flagged_at) : 0;
  let latest = his(c.author) && c.created_at ? tsOf(c.created_at) : 0;
  // The server's _only_moved: up to 2.43.6 a moved pin set the edit time. One opened again since is still handled for the agent.
  // Releases before November 2026 kept no agent_snapshot, but the time of a resolution and the agent's explanation.
  const handled = c.agent_snapshot ? (c.agent_snapshot.status || 'open') !== 'open' : !!c.response_text || (!!c.resolved_at && tsOf(c.resolved_at) >= flaggedAt);
  const openedAgain = handled && c.status === 'open';
  const moved = !isAgentAuthor(c.author) && c.reanchor && c.reanchor.strategy === 'manual-repin' && !openedAgain
    && Math.abs(tsOf(c.edited_at) - tsOf(c.reanchor.ts)) <= 2000;
  if (c.edited_at && !moved && his(c.edited_by || c.author)) latest = Math.max(latest, tsOf(c.edited_at));
  for (const r of (c.replies || [])) {
    if (his(r.author) && !r.discarded_at) latest = Math.max(latest, tsOf(r.ts));
  }
  if (c.decision && !c.decision.discarded_at && his(c.decision.by)) latest = Math.max(latest, tsOf(c.decision.ts));
  if (edited || (c.replies || []).some(r => goesNext(r) && his(r.author))) return true;
  if (!latest) return false;
  if (!c.flagged_for_session) return true;
  return latest > flaggedAt;
}
// The notes that go out with an answer: every waiting one but the reply that is the answer itself.
function goingNotes(c) {
  const d = decisionAnswer(c);
  return cardNotes(c).filter(n => n.pending && n.key !== 'decision' && !(d && d.via === 'reply' && n.ts === d.ts && n.text === d.text)).map(n => n.text);
}
// The server's _own_edited and _own_words: his comment itself goes the first time, and again when he edited it.
const ownEdited = c => !!c.flagged_at && c.edited_since === c.flagged_at && !c.flagged_for_session && !c.decision_request;
const ownWords = c => c.decision_request || c.flagged_for_session || !isMine(c.author) ? '' : ownEdited(c) ? 'Edited comment: ' + c.text : c.flagged_at ? '' : c.text;
// A comment's line in Findings and the Library.
const commentLine = c => (ownEdited(c) ? '' : 'Comment: ') + sendCommentText(c);
function sendCommentText(c) {
  const notes = [ownWords(c), ...cardNotes(c).filter(n => n.pending).map(n => n.text)].filter(Boolean);
  if (sayIsNew(c)) notes.push(sayDraft(c));
  if (replyDraft(c)) notes.push(replyDraft(c));
  return notes.join('\n\n') || c.text;
}
// "x of n decided" counts the rail's Needs you set (the strip badge's filter)
// plus what the reviewer has answered there and not sent yet. A card answered
// in an earlier round and waiting on the agent no longer needs the reviewer,
// so it is not counted (w6e.16).
function answersNeed(c) {
  return sectionOf(c) === 'ready' &&
    (hasDecisionRequest(c) || (c.replies || []).some(r => isAgentAuthor(r.author)));
}
function roundStats() {
  let pending = 0, decided = 0, total = 0, undecided = 0;
  for (const c of flattenAll(false)) {
    if (!inScope(c)) continue;
    if (sectionOf(c) === 'needs') { total++; undecided++; }
    else if (isSetAside(c) && hasSayDraft(c)) total++; // answered in words at this Send
    else if (answersNeed(c)) { total++; decided++; }
    if (isRoundPending(c)) pending++;
  }
  return { pending, decided, total, undecided };
}

// ── final/: the one Send ─────────────────────────────────────────────
// app/send.js owns the header Send, the phone Send bar and the summary
// dialog for the whole page. For each document the shell supplies what it
// would send (sendables), its rows in the summary (renderSummaryInto) and
// its part of the sending (prepareDocCore); submitPage sends the page in
// one round. Wording is 2.20's.
function setSendNote(text, cls, ms) {
  if (window.AA) window.AA.send.note(text, cls, ms);
}
function updateSendState() {
  if (window.AA) window.AA.changed();
}
// Kept for callers that still name the 2.20 functions.
function updatePushCounter() { updateSendState(); }
function renderRoundBar() { updateSendState(); }

// ── D1: send summary rows for this document ─────────────────────────
// Every decision card with its answer and a pencil to change it in place;
// unanswered cards highlighted; unsent comments; the one general-feedback
// field (pencil to edit, + to add). Only the document on screen is edited
// in place; another document's pencil opens that document's tab.
let sumEditing = null; // card id or 'gf' being edited inside the summary
const sumRestOpen = new Set(); // documents whose 'Not in this Send' group is open
function summarySentence() {
  const plan = sendPlan();
  const q = sendables();
  // One plain phrase per document; app.js joins them into the dialog's one line.
  const roundN = plan.round.length + plan.answers.length;
  const parts = [];
  if (roundN) parts.push(roundN + (roundN === 1 ? ' answer' : ' answers'));
  if (plan.push.length) parts.push(plan.push.length + (plan.push.length === 1 ? ' comment' : ' comments'));
  if (q.gf) parts.push('general feedback');
  return parts.length > 1 ? parts.slice(0, -1).join(', ') + ' and ' + parts[parts.length - 1] : (parts[0] || '');
}
const isOpenQuestion = c => hasDecisionRequest(c) && !c.withdrawn && !decisionAnswer(c) && !isSetAside(c);
function summaryWarning() {
  const plan = sendPlan();
  const roundN = plan.round.length + plan.answers.length;
  const undecided = flattenAll(false).filter(c => isOpenQuestion(c) && !hasSayDraft(c)).length + omitted().rest_missing;
  if (undecided > 0 && roundN > 0) {
    return undecided + (undecided === 1 ? ' question is' : ' questions are') + ' still unanswered; the agent will see ' + (undecided === 1 ? 'it' : 'them') + ' as open.';
  }
  return '';
}
function renderSummaryInto(list, editable) {
  const plan = sendPlan();
  const byNum = (a, b) => (parseInt(NUM_MAP[a.id], 10) || 0) - (parseInt(NUM_MAP[b.id], 10) || 0);
  const inSend = new Set([...plan.round, ...plan.answers, ...plan.push].map(c => c.id));
  // Not in this Send: newest first, by when it was sent or answered; card number when neither (Chang 2026-10-31).
  const restTs = c => Math.max(Date.parse(c.flagged_at) || 0, Date.parse(c.decision && c.decision.ts) || 0);
  const rest = flattenAll(false).filter(c => hasDecisionRequest(c) && !inSend.has(c.id));
  const doc = DOC;
  const decisionRow = (c) => {
    const num = NUM_MAP[c.id];
    const answered = !!decisionAnswer(c);
    const draft = hasSayDraft(c);
    const missing = !answered && !draft;
    const editing = editable && sumEditing === c.id;
    const sent = answered && !draft && !isRoundPending(c);
    const editLabel = missing ? 'Answer' : 'Change';
    let edit = '';
    if (editing) {
      const opts = decisionOptions(c.decision_request);
      edit = `<div class="sum-edit">
        <div class="sum-opts">${opts.map(o => {
          const action = o.custom ? 'custom' : o.id;
          const extra = o.custom ? ` data-option-id="${escAttr(o.id)}" data-option-label="${escAttr(o.labelText)}"` : '';
          return `<button type="button" class="btn btn-sm decision-btn-sum" data-decision-action="${action}" data-id="${escAttr(c.id)}"${extra}>${o.labelHtml}</button>`;
        }).join('')}</div>
        <textarea class="textarea textarea-sm sum-gf-ta" data-decision-say-ta="${escAttr(c.id)}" placeholder="Comment (optional)" rows="2"></textarea>
        <div class="decision-feedback" data-decision-feedback="${escAttr(c.id)}"></div>
      </div>`;
    }
    const pencil = (canChangeAnswer(c) || !answered)
      ? `<button type="button" class="btn btn-ghost btn-xs btn-square" data-sum-edit="${escAttr(c.id)}" data-sum-doc="${doc}" aria-label="${editLabel} #${num || ''}" title="${editLabel}" aria-expanded="${editing ? 'true' : 'false'}">${ico('pencil')}</button>`
      : '<span class="btn btn-xs btn-square btn-ghost" aria-hidden="true" style="visibility:hidden"></span>';
    // The answer under its question, full length; a picked option and
    // the note typed with it read as label + paragraph.
    let ans;
    if (draft) ans = `<p class="rl-note">${esc(sayDraft(c))}</p>`;
    else if (!answered) ans = '<span class="rl-none">Not answered</span>';
    else {
      const t = answerLabel(c).text;
      const d = decisionAnswer(c);
      const cut = t.indexOf('\n\n');
      const label = d.verdict === 'select' ? (cut === -1 ? t : t.slice(0, cut)) : '';
      const note = d.verdict === 'select' ? (cut === -1 ? '' : t.slice(cut + 2).trim()) : t;
      ans = (label ? `<span class="rl-label">${esc(label)}</span>` : '') + (note ? `<p class="rl-note">${esc(note)}</p>` : '');
      if (sent) ans += `<span class="rl-sent">${deliveryHtml(c.delivery_id)}</span>`;
    }
    if (inSend.has(c.id)) ans += goingNotes(c).map(t => `<p class="rl-note">${esc(t)}</p>`).join('');
    return `<div class="sum-row rl-row${missing ? ' is-missing' : ''}${sent ? ' is-sent' : ''}" data-sum-id="${escAttr(c.id)}">
      <div class="rl-k">${num ? `<span class="rl-num">#${num}</span>` : '<span class="rl-num"></span>'}<span class="rl-q">${esc(displayPrompt(c))}</span></div>
      <div class="rl-a">${ans}</div>
      ${pencil}
      ${edit}
    </div>`;
  };
  const commentRow = (c) => {
    // The question being changed keeps its row, with its box, in whichever list it stands: a note from elsewhere brings it here.
    const open = editable && sumEditing === c.id;
    if (open && hasDecisionRequest(c)) return decisionRow(c);
    const num = NUM_MAP[c.id];
    const last = (c.replies || []).filter(r => !r.discarded_at && !isAgentAuthor(r.author)).slice(-1)[0];
    const text = sendCommentText(c);
    const key = ownWords(c) ? 'Comment' : strandedSay(c) || last ? (isAgentAuthor(c.author) ? firstLine(c.text) : 'Reply') : 'Comment';
    // Words typed on a question withdrawn meanwhile go as a note: their box stays.
    return `<div class="sum-row rl-row" data-sum-id="${escAttr(c.id)}">
      <div class="rl-k"><span class="rl-num">${num ? '#' + num : ''}</span><span class="rl-q">${esc(key)}</span></div>
      <div class="rl-a">${(open ? goingNotes(c) : [text]).map(t => `<p class="rl-note">${esc(t)}</p>`).join('')}</div>
      ${open ? `<div class="sum-edit"><textarea class="textarea textarea-sm sum-gf-ta" data-decision-say-ta="${escAttr(c.id)}" aria-label="Your note on #${num || ''}" rows="2"></textarea></div>` : ''}
    </div>`;
  };
  const group = (label, n) => `<div class="sum-group">${label}${n == null ? '' : ` <span class="badge badge-sm badge-ghost">${n}</span>`}</div>`;
  let html = '';
  const verdictRows = [...plan.round, ...plan.answers].sort(byNum);
  if (verdictRows.length) html += group('Answers', verdictRows.length) + verdictRows.map(decisionRow).join('');
  if (plan.push.length) html += group('Comments', plan.push.length) + plan.push.slice().sort(byNum).map(commentRow).join('');
  // General feedback for the document on screen is an open box at the top
  // of the dialog, no button to reveal it (Chang 2026-10-31). Another
  // document's stays a row whose Edit opens that document's tab.
  const gf = gfDraft();
  const gfHost = editable ? document.getElementById('sum-gf-host') : null;
  if (gfHost) {
    gfHost.innerHTML = `<label class="rl-gf"><span class="rl-gf-lbl">General feedback</span>
      <textarea class="textarea sum-gf-ta rl-gf-ta" id="sum-gf-ta" rows="2" placeholder="Anything else for the agent? (optional)"></textarea><span class="gf-hint" id="sum-gf-ta-say" data-hint="" role="status"></span></label>`;
  } else if (gf) {
    html += group('General feedback', 1);
    html += `<div class="sum-row" data-sum-id="gf-${doc}">
      <div class="sum-main">
        <span class="sum-q">“${esc(firstLine(gf))}”</span>
        <button type="button" class="btn btn-xs" data-sum-edit="gf" data-sum-doc="${doc}" aria-label="Edit general feedback">Edit</button>
      </div>
    </div>`;
  }
  // Collapsed by default and built only when opened, like the rail
  // sections (Chang 2026-10-31: "no need to constantly show this or even
  // load it"). The header keeps unanswered ones discoverable.
  const left = omitted();
  if (rest.length + left.rest) {
    const open = sumRestOpen.has(doc) || rest.some(c => c.id === sumEditing);
    const missing = rest.filter(c => !decisionAnswer(c) && !hasSayDraft(c)).length + left.rest_missing;
    html += `<button type="button" class="sec-hdr sum-group sum-rest-hdr" data-sum-rest="${doc}" aria-expanded="${open ? 'true' : 'false'}">${ico('chevDown')}<span>Not in this Send</span><span class="badge badge-sm badge-ghost">${rest.length + left.rest}</span>${missing ? `<span class="sum-rest-missing">· ${missing} not answered</span>` : ''}</button>`;
    // Its older questions are read when it is opened.
    if (open) {
      const old = oldList('rest'), paged = new Set(old.pages.flatMap(p => p.ids)), all = STORE.partial && !left.rest && !old.pages.length;
      // An older one stands here once its page of 50 is read; the others are always here.
      const listed = c => all || paged.has(c.id) || c.id === sumEditing || c.version === old.v || followsViewer(c) || needsReviewer(c) || (old.pages.length > 0 && !old.next);
      html += rest.filter(listed).sort((a, b) => restTs(b) - restTs(a) || byNum(b, a)).map(decisionRow).join('');
      if (!all && sumRestOpen.has(doc)) {
        if (!old.pages.length && !old.failed) readOld(old);
        html += olderServer ? reloadLine('these questions') : old.failed ? '<div class="vrail-empty" role="alert">Older questions could not be loaded. <button type="button" class="btn btn-xs btn-ghost" data-sum-more>Try again</button></div>'
          : old.busy ? '<div class="vrail-empty" role="status">Loading…</div>'
            : old.next ? '<div class="vrail-empty"><button type="button" class="btn btn-xs btn-ghost" data-sum-more>Show 50 more</button></div>' : '';
      }
    }
  }
  list.innerHTML = html;
  list.querySelectorAll('[data-sum-rest]').forEach(btn => btn.addEventListener('click', () => {
    if (!sumRestOpen.delete(btn.dataset.sumRest)) sumRestOpen.add(btn.dataset.sumRest);
    renderSummary();
  }));
  list.querySelectorAll('[data-sum-more]').forEach(btn => btn.addEventListener('click', () => {
    withDoc(doc, () => { const old = oldList('rest'); old.failed = false; readOld(old); });
    renderSummary();
  }));

  // Another document's rows: the pencil opens that document's tab, where
  // the same summary opens with that row in edit mode.
  if (!editable) {
    list.querySelectorAll('[data-sum-edit]').forEach(btn => btn.addEventListener('click', () => {
      if (window.AA) window.AA.go({ view: btn.dataset.sumDoc, send: '1', sumedit: btn.dataset.sumEdit });
    }));
    return;
  }
  const gta = gfHost.querySelector('#sum-gf-ta');
  // The open box grows with its text up to its CSS max-height, then scrolls.
  const grow = () => { gta.style.height = 'auto'; gta.style.height = (gta.scrollHeight + 2) + 'px'; };
  if (gta) {
    gta.value = DRAFTS.gf || '';
    window.AnnotateTyped?.sentToo();
    gta.addEventListener('input', () => {
      typeDraft('gf', gta.value || '');
      const box = document.getElementById('gf-ta');
      if (box) box.value = gta.value;
      renderGeneralFeedback();
      updateSendState();
      grow();
    });
    // At once, for hold() measures after this draw; a frame later when the window is only now opening and has no size yet.
    if (gta.scrollHeight) grow(); else requestAnimationFrame(grow);
    // Not focused on open: that would raise the iPad keyboard.
    if (sumEditing === 'gf') { gta.focus(); if (document.activeElement === gta) sumEditing = null; } // Edit from another tab, once
  }
  list.querySelectorAll('[data-decision-say-ta]').forEach(ta => {
    ta.value = DRAFTS['say:' + ta.dataset.decisionSayTa] || '';
    ta.addEventListener('input', () => {
      typeDraft('say:' + ta.dataset.decisionSayTa, ta.value || '');
      mirrorSay(ta.dataset.decisionSayTa, ta);
      updateSendState();
    });
  });
  list.querySelectorAll('[data-sum-edit]').forEach(btn => btn.addEventListener('click', () => {
    sumEditing = sumEditing === btn.dataset.sumEdit ? null : btn.dataset.sumEdit;
    renderSummary();
  }));
  list.querySelectorAll('.decision-btn-sum').forEach(btn => btn.addEventListener('click', async () => {
    const r = await pickOption(list, btn);
    if (r) { sumEditing = null; renderSummary(); }
  }));
}
function renderSummary() { if (window.AA) window.AA.send.render(); }
function openRoundConfirm() { sumEditing = null; if (window.AA) window.AA.send.open(); }
function closeRoundConfirm() { sumEditing = null; if (window.AA) window.AA.send.close(); }
function isRoundConfirmOpen() { return !!(window.AA && window.AA.send.isOpen()); }
function submitRound() { if (window.AA) return window.AA.send.submit(); }

// What this document's part of one Send carries, as receipt lines.
function sendItems() {
  const p = sendPlan();
  const items = [...p.round, ...p.answers, ...p.push].map(c => {
    const last = (c.replies || []).filter(r => !r.discarded_at && !isAgentAuthor(r.author)).slice(-1)[0];
    const label = hasDecisionRequest(c) ? displayPrompt(c) : firstLine(last && !ownWords(c) ? last.text : c.text);
    const answer = p.push.includes(c) ? sendCommentText(c) : [hasSayDraft(c) ? sayDraft(c) : decisionAnswer(c) ? answerLabel(c).text : '', ...goingNotes(c)].filter(Boolean).join('\n\n');
    // UI-2: `kind` says which call carries the line (the round or the push)
    // and `id` lets a failed draft drop its line; neither goes to the server.
    return { label: '#' + (NUM_MAP[c.id] || '') + ' · ' + label, answer, kind: p.push.includes(c) ? 'push' : 'round', id: c.id };
  });
  if (gfDraft()) items.push({ label: 'General feedback', answer: gfDraft(), kind: 'push', id: 'gf:' + DOC });
  // A Plans line names its plan (History lists it under that plan only).
  if (DOC === 'plans') items.forEach(it => { it.doc = 'plan:' + PLAN_ID; });
  return items;
}
// A document's part of one Send (2.20's order): comment-box text on an
// unanswered card becomes its answer, general feedback becomes its
// general:* item. No UI here; app/send.js reports it.
// em5q: a document's drafts at the press of Send: which card, which text. A
// draft a save on its way already carries is that save's, not this Send's.
function takeDrafts() {
  const carried = c => cardSaves.has(c.id) && cardSaves.get(c.id).typed === DRAFTS['say:' + c.id];
  return {
    drafts: DRAFTS, doc: typedDoc(DOC), version: CURRENT_VERSION, place: planFields(),
    says: flattenAll(false).filter(c => (hasSayDraft(c) || strandedSay(c)) && !carried(c)).map(c => ({ c, text: DRAFTS['say:' + c.id], typed: typedOf('say:' + c.id, DRAFTS['say:' + c.id]) })),
    replies: flattenAll(false).filter(replyDraft).map(c => ({ c, text: DRAFTS[c.id], typed: typedOf(c.id, DRAFTS[c.id]) })),
    gf: gfDraft() ? DRAFTS.gf : '', gfTyped: typedOf('gf', gfDraft()),
  };
}
// Saves those drafts, as they read at the press, to the plan and version they
// were typed on; text typed since stays in its box. `held`: cards whose save
// was not confirmed, left out of the round; a held card's drafts stay in their boxes.
async function prepareDocCore(taken, held) {
  let ok = true, wrote = 0; // `ok`: every save was answered and is in the list as read; `wrote`: saves tried (a failed one may still have landed)
  const failed = [];
  // The question as it was at the press picks the card; the read before Send, how to write to it.
  const targetOf = shown => findCommentById(feedbackTarget(shown).id) || shown;
  const save = async (card, path, key, words, typed, fields, place) => {
    const doc = DOC, answer = sure(newSave({ doc: taken.doc, card, path, key, words, place, ofSend: true, body: Object.assign({ text: words.trim(), typed }, whoAmI(), fields) }));
    enterDoc(VIEW_DOC || doc); // the page may be in use while this waits (app.js: free)
    try { return await answer; } finally { enterDoc(doc); }
  };
  const here = (key, text) => (taken.drafts[key] || '') === text; // not here: another tab sent it since the press
  for (const { c: shown, text, typed } of taken.says) {
    if (!here('say:' + shown.id, text)) continue;
    const target = targetOf(shown);
    if (held.has(shown.id) || held.has(target.id)) continue;
    wrote++;
    const at = 'comments/' + encodeURIComponent(target.id), key = 'say:' + shown.id;
    const r = await (isUnresolvedDecision(target) ? save(target.id, at + '/decision', key, text, typed, { verdict: 'comment', defer_push: true }) : save(target.id, at + '/reply', key, text, typed));
    if (r) { ok = keepSaved(r) && ok; clearSayDraft(shown.id, text, taken.drafts); delete decisionChanging[shown.id]; }
    else { ok = false; failed.push(shown.id); held.add(shown.id).add(target.id); }
  }
  for (const { c: shown, text, typed } of taken.replies) {
    if (!here(shown.id, text)) continue;
    const target = targetOf(shown);
    if (held.has(shown.id) || held.has(target.id)) continue;
    wrote++;
    const r = await save(target.id, 'comments/' + encodeURIComponent(target.id) + '/reply', shown.id, text, typed);
    if (r && (taken.drafts[shown.id] || '') === text) {
      setDraft(shown.id, '', taken.drafts);
      document.querySelectorAll('[data-reply-for="' + cssEsc(shown.id) + '"]').forEach(ta => { if (ta.value === text) ta.value = ''; });
    }
    if (r) ok = keepSaved(r) && ok; else { ok = false; failed.push(shown.id); held.add(shown.id).add(target.id); }
  }
  const gf = taken.gf.trim();
  if (gf && here('gf', taken.gf)) {
    wrote += IDENTITY ? 1 : 0;
    const at = 'general:' + taken.version;
    const created = IDENTITY ? await save(undefined, 'comments', 'gf', taken.gf, taken.gfTyped,
      Object.assign({ anchor_id: at, anchor_label: 'General feedback', version: taken.version, target: null }, taken.place), { anchorId: at, anchorLabel: 'General feedback' }) : null;
    if (!created) { ok = false; failed.push('gf:' + DOC); }
    else { ok = keepConfirmed(at, created, true) && ok;
      // The text that went has no id here any more: one that has was typed or put back meanwhile, with the same words.
      if (taken.drafts.gf === taken.gf && !window.AnnotateTyped?.named({ key: 'gf', doc: taken.doc, text: taken.gf })) setDraft('gf', '', taken.drafts);
    }
  }
  if (DOC === VIEW_DOC) {
    const g = document.getElementById('gf-ta');
    if (g) g.value = DRAFTS.gf || '';
  }
  return { ok, failed, wrote };
}
// A reopened finding this reviewer has not sent yet.
function isReopenPending(c) {
  const last = (c.reopened || []).slice(-1)[0];
  return !!(c.round_pending && c.status !== 'archived' && last && IDENTITY && (IDENTITY.reviewer_authors || [IDENTITY.email]).includes(last.by));
}
// Everything this reviewer has recorded for the page's one round.
function pageRoundPending() {
  return flattenStore(false).filter(c => isRoundPending(c) || isReopenPending(c)).length;
}
// What Discard pending would take: also an answer discarded before `discarded_at`, whose message still waits (_discarded_before).
function discardable() {
  return pageRoundPending() + flattenStore(false).filter(c => { const d = c.decision;
    return d && d.discarded && !d.discarded_at && isMine(d.by) && c.status !== 'archived' && (c.replies || []).some(r => goesNext(r) && r.ts === d.ts && r.author === d.by); }).length;
}
// The page's one Send: every document's drafts, then ONE round (verdicts,
// reopens, Library revisions across every tab and the open comments with new
// activity), or, with nothing round-pending, ONE push of those comments.
// `alsoPending` says another tab has round-pending
// work the comment store does not show (Library revisions).
// `receipt`: the Send summary's lines, kept by the server for History.
// UI-2: each call carries only its own receipt lines (the round's verdicts,
// reopens and edits; the push's comments), both under one send_id, so a
// failed call leaves its lines out of History. Returns the lines actually
// sent and the lines that were not (they stay pending, as their drafts,
// verdicts and comments are untouched).
// A Send belongs to the tab and the press: what is written after it, here or elsewhere, waits for the next one. No answer is
// not a failure: the tab asks again under the same id, which the server takes once. No other tab goes on with it, and the
// same tab after a reload only asks what became of it (`left`: its request was on its way).
const SENDING = 'annotate:send:' + location.pathname;
function keepSend(rec) { try { if (rec) sessionStorage.setItem(SENDING, JSON.stringify(rec)); else sessionStorage.removeItem(SENDING); } catch {} }
function cutSend() {
  try { return JSON.parse(sessionStorage.getItem(SENDING) || 'null'); } catch { return null; } finally { keepSend(null); }
}
// The parts of a card that are not sent yet, by the server's names (_after_press), as this Send takes them.
function partNames(c) {
  const edited = isMine(c.edited_by || c.author) ? c.edited_at || '' : '';
  return [...unsentParts(c), ...(edited || isMine(c.author) ? ['comment|' + c.id + '|' + edited] : []), ...(isMine(c.restored_by) ? ['restored|' + c.id + '|' + c.restored_at] : [])];
}
function named(c) {
  if (c.id && (unsentParts(c).length || needsPush(c))) sendingNow.parts.set(c.id, [...(sendingNow.parts.get(c.id) || []), ...partNames(c)]);
}
// `say`: shows a line in the Send window while it waits.
async function submitPage(alsoPending, receipt, say) {
  sendingNow = { at: Date.now(), parts: new Map() };
  giveWay();
  try { return await submitPageNow(alsoPending, receipt, say); } finally { sendingNow = null; keepSend(null); picturesMayGo(); }
}
async function submitPageNow(alsoPending, receipt, say) {
  let sentCount = 0, delivered = false, last = null, unknown = false;
  const lines = Array.isArray(receipt) ? receipt : [], sendId = lines.length ? newSendId() : null;
  flattenStore(false).forEach(named);
  sendingNow.parts.set('library', window.AA.providers.library?.revisions() || []);
  keepSend({ id: sendId });
  // em5q: what was on screen at the press: the documents, each one's drafts,
  // plan and version, and the Review version, which the round records (a newer
  // version never stops it). The page takes no input until the result shows (app.js).
  const taken = Object.fromEntries(DOCS.map(doc => [doc, withDoc(doc, takeDrafts)]));
  const version = withDoc('review', () => CURRENT_VERSION);
  // #40118: texts whose card is not loaded at the press. They go with this Send if it arrives in time; else the result names them.
  const waiting = Object.fromEntries(DOCS.map(doc => [doc, withDoc(doc, () => new Map(lostDrafts().map(([key]) => [key, DRAFTS[key]])))]));
  // Saves on their way finish first, however long that takes; a refused one holds its card back.
  const held = new Set(cardSaves.keys()), waits = posting.size;
  if (waits) say('Saving ' + waits + (waits === 1 ? ' change' : ' changes') + ' first. The Send follows by itself.');
  const saving = cardSaves.size + posting.size > 0;
  const saves = [...cardSaves].map(([id, s]) => s.post.then(r => { if (r) held.delete(id); }));
  await Promise.all([...posting, ...saves]);
  const unsaved = [...held];
  // A slow or failed read never stops a Send: the reads before the round wait
  // 4 s in all, then the store as shown goes (a read given up lands harmlessly: markSent).
  const readBy = Date.now() + 4000;
  const inTime = read => Promise.race([read, new Promise(go => setTimeout(() => go(false), Math.max(0, readBy - Date.now())))]);
  // The summary's own read stands for this one while it is new and nothing was being saved.
  const opened = Date.now() - summaryRead.at < 2000 && !saving && summaryRead.done;
  if (!(opened && await inTime(opened)) && Date.now() < readBy) await inTime(pollStore());
  const failedIds = new Set();
  // What was saved elsewhere after the press belongs to the next Send.
  const before = c => tsOf(stamp(c)) < sendingNow.at + serverAhead && (named(c), true);
  for (const doc of Object.keys(taken)) withDoc(doc, () => { // #40118: saved in another tab since the summary was drawn
    const late = new Set(savedElsewhere().filter(before).map(c => c.id));
    if (late.size) { adoptCards([...late]); lines.push(...sendItems().filter(it => late.has(it.id)).map(it => ({ cat: doc, ...it }))); }
  });
  for (const tab of TABS) {
    const late = new Set(tabElsewhere(tab).filter(before).map(c => c.id));
    if (!late.size) continue;
    adoptCards([...late]);
    const its = window.AA.providers[tab]?.pending() || [];
    lines.push(...its.filter(it => late.has(it.id) && !lines.some(l => l.cat === tab && l.id === it.id)).map(it => ({ cat: tab, ...it })));
  }
  // Text typed on a card the agent has since withdrawn goes as a reply to it.
  applyLive();
  for (const doc of Object.keys(taken)) withDoc(doc, () => {
    const now = waiting[doc].size ? takeDrafts() : { says: [], replies: [] };
    const says = now.says.filter(x => waiting[doc].get('say:' + x.c.id) === x.text), replies = now.replies.filter(x => waiting[doc].get(x.c.id) === x.text);
    taken[doc].says.push(...says);
    taken[doc].replies.push(...replies);
    const come = new Set([...says, ...replies].map(x => x.c.id));
    if (come.size) lines.push(...sendItems().filter(it => come.has(it.id) && !lines.some(l => l.cat === doc && l.id === it.id)).map(it => ({ cat: doc, ...it })));
  });
  let unsure = 0; // saves tried in a document where one was refused, had no answer or is on a card the list does not have
  const by = { at: Date.now() + SAVE_LIMIT, over: false }; // a document's turn to save its boxes comes within 15 s
  try {
    for (const doc of Object.keys(taken)) {
      // em5q L2: a document whose turn has not come by the limit (a load ahead of it) is held, and its job, when it runs, does nothing.
      let started = false;
      const job = withDocAsync(doc, () => { if (by.over) return null; started = true; return prepareDocCore(taken[doc], held); });
      const r = await Promise.race([job, new Promise(go => setTimeout(() => { if (!started) by.over = true; go(); }, Math.max(0, by.at - Date.now()))).then(() => started ? job : null)]);
      if (r) { r.failed.forEach(id => failedIds.add(doc + '|' + id)); if (!r.ok) unsure += r.wrote; continue; }
      const { says, replies, gf } = taken[doc];
      says.concat(replies).forEach(({ c }) => { held.add(c.id).add(withDoc(doc, () => feedbackTarget(c).id)); failedIds.add(doc + '|' + c.id); });
      if (gf.trim()) failedIds.add(doc + '|gf:' + doc);
    }
  } finally { by.over = true; }
  const failed = lines.filter(it => it.id && (failedIds.has(it.cat + '|' + it.id) || held.has(it.id)));
  // A change that did not save on a card with no line here (an edit of a sent note) is named too.
  unsaved.filter(id => !lines.some(it => it.id === id)).forEach(id => failed.push({ label: '#' + (NUM_MAP[id] || '') + ' · your edit', id }));
  const keep = held.size ? { held: [...held] } : {};
  const sent = [];
  // Library lines carry no kind: its comments read "Comment: …".
  const kindOf = (it) => it.kind || (/^Comment: /.test(it.answer || '') ? 'push' : 'round');
  let roundLines = lines.filter(it => !failed.includes(it) && kindOf(it) === 'round');
  let pushLines = lines.filter(it => !failed.includes(it) && kindOf(it) === 'push');
  // uzd.10: the store read above is current, and the server's answer to each save is in it (keepSaved).
  // Read again only for a save that failed or whose card is not in it. The whole list takes 1.5 s to read (FLD).
  if (unsure) await inTime(pollStore());
  applyLive();
  // A round line asks the server even when the store read after the saves failed.
  let doRound = pageRoundPending() > 0 || alsoPending || roundLines.length > 0;
  // The round carries open comments with new activity (general feedback,
  // replies), so a Send wakes the owner once; push only when there is no round.
  // A line is sent only by a request that carried it: with lines, the server is always asked.
  let doPush = !doRound && (pushLines.length > 0 || flattenStore(false).some(needsPush));
  // A line whose own call is not needed goes with the other call.
  if (!doRound) { pushLines = roundLines.concat(pushLines); roundLines = []; }
  if (!doPush) { roundLines = roundLines.concat(pushLines); pushLines = []; }
  const left = leaving();
  // em5q V1: a server that cannot hold a card back would send it with the rest.
  const stopped = held.size && !(CAPS && CAPS.held);
  if (stopped) { failed.push(...roundLines, ...pushLines); doRound = doPush = false; }
  const already = [], recorded = [];
  // em5q T1: a reply with nothing pending sends nothing (it had already gone); the lines the server held back did not go.
  const account = (j, its) => {
    if (!j) { failed.push(...its); return; }
    last = j; delivered = delivered || j.delivery === 'active_monitor';
    recorded.push(...j.receipt || []);
    const kept = new Set(j.held_ids || []), gone = new Set(j.gone_ids || []); // gone: sent or discarded in another tab
    const unlisted = new Set(j.unlisted_ids || []); // another copy of the question went, without these words: nothing is said of them
    its.filter(it => !unlisted.has(it.id)).forEach(it => (kept.has(it.id) ? failed : j.delivery === 'noop' || gone.has(it.id) ? already : sent).push(it));
  };
  const pressed = { since: new Date(sendingNow.at + serverAhead).toISOString(), what: Object.fromEntries(sendingNow.parts) };
  const send = async (path, its, fields) => {
    keepSend({ id: sendId, left: true });
    const r = await askUntil(sendId, path, 'POST', Object.assign(receiptPayload(its, sendId), pressed, fields, keep));
    unknown = !!r.old;
    return r.data || false;
  };
  if (doRound) {
    // The version is passed in: the round needs nothing from the document on screen, so no document job waits for it.
    const j = await send('rounds/submit', roundLines, { version });
    if (j) sentCount += (j.comment_count || 0) + (j.edit_count || 0);
    account(j, roundLines);
    // Activity arriving during this Send waits for the next manual Send.
    doPush = false;
  }
  if (doPush) {
    const j = await send('push-session', pushLines);
    if (j) sentCount += j.flagged_count || 0;
    account(j, pushLines);
  }
  if (last) {
    SESSION_MONITOR = { active: delivered, monitor_count: last.monitor_count || 0, delivery: last.delivery || 'queued', owner: last.monitor_owner || null };
    markSent(last.comment_ids, last.delivery_id, left);
  }
  historyDirty = true;
  if (last && !failed.length) histSent = true;
  const order = (it) => lines.indexOf(it);
  sent.sort((a, b) => order(a) - order(b));
  const went = recorded.length ? recorded : sent; // the lines as the server recorded them, which History counts too: also what it took without a line of this tab
  historyNews(went.length && { id: sendId, ts: new Date(Date.now() + serverAhead).toISOString(), version, items: went });
  // uzd.10: the one read-back of this Send; the caller shows it with reload(result.readBack).
  // em5q: it lands when it lands; the result does not wait for it.
  const back = readBack();
  DOC_CARD.open = {}; // a Send folds every card he opened again
  loadHistory();
  failed.sort((a, b) => order(a) - order(b));
  if (last) {
    // Legacy monitor counts do not prove that Orca accepted the prompt.
    delivered = false;
    try {
      const response = await fetch(apiUrl('./api/delivery'), { cache: 'no-store', signal: AbortSignal.timeout(3000) });
      const data = await response.json();
      SUMMARY_DELIVERY = data;
      delivered = data.latest?.id === last.delivery_id && data.latest.delivered === true;
    } catch {}
  }
  // Its card arrived too late: neither sent nor failed, and no longer among the texts without a card.
  const late = Object.keys(taken).flatMap(doc => withDoc(doc, () => { const lost = new Set(lostDrafts().map(([key]) => key));
    return [...waiting[doc]].filter(([key, text]) => DRAFTS[key] === text && !lost.has(key) && !failedIds.has(doc + '|' + draftCard(key))); })).length;
  return { ok: !failed.length, late, sent: went, failed, already, unknown, stopped: !!stopped, sentCount, delivered, automatic: true, any: !!last, send_id: sendId, delivery_id: last?.delivery_id, readBack: back };
}
// em5q: the activity each card showed when a Send's request left (`leaving`):
// on the answer, the cards it names show that activity as sent at once; anything
// newer (another tab's answer) stays pending. The read-back brings the rest
// whenever it lands, and a read asked before this answer never puts them back.
function leaving() {
  return new Map(flattenStore(true).map(c => [c.id, { at: stamp(c), reopen: !!c.round_pending,
    decision: c.decision && c.decision.round_pending && c.decision.id ? c.decision.id + '|' + c.decision.ts : null, // em5q C1: one with no id waits for the read
    notes: new Set((c.replies || []).filter(goesNext).map(noteKey)) }]));
}
const noteKey = r => [r.author, r.ts, r.edited_at || '', r.text].join('|');
function markSent(ids, deliveryId, left) {
  const sent = new Set(ids || []), now = new Date().toISOString();
  const mark = c => {
    const was = sent.has(c.id) && left.get(c.id);
    if (!was) return c;
    const out = Object.assign({}, c, { flagged_for_session: true, flagged_at: was.at, delivery_id: deliveryId });
    if (c.decision && c.decision.round_pending && c.decision.id + '|' + c.decision.ts === was.decision) out.decision = Object.assign({}, c.decision, { round_pending: undefined });
    if (was.reopen) delete out.round_pending;
    out.replies = (c.replies || []).map(r => r.sent_at === null && was.notes.has(noteKey(r)) ? Object.assign({}, r, { sent_at: now }) : r);
    return out;
  };
  const same = SHOWN === LIVE;
  STORE = mapCards(STORE, mark);
  LIVE = mapCards(LIVE, mark);
  if (same) SHOWN = LIVE;
  storeNew = storeTaken = ++storeAsked;
  computeNumbers();
  showStore();
}
function newSendId() {
  return crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
}
function receiptPayload(receipt, id) {
  if (!id) return {};
  if (!Array.isArray(receipt) || !receipt.length) return { send_id: id };
  return {
    send_id: id,
    receipt: receipt.slice(0, 200).map(it => {
      const line = { cat: it.cat, label: String(it.label || '—').slice(0, 300) };
      if (it.answer) line.answer = String(it.answer).slice(0, 600);
      if (it.doc) line.doc = it.doc;
      // em5q H4: the server leaves held cards' lines out of History; an older server refuses ids.
      if (it.id && CAPS && CAPS.receipt_ids) line.id = it.id;
      return line;
    }),
  };
}
// 2.20 behaviour and wording: clears the pending verdicts only (typed
// comments and general feedback stay as drafts). Returns { count, readBack } or null.
async function discardPage() {
  const j = await apiRoundDiscard();
  if (!j) return null;
  // uzd.10: the one read-back of this Discard; the caller shows it with reload(result.readBack).
  const back = readBack();
  await Promise.all(Object.values(back));
  return { count: j.comment_count || 0, edits: j.edit_count || 0, readBack: back };
}
function wireRoundBar() {
  let t = null;
  window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(updateSendState, 120); });
}

// ── v2.19 owner chip ─────────────────────────────────────────────────
// current.meta.json `owner` is stamped by cli.py publish/claim:
// {owner_session, owner_agent, owner_label, claimed_at}. Read-only here —
// no liveness polling; META is refreshed by the existing 8s poll.
function relTime(iso) {
  const t = iso ? new Date(iso).getTime() : NaN;
  if (!t) return '';
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return 'just now';
  const m = s / 60;
  if (m < 60) return Math.round(m) + ' min ago';
  const h = m / 60;
  if (h < 24) return Math.round(h) + ' h ago';
  const d = h / 24;
  if (d < 14) return Math.round(d) + ' d ago';
  try { return 'on ' + new Date(iso).toLocaleDateString(); } catch { return ''; }
}
function renderOwnerChip() {
  const el = document.getElementById('owner-chip');
  if (!el) return;
  const o = META && META.owner;
  const label = o && typeof o === 'object'
    ? (o.owner_label || o.label || o.owner_agent || o.owner_session || null)
    : null;
  const row = document.getElementById('owner-row');
  if (!label) {
    if (row) row.hidden = true;
    el.textContent = '';
    el.title = '';
    return;
  }
  if (row) row.hidden = false;
  const when = o.claimed_at || o.ts || o.since || o.updated_at || null;
  el.textContent = '';
  const dot = document.createElement('span');
  dot.className = 'owner-chip-dot';
  el.appendChild(dot);
  el.appendChild(document.createTextNode(label));
  const rel = when ? relTime(when) : '';
  if (rel) {
    const w = document.createElement('span');
    w.className = 'owner-chip-when';
    w.textContent = ' · claimed ' + rel;
    el.appendChild(w);
  }
  el.title = (o.owner_session ? 'Session ' + o.owner_session : 'Owner ' + label)
    + (o.owner_agent ? ' (' + o.owner_agent + ')' : '')
    + (when ? '\nclaimed ' + when : '');
}

// ── Bridge: postMessage with the content iframe ─────────────────────
// Content -> shell: {type:'annotate:pin-click', anchorId, anchorLabel, x, y}   (anchor clicked → CREATE popover)
//                   {type:'annotate:pin-open', anchorId, anchorLabel, commentIds, x, y}  (pin clicked → reverse lookup)
//                   {type:'annotate:ready', version}
//                   {type:'annotate:scroll-result', anchorId, found}
//                   {type:'annotate:excerpts', version, excerpts: {anchorId: {text, name, card} | {missing}}}
//                   {type:'annotate:back-to-card', commentId}  ("Back to #N" clicked on an evidence target)
// Shell -> content: {type:'annotate:scroll-to', anchorId, target, back: {commentId, n, from} | null}
//                   {type:'annotate:comment-counts', counts: {anchorId: n},
//                    pins: {anchorId: [{id, n, unread, target, decision,
//                                        decisionRequest: {evidence}, decisionVerdict, changing}]}}
// A pin with decisionRequest gets a question card in the document, built by
// stripCard (the rail's builder); its actions run here, not in the frame.
//
// Click coordinates arriving from the iframe are iframe-viewport-relative;
// translate them into shell-viewport coordinates before positioning popovers.
function frameOffset() {
  const frame = document.getElementById('content-frame');
  if (!frame) return { left: 0, top: 0 };
  const r = frame.getBoundingClientRect();
  return { left: r.left, top: r.top };
}

function wireBridge() {
  window.addEventListener('message', (e) => {
    // F1: only our own document frame, on our own origin, is heard.
    const frameEl = document.getElementById('content-frame');
    if (!BRIDGE_ORIGIN || e.origin !== BRIDGE_ORIGIN || !frameEl || e.source !== frameEl.contentWindow) return;
    const data = e.data || {};
    if (!data || typeof data !== 'object') return;
    // em5q L2: while a Send runs, the reader's commands from the document (links, pins, keys) are ignored.
    if (/^annotate:(navigate|open-version|pin-click|pin-open|back-to-card|key)$/.test(data.type) && window.AA && window.AA.send.locked()) return;
    if (data.type === 'annotate:navigate') {
      // U-11: a link to another page on this server opens in the whole window.
      let url;
      try { url = new URL(String(data.url || ''), location.href); } catch { return; }
      if (url.origin === BRIDGE_ORIGIN) window.location.assign(url.href);
      return;
    }
    if (data.type === 'annotate:open-version') {
      // A plan revision's previous/next link opens it in the same tab.
      if (window.AA && VIEW_DOC && /^v\d{1,10}$/.test(String(data.version))) window.AA.go({ view: VIEW_DOC, v: data.version });
      return;
    }
    // The frame shows VIEW_DOC; a message is only handled while that
    // document's state is the one loaded (and never from a frame that is
    // still showing the previous document).
    if (DOC !== VIEW_DOC) return;
    if (frameEl.dataset.doc !== DOC) return;
    if (data.type === 'annotate:pin-click') {
      // Re-pin mode: the click IS the comment's new location.
      if (repinCommentId) {
        completeRepin(data.anchorId, data.anchorLabel, data.target || null);
        return;
      }
      const off = frameOffset();
      closePinPopover();
      openPopoverForCreate(data.anchorId, data.anchorLabel,
        (data.x || window.innerWidth / 2) + off.left,
        (data.y || window.innerHeight / 2) + off.top,
        data.target || null);
    } else if (data.type === 'annotate:pin-open') {
      // Re-pin mode: clicking a pin re-anchors to that pin's anchor (no
      // inner target — the pin represents the whole anchor).
      if (repinCommentId) {
        completeRepin(data.anchorId, data.anchorLabel, null);
        return;
      }
      const off = frameOffset();
      closePopover();
      const pinCommentIds = data.commentIds || [];
      // A numbered pin represents one exact comment. Make that a one-click
      // reverse lookup: reveal the rail, switch filters if necessary, and
      // focus the matching card. Aggregate pins still need the chooser
      // popover because they intentionally represent multiple comments.
      if (pinCommentIds.length === 1) {
        const c = findCommentById(pinCommentIds[0]);
        if (c) {
          closePinPopover();
          markRead([c]);
          focusSidebarCard(c.id);
          return;
        }
      }
      openPinPopover(data.anchorId, data.anchorIds || [], data.commentIds || [], data.anchorLabel,
        (data.x || window.innerWidth / 2) + off.left,
        (data.y || window.innerHeight / 2) + off.top);
    } else if (data.type === 'annotate:content-fullscreen') {
      // P1: a full-viewport overlay opened/closed inside the content doc
      autoCollapseForFullscreen(!!data.active);
    } else if (data.type === 'annotate:ready') {
      // content doc finished loading + adapter.js initialized
      autoCollapseForFullscreen(false); // version switch discards any overlay
      sendCommentCountsToFrame();
      markSeen(CURRENT_VERSION);
      loadSeen().then(() => notHisAct(() => renderVersionRail())); // the document has loaded, also one that came by itself
      // If a goto-location click triggered a version switch to get here,
      // the scroll-to couldn't be sent until now (the previous iframe
      // document, and its anchor registry, didn't exist yet).
      if (pendingGoto && pendingGoto.commentId === highlightedCommentId) {
        const { anchorId, target } = pendingGoto;
        pendingGoto = null;
        scrollToAnchorInFrame(anchorId, target);
      } else {
        pendingGoto = null;
      }
    } else if (data.type === 'annotate:excerpts') {
      // Text of the anchors the open cards cite, for the rail card's quoted
      // excerpt and evidence previews. Posted only when it changes.
      if (!data.excerpts || typeof data.excerpts !== 'object') return;
      if (data.version && data.version !== CURRENT_VERSION) return; // a stale document
      EXCERPTS = data.excerpts;
      EXCERPTS_VERSION = data.version || CURRENT_VERSION;
      ANCHOR_ORDER = data.anchorOrder || {};
      const held = holdBoxes(); // a slow document lands while he types in the list
      renderDrawer();
      held();
    } else if (data.type === 'annotate:back-to-card') {
      // "Back to #N" on an evidence target the rail card sent the reader to.
      const c = data.commentId ? findCommentById(data.commentId) : null;
      if (c) focusSidebarCard(c.id);
    } else if (data.type === 'annotate:key') {
      onShellKey({ key: String(data.key || ''), metaKey: !!data.meta, ctrlKey: !!data.ctrl, shiftKey: !!data.shift, altKey: false,
        target: document.body, preventDefault() {} });
    } else if (data.type === 'annotate:scroll-result') {
      // adapter.js reports whether the requested anchor actually resolved to
      // a DOM node. Only act on it when it belongs to the comment we just
      // asked to scroll to (same comment AND same anchor) — avoids a stale
      // result from an earlier click clobbering a newer one.
      if (!highlightedCommentId) return;
      const c = findCommentById(highlightedCommentId);
      if (!c || c.anchor_id !== data.anchorId) return;
      if (!data.found) {
        markGotoUnavailable(highlightedCommentId);
      } else if (gotoUnavailable[highlightedCommentId]) {
        // Anchor resolved after all (e.g. retried on its birth version):
        // clear the sticky "location unavailable" state.
        delete gotoUnavailable[highlightedCommentId];
        renderDrawer();
      }
    }
  });
}

function sendCommentCountsToFrame(onlyAnchor, commentId, pinsOnly, read) {
  const frame = document.getElementById('content-frame');
  if (!frame || !frame.contentWindow || DOC !== VIEW_DOC) return;
  const counts = {};
  const pins = {};
  for (const [aid, items] of Object.entries(STORE.anchors || {})) {
    if (onlyAnchor && aid !== onlyAnchor) continue;
    // F9: unresolved decision cards get a pin + strip on whichever version
    // is being viewed (adapter.js skips the strip if the anchor no longer
    // exists in this version's document).
    const list = items.map(c => withQuestion(Object.assign({}, c, { anchor_id: aid })))
      .filter(c => docOf(c) === DOC).filter(onCurrentVersion).filter(c => !isNewerThanViewed(c));
    if (!list.length) continue;
    counts[aid] = list.length;
    pins[aid] = list
      .map(c => {
        const withdrawn = c.status === 'addressed_by_agent' && !decisionAnswer(c) && !c.withdrawn;
        const hasDecisionRequest = !!(c.decision_request && !withdrawn &&
          c.status !== 'archived' && c.status !== 'resolved_in_version');
        const decisionPending = hasDecisionRequest && !c.withdrawn && !decisionAnswer(c);
        const decisionResolved = !!(decisionAnswer(c) &&
          c.status !== 'archived' && c.status !== 'resolved_in_version');
        return {
          id: c.id,
          n: NUM_MAP[c.id] || 0,
          unread: readStateOf(c) !== 'read',
          state: numState(c),
          // Creation-time granular target. Older comments without one remain
          // at the anchor corner; new comments can render the numbered pin at
          // the exact clicked element/offset inside that anchor.
          target: c.target || null,
          decision: decisionPending,
          // The document draws a card for these (stripCard builds it); the
          // evidence says where it goes. Sent after the answer too, so the
          // card keeps its place with your choice and notes on it.
          decisionRequest: hasDecisionRequest && !pageReadOnly()
            ? { evidence: Array.isArray(c.decision_request.evidence) ? c.decision_request.evidence : null } : null,
          decisionVerdict: decisionResolved ? c.decision.verdict : null,
          changing: !!DOC_CARD.changing[c.id],
        };
      })
      .sort((a, b) => a.n - b.n);
  }
  // `rounds` tells the adapter to post its own verdicts with defer_push;
  // `changes` tells it the server offers the D2 "Request changes" verdict;
  // `select` tells it a custom option id posts the D3 `select` verdict.
  // Live state for every question card baked into the page body: the body
  // must never show a question as open when the rail says it is not.
  const cardStates = {};
  const noteCard = (c, archived) => {
    if ((onlyAnchor && c.anchor_id !== onlyAnchor) || docOf(c) !== DOC || isNewerThanViewed(c)) return;
    if (!c.decision_request) return;
    const prev = cardStates[c.anchor_id];
    if (prev && !prev.archived) return; // a live card beats an archived copy
    const cls = archived ? 'done' : classify(c);
    cardStates[c.anchor_id] = { state: cls, label: statusLabel(c, cls), archived };
  };
  for (const [aid, items] of Object.entries(STORE.anchors || {})) {
    if (onlyAnchor && aid !== onlyAnchor) continue;
    items.forEach(c => noteCard(withQuestion(Object.assign({}, c, { anchor_id: aid })), false));
  }
  for (const [aid, items] of Object.entries(STORE.archived || {})) {
    if (onlyAnchor && aid !== onlyAnchor) continue;
    (Array.isArray(items) ? items : []).forEach(c =>
      noteCard(Object.assign({}, c, { anchor_id: aid, status: 'archived' }), true));
  }
  const board = boardLink();
  postToFrame({ type: 'annotate:comment-counts', onlyAnchor, commentId, pinsOnly, read, counts, pins, cardStates,
    board: board ? { url: board.url, prefix: PROJECT.board.prefix } : null });
}


function scrollToAnchorInFrame(anchorId, target, back) {
  postToFrame({ type: 'annotate:scroll-to', anchorId, target: target || null, back: back || null });
}

// ── Wire popover buttons ─────────────────────────────────────────────
function wirePopover() {
  // Close (×, Esc) keeps the text for the next composer; Cancel discards it.
  document.getElementById('pop-close').addEventListener('click', closePopover);
  document.getElementById('pop-cancel').addEventListener('click', discardPopover);
  document.getElementById('pop-save').addEventListener('click', savePopover);
  document.getElementById('pop-ta').addEventListener('input', keepPopDraft);
  // One delegated keydown handler on the document: Ctrl/Cmd+Enter submits
  // whichever comment composer holds focus, so every composer behaves
  // identically and the binding survives drawer re-renders. The reply and
  // decision-comment textareas used to wire their own per-render listeners,
  // which drifted apart and left the general-feedback box with no shortcut.
  document.addEventListener('keydown', onShellKey);
}
// One key handler for keys pressed in the rail and keys the document frame
// forwards ('annotate:key', see adapter.js) — E3 shortcuts work after a
// click in the document too.
function onShellKey(e) {
  {
    if (e.key === 'Escape') {
      // The open rail overlay closes last: only when nothing on top of it was open.
      const layered = document.getElementById('popover').classList.contains('vis') || document.getElementById('pin-popover').classList.contains('vis') || isRoundConfirmOpen() || openMenuId;
      if (!layered && isRailModal()) setMobileSheetOpen(false);
      closePopover(); closePinPopover(); cancelRepin(); closeRoundConfirm();
      if (openMenuId) { openMenuId = null; document.querySelectorAll('.citem-menu').forEach(m => { m.hidden = true; }); }
      const wp = document.getElementById('who-panel'); if (wp) wp.hidden = true;
    }
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      const t = e.target;
      if (isRoundConfirmOpen()) {
        e.preventDefault(); // Only the Send button submits the round.
      } else if (document.getElementById('popover').classList.contains('vis')) {
        savePopover();
      } else if (t.dataset && t.dataset.submit) {
        // Library and Findings boxes name their own Save button: ⌘↵ saves
        // the typed text there, like the reply box, instead of opening Send.
        e.preventDefault();
        const btn = document.querySelector(t.dataset.submit);
        if (btn && !btn.disabled) btn.click();
      } else if (t.classList && t.classList.contains('reply-ta')) {
        e.preventDefault();
        const btn = document.querySelector('[data-action="reply"][data-id="' + cssEsc(t.dataset.replyFor) + '"]');
        if (btn) btn.click();
      } else if (!document.getElementById('send-btn').disabled || isMobileLayout()) {
        // E3: ⌘↵ opens the send summary (and sends from inside it, above).
        e.preventDefault();
        openRoundConfirm();
      }
      return;
    }
    handleShortcut(e);
  }
}

// ── E3: keyboard shortcuts ────────────────────────────────────────────
// A previous / F next card · 1–9 pick an option on the active card ·
// C comment on the active card · ⌘↵ send. Never while typing.
// Their ids in order, with those of Earlier pages that are here and not drawn now.
function visibleCards() {
  return [...document.querySelectorAll('#comment-list .citem, #comment-list .earlier-block[data-block]')]
    .flatMap(e => e.dataset.commentId ? [e.dataset.commentId] : withIdIndex(() => blockCards(Number(e.dataset.block))).map(c => c.id));
}
function handleShortcut(e) {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  // final/: on Library and Findings the same keys move through that view.
  if (DOC !== VIEW_DOC) { if (window.AA) window.AA.shortcut(e); return; }
  const t = e.target;
  if (t && t.closest && (t.isContentEditable || t.closest('textarea, input, select'))) return;
  if (isRoundConfirmOpen() || document.getElementById('popover').classList.contains('vis')) return;
  const k = e.key.toLowerCase();
  if (k === 'a' || k === 'f') {
    if (activeTab !== 'feedback') setActiveTab('feedback');
    const cards = visibleCards();
    if (!cards.length) return;
    e.preventDefault();
    let i = cards.indexOf(highlightedCommentId);
    i = i === -1 ? (k === 'f' ? 0 : cards.length - 1) : Math.max(0, Math.min(cards.length - 1, i + (k === 'f' ? 1 : -1)));
    const c = findCommentById(cards[i]);
    if (!c) return;
    markRead([c]);
    highlightedCommentId = c.id;
    sendCommentCountsToFrame();
    if (isGeneralAnchor(c.anchor_id)) renderDrawer();
    else goToCommentLocation(c.anchor_id, gotoVersionFor(c), c.id);
    const el = railCardEl(c.id); // the redraw above left Earlier cards undrawn
    if (el) el.scrollIntoView({ block: 'nearest' });
    return;
  }
  const card = highlightedCommentId && railCardEl(highlightedCommentId);
  if (!card) return;
  if (/^[1-9]$/.test(e.key)) {
    const btn = card.querySelectorAll('.decision-btn')[Number(e.key) - 1];
    if (btn && !btn.disabled) { e.preventDefault(); btn.click(); }
    return;
  }
  if (k === 'c') {
    const ta = card.querySelector('.decision-say-ta, .reply-ta');
    if (ta) { e.preventDefault(); ta.focus(); }
  }
}

// ── Master render ─────────────────────────────────────────────────
function renderAll() {
  renderVersionRail();
  if (DOC !== VIEW_DOC) return;
  if (window.AA) window.AA.docTitle(DOC, CURRENT_VERSION ? ('Version ' + CURRENT_VERSION) : '');
  renderDrawer();
  renderGeneralFeedback();
  updateSendState();
  renderOwnerChip();
  sendCommentCountsToFrame();
}

// ── Document state ───────────────────────────────────────────────
// The variables at the top hold the version state of document DOC; the
// other document's is kept in DOC_STATE. The comment store, read state,
// numbering and project are page-wide and never swapped.
const DOC_STATE = {};
let docBusy = 0;
let frameReady = { doc: null, version: null };
let frameWaiters = [];
function freshDocState(doc) {
  return {
    META: { current: null, history: [], content_stamps: {} }, SEEN: {}, CURRENT_VERSION: null, EXCERPTS: {}, EXCERPTS_VERSION: null, ANCHOR_ORDER: {},
    DRAFTS: loadDrafts(doc), pendingGoto: null, highlightedCommentId: null, openMenuId: null, sumEditing: null, gfOpen: false,
  };
}
function captureDocState() {
  return { META, SEEN, CURRENT_VERSION, EXCERPTS, EXCERPTS_VERSION, ANCHOR_ORDER, DRAFTS, pendingGoto, highlightedCommentId, openMenuId, sumEditing, gfOpen };
}
function installDocState(s) {
  ({ META, SEEN, CURRENT_VERSION, EXCERPTS, EXCERPTS_VERSION, ANCHOR_ORDER, DRAFTS, pendingGoto, highlightedCommentId, openMenuId, sumEditing, gfOpen } = s);
}
function enterDoc(doc) {
  DOC_STATE[DOC] = captureDocState();
  installDocState(DOC_STATE[doc] || freshDocState(doc));
  DOC = doc;
  ownDrafts();
}
// The plan changed under a kept state (withdrawn): its drafts stay filed
// under that plan; this one's are read.
function ownDrafts() {
  if (DRAFTS_KEY.get(DRAFTS) !== draftsKey(DOC)) DRAFTS = loadDrafts(DOC);
}
// A synchronous read of another document (counts, summary rows).
function withDoc(doc, fn) {
  if (doc === DOC) return fn();
  const prev = DOC;
  enterDoc(doc);
  try { return fn(); } finally { enterDoc(prev); }
}
// An asynchronous job on one document (loading, sending). Jobs run one at a
// time; the page shows a modal (the Send summary) or nothing interactive
// for that document meanwhile.
let docQueue = Promise.resolve();
function withDocAsync(doc, fn) {
  const run = async () => {
    const prev = DOC;
    docBusy++;
    enterDoc(doc);
    try { return await fn(); } finally { enterDoc(prev); docBusy--; }
  };
  const p = docQueue.then(run, run);
  docQueue = p.catch(() => {});
  return p;
}
function latestVersion() {
  return META.current || (META.history && META.history.length ? META.history[META.history.length - 1].version : null);
}
function projectedVersion() {
  return (DOC === 'review' && STORE.current_version) || latestVersion();
}
function firstVersion() {
  const want = window.AA ? window.AA.versionFor(DOC) : null;
  if (!CURRENT_VERSION) CURRENT_VERSION = (want && (META.history || []).some(h => h.version === want)) ? want : projectedVersion();
}
async function loadDocState(doc) {
  return withDocAsync(doc, async () => {
    await loadMeta();
    firstVersion();
    await loadSeen();
  });
}
// Re-read the page from the server (after a Send); renders the document on
// screen and tells every tab.
// `back`: an action's readBack() (Send, Discard). Each read that succeeded is
// reused; one that failed is read again. A failed store read-back marks the
// shown store stale as of the action's finish (called right after its POST
// succeeded); the first store read asked after that which succeeds, a poll's
// too, shows it, even one that landed before the failure. An earlier read cannot.
let backRead = null; // that read of the whole list while it is on its way: a poll meanwhile asks for no second one
function readBack() {
  const done = storeAsked;
  const store = loadStore().then(ok => {
    // A skipped read (a save overtook it) is not this action's page either: the next read shows it.
    if (ok === 'skipped' || (!ok && storeTaken <= done)) staleAfter = done; else if (!ok) applyLive(); // reloadPage shows it
    if (backRead === store) backRead = null;
    return ok === true;
  });
  if (STORE_VIEW === 'poll') backRead = store;
  return { store, read: loadReadState(), cats: loadCategories() };
}
async function reloadPage(back) {
  back = back || {};
  await Promise.all([[back.store, loadStore], [back.read, loadReadState], [back.cats, loadCategories]]
    .map(([done, load]) => done ? done.then(ok => ok || load()) : load())); // no read-back: read now, not a tick later
  showStore();
}
function showStore() {
  if (VIEW_DOC) withDoc(VIEW_DOC, renderAll);
  document.dispatchEvent(new CustomEvent('annotate:store'));
  if (window.AA) window.AA.changed();
}
function frameIsReady() {
  return frameReady.doc === VIEW_DOC && frameReady.version === CURRENT_VERSION;
}
function whenFrameReady() {
  if (frameIsReady()) return Promise.resolve();
  return new Promise(res => { frameWaiters.push(res); setTimeout(res, 8000); });
}
let visitRead = null; // the versions of the document he opens, while they are on their way (readLatePlan)
// Show a document: its rail, its frame and its History section.
async function activateDoc(doc, version, switching) {
  await DOCS_LOADED;
  await docQueue;
  if (!DOCS.includes(doc)) doc = 'review';
  if (switching && VIEW_DOC !== doc) applyLive(); // Keep the startup snapshot on first open.
  if (DOC !== doc) enterDoc(doc);
  ownDrafts();
  VIEW_DOC = doc;
  VIEW_DRAFTS = DRAFTS;
  if (!CURRENT_VERSION) {
    await (visitRead = loadMeta());
    visitRead = null;
    CURRENT_VERSION = projectedVersion();
  }
  if (version && version !== CURRENT_VERSION && (META.history || []).some(h => h.version === version)) {
    CURRENT_VERSION = version;
  }
  const frame = document.getElementById('content-frame');
  if (frame.dataset.doc !== doc || frame.dataset.version !== CURRENT_VERSION || frame.dataset.plan !== String(PLAN_ID)) {
    frameReady = { doc: null, version: null };
    frame.dataset.plan = String(PLAN_ID);
    loadIframe(CURRENT_VERSION);
    // uzd: let the document's request leave before the rail renders (~100 ms on FLD).
    await new Promise(res => setTimeout(res, 0));
  }
  const gf = document.getElementById('gf-ta');
  if (gf) gf.value = DRAFTS.gf || '';
  projectSnapshot = '';
  renderProject();
  loadDelivery();
  renderAll();
  openLinkedCard();
  // v9o: the first time a document shows after a load, a composer that held
  // unsent text is open again.
  if (!popReopened.has(doc)) { popReopened.add(doc); reopenPopDraft(); }
  return whenFrameReady();
}
const popReopened = new Set();
function parkDoc() {
  if (VIEW_DOC) applyLive();
  VIEW_DOC = null;
  setFresh(0, '', false);
}

// ── Categories (one page per project) ───────────────────────────────
// ./api/categories: which tabs exist, the server's counts per tab (so every
// device agrees), the findings sets, the plans and the linked pages.
let CATEGORIES = null;
// #40128: the plans are nearly all of it and seldom change. Asked with the mark of those held here, the server leaves them out.
const plansHeld = () => CATEGORIES?.plans_mark ? 'plans=' + CATEGORIES.plans_mark : '';
async function loadCategories() {
  try {
    const got = await pollJson('./api/categories' + (plansHeld() && '?' + plansHeld()));
    if (!got.ok) return false;
    if (!got.same) takeCategories(got.data);
    return true;
  } catch { return false; }
}
// The page's counts, plans and tabs from an api/categories answer (a read, or a read mark's: see postReadItems).
function takeCategories(data) {
  const { plans, plan_topics, plans_mark } = data.plans ? data : CATEGORIES || {};
  CATEGORIES = { ...data, plans, plan_topics, plans_mark };
  if (typeof CATEGORIES.read_only === 'boolean') {
    CAPS = Object.assign({}, CAPS, { read_only: CATEGORIES.read_only });
    document.body.classList.toggle('page-read-only', pageReadOnly());
  }
  const previousPlan = PLANS.find(p => p.id === PLAN_ID);
  PLANS = Array.isArray(CATEGORIES.plans) ? CATEGORIES.plans : [];
  const nextPlan = PLANS.find(p => p.id === PLAN_ID);
  if (previousPlan && nextPlan && previousPlan.current !== nextPlan.current) {
    const saved = DOC_STATE.plans;
    if (saved) {
      if (saved.CURRENT_VERSION === previousPlan.current) saved.CURRENT_VERSION = nextPlan.current;
      saved.META = { ...saved.META, current: nextPlan.current, history: nextPlan.history };
    }
    // The plan on screen never follows by itself (Chang, 2026-11-01): the
    // "Latest is …" banner offers the new revision.
    if (DOC === 'plans') META = { ...META, current: nextPlan.current, history: nextPlan.history };
  }
  // Plans opens on the first plan in section order (tracking first); a
  // hidden plan opens only by link, an archive page from Open project.
  if (!PLAN_ID || !PLANS.some(p => p.id === PLAN_ID)) PLAN_ID = (PLANS.find(p => p.section !== 'hidden' && !isArchivePlan(p)) || PLANS.find(isArchivePlan) || {}).id || null;
  DOCS = PLAN_ID ? ['review', 'plans'] : ['review'];
  if (window.AnnotateDocs) window.AnnotateDocs.docs = DOCS;
  if (DOC === 'review') renderProject(); // Open project lists the archive pages
}
// An archive page of finished Review topics (long_pages.py), stored as a plan:
// out of the Plans picker, listed under Open project. categories.is_archive_plan mirrors it.
function isArchivePlan(p) {
  return !!p && p.section === 'archive';
}
// The Plans tab shows one plan; another plan starts from its latest revision.
async function selectPlan(id) {
  if (!PLANS.some(p => p.id === id) || id === PLAN_ID) return;
  await docQueue;
  if (DOC === 'plans') enterDoc('review');
  // Nothing renders the next plan into the boxes still on screen until it shows.
  if (VIEW_DOC === 'plans') parkDoc();
  PLAN_ID = id;
  if (!DOCS.includes('plans')) { DOCS = ['review', 'plans']; if (window.AnnotateDocs) window.AnnotateDocs.docs = DOCS; }
  delete DOC_STATE.plans;
  await loadDocState('plans');
  if (window.AA) window.AA.go({ view: 'plans', plan: id });
}

// ── Init ─────────────────────────────────────────────────────────
// The address the page was opened with, tidied before anything else runs
// (this runs when the script loads, before init, any request or the frame):
// - a private review key (#review=<key>) leaves the address bar at once;
//   the session exchange below uses this copy (UI-27);
// - a 2.20.3-era version link (?v=vN, the Review document) moves into the
//   hash (#view=review&v=vN), where the router reads versions (UI-10).
const REVIEW_KEY = (() => {
  const hash = new URLSearchParams(location.hash.slice(1));
  const search = new URLSearchParams(location.search);
  const key = hash.get('review');
  const v = search.get('v');
  const reload = performance.getEntriesByType('navigation')[0]?.type === 'reload';
  if (reload) { hash.delete('v'); search.delete('v'); }
  if (key == null && !v && !reload) return null;
  hash.delete('review');
  if (v && !reload) {
    search.delete('v');
    const view = hash.get('view');
    if (!hash.get('v') && (!view || view === 'review')) { hash.set('view', 'review'); hash.set('v', v); }
  }
  const s = search.toString(), h = hash.toString();
  history.replaceState(null, '', location.pathname + (s ? '?' + s : '') + (h ? '#' + h : ''));
  return key;
})();
// F7: a private review link (#review=<key>) opens a reviewer session first;
// without it every API call is refused on the public origin.
async function startReviewerSession() {
  const reviewKey = REVIEW_KEY;
  // Google sign-in (when the server has it on): no access and no review key.
  const signin = document.querySelector('meta[name="annotate-signin"]');
  if (!reviewKey && signin) {
    location.replace(signin.content + encodeURIComponent(location.pathname + location.search + location.hash));
    return false;
  }
  if (!reviewKey) return true;
  let name = 'Reviewer';
  try { name = localStorage.getItem('annotate:reviewer-name') || name; } catch {}
  const response = await fetch(apiUrl('./api/reviewer/session'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: reviewKey, name }) }).catch(() => null);
  if (!response || !response.ok) {
    showStatus('This review link is invalid or expired.');
    return false;
  }
  return true;
}
function showStatus(text) {
  const status = document.getElementById('delivery-status');
  status.hidden = false;
  status.textContent = text;
}
// UI-24: a card link (#feedback=<id>, main's form; #c=<id> also) opens that
// card: the router shows its document (at the card's own version unless the
// card follows the viewer), then the rail shows the card expanded and
// highlighted. takeCardLink() runs before the router reads the hash.
let linkedCard = null;
function cardLinkId(params = new URLSearchParams(location.hash.slice(1))) {
  return params.get('feedback') || params.get('c');
}
function takeCardLink() {
  const p = new URLSearchParams(location.hash.slice(1));
  const id = cardLinkId(p);
  const c = id ? findCommentById(id) : null;
  const doc = c && docOf(c);
  if (!doc || !DOCS.includes(doc)) return;
  linkedCard = c.id;
  const sameView = p.get('view') === doc;
  if (!sameView) p.set('view', doc);
  if (!sameView || !p.get('v')) {
    const own = withDoc(doc, () => followsViewer(c) ? null : c.version);
    if (own) p.set('v', own); else p.delete('v');
  }
  history.replaceState(null, '', location.pathname + location.search + '#' + p.toString());
}
// A linked card the short list left out is read by its id. A read that fails is asked again by the page's next poll.
function wantLinkedCard() {
  const id = cardLinkId();
  linkWaits = STORE.partial && id && !ALSO_READ.has(id) && !findCommentById(id) ? id : null;
  if (!linkWaits) return null;
  ALSO.add(id);
  return pollStore();
}
function openLinkedCard() {
  const c = linkedCard && findCommentById(linkedCard);
  linkedCard = null;
  if (!c || docOf(c) !== VIEW_DOC) return;
  cardExpanded[c.id] = true;
  focusSidebarCard(c.id);
}
// The shell itself never scrolls; only its panes do. iPad browsers still
// scroll the page (toolbar collapse, the keyboard), and with body
// overflow:hidden there is no way back: the header and Send are gone (Chang,
// 2026-10-30, iPad Chrome). Put it back, except while the keyboard is up.
function keepShellUnscrolled() {
  const typing = el => !!(el && el.closest && el.closest('textarea,input,[contenteditable="true"]'));
  const unscroll = () => {
    if (!window.scrollY && !document.body.scrollTop) return;
    let ae = document.activeElement;
    try { if (ae && ae.tagName === 'IFRAME') ae = ae.contentDocument.activeElement; } catch {}
    if (typing(ae)) return;
    window.scrollTo(0, 0);
    document.body.scrollTop = 0;
  };
  window.addEventListener('scroll', unscroll, { passive: true });
  document.body.addEventListener('scroll', unscroll, { passive: true });
  if (window.visualViewport) window.visualViewport.addEventListener('resize', unscroll); // keyboard closed
  window.addEventListener('focusin', () => setTimeout(unscroll, 300));
}
let DOCS_LOADED_resolve;
const DOCS_LOADED = new Promise(res => { DOCS_LOADED_resolve = res; });
async function init() {
  keepShellUnscrolled();
  if (!await startReviewerSession()) return;

  try {
    SECTION_OPEN = { ...JSON.parse(localStorage.getItem('annotate:sections') || '{}') };
    delete SECTION_OPEN.earlier; // kept by a version before 2.43.8
  } catch {}

  // T11: live draft capture — every keystroke lands in the persistent
  // store, so even a reload (not just a re-render/version switch) keeps it.
  document.getElementById('comment-list').addEventListener('input', (e) => {
    if (e.target && e.target.classList && e.target.classList.contains('reply-ta')) {
      typeDraft(e.target.dataset.replyFor, e.target.value || '');
      updateSendState();
    }
  });
  // UI-23: "Show more" / "Show less" under a long comment.
  document.getElementById('comment-list').addEventListener('click', (e) => {
    const btn = e.target.closest && e.target.closest('[data-action="text-more"]');
    if (!btn) return;
    e.stopPropagation();
    const open = !commentTextOpen[btn.dataset.id];
    commentTextOpen[btn.dataset.id] = open;
    const t = document.getElementById(btn.getAttribute('aria-controls'));
    if (t) t.classList.toggle('is-open', open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = open ? 'Show less' : 'Show more';
  });
  document.getElementById('drawer-body').addEventListener('scroll', tendOldSoon, { passive: true });
  new ResizeObserver(tendOldSoon).observe(document.getElementById('drawer-body')); // also when the rail is opened
  // An Earlier feedback block coming on screen: its "Show more" is measured again (see fillEarlier).
  document.getElementById('comment-list').addEventListener('contentvisibilityautostatechange', (e) => {
    if (e.skipped) return;
    if ('block' in e.target.dataset) tendOldSoon();
    // Handled late (a busy page), the block may be off screen again: unmeasured,
    // a comment would show "Show more" for nothing; its next coming on screen measures it.
    else if (e.target.checkVisibility({ contentVisibilityAuto: true })) syncExcerptClamps(e.target, true);
  }, true);

  wireHeader();
  wireTabs();
  wirePopover();
  wirePinPopover();
  wireGeneralFeedback();
  wireRailCollapse();
  wireMobileChrome();
  wireRoundBar();
  wireBridge();
  window.addEventListener('message', (e) => {
    const frame = document.getElementById('content-frame');
    if (!frame || e.source !== frame.contentWindow || e.origin !== BRIDGE_ORIGIN) return;
    if (!e.data || e.data.type !== 'annotate:ready') return;
    frameReady = { doc: frame.dataset.doc, version: frame.dataset.version };
    const w = frameWaiters; frameWaiters = [];
    setTimeout(() => w.forEach(f => f()), 0);
  });

  prefetch(VERSIONS_SHORT);
  const who = resolveIdentity();
  await Promise.all([loadSessionMonitor(), loadCapabilities()]);
  document.getElementById('share-row').hidden = !(CAPS && CAPS.private_share_links);

  IDENTITY = await who;
  AUTHOR = authorValue(IDENTITY);
  prefetch('./api/seen' + authorQuery(), () => fetch(apiUrl('./api/seen' + authorQuery()), { cache: 'no-store' }));
  updateAuthorIndicator();
  if (!IDENTITY && location.protocol === 'https:' && !CAPS) {
    showStatus('Open the private review link to view this page.');
    return;
  }

  // The page's store and every document are loaded up front, so the page's
  // counts and the one Send cover all of them before any tab is opened.
  await Promise.all([loadStore(), loadReadState(), loadCategories(), loadProject()]);
  if (PLAN_ID) prefetch('./api/plans/' + encodeURIComponent(PLAN_ID));
  loadBoard();
  DRAFTS = loadDrafts(DOC);
  for (const doc of DOCS) await loadDocState(doc);
  // Before the first screen: a linked card the short list left out, and the cards of an older version.
  await wantLinkedCard();
  takeCardLink();
  await Promise.all(DOCS.map(doc => withDoc(doc, () => needsVersion() && readOld(oldList('version')))));
  wantDraftCards();
  DOCS_LOADED_resolve();
  opened = true;
  resumeSaves();
  document.dispatchEvent(new CustomEvent('annotate:store'));
  if (window.AA) window.AA.changed();
  loadHistory();
  const cut = cutSend();
  if (cut && window.AA) window.AA.send.afterReload(cut);

  // #40118: what another tab on this page sent is not offered here again (clearSentDrafts).
  window.addEventListener('storage', (e) => {
    const doc = DOCS.find(d => withDoc(d, () => draftsKey(d)) === e.key);
    if (!doc) return;
    const read = s => { try { return JSON.parse(s || '{}') || {}; } catch { return {}; } };
    const was = read(e.oldValue), now = read(e.newValue);
    const gone = Object.keys(was).filter(k => was[k] && !now[k] && k !== 'pop' && !k.startsWith('sending:'));
    gone.forEach(k => CLEARED.set(doc + '|' + k, { doc, key: k, text: was[k] }));
    if (gone.length) pollStore();
  });

  // One refresh at a time. Hidden tabs make no requests; foreground resumes now.
  // v9o: a poll that brings nothing new (every read a 304 or the same body)
  // does no other work. Every 8 s while things change or the reviewer is
  // active; after a quiet minute every 15 s, after two every 30 s; any key,
  // click or return to the tab brings 8 s back.
  // Chang (2026-11-01): the page must not change under the reviewer. A poll
  // reads the store into LIVE and updates only History and the banner at the
  // top, which says what is waiting; the cards, the document and typed text
  // change when he taps it, picks a version, or acts on a card.
  let refreshing = null; // the check on its way: a promise that ends with it
  let refreshTimer;
  let nextAt = 0;
  let idlePolls = 0;
  const pollDelay = () => idlePolls < 8 ? 8000 : idlePolls < 16 ? 15000 : 30000;
  function schedule(ms) {
    clearTimeout(refreshTimer);
    if (document.hidden) return;
    nextAt = Date.now() + ms;
    refreshTimer = setTimeout(refresh, ms);
  }
  // A check on its way may have read the versions before the one the button names: only then wait for it, and check again.
  pollNow = async (behind) => { idlePolls = 0; if (lateAt < Infinity) lateAt = 0; if (behind) await refreshing; return refresh(); };
  async function refresh() {
    clearTimeout(refreshTimer);
    if (document.hidden) return;
    // A poll already on its way schedules the next one itself. A document
    // switch or a post on its way only defers this one a moment, not a whole
    // cycle: under load two skips put a delivery receipt 16 s late (agent-annotate-pla).
    if (refreshing) return;
    if (docBusy || (pendingPosts && Date.now() - postsSince < 60000)) { schedule(1000); return; }
    let ended;
    refreshing = new Promise(done => { ended = done; });
    let changed = false;
    try {
      pollChanged = false;
      const asked = ++storeAsked; // the store read is as fresh as /api/poll's answer, not later
      const gate = { etags: await askPoll(), reads: [] };
      const doc = VIEW_DOC;
      const onDoc = doc && DOC === doc && !docBusy;
      // Where the last Send got to comes with the page's meta: read it with
      // the rest, not after it.
      const delivery = onDoc ? gated(gate, loadMeta).then(() => gated(gate, loadDelivery)) : gated(gate, loadDelivery);
      await gated(gate, () => Promise.all([backRead || pollStore(asked), loadReadState(), loadCategories(), loadSessionMonitor(), loadProject(), delivery]));
      if (planIsLate() && Date.now() >= lateAt) readLatePlan(); // nothing waits for it
      if (historyDirty) loadHistory();
      historyCheck();
      gated(gate, loadBoard);
      pollReads = [...new Set(gate.reads)];
      changed = pollChanged;
      if (changed) {
        if (onDoc) renderVersionBanner();
        if (window.AA) window.AA.changed();
      }
    } finally {
      refreshing = null;
      ended();
      idlePolls = changed ? 0 : idlePolls + 1;
      schedule(pollDelay());
    }
  }
  const active = () => {
    if (idlePolls < 8) return;
    idlePolls = 0;
    if (nextAt - Date.now() > 8000) schedule(8000);
  };
  document.addEventListener('pointerdown', active, true);
  document.addEventListener('keydown', active, true);
  window.addEventListener('message', (e) => { if (e.data && e.data.type && String(e.data.type).indexOf('annotate:') === 0) active(); });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(refreshTimer);
    idlePolls = 0;
    if (!document.hidden) refresh();
  });
  schedule(8000);
}

// What app/*.js reads and calls. Reads go through withDoc(), so a document
// that is not on screen answers from its own state.
window.AnnotateDocs = {
  docs: DOCS,
  loaded: DOCS_LOADED,
  viewDoc: () => VIEW_DOC,
  activate: activateDoc,
  linkPending,
  park: parkDoc,
  whenFrameReady,
  version: (doc) => withDoc(doc, () => CURRENT_VERSION),
  counts: (doc) => withDoc(doc, docCounts),
  olderShown: (doc) => withDoc(doc, () => !!CURRENT_VERSION && !!latestVersion() && CURRENT_VERSION !== latestVersion()),
  roundStats: (doc) => withDoc(doc, roundStats),
  countOnce,
  counted,
  cardsAt,
  sendables: (doc) => withDoc(doc, sendables),
  elsewhere: (tab) => tabElsewhere(tab, true).length,
  strays,
  goingNotes,
  commentLine,
  sentence: (doc) => withDoc(doc, summarySentence),
  warning: (doc) => withDoc(doc, summaryWarning),
  openQuestions: (doc) => withDoc(doc, () => flattenAll(false).filter(isOpenQuestion).length),
  items: (doc) => withDoc(doc, sendItems),
  renderSummaryInto: (doc, el) => withDoc(doc, () => renderSummaryInto(el, doc === VIEW_DOC)),
  historyStarts,
  historyActed,
  editDeliveryHtml,
  renderHistoryInto: (doc, shown) => withDoc(doc, () => renderVersionRail(shown)),
  isArchivePlan,
  submitPage,
  askSaved,
  pause,
  readUnsent,
  lostDrafts: (doc) => withDoc(doc, () => lostDrafts().map(([, id, text]) => ({ text, loading: stillLoading(id), over: overLimit(id), why: keptWhy(id) }))),
  awayDrafts,
  lateWords,
  cardsStuck: () => alsoFailed && DOCS.some(doc => withDoc(doc, lostDrafts).some(([, id]) => stillLoading(id))),
  discardPage,
  pageRoundPending,
  discardable,
  reload: reloadPage,
  sumEdit: (id) => { sumEditing = id; },
  setDrawerCollapsed: (c) => setDrawerCollapsed(c, false),
  setMobileSheetOpen,
  isMobileLayout,
  // The page's shared state and helpers for Library and Findings.
  categories: () => CATEGORIES,
  board: boardLink,
  plans: () => PLANS,
  planId: () => PLAN_ID,
  selectPlan,
  sentRounds,
  withdrawnQuestions,
  store: () => STORE,
  comments: (includeArchived) => flattenStore(includeArchived),
  findComment: findCommentById,
  commentCategory,
  number: (id) => NUM_MAP[id],
  identity: () => IDENTITY,
  readStateOf,
  markRead,
  markReadItems,
  readRecord: (id) => READ[id] || null,
  isRoundPending,
  isReopenPending,
  needsPush,
  deliveryLabel,
  deliveryHtml,
  deliveryNote: () => DELIVERY_NOTE,
  decisionAnswer,
  answerLabel,
  displayPrompt,
  decisionOptions,
  ticketsHTML,
  authorLabel,
  whoName,
  createComment: (anchorId, anchorLabel, text, version, target, extra) => sure({ id: newSendId(), at: Date.now(), key: 'pop', path: 'comments', doc: 'review',
    body: Object.assign({ anchor_id: anchorId, anchor_label: anchorLabel, text, version, target: target || null }, whoAmI(), extra) }),
  decide: (id, verdict, text) => sure({ id: newSendId(), at: Date.now(), card: id, path: 'comments/' + encodeURIComponent(id) + '/decision', body: Object.assign({ verdict, text, defer_push: true, over: overOf(id), stood: finished(id) }, whoAmI()) }),
  refreshStore: reloadPage,
  ico,
  typed: TYPED,
  // adapter.js draws the document's question cards with the rail's builder.
  stripCard,
  stripVerdictChip,
  syncClamps: syncExcerptClamps,
};

document.addEventListener('DOMContentLoaded', init);
// A new private review link in the address bar starts a new session.
window.addEventListener('hashchange', () => {
  if (window.AA && window.AA.send && window.AA.send.holdNav()) return; // em5q L2: followed once the Send is over
  if (new URLSearchParams(location.hash.slice(1)).has('review')) { location.reload(); return; }
  takeCardLink(); // runs before the router's own hashchange listener (app.js)
  wantLinkedCard();
});

})();
