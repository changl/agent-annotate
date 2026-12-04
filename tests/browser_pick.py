"""The Chromium every test and bench launches: Playwright's headless shell, never Google Chrome while a shell exists.

Each Google Chrome launch on macOS makes secd scan every key Chrome ever left in the keychain
(10,499 on the M1) and CoreSpotlight index the throwaway profile; the shell does neither and starts ~7x faster.
No pytest or Playwright import here, so tests that run without Playwright can use it too.
"""
import json
import os
from pathlib import Path

SYSTEM_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _revision():
    """The headless shell revision the installed Playwright names, or None."""
    try:
        import playwright
        listing = json.loads((Path(playwright.__file__).parent / "driver/package/browsers.json").read_text())
        return next(b["revision"] for b in listing["browsers"] if b["name"] == "chromium-headless-shell")
    except (ImportError, OSError, ValueError, KeyError, StopIteration):
        return None


def pick_browser():
    """ANNOTATE_TEST_BROWSER, else the shell at Playwright's revision, else the newest installed shell, else None."""
    if os.environ.get("ANNOTATE_TEST_BROWSER"):
        return Path(os.environ["ANNOTATE_TEST_BROWSER"])
    root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / "Library/Caches/ms-playwright")
    shells = {}
    for shell in sorted(root.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell")):
        revision = shell.parents[1].name.rpartition("-")[2]
        if revision.isdigit():
            shells.setdefault(revision, shell)
    if not shells:
        return None
    # A venv whose Playwright is newer or older than the installed shell names a revision that is not here;
    # another shell still speaks the protocol these tests use, and Google Chrome would cost the keychain scan above.
    return shells.get(_revision()) or shells[max(shells, key=int)]
