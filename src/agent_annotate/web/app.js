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
  // `loading`: what the tab would send is not known yet (sendables). Each count goes through every
  // card, so one change counts once and hands the numbers on.
  const ZERO = { needs: 0, unread: 0, pending: 0, waiting: 0 };
  function sendCount(id) {
    const d = DOCS();
    try {
      const more = d ? d.strays(id).length : 0;
      if (isDoc(id)) { const s = d && d.docs.includes(id) ? d.sendables(id) : null; return { pending: (s ? s.total : 0) + more, loading: !!(s && s.loading) }; }
      const p = providers[id];
      return { pending: (p && p.pending ? p.pending().length : 0) + (d ? d.elsewhere(id) : 0) + more, loading: false };
    } catch (e) { console.warn('[annotate] send count', id, e); return { pending: 0, loading: false, failed: true }; }
  }
  function counts() {
    const cats = DOCS() && DOCS().categories();
    const out = {};
    ALL_TABS.forEach(t => {
      const c = cats && cats.categories.find(x => x.id === t.id), sent = sendCount(t.id);
      let k = c ? c.counts : null;
      // UI-26 (final/): a document shown at an older version or revision
      // counts that version's cards, as its rail does.
      const d = DOCS();
      if (k && isDoc(t.id) && d && d.docs.includes(t.id) && d.olderShown && d.olderShown(t.id)) {
        const own = d.counts(t.id);
        k = Object.assign({}, k, { needs_you: own.needs, unread: own.unread, waiting: own.waiting });
      }
      out[t.id] = Object.assign({}, ZERO, k ? { needs: k.needs_you, unread: k.unread, waiting: k.waiting } : {},
        sent, k ? {} : { pending: 0 }, { known: !!k });
    });
    return out;
  }

  // What `fn` reads of the documents is worked out once (countOnce, shell.js).
  const once = fn => DOCS() ? DOCS().countOnce(fn) : fn();
  // One change notification for the whole page; renders once per frame.
  const listeners = [];
  let scheduled = false;
  function changed() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      once(() => {
        const k = counts();
        listeners.forEach(fn => { try { fn(k); } catch (e) { console.error(e); } });
      });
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
      await DOCS().activate(next, (!DOCS().linkPending() && p.get('v')) || versions[next] || null, !!prev);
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
    ALL_TABS, get TABS() { return tabs(); }, tab, isDoc, provider, providers, counts, once, changed, onChange,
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
      if (AA.send.holdNav()) return;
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
  const SUMMARY = [['backlog', 'Backlog'], ['ready', 'Ready'], ['in_progress', 'In progress'], ['landing', 'Landing'], ['blocked', 'Blocked']];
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
  function render(counts) {
    const cur = AA.view;
    const b = board();
    nav.innerHTML = '<div class="tabs tabs-border">' + AA.TABS.map(t => {
      const k = counts[t.id], s = sentence(k);
      const badge = k.needs ? ` <span class="badge badge-error badge-xs" aria-hidden="true">${k.needs}</span>` : '';
      return `<a class="tab${t.id === cur ? ' tab-active' : ''}" href="${href(t.id)}" data-view="${t.id}"${t.id === cur ? ' aria-current="page"' : ''} title="${esc(t.title)} · ${esc(s.text)}" aria-label="${esc(t.label + versionWords(t.id) + ', ' + s.text)}">${esc(t.label)}${versionHtml(t.id)}${badge}</a>`;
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
        return `<a role="listitem" href="${href(t.id)}" data-view="${t.id}"${t.id === cur ? ' aria-current="page"' : ''}><span class="aa-tab-name">${esc(t.label)}</span><span class="aa-tab-state${s.needs ? ' is-needs' : ''}">${esc(s.text)}</span></a>`;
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
  // `parts`: these alone are drawn again. What another answer of the server changed (readHistory in shell.js), or the entries of a tab that drew itself.
  function renderHistory(parts) {
    const body = $('#history-body');
    if (!body) return;
    const cur = AA.tab(view);
    const f = $('#hist-filter');
    const on = (yes) => yes ? ' btn-soft btn-primary' : ' btn-ghost';
    f.hidden = AA.TABS.length < 2; // UI-28: one tab, nothing to filter
    if (!parts) f.innerHTML =`<div class="join">${cur ? `<button type="button" class="btn btn-xs join-item${on(filter !== 'all')}" data-hist-filter="tab" aria-pressed="${filter !== 'all'}">${esc(cur.label)}</button>` : ''}<button type="button" class="btn btn-xs join-item${on(filter === 'all' || !cur)}" data-hist-filter="all" aria-pressed="${filter === 'all' || !cur}">All tabs</button></div>`;
    if (!parts) f.querySelectorAll('[data-hist-filter]').forEach(b => b.addEventListener('click', () => setFilter(b.dataset.histFilter)));
    const shown = cur ? shownTabs() : AA.TABS.map(t => t.id);
    const docs = window.AnnotateDocs ? window.AnnotateDocs.docs : [];
    if (!parts) window.AnnotateDocs?.historyStarts();
    body.querySelectorAll('.hist-cat').forEach(sec => {
      if (parts && !parts.includes(sec.dataset.cat)) return;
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
      } else if (p && p.history) {
        p.history(sec.querySelector('.hist-cat-body'));
      }
    });
    if (!parts && AA.tab('library')) AA.providers.library?.check(); // new texts, saved on another computer: there with the next drawing
    if (!parts) sentSig = JSON.stringify(AA.send ? AA.send.receipts() : []);
    if (parts && !parts.includes('withdrawn')) return;
    const withdrawn = window.AnnotateDocs ? window.AnnotateDocs.withdrawnQuestions() : [];
    $('#hist-withdrawn').hidden = !withdrawn.length;
    $('#hist-withdrawn-body').innerHTML = withdrawn.map(([number, prompt, version, reason]) => `<p>${esc(number ? '#' + number + ' · ' : '')}${esc(prompt)} (${esc(version)})<br>Withdrawn: ${esc(reason)}</p>`).join('');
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
  // agent-annotate-ecsz: after any error in the count or in the window's list, the window says so and Send is off.
  let unsure = false;
  function counted() {
    try { return AA.counts(); } catch (e) { console.error('[annotate] send count', e); return Object.fromEntries(AA.ALL_TABS.map(t => [t.id, { needs: 0, pending: 0, failed: true }])); }
  }
  const numberOf = p => p.failed ? '?' : p.loading ? '…' : String(p.total);
  // What each tab would send now.
  function plan(k = counted()) {
    const out = [];
    let total = 0;
    AA.TABS.forEach(t => {
      const n = k[t.id].pending;
      out.push({ id: t.id, label: t.label, n });
      total += n;
    });
    return { tabs: out, total, loading: Object.values(k).some(t => t.loading), failed: Object.values(k).some(t => t.failed) };
  }

  // ── Header Send, progress and the phone Send bar ───────────────────────
  function refresh(counts) { try { AA.once(() => refreshNow(counts)); } catch (e) { console.error('[annotate] Send', e); if (!sending) render(); } }
  function refreshNow(counts) {
    const k = counts || counted(), p = plan(k);
    const btn = $('#send-btn');
    // #40118: no number while what goes out is not known, so it never counts up and down.
    $('#send-count').textContent = numberOf(p);
    const late = !!window.AnnotateDocs?.lateWords() && 'A plan is not loaded yet; your text is kept'; // agent-annotate-0bqr
    btn.disabled = (p.total === 0 && !p.loading && !p.failed && !late) || sending; // after an error the window says what is wrong
    btn.title = p.failed ? 'What goes out could not be counted' : p.loading ? 'Loading what you wrote…' : p.total === 0 ? late || 'Nothing to send yet' : 'Send ' + p.total + ' item' + (p.total === 1 ? '' : 's') + ' to the agent (⌘↵)';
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
    const cards = p.loading && docs.cardsStuck(), stuck = cards ? 'Older cards not loaded; your text is kept' : late; // #40118: "…" never stands alone once a read has failed
    // av1: where that Send got to replaces "Sent", when the server's latest delivery is this Send.
    const dn = last && docs && docs.deliveryNote();
    const lastWords = dn && (last.delivery_ids || [last.delivery_id]).includes(dn.id) ? dn.text + ' (' + last.items.length + ')' : last && last.result;
    // agent-annotate-ky7t: only while Send has nothing to say about a round on its way or refused.
    const onWay = live || stuck || sending || (last && docs.deliveryLabel(last.delivery_ids || [last.delivery_id]) !== 'Sent');
    const away = (!onWay && window.AnnotateTyped?.away()) || '';
    n.title = away || live || !lastWords || lastWords === (last && last.result) ? '' : dn.title;
    if (live) { n.textContent = note.text; n.className = 'send-note' + (note.cls ? ' ' + note.cls : ''); }
    else if (stuck) { n.textContent = stuck; n.className = 'send-note'; }
    else if (away) sayAway(n, away, 'send-note');
    else if (last) { n.textContent = lastWords + ' · ' + UI.fmtTs(last.ts); n.className = 'send-note unified-durable-receipt'; }
    else { n.textContent = ''; n.className = 'send-note'; }
    // D2: the phone bar, on every tab.
    const mobile = docs && docs.isMobileLayout();
    const bar = $('#round-bar');
    const show = !!mobile;
    bar.classList.toggle('is-on', show);
    bar.style.display = show ? '' : 'none';
    document.body.classList.toggle('has-round-bar', show);
    $('#round-bar-main').textContent = s && s.total ? (s.decided + ' of ' + s.total + ' decided') : p.failed ? 'Not counted' : p.loading ? (cards ? 'Older cards not loaded' : 'Loading what you wrote…') : (p.total ? p.total + ' to send' : 'Nothing to send yet');
    $('#round-pending-n').textContent = numberOf(p);
    const fb = $('#round-finish-btn');
    fb.disabled = btn.disabled;
    fb.title = btn.title;
    const elsewhere = AA.TABS.filter(t => t.id !== AA.view && k[t.id].needs).map(t => t.label + ' ' + k[t.id].needs);
    const sub = $('#round-bar-sub');
    if (away) sayAway(sub, away, 'round-bar-sub');
    else sub.textContent = live ? note.text : stuck || (elsewhere.length ? 'Needs you: ' + elsewhere.join(' · ') : (lastWords || ''));
    if (!away) sub.className = 'round-bar-sub' + (live && note.cls ? ' ' + note.cls : '');
    if (open && !sending) { if (!composing && (unsure || p.failed || contents(p) !== drawnFor)) render(); else syncCounts(p); }
  }
  function sayAway(el, text, cls) {
    el.className = cls + ' is-away';
    if (el.children.length === 2 && el.firstChild.textContent === text) return; // the button stays while it is pressed
    el.innerHTML = '<span></span> <button type="button">Show</button>';
    el.firstChild.textContent = text;
    el.lastChild.onclick = () => window.AnnotateTyped.showAway();
  }
  function setNote(text, cls, ms) {
    note = { text, cls: cls || '', until: Date.now() + (ms || 6000) };
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => { note = null; refresh(); }, (ms || 6000) + 50);
    refresh();
  }

  // ── The summary ────────────────────────────────────────────────────────
  // #40118: what the rows were drawn for. A read that changes it draws them again, so they never differ from the number.
  // Left out: the words typed in this window (its general feedback, the answer being changed), which are in their boxes.
  // The row being changed follows its card at once; what is typed in it moves it when the cursor has left it.
  let drawnFor = '', drawnOwn = null, composing = false;
  function contents(p) {
    const docs = window.AnnotateDocs, box = $('#sum-list .sum-edit'), own = box && box.closest('[data-sum-id]').dataset.sumId;
    const c = own && docs.findComment(own), d = c && c.decision;
    if (drawnOwn === null || !box || !box.contains(document.activeElement)) drawnOwn = own ? docs.docs.flatMap(t => docs.items(t)).filter(it => it.id === own).map(it => it.kind).join() : '';
    return JSON.stringify([own, drawnOwn, c && [c.status, c.flagged_at, !!c.withdrawn, d && [d.id, d.ts, !!d.round_pending], docs.goingNotes(c)], p.tabs.map(t => !AA.isDoc(t.id) ? [t.n, AA.providers[t.id]?.pending?.().map(it => [it.id, it.label, it.answer])] : !docs || !docs.docs.includes(t.id) ? t.n
      : docs.items(t.id).filter(it => it.id !== own).map(it => [it.id, it.kind, /^gf:/.test(it.id) ? '' : it.answer])),
    docs ? p.tabs.flatMap(t => docs.strays(t.id)) : [],
    docs ? [...docs.docs.flatMap(d => [docs.openQuestions(d), ...docs.lostDrafts(d)]), ...docs.awayDrafts()] : []]); // the window says how many are not answered
  }
  // A redraw keeps the cursor, and waits while an input method is composing a character.
  function place() {
    const at = document.activeElement, d = at && at.closest('#round-confirm-backdrop') ? at.dataset : null;
    const sel = d && (at.id === 'sum-gf-ta' ? '#sum-gf-ta' : ['decisionSayTa', 'sumEdit', 'sumRest'].filter(k => d[k])
      .map(k => '#sum-list [data-' + k.replace(/[A-Z]/g, x => '-' + x.toLowerCase()) + '="' + CSS.escape(d[k]) + '"]')[0]);
    const caret = sel && at.selectionStart != null ? [at.selectionStart, at.selectionEnd, at.selectionDirection] : null;
    return () => {
      const back = sel && !at.isConnected && $(sel); // also when the redraw has focused a new box itself
      if (!back) return;
      back.focus({ preventScroll: true });
      if (caret) back.setSelectionRange(...caret);
    };
  }
  // #40118: the window is centred, so rows that come or go would move all of it. With the cursor or words in one of its
  // boxes its top stays, and the list in it scrolls. Centred again when opened anew.
  function holdTop() {
    const win = $('#round-confirm'), top = win.getBoundingClientRect().top;
    if (!win.offsetHeight || ![...win.querySelectorAll('textarea')].some(t => t === document.activeElement || t.value.trim())) return () => {};
    return () => pin(win, top);
  }
  // Never off the screen, and never lower than 360 px or what it needs: then the top gives way and goes up.
  function pin(win, top, bottom = Infinity) {
    win.style.cssText = '';
    const high = win.parentNode.clientHeight, edge = (high - parseFloat(getComputedStyle(win).maxHeight)) / 2, least = Math.min(win.offsetHeight, 360);
    const y = Math.max(edge, Math.min(top, high - edge - least));
    win.style.cssText = `align-self:flex-start;margin-top:${y}px;max-height:${Math.max(least, Math.min(bottom, high - edge) - y)}px`;
  }
  // A read moved the box in the list by `by`, and the list is at its top or end and cannot scroll it back (typed.js).
  // Too high: the window's top comes down. Too low: its bottom goes up, so the list can scroll on.
  // Not with the cursor in the general feedback: that box stays.
  function takeUp(by) {
    const win = $('#round-confirm'), list = $('#sum-list'), at = win.getBoundingClientRect(), scroll = list.scrollTop;
    if (document.activeElement.id === 'sum-gf-ta') return;
    if (by < 0) pin(win, at.top - by); else pin(win, at.top, at.bottom - by);
    list.scrollTop = scroll + Math.max(0, by);
  }
  function render() {
    if (!open) return;
    unsure = $('#sum-list').hidden = $('#sum-gf-host').hidden = false;
    try { AA.once(renderNow); } catch (e) { console.error('[annotate] Send window', e); unsure = true; cannotShow(); }
  }
  // Counts and draws nothing itself, so no error can come out of here. The list is hidden, not emptied: what is typed in it stays.
  function cannotShow() {
    const kept = $('#typed-full')?.hidden === false ? 'copy what you typed first, this browser does not keep it.' : 'what you typed is kept.';
    $('#round-confirm-sub').innerHTML = esc([waitLine || (shownFor && shownSay), 'The Send window could not be shown. Reload the page; ' + kept].filter(Boolean).join(' '))
      + ' <button type="button" class="btn btn-xs btn-ghost" data-reload-page>Reload</button>';
    $('#sum-list').hidden = $('#sum-gf-host').hidden = $('#round-submit-btn').disabled = $('#round-discard-btn').disabled = true;
    sayNumber('?');
  }
  // On the window's button, in the header and in the phone's bar: always the same one.
  function sayNumber(n) {
    for (const id of ['sum-send-n', 'send-count', 'round-pending-n']) { const at = document.getElementById(id); if (at) at.textContent = n; } // the first is gone while its button says "Sending…"
  }
  function renderNow() {
    const back = place(), still = window.AnnotateTyped?.holdAll(), held = holdTop(); // here, for any news can draw it: a delivery's too
    const p = plan();
    if (p.failed) throw new Error('not counted');
    const docs = window.AnnotateDocs;
    const list = $('#sum-list');
    const scroll = list.scrollTop;
    $('#sum-gf-host').innerHTML = '';
    list.innerHTML = p.tabs.map(t => `<section class="sum-tab${t.n ? '' : ' is-empty'}" data-sum-tab="${t.id}">
      <div class="sp-sum-cat">${esc(t.label)} <span class="badge badge-sm badge-ghost">${t.n}</span>${t.id !== AA.view ? `<a href="#view=${t.id}" data-sum-open="${t.id}">Open ${esc(t.label)}</a>` : ''}</div>
      <div class="sp-sum-note" data-sum-sub="${t.id}"></div>
      <div class="sum-tab-body" id="sum-body-${t.id}"></div></section>`).join('');
    const phrases = [];
    const rows = its => its.map(it => `<div class="sum-row rl-row"><div class="rl-k"><span class="rl-num"></span><span class="rl-q">${esc((it.where ? it.where + ' · ' : '') + it.label)}</span></div><div class="rl-a"><p class="rl-note">${esc(it.answer || '')}</p></div></div>`).join('');
    p.tabs.forEach(t => {
      const body = document.getElementById('sum-body-' + t.id);
      const sub = list.querySelector(`[data-sum-sub="${t.id}"]`);
      if (AA.isDoc(t.id) && !t.n && t.id !== AA.view) {
        // A document not on screen with nothing to send: one line.
        sub.textContent = 'Nothing to send yet.';
      } else if (AA.isDoc(t.id)) {
        const shown = docs.docs.includes(t.id); // every plan can be hidden: then none is open, and what goes has its line all the same
        if (shown) docs.renderSummaryInto(t.id, body);
        // The tab's phrase goes into the dialog's one line.
        const others = docs.strays(t.id), rest = body.querySelector('.sum-rest-hdr');
        if (rest) rest.insertAdjacentHTML('beforebegin', rows(others)); else body.insertAdjacentHTML('beforeend', rows(others));
        const phrase = [shown && docs.sentence(t.id), others.length && others.length + ' on another plan'].filter(Boolean).join(' and ');
        if (phrase) phrases.push([t.label, phrase]);
        else sub.textContent = 'Nothing to send yet.';
        // The unanswered line sits just above 'Not in this Send', which lists them.
        const w = shown && docs.warning(t.id);
        if (w) {
          const el = document.createElement('div');
          el.className = 'sum-warn';
          el.textContent = w;
          body.insertBefore(el, body.querySelector('.sum-rest-hdr'));
        }
      } else {
        const pr = AA.providers[t.id];
        const items = (pr && pr.pending ? pr.pending() : []).concat(docs ? docs.strays(t.id) : []);
        sub.textContent = items.length ? '' : 'Nothing to send yet.';
        if (items.length) phrases.push([t.label, items.length + (items.length === 1 ? ' change' : ' changes')]);
        body.innerHTML = rows(items);
      }
      if (!sub.textContent) sub.hidden = true;
    });
    // #40118: typed text that cannot go yet, or whose card is gone, is named here and stays on this device.
    const kept = docs ? [...docs.docs.flatMap(d => docs.lostDrafts(d)), ...docs.awayDrafts()] : [];
    if (kept.length) list.insertAdjacentHTML('afterbegin', '<section class="kept-drafts"><div class="sp-sum-cat">Not in this Send, kept on this device</div>'
      + kept.map(k => `<div class="kept-draft"><div class="kept-draft-say">${esc(k.why)}</div><p>${esc(k.text)}</p></div>`).join('') + '</section>');
    list.querySelectorAll('[data-sum-open]').forEach(a => a.addEventListener('click', () => close()));
    $('#round-confirm-sub').textContent = waitLine || (shownFor ? shownSay : phrases.length
      ? 'Going to the agent: ' + (phrases.length === 1 ? phrases[0][1] : phrases.map(([l, s]) => l + ', ' + s).join('; ')) + '.'
      : 'Nothing to send yet.');
    held(); // before the scroll: it sets the height of the list
    list.scrollTop = scroll;
    back();
    still?.();
    drawnOwn = null;
    drawnFor = contents(p);
    syncCounts(p);
  }
  function syncCounts(p) {
    $('#round-submit-btn').disabled = p.total === 0 || p.failed || unsure || sending;
    sayNumber(unsure ? '?' : numberOf(p));
    p.tabs.forEach(t => { const b = $(`#sum-list [data-sum-tab="${t.id}"] .sp-sum-cat .badge`); if (b) b.textContent = String(t.n); });
    const pending = window.AnnotateDocs ? window.AnnotateDocs.discardable() : 0;
    $('#round-discard-btn').disabled = pending === 0 || p.failed || unsure || sending;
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
    // Answers saved in another tab since the last poll are listed too, and Library edits.
    if (AA.tab('library')) AA.providers.library?.check();
    window.AnnotateDocs?.readUnsent().then(() => { if (open && !sending) render(); });
  }
  function close() {
    open = false;
    shownFor = null;
    $('#round-confirm-backdrop').classList.remove('vis');
    $('#round-confirm').style.cssText = ''; // holdTop
    document.body.classList.remove('has-summary');
    const p = AA.params();
    if (p.get('send') || p.get('sumedit')) { p.delete('send'); p.delete('sumedit'); history.replaceState(null, '', '#' + p.toString()); }
    if (unsure) { unsure = false; refresh(); } // the header has its own number again
  }

  // ── Sending ────────────────────────────────────────────────────────────
  // em5q: from the press until the result shows, the page takes no input (the
  // summary, the rail, the tabs, the document, keys); a screen reader hears
  // that it is sending. Polls still run; nothing they bring changes the Send.
  let shownFor = null, shownSay = ""; // the Send whose result the open summary shows, and its line (render keeps it)
  let locked = false; // keys are held exactly while the page is locked
  let heldNav = false; // a hash or history move made while locked
  function lock(on) {
    locked = on;
    for (const el of document.body.children) if (el.id !== 'send-live') el.inert = on;
    const live = $('#send-live') || {}; // em5q L1: the unlock never depends on the status line
    live.textContent = on ? 'Sending to the agent…' : '';
    if (on) return;
    if (heldNav) { heldNav = false; window.dispatchEvent(new HashChangeEvent('hashchange')); } // em5q L2: follow the last navigation made during the Send
    setTimeout(() => { // after the result: focus where the reviewer goes on, and say how it went
      const to = open ? $('#round-submit-btn') : $('#frame-area');
      if (to) to.focus();
      const said = open ? $('#round-confirm-sub') : $('#send-note');
      live.textContent = said ? said.textContent : '';
    });
  }
  window.addEventListener('keydown', (e) => { if (locked) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  // Ten seconds without a result: the page is free again, the Send goes on by itself, and a line says so. What is written
  // from now on belongs to the next Send (_after_press).
  const FREE_AFTER = 10000, GO_ON = 'Still sending, you can go on.';
  let waitLine = ''; // what the open summary says while this Send waits
  function free() {
    waitLine = GO_ON;
    lock(false);
    $('#round-cancel-btn').disabled = false;
    setNote(GO_ON, 'is-queued', 3600000);
    if (open) render();
  }
  // The same tab after a reload in the middle of a Send (cutSend): it only asks what became of it, for half a minute, as a
  // request that was on its way can still land.
  async function afterReload(cut) {
    const docs = window.AnnotateDocs;
    let got = null;
    if (cut.left) {
      setNote('Checking whether your Send arrived…', 'is-queued', 3600000);
      const until = Date.now() + 30000;
      for (let n = 1; !(got = await docs.askSaved(cut.id)) || !(got.sent || got.old || Date.now() > until); n++) await docs.pause(n);
    }
    const sent = got && got.sent, n = !sent ? 0 : sent.receipt ? sent.receipt.length : sent.comment_count + sent.edit_count;
    if (sent) { setNote(n ? '✅ Your Send arrived (' + n + ')' : 'Your Send arrived: everything had already been sent', 'is-success', 20000); return; }
    const line = got && got.old ? 'Not known whether your Send arrived. What still waits here has not gone: press Send again.' : 'The Send did not go out. Press Send again.';
    setNote(line, 'is-queued', 20000);
    if (sending || !plan().total) return;
    openSummary();
    shownFor = cut;
    shownSay = line;
    render();
  }
  async function submit() {
    const p = plan();
    if (p.failed || unsure) { render(); return; }
    if (p.total === 0 || sending) return;
    sending = true;
    shownFor = null;
    const btns = ['round-submit-btn', 'round-discard-btn', 'round-cancel-btn'].map(id => document.getElementById(id));
    btns.forEach(b => { b.disabled = true; });
    const submitBtn = btns[0];
    const submitHtml = submitBtn.innerHTML;
    submitBtn.textContent = 'Sending…';
    const docs = window.AnnotateDocs;
    const items = [];
    const say = line => { if (!locked) return; waitLine = line; $('#round-confirm-sub').textContent = line; $('#send-live').textContent = line; };
    const freeing = setTimeout(free, FREE_AFTER);
    let r = null;
    try { // em5q L1: everything from the lock on is inside the try, so the page always unlocks
      lock(true);
      // The lines this Send carries, tagged with their tabs, for the receipt.
      p.tabs.forEach(t => {
        if (!t.n) return;
        const lines = AA.isDoc(t.id) ? docs.items(t.id) : (AA.providers[t.id] && AA.providers[t.id].pending ? AA.providers[t.id].pending() : []);
        // `kind` and `id` (UI-2) tell the shell which call carries a line.
        lines.concat(docs.strays(t.id)).forEach(it => items.push({ cat: t.id, label: it.label, answer: it.answer || '', kind: it.kind, id: it.id, doc: it.doc }));
      });
      const libraryPending = !!(AA.providers.library && AA.providers.library.roundPending && AA.providers.library.roundPending());
      r = await docs.submitPage(libraryPending, items, say);
    } catch (e) { console.error('[annotate] send', e); } finally {
      clearTimeout(freeing);
      waitLine = '';
      submitBtn.innerHTML = submitHtml;
      sending = false;
      btns.forEach(b => { b.disabled = false; });
      if (unsure) cannotShow();
      if (locked) lock(false);
    }
    // UI-2: the receipt lists only what was sent; what failed stays pending.
    const sent = r ? (r.sent || []).map(it => ({ cat: it.cat, label: it.label, answer: it.answer || '', doc: it.doc })) : [];
    const failed = r ? (r.failed || []).length : items.length;
    // A change that did not save on a card with no line in the summary is named.
    // What did not go is named: a line by its number, a change with no line (an edit of a sent note) in full.
    const nameOf = it => items.some(i => i.id === it.id) ? String(it.label).split(' · ')[0] : it.label;
    const names = r ? r.failed.map(nameOf) : [];
    const failedText = (r && sent.length ? 'Failed to send ' + failed + (failed === 1 ? ' item' : ' items') : 'Failed to submit')
      + ' — try again' + (names.length ? '. Not sent: ' + names.join(', ') : '') + '.';
    // em5q T1, V1: a call with no answer, a reply with nothing new, and an older server each say what happened.
    const already = r ? r.already.map(nameOf) : [];
    const failedSay = [
      r && r.unknown ? 'Not known whether this Send arrived: the server was changed meanwhile. What still waits here has not gone; press Send again.' : r && r.stopped ? 'Nothing was sent: this page’s server cannot hold back a card whose save did not go through. Your saved answers stay; press Send again.' : failed ? failedText : '',
      // How many went first; "Nothing new" only when that is the whole result.
      already.length ? (sent.length ? sent.length + ' sent. ' : failed ? '' : 'Nothing new to send: ')
        + already.join(', ') + ' had already been sent, discarded or deleted.' : '',
      keptSay(docs, r && r.late),
    ].filter(Boolean).join(' ');
    if (!sent.length) {
      // em5q: the result never waits for a read; while the summary shows this Send, every redraw keeps its line.
      shownFor = r;
      shownSay = failedSay || failedText;
      if (unsure) cannotShow(); else $('#round-confirm-sub').textContent = shownSay;
      if (!open) setNote(shownSay, 'is-queued', 20000); // freed and closed meanwhile
      if (r) afterSend(r);
      return;
    }
    const n = sent.length;
    const result = r.delivered ? '✅ Sent to session (' + n + ')' :
      'Waiting for the agent (' + n + ')';
    // The Review version on screen, as the round records it, so History
    // places this Send right before the server's record arrives.
    lastSend = { ts: new Date().toISOString(), version: docs.version('review') || '', result, items: sent, fresh: true, send_id: r.send_id, delivery_id: r.delivery_id };
    if (failedSay) {
      // A partial Send: the summary stays open on what is still pending.
      setNote(open ? result : result + '. ' + failedSay, r.delivered ? 'is-success' : 'is-queued', open ? 0 : 20000);
      shownFor = r;
      shownSay = failedSay;
      render();
      afterSend(r);
      return;
    }
    close();
    setNote(result, r.delivered ? 'is-success' : 'is-queued');
    afterSend(r);
  }
  // #40118: what this Send left behind, and why.
  function keptSay(docs, late) {
    const kept = docs.docs.flatMap(d => docs.lostDrafts(d));
    const loading = kept.filter(k => k.loading).length, over = kept.filter(k => k.over).length, gone = kept.length - loading - over;
    return [loading && loading + ' kept on this device, not sent: ' + (loading === 1 ? 'its card is' : 'their cards are') + ' not loaded yet.',
      late && late + ' kept on this device, not sent: ' + (late === 1 ? 'its card' : 'their cards') + ' loaded while this was being sent. Press Send again.',
      over && over + ' kept on this device, not sent: more than 200 older cards have text.',
      gone && gone + ' kept on this device, not sent: ' + (gone === 1 ? 'its card is' : 'their cards are') + ' no longer on this page.'].filter(Boolean).join(' ');
  }
  // em5q: the read-back lands when it lands; the result above does not wait for
  // it, and a read-back that fails leaves that result as it is.
  async function afterSend(r) {
    try {
      await window.AnnotateDocs.reload(r.readBack);
      AA.TABS.forEach(t => { const pr = AA.providers[t.id]; if (pr && pr.afterSend) pr.afterSend(); });
      if (AA.rail.tab === 'history') AA.rail.renderHistory();
      AA.changed();
    } catch (e) { console.error('[annotate] read after send', e); }
  }
  // 2.20's Discard pending: the pending verdicts of the page.
  async function discard() {
    const docs = window.AnnotateDocs;
    if (!docs || sending) return;
    if (plan().failed || unsure) { render(); return; }
    sending = true;
    const btns = ['round-submit-btn', 'round-discard-btn', 'round-cancel-btn'].map(id => document.getElementById(id));
    btns.forEach(b => { b.disabled = true; });
    let r = null;
    try { r = await docs.discardPage(); } catch (e) { console.error('[annotate] discard', e); } finally {
      sending = false; // em5q: its request has the 15 s limit; whatever happens, the summary works again
      btns.forEach(b => { b.disabled = false; });
      if (unsure) cannotShow();
    }
    if (r == null) {
      $('#round-confirm-sub').textContent = 'Failed to discard — try again.';
      return;
    }
    const n = r.count;
    close();
    setNote('Discarded ' + n + ' pending verdict' + (n === 1 ? '' : 's') + (r.edits ? ' and ' + r.edits + ' Library change' + (r.edits === 1 ? '' : 's') : '') + ' — nothing sent', '', 5000);
    await docs.reload(r.readBack);  // discardPage read the page back already
  }

  $('#send-btn').addEventListener('click', openSummary);
  $('#round-finish-btn').addEventListener('click', openSummary);
  $('#round-cancel-btn').addEventListener('click', close);
  $('#round-submit-btn').addEventListener('click', () => submit());
  $('#round-discard-btn').addEventListener('click', discard);
  $('#round-confirm-backdrop').addEventListener('click', (e) => { if (e.target === e.currentTarget) close(); });
  // Out of the row being changed, by a click or a key: it takes its place now, after what the click itself does.
  // Tab is the key that leaves it; a letter is counted by its own `input`.
  for (const ev of ['click', 'keyup']) $('#round-confirm-backdrop').addEventListener(ev, e => { if ($('#sum-list .sum-edit') && (ev === 'click' || e.key === 'Tab')) setTimeout(refresh); });
  window.addEventListener('resize', () => { $('#round-confirm').style.cssText = ''; }); // holdTop measured the old screen
  $('#round-confirm-backdrop').addEventListener('compositionstart', () => { composing = true; });
  $('#round-confirm-backdrop').addEventListener('compositionend', () => { composing = false; setTimeout(refresh); });

  AA.onChange(refresh);
  AA.send = {
    open: openSummary, close, isOpen: () => open, submit: () => submit(), afterReload, render, takeUp, note: setNote, receipts, refresh, plan, delivery,
    justSent: () => !!(lastSend && lastSend.fresh),
    locked: () => locked, holdNav: () => { if (locked) heldNav = true; return locked; },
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
