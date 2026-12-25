"""The agent's view stops at the reviewer's last explicit Send."""

from copy import deepcopy


def human(author) -> bool:
    return bool(author) and not str(author).startswith("agent:")


def answer_of(comment: dict) -> dict:
    """The card's decision. One he discarded (`discarded_at`) answers nothing and never goes out; it stays to be read."""
    decision = comment.get("decision")
    return decision if isinstance(decision, dict) and not decision.get("discarded_at") else {}


def _rows(value) -> list[dict]:
    """The rows of a stored list; what is no list, and what is no row in it, is left out."""
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def draft_event(event: dict) -> bool:
    name = str(event.get("event") or "")
    return bool(event.get("deferred") or (human(event.get("author") or event.get("by"))
                and (name.startswith("comment_") or name == "finding_reopened")))


def comment_view(comment: dict, shared: bool = False) -> dict | None:
    """What the agent may see of `comment`. `shared`: only the view's own top level is new; its nested
    values are `comment`'s (read them, never mutate), which spares the CLI a deep copy per comment."""
    copy = (lambda value: value) if shared else deepcopy
    if "agent_snapshot" in comment:
        snapshot = comment["agent_snapshot"]
        if not isinstance(snapshot, dict):
            return None
        snapshot = dict(snapshot) if shared else deepcopy(snapshot)
        # Agent replies/proof may arrive while a reviewer is still drafting.
        for key in ("response_text", "resolved_in_version", "resolution_anchor_id"):
            if key in comment:
                snapshot[key] = copy(comment[key])
        fixed = comment.get("fixed")
        if isinstance(fixed, dict) and fixed != snapshot.get("fixed") and str(fixed.get("by", "")).startswith("agent:"):
            for key in ("fixed", "fixed_history", "status"):
                if key in comment:
                    snapshot[key] = copy(comment[key])
        replies = snapshot.get("replies") or []
        own = not shared  # a shared view's reply list is still the comment's own
        for reply in _rows(comment.get("replies")):
            if isinstance(reply, dict) and not human(reply.get("author")) and reply not in replies:
                if not own:
                    replies, own = replies[:], True  # copy before the first append; non-lists fail as on main
                replies.append(copy(reply))
                snapshot["replies"] = replies
        return _without_ids(snapshot)
    c = dict(comment) if shared else deepcopy(comment)
    decision = c.get("decision") if isinstance(c.get("decision"), dict) else {}
    pending = decision.get("round_pending") or decision.get("discarded")
    history = [d for d in _rows(c.get("decision_history"))
               if isinstance(d, dict) and not d.get("round_pending") and not d.get("discarded")]
    if pending:
        c["decision"] = history[-1] if history else None
        c["status"] = "user_confirmed" if (c["decision"] or {}).get("verdict") == "accept" else "open"
    if "decision_history" in c:
        c["decision_history"] = history
    replies = [r for r in _rows(c.get("replies"))
                    if isinstance(r, dict) and (not human(r.get("author")) or (
                        (bool(r.get("sent_at")) if "sent_at" in r else r.get("ts", "") <= c.get("flagged_at", ""))
                        # Its message carries its own mark since `discarded_at`; a note saved in the same second is no part of it.
                        and not (pending and not decision.get("discarded_at") and r.get("ts") == decision.get("ts"))))]
    if "replies" in c:
        c["replies"] = replies
    if c.get("round_pending"):
        c.pop("round_pending", None)
        c["reopened"] = [r for r in c.get("reopened") or [] if isinstance(r, dict) and r.get("ts", "") <= c.get("flagged_at", "")]
        if c.get("fixed_history"):
            c["fixed"] = c["fixed_history"][-1]
            c["status"] = "addressed_by_agent"
    c.pop("answer_later", None)
    c.pop("edited_since", None)
    # Old stores have no snapshot; fail closed for unsent reviewer comments.
    if human(c.get("author")) and not c.get("flagged_for_session"):
        return None
    return _without_ids(c)


def _without_ids(view: dict) -> dict:
    """The ids of the reviewer's typed texts are the page's own. `view`'s nested values may be the card's: none is changed."""
    view.pop("typed", None)
    if isinstance(view.get("decision"), dict) and "typed" in view["decision"]:
        view["decision"] = {k: v for k, v in view["decision"].items() if k != "typed"}
    for key in ("replies", "decision_history"):
        if isinstance(view.get(key), list) and any(isinstance(x, dict) and "typed" in x for x in view[key]):
            view[key] = [{k: v for k, v in x.items() if k != "typed"} if isinstance(x, dict) else x for x in view[key]]
    return view


def remember(comment: dict, author: str) -> None:
    if human(author) and "agent_snapshot" not in comment:
        comment["agent_snapshot"] = comment_view(comment)


def commit(comment: dict, delivery_id: str) -> None:
    comment.pop("agent_snapshot", None)
    comment.pop("edited_since", None)
    comment["delivery_id"] = delivery_id
    decision = comment.get("decision") if isinstance(comment.get("decision"), dict) else {}
    if decision.get("round_pending"):
        decision["delivery_id"] = delivery_id
    for reply in _rows(comment.get("replies")):
        if isinstance(reply, dict) and human(reply.get("author")) and "sent_at" in reply and not reply["sent_at"] and not reply.get("discarded_at"):
            reply["delivery_id"] = delivery_id
    if comment.get("round_pending") and comment.get("reopened"):
        comment["reopened"][-1]["delivery_id"] = delivery_id


def store_view(store: dict, shared: bool = False) -> dict:
    """The agent's view of every comment (`shared`: see comment_view)."""
    result = {**store, "anchors": {}, "archived": [] if isinstance(store.get("archived"), list) else {}}
    for area in ("anchors", "archived"):
        groups = store.get(area) or {}
        for anchor, comments in (groups.items() if isinstance(groups, dict) else [("", groups)]):
            single = isinstance(comments, dict)
            for comment in ([comments] if single else comments if isinstance(comments, list) else []):
                if isinstance(comment, dict) and (visible := comment_view(comment, shared)) is not None:
                    bucket = ("archived" if visible.get("status") == "archived" else "anchors") if "agent_snapshot" in comment else area
                    if isinstance(result[bucket], list):
                        result[bucket].append(visible)
                    else:
                        key = (visible.get("anchor_id") if "agent_snapshot" in comment else anchor) or visible.get("anchor_id") or ""
                        if single and bucket == "archived":
                            result[bucket][key] = visible
                        else:
                            result[bucket].setdefault(key, []).append(visible)
    return result


def copy_view(document: dict) -> dict:
    from .copy_state import _after_approval

    document = deepcopy(document)
    for block in document.get("blocks", []):
        for revision in reversed(block["revisions"]):
            if revision.get("round_pending") and "previous" in revision and block["current"] == revision["id"]:
                previous = revision["previous"]
                block["current"] = previous["current"]
                if block.get("status") == _after_approval(previous.get("status")):
                    block.pop("status", None)
                    if "status" in previous:
                        block["status"] = previous["status"]
        block["revisions"] = [r for r in block["revisions"] if not r.get("round_pending")]
    return document
