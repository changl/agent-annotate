"""Pages & links' Markdown files, by their path in the project's document folder ([group, subfolder, name] joined by /).

links.json lists them with md 1; their text (2.1 MB on the biggest page) is read here only when a file opens or a note on one
needs its line, so a reload does not carry it (P7b). Built on each read: the folder is not one of the page's files.
"""
from __future__ import annotations

from pathlib import Path

from .reference import documents


def build(page_dir) -> dict:
    files = documents(Path(page_dir))["files"]
    return {"md": {"/".join(x for x in (f["g"], f["sub"], f["n"]) if x): f["md"] for f in files if "md" in f}}
