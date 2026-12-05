"""Plan and run a fixed RTL harness. No request text is executed as a command."""
from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCES = ("rtl/sync_fifo.sv", "rtl/tb_fifo.sv")
SUITES = {
    "boundary": (13, "Check empty/full operations and preserve occupancy on a full simultaneous pop/push."),
    "ordering": (10, "Preserve FIFO read order across simultaneous operations and pointer wraparound."),
    "reset": (7, "Synchronous reset clears occupancy and output and overrides simultaneous requests."),
}
VARIANTS = ("reference", "faulty")
TOOL = "Icarus Verilog (iverilog + vvp)"
TIMEOUT = 20


def _manifest(suite: str, variant: str, root: Path) -> dict:
    if not isinstance(suite, str) or suite not in SUITES:
        raise ValueError("unknown FIFO verification suite")
    if variant not in VARIANTS:
        raise ValueError("unknown FIFO variant")
    compile_cmd = ["iverilog", "-g2012", "-Wall", "-s", "tb_fifo"]
    if variant == "faulty":
        compile_cmd.append("-DFAULT_FULL_SWAP")
    checks, expected = SUITES[suite]
    return {
        "suite": suite,
        "variant": variant,
        "tool": TOOL,
        "commands": [
            [*compile_cmd, "-o", "sim.vvp", *SOURCES],
            ["vvp", "sim.vvp", f"+suite={suite}"],
        ],
        "expected": expected,
        "expected_checks": checks,
        "input_hashes": {
            src: hashlib.sha256((root / src).read_bytes()).hexdigest() for src in SOURCES
        },
    }


def plan(suite: str, variant: str) -> dict:
    """Create a reproducible manifest without starting a simulator."""
    return _manifest(suite, variant, ROOT)


def parse_summary(stdout: str, suite: str) -> dict:
    """Require a complete, internally consistent scoreboard result."""
    pattern = rf"^RESULT suite={re.escape(suite)} checks=(\d+) errors=(\d+)$"
    reports = re.findall(pattern, stdout, re.MULTILINE)
    if len(reports) != 1:
        raise ValueError("missing or ambiguous scoreboard result")
    checks, errors = map(int, reports[0])
    mismatches = [line for line in stdout.splitlines() if line.startswith("MISMATCH ")]
    if checks != SUITES[suite][0] or errors != len(mismatches) or errors > checks:
        raise ValueError("incomplete or inconsistent scoreboard result")
    return {"checks": checks, "errors": errors, "mismatches": mismatches}


def run(suite: str, variant: str, expected_plan: dict | None = None) -> dict:
    """Bind execution to staged input bytes and return per-process evidence."""
    if not isinstance(suite, str) or suite not in SUITES or variant not in VARIANTS:
        raise ValueError("unknown FIFO suite or variant")
    stages = []
    evidence = {"stages": stages}
    result = {"suite": suite, "variant": variant, "tool": TOOL, "verdict": "ERROR",
              "commands": [], "stdout": "", "evidence": evidence}
    try:
        with tempfile.TemporaryDirectory(prefix="adt-fifo-") as directory:
            staged = Path(directory)
            for source in SOURCES:
                dest = staged / source
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes((ROOT / source).read_bytes())
            manifest = _manifest(suite, variant, staged)
            result["commands"] = manifest["commands"]
            evidence["input_hashes"] = manifest["input_hashes"]
            if expected_plan is not None and manifest != expected_plan:
                raise ValueError("staged inputs or commands differ from the approved plan")
            for argv in manifest["commands"]:
                stage = {"argv": argv}
                stages.append(stage)
                process = subprocess.run(
                    argv, cwd=staged, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, errors="replace", timeout=TIMEOUT, check=False,
                )
                stage.update(returncode=process.returncode, stdout=process.stdout)
                result["stdout"] += process.stdout
                if process.returncode:
                    raise ValueError(f"{argv[0]} exited with status {process.returncode}")
            summary = parse_summary(stages[-1]["stdout"], suite)
            evidence.update(summary)
            result["verdict"] = "FAIL" if summary["errors"] else "PASS"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        evidence["error"] = str(exc)
    return result
