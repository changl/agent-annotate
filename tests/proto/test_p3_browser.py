"""P3 in system Chrome: every tab of another project's page fits a phone. Launches Chrome: M1 Max 16 and CI only, never the M5 Max."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_p3_any_project import _shop, _still
from test_r18 import CHROME, _port


def test_every_tab_of_another_projects_page_fits_a_phone(tmp_path, monkeypatch, register):
    """390 px, light, in a 390px iframe: no sideways scroll and no unread tab."""
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_serve import start
    page, _ = _shop(tmp_path, register)
    _still(monkeypatch)
    httpd = start(page, _port(), tmp_path)
    try:
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        res = subprocess.run(["node", str(Path(__file__).parent / "p3_browser.mjs"), base, "check"], capture_output=True, text=True,
                             timeout=300, env={**os.environ, "CHROME": str(CHROME)})
    finally:
        httpd.shutdown()
        httpd.server_close()
    got = json.loads(res.stdout.strip().splitlines()[-1])
    assert "error" not in got, got.get("error")
    assert len(got) == 6
    for tab, v in got.items():
        assert v["scrollW"] <= v["clientW"] == 390 and not v["unread"] and v["words"] > 3, (tab, v)
