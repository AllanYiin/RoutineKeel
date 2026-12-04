"""Render Studio flowcharts with a shared Mermaid direction, palette, and symbols."""

import re

NODE_SHAPES = {
    "task": ('["', '"]'),
    "decision": ('{"', '"}'),
    "terminal": ('(["', '"])'),
}
WORKFLOW_STYLE = "fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px,color:#102a52"
BASE_STYLE = "fill:#fef3c7,stroke:#92400e,stroke-width:2px,stroke-dasharray:5 3,color:#492b00"


def _safe_label(value):
    # Use entities rather than allowing user content to become Mermaid syntax.
    value = " ".join(value.split())
    return re.sub(r'[#;"<>&`|\\{}\[\]]', lambda match: f"#{ord(match[0])};", value)


def render_flowchart(nodes, edges, *, title, description):
    lines = [
        "flowchart TD",
        f"  accTitle: {title}",
        f"  accDescr: {description}",
        f"  classDef workflowStep {WORKFLOW_STYLE}",
    ]
    if any(node["owner"] == "base" for node in nodes):
        lines.append(f"  classDef baseStep {BASE_STYLE}")
    for node in nodes:
        left, right = NODE_SHAPES[node["shape"]]
        style = "baseStep" if node["owner"] == "base" else "workflowStep"
        lines.append(f"  {node['id']}{left}{_safe_label(node['label'])}{right}:::{style}")
    for edge in edges:
        kind = edge.get("kind")
        label = edge["label"]
        if kind == "data" and not label:
            label = f"{edge['from_port']} → {edge['to_port']}"
        arrow = "-.->" if kind == "event" else "-->"
        if label:
            arrow += f'|"{_safe_label(label)}"|'
        lines.append(f"  {edge['from']} {arrow} {edge['to']}")
    return "\n".join(lines)
