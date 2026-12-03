"""Fix32 Send (r12 audit28 running 1, frame 1): a note read in during Send's Undo window that the sheet never listed
stops the round and relists; a round that still carries an id Send never listed (another client's save) counts it."""

from pathlib import Path

from test_fix13_send import grab, node

WEB = Path(__file__).resolve().parents[2] / "src/agent_annotate/web/proto"
Q = (WEB / "questions.js").read_text()


def test_typing_in_the_sheet_uses_the_redraws_gate(tmp_path):
    sc = grab(Q, "  function sheetCount() {", "\n  }")
    node(tmp_path, f"""
const assert = require('assert');
const btn = () => ({{disabled: true, innerHTML: '', textContent: ''}}), el = {{'[data-send]': btn(), '[data-discard]': btn(), '[data-shint]': btn(), h2: btn()}};
const s = {{querySelector: x => el[x] || null}}, host = {{querySelector: () => s}}, root = null, ctx = {{}};
let read = false; const sendCount = () => 1, sendOn = n => !!n && read, gen = () => 'typed', pl = n => n, ic = () => '', updateBar = () => {{}};
{sc}
sheetCount(); assert.ok(el['[data-send]'].disabled && el['[data-discard]'].disabled && el['[data-shint]'].hidden, 'held or failed read: both stay off, no ⌘↵ hint');
read = true; sheetCount(); assert.ok(!el['[data-send]'].disabled && !el['[data-discard]'].disabled && !el['[data-shint]'].hidden, 'read in: both on');
""")
    assert sc.count("sendOn(n)") == 3  # fix33: the ⌘↵ hint too


def test_round_stops_on_an_unlisted_note_and_counts_what_it_carried(tmp_path):
    post = grab(Q, "  async function post(", "\n  // Discard all")
    deliv = grab(Q, "  const deliverable = ", ";\n") + ";"
    node(tmp_path, f"""
const assert = require('assert');
let rows = [], round = null, toast = '', posted = 0;
let ROUND = null, stale = false; const settled = () => allRead() && !WRITING.size, Q = () => [], waitMsg = () => "Reading first";
const WRITING = new Set(), S = {{pending: {{}}}}, D = {{notes: [], version: 'v'}}, NK = {{reo: () => ({{}}), gone: () => {{}}, L: {{}}}};
const allRead = () => true, sendItems = () => rows, draw = async () => {{}}, relist = () => {{}}, refresh = async () => {{}};
const gen = () => '', typingNote = () => null, abPicks = () => ({{}}), pl = (n, a, b) => n + ' ' + (n === 1 ? a : b), updateBar = () => {{}};
const draft = () => ({{reply: 'r'}}), setDraft = () => {{}}, optLabel = () => '', loadDoc = {{}};  // no document read: no evidence token
const document ={{querySelectorAll: () => []}};
const ctx = {{takeNow: async () => {{}}, prefs: {{get: () => null, set: () => {{}}}}, toast: t => {{ toast = t; }}}};
const call = async p => {{ if (p === 'api/rounds/submit') {{ posted++; return round; }} return {{}}; }};
{deliv}
const fullSig = () => ''; if (typeof D === 'object' && D && !D.questions) D.questions = []; if (typeof NK === 'object' && !NK.loc) NK.loc = () => ({{}}); if (!ctx.sig) ctx.sig = x => x.say || x.html;
{post}
(async () => {{
  const listed = {{all: 1, notes: ['a'], keys: new Set(['n:a'])}};
  // same page: a read during the countdown brought in note b, which Send never listed
  rows = [['Notes', '', 'n:a', 'note:a', false, 'a'], ['Notes', '', 'n:b', 'note:b', false, 'b']];
  await post([], [], [], 1, listed);
  assert.strictEqual(posted, 0, 'nothing goes'); assert.ok(S.armed && /Nothing was sent/.test(toast), 'the sheet relists');
  // a peer's note read in is not his to send: it does not stop the round
  rows = [['Notes', '', 'n:a', 'note:a', false, 'a'], ['Notes', '', 'n:p', '', true, 'p']]; S.pending = {{}};
  round = {{comment_ids: ['a']}}; await post([], [], [], 1, listed);
  assert.strictEqual(posted, 1); assert.ok(/Sent 1 item:/.test(toast), toast);
  // another client saved c during the countdown: the round carried it, and the receipt says so
  rows = [['Notes', '', 'n:a', 'note:a', false, 'a']]; S.pending = {{}};
  round = {{comment_ids: ['a', 'c']}}; await post([], [], [], 1, listed);
  assert.ok(/Sent 2 items:/.test(toast), toast);
  // an answer and a reply on one question are two rows, one id
  rows = []; S.pending = {{}}; round = {{comment_ids: ['q1']}};
  await post([{{id: 'q1'}}], [{{id: 'q1'}}], [], 2, {{all: 2, notes: [], keys: new Set()}});
  assert.ok(/Sent 2 items:/.test(toast), toast);
}})().catch(e => {{ console.error(e); process.exit(1); }});
""")
