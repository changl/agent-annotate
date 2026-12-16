#!/usr/bin/env python3
"""Stage 5f rehearsal of page.db on copies of a Mac's pages. Never touches a live page.

    store_rehearsal.py copy DEST [SLUG ...]   clone every registered page (or the named ones), its bus,
                                              cursors and delivery journal into DEST; live servers keep running.
                                              DEST must be a lease: `scratch.py lease rehearsal --cap 17G`
    store_rehearsal.py adopt DEST             pages copied from another Mac: DEST/raw-state (its state
                                              directory) and DEST/pages/<project, spaces as _>/<slug>
    store_rehearsal.py run DEST [--port 18700] [SLUG ...]

`run` works only inside DEST, with the annotate roots pointed at DEST and a
fake `orca` first on PATH, and a fresh, ownerless registry built from
the checked page directories. Staged registries are never loaded. Per page:
db import, db diff, start a sandbox server (ports 18700-18799), replay a
round (a reviewer answer or note, then Send), check the round reached
page.db, the files, the inbox and the history with db diff 0, stop the
server, db off, and check the page still serves on JSON. One line per page.

Requires readable child argv and loopback HTTP keep-alive for identity probes.
These checks guard against accidental port reuse. A hostile local process
could impersonate the listener.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scratch  # noqa: E402  scripts/scratch.py

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from agent_annotate import cli  # noqa: E402

LIVE_STATE = Path.home() / ".claude/annotate-state/state"
PORTS = range(18700, 18800)
_OWNER = ("owner_session", "owner_agent", "owner_label", "owner_claimed_at", "owner_target", "owner_pid")


def copy(dest: Path, only: set[str]) -> None:
    run = scratch.held(dest)  # every byte goes through the lease's bounded copier, never through a link in DEST
    for registry in sorted(LIVE_STATE.glob("*.json")):
        try:
            data = json.loads(registry.read_text())
        except ValueError:
            continue
        project = registry.stem
        slugs = {s: r for s, r in (data.get("slugs") or {}).items() if isinstance(r, dict) and (not only or s in only)
                 and Path(r.get("slug_dir") or "").is_dir()}
        if not slugs:
            continue
        for slug, record in slugs.items():
            if not run.exists(f"pages/{project}/{slug}"):
                # A real copy, bounded as it writes and with links dereferenced, so replay never reaches the live page.
                # Staged and renamed into place only once complete, so a retry never reuses a partial copy.
                run.copytree(record["slug_dir"], f"pages/{project}/{slug}", stage=True)
            bus = Path(record.get("bus_file") or Path.home() / f".claude/annotate-bus/{project}/{slug}.ndjson")
            if bus.is_file():
                run.copyfile(bus, f"bus/{project}/{bus.name}")
            for root in ("bus-offsets", "hook-offsets", "monitor-offsets"):
                for path in [*(LIVE_STATE / root).glob(f"{project}/{slug}.offset*"),
                             *(LIVE_STATE / root).glob(f"*/{project}/{slug}.offset*")]:
                    run.copyfile(path, f"state/{path.relative_to(LIVE_STATE)}")
            journal = LIVE_STATE / "deliveries" / project / f"{slug}.json"
            if journal.is_file():
                run.copyfile(journal, f"state/deliveries/{project}/{journal.name}")
            print(f"copied {project}/{slug}")
        data["slugs"] = {s: {**{k: v for k, v in r.items() if k not in _OWNER},
                             "slug_dir": str(dest / "pages" / project / s), "transport": "local",
                             "bus_file": str(dest / "bus" / project / f"{s}.ndjson")} for s, r in slugs.items()}
        run.write(f"state/{registry.name}", json.dumps(data, indent=2).encode())


def _copy_readers(run, raw: Path, state: str) -> None:
    for folder in ("bus-offsets", "hook-offsets", "monitor-offsets", "deliveries"):
        if (raw / folder).is_dir():
            run.copytree(raw / folder, f"{state}/{folder}", dirs_exist_ok=True)


def adopt(dest: Path) -> None:
    """Registry, cursors and journals of another Mac's copied pages, pointed at DEST."""
    raw = dest / "raw-state"
    run = scratch.held(dest)
    _copy_readers(run, raw, "state")
    for registry in sorted(raw.glob("*.json")):
        try:
            data = json.loads(registry.read_text())
        except ValueError:
            continue
        project = registry.stem
        pages = dest / "pages" / project.replace(" ", "_")
        slugs = {s: r for s, r in (data.get("slugs") or {}).items() if isinstance(r, dict) and (pages / s).is_dir()}
        for slug, record in (data.get("slugs") or {}).items():
            if slug not in slugs:
                print(f"not copied {project}/{slug}: {record.get('slug_dir') if isinstance(record, dict) else record}")
        if not slugs:
            continue
        data["slugs"] = {s: {**{k: v for k, v in r.items() if k not in _OWNER}, "slug_dir": str(pages / s),
                             "transport": "local", "bus_file": str(dest / "bus" / project / f"{s}.ndjson")}
                         for s, r in slugs.items()}
        run.write(f"state/{registry.name}", json.dumps(data, indent=2).encode())
        print(f"adopted {project}: {', '.join(slugs)}")


