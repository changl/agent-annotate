import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "perf_check", Path(__file__).parents[1] / "scripts" / "windmill" / "perf_check.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

NORMAL = {"vm_cores": 0.3, "bash_start_max_s": 3.0, "nativets_start_max_s": 2.0}


def test_normal_numbers_raise_nothing():
    assert pc.problems_of(NORMAL, [], [("f/rebex_image/host_step", "2")]) == {}


def test_each_limit_names_its_problem():
    got = pc.problems_of({**NORMAL, "vm_cores": 0.9, "bash_start_max_s": 31.0, "nativets_start_max_s": None},
                         [("f/uat/on_merge", "288")], [("f/rebex_image/host_step", "4"), ("f/host/step", "3")])
    assert sorted(got) == ["windmill:cpu", "windmill:repeat:f/uat/on_merge", "windmill:start:bash",
                           "windmill:start:nativets", "windmill:waits"]
    assert "0.90 cores" in got["windmill:cpu"] and "7 jobs" in got["windmill:waits"]
