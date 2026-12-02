"""Independent PWM register-map and VHDL consumer integration."""

import hashlib
import importlib.util
import json
from pathlib import Path

from rdl_testbridge.config import load
from rdl_testbridge.patching import generate_patch, verify_patch
from rdl_testbridge.spec import compare
from rdl_testbridge.vectors import select_vectors


ROOT = Path(__file__).resolve().parents[1] / "examples/second-ip"
CASE = load(ROOT / "case.toml")


def test_upstream_sources_and_controlled_mutations():
    manifest = json.loads((ROOT / "upstream/provenance.json").read_text())
    for relative, entry in manifest["files"].items():
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == entry["sha256"]
    head = CASE.head[0].read_text()
    assert CASE.base[0].read_text() == head.replace("TRIP_THE_FAULT_IF = 1'h1", "TRIP_THE_FAULT_IF = 1'h0", 1)
    cosmetic = load(ROOT / "cosmetic.toml").head[0]
    assert cosmetic.read_text() == head.replace("Software fault trip (", "Software fault  trip (", 1)
    udp = (ROOT / "upstream/head/vesta_udp.rdl").read_bytes()
    assert all((source.parent / "vesta_udp.rdl").read_bytes() == udp for source in [CASE.base[0], cosmetic])


def test_cosmetic_edit_keeps_the_same_behavior():
    case = load(ROOT / "cosmetic.toml")
    edit, = compare(case.base, case.head, case.top)
    assert (edit["path"], edit["status"]) == (CASE.entity, "cosmetic")
    assert edit["before"]["rule"] == edit["after"]["rule"] == {"kind": "set", "values": [1]}


def test_original_independent_pwm_regression():
    spec = importlib.util.spec_from_file_location("vesta_upstream_pytest_adapter", ROOT / CASE.file)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    transcript = adapter.simulate(None)
    assert "PWM_TB PASS (1 expected negative-control failure)" in transcript
    assert "PWM_TB FAIL" not in transcript


def test_new_contract_kills_stale_behavior_and_preserves_reset_test(monkeypatch):
    edit, = compare(CASE.base, CASE.head, CASE.top)
    assert (edit["path"], edit["status"]) == (CASE.entity, "actionable")
    assert edit["before"]["rule"] == {"kind": "set", "values": [0]}
    assert edit["after"]["rule"] == {"kind": "set", "values": [1]}
    vectors = select_vectors(edit["after"]["rule"], edit["width"], CASE.observed_accepts)
    patch = generate_patch(ROOT, CASE.file, CASE.callable, CASE.entity, vectors)
    original = (ROOT / CASE.file).read_bytes()
    results = {}
    for revision in ["upstream", "stale"]:
        monkeypatch.setenv("VESTA_PWM_REVISION", revision)
        results[revision] = verify_patch(ROOT, CASE.file, patch)
    green, red = results["upstream"], results["stale"]
    assert green["status"] == "passed", green
    assert green["baseline"]["passed"] == [f"{CASE.file}::test_reset_leaves_fault_clear"]
    assert len(green["generated_tests"]) == 2
    assert red["status"] == "failed", red
    assert red["baseline"]["passed"] == green["baseline"]["passed"]
    assert set(red["after"]["failed"]) == set(green["generated_tests"])
    assert (ROOT / CASE.file).read_bytes() == original
