"""What the reviewer waits for on a private copy of a long page: reload after an agent write, answer, Send.

PYTHONPATH=src python scripts/bench_send_e2e.py --source <page dir> --output /tmp/e2e.json
Real headless Chrome against an in-process server on a sandbox port (18700-18799), with
tests/conftest.py isolation, the live server's warm-after-change thread, and a fake Orca that
accepts deliveries after --orca-delay seconds. Each request records its wall and server CPU.

--routes skips the browser: one request at a time (no contention), each cProfiled, for the
reads a reload makes after an agent write and the writes a Send makes.
"""
import argparse
import cProfile
import gzip
import io
import json
import os
import pstats
import shutil
import statistics
import sys
import threading
import time
import urllib.request
from pathlib import Path

from agent_annotate.server_malloc import use_server_allocator

if __name__ == "__main__":
    use_server_allocator()  # the production page server's allocator; before the sandbox, which a re-exec would leak

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "browser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import conftest  # noqa: E402  (tests/conftest.py: the sandbox, ahead of tests/browser's)

from agent_annotate import delivery  # noqa: E402
from agent_annotate.paths import STATE_DIR, WEB_DIR  # noqa: E402
from agent_annotate.sync_server import ReviewHTTPServer, _warm_after_change, make_handler  # noqa: E402


def allocator_probe(port):
    import json, os, re, socket, subprocess
    with socket.create_connection(("127.0.0.1", port), timeout=2):
        pass
    cmd = subprocess.check_output(["ps", "eww", "-p", str(os.getpid()), "-o", "command="], text=True)
    initial = bool(re.search(r"\sMallocLargeCache=0(?:\s|$)", cmd))
    live = [os.getenv("MallocLargeCache"), os.getenv("AGENT_ANNOTATE_MALLOC_DEFAULT")]
    assert initial and live == [None, None], (initial, live)
    print(json.dumps({"pid": os.getpid(), "port": port, "initial_allocator": "0", "live": live, "load": os.getloadavg()}), flush=True)


RESOURCES = """() => performance.getEntriesByType('resource').map(e => [e.name.replace(location.origin, ''),
  Math.round(e.startTime), Math.round(e.responseEnd), e.decodedBodySize])"""


def prepare(root, source):
    page = (root / "page").resolve()
    shutil.copytree(source, page, ignore=shutil.ignore_patterns("*.lock", "*.log", "*.off-*", ".plans-backfill-backups"))
    meta = json.loads((page / "current.meta.json").read_text())
    meta.pop("owner", None)
    (page / "current.meta.json").write_text(json.dumps(meta))
    return page


