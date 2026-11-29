"""Summarize Run metering without mixing evidence sources or currencies."""

import sqlite3
from collections import Counter
from contextlib import closing
from decimal import Decimal, localcontext

from .evidence import TOKEN_UNITS, _unit_totals
from .metering import decimal_text


def delivery_denominator(runtime, run_id, *, link_graph=False, terminal_graph=None):
    database = runtime.home / "state.sqlite3"
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            result = db.execute(
                """SELECT execution_status, result_status, delivery_status,
                          (SELECT COUNT(*) FROM deliveries d WHERE d.run_id=x.run_id
                           AND d.status IN ('published','superseded') AND d.published_at IS NOT NULL)
                   FROM run_executions x WHERE x.run_id=?""", (run_id,),
            ).fetchone()
            if result is not None and link_graph:
                linked = db.execute(
                    """SELECT DISTINCT p.assessment_id, p.revision
                       FROM graph_published p JOIN graph_assessments a ON a.id=p.assessment_id
                       JOIN run_executions x ON x.run_id=p.run_id JOIN deliveries d ON d.run_id=p.run_id
                       WHERE a.session_id=? AND x.execution_status='succeeded' AND x.delivery_status='published'
                         AND x.result_status IN ('accepted','processed')
                         AND d.status IN ('published','superseded') AND d.published_at IS NOT NULL""",
                    ("job_" + run_id[4:],),
                ).fetchall()
                if linked:
                    return {"state": "qualified", "qualified_deliveries": len(linked), "scope": "graph_session"}
                if terminal_graph in ("failed", "cancelled"):
                    return {"state": terminal_graph, "qualified_deliveries": 0, "scope": "graph_session"}
                preview = db.execute(
                    """SELECT x.result_status FROM graph_previews p JOIN graph_assessments a ON a.id=p.assessment_id
                       JOIN run_executions x ON x.run_id=p.run_id
                       WHERE a.session_id=? AND x.delivery_status='withheld'
                       ORDER BY x.ended_at DESC, x.run_id DESC LIMIT 1""", ("job_" + run_id[4:],),
                ).fetchone()
                if preview:
                    state = preview[0] if preview[0] in ("blocked", "rejected", "review_required") else "withheld"
                    return {"state": state, "qualified_deliveries": 0, "scope": "graph_session"}
    except (OSError, sqlite3.Error):
        result = None
    if result is None:
        return {"state": "unknown", "qualified_deliveries": None}
    execution, quality, delivery, published = result
    if execution == "succeeded" and delivery == "published" and quality in ("accepted", "processed"):
        return {"state": "qualified" if published else "unknown", "qualified_deliveries": published or None}
    if execution in ("failed", "cancelled", "interrupted"):
        return {"state": execution, "qualified_deliveries": 0}
    if quality in ("review_required", "blocked", "rejected", "demonstration"):
        return {"state": quality, "qualified_deliveries": 0}
    return {"state": "pending", "qualified_deliveries": None}


def _unique_requests(scopes):
    requests, conflicts, duplicate_count = {}, set(), 0
    for scope in scopes:
        for row in scope:
            key = row["request_key"]
            if key in requests:
                if row == requests[key]:
                    duplicate_count += 1
                else:
                    conflicts.add(key)
            else:
                requests[key] = row
    return [row for key, row in requests.items() if key not in conflicts], duplicate_count, len(conflicts)


def _tokens(requests):
    return {unit: _unit_totals([row["units"].get(unit) for row in requests]) for unit in TOKEN_UNITS}


def _provider_totals(requests):
    quantities, charges = {}, {}
    outcomes = Counter()
    unset, unknown_charges = 0, 0
    for row in requests:
        if row["settlement_state"] != "final":
            unset += 1
            continue
        metering = row.get("metering") or {}
        outcome = metering.get("outcome", "unknown")
        outcomes[outcome] += 1
        service = metering.get("service_fingerprint") or row.get("provider_fingerprint") or row["request_key"]
        for unit, quantity in metering.get("quantities", {}).items():
            key = service, unit
            quantities[key] = quantities.get(key, Decimal(0)) + Decimal(quantity)
        charge = metering.get("charge")
        if charge is None:
            unknown_charges += 1
            continue
        key = service, charge["currency"], charge["basis"], metering.get("pricing_fingerprint") or ""
        charges[key] = charges.get(key, Decimal(0)) + Decimal(charge["amount"])
    return {
        "provider_quantities": [{"service_fingerprint": service, "unit": unit, "known_quantity": decimal_text(amount)}
                                for (service, unit), amount in sorted(quantities.items())],
        "provider_charges": [{"service_fingerprint": service, "currency": currency, "basis": basis,
                              "pricing_fingerprint": version or None, "known_amount": decimal_text(amount)}
                             for (service, currency, basis, version), amount in sorted(charges.items())],
        "settled_outcomes": dict(sorted(outcomes.items())),
        "unsettled_requests": unset,
        "settled_requests_without_charge": unknown_charges,
    }


