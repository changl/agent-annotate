"""#40128: History comes in one answer of the server and is drawn as before. A tab with History open goes through a series of changes, and a
page opened fresh is the measure. States are right with every check, or blank when it failed. Lines from elsewhere wait for what he does
himself or for a new version, and then all lists take them together. What comes by itself moves nothing under his pointer.
What the server answers is compared with the old way in tests/test_history_answer.py."""

import json
import random
import re
import sys
from pathlib import Path

import pytest
from test_earlier_pages import before_view_old  # noqa: F401
from test_keep_drafts import _directory, _loaded, _poll, _session
from test_poll_requests import _manual, _record

sys.path.insert(0, str(Path(__file__).parents[1]))
from test_history_answer import Page  # noqa: E402

from agent_annotate.categories import publish_plan_revision, save_findings_sets  # noqa: E402
from agent_annotate.copy_state import save_copy  # noqa: E402

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

NOW = "**/api/history/now*"
VIEWS = ("review", "library", "findings", "plans")
# Everything that stands in the list, in its order: [key, state, top, height]. '?' is a state that is
# blank. The number at the end of a key tells things of one name apart, counted from the bottom.
READ = """() => { const pane = document.getElementById('history-body'), box = pane.getBoundingClientRect(), out = [];
  const hidden = x => getComputedStyle(x).visibility === 'hidden';
  pane.querySelectorAll('.hist-filter, .hist-lbl, .vitem-row, .vact-head, .vact li, .hist-sub, .hist-item, #hist-withdrawn-body p').forEach(el => {
    if (!el.getClientRects().length) return;
    const copy = el.cloneNode(true); copy.querySelectorAll('.vact-chip').forEach(x => x.remove());
    let name = copy.textContent.trim().replace(/\\s+/g, ' '), state = null;
    if (el.matches('.vitem-row')) {
      name = 'row ' + el.querySelector('.vrow-label').textContent.trim() + ' ' + (el.querySelector('.vrow-time')?.textContent || '');
      const dots = el.querySelector('.vrow-dots');
      state = dots && hidden(dots) ? '?' : (el.querySelector('.vrow-dot-hollow') ? 'o' : '') + [...el.querySelectorAll('.vrow-new, .vrow-badge')].map(x => x.textContent.trim()).join(' ');
    } else if (el.matches('.hist-item')) {
      const head = el.querySelector('.hist-head'), edit = head.querySelector('[data-hist-edit]');
      name = head.lastElementChild.textContent + ' ' + el.querySelector('.hist-text').textContent;
      state = edit && hidden(edit) ? '?' : [...head.childNodes].slice(0, -1).map(x => x.textContent).join('');
    } else if (el.matches('.vact-head')) name = (el.closest('.vact-agent') ? 'closed ' : '') + name.split(' · next: ')[0];
    else if (el.matches('.vact li')) { if (el.closest('.vact-agent')) name = 'closed ' + name; const chip = el.querySelector('.vact-chip'); if (chip) state = hidden(chip) ? '?' : chip.textContent.trim() + '|' + chip.className.replace('vact-chip', '').trim(); }
    const r = el.getBoundingClientRect();
    out.push([(el.closest('.hist-cat')?.dataset.cat || (el.matches('p') ? 'withdrawn' : '')) + '|' + (el.closest('.vitem')?.dataset.version || '') + '|' + name, state, r.top, r.height, el]);
  });
  const uses = {};
  [...out].reverse().forEach(x => { const n = uses[x[0]] = (uses[x[0]] || 0) + 1; x[0] += '|' + n; });
  const at = document.activeElement, inside = pane.contains(at) && at !== pane, holder = inside && out.find(x => x[4].contains(at));
  return { things: out.map(x => x.slice(0, 4)), top: box.top, bottom: box.bottom, scroll: pane.scrollTop, note: document.getElementById('hist-note')?.textContent || '',
    focus: !inside ? '' : (holder ? holder[0] : '') + '#' + at.className.replace(/\\b(current|btn-\\w+)\\b/g, '').trim() + at.textContent.trim().slice(0, 30),
    folds: [...pane.querySelectorAll('.vrow-toggle')].map(b => [b.closest('.hist-cat').dataset.cat, b.closest('.vitem').dataset.version, b.getAttribute('aria-expanded')].join('|')) }; }"""


class World(Page):
    letter = "w"
    # what the real page cannot follow here
    HAPPENS = tuple(x for x in Page.HAPPENS if x != "publish_again") + ("edit", "edit", "discard")

    def __init__(self, r):
        self.unsent = []  # his Library edits that no Send took, made on another computer
        super().__init__(r)

    def edit(self):
        self.unsent.append(self.now())

    def discard(self):
        """Another computer discards all that has not gone out."""
        self.unsent = []
        for _, _, c in self.cards:
            if (c.get("decision") or {}).get("round_pending"):
                del c["decision"]


