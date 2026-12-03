// r16 track: Keeping an eye on in a real browser (system Chrome, headless, CDP pipe), over the sandboxed r16_watch_fixture page.
//   node r16_watch_browser.mjs <base url> check|shots [shot dir]
// Prints one JSON line. The browser plumbing is r16_browser.mjs's, kept apart so the two rounds' workers never edit one file.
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

async function page(width, theme) {
  const {browserContextId} = await cdp('Target.createBrowserContext');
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
  // r18: the list is at the top of Running; Needs you has the cards and their ⋯ › Keep an eye on this
  const nav = async (url, ready = /#running$/.test(url) ? `D.querySelector('#wl .watch')` : `D.querySelector('.ny .nc')`) => {
    if (phone) {  // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
      await send('Page.navigate', {url: BASE + 'proto/data/none.json'});
      await wait(300);
      await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
      await until(`D && D.readyState === 'complete' && W.location.href !== 'about:blank'`);
    } else { await send('Page.navigate', {url}); await until(`D.readyState === 'complete'`); }
    await until(ready);
  };
  const shoot = async name => {
    await ev(`await D.fonts.ready; return 1;`);
    await wait(400);
    const y = phone ? 0 : await ev('return W.scrollY;');
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${name}`, Buffer.from(data, 'base64'));
  };
  return {ev, until, nav, shoot, close: () => cdp('Target.closeTarget', {targetId})};
}

const click = (p, sel) => p.ev(`D.querySelector(${JSON.stringify(sel)}).click(); return 1;`);
const rows = `[...D.querySelectorAll('#wl .wr')]`;
const titles = `${rows}.map(r => r.querySelector('.wtt').textContent)`;
const out = {};
try {
  if (MODE === 'check') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    const menu = await p.ev(`return {menu: D.querySelectorAll('.nc .nmenu [data-watch]').length, inNy: !!D.querySelector('#wl')};`);
    await p.nav(BASE + '#running');
    // at the top: nothing before it in Running, and above Running's own top line
    out.first = await p.ev(`const wl = D.querySelector('#wl'); return {above: !wl.previousElementSibling && wl.getBoundingClientRect().bottom <= D.querySelector('#p-runtop').getBoundingClientRect().top,
      before: wl.previousElementSibling ? wl.previousElementSibling.outerHTML.slice(0, 120) : '', parent: wl.parentElement.className,
      titles: ${titles}, status: ${rows}.map(r => r.querySelector('.ws').textContent), new: ${rows}.map(r => r.classList.contains('new')),
      stale: D.querySelector('#wl').textContent, heading: (D.querySelector('#wl .wh') || {}).textContent, ...${JSON.stringify(menu)}};`);
    // the phone: title and status; the update only while it is new
    const ph = await page(390, 'light');
    await ph.nav(BASE + '#running');
    out.phone = await ph.ev(`const de = D.documentElement; return {scrollW: de.scrollWidth, clientW: de.clientWidth,
      updates: ${rows}.map(r => !!r.querySelector('.wu') && r.querySelector('.wu').getBoundingClientRect().height > 0)};`);
    await ph.close();
    await click(p, '#wl [data-wmore]');
    await p.until(`D.querySelector('#wl .wr.open')`);
    out.opened = await p.ev(`const x = D.querySelector('#wl .wr.open .wx'); return {doneWhen: x.querySelector('.wln').textContent,
      older: x.querySelectorAll('.wln .d').length, stop: !!x.querySelector('[data-wstop]')};`);
    await wait(800);  // the seen write lands
    await p.nav(BASE + '#running');
    out.reload = {new: await p.ev(`return ${rows}.map(r => r.classList.contains('new'));`)};
    // ⋯ › Track as a milestone, then Send: the mark goes in the round's words
    await p.nav(BASE + '#questions');
    await click(p, '.nc[data-q="c39299"] [data-watch]');
    await p.until(`D.querySelector('.nc[data-q="c39299"] [data-watch]').textContent.includes('Stop')`);
    const marked = await p.ev(`return D.querySelector('.nc[data-q="c39299"] [data-watch]').textContent.trim();`);
    await p.nav(BASE + '#running');
    await p.until(`${rows}.length === 4`);
    out.marked = await p.ev(`return {titles: ${titles}, menu: ${JSON.stringify(marked)}};`);
    await p.ev(`D.querySelector('#p-top [data-send]').click(); return 1;`);
    await p.until(`D.querySelector('.qsend [data-send]')`);
    out.sheet = await p.ev(`return D.querySelector('.qsend').textContent.replace(/\\s+/g, ' ');`);
    await p.until(`!D.querySelector(".qsend [data-send]").disabled`, 60000);
    await click(p, '.qsend [data-send]');
    await p.until(`/Sent \\d+ items?:|Send failed|Nothing new was sent/.test(D.body.textContent)`, 60000);
    out.receipt = await p.ev(`return (D.body.textContent.match(/(Sent \\d+ items?:|Send failed|Nothing new was sent)[^.]*/) || [""])[0];`);
    await wait(1500);
    // a fifth, then a sixth: it asks which one to drop
    await p.nav(BASE + '#questions');
    await click(p, '.nc[data-q="c39305"] [data-watch]');
    await p.until(`D.querySelector('.nc[data-q="c39305"] [data-watch]').textContent.includes('Stop')`);
    await click(p, '.nc[data-q="c39019"] [data-watch]');
    await p.until(`D.querySelector('#wl .wask')`);  // r18: the sixth opens Running, where the list asks which to drop
    const buttons = await p.ev(`return D.querySelectorAll('#wl .wask [data-wdrop]').length;`);
    if (OUT) await p.shoot('track-sixth-1440-light.png');
    await click(p, '#wl .wask [data-wdrop="c:c39305"]');
    await p.until(`!D.querySelector('#wl .wask') && ${titles}.some(t => t.includes('Let server'))`);
    out.ask = {buttons, after: await p.ev(`return ${rows}.length;`), titles: await p.ev(`return ${titles};`)};
    // r19/#184 row parts: progress is read from the board in the background, so a reload draws it; then open the 6-task row
    await p.ev(`location.reload(); return 1;`);
    await wait(500);
    await p.until(`D.readyState === 'complete' && D.querySelector('#wl .wbc')`);
    await click(p, '#wl [data-wmore="FLD-hwkj"]');
    await p.until(`D.querySelector('#wl .wr.open .wkl')`);
    out.parts = await p.ev(`return {bars: ${rows}.map(r => (r.querySelector('.wbc') || {}).textContent || ''), segs: D.querySelectorAll('[data-wkey="FLD-hwkj"] .wsb i').length,
      kids: [...D.querySelectorAll('#wl .wr.open .wkl .bpill')].map(a => a.textContent), done: (D.querySelector('#wl .wr.open .wkl li:last-child') || {}).textContent,
      board: !!D.querySelector('#wl .wr.open .wxa a[href*="bead=FLD-hwkj"]')};`);
    await p.close();
  } else if (MODE === 'shots') {
    for (const [w, th, name] of [[1440, 'light', 'track-1440-light.png'], [1440, 'dark', 'track-1440-dark.png'], [390, 'light', 'track-390-light.png']]) {
      const p = await page(w, th);
      await p.nav(BASE + '#running');
      await p.shoot(name);
      await p.close();
    }
    // last, since opening a row clears its New for every device: a row opened (r18: in Running; the card's ⋯ is in Needs you)
    const p = await page(1440, 'light');
    await p.nav(BASE + '#running');
    await click(p, '#wl .wr.new [data-wmore]');
    await p.until(`D.querySelector('#wl .wr.open')`);
    await p.shoot('track-open-1440-light.png');
    await p.close();
    out.shots = 'ok';
  }
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
