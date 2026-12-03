"""Pages & links tab data: this project's pages, archived snapshots, repos and folders, and the People list.

Read-only. Each page shows only its own project's material: its project folder (<project>/reviews/<page>; a copy's is
its source page's, meta proto_source), the pages and links its own project.json names, and its project's other pages
from the live page registry (read only). Emails are always masked.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from . import project
from .history import _comments, _plain, _stamp
from .reference import (
    _kept_src,
    copy_library,
    documents,
    html_blocks,
    kept_picture,  # noqa: F401  re-exported: proto_data.serve and the tests read it here
    notes,
    old_lines,
    sized,  # noqa: F401  re-exported, as kept_picture
)


def meeting(folder: Path, doc: str = "", title: str = "") -> dict | None:
    """A kept page's published versions as revisions, oldest first, read only; None when its folder has none."""
    doc = doc or folder.name
    revs, html, ids = [], "", []
    for h in _json(folder / "current.meta.json").get("history") or []:
        v = str((h or {}).get("version") or "") if isinstance(h, dict) else ""
        try:
            t, i = (folder / "versions" / f"{v}.html").read_text(errors="ignore"), []
            b = html_blocks(t, _kept_src(doc, folder), i)
        except OSError:
            continue
        # whole versions, so the added and removed counts are true; each with its anchors, so a note whose words left the
        # newest revision shows on the newest one that has them, as 2.32.8 opens it (published.Home.older)
        revs.append({"v": v, "ts": str(h.get("ts") or "")[:10], "blocks": b, "ids": i})
        html, ids = t, i
    if not revs:
        return None
    # notes go on the newest revision, so its anchors are the document's; one whose anchor it lacks, on its own revision
    # shortcut: an old line number is read against the newest revision, so a note saved before a later revision lands by its words there
    when = datetime.fromisoformat(revs[-1]["ts"]).strftime("%-d %b") if revs[-1]["ts"] else ""
    return {"id": doc, "t": _plain(title or _json(folder / "current.meta.json").get("name") or doc, 90),
            "sub": " · ".join(x for x in (when and f"published {when}", f"{len(revs)} revisions") if x),
            "revs": revs, "blocks": revs[-1]["blocks"], "ids": ids, "was": old_lines(html, revs[-1]["blocks"], ids)}


def _kept_dir(doc: str, page_dir: Path) -> Path | None:
    """The page folder whose assets/ a kept document's or a Reference source's pictures come from (project.linked)."""
    refs, kept_docs = project.linked(page_dir)
    return next((f for i, _, f in refs + kept_docs if i == doc), None)


def _url_of(folder: Path) -> str:
    """A page folder's own address from the page registry (read only), where its notes are written; '' when it has none."""
    from ..cli import _registry_entries
    url = next((str(r.get("public_url") or r.get("url") or "") for _, _, r in _registry_entries()
                if Path(str(r.get("slug_dir") or "")) == folder), "")
    return url.split("#")[0].split("?")[0]  # never another page's review key: its readers sign in there (as frame._urls)


def kept(page_dir: Path) -> list[dict]:
    """The registered pages project.json's links point at (project.linked), each with its revisions; one with no published
    version is left out. Each document's notes are read-only here (P1): "url" is its own page, where they are written."""
    out = []
    for doc, title, folder in project.linked(page_dir)[1]:
        if (m := meeting(folder, doc, title)) and folder != _scope(_json(page_dir / "current.meta.json"), page_dir)[1]:
            out.append({**m, "url": _url_of(folder)})
    return out + load_tests(page_dir)


_STATS = (("median", "med"), ("p90", "p(90)"), ("p95", "p(95)"))


def load_tests(page_dir: Path) -> list[dict]:
    """Each k6 summary project.json's documents names (load_tests), as a chart of its request times: median, p90 and p95 for
    each tagged kind, the limit its p95 threshold sets, and the p95 line of the report.md beside it. One unread is left out."""
    root, _, tests = project.documents(page_dir)
    out = []
    for i, rel in enumerate(tests):
        f = root / rel
        try:
            km = json.loads(f.read_bytes())["metrics"]
            tagged = sorted(k for k in km if k.startswith("http_req_duration{kind:"))
            keys = [(k, k[len("http_req_duration{kind:"):-1] + " ") for k in tagged] or [("http_req_duration", "")]
            pts = [[f"{w}{s}", round(km[k][p])] for k, w in keys for s, p in _STATS if p in km.get(k, {})]
            gate = next((round(float(m[1])) for k, _ in keys for t in km[k].get("thresholds") or {}
                         if (m := re.fullmatch(r"p\(95\)\s*<\s*([\d.]+)", t))), None)
            said = [_plain(re.sub(r"\*\*", "", ln.strip().lstrip("- ")), 900) for ln in (f.parent / "report.md").read_text(errors="ignore").splitlines()
                    if "p95" in ln][:1] if (f.parent / "report.md").is_file() else []
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if not pts:
            continue
        vus = (km.get("vus_max") or {}).get("max")
        out.append({"id": "load-test" + (f"-{i + 1}" if i else ""), "t": "Load-test graph",
                    "sub": " · ".join(x for x in (f"k6, {vus} virtual users" if vus else "k6", f.parent.name) if x),
                    "chart": {"t": "Request time, in milliseconds", "pts": pts, "gate": gate, "axis": "k6 summary; it keeps the median, p90 and p95"},
                    "blocks": [["p", s] for s in said]})
    return out


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _home(p: Path) -> str:
    return "~/" + str(p.relative_to(Path.home())) if p.is_relative_to(Path.home()) else str(p)


