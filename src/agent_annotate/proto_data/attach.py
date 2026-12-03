"""Files he attaches to an answer or to Note (r16, his #179): any device, kept on the server with the draft until Send.

    POST   /proto/attach?for=<owner>&name=<file name>   the file's bytes as the body -> {"file": {...}}
    DELETE /proto/attach?for=<owner>&id=<file id>       takes it off the answer (the bytes stay in attachments/)
    POST   /proto/attach/sent  {"for": [owner, ...]}      Send delivered them: the answers start empty again
    GET    /proto/data/attach.json                        {"dir": page folder, "files": {owner: [file, ...]}}

owner: a question id, or "note" for Note. The bytes go beside the page in attachments/<sha256[:12]>-<name>, served by the
server's existing rules for that folder: pictures and PDF in the page, everything else as a download, all sandboxed.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import time
import zipfile
from pathlib import Path

FILE = "proto-attach.json"
MAX_BYTES = 25 * 1024 * 1024
MAX_FILES = 10  # per answer
_lock = threading.Lock()
_OWNER = re.compile(r"[A-Za-z0-9:_-]{1,80}")
_ID = re.compile(r"[0-9a-f]{12}")

ZIP, OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
HEIF = {b"heic", b"heix", b"hevc", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1"}


def _ftyp(b: bytes, brands=None) -> bool:
    return b[4:8] == b"ftyp" and (brands is None or b[8:12] in brands)


def _zip_has(b: bytes, top: str) -> bool:
    if not b.startswith(ZIP):
        return False
    try:
        return any(n.startswith(top) for n in zipfile.ZipFile(io.BytesIO(b)).namelist())
    except (zipfile.BadZipFile, ValueError, OSError):
        return False


def _text(b: bytes) -> bool:
    if b"\x00" in b:
        return False
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


# card 2's list: suffix -> (what it is, in his words; the badge; does the content say so)
TYPES = {
    "png": ("a PNG picture", "PNG", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpg": ("a JPEG picture", "JPG", lambda b: b.startswith(b"\xff\xd8\xff")),
    "jpeg": ("a JPEG picture", "JPG", lambda b: b.startswith(b"\xff\xd8\xff")),
    "gif": ("a GIF picture", "GIF", lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
    "webp": ("a WebP picture", "WEBP", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "heic": ("an iPhone photo (HEIC)", "HEIC", lambda b: _ftyp(b, HEIF)),
    "heif": ("an iPhone photo (HEIF)", "HEIC", lambda b: _ftyp(b, HEIF)),
    "pdf": ("a PDF", "PDF", lambda b: b[:1024].lstrip().startswith(b"%PDF-")),
    "docx": ("a Word document", "DOC", lambda b: _zip_has(b, "word/")),
    "doc": ("a Word document", "DOC", lambda b: b.startswith(OLE)),
    "xlsx": ("an Excel sheet", "XLS", lambda b: _zip_has(b, "xl/")),
    "xls": ("an Excel sheet", "XLS", lambda b: b.startswith(OLE)),
    "pptx": ("a PowerPoint deck", "PPT", lambda b: _zip_has(b, "ppt/")),
    "ppt": ("a PowerPoint deck", "PPT", lambda b: b.startswith(OLE)),
    "csv": ("a CSV sheet", "CSV", _text),
    "txt": ("a text file", "TXT", _text),
    "md": ("a text file", "TXT", _text),
    "mp4": ("a video", "VID", lambda b: _ftyp(b)),
    "mov": ("a phone video", "VID", lambda b: _ftyp(b) or b[4:8] in (b"moov", b"mdat", b"wide", b"free")),
}
ALLOWED = "pictures, PDF, Word, Excel, PowerPoint, CSV, text and phone video"


class Refused(ValueError):
    """A file not taken; the message is the reason, in his words, and code the HTTP status."""

    def __init__(self, msg: str, code: int = 415):
        super().__init__(msg)
        self.code = code


def _mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def check(name: str, size: int) -> str:
    """Before the bytes are read: the name's type and the size. Returns the suffix."""
    suffix = Path(name).suffix.lower().lstrip(".")
    if suffix not in TYPES:
        raise Refused(f"“{name}” isn't a file the agent can take: only {ALLOWED}.")
    if size > MAX_BYTES:
        raise Refused(f"“{name}” is {_mb(size)}; the limit is 25 MB a file.", 413)
    if size <= 0:
        raise Refused(f"“{name}” is empty.", 400)
    return suffix


