"""Real command paths preserve one page across providers, aliases, and updates."""

import http.client
import http.server
import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from review_fixtures import checked, complete

from agent_annotate import cli, delivery, pagegen, paths, project_state, review_access, transports, workspace
from agent_annotate.hooks import session_start
from agent_annotate.sync_server import make_handler
from agent_annotate.urls import page_url


def _publish_args(directory, project=None):
    return SimpleNamespace(slug_dir=str(directory), project=project, port=None, transport=None,
                           hostname=None, path_prefix=None, standalone=False, public=False,
                           skip_js_lint=False, no_verify=False, verify_timeout=1)


def _new_args(directory, source, project, version="v2", ask=True):
    return SimpleNamespace(slug_dir=str(directory), from_file=str(source), project=project,
                           version=version, label=None, publish=True, ask=ask, example=False,
                           standalone=False, port=None, transport=None, hostname=None, public=False)


def _provider(monkeypatch, provider, session):
    for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "CLAUDE_AGENT_ID", "CODEX_THREAD_ID", "ANNOTATE_AUTHOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID" if provider == "claude" else "CODEX_THREAD_ID", session)


@pytest.fixture
def estate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "remote.origin.url",
                    "https://example.test/team/project.git"], check=True)
    monkeypatch.chdir(repo)
    for name, path in {"STATE_DIR": tmp_path / "state", "LOCK_DIR": tmp_path / "locks",
                       "BUS_ROOT": tmp_path / "bus", "CONFIG_DIR": tmp_path / "config",
                       "PROJECTS_TOML": tmp_path / "config" / "projects.toml"}.items():
        monkeypatch.setattr(cli, name, path)
    monkeypatch.setattr(review_access, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(cli, "_ensure_shim_installed", lambda: (False, "inert"))
    monkeypatch.setattr(cli, "_ensure_hook_installed", lambda: (False, "inert"))
    monkeypatch.setattr(cli, "_check_js_lint", lambda *args, **kwargs: (True, []))
    def gate(record, args):
        if getattr(args, "candidate_version", None):
            checked(Path(record["slug_dir"]), args)
        return None
    monkeypatch.setattr(cli, "_run_gate", gate)
    monkeypatch.setattr(cli, "_route_host", lambda record: None)
    monkeypatch.setattr(cli, "_inv", lambda: "annotate")
    def publish_api(record, method, path, body, author, **kwargs):
        if method == "GET" and path == "/api/capabilities":
            return 200, {"review_ready": True}
        assert body.get("publish_version"), "Unexpected HTTP write"
        complete(Path(record["slug_dir"]))
        cli._bus_emit(record["bus_file"], {"event": "version_published", "version": body["publish_version"]["version"]})
        return 200, {"ids": [], "created": 0, "updated": 0}
    monkeypatch.setattr(cli, "_api", publish_api)
    live = set()
    routes, starts = [], []
    counter = iter(range(18000, 19000))
    mutex = threading.Lock()

    def port(*args, **kwargs):
        with mutex:
            return next(counter)

    def route(slug, port, **kwargs):
        with mutex:
            routes.append((slug, port))
        url = f"https://reviews.example/{slug}/"
        return {"url": url, "details": {"transport": "funnel", "public_url": url}}

    def start(directory, port, bus_dir, mount):
        with mutex:
            pid = 100000 + len(starts)
            starts.append((str(directory), port, str(bus_dir), mount))
            live.add(pid)
        return pid

    def target(session, agent):
        return {"session": session, "handle": "test-terminal", "incarnation": "test-incarnation",
                "agent": "claude" if agent == "claude-code" else "codex", "terminal_name": "Build",
                "project": "Project", "workspace": "Main", "label": "Project > Main > Build [test-terminal]"}

    monkeypatch.setattr(cli, "_find_free_port_after", port)
    monkeypatch.setattr(cli, "_start_server", start)
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: pid in live)
    monkeypatch.setattr(delivery, "capture_target", target)
    monkeypatch.setattr(transports, "load", lambda name: SimpleNamespace(publish=route))
    _provider(monkeypatch, "codex", "original-owner")
    directory = tmp_path / "reviews" / "workspace"
    source = tmp_path / "initial.md"
    source.write_text("---\ntitle: Project\n---\n\n# Project\n\n## Progress\n\nBuild passed.\n")
    pagegen.generate(source, directory, version="v1")
    complete(directory)
    return SimpleNamespace(root=tmp_path, repo=repo, directory=directory, routes=routes, starts=starts,
                           route=route, mutex=mutex)


