"""Keep the suite off the machine's live annotate estate.

paths.py defaults to the live roots on purpose (~/.claude/annotate-state,
~/.claude/annotate-bus, ~/.claude/settings.json, ~/.local/bin/annotate). A test
that publishes, arms a monitor or answers a decision would otherwise write a
cursor, a lease or a shim into the same tree eighteen live pages depend on.
The overrides are exported before the package is imported so every module
that binds a root at import time sees the sandbox.
"""

import atexit
import inspect
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SANDBOX = Path(tempfile.mkdtemp(prefix="agent-annotate-tests-"))
# The suite root goes when the run ends, wrapper or not. At exit, not in a fixture:
# test_browser_ports.py drives _stop_test_servers by hand mid-run.
atexit.register(shutil.rmtree, _SANDBOX, True)
_SANDBOX_ENV = {
    "ANNOTATE_STATE_DIR": _SANDBOX / "state",
    "ANNOTATE_SWEEP_DIR": _SANDBOX / "sweeps",
    "ANNOTATE_BUS_ROOT": _SANDBOX / "bus",
    "ANNOTATE_CONFIG_DIR": _SANDBOX / "config",
    "ANNOTATE_DATA_DIR": _SANDBOX / "data",
    "ANNOTATE_CLAUDE_SETTINGS": _SANDBOX / "claude" / "settings.json",
    "ANNOTATE_CODEX_HOOKS": _SANDBOX / "codex" / "hooks.json",
    "ANNOTATE_SHIM_PATH": _SANDBOX / "bin" / "annotate",
    "ANNOTATE_BUS_ARCHIVE_ROOT": _SANDBOX / "bus-archive",
    "ANNOTATE_TRANSCRIPT_GLOB": _SANDBOX / "no-transcripts" / "*.jsonl",
    "ANNOTATE_SKILL_DIRS": _SANDBOX / "skills" / "annotate",
    "ANNOTATE_CODEX_PLUGIN_CACHE": _SANDBOX / "codex" / "plugins" / "cache",
}
for _name, _path in _SANDBOX_ENV.items():
    os.environ[_name] = str(_path)
# `annotate` on PATH is machine estate; the version-guard tests turn this back on.
os.environ["ANNOTATE_VERSION_GUARD"] = "0"
# The live board (Bead Me Up Scotty, bd) is machine estate too; board tests use a fake bd.
os.environ["ANNOTATE_BOARD_API"] = "http://127.0.0.1:9"
os.environ["ANNOTATE_BOARD_DRY_RUN"] = "1"
os.environ.pop("ANNOTATE_BD", None)
(_SANDBOX / "config").mkdir(parents=True)
(_SANDBOX / "config" / "projects.toml").write_text('[defaults]\ntransport = "local"\nport_base = 18700\n')
os.environ.pop("ANNOTATE_STATE_ROOT", None)
os.environ.pop("ANNOTATE_PROJECTS_TOML", None)
os.environ.pop("ANNOTATE_BOARD_FOLLOWUPS_ROOT", None)
# A real session id would make the CLI stamp this developer's session into
# sandbox records; the tests set their own where it matters.
for _name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_SESSION_ID",
              "ANNOTATE_SESSION_ID", "ANNOTATE_HOOK_ALL", "ANNOTATE_HOOK_DRY_RUN"):
    os.environ.pop(_name, None)
os.environ.pop("ORCA_TERMINAL_HANDLE", None)
# Google sign-in stays off unless a test turns it on (test_signin.py).
for _name in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "ANNOTATE_SESSION_KEY", "ANNOTATE_OWNER_EMAIL"):
    os.environ.pop(_name, None)

import pytest  # noqa: E402

from agent_annotate import paths  # noqa: E402

# Browser tests are opt-in: Chrome on the M5 Max can put a Keychain dialog on Chang's screen.
# Run them on the M1 Max 16 or in CI (which sets it) with ANNOTATE_BROWSER_TESTS=1.
BROWSER_OPT_IN = "ANNOTATE_BROWSER_TESTS"
_TESTS = Path(__file__).resolve().parent
# What starts a browser: Playwright, the Chrome binary, or a .mjs runner (each drives headless Chrome).
_LAUNCH = re.compile(r"sync_playwright\(|\.(?:chromium|webkit|firefox)\.launch\(|str\(CHROME\)|\"chrome\": CHROME|\w\.mjs\b")
_launchers = {}


def _source(func):
    try:
        return inspect.getsource(func)
    except (OSError, TypeError):
        return ""


def _calls(source, names):
    return any(re.search(rf"\b{re.escape(name)}\(", source) for name in names)


def _module_launchers(module):
    """Functions in a module's namespace (its own or imported) that start a browser, directly or through each other."""
    if module.__name__ not in _launchers:
        sources = {name: _source(f) for name, f in vars(module).items() if inspect.isfunction(f)}
        found = {name for name, source in sources.items() if _LAUNCH.search(source)}
        while more := {name for name, source in sources.items() if name not in found and _calls(source, found)}:
            found |= more
        _launchers[module.__name__] = found
    return _launchers[module.__name__]


