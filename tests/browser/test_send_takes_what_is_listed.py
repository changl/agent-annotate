"""The page lists exactly what the server takes with a Send of this reviewer, no more and no less: random cards of two reviewers and the
agent, sent, answered, discarded, reopened, archived, held back, on three plans, in Findings and in the Library (agent-annotate-ecsz)."""
import json
import random
import urllib.request

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_other_plan import _go
from test_send_small_fix import _open_send

from agent_annotate.categories import publish_plan_revision
from agent_annotate.sync_server import _comment_needs_push

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
OTHER, AGENT = "second@example.com", "agent:old"
MADE, FIRST, SENT, LATER = (f"2026-10-0{day}T10:00:00Z" for day in (1, 2, 3, 4))
PLACES = ["plan:alpha", "plan:beta", "plan:gamma", "plan:gone", "library", "library-gone", "findings", "findings-gone"]


def _card(rng, n, me):
    """A card as the server could have stored it. Its text says what it is, for a failed comparison."""
    who = lambda *more: rng.choice([me, me, OTHER, AGENT, *more])  # noqa: E731
    place, author, asked = rng.choice(PLACES), who(AGENT), rng.random() < .5
    if asked:
        author = AGENT
    card = {"id": f"card-{n}", "number": 1000 + n, "author": author, "text": f"Card {n}", "created_at": MADE, "version": "v1", "replies": [],
            "status": rng.choice(["open"] * 6 + ["addressed_by_agent", "resolved_in_version", "user_confirmed", "archived"])}
    if place.startswith("plan:"):
        card.update(category="plans", doc=place, anchor_id=f"s:{n}")
    elif place.startswith("library"):
        card.update(category="library", anchor_id="copy:item1" if place == "library" else f"copy:gone{n}")
    else:
        card.update(category="findings", anchor_id="finding:1" if place == "findings" and not asked else f"finding:{n}")
        if asked and place == "findings":
            card["finding"] = {"set": "design", "title": f"Finding {n}"}
    if asked:
        card["decision_request"] = {"prompt": f"Question {n}?", "options": [{"id": "yes", "label": "Yes"}], "requested_at": MADE}
    if rng.random() < .5:  # sent before
        card.update(flagged_for_session=rng.random() < .7, flagged_at=SENT, flagged_by=rng.choice([me, OTHER]))
        if not card["flagged_for_session"] and rng.random() < .5:
            card.update(edited_since=SENT, edited_at=LATER, edited_by=author)
    elif rng.random() < .2:
        card.update(edited_at=LATER, edited_by=who())
    for i in range(rng.randrange(4)):
        note = {"author": who(), "text": f"Note {i} on {n}", "ts": rng.choice([FIRST, LATER])}
        if rng.random() < .8:
            note["sent_at"] = rng.choice([None, None, SENT])
            if note["sent_at"] is None and rng.random() < .15:
                note["discarded_at"] = LATER
        card["replies"].append(note)
    if asked and rng.random() < .6:
        d = {"id": f"answer-{n}", "verdict": "comment", "text": f"Answer {n}", "by": rng.choice([me, me, OTHER]), "ts": rng.choice([FIRST, LATER])}
        how = rng.choice(["waits", "waits", "sent", "discarded"])
        if how == "waits":
            d["round_pending"] = True
        elif how == "discarded":
            d.update(discarded=True, discarded_at=LATER)
        card["decision"] = d
    if "finding" in card and rng.random() < .4:
        card["reopened"] = [{"by": rng.choice([me, OTHER]), "ts": LATER, "text": "Still wrong"}]
        if rng.random() < .7:
            card["round_pending"] = True
    if rng.random() < .1:
        card.update(restored_at=LATER, restored_by=who())
    return card


def _put(directory, cards):
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for card in cards:
        store["archived" if card["status"] == "archived" and card["number"] % 2 else "anchors"].setdefault(card["anchor_id"], []).append(card)
    path.write_text(json.dumps(store))


