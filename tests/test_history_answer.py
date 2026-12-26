"""#40128: History from one answer (history_answer.py) against History as 2.43.12 puts it together from the whole list, every
Send, the version list and the receipts. A tab that asks with the marks of what it has goes through a random series of changes;
after each it must read as a tab opened fresh with the old way. The deliberate mistakes below show that a wrong tab is found."""

import copy
import http.client
import json
import random
import re
import threading

import pytest

from agent_annotate import delivery, sync_server
from agent_annotate import history_answer as new
from agent_annotate.categories import comment_category

READER, TABS = "reviewer@example.test", ("review", "library", "findings", "plans")


# ── A made-up page and what can happen on it ──────────────────────────────

class Page:
    letter = "v"  # how its versions are called

    def __init__(self, r):
        self.r, self.hour, self.cards, self.rounds, self.delivered, self.next = r, 0, [], [], set(), 1
        self.docs = {"review": [], "plan:p": []}
        self.stamps = {}
        for doc in ("review", "review", "plan:p", "review"):
            self.publish(doc)

    def now(self):
        self.hour += 1
        return f"2026-{1 + self.hour // 672:02}-{1 + self.hour // 24 % 28:02}T{self.hour % 24:02}:00:00Z"

    def latest(self, doc):
        return self.docs[doc][-1]["version"]

    def publish(self, doc=None):
        doc = doc or self.r.choice(["review", "review", "plan:p"])
        version = f"{self.letter}{len(self.docs[doc]) + 1}"
        self.docs[doc].append({"version": version, "ts": self.now(), "label": self.r.choice(["Round", f"The {version} label", None])})
        self.stamps[doc, version] = {"whole": f"w{self.hour}"}

    def publish_again(self):  # its time changes in place
        doc = self.r.choice(["review", "plan:p"])
        self.r.choice(self.docs[doc])["ts"] = self.now()

    def stamp_only(self):
        self.stamps["review", self.r.choice(self.docs["review"])["version"]] = {"whole": f"w{self.now()}"}

    def card(self, category=None, **more):
        category = category or self.r.choice(TABS)
        doc = "plan:p" if category == "plans" else None
        n, self.next = self.next, self.next + 1
        c = {"id": f"c{n}", "status": "open", "author": "agent:x", "version": self.latest(doc or "review"), "created_at": self.now(), "replies": [],
             "text": f"\n Card {n} \nmore", "number": n, **({"doc": doc} if doc else {})}
        anchor = "copy:x" if category == "library" else f"s:{n}"
        if category not in ("review", "library"):
            c["category"] = category
        if self.r.random() < .8:
            c["decision_request"] = {"prompt": self.r.choice([f"Q{n}: Which {n}?", f"Which {n}?", f"Q99 which {n}?"])}
        else:
            c["author"] = READER
        self.cards.append(["anchors", anchor, {**c, **more}])
        return self.cards[-1][2]

    def some(self, test=lambda c: True):
        found = [row for row in self.cards if test(row[2])]
        return self.r.choice(found) if found else [None, None, self.card()]

    def answer(self):
        c = self.some(lambda c: c.get("decision_request") and not c.get("withdrawn") and c["status"] == "open")[2]
        verdict = self.r.choice(["accept", "comment", "select"])
        c["decision"] = {"verdict": verdict, "by": self.r.choice([READER, READER, "other@example.test"]), "ts": self.now(), "round_pending": True,
                         "text": {"accept": "", "comment": f"Words {self.hour}\nand more", "select": f"Selected: B{self.hour}"}[verdict]}

    def send(self, receipt=None):
        """The waiting answers, a Library edit now and then, a note now and then. With its lines kept, or as an old Send without them."""
        going = [c for _, _, c in self.cards if (c.get("decision") or {}).get("round_pending")]
        when, key = self.now(), f"r{len(self.rounds)}"
        edits = [{"block_id": "b", "label": f"Block {self.hour}", "revision_id": f"e{self.hour}"}] if self.r.random() < .5 or not going else []
        round_ = {"id": key, "ts": when, "send_id": f"s{key}", "edits": edits, "answers": []}
        for c in going:
            c["decision"].update(round_pending=False, delivery_id=key)
            said = {"comment_id": c["id"], "number": c["number"], "verdict": c["decision"]["verdict"], "text": c["decision"]["text"]}
            if self.r.random() < .7:
                said["category"] = self.category(c)
            if self.r.random() < .5:
                said["prompt"] = "As it was asked?"
            round_["answers"].append(said)
        if self.r.random() < .3:
            round_["note"] = "A word on all of it"
        if self.r.random() < .8:
            round_["version"] = self.r.choice([v["version"] for v in self.docs["review"]] + ["v99"])
        if self.r.random() < .5 if receipt is None else receipt:
            round_["receipt"] = [{"cat": self.category(c), "label": f"#{c['number']} · Which?", "answer": "Yes", **({"doc": c["doc"]} if c.get("doc") and self.r.random() < .8 else {})}
                                 for c in going] + [{"cat": "library", "label": e["label"], "answer": "Edited"} for e in edits]
        self.rounds.insert(0, round_)
        if self.r.random() < .4:  # the push of the same Send, with a line of its own
            self.rounds.insert(0, {"id": key + "p", "ts": when, "send_id": f"s{key}", "kind": "push", "receipt": [{"cat": "review", "label": f"#{self.r.randint(1, 9)} · A comment", "answer": ""}]})
        return round_

    def category(self, c):
        return next(comment_category({"anchor_id": anchor, **x}) for _, anchor, x in self.cards if x is c)

    def receipt(self):  # comes without a card write
        waiting = [r["id"] for r in self.rounds if r["id"] not in self.delivered]
        if waiting:
            self.delivered.add(self.r.choice(waiting))

    def close(self):
        row = self.some(lambda c: c["status"] == "open")
        row[2].update(self.r.choice([{"status": "resolved_in_version", "resolved_in_version": self.latest("review")}, {"status": "addressed_by_agent"},
                                     {"status": "archived"}, {"status": "user_confirmed"}, {"status": "resolved_in_version"}]))
        if row[2]["status"] == "archived" or self.r.random() < .2:
            row[0] = "archived"

    def reopen(self):
        self.some(lambda c: c["status"] != "open")[2]["status"] = "open"

    def reply(self):
        self.some()[2]["replies"].append(self.r.choice([{"author": "agent:x", "text": "Done?"}, {"author": READER, "text": "Yes"},
                                                        {"author": READER, "text": "No", "discarded_at": "x"}, {}]))

    def withdraw(self, c=None):
        c = c or self.some(lambda c: c.get("decision_request"))[2]
        c["withdrawn"] = {"reason": f"Old {self.hour}", "decision_request": c.pop("decision_request", {"prompt": "Gone?"})}

    def renumber(self):  # another card had its number
        a, b = self.some()[2], self.some()[2]
        a["number"], b["number"] = b["number"], a["number"]

    def reworded(self):
        self.some()[2].update(text=f"New words {self.now()}")

    HAPPENS = ("card", "card", "answer", "answer", "send", "send", "receipt", "receipt", "close", "close", "reopen", "reply", "withdraw", "renumber",
               "reworded", "publish", "publish_again", "stamp_only")

    def listed(self):  # the archived ones stand last
        return sorted(self.cards, key=lambda row: row[0])

    def snapshot(self, doc):
        return new.snapshot(doc=doc, versions=self.docs[doc], stamps={v: s for (d, v), s in self.stamps.items() if d == doc}, cards=self.listed(),
                            numbers={c["id"]: c["number"] for _, _, c in self.cards}, rounds=self.rounds, delivered={r["id"]: r["id"] in self.delivered for r in self.rounds}, reader={READER})


