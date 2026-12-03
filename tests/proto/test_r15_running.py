"""Round 15: the task board count and worker status move from the top bar to the top of Running (his #172);
the Questions tab is labelled "Needs you" (his #171), with its key and links unchanged."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "agent_annotate" / "web" / "proto"
FRAME = (WEB / "frame.js").read_text()
RUN = (WEB / "running.js").read_text()
QS = (WEB / "questions.js").read_text()
CSS = (WEB / "frame.css").read_text()
SHELL = (WEB / "shell.html").read_text()


def grab(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i) + len(end)]


def node(tmp_path, js):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node not installed")
    f = tmp_path / "t.js"
    f.write_text(js)
    r = subprocess.run([exe, str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout


def test_top_bar_keeps_only_what_is_about_him():
    top = grab(FRAME, "  function drawTop() {", "\n  }\n")
    assert "beadsCtl(" not in top and "workerDots(" not in top and "p-bar" not in top
    menu = grab(FRAME, "  function navMenu() {", "\n  }\n")
    assert "beadsCtl(" not in menu and "sendBtn('') + lastSendChip('')" in menu


def test_running_draws_the_strip_and_the_frame_repaints_it():
    # Running puts the strip first; the frame fills #p-runtop on every top paint, so the counts follow each read
    assert '<div class="rn-top" id="p-runtop">${P.runTop ? P.runTop() : \'\'}</div>${waits}' in RUN
    bar = grab(FRAME, "  function drawBar() {", "\n  }\n")
    assert "getElementById('p-runtop')" in bar and "runTop()" in bar
    assert "drawBar();" in grab(FRAME, "  function drawTop() {", "\n  }\n")
    # its links (the board, Waiting, the workers) jump like the top bar's did
    assert "#p-runtop button" in FRAME
    # another project's Running keeps its workers
    assert "t.key === 'running' ? `<div class=\"rn-top\" id=\"p-runtop\">${runTop()}</div>`" in FRAME
    assert ".rn-top{" in CSS and ".rt-box .rt-ph{display:inline-flex!important" in CSS


def test_strip_carries_the_same_numbers_and_links(tmp_path):
    helpers = grab(FRAME, "  const SL = {", "  /* ---------- the last Send")[:-len("  /* ---------- the last Send")]
    strip = grab(FRAME, "  function runTop() {", "  P.runTop = runTop;")
    node(tmp_path, f"""
const assert = require('assert');
const esc = s => String(s), pl = (n, a, b) => `${{n}} ${{n === 1 ? a : b}}`, I = n => `<i>${{n}}</i>`;
const prefs = {{get: (k, d) => d}}, P = {{}}, projs = () => S.fd.projects;
const S = {{other: null, boardUrl: 'https://board.example', fd: {{projects: [{{this: true, code: 'fld'}}]}}, ready: 6,
  run: {{board: {{ready: 6, tasks: [{{id: 'b-1', g: 'ready', title: 'Fix sign-in'}}], waiting: [['b-2', 'needs you', 1], ['b-3', 'needs you', 0]], beads: {{}}}},
    workers: {{'M1 Max': {{workers: [{{name: 'w1', proj: 'fld', s: 'working'}}, {{name: 'w2', proj: 'fld', s: 'stuck'}}, {{name: 'x', proj: 'rebex', s: 'working'}}]}}}},
    jobs: [{{name: 'Sweep', path: 'f/sweep/a', proj: 'fld', failing: true}}]}}}};
const readyHere = () => S.ready;
{helpers}
{strip}
const h = runTop();
assert(h.includes('Task board') && h.includes('Workers'), h);
// the board: ready and waiting counts, the board link, Waiting, the separate board
assert(h.includes('6 ready') && h.includes('2 waiting') && h.includes('data-go="running/tasks"') && h.includes('data-go="running/waiting"') && h.includes('https://board.example'), h);
// the phone's buttons sit beside the desk's chip, shown by width
assert(h.includes('ph-only rt-ph') && h.includes('hov hide-ph bdchip'));
// the workers: this project's two, not Rebex's, and the failing job, each opening Running's workers or jobs
assert.strictEqual((h.match(/class="wd"/g) || []).length, 2, h);
assert(h.includes('w2: no sign of life') && !h.includes('>x<') && h.includes('1 job failing') && h.includes('data-go="running/workers"') && h.includes('data-go="running/jobs"'), h);
// an unread board says so, never a count
S.run.board = {{error: 'no'}}; S.ready = null;
const u = runTop();
assert(u.includes('could not be read just now') && !/6 ready|2 waiting/.test(u), u);
// nothing read yet and no board known: no empty boxes
S.run = null; S.boardUrl = '';
assert.strictEqual(runTop(), '');
""")


def test_questions_tab_reads_needs_you_and_keeps_its_links():
    assert "{key: 'questions', label: 'Needs you', icon: 'q', area: 'questions', tone: 'k-q'}," in FRAME
    # the key, #questions and data stay: old links and the F and A hand-over still open it
    assert "key: 'questions'," in QS and "ctx.go('questions');" in FRAME and "history.replaceState(null, '', '#questions')" in FRAME
    # the phone menu and title draw each tab's label, so they read Needs you too
    assert "${esc(t.label)}</span><span data-chip" in FRAME and "${esc(cur.label)}" in FRAME
    # keyboard help, the skip link, Send's sheet and note rows
    assert "from another tab it opens Needs you" in FRAME
    assert "Skip to what needs you" in SHELL and "Skip to the questions" not in SHELL
    assert "Open Needs you</button>" in QS and "Open Questions" not in QS
    assert "const TABN = {questions: 'Needs you'," in QS and "|| b.label || 'Needs you', 50)" in QS
    assert "label: 'Questions'" not in FRAME
