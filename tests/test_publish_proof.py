"""A version publish may skip the slow route checks only on proof it can trust.

A full check (origin, tailscale, public browser) leaves proof in the page's
registry record. The next version onto the same server process and the same
check URLs, within the hour, runs only the loopback origin check. Everything
else runs the whole chain: a new or restarted server, a changed destination,
missing, malformed or stale proof, a clock that jumped, a concurrent failure,
or a refused or failed publish.
"""

import contextlib
import http.server
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_annotate import cli, delivery, sync_server, verify
from agent_annotate.review_versions import read_draft, stage
from agent_annotate.verify import FAIL, PASS, UNAVAILABLE, StageResult

FULL = ["origin", "tailscale", "public"]


@pytest.fixture
def page(tmp_path, monkeypatch):
    """A registered page serving on pid 4242 with v1-v3 staged. The registry is real; probes are faked."""
    slug_dir = tmp_path / "demo"
    (slug_dir / "versions").mkdir(parents=True)
    (slug_dir / "versions" / "v0.html").write_text("<p data-anchor-id='s:a'>current</p>")
    (slug_dir / "current.html").symlink_to("versions/v0.html")
    for version in ("v1", "v2", "v3"):
        (slug_dir / "versions" / f"{version}.html").write_text("<p data-anchor-id='s:a'>a</p>")
        stage(slug_dir, version, "", None, {})
    for name in ("STATE_DIR", "LOCK_DIR", "BUS_ROOT"):
        monkeypatch.setattr(cli, name, tmp_path / name.lower())
    cli.STATE_DIR.mkdir()
    monkeypatch.setenv("ANNOTATE_VERSION_GUARD", "0")
    monkeypatch.setattr(cli, "_project_config", lambda project: {})
    monkeypatch.setattr(cli, "_live_tailnet_host", lambda: None)
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: pid == 4242)
    monkeypatch.setattr(cli, "_ensure_shim_installed", lambda: (False, None))
    monkeypatch.setattr(delivery, "_target_exited", lambda target: False)
    monkeypatch.setattr(delivery, "capture_target", lambda *a: None)

    p = SimpleNamespace(dir=slug_dir, calls=[], instance="server-1", public=PASS, hook=lambda name: None,
                        bus=tmp_path / "events.ndjson")

    def http(name, url, **kw):
        p.calls.append(name)
        p.hook(name)
        result = StageResult(name, url, PASS, "ok")
        result.instance = p.instance if name == "origin" else None
        return result

    def browser(name, url, **kw):
        p.calls.append(name)
        p.hook(name)
        return StageResult(name, url, p.public, "rendered")

    monkeypatch.setattr(verify, "probe_http", http)
    monkeypatch.setattr(verify, "probe_browser", browser)

    def load():
        return cli._load_state_for_project("scratch")["slugs"]["demo"]

    def save(record):
        cli._save_state_for_project("scratch", {"project": "scratch", "slugs": {"demo": record}})

    def change(**fields):
        record = load()
        record.update(fields)
        save(record)

    def gate(candidate=None):
        p.calls.clear()
        return cli._run_gate(load(), SimpleNamespace(candidate_version=candidate, verify_timeout=1.0))

    def publish(candidate=None):
        p.calls.clear()
        out = io.StringIO()
        args = SimpleNamespace(candidate_version=candidate, verify_timeout=1.0, slug_dir=str(slug_dir), project=None,
                               transport=None, skip_js_lint=True, hostname=None, path_prefix=None)
        with contextlib.redirect_stdout(out):
            rc = cli.cmd_publish(args)
        return rc, out.getvalue()

    p.load, p.save, p.change, p.gate, p.publish = load, save, change, gate, publish
    save({"slug": "demo", "project": "scratch", "slug_dir": str(slug_dir), "pid": 4242, "port": 18701,
          "transport": "cloudflare_tailscale", "public_base_path": "/demo",
          "url": "https://host.ts.net:8456/demo/", "public_url": "https://public.example.com/demo/",
          "local_url": "http://127.0.0.1:18701/", "bus_file": str(p.bus),
          "transport_details": {"tailscale": {"hostname": "host.ts.net", "https_port": 8456}}})
    return p