# ── History as 2.43.12 shows it: every piece read whole, one function per function of its shell.js ────

def as_before(page, view):
    doc, tabs, viewed = view["doc"], view["tabs"], view["viewed"]
    mine = "review" if doc == "review" else "plans"
    every = [{"anchor_id": anchor, "area": area, **c} for area, anchor, c in page.listed()]
    numbers, find = {c["id"]: c["number"] for c in every}, {c["id"]: c for c in every}
    by_number = {n: i for i, n in numbers.items()}
    category = lambda c: c.get("category") or ("library" if c["anchor_id"].startswith("copy:") else "review")  # noqa: E731
    unsent = lambda c: bool(c.get("decision") and c["decision"].get("round_pending") and c["decision"]["by"] == READER and c["status"] != "archived")  # noqa: E731
    in_doc = [{**c, **({"decision_request": c["withdrawn"]["decision_request"]} if c.get("withdrawn") else {})} for c in every
              if category(c) == mine and (mine == "review" or c.get("doc") == doc) and (not c.get("withdrawn") or unsent(c))]
    line = lambda text: next((x.strip() for x in (text or "").split("\n") if x.strip()), "")  # noqa: E731

    def answered(c):
        d = c.get("decision")
        return d if d and d["verdict"] and not d.get("discarded_at") else None

    def unresolved(c):
        return "decision_request" in c and not c.get("withdrawn") and not answered(c) and c["status"] not in ("archived", "resolved_in_version", "addressed_by_agent")

    def classify(c):
        if unresolved(c):
            return "review"
        if c["status"] == "open":
            said = [r for r in c["replies"] if r and "discarded_at" not in r]
            return "review" if said and said[-1]["author"].startswith("agent:") else "waiting"
        return "done"

    def round_pending(c):
        return bool(c.get("decision") and c["decision"].get("round_pending") and c["decision"]["by"] == READER and c["status"] != "archived")

    def chip(c):
        kind = classify(c)
        word = {"review": "Needs my review", "waiting": "Waiting on agent"}.get(kind) or {"archived": "Archived", "addressed_by_agent": "Addressed",
            "resolved_in_version": "Resolved in " + (c.get("resolved_in_version") or "later version")}.get(c["status"], "Done")
        if c["status"] == "archived":
            state = ""
        elif round_pending(c):
            state = "pending"
        elif kind == "review":
            state = "needs"
        elif c["status"] in ("addressed_by_agent", "resolved_in_version", "user_confirmed"):
            state = "done"
        else:
            sent = (answered(c) or {}).get("delivery_id")
            state = "working" if sent and sent in page.delivered else ""
        return f" [{word}|{state}]"

    def prompt(c_id, text):
        m = re.match(r"\s*(?:Q|#)\s*(\d+)[\s:.\-—–]*", text, re.I)
        return text[m.end():] if m and int(m[1]) == numbers.get(c_id) else text

    def round_line(a):
        c = find.get(a["comment_id"])
        asked = prompt(a["comment_id"], a["prompt"]) if a.get("prompt") else (prompt(c["id"], c.get("decision_request", {}).get("prompt", "")) or line(c.get("text"))) if c else ""
        said = a["text"][len("Selected: "):] if a["verdict"] == "select" else a["text"] or {"accept": "Accepted"}[a["verdict"]]
        return f"#{numbers.get(a['comment_id']) or a['number']} · {asked}" + (f" → {line(said)}" if line(said) != asked else "")

    groups = {}
    for r in page.rounds:
        groups.setdefault(r["send_id"], []).append(r)
    versions = {v["version"]: v for v in page.docs[doc]}
    order = sorted(page.docs[doc], key=lambda v: v["ts"])
    sent = {}
    for group in groups.values():
        kept = [r for r in group if r.get("receipt")]
        if kept:
            items = [(it["cat"], it.get("doc"), it["label"] + (f" → {it['answer']}" if it["answer"] else "")) for r in sorted(kept, key=lambda r: r["ts"]) for it in r["receipt"]]
            items.sort(key=lambda it: TABS.index(it[0]))
            count = None
        else:
            r = next(r for r in group if r.get("kind") != "push")
            items = [(a.get("category") or (category(find[a["comment_id"]]) if a["comment_id"] in find else "review"), find.get(a["comment_id"], {}).get("doc"), round_line(a)) for a in r["answers"]]
            items += [("library", None, e["label"] + " → Edited") for e in r["edits"]] + ([("review", None, "General feedback → " + r["note"])] if r.get("note") else [])
            count = len(r["answers"]) + len(r["edits"])
        items = [it for it in items if it[0] in tabs and ((it[0] == mine and (mine == "review" or it[1] in (None, doc))) or (mine == "review" and it[0] in ("library", "findings")))]
        ts, named = min(r["ts"] for r in group), next((r["version"] for r in group if r.get("version")), None)
        if items:
            at = named if mine == "review" and named in versions else ([v for v in order if v["ts"] <= ts] or order[:1])[-1]["version"]
            sent.setdefault(at, []).insert(0, (ts, count or len(items) if count is None else count, items))

    alone = mine not in tabs
    listed = [v for v in reversed(page.docs[doc]) if not alone or v["version"] in sent]
    limit = max(view["rows"], next((i for i, v in enumerate(listed, 1) if v["version"] == viewed), 0))
    drawn = []
    for v in listed[:limit]:
        name = v["version"]
        sends, done = sent.get(name, []), [] if alone else [c for c in in_doc if c["version"] == name and c["status"] in ("resolved_in_version", "addressed_by_agent")]
        counted = [classify(c) for c in in_doc if c["area"] == "anchors" and (viewed if unresolved(c) or round_pending(c) or classify(c) == "review" else c["version"]) == name]
        needs, waits = counted.count("review"), counted.count("waiting")
        row = [name, v["ts"], v["label"] if v["label"] and [x["label"] for x in listed].count(v["label"]) == 1 else None, page.stamps[doc, name]["whole"],
               needs, waits > 0 and not needs, bool(sends or done)]
        if sends or done:
            since = max([v["ts"], *(s[0] for s in sends)])
            after = next((f" · next: {x['version']}" for x in order if x["ts"] > since and x["version"] != name), "")
            shown = set()
            for i, (ts, count, items) in enumerate(sends):
                row.append(f"You sent {count} · {ts}{after if i == len(sends) - 1 else ''}")
                for cat, _, text in items:
                    m = re.match(r"#(\d+) · ", text)
                    c = find.get(by_number.get(int(m[1]))) if m else None
                    shown.add(c and c["id"])
                    row.append(f"({cat}) {text}" + (chip(c) if c else ""))
            rest = [f"#{numbers[c['id']]} · {prompt(c['id'], c.get('decision_request', {}).get('prompt', '')) or line(c.get('text'))}{chip(c)}" for c in done if c["id"] not in shown]
            if rest:
                row += ["Also closed by the agent" if sends else "Closed by the agent" + after, *rest]
        drawn.append(row)
    gone = sorted((c for c in every if c.get("withdrawn") and category(c) in tabs), key=lambda c: c["created_at"], reverse=True)
    edits = {}
    for r in page.rounds:
        for e in r.get("edits", []):
            edits.setdefault(e["revision_id"], r["id"] in page.delivered)
    return {"rows": drawn, "more": len(listed) > limit, "edits": edits,
            "withdrawn": [(numbers[c["id"]], c["withdrawn"]["decision_request"]["prompt"], c["version"], c["withdrawn"]["reason"]) for c in gone]}


