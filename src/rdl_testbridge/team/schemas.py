"""Input schemas shared by REST routes and MCP tool discovery."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


Action = Literal["dry_run", "approve", "reject", "execute", "retry"]
Variant = Literal["reference", "faulty"]
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateInput(StrictInput):
    request: Annotated[str, Field(min_length=1, max_length=4000)]
    project: Literal["caliptra", "counter", "pll", "fifo", "workspace"] = "caliptra"
    extra: list[Annotated[int, Field(strict=True, ge=0, le=2**53-1)]] = Field(default_factory=list, max_length=256)
    parent: Annotated[str, Field(pattern="^[0-9a-f]{32}$")] | None = None
    variant: Variant = "reference"


class ActionInput(StrictInput):
    digest: Digest | None = None
