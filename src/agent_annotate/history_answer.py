"""#40128: everything History shows as a state, in one answer made from one snapshot.

The page names the document, the tabs History shows, how many versions it lists, and the marks of what it has. The lines of all
listed versions come, also of those the reviewer closed, so opening one asks nothing. A mark is a hash of the finished lines, so
whatever changes a line changes its mark: a card of another version, a number, a publication date, a receipt that came without a
card write. Lines whose mark is right are not sent again. The page draws from the newest answer only and never puts two together.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from types import SimpleNamespace

from .categories import comment_category
from .review_history import _time

CLOSED = ("resolved_in_version", "addressed_by_agent")
ANSWERS = {"accept": "Accepted", "reject": "Rejected", "changes": "Changes requested", "comment": "Answered in words", "select": "Selected"}
TABS = ("review", "library", "findings", "plans")
NAMED = re.compile(r"#(\d+(?:·\d+)?) · ")


def snapshot(*, doc: str, versions: list, stamps: dict, cards: list, numbers: dict, rounds: list, delivered: dict,
             reader: set, unsent=lambda card: False) -> SimpleNamespace:
    """What one answer is made from, all read under one lock. `versions`: the document's, in the order of its list, and the
    `stamps` of their content. `cards`: (area, anchor, card) of every card the reviewer may see. `rounds`: newest first.
    `delivered`: {Send: whether its receipt has come}, for those with a record of their delivery. `unsent`: whether something of the reader's on a card has not gone out."""
    return SimpleNamespace(**locals())


