"""Exercise the durable approval boundary with deterministic planner and EDA adapters."""

import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from rdl_testbridge.team.workflow import DomainError, Workbench


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.tools = Path(self.directory.name) / "bin"
        self.tools.mkdir()
        for name in ("iverilog", "vvp"):
            binary = self.tools / name
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o700)
        self.enterContext(patch.dict(os.environ, {"PATH": str(self.tools) + os.pathsep + os.environ["PATH"]}))
        self.database = Path(self.directory.name) / "runs.sqlite3"
        self.workbench = Workbench(self.database)
        self.proposal = {
            "suite": "boundary", "tool": "simulate_fifo", "notes": "Check flags",
            "citations": [{"source": "fifo-spec", "text": "Full at capacity"}],
            "model_mode": "local", "inference": {"model": "fixture", "prompt_tokens": 25},
        }
        self.plan = {
            "suite": "boundary", "variant": "reference", "tool": "Icarus Verilog",
            "commands": [["iverilog", "tb.sv"], ["vvp", "sim.vvp"]],
            "expected": "Check flags", "expected_checks": 13, "input_hashes": {"tb.sv": "a" * 64},
        }
        self.planner = self.enterContext(patch("rdl_testbridge.team.workflow.agent.propose", return_value=self.proposal))
        self.previewer = self.enterContext(patch("rdl_testbridge.team.workflow.eda.plan", return_value=self.plan))
        self.runner = self.enterContext(patch("rdl_testbridge.team.workflow.eda.run", return_value={
            "verdict": "PASS", "stdout": "fifo passed",
        }))

    def create(self):
        return self.workbench.create("design", "engineer", "Check FIFO boundary")

    def preview(self):
        run = self.create()
        return self.workbench.act(run["id"], "dry_run", "design", "engineer")

    def approve(self):
        run = self.preview()
        return self.workbench.act(run["id"], "approve", "review", "reviewer", run["digest"])

    def assert_denied(self, status, fn, *args):
        with self.assertRaises(DomainError) as error:
            fn(*args)
        self.assertEqual(error.exception.status, status)

    def test_approval_digest_binds_execution_and_completed_history_survives_reopen(self):
        run = self.approve()
        self.assertEqual(run["approved_by"], "review")
        finished = Workbench(self.database).act(run["id"], "execute", "design", "engineer", run["digest"])
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["result"]["verdict"], "PASS")
        self.assertEqual(finished["result"]["report"]["sources"], ["fifo-spec"])
        self.assertEqual([event["action"] for event in finished["events"]],
                         ["create", "dry_run", "approve", "execute", "finish"])
        self.assertTrue(all(event["timestamp"] and event["actor"] for event in finished["events"]))
        self.runner.assert_called_once_with("boundary", "reference", expected_plan=self.plan)
        self.create()
        history = self.planner.call_args.args[2]
        self.assertEqual(history[0]["id"], run["id"])
        self.assertEqual(history[0]["verdict"], "PASS")
        self.assertEqual(history[0]["status"], "completed")

    def test_creation_previews_commands_and_dry_run_checks_local_executables(self):
        run = self.create()
        self.assertEqual(run["plan"]["commands"], self.plan["commands"])
        self.assertEqual(run["inference"], self.proposal["inference"])
        self.assertIsNone(run["preflight"])
        self.assertIsNone(run["digest"])
        ready = self.workbench.act(run["id"], "dry_run", "design", "engineer")
        self.assertEqual(ready["preflight"]["executables"]["vvp"], str(self.tools / "vvp"))
        self.assertEqual(ready["preflight"]["input_hashes"], self.plan["input_hashes"])
        self.assertTrue(ready["preflight"]["checks"])

    def test_missing_simulator_prevents_approval(self):
        run = self.create()
        with patch.dict(os.environ, {"PATH": ""}):
            failed = self.workbench.act(run["id"], "dry_run", "design", "engineer")
        self.assertEqual(failed["status"], "error")
        self.assertIsNone(failed["digest"])
        self.assert_denied(409, self.workbench.act, run["id"], "approve", "review", "reviewer")
        self.runner.assert_not_called()

    def test_tool_change_after_approval_prevents_execution(self):
        run = self.approve()
        (self.tools / "vvp").write_text("#!/bin/sh\nexit 1\n")
        value = self.workbench.act(run["id"], "execute", "design", "engineer", run["digest"])
        self.assertEqual(value["status"], "error")
        self.runner.assert_not_called()

    def test_reject_is_terminal_and_unapproved_runs_cannot_execute(self):
        run = self.preview()
        self.assert_denied(409, self.workbench.act, run["id"], "execute", "design", "engineer")
        value = self.workbench.act(run["id"], "reject", "review", "reviewer", run["digest"])
        self.assertEqual(value["status"], "rejected")
        self.assert_denied(409, self.workbench.act, run["id"], "approve", "review", "reviewer", run["digest"])
        self.runner.assert_not_called()

    def test_missing_evidence_abstains_even_if_a_suite_is_suggested(self):
        self.proposal["citations"] = []
        run = self.create()
        self.assertEqual(run["status"], "no_evidence")
        self.assert_denied(409, self.workbench.act, run["id"], "dry_run", "design", "engineer")
        self.assertIsNone(run["digest"])

    def test_retry_planning_error_reruns_model_and_requires_fresh_approval(self):
        failed = {**self.proposal, "suite": None, "tool": None, "notes": "model timeout"}
        self.planner.side_effect = [failed, self.proposal]
        run = self.create()
        self.assertEqual(run["status"], "planning_error")
        self.assertEqual(run["events"][-1]["detail"], "model timeout")
        self.assert_denied(409, self.workbench.act, run["id"], "dry_run", "design", "engineer")
        self.assert_denied(403, self.workbench.act, run["id"], "retry", "review", "reviewer")
        recovered = self.workbench.act(run["id"], "retry", "design", "engineer")
        self.assertEqual(recovered["id"], run["id"])
        self.assertEqual(recovered["attempt"], 2)
        self.assertEqual(recovered["status"], "proposed")
        self.assertEqual(recovered["plan"], self.plan)
        self.assertEqual(recovered["previous_attempts"][0]["notes"], "model timeout")
        self.assertEqual(recovered["previous_attempts"][0]["citations"], failed["citations"])
        self.assertEqual(self.planner.call_args.args, (run["request"], run["variant"], []))
        self.assertIsNone(recovered["digest"])
        self.assert_denied(409, self.workbench.act, run["id"], "execute", "design", "engineer")
        ready = self.workbench.act(run["id"], "dry_run", "design", "engineer")
        self.workbench.act(run["id"], "approve", "review", "reviewer", ready["digest"])
        self.assertEqual(self.workbench.act(run["id"], "execute", "design", "engineer", ready["digest"])["status"], "completed")

    def test_replanning_excludes_duplicate_worker_without_blocking_other_writes(self):
        self.planner.return_value = {**self.proposal, "suite": None, "notes": "invalid tool arguments"}
        run = self.create()
        unrelated = self.create()
        entered = threading.Event()
        release = threading.Event()

        def slow_model(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError()
            return self.proposal

        self.planner.side_effect = slow_model
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.workbench.act, run["id"], "retry", "design", "engineer")
            try:
                self.assertTrue(entered.wait(3))
                other = Workbench(self.database)
                self.assertEqual(other.get(run["id"])["status"], "planning")
                self.assert_denied(409, other.act, run["id"], "retry", "design", "engineer")
                self.assert_denied(409, other.act, unrelated["id"], "dry_run", "design", "engineer")
            finally:
                release.set()
            self.assertEqual(future.result()["status"], "proposed")
        self.assertEqual(self.planner.call_count, 3)

    def test_legacy_failure_with_evidence_can_reenter_planning(self):
        self.planner.return_value = {**self.proposal, "suite": None, "notes": "invalid proposal"}
        run = self.create()
        with sqlite3.connect(self.database) as conn:
            conn.execute("UPDATE runs SET status='no_evidence', data=json_set(data,'$.status','no_evidence') WHERE id=?",
                         (run["id"],))
        self.assertEqual(self.workbench.get(run["id"])["status"], "planning_error")
        self.planner.return_value = self.proposal
        self.assertEqual(self.workbench.act(run["id"], "retry", "design", "engineer")["status"], "proposed")

    def test_refuses_self_approval_readonly_role_and_wrong_digest(self):
        self.assert_denied(403, self.workbench.create, "reader", "viewer", "check")
        run = self.preview()
        for actor, role, digest, status in [
            ("design", "reviewer", run["digest"], 403),
            ("reader", "viewer", run["digest"], 403),
            ("review", "reviewer", "outdated", 409),
            ("review", "reviewer", None, 409),
        ]:
            self.assert_denied(status, self.workbench.act, run["id"], "approve", actor, role, digest)
        self.assertEqual(self.workbench.get(run["id"])["status"], "awaiting_approval")

    def test_recheck_invalidates_changed_plan_before_execution(self):
        run = self.approve()
        self.previewer.return_value = {**self.plan, "input_hashes": {"tb.sv": "b" * 64}}
        value = self.workbench.act(run["id"], "execute", "design", "engineer", run["digest"])
        self.assertEqual(value["status"], "error")
        self.assertIsNone(value["approved_by"])
        self.assertIn("hashes changed", value["result"]["report"]["summary"])
        self.runner.assert_not_called()
        retried = self.workbench.act(run["id"], "retry", "design", "engineer")
        old = retried["previous_attempts"][0]
        self.assertEqual(old["preflight"], run["preflight"])
        self.assertEqual(old["result"], value["result"])
        self.assertEqual(old["digest"], run["digest"])
        next_plan = self.workbench.act(run["id"], "dry_run", "design", "engineer")
        self.assertNotEqual(run["digest"], next_plan["digest"])

    def test_active_execution_excludes_other_execute_and_retry(self):
        run = self.approve()
        entered = threading.Event()
        release = threading.Event()

        def wait_for_concurrent_request(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise TimeoutError()
            return {"verdict": "FAIL", "stdout": "flag mismatch"}

        self.runner.side_effect = wait_for_concurrent_request
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.workbench.act, run["id"], "execute", "design", "engineer", run["digest"])
            try:
                self.assertTrue(entered.wait(5))
                other = Workbench(self.database)
                for action in ("execute", "retry"):
                    self.assert_denied(409, other.act, run["id"], action, "design", "engineer")
            finally:
                release.set()
            self.assertEqual(future.result()["result"]["verdict"], "FAIL")
        self.runner.assert_called_once()

    def test_process_exit_releases_execution_claim_but_requires_fresh_approval(self):
        run = self.approve()
        worker = subprocess.run([
            sys.executable, "-c",
            "import os, sys\n"
            "from rdl_testbridge.team import eda\n"
            "from rdl_testbridge.team.workflow import Workbench\n"
            "wb = Workbench(sys.argv[1])\n"
            "record = wb.get(sys.argv[2])\n"
            "eda.plan = lambda *args: record['plan']\n"
            "eda.run = lambda *args, **kwargs: os._exit(42)\n"
            "wb.act(record['id'], 'execute', 'design', 'engineer', record['digest'])",
            str(self.database), run["id"],
        ], cwd=Path(__file__).resolve().parents[2], timeout=30, check=False)
        self.assertEqual(worker.returncode, 42)
        restarted = Workbench(self.database)
        self.assertEqual(restarted.get(run["id"])["status"], "running")
        reset = restarted.act(run["id"], "retry", "design", "engineer")
        self.assertEqual(reset["status"], "proposed")
        self.assertIsNone(reset["approved_by"])
        self.assertIsNone(reset["digest"])
        new = restarted.act(run["id"], "dry_run", "design", "engineer")
        self.assertNotEqual(new["digest"], run["digest"])
        self.assert_denied(409, restarted.act, run["id"], "approve", "review", "reviewer", run["digest"])


if __name__ == "__main__":
    unittest.main()
