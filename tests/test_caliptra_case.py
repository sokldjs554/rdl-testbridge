import hashlib
import json
from pathlib import Path
import tomllib
import runpy

import pytest
from systemrdl import RDLCompiler

CASE = Path(__file__).resolve().parents[1] / "examples/caliptra"
probe = runpy.run_path(str(CASE / "test_dma_block_size.py"))
accepted_values, check_value = probe["accepted_values"], probe["check_value"]


def test_upstream_file_hashes():
    upstream = CASE / "upstream"
    for row in json.loads((upstream / "manifest.json").read_text()):
        content = (upstream / row["local"]).read_bytes()
        assert hashlib.sha256(content).hexdigest() == row["sha256"]
        obj = b"blob " + str(len(content)).encode() + b"\0" + content
        assert hashlib.sha1(obj).hexdigest() == row["git_blob"]


@pytest.mark.parametrize("config", ["case.toml", "cosmetic.toml"])
def test_both_models_elaborate_offline(config):
    case = tomllib.loads((CASE / config).read_text())
    for version in ("base", "head"):
        compiler = RDLCompiler()
        for source in case["input"][version]:
            compiler.compile_file(str(CASE / source))
        top = compiler.elaborate(top_def_name=case["input"]["top"]).top
        register = top.get_child_by_name("block_size")
        assert register.get_path() == case["consumer"]["entity"]
        assert register.get_child_by_name("size").width == 12


def test_predicate_on_both_commits(monkeypatch):
    assert accepted_values("head") == {0, 4, 8, 16, 32, 64}
    assert accepted_values("base") - accepted_values("head") == {128, 256, 512, 1024, 2048}
    monkeypatch.setenv("CALIPTRA_CASE_REVISION", "head")
    check_value(64, True)
    check_value(65, False)
    check_value(128, False)
    monkeypatch.setenv("CALIPTRA_CASE_REVISION", "base")
    with pytest.raises(AssertionError, match="block_size=128"):
        check_value(128, False)


def test_rtl_probe_refuses_out_of_domain_inputs():
    for value in (-1, 4096, True, 2.5):
        with pytest.raises(ValueError):
            check_value(value, False)


def test_native_patch_targets_original_smoke_and_validates_vectors(tmp_path):
    import shutil
    import subprocess

    adapter = runpy.run_path(str(CASE / "native_patch.py"))
    render, target = adapter["render"], adapter["TARGET"]
    from rdl_testbridge.cli import analyze, write_bundle
    from rdl_testbridge.config import load

    config = CASE / "case.toml"
    report, rows, python_patch = analyze(load(config), config)
    bundle = tmp_path / "bundle"
    write_bundle(bundle, report, rows, python_patch, None)
    patch = render(bundle)
    assert len(rows) == 20
    assert "{128u, 0u}" in patch and "{64u, 1u}" in patch
    assert patch.count("soc_ifc_axi_dma_wait_error(") == 1
    tree = tmp_path / "upstream"
    destination = tree / target
    destination.parent.mkdir(parents=True)
    shutil.copyfile(CASE / "upstream/head/smoke_test_dma.c", destination)
    subprocess.run(["git", "apply", "--check", "-"], input=patch, text=True, cwd=tree, check=True)
    subprocess.run(["git", "apply", "-"], input=patch, text=True, cwd=tree, check=True)
    assert destination.read_text().count("0x3F5C, 64)") == 2

    rows[0]["accepted"] = not rows[0]["accepted"]
    (bundle / "vectors.json").write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="expectation"):
        render(bundle)
