"""Server-controlled identities shared by the HTTP and stdio transports."""

from dataclasses import dataclass
import hmac
import json
import os


@dataclass(frozen=True)
class Identity:
    actor: str
    role: str


class IdentityConfigError(RuntimeError):
    """The operator must configure an unambiguous identity registry."""


def authenticate(token: str | None) -> Identity | None:
    """Resolve an opaque credential without accepting caller-supplied role claims."""
    if not token:
        return None
    try:
        records = json.loads(os.environ.get("ADT_IDENTITIES", "[]"))
        if not isinstance(records, list):
            raise ValueError
        seen = set()
        matched = None
        for record in records:
            actor, role, secret = record["actor"], record["role"], record["token"]
            if not isinstance(actor, str) or not actor.strip():
                raise ValueError
            if role not in ("viewer", "engineer", "reviewer"):
                raise ValueError
            if not isinstance(secret, str) or not secret or secret in seen:
                raise ValueError
            seen.add(secret)
            if hmac.compare_digest(token.encode(), secret.encode()):
                matched = Identity(actor, role)
        return matched
    except (ValueError, KeyError, TypeError):
        raise IdentityConfigError("Invalid ADT_IDENTITIES configuration") from None


def db_path() -> str:
    return os.environ.get("ADT_DB_PATH", ".state/adt.sqlite3")
