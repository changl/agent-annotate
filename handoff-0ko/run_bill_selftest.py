"""Run bill_alerts.py's selftest with a stub wmill module (as its own __main__ comment says). usage: run_bill_selftest.py FILE"""
import runpy
import sys
import types

sys.modules['wmill'] = types.ModuleType('wmill')
runpy.run_path(sys.argv[1], run_name='__main__')
