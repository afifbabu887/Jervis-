"""Lightweight pytest-compatible tests (also runnable via python -m unittest)."""
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from python.schema import parse_decision, SchemaError
from python.guardrails import PolicyEngine, InterruptController
from python.key_pool import KeyPool
from python.telemetry import Telemetry
from python import task_runner as tr

class TestSchema(unittest.TestCase):
    def test_valid(self):
        d = parse_decision({"thought":"t","action":"tap","coordinates":[10,20],
                            "confidence":0.9,"risk_level":"safe","done":False})
        self.assertEqual(d.action, "tap"); self.assertEqual(d.coordinates, (10, 20))

    def test_bad_action(self):
        with self.assertRaises(SchemaError):
            parse_decision({"thought":"t","action":"hack","confidence":0.5})

    def test_confidence_range(self):
        with self.assertRaises(SchemaError):
            parse_decision({"thought":"t","action":"tap","confidence":2.0})

class TestPolicy(unittest.TestCase):
    def test_irreversible_gate(self):
        p = PolicyEngine(dry_run=True, allow_irreversible=False)
        d = parse_decision({"thought":"pay","action":"tap","confidence":0.9,
                            "risk_level":"irreversible"})
        self.assertEqual(p.classify(d), "gate")

    def test_low_confidence_abort(self):
        p = PolicyEngine(dry_run=True)
        d = parse_decision({"thought":"x","action":"tap","confidence":0.1})
        self.assertEqual(p.classify(d), "abort")

    def test_hint_escalation(self):
        p = PolicyEngine(dry_run=True)
        d = parse_decision({"thought":"submit OTP","action":"tap","confidence":0.9})
        self.assertEqual(d.risk_level, "safe")  # initial
        self.assertEqual(p.classify(d), "gate")
        self.assertEqual(d.risk_level, "irreversible")  # escalated

class TestKeyPool(unittest.TestCase):
    def test_rotation_and_cooldown(self):
        pool = KeyPool([
            {"provider":"p","key_id":"k1","value":"a"},
            {"provider":"p","key_id":"k2","value":"b"},
        ])
        k1 = pool.next_key(); k2 = pool.next_key()
        self.assertNotEqual(k1.key_id, k2.key_id)
        pool.report_failure(k1, "429")
        # k1 cooling, next must be k2 or None
        nxt = pool.next_key()
        self.assertTrue(nxt is None or nxt.key_id == "k2")

class TestInterrupt(unittest.TestCase):
    def test_file_flag(self):
        with tempfile.TemporaryDirectory() as td:
            flag = os.path.join(td, "flag")
            ic = InterruptController(flag_path=flag, local_file=os.path.join(td, "loc"))
            self.assertFalse(ic.should_stop())
            open(flag, "w").write(json.dumps({"reason":"test"}))
            self.assertTrue(ic.should_stop())
            self.assertEqual(ic.reason, "test")

class TestRunnerDryRun(unittest.TestCase):
    def test_dry_run_completes(self):
        with tempfile.TemporaryDirectory() as td:
            rc = tr.main(["--goal","test dry run","--db",os.path.join(td,"t.db")])
            self.assertEqual(rc, 0)

class TestTelemetry(unittest.TestCase):
    def test_writes(self):
        with tempfile.TemporaryDirectory() as td:
            t = Telemetry(os.path.join(td, "x.db"))
            t.start_session("s1", "goal")
            t.log_step("s1", 0, "OBSERVE")
            t.end_session("s1", "done")

if __name__ == "__main__":
    unittest.main(verbosity=2)
