// r16 Needs you in a real browser: system Chrome, headless, over a CDP pipe (nothing to install).
//   node r16_browser.mjs <base url> check|flow|shots [shot dir]
// Prints one JSON line of results; the server is the sandboxed fixture (r16_serve.py), so its writes land in the sandbox only.
import {spawn} from 'node:child_process';
import {writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE, MODE, OUT] = process.argv.slice(2);
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const chrome = spawn(CHROME, ['--headless=new', '--use-mock-keychain', '--password-store=basic', '--no-first-run', '--disable-background-networking', '--no-default-browser-check',
  '--hide-scrollbars', '--disable-gpu', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--remote-debugging-pipe', 'about:blank'],
  {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
process.on('exit', () => chrome.kill());
const pending = new Map();
let id = 0, buf = '';
chrome.stdio[4].setEncoding('utf8');
chrome.stdio[4].on('data', c => { buf += c; const ms = buf.split('\0'); buf = ms.pop();
  for (const raw of ms) { const m = JSON.parse(raw); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } } });
const cdp = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const k = ++id, t = setTimeout(() => { pending.delete(k); rej(Error(method + ' timed out')); }, 60000);
  pending.set(k, m => { clearTimeout(t); m.error ? rej(Error(method + ': ' + m.error.message)) : res(m.result); });
  chrome.stdio[3].write(JSON.stringify({id: k, method, params, sessionId}) + '\0');
});

