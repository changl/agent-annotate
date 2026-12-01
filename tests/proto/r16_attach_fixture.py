"""Sample files for the r16 attach tests and shots: a picture, a PDF, an Excel sheet and a Word document, small but real
by content (the server checks the bytes, not just the name). Names are the mock's placeholders.

    PYTHONPATH=src python tests/proto/r16_attach_fixture.py <dir>
"""

from __future__ import annotations

import io
import shutil
import struct
import sys
import zipfile
import zlib
from pathlib import Path

PIC = Path("/Users/changlee/projects/agent-annotate/shared/agents/uiux-lead-20261116/round15/needs-you/mock/assets/8ef16934b993-website-failed-light-390.png")


def png(w: int = 8, h: int = 8) -> bytes:
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\x00" + b"\x40\x60\xc0" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def office(top: str, pad: int = 0) -> bytes:
    """A zip with the part a Word (word/), Excel (xl/) or PowerPoint (ppt/) file has."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        z.writestr(f"{top}/{'document' if top == 'word' else 'workbook' if top == 'xl' else 'presentation'}.xml", "<x/>" + " " * pad)
    return b.getvalue()


PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def files(d: Path) -> Path:
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    if PIC.is_file():
        shutil.copyfile(PIC, d / "eventcreate-page.png")
    else:
        (d / "eventcreate-page.png").write_bytes(png(64, 48))
    (d / "FastLanesGiving Miami flyer.pdf").write_bytes(PDF)
    (d / "Chapter events December.xlsx").write_bytes(office("xl"))
    (d / "Saturday drive notes.docx").write_bytes(office("word"))
    return d


if __name__ == "__main__":
    print(files(Path(sys.argv[1])))
