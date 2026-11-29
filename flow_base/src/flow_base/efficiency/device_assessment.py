"""Evaluate device compatibility and placement from explicitly scoped measurements."""


def visibility(row):
    selected, observed, device = _scope(row)
    host, visible = device.get("host_backends"), device.get("visible_backends")
    if row["requested_device"] == "cpu" or device.get("visibility_masked") is True:
        return "not_applicable", device
    if not selected or selected == "cpu":
        return "needs_evidence", device
    if selected == observed:
        return "pass", device
    if host is not None and selected in host and visible is not None and selected not in visible:
        return "warning", device
    return "needs_evidence", device


def compatibility(row):
    selected, observed, device = _scope(row)
    supported, host = device.get("engine_backends"), device.get("host_backends")
    if selected == "cpu":
        return "not_applicable", device
    if selected and device.get("engine") and device.get("engine_version"):
        if selected == observed:
            return "pass", device
        if supported is not None and host is not None and selected in host and selected not in supported:
            return "warning", device
    return "needs_evidence", device


def placement(row):
    _, observed, device = _scope(row)
    gpu, cpu, intended = (device.get(key) for key in ("gpu_operators", "cpu_operators", "intentional_cpu_operators"))
    if observed == "cpu":
        return "not_applicable", device
    if gpu is None or cpu is None or intended is None or intended > cpu or not gpu + cpu:
        return "needs_evidence", device
    unexpected = cpu - intended
    return ("warning" if unexpected and unexpected * 5 >= gpu + unexpected else "pass"), device


def allocation(row):
    _, observed, device = _scope(row)
    if observed == "cpu":
        return "not_applicable", device
    selected, allowed, required, available = (device.get(key) for key in (
        "selected_identity", "allocated_identities", "required_memory_bytes", "available_memory_bytes",
    ))
    if device.get("allocation_enforced") is not True:
        return "needs_evidence", device
    if selected is not None and allowed is not None and selected not in allowed:
        return "warning", device
    if required is not None and available is not None and required > available:
        return "warning", device
    if selected is not None and allowed is not None and required is not None and available is not None:
        return "pass", device
    return "needs_evidence", device


def environment(row):
    _, _, device = _scope(row)
    expected, observed = (device.get(key) for key in ("qualified_environment", "observed_environment"))
    if expected is None or observed is None:
        return "needs_evidence", device
    return ("pass" if expected == observed else "warning"), device


def _scope(row):
    return row.get("selected_device"), row.get("observed_device"), (row.get("profiling") or {}).get("device", {})
