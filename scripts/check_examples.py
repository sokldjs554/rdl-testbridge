"""Run the actual CLI on both IPs and save the generated patches and pytest receipts."""
import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("caliptra", "CALIPTRA_CASE_REVISION", "head", "base", [128, 256]),
    ("second-ip", "VESTA_PWM_REVISION", "upstream", "stale", [0, 1]),
)


def invoke(*args, env=None, expected=0):
    proc = subprocess.run([sys.executable, "-m", "rdl_testbridge", *map(str, args)],
                          env=env, cwd=ROOT, capture_output=True, text=True, timeout=180)
    if proc.returncode != expected:
        raise RuntimeError(f"{args[0]} returned {proc.returncode}: {proc.stderr}\n{proc.stdout}")
    return proc.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory outside the example roots")
    out = parser.parse_args().output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    summary = {}
    for name, variable, current, stale, expected_failures in CASES:
        case = ROOT / "examples" / name / "case.toml"
        bundle = out / name
        invoke("prepare", case, "-o", bundle)
        vectors = json.loads((bundle / "vectors.json").read_text())
        results = {}
        for revision, rc in [(current, 0), (stale, 1)]:
            stdout = invoke("verify", case, "--bundle", bundle, env={**os.environ, variable: revision}, expected=rc)
            receipt = json.loads(stdout)
            (bundle / f"verify-{revision}.json").write_text(stdout)
            failed = receipt["after"]["failed"]
            if receipt["baseline"]["returncode"] != 0 or receipt["stage"] != "after":
                raise ValueError(f"Baseline failed or patched test run missing for {name}/{revision}")
            if revision == current:
                if receipt["status"] != "passed" or len(receipt["generated_tests"]) != len(vectors):
                    raise ValueError(f"Missing generated tests for {name}")
            else:
                if receipt["status"] != "failed" or set(failed) - set(receipt["generated_tests"]):
                    raise ValueError(f"Unexpected stale failure in {name}: {failed}")
                # Each newly generated function calls the checker with a literal input.
                added_code = "\n".join(line[1:] for line in (bundle / "tests.patch").read_text().splitlines()
                                       if line.startswith("+") and not line.startswith("+++"))
                values = {}
                for fn in ast.parse(added_code).body:
                    if isinstance(fn, ast.FunctionDef):
                        call = next(node for node in ast.walk(fn) if isinstance(node, ast.Call))
                        values[fn.name] = ast.literal_eval(call.args[0])
                actual = sorted(values[node.split("::")[-1]] for node in failed)
                if actual != expected_failures:
                    raise ValueError(f"{name} expected failures at {expected_failures}, observed {actual}")
            results[revision] = {"baseline_passed": len(receipt["baseline"]["passed"]),
                                 "patched_passed": len(receipt["after"]["passed"]), "failed": failed}
        cosmetic = out / f"{name}-cosmetic"
        invoke("prepare", case.with_name("cosmetic.toml"), "-o", cosmetic)
        control = json.loads((cosmetic / "assessment.json").read_text())["decision"]
        if control != "no_patch" or (cosmetic / "tests.patch").exists():
            raise ValueError(f"Unexpected patch for {name} cosmetic control")
        summary[name] = {"vectors": len(vectors), "cosmetic": control, "runs": results}
    result = json.dumps(summary, indent=2)
    (out / "summary.json").write_text(result + "\n")
    print(result)


if __name__ == "__main__":
    main()
