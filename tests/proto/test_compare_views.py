"""scripts/compare_views.py: its counting (tally, table) and its masking, without a browser."""

import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("compare_views", Path(__file__).resolve().parents[2] / "scripts" / "compare_views.py")
cv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cv)


def _log(sent_ms=9000, extra=()):
    return {"events": [{"d": 0, "type": "wheel", "dy": 100}, {"d": 0, "type": "wheel", "dy": -100}, {"d": 0, "type": "click"},
                       {"d": 1, "type": "click"}, *[{"d": 1, "type": "key"}] * 3, {"d": 1, "type": "click"},
                       {"d": "send", "type": "click"}, {"d": "send", "type": "click"}, *extra],
            "answered_ms": [1500, 4250], "sent_ms": sent_ms, "loads": 1}


def test_tally_counts_each_input_once_against_its_decision():
    got = cv.tally(_log(), 2)
    assert got["per"] == [{"clicks": 1, "keys": 0, "scroll_px": 200, "loads": 0, "seconds": 1.5},
                          {"clicks": 2, "keys": 3, "scroll_px": 0, "loads": 0, "seconds": 4.25}]
    assert got["send"] == {"clicks": 2, "keys": 0, "scroll_px": 0, "loads": 0, "seconds": 9.0}
    assert got["total"] == {"clicks": 5, "keys": 3, "scroll_px": 200, "loads": 1, "seconds": 9.0}


def test_table_takes_medians_and_the_new_to_classic_ratio(tmp_path):
    (tmp_path / "results").mkdir()
    (tmp_path / "plan.json").write_text(json.dumps([{"id": "a", "kind": "choice"}, {"id": "b", "kind": "text"}]))
    for name, log in {"classic-1": _log(9000), "classic-2": _log(11000), "classic-3": _log(10000),
                      "next-1": _log(5000, [{"d": "send", "type": "click"}]), "next-2": {"error": "timed out"}}.items():
        (tmp_path / "results" / f"{name}.json").write_text(json.dumps(log))
    md = cv.table(tmp_path)
    assert "Runs that finished: classic 3, new view 1." in md
    assert "| clicks | 5 | 6 | 1.20 |" in md and "| seconds | 10.0 | 5.0 | 0.50 |" in md and "| keys | 3 | 3 | 1.00 |" in md
    assert "| 2 | b | text | 2 / 2 | 3 / 3 | 0 / 0 | 4.25 / 4.25 |" in md


def test_masking_keeps_the_layout_and_ids_and_swaps_names():
    html = '<section data-anchor-id="s:ask-jack"><h2>Ask Jack</h2><p>Mail jack@corp.test &amp; call 555 1201</p><img src="assets/x.png" alt="Jack"></section>'
    got = cv.mask_html(html, [("Jack", "Sam")])
    assert got.startswith('<section data-anchor-id="s:ask-sam"><h2>') and '<img src="#" alt="">' in got
    words = [w for w in __import__("re").split(r"<[^>]+>", got) if w]
    assert [len(w) for w in words] == [len("Ask Jack"), len("Mail jack@corp.test &amp; call 555 1201")]
    assert "jack" not in got.lower().replace("s:ask-sam", "") and "1201" not in got and "&amp;" in got
