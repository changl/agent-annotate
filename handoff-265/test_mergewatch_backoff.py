"""Backoff test for the mergewatch patch. Run from a scratch copy of fld-uat whose uat/mergewatch.py is the patch:
python3 -I -m pytest -q tests/test_mergewatch_backoff.py   (copied into that tests/ folder)"""
from uat import mergewatch

BLOCKED = {'ok': True, 'merge_processed': False, 'verdict': 'blocked', 'retryable': True}


def test_a_checked_but_unprocessed_commit_waits_longer_each_time(monkeypatch):
    monkeypatch.setattr(mergewatch, 'status', lambda: {'hold': False, 'staging_lock_held': False})
    monkeypatch.setattr(mergewatch, 'repo_result', lambda result, name, commit: result)
    jobs, states, obs = [], {}, {'fld-main': ('c1', {'commit': 'c1', 'ref': 'main'})}

    def invoke(path, body=None):
        if body is not None:
            jobs.append(path)
            return f'job{len(jobs)}'
        return {'type': 'CompletedJob', 'result': BLOCKED}

    t = 1000.0
    for i in range(mergewatch.FREE_RETRIES + 1):  # the first run, then 3 immediate retries (staging lag)
        mergewatch.tick_batch(states, obs, True, invoke, now=t)
        assert len(jobs) == i + 1
    mergewatch.tick_batch(states, obs, True, invoke, now=t + 300)  # 4th blocked result: waits 10 min
    assert len(jobs) == 4 and states['fld-main']['pending']['not_before'] == t + 300 + 600
    mergewatch.tick_batch(states, obs, True, invoke, now=t + 600)
    assert len(jobs) == 4
    mergewatch.tick_batch(states, obs, True, invoke, now=t + 901)  # due: runs again
    assert len(jobs) == 5
    mergewatch.tick_batch(states, obs, True, invoke, now=t + 1200)  # next wait is 20 min
    assert states['fld-main']['pending']['not_before'] == t + 1200 + 1200
    # a new commit does not inherit the wait
    obs2 = {'fld-main': ('c2', {'commit': 'c2', 'ref': 'main'})}
    mergewatch.tick_batch(states, obs2, True, invoke, now=t + 1300)
    assert len(jobs) == 6 and 'not_before' not in states['fld-main']['pending']


def test_a_new_commit_does_not_inherit_hard_failures(monkeypatch):
    monkeypatch.setattr(mergewatch, 'status', lambda: {'hold': False, 'staging_lock_held': False})
    monkeypatch.setattr(mergewatch, 'repo_result', lambda result, name, commit: result)
    jobs, states = [], {}

    def invoke(path, body=None):
        if body is not None:
            jobs.append(path)
            return f'job{len(jobs)}'
        return {'type': 'CompletedJob', 'result': {'ok': False, 'merge_processed': False}}

    obs1 = {'fld-main': ('c1', {'commit': 'c1', 'ref': 'main'})}
    obs2 = {'fld-main': ('c2', {'commit': 'c2', 'ref': 'main'})}
    mergewatch.tick_batch(states, obs1, True, invoke, now=0)   # c1 runs
    mergewatch.tick_batch(states, obs2, True, invoke, now=60)  # c1 failed once; c2 arrives and runs
    assert states['fld-main']['pending']['retries'] == 0 and len(jobs) == 2
    mergewatch.tick_batch(states, obs2, True, invoke, now=120)  # c2's first failure: retried, not blocked
    assert states['fld-main'].get('blocked') is None and len(jobs) == 3
