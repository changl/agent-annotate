/* Milestones in the new view (P4): main's milestones (milestones.py), the same rows classic draws, at the top of Running
   (r18, his #182). Rows ride on api/board; his marks (a card's ⋯ › Track as a milestone), stops and opened rows go to
   api/milestones, and his marks and stops reach the agent in the round's words through the Send queue, in classic's words
   (app.js markLine, stopLine). The agent tracks a bead with `annotate milestone`; there is no fence.
   Hooks: P.watchHTML(ctx) (Running, at its top), P.watchItem(q) (each card's ⋯), P.watchHistory(el, ctx) (History). */
(function () {
  'use strict';
  const P = window.Proto = window.Proto || {};
  const W = {data: null, board: null, read: false, ctx: null, open: new Set(), loading: null, ask: null, kept: new Map()};  // kept: Done rows shown this visit
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ic = (k, l) => (P.icon ? P.icon(k, l) : '');
  const day = s => (/^\d{4}-\d{2}-\d{2}$/.test(s) ? new Date(s + 'T00:00') : new Date(s)).toLocaleDateString('en-US', {month: 'short', day: 'numeric'});
  const rows = () => (W.data ? W.data.rows : []), marks = () => (W.data ? W.data.marks : []);
  const MAX = () => (W.data && W.data.max) || 5;
  const newN = () => rows().filter(r => r.new).length;
  const marked = id => marks().some(m => m.card === id);
  const rowOf = bead => rows().find(r => r.bead === bead) || W.kept.get(bead);
  const pills = bead => P.beadPills ? P.beadPills([bead], W.board && W.board.url) : '';
  const boardAt = bead => { const u = W.board && W.board.url; return u ? u + (u.includes('?') ? '&' : '?') + 'bead=' + encodeURIComponent(bead) : ''; };
  // r19/#184 row parts, as classic draws them (app.js bar, target, chart): progress counted from the board, a target only when real
  const KN = {done: 'done', active: 'in progress', blocked: 'blocked', open: 'not started', parked: 'parked'}, ORDER = Object.keys(KN);
  function bar(p) {
    if (!p) return '<span class="wprog"></span>';
    const c = p.counts, label = `${p.n} task${p.n === 1 ? '' : 's'}: ` + ORDER.filter(k => c[k]).map(k => c[k] + ' ' + KN[k]).join(', ');
    const body = p.n <= 12 ? '<span class="wsb sgs">' + ORDER.map(k => `<i class="${k}"></i>`.repeat(c[k])).join('') + '</span>'
      : '<span class="wsb">' + ORDER.filter(k => c[k]).map(k => `<i class="${k}" style="flex:${c[k]}"></i>`).join('') + '</span>';
    return `<span class="wprog" role="img" aria-label="${esc(label)}" title="${esc(label)}">${body}<span class="wbc">${p.n === 1 ? '1 task' : c.done + '/' + (p.n - c.parked)}</span></span>`;
  }
  function target(t) {
    if (!t) return '<span class="wdate"></span>';
    const left = (new Date(t + 'T00:00') - new Date(new Date().toDateString())) / 864e5;
    return `<span class="wdate${left < 0 ? ' late' : left <= 3 ? ' soon' : ''}" title="Target${left < 0 ? ', past' : ''}"><svg viewBox="0 0 10 10" aria-hidden="true"><path d="M5 1 9 5 5 9 1 5Z"/></svg>${esc(day(t))}</span>`;
  }
  function chart(b) {
    const w = 260, h = 64, top = Math.max(1, ...b.points.map(p => p[1]));
    const X = x => (4 + x * (w - 8)).toFixed(1), Y = y => (h - 4 - y / top * (h - 10)).toFixed(1);
    const line = i => b.points.map((p, j) => (j ? 'L' : 'M') + X(p[0]) + ',' + Y(p[i])).join('');
    return `<figure class="wchart"><svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Tasks and done since ${esc(day(b.from))}">`
      + `<path d="${line(2)}L${X(1)},${h - 4}L${X(0)},${h - 4}Z" class="a"/><path d="${line(1)}" class="s"/><path d="${line(2)}" class="d"/></svg>`
      + `<figcaption><span class="k s"></span>tasks <span class="k d"></span>done · ${esc(day(b.from))} to today</figcaption></figure>`;
  }
  // opened, right side: the burn-up (10+ tasks), the unfinished beads as pills, then the done count on the board
  function kidsList(r) {
    const p = r.progress, u = boardAt(r.bead), link = (t) => u ? `<a class="lk" href="${esc(u)}" target="_blank" rel="noopener noreferrer">${t}</a>` : t;
    if (!p) return '';
    const list = p.n > 1 ? '<ul class="wkl">' + p.left.map(k => `<li><i class="${k.kind}" title="${KN[k.kind]}"></i>${pills(k.id)}<span class="wklt">${esc(k.title)}</span></li>`).join('')
      + (p.more ? `<li class="mut">${p.more} more not done</li>` : '') + (p.counts.done ? `<li class="mut"><i class="done"></i>${link(p.counts.done + ' done ›')}</li>` : '') + '</ul>' : '';
    return (p.burn ? chart(p.burn) : '') + list;
  }
  const markLine = m => `Track as a milestone: ${m.n ? '#' + m.n + ' ' : ''}${m.title}`;
  const stopLine = r => `Stop tracking: ${r.title} (${r.bead})`;
  // the lines his next Send carries, [{say, card?}], kept like his other drafts (frame.js DRAFT)
  const lines = () => (W.ctx ? W.ctx.prefs.get('draft:ms', []) : []);

  function load(ctx) {
    if (ctx) W.ctx = ctx;
    if (!W.ctx) return Promise.resolve();
    return W.loading = W.loading || W.ctx.api('api/board').then(b => {
      const was = newN(); W.data = b.milestones || null; W.board = b.board || null; W.read = true;
      // Done shows once: this visit keeps it on screen; History has it from the next
      for (const r of W.data ? W.data.done : []) if (!W.kept.has(r.bead)) { W.kept.set(r.bead, r); W.ctx.api('api/milestones', {ops: [{op: 'shown', bead: r.bead}]}).catch(() => {}); }
      if (newN() !== was && W.ctx.refreshChips) W.ctx.refreshChips();
    }, e => console.warn('milestones', e))
      .finally(() => { W.loading = null; paint(); if (W.ctx.refreshTop) W.ctx.refreshTop(); });
  }
  // words: [[line, on, card?]]; a line on goes with the next Send, a line off leaves it
  async function write(ops, words) {
    try { await W.ctx.api('api/milestones', {ops}); } catch (e) {
      const m = ops.find(o => o.op === 'mark');
      if (/at most/.test(e.message) && m) { W.ask = {ops: [m], title: m.title}; paint(); return false; }  // another device filled the five
      if (!P.carried || !P.carried(e)) W.ctx.toast('Milestones: ' + e.message);
      return false;
    }
    const off = new Set((words || []).map(w => w[0]));
    W.ctx.prefs.set('draft:ms', lines().filter(x => !off.has(x.say)).concat((words || []).filter(w => w[1]).map(([say, , card]) => card ? {say, card} : {say})));
    await load();
    return true;
  }

  function row(r, cls) {
    const open = W.open.has(r.bead), u = r.update, isNew = r.new && !open, board = boardAt(r.bead), right = open ? kidsList(r) : '';
    const stale = r.stale ? `<span class="stale">No change in ${r.stale} weeks.</span> ` : '';
    const next = r.done_at ? '<span class="mut">Moves to History.</span> ' : r.next ? `<b>Next:</b> ${esc(r.next)} ` : '';
    const more = `<button class="lk" data-wmore="${esc(r.bead)}" aria-expanded="${open}">${open ? 'Less ‹' : 'More ›'}</button>`;
    const older = (r.earlier || []).map(x => `<p class="wln"><span class="d">${esc(day(x.at))}</span>${esc(x.text)}</p>`).join('');
    return `<div class="wr${isNew ? ' new' : ''}${open ? ' open' : ''}${r.done_at ? ' isdone' : ''}${cls || ''}" data-wkey="${esc(r.bead)}">
      <div class="wtl">${isNew ? '<span class="newt">New</span>' : ''}<span class="wtt">${esc(r.title)}</span>${pills(r.bead)}</div>
      ${bar(r.progress)}${target(r.target)}<div class="ws ${esc(r.tone)}"><i></i>${esc(r.status)}</div>
      ${u ? `<p class="wu"><span class="d">${esc(day(u.at))}</span>${esc(u.text)}</p>` : ''}
      <p class="wln"><span class="wnx">${stale}${next}</span>${more}</p>
      <div class="wx"><div>${r.done_when ? `<p class="wln"><b>Done when:</b> ${esc(r.done_when)}</p>` : ''}${older}
        <p class="wln wxa">${board ? `<a class="lk" href="${esc(board)}" target="_blank" rel="noopener noreferrer">Open on the board ›</a>` : ''}<button class="lk" data-wstop="${esc(r.bead)}">Stop tracking</button></p></div>${right ? `<div class="wxr">${right}</div>` : ''}</div>
    </div>`;
  }
  // a group is the board's own parent epic, when he tracks it too (r19 card 3; classic app.js list)
  function list(all) {
    const heads = new Set(all.map(r => r.parent).filter(Boolean));
    return all.filter(r => !r.parent || !all.some(p => p.bead === r.parent)).map(r => heads.has(r.bead)
      ? `<div class="wgr">${row(r, ' wgrh')}${all.filter(k => k.parent === r.bead).map(k => row(k)).join('')}</div>` : row(r)).join('');
  }
  const markRow = m => `<div class="wr new mark"><div class="wtl"><span class="newt">Marked</span><span class="wtt">${m.n ? '#' + esc(m.n) + ' ' : ''}${esc(m.title)}</span></div>
    <p class="wln">${lines().some(x => x.say === markLine(m)) ? 'It goes to the agent with your next Send.' : 'Sent. The agent adds its bead here.'} <button class="lk" data-wunmark="${esc(m.card)}">Stop</button></p></div>`;
  // a sixth asks which one to stop first
  const tracked = () => rows().map(r => ({key: 'b:' + r.bead, title: r.title})).concat(marks().map(m => ({key: 'c:' + m.card, title: m.title})));
  const askBox = () => !W.ask ? '' : `<div class="wask" role="group" aria-label="Which milestone to stop"><p><b>You track ${MAX()} already.</b> Which one should stop, to make room for “${esc(W.ask.title)}”?</p>
    ${tracked().map(t => `<button class="btn sm" data-wdrop="${esc(t.key)}">${esc(t.title)}</button>`).join('')}<button class="lk" data-wcancel>Keep them all</button></div>`;
  function inner() {
    const all = rows().concat([...W.kept.values()].filter(r => !rows().some(x => x.bead === r.bead)));
    if (!all.length && !marks().length && !W.ask) return '';  // nothing tracked: no list at all
    return `<h2 class="wh">Milestones</h2>${askBox()}<section class="watch" aria-label="Milestones">${list(all)}${marks().map(markRow).join('')}</section>`;
  }
  function paint() {
    const el = document.getElementById('wl');  // Running draws the box at its top, empty when it drew before this script arrived
    if (el) el.innerHTML = inner();
    for (const b of document.querySelectorAll('[data-watch]')) b.lastChild.textContent = marked(b.dataset.watch) ? ' Stop tracking as a milestone' : ' Track as a milestone';
  }

  P.watchHTML = ctx => { if (!W.read && !W.loading) load(ctx); else W.ctx = ctx || W.ctx; return `<div id="wl" class="wl">${inner()}</div>`; };
  // classic offers it only with a board: the agent tracks a bead
  P.watchItem = q => !q || (W.read && !W.board) ? '' : `<button class="lk" data-watch="${esc(q.id)}" data-wn="${q.n || ''}">${ic('eye')} ${marked(q.id) ? 'Stop tracking as a milestone' : 'Track as a milestone'}</button>`;

  async function mark(b) {
    const det = b.closest('details'); if (det) det.removeAttribute('open');
    const id = b.dataset.watch, m = marks().find(x => x.card === id);
    if (m) return write([{op: 'unmark', card: id}], [[markLine(m), false]]);
    const card = b.closest('.nc'), title = card ? ((card.querySelector('h3') || {}).textContent || '').trim() : '';
    const op = {op: 'mark', card: id, n: b.dataset.wn ? +b.dataset.wn : null, title};
    if (rows().length + marks().length >= MAX()) {  // the list is in Running: it asks there, at the top
      W.ask = {ops: [op], title}; paint();
      const el = document.getElementById('wl');
      return el ? el.scrollIntoView({block: 'nearest'}) : W.ctx.go('running');
    }
    if (await write([op], [[markLine(op), true, id]])) W.ctx.toast('Marked as a milestone · goes with your next Send', {undo: () => write([{op: 'unmark', card: id}], [[markLine(op), false]])});
  }
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-watch],[data-wmore],[data-wstop],[data-wunmark],[data-wdrop],[data-wcancel]');
    if (!b || !W.ctx) return;
    e.preventDefault();
    if (b.dataset.watch) return mark(b);
    if (b.dataset.wunmark) { const m = marks().find(x => x.card === b.dataset.wunmark); return m && write([{op: 'unmark', card: m.card}], [[markLine(m), false]]); }
    if (b.dataset.wstop) {
      const r = rowOf(b.dataset.wstop); if (!r) return;
      W.kept.delete(r.bead);
      return write([{op: 'stop', bead: r.bead}], [[stopLine(r), true]]).then(ok => ok && W.ctx.toast('Stopped tracking · goes with your next Send'));
    }
    if (b.hasAttribute('data-wcancel')) { W.ask = null; return paint(); }
    if (b.dataset.wdrop) {
      const was = W.ask, k = b.dataset.wdrop, r = k.startsWith('b:') && rowOf(k.slice(2)), m = k.startsWith('c:') && marks().find(x => x.card === k.slice(2));
      W.ask = null;
      if (!was || (!r && !m)) return paint();
      const words = [r ? [stopLine(r), true] : [markLine(m), false], ...was.ops.map(o => [markLine(o), true, o.card])];
      return write([r ? {op: 'stop', bead: r.bead} : {op: 'unmark', card: m.card}, ...was.ops], words).then(ok => ok && W.ctx.toast('Swapped · goes with your next Send'));
    }
    const r = rowOf(b.dataset.wmore);
    W.open.has(b.dataset.wmore) ? W.open.delete(b.dataset.wmore) : W.open.add(b.dataset.wmore);
    if (r && r.new) {  // New stays until he opens the row; the tab's mark goes with the last New
      r.new = false; W.ctx.api('api/milestones', {ops: [{op: 'seen', bead: r.bead}]}).catch(() => {});
      if (W.ctx.refreshChips) W.ctx.refreshChips();
    }
    paint();
  });
  // the Running tab's one small mark while any row is New, so a new update is never buried (r18, his #182); none otherwise
  if (P.tab) P.tab({key: 'running', chip: async ctx => {
    if (!W.read) await load(ctx);
    const n = newN();
    return n ? {text: 'New', tone: 'blue', title: `${n === 1 ? '1 new update' : n + ' new updates'} in Milestones`} : null;
  }});

  // his marks and stops reach the agent in the round's words
  if (P.queue) P.queue({
    items: ctx => { if (!W.ctx) { W.ctx = ctx; load(ctx); } return lines().map(x => ({key: 'ms:' + x.say, group: 'Milestones', say: x.say, html: esc(x.say), go: () => ctx.go('running'),
      remove: async () => {
        if (x.card) await write([{op: 'unmark', card: x.card}], [[x.say, false]]);  // a mark not sent is taken back
        else ctx.prefs.set('draft:ms', lines().filter(y => y.say !== x.say));
        return null;
      }})); },
    sent: (ctx, was, done) => { ctx.prefs.set('draft:ms', lines().filter(x => !done('ms:' + x.say))); paint(); },
  });

  // History: the milestones done, each with its proof
  P.watchHistory = async (el, ctx) => {
    if (!el) return;
    await load(ctx);
    const h = (W.data ? W.data.history : []).concat([...W.kept.values()]);
    el.innerHTML = h.length ? `<div class="whist"><h3 class="small">Milestones done</h3>${h.map(r => `<p class="wln"><b>${esc(r.title)}</b> ${pills(r.bead)}<span class="d">${esc(day(r.done_at))}</span>${r.update ? esc(r.update.text) : ''}</p>`).join('')}</div>` : '';
  };
})();
