"""Run registered designs through the same approval service and write inspectable receipts."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from rdl_testbridge.team.workflow import DomainError, Workbench


def evaluate(output):
    output.mkdir(parents=True, exist_ok=True)
    matrix = [("caliptra", [], "reference"), ("caliptra", [512], "reference"), ("pll", [], "reference"),
              ("counter", [6], "reference"), ("fifo", [], "faulty"), ("fifo", [], "reference")]
    prior = None
    with TemporaryDirectory() as tmp:
        wb = Workbench(Path(tmp) / "runs.db")
        for project, extra, variant in matrix:
            request = "Check simultaneous push/pop at full FIFO occupancy" if project == "fifo" else "Verify the selected register change"
            r = wb.create("design", "engineer", request, variant, project, extra, prior if extra == [512] else None)
            if r["status"] != "held":
                assert r["status"] == "proposed", r["notes"]
                r = wb.act(r["id"], "dry_run", "design", "engineer")
                try:
                    wb.act(r["id"], "execute", "design", "engineer", r["digest"])
                except DomainError as exc:
                    assert exc.status == 409
                else:
                    raise AssertionError("Execution without approval")
                r = wb.act(r["id"], "approve", "peer", "reviewer", r["digest"])
                r = wb.act(r["id"], "execute", "design", "engineer", r["digest"])
                assert r["status"] == "completed", r["result"]
            if project == "caliptra":
                prior = r["id"]
            name = f"{project}-{variant}" + (f"-{extra[0]}" if extra else "")
            (output/(name+".json")).write_text(json.dumps(r, ensure_ascii=False, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    evaluate(args.output)
