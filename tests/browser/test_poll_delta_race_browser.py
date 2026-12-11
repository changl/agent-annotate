"""xbbv, review of 3c23b3a: a reply posted while the first body is printed shows after Refresh."""
import json
import threading
from urllib.parse import urlsplit

from playwright import sync_api
from single_page import CHROME
from test_fix_ui_shell import MANUAL_REVIEW_POLL
from test_keep_drafts import _directory
from test_poll_delta_race import post_reply, wait_for_print

from agent_annotate import sync_server


def test_reply_visible_on_refresh_during_first_background_print(tmp_path, monkeypatch):
    directory = _directory(tmp_path)
    path = directory / "comments.json"
    store = json.loads(path.read_bytes())
    card = store["anchors"]["s:checks:p1"][0]
    assert card["id"] == "reply-card"
    card["agent_snapshot"] = {"id": card["id"]}
    path.write_text(json.dumps(store))
    entered = threading.Event()
    release = threading.Event()
    real_parts = sync_server._store_parts

    def gated_parts(store):
        entered.set()
        assert release.wait(15)
        return real_parts(store)

    monkeypatch.setattr(sync_server, "_store_parts", gated_parts)
    handler = sync_server.make_handler(directory, slug="review", bus_dir=tmp_path / "bus",
                                       skill_dir=sync_server.WEB_DIR, local_author="reviewer@example.test")
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{httpd.server_address[1]}"

    def store_response(r):
        return urlsplit(r.url).path == "/comments.json" and "view=page" in r.url

    try:
        with sync_api.sync_playwright() as runner:  # the suite's shared driver (conftest)
            browser = runner.chromium.launch(headless=True, executable_path=str(CHROME))
            tab = browser.new_page()
            tab.add_init_script(MANUAL_REVIEW_POLL)
            with tab.expect_response(store_response, timeout=5000) as first:
                assert tab.goto(origin + "/#view=review", wait_until="domcontentloaded").ok
            tab.wait_for_function("Boolean(window.AnnotateDocs?.findComment('reply-card'))")
            assert first.value.status == 200 and entered.wait(5)
            post_reply(httpd, "reply-card", "Reply while printing")
            release.set()
            wait_for_print(httpd, first.value.headers["etag"])

            with tab.expect_response(store_response) as delta:
                tab.evaluate("() => AnnotateDocs.reload()")
            assert delta.value.status == 226
            for _ in range(3):  # the page sends its new mark after the first changed read
                with tab.expect_response(store_response) as unchanged:
                    tab.evaluate("() => AnnotateDocs.reload()")
                if unchanged.value.status == 304:
                    break
            assert unchanged.value.status == 304
            shown, full = tab.evaluate("""async () => {
                const full = await (await fetch('./comments.json?view=page',{cache:'no-store'})).json();
                return [AnnotateDocs.findComment('reply-card').replies,
                    full.anchors['s:checks:p1'].find(c => c.id === 'reply-card').replies];
            }""")
            assert shown == full, (shown, full, delta.value.text())
            browser.close()
    finally:
        release.set()
        httpd.shutdown()
        httpd.server_close()
