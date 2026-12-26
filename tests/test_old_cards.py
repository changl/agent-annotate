"""#40128: older feedback comes a page at a time, newest first, from the whole or the split store alike."""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from test_page_store import PLAN, REVIEW, _kept, _q, _store

from agent_annotate.categories import _follows_viewer
from agent_annotate.cli import _item_numbers
from agent_annotate.old_cards import old_cards
from agent_annotate.sync_server import _page_rules, _page_store

sys.path.insert(0, str(Path(__file__).parent / "browser"))  # its page makers, when this folder runs without them
DOCS = {"review": REVIEW, "plan:p": PLAN}


def _ask(store, doc="review", version="v3", listing="earlier", **more):
    return old_cards(store, DOCS, _page_rules(DOCS), doc, version, listing, **more)


@pytest.mark.parametrize("doc,version", [("review", "v3"), ("plan:p", "v2")])
def test_the_short_list_and_the_old_cards_together_are_all_that_is_shown(doc, version):
    store = _store()
    page = _page_store(store, {}, DOCS)
    old = _ask(store, doc, version)
    left = page["omitted"][doc]
    assert len(set(old["ids"]) - _kept(page)) == left["earlier"] and old["next"] is None and old["total"] == len(old["ids"])
    assert len(set(_ask(store, doc, version, "rest")["ids"]) - _kept(page)) == left["rest"]
    assert "plan-v3" not in old["ids"] and "now" not in old["ids"]


@pytest.mark.parametrize("doc,version", [("review", "v3"), ("plan:p", "v2")])
def test_an_open_card_with_the_agents_reply_last_is_in_the_short_list_and_a_resolved_one_is_not(doc, version):
    """agent-annotate-mmz9: it waits for the reviewer, whatever version it is on."""
    store, sent = _store(), {"flagged_for_session": True, "flagged_at": "2026-09-05T00:00:00Z"}
    said = [{"author": "agent:t", "text": "Which one?", "ts": "2026-09-06T00:00:00Z"}]
    mine = {"anchor_id": "s:mine", "version": "v1", "author": "reviewer@example.test", "status": "open", "text": "Why?", "created_at": "2026-09-01T00:00:00Z", **sent}
    answered = _q("answered", "s:mine", "v1", "Which way?", decision={"verdict": "comment", "text": "Left", "by": mine["author"], "ts": "2026-09-04T00:00:00Z"}, **sent)
    cards = [{**mine, "id": "replied", "replies": said}, {**answered, "replies": said},
             {**mine, "id": "no reply yet", "replies": []}, {**mine, "id": "resolved", "replies": said, "status": "resolved_in_version"},
             {**mine, "id": "addressed", "replies": said, "status": "addressed_by_agent"},
             {**mine, "id": "his word last", "replies": said + [{"author": mine["author"], "text": "This", "ts": "2026-09-07T00:00:00Z", "sent_at": "2026-09-08T00:00:00Z"}], "flagged_at": "2026-09-08T00:00:00Z"}]
    store["anchors"]["s:mine"] = [c if doc == "review" else {**c, "doc": doc, "category": "plans"} for c in cards]
    wait, rest = {"replied", "answered"}, {c["id"] for c in cards} - {"replied", "answered"}
    page, old = _page_store(store, {}, DOCS), set(_ask(store, doc, version)["ids"])
    assert wait <= _kept(page) and not rest & _kept(page)
    assert rest <= old and not wait & old and len(old - _kept(page)) == page["omitted"][doc]["earlier"]
    assert {c["id"] for c in store["anchors"]["s:mine"] if _follows_viewer(c)} == wait  # its unread mark counts too


def _many(n=130):
    store = {"anchors": {}, "archived": {}}
    for i in range(n):
        area = "archived" if i % 3 == 0 else "anchors"
        store[area][f"s:{i}"] = [_q(f"c{i:03}", f"s:{i}", "v1", f"Question {i}?", number=i + 1, carry_history=["long"],
                                   status="archived" if i % 3 == 0 else "addressed_by_agent", created_at=f"2026-09-{1 + i // 10:02}T10:00:00Z",
                                   replies=[{"text": "The Hotel list"}] if i % 10 == 0 else [], decision={"verdict": "accept"})]
    return store