def _seed(page):
    assert page.publish()[0] == 0
    assert page.calls == FULL and page.load()["verified_route"]


def test_a_version_on_the_same_server_and_route_checks_only_loopback(page):
    _seed(page)
    before = page.load()
    report = page.gate("v1")
    assert page.calls == ["origin"]
    assert "0 min ago" in report.skipped
    assert read_draft(page.dir, "v1")["verified"] is True
    assert page.load() == before  # the full check's record stands


@pytest.mark.parametrize("change", ["pid", "port", "public_base_path", "transport", "url", "unverified"])
def test_a_new_server_mount_or_route_runs_every_stage(page, change):
    _seed(page)
    page.change(**({"verified": False} if change == "unverified" else
                   {change: {"pid": 4243, "port": 18702, "public_base_path": "/moved",
                             "transport": "cloudflare", "url": "https://host.ts.net:8457/demo/"}[change]}))
    report = page.gate("v1")
    assert page.calls == FULL and not report.skipped


# 1 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("create_s, render_s", [(0, 12), (8, 38)])
def test_a_slow_first_render_main_accepts_still_passes(monkeypatch, create_s, render_s):
    """Main's waits: tab creation does not eat render time, and each orca call gets its own minute."""
    clock = SimpleNamespace(now=0.0, sleep=lambda s: None)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(verify, "time", clock)
    evals = []

    def orca(argv, timeout=60.0):
        took = create_s if argv[:2] == ["tab", "create"] else render_s if argv[0] == "eval" and evals else 0
        if took > timeout:
            raise RuntimeError(f"`orca {argv[0]}` did not answer within {timeout:.0f} s")
        clock.now += took
        if argv[0] == "eval":
            evals.append(timeout)
            return {"result": {"result": {"contentLen": 900 if len(evals) > 1 else 0,
                                          "anchors": 4 if len(evals) > 1 else 0}}}
        return {"result": {"browserPageId": "p1"}}

    monkeypatch.setattr(verify, "_orca", orca)
    result = verify.probe_browser("public", "https://host.ts.net/demo/", timeout=45, poll_interval=0)
    assert result.status == PASS, result.detail


def test_a_stuck_orca_call_is_named(monkeypatch):
    def run(argv, **kw):
        raise verify.subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(verify.subprocess, "run", run)
    result = verify.probe_browser("public", "https://host.ts.net/demo/", timeout=2)
    assert result.status == UNAVAILABLE and "`orca tab create` did not answer within 60 s" in result.detail


# 2 ───────────────────────────────────────────────────────────────────────────
def test_the_origin_check_reads_the_server_process_instance(tmp_path):
    directory = tmp_path / "review"
    directory.mkdir()
    (directory / "current.html").write_text('<p data-anchor-id="s:a">A</p>')
    handler = sync_server.make_handler(artifact_dir=directory, public_base_path="", slug="review",
                                       bus_dir=tmp_path / "bus", skill_dir=sync_server.WEB_DIR)
    for port in range(18700, 18720):
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    else:
        pytest.skip("no sandbox port free")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        result = verify.probe_http("origin", f"http://127.0.0.1:{port}/", timeout=5)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(2)
    assert result.status == PASS and result.instance == sync_server._INSTANCE


def test_a_server_restarted_on_the_same_pid_and_port_runs_every_stage(page, monkeypatch):
    _seed(page)
    page.instance = "server-2"  # restarted outside annotate; the OS recycled pid and port
    report = page.gate("v1")
    assert page.calls == FULL and not report.skipped
    assert page.load()["verified_route"]["instance"] == "server-2"

    # A revive through annotate drops the proof outright.
    record = page.load()
    monkeypatch.setattr(cli, "_running_servers", lambda **kw: {})
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: False)
    monkeypatch.setattr(cli, "_find_free_port_after", lambda *a, **kw: 18701)
    monkeypatch.setattr(cli, "_reroute", lambda *a: (record["url"], record["transport_details"], "/demo", None))
    monkeypatch.setattr(cli, "_start_server", lambda *a: 4242)
    monkeypatch.setattr(cli, "_wait_listening", lambda *a, **k: True)
    assert cli._revive_one("scratch", "demo", {}, False)[0] == "revived"
    assert not page.load().get("verified_route")


