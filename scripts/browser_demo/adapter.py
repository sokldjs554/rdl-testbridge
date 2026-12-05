"""Run the shared rule/patch generator and execute its tests against two gate models."""
import ast
import json
import os
from contextlib import contextmanager
from pathlib import Path
import re

from model import measure
from patching import generate_patch, _inspect
from rules import _description_rule
from vectors import select_vectors

ROOT = Path(__file__).resolve().parent
FILE = "test_dma_block_size.py"
ORIGINAL = (ROOT / FILE).read_text()
NETS = json.loads((ROOT / "circuits.json").read_text())
DESCRIPTION = re.compile(r'(name="Caliptra AXI DMA Block Size\.";\s*desc=")([^"]+)(";)')
HEAD = (ROOT / "head.rdl").read_text()
MATCH = DESCRIPTION.search(HEAD)
BEFORE = DESCRIPTION.search((ROOT / "base.rdl").read_text())[2]
PREFIX, sep, tail = MATCH[2].partition("When zero,")
assert sep
DEFAULT = "\n".join(s.strip() for s in (sep + tail).splitlines())
ENTITY = "axi_dma_reg.block_size"


def description(contract):
    if not contract.strip() or len(contract) > 2048 or any(c in contract for c in ('"', '\\', '\x00')):
        raise ValueError("1~2048자의 desc 본문을 입력하세요. 따옴표와 역슬래시는 사용할 수 없습니다.")
    return PREFIX + contract.strip()


def prepare(contract):
    desc = description(contract)
    rule = _description_rule(desc, 12, BEFORE)
    if rule is None:
        raise ValueError("명세를 해석할 수 없습니다. 허용 목록 또는 범위를 명시하고 0 처리와 상한 조건이 일치하는지 확인하세요.")
    vectors = select_vectors(rule, 12, [128, 256])
    patch = generate_patch(ROOT, FILE, "check_value", ENTITY, vectors)
    return {"patch": patch, "count": len(vectors), "rdl": HEAD[:MATCH.start(2)] + desc + HEAD[MATCH.end(2):]}


@contextmanager
def revision(name):
    previous = os.environ.get("CALIPTRA_CASE_REVISION")
    os.environ["CALIPTRA_CASE_REVISION"] = name
    try:
        yield
    finally:
        if previous is None:
            del os.environ["CALIPTRA_CASE_REVISION"]
        else:
            os.environ["CALIPTRA_CASE_REVISION"] = previous


def run_revision(source, node_ids, rev):
    namespace = {"__file__": str(ROOT / FILE)}
    exec(compile(source, FILE, "exec"), namespace)
    native_check = namespace["check_value"]
    rows = []

    class Circuit:
        def __contains__(self, value):
            observed = measure(NETS[rev], value)
            rows[-1]["observed"] = observed
            return observed

    def check(value, expected):
        rows.append({"value": value, "expected": expected})
        native_check(value, expected)

    namespace["accepted_values"] = lambda name: Circuit()
    namespace["check_value"] = check
    with revision(rev):
        namespace["test_zero_uses_default_transfer_mode"]()
        baseline = rows.pop()
        for node_id in node_ids:
            try:
                namespace[node_id.split("::")[1]]()
            except AssertionError:
                if rows[-1]["observed"] == rows[-1]["expected"]:
                    raise
    return {"baseline": baseline, "rows": rows}


def verify(patch):
    after, node_ids = _inspect(FILE, ORIGINAL, ast.parse(ORIGINAL), patch)
    return {rev: run_revision(after, node_ids, rev) for rev in NETS}