def _scope(meta: dict, page_dir: Path) -> tuple[Path | None, Path | None]:
    """(project folder, live page folder): the page's own, or a copy's source page's (meta proto_source). A copy with no
    recorded source gets no folder at all."""
    if meta.get("proto_copy_of") and not meta.get("proto_source"):
        return None, None
    src = Path(str(meta.get("proto_source") or page_dir))
    return (src.parents[1] if len(src.parents) > 1 else None), src


def _why(name: str, folder: Path, source: Path | None) -> str:
    """Why a page is its own page, so he can choose between them (mock: 'its own page because it is long')."""
    if folder == source:
        return "the live review page this copy was taken from; answers there reach the agents"
    if re.search(r"meeting", name, re.I):
        return "its own page: one meeting's notes, kept apart from the review rounds"
    if re.search(r"roadmap", name, re.I):
        return "its own page because it is long"
    return "its own page, so its rounds stay apart from this one's"


def _page(folder: Path, name: str, url: str, why: str) -> dict:
    hist = _json(folder / "current.meta.json").get("history") or []
    return {"name": name, "url": url, "why": why, "versions": len(hist), "last": str((hist[-1] if hist else {}).get("ts") or "")[:10]}


def _earlier(root: Path | None, modules: list | None) -> list[dict]:
    """Pages this one replaced, as its own "Earlier pages" links name them ("reviews/<slug> → <tab>"): archived, read-only."""
    out = []
    for m in modules or [] if root else []:
        if not (isinstance(m, dict) and m.get("kind") == "links" and re.match(r"earlier pages", str(m.get("title") or ""), re.I)):
            continue
        for it in m.get("items") or []:
            hit = re.search(r"/reviews/([\w.-]+)/", str((it or {}).get("url") or "")) if isinstance(it, dict) else None
            if hit and str(it["url"]).startswith("https://"):
                tab = str(it.get("label") or "").partition("→")[2].strip()
                p = _page(root / "reviews" / hit.group(1), hit.group(1).replace("-", " ").capitalize(), it["url"],
                          f"read-only: its work moved into this page's {tab or 'tabs'}")
                out.append({"id": hit.group(1), "t": p["name"], "url": p["url"], "why": p["why"], "when": p["last"]})
    return out


def _pages(root: Path | None, source: Path | None, page_dir: Path, kept_dirs=()) -> list[dict]:
    """The project's registered pages in use (under its folder), less the ones kept as documents; its Copy library too."""
    if root is None:
        return []
    # the Copy library (App text) is one of its pages, as in the mock: the row opens it in Reference
    cl = copy_library(page_dir)
    lib = [{"name": "Copy library", "ref": cl["id"], "why": f"the app's text, in Reference · {cl['m'].split(' · ')[0]}", "last": cl["d"][:10]}] if cl else []
    pages = {}
    for p in project.pages():
        if p["url"] and p["dir"].is_relative_to(root) and p["slug"] not in pages and p["dir"] not in (*kept_dirs, page_dir):
            name = _plain(_json(p["dir"] / "current.meta.json").get("name") or p["slug"], 80)
            pages[p["slug"]] = _page(p["dir"], name, p["url"], _why(name, p["dir"], source))
    return list(pages.values()) + lib


_built: dict = {}  # (page dir, reader) -> [its own files' stamps, when built, the build]: 0.7-5.5 s a build, and every reload asked (r12 fix10 slowread)
_again = threading.Lock()


def _stamps(page_dir: Path) -> tuple:
    from .published import (
        signature,  # the kept documents' own stores, so a note 2.32.8 saves there shows at once
    )
    return tuple(_stamp(page_dir / n) for n in ("current.meta.json", "comments.json", "project.json")) + tuple(
        _stamp(m) + (m.parent.name,) for m in sorted((page_dir / "plans").glob("archive-*/meta.json")) if _stamp(m)) + signature(page_dir)


def build(page_dir: Path) -> dict:
    """_build, again at once when this page's own files change; the other pages, registry and kept documents it reads
    are read again behind the answer once it is a minute old (up to a minute behind)."""
    from .published import behind, reader
    page_dir, now = Path(page_dir), time.time()
    key = (str(page_dir), reader())  # one build per reader: whose release notes are his own is in it (r12 fix29)
    stamps, hit = _stamps(page_dir), _built.get(key)
    if not hit or hit[0] != stamps:
        hit = _built[key] = [stamps, now, _build(page_dir)]
    elif now - hit[1] > 60 and _again.acquire(blocking=False):
        def again():
            try:
                _built[key] = [stamps, time.time(), _build(page_dir)]
            finally:
                _again.release()
        behind(again)
    return hit[2]


