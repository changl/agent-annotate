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
windmill_jobs = getattr(hb, "windmill_jobs", None)

NOW = datetime.datetime(2026, 11, 26, 8, 0, tzinfo=datetime.UTC)


def ago(minutes):
    return (NOW - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def no_real_perf_file(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "PERF", tmp_path / "perf-latest.json")  # never this Mac's real daily result
    monkeypatch.setattr(hb, "PERF_AGENT", tmp_path / "perf-agent.plist")
    monkeypatch.setattr(hb, "windmill_jobs", lambda now: {}, raising=False)  # nor the real Windmill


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


def test_finding_2_each_send_counts_by_its_own_id_until_a_later_send_is_read():
    def rows(*states):
        return [{"id": f"d{i}", "state": state, "created_at": ago(minutes)} for i, (state, minutes) in enumerate(states)]
    journals = {
        "demo/demo": rows(("started", 3000), ("acknowledged", 60)),
        "reviews/a": rows(("acknowledged", 90), ("pending", 45), ("accepted", 40), ("pending", 5)),
        "reviews/b": rows(("started", 10)),
        "reviews/c": rows(("superseded", 500)),
    }
    assert hb.sends(journals, NOW) == {
        "send:reviews/a#d1": "Your Send on the reviews/a page has waited 45 min for its agent to read it",
        "send:reviews/a#d2": "Your Send on the reviews/a page has waited 40 min for its agent to read it"}


def test_mail_flags_unread_coordinator_mail_and_open_questions_from_running_workers():
    def msg(i, minutes, **kw):
        return {"id": i, "created_at": ago(minutes), "run_id": "run_x", "read": 1, "type": "status",
                "to_handle": "run:run_x", "thread_id": None, **kw}
    mail = [
        msg("m1", 50, read=0),                                       # unread, old
        msg("m2", 5, read=0),                                        # unread, fresh
        msg("m3", 70, type="question", thread_id="m3", payload=json.dumps({"dispatchId": "ctx_live"})),
        msg("m4", 70, type="question", thread_id="m4", payload=json.dumps({"dispatchId": "ctx_gone"})),
        msg("m5", 70, type="question", thread_id="m5", payload=json.dumps({"dispatchId": "ctx_other"})),
        msg("r5", 65, to_handle="dispatch:ctx_other", thread_id="m5"),  # the answer to m5
        msg("f3", 30, thread_id="m3"),                                 # the worker's own follow-up: not an answer
        msg("r9", 75, to_handle="dispatch:ctx_live"),                  # mail to it before m3 does not answer m3
    ]
    got = hb.orca_mail(mail, {"ctx_live": "run_x", "ctx_other": "run_x"}, {"run_x": "Demo"}, NOW)
    assert sorted(got) == ["question:m3", "unread:m1"]
    assert got["question:m3"].startswith('[run_x] A worker in "Demo"') and got["unread:m1"].startswith("[run_x] ")


def q(i, minutes, dispatch="ctx_live", **kw):
    return {"id": i, "created_at": ago(minutes), "run_id": "run_x", "read": 1, "type": "question", "subject": "Ask",
            "from_handle": f"dispatch:{dispatch}", "to_handle": "run:run_x", "thread_id": None,
            "payload": json.dumps({"dispatchId": dispatch}), **kw}


def test_an_answer_sent_with_send_to_the_worker_settles_its_question():
    # An answer sent with `send --to dispatch:<id>` has no thread. Such a question was once mailed as waiting 761 min.
    mail = [{"id": "a1", "created_at": ago(810), "run_id": "run_x", "read": 1, "type": "status",
             "to_handle": "dispatch:ctx_live", "thread_id": None, "subject": "Re: Ask"},
            q("q1", 814)]
    assert hb.orca_mail(mail, {"ctx_live": "run_x"}, {"run_x": "Demo"}, NOW) == {}


def test_an_open_question_reaches_its_coordinator_at_30_min_and_chang_only_at_60(tmp_path):
    sent, path = [], tmp_path / "reminded.json"

    def send(run, subject, body):
        sent.append((run, subject, body))

    active = {"ctx_live": "run_x"}
    young = [q("q1", 29)]
    hb.remind_coordinators(young, active, NOW, send, path)
    assert sent == [] and hb.orca_mail(young, active, {}, NOW) == {}
    due = [q("q1", 31)]
    hb.remind_coordinators(due, active, NOW, send, path)
    assert [s[:1] for s in sent] == [("run_x",)] and "orca orchestration reply --id q1" in sent[0][2]
    assert hb.orca_mail(due, active, {}, NOW) == {}  # the coordinator first; Chang not yet
    hb.remind_coordinators([q("q1", 41)], active, NOW, send, path)
    assert len(sent) == 1  # once per question
    assert list(hb.orca_mail([q("q1", 61)], active, {}, NOW)) == ["question:q1"]


NO, LOST, CUT = KeyError("refused"), TimeoutError("orca busy"), ValueError("cut answer")


@pytest.mark.parametrize("answers, tries", [
    ([None], 1), ([LOST, None], 2), ([CUT, None], 2), ([SystemExit(), None], 2),  # one bad moment: exactly one more
    ([LOST], 2), ([CUT], 2), ([SystemExit()], 2),  # for ever: two, then quiet
    ([NO], 6), ([NO, None], 2), ([LOST, NO, NO, None], 4), ([NO, LOST, LOST], 3)])  # a refusal uses up no try
def test_a_refused_reminder_goes_again_and_an_unclear_one_once_more(tmp_path, answers, tries):
    calls = []

    def send(*mail):
        calls.append(mail)
        if error := answers[min(len(calls), len(answers)) - 1]:
            raise error

    for minute in range(0, 60, 10):
        try:
            hb.remind_coordinators([q("q1", 35)], {"ctx_live": "run_x"}, NOW + datetime.timedelta(minutes=minute), send, tmp_path / "r.json")
        except SystemExit:  # the check is stopped while Orca answers
            pass
    assert len(calls) == tries


def test_a_deadline_that_passes_just_before_the_sending_costs_no_reminder(tmp_path, monkeypatch):
    calls, clock = [], iter([99.0, 99.001, 0, 0])  # 1 s left for _mail, less than 1 for _orca; then a healthy check
    monkeypatch.setattr(hb.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(hb.subprocess, "run", lambda command, **kw: calls.append(command) or type("Done", (), {"stdout": '{"ok": true, "result": {}}'}))
    for sent in (0, 1, 1):
        hb.remind_coordinators([q("q1", 35)], {"ctx_live": "run_x"}, NOW, lambda *m: hb._mail(100, *m), tmp_path / "r.json")
        assert len(calls) == sent


def test_workers_flag_only_those_asking_for_action():
    workers = [{"dispatchId": "ctx_a", "runId": "run_x", "projection": {"attention": {"requiresAction": True,
                                                                                      "categories": ["permission"]}}},
               {"dispatchId": "ctx_b", "runId": "run_x", "projection": {"attention": {"requiresAction": False}}}]
    flagged = {d: {"since": ago(61), "reminded": True} for d in ("permission:ctx_a", "worker:ctx_b")}
    assert hb.orca_workers(workers, {"run_x": "Demo"}, NOW, flagged) == {
        "permission:ctx_a": 'An Orca worker in "Demo" is stuck: permission for 61 min (its coordinator was reminded at 30 min)'}


def orca_reads(tmp_path, monkeypatch, mail=(), workers=(), retained=(), runs=(), sends=(), now=NOW):
    """What queues() reads, given as records. Returns the problems it finds and the reminders it sends."""
    for name in ("REMINDED", "FLAGGED"):
        monkeypatch.setattr(hb, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path / "deliveries")
    monkeypatch.setattr(hb, "registered", lambda project: {"a", "b"})
    for page, rows in dict(sends).items():
        (tmp_path / "deliveries/reviews").mkdir(parents=True, exist_ok=True)
        (tmp_path / f"deliveries/reviews/{page}.json").write_text(json.dumps({"deliveries": rows}))
    sent = []
    monkeypatch.setattr(hb, "_mail", lambda end, run, subject, body, kind="status": sent.append((run, subject, body)))

    def orca(end, command, *rest):
        lists = {"active": workers, "retained": retained}
        return {"runs": list(runs), "messages": list(mail), "workers": list(lists[rest[rest.index("--terminal-state") + 1]]) if command == "worker-list" else []}
    monkeypatch.setattr(hb, "_orca", orca)
    return hb.queues(now, 0, save=True), sent


@pytest.mark.parametrize("bad", [
    {"created_at": "soon"}, {"created_at": None}, {"created_at": ago(1)[:-1]}, {"to_handle": 5}, {"subject": ["x"]}, {"payload": 7}, {"sequence": "x"}, {"id": 7}, None, "text", 3])
def test_a_broken_mail_costs_only_itself(tmp_path, monkeypatch, bad):
    broken = {**q("m0", 5), **bad} if isinstance(bad, dict) else bad
    got, sent = orca_reads(tmp_path, monkeypatch, [broken, q("m1", 61), q("m2", 40, read=0)], [{"dispatchId": "ctx_live", "runId": "run_x"}])
    assert sorted(got) == ["orca:mail-unreadable", "question:m1", "unread:m2"] and "1 " in got["orca:mail-unreadable"]
    assert [subject.split("question ")[1].split()[0] for _, subject, _ in sent] == ["m1", "m2"]


@pytest.mark.parametrize("payload", ["[]", "3", "{", '{"dispatchId": ["x"]}'])
def test_a_payload_that_says_nothing_stops_nothing(tmp_path, monkeypatch, payload):
    got, _ = orca_reads(tmp_path, monkeypatch, [q("m0", 61, payload=payload), q("m1", 61)], [{"dispatchId": "ctx_live", "runId": "run_x"}])
    assert "question:m1" in got and "orca:mail-unreadable" not in got


def test_a_mail_to_nobody_stops_nothing(tmp_path, monkeypatch):
    got, _ = orca_reads(tmp_path, monkeypatch, [q("m0", 61, dispatch="ctx_gone", to_handle=None, read=0), q("m1", 61)], [{"dispatchId": "ctx_live", "runId": "run_x"}])
    assert list(got) == ["question:m1"]


@pytest.mark.parametrize("bad", [None, "text", {}, {"dispatchId": ["x"]}, {"dispatchId": "ctx_b", "projection": "x"},
                                 {"dispatchId": "ctx_b", "projection": {"attention": {"requiresAction": True, "categories": [1]}}}])
def test_a_broken_worker_costs_only_itself(tmp_path, monkeypatch, bad):
    flagged = {"dispatchId": "ctx_a", "runId": "run_x", "projection": {"attention": {"requiresAction": True, "categories": ["permission"]}}}
    (tmp_path / "FLAGGED.json").write_text(json.dumps({"permission:ctx_a": {"since": ago(61), "reminded": True}}))
    got, _ = orca_reads(tmp_path, monkeypatch, [q("m1", 61, dispatch="ctx_a")], [bad, flagged])
    assert sorted(got) == ["orca:unreadable", "permission:ctx_a", "question:m1"] and "1 " in got["orca:unreadable"]


@pytest.mark.parametrize("bad", [None, "text", {"id": "run_y", "objective": None}, {"id": "run_y", "objective": ""}])
def test_a_broken_run_costs_only_its_name(tmp_path, monkeypatch, bad):
    got, _ = orca_reads(tmp_path, monkeypatch, [q("m1", 61)], [{"dispatchId": "ctx_live", "runId": "run_x"}], runs=[bad, {"id": "run_x", "objective": "Demo"}])
    assert list(got) == ["question:m1"] and "Demo" in got["question:m1"]


@pytest.mark.parametrize("bad", [
    {"state": "pending", "created_at": "soon"}, {"state": "pending", "created_at": ago(1)[:-1]}, {"state": "pending", "created_at": 5}, {"state": "pending"}, "text", None])
def test_a_send_with_a_broken_time_costs_only_itself(tmp_path, monkeypatch, bad):
    good = {"state": "pending", "created_at": ago(45)}
    got, _ = orca_reads(tmp_path, monkeypatch, [q("m1", 61)], [{"dispatchId": "ctx_live", "runId": "run_x"}],
                        sends={"a": {"d1": good, "d2": bad, "d3": good}, "b": {"d4": good}})
    assert sorted(got) == ["page:reviews/a", "question:m1", "send:reviews/a#d1", "send:reviews/a#d3", "send:reviews/b#d4"]


def test_a_mail_of_the_same_second_answers_only_when_it_came_after_the_question():
    def found(before, after):
        note = {**q("n", 61), "type": "status", "to_handle": "dispatch:ctx_live", "payload": None, "sequence": 7 if after else 5}
        return list(hb.orca_mail([{**q("q1", 61), "sequence": 6}, note][::-1 if after else 1], {"ctx_live": "run_x"}, {}, NOW))
    assert found(before=True, after=False) == ["question:q1"]
    assert found(before=False, after=True) == []


WORKERS = [{"dispatchId": "ctx_w", "runId": "run_x", "agentTerminalHandle": "term_w", "dispatchStatus": "dispatched"},
           {"dispatchId": "ctx_old", "runId": "run_x", "agentTerminalHandle": "term_old", "dispatchStatus": "completed"}]


def test_a_broken_worker_among_the_retained_ones_is_named(tmp_path, monkeypatch):
    got, _ = orca_reads(tmp_path, monkeypatch, [q("q1", 61, dispatch="ctx_w")], retained=[None, *WORKERS])
    assert sorted(got) == ["orca:unreadable", "question:q1"] and "1 of Orca's workers" in got["orca:unreadable"]


def test_no_flag_of_a_worker_orca_calls_retained_is_reported(tmp_path, monkeypatch):
    for minute in range(0, 121, 30):
        one = {**flagged_worker("ctx_w", "permission"), "dispatchStatus": "dispatched"}
        assert orca_reads(tmp_path, monkeypatch, retained=[one], now=NOW + datetime.timedelta(minutes=minute)) == ({}, [])


@pytest.mark.parametrize("answer", ["empty", "short", "damaged", "workers empty", "workers damaged"])
def test_reminded_questions_are_not_forgotten_when_an_answer_of_orca_lacks_them(tmp_path, monkeypatch, answer):
    mail, workers = [q(f"q{i}", 40, dispatch="ctx_w") for i in range(50)], WORKERS
    assert len(orca_reads(tmp_path, monkeypatch, mail, retained=workers)[1]) == 1  # more than five: one for the Run
    less = {"empty": ([], workers), "short": (mail[:1], workers), "damaged": ([{**m, "created_at": "soon"} for m in mail], workers),
            "workers empty": (mail, []), "workers damaged": (mail, [None] * 50)}[answer]
    for now, (said, there) in ((10, less), (20, (mail, workers))):
        assert orca_reads(tmp_path, monkeypatch, said, retained=there, now=NOW + datetime.timedelta(minutes=now))[1] == []


def test_a_reminded_question_is_forgotten_a_day_after_it_was_last_in_the_inbox(tmp_path):
    def reminds(hours, *mail):
        sent = []
        hb.remind_coordinators(list(mail), {"ctx_live": "run_x"}, NOW + datetime.timedelta(hours=hours), lambda *m: sent.append(m), tmp_path / "r.json")
        return len(sent)
    assert [reminds(0, q("q1", 40)), reminds(30, q("q1", 40)), reminds(53), reminds(55)] == [1, 0, 0, 0]
    assert reminds(56, q("q1", 40)) == 1  # not seen for 26 hours


def test_the_file_of_the_installed_version_is_still_read(tmp_path):
    path, sent = tmp_path / "r.json", []
    path.write_text('["q1"]')
    hb.remind_coordinators([q("q1", 40), q("q2", 40)], {"ctx_live": "run_x"}, NOW, lambda *m: sent.append(m), path)
    assert len(sent) == 1 and "q2" in sent[0][1] and sorted(json.loads(path.read_text())) == ["q1", "q2"]


@pytest.mark.parametrize("bad", ["soon", "", None, 5, {}, "2026-12-25T10:00:00", {"at": "soon", "again": True}])
def test_a_bad_time_among_the_reminded_questions_costs_only_itself(tmp_path, bad):
    path, sent, mail = tmp_path / "r.json", [], [q(f"q{i}", 40) for i in range(50)]
    good = {"at": hb.stamp(NOW), "again": False}
    path.write_text(json.dumps({**dict.fromkeys((f"q{i}" for i in range(50)), good), "q7": bad, "gone": {"at": bad}}))
    hb.remind_coordinators(mail, {"ctx_live": "run_x"}, NOW, lambda *m: sent.append(m), path)
    kept = json.loads(path.read_text())
    assert sent == [] and len(kept) == 51 and kept["q7"] == kept["gone"] == good


def test_a_worker_in_both_lists_counts_once(tmp_path, monkeypatch):
    both = [{**flagged_worker("ctx_w"), "dispatchStatus": "dispatched"}]
    (tmp_path / "FLAGGED.json").write_text(json.dumps({"worker:ctx_w": {"since": ago(35), "reminded": False}}))
    got, sent = orca_reads(tmp_path, monkeypatch, [q("q1", 40, dispatch="ctx_w")], both * 2, retained=both)
    assert got == {} and sorted(subject.split()[0] for _, subject, _ in sent) == ["Unanswered", "Worker"]


@pytest.mark.parametrize("broken", [1, 3])
def test_a_flagged_worker_whose_record_is_damaged_keeps_its_clock(tmp_path, monkeypatch, broken):
    good = [flagged_worker(f"ctx_{i}") for i in range(3)]
    checks = [good, good, [None] * broken + good[broken:], good]
    sent = [orca_reads(tmp_path, monkeypatch, workers=w, now=NOW + datetime.timedelta(minutes=30 * i))[1] for i, w in enumerate(checks)]
    assert [len(s) for s in sent] == [0, 3, 0, 0]


@pytest.mark.parametrize("n, mails", [(5, 5), (6, 2)])
def test_more_than_five_reminders_at_once_go_as_one_per_run(tmp_path, n, mails):
    sent = []
    mail = [q(f"q{i}", 40 + i, run_id="run_x" if i % 2 else "run_y") for i in range(n)]
    hb.remind_coordinators(mail, {"ctx_live": "run_x"}, NOW, lambda *m: sent.append(m), tmp_path / "r.json")
    assert len(sent) == mails and {run for run, _, _ in sent} == {"run_x", "run_y"}
    for i in range(n):  # each question once, with its id and the words that answer it, at its own Run
        assert [run for run, _, body in sent if f"reply --id q{i} " in body] == ["run_x" if i % 2 else "run_y"]


def test_a_very_long_reminder_still_names_every_question(tmp_path):
    sent = []
    hb.remind_coordinators([q(f"q{i}", 40, subject="x" * 500) for i in range(300)], {"ctx_live": "run_x"}, NOW, lambda *m: sent.append(m), tmp_path / "r.json")
    [(_, subject, body)] = sent
    assert subject.startswith("300 ") and len(body) < 20_000 and all(f"q{i}" in body for i in range(300))


def test_a_worker_whose_terminal_orca_calls_retained_still_gets_its_answer(tmp_path, monkeypatch):
    got, sent = orca_reads(tmp_path, monkeypatch, [q("q1", 61, dispatch="ctx_w"), q("q2", 61, dispatch="ctx_old")], retained=WORKERS)
    assert list(got) == ["question:q1"] and len(sent) == 1


def flagged_worker(dispatch="ctx_a", why="input"):
    return {"dispatchId": dispatch, "runId": "run_x", "taskId": "task_a",
            "projection": {"attention": {"requiresAction": True, "categories": [why]}}}


def test_an_orca_flag_reaches_its_coordinator_at_30_min_and_chang_only_at_60(tmp_path):
    # Orca flagged a worker `input` while it worked; it was mailed to Chang at first sight.
    sent, path = [], tmp_path / "flagged.json"

    def send(run, subject, body):
        sent.append((run, subject, body))

    def check(minutes):
        at = NOW + datetime.timedelta(minutes=minutes)
        got = hb.orca_workers([flagged_worker()], {}, at, hb.load_flagged(path))
        hb.remind_flagged([flagged_worker()], at, send, path)
        return got

    assert check(0) == {} and sent == []  # first sight: the clock starts, nobody is mailed
    assert check(20) == {} and sent == []
    assert check(30) == {} and [s[0] for s in sent] == ["run_x"]  # the coordinator first
    assert "worker-show --dispatch ctx_a" in sent[0][2]
    assert check(50) == {} and len(sent) == 1  # once
    assert list(check(60)) == ["worker:ctx_a"]  # still flagged at 60 min: Chang
    hb.remind_flagged([], NOW + datetime.timedelta(minutes=70), send, path)  # the flag cleared
    assert check(80) == {} and hb.load_flagged(path)["worker:ctx_a"]["since"] == ago(-80)  # a new flag starts a new clock


def test_a_failed_flag_reminder_is_tried_again_and_bad_state_restarts_the_clock(tmp_path):
    calls, path = [], tmp_path / "flagged.json"

    def flaky(run, subject, body):
        calls.append(run)
        if len(calls) == 1:
            raise TimeoutError("orca busy")

    path.write_text(json.dumps({"worker:ctx_a": {"since": ago(35)}, "worker:ctx_b": {"since": "yesterday"}, "ctx_c": []}))
    for _ in range(3):
        hb.remind_flagged([flagged_worker("ctx_a"), flagged_worker("ctx_b")], NOW, flaky, path)
    assert calls == ["run_x", "run_x"]
    assert hb.load_flagged(path) == {"worker:ctx_a": {"since": ago(35), "reminded": True},
                                     "worker:ctx_b": {"since": ago(0), "reminded": False}}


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
    monkeypatch.setattr(hb, "queues", lambda now, end, save=False: {"send:reviews/a": "waiting"})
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
    monkeypatch.setattr(hb, "queues", lambda now, end, save=False: {"send:reviews/a": "waiting"})
    got = hb.collect(NOW)
    assert got["send:reviews/a"] == "waiting" and got["macs:unreadable"].startswith("The host check could not sample")
    assert hb.PRESSURE.read_text() == clocks
    monkeypatch.setattr(hb, "windmill_jobs", lambda now: 1 / 0, raising=False)
    assert hb.collect(NOW)["jobs:unreadable"] == "The host check could not read Windmill's jobs: division by zero"
    monkeypatch.setattr(hb, "windmill_jobs", lambda now: {}, raising=False)
    monkeypatch.setattr(hb, "sample_macs", lambda: [sample("M1Max", 5), sample("M5Max", 50), sample("M1Max16", 50)])
    monkeypatch.setattr(hb, "census", lambda macs: {})
    assert hb.collect(NOW) == {"send:reviews/a": "waiting"}  # 20 min of a 30 min run so far
    assert json.loads(hb.PRESSURE.read_text())["M1Max"]["checks"] == 3
    assert [p.name for p in tmp_path.iterdir()] == ["pressure.json"]  # written whole, no partial left


def test_a_mac_that_mac_admit_leaves_out_is_reported_and_keeps_its_clock(tmp_path, monkeypatch):
    monkeypatch.setattr(hb, "PRESSURE", tmp_path / "pressure.json")
    hb.PRESSURE.write_text(json.dumps({"M1Max16": {"since": ago(20), "last": ago(10), "checks": 2, "busy": 2}}))
    monkeypatch.setattr(hb, "queues", lambda now, end, save=False: {})
    monkeypatch.setattr(hb, "sample_macs", lambda: [sample("M1Max", 50), sample("M5Max", 50)])
    assert hb.collect(NOW) == {"reach:M1Max16": "The host check cannot sample the M1Max16: "
                                                "it is not in the wm-test config"}
    assert json.loads(hb.PRESSURE.read_text())["M1Max16"]["checks"] == 3


def test_orca_reads_stop_at_the_deadline_and_keep_what_they_read(tmp_path, monkeypatch):
    try:
        hb._orca(hb.time.monotonic(), "run-list")
        raise AssertionError("read past the deadline")
    except TimeoutError:
        pass
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path)
    monkeypatch.setattr(hb, "FLAGGED", tmp_path / "flagged.json")
    hb.FLAGGED.write_text(json.dumps({"worker:ctx_a": {"since": ago(90), "reminded": True}}))
    stuck = {"dispatchId": "ctx_a", "runId": "run_x", "projection": {"attention": {"requiresAction": True}}}
    answers = {"run-list": {"runs": [{"id": "run_x", "objective": "Demo"}]}, "worker-list": {"workers": [stuck]}}

    def orca(end, command, *rest):
        if command not in answers or "--cursor" in rest:
            raise TimeoutError("out of time")
        return answers[command]
    monkeypatch.setattr(hb, "_orca", orca)
    worker = {"worker:ctx_a": '[run_x] An Orca worker in "Demo" is stuck: needs action for 90 min '
                              '(its coordinator was reminded at 30 min)'}
    # The mail read ran out of time, but every worker was read: a worker missing from this report is really clear.
    assert hb.queues(NOW, 0) == {**worker, "orca:mail-unreadable": "The host check could not read Orca: TimeoutError"}
    answers["worker-list"] = {"workers": [stuck], "page": {"nextCursor": "c2"}}  # the second page ran out of time
    assert hb.queues(NOW, 0) == {**worker, "orca:unreadable": "The host check could not read Orca: TimeoutError"}


def test_a_page_whose_sends_cannot_be_read_is_named(tmp_path, monkeypatch):
    # Left out in silence, its waiting Send would read as solved and be mailed again when the file reads again.
    monkeypatch.setattr(hb, "STATE", tmp_path)
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path / "deliveries")
    monkeypatch.setattr(hb, "_orca", lambda *args: {"runs": [], "workers": [], "messages": []})
    waiting = json.dumps({"deliveries": {"d1": {"state": "pending", "created_at": ago(45)}}})
    for project, page in (("reviews", "a"), ("reviews", "b"), ("reviews", "gone"), ("demo", "r"), ("old", "o")):
        (tmp_path / "deliveries" / project).mkdir(parents=True, exist_ok=True)
        (tmp_path / "deliveries" / project / f"{page}.json").write_text(waiting)
    (tmp_path / "reviews.json").write_text(json.dumps({"slugs": {"a": {}, "b": {}}}))  # "gone" is unpublished
    (tmp_path / "demo.json").write_text(json.dumps({"slugs": {"r": {}}}))             # "old" has no project file
    assert sorted(hb.queues(NOW, 0)) == ["send:demo/r#d1", "send:reviews/a#d1", "send:reviews/b#d1"]
    (tmp_path / "deliveries/reviews/b.json").write_text(waiting[:20])
    (tmp_path / "demo.json").write_text("{")
    assert hb.queues(NOW, 0) == {
        "send:reviews/a#d1": "Your Send on the reviews/a page has waited 45 min for its agent to read it",
        "page:reviews/b": "The host check could not read the Sends of the reviews/b page",
        "page:demo/r": "The host check could not read the Sends of the demo/r page"}


