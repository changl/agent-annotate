"""Browser tests are opt-in (conftest.py): without ANNOTATE_BROWSER_TESTS=1 nothing starts Chrome, on the M5 Max or anywhere."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = ("tests/proto/test_r18.py", "tests/proto/test_fix16_media.py", "tests/proto/test_r16_fix.py", "tests/proto/test_fix19_media.py",
         "tests/proto/test_chrome_flags.py", "tests/test_signin_browser.py", "tests/test_backend_review_fixes.py")


def _pytest(*args):
    env = {k: v for k, v in os.environ.items() if k != "ANNOTATE_BROWSER_TESTS"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args, *FILES],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def test_by_default_every_browser_test_skips_before_it_starts():
    run = _pytest("-m", "browser", "-rs")
    summary = run.stdout.strip().splitlines()[-1]
    assert run.returncode == 0 and "skipped" in summary, run.stdout
    assert not any(word in summary for word in ("passed", "failed", "error")), summary
    assert run.stdout.count("set ANNOTATE_BROWSER_TESTS=1") >= 1


def test_the_check_marks_tests_that_launch_and_leaves_the_rest():
    marked = set(_pytest("--collect-only", "-m", "browser").stdout.split())
    unmarked = set(_pytest("--collect-only", "-m", "not browser").stdout.split())
    assert {"tests/proto/test_r18.py::test_phone_has_no_sideways_scroll",  # its module fixture runs a .mjs
            "tests/proto/test_r16_fix.py::test_phone_390_keeps_note_and_no_bar",  # a fixture imported from another module
            "tests/proto/test_fix16_media.py::test_code_block_gets_copy_and_diagram_becomes_a_numbered_figure",  # a helper
            "tests/proto/test_fix19_media.py::test_questions_keys_each_picture_by_its_place",  # a helper imported in the test
            "tests/test_signin_browser.py::test_copy_link_gives_a_link_that_opens_without_google[tls]",
            "tests/test_backend_review_fixes.py::test_be1_proof_images_still_render_in_img"} <= marked
    assert {"tests/proto/test_r18.py::test_board_ids_match_the_main_page_rule",
            "tests/proto/test_chrome_flags.py::test_every_chrome_launch_uses_a_mock_keychain"} <= unmarked


def test_a_launch_the_check_missed_fails_before_chrome_starts(monkeypatch):
    monkeypatch.delenv("ANNOTATE_BROWSER_TESTS", raising=False)
    runner = "missing" + ".mjs"  # split, or the collection check would mark this test and skip it
    for command in (["node", runner], ["/opt/google/chrome/google-chrome", "--headless=new"]):
        with pytest.raises(pytest.fail.Exception, match="starts a browser"):
            subprocess.run(command)
