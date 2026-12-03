"""P2: a real browser signs in to the new view (meta "ui": "next") as test_signin_browser.py does to classic's shell.

Same harness (tests/signin_browser.mjs: headless Chrome, --use-mock-keychain, a gate that refuses anything but the
test servers). Never run on the M5 Max: each Chrome launch there asks Chang's Keychain. Over HTTP: test_p2_live_safe.py.
"""
import json

import pytest
from r16_serve import still_running
from test_signin import OWNER, _configure, world  # noqa: F401
from test_signin_browser import _drive
from test_signin_matrix import EDITOR, PRIVATE, STRANGER, _setup

from agent_annotate import proto_data


def _next(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(proto_data, "POOLED", set())  # built in the test's sandbox, not a worker process
    still_running(monkeypatch.setattr)  # Running's own read asks Orca and the other Macs
    meta = world["pages"]["proj"]["dir"] / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
    page = world["pages"]["proj"]
    return f"https://{page['host']}/annotate/proj/page/", page


@pytest.mark.parametrize("world", ["tls"], indirect=True)
def test_google_sign_in_opens_the_new_view_on_desk_and_phone_and_a_stranger_sees_nothing(world, monkeypatch):  # noqa: F811
    _configure(monkeypatch)
    _setup(world)
    home, _ = _next(world, monkeypatch)
    world["google"]["accounts"] = [EDITOR, EDITOR, STRANGER]  # who picks themself in Google's chooser, per visit
    seen = _drive(world, [{"name": "desk", "device": "desk", "url": home}, {"name": "phone", "device": "phone", "url": home},
                          {"name": "stranger", "device": "desk", "url": home}])
    for device in ("desk", "phone"):
        first = seen[device]["first"]
        assert first["who"] == EDITOR and first["tabs"] > 0, first  # signed in, and the new view drew its tabs
        assert first["href"] == home, first["href"]
    stranger = seen["stranger"]["first"]
    assert "This page is not shared with you." in stranger["text"] and not stranger["tabs"] and PRIVATE not in stranger["text"]
    assert world["google"]["accounts"] == []  # each fresh jar signed in once


@pytest.mark.parametrize("world", ["tls"], indirect=True)
def test_a_review_link_opens_the_new_view_without_google(world, monkeypatch):  # noqa: F811
    _configure(monkeypatch)
    _setup(world)
    home, page = _next(world, monkeypatch)
    world["google"]["accounts"] = [OWNER]  # must stay unasked
    seen = _drive(world, [{"name": "link", "device": "phone", "url": f"{home}#review={page['key']}"},
                          {"name": "wrong", "device": "desk", "url": f"{home}#review=not-the-key"}])
    first = seen["link"]["first"]
    assert first["who"].startswith("reviewer:") and first["tabs"] > 0, first
    assert "review=" not in first["href"]  # the key leaves the address bar
    wrong = seen["wrong"]["first"]
    assert "This review link is invalid or expired." in wrong["text"] and not wrong["tabs"] and "review=" not in wrong["href"]
    assert world["google"]["accounts"] == [OWNER]
