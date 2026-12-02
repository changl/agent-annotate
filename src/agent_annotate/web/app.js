// ── annotate: one page per project ──────────────────────────────────────
// The page has the tabs Review · Library · Findings · Plans (each shown when
// the project has that kind of content). They switch views in place on one URL
// and share one feedback rail, one History, one Send and one set of needs-you
// and unread counts (computed by the server, ./api/categories, so every device
// agrees).
// Review and Plans are documents served by the accepted shell (shell.js,
// window.AnnotateDocs); Library and Findings are views of this page
// (library.js, findings.js). This file holds the shared helpers (AAUI), the
// page core (AA), the header tabs, the rail and the one Send. The project's
// other pages are listed in the rail's Documents tab (shell.js).

// ── Shared helpers ──────────────────────────────────────────────────────
(function () {
  'use strict';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function fmtTs(iso) {
    if (!iso) return '';
    try { return new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); }
    catch { return String(iso).slice(0, 16).replace('T', ' '); }
  }
  // Lucide icons (ISC License, (c) Lucide Icons and Contributors)
  const ICON = {
    pencil: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
    chevDown: '<path d="m6 9 6 6 6-6"/>',
    chevLeft: '<path d="m15 18-6-6 6-6"/>',
    message: '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
    redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5A5.5 5.5 0 0 0 4 14.5A5.5 5.5 0 0 0 9.5 20H13"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    list: '<line x1="8" x2="21" y1="6" y2="6"/><line x1="8" x2="21" y1="12" y2="12"/><line x1="8" x2="21" y1="18" y2="18"/><line x1="3" x2="3.01" y1="6" y2="6"/><line x1="3" x2="3.01" y1="12" y2="12"/><line x1="3" x2="3.01" y1="18" y2="18"/>',
    olist: '<line x1="10" x2="21" y1="6" y2="6"/><line x1="10" x2="21" y1="12" y2="12"/><line x1="10" x2="21" y1="18" y2="18"/><path d="M4 6h1v4"/><path d="M4 10h2"/><path d="M6 18H4c0-1 2-2 2-3s-1-1.5-2-1"/>',
    quote: '<path d="M3 21c3 0 7-1 7-8V5c0-1.25-.756-2.017-2-2H4c-1.25 0-2 .75-2 1.972V11c0 1.25.75 2 2 2 1 0 1 0 1 1v1c0 1-1 2-2 2s-1 .008-1 1.031V20c0 1 0 1 1 1z"/><path d="M15 21c3 0 7-1 7-8V5c0-1.25-.757-2.017-2-2h-4c-1.25 0-2 .75-2 1.972V11c0 1.25.75 2 2 2h.75c0 2.25.25 4-2.75 4v3c0 1 0 1 1 1z"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    image: '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    rotate: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  };
  const ico = (n) => '<svg class="i" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICON[n] || '') + '</svg>';

  // A rail section in the accepted style (B2: sections, 2.20.3 words).
  function section(key, label, count, bodyHtml, opts) {
    opts = opts || {};
    const open = opts.open !== false;
    const id = 'sec-' + (opts.scope ? opts.scope + '-' : '') + key;
    const badge = count == null ? '' : `<span class="badge badge-sm ${opts.badge || 'badge-ghost'}">${count}</span>`;
    return `<section class="sec ${opts.cls || ''}" data-section="${esc(key)}"><button type="button" class="sec-hdr" data-sec-toggle="${esc(key)}" aria-expanded="${open}" aria-controls="${esc(id)}">${ico('chevDown')}<span>${esc(label)}</span>${badge}</button><div class="sec-body" id="${esc(id)}"${open ? '' : ' hidden'}>${bodyHtml}</div></section>`;
  }
  function wireSections(root, store) {
    root.querySelectorAll('[data-sec-toggle]').forEach(b => b.addEventListener('click', () => {
      const body = document.getElementById(b.getAttribute('aria-controls'));
      const open = b.getAttribute('aria-expanded') !== 'true';
      b.setAttribute('aria-expanded', String(open));
      body.hidden = !open;
      if (store) store(b.dataset.secToggle, open);
    }));
  }
  // Word-level difference (added underlined, removed struck).
  function diffWords(a, b) {
    const x = String(a || '').split(/(\s+)/), y = String(b || '').split(/(\s+)/);
    const n = x.length, m = y.length;
    if (n * m > 200000) return '<del>' + esc(a) + '</del> <ins>' + esc(b) + '</ins>';
    const t = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) t[i][j] = x[i] === y[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
    let i = 0, j = 0, out = '', del = '', ins = '';
    const flush = () => { out += del.trim() ? '<del>' + esc(del) + '</del>' : esc(del); out += ins.trim() ? '<ins>' + esc(ins) + '</ins>' : esc(ins); del = ins = ''; };
    while (i < n && j < m) {
      if (x[i] === y[j]) { flush(); out += esc(y[j]); i++; j++; }
      else if (t[i + 1][j] >= t[i][j + 1]) del += x[i++];
      else ins += y[j++];
    }
    while (i < n) del += x[i++];
    while (j < m) ins += y[j++];
    flush();
    return out;
  }
  const newId = () => Math.random().toString(16).slice(2, 14) + Date.now().toString(16);
  const isTyping = (t) => !!(t && t.closest && (t.isContentEditable || t.closest('textarea, input, select, [contenteditable="true"]')));
  // Per-viewer conveniences only (open groups, the selected item).
  const local = {
    get(k, d) { try { const v = JSON.parse(localStorage.getItem('annotate:' + location.pathname + ':' + k) || 'null'); return v == null ? d : v; } catch { return d; } },
    set(k, v) { try { localStorage.setItem('annotate:' + location.pathname + ':' + k, JSON.stringify(v)); } catch {} },
    // One entry of a stored map (`mem` is this tab's copy; undefined drops
    // it). v9o: two tabs on one page share the key, so a write changes only
    // its own entry in what is stored and never erases the other tab's.
    entry(k, mem, id, v) {
      if (v === undefined) delete mem[id]; else mem[id] = v;
      const all = local.get(k, {});
      if (v === undefined) delete all[id]; else all[id] = v;
      local.set(k, all);
    },
  };
  async function api(path, body) {
    const r = await fetch(path, body === undefined ? { cache: 'no-store' }
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
    return data;
  }

  window.AAUI = { esc, fmtTs, ico, section, wireSections, diffWords, newId, isTyping, local, api };
})();

