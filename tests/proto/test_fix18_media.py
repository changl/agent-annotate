"""Sixteenth check: one Markdown reader draws pictures (frame 4, reference 5, running 2), table rows take their own note
(reference 6), and a caption that says "Picture N" is not numbered twice (running 5)."""

from pathlib import Path

from test_fix14_frame import grab, node
from test_fix17_media import LNK, MEDIA, REF, STUB

ROOT = Path(__file__).resolve().parents[2]
REFCSS = (ROOT / "src/agent_annotate/web/proto/reference.css").read_text()
FIXTURE = "---\\ntitle: Audit\\n---\\n\\n## Evidence\\n\\nThe first line.\\n\\n![Audit PNG](proto/doc/design/a.png)\\n\\n![Gone]()\\n\\n```sh\\nprintf 'audit fixture\\\\n'\\n```\\n\\n| A | B |\\n| --- | --- |\\n| First | 1 |\\n| Second | 2 |\\n"


def test_one_reader_shared_by_reference_and_links():
    for src in (REF, LNK):
        assert "function mdBlocks" not in src and "const mdBlocks = t => P.media.blocks(t);" in src


def test_reader_draws_pictures_code_and_tables(tmp_path):
    node(tmp_path, STUB + MEDIA + f"""
const B = M.blocks("{FIXTURE}");
assert.deepStrictEqual(B.map(b => b[0]), ['h', 'p', 'img', 'p', 'pre', 'tbl']);
assert.deepStrictEqual(B[2], ['img', 'proto/doc/design/a.png', 'Audit PNG', 1]);
assert.strictEqual(B[3][1], 'Gone (picture not found)');  // the feed found no file: its description stays
assert.strictEqual(B[4][1], "printf 'audit fixture\\\\n'");
assert.deepStrictEqual(B[5][2], [['A', 'B'], ['First', '1'], ['Second', '2']]);
assert.strictEqual(M.title(1, 'Picture 1 — rendered receipt'), 'Picture 1 — rendered receipt');
assert.strictEqual(M.title(2, 'Board'), 'Picture 2 · Board');
assert.strictEqual(M.bare(1, 'Picture 1 — rendered receipt'), 'rendered receipt');
assert.strictEqual(M.bare(1, 'Picture 12 is other'), 'Picture 12 is other');
""")


def test_links_picture_line_and_row_anchors(tmp_path):
    bh = grab(LNK, "  const rowsOf", "+ after; };\n")
    node(tmp_path, STUB + MEDIA + f"""
P.ctx.prefs = {{get: (k, d) => d}};
{bh}
const B = M.blocks("{FIXTURE}"), line = i => `<n:${{i}}>`;
const fig = blockHtml(B[2], 2, esc, line);
assert.match(fig, /<b class="qpicn">Picture 1<\\/b>/);
assert.strictEqual((fig.match(/data-zoom="(25|50|75|100)" data-lzoom/g) || []).length, 4);
assert.match(fig, /<a class="aa-full" href="proto\\/doc\\/design\\/a.png"[^>]* data-lzoom="50" data-pk="~2" data-nk="~2">⤢ Full size<\\/a>/);  // the 50% default (r12 audit41 frame 1); its key: the document (none here) and its place
assert.match(fig, /data-zcap="Picture 1 · Audit PNG"/);
const t = blockHtml(B[5], 5, esc, line);
assert.match(t, /<tr><th>A/);  // the header row notes the whole table
assert.match(t, /<tr data-line="5~r1" tabindex="0"><td>First/);
assert.match(t, /<tr data-line="5~r2" tabindex="0"><td>Second/);
assert.ok(t.includes('<n:5><n:5~r1><n:5~r2>'));  // each row's notes follow the table
assert.strictEqual(blockHtml(['tbl', [['h'], ['x']]], 0, esc).includes('data-line'), false);  // a kept table, read-only
""")


def test_table_cell_pictures_draw_as_today(tmp_path):
    bh = grab(LNK, "  const rowsOf", "+ after; };\n")
    node(tmp_path, STUB + MEDIA + f"""
P.ctx.prefs = {{get: (k, d) => d}};
{bh}
const B = M.blocks("| Step | Shot |\\n| --- | --- |\\n| One | ![Before](proto/doc/a.png) then ![After](proto/doc/b.png) |\\n| Two | ![Gone]() |\\n\\nSee ![x](proto/doc/c.png) inline.\\n");
assert.deepStrictEqual(B.map(b => b[0]), ['tbl', 'p']);
assert.deepStrictEqual(B[0][4][1][1].map(p => p[0]), ['img', 't', 'img']);
assert.deepStrictEqual(B[0][4][1][1][0], ['img', 'proto/doc/a.png', 'Before', 1]);
assert.strictEqual(B[0][4][2][1][0][1], 'Gone (picture not found)');
assert.strictEqual(B[0][4][0][0], null);  // a cell without a picture stays text
assert.ok(!B[1][1].includes('<img'));  // a picture inside a sentence: today refuses it, so it is not drawn
const t = blockHtml(B[0], 0, esc, i => '');
assert.strictEqual((t.match(/<figure class="mfig">/g) || []).length, 2);
assert.match(t, /<tr data-line="0~r1" tabindex="0"><td>One<\\/td><td><figure class="mfig"><img src="proto\\/doc\\/a.png"/);
assert.match(t, /<b class="qpicn">Picture 2<\\/b>/);
assert.strictEqual((t.match(/data-lzoom/g) || []).length, 10);
assert.ok(!t.includes('tap a spot'));  // no spot notes on these pictures
""")
    assert "P.media.cell(b[4], ri, ci, c, s => beadIn(esc(s)), cpic(rk(ri)))" in REF and "P.media.pk(r, j)" in REF


def test_full_size_toolbar_never_covers_the_picture():
    assert ".tab-reference .zoomv .zbar{position:sticky;top:0;" in REFCSS
    assert "padding:52px" not in REFCSS

