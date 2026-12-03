"""r16 Needs you fixture: a prototype page with one card of each of the seven kinds, grouped by work, plus held and decided
questions (Running lines). Words from round15/needs-you/mock; pictures from its assets when that folder is on this Mac."""

from __future__ import annotations

import json
import os
import shutil
import struct
from pathlib import Path

ASSETS = Path(os.environ.get("PROTO_MOCK_ASSETS") or Path(__file__).parent / "mock-assets")  # the round-15 mock pictures, when given


def _pic(page: Path, name: str, width: int, b: str = "", cap: str = "", **kw) -> dict:
    src = ASSETS / name
    if not src.is_file():  # another Mac: a labelled placeholder of the same size
        return {"w": width, "h": int(width * 0.6), "ph": f"Picture: {b or cap}", "b": b, "cap": cap, **kw}
    (page / "assets").mkdir(exist_ok=True)
    shutil.copyfile(src, page / "assets" / name)
    w, h = struct.unpack(">II", src.read_bytes()[16:24])  # PNG IHDR
    return {"src": f"assets/{name}", "w": width, "h": round(h * width / w), "b": b, "cap": cap, **kw}


def _q(n, work, kind, prompt, options, rec=None, context="", card=None, **extra):
    return {"number": n, "work": work, "kind": kind, "prompt": prompt, "context": context, "recommendation": rec,
            "options": [{"id": i, "label": l, "consequence": c} for i, l, c in options], "card": card,
            "evidence": [{"label": work, "anchor": "s:" + work.lower().replace(" ", "-")}], **extra}


def questions(page: Path) -> list[dict]:
    P = lambda *a, **k: _pic(page, *a, **k)
    return [
        _q(39223, "Events from the website", "fact", "Which EventCreate page is Miami FastLanesGiving's?",
           [("none", "There is no page", "The post keeps the coming-soon link, 6 to 10 PM")],
           card={"ask": "Paste the link, or say in your words", "list": [["Website's Get Tickets", "goes nowhere"], ["Old-app post", "no link"],
                 ["About 20 likely page names", "only the Dec 12 Holiday Gala exists"]]}),
        _q(39224, "Events from the website", "fact", "What time is the Utah Charity Christmas Party on Saturday, Dec 19?",
           [("unknown", "Not known yet", "12:00 AM stays until the chapter sets it")],
           context="No EventCreate or website page gives a time, so the old-app post shows 12:00 AM.", card={"ask": "Time, or a link that has it"}),
        _q(39247, "Events from the website", "product", "When removing an event from the website fails, what should the red line say?",
           [("true", "\"Removing it didn't work. FLD stopped trying.\"", "true today")], rec="true",
           card={"pics": [P("8ef16934b993-website-failed-light-390.png", 200, b="Today", cap="event page, phone width")],
                 "scn": [["Who", "HQ staff editing an upcoming event"], ["When", "Removing it from the website fails and is parked"]],
                 "kv": [["What FLD does", "Stops trying. Today's words say it keeps trying, which is wrong."],
                        ["Who is told", "Nobody yet: no alert to HQ exists in this build.", "bad"],
                        ["Shows on", "Upcoming events only, not the day-of or ended overview."]],
                 "rules": {"label": "Your rules:", "chips": ["Words say only what really happens", "Members don't see this"]}}),
        _q(39231, "Sign-in", "look", "Put in the three iPhone sign-in and sign-out fixes?",
           [("ok", "Approve", "goes in once it passes the check against today's app"), ("back", "Send back", "Say what is wrong")], rec="ok",
           card={"pics": [P("8560bc98b62b-chrome-390-side-by-side.png", 238, b="Today", cap="a storage error, then signed out")],
                 "ba": {"rows": [["Signs in again, then the old sign-in is refused", "Signed out", "Stays signed in"],
                                 ["Signed out, with two-step sign-in on", "Chat not cleared", "Chat cleared"]],
                        "note": "Tested: fails on today's app, passes with the fixes."},
                 "checks": [{"ok": True, "t": "Fails on today's app"}, {"ok": True, "t": "Passes with the fixes"}]}),
        _q(39299, "Sign-in", "action", "Merge the sign-in slow-down?",
           [("merge", "Merge", "dev and staging first"), ("no", "Not yet", "Today's limits stay")], rec="merge",
           card={"steps": {"title": "Wait after each wrong code", "waits": [["1st", "2 s", 2], ["2nd", "4 s", 4], ["3rd", "8 s", 8], ["4th", "16 s", 16]],
                           "end": ["5th", "code stops working; ask for a new one"],
                           "cap": [["Members", "the same as today."], ["Staff passwords", "today no wait from us; now these same waits, never a lockout."], ["", "At most 15 wrong tries an hour."]]},
                 "kv": [["What happens", "It merges, then goes to dev and staging. Live waits for the next server deploy you approve."],
                        ["Screens", "None change. Server only.", "neutral"], ["Undo", "Yes, until you approve the deploy."],
                        ["Checked first", "Full server check passed, Nov 24 09:41 UTC.", "good"],
                        ["Goal met?", "Partly. Left: a staff password typed straight into the sign-in service skips the count; a worker brings you a plan for it as its own card."]]}),
        _q(39305, "Sign-in", "plan", "Build the sign-in slow-down as planned?",
           [("build", "Build it", "the 2 to 16 second version is dropped"), ("change", "Change it", "Say which wait or words")], rec="build",
           card={"rules": {"label": "Your goal:", "chips": ["\"these are not acceptable timings … front-end as well as the backend\""]},
                 "tvp": {"today": {"h": "Built last week, not shipped", "t": "Waits of 2 to 16 seconds: about 360 guesses a day. No countdown in the apps."},
                         "plan": {"h": "Plan", "t": "5 free tries, then 1, 2, 4, 8, 15, 30, then 60 minutes. Every screen counts down and keeps the wait after a reload."}},
                 "kv": [["Based on", "The US government's sign-in standard and the main web security checklists."],
                        ["Cost", "About four times last week's server-only build: my estimate, because it adds the website, iPhone and Android screens."],
                        ["It worked when", "Each state is checked on the website, iPhone and Android before shipping."]]}),
        _q(39019, "Server speed", "agent_rule", "Let server requests reuse a few database connections instead of opening a new one each time?",
           [("yes", "Add it", "same branch, same tests"), ("no", "No", "Carry on without it")], rec="yes",
           card={"nums": [{"k": "Database trips per request", "from": "12.3", "to": "9.2", "n": "built and tested already"},
                          {"k": "Live location answer, 10× busiest day", "from": "2.0 s", "to": "0.025 s", "n": "95 of 100 requests"},
                          {"k": "Cost", "to": "$0", "n": "included in the database plan"}],
                 "kv": [["What it affects", "Every server request reuses the same few connections."], ["Applies to", "The FastLane Drive server only."],
                        ["Tested", "On one test Mac. Nothing on dev, staging or live until you approve the merge."]]}),
        _q(39232, "Private messages", "pick_look", "Should the iPhone use Android's words when private message setup fails?",
           [("android", "1 · Android's words", "one iPhone line changes, next iPhone merge"), ("both", "2 · Keep both", "The phones keep different words")], rec="android",
           card={"pics": [P("99d1ecf39560-settings-390x844.png", 160, b="1 · Both phones, from now", cap="iPhone, already in one case", ring=True),
                          {"w": 260, "h": 120, "ph": "\"Private-message setup couldn't finish. Please try again.\"", "b": "2 · iPhone today", "cap": "words only, no screenshot"}]}),
        _q(39269, "Private messages", "look", "Ship the private-message recovery key fixes on iPhone and Android?",
           [("ok", "Approve", "ships once each phone's checks pass"), ("back", "Send back", "Say which row")], rec="ok",
           context="No new screens or words. Your rule holds: only your own tap may delete or replace recovery data.",
           card={"pics": [P("f4631595117f-card.png", 700, cap="What each member sees, today and fixed, both phones")]}),
        _q(39253, "New members for Palm Springs", "fact", "What is the full name of the first new Palm Springs member you sent?",
           [("leave", "Leave it", "Until the member changes it")],
           context="The team email gave only an address and a first name. The booking and invitation don't depend on it.", card={"ask": "Full name"}),
        # Running lines: held (failed its own check) and decided without him (his rules settle it)
        _q(39146, "Private messages", "pick_look", "Website Settings, new key still on screen: how should \"Start private messages again\" look?",
           [("ready", "2 · Ready, asks first", ""), ("grey", "1 · Greyed, as built", "")], rec="ready",
           held={"title": "\"Start private messages again\" with a new key on screen: not sent to you.",
                 "text": "What appears after a tap in picture 2 isn't drawn yet. It is drawn first; then this card comes to you.", "step": "Show it to me now"}),
        _q(39020, "Server speed", "agent_rule", "Reuse database connections on the token path too?", [("yes", "Yes", "")], rec="yes",
           decided={"title": "Server requests now reuse a few database connections instead of opening a new one each time.",
                    "text": "Free; nothing goes live until you approve the merge.", "step": "Take it out"}),
        _q(39248, "Events from the website", "fact", "How tall is the knife block?", [],
           decided={"title": "Knife block size: estimated, not asked.", "text": "From the store photos it is about 22 to 27 cm tall; the size check passes within 12%.",
                    "quote": "i don't have the actual measurements … we can use visual context to estimate the scale", "step": "Measure it instead"}),
    ]


