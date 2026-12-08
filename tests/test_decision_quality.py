"""Card refusals are narrow, atomic, and shared by new and ask."""

import json
from types import SimpleNamespace

import pytest

from agent_annotate import cli, pagegen
from agent_annotate.decision_quality import card_refusal


def _card(prompt="Approve the timeout?", **request):
    return {"anchor_id": "d:question", "decision_request": {"prompt": prompt, **request}}


@pytest.mark.parametrize("fields", [
    {"prompt": "Accept all 41"},
    {"prompt": "Approve all?"},
    {"prompt": "Confirm both changes?"},
    {"prompt": "Approve these 41 recommendations?"},
    {"prompt": "Confirm the 2 rows?"},
    {"prompt": "Accept 10 items?"},
    {"options": ["Accept all", "Keep reviewing"]},
    {"options": [{"id": "accept_all", "label": "Continue"}]},
    {"prompt": "Approve these?", "options": [{"id": "yes", "label": "All 41 recommendations"}]},
])
def test_explicit_bulk_approval_is_refused(fields):
    assert "one decision" in card_refusal(_card(**fields), {"d:question"})


@pytest.mark.parametrize("fields", [
    {"prompt": "Approve 1 item?"},
    {"prompt": "Use a timeout of 41 seconds?"},
    {"prompt": "Choose between 3 recommendations?"},
    {"prompt": "Approve the timeout?", "context": "There are 41 rows in the report."},
    {"prompt": "Confirm the fallback?", "options": ["Accept", "Reject"]},
    {"prompt": "Keep all rows visible?"},
    {"prompt": "Approve the limit of 2 rows per page?"},
    {"prompt": "Confirm changing the minimum to 3 items?"},
])
def test_single_decisions_and_comparisons_are_not_bulk_approval(fields):
    assert card_refusal(_card(evidence=[{"anchor": "s:scope"}], **fields), {"s:scope", "d:question"}) is None


def test_every_evidence_target_must_exist_and_card_cannot_be_its_own_evidence():
    card = _card(evidence=[{"anchor": "s:gone"}, {"anchor": "s:scope"}])
    assert "s:gone" in card_refusal(card, {"s:scope", "d:question"})
    assert card_refusal(card, {"s:gone", "s:scope"}) is None
    assert "at least one" in card_refusal(_card(), {"d:question"})
    assert "visible content" in card_refusal(_card(evidence=[{"anchor": "d:question"}]), {"d:question"})


def _snapshot(directory):
    return {str(path.relative_to(directory)): path.read_bytes()
            for path in directory.rglob("*") if path.is_file()}


@pytest.mark.parametrize("bad", [
    _card("Accept all 41"),
    _card(evidence=[{"anchor": "s:missing"}]),
])
def test_ask_refuses_whole_batch_in_one_line_without_writing(tmp_path, monkeypatch, capsys, bad):
    directory = tmp_path / "page"
    (directory / "versions").mkdir(parents=True)
    (directory / "versions" / "v2.html").write_text('<p data-anchor-id="s:scope">Evidence</p>')
    (directory / "comments.json").write_text('{"schema_version":2,"anchors":{},"archived":{}}')
    source = tmp_path / "cards.json"
    valid = _card("Choose an option letter: A/B?", evidence=[{"anchor": "s:scope"}])
    source.write_text(json.dumps([valid, bad]))
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("reviews", "demo", {"slug_dir": str(directory)})])
    monkeypatch.setattr(cli, "_api", lambda *a: pytest.fail("refused batch reached the API"))
    before = _snapshot(directory)
    assert cli.cmd_ask(SimpleNamespace(slug="reviews/demo", from_file=str(source), version="v2",
                                      project=None, author=None, json=False)) == 2
    captured = capsys.readouterr()
    assert len(captured.err.splitlines()) == 1
    assert not captured.out
    assert _snapshot(directory) == before


def test_new_refuses_bulk_approval_before_writing_existing_page(tmp_path, monkeypatch, capsys):
    directory = tmp_path / "page"
    directory.mkdir()
    (directory / "keep.txt").write_text("Existing reviewer content")
    source = tmp_path / "source.md"
    source.write_text('## Proposal\n\nA change.\n\n```cards\n' + json.dumps([_card("Accept all 41")]) + '\n```\n')
    monkeypatch.setattr(cli, "_registry_entries", lambda: [])
    before = _snapshot(directory)
    assert pagegen.cmd_new(SimpleNamespace(slug_dir=str(directory), from_file=str(source),
        project="reviews", version="v2", label=None, publish=True, ask=True, exception=None)) == 1
    captured = capsys.readouterr()
    assert len(captured.err.splitlines()) == 1
    assert "one decision" in captured.err
    assert not captured.out
    assert _snapshot(directory) == before


