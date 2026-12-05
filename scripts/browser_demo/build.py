"""Build a self-contained Pages site and cross-check both synthesized predicates."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve

from model import GATES, measure

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "examples/caliptra"
OUT = ROOT / "dist"
SOURCE = ROOT / "src/rdl_testbridge"
PYODIDE_SHA = "89d5d952675eb08e11286e52c7238f1248ce71726e896db9703e73bef23dc343"


def circuit(work, source):
    assignment, = re.findall(r"^\s*(cmd_inv_block_size\s*=\s*[^;]+;)", source, re.M)
    harness = """module probe(input [11:0] value, output accepted);
localparam BW = $clog2(32/8);
wire cmd_inv_block_size;
assign %s
assign accepted = !cmd_inv_block_size;
endmodule
""" % assignment.replace("hwif_out.block_size.size.value", "value")
    (work / "probe.v").write_text(harness)
    subprocess.run(["yosys", "-Qq", "-p", "read_verilog probe.v; hierarchy -top probe; proc; opt; techmap; opt; write_json net.json"], cwd=work, check=True)
    design = json.loads((work / "net.json").read_text())["modules"]["probe"]
    inputs = design["ports"]["value"]["bits"]
    known = {*inputs, "0", "1"}
    todo = list(design["cells"].values())
    gates = []
    while todo:
        previous = len(todo)
        for cell in todo[:]:
            op = cell["type"]
            if op not in GATES:
                raise ValueError(f"Unsupported synthesized gate {op}")
            ports = cell["connections"]
            pins = [ports[key][0] for key in ("A", "B") if key in ports]
            if known.issuperset(pins):
                output, = ports["Y"]
                gates.append([op, output, pins])
                known.add(output)
                todo.remove(cell)
        if previous == len(todo):
            raise ValueError("Unresolved netlist connections")
    return {"inputs": inputs, "accepted": design["ports"]["accepted"]["bits"][0], "gates": gates}


def build():
    OUT.mkdir(exist_ok=True)
    shutil.copytree(ROOT / "docs/demo", OUT, dirs_exist_ok=True)
    spec = importlib.util.spec_from_file_location("native_checker", CASE / "test_dma_block_size.py")
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    manifest = {row["local"]: row["sha256"] for row in json.loads((CASE / "upstream/manifest.json").read_text())}
    circuits = {}
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for rev in ("base", "head"):
            rel = f"{rev}/axi_dma_ctrl.sv"
            rtl = (CASE / "upstream" / rel).read_bytes()
            assert hashlib.sha256(rtl).hexdigest() == manifest[rel]
            circuits[rev] = circuit(work, rtl.decode())
            ref = native.accepted_values(rev)
            if any(measure(circuits[rev], v) != (v in ref) for v in range(4096)):
                raise ValueError(f"Netlist differs from Icarus for {rev}")
            shutil.copyfile(CASE / f"upstream/{rev}/axi_dma_reg.rdl", OUT / f"{rev}.rdl")
        package = Path(sys.argv[1]) if len(sys.argv) == 2 else work / "pyodide.tgz"
        if len(sys.argv) != 2:
            urlretrieve("https://registry.npmjs.org/pyodide/-/pyodide-0.27.7.tgz", package)
        assert hashlib.sha256(package.read_bytes()).hexdigest() == PYODIDE_SHA
        runtime = OUT / "runtime"
        runtime.mkdir(exist_ok=True)
        with tarfile.open(package) as tar:
            for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip"):
                (runtime / name).write_bytes(tar.extractfile("package/" + name).read())
    (OUT / "circuits.json").write_text(json.dumps(circuits))
    for name in ("rules.py", "patching.py", "vectors.py"):
        shutil.copy(SOURCE / name, OUT)
    for name in ("model.py", "adapter.py"):
        shutil.copy(Path(__file__).with_name(name), OUT)
    shutil.copy(CASE / "test_dma_block_size.py", OUT)
    shutil.copy(CASE / "upstream/LICENSE", OUT / "Caliptra-LICENSE")
    print("Both 12-bit circuits agree with Icarus at all 4096 inputs.")


if __name__ == "__main__":
    build()