def size_of(x) -> str:
    """A long page's size line, as classic's archivePagesHtml: "3 sections · 4 screenshots"; '' when not recorded."""
    n, shots = (x or {}).get("sections"), (x or {}).get("screenshots")
    if not isinstance(n, int):
        return ""
    return f"{n} section{'' if n == 1 else 's'}" + (f" · {shots} screenshot{'' if shots == 1 else 's'}" if shots else "")


def _build(page_dir: Path) -> dict:
    meta = _json(page_dir / "current.meta.json")
    archived = []
    for m in sorted((page_dir / "plans").glob("archive-*/meta.json"), reverse=True):
        pm = _json(m)
        hist = [h for h in pm.get("history") or [] if isinstance(h, dict) and h.get("version")]
        if hist and (m.parent / "versions" / f"{hist[-1]['version']}.html").exists():
            archived.append({"id": m.parent.name, "v": hist[-1]["version"], "t": _plain(pm.get("title") or m.parent.name, 90),
                             "when": str(hist[-1].get("ts") or "")[:10], "size": size_of(pm.get("archive"))})

    people = {}
    for c in _comments(page_dir):
        author = str(c.get("author") or "")
        if author.startswith("agent") or not c.get("author_name"):
            continue
        name = _plain(c["author_name"], 60)
        p = people.setdefault(name, {"name": name, "email": author, "role": "owner", "seen": ""})
        p["seen"] = max(p["seen"], str(c.get("created_at") or "")[:10])

    proj = _json(page_dir / "project.json")
    root, source = _scope(meta, page_dir)
    archived += _earlier(root, proj.get("modules"))
    archived.sort(key=lambda a: a["when"], reverse=True)
    board = proj.get("board") or {}
    # the project's own git checkouts (one level down) and the live page's record; none when its folder is unknown
    repos = sorted(d for d in root.iterdir() if (d / ".git").exists()) if root and root.is_dir() else []
    folders = [{"name": f"{root.name}/{d.name}", "what": "the project's code", "path": _home(d)} for d in repos]
    folders += [{"name": f"reviews/{source.name}", "what": "the live page's record", "path": _home(source)}] if source and source.is_dir() else []
    if meta.get("proto_copy_of") and folders:
        folders.append({"name": "annotate-proto/reviews/" + page_dir.name, "what": "this prototype copy", "path": _home(page_dir)})
    links = [{"name": board.get("label") or "Beads", "what": "the project's task board", "url": board["url"]}] if board.get("url") else []
    # the page's own named links, with their descriptions, as its Documents sidebar shows them
    seen = set()
    for m in proj.get("modules") or []:
        if not (isinstance(m, dict) and m.get("kind") == "links") or re.match(r"earlier pages", str(m.get("title") or ""), re.I):
            continue
        for it in m.get("items") or []:
            url = str((it or {}).get("url") or "") if isinstance(it, dict) else ""
            if url.startswith("https://") and url not in seen:
                seen.add(url)
                links.append({"name": _plain(it.get("label") or url, 90), "what": _plain(it.get("description") or "", 400), "url": url, "ic": "ext"})
    hist = meta.get("history") or []
    kd = kept(page_dir)
    was = {d["id"]: d.pop("was") for d in kd if "was" in d}
    return {"name": _plain(meta.get("name") or "This page", 80), "current": meta.get("current") or "",
            "current_t": str((hist[-1] if hist else {}).get("ts") or "")[:16].replace("T", " "),
            "versions": len(hist), "size": size_of(next((h for h in hist if h.get("version") == meta.get("current")), None)), "pages": _pages(root, source, page_dir, {f for _, _, f in project.linked(page_dir)[1]}),
            "archived": archived, "folders": folders, "links": links, "people": list(people.values()),
            # kept documents: the pages project.json links to and its load tests; the folder index: its documents folder
            "kept": kd, "docs": documents(page_dir, text=False), "notes": _kept_notes(page_dir, was)}


def moved(a, was: dict):
    """A kept document's anchor by the twentieth check's line number (doc:kept-<id>~p~<n>) as its words' anchor now
    (doc:kept-<id>~p~<anchor>); one whose words are gone, the whole document's; any other anchor as it is."""
    m = re.fullmatch(r"(doc:kept-([^~]+))~p~(\d+)", str(a or ""))
    if not m or m.group(2) not in was:
        return a
    to = was[m.group(2)].get(m.group(3))
    return f"{m.group(1)}~p~{to}" if to else m.group(1)


def _kept_notes(page_dir: Path, was: dict | None = None) -> list:
    """Notes on the kept documents and their chart bars; an unreadable comment store shows none rather than breaking the tab.
    A note saved on an old line number shows on the same words now; its store record keeps its anchor until it is moved."""
    try:
        out = [n for n in notes(page_dir) if str(n["a"]).startswith("doc:")]
    except (OSError, ValueError):
        return []
    for n in out:
        n["a"], n["ra"] = moved(n["a"], was or {}), moved(n.get("ra"), was or {})
    return out
