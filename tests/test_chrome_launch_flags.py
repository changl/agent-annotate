"""Every raw Chrome launch in the tests keeps off the macOS login keychain.

A test that starts system Google Chrome itself (not through Playwright, which adds both flags) must pass
--use-mock-keychain and --password-store=basic. Without them Chrome reads the keychain at start; under a
temporary HOME that fails with errSecNoDefaultKeychain and macOS puts a "Keychain Not Found" dialog on the
screen of whoever is at that Mac (CHROME-KEYCHAIN-2, 2026-12-03).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAGS = ("--use-mock-keychain", "--password-store=basic")


def raw_launchers():
    # --headless=new only appears where a file builds Chrome's own argument list.
    for path in sorted([*(ROOT / "tests").rglob("*"), *(ROOT / "scripts").rglob("*")]):
        if path.suffix in {".py", ".mjs", ".js"} and path.name != Path(__file__).name and "--headless=new" in path.read_text():
            yield path


def test_raw_chrome_launches_use_a_mock_keychain():
    missing = [f"{path.relative_to(ROOT)} lacks {flag}" for path in raw_launchers() for flag in FLAGS
               if flag not in path.read_text()]
    assert not missing, "\n".join(missing)


def test_the_check_sees_the_launchers():
    assert list(raw_launchers()), "no raw Chrome launch found: the marker changed, so this check checks nothing"
