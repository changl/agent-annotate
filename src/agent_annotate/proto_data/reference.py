"""Reference tab data: the page's plans by topic, the go-live checklist, the pages its project.json tabs name, its Windmill
workflows and the project's own files and findings. (Its documents are listed in Pages & links only; documents() serves it.)
Reads the page dir, its own board (bd --readonly, project.board), the Windmill folders its projects.toml table lists
(wmill, read only) and the pages and folders its own records name, all read only. Writes nothing.
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from ..categories import is_archive_plan, list_plans
from ..plan_topics import file_plans
from . import bead_links, project, scrub
from .questions import _mine, note_thread, was_sent


def plain(s: str, n: int = 200) -> str:
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


_boards: dict = {}  # board folder -> {"at", "beads"}
_board_lock = threading.Lock()


def board(where: Path | None) -> dict:
    """{id: [title, state]} from this page's own board (project.board), read only, cached a minute. A page with no board
    gets none: never another project's titles.
    The list takes 2-14 s, so only the first read waits; past a minute the last list answers and a new one runs in the background."""
    if where is None:
        return {}
    c = _boards.get(str(where))
    if c is None or not c["at"]:  # never read yet, or the first read is on its way
        with _board_lock:  # one read at a time: overlapping requests wait and share it
            return _board_read(where)
    if time.time() - c["at"] > 60 and _board_lock.acquire(blocking=False):
        def again():
            try:
                _board_read(where)
            finally:
                _board_lock.release()
        threading.Thread(target=again, daemon=True).start()
    return c["beads"]


def _board_read(where: Path) -> dict:
    c = _boards.setdefault(str(where), {"at": 0.0, "beads": {}})
    if time.time() - c["at"] > 60:
        try:
            out = subprocess.run(["bd", "-C", str(where), "--readonly", "list", "--all", "--limit", "0", "--brief", "--flat", "--json"],
                                 capture_output=True, text=True, timeout=20, check=True).stdout
            c["beads"] = {b["id"]: [(b.get("title") or ""), (b.get("status") or "").replace("_", " ")] for b in json.loads(out)}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass  # an unreadable board: task lines show the id alone
        c["at"] = time.time()
    return c["beads"]


def state_of(plan: dict, waiting: set = frozenset()) -> str:
    """Proposed waits on him, Approved was decided, the rest stand for reference. waiting: the plan docs ("plan:<id>")
    holding a card that needs him, by classic's own rule (categories.comment_needs_reviewer, its Plans count)."""
    if plan.get("section") == "approved":
        return "ok"
    if f"plan:{plan.get('id')}" in waiting:
        return "prop"
    return "prop" if re.search(r"\b(draft|proposal|proposed)\b", plan.get("title") or "", re.I) else "ref"


def waiting_plans(store: dict) -> set:
    """The plan docs with a card that waits on him, as classic counts Plans' needs-you."""
    from ..categories import comment_category, comment_needs_reviewer
    return {c.get("doc") for items in (store.get("anchors") or {}).values() for c in items
            if comment_category(c) == "plans" and comment_needs_reviewer(c)}


