// Run the shipped Send functions with deterministic fetches and no browser or transport.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createContext, runInContext } from 'node:vm';

const read = name => readFileSync(new URL('../src/agent_annotate/web/' + name + '.js', import.meta.url), 'utf8');
const shell = read('shell');
function fn(name, source = shell, indent = '') {
  const start = source.search(new RegExp('^' + indent + '(?:async )?function ' + name + '\\(', 'm'));
  assert.ok(start >= 0, name);
  const end = source.indexOf('\n' + indent + '}', start);
  return source.slice(start, end + indent.length + 2);
}
const pending = () => {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return { promise, resolve };
};
const author = 'reviewer@example.test';
const choice = { id: 'old', author: 'agent:test', version: 'v1', status: 'open',
  decision: { id: 'choice', by: author, verdict: 'accept', round_pending: true }, replies: [] };
const store = c => ({ schema_version: 2, current_version: 'v1', anchors: { a: [c] } });
const live = structuredClone(choice);
const never = pending();
const memory = new Map();
const c = createContext({
  STORE: store(choice), LIVE: null, STORE_VIEW: 'page', pollGate: null, pollAsked: 0, pollLast: {},
  storeAsked: 0, storeTaken: 0, staleAfter: 0, pendingPosts: 0, CAPS: { send_selection: true },
  DOC: 'review', VIEW_DOC: 'review', CURRENT_VERSION: 'v1', DOCS: ['review'], DOC_CARD: {},
  AUTHOR: author, IDENTITY: { email: author }, ID_INDEX: null, SUMMARY_DELIVERY: null,
  GENERATED_REPLY: /^✓ Accepted/, acknowledged: new Map(), tsOf: Date.parse,
  DRAFTS: { gf: 'general' }, draftIds: new WeakMap(), DRAFTS_KEY: new WeakMap(),
  localStorage: { getItem: k => memory.get(k), setItem: (k, v) => memory.set(k, v), removeItem: k => memory.delete(k) },
  draftsKey: () => 'review', apiUrl: x => x, authorQuery: () => '', AbortSignal: { timeout: ms => ms },
  crypto: { randomUUID: () => 'first-send' }, apiCreateComment: null,
  hasSayDraft: () => false, strandedSay: () => false, feedbackTarget: x => x, replyDraft: () => '',
  withDoc: (_, f) => f(), withDocAsync: (_, f) => f(), withIdIndex: f => f(),
  document: { querySelectorAll: () => [], dispatchEvent() {} }, CustomEvent: class {},
  readBack: () => ({ store: never.promise, read: never.promise }), loadHistory: () => never.promise,
  window: { AA: { providers: {} } },
});
c.draftIds.set(c.DRAFTS, { gf: 'draft-001' });
for (const name of ['pollJson', 'pollStore', 'isMine', 'isRoundPending', 'isReopenPending', 'noteUnsent',
  'findCommentById', 'captureSend', 'sendKeys', 'decisionKey', 'noteKey', 'applyReceipts', 'gfDraft',
  'setDraft', 'saveConfirmedDraft', 'postSend', 'receiptPayload', 'newSendId', 'submitPage', 'refreshStore']) {
  runInContext(fn(name), c);
}
const initial = pending(), saved = pending(), posted = pending(), ack = pending();
const lines = [{ cat: 'review', id: 'old', label: 'Original?' }, { cat: 'review', id: 'gf:review', label: 'General feedback', answer: 'general' }];
const requests = [];
c.fetch = async (url, opts) => {
  requests.push(url);
  if (url.startsWith('./comments.json')) {
    assert.ok(opts.signal > 12000 && opts.signal < 60000);
    await initial.promise;
    return { ok: true, status: 200, headers: { get: () => null }, text: () => JSON.stringify(store(live)) };
  }
  assert.equal(url, './api/rounds/submit');
  posted.resolve(JSON.parse(opts.body));
  return { ok: true, status: 200, json: () => ack.promise };
};
c.apiCreateComment = async (anchor, label, text, version, target, extra) => {
  assert.equal(extra.draft_id, 'draft-001');
  await saved.promise;
  return { id: 'general', author, text, ...extra };
};
const action = c.submitPage(false, lines);
live.replies.push({ id: 'other', author, text: 'new tab', sent_at: null });
memory.set('review', JSON.stringify({ gf: 'other edit' }));
memory.set('review:id:gf', 'draft-002');
initial.resolve();
saved.resolve();
const body = await posted.promise;
assert.equal(body.version, 'v1');
assert.deepEqual(body.selection, ['d:choice', 'c:["general",null,"general"]']);
assert.equal(JSON.parse(memory.get('review')).gf, 'other edit');
assert.equal(requests.length, 2);
const late = { id: 'late', author, text: 'after commit', sent_at: null };
choice.replies.push(late);
const receipt = { ...body, delivery_id: 'delivery', ts: '2026-10-02T04:00:00Z' };
ack.resolve(receipt);
const result = await action; // both read-backs and History are still held
assert.equal(result.delivered, false);
assert.equal(result.version, 'v1');
assert.ok(!choice.decision.round_pending);
assert.equal(late.sent_at, null);
assert.deepEqual(Array.from(c.sendKeys(choice)), ['n:late']);
assert.deepEqual(Array.from(c.sendKeys(c.LIVE.anchors.a[0])), ['n:other']);
const stale = store(structuredClone(live));
c.applyReceipts(stale);
assert.ok(!stale.anchors.a[0].decision.round_pending);
const revised = structuredClone(live);
revised.decision.id = 'replacement';
c.applyReceipts(store(revised));
assert.ok(revised.decision.round_pending);

