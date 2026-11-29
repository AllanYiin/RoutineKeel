"""Bounded quantities and charges for provider-reported tool usage."""

import re
from decimal import Decimal

from ..runtime import digest

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_UNIT = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
_NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,9})?")
_CURRENCY = re.compile(r"[A-Z]{3}")


def _reference(value, projected):
    if not isinstance(value, str):
        return None
    if projected:
        return value if _FINGERPRINT.fullmatch(value) else None
    return digest(value) if 1 <= len(value) <= 256 else None


def decimal_text(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _quantity(value):
    if type(value) is int and 0 <= value < 10**12:
        value = str(value)
    if isinstance(value, str) and _NUMBER.fullmatch(value):
        return decimal_text(Decimal(value))
    return None


def safe_metering(value, *, projected=False):
    """Normalize one final cumulative billing observation; absence stays unknown."""
    if not isinstance(value, dict):
        return None
    service_key = "service_fingerprint" if projected else "service"
    version_key = "pricing_fingerprint" if projected else "pricing_version"
    service = _reference(value.get(service_key), projected)
    version = _reference(value.get(version_key), projected)
    quantities = value.get("quantities", {})
    if not isinstance(quantities, dict) or len(quantities) > 16:
        return None
    units = {}
    for unit, amount in quantities.items():
        quantity = _quantity(amount)
        if not isinstance(unit, str) or not _UNIT.fullmatch(unit) or quantity is None:
            return None
        units[unit] = quantity
    charge = value.get("charge")
    clean_charge = None
    if charge is not None:
        if not isinstance(charge, dict):
            return None
        amount, currency, basis = _quantity(charge.get("amount")), charge.get("currency"), charge.get("basis")
        if amount is None or not isinstance(currency, str) or not _CURRENCY.fullmatch(currency) or basis not in (
            "provider_reported", "estimated",
        ):
            return None
        clean_charge = {"amount": amount, "currency": currency, "basis": basis}
    if not units and clean_charge is None:
        return None
    outcome = value.get("outcome")
    return {"quantities": dict(sorted(units.items())), "charge": clean_charge,
            "service_fingerprint": service, "pricing_fingerprint": version,
            "outcome": outcome if outcome in ("succeeded", "failed", "cancelled") else "unknown"}