def _mark(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()[:16]


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _first_line(text) -> str:
    return next((line.strip() for line in str(text or "").split("\n") if line.strip()), "")


def _answer(card: dict) -> dict:
    given = _dict(card.get("decision"))
    return given if given.get("verdict") and not given.get("discarded_at") else {}


def _undecided(card: dict) -> bool:
    return bool(card.get("decision_request")) and not card.get("withdrawn") and not _answer(card) and card.get("status") not in ("archived", *CLOSED)


def _class(card: dict) -> str:
    """shell.js classify."""
    if _undecided(card):
        return "review"
    if card.get("status") != "open":
        return "done"
    replies = [r for r in card["replies"] if isinstance(r, dict) and r and not r.get("discarded_at")] if isinstance(card.get("replies"), list) else []
    return "review" if replies and str(replies[-1].get("author") or "").startswith("agent:") else "waiting"


def _pending(snap, card: dict) -> bool:
    """shell.js isRoundPending."""
    given = _dict(card.get("decision"))
    return bool(given.get("round_pending")) and given.get("by") in snap.reader and card.get("status") != "archived"


def _chip(snap, card: dict) -> list:
    """The words and the colour of a card's chip (shell.js statusLabel, numState)."""
    kind, status = _class(card), card.get("status")
    words = ("Needs my review" if kind == "review" else "Waiting on agent" if kind == "waiting" else "Archived" if status == "archived"
             else f"Resolved in {card.get('resolved_in_version') or 'later version'}" if status == "resolved_in_version"
             else "Addressed" if status == "addressed_by_agent" else "Done")
    if status == "archived":
        colour = ""
    elif _pending(snap, card) or snap.unsent(card):
        colour = "pending"
    elif kind == "review":
        colour = "needs"
    elif status in (*CLOSED, "user_confirmed"):
        colour = "done"
    else:
        colour = "working" if snap.delivered.get(_answer(card).get("delivery_id") or card.get("delivery_id")) else ""
    return [words, colour]


def _prompt(card: dict, number, prompt=None) -> str:
    """Without an old "Q10 " that only repeats the number (shell.js displayPrompt)."""
    text = str(prompt or _dict(card.get("decision_request")).get("prompt") or "")
    old = re.match(r"\s*(?:Q|#)\s*(\d+)[\s:.\-—–]*", text, re.IGNORECASE)
    return text[old.end():] if old and str(number) == str(int(old[1])) else text


def _said(card: dict, number, answer: dict) -> str:
    """One answer of a Send that kept no receipt (shell.js roundItemText)."""
    number = number or answer.get("number")
    asked = _prompt(card, number, answer["prompt"]) if answer.get("prompt") else (_prompt(card, number) or _first_line(card.get("text"))) if card else ""
    words, verdict = answer.get("text"), answer.get("verdict")
    words = (re.sub(r"^Selected:\s*", "", str(words)) if verdict == "select" else str(words)) if words else ANSWERS.get(verdict, verdict or "")
    return (f"#{number} · " if number else "") + asked + (f" → {_first_line(words)}" if words and _first_line(words) != asked else "")


def _sends(snap, by_id: dict) -> list:
    """Every Send, newest first: a round and a push of one Send are one (shell.js sentRounds)."""
    groups, by_send = [], {}
    for round_ in snap.rounds:
        key = round_.get("send_id")
        if key and key in by_send:
            by_send[key].append(round_)
            continue
        groups.append([round_])
        if key:
            by_send[key] = groups[-1]
    out = []
    for group in groups:
        send = {"id": group[0].get("send_id"), "ts": min(str(r.get("ts") or "") for r in group), "ids": [r.get("id") for r in group],
                "version": next((r["version"] for r in group if isinstance(r.get("version"), str) and r["version"]), "")}
        kept = sorted((r for r in group if isinstance(r.get("receipt"), list) and r["receipt"]), key=lambda r: str(r.get("ts") or ""))
        if kept:
            lines = [(it.get("cat"), it.get("doc"), str(it.get("label") or "") + (f" → {it['answer']}" if it.get("answer") else "")) for r in kept for it in r["receipt"]]
            lines.sort(key=lambda line: TABS.index(line[0]) if line[0] in TABS else -1)
            send["n"] = None  # as many as its lines here
        else:
            round_ = next((r for r in group if r.get("kind") != "push"), group[0])
            answers, edits, lines = round_.get("answers") or [], round_.get("edits") or [], []
            for a in answers:
                card = by_id.get(a.get("comment_id")) or {}
                lines.append((a.get("category") or (comment_category(card) if card else "review"), card.get("doc"), _said(card, snap.numbers.get(a.get("comment_id")), a)))
            lines += [("library", None, f"{e.get('label') or e.get('block_id')} → Edited") for e in edits]
            if round_.get("note"):
                lines.append(("review", None, f"General feedback → {round_['note']}"))
            send["n"] = len(answers) + len(edits)
        if lines:
            out.append({**send, "lines": lines})
    return out


def history_answer(snap: SimpleNamespace, ask: dict) -> dict:
    """`ask`: {tabs, viewed: the version on screen, rows: how many, have: {version: mark}, withdrawn: mark, mark}."""
    own = "plans" if snap.doc.startswith("plan:") else "review"
    tabs, viewed = [t for t in TABS if t in (ask.get("tabs") or ())], ask.get("viewed")
    sent_only = own not in tabs  # Library or Findings alone: only the versions their lines were sent on
    by_id = {c.get("id"): {"anchor_id": anchor, **c} for _, anchor, c in snap.cards}
    by_number = {str(snap.numbers[i]): c for i, c in by_id.items() if i in snap.numbers}
    by_time = sorted(((_time(v.get("ts")), v.get("version")) for v in snap.versions), key=lambda v: v[0])
    known = {name for _, name in by_time}

    def here(tab, doc):
        return tab in tabs and (tab == own and (own == "review" or not doc or doc == snap.doc) or own == "review" and tab not in ("review", "plans"))

    sent, closed, counts = defaultdict(list), defaultdict(list), defaultdict(lambda: [0, 0])  # counts: needs him, waits for the agent
    for send in _sends(snap, by_id):
        lines = [(tab, text) for tab, doc, text in send["lines"] if here(tab, doc)]
        when = _time(send["ts"])
        version = send["version"] if own == "review" and send["version"] in known else (
            next((name for at, name in reversed(by_time) if at <= when), None) or (by_time[0][1] if by_time else None))
        if lines and version:
            sent[version].insert(0, {**send, "lines": lines})
    for area, anchor, card in snap.cards:
        if comment_category({"anchor_id": anchor, **card}) != own or (own == "plans" and card.get("doc") != snap.doc):
            continue
        if card.get("withdrawn"):  # one with something of his that has not gone out keeps its place and its question
            if not (_pending(snap, card) or snap.unsent(card)):
                continue
            card = {**card, "decision_request": _dict(card["withdrawn"]).get("decision_request")}
        if card.get("status") in CLOSED and not sent_only:
            closed[card.get("version")].append(card)
        kind = _class(card)
        if area == "anchors" and kind != "done":  # one that needs him, and an answer not sent yet, stand on whichever version is on screen
            counts[viewed if kind == "review" or _pending(snap, card) else card.get("version")][kind == "waiting"] += 1

    def lines_of(version, published):
        named, sends = set(), []
        for send in sent.get(version, ()):
            items = []
            for tab, text in send["lines"]:
                match = NAMED.match(text)
                card = by_number.get(match[1]) if match else None
                named.add(card and card["id"])
                items.append([tab, text, *([card["id"], *_chip(snap, card)] if card else [])])
            sends.append({"id": send["id"], "ts": send["ts"], "n": len(items) if send["n"] is None else send["n"], "items": items})
        rest = [[c["id"], (f"#{snap.numbers[c['id']]} · " if c["id"] in snap.numbers else "") + (_prompt(c, snap.numbers.get(c["id"])) or _first_line(c.get("text"))),
                 *_chip(snap, c)] for c in closed.get(version, ()) if c["id"] not in named]
        after = max([_time(published), *(_time(s["ts"]) for s in sent.get(version, ()))])
        return {"sends": sends, "closed": rest, "next": next((name for at, name in by_time if at > after and name != version), None)}

    listed = [v for v in reversed(snap.versions) if not sent_only or v.get("version") in sent]
    limit = max(ask.get("rows") or 20, next((i + 1 for i, v in enumerate(listed) if v.get("version") == viewed), 0))
    uses, rows, lines = Counter(v.get("label") for v in listed), [], {}
    for item in listed[:limit]:
        version, active = item.get("version"), item.get("version") in sent or item.get("version") in closed
        rows.append([version, item.get("ts"), item.get("label"), uses[item.get("label")] == 1, _dict(snap.stamps.get(version)).get("whole"),
                     *counts.get(version, (0, 0)), active])
        if active:
            made = lines_of(version, item.get("ts"))
            mark = _mark(made)
            lines[version] = {"mark": mark} if mark == _dict(ask.get("have")).get(version) else {"mark": mark, **made}
    gone = [(str(c.get("created_at") or ""), str(c.get("id")), c) for _, anchor, c in snap.cards
            if isinstance(c.get("withdrawn"), dict) and comment_category({"anchor_id": anchor, **c}) in tabs]
    gone.sort(key=lambda row: row[:2], reverse=True)
    withdrawn = [[snap.numbers.get(i), str(_dict(c["withdrawn"].get("decision_request")).get("prompt") or ""), c.get("version"), c["withdrawn"].get("reason")] for _, i, c in gone]
    edits = {}
    for round_ in snap.rounds:  # the newest that names it, as the Library reads it
        for edit in round_.get("edits") or ():
            edits.setdefault(edit.get("revision_id"), snap.delivered.get(round_.get("id")))
    mark = _mark(withdrawn)
    whole = _mark([rows, len(listed), edits, {v: x["mark"] for v, x in lines.items()}, mark])
    if whole == ask.get("mark"):
        return {"mark": whole, "same": True}
    return {"mark": whole, "rows": rows, "more": len(listed) - len(rows), "edits": edits, "lines": lines,
            "withdrawn": {"mark": mark} if mark == ask.get("withdrawn") else {"mark": mark, "items": withdrawn}}
