"""Propagate a request deadline to stages that can apply their own timeout."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline = ContextVar("maintidoc_deadline", default=None)


@contextmanager
def processing_deadline(seconds=60):
    previous = _deadline.get()
    limit = monotonic() + seconds
    token = _deadline.set(min(limit, previous) if previous is not None else limit)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining(default=60):
    deadline = _deadline.get()
    if deadline is None:
        return default
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError("Le délai de traitement est dépassé.")
    return min(seconds, default)
