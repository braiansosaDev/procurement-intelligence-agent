"""Runs one conversational turn of the graph and maps failures to public error codes."""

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


@dataclass(frozen=True, slots=True)
class AgentRunResult:
    run_id: str
    thread_id: str
    status: Literal["completed", "failed"]
    outcome: dict[str, Any] | None
    reconciliation: dict[str, Any] | None
    error: dict[str, str] | None
    trace_id: str | None
    duration_ms: int


def _public_error(code: str) -> dict[str, str]:
    return {"code": code, "message": ERROR_MESSAGES[code]}


def _classify(error: Exception, run_id: str) -> dict[str, str]:
    if isinstance(error, GraphRecursionError):
        return _public_error("recursion_limit")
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
    run_id = run_id or uuid4().hex
    config = {
        "configurable": {"thread_id": thread_id},
        "callbacks": observability.callbacks(),
        "recursion_limit": recursion_limit,
    }
    started = time.perf_counter()
    outcome: dict[str, Any] | None = None
    reconciliation: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    with observability.trace(
        name="run.start",
        thread_id=thread_id,
        run_id=run_id,
        actor=actor,
        segment=1,
        input={"message": message},
    ) as handle:
        try:
            state = await graph.ainvoke(
                {"messages": [HumanMessage(message)], "run_id": run_id},
                config,
                durability="sync",
            )
            outcome, reconciliation = state.get("outcome"), state.get("reconciliation")
        except Exception as exc:
            error = _classify(exc, run_id)
        status: Literal["completed", "failed"] = "failed" if error else "completed"
        handle.finish(
            {
                "status": status,
                "outcome_type": outcome["outcome_type"] if outcome else None,
                "answer": outcome["answer"] if outcome else None,
                "error_code": error["code"] if error else None,
            }
        )
    return AgentRunResult(
        run_id=run_id,
        thread_id=thread_id,
        status=status,
        outcome=outcome,
        reconciliation=reconciliation,
        error=error,
        trace_id=handle.trace_id,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
