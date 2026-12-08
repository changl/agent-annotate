#!/usr/bin/env python3
"""UserPromptSubmit notices for submitted rounds and immediate feedback.

Deferred decision clicks stay silent until Finish review or Send now. A
submitted round reaches its owner here as data, one line per answer (a round
too large for one notice points at the inbox); other activity gets one
concise line per page.
Hook cursors are per session and never consume the independent inbox cursor.
Bare-script and module invocation use the same roots. A prompt is never blocked.
A session's first prompt also gets one line when installed pieces differ from
the installed release (version_guard; module invocation only).
ANNOTATE_HOOK_DRY_RUN=1 writes nothing; ANNOTATE_HOOK_ALL=1 is diagnostic only.
"""

import fcntl
import json
import os
import select
import shutil
import signal
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent_annotate.page_names import page_name

try:
    from agent_annotate.hooks.decision_state import is_live_card, is_set_aside, is_undecided
except ImportError:  # bare script without the package on PYTHONPATH
    from decision_state import is_live_card, is_set_aside, is_undecided

HOME = os.path.expanduser("~")

try:
    from agent_annotate import paths as _paths
except ImportError:  # exec'd as a bare script by check-comment-bus.sh
    _paths = None

if _paths is not None:
    BUS_ROOT = str(_paths.BUS_ROOT)
    STATE = str(_paths.STATE_DIR)
else:
    BUS_ROOT = os.environ.get("ANNOTATE_BUS_ROOT") or os.path.join(
        HOME, ".claude", "annotate-bus")
    STATE = (os.environ.get("ANNOTATE_STATE_DIR") or os.environ.get("ANNOTATE_STATE_ROOT")
             or os.path.join(HOME, ".claude", "annotate-state", "state"))

# The cursor `inbox --unread` owns. Read here, NEVER written here.
INBOX_OFFSET_ROOT = os.path.join(STATE, "bus-offsets")
# The cursor this hook owns.
HOOK_OFFSET_ROOT = os.path.join(STATE, "hook-offsets")
LOCK_ROOT = os.path.join(STATE, "hook-locks")
LOG_FILE = os.path.join(STATE, "logs", "check-comment-bus.log")

DRY_RUN = os.environ.get("ANNOTATE_HOOK_DRY_RUN") == "1"

# Card details (verdicts, undecided counts) must be ready this many seconds after
# the hook starts, or the notice goes out without them: a loaded Mac (load 250)
# took FLD's 22 MB store past the 5 s kill, and a killed hook says nothing.
DETAIL_BUDGET = 2.0
_STARTED = time.monotonic()
_deadline = None  # set by main(): in-process callers of _scan get no budget
# The notice is prepended to a prompt, so it is charged to every turn. A page
# with twenty verdicts must not spend two kilobytes of context saying so; the
# ids are there to be acted on, and `inbox --unread` has the rest.
MAX_VERDICTS = 6

# Events that are machinery, not a reviewer saying something.
BOOKKEEPING_EVENTS = {
    "round_received",
    # D7: `annotate close` archiving stale unanswered cards. Nobody decided
    # anything, so it must not read as reviewer activity.
    "page_closed",
    "seen_updated",
    "comments_seeded",
    "decision_requested",
    "page_published",
    "page_publish_failed",
    "version_published",
    "notice_emitted",
    "inbox_read",
    "bulk_overwrite",
    "page_claimed",
    "monitor_armed",
    "monitor_exited",
    # The reviewer cleared their pending verdicts without sending. Nothing was
    # decided and no push follows, so there is nothing for a session to act on.
    "round_discarded",
}

_lock_fd = None
_child = None  # the card reader's pid while it runs


def _quiet_exit(code=0):
    sys.exit(code)


def _release_lock():
    global _lock_fd
    if _lock_fd is not None:
        try:
            os.close(_lock_fd)  # the flock goes with it; the OS also drops it if we are killed
        except OSError:
            pass
        _lock_fd = None


def _stop_child():
    """Kill the card reader and reap it if it is already gone; never wait: a read
    stuck in the kernel (a stalled mount) outlives SIGKILL for a while."""
    global _child
    if _child is not None:
        try:
            os.kill(_child, signal.SIGKILL)
            os.waitpid(_child, os.WNOHANG)
        except OSError:
            pass
        _child = None


def _on_signal(signum, frame):
    _stop_child()
    _release_lock()
    os._exit(0)


