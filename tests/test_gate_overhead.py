"""scripts/gate_overhead.py --budget: passes 2.40.1's own numbers, fails a step that adds cost."""

import copy
import importlib.util
import json
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("gate_overhead", _ROOT / "scripts" / "gate_overhead.py")
gate = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gate)


def test_budget_gate_passes_baseline_and_fails_added_cost(tmp_path, capsys):
    base = json.loads((_ROOT / "bench" / "budget-2.40.1.json").read_text())
    for r in base:  # G1 is 2.40.2's guide (625 tokens, 397 words); 2.40.1's read 699
        r["measured"]["session_start"].update(tokens=625, skill_words=397)
    new = tmp_path / "new.json"
    new.write_text(json.dumps(base))
    assert gate.main(["--budget", str(new)]) == 0

    worse = copy.deepcopy(base)
    m = next(r for r in worse if r["answers"] == 3)["measured"]
    m["session_start"]["skill_words"] = gate.TODAY["guide_words"] + 1
    m["read_one_round"]["tokens"] += 1
    m["small_round"]["commands"] = 4
    new.write_text(json.dumps(worse))
    capsys.readouterr()
    assert gate.main(["--budget", str(new)]) == 1
    fails = [line for line in capsys.readouterr().out.splitlines() if line.startswith("FAIL")]
    assert len(fails) == 3
    assert any("guide words" in f for f in fails) and any("commands per small round" in f for f in fails)