def _put(directory, state, page, base):
    """The made-up page's files over the test page's: its cards beside the others, its versions before the one on screen."""
    store = json.loads(json.dumps(base["store"]))
    for area, anchor, c in page.cards:
        store.setdefault(area, {}).setdefault(anchor, []).append({**c, "number": c["number"] + 500, "anchor_id": anchor, "flagged_for_session": True, "flagged_at": "2027-01-01T00:00:00Z"})
    rounds = json.loads(json.dumps(page.rounds))
    for r in rounds:
        for a in r.get("answers", []):
            a["number"] += 500
        for it in r.get("receipt", []):
            head, dot, rest = it["label"].partition(" · ")
            it["label"] = f"#{int(head[1:]) + 500}{dot}{rest}" if head.startswith("#") else it["label"]
    taken = {e["revision_id"] for r in page.rounds for e in r.get("edits", [])}
    plan = {**base["plan"], "history": page.docs["plan:p"] + base["plan"]["history"]}
    item = {**base["copy"]["blocks"][0], "revisions": base["copy"]["blocks"][0]["revisions"] + [  # the item's edits, one for each that a Send took
        {"id": e["revision_id"], "created_at": r["ts"], "author": {"id": "reviewer@example.com"}, "status": "proposed", "base_revision": "r1",
         "delta": {"ops": [{"insert": f"Words of {e['label']}.\n"}]}} for r in sorted(page.rounds, key=lambda r: r["ts"]) for e in r.get("edits", []) if not e["revision_id"].startswith("u")] + [
        {"id": f"u{n}", "created_at": ts, "author": {"id": "reviewer@example.com"}, "status": "proposed", "base_revision": "r1", "round_pending": f"u{n}" not in taken,
         "delta": {"ops": [{"insert": f"Unsent {ts}.\n"}]}} for n, ts in enumerate(page.unsent)]}
    meta = {**base["meta"], "history": page.docs["review"] + base["meta"]["history"],
            "content_stamps": {**base["meta"].get("content_stamps", {}), **{v: s for (d, v), s in page.stamps.items() if d == "review"}}}
    for path, text in ((directory / "comments.json", json.dumps(store)), (directory / "current.meta.json", json.dumps(meta)),
                       (directory / "plans/p/meta.json", json.dumps(plan)), (directory / "copy.json", json.dumps({**base["copy"], "blocks": [item]})),
                       (directory / "rounds.ndjson", "".join(json.dumps(r) + "\n" for r in rounds)),
                       (state / "deliveries/bus/items-model.json", json.dumps({"offset": 0, "deliveries": {
                           r["id"]: {"id": r["id"], "state": "acknowledged" if r["id"] in page.delivered else "superseded"} for r in page.rounds}}))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_name("new").write_text(text)
        path.with_name("new").replace(path)


MISTAKE = []  # [file, what stands in it, what the open tab gets instead]; a tab opened fresh gets the right one


def _open(page):
    page.history_out = 0  # questions of History without an answer yet
    page.broken = []  # errors of the page's own code
    page.on("pageerror", lambda error: page.broken.append(str(error)))

    def count(by):
        def one(request):
            if "/api/history/now" in request.url:
                page.history_out += by
        return one
    page.on("request", count(1))
    page.on("requestfinished", count(-1))
    page.on("requestfailed", count(-1))
    if MISTAKE:
        def wrong(route):
            answer = route.fetch()
            text, (_, old, new) = answer.text(), MISTAKE
            assert text.count(old) == 1, old
            route.fulfill(response=answer, body=text.replace(old, new))
        page.route(f"**/{MISTAKE[0]}*", wrong)
    _manual(page)


def _history(page):
    page.locator("#tab-history").click()
    page.wait_for_function("() => document.querySelector('#vrail-body-review .vrow') && !document.querySelector('#vrail-body-review.is-blank')")


def _set_up(tmp_path, seed, findings=True, events=14):
    r = random.Random(seed)
    directory = _directory(tmp_path)
    base = {"store": json.loads((directory / "comments.json").read_text()), "meta": json.loads((directory / "current.meta.json").read_text())}
    card = next(c for cards in base["store"]["anchors"].values() for c in cards if c["id"] == "question-11")
    base["store"]["anchors"]["copy:item1"] = [{**card, "id": "library-1", "number": 301, "category": "library", "anchor_id": "copy:item1"}]  # these two, so the page has all its tabs from the start
    if findings:
        base["store"]["anchors"]["s:finding"] = [{**card, "id": "finding-1", "number": 302, "category": "findings", "anchor_id": "s:finding", "finding": {"set": "design", "title": "A finding"},
                                                  "decision": {"verdict": "comment", "text": "Yes.", "by": "reviewer@example.com", "ts": "2026-10-03T10:00:00Z", "delivery_id": "r0"}}]
        save_findings_sets(directory, [{"id": "design", "label": "Design audit"}])
    base["copy"] = save_copy(directory, {"groups": [{"id": "copy", "label": "Copy"}], "blocks": [
        {"id": "item1", "title": "Item 1", "where": "Item 1", "group": "copy", "question_comment_id": "library-1", "current": "r1", "revisions": [
            {"id": "r1", "created_at": "2025-10-01T10:00:00Z", "author": {"id": "agent:copy"}, "status": "draft", "delta": {"ops": [{"insert": "Copy.\n"}]}}]}]})
    publish_plan_revision(directory, "p", "<h1>Plan p</h1><p>Plan.</p>", title="Plan p")
    base["plan"] = json.loads((directory / "plans/p/meta.json").read_text())
    world = World(r)
    for _ in range(events):
        getattr(world, r.choice(world.HAPPENS))()
    _put(directory, tmp_path / "state", world, base)
    return r, directory, base, world


def _look(page, view, every):
    """History of that tab, or of all of them."""
    page.evaluate("v => window.AA.go({ view: v })", view)
    page.locator('body[data-ready="1"]').wait_for(state="attached")
    page.evaluate("() => { if (window.AA.rail.tab !== 'history') document.getElementById('tab-history').click(); if (innerWidth < 1000) window.AnnotateDocs.setMobileSheetOpen(true); }")
    there = page.locator(f'[data-hist-filter="{"all" if every else "tab"}"]')
    if there.get_attribute("aria-pressed") != "true":
        there.click()


def _fresh(page, view, every):
    """What a tab opened now shows; what he opened and closed is the same, it is the same browser."""
    fresh = page.context.new_page()
    fresh.set_default_timeout(15000)
    fresh.goto(page.url.split("#")[0] + "#view=review", wait_until="networkidle")
    _loaded(fresh)
    _look(fresh, view, every)
    fresh.wait_for_load_state("networkidle")
    fresh.wait_for_function(QUIET)
    right = _things(fresh)
    fresh.close()
    return right


QUIET = "() => !document.querySelector('.hist-cat:not([hidden]) .vrail-body.is-blank') && !document.getElementById('history-body').innerText.includes('Loading')"


def _quiet(page):
    page.wait_for_function(QUIET)
    _until(page, lambda: not page.history_out)
    page.wait_for_timeout(50)


class _Held(list):
    """Answers that are made at once and come when the test says so; after `off` the next ones pass."""
    off = False


def _held(page):
    held = _Held()
    page.route(NOW, lambda route: route.continue_() if held.off else held.append((route, route.fetch())))
    return held


def _until(page, test):
    for _ in range(80):
        if test():
            return
        page.wait_for_timeout(50)
    raise AssertionError("it did not come")


def _things(page):
    """[(key, state)] of all that stands in the list."""
    return [(key, state) for key, state, _, _ in page.evaluate(READ)["things"]]


def _top(page, key):
    return next(top for k, _, top, _ in page.evaluate(READ)["things"] if k == key)


def _key(page, words):
    return next(key for key, _ in _things(page) if words in key)


def _wrong(now, right):
    """What stands there and is not so, or misses and may not wait: the lines under a version and withdrawn questions may."""
    waits = lambda key: key.startswith(("withdrawn|", "||")) or bool(key.split("|")[1]) and not key.split("|")[2].startswith("row ")  # noqa: E731
    left, out, names = list(right), [], [key for key, _ in right]
    for key, state in now:
        if (key, state) in left:
            left.remove((key, state))
        elif state == "?" or waits(key) and (state is None or key not in names):
            left = [x for x in left if x[0] != key]
        else:
            out.append((key, state))
    return out + [x for x in left if not waits(x[0])]


def _all_open(page):
    page.evaluate("() => document.querySelectorAll('.vrow-toggle[aria-expanded=false]').forEach(b => b.click())")


def _series(tmp_path, seed, steps=7):
    r, directory, base, world = _set_up(tmp_path, seed)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        view, every = r.choice(("review", "plans")), r.random() < .5  # the entries of Library and Findings are read as before
        _look(page, view, every)
        _quiet(page)
        for step in range(steps):
            what = [r.choice(world.HAPPENS) for _ in range(r.choice([0, 1, 2]))]
            for name in what:
                getattr(world, name)()
            _put(directory, tmp_path / "state", world, base)
            own = lambda rows: [x for x in rows if not x[0].startswith(("library|", "findings|"))]  # noqa: E731
            fails, act = r.random() < .25, r.choice(["", "", "", "chevron", "refresh", "reopen", "tab"])
            say = f"series {seed}, step {step}, {view}{' in all tabs' if every else ''}: {what} {act}{' the read fails' if fails else ''}"
            if fails:
                page.route(NOW, lambda route: route.abort())
                _poll(page)
                assert not [x for x in own(_things(page)) if x[1] not in (None, "?")], say
                expect(page.locator("#hist-note")).to_contain_text("could not be loaded")
                page.unroute(NOW)
            _poll(page)
            _quiet(page)
            right = own(_fresh(page, view, every))
            assert not page.broken and not _wrong(own(_things(page)), right), f"{say}: {page.broken} {_wrong(own(_things(page)), right)}"
            expect(page.locator("#hist-note")).to_have_text("")
            if act == "chevron":
                page.evaluate("() => document.querySelector('#history-body .hist-cat:not([hidden]) .vrow-toggle')?.click()")
            elif act == "refresh":
                page.locator("#aa-fresh").click()
            elif act == "reopen":
                page.locator("#tab-feedback").click()
                page.locator("#tab-history").click()
            elif act == "tab":
                view = {"review": "plans", "plans": "review"}[view]
                _look(page, view, every)
            page.wait_for_timeout(100)
            _quiet(page)
            if act and act != "chevron":
                right = own(_fresh(page, view, every))
                assert own(_things(page)) == right, f"{say}, then: {set(own(_things(page))) ^ set(right)}"


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_an_open_history_reads_as_one_opened_fresh(tmp_path, seed):
    _series(tmp_path, seed)


def _two_halves(world, n):
    """A Send of another computer with a line for the review and one for the plan."""
    world.rounds.insert(0, {"id": f"mix{n}", "send_id": f"mix{n}", "ts": world.now(), "version": "w1", "receipt": [
        {"cat": "review", "label": f"The one half {n}", "answer": "Yes"}, {"cat": "plans", "doc": "plan:p", "label": f"The other half {n}", "answer": "Yes"}]})


ACTS = {
    "Refresh": lambda page: page.locator("#aa-fresh").click(),
    "another tab": lambda page: _look(page, "plans", True),
    "closed and opened": lambda page: page.evaluate("() => { document.getElementById('tab-feedback').click(); document.getElementById('tab-history').click(); }"),
    "a save": lambda page: page.evaluate("() => AnnotateDocs.createComment('s:checks', 'Checks', 'A word more', AnnotateDocs.version('review'))"),
    "a version picked": lambda page: page.locator('#vrail-body-review .vitem[data-version="w2"] .vrow').click(),
}


@pytest.mark.parametrize("act", ACTS)
def test_lines_from_elsewhere_wait_for_him_and_come_together(tmp_path, act):
    """In "All tabs". Neither a check nor a failed one nor a chevron brings a line of a Send that another computer made. What he does brings
    the newest of all of them, in both lists."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    _two_halves(world, 0)
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        halves = lambda n: [f"{half} half {n}" in page.locator("#history-body").text_content() for half in ("one", "other")]  # noqa: E731
        assert halves(0) == [True, True]
        _two_halves(world, 1)
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        _two_halves(world, 2)
        world.card("review", version="w1", status="addressed_by_agent")
        _put(directory, tmp_path / "state", world, base)
        page.route(NOW, lambda route: route.abort())
        _poll(page)
        toggle = page.locator('#vrail-body-review .vitem[data-version="w1"] .vrow-toggle')
        for _ in range(2):
            toggle.click()
        page.unroute(NOW)
        _poll(page)
        _quiet(page)
        assert [halves(n) for n in range(3)] == [[True, True], [False, False], [False, False]]
        seen = []  # after each change while both lists are on screen: which halves stand there
        page.expose_function("changed", lambda text: seen.append([f"{half} half 2" in text for half in ("one", "other")]))
        page.evaluate("""() => new MutationObserver(() => {
            if (['review', 'plans'].every(doc => document.getElementById('vrail-body-' + doc).offsetParent)) window.changed(document.getElementById('history-body').textContent);
          }).observe(document.getElementById('history-body'), { childList: true, subtree: true })""")
        ACTS[act](page)
        _until(page, lambda: halves(2) == [True, True])
        _quiet(page)
        assert halves(1) == [True, True] and all(one == other for one, other in seen), seen


@pytest.mark.parametrize("act", ACTS)
def test_a_line_known_from_an_old_answer_alone_never_comes_while_reads_fail(tmp_path, act):
    """A card is closed elsewhere and its line waits. It is opened again, and the reads fail. Whatever he does then, nothing says that it was closed."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    _two_halves(world, 0)
    card = world.card("review", version="w1", status="open")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        closed = lambda: [key for key, _ in _things(page) if "closed" in key]  # noqa: E731
        before = closed()
        card["status"] = "addressed_by_agent"
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        _quiet(page)
        assert closed() == before  # it waits
        card["status"] = "open"
        _put(directory, tmp_path / "state", world, base)
        page.route(NOW, lambda route: route.abort())
        ACTS[act](page)
        for _ in range(2):
            _poll(page)
            assert closed() == before
        expect(page.locator("#hist-note")).to_contain_text("could not be loaded")
        page.unroute(NOW)
        _poll(page)
        _quiet(page)
        assert closed() == before
        card["status"] = "addressed_by_agent"  # and a true one comes with what he does next
        _put(directory, tmp_path / "state", world, base)
        page.evaluate("() => document.getElementById('aa-fresh').click()")
        _until(page, lambda: len(closed()) > len(before))


def test_a_document_whose_read_failed_takes_its_lines_when_it_can_be_read_again(tmp_path):
    """The plan's file is damaged when he presses Refresh: the review takes its half of a Send, and the plan its own with its next good answer."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        halves = lambda: [f"{half} half 1" in page.locator("#history-body").text_content() for half in ("one", "other")]  # noqa: E731
        _two_halves(world, 1)
        _put(directory, tmp_path / "state", world, base)
        (directory / "plans/p/meta.json").write_text("{")
        page.locator("#aa-fresh").click()
        _until(page, lambda: halves() == [True, False])
        _poll(page)
        assert halves() == [True, False]
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        _until(page, lambda: halves() == [True, True])


def test_twenty_earlier_that_come_late_leave_him_where_he_types(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 6, events=0)
    for _ in range(40):
        world.publish("review")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "library", True)
        _quiet(page)
        page.locator('.hist-cat[data-cat="review"] .hist-more').click()
        rows = page.locator("#vrail-body-review .vrow")
        count = rows.count()
        held = _held(page)
        page.locator("#vrail-body-review .vrail-more").click()
        _until(page, lambda: held)
        editor = page.locator("#sp-editor .ql-editor")
        editor.click()
        page.keyboard.type("First words. ")
        held.off = True
        while held:
            route, answer = held.pop(0)
            route.fulfill(response=answer)
        expect(rows).to_have_count(count + 20)
        page.keyboard.type("Second words. ")
        assert "First words. Second words." in editor.inner_text()
        expect(editor).to_be_focused()


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("what", ["20 earlier", "a new version"])
def test_what_comes_late_does_not_scroll_the_list_back(tmp_path, what, width):
    """Second look: he presses "Show 20 earlier", or has the cursor on a version, and scrolls away before the answer comes. The cursor may move, the list does not."""
    _, directory, base, world = _set_up(tmp_path, 6, events=0)
    for _ in range(40):
        world.publish("review")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        page.set_viewport_size({"width": width, "height": 640})
        _open(page)
        _look(page, "review", False)
        _quiet(page)
        rows, pane = page.locator("#vrail-body-review .vrow"), page.locator("#history-body")
        count, held = rows.count(), _held(page)
        if what == "20 earlier":
            page.locator("#vrail-body-review .vrail-more").click()
        else:
            rows.first.focus()
            world.publish("review")
            _put(directory, tmp_path / "state", world, base)
            _poll(page)
        _until(page, lambda: held)
        pane.evaluate("(p, top) => { p.scrollTop = top ? 0 : p.scrollHeight; }", what == "20 earlier")
        page.wait_for_timeout(100)
        place = pane.evaluate("p => p.scrollTop")
        held.off = True
        while held:
            route, answer = held.pop(0)
            route.fulfill(response=answer)
        if what == "20 earlier":
            expect(rows).to_have_count(count + 20)
            expect(rows.nth(count)).to_be_focused()
        else:
            expect(rows.nth(1)).to_have_attribute("data-version", world.latest("review"))  # under v1, the page's own
            expect(rows.first).to_be_focused()
        page.wait_for_timeout(200)
        assert abs(pane.evaluate("p => p.scrollTop") - place) <= 60  # a row more, held by the browser, but not back to the cursor


@pytest.mark.parametrize("opened", [True, False], ids=["open before", "first opened after"])
@pytest.mark.parametrize("view, every", [("review", False), ("review", True), ("library", False)], ids=["review", "all tabs", "library alone"])
def test_the_words_of_his_send_are_there_while_reads_fail_and_stay_in_their_place(tmp_path, view, every, opened):
    _, directory, base, world = _set_up(tmp_path, 8, events=0)
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        if opened:
            _look(page, view, every)
            _quiet(page)
        card = "library-1" if view == "library" else "question-11"
        page.evaluate("async id => { await AnnotateDocs.decide(id, 'comment', 'Take the green one.'); await AnnotateDocs.reload(); }", card)
        page.route(NOW, lambda route: route.abort())
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        _look(page, view, every)
        own = lambda: [(key, top, height) for key, _, top, height in page.evaluate(READ)["things"] if "|v1|" in key and ("You sent" in key or "Take the green one." in key)]  # noqa: E731
        words = own()
        assert [key.split("|")[2][:8] for key, _, _ in words][:1] == ["You sent"] and "Take the green one." in words[1][0], words
        for _ in range(2):
            _poll(page)
            assert own() == words
        expect(page.locator("#hist-note" if opened else "#vrail-body-review .vrail-empty")).to_have_text("Your Send arrived. History is loading again…")
        assert page.evaluate("""() => { const b = document.querySelector('[data-hist-filter="all"]'), r = b.getBoundingClientRect();
          return b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }"""), "the line that says so catches the click"
        page.unroute(NOW)
        _poll(page)
        _quiet(page)
        now = own()
        assert [key for key, _, _ in now] == [key for key, _, _ in words] and _things(page) == _fresh(page, view, every)
        if opened:
            assert all(abs(a[1] - b[1]) <= 1 and abs(a[2] - b[2]) <= 1 for a, b in zip(now, words)), (words, now)


def _sends(page):
    """The lines "You sent …" of the list, and how often his words stand under them."""
    return page.evaluate("""() => [[...document.querySelectorAll('#vrail-body-review .vact-head')].filter(x => x.textContent.startsWith('You sent')).length,
      [...document.querySelectorAll('#vrail-body-review .vact li')].filter(x => x.textContent.includes('Take the green one.')).length]""")


@pytest.mark.parametrize("what", ["confirmed late", "a new version between", "a reload before it is confirmed", "the same words twice"])
def test_one_send_stands_once_in_history(tmp_path, what):
    """The Send arrives and its reply is lost, so the page asks again. Whether the server's line or his own came first: it stands there once, also while reads fail."""
    _, directory, base, world = _set_up(tmp_path, 8, events=0)
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        lost, asked = [], []

        def submit(route):
            if what == "the same words twice" or lost:
                return route.continue_()
            lost.append(route.fetch())
            route.abort()
        page.route(re.compile("/api/(rounds/submit|push-session)"), submit)
        page.route("**/api/saved*", lambda route: asked.append(route))

        def send():
            page.evaluate("async () => { await AnnotateDocs.createComment('s:checks', 'Checks', 'Take the green one.', AnnotateDocs.version('review')); await AnnotateDocs.reload(); }")
            page.locator("#send-btn").click()
            page.locator("#round-submit-btn").click()
        send()
        if what == "the same words twice":
            page.locator("#round-confirm-backdrop").wait_for(state="hidden")
            _quiet(page)
            page.route(NOW, lambda route: route.abort())
            send()
        else:
            _until(page, lambda: lost and asked)
            if what == "a new version between":  # it brings the server's line of this Send
                path = directory / "current.meta.json"
                meta = json.loads(path.read_text())
                meta["history"].insert(-1, {"version": "w0", "ts": "2026-10-01T10:00:00Z"})
                path.with_name("new").write_text(json.dumps(meta))
                path.with_name("new").replace(path)
                _poll(page)
                _until(page, lambda: _sends(page) == [1, 1])
            if what == "a reload before it is confirmed":
                page.unroute("**/api/saved*")
                page.reload(wait_until="networkidle")
                _loaded(page)
                _look(page, "review", True)
                _quiet(page)
                assert _sends(page) == [1, 1]
            page.route(NOW, lambda route: route.abort())
            page.unroute("**/api/saved*")
            for route in asked if what != "a reload before it is confirmed" else []:
                route.continue_()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden", timeout=20000)
        many = [2, 2] if what == "the same words twice" else [1, 1]
        _until(page, lambda: _sends(page) == many)
        for _ in range(2):
            _poll(page)
            assert _sends(page) == many
        page.unroute(NOW)
        _poll(page)
        _quiet(page)
        assert _sends(page) == many and _things(page) == _fresh(page, "review", True)


@pytest.mark.parametrize("then", ["the next read fails", "he presses Refresh"])
def test_an_old_state_does_not_come_back(tmp_path, then):
    """A version and a resolved card come; the card is changed again and that read fails, or Refresh is still asking. Then he scrolls."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    card = world.card("review", version="w2", status="addressed_by_agent")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _history(page)
        _all_open(page)
        chip = page.locator(f'[data-hist-chip="{card["id"]}"]')
        expect(chip).to_have_text("Addressed")
        page.locator("#history-body").hover()
        card.update(status="resolved_in_version", resolved_in_version="w9")
        world.publish("review")
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        expect(chip).to_have_text("Resolved in w9")
        expect(page.locator('#vrail-body-review .vitem[data-version="w4"]')).to_have_count(1)
        card.update(status="addressed_by_agent")
        _put(directory, tmp_path / "state", world, base)
        if then == "the next read fails":
            page.route(NOW, lambda route: route.abort())
            _poll(page)
        else:
            held = _held(page)
            page.locator("#aa-fresh").click()
            _until(page, lambda: held)
        page.evaluate("() => { const p = document.getElementById('history-body'); p.scrollTop += 5; p.dispatchEvent(new Event('scroll')); }")
        page.wait_for_timeout(300)
        expect(chip.locator(".vact-chip")).to_have_css("visibility", "hidden")
        if then == "the next read fails":
            page.unroute(NOW)
            _poll(page)
        else:
            held.off = True
            while held:
                route, answer = held.pop(0)
                route.fulfill(response=answer)
        expect(chip).to_have_text("Addressed")
        expect(chip.locator(".vact-chip")).to_have_css("visibility", "visible")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("what", ["the first Send elsewhere", "a late first answer", "a Discard elsewhere"])
def test_a_library_entry_stays_under_his_pointer(tmp_path, what, width):
    """He reads the entries of an item. Nothing that comes by itself moves the one under his pointer, whatever comes above it."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    for _ in range(14):
        world.edit()
    send = {"id": "r0", "send_id": "s0", "ts": world.now(), "version": "w3", "edits": [{"block_id": "item1", "label": "Item 1", "revision_id": "u0"}], "answers": [],
            "receipt": [{"cat": "library", "label": "Item 1", "answer": "Edited"}]}
    if what == "a late first answer":
        world.rounds.append(send)
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        page.set_viewport_size({"width": width, "height": 640})
        _open(page)
        held = _held(page) if what == "a late first answer" else None
        _look(page, "library", False)
        entries = page.locator("#hist-library .hist-item")
        expect(entries).to_have_count(14)
        if held is None:
            _quiet(page)
        else:
            _until(page, lambda: held)
            page.evaluate("() => { document.getElementById('history-body').scrollTop = 300; }")
        nth = 1 if held is None else 8
        entries.nth(nth).hover()
        page.wait_for_timeout(50)
        key = [k for k, _ in _things(page) if k.startswith("library||") and "Unsent" in k][nth]
        top = _top(page, key)
        if held is not None:
            held.off = True
            route, answer = held.pop(0)
            route.fulfill(response=answer)
            expect(page.locator("#vrail-body-review .vrow")).to_have_count(1)
        elif what == "the first Send elsewhere":
            world.rounds.append(send)
            _put(directory, tmp_path / "state", world, base)
            _poll(page, 2)
        else:
            world.discard()
            _put(directory, tmp_path / "state", world, base)
            _poll(page)
            expect(entries).to_have_count(0)  # as before: they go at once, also under his pointer
            return
        page.wait_for_timeout(100)
        assert abs(_top(page, key) - top) <= 1
        if what == "the first Send elsewhere":  # its state is right, its line waits
            assert ("Waiting for the agent" in page.locator("#hist-library").inner_text()) and not page.locator("#vrail-body-review").is_visible()
            page.locator("#aa-fresh").evaluate("b => b.click()")  # on the phone the sheet lies over it
            expect(page.locator("#vrail-body-review")).to_contain_text("Item 1")


@pytest.mark.parametrize("act", ["History opened", "All tabs", "Refresh"])
def test_entries_of_other_tabs_come_with_what_he_does(tmp_path, act):
    """He is on Plans. Another computer saves a Library edit and answers a finding. He does something, which reads them; they stand in "All tabs"
    with the next thing he does. No answer draws them by itself."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "plans", True)
        _quiet(page)
        entries, finding = page.locator("#hist-library .hist-item"), page.locator("#hist-findings")
        expect(entries).to_have_count(1)
        world.edit()
        card = next(c for cards in base["store"]["anchors"].values() for c in cards if c["id"] == "finding-1")
        card["decision"].update(text="No, not yet.", ts="2026-10-04T10:00:00Z")
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        with page.expect_response("**/api/copy"):
            if act == "Refresh":
                page.locator("#aa-fresh").click()
            elif act == "History opened":
                ACTS["closed and opened"](page)
            else:
                page.locator('[data-hist-filter="tab"]').click()
                page.locator('[data-hist-filter="all"]').click()
        page.wait_for_timeout(300)
        ACTS["closed and opened"](page)
        expect(entries).to_have_count(2)
        if act == "Refresh":
            expect(finding).to_contain_text("No, not yet.")


def test_a_plan_opens_with_history_open_though_the_library_did_not_load(tmp_path):
    """The Library's script fails once at page start: the page lists the Library and has none. With History open he chooses a plan."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)  # it loads the page itself
        failed = []
        page.route("**/library.js*", lambda route: route.continue_() if failed else (failed.append(1), route.fulfill(status=503, body="")))
        page.reload(wait_until="networkidle")
        _loaded(page)
        page.locator("#tab-history").click()
        _quiet(page)
        assert failed and page.evaluate("() => !!AA.tab('library') && !AA.providers.library")
        page.evaluate("() => { AA.go({ view: 'plans', plan: 'p' }); }")
        page.wait_for_function("() => AA.view === 'plans' && document.getElementById('content-frame').dataset.doc === 'plans'")
        assert not page.broken


def test_all_tabs_after_the_first_opening_has_what_another_computer_saved(tmp_path):
    """He opens History on the Review, where the Library is not shown, and presses "All tabs" when it is there, as in 2.43.16."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        world.edit()
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        _look(page, "review", False)
        _quiet(page)
        page.wait_for_load_state("networkidle")
        page.locator('[data-hist-filter="all"]').click()
        expect(page.locator("#hist-library .hist-item")).to_have_count(2)


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("view, with_", [("plans", "the cursor"), ("review", "the pointer alone")])
@pytest.mark.parametrize("late", ["the Library's read", "History's answer"])
def test_what_lands_late_leaves_his_cursor_and_his_place(tmp_path, late, view, with_, width):
    """After Refresh he goes to a Library entry, with the cursor on "Restore the earlier text" (second look) or only with the pointer (review 49).
    Then the new texts of the Library land, or History's answer after them."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    for _ in range(3):
        world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        page.set_viewport_size({"width": width, "height": 640})
        _open(page)
        _look(page, view, True)
        _quiet(page)
        world.edit()
        _put(directory, tmp_path / "state", world, base)
        held = _held(page)
        if late == "the Library's read":
            held.off = True
            reads = []
            page.route("**/api/copy", lambda route: reads.append((route, route.fetch())))
        else:
            reads = held
        page.locator("#aa-fresh").evaluate("b => b.click()")  # on the phone the sheet lies over it
        _until(page, lambda: reads)
        page.wait_for_timeout(500)
        restore = page.locator("#hist-library [data-restore='" + page.locator("#hist-library [data-restore]").nth(1).get_attribute("data-restore") + "']")  # this very entry
        restore.scroll_into_view_if_needed()
        restore.focus() if with_ == "the cursor" else restore.hover()
        place = restore.bounding_box()
        held.off = True
        page.unroute("**/api/copy")
        while reads:
            route, answer = reads.pop(0)
            route.fulfill(response=answer)
        page.wait_for_timeout(400)
        for _ in range(2):
            if with_ == "the cursor":
                expect(restore).to_be_focused()
            assert abs(restore.bounding_box()["y"] - place["y"]) <= 1
            _poll(page)
            _quiet(page)
        expect(page.locator("#hist-library .hist-item")).to_have_count(3)
        ACTS["closed and opened"](page)
        expect(page.locator("#hist-library .hist-item")).to_have_count(4)


def test_whether_an_edit_went_out_is_put_right_in_place(tmp_path):
    """Another computer sends his Library edit. In "All tabs" on the Review the entry says so with the next check, and nothing is drawn for it."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        entry = page.locator("#hist-library .hist-item")
        expect(entry).to_contain_text("edited · not sent yet")
        entry.evaluate("e => { e.dataset.same = '1'; }")
        world.rounds.append({"id": "r0", "send_id": "s0", "ts": world.now(), "version": "w3", "answers": [], "edits": [{"block_id": "item1", "label": "Item 1", "revision_id": "u0"}],
                             "receipt": [{"cat": "library", "label": "Item 1", "answer": "Edited"}]})
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        expect(entry).to_contain_text("edited · Waiting for the agent")
        expect(entry).to_have_attribute("data-same", "1")


def test_a_new_version_elsewhere_leaves_his_cursor_and_the_entries_alone(tmp_path):
    """In "All tabs" his cursor is on "Restore the earlier text" of a Library entry, and another computer publishes a version."""
    _, directory, base, world = _set_up(tmp_path, 10, events=0)
    world.edit()
    world.edit()
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        restore = page.locator("#hist-library [data-restore]").first
        restore.focus()
        rows = page.locator("#vrail-body-review .vrow")
        count = rows.count()
        world.publish("review")
        _put(directory, tmp_path / "state", world, base)
        _poll(page)
        expect(rows).to_have_count(count + 1)
        expect(restore).to_be_focused()


def test_an_open_history_asks_for_no_whole_list(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 3)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        seen = _record(page)
        for view, every in (("review", False), ("library", False), ("plans", True)):
            _look(page, view, every)
            _quiet(page)
            for name in ("publish", "send", "close"):
                getattr(world, name)()
            _put(directory, tmp_path / "state", world, base)
            _poll(page)
            page.locator("#aa-fresh").click()
            _quiet(page)
        asked = [path + "?" + query for _, path, query in seen]
        assert any("/api/history/now" in x for x in asked)
        assert not [x for x in asked if x in ("/current.meta.json?", "/api/history?") or "view=poll" in x or "view=changed" in x], asked


def test_his_own_send_is_in_the_list_with_its_answer(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 8, events=0)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _look(page, "review", True)
        _quiet(page)
        page.locator("#tab-feedback").click()
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_timeout(800)
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        page.locator("#tab-history").click()
        _quiet(page)
        assert any("|v1|You sent" in key for key, _ in _things(page)) and _things(page) == _fresh(page, "review", True)


def test_a_slow_history_holds_up_neither_a_save_nor_a_send(tmp_path):
    """The answer of History is on its way the whole time. When it is there, his Send is in it."""
    _, directory, base, world = _set_up(tmp_path, 8, findings=False, events=0)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        held = _held(page)
        page.locator("#tab-history").click()
        _until(page, lambda: held)
        page.locator("#tab-feedback").click()
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_function("() => { const d = AnnotateDocs.findComment('question-11').decision; return d && d.round_pending && !d.pending; }", timeout=2000)
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden", timeout=5000)
        expect(page.locator("#send-count")).to_have_text("0")
        page.locator("#tab-history").click()
        held.off = True
        while held:
            route, answer = held.pop(0)
            route.fulfill(response=answer)
        _quiet(page)
        assert any("|v1|You sent" in key for key, _ in _things(page)) and _things(page) == _fresh(page, "review", False)


def test_twenty_earlier_that_fail_keep_the_list_and_offer_a_retry(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 6)
    for _ in range(40):
        world.publish("review")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _history(page)
        rows, more = page.locator("#vrail-body-review .vrow"), page.locator("#vrail-body-review .vrail-more")
        expect(rows).to_have_count(20)
        page.route(NOW, lambda route: route.abort())
        more.click()
        expect(more).to_have_text("Could not be loaded. Try again")
        expect(rows).to_have_count(20)
        page.unroute(NOW)
        more.click()
        expect(rows).to_have_count(40)
        expect(rows.nth(20)).to_be_focused()
        expect(page.locator("#hist-note")).to_have_text("")


@pytest.mark.parametrize("to", ["version", "card"])
@pytest.mark.parametrize("already_open", [False, True], ids=["new page", "History open"])
def test_a_link_to_an_old_version_or_card_reaches_it_in_the_list(tmp_path, already_open, to):
    """w3 is far below the twenty listed ones: the list reaches down to it, and it is open with its lines."""
    _, directory, base, world = _set_up(tmp_path, 11)
    card = world.card("review", version="w3", status="addressed_by_agent")
    for _ in range(40):
        world.publish("review")
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, address, _):
        _open(page)
        link = "#view=review&" + ("v=w3" if to == "version" else "c=" + card["id"])
        rows, item = page.locator("#vrail-body-review .vitem"), page.locator('#vrail-body-review .vitem[data-version="w3"]')
        if already_open:
            _history(page)
            expect(rows).to_have_count(20)
            expect(item).to_have_count(0)
            page.evaluate("hash => { location.hash = hash; }", link)
        else:
            page = page.context.new_page()
            page.set_default_timeout(8000)
            page.goto(address + link, wait_until="networkidle")
            rows, item = page.locator("#vrail-body-review .vitem"), page.locator('#vrail-body-review .vitem[data-version="w3"]')
            page.locator("#tab-history").click()
        page.locator("#tab-history").click()
        expect(item.locator(".vrow")).to_have_attribute("aria-current", "page")
        expect(item.locator(".vact")).to_contain_text(f"#{card['number'] + 500}")
        assert rows.last.get_attribute("data-version") == "w3" and page.locator("#vrail-body-review .vrail-more").count() == 1


def test_an_answer_from_before_his_refresh_is_not_shown(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 7)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _history(page)
        world.card("review", version="v1", status="open", author="agent:x", decision_request={"prompt": "One more?"})
        held = _held(page)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        _until(page, lambda: held)
        _put(directory, tmp_path / "state", world, base)
        page.locator("#aa-fresh").click()
        expect(page.locator("#vrail-body-review")).to_have_class("vrail-body is-blank")
        old, answer = held.pop(0)
        old.fulfill(response=answer)
        _until(page, lambda: held)
        expect(page.locator("#vrail-body-review")).to_have_class("vrail-body is-blank")  # still: that one was asked before
        held.off = True
        new, answer = held.pop(0)
        new.fulfill(response=answer)
        expect(page.locator("#vrail-body-review")).to_have_class("vrail-body")
        expect(page.locator('#vrail-body-review .vitem[data-version="v1"] .vrow-badge')).to_have_count(1)
        _loaded(page)


def test_a_tab_that_came_is_in_all_tabs_after_refresh(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 12, findings=False)
    world.cards = [row for row in world.cards if world.category(row[2]) != "findings"]
    _put(directory, tmp_path / "state", world, base)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _history(page)
        page.locator('[data-hist-filter="all"]').click()
        _quiet(page)
        world.withdraw(world.card("findings", decision_request={"prompt": "Is it fixed?"}))
        world.card("findings")
        _put(directory, tmp_path / "state", world, base)
        page.locator("#aa-fresh").click()
        expect(page.locator("#hist-withdrawn-body")).to_contain_text("Is it fixed?")
        _quiet(page)
        assert _things(page) == _fresh(page, "review", True)


def test_after_his_send_he_sees_that_it_arrived_whatever_history_does(tmp_path):
    """The Send succeeds and History cannot be read three times: the line beside Send has its number, and History's line is no failed Send."""
    _, directory, base, world = _set_up(tmp_path, 8, findings=False)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        _history(page)
        page.locator("#tab-feedback").click()
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_timeout(800)
        page.route("**/api/history**", lambda route: route.abort())
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        page.locator("#tab-history").click()
        beside, note = page.locator("#send-note"), page.locator("#hist-note")
        for _ in range(3):
            _poll(page)
            expect(beside).to_have_text(re.compile(r"\(1\)"))
            expect(note).to_have_text("Your Send arrived. History is loading again…")
        page.unroute("**/api/history**")
        _poll(page)
        expect(note).to_have_text("")
        page.route(NOW, lambda route: route.abort())  # a later failure is not about the Send
        _poll(page)
        expect(note).to_have_text("The current state could not be loaded. Trying again…")


def test_history_opened_for_the_first_time_after_a_send_that_it_cannot_show_yet(tmp_path):
    _, directory, base, world = _set_up(tmp_path, 8)
    with _session(tmp_path, directory) as (page, _, _):
        _open(page)
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_timeout(800)
        page.route(NOW, lambda route: route.abort())
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        page.locator("#tab-history").click()
        expect(page.locator("#vrail-body-review .vrail-empty")).to_have_text("Your Send arrived. History is loading again…")
        page.unroute(NOW)
        _poll(page)
        _quiet(page)
        page.route(NOW, lambda route: route.abort())
        _poll(page)
        expect(page.locator("#hist-note")).to_have_text("The current state could not be loaded. Trying again…")


@pytest.mark.parametrize("opened", [True, False], ids=["open before", "first opened after"])
def test_after_a_roll_back_history_says_why_and_offers_a_reload(tmp_path, monkeypatch, before_view_old, opened):  # noqa: F811
    _, directory, base, world = _set_up(tmp_path, 9)
    with _session(tmp_path, directory) as (page, address, restart):
        _open(page)
        box = page.locator('#comment-list [data-reply-for="reply-card"]')
        box.fill("Typed before the reload")
        if opened:
            _history(page)
        monkeypatch.setenv("PYTHONPATH", before_view_old)
        restart()
        assert page.request.post(address + "api/history/now", data={}).status == 404  # it is the older server
        if not opened:
            page.locator("#tab-history").click()
        _poll(page, 2)
        where = page.locator("#hist-note" if opened else "#vrail-body-review")
        expect(where).to_contain_text("The page was changed on the server. Reload it to see its History; what you typed is kept.")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 1440, "height": 960})
        where.locator("[data-reload-page]").click()
        page.wait_for_function("() => !document.querySelector('[data-reload-page]') && document.querySelector('#comment-list [data-reply-for=\"reply-card\"]')")
        expect(box).to_have_value("Typed before the reload")
        page.locator("#tab-history").click()
        expect(page.locator("#vrail-body-review .vrow").first).to_be_visible()


