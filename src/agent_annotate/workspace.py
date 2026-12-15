"""Find one project page across sessions and worktrees."""

from __future__ import annotations

import configparser
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from .urls import mounted_url, page_url

OWNER_FIELDS = ("owner_session", "owner_agent", "owner_label", "owner_claimed_at", "owner_target")
MAX_EXCEPTION_REASON = 200


def project_key(path: Path) -> str | None:
    directory = path if path.is_dir() else path.parent
    while not directory.exists() and directory != directory.parent:
        directory = directory.parent
    try:
        # Read ordinary Git metadata directly: spawning Git twice dominated the
        # session hook on busy Macs. Linked worktrees point to their common dir.
        common = None
        for parent in (directory, *directory.parents):
            dotgit = parent / ".git"
            if dotgit.is_dir():
                common = dotgit.resolve()
            elif dotgit.is_file():
                value = dotgit.read_text(encoding="utf-8").strip()
                if value.startswith("gitdir: "):
                    common = (parent / value[8:]).resolve()
            elif (parent / "HEAD").is_file() and (parent / "objects").is_dir() and (parent / "config").is_file():
                common = parent.resolve()  # bare repository
            if common is not None:
                if (common / "commondir").is_file():
                    common = (common / (common / "commondir").read_text().strip()).resolve()
                break
        if common is None:
            return None
        config = configparser.RawConfigParser(strict=False, allow_no_value=True)
        config.read(common / "config", encoding="utf-8")
        origin = config.get('remote "origin"', "url", fallback="").strip()
        if any(section.lower().startswith("include") for section in config.sections()):
            origin = subprocess.run(["git", "-C", str(directory), "config", "--get", "remote.origin.url"],
                                    capture_output=True, text=True, timeout=3, cwd=Path.home()).stdout.strip()
        if origin.startswith('"') and origin.endswith('"'):
            origin = origin[1:-1]
        if origin.startswith(("https://", "ssh://", "http://")):
            parts = urlsplit(origin)
            if parts.hostname:
                return "git:" + parts.hostname.lower() + "/" + parts.path.strip("/").removesuffix(".git")
        elif "@" in origin and ":" in origin:
            host, repo = origin.split("@", 1)[1].split(":", 1)
            return "git:" + host.lower() + "/" + repo.strip("/").removesuffix(".git")
        return "local:" + str(common)
    except (OSError, ValueError, configparser.Error, subprocess.TimeoutExpired):
        return None


def _within(value, root) -> bool:
    try:
        Path(value).resolve().relative_to(Path(root).resolve())
        return True
    except (OSError, ValueError, TypeError):
        return False


def _record_key(record: dict) -> str | None:
    if record.get("workspace_key"):
        return record["workspace_key"]
    for field in ("workspace_root", "slug_dir"):
        if record.get(field) and (key := project_key(Path(record[field]))):
            return key
    worktree = (record.get("owner_target") or {}).get("worktree", "")
    if isinstance(worktree, str) and "::" in worktree:
        return project_key(Path(worktree.split("::", 1)[1]))
    return None


def membership(record: dict) -> tuple[list[str], list[str]]:
    """Read explicit membership, including the old single-repo/folder fields."""
    repos = list(record.get("workspace_repos") or [])
    folders = list(record.get("workspace_folders") or [])
    key = record.get("workspace_key")
    if not key and "workspace_repos" not in record:
        key = _record_key(record)
    if key and key not in repos:
        repos.append(key)
    root = record.get("workspace_root")
    if root and root not in folders:
        folders.append(root)
    # A legacy non-Git page still belongs to its folder, never an unrelated repo.
    if not repos and not folders and record.get("slug_dir"):
        folders.append(record["slug_dir"])
    return repos, folders


def add_membership(record: dict, path: Path, root: Path | None = None) -> None:
    repos, folders = membership(record)
    key = project_key(path)
    if key and key not in repos:
        repos.append(key)
    folder = root or (path.resolve() if not key else None)
    if folder and str(folder) not in folders:
        folders.append(str(folder))
    record.update(workspace_repos=repos, workspace_folders=folders)


