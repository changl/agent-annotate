/* Keeping an eye on (r16 track): a short list above the questions in Needs you, at most 5 rows, each a status, the latest change
   with its date and the next step; More opens done-when, older updates and Stop. Rows come from the agent's ```watch fences and his
   own marks (proto_data/watch.py). Hooks: P.watchHTML(ctx) (Needs you, above the order line), P.watchItem(q) (each card's ⋯),
   P.watchHistory(el, ctx) (History). His marks and stops go to the agent in the round's words, through the Send queue. */
(function () {
  'use strict';
  const P = window.Proto = window.Proto || {};
  const W = {data: null, ctx: null, open: new Set(), loading: null, ask: null, kept: new Map()};  // kept: Done rows shown this visit
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ic = (k, l) => (P.icon ? P.icon(k, l) : '');
  const keyOf = q => 'n:' + q.n;
  const live = () => (W.data ? W.data.rows : []);
  const watched = key => live().some(r => r.key === key);

  function load(ctx) {
    if (ctx) W.ctx = ctx;
    if (!W.ctx) return Promise.resolve();
    return W.loading = W.loading || W.ctx.api('proto/data/watch.json').then(d => {
      for (const r of W.kept.values()) if (!d.rows.some(x => x.key === r.key)) d.rows.push(r);  // Done stays until he leaves; History has it from the next visit
      W.data = d; }, e => console.warn('watch', e))
      .finally(() => { W.loading = null; paint(); if (W.ctx.refreshTop) W.ctx.refreshTop(); });
  }
  const write = ops => W.ctx.api('proto/watch', {ops}).then(() => load());

  function row(r) {
    const open = W.open.has(r.key), u = r.latest;
    const stale = r.stale ? `<span class="stale">No change in ${r.stale} weeks.</span> ` : '';
    const next = r.done ? '<span class="mut">Moves to History.</span> ' : r.next ? `<b>Next:</b> ${esc(r.next)} ` : '';
    const more = `<button class="lk" data-wmore="${esc(r.key)}" aria-expanded="${open}">${open ? 'Less ‹' : 'More ›'}</button>`;
    const older = (r.older || []).map(x => `<p class="wn"><span class="d">${esc(x.d)}</span>${esc(x.t)}</p>`).join('');
    return `<div class="wr${r.new ? ' new' : ''}${open ? ' open' : ''}${r.done ? ' isdone' : ''}" data-wkey="${esc(r.key)}">
      <div class="wt">${r.new ? '<span class="newt">New</span>' : ''}<span>${esc(r.title)}</span></div>
      <div class="ws ${r.tone}">${esc(r.status)}</div>
      ${u ? `<p class="wu"><span class="d">${esc(u.d)}</span>${esc(u.t)}</p>` : ''}
      <p class="wn"><span class="wnx">${stale}${next}</span>${more}</p>
      <div class="wx">${r.done_when ? `<p class="wn"><b>Done when:</b> ${esc(r.done_when)}</p>` : ''}${older}
        <p class="wn"><button class="lk" data-wstop="${esc(r.key)}">Stop keeping an eye on it</button></p></div>
    </div>`;
  }
  // a sixth mark asks which one to drop first
  const askBox = () => !W.ask ? '' : `<div class="wask" role="group" aria-label="Which one to drop"><p><b>You keep an eye on ${W.data.max} things already.</b> Which one should go, to make room for “${esc(W.ask.title)}”?</p>
    ${live().filter(r => !r.done).map(r => `<button class="btn sm" data-wdrop="${esc(r.key)}">${esc(r.title)}</button>`).join('')}<button class="lk" data-wcancel>Keep them all</button></div>`;
  function inner() {
    const rows = live();
    if (!rows.length && !W.ask) return '';  // nothing to follow: no list at all
    const over = W.data.over ? `<p class="small mut wover">${W.data.over} more not shown: at most ${W.data.max} at a time.</p>` : '';
    return `<h2 class="wh">Keeping an eye on</h2>${askBox()}<section class="watch" aria-label="Keeping an eye on">${rows.map(row).join('')}</section>${over}`;
  }
  function paint() {
    let el = document.getElementById('wl');
    const ny = !el && document.querySelector('.ny');  // Needs you drew before this script arrived
    if (ny) { ny.insertAdjacentHTML('afterbegin', '<div id="wl"></div>'); el = ny.firstElementChild; }
    if (el) el.innerHTML = inner();
    for (const b of document.querySelectorAll('[data-watch]')) b.lastChild.textContent = watched('n:' + b.dataset.wn) ? ' Stop keeping an eye on it' : ' Keep an eye on this';
    // Done shows once: on screen now, it is in History from the next visit
    for (const r of live()) if (r.done && el && !W.kept.has(r.key)) { W.kept.set(r.key, r); W.ctx.api('proto/watch', {ops: [{op: 'shown', key: r.key, sig: r.sig}]}).catch(() => {}); }
  }

  P.watchHTML = ctx => { if (!W.data && !W.loading) load(ctx); else W.ctx = ctx || W.ctx; return `<div id="wl">${W.data ? inner() : ''}</div>`; };
  P.watchItem = q => q && q.n ? `<button class="lk" data-watch="${esc(q.id)}" data-wn="${q.n}">${ic('eye')} ${watched(keyOf(q)) ? 'Stop keeping an eye on it' : 'Keep an eye on this'}</button>` : '';

  async function mark(b) {
    const card = b.closest('.nc'), title = card ? (card.querySelector('h3') || {}).textContent || '' : '', key = 'n:' + b.dataset.wn;
    const det = b.closest('details'); if (det) det.removeAttribute('open');
    if (watched(key)) return stop(key);
    const ops = [{op: 'mark', key, n: +b.dataset.wn, title}];
    if (W.data && W.data.active >= W.data.max) { W.ask = {ops, title}; paint(); return document.getElementById('wl').scrollIntoView({block: 'nearest'}); }
    try { await write(ops); } catch (x) { return W.ctx.toast('Not kept: ' + x.message); }  // the server's cap, from another device
    W.ctx.toast('Keeping an eye on it · goes with your next Send', {undo: () => write([{op: 'unmark', key}])});
  }
  async function stop(key) {
    const r = live().find(x => x.key === key);
    W.kept.delete(key);
    await write([{op: 'stop', key, title: r ? r.title : ''}]);
    W.ctx.toast('Stopped keeping an eye on it', {undo: () => write([{op: 'unstop', key}])});
  }
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-watch],[data-wmore],[data-wstop],[data-wdrop],[data-wcancel]');
    if (!b || !W.ctx) return;
    e.preventDefault();
    if (b.dataset.watch) return mark(b);
    if (b.dataset.wstop) return stop(b.dataset.wstop);
    if (b.hasAttribute('data-wcancel')) { W.ask = null; return paint(); }
    if (b.dataset.wdrop) { const was = W.ask, gone = live().find(x => x.key === b.dataset.wdrop); W.ask = null;
      return write([{op: 'stop', key: b.dataset.wdrop, title: gone ? gone.title : ''}, ...was.ops]).then(() => W.ctx.toast('Swapped · goes with your next Send')); }
    const key = b.dataset.wmore, r = live().find(x => x.key === key);
    W.open.has(key) ? W.open.delete(key) : W.open.add(key);
    if (r && r.new) { r.new = false; write([{op: 'seen', key, sig: r.sig}]).catch(() => {}); }  // New stays until he opens the row
    paint();
  });

  // his marks and stops reach the agent in the round's words
  const say = x => x.kind === 'stop' ? `Stop keeping an eye on: ${x.title}` : `Keep an eye on: ${x.n ? `Q ${x.n} · ` : ''}${x.title}`;
  if (P.queue) P.queue({
    items: ctx => { if (!W.ctx) { W.ctx = ctx; load(ctx); } return (W.data ? W.data.queue : []).map(x => ({key: 'watch:' + x.key + ':' + x.kind, group: 'Keeping an eye on', say: say(x),
      html: esc(say(x)), go: () => ctx.go('questions'), remove: async () => { await write([{op: x.kind === 'stop' ? 'unstop' : 'unmark', key: x.key}]); return null; }})); },
    sent: (ctx, was, done) => { const keys = (W.data ? W.data.queue : []).filter(x => done('watch:' + x.key + ':' + x.kind)).map(x => x.key);
      if (keys.length) write([{op: 'sent', key: keys}]).catch(() => {}); },
  });

  // History: the things kept an eye on until done, each with its one-line proof
  P.watchHistory = async (el, ctx) => {
    if (!el) return;
    await load(ctx);
    const h = W.data ? W.data.history : [];
    el.innerHTML = h.length ? `<div class="whist"><h3 class="small">Kept an eye on until done</h3>${h.map(r => `<p class="wn"><b>${esc(r.title)}</b> <span class="d">${esc(r.latest ? r.latest.d : '')}</span>${esc(r.latest ? r.latest.t : '')}</p>`).join('')}</div>` : '';
  };
})();
