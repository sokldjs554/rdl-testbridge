from pathlib import Path

import pytest

from rdl_testbridge.spec import compare


def register(desc, field='field { sw=rw; hw=r; } value[8];', address=0):
    return f'addrmap demo {{ reg {{ desc="{desc}"; {field} }} cfg @ {address}; }};'


def changed(tmp_path, old, new):
    a, b = tmp_path / "base.rdl", tmp_path / "head.rdl"
    a.write_text(old)
    b.write_text(new)
    return compare([a], [b], "demo")


def test_known_head_and_unknown_old_are_distinct(tmp_path):
    row, = changed(tmp_path, register("Value programmed by software."),
                   register("Supported values are 0, 4, 8 and 16."))
    assert (row["path"], row["status"], row["width"]) == ("demo.cfg", "actionable", 8)
    assert row["before"]["rule"] is None
    assert row["after"]["rule"] == {"kind": "set", "values": [0, 4, 8, 16]}
    assert row["after"]["line"] == 1


def test_range_and_signed_or_conditional_text(tmp_path):
    row, = changed(tmp_path, register("Valid values are 0 through 31."),
                   register("Valid values are 0 through 15."))
    assert row["before"]["rule"] == {"kind": "range", "min": 0, "max": 31}
    assert row["after"]["rule"] == {"kind": "range", "min": 0, "max": 15}
    for desc in ("Valid values are -2 through 4.", "Valid values are 0 through 31 when enabled.",
                 "Supported values are 1, 2. Except in test mode.", "Supported values are 1, 256.",
                 "Supported non-zero values are 1, 2.", "Reserved."):
        row, = changed(tmp_path, register("Old text."), register(desc))
        assert row["status"] == "review", desc
        assert row["after"]["rule"] is None


def test_structural_and_typed_properties_prevent_mixed_patch(tmp_path):
    old = register("Supported values are 0, 1.")
    new = register("Supported values are 0, 2.", 'field { sw=rw; hw=r; onwrite=woclr; } value[8];')
    rows = changed(tmp_path, old, new)
    assert {r["path"]: r["status"] for r in rows} == {"demo.cfg": "review", "demo.cfg.value": "review"}
    width_change = changed(tmp_path, old, register("Supported values are 0, 2.",
                                                   'field { sw=rw; hw=r; } value[9];', address=8))
    assert all(row["status"] == "review" for row in width_change)


def test_native_enum_encoding_delta(tmp_path):
    rdl = """enum command { TRIP = %d { desc="Trip when enabled"; }; };
    addrmap demo { reg { field { sw=rw; hw=r; encode=command; } start[1]; } cfg; };"""
    row, = changed(tmp_path, rdl % 0, rdl % 1)
    assert row["path"] == "demo.cfg.start"
    assert row["status"] == "actionable"
    assert row["before"]["rule"] == {"kind": "set", "values": [0]}
    assert row["after"]["rule"] == {"kind": "set", "values": [1]}
    assert row["after"]["width"] == 1
    assert "encod" in row["reason"].lower()


def test_unknown_rename_and_whitespace(tmp_path):
    row, = changed(tmp_path, register("Enable bridge bypass."), register("Disable bridge bypass."))
    assert row["status"] == "review"
    row, = changed(tmp_path, register("Transfer up to 8 bytes."), register("Transfer   up to 8 bytes."))
    assert row["status"] == "cosmetic"


def test_added_and_removed_fields_are_reviewable(tmp_path):
    rows = changed(tmp_path, register("Mode."), register("Mode.", 'field {sw=rw; hw=r;} mode[8];'))
    assert {r["path"] for r in rows} == {"demo.cfg.value", "demo.cfg.mode"}
    assert all(r["status"] == "review" for r in rows)
    assert all(r["before"]["line"] is None or r["after"]["line"] is None for r in rows)


def test_unsafe_or_invalid_rdl_cannot_form_a_contract(tmp_path):
    for text in ('`include "absent.rdl"', '<% print "unsupported" %>', 'invalid RDL!'):
        with pytest.raises(ValueError):
            changed(tmp_path, register("unchanged"), text)