def _invocation() -> str:
    """How the notice tells the session to read its inbox.

    `annotate` only when the name on PATH really is this package (the uv
    entry point or the shim `install-shim` writes); otherwise the interpreter
    module form. A bare `annotate` that resolves to libgd's image tool is a
    lost turn.
    """
    found = shutil.which("annotate")
    if found:
        try:
            with open(found, "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(4096)
            if "agent_annotate" in head or "agent-annotate shim" in head:
                return "annotate"
        except OSError:
            pass
    return "%s -m agent_annotate.cli" % (sys.executable or "python3")


def _version_notice(session_id: str):
    """One line, once per session, when the launcher, a skill, the Codex plugin
    or a live page differs from the installed release. Local files only; the
    bare-script path (no package) stays silent."""
    if _paths is None:
        return None
    try:
        from agent_annotate.version_guard import session_notice
        return session_notice(session_id, dry_run=DRY_RUN)
    except Exception:
        return None


def _safe_component(value: str) -> str:
    out = "".join(ch if (ch.isalnum() or ch in "._-") else "-" for ch in (value or ""))
    return out.strip("-") or "unknown"


def _read_stdin_payload() -> dict:
    """Claude Code hands hooks a JSON object on stdin. Never block on it."""
    try:
        if sys.stdin is None or sys.stdin.closed or sys.stdin.isatty():
            return {}
    except (ValueError, OSError):
        return {}
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0.5)
        if not ready:
            return {}
        raw = sys.stdin.read()
    except (OSError, ValueError):
        return {}
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _session_id(payload: dict) -> str:
    for candidate in (
        payload.get("session_id"),
        os.environ.get("CLAUDE_CODE_SESSION_ID"),
        os.environ.get("CODEX_THREAD_ID"),
        os.environ.get("CLAUDE_SESSION_ID"),
    ):
        if candidate and str(candidate).strip():
            return str(candidate).strip()
    return "unknown"


def _read_offset(path) -> int:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(64).strip()
    except OSError:
        return 0
    if not raw or not raw.isdigit():
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


def _read_offset_or(path, seed: int) -> int:
    """A cursor this session has never held is SEEDED, not zeroed.

    Every page that exists today was scanned by the v2.18 hook, which advanced
    one shared cursor per slug on every prompt from any session. That value is
    therefore "everything up to about now" for every live page. Starting each
    session's new cursor at 0 instead would replay every page's entire history
    into every one of the ~13 live sessions on their next prompt — a storm, on
    the turn this ships.
    """
    if os.path.exists(path):
        return _read_offset(path)
    return seed


def _write_offset(path, value: int) -> None:
    if DRY_RUN:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("%d\n" % value)
        os.replace(tmp, path)
    except OSError:
        pass