def test_the_clock_starts_again_when_the_kind_of_attention_changes(tmp_path):
    # 70 minutes of `input`, then a permission prompt: that prompt is new
    reported, sent = watch(tmp_path, lambda m: {"status": "stale", "categories": ("input",) if m < 70 else ("permission",)}, 140)
    assert reported == [60, 130, 140] and len(sent) == 2


def lead(at, activity="working", seen_min_ago=0.0, status="fresh", categories=("input",), **liveness):
    """A worker as `worker-list --full` gave it on 2026-12-23: flagged `input` while working."""
    seen = int((at.timestamp() - seen_min_ago * 60) * 1000)
    return {"dispatchId": "ctx_lead", "runId": "run_x", "taskId": "task_l", "projection": {
        "stage": {"activity": activity},
        "liveness": {"verdict": "live", "observedAt": seen, "source": "agent_status", **liveness},
        "evidence": {"liveStatus": status, "lastObservedAt": seen},
        "attention": {"requiresAction": True, "categories": list(categories)}}}


def watch(tmp_path, shape, minutes):
    """Run the check every 10 min; shape(minute) -> lead() arguments. Returns (minutes reported to Chang, reminders)."""
    path, sent, reported = tmp_path / "flagged.json", [], []
    for minute in range(0, minutes + 1, 10):
        at = NOW + datetime.timedelta(minutes=minute)
        workers = [lead(at, **shape(minute))]
        if hb.orca_workers(workers, {}, at, hb.load_flagged(path)):
            reported.append(minute)
        hb.remind_flagged(workers, at, lambda *mail: sent.append(mail), path)
    return reported, sent