def _check_tree(directory: Path) -> None:
    # The lease is exclusive. Check before even writing the fake CLI or removing old databases.
    for path in directory.iterdir():
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            _check_tree(path)
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SystemExit(f"{path} is linked or not a regular file; replay only touches real copies")


def _env(dest: Path, state: Path) -> dict:
    fake = dest / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "orca").write_text("#!/bin/sh\necho '{}'\nexit 1\n")
    (fake / "orca").chmod(0o755)
    (dest / "config").mkdir(exist_ok=True)
    (dest / "config" / "projects.toml").write_text('[defaults]\ntransport = "local"\nport_base = 18700\n')
    return {**os.environ, "ANNOTATE_STATE_DIR": str(state), "ANNOTATE_BUS_ROOT": str(dest / "bus"),
            "ORCA_CLI_COMMAND": str(fake / "orca"), "ANNOTATE_PROJECTS_TOML": str(dest / "config" / "projects.toml"),
            "ANNOTATE_CONFIG_DIR": str(dest / "config"), "ANNOTATE_BUS_ARCHIVE_ROOT": str(dest / "bus-archive"),
            "ANNOTATE_VERSION_GUARD": "0", "ANNOTATE_SESSION_ID": "rehearsal", "PYTHONPATH": str(SRC),
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}"}


def _annotate(env, *args) -> tuple[int, str]:
    done = subprocess.run([sys.executable, "-c", "import sys; from agent_annotate.cli import main; sys.exit(main())",
                           *args], env=env, capture_output=True, text=True, timeout=600)
    return done.returncode, (done.stdout + done.stderr).strip()


def _call(server, identity, method, path, payload=None):
    port = identity["port"]
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=60)) as connection:
        # Bind each request to the socket we checked. A POST closes it, so the next request probes again.
        connection.request("GET", "/api/capabilities", headers={"X-Annotate-Identity": "1"})
        probe = connection.getresponse()
        if (probe.status != 200 or probe.will_close or json.loads(probe.read(1024 * 1024 + 1)) != identity
                or server.poll() is not None):
            raise RuntimeError(f"rehearsal server identity changed on port {port}")
        connection.auto_open = False
        connection.request(method, path, json.dumps(payload) if payload is not None else None,
                           {"Content-Type": "application/json"} if payload is not None else {})
        response = connection.getresponse()
        body = response.read()
        return response.status, body


