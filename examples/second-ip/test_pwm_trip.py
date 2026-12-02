"""Pytest adapter to the VestaRV PWM bus driver, event monitor and full RTL."""

import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
RTL = ROOT / "upstream" / "rtl"
TB = ROOT / "upstream" / "tb"


def _replace_once(source: str, anchor: str, replacement: str) -> str:
    if source.count(anchor) != 1:
        raise ValueError(f"Expected one integration point: {anchor}")
    return source.replace(anchor, replacement)


def _run(command, directory):
    process = subprocess.run(command, cwd=directory, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=30, check=False)
    if process.returncode:
        raise RuntimeError(f"GHDL exited {process.returncode}\n{process.stdout}")
    return process.stdout


def simulate(value: int | None, *, stale: bool = False) -> str:
    """None runs the untouched original suite. -1 reads reset; 0 and 1 issue a bus write."""
    if value is not None and (type(value) is not int or value not in (-1, 0, 1)):
        raise ValueError("Expected reset (-1) or a one-bit write (0, 1)")
    with TemporaryDirectory(prefix="vesta-pwm-") as name:
        work = Path(name)
        device = RTL / "PWM.vhd"
        if stale:
            # The negative control models the obsolete trigger code in fixture/base.
            needle = "and wdata(FLTTRIG_LSB) = '1' then"
            source = _replace_once(device.read_text(), needle, "and wdata(FLTTRIG_LSB) = '0' then")
            device = work / "PWM.vhd"
            device.write_text(source)
        bench = TB / "PWM_tb.vhd"
        options = []
        if value is not None:
            entity = "entity PWM_tb is\n"
            anchor = "        -- GROUP G0: reset defaults"
            source = _replace_once(bench.read_text(), entity, entity +
                                   "    generic (bridge_value : integer range -2 to 1 := -2);\n")
            source = _replace_once(source, anchor, (ROOT / "probe.vhd.inc").read_text() + "\n" + anchor)
            bench = work / "PWM_tb.vhd"
            bench.write_text(source)
            options = [f"-gbridge_value={value}"]
        files = [RTL / "constants.vhd", RTL / "pwm_regs_pkg.vhd", RTL / "periph_regs.vhd",
                 device, TB / "periph_tb_pkg.vhd", TB / "pwm_bfm_pkg.vhd", bench]
        _run(["ghdl", "-a", "--std=08", "-fsynopsys", *files], work)
        _run(["ghdl", "-e", "--std=08", "-fsynopsys", "PWM_tb"], work)
        return _run(["ghdl", "-r", "--std=08", "-fsynopsys", "PWM_tb", *options, "--assert-level=error"], work)


def _observation(value: int) -> tuple[bool, int, int]:
    revision = os.environ.get("VESTA_PWM_REVISION", "upstream")
    if revision not in ("upstream", "stale"):
        raise ValueError("VESTA_PWM_REVISION must be upstream or stale")
    trace = simulate(value, stale=revision == "stale")
    rows = re.findall(r"BRIDGE FLTF='([01])' pulses=(\d+) high_cycles=(\d+)\s*$", trace, re.M)
    if len(rows) != 1:
        raise RuntimeError(f"Missing or ambiguous PWM bus observation\n{trace}")
    flag, pulses, high_cycles = rows[0]
    return flag == "1", int(pulses), int(high_cycles)


def check_value(value: int, accepted: bool) -> None:
    """Accepted means an effective fault-trip command, with fault handling enabled."""
    if type(value) is not int or value not in (0, 1) or type(accepted) is not bool:
        raise ValueError("Expected a one-bit command and a boolean expected effect")
    observed = _observation(value)
    expected = (accepted, int(accepted), int(accepted))
    assert observed == expected, f"FLTTRIG={value}: expected (flag,pulses,high_cycles)={expected}, observed {observed}"


def test_reset_leaves_fault_clear():
    assert _observation(-1) == (False, 0, 0)