def test_a_flagged_worker_that_is_working_is_not_stuck_whatever_its_age(tmp_path):
    hb_state = tmp_path / "flagged.json"
    hb_state.write_text(json.dumps({"worker:ctx_lead": {"since": ago(9876), "reminded": True}}))  # the live clock, 12-23 06:30Z
    assert watch(tmp_path, lambda m: {"seen_min_ago": 1}, 120) == ([], [])
    assert hb.load_flagged(hb_state) == {}  # and the old clock is gone
    # one long command, 90 min without a new agent report, still working by Orca's fresh reading
    assert watch(tmp_path, lambda m: {"seen_min_ago": 90}, 120) == ([], [])


def test_a_flagged_worker_that_answered_recently_is_not_stuck(tmp_path):
    # at its prompt at every check, but it finishes a turn every 25 min
    assert watch(tmp_path, lambda m: {"activity": "done", "seen_min_ago": m % 25}, 300) == ([], [])


def test_a_really_stuck_worker_is_still_reported(tmp_path):
    reported, sent = watch(tmp_path, lambda m: {"activity": "done", "seen_min_ago": m}, 200)
    assert reported == list(range(90, 201, 10)) and len(sent) == 1  # quiet 30 min, then the old 60 min clock


@pytest.mark.parametrize("shape", [
    {"categories": ("permission",)},              # waits for a person, whatever else Orca says
    {"categories": ("input", "permission")},
    {"seen_min_ago": 90, "status": "stale"},      # "working" by an old reading
    {"seen_min_ago": 90, "verdict": "unverifiable"},
    {"activity": "done", "source": "terminal"},   # a time that is not the agent's own report
    {"activity": "done", "observedAt": None},
    {"activity": "done", "observedAt": "soon"},
    {"activity": "done", "seen_min_ago": -600},   # a time in the future would hide it for good
    {"seen_min_ago": -600},                       # and so it would while Orca says working
    {"observedAt": None},
    {"observedAt": True},
    {"observedAt": 0},
    {"observedAt": float("nan")},
    {"activity": "done", "seen_min_ago": 1, "status": "stale"},  # an old reading with a recent time
])
def test_unproven_activity_keeps_the_flag(tmp_path, shape):
    reported, sent = watch(tmp_path, lambda m: shape, 100)
    assert reported == [60, 70, 80, 90, 100] and len(sent) == 1


