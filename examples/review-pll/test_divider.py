"""Legacy test uses a teaching trace with no PLL state or sampling clock."""
import csv
from pathlib import Path


def check_value(value, accepted):
    with Path(__file__).with_name("divider.csv").open() as stream:
        samples = {int(row["divider"]): int(row["accepted"]) for row in csv.DictReader(stream)}
    assert bool(samples[value]) == accepted


def test_previous_divider_readback():
    check_value(2, True)
