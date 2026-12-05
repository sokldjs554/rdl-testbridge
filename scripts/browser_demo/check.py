"""Regression checks against the built browser bundle. Run after build.py."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dist"))
import adapter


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


if __name__ == "__main__":
    check()
