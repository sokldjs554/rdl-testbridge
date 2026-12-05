"""HTTP transport for the approval-gated RTL workbench."""

import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .auth import Identity, IdentityConfigError, authenticate, db_path
from .external import ExternalUnavailable, get_icarus_metadata
from .schemas import Action, ActionInput, CreateInput
from .workflow import DomainError, Workbench

app = FastAPI(title="RDL TestBridge", version="0.1.0")
bearer = HTTPBearer(auto_error=False)

def get_identity(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Identity:
    try:
        identity = authenticate(credentials.credentials if credentials else None)
    except IdentityConfigError as exc:
        raise HTTPException(503, str(exc)) from None
    if identity is None:
        raise HTTPException(401, "Valid bearer token required", headers={"WWW-Authenticate": "Bearer"})
    return identity


CurrentIdentity = Annotated[Identity, Depends(get_identity)]


@app.exception_handler(DomainError)
async def domain_error(_request: Request, exc: DomainError):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.exception_handler(ExternalUnavailable)
async def upstream_error(_request: Request, exc: ExternalUnavailable):
    return JSONResponse({"detail": str(exc)}, status_code=502)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/me")
def me(identity: CurrentIdentity):
    return identity


@app.post("/runs", status_code=201)
def create_run(data: CreateInput, identity: CurrentIdentity):
    return Workbench(db_path()).create(identity.actor, identity.role, data.request, data.variant, data.project, data.extra, data.parent)


@app.get("/runs/{run_id}")
def get_run(run_id: str, identity: CurrentIdentity):
    return Workbench(db_path()).get(run_id)


@app.post("/runs/{run_id}/actions/{action}")
def act_on_run(run_id: str, action: Action, identity: CurrentIdentity, data: ActionInput | None = None):
    return Workbench(db_path()).act(run_id, action, identity.actor, identity.role, data.digest if data else None)


@app.get("/tools/icarus")
def icarus(identity: CurrentIdentity):
    return get_icarus_metadata()

@app.get("/runs")
def list_runs(identity: CurrentIdentity):
    return Workbench(db_path()).recent()


def main():
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)

# Use the same console assets as the public edition. Native requests stay on this origin.
assets = Path(os.environ.get("ADT_WEB_ROOT", Path(__file__).resolve().parents[3] / "docs/demo"))
if assets.is_dir():
    app.mount("/console", StaticFiles(directory=assets, html=True), name="console")


@app.get("/", include_in_schema=False)
def console():
    return RedirectResponse("/console/?team=1" if assets.is_dir() else "/docs")
