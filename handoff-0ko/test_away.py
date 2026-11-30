"""agent-annotate-0ko: an away M1Max16 is skipped; still away after 3 h fails one run per absence.
usage: test_away.py PATH/cleanup_hourly.py"""
import datetime
import importlib.util
import sys
import tempfile
import unittest.mock
from pathlib import Path

spec = importlib.util.spec_from_file_location('hourly', Path(sys.argv[1]))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

# the real worktree_prune failure while only the M1Max16 is away (main appends the RuntimeError text)
prune = {'outcome': 'error', 'errors': ['RuntimeError: prune_failed:M1Max16'],
         'macs': {'M1Max16': {'error': 'ssh: connect to host 100.89.245.31 port 22: Operation timed out'},
                  'M5Max': {'r': {'rc': 0}}, 'M1Max': {'r': {'rc': 0}}}}
assert h.away_only(prune, ['M1Max16'])
assert not h.away_only({'errors': ['RuntimeError: prune_failed:M1Max16,M1Max']}, ['M1Max16'])  # the local Mac failed too

probe = {}  # mac -> what a fresh ssh probe finds: 'away', 'hang' (timeout), default answers


def ssh(argv, **kwargs):
    mac = next(m for m, a in h.SSH.items() if a[-1] in argv)
    if probe.get(mac) == 'hang':
        raise h.subprocess.TimeoutExpired(argv, kwargs['timeout'])
    if probe.get(mac) == 'away':
        return h.subprocess.CompletedProcess(argv, 255, '', 'ssh: connect to host 100.89.245.31 port 22: Operation timed out')
    if probe.get(mac) == 'config':  # a local ssh error: exits 255 without contacting the host
        return h.subprocess.CompletedProcess(argv, 255, '', '/Users/x/.ssh/config: line 3: Bad configuration option: foo')
    return h.subprocess.CompletedProcess(argv, 0, '', '')


with tempfile.TemporaryDirectory(prefix='fld-hourly-away-') as temporary, \
        unittest.mock.patch.object(h, 'AWAY_SINCE', Path(temporary) / 'away-since.json'), \
        unittest.mock.patch.object(h.subprocess, 'run', ssh):
    t0 = datetime.datetime(2026, 11, 30, 0, 15, tzinfo=datetime.timezone.utc)

    def hour(n, away, probe_away=(), probe_hang=(), probe_config=()):
        h.AWAY.clear()
        h.AWAY.update({m: True for m in away})
        probe.clear()
        probe.update({m: 'away' for m in probe_away})
        probe.update({m: 'hang' for m in probe_hang})
        probe.update({m: 'config' for m in probe_config})
        receipt = {'steps': {}}
        h.save_away(h.away_alert(receipt, t0 + datetime.timedelta(hours=n)))
        return 'mac_away' in receipt['steps']

    assert 'M1Max16' in h.AWAY_OK
    assert [hour(n, ['M1Max16']) for n in range(5)] == [False, False, False, True, False]  # 3 h: once
    assert not hour(5, ['M5Max', 'M1Max16'])
    assert [hour(n, ['M5Max']) for n in range(6, 12)] == [False] * 6  # the laptop never alerts
    assert not hour(12, [])  # ssh answers again: the absence ends
    assert [hour(n, ['M1Max16']) for n in range(13, 15)] == [False, False]
    assert not hour(15, [], probe_away=['M1Max16'])  # no step failed, but the probe finds it still away: clock kept
    assert hour(16, ['M1Max16'])  # 3 h since 13:15, not since 15:15
    assert not hour(17, [], probe_hang=['M1Max16'])  # a hung probe proves nothing: the absence (alerted) goes on
    assert 'M1Max16' in h.json.loads(h.AWAY_SINCE.read_text())
    assert not hour(17.5, ['M1Max16'])  # same absence: no second alert
    assert not hour(17.7, [], probe_config=['M1Max16'])  # a local ssh error is unknown too: the absence goes on
    assert 'M1Max16' in h.json.loads(h.AWAY_SINCE.read_text())
    # a run that dies after deciding to alert but before saving alerts again next hour
    receipt = {'steps': {}}
    h.AWAY.clear()
    h.AWAY.update({'M1Max16': True})
    h.away_alert(receipt, t0 + datetime.timedelta(hours=17))  # not saved
    assert not hour(18, ['M1Max16'])  # saved state from hour 16 already says alerted
    assert '-o ConnectTimeout=10' in ' '.join(h.SSH['M1Max16'])
    assert '-o ConnectTimeout=10' in ' '.join(h.REMOTE['M1Max16'])
print('PASS: away M1Max16 skipped (real prune error), alerts once per absence after 3 h; clock ends only when ssh answers')
