from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from rdl_testbridge.cli import analyze
from rdl_testbridge.config import load
from rdl_testbridge.workspace import capture, replay
from rdl_testbridge.patching import generate_patch

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/review-counter"


@pytest.fixture
def project(tmp_path):
    directory = tmp_path / "counter"
    shutil.copytree(EXAMPLE, directory, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    config = directory / "case.toml"
    case = load(config)
    report, vectors, _ = analyze(case, config)
    return case, report, vectors


def test_measured_and_missing_are_distinct(project, tmp_path):
    case, report, _ = project
    csv = tmp_path / "measurements.csv"
    csv.write_text("value,base,head\n6,0,1\n7,,0\n")
    data = capture(case, report, csv)
    assert data["measurements"] == [[6, False, True], [7, None, False]]
    assert data["measurement_sha256"] == hashlib.sha256(csv.read_bytes()).hexdigest()
    for bad in ["6,0,1\n6,0,1", "16,0,1", "7,,", "6,pass,ok"]:
        csv.write_text("value,base,head\n" + bad + "\n")
        with pytest.raises(ValueError):
            capture(case, report, csv)


def test_reviewed_patch_replayed_on_real_revisions(project):
    case, report, vectors = project
    rows = vectors + [{"value": 7, "accepted": True}]
    patch = generate_patch(case.root, case.file, case.callable, case.entity, rows)
    ticket = {"format":"rdl-plan/1","entity":case.entity,"target":case.file,"extra":[7],
              "inputs":report["input_sha256"],"patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
              "decision":"accepted"}
    src = (case.root / case.file).read_bytes()
    for key,value in [("decision","rejected"), ("inputs",{}), ("patch_sha256","stale"), ("extra",[16])]:
        bad = deepcopy(ticket)
        bad[key]=value
        with pytest.raises(ValueError):
            replay(case, report, vectors, bad, 20)
    for rev, n in [("head",1),("base",4)]:
        r = replay(case,report,vectors,ticket,30,revision_env={"COUNT_REVISION":rev})["test"]
        assert r["stage"] == "after" and len(r["baseline"]["passed"]) == 1
        assert len(r["after"]["failed"]) == n and len(r["after"]["collected"]) == 11
    assert (case.root / case.file).read_bytes() == src