def test_a_stored_clock_in_the_future_starts_again(tmp_path):
    for categories in (("permission",), ("input",)):
        (tmp_path / "flagged.json").write_text(json.dumps({f"{categories[0].replace('input', 'worker')}:ctx_lead": {"since": ago(-600), "reminded": True}}))
        reported, sent = watch(tmp_path, lambda m: {"activity": "done", "status": "stale", "categories": categories}, 80)
        assert reported == [60, 70, 80] and len(sent) == 1


ROOM = 15_040  # variable.value is varchar(15040) in the running Windmill database


def save(monkeypatch, problems, tell=lambda *args: []):
    """What main() hands to wmill for these problems."""
    commands = []
    monkeypatch.setattr(hb, "collect", lambda now, save: problems)
    monkeypatch.setattr(sys, "argv", ["host_backlog.py"])
    monkeypatch.setattr(hb, "tell_leads", tell, raising=False)
    monkeypatch.setattr(hb.subprocess, "run", lambda command, **kw: commands.append(command) or type("Done", (), {"returncode": 0}))
    assert hb.main() == 0
    [value] = [c[3] for c in commands]
    assert len(value) <= ROOM, len(value)
    return json.loads(value)


def test_the_report_to_windmill_has_what_is_changs_what_was_not_read_and_what_no_lead_answered(monkeypatch):
    his = {"send:reviews/a#d1": "Your Send", "permission:ctx_a": "stuck", "page:reviews/b": "not read", "orca:unreadable": "not read"}
    others = {"busy:M1Max": "over", "unread:m1": "mail", "worker:ctx_b": "stuck", "orca:mail-unreadable": "x", "reach:M5Max": "x", "long:j1": "x"}
    got = save(monkeypatch, {**his, **others}, lambda problems, send, path: ["busy:M1Max"])
    assert got == {"at": got["at"], "problems": his, "left_out": 0, "unanswered": ["busy:M1Max"]}


