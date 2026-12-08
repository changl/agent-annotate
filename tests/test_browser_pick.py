"""The test browser picker prefers any installed headless shell to Google Chrome; it launches nothing."""
import browser_pick
import pytest


def _shell(root, revision):
    path = root / f"chromium_headless_shell-{revision}/chrome-headless-shell-mac-arm64/chrome-headless-shell"
    path.parent.mkdir(parents=True)
    path.write_text("")
    return path


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("ANNOTATE_TEST_BROWSER", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    monkeypatch.setattr(browser_pick, "_revision", lambda: "1255")
    return tmp_path


def test_exact_revision_wins(root):
    _shell(root, "1243")
    exact = _shell(root, "1255")
    _shell(root, "1300")
    assert browser_pick.pick_browser() == exact


def test_only_older_revisions_use_the_newest(root):
    _shell(root, "1228")
    newest = _shell(root, "1243")
    (root / "chromium_headless_shell-old").mkdir()  # not a revision: ignored
    assert browser_pick.pick_browser() == newest


def test_no_shell_returns_none(root):
    (root / "chromium-1255").mkdir()  # the full Chromium is not the shell
    assert browser_pick.pick_browser() is None


def test_override_wins(root, monkeypatch):
    _shell(root, "1255")
    monkeypatch.setenv("ANNOTATE_TEST_BROWSER", "/opt/some/chrome")
    assert str(browser_pick.pick_browser()) == "/opt/some/chrome"