@contextmanager
def _serve(env, directory: Path, slug: str, bus_dir: Path, port: int):
    if port not in PORTS or not cli._port_is_free(port):
        raise RuntimeError(f"rehearsal port {port} is unavailable")
    server = subprocess.Popen([sys.executable, "-m", "agent_annotate.sync_server", "--slug-dir", str(directory),
                               "--slug", slug, "--bus-dir", str(bus_dir), "--port", str(port), "--strict-port",
                               "--local-author", "rehearsal@example.test"],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not cli._wait_listening(port, server.pid, seconds=10):
            raise RuntimeError(f"rehearsal server on {port} did not start")
        identity = cli._server_capabilities(port)
        # macOS framework Python re-execs with a different argv[0]. Match the module and every argument.
        argv = cli._process_argv(server.pid)
        if (not identity or identity["pid"] != server.pid or identity["slug_dir"] != str(directory.resolve())
                or not argv or argv[1:] != server.args[1:] or server.poll() is not None):
            raise RuntimeError(f"rehearsal server identity mismatch on port {port}")
        yield partial(_call, server, identity)
    finally:
        server.terminate()
        server.wait(10)


def _open_card(directory: Path) -> str | None:
    store = json.loads((directory / "comments.json").read_text())
    meta = json.loads((directory / "current.meta.json").read_text())
    for comments in store.get("anchors", {}).values():
        for c in comments:
            if (c.get("decision_request") and not c.get("decision") and c.get("version") == meta.get("current")
                    and c.get("status") == "open" and not c.get("withdrawn")):
                return c["id"]
    return None


def rehearse(env: dict, project: str, directory: Path, bus_dir: Path, port: int) -> str:
    slug = directory.name
    for leftover in directory.glob("page.db*"):
        leftover.unlink()
    started = time.monotonic()
    code, imported = _annotate(env, "db", "import", f"{project}/{slug}")
    if code:
        return f"{slug} FAILED import: {imported}"
    seconds = time.monotonic() - started
    code, diff = _annotate(env, "db", "diff", f"{project}/{slug}")
    if code:
        return f"{slug} FAILED diff: {diff}"
    size = (directory / "page.db").stat().st_size
    if (directory / "archived.json").exists() or (directory / "consolidated.json").exists():
        with _serve(env, directory, slug, bus_dir, port) as call:
            refused = call("POST", "/api/comments", {"anchor_id": "s:x", "text": "x"})[0] == 410
            served = call("GET", "/api/comments")[0] == 200
        code, off = _annotate(env, "db", "off", f"{project}/{slug}")
        ok = refused and served and code == 0
        return (f"{slug} {'ok' if ok else 'FAILED'} · import {seconds:.1f} s · {size / 1e6:.1f} MB · "
                f"{diff.split(' · ', 1)[1]} · read-only page: write refused (410), reads served · db off")
    with _serve(env, directory, slug, bus_dir, port) as call:
        card = _open_card(directory)
        note = f"Rehearsal note {time.time_ns()}"
        if card:
            status, _ = call("POST", f"/api/comments/{card}/decision", {"verdict": "accept", "defer_push": True})
            replay = f"answered {card}"
        else:
            anchor = next(iter(json.loads((directory / "comments.json").read_text()).get("anchors") or {}), "s:rehearsal")
            status, _ = call("POST", "/api/comments", {"anchor_id": anchor, "text": note})
            replay = "note"
        if status not in (200, 201):
            return f"{slug} FAILED replay ({replay}): HTTP {status}"
        status, body = call("POST", "/api/rounds/submit", {})
        if status != 200:
            return f"{slug} FAILED send: HTTP {status} {body[:200]!r}"
        sent = json.loads(body).get("delivery_id") or json.loads(body).get("round_id")
        rounds = [json.loads(line).get("id") for line in (directory / "rounds.ndjson").read_text().split("\n") if line.strip()]
        history_status, history = call("GET", "/api/history")
        code, after = _annotate(env, "db", "diff", f"{project}/{slug}")
        _, inbox = _annotate(env, "inbox", f"{project}/{slug}", "--unread", "--json")
        try:
            events = [e.get("event") for e in json.loads(inbox).get("events", [])]
        except ValueError:
            events = []
        checks = {"round in rounds.ndjson": bool(sent) and sent in rounds,
                  "round in history": history_status == 200 and bool(sent) and sent in history.decode(),
                  "round in inbox": "round_submitted" in events,
                  "db diff 0 after the round": code == 0}
    code, off = _annotate(env, "db", "off", f"{project}/{slug}")
    checks["db off"] = code == 0 and "back on json" in off
    with _serve(env, directory, slug, bus_dir, port) as call:
        checks["serves on json"] = call("GET", "/api/comments")[0] == 200 and not (directory / "page.db").exists()
    failed = [name if ok or name != "db diff 0 after the round" else f"{name} ({after})"
              for name, ok in checks.items() if not ok]
    return (f"{slug} {'ok' if not failed else 'FAILED ' + ', '.join(failed)} · import {seconds:.1f} s · "
            f"{size / 1e6:.1f} MB · {diff.split(' · ', 1)[1]} · replay {replay}, sent · db off")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("copy", "adopt", "run"))
    ap.add_argument("dest")
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--port", type=int, default=18700)
    args = ap.parse_args(argv)
    # DEST must be a lease; this process owns it exclusively and its cap is watched. Its verified path is used,
    # with the same /tmp -> /private/tmp handling as the scratch root.
    run = scratch.attach(args.dest)
    dest = run.path
    if args.action == "copy":
        copy(dest, set(args.slugs))
        return 0
    if args.action == "adopt":
        adopt(dest)
        return 0
    if args.port not in PORTS:
        raise SystemExit("sandbox ports are 18700-18799")
    _check_tree(dest)
    failed = 0
    # The CLI scans every *.json in its state root, including files claiming another project's name.
    with tempfile.TemporaryDirectory(dir=dest, prefix="replay-") as tmp:
        state = Path(tmp)
        _copy_readers(run, dest / "state", state.name)
        env = _env(dest, state)
        adopted = {p.stem.replace(" ", "_"): p.stem for p in (dest / "raw-state").glob("*.json")}
        index = 0
        for folder in sorted((dest / "pages").glob("*")):
            project = adopted.get(folder.name, folder.name)
            bus = dest / "bus" / project
            pages = sorted(p for p in folder.glob("*") if p.is_dir() and not p.name.endswith(".partial")
                           and (not args.slugs or p.name in args.slugs))
            if not pages:
                continue
            slugs = {p.name: {"slug_dir": str(p), "bus_file": str(bus / f"{p.name}.ndjson"),
                              "transport": "local"} for p in pages}
            run.write(f"{state.name}/{project}.json", json.dumps({"project": project, "slugs": slugs}).encode())
            for page in pages:
                port = PORTS[(args.port - PORTS.start + index) % len(PORTS)]
                line = rehearse(env, project, page, bus, port)
                failed += "FAILED" in line
                print(line, flush=True)
                index += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
