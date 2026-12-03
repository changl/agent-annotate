"""Classic vs new view on the same decisions: what each costs him, counted in a real headless Chrome (round 21).

    python scripts/compare_views.py make <page copy> <out> <plan.json>   masked sandbox page (out/base) from a page copy;
                                                                          MASK="Name=Other;..." swaps words at run time
    python scripts/compare_views.py run <out> [--port 18760] [--runs 3]  M1 Max 16 and CI only: a fresh clone per run,
                                                                          classic then the new view; out/results/<view>-<n>.json
    python scripts/compare_views.py table <out>                          the markdown table: medians, totals, new / classic

plan.json: the decisions, in order: [{"id": card id, "kind": "choice|approve|text|image", "option": id or null,
"words": "..." or null, "pic": true (image: a generated picture is added as the agent's card.pics)}].
The browser half is scripts/compare_views.mjs: real CDP wheel steps bring each card into view, real clicks and keys answer it,
then Send. It logs every input; tally() here counts them, so the counting is tested without a browser.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLUG = "fld-compare"
VIEWS = ("classic", "next")
MEASURES = ("clicks", "keys", "scroll_px", "loads", "seconds")


# ---------- the sandbox page ----------
def _swap(text: str, pairs: list[tuple[str, str]]) -> str:
    for a, b in pairs:
        text = re.sub(rf"(?i)\b{re.escape(a)}\b", lambda m: b if m.group(0)[:1].isupper() else b.lower(), text)
    return text


_FILL = {n: w for w in "a an the time sound street people because something interesting understand".split() for n in [len(w)]}


def _filler(word: str) -> str:
    w = _FILL.get(len(word)) or ("lorem" * (len(word) // 5 + 1))[: len(word)]
    return w.capitalize() if word[:1].isupper() else w


def mask_html(html: str, pairs) -> str:
    """The document's words become filler of the same length (the layout stays); tags keep their ids, links go nowhere."""
    from agent_annotate.proto_data import scrub
    out, skip = [], False
    for part in re.split(r"(<[^>]+>)", html):
        if part.startswith("<"):
            name = re.match(r"</?\s*(\w+)", part)
            if name and name.group(1).lower() in ("script", "style"):
                skip = not part.startswith("</")
            part = re.sub(r'\b(href|src|alt|title)="[^"]*"', lambda m: f'{m.group(1)}="{"#" if m.group(1) in ("href", "src") else ""}"', part)
            out.append(scrub(_swap(part, pairs), escaped=True))
        elif skip:  # the anchor registry: its names become filler, its ids get the same swaps as the cards
            part = re.sub(r'("(?:name|grp|label|title|text)": ")((?:[^"\\]|\\.)*)"',
                          lambda m: m.group(1) + re.sub(r"[A-Za-z]+|\d", lambda w: "0" if w.group(0).isdigit() else _filler(w.group(0)), m.group(2)) + '"', part)
            out.append(scrub(_swap(part, pairs), escaped=True))
        else:
            out.append(re.sub(r"&[#\w]+;|[A-Za-z]+|\d|@", lambda m: m.group(0) if m.group(0).startswith("&") else "a" if m.group(0) == "@"
                              else "0" if m.group(0).isdigit() else _filler(m.group(0)), part))
    return "".join(out)


