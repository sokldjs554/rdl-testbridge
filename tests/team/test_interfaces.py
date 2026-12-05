"""End-to-end identity and schema checks across HTTP and real MCP stdio."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import socket
import sys
import threading
import time

import httpx
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest
import uvicorn

from rdl_testbridge.team.api import app

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def identities(tmp_path, monkeypatch):
    records = [
        {"actor": role + "-user", "role": role, "token": secrets.token_urlsafe(32)}
        for role in ("viewer", "reviewer", "engineer")
    ]
    monkeypatch.setenv("ADT_IDENTITIES", json.dumps(records))
    monkeypatch.setenv("ADT_DB_PATH", str(tmp_path / "test.sqlite3"))
    monkeypatch.delenv("ADT_LLM_BASE_URL", raising=False)
    return {r["role"]: r["token"] for r in records}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_http_identity_authentication_schema_and_roles(identities):
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=bearer("unknown")).status_code == 401
    assert client.get("/me", headers=bearer(identities["viewer"])).json() == {
        "role": "viewer", "actor": "viewer-user",
    }
    viewer = bearer(identities["viewer"])
    engineer = bearer(identities["engineer"])
    message = {"project":"fifo", "request": "Test FIFO boundary conditions"}
    assert client.post("/runs", json=message, headers=viewer).status_code == 403
    for extra in ({"role": "reviewer"}, {"actor": "someone"}, {"variant": "unknown"}):
        assert client.post("/runs", json={**message, **extra}, headers=engineer).status_code == 422
    created = client.post("/runs", json=message, headers=engineer)
    assert created.status_code == 201
    run = created.json()
    assert run["created_by"] == "engineer-user"
    assert client.get(f"/runs/{run['id']}", headers=viewer).json() == run


def test_unconfigured_or_ambiguous_registry_denies_access(monkeypatch):
    client = TestClient(app)
    monkeypatch.delenv("ADT_IDENTITIES", raising=False)
    assert client.get("/me", headers=bearer("missing")).status_code == 401
    record = {"actor": "a", "role": "viewer", "token": "ambiguous"}
    monkeypatch.setenv("ADT_IDENTITIES", json.dumps([record, {**record, "role": "reviewer"}]))
    assert client.get("/me", headers=bearer(record["token"])).status_code == 503


def test_external_failure_is_reported_by_authenticated_route(identities, monkeypatch):
    def offline(*args, **kwargs):
        raise httpx.ConnectError("Unavailable during this test")

    monkeypatch.setattr("rdl_testbridge.team.external.httpx.get", offline)
    client = TestClient(app)
    assert client.get("/tools/icarus").status_code == 401
    response = client.get("/tools/icarus", headers=bearer(identities["viewer"]))
    assert response.status_code == 502
    assert "GitHub" in response.json()["detail"]


@pytest.fixture
def api_url(identities):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            yield "http://127.0.0.1:" + str(listener.getsockname()[1])
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()


@asynccontextmanager
async def session(url, token):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "rdl_testbridge.team.mcp_server"], cwd=ROOT,
        env={"ADT_API_URL": url, "ADT_MCP_TOKEN": token},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        yield client


def test_stdio_roundtrip_uses_api_identity_and_rejects_bad_calls(identities, api_url, monkeypatch):
    # This transport test stops at approval and runs without a simulator installation.
    monkeypatch.setattr("rdl_testbridge.team.workflow._preflight", lambda plan: {"input_hashes": plan["input_hashes"]})

    async def exercise():
        async with session(api_url, identities["engineer"]) as engineer:
            tools = await engineer.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "create_run", "act_on_run", "get_run", "get_icarus_metadata",
            }
            request = {"project":"fifo", "request": "Check simultaneous operations at FIFO capacity"}
            spoof = await engineer.call_tool("create_run", {**request, "role": "reviewer"})
            assert spoof.isError and "Additional properties" in spoof.content[0].text
            bad_variant = await engineer.call_tool("create_run", {**request, "variant": "unlisted"})
            assert bad_variant.isError
            response = await engineer.call_tool("create_run", request)
            assert not response.isError
            run = response.structuredContent
            assert run["created_by"] == "engineer-user"
            run_id = {"run_id": run["id"]}
            preview = await engineer.call_tool("act_on_run", {**run_id, "action": "dry_run"})
            assert not preview.isError
            assert preview.structuredContent["status"] == "awaiting_approval"
            approval = {**run_id, "action": "approve", "digest": preview.structuredContent["digest"]}
            refused = await engineer.call_tool("act_on_run", approval)
            assert refused.isError and "403" in refused.content[0].text

        async with session(api_url, identities["reviewer"]) as reviewer:
            approved = await reviewer.call_tool("act_on_run", approval)
            assert not approved.isError
            assert approved.structuredContent["approved_by"] == "reviewer-user"
            persisted = await reviewer.call_tool("get_run", run_id)
            assert persisted.structuredContent["status"] == "approved"

        async with session(api_url, "invalid") as unknown:
            refused = await unknown.call_tool("get_run", run_id)
            assert refused.isError and "401" in refused.content[0].text

    asyncio.run(exercise())
