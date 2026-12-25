"""#40128: older feedback, newest first, a page of cards at a time (comments.json?view=old).

The browser's short list (sync_server._page_store) leaves settled feedback on older versions out. Earlier feedback and
Not in this Send read it from here as the reviewer scrolls or searches, so no tab holds the whole list for them.
"""

from __future__ import annotations

from . import cold

SIZE = 50
LISTS = ("earlier", "rest", "version")  # Earlier feedback; the Send window's Not in this Send; the cards of one version, all at once


def _rest(area: str, c: dict) -> bool:
    """As _count_omitted counts it."""
    return area == "anchors" and bool(c.get("decision_request")) and c.get("status") not in ("archived", "resolved_in_version")


def _order(c: dict, listing: str) -> tuple:
    answer = c.get("decision") if isinstance(c.get("decision"), dict) else {}
    when = max(str(c.get("flagged_at") or ""), str(answer.get("ts") or "")) if listing == "rest" else str(c.get("created_at") or "")
    number = c.get("number")
    return when, number if type(number) is int else 0, str(c.get("id"))


def _words(c: dict) -> str:
    """What the card shows, for the search."""
    ask, answer = (c.get(k) if isinstance(c.get(k), dict) else {} for k in ("decision_request", "decision"))
    target = c.get("target") if isinstance(c.get("target"), dict) else {}
    lists = [x if isinstance(x, list) else [] for x in (ask.get("options"), c.get("replies"))]
    parts = [f"#{c.get('number')}", c.get("text"), ask.get("prompt"), ask.get("context"), answer.get("text"), c.get("response_text"),
             c.get("anchor_label"), target.get("selected_quote"), c.get("author"),
             *(o.get("label") for o in lists[0] if isinstance(o, dict)), *(r.get("text") for r in lists[1] if isinstance(r, dict))]
    return "\n".join(str(p) for p in parts if p).lower()


def old_cards(hot: dict, docs: dict, rules, doc: str, version: str | None, listing: str, search: str = "", after: tuple | None = None,
              size: int = SIZE, until: tuple | None = None) -> dict:
    """The next `size` cards of `doc` from versions before `version`, after the place `after` (a page's `next`).

    `hot`: the cards the reviewer may see, as the whole list has them (sync_server._whole_store). Nothing is checked again here.

    `until`: a page that was read before, again: every card after `after` down to this place, however many. A card that became
    old meanwhile, or is open again, moves no other card to another page (review 30).
    `search`: only cards that show each of these words. `total` counts all that match, on every page.
    `earlier`, for a version: how many cards its Earlier feedback has."""
    current, versions, _ = docs[doc]
    order = {v: i for i, v in enumerate(versions)}
    here = version if version in order else current
    at = order.get(here, len(versions))
    asked = search.lower().split()
    found, before = [], 0

    def look(area, aid, c):
        nonlocal before
        if not isinstance(c, dict) or rules.doc_of(c) != doc or order.get(c.get("version"), -1) > at:
            return
        if (c.get("version") == here) != (listing == "version"):
            before += listing == "version" and not (area == "anchors" and c.get("withdrawn")) and not rules.hot({**c, "version": None})
            return
        if (area == "anchors" and c.get("withdrawn")) or (listing == "rest" and not _rest(area, c)):
            return
        if listing == "earlier" and rules.hot({**c, "version": None}):
            return  # open, or something unsent on it: it stands in another section, on every version
        if asked:
            words = _words(c)
            if not all(w in words for w in asked):
                return
        found.append((_order(c, listing), area, aid, c))

    for area in cold.AREAS:
        for aid, items in (hot.get(area) or {}).items():
            for c in items if isinstance(items, list) else ():
                look(area, aid, c)
    for area, aid, _, c in cold.live(hot) if isinstance(hot, cold.Hot) else ():
        look(area, aid, c)
    found.sort(key=lambda row: row[0], reverse=True)
    rest = [row for row in found if row[0] < after] if after else found
    page = [row for row in rest if row[0] >= until] if until else rest if listing == "version" else rest[:size]
    out = {"ids": [c.get("id") for *_, c in page], "anchors": {}, "archived": {}, "total": len(found),
           "next": list(page[-1][0]) if len(rest) > len(page) else None}
    if listing == "version":
        out["earlier"] = before
    for _, area, aid, c in page:
        out[area].setdefault(aid, []).append({k: v for k, v in c.items() if k != "carry_history"})
    return out