// ── The page core: tabs, providers, counts, router ──────────────────────
(function () {
  'use strict';
  const UI = window.AAUI;
  const DOCS = () => window.AnnotateDocs;
  const ALL_TABS = [
    { id: 'review', label: 'Review', kind: 'doc', title: 'Decisions and status: the document with its feedback rail' },
    { id: 'library', label: 'Library', sub: 'Copy and policies', title: 'Copy and policies: edit each item, comment on it, see its history' },
    { id: 'findings', label: 'Findings', sub: 'Audits and recommendations', title: 'Audit findings and recommendations, kept until each one is done' },
    { id: 'plans', label: 'Plans', kind: 'doc', title: 'Plans and research: every revision, with inline comments' },
  ];
  // A tab exists when the project has that kind of content (Review always).
  function tabs() {
    const cats = DOCS() && DOCS().categories();
    if (!cats) return ALL_TABS.filter(t => t.id === 'review');
    const on = new Set(cats.categories.filter(c => c.available).map(c => c.id));
    return ALL_TABS.filter(t => t.id === 'review' || on.has(t.id));
  }
  const tab = (id) => tabs().find(t => t.id === id);
  const isDoc = (id) => !!(ALL_TABS.find(t => t.id === id) || {}).kind;

  // ── Providers ──────────────────────────────────────────────────────────
  // Library and Findings register pending() → send lines, show(params),
  // hide(), history(el), shortcut(e). Review and Plans are the shell's.
  const providers = {};
  function provider(id, p) { providers[id] = p; changed(); }

  // The one count model: the server's counts per tab (needs you, waiting,
  // unread); what each tab would send is counted here, drafts included.
  const ZERO = { needs: 0, unread: 0, pending: 0, waiting: 0 };
  function sendCount(id) {
    const d = DOCS();
    try {
      if (isDoc(id)) return d && d.docs.includes(id) ? d.sendables(id).total : 0;
      const p = providers[id];
      return p && p.pending ? p.pending().length : 0;
    } catch (e) { console.warn('[annotate] send count', id, e); return 0; }
  }
  function counts() {
    const cats = DOCS() && DOCS().categories();
    const out = {};
    ALL_TABS.forEach(t => {
      const c = cats && cats.categories.find(x => x.id === t.id);
      let k = c ? c.counts : null;
      // UI-26 (final/): a document shown at an older version or revision
      // counts that version's cards, as its rail does.
      const d = DOCS();
      if (k && isDoc(t.id) && d && d.docs.includes(t.id) && d.olderShown && d.olderShown(t.id)) {
        const own = d.counts(t.id);
        k = Object.assign({}, k, { needs_you: own.needs, unread: own.unread, waiting: own.waiting });
      }
      out[t.id] = Object.assign({}, ZERO, k ? { needs: k.needs_you, unread: k.unread, waiting: k.waiting } : {},
        { pending: k ? sendCount(t.id) : 0, known: !!k });
    });
    return out;
  }

  // One change notification for the whole page; renders once per frame.
  const listeners = [];
  let scheduled = false;
  function changed() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      const k = counts();
      listeners.forEach(fn => { try { fn(k); } catch (e) { console.error(e); } });
    });
  }
  function onChange(fn) { listeners.push(fn); }

  // ── Router ─────────────────────────────────────────────────────────────
  let view = null;
  let projectTitle = '';
  const versions = {}; // the version on screen per document, this visit
  const params = () => new URLSearchParams(location.hash.replace(/^#/, ''));
  function go(p, opts) {
    const q = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => { if (v != null && v !== '') q.set(k, v); });
    const h = '#' + q.toString();
    if (opts && opts.replace) { history.replaceState(null, '', h); route(); }
    else if (location.hash === h) route();
    else location.hash = h;
  }
  // The shell reports a version switch; it becomes part of the URL.
  function noteVersion(doc, v) {
    versions[doc] = v;
    const p = params();
    if ((p.get('view') || view) === doc) { p.set('view', doc); p.set('v', v); history.replaceState(null, '', '#' + p.toString()); }
  }
  function versionFor(doc) {
    const p = params();
    if ((p.get('view') || UI.local.get('view', 'review')) === doc && p.get('v')) return p.get('v');
    return null;
  }
  // The content title row: "Review · Version v75", "Plans · Version v6".
  function docTitle(doc, text) {
    if (doc !== view) return;
    const sub = document.getElementById('view-hd-sub-doc');
    if (sub) sub.textContent = plansIndex ? '' : text;
    renderPlanPicker();
  }
  // Plans sections in the server's order (Chang, 2026-10-25): what he asked to
  // track, approved plans, then agent reference. Hidden plans stay out unless
  // one is open (by link).
  const PLAN_SECTIONS = [['tracking', 'Tracking'], ['approved', 'Approved plans'], ['reference', 'Agent reference'], ['hidden', 'Hidden'], ['archive', 'Archive pages']];
  // Plans opens on the topic index; the dropdown stays a shortcut to any plan.
  let plansIndex = false;
  function renderPlanPicker() {
    const pick = document.getElementById('view-hd-plan');
    const cur = DOCS() ? DOCS().planId() : null;
    // Hidden plans and archive pages only appear while their document is open.
    const plans = (DOCS() ? DOCS().plans() : []).filter(p => (p.section !== 'hidden' && !DOCS().isArchivePlan(p)) || (p.id === cur && !plansIndex));
    document.getElementById('view-hd-index').hidden = view !== 'plans' || plansIndex;
    pick.hidden = view !== 'plans' || plans.length < 2;
    if (pick.hidden) return;
    pick.innerHTML = (plansIndex ? '<option value="" selected disabled>Go to a plan…</option>' : '') + PLAN_SECTIONS.map(([key, label]) => {
      const items = plans.filter(p => p.section === key);
      return items.length ? `<optgroup label="${label}">` + items.map(p => `<option value="${UI.esc(p.id)}"${p.id === cur && !plansIndex ? ' selected' : ''}>${UI.esc(p.title || p.id)}</option>`).join('') + '</optgroup>' : '';
    }).join('');
  }
  function setTitle(title) {
    projectTitle = title || projectTitle;
    const t = tab(view);
    document.title = (projectTitle || 'annotate') + (t ? ' · ' + t.label : '');
  }
  function showPane(id) {
    document.getElementById('frame-area').hidden = !isDoc(id);
    ['library', 'findings'].forEach(v => { const el = document.getElementById('view-' + v); if (el) el.hidden = v !== id; });
    document.body.dataset.view = id;
  }
  let routing = Promise.resolve();
  function route() {
    routing = routing.then(doRoute, doRoute);
    return routing;
  }
  async function doRoute() {
    const p = params();
    if (p.get('theme') === 'light' || p.get('theme') === 'dark') document.dispatchEvent(new CustomEvent('annotate:set-theme', { detail: p.get('theme') }));
    // k5y: the old Linked pages tab is the rail's Documents tab on Review.
    const linked = p.get('view') === 'linked';
    if (linked) { p.set('view', 'review'); p.set('tab', 'documents'); history.replaceState(null, '', '#' + p.toString()); }
    let next = p.get('view') || UI.local.get('view', 'review');
    if (!tab(next)) next = 'review';
    // UI-28: a tab this page does not have reads as Review in the address too.
    if (p.get('view') && p.get('view') !== next && DOCS().categories()) { p.set('view', next); history.replaceState(null, '', '#' + p.toString()); }
    if (next === 'plans' && p.get('plan') && p.get('plan') !== DOCS().planId()) {
      await DOCS().selectPlan(p.get('plan'));
      return;
    }
    const prev = view;
    view = next;
    UI.local.set('view', next);
    if (prev && prev !== next && providers[prev] && providers[prev].hide) providers[prev].hide();
    // A new tab starts without the previous tab's Send summary open.
    if (prev && prev !== next && p.get('send') !== '1' && AA.send.isOpen()) AA.send.close();
    // Compact: a new tab starts with its content, not with the rail's overlay.
    if (prev && prev !== next && DOCS().isMobileLayout()) DOCS().setMobileSheetOpen(false);
    showPane(next);
    AA.rail.setView(next);
    setTitle();
    if (isDoc(next)) {
      document.getElementById('view-hd-name').textContent = tab(next).label;
      plansIndex = next === 'plans' && !p.get('plan');
      document.getElementById('frame-area').classList.toggle('is-plans-index', plansIndex);
      AA.plansIndex.show(plansIndex);
      renderPlanPicker();
      await DOCS().activate(next, p.get('v') || versions[next] || null, !!prev);
      if (view !== next) return;
    } else {
      DOCS().park();
      const pr = providers[next];
      if (pr && pr.show) await pr.show(p);
    }
    if (p.get('send') === '1') AA.send.open();
    if (p.get('sumedit') && isDoc(next)) { DOCS().sumEdit(p.get('sumedit')); AA.send.render(); }
    if (p.get('history')) AA.rail.setFilter(p.get('history'));
    if (p.get('tab') && isDoc(next)) AA.rail.setTab(p.get('tab'));
    if (linked) AA.rail.reveal('documents');
    AA.header.openMenu(p.get('cats') === 'open');
    changed();
    document.body.dataset.ready = '1';
  }

  // A/F and the number keys on Library and Findings (the shell forwards).
  function shortcut(e) {
    const pr = providers[view];
    if (pr && pr.shortcut) pr.shortcut(e);
  }

  window.AA = {
    ALL_TABS, get TABS() { return tabs(); }, tab, isDoc, provider, providers, counts, changed, onChange,
    go, route, params, noteVersion, versionFor, docTitle, setTitle, shortcut,
    get view() { return view; },
    esc: UI.esc,
    // Filled below by the header, the rail and the Send.
    header: null, rail: null, send: null,
  };

  async function start() {
    // From the index a pick always opens the plan, even the one last shown.
    document.getElementById('view-hd-plan').addEventListener('change', (e) => go({ view: 'plans', plan: e.target.value }));
    window.addEventListener('hashchange', () => {
      if (new URLSearchParams(location.hash.slice(1)).has('review')) return; // the shell reloads for a review link
      route();
    });
    document.addEventListener('annotate:store', changed);
    await DOCS().loaded;
    route();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

// ── The header's tabs ───────────────────────────────────────────────────
// The project name sits in a fixed-width block (Chang: tabs must start at
// the same place on every tab), then the tabs, each with its red "needs
// you" count, then the project's board with its ready count (decision #20),
// which opens in a new tab. On a phone the tabs become one menu with a
// sentence per tab.
(function () {
  'use strict';
  const AA = window.AA, esc = AA.esc;
  const ICON_DOWN = '<svg class="i" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m6 9 6 6 6-6"/></svg>';
  const nav = document.getElementById('aa-tabs');
  const menu = document.getElementById('aa-tabs-menu');

  function sentence(k) {
    if (!k.known) return { text: 'Loading…' };
    const parts = [];
    let needs = false;
    if (k.needs) { parts.push(k.needs + (k.needs === 1 ? ' needs you' : ' need you')); needs = true; }
    else if (k.pending) parts.push(k.pending + ' ready to send');
    else if (k.waiting) parts.push(k.waiting + ' waiting on agent');
    else parts.push('Nothing needs you');
    if (k.unread) parts.push(k.unread + ' unread');
    return { text: parts.join(' · '), needs };
  }
  const href = (id) => '#view=' + id;
  const DOCS = () => window.AnnotateDocs;
  const board = () => (DOCS() && DOCS().board) ? DOCS().board() : null;
  const ICON_EXT = '<svg class="i" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M7 17 17 7"/><path d="M7 7h10v10"/></svg>';
  function boardHtml(b, inMenu) {
    if (!b) return '';
    const ready = typeof b.ready === 'number' ? b.ready + ' ready' : '';
    const title = `Open the ${b.project} board in a new tab` + (ready ? ' · ' + ready : '');
    if (inMenu) return `<a role="listitem" href="${esc(b.url)}" target="_blank" rel="noopener noreferrer" class="aa-board-link"><span class="aa-tab-name">${esc(b.label)} ${ICON_EXT}</span><span class="aa-tab-state">${ready ? esc(ready) + ' · ' : ''}opens the board</span></a>`;
    // #109: "Beads 5 ↗", the count before the arrow; the summary shows on hover, focus or a tap.
    const sum = summary(b);
    return `<a class="tab aa-board-link" href="${esc(b.url)}" target="_blank" rel="noopener noreferrer"${sum ? ' aria-describedby="aa-board-sum"' : ` title="${esc(title)}"`}>${esc(b.label)}${typeof b.ready === 'number' ? ` <span class="aa-board-count">${b.ready}</span>` : ''}${ICON_EXT}</a>`;
  }
  const SUMMARY = [['backlog', 'Backlog'], ['ready', 'Ready'], ['in_progress', 'In progress'], ['blocked', 'Blocked']];
  function summary(b) {
    const c = b && b.counts;
    return c ? SUMMARY.filter(([key]) => typeof c[key] === 'number').map(([key, word]) => [word, c[key]]) : null;
  }
  // The summary sits outside the tabs (they re-render on every change).
  const sumEl = document.getElementById('aa-board-sum');
  let lastPointer = 'mouse';
  function showSummary(link) {
    const rows = summary(board());
    if (!link || !rows) return hideSummary();
    sumEl.innerHTML = rows.map(([word, n]) => `<div class="aa-board-sum-row"><span>${esc(word)}</span><b>${n}</b></div>`).join('');
    sumEl.hidden = false;
    // A tap in the document lands in its frame, not here.
    document.getElementById('content-frame')?.contentDocument?.addEventListener('pointerdown', hideSummary, { once: true });
    const r = link.getBoundingClientRect(), w = sumEl.offsetWidth;
    sumEl.style.top = Math.round(r.bottom + 4) + 'px';
    sumEl.style.left = Math.round(Math.max(8, Math.min(r.left, window.innerWidth - w - 8))) + 'px';
  }
  function hideSummary() { sumEl.hidden = true; }
  const boardLinkOf = (el) => el && el.closest && el.closest('#aa-tabs a.aa-board-link');
  nav.addEventListener('pointerdown', (e) => { lastPointer = e.pointerType; });
  // Hover is the mouse's only (an iPad tap must not leave it open).
  nav.addEventListener('pointerover', (e) => { if (e.pointerType === 'mouse' && boardLinkOf(e.target)) showSummary(boardLinkOf(e.target)); });
  nav.addEventListener('pointerout', (e) => { if (e.pointerType === 'mouse' && boardLinkOf(e.target) && !boardLinkOf(e.relatedTarget)) hideSummary(); });
  nav.addEventListener('focusin', (e) => { if (boardLinkOf(e.target) && e.target.matches(':focus-visible')) showSummary(e.target); });
  nav.addEventListener('focusout', (e) => { if (boardLinkOf(e.target)) hideSummary(); });
  // Chang #148: on the iPad a tap on the count shows the same tooltip (a tap
  // elsewhere closes it); the name and the arrow still open the board.
  const countOf = (el) => el && el.closest && el.closest('#aa-tabs a.aa-board-link .aa-board-count');
  nav.addEventListener('click', (e) => {
    if (!countOf(e.target) || lastPointer === 'mouse' || !summary(board())) return;
    e.preventDefault();
    if (sumEl.hidden) showSummary(boardLinkOf(e.target)); else hideSummary();
  });
  document.addEventListener('pointerdown', (e) => { if (!sumEl.hidden && e.pointerType !== 'mouse' && !countOf(e.target)) hideSummary(); });

  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hideSummary(); });

  // w6e.15: the tabs never squeeze or overlap the tools on the right. The send
  // note gives way first (ellipsis, down to NOTE_MIN); past that the tabs fold
  // into the tab menu. Measured unfolded each time, so they return when room does.
  const hdr = nav.closest('.hdr');
  const note = document.getElementById('send-note');
  const NOTE_MIN = 120;
  function fit() {
    hdr.classList.remove('tabs-fold');
    // The durable receipt wraps rather than ellipsizes, so squeezing shows as height.
    const n = note.getBoundingClientRect(), h = hdr.getBoundingClientRect();
    const squeezed = (note.scrollWidth > note.clientWidth && note.clientWidth < NOTE_MIN) ||
      (n.height > 0 && (n.top < h.top || n.bottom > h.bottom));
    if (hdr.scrollWidth > hdr.clientWidth || squeezed) hdr.classList.add('tabs-fold');
  }
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(fit);
    [hdr, nav, ...hdr.querySelector('.hdr-right').children].forEach(el => ro.observe(el));
  }

  // av1: Review's version sits in its tab ("Review v646"); the row above the
  // document that said "Review · Version v646" is gone. An older one says so.
  function version(id) {
    const d = DOCS();
    const v = id === 'review' && d && d.docs.includes(id) ? d.version(id) : null;
    return v ? { v, older: d.olderShown(id) } : null;
  }
  function versionHtml(id) {
    const x = version(id);
    return x ? ` <span class="aa-tab-ver${x.older ? ' is-older' : ''}">${esc(x.v)}${x.older ? ' · older' : ''}</span>` : '';
  }
  const versionWords = (id) => { const x = version(id); return x ? ' ' + x.v + (x.older ? ', an older version' : '') : ''; };
  // r20: Review carries one small New while a milestone has an update he has not opened (the mock's Running mark).
  const unread = (id) => (id === 'review' && AA.milestones ? AA.milestones.unread() : 0);
  const newWords = (n) => (n === 1 ? '1 new update' : n + ' new updates') + ' in Milestones';
  const newHtml = (id) => { const n = unread(id); return n ? ` <span class="aa-tab-new" title="${newWords(n)}" aria-hidden="true">New</span>` : ''; };
  function render(counts) {
    const cur = AA.view;
    const b = board();
    nav.innerHTML = '<div class="tabs tabs-border">' + AA.TABS.map(t => {
      const k = counts[t.id], s = sentence(k), n = unread(t.id);
      const badge = k.needs ? ` <span class="badge badge-error badge-xs" aria-hidden="true">${k.needs}</span>` : '';
      return `<a class="tab${t.id === cur ? ' tab-active' : ''}" href="${href(t.id)}" data-view="${t.id}"${t.id === cur ? ' aria-current="page"' : ''} title="${esc(t.title)} · ${esc(s.text)}${n ? ' · ' + newWords(n) : ''}" aria-label="${esc(t.label + versionWords(t.id) + ', ' + s.text + (n ? ', ' + newWords(n) : ''))}">${esc(t.label)}${versionHtml(t.id)}${badge}${newHtml(t.id)}</a>`;
    }).join('') + boardHtml(b, false) + '</div>';

    const curTab = AA.tab(cur);
    const curLabel = curTab ? curTab.label : '';
    const curNeeds = curTab ? counts[cur].needs : 0;
    const others = AA.TABS.filter(t => t.id !== cur).reduce((n, t) => n + counts[t.id].needs, 0);
    const open = menu.open;
    menu.hidden = AA.TABS.length < 2 && !b; // UI-28: one tab, no menu
    menu.innerHTML =`<summary aria-label="Tab: ${esc(curLabel)}${others ? ', ' + others + ' need you elsewhere' : ''}"><span class="aa-tabs-menu-label">${esc(curLabel)}${versionHtml(cur)}</span>${curNeeds ? ` <span class="badge badge-error badge-xs">${curNeeds}</span>` : ''}${ICON_DOWN}</summary>
      <div class="aa-tabs-list" role="list">${AA.TABS.map(t => {
        const s = sentence(counts[t.id]);
        const n = unread(t.id);
        return `<a role="listitem" href="${href(t.id)}" data-view="${t.id}"${t.id === cur ? ' aria-current="page"' : ''}><span class="aa-tab-name">${esc(t.label)}${newHtml(t.id)}</span><span class="aa-tab-state${s.needs ? ' is-needs' : ''}">${esc(s.text)}${n ? ' · ' + newWords(n) : ''}</span></a>`;
      }).join('')}${boardHtml(b, true)}</div>`;
    menu.open = open;
    fit();
  }
  function openMenu(on) { menu.open = !!on; }
  menu.addEventListener('click', (e) => { if (e.target.closest('a[href]')) menu.open = false; });
  document.addEventListener('click', (e) => { if (menu.open && !menu.contains(e.target)) menu.open = false; });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); } });

  AA.onChange(render);
  AA.header = { render: () => render(AA.counts()), openMenu, sentence };
})();