def _launches_browser(item):
    if _TESTS / "browser" in item.path.parents:
        return True
    info = getattr(item, "_fixtureinfo", None)
    fixtures = [d.func for defs in info.name2fixturedefs.values() for d in defs] if info else []
    for func in filter(None, [getattr(item, "function", None), *fixtures]):
        try:
            path = Path(inspect.getfile(func)).resolve()
        except TypeError:
            continue
        if path.name == "conftest.py" or _TESTS not in path.parents:
            continue
        source = _source(func)
        names = set(_module_launchers(inspect.getmodule(func)))
        for module, imported in re.findall(r"from (\w+) import ([\w, ]+)", source):  # a helper imported inside the test
            if module in sys.modules:
                names |= _module_launchers(sys.modules[module]) & {n.strip() for n in imported.split(",")}
        if _LAUNCH.search(source) or _calls(source, names):
            return True
    return False


def pytest_configure(config):
    config.addinivalue_line("markers", f"browser: starts Chrome, Chromium or WebKit; runs only with {BROWSER_OPT_IN}=1")


@pytest.hookimpl(tryfirst=True)  # before -m "not browser" deselects
def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason=f"starts a browser: set {BROWSER_OPT_IN}=1 (M1 Max 16 or CI, never the M5 Max)")
    opted_in = os.environ.get(BROWSER_OPT_IN) == "1"
    for item in items:
        if _launches_browser(item):
            item.add_marker(pytest.mark.browser)
            if not opted_in:
                item.add_marker(skip)


@pytest.fixture(scope="session", autouse=True)
def _stop_test_servers(tmp_path_factory):
    """Publish integration tests may detach servers; reap only this suite's estate."""
    roots = (tmp_path_factory.getbasetemp().resolve(), _SANDBOX.resolve())
    yield
    from agent_annotate import cli
    for directory, servers in cli._running_servers(strict=True).items():
        if any(Path(directory).resolve().is_relative_to(root) for root in roots):
            for server in servers:
                cli._stop_server(server["pid"])


@pytest.fixture(autouse=True)
def _assert_sandboxed(monkeypatch):
    """Fail loudly if a reload or a test ever points the package at $HOME."""
    from agent_annotate import delivery
    monkeypatch.setattr(delivery, "_parent_handle", lambda expected: None)
    original_run = subprocess.run
    original_popen = subprocess.Popen
    def safe_popen(command, *args, **kwargs):
        # Backstop for a launch the collection check missed: no Chrome binary or .mjs runner without the opt-in.
        if (isinstance(command, (list, tuple)) and os.environ.get(BROWSER_OPT_IN) != "1"
                and any(re.search(r"\.mjs$|chrom(e|ium)$", Path(str(arg)).name, re.I) for arg in command[:2])):
            pytest.fail(f"starts a browser without {BROWSER_OPT_IN}=1: {command[:2]}")
        if (isinstance(command, (list, tuple)) and "agent_annotate.sync_server" in command
                and "--port" in command):
            port = int(command[command.index("--port") + 1])
            assert not 8800 <= port < 8900, f"test server port is in the live range: {port}"
        return original_popen(command, *args, **kwargs)
    def safe_run(command, *args, **kwargs):
        if isinstance(command, (list, tuple)) and command and Path(str(command[0])).name.lower() == "tailscale":
            raise FileNotFoundError("Tests must mock Tailscale; live routes are off limits")
        return original_run(command, *args, **kwargs)
    monkeypatch.setattr(subprocess, "run", safe_run)
    monkeypatch.setattr(subprocess, "Popen", safe_popen)
    yield
    for name in ("STATE_DIR", "BUS_ROOT", "SETTINGS_JSON", "SHIM_PATH"):
        value = str(getattr(paths, name))
        assert str(_SANDBOX) in value, f"paths.{name} escaped the test sandbox: {value}"


if os.environ.get("ANNOTATE_TEST_SQLITE"):
    # Stage 5c check (tests/test_store_sqlite.py runs it): every page a test
    # touches is imported into page.db first, so the suite runs on SQLite.
    from agent_annotate import store as _store

    _plain_backend = _store.backend

    def _forced_backend(slug_dir):
        directory = Path(slug_dir)
        if (_plain_backend(directory) == "json" and (directory / "comments.json").is_file()
                and os.access(directory, os.W_OK) and not any(directory.glob("page.db*"))):
            from agent_annotate import cli as _cli
            found = [(p, s, r) for p, s, r in _cli._registry_entries()
                     if Path(r.get("slug_dir") or "").resolve() == directory.resolve()]
            project, slug, record = found[0] if found else (None, None, {})
            try:
                _store.import_page(directory, project=project, slug=slug, bus_file=record.get("bus_file"))
            except (OSError, ValueError):
                return "json"
        return _plain_backend(directory)

    _store.backend = _forced_backend
