"""Declarative Blueprint v2. Parsing never loads the named capabilities."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from .capability_requirements import CapabilityRequirement
from .models import Contract, Identifier

COLLECTION_COMBINE = "data.combine"
COLLECTION_PREFIX_SUM = "data.integer_prefix_sum"


class GraphPort(Contract):
    type: Literal[
        "string", "integer", "number", "boolean", "object", "array", "file", "json", "null"
    ]
    format: str | None = None
    required: bool = True
    items: "GraphPort | None" = None

    @model_validator(mode="after")
    def collection_element(self):
        if self.items is not None and self.type != "array":
            raise ValueError("只有陣列埠能宣告元素型別")
        return self


class InputBinding(Contract):
    source: str
    port: GraphPort


class Predicate(Contract):
    source: str
    op: Literal["equals", "less_than", "greater_than"]
    value: str | int | float | bool
    field: Identifier | None = None
    field_type: Literal["string", "integer", "number", "boolean"] | None = None


class Limits(Contract):
    timeout_seconds: int = Field(gt=0, le=86400)
    max_work: int = Field(gt=0, le=10000)
    max_model_calls: int = Field(ge=0)
    max_cost_micro_usd: int = Field(ge=0)


class Node(Contract):
    id: Identifier
    depends_on: list[Identifier] = Field(default_factory=list)
    inputs: dict[Identifier, InputBinding] = Field(default_factory=dict)
    outputs: dict[Identifier, GraphPort] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)


class Task(Node):
    kind: Literal["task"]
    capability: str = Field(min_length=1)
    capability_version: str = Field(min_length=1)
    permissions: list[str]
    side_effect: Literal["none", "local_write", "external", "unresolved"]
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    capability_requirement: CapabilityRequirement | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class Review(Node):
    kind: Literal["human_review"]
    prompt: str = Field(min_length=1)


class Switch(Node):
    kind: Literal["switch"]
    condition: Predicate
    routes: dict[Literal["true", "false", "default", "error"], list[Identifier]]
    on_error: Literal["failed", "review_required", "route"]


class Join(Node):
    kind: Literal["join"]
    policy: Literal["all_success", "all_done", "selected_branch"]
    switch: Identifier | None = None
    branches: dict[str, dict[Identifier, str]] = Field(default_factory=dict)
    fallbacks: dict[Identifier, str] = Field(default_factory=dict)


class CollectionExecution(Contract):
    mode: Literal["foreach", "map", "filter", "combinations", "branch", "accumulate"] = "foreach"
    max_in_flight: int = Field(default=1, strict=True, ge=1, le=4)
    max_attempts: int = Field(default=3, strict=True, ge=1, le=3)
    retry_transient: bool = Field(default=True, exclude_if=lambda value: value is True)
    retry_delay_seconds: int = Field(default=0, strict=True, ge=0, le=300)
    starts_per_minute: int | None = Field(default=None, strict=True, ge=1, le=3600)
    output_key: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    combination_size: int | None = Field(default=None, strict=True, ge=0, le=10000,
                                         exclude_if=lambda value: value is None)
    branches: list[Identifier] | None = Field(default=None, min_length=1, max_length=32,
                                               exclude_if=lambda value: value is None)
    accumulation: Literal["sequential", "integer_sum"] | None = Field(default=None,
                                                                       exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def mode_parameters(self):
        if (self.mode == "combinations") != (self.combination_size is not None):
            raise ValueError("組合模式需單獨指定組合長度")
        if (self.mode == "branch") != (self.branches is not None):
            raise ValueError("分支模式需單獨指定有序分支名稱")
        if self.branches is not None and len(set(self.branches)) != len(self.branches):
            raise ValueError("集合分支名稱不可重複")
        if self.output_key is not None and self.mode not in {"foreach", "map"}:
            raise ValueError("目前只有逐項處理及轉換可投影具名成果")
        if self.accumulation is not None and self.mode != "accumulate":
            raise ValueError("累計方式只適用於前綴累計")
        if self.mode == "accumulate" and self.accumulation != "integer_sum" and self.max_in_flight != 1:
            raise ValueError("循序累計同時只能處理一項")
        return self


class ForEach(Node):
    kind: Literal["foreach"]
    items: str
    max_items: int = Field(gt=0, le=10000)
    on_item_failure: Literal["failed", "review_required", "collect_errors"]
    limits: Limits
    body: "Graph"
    execution: CollectionExecution | None = Field(default=None, exclude_if=lambda value: value is None)


class RepeatProgress(Contract):
    outputs: list[Identifier] = Field(min_length=1)
    max_no_new_rounds: int = Field(gt=0, le=10000)

    @model_validator(mode="after")
    def distinct_outputs(self):
        if len(self.outputs) != len(set(self.outputs)):
            raise ValueError("進度判定輸出不得重複")
        return self


class Repeat(Node):
    kind: Literal["repeat_until"]
    initial: InputBinding
    condition: Predicate
    max_iterations: int = Field(gt=0, le=10000)
    on_limit: Literal["failed", "review_required"]
    limits: Limits
    body: "Graph"
    progress: RepeatProgress | None = Field(default=None, exclude_if=lambda value: value is None)


GraphNode = Annotated[Task | Review | Switch | Join | ForEach | Repeat, Field(discriminator="kind")]


class Graph(Contract):
    inputs: dict[Identifier, GraphPort]
    # A maximum-size v1 blueprint can have one review per step and a delivery join.
    nodes: list[GraphNode] = Field(min_length=1, max_length=401)
    outputs: dict[Identifier, str] = Field(min_length=1)


class Workflow(Contract):
    id: Identifier
    goal: str = Field(min_length=1)
    revision: int = Field(gt=0)
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")


class Blueprint(Graph):
    blueprint_schema_version: Literal[2]
    graph_contract_version: Literal["2.0", "2.1", "2.2", "2.3", "2.4"] = "2.0"
    workflow: Workflow
    quality_contract: dict[str, JsonValue]
    provenance: dict[str, JsonValue]
    evolution_policy: dict[str, JsonValue] = Field(default_factory=dict)


Graph.model_rebuild()
Blueprint.model_rebuild()
