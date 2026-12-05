"""Ephemeral public review sessions. Browser roles are explicitly simulated."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from policy import _authorize, _check_transition
import fifo
import retrieval

ROOT = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Session:
    def __init__(self):
        self.run = {}
        self.history = []
        self.events = []
        self.manifest = None
        self.fifos = json.loads((ROOT / "fifo.json").read_text())

    def record(self, actor, action, detail=""):
        self.events.append({"time": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                            "run": self.run["id"], "state": self.run["status"], "digest": self.run["digest"],
                            "detail": detail})

    def plan(self, manifest, actionable):
        if self.run.get("approved_by") and self.manifest != manifest:
            self.record("engineer", "supersede", "Changed plan; prior approval applies only to " + str(self.manifest.get("patch") or self.run["digest"]))
        self.manifest = manifest
        self.run = {"id": uuid4().hex, "parent": self.run.get("id"), "created_by": "engineer", "status": "proposed" if actionable else "held",
                    "digest": None, "dry_run_by": None, "approved_by": None}
        self.record("engineer", "create")
        return self.run

    def gate(self, action, actor, digest):
        r = self.run
        try:
            _authorize(action, actor, actor)
            _check_transition(r, action, actor, digest)
            if action == "dry_run":
                if not self.manifest.get("inputs") or not self.manifest.get("tool"):
                    raise ValueError("Incomplete execution manifest")
                r.update(digest=sha([r["id"], self.manifest]), dry_run_by=actor, status="awaiting_approval")
            elif action == "approve":
                r.update(approved_by=actor, status="approved")
            elif action == "reject":
                r.update(status="rejected")
            elif action == "execute":
                if sha([r["id"], self.manifest]) != r["digest"]:
                    raise ValueError("Manifest changed")
                r.update(status="running")
            else:
                raise ValueError("Unknown review action")
        except Exception as exc:
            self.record(actor, "denied", str(exc))
            raise
        self.record(actor, action)
        return r

    def fifo_plan(self, request, variant):
        hits = retrieval.retrieve(request, variant, self.history)
        suite = hits[0]["suite"] if hits else None
        manifest = {"tool": "Yosys sequential netlist / FIFO scoreboard", "request": request, "suite": suite,
                    "inputs": {**self.fifos["hashes"], "netlist": sha(self.fifos["netlists"][variant])},
                    "variant": variant, "citations": hits}
        if suite:
            manifest["steps"] = self.fifos["suites"][suite]["steps"]
        return {"manifest": manifest, "state": self.plan(manifest, bool(hits))}

    def finish(self, error=None):
        self.run["status"] = "error" if error else "completed"
        self.record("engineer", "finish", error or "")

    def fifo_result(self):
        m = self.manifest
        rows = fifo.evaluate(self.fifos["netlists"][m["variant"]], m["steps"])
        verdict = "PASS" if all(r["passed"] for r in rows) else "FAIL"
        self.history.insert(0, {"id": self.run["id"], "status": "completed", "suite": m["suite"],
                                "variant": m["variant"], "verdict": verdict})
        return {"rows": rows, "verdict": verdict}
