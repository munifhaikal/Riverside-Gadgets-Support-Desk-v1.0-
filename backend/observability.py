"""Langfuse OpenTelemetry tracing helper for Support Desk workflows."""

import os
from contextlib import contextmanager
from typing import Iterator

from backend import storage  # noqa: F401 - loads root .env with override=True first
from langfuse import get_client, propagate_attributes
from langfuse.langchain import CallbackHandler


def tracing_on() -> bool:
    """Return True when Langfuse public and secret keys are configured in .env."""
    return bool(
        os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")
    )


def flush() -> None:
    """Flush buffered Langfuse telemetry safely without failing user requests."""
    if not tracing_on():
        return
    try:
        get_client().flush()
    except Exception:
        pass


@contextmanager
def langfuse_trace(
    trace_name: str,
    session_id: str,
    user_id: str = "support-agent",
) -> Iterator[list[CallbackHandler]]:
    """Yield LangChain callbacks with trace_name, session_id, and opaque user_id attached."""
    if not tracing_on():
        yield []
        return

    handler = CallbackHandler()
    try:
        with propagate_attributes(
            trace_name=trace_name,
            session_id=str(session_id),
            user_id=str(user_id),
        ):
            yield [handler]
    finally:
        flush()