# ── A tab with History open, as the page keeps to the new answer ──────────

class Tab:
    def __init__(self, view):
        self.view, self.answer, self.lines, self.withdrawn = view, {}, {}, {}

    def question(self):
        view = self.view
        return {
            "tabs": view["tabs"], "viewed": view["viewed"], "rows": view["rows"], "mark": self.answer.get("mark"),
            "have": {v: x["mark"] for v, x in self.lines.items()}, "withdrawn": self.withdrawn.get("mark")}

    def hear(self, page, question):
        return new.history_answer(page.snapshot(self.view["doc"]), question)

    def ask(self, page):
        got = copy.deepcopy(self.hear(page, self.question()))
        self.sent = got
        if not got.get("same"):
            self.take(got)
        return self.read()

    def take(self, got):
        self.lines = {v: x if "sends" in x else self.lines[v] for v, x in got["lines"].items()}
        self.withdrawn = got["withdrawn"] if "items" in got["withdrawn"] else self.withdrawn
        self.answer = got

    def read(self):
        drawn = []
        for version, ts, label, once, stamp, needs, waits, active in self.answer["rows"]:
            row = [version, ts, label if label and once else None, stamp, needs, waits > 0 and not needs, active]
            if active:
                x = self.lines[version]
                after = f" · next: {x['next']}" if x["next"] else ""
                for i, send in enumerate(x["sends"]):
                    row.append(f"You sent {send['n']} · {send['ts']}{after if i == len(x['sends']) - 1 else ''}")
                    row += [f"({tab}) {text}" + (self.chip(chip[1:]) if chip else "") for tab, text, *chip in send["items"]]
                if x["closed"]:
                    row += ["Also closed by the agent" if x["sends"] else "Closed by the agent" + after, *(text + self.chip(chip) for _, text, *chip in x["closed"])]
            drawn.append(row)
        return {"rows": drawn, "more": self.answer["more"] > 0, "edits": self.answer["edits"], "withdrawn": [tuple(x) for x in self.withdrawn["items"]]}

    def chip(self, chip):
        return " [{}|{}]".format(*chip)


