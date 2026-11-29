"""Plan ordered batches under an adapter's measured memory model."""


def plan_padded_batches(sizes, *, available_bytes, resident_bytes, bytes_per_unit, max_items):
    """Project peak padded memory and explicitly retain unadmitted item positions."""
    if any(type(value) is not int or value < 0 for value in (available_bytes, resident_bytes)):
        raise ValueError("memory bounds must be nonnegative integers")
    if any(type(value) is not int or value <= 0 for value in (bytes_per_unit, max_items)):
        raise ValueError("batch limits must be positive integers")
    unit_limit = max(0, available_bytes - resident_bytes) // bytes_per_unit
    batches, unadmitted = [], []
    members, largest, useful = [], 0, 0
    for position, size in enumerate(sizes):
        if type(size) is not int or size < 0:
            raise ValueError("item sizes must be nonnegative integers")
        if resident_bytes > available_bytes or size > unit_limit:
            if members:
                batches.append(_batch(members, largest, useful, resident_bytes, bytes_per_unit))
                members, largest, useful = [], 0, 0
            unadmitted.append({"position": position, "size": size})
            continue
        if members and (len(members) >= max_items or max(largest, size) * (len(members) + 1) > unit_limit):
            batches.append(_batch(members, largest, useful, resident_bytes, bytes_per_unit))
            members, largest, useful = [], 0, 0
        members.append(position)
        largest = max(largest, size)
        useful += size
    if members:
        batches.append(_batch(members, largest, useful, resident_bytes, bytes_per_unit))
    return {"batches": batches, "unadmitted": unadmitted, "unit_limit": unit_limit,
            "available_bytes": available_bytes, "resident_bytes": resident_bytes, "bytes_per_unit": bytes_per_unit}


def _batch(positions, largest, useful, resident, bytes_per_unit):
    padded = largest * len(positions)
    return {"positions": positions, "padded_units": padded - useful, "useful_units": useful,
            "projected_bytes": resident + padded * bytes_per_unit}
