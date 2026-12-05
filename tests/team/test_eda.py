"""Scoreboard, evidence binding, and executable FIFO regression."""
import copy
import shutil
import unittest
from unittest.mock import patch

from rdl_testbridge.team import eda


class PlanTests(unittest.TestCase):
    def test_plan_is_portable_and_complete(self):
        manifest = eda.plan("boundary", "faulty")
        self.assertIn("-DFAULT_FULL_SWAP", manifest["commands"][0])
        self.assertEqual(manifest["commands"][1], ["vvp", "sim.vvp", "+suite=boundary"])
        self.assertEqual(set(manifest["input_hashes"]), set(eda.SOURCES))
        self.assertTrue(all(len(digest) == 64 for digest in manifest["input_hashes"].values()))

    def test_unknown_inputs_are_rejected(self):
        for suite, variant in (("new suite", "reference"), ("reset", "new variant")):
            with self.subTest(suite=suite, variant=variant), self.assertRaises(ValueError):
                eda.plan(suite, variant)

    def test_modified_plan_rejected_before_process_spawn(self):
        original = eda.plan("boundary", "reference")
        for field in ("input_hashes", "commands", "suite"):
            with self.subTest(field=field):
                modified = copy.deepcopy(original)
                modified[field] = "changed"
                with patch("rdl_testbridge.team.eda.subprocess.run") as launch:
                    result = eda.run("boundary", "reference", expected_plan=modified)
                self.assertEqual(result["verdict"], "ERROR")
                self.assertEqual(result["evidence"]["stages"], [])
                launch.assert_not_called()

    def test_missing_tool_is_an_execution_error(self):
        with patch("rdl_testbridge.team.eda.subprocess.run", side_effect=FileNotFoundError("missing iverilog")):
            result = eda.run("reset", "reference")
        self.assertEqual(result["verdict"], "ERROR")
        self.assertIn("missing iverilog", result["evidence"]["error"])

    def test_incomplete_summary_cannot_pass(self):
        for output in ("", "RESULT suite=reset checks=2 errors=0", "RESULT suite=reset checks=7 errors=1",
                       "RESULT suite=reset checks=7 errors=0\nRESULT suite=reset checks=7 errors=0"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                eda.parse_summary(output, "reset")


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus Verilog")
class SimulationTests(unittest.TestCase):
    def test_full_matrix(self):
        for suite in eda.SUITES:
            for variant in eda.VARIANTS:
                with self.subTest(suite=suite, variant=variant):
                    result = eda.run(suite, variant, expected_plan=eda.plan(suite, variant))
                    failure = (suite, variant) == ("boundary", "faulty")
                    self.assertEqual(result["verdict"], "FAIL" if failure else "PASS", result)
                    self.assertEqual(result["evidence"]["errors"], 6 if failure else 0)
                    self.assertEqual(len(result["evidence"]["stages"]), 2)
                    if failure:
                        first = result["evidence"]["mismatches"][0]
                        self.assertIn("step=8", first)
                        self.assertIn("expected_count=4 actual_count=3", first)