def a_view(page, r):
    doc = r.choice(["review", "review", "plan:p"])
    tabs = r.choice([["review"], ["library"], ["findings"], ["library", "findings"], list(TABS)]) if doc == "review" else ["plans"]
    names = [v["version"] for v in page.docs[doc]]
    return {"doc": doc, "tabs": tabs, "viewed": r.choice([names[-1], r.choice(names)]), "rows": r.choice([2, 20])}


def series(tab_kind, first, last, steps=14):
    for seed in range(first, last):
        r = random.Random(seed)
        page = Page(r)
        for _ in range(12):
            getattr(page, r.choice(page.HAPPENS))()
        tab = tab_kind(a_view(page, r))
        for step in range(steps):
            what = [r.choice(page.HAPPENS) for _ in range(r.choice([0, 1, 1, 2]))]
            for name in what:
                getattr(page, name)()
            if r.random() < .25:
                tab.view = a_view(page, r)
                what.append("another view")
            assert tab.ask(page) == as_before(page, tab.view), f"series {seed}, step {step}: {what}"


def test_a_tab_that_stays_open_reads_as_a_fresh_one():
    series(Tab, 0, 400)


# ── The deliberate mistakes: each must be found ───────────────────────────

class KeepsAState(Tab):
    """A state kept from the answer before."""

    def take(self, got):
        old = self.lines
        super().take(got)
        self.lines = {v: old.get(v, x) for v, x in self.lines.items()}


