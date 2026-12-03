"""Apply the short-video acceptance policy to the approved workflow graph."""
from __future__ import annotations

from copy import deepcopy

from .dialogue import require

WORKFLOW_ID = "script_character_short_video"
SWITCH = "has_supporting_dialogue"
PROVIDER_TOOLS = {
    "generate_cover_frame": ("akool", "image_create"),
    "generate_first_frame": ("akool", "image_create"),
    "synthesize_protagonist": ("elevenlabs", "creative_generate_speech"),
    "synthesize_supporting": ("elevenlabs", "creative_generate_speech"),
    "akool_talking_photo": ("akool", "video_talking_photo_create"),
}
REVIEW_CHECKS = (
    "八句原稿與聲線", "阿寶口型", "來電時的聆聽表演", "畫面只出現阿寶",
    "已確認的角色與服裝", "封面文案", "直式構圖", "字幕文字與對時",
)


def with_production_quality(graph, approved_bindings):
    """Prepare a revised draft using the approved revision's qualified bindings."""
    require(graph.get("workflow", {}).get("id") == WORKFLOW_ID, "成片品質契約不適用此工作流。")
    providers = {}
    for node_id, (service, operation) in PROVIDER_TOOLS.items():
        binding = approved_bindings.get(node_id, {})
        tool = binding.get("tool")
        require(
            isinstance(tool, str) and tool in {
                f"mcp__codex_apps__{service}_{operation}", f"{service}.{operation}",
            } and binding.get("provider") == "desktop_host" and binding.get("version"),
            f"外部步驟尚無核准及驗證的原供應商綁定：{node_id}",
        )
        providers[node_id] = {"tool": tool, "tool_version": binding["version"], "approval_required": True}
    providers["synthesize_supporting"]["when"] = {"switch": SWITCH, "route": "true"}

    consumers = {
        "join_supporting_tracks": {
            "supporting_tracks": {"switch": SWITCH, "routes": {
                "true": "artifact://synthesize_supporting/supporting_tracks",
                "false": "artifact://empty_supporting_tracks/supporting_tracks",
            }},
        },
        "build_dialogue_timeline": {
            "protagonist_tracks": "artifact://synthesize_protagonist/protagonist_tracks",
            "supporting_tracks": "artifact://join_supporting_tracks/supporting_tracks",
        },
        "akool_talking_photo": {
            "first_frame": "artifact://generate_first_frame/first_frame",
            "protagonist_audio": "artifact://build_dialogue_timeline/protagonist_audio",
        },
        "prepend_cover_and_mix": {
            "cover_frame": "artifact://generate_cover_frame/cover_frame",
            "supporting_tracks": "artifact://join_supporting_tracks/supporting_tracks",
            "talking_video": "artifact://akool_talking_photo/talking_video",
            "timeline": "artifact://build_dialogue_timeline/timeline",
        },
        "align_script_and_export_srt": {
            "final_timeline": "artifact://prepend_cover_and_mix/final_timeline",
            "master_video": "artifact://prepend_cover_and_mix/master_video",
        },
        "verify_deliverables": {
            "final_timeline": "artifact://prepend_cover_and_mix/final_timeline",
            "master_video": "artifact://prepend_cover_and_mix/master_video",
            "subtitle_file": "artifact://align_script_and_export_srt/subtitle_file",
        },
    }
    nodes = {node["id"]: node for node in graph["nodes"]}
    require(set(providers) | set(consumers) | {SWITCH} <= nodes.keys(), "核准的短影音流程缺少必要步驟。")
    for node_id, inputs in consumers.items():
        node = nodes[node_id]
        for port, source in inputs.items():
            if isinstance(source, dict):
                matches = (
                    node.get("kind") == "join" and node.get("policy") == "selected_branch"
                    and node.get("switch") == SWITCH and all(
                        node.get("branches", {}).get(name, {}).get(port) == ref for name, ref in source["routes"].items()
                    )
                )
            else:
                matches = node.get("inputs", {}).get(port, {}).get("source") == source
            require(matches, f"短影音步驟的核准素材來源不符：{node_id}/{port}")

    result = deepcopy(graph)
    original_review = result["provenance"].pop("design_review", None)
    if original_review:
        result["provenance"]["previous_design_review_sha256"] = original_review["sha256"]
    result["outputs"]["cover_file"] = "artifact://generate_cover_frame/cover_frame"
    require(set(result["outputs"]) == {"cover_file", "video_file", "subtitle_file"}, "成片交付物與核准範圍不符。")
    expected = {
        "cover_file": "artifact://generate_cover_frame/cover_frame",
        "subtitle_file": "artifact://verify_deliverables/subtitle_file",
        "video_file": "artifact://verify_deliverables/video_file",
    }
    require(result["outputs"] == expected, "成片交付物指向不同的執行步驟。")
    for case in result["quality_contract"].get("golden_cases", []):
        case["expected"]["cover_file"] = {"$artifact": True}
    result["quality_contract"]["production_provenance"] = {
        "version": 1, "providers": providers, "consumers": consumers,
        "released_outputs": expected, "review_checks": list(REVIEW_CHECKS),
    }
    result["quality_contract"]["review_policy"] = {"required": True}
    return result