def serve(root, page, port, delay, profile, warm=True):
    base = make_handler(page, slug=root.name, bus_dir=root / "bus", local_author="bench@example.test",
                        local_author_name="Bench Reviewer", skill_dir=WEB_DIR)
    log, profiles, one_profiler = [], {}, threading.Lock()

    class Handler(base):
        def parse_request(self):
            # A keep-alive connection idles in readline; time each request from its first line.
            self.t0 = time.perf_counter()
            return super().parse_request()

        def handle_one_request(self):
            begin = time.thread_time()
            prof = cProfile.Profile() if profile else None
            try:
                if prof:  # one profiler per process (3.12); the client is sequential, so this only waits out a tail
                    with one_profiler:
                        prof.runcall(super().handle_one_request)
                else:
                    super().handle_one_request()
            finally:
                if getattr(self, "raw_requestline", None) and getattr(self, "path", None) and hasattr(self, "t0"):
                    route = f"{self.command} {self.path.split('?author=')[0].split('&author=')[0]}"
                    log.append({"route": route, "start": self.t0, "wall_ms": (time.perf_counter() - self.t0) * 1000,
                                "cpu_ms": (time.thread_time() - begin) * 1000})
                    if prof:
                        prof.create_stats()
                        profiles.setdefault(route, []).append(prof)

    server = ReviewHTTPServer(("127.0.0.1", port), Handler)
    allocator_probe(server.server_port)
    server.server_close()
    raise SystemExit(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if warm:  # as the live server does (sync_server.main): rebuild what an open reads after each change
        watched = [page / "comments.json", page / "current.meta.json", root / "bus" / f"{root.name}.ndjson"]
        threading.Thread(target=_warm_after_change, args=(port, "", watched), daemon=True,
                         kwargs={"readers": lambda: [w for w in Handler._categories_answers if not w.startswith("agent:")]}).start()
    proc = delivery._process(os.getpid())
    target = {"pid": os.getpid(), "process_start": proc[0], "agent": Path(proc[1]).name,
              "handle": "term_fake", "incarnation": "fake", "worktree": "fake"}
    record = {"slug_dir": str(page), "port": port, "bus_file": str(root / "bus" / f"{root.name}.ndjson"),
              "owner_session": "benchmark", "owner_target": target, "workspace_primary": True}
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # The server finds its owner under the bus folder's name (sync_server._registered_record).
    (STATE_DIR / "bus.json").write_text(json.dumps({"slugs": {root.name: record}}))
    fake = root / "fake-orca"
    fake.write_text('#!/usr/bin/env python3\nimport json,time\n'
                    f'time.sleep({delay})\n'
                    f'terminal={{"incarnationId":"fake","worktreeId":"fake","agentIdentity":{target["agent"]!r},"connected":True,"writable":True}}\n'
                    'print(json.dumps({"ok":True,"result":{"terminal":terminal,"send":{"accepted":True,"prompt":{"stages":["input_accepted"]}}}}))\n')
    fake.chmod(0o700)
    os.environ["ORCA_CLI_COMMAND"] = str(fake)
    return server, log, profiles


def call(base, path, body=None, agent=False):
    headers = {"Content-Type": "application/json", "Accept-Encoding": "gzip"}
    if body is None:
        headers["Sec-Fetch-Site"] = "same-origin"  # as the warm thread reads
    if agent:
        headers["X-Annotate-Agent"] = "agent:bench"
    request = urllib.request.Request(base + path.lstrip("/"), method="POST" if body is not None else "GET",
                                     data=json.dumps(body).encode() if body is not None else None, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        body = response.read()
        return gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body


def agent_write(base, n):
    """What the page's agent does between reloads: post one note."""
    call(base, "api/comments", {"anchor_id": "s:bench", "text": f"Agent note {n}"}, agent=True)


def window(log, since):
    rows = [r for r in log if r["start"] >= since]
    return {"requests": len(rows), "server_cpu_ms": round(sum(r["cpu_ms"] for r in rows)),
            "rows": [[r["route"][:90], round(r["wall_ms"]), round(r["cpu_ms"])] for r in rows]}


def sample(page, base, log, n):
    out = {"load": os.getloadavg()[0]}
    agent_write(base, n)
    since = time.perf_counter()
    t0 = time.perf_counter()
    page.reload()
    page.locator("#comment-list .citem").first.wait_for(timeout=60000)
    out["reload_first_cards_ms"] = round((time.perf_counter() - t0) * 1000)
    page.locator('body[data-ready="1"]').wait_for(state="attached", timeout=60000)
    page.wait_for_load_state("networkidle", timeout=60000)
    out["reload_complete_ms"] = round((time.perf_counter() - t0) * 1000)
    out["reload_bytes"] = sum(r[3] for r in page.evaluate(RESOURCES))
    out["reload"] = window(log, since)

    page.evaluate("() => window.AA.rail.reveal()")
    since = time.perf_counter()
    t0 = time.perf_counter()
    # A loose note, whatever the copy's questions ask: a draft in the tab, saved by Send itself.
    page.locator("#general-feedback-toggle").click()
    page.locator("#gf-ta").fill(f"Bench note {n}")
    page.locator("#gf-done").click()
    page.locator("#send-btn:not([disabled])").wait_for(timeout=60000)
    out["answer_ms"] = round((time.perf_counter() - t0) * 1000)
    page.wait_for_load_state("networkidle", timeout=60000)
    out["answer"] = window(log, since)

    page.evaluate("() => { performance.setResourceTimingBufferSize(100000); performance.clearResourceTimings(); }")
    since = time.perf_counter()
    page.locator("#send-btn").click()
    page.locator("#round-submit-btn").wait_for(state="visible")
    t0 = time.perf_counter()
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=60000)
    out["send_shown_ms"] = round((time.perf_counter() - t0) * 1000)
    page.wait_for_load_state("networkidle", timeout=60000)
    out["send_settled_ms"] = round((time.perf_counter() - t0) * 1000)
    out["send_bytes"] = sum(r[3] for r in page.evaluate(RESOURCES))
    out["send"] = window(log, since)
    out["delivered"] = json.loads(call(base, "api/delivery")).get("latest")  # reached the fake Orca?
    out["load_after"] = os.getloadavg()[0]
    return out


def browser_run(base, log, samples):
    from playwright.sync_api import sync_playwright
    from single_page import CHROME
    results = []
    with sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=str(CHROME), headless=True)
        try:
            page = browser.new_context(viewport={"width": 1440, "height": 960}).new_page()
            page.goto(base + "#view=review", wait_until="networkidle", timeout=120000)  # warm-up, discarded
            for n in range(samples):
                results.append(sample(page, base, log, n))
                print(json.dumps({k: v for k, v in results[-1].items() if not isinstance(v, dict)}), flush=True)
        finally:
            browser.close()
    keys = [k for k in results[0] if k.endswith(("_ms", "_bytes"))]
    return {"summary": {k: statistics.median(r[k] for r in results) for k in keys}, "samples": results}