# 3 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("moved", ["public_url", "tailscale port"])
def test_the_proof_covers_every_url_the_checks_probe(page, moved):
    _seed(page)
    if moved == "public_url":
        page.change(public_url="https://public.example.com/repointed/")
    else:
        page.change(transport_details={"tailscale": {"hostname": "host.ts.net", "https_port": 8457}})
    page.gate("v1")
    assert page.calls == FULL


# 4 ───────────────────────────────────────────────────────────────────────────
def test_only_a_full_pass_with_the_browser_is_proof(page):
    page.change(public_url=None)
    page.publish()
    assert page.calls == ["origin", "tailscale"] and page.load()["verified"] is True
    assert not page.load().get("verified_route")
    page.gate("v1")
    assert page.calls == ["origin", "tailscale"]


def test_a_loopback_only_publish_says_so(page):
    assert page.publish()[0] == 0
    assert page.calls == FULL
    rc, out = page.publish("v1")
    assert rc == 0 and page.calls == ["origin"]
    assert "re-verified" not in out and "loopback check only" in out
    assert "SKIP  tailscale and public checks: not run; they last passed 0 min ago" in out
    event = json.loads(page.bus.read_text().splitlines()[-1])
    assert event["event"] == "page_published" and event["verified"] is False
    assert event["checked"] == "loopback only" and event["route_checked_at"].endswith("Z")


# 5 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("proof", ["not-an-object", {"at": "not-a-timestamp"}, {"at": {"unexpected": True}},
                                   [], 7, {"route": None, "at": None, "mono": None, "instance": None}])
def test_malformed_proof_runs_the_full_checks(page, proof):
    _seed(page)
    page.change(verified_route=proof)
    report = page.gate("v1")
    assert page.calls == FULL and not report.skipped


@pytest.mark.parametrize("field, bad", [
    ("at", "same as string"), ("at", 10**400), ("at", float("inf")), ("at", float("nan")), ("at", 5),
    ("mono", True), ("instance", 5), ("instance", ""), ("epoch", "0"), ("epoch", False),
    ("extra", None),
])
def test_any_proof_value_off_shape_runs_the_full_checks_and_never_raises(page, field, bad):
    _seed(page)
    proof = page.load()["verified_route"]
    proof[field] = str(proof["at"]) if bad == "same as string" else bad
    page.change(verified_route=proof)
    rc, out = page.publish("v1")  # through the receipt and the bus event
    assert rc == 0 and page.calls == FULL and "loopback check only" not in out


# 6 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("wall_min, boot_min, loopback", [
    (40, 40, True),     # an ordinary later publish
    (31, 61, False),    # wall clock set back 30 min: the proof is 61 min old
    (61, 31, False),    # wall clock set forward
    (61, 61, False),    # simply old
    (10, -50, False),   # rebooted: the boot clock restarted below the proof's
])
def test_clock_changes_cannot_stretch_the_proof(page, monkeypatch, wall_min, boot_min, loopback):
    clock = SimpleNamespace(wall=time.time(), boot=time.monotonic(), sleep=time.sleep)
    clock.time, clock.monotonic = (lambda: clock.wall), (lambda: clock.boot)
    monkeypatch.setattr(cli, "time", clock)
    _seed(page)
    clock.wall += wall_min * 60
    clock.boot += boot_min * 60
    page.gate("v1")
    assert page.calls == (["origin"] if loopback else FULL)