// ── The one feedback rail ───────────────────────────────────────────────
// One rail for the whole page, with the accepted tabs Feedback · Documents ·
// History. Feedback shows the tab on screen: the shell's cards for Review
// and Plans, the selected item's feedback in Library, the findings in
// Findings. History is one list for the project; each part carries its
// tab's tag, and it shows the tab on screen unless "All tabs" is chosen.
// Each tab's own history sits at the top (collapsible, open by default);
// a document's versions each open to what was sent and done on them.
(function () {
  'use strict';
  const AA = window.AA, UI = window.AAUI, esc = UI.esc;
  const $ = (s) => document.querySelector(s);
  const FEEDBACK_PANE = { review: 'drawer-body', plans: 'drawer-body', library: 'rail-library', findings: 'rail-findings' };
  const ALL_PANES = ['drawer-body', 'rail-library', 'rail-findings', 'documents-body', 'history-body'];
  let railTab = 'feedback';
  let view = 'review';
  let filter = null; // null = the tab on screen; 'all' = every tab
  let sentSig = ''; // the rounds History last drew

  function setTab(t) {
    if (!['feedback', 'documents', 'history'].includes(t)) t = 'feedback';
    if (t === 'documents' && ($('#tab-documents').hidden || !AA.isDoc(view))) t = 'feedback';
    railTab = t;
    document.querySelectorAll('#drawer-tabs [role="tab"]').forEach(el => {
      const on = el.dataset.tab === t;
      el.classList.toggle('tab-active', on);
      el.setAttribute('aria-selected', on ? 'true' : 'false');
      el.tabIndex = on ? 0 : -1;
    });
    const pane = t === 'feedback' ? FEEDBACK_PANE[view] : t === 'documents' ? 'documents-body' : 'history-body';
    ALL_PANES.forEach(id => { const el = document.getElementById(id); if (el) el.hidden = id !== pane; });
    $('#tab-feedback').setAttribute('aria-controls', FEEDBACK_PANE[view]);
    document.dispatchEvent(new CustomEvent('annotate:rail-tab', { detail: t }));
    if (t === 'history') renderHistory();
  }
  function setView(v) {
    view = v;
    filter = null;
    // The Documents tab belongs to a document (its links module).
    if (!AA.isDoc(v)) $('#tab-documents').hidden = true;
    setTab(railTab);
    badges(AA.counts());
  }
  function setFilter(f) { filter = f === 'all' ? 'all' : null; renderHistory(); }

  // Feedback tab badge for the tab on screen (the shell keeps it for Review
  // and Plans as it always did); the rail's edge strip mirrors it.
  function badges(counts) {
    if (AA.isDoc(view)) return;
    const k = counts[view] || { needs: 0, unread: 0 };
    const tb = $('#tab-feedback-n');
    tb.textContent = String(k.needs); tb.hidden = !k.needs;
  }

  // ── History ────────────────────────────────────────────────────────────
  function shownTabs() {
    if (filter === 'all') return AA.TABS.map(t => t.id);
    return AA.tab(view) ? [view] : [];
  }
  function renderHistory() {
    const body = $('#history-body');
    if (!body) return;
    const cur = AA.tab(view);
    const f = $('#hist-filter');
    const on = (yes) => yes ? ' btn-soft btn-primary' : ' btn-ghost';
    f.hidden = AA.TABS.length < 2; // UI-28: one tab, nothing to filter
    f.innerHTML =`<div class="join">${cur ? `<button type="button" class="btn btn-xs join-item${on(filter !== 'all')}" data-hist-filter="tab" aria-pressed="${filter !== 'all'}">${esc(cur.label)}</button>` : ''}<button type="button" class="btn btn-xs join-item${on(filter === 'all' || !cur)}" data-hist-filter="all" aria-pressed="${filter === 'all' || !cur}">All tabs</button></div>`;
    f.querySelectorAll('[data-hist-filter]').forEach(b => b.addEventListener('click', () => setFilter(b.dataset.histFilter)));
    const shown = cur ? shownTabs() : AA.TABS.map(t => t.id);
    const docs = window.AnnotateDocs ? window.AnnotateDocs.docs : [];
    body.querySelectorAll('.hist-cat').forEach(sec => {
      // Library and Findings lines go out with the page: shown alone, they
      // sit under the Review version they were sent on.
      const sentOnly = sec.dataset.cat === 'review' && !shown.includes('review') && shown.some(t => !AA.isDoc(t));
      const on = (shown.includes(sec.dataset.cat) || sentOnly) && (!AA.isDoc(sec.dataset.cat) || docs.includes(sec.dataset.cat));
      sec.hidden = !on;
      if (!on) return;
      const p = AA.providers[sec.dataset.cat];
      if (AA.isDoc(sec.dataset.cat)) {
        const rows = window.AnnotateDocs.renderHistoryInto(sec.dataset.cat, shown);
        if (sentOnly && !rows) { sec.hidden = true; return; }
        // "All tabs": another document's versions show its latest five.
        clip(sec.querySelector('.vrail-body'), sec.dataset.cat !== view);
      } else if (p && p.history) p.history(sec.querySelector('.hist-cat-body'));
    });
    sentSig = JSON.stringify(AA.send ? AA.send.receipts() : []);
    const withdrawn = window.AnnotateDocs ? window.AnnotateDocs.withdrawnQuestions().filter(c => shown.includes(c.cat)) : [];
    $('#hist-withdrawn').hidden = !withdrawn.length;
    $('#hist-withdrawn-body').innerHTML = withdrawn.map(c => `<p>${esc(c.number ? '#' + c.number + ' · ' : '')}${esc(c.prompt)} (${esc(c.version)})<br>Withdrawn: ${esc(c.reason)}</p>`).join('');
  }
  const unclipped = new Set();
  function clip(list, on) {
    if (!list) return;
    const cat = list.id.replace('vrail-body-', '');
    const rows = list.querySelectorAll('.vrow').length;
    const clipped = on && rows > 5 && !unclipped.has(cat);
    list.classList.toggle('is-clipped', clipped);
    let more = list.parentNode.querySelector('.hist-more');
    if (!clipped) { if (more) more.remove(); return; }
    if (!more) {
      more = document.createElement('button');
      more.type = 'button';
      more.className = 'btn btn-ghost btn-xs hist-more';
      more.addEventListener('click', () => { unclipped.add(cat); clip(list, false); });
      list.after(more);
    }
    more.textContent = 'All ' + rows + ' versions';
  }
  function tagHtml(cat) {
    const t = AA.ALL_TABS.find(x => x.id === cat);
    return `<span class="badge badge-xs badge-ghost hist-tag">${esc(t ? t.label : cat)}</span>`;
  }

  // Rail tab clicks and arrow keys (E2 order: Feedback first, History last).
  document.querySelectorAll('#drawer-tabs [role="tab"]').forEach(t => t.addEventListener('click', () => setTab(t.dataset.tab)));
  $('#drawer-tabs').addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const tabs = Array.from(document.querySelectorAll('#drawer-tabs [role="tab"]')).filter(t => !t.hidden);
    const i = tabs.findIndex(t => t.dataset.tab === railTab);
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
    setTab(next.dataset.tab);
    next.focus();
  });
  // A new or recorded Send redraws History (its rounds sit under versions).
  AA.onChange((k) => { badges(k); if (railTab === 'history' && JSON.stringify(AA.send ? AA.send.receipts() : []) !== sentSig) renderHistory(); });

  AA.rail = {
    setTab, setView, setFilter, renderHistory, tagHtml,
    get tab() { return railTab; },
    // Open the rail on a tab, Feedback by default (compact: the overlay).
    reveal(t = 'feedback') {
      setTab(t);
      window.AnnotateDocs.setDrawerCollapsed(false);
      if (window.AnnotateDocs.isMobileLayout()) window.AnnotateDocs.setMobileSheetOpen(true);
    },
  };
})();

