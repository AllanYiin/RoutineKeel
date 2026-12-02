"""Public authoring contracts for independently distributed local adapters."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from packaging.version import InvalidVersion, Version
from pydantic import JsonValue

from .bindings import EnvironmentBinding, EnvironmentLock, ImplementationAdapter
from .domain_assets import CapabilityPort, CapabilityRequirement

SDK_VERSION = "1.0.0"
ENTRY_POINT_GROUP = "routinekeel.portable_adapters"
AdapterFailure = Literal["input_rejected", "execution_failed"]

__all__ = [
    "ENTRY_POINT_GROUP", "SDK_VERSION", "AdapterError", "AdapterFailure", "AdapterHandler", "AssetStore",
    "BindingReview", "CapabilityPort", "CapabilityRequirement", "EnvironmentBinding", "EnvironmentLock",
    "ImplementationAdapter", "supports_sdk_version",
]


def supports_sdk_version(required: str | None) -> bool:
    """A missing declaration uses the original callable contract."""
    if required is None:
        return True
    try:
        requested = Version(required)
    except InvalidVersion:
        return False
    current = Version(SDK_VERSION)
    return (len(requested.release) == 3 and str(requested) == required and not requested.is_prerelease
            and requested.major == current.major and requested <= current)


class AdapterError(Exception):
    """Report a stable failure category without exposing implementation data."""

    def __init__(self, code: AdapterFailure):
        if code not in {"input_rejected", "execution_failed"}:
            raise ValueError("Unsupported adapter failure category")
        super().__init__(code)
        self.code = code


class AdapterHandler(Protocol):
    def __call__(self, inputs: dict[str, JsonValue], parameters: dict[str, JsonValue], /) -> dict[str, JsonValue]: ...


class AssetStore(Protocol):
    def store(self, path: Path) -> str: ...

    def resolve(self, token: str) -> Path: ...


@dataclass(frozen=True)
class BindingReview:
    """An operator reply bound to the rendered qualification request."""

    request_hash: str
    evidence: str
