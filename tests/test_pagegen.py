"""`annotate new`: the markdown document is the page.

Every assertion here stands in for a hand-written build.py that used to encode
the same rule once per page — the anchor grammar, the table row keys, the KPI
tones, the CSS that must stay inside <style>, and the cards.json that used to
be a second file written by hand.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent_annotate import pagegen
from agent_annotate.pagegen import (
    PageGenError,
    generate,
    inline,
    lint,
    parse_blocks,
    parse_front_matter,
    render,
    slugify,
)

EXAMPLE = (Path(__file__).parent / "fixtures/full_review.md").read_text()

def _doc(body: str, **front) -> str:
    front.setdefault("title", "Doc")
    head = "\n".join(f"{k}: {v}" for k, v in front.items())
    return f"---\n{head}\n---\n\n{body}\n"


def _render(body: str, **front):
    meta, rest = parse_front_matter(_doc(body, **front))
    meta.setdefault("slug", "doc")
    return render(meta, parse_blocks(rest))


def _anchors(canvas: str) -> list[str]:
    return pagegen._ANCHOR_ATTR.findall(canvas)


def test_frontmatter_title_is_one_visible_canvas_h1_with_existing_section_anchors():
    canvas, registry, _cards = _render("# Audit & progress\n\n## Coverage\n\nComplete review.", title="Audit & progress")
    assert canvas.count("<h1") == 1
    assert '<h1 class="aa-page-title">Audit &amp; progress</h1>' in canvas
    assert set(registry) == {"s:coverage", "s:coverage:p1"}


# ── front matter ────────────────────────────────────────────────────────────
def test_front_matter_parses_known_keys_and_survives_quotes():
    meta, body = parse_front_matter(
        '---\ntitle: "Items model"\nsubtitle: Round 1\nversion: v3\n---\n\nHello\n')
    assert meta == {"title": "Items model", "subtitle": "Round 1", "version": "v3"}
    assert body.strip() == "Hello"


def test_document_without_front_matter_is_still_a_document():
    meta, body = parse_front_matter("Just prose.\n")
    assert meta == {}
    assert body.strip() == "Just prose."


def test_unclosed_front_matter_is_rejected():
    with pytest.raises(PageGenError, match="never closed"):
        parse_front_matter("---\ntitle: x\n\nbody\n")


def test_unknown_front_matter_key_is_rejected(tmp_path):
    src = tmp_path / "page.md"
    src.write_text("---\ntitle: x\nauthor: nobody\n---\n\n## S\n\ntext\n", encoding="utf-8")
    with pytest.raises(PageGenError, match="unknown front-matter key 'author'"):
        generate(src, tmp_path / "slug")


def test_version_must_look_like_a_version(tmp_path):
    src = tmp_path / "page.md"
    src.write_text("---\ntitle: x\n---\n\n## S\n\ntext\n", encoding="utf-8")
    with pytest.raises(PageGenError, match="version must look like"):
        generate(src, tmp_path / "slug", version="round-2")


def test_progress_versions_do_not_require_plan_boilerplate(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(_doc("## Plan\n\ntext\n", version="v2"), encoding="utf-8")
    result = generate(src, tmp_path / "slug")
    assert result["version"] == "v2"
    assert "Complete plan" not in result["html"].read_text()


# ── block parser ────────────────────────────────────────────────────────────
def test_parse_blocks_recognises_every_construct():
    blocks = parse_blocks(
        "# Title\n\npara one\nstill para one\n\n- a\n- b\n\n1. first\n2. second\n\n"
        "kpi: 64% | unanswered | bad\nkpi: 12 | fine | ok\n\n"
        "| H1 | H2 |\n|---|---|\n| a | b |\n\n```sql\nSELECT 1;\n```\n\n"
        "```cards\n[]\n```\n")
    assert [b["kind"] for b in blocks] == [
        "heading", "para", "list", "list", "kpis", "table", "code", "cards"]
    assert blocks[1]["text"] == "para one still para one"
    assert blocks[2]["ordered"] is False and blocks[2]["items"] == ["a", "b"]
    assert blocks[3]["ordered"] is True and blocks[3]["items"] == ["first", "second"]
    assert blocks[4]["tiles"] == ["64% | unanswered | bad", "12 | fine | ok"]
    assert blocks[5]["header"] == ["H1", "H2"] and blocks[5]["rows"] == [["a", "b"]]
    assert blocks[6]["lang"] == "sql" and blocks[6]["text"] == "SELECT 1;"


def test_a_paragraph_never_swallows_the_block_that_follows_it():
    blocks = parse_blocks("some prose\n- a bullet\n")
    assert [b["kind"] for b in blocks] == ["para", "list"]


def test_unclosed_fence_is_rejected():
    with pytest.raises(PageGenError, match="never closed"):
        parse_blocks("```sql\nSELECT 1;\n")


# ── inline ──────────────────────────────────────────────────────────────────
def test_inline_forms_render_and_everything_else_is_escaped():
    out = inline("a `<b>` and **bold** and *it* and [x](https://e.com/a?b=1) <s>")
    assert "<code>&lt;b&gt;</code>" in out
    assert "<strong>bold</strong>" in out
    assert "<em>it</em>" in out
    assert '<a href="https://e.com/a?b=1">x</a>' in out
    assert "&lt;s&gt;" in out
    assert "<s>" not in out


def test_inline_does_not_reformat_inside_a_code_span():
    assert inline("`**not bold**`") == "<code>**not bold**</code>"


def test_inline_refuses_a_javascript_url():
    assert '<a href="#">click</a>' in inline("[click](javascript:alert(1))")


def test_inline_renders_a_link_inside_bold_or_italic():
    assert inline("**[#39122](https://e.com/p/39122)**") == '<strong><a href="https://e.com/p/39122">#39122</a></strong>'
    assert inline("__[x](https://e.com)__") == '<strong><a href="https://e.com">x</a></strong>'
    assert inline("*see [x](https://e.com)*") == '<em>see <a href="https://e.com">x</a></em>'
    assert inline("**`a_b` <s>**") == "<strong><code>a_b</code> &lt;s&gt;</strong>"
    assert inline("**[x](javascript:alert(1))**") == '<strong><a href="#">x</a></strong>'
    assert inline("**[API](https://e.com/API_(x))**") == '<strong><a href="https://e.com/API_(x)">API</a></strong>'
    assert inline("__Copy *.csv and *.json__") == "<strong>Copy *.csv and *.json</strong>"
    assert inline("**Run `ls *.csv` first**") == "<strong>Run <code>ls *.csv</code> first</strong>"
    assert inline("__[Setup](./get_started.md)__") == '<strong><a href="./get_started.md">Setup</a></strong>'
    assert inline("__*.csv, see [f](./a.csv), *.json__") == '<strong>*.csv, see <a href="./a.csv">f</a>, *.json</strong>'
    assert inline("[S](https://e.com/s?q=f(b)") == '<a href="https://e.com/s?q=f(b">S</a>'


def test_inline_unclosed_emphasis_with_many_tokens_is_fast():
    text = "**" + "`a` [b](c) " * 2000
    assert inline(text).startswith("**<code>a</code>")


def test_slugify_is_ascii_hyphenated_and_never_empty():
    assert slugify("Out of Scope!") == "out-of-scope"
    assert slugify("   ") == "x"
    assert len(slugify("x" * 200)) <= 48


# ── sections, paragraphs, lists ─────────────────────────────────────────────
def test_headings_open_sections_and_subsections():
    canvas, registry, _ = _render("## Scope\n\ntext\n\n### Out of scope\n\nmore\n")
    assert '<section data-anchor-id="s:scope"><h2>Scope</h2>' in canvas
    assert '<h3 data-anchor-id="s:scope:out-of-scope">Out of scope</h3>' in canvas
    assert registry["s:scope"]["kind"] == "section"
    assert registry["s:scope:out-of-scope"]["parent"] == "s:scope"


def test_h1_equal_to_the_title_is_dropped_and_loose_content_opens_an_overview():
    canvas, registry, _ = _render("# Doc\n\nlede text\n", title="Doc")
    assert "<h2>Doc</h2>" not in canvas
    assert "s:overview:p1" in registry
    assert registry["s:overview:p1"]["parent"] == "s:overview"


def test_paragraphs_and_list_items_number_within_their_section():
    canvas, registry, _ = _render(
        "## One\n\na\n\nb\n\n- x\n- y\n\n## Two\n\nc\n\n1. z\n")
    assert _anchors(canvas) == [
        "s:one", "s:one:p1", "s:one:p2", "s:one:li1", "s:one:li2",
        "s:two", "s:two:p1", "s:two:li1"]
    assert registry["s:two:li1"]["grp"] == "Two"


def test_an_element_under_a_subsection_parents_to_the_subsection():
    _, registry, _ = _render("## Scope\n\na\n\n### Detail\n\nb\n")
    assert registry["s:scope:p1"]["parent"] == "s:scope"
    assert registry["s:scope:p2"]["parent"] == "s:scope:detail"
    # grp stays the section title so the drawer groups the whole section.
    assert registry["s:scope:p2"]["grp"] == "Scope"


def test_two_sections_with_the_same_heading_do_not_collide():
    canvas, _, _ = _render("## Scope\n\na\n\n## Scope\n\nb\n")
    assert "s:scope-2" in _anchors(canvas)


# ── tables ──────────────────────────────────────────────────────────────────
def test_table_registers_columns_and_rows_keyed_on_the_first_cell():
    canvas, registry, _ = _render(
        "## Columns\n\n| Column | Type |\n|---|---|\n| status | text |\n| tier | text |\n")
    assert '<div class="wrap"><table data-anchor-id="tbl:columns">' in canvas
    assert '<th data-anchor-id="tbl:columns:col:column">Column</th>' in canvas
    assert '<tr data-anchor-id="tbl:columns:row:status">' in canvas
    assert registry["tbl:columns:row:tier"]["parent"] == "tbl:columns"
    assert registry["tbl:columns:col:type"]["kind"] == "col"


def test_repeated_row_keys_are_deduped_with_a_numeric_suffix():
    canvas, _, _ = _render(
        "## T\n\n| K | V |\n|---|---|\n| status | a |\n| status | b |\n| status | c |\n")
    anchors = _anchors(canvas)
    assert "tbl:t:row:status" in anchors
    assert "tbl:t:row:status-2" in anchors
    assert "tbl:t:row:status-3" in anchors


def test_a_short_row_is_padded_to_the_header_width():
    canvas, _, _ = _render("## T\n\n| A | B | C |\n|---|---|---|\n| only |\n")
    assert canvas.count("<td>") == 3


def test_two_tables_in_one_section_get_distinct_anchors():
    canvas, _, _ = _render(
        "## T\n\n| A |\n|---|\n| x |\n\ntext\n\n| A |\n|---|\n| y |\n")
    assert "tbl:t" in _anchors(canvas) and "tbl:t-2" in _anchors(canvas)


# ── kpis and code ───────────────────────────────────────────────────────────
def test_consecutive_kpi_lines_become_one_grid_with_tone_classes():
    canvas, registry, _ = _render(
        "## Scorecard\n\nkpi: 64% | of 201 cards unanswered | bad\n"
        "kpi: 6.0 m | median build | warn\nkpi: 147 | tests green | ok\n")
    assert canvas.count('<div class="kpis">') == 1
    assert '<div class="kpi bad" data-anchor-id="kpi:of-201-cards-unanswered">' in canvas
    assert '<div class="kpi warn"' in canvas and '<div class="kpi ok"' in canvas
    assert registry["kpi:of-201-cards-unanswered"]["kind"] == "kpi"
    assert registry["kpi:tests-green"]["parent"] == "s:scorecard"


def test_an_unknown_kpi_tone_is_rejected():
    with pytest.raises(PageGenError, match="kpi tone must be"):
        _render("## S\n\nkpi: 1 | x | purple\n")


def test_fenced_code_passes_through_escaped_inside_pre():
    canvas, registry, _ = _render("## M\n\n```sql\nSELECT '<a>' FROM t;\n```\n")
    assert "<pre data-anchor-id=\"s:m:code1\"><code>SELECT &#x27;&lt;a&gt;&#x27; FROM t;</code></pre>" in canvas
    assert registry["s:m:code1"]["kind"] == "code"


# ── cards ───────────────────────────────────────────────────────────────────
CARDS_DOC = """## Columns

