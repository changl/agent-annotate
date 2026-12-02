"""Fixture beads for the Milestones tests and shots: the rows of the round 19 mock (FastLane Drive),
with the child counts read from that board on Dec 2. Titles and dates are the fixture's.

install() writes a fake `bd` (ANNOTATE_BD) that answers `list --id` and `list --parent` from these rows.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

NOW = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
START = datetime(2026, 10, 19, 2, 0, tzinfo=timezone.utc)


def _iso(t):
    return t.isoformat().replace("+00:00", "Z")


def _kids(parent, spec, titles=()):
    out, i = [], 0
    for status, n in spec:
        for _ in range(n):
            i += 1
            made = START + timedelta(days=0 if i <= 49 else (i - 49) * 10 / 91)
            row = {"id": f"{parent}.{i}", "title": titles[i - 1] if i <= len(titles) else f"Task {i}",
                   "status": status, "parent": parent, "created_at": _iso(made)}
            if status == "closed":
                row["closed_at"] = _iso(min(made + timedelta(days=2 + i % 20), NOW - timedelta(days=1)))
            out.append(row)
    return out


def beads():
    top = [
        {"id": "FLD-26f6j", "title": "Play rejected open testing", "status": "blocked"},
        {"id": "FLD-hwkj", "title": "STORE-READY-ANDROID", "status": "blocked"},
        {"id": "FLD-1aiv", "title": "STORE-READY-IOS", "status": "blocked"},
        {"id": "FLD-0d1", "title": "UAT-LEAD", "status": "open"},
        {"id": "FLD-7jl3z", "title": "UAT watcher", "status": "in_progress"},
        {"id": "FLD-27d", "title": "Cut over to the real store", "status": "open"},
    ]
    for row in top:
        row["created_at"] = _iso(START)
    return top + (
        _kids("FLD-hwkj", [("closed", 3), ("blocked", 2), ("open", 1)],
              ["Upload grant", "Upload identity", "16 KB pages", "Play Console forms", "Screenshots and listing",
               "Declarations for the exact build"])
        + _kids("FLD-1aiv", [("closed", 10), ("blocked", 6), ("open", 1)])
        + _kids("FLD-0d1", [("closed", 138), ("blocked", 2)])
        + _kids("FLD-27d", [("closed", 2), ("in_progress", 1), ("deferred", 1)]))


FAKE = """#!{py}
import json, sys
rows = json.load(open({path!r}))
a = sys.argv[1:]
opt = lambda k: a[a.index(k) + 1] if k in a else None
ids, parent = opt("--id"), opt("--parent")
if "list" not in a:
    print("[]")
else:
    print(json.dumps([r for r in rows if (ids is None or r["id"] in ids.split(","))
                      and (parent is None or r.get("parent") == parent)]))
"""


def track_mock(page_dir, now):
    """The mock's five FastLane Drive rows, as an agent would write them; two are New."""
    from agent_annotate import milestones as m
    ago = lambda days: now - timedelta(days=days)  # noqa: E731
    for days, text in ((15, "Google rejected build 103 for Android Auto quality."),
                       (14, "You: “Keep Android Auto”. Fix all three first."),
                       (6, "Build 104, with all three Android Auto fixes, sent for review.")):
        m.track(page_dir, "FLD-26f6j", title="Android open testing", status="Waiting on Google", update=text, now=ago(days))
    m.track(page_dir, "FLD-26f6j", update="Build 104 is still in review at Google, day 6. Google asks nothing of us.",
            next_step="read Play Console again tomorrow", done_when="Google approves build 104 and open testing serves it.",
            target=ago(-2).date().isoformat(), now=ago(0.2))
    m.track(page_dir, "FLD-hwkj", title="Store release, Android", status="Blocked", now=ago(31),
            update="43 Play requirements: 4 ready, 19 gaps, 20 not known yet.",
            next_step="the Play Console forms, once the release build is picked",
            done_when="every Play requirement is ready for the build you pick.")
    m.track(page_dir, "FLD-1aiv", title="Store release, iPhone", status="Blocked", now=ago(11),
            update="Privacy row is back in Settings on both phones. 6 checks wait on legal, backend and deletion proof.",
            next_step="FLD’s answers on contacts, age and rights",
            done_when="every App Store requirement is ready for the build you pick.")
    m.track(page_dir, "FLD-0d1", title="UAT test system", status="At risk", now=ago(1),
            update="Every staging run since Nov 26 stops before the product checks: 202 of 207 rows blocked.",
            next_step="fix the three tool faults, then one full staging run",
            done_when="a full staging run passes its product checks, with proof.")
    m.track(page_dir, "FLD-7jl3z", title="UAT watcher marks untested merges as tested", status="No one on it", now=ago(1),
            update="Seen live: a merge was marked tested while 202 of 207 rows were blocked.",
            next_step="a worker fixes the watcher once the #159 change merges",
            done_when="only a finished product run or a real failure marks a merge tested.")
    m.review(page_dir, [{"op": "seen", "bead": b} for b in ("FLD-hwkj", "FLD-1aiv", "FLD-7jl3z")])


def install(directory, monkeypatch=None, rows=None):
    """A fake bd over `rows` (default: beads()) in `directory`; returns its path."""
    directory = Path(directory)
    data = directory / "beads.json"
    data.write_text(json.dumps(rows if rows is not None else beads()))
    fake = directory / "bd"
    fake.write_text(FAKE.format(py=sys.executable, path=str(data)))
    fake.chmod(0o755)
    if monkeypatch is not None:
        monkeypatch.setenv("ANNOTATE_BD", str(fake))
    return fake
