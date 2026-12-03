// Round 21 meters in a real browser (M1 Max 16 and CI only): system Chrome, headless, mock keychain, over a CDP pipe.
//   node meters_browser.mjs <base url>
// On the r16 fixture page (flagged): Needs you opens, one card is brought into view, held there 1.5 s, then answered with his
// own input (CDP clicks and keys, so isTrusted): its option, a click in its words box, two keys. Send goes. Prints one JSON line:
// what was done and what Send wrote; the test reads the stored decision.meter from the page's store.
import {spawn} from 'node:child_process';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE] = process.argv.slice(2);
const Q = 'c39299', CARD = `.nc[data-q="${Q}"]`;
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

const out = {clicks: 0, keys: 0};
try {
  const {browserContextId} = await cdp('Target.createBrowserContext');
  const {targetId} = await cdp('Target.createTarget', {url: 'about:blank', browserContextId});
  const {sessionId} = await cdp('Target.attachToTarget', {targetId, flatten: true});
  const send = (m, p) => cdp(m, p, sessionId);
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 900, deviceScaleFactor: 1, mobile: false});
  // every write the page makes, so the test sees Send used only the requests it already makes
  await send('Page.addScriptToEvaluateOnNewDocument', {source: `window.__sent = []; const f = window.fetch; window.fetch = (u, o) => {
    if (o && o.method && o.method !== 'GET') window.__sent.push([String(u).replace(/^.*?\\/((api|proto)\\/)/, '$1'), o.body && o.body[0] === '{' ? JSON.parse(o.body) : null]);
    return f(u, o); };`});
  const ev = async expr => {
    const r = await send('Runtime.evaluate', {expression: `(async () => { const D = document; ${expr} })()`, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expr, ms = 60000) => { const t = Date.now();
    while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return; await wait(200); }
    throw Error('timed out: ' + expr); };
  const tap = async sel => {  // his click: a real mouse press and release at the element's middle
    const [x, y] = await ev(`const b = D.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2];`);
    for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount: 1});
    out.clicks++; };
  const key = async ch => { await send('Input.dispatchKeyEvent', {type: 'keyDown', key: ch, text: ch}); await send('Input.dispatchKeyEvent', {type: 'keyUp', key: ch}); out.keys++; };

  await send('Page.navigate', {url: BASE + '#questions'});
  await until(`D.readyState === 'complete' && D.querySelector('${CARD} [data-opt="merge"]')`);
  await ev(`D.querySelector('${CARD}').scrollIntoView({block: 'center'}); return 1;`);
  const t0 = Date.now(); await wait(1500);
  await tap(`${CARD} [data-opt="merge"]`);
  await until(`D.querySelector('${CARD} [data-opt="merge"][aria-pressed="true"]')`);
  await tap(`${CARD} textarea[data-words]`);
  await key('o'); await key('k');
  await until(`D.querySelector('${CARD} textarea[data-words]').value === 'ok'`);
  out.held_ms = Date.now() - t0;
  out.visible = await ev(`return D.querySelectorAll('${CARD} *').length;`);  // nothing drawn for the meter: compared against the base branch
  // Send: the top bar's, then the sheet's (not his card: they are no clicks on it)
  await ev(`D.querySelector('#p-top [data-send]').click(); return 1;`);
  await until(`D.querySelector('.qsend [data-send]') && !D.querySelector('.qsend [data-send]').disabled`);
  await ev(`D.querySelector('.qsend [data-send]').click(); return 1;`);
  await until(`/Sent \\d+ items?:|Send failed|Nothing new was sent/.test(D.body.textContent)`);
  out.receipt = await ev(`return (D.body.textContent.match(/(Sent \\d+ items?:|Send failed|Nothing new was sent)[^.]*/) || [''])[0];`);
  out.sent = await ev(`return window.__sent;`);
  out.left = await ev(`return JSON.parse(localStorage.getItem('annotate-proto:q:meter') || 'null');`);
} catch (e) { out.error = String(e && e.stack || e); }
console.log(JSON.stringify(out));
process.exit(0);