def test_a_failure_while_telling_the_leads_never_costs_the_report(monkeypatch, capsys):
    got = save(monkeypatch, {"send:reviews/a#d1": "Your Send", **BUSY}, lambda *args: 1 / 0)
    assert list(got["problems"]) == ["send:reviews/a#d1"] and "alerts to leads failed" in capsys.readouterr().err


@pytest.mark.parametrize("n", [100, 3000])
def test_a_report_too_long_for_the_variable_says_how_many_are_left_out(monkeypatch, n):
    sends = {f"send:reviews/z-page#{i:024}": "Your Send on the reviews/z-page page has waited 45 min for its agent to read it" for i in range(n)}
    got = save(monkeypatch, {**sends, "page:reviews/y": "not read", "orca:unreadable": "not read"})
    named = [k for k in got["problems"] if k in sends]
    assert named == sorted(sends)[:len(named)] and len(named) > 60 and got["left_out"] == n - len(named)
    assert {"page:reviews/y", "orca:unreadable"} <= set(got["problems"])


LEAD = hb.USAGE_LEAD
BUSY = {"busy:M1Max16": "The M1Max16 has been over its limits"}
MAIL = {"unread:m1": '[run_x] Orca mail to the coordinator of "Demo" unread for 31 min'}


class Orca:
    """Takes tell_leads' messages; refuses the Runs in `refused`, takes those in `lost` but loses the answer."""

    def __init__(self, refused=(), lost=()):
        self.sent, self.refused, self.lost = [], refused, lost

    def __call__(self, run, subject, body, kind):
        if run in self.refused:
            raise KeyError("result")  # what _orca raises for {"ok": false, "error": ...}
        self.sent.append((run, subject, body, kind))
        if run in self.lost:
            raise TimeoutError("runtime_timeout")

    def runs(self):
        return [run for run, *_ in self.sent]