def _picture(path: Path, w=640, h=400) -> None:
    """A generated picture: grey panels on white, nothing taken from a real screen."""
    import struct
    import zlib
    rows = b"".join(b"\0" + b"".join(bytes([0xD0 if (x // 160 + y // 100) % 2 else 0xF4] * 3) for x in range(w)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def make(src: Path, out: Path, plan: list[dict]) -> Path:
    from agent_annotate.proto_data import scrub_json
    pairs = [tuple(p.split("=", 1)) for p in os.environ.get("MASK", "").split(";") if "=" in p]
    meta = json.loads((src / "current.meta.json").read_text())
    v = meta["current"]
    store = json.loads((src / "comments.json").read_text())
    page = out / "base" / "reviews" / SLUG
    (page / "versions").mkdir(parents=True)
    wanted, anchors = {d["id"]: d for d in plan}, {}
    for anchor, comments in store.get("anchors", {}).items():
        for c in comments:  # every open card of the current version; the plan answers some of them
            if (c.get("decision_request") and not c.get("decision") and c.get("status") == "open" and not c.get("withdrawn")
                    and c.get("version") == v):
                c = {k: x for k, x in c.items() if k not in ("answer_later", "origin_id", "origin_item_id")}
                if (wanted.get(c["id"]) or {}).get("pic"):
                    (page / "assets").mkdir(exist_ok=True)
                    _picture(page / "assets" / "picture.png")
                    c["decision_request"]["card"] = {"pics": [{"src": "assets/picture.png", "w": 320, "h": 200, "cap": "The sheet"}]}
                anchors.setdefault(anchor, []).append(c)
    cards = {c["id"]: c for cs in anchors.values() for c in cs}
    assert not set(wanted) - set(cards), f"plan cards not open on {v}: {set(wanted) - set(cards)}"
    for d in plan:  # the option's label too: a view may show its own id for it
        d["label"] = next((o["label"] for o in cards[d["id"]]["decision_request"]["options"] if o["id"] == d.get("option")), None)
    text = scrub_json(_swap(json.dumps({"schema_version": 2, "anchors": anchors, "archived": {}}, ensure_ascii=False), pairs))
    (page / "comments.json").write_text(text)
    html = mask_html((src / "versions" / f"{v}.html").read_text(), pairs)
    (page / "versions" / f"{v}.html").write_text(html)
    (page / "current.html").write_text(html)
    (page / "current.meta.json").write_text(json.dumps({"current": v, "name": "FastLane Drive (masked copy)",
                                                       "history": [meta["history"][-1]]}))
    (out / "plan.json").write_text(json.dumps(plan, indent=1))
    left = [a for a, _ in pairs if re.search(rf"(?i)\b{re.escape(a)}\b", text + html)]
    at = re.findall(r"[\w.+-]+@(?!example\.)[\w-]+\.[\w.]+", text + html)
    assert not left and not at, f"unmasked: {left} {at[:5]}"
    return page


# ---------- runs ----------
def serve(box: Path, port: int) -> None:
    sys.path.insert(0, str(ROOT / "tests/proto"))
    from r16_serve import env, still_running
    env(box)
    still_running(setattr)
    from agent_annotate.paths import WEB_DIR
    from agent_annotate.sync_server import ReviewHTTPServer, make_handler
    handler = make_handler(box / "reviews" / SLUG, slug=SLUG, bus_dir=box / "bus", skill_dir=WEB_DIR,  # classic's shell needs it
                           local_author="member@example.com", local_author_name="You")
    httpd = ReviewHTTPServer(("127.0.0.1", port), handler)
    print("ready", flush=True)
    httpd.serve_forever()


def run(out: Path, port: int, runs: int, probe: str = "") -> None:
    assert 18700 <= port <= 18799 and port not in (18780, 18781)
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    (out / "results").mkdir(exist_ok=True)
    stamp = time.strftime("%m%d-%H%M%S")  # each run its own fresh clone; earlier ones are kept
    for n in range(1, runs + 1):
        for view in VIEWS:
            box = out / "runs" / f"{stamp}-{probe}{view}-{n}"
            shutil.copytree(out / "base", box)
            meta = box / "reviews" / SLUG / "current.meta.json"
            if view == "next":
                meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
            server = subprocess.Popen([sys.executable, __file__, "serve", str(box), str(port)], stdout=subprocess.PIPE, text=True,
                                      env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
            try:
                assert server.stdout.readline().strip() == "ready"
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=60).read()
                shot = out / f"{probe}{view}-1440-light.png" if n == 1 else ""
                res = subprocess.run(["node", str(ROOT / "scripts/compare_views.mjs"), f"http://127.0.0.1:{port}/", probe + view,
                                      str(out / "plan.json"), str(shot)], capture_output=True, text=True, timeout=600,
                                     env={**os.environ, "CHROME": chrome})
            finally:
                server.kill()
                server.wait()
            got = json.loads(res.stdout.strip().splitlines()[-1]) if res.stdout.strip() else {"error": res.stderr[-2000:]}
            got["stored"] = stored(box / "reviews" / SLUG, json.loads((out / "plan.json").read_text()))
            got["load"] = os.getloadavg()[0]  # the Mac's 1-minute load when the run ended: the seconds depend on it
            (out / "results" / f"{probe}{view}-{stamp}-{n}.json").write_text(json.dumps(got, indent=1))
            print(view, n, got.get("error") or got.get("receipt"), got["stored"], flush=True)


def stored(page: Path, plan: list[dict]) -> dict:
    """What reached the page's store: each planned card's decision, and the rounds Send wrote."""
    cards = {c["id"]: c for cs in json.loads((page / "comments.json").read_text())["anchors"].values() for c in cs}
    rounds = (page / "rounds.ndjson").read_text().count("\n") if (page / "rounds.ndjson").exists() else 0
    return {"answered": sum(1 for d in plan if (cards[d["id"]].get("decision") or {}).get("verdict")), "rounds": rounds}


# ---------- counting ----------
def tally(log: dict, n: int) -> dict:
    """Per decision and for the round: clicks, keys, wheel distance, page loads, and seconds from page open.
    log["events"]: [{"d": decision index or "send", "type": "click"|"key"|"wheel", "dy": px}], log["answered_ms"][i],
    log["sent_ms"], log["loads"] (page loads after the first open)."""
    per = [{m: 0 for m in MEASURES} for _ in range(n)]
    send = {m: 0 for m in MEASURES}
    for e in log["events"]:
        row = send if e["d"] == "send" else per[e["d"]]
        if e["type"] == "click":
            row["clicks"] += 1
        elif e["type"] == "key":
            row["keys"] += 1
        elif e["type"] == "wheel":
            row["scroll_px"] += abs(e["dy"])
    for i, row in enumerate(per):
        row["seconds"] = round(log["answered_ms"][i] / 1000, 2)
    send["seconds"] = round(log["sent_ms"] / 1000, 2)
    total = {m: sum(r[m] for r in per) + send[m] for m in ("clicks", "keys", "scroll_px")}
    total |= {"loads": log["loads"], "seconds": send["seconds"]}
    return {"per": per, "send": send, "total": total}


def table(out: Path) -> str:
    plan = json.loads((out / "plan.json").read_text())
    runs = {v: [tally(json.loads(p.read_text()), len(plan)) for p in sorted((out / "results").glob(f"{v}-*.json"))
                if "error" not in json.loads(p.read_text())] for v in VIEWS}
    med = lambda xs: round(statistics.median(xs), 2)  # noqa: E731
    ratio = lambda a, b: "n/a" if not a else f"{b / a:.2f}"  # noqa: E731
    lines = [f"Runs that finished: classic {len(runs['classic'])}, new view {len(runs['next'])}. Medians of the runs.", "",
             "| # | card | kind | " + " | ".join(f"{m} classic / new" for m in MEASURES[:3]) + " | s from open, classic / new |",
             "|---|---|---|" + "---|" * 4]
    for i, d in enumerate(plan):
        cells = [f"{med([r['per'][i][m] for r in runs['classic']])} / {med([r['per'][i][m] for r in runs['next']])}" for m in MEASURES[:3]]
        cells.append(f"{med([r['per'][i]['seconds'] for r in runs['classic']])} / {med([r['per'][i]['seconds'] for r in runs['next']])}")
        lines.append(f"| {i + 1} | {d['id']} | {d['kind']} | " + " | ".join(cells) + " |")
    cells = [f"{med([r['send'][m] for r in runs['classic']])} / {med([r['send'][m] for r in runs['next']])}" for m in MEASURES]
    lines.append("| | Send (s: until it finished) | | " + " | ".join(cells[:3]) + f" | {cells[4]} |")
    lines += ["", "| per round | classic | new view | new / classic |", "|---|---|---|---|"]
    for m in MEASURES:
        a, b = med([r["total"][m] for r in runs["classic"]]), med([r["total"][m] for r in runs["next"]])
        lines.append(f"| {m.replace('_', ' ')} | {a} | {b} | {ratio(a, b)} |")
    for v in VIEWS:
        lines.append(f"\n{v}, per run (clicks, keys, scroll px, loads, s): "
                     + "; ".join(", ".join(str(r["total"][m]) for m in MEASURES) for r in runs[v]))
    return "\n".join(lines)


def main(argv=None) -> int:
    a = (argv or sys.argv[1:])
    if a[0] == "make":
        print(make(Path(a[1]), Path(a[2]), json.loads(Path(a[3]).read_text())))
    elif a[0] == "serve":
        serve(Path(a[1]).resolve(), int(a[2]))
    elif a[0] == "run":
        port = int(a[a.index("--port") + 1]) if "--port" in a else 18760
        run(Path(a[1]).resolve(), port, int(a[a.index("--runs") + 1]) if "--runs" in a else 3, "probe-" if "--probe" in a else "")
    elif a[0] == "table":
        print(table(Path(a[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
