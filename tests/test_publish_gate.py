"""`annotate publish` must not print a URL for a page that does not render.

Every working page on this machine was finished by hand because publish
reported success from a route it had never loaded. The gate below is the
contract: a URL appears in the output only after the page has been read back,
and "could not check" is reported as UNVERIFIED rather than as success.
"""

import json
from types import SimpleNamespace

import pytest

from agent_annotate import cli
from agent_annotate.verify import FAIL, PASS, UNAVAILABLE, StageResult, VerifyReport

PUBLIC_URL = "https://reviews.example.com/demo/"


@pytest.fixture
def published(tmp_path, monkeypatch):
    """A slug ready to publish, with every side effect stubbed but the gate."""
    slug_dir = tmp_path / "reviews" / "demo"
    (slug_dir / "versions").mkdir(parents=True)
    (slug_dir / "versions" / "v1.html").write_text(
        "<html><body><p data-anchor-id='s:a'>a</p></body></html>", encoding="utf-8")

    saved = {}
    monkeypatch.setattr(cli, "_load_projects_toml", lambda: {})
    monkeypatch.setattr(cli, "_check_js_lint", lambda p, skip=False: (True, []))
    monkeypatch.setattr(cli, "_load_state_for_project",
                        lambda project: {"project": project, "slugs": {}})
    monkeypatch.setattr(cli, "_save_state_for_project",
                        lambda project, state: saved.update(state["slugs"]))
    monkeypatch.setattr(cli, "_find_free_port_after", lambda start, registered_pid=None: 8900)
    monkeypatch.setattr(cli, "_start_server", lambda *a, **k: 4242)
    monkeypatch.setattr(cli, "BUS_ROOT", tmp_path / "bus")
    monkeypatch.setattr(cli, "_registry_entries", lambda: [])
    monkeypatch.setattr(cli, "_live_tailnet_host", lambda: None)

    transport_calls = []

    def _publish(slug, port, **opts):
        transport_calls.append(opts)
        details = {"transport": "cloudflare_tailscale", "https_port": 8456,
                   "tailscale": {"hostname": "host.ts.net", "https_port": 8456}}
        if opts.get("public"):
            details["public_url"] = "https://public.example.com/demo/"
        return {"url": PUBLIC_URL, "details": details}

    transport = SimpleNamespace(publish=_publish)
    monkeypatch.setattr("agent_annotate.transports.load", lambda name: transport)

    return SimpleNamespace(slug_dir=slug_dir, saved=saved, transport_calls=transport_calls)


def _args(slug_dir, **over):
    base = dict(slug_dir=str(slug_dir), project=None, port=None,
                transport="cloudflare_tailscale", hostname="reviews.example.com",
                path_prefix=None, skip_js_lint=True, no_verify=False,
                verify_timeout=1.0)
    base.update(over)
    return SimpleNamespace(**base)


def _report(*stages):
    return VerifyReport([StageResult(n, f"http://x/{n}", s, d)
                         for n, s, d in stages])


def test_publish_title_is_stable_until_explicitly_renamed(published, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(("origin", PASS, "ok")))
    assert cli.cmd_publish(_args(published.slug_dir, title="Assessment")) == 0
    assert "annotate publish — Assessment" in capsys.readouterr().out
    assert cli.cmd_publish(_args(published.slug_dir)) == 0
    assert cli._read_meta(published.slug_dir)["name"] == "Assessment"
    assert cli.cmd_publish(_args(published.slug_dir, title="Assessment and evidence")) == 0
    assert cli._read_meta(published.slug_dir)["name"] == "Assessment and evidence"
    assert published.saved["demo"]["url"] == PUBLIC_URL


def test_republish_preserves_storage_hold_and_reason(published, monkeypatch):
    previous = {"slug_dir": str(published.slug_dir), "port": 18790,
                "db_hold": "held for this rollout", "db_reason": "held for this rollout"}
    monkeypatch.setattr(cli, "_load_state_for_project", lambda project: {"project": project, "slugs": {"demo": previous}})
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: False)
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(("origin", PASS, "ok")))
    assert cli.cmd_publish(_args(published.slug_dir)) == 0
    assert published.saved["demo"]["db_hold"] == previous["db_hold"]
    assert published.saved["demo"]["db_reason"] == previous["db_reason"]