def _post(base, path, body):
    request = urllib.request.Request(base + path, method="POST", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


LISTS = """() => { const d = AnnotateDocs, listed = [...d.docs.flatMap(t => d.items(t)), ...['findings', 'library'].flatMap(t => AA.providers[t]?.pending?.() || [])];
  return [listed.map(i => [i.id, i.answer]), ['plans', 'findings', 'library'].flatMap(t => d.strays(t).map(i => i.id)), document.getElementById('send-count').textContent]; }"""
ROWS = """() => [document.getElementById('sum-send-n').textContent, [...document.querySelectorAll('#sum-list .sum-tab')].flatMap(tab => { const rest = tab.querySelector('.sum-rest-hdr');
  return [...tab.querySelectorAll('.sum-row')].filter(row => !rest || rest.compareDocumentPosition(row) & 2); }).length]"""


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("come", ["before the page opened", "before, and every plan is hidden", "while it is open"])
def test_the_lines_of_no_open_tab_are_what_the_server_takes(tmp_path, monkeypatch, seed, come):
    with rows._computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        rows._shelves(directory)
        hidden = "hidden" in come
        for plan in ("alpha", "beta", "gamma"):
            publish_plan_revision(directory, plan, f"<h1>{plan}</h1><p>Plan.</p>", title=plan.title(), section="hidden" if hidden or plan == "gamma" else "tracking")
        me = _post(base, "api/comments", {"anchor_id": "general:v1", "text": "Mine"})["author"]
        rng = random.Random(seed)
        cards = [_card(rng, n, me) for n in range(250)]
        if come.startswith("before"):
            _put(directory, cards)
        page = computer()
        if not hidden:
            _go(page, "plans", "beta")
        assert page.evaluate("() => AnnotateDocs.planId()") == (None if hidden else "beta")
        if come.startswith("while"):
            _put(directory, cards)
            rows._polls(page)
        _open_send(page, 1440)  # the window reads what the server has now
        page.wait_for_timeout(1500)
        listed, strays, count = page.evaluate(LISTS)
        button, drawn = page.evaluate(ROWS)
        assert button == count == str(drawn) == str(len(listed) + len(strays))
        # A finding answered and reopened has a line for each of the two; no other card has a second one.
        lines, listed = listed, [i for i, _ in listed]
        both = {c["id"] for c in cards if (c.get("decision") or {}).get("round_pending") and c.get("round_pending")}
        assert len(lines) == len({tuple(x) for x in lines}) and {i for i in listed if listed.count(i) > 1} <= both
        held = {"held": rng.sample([c["id"] for c in cards], 60)}  # their save has not arrived: they wait for the next Send
        taken = set(_post(base, "api/rounds/submit", held)["comment_ids"]) | set(_post(base, "api/push-session", held)["comment_ids"])
        assert not taken & set(held["held"])
        listed, strays = ([i for i in some if i not in held["held"]] for some in (listed, strays))
        what = {c["id"]: c for c in cards}

        def tell(ids):
            return f"{len(ids)}: " + "\n".join(json.dumps({k: v for k, v in what.get(i, {"id": i}).items() if k not in ("text", "created_at", "decision_request", "version")}) for i in sorted(ids)[:6])
        assert len(strays) == len(set(strays)) and not set(strays) & set(listed)
        assert not set(strays) - taken, "listed and never taken, " + tell(set(strays) - taken)
        assert not taken - set(strays) - set(listed), "taken and not listed, " + tell(taken - set(strays) - set(listed))
        # agent-annotate-8t7q: an open tab still lists cards that go with the second reviewer's own Send, and a note on a comment
        # of theirs that never went out (once closed, nobody's Send takes that note).
        def theirs(c):
            return _comment_needs_push(c, {OTHER}) or c["author"] == OTHER and not c.get("flagged_for_session")
        odd = {i for i in set(listed) - taken if not theirs(what[i])}
        assert not odd, "listed in an open tab, and neither reviewer's Send takes it, " + tell(odd)