class KeepsTheRows(Tab):
    """New lines under the counts and dates of the answer before."""

    def take(self, got):
        rows = self.answer.get("rows")
        super().take(got)
        if rows and [x[0] for x in rows] == [x[0] for x in got["rows"]] and [x[-1] for x in rows] == [x[-1] for x in got["rows"]]:
            self.answer["rows"] = rows


class AllBlank(Tab):
    """Never wrong, because it says nothing."""

    def chip(self, chip):
        return ""


@pytest.mark.parametrize("wrong", [KeepsAState, KeepsTheRows, AllBlank])
def test_a_wrong_tab_is_found(wrong):
    with pytest.raises(AssertionError):
        series(wrong, 0, 60)


def _without(part):
    """A mark that leaves out one part of what the lines show."""
    right = new._mark

    def mark(value):
        value = copy.deepcopy(value)
        if isinstance(value, dict) and "sends" in value:
            chips = [x for s in value["sends"] for x in s["items"]] + value["closed"]
            for x in chips:
                if part == "colour" and x:
                    x[-1] = ""
                if part == "state":
                    del x[2:]
            if part == "next":
                value["next"] = None
        if isinstance(value, list) and len(value) == 5 and part in ("edits", "rows", "withdrawn"):
            value[{"rows": 0, "edits": 2, "withdrawn": 4}[part]] = None
        return right(value)
    return mark


