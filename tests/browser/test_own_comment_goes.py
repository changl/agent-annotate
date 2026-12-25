"""The reviewer's own comment, edited after it went out, reaches the agent's inbox, together with a reply."""
import json
from types import SimpleNamespace

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_send_small_fix import _agent, _rounds, _store

from agent_annotate import cli

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


class Comment:
    """His comment on the document, sent once and answered by the agent."""

    def __init__(self, base, directory, width, capsys):
        self.width, self.directory, self.capsys = width, directory, capsys
        rows._reviewer(base, "api/comments", {"anchor_id": "s:checks", "text": "First words", "version": "v1"})
        self.id = next(c for c in _store(directory) if c["text"] == "First words")["id"]
        rows._reviewer(base, "api/push-session", {})
        _agent(base, f"api/comments/{self.id}/reply", {"text": "The agent's answer"})
        self.inbox()
        self.at = f'#comment-list [data-comment-id="{self.id}"] '

    def inbox(self):
        """What the agent reads now."""
        self.capsys.readouterr()
        assert cli.cmd_inbox(SimpleNamespace(slug="review", project="sandbox", unread=True, json=False, verbose=False, all_events=False, category=None)) == 0
        return self.capsys.readouterr().out.partition(" comment ")[2].partition("\n14 cards")[0]

    def show(self, page):
        if self.width == 390:
            page.evaluate("() => AnnotateDocs.setMobileSheetOpen(true)")
        page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
        page.locator(self.at + '[data-action="menu"]').wait_for()

    def edit(self, page, text, saved=True):
        self.show(page)
        page.locator(self.at + '[data-action="menu"]').click()
        page.locator(self.at + '[data-action="edit"]').click()
        page.locator("#comment-list .edit-ta").fill(text)
        page.locator('#comment-list [data-action="edit-save"]').click()
        if saved:
            page.wait_for_function("([id, text]) => AnnotateDocs.findComment(id).text === text", arg=[self.id, text])

    def reply(self, page, text):
        self.show(page)
        page.locator(self.at + "[data-reply-for]").fill(text)
        page.locator(self.at + '[data-action="reply"]').click()
        page.wait_for_function("([id, text]) => AnnotateDocs.findComment(id).replies.some(r => r.text === text && !r.pending)", arg=[self.id, text])

    def move(self, page):
        """Re-pin, then another place in the document."""
        self.show(page)
        page.locator(self.at + '[data-action="menu"]').click()
        page.locator(self.at + '[data-action="repin"]').click()
        if self.width == 390:
            page.evaluate("() => AnnotateDocs.setMobileSheetOpen(false)")
        was = page.evaluate("id => AnnotateDocs.findComment(id).anchor_id", self.id)
        place = "s:checks" if was != "s:checks" else "d:q3"
        page.evaluate("place => document.getElementById('content-frame').contentWindow.openPopover(place, 10, 10)", place)  # as a click there does
        page.wait_for_function("([id, was]) => AnnotateDocs.findComment(id).anchor_id !== was", arg=[self.id, was])

    def send(self, page):
        rows._open(page, self.width)
        row = page.locator(f'#sum-list [data-sum-id="{self.id}"] .rl-note').inner_text()
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !AA.send.isOpen()", timeout=30000)
        last = _rounds(self.directory)[-1]
        (answer,), (line,) = last["answers"], last["receipt"]
        return row, answer["text"], line["answer"], self.inbox()


@WIDTHS
@pytest.mark.parametrize("did, said", [(["edit"], "Edited comment: New words"), (["reply"], "A reply"),
                                       (["edit", "reply"], "Edited comment: New words\n\nA reply")], ids=["edit", "reply", "both"])
def test_the_window_the_receipt_and_the_inbox_say_the_same(tmp_path, monkeypatch, capsys, width, did, said):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        page = computer()
        for what in did:
            comment.edit(page, "New words") if what == "edit" else comment.reply(page, "A reply")
        rows._shows(page, "1")
        assert comment.send(page) == (said,) * 4
        rows._shows(page, "0")


