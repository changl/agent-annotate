"""Test harness: run scripts/host_backlog.py queues() on one fixture Orca sample and print the host problems as JSON, so
scripts/windmill/backlog_watch.test.ts can feed them to the watcher (host through watcher, agent-annotate-90ij).
stdin: {"now": ISO, "runs", "workers", "mail", "shows", "agents", "gates", "run", "coordinator"}. No Orca, no network."""
import datetime
import importlib.util
import json
import pathlib
import sys
import tempfile

spec = importlib.util.spec_from_file_location("host_backlog", pathlib.Path(__file__).parents[1] / "scripts" / "host_backlog.py")
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)
world = json.load(sys.stdin)
now = datetime.datetime.fromisoformat(world["now"].replace("Z", "+00:00"))


def cli(end, *argv):
    if argv[0] == "orchestration":
        command = argv[1]
        if command == "run-list":
            return {"runs": world.get("runs", [])}
        if command == "worker-list":
            return {"workers": world.get("workers", [])}
        if command == "inbox":
            return {"messages": world.get("mail", [])}
        if command == "worker-show":
            return world["shows"][argv[argv.index("--dispatch") + 1]]
        if command == "gate-list":
            return {"gates": world.get("gates", [])}
        if command == "run-show":
            return {"run": world["run"]}
    if argv[:2] == ("agent", "list"):
        return {"agents": world.get("agents", [])}
    if argv[:2] == ("terminal", "show"):
        return {"terminal": world["coordinator"]}
    raise TimeoutError(f"no fixture for {argv[:2]}")


hb._orca_cli = cli
hb.DELIVERIES = pathlib.Path(tempfile.mkdtemp()) / "none"  # no page journals
print(json.dumps(hb.queues(now, hb.time.monotonic() + 60)))
