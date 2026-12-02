"""Data-only declarations a workflow package can provide before installation."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")]
Distribution = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
Credential = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]
Version = Annotated[str, Field(pattern=r"^[0-9]+(?:\.[0-9]+){0,2}$", max_length=24)]
FileReference = Annotated[str, Field(min_length=1, max_length=512)]
Destination = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}(?::[0-9]{1,5})?$")]


class Declaration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PythonRequirement(Declaration):
    minimum: Version
    below: Version


class ToolRequirement(Declaration):
    distribution: Distribution
    version: Distribution | None = None


class HostToolRequirement(Declaration):
    host_tool: Identifier
    version: Distribution | None = None


class ModelRequirement(Declaration):
    name: Identifier
    file: FileReference | None = None


class PathRequirement(Declaration):
    access: Literal["read", "write"]
    path: FileReference


class WorkflowPreflight(Declaration):
    schema_version: Literal[1] = 1
    os: list[Distribution] | None = Field(default=None, max_length=16)
    architecture: list[Distribution] | None = Field(default=None, max_length=16)
    python: PythonRequirement | None = None
    tools: list[ToolRequirement | HostToolRequirement] | None = Field(default=None, max_length=64)
    models: list[ModelRequirement] | None = Field(default=None, max_length=64)
    network: list[Destination] | None = Field(default=None, max_length=64)
    paths: list[PathRequirement] | None = Field(default=None, max_length=64)
    credentials: list[Credential] | None = Field(default=None, max_length=64)