@pytest.mark.parametrize("part", ["colour", "state", "next", "edits", "rows", "withdrawn"])
def test_a_mark_that_leaves_something_out_is_found(monkeypatch, part):
    monkeypatch.setattr(new, "_mark", _without(part))
    with pytest.raises(AssertionError):
        series(Tab, 0, 400)


# ── The cases the reviews found ───────────────────────────────────────────

def _page():
    return Page(random.Random(7))


def _view(**more):
    return {"doc": "review", "tabs": ["review"], "viewed": "v3", "rows": 20, **more}


def _same(tab, page):
    read = tab.ask(page)
    assert read == as_before(page, tab.view)
    return read


def test_a_library_edit_stays_sent_when_its_version_is_not_listed():
    page = _page()
    tab = Tab(_view(rows=1))
    first, second = page.send(receipt=True), page.send(receipt=True)
    first["version"], second["version"] = "v1", "v2"
    page.delivered.add(first["id"])
    read = _same(tab, page)
    assert read["edits"] == {first["edits"][0]["revision_id"]: True, second["edits"][0]["revision_id"]: False} and set(tab.lines) <= {"v3"}
    page.delivered.add(second["id"])
    assert set(_same(tab, page)["edits"].values()) == {True}


def test_an_edit_without_a_record_of_its_delivery_says_nothing():
    page = _page()
    edit = page.send(receipt=True)["edits"][0]["revision_id"]
    snap = page.snapshot("review")
    snap.delivered = {}
    assert new.history_answer(snap, {"tabs": ["library"], "viewed": "v3", "rows": 20})["edits"] == {edit: None}


def test_a_receipt_without_a_card_write_changes_the_chip():
    page = _page()
    page.card("review", decision_request={"prompt": "Which?"}, decision={"verdict": "accept", "text": "", "by": READER, "round_pending": True})
    page.send(receipt=True)["version"] = "v3"
    tab = Tab(_view())
    assert "Waiting on agent|]" in str(_same(tab, page))
    cards = copy.deepcopy(page.cards)
    page.delivered.add(page.rounds[-1]["id"])
    assert "Waiting on agent|working]" in str(_same(tab, page)) and cards == page.cards


def test_one_card_in_two_open_versions_changes_in_both():
    page = _page()
    card = page.card("review", version="v1", decision_request={"prompt": "Which?"}, status="addressed_by_agent")
    page.rounds = [{"id": f"r{v}", "send_id": f"s{v}", "ts": page.now(), "version": v, "receipt": [{"cat": "review", "label": f"#{card['number']} · Which?", "answer": "Yes"}]} for v in ("v1", "v2")]
    tab = Tab(_view())
    assert str(_same(tab, page)).count("[Addressed|done]") == 2
    card.update(status="resolved_in_version", resolved_in_version="v3")
    assert str(_same(tab, page)).count("[Resolved in v3|done]") == 2


def test_every_withdrawn_question_of_the_tabs_comes():
    page = _page()
    for category in ["findings", *["review"] * 60]:
        page.withdraw(page.card(category, decision_request={"prompt": f"About {category}?"}))
    assert [x[1] for x in _same(Tab(_view(tabs=["findings"])), page)["withdrawn"]] == ["About findings?"]
    assert len(_same(Tab(_view()), page)["withdrawn"]) == 60


def test_a_tab_without_any_line_lists_no_version():
    page = _page()
    page.card("review", status="addressed_by_agent")
    assert _same(Tab(_view(tabs=["findings"])), page) == {"rows": [], "more": False, "edits": {}, "withdrawn": []}


def test_a_changed_content_stamp_alone_arrives():
    page = _page()
    tab = Tab(_view())
    before = _same(tab, page)
    page.stamps["review", "v2"] = {"whole": "other"}
    assert _same(tab, page) != before