| Column | Type |
|---|---|
| status | text |
| tier | text |

## Decisions

```cards
[
  {"anchor_id": "d:rename",
   "text": "Rename status. Three services read it.",
   "decision_request": {"prompt": "Rename status?", "context": "Ambiguous today.",
     "recommendation": "accept",
     "options": [{"id": "accept", "label": "Rename", "consequence": "A dual-write week."},
                 {"id": "reject", "label": "Keep it"}],
     "impact": "medium", "blocking": true, "evidence": [{"anchor": "tbl:columns:row:status"}]}},
  {"anchor_id": "tbl:columns:row:tier",
   "text": "Catalog owns tier.",
   "decision_request": {"prompt": "Catalog owns tier?", "recommendation": "reject",
     "options": ["accept", "reject"],
     "consequences": {"accept": "Billing reads the API."}, "evidence": [{"anchor": "tbl:columns:row:tier"}]}},
  {"text": "Drop the shadow column.",
   "decision_request": {"prompt": "Drop it?", "evidence": [{"anchor": "s:columns"}]}}
]
```
"""


def test_a_cards_block_renders_visible_cards_and_keeps_the_round_in_cards_json(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(_doc(CARDS_DOC, title="T"), encoding="utf-8")
    slug_dir = tmp_path / "review"
    result = generate(src, slug_dir)

    assert result["cards"] == 3
    cards = json.loads((slug_dir / "cards.json").read_text(encoding="utf-8"))
    assert [c["anchor_id"] for c in cards] == [
        "d:rename", "tbl:columns:row:tier", "d:3"]
    # `ask` reads this file as-is, so the schema must survive untouched.
    assert cards[0]["decision_request"]["options"][0]["consequence"] == "A dual-write week."

    html = (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8")
    assert '<div class="card" data-anchor-id="d:rename">' in html
    assert "<h4>Rename status.<span class=\"chip\">impact medium</span>" in html
    assert '<span class="chip blocking">blocking</span>' in html
    # Recommendation is a badge on the option the author recommends.
    assert '<b>Rename</b> <span class="reco" title="Recommended">rec</span>' in html
    assert '<b>reject</b> <span class="reco" title="Recommended">rec</span>' in html


def test_a_card_pinned_to_an_existing_anchor_does_not_mint_a_second_element(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(_doc(CARDS_DOC, title="T"), encoding="utf-8")
    slug_dir = tmp_path / "review"
    generate(src, slug_dir)
    html = (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8")
    assert html.count('data-anchor-id="tbl:columns:row:tier"') == 1
    assert '<div class="card card-bound">' in html
    assert '<a href="#tbl:columns:row:tier">tier</a>' in html


def test_a_card_that_points_forward_still_leaves_the_anchor_to_the_prose():
    body = ("## Decisions\n\n```cards\n"
            '[{"anchor_id": "tbl:columns:row:status", "text": "Later."}]\n```\n\n'
            "## Columns\n\n| Column |\n|---|\n| status |\n")
    canvas, _, cards = _render(body)
    assert _anchors(canvas).count("tbl:columns:row:status") == 1
    assert "tbl:columns:row:status-2" not in _anchors(canvas)
    assert cards[0]["anchor_id"] == "tbl:columns:row:status"


def test_a_card_without_text_or_prompt_is_rejected():
    with pytest.raises(PageGenError, match="neither `text` nor"):
        _render('## D\n\n```cards\n[{"anchor_id": "d:1"}]\n```\n')


def test_a_cards_block_that_is_not_json_is_rejected():
    with pytest.raises(PageGenError, match="not valid JSON"):
        _render("## D\n\n```cards\n{not json}\n```\n")


def test_v2_requires_one_numbered_question_section_and_renders_scope(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(_doc(
        "## Plan\n\nComplete plan.\n\n"
        "## Questions for Chang\n\n"
        "```cards\n"
        "[{\"number\":14,\"anchor_id\":\"d:q14\",\"text\":\"Choose the home.\","
        "\"decision_request\":{\"prompt\":\"Which workspace should hold it?\","
        "\"evidence\":[{\"label\":\"Plan\",\"anchor\":\"s:plan\"}]}}]\n"
        "```\n",
        version="v2",
        full_plan="true",
        other_files_required="none",
    ), encoding="utf-8")

    result = generate(src, tmp_path / "slug")
    cards = json.loads(result["cards_json"].read_text(encoding="utf-8"))
    html = result["html"].read_text(encoding="utf-8")

    assert cards[0]["number"] == 14
    assert '<span class="item-num">#14</span>' in html
    assert "Complete plan" in html
    assert "No other files required" in html


@pytest.mark.parametrize(
    "cards,error",
    [
        (
            '[{"number":14,"anchor_id":"d:q14","text":"A",'
            '"decision_request":{"prompt":"A?","evidence":[{"anchor":"s:plan"}]}},'
            '{"number":14,"anchor_id":"d:q14","text":"B",'
            '"decision_request":{"prompt":"B?","evidence":[{"anchor":"s:plan"}]}}]',
            "duplicate card number",
        ),
        (
            '[{"number":15,"anchor_id":"d:q15","text":"A",'
            '"decision_request":{"prompt":"A?","evidence":[{"anchor":"s:plan"}]}},'
            '{"number":14,"anchor_id":"d:q14","text":"B",'
            '"decision_request":{"prompt":"B?","evidence":[{"anchor":"s:plan"}]}}]',
            "strictly increasing",
        ),
    ],
)
def test_v2_rejects_duplicate_or_out_of_order_card_numbers(tmp_path, cards, error):
    src = tmp_path / "page.md"
    src.write_text(_doc(
        f"## Plan\n\nComplete.\n\n## Questions for Chang\n\n```cards\n{cards}\n```\n",
        version="v2",
        full_plan="true",
        other_files_required="none",
    ), encoding="utf-8")
    with pytest.raises(PageGenError, match=error):
        generate(src, tmp_path / "slug")


# ── lint ────────────────────────────────────────────────────────────────────
def test_lint_rejects_text_between_the_stylesheet_and_the_first_element():
    canvas = '<style>.a{color:red}</style>\n.b{color:blue}\n<p data-anchor-id="s:a">x</p>'
    problems = lint(canvas, {"s:a": {"name": "x", "grp": "A"}})
    assert any("text between </style>" in p for p in problems)


def test_lint_rejects_duplicate_anchor_ids():
    canvas = '<style></style><p data-anchor-id="s:a">x</p><p data-anchor-id="s:a">y</p>'
    problems = lint(canvas, {"s:a": {"name": "x", "grp": "A"}})
    assert any("duplicate anchor id: 's:a'" in p for p in problems)


def test_lint_rejects_a_page_with_no_anchors():
    assert any("no anchors" in p for p in lint("<style></style><p>x</p>", {}))


def test_lint_rejects_a_registry_that_disagrees_with_the_page():
    canvas = '<style></style><p data-anchor-id="s:a">x</p>'
    problems = lint(canvas, {"s:b": {"name": "b", "grp": "B"}})
    assert any("rendered but missing from ANCHOR_REGISTRY" in p for p in problems)
    assert any("registered but not rendered" in p for p in problems)


def test_an_empty_document_is_refused_rather_than_published(tmp_path):
    src = tmp_path / "page.md"
    src.write_text("---\ntitle: Empty\n---\n\n", encoding="utf-8")
    with pytest.raises(PageGenError, match="no anchors"):
        generate(src, tmp_path / "slug")


# ── writing ─────────────────────────────────────────────────────────────────
def test_generate_writes_every_file_a_publish_needs(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    slug_dir = tmp_path / "items-model-review"
    result = generate(src, slug_dir)

    assert (slug_dir / "versions" / "v1.html").is_file()
    assert not (slug_dir / "current.html").exists()
    assert (slug_dir / "source" / "v1.md").read_text(encoding="utf-8") == EXAMPLE
    assert (slug_dir / "comments.json").exists()
    meta = json.loads((slug_dir / "current.meta.json").read_text(encoding="utf-8"))
    assert not meta.get("current") and not meta.get("history")
    assert json.loads((slug_dir / ".review-drafts/v1.json").read_text())["label"] == "round 1"
    assert result["prior_versions"] == []


def test_rerunning_the_same_version_is_idempotent(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    slug_dir = tmp_path / "items-model-review"
    first = generate(src, slug_dir)
    before = (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8")
    second = generate(src, slug_dir)
    meta = json.loads((slug_dir / "current.meta.json").read_text(encoding="utf-8"))

    assert not meta.get("history")  # retrying a draft is still invisible
    assert second["anchors"] == first["anchors"]
    assert (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8") == before
    assert second["prior_versions"] == []


def test_generated_page_without_decisions_can_publish_a_second_round(tmp_path):
    from agent_annotate import cli

    src = tmp_path / "weekly.md"
    src.write_text(_doc("## Progress\n\nWeekly status.\n", version="v1",
                        full_plan="true", other_files_required="none"), encoding="utf-8")
    slug_dir = tmp_path / "weekly"
    generate(src, slug_dir)
    assert json.loads((slug_dir / "comments.json").read_text()) == {
        "schema_version": 2, "anchors": {}, "archived": {},
    }
    generate(src, slug_dir, version="v2")
    assert cli._carryover_blockers(slug_dir, "v2") == []


def test_generation_exposes_only_complete_locked_initial_store(tmp_path, monkeypatch):
    from agent_annotate import sync_server

    src = tmp_path / "weekly.md"
    src.write_text(_doc("## Progress\n\nWeekly status.\n", version="v1"), encoding="utf-8")
    slug_dir = (tmp_path / "weekly").resolve()
    path = slug_dir / "comments.json"
    replaced = []
    original = sync_server.os.replace

    def replace(source, target):
        if target == path:
            assert not path.exists()
            assert slug_dir / ".comments.json.lock" in sync_server._STORE_LOCAL.held
            assert json.loads(Path(source).read_text())["schema_version"] == 2
            replaced.append(True)
        return original(source, target)

    monkeypatch.setattr(sync_server.os, "replace", replace)
    generate(src, slug_dir)
    assert replaced and json.loads(path.read_text())["anchors"] == {}


@pytest.mark.parametrize("stored", [
    '{"schema_version":2,"anchors":{"s:progress":[{"id":"feedback","text":"Keep this"}]},"archived":{}}',
    'damaged feedback awaiting recovery',
])
def test_generation_preserves_an_existing_feedback_store(tmp_path, stored):
    src = tmp_path / "weekly.md"
    src.write_text(_doc("## Progress\n\nWeekly status.\n", version="v1"), encoding="utf-8")
    slug_dir = tmp_path / "weekly"
    slug_dir.mkdir()
    (slug_dir / "comments.json").write_text(stored, encoding="utf-8")
    generate(src, slug_dir)
    assert (slug_dir / "comments.json").read_text(encoding="utf-8") == stored


def test_generating_a_second_version_does_not_publish_it_before_the_gate(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    slug_dir = tmp_path / "items-model-review"
    generate(src, slug_dir)
    from agent_annotate.review_versions import activate
    activate(slug_dir, "v1")
    result = generate(src, slug_dir, version="v2", label="round 2")

    import os
    assert os.readlink(slug_dir / "current.html") == "versions/v1.html"
    assert (slug_dir / "versions" / "v1.html").is_file()
    assert (slug_dir / "source" / "v2.md").is_file()
    meta = json.loads((slug_dir / "current.meta.json").read_text(encoding="utf-8"))
    assert [h["version"] for h in meta["history"]] == ["v1"]
    assert result["prior_versions"] == ["v1"]


def test_later_version_warns_when_most_plan_sections_disappear(tmp_path):
    slug_dir = tmp_path / "review"
    v1 = tmp_path / "v1.md"
    v1.write_text(_doc(
        "## Scope\n\na\n\n## Design\n\nb\n\n## Pilot\n\nc\n",
        version="v1",
    ), encoding="utf-8")
    generate(v1, slug_dir)
    from agent_annotate.review_versions import activate
    activate(slug_dir, "v1")

    v2 = tmp_path / "v2.md"
    v2.write_text(_doc(
        "## Update only\n\ndelta\n",
        version="v2",
        full_plan="true",
        other_files_required="none",
    ), encoding="utf-8")
    result = generate(v2, slug_dir)

    assert len(result["warnings"]) == 1
    assert "retains 0/3 prior sections" in result["warnings"][0]
    assert "scope" in result["warnings"][0]


# ── unchanged sections (v2+) ────────────────────────────────────────────────
_V1_BODY = (
    "Intro prose before any section.\n\n"
    "## Scope\n\nWhat this round decides.\n\n- rename status\n- own tier\n\n"
    "## Columns\n\n| Column | Type |\n|---|---|\n| status | text |\n\n"
    "## Links\n\nSee [the history](https://example.com/a).\n\n"
    "## Plan\n\nTwo statements and a week of dual writes.\n"
)


def _two_versions(tmp_path, v2_body):
    slug_dir = tmp_path / "review"
    v1 = tmp_path / "v1.md"
    v1.write_text(_doc(_V1_BODY, version="v1"), encoding="utf-8")
    generate(v1, slug_dir)
    from agent_annotate.review_versions import activate
    activate(slug_dir, "v1")
    v2 = tmp_path / "v2.md"
    v2.write_text(_doc(v2_body, version="v2", full_plan="true",
                       other_files_required="none"), encoding="utf-8")
    return slug_dir, v2


def _section_tag(html: str, anchor: str) -> str:
    start = html.index(f'<section data-anchor-id="{anchor}"')
    return html[start:html.index(">", start) + 1]


def test_v2_marks_only_the_sections_identical_to_v1(tmp_path):
    v2_body = (_V1_BODY
               .replace("(https://example.com/a)", "(https://example.com/b)")
               .replace("a week of dual writes", "two weeks of dual writes")
               + "\n## Rollout\n\nNew in v2.\n")
    slug_dir, v2 = _two_versions(tmp_path, v2_body)
    result = generate(v2, slug_dir)
    html = result["html"].read_text(encoding="utf-8")

    assert result["unchanged_sections"] == ["s:scope", "s:columns"]
    for anchor in ("s:scope", "s:columns"):
        assert _section_tag(html, anchor) == (
            f'<section data-anchor-id="{anchor}" data-unchanged-since="v1">')
    # A changed word, a changed link target and a brand-new section all render
    # as before; so does the heading-less overview.
    for anchor in ("s:links", "s:plan", "s:rollout", "s:overview"):
        assert _section_tag(html, anchor) == f'<section data-anchor-id="{anchor}">'
    # Rerunning the same version is idempotent.
    assert generate(v2, slug_dir)["unchanged_sections"] == ["s:scope", "s:columns"]


def test_a_draft_that_never_went_live_is_not_the_previous_version(tmp_path):
    # v2's publish failed, so the reviewer last saw v1; v3 repeats v2 and compares with v1.
    v2_body = _V1_BODY.replace("dual writes", "dual reads")
    slug_dir, v2 = _two_versions(tmp_path, v2_body)
    generate(v2, slug_dir)
    v3 = tmp_path / "v3.md"
    v3.write_text(_doc(v2_body, version="v3", full_plan="true",
                       other_files_required="none"), encoding="utf-8")
    result = generate(v3, slug_dir)
    assert result["unchanged_sections"] == ["s:scope", "s:columns", "s:links"]
    assert _section_tag(result["html"].read_text(encoding="utf-8"), "s:scope") == (
        '<section data-anchor-id="s:scope" data-unchanged-since="v1">')


def test_v1_never_marks_a_section(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(_doc(_V1_BODY), encoding="utf-8")
    result = generate(src, tmp_path / "review")
    assert result["unchanged_sections"] == []
    assert "data-unchanged-since" not in result["html"].read_text(encoding="utf-8")


def test_the_previous_rendered_page_stands_in_for_a_missing_source(tmp_path):
    slug_dir, v2 = _two_versions(tmp_path, _V1_BODY.replace("dual writes", "dual reads"))
    (slug_dir / "source" / "v1.md").unlink()
    result = generate(v2, slug_dir)
    assert result["unchanged_sections"] == ["s:scope", "s:columns", "s:links"]


def test_a_hand_built_previous_page_marks_nothing(tmp_path):
    slug_dir, v2 = _two_versions(tmp_path, _V1_BODY)
    (slug_dir / "source" / "v1.md").unlink()
    (slug_dir / "versions" / "v1.html").write_text(
        '<html><body><section data-anchor-id="s:scope"><h2>Scope</h2></section></body></html>',
        encoding="utf-8")
    result = generate(v2, slug_dir)
    assert result["unchanged_sections"] == []


def test_the_document_wrapper_keeps_sentinels_without_offline_chrome(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    slug_dir = tmp_path / "items-model-review"
    generate(src, slug_dir)
    html = (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8")

    assert "<!-- CANVAS CONTENT — injected by Claude ── -->" in html
    assert "<!-- END CANVAS CONTENT ──────────────────── -->" in html
    assert "{{" not in html.split("<!-- CANVAS CONTENT")[0]
    assert html.count("<title>Items model review</title>") == 1
    assert "exportFeedback" not in html
    assert 'id="panel"' not in html
    # The stylesheet is the first thing in the canvas and the only CSS on it.
    canvas = html.split("<!-- CANVAS CONTENT", 1)[1].split("-->", 1)[1]
    assert canvas.lstrip().startswith('<style data-annotate-style="managed">')
    assert canvas.count('<style data-annotate-style="managed">') == 1


def test_the_example_document_round_trips_with_more_than_twenty_anchors(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    slug_dir = tmp_path / "items-model-review"
    result = generate(src, slug_dir)

    assert result["anchors"] > 20
    assert result["cards"] == 3
    html = (slug_dir / "versions" / "v1.html").read_text(encoding="utf-8")
    canvas = html.split("<!-- CANVAS CONTENT", 1)[1].split("END CANVAS CONTENT", 1)[0]
    anchors = pagegen._ANCHOR_ATTR.findall(canvas)
    assert len(anchors) == len(set(anchors))        # uniqueness, end to end
    registry = json.loads(
        html.split("const ANCHOR_REGISTRY = ", 1)[1].split(";\n", 1)[0])
    assert set(registry) == set(anchors)
    assert result["anchors"] == len(anchors)
    for entry in registry.values():
        assert entry["name"] and entry["grp"]


# ── CLI ─────────────────────────────────────────────────────────────────────
def _cli(*argv, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "agent_annotate.cli", *argv],
        capture_output=True, text=True, cwd=cwd,
        env={**__import__("os").environ,
             "PYTHONPATH": str(__import__("pathlib").Path(pagegen.__file__).parents[1])},
    )


def test_new_example_prints_a_document_that_generate_accepts(tmp_path):
    proc = _cli("new", "--example")
    assert proc.returncode == 0, proc.stderr
    # Open questions first: the example's card leads, completed work follows.
    assert proc.stdout.index("```ask") < proc.stdout.index("## Progress")
    src = tmp_path / "page.md"
    src.write_text(proc.stdout, encoding="utf-8")
    with pytest.raises(PageGenError, match="image not found: shots/checkout-current.png"):
        generate(src, tmp_path / "slug")
    from test_pagegen_images import png
    (tmp_path / "shots").mkdir()
    for name in ("checkout-current.png", "checkout-proposed.png"):
        (tmp_path / "shots" / name).write_bytes(png(390, 844))
    result = generate(src, tmp_path / "slug")
    assert result["anchors"] >= 4 and result["cards"] == 1


def test_new_json_preserves_the_anchor_count_and_the_next_commands(tmp_path):
    src = tmp_path / "page.md"
    src.write_text(EXAMPLE, encoding="utf-8")
    proc = _cli("new", str(tmp_path / "items-model-review"), "--from", str(src), "--json")
    assert proc.returncode == 0, proc.stderr
    assert "anchors        3" in json.loads(proc.stdout)["output"]
    assert "publish " in proc.stdout
    assert "--version v1" in proc.stdout


def test_new_without_a_source_explains_itself():
    proc = _cli("new", "/tmp/nowhere")
    assert proc.returncode == 2
    assert "--from" in proc.stderr


def test_new_reports_a_lint_failure_on_stderr_with_a_nonzero_exit(tmp_path):
    src = tmp_path / "page.md"
    src.write_text("---\ntitle: Empty\n---\n", encoding="utf-8")
    proc = _cli("new", str(tmp_path / "slug"), "--from", str(src))
    assert proc.returncode == 1
    assert "no anchors" in proc.stderr
    assert not (tmp_path / "slug" / "versions").exists()


def test_new_default_output_is_one_line_naming_the_show_command(tmp_path):
    source = tmp_path / "page.md"
    source.write_text("## Result\n\nChecks passed.\n")
    result = _cli("new", str(tmp_path / "receipt"), "--from", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("v1 staged · show it: ") and result.stdout.endswith(f" publish {tmp_path / 'receipt'} --version v1\n")


def test_full_plan_accepts_reviewer_heading_without_a_persons_name(tmp_path):
    text = "---\nfull_plan: true\nother_files_required: none\n---\n\n## Scope\n\nA concrete plan.\n\n## Questions for reviewer\n\n```cards\n" + json.dumps([{"number": 1, "anchor_id": "d:q1", "decision_request": {"prompt": "Use the shared runtime?", "context": "Two clients.", "recommendation": "accept", "options": ["accept", "reject"], "evidence": [{"label": "Scope", "anchor": "s:scope"}]}}]) + "\n```\n"
    source = tmp_path / "plan.md"
    source.write_text(text)
    result = generate(source, tmp_path / "page", version="v2")
    assert result["cards"] == 1
