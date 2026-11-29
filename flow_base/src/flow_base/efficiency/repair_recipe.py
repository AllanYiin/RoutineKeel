"""Named, semantics-preserving Graph changes eligible for automatic isolated trials."""

from copy import deepcopy

from ..blueprints.source import require

BATCH_ADAPTER = "routinekeel.text_upper_sequence_batch@1.0.0"
BATCH_CAPABILITY = "text.upper_sequence_batch"


def batch_uppercase(graph, target, bindings):
    """Replace an independent scalar foreach with its installed local batch implementation."""
    candidate = deepcopy(graph)
    loop = _node(candidate, target)
    require(loop["kind"] == "foreach" and loop["on_item_failure"] == "failed",
            "此候選須為無逐項決策的獨立 foreach，並維持原失敗語意。")
    body = loop["body"]
    require(len(body["nodes"]) == 1, "含多步相依或審閱的區段不可自動合批。")
    step, = body["nodes"]
    item_port = body["inputs"].get("item", {})
    array_port = loop["outputs"].get("results", {})
    input_port = loop["items"]
    require(input_port.startswith("input://"), "自動合批須使用原流程具大小上限的直接輸入。")
    require(step["kind"] == "task" and step["capability"] == "text.upper"
            and step["capability_version"] in {"1", "1.0.0"} and not step["permissions"]
            and step["side_effect"] == "none" and not step.get("parameters")
            and not step.get("depends_on") and not step.get("capability_requirement")
            and not step.get("evidence") and not loop.get("evidence"),
            "合批目前只適用於可證明獨立、無擴權的內建文字轉換。")
    if bindings is not None:
        binding = bindings.get(f"{target}/{step['id']}", {})
        require(binding.get("provider") == "builtin" and binding.get("tool") == "text.upper",
                "原執行的節點不是內建單筆文字操作。")
    require(len(step["outputs"]) == 1, "單筆文字操作須只有一個輸出埠。")
    port_name, result_port = next(iter(step["outputs"].items()))
    require(set(step["inputs"]) == {"source"} and step["inputs"]["source"]["source"] == "input://item"
            and set(loop["outputs"]) == {"results"}
            and body["outputs"] == {"result": f"artifact://{step['id']}/{port_name}"}
            and item_port.get("type") == result_port.get("type") == "string"
            and array_port.get("type") == "array" and (array_port.get("items") or {}).get("type") == "string",
            "輸入或輸出須可與既有文字批次合約等價對映。")
    require(loop["max_items"] <= 100 and loop["limits"]["max_work"] >= loop["max_items"],
            "原項目或工作量限制無法由此批次合約等價保留。")
    require(not any(target in composition.get("members", {})
                    for composition in graph["provenance"].get("pattern_compositions", [])),
            "此節點屬於已確認的 Pattern，須保留原成員及授權。")
    # A quality policy naming the inner operation needs a separately reviewed mapping.
    policy = graph["quality_contract"].get("execution_review", {})
    from ..runtime import canonical

    require(f'"{target}/{step["id"]}"' not in canonical(policy),
            "原品質政策指向區段內節點，須先核對對映及審閱。")
    sequence_port = {"type": "array", "required": True, "items": {"type": "string"}}
    replacement = {
        "id": target, "kind": "task", "depends_on": loop.get("depends_on", []),
        "capability": BATCH_CAPABILITY, "capability_version": "1.0.0",
        "inputs": {"items": {"source": input_port, "port": sequence_port}},
        "outputs": {"results": array_port, "batch_receipt": {"type": "object", "required": True}},
        "permissions": [], "side_effect": "none",
        "parameters": {"max_items": loop["max_items"], "timeout_seconds": loop["limits"]["timeout_seconds"]},
        "capability_requirement": {
            "id": target, "capability": BATCH_CAPABILITY, "version": "1.0.0", "required": True,
            "portability": "pinned", "pinned_adapter": BATCH_ADAPTER, "execution_loci": ["local_runtime"],
            "constraints": {"offline_only": True, "max_cost_micro_usd": 0},
        },
    }
    candidate["graph_contract_version"] = "2.3"
    candidate["nodes"] = [replacement if node["id"] == target else node for node in candidate["nodes"]]
    return candidate, BATCH_ADAPTER


def requalify_device(graph, target, selected_adapter):
    """Re-observe the original pinned local binding and its already selected device."""
    candidate = deepcopy(graph)
    node = _node(candidate, target)
    rule = node.get("capability_requirement") or {}
    device = (node.get("parameters") or {}).get("device")
    require(node["kind"] == "task" and device in {"cpu", "cuda", "gpu", "mps"}
            and rule.get("pinned_adapter") and rule.get("pinned_adapter") == selected_adapter
            and rule.get("execution_loci") == ["local_runtime"]
            and node["side_effect"] == "none" and not node["permissions"],
            "重驗須使用原先已指定裝置且固定的本機唯讀綁定。")
    return candidate, selected_adapter


def _node(graph, target):
    require(isinstance(target, str) and 1 <= len(target) <= 120, "請指定原 Graph 節點")
    node = next((node for node in graph["nodes"] if node["id"] == target), None)
    require(node is not None, "具名修正目前需要可追溯的根 Graph 節點。")
    return node
