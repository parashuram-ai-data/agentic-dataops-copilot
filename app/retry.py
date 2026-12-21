"""Small retry helper with exponential backoff for tool / LLM calls."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def call_with_retry(
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.1,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call ``fn``, retrying transient failures with exponential backoff.

    The final failure is re-raised — retries must never swallow an error
    silently in an agent system.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - re-raised after retries
            last_error = exc
            if attempt < max_attempts - 1:
                sleep(base_delay_seconds * (2**attempt))
    assert last_error is not None
    raise last_error