def _initial(estate):
    assert cli.cmd_publish(_publish_args(estate.directory, "canonical")) == 0
    record = cli._load_state_for_project("canonical")["slugs"]["workspace"]
    assert record["workspace_key"] == workspace.project_key(estate.repo)
    assert record["transport"] == "funnel"
    assert len(estate.routes) == len(estate.starts) == 1
    return record


def _declared_tab(estate, membership, monkeypatch):
    _initial(estate)
    directory = estate.directory.parent / "tab"
    source = estate.root / "initial.md"
    pagegen.generate(source, directory, version="v1")
    complete(directory)
    args = _publish_args(directory, "canonical")
    args.standalone = True
    assert cli.cmd_publish(args) == 0
    state = cli._load_state_for_project("canonical")
    tab = state["slugs"]["tab"]
    tab.pop("exception")
    tab.update(standalone=False, workspace_selected_at=4102444800)
    if membership == "folder":
        tab.update(workspace_key=None, workspace_repos=[], workspace_folders=[str(directory)])
    independent = {"slug_dir": str(directory.parent / "neighbor"), "url": "https://reviews.example/neighbor/",
                   "workspace_primary": True, "workspace_key": "git:example.test/team/neighbor"}
    state["slugs"]["neighbor"] = independent
    cli._save_state_for_project("canonical", state)
    project_state.save_project(estate.directory, {"modules": [], "tabs": [
        {"id": name, "label": name, "url": record["url"]} for name, record in [("tab", tab), ("neighbor", independent)]
    ]})
    second = estate.root / "second"
    subprocess.run(["git", "init", str(second)], check=True, capture_output=True)
    monkeypatch.chdir(second)
    root = str(estate.directory.parent) if membership == "folder" else None
    assert workspace.cmd_workspace(SimpleNamespace(select="canonical/workspace", project=None, root=root, json=True)) == 0
    saved = cli._load_state_for_project("canonical")["slugs"]
    assert saved["neighbor"] == independent
    assert [s for _, s, _ in workspace.workspace_tab_records(saved["workspace"])] == ["tab"]
    return directory, saved


@pytest.mark.parametrize("membership", ["repo", "folder"])
def test_declared_tab_stays_with_primary_in_second_repo(estate, membership, monkeypatch):
    directory, saved = _declared_tab(estate, membership, monkeypatch)
    second = Path.cwd()
    source = estate.root / "initial.md"
    data = workspace.workspace_data(second)
    assert {p["slug"] for p in data["pages"]} == {"canonical/tab", "canonical/workspace"}
    assert data["workspace"]["slug"] == "canonical/workspace"
    with monkeypatch.context() as patch:
        patch.setattr(paths, "STATE_DIR", cli.STATE_DIR)
        patch.setattr(cli, "_registry_entries", lambda: pytest.fail("SessionStart must use its own snapshot"))
        for cwd in (directory, estate.repo, second):
            assert page_url(saved["workspace"]) in session_start.notice(cwd)
    assert workspace.duplicate_page(Path(saved["neighbor"]["slug_dir"])) == saved["workspace"]
    assert workspace.duplicate_page(directory.parent / "new") == saved["workspace"]
    assert cli.cmd_publish(_publish_args(directory, "canonical")) == 0
    assert pagegen.cmd_new(_new_args(directory, source, "canonical", ask=False)) == 0
    after = cli._load_state_for_project("canonical")["slugs"]
    assert after["neighbor"] == saved["neighbor"]
    assert after["workspace"]["workspace_primary"] and not after["tab"]["workspace_primary"]
    project_state.save_project(estate.directory, {"modules": [], "tabs": []})
    assert workspace.duplicate_page(directory) == after["workspace"]
    assert cli.cmd_publish(_publish_args(directory, "canonical")) == 2
    assert pagegen.cmd_new(_new_args(directory, source, "canonical", version="v3", ask=False)) == 2