// ── The one Send ────────────────────────────────────────────────────────
// One Send for the project. Its count, the phone Send bar and the summary
// cover every tab; the summary groups what goes out by tab (Review ·
// Library · Findings · Plans). One Send sends the page in one round:
// every document's typed answers and general feedback, then one round of
// verdicts, reopens and Library edits, then one push of new comments.
(function () {
  'use strict';
  const AA = window.AA, UI = window.AAUI, esc = UI.esc;
  const $ = (s) => document.querySelector(s);
  let open = false;
  let sending = false;
  let note = null; // {text, cls, until}: a passing line (e.g. after Discard)
  let noteTimer = null;
  let lastSend = null; // this visit's last Send: {ts, result, items}

  // The rounds the server recorded (each Send's summary lines, by
  // send_id). This visit's last Send keeps its exact result line.
  function receipts() {
    const server = window.AnnotateDocs ? window.AnnotateDocs.sentRounds() : [];
    if (!lastSend) return server;
    const i = lastSend.send_id ? server.findIndex(r => r.send_id === lastSend.send_id) : -1;
    if (i !== -1) return server.map((r, j) => j === i ? Object.assign({}, r, { result: lastSend.result }) : r);
    return [lastSend].concat(server);
  }
  function delivery(receipts) {
    if (!lastSend?.delivery_id || !receipts.some(r => r.id === lastSend.delivery_id && r.delivered)) return;
    const result = '✅ Sent to session (' + lastSend.items.length + ')';
    if (lastSend.result === result) return;
    if (note?.text === lastSend.result) { note.text = result; note.cls = 'is-success'; }
    lastSend.result = result;
    refresh();
  }
  // What each tab would send now.
  function plan() {
    const out = [];
    let total = 0;
    const k = AA.counts();
    AA.TABS.forEach(t => {
      const n = k[t.id].pending;
      out.push({ id: t.id, label: t.label, n });
      total += n;
    });
    return { tabs: out, total };
  }

  // ── Header Send, progress and the phone Send bar ───────────────────────
  function refresh(counts) {
    const p = plan();
    const btn = $('#send-btn');
    $('#send-count').textContent = String(p.total);
    btn.disabled = p.total === 0 || sending;
    btn.title = p.total === 0 ? 'Nothing to send yet' : 'Send ' + p.total + ' item' + (p.total === 1 ? '' : 's') + ' to the agent (⌘↵)';
    // B1: "x of n decided" belongs to the document on screen.
    const docs = window.AnnotateDocs;
    const doc = AA.isDoc(AA.view) && docs && docs.docs.includes(AA.view) ? AA.view : null;
    const s = doc ? docs.roundStats(doc) : null;
    const prog = $('#hdr-progress');
    prog.hidden = !s || s.total === 0;
    if (s && s.total) {
      const bar = $('#hdr-progress-bar');
      bar.max = Math.max(1, s.total);
      bar.value = s.decided;
      $('#hdr-progress-txt').textContent = s.decided + ' of ' + s.total + ' decided';
    }
    const live = note && Date.now() < note.until;
    const last = receipts()[0];
    const n = $('#send-note');
    // av1: where that Send got to replaces "Sent", when the server's latest delivery is this Send.
    const dn = last && docs && docs.deliveryNote();
    const lastWords = dn && (last.delivery_ids || [last.delivery_id]).includes(dn.id) ? dn.text + ' (' + last.items.length + ')' : last && last.result;
    n.title = live || !lastWords || lastWords === (last && last.result) ? '' : dn.title;
    if (live) { n.textContent = note.text; n.className = 'send-note' + (note.cls ? ' ' + note.cls : ''); }
    else if (last) { n.textContent = lastWords + ' · ' + UI.fmtTs(last.ts); n.className = 'send-note unified-durable-receipt'; }
    else { n.textContent = ''; n.className = 'send-note'; }
    // D2: the phone bar, on every tab.
    const mobile = docs && docs.isMobileLayout();
    const bar = $('#round-bar');
    const show = !!mobile;
    bar.classList.toggle('is-on', show);
    bar.style.display = show ? '' : 'none';
    document.body.classList.toggle('has-round-bar', show);
    $('#round-bar-main').textContent = s && s.total ? (s.decided + ' of ' + s.total + ' decided') : (p.total ? p.total + ' to send' : 'Nothing to send yet');
    $('#round-pending-n').textContent = String(p.total);
    const fb = $('#round-finish-btn');
    fb.disabled = p.total === 0 || sending;
    fb.title = btn.title;
    const k = counts || AA.counts();
    const elsewhere = AA.TABS.filter(t => t.id !== AA.view && k[t.id].needs).map(t => t.label + ' ' + k[t.id].needs);
    const sub = $('#round-bar-sub');
    sub.textContent = live ? note.text : elsewhere.length ? 'Needs you: ' + elsewhere.join(' · ') : (lastWords || '');
    sub.className = 'round-bar-sub' + (live && note.cls ? ' ' + note.cls : '');
    if (open && !sending) syncCounts();
  }
  function setNote(text, cls, ms) {
    note = { text, cls: cls || '', until: Date.now() + (ms || 6000) };
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => { note = null; refresh(); }, (ms || 6000) + 50);
    refresh();
  }

  // ── The summary ────────────────────────────────────────────────────────
  function render() {
    if (!open) return;
    const p = plan();
    const docs = window.AnnotateDocs;
    const list = $('#sum-list');
    const scroll = list.scrollTop;
    $('#sum-gf-host').innerHTML = '';
    list.innerHTML = p.tabs.map(t => `<section class="sum-tab${t.n ? '' : ' is-empty'}" data-sum-tab="${t.id}">
      <div class="sp-sum-cat">${esc(t.label)} <span class="badge badge-sm badge-ghost">${t.n}</span>${t.id !== AA.view ? `<a href="#view=${t.id}" data-sum-open="${t.id}">Open ${esc(t.label)}</a>` : ''}</div>
      <div class="sp-sum-note" data-sum-sub="${t.id}"></div>
      <div class="sum-tab-body" id="sum-body-${t.id}"></div></section>`).join('');
    const phrases = [];
    p.tabs.forEach(t => {
      const body = document.getElementById('sum-body-' + t.id);
      const sub = list.querySelector(`[data-sum-sub="${t.id}"]`);
      if (AA.isDoc(t.id) && !t.n && t.id !== AA.view) {
        // A document not on screen with nothing to send: one line.
        sub.textContent = 'Nothing to send yet.';
      } else if (AA.isDoc(t.id)) {
        if (!docs.docs.includes(t.id)) { sub.textContent = 'Nothing to send yet.'; return; }
        docs.renderSummaryInto(t.id, body);
        // The tab's phrase goes into the dialog's one line.
        const phrase = docs.sentence(t.id);
        if (phrase) phrases.push([t.label, phrase]);
        else sub.textContent = 'Nothing to send yet.';
        // The unanswered line sits just above 'Not in this Send', which lists them.
        const w = docs.warning(t.id);
        if (w) {
          const el = document.createElement('div');
          el.className = 'sum-warn';
          el.textContent = w;
          body.insertBefore(el, body.querySelector('.sum-rest-hdr'));
        }
      } else {
        const pr = AA.providers[t.id];
        const items = pr && pr.pending ? pr.pending() : [];
        sub.textContent = items.length ? '' : 'Nothing to send yet.';
        if (items.length) phrases.push([t.label, items.length + (items.length === 1 ? ' change' : ' changes')]);
        body.innerHTML = items.map(it => `<div class="sum-row rl-row"><div class="rl-k"><span class="rl-num"></span><span class="rl-q">${esc(it.label)}</span></div><div class="rl-a"><p class="rl-note">${esc(it.answer || '')}</p></div></div>`).join('');
      }
      if (!sub.textContent) sub.hidden = true;
    });
    list.querySelectorAll('[data-sum-open]').forEach(a => a.addEventListener('click', () => close()));
    $('#round-confirm-sub').textContent = phrases.length
      ? 'Going to the agent: ' + (phrases.length === 1 ? phrases[0][1] : phrases.map(([l, s]) => l + ', ' + s).join('; ')) + '.'
      : 'Nothing to send yet.';
    list.scrollTop = scroll;
    syncCounts();
  }
  function syncCounts() {
    const p = plan();
    $('#round-submit-btn').disabled = p.total === 0 || sending;
    $('#sum-send-n').textContent = String(p.total);
    p.tabs.forEach(t => { const b = document.querySelector(`[data-sum-tab="${t.id}"] .sp-sum-cat .badge`); if (b) b.textContent = String(t.n); });
    const pending = window.AnnotateDocs ? window.AnnotateDocs.pageRoundPending() : 0;
    $('#round-discard-btn').disabled = pending === 0 || sending;
  }
  function openSummary() {
    if (open) { render(); return; }
    open = true;
    ['round-submit-btn', 'round-cancel-btn'].forEach(id => { document.getElementById(id).disabled = false; });
    render();
    document.body.classList.add('has-summary');
    $('#round-confirm-backdrop').classList.add('vis');
    const b = $('#round-submit-btn');
    if (!b.disabled) b.focus(); else $('#round-cancel-btn').focus();
  }
  function close() {
    open = false;
    $('#round-confirm-backdrop').classList.remove('vis');
    document.body.classList.remove('has-summary');
    const p = AA.params();
    if (p.get('send') || p.get('sumedit')) { p.delete('send'); p.delete('sumedit'); history.replaceState(null, '', '#' + p.toString()); }
  }

  // ── Sending ────────────────────────────────────────────────────────────
  async function submit() {
    const p = plan();
    if (p.total === 0 || sending) return;
    sending = true;
    const btns = ['round-submit-btn', 'round-discard-btn', 'round-cancel-btn'].map(id => document.getElementById(id));
    btns.forEach(b => { b.disabled = true; });
    const submitBtn = btns[0];
    const submitHtml = submitBtn.innerHTML;
    submitBtn.textContent = 'Sending…';
    // The lines this Send carries, tagged with their tabs, for the receipt.
    const docs = window.AnnotateDocs;
    const items = [];
    p.tabs.forEach(t => {
      if (!t.n) return;
      const lines = AA.isDoc(t.id) ? docs.items(t.id) : (AA.providers[t.id] && AA.providers[t.id].pending ? AA.providers[t.id].pending() : []);
      // `kind` and `id` (UI-2) tell the shell which call carries a line.
      lines.forEach(it => items.push({ cat: t.id, label: it.label, answer: it.answer || '', kind: it.kind, id: it.id, doc: it.doc }));
    });
    const libraryPending = !!(AA.providers.library && AA.providers.library.roundPending && AA.providers.library.roundPending());
    let r = null;
    try { r = await docs.submitPage(libraryPending, items); } catch (e) { console.error('[annotate] send', e); }
    submitBtn.innerHTML = submitHtml;
    sending = false;
    if (r?.refreshRequired) {
      btns.forEach(b => { b.disabled = false; });
      const action = AA.view === 'review' ? 'Close this summary and use Refresh'
        : 'Use Open Review in this summary, then Refresh';
      $('#round-confirm-sub').textContent = 'Review has a newer version. ' + action + ' before sending.';
      return;
    }
    // UI-2: the receipt lists only what was sent; what failed stays pending.
    const sent = r ? (r.sent || []).map(it => ({ cat: it.cat, label: it.label, answer: it.answer || '', doc: it.doc })) : [];
    const failed = r ? (r.failed || []).length : items.length;
    if (!sent.length) {
      btns.forEach(b => { b.disabled = false; });
      if (r) { await docs.reload(r.readBack); AA.changed(); }
      $('#round-confirm-sub').textContent = 'Failed to submit — try again.';
      return;
    }
    const n = sent.length;
    const result = r.delivered ? '✅ Sent to session (' + n + ')' :
      'Waiting for the agent (' + n + ')';
    // The Review version on screen, as the round records it, so History
    // places this Send right before the server's record arrives.
    lastSend = { ts: new Date().toISOString(), version: docs.version('review') || '', result, items: sent, fresh: true, send_id: r.send_id, delivery_id: r.delivery_id };
    if (failed) {
      // A partial Send: the summary stays open on what is still pending.
      setNote(result, r.delivered ? 'is-success' : 'is-queued');
      await docs.reload(r.readBack);
      AA.TABS.forEach(t => { const pr = AA.providers[t.id]; if (pr && pr.afterSend) pr.afterSend(); });
      btns.forEach(b => { b.disabled = false; });
      render();
      $('#round-confirm-sub').textContent = 'Failed to send ' + failed + (failed === 1 ? ' item' : ' items') + ' — try again.';
      if (AA.rail.tab === 'history') AA.rail.renderHistory();
      AA.changed();
      return;
    }
    close();
    setNote(result, r.delivered ? 'is-success' : 'is-queued');
    await docs.reload(r.readBack);  // submitPage read the page back already
    AA.TABS.forEach(t => { const pr = AA.providers[t.id]; if (pr && pr.afterSend) pr.afterSend(); });
    if (AA.rail.tab === 'history') AA.rail.renderHistory();
    AA.changed();
  }
  // 2.20's Discard pending: the pending verdicts of the page.
  async function discard() {
    const docs = window.AnnotateDocs;
    if (!docs || sending) return;
    sending = true;
    const btns = ['round-submit-btn', 'round-discard-btn', 'round-cancel-btn'].map(id => document.getElementById(id));
    btns.forEach(b => { b.disabled = true; });
    const r = await docs.discardPage();
    sending = false;
    if (r == null) {
      btns.forEach(b => { b.disabled = false; });
      $('#round-confirm-sub').textContent = 'Failed to discard — try again.';
      return;
    }
    const n = r.count;
    close();
    setNote('Discarded ' + n + ' pending verdict' + (n === 1 ? '' : 's') + ' — nothing sent', '', 5000);
    await docs.reload(r.readBack);  // discardPage read the page back already
  }

  $('#send-btn').addEventListener('click', openSummary);
  $('#round-finish-btn').addEventListener('click', openSummary);
  $('#round-cancel-btn').addEventListener('click', close);
  $('#round-submit-btn').addEventListener('click', submit);
  $('#round-discard-btn').addEventListener('click', discard);
  $('#round-confirm-backdrop').addEventListener('click', (e) => { if (e.target === e.currentTarget) close(); });

  AA.onChange(refresh);
  AA.send = {
    open: openSummary, close, isOpen: () => open, submit, render, syncCounts, note: setNote, receipts, refresh, plan, delivery,
    justSent: () => !!(lastSend && lastSend.fresh),
  };
})();

