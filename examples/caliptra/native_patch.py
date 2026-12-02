"""Render a prepared vector bundle as an additive patch for Caliptra's C smoke test."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
TARGET = "src/integration/test_suites/smoke_test_dma/smoke_test_dma.c"
VALUES = {0, 4, 8, 16, 32, 64}


def render(bundle: Path) -> str:
    report = json.loads((bundle / "assessment.json").read_text())
    rows = json.loads((bundle / "vectors.json").read_text())
    if (report.get("top"), report.get("entity"), report.get("decision")) != (
        "axi_dma_reg", "axi_dma_reg.block_size", "patch"
    ):
        raise ValueError("Expected an actionable axi_dma_reg.block_size bundle")
    manifest = json.loads((HERE / "upstream/manifest.json").read_text())
    hashes = report.get("input_sha256", {})
    for path in ("base/axi_dma_reg.rdl", "head/axi_dma_reg.rdl", "head/smoke_test_dma.c"):
        expected = next(entry["sha256"] for entry in manifest if entry["local"] == path)
        actual = hashlib.sha256((HERE / "upstream" / path).read_bytes()).hexdigest()
        if hashes.get(f"upstream/{path}") != expected or actual != expected:
            raise ValueError(f"Bundle and local source must match the pinned input: {path}")
    if not isinstance(rows, list):
        raise ValueError("Expected an array of vectors")
    parsed = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected a vector object")
        value, accepted = row.get("value"), row.get("accepted")
        if type(value) is not int or not 0 <= value <= 4095 or type(accepted) is not bool:
            raise ValueError("Invalid 12-bit block-size vector")
        if value in parsed or accepted != (value in VALUES):
            raise ValueError("Repeated value or expectation inconsistent with the pinned contract")
        parsed[value] = accepted
    if not (VALUES | {128, 256}) <= parsed.keys():
        raise ValueError("Missing supported values or prior-accepted witnesses")
    vectors = "\n".join(f"            {{{value}u, {int(accepted)}u}}," for value, accepted in parsed.items())
    block = """
        /* RDL TestBridge: use the same FIFO/recovery stimulus as the existing
         * mailbox test. An unexpected completion or error fails the RTL test. */
        static const struct {
            uint16_t block_size;
            uint8_t accepted;
        } block_cases[] = {
%s
        };
        for (unsigned i = 0; i < sizeof(block_cases) / sizeof(block_cases[0]); ++i) {
            VPRINTF(LOW, "RDL TestBridge block_size=%%u accepted=%%u\\n",
                    block_cases[i].block_size, block_cases[i].accepted);
            if (soc_ifc_axi_dma_read_mbox_payload_no_wait(
                    AXI_FIFO_BASE_ADDR, 0x0, 1, 64, block_cases[i].block_size)) {
                fail = 1;
                break;
            }
            if (block_cases[i].accepted) {
                soc_ifc_axi_dma_wait_idle(1);
            } else {
                soc_ifc_axi_dma_wait_error(1);
            }
        }
""" % vectors
    before = (HERE / "upstream/head/smoke_test_dma.c").read_text()
    # Keep both original 64-byte tests. Inject after the second one's successful
    # completion, while recovery emulation and the FIFO producer are still on.
    anchor = """        soc_ifc_axi_dma_wait_idle (1);

        VPRINTF(LOW, "Disable FIFO to auto-write"""
    if before.count(anchor) != 2:
        raise ValueError("Pinned smoke-test insertion point changed")
    idx = before.rindex(anchor) + len("        soc_ifc_axi_dma_wait_idle (1);\n")
    after = before[:idx] + block + before[idx:]
    return "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{TARGET}", tofile=f"b/{TARGET}",
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        patch = render(args.bundle)
        with args.output.open("x") as output:
            output.write(patch)
    except (ValueError, OSError, KeyError, StopIteration) as exc:
        parser.exit(2, f"Cannot render C smoke patch: {exc}\n")


if __name__ == "__main__":
    main()