def _load_registry() -> dict:
    """{(project, slug): record} from state/<project>.json."""
    out = {}
    try:
        names = sorted(os.listdir(STATE))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(STATE, name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        project = data.get("project") or name[: -len(".json")]
        slugs = data.get("slugs")
        if not isinstance(slugs, dict):
            continue
        for slug, record in slugs.items():
            if isinstance(record, dict):
                out[(project, slug)] = record
    return out


# Bulk no card field is computed from: store_view deep-copies every item it is given.
_UNREAD_KEYS = ("text", "carry_history", "replies", "response_text", "reopened")
_REQUEST = {"slim": True}  # stands in for a decision_request: only "is a non-empty dict" is read


_SETTLED = ("archived", "resolved_in_version")


def _may_be_card(c) -> bool:
    """False when comment_view's copy cannot be a live card: it never adds a
    decision_request, and only undoes a settled status for an unsent draft
    (pending decision, reopen) or an agent's fix over a snapshot."""
    if not isinstance(c, dict):
        return False
    if "agent_snapshot" in c:
        view = c["agent_snapshot"]
        return (isinstance(view, dict) and isinstance(view.get("decision_request"), dict)
                and not (view.get("status") in _SETTLED and c.get("status") in _SETTLED))
    decision = c.get("decision") if isinstance(c.get("decision"), dict) else {}
    return (isinstance(c.get("decision_request"), dict)
            and not (c.get("status") in _SETTLED and not c.get("round_pending")
                     and not decision.get("round_pending") and not decision.get("discarded")))


def _slim(c: dict) -> dict:
    c = {k: v for k, v in c.items() if k not in _UNREAD_KEYS}
    if isinstance(c.get("decision_request"), dict):
        c["decision_request"] = _REQUEST
    if isinstance(c.get("agent_snapshot"), dict):
        c["agent_snapshot"] = _slim(c["agent_snapshot"])
    return c


def _only(groups, keep, slim):
    """An area's items (store_view's shapes: list, {anchor: list} or {anchor: item}), those `keep` passes, slimmed."""
    if isinstance(groups, list):
        return [slim(c) for c in groups if keep(c)]
    if not isinstance(groups, dict):
        return groups
    return {k: [slim(c) for c in v if keep(c)] if isinstance(v, list) else slim(v)
            for k, v in groups.items() if isinstance(v, list) or keep(v)}


def _cards_only(groups):
    return _only(groups, _may_be_card, _slim)


def _cards_in_budget(slug_dir: str) -> dict:
    """_load_cards, or {} once the deadline has passed: the notice then goes out plain.

    In a forked child: no signal interrupts the C JSON decoder, and it never
    releases the GIL, so only another process can be abandoned mid-parse."""
    global _child
    if _deadline is None:
        return _load_cards(slug_dir)
    from agent_annotate.store import Unreadable
    if _deadline <= time.monotonic():
        return {}
    try:
        read, write = os.pipe()
    except OSError:
        return {}  # details are optional; the notice is not
    try:
        pid = os.fork()
    except OSError:
        os.close(read)
        os.close(write)
        return {}
    if pid == 0:
        try:
            os.close(read)
            if _lock_fd is not None:
                os.close(_lock_fd)  # the parent's flock must end with the parent
            # Off the hook's stdio: the caller waits for EOF there, and must get it when the hook ends.
            devnull = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(devnull, fd)
            try:
                body = {"cards": _load_cards(slug_dir)}
            except Unreadable as exc:
                body = {"unreadable": str(exc)}
            data = json.dumps(body).encode()
            while data:
                data = data[os.write(write, data):]
        finally:
            os._exit(0)
    _child = pid
    os.close(write)
    chunks = []
    try:
        while True:
            left = _deadline - time.monotonic()
            if left <= 0 or not select.select([read], [], [], left)[0]:
                return {}
            chunk = os.read(read, 1 << 16)
            if not chunk:
                break
            chunks.append(chunk)
    except (OSError, ValueError):
        return {}  # e.g. an fd past select's limit
    finally:
        os.close(read)
        _stop_child()
    try:
        body = json.loads(b"".join(chunks))
    except ValueError:
        return {}  # the child died before it finished
    if "unreadable" in body:
        raise Unreadable(body["unreadable"])
    return body.get("cards") or {}


def _load_cards(slug_dir: str) -> dict:
    """Decision cards from comments.json, keyed by comment id.

    The store shape is {"schema_version":…, "anchors": {anchor_id: [comment,…]},
    "archived": […]} — NOT {"comments": …}, which is what every first-attempt
    parse in the transcripts reached for.
    """
    cards = {}
    if not slug_dir:
        return cards
    path = os.path.join(slug_dir, "comments.json")
    from agent_annotate.cold import Unreadable, merged
    try:
        with open(path, "r", encoding="utf-8") as fh:
            store = json.load(fh)
        store = merged(slug_dir, store)
    except Unreadable:
        raise  # the caller says so: not a page without cards
    except (OSError, ValueError):
        return cards
    from agent_annotate.submitted import store_view
    if isinstance(store, dict):
        # store_view deep-copies every item; only decision cards can become cards here.
        store = {**store, **{area: _cards_only(store[area]) for area in ("anchors", "archived") if area in store}}
    store = store_view(store)
    anchors = store.get("anchors", store) if isinstance(store, dict) else None
    if not isinstance(anchors, dict):
        return cards
    for items in anchors.values():
        if not isinstance(items, list):
            continue
        for c in items:
            if not isinstance(c, dict) or not is_live_card(c):
                continue
            decision = c.get("decision") if isinstance(c.get("decision"), dict) else None
            cards[c.get("id")] = {
                "anchor_id": c.get("anchor_id"),
                "verdict": (decision or {}).get("verdict"),
                "pending": bool((decision or {}).get("round_pending")),
                "fixed": bool(c.get("fixed")),  # only its truth is read; the proof stays out of the pipe
                "answer_later": is_set_aside(c),
            }
    return cards


def _is_reviewer_event(ev: dict) -> bool:
    """A human said something. Not machinery, not this agent's own writes.

    The author test is the load-bearing half, and it is deliberately positive:
    an event with no author at all is something the system did to itself, so a
    new bookkeeping event added later cannot silently start inflating counts
    just because nobody remembered to list it above.
    """
    from agent_annotate.submitted import draft_event
    if draft_event(ev):
        return False
    name = ev.get("event")
    if not name or name in BOOKKEEPING_EVENTS or ev.get("deferred"):
        return False
    if name == "session_push" and (ev.get("round") or ev.get("decision")
                                   or not (ev.get("comment_ids") or ev.get("comment_count"))):
        return False  # Submitted rounds and immediate verdicts have their own events.
    author = ev.get("author") or ev.get("by") or ""
    if not isinstance(author, str) or not author.strip():
        return False
    return not author.startswith("agent:")


def _bus_append(bus_path: str, slug: str, event: dict) -> tuple | None:
    """Append one line; return (start, end) of where it landed, or None."""
    if DRY_RUN:
        return None
    payload = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "slug": slug}
    payload.update(event)
    data = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    try:
        with open(bus_path, "ab") as fh:
            fh.write(data)
            fh.flush()
            end = fh.tell()  # after the O_APPEND write: where our line ends, whatever others appended
    except OSError:
        return None
    return end - len(data), end