def tell(orca, path, *checks):
    for problems in checks:
        out = hb.tell_leads(problems, orca, path)
    return out


def test_each_problem_goes_to_its_own_lead_once_after_two_checks_and_again_when_it_returns(tmp_path):
    orca, path, both = Orca(), tmp_path / "lead.json", {**BUSY, **MAIL, "send:reviews/a#d1": "Your Send", "permission:ctx_a": "stuck"}
    tell(orca, path, both)
    assert orca.sent == []
    assert tell(orca, path, both, both, both) == []
    assert [(run, subject, kind) for run, subject, _, kind in orca.sent] == [
        ("run_x", "Backlog alert: 1 new problem", "question"), (LEAD, "Backlog alert: 1 new problem", "question")]
    assert "Demo" in orca.sent[0][2] and "over its limits (busy:M1Max16)" in orca.sent[1][2]
    assert not any("Your Send" in body or "permission:" in body for _, _, body, _ in orca.sent)  # Chang's
    assert json.loads(path.read_text()) == {
        "busy:M1Max16": {"seen": 4, "sends": 1, "delivered": True, "run": LEAD}, "unread:m1": {"seen": 4, "sends": 1, "delivered": True, "run": "run_x"}}
    tell(orca, path, MAIL, both)  # the Mac is fine, then busy again for one check
    assert len(orca.sent) == 2
    tell(orca, path, both)
    assert orca.runs() == ["run_x", LEAD, LEAD]
    tell(orca, path, {}, MAIL, {}, MAIL, {})  # never two checks in a row
    assert len(orca.sent) == 3 and json.loads(path.read_text()) == {}