def test_a_failing_stage_suppresses_the_url_and_exits_nonzero(published, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", FAIL, "connection refused"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 1
    assert PUBLIC_URL not in out
    assert "NOT PUBLISHED" in out
    assert "origin stage failed" in out


def test_a_broken_public_route_warns_but_prints_the_tailnet_url(published, monkeypatch, capsys):
    """The tailnet URL is the page's URL; Cloudflare only serves outside
    reviewers, so its 502 must not withhold a page that works."""
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "shell + 3 anchors"),
        ("tailscale", PASS, "shell + 3 anchors"),
        ("public", FAIL, "Cloudflare 502 — the tunnel could not reach the origin"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 0
    assert PUBLIC_URL in out
    assert "NOT PUBLISHED" not in out
    assert "WARN           public URL failed (Cloudflare 502" in out


def test_the_failing_stage_is_named_so_the_broken_hop_is_obvious(published, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "ok"),
        ("tailscale", FAIL, "connection refused"),
    ))

    cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert "tailscale stage failed" in out
    assert "FAIL  tailscale" in out


def test_all_stages_passing_prints_the_url(published, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "shell + 3 anchors in /content"),
        ("tailscale", PASS, "shell + 3 anchors in /content"),
        ("public", PASS, "rendered 30610 bytes with 11 anchors"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 0
    assert PUBLIC_URL in out
    assert "UNVERIFIED" not in out
    assert published.saved["demo"]["verified"] is True


def test_an_unreachable_browser_prints_the_url_but_says_unverified(published, monkeypatch, capsys):
    """Degrading to a warning is correct; degrading to silence is not."""
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "ok"),
        ("public", UNAVAILABLE, "`orca` is not on PATH"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 0
    assert PUBLIC_URL in out
    assert "UNVERIFIED" in out
    assert "authenticated browser" in out
    assert published.saved["demo"]["verified"] is False


def test_one_url_unless_public_is_asked_for(published, monkeypatch, capsys):
    """Agents hand over whatever publish prints first. It prints one URL now;
    --public adds the Cloudflare route for a reviewer outside the tailnet."""
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "ok"), ("tailscale", PASS, "ok")))
    assert cli.cmd_publish(_args(published.slug_dir)) == 0
    out = capsys.readouterr().out
    assert published.transport_calls[-1]["public"] is False
    assert "Public URL" not in out
    assert "PID:" not in out and "NDJSON" not in out

    published.saved.clear()
    assert cli.cmd_publish(_args(published.slug_dir, public=True)) == 0
    out = capsys.readouterr().out
    assert published.transport_calls[-1]["public"] is True
    assert "Public URL:    https://public.example.com/demo/" in out
    assert published.saved["demo"]["public_url"] == "https://public.example.com/demo/"


def test_no_verify_says_so_instead_of_claiming_success(published, capsys):
    rc = cli.cmd_publish(_args(published.slug_dir, no_verify=True))
    out = capsys.readouterr().out

    assert rc == 0
    assert "UNVERIFIED" in out
    assert "--no-verify" in out
    assert "verified" not in published.saved["demo"]


def test_a_failed_page_is_still_recorded_so_it_can_be_torn_down(published, monkeypatch, capsys):
    """Leaving a running server out of the state file strands it: neither
    `annotate status` nor `annotate unpublish` can see it."""
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", FAIL, "connection refused"),
    ))

    cli.cmd_publish(_args(published.slug_dir))

    rec = published.saved["demo"]
    assert rec["pid"] == 4242
    assert rec["port"] == 8900
    assert rec["verified"] is False
    assert rec["verify_stages"][0]["status"] == FAIL


