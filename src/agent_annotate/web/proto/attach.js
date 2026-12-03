/* r16 attach (his #179; round16/attach-track cards 1-3): files on an answer or on Note, from any device.
   Attach sits at the right end of each words box; a drop or a paste on the box works too; a phone's picker offers Files,
   Photos and the camera. Each file uploads at once and is kept on the server with the draft through main's api/attach
   (attach.py), under classic's owner keys, so classic and another device see it; Send lists each one's path with the answer
   (questions.js reads text()). */
(() => {
  const base = location.pathname.replace(/[^/]*$/, '');
  const COPY = /\/proto\/p\//.test(base);  // a read-only copy takes no files
  const MAX = 25 * 1024 * 1024, PER = 10;
  // card 2's list; the server checks the same list against the content too
  const OK = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'csv', 'txt', 'md', 'mp4', 'mov'];
  const BADGE = {png: 'PNG', jpg: 'JPG', jpeg: 'JPG', gif: 'GIF', webp: 'WEBP', heic: 'HEIC', heif: 'HEIC', pdf: 'PDF', doc: 'DOC', docx: 'DOC',
    xls: 'XLS', xlsx: 'XLS', ppt: 'PPT', pptx: 'PPT', csv: 'CSV', txt: 'TXT', md: 'TXT', mp4: 'VID', mov: 'VID'};
  const PIC = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp']);
  // no capture attribute: the phone offers the camera beside Photos and Files
  const ACCEPT = 'image/*,video/mp4,video/quicktime,application/pdf,' + OK.map(x => '.' + x).join(',');
  const ALLOWED = 'pictures, PDF, Word, Excel, PowerPoint, CSV, text and phone video';
  const CLIP = '<svg class="pi" viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><path d="M13 7.5l-5.2 5.2a3.2 3.2 0 0 1-4.5-4.5L8.8 2.7a2.1 2.1 0 0 1 3 3L6.4 11.1a1 1 0 0 1-1.5-1.5L9.8 4.7"/></svg>';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const size = n => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
  const ext = name => (/\.([^.]+)$/.exec(name) || [])[1]?.toLowerCase() || '';
  const pl = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  // classic's owner keys (shell.js): a card's box is 'say:<id>', General feedback on Review is 'gf:review'
  const key = o => o === 'note' ? 'gf:review' : 'say:' + o;
  const owner = k => k === 'gf:review' ? 'note' : k.startsWith('say:') ? k.slice(4) : null;
  const S = {dir: '', url: '', files: {}, up: {}, no: {}, seq: 0, loaded: false, ctx: null, changed: () => {}};
  const done = o => S.files[o] || [], going = o => S.up[o] || [];

  function chip(o, f) {
    const up = f.pct != null, e = ext(f.name);
    const ic = (f.pic || (up && PIC.has(e) && f.url)) ? `<img class="ic" src="${esc(up ? f.url : base + f.path)}" alt="" loading="lazy">`
      : `<span class="ic b-${esc((f.badge || BADGE[e] || 'FILE').toLowerCase())}">${esc(f.badge || BADGE[e] || 'FILE')}</span>`;
    const nm = up ? `<span class="nm" title="${esc(f.name)}">${esc(f.name)}</span>`
      : `<a class="nm" href="${esc(base + f.path)}" target="_blank" rel="noopener" title="${esc(f.name)}">${esc(f.name)}</a>`;
    return `<span class="fc${up ? ' up' : ''}">${ic}${nm}<span class="sz">${up ? `Uploading ${f.pct}%` : size(f.size)}</span>`
      + `<button type="button" class="x" data-attx="${esc(o)}" data-id="${esc(f.id)}" aria-label="${up ? 'Stop uploading' : 'Remove'} ${esc(f.name)}" title="${up ? 'Stop uploading' : 'Remove'}">×</button></span>`;
  }
  const chips = o => [...done(o), ...going(o)].map(f => chip(o, f)).join('');
  const noLine = o => S.no[o] ? `${esc(S.no[o])} <button type="button" class="lk small" data-attok="${esc(o)}">OK</button>` : '';

  // the Attach button, the picker, the files and a refusal's reason; the caller puts them inside its words box ([data-attbox])
  function ui(o) {
    if (COPY) return '';
    return `<button type="button" class="addf" data-addf="${esc(o)}" title="Attach files: pick, drop or paste. Up to 25 MB each, ${PER} an answer.">${CLIP}<span class="tl"> Attach</span></button>`
      + `<input type="file" multiple hidden accept="${ACCEPT}" data-attin="${esc(o)}" aria-label="Attach files">`
      + `<div class="att" data-att="${esc(o)}">${chips(o)}</div><p class="attno" role="alert" data-attno="${esc(o)}">${noLine(o)}</p>`;
  }
  function paint(o) {
    document.querySelectorAll(`[data-att="${CSS.escape(o)}"]`).forEach(el => { el.innerHTML = chips(o); });
    document.querySelectorAll(`[data-attno="${CSS.escape(o)}"]`).forEach(el => { el.innerHTML = noLine(o); });
    S.changed(o);
  }

  function add(o, list) {
    if (COPY) return;
    S.no[o] = '';
    const no = [];
    for (let f of list) {
      const e = ext(f.name);
      if (!OK.includes(e)) { no.push(`“${f.name}” isn't a file the agent can take: only ${ALLOWED}.`); continue; }
      if (f.size > MAX) { no.push(`“${f.name}” is ${size(f.size)}; the limit is 25 MB a file.`); continue; }
      if (done(o).length + going(o).length >= PER) { no.push(`“${f.name}” is one too many: an answer takes up to ${PER} files.`); continue; }
      // a pasted screenshot is "image.png": named by the time, so two pastes are two files
      if (/^image\.(png|jpe?g)$/i.test(f.name)) f = new File([f], `Pasted picture ${new Date().toTimeString().slice(0, 8).replace(/:/g, '.')}.${e}`, {type: f.type});
      upload(o, f);
    }
    S.no[o] = no.join(' ');
    paint(o);
  }
  function upload(o, file) {
    const u = {id: 'u' + (++S.seq), name: file.name, size: file.size, pct: 0, url: PIC.has(ext(file.name)) ? URL.createObjectURL(file) : ''};
    const x = u.xhr = new XMLHttpRequest();
    (S.up[o] = S.up[o] || []).push(u);
    const end = () => { S.up[o] = going(o).filter(y => y !== u); if (u.url) URL.revokeObjectURL(u.url); };
    x.upload.onprogress = e => { if (e.lengthComputable) { u.pct = Math.min(99, Math.round(e.loaded / e.total * 100)); paint(o); } };
    x.onload = () => {
      end();
      let r = {}; try { r = JSON.parse(x.responseText); } catch { /* a proxy's page: the status says it */ }
      if (x.status === 200 && r.file) S.files[o] = [...done(o).filter(f => f.id !== r.file.id), r.file];
      else S.no[o] = [S.no[o], r.error || `“${file.name}” was not attached (HTTP ${x.status}); try again.`].filter(Boolean).join(' ');
      paint(o);
    };
    x.onerror = () => { end(); S.no[o] = [S.no[o], `“${file.name}” was not attached: the connection dropped; try again.`].filter(Boolean).join(' '); paint(o); };
    x.onabort = () => { end(); paint(o); };
    x.open('POST', `${base}api/attach?for=${encodeURIComponent(key(o))}&name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    x.send(file);
  }
  async function drop(o, id) {
    const u = going(o).find(f => f.id === id);
    if (u) return u.xhr.abort();
    const was = done(o);
    S.files[o] = was.filter(f => f.id !== id); paint(o);
    const r = await fetch(`${base}api/attach?for=${encodeURIComponent(key(o))}&id=${encodeURIComponent(id)}`, {method: 'DELETE'}).catch(() => null);
    if (!r || !r.ok) { S.files[o] = was; S.no[o] = 'Not removed on the server; try again.'; paint(o); }
  }

  // one listener each for every words box, wherever it is drawn (a card, Note, Note over another tab, the Send sheet)
  const boxOf = t => t && t.closest && t.closest('[data-attbox]');
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-addf],[data-attx],[data-attok]'); if (!b) return;
    e.preventDefault(); e.stopPropagation();
    if (b.dataset.addf != null) { const i = b.parentElement.querySelector(`[data-attin="${CSS.escape(b.dataset.addf)}"]`); if (i) i.click(); }
    else if (b.dataset.attx != null) drop(b.dataset.attx, b.dataset.id);
    else { S.no[b.dataset.attok] = ''; paint(b.dataset.attok); }
  }, true);
  document.addEventListener('change', e => {
    const i = e.target.closest && e.target.closest('[data-attin]'); if (!i) return;
    e.stopPropagation();
    add(i.dataset.attin, [...i.files]); i.value = '';
  }, true);
  const hasFiles = e => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  document.addEventListener('dragover', e => { const b = boxOf(e.target); if (b && hasFiles(e) && !COPY) { e.preventDefault(); b.classList.add('drop'); } });
  document.addEventListener('dragleave', e => { const b = boxOf(e.target); if (b && !b.contains(e.relatedTarget)) b.classList.remove('drop'); });
  document.addEventListener('drop', e => { const b = boxOf(e.target); if (!b || !hasFiles(e) || COPY) return;
    e.preventDefault(); b.classList.remove('drop'); add(b.dataset.attbox, [...e.dataTransfer.files]); });
  document.addEventListener('paste', e => { const b = boxOf(e.target), fs = e.clipboardData ? [...e.clipboardData.files] : [];
    if (b && fs.length && !COPY) { e.preventDefault(); add(b.dataset.attbox, fs); } });

  window.annotateAttach = {
    ui,
    // the files on the server for every answer; changed(owner) runs after each change, so the card's Saved line and Send follow
    async load(ctx, changed) {
      S.ctx = ctx; if (changed) S.changed = changed;
      if (COPY) return false;
      // true when there are files to draw, so the caller redraws only then
      try {
        const r = await ctx.api('api/attach'), files = {};
        for (const [k, fs] of Object.entries(r.files || {})) if (owner(k)) files[owner(k)] = fs;
        S.dir = r.dir || ''; S.url = r.url || ''; S.files = files; S.loaded = true; return Object.keys(files).length > 0;
      } catch { return false; }
    },
    n: o => done(o).length,
    busy: o => going(o).length > 0,
    what: o => { const n = done(o).length; return n ? pl(n, 'file', 'files') : ''; },
    // what the agent reads with the answer: each file's name, size and path on the Mac that serves the page
    text(o) {
      const fs = done(o); if (!fs.length) return '';
      return `${pl(fs.length, 'file', 'files')} attached:\n` + fs.map(f => `- ${f.name} (${size(f.size)}): ${S.dir ? S.dir + '/' : ''}${f.path}${S.url ? ' · ' + S.url + f.path : ''}`).join('\n');
    },
    // delivered with a round: the bytes stay in attachments/ for the agent (main's 30-day rule); the answers start empty
    async sent(owners) {
      owners = owners.filter(o => done(o).length); if (!owners.length || !S.ctx) return;
      await Promise.all(owners.map(async o => {
        const keep = S.files[o]; delete S.files[o];
        try { await S.ctx.api('api/attach/sent', {for: key(o), ids: keep.map(f => f.id)}, undefined, true); }
        catch (e) { S.files[o] = keep; console.warn('attach sent', e); }
      }));
      owners.forEach(paint);
    },
    state: () => S,
  };
})();
