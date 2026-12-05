"""Read-only provenance for the simulator used by the workbench."""

from datetime import datetime, timezone

import httpx

ICARUS_API = "https://api.github.com/repos/steveicarus/iverilog"


class ExternalUnavailable(RuntimeError):
    pass


def get_icarus_metadata() -> dict:
    """Return selected public repository fields from the fixed GitHub endpoint."""
    try:
        response = httpx.get(
            ICARUS_API,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "rdl-testbridge",
            },
            follow_redirects=False,
            timeout=6.0,
        )
        response.raise_for_status()
        data = response.json()
        if data["full_name"] != "steveicarus/iverilog":
            raise ValueError
        return {
            "source": ICARUS_API,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "upstream_date": response.headers.get("date"),
            "http_status": response.status_code,
            "full_name": data["full_name"],
            "project_url": data["html_url"],
            "default_branch": data["default_branch"],
            "license_spdx": (data.get("license") or {}).get("spdx_id"),
            "pushed_at": data["pushed_at"],
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise ExternalUnavailable("Icarus repository metadata is unavailable from GitHub") from None