def test_what_did_not_change_is_not_sent_again():
    page = _page()
    for _ in range(3):
        page.card("review", version="v3", status="addressed_by_agent")
        page.card("review", version="v2", status="addressed_by_agent")
    tab = Tab(_view())
    _same(tab, page)
    _same(tab, page)
    assert tab.sent == {"mark": tab.answer["mark"], "same": True}
    page.cards[0][2]["text"] = "New words"
    page.cards[0][2].pop("decision_request", None)
    _same(tab, page)
    assert [sorted(tab.sent["lines"][v]) for v in ("v3", "v2")] == [["closed", "mark", "next", "sends"], ["mark"]] and list(tab.sent["withdrawn"]) == ["mark"]


# ── The same through the server, from the files it reads ──────────────────

@pytest.fixture
def served(tmp_path, monkeypatch):
    root, state = tmp_path.resolve() / "page", tmp_path.resolve() / "state"
    for folder in (root / "plans/p", state / "deliveries/project"):
        folder.mkdir(parents=True)
    for module in (sync_server, delivery):
        monkeypatch.setattr(module, "STATE_DIR", state)
    (root / "comments.json").write_text('{"schema_version": 2, "anchors": {}, "archived": {}}')
    (root / "current.meta.json").write_text('{"current": "v1", "history": [{"version": "v1"}]}')
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), sync_server.make_handler(root, slug="page", bus_dir=tmp_path.resolve() / "project", local_author=READER))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def put(path, text):  # another file each time, as the program itself writes
        (path.parent / "new").write_text(text)
        (path.parent / "new").replace(path)

    def write(page):
        store = {"schema_version": 2, "anchors": {}, "archived": {}}
        for area, anchor, c in page.cards:  # all of the reader's went out
            store[area].setdefault(anchor, []).append({**c, "anchor_id": anchor, "flagged_for_session": True, "flagged_at": "2027-01-01T00:00:00Z"})
        put(root / "comments.json", json.dumps(store))
        put(root / "current.meta.json", json.dumps({"current": page.latest("review"), "history": page.docs["review"],
                                                    "content_stamps": {v: s for (d, v), s in page.stamps.items() if d == "review"}}))
        put(root / "plans/p/meta.json", json.dumps({"current": page.latest("plan:p"), "history": page.docs["plan:p"]}))
        put(root / "rounds.ndjson", "".join(json.dumps(r) + "\n" for r in page.rounds))
        put(state / "deliveries/project/page.json", json.dumps({"deliveries": {r["id"]: {"id": r["id"], "state": "acknowledged" if r["id"] in page.delivered else "accepted"} for r in page.rounds}}))

    def ask(*questions):
        """One question: its answer. Several: all answers."""
        connection = http.client.HTTPConnection(*httpd.server_address, timeout=10)
        try:
            connection.request("POST", "/api/history/now", json.dumps({"asks": questions}))
            response = connection.getresponse()
            got = json.loads(response.read())
            return response.status, got if response.status != 200 else got["answers"][0] if len(questions) == 1 else got["answers"]
        finally:
            connection.close()
    yield write, ask, httpd.RequestHandlerClass
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


class FarTab(Tab):
    ask_server = None

    def hear(self, page, question):
        status, got = self.ask_server({"doc": self.view["doc"], **question})
        assert status == 200, got
        return got


def test_the_server_answers_the_same_from_its_files(served):
    write, ask, _ = served
    for seed in range(12):
        r = random.Random(1000 + seed)
        page = Page(r)
        for _ in range(25):
            getattr(page, r.choice(page.HAPPENS))()
        tab = FarTab(a_view(page, r))
        tab.ask_server = ask
        for step in range(8):
            for _ in range(r.choice([0, 1, 2])):
                getattr(page, r.choice(page.HAPPENS))()
            if r.random() < .25:
                tab.view = a_view(page, r)
            if tab.view["doc"] != "review":  # a plan's versions have no content stamps
                page.stamps.update({key: {"whole": None} for key in page.stamps if key[0] != "review"})
            page.rounds.sort(key=lambda one: one["ts"], reverse=True)
            write(page)
            assert tab.ask(page) == as_before(page, tab.view), f"series {seed}, step {step}"


