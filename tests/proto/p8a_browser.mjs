// P8a in a real browser (system Chrome, headless, CDP pipe): classic's tests for each gap, re-pointed at the new view.
//   node p8a_browser.mjs <base url> <archived page base url> check | shots <dir>
// check: each gap at 1440 and at 390 (in a 390px iframe), what it shows and its page width. shots: each gap at 1440 light and
// dark and 390 light. Prints one JSON line. The plumbing is p3_browser.mjs's, kept apart so each round's worker edits its own file.
import {spawn} from 'node:child_process';
import {writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE, ARCH, MODE, OUT] = process.argv.slice(2);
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

// Each gap: where it opens, what it waits for, what it does first, and what it reads (D: the page's document).
const GAPS = {
  // classic: tests/browser/test_plans_index.py, test_plans_sections.py (D2), and the newest revision marked against the one before (D5)
  plans: {base: () => BASE, hash: 'reference', ready: `D.querySelector('.r8row[data-ref="dns-records"]')`,
    act: `D.querySelector('.r8row[data-ref="dns-records"]').click();`, after: `D.querySelector('.vlist')`,
    show: `(D.querySelector('.r8bar') || D.body).scrollIntoView({block: 'start'});`,
    read: `const t = e => e ? e.textContent.replace(/\\s+/g, ' ').trim() : null;
      return {rows: [...D.querySelectorAll('.r8row[data-ref]')].map(b => [b.dataset.ref, t(b.querySelector('.s'))]),
        chips: [...D.querySelectorAll('[data-sec]')].map(t), kinds: [...D.querySelectorAll('.rf-chips [data-kind]')].map(t),
        revs: [...D.querySelectorAll('.vlist .vrow')].map(t), revbar: t(D.querySelector('.revbar')),
        ins: [...D.querySelectorAll('.p-view.tab-reference ins')].filter(e => !e.closest('.revbar')).map(t),
        del: [...D.querySelectorAll('.p-view.tab-reference del')].filter(e => !e.closest('.revbar')).map(t)};`},
  // classic: tests/browser/test_archive_browser.py
  archived: {base: () => ARCH, hash: 'questions', ready: `D.querySelector('.p-view.tab-questions .nc')`,
    read: `const v = D.querySelector('.p-view.tab-questions'), t = e => e ? e.textContent.replace(/\\s+/g, ' ').trim() : null;
      return {ro: D.body.classList.contains('p-ro'), send: !!D.querySelector('#p-top [data-send]'), fab: !D.getElementById('p-fab').hidden,
        note: !!D.querySelector('#p-top [data-gnote]'), need: !!D.querySelector('#p-top .badge.qw'), chip: t(D.querySelector('#p-top .p-ro-chip')), waiting: t(D.querySelector('[data-chip="questions"]')),
        cards: v.querySelectorAll('.nc').length, prompts: v.querySelectorAll('.nc h3').length, roMarks: v.querySelectorAll('.nc .p-ro-chip').length,
        textareas: v.querySelectorAll('textarea').length, choices: v.querySelectorAll('[data-pick]').length, head: t(v.querySelector('.nyhead .order'))};`},
  // the same page, not archived: answers and Send are there (classic's test removes the marker and sees needs again)
  live: {base: () => BASE, hash: 'questions', ready: `D.querySelector('.p-view.tab-questions .nc')`, noShot: true,
    read: `const v = D.querySelector('.p-view.tab-questions');
      return {ro: D.body.classList.contains('p-ro'), send: !!D.querySelector('#p-top [data-send]'), textareas: v.querySelectorAll('textarea').length,
        roMarks: v.querySelectorAll('.p-ro-chip').length};`},
  // classic: tests/browser/test_long_pages_browser.py (Documents: "this page" Now · …, each archive page Finished · …)
  archive: {base: () => BASE, hash: 'links', ready: `D.querySelector('[data-archall]')`,
    act: `D.querySelector('[data-archall]').click();`, after: `D.querySelector('[data-arch]')`,
    read: `const v = D.querySelector('.p-view.tab-links'), t = e => e ? e.textContent.replace(/\\s+/g, ' ').trim() : null;
      return {archives: [...v.querySelectorAll('[data-arch]')].map(b => [b.dataset.arch, t(b.parentElement.querySelector('.l-sub'))]),
        me: t(v.querySelector('[data-goq]') && v.querySelector('[data-goq]').parentElement.querySelector('.l-sub'))};`},
};

async function open(gap, width, scheme) {
  const g = GAPS[gap];
  const {browserContextId} = await cdp('Target.createBrowserContext');
  const {targetId} = await cdp('Target.createTarget', {url: 'about:blank', browserContextId});
  const {sessionId} = await cdp('Target.attachToTarget', {targetId, flatten: true});
  const send = (m, p) => cdp(m, p, sessionId), phone = width === 390, url = g.base() + '#' + g.hash;
  await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', {width: phone ? 600 : width, height: phone ? 844 : 900, deviceScaleFactor: phone ? 2 : 1, mobile: false});
  await send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-color-scheme', value: scheme}]});
  const D = phone ? `const D = document.getElementById('ph').contentDocument;` : 'const D = document;';
  const ev = async expr => {
    const r = await send('Runtime.evaluate', {expression: `(async () => { ${D} ${expr} })()`, awaitPromise: true, returnByValue: true});
    if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expr, ms = 60000) => { const t = Date.now();
    while (Date.now() - t < ms) { if (await ev(`return !!(${expr});`).catch(() => false)) return; await wait(200); }
    throw Error(`${gap} at ${width}: timed out: ${expr}`); };
  if (phone) {  // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
    await send('Page.navigate', {url: g.base() + 'proto/data/none.json'});
    await wait(300);
    await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
  } else await send('Page.navigate', {url});
  await until(g.ready);
  await ev('await D.fonts.ready; return 1;');
  await wait(1200);  // late reads (the frame's, Running's) paint
  if (g.act) { await ev(g.act + ' return 1;'); await until(g.after); await wait(500); }
  if (g.show) await ev(g.show + ' return 1;');
  const got = await ev(`const de = D.documentElement; const r = (() => { ${g.read} })(); return {...r, scrollW: de.scrollWidth, clientW: de.clientWidth};`);
  if (MODE === 'shots' && !g.noShot) {
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y: 0, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${gap}-${width}-${scheme}.png`, Buffer.from(data, 'base64'));
  }
  await cdp('Target.closeTarget', {targetId});
  return got;
}

const out = {};
try {
  const runs = MODE === 'shots' ? [[1440, 'light'], [1440, 'dark'], [390, 'light']] : [[1440, 'light'], [390, 'light']];
  for (const gap of Object.keys(GAPS)) for (const [w, s] of runs) if (!(MODE === 'shots' && GAPS[gap].noShot)) out[`${gap}-${w}-${s}`] = await open(gap, w, s);
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
