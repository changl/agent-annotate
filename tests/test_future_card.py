"""The future version's card fixes in today's page (round 23), checked on the shipped web files."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src/agent_annotate/web"


def test_theme_switch_is_in_the_name_menu_not_the_top_bar():
    html = (WEB / "shell.html").read_text()
    panel = re.search(r'<div class="who-panel" id="who-panel" hidden>(.*?)\n      </div>', html, re.S).group(1)
    assert 'id="theme-toggle"' in panel
    assert html.count('id="theme-toggle"') == 1


def test_one_close_replaces_resolve_archive_and_the_menu():
    shell = (WEB / "shell.js").read_text()
    assert 'data-action="menu"' not in shell and "citem-menu" not in shell and "openMenuId" not in shell
    assert ">Resolve<" not in shell and ">Archive<" not in shell
    assert "b(cls === 'review' ? 'accept' : 'archive', 'Close'" in shell


def test_the_words_box_is_the_answer_with_no_separate_words_choice():
    shell = (WEB / "shell.js").read_text()
    assert "withAnswerInWords" not in shell
    assert "Or answer in your own words. With a choice picked, your words go with it." in shell
    block = shell[shell.index("function renderDecisionBlock"):shell.index("function foldsInDoc")]
    assert 'data-note-action="add"' not in block


def test_a_meter_is_kept_only_when_well_formed():
    from agent_annotate.sync_server import _meter
    good = {"opened_at": "2026-12-08T10:00:00.120Z", "answered_at": "2026-12-08T10:00:21Z", "clicks": 2, "keys": 14}
    assert _meter(good) == good
    for bad in (None, [], {**good, "extra": 1}, {**good, "clicks": -1}, {**good, "keys": 1.5}, {**good, "clicks": True},
                {**good, "answered_at": "2026-12-08T09:59:59Z"}, {**good, "opened_at": "yesterday"}):
        assert _meter(bad) is None, bad


def test_cards_have_a_grey_bar_and_16px_main_text():
    shell, adapter, content = ((WEB / f).read_text() for f in ("shell.css", "adapter.js", "content.css"))
    assert re.search(r"\.citem\{border-left:4px solid", shell)
    assert re.search(r"\.decision-prompt,\.decision-context,\.decision-say-ta\{font-size:calc\(16px", shell)
    assert re.search(r"\.annotate-decision-strip \{ border-left: 4px solid", adapter)
    assert ".annotate-decision-prompt, .annotate-decision-context" in adapter
    assert re.search(r"\.aa :is\(p,li,\.lede\)[^{]*\{font-size:calc\(16px", content)