def activity(record: dict) -> float:
    """Selection, publication, ownership and reviewer/author edits are activity."""
    values = [0.0]
    for field in ("workspace_selected_at", "started_at", "owner_claimed_at"):
        value = record.get(field)
        try:
            values.append(float(value) if isinstance(value, (int, float)) else
                          datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except (TypeError, ValueError, AttributeError):
            pass
    if record.get("slug_dir"):
        directory = Path(record["slug_dir"])
        files = [directory / name for name in (
            "comments.json", "current.meta.json", "project.json", "copy.json", "rounds.ndjson")]
        files.extend((directory / "plans").glob("*/meta.json"))
        for path in files:
            try:
                values.append(path.stat().st_mtime)
            except OSError:
                pass
    return max(values)


def selected_page(entries: list[tuple[str, str, dict]]) -> tuple[str, str, dict] | None:
    # A declared tab may retain its own membership and more recent activity.
    entries = [item for item in entries if not item[2].get("_workspace_tab")]
    entries = [item for item in entries if item[2].get("workspace_primary") or any(
        item[2].get(field) for field in ("workspace_key", "workspace_repos", "workspace_folders"))] or entries
    return max(entries, key=lambda item: (activity(item[2]), bool(item[2].get("workspace_primary")),
                                          item[0], item[1]), default=None)


def _members(entries):
    from .consolidate import inactive
    return [(p, s, r, membership(r)) for p, s, r in entries
            if not r.get("standalone") and not r.get("exception") and not inactive(r)]


def _root_tab(record: dict, repos: list[str], root: str) -> bool:
    # A folder alias grants discovery, not ownership of every page below it.
    return (not repos and not record.get("workspace_folders")
            and (not record.get("workspace_root") or record["workspace_root"] == root)
            and _within(record.get("slug_dir"), root))


def _tab_links(entries, members, matches, fallback_paths):
    """Expand matched primaries, or resolve a tab back to one unambiguous parent."""
    primaries = {(p, s): r for p, s, r, _ in members if r.get("workspace_primary")}
    direct = matches & primaries.keys()
    children = {}
    if not direct:
        children = {(p, s): r for p, s, r, _ in members if not r.get("workspace_primary")
                    and ((p, s) in matches or any(_within(path, r.get("slug_dir")) for path in fallback_paths))}
    links = {}
    for page, primary in primaries.items():
        if page not in direct and not any(_shared_scope(primary, child) for child in children.values()):
            continue
        tabs = {(p, s) for p, s, r in workspace_tab_records(primary, entries=entries) if not r.get("exception")}
        if page in direct or tabs & children.keys():
            links[page] = tabs
    return links if direct or len(links) == 1 else {}


def candidates(path: Path, project: str | None = None, *, caller: Path | None = None,
               entries: list[tuple[str, str, dict]] | None = None) -> list[tuple[str, str, dict]]:
    if entries is None:
        from .cli import _registry_entries
        entries = _registry_entries()
    key = project_key(path) or (project_key(caller) if caller is not None else None)
    paths = (path, caller) if caller is not None else (path,)
    members = _members(entries)
    # Rank membership before activity. Worktrees need no path in common.
    matches = {(p, s) for p, s, _, (repos, _) in members if key and key in repos}
    if not matches:
        ranked = []
        for p, s, record, (_, folders) in members:
            # A tab's implicit slug directory must not outrank its project root.
            declared = bool(record.get("workspace_primary") or record.get("workspace_root")
                            or record.get("workspace_folders"))
            for root in folders:
                if any(_within(directory, root) for directory in paths):
                    ranked.append(((declared, len(Path(root).resolve().parts)), (p, s)))
        best = max((rank for rank, _ in ranked), default=None)
        matches = {page for rank, page in ranked if rank == best}
    # Outside Git, a repo-only tab can be the destination or the caller.
    links = _tab_links(entries, members, matches, () if key or matches else paths)
    declared_tabs = set().union(*links.values())
    matches.update(links)
    matches.difference_update(declared_tabs)
    if not matches:
        # A generic legacy registry label is not a repository identity.
        return [(p, s, r) for p, s, r, (repos, _) in members if not key and project and p == project and not repos]
    roots = {r["workspace_root"] for p, s, r, _ in members if (p, s) in matches and r.get("workspace_root")}
    found = []
    for p, s, r, (repos, _) in members:
        if (p, s) in declared_tabs:
            found.append((p, s, {**r, "_workspace_tab": True}))
        elif (p, s) in matches or (not r.get("workspace_primary") and any(_root_tab(r, repos, root) for root in roots)):
            found.append((p, s, r))
    return found


def duplicate_page(path: Path, project: str | None = None, *, caller: Path | None = None) -> dict | None:
    entries = candidates(path, project, caller=caller if caller is not None else Path.cwd())
    if any(Path(r["slug_dir"]).resolve() == path.resolve() for _, _, r in entries):
        return None
    selected = selected_page(entries)
    return selected[2] if selected else None


def exception_reason(args) -> str | None:
    """An explicit exception, with the legacy standalone spelling preserved."""
    reason = getattr(args, "exception", None)
    if reason is not None:
        # One line of plain text: it is shown under the page's name in Documents.
        reason = " ".join("".join(ch for ch in reason if ch.isprintable() or ch.isspace()).split())
        if not reason:
            raise ValueError('--exception requires a nonempty reason · fix: --exception "why this page stands apart"')
        if len(reason) > MAX_EXCEPTION_REASON:
            raise ValueError(f"--exception reason is over {MAX_EXCEPTION_REASON} characters · fix: shorten it")
        return reason
    return "standalone" if getattr(args, "standalone", False) else None


def duplicate_message(record: dict) -> str:
    from .page_names import page_name
    return (f"ERROR: this project already has a page, {page_name(record)} ({record['slug_dir']}, {page_url(record)})"
            " · fix: publish "
            'into a category of that page (Review, Library, Findings, or Plans), or pass --exception "REASON" for a second page')


def _url_identity(url) -> tuple | None:
    try:
        parts = urlsplit(url)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment):
            return None
        return (parts.scheme, parts.hostname.lower(), parts.port or (443 if parts.scheme == "https" else 80),
                parts.path.rstrip("/") or "/")
    except (TypeError, ValueError):
        return None