def recorded(log, count):
    """The handler logs a request after its response is read: wait for it before counting."""
    deadline = time.monotonic() + 30
    while len(log) < count and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(log) >= count, f"{len(log)} of {count} requests recorded"


def routes_run(base, log, profiles, samples):
    """Each route alone, after the change that makes it rebuild."""
    reads = ("comments.json?view=page", "api/categories", "api/history?latest=1", "current.meta.json")
    for path in reads:
        call(base, path)
    recorded(log, len(reads))
    del log[:]
    profiles.clear()
    for n in range(samples):
        agent_write(base, n)
        for path in reads:
            call(base, path)
        call(base, "api/comments", {"anchor_id": "general:bench", "text": f"Reviewer note {n}"})
        call(base, "api/push-session", {})
        for path in reads:
            call(base, path)
        recorded(log, (n + 1) * (3 + 2 * len(reads)))
    cpu = {}
    for r in log:
        cpu.setdefault(r["route"], []).append(r["cpu_ms"])
    text = {}
    for route, profs in profiles.items():
        stream = io.StringIO()
        stats = pstats.Stats(profs[0], stream=stream)
        for p in profs[1:]:
            stats.add(p)
        stats.sort_stats("cumulative").print_stats(40)
        text[route] = stream.getvalue()
        if os.environ.get("BENCH_PROFILE_DIR"):  # raw stats, for pstats callers/callees
            stats.dump_stats(Path(os.environ["BENCH_PROFILE_DIR"]) / (route.replace("/", "_").replace(" ", "").replace("?", "_") + ".prof"))
    return {"cpu_ms_median": {k: round(statistics.median(v)) for k, v in cpu.items()},
            "cpu_ms_all": {k: [round(x) for x in v] for k, v in cpu.items()}, "profiles": text}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--port", type=int, default=18741)
    parser.add_argument("--orca-delay", type=float, default=0.3)
    parser.add_argument("--routes", action="store_true", help="no browser: one request at a time, profiled")
    args = parser.parse_args()
    assert 18700 <= args.port <= 18799, "sandbox ports only"
    root = conftest._SANDBOX / "e2e"
    page_dir = prepare(root, args.source)
    server, log, profiles = serve(root, page_dir, args.port, args.orca_delay, args.routes, warm=not args.routes)
    base = f"http://127.0.0.1:{args.port}/"
    load = os.getloadavg()[0]
    try:
        report = routes_run(base, log, profiles, args.samples) if args.routes else browser_run(base, log, args.samples)
    finally:
        server.shutdown()
        server.server_close()
    report.update(source=str(args.source), load_before=load, load_after=os.getloadavg()[0])
    args.output.write_text(json.dumps(report, indent=1))
    print(json.dumps(report.get("summary") or report["cpu_ms_median"]))


if __name__ == "__main__":
    main()
