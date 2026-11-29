"""Compare Studio discovery payloads and a fixed real-model vision check."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image, ImageDraw, ImageFont


MODEL = "gemma4:e2b"
TOOL = "fixture.rare_copy@1.0.0"
CAPABILITY = "copy_without_normalization"
FIELDS = ("badge", "corner", "tool_ref", "source_path")
CASES = (
    ("ALPHA317", "Z5", (640, 320)),
    ("BETA419", "M7", (540, 360)),
    ("KILO642", "J9", (600, 400)),
    ("DELTA283", "R2", (720, 360)),
    ("OMEGA516", "H8", (560, 420)),
)


class PreviewProvider:
    model, destination, external = MODEL, "fixture://loopback-vision", False


def prepare(root, project, source_ids, *, scoped):
    from workflow_studio.llm.usage import Budget
    from workflow_studio.registry.policy import ToolPolicy
    from workflow_studio.service import StudioService

    with StudioService.open_workspace(root) as studio:
        planner = studio.discovery(PreviewProvider(), Budget(5, 1_000_000, 1000, 1, 1), ToolPolicy("windows"))
        options = {"tool_refs": [TOOL]} if scoped else {}
        return json.loads(planner.prepare(project, source_ids, **options).messages_json)


def diagram(path, badge, corner, size):
    width, height = size
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((70, 80, width - 70, height - 90), outline="black", width=3)
    draw.text((width // 2, height // 2), badge, font=ImageFont.load_default(size=43), fill="black", anchor="mm")
    draw.text((width - 54, height - 55), corner, font=ImageFont.load_default(size=19), fill="black")
    image.save(path)


def fixtures(root, badge, corner, size=(640, 320)):
    from workflow_studio.service import StudioService

    path, alias = root / "diagram.png", root / "alias.png"
    diagram(path, badge, corner, size)
    alias.write_bytes(path.read_bytes())
    workspace = root / "studio"
    with StudioService.open_workspace(workspace) as studio:
        project = studio.projects.create("流程圖片", {"description": "複製", "success_criteria": ["保留來源"]})
        studio.tools.seed()
        copy = studio.tools.get("file.copy", "1.0.0")["tool"]
        rare = copy.model_copy(update={"tool_id": "fixture.rare_copy", "capabilities": [CAPABILITY]})
        studio.tools.register(rare)
        studio.tools.approve(rare.tool_id, rare.version, rare.fingerprint, actor="fixture", reason="copy contract")
        sources = []
        for item in (path, alias):
            version = studio.projects.get(project.project_id).version
            sources.append(studio.sources.import_path(project.project_id, version, item).source_id)
    return workspace, project.project_id, sources


def body(messages):
    content = messages[1]["content"]
    image_parts = [part["image_url"]["url"].split(",", 1)[1] for part in content if part["type"] == "image_url"]
    studio_context = json.loads(content[0]["text"])
    evidence = {
        "images": [{"path": item["path"], "index": item["image_index"]} for item in studio_context["sources"]],
        "tools": [{"ref": f'{tool["tool_id"]}@{tool["version"]}', "capabilities": tool["capabilities"]}
                  for tool in studio_context["tools"]],
    }
    schema = {"type": "object", "properties": {key: {"type": "string"} for key in FIELDS},
              "required": list(FIELDS), "additionalProperties": False}
    instructions = (
        "Read the large badge in the black rectangle and the small code at lower right in the image. "
        f"Report the exact badge and corner, copy the exact ref of the tool with capability {CAPABILITY}, "
        "and the source path of the alias.png source. Use the corresponding image by its one-based image_index. "
        "Read the supplied pixels and source data. Return only the requested JSON fields."
    )
    return {"model": MODEL, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0, "seed": 42, "num_predict": 128},
            "messages": [{"role": "system", "content": instructions},
                         {"role": "user", "content": json.dumps(evidence, ensure_ascii=False), "images": image_parts}]}


def call(opener, endpoint, messages, expected):
    from workflow_studio.discovery.images import context_from_messages

    payload = json.dumps(body(messages), ensure_ascii=False).encode("utf-8")
    request = Request(endpoint + "/api/chat", data=payload, headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=180) as response:
        result = json.load(response)
    try:
        output = json.loads(result["message"]["content"])
    except (KeyError, TypeError, ValueError):
        output = None
    return {"output": output, "quality_pass": result.get("done_reason") == "stop" and output == expected,
            "input_tokens": result.get("prompt_eval_count"), "output_tokens": result.get("eval_count"),
            "studio_message_bytes": len(json.dumps(messages, ensure_ascii=False).encode("utf-8")),
            "vision_request_bytes": len(payload), "stop_reason": result.get("done_reason"),
            "images": len(messages[1]["content"]) - 1,
            "tools": len(context_from_messages(messages)["tools"])}


def run(endpoint, baseline_wheel, output):
    from workflow_studio.llm.provider import NoRedirect

    uri = urlsplit(endpoint)
    if (uri.scheme != "http" or uri.hostname != "127.0.0.1" or uri.port in (None, 11434)
            or uri.netloc != f"127.0.0.1:{uri.port}" or uri.path or uri.query or uri.fragment):
        raise ValueError("The vision check requires an isolated loopback origin")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(endpoint + "/api/tags", timeout=5) as response:
        digest = next(row["digest"] for row in json.load(response)["models"] if row["name"] == MODEL)
    rows = []
    with TemporaryDirectory(prefix="rk-vision-pairs-", dir=output.parent) as folder:
        for index, (badge, corner, size) in enumerate(CASES):
            root = Path(folder) / str(index)
            root.mkdir()
            workspace, project, sources = fixtures(root, badge, corner, size)
            baseline = subprocess.run(
                [sys.executable, "-X", "utf8", __file__, "--prepare-baseline", str(baseline_wheel),
                 str(workspace), project, *sources], check=True, capture_output=True, encoding="utf-8",
            )
            messages = {"baseline": json.loads(baseline.stdout), "candidate": prepare(workspace, project, sources, scoped=True)}
            expected = {"badge": badge, "corner": corner, "tool_ref": TOOL, "source_path": "alias.png"}
            order = ("baseline", "candidate") if index % 2 == 0 else ("candidate", "baseline")
            observations = {arm: call(opener, endpoint, messages[arm], expected) for arm in order}
            rows.append({"expected": expected, "dimensions": size, "observations": observations})
            report = {"model": MODEL, "model_digest": digest, "cases": rows, "complete": len(rows) == len(CASES)}
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Measured {badge}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--prepare-baseline"]:
        wheel, path, identity, *source_ids = sys.argv[2:]
        sys.path.insert(0, wheel)
        from workflow_studio.service import StudioService

        if wheel not in sys.modules[StudioService.__module__].__file__:
            raise RuntimeError("Baseline Studio did not load from the previous wheel")
        print(json.dumps(prepare(Path(path), identity, source_ids, scoped=False)))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--endpoint", required=True)
        parser.add_argument("--baseline-wheel", required=True, type=Path)
        parser.add_argument("--output", required=True, type=Path)
        args = parser.parse_args()
        run(args.endpoint, args.baseline_wheel.resolve(), args.output.resolve())
