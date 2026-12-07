"""Read a deliberately restricted Paradoxism authoring format without loading Python."""

import ast
import re
from hashlib import sha256

from routinekeel_contracts.graph import CollectionExecution
from routinekeel_contracts.graph_validator import validate_blueprint

from ..contracts import StudioError
from .n8n import read_source

PROFILE = "paradoxism-python@1"
MAX_BYTES = 128 * 1024
_MODE = {
    "PForEach": "foreach",
    "PMap": "map",
    "PFilter": "filter",
    "PCombinations": "combinations",
    "PBranch": "branch",
    "PAccumulate": "accumulate",
}
_KEYWORDS = {
    "max_workers": "max_in_flight",
    "max_retries": "max_attempts",
    "delay": "retry_delay_seconds",
    "rate_limit_per_minute": "starts_per_minute",
    "r": "combination_size",
}
_PORTS = {"str": "string", "int": "integer", "float": "number", "bool": "boolean", "dict": "object"}
_COMPARISONS = {ast.Eq: "equals", ast.Lt: "less_than", ast.Gt: "greater_than"}


class UnsupportedSource(ValueError):
    def __init__(self, node, message):
        super().__init__(message)
        self.line = getattr(node, "lineno", 1)
        self.end_line = getattr(node, "end_lineno", self.line)


def _expect(condition, node, message):
    if not condition:
        raise UnsupportedSource(node, message)


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return ""


def _port(annotation):
    name = _name(annotation)
    if name in _PORTS:
        return {"type": _PORTS[name]}
    if isinstance(annotation, ast.Subscript) and _name(annotation.value) == "list":
        return {"type": "array", "items": _port(annotation.slice)}
    raise UnsupportedSource(annotation, "輸入及輸出須標註可映射的純量或 list 型別。")


def _binding(port, name):
    return {"source": f"input://{name}", "port": port}


def _task(identity, tool, inputs, result, parameters=None):
    return {
        "id": identity,
        "kind": "task",
        "capability": tool,
        "capability_version": "1",
        "inputs": inputs,
        "outputs": {"result": result},
        "permissions": [],
        "side_effect": "none",
        "parameters": parameters or {},
    }


def _callback(callback, item, key):
    name = _name(callback)
    if name == "str.upper" and item["type"] == "string":
        return _task(key, "text.upper", {"source": _binding(item, "item")}, item)
    if (
        name == "str"
        and item["type"] == "string"
        or name in {"list", "tuple"}
        and item["type"] == "array"
    ):
        return _task(key, "json.identity", {"source": _binding(item, "item")}, item)
    raise UnsupportedSource(callback, "作用函式尚無可驗證的工具對映，請在原草稿具名綁定。")


def _predicate(callback, item):
    _expect(isinstance(callback, ast.Lambda), callback, "篩選只支援單一具名項目與常值的比較。")
    args, expr = callback.args, callback.body
    _expect(
        len(args.args) == 1
        and not (args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults)
        and isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and type(expr.ops[0]) in _COMPARISONS
        and _name(expr.left) == args.args[0].arg
        and isinstance(expr.comparators[0], ast.Constant)
        and type(expr.comparators[0].value) in {bool, int, float, str},
        callback,
        "篩選只接受等值或數值大小比較。",
    )
    return _task(
        "item_test",
        "data.predicate",
        {"value": _binding(item, "item")},
        {"type": "boolean"},
        {
            "predicate": {
                "source": "input://value",
                "op": _COMPARISONS[type(expr.ops[0])],
                "value": expr.comparators[0].value,
            }
        },
    )


def _settings(call, mode):
    values = {"mode": mode}
    keywords = [item.arg for item in call.keywords]
    _expect(len(set(keywords)) == len(keywords), call, "集合設定不可重複指定同一欄位。")
    for item in call.keywords:
        _expect(isinstance(item.value, ast.Constant), item, "集合設定只接受可核對的常值。")
        value = item.value.value
        if item.arg == "output_type":
            _expect(
                mode in {"foreach", "combinations", "branch", "accumulate"} and value == "list",
                item,
                "此模式的輸出型式需要人工校閱。",
            )
        else:
            _expect(
                item.arg in _KEYWORDS and type(value) is int, item, "集合設定超出首版可映射範圍。"
            )
            values[_KEYWORDS[item.arg]] = value
    if mode == "combinations" and len(call.args) == 3:
        size = call.args[2]
        _expect(
            isinstance(size, ast.Constant)
            and type(size.value) is int
            and "combination_size" not in values,
            size,
            "組合長度需為單一整數常值。",
        )
        values["combination_size"] = size.value
    if mode == "branch":
        _expect(
            any(item.arg == "output_type" for item in call.keywords),
            call,
            "分支預設字典輸出需要人工校閱；可指定 list。",
        )
        values["branches"] = [f"branch_{i}" for i, _ in enumerate(call.args[0].elts, 1)]
    try:
        return CollectionExecution.model_validate(values).model_dump(mode="json", exclude_none=True)
    except ValueError as error:
        raise UnsupportedSource(call, "集合參數與 RoutineKeel 對應模式的安全上限不符。") from error


