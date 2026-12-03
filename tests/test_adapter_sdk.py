"""The public SDK extends the callable contract without replacing legacy adapters."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from flow_base.graph import portable, qualification
from flow_base.runtime import FlowError
from routinekeel_contracts.adapter_sdk import (
    SDK_VERSION,
    AdapterError,
    BindingReview,
    ImplementationAdapter,
    supports_sdk_version,
)
from routinekeel_contracts.graph import Task

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/adapter-sdk"


@pytest.fixture
def sample():
    descriptor = EXAMPLE / "src/routinekeel_example_adapter/clean.adapters.json"
    blueprint = json.loads((EXAMPLE / "blueprint.json").read_text(encoding="utf-8"))
    return json.loads(descriptor.read_text(encoding="utf-8"))["example.clean_text"], blueprint["nodes"][0]


def test_public_sdk_exports_keep_legacy_review_identity_and_descriptor(sample):
    descriptor, _ = sample
    assert qualification.BindingReview is BindingReview
    assert descriptor.pop("sdk_version") == SDK_VERSION
    older = ImplementationAdapter.model_validate(descriptor)
    assert older.sdk_version is None and "sdk_version" not in older.model_dump(mode="json")
    assert supports_sdk_version(None) and supports_sdk_version("1.0.0")
    assert not supports_sdk_version("1.1.0") and not supports_sdk_version("2.0.0")


def test_unsupported_sdk_reports_the_version_before_loading(sample, monkeypatch, tmp_path):
    descriptor, node = sample
    descriptor["sdk_version"] = "2.0.0"
    inventory = {descriptor["tool"]: {"portable": descriptor}}

    def no_adapter(_):
        pytest.fail("Unsupported SDK descriptor reached Adapter loading")

    monkeypatch.setattr(portable, "local_entry", no_adapter)
    observations, rejected = portable._catalog_adapters(Task.model_validate(node), tmp_path, inventory)
    assert observations == []
    assert rejected[0]["code"] == "ADAPTER_SDK_UNSUPPORTED" and rejected[0]["field"] == "sdk_version"


@pytest.mark.parametrize(("kind", "declared", "code"), [
    ("input_rejected", True, "ADAPTER_INPUT_REJECTED"),
    ("execution_failed", True, "ADAPTER_EXECUTION_FAILED"),
    ("input_rejected", False, "CONTRACT_MISMATCH"),
])
def test_public_failure_translates_after_binding(sample, monkeypatch, kind, declared, code):
    descriptor, node = sample
    descriptor["error_codes"] = [kind] if declared else []

    def handler(inputs, parameters):
        raise AdapterError(kind)

    entry = SimpleNamespace(load=lambda: handler)
    monkeypatch.setattr(qualification, "local_entry", lambda adapter: (entry, "installed-fixture"))
    binding = {"provider": "portable_local", "portable_adapter": descriptor, "implementation_hash": "installed-fixture"}
    with pytest.raises(FlowError) as error:
        qualification.execute_local(binding, node, {"text": "fixture"}, {})
    assert error.value.code == code
