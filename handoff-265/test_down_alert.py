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
sent = []
da.send = lambda subject, body, test: sent.append(subject) or {"status": 202, "x_message_id": "x"}


def run(kinds):
    seq = iter(kinds)
    da.check = lambda url, outside: next(seq)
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
assert len(writes) == 6, writes  # the fail count changes each check, so an outage saves each check as today
state = json.loads(store["f/fld_ops/down_alert_state_live"])
assert state["alerted"] == "down"

# recovery: the first OK sends "back", saves, and stops
out = run([("ok", "HTTP 200")])
assert len(out["checks"]) == 1 and sent[-1] == "FLD live server is back" and writes, (out, sent, writes)
assert not json.loads(store["f/fld_ops/down_alert_state_live"]).get("fails")

# our own network down: no email, state unchanged, keeps checking
out = run([(da.LOCAL, "no route")] * 6)
assert len(out["checks"]) == 6 and writes == [] and sent[-1] == "FLD live server is back"
print("down_alert patch self-test: ok")
