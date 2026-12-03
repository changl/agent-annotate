// r16 attach in a real browser: system Chrome, headless, over a CDP pipe (as r16_browser.mjs).
//   node r16_attach_browser.mjs <base url> flow|shots <sample files dir> [shot dir]
// The sample files (r16_attach_fixture.files) go in through the real picker input (DOM.setFileInputFiles), a drop and a paste.
import {spawn} from 'node:child_process';
import {writeFileSync} from 'node:fs';
import {setTimeout as wait} from 'node:timers/promises';

const [BASE, MODE, FILES, OUT] = process.argv.slice(2);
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
  const nav = async (url, ready = `D.querySelector('.ny .nc')`) => {
    if (phone) {  // the 390 iframe wrapper, on a same-origin page so the check reads inside the frame
      await send('Page.navigate', {url: BASE + 'proto/data/none.json'});
      await wait(300);
      await send('Runtime.evaluate', {expression: `document.documentElement.innerHTML = '<body style="margin:0;background:#888"><iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe></body>'; document.getElementById('ph').src = ${JSON.stringify(url)}; 1`});
      await until(`D && D.readyState === 'complete' && W.location.href !== 'about:blank'`);
    } else { await send('Page.navigate', {url}); await until(`D.readyState === 'complete'`); }
    await until(ready);
  };
  const shoot = async name => {
    await ev(`for (const i of D.images) { i.loading = 'eager'; i.decoding = 'sync'; } await D.fonts.ready; await Promise.allSettled([...D.images].map(i => i.decode())); return 1;`);
    await wait(400);
    const y = phone ? 0 : await ev('return W.scrollY;');
    const {data} = await send('Page.captureScreenshot', {format: 'png', clip: {x: 0, y, width: phone ? 390 : width, height: phone ? 844 : 900, scale: 1}});
    writeFileSync(`${OUT}/${name}`, Buffer.from(data, 'base64'));
  };
  // the real picker: the files go into the card's <input type=file>, as a phone or desk picker would put them
  const pick = async (sel, files) => {
    for (let i = 0; ; i++) {  // a redraw between the lookup and the pick replaces the node: look it up again
      try {
        const {root} = await send('DOM.getDocument', {depth: -1});
        const {nodeId} = await send('DOM.querySelector', {nodeId: root.nodeId, selector: sel});
        return await send('DOM.setFileInputFiles', {nodeId, files: files.map(f => `${FILES}/${f}`)});
      } catch (e) { if (i >= 4 || !/Could not find node|No node/.test(e.message)) throw e; await wait(500); }
    }
  };
  const reload = async () => { await send('Page.reload', {ignoreCache: true}); await wait(500); await until(`D.readyState === 'complete' && D.querySelector('.ny .nc')`); };
  return {send, ev, until, nav, reload, shoot, pick, close: () => cdp('Target.closeTarget', {targetId})};
}

const CARD = '.nc[data-q="c39223"]', THREE = ['eventcreate-page.png', 'FastLanesGiving Miami flyer.pdf', 'Chapter events December.xlsx'];
const chips = (p, sel) => p.ev(`return [...D.querySelectorAll(${JSON.stringify(sel + ' .att .fc')})].map(c => ({name: c.querySelector('.nm').textContent, size: c.querySelector('.sz').textContent, thumb: !!c.querySelector('img.ic'), badge: (c.querySelector('span.ic') || {}).textContent || '', up: c.classList.contains('up')}));`);
const type = (p, sel, text) => p.ev(`const t = D.querySelector(${JSON.stringify(sel)}); t.focus(); t.value = ${JSON.stringify(text)}; t.dispatchEvent(new Event('input', {bubbles: true})); t.blur(); return 1;`);
// a drop or a paste of made-up files on a box: [name, text body, type]
const fake = (p, how, sel, files) => p.ev(`const dt = new DataTransfer(); for (const [n, b, t] of ${JSON.stringify(files)}) dt.items.add(new File([b], n, {type: t}));
  const el = D.querySelector(${JSON.stringify(sel)});
  el.dispatchEvent(${how === 'drop' ? `new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true})` : `new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})`}); return 1;`);
