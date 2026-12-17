"""Shared helpers to build and drive the agent graph in offline tests."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, GraphOutput
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.graph import AgentLimits, build_graph
from app.agent.tools import build_read_tools
from app.application.incidents import IncidentService
from app.application.reconciliation_service import ReconciliationService
from app.infrastructure.db.erp_repository import SqlErpRepository
from app.infrastructure.db.incident_store import SqlIncidentStore
from app.infrastructure.fault_injection import FaultInjectingErpReader, parse_fault_injection
from app.infrastructure.policy_store import PolicyStore
from tests.support.scripted_model import tool_call

TEST_LIMITS = AgentLimits(6, 2, 2, 0.0)
TEST_TODAY = date(2026, 12, 17)

ANSWER_482 = (
    "La factura FC-00482 no concilia: el precio facturado supera al de la OC por "
    "ARS 600.000 en total (5 %) y hay 2 unidades sin recepción confirmada."
)


def reconcile_482() -> AIMessage:
    return tool_call("reconcile_invoice", {"reference": "FC-00482"})


def submit_482() -> AIMessage:
    return tool_call(
        "submit_outcome",
        {
            "answer": ANSWER_482,
            "outcome_type": "answer",
            "invoice_number": "FC-00482",
            "evidence_refs": ["invoice:FC-00482", "po:OC-1001", "receipt:REC-2001"],
        },
    )


PROPOSED_ACTION_482 = {
    "type": "create_incident",
    "invoice_number": "FC-00482",
    "category": "reconciliation_discrepancy",
    "reason": "El precio facturado supera al de la OC.",
}


def propose_482() -> AIMessage:
    return tool_call(
        "submit_outcome",
        {
            "answer": "Propongo registrar una incidencia por las diferencias de la conciliación.",
            "outcome_type": "proposed_action",
            "invoice_number": "FC-00482",
            "evidence_refs": ["invoice:FC-00482", "po:OC-1001"],
            "proposed_action": PROPOSED_ACTION_482,
        },
    )


def submit_contract() -> AIMessage:
    return tool_call(
        "submit_outcome",
        {
            "answer": "El contrato fija el precio unitario de la OC.",
            "outcome_type": "answer",
            "evidence_refs": ["contract:1"],
        },
    )


def submit_po_ok() -> AIMessage:
    return tool_call(
        "submit_outcome",
        {
            "answer": "La OC-1001 está abierta.",
            "outcome_type": "answer",
            "evidence_refs": ["po:OC-1001"],
        },
    )


def make_test_graph(
    session_factory: async_sessionmaker[AsyncSession],
    model: BaseChatModel,
    *,
    limits: AgentLimits = TEST_LIMITS,
    fault_injection: str = "",
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    erp: Any = SqlErpRepository(session_factory)
    if fault_injection:
        erp = FaultInjectingErpReader(erp, parse_fault_injection(fault_injection))
    tools = build_read_tools(
        erp=erp,
        reconciliation=ReconciliationService(erp),
        policies=PolicyStore.from_directory(Path("data/policies")),
        today=lambda: TEST_TODAY,
    )
    reconciliation = ReconciliationService(erp)
    return build_graph(
        model=model,
        read_tools=tools,
        limits=limits,
        reconciliation=reconciliation,
        incidents=IncidentService(SqlIncidentStore(session_factory)),
        checkpointer=checkpointer or InMemorySaver(),
    )


async def ask(
    graph: CompiledStateGraph, message: str, *, thread_id: str = "t1", run_id: str = "r1"
) -> dict[str, Any]:
    """Run one turn and return the final graph state."""
    return await graph.ainvoke(
        {"messages": [HumanMessage(message)], "run_id": run_id},
        {"configurable": {"thread_id": thread_id}},
        durability="sync",
    )


async def resume(
    graph: CompiledStateGraph, decision: dict[str, Any], *, thread_id: str = "t1"
) -> GraphOutput:
    """Resume the interrupted run of a thread with a decision."""
    return await graph.ainvoke(
        Command(resume=decision),
        {"configurable": {"thread_id": thread_id}},
        version="v2",
        durability="sync",
    )


class _NullHandle:
    trace_id: str | None = None

    def finish(self, output: dict[str, Any]) -> None:
        return None


class NullObservability:
    """Observability double: no callbacks, no traces."""

    def callbacks(self) -> list[Any]:
        return []

    @contextmanager
    def trace(self, **_: Any) -> Iterator[_NullHandle]:
        yield _NullHandle()

    def flush(self) -> None:
        return None


NULL_OBS = NullObservability()