def test_while_no_file_changed_no_card_is_read(served, monkeypatch):
    write, ask, handler = served
    page = _page()
    page.card("review", decision_request={"prompt": "Which?"}, decision={"verdict": "accept", "text": "", "by": READER, "round_pending": True})
    page.send(receipt=True)["version"] = "v3"
    write(page)
    question = {"doc": "review", "tabs": ["review"], "viewed": "v3", "rows": 20}
    first = ask(question)[1]
    mark = first["mark"]
    assert '"working"' not in json.dumps(first)
    load = handler._v2_load
    monkeypatch.setattr(handler, "_v2_load", lambda *_, **__: pytest.fail("read again"))
    assert ask({**question, "mark": mark}) == (200, {"mark": mark, "same": True})
    monkeypatch.setattr(handler, "_v2_load", load)
    page.delivered.add(page.rounds[-1]["id"])  # only the receipt's file changes
    write(page)
    status, got = ask({**question, "mark": mark})
    assert status == 200 and '"working"' in json.dumps(got["lines"]["v3"])


@pytest.mark.parametrize("change", [{"doc": "../x"}, {"doc": None}, {"tabs": "review"}, {"rows": "20"}, {"rows": None}])
def test_a_question_that_is_none_is_refused(served, change):
    question = {"doc": "review", "tabs": ["review"], "viewed": "v1", "rows": 20}
    assert served[1](question)[0] == 200 and served[1]({**question, **change})[0] == 400
    assert served[1]({**question, "doc": "plan:none"}) == (200, None)  # that plan is gone
    assert served[1]()[0] == served[1](*[question] * 5)[0] == 400


def test_a_broken_plan_file_does_not_take_the_review_down(served):
    write, ask, handler = served
    page = _page()
    write(page)
    questions = [{"doc": doc, "tabs": list(TABS), "viewed": page.latest(doc), "rows": 20} for doc in ("review", "plan:p")]
    review = ask(*questions)[1][0]
    (handler.artifact_dir / "plans/p/meta.json").write_text("[1, 2]")
    status, (still, plan) = ask(*questions)
    assert status == 200 and still["rows"] == review["rows"] and list(plan) == ["error"]


def test_the_review_and_a_plan_are_answered_from_one_snapshot(served, monkeypatch):
    """A Send with a line for each comes while the server makes the answers: both have it, or neither."""
    write, ask, _ = served
    page = _page()
    write(page)
    questions = [{"doc": doc, "tabs": list(TABS), "viewed": page.latest(doc), "rows": 20} for doc in ("review", "plan:p")]
    first = ask(*questions)[1]
    asked = [{**q, "mark": a["mark"]} for q, a in zip(questions, first)]
    assert ask(*asked)[1] == [{"mark": a["mark"], "same": True} for a in first]
    page.rounds.insert(0, {"id": "r1", "send_id": "s1", "ts": page.now(), "version": page.latest("review"), "receipt": [
        {"cat": "review", "label": "The one half", "answer": ""}, {"cat": "plans", "doc": "plan:p", "label": "The other half", "answer": ""}]})
    real = sync_server.STATE_DIR and new.history_answer

    def slow(snap, question):  # the Send is written after the first of the two answers was made
        got = real(snap, question)
        write(page)
        return got
    monkeypatch.setattr(new, "history_answer", slow)
    half = json.dumps(ask(*questions)[1])
    assert "The one half" not in half and "The other half" not in half
    monkeypatch.setattr(new, "history_answer", real)
    review, plan = (json.dumps(a) for a in ask(*asked)[1])
    assert "The one half" in review and "The other half" in plan
    page.docs["plan:p"][-1]["label"] = "Only this one changed"
    write(page)
    marks = [json.loads(x)["mark"] for x in (review, plan)]
    got = ask(*[{**q, "mark": m} for q, m in zip(questions, marks)])[1]
    assert got[0] == {"mark": marks[0], "same": True} and "Only this one changed" in json.dumps(got[1])
