/* Reference tab: plans by topic, the go-live checklist, Windmill workflows, designs, app text and findings (build-list stage 3); documents are in Pages & links.
   Ported from round9/final/mock.html (reference, viewer, checklistHtml, ftree, the copy library's pairs view) onto the module contract.
   Saves use today's endpoints: api/plan-topics (rename, combine, move) and api/comments (notes, Undo = DELETE). */
(function () {
  const P = window.Proto;
  const S = {q: '', sec: 'all', kind: '', sel: '', fx: new Set(), rv: {}, marks: true, clf: new Set(), open: new Set(),
    trn: '', tmerge: '', note: '', scroll: false, reopen: new Map(), rdone: new Set(), rsent: new Map(), appr: new Set(), hl: '', cp: new Map(), cpEd: '', cq: ''};
  // reopen (finding -> why), rsent (sent reopens: [time, why]), appr (approved items) and cp (Copy library choices) are drafts in this
  // browser until Send: Send writes a reopen to main's findings route and a choice to api/copy, as classic does at its click, then the
  // round carries them (P6). rdone: reopens Send already wrote, so a round that failed after them never writes them twice
  let ctx, D, el, mine = [];  // mine: notes written in this visit, so Undo can take them back
  // reopen, rsent, cp and appr go with the next Send: kept in prefs (draft:ref) like every draft, so a reload keeps them while
  // "Unsent answers and notes" is on (r12 fix8); notes come back from the server, or on a copy from its simulation (P.copyData)
  let kept = false, SAVING = false;  // SAVING: the editor's Save note is out
  function restoreDrafts() {
    if (kept || !ctx) return;
    kept = true;
    const s = ctx.prefs.get('draft:ref', null);
    if (s) { S.reopen = new Map(s.reopen || []); S.rdone = new Set(s.rdone || []); S.rsent = new Map(s.rsent || []); S.cp = new Map(s.cp || []); S.appr = new Set(s.appr || []); LBL = s.lbl || {}; SNOTES = s.notes || []; }
    // the note and the Copy library wording left open before a reload open again with their words (r12 audit31 reference 1)
    const r = rnote(), ce = ctx.prefs.get('draft:rcped', null);
    // on an earlier plan revision too: render reaches its revision, so the editor opens there again (r12 audit32 running 6)
    if (r && !S.note) { S.note = r.a; S.tgt = r.tgt || null; if (!S.reach) S.reach = r.a; }
    if (ce && ce.ck && ce.html != null && !S.cpEd) S.cpEd = ce.ck;
  }
  // draft:rcped: the open Copy library editor {ck, r: the latest revision when it opened, html: his words once he types}
  const cpDraft = () => (ctx && ctx.prefs.get('draft:rcped', null)) || {};
  const cpTyped = ck => { const d = cpDraft(); return d.ck === ck && d.html != null ? rich(d.html) : null; };
  const cpPut = html => ctx.prefs.set('draft:rcped', {...cpDraft(), ck: S.cpEd, html});
  // what Send names each draft and the unsent notes, saved with the drafts: after a reload Send lists them at once,
  // while reference.json is still on its way or if it fails (r12 fix10 frame 1, reference 2); the feed replaces them once in
  let LBL = {}, SNOTES = [];
  const keepDrafts = () => { if (kept) ctx.prefs.set('draft:ref', {reopen: [...S.reopen], rdone: [...S.rdone], rsent: [...S.rsent], cp: [...S.cp], appr: [...S.appr], lbl: LBL, notes: SNOTES}); };
  // a task opened from a checklist pill: closing its panel in Running comes back here with the checklist open, as in the mock
  let taskBack = '';
  // the store's own links are refused from inside its sandbox, so it asks this page to open the next of its pages
  addEventListener('message', e => { const f = document.querySelector('iframe.rf-embed[src]'), h = e.data && e.data.rbxStore;
    if (f && e.source === f.contentWindow && typeof h === 'string' && /^[\w-]+\.html(\?[\w=&%.-]*)?$/.test(h)) f.src = new URL(h, f.src).href; });
  const backFromTask = () => { if (taskBack && location.hash.startsWith('#running')) { const id = taskBack; taskBack = ''; setTimeout(() => ctx.go('reference', id), 0); } };
  // capture phase: Running redraws its panel away while handling the same event
  document.addEventListener('click', e => { if (e.target.closest('.tab-running .tpanel [data-task=""]')) backFromTask(); }, true);
  addEventListener('keydown', e => { if (e.key === 'Escape' && document.querySelector('.tab-running .tpanel') && !(e.target.closest && e.target.closest('textarea,input'))) backFromTask(); }, true);
  addEventListener('hashchange', () => { if (!location.hash.startsWith('#running')) taskBack = ''; });
  const blocks = {}, loading = {};
  const ico = (n, l) => P.icon(n, l), pl = (n, a, b) => `${n} ${n === 1 ? a : b}`;
  const esc = s => ctx.esc(s);
  const dm = s => { const d = new Date(String(s).slice(0, 10) + 'T12:00'); return isNaN(d) ? '' : d.toLocaleDateString('en-GB', {day: 'numeric', month: 'short'}); };
  const KN = {plan: 'Plans', check: 'Checklists', design: 'Diagrams and designs', text: 'App text', data: 'Sheets and findings', flow: 'Workflows', mem: 'Memory'};  // documents: Pages & links
  const KG = {...KN, decision: 'Decisions'};  // group names: decisions are plans, listed apart from the topics
  const SN = {prop: ['Proposed', 'Waits on your decision: something the agent proposed'], ok: ['Approved', 'You approved it, or it was decided'], ref: ['For reference', 'Kept for looking things up']};
  const BST = {closed: 'done', 'in progress': 'progress', blocked: 'blocked', deferred: 'waiting', open: 'none'};

  /* ---------- changed since you last looked: one time per entry, kept in this browser ---------- */
  // shortcut: before his first visit everything from the last 14 days counts as changed; a server-side seen store would follow him across browsers
  const firstLook = () => { let b = ctx.prefs.get('ref-first'); if (!b) { b = new Date(Date.now() - 14 * 864e5).toISOString().slice(0, 16); ctx.prefs.set('ref-first', b); } return b; };
  const seen = () => ctx.prefs.get('ref-seen', {});
  const changed = (id, stamp) => !!stamp && String(stamp).replace(' ', 'T') > (seen()[id] || firstLook());
  const markSeen = ids => { const s = seen(), now = new Date().toISOString().slice(0, 16); ids.forEach(i => s[i] = now); ctx.prefs.set('ref-seen', s); ctx.refreshChips(); };

  /* ---------- rows ---------- */
  // where an item is filed is the agent's: no reviewer endpoint moves a plan between sections; he files a plan under a topic (api/plan-topics)
  const stOf = p => p.st;
  const lastTs = p => p.revs[p.revs.length - 1][1], xOf = id => ((D && D.extras) || []).find(x => x.id === id);
  const nSteps = ss => ss.reduce((n, s) => n + 1 + nSteps(s.sub || []) + (s.br || []).reduce((m, b) => m + nSteps(b[1]), 0), 0);
  function rows() {
    const out = D.plans.map(p => ({id: p.id, t: p.t, m: `${pl(p.revs.length, 'revision', 'revisions')} · changed ${dm(lastTs(p))}`, kind: p.kind, st: stOf(p),
      g: p.kind !== 'plan' ? 'k:' + p.kind : p.id.startsWith('decision-') ? 'k:decision' : 't:' + p.topic, p, stamp: lastTs(p), s: p.topic}));
    for (const x of D.extras || []) out.push({id: x.id, t: x.t, m: x.m || (x.find ? `${dm(x.d)} · ${pl(x.find.items.length, 'finding', 'findings')}` : `from the project folder · ${x.from.split('/').pop()} · changed ${dm(x.d)}`), kind: x.kind, st: stOf(x),
      g: x.kind === 'plan' ? 't:Plans' : 'k:' + x.kind, x, stamp: x.d, s: (x.md || (x.parts ? JSON.stringify(x.parts) : '') || (x.find ? x.find.conclusion + ' ' + x.find.items.map(f => f.label + ' ' + f.text).join(' ') : '')
        || (x.copy ? x.copy.map(c => c[0] + ' ' + c[1]).join(' ') : '') || (x.fset ? x.fset.items.map(f => f.t + ' ' + f.a).join(' ') : '') || (x.blocks ? x.blocks.map(b => b[0] === 'img' ? b[2] : b[1]).join(' ') : '') || x.note || '').slice(0, 60000)});  // finds words inside them too
    for (const f of D.flows) out.push({id: f.id, t: f.t, m: `Windmill · runs ${f.when} · ${pl(nSteps(f.steps), 'step', 'steps')} · ${f.last ? `last run ${dm(f.last.at)}, ${f.last.ok ? 'passed' : 'failed'}` : 'not run yet'}`,
      kind: 'flow', st: 'ref', g: 'k:flow', f, stamp: f.edited, s: f.what + ' ' + JSON.stringify(f.steps.map(x => x.n))});
    out.forEach(r => r.ch = changed(r.id, r.stamp));
    out.push({id: 'mem:later', t: 'Memory tree', m: 'later: what the agents remember about this project, as a tree you can open', kind: 'mem', st: 'ref', g: 'k:mem', later: true});
    return out;
  }
  const countChanged = () => rows().filter(r => r.ch).length;

  /* ---------- notes: any line, table, picture, chart or step takes one ---------- */
  const allNotes = () => [...D.notes, ...mine.filter(n => !D.notes.some(x => x.id === n.id))];
  // `old`: on a picture, its spots also include the point notes saved under its key before this one (Proto.media.was)
  const notesAt = (k, old) => { const o = old && P.media.was(k); return allNotes().filter(n => n.a === k || (o && n.a === o && n.target && n.target.offset)); };
  const planOf = k => { const m = /^ref:([^~]+)~/.exec(k); return m && D.plans.find(p => p.id === m[1]); };
  // a note on a Copy library line is classic's Library comment (library.js saveComment): anchor copy:<block>, category library,
  // and target {copy_block, selected_quote}; the new view's own quote keys stay beside them, so it marks the same words
  const tg = (a, t) => !/^copy:/.test(a) ? t : {...(t || {}), copy_block: a.slice(5), ...(t && t.quote ? {selected_quote: t.quote} : {})};
  function noteMeta(k) {
    if (k.startsWith('copy:')) return {category: 'library'};
    if (k.startsWith('chk:') && D.checklist) return {category: 'plans', doc: 'plan:' + D.checklist.plan, version: D.checklist.version};
    const p = planOf(k);
    if (!p) return {};
    const v = k.split('~')[1];
    return {category: 'plans', doc: 'plan:' + p.id, version: p.revs.some(r => r[0] === v) ? v : p.current};
  }
  // a marker is a control: it lists the notes on its line or, on a picture, at its point, with + Comment (catalog 25, r12 audit15 reference 2)
  const pin = k => { const ns = notesAt(k), n = ns.length; return n ? `<button class="rf-pin${NK().sent(ns) ? ' sent' : ''}" data-spot="${esc(k)}" aria-expanded="${S.spot === k && !S.pin}" title="${pl(n, 'note', 'notes')} here: list them" aria-label="${pl(n, 'note', 'notes')} here: list them">${ico('note')}${n}</button>` : ''; };
  const NK = () => P.notes;
  const cutq = s => s.length > 60 ? s.slice(0, 58).trimEnd() + '…' : s;
  // what a note is on: selected words, a spot on a picture (numbered as its pin), or the whole line
  const onWhat = (t, no) => !t ? '' : t.quote ? ` on “${esc(cutq(t.quote))}”` : t.offset ? ` at spot ${no || '+'} on the picture` : '';
  const spotNo = (k, n) => notesAt(k, true).filter(x => x.target && x.target.offset && !x.closed).indexOf(n) + 1;  // a closed note leaves the picture
  const spots = k => notesAt(k, true).filter(n => n.target && n.target.offset && !n.closed).map((n, i) => `<button class="pinm${NK().sent([n]) ? ' sent' : ''}" data-pin="${esc(n.id)}" style="left:${n.target.offset.dx * 100}%;top:${n.target.offset.dy * 100}%" aria-expanded="${S.pin === n.id}" title="The notes at this point" aria-label="Note at spot ${i + 1}: the notes at this point">${i + 1}</button>`).join('')
    + (S.note === k && S.tgt && S.tgt.offset ? `<span class="pinm new" style="left:${S.tgt.offset.dx * 100}%;top:${S.tgt.offset.dy * 100}%">+</span>` : '');
  // one note: his unsent one with Undo; a sent one with the shared lifecycle (Re-open, View resolution, Move, Close); a closed one folded with Re-open (r12 audit15 reference 3)
  // `dlg`: drawn in the picture viewer; while it is open the edit box is there alone, so typing and Save reach the box he sees (r12 audit19 reference 5)
  function noteLine(k, n, dlg) {
    const ed = S.edit === n.id && !S.full === !dlg ? n.id : '';
    const K = NK(), hd = `${ico('note')}<b>${esc(n.who)}</b> · ${esc(dm(n.at))}${onWhat(n.target, spotNo(k, n))}`, cls = `rf-nt${S.hl === n.id ? ' rf-hl' : ''}`;
    if (n.closed) return `<div class="${cls} rf-closed" data-nid="${esc(n.id)}"><span class="rf-nw">${ico('archive')} Note closed</span> <span class="mut">${esc(n.text)}</span><span class="nacts">${K.closedActs(n)}</span></div>`;
    // a saved, unsent one: the kit's Edit in place and Remove, from any visit (r12 audit18 reference 4)
    if (!n.sent) return `<div class="${cls}${S.move === n.id ? ' moving' : ''}" data-nid="${esc(n.id)}"><span class="rf-nw">${hd}</span> ${ed ? K.editBox({...n, text: S.edt != null ? S.edt : n.text}) : `${esc(n.text)} <span class="saved">· goes with Send</span><span class="nacts">${K.draftActs(n, S.move === n.id)}</span>`}</div>`;
    return `<div class="${cls}${S.move === n.id ? ' moving' : ''}" data-nid="${esc(n.id)}"><span class="rf-nw">${hd}</span> ${K.sentBody(ctx, n, S.move === n.id, ed ? (S.edt != null ? S.edt : n.text) : null)}</div>`;
  }
  // the list a marker opens: on its line, or at a picture pin's point (S.pin)
  function spotList(k, ns) {
    const p = S.pin && ns.find(n => n.id === S.pin), sl = p ? NK().near(ns, p) : ns;
    return NK().spot(ctx, sl.map(n => [n, (n.target && n.target.offset ? spotNo(k, n) : ns.indexOf(n) + 1) || '·']), p ? 'at this point' : 'on this line', `data-spotadd="${esc(k)}"${p ? ` data-spotpin="${esc(p.id)}"` : ''}`);
  }
  function noteList(k, dlg) {
    const ns = notesAt(k, dlg), box = S.note === k && !S.full === !dlg;  // the open picture viewer holds the composer for its picture
    const list = S.spot === k && !S.full === !dlg && ns.length;
    if (!ns.length && !box) return '';
    return `<div class="rf-notes">${list ? spotList(k, ns) : ''}${ns.map(n => noteLine(k, n, dlg)).join('')}
      ${box ? `<div class="rf-box">${S.tgt ? `<div class="small rf-on">New note${onWhat(S.tgt)}</div>` : ''}<textarea id="rf-nt" data-spot="${esc(JSON.stringify([k, S.tgt || null]))}" rows="3" placeholder="Write a note for the agent: a question, a change, or ask for another version" aria-label="Your note">${esc(typedR(k))}</textarea>
        <div class="rf-acts"><button class="btn sm pri" data-nsave="${esc(k)}">Save note</button><button class="btn sm" data-ncancel data-going="rnn:${esc(k)}">Cancel</button><span class="small mut">Saved on this page for the agent</span></div></div>` : ''}</div>`;
  }
  const at = (k, label) => `data-line="${esc(k)}" data-label="${esc(String(label || '').slice(0, 80))}"`;
  // the note being typed (plan, revision, Markdown, picture point): a draft as it is typed (draft:rnote), in Send before Save and
  // back after a reload, as a Pages & links note is (r12 audit31 reference 1, questions 4, frame 4)
  const rnote = () => { const d = ctx && ctx.prefs.get('draft:rnote', null); return d && (d.text || '').trim() ? d : null; };
  const typedR = k => { const d = ctx && ctx.prefs.get('draft:rnote', null), bk = ctx && S.note === k && NK().backs.at(ctx, BK, k, S.tgt);
    return d && NK().same(d, k, S.tgt) ? d.text || '' : bk ? bk.text : d && d.a === k ? d.text || '' : ''; };
  const BK = 'draft:rback';  // the notes kit's drafts kept at their own spots (NK().backs)
  // a failed save's words: the typed draft again, or with another note typed, a draft at their own spot (r12 audit39 running 1)
  // the kit's prune as the feed first lands: a typed note a reload cut off from its Save's answer is that saved note (r12 audit42 running 3)
  const prune = () => { const t = NK().prune(ctx, allNotes(), 'draft:rnote', BK); if (t && S.note === t.a) { S.note = ''; S.tgt = null; if (S.reach === t.a) S.reach = ''; } };
  const putBack = d => NK().failed(ctx, BK, d, rnote(), S.note ? {a: S.note, tgt: S.tgt} : null, setR);  // the kit's second-spot rule (r12 audit40)

  /* ---------- a plan revision, read from today's plans/<id>/<v>.html as blocks ---------- */
  const CHROME = 'header.hdr,aside,nav,#popover,#legend,script,style,button,select,textarea,input,noscript,template,svg';
  const BLOCK = /^(P|DIV|SECTION|ARTICLE|MAIN|H[1-6]|UL|OL|LI|TABLE|PRE|FIGURE|IMG|BLOCKQUOTE|DETAILS|SUMMARY|DL|DT|DD|HR|HEADER|FOOTER)$/;
  const pics = {};  // embedded picture -> object URL, shared by every revision so the same picture pairs as unchanged
  const pic = (sha, b64) => pics[sha] || (pics[sha] = URL.createObjectURL(new Blob([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], {type: b64.startsWith('iVBOR') ? 'image/png' : 'image/jpeg'})));
  function parse(html) {
    const doc = new DOMParser().parseFromString(html, 'text/html'), out = [], clean = s => s.replace(/[\s\u0001]+/g, ' ').trim(), T = e => clean(e.textContent);
    let emb = {};  // pictures some plans carry inline, by hash: <img src="" data-embedded="<sha>">
    try { const j = doc.getElementById('embedded-captures'); if (j) emb = JSON.parse(j.textContent); } catch {}
    doc.querySelectorAll(CHROME).forEach(e => e.remove());
    doc.querySelectorAll('br').forEach(b => b.replaceWith('\u0001'));  // a line break starts a new line, as in the mock
    const srcOf = e => { const h = e.getAttribute('data-embedded'), s = (e.getAttribute('src') || '').replace(/^\/annotate\/reviews\/[^/]+\//, '');
      const u = h && emb[h] ? pic(h, emb[h]) : s && !s.startsWith('data:') ? new URL(s, location.origin + ctx.base).href : s.startsWith('data:image/') ? s : '';
      return P.media.sized(u, +e.getAttribute('width'), +e.getAttribute('height')); };  // its published size, so its space is kept while it loads
    const img = e => { const u = srcOf(e); if (u) out.push(['img', u, e.getAttribute('alt') || '']); };
    // a table cell with pictures as the parts Proto.media.blocks gives a Markdown cell: ['t', text] and ['img', src, caption],
    // so a published plan's table draws its pictures as the folder reader does (r12 audit17 reference 5); a figure's caption is its picture's
    const cellParts = c => { if (!c.querySelector('img')) return null; const ps = [];
      (function each(n) { for (const x of n.childNodes) {
        if (x.nodeType === 3) { const t = clean(x.textContent); if (t) ps.push(['t', t]); }
        else if (x.nodeType !== 1 || x.tagName === 'FIGCAPTION') continue;
        else if (x.tagName === 'IMG') { const u = srcOf(x), al = x.getAttribute('alt') || ''; ps.push(u ? ['img', u, al] : ['t', `${al || 'Picture'} (picture not found)`]); }
        else if (x.querySelector('img')) each(x);
        else { const t = clean(x.textContent); if (t) ps.push(['t', t]); } } })(c);
      return ps; };
    (function walk(n) {
      for (const e of n.children) {
        const t = e.tagName;
        if (/^H[1-6]$/.test(t)) { const x = T(e); if (x) out.push(['h', x]); }
        else if (t === 'TABLE') { const rs = [...e.rows].filter(row => [...row.cells].some(c => T(c) || c.querySelector('img'))), r = rs.map(row => [...row.cells].map(T)), cp = rs.map(row => [...row.cells].map(cellParts));
          if (r.length) out.push(['tbl', r.flat().join(' '), r, !!e.querySelector('th'), ...cp.flat().some(Boolean) ? [cp] : []]); }
        else if (t === 'PRE') out.push(['pre', e.textContent.replace(/\n+$/, '')]);
        else if (t === 'IMG') img(e);
        else if (t === 'LI') { const c = e.cloneNode(true); c.querySelectorAll('ul,ol,table,pre').forEach(x => x.remove()); const x = T(c); if (x) out.push(['li', x]); e.querySelectorAll(':scope > ul, :scope > ol').forEach(walk); }
        else if ([...e.children].some(c => BLOCK.test(c.tagName))) walk(e);
        else { e.querySelectorAll('img').forEach(img); e.textContent.split('\u0001').map(clean).filter(Boolean).forEach(x => out.push([t === 'DT' || t === 'SUMMARY' ? 'h' : 'p', x])); }
      }
    })(doc.body);
    return out;
  }
  // a revision is read up to three times: the tunnel answers 502 now and then; a failed read is not kept, so Try again reads it afresh
  const get = (u, n = 3) => fetch(u, {cache: 'no-store'}).then(r => r.ok ? r.text() : Promise.reject(new Error('HTTP ' + r.status)))
    .catch(e => n > 1 ? new Promise(ok => setTimeout(ok, 1500)).then(() => get(u, n - 1)) : Promise.reject(e));
  function need(id, v) {
    const k = id + '~' + v;
    if (blocks[k] || loading[k]) return blocks[k];
    loading[k] = get(`${ctx.base}plans/${encodeURIComponent(id)}/${encodeURIComponent(v)}.html`)
      .then(h => { blocks[k] = parse(h); }, e => { blocks[k] = Object.assign([], {err: e.message}); })
      .then(() => draw());
    return null;
  }
  const retry = (id, v) => { const k = id + '~' + v; delete blocks[k]; delete loading[k]; draw(); };

  /* word diff and block pairing, as in the mock (cycle 6, c W2) */
  function wdiff(a, b) {
    const x = a.split(' '), y = b.split(' '), n = x.length, m = y.length;
    if (n * m > 60000) return esc(b);
    const L = Array.from({length: n + 1}, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = []; let i = 0, j = 0;
    while (i < n && j < m) { if (x[i] === y[j]) { out.push(esc(x[i])); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) out.push(`<del>${esc(x[i++])}</del>`); else out.push(`<ins>${esc(y[j++])}</ins>`); }
    while (i < n) out.push(`<del>${esc(x[i++])}</del>`); while (j < m) out.push(`<ins>${esc(y[j++])}</ins>`);
    return out.join(' ');
  }
  const wset = s => new Set(String(s).toLowerCase().split(/\W+/).filter(Boolean));
  const alike = (p, q) => { const a = wset(p), b = wset(q); let c = 0; a.forEach(w => b.has(w) && c++); return c / Math.max(1, a.size, b.size); };
  function alignBlocks(A, B) {
    const key = b => b[0] + '\u0001' + b[1], x = A.map(key), y = B.map(key), n = x.length, m = y.length, out = [];
    // pair only the middle that differs: long plans (the car catalog) change a few paragraphs between equal starts and ends
    let s0 = 0, e0 = 0;
    while (s0 < n && s0 < m && x[s0] === y[s0]) s0++;
    while (e0 < n - s0 && e0 < m - s0 && x[n - 1 - e0] === y[m - 1 - e0]) e0++;
    const mn = n - s0 - e0, mm = m - s0 - e0, ys = new Set(y.slice(s0, m - e0)), xs = new Set(x.slice(s0, n - e0));
    const L = mn * mm > 4e6 ? null : Array.from({length: mn + 1}, () => new Uint16Array(mm + 1));
    if (L) for (let i = mn - 1; i >= 0; i--) for (let j = mm - 1; j >= 0; j--) L[i][j] = x[s0 + i] === y[s0 + j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    // shortcut: a middle too long for the table pairs greedily by exact match; fine while revisions edit a few spots
    const dropA = (i, j) => L ? L[i + 1 - s0][j - s0] >= L[i - s0][j + 1 - s0] : !ys.has(x[i]) || xs.has(y[j]);
    let ga = [], gb = [];
    const txt = b => b[0] === 'img' ? b[2] : b[1];
    const flush = () => { let bi = 0;
      for (const a of ga) { let best = -1, bs = 0.4;
        for (let t = bi; t < gb.length; t++) { if (A[a][0] !== B[gb[t]][0]) continue; const s = alike(txt(A[a]), txt(B[gb[t]])); if (s > bs) { bs = s; best = t; } }
        if (best < 0) { out.push({k: 'del', a}); continue; }
        for (let t = bi; t < best; t++) out.push({k: 'add', b: gb[t]});
        out.push({k: 'chg', a, b: gb[best]}); bi = best + 1; }
      for (let t = bi; t < gb.length; t++) out.push({k: 'add', b: gb[t]});
      ga = []; gb = []; };
    let i = 0, j = 0;
    for (; i < s0; i++, j++) out.push({k: 'same', a: i, b: j});
    while (i < n - e0 && j < m - e0) { if (x[i] === y[j]) { flush(); out.push({k: 'same', a: i++, b: j++}); } else if (dropA(i, j)) ga.push(i++); else gb.push(j++); }
    while (i < n - e0) ga.push(i++); while (j < m - e0) gb.push(j++); flush();
    for (; i < n; i++, j++) out.push({k: 'same', a: i, b: j});
    return out;
  }

  const untag = t => t.replace(/^[A-Za-z0-9][\w.-]{3,}:\s*/, '');  // a workstream name before the title is a worker's, not his
  /* a task a plan names reads "title · bead id · state", coloured by its state */
  const beadIn = h => h.replace(/\b(?:FLD|RBX|agent-annotate)-[a-z0-9]{3,6}(?:\.\d+)*\b/g, id => { const b = D.beads[id]; if (!b) return id;
    const t = untag(b[0]), cut = t.length > 40 ? t.slice(0, 38).trimEnd() + '…' : t;
    return `<button class="rf-bd lk st-${BST[b[1]] || 'none'}" data-task="${id}" title="Open its task: ${esc(t)}"><i class="dot"></i>${esc(cut)} · <code>${id}</code> · ${esc(b[1])}</button>`; });

  /* pictures open full size at 25-100% of the screen width, each remembering its own; the default comes from the settings menu */
  const ZS = [25, 50, 75, 100], zOf = k => P.media.zoom(k);  // by the picture's key (Proto.media.pk)
  // the caption line every document reader shares (Proto.media, with Questions): "Picture N · caption · 25-100% · ⤢ Full size"
  let picN = 0;  // pictures numbered in reading order, from 1 in each document the viewer draws
  const zoomBar = (k, src, cap, n) => { const za = ` data-zk="${esc(k)}"`;
    return `<figcaption class="qcap">${P.media.line(P.media.label(n), cap ? esc(P.media.bare(n, cap)) : '',P.media.ctl(zOf(k), src, ` data-zoom="${zOf(k)}"${za}`, za))}</figcaption>`; };
  function zoomView() {
    const f = S.full;
    if (!f) return '';
    return `<div class="zoomv" role="dialog" aria-modal="true" aria-label="Full-size picture"><div class="zbar"><b class="small">${esc(cutq(f.cap || 'Picture'))}</b><span class="seg">${ZS.map(z => `<button data-zoom="${z}" data-zk="${esc(f.k)}" aria-pressed="${z === f.z}">${z}%</button>`).join('')}</span><span class="small mut hide-ph">of the screen width · tap a spot to write a note · <kbd>Esc</kbd> closes</span><span class="spacer"></span><button class="btn sm" data-zclose>Close</button></div>
      <div class="qpinwrap pic" ${at(f.k, 'Picture: ' + f.cap)} style="width:${f.z}vw"><img src="${esc(f.src)}" alt="${esc(f.cap || 'Picture')}">${spots(f.k)}</div>
      <div class="zn">${noteList(f.k, true)}</div></div>`;
  }

  // one block: heading, paragraph, list line, code, table or picture; `inner` replaces the text (diff marks)
  function block(b, k, inner, tag) {
    const [kind, t, x, hd] = b, tg = tag || '', a = at(k, kind === 'img' ? 'Picture: ' + x : kind === 'tbl' ? 'Table: ' + x[0].join(' · ') : t);
    // each body row takes its own note (key <table>~r<n>); the header row notes the whole table
    const rk = ri => ri === 0 && hd ? k : `${k}~r${ri}`;
    // a picture in a table cell: Proto.media's figure; its own key (row and order in the row) gives it its title, size and
    // point notes, inline and in Full size alike, so two of one file in a row stay apart (r12 audit17 #2, audit18 reference 1)
    const cpic = r => (p, j) => { const pk = P.media.pk(r, j), z = zOf(pk), za = ` data-zk="${esc(pk)}"`;
      return P.media.fig(p[1], p[2], ++picN, z, ` data-zoom="${z}"${za}`, za, ` data-pk="${esc(pk)}" ${at(pk, 'Picture: ' + (p[2] || ''))}`).replace(/^<figure[^>]*>/, f => f + pin(pk)); };
    const rowPics = (ri, r) => Array.from({length: b[4] && b[4][ri] ? b[4][ri].flat().filter(p => p && p[0] === 'img').length : 0}, (_, j) => P.media.pk(r, j + 1));
    const body = kind === 'tbl' ? `<div class="tblw" style="--c:${Math.max(...x.map(r => r.length))}" ${a}>${hd ? '' : pin(k)}<table>${x.map((r, ri) => `<tr ${ri === 0 && hd ? '' : at(rk(ri), 'Row: ' + r.join(' · '))}>${r.map((c, ci) => ri === 0 && hd ? `<th>${ci ? '' : pin(k)}${P.media.cell(b[4], ri, ci, c, esc, cpic(k))}</th>` : `<td>${ci ? '' : pin(rk(ri))}${P.media.cell(b[4], ri, ci, c, s => beadIn(esc(s)), cpic(rk(ri)))}</td>`).join('')}</tr>`).join('')}</table>${tg}</div>${x.map((_, ri) => [ri === 0 && hd ? '' : noteList(rk(ri)), ...rowPics(ri, rk(ri)).map(pk => noteList(pk))].join('')).join('')}`
      : kind === 'img' ? (n => `<figure ${a} data-pk="${esc(k)}">${pin(k)}<span class="qpinwrap"><img src="${esc(t)}"${P.media.wh(t)} alt="${esc(x || 'Picture')}" data-zcap="${esc(P.media.title(n, x))}" loading="lazy">${spots(k)}</span>${zoomBar(k, t, x, n)}${tg}</figure>`)(++picN)
      : kind === 'pre' ? `<div class="rf-code" ${a}>${pin(k)}${P.media.code(t)}${tg}</div>`
      : `<${kind === 'h' ? 'h4' : 'p'} class="${kind === 'li' ? 'li' : ''}" ${a}>${pin(k)}${beadIn(inner || esc(t))}${tg}</${kind === 'h' ? 'h4' : 'p'}>`;
    return body + noteList(k);
  }

  /* ---------- the list ---------- */
  function topicHead(t, n) {
    const real = D.topics.includes(t), others = D.topics.filter(x => x !== t && x !== 'Unsorted');
    if (S.trn === t) return `<div class="r8gh">${ico('plan')}<input type="text" id="rf-trn" value="${esc(t)}" aria-label="New name for the topic ${esc(t)}"><button class="btn sm pri" data-trnsave="${esc(t)}">Save</button><button class="ib" data-trn="" title="Cancel" aria-label="Cancel renaming">${ico('x')}</button></div>`;
    return `<div class="r8gh">${ico('plan')}<span class="gt">${esc(t)}</span><span class="n">${n}</span><span class="spacer"></span>${real ? `<button class="tact" data-trn="${esc(t)}" title="Rename this topic">${ico('edit')}<span>Rename</span></button><button class="tact" data-tmerge="${esc(t)}" aria-expanded="${S.tmerge === t}" title="Combine this topic with another: its plans move into that topic, and this one goes away">${ico('combine')}<span>Combine</span></button>` : ''}
      ${S.tmerge === t ? `<div class="pop" role="menu"><div class="small mut">Combine with… its ${pl(n, 'plan moves', 'plans move')} into</div>${others.map(x => `<button role="menuitem" data-tmergeto="${esc(x)}">${esc(x)}</button>`).join('') || '<div class="small mut">No other topic yet</div>'}</div>` : ''}</div>`;
  }
  const stPill = s => `<span class="rf-st ${s}" title="${esc(SN[s][1])}"><i></i>${SN[s][0]}</span>`;
  const chg = '<span class="rf-chd" role="img" aria-label="Changed since you last looked" title="Changed since you last looked"></span>';  // the mock's small orange dot
  const row = r => r.later ? `<button class="r8row later" aria-disabled="true" title="Comes later: ${esc(r.m)}">${ico(r.kind)}<span class="t">${esc(r.t)}</span><span class="s"><span class="rf-st ref"><i></i>Later</span></span><span class="m">${esc(r.m)}</span></button>`
    : `<button class="r8row" data-ref="${esc(r.id)}" aria-pressed="${S.sel === r.id}">${ico(r.kind)}<span class="t">${esc(r.t)} ${r.ch ? chg : ''}</span><span class="s">${stPill(r.st)}</span><span class="m">${esc(r.m)}</span></button>`;

  function stepKinds(s) {
    return [s.ai ? ['ai', 'AI agent', 'An AI agent does this step'] : s.t === 'script' ? ['code', 'Script', 'A saved script the workflow calls'] : s.t === 'rawscript' ? ['code', 'Inline code', 'A few lines of code kept inside the workflow'] : /loop/.test(s.t) ? ['loop', 'Loop', 'Repeats the steps under it'] : /branch/.test(s.t) ? ['branch', 'Branch', 'Takes one of the paths under it'] : ['code', s.t || 'Step', ''],
      ...(s.wait ? [/\byour\b/i.test(s.n) ? ['hand', 'Waiting for you', 'Stops here until you answer'] : ['mac', 'Hands to a Mac', 'Hands the work to a Mac and waits for its answer']] : []),
      ...(s.stop ? [['branch', 'Can end the run here', 'Ends the run early when its check says so']] : [])];
  }
  const MK = {ok: ['ok', 'Passed'], fail: ['fail', 'Failed'], skipped: ['skp', 'Skipped'], none: ['none', 'Did not run']};
  const mark = (s, what) => { const [c, t] = MK[s] || MK.none; return `<span class="sm9 ${c}" role="img" aria-label="${esc(t + ' ' + what)}" title="${esc(t + ' ' + what)}">${c === 'ok' ? ico('tick') : c === 'fail' ? ico('x') : ''}</span>`; };
  function ftree(ss, k, last, inner) {
    return `<ol class="ftree">${ss.map(s => { const kk = k ? `${k}~${s.id}` : '';
      const m = inner ? '<span></span>' : last ? mark(s.st || 'none', 'last run') : mark('none', 'yet: this workflow has not run');
      return `<li><div class="fs9" ${kk ? at(kk, 'Step: ' + s.n) : ''}>${m}<span class="nm">${kk ? pin(kk) : ''}${esc(s.n)}</span><span class="kd">${stepKinds(s).map(([i, l, t]) => `<span class="kpill${i === 'ai' ? ' ai' : i === 'hand' ? ' wait' : ''}" title="${esc(t)}">${ico(i)}${esc(l)}</span>`).join('')}</span></div>${kk ? noteList(kk) : ''}
        ${s.sub ? `<div class="fgrp">${ico('loop')}Each round</div>${ftree(s.sub, k, last, true)}` : ''}
        ${(s.br || []).map(([l, b, taken]) => `<div class="fgrp${taken ? ' taken' : ''}">${ico('branch')}${esc(l)}${taken ? ' · taken last run' : ''}</div>${b.length ? ftree(b, k, last, true) : '<p class="small mut rf-none">nothing: goes on to the next step</p>'}`).join('')}</li>`; }).join('')}</ol>`;
  }
  const lastRun = f => f.last ? `Last run ${esc(dm(f.last.at))}, ${esc(f.last.at.slice(11))} · ${f.last.ok ? 'passed' : 'failed'} · took ${pl(f.last.s, 'second', 'seconds')}${f.queued ? ` · ${pl(f.queued, 'run', 'runs')} waiting their turn` : ''}` : 'Not run yet';
  const failTree = (f, k) => f.fail.length ? `<div class="fgrp rf-failg">If any step fails</div>${ftree(f.fail, k, false, true)}` : '';
  function flowRow(r) {
    const f = r.f, op = S.fx.has(r.id);
    return `<div class="r9fl"><button class="chev" data-fx="${esc(r.id)}" aria-expanded="${op}" title="${op ? 'Hide' : 'Show'} its steps" aria-label="${op ? 'Hide' : 'Show'} the steps of ${esc(f.t)}">${ico('chev')}</button>${row(r)}</div>${op ? `<div class="r9fx"><p class="small mut">${lastRun(f)}</p>${ftree(f.steps, '', !!f.last)}${failTree(f, '')}</div>` : ''}`;
  }

  function list() {
    const R = rows(), q = S.q.toLowerCase();
    const hit = r => !q || (r.t + ' ' + r.m + ' ' + (r.s || '')).toLowerCase().includes(q);
    const inSt = r => S.sec === 'all' || r.st === S.sec, inK = r => !S.kind || r.kind === S.kind;
    const shown = R.filter(r => hit(r) && inSt(r) && inK(r));
    const stN = s => R.filter(r => hit(r) && inK(r) && (s === 'all' || r.st === s)).length;
    const kN = k => R.filter(r => hit(r) && inSt(r) && r.kind === k).length;
    // topics first (the mock's left column), then the kinds in their chip order
    const KO = [...Object.keys(KN), 'decision'], o = g => g[0] === 't' ? (g === 't:Plans' ? 99 : D.topics.indexOf(g.slice(2))) : 100 + KO.indexOf(g.slice(2));
    const gs = [...new Set(shown.map(r => r.g))].sort((a, b) => o(a) - o(b));
    const nch = R.filter(r => r.ch).length;
    const kinds = Object.keys(KN).filter(k => R.some(r => r.kind === k));  // FastLane Drive has no app text
    const bar = `<div class="r8bar"><input type="search" id="rf-q" placeholder="Find a plan, checklist, design or workflow" aria-label="Find in Reference" value="${esc(S.q)}">
      <span class="rf-chips" role="group" aria-label="State">${['all', 'prop', 'ok', 'ref'].map(s => `<button class="chipb" data-sec="${s}" aria-pressed="${S.sec === s}" title="${s === 'all' ? 'Every item' : esc(SN[s][1])}">${s === 'all' ? 'All' : SN[s][0]} <span class="n">${stN(s)}</span></button>`).join('')}</span>
      <span class="sep" aria-hidden="true"></span><span class="rf-chips" role="group" aria-label="Kind">${kinds.map(k => `<button class="chipb" data-kind="${k}" aria-pressed="${S.kind === k}" title="Only ${KN[k].toLowerCase()}">${ico(k)}${KN[k]} <span class="n">${kN(k)}</span></button>`).join('')}</span>
      <span class="spacer"></span><span class="small mut rf-chl">${nch ? `${chg} ${pl(nch, 'item changed', 'items changed')} since you last looked` :'Nothing changed since you last looked'}</span></div>
      <div class="rf-qdoc" role="group" aria-label="The review document"><span class="small mut">This version's review document:</span><button class="chipb" data-qview="doc" title="The whole document, each question at its evidence">${ico('doc')}Document</button><button class="chipb" data-qview="list" title="Only the question cards, with their evidence">${ico('list')}Cards only</button></div>`;
    const lst = gs.length ? `<div class="r8list">${gs.map(g => { const rs = shown.filter(r => r.g === g);
      return `<div class="r8g">${g[0] === 't' ? topicHead(g.slice(2), rs.length) : `<div class="r8gh">${ico(g === 'k:decision' ? 'plan' : g.slice(2))}<span class="gt">${KG[g.slice(2)]}</span><span class="n">${rs.length}</span></div>`}${(g === 'k:decision' && !q && !S.open.has(g) ? rs.slice(0, 6) : rs).map(r => r.kind === 'flow' ? flowRow(r) : row(r)).join('')}${g === 'k:decision' && !q && rs.length > 6 ? `<button class="lk small rf-more" data-fold="${g}">${S.open.has(g) ? 'Show the first 6' : `Show all ${rs.length}`}</button>` : ''}</div>`; }).join('')}</div>` : '<p class="mut">Nothing matches.</p>';
    return bar + lst;
  }

  /* ---------- Markdown as blocks: the one reader, shared with Pages & links (Proto.media) ---------- */
  const mdBlocks = t => P.media.blocks(t);

  /* ---------- the go-live checklist: one row per item, filter chips as on GitHub's issue list ---------- */
  const CM = {done: ['ok', 'Done', 'done'], 'in progress': ['in', 'In progress', 'progress'], 'not started': ['todo', 'Not started', 'none'], blocked: ['blocked', 'Blocked', 'blocked'],
    closed: ['ok', 'Task closed', 'done'], open: ['todo', 'Task open', 'none']};
  // blocked carries the mock's slash, so it reads apart from an orange dot of colour alone
  const cm = (s, pre = '') => { const [c, t] = CM[s] || ['todo', s]; return `<span class="sm9 ${c}" role="img" aria-label="${esc(pre + t)}" title="${esc(pre + t)}">${c === 'ok' ? ico('tick') : c === 'blocked' ? '<svg class="pi" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 11.5l7-7"/></svg>' : ''}</span>`; };
  function checklistHtml() {
    const cl = D.checklist, by = {};
    cl.items.forEach(r => by[r[2]] = (by[r[2]] || 0) + 1);
    const whoOf = w => /^Chang\b/.test(w) ? 'You' : /unassigned/i.test(w) ? 'No one yet' : 'An agent', pfOf = p => p === 'Shared' ? 'Both' : p, bi = b => D.beads[b];
    const val = {pf: r => pfOf(r[0]), st: r => r[2], who: r => whoOf(r[3]), bd: r => (bi(r[4]) || [])[1] || 'none'};
    const G = [['pf', 'Platform', ['iOS', 'Android', 'Both']], ['st', 'State', ['blocked', 'in progress', 'not started', 'done']],['who', 'Who', ['You', 'An agent', 'No one yet']], ['bd', 'Its task', ['open', 'in progress', 'blocked', 'closed']]];
    const on = g => G.find(x => x[0] === g)[2].filter(v => S.clf.has(g + '~' + v)), pass = (r, skip) => G.every(([g]) => g === skip || !on(g).length || on(g).includes(val[g](r)));
    const shown = cl.items.map((r, i) => [r, i]).filter(([r]) => pass(r)), nOf = (g, v) => cl.items.filter(r => pass(r, g) && val[g](r) === v).length;
    const lab = (g, v) => g === 'st' ? `${cm(v)}${CM[v][1]}` : g === 'bd' ? `${cm(v)}${v[0].toUpperCase() + v.slice(1)}` : esc(v);
    const chips = `<div class="r9chips" role="group" aria-label="Filter the checklist">${G.map(([g, gl, vs]) => `<span class="cg"><span class="cgl">${gl}</span>${vs.map(v => { const n = nOf(g, v), p = S.clf.has(g + '~' + v);
        return `<button class="chipb" data-clf="${g}~${esc(v)}" aria-pressed="${p}"${!n && !p ? ' disabled' : ''} title="${p ? 'Stop filtering by' : 'Show only'} ${esc(gl.toLowerCase())}: ${esc(v)}">${lab(g, v)}<span class="n">${n}</span></button>`; }).join('')}</span>`).join('')}
      ${S.clf.size ? `<span class="small"><b>${pl(shown.length, 'item', 'items')} shown</b> of ${cl.items.length} · <button class="lk small" data-clf="">Clear filters</button></span>` : ''}</div>`;
    const crow = ([[pf, it, st, who, bead], i]) => { const b0 = bi(bead), t = b0 && untag(b0[0]), k = 'chk:' + i;
      // its task reads title · bead id · state, as on a plan's task lines (#46, #91)
      return `<div class="cl9" ${at(k, it)}>${cm(st)}<span class="tx">${pin(k)}${esc(it)}<span class="small mut rf-task">${bead ? `${esc(t ? (t.length > 70 ? t.slice(0, 68).trimEnd() + '…' : t) : 'not on the board')} · <button class="pl9 bid9" ${b0 ? `data-task="${esc(bead)}" title="Its task: ${esc(t)} · ${esc(b0[1])}. Opens it in Running"` : 'disabled title="Not on the board"'}>${cm(b0 ? b0[1] : 'none', 'Task ')}${esc(bead)}</button> · ${esc(b0 ? b0[1] : 'unknown')}` : 'no task'}</span></span>
        <span class="pl"><span class="pl9 pf" title="Platform">${esc(pfOf(pf))}</span><span class="pl9 who9${whoOf(who) === 'You' ? ' you' : ''}" title="Who does it">${whoOf(who)}</span></span></div>${noteList(k)}`; };
    const COL = {done: 'var(--st-done)', 'in progress': 'var(--st-progress)', 'not started': 'var(--st-none)', blocked: 'var(--st-blocked)'};
    return `<div class="rf-chart" ${at('chk:chart', 'The checklist chart')}>${pin('chk:chart')}<b>${pl(cl.items.length, 'item', 'items')}</b><span class="prog2" role="img" aria-label="${Object.entries(by).map(([s, n]) => `${n} ${s}`).join(', ')}">${Object.entries(by).map(([s, n]) => `<i style="flex:${n};background:${COL[s]}" title="${n} ${s}"></i>`).join('')}</span>
      <span class="rf-legend">${Object.entries(by).map(([s, n]) => `<span>${cm(s)}${n} ${esc(s)}</span>`).join('')}</span><span class="small mut">from the plan of ${esc(dm(cl.when))}</span></div>${noteList('chk:chart')}
      ${chips}<div class="chkl">${shown.map(crow).join('') || '<p class="mut">No item matches these filters.</p>'}</div>`;
  }

  /* ---------- the opened entry, under the list ---------- */
  function planView(p) {
    const n = p.revs.length, last = n - 1, cur = S.rv[p.id] != null ? S.rv[p.id] : last, k = 'ref:' + p.id;
    const B = need(p.id, p.revs[cur][0]), A = cur === last && n > 1 ? need(p.id, p.revs[last - 1][0]) : [];
    const isCheck = D.checklist && p.id === D.checklist.plan;
    let doc, csum = '';
    if (!B || !A) doc = '<p class="mut">Reading this revision…</p>';
    else if (B.err) doc = `<p class="rf-err">Revision ${cur + 1} could not be read just now (${esc(B.err)}). <button class="btn sm" data-retry="${esc(p.revs[cur][0])}">Try again</button></p>`;
    else {
      const v = p.revs[cur][0], key = i => `${k}~${v}~${i}`, mk = S.marks && cur === last && n > 1 && !A.err;  // no marks against a revision that failed to read
      if (mk) {
        const al = alignBlocks(A, B), nk = x => al.filter(y => y.k === x).length, when = `in revision ${n}`, tag = w => ` <span class="rf-tag">${w} ${when}</span>`;
        csum = `${pl(nk('chg'), 'paragraph', 'paragraphs')} changed · ${nk('add')} added · ${nk('del')} removed`;
        doc = al.map(x => x.k === 'same' ? block(B[x.b], key(x.b))
          : x.k === 'chg' ? block(B[x.b], key(x.b), ['img', 'tbl', 'pre'].includes(B[x.b][0]) ? '' : wdiff(A[x.a][1], B[x.b][1]), tag('changed'))
          : x.k === 'add' ? block(B[x.b], key(x.b), ['img', 'tbl', 'pre'].includes(B[x.b][0]) ? '' : `<ins>${esc(B[x.b][1])}</ins>`, tag('added'))
          : `<p><del>${esc(A[x.a][0] === 'img' ? 'Picture: ' + (A[x.a][2] || '') : A[x.a][0] === 'tbl' ? 'Table: ' + A[x.a][2][0].join(' · ') : A[x.a][1])}</del>${tag('removed')}</p>`).join('');
      } else doc = B.map((b, i) => block(b, key(i))).join('') || '<p class="mut">This revision has no text.</p>';
    }
    const vlist = n > 1 ? `<nav class="vlist" aria-label="Revisions"><h5>${pl(n, 'revision', 'revisions')}</h5>${p.revs.map((r, i) => [r, i]).reverse().map(([[v, ts, label], i]) =>
      `<button class="vrow" data-rv="${i}" aria-current="${i === cur}"><b>Revision ${i + 1} · ${esc(dm(ts))}${i === last ? ' · newest' : ''}</b><span>${esc(i === last && csum ? csum : label || '')}</span></button>`).join('')}</nav>` : '';
    const revbar = n > 1 ? `<div class="revbar"><b>Revision ${cur + 1} of ${n}</b>${cur === last ? A && A.err ? `<span>revision ${n - 1} could not be read just now, so nothing is marked</span><button class="lk small" data-retry="${esc(p.revs[last - 1][0])}">Try again</button>` : `<span>${S.marks ? `${csum ? csum + ', ' : ''}marked word by word against revision ${n - 1}: <del>struck</del> words left, <ins>marked</ins> words came in` : 'marks hidden'}</span><button class="lk small" data-marks>${S.marks ? 'Hide marks' : 'Show marks'}</button>` : `<span>an earlier revision, as it read</span><button class="lk small" data-rv="${last}">Back to the newest</button>`}</div>` : '';
    const text = `<div class="${vlist ? 'r8v' : ''}"><div><div class="doc">${doc}</div></div>${vlist}</div>`;
    const topics = D.topics.filter(t => t !== 'Unsorted');
    const st = stOf(p);
    return `<div class="rf-acts rf-vh">${ico(p.kind)}<b class="rf-vt">${esc(p.t)}</b>${stPill(st)}<span class="spacer"></span>
        <button class="ib" data-link="${esc(p.id)}" title="Copy a link to this item" aria-label="Copy a link to this item">${ico('link')}</button></div>
      ${isCheck ? checklistHtml() + `<details class="rf-det"${S.det ? ' open' : ''}><summary>The checklist plan as written, with its ${pl(n, 'revision', 'revisions')}</summary>${revbar}${text}</details>` : revbar + text}
      ${foot(k, p.kind === 'plan' ? `<label class="small mut rf-topic">Topic <select data-move="${esc(p.id)}" aria-label="Topic"><option${p.topic === 'Unsorted' ? ' selected' : ''}>Unsorted</option>${topics.map(t => `<option${t === p.topic ? ' selected' : ''}>${esc(t)}</option>`).join('')}<option value="__new">New topic…</option></select></label>` : '',
        `Click any line, table, picture${isCheck ? ', row or the chart' : ''} or select words to write a note on them. To ask for another version, say so in a note.`)}`;
  }
  // the plan footer, as in the mock: a note, Approve, its topic (where it is filed shows in its pill)
  const foot = (k, topic, hint) => `${noteList(k + '~all')}<div class="rf-acts"><button class="btn sm" data-note="${esc(k)}~all">${ico('note')}Write a note</button>
      <button class="btn sm${S.appr.has(k) ? ' rec' : ''}" data-appr="${esc(k)}" title="Approve it as a whole; goes with your next Send">${S.appr.has(k) ? '✓ Approved · Undo' : 'Approve'}</button>
      ${topic}<span class="spacer"></span><span class="small mut">${hint}</span></div>`;
  // a project file the mock files under Reference: Markdown as text, sheets as tables, each line and row open to a note
  // an audit as a findings register, as the mock shows Rebex's etching audit: what was screened, the conclusion, each finding with its proof.
  // A project file, not the page's findings: no Reopen (main's findings route takes the page's own); a note on a finding reaches the agent
  function findView(x) {
    const b = x.find, k = 'ref:' + x.id, seen = b.items.filter(f => f.state === 'Rebex mark seen').length;
    const items = b.items.map((f, i) => { const fk = `${x.id}~${i}`, op = (i === 0) !== S.open.has('fd:' + fk);
      return `<div class="grp"><div class="rf-fh"><button class="fold" data-fold="fd:${esc(fk)}" aria-expanded="${op}">${esc(f.label)}</button><span class="tag${f.state === 'No Rebex mark' ? ' high' : ''}">${esc(f.state)}</span></div>
        ${op ? `${block(['p', f.text], `${k}~f~${i}`)}${f.src ? `<div class="figs">${block(['img', f.src, 'Proof: ' + f.label], `${k}~f${i}`)}</div>` : ''}
        <div class="rf-acts small"><span class="grow mut">Proof file: ${esc(f.file)} · fingerprint ${esc(f.sha)} · the original is kept unchanged; this is a copy</span><button class="lk small" data-copy="${esc(f.file)}" data-what="Path">Copy path</button></div>` : ''}</div>`; }).join('');
    return `<div class="rf-acts rf-vh">${ico(x.kind)}<b class="rf-vt">${esc(x.t)}</b>${stPill(stOf(x))}<span class="small mut">${esc(x.from)} · audited ${esc(dm(b.when))} · read-only here</span><span class="spacer"></span><button class="ib" data-link="${esc(x.id)}" title="Copy a link to this item" aria-label="Copy a link to this item">${ico('link')}</button></div>
      <div class="tiles">${b.screened.map(([n, w]) => `<div><b>${n.toLocaleString()}</b><span>${esc(w)} screened</span></div>`).join('')}<div><b>${b.items.length}</b><span>findings, ${seen} with the Rebex mark</span></div></div>
      <p ${at(k + '~c', 'Conclusion')}>${pin(k + '~c')}<b>Conclusion:</b> ${esc(b.conclusion)}</p>${noteList(k + '~c')}
      <p class="small"><b>Timeline:</b> audited ${esc(b.when)} · ${b.untouched ? 'no original photo or catalog choice changed' : 'originals changed'}</p>
      ${items}<details class="ddet"><summary>${pl(b.limits.length, 'limit', 'limits')} of this audit</summary><ul>${b.limits.map(l => `<li>${esc(l)}</li>`).join('')}</ul></details>
      ${foot(k, '', 'Click a finding, its proof or the conclusion to write a note on it')}`;
  }
  const head = x => `<div class="rf-acts rf-vh">${ico(x.kind)}<b class="rf-vt">${esc(x.t)}</b>${stPill(stOf(x))}<span class="small mut">${esc(x.m || x.from)} · read-only here</span><span class="spacer"></span><button class="ib" data-link="${esc(x.id)}" title="Copy a link to this item" aria-label="Copy a link to this item">${ico('link')}</button></div>`;
  // the app's text library, as the mock's pairs view: Needs you first, 20 a group; a choice is a draft until Send writes it to api/copy.
  // No Hold back: holding a line back is the agent's (held_note); he says why in a note on it
  // classic's Text style choices (library.js toolbarHtml: Text, Heading 1-3), saved as its Quill header 1-3
  const RTE = [['formatBlock:p', 'Text', 'Text'], ['formatBlock:h1', 'H1', 'Heading 1'], ['formatBlock:h2', 'H2', 'Heading 2'], ['formatBlock:h3', 'H3', 'Heading 3'],
    ['bold', '<b>B</b>'], ['italic', '<i>I</i>'], ['underline', '<u>U</u>'], ['strikeThrough', '<s>S</s>'], ['formatBlock:blockquote', 'Quote'], ['insertUnorderedList', '• List'], ['insertOrderedList', '1. List'], ['createLink', 'Link'], ['undo', '↶ Undo'], ['redo', '↷ Redo']];
  const CST = {ok: '✓ Approved', old: 'Earlier wording chosen', edit: 'Edited'};
  // a choice keeps what api/copy needs from the line it was made on (reference.py: block, latest revision, the earlier one) and its own
  // request id, so a Send that wrote it and then failed writes the same revision again, never a second one (copy_state request_id)
  const cpChoice = (ck, st, html) => { const l = cpLine(ck);
    return {st, ...(html != null ? {html} : {}), b: l[5], r: l[6], e: l[7], rq: crypto.randomUUID()}; };
  // what classic's Library posts for the same click (library.js approve, restore, save): the same route and body, written by Send
  const cpWrite = s => ctx.api(`api/copy/${encodeURIComponent(s.b)}/${{ok: 'approve', old: 'restore', edit: 'revisions'}[s.st]}`,
    s.st === 'ok' ? {revision_id: s.r, request_id: s.rq} : s.st === 'old' ? {revision_id: s.e, base_revision: s.r, request_id: s.rq}
      : {delta: delta(s.html), base_revision: s.r, request_id: s.rq}, undefined, true);
  // Send's write: an edit refused for a newer revision (classic's 409) opens again with his words and the notice; Save then replaces it
  const cpSend = (s, ck) => cpWrite(s).catch(async e => {
    if (s.st === 'edit' && /newer revision/.test(e.message)) { S.cp.delete(ck); keepDrafts(); S.cpEd = ck; ctx.prefs.set('draft:rcped', {ck, r: s.r, html: s.html}); await cpFetch(ck); draw(); }
    // an approve or restore refused the same way: the choice was made on wording that is no longer the latest, so it goes,
    // the line reads the newer wording, and Send says so (classic's approve hint: "A newer version arrived. Read it, then approve.")
    else if (/newer revision/.test(e.message)) { S.cp.delete(ck); keepDrafts();
      try { D = await ctx.data('reference', true); unsort(); } catch { /* the next open reads it */ } draw();
      throw Object.assign(new Error(`A newer version of this text arrived, so your ${s.st === 'ok' ? 'approval' : 'choice of the earlier wording'} was not sent. Read it in Reference, then choose again. Nothing was sent`), {notice: true}); }
    throw e; });
  // classic's newer-revision notice (library.js STALE_NOTE) and its check: the latest revision, read from api/copy as classic's loadCopy
  // does at Save and every 8 s while the editor is open, against the one the editor opened on
  const STALE = 'A newer version was saved while you were editing. Save replaces it with your text; Cancel loads the newer version.';
  const cpLine = ck => { const m = /^ref:(.+)~c~(\d+)$/.exec(ck); return (m && ((xOf(m[1]) || {}).copy || [])[+m[2]]) || []; };
  const cpNow = {};  // block -> its latest revision read since the data: {id, ops}
  const cpNewest = ck => { const l = cpLine(ck); return (cpNow[l[5]] || {}).id || l[6]; };
  const cpStale = ck => { const d = cpDraft(); return d.ck === ck && !!d.r && cpNewest(ck) !== d.r; };
  async function cpFetch(ck) {
    const b = cpLine(ck)[5], c = await ctx.api('api/copy').catch(() => null), rv = ((c && c.blocks || []).find(x => x.id === b) || {}).revisions;
    if (rv && rv.length) cpNow[b] = {id: rv[rv.length - 1].id, ops: (rv[rv.length - 1].delta || {}).ops || []};
  }
  // the poll: with nothing typed the editor shows the newer revision; with words typed they stay and the notice shows
  let cpT = 0;  // the poll's timer, running only while an editor is open (classic's checkCopy, every 8 s)
  async function cpCheck() {
    const ck = S.cpEd;
    if (!ck) { clearInterval(cpT); cpT = 0; return; }
    if (!here() || document.hidden || !cpDraft().r) return;
    await cpFetch(ck);
    if (ck !== S.cpEd || !cpStale(ck)) return;
    if (cpTyped(ck) == null) { const f = document.activeElement && document.activeElement.matches('.rf-rte');
      ctx.prefs.set('draft:rcped', {ck, r: cpNewest(ck)}); draw(); const t = f && el.querySelector('.rf-rte'); if (t) t.focus(); }
    else { const n = el.querySelector('.rf-cpst'); if (n) n.textContent = STALE; }
  }
  async function cpSave(ck) {
    const t = el.querySelector('.rf-rte'), seen = cpStale(ck) ? cpNewest(ck) : null;
    if (t) cpPut(t.innerHTML);
    await cpFetch(ck);
    const now = cpNewest(ck), was = S.cp.get(ck);
    if (cpStale(ck) && now !== seen) { draw(); return; }  // a newer revision he has not been told of: the notice, and nothing saved
    S.cp.set(ck, {...cpChoice(ck, 'edit', rich(cpDraft().html || '')), r: now}); S.cpEd = ''; ctx.prefs.set('draft:rcped', null); draw();
    ctx.toast('Edit saved', {going: 'cp:' + ck, undo: () => { was ? S.cp.set(ck, was) : S.cp.delete(ck); draw(); }});
  }
  // a revision's Quill document as the editor's tags, the inverse of delta(): what classic's editor shows, as it shows it
  function fromDelta(ops) {
    let out = '', line = '', list = '';
    const IN = [['underline', 'u'], ['strike', 's'], ['italic', 'i'], ['bold', 'b']];
    for (const o of ops || []) { if (typeof o.insert !== 'string') continue;
      const a = o.attributes || {}, parts = o.insert.split('\n');
      parts.forEach((s, i) => {
        if (s) { let h = esc(s); for (const [k, tg] of IN) if (a[k]) h = `<${tg}>${h}</${tg}>`; line += a.link ? `<a href="${esc(a.link)}">${h}</a>` : h; }
        if (i === parts.length - 1) return;
        const l = a.list === 'ordered' ? 'ol' : a.list ? 'ul' : '', tg = l ? 'li' : a.header ? 'h' + a.header : a.blockquote ? 'blockquote' : 'p';
        if (l !== list) { out += (list ? `</${list}>` : '') + (l ? `<${l}>` : ''); list = l; }
        out += `<${tg}>${line || '<br>'}</${tg}>`; line = ''; }); }
    return out + (list ? `</${list}>` : '');
  }
  // the editor's words as the Quill document classic's editor makes (getContents): line formats on each line's newline, runs merged
  function delta(h) {
    const t = document.createElement('template'), ops = [], IN = {B: 'bold', STRONG: 'bold', I: 'italic', EM: 'italic', S: 'strike', STRIKE: 'strike', DEL: 'strike', U: 'underline'};
    t.innerHTML = rich(h || '');
    const put = (s, a) => { const l = ops[ops.length - 1], at = Object.keys(a).length ? a : undefined;
      if (l && JSON.stringify(l.attributes) === JSON.stringify(at)) l.insert += s; else ops.push(at ? {insert: s, attributes: at} : {insert: s}); };
    (function walk(n, a) { for (const e of n.childNodes) {
      if (e.nodeType === 3) { if (e.data) put(e.data.replace(/\n/g, ' '), a); continue; }
      if (e.nodeType !== 1) continue;
      const tg = e.tagName, line = {H1: {header: 1}, H2: {header: 2}, H3: {header: 3}, BLOCKQUOTE: {blockquote: true}, LI: {list: e.parentNode.nodeName === 'OL' ? 'ordered' : 'bullet'}}[tg] || (/^(P|DIV)$/.test(tg) ? {} : null);
      const l = ops[ops.length - 1];
      if ((line || /^(UL|OL)$/.test(tg)) && l && !l.insert.endsWith('\n')) put('\n', {});  // loose words before a block are their own line
      if (tg === 'BR') { if (e.nextSibling || !/^(P|DIV|LI|H[1-3]|BLOCKQUOTE)$/.test(n.tagName || '')) put('\n', {}); continue; }  // a block's last <br> is no extra line
      walk(e, IN[tg] ? {...a, [IN[tg]]: true} : tg === 'A' && e.getAttribute('href') ? {...a, link: e.getAttribute('href')} : a);
      if (line) put('\n', line); } })(t.content, {});
    if (!ops.length || !ops[ops.length - 1].insert.endsWith('\n')) put('\n', {});
    return {ops};
  }
  // the editor's formatting, kept on Save: only the tags its buttons make, links only to web or mail addresses
  const RICH = /^(B|STRONG|I|EM|S|STRIKE|DEL|U|H[1-3]|BLOCKQUOTE|UL|OL|LI|A|BR|P|DIV)$/;
  // classic's link rule (library.js safeLink): web or mail only, no spaces, control characters or user:password; else the words stay unlinked
  function safeLink(v) {
    if (typeof v !== 'string' || /[\s\\]/.test(v) || /[\u0000-\u001f\u007f]/.test(v)) return false;
    try { const u = new URL(v); return u.protocol === 'mailto:' ? !!u.pathname : /^https?:$/.test(u.protocol) && !!u.hostname && !u.username && !u.password; } catch { return false; }
  }
  function rich(h) {
    const t = document.createElement('template'); t.innerHTML = h;
    (function walk(n) { for (const e of [...n.children]) { walk(e);
      if (!RICH.test(e.tagName)) { e.replaceWith(...e.childNodes); continue; }
      const href = e.tagName === 'A' && safeLink(e.getAttribute('href')) ? e.getAttribute('href') : null;
      [...e.attributes].forEach(a => e.removeAttribute(a.name));
      if (href) { e.setAttribute('href', href); e.setAttribute('target', '_blank'); e.setAttribute('rel', 'noopener'); } } })(t.content);
    return t.innerHTML.trim();
  }
  const cpRank = s => s === 'Done' ? 2 : s === 'Held back' ? 1 : 0;  // copy groups: Needs you, Held back, Done
  function copyView(x) {
    const k = 'ref:' + x.id, q = (S.cq || '').toLowerCase(), rank = cpRank, ckOf = i => `${k}~c~${i}`;
    const L = x.copy.map((c, i) => [c, i]).filter(([c]) => !q || (c[0] + ' ' + c[1]).toLowerCase().includes(q));
    const held = x.copy.filter(c => c[2] === 'Held back').length;
    if (S.cpEd && !cpT) cpT = setInterval(cpCheck, 8000);
    const grp = r => { const rs = L.filter(([c]) => rank(c[2]) === r), fk = `cpall:${x.id}:${r}`, all = S.open.has(fk) || !!q, n = rs.length;
      if (!n) return '';
      return `<tr><td colspan="3" class="small"><b>${['Needs you', 'Held back', 'Done'][r]}</b> <span class="mut">· ${pl(n, 'line', 'lines')}</span></td></tr>${(all ? rs : rs.slice(0, 20)).map(([[key, y, nd, old, alts, blk, , , ops], i]) => {
        const ck = ckOf(i), nk = 'copy:' + blk, s = S.cp.get(ck), ed = S.cpEd === ck, txt = s && s.st === 'old' ? esc(old) : s && s.st === 'edit' ? s.html : old && old !== y ? wdiff(old, y) : esc(y);
        return `<tr><td class="rf-ck"><b>${esc(key)}</b><br><span class="tag">${esc(nd)}</span>${alts.length ? ` <span class="small mut">${pl(alts.length, 'other wording', 'other wordings')}, under Edit</span>` : ''}</td><td ${ed ? '' : at(nk, key)}>${ed ? '' : pin(nk)}${txt}${s ? `<span class="cst">${CST[s.st]}</span>` : ''}${ed ? `<div class="rf-acts rf-rtb">${RTE.map(([c, l, t]) => `<button class="btn sm" data-rte="${c}"${t ? ` title="${t}" aria-label="${t}"` : ''}>${l}</button>`).join('')}</div><div class="rf-rte" contenteditable="true" aria-label="Edit the text of ${esc(key)}">${cpTyped(ck) ?? (rich(fromDelta((cpNow[blk] || {}).ops || ops)) || esc(y))}</div>
          ${alts.length ? `<div class="small mut">Other wordings: ${alts.map(a => `<button class="lk small" data-cpalt="${esc(a)}" title="Put this wording in the editor">${esc(cutq(a))}</button>`).join(' · ')}</div>` : ''}<div class="rf-acts"><button class="btn sm pri" data-cpsave="${esc(ck)}">Save</button><button class="btn sm" data-cpcancel>Cancel</button><span class="small rf-cpst" role="status">${cpStale(ck) ? STALE : ''}</span></div>` : ''}${noteList(nk)}</td>
          <td class="rf-cact">${s ? `<button class="lk small" data-cpundo="${esc(ck)}">Undo</button>` : ed ? '' : `<button class="lk small" data-cpst="${esc(ck)}|ok">Approve</button> · <button class="lk small" data-cped="${esc(ck)}">Edit</button>${old && old !== y ? ` · <button class="lk small" data-cpst="${esc(ck)}|old">Use earlier</button>` : ''}`}</td></tr>`; }).join('')}${n > 20 && !q ? `<tr><td colspan="3" class="small mut">${all ? `All ${n} shown` : `20 of ${n} shown`} · <button class="lk small" data-fold="${esc(fk)}" aria-expanded="${all}">${all ? 'Show the first 20' : `Show all ${n}`}</button></td></tr>` : ''}`; };
    return `${head(x)}<p class="small mut">Lines that need you come first. Click a piece of text to write a note on it, or select words; approve, edit, or go back to the earlier wording.</p>
      <div class="r8bar"><input type="search" id="rf-cq" placeholder="Find a piece of text or its key" aria-label="Find in the copy library" value="${esc(S.cq || '')}">${q ? `<span class="small mut">${pl(L.length, 'line matches', 'lines match')}</span>` : ''}</div>
      <div class="tblw rf-copy"><table><tbody>${[0, 1, 2].map(grp).join('') || '<tr><td class="mut">Nothing matches.</td></tr>'}</tbody></table></div>
      ${held > 1 ? `${noteList(k + '~held')}${S.note === k + '~held' ? '' : `<button class="btn sm" data-note="${esc(k)}~held">${ico('note')}Ask one question about the ${held} held-back lines</button>`}` : ''}
      <p class="small mut">Earlier wording: the text before its latest change; newest: as it reads now. Removed words are struck, new words marked.</p>
      ${foot(k, '', 'Click a piece of text, or select words, to write a note on it')}`;
  }
  // a findings set from the page's own register, as Rebex shows it: each finding, his answer and where it stands
  const FST = {needs: 'Needs you', ready: 'Ready', waiting: 'Waiting on the agent', done: 'Done'};
  function setView(x) {
    const k = 'ref:' + x.id, F = x.fset.items, n = s => F.filter(f => f.st === s).length;
    return `${head(x)}${x.fset.intro ? `<p ${at(k + '~i', 'Intro')}>${pin(k + '~i')}${esc(x.fset.intro)}</p>${noteList(k + '~i')}` : ''}
      <div class="tiles">${[['needs', 'need you'], ['waiting', 'waiting on the agent: agreed, not done yet'], ['done', 'done']].map(([s, w]) => `<div><b>${n(s)}</b><span>${w}</span></div>`).join('')}</div>
      <div class="doc">${block(['tbl', '', [['#', 'Finding', 'Your answer', 'Status'], ...F.map(f => [String(f.n), f.t + (f.why ? ' — ' + f.why : ''), f.a || '—', FST[f.st] + (f.note ? ' · ' + f.note : '')])], true], k + '~t')}</div>
      ${F.map(f => reopenRow(x.id, f)).join('')}${foot(k, '', 'Click a finding to write a note on it')}`;
  }
  // Reopen on a fixed finding, as classic's Findings: why, then Send writes it to main's findings route (api/comments/<id>/reopen)
  function reopenRow(xid, f) {
    const fk = `${xid}~${f.id}`, r = S.reopen.get(fk), rs = S.rsent.get(fk), done = S.rdone.has(fk);
    if (!f.fix && r === undefined && !rs) return '';
    return `<div class="rf-fh"><span class="grow small">#${esc(f.n)} ${esc(cutq(f.t))}</span>${rs && r === undefined ? `<span class="saved">Reopened · sent ${esc(rs[0])}</span>`
      : r !== undefined ? `<span class="saved">Reopened · goes with Send</span>${done ? '' : `<button class="lk small" data-unreopen="${esc(fk)}">Undo</button>`}`
      : `<button class="lk small" data-freopen="${esc(fk)}" title="Not fixed? Say what is still wrong; it goes back to the agent with Send">Reopen</button>`}</div>
      ${r !== undefined && !done ? `<textarea data-reopen="${esc(fk)}" rows="2" placeholder="What is still wrong?" aria-label="Why reopen #${esc(f.n)}">${esc(r)}</textarea>` : ''}`;
  }
  function extraView(x) {
    if (x.find) return findView(x);
    if (x.copy) return copyView(x);
    if (x.fset) return setView(x);
    const k = 'ref:' + x.id, B = x.blocks ? x.blocks.map(b => b[0] === 'img' ? ['img', new URL(b[1], location.origin + ctx.base).href, b[2]] : b)
      : x.img ? [['img', x.img, x.note]] : x.md ? mdBlocks(x.md) : x.parts ? x.parts.flatMap(([t, h, rs]) => [['h', t], ['tbl', '', [h, ...rs], true]]) : [];
    // a designed message shows as the member sees it, sandboxed: no scripts run and its links go nowhere
    // a working page (Rebex's store) runs its own scripts in an opaque sandbox: it cannot reach this page or its saves
    const body = x.src ? `<iframe class="rf-embed wide" sandbox="allow-scripts" src="${esc(new URL(x.src, location.origin + ctx.base).href)}" title="${esc(x.t)}"></iframe>`
      : x.html ? `<iframe class="rf-embed${x.wide ? ' wide' : ''}" sandbox="" srcdoc="${esc(x.html)}" title="${esc(x.t)}"></iframe>` : B.map((b, i) => block(b, `${k}~x~${i}`)).join('') || `<p class="mut">${x.note ? esc(x.note) : 'This file has no text.'}</p>`;
    return `<div class="rf-acts rf-vh">${ico(x.kind)}<b class="rf-vt">${esc(x.t)}</b>${stPill(stOf(x))}<span class="small mut">${esc(x.from)} · changed ${esc(dm(x.d))} · read-only here</span><span class="spacer"></span><button class="ib" data-link="${esc(x.id)}" title="Copy a link to this item" aria-label="Copy a link to this item">${ico('link')}</button></div>
      ${x.note && (x.src || x.html || B.length) && !x.img ? `<p class="small mut">${esc(x.note)}</p>` : ''}<div class="doc">${body}</div>
      ${foot(k, '', 'Click any line or row, or select words, to write a note on them')}`;
  }
  function flowView(f) {
    const k = 'ref:' + f.id;
    return `<div class="rf-acts rf-vh">${ico('flow')}<b class="rf-vt">${esc(f.t)}</b><span class="small mut">Windmill workflow · runs ${esc(f.when)} · last edited ${esc(dm(f.edited))} · read-only here</span><span class="spacer"></span><button class="ib" data-link="${esc(f.id)}" title="Copy a link to this item" aria-label="Copy a link to this item">${ico('link')}</button></div>
      <p class="rf-what" ${at(k + '~what', f.what)}>${pin(k + '~what')}${esc(f.what)}</p>${noteList(k + '~what')}
      <p class="small"><b>${lastRun(f)}</b></p>${ftree(f.steps, k, !!f.last)}${failTree(f, k)}
      <p class="small mut">As deployed in Windmill today. Change it there or ask the agent in a note; this view only shows it.</p>
      ${noteList(k + '~all')}<div class="rf-acts"><button class="btn sm" data-note="${esc(k)}~all">${ico('note')}Write a note</button><span class="small mut">Click a step to write a note on it</span></div>`;
  }
  function viewer() {
    const p = D.plans.find(x => x.id === S.sel), f = !p && D.flows.find(x => x.id === S.sel), x = !p && !f && xOf(S.sel);
    if (!p && !f && !x) return '';
    picN = 0;
    return `<div class="viewer" id="rf-viewer">${p ? planView(p) : f ? flowView(f) : extraView(x)}</div>`;
  }

  /* ---------- draw and events ---------- */
  const here = () => !!D && !!el && el.isConnected && el.classList.contains('tab-reference');  // D: a first slice on screen (r13 speed) takes no input until the whole read is in  // #p-main is shared by every tab
  function draw() {
    // the picture viewer opening or closing, by any path (Full size, a size, Close, Go to it), ends a Move (r12 audit18 frame 2)
    if (!!S.full !== !!S.fWas) { S.fWas = !!S.full; NK().endMove(false); }
    keepDrafts();  // every change to a draft redraws, on this tab or from Send
    if (!here() || !D) return;  // still reading: render draws once the data is in, with what Send's Remove or Undo changed (r12 audit11 frame 2, reference 3)
    const a = document.activeElement, keep = a && a.id && el.contains(a) ? [a.id, a.selectionStart, a.selectionEnd, a.value, a.dataset.spot] : null;
    const zt = (el.querySelector('.zoomv') || {}).scrollTop || 0;
    el.innerHTML = `<div class="rf">${list()}${viewer()}${zoomView()}</div>`;
    // each saved quote's words marked in its line, as Questions does (r12 audit38 running 2)
    for (const n of allNotes()) { const t = n.target || {}, le = !n.closed && t.quote && el.querySelector(`[data-line="${CSS.escape(n.a)}"]`); if (le) NK().mark(le, t.quote, t.at); }
    const zv = el.querySelector('.zoomv'); if (zv) zv.scrollTop = zt;
    if (keep) { const b = document.getElementById(keep[0]); if (b) { if (keep[0] === 'rf-nt' && b.dataset.spot === keep[4]) b.value = keep[3]; b.focus(); /* another spot's composer never takes these words (r12 fix47 pass 2) */ try { b.setSelectionRange(keep[1], keep[2]); } catch {} } }
    if (S.note && !keep) { const t = document.getElementById('rf-nt'); if (t) t.focus({preventScroll: true}); }
    if (S.scroll) { const h = S.hl && el.querySelector('.rf-hl'), v = h || document.getElementById('rf-viewer'); if (v) v.scrollIntoView({block: h ? 'center' : 'start'});
      S.scroll = !!(S.hl && !h && Object.keys(loading).some(k => !blocks[k])); }  // a highlight in a revision still being read scrolls once it is drawn
    const rs = S.res && el.querySelector(`[data-line="${CSS.escape(S.res)}"]`);
    if (rs) { NK().lit(rs); if (S.resGo) { S.resGo = false; rs.scrollIntoView({block: 'center'}); } }
  }
  const open = id => { S.sel = S.sel === id ? '' : id; S.note = S.hl = S.res = ''; if (S.sel) { markSeen([id]); S.scroll = true; } history.replaceState(null, '', '#reference' + (S.sel ? '/' + encodeURIComponent(S.sel) : '')); draw(); };
  const copy = (t, what) => navigator.clipboard.writeText(t).then(() => ctx.toast(what + ' copied'), () => ctx.toast('Could not copy'));
  const fail = e => ctx.toast('Not saved: ' + e.message);
  // the server answers with the topics; a read-only copy's simulated write does not, so the change is made here
  const topics = (cfg, b) => { if (cfg && cfg.topics) { const names = cfg.topics.map(t => t.name); D.topics = (D.topics.includes('Unsorted') ? ['Unsorted'] : []).concat(names); }
    else if (b.rename) D.topics = D.topics.map(t => t === b.rename ? b.to : t);
    else if (b.merge) D.topics = D.topics.filter(t => t !== b.merge);
    else if (b.new && !D.topics.includes(b.topic)) D.topics = [...D.topics, b.topic];
    unsort(); };
  const topicApi = async b => topics(await ctx.api('api/plan-topics', b), b);
  // shortcut: back-to-Unsorted is kept in this browser (plan_topics has no unsort move); add one to plan_topics when the prototype graduates
  const unsorted = () => ctx.prefs.get('ref-unsort', []);
  const unsort = () => { const u = unsorted(); D.plans.forEach(p => { if (u.includes(p.id)) p.topic = 'Unsorted'; }); if (u.length && !D.topics.includes('Unsorted')) D.topics = ['Unsorted', ...D.topics]; };
  const setUnsort = (ids, on) => { const u = unsorted().filter(x => !ids.includes(x)); ctx.prefs.set('ref-unsort', on ? [...u, ...ids] : u); };
  async function topicChange(body, done, undo, msg) {
    try { await topicApi(body); done(); draw(); ctx.toast(msg, {going: false, undo: async () => { try { await undo(); draw(); } catch (e) { fail(e); } }}); }
    catch (e) { fail(e); }
  }

  async function onClick(e) {
    if (!here()) return;
    const b =e.target.closest('button,[data-line],summary,a,select,input,textarea');
    if (!b || !el.contains(b)) { if (S.tmerge) { S.tmerge = ''; draw(); } return; }
    const d = b.dataset;
    if (b.matches('[data-line]')) {  // a spot on a picture, the selected words, or else the whole line
      const im = e.target.closest('img'), sel = getSelection(), q = String(sel || '').replace(/\s+/g, ' ').trim();
      if (im) { const r = im.getBoundingClientRect(); S.tgt = {schema: 1, tag: 'img', offset: {dx: +((e.clientX - r.left) / r.width).toFixed(3), dy: +((e.clientY - r.top) / r.height).toFixed(3)}}; }
      else S.tgt = q && b.contains(sel.anchorNode) ? {schema: 1, tag: b.tagName.toLowerCase(), quote: q.slice(0, 300), at: NK().textAt(b)} : null;  // at: which occurrence (r12 audit37)
      if (S.move) return moveNote(S.move, d.line, b.dataset.label || '', S.tgt);  // Move: this line is its new place
      return openAt(d.line, S.tgt);
    }
    if (b.tagName === 'SUMMARY') { S.det = !b.parentElement.open; return; }  // kept across redraws
    if (b.matches('a[data-zoom]')) e.preventDefault();  // ⤢ Full size opens the viewer here, not a new tab
    else if (b.tagName !== 'BUTTON') return;
    if (d.codecopy !== undefined) return P.media.onCopy(b);
    if (S.tmerge && d.tmerge === undefined && d.tmergeto === undefined) S.tmerge = '';
    if (d.ref !== undefined) return open(d.ref);
    if (d.task) { ctx.prefs.set('task', d.task); ctx.go('running', d.task); taskBack = S.sel; return; }  // Running opens the task kept in prefs
    if (d.retry) return retry(S.sel, d.retry);
    if (d.freopen) {
      const fk = d.freopen;
      S.reopen.set(fk, ''); draw();
      const t = el.querySelector(`[data-reopen="${CSS.escape(fk)}"]`); if (t) t.focus();
      return ctx.toast('Finding reopened', {going: 'ro:' + fk, undo: () => { S.reopen.delete(fk); draw(); }});
    }
    if (d.appr) {  // approve the whole item: goes in the next Send's words
      // past the round check an approval the round carries is not taken back (r12 fix38): taking back, or undoing the approve
      const k = d.appr, on = !S.appr.has(k), flip = v => { if (!v && P.going('ap:' + k)) return; v ? S.appr.add(k) : S.appr.delete(k); draw(); };
      if (!on && P.going('ap:' + k)) return;
      flip(on);
      return ctx.toast(on ? 'Approved; goes with your next Send' : 'Approval taken back', {going: 'ap:' + k, undo: () => flip(!on)});
    }
    if (d.unreopen) { if (P.going('ro:' + d.unreopen)) return; const fk = d.unreopen, t = S.reopen.get(fk); S.reopen.delete(fk); draw(); return ctx.toast('Reopen taken back', {going: 'ro:' + fk, undo: () => { S.reopen.set(fk, t); draw(); }}); }
    if (d.sec) { S.sec = d.sec; return draw(); }
    if (d.qview) return P.qOpen(ctx, d.qview);  // the review document's two views, in Needs you's tab (r16 fix)
    if (d.kind) { S.kind = S.kind === d.kind ? '' : d.kind; return draw(); }
    if (d.fx) { S.fx.has(d.fx) ? S.fx.delete(d.fx) : S.fx.add(d.fx); return draw(); }
    if (d.rv !== undefined) { S.rv[S.sel] = +d.rv; return draw(); }
    if (d.marks !== undefined) { S.marks = !S.marks; return draw(); }
    if (d.clf !== undefined) { if (!d.clf) S.clf.clear(); else S.clf.has(d.clf) ? S.clf.delete(d.clf) : S.clf.add(d.clf); return draw(); }
    if (d.fold) { S.open.has(d.fold) ? S.open.delete(d.fold) : S.open.add(d.fold); return draw(); }
    if (d.copy) return copy(d.copy, d.what || (d.copy.startsWith('~/') ? 'Path' : 'Text'));
    if (d.link) return copy(location.origin + location.pathname + '#reference/' + encodeURIComponent(d.link), 'Link');
    if (d.cpst) {  // Approve or Use earlier: a draft, which Send writes to api/copy
      const [ck, st] = d.cpst.split('|'), was = S.cp.get(ck);
      S.cp.set(ck, cpChoice(ck, st)); draw();
      return ctx.toast(st === 'ok' ? 'Text approved' : 'Earlier wording chosen', {going: 'cp:' + ck, undo: () => { was ? S.cp.set(ck, was) : S.cp.delete(ck); draw(); }});
    }
    if (d.cpundo) { if (P.going('cp:' + d.cpundo)) return; const ck = d.cpundo, was = S.cp.get(ck); S.cp.delete(ck); draw(); return ctx.toast('Text restored', {going: 'cp:' + ck, undo: () => { S.cp.set(ck, was); draw(); }}); }
    if (d.cped) { const ck = d.cped; S.cpEd = ck; ctx.prefs.set('draft:rcped', {ck});  // opens on the latest revision, read as classic's editor has it
      return cpFetch(ck).then(() => { if (S.cpEd !== ck) return; ctx.prefs.set('draft:rcped', {ck, r: cpNewest(ck)}); draw(); const t = el.querySelector('.rf-rte'); if (t) t.focus(); }); }
    if (d.cpalt !== undefined) { const t = el.querySelector('.rf-rte'); if (t) { t.textContent = d.cpalt; cpPut(t.innerHTML); } return; }  // an earlier wording into the editor
    if (d.rte) { document.execCommand(d.rte.split(':')[0], false, d.rte.split(':')[1] || (d.rte === 'createLink' ? prompt('Link address') || '' : undefined)); return; }
    if (d.cpsave) return cpSave(d.cpsave);
    if (d.cpcancel !== undefined) {  // with the notice showing, Cancel loads the newer version, as classic's
      if (cpStale(S.cpEd)) { ctx.prefs.set('draft:rcped', {ck: S.cpEd, r: cpNewest(S.cpEd)}); return draw(); }
      S.cpEd = ''; ctx.prefs.set('draft:rcped', null); return draw(); }
    // a marker's list and the note lifecycle: the code Questions uses (P.notes), so every tab behaves the same (r12 audit15 reference 2, 3)
    const nt = id => allNotes().find(x => x.id === id);
    if (d.spot !== undefined) { S.pin = ''; S.spot = S.spot === d.spot ? '' : d.spot; return draw(); }
    if (d.pin) { const n = nt(d.pin); if (!n) return; const on = S.pin === n.id; S.pin = on ? '' : n.id; S.spot = on ? '' : n.a; return draw(); }
    if (d.spotx !== undefined) { S.spot = S.pin = ''; return draw(); }
    if (d.spotadd) { const p = d.spotpin && nt(d.spotpin); S.spot = S.pin = ''; return openAt(d.spotadd, p ? {...p.target} : null); }
    if (d.spotgo) { S.spot = S.pin = ''; S.hl = d.spotgo; if (S.full) closeZoom(); else draw(); const x = el.querySelector(`[data-nid="${CSS.escape(d.spotgo)}"]`); if (x) x.scrollIntoView({block: 'center'}); return; }
    const life = how => id => { const n = nt(id); return n && NK().set(ctx, n, how, ctx.api, async nid => { S.spot = S.pin = ''; S.hl = nid; draw(); ctx.refreshChips(); }); };
    if (d.nclose) return life('close')(d.nclose);
    if (d.nopen) return life('restore')(d.nopen);
    if (d.nreopen) return life('reopen')(d.nreopen);
    // a plan note's resolution is a line of that plan: its revision opens there, outlined; any other goes to History
    // the viewer closes first, so the outlined destination is in sight, as Go to it does (r12 audit17 reference 3)
    if (d.nres) { const n = nt(d.nres); if (n && S.full) { S.full = null; S.spot = S.pin = ''; NK().endMove(false); } return n && NK().goRes(ctx, n); }
    if (d.nmove) { S.move = S.move === d.nmove ? '' : d.nmove; draw(); if (S.move) ctx.toast('Click the new line for this note · Esc cancels'); return; }
    if (d.note) return openAt(d.note, null);
    if (d.ncancel !== undefined) { NK().cancel(ctx, BK, {a: S.note, tgt: S.tgt}, rnote(), () => setR(null)); S.note = ''; return draw(); }
    if (d.zoom) {
      const k = d.zk, im = S.full && S.full.k === k ? null : el.querySelector(`[data-pk="${CSS.escape(k)}"] img`);  // the picture by its own key
      P.media.setZoom(k, +d.zoom);
      S.full = im ? {k, src: im.getAttribute('src'), cap: im.dataset.zcap, z: +d.zoom} : {...S.full, z: +d.zoom};
      if (S.note !== k) S.note = '';
      return draw();
    }
    if (d.zclose !== undefined) return closeZoom();
    if (d.nsave) {
      const k = d.nsave, text = (document.getElementById('rf-nt').value || '').trim();
      if (!text) return ctx.toast('Write something first');
      const src = el.querySelector(`[data-line="${CSS.escape(k)}"]`);
      const target = S.tgt || undefined;
      try {
        // while its Save is out the typed row has no Remove: the note is being stored, and Remove would hide it until it lands (r12 audit33 reference 1)
        SAVING = {a: k, tgt: target || null, text}; ctx.refreshTop();
        const c = await ctx.api('api/comments', {anchor_id: k, anchor_label: src ? src.dataset.label : 'Reference', text, target: tg(k, target), ...noteMeta(k)}).finally(() => { SAVING = false; });
        mine.push({id: c.id, a: k, l: src ? src.dataset.label : '', text: c.text, who: c.author_name || 'You', at: c.created_at || new Date().toISOString(), v: c.version, target: c.target || target});
        // another spot opened while it was out keeps its own composer and draft (r12 fix45 pass 3)
        const now = rnote(); if (!now || NK().same(now, k, target)) setR(null);
        NK().backs.drop(ctx, BK, k, target, text);
        if (NK().same({a: S.note, tgt: S.tgt}, k, target)) { S.note = ''; S.tgt = null; }
        draw(); ctx.refreshChips();
        ctx.toast('Note saved', {going: [c.id, 'rn:' + c.id], undo: () => undoNote(c.id)});
      } catch (er) { putBack({a: k, l: src ? src.dataset.label : 'Reference', tgt: target || null, text, m: noteMeta(k), item: S.sel || itemOf(k)}); fail(er); }
      return;
    }
    if (d.nundo) return undoNote(d.nundo);
    if (d.nedit) { S.edit = d.nedit; S.edt = null; draw(); const t = el.querySelector('[data-nedtext]'); if (t) { t.focus(); t.setSelectionRange(t.value.length, t.value.length); } return; }
    if (d.nedcancel !== undefined) { S.edit = ''; S.edt = null; return draw(); }
    if (d.nedsave) { const n = nt(d.nedsave), t = el.querySelector(`[data-nedbox="${CSS.escape(d.nedsave)}"] [data-nedtext]`); if (!n || !t) return;  // its own box: an Edit kept from before a reload can be open too
      return NK().fix(ctx, n, t.value, ctx.api, (w, p) => { allNotes().concat(D.notes, mine).forEach(x => { if (x.id === n.id) Object.assign(x, p); }); S.edit = ''; S.edt = null; S.hl = n.id; draw(); ctx.refreshTop(); }); }
    if (d.trn !== undefined) { S.trn = d.trn; draw(); const i = document.getElementById('rf-trn'); if (i) { i.focus(); i.select(); } return; }
    if (d.trnsave) return renameTopic(d.trnsave, (document.getElementById('rf-trn').value || '').trim());
    if (d.tmerge) { S.tmerge = S.tmerge === d.tmerge ? '' : d.tmerge; return draw(); }
    if (d.tmergeto) return combine(S.tmerge, d.tmergeto);
  }
  // a composer at another spot while a note is typed: the typed note is kept, by the round or saved as its own note (r12 fix45 pass 3);
  // its words typed since the round check stay open instead. A plain click on the typed line keeps its own target
  function openAt(k, tgt) {
    const d = rnote();
    if (d && !NK().other(d, k, tgt)) tgt = d.tgt || null;
    // its Save is out: that Save stores it (and puts it back if it fails); words typed since that Save stay a draft at its spot
    else if (d && SAVING && NK().same(d, SAVING.a, SAVING.tgt)) { if (d.text.trim() !== SAVING.text) NK().backs.put(ctx, BK, d); setR(null); }
    else if (d) { const text = d.text.trim();
      if (!NK().keep(ctx, {anchor_id: d.a, anchor_label: d.l, text, target: tg(d.a, d.tgt || undefined), ...(d.m || {})},
        () => { putBack(d); redo(); },
        r => { mine.push({id: r.id, a: d.a, l: d.l, text: r.text || text, who: r.author_name || 'You', at: r.created_at || new Date().toISOString(), v: r.version, target: r.target || d.tgt || undefined});
          redo(); ctx.refreshChips(); ctx.toast('Note saved', {going: [r.id, 'rn:' + r.id], undo: () => undoNote(r.id)}); })) {
        S.tgt = d.tgt || null; const t = document.getElementById('rf-nt'); if (t) t.focus(); return; }
      setR(null); }
    S.note = k; S.tgt = tgt; draw();
  }
  function moveNote(id, a, l, target) {
    const n = allNotes().find(x => x.id === id); S.move = ''; if (!n) return draw();
    return NK().move(ctx, id, {anchor_id: n.a, anchor_label: n.l, target: n.target || null}, {anchor_id: a, anchor_label: l, target: tg(a, target || null)}, ctx.api,
      p => { if (p) Object.assign(n, {a: p.anchor_id, l: p.anchor_label, target: p.target}); S.hl = p ? id : ''; draw(); });
  }
  // Remove, as Send's Remove: the record stays in the store until Undo is gone, so Undo puts back the very note
  function undoNote(id) {
    let keep; try { keep = ctx.take(id, 'api/comments/' + encodeURIComponent(id)); } catch (e) { if (P.carried(e)) return; throw e; }  // refused past the round check (r12 audit32 running 5)
    const wm = mine, wd = D.notes;
    mine = mine.filter(n => n.id !== id); D.notes = D.notes.filter(n => n.id !== id); if (S.edit === id) S.edit = ''; draw(); ctx.refreshTop();
    ctx.toast('Note removed', {going: [id, 'rn:' + id], undo: () => { keep(); mine = P.putBack(mine, wm, id); D.notes = P.putBack(D.notes, wd, id); draw(); ctx.refreshTop(); }});
  }
  // Unsorted is not a stored topic: renaming or combining it files each of its plans under the named topic, one move each
  async function unsortedTo(topic, isNew) {
    const ps = D.plans.filter(p => p.topic === 'Unsorted');
    S.trn = S.tmerge = '';
    try {
      const ids = ps.map(p => p.id);
      setUnsort(ids, false);
      for (const [i, p] of ps.entries()) { await topicApi({move: p.id, topic, ...(isNew && !i ? {new: true} : {})}); p.topic = topic; }
      draw(); ctx.toast(`${pl(ps.length, 'plan', 'plans')} filed under “${topic}”`, {going: false, undo: () => { setUnsort(ids, true); unsort(); draw(); }});
    } catch (e) { draw(); fail(e); }
  }
  function renameTopic(old, to) {
    if (!to || to === old) { S.trn = ''; return draw(); }
    if (old === 'Unsorted') return unsortedTo(to, !D.topics.includes(to));
    const set = (a, b) => D.plans.forEach(p => { if (p.topic === a) p.topic = b; });
    topicChange({rename: old, to}, () => { S.trn = ''; set(old, to); },
      async () => { await topicApi({rename: to, to: old}); set(to, old); }, `Topic renamed to “${to}”`);
  }
  function combine(from, into) {
    if (from === 'Unsorted') return unsortedTo(into, false);
    const moved = D.plans.filter(p => p.topic === from);
    S.tmerge = '';
    topicChange({merge: from, into}, () => moved.forEach(p => p.topic = into),
      async () => {  // no un-combine endpoint: recreate the topic and move its plans back (its title words stay with the other topic)
        for (const [i, p] of moved.entries()) await topicApi({move: p.id, topic: from, ...(i ? {} : {new: true})});
        moved.forEach(p => p.topic = from);
      }, `“${from}” combined into “${into}”`);
  }
  async function onChange(e) {
    const s = here() && e.target.closest('select[data-move]');
    if (!s) return;
    const p = D.plans.find(x => x.id === s.dataset.move), old = p.topic;
    let topic = s.value, isNew = false;
    if (topic === '__new') { topic = (prompt('Name the new topic') || '').trim(); isNew = true; if (!topic) return draw(); }
    const back = () => { setUnsort([p.id], true); unsort(); };  // to Unsorted, as the mock allows
    if (topic === 'Unsorted') {
      if (old === 'Unsorted') return;
      back(); draw();
      return ctx.toast('Moved back to “Unsorted”', {going: false, undo: () => { setUnsort([p.id], false); p.topic = old; draw(); }});
    }
    topicChange({move: p.id, topic, ...(isNew ? {new: true} : {})}, () => { setUnsort([p.id], false); p.topic = topic; },
      old === 'Unsorted' ? async () => back() : async () => { await topicApi({move: p.id, topic: old}); p.topic = old; },
      `Moved to “${topic}”`);
  }
  function onInput(e) {
    if (here() && e.target.id === 'rf-q') { S.q = e.target.value; draw(); }
    if (here() && e.target.id === 'rf-cq') { S.cq = e.target.value; draw(); }
    if (here() && e.target.dataset.reopen) { const fk = e.target.dataset.reopen, was = S.reopen.get(fk) || '';
      // emptying a reason the round carries is a take-back: refused, the field keeps it (r12 audit34 reference 2)
      if (!e.target.value.trim() && was.trim() && P.going('ro:' + fk)) { e.target.value = was; return; }
      S.reopen.set(fk, e.target.value); keepDrafts(); }
    if (here() && e.target.matches('[data-nedtext]')) S.edt = e.target.value;  // an edit survives a redraw
    if (here() && e.target.id === 'rf-nt' && S.note) { const k = S.note, src = el.querySelector(`[data-line="${CSS.escape(k)}"]`), was = rnote();
      if (was && !NK().same(was, k, S.tgt)) NK().backs.put(ctx, BK, was);  // typed words at another spot stay a draft there (r12 audit39 running 1)
      NK().backs.drop(ctx, BK, k, S.tgt);
      setR(e.target.value.trim() ? {a: k, l: src ? src.dataset.label : 'Reference', tgt: S.tgt || null, text: e.target.value, m: noteMeta(k), item: S.sel || itemOf(k)} : null); }
    if (here() && e.target.matches('.rf-rte') && S.cpEd) cpPut(e.target.innerHTML);  // Copy library wording as typed
  }
  const setR = d => { const was = !!rnote(); ctx.prefs.set('draft:rnote', d); if (was !== !!rnote()) ctx.refreshTop(); };  // closing the viewer cancels Move too, as its prompt says (r12 audit17 reference 4)
  function closeZoom() { if (S.full && S.note === S.full.k) S.note = ''; S.full = null; draw(); }
  function onDocKey(e) { if (here() && S.full && e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeZoom(); } }
  function onKey(e) {
    if (!here() || S.full) return;
    if (e.target.id === 'rf-trn' && e.key === 'Enter') renameTopic(S.trn, e.target.value.trim());
    // the note composer and an Edit stay open on Escape, as the folder's and kept document's do: only Cancel closes them (r12 audit35 reference)
    if (e.key === 'Escape' && (S.trn || S.tmerge || S.move || S.spot)) { S.trn = S.tmerge = S.move = S.spot = S.pin = ''; draw(); }
    if (e.target.matches('[data-line]') && e.key === 'Enter') openAt(e.target.dataset.line, null);
  }

  // what Reference says goes with the next Send, in the one Send (r12 fix6): reopened findings with their why (reference 5),
  // copy-library choices, and notes written here (reference 4), which a plan's own version keeps out of Questions' list
  // notes from an earlier visit are listed too, while reference.json says they are unsent (r12 fix7)
  // Go to it: opens the item (a checklist row's note opens the checklist) and, for a note, highlights it; the same hash fires no hashchange, so redraw then
  // a checklist note before reference.json is in: '' (the list), and render opens the checklist once it is read (r12 audit17 frame 4)
  const itemOf = a => a.startsWith('copy:') ? 'copy-library' : a.startsWith('chk:') ? (D && D.checklist ? D.checklist.plan : '') : a.replace(/^ref:/, '').split('~')[0];
  // a note in a folded copy group or on an older plan revision: open that group or revision first (r12 fix9)
  function reach(a) {
    // a row (~r<n>) or a cell picture's point (~r<n>~p<j>) keeps its revision as a paragraph does (r12 audit22 reference 2)
    const m = /^ref:([^~]+)~([^~]+)~(\d+)(?:~r\d+(?:~p\d+)?)?$/.exec(a || ''), x = m && xOf(m[1]), p = m && D.plans.find(q => q.id === m[1]);
    if (m && m[2] === 'c' && x && x.copy && x.copy[+m[3]]) { S.cq = ''; S.open.add(`cpall:${x.id}:${cpRank(x.copy[+m[3]][2])}`); }
    else if (p) { const i = p.revs.findIndex(r => r[0] === m[2]); if (i >= 0) S.rv[p.id] = i; if (D.checklist && D.checklist.plan === p.id) S.det = true; }
  }
  // before reference.json is in, the item is reached once render has it (r12 fix10 reference 1)
  const goRef = (id, nid, a) => () => { S.sel = id; S.hl = nid || ''; S.note = ''; S.scroll = true; if (D) reach(a); else S.reach = a;
    if (here() && location.hash === '#reference/' + encodeURIComponent(id)) draw(); else ctx.go('reference', id); };
  const redo = () => draw();  // draw keeps the drafts, then redraws only on this tab
  // the notes kit's hooks: Send's Go to it on a re-opened note, a redraw, and a resolution on a plan line, opened there and outlined
  (P.noteHooks = P.noteHooks || {}).reference = {go: r => goRef(itemOf(r.a), r.id, r.a)(), redo, unedit: id => { if (S.edit === id) { S.edit = ''; S.edt = null; } },
    res: n => { S.res = n.ra; S.resGo = true; return goRef(itemOf(n.ra), '', n.ra)(); }};
  const out = (key, group, html, id, take, put, x) => ({key, group, html, go: goRef(id), remove: () => { take(); redo(); return () => { put(); redo(); }; }, ...x});
  if (Proto.queue) Proto.queue({
    items: c => {
      ctx = ctx || c; restoreDrafts();  // listed from what was saved, before reference.json is in (r12 fix10 frame 1)
      const it = [], was = JSON.stringify([LBL, SNOTES]);
      const name = (k, fresh, none) => fresh ? (LBL[k] = fresh) : LBL[k] || none;  // with the data: its name, kept for the next reload
      // a reopen and a Copy library choice are Send's own writes before the round (save), as a typed note is: main's findings
      // route and api/copy keep them round_pending, and the round carries them to the agent (P6). say: the round check's words
      for (const [fk, why] of S.reopen) { if (!why.trim()) continue;
        const id = fk.slice(0, fk.indexOf('~')), cid = fk.slice(fk.indexOf('~') + 1), f = (((xOf(id) || {}).fset || {}).items || []).find(f => f.id === cid) || {};
        const nm = name('ro:' + fk, f.t && `#${f.n} ${cutq(f.t)}`, 'a finding');
        const send = S.rdone.has(fk) ? {note: cid, remove: null} : {save: async () => {
          const r = await c.api(`api/comments/${encodeURIComponent(cid)}/reopen`, {text: why.trim()}, undefined, true); S.rdone.add(fk); keepDrafts(); return r; }};
        it.push(out('ro:' + fk, 'Reference', `Finding “${c.esc(nm)}” → <b>reopened</b>: “${c.esc(cutq(why))}”`, id, () => S.reopen.delete(fk), () => S.reopen.set(fk, why), {say: `Finding “${nm}” → reopened: “${why.trim()}”`, ...send})); }
      for (const [ck, s] of S.cp) { const m = /^ref:(.+)~c~(\d+)$/.exec(ck), x = m && xOf(m[1]); if (!m || (D && !x) || !s.b) continue;
        // an edit shows its saved wording with its formatting: s.html is already cleaned to the editor's own tags (rich)
        const what = s.st === 'edit' ? `edited: “<span class="rf-sendrt">${s.html}</span>”` : `<b>${{ok: 'approved', old: 'earlier wording'}[s.st]}</b>`;
        const nm = name('cp:' + ck, x && `${x.t}, ${(x.copy[+m[2]] || [])[0] || 'line ' + (+m[2] + 1)}`, `Copy library, line ${+m[2] + 1}`);
        it.push(out('cp:' + ck, 'Reference', `${c.esc(nm)} → ${what}`, m[1], () => S.cp.delete(ck), () => S.cp.set(ck, s), {save: () => cpSend(s, ck)})); }
      for (const k of S.appr) { const id = k.slice(4), x = (D && D.plans.find(p => p.id === id)) || xOf(id);
        it.push(out('ap:' + k, 'Reference', `${c.esc(name('ap:' + k, x && x.t, id))} → <b>approved</b>`, id, () => S.appr.delete(k), () => S.appr.add(k))); }
      // the note being typed, as the mock lists it beside General feedback: Send saves it as its own write before the round goes, and
      // the editor closes only once saved; one changed since stays (r12 audit31 reference 1), as Pages & links' typed note (audit30 questions 3)
      const tr = rnote(), one = d => D ? NK().hit(allNotes(), d) : NK().hit(NK().qlisted(), d, undefined, true);  // a draft whose Save the store has is that saved note's row; before reference.json is in, only where Questions lists it (r12 audit43 questions 3)
      if (tr && !one(tr)) it.push({key: 'rnn:' + tr.a, tgt: tr.tgt || undefined, group: 'Notes', say: tr.text.trim(), html: `On “${c.esc(cutq((tr.tgt && tr.tgt.quote) || tr.l || 'Reference'))}”:${c.esc(tr.text.trim().length > 140 ? tr.text.trim().slice(0, 139) + '…' : tr.text.trim())}`,
        put: () => putBack(tr), go: () => { goRef(tr.item || itemOf(tr.a), '', tr.a)(); S.note = tr.a; S.tgt = tr.tgt || null; redo(); },
        save: async () => { const r = await c.api('api/comments', {anchor_id: tr.a, anchor_label: tr.l, text: tr.text.trim(), target: tg(tr.a, tr.tgt || undefined), ...(tr.m || {})}, undefined, true);
          mine.push({id: r.id, a: tr.a, l: tr.l, text: r.text || tr.text.trim(), who: r.author_name || 'You', at: r.created_at || new Date().toISOString(), v: r.version, target: r.target || tr.tgt || undefined});
          // the same spot is the full target too: a second point on the same picture is another note, whose draft stays (r12 audit36 reference)
          const now0 = rnote(), now = now0 && JSON.stringify(now0.tgt || null) === JSON.stringify(tr.tgt || null) ? now0 : null;
          if (now && now.a === tr.a && now.text === tr.text) { if (S.note === tr.a) { S.note = ''; S.tgt = null; } ctx.prefs.set('draft:rnote', null); }
          else if (now && now.a === tr.a) NK().late(r.id, tr.text.trim(), now.text, {a: tr.a, tab: 'reference', on: (tr.tgt && tr.tgt.quote) || tr.l || ''},
            () => { ctx.prefs.set('draft:rnote', null); if (S.note === tr.a) { S.note = ''; S.tgt = null; } S.edit = r.id; S.edt = null; redo(); });
          return r; },
        remove: SAVING ? null : () => { ctx.prefs.set('draft:rnote', null); if (S.note === tr.a) S.note = ''; redo(); return () => { ctx.prefs.set('draft:rnote', tr); S.note = tr.a; S.tgt = tr.tgt || null; redo(); }; }});
      // a draft kept at its own spot: Go to it opens its composer with its words; Send saves it before the round (r12 audit39 running 1)
      for (const b of NK().backs.all(c, BK).filter(b => !one(b))) it.push({key: 'rnb:' + b.a + ' ' + JSON.stringify(b.tgt || null), spot: b.a, tgt: b.tgt || undefined, group: 'Notes', say: b.text.trim(),
        html: `On “${c.esc(cutq((b.tgt && b.tgt.quote) || b.l || 'Reference'))}”:${c.esc(b.text.trim().length > 140 ? b.text.trim().slice(0, 139) + '…' : b.text.trim())}`,
        put: () => putBack(b), go: () => { goRef(b.item || itemOf(b.a), '', b.a)(); S.note = b.a; S.tgt = b.tgt || null; redo(); },
        save: async () => { const r = await c.api('api/comments', {anchor_id: b.a, anchor_label: b.l, text: b.text.trim(), target: tg(b.a, b.tgt || undefined), ...(b.m || {})}, undefined, true);
          mine.push({id: r.id, a: b.a, l: b.l, text: r.text || b.text.trim(), who: r.author_name || 'You', at: r.created_at || new Date().toISOString(), v: r.version, target: r.target || b.tgt || undefined});
          NK().backs.drop(c, BK, b.a, b.tgt, b.text.trim()); if (NK().same({a: S.note, tgt: S.tgt}, b.a, b.tgt)) { S.note = ''; S.tgt = null; } redo(); return r; },
        remove: () => { NK().backs.drop(c, BK, b.a, b.tgt); redo(); return () => { NK().backs.put(c, BK, b); redo(); }; }});
      // a document's note (doc:) is Pages & links' own, so it is listed there once (r12 fix8)
      // m: where it was saved (its plan revision, document and category), so Undo puts back the same record before the data is in (r12 fix14 frame 1)
      if (D) SNOTES = allNotes().filter(n => NK().out(n) && !n.closed && !/^doc:/.test(n.a)).map(n => ({id: n.id, a: n.a, l: n.l, text: n.text, ...NK().state(n), target: n.target, item: itemOf(n.a), m: {...noteMeta(n.a), ...(n.v ? {version: n.v} : {})}}));
      for (const n of SNOTES) { const w = NK().say(n); it.push({key: 'rn:' + n.id, group: 'Notes', note: n.id, peer: !NK().mine(n), say: w, html: `On “${c.esc(cutq((n.target && n.target.quote) || n.l || 'Reference'))}”:${c.esc(w.length > 140 ? w.slice(0, 139) + '…' : w)}`,
        go: goRef(n.item || itemOf(n.a), n.id, n.a), remove: !NK().rowRm(n) ? null : async () => {
          // the record stays in the store until Undo is gone, so Undo puts back the very note: id, number, time, revision and all (r12 audit13 frame 4)
          const keep = ctx.take(n.id, 'api/comments/' + encodeURIComponent(n.id)), wm = mine, wd = D && D.notes, ws = SNOTES;
          mine = mine.filter(x => x.id !== n.id); if (D) D.notes = D.notes.filter(x => x.id !== n.id); SNOTES = SNOTES.filter(x => x.id !== n.id); keepDrafts(); redo();
          return async () => { keep(); mine = P.putBack(mine, wm, n.id); if (D && wd) D.notes = P.putBack(D.notes, wd, n.id); SNOTES = P.putBack(SNOTES, ws, n.id); keepDrafts(); redo(); }; }}); }
      // a sent note he re-opened is the notes kit's own row, from the one draft store (r12 audit16 frame 1)
      if (JSON.stringify([LBL, SNOTES]) !== was) keepDrafts();
      return it;
    },
    // what the round carried is cleared; a reopen, Copy library choice or approval made after the round check stays (r12 audit31 reference 3)
    sent: (c, was, done) => { const t = new Date().toTimeString().slice(0, 5);  // a sent reopen shows its time and why in this visit
      // the timeline records the reason the round delivered, as listed; the draft clears if unchanged or emptied since (r12 audit34 reference 2)
      if (was) for (const [k, sig] of was) { const m = /^ro:(.+)$/.exec(k), s = m && /→ reopened: “([\s\S]*)”$/.exec(sig || ''); if (s) S.rsent.set(m[1], [t, s[1]]); }
      for (const [fk, why] of [...S.reopen]) if (why.trim() && done('ro:' + fk)) { if (!was) S.rsent.set(fk, [t, why]); S.reopen.delete(fk); S.rdone.delete(fk); }
        else if (!why.trim() && was && was.has('ro:' + fk)) S.reopen.delete(fk);
      for (const ck of [...S.cp.keys()]) if (done('cp:' + ck)) S.cp.delete(ck);
      for (const k of [...S.appr]) if (done('ap:' + k)) S.appr.delete(k); if (D) allNotes().forEach(NK().gone); SNOTES = []; keepDrafts(); redo(); },
  });
  Proto.tab({key: 'reference',
    chip: async c => { ctx = c; restoreDrafts(); D = await c.data('reference'); prune(); unsort(); const n = countChanged(); return n ? {text: `${n} changed`, tone: 'amber'} : null; },
    render: async (main, c, anchor) => {
      ctx = c; el = main; NK().slot(S, 'reference'); restoreDrafts();  // S.move is the kit's one Move; navigating here ended any earlier one (r12 audit17 reference 4, fix20)
      let after = null;
      if (!D) { main.innerHTML = '<p class="mut">Reading Reference…</p>';
        // the list first, from a small slice with no notes or Copy library texts; the whole read draws in its place (r13 speed).
        // D holds the slice for that one draw only: Send, drafts and every click see the whole read or nothing; a click on the
        // slice runs on the whole read's draw, and what he typed stays (ctx.early)
        let hand = null;
        if (!S.sel && !anchor && !S.reach && c.first) { const f = await c.first('reference').catch(() => null);
          if (f && f.part && !D) { D = f; unsort(); draw(); D = null; [...main.children].forEach(x => { x.dataset.slice = ''; }); hand = c.early(main); } }
        // a slow first read (Rebex's first build) reads again by itself, twice, before the tab offers Try again (r13 reference 19)
        try {
        for (let n = 0; !D; n++) try { D = await c.data('reference', n > 0); if (n) c.refreshChips(); /* the tab chip read the failed one */ } catch (e) { if (n >= 2) throw e; main.innerHTML = '<p class="mut">Still reading Reference…</p>'; }
        } finally { if (hand) after = hand(); } }
      prune();
      unsort();
      if (S.reach) {  // Go to it pressed before the data was in (r12 fix10 reference 1); a checklist note opens its checklist
        if (/^chk:/.test(S.reach) && D.checklist && !anchor) { S.sel = D.checklist.plan; S.scroll = true; history.replaceState(null, '', '#reference/' + encodeURIComponent(S.sel)); }
        reach(S.reach); S.reach = '';
      }
      taskBack = '';
      const id = anchor ? decodeURIComponent(anchor) : '';
      if (id && (D.plans.some(p => p.id === id) || D.flows.some(f => f.id === id) || xOf(id))) { S.sel = id; S.scroll = true; markSeen([id]); }
      if (!main._rf) {
        main._rf = true;
        main.addEventListener('click', onClick); main.addEventListener('change', onChange);
        main.addEventListener('input', onInput); main.addEventListener('keydown', onKey);
        main.addEventListener('mousedown', e => { if (e.target.closest('[data-rte]')) e.preventDefault(); });  // the editor keeps its selection
        document.addEventListener('keydown', onDocKey, true);  // Esc closes the picture viewer wherever the focus is
      }
      draw();
      if (after && main.classList.contains('tab-reference')) after(main);
    }});
})();
