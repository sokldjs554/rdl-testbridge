"""Review a compiled case. Uploaded checker source is parsed, never executed."""
import base64
from functools import lru_cache
import hashlib
import io
import json
import re
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import zipfile

import adapter
from model import measure
from patching import generate_patch
from rules import _description_rule
from vectors import select_vectors

ROOT = Path(__file__).resolve().parent


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def load_case(text):
    pack = json.loads(text)
    if pack.get("format") != "rdl-review/1":
        raise ValueError("review-pack 명령으로 만든 .review.json 파일이 필요합니다.")
    a = pack["assessment"]
    filename = a["consumer"]
    path = PurePosixPath(filename)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != filename or path.suffix != ".py":
        raise ValueError("테스트 파일 경로가 올바르지 않습니다.")
    if digest(pack["consumer_source"]) != a["input_sha256"].get(filename):
        raise ValueError("검사 소스와 패키지의 SHA-256이 다릅니다.")
    if a["decision"] not in {"review", "no_patch", "patch"}:
        raise ValueError("알 수 없는 검토 상태입니다.")
    if a["decision"] == "patch":
        width = a["change"]["after"]["width"]
        if type(width) is not int or not 1 <= width <= 53:
            raise ValueError("웹 검토는 1~53비트 수치 필드를 지원합니다.")
        seen = set()
        if len(pack["measurements"]) > 65536:
            raise ValueError("측정 행 수가 65,536개를 초과합니다.")
        for value, old, new in pack["measurements"]:
            if type(value) is not int or not 0 <= value < 2**width or value in seen:
                raise ValueError("입력이 중복되거나 필드 범위를 벗어났습니다.")
            if any(x is not None and type(x) is not bool for x in (old, new)) or old is new is None:
                raise ValueError("측정값은 허용, 거부 또는 미측정이어야 합니다.")
            seen.add(value)
    return pack


def accepts(rule, value):
    return value in rule["values"] if rule["kind"] == "set" else rule["min"] <= value <= rule["max"]


@lru_cache(maxsize=1)
def sweep():
    return [[v, measure(adapter.NETS["base"], v), measure(adapter.NETS["head"], v)] for v in range(4096)]


def inspect(pack, contract, extra, builtin):
    a = pack["assessment"]
    change = a["change"] or {}
    b, h = change.get("before", {}), change.get("after", {})
    view = {"entity": a["entity"], "file": a["consumer"], "decision": a["decision"], "reason": a["reason"],
            "before": b, "after": h.copy(), "evidence": a["related_sources"], "other": a["other_changes"],
            "model_review": pack.get("model_review"), "inputs": dict(a["input_sha256"]),
            "measurement_file": pack.get("measurement_file"), "measurement_sha256": pack.get("measurement_sha256"), "mode": "circuit" if builtin else "observations"}
    if a["decision"] != "patch":
        return view
    rule = h["rule"]
    if builtin:
        desc = adapter.description(contract)
        rule = _description_rule(desc, h["width"], adapter.BEFORE)
        view["rdl"] = (adapter.HEAD[:adapter.MATCH.start(2)] + desc + adapter.HEAD[adapter.MATCH.end(2):]
                       if contract != adapter.DEFAULT else adapter.HEAD)
        view["after"].update(desc=desc, rule=rule)
        view["inputs"][h["source"]] = digest(view["rdl"])
        if rule is None:
            if re.search(r"\b(?:only (?:if|when)|unless|depends on the state)\b", contract, re.I):
                view.update(decision="review", reason="조건부 명세에는 값 외의 상태 근거가 필요합니다.",
                            model_review=None)
                return view
            raise ValueError("명세를 해석할 수 없습니다. 허용 목록 또는 범위와 0 처리 및 상한 조건을 확인하세요.")
    vectors = select_vectors(rule, h["width"], pack["observed_accepts"], prior_rule=b.get("rule"))
    selected = {row["value"] for row in vectors}
    if len(extra) > 256:
        raise ValueError("수동 추가 입력은 256개까지 가능합니다.")
    for v in sorted(set(extra)):
        if type(v) is not int or not 0 <= v < 2**h["width"]:
            raise ValueError("입력이 필드 비트 폭을 벗어났습니다.")
        if v not in selected:
            vectors.append({"value": v, "accepted": accepts(rule, v), "reason": "reviewer-selected"})
            selected.add(v)
    with TemporaryDirectory() as temp:
        root = Path(temp)
        target = root / a["consumer"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pack["consumer_source"].encode())
        patch = generate_patch(root, a["consumer"], a["checker"], a["entity"], vectors)
    if not patch:
        view.update(decision="no_patch", reason="선택한 검사가 기존 테스트에 모두 있습니다.")
        return view
    # Only count vectors whose test functions will actually be appended.
    added = {int(v, 16) for v in re.findall(r"^\+    result = \w+\((0x[0-9a-f]+),", patch, re.M)}
    vectors = [r for r in vectors if r["value"] in added]
    view.update(vectors=vectors, patch=patch, sha=digest(patch), extra=sorted(set(extra)))
    return view


