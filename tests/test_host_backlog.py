import datetime
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("host_backlog", Path(__file__).parents[1] / "scripts" / "host_backlog.py")
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)

NOW = datetime.datetime(2026, 11, 26, 8, 0, tzinfo=datetime.UTC)


def ago(minutes):
    return (NOW - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def no_real_perf_file(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "PERF", tmp_path / "perf-latest.json")  # never this Mac's real daily result
    monkeypatch.setattr(hb, "PERF_AGENT", tmp_path / "perf-agent.plist")


def test_windmill_perf_problems_pass_while_fresh_and_report_a_quiet_check():
    assert hb.windmill_perf(NOW) == {}  # never installed: nothing to say
    hb.PERF_AGENT.write_text("")
    os.utime(hb.PERF_AGENT, (NOW.timestamp() - 3600,) * 2)
    assert hb.windmill_perf(NOW) == {}  # installed an hour ago: its first run is not due yet
    os.utime(hb.PERF_AGENT, (NOW.timestamp() - 27 * 3600,) * 2)
    assert list(hb.windmill_perf(NOW)) == ["windmill:perf-quiet"]  # installed, never produced a result
    hb.PERF.write_text(json.dumps({"at": ago(60), "problems": {"windmill:cpu": "high"}}))
    assert hb.windmill_perf(NOW) == {"windmill:cpu": "high"}
    hb.PERF.write_text(json.dumps({"at": ago(27 * 60), "problems": {}}))
    assert list(hb.windmill_perf(NOW)) == ["windmill:perf-quiet"]
    for bad in ("{", json.dumps({"at": None, "problems": {}}), json.dumps({"at": 5, "problems": {}}),
                json.dumps({"at": ago(-600), "problems": {}}), json.dumps({"at": ago(60), "problems": ["x"]}),
                json.dumps({"at": ago(60), "problems": {"k": 1}})):
        hb.PERF.write_text(bad)
        assert list(hb.windmill_perf(NOW)) == ["windmill:perf-unreadable"], bad


def test_a_send_waits_until_a_later_send_is_read():
    journals = {
        "rebex/rebex": [{"state": "started", "created_at": ago(3000)}, {"state": "acknowledged", "created_at": ago(60)}],
        "reviews/a": [{"state": "acknowledged", "created_at": ago(90)}, {"state": "pending", "created_at": ago(45)},
                      {"state": "accepted", "created_at": ago(40)}],
        "reviews/b": [{"state": "started", "created_at": ago(10)}],
        "reviews/c": [{"state": "superseded", "created_at": ago(500)}],
    }
    assert list(hb.sends(journals, NOW)) == ["send:reviews/a"]
    assert "45 min" in hb.sends(journals, NOW)["send:reviews/a"]


def test_mail_flags_unread_coordinator_mail_and_open_questions_from_running_workers():
    def msg(i, minutes, **kw):
        return {"id": i, "created_at": ago(minutes), "run_id": "run_x", "read": 1, "type": "status",
                "to_handle": "run:run_x", "thread_id": None, **kw}
    mail = [
        msg("m1", 50, read=0),                                       # unread, old
        msg("m2", 5, read=0),                                        # unread, fresh
        msg("m3", 40, type="question", thread_id="m3", payload=json.dumps({"dispatchId": "ctx_live"})),
        msg("m4", 40, type="question", thread_id="m4", payload=json.dumps({"dispatchId": "ctx_gone"})),
        msg("m5", 40, type="question", thread_id="m5", payload=json.dumps({"dispatchId": "ctx_live"})),
        msg("r5", 35, to_handle="dispatch:ctx_live", thread_id="m5", from_handle="run:run_x"),  # the answer to m5
        # owner review of a276326: mail on the thread to another dispatch, or from the asker itself, answers nothing
        msg("m8", 40, type="question", thread_id="m8", payload=json.dumps({"dispatchId": "ctx_live"})),
        msg("r8", 35, to_handle="dispatch:ctx_other", thread_id="m8", from_handle="run:run_x"),
        msg("m9", 40, type="question", thread_id="m9", payload=json.dumps({"dispatchId": "ctx_live"})),
        msg("r9", 35, to_handle="dispatch:ctx_live", thread_id="m9", from_handle="dispatch:ctx_live"),
        msg("f3", 30, thread_id="m3"),                                 # the worker's own follow-up: not an answer
        msg("m6", 45, read=0, type="question", payload=json.dumps({"dispatchId": "ctx_live"})),  # unread question
        msg("m7", 45, read=0, type="escalation", payload=json.dumps({"dispatchId": "ctx_live"})),
    ]
    got = hb.orca_mail(mail, {"ctx_live": "run_x"}, {"run_x": "Rebex"}, NOW)
    assert sorted(got) == ["question:m3", "question:m8", "question:m9", "unread:m1", "unread:m6", "unread:m7"]
    # owner review of a276326: a question or escalation is never grouped with routine mail, so it carries no Run id
    assert got["unread:m6"] == "Orca mail to the coordinator of \"Rebex\" unread for 45 min (a worker's question)"
    assert got["unread:m7"] == "Orca mail to the coordinator of \"Rebex\" unread for 45 min (an escalation)"
    assert "Rebex" in got["question:m3"]
    # the stable Run id, after the title the host check cuts to 70 characters (agent-annotate-90ij review)
    assert got["unread:m1"] == 'Orca mail to the coordinator of "Rebex" unread for 50 min (Run run_x)'


def test_workers_flag_only_those_asking_for_action():
    workers = [{"dispatchId": "ctx_a", "runId": "run_x", "projection": {"attention": {"requiresAction": True,
                                                                                      "categories": ["permission"]}}},
               {"dispatchId": "ctx_b", "runId": "run_x", "projection": {"attention": {"requiresAction": False}}}]
    assert hb.orca_workers(workers, {"run_x": "FLD"}) == {"worker:ctx_a": 'An Orca worker in "FLD" is stuck: permission'}


def sample(mac, idle, minutes_ago=0.0, memory=60, cores=10, all_cores=10, load=1.0):
    """One Mac as `mac-admit --json` prints it."""
    at = (NOW - datetime.timedelta(minutes=minutes_ago)).isoformat()
    return {"target": mac, "cores": cores, "all_cores": all_cores,
            "sample": {"cpu_idle_percent": idle, "memory_free_percent": memory, "load_per_core": load,
                       "observed_at": at}}


def runs(observations, state=None, census=lambda macs: {}):
    """Feed successive mac-admit outputs through pressure(); returns each run's problems and the last state."""
    state, seen = state or {}, []
    for observed in observations:
        got, state = hb.pressure({o["target"]: hb.reading(o) for o in observed}, state, NOW, census)
        seen.append(got)
    return seen, state


OVER = "over its limits (80% CPU or memory, load 2.5 per core)"


def test_reading_keeps_the_measured_figures_and_the_failure_kind():
    assert hb.reading(sample("M1Max", 20.4)) == {"kind": "measured", "idle": 20.4, "memory": 60.0, "load": 1.0,
                                                 "hot": False, "at": NOW.isoformat()}
    assert hb.reading(sample("M1Max", 50, cores=6))["hot"] is True
    assert hb.reading(sample("M1Max", 50, load=None))["load"] is None
    assert hb.reading(sample("M1Max", 50, load=float("nan")))["load"] is None
    for slow in ("ssh_host_or_probe_timeout:M1Max16", "host_probe_failed:M1Max16", "host_probe_timeout:M1Max",
                 "sample_unreadable:M1Max16"):
        assert hb.reading({"target": "M1Max16", "error": slow})["kind"] == "slow"
    assert hb.reading(sample("M5Max", float("nan")))["kind"] == "slow"
    assert hb.reading({"target": "M5Max", "error": "ssh_host_offline_or_asleep:M5Max"}) == {"kind": "asleep"}
    assert hb.reading({"target": "M5Max", "error": "ssh_login_refused:M5Max"})["kind"] == "unreachable"


def test_families_sum_cpu_by_command_and_count_simulators_as_one():
    ps = ("  320.0 /Library/Developer/CoreSimulator/Volumes/iOS/Runtimes/iOS 26.simruntime/RuntimeRoot/SpringBoard\n"
          "  330.0 /Library/Developer/CoreSimulator/Volumes/iOS/Runtimes/iOS 26.simruntime/RuntimeRoot/backboardd\n"
          "  107.0 /usr/sbin/fseventsd\n   10.0 /usr/libexec/secd\n  garbage\n")
    assert hb.families(ps) == "iOS simulators about 6.5 cores (2 processes), fseventsd about 1.1 cores (1 process)"


def test_load_per_core_makes_a_mac_busy_under_80_percent_cpu():
    # The M1Max16, 2026-11-27: about 75% CPU and 68% memory free, yet load 15.6 per core and swapping.
    seen, _ = runs([[sample("M1Max16", 25, minutes_ago=m, memory=68, load=15)] for m in (30, 20, 10, 0)])
    assert seen[:3] == [{}, {}, {}]
    assert seen[3] == {"busy:M1Max16": f"The M1Max16 has been {OVER} for 30 min (now CPU 75% busy, memory 32% used, "
                                       "load 15.0 per core)"}
    seen, _ = runs([[sample("M1Max16", 25, minutes_ago=m, memory=68, load=1)] for m in (30, 20, 10, 0)])
    assert seen[3] == {}


def test_the_load_limit_is_fixed_so_a_failed_local_sample_cannot_move_it(tmp_path, monkeypatch):
    # Review of PR #188: a local timeout dropped the sampled limit and reset a busy peer's clock.
    monkeypatch.setattr(hb, "PRESSURE", tmp_path / "pressure.json")
    monkeypatch.setattr(hb, "census", lambda macs: {})

    def checks(peer_load, limit, fail_at):
        for m in (30, 20, 10, 0):
            local = {"target": "M1Max", "error": "host_probe_timeout:M1Max"} if m in fail_at else {
                **sample("M1Max", 50, minutes_ago=m, load=0.5), "thresholds": {"max_load_per_core": limit}}
            peer = {**sample("M1Max16", 50, minutes_ago=m, load=peer_load), "thresholds": {"max_load_per_core": 1000}}
            monkeypatch.setattr(hb, "sample_macs", lambda rows=[local, peer]: rows)
            got = hb.mac_pressure(NOW, save=True)
        hb.PRESSURE.unlink()
        return got
    assert "busy:M1Max16" in checks(3.0, 1.5, fail_at=(20,))
    assert "busy:M1Max16" not in checks(2.0, 1.5, fail_at=())  # a sampled limit is not used
    assert "busy:M1Max16" not in checks(2.0, 4.0, fail_at=(30, 20, 10, 0))


def test_a_boolean_load_is_not_a_load():
    assert hb.reading(sample("M1Max16", 50, load=True))["load"] is None
    seen, state = runs([[sample("M1Max16", 50, minutes_ago=m, load=True)] for m in (30, 20, 10, 0)])
    assert seen[3] == {} and "M1Max16" not in state


def test_a_failed_memory_census_keeps_the_busy_warning_and_the_cpu_census(tmp_path, monkeypatch):
    # Review of PR #188: rss output cut mid-character raised UnicodeDecodeError and lost the busy warning.
    ps = tmp_path / "fake_ps.py"
    ps.write_text("import sys\n"
                  "if sys.argv[-1] == 'pcpu=,comm=':\n    sys.stdout.buffer.write(b' 200.0 /bin/worker\\n')\n"
                  "else:\n    sys.stdout.buffer.write(b' 22964000 /bin/partial-\\xc3')\n    sys.exit(255)\n")
    monkeypatch.setattr(hb, "PRESSURE", tmp_path / "pressure.json")
    hb.PRESSURE.write_text(json.dumps({"M1Max16": {"since": ago(30), "last": ago(10), "checks": 3, "busy": 3}}))
    monkeypatch.setattr(hb, "PS", {"M1Max16": [sys.executable, str(ps)]})
    monkeypatch.setattr(hb, "sample_macs", lambda: [sample("M1Max16", 5, load=15)])
    monkeypatch.setattr(hb, "queues", lambda now, end: {"send:reviews/a": "waiting"})
    got = hb.collect(NOW, save=False)
    assert got["send:reviews/a"] == "waiting" and "worker about 2.0 cores" in got["busy:M1Max16"], got
    monkeypatch.setattr(hb, "memory_users", lambda text: 1 / 0)
    got = hb.collect(NOW, save=False)
    assert got["busy:M1Max16"].endswith("; using the most CPU: worker about 2.0 cores (1 process)"), got


def test_memory_users_pick_the_largest_commands():
    ps = (" 22964000 /System/Library/Frameworks/CoreServices.framework/Versions/A/Support/fseventsd\n"
          "  900000 /usr/libexec/secd\n 1500000 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n"
          " 1500000 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n  junk\n")
    assert hb.memory_users(ps) == "fseventsd 23.5 GB, Google Chrome 3.1 GB (2 processes)"


def test_census_names_cpu_and_memory_users_within_its_time(monkeypatch):
    asked = []

    def run(command, timeout):
        asked.append((command, timeout))
        return " 300.0 /usr/bin/rustc\n" if "pcpu=,comm=" in command else " 22964000 /usr/sbin/fseventsd\n"
    monkeypatch.setattr(hb, "_run", run)
    assert hb.census(["M1Max16", "Elsewhere"]) == {
        "M1Max16": "using the most CPU: rustc about 3.0 cores (1 process); the most memory: fseventsd 23.5 GB"}
    assert [command[-1] for command, _ in asked] == ["pcpu=,comm=", "rss=,comm="]
    assert all(command[:-3] == hb.PS["M1Max16"] and timeout <= hb.CENSUS_S for command, timeout in asked)


def test_the_clock_uses_the_sample_times_and_the_measured_idle():
    asked = []

    def census(macs):
        asked.extend(macs)
        return {mac: "using the most CPU: rustc about 3.0 cores (3 processes)" for mac in macs}
    # Sampled 30.5, 20.5, 10.5 and 0.5 min ago: 30 min apart by the Mac's clock, though the runs spanned 30.5.
    seen, _ = runs([[sample("M1Max16", 5, minutes_ago=m)] for m in (30.5, 20.5, 10.5, 0.5)], census=census)
    assert seen[:3] == [{}, {}, {}] and asked == ["M1Max16"]
    assert seen[3] == {"busy:M1Max16": f"The M1Max16 has been {OVER} for 30 min (now CPU 95% busy, memory 40% "
                                      "used, load 1.0 per core); using the most CPU: rustc about 3.0 cores (3 processes)"}
    seen, _ = runs([[sample("M1Max16", 5, minutes_ago=m)] for m in (29.5, 20, 10, 0.5)])
    assert seen[3] == {}  # 29 min by the sample times
    seen, _ = runs([[sample("M1Max", 20.4, minutes_ago=m)] for m in (40, 30, 20, 10, 0)])
    assert seen[-1] == {}  # 79.6% busy is under the line even though mac-admit prints it as 20% idle
    seen, _ = runs([[sample("M1Max", 60, memory=15, cores=6, minutes_ago=m)] for m in (30, 20, 10, 0)])
    assert "memory 85% used, load 1.0 per core, running hot" in seen[-1]["busy:M1Max"]


def test_failed_probes_never_read_as_measured_load():
    slow = {"target": "M1Max16", "error": "ssh_host_or_probe_timeout:M1Max16"}
    asked = []
    seen, state = runs([[slow]] * 4, census=lambda macs: asked.extend(macs) or {})
    assert seen == [{}] * 4 and state["M1Max16"]["checks"] == 4 and state["M1Max16"]["busy"] == 0
    # A slow sample has no sample time of its own, so it counts at the run's time; spread over 30 min:
    state = {"M1Max16": {"since": ago(30), "last": ago(10), "checks": 3, "busy": 0}}
    seen, _ = runs([[slow]], state=state, census=lambda macs: asked.extend(macs) or {})
    assert seen[0] == {"quiet:M1Max16": "The M1Max16 has not answered its load check for 30 min"} and asked == []
    mixed = {"M1Max16": {"since": ago(30), "last": ago(10), "checks": 3, "busy": 1}}
    seen, _ = runs([[sample("M1Max16", 1)]], state=mixed)
    assert seen[0]["busy:M1Max16"].startswith(f"The M1Max16 has been {OVER} whenever it answered for 30 min "
                                              "(busy in 2 of 4 checks, the others did not answer; now CPU 99% busy")


def test_a_refused_check_inside_a_busy_run_is_counted_not_hidden():
    refused = {"target": "M1Max16", "error": "ssh_login_refused:M1Max16"}
    seen, state = runs([[sample("M1Max16", 5, minutes_ago=30)], [sample("M1Max16", 5, minutes_ago=20)], [refused],
                        [sample("M1Max16", 5, minutes_ago=0)]])
    assert seen[2] == {"reach:M1Max16": "The host check cannot sample the M1Max16: its SSH login was refused"}
    assert seen[3] == {"busy:M1Max16": f"The M1Max16 has been {OVER} whenever it answered for 30 min (busy in "
                                       "3 of 4 checks, the others did not answer; now CPU 95% busy, memory 40% used, "
                                       "load 1.0 per core)"}
    # A long refusal outlasts the gap, so the next answer starts a new clock.
    seen, _ = runs([[refused]] * 5 + [[sample("M1Max16", 5)]],
                   state={"M1Max16": {"since": ago(60), "last": ago(50), "checks": 2, "busy": 2}})
    assert seen[-1] == {}


def test_asleep_restarts_the_clock_and_a_refused_login_is_reported_and_keeps_it():
    state = {mac: {"since": ago(40), "last": ago(10), "checks": 4, "busy": 4} for mac in ("M5Max", "M1Max16")}
    got, following = hb.pressure({"M5Max": {"kind": "asleep"},
                                  "M1Max16": hb.reading({"target": "M1Max16", "error": "ssh_login_refused:M1Max16"})},
                                 state, NOW, lambda macs: {})
    assert got == {"reach:M1Max16": "The host check cannot sample the M1Max16: its SSH login was refused"}
    assert following == {"M1Max16": {**state["M1Max16"], "checks": 5}}
    # A record older than two runs restarts the clock rather than alerting on one sample.
    seen, _ = runs([[sample("M5Max", 0)]], state={"M5Max": {"since": ago(300), "last": ago(200), "checks": 9, "busy": 9}})
    assert seen == [{}]


def test_unusable_state_restarts_only_what_it_held(tmp_path):
    path = tmp_path / "pressure.json"
    path.write_text("[]")
    assert hb.load_state(path) == {}
    good = {"since": ago(20), "last": ago(10), "checks": 2, "busy": 2}
    path.write_text(json.dumps({"M1Max": good, "M5Max": {"since": "yesterday"}, "M1Max16": [],
                                "X": {**good, "busy": 5}, "Y": {**good, "last": "2026-11-26T08:00:00"}}))
    assert hb.load_state(path) == {"M1Max": good}


def test_a_failed_mac_check_keeps_the_queue_report_and_the_clocks(tmp_path, monkeypatch):
    clocks = json.dumps({"M1Max": {"since": ago(20), "last": ago(10), "checks": 2, "busy": 2}})
    monkeypatch.setattr(hb, "PRESSURE", tmp_path / "pressure.json")
    hb.PRESSURE.write_text(clocks)
    monkeypatch.setattr(hb, "MAC_ADMIT", tmp_path / "missing-mac-admit")
    monkeypatch.setattr(hb, "queues", lambda now, end: {"send:reviews/a": "waiting"})
    got = hb.collect(NOW)
    assert got["send:reviews/a"] == "waiting" and got["macs:unreadable"].startswith("The host check could not sample")
    assert hb.PRESSURE.read_text() == clocks
    monkeypatch.setattr(hb, "sample_macs", lambda: [sample("M1Max", 5), sample("M5Max", 50), sample("M1Max16", 50)])
    monkeypatch.setattr(hb, "census", lambda macs: {})
    assert hb.collect(NOW) == {"send:reviews/a": "waiting"}  # 20 min of a 30 min run so far
    assert json.loads(hb.PRESSURE.read_text())["M1Max"]["checks"] == 3
    assert [p.name for p in tmp_path.iterdir()] == ["pressure.json"]  # written whole, no partial left


def test_a_mac_that_mac_admit_leaves_out_is_reported_and_keeps_its_clock(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "PRESSURE", tmp_path / "pressure.json")
    hb.PRESSURE.write_text(json.dumps({"M1Max16": {"since": ago(20), "last": ago(10), "checks": 2, "busy": 2}}))
    monkeypatch.setattr(hb, "queues", lambda now, end: {})
    monkeypatch.setattr(hb, "sample_macs", lambda: [sample("M1Max", 50), sample("M5Max", 50)])
    assert hb.collect(NOW) == {"reach:M1Max16": "The host check cannot sample the M1Max16: "
                                                "it is not in the wm-test config"}
    assert json.loads(hb.PRESSURE.read_text())["M1Max16"]["checks"] == 3


# agent-annotate-90ij: Orca flagged the dispatched lead REPAIR-ROUNDS-LEAD (ctx_9fde745a6c69) `input` from
# 2026-12-16 03:14:54Z while it sat at its prompt between worker reports and its direct child ctx_8a597df2d71c worked.
# The records below copy the fields Orca returned for the two (worker-list, worker-show --full, agent list).
NOW_MS = NOW.timestamp() * 1000


def lead_world():
    def show(dispatch, pane, creator, activity, requires):
        return {"dispatch": {"id": dispatch, "status": "dispatched", "assigneePaneKey": pane, "creatorDispatchId": creator},
                "projection": {"stage": {"activity": activity}, "liveness": {"verdict": "live", "source": "agent_status"},
                               "evidence": {"liveStatus": "fresh", "lastObservedAt": NOW_MS - 30e3},
                               "attention": {"requiresAction": requires}},
                "observation": {"status": "live", "exactWorker": True, "agentWait": None}, "terminal": {"agentWait": None}}
    return {
        "workers": [
            {"dispatchId": "ctx_lead", "taskId": "task_lead", "runId": "run_x", "agentTerminalHandle": "term_lead",
             "terminalState": "active", "projection": {"taskId": "task_lead", "parent": None, "stage": {"activity": "working"},
                                                       "attention": {"categories": ["input"], "requiresAction": True}}},
            {"dispatchId": "ctx_child", "taskId": "task_child", "runId": "run_x", "terminalState": "active",
             "projection": {"parent": {"taskId": "task_lead"}, "attention": {"categories": [], "requiresAction": False}}},
            {"dispatchId": "ctx_other", "taskId": "task_other", "runId": "run_x", "terminalState": "active",
             "projection": {"parent": None, "stage": {"activity": "working"},
                            "attention": {"categories": [], "requiresAction": False}}},
        ],
        "shows": {"ctx_lead": show("ctx_lead", "pane_lead", None, "working", True),
                  "ctx_child": show("ctx_child", "pane_child", "ctx_lead", "working", False),
                  "ctx_other": show("ctx_other", "pane_other", None, "working", False)},
        "agents": [{"paneKey": "pane_lead", "state": "done"}, {"paneKey": "pane_child", "state": "working"},
                   {"paneKey": "pane_other", "state": "working"}, {"paneKey": "tab_c:leaf_c", "state": "done"}],
        # the Run's own coordinator (run-show coordinator_handle, then terminal show)
        "run": {"id": "run_x", "coordinator_handle": "term_coord"},
        "coordinator": {"handle": "term_coord", "tabId": "tab_c", "leafId": "leaf_c", "connected": True,
                        "orphaned": False, "agentWait": None},
        "gates": [],
        "mail": [],
    }


def reader(world):
    def read(*argv):
        if argv[:2] == ("agent", "list"):
            return {"agents": world["agents"]}
        if argv[:2] == ("orchestration", "worker-show"):
            return world["shows"][argv[argv.index("--dispatch") + 1]]
        if argv[:2] == ("orchestration", "gate-list"):
            return {"gates": world["gates"]}
        if argv[:2] == ("orchestration", "run-show"):
            return {"run": world["run"]}
        if argv[:2] == ("terminal", "show"):
            assert argv[argv.index("--terminal") + 1] == world["run"]["coordinator_handle"]
            return {"terminal": world["coordinator"]}
        raise AssertionError(argv)
    return read


def idle(world):
    return hb.idle_leads(world["workers"], world["mail"], NOW, reader(world))


def test_a_lead_at_its_prompt_while_its_own_child_works_is_not_flagged():
    assert idle(lead_world()) == {"ctx_lead"}
    w = lead_world()  # a question it asked that has a threaded answer is settled
    w["mail"] = [{"id": "q1", "type": "question", "payload": json.dumps({"dispatchId": "ctx_lead"}), "thread_id": "q1",
                  "to_handle": "run:run_x"},
                 {"id": "a1", "type": "status", "thread_id": "q1", "from_handle": "run:run_x", "to_handle": "dispatch:ctx_lead"},
                 {"id": "s1", "type": "status", "payload": "{"},  # not a question: its payload is not read
                 {"id": "e1", "type": "escalation", "from_handle": "term_child", "to_handle": "dispatch:ctx_lead",
                  "payload": json.dumps({"dispatchId": "ctx_child"})},  # the child's escalation, answered in thread
                 {"id": "a2", "type": "status", "thread_id": "e1", "from_handle": "term_lead", "to_handle": "dispatch:ctx_child"}]
    assert idle(w) == {"ctx_lead"}


def _set(path, value):
    def change(w):
        *keys, last = path
        target = w
        for k in keys:
            target = target[k]
        if value is KeyError:
            del target[last]
        else:
            target[last] = value
    return change


def _agent(pane, state):
    def change(w):
        w["agents"] = [a for a in w["agents"] if a["paneKey"] != pane] + ([{"paneKey": pane, "state": state}] if state else [])
    return change


def _raise(what):
    def change(w):
        real = w["shows"]
        w["shows"] = type("Broken", (dict,), {"__getitem__": lambda self, k: (_ for _ in ()).throw(OSError(what))
                                              if k == what else real[k]})()
    return change


KEEPS_THE_FLAG = {
    # changes in risk: input with anything else, or another flag
    "input and stale": _set(("workers", 0, "projection", "attention", "categories"), ["input", "stale"]),
    "unverifiable": _set(("workers", 0, "projection", "attention", "categories"), ["unverifiable"]),
    # the lead's turn has not ended cleanly
    "lead mid-turn": _agent("pane_lead", "working"),
    # actual human waits
    "lead blocked on a person": _agent("pane_lead", "blocked"),
    "lead waiting on a person": _agent("pane_lead", "waiting"),
    "lead parked on a human prompt": _set(("shows", "ctx_lead", "observation", "agentWait"), {"evidence": "hook"}),
    "lead terminal shows a human prompt": _set(("shows", "ctx_lead", "terminal", "agentWait"), {"evidence": "title"}),
    # missing or old observations, and restarts
    "lead agent state not reported (restarted)": _agent("pane_lead", None),
    "Orca never looked for a wait": _set(("shows", "ctx_lead", "observation", "agentWait"), KeyError),
    "lead not live": _set(("shows", "ctx_lead", "projection", "liveness", "verdict"), "unknown"),
    "lead liveness stale": _set(("shows", "ctx_lead", "projection", "evidence", "liveStatus"), "stale"),
    "lead observed 20 min ago": _set(("shows", "ctx_lead", "projection", "evidence", "lastObservedAt"), NOW_MS - 20 * 60e3),
    "lead observation missing": _set(("shows", "ctx_lead", "projection", "evidence"), KeyError),
    "lead identity unproven": _set(("shows", "ctx_lead", "observation", "exactWorker"), False),
    "lead dispatch ended": _set(("shows", "ctx_lead", "dispatch", "status"), "completed"),
    "lead record unreadable": _raise("ctx_lead"),
    # pending question or gate
    "open question from the lead": _set(("mail",), [{"id": "q1", "type": "question", "thread_id": "q1",
                                                     "payload": json.dumps({"dispatchId": "ctx_lead"})}]),
    "question answered only outside its thread": _set(("mail",), [
        {"id": "q1", "type": "question", "thread_id": "q1", "payload": json.dumps({"dispatchId": "ctx_lead"})},
        {"id": "s1", "type": "status", "thread_id": None, "to_handle": "dispatch:ctx_lead"}]),
    "open escalation from the lead's terminal": _set(("mail",), [{"id": "e1", "type": "escalation", "thread_id": None,
                                                                  "from_handle": "term_lead"}]),
    "open question from the lead's dispatch handle": _set(("mail",), [{"id": "q1", "type": "question", "thread_id": "q1",
                                                                      "from_handle": "dispatch:ctx_lead"}]),
    "unreadable question payload": _set(("mail",), [{"id": "q1", "type": "question", "payload": "{"}]),
    # owner review of a276326: only an answer to the asker, from whom it was asked, settles a question
    "lead question 'answered' to another dispatch": _set(("mail",), [
        {"id": "q1", "type": "question", "thread_id": "q1", "from_handle": "dispatch:ctx_lead", "to_handle": "run:run_x",
         "payload": json.dumps({"dispatchId": "ctx_lead"})},
        {"id": "s9", "type": "status", "thread_id": "q1", "from_handle": "run:run_x", "to_handle": "dispatch:ctx_unrelated"}]),
    "lead question answered by the lead itself": _set(("mail",), [
        {"id": "q1", "type": "question", "thread_id": "q1", "from_handle": "dispatch:ctx_lead", "to_handle": "run:run_x",
         "payload": json.dumps({"dispatchId": "ctx_lead"})},
        {"id": "s9", "type": "status", "thread_id": "q1", "from_handle": "dispatch:ctx_lead", "to_handle": "dispatch:ctx_lead"}]),
    "question with no known asker": _set(("mail",), [
        {"id": "q1", "type": "question", "thread_id": "q1", "from_handle": "term_lead", "to_handle": "run:run_x"},
        {"id": "s9", "type": "status", "thread_id": "q1", "from_handle": "run:run_x", "to_handle": "dispatch:ctx_lead"}]),
    "inbox read was full (may be cut)": _set(("mail",), [{"id": f"m{i}", "type": "status"} for i in range(500)]),
    "child attention missing": _set(("shows", "ctx_child", "projection", "attention"), KeyError),
    "child's escalation to the lead unanswered": _set(("mail",), [
        {"id": "e1", "type": "escalation", "from_handle": "term_child", "to_handle": "dispatch:ctx_lead",
         "thread_id": None, "payload": json.dumps({"dispatchId": "ctx_child"})}]),
    "pending gate in the Run": _set(("gates",), [{"id": "g1", "status": "pending", "taskId": "task_child"}]),
    # the Run's coordinator is not proven live (UNSPECIFIED in the scope: checked too, so the alert is kept)
    "Run coordinator disconnected": _set(("coordinator", "connected"), False),
    "Run coordinator orphaned": _set(("coordinator", "orphaned"), True),
    "Run coordinator on a human prompt": _set(("coordinator", "agentWait"), {"evidence": "hook"}),
    "Run coordinator never looked at": _set(("coordinator", "agentWait"), KeyError),
    "Run coordinator blocked on a person": _agent("tab_c:leaf_c", "blocked"),
    "Run coordinator agent state not reported": _agent("tab_c:leaf_c", None),
    "Run without a coordinator": _set(("run", "coordinator_handle"), None),
    # unrelated, ended or idle children
    "child made by another dispatch": _set(("shows", "ctx_child", "dispatch", "creatorDispatchId"), "ctx_other"),
    "only other workers in the Run": _set(("workers", 1, "projection", "parent"), None),
    "child dispatch ended": _set(("shows", "ctx_child", "dispatch", "status"), "completed"),
    "child terminal gone": _set(("workers", 1, "terminalState"), "exited"),
    "child turn done": _agent("pane_child", "done"),
    "child agent state not reported": _agent("pane_child", None),
    "child not working by Orca": _set(("shows", "ctx_child", "projection", "stage", "activity"), "idle"),
    "child flagged itself": _set(("shows", "ctx_child", "projection", "attention", "requiresAction"), True),
    "child waits on a person": _set(("shows", "ctx_child", "observation", "agentWait"), {"evidence": "prompt-text"}),
    "child liveness stale": _set(("shows", "ctx_child", "projection", "evidence", "liveStatus"), "stale"),
    "child record unreadable": _raise("ctx_child"),
}


@pytest.mark.parametrize("case", sorted(KEEPS_THE_FLAG))
def test_anything_unproven_keeps_the_input_flag(case):
    w = lead_world()
    KEEPS_THE_FLAG[case](w)
    assert idle(w) == set(), case


def test_unreadable_agent_states_keep_every_flag():
    w = lead_world()

    def read(*argv):
        if argv[:2] == ("agent", "list"):
            raise TimeoutError("out of time")
        return reader(w)(*argv)
    assert hb.idle_leads(w["workers"], w["mail"], NOW, read) == set()


def test_each_sample_is_judged_on_its_own():
    w = lead_world()
    assert idle(w) == {"ctx_lead"}
    w["shows"]["ctx_child"]["dispatch"]["status"] = "completed"  # the child reported and ended: flag is back
    assert idle(w) == set()
    w = lead_world()  # a new child proven on a later sample: quiet again, nothing carried over
    assert idle(w) == {"ctx_lead"}


def test_the_host_check_drops_only_the_proven_idle_lead(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path)
    w = lead_world()
    w["workers"][2]["projection"]["attention"] = {"categories": ["permission"], "requiresAction": True}
    answers = {"run-list": {"runs": [{"id": "run_x", "objective": "FLD"}]}, "worker-list": {"workers": w["workers"]},
               "inbox": {"messages": []}}

    def cli(end, *argv):
        if argv[0] == "orchestration" and argv[1] in answers:
            return answers[argv[1]]
        return reader(w)(*argv)
    monkeypatch.setattr(hb, "_orca_cli", cli)
    assert hb.queues(NOW, hb.time.monotonic() + 60) == {"worker:ctx_other": 'An Orca worker in "FLD" is stuck: permission'}
    w["agents"] = [a for a in w["agents"] if a["paneKey"] != "pane_child"]  # the child is no longer proven working
    assert sorted(hb.queues(NOW, hb.time.monotonic() + 60)) == ["worker:ctx_lead", "worker:ctx_other"]


def test_orca_reads_stop_at_the_deadline_and_keep_what_they_read(tmp_path, monkeypatch):
    try:
        hb._orca(hb.time.monotonic(), "run-list")
        raise AssertionError("read past the deadline")
    except TimeoutError:
        pass
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path)
    stuck = {"dispatchId": "ctx_a", "runId": "run_x", "projection": {"attention": {"requiresAction": True}}}
    answers = {"run-list": {"runs": [{"id": "run_x", "objective": "FLD"}]}, "worker-list": {"workers": [stuck]}}

    def orca(end, command, *rest):
        if command not in answers or "--cursor" in rest:
            raise TimeoutError("out of time")
        return answers[command]
    monkeypatch.setattr(hb, "_orca", orca)
    expected = {"worker:ctx_a": 'An Orca worker in "FLD" is stuck: needs action',
                "orca:unreadable": "The host check could not read Orca: TimeoutError"}
    assert hb.queues(NOW, 0) == expected  # the mail read ran out of time
    answers["worker-list"] = {"workers": [stuck], "page": {"nextCursor": "c2"}}
    assert hb.queues(NOW, 0) == expected  # the second page ran out of time
