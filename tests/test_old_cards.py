"""#40128: older feedback comes a page at a time, newest first, from the whole or the split store alike."""

import json
import urllib.error
import urllib.parse
import urllib.request

import pytest
from test_page_store import PLAN, REVIEW, _kept, _q, _store

from agent_annotate.cli import _item_numbers
from agent_annotate.old_cards import old_cards
from agent_annotate.sync_server import _page_rules, _page_store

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
