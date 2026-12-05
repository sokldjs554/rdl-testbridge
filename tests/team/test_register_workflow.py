import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rdl_testbridge.team.api import app
from rdl_testbridge.team.workflow import DomainError, Workbench


def approve(wb, r):
    ready = wb.act(r["id"], "dry_run", "author", "engineer")
    assert ready["preflight"]["patch_check"]["returncode"] == 0
    return wb.act(r["id"], "approve", "peer", "reviewer", ready["digest"])


def test_two_revisions_bind_evidence_and_require_new_approval(tmp_path):
    wb = Workbench(tmp_path / "db")
    r = approve(wb, wb.create("author", "engineer", "DMA", project="caliptra"))
    for digest in [None, "0"*64]:
        with pytest.raises(DomainError):
            wb.act(r["id"], "execute", "author", "engineer", digest)
    done = wb.act(r["id"], "execute", "author", "engineer", r["digest"])
    assert done["status"] == "completed" and done["result"]["verdict"] == "FAIL"
    assert [len(done["result"]["revisions"][s]["after"]["passed"]) for s in ("base","head")] == [19,21]
    newer = wb.create("author", "engineer", "Add 512", project="caliptra", extra=[512], parent=r["id"])
    assert newer["digest"] is None and any(c["source"] == "run:" + r["id"] for c in newer["citations"])
    newer = approve(wb, newer)
    with pytest.raises(DomainError):
        wb.act(newer["id"], "execute", "author", "engineer", r["digest"])
    out = wb.act(newer["id"], "execute", "author", "engineer", newer["digest"])["result"]
    assert [len(out["revisions"][s]["after"]["passed"]) for s in ("base","head")] == [19,22]
    assert len(out["revisions"]["base"]["after"]["collected"]) == 22
    assert len(wb.recent()) == 2


def test_conditional_spec_blocks_every_execution_path(tmp_path):
    wb = Workbench(tmp_path / "db")
    r = wb.create("author", "engineer", "PLL", project="pll")
    assert r["status"] == "held" and r["citations"] and r["plan"] is None
    with pytest.raises(DomainError):
        wb.act(r["id"], "dry_run", "author", "engineer")
    assert wb.get(r["id"])["events"][-1]["action"] == "denied"


def test_operator_project_and_source_drift(tmp_path, monkeypatch):
    root = tmp_path / "my-adc"
    shutil.copytree(Path(__file__).resolve().parents[2]/"examples/review-counter",root)
    monkeypatch.setenv("ADT_WORKSPACE_DIR",str(root))
    monkeypatch.setenv("ADT_REVISION_ENV","COUNT_REVISION")
    wb=Workbench(tmp_path/"db")
    r=approve(wb,wb.create("author","engineer","ADC",project="workspace",extra=[6]))
    (root/"count.sv").write_text((root/"count.sv").read_text()+"\n// revision update\n")
    stopped=wb.act(r["id"],"execute","author","engineer",r["digest"])
    assert stopped["status"]=="error" and "changed" in stopped["result"]["error"]


def test_api_schema_does_not_accept_a_command_or_file_path(tmp_path, monkeypatch):
    monkeypatch.setenv("ADT_IDENTITIES",'[{"token":"x","role":"engineer","actor":"a"}]')
    client=TestClient(app)
    for fields in [{"command":"unlisted"}, {"project":"../../private"}, {"extra":[True]}]:
        assert client.post("/runs",json={"request":"DMA",**fields},headers={"Authorization":"Bearer x"}).status_code == 422
