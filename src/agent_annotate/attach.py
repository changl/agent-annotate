"""Files the reviewer attaches to an answer or to General feedback (round 18; prototype r16, cards 1-3).

    GET    /api/attach                                 {"dir", "url", "files": {owner: [file, ...]}}
    POST   /api/attach?for=<owner>&name=<file name>    the file's bytes as the body -> {"file": {...}}
    DELETE /api/attach?for=<owner>&id=<file id>        takes it off the unsent answer
    POST   /api/attach/sent  {"for": owner, "ids": [...]}  the answer that lists them was posted
    POST   /api/attach/sweep                           frees what no answer holds any more

owner: the page's draft key ("say:<card id>", "gf:<document>"). The bytes go beside the page in
attachments/<sha256[:12]>-<name>, served by the server's rules for that folder: pictures and PDF in
the page, everything else as a download, all sandboxed. attach.json (never served) keeps the unsent
files per answer, so another device sees them, and when each sent file went.

What is kept: a file taken off with × is deleted at once unless another unsent answer holds it. A
sent file stays while a card on the page still quotes its path; once that answer is deleted or
discarded, or 30 days after it was sent, its bytes are deleted at the next attach request.
Agent files (finding --proof, approvals) are never tracked here, so never deleted.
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

FILE = "attach.json"
MAX_BYTES = 25 * 1024 * 1024
MAX_FILES = 10  # per answer
KEEP_SENT_MS = 30 * 86400 * 1000
_lock = threading.Lock()
_OWNER = re.compile(r"[^\x00-\x1f\x7f]{1,200}")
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
PICTURES = ("png", "jpg", "jpeg", "gif", "webp")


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
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    return {"drafts": got.get("drafts") if isinstance(got.get("drafts"), dict) else {},
            "sent": got.get("sent") if isinstance(got.get("sent"), dict) else {}}


def _write(page_dir: Path, cur: dict) -> None:
    f = Path(page_dir) / FILE
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)  # whole or not at all


def _held(cur: dict, rel: str) -> bool:
    return any(f.get("path") == rel for files in cur["drafts"].values() for f in files)


def _unlink(page_dir: Path, rel: str) -> None:
    if re.fullmatch(r"attachments/[0-9a-f]{12}-[A-Za-z0-9_.-]+", rel):
        (Path(page_dir) / rel).unlink(missing_ok=True)


def files(page_dir: Path) -> dict:
    return _read(page_dir)["drafts"]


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
        mine = cur["drafts"].get(owner) or []
        if len(mine) >= MAX_FILES and not any(x.get("id") == digest[:12] for x in mine):
            raise Refused(f"“{name}” is one too many: an answer takes up to {MAX_FILES} files.", 409)
        target = Path(page_dir) / rel
        if not target.is_file():
            target.parent.mkdir(exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, target)
        f = {"id": digest[:12], "name": name, "path": rel, "size": len(body), "badge": badge,
             "pic": suffix in PICTURES, "t": int(time.time() * 1000)}
        cur["drafts"][owner] = [x for x in mine if x.get("id") != f["id"]] + [f]  # the same file twice is one
        _write(page_dir, cur)
    return f


def remove(page_dir: Path, owner: str, fid: str) -> None:
    """× before Send: off the answer, and its bytes go unless something else holds them."""
    if not _OWNER.fullmatch(owner or "") or not _ID.fullmatch(fid or ""):
        raise ValueError("bad answer or file id")
    with _lock:
        cur = _read(page_dir)
        mine = cur["drafts"].get(owner) or []
        gone = [x.get("path") for x in mine if x.get("id") == fid]
        cur["drafts"][owner] = [x for x in mine if x.get("id") != fid]
        if not cur["drafts"][owner]:
            del cur["drafts"][owner]
        _write(page_dir, cur)
        for rel in gone:
            if isinstance(rel, str) and not _held(cur, rel) and rel not in cur["sent"]:
                _unlink(page_dir, rel)


def sent(page_dir: Path, owner: str, ids) -> None:
    """The answer listing these files was posted: they leave the draft and the clock starts."""
    if not _OWNER.fullmatch(owner or "") or not isinstance(ids, list) or not all(
            isinstance(i, str) and _ID.fullmatch(i) for i in ids):
        raise ValueError("expected an answer id and a list of file ids")
    now = int(time.time() * 1000)
    with _lock:
        cur = _read(page_dir)
        mine = cur["drafts"].get(owner) or []
        for x in mine:
            if x.get("id") in ids:
                cur["sent"][x["path"]] = now
        cur["drafts"][owner] = [x for x in mine if x.get("id") not in ids]
        if not cur["drafts"][owner]:
            del cur["drafts"][owner]
        _write(page_dir, cur)


def sweep(page_dir: Path, quoted, now_ms: int | None = None) -> list[str]:
    """Deletes sent files no card quotes any more, or sent over 30 days ago. `quoted(rel)` -> bool."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    with _lock:
        cur = _read(page_dir)
        gone = [rel for rel, ts in cur["sent"].items()
                if not _held(cur, rel) and (not isinstance(ts, int) or now - ts > KEEP_SENT_MS or not quoted(rel))]
        if not gone:
            return []
        for rel in gone:
            del cur["sent"][rel]
            _unlink(page_dir, rel)
        _write(page_dir, cur)
    return gone
