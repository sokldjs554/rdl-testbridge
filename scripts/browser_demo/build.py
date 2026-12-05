"""Build a self-contained Pages site and cross-check both synthesized predicates."""
import difflib
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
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
    observations = {}
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for rev in ("base", "head"):
            rel = f"{rev}/axi_dma_ctrl.sv"
            rtl = (CASE / "upstream" / rel).read_bytes()
            assert hashlib.sha256(rtl).hexdigest() == manifest[rel]
            circuits[rev] = circuit(work, rtl.decode())
            ref = native.accepted_values(rev)
            observations[rev] = sorted(ref)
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
    shutil.copy(Path(__file__).with_name("review.py"), OUT)
    from rdl_testbridge.config import load
    from rdl_testbridge.cli import analyze
    from rdl_testbridge.workspace import capture
    for name, folder in [("caliptra", CASE), ("counter", ROOT / "examples/review-counter"),
                         ("pll", ROOT / "examples/review-pll")]:
        config = folder / "case.toml"
        case = load(config)
        report, _, _ = analyze(case, config)
        csv_file = None
        if name == "counter":
            csv_file = OUT / "counter-observations.csv"
            csv_file.write_bytes(subprocess.check_output([sys.executable, str(folder / "test_count.py")]))
            with zipfile.ZipFile(OUT / "sample-count-project.zip", "w", zipfile.ZIP_DEFLATED) as archive:
                for file in sorted(folder.iterdir()):
                    if file.is_file():
                        archive.write(file, file.name)
                archive.write(csv_file, "observations.csv")
        pack = capture(case, report, csv_file)
        if name == "pll":
            recorded = json.loads((ROOT / "evidence/examples/pll/model-review.json").read_text())
            if any(recorded[k] != report[k] for k in ("entity", "input_sha256", "related_sources")):
                raise ValueError("PLL evidence changed. Re-run the local model review.")
            pack["model_review"] = recorded["model_review"]
        (OUT / f"{name}.review.json").write_text(json.dumps(pack, ensure_ascii=False))
    from build_fifo import build as build_fifo
    build_fifo(OUT)
    shutil.copy(Path(__file__).with_name("fifo.py"), OUT)
    shutil.copy(SOURCE / "team/policy.py", OUT)
    shutil.copy(SOURCE / "team/retrieval.py", OUT)
    shutil.copytree(SOURCE / "team/corpus", OUT / "corpus", dirs_exist_ok=True)
    shutil.copy(Path(__file__).with_name("session.py"), OUT)
    counts = {}
    for rev in ("base", "head"):
        prior = json.loads((ROOT / f"evidence/examples/caliptra/verify-{rev}.json").read_text())
        counts[rev] = {stage: [len(prior[stage]["passed"]), len(prior[stage]["collected"])] for stage in ("baseline", "after")}
    (OUT / "reference.json").write_text(json.dumps(counts))
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    (OUT / "build.json").write_text(json.dumps({"revision": revision}))

    def source_diff(base, head):
        return list(difflib.unified_diff(base.read_text().splitlines(), head.read_text().splitlines(),
                                         "base/" + base.name, "head/" + head.name, n=1, lineterm=""))

    evidence = ROOT / "evidence/integration"
    receipt = json.loads((evidence / "runs/caliptra-reference.json").read_text())
    plan = receipt["plan"]
    caliptra = json.loads((OUT / "caliptra.review.json").read_text())
    # Never pair an old score with a different patch or a different predicate.
    assert plan["patch_sha256"] == caliptra["assessment"]["patch_sha256"] == receipt["result"]["patch_sha256"]
    for name, digest in plan["input_hashes"].items():
        assert hashlib.sha256((CASE / name).read_bytes()).hexdigest() == digest
    snapshots = {rev: [len(receipt["result"]["revisions"][rev]["after"][key]) for key in ("passed", "collected")]
                 for rev in ("base", "head")}
    pll = ROOT / "examples/review-pll"
    evaluation = json.loads((evidence / "agent-vllm.json").read_text())
    rejected = next(row for row in evaluation["cases"] if row["id"] == "R2")
    question = next(row["request"] for row in json.loads((evidence / "retrieval-cases.json").read_text()) if row["id"] == "R2")
    baseline_patch = (ROOT / "evidence/examples/caliptra/tests.patch").read_text()
    assert hashlib.sha256(baseline_patch.encode()).hexdigest() == plan["patch_sha256"]
    assessment = caliptra["assessment"]
    preview = {"entity": assessment["entity"], "file": assessment["consumer"], "after": assessment["change"]["after"],
               "evidence": assessment["related_sources"], "patch": baseline_patch, "sha": plan["patch_sha256"],
               "vectors": [{"value": int(v, 16)} for v in re.findall(r"^\+    result = check_value\((0x[0-9a-f]+),", baseline_patch, re.M)]}
    data = {"preview": preview, "revision": revision, "observations": observations, "record": {"id": receipt["id"], "scores": snapshots,
            "sha": plan["patch_sha256"], "reviewer": receipt["approved_by"]},
            "rule": caliptra["assessment"]["change"]["after"]["rule"], "width": caliptra["assessment"]["change"]["after"]["width"],
            "diff": source_diff(CASE / "upstream/base/axi_dma_reg.rdl", CASE / "upstream/head/axi_dma_reg.rdl"),
            "pll_diff": source_diff(pll / "before.rdl", pll / "after.rdl"), "question": question, "trace": rejected}
    (OUT / "reviewer-data.json").write_text(json.dumps(data, ensure_ascii=False))
    with zipfile.ZipFile(OUT / "workbench-offline.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(OUT.rglob("*")):
            if file.is_file() and file.name != "workbench-offline.zip" and "__pycache__" not in file.parts:
                archive.write(file, file.relative_to(OUT))
    print("Both 12-bit circuits agree with Icarus at all 4096 inputs.")


if __name__ == "__main__":
    build()
