"""Tests for slice B: bench/bench.py and bin/cartographer.

The core (slice A) may not be merged yet. Bench shape tests skip
cleanly when the core is absent; CLI tests assert either success
(core present) or a clean refusal (exit 1, stderr) — never a crash
traceback presented as output, and never fabricated numbers.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH_PATH = os.path.join(REPO_ROOT, "bench", "bench.py")
CLI_PATH = os.path.join(REPO_ROOT, "bin", "cartographer")

if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

try:
    import cartographer.core  # noqa: F401
    CORE_PRESENT = True
except Exception:
    CORE_PRESENT = False


def load_bench():
    spec = importlib.util.spec_from_file_location("bench_under_test", BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args):
    return subprocess.run(
        [sys.executable, CLI_PATH, *args],
        capture_output=True, text=True, cwd=REPO_ROOT, timeout=120,
    )


class BenchShapeTest(unittest.TestCase):
    @unittest.skipUnless(CORE_PRESENT, "core (slice A) not present yet")
    def test_run_shape(self):
        bench = load_bench()
        results = bench.run()
        # JSON-able, round-trips.
        self.assertEqual(json.loads(json.dumps(results)), results)
        self.assertEqual(results["ticks"], 200)
        self.assertEqual(results["seeds"], [1, 2, 3, 4, 5])
        scenarios = results["scenarios"]
        self.assertEqual(len(scenarios), 6)  # 3 churns x 2 budgets
        seen = {(s["churn"], s["explorer_budget"]) for s in scenarios}
        self.assertEqual(
            seen,
            {(c, b) for c in (0.0, 0.02, 0.08) for b in (0, 2)},
        )
        for s in scenarios:
            self.assertEqual(s["ticks"], 200)
            self.assertEqual(s["seeds"], [1, 2, 3, 4, 5])
            for side in ("cartographer", "static"):
                for key in ("coverage", "accuracy", "phantom", "probes"):
                    self.assertIn(key, s[side])
                    self.assertIsInstance(s[side][key], (int, float))
                self.assertGreaterEqual(s[side]["coverage"], 0.0)
                self.assertLessEqual(s[side]["coverage"], 1.0)
                self.assertGreaterEqual(s[side]["accuracy"], 0.0)
                self.assertLessEqual(s[side]["accuracy"], 1.0)
            # Static docs never probe; budget 0 means no probes at all.
            self.assertEqual(s["static"]["probes"], 0)
            if s["explorer_budget"] == 0:
                self.assertEqual(s["cartographer"]["probes"], 0)

    @unittest.skipIf(CORE_PRESENT, "core present; refusal path not taken")
    def test_run_refuses_without_core(self):
        bench = load_bench()
        with self.assertRaises(RuntimeError):
            bench.run()


class CliTest(unittest.TestCase):
    def test_usage_error_exit_2(self):
        for args in ((), ("nope",), ("demo", "extra")):
            proc = run_cli(*args)
            self.assertEqual(proc.returncode, 2, args)
            self.assertIn("usage", proc.stderr.lower())

    def test_demo_exit_0_or_clean_refusal(self):
        proc = run_cli("demo")
        if CORE_PRESENT:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("cartographer", proc.stdout)
            self.assertIn("static", proc.stdout)
        else:
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(proc.stderr.strip())
            self.assertNotIn("Traceback", proc.stderr)

    def test_map_exit_0_or_clean_refusal(self):
        proc = run_cli("map")
        if CORE_PRESENT:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            snapshot = json.loads(proc.stdout)
            for key in ("entries", "unknown", "dead", "probes"):
                self.assertIn(key, snapshot)
        else:
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(proc.stderr.strip())
            self.assertNotIn("Traceback", proc.stderr)

    def test_cli_is_executable(self):
        self.assertTrue(os.access(CLI_PATH, os.X_OK),
                        "bin/cartographer must be executable")


if __name__ == "__main__":
    unittest.main()
