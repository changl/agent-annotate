"""r16 fix (round16/spec-needs-you-fix.md): Needs you without its old bar, each thing it held where round15's proposal puts it;
a card's kind read from the card when the agent posts none (no label rather than a wrong one); an ask fence's `kind:` line;
the project picker's "N need you"."""

import json

import pytest
from test_fix14_frame import WEB, grab, node
from test_r16_needs_you import site  # noqa: F401  the sandboxed fixture page and its browser

from agent_annotate.pagegen import parse_ask
from agent_annotate.proto_data.questions import ask_kind

QJS = (WEB / "questions.js").read_text()

# FastLane Drive's real cards (round15/needs-you/page-cards.json), with and without pictures in their evidence
REAL = [
    ("Should these iPhone sign-in and sign-out fixes go in, as shown per member situation?", ["Yes, as in the table", "Not yet"]),
    ("Should the iPhone use the same words as Android when private message setup fails?", ["Yes, use Android's words", "Keep both as they are"]),
    ("Should browser Google and Apple sign-in give every refused person the same answer?", ["Approve", "Hold"]),
    ("Should the private-message recovery key fixes ship on iPhone and Android as in the table?", ["Yes, as in the table", "Change something"]),
    ("May we build the sign-in slow-down as planned?", ["Yes, build it as shown", "Change the timings or words"]),
    ("Which header should the event page use?", ["Photo on top", "Title on top", "Map on top"]),
    ("What time does the party start?", []),
]


def test_a_card_without_a_kind_is_read_from_the_card_or_gets_no_label(tmp_path):
    code = grab(QJS, "const GOQ =", "? 'pick_look' : '';\n  }")
    out = tmp_path / "out.json"
    node(tmp_path, f"""
const ASK = {{look: 1, action: 1, agent_rule: 1, product: 1, fact: 1, pick_look: 1, plan: 1}};
let DOC = null, PICS = false; const evImgs = () => PICS ? [1] : [];
{code}
const REAL = {json.dumps(REAL)}, q = ([p, o], x) => ({{prompt: p, options: o.map(label => ({{label}})), ...x}});
const all = () => REAL.map(r => kindOf(q(r)));
const r = {{before: all()}}; DOC = {{}}; r.noPics = all(); PICS = true; r.pics = all();
r.posted = kindOf(q(REAL[1], {{kind: 'product'}})); r.bogus = kindOf(q(REAL[1], {{kind: 'nonsense'}}));
r.card = kindOf(q(REAL[0], {{card: {{pics: [{{}}]}}}}));
require('fs').writeFileSync({json.dumps(str(out))}, JSON.stringify(r));
""")
    r = json.loads(out.read_text())
    # the document not read yet: only what needs no pictures is named
    assert r["before"] == ["", "", "", "", "", "", "fact"]
    # "Should … go in / ship" with go and not-yet choices: an action, or what you see with pictures; yes/no without go-in: no label
    assert r["noPics"] == ["action", "", "", "action", "", "", "fact"]
    assert r["pics"] == ["look", "", "", "look", "", "pick_look", "fact"]
    assert r["posted"] == "product" and r["bogus"] == "" and r["card"] == "look"


def test_no_kind_draws_no_label():
    assert "${k ? `<div class=\"tag\">${ASK[k]}</div>` : ''}" in QJS and "...(ORDER[k] || [])" in QJS


def test_an_ask_fence_sets_the_kind_with_a_kind_line():
    card = parse_ask("Merge the sign-in slow-down?\nkind: action\nDev and staging first.\n+ Merge: goes to dev\n- Not yet: stays")
    dr = card["decision_request"] if "decision_request" in card else card
    assert ask_kind(dr) == ("action", "Dev and staging first.")
    assert ask_kind({"context": "Pick the kind: of header you like"}) == (None, "Pick the kind: of header you like")
    assert ask_kind({"kind": "plan", "context": "kind: look"}) == ("plan", "kind: look")  # a posted kind wins
    assert ask_kind({"kind": "nonsense", "context": "Before. kind: pick_look"}) == ("pick_look", "Before.")


def test_the_reader_passes_the_fence_kind_and_its_context_without_the_line():
    src = (WEB.parent.parent / "proto_data/questions.py").read_text()
    assert "ev, (ak, actx) = dr.get(\"evidence\") or [], ask_kind(dr)" in src
    assert '"context": _mask(actx)' in src and '**({"kind": ak} if ak else {})' in src


@pytest.fixture(scope="module")
def fix(site):  # noqa: F811
    out = site[1]("fix")
    assert "error" not in out, out.get("error")
    return out


def test_needs_you_has_no_bar_and_one_send(fix):
    ny = fix["ny"]
    assert not ny["bar"] and ny["sends"] == 0 and not ny["gen"]
    assert fix["send"]["buttons"] >= 1 and ny["plainRow"]


def test_general_feedback_is_note_in_the_top_bar_on_any_tab(fix):
    assert fix["ny"]["note"] == "Note"
    assert fix["send"]["gen"] == "Please keep the same tests for the next round."  # it heads the next Send
    assert fix["noteOver"] == {"words": "Please keep the same tests for the next round.", "tab": "#reference"}


def test_the_decided_count_heads_the_send_list(fix):
    assert " decided" in fix["send"]["dec"] and " of " in fix["send"]["dec"]


def test_document_and_views_open_from_reference(fix):
    assert fix["ref"] == ["Document", "Cards only"]
    assert fix["doc"]["hash"].startswith("#questions") and fix["doc"]["back"]


def test_the_filters_open_from_history(fix):
    labels = fix["hist"]
    assert [x.split(" ")[0] for x in labels] == ["Waiting", "Answer", "To", "Sent", "Closed"]
    assert fix["filter"]["view"] and fix["filter"]["hash"].startswith("#questions")


def test_the_picker_says_need_you(fix):
    assert fix["ny"]["picker"].endswith(" need you")
    frame = (WEB / "frame.js").read_text()
    assert "questions waiting'" not in frame and frame.count(".toLocaleString()} need you") == 3


def test_phone_390_keeps_note_and_no_bar(fix):
    ph = fix["phone"]
    assert not ph["bar"] and ph["note"] and ph["plainRow"] and ph["scrollW"] <= ph["clientW"] == 390, ph


def test_posted_kinds_still_label_every_card(fix):
    assert all(fix["kinds"].values()), fix["kinds"]
