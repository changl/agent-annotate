#!/usr/bin/env python3
"""Overhead gates (round 21): one pass/fail line per gate, zero model tokens.

    python scripts/bench_budget.py --json NEW.json
    python scripts/gate_overhead.py --budget NEW.json [--baseline bench/budget-2.40.1.json]
                                    [--pages PAGES_ROOT --since 2026-MM-DD] [--orch ORCH.json ...]

--budget    output of `scripts/bench_budget.py --json` on the step's branch
--baseline  the same file for 2.40.1 (default: bench/budget-2.40.1.json)
--pages     a folder of page stores (comments.json, .cold/, rounds.ndjson); the reviewer's side, and the new view's
            meters (INFO lines: median seconds from a card's first sight to his answer, clicks and keys per decision,
            for the window and for each page that has any)
--orch      `scripts/orch_cost.py SESSION --json` receipts from a soak or a sandbox run

Limits are 2.40.1's numbers (18 Nov - 2 Dec 2026), except G1 (the session-start guide): 2.40.2's tokens
and words. Exit 1 when any gate fails.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TODAY = {  # 2.40.1, 18 Nov - 2 Dec 2026
    "session_start_tokens": 625,           # G1: 2.40.2's SKILL.md (bench_budget, chars/4), card #188
    "guide_words": 397,                    # G1: words in 2.40.2's SKILL.md; every step is net zero or fewer
    "small_round_tokens_3": 135,           # bench_budget, 3 answers
    "small_round_commands": 3,
    "words_per_decision_mean": 23.7,       # pages_metrics on the 2 Dec copies, since 2026-11-18
    "one_click_share_min": 0.49,
    "card_records_per_answer": 10.3,
    "sendback_share": 0.34,
    "annotate_cost_share": 0.063,          # orch_cost, weighted over 9 owner sessions
}
ACTIONS = ("read_one_round", "resolve_a_round", "publish_small_update", "ask", "claim")


def budget_gates(new, base):
    out = []
    n3 = next(r for r in new if r["answers"] == 3)["measured"]
    b3 = next(r for r in base if r["answers"] == 3)["measured"] if base else None
    start = n3["session_start"]
    out.append((f"session-start guide tokens <= 2.40.2 ({TODAY['session_start_tokens']})",
                start["tokens"] <= TODAY["session_start_tokens"], start["tokens"]))
    if "skill_words" in start:  # bench_budget before round 21 did not count words
        out.append((f"guide words <= 2.40.2 ({TODAY['guide_words']})", start["skill_words"] <= TODAY["guide_words"],
                    start["skill_words"]))
    lim = b3["small_round"]["tokens"] if b3 else TODAY["small_round_tokens_3"]
    out.append((f"tokens per small round <= today ({lim})", n3["small_round"]["tokens"] <= lim, n3["small_round"]["tokens"]))
    out.append(("commands per small round <= 3", n3["small_round"]["commands"] <= TODAY["small_round_commands"],
                n3["small_round"]["commands"]))
    if "empty_poll" in n3:  # bench_budget before round 21 did not poll an empty inbox
        out.append(("empty inbox --unread prints nothing", n3["empty_poll"]["tokens"] == 0, n3["empty_poll"]["tokens"]))
    for a in ACTIONS if b3 else ():
        out.append((f"{a} tokens <= today ({b3[a]['tokens']})", n3[a]["tokens"] <= b3[a]["tokens"], n3[a]["tokens"]))
    return out


def page_gates(root, since):
    sys.path.insert(0, str(HERE))
    import pages_metrics
    m = pages_metrics.measure(root, since)
    w, c = round(m["words_mean"], 1), round(m["one_click"], 2)
    r, s = round(m["records_per_answer"], 1), round(m["sendback"], 2)
    # the new view's meters (decision.meter): reported, not gated, until classic has a number to compare (it records none)
    meter = lambda where, x: (f"{where}: {x['metered']} metered answers; median s open to answer, clicks and keys per decision",  # noqa: E731
                              None, f"{x['open_to_answer_s']} s, {x['clicks']} clicks, {x['keys']} keys")
    return [  # compared at the precision the limits are stated in
        (f"his words per decision < today ({TODAY['words_per_decision_mean']})", w < TODAY["words_per_decision_mean"], w),
        (f"one-click share >= today ({TODAY['one_click_share_min']})", c >= TODAY["one_click_share_min"], c),
        (f"card records per answer <= today ({TODAY['card_records_per_answer']})", r <= TODAY["card_records_per_answer"], r),
        (f"send-back share <= today ({TODAY['sendback_share']})", s <= TODAY["sendback_share"], s),
        meter(f"window since {since}", m["meters"]),
    ] + [meter(page, x) for page, x in sorted(m["meters_by_page"].items())]


def orch_gates(paths):
    cost = share = 0.0
    for p in paths:
        r = json.loads(Path(p).read_text())
        cost += r.get("est_usd") or 0
        share += ((r.get("annotate") or {}).get("total") or {}).get("usd") or 0
    frac = round(share / cost, 3) if cost else 0
    return [(f"annotate share of coordinator cost <= today ({TODAY['annotate_cost_share']})",
             frac <= TODAY["annotate_cost_share"], frac)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget")
    ap.add_argument("--baseline", default=str(HERE.parent / "bench" / "budget-2.40.1.json"))
    ap.add_argument("--pages")
    ap.add_argument("--since", default="2026-11-18")
    ap.add_argument("--orch", nargs="*", default=[])
    a = ap.parse_args(argv)
    gates = []
    if a.budget:
        base = json.loads(Path(a.baseline).read_text()) if Path(a.baseline).exists() else None
        gates += budget_gates(json.loads(Path(a.budget).read_text()), base)
    if a.pages:
        gates += page_gates(a.pages, a.since)
    if a.orch:
        gates += orch_gates(a.orch)
    for name, ok, val in gates:
        print(f"{'INFO' if ok is None else 'PASS' if ok else 'FAIL'}  {name}: {val}")
    return 0 if all(ok is not False for _, ok, _ in gates) else 1


if __name__ == "__main__":
    sys.exit(main())