def make(root: Path, slug: str = "fld-fixture") -> Path:
    page = Path(root) / "reviews" / slug
    (page / "versions").mkdir(parents=True, exist_ok=True)
    qs = questions(page)
    anchors, works = {}, []
    for i, dr in enumerate(qs):
        n = dr.pop("number")
        dr = {k: v for k, v in dr.items() if v is not None}
        if dr["work"] not in works:
            works.append(dr["work"])
        anchors.setdefault(f"d:q{n}", []).append({
            "id": f"c{n}", "number": n, "anchor_id": f"d:q{n}", "version": "v1", "status": "open", "author": "agent:fixture",
            "created_at": f"2026-11-26T05:{10 + i:02d}:00Z", "text": dr["prompt"], "decision_request": dr})
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": anchors, "archived": {}}))
    secs = "".join(f'<section data-anchor-id="s:{w.lower().replace(" ", "-")}"><h2>{w}</h2><p>The agent\'s notes on {w.lower()}.</p></section>' for w in works)
    html = f"<html><body><main>{secs}</main></body></html>"
    (page / "versions" / "v1.html").write_text(html)
    (page / "current.html").write_text(html)
    (page / "current.meta.json").write_text(json.dumps({"ui": "proto", "current": "v1", "name": "FastLane Drive (fixture)",
                                                         "history": [{"version": "v1", "ts": "2026-11-26T05:59:00Z"}]}))
    # the 390 phone frame for shots and the phone check: same origin, so the check can read inside it
    (page / "phone.html").write_text('<!doctype html><meta charset="utf-8"><body style="margin:0;background:#888">'
                                     '<iframe id="ph" style="width:390px;height:844px;border:0;display:block;background:#fff"></iframe>'
                                     '<script>document.getElementById("ph").src = decodeURIComponent(location.hash.slice(1));</script>')
    return page