// ── Plans index (cards #8 and #9, 2026-10-31) ───────────────────────────
// Plans opens on an index: Tracking pinned, Unsorted (what no rule files),
// then one collapsible section per topic: its plans (Approved or Reference),
// then its Decisions folded with a count. The server files every item by
// fixed keyword rules (plan_topics.py), never an agent; Move to… pins an item
// and teaches the rule. A section's rows are built only when it opens, so a
// project with hundreds of plans draws a short list of headers.
(function () {
  'use strict';
  const AA = window.AA, UI = window.AAUI, esc = UI.esc;
  const DOCS = () => window.AnnotateDocs;
  const $ = (s) => document.getElementById(s);
  const pane = $('plans-index'), body = $('pi-body'), note = $('pi-note'), search = $('pi-search');
  const UNSORTED = 'Unsorted';
  const open = UI.local.get('plans:open', {});
  let shown = false, query = '', drawn = '';

  // Hidden items and archive pages stay out of the index.
  const items = () => (DOCS() ? DOCS().plans() : []).filter(p => p.section !== 'hidden' && !DOCS().isArchivePlan(p));
  const topics = () => ((DOCS() && DOCS().categories()) || {}).plan_topics || [];
  const isDecision = (p) => !!p.managed;
  const match = (p) => !query || String(p.title || p.id).toLowerCase().includes(query);

  function row(p, movable) {
    const tag = isDecision(p) || p.section === 'tracking' ? '' :
      `<span class="badge badge-ghost badge-sm pi-tag">${p.section === 'approved' ? 'Approved' : 'Reference'}</span>`;
    const move = movable ? `<select class="select select-ghost select-xs pi-move" data-move="${esc(p.id)}" aria-label="Move ${esc(p.title || p.id)} to another topic"><option value="" selected disabled>Move to…</option>${
      topics().filter(t => t !== UNSORTED && t !== p.topic).map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('')}<option value="+new">New topic…</option></select>` : '';
    return `<li class="pi-row"><a class="pi-open" href="#view=plans&plan=${encodeURIComponent(p.id)}">${esc(p.title || p.id)}</a>${tag}${move}</li>`;
  }
  // A section: a disclosure button (APG) whose rows are built when it opens.
  function section(key, label, count, opts) {
    const on = !!query || (opts.pinned ? open[key] !== false : !!open[key]);
    const id = 'pi-sec-' + encodeURIComponent(key).replace(/%/g, '_');
    const tools = opts.tools && on && !query ? opts.tools : '';
    return `<section class="pi-sec${opts.cls ? ' ' + opts.cls : ''}" data-key="${esc(key)}"><div class="pi-hd"><button type="button" class="sec-hdr pi-toggle" aria-expanded="${on}" aria-controls="${id}">${UI.ico('chevDown')}<span class="pi-name">${esc(label)}</span><span class="badge badge-sm badge-ghost">${count}</span></button>${tools}</div><div class="pi-body" id="${id}"${on ? '' : ' hidden'}>${on ? opts.rows() : ''}</div></section>`;
  }
  function topicRows(name, list) {
    const plans = list.filter(p => !isDecision(p)), decisions = list.filter(isDecision);
    const dKey = 'd:' + name;
    const dOpen = !!query || !!open[dKey];
    let html = plans.length ? '<ul class="pi-list">' + plans.map(p => row(p, true)).join('') + '</ul>' : '';
    if (decisions.length) {
      html += `<button type="button" class="sec-hdr pi-toggle pi-sub" data-key="${esc(dKey)}" aria-expanded="${dOpen}">${UI.ico('chevDown')}<span>Decisions</span><span class="badge badge-sm badge-ghost">${decisions.length}</span></button>`;
      if (dOpen) html += '<ul class="pi-list">' + decisions.map(p => row(p, true)).join('') + '</ul>';
    }
    return html;
  }
  function render() {
    if (!shown) return;
    const all = items();
    const sig = JSON.stringify([query, open, topics(), all.map(p => [p.id, p.title, p.section, p.topic])]);
    if (sig === drawn) return;
    drawn = sig;
    const hits = all.filter(match);
    const by = {};
    hits.forEach(p => { if (p.section !== 'tracking') (by[p.topic || UNSORTED] = by[p.topic || UNSORTED] || []).push(p); });
    const tracking = hits.filter(p => p.section === 'tracking');
    let html = '';
    if (tracking.length) html += section('tracking', 'Tracking · kept current for you', tracking.length, { pinned: true, cls: 'pi-pin', rows: () => '<ul class="pi-list">' + tracking.map(p => row(p, false)).join('') + '</ul>' });
    const names = [UNSORTED, ...topics().filter(t => t !== UNSORTED)];
    names.forEach(name => {
      const list = by[name];
      if (!list) return;
      const tools = name === UNSORTED ? '' : `<select class="select select-ghost select-xs pi-topic" data-topic="${esc(name)}" aria-label="Rename or merge ${esc(name)}"><option value="" selected disabled>Topic…</option><option value="rename">Rename…</option>${
        topics().filter(t => t !== UNSORTED && t !== name).map(t => `<option value="merge:${esc(t)}">Merge into ${esc(t)}</option>`).join('')}</select>`;
      html += section(name, name, list.length, { pinned: name === UNSORTED, cls: name === UNSORTED ? 'pi-unsorted' : '', tools, rows: () => topicRows(name, list) });
    });
    body.innerHTML = html || `<p class="project-detail">${query ? 'Nothing matches “' + esc(search.value) + '”.' : 'No plans yet.'}</p>`;
  }

  async function post(change, done) {
    note.textContent = '';
    UI.local.set('plans:open', open);
    try {
      await UI.api('./api/plan-topics', change);
      note.textContent = done;
      await DOCS().reload();
    } catch (e) { note.textContent = 'Not saved: ' + e.message; }
  }
  body.addEventListener('click', (e) => {
    const b = e.target.closest('.pi-toggle');
    if (!b) return;
    const key = b.dataset.key || b.closest('.pi-sec').dataset.key;
    const pinned = key === 'tracking' || key === UNSORTED; // open until closed
    open[key] = b.getAttribute('aria-expanded') !== 'true' ? true : (pinned ? false : undefined);
    if (open[key] === undefined) delete open[key];
    UI.local.set('plans:open', open);
    render();
  });
  body.addEventListener('change', (e) => {
    const s = e.target;
    if (s.dataset.move) {
      const id = s.dataset.move, title = (items().find(p => p.id === s.dataset.move) || {}).title || id;
      let topic = s.value;
      const fresh = topic === '+new';
      if (fresh) topic = (prompt('Name the new topic') || '').trim();
      s.value = '';
      if (!topic) return;
      open[topic] = true;
      post({ move: id, topic, ...(fresh ? { new: true } : {}) }, `Moved “${title}” to ${topic}. Items like it will go there too.`);
    } else if (s.dataset.topic) {
      const from = s.dataset.topic, act = s.value;
      s.value = '';
      if (act === 'rename') {
        const to = (prompt('Rename the topic', from) || '').trim();
        if (to && to !== from) { open[to] = open[from]; post({ rename: from, to }, `Renamed ${from} to ${to}.`); }
      } else if (act.startsWith('merge:')) {
        const into = act.slice(6);
        open[into] = true;
        post({ merge: from, into }, `Merged ${from} into ${into}.`);
      }
    }
  });
  search.addEventListener('input', () => { query = search.value.trim().toLowerCase(); render(); });

  function show(on) {
    shown = on;
    pane.hidden = !on;
    if (!on) note.textContent = '';
    drawn = '';
    render();
  }
  AA.onChange(render);
  AA.plansIndex = { show, get shown() { return shown; } };
})();

