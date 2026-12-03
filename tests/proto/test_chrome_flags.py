"""Every Chrome these tests start runs without the login keychain: with HOME in a tmp dir, macOS otherwise puts a
Keychain Not Found dialog on the reviewer's screen (Chang, 2026-12-02)."""
import re
from pathlib import Path

HERE = Path(__file__).parent


def test_every_chrome_launch_uses_a_mock_keychain():
    launches = []
    for f in sorted(HERE.glob("*.mjs")) + sorted(HERE.glob("*.py")):
        for m in re.finditer(r"(spawn\(CHROME,|\[str\(CHROME\),)[^\n]*", f.read_text()):
            launches.append((f.name, m.group(0)))
    assert len(launches) >= 5, launches
    for name, line in launches:
        assert "--use-mock-keychain" in line and "--password-store=basic" in line, name