def test_new_checks_rendered_anchors_instead_of_trusting_registry(tmp_path, monkeypatch, capsys):
    source = tmp_path / "source.md"
    source.write_text('## Proposal\n\nA change.\n\n```cards\n' + json.dumps([_card()]) + '\n```\n')
    render = pagegen.render

    def missing_location(*args):
        canvas, registry, cards = render(*args)
        return canvas.replace('data-anchor-id="d:question"', ''), registry, cards

    monkeypatch.setattr(pagegen, "render", missing_location)
    monkeypatch.setattr(cli, "_registry_entries", lambda: [])
    directory = tmp_path / "page"
    assert pagegen.cmd_new(SimpleNamespace(slug_dir=str(directory), from_file=str(source),
        project="reviews", version="v1", label=None, publish=True, ask=True, exception=None)) == 1
    assert len(capsys.readouterr().err.splitlines()) == 1
    assert not directory.exists()


def _page(tmp_path, results):
    source = tmp_path / "source.md"
    source.write_text("## Results\n\n" + results + "\n\n```ask\nMerge the receipt fix?\n+ Merge: It goes out.\n"
                      "- Hold: It waits.\n```\n")
    return source


@pytest.mark.parametrize("results, refused", [
    ("Done.", True),
    ("Done. `checks pass` inline is not output.", True),
    ("Done: [run log](https://example.com/run/1).", False),
    ("```details\nTest output\n12 passed\n```", False),
    ("```\n12 passed in 3 s\n```", False),
    ("![After](shot.png)", False),
])
def test_an_approval_card_needs_a_picture_file_or_test_output(tmp_path, results, refused):
    (tmp_path / "shot.png").write_bytes(_PNG)
    source = _page(tmp_path, results)
    if refused:
        with pytest.raises(pagegen.PageGenError, match="approval with nothing to check · fix: "):
            pagegen.generate(source, tmp_path / "page")
    else:
        assert pagegen.generate(source, tmp_path / "page")["cards"] == 1


def test_a_question_that_is_not_an_approval_needs_no_proof():
    anchors = {"s:plan"}
    card = _card("Which day should the reminder go out?", evidence=[{"anchor": "s:plan"}])
    assert card_refusal(card, anchors, proof=set()) is None
    assert "nothing to check" in card_refusal(_card("Ship it?", evidence=[{"anchor": "s:plan"}]), anchors, proof=set())
    assert card_refusal(_card("Ship it?", evidence=[{"anchor": "s:plan"}]), anchors, proof={"s:plan"}) is None


def test_proof_anchors_cover_the_sections_that_hold_the_proof():
    from agent_annotate.decision_quality import proof_anchors
    markup = ('<section data-anchor-id="s:a"><p data-anchor-id="s:a:p1">Text <a href="/x">log</a></p></section>'
              '<section data-anchor-id="s:b"><p data-anchor-id="s:b:p1">Text</p><img src="x.png"></section>'
              '<section data-anchor-id="s:c"><p>Plain</p><br></section>'
              '<figure data-anchor-id="fig:shot"></figure>')
    assert proof_anchors(markup) == {"s:a", "s:a:p1", "s:b", "fig:shot"}


def test_the_closest_earlier_answer_is_printed_once_per_card(tmp_path, monkeypatch, capsys):
    directory = tmp_path / "page"
    (directory / "versions").mkdir(parents=True)
    (directory / "versions" / "v2.html").write_text('<p data-anchor-id="s:scope">Evidence <a href="/run">run</a></p>')
    (directory / "comments.json").write_text('{"schema_version":2,"anchors":{},"archived":{}}')
    (directory / "rounds.ndjson").write_text("".join(json.dumps(r) + "\n" for r in [
        {"id": "r1", "ts": "2026-11-20T10:00:00Z", "answers": [
            {"number": 9, "prompt": "Delete old worker branches whose work is on main?", "verdict": "select",
             "text": "Yes, with proof. Don't ask again.", "by": "reviewer@example.com"},
            {"number": 10, "prompt": "Which colour for the badge?", "verdict": "select", "text": "Blue",
             "by": "reviewer@example.com"}]},
        {"id": "r2", "ts": "2026-11-21T10:00:00Z", "answers": [
            {"number": 11, "prompt": "Delete old worker branches whose work is on main?", "verdict": "comment",
             "text": "I already answered this", "by": "reviewer@example.com"}]}]))
    source = tmp_path / "cards.json"
    source.write_text(json.dumps([
        {**_card("Delete the old worker branches whose work is already on main?", evidence=[{"anchor": "s:scope"}]),
         "number": 12},
        {**_card("How long should the session timeout be?", evidence=[{"anchor": "s:scope"}]),
         "anchor_id": "d:other", "number": 13}]))
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("reviews", "demo", {"slug_dir": str(directory)})])
    monkeypatch.setattr(cli, "_commit_review", lambda *a: 0)
    assert cli.cmd_ask(SimpleNamespace(slug="reviews/demo", from_file=str(source), version="v2", project=None,
                                       author=None, json=False, ready=True)) == 0
    assert capsys.readouterr().err.splitlines() == [
        'WARN #12 answered before as #11 on 2026-11-21: "Delete old worker branches whose work is on main?" '
        "→ comment: I already answered this · withdraw the card if that settles it"]


_PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                     "1f15c4890000000d49444154789c6360000002000154a24f5f0000000049454e44ae426082")