def test_repo_only_tab_does_not_enroll_an_unlisted_nested_repo(estate, monkeypatch):
    directory, _ = _declared_tab(estate, "repo", monkeypatch)
    nested = directory / "unrelated"
    subprocess.run(["git", "init", str(nested)], check=True, capture_output=True)
    monkeypatch.chdir(nested)
    assert workspace.workspace_data(nested) == {"workspace": None, "pages": []}
    assert workspace.duplicate_page(nested / "new") is None
    assert workspace.duplicate_page(estate.root / "external") is None
    assert workspace.duplicate_page(nested / "new", caller=directory) is None


@pytest.mark.parametrize("command", ["new", "publish"])
def test_repo_only_tab_blocks_external_duplicates(estate, monkeypatch, capsys, command):
    directory, saved = _declared_tab(estate, "repo", monkeypatch)
    monkeypatch.chdir(directory)
    assert workspace.workspace_data(directory)["workspace"]["slug"] == "canonical/workspace"
    external = estate.root / "external"
    source = estate.root / "initial.md"
    if command == "new":
        assert pagegen.cmd_new(_new_args(external, source, "canonical", version="v1", ask=False)) == 2
        assert not external.exists()
    else:
        pagegen.generate(source, external, version="v1")
        complete(external)
        assert cli.cmd_publish(_publish_args(external, "canonical")) == 2
    assert page_url(saved["workspace"]) in capsys.readouterr().err
    assert cli._load_state_for_project("canonical")["slugs"] == saved


@pytest.mark.parametrize("membership", ["repo", "folder"])
def test_cold_republish_preserves_declared_tab_and_owner(estate, membership, monkeypatch):
    directory, saved = _declared_tab(estate, membership, monkeypatch)
    # The child may still carry an earlier publisher's local stamp.
    saved["tab"]["owner_session"] = "previous-tab-publisher"
    if membership == "folder":
        saved["tab"].pop("workspace_key")
    cli._save_state_for_project("canonical", {"project": "canonical", "slugs": saved})
    _provider(monkeypatch, "codex", "other-publisher")
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: pid != saved["tab"]["pid"])
    assert cli.cmd_publish(_publish_args(directory, "canonical")) == 0
    after = cli._load_state_for_project("canonical")["slugs"]
    tab = after["tab"]
    assert tab["pid"] != saved["tab"]["pid"]
    assert not tab["workspace_primary"] and not tab["standalone"]
    assert workspace.membership(tab) == workspace.membership(saved["tab"])
    assert after["workspace"] == saved["workspace"] and after["neighbor"] == saved["neighbor"]
    assert workspace.workspace_tab_records(after["workspace"]) == [("canonical", "tab", tab)]
    assert all(tab[key] == saved["workspace"][key] for key in workspace.OWNER_FIELDS)
    assert cli._read_meta(directory)["owner"] == workspace.owner_data(saved["workspace"])
    assert workspace.workspace_data(Path.cwd())["workspace"]["slug"] == "canonical/workspace"