def _slug_line(project: str, slug: str, count: int, events: list, cards: dict,
               round_submitted: bool, name: str = "Untitled page") -> str:
    """One notice line: what happened, what is still open, how to read it."""
    verdict_bits = []
    seen = set()
    for ev in events:
        ids = [ev["comment_id"]] if ev.get("comment_id") else ev.get("comment_ids", [])
        if not isinstance(ids, list):
            continue
        for cid in ids:
            if not isinstance(cid, str) or cid in seen:
                continue
            verdict = ev.get("decision") or (cards.get(cid) or {}).get("verdict")
            if not ev.get("decision") and (cards.get(cid) or {}).get("pending"):
                continue  # A saved draft is not a submitted verdict.
            if not verdict:
                continue
            seen.add(cid)
            verdict_bits.append("%s %s" % (cid, verdict))

    total_cards = len(cards)
    undecided_ids = [cid for cid, c in cards.items() if is_undecided(c)]
    undecided = len(undecided_ids)

    parts = ["[annotate] %s: %d reviewer event(s) since your last read"
             % (name, count)]
    if verdict_bits:
        head = verdict_bits[:MAX_VERDICTS]
        more = len(verdict_bits) - len(head)
        parts.append(" — verdicts: " + ", ".join(head)
                     + (f", +{more} more" if more > 0 else ""))
    if total_cards:
        parts.append("; undecided: %d of %d cards" % (undecided, total_cards))
    parts.append(". Read: %s inbox %s/%s --unread" % (_invocation(), project, slug))
    line = "".join(parts)
    if round_submitted:
        line = "ROUND SUBMITTED: " + line

    return line


# A round larger than this says "read the inbox" instead: the notice rides on one
# prompt and the hook has a 5 s limit (part C, step 1).
MAX_ROUND_CHARS = 4000


def _one_line(text, limit: int | None = None) -> str:
    text = " ".join(str(text or "").split())
    return text if limit is None or len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _answer_line(a: dict) -> str:
    """#12 Ship the receipt change? → select: Ship it, keep the old copy · file assets/x.png"""
    number = a.get("number")
    handle = f"#{number}" if isinstance(number, int) else str(a.get("comment_id") or "")
    words = _one_line(a.get("text"))
    choice = _one_line(a.get("choice")) or str(a.get("verdict") or "comment")
    words = "" if words.rstrip(".").lower() == choice.lower() else words  # a bare pick repeats its label
    line = f"{handle} {_one_line(a.get('prompt'), 60) or '(note)'} → {choice}" + (f": {words}" if words else "")
    src = a.get("image_src")
    return line + (f" · file {src}" if isinstance(src, str) and ".." not in src else "")


