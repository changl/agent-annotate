// Classic vs new view, the browser half of scripts/compare_views.py (M1 Max 16 and CI only): system Chrome, headless, mock
// keychain, over a CDP pipe, 1440 x 900, light.
//   node compare_views.mjs <base url> <classic|next|probe-classic|probe-next> <plan.json> [screenshot.png]
// For each planned decision, in order: mouse-wheel steps (100 px) over the card's list until its control is fully on screen,
// then his clicks and keys (CDP input, so isTrusted). Then Send, the shortest way each view offers. Every input is logged
// with its decision; compare_views.py tally() counts them. Prints one JSON line.
import {spawn} from 'node:child_process';
import {readFileSync, writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE, VIEW, PLAN, SHOT] = process.argv.slice(2);
const plan = JSON.parse(readFileSync(PLAN, 'utf8'));
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const chrome = spawn(CHROME, ['--headless=new', '--use-mock-keychain', '--password-store=basic', '--no-first-run', '--disable-background-networking', '--no-default-browser-check',
  '--hide-scrollbars', '--disable-gpu', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--remote-debugging-pipe', 'about:blank'],
  {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
process.on('exit', () => chrome.kill());
const pending = new Map(), listeners = [];
let id = 0, buf = '';
chrome.stdio[4].setEncoding('utf8');
chrome.stdio[4].on('data', c => { buf += c; const ms = buf.split('\0'); buf = ms.pop();
  for (const raw of ms) { const m = JSON.parse(raw); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } else if (m.method) listeners.forEach(f => f(m)); } });
const cdp = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const k = ++id, t = setTimeout(() => { pending.delete(k); rej(Error(method + ' timed out')); }, 60000);
  pending.set(k, m => { clearTimeout(t); m.error ? rej(Error(method + ': ' + m.error.message)) : res(m.result); });
  chrome.stdio[3].write(JSON.stringify({id: k, method, params, sessionId}) + '\0');
});