def checklist(page_dir: Path, rx=None) -> dict | None:
    """The go-live checklist plan's status table, one row per item: [platform, item, state, who, bead (its board's id, rx)]."""
    vd = page_dir / "plans" / "go-live-checklist" / "versions"
    files = sorted(vd.glob("v*.html"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)) if vd.is_dir() else []
    if not files:
        return None
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", files[-1].read_text(errors="ignore"), re.S):
        td = [plain(c, 120) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(td) >= 5 and td[2] in ("done", "in progress", "not started", "blocked"):
            bead = ((rx.findall(tr) if rx else []) or [""])[0]
            rows.append([td[0], re.sub(r"\s+A\d\d\b.*$", "", td[1]), td[2], td[3], bead])
    return {"plan": "go-live-checklist", "version": files[-1].stem,
            "when": datetime.fromtimestamp(files[-1].stat().st_mtime).strftime("%Y-%m-%d"), "items": rows}


def sized(url: str, f: Path) -> str:
    """The picture's size on its address (#wh=WxH, read by Proto.media.wh), as today's release writes width and height,
    so every reader keeps its space while it loads (r12 audit19 reference 1); unchanged when its size can't be read."""
    from ..images import image_size
    try:
        size = image_size(f.read_bytes())
    except OSError:
        size = None
    return f"{url}#wh={size[0]}x{size[1]}" if size and size[0] > 0 and size[1] > 0 else url


# ---------------------------------------------------------------- Windmill workflows: the page's own folders (projects.toml windmill)

FLOWS_TTL = 600  # seconds: one read is a wmill call per flow and per run, so flows are read at most every 10 minutes
FLOWS_MAX = 16
_flows: dict = {}  # folders -> (when read, records)
_flows_lock = threading.Lock()


def _wm(*a):
    """One read-only wmill call's JSON with its stored login (no token is read or passed here); None when it fails."""
    from .running import run_json
    try:
        return run_json(["wmill", *a, "--json"], timeout=60)
    except Exception:
        return None


def _mods(ms) -> list:
    """A flow's steps as Windmill keeps them: id, name, kind, branch and loop shape; never code, arguments or results."""
    out = []
    for m in ms or []:
        v = m.get("value") or {}
        x = {"id": m.get("id"), "summary": m.get("summary") or "", "type": v.get("type"), "suspend": bool(m.get("suspend")),
             "stop_if": bool(m.get("stop_after_if"))}
        if v.get("modules") is not None:
            x["modules"] = _mods(v["modules"])
        if v.get("branches") is not None:
            x["branches"] = [{"summary": b.get("summary") or "", "modules": _mods(b.get("modules"))} for b in v["branches"]]
            x["default"] = _mods(v.get("default"))
        out.append(x)
    return out


def wm_flows(folders: list) -> dict:
    """{path: record} for each flow in these Windmill folders, read only: its steps, its enabled schedule, its newest
    finished run (each step's state) and how many runs wait before it."""
    if not folders:
        return {}
    paths = [f["path"] for f in _wm("flow", "list") or [] if isinstance(f, dict) and not f.get("archived")
             and any(str(f.get("path") or "").startswith(p) for p in folders)][:FLOWS_MAX]
    when = {s.get("script_path"): (s.get("schedule"), s.get("timezone") or "") for s in _wm("schedule", "list") or []
            if isinstance(s, dict) and s.get("enabled") and s.get("is_flow")}

    def one(p):
        f, last, queued = _wm("flow", "get", p) or {}, None, 0
        for jb in _wm("job", "list", "--script-path", p, "--limit", "6") or []:
            j = _wm("job", "get", jb.get("id"))
            if j and j.get("completed_at"):
                last = j
                break
            queued += 1
        v, fs = f.get("value") or {}, (last or {}).get("flow_status") or {}
        return {"summary": f.get("summary"), "description": f.get("description"), "edited_at": f.get("edited_at"),
                "cron": (when.get(p) or ("", ""))[0], "tz": (when.get(p) or ("", ""))[1], "queued": queued,
                "modules": _mods(v.get("modules")), "failure": _mods([v["failure_module"]] if v.get("failure_module") else []),
                "last": {"started_at": last.get("started_at"), "success": last.get("success"), "duration_ms": last.get("duration_ms"),
                         "steps": [{k: s.get(k) for k in ("id", "type", "branch_chosen", "skipped") if s.get(k) is not None}
                                   for s in fs.get("modules") or []]} if last else None}
    with ThreadPoolExecutor(4) as ex:
        return dict(zip(paths, ex.map(one, paths)))


def _flows_read(folders: tuple) -> dict:
    """wm_flows, kept FLOWS_TTL and read behind the answer: an older read answers while a fresh one is made. The first waits
    up to 10 s; a slower Windmill shows its flows on the next build (Reference rebuilds behind once a minute)."""
    hit = _flows.get(folders)
    if (hit is None or time.time() - hit[0] > FLOWS_TTL) and _flows_lock.acquire(blocking=False):
        def again():
            try:
                _flows[folders] = (time.time(), wm_flows(list(folders)))
            finally:
                _flows_lock.release()
        t = threading.Thread(target=again, daemon=True)
        t.start()
        if hit is None:
            t.join(10)
    return (_flows.get(folders) or (0, {}))[1]


def every(cron: str | None, tz: str = "") -> str:
    """A Windmill schedule (six fields, seconds first) in words, for the usual shapes; no schedule runs on request."""
    f = (cron or "").split()
    if len(f) != 6:
        return f"on schedule {cron}" if cron else "on request"
    _, mi, h, dom, mon, dow = f
    n = lambda x: (re.fullmatch(r"(?:\*|\d+)/(\d+)", x) or [None, None])[1]
    if dom != "*" or mon != "*":
        return f"on schedule {cron}"
    if h == "*" and (mi == "*" or n(mi)):
        return f"every {n(mi)} minutes" if n(mi) else "every minute"
    if mi.isdigit() and (h == "*" or n(h)):
        return f"every {n(h)} hours" if n(h) else "every hour"
    if mi.isdigit() and h.isdigit():
        return f"every {'day' if dow == '*' else dow.capitalize()} at {int(h):02}:{int(mi):02}" + (f" {tz}" if tz else "")
    return f"on schedule {cron}"


def _steps(modules: list, last: dict) -> list:
    out = []
    for m in modules or []:
        s = last.get(m["id"]) or {}
        step = {"id": m["id"], "n": plain(m.get("summary") or m["id"], 80), "t": m.get("type") or "", "wait": bool(m.get("suspend")),
                "stop": bool(m.get("stop_if")), "st": "" if not s else "skipped" if s.get("skipped") else {"Success": "ok", "Failure": "fail"}.get(s.get("type"), "")}
        if m.get("modules") is not None:
            step["sub"] = _steps(m["modules"], {})
        if m.get("branches") is not None:
            chosen = s.get("branch_chosen") or {}
            step["br"] = [[plain(b.get("summary") or "", 60) or "If", _steps(b.get("modules"), {}),
                           bool(s) and chosen.get("type") == "branch" and chosen.get("branch") == i] for i, b in enumerate(m["branches"])]
            step["br"].append(["Otherwise", _steps(m.get("default"), {}), bool(s) and chosen.get("type") == "default"])
        out.append(step)
    return out


def flows(page_dir: Path) -> list:
    """The page's own Windmill workflows: the folders its projects.toml table lists (windmill); [] when it lists none."""
    w = project.config(page_dir).get("windmill")
    folders = tuple(p for p in w if isinstance(p, str) and p) if isinstance(w, list) else ()
    out = []
    for path, f in (_flows_read(folders) if folders else {}).items():
        last = f.get("last") or {}
        done = {s["id"]: s for s in last.get("steps") or [] if s.get("id")}
        out.append({"id": "flow:" + path.split("/", 1)[-1].replace("/", "-"), "t": plain(f.get("summary") or path.rsplit("/", 1)[-1].replace("_", " "), 90),
                    "when": every(f.get("cron"), f.get("tz") or ""), "what": plain(f.get("description") or "", 400),
                    "edited": (f.get("edited_at") or "")[:10], "steps": _steps(f.get("modules"), done), "fail": _steps(f.get("failure"), {}),
                    "queued": f.get("queued") or 0, "last": {"at": (last.get("started_at") or "")[:16].replace("T", " "), "ok": last.get("success"),
                                                            "s": round((last.get("duration_ms") or 0) / 1000)} if last else None})
    return out


# ---------------------------------------------------------------- the project's documents (project.json documents)

DOC_EXT = {".md": "md", ".pdf": "pdf", ".docx": "word", ".doc": "word", ".csv": "sheet", ".xlsx": "sheet", ".mov": "video", ".mp4": "video"}
DOC_SKIP = {"orchestration", "evidence", "node_modules", ".git", "archive", "tools", "usage-reports"}
MD_INLINE = 120_000  # a longer Markdown file is listed but opens nowhere
DOC_PIC = "proto/doc/"  # where the page serves a document's picture (proto_data.serve)
_PIC_LINE = re.compile(r"^(\s*!\[[^\]\n]*\]\(\s*)([^)\s]+)(\s*\)\s*)$", re.M)  # a picture on its own line, as pagegen._IMAGE
_TABLE_LINE = re.compile(r"^\s*\|.*$", re.M)
_PIC_CELL = re.compile(r"(!\[[^\]\n]*\]\(\s*)([^)\s]+)(\s*\))")  # each picture in a table cell, as pagegen._CELL_IMAGE


def doc_picture(page_dir: Path, rel: str) -> Path | None:
    """The picture file at rel under one of the folders the page's project.json documents lists, or None: an image of at
    most 10 MB, as today's release takes, inside the folder, never a hidden one."""
    from ..images import IMAGE_SUFFIXES, MAX_IMAGE_BYTES
    root, folders, _ = project.documents(page_dir)
    parts = Path(rel).parts
    if root is None or not parts or parts[0] not in folders or any(p.startswith(".") or p == ".." for p in parts):
        return None
    p = root / rel
    try:
        ok = p.resolve().is_relative_to(root.resolve()) and p.suffix.lower() in IMAGE_SUFFIXES and p.is_file() and p.stat().st_size <= MAX_IMAGE_BYTES
    except OSError:
        return None
    return p if ok else None


def doc_pictures(text: str, md: Path, page_dir: Path, root: Path) -> str:
    """Each picture line's file found as today's release finds it (pagegen.ImageStore: relative to the Markdown file's folder,
    or an absolute path), linked to where the page serves it; a URL or a file not found keeps its description only."""
    import urllib.parse

    def one(m: re.Match) -> str:
        ref, url = m[2], ""
        if not re.match(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)", ref):
            p = Path(urllib.parse.unquote(ref)).expanduser()
            try:
                rel = Path(os.path.normpath(p if p.is_absolute() else md.parent / p)).relative_to(root).as_posix()
            except ValueError:
                rel = ""
            f = doc_picture(page_dir, rel) if rel else None
            if f:
                url = sized(DOC_PIC + urllib.parse.quote(rel), f)
        return m[1] + url + m[3]
    return _TABLE_LINE.sub(lambda t: _PIC_CELL.sub(one, t[0]), _PIC_LINE.sub(one, text))


def documents(page_dir: Path, text: bool = True) -> dict:
    """The project's own document files: the files at the top of the folder its project.json documents names and in the
    subfolders it lists, two folders deep. Markdown carries its text so it opens in place. None named: none listed.
    text=False: Markdown carries md 1 instead, and its text comes from the docs area when a file is opened (P7b: 2.1 MB on the biggest page)."""
    root, folders, _ = project.documents(page_dir)
    files = []
    if root is None or not root.is_dir():
        return {"files": files, "groups": {}}
    for d, ds, fs in os.walk(root):
        rel = Path(d).relative_to(root)
        top = rel.parts[0] if rel.parts else ""
        if rel.parts and top not in folders:  # app checkouts, keys, member data, agent notes: only the listed folders
            ds[:] = []
            continue
        ds[:] = sorted(x for x in ds if x not in DOC_SKIP and not x.startswith(("run_", ".")))
        if len(rel.parts) >= 3:
            ds[:] = []
        for name in sorted(fs):
            p, kind = Path(d) / name, DOC_EXT.get(Path(name).suffix.lower())
            if not kind or name in ("AGENTS.md", "CLAUDE.md") or ".bak" in name:
                continue
            st = p.stat()
            row = {"n": name, "g": top, "sub": "/".join(rel.parts[1:]), "k": kind,
                   "kb": max(1, round(st.st_size / 1024)), "d": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")}
            if kind == "md" and st.st_size <= MD_INLINE:
                row["md"] = doc_pictures(p.read_text(errors="ignore"), p, page_dir, root) if text else 1
            files.append(row)
    groups = {g: g.replace("-", " ").capitalize() if g else "Project folder" for g in {f["g"] for f in files}}
    return {"files": files, "groups": groups}


# the mock's names for the audits it lists (round9/final/build/build.py); any other audit keeps its folder name
FIND_TITLES = {"burnt-damascus-etching-audit-2026-10-27": "Etching audit: Burnt Damascus knives"}


def findings(meta: dict, page_dir: Path | None = None) -> list:
    """The project's audits (outputs/<audit>/findings.json in its own folder, read only) as findings registers,
    the way the mock shows Rebex's etching audit: what was screened, the conclusion, each finding with its proof picture."""
    import base64
    src = meta.get("proto_source") or page_dir
    root = Path(src).parents[1] if src and len(Path(src).parents) > 1 else None  # <project>/reviews/<slug>
    out = []
    for fj in sorted(root.glob("outputs/*/findings.json")) if root and root.is_dir() else []:
        try:
            j = json.loads(fj.read_text())
        except (OSError, ValueError):
            continue
        items = []
        for r in j.get("references") or []:
            pic = root / (r.get("preview") or "")
            items.append({"label": plain(r.get("label") or "", 120), "text": plain(r.get("finding") or "", 600), "file": (r.get("original") or ""),
                          "sha": (r.get("original_sha256") or "")[:12], "state": "Rebex mark seen" if r.get("rebex_etching_visible") else "No Rebex mark",
                          "src": "data:image/jpeg;base64," + base64.b64encode(pic.read_bytes()).decode() if pic.is_file() and pic.suffix.lower() in (".jpg", ".jpeg") else ""})
        when = (j.get("audited_at") or "")[:10]
        out.append({"id": "find:" + fj.parent.name, "t": FIND_TITLES.get(fj.parent.name, fj.parent.name.replace("-", " ").capitalize()), "kind": "data", "st": "ref",
                    "from": f"outputs/{fj.parent.name}/findings.json", "d": when, "find": {
                        "when": when, "conclusion": plain(j.get("conclusion") or "", 600), "limits": [plain(x, 300) for x in j.get("limitations") or []],
                        "untouched": not j.get("originals_changed") and not j.get("catalog_selections_changed"),
                        "screened": [[j[k], w] for k, w in (("photoshoot_originals_screened", "photoshoot originals"), ("owner_supplied_originals_screened", "owner originals"),
                                                            ("burnt_family_manufacturer_sources_screened", "manufacturer pictures")) if isinstance(j.get(k), int)],
                        "items": items}})
    return out


COPY_ST = {"needs_you": "Needs you", "held": "Held back", "done": "Done"}


def _delta_text(rev: dict | None) -> str:
    return plain("".join(o["insert"] for o in ((rev or {}).get("delta") or {}).get("ops", []) if isinstance(o.get("insert"), str)), 600)


def copy_library(page_dir: Path) -> dict | None:
    """The page's Copy library (copy.json), as the mock reads it: each piece of text with its state, its current wording
    and the wording before it. Every line, Needs you first."""
    try:
        blocks = json.loads((page_dir / "copy.json").read_text()).get("blocks") or []
    except (OSError, ValueError):
        return None
    if not blocks:
        return None
    lines = []
    for b in sorted(blocks, key=lambda b: list(COPY_ST).index(b["status"]) if b.get("status") in COPY_ST else 3):
        rv = b.get("revisions") or []
        ci = next((i for i, r in enumerate(rv) if r.get("id") == b.get("current")), len(rv) - 1)
        lines.append([plain(b.get("title") or b.get("id") or "", 80), _delta_text(rv[ci] if rv else None),
                      COPY_ST.get(b.get("status"), "Done"), _delta_text(rv[ci - 1]) if ci > 0 else "",
                      list(dict.fromkeys(t for j, r in enumerate(rv) if j != ci and (t := _delta_text(r))))[-5:],  # its other wordings, earlier and proposed
                      # what api/copy/<block>/… takes, as classic's Library sends it: the block, its latest revision, the earlier one
                      b.get("id"), rv[-1].get("id") if rv else None, rv[ci - 1].get("id") if ci > 0 else None,
                      # the latest revision as classic's editor opens it (Quill ops: headings 1-3, lists, marks), whole, never cut
                      ((rv[-1].get("delta") or {}).get("ops") or []) if rv else []])
    n = {s: sum(1 for x in lines if x[2] == s) for s in COPY_ST.values()}
    return {"id": "copy-library", "t": "Copy library", "kind": "text", "st": "prop", "from": "copy.json",
            "d": datetime.fromtimestamp((page_dir / "copy.json").stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            "m": f"{len(lines)} pieces of text · " + " · ".join(f"{v} {k.lower()}" for k, v in n.items() if v), "copy": lines}


STORE = "assets/preview-store"  # under assets/, so the page server serves it: sandboxed, scripts allowed
# The server refuses the sandboxed store's own requests for styles, scripts and pictures (cross-site), so each page is
# staged whole: its styles, the two scripts and the pictures inlined. The sandbox has no storage either, so the demo cart
# and colour choice live in the frame's name, which lasts while he browses the store's pages in the frame.
STORE_SHIM = ("var rbxStore=(function(){try{window.localStorage.length;return window.localStorage}catch(e){}"
              "var all=function(){try{return JSON.parse(window.name)||{}}catch(e){return {}}};"
              "return {getItem:function(k){var a=all();return k in a?a[k]:null},"
              "setItem:function(k,v){var a=all();a[k]=String(v);window.name=JSON.stringify(a)}}})();\n"
              "window.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href]'),h=a&&a.getAttribute('href');"
              "if(h&&!e.defaultPrevented&&/^[\\w-]+\\.html/.test(h)&&window.parent!==window){e.preventDefault();window.parent.postMessage({rbxStore:h},'*')}});\n")
STORE_IMG = 'CDN + p + "&width=" + (w || 600)'  # site.js: how it names a shop picture
PIC = re.compile(r"cdn/((?:products|files)/[^\"'?&\s)]+)[^\"'\s)]*")


def stage_store(copy_dir: Path) -> int:
    """Rebex's prototype store into a copy's assets/preview-store/, as the mock builds it (round9/final/build/build.py):
    its pages, working, the shop's pictures swapped for this Mac's downloaded copies (600 px), fonts and outside links
    dropped. Reads the project folder only; returns how many pictures were not on this Mac."""
    import base64
    import io
    src = (json.loads((copy_dir / "current.meta.json").read_text()).get("proto_source") or "")
    root = Path(src).parents[1] if src else None
    site, out = (root / "prototype" / "site" if root else None), copy_dir / STORE
    if not site or not (site / "index.html").is_file():
        return 0
    try:
        log = json.loads((root / "catalog" / "download-log.json").read_text())["results"]
    except (OSError, ValueError, KeyError):
        log = []
    local = {Path(r["path"]).name.split("-", 1)[1]: root / "catalog" / r["path"] for r in log if r.get("ok") and "-" in Path(r.get("path") or "").name}
    pics, miss = {}, set()

    def pic(p: str) -> str:
        if p not in pics:
            try:
                from PIL import Image
                im = Image.open(local[Path(p).name]).convert("RGB")
                im.thumbnail((600, 600))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=70)
                pics[p] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
            except (KeyError, ImportError, OSError):
                pics[p] = ""
                miss.add(p)
        return pics[p]

    def read(rel: str) -> str:
        t = (site / rel).read_text(errors="ignore") if (site / rel).is_file() else ""
        t = re.sub(r"<link[^>]+fonts\.googleapis\.com[^>]*>", "", t)
        # masked here: these pages are served as files, and only a copy's JSON replies are masked on the way out
        return scrub(re.sub(r"https?://[^\s\"'<>)]+", "#", t.replace("https://rebexcutlery.com/cdn/shop/", "cdn/")))

    logo = site / "img" / "logo-mono.png"
    css = read("css/site.css").replace("../img/logo-mono.png", "data:image/png;base64," + base64.b64encode(logo.read_bytes()).decode() if logo.is_file() else "")
    products, js = read("js/products.js"), read("js/site.js").replace("localStorage", "rbxStore")
    names = {p: pic(p) for p in re.findall(r"\"((?:products|files)/[^\"?]+)\?v=", products)}
    js = STORE_SHIM + f"var RBX_PICS={json.dumps(names)};\n" + js.replace(STORE_IMG, '(RBX_PICS[p.split("?")[0]] || "")')
    inline = lambda s: s.replace("</script", "<\\/script")
    out.mkdir(parents=True, exist_ok=True)
    for f in site.glob("*.html"):
        t = read(f.name).replace('<link rel="stylesheet" href="css/site.css">', f"<style>{css}</style>")
        t = t.replace('<script src="js/products.js"></script>', f"<script>{inline(products)}</script>")
        t = t.replace('<script src="js/site.js"></script>', f"<script>{inline(js)}</script>")
        (out / f.name).write_text(PIC.sub(lambda m: pic(m[1]) or m[0], t))
    return len(miss)


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_CHROME = {"script", "style", "aside", "nav", "button", "select", "textarea", "input", "noscript", "svg", "head"}  # a <template> stays: it holds "Earlier updates"
_BLOCK = {"p", "div", "section", "article", "main", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "pre", "figure",
          "img", "blockquote", "details", "summary", "dl", "dt", "dd", "hr", "header", "footer"}


class _Tree(HTMLParser):
    """Published HTML as nested [tag, attrs, children], text as strings and a <br> as \\x01 (a new line)."""

    def __init__(self):
        super().__init__()
        self.root = ["body", {}, []]
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.stack[-1][2].append("\x01")
            return
        e = [tag, {k: v or "" for k, v in attrs}, []]
        self.stack[-1][2].append(e)
        if tag not in _VOID:
            self.stack.append(e)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and tag != "br":
            self.stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):  # an end tag with no open match is ignored
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1][2].append(data)