// Saved Add crossed a publication. Keep its original card on screen.
let kept;
c.LIVE = store({ ...live, id: 'new', origin_id: 'old', version: 'v2' });
c.pollStore = async () => true;
c.loadCategories = c.renderAll = () => {};
c.keepConfirmed = (_, value) => { kept = value; };
await c.refreshStore('old', live);
assert.equal(kept, live);

// Lost acknowledgement and failed read never turn into an invented failure or success.
c.fetch = async () => { throw Error('offline'); };
assert.ok((await c.postSend(true, body)).uncertain);
c.fetch = async url => {
  if (!url.includes('history')) throw Error('disconnected');
  return { ok: true, json: () => ({ rounds: [{ ...receipt, id: 'delivery' }] }) };
};
assert.equal((await c.postSend(true, body)).delivery_id, 'delivery');
c.pollStore = async () => false;
const later = await c.submitPage(false, [lines[0]]);
assert.ok(later.readFailed);
assert.equal(requests.length, 2);

// A recovered receipt has the durable delivery identity even when a retry had a new Send id.
c.lastSend = { delivery_id: 'delivery', send_id: 'second-send', result: 'Already sent' };
c.window.AnnotateDocs = { sentRounds: () => [{ send_id: 'first-send', delivery_ids: ['delivery'], version: 'v1' }] };
runInContext(fn('receipts', read('app'), '  '), c);
assert.equal(c.receipts().length, 1);
assert.equal(c.receipts()[0].version, 'v1');

// Library settlement does not depend on comment read-back and survives a stale copy read.
const library = read('library');
const apply = fn('applyReceipts', library, '  ');
const method = library.slice(library.indexOf('    acknowledge(keys)'), library.indexOf('    async afterSend()'));
const lib = createContext({ sentRevisions: new Set(), ITEMS: [{ revisions: [{ id: 'a', round_pending: true }, { id: 'b', round_pending: true }] }] });
runInContext(apply + '\n({' + method + '}).acknowledge(["l:a"])', lib);
assert.deepEqual(lib.ITEMS[0].revisions.map(r => r.round_pending), [false, true]);
lib.ITEMS[0].revisions[0].round_pending = true;
lib.applyReceipts();
assert.equal(lib.ITEMS[0].revisions[0].round_pending, false);