def test_finding_6_what_runs_refuse_goes_to_the_usage_lead_in_one_message(tmp_path):
    path = tmp_path / "lead.json"
    mail = {f"unread:m{i}": f"[run_{i}] Orca mail {i} unread" for i in range(25)}
    orca = Orca(refused=[f"run_{i}" for i in range(25)])
    tell(orca, path, {**mail, **BUSY}, {**mail, **BUSY}, {**mail, **BUSY})
    assert orca.runs() == [LEAD] and orca.sent[0][1] == "Backlog alert: 26 new problems"
    assert all(f"Orca mail {i} unread" in orca.sent[0][2] for i in range(25)) and "busy:M1Max16" in orca.sent[0][2]


def test_finding_5_a_lost_answer_is_sent_three_times_at_most_and_then_reported(tmp_path, capsys):
    path, orca = tmp_path / "lead.json", Orca(lost=("run_x",))
    assert tell(orca, path, {**MAIL, **BUSY}, {**MAIL, **BUSY}) == []
    assert orca.runs() == ["run_x", LEAD]  # one lost answer does not hold back the others, and tells no second lead
    assert tell(orca, path, *[{**MAIL, **BUSY}] * 6) == ["unread:m1"]
    assert orca.runs().count("run_x") == 3 and orca.runs().count(LEAD) == 1
    assert "alert to run_x unanswered" in capsys.readouterr().err
    assert tell(orca, path, {}) == []  # over: forgotten
    orca = Orca(lost=("run_x",))
    tell(orca, path, MAIL, MAIL)
    orca.lost = ()
    assert tell(orca, path, MAIL, MAIL) == [] and orca.runs() == ["run_x"] * 2


def test_what_orca_did_not_take_is_tried_at_every_check_until_the_problem_ends(tmp_path):
    path, orca = tmp_path / "lead.json", Orca(refused=("run_x", LEAD))
    assert tell(orca, path, *[MAIL] * 6) == [] and orca.sent == []
    orca.refused = ("run_x",)
    tell(orca, path, MAIL, MAIL)
    assert orca.runs() == [LEAD]
    orca = Orca(refused=(LEAD,))
    tell(orca, path, {}, BUSY, BUSY)
    orca.refused = ()
    tell(orca, path, {}, {})
    assert orca.sent == []  # it ended before it was sent


