"""The future version's card fixes in today's page (round 23), in a real headless Chrome."""

import json

import pytest
from test_keep_drafts import _directory, _session

playwright = pytest.importorskip("playwright.sync_api")


def _stored(directory, cid):
    store = json.loads((directory / "comments.json").read_text())
    return next(c for area in ("anchors", "archived") for items in (store.get(area) or {}).values()
                for c in items if c["id"] == cid)


def test_one_close_in_place_of_resolve_archive_and_the_menu(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _base, _):
        assert page.locator('#comment-list [data-action="menu"], #comment-list .citem-menu').count() == 0
        card = page.locator('#comment-list .citem[data-comment-id="question-11"]')
        acts = card.locator(".citem-acts button")
        assert acts.all_inner_texts() == ["Close"]
        acts.first.click()
        page.wait_for_function("() => !document.querySelector('#comment-list .citem.decision-required[data-comment-id=\"question-11\"]')")
        assert _stored(directory, "question-11")["status"] == "archived"