def _record_url(record: dict) -> str | None:
    if record.get("transport_error"):
        return None
    return mounted_url(record.get("public_url") or record.get("url") or record.get("local_url"),
                       record.get("public_base_path"))


def _shared_scope(primary: dict, child: dict) -> bool:
    key = primary.get("workspace_key")
    if key and key == child.get("workspace_key"):
        return True
    root = primary.get("workspace_root")
    return bool(root and _within(primary.get("slug_dir"), root) and _within(child.get("slug_dir"), root))


def workspace_tab_records(primary: dict, *, entries=None) -> list[tuple[str, str, dict]]:
    """Exact registered, same-origin tabs inside the declared workspace; no keys or writes."""
    from .consolidate import inactive
    from .project_state import load_project
    origin = _url_identity(_record_url(primary))
    if not origin or not primary.get("slug_dir"):
        return []
    try:
        tabs = load_project(primary["slug_dir"]).get("tabs", [])
    except (OSError, ValueError):
        return []
    if entries is None:
        from .cli import _registry_entries
        entries = _registry_entries()
    entries = [item for item in entries if not inactive(item[2])]
    primary_names = {primary.get("slug")} - {None}
    primary_names.update(name for project, slug, record in entries
                         if record.get("slug_dir") == primary.get("slug_dir")
                         for name in (slug, f"{project}/{slug}"))
    result = {}
    for tab in tabs:
        identity = _url_identity(tab.get("url"))
        if not identity or identity[:3] != origin[:3]:
            continue
        matches = [(p, s, r) for p, s, r in entries if _url_identity(_record_url(r)) == identity]
        if len(matches) != 1:
            continue
        project, slug, child = matches[0]
        if (child.get("standalone") or child.get("workspace_primary")
                or not _shared_scope(primary, child)
                or Path(child["slug_dir"]).resolve() == Path(primary["slug_dir"]).resolve()):
            continue
        result[(project, slug)] = (project, slug, child)
    # Explicit exception links do not require a manually declared project tab.
    # They remain independent owners (workspace_owner_record excludes them).
    for project, slug, child in entries:
        exception = child.get("exception")
        if not isinstance(exception, dict) or not _url_identity(_record_url(child)):
            continue
        parent = exception.get("parent_slug")
        if (parent in primary_names and _shared_scope(primary, child)
                and Path(child["slug_dir"]).resolve() != Path(primary["slug_dir"]).resolve()):
            result[(project, slug)] = (project, slug, child)
    return list(result.values())


