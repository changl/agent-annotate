"""Self-test for the down_alert patch: python3 -I test_down_alert.py <path>/down_alert.py
No network, no Windmill: a fake wmill module and scripted check results. Sleeps are skipped."""
import importlib.util
import json
import sys
import types

writes, store = [], {}
fake = types.ModuleType("wmill")
fake.get_variable = lambda path: store.get(path)
fake.set_variable = lambda path, value: (writes.append(path), store.__setitem__(path, value))
sys.modules["wmill"] = fake

spec = importlib.util.spec_from_file_location("down_alert", sys.argv[1])
da = importlib.util.module_from_spec(spec)
spec.loader.exec_module(da)
da.time.sleep = lambda s: None
sent, sent_at, fail_next = [], [], []
calls = [0]


def fake_send(subject, body, test):
    if fail_next:
        fail_next.pop()
        raise TimeoutError("mail timed out")
    sent.append(subject)
    sent_at.append(calls[0])
    return {"status": 202, "x_message_id": "x"}


da.send = fake_send


def run(kinds):
    seq = iter(kinds)
    calls[0] = 0

    def check(url, outside):
        calls[0] += 1
        return next(seq)
    da.check = check
    writes.clear()
    return da.main()


# healthy: one check, and no write once the stored state already says healthy
out = run([("ok", "HTTP 200")])
assert len(out["checks"]) == 1, out
first_writes = len(writes)
out = run([("ok", "HTTP 200")])
assert len(out["checks"]) == 1 and writes == [], (out, writes)

# an outage: keeps checking every 10 s, alerts after 2 fails, writes only on change
out = run([("down", "HTTP 502")] * 6)
assert len(out["checks"]) == 6 and sent == ["FLD live server is DOWN"], (out, sent)
assert sent_at == [2], sent_at  # the alert goes out on the second failed check
assert len(writes) == 6, writes  # the fail count changes each check, so an outage saves each check as today
state = json.loads(store["f/fld_ops/down_alert_state_live"])
assert state["alerted"] == "down"

# recovery whose mail times out once: keeps checking and retries in this run, then stops
fail_next.append(1)
try:
    run([("ok", "HTTP 200")] * 6)
    raise AssertionError("a failed send must still fail the run")
except RuntimeError:
    pass
assert sent[-1] == "FLD live server is back" and sent_at[-1] == 2, (sent, sent_at)
assert calls[0] == 2, calls  # stopped right after the retry succeeded
assert not json.loads(store["f/fld_ops/down_alert_state_live"]).get("alerted")

# a healthy run after recovery: one check, nothing written
out = run([("ok", "HTTP 200")])
assert len(out["checks"]) == 1 and writes == [], (out, writes)
assert not json.loads(store["f/fld_ops/down_alert_state_live"]).get("fails")

# our own network down: no email, state unchanged, keeps checking
out = run([(da.LOCAL, "no route")] * 6)
assert len(out["checks"]) == 6 and writes == [] and sent[-1] == "FLD live server is back"
print("down_alert patch self-test: ok")
