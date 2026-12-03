"""Which project a page, a folder or an Orca worker belongs to, read only from main's own records:
the page registry (cli._registry_entries), each page's project.json (title, board) and projects.toml, and
workspace.candidates, which maps any folder (an Orca worker's worktree too) to its project page.
No project, folder or Mac is named here; a page whose records name nothing gets nothing.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

TTL = 60  # seconds: the registry is read at most once a minute
_reg: dict = {}


def _json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_bytes())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def key(project: str, slug: str) -> str:
    """A registered page's key, safe in a link's #fragment."""
    return re.sub(r"[^a-z0-9]+", "-", f"{project}-{slug}".lower()).strip("-")


def name(d: Path, slug: str = "") -> str:
    """A page's name: its project.json title, else its meta name, else its folder."""
    return str(_json(Path(d) / "project.json").get("title") or _json(Path(d) / "current.meta.json").get("name") or slug or Path(d).name)


def entries() -> list:
    """Every registered (project, slug, record) still in use: archived and consolidated pages are left out."""
    hit = _reg.get("e")
    if not hit or time.time() - hit[0] >= TTL:
        from ..cli import _registry_entries
        from ..consolidate import inactive
        hit = _reg["e"] = (time.time(), [e for e in _registry_entries() if e[2].get("slug_dir") and not inactive(e[2])])
        _reg.pop("own", None)
    return hit[1]


def pages() -> list[dict]:
    """Every registered page in use: {key, dir, url, slug, project}."""
    return [{"key": key(p, s), "dir": Path(r["slug_dir"]), "slug": s, "project": p,
             "url": str(r.get("public_url") or r.get("url") or "").split("#")[0].split("?")[0]} for p, s, r in entries()]


def _same(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, TypeError):
        return False


def entry(page_dir: Path) -> tuple | None:
    """The page's registration; a prototype copy stands for the page it was copied from (meta proto_source)."""
    src = _json(Path(page_dir) / "current.meta.json").get("proto_source") or page_dir
    return next((e for e in entries() if _same(e[2]["slug_dir"], src)), None)


def code(page_dir: Path) -> str:
    """The key Running's workers and Home's rows carry for this page; an unregistered page keys on its own folder."""
    e = entry(page_dir)
    return key(e[0], e[1]) if e else key("page", Path(page_dir).name)


def owner(path: str | None) -> str:
    """The key of the page whose workspace holds this folder (main's `annotate workspace` rule), else "other"."""
    if not path:
        return "other"
    own = _reg.setdefault("own", {})
    if path not in own:
        from ..workspace import candidates, selected_page
        try:
            hit = selected_page(candidates(Path(path), entries=entries()))
        except (OSError, ValueError):
            hit = None
        own[path] = key(hit[0], hit[1]) if hit else "other"
    return own[path]


def board(page_dir: Path) -> Path | None:
    """The page's board folder, found as main finds it (project.json board: its dir, else the board app's listed path);
    asked at most once a minute, since the board app's list is an HTTP read."""
    hit = _reg.setdefault("board", {}).get(str(page_dir))
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    b, where = _json(Path(page_dir) / "project.json").get("board"), None
    if isinstance(b, dict) and b.get("project"):
        from ..board import _where
        try:
            where = _where(b)[1]
        except (OSError, ValueError):
            pass
    _reg["board"][str(page_dir)] = (time.time(), Path(where) if where else None)
    return _reg["board"][str(page_dir)][1]


def config(page_dir: Path) -> dict:
    """The page's projects.toml table (its registered project's), as the CLI reads it, with the page's own sub-table
    ([<project>.<slug>]) over it, since one project name can hold several projects' pages; {} when it has none."""
    e = entry(page_dir)
    if not e:
        return {}
    from ..cli import _load_projects_toml
    try:
        t = _load_projects_toml().get(e[0])
    except (OSError, ValueError):
        return {}
    if not isinstance(t, dict):
        return {}
    return {**t, **t[e[1]]} if isinstance(t.get(e[1]), dict) else t


def documents(page_dir: Path) -> tuple[Path | None, list, list]:
    """(the project's document folder, the subfolders its index lists, its k6 load-test summaries) from project.json's
    documents; (None, [], []) when it names none."""
    d = _json(Path(page_dir) / "project.json").get("documents")
    if not (isinstance(d, dict) and isinstance(d.get("dir"), str) and Path(d["dir"]).is_absolute()):
        return None, [], []
    ok = lambda xs: [x for x in xs if isinstance(x, str) and x and not x.startswith(".") and ".." not in Path(x).parts] if isinstance(xs, list) else []
    return Path(d["dir"]), [f for f in ok(d.get("folders")) if "/" not in f], ok(d.get("load_tests"))


def _bare(url) -> str:
    return str(url or "").split("#")[0].split("?")[0].rstrip("/")


def linked(page_dir: Path) -> tuple[list, list]:
    """(Reference sources, kept documents) as [(id, title, folder)]: the registered pages (archived ones too) that
    project.json's tabs, and its links modules other than "Earlier pages", point at. A link to no registered page is left out."""
    from ..cli import _registry_entries
    where = {_bare(r.get("public_url") or r.get("url")): Path(r["slug_dir"]) for _, _, r in _registry_entries() if r.get("slug_dir")}
    where.pop("", None)
    proj = _json(Path(page_dir) / "project.json")
    refs = [(t["id"], t.get("label") or t["id"], where[_bare(t.get("url"))]) for t in proj.get("tabs") or []
            if isinstance(t, dict) and t.get("id") and _bare(t.get("url")) in where]
    kept = [(where[_bare(i.get("url"))].name, i.get("label") or where[_bare(i.get("url"))].name, where[_bare(i.get("url"))])
            for m in proj.get("modules") or [] if isinstance(m, dict) and m.get("kind") == "links"
            and not re.match(r"earlier pages", str(m.get("title") or ""), re.I)
            for i in m.get("items") or [] if isinstance(i, dict) and _bare(i.get("url")) in where]
    return refs, list({k[0]: k for k in kept}.values())


def _lists(t, path) -> bool:
    w = t.get("windmill") if isinstance(t, dict) else None
    return isinstance(w, list) and any(isinstance(p, str) and p and str(path or "").startswith(p) for p in w)


def job_owner(path: str) -> str:
    """The key of the page whose projects.toml table lists this Windmill job's folder (windmill = ["f/ops/"]), else "other":
    a page's own sub-table ([<project>.<slug>]) first; a project table with several pages gives it to the one in use
    (main's workspace.selected_page)."""
    from ..cli import _load_projects_toml
    from ..workspace import selected_page
    tables = {n: t for n, t in _load_projects_toml().items() if isinstance(t, dict)}
    for e in entries():
        if _lists((tables.get(e[0]) or {}).get(e[1]), path):
            return key(e[0], e[1])
    for name, t in tables.items():
        if _lists(t, path):
            hit = selected_page([e for e in entries() if e[0] == name])
            return key(hit[0], hit[1]) if hit else "other"
    return "other"


def repos(page_dir: Path) -> list[str]:
    """The page's GitHub repositories (owner/name) from its registered workspace."""
    from ..workspace import membership
    e = entry(page_dir)
    keys = membership(e[2])[0] if e else []
    return [k[len("git:github.com/"):] for k in keys if k.startswith("git:github.com/")]
