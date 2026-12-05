#!/usr/bin/env python3
"""Replay the same six FIFO cases in Icarus and Verilator and archive their logs."""
import argparse
import hashlib
import json
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from rdl_testbridge.team.eda import ROOT as RTL_ROOT, SOURCES, SUITES, VARIANTS, parse_summary, plan


def execute(argv, directory):
    start = time.perf_counter()
    process = subprocess.run(argv, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace", timeout=180, check=False)
    elapsed = round((time.perf_counter() - start) * 1000, 3)
    if process.returncode:
        raise RuntimeError(f"{shlex.join(argv)} failed ({process.returncode})\n{process.stdout}")
    return {"argv": argv, "exit": process.returncode, "elapsed_ms": elapsed, "stdout": process.stdout}


def run_poc(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "scope": "One build per engine and variant; one run per suite. Wall time includes process startup.",
        "platform": f"{platform.system()} {platform.machine()}",
        "sources_sha256": {s: hashlib.sha256((RTL_ROOT / s).read_bytes()).hexdigest() for s in SOURCES},
        "tools": {}, "builds": [], "runs": [],
    }
    with tempfile.TemporaryDirectory(prefix="fifo-poc-") as tmp:
        root = Path(tmp)
        for name, flag in (("iverilog", "-V"), ("vvp", "-V"), ("verilator", "--version"), ("g++", "--version")):
            report["tools"][name] = execute([name, flag], root)["stdout"].splitlines()[0]
        for engine in ("icarus", "verilator"):
            for variant in VARIANTS:
                directory = root / engine / variant
                (directory / "rtl").mkdir(parents=True)
                for src in SOURCES:
                    shutil.copyfile(RTL_ROOT / src, directory / src)
                commands = plan("boundary", variant)["commands"]
                if engine == "icarus":
                    build, runner = commands[0], ["vvp", "sim.vvp"]
                else:
                    define = ["-DFAULT_FULL_SWAP"] if variant == "faulty" else []
                    build = ["verilator", "--binary", "--timing", "--top-module", "tb_fifo",
                             *define, *SOURCES]
                    runner = ["./obj_dir/Vtb_fifo"]
                record = execute(build, directory)
                # The compiler prints host paths. Keep diagnostics but normalize installation paths.
                raw = record.pop("stdout").replace(str(root), "<BUILD>")
                raw = re.sub(r"/[^\s'\"]*?(?=/share/verilator/)", "<TOOL_PREFIX>", raw)
                name = f"poc-build-{engine}-{variant}.log"
                (output_dir / name).write_text(raw or "(no compiler output)\n", encoding="utf-8")
                report["builds"].append({"engine": engine, "variant": variant, **record, "log": name})
                for suite in SUITES:
                    result = execute([*runner, f"+suite={suite}"], directory)
                    summary = parse_summary(result["stdout"], suite)
                    verdict = "FAIL" if summary["errors"] else "PASS"
                    expected = "FAIL" if (variant, suite) == ("faulty", "boundary") else "PASS"
                    if verdict != expected:
                        raise RuntimeError(f"{engine} {variant} {suite}: expected {expected}, got {verdict}")
                    report["runs"].append({
                        "engine": engine, "variant": variant, "suite": suite, "verdict": verdict,
                        "checks": summary["checks"], "errors": summary["errors"], **result,
                    })
    rows = report["runs"]
    for left, right in zip(rows[:6], rows[6:], strict=True):
        if parse_summary(left["stdout"], left["suite"]) != parse_summary(right["stdout"], right["suite"]):
            raise RuntimeError("simulator scoreboard details disagree")
    (output_dir / "poc-results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} simulations and {len(report['builds'])} builds recorded in {output_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evidence")
    run_poc(parser.parse_args().output_dir)