@pytest.mark.parametrize("provider", ["claude", "codex"])
@pytest.mark.parametrize("alias", [None, "new-project-alias"])
def test_reused_directory_keeps_canonical_scope_through_publish_version_and_ask(estate, monkeypatch, capsys,
                                                                              provider, alias):
    record = _initial(estate)
    full_url = page_url(record)
    before_meta = json.loads((estate.directory / "current.meta.json").read_text())
    confirmed = {"schema_version": 2, "anchors": {"s:progress:p1": [
        {"id": "aaaaaaaaaaaa", "anchor_id": "s:progress:p1", "version": "v1", "number": 1,
         "text": "Prior decision", "author": "agent:codex", "status": "user_confirmed",
         "decision": {"verdict": "accept", "by": "reviewer", "text": "Keep this explanation"},
         "decision_history": [{"verdict": "comment", "text": "Earlier explanation"}]}]}, "archived": {}}
    comments = estate.directory / "comments.json"
    comments.write_text(json.dumps(confirmed))
    before_comments = comments.read_bytes()
    _provider(monkeypatch, provider, f"successor-{provider}")

    assert cli.cmd_publish(_publish_args(estate.directory, alias)) == 0
    source = estate.root / "review.md"
    source.write_text('---\ntitle: Project\n---\n\n# Project\n\n## Progress\n\nPreview passed.\n\n'
                      '```cards\n[{"number":2,"anchor_id":"d:q2","decision_request":'
                      '{"prompt":"Publish the preview?","context":"Preview passed.","recommendation":"publish",'
                      '"options":[{"id":"publish","label":"Publish","consequence":"Public preview."},'
                      '{"id":"hold","label":"Hold","consequence":"Keep it private."}],'
                      '"evidence":[{"label":"Preview","anchor":"s:progress:p1"}]}}]\n```\n')
    asks = []

    def api(record, method, path, body, author, **kwargs):
        if method == "GET" and path == "/api/capabilities":
            return 200, {"review_ready": True}
        assert method == "POST" and path == "/api/comments/batch"
        asks.append((record["project"], record["slug"], body, author))
        complete(Path(record["slug_dir"]))
        cli._bus_emit(record["bus_file"], {"event": "version_published", "version": body["publish_version"]["version"]})
        return 200, {"ids": ["bbbbbbbbbbbb"], "created": 1, "updated": 0}

    monkeypatch.setattr(cli, "_api", api)
    assert pagegen.cmd_new(_new_args(estate.directory, source, alias)) == 0

    entries = cli._registry_entries()
    assert [(project, slug) for project, slug, _ in entries] == [("canonical", "workspace")]
    assert entries[0][2]["owner_session"] == record["owner_session"] == "original-owner"
    assert entries[0][2]["owner_target"] == record["owner_target"]
    assert page_url(entries[0][2]) == full_url
    assert len(estate.routes) == len(estate.starts) == 1
    assert comments.read_bytes() == before_comments
    meta = json.loads((estate.directory / "current.meta.json").read_text())
    assert meta["owner"] == before_meta["owner"]
    assert meta["history"][0] == before_meta["history"][0]
    assert [entry["version"] for entry in meta["history"]] == ["v1", "v2"]
    assert meta["current"] == "v2"
    assert (estate.directory / "current.html").resolve().name == "v2.html"
    assert len(asks) == 1 and asks[0][:2] == ("canonical", "workspace")
    assert asks[0][2]["items"][0]["version"] == "v2"
    assert asks[0][3].startswith("agent:")
    events = [json.loads(line) for line in Path(record["bus_file"]).read_text().splitlines()]
    assert any(event["event"] == "version_published" and event["version"] == "v2" for event in events)
    assert all(event["event"] not in {"round_submitted", "session_push"} for event in events)
    assert full_url in capsys.readouterr().out


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_progress_updates_keep_feedback_history_owner_and_url_without_rounds_or_identical_writes(estate, monkeypatch,
                                                                                              provider):
    record = _initial(estate)
    before_meta = (estate.directory / "current.meta.json").read_bytes()
    before_feedback = (estate.directory / "comments.json").read_bytes()
    bus = Path(record["bus_file"])
    before_bus = bus.read_bytes()
    before_registry = (cli.STATE_DIR / "canonical.json").read_bytes()
    _provider(monkeypatch, provider, f"successor-{provider}")
    progress = estate.root / "progress.json"
    progress.write_text(json.dumps({"modules": [{"id": "progress", "title": "Progress", "kind": "progress",
                                                 "items": [{"label": "Build", "status": "done",
                                                            "detail": "Checks passed."}]}]}))
    args = SimpleNamespace(slug="canonical/workspace", project=None, from_file=str(progress))
    assert cli.cmd_project(args) == 0
    project_file = estate.directory / "project.json"
    saved_bytes, saved_mtime = project_file.read_bytes(), project_file.stat().st_mtime_ns
    assert cli.cmd_project(args) == 0

    assert project_file.read_bytes() == saved_bytes
    assert project_file.stat().st_mtime_ns == saved_mtime
    assert bus.read_bytes() == before_bus
    assert (estate.directory / "current.meta.json").read_bytes() == before_meta
    assert (estate.directory / "comments.json").read_bytes() == before_feedback
    assert (cli.STATE_DIR / "canonical.json").read_bytes() == before_registry
    assert page_url(cli._load_state_for_project("canonical")["slugs"]["workspace"]) == page_url(record)
    assert len(estate.routes) == len(estate.starts) == 1