// one browser profile per call: a new one is another device (nothing shared but the server)
async function page(width, theme, ctxId) {
  const browserContextId = ctxId || (await cdp('Target.createBrowserContext')).browserContextId;
  const {targetId} = await cdp('Target.createTarget', {url: 'about:blank', browserContextId});
  const {sessionId} = await cdp('Target.attachToTarget', {targetId, flatten: true});
  const send = (m, p) => cdp(m, p, sessionId);
  const phone = width === 390;
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {width: phone ? 600 : width, height: phone ? 844 : 900, deviceScaleFactor: phone ? 2 : 1, mobile: false});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: theme}]});
  const D = phone ? `const D = document.getElementById('ph').contentDocument, W = document.getElementById('ph').contentWindow;` : 'const D = document, W = window;';
  const ev = async expr => {
    const r = await send('Runtime.evaluate', {expression: `(async () => { ${D} ${expr} })()`, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expr, ms = 30000) => { const t = Date.now();
    while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return true; await wait(200); }
    throw Error('timed out: ' + expr); };
  const nav = async (url, ready = `D.querySelector('.ny .nc, .ny .mut')`) => {
    if (phone) {
      // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
      await send('Page.navigate', {url: BASE + 'proto/data/none.json'});
      await new Promise(r => setTimeout(r, 300));
      await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
      await until(`D && D.readyState === 'complete' && W.location.href !== 'about:blank'`);
    } else { await send('Page.navigate', {url}); await until(`D.readyState === 'complete'`); }
    await until(ready);
  };
  const shoot = async name => {
    await ev(`for (const i of D.images) { i.loading = 'eager'; i.decoding = 'sync'; } await D.fonts.ready; await Promise.allSettled([...D.images].map(i => i.decode())); return 1;`);
    await wait(400);
    const y = phone ? 0 : await ev('return W.scrollY;');  // the clip is in page coordinates
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${name}`, Buffer.from(data, 'base64'));
  };
  return {send, ev, until, nav, shoot, ctxId: browserContextId, close: () => cdp('Target.closeTarget', {targetId})};
}

const type = (p, sel, text) => p.ev(`const t = D.querySelector(${JSON.stringify(sel)}); t.focus(); t.value = ${JSON.stringify(text)}; t.dispatchEvent(new Event('input', {bubbles: true})); return 1;`);
const click = (p, sel) => p.ev(`D.querySelector(${JSON.stringify(sel)}).click(); return 1;`);
const out = {};
try {
  await cdp('Target.setDiscoverTargets', {discover: false}).catch(() => {});
  if (MODE === 'check') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    Object.assign(out, await p.ev(`return {kinds: [...new Set([...D.querySelectorAll('.nc[data-kind]')].map(c => c.dataset.kind))].sort(),
      cards: D.querySelectorAll('.nc').length, boxes: D.querySelectorAll('.nc textarea[data-words]').length,
      tags: [...D.querySelectorAll('.nc .tag')].map(t => t.textContent), groups: [...D.querySelectorAll('.ny .grp')].map(g => g.textContent),
      order: (D.querySelector('.ny .order') || {}).textContent, send: (D.querySelector('#p-top [data-send]') || {}).textContent,
      shown: [...D.querySelectorAll('.nc')].map(c => c.dataset.q)};`));
    await click(p, '[data-nyplain]');
    await p.until(`!D.querySelector('.ny .grp')`);
    out.plainOrder = await p.ev(`return [...D.querySelectorAll('.nc')].map(c => +c.dataset.q.slice(1));`);
    await click(p, '[data-nyplain]');
    await p.nav(BASE + '#running', `D.querySelector('.runlog')`);
    await p.until(`D.querySelector('.runlog')`);
    out.runlog = await p.ev(`return {lines: D.querySelectorAll('.runlog .ln').length, steps: [...D.querySelectorAll('.runlog .ln .btn')].map(b => b.textContent),
      runChip: (D.querySelector('[role=tab][aria-controls], #p-tabs') || D.body).textContent.match(/Running\\s*\\d/) ? 'count' : 'none'};`);
    const ph = await page(390, 'light');
    await ph.nav(BASE + '#questions');
    out.phone = await ph.ev(`const de = D.documentElement, over = [...D.querySelectorAll('.nc')].flatMap(c => { const r = Math.min(390, c.getBoundingClientRect().right) + 0.5; return [c, ...c.querySelectorAll('*')].filter(e => e.getClientRects().length && (e.getBoundingClientRect().right > (e === c ? 390.5 : r) || (e.clientWidth && e.scrollWidth > e.clientWidth + 1 && !/TEXTAREA|svg|text/.test(e.tagName)))).map(e => (e.className && e.className.baseVal === undefined ? e.className : e.tagName) + ' in ' + c.dataset.q); });  // past the screen, past its card, or text clipped in a box
      return {scrollW: de.scrollWidth, clientW: de.clientWidth, over: over.slice(0, 8), cards: D.querySelectorAll('.nc').length,
        setAsideLabels: [...D.querySelectorAll('.nc [data-later] .tl')].every(t => t.getBoundingClientRect().width > 0)};`);
  } else if (MODE === 'fix' || MODE === 'fixshots') {
    // r16 fix: Needs you has no bar of its own; each thing it held is where the round15 proposal puts it
    const shots = MODE === 'fixshots';
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    await p.until(`D.querySelector('#p-top [data-gnote]')`);
    out.ny = await p.ev(`return {bar: !!D.querySelector('#p-main .qbar'), sends: D.querySelectorAll('#p-main [data-sendopen], #p-main .qbsend').length,
      gen: !!D.querySelector('#p-main [data-genopen]'), note: D.querySelector('#p-top [data-gnote]').textContent.trim(),
      plainRow: (() => { const o = D.querySelector('.ny .order').getBoundingClientRect(), s = D.querySelector('.ny .nyset').getBoundingClientRect(); return Math.abs(o.top - s.top) < 12 && D.querySelector('.ny .nyset').classList.contains('small'); })(),
      picker: (D.querySelector('#p-top .dd .badge.qw') || {}).textContent};`);
    if (shots) await p.shoot('needs-you-1440-light.png');
    // Note: General feedback, typed and kept; it heads the next Send
    await click(p, '#p-top [data-gnote]');
    await p.until(`D.querySelector('.qgen textarea')`);
    await type(p, '.qgen textarea', 'Please keep the same tests for the next round.');
    if (shots) await p.shoot('note-1440-light.png');
    await click(p, '.qgen [data-genclose]');
    await p.until(`!D.querySelector('.qgen') && D.querySelector('#p-top [data-gnote][aria-label*=written]')`, 10000);
    // the decided count heads the Send list
    await click(p, '#p-top [data-send]');
    await p.until(`D.querySelector('.qsend .sdec')`);
    out.send = await p.ev(`return {dec: D.querySelector('.qsend .sdec').textContent, gen: D.querySelector('.qsend [data-general]').value, buttons: D.querySelectorAll('[data-send]').length};`);
    if (shots) await p.shoot('send-1440-light.png');
    await click(p, '.qsend [data-sendclose].btn');
    await p.until(`!D.querySelector('.qsend')`);
    // Reference: the review document's two views
    await p.nav(BASE + '#reference', `D.querySelector('.rf-qdoc')`);
    out.ref = await p.ev(`return [...D.querySelectorAll('.rf-qdoc [data-qview]')].map(b => b.textContent.trim());`);
    if (shots) await p.shoot('reference-1440-light.png');
    // Note over another tab
    await click(p, '#p-top [data-gnote]');
    await p.until(`D.querySelector('.qhost .qgen textarea')`);
    out.noteOver = await p.ev(`return {words: D.querySelector('.qhost .qgen textarea').value, tab: location.hash};`);
    await click(p, '.qgen [data-genclose]');
    await click(p, '.rf-qdoc [data-qview="doc"]');
    await p.until(`D.querySelector('#p-main .aa.qdoc') && D.querySelector('#p-main .qbar [data-view="doc"][aria-pressed="true"]')`);
    out.doc = await p.ev(`return {hash: location.hash, back: !!D.querySelector('#p-main .qbar [data-view="ny"]')};`);
    // History: the state filters, each opening Cards only at it
    await p.nav(BASE + '#history', `D.querySelector('.h-qst')`);
    out.hist = await p.ev(`return [...D.querySelectorAll('.h-qst [data-qst]')].map(b => b.textContent.trim());`);
    if (shots) await p.shoot('history-1440-light.png');
    await click(p, '.h-qst [data-qst="wait"]');
    await p.until(`D.querySelector('#p-main .qbar [data-filter="wait"][aria-pressed="true"]')`);
    out.filter = await p.ev(`return {hash: location.hash, view: !!D.querySelector('#p-main .qbar [data-view="list"][aria-pressed="true"]')};`);
    // back to Needs you, for the next open
    await click(p, '#p-main .qbar [data-view="ny"]');
    await p.until(`D.querySelector('.ny')`);
    out.kinds = await p.ev(`return Object.fromEntries([...D.querySelectorAll('.nc')].map(c => [c.dataset.q, (c.querySelector('.tag') || {}).textContent || '']));`);
    await p.close();
    const ph = await page(390, 'light');
    await ph.nav(BASE + '#questions');
    out.phone = await ph.ev(`const de = D.documentElement; return {bar: !!D.querySelector('#p-main .qbar'), note: !!D.querySelector('#p-top [data-gnote]') && D.querySelector('#p-top [data-gnote]').getBoundingClientRect().right <= 390,
      scrollW: de.scrollWidth, clientW: de.clientWidth, plainRow: Math.abs(D.querySelector('.ny .order').getBoundingClientRect().top - D.querySelector('.ny .nyset').getBoundingClientRect().top) < 12};`);
    if (shots) {
      await ph.shoot('needs-you-390-light.png');
      await ph.ev(`D.querySelector('#p-top [data-gnote]').click(); return 1;`); await ph.until(`D.querySelector('.qgen textarea')`);
      await ph.shoot('note-390-light.png');
      await ph.ev(`D.querySelector('.qgen [data-genclose]').click(); return 1;`);
      await ph.ev(`D.querySelector('#p-top [data-menu="nav"]').click(); return 1;`); await ph.until(`D.querySelector('#p-layer .mi, #p-layer [data-proj], #p-layer [data-gothis]')`);
      await ph.shoot('menu-390-light.png');
    }
    await ph.close();
  } else if (MODE === 'probe') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#running', 'D.body');
    await wait(20000);
    out.text = await p.ev(`return (D.querySelector('#p-main') || D.body).innerHTML.slice(0, 1500);`);
  } else if (MODE === 'flow') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    await click(p, '.nc[data-q="c39299"] [data-opt="merge"]');
    await p.until(`D.querySelector('.nc[data-q="c39299"] [data-opt="merge"][aria-pressed="true"]')`);
    await type(p, '.nc[data-q="c39299"] textarea[data-words]', 'Merge, and tell staff before it goes live.');
    await type(p, '.nc[data-q="c39224"] textarea[data-words]', 'It starts at 7 PM.');
    await p.until(`[...D.querySelectorAll('.nsv .nok')].length >= 2`, 10000);
    out.marks = await p.ev(`return [...D.querySelectorAll('.nsv')].filter(e => e.textContent.trim()).map(e => e.textContent.trim());`);
    out.server = await p.ev(`return (await (await fetch('proto/data/drafts.json', {cache: 'no-store'})).json()).drafts;`);
    // reload: the words and the pick are still there
    await p.nav(BASE + '#questions');
    out.reload = await p.ev(`return {words: D.querySelector('.nc[data-q="c39299"] textarea[data-words]').value, pick: !!D.querySelector('.nc[data-q="c39299"] [data-opt="merge"][aria-pressed="true"]'),
      alone: D.querySelector('.nc[data-q="c39224"] textarea[data-words]').value};`);
    // another device (a new profile: nothing in its browser): the server's copy comes back
    const p2 = await page(1440, 'light');
    await p2.nav(BASE + '#questions');
    await p2.until(`D.querySelector('.nc[data-q="c39299"] textarea[data-words]').value`, 10000);
    out.device2 = await p2.ev(`return {words: D.querySelector('.nc[data-q="c39299"] textarea[data-words]').value, alone: D.querySelector('.nc[data-q="c39224"] textarea[data-words]').value,
      pick: !!D.querySelector('.nc[data-q="c39299"] [data-opt="merge"][aria-pressed="true"]')};`);
    await p2.close();
    // Send: the list shows each answer with his words, then the round goes
    await p.ev(`D.querySelector('#p-top [data-send]').click(); return 1;`);
    await p.until(`D.querySelector('.qsend [data-send]')`);
    out.sheet = await p.ev(`return D.querySelector('.qsend').textContent.replace(/\\s+/g, ' ');`);
    await p.until(`!D.querySelector(".qsend [data-send]").disabled`, 60000);  // Send waits until every feed is read
    await click(p, ".qsend [data-send]");
    await wait(1000); out.sending = await p.ev(`return (D.querySelector(".qsend") || D.body).textContent.replace(/\\s+/g, " ").slice(0, 300);`);
    await p.until(`/Sent \\d+ items?:|Send failed|Nothing new was sent/.test(D.body.textContent)`, 60000);
    out.receipt = await p.ev(`return (D.body.textContent.match(/(Sent \\d+ items?:|Send failed|Nothing new was sent)[^.]*/) || [""])[0];`);
    await wait(1500);
    out.after = await p.ev(`return {cards: [...D.querySelectorAll('.nc')].map(c => c.dataset.q), server: (await (await fetch('proto/data/drafts.json', {cache: 'no-store'})).json()).drafts};`);
  } else if (MODE === 'shots') {
    for (const [w, th, name] of [[1440, 'light', 'needs-you-1440-light.png'], [1440, 'dark', 'needs-you-1440-dark.png'], [390, 'light', 'needs-you-390-light.png']]) {
      const p = await page(w, th);
      await p.nav(BASE + '#questions');
      // a picked answer with words, and one in words alone, so the Saved marks show
      if (w === 1440 && th === 'light') {
        await click(p, '.nc[data-q="c39019"] [data-opt="yes"]'); await p.until(`D.querySelector('.nc[data-q="c39019"] [aria-pressed="true"]')`);
        await type(p, '.nc[data-q="c39019"] textarea[data-words]', 'Yes, and keep the same tests.');
        await p.until(`D.querySelector('.nc[data-q="c39019"] .nok')`, 10000);
        await p.ev(`D.activeElement.blur(); return 1;`);
      }
      await p.shoot(name);
      if (w === 390) { await p.ev(`D.querySelector('.nc[data-kind="action"]').scrollIntoView(); return 1;`); await p.shoot('needs-you-390-light-action.png'); }
      if (w === 1440 && th === 'light') {
        for (const k of ['look', 'action', 'agent_rule', 'product', 'fact', 'pick_look', 'plan']) {
          await p.ev(`const c = D.querySelector('.nc[data-kind="${k}"]'); W.scrollTo(0, c.getBoundingClientRect().top + W.scrollY - 70); return 1;`);
          await p.shoot(`card-${k}-1440-light.png`);
        }
        await p.nav(BASE + '#running', `D.querySelector('.runlog')`); await p.until(`D.querySelector('.runlog')`);
        await p.ev(`D.querySelector('.runlog').scrollIntoView(); W.scrollBy(0, -70); return 1;`);
        await p.shoot('running-log-1440-light.png');
      }
      await p.close();
    }
    out.shots = 'ok';
  }
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
