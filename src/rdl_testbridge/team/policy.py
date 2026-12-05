"""Transition rules shared by the SQLite service and browser worker."""
class DomainError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


ROLES = {
    "create": "engineer", "dry_run": "engineer", "retry": "engineer",
    "execute": "engineer", "approve": "reviewer", "reject": "reviewer",
}
ALLOWED_FROM = {
    "dry_run": {"proposed"}, "approve": {"awaiting_approval"},
    "reject": {"awaiting_approval"}, "execute": {"approved"},
    "retry": {"error", "running", "planning_error", "planning"},
}


def _authorize(action, actor, role):
    if action not in ROLES:
        raise DomainError(422, "Unknown workflow action.")
    if not isinstance(actor, str) or not actor.strip() or actor != actor.strip():
        raise DomainError(403, "An authenticated actor is required.")
    if role != ROLES[action]:
        raise DomainError(403, f"{action} requires the {ROLES[action]} role.")


def _check_transition(run, action, actor, digest):
    if run["status"] not in ALLOWED_FROM[action]:
        raise DomainError(409, f"{action} cannot proceed from {run['status']}.")
    if action in ("approve", "reject") and actor in (run["created_by"], run["dry_run_by"]):
        raise DomainError(403, "The reviewer must be independent of the author and dry-run operator.")
    if action == "execute" and actor == run["approved_by"]:
        raise DomainError(403, "The approved operator and reviewer must be different people.")
    if action in ("approve", "reject", "execute"):
        if digest != run["digest"]:
            raise DomainError(409, "Supply the digest of the current dry run.")
