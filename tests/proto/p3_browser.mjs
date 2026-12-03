// P3 in a real browser (system Chrome, headless, CDP pipe): every tab of any project's page.
//   node p3_browser.mjs <base url> check | shots <dir> <name>
// check: each tab at 390 (a 390px iframe), its page width and whether it could be read. shots: each tab at 1440 and 390, light.
// Prints one JSON line. The plumbing is r18_browser.mjs's, kept apart so each round's worker edits its own file.
import {spawn} from 'node:child_process';
import {writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE, MODE, OUT, NAME] = process.argv.slice(2);
const TABS = ['questions', 'reference', 'running', 'analytics', 'history', 'links'];
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const chrome = spawn(CHROME, ['--headless=new', '--use-mock-keychain', '--password-store=basic', '--no-first-run', '--disable-background-networking', '--no-default-browser-check',
  '--hide-scrollbars', '--disable-gpu', '--remote-debugging-pipe', 'about:blank'], {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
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

async function open(width, tab) {
  const {browserContextId} = await cdp('Target.createBrowserContext');
  const {targetId} = await cdp('Target.createTarget', {url: 'about:blank', browserContextId});
  const {sessionId} = await cdp('Target.attachToTarget', {targetId, flatten: true});
  const send = (m, p) => cdp(m, p, sessionId), phone = width === 390, url = BASE + '#' + tab;
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {width: phone ? 600 : width, height: phone ? 844 : 900, deviceScaleFactor: phone ? 2 : 1, mobile: false});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: 'light'}]});
  const D = phone ? `const D = document.getElementById('ph').contentDocument;` : 'const D = document;';
  const ev = async expr => {
    const r = await send('Runtime.evaluate', {expression: `(async () => { ${D} ${expr} })()`, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expr, ms = 60000) => { const t = Date.now();
    while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return; await wait(200); }
    throw Error(`${tab} at ${width}: timed out: ${expr}`); };
  if (phone) {  // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
    await send('Page.navigate', {url: BASE + 'proto/data/none.json'});
    await wait(300);
    await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
  } else await send('Page.navigate', {url});
  await until(`D && D.querySelector('.p-view.tab-${tab}') && D.querySelector('.p-view.tab-${tab}').children.length`);
  await ev('await D.fonts.ready; return 1;');
  await wait(1200);  // late reads (the frame's, Running's) paint
  const got = await ev(`const de = D.documentElement, v = D.querySelector('.p-view.tab-${tab}');
    return {scrollW: de.scrollWidth, clientW: de.clientWidth, unread: /could not be read/.test(v.textContent), words: v.textContent.trim().split(/\\s+/).length};`);
  if (MODE === 'shots') {
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y: 0, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${NAME}-${tab}-${width}-light.png`, Buffer.from(data, 'base64'));
  }
  await cdp('Target.closeTarget', {targetId});
  return got;
}

const out = {};
try {
  for (const w of MODE === 'shots' ? [1440, 390] : [390]) for (const t of TABS) out[`${t}-${w}`] = await open(w, t);
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
