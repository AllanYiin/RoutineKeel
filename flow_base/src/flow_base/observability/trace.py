"""Explicit span identifiers; context propagation never assumes new threads inherit them."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    span_id: str
    parent_span_id: str | None
    graph_node: tuple[str, str, int] | None = None


ACTIVE_SPAN: ContextVar[Span | None] = ContextVar('flow_base_span', default=None)


@contextmanager
def span(parent_span_id=None, *, graph_node=None):
    parent = ACTIVE_SPAN.get()
    if parent_span_id is None and parent:
        parent_span_id = parent.span_id
    if parent_span_id is None and graph_node:
        from ..core.run_context import current

        run = current()
        parent_span_id = run.span_id if run else None
    value = Span('span_' + uuid.uuid4().hex, parent_span_id,
                 graph_node if graph_node is not None else (parent.graph_node if parent else None))
    token = ACTIVE_SPAN.set(value)
    try:
        yield value
    finally:
        ACTIVE_SPAN.reset(token)


def current_span():
    return ACTIVE_SPAN.get()
