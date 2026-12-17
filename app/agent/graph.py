"""Explicit LangGraph: init_run -> agent <-> tools -> validate -> finalize."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent.nodes import (
    make_agent_node,
    make_ask_clarification_node,
    make_await_approval_node,
    make_execute_action_node,
    make_finalize_node,
    make_init_run_node,
    make_prepare_proposal_node,
    make_tools_node,
    make_validate_node,
)
from app.agent.outcome import SUBMIT_OUTCOME_TOOL_NAME, build_submit_outcome_tool
from app.agent.state import AgentState
from app.application.incidents import IncidentService
from app.application.reconciliation_service import ReconciliationService
from app.config import Settings


@dataclass(frozen=True, slots=True)
class AgentLimits:
    max_tool_rounds: int
    max_replans: int
    tool_max_retries: int
    tool_retry_backoff_seconds: float

    @classmethod
    def from_settings(cls, settings: Settings) -> "AgentLimits":
        return cls(
            max_tool_rounds=settings.max_tool_rounds,
            max_replans=settings.max_replans,
            tool_max_retries=settings.tool_max_retries,
            tool_retry_backoff_seconds=settings.tool_retry_backoff_seconds,
        )


def route_after_agent(state: AgentState) -> Literal["tools", "validate"]:
    last = state["messages"][-1]
    if not isinstance(last, AIMessage) or not last.tool_calls:
        return "validate"
    return "validate" if last.tool_calls[0]["name"] == SUBMIT_OUTCOME_TOOL_NAME else "tools"


def route_after_validate(
    state: AgentState,
) -> Literal["agent", "ask_clarification", "prepare_proposal", "finalize"]:
    outcome = state.get("outcome")
    if outcome is None:
        return "agent"
    if outcome["outcome_type"] == "needs_input":
        return "ask_clarification"
    if outcome["outcome_type"] == "proposed_action":
        return "prepare_proposal"
    return "finalize"


def build_graph(
    *,
    model: BaseChatModel,
    read_tools: Sequence[BaseTool],
    limits: AgentLimits,
    reconciliation: ReconciliationService,
    incidents: IncidentService,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    graph = StateGraph(AgentState)
    graph.add_node("init_run", make_init_run_node())
    graph.add_node("agent", make_agent_node(model, read_tools, build_submit_outcome_tool(), limits))
    graph.add_node("tools", make_tools_node(read_tools, limits))
    graph.add_node("validate", make_validate_node(limits))
    graph.add_node("ask_clarification", make_ask_clarification_node(), destinations=("agent", END))
    graph.add_node("prepare_proposal", make_prepare_proposal_node())
    graph.add_node(
        "await_approval", make_await_approval_node(), destinations=("execute_action", "agent", END)
    )
    graph.add_node(
        "execute_action",
        make_execute_action_node(reconciliation, incidents, limits),
        destinations=("agent", "finalize"),
    )
    graph.add_node("finalize", make_finalize_node())
    graph.add_edge(START, "init_run")
    graph.add_edge("init_run", "agent")
    graph.add_conditional_edges("agent", route_after_agent, ["tools", "validate"])
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges(
        "validate",
        route_after_validate,
        ["agent", "ask_clarification", "prepare_proposal", "finalize"],
    )
    graph.add_edge("prepare_proposal", "await_approval")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)