const out = {};
try {
  if (MODE === 'flow') {
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    out.attach = await p.ev(`const b = D.querySelectorAll('.nc .sayw [data-addf]'), i = D.querySelector('${CARD} input[data-attin]');
      return {buttons: b.length, cards: D.querySelectorAll('.nc').length, accept: i.accept, capture: i.hasAttribute('capture'), multiple: i.multiple,
        rightEnd: [...b].every(x => Math.abs(x.getBoundingClientRect().right - x.closest('.sayw').getBoundingClientRect().right) < 12)};`);
    await p.pick(`${CARD} input[data-attin]`, THREE);
    await p.until(`D.querySelectorAll('${CARD} .att .fc:not(.up)').length === 3`);
    await type(p, `${CARD} textarea[data-words]`, 'The flyer HQ sent has the page link.');
    await p.until(`/Saved/.test(D.querySelector('${CARD} .nsv').textContent) && !/Saving/.test(D.querySelector('${CARD} .nsv').textContent)`, 10000);
    out.chips = await chips(p, CARD);
    out.saved = await p.ev(`return D.querySelector('${CARD} .nsv').textContent.replace(/\\s+/g, ' ').trim();`);
    // refused before upload (a program) and by the server (a page dressed as a picture); each says why
    await fake(p, 'drop', '.nc[data-q="c39224"] .sayw', [['tool.exe', 'MZ', 'application/octet-stream']]);
    await p.until(`D.querySelector('.nc[data-q="c39224"] .attno').textContent.trim()`);
    out.refused = await p.ev(`return D.querySelector('.nc[data-q="c39224"] .attno').textContent.replace(' OK', '').trim();`);
    await fake(p, 'drop', '.nc[data-q="c39224"] .sayw', [['photo.png', '<html><script>alert(1)</script></html>', 'image/png']]);
    await p.until(`/inside/.test(D.querySelector('.nc[data-q="c39224"] .attno').textContent)`);
    out.disguised = await p.ev(`return {why: D.querySelector('.nc[data-q="c39224"] .attno').textContent.replace(' OK', '').trim(), chips: D.querySelectorAll('.nc[data-q="c39224"] .att .fc').length};`);
    // Note: a pasted screenshot
    await p.ev(`D.querySelector('#p-top [data-gnote]').click(); return 1;`);
    await p.until(`D.querySelector('.qgen [data-addf]')`);
    await p.ev(`const c = D.createElement('canvas'); c.width = 40; c.height = 30; c.getContext('2d').fillRect(0, 0, 40, 30);
      const b = await new Promise(r => c.toBlob(r, 'image/png')); const dt = new DataTransfer(); dt.items.add(new File([b], 'image.png', {type: 'image/png'}));
      D.querySelector('.qgen textarea').dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); return 1;`);
    await p.until(`D.querySelectorAll('.qgen .att .fc:not(.up)').length === 1`);
    out.note = await chips(p, '.qgen');
    await p.until(`/written/.test(D.querySelector('#p-top [data-gnote]').getAttribute('aria-label'))`, 5000).catch(() => null);
    out.noteMark = await p.ev(`return D.querySelector('#p-top [data-gnote]').getAttribute('aria-label');`);
    await p.ev(`D.querySelector('.qgen [data-genclose]').click(); return 1;`);
    // a reload, and another device: the files are on the server with the draft
    await p.reload();
    await p.until(`D.querySelectorAll('${CARD} .att .fc').length === 3`, 10000);
    out.reload = (await chips(p, CARD)).map(c => c.name);
    const p2 = await page(1440, 'light');
    await p2.nav(BASE + '#questions');
    await p2.until(`D.querySelectorAll('${CARD} .att .fc').length === 3`, 10000);
    out.device2 = {files: (await chips(p2, CARD)).map(c => c.name), words: await p2.ev(`return D.querySelector('${CARD} textarea[data-words]').value;`)};
    // × removes one on the second device; the first sees two after a reload
    await p2.ev(`D.querySelector('${CARD} .att .fc [data-attx]').click(); return 1;`);
    await p2.until(`D.querySelectorAll('${CARD} .att .fc').length === 2`);
    await p2.ev(`for (let i = 0; i < 50; i++) { const f = (await (await fetch('api/attach', {cache: 'no-store'})).json()).files; if ((f['say:c39223'] || []).length === 2) return 1; await new Promise(r => setTimeout(r, 200)); } throw Error('not removed on the server');`);
    await p2.close();
    await p.reload();
    await p.until(`D.querySelectorAll('${CARD} .att .fc').length === 2`, 10000);
    out.afterRemove = (await chips(p, CARD)).map(c => c.name);
    // Send: the list names the files; the round carries each one's path with the answer
    await p.ev(`D.querySelector('#p-top [data-send]').click(); return 1;`);
    await p.until(`D.querySelector('.qsend [data-send]')`);
    await p.until(`!D.querySelector(".qsend [data-send]").disabled`, 60000);
    out.sheet = await p.ev(`return D.querySelector('.qsend').textContent.replace(/\\s+/g, ' ');`);
    await p.ev(`D.querySelector('.qsend [data-send]').click(); return 1;`);
    await p.until(`/Sent \\d+ items?:|Send failed|Nothing new was sent/.test(D.body.textContent)`, 60000);
    out.receipt = await p.ev(`return (D.body.textContent.match(/(Sent \\d+ items?:|Send failed|Nothing new was sent)[^.]*/) || [""])[0];`);
    await wait(1500);
    out.after = await p.ev(`return (await (await fetch('api/attach', {cache: 'no-store'})).json()).files;`);
  } else if (MODE === 'classic') {
    // P4 cross-view, step 1: classic's own picker on card #39223 (shell.js attWrap, owner say:c39223)
    const p = await page(1440, 'light');
    const BOX = '[data-attbox="say:c39223"]';
    await p.nav(BASE, `D.querySelector('${BOX} input[data-attin]')`);
    out.shell = await p.ev(`return D.getElementById('p-toast') ? 'next' : 'classic';`);
    await p.pick(`${BOX} input[data-attin]`, [THREE[0]]);
    await p.until(`D.querySelectorAll('[data-att="say:c39223"] .fc:not(.up)').length === 1`);
    out.chips = await p.ev(`return [...D.querySelectorAll('[data-att="say:c39223"] .fc .nm')].map(n => n.textContent);`);
  } else if (MODE === 'next') {
    // step 2, the page flipped to ui: next: another browser, the same card, the file from the server
    const p = await page(1440, 'light');
    await p.nav(BASE + '#questions');
    out.shell = await p.ev(`return D.getElementById('p-toast') ? 'next' : 'classic';`);
    await p.until(`D.querySelectorAll('${CARD} .att .fc').length === 1`, 10000);
    out.chips = (await chips(p, CARD)).map(c => c.name);
    await p.ev(`D.querySelector('${CARD} .att .fc [data-attx]').click(); return 1;`);
    await p.until(`D.querySelectorAll('${CARD} .att .fc').length === 0`);
    await wait(800);
    out.afterRemove = await p.ev(`return (await (await fetch('api/attach', {cache: 'no-store'})).json()).files;`);
  } else if (MODE === 'shots') {
    // the files go on once, from the first page; every shot after reads them from the server
    const s = await page(1440, 'light');
    await s.nav(BASE + '#questions');
    await s.pick(`${CARD} input[data-attin]`, THREE);
    await s.until(`D.querySelectorAll('${CARD} .att .fc:not(.up)').length === 3`);
    await type(s, `${CARD} textarea[data-words]`, 'The flyer HQ sent has the page link.');
    await s.until(`/Saved/.test(D.querySelector('${CARD} .nsv').textContent)`, 10000);
    await s.ev(`D.querySelector('#p-top [data-gnote]').click(); return 1;`);
    await s.until(`D.querySelector('.qgen input[data-attin]')`);
    await type(s, '.qgen textarea', 'Notes from Saturday\'s drive are in the document.');
    await s.pick('.qgen input[data-attin]', ['Saturday drive notes.docx']);
    await s.until(`D.querySelectorAll('.qgen .att .fc:not(.up)').length === 1`);
    await s.ev(`D.querySelector('.qgen [data-genclose]').click(); return 1;`);
    await s.close();
    for (const [w, th] of [[1440, 'light'], [1440, 'dark'], [390, 'light']]) {
      const p = await page(w, th);
      await p.nav(BASE + '#questions');
      await p.until(`D.querySelectorAll('${CARD} .att .fc').length === 3`, 10000);
      await p.ev(`const c = D.querySelector('${CARD}'); W.scrollTo(0, c.getBoundingClientRect().top + W.scrollY - ${w === 390 ? 60 : 90}); return 1;`);
      await p.shoot(`attach-${w}-${th}.png`);
      if (w === 1440 && th === 'light') {
        await p.ev(`D.querySelector('#p-top [data-gnote]').click(); return 1;`);
        await p.until(`D.querySelectorAll('.qgen .att .fc').length === 1`);
        await type(p, '.qgen textarea', 'Notes from Saturday\'s drive are in the document.');  // Note's words stay in each browser; its files are on the server
        await p.shoot('attach-note-1440-light.png');
        await p.ev(`D.querySelector('.qgen [data-genclose]').click(); return 1;`);
        await fake(p, 'drop', '.nc[data-q="c39224"] .sayw', [['setup.exe', 'MZ', 'application/octet-stream']]);
        await p.until(`D.querySelector('.nc[data-q="c39224"] .attno').textContent.trim()`);
        await p.ev(`const c = D.querySelector('.nc[data-q="c39224"]'); W.scrollTo(0, c.getBoundingClientRect().top + W.scrollY - 90); return 1;`);
        await p.shoot('attach-refused-1440-light.png');
        await p.ev(`D.querySelector('#p-top [data-send]').click(); return 1;`);
        await p.until(`D.querySelector('.qsend [data-send]')`);
        await p.shoot('attach-send-1440-light.png');
      }
      if (w === 390) {
        await p.ev(`D.querySelector('#p-top [data-gnote]').click(); return 1;`);
        await p.until(`D.querySelectorAll('.qgen .att .fc').length === 1`);
        await p.shoot('attach-note-390-light.png');
        out.phone = await p.ev(`const de = D.documentElement; return {scrollW: de.scrollWidth, clientW: de.clientWidth};`);
      }
      await p.close();
    }
    out.shots = 'ok';
  }
} catch (e) { out.error = String(e.stack || e); }
console.log(JSON.stringify(out));
chrome.kill();
process.exit(0);
