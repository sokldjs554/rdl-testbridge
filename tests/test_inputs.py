from pathlib import Path

import pytest
from systemrdl import RDLCompiler

from rdl_testbridge.config import load, validate_sources
from rdl_testbridge.vectors import select_vectors


CASE = """
[input]
base = ["types.rdl", "base/map.rdl"]
head = ["types.rdl", "head/map.rdl"]
top = "timer"

[consumer]
file = "tests/test_timer.py"
callable = "check_write"
entity = "timer.channel[2].mode"
sources = ["fw/timer.c"]
observed_accepts = [7, 0, 7]
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "device"
    for name in ("types.rdl", "base/map.rdl", "head/map.rdl", "tests/test_timer.py", "fw/timer.c"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    source = root / "case.toml"
    source.write_text(CASE)
    return source


def test_load_preserves_compilation_order_and_portable_file(project, monkeypatch):
    monkeypatch.chdir(project.parent.parent)
    case = load(project)
    assert case.root == project.parent
    assert case.base == [case.root / "types.rdl", case.root / "base/map.rdl"]
    assert case.head == [case.root / "types.rdl", case.root / "head/map.rdl"]
    assert case.file == "tests/test_timer.py"
    assert case.sources == [case.root / "fw/timer.c"]
    assert case.entity == "timer.channel[2].mode"
    assert case.callable == "check_write"
    assert case.top == "timer"
    assert case.observed_accepts == [0, 7]
    project.write_text(CASE.replace('top = "timer"', '').replace("observed_accepts = [7, 0, 7]", ""))
    case = load(project)
    assert case.top is None and case.observed_accepts == []


@pytest.mark.parametrize(("old", "new"), [
    ('["types.rdl", "base/map.rdl"]', '[]'),
    ('["types.rdl", "base/map.rdl"]', '"base/map.rdl"'),
    ('"fw/timer.c"', '"../outside.c"'),
    ('"fw/timer.c"', '"C:/outside.c"'),
    ('"fw/timer.c"', '"/outside.c"'),
    ('"fw/timer.c"', '"missing.c"'),
    ('"fw/timer.c"', '"fw"'),
    ('"tests/test_timer.py"', '"fw/timer.c"'),
    ('"check_write"', '"pass"'),
    ('"check_write"', '"check_write(value)"'),
    ('[7, 0, 7]', '[true]'),
    ('[7, 0, 7]', '[-1]'),
    ('[7, 0, 7]', '7'),
    ('"timer.channel[2].mode"', '"timer."'),
    ('observed_accepts', 'observed_accept'),
])
def test_load_rejects_invalid_case(project, old, new):
    project.write_text(CASE.replace(old, new))
    with pytest.raises(ValueError):
        load(project)


def test_load_refuses_escaping_link(project):
    outside = project.parent.parent / "outside.c"
    outside.touch()
    local = project.parent / "fw/timer.c"
    local.unlink()
    local.symlink_to(outside)
    with pytest.raises(ValueError, match="inside the case"):
        load(project)


def test_literal_nested_project_includes_match_compiler(project):
    root = project.parent
    common = root / "shared"
    common.mkdir()
    leaf = common / "reg.rdl"
    leaf.write_text("reg mode_t {field {sw=rw; hw=r;} value[4];};\n")
    (common / "types.rdl").write_text('`include <reg.rdl>\n')
    head = root / "head/map.rdl"
    head.write_text('`include "../shared/types.rdl"\naddrmap timer {mode_t mode;};\n')
    closure = validate_sources([head, leaf], root)
    assert closure == sorted([head, common / "types.rdl", leaf])
    compiler = RDLCompiler()
    compiler.compile_file(str(head))
    timer = compiler.elaborate(top_def_name="timer").top
    assert timer.get_child_by_name("mode").get_child_by_name("value").width == 4
    leaf.write_text("<% # embedded Perl %>\n")
    with pytest.raises(ValueError, match="Embedded Perl"):
        validate_sources([head], root)


def test_include_escapes_and_cycles_are_refused(project):
    root = project.parent
    outside = root.parent / "outside.rdl"
    outside.touch()
    source = root / "head/map.rdl"
    source.write_text('`include "../../outside.rdl"\n')
    with pytest.raises(ValueError, match="outside the case"):
        validate_sources([source], root)
    source.write_text('`include "map.rdl"\n')
    with pytest.raises(ValueError, match="Circular"):
        validate_sources([source], root)
    source.write_text('`include SOURCE_MACRO\n')
    with pytest.raises(ValueError, match="literal"):
        validate_sources([source], root)


def test_caliptra_vectors_distinguish_old_positive_observation():
    accepted = [0, 4, 8, 16, 32, 64]
    rows = select_vectors({"kind": "set", "values": accepted}, 12, [128, 64, 4096])
    by_value = {row["value"]: row for row in rows}
    assert by_value[128]["accepted"] is False
    assert "prior accepted witness" in by_value[128]["reason"]
    assert by_value[65]["accepted"] is False
    assert by_value[64]["accepted"] is True
    assert set(by_value) >= set(accepted)
    assert all(0 <= value < 4096 for value in by_value)
    assert all(row["accepted"] is (row["value"] in accepted) for row in rows)


def test_inclusive_bounds_domain_edges_and_no_wrapping():
    rows = select_vectors({"kind": "range", "min": 0, "max": 3}, 3, [])
    assert {r["value"]: r["accepted"] for r in rows} == {0: True, 1: True, 2: True, 3: True, 4: False, 7: False}
    full = select_vectors({"kind": "range", "min": 0, "max": 1}, 1, [2])
    assert [(r["value"], r["accepted"]) for r in full] == [(0, True), (1, True)]


def test_set_sampling_is_bounded_deterministic_and_covers_a_single_hole():
    allowed = [value for value in range(4096) if value != 2111]
    rule = {"kind": "set", "values": allowed}
    rows = select_vectors(rule, 12, list(range(4096)))
    assert len(rows) <= 33
    assert rows == select_vectors({"kind": "set", "values": list(reversed(allowed))}, 12, list(reversed(range(4096))))
    assert [r["value"] for r in rows if not r["accepted"]] == [2111]


@pytest.mark.parametrize(("rule", "width", "observed"), [
    (None, 4, []),
    ({"kind": "heuristic"}, 4, []),
    ({"kind": "range", "min": 0, "max": 2, "except": [1]}, 4, []),
    ({"kind": "set", "values": []}, 4, []),
    ({"kind": "set", "values": [16]}, 4, []),
    ({"kind": "set", "values": [True]}, 4, []),
    ({"kind": "range", "min": 3, "max": 2}, 4, []),
    ({"kind": "range", "min": -1, "max": 1}, 4, []),
    ({"kind": "range", "min": 0, "max": 1}, 0, []),
    ({"kind": "range", "min": 0, "max": 1}, 4, [False]),
])
def test_unsupported_rules_never_invent_expectations(rule, width, observed):
    with pytest.raises(ValueError):
        select_vectors(rule, width, observed)