def _lower_function(function):
    _expect(not function.decorator_list, function, "裝飾器的模型、權限與資料範圍需要人工綁定。")
    signature = function.args
    _expect(
        len(signature.args) == 1
        and not (
            signature.posonlyargs
            or signature.kwonlyargs
            or signature.defaults
            or signature.vararg
            or signature.kwarg
        ),
        function,
        "只匯入單一具名、有型別的集合輸入。",
    )
    argument = signature.args[0]
    _expect(
        re.fullmatch(r"[a-z][a-z0-9_]{0,63}", argument.arg),
        argument,
        "輸入須使用具名資料埠識別碼。",
    )
    source, result = _port(argument.annotation), _port(function.returns)
    _expect(
        source["type"] == result["type"] == "array", function, "集合輸入輸出須明確宣告為 list。"
    )
    # A docstring is authoring data. Its contents are neither called nor exposed in the preview.
    statements = (
        function.body[1:] if ast.get_docstring(function, clean=False) is not None else function.body
    )
    _expect(
        len(statements) == 1 and isinstance(statements[0], ast.Return),
        function,
        "首版支援明確回傳集合呼叫；其他分支或流程須在原設計補接。",
    )
    call = statements[0].value
    if (
        isinstance(call, ast.Call)
        and _name(call.func) == "list"
        and len(call.args) == 1
        and not call.keywords
    ):
        call = call.args[0]
        _expect(
            isinstance(call, ast.Call) and _name(call.func) == "PMap",
            statements[0],
            "只可對逐項轉換具體化結果。",
        )
    _expect(
        isinstance(call, ast.Call) and _name(call.func) in _MODE,
        statements[0],
        "找不到支援的 Paradoxism 集合呼叫。",
    )
    mode = _MODE[_name(call.func)]
    _expect(
        len(call.args) == 2 or mode == "combinations" and len(call.args) == 3,
        call,
        "集合呼叫參數不明確。",
    )
    _expect(_name(call.args[1]) == argument.arg, call, "集合來源須為已宣告的直接輸入。")
    callback, item = call.args[0], source["items"]
    if mode == "branch":
        _expect(
            isinstance(callback, (ast.List, ast.Tuple)) and 1 <= len(callback.elts) <= 32,
            callback,
            "分支需要一份具名工作清單。",
        )
    execution = _settings(call, mode)
    child_inputs = {"item": item}
    if mode == "filter":
        steps = [_predicate(callback, item)]
    elif mode == "combinations":
        child_inputs["item"] = source
        steps = [_callback(callback, source, "item_action")]
    elif mode == "branch":
        steps = [
            _callback(task, item, alias)
            for task, alias in zip(callback.elts, execution["branches"], strict=True)
        ]
    elif mode == "accumulate":
        operation = {"operator.add": "add", "operator.sub": "subtract"}.get(_name(callback))
        _expect(
            operation is not None and item["type"] in {"integer", "number"},
            callback,
            "累計只映射可驗證的具名數值運算，其他函式需要人工校閱。",
        )
        child_inputs["accumulator"] = item
        steps = [
            _task(
                "item_action",
                "data.combine",
                {"left": _binding(item, "accumulator"), "right": _binding(item, "item")},
                item,
                {"operation": operation},
            )
        ]
    else:
        steps = [_callback(callback, item, "item_action")]
    outputs = (
        {step["id"]: f"artifact://{step['id']}/result" for step in steps}
        if mode == "branch"
        else {"result": f"artifact://{steps[0]['id']}/result"}
    )
    node = {
        "id": "collection",
        "kind": "foreach",
        "items": f"input://{argument.arg}",
        "execution": execution,
        "max_items": 100,
        "on_item_failure": "failed",
        "limits": {
            "timeout_seconds": 120,
            "max_work": 1000,
            "max_model_calls": 0,
            "max_cost_micro_usd": 0,
        },
        "body": {"inputs": child_inputs, "nodes": steps, "outputs": outputs},
        "outputs": {"results": result},
    }
    return {
        "blueprint_schema_version": 2,
        "graph_contract_version": "2.4",
        "workflow": {
            "id": "paradoxism_draft",
            "goal": "處理已校閱的集合資料",
            "revision": 1,
            "version": "1.0.0",
        },
        "inputs": {argument.arg: source},
        "nodes": [node],
        "outputs": {"result": "artifact://collection/results"},
        "quality_contract": {},
        "provenance": {},
    }