// ── Milestones (r20, Chang's #184) ──────────────────────────────────────
// At most five tracked beads at the top of Review, above the document. A row:
// title and bead pill, progress counted from the bead's children on the board
// (one segment a task up to 12, one bar above), a target only when real, the
// agent's status word, the update while it is New, "No change in N weeks".
// Opened: done when, next, earlier updates, a burn-up (10+ tasks), the
// unfinished beads, the board, Stop. Done shows one line this visit, then
// History. A tracked bead whose parent epic is tracked sits in its group.
// The data rides on ./api/board (milestones.py); his marks (a card's ⋯),
// stops and opened rows go to ./api/milestones, and his marks and stops reach
// the agent as lines in General feedback, which Send carries.
(function () {
  'use strict';
  const AA = window.AA, UI = window.AAUI, esc = UI.esc;
  const D = () => window.AnnotateDocs;
  const el = document.getElementById('milestones');
  const hist = document.getElementById('hist-milestones');
  const ORDER = ['done', 'active', 'blocked', 'open', 'parked'];
  const NAME = { done: 'done', active: 'in progress', blocked: 'blocked', open: 'not started', parked: 'parked' };
  let data = null, ask = null, drawn = '';
  const open = new Set(), kept = new Map(); // kept: Done rows shown this visit
  const day = (s) => (/^\d{4}-\d{2}-\d{2}$/.test(s) ? new Date(s + 'T00:00') : new Date(s)).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  const url = (id) => D().issueUrl(id);
  const pill = (id) => url(id) ? `<a class="bpill" href="${esc(url(id))}" target="_blank" rel="noopener noreferrer" title="Open ${esc(id)} on the board">${esc(id)}</a>` : `<span class="bpill">${esc(id)}</span>`;
  const rows = () => (data ? data.rows : []), marks = () => (data ? data.marks : []);
  const MAX = () => (data && data.max) || 5;
  const markLine = (m) => `Track as a milestone: ${m.n ? '#' + m.n + ' ' : ''}${m.title}`;
  const stopLine = (r) => `Stop tracking: ${r.title} (${r.bead})`;

  function bar(p) {
    if (!p) return '<span class="msp"></span>';
    const c = p.counts, live = p.n - c.parked;
    const label = `${p.n} task${p.n === 1 ? '' : 's'}: ` + ORDER.filter(k => c[k]).map(k => c[k] + ' ' + NAME[k]).join(', ');
    const body = p.n <= 12
      ? '<span class="msb sgs">' + ORDER.map(k => `<i class="${k}"></i>`.repeat(c[k])).join('') + '</span>'
      : '<span class="msb">' + ORDER.filter(k => c[k]).map(k => `<i class="${k}" style="flex:${c[k]}"></i>`).join('') + '</span>';
    return `<span class="msp" title="${esc(label)}"><span class="sr-only">${esc(label)}</span>${body}<span class="msc" aria-hidden="true">${p.n === 1 ? '1 task' : c.done + '/' + live}</span></span>`;
  }
  function target(t) {
    if (!t) return '<span class="mdate"></span>';
    const left = (new Date(t + 'T00:00') - new Date(new Date().toDateString())) / 864e5;
    return `<span class="mdate${left < 0 ? ' late' : left <= 3 ? ' soon' : ''}" title="Target${left < 0 ? ', past' : ''}"><svg viewBox="0 0 10 10" aria-hidden="true"><path d="M5 1 9 5 5 9 1 5Z"/></svg>${esc(day(t))}</span>`;
  }
  function chart(b) {
    const W = 260, H = 64, top = Math.max(1, ...b.points.map(p => p[1]));
    const X = x => (4 + x * (W - 8)).toFixed(1), Y = y => (H - 4 - y / top * (H - 10)).toFixed(1);
    const line = i => b.points.map((p, j) => (j ? 'L' : 'M') + X(p[0]) + ',' + Y(p[i])).join('');
    return `<figure class="mschart"><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Tasks and done since ${esc(day(b.from))}">`
      + `<path d="${line(2)}L${X(1)},${H - 4}L${X(0)},${H - 4}Z" class="a"/><path d="${line(1)}" class="s"/><path d="${line(2)}" class="d"/></svg>`
      + `<figcaption><span class="k s"></span>tasks <span class="k d"></span>done · ${esc(day(b.from))} to today</figcaption></figure>`;
  }
  function detail(r) {
    const p = r.progress, board = url(r.bead);
    const left = (r.done_when ? `<p class="wln"><b>Done when:</b> ${esc(r.done_when)}</p>` : '')
      + (r.next ? `<p class="wln"><b>Next:</b> ${esc(r.next)}</p>` : '')
      + (r.earlier || []).map(u => `<p class="wln"><span class="d">${esc(day(u.at))}</span>${esc(u.text)}</p>`).join('')
      + `<p class="wln mxa">${board ? `<a class="lk" href="${esc(board)}" target="_blank" rel="noopener noreferrer">Open on the board ›</a>` : ''}<button type="button" class="lk" data-ms-stop="${esc(r.bead)}">Stop tracking</button></p>`;
    let right = p && p.burn ? chart(p.burn) : '';
    if (p && p.n > 1) right += '<ul class="msl">' + p.left.map(k => `<li><i class="${k.kind}" title="${NAME[k.kind]}"></i>${pill(k.id)}<span class="mslt">${esc(k.title)}</span></li>`).join('')
      + (p.more ? `<li class="mut">${p.more} more not done</li>` : '')
      + (p.counts.done ? `<li class="mut"><i class="done"></i>${board ? `<a class="lk" href="${esc(board)}" target="_blank" rel="noopener noreferrer">${p.counts.done} done ›</a>` : p.counts.done + ' done'}</li>` : '') + '</ul>';
    return `<div class="mx"><div>${left}</div>${right ? `<div class="mxr">${right}</div>` : ''}</div>`;
  }
  function row(r, cls) {
    const on = open.has(r.bead), isNew = r.new && !on;
    return `<div class="mr${isNew ? ' new' : ''}${on ? ' open' : ''}${cls || ''}" data-ms="${esc(r.bead)}">`
      + `<div class="mtl">${isNew ? '<span class="newt">New</span>' : ''}<button type="button" class="mtt" aria-expanded="${on}" data-ms-open="${esc(r.bead)}">${esc(r.title)}</button>${pill(r.bead)}`
      + `${r.stale ? `<span class="stale">No change in ${r.stale} weeks</span>` : ''}</div>`
      + bar(r.progress) + target(r.target) + `<span class="mst ${esc(r.tone)}"><i></i>${esc(r.status)}</span>`
      + (r.update ? `<p class="mupd"><span class="d">${esc(day(r.update.at))}</span>${esc(r.update.text)}</p>` : '')
      + detail(r) + '</div>';
  }
  function markRow(m) {
    const sent = !D().gfHas(markLine(m));
    return `<div class="mr new mark"><div class="mtl"><span class="newt">Marked</span><span class="mtt">${m.n ? '#' + esc(m.n) + ' ' : ''}${esc(m.title)}</span></div>`
      + `<p class="mupd">${sent ? 'Sent. The agent adds its bead here.' : 'It goes to the agent with your next Send.'} <button type="button" class="lk" data-ms-unmark="${esc(m.card)}">Stop</button></p></div>`;
  }
  // A group is the board's own parent epic, when the agent tracks it too.
  function list() {
    const all = rows(), heads = new Set(all.map(r => r.parent).filter(Boolean));
    return all.filter(r => !r.parent || !all.some(p => p.bead === r.parent)).map(r => heads.has(r.bead)
      ? `<div class="mgr">${row(r, ' mgrh')}${all.filter(k => k.parent === r.bead).map(k => row(k)).join('')}</div>` : row(r)).join('');
  }
  const doneLine = (r) => `<div class="mdone"><span class="mst done"><i></i>Done</span> <span>${esc(r.title)}</span> ${pill(r.bead)} <span class="mut">${r.progress ? r.progress.n + '/' + r.progress.n + ' · ' : ''}${esc(day(r.done_at))}</span> <a class="lk" href="#view=review&tab=history">In History ›</a></div>`;
  const tracked = () => rows().map(r => ({ key: 'b:' + r.bead, title: r.title })).concat(marks().map(m => ({ key: 'c:' + m.card, title: m.title })));
  const askBox = () => !ask ? '' : `<div class="msask" role="group" aria-label="Which milestone to stop"><p><b>You track ${MAX()} already.</b> Which one should stop, to make room for “${esc(ask.title)}”?</p>`
    + `<div class="msask-b">${tracked().map(t => `<button type="button" class="btn btn-sm" data-ms-drop="${esc(t.key)}">${esc(t.title)}</button>`).join('')}<button type="button" class="btn btn-ghost btn-sm" data-ms-cancel>Keep them all</button></div></div>`;

  // The box scrolls on its own and Mac hides its scrollbar: .more fades the bottom while rows sit below.
  const edge = () => el.classList.toggle('more', el.scrollHeight - el.scrollTop - el.clientHeight > 2);
  el.addEventListener('scroll', edge, { passive: true });
  window.addEventListener('resize', edge);

  function render() {
    const done = [...kept.values()].filter(r => !rows().some(x => x.bead === r.bead));
    const html = (rows().length || marks().length || done.length || ask)
      ? `<h2 class="msh">Milestones</h2>${askBox()}${rows().length || marks().length ? `<section class="ms" aria-label="Milestones">${list()}${marks().map(markRow).join('')}</section>` : ''}${done.map(doneLine).join('')}` : '';
    if (html !== drawn) {
      const focused = document.activeElement && el.contains(document.activeElement) && document.activeElement.dataset.msOpen;
      el.innerHTML = drawn = html;
      el.hidden = !html;
      if (focused) { const b = el.querySelector(`[data-ms-open="${CSS.escape(focused)}"]`); if (b) b.focus(); }
    }
    edge();
    const h = data ? data.history.concat([...kept.values()]) : [];
    hist.hidden = !h.length;
    hist.innerHTML = h.length ? '<h3 class="hist-lbl">Milestones done</h3>' + h.map(r => `<p class="ms-hist"><b>${esc(r.title)}</b> ${pill(r.bead)} <span class="mut">${esc(day(r.done_at))}</span>${r.update ? ' ' + esc(r.update.text) : ''}</p>`).join('') : '';
  }
  async function write(ops, words) {
    try { await UI.api('./api/milestones', { ops }); }
    catch (e) {
      if (/at most/.test(e.message) && ops.some(o => o.op === 'mark')) { const m = ops.find(o => o.op === 'mark'); ask = { ops: [m], title: m.title }; render(); return false; }
      AA.send.note('Milestones: ' + e.message, 'is-error', 6000);
      return false;
    }
    (words || []).forEach(([line, on]) => D().gfLine(line, on));
    await reload();
    return true;
  }
  async function reload() {
    try { const b = await UI.api('./api/board'); set(b.milestones || null); } catch {}
  }
  const unread = () => rows().filter(r => r.new).length;
  function set(next) {
    const was = unread();
    data = next;
    if (unread() !== was) AA.changed(); // the Review tab's New mark
    // Done shows once: this visit keeps it on screen; History has it from the next.
    (data ? data.done : []).forEach(r => { if (!kept.has(r.bead)) { kept.set(r.bead, r); UI.api('./api/milestones', { ops: [{ op: 'shown', bead: r.bead }] }).catch(() => {}); } });
    render();
  }
  // A card's ⋯ › Track as a milestone: {id, n, title}. A sixth asks which one to stop.
  async function mark(card) {
    const m = marks().find(x => x.card === card.id);
    if (m) return write([{ op: 'unmark', card: m.card }], [[markLine(m), false]]);
    const op = { op: 'mark', card: card.id, n: card.n ? Number(card.n) : null, title: card.title };
    if (rows().length + marks().length >= MAX()) { ask = { ops: [op], title: card.title }; render(); el.scrollIntoView({ block: 'nearest' }); return; }
    if (await write([op], [[markLine(op), true]])) AA.send.note('Marked as a milestone · goes with your next Send', 'is-queued', 5000);
  }
  el.addEventListener('click', async (e) => {
    const b = e.target.closest('button');
    if (!b || !el.contains(b)) return;
    const r = rows().find(x => x.bead === (b.dataset.msOpen || b.dataset.msStop));
    if (b.dataset.msOpen && r) {
      if (open.has(r.bead)) open.delete(r.bead); else open.add(r.bead);
      // New stays until he opens the row.
      if (r.new) { r.new = false; AA.changed(); UI.api('./api/milestones', { ops: [{ op: 'seen', bead: r.bead }] }).catch(() => {}); }
      drawn = ''; render();
    } else if (b.dataset.msStop && r) {
      if (await write([{ op: 'stop', bead: r.bead }], [[stopLine(r), true]])) AA.send.note('Stopped tracking · goes with your next Send', 'is-queued', 5000);
    } else if (b.dataset.msUnmark) {
      const m = marks().find(x => x.card === b.dataset.msUnmark);
      if (m) write([{ op: 'unmark', card: m.card }], [[markLine(m), false]]);
    } else if (b.dataset.msDrop && ask) {
      const key = b.dataset.msDrop, was = ask, words = was.ops.map(o => [markLine(o), true]);
      const gone = key.startsWith('b:') ? rows().find(x => x.bead === key.slice(2)) : marks().find(x => x.card === key.slice(2));
      ask = null;
      const op = key.startsWith('b:') ? { op: 'stop', bead: gone.bead } : { op: 'unmark', card: gone.card };
      words.unshift(key.startsWith('b:') ? [stopLine(gone), true] : [markLine(gone), false]);
      if (await write([op, ...was.ops], words)) AA.send.note('Swapped · goes with your next Send', 'is-queued', 5000);
    } else if (b.hasAttribute('data-ms-cancel')) { ask = null; render(); }
  });
  AA.milestones = { set, mark, unread, can: () => !!(D() && D().board()), marked: (id) => marks().some(m => m.card === id) };
})();
