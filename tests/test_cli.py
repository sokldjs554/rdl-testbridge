import json
import re
from pathlib import Path
import subprocess
import sys

import pytest


def bridge(*args):
    return subprocess.run([sys.executable, "-m", "rdl_testbridge", *map(str, args)],
                          capture_output=True, text=True, timeout=60)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "uart"
    root.mkdir()
    template = 'addrmap uart {{ reg {{ desc="{desc}"; field {{sw=rw; hw=r;}} depth[4]; }} buffer; }};'
    (root / "before.rdl").write_text(template.format(desc="Valid values are 0 through 7."))
    (root / "after.rdl").write_text(template.format(desc="Valid values are 0 through 3."))
    (root / "test_uart.py").write_text(
        "def check_value(value, accepted):\n    assert (0 <= value <= 3) == accepted\n\n"
        "def test_existing():\n    check_value(2, True)\n")
    (root / "case.toml").write_text(
        '[input]\nbase=["before.rdl"]\nhead=["after.rdl"]\ntop="uart"\n'
        '[consumer]\nfile="test_uart.py"\ncallable="check_value"\nentity="uart.buffer"\n'
        'sources=["test_uart.py"]\nobserved_accepts=[7]\n')
    return root


def test_user_project_generates_reproducible_bundle_and_runs(project, tmp_path):
    case = project / "case.toml"
    bundle = tmp_path / "proposal"
    original = (project / "test_uart.py").read_bytes()
    prepared = bridge("prepare", case, "-o", bundle)
    assert prepared.returncode == 0, prepared.stderr
    assert "uart.buffer" in prepared.stdout
    assert (bundle / "tests.patch").is_file()
    vec = json.loads((bundle / "vectors.json").read_text())
    assert any(v["value"] == 7 and v["accepted"] is False for v in vec)
    verified = bridge("verify", case, "--bundle", bundle)
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout)["status"] == "passed"
    assert (project / "test_uart.py").read_bytes() == original
    (bundle / "tests.patch").write_text("tampered")
    assert bridge("verify", case, "--bundle", bundle).returncode != 0
    assert bridge("prepare", case, "-o", bundle).returncode != 0


def test_needs_review_and_cosmetic_produce_no_patch(project, tmp_path):
    case = project / "case.toml"
    head = project / "after.rdl"
    head.write_text(head.read_text().replace("Valid values are 0 through 3.", "Allowed when the PLL locks."))
    bundle = tmp_path / "review"
    assert bridge("prepare", case, "-o", bundle).returncode == 2
    assert not (bundle / "tests.patch").exists()
    assert json.loads((bundle / "assessment.json").read_text())["decision"] == "review"
    head.write_bytes((project / "before.rdl").read_bytes())
    bundle = tmp_path / "unchanged"
    assert bridge("prepare", case, "-o", bundle).returncode == 0
    assert json.loads((bundle / "assessment.json").read_text())["decision"] == "no_patch"


def test_typo_in_target_is_diagnostic(project):
    config = project / "case.toml"
    config.write_text(config.read_text().replace('uart.buffer', 'uart.unused'))
    result = bridge("inspect", config)
    assert result.returncode != 0 and not result.stdout


@pytest.mark.parametrize(
    ("minimum", "old_max", "new_max", "expected"),
    [(2, 5, 9, 6), (10, 12, 15, 13)],
)
def test_range_expansion_includes_first_newly_allowed_value(project, tmp_path, minimum, old_max, new_max, expected):
    for name, high in (("before.rdl", old_max), ("after.rdl", new_max)):
        path = project / name
        path.write_text(re.sub(r"Valid values are \d+ through \d+\.",
                               f"Valid values are {minimum} through {high}.", path.read_text()))
    config = project / "case.toml"
    config.write_text(config.read_text().replace("observed_accepts=[7]", "observed_accepts=[]"))
    bundle = tmp_path / "expanded"
    prepared = bridge("prepare", config, "-o", bundle)
    assert prepared.returncode == 0, prepared.stderr
    vectors = json.loads((bundle / "vectors.json").read_text())
    assert {row["value"]: row["accepted"] for row in vectors}.get(expected) is True
    assert f"check_value({expected:#x}, True)" in (bundle / "tests.patch").read_text()
