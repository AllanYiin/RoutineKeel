"""Determine what a measured scheduling window supports."""


def cpu_threads(facts):
    workers, threads, slots = (facts.get(key) for key in ("parallel_workers", "threads_per_worker", "cpu_slots"))
    if not workers or not threads or not slots:
        return "needs_evidence"
    return "warning" if workers * threads > slots else "pass"


def accelerator_contention(facts):
    overlap, concurrent, solo = (facts.get(key) for key in ("overlapping_runs", "concurrent_oom_events", "solo_oom_events"))
    if overlap is None or concurrent is None or solo is None or overlap < 2:
        return "needs_evidence"
    if concurrent > 0 and solo == 0:
        return "warning"
    return "pass" if concurrent == solo == 0 else "needs_evidence"


def backpressure(facts):
    bounded = facts.get("bounded_producer")
    if bounded is False and facts.get("queue_growth_items", 0) > 0:
        return "warning"
    items, byte_count, limit, byte_limit = (facts.get(key) for key in (
        "inflight_items", "inflight_bytes", "inflight_limit", "inflight_byte_limit",
    ))
    if bounded is not True or None in (items, byte_count, limit, byte_limit):
        return "needs_evidence"
    return "warning" if items > limit or byte_count > byte_limit else "pass"


def provider_rate(facts):
    responses, early = facts.get("rate_limit_responses"), facts.get("early_retries")
    if early or responses and facts.get("requests_shared_quota") is False:
        return "warning"
    if facts.get("requests_shared_quota") is True and responses is not None and early == 0:
        return "pass"
    return "needs_evidence"


def interactive_wait(facts):
    wait, limit = facts.get("interactive_wait_ms"), facts.get("interactive_limit_ms")
    if facts.get("mixed_priority") is not True or wait is None or limit is None:
        return "needs_evidence"
    return "warning" if wait > limit else "pass"


def idle_allocation(facts):
    held = facts.get("held_during_wait_ms")
    if held and facts.get("other_run_waiting"):
        return "warning"
    if held == 0 and facts.get("allocation_released") is True:
        return "pass"
    return "needs_evidence"


def sharding(facts):
    startup, work, longest, shards = (facts.get(key) for key in (
        "startup_ms", "work_ms", "longest_shard_ms", "shards",
    ))
    if startup is None or not work or longest is None or not shards or longest > work:
        return "needs_evidence"
    return "warning" if startup >= work or shards >= 3 and longest * 5 >= work * 4 else "pass"