# 7 ───────────────────────────────────────────────────────────────────────────
def test_a_concurrent_recorded_failure_wins_over_a_loopback_result(page):
    _seed(page)
    entered, resume = threading.Event(), threading.Event()
    version_thread = []

    def hook(name):
        if name == "origin" and version_thread and threading.get_ident() == version_thread[0]:
            entered.set()
            assert resume.wait(5)

    def version():
        version_thread.append(threading.get_ident())
        return cli._run_gate(page.load(), SimpleNamespace(candidate_version="v1", verify_timeout=1.0))

    page.hook = hook
    with ThreadPoolExecutor(1) as pool:
        paused = pool.submit(version)
        assert entered.wait(5)
        page.public = FAIL
        page.publish()  # a full check that records the broken public route
        assert page.load()["verified"] is False
        resume.set()
        report = paused.result(timeout=5)
    assert not report.skipped and not report.fully_verified
    assert read_draft(page.dir, "v1").get("verified") is not True
    assert page.load()["verified"] is False
    page.public = PASS
    page.gate("v2")
    assert page.calls == FULL


def _paused(page, monkeypatch, run, where):
    """Run `run` on a thread that pauses at `where` ("origin", or "save" before its registry write);
    returns (pool future, entered event, resume event)."""
    entered, resume, mine = threading.Event(), threading.Event(), []

    def pause():
        if mine and threading.get_ident() == mine[0] and not entered.is_set():
            entered.set()
            assert resume.wait(5)

    page.hook = lambda name: pause() if name == where else None
    save = cli._save_gate
    monkeypatch.setattr(cli, "_save_gate", lambda *a: (pause() if where == "save" else None, save(*a))[1])
    pool = ThreadPoolExecutor(1)
    future = pool.submit(lambda: (mine.append(threading.get_ident()), run())[1])
    assert entered.wait(5)
    return pool, future, resume


def test_an_older_full_pass_never_overwrites_a_newer_recorded_failure(page, monkeypatch):
    _seed(page)
    pool, paused, resume = _paused(page, monkeypatch, lambda: page.gate(), "save")  # passed, not yet saved
    page.public = FAIL
    page.publish()  # a later full check records the failure
    resume.set()
    paused.result(timeout=5)
    pool.shutdown()
    assert page.load()["verified"] is False and not page.load()["verified_route"]
    page.gate("v1")
    assert page.calls == FULL


def test_a_loopback_result_overtaken_by_a_moved_route_checks_the_route_as_it_is_now(page, monkeypatch):
    _seed(page)
    moved = "https://public.example.com/repointed/"
    browser = verify.probe_browser
    monkeypatch.setattr(verify, "probe_browser", lambda name, url, **kw: (
        StageResult(name, url, FAIL, "new route broken") if url.startswith(moved) else browser(name, url, **kw)))
    pool, paused, resume = _paused(page, monkeypatch, lambda: page.gate("v1"), "origin")
    page.change(public_url=moved)
    page.publish()  # records the failure on the new destination
    resume.set()
    report = paused.result(timeout=5)
    pool.shutdown()
    assert report.stages[-1].url.startswith(moved) and not report.fully_verified
    assert page.load()["verified"] is False and read_draft(page.dir, "v1").get("verified") is not True


# 4 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("refusal", ["VERSION_TAKEN", "NUMBERS_TAKEN", "current version", "crash", "went live"])
def test_every_refusal_after_a_loopback_gate_sends_the_next_through_every_check(page, monkeypatch, refusal):
    _seed(page)
    page.gate("v1")
    assert page.calls == ["origin"]
    error = {"VERSION_TAKEN": "v1 is already visible", "NUMBERS_TAKEN": "card number 4 is already used"}

    def api(record, method, path, body, author):
        if refusal == "crash":
            raise ConnectionResetError("server went away")
        if method == "GET":
            return 200, {"review_ready": True}
        return (409, {"error": error[refusal]}) if refusal in error else (200, {})

    monkeypatch.setattr(cli, "_api", api)
    if refusal == "current version":
        monkeypatch.setattr(cli, "_read_meta", lambda slug_dir: {"current": "v3"})
    with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(ConnectionResetError):
        rc = cli._commit_review(page.load(), "v1", [], "agent:test",
                                renumber=refusal == "NUMBERS_TAKEN", newest=refusal != "NUMBERS_TAKEN")
        assert rc == {"VERSION_TAKEN": cli.VERSION_TAKEN, "NUMBERS_TAKEN": cli.NUMBERS_TAKEN,
                      "current version": cli.VERSION_TAKEN, "went live": 0}[refusal]
    page.gate("v2")
    assert page.calls == (["origin"] if refusal == "went live" else FULL)


