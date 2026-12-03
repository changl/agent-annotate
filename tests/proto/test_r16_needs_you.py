"""r16 Needs you (round15/needs-you, his #176-#178): only what waits on him, grouped by work with a plain-list setting, the seven
card kinds, a words box on every card whose words go with any choice, drafts kept on the server as he types, and the Running
log lines. The browser tests drive system Chrome over the sandboxed fixture page (r16_fixture.py); skipped without Chrome."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_annotate.proto_data import drafts

HERE = Path(__file__).parent
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))


def test_server_drafts_newer_write_wins_and_a_send_leaves_a_tombstone(tmp_path):
    drafts.save(tmp_path, {"q1": {"words": "first"}}, 10)
    drafts.save(tmp_path, {"q1": {"words": "late and older"}}, 5)  # a slow request never puts back older words
    assert drafts.build(tmp_path)["drafts"]["q1"] == {"d": {"words": "first"}, "t": 10}
    drafts.save(tmp_path, {"q1": None}, 11)  # sent: another device's older copy is dropped too
    assert drafts.build(tmp_path)["drafts"]["q1"] == {"d": None, "t": 11}
    with pytest.raises(ValueError):
        drafts.save(tmp_path, {"q1": "not an object"}, 12)
    assert not list(tmp_path.glob("*.tmp"))


def test_drafts_post_is_the_prototypes_only():
    src = (HERE.parent.parent / "src/agent_annotate/sync_server.py").read_text()
    assert 'if route_path == "/proto/drafts" and self._is_proto():' in src


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_fixture import make
    from r16_serve import start, still_running
    box = tmp_path_factory.mktemp("r16")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        page = make(box)
        still_running(mp.setattr)
        httpd = start(page, 0, box)
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        run = lambda mode: json.loads(subprocess.run(env={**os.environ, "CHROME": str(CHROME)}, args=["node", str(HERE / "r16_browser.mjs"), base, mode], capture_output=True,
                                                     text=True, timeout=240).stdout.strip().splitlines()[-1])
        yield page, run
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture(scope="module")
def check(site):
    out = site[1]("check")
    assert "error" not in out, out.get("error")
    return out


def test_each_card_kind_renders_with_its_quiet_label_and_a_words_box(check):
    assert check["kinds"] == ["action", "agent_rule", "fact", "look", "pick_look", "plan", "product"]
    assert set(check["tags"]) == {"Approve what you see", "Allow an action", "Set how the server runs", "Decide how it behaves",
                                  "Only you know", "Pick one", "Approve a plan before work"}
    assert check["cards"] == check["boxes"] == 10  # his #178: every card takes his own words


def test_only_what_waits_on_him_grouped_by_work_with_the_plain_list_setting(check):
    assert not {"c39146", "c39020", "c39248"} & set(check["shown"])  # held and decided: Running lines
    assert check["order"] == "Oldest first; questions about the same work sit together."
    assert check["groups"] == ["Server speed", "Events from the website", "Sign-in", "Private messages", "New members for Palm Springs"]
    assert check["plainOrder"] == sorted(check["plainOrder"])


def test_running_log_lines_each_with_one_step_in_and_no_count_on_the_tab(check):
    assert check["runlog"]["lines"] == 3
    assert check["runlog"]["steps"] == ["Show it to me now", "Take it out", "Measure it instead"]
    assert check["runlog"]["runChip"] == "none"


def test_no_sideways_scroll_at_390(check):
    ph = check["phone"]
    assert ph["cards"] == 10 and ph["scrollW"] <= ph["clientW"] == 390, ph
    assert ph["over"] == [] and ph["setAsideLabels"], ph


@pytest.fixture(scope="module")
def flow(site):
    out = site[1]("flow")
    assert "error" not in out, {k: v for k, v in out.items() if k in ("error", "sending")}
    rounds = [json.loads(x) for x in (site[0] / "rounds.ndjson").read_text().splitlines() if x.strip()]
    return out, {a["comment_id"]: a for r in rounds for a in r.get("answers", [])}


def test_words_plus_choice_send_both(flow):
    out, sent = flow
    a = sent["c39299"]
    assert a["verdict"] == "select" and "Merge" in a["text"] and "Merge, and tell staff before it goes live." in a["text"]
    assert "Merge + “Merge, and tell staff before it goes live.”" in out["sheet"]  # the Send list shows his words whole


def test_words_alone_send(flow):
    out, sent = flow
    assert sent["c39224"]["verdict"] == "comment" and sent["c39224"]["text"] == "It starts at 7 PM."
    assert "in words: “It starts at 7 PM.”" in out["sheet"]


def test_reload_and_another_device_keep_a_draft_and_it_shows_saved(flow):
    out, _ = flow
    assert all(m.startswith("Saved") for m in out["marks"]) and len(out["marks"]) == 2
    assert out["server"]["c39299"]["d"]["words"] == "Merge, and tell staff before it goes live."
    assert out["reload"] == {"words": "Merge, and tell staff before it goes live.", "pick": True, "alone": "It starts at 7 PM."}
    assert out["device2"] == out["reload"]  # a new browser profile: only the server had it


def test_after_send_the_cards_leave_and_the_server_drafts_are_cleared(flow):
    out, _ = flow
    assert not {"c39299", "c39224"} & set(out["after"]["cards"])
    assert out["after"]["server"]["c39299"]["d"] is None and out["after"]["server"]["c39224"]["d"] is None
