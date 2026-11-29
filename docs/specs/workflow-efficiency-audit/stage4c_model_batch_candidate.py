"""Measure matched subtitle cases through the real local MCP tool."""

import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


PROFILES = (("gemma_single", "gemma4:e2b", 1), ("gemma_packed", "gemma4:e2b", 4),
            ("gpt_oss_single", "gpt-oss:20b", 1))
FIXTURES = {
    "short_clear": [
        ("alpha", "en", "The reference ID is ALPHA317.", ("ALPHA317",),
         "The reference ID is ALPHA317."),
        ("beta", "zh-TW", "請保留 C42，確認後再發布。", ("C42",), "請保留 C42，確認後再發布。"),
        ("gamma", "en", "Do not open valve BETA419.", ("BETA419", "Do not"),
         "Do not open valve BETA419."),
        ("delta", "zh-TW", "嗯，請將門檻設為 12 V。", ("12 V",), "請將門檻設為 12 V。"),
    ],
    "conditional_instructions": [
        ("epsilon", "en", "Um, if TEMP7 is below 18 °C, do not reset Q2.",
         ("TEMP7", "below 18 °C", "do not reset", "Q2"), "If TEMP7 is below 18 °C, do not reset Q2."),
        ("zeta", "zh-TW", "呃，只有 A17 顯示未鎖定，才可向左移動 2 mm。",
         ("只有 A17 顯示未鎖定", "向左", "2 mm"), "只有 A17 顯示未鎖定，才可向左移動 2 mm。"),
    ],
    "single_unchanged": [
        ("eta", "zh-TW", "本段讀值為 0.25 mA。", ("0.25 mA",), "本段讀值為 0.25 mA。"),
    ],
    "units_and_negation": [
        ("theta", "en", "The limit is 0.05 mm.", ("0.05 mm",), "The limit is 0.05 mm."),
        ("iota", "zh-TW", "請保持 2.4 GHz 的設定。", ("2.4 GHz",), "請保持 2.4 GHz 的設定。"),
        ("kappa", "en", "Do not enable output S3.", ("Do not", "S3"), "Do not enable output S3."),
        ("lambda", "zh-TW", "開啟閥門前，先確認代碼 R9。", ("代碼 R9",), "開啟閥門前，先確認代碼 R9。"),
        ("mu", "en", "Keep the label µA.", ("µA",), "Keep the label µA."),
    ],
    "mixed_direction": [
        ("nu", "en", "Um, move 3 mm east only when M4 is clear.", ("3 mm east", "only when M4 is clear"),
         "Move 3 mm east only when M4 is clear."),
        ("xi", "zh-TW", "嗯，保持 10 dB，不要調高。", ("10 dB", "不要調高"), "保持 10 dB，不要調高。"),
        ("omicron", "en", "Use the original value U7.", ("U7",), "Use the original value U7."),
    ],
}
COMPLEX_CASES = {"conditional_instructions", "mixed_direction"}


def cases_and_expected():
    cases, expected = [], {}
    for name, rows in FIXTURES.items():
        cases.append({"id": name, "inputs": {"segments": [
            {"id": item, "language": language, "original": source, "preserve": list(preserve),
             "isolation_key": name} for item, language, source, preserve, _ in rows
        ]}})
        expected[name] = [
            {"id": item, "original": source, "revised": revised, "needs_review": False, "deleted": False}
            for item, _, source, _, revised in rows
        ]
    return cases, expected


def compare_quality(observation, expected):
    edits = (observation["output"] or {}).get("edits", [])
    actual = [{key: edit[key] for key in expected[0]} for edit in edits]
    return observation["outcome"] == "succeeded" and actual == expected and all(
        bool(edit["changes"]) == (edit["original"] != edit["revised"]) for edit in edits
    )


def route_summary(attempts):
    measurements = [attempt["measurement"] for attempt in attempts]
    units = {
        key: sum(measured[key] for measured in measurements)
        for key in ("model_calls", "input_tokens", "output_tokens")
        if all(type(measured.get(key)) is int for measured in measurements)
    }
    return {"id": attempts[-1]["id"], "attempts": len(attempts),
            "quality_pass": attempts[-1]["quality_pass"], **units}


def routed_comparison(observations):
    small = {row["id"]: row for row in observations.get("gemma_single", [])}
    large = {row["id"]: row for row in observations.get("gpt_oss_single", [])}
    if small.keys() != FIXTURES.keys() or large.keys() != FIXTURES.keys():
        return {}
    # Recompose observed receipts. The fixture oracle is unavailable in production.
    return {
        "fixture_complexity": [
            route_summary([(large if name in COMPLEX_CASES else small)[name]]) for name in FIXTURES
        ],
        "fixture_quality_escalation": [
            route_summary([row] if row["quality_pass"] else [row, large[name]]) for name, row in small.items()
        ],
    }


async def run(endpoint, output, journal_parent):
    guide = Path(__file__).resolve().parents[3] / "blueprints" / "binding-guides" / "course-video-subtitles"
    sys.path.insert(0, str(guide))
    from observe_course_host import observe

    cases, expected = cases_and_expected()
    observations, facts = {}, {}
    for profile, model, batch_size in PROFILES:
        print(f"Starting {profile}", flush=True)
        with TemporaryDirectory(prefix="rk-copyedit-", dir=journal_parent) as folder:
            report = await observe(cases, Path(folder), batch_size=batch_size, endpoint=endpoint, model=model)
        for row in report["observations"]:
            row["quality_pass"] = compare_quality(row, expected[row["id"]])
        observations[profile] = report["observations"]
        facts[profile] = report["facts"]
        output.write_text(json.dumps({"expected": expected, "profiles": facts, "observations": observations,
                                      "recomposed_routing": routed_comparison(observations)},
                                     ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Finished {profile}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--journal-parent", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.endpoint, args.output, args.journal_parent))
