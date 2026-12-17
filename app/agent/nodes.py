"""Graph nodes. Each factory closes over its injected dependencies."""

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from pydantic import ValidationError

from app.agent.outcome import SUBMIT_OUTCOME_TOOL_NAME, SubmitOutcome, fallback_unable_outcome
from app.agent.prompts import LIMIT_REACHED_NOTE, SYSTEM_PROMPT
from app.agent.state import AgentState
from app.agent.validation import validate_outcome

if TYPE_CHECKING:
    from app.agent.graph import AgentLimits

Node = Callable[[AgentState, RunnableConfig], Awaitable[dict[str, Any]]]


def _last_ai(state: AgentState) -> AIMessage | None:
    last = state["messages"][-1] if state["messages"] else None
    return last if isinstance(last, AIMessage) else None


def _unanswered_calls(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Tool calls of the last AI message that no ToolMessage has answered yet."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, AIMessage):
            answered = {m.tool_call_id for m in messages[index + 1 :] if isinstance(m, ToolMessage)}
            return [call for call in message.tool_calls if call["id"] not in answered]
    return []


def make_init_run_node() -> Node:
    async def init_run(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        # Thread-level fields are re-written with their current value so they always exist.
        return {
            "tool_rounds": 0,
            "replan_count": 0,
            "outcome": None,
            "invoice_number": state.get("invoice_number"),
            "reconciliation": state.get("reconciliation"),
        }

    return init_run


def make_agent_node(
    model: BaseChatModel,
    read_tools: Sequence[BaseTool],
    outcome_tool: BaseTool,
    limits: "AgentLimits",
) -> Node:
    async def agent(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        can_read = state.get("tool_rounds", 0) < limits.max_tool_rounds
        tools = [*read_tools, outcome_tool] if can_read else [outcome_tool]
        prompt: list[BaseMessage] = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
        if not can_read:
            prompt.append(SystemMessage(LIMIT_REACHED_NOTE))
        bound = model.bind_tools(tools, tool_choice="required", parallel_tool_calls=False)
        response = await bound.ainvoke(prompt, config)
        return {"messages": [response]}

    return agent


def make_tools_node(read_tools: Sequence[BaseTool], limits: "AgentLimits") -> Node:
    tools_by_name = {tool.name: tool for tool in read_tools}

    async def tools(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ai = _last_ai(state)
        assert ai is not None and ai.tool_calls
        call = ai.tool_calls[0]
        output = await tools_by_name[call["name"]].ainvoke(call["args"], config)
        refs: list[str] = output["evidence_refs"]
        message = ToolMessage(
            content=json.dumps(output, ensure_ascii=False),
            name=call["name"],
            tool_call_id=call["id"],
            artifact={"evidence_refs": refs, "attempts": 1},
        )
        update: dict[str, Any] = {
            "messages": [message],
            "evidence_refs": refs,
            "tool_rounds": state.get("tool_rounds", 0) + 1,
        }
        if call["name"] == "reconcile_invoice":
            update["reconciliation"] = output["data"]
            update["invoice_number"] = output["data"]["invoice_number"]
        elif call["name"] == "get_invoice":
            update["invoice_number"] = output["data"]["number"]
        return update

    return tools


def _tool_contents(messages: Sequence[BaseMessage]) -> list[str]:
    return [
        str(m.content)
        for m in messages
        if isinstance(m, ToolMessage) and m.status != "error" and m.name != SUBMIT_OUTCOME_TOOL_NAME
    ]


def make_validate_node(limits: "AgentLimits") -> Node:
    async def validate(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        invoice_number = state.get("invoice_number")
        ai = _last_ai(state)
        call = next(
            (c for c in (ai.tool_calls if ai else []) if c["name"] == SUBMIT_OUTCOME_TOOL_NAME),
            None,
        )
        if call is None:
            return {"outcome": fallback_unable_outcome(invoice_number)}
        try:
            outcome = SubmitOutcome.model_validate(call["args"])
        except ValidationError:
            return {"outcome": fallback_unable_outcome(invoice_number)}
        violations = validate_outcome(
            outcome,
            ledger=state.get("evidence_refs", []),
            reconciliation=state.get("reconciliation"),
            tool_contents=_tool_contents(state["messages"]),
        )
        if violations:
            return {"outcome": fallback_unable_outcome(invoice_number)}
        return {"outcome": outcome.model_dump(mode="json")}

    return validate


def make_finalize_node() -> Node:
    async def finalize(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        outcome = state["outcome"]
        assert outcome is not None
        replies: list[BaseMessage] = [
            ToolMessage(
                "Resultado aceptado.",
                name=call["name"],
                tool_call_id=call["id"],
            )
            for call in _unanswered_calls(state["messages"])
        ]
        replies.append(AIMessage(content=outcome["answer"]))
        return {"messages": replies}

    return finalize
