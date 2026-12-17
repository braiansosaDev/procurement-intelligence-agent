"""Langfuse tracing for agent turns. Disabled (local logs only) when keys are missing."""

import logging
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler

from app.agent.prompts import PROMPT_VERSION
from app.config import Settings

logger = logging.getLogger(__name__)


class _TraceHandle:
    """Handle yielded by ``trace``: exposes the trace id and records the final output."""

    def __init__(self, trace_id: str | None = None, span: Any = None) -> None:
        self.trace_id = trace_id
        self._span = span

    def finish(self, output: dict[str, Any]) -> None:
        if self._span is None:
            return
        metadata = {
            key: str(output[key])
            for key in ("status", "outcome_type", "interrupt_type", "error_code")
            if output.get(key)
        }
        self._span.update(output=output, metadata=metadata)


class LangfuseObservability:
    def __init__(
        self,
        settings: Settings,
        *,
        extra_metadata: Mapping[str, str] | None = None,
        extra_tags: Sequence[str] = (),
        environment: str | None = None,
        extra_callbacks: Sequence[BaseCallbackHandler] = (),
    ) -> None:
        self._settings = settings
        self._extra_metadata = dict(extra_metadata or {})
        self._extra_tags = list(extra_tags)
        self._environment = environment
        self._extra_callbacks = list(extra_callbacks)
        self.enabled = bool(settings.langfuse_public_key and settings.langfuse_secret_key)
        self._client: Langfuse | None = None
        if self.enabled:
            assert settings.langfuse_secret_key is not None
            self._client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key.get_secret_value(),
                base_url=settings.langfuse_base_url,
            )
        else:
            logger.warning("Langfuse no está configurado: las trazas no se envían.")

    @property
    def client(self) -> Langfuse | None:
        return self._client

    def callbacks(self) -> list[BaseCallbackHandler]:
        tracing: list[BaseCallbackHandler] = [CallbackHandler()] if self.enabled else []
        return [*tracing, *self._extra_callbacks]

    @contextmanager
    def trace(
        self,
        *,
        name: str,
        thread_id: str,
        run_id: str,
        actor: str,
        segment: int,
        input: dict[str, Any],
    ) -> Iterator[_TraceHandle]:
        if self._client is None:
            started = time.perf_counter()
            try:
                yield _TraceHandle()
            finally:
                logger.info(
                    "Traza local (no enviada): %s run_id=%s duración_ms=%d",
                    name,
                    run_id,
                    round((time.perf_counter() - started) * 1000),
                )
            return
        settings = self._settings
        with (
            self._client.start_as_current_observation(
                as_type="span", name=name, input=input
            ) as span,
            propagate_attributes(
                session_id=thread_id,
                user_id=actor,
                trace_name=name,
                version=settings.app_version,
                metadata={
                    "run_id": run_id,
                    "segment": str(segment),
                    "app_version": settings.app_version,
                    "prompt_version": PROMPT_VERSION,
                    "model": settings.openai_model or "",
                    **self._extra_metadata,
                },
                tags=["investigator", *self._extra_tags],
                environment=self._environment,
            ),
        ):
            yield _TraceHandle(span.trace_id, span)

    def flush(self) -> None:
        if self._client is not None:
            self._client.flush()
