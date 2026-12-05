"""Regression checks against the built browser bundle. Run after build.py."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dist"))
import adapter
import review
import io
import json
import base64
import zipfile


def failures(result):
    return {r["value"] for r in result["rows"] if r["observed"] != r["expected"]}


def check():
    default = adapter.prepare(adapter.DEFAULT)
    assert default["patch"] == (ROOT / "evidence/examples/caliptra/tests.patch").read_text()
    first = adapter.verify(default["patch"])
    assert len(first["head"]["rows"]) == 20
    assert failures(first["head"]) == set() and failures(first["base"]) == {128, 256}
    expanded = adapter.DEFAULT.replace("and 64", "64, and 128").replace("than 64", "than 128")
    second = adapter.verify(adapter.prepare(expanded)["patch"])
    assert failures(second["head"]) == {128} and failures(second["base"]) == {256}
    for invalid in ("", "It depends on the bus.", "Valid values are 3 through 4096."):
        try:
            adapter.prepare(invalid)
        except ValueError:
            continue
        raise AssertionError(invalid)


def workbench():
    load = lambda name: review.load_case((ROOT / f"dist/{name}.review.json").read_text())
    for name, gap in [("caliptra", 512), ("counter", 7)]:
        pack = load(name)
        cpu = name == "caliptra"
        plan = review.inspect(pack, adapter.DEFAULT, [], cpu)
        first = review.evaluate(pack, plan)
        assert gap in {r["value"] for r in first["gaps"]}
        expanded = review.inspect(pack, adapter.DEFAULT, [gap], cpu)
        result = review.evaluate(pack, expanded)
        assert gap not in [r["value"] for r in result["gaps"]]
        assert any(r["value"] == gap for r in result["rows"])
        assert plan["sha"] != expanded["sha"]
        for decision in ["accepted","rejected"]:
            data = review.handoff(expanded,result,decision,"checked",[])
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(data))) as archive:
                assert ("tests.patch" in archive.namelist()) == (decision == "accepted")
                assert json.loads(archive.read("plan.json"))["extra"] == [gap]
    held_pack = load("pll")
    held = review.inspect(held_pack, "", [], False)
    assert held["decision"] == "review" and not held.get("patch") and not held.get("vectors")
    note = "Which edge samples pll_locked?"
    receipt = review.hold_record(held, note, [])
    assert receipt["reviewer_note"] == note and receipt["executed"] is False and receipt["inputs"] == held["inputs"]
    for attempt in (lambda: review.evaluate(held_pack, held),
                    lambda: review.handoff(held, {"rows": []}, "accepted", "", []),
                    lambda: review.hold_record(held, " ", [])):
        try:
            attempt()
        except ValueError:
            pass
        else:
            raise AssertionError("A held case allowed an invalid action")
    changed = review.inspect(load("caliptra"), "Allowed values are 4 and 8 only when ready.", [512], True)
    assert changed["decision"] == "review" and not changed.get("patch")
    pack = load("counter")
    pack["measurements"] = [[4, True, None]]
    sparse = review.evaluate(pack, review.inspect(pack, "", [], False))
    assert all(r["head"] is None for r in sparse["rows"])
    pack["consumer_source"] += "# drift"
    try:
        review.load_case(json.dumps(pack))
    except ValueError:
        pass
    else:
        raise AssertionError("Changed consumer was accepted")


if __name__ == "__main__":
    check()
    workbench()
