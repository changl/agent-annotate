"""The reviewer's side of page decisions from page stores, for gate_overhead.py --pages.

measure(root, since) -> answers, words_mean, one_click, sendback, records_per_answer, meters, meters_by_page
An option click stores the option's label, so it counts 0 words. Send-back uses round 14's
rules (copied below from the round14 rounds.py analysis). Needs agent_annotate importable.
"""
import collections
import glob
import json
import os
import re
import statistics
import sys

from agent_annotate import eval as ev

SEND_BACK_OPTION = re.compile(r"another round|not yet|redo|revise|rework|try again|send (it )?back|"
                              r"more (info|context|detail)|show me|change (it|this)|start over|neither|"
                              r"none of (these|the)", re.I)
APPROVAL_WORDS = re.compile(r"^\W*(yes|yep|yeah|ok(ay)?|approved?|go( ahead)?|looks good|lgtm|agreed?|"
                            r"sounds good|build it|proceed|do it|ship it|accept(ed)?|confirmed?|correct|"
                            r"that works|fine|perfect|great|good|sure|both|keep|leave it|option)\b", re.I)
SEND_BACK_WORDS = re.compile(r"\?|not sure|don't understand|do not understand|confus|unclear|what (is|does|do)|"
                             r"why|instead|but |however|wrong|not what|again|still|missing|more context|"
                             r"explain|rather|redo|should (be|have)|needs? to|i want|i'd like|please|"
                             r"isn't|doesn't|not (working|done|fixed)|broken", re.I)


def request_of(c):
    return c.get("decision_request") or (c.get("withdrawn") or {}).get("decision_request")


def answers_of(c, rounds_by_comment):
    out, seen = [], set()
    for d in list(c.get("decision_history") or []) + [c.get("decision") or {}]:
        if not isinstance(d, dict) or not d.get("verdict") or d.get("inherited") or d.get("discarded"):
            continue
        if d.get("round_pending") or ev.is_agent(d.get("by") or ""):
            continue
        key = (d.get("verdict"), (d.get("text") or "")[:200])
        if key in seen:
            continue
        seen.add(key)
        out.append({"verdict": d["verdict"], "text": d.get("text") or "", "option_id": d.get("option_id"),
                    "ts": d.get("ts"), "meter": d.get("meter")})
    for a in rounds_by_comment.get(c.get("id"), []):
        key = (a.get("verdict"), (a.get("text") or "")[:200])
        if a.get("verdict") and key not in seen:
            seen.add(key)
            out.append({"verdict": a["verdict"], "text": a.get("text") or "", "option_id": a.get("option_id"),
                        "ts": a.get("ts")})
    return out


def option_label(c, option_id):
    for o in (request_of(c) or {}).get("options") or []:
        if o.get("id") == option_id:
            return o.get("label") or option_id
    return option_id or ""


def is_choice_finish(c, a):
    if a["verdict"] in ("accept", "reject"):
        return True
    if a["verdict"] == "select" or a.get("option_id"):
        return not SEND_BACK_OPTION.search(option_label(c, a.get("option_id")) + " " + (a.get("text") or ""))
    return ev.VERDICT_ALIAS.get(a["verdict"], a["verdict"]) == "accept"


def is_word_finish(text):
    t = (text or "").strip()
    if not t:
        return True
    if len(t) <= 60 and not SEND_BACK_WORDS.search(t):
        return True
    return bool(APPROVAL_WORDS.match(t)) and len(t) <= 160 and not SEND_BACK_WORDS.search(t[:160])


def _load(page):
    comments, seen = [], set()
    for f in [os.path.join(page, "comments.json")] + sorted(glob.glob(os.path.join(page, ".cold", "*.json"))):
        try:
            with open(f) as fh:
                store = json.load(fh)
        except Exception:
            continue
        for c, _ in ev.iter_comments(store):
            if c.get("id") not in seen:
                seen.add(c.get("id"))
                comments.append(c)
    rounds = []
    p = os.path.join(page, "rounds.ndjson")
    if os.path.exists(p):
        with open(p) as fh:
            for line in fh:
                try:
                    rounds.append(json.loads(line))
                except ValueError:
                    pass
    return comments, rounds


def meters(answers):
    """Round 21 meters (the new view's decision.meter): median seconds from a card's first sight to his answer, and his
    mean clicks and keys per decision, over the answers that carry one."""
    m = [a["meter"] for a in answers if isinstance(a.get("meter"), dict)]
    secs = [max(0.0, (ev.parse_ts(x["answered_at"]) - ev.parse_ts(x["opened_at"])).total_seconds()) for x in m]
    n = len(m) or 1
    return {"metered": len(m), "open_to_answer_s": round(statistics.median(secs), 1) if secs else None,
            "clicks": round(sum(x["clicks"] for x in m) / n, 2) if m else None,
            "keys": round(sum(x["keys"] for x in m) / n, 2) if m else None}


def measure(root, since):
    answers, records, pages = [], 0, {}
    for cj in glob.glob(os.path.join(root, "**", "comments.json"), recursive=True):
        page_answers = []
        comments, rounds = _load(os.path.dirname(cj))
        rbc = collections.defaultdict(list)
        for rd in rounds:
            for a in rd.get("answers") or []:
                if not ev.is_agent(a.get("by") or rd.get("by") or ""):
                    rbc[a.get("comment_id")].append({**a, "ts": a.get("ts") or rd.get("ts")})
        for c in comments:
            req = request_of(c)
            if not (req and ev.is_agent(c.get("author") or "")):
                continue
            if (c.get("created_at") or "") >= since:
                records += 1
            labels = {re.sub(r"\W+", " ", (o.get("label") or "")).strip().lower()
                      for o in req.get("options") or [] if isinstance(o, dict)}
            for a in answers_of(c, rbc):
                if (a.get("ts") or "") < since:
                    continue
                t = a.get("text") or ""
                bare = re.sub(r"\W+", " ", re.sub(r"^\s*[A-Z][.)]\s+", "", t)).strip().lower()
                click = not bare or bare in labels or bare in ("accept", "reject", "approve", "approved")
                page_answers.append({"words": 0 if click else len(re.findall(r"\w+", t)), "click": click,
                                     "sendback": not is_choice_finish(c, a) and not is_word_finish("" if click else t),
                                     "meter": a.get("meter")})
        answers += page_answers
        if any(a["meter"] for a in page_answers):
            pages[os.path.relpath(os.path.dirname(cj), root)] = meters(page_answers)
    n = len(answers) or 1
    return {"answers": len(answers), "words_mean": sum(a["words"] for a in answers) / n,
            "one_click": sum(a["click"] for a in answers) / n, "sendback": sum(a["sendback"] for a in answers) / n,
            "records_per_answer": records / n, "meters": meters(answers), "meters_by_page": pages}


if __name__ == "__main__":
    print(json.dumps(measure(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "2026-11-18"), indent=1))