def _round_block(project: str, slug: str, name: str, rounds: list) -> tuple[list, bool]:
    """(lines, whole): the rounds' answers one line each, or one line pointing at the inbox."""
    answers = [a for ev in rounds for a in ev.get("answers") or [] if isinstance(a, dict)]
    handles = [str(a["number"]) if isinstance(a.get("number"), int) else str(a.get("comment_id") or "")
               for a in answers]
    page = f"{project}/{slug}"
    body = [_answer_line(a) for a in answers]
    body += [f"note: {_one_line(ev['note'])}" for ev in rounds if ev.get("note")]
    edits = sum(len(ev.get("edits") or []) for ev in rounds)
    if edits:
        body.append(f"{edits} copy edit{'s' if edits != 1 else ''}: annotate inbox {page} --unread has the text")
    head = (f"[annotate] Round on {name}: {len(answers)} answer{'s' if len(answers) != 1 else ''}, as data. "
            f"Close: annotate publish {page} --section Results --from - --resolves {' '.join(h for h in handles if h)}")
    if not answers:
        head = f"[annotate] Round on {name}. Close: annotate publish {page} --section Results --from -"
    if not body or sum(len(line) + 1 for line in body) > MAX_ROUND_CHARS:
        if not body:  # a round written before answers rode on the bus
            return [f"[annotate] Round on {name}: read annotate inbox {page} --unread"], False
        return [f"[annotate] Round on {name}: {len(answers)} answers, too large for this notice: "
                f"read annotate inbox {page} --unread"], False
    return [head, *body], True


def _acknowledge(project: str, slug: str, session_id: str, bus_path: str, rounds: list) -> None:
    """The round is in the owner's context now: its delivery is received, as an inbox read would mark it."""
    if DRY_RUN or _paths is None:
        return
    try:
        from agent_annotate.delivery import acknowledge
        for key in acknowledge(project, slug, session_id, [ev.get("round_id") for ev in rounds if ev.get("round_id")]):
            _bus_append(bus_path, slug, {"event": "round_received", "round_id": key,
                                         "owner_session": session_id, "via": "notice"})
    except (OSError, ValueError, KeyError, TypeError):
        pass  # the notice went out; an unacknowledged round only keeps the start notice's "unread"


def _scan(session_id: str, cursors: list | None = None) -> list:
    """Notice lines. With `cursors`, the moved cursors are appended there for the
    caller to write once the lines are out, so a killed hook re-announces."""
    lines = []
    try:
        projects = sorted(os.listdir(BUS_ROOT))
    except OSError:
        return lines

    registry = _load_registry()
    if not DRY_RUN:
        from agent_annotate.delivery import refresh_session_owners
        refresh_session_owners(session_id, registry)
    hook_all = os.environ.get("ANNOTATE_HOOK_ALL") == "1"
    sid_dir = _safe_component(session_id)

    # `find -maxdepth 2` in the original shell hook also matched a .ndjson
    # sitting directly in the bus root, labelled with the bus dir's own name.
    scan = [(os.path.basename(BUS_ROOT.rstrip(os.sep)), BUS_ROOT)]
    scan += [(p, os.path.join(BUS_ROOT, p)) for p in projects
             if os.path.isdir(os.path.join(BUS_ROOT, p))]

    for project, pdir in scan:
        try:
            names = sorted(os.listdir(pdir))
        except OSError:
            continue

        for name in names:
            if not name.endswith(".ndjson"):
                continue
            bus_path = os.path.join(pdir, name)
            try:
                st = os.stat(bus_path)
            except OSError:
                continue
            if not os.path.isfile(bus_path):
                continue
            slug = name[: -len(".ndjson")]

            record = registry.get((project, slug))
            if record is None and not hook_all:
                # Retired or unpublished: no server, so nothing new can
                # arrive, and with no owner on record its backlog would be
                # announced to every session that has never read it.
                continue
            record = record or {}
            directory = record.get("slug_dir") or ""
            if (record.get("archived") or record.get("consolidated_into") or
                    (directory and any(os.path.exists(os.path.join(directory, marker))
                                       for marker in ("archived.json", "consolidated.json")))):
                continue  # Historical pages never announce, even in diagnostic hook-all mode.
            owner = record.get("owner_session")
            if owner and owner != session_id and not hook_all:
                # Another session published this page. Staying silent here is
                # the whole point: its verdicts are not this session's work.
                continue

            hook_offset_file = os.path.join(
                HOOK_OFFSET_ROOT, sid_dir, project, slug + ".offset")
            inbox_offset_file = os.path.join(
                INBOX_OFFSET_ROOT, sid_dir, project, slug + ".offset")
            # The v2.18 shared cursor, used as the seed for a cursor this
            # session does not have yet. The owner is the one exception, and
            # only for the inbox cursor: it is seeded at 0 so that the session
            # that published the page can still read its whole backlog once
            # with `inbox --unread`. The owner's HOOK cursor is seeded from the
            # legacy value like everyone else's, so that backlog arrives when
            # it is asked for rather than as an unprompted wall of text.
            legacy = _read_offset(os.path.join(
                INBOX_OFFSET_ROOT, project, slug + ".offset"))
            owned_by_me = bool(owner) and owner == session_id
            start = max(_read_offset_or(hook_offset_file, legacy),
                        _read_offset_or(inbox_offset_file,
                                        0 if owned_by_me else legacy))
            size = st.st_size
            if size <= start:
                continue

            try:
                with open(bus_path, "rb") as fh:
                    fh.seek(start)
                    data = fh.read()
            except OSError:
                continue

            events = []
            rounds = []
            announced_ids = set()
            for raw in data.decode("utf-8", errors="replace").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if not _is_reviewer_event(ev):
                    continue
                if ev.get("event") == "round_submitted":
                    if not owned_by_me and not hook_all:
                        continue  # An ownerless review stays queued, not broadcast.
                    rounds.append(ev)
                    continue  # carried below as data, one line per answer
                elif ev.get("event") == "session_push":
                    pushed = ev.get("comment_ids", [])
                    if isinstance(pushed, list) and pushed and all(cid in announced_ids for cid in pushed):
                        continue  # The same non-deferred action already appears above.
                events.append(ev)
                if ev.get("comment_id"):
                    announced_ids.add(ev["comment_id"])

            # What a round carries is not announced twice (a note made before Send).
            carried = {a.get("comment_id") for ev in rounds for a in ev.get("answers") or [] if isinstance(a, dict)}
            events = [ev for ev in events if not (ev.get("comment_id") and ev["comment_id"] in carried)]
            whole = False
            if rounds:
                block, whole = _round_block(project, slug, page_name(record), rounds)
                lines.extend(block)
            if events:
                from agent_annotate.store import Unreadable  # cold's, or as the child passed it on
                try:
                    cards = _cards_in_budget(record.get("slug_dir") or "")
                except Unreadable as exc:
                    cards = {}
                    lines.append(f"[annotate] {page_name(record)}: {exc}")
                lines.append(_slug_line(project, slug, len(events), events,
                                        cards, False, page_name(record)))
            if events or rounds:
                landed = _bus_append(bus_path, slug, {
                    "event": "notice_emitted",
                    "session_id": session_id,
                    "slug": slug,
                    "count": len(events) + len(rounds),
                    "offset_from": start,
                    "offset_to": size,
                })
                if landed and landed[0] == size:
                    size = landed[1]  # skip our own line, never a reviewer line that came in meanwhile
            if whole:
                _acknowledge(project, slug, session_id, bus_path, rounds)

            if cursors is None:
                _write_offset(hook_offset_file, size)
            else:
                cursors.append((hook_offset_file, size))

    return lines


