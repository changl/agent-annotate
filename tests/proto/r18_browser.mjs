// r18 (his #177, #182) in a real browser (system Chrome, headless, CDP pipe), over the sandboxed r18_fixture page.
//   node r18_browser.mjs <base url> check|shots|real [shot dir]
// check: Needs you grouped with one grey bar a card, Keeping an eye on at the top of Running with its New mark, bead pills.
// shots: Needs you and Running at 1440 light and dark and 390 light. real: Needs you at 1440 light, on a copy that is only read.
// Prints one JSON line. The browser plumbing is r16_watch_browser.mjs's, kept apart so each round's worker edits its own file.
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
  const nav = async (url, ready = /#running$/.test(url) ? `D.querySelector('#wl .watch')` : `D.querySelector('.ny .nc')`) => {
    if (phone) {  // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
      await send('Page.navigate', {url: BASE + 'proto/data/none.json'});
      await wait(300);
      await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
      await until(`D && D.readyState === 'complete' && W.location.href !== 'about:blank'`);
    } else { await send('Page.navigate', {url}); await until(`D.readyState === 'complete'`); }
    await until(ready, 60000);
  };
  const shoot = async name => {
    await ev(`await D.fonts.ready; return 1;`);
    await wait(600);
    const y = phone ? 0 : await ev('return W.scrollY;');
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${name}`, Buffer.from(data, 'base64'));
  };
  return {ev, until, nav, shoot, close: () => cdp('Target.closeTarget', {targetId})};
}

// any CSS colour to sRGB through a canvas, then the WCAG contrast of the card's bar on the card
const CONTRAST = `const rgb = c => { const x = D.createElement('canvas').getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 1, 1); return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const lum = c => { const [r, g, b] = rgb(c).map(v => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };`;
const bars = `${CONTRAST} const cs = [...D.querySelectorAll('.nc')].map(n => getComputedStyle(n));
  return {width: [...new Set(cs.map(s => s.borderLeftWidth))], colors: [...new Set(cs.map(s => s.borderLeftColor))],
    contrast: Math.round(ratio(cs[0].borderLeftColor, cs[0].backgroundColor) * 100) / 100, line: Math.round(ratio(cs[0].borderTopColor, cs[0].backgroundColor) * 100) / 100};`;
const chip = `(D.querySelector('#p-tabs [data-chip="running"]') || {}).textContent || ''`;
const out = {};
try {
  if (MODE === 'check') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    // every card under its work's heading, a lone one too; the Plain list switch stays
    out.ny = await p.ev(`const hd = n => { for (let x = n.previousElementSibling; x; x = x.previousElementSibling) { if (x.matches('.grp')) return x.textContent; if (x.matches('.nyhead')) return null; } return null; };
      const cards = [...D.querySelectorAll('.ny .nc')], by = {};
      for (const c of cards) { const h = hd(c); by[h] = (by[h] || 0) + 1; }
      return {cards: cards.length, groups: by, plain: !!D.querySelector('[data-nyplain]'), watch: !!D.querySelector('#wl'),
        pills: Object.fromEntries(cards.filter(c => c.querySelector('.bpill')).map(c => [c.dataset.q, [...c.querySelectorAll('.bpill')].map(a => [a.textContent, a.getAttribute('href'), a.target])])),
        lead: (D.querySelector('.nc[data-q="c39231"] .lead') || {}).textContent || ''};`);
    out.bars = {light: await p.ev(bars)};
    await p.until(`${chip} === 'New'`);
    out.chip = {before: await p.ev(`return ${chip};`)};
    // the plain list: one list, no headings
    await p.ev(`D.querySelector('[data-nyplain]').click(); return 1;`);
    await p.until(`!D.querySelector('.ny .grp')`);
    out.plainList = await p.ev(`return D.querySelectorAll('.ny .nc').length;`);
    await p.ev(`D.querySelector('[data-nyplain]').click(); return 1;`);
    await p.until(`D.querySelector('.ny .grp')`);
    const dk = await page(1440, 'dark');
    await dk.nav(BASE + '#questions');
    out.bars.dark = await dk.ev(bars);
    await dk.close();
    // Running: the list first, with its pills; the log's lines carry theirs too
    await p.nav(BASE + '#running');
    await p.until(`D.querySelector('.runlog')`);
    out.run = await p.ev(`const wl = D.querySelector('#wl');
      return {first: !wl.previousElementSibling && wl.getBoundingClientRect().bottom <= D.querySelector('#p-runtop').getBoundingClientRect().top,
        rows: [...wl.querySelectorAll('.wr')].map(r => [r.querySelector('.wtt').textContent, [...r.querySelectorAll('.bpill')].map(a => a.getAttribute('href'))]),
        log: [...D.querySelectorAll('.runlog .bpill')].map(a => a.textContent), chip: ${chip}};`);
    // opening each new row clears the tab's mark
    for (let i = 0; i < 3 && await p.ev(`return !!D.querySelector('#wl .wr.new [data-wmore]');`); i++) { await p.ev(`D.querySelector('#wl .wr.new [data-wmore]').click(); return 1;`); await wait(300); }
    await p.until(`${chip} === ''`);
    out.chip.after = await p.ev(`return ${chip};`);
    await wait(800);  // the seen writes land
    await p.nav(BASE + '#running');
    await wait(1500);
    out.chip.reload = await p.ev(`return ${chip};`);
    await p.close();
    const ph = await page(390, 'light');
    out.phone = {};
    for (const k of ['questions', 'running']) {
      await ph.nav(BASE + '#' + k);
      out.phone[k] = await ph.ev(`const de = D.documentElement; return {scrollW: de.scrollWidth, clientW: de.clientWidth, pills: D.querySelectorAll('.bpill').length};`);
    }
    await ph.close();
  } else if (MODE === 'shots') {
    for (const [w, th] of [[1440, 'light'], [1440, 'dark'], [390, 'light']]) for (const k of ['questions', 'running']) {
      const p = await page(w, th);
      await p.nav(BASE + '#' + k);
      if (k === 'running') await p.until(`${chip} === 'New'`).catch(() => {});
      await p.shoot(`${k === 'questions' ? 'needs-you' : 'running'}-${w}-${th}.png`);
      await p.close();
    }
    out.shots = 'ok';
  } else if (MODE === 'real') {  // read only: open Needs you and take its first screen; nothing is clicked
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    out.real = await p.ev(`return {cards: D.querySelectorAll('.ny .nc').length, groups: D.querySelectorAll('.ny .grp').length, pills: D.querySelectorAll('.bpill').length};`);
    out.bars = await p.ev(bars);
    if (OUT) await p.shoot('needs-you-real-fld-1440-light.png');
    await p.close();
  }
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