def _chrome(e: list) -> bool:  # the page's own controls, as Reference's parse drops them (reference.js CHROME)
    a = e[1]
    return e[0] in _CHROME or a.get("id") in ("popover", "legend") or (e[0] == "header" and "hdr" in a.get("class", "").split())


def _text(n) -> str:
    return n if isinstance(n, str) else "" if _chrome(n) else "".join(_text(c) for c in n[2])


def _kids(e: list) -> list:
    return [c for c in e[2] if isinstance(c, list) and not _chrome(c)]


def _find(e: list, tags: set) -> list:
    out = []
    for c in _kids(e):
        out += ([c] if c[0] in tags else []) + _find(c, tags)
    return out


def _trs(tb: list) -> list:
    return [r for y in _kids(tb) for r in ([y] if y[0] == "tr" else _kids(y) if y[0] in ("thead", "tbody", "tfoot") else []) if r[0] == "tr"]


def _cells(tr: list) -> list:
    return [c for c in _kids(tr) if c[0] in ("td", "th")]


def _clean(s: str) -> str:
    return re.sub(r"[\s\x01]+", " ", s).strip()


def html_blocks(html: str, pic=None, ids: list | None = None, raw: dict | None = None) -> list:
    """A published page's text as the blocks Proto.media.blocks gives Markdown, so every reader draws it the same:
    ['h'|'p'|'li', text], ['pre', text with its line breaks], ['img', address, description, its number from 1] and
    ['tbl', its text, rows, has a header, cells with pictures as ['t', text] and ['img', ...]], as reference.js parse
    reads a plan revision. `pic(src, attrs)` gives a picture's address or '' (then its description says it was not found).
    Whole: no block, row, cell, picture or text is cut, as today's release shows it all.
    `ids` (optional) takes each block's anchor, the published page's own data-anchor-id (or its nearest anchored parent's),
    as 2.32.8 anchors notes, so a note keeps its words when the reader changes; a table's is [its own, one per row].
    `raw` (optional) takes {each anchor in `ids`: the page's own data-anchor-id it came from} (published.py)."""
    t = _Tree()
    t.feed(html)
    t.close()
    body = next(iter(_find(t.root, {"body"})), t.root)
    out, n, seen = [], 0, {}
    cut = lambda s, k=0: s

    def tok(a):  # unique, with no ~ (the key's separator) and never bare digits (an old reader's line number)
        was, a = a, (a or "top").replace("~", "-")
        a = "n" + a if a.isdigit() else a
        seen[a] = seen.get(a, 0) + 1
        t = a if seen[a] == 1 else f"{a}.{seen[a]}"
        if raw is not None:
            raw[t] = was
        return t

    def add(b, a):
        out.append(b)
        if ids is not None:
            ids.append(tok(a))

    def one(e, cap=""):  # ['img', ...] or, with no file, its description
        nonlocal n
        alt = cut(e[1].get("alt") or cap, 300)
        u = pic(e[1].get("src") or "", e[1]) if pic else ""
        if not u:
            return ["t", f"{alt or 'Picture'} (picture not found)"]
        n += 1
        return ["img", u, alt, n]

    def parts(c):  # a cell's parts when it holds a picture; its figure captions are its pictures'
        if not _find(c, {"img"}):
            return None
        ps = []

        def each(x):
            for y in x[2]:
                if isinstance(y, str):
                    if s := _clean(y):
                        ps.append(["t", cut(s)])
                elif _chrome(y) or y[0] == "figcaption":
                    continue
                elif y[0] == "img":
                    ps.append(one(y))
                elif _find(y, {"img"}):
                    each(y)
                elif s := _clean(_text(y)):
                    ps.append(["t", cut(s)])
        each(c)
        return ps

    def walk(e, aid):
        for x in _kids(e):
            tg, a = x[0], x[1].get("data-anchor-id") or aid
            if re.fullmatch(r"h[1-6]", tg):
                if s := _clean(_text(x)):
                    add(["h", cut(s)], a)
            elif tg == "table":
                trs = [r for r in _trs(x) if any(_clean(_text(c)) or _find(c, {"img"}) for c in _cells(r))]
                rows = [_cells(r) for r in trs]
                r = [[cut(_clean(_text(c))) for c in row] for row in rows]
                cp = [[parts(c) for c in row] for row in rows]
                if r:
                    add(["tbl", " ".join(sum(r, [])), r, bool(_find(x, {"th"})), *([cp] if any(p for row in cp for p in row) else [])], a)
                    if ids is not None:  # [the table's (its header row's), then each body row's own; a row with none, by its number]
                        ids[-1] = [ids[-1]] + [tok(y[1]["data-anchor-id"]) if y[1].get("data-anchor-id") else f"{ids[-1]}~r{i}" for i, y in enumerate(trs) if i]
            elif tg == "pre":
                add(["pre", _text(x).replace("\x01", "\n").rstrip("\n")], a)
            elif tg in ("img", "figure"):  # a figure is its pictures, captioned by their description or its caption
                cap = _clean("".join(_text(c) for c in _kids(x) if c[0] == "figcaption"))
                for i in [x] if tg == "img" else _find(x, {"img"}):
                    b = one(i, cap)
                    add(b if b[0] == "img" else ["p", b[1]], a)
            elif tg == "li":
                if s := _clean(_text(["li", {}, [y for y in x[2] if isinstance(y, str) or y[0] not in ("ul", "ol", "table", "pre")]])):
                    add(["li", cut(s)], a)
                for y in _kids(x):
                    if y[0] in ("ul", "ol"):
                        walk(y, a)
            elif any(y[0] in _BLOCK for y in _kids(x)):
                walk(x, a)
            else:
                for i in _find(x, {"img"}):
                    b = one(i)
                    add(b if b[0] == "img" else ["p", b[1]], a)
                for s in _text(x).split("\x01"):
                    if s := _clean(s):
                        add(["h" if tg in ("dt", "summary") else "p", cut(s)], a)
    walk(body, body[1].get("data-anchor-id"))
    return out


