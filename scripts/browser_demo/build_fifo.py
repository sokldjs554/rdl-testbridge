"""Build the two RTL netlists and cross-check every browser suite with vvp."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import fifo
from rdl_testbridge.team import eda


def build(output):
    rtl, bench = [eda.ROOT / rel for rel in eda.SOURCES]
    text = bench.read_text()
    suites = {}
    for suite, (count, _) in eda.SUITES.items():
        body = text.split(f'(suite == "{suite}") begin', 1)[1].split('end else', 1)[0]
        if "step(1,0,0,0);" not in text.split('if (suite ==')[0]:
            raise ValueError("Reset stimulus changed")
        steps = [[1, 0, 0, 0]]
        for repeat, args in re.findall(r"(?:repeat \((\d+)\) )?step\(([^)]+)\);", body):
            values = [int(x.replace("8'h", "0x"), 0) for x in args.split(",")]
            steps.extend([values] * int(repeat or 1))
        assert len(steps) == count
        suites[suite] = {"steps": steps, "spec": (eda.ROOT / f"corpus/{suite}.md").read_text()}
    nets = {}
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "fifo.sv").write_bytes(rtl.read_bytes())
        for variant in eda.VARIANTS:
            define = "-DFAULT_FULL_SWAP " if variant == "faulty" else ""
            subprocess.run(["yosys", "-Qq", "-p", f"read_verilog -sv {define}fifo.sv; synth -noabc -top sync_fifo; dffunmap; opt_clean; write_json net.json"], cwd=path, check=True)
            nets[variant] = fifo.compile_design(json.loads((path / "net.json").read_text())["modules"]["sync_fifo"])
            for suite, data in suites.items():
                rows = fifo.evaluate(nets[variant], data["steps"])
                receipt = eda.run(suite, variant)
                if receipt["verdict"] == "ERROR":
                    raise ValueError(receipt["evidence"])
                failures = [int(re.search(r"step=(\d+)", line)[1]) for line in receipt["evidence"]["mismatches"]]
                assert failures == [r["step"] for r in rows if not r["passed"]]
    payload = {"netlists": nets, "suites": suites, "hashes": {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (rtl, bench)}}
    (output / "fifo.json").write_text(json.dumps(payload, ensure_ascii=False))