def test_pages_follow_each_other_newest_first_without_a_gap():
    store, after, seen = _many(), None, []
    while True:
        page = _ask(store, after=after)
        assert page["total"] == 130 and len(page["ids"]) <= 50
        assert {c["id"] for area in ("anchors", "archived") for cs in page[area].values() for c in cs} == set(page["ids"])
        assert "carry_history" not in json.dumps(page)
        seen += page["ids"]
        if page["next"] is None:
            break
        after = tuple(page["next"])
        store["anchors"]["s:new"] = [_q("newer", "s:new", "v2", "Came meanwhile?", number=900, created_at="2026-10-01T10:00:00Z")]
        store["anchors"]["s:new"][0]["withdrawn"] = {"reason": "x"}  # not listed, and it moves nothing
    assert seen == [f"c{i:03}" for i in reversed(range(130))]


def test_a_page_read_again_has_every_card_between_its_two_places():
    """Review 30: cards become old, are opened again and are added between two reads; none falls between two pages."""
    store, places, end = _many(), [None], ("", -1, "")
    while len(places) == 1 or places[-1] != end:
        places.append(tuple(_ask(store, after=places[-1])["next"] or end))
    for name, when in (("top", "2026-10-01"), ("mid", "2026-09-08"), ("low", "2026-08-01")):
        store["anchors"][f"s:{name}"] = [_q(name, f"s:{name}", "v1", "Settled now?", number=500, status="addressed_by_agent",
                                          created_at=f"{when}T10:00:00Z", decision={"verdict": "accept"})]
    again = store["anchors"]["s:100"][0]
    again["status"] = "open"
    again.pop("decision")
    pages = [_ask(store, after=a, until=b)["ids"] for a, b in zip(places, places[1:], strict=False)]
    seen = [cid for page in pages for cid in page]
    assert len(pages) == 3 and pages[0][0] == "top" and pages[-1][-1] == "low" and "c100" not in seen
    assert seen == _ask(store, size=1000)["ids"] and len(seen) == len(set(seen)) == 132


def test_the_search_finds_every_word_a_card_shows():
    store = _many()
    page = _ask(store, search="hotel  LIST")
    assert page["total"] == 13 and page["ids"][0] == "c120"
    assert _ask(store, search="#77")["ids"] == ["c076"]
    assert _ask(store, search="hotel nowhere")["total"] == 0


def test_an_older_version_lists_only_what_came_before_it():
    store = {"anchors": {f"s:{v}": [_q(v, f"s:{v}", v, "Which?", status="addressed_by_agent")] for v in ("v1", "v2", "v3")}, "archived": {}}
    assert _ask(store, version="v2")["ids"] == ["v1"]
    assert sorted(_ask(store, version="v3")["ids"]) == ["v1", "v2"]


def test_one_version_comes_whole_with_the_count_of_what_was_before_it():
    store = _many()
    store["anchors"]["s:two"] = [_q("two", "s:two", "v2", "Second?", status="addressed_by_agent")]
    page = _ask(store, version="v2", listing="version")
    assert page["ids"] == ["two"] and page["earlier"] == 130 == _ask(store, version="v2")["total"]
    page = _ask(store, version="v1", listing="version")
    assert len(page["ids"]) == 130 and page["next"] is None and page["earlier"] == 0


@pytest.mark.parametrize("n", [60, 400], ids=["one file", "split"])
def test_an_oddly_stored_card_stops_no_read_of_older_cards(tmp_path, n):
    """With a question or an answer stored as text, 2.43.8 gave no reply to the first read of the page. Here each card is listed, found and named like any other."""
    from browser.test_card_layout import _serve
    from browser.test_keep_drafts import _directory
    from browser.test_page_budget import _long_history
    directory = _directory(tmp_path)
    _long_history(directory, n)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    odd = {"answer-text": {"decision": "accept"}, "note-text": {"replies": ["hi"]}, "nothing": {"decision": None, "replies": None, "decision_request": None},
           "question-text": {"decision_request": "Which?"}, "number-text": {"number": "77"}, "no-time": {"created_at": None, "text": None},
           "target-text": {"target": "legacy", "response_text": 5}}
    for name, fields in odd.items():
        store["anchors"][f"s:{name}"] = [{**store["anchors"]["s:old8"][0], "id": f"odd-{name}", "anchor_id": f"s:{name}", "text": "Oddly zebra", **fields}]
    path.write_text(json.dumps(store))
    process, base = _serve(tmp_path, directory)

    def get(**query):
        with urllib.request.urlopen(base + "comments.json?" + urllib.parse.urlencode(query)) as r:
            return json.load(r)
    try:
        shown = {c["id"] for area in ("anchors", "archived") for cs in get(view="poll")[area].values() for c in cs}
        short = {c["id"] for area in ("anchors", "archived") for cs in get(view="page")[area].values() for c in cs}
        seen, after = [], ""
        while after is not None:
            page = get(view="old", doc="review", list="earlier", after=json.dumps(after) if after else "")
            seen, after = seen + page["ids"], page["next"]
        assert len(seen) == len(set(seen)) and shown == short | set(seen) and {f"odd-{name}" for name in odd} <= shown
        assert get(view="old", doc="review", list="earlier", q="zebra")["total"] >= len(odd) - 2  # one has no text, one is open
        assert {f"odd-{name}" for name in odd} <= set(get(view="old", doc="review", list="version", v="v0")["ids"])
        assert get(view="old", doc="review", list="rest")["total"] > 0
        assert "omitted" in get(view="page", also=",".join(f"odd-{name}" for name in odd))
    finally:
        process.terminate()
        process.wait(10)