def workspace_owner_record(record: dict) -> dict:
    """Listed tabs share their single canonical page's current durable owner."""
    from .cli import _registry_entries
    if record.get("standalone") or record.get("exception") or record.get("workspace_primary") or not record.get("slug_dir"):
        return record
    identity = _url_identity(_record_url(record))
    if not identity:
        return record
    parents = []
    for project, slug, primary in _registry_entries():
        origin = _url_identity(_record_url(primary))
        if not primary.get("workspace_primary") or not origin or origin[:3] != identity[:3] or not _shared_scope(primary, record):
            continue
        if any(Path(child["slug_dir"]).resolve() == Path(record["slug_dir"]).resolve()
               for _, _, child in workspace_tab_records(primary)):
            parents.append((project, slug, primary))
    if len(parents) != 1:
        return record
    project, slug, primary = parents[0]
    from .page_names import page_name
    return {**record, **{key: primary.get(key) for key in OWNER_FIELDS},
            "workspace_owner": {"project": project, "slug": slug, "name": page_name(primary), "url": _record_url(primary)}}


def owner_data(record: dict) -> dict | None:
    """The durable recorded owner, including captured terminal display names."""
    record = workspace_owner_record(record)
    if not record.get("owner_session"):
        return None
    return {"owner_session": record["owner_session"], "owner_agent": record.get("owner_agent"),
            "owner_label": record.get("owner_label"), "claimed_at": record.get("owner_claimed_at"),
            "target": record.get("owner_target")}


def workspace_data(path: Path, project: str | None = None) -> dict:
    """Discover the canonical page without claiming, publishing, or writing state."""
    entries = candidates(path, project)
    selected = selected_page(entries)

    def page(item):
        name, slug, record = item
        from .page_names import page_name
        return {"slug": f"{name}/{slug}", "name": page_name(record), "directory": record["slug_dir"], "url": page_url(record),
                "owner": owner_data(record)}

    return {"workspace": page(selected) if selected else None, "pages": [page(item) for item in entries]}


def cmd_workspace(args) -> int:
    from .cli import (
        _flock,
        _load_state_for_project,
        _registry_entries,
        _resolve_scoped_slug,
        _save_state_for_project,
        _state_lock_path,
    )
    if args.select:
        import time
        selected = _resolve_scoped_slug(args.select, args.project)
        if not selected:
            return 2
        project, slug, record = selected
        cwd = Path.cwd()
        key = project_key(cwd)
        root = Path(args.root).expanduser().resolve() if getattr(args, "root", None) else None
        if root and (not root.is_dir() or not _within(record["slug_dir"], root)):
            raise ValueError("workspace root must contain the selected page")
        # Only demote peers of the membership being added, never ancestor matches.
        entries = [selected]
        for p, s, r, (repos, folders) in _members(_registry_entries()):
            if (p, s) == (project, slug):
                continue
            peer = key in repos if key else not repos and str(root or cwd) in folders
            if peer or (root and _root_tab(r, repos, str(root))):
                entries.append((p, s, r))
        for name in sorted({p for p, _, _ in entries}):
            with _flock(_state_lock_path(name)):
                state = _load_state_for_project(name)
                for p, s, _ in entries:
                    if p == name and s in state["slugs"]:
                        state["slugs"][s]["workspace_primary"] = (p, s) == (project, slug)
                        if (p, s) == (project, slug):
                            add_membership(state["slugs"][s], cwd, root)
                            state["slugs"][s]["workspace_selected_at"] = time.time()
                            # Keep old readers working without replacing the first repo.
                            state["slugs"][s].setdefault("workspace_key", key)
                            if root:
                                state["slugs"][s]["workspace_root"] = str(root)
                            state["slugs"][s]["standalone"] = False
                            state["slugs"][s].pop("exception", None)
                _save_state_for_project(name, state)
        data = workspace_data(cwd if key else root or cwd, project)
    else:
        data = workspace_data(Path.cwd(), args.project)
    selected = data["workspace"]
    from .cli import _session_id
    from .version_guard import session_notice
    notice = session_notice(_session_id())  # Codex has no prompt hook; workspace starts its sessions.
    if notice:
        print(notice, file=sys.stderr)
    if args.json:
        print(json.dumps(data))
    elif selected:
        print(f"  Workspace: {selected['name']}\n  Directory: {selected['directory']}\n  URL:       {selected['url']}")
    elif data["pages"]:
        print("Select the main page once: annotate workspace --select PROJECT/SLUG")
        for item in data["pages"]:
            print(f"  {item['name']}  {item['url']}")
    else:
        print("No project page. Create one workspace with an explicit project name.")
    return 0