class _Lines(HTMLParser):
    """The twentieth check's kept-document reader, kept only to read where its notes were: headings, paragraphs, list
    items, table cells and code as [kind, text], numbered by their order (links.py before 2.32.8's anchors)."""
    KEEP = {"h1": "h", "h2": "h", "h3": "h", "h4": "h", "p": "p", "li": "li", "td": "p", "pre": "pre"}

    def __init__(self):
        super().__init__()
        self.out, self.kind, self.buf, self.skip = [], None, [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.KEEP:
            self._flush()
            self.kind = self.KEEP[tag]

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.KEEP:
            self._flush()

    def handle_data(self, data):
        if self.kind and not self.skip:
            self.buf.append(data)

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if self.kind and t:
            self.out.append([self.kind, t[:900]])
        self.kind, self.buf = None, []


def old_lines(html: str, blocks: list, ids: list) -> dict:
    """{a line number of the twentieth check's reader: the anchor of the same words now (a table's row for a cell)}, so a
    note saved on that reader's numbering lands on the words it was written on. Matched in order, by the same words, then
    the start of them, then words inside; a line with no match is left out (its note stays on the whole document)."""
    p = _Lines()
    p.feed(html)
    p.close()
    sp = lambda s: re.sub(r"\s+", " ", str(s)).strip()
    units = []  # (words, anchor) for every block, and every cell of a table under its row's anchor
    for b, a in zip(blocks, ids):
        if b[0] == "tbl":
            units += [(sp(c), a[ri] if ri and ri < len(a) else a[0]) for ri, row in enumerate(b[2]) for c in row]
        else:
            units.append((sp(b[2] if b[0] == "img" else b[1]), a))
    units = [u for u in units if u[0]]
    tiers = (lambda o, u: o == u, lambda o, u: u.startswith(o), lambda o, u: o.startswith(u) or o in u)
    out, cur = {}, 0
    for i, (_, t) in enumerate(p.out):
        o = sp(t)
        hit = next((j for f in tiers for j in [*range(cur, len(units)), *range(cur)] if f(o, units[j][0])), None)
        if hit is not None:
            out[str(i)], cur = units[hit][1], hit
    return out


def kept_picture(folder: Path | None, rel: str) -> Path | None:
    """A kept document's picture file: under its page's assets/ or attachments/, as today's page serves (sync_server), an
    image of at most 10 MB as today's release takes, or None."""
    from ..images import IMAGE_SUFFIXES, MAX_IMAGE_BYTES
    parts = Path(rel).parts
    if not folder or len(parts) < 2 or parts[0] not in ("assets", "attachments") or any(p.startswith(".") or p == ".." for p in parts):
        return None
    p = folder / rel
    try:
        ok = p.resolve().is_relative_to(folder.resolve()) and p.suffix.lower() in IMAGE_SUFFIXES and p.is_file() and p.stat().st_size <= MAX_IMAGE_BYTES
    except OSError:
        return None
    return p if ok else None


def _kept_src(doc: str, folder: Path):
    """A kept document's picture addresses: its page's own assets, served at proto/kept/<doc>/ (proto_data.serve), with the
    published width and height (#wh=, Proto.media.sized) so its space is kept while it loads; a web or data address as written."""
    import urllib.parse

    def pic(src: str, a: dict) -> str:
        if src.startswith("data:image/") or re.match(r"^https?://", src):
            return src
        rel = urllib.parse.unquote(re.sub(r"^(?:/annotate/reviews/[^/]+/|(?:\.\./)+|\./|/)", "", src.split("#")[0].split("?")[0]))
        f = kept_picture(folder, rel)
        if not f:
            return ""
        url, w, h = f"proto/kept/{doc}/{urllib.parse.quote(rel)}", a.get("width", ""), a.get("height", "")
        return f"{url}#wh={w}x{h}" if w.isdigit() and h.isdigit() and int(w) and int(h) else sized(url, f)
    return pic


def _md_tables(f: Path, keep) -> list:
    """Markdown tables under their headings, as [heading, header, rows]; keep(header) picks which (round 9 build.py)."""
    out, sec, cur = [], f.stem, None
    for line in f.read_text(errors="ignore").splitlines():
        if line.startswith("#"):
            sec, cur = plain(line.lstrip("# "), 90), None
        elif re.fullmatch(r"\|[|\s:-]+", line.strip()):
            continue
        elif line.startswith("|"):
            if cur is False:
                continue  # a table not kept: its rows are never cleaned (Rebex has hundreds; r12 fix10 slowread)
            cells = [plain(re.sub(r"\*\*|`", "", c.strip()), 220) for c in line.strip().strip("|").split("|")]
            if cur is None:
                cur = [sec, cells, []] if keep(cells) else False
                if cur:
                    out.append(cur)
            elif cur:
                cur[2].append(cells)
        else:
            cur = None
    return out


_isopt = lambda h: h and h[0].lower().split(" ")[0] in ("option", "options", "choice", "approach", "path")
_opt_cache: dict = {}  # (file, mtime) -> its compared-option tables: Rebex has 600+ source files, each read once (r12 fix10 slowread)


def _opt_tables(f: Path) -> list:
    key = (str(f), f.stat().st_mtime_ns)
    if key not in _opt_cache:
        _opt_cache[key] = _md_tables(f, _isopt)
    return [list(t) for t in _opt_cache[key]]  # copied() renames each table: the cached ones stay as read


ANSWERS_SHOWN = 200  # the newest answers; the page record holds thousands


def sources(page_dir: Path) -> list:
    """The registered pages project.json's tabs name (project.linked), each a Reference item read from its published page."""
    out = []
    for tid, label, folder in project.linked(page_dir)[0]:
        f = folder / "current.html"
        if f.is_file():
            out.append({"id": tid, "t": label, "kind": "plan", "st": "ref", "from": f"{folder.name}/current.html",
                        "d": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "blocks": html_blocks(f.read_text(errors="ignore"), _kept_src(tid, folder))})
    return out


def copied(page_dir: Path, meta: dict) -> list:
    """The project's own Reference material, read only, from its page and its project folder (<project>/reviews/<page>):
    the Copy library, designs (action images, preview store), its answers, compared options, sheets and findings."""
    import csv
    src = Path(meta.get("proto_source") or page_dir)
    root = src.parents[1] if len(src.parents) > 1 else None
    out = []
    lib = copy_library(page_dir)
    if lib:
        out.append(lib)
    act = page_dir / "active-action-image-review.md"
    if act.is_file():
        bl, n = [], 0
        for line in act.read_text(errors="ignore").splitlines():
            n += line.startswith("### ")  # one product each
            if m := re.match(r"!\[([^\]]*)\]\(((?:assets|attachments)/[^)\s]+)\)", line.strip()):
                bl.append(["img", sized(m.group(2), page_dir / m.group(2)), m.group(1)])  # served from the copy's own assets
            elif line.startswith("#"):
                bl.append(["h", plain(line.lstrip("# "), 200)])
            elif line.strip() and not line.startswith(("```", "---", "title:", "see:", "- ", "#")) and not re.match(r"#\d+ ", line):
                bl.append(["p", plain(re.sub(r"\*\*", "", line), 600)])
        out.append({"id": "action-images", "t": "Action images", "kind": "design", "st": "ref", "from": "active-action-image-review.md",
                    "d": datetime.fromtimestamp(act.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "m": f"{n} products in review · actual, before and after · from Rebex's page", "blocks": bl})
    staged = page_dir / STORE / "index.html"
    if staged.is_file():  # the working store copy.sh staged (stage_store): pages, scripts and this Mac's pictures
        out.append({"id": "preview-store", "t": "Preview store", "kind": "design", "st": "ref", "from": "prototype/site", "wide": True,
                    "d": datetime.fromtimestamp(staged.stat().st_mtime).strftime("%Y-%m-%d %H:%M"), "src": f"{STORE}/index.html",
                    "note": "Rebex's prototype store, working: browse lines, open a product, add to the demo cart. "
                            "Pictures are this Mac's downloaded copies; fonts and outside links are dropped."})
    rounds = page_dir / "rounds.ndjson"
    if rounds.is_file():
        ra = []
        for line in rounds.read_text(errors="ignore").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            for a in r.get("answers") or []:
                ra.append([(a.get("ts") or r.get("ts") or "")[:10] + " · version " + str(r.get("version") or "").lstrip("v"),
                           plain(a.get("prompt") or "General feedback", 160), plain((a.get("text") or a.get("verdict") or "").split("\n")[0], 200)])
        ra.reverse()
        if ra:
            out.append({"id": "cutover-decisions", "t": "Your answers", "kind": "data", "st": "ref", "from": "rounds.ndjson",
                        "d": datetime.fromtimestamp(rounds.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "m": f"{len(ra):,} answers · from this page's record" + (f" · the newest {ANSWERS_SHOWN} shown" if len(ra) > ANSWERS_SHOWN else ""),
                        "parts": [["Your answers, newest first", ["When", "Question", "Your answer"], ra[:ANSWERS_SHOWN]]]})
    if root:
        ct, seen = [], set()
        for f in sorted(root.glob("reviews/*/source/v*.md"), key=lambda p: -p.stat().st_mtime):
            for t in _opt_tables(f):
                k = json.dumps([t[1], t[2]])
                if t[2] and k not in seen:
                    seen.add(k)
                    t[0] = f"{t[0]} · {f.parent.parent.name}, version {f.stem[1:]}"
                    ct.append(t)
        if ct:
            out.append({"id": "compared-options", "t": "Compared options", "kind": "data", "st": "ref", "from": "reviews/*/source",
                        "d": datetime.fromtimestamp(max(p.stat().st_mtime for p in root.glob("reviews/*/source/v*.md"))).strftime("%Y-%m-%d %H:%M"),
                        "m": f"{len(ct)} compared tables · from this project's pages", "parts": ct})
    cat = root / "catalog" / "catalog.csv" if root else None
    if cat and cat.is_file():
        rows = list(csv.DictReader(cat.open(errors="ignore")))
        out.append({"id": "product-catalog", "t": "Product catalog", "kind": "data", "st": "ref", "from": "catalog/catalog.csv",
                    "d": datetime.fromtimestamp(cat.stat().st_mtime).strftime("%Y-%m-%d %H:%M"), "m": f"{len(rows)} products · Rebex's catalog sheet",
                    "parts": [["Products", ["Product", "Steel", "Price", "Pictures", "Description"],
                               [[plain(c.get("title") or "", 80), c.get("product_type") or "—", f"${c['price']}" if c.get("price") else "—",
                                 c.get("image_count") or "0", plain(c.get("description_text") or "", 160) or "—"] for c in rows]]]})
    return out + finding_sets(page_dir)


def _finding_status(c: dict) -> str:
    """findings.js statusOf: Needs you, Ready to send, Waiting on agent (agreed, not done yet) or Done."""
    d = c.get("decision") or {}
    if c.get("round_pending") or d.get("round_pending"):
        return "ready"
    if c.get("fixed"):
        return "done"
    if not d.get("verdict"):
        return "waiting" if c.get("reopened") or c.get("response_text") else "needs"
    choice = d.get("option_id") or d.get("option") or (d.get("text") if d.get("verdict") == "select" else None)
    opts = [o for o in (c.get("decision_request") or {}).get("options") or [] if isinstance(o, dict)]
    o = next((o for o in opts if o.get("id") == choice), None) or next((o for o in opts if o.get("label") == choice), None)
    choice = o["id"] if o else choice
    return "done" if choice in ("keep", "no") or d.get("verdict") == "reject" else "waiting"


def _finding_answer(c: dict) -> str:
    d = c.get("decision") or {}
    if d.get("verdict"):
        return plain(d.get("text") or d.get("verdict") or "", 120)
    if c.get("response_text"):
        opts = {o.get("id"): o.get("label") for o in (c.get("decision_request") or {}).get("options") or [] if isinstance(o, dict)}
        return plain(opts.get("yes") or opts.get("fix") or "Agreed", 120)
    return ""


def finding_sets(page_dir: Path) -> list:
    """The page's own findings groups (categories.json sets, their findings from the comments), as the live Findings view
    reads them: each finding's number, title, the answer given and its state."""
    from ..categories import _comments, comment_category, load_categories
    try:
        sets = load_categories(page_dir)["findings_sets"]
        anchors = _comments(page_dir).get("anchors") or {}
    except (OSError, ValueError):
        return []
    found = [c for items in anchors.values() for c in items if comment_category(c) == "findings" and c.get("status") != "deleted"]
    out = []
    for s in sets:
        fs = sorted((c for c in found if (c.get("finding") or {}).get("set") == s["id"]), key=lambda c: c.get("number") or 0)
        if not fs:
            continue
        items = [{"n": c.get("number") or i + 1, "t": plain((c.get("finding") or {}).get("title") or c.get("text") or "", 300),
                  "why": plain(((c.get("decision_request") or {}).get("context") or ""), 600), "a": _finding_answer(c), "st": _finding_status(c),
                  "note": plain(c.get("response_text") or "", 400), "id": c.get("id"),
                  "fix": bool(c.get("fixed") and not c.get("round_pending"))} for i, c in enumerate(fs)]  # fix: Reopen (main's findings route) takes it
        when = (s.get("created_at") or min((c.get("created_at") or "") for c in fs))[:16].replace("T", " ")
        out.append({"id": "set:" + s["id"], "t": s["label"], "kind": "data", "st": "ref", "from": "Findings", "d": when,
                    "m": f"{pl_(len(items), 'finding')} · " + " · ".join(f"{sum(1 for x in items if x['st'] == k)} {w}" for k, w in
                                                                    (("needs", "need you"), ("waiting", "waiting on the agent"), ("done", "done")) if any(x["st"] == k for x in items)),
                    "fset": {"intro": plain(s.get("intro") or "", 600), "items": items}})
    return out


def pl_(n: int, w: str) -> str:
    return f"{n} {w}" + ("" if n == 1 else "s")


_built: dict = {}  # (page dir, reader) -> (its own files' stamps, when built, the build): 0.25-0.6 s a build, on every open (r12 fix12 perf)
_again = threading.Lock()


def matters(anchor: str, c: dict) -> bool:
    """A note Reference reads: a reviewer's, one at a Reference line (notes), a plan's or finding's card (waiting_plans,
    finding_sets), or a removal (published.merge)."""
    from ..categories import comment_category
    return (not str(c.get("author") or "").startswith("agent") or anchor.startswith(NOTE_ANCHORS)
            or comment_category(c) in ("plans", "findings") or c.get("status") == "deleted")


def _own(page_dir: Path) -> tuple:
    from .history import _stamp, notes_stamp
    from .published import signature
    return tuple(_stamp(page_dir / n) for n in ("current.meta.json", "project.json", "copy.json")) + (
        notes_stamp(page_dir, "reference", matters),) + tuple(
        (m.parent.name, _stamp(m)) for m in sorted((page_dir / "plans").glob("*/meta.json"))) + signature(page_dir)


def _cached(page_dir: Path) -> tuple:
    """_build, again at once when this page's own files change (a note, a plan revision); the project's files, workflows and
    audits it also reads are read again behind the answer once it is a minute old, as Pages & links does."""
    from .published import behind, reader
    page_dir, now = Path(page_dir), time.time()
    key = (str(page_dir), reader())  # one build per reader: whose release notes are his own is in it (r12 fix29)
    stamps, hit = _own(page_dir), _built.get(key)
    if not hit or hit[0] != stamps:
        hit = _built[key] = (stamps, now, _build(page_dir))
    elif now - hit[1] > 60 and _again.acquire(blocking=False):
        def again():
            try:
                _built[key] = (stamps, time.time(), _build(page_dir))
            finally:
                _again.release()
        behind(again)
    return hit


def build(page_dir: Path) -> dict:
    return _cached(page_dir)[2]


def stamp(page_dir: Path) -> tuple:
    """Which build the next answer is: the same one goes out as the same bytes (proto_data.prepared)."""
    hit = _cached(page_dir)
    return hit[0], hit[1]


def _build(page_dir: Path) -> dict:
    page_dir = Path(page_dir)
    plans = list_plans(page_dir)
    topics = file_plans(page_dir, plans)
    out, ids = [], set()
    bd = bead_links.board(page_dir)
    rx = bead_links.pattern(bd["prefix"]) if bd else None  # no board: no ids, no titles
    store = whole_store(page_dir)
    waiting = waiting_plans(store)
    for p in plans:
        if p.get("section") == "hidden" or is_archive_plan(p):
            continue
        hist = [h for h in p.get("history") or [] if h.get("version")]
        if not hist:
            continue
        title = p.get("title") or p["id"]
        for h in hist[-2:]:  # the bead ids the two newest revisions name
            f = page_dir / "plans" / p["id"] / "versions" / f"{h['version']}.html"
            if f.is_file() and rx:
                ids.update(rx.findall(f.read_text(errors="ignore")))
        out.append({"id": p["id"], "t": title, "topic": p.get("topic") or "Unsorted", "st": state_of(p, waiting),
                    "kind": "check" if re.search(r"checklist", title, re.I) else "plan", "current": p.get("current") or hist[-1]["version"],
                    "revs": [[h["version"], (h.get("ts") or "")[:16], plain(h.get("label") or "", 120)] for h in hist]})
    cl = checklist(page_dir, rx)
    if cl:
        ids.update(r[4] for r in cl["items"] if r[4])
    beads = board(project.board(page_dir)) if rx else {}
    try:
        meta = json.loads((page_dir / "current.meta.json").read_text())
    except (OSError, ValueError):
        meta = {}
    return {"plans": out, "topics": topics, "checklist": cl, "flows": flows(page_dir),
            "extras": sources(page_dir) + copied(page_dir, meta) + findings(meta, page_dir),
            "beads": {i: beads[i] for i in sorted(ids) if i in beads}, "notes": notes(page_dir, store)}


NOTE_ANCHORS = ("ref:", "doc:", "chk:", "copy:")  # copy:<block>: a Copy library line, classic's Library anchor


def whole_store(page_dir: Path) -> dict:
    """The whole store (closed notes may have gone cold; read only, so the worker's one cached parse of it, as History's)."""
    from ..cold import merged
    from .links import _json
    return merged(page_dir, _json(Path(page_dir) / "comments.json"))


def notes(page_dir: Path, store: dict | None = None) -> list:
    """The notes written in Reference (anchors ref:, doc:, chk:, copy:), oldest first, so each shows at its line."""
    from .published import KEY, merge
    # with the published pages' own notes, 2.32.8's included
    out, store = [], merge(page_dir, whole_store(page_dir) if store is None else store)
    cur = (store.get(KEY) or {}).get("cur") or {}  # each release note's publication's current version
    pub = (store.get(KEY) or {}).get("pub") or {}  # read-only overlay (P1): commented on its own page, never here
    # Close (today's archive) moves a note into "archived": it stays at its line, closed, with Re-open (r12 fix17)
    for anchor, items in [kv for part in ("anchors", "archived") for kv in (store.get(part) or {}).items()]:
        if not anchor.startswith(NOTE_ANCHORS):
            continue
        for c in items:
            if c.get("status") in ("deleted",):
                continue
            out.append({"id": c.get("id"), "a": anchor, "l": (c.get("anchor_label") or ""), "text": (c.get("text") or ""), "who": c.get("author_name") or "You",
                        "at": (c.get("created_at") or "")[:16], "v": c.get("version"), "st": c.get("status"),
                        # Close, Re-open and View resolution, as on Questions' notes (r12 fix17)
                        "closed": c.get("status") == "archived", "rv": c.get("resolved_in_version"), "ra": c.get("resolution_anchor_id"),
                        "target": c.get("target"),  # selected words ({quote}) or a spot on a picture ({tag: img, offset})
                        # a Send flags every open note (sync_server rounds/submit), so an unsent one stays in the next Send after a reload
                        "sent": was_sent(c) or not _mine(c.get("author")), **note_thread(c),
                        # saved on an earlier version of its publication: today's menu hides Re-pin (shell.js cardMenuItems)
                        **({"ro": True} if c.get("id") in pub else {}),
                        **({"old": True} if c.get("id") in cur and c.get("version") and c.get("version") != cur[c.get("id")] else {})})
    return sorted(out, key=lambda n: n["at"])


if __name__ == "__main__":  # copy.sh: python3 -m agent_annotate.proto_data.reference <copy dir>  (stages Rebex's preview store)
    import sys
    print(f"preview store staged; {stage_store(Path(sys.argv[1]))} pictures not on this Mac")
