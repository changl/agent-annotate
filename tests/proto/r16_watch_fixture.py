"""r16 track fixture: the r16 Needs you page plus his three Keeping an eye on examples as ```watch fences in its source, with
the facts from round16/attach-track (proposal.md and the mock, read from the FastLane Drive copy on Dec 1). Dates count back
from today, so on Dec 1 they read as in the mock; the store row has no change in 4 weeks and was opened before."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from r16_fixture import make as make_page


def _d(days: int) -> str:
    d = date.today() - timedelta(days=days)
    return f"{d:%b} {d.day}"


def source() -> str:
    return f"""# FastLane Drive (fixture)

```watch
Android open testing
status: Waiting on you
{_d(0)}: Open testing still serves build 93. Build 104, with the Android Auto fixes Google asked for, goes to Google after your answer on #39340.
{_d(13)}: You: “Keep Android Auto”. Fix all three first, then upload build 104.
{_d(14)}: Google rejected build 103 for open testing: no results when signed out, no test-drive mode, no day look in the car.
next: your answer on #39340
done when: Google approves build 104 and anyone with the link can install it.
```

```watch
Store release requirements, iPhone and Android
status: Blocked
{_d(31)}: Android: 4 of 43 ready. iPhone: 8 of 38 ready.
next: the Play Console forms, then the iPhone legal and account-deletion checks
```

```watch
Why UAT runs on merges that change nothing it checks
status: No one on it
{_d(0)}: Found: the UAT watcher marks a server merge as tested even when no product test ran.
next: a worker fixes the watcher once the #159 change merges
```
"""


def make(root: Path) -> Path:
    from agent_annotate.proto_data import watch
    page = make_page(root)
    (page / "source").mkdir(exist_ok=True)
    (page / "source" / "v1.md").write_text(source(), encoding="utf-8")
    store = next(r for r in watch.build(page)["rows"] if r["title"].startswith("Store"))
    (page / watch.FILE).write_text(json.dumps({"marks": {}, "seen": {store["key"]: store["sig"]}, "shown": {}}))  # opened before: not New
    return page