const out = {view: VIEW, events: [], answered_ms: [], loads: 0};
let D = null, t0 = 0;
try {
  const {browserContextId} = await cdp('Target.createBrowserContext');
  const {targetId} = await cdp('Target.createTarget', {url: 'about:blank', browserContextId});
  const {sessionId} = await cdp('Target.attachToTarget', {targetId, flatten: true});
  const send = (m, p) => cdp(m, p, sessionId);
  globalThis.SID = sessionId;
  await send('Page.enable');
  let opened = 0;
  listeners.push(m => { if (m.sessionId === sessionId && m.method === 'Page.loadEventFired') opened++; });
  await send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 900, deviceScaleFactor: 1, mobile: false});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: 'light'}]});
  const ev = async expr => {
    const r = await send('Runtime.evaluate', {expression: `(async () => { const D = document; ${expr} })()`, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expr, ms = 60000) => { const t = Date.now();
    while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return; await wait(100); }
    throw Error('timed out: ' + expr); };
  // [x, y, w, h, whether his click at its middle lands on it: not under a sticky bar]
  const box = sel => ev(`const e = D.querySelector(${JSON.stringify(sel)}); if (!e) return null; const b = e.getBoundingClientRect();
    return [b.x, b.y, b.width, b.height, e.contains(D.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2))];`);
  // his wheel: over the card's own list, 100 px a step, until the control is wholly on screen and uncovered (at most 200 steps)
  const reach = async (sel, d) => {
    for (let i = 0; i < 200; i++) {
      const b = await box(sel);
      if (!b) throw Error('missing ' + sel);
      const [x, y, w, h, hit] = b;
      if (y >= 0 && y + h <= 900 && w > 0 && hit) return;
      const dy = y + h / 2 < 450 ? -100 : 100;  // above the middle: bring it down; below: up
      await send('Input.dispatchMouseEvent', {type: 'mouseWheel', x: Math.min(Math.max(x + w / 2, 5), 1435), y: 450, deltaX: 0, deltaY: dy});
      out.events.push({d, type: 'wheel', dy});
      await wait(60);
    }
    throw Error('could not scroll to ' + sel);
  };
  const tap = async (sel, d) => {
    await reach(sel, d);
    const [x, y, w, h] = await box(sel);
    for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', {type, x: x + w / 2, y: y + h / 2, button: 'left', clickCount: 1});
    out.events.push({d, type: 'click'});
  };
  const type = async (text, d) => { for (const ch of text) {
    await send('Input.dispatchKeyEvent', {type: 'keyDown', key: ch, text: ch}); await send('Input.dispatchKeyEvent', {type: 'keyUp', key: ch});
    out.events.push({d, type: 'key'}); } };

  const NEXT = VIEW.endsWith('next');
  // classic keeps its theme in the browser (dark unless chosen); the light one, as the new view follows the light system
  if (!NEXT) await send('Page.addScriptToEvaluateOnNewDocument', {source: `try { localStorage.setItem('annotate:theme', 'light'); } catch {}`});
  const card = q => NEXT ? `.nc[data-q="${q}"]` : `#comment-list .citem[data-comment-id="${q}"]`;
  // an option by its id, else by its label (classic's own ids replace a few: accept, reject)
  const option = (q, o, label) => ev(`const c = D.querySelector(${JSON.stringify(card(q))});
    const bs = [...c.querySelectorAll(${JSON.stringify(NEXT ? '[data-pick][data-opt]:not(.quick)' : '.decision-btn')})];
    const b = bs.find(b => (b.dataset.opt || b.dataset.optionId || b.dataset.decisionAction) === ${JSON.stringify(o)})
      || bs.find(b => (b.querySelector('b, .decision-opt-label') || b).textContent.replace(/^\\d+\\.\\s*/, '').trim() === ${JSON.stringify(label || '')});
    if (!b) return null;  // a selector that outlives the page's redraws
    const [k, v] = b.dataset.opt ? ['data-opt', b.dataset.opt] : b.dataset.optionId ? ['data-option-id', b.dataset.optionId] : ['data-decision-action', b.dataset.decisionAction];
    return ${JSON.stringify(card(q) + ' ' + (NEXT ? '[data-pick]' : '.decision-btn'))} + '[' + k + '="' + CSS.escape(v) + '"]' + ${JSON.stringify(NEXT ? ':not(.quick)' : '')};`);

  t0 = Date.now();
  await send('Page.navigate', {url: BASE + (NEXT ? '#questions' : '')});
  if (!VIEW.startsWith('probe')) {
    await until(NEXT ? `D.querySelectorAll('.nc[data-q] [data-opt]').length` : `D.querySelectorAll('#comment-list .citem .decision-btn').length`);
    out.ready_ms = Date.now() - t0;
    for (const [i, d] of plan.entries()) {
      if (d.option) {
        const sel = await option(d.id, d.option, d.label);
        if (!sel) throw Error(`no option ${d.option} on ${d.id}`);
        await tap(sel, i);
      } else {  // his words: classic's note box then Add note; the new view's words box is the answer
        await tap(NEXT ? `[data-words="${d.id}"]` : `${card(d.id)} .decision-say-ta`, i);
        await type(d.words, i);
        if (!NEXT) await tap(`${card(d.id)} [data-note-action="add"]`, i);
      }
      await until(NEXT ? `(() => { const c = D.querySelector('${card(d.id)}'); return c && (c.querySelector('[aria-pressed="true"]') || (c.querySelector('[data-words]') || {}).value === ${JSON.stringify(d.words || '\0')}); })()`
        : `D.querySelector('#send-count') && D.querySelector('#send-count').textContent.trim() === '${i + 1}'`);
      out.answered_ms.push(Date.now() - t0);
    }
    // Send: classic's top Send, then its confirm; the new view's top Send, then the sheet's
    if (NEXT) { await tap(`#p-top [data-send]`, 'send'); await until(`D.querySelector('.qsend [data-send]') && !D.querySelector('.qsend [data-send]').disabled`); await tap(`.qsend [data-send]`, 'send'); }
    else { await tap(`#send-btn`, 'send'); await until(`D.querySelector('#round-submit-btn') && D.querySelector('#round-submit-btn').offsetParent`); await tap(`#round-submit-btn`, 'send'); }
    await until(NEXT ? `/Sent \\d+ items?:|Send failed|Nothing new was sent/.test(D.body.textContent)`
      : `D.querySelector('#send-count').textContent.trim() === '0' && !(D.querySelector('#round-confirm-backdrop') || {}).offsetParent || /failed/i.test((D.querySelector('#round-confirm-sub') || {}).textContent || '')`, 120000);
    out.sent_ms = Date.now() - t0;
    out.receipt = NEXT ? await ev(`return (D.body.textContent.match(/(Sent \\d+ items?:|Send failed|Nothing new was sent)[^.]*/) || [''])[0];`)
      : await ev(`return 'classic send count ' + D.querySelector('#send-count').textContent.trim() + '; ' + ((D.querySelector('#round-confirm-sub') || {}).textContent || '');`);
    out.loads = opened - 1;
  }
  if (VIEW.startsWith('probe')) {
    await until(NEXT ? `D.querySelectorAll('.nc[data-q] [data-opt]').length` : `D.querySelectorAll('#comment-list .citem .decision-btn').length`);
    const pic = plan.find(d => d.pic);
    if (pic) { await ev(`D.querySelector(${JSON.stringify(card(pic.id))}).scrollIntoView({block: 'center'}); return 1;`); }
    await wait(1500);  // classic redraws its list once after the first open: put the card in view again
    if (pic) { await ev(`D.querySelector(${JSON.stringify(card(pic.id))}).scrollIntoView({block: ${JSON.stringify(NEXT ? 'center' : 'start')}}); return 1;`); await wait(500); }
    out.probe = await ev(`return {title: D.title, url: location.href, citems: D.querySelectorAll('.citem').length, nc: D.querySelectorAll('.nc[data-q]').length,
      opts: D.querySelectorAll('[data-opt]').length, decbtn: D.querySelectorAll('.decision-btn, .annotate-decision-btn').length, words: D.querySelectorAll('[data-words]').length,
      ids: [...D.querySelectorAll('[data-q], [data-comment-id]')].map(e => (e.dataset.q || e.dataset.commentId)).slice(0, 40),
      text: D.body.innerText.slice(0, 1500)};`);
    const s = await send('Page.captureScreenshot', {format: 'png'});
    writeFileSync(SHOT, Buffer.from(s.data, 'base64'));
  }
} catch (e) {
  out.error = String(e && e.stack || e);
  try { const s = await cdp('Page.captureScreenshot', {format: 'png'}, globalThis.SID); writeFileSync(PLAN.replace(/plan\.json$/, `error-${VIEW}.png`), Buffer.from(s.data, 'base64')); } catch {}
}
console.log(JSON.stringify(out));
process.exit(0);
