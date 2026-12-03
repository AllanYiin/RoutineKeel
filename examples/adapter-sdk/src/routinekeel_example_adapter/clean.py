"""A deterministic cleanup step with a declared input failure."""

from routinekeel_contracts.adapter_sdk import AdapterError


def normalize(inputs, parameters):
    cleaned = " ".join(inputs["text"].split())
    if not cleaned:
        raise AdapterError("input_rejected")
    return {"cleaned": cleaned}