@pytest.mark.parametrize("n", [60, 400], ids=["one file", "split"])
def test_the_server_answers_from_one_file_and_from_a_split_store(tmp_path, n):
    from browser.test_card_layout import _serve
    from browser.test_keep_drafts import _directory
    from browser.test_page_budget import _long_history
    directory = _directory(tmp_path)
    _long_history(directory, n)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for i in (2, 4, 6):  # one question on three versions: #77, #77·2, #77·3
        store["anchors"][f"s:old{i}"][0]["number"] = 77
    # The agent prepares v9: the reviewer gets nothing of it, and it changes no label, count or hit (review 30).
    store["anchors"]["s:old8"].append({**store["anchors"]["s:old8"][0], "id": "hidden", "version": "v9", "number": 77, "text": "Hidden zebra", "status": "addressed_by_agent"})
    store["archived"]["s:old9"].append({**store["archived"]["s:old9"][0], "id": "hidden-too", "version": "v9", "number": 77})
    now = next(c for items in store["anchors"].values() for c in items if c.get("version") == "v1")
    now["number"] = 500
    store["anchors"]["s:hidden"] = [{**store["anchors"]["s:old8"][0], "id": "hidden-now", "anchor_id": "s:hidden", "version": "v9", "number": 500}]
    path.write_text(json.dumps(store))
    process, base = _serve(tmp_path, directory)

    def get(**query):
        with urllib.request.urlopen(base + "comments.json?" + urllib.parse.urlencode({"view": "old", "doc": "review", "list": "earlier", **query})) as r:
            return json.load(r)
    try:
        with urllib.request.urlopen(base + "comments.json?view=page") as r:
            short = json.load(r)
        seen, after, numbers = [], "", {}
        while after is not None:
            page = get(after=json.dumps(after) if after else "")
            seen, after = seen + page["ids"], page["next"]
            numbers.update(page["numbers"])
        with urllib.request.urlopen(base + "comments.json?view=poll") as r:
            shown = json.load(r)
        whole = _item_numbers(shown)
        ids = {c["id"] for area in ("anchors", "archived") for cs in shown[area].values() for c in cs}
        assert "hidden" not in ids and "hidden-too" not in ids and set(seen) <= ids and page["total"] == len(seen)
        assert get(q="zebra")["total"] == 0 and get(q="#77")["total"] == 3 and not {"hidden", "hidden-too"} & set(get(list="version", v="v0")["ids"])
        assert short["numbers"] == {cid: whole[cid] for cid in short["numbers"]}
        with urllib.request.urlopen(base + "comments.json?view=page&also=old-2,old-4,old-6") as r:
            named = json.load(r)["numbers"]  # a poll brings them by id: the labels stay
        assert {i: named[i] for i in ("old-2", "old-4", "old-6")} == {i: whole[i] for i in ("old-2", "old-4", "old-6")}
        assert numbers == {cid: whole[cid] for cid in seen} and {numbers[f"old-{i}"] for i in (2, 4, 6)} == {77, "77·2", "77·3"}
        assert len(seen) == len(set(seen)) and {f"old-{i}" for i in range(n)} <= set(seen)
        assert len(set(seen) - _kept(short)) == short["omitted"]["review"]["earlier"]
        assert get(q="question 7?")["total"] >= 1
        for bad in ({"doc": "nowhere"}, {"list": "x"}, {"after": "[1]"}):
            with pytest.raises(urllib.error.HTTPError) as refused:
                get(**bad)
            assert refused.value.code in (400, 404)
    finally:
        process.terminate()
        process.wait(10)