@WIDTHS
@pytest.mark.parametrize("text", ["First words", "New words"], ids=["unchanged", "changed"])
@pytest.mark.parametrize("addressed", [False, True], ids=["open", "addressed"])
def test_a_save_from_before_this_version_shows_as_it_did(tmp_path, monkeypatch, capsys, width, text, addressed):
    """Up to 2.43.6 every Save took the sent mark off, changed or not; this test passes there too."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        path = directory / "comments.json"
        whole = json.loads(path.read_text())
        next(c for items in whole["anchors"].values() for c in items if c["id"] == comment.id).update(text=text, flagged_for_session=False)
        path.write_text(json.dumps(whole))
        if addressed:
            _agent(base, f"api/comments/{comment.id}", {"status": "addressed_by_agent", "response_text": "Done."}, method="PUT")
        page = computer()
        rows._polls(page)
        rows._shows(page, "0" if addressed else "1")
        if not addressed:
            assert comment.send(page)[:3] == (text,) * 3
        rows._shows(page, "0")


@WIDTHS
@pytest.mark.parametrize("edited_at, seen, count", [("2020-01-03T00:00:00Z", "open", "0"), ("2020-01-03T00:05:00Z", "open", "1"),
                                                    ("2020-01-03T00:00:00Z", "addressed_by_agent", "1"),
                                                    ("2020-01-03T00:00:00Z", {"response_text": "Done."}, "1"),
                                                    ("2020-01-03T00:00:00Z", {"resolved_at": "2020-01-02T12:00:00Z"}, "1"),
                                                    ("2020-01-03T00:00:00Z", {"resolved_at": "2020-01-01T12:00:00Z"}, "0")],
                         ids=["move", "move-reopen", "reopen-move", "addressed-before-november", "resolved-before-november", "resolved-earlier"])
def test_a_move_and_a_re_open_from_before_this_version_count_as_they_did(tmp_path, monkeypatch, capsys, width, edited_at, seen, count):
    """Review 27: a move hides only its own edit time, never a Re-open. Before November no agent_snapshot was kept."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        path = directory / "comments.json"
        whole = json.loads(path.read_text())
        card = next(c for items in whole["anchors"].values() for c in items if c["id"] == comment.id)
        card.update(created_at="2020-01-01T00:00:00Z", flagged_at="2020-01-02T00:00:00Z", edited_at=edited_at, edited_by=card["author"],
                    reanchor={"strategy": "manual-repin", "ts": "2020-01-03T00:00:00.400Z"},
                    **({"agent_snapshot": {**card, "status": seen}} if isinstance(seen, str) else seen))
        path.write_text(json.dumps(whole))
        page = computer()
        rows._polls(page)
        rows._shows(page, count)
        if count == "1":
            assert comment.send(page)[:3] == ("First words",) * 3
            rows._shows(page, "0")


@WIDTHS
def test_an_edit_on_one_computer_goes_with_the_send_of_another(tmp_path, monkeypatch, capsys, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        one, other = computer(), computer()
        comment.edit(one, "New words")
        comment.reply(one, "A reply")
        rows._polls(other)
        rows._shows(other, "1")
        assert comment.send(other) == ("Edited comment: New words\n\nA reply",) * 4
        comment.edit(one, "Newest words")  # after that Send, before this computer has heard of it
        rows._polls(one)
        rows._shows(one, "1")
        assert comment.send(one) == ("Edited comment: Newest words",) * 4


@WIDTHS
@pytest.mark.parametrize("addressed", [False, True], ids=["open", "addressed"])
@pytest.mark.parametrize("did, said", [
    (["move"], None), (["move", "move", "edit"], "Edited comment: New words"), (["edit", "move"], "Edited comment: New words"),
    (["move", "reply"], "A reply")], ids=["move", "moves-edit", "edit-move", "move-reply"])
def test_a_moved_pin_sends_no_old_words_from_either_computer(tmp_path, monkeypatch, capsys, width, did, said, addressed):
    """Review 26. Moved on one computer, looked at and sent on the other."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        if addressed:
            _agent(base, f"api/comments/{comment.id}", {"status": "addressed_by_agent", "response_text": "Done."}, method="PUT")
        one, other = computer(), computer()
        other.wait_for_timeout(1100)  # a second later: the times are whole seconds
        for what in did:
            {"move": lambda: comment.move(one), "edit": lambda: comment.edit(one, "New words"), "reply": lambda: comment.reply(one, "A reply")}[what]()
        for page in (one, other):
            rows._polls(page)
            rows._shows(page, "1" if said else "0")
        if said:
            assert comment.send(other) == (said,) * 4
            rows._polls(one)
            rows._shows(one, "0")
        assert next(c for c in _store(directory) if c["id"] == comment.id)["reanchor"]["strategy"] == "manual-repin"


@WIDTHS
def test_a_send_waits_for_an_edit_on_its_way(tmp_path, monkeypatch, capsys, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        page = computer()
        comment.reply(page, "A reply")
        waiting = []
        page.route(f"**/api/comments/{comment.id}*", lambda route: waiting.append(route) if route.request.method == "PUT" else route.continue_())
        comment.edit(page, "New words", saved=False)
        rows._open(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_timeout(1500)
        assert len(waiting) == 1 and len(_rounds(directory)) == 1  # the one that sent the comment first
        waiting[0].continue_()
        page.wait_for_function("() => !AA.send.isOpen()", timeout=30000)
        assert comment.inbox() == "Edited comment: New words\n\nA reply"
        assert [line["answer"] for line in _rounds(directory)[-1]["receipt"]] == ["Edited comment: New words\n\nA reply"]
