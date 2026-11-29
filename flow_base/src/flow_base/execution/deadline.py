"""Carry an enclosing Graph deadline through local adapters and Workers."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import time

_DEADLINE = ContextVar("local_operation_deadline", default=None)


@contextmanager
def operation_deadline(epoch):
    parent = _DEADLINE.get()
    if epoch is None:
        yield
        return
    token = _DEADLINE.set(min(parent, epoch) if parent is not None else epoch)
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def remaining_time():
    epoch = _DEADLINE.get()
    return epoch - time() if epoch is not None else None


def expired():
    remaining = remaining_time()
    return remaining is not None and remaining <= 0