def test_publish_repairs_the_slug_dir_before_serving_it(published, monkeypatch, capsys):
    """The dangling-symlink and missing-history repairs run as part of a normal
    publish, not as a separate command nobody knew to run."""
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "ok"),
    ))
    slug_dir = published.slug_dir
    (slug_dir / "current.html").symlink_to("v1.html")  # the broken form

    rc = cli.cmd_publish(_args(slug_dir))
    out = capsys.readouterr().out

    assert rc == 0
    assert (slug_dir / "current.html").exists()
    meta = json.loads((slug_dir / "current.meta.json").read_text())
    assert meta["current"] == "v1"
    assert [h["version"] for h in meta["history"]] == ["v1"]
    assert "Repaired" in out


def test_an_already_running_slug_is_re_verified_not_waved_through(
        published, monkeypatch, capsys):
    """A live process is not proof the page renders. This branch used to print
    the recorded URL and exit 0, so re-running publish on a page that had just
    failed the gate reported it as fine."""
    monkeypatch.setattr(cli, "_load_state_for_project", lambda project: {
        "project": project,
        "slugs": {"demo": {"slug": "demo", "pid": 4242, "port": 8900,
                           "url": PUBLIC_URL, "local_url": "http://localhost:8900/",
                           "transport": "cloudflare_tailscale",
                           "public_base_path": "/demo",
                           "transport_details": {}, "bus_file": "/tmp/b.ndjson"}},
    })
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: True)
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", FAIL, "connection refused"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 1
    assert PUBLIC_URL not in out
    assert "NOT PUBLISHED" in out


def test_an_already_running_healthy_slug_prints_its_url(published, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_load_state_for_project", lambda project: {
        "project": project,
        "slugs": {"demo": {"slug": "demo", "pid": 4242, "port": 8900,
                           "url": PUBLIC_URL, "local_url": "http://localhost:8900/",
                           "transport": "cloudflare_tailscale",
                           "public_base_path": "/demo",
                           "transport_details": {}, "bus_file": "/tmp/b.ndjson"}},
    })
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: True)
    monkeypatch.setattr(cli, "_verify_published", lambda *a, **k: _report(
        ("origin", PASS, "ok"), ("public", PASS, "rendered 900 bytes with 4 anchors"),
    ))

    rc = cli.cmd_publish(_args(published.slug_dir))
    out = capsys.readouterr().out

    assert rc == 0
    assert PUBLIC_URL in out
    assert "Already running" in out
    assert "re-verified in place" in out


def test_an_unpublishable_slug_dir_fails_before_starting_a_server(published, capsys):
    slug_dir = published.slug_dir
    (slug_dir / "versions" / "v2.html").write_text("<html></html>")
    (slug_dir / "versions" / "v3.html").write_text("<html></html>")

    rc = cli.cmd_publish(_args(slug_dir))
    err = capsys.readouterr().err

    assert rc == 2
    assert "publish-version" in err
    assert published.saved == {}


def test_funnel_publish_with_vanished_browser_keeps_the_review_staged(published, monkeypatch, capsys):
    from pathlib import Path

    from agent_annotate import pagegen, verify

    source = published.slug_dir.parent / "page.md"
    source.write_text((Path(__file__).parent / "fixtures/full_review.md").read_text())
    monkeypatch.setattr(verify, "probe_http", lambda name, url, **kw: StageResult(name, url, PASS, "ok"))

    def orca(argv, timeout=60.0):
        if argv[:2] == ["tab", "create"]:
            return {"result": {"browserPageId": "gone"}}
        raise RuntimeError("browser_tab_not_found")

    monkeypatch.setattr(verify, "_orca", orca)
    def publish(directory, args):
        publish_args = _args(directory, transport="funnel", verify_timeout=0)
        publish_args.candidate_version = args.candidate_version
        return cli.cmd_publish(publish_args)
    monkeypatch.setattr(pagegen, "_call_publish", publish)
    asked = []
    monkeypatch.setattr(cli, "_resolve_scoped_slug", lambda *args: ("reviews", "demo", published.saved["demo"]))

    def api(record, method, path, body, author):
        if method == "GET":
            return 200, {"review_ready": True}
        asked.append((method, path, body))
        return 200, {"ids": ["q1", "q2", "q3"], "created": 3, "updated": 0}

    monkeypatch.setattr(cli, "_api", api)
    args = SimpleNamespace(slug_dir=str(published.slug_dir), from_file=str(source),
                           version="v1", label=None, project="reviews", publish=True, ask=True)
    assert pagegen.cmd_new(args) == 2
    out = capsys.readouterr().out
    assert "public browser check skipped" in out
    assert "browser_tab_not_found" in out
    assert not asked
    assert not cli._read_meta(published.slug_dir).get("current")
    assert published.saved["demo"]["verified"] is False


