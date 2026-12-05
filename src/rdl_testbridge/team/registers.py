"""Compile registered SystemRDL changes and verify the exact approved snapshot."""
import hashlib
import re
import subprocess
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from ..cli import analyze
from ..config import load
from ..evidence import propose
from ..patching import _snapshot, generate_patch, verify_patch

CASES = {
    "workspace": (None, None),
    "caliptra": ("caliptra", "CALIPTRA_CASE_REVISION"),
    "counter": ("review-counter", "COUNT_REVISION"),
    "pll": ("review-pll", None),
}
TIMEOUT = 60


def _sources(project):
    if project == "workspace":
        name = os.getenv("ADT_WORKSPACE_DIR")
        if not name:
            raise ValueError("Operator must set ADT_WORKSPACE_DIR to a trusted directory containing case.toml.")
        return Path(name).resolve(strict=True)
    root = Path(os.environ.get("ADT_EXAMPLES_DIR", Path(__file__).resolve().parents[3] / "examples"))
    return root / CASES[project][0]


def _revision_var(project):
    if project == "workspace":
        name = os.environ.get("ADT_REVISION_ENV", "RTL_REVISION")
        if not re.fullmatch("[A-Z][A-Z0-9_]{0,63}", name) or not name.endswith("REVISION"):
            raise ValueError("Use an uppercase revision variable ending in REVISION.")
        return name
    return CASES[project][1]


def _inspect(directory, project, extra, advice=None):
    file = directory / "case.toml"
    case = load(file)
    report, vectors, _ = analyze(case, file)
    refs = [{"source": f"{hit['path']}#L{hit['line']}", "text": hit["text"], "kind": "consumer"}
            for hit in report["related_sources"]]
    change = report["change"]
    if advice is not None and change:
        advice.update(propose(change, report["related_sources"], os.getenv("ADT_LLM_BASE_URL", ""),
                              os.getenv("ADT_LLM_MODEL", "")))
    if change:
        for side in ("before", "after"):
            spec = change[side]
            if spec.get("source"):
                refs.append({"source": f"{spec['source']}#L{spec['line']}", "text": spec["desc"], "kind": side})
    if report["decision"] != "patch":
        return None, refs, report["reason"]
    after = change["after"]
    rule = after["rule"]
    selected = {row["value"] for row in vectors}
    for value in extra:
        if value.bit_length() > after["width"]:
            raise ValueError("Extra input exceeds the register width.")
        if value not in selected:
            accepted = value in rule["values"] if rule["kind"] == "set" else rule["min"] <= value <= rule["max"]
            vectors.append({"value": value, "accepted": accepted})
            selected.add(value)
    patch = generate_patch(directory, case.file, case.callable, case.entity, vectors)
    hashes = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(directory.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    plan = {"project": project, "entity": case.entity, "file": case.file, "patch": patch,
            "patch_sha256": hashlib.sha256(patch.encode()).hexdigest(), "input_hashes": hashes,
            "tool": "SystemRDL / git apply / pytest / Icarus Verilog", "vectors": vectors,
            "commands": [["git", "apply", "--whitespace=nowarn", "--check", "candidate.patch"],
                         ["git", "apply", "--whitespace=nowarn", "candidate.patch"],
                         [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "rdl_testbridge_receipt",
                          "-p", "no:cacheprovider", "--rootdir", "<snapshot>"]],
            "nested_tools": [] if project == "workspace" else ["iverilog", "vvp"], "revisions": ["base", "head"],
            "revision_variable": _revision_var(project), "timeout_seconds_per_revision": TIMEOUT}
    return plan, refs, report["reason"]


def inspect(project, extra, advice=None):
    with TemporaryDirectory() as temp:
        staged = Path(temp) / "case"
        _snapshot(_sources(project), staged, time.monotonic() + TIMEOUT)
        return _inspect(staged, project, extra, advice)


def check_patch(project, plan):
    """Use git's actual parser in a clean snapshot; never run project tests during dry-run."""
    with TemporaryDirectory() as temp:
        staged = Path(temp) / "case"
        _snapshot(_sources(project), staged, time.monotonic() + TIMEOUT)
        diff = Path(temp) / "candidate.patch"
        diff.write_text(plan["patch"], encoding="utf-8")
        proc = subprocess.run(["git", "apply", "--whitespace=nowarn", "--check", str(diff)], cwd=staged,
                              env={"PATH": os.environ["PATH"], "GIT_CEILING_DIRECTORIES": temp},
                              capture_output=True, text=True, timeout=TIMEOUT)
        if proc.returncode:
            raise ValueError(proc.stderr.strip() or "git apply --check failed")
        return {"argv": plan["commands"][0], "returncode": proc.returncode}


def run(project, extra, approved):
    with TemporaryDirectory() as temp:
        staged = Path(temp) / "case"
        _snapshot(_sources(project), staged, time.monotonic() + TIMEOUT)
        plan, _, _ = _inspect(staged, project, extra)
        if plan != approved:
            raise ValueError("Staged register inputs differ from the approved plan.")
        receipts = {rev: verify_patch(staged, plan["file"], plan["patch"], timeout=TIMEOUT,
                                      revision_env={plan["revision_variable"]: rev}) for rev in plan["revisions"]}
    lines = []
    verdict = "PASS"
    for rev, receipt in receipts.items():
        after = receipt["after"] or {}
        base = receipt["baseline"] or {}
        collected = set(after.get("collected", []))
        expected = set(base.get("passed", [])) | set(receipt["generated_tests"])
        failed = set(after.get("failed", []))
        complete = (receipt["stage"] == "after" and base.get("returncode") == 0
                    and expected == collected and collected == set(after.get("passed", [])) | failed
                    and not after.get("skipped"))
        # pytest rc=1 also covers setup/tool exceptions. Only a checker assertion is an RTL mismatch.
        if not complete or receipt["status"] == "error" or failed != set(after.get("assertions", [])):
            verdict = "ERROR"
        elif failed and verdict != "ERROR":
            verdict = "FAIL"
        lines.append(f"{rev} · baseline {len(base.get('passed', []))}/{len(base.get('collected', []))}"
                     f" · patched {len(after.get('passed', []))}/{len(collected)} · exit {receipt['returncode']}")
    return {"verdict": verdict, "revisions": receipts, "patch_sha256": plan["patch_sha256"],
            "report": {"summary": " | ".join(lines), "evidence_lines": lines,
                       "sources": sorted(plan["input_hashes"])}}