# 5 ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("status", [FAIL, UNAVAILABLE])
def test_a_failed_check_voids_proof_even_when_the_registry_lock_times_out(page, monkeypatch, status):
    _seed(page)

    @contextlib.contextmanager
    def stuck(path):
        raise TimeoutError(f"timed out after 30s waiting for lock {path}")
        yield

    page.public = status
    with monkeypatch.context() as m, contextlib.redirect_stderr(io.StringIO()) as err:
        m.setattr(cli, "_flock", stuck)
        page.gate()
    assert "verification result not recorded" in err.getvalue()
    assert page.load()["verified_route"]  # the registry still holds it, but it is void
    page.public = PASS
    page.gate("v1")
    assert page.calls == FULL


# 8 ───────────────────────────────────────────────────────────────────────────
def test_a_version_refused_at_commit_sends_the_next_through_every_check(page, monkeypatch):
    _seed(page)
    page.gate("v1")
    assert page.calls == ["origin"]
    monkeypatch.setattr(cli, "_api", lambda record, method, path, body, author: (
        (200, {"review_ready": True}) if method == "GET" else (409, {"error": "refused"})))
    with contextlib.redirect_stderr(io.StringIO()):
        assert cli._commit_review(page.load(), "v1", [], "agent:test") == 2
    page.gate("v2")
    assert page.calls == FULL


def test_review3_6_a_live_version_never_waits_behind_another_publishs_registry_lock(page, monkeypatch):
    """Re-stamping proof after the commit is optional: with the lock held elsewhere it is skipped, not awaited."""
    import fcntl
    _seed(page)
    page.gate("v1")
    monkeypatch.setattr(cli, "_api", lambda record, method, path, body, author: (
        200, {"review_ready": True} if method == "GET" else {}))
    with open(cli._state_lock_path("scratch"), "a+") as held:  # another publish holds the registry lock
        fcntl.flock(held.fileno(), fcntl.LOCK_EX)
        started = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            assert cli._commit_review(page.load(), "v1", [], "agent:test") == 0
        assert time.monotonic() - started < 2
    page.gate("v2")
    assert page.calls == FULL  # the proof stayed void


def test_review3_7_a_failed_first_version_prints_todays_message(page, monkeypatch):
    stages = [{"name": "origin", "status": "pass", "detail": "ok"},
              {"name": "public", "status": "fail", "detail": "orca tab create returned no page id: {'result': {}}"}]
    record = {**page.load(), "verify_stages": stages}
    for current, detail in ((None, ""), ("v0", " (public stage: orca tab create returned no page id: {'result': {}})")):
        monkeypatch.setattr(cli, "_read_meta", lambda slug_dir, current=current: {"current": current})
        with contextlib.redirect_stderr(io.StringIO()) as err:
            assert cli._commit_review(record, "v1", [], "agent:test") == 2
        assert err.getvalue() == cli._with_fix(f"ERROR: cannot read the staged version: server checks did not all pass"
                                               f"{detail} · fix: rerun the publish", "rerun the publish") + "\n"


@pytest.mark.parametrize("status", [FAIL, UNAVAILABLE])
def test_a_failed_check_leaves_no_proof(page, status):
    _seed(page)
    page.public = status
    page.publish()
    assert page.load()["verified_route"] is None
    page.public = PASS
    page.gate("v1")
    assert page.calls == FULL


def test_a_deployment_restart_drops_the_proof(page, monkeypatch):
    from agent_annotate import deployment
    _seed(page)
    monkeypatch.setattr(deployment, "_identity", lambda record, **k: {"pid": 4242, "argv": [], "python": "/x/python"})
    monkeypatch.setattr(deployment, "_stop", lambda *a, **k: None)
    monkeypatch.setattr(deployment, "_spawn", lambda *a: 4242)
    monkeypatch.setattr(deployment, "_verify_server", lambda *a: {})
    assert deployment._restart("scratch", "demo", Path("/x/python"), {}, argv=["x"])["ok"]
    assert not page.load().get("verified_route")
