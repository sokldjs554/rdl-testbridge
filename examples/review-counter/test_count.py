"""Measure two teaching RTL revisions with Icarus; emit their CSV when run directly."""
import csv
from functools import lru_cache
import io
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


@lru_cache(maxsize=1)
def observation_csv():
    with TemporaryDirectory() as directory:
        exe = Path(directory) / "probe"
        subprocess.run(["iverilog", "-g2012", "-s", "probe", "-o", str(exe),
                        str(Path(__file__).with_name("count.sv"))], check=True)
        return subprocess.check_output(["vvp", str(exe)], text=True)


def check_value(value, accepted):
    revision = os.environ.get("COUNT_REVISION", "head")
    if revision not in {"base", "head"}:
        raise ValueError("Use COUNT_REVISION=base or head.")
    rows = list(csv.DictReader(io.StringIO(observation_csv())))
    observed = rows[value][revision] == "1"
    assert observed == accepted, f"{revision}: input {value}; expected {accepted}, observed {observed}"


def test_nominal():
    check_value(4, True)


if __name__ == "__main__":
    print(observation_csv(), end="")