def _unpublished(directory, store):
    """The first publication was interrupted: no version is published, v1 is only staged."""
    path = directory / "current.meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "current": None, "history": []}))
    (directory / ".review-drafts").mkdir(exist_ok=True)
    (directory / ".review-drafts" / "v1.json").write_text(json.dumps({"version": "v1"}))


def _staged(directory, store):
    """v9 is staged: a note and a question on numbers of visible cards."""
    (directory / ".review-drafts").mkdir(exist_ok=True)
    (directory / ".review-drafts" / "v9.json").write_text(json.dumps({"version": "v9"}))
    note = store["anchors"]["s:old2"][0]
    store["anchors"]["s:old2"] += [{**note, "id": "staged-note", "version": "v9"}, {**note, "id": "staged-question", "version": "v9", "status": "open", "decision": None}]


def _settled(directory, store):
    """Withdrawn, archived, set back to open, and answered by another reviewer."""
    store["anchors"]["s:old4"][0]["withdrawn"] = {"reason": "Settled", "decision_request": store["anchors"]["s:old4"][0].pop("decision_request")}
    store["anchors"]["s:old6"][0]["status"] = "archived"
    store["anchors"]["s:old8"][0].update(status="open", decision=None)
    store["anchors"]["s:old10"][0]["decision"] = {"verdict": "comment", "text": "Mine", "by": "Other <other@example.com>", "ts": "2026-09-01T10:00:00Z"}


@pytest.mark.parametrize("n", [60, 400], ids=["one file", "split"])
@pytest.mark.parametrize("state", [None, _unpublished, _staged, _settled], ids=lambda f: getattr(f, "__name__", "as it is").strip("_"))
def test_the_new_reads_together_are_the_whole_list_card_for_card_and_label_for_label(tmp_path, state, n):
    from browser.test_card_layout import _serve
    from browser.test_keep_drafts import _directory
    from browser.test_page_budget import _long_history
    directory = _directory(tmp_path)
    _long_history(directory, n)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for i in range(0, 30, 2):  # five questions, three copies each
        store["anchors"][f"s:old{i}"][0]["number"] = 1000 + i // 6
    if state and state is not _unpublished:
        state(directory, store)
    path.write_text(json.dumps(store))
    process, base = _serve(tmp_path, directory)
    if state is _unpublished:  # after the start: the server's own check asks for the page
        state(directory, store)

    def get(**query):
        with urllib.request.urlopen(base + "comments.json?" + urllib.parse.urlencode(query)) as r:
            answer = json.load(r)
        return {c["id"]: c for area in ("anchors", "archived") for cs in answer.get(area, {}).values() for c in cs}, answer
    try:
        whole, answer = get(view="poll")
        labels, now = _item_numbers(answer), answer.get("current_version") or ""
        short, page = get(view="page")
        got, numbers = dict(short), dict(page["numbers"])

        def take(cards, answer):
            assert cards.keys() <= whole.keys(), cards.keys() - whole.keys()  # nothing he may not see
            for cid, c in cards.items():
                own = {k: v for k, v in whole[cid].items() if k not in ("carry_history", "number")}  # its number: the label below
                assert {k: v for k, v in c.items() if k != "number"} == own, cid
                assert answer["numbers"].get(cid) == labels[cid], cid
            got.update(cards)
            numbers.update(answer["numbers"])
        for listing in ("earlier", "rest"):
            seen, after = 0, None
            while seen == 0 or after:
                cards, answer = get(view="old", doc="review", v=now, list=listing, **({"after": json.dumps(after)} if after else {}))
                take(cards, answer)
                seen, after = seen + len(cards), answer["next"]
                if not cards:
                    break
            assert seen == answer["total"]
        for version in {c.get("version") for c in store["anchors"]["s:old2"]} | {"v0", "v1", "v9"}:
            take(*get(view="old", doc="review", v=version, list="version"))
        assert not get(view="old", doc="review", v=now, list="earlier", q="staged")[0]
        named = [c["id"] for items in store["anchors"].values() for c in items][:150]
        cards, answer = get(view="page", also=",".join(named))
        take(cards, answer)
        gone = {cid for cid, c in whole.items() if c.get("withdrawn")}  # listed in History only
        assert got.keys() | gone == whole.keys() and all(numbers[cid] == labels[cid] for cid in got)
    finally:
        process.terminate()
        process.wait(10)
