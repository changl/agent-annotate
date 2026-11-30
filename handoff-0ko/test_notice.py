"""job_failed_notice (agent-annotate-0ko patch): one notice per cause while it lasts. usage: test_notice.py FILE"""
import json
import os
import runpy
import sys

ns = runpy.run_path(sys.argv[1])
handle = ns['handle']
g = handle.__globals__
os.environ['WM_WORKSPACE'] = 'chang'
store = {'value': json.dumps({})}
mails, history = [], []  # history: success flags of completed runs, newest last


def api(endpoint, method='GET', data=None):
    if endpoint.startswith('variables/get_value/'):
        return store['value']
    if endpoint.startswith('variables/update/'):
        store['value'] = data['value']
        return 'ok'
    raise AssertionError(endpoint)


def streak(path, started_at):
    n = 0
    for ok in reversed(history):
        if ok:
            break
        n += 1
    return n


g.update(api=api, streak=streak, send_mail=lambda s, b: mails.append((s, b)) or {'ok': True})
clock = [1_000_000.0]
g['time'].time = lambda: clock[0]
timeout16 = {'name': 'RuntimeError', 'message': 'M1Max16: ssh: connect to host 100.89.245.31 port 22: Operation timed out'}
timeout5 = {'name': 'RuntimeError', 'message': 'M5Max: ssh: connect to host 100.64.1.2 port 22: Operation timed out'}


def fail(error, job):
    clock[0] += 3600
    r = handle('chang', job, 'f/fld_ops/cleanup_hourly', False, str(clock[0]), 's', error, completed_at=str(clock[0]))
    history.append(False)
    return r['mailed']


assert [fail(timeout16, f'j{i}') for i in range(5)] == [True, False, False, False, False]  # same cause, 5 runs: one notice
assert fail(timeout5, 'j5')  # another Mac is another cause
assert not fail(dict(timeout16, message=timeout16['message'].replace('100.89.245.31', '100.89.245.32')), 'j6')
history.append(True)  # the job succeeded: causes end
assert fail(timeout16, 'j7')
cause = g['cause']
assert cause(timeout16).startswith('m1max16|RuntimeError|')
# fleet receipts: the local M1Max (fine) comes first; different failing hosts are different causes, times are not
fleet = ("Mac daily update failed: {'status': 'failed', 'checked_at': '%s', 'hosts': [{'host': 'M1Max', 'exit_code': 0}, "
         "{'host': 'm5max', 'exit_code': 0}, {'host': 'm1max16', 'exit_code': %d, 'error': '%s'}]}")
a = cause({'name': 'RuntimeError', 'message': fleet % ('2026-11-27T12:10:41.1+00:00', 255, 'Operation timed out')})
b = cause({'name': 'RuntimeError', 'message': fleet % ('2026-11-28T12:10:07.9+00:00', 255, 'Operation timed out')})
c = cause({'name': 'RuntimeError', 'message': fleet % ('2026-11-28T12:10:07.9+00:00', 1, 'bd failed the smoke test')})
assert a == b and a != c, (a, b, c)
assert a.startswith('m1max16|'), a  # only the failing host names the cause
# a healthy host's report changing (tool 1.2.3 -> 1.2.4) is the same outage
healthy = ("Mac daily update failed: {'hosts': [{'host': 'm5max', 'exit_code': 0, 'report': {'bd': '%s'}}, "
           "{'host': 'm1max16', 'exit_code': 255, 'report': None, 'error': 'Operation timed out'}]}")
assert cause({'name': 'RuntimeError', 'message': healthy % '1.2.3'}) == cause({'name': 'RuntimeError', 'message': healthy % '1.2.4'})
# an away host is not failing; one that alerts is
away = ("Mac daily update failed: {'hosts': [{'host': 'm5max', 'exit_code': 255, 'away': True, 'alert': False}, "
        "{'host': 'm1max16', 'exit_code': 255, 'away': True, 'alert': True}]}")
assert cause({'name': 'RuntimeError', 'message': away}).startswith('m1max16|'), cause({'name': 'RuntimeError', 'message': away})
# the failed component on the same Mac matters (bd vs opencli), its changing detail does not
part = ("Mac daily update failed: {'hosts': [{'host': 'M1Max', 'exit_code': 1, 'error': None, 'report': {'results': ["
        "{'name': '%s', 'status': 'failed', 'detail': '%s'}, {'name': 'uv', 'status': 'updated', 'detail': 'x'}]}}]}")
bd1, bd2, oc = (cause({'name': 'RuntimeError', 'message': part % x}) for x in (('bd', 'exit 2 at 05:01'), ('bd', 'exit 3'), ('opencli', 'exit 2 at 05:01')))
assert bd1 == bd2 != oc, (bd1, bd2, oc)
# another error with a 'hosts' key of another shape counts whole, without raising
assert cause({'name': 'E', 'message': "bad: {'hosts': 3}"}) != cause({'name': 'E', 'message': "bad: {'hosts': 4}"})
assert cause({'name': 'E', 'message': "bad: {'hosts': ['a']}"})
# numeric results, inside and outside a fleet receipt: no TypeError, the whole message counts
for msg in ("x: {'hosts': [{'host': 'a', 'exit_code': 1, 'report': {'results': 3}}]}",
            "Mac daily update failed: {'hosts': [{'host': 'a', 'exit_code': 1, 'report': {'results': 3}}]}",
            "Mac daily update failed: {'hosts': [{'host': 'a', 'exit_code': 1, 'report': {'results': [3]}}]}"):
    assert cause({'name': 'E', 'message': msg})
zero, empty = ("Mac daily update failed: {'hosts': [{'host': 'a', 'exit_code': 1, 'report': {'results': %s}}]}" % r
               for r in ('0', '[]'))
assert cause({'name': 'E', 'message': zero}) != cause({'name': 'E', 'message': empty})  # malformed results is not []
assert cause({'name': 'E', 'message': 'took 490.2 s, job 01a22a44-3bd0-0fcf-14bd-e3f899886b13'}) == \
    cause({'name': 'E', 'message': 'took 512.9 s, job 01a22aa5-e275-f84b-da7f-b3ef807baaf7'})
print('PASS: one notice per cause per Mac while it lasts; a success ends it;', len(mails), 'mails')
