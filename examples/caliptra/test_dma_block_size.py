"""Local DMA consumer test. Its oracle executes the pinned RTL's block-size predicate."""

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


CASE_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=2)
def accepted_values(revision: str) -> frozenset[int]:
    if revision not in {"base", "head"}:
        raise ValueError("CALIPTRA_CASE_REVISION must be base or head")
    relative = f"{revision}/axi_dma_ctrl.sv"
    manifest = json.loads((CASE_DIR / "upstream/manifest.json").read_text())
    record = next(row for row in manifest if row["local"] == relative)
    data = (CASE_DIR / "upstream" / relative).read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"Source hash differs from pinned fixture: {relative}")
    source = data.decode()
    matches = re.findall(r"^\s*(cmd_inv_block_size\s*=\s*[^;]+;)", source, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError("Expected a unique cmd_inv_block_size assignment")
    # Preserve the upstream expression and identifier widths. BW=2 matches DW=32.
    harness = """
module probe;
    localparam DW = 32, BC = DW/8, BW = $clog2(BC);
    struct packed {
        struct packed { struct packed { logic [11:0] value; } size; } block_size;
    } hwif_out;
    logic cmd_inv_block_size;
    always_comb begin
        %s
    end
    initial begin
        for (integer i = 0; i < 4096; i++) begin
            hwif_out.block_size.size.value = i[11:0];
            #1;
            $write("%%b", !cmd_inv_block_size);
        end
        $display("");
    end
endmodule
""" % matches[0]
    with TemporaryDirectory(prefix="caliptra-rtl-probe-") as name:
        work = Path(name)
        (work / "probe.sv").write_text(harness)
        subprocess.run(["iverilog", "-g2012", "-s", "probe", "-o", "probe.vvp", "probe.sv"],
                       cwd=work, check=True, timeout=30, capture_output=True)
        result = subprocess.run(["vvp", "probe.vvp"], cwd=work, check=True,
                                timeout=30, capture_output=True, text=True)
    bitmap = result.stdout.strip()
    if re.fullmatch("[01]{4096}", bitmap) is None:
        raise RuntimeError("Incomplete RTL simulation or unknown output bit")
    return frozenset(index for index, bit in enumerate(bitmap) if bit == "1")


def check_value(value: int, accepted: bool) -> None:
    """Assert the default 32-bit DMA block-size check for one 12-bit input."""
    if type(value) is not int or not 0 <= value < 4096 or type(accepted) is not bool:
        raise ValueError("Expected a 12-bit unsigned input and a boolean outcome")
    revision = os.environ.get("CALIPTRA_CASE_REVISION", "head")
    observed = value in accepted_values(revision)
    assert observed == accepted, f"{revision}: block_size={value}, expected {accepted}, RTL={observed}"


def test_zero_uses_default_transfer_mode():
    check_value(0, True)