def test_concurrent_first_pages_with_provider_aliases_publish_only_one_route_and_registration(estate, monkeypatch):
    other = estate.root / "reviews" / "second"
    source = estate.root / "second.md"
    source.write_text("---\ntitle: Project\n---\n\n# Project\n\nBuild passed.\n")
    pagegen.generate(source, other, version="v1")
    complete(other)
    caller = threading.local()
    key_barrier = threading.Barrier(2)
    both_routed = threading.Event()
    real_key = workspace.project_key

    def synchronized_key(path):
        key = real_key(path)
        if not getattr(caller, "key_checked", False):
            caller.key_checked = True
            key_barrier.wait(timeout=5)
        return key

    def route(*args, **kwargs):
        result = estate.route(*args, **kwargs)
        with estate.mutex:
            if len(estate.routes) > 1:
                both_routed.set()
        # If alias locks were independent, both would pass the empty-registry
        # check and route before either registration is committed.
        both_routed.wait(timeout=0.5)
        return result

    monkeypatch.setattr(workspace, "project_key", synchronized_key)
    monkeypatch.setattr(cli, "_session_id", lambda: caller.session)
    monkeypatch.setattr(cli, "_session_agent", lambda: caller.agent)
    monkeypatch.setattr(transports, "load", lambda name: SimpleNamespace(publish=route))

    def publish(provider, directory):
        caller.session = f"session-{provider}"
        caller.agent = "claude-code" if provider == "claude" else "codex"
        return cli.cmd_publish(_publish_args(directory, f"project-{provider}"))

    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(publish, "claude", estate.directory), workers.submit(publish, "codex", other)]
        results = [job.result(timeout=10) for job in jobs]

    assert sorted(results) == [0, 2]
    entries = cli._registry_entries()
    assert len(entries) == len(estate.routes) == len(estate.starts) == 1
    record = entries[0][2]
    assert record["workspace_key"] == real_key(estate.repo)
    assert record["owner_agent"] in {"claude-code", "codex"}
    assert "#review=" in page_url(record)


@pytest.mark.parametrize("canonical", [True, False], ids=["numbered-decision", "legacy-anchor"])
def test_provider_author_change_preserves_canonical_decision_and_keeps_legacy_questions_separate(tmp_path, canonical):
    directory = tmp_path / "page"
    directory.mkdir()
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "archived": {}}))
    (directory / "current.meta.json").write_text(json.dumps({"history": []}))
    handler = make_handler(artifact_dir=directory, public_base_path="", slug="test", bus_dir=tmp_path / "bus",
                           local_author="reviewer@example.test", local_author_name="Reviewer")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(path, body, agent=None):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            headers = {"Content-Type": "application/json"}
            if agent:
                headers["X-Annotate-Agent"] = agent
            connection.request("POST", path, json.dumps(body), headers)
            response = connection.getresponse()
            result = json.loads(response.read())
            assert 200 <= response.status < 300, result
            return result
        finally:
            connection.close()

    try:
        anchor = "d:q1" if canonical else "legacy:choice"
        item = {"anchor_id": anchor, "number": 1, "text": "Use SQLite?", "version": "v1",
                "decision_request": {"prompt": "Use SQLite?", "context": "Local storage.",
                                     "recommendation": "sqlite", "options": ["sqlite", "postgres"]}}
        first = request("/api/comments/batch", {"items": [item], "idempotency": "anchor"}, "agent:claude")
        comment_id = first["ids"][0]
        request(f"/api/comments/{comment_id}/decision",
                {"verdict": "comment", "text": "Explain the storage choice.", "defer_push": True})
        request(f"/api/comments/{comment_id}/decision",
                {"verdict": "select", "text": "sqlite\n\nUse the simplest option.", "defer_push": True})
        request(f"/api/comments/{comment_id}/reply", {"text": "Keep this explanation during handoff."})
        before = json.loads((directory / "comments.json").read_text())["anchors"][anchor][0]
        second_item = json.loads(json.dumps(item))
        if not canonical:
            second_item["text"] = second_item["decision_request"]["prompt"] = "A different legacy question?"
            second_item["number"] = 2
        second = request("/api/comments/batch", {"items": [second_item], "idempotency": "anchor"}, "agent:codex")
        cards = json.loads((directory / "comments.json").read_text())["anchors"][anchor]

        if canonical:
            assert len(cards) == 1, {"second_response": second,
                                     "cards": [(card["id"], card["author"], bool(card.get("decision"))) for card in cards]}
            assert second == {"ids": [comment_id], "created": 0, "updated": 1}
            assert cards[0]["edited_by"] == "agent:codex"
        else:
            assert len(cards) == 2
            assert second["created"] == 1 and second["updated"] == 0
            assert cards[1]["id"] != comment_id and cards[1]["author"] == "agent:codex"
            assert not cards[1].get("decision")
        for field in ("id", "created_at", "author", "version", "decision", "decision_history", "replies"):
            assert cards[0][field] == before[field]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("reason,alias", [("Separate worksheet requested", False), (None, True)])
