"""Bead pills (r18, his #182): the beads a card or a Keeping an eye on row is clearly linked to, and where each one opens.

Clearly linked: a board id in the card's own text, options or evidence section, or in an optional `beads:` line in the ask
or watch fence. Only ids with the project board's prefix count, and each opens on that board at ?bead=<id>, the main
package's rule (shell.js boardIssueUrl, 2.26.0). A project with no board gets no pills.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

_ID = r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+(?:\.\d+)*"
# today's ask fence joins its context lines with spaces, so the line can sit mid-text (as kind: does)
LINE = re.compile(rf"(?:^|(?<=\s))beads:\s*({_ID}(?:\s*,\s*{_ID}|\s+{_ID})*)\s*,?", re.I)


def board(page_dir: Path) -> dict:
    """{"url", "prefix"} from project.json, or {} when there is no board with a plain http(s) link."""
    try:
        b = json.loads((Path(page_dir) / "project.json").read_text(encoding="utf-8")).get("board") or {}
        u = urlsplit(str(b.get("url") or ""))
    except (OSError, ValueError, AttributeError):
        return {}
    ok = u.scheme in ("http", "https") and u.netloc and not u.username and not u.password and isinstance(b.get("prefix"), str) and b["prefix"]
    return {"url": b["url"], "prefix": b["prefix"]} if ok else {}


def pattern(prefix: str) -> re.Pattern:
    """The main page's id match for one board (adapter.js linkBoardIds)."""
    return re.compile(r"(?<![A-Za-z0-9_.-])" + re.escape(prefix) + r"-[a-z0-9]+(?:\.[0-9]+)*(?![A-Za-z0-9_-])")


def take_line(text: str) -> tuple[list[str], str]:
    """(ids on a `beads:` line, the text without it)."""
    m = LINE.search(text or "")
    if not m:
        return [], text or ""
    return re.findall(_ID, m.group(1)), " ".join((text[:m.start()] + text[m.end():]).split())


def linked(rx: re.Pattern | None, *texts) -> list[str]:
    """Each board id in the texts once, in the order first named."""
    if rx is None:
        return []
    out: list[str] = []
    for t in texts:
        for i in rx.findall(t or ""):
            if i not in out:
                out.append(i)
    return out
