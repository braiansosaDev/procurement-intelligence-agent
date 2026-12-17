"""Runs one conversational turn of the graph and maps failures to public error codes."""

import asyncio
import logging
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import uuid4

import openai
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, Interrupt

from app.config import ConfigurationError

logger = logging.getLogger(__name__)

ERROR_MESSAGES: dict[str, str] = {
    "recursion_limit": (
        "La investigación superó el límite de pasos y se detuvo. Reformulá la consulta."
    ),
    "llm_misconfigured": (
        "El modelo de lenguaje no está bien configurado (clave, permisos o nombre del modelo). "
        "Revisá la configuración."
    ),
    "llm_unavailable": "El modelo de lenguaje no está disponible en este momento. Reintentá luego.",
    "internal_error": "Ocurrió un error interno. Reintentá o contactá a soporte.",
}


class TraceHandle(Protocol):
    trace_id: str | None

    def finish(self, output: dict[str, Any]) -> None: ...


class Observability(Protocol):
    def callbacks(self) -> list[BaseCallbackHandler]: ...

    def trace(
        self,
        *,
        name: str,
        thread_id: str,
        run_id: str,
        actor: str,
        segment: int,
        input: dict[str, Any],
    ) -> AbstractContextManager[TraceHandle]: ...

    def flush(self) -> None: ...


SegmentStatus = Literal["completed", "interrupted", "failed"]


@dataclass(frozen=True, slots=True)
class SegmentResult:
    """Outcome of one graph segment: from start or resume until a result, error or interrupt."""

    status: SegmentStatus
    outcome: dict[str, Any] | None
    reconciliation: dict[str, Any] | None
    interrupt: dict[str, Any] | None
    error: dict[str, str] | None
    trace_id: str | None
    duration_ms: int


@dataclass(frozen=True, slots=True)
class AgentRunResult:
    run_id: str
    thread_id: str
    status: SegmentStatus
    outcome: dict[str, Any] | None
    reconciliation: dict[str, Any] | None
    error: dict[str, str] | None
    trace_id: str | None
    duration_ms: int
    interrupt: dict[str, Any] | None = None


def _public_error(code: str) -> dict[str, str]:
    return {"code": code, "message": ERROR_MESSAGES[code]}


def _classify(error: Exception, run_id: str) -> dict[str, str]:
    if isinstance(error, GraphRecursionError):
        return _public_error("recursion_limit")
    if isinstance(error, ConfigurationError):
        logger.warning("El LLM no está configurado (run %s).", run_id)
        return _public_error("llm_misconfigured")
    if isinstance(
        error,
        openai.AuthenticationError | openai.PermissionDeniedError | openai.NotFoundError,
    ):
        logger.warning(
            "Configuración del LLM inválida en el run %s: %s", run_id, type(error).__name__
        )
        return _public_error("llm_misconfigured")
    if isinstance(error, openai.APIError):
        logger.warning("Falla del LLM en el run %s: %s", run_id, type(error).__name__)
        return _public_error("llm_unavailable")
    logger.exception("Falla inesperada en el run %s", run_id)
    return _public_error("internal_error")


async def _flush_traces(observability: Observability, run_id: str) -> None:
    """Send the segment's trace now (off the event loop): a restart must not lose it.

    Observability never breaks the business flow, so a failed flush is only logged.
    """
    try:
        await asyncio.to_thread(observability.flush)
    except Exception:
        logger.warning("No se pudieron enviar las trazas del run %s.", run_id, exc_info=True)


def _trace_input(graph_input: dict[str, Any] | Command) -> dict[str, Any]:
    """Sanitized trace input: the user message, or the type of the human decision."""
    if isinstance(graph_input, Command):
        resume = graph_input.resume if isinstance(graph_input.resume, dict) else {}
        return {"resume_type": resume.get("type")}
    return {"message": graph_input["messages"][-1].content}


def _interrupt_dict(interrupt: Interrupt) -> dict[str, Any]:
    return {"id": interrupt.id, **interrupt.value}


async def run_segment(
    graph: CompiledStateGraph,
    *,
    graph_input: dict[str, Any] | Command,
    thread_id: str,
    run_id: str,
    actor: str,
    segment: int,
    trace_name: Literal["run.start", "run.resume"],
    observability: Observability,
    recursion_limit: int,
) -> SegmentResult:
    """Run the graph until it finishes, fails or pauses at an interrupt. Never raises."""
    config = {
        "configurable": {"thread_id": thread_id},
        "callbacks": observability.callbacks(),
        "recursion_limit": recursion_limit,
    }
    started = time.perf_counter()
    outcome: dict[str, Any] | None = None
    reconciliation: dict[str, Any] | None = None
    interrupt: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    status: SegmentStatus = "completed"
    with observability.trace(
        name=trace_name,
        thread_id=thread_id,
        run_id=run_id,
        actor=actor,
        segment=segment,
        input=_trace_input(graph_input),
    ) as handle:
        try:
            output = await graph.ainvoke(graph_input, config, version="v2", durability="sync")
            if output.interrupts:
                status, interrupt = "interrupted", _interrupt_dict(output.interrupts[0])
            else:
                outcome = output.value.get("outcome")
                reconciliation = output.value.get("reconciliation")
        except Exception as exc:
            status, error = "failed", _classify(exc, run_id)
        handle.finish(
            {
                "status": status,
                "outcome_type": outcome["outcome_type"] if outcome else None,
                "interrupt_type": interrupt["type"] if interrupt else None,
                "answer": outcome["answer"] if outcome else None,
                "error_code": error["code"] if error else None,
            }
        )
    duration_ms = round((time.perf_counter() - started) * 1000)
    await _flush_traces(observability, run_id)
    return SegmentResult(
        status=status,
        outcome=outcome,
        reconciliation=reconciliation,
        interrupt=interrupt,
        error=error,
        trace_id=handle.trace_id,
        duration_ms=duration_ms,
    )


async def run_turn(
    graph: CompiledStateGraph,
    *,
    thread_id: str,
    message: str,
    actor: str,
    observability: Observability,
    recursion_limit: int,
    run_id: str | None = None,
) -> AgentRunResult:
    """One conversational turn for the CLI: a first segment of a fresh run."""
    run_id = run_id or uuid4().hex
    result = await run_segment(
        graph,
        graph_input={"messages": [HumanMessage(message)], "run_id": run_id},
        thread_id=thread_id,
        run_id=run_id,
        actor=actor,
        segment=1,
        trace_name="run.start",
        observability=observability,
        recursion_limit=recursion_limit,
    )
    return AgentRunResult(
        run_id=run_id,
        thread_id=thread_id,
        status=result.status,
        outcome=result.outcome,
        reconciliation=result.reconciliation,
        error=result.error,
        trace_id=result.trace_id,
        duration_ms=result.duration_ms,
        interrupt=result.interrupt,
    )