def _read(page_dir: Path) -> dict:
    try:
        got = json.loads((Path(page_dir) / FILE).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(page_dir: Path, cur: dict) -> None:
    f = Path(page_dir) / FILE
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)  # whole or not at all


def build(page_dir: Path) -> dict:
    return {"dir": str(Path(page_dir).resolve()), "files": _read(page_dir)}


def add(page_dir: Path, owner: str, name: str, body: bytes) -> dict:
    """Checks the name, size, count and content; keeps the bytes in attachments/ and the file on the answer."""
    if not _OWNER.fullmatch(owner or ""):
        raise ValueError("bad answer id")
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "", name or "").strip()[:200] or "file"
    suffix = check(name, len(body))
    what, badge, looks = TYPES[suffix]
    if not looks(body):
        raise Refused(f"“{name}” isn't {what} inside, though its name says so; it was not attached.")
    digest = hashlib.sha256(body).hexdigest()
    safe = re.sub(r"[^A-Za-z0-9_.-]", "-", name).replace("..", "-").strip(".-")[:100] or "file"
    if not safe.lower().endswith("." + suffix):
        safe += "." + suffix
    rel = f"attachments/{digest[:12]}-{safe}"
    with _lock:
        cur = _read(page_dir)
        mine = cur.get(owner) or []
        if len(mine) >= MAX_FILES:
            raise Refused(f"“{name}” is one too many: an answer takes up to {MAX_FILES} files.", 409)
        target = Path(page_dir) / rel
        if not target.is_file():
            target.parent.mkdir(exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, target)
        f = {"id": digest[:12], "name": name, "path": rel, "size": len(body), "badge": badge,
             "pic": suffix in ("png", "jpg", "jpeg", "gif", "webp"), "t": int(time.time() * 1000)}
        cur[owner] = [x for x in mine if x.get("id") != f["id"]] + [f]  # the same file twice is one
        _write(page_dir, cur)
    return f


def remove(page_dir: Path, owner: str, fid: str) -> None:
    if not _OWNER.fullmatch(owner or "") or not _ID.fullmatch(fid or ""):
        raise ValueError("bad answer or file id")
    with _lock:
        cur = _read(page_dir)
        cur[owner] = [x for x in cur.get(owner) or [] if x.get("id") != fid]
        if not cur[owner]:
            del cur[owner]
        _write(page_dir, cur)


def sent(page_dir: Path, owners) -> None:
    """Delivered with a round: the bytes stay for the agent, the answers start empty."""
    if not isinstance(owners, list) or not all(isinstance(o, str) for o in owners):
        raise ValueError("expected a list of answer ids")
    with _lock:
        cur = _read(page_dir)
        for o in owners:
            cur.pop(o, None)
        _write(page_dir, cur)


def handle(handler, route_path: str, query: str) -> None:
    """The three writes, for the prototype page only (sync_server routes them here)."""
    import urllib.parse
    if str(handler._identity().get("email") or "").startswith("agent:"):
        return handler._respond(403, b'{"error":"reviewer files only"}')
    q = {k: v[-1] for k, v in urllib.parse.parse_qs(query).items()}
    ok = lambda obj: handler._respond(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json", cache_control="no-store")
    say = lambda code, msg: handler._respond(code, json.dumps({"error": msg}, ensure_ascii=False).encode())
    try:
        if handler.command == "DELETE":
            remove(handler.artifact_dir, q.get("for", ""), q.get("id", ""))
            return ok({"ok": True})
        if route_path.endswith("/sent"):
            payload = handler._bounded_json_body()
            if payload is None:
                return
            sent(handler.artifact_dir, payload.get("for"))
            return ok({"ok": True})
        try:
            length = int(handler.headers.get("Content-Length", ""))
        except ValueError:
            return say(411, "the file's size was not sent")
        name = q.get("name", "")
        try:
            check(name, length)  # before reading: a 2 GB body is refused without taking it in
        except Refused as exc:
            handler.close_connection = True  # the unread body never reaches the next request
            return say(exc.code, str(exc))
        body = handler.rfile.read(length)
        if len(body) != length:
            return say(400, "the upload stopped part way; try again")
        return ok({"file": add(handler.artifact_dir, q.get("for", ""), name, body)})
    except Refused as exc:
        return say(exc.code, str(exc))
    except ValueError as exc:
        return say(400, str(exc))
    except OSError:
        return say(500, "not saved on the server; try again")
