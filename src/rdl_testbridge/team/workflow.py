"""Durable human approvals for one host with a shared SQLite database."""

from __future__ import annotations

import fcntl
import hashlib
import json
import shutil
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import agent, eda, registers
from .report import build_report


from .policy import DomainError, ALLOWED_FROM, _authorize, _check_transition


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _digest(run, plan, preflight):
    payload = {field: run[field] for field in ("id", "attempt", "suite", "variant")}
    payload.update(plan=plan, preflight=preflight)
    return hashlib.sha256(_encode(payload).encode()).hexdigest()


def _preflight(plan):
    executables = {}
    hashes = {}
    for argv in plan["commands"] + [[tool] for tool in plan.get("nested_tools", [])]:
        tool = argv[0]
        path = shutil.which(tool)
        if not path:
            raise ValueError(f"Required executable {tool} is missing from PATH.")
        executable = Path(path).resolve(strict=True)
        executables[tool] = str(executable)
        with executable.open("rb") as stream:
            hashes[tool] = hashlib.file_digest(stream, "sha256").hexdigest()
    applicability = registers.check_patch(plan["project"], plan) if "project" in plan else None
    return {
        "patch_check": applicability,
        "executables": executables,
        "executable_hashes": hashes,
        "input_hashes": plan["input_hashes"],
        "timeout_seconds": plan.get("timeout_seconds_per_revision", eda.TIMEOUT),
        "checks": [
            "Resolved and fingerprinted the required EDA executables.",
            "Recorded SHA-256 fingerprints for the RTL and testbench.",
            "Fixed command arguments and per-command timeout are available for review.",
        ],
    }


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Workbench:
    def __init__(self, db_path):
        self.path = Path(db_path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.locks = self.path.with_name(self.path.name + ".locks")
        self.locks.mkdir(exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.path, timeout=15)) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    timestamp TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
                    action TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_by_run ON events(run_id, seq);
            """)

    @contextmanager
    def _transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            # Reserve the writer before reading so competing transitions see the winner.
            with conn:
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield conn

    @contextmanager
    def _worker_lock(self, run_id):
        # The kernel releases flock when a worker exits, including SIGKILL. Keep
        # the inode between attempts so every process contends on the same file.
        # Only a database-issued ID may become a filename.
        with self._transaction() as conn:
            trusted_id = self._load(conn, run_id)["id"]
        with (self.locks / trusted_id).open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise DomainError(409, "A worker for this run is still active.") from None
            yield

    @staticmethod
    def _load(conn, run_id):
        row = conn.execute("SELECT data FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise DomainError(404, "Run does not exist.")
        run = json.loads(row["data"])
        # Older records labeled model failures with retrieved evidence as abstentions.
        if run.get("project", "fifo") == "fifo" and run["status"] == "no_evidence" and run["citations"] and run["suite"] is None:
            run["status"] = "planning_error"
        run.setdefault("project", "fifo")
        run.setdefault("previous_attempts", [])
        return run

    @staticmethod
    def _event(conn, run, action, actor, role, detail):
        conn.execute(
            "INSERT INTO events(run_id,timestamp,actor,role,action,status,detail) VALUES(?,?,?,?,?,?,?)",
            (run["id"], _now(), actor, role, action, run["status"], detail),
        )

    def _save(self, conn, run, action, actor, role, detail):
        conn.execute(
            "INSERT INTO runs(id,status,data) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE "
            "SET status=excluded.status, data=excluded.data",
            (run["id"], run["status"], _encode(run)),
        )
        self._event(conn, run, action, actor, role, detail)

    def get(self, run_id):
        with self._transaction() as conn:
            run = self._load(conn, run_id)
            rows = conn.execute(
                "SELECT timestamp,actor,role,action,status,detail FROM events "
                "WHERE run_id=? ORDER BY seq", (run_id,),
            )
            run["events"] = [dict(row) for row in rows]
            return run

    def _history(self):
        with self._transaction() as conn:
            return [
                dict(row) for row in conn.execute("""
                    SELECT r.id, r.status, json_extract(r.data,'$.suite') AS suite,
                           json_extract(r.data,'$.variant') AS variant,
                           json_extract(r.data,'$.result.verdict') AS verdict
                    FROM runs AS r JOIN events AS e ON e.run_id=r.id
                    WHERE e.action='finish' AND e.status='completed'
                    ORDER BY e.seq DESC LIMIT 50
                """)
            ]

    @staticmethod
    def _manifest(run):
        if run.get("project", "fifo") == "fifo":
            return eda.plan(run["suite"], run["variant"])
        plan, _, reason = registers.inspect(run["project"], run["extra"])
        if not plan:
            raise ValueError(reason)
        return plan

    def recent(self):
        with self._transaction() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT id,status,json_extract(data,'$.project') AS project,"
                "json_extract(data,'$.request') AS request FROM runs ORDER BY rowid DESC LIMIT 50")]

    def _plan_request(self, run):
        if run["project"] != "fifo":
            try:
                advice = {}
                plan, refs, reason = registers.inspect(run["project"], run["extra"], advice)
                for row in self._history():
                    if row["suite"] == run["project"]:
                        refs.append({"source": "run:" + row["id"], "kind": "history", "text": row["verdict"]})
                        break
                run.update(status="proposed" if plan else "held", suite=run["project"], citations=refs,
                           plan=plan, notes=reason, tool=plan["tool"] if plan else None,
                           model_mode="systemrdl-evidence", inference=advice)
            except (ValueError, OSError, RuntimeError) as exc:
                run.update(status="planning_error", notes=str(exc))
            return
        try:
            proposal = agent.propose(run["request"], run["variant"], self._history())
        except Exception as exc:
            run.update(status="planning_error", notes=f"Planner failed ({type(exc).__name__}).")
            return
        citations = proposal.get("citations", [])
        run.update(citations=citations, notes=proposal.get("notes", ""),
                   inference=proposal.get("inference"), model_mode=proposal.get("model_mode"))
        if not citations:
            run["status"] = "no_evidence"
            return
        suite = proposal.get("suite")
        if not isinstance(suite, str) or suite not in eda.SUITES:
            run["status"] = "planning_error"
            return
        run.update(status="proposed", suite=suite, tool=proposal.get("tool"))
        try:
            run["plan"] = eda.plan(suite, run["variant"])
        except (OSError, ValueError, TimeoutError) as exc:
            run.update(status="error", result={"verdict": "ERROR", "error": str(exc)})

    def create(self, actor, role, request, variant="reference", project="fifo", extra=(), parent=None):
        _authorize("create", actor, role)
        if not isinstance(request, str) or not 1 <= len(request.strip()) <= 4000:
            raise DomainError(422, "Request must contain 1–4000 characters.")
        if variant not in eda.VARIANTS:
            raise DomainError(422, "Unknown RTL variant.")
        if project not in {"fifo", *registers.CASES} or (project != "fifo" and variant != "reference"):
            raise DomainError(422, "Invalid verification target or variant.")
        if len(extra) > 256 or any(type(v) != int or v < 0 or v > 2**53-1 for v in extra) or (extra and project == "fifo"):
            raise DomainError(422, "Invalid register input.")
        if parent:
            prior = self.get(parent)
            if prior.get("project") != project or prior["status"] not in {"completed", "rejected", "held", "error"}:
                raise DomainError(409, "Select a finished run of the same target for revision.")
        run = {
            "project": project, "extra": sorted(set(extra)), "parent": parent,
            "id": uuid.uuid4().hex, "request": request.strip(), "variant": variant,
            "created_by": actor, "created_at": _now(), "attempt": 1, "previous_attempts": [],
            "suite": None, "tool": None, "notes": "", "model_mode": None, "inference": None,
            "citations": [], "plan": None, "preflight": None, "digest": None,
            "dry_run_by": None, "approved_by": None, "result": None,
        }
        self._plan_request(run)
        with self._transaction(write=True) as conn:
            self._save(conn, run, "create", actor, role, run["notes"])
        return self.get(run["id"])

    def act(self, run_id, action, actor, role, digest=None):
        try:
            if action not in ALLOWED_FROM:
                raise DomainError(422, "Unknown workflow action.")
            _authorize(action, actor, role)
            if action == "execute":
                self._execute(run_id, actor, role, digest)
            elif action == "retry":
                self._retry(run_id, actor, role)
            else:
                with self._transaction(write=True) as conn:
                    run = self._load(conn, run_id)
                    _check_transition(run, action, actor, digest)
                    self._transition(conn, run, action, actor, role)
        except DomainError as exc:
            # Record refused transitions on existing runs without changing state.
            if exc.status != 404 and isinstance(actor, str) and actor and isinstance(role, str):
                with self._transaction(write=True) as conn:
                    if conn.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                        self._event(conn, self._load(conn, run_id), "denied", actor, role, f"{action}: {exc}")
            raise
        return self.get(run_id)

    def _transition(self, conn, run, action, actor, role):
        if action == "dry_run":
            try:
                plan = self._manifest(run)
                preflight = _preflight(plan)
            except (OSError, ValueError, TimeoutError) as exc:
                run.update(status="error", result={"verdict": "ERROR", "error": str(exc)})
                self._save(conn, run, action, actor, role, f"Plan unavailable: {exc}")
                return
            run.update(status="awaiting_approval", plan=plan, preflight=preflight,
                       digest=_digest(run, plan, preflight), dry_run_by=actor)
            detail = run["digest"]
        elif action == "approve":
            run.update(status="approved", approved_by=actor)
            detail = run["digest"]
        else:  # reject
            run["status"] = "rejected"
            detail = run["digest"]
        self._save(conn, run, action, actor, role, detail)

    def _retry(self, run_id, actor, role):
        with self._worker_lock(run_id):
            with self._transaction(write=True) as conn:
                run = self._load(conn, run_id)
                _check_transition(run, "retry", actor, None)
                replan = run["status"] in ("planning_error", "planning")
                fields = ("attempt", "status", "suite", "tool", "notes", "citations", "model_mode",
                          "inference", "plan", "preflight", "digest", "approved_by", "dry_run_by", "result")
                run["previous_attempts"].append({key: run.get(key) for key in fields})
                detail = f"Prior attempt {run['attempt']} ended in {run['status']}. Approval cleared."
                run.update(attempt=run["attempt"] + 1, result=None, preflight=None, digest=None,
                           approved_by=None, dry_run_by=None, status="proposed")
                if replan:
                    run.update(status="planning", suite=None, tool=None, plan=None, citations=[],
                               model_mode=None, inference=None, notes="")
                self._save(conn, run, "retry", actor, role, detail)
            if replan:
                # Keep the per-run claim across inference, outside the SQLite transaction.
                self._plan_request(run)
                with self._transaction(write=True) as conn:
                    self._save(conn, run, "replan", actor, role, run["notes"])

    def _execute(self, run_id, actor, role, digest):
        with self._worker_lock(run_id):
            with self._transaction(write=True) as conn:
                run = self._load(conn, run_id)
                _check_transition(run, "execute", actor, digest)
                run["status"] = "running"
                self._save(conn, run, "execute", actor, role, run["digest"])

            try:
                current = self._manifest(run)
                if _digest(run, current, _preflight(current)) != run["digest"]:
                    raise ValueError("Plan, executable or source hashes changed after approval.")
                # The runner independently verifies the exact staged bytes.
                if run.get("project", "fifo") == "fifo":
                    result = eda.run(run["suite"], run["variant"], expected_plan=run["plan"])
                else:
                    result = registers.run(run["project"], run["extra"], run["plan"])
                if result.get("verdict") not in ("PASS", "FAIL", "ERROR"):
                    raise ValueError("EDA runner returned an unknown verdict.")
            except Exception as exc:
                result = {"verdict": "ERROR", "error": str(exc)}

            if "report" not in result:
                result["report"] = build_report(result, run["citations"])
            run["result"] = result
            run["status"] = "completed" if result["verdict"] in ("PASS", "FAIL") else "error"
            if run["status"] == "error":
                run["approved_by"] = None
            detail = result.get("error") or result.get("evidence", {}).get("error") or result["verdict"]
            with self._transaction(write=True) as conn:
                self._save(conn, run, "finish", actor, role, str(detail))