def main():
    global _lock_fd, _deadline
    _deadline = _STARTED + DETAIL_BUDGET

    payload = _read_stdin_payload()
    session_id = _session_id(payload)

    notice = _version_notice(session_id)
    if notice:
        sys.stdout.write(notice + "\n")

    if DRY_RUN:
        try:
            for line in _scan(session_id):
                sys.stdout.write(line + "\n")
        except Exception:
            pass
        _quiet_exit()

    for d in (HOOK_OFFSET_ROOT, LOCK_ROOT, os.path.dirname(LOG_FILE)):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass

    if not os.path.isdir(BUS_ROOT):
        _quiet_exit()

    # Single-flight, per session: two prompts in the same session must not scan
    # at once, but one session's scan must never silence another's. An flock, not
    # a lock directory: a killed hook's lock is gone at once, a live one is never taken.
    try:
        _lock_fd = os.open(os.path.join(LOCK_ROOT, _safe_component(session_id) + ".lock"),
                           os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        _release_lock()
        _quiet_exit()

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    cursors = []
    try:
        try:
            lines = _scan(session_id, cursors)
        except Exception:
            # Never block a prompt on a bug in here; no cursor moves, so nothing is skipped.
            lines, cursors = [], []
        for line in lines:
            sys.stdout.write(line + "\n")
        sys.stdout.flush()
        # Only now: a hook killed before this point leaves its cursors, and the next prompt re-announces.
        for path, value in cursors:
            _write_offset(path, value)
    finally:
        _release_lock()

    if lines:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if DRY_RUN:
            _quiet_exit()
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                for line in lines:
                    fh.write("[check-comment-bus] %s session=%s — %s\n"
                             % (stamp, session_id, line))
        except OSError:
            pass

    _quiet_exit()


if __name__ == "__main__":
    main()