def test_real_caliptra_descriptions():
    data = Path(__file__).resolve().parents[1] / "examples/caliptra/upstream"
    name = "axi_dma_reg.rdl"
    row, = compare([data / "base" / name], [data / "head" / name], "axi_dma_reg")
    assert (row["path"], row["status"], row["width"]) == ("axi_dma_reg.block_size", "actionable", 12)
    assert row["before"]["rule"] is None
    assert row["after"]["rule"] == {"kind": "set", "values": [0, 4, 8, 16, 32, 64]}


def test_entity_exists_even_when_it_has_no_changes(tmp_path):
    path = tmp_path / "regs.rdl"
    path.write_text(register("No change."))
    assert compare([path], [path], "demo", entity="demo.cfg.value") == []
    with pytest.raises(ValueError, match="demo.cfg.typo"):
        compare([path], [path], "demo", entity="demo.cfg.typo")


def test_signal_width_and_split_reference_are_visible(tmp_path):
    old = 'addrmap demo { signal {} monitor[1]; reg {field {sw=rw;} data[8];} cfg; };'
    row, = changed(tmp_path, old, old.replace("monitor[1]", "monitor[2]"))
    assert (row["path"], row["status"]) == ("demo.monitor", "review")


def test_unsigned_literal_does_not_override_signed_context(tmp_path):
    field = 'field {desc="Signed (two\'s complement)."; sw=rw; hw=r;} data[8];'
    row, = changed(tmp_path, register("Supported values are 0, 2.", field),
                   register("Supported values are 0, 3.", field))
    assert row["status"] == "review"


def test_unknown_edit_in_numerical_description_is_not_cosmetic(tmp_path):
    old = register("Data must be aligned. Valid values are 1, 2.")
    new = register("Data requires privilege. Valid values are 1, 4.")
    row, = changed(tmp_path, old, new)
    assert row["status"] == "review"


def test_encoding_type_rename_with_same_members_requires_review(tmp_path):
    spec = """enum operation_e { STOP=0; RUN=1; };
    addrmap demo { reg { field {sw=rw; encode=operation_e;} value[1];} cfg; };"""
    row, = changed(tmp_path, spec, spec.replace("operation_e", "command_e"))
    assert (row["path"], row["status"]) == ("demo.cfg.value", "review")
    assert row["before"]["rule"] == row["after"]["rule"]


@pytest.mark.parametrize("suffix,want", [
    ("Zero disables the timer.", [0, 2, 4]),
    ("0 is unsupported.", [2, 4]),
    ("Zero is permitted. Zero is invalid.", None),
])
def test_nonzero_domain_needs_an_explicit_zero_policy(tmp_path, suffix, want):
    row, = changed(tmp_path, register("Timeout."),
                   register("Supported non-zero values are 2 and 4. " + suffix))
    assert row["status"] == ("actionable" if want else "review")
    expected = {"kind": "set", "values": want} if want else None
    assert row["after"]["rule"] == expected


def test_text_only_edit_points_to_desc_in_an_encoded_field(tmp_path):
    text = """enum mode_e { STOP=0; RUN=1; };
addrmap demo {
    reg { field { sw=rw;
        encode=mode_e;
        desc="Enable output.";
    } value[1]; } cfg;
};"""
    row, = changed(tmp_path, text, text.replace("Enable output", "Enable  output"))
    assert row["status"] == "cosmetic"
    assert row["after"]["line"] == 5


def test_parent_behavior_change_blocks_enum_child_patch(tmp_path):
    old = """enum mode_e { STOP=0; };
    addrmap demo { reg { desc="Available in normal mode.";
    field {sw=rw; encode=mode_e;} value[1];} cfg; };"""
    new = old.replace("STOP=0", "STOP=1").replace("normal", "factory")
    rows = changed(tmp_path, old, new)
    assert {row["path"]: row["status"] for row in rows} == {"demo.cfg": "review", "demo.cfg.value": "review"}


def test_named_component_type_identity_is_part_of_the_handoff(tmp_path):
    old = "reg mode_t {field {sw=rw;} value[8];}; addrmap demo {mode_t cfg;};"
    row, = changed(tmp_path, old, old.replace("mode_t","command_t"))
    assert (row["path"], row["status"]) == ("demo.cfg", "review")
