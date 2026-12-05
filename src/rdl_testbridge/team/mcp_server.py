"""MCP stdio client for a separately trusted RDL TestBridge API."""

import asyncio
import os
from typing import Annotated
from urllib.parse import quote, urlsplit

import httpx
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import Field

from .schemas import Action, CreateInput, Digest, StrictInput


class RunInput(StrictInput):
    run_id: Annotated[str, Field(pattern="^[0-9a-f]{32}$")]


class RunActionInput(RunInput):
    action: Action
    digest: Digest | None = None


TOOLS = (
    ("create_run", "Create a SystemRDL or FIFO verification proposal as an engineer.", CreateInput),
    ("get_run", "Read a run, including its plan, evidence and audit events.", RunInput),
    ("act_on_run", "Apply a workflow action using the client's bound identity.", RunActionInput),
    ("get_icarus_metadata", "Fetch live simulator project provenance from GitHub.", StrictInput),
)


def make_server(api: httpx.AsyncClient) -> Server:
    server = Server("rdl-testbridge")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(name=name, description=description, inputSchema=model.model_json_schema())
            for name, description, model in TOOLS
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> dict:
        try:
            if name == "get_icarus_metadata":
                response = await api.get("/tools/icarus")
            elif name == "create_run":
                response = await api.post("/runs", json=arguments)
            elif name == "get_run":
                response = await api.get("/runs/" + quote(arguments["run_id"], safe=""))
            elif name == "act_on_run":
                response = await api.post(
                    f"/runs/{arguments['run_id']}/actions/{arguments['action']}",
                    json={"digest": arguments.get("digest")},
                )
            else:
                raise ValueError("Unknown tool")
        except httpx.HTTPError:
            raise ValueError("RDL TestBridge API is unavailable") from None

        if not response.is_success:
            try:
                detail = response.json()["detail"]
            except (ValueError, KeyError, TypeError):
                detail = "API request failed"
            raise ValueError(f"{response.status_code} {detail}")
        return response.json()

    return server


async def main() -> None:
    token = os.environ.get("ADT_MCP_TOKEN")
    if not token:
        raise SystemExit("Configure ADT_MCP_TOKEN for this client")
    url = os.environ.get("ADT_API_URL", "http://127.0.0.1:8000")
    parsed = urlsplit(url)
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not parsed.hostname or not (parsed.scheme == "https" or (loopback and parsed.scheme == "http")):
        raise SystemExit("Use a loopback HTTP URL or HTTPS for ADT_API_URL")
    async with httpx.AsyncClient(
        base_url=url, headers={"Authorization": f"Bearer {token}"},
        follow_redirects=False, timeout=90,
    ) as api:
        server = make_server(api)
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())


def entry():
    asyncio.run(main())


if __name__ == "__main__":
    entry()