def _waits(act):
    return lambda tmp_path: test_lines_from_elsewhere_wait_for_him_and_come_together(tmp_path, act)


def _stale(act):
    return lambda tmp_path: test_a_line_known_from_an_old_answer_alone_never_comes_while_reads_fail(tmp_path, act)


def _own(tmp_path):
    test_the_words_of_his_send_are_there_while_reads_fail_and_stay_in_their_place(tmp_path, "review", True, True)


def _entry(what):
    return lambda tmp_path: test_a_library_entry_stays_under_his_pointer(tmp_path, what, 1440)


def _entries(act):
    return lambda tmp_path: test_entries_of_other_tabs_come_with_what_he_does(tmp_path, act)


def _back(what):
    return lambda tmp_path: test_what_comes_late_does_not_scroll_the_list_back(tmp_path, what, 390)


def _late(what):
    return lambda tmp_path: test_what_lands_late_leaves_his_cursor_and_his_place(tmp_path, what, "review", "the pointer alone", 1440)


# Each deliberate mistake must be found.
@pytest.mark.parametrize("file, old, new, test", [
    ("shell.js", "h.shown = { ...now(h), gone: h.gone, no };", "if (!was || !parts.has('x') && (parts.add('x'), true)) h.shown = { ...now(h), gone: h.gone, no };", _waits("a save")),
    ("shell.js", "no } = h.shown || {", "no } = h.answer ? { ...h.answer, lines: h.lines, no: h.shown?.no || 0 } : {", _stale("Refresh")),
    ("shell.js", "no >= histAct && h.shown.no < histAct", "no === histAct", test_a_document_whose_read_failed_takes_its_lines_when_it_can_be_read_again),
    ("shell.js", "if (follows) rows[h.focusAt]", "rows[h.focusAt]", test_twenty_earlier_that_come_late_leave_him_where_he_types),
    ("shell.js", "rows[h.focusAt].focus({ preventScroll: true })", "rows[h.focusAt].focus()", _back("20 earlier")),
    ("shell.js", "(toggle || restore).focus({ preventScroll: true })", "(toggle || restore).focus()", _back("a new version")),
    ("shell.js", "if (sent) OWN_SENDS.push(", "if (sent) [].push(", _own),
    ("shell.js", "OWN_SENDS.filter(s => s.no > no && !(s.id && there.has(s.id)))", "OWN_SENDS", _own),
    ("shell.css", "overflow:visible;pointer-events:none}", "overflow:visible}", _own),
    ("shell.js", "    forget(save);\n    historyActed();\n", "    forget(save);\n", _waits("a save")),
    ("shell.js", "return [h.alone ? '' : rows, rows +", "return [rows, rows +", _entry("the first Send elsewhere")),
    ("library.js", "AA.rail.renderHistory(['library'])", "AA.rail.renderHistory()", _entry("the first Send elsewhere")),
    ("library.js", "renderList(); renderRail(); }\n    if (shown) syncEditor();", "renderList(); renderRail(); } else AA.rail.renderHistory(['library']);\n    if (shown) syncEditor();", _late("the Library's read")),
    ("shell.js", "if (parts.size) drawHistory([...parts]);", "drawHistory([...parts, 'library', 'findings']);", _late("History's answer")),
    ("shell.js", " && !(s.id && there.has(s.id))", "", lambda tmp_path: test_one_send_stands_once_in_history(tmp_path, "a new version between")),
    ("shell.js", "pending && !(id in histEdits)", "pending", test_whether_an_edit_went_out_is_put_right_in_place),
    ("app.js", "if (!parts && AA.tab('library')) AA.providers.library?.check();", "", _entries("History opened")),
    ("shell.css", ".vrow-dots,.vrow-end{display:contents}", ".vrow-dots,.vrow-end{display:contents}#history-body{overflow-anchor:none}", _entry("a late first answer")),
    ("shell.js", "h.failed = h.blank = !ok;", "h.failed = !ok; h.blank = false;", lambda tmp_path: test_an_old_state_does_not_come_back(tmp_path, "the next read fails")),
    ("shell.js", "if (no < histFrom || ", "if (", test_an_answer_from_before_his_refresh_is_not_shown),
    ("shell.js", "    if (chip) put(el, chip);\n", "", lambda tmp_path: test_an_old_state_does_not_come_back(tmp_path, "the next read fails")),
    ("shell.js", "encodeURIComponent(PLAN_ID) : VERSIONS_SHORT;", "encodeURIComponent(PLAN_ID) : './current.meta.json';", test_an_open_history_asks_for_no_whole_list),
    ("shell.js", "if (last && !failed.length) histSent = true;", "", test_after_his_send_he_sees_that_it_arrived_whatever_history_does),
    ("shell.js", "more.textContent = 'Could not be loaded. Try again';", ";", test_twenty_earlier_that_fail_keep_the_list_and_offer_a_retry),
], ids=["one list alone takes its lines", "an old answer is drawn", "a failed document is forgotten", "the cursor is taken away", "earlier versions scroll the list", "a new version scrolls the list", "his Send is not there at once", "his Send stands there twice", "the line catches the click", "a save is no act of his", "a Send elsewhere draws at once", "the Library draws every list", "the Library's late read draws", "a late answer draws the entries", "one Send stands twice", "an edit is never said to be sent", "History opened with old entries", "no scroll anchoring", "old states after a failed read",
        "an answer from before Refresh", "states never change", "the whole version list", "the Send is not named", "no retry"])
def test_a_wrong_page_is_found(tmp_path, monkeypatch, file, old, new, test):
    monkeypatch.setattr(sys.modules[__name__], "MISTAKE", [file, old, new])
    with pytest.raises((AssertionError, playwright.TimeoutError)) as found:
        test(tmp_path)
    assert str(found.value) != old  # the mistake was put in