def test_second_page_requires_exception_and_records_link_without_changing_main(estate, monkeypatch, capsys, reason, alias):
    primary = _initial(estate)
    other = estate.root / "reviews" / "worksheet"
    source = estate.root / "worksheet.md"
    source.write_text("# Worksheet\n\nIndependent evidence.\n")
    args = _new_args(other, source, "canonical", version="v1", ask=False)
    assert pagegen.cmd_new(args) == 2
    error = capsys.readouterr().err
    assert "Review, Library, Findings, or Plans" in error
    assert page_url(primary) in error and "workspace" in error
    assert not other.exists()
    pagegen.generate(source, other, version="v1")
    assert cli.cmd_publish(_publish_args(other, "canonical")) == 2
    args.exception, args.standalone = reason, alias
    assert pagegen.cmd_new(args) == 0
    linked = cli._load_state_for_project("canonical")["slugs"]["worksheet"]
    assert linked["exception"] == {"reason": reason or "standalone", "parent_slug": "canonical/workspace"}
    assert linked["standalone"] and not linked["workspace_primary"]
    assert workspace.workspace_data(estate.repo)["workspace"]["slug"] == "canonical/workspace"
    assert [(p, s) for p, s, _ in workspace.workspace_tab_records(primary)] == [("canonical", "worksheet")]
    assert workspace.workspace_owner_record(linked) == linked
    # An ordinary republish/restart preserves the recorded exception.
    monkeypatch.setattr(cli, "_is_process_alive", lambda pid: False)
    assert cli.cmd_publish(_publish_args(other, "canonical")) == 0
    assert cli._load_state_for_project("canonical")["slugs"]["worksheet"]["exception"] == linked["exception"]


def test_empty_exception_is_refused_before_generating_or_publishing(estate, capsys):
    source = estate.root / "empty.md"
    source.write_text("# Empty\n")
    args = _new_args(estate.root / "empty", source, "canonical")
    args.exception = "  "
    assert pagegen.cmd_new(args) == 2
    publish = _publish_args(estate.directory, "canonical")
    publish.exception = ""
    assert cli.cmd_publish(publish) == 2
    assert not estate.starts
    assert "nonempty reason" in capsys.readouterr().err


def test_exception_parent_uses_registry_identity_for_legacy_records_without_slug_fields(estate):
    _initial(estate)
    state = cli._load_state_for_project("canonical")
    primary = state["slugs"]["workspace"]
    primary.pop("slug")
    primary.pop("project")
    cli._save_state_for_project("canonical", state)
    other = estate.root / "reviews" / "legacy-linked"
    source = estate.root / "legacy.md"
    source.write_text("# Worksheet\n\nEvidence.\n")
    pagegen.generate(source, other, version="v1")
    complete(other)
    arguments = _publish_args(other, "canonical")
    arguments.exception = "Explicit worksheet"
    assert cli.cmd_publish(arguments) == 0
    child = cli._load_state_for_project("canonical")["slugs"]["legacy-linked"]
    assert child["exception"]["parent_slug"] == "canonical/workspace"
    assert [(p, s) for p, s, _ in workspace.workspace_tab_records(primary)] == [("canonical", "legacy-linked")]