def test_finding_5_the_state_survives_a_stop_at_any_point_and_a_bad_file_starts_again(tmp_path, monkeypatch):
    path, orca = tmp_path / "lead.json", Orca()
    tell(orca, path, BUSY)

    def stopped(*mail):
        orca(*mail)
        raise SystemExit  # the process ends while Orca answers
    for _ in range(5):
        try:
            hb.tell_leads(BUSY, stopped, path)
        except SystemExit:
            pass
    assert len(orca.sent) == 3
    before = path.read_text()
    monkeypatch.setattr(hb.os, "replace", lambda *args: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        tell(orca, path, {**BUSY, **MAIL})
    assert path.read_text() == before  # never half written
    monkeypatch.undo()
    for bad in ("[1]", "{", '{"busy:M1Max16": true}'):
        path.write_text(bad)
        orca = Orca()
        tell(orca, path, BUSY, BUSY)
        assert len(orca.sent) == 1, bad


@pytest.mark.parametrize("key, blind", [
    ("unread:m1", "orca:unreadable"), ("unread:m1", "orca:mail-unreadable"), ("question:m1", "orca:mail-unreadable"),
    ("worker:ctx_a", "orca:unreadable"), ("busy:M1Max16", "macs:unreadable"), ("busy:M1Max16", "reach:M1Max16"),
    ("quiet:M1Max16", "reach:M1Max16"), ("windmill:cpu", "windmill:perf-quiet"), ("long:j1", "jobs:unreadable"),
    ("fail:f/a", "jobs:unreadable"), ("long:j1", "queue:full")])
def test_a_check_that_could_not_see_a_problem_neither_ends_it_nor_starts_it_again(tmp_path, key, blind):
    seen, gap = {key: "the problem"}, {blind: "not read"}
    for name, checks in (("a", [seen, seen, gap, gap, seen, seen, seen]), ("b", [seen, gap, seen, gap, seen])):
        orca = Orca()
        tell(orca, tmp_path / name, *checks)
        assert sum("the problem" in body for _, _, body, _ in orca.sent) == 1


def test_a_good_read_of_the_rest_still_ends_a_problem(tmp_path):
    for i, (key, blind) in enumerate((("worker:ctx_a", "orca:mail-unreadable"), ("busy:M1Max16", "reach:M5Max"),
                                      ("fail:f/a", "queue:full"), ("busy:M1Max16", "page:reviews/a"))):
        orca, seen = Orca(), {key: "the problem"}
        tell(orca, tmp_path / str(i), seen, seen, {blind: "not read"}, seen, seen)
        assert sum("the problem" in body for _, _, body, _ in orca.sent) == 2, key


def test_orca_answers_that_prove_nothing_are_not_a_refusal(monkeypatch):
    answer, calls = {}, []
    monkeypatch.setattr(hb.subprocess, "run", lambda command, **kw: calls.append(command) or type("Done", (), {"stdout": json.dumps(answer)}))
    end = hb.time.monotonic() + 60
    unsent = {"requestSent": False}
    for code, data, error in (("runtime_timeout", None, TimeoutError), ("outcome_unknown", None, TimeoutError), ("run_not_found", None, KeyError),
                              ("a_new_code", None, TimeoutError), ("runtime_unavailable", None, TimeoutError), ("runtime_unavailable", unsent, KeyError)):
        answer = {"ok": False, "error": {"code": code, "data": data}}
        with pytest.raises(error):
            hb._mail(end, "run_x", "s", "b", "question")
    answer = {"ok": True, "result": {}}
    assert hb._mail(end, "run_x", "s", "b", "question") == {}
    assert calls[-1] == ["orca", "orchestration", "send", "--from", "run:run_x", "--to", "run:run_x", "--type", "question",
                         "--priority", "high", "--subject", "s", "--body", "b", "--json", "--full"]
    with pytest.raises(KeyError):  # no time left: not sent, so not counted as sent
        hb._mail(hb.time.monotonic(), "run_x", "s", "b")
    assert len(calls) == 7


@pytest.mark.parametrize("answer, tries", [
    ('{"ok": true, "result": {}}', 1), ('{"ok": true, "result": null}', 1),
    ('{"ok": true}', 2), ("{}", 2), ("null", 2), ("[]", 2), ('"ok"', 2), ("", 2), ('{"ok": true, "resu', 2),
    ('{"ok": false}', 2), ('{"ok": false, "error": "no"}', 2), ('{"ok": false, "error": {}}', 2), ('{"ok": false, "error": {"code": null}}', 2),
    ('{"ok": false, "error": {"code": ["x"]}}', 2),
    ('{"ok": false, "error": {"code": "runtime_unavailable"}}', 2), ('{"ok": false, "error": {"code": "runtime_error"}}', 2),
    ('{"ok": false, "error": {"code": "run_not_found"}}', 4), ('{"ok": false, "error": {"code": "runtime_unavailable", "data": {"requestSent": false}}}', 4)])
def test_only_a_clear_refusal_of_orca_sends_a_reminder_at_every_check(tmp_path, monkeypatch, answer, tries):
    calls, mail = [], [q(f"q{i}", 40) for i in range(50)]
    monkeypatch.setattr(hb.subprocess, "run", lambda command, **kw: calls.append(command) or type("Done", (), {"stdout": answer}))
    for minute in (0, 10, 20, 30):
        hb.remind_coordinators(mail, {"ctx_live": "run_x"}, NOW + datetime.timedelta(minutes=minute),
                               lambda *m: hb._mail(hb.time.monotonic() + 60, *m), tmp_path / "r.json")
    assert len(calls) == tries  # one mail for the Run


@pytest.mark.parametrize("answer", ["null", "[]", '{"ok": false, "error": "no"}'])
def test_an_answer_of_orca_that_is_no_answer_is_named_and_stops_nothing(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(hb, "DELIVERIES", tmp_path)
    monkeypatch.setattr(hb.subprocess, "run", lambda command, **kw: type("Done", (), {"stdout": answer}))
    assert list(hb.queues(NOW, hb.time.monotonic() + 60)) == ["orca:unreadable"]


def test_both_files_name_the_same_mailed_schedules():
    watch = (Path(__file__).parents[1] / "scripts/windmill/backlog_watch.ts").read_text()
    ours = watch.split("export const OURS = [")[1].split("];")[0]
    assert [part for part in ours.split('"')[1::2]] == list(hb.MAILED)


def test_windmill_jobs_names_waiting_work_long_runs_and_failing_schedules():
    def job(i, path, scheduled, started=None):
        return {"id": i, "script_path": path, "running": started is not None, "scheduled_for": ago(scheduled), "started_at": started and ago(started)}
    queue = [job("a", "f/image/host_step", 6), job("b", "f/image/host_step", 18), job("d", "f/ops/cleanup", -45),  # next hour: fine
             job("e", "f/ops/notice", 4), job("f", "f/ops/cleanup", 80, 70), job("g", "f/image/host_step", 20, 15)]
    no, yes = {"success": False}, {"success": True}
    runs = {"f/ops/cleanup_schedule": [no, {**no, "canceled": True}, no, no], "f/sweep/board": [yes, no, no], "f/usage/daily": [no, {**no, "canceled": True}, no],
            "f/off": [no, no, no], "f/ops/backlog_watch": [no, no, no]}  # finding 8: the watch fails while this check is silent
    schedules = [{"path": p, "enabled": p != "f/off"} for p in [*runs, *hb.MAILED[1:]]]

    def get(path):
        if path.startswith("jobs/queue"):
            return queue
        if path.startswith("schedules"):
            return schedules
        return runs.get(path.split("schedule_path=")[1].split("&")[0], [])
    found = {
        "wait:f/image/host_step": "f/image/host_step: 2 waiting for a worker, the oldest 18 min",
        "long:f": "f/ops/cleanup has been running 70 min", "fail:f/ops/cleanup_schedule": "f/ops/cleanup_schedule: its last 3 runs failed",
        "missing:u/chang/mac_daily_update": "Schedule u/chang/mac_daily_update is gone, so its failures are no longer mailed (f/ops/backlog_watch OURS)"}
    assert windmill_jobs(NOW, get) == found
    queue += [job(f"n{i}", "f/ops/later", -60) for i in range(100)]
    assert windmill_jobs(NOW, get) == {**found, "queue:full": "Windmill has 100 or more jobs queued or running; only the first 100 were checked"}


def test_slow_windmill_reads_stop_within_the_read_limit(monkeypatch):
    clock = [0]
    monkeypatch.setattr(hb.time, "monotonic", lambda: clock[0])

    def get(path):
        clock[0] += 29
        return [{"path": f"f/{i}", "enabled": True} for i in range(20)] if path.startswith("schedules") else []
    with pytest.raises(TimeoutError):
        windmill_jobs(NOW, get)
    assert 300 < clock[0] <= hb.READ_S


def test_an_unread_alert_goes_to_the_usage_lead_and_the_chain_ends_there():
    def msg(i, run, subject):
        return {"id": i, "created_at": ago(45), "run_id": run, "read": 0, "type": "question", "subject": subject,
                "to_handle": f"run:{run}", "payload": None}
    got = hb.orca_mail([msg("m1", "run_x", "Disk?"), msg("m2", "run_x", "Backlog alert: 1 new problem"),
                        msg("m3", LEAD, "Backlog alert: 2 new problems"), msg("m4", LEAD, "Disk?")], {}, {}, NOW)
    assert {k: v.split(" ")[0] for k, v in got.items()} == {"unread:m1": "[run_x]", "unread:m2": "Orca", "unread:m4": f"[{LEAD}]"}


def test_the_reminders_no_longer_say_chang_is_mailed_except_for_a_permission_prompt(tmp_path):
    bodies = []
    hb.remind_coordinators([q("q1", 31)], {"ctx_live": "run_x"}, NOW, lambda *mail: bodies.append(mail[2]), tmp_path / "r.json")
    for why in ("input", "permission"):
        (tmp_path / "f.json").write_text(json.dumps({f"{why.replace('input', 'worker')}:ctx_a": {"since": ago(31)}}))
        hb.remind_flagged([flagged_worker("ctx_a", why)], NOW, lambda *mail: bodies.append(mail[2]), tmp_path / "f.json")
    assert ["Chang is mailed" in body for body in bodies] == [False, False, True]
