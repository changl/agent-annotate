"""Pre-write card refusals and actionable authoring warnings."""

import re
from difflib import get_close_matches
from html.parser import HTMLParser


def page_anchors(markup: str) -> set[str]:
    anchors = set()

    class Walk(HTMLParser):
        def handle_starttag(self, tag, attrs):
            anchor = dict(attrs).get("data-anchor-id")
            if anchor:
                anchors.add(anchor)

    Walk().feed(markup)
    return anchors


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# What the reviewer can check: a picture, a file or run link, test output (a code or details block).
_PROOF_TAGS = {"img", "video", "pre", "details"}


def proof_anchors(markup: str) -> set[str]:
    """Anchors whose content holds a picture, a link to a file or run, or test output."""
    found: set[str] = set()
    stack: list[tuple[str, str | None]] = []

    class Walk(HTMLParser):
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            anchor = values.get("data-anchor-id")
            if tag in _PROOF_TAGS or (tag == "a" and values.get("href")) or (anchor or "").startswith(("fig:", "cmp:")):
                found.update(a for _, a in stack if a)
                if anchor:
                    found.add(anchor)
            if tag not in _VOID:
                stack.append((tag, anchor))

        def handle_endtag(self, tag):
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    del stack[i:]
                    break

    Walk().feed(markup)
    return found


# Work approvals (part C step 6); a rule, plan or fact question is not one.
_APPROVAL = re.compile(r"^\s*(?:#\d+\s+)?(?:approve|ship|merge|release|deploy)\b", re.I)


def card_refusal(card: dict, anchors: set[str], proof: set[str] | None = None) -> str | None:
    """Reject bulk approvals, missing or nonexistent evidence targets, and (with `proof`)
    an approval card that cites no picture, file or test output."""
    request = card.get("decision_request")
    if not isinstance(request, dict):
        return None
    texts = [str(request.get("prompt") or "")]
    for option in request.get("options") or []:
        if isinstance(option, dict):
            texts.extend(str(option.get(key) or "") for key in ("id", "label"))
        else:
            texts.append(str(option))
    # ponytail: explicit approval language only; extend from real missed examples.
    if any(re.search(r"\b(?:accept|approve|confirm)[\s_-]+(?:(?:these|those|them)\s+)?(?:all|both)\b", text, re.I)
           for text in texts):
        return "asks to approve several items at once · fix: ask one decision per card"
    action = r"\b(?:accept|approve|confirm)\b"
    counted = r"(?:[2-9]|[1-9][0-9]+)\s+(?:items|recommendations|rows)\b"
    if (any(re.search(action + r"\s+(?:(?:the|these|those|following|remaining|proposed)\s+){0,2}" + counted, text, re.I)
            for text in texts)
            or (re.search(action, texts[0], re.I) and any(
                re.fullmatch(r"\s*(?:all\s+)?" + counted + r"[.?!]?\s*", text, re.I) for text in texts[1:]))):
        return "asks to approve several items at once · fix: ask one decision per card"
    evidence = request.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        return "cites no evidence; it needs at least one anchor from the target version · fix: cite an anchor on this page"
    for item in evidence:
        anchor = item.get("anchor") if isinstance(item, dict) else None
        if (not isinstance(anchor, str) or anchor not in anchors
                or (anchor == card.get("anchor_id") and anchor.startswith("d:"))):
            candidates = sorted(a for a in anchors if not a.startswith("d:"))
            closest = get_close_matches(str(anchor or ""), candidates, n=3, cutoff=0.2)
            fix = "cite one of " + ", ".join(closest) if closest else "cite an anchor on this page"
            if anchor in anchors:
                return f"cites its own card {anchor}, not visible content · fix: {fix}"
            return f"cites {anchor}, not on this page · fix: {fix}"
    if proof is not None and _APPROVAL.match(texts[0]) and not any(
            isinstance(item, dict) and item.get("anchor") in proof for item in evidence):
        return ("asks for an approval with nothing to check · fix: put the picture, the file link or the test "
                "output in the section it cites")
    return None


def _words(text) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if len(w) > 2 and w not in _STOP}


_STOP = {"the", "and", "for", "this", "that", "with", "from", "into", "are", "was", "you", "your", "our",
         "should", "will", "can", "now", "all", "its", "not", "any", "has", "have", "does", "but", "one"}


def closest_answer(prompt: str, answers, threshold: float = 0.6) -> dict | None:
    """His latest earlier answer whose question shares at least `threshold` of its words (Jaccard) with `prompt`."""
    want = _words(prompt)
    best, best_key = None, None
    for answer in answers:
        got = _words(answer.get("prompt"))
        if not want or not got:
            continue
        key = (len(want & got) / len(want | got), str(answer.get("ts") or ""))  # closest, then latest
        if key[0] >= threshold and (best_key is None or key > best_key):
            best, best_key = answer, key
    return best


def earlier_line(label: str, answer: dict) -> str:
    """One line for the agent: what he answered before to the closest question."""
    words = " ".join(str(answer.get("text") or "").split())
    words = words if len(words) <= 120 else words[:119].rstrip() + "…"
    number = answer.get("number")
    prompt = " ".join(str(answer.get("prompt") or "").split())[:80]
    where = f" as #{number}" if isinstance(number, int) else ""
    when = f" on {str(answer['ts'])[:10]}" if answer.get("ts") else ""
    said = f"{answer.get('verdict') or 'comment'}" + (f": {words}" if words else "")
    return f'WARN {label} answered before{where}{when}: "{prompt}" → {said} · withdraw the card if that settles it'


def decision_warnings(request: dict) -> list[str]:
    options = request.get("options") or []
    ids = [o.get("id") if isinstance(o, dict) else o for o in options]
    prompt = str(request.get("prompt") or "")
    warnings = []
    if re.search(r"(?:answer|reply|comment|type|write).{0,45}(?:option\s*(?:letter|number)|[123]\s*,\s*[123]|[ABC]\s*[/,]\s*[ABC])", prompt, re.I):
        warnings.append("Offer each choice in decision_request.options; the reviewer clicks a choice, then Finish review")
    if ids and all(i in ("comment", "changes") for i in ids) and re.search(r"\b(?:option|choose|which)\b", prompt, re.I):
        warnings.append("This choice card exposes only text input; put its actual choices in structured options")
    return warnings
