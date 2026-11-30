import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "perf_check", Path(__file__).parents[1] / "scripts" / "windmill" / "perf_check.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

NORMAL = {"vm_cores": 0.3, "bash_start_max_s": 3.0, "nativets_start_max_s": 2.0}


def test_normal_numbers_raise_nothing():
    assert pc.problems_of(NORMAL, [], [("f/rebex_image/host_step", "2", "2")]) == {}


def test_each_limit_names_its_problem():
    got = pc.problems_of({**NORMAL, "vm_cores": 0.9, "bash_start_max_s": 31.0, "nativets_start_max_s": None},
                         [("f/uat/on_merge", "288"), ("f/uat/on_merge", "49")],
                         [("f/rebex_image/host_step", "4", "7"), ("f/host/step", "3", "7")])
    assert sorted(got) == ["windmill:cpu", "windmill:repeat:f/uat/on_merge", "windmill:start:bash",
                           "windmill:start:nativets", "windmill:waits"]
    assert "0.90 cores" in got["windmill:cpu"] and "7 jobs" in got["windmill:waits"]
    assert "288 times" in got["windmill:repeat:f/uat/on_merge"]  # the largest group wins


def test_waits_count_paths_beyond_the_five_shown():
    shown = [(f"f/p{i}", "1", "6") for i in range(5)]  # six paths late once each; SQL total 6
    assert "6 jobs" in pc.problems_of(NORMAL, [], shown)["windmill:waits"]