def evaluate(pack, view):
    if view["decision"] != "patch":
        raise ValueError("검증할 패치가 없습니다.")
    circuit = view["mode"] == "circuit"
    measured = sweep() if circuit else pack["measurements"]
    indexed = {v:(old, new) for v, old, new in measured}
    rule = view["after"]["rule"]
    rows = []
    for vector in sorted(view["vectors"], key=lambda x: x["value"]):
        v = vector["value"]
        old, new = indexed.get(v, (None, None))
        rows.append({**vector, "base": old, "head": new})
    selected = {r["value"] for r in rows}
    gaps = []
    for v, old, new in measured:
        expected = accepts(rule, v)
        if v not in selected and any(bit is not None and bit != expected for bit in (old, new)):
            gaps.append({"value": v, "base": old, "head": new, "accepted": expected})
    baseline = None
    if circuit:
        ran = adapter.verify(view["patch"])
        baseline = {rev:tests["baseline"] for rev, tests in ran.items()}
        for rev in ("base", "head"):
            assert [(r["value"],r[rev]) for r in rows] == [(r["value"],r["observed"]) for r in ran[rev]["rows"]]
    return {"rows":rows, "gaps":sorted(gaps, key=lambda x:x["value"]), "measured":len(measured),
            "domain":2**view["after"]["width"], "baseline":baseline}


def handoff(view, results, decision, note, events, native=None):
    if view["decision"] != "patch" or not view.get("patch") or decision not in {"accepted","rejected"} or not results:
        raise ValueError("검증 후 채택 또는 반려를 선택하세요.")
    ticket = {"format":"rdl-plan/1","entity":view["entity"],"target":view["file"],"inputs":view["inputs"],
              "extra":view["extra"],"patch_sha256":view["sha"],"decision":decision,"note":note}
    receipt = {"mode":view["mode"],"result":results,"sources":view["evidence"],"events":events,
               "measurement_file":view["measurement_file"], "measurement_sha256":view["measurement_sha256"],"plan":ticket}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("plan.json", json.dumps(ticket,indent=2,ensure_ascii=False))
        out.writestr("review.json", json.dumps(receipt,indent=2,ensure_ascii=False))
        if native:
            for rev in ("base", "head"):
                out.writestr(f"native-{rev}.json",json.dumps(native[rev],indent=2,ensure_ascii=False))
        if decision == "accepted":
            out.writestr("tests.patch",view["patch"])
        if view.get("rdl"):
            out.writestr("axi_dma_reg.rdl",view["rdl"])
    return base64.b64encode(buf.getvalue()).decode()


def hold_record(view, note, events):
    if view["decision"] != "review" or view.get("patch"):
        raise ValueError("검토 보류 상태에서만 기록할 수 있습니다.")
    if not isinstance(note, str) or not 0 < len(note.strip()) <= 1500:
        raise ValueError("추가로 확인할 조건을 1~1500자로 입력하세요.")
    return {"format": "rdl-hold/1", "decision": "review", "entity": view["entity"],
            "reason": view["reason"], "spec": view["after"], "inputs": view["inputs"],
            "sources": view["evidence"], "model_review": view["model_review"],
            "patch_sha256": None, "executed": False, "reviewer_note": note.strip(), "events": events}
