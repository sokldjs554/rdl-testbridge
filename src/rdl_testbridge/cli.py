"""Turn a reviewed spec/test binding into a reviewable regression patch."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from .config import Case, load, validate_sources
from .evidence import propose, retrieve
from .patching import generate_patch, verify_patch
from .spec import compare
from .vectors import select_vectors


def encode(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def fingerprint(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def analyze(case: Case, case_file: Path) -> tuple[dict, list[dict], str]:
    rows = compare(case.base, case.head, case.top, root=case.root, entity=case.entity)
    for row in rows:
        for side in ("before", "after"):
            source = row[side].get("source")
            if source:
                row[side]["source"] = Path(source).resolve().relative_to(case.root).as_posix()
    change = next((row for row in rows if row["path"] == case.entity), None)
    hits = retrieve(change, case.sources, case.root) if change else []
    vectors: list[dict] = []
    patch = ""
    decision = "no_patch"
    if change is None:
        reason = "No change to the configured entity. Other changed entities are listed separately."
    elif change["status"] == "actionable":
        vectors = select_vectors(
            change["after"]["rule"], change["width"], case.observed_accepts,
            prior_rule=change["before"]["rule"],
        )
        patch = generate_patch(case.root, case.file, case.callable, case.entity, vectors)
        decision = "patch" if patch else "no_patch"
        reason = change["reason"] if patch else "The generated regression cases are already present."
    else:
        decision = "review" if change["status"] == "review" else "no_patch"
        reason = change["reason"]
    rdl_sources = validate_sources(case.base + case.head, case.root)
    paths = {case_file.resolve(), case.root / case.file, *rdl_sources, *case.sources}
    assessment = {
        "format": 1, "top": case.top, "entity": case.entity, "consumer": case.file,
        "checker": case.callable, "decision": decision, "reason": reason,
        "change": change, "related_sources": hits,
        "other_changes": [{"path": row["path"], "status": row["status"], "reason": row["reason"]}
                          for row in rows if row["path"] != case.entity],
        "input_sha256": {p.relative_to(case.root).as_posix(): fingerprint(p) for p in sorted(paths)},
        "patch_sha256": hashlib.sha256(patch.encode()).hexdigest() if patch else None,
    }
    return assessment, vectors, patch


def write_bundle(destination: Path, report: dict, vectors: list, patch: str, advice: dict | None):
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Output already exists: {destination}. Choose a new bundle directory.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".rdl-testbridge-") as temp:
        staged = Path(temp) / "bundle"
        staged.mkdir()
        (staged / "assessment.json").write_text(encode(report), encoding="utf-8")
        (staged / "vectors.json").write_text(encode(vectors), encoding="utf-8")
        if patch:
            (staged / "tests.patch").write_bytes(patch.encode("utf-8"))
        if advice is not None:
            (staged / "model-review.json").write_text(encode(advice), encoding="utf-8")
        staged.rename(destination)


def check_bundle(bundle: Path, report: dict, vectors: list, patch: str):
    files = {"assessment.json": encode(report), "vectors.json": encode(vectors), "tests.patch": patch}
    if not patch:
        raise ValueError("There is no regression patch for the current inputs.")
    for name, expected in files.items():
        actual = bundle / name
        if actual.is_symlink() or not actual.is_file() or actual.read_bytes() != expected.encode("utf-8"):
            raise ValueError(f"{name} does not match current inputs. Prepare a fresh bundle.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="rdl-testbridge", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in [
        ("inspect", "Compile both specifications and inspect the bound entity."),
        ("prepare", "Create a new bundle containing a proposed test patch or review findings."),
        ("verify", "Run your trusted project's pytest suite on separate clean and patched copies."),
    ]:
        command = commands.add_parser(name, help=description)
        command.add_argument("case", type=Path, help="Path to the project case TOML.")
        if name in ("inspect", "prepare"):
            command.add_argument("--llm-url", help="Optional loopback model endpoint, e.g. http://127.0.0.1:18084/v1")
            command.add_argument("--model", help="Model name served by --llm-url")
        if name == "prepare":
            command.add_argument("-o", "--output", required=True, type=Path)
        if name == "verify":
            command.add_argument("--bundle", required=True, type=Path)
            command.add_argument("--timeout", type=int, default=90, help="Total verification time budget in seconds.")
    args = parser.parse_args(argv)
    try:
        if bool(getattr(args, "llm_url", None)) != bool(getattr(args, "model", None)):
            raise ValueError("Supply --llm-url and --model together.")
        case = load(args.case)
        report, vectors, patch = analyze(case, args.case)
        if args.command == "verify":
            check_bundle(args.bundle, report, vectors, patch)
            receipt = verify_patch(case.root, case.file, patch, timeout=args.timeout)
            print(encode(receipt), end="")
            return 0 if receipt["status"] == "passed" else 1
        advice = None
        if args.llm_url and report["change"] is not None:
            advice = propose(report["change"], report["related_sources"], args.llm_url, args.model)
        if args.command == "prepare":
            write_bundle(args.output, report, vectors, patch, advice)
            print(f"{report['decision']}  {case.entity}  {len(vectors)} vectors  {args.output}")
        else:
            print(encode({**report, "vectors": vectors, "model_review": advice}), end="")
        return 2 if report["decision"] == "review" else 0
    except (ValueError, OSError, SyntaxError) as exc:
        print(f"rdl-testbridge: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