@pytest.fixture
def staged(tmp_path, monkeypatch):
    """A serving, verified page with v1 staged and every probe recorded."""
    import time

    from agent_annotate import verify
    from agent_annotate.review_versions import stage

    slug_dir = tmp_path / "demo"
    (slug_dir / "versions").mkdir(parents=True)
    (slug_dir / "versions" / "v1.html").write_text("<p data-anchor-id='s:a'>a</p>")
    stage(slug_dir, "v1", "", None, {})
    record = {"slug_dir": str(slug_dir), "pid": 4242, "port": 18701, "url": PUBLIC_URL,
              "transport": "cloudflare_tailscale", "public_base_path": "/demo",
              "public_url": "https://public.example.com/demo/",
              "transport_details": {"tailscale": {"hostname": "host.ts.net", "https_port": 8456}},
              "verified": True}
    record["verified_route"] = {"route": cli._route_key(record), "at": time.time() - 60}
    calls = []

    def http(name, url, **kw):
        calls.append(name)
        return StageResult(name, url, PASS, "ok")

    def browser(name, url, **kw):
        calls.append(name)
        return StageResult(name, url, PASS, "rendered")

    monkeypatch.setattr(verify, "probe_http", http)
    monkeypatch.setattr(verify, "probe_browser", browser)
    return SimpleNamespace(record=record, calls=calls, args=SimpleNamespace(candidate_version="v1", verify_timeout=1.0))


def test_a_version_on_the_same_server_and_route_checks_only_loopback(staged, monkeypatch):
    from agent_annotate import verify
    from agent_annotate.review_versions import read_draft

    def no_browser(*a, **k):
        raise AssertionError("the public browser check ran")

    monkeypatch.setattr(verify, "probe_browser", no_browser)
    report = cli._run_gate(staged.record, staged.args)
    assert staged.calls == ["origin"]
    assert staged.record["verified"] is True
    assert "1 min ago" in report.skipped
    assert read_draft(staged.record["slug_dir"], "v1")["verified"] is True


@pytest.mark.parametrize("change", ["first publish", "pid", "public_base_path", "transport", "url", "old check", "unverified"])
def test_a_new_server_route_or_old_check_runs_every_stage(staged, change):
    last = staged.record["verified_route"]
    if change == "first publish":
        del staged.record["verified_route"]
    elif change == "old check":
        last["at"] -= cli.FULL_CHECK_MAX_AGE_S
    elif change == "unverified":
        staged.record["verified"] = False
    else:
        last["route"][change] = "before"
    report = cli._run_gate(staged.record, staged.args)
    assert staged.calls == ["origin", "tailscale", "public"]
    assert not report.skipped
    assert staged.record["verified_route"]["route"] == cli._route_key(staged.record)


def test_a_stuck_orca_eval_fails_within_the_call_limit(tmp_path, monkeypatch):
    import time

    from agent_annotate import verify

    fake = tmp_path / "orca"
    fake.write_text('#!/bin/sh\nif [ "$1" = eval ]; then exec sleep 30; fi\n'
                    'echo \'{"result": {"browserPageId": "p1"}}\'\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(verify, "ORCA_CALL_TIMEOUT_S", 1.0)
    started = time.monotonic()
    stage = verify.probe_browser("public", "https://host.ts.net/demo/", timeout=45)
    assert time.monotonic() - started < 5
    assert stage.status == UNAVAILABLE
    assert "`orca eval` did not answer within 1 s" in stage.detail