def _parse(data):
    tree = ast.parse(data.decode("utf-8-sig"))
    pending = [(tree, 0)]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        _expect(depth <= 32 and count <= 2000, node, "來源語法超過唯讀匯入上限。")
        pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    functions = []
    for index, statement in enumerate(tree.body):
        if isinstance(statement, ast.FunctionDef):
            functions.append(statement)
        elif (
            index == 0
            and isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue
        elif isinstance(statement, ast.Import) and all(
            item.name == "operator" and not item.asname for item in statement.names
        ):
            continue
        elif (
            isinstance(statement, ast.ImportFrom)
            and statement.level == 0
            and statement.module == "paradoxism.base.loop"
            and all(item.name in _MODE and not item.asname for item in statement.names)
        ):
            continue
        else:
            raise UnsupportedSource(
                statement, "模組層語句、未知匯入或有副作用的建置語法需要人工處理。"
            )
    _expect(len(functions) == 1, tree, "首版需要一個可辨識的流程函式。")
    graph = _lower_function(functions[0])
    try:
        validate_blueprint(graph)
    except StudioError as error:
        raise UnsupportedSource(functions[0], "宣告的資料型別、集合模式或成果不相容。") from error
    return graph, functions[0].lineno, functions[0].end_lineno


def preview_source(workspace, relative):
    data = read_source(workspace, relative, suffix=".py", max_bytes=MAX_BYTES)
    common = {"profile": PROFILE, "mapping_version": 1, "source_sha256": sha256(data).hexdigest()}
    try:
        graph, first, last = _parse(data)
    except (SyntaxError, UnicodeError, RecursionError, UnsupportedSource) as error:
        message = (
            str(error)
            if isinstance(error, UnsupportedSource)
            else "無法從來源取得有界且有效的 Python 語法。"
        )
        line = getattr(error, "line", getattr(error, "lineno", 1)) or 1
        return {
            **common,
            "status": "blocked",
            "nodes": [],
            "edges": [],
            "diagram": "graph TD",
            "issues": [{"code": "UNSUPPORTED_PSEUDOCODE", "line": line, "message": message}],
            "issue_count": 1,
        }
    mode = graph["nodes"][0]["execution"]["mode"]
    issue = {
        "code": "VERIFY_COLLECTION_BEHAVIOUR",
        "line": first,
        "end_line": last,
        "message": "請核對原函式的失敗、輸出和並行語意，再用已確認案例驗收。",
    }
    return {
        **common,
        "status": "review_required",
        "nodes": [{"id": "collection", "mode": mode, "line": first, "end_line": last}],
        "edges": [{"from": "input", "to": "collection"}],
        "diagram": f'graph TD\n    input["具名資料"] --> collection["{mode} 集合模式"]',
        "issues": [issue],
        "issue_count": 1,
        "graph": graph,
    }


def compile_source(workspace, relative, source_sha256, workflow_id, golden_cases, success_criteria):
    report = preview_source(workspace, relative)
    if report["source_sha256"] != source_sha256:
        raise StudioError("IMPORT_SOURCE_CHANGED", "選取的偽代碼來源已更新。")
    if report["status"] == "blocked":
        raise StudioError("IMPORT_UNSUPPORTED_SEMANTIC", "偽代碼含無法映射的步驟。")
    graph = report["graph"]
    graph["workflow"]["id"] = workflow_id
    graph["quality_contract"] = {"golden_cases": golden_cases, "success_criteria": success_criteria}
    graph["provenance"]["source_import"] = {
        key: report[key] for key in ("profile", "mapping_version", "source_sha256")
    }
    graph["provenance"]["source_import"]["format"] = "paradoxism"
    graph["provenance"]["source_import"]["locations"] = report["nodes"]
    return graph