def cost_accounting(report, delivery):
    graph = report.get("graph") or {}
    operations = graph.get("external_operations", [])
    scopes = [scope for operation in operations for scope in (
        operation["provider"], *(row["provider"] for row in operation["tool_submissions"]),
    ) if operation["outcome"] != "not_executed"]
    provider, duplicates, conflicts = _unique_requests(scope["requests"] for scope in scopes)
    rounds, local_duplicates, local_conflicts = _unique_requests(row["local_model_rounds"] for row in operations)
    direct = report["registered_workflow_api"]
    with localcontext() as context:
        context.prec = 40
        provider_totals = _provider_totals(provider)
    incomplete = (graph.get("coverage") == "partial" or any(scope["provider_requests"] is None for scope in scopes)
                  or bool(conflicts) or bool(provider_totals["unsettled_requests"]))
    count = delivery["qualified_deliveries"]
    known_charges = provider_totals["provider_charges"]
    estimate = direct["cost_estimates"]["settled_estimates"]
    estimate_known = direct["registered_requests"] > direct["pending_requests"] + estimate["missing_receipts"]
    return {
        "delivery": delivery,
        "registered_api": {"units": direct["units"], "cost_estimates": direct["cost_estimates"],
                           "pricing_observations": direct.get("pricing_observations", []),
                           "requests_without_pricing_id": direct.get("requests_without_pricing_id"),
                           "coverage": direct["coverage"], "known_requests": direct["registered_requests"],
                           "pending_requests": direct["pending_requests"]},
        "tool_providers": {**provider_totals, "token_units": _tokens(provider), "known_requests": len(provider),
                           "deduplicated_requests": duplicates, "conflicting_requests": conflicts,
                           "coverage": "partial" if incomplete else "observed" if scopes else "unknown"},
        "local_models": {"known_requests": len(rounds), "token_units": _tokens(rounds),
                         "deduplicated_requests": local_duplicates, "conflicting_requests": local_conflicts},
        "local_worker_observations": [
            {"event_id": row["event_id"], "action": row["worker_action"], "device": row["observed_device"],
             "items": row["executed_items"], "duration_ms": row.get("duration_ms")}
            for row in report["worker_devices"] if row["scope"] == "worker_execution"
        ],
        "provider_charges_per_qualified_delivery": [
            {**charge, "qualified_deliveries": count, "coverage": "partial" if incomplete
             or provider_totals["settled_requests_without_charge"] else "observed"}
            for charge in known_charges
        ] if count else None,
        "registered_estimate_per_qualified_delivery": {
            "currency": "USD", "unit": "micro_usd", "known_estimate": estimate["known_subtotal"],
            "qualified_deliveries": count,
            "coverage": "observed" if direct["coverage"] == "observed" and not estimate["missing_receipts"] else "partial",
        } if count and estimate_known else None,
    }


def cost_findings(report):
    costs = report.get("cost_accounting")
    if not costs:
        return []
    direct, local, providers = (costs[key] for key in ("registered_api", "local_models", "tool_providers"))
    token_evidence = any(scope["known_requests"] > scope[units]["input_total"]["missing_receipts"]
                         for scope, units in ((direct, "units"), (local, "token_units"), (providers, "token_units")))
    quantities = providers["provider_quantities"]
    ratios = list(costs["provider_charges_per_qualified_delivery"] or [])
    if costs["registered_estimate_per_qualified_delivery"]:
        ratios.append(costs["registered_estimate_per_qualified_delivery"])
    estimated = direct["cost_estimates"]["settled_estimates"]
    costs_known = bool(providers["provider_charges"] or
                       direct["known_requests"] > direct["pending_requests"] + estimated["missing_receipts"])
    return [
        {"rule_id": "COST-07", "rule_version": 1, "scope": "run_metering",
         "verdict": "pass" if token_evidence else "needs_evidence",
         "evidence": {"pricing_groups": len(direct["pricing_observations"]), "local_requests": local["known_requests"]}},
        {"rule_id": "COST-08", "rule_version": 1, "scope": "tool_provider_metering",
         "verdict": "pass" if quantities and providers["coverage"] == "observed"
                    and not providers["settled_requests_without_charge"] else "needs_evidence",
         "evidence": {"quantity_groups": len(quantities), "charge_groups": len(providers["provider_charges"]),
                      "settled_requests_without_charge": providers["settled_requests_without_charge"],
                      "coverage": providers["coverage"]}},
        {"rule_id": "COST-09", "rule_version": 1, "scope": "qualified_run_delivery",
         "verdict": "warning" if costs_known and costs["delivery"]["qualified_deliveries"] == 0 else
                    "pass" if ratios and all(row["coverage"] == "observed" for row in ratios) else "needs_evidence",
         "evidence": {**costs["delivery"], "known_provider_charge_groups": len(providers["provider_charges"])}},
    ]
