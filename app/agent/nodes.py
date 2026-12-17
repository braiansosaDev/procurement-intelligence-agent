"""Graph nodes. Each factory closes over its injected dependencies."""

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.graph import END
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from app.agent.hitl import (
    ResumeDecision,
    approval_payload,
    cancelled_outcome,
    clarification_payload,
)
from app.agent.outcome import SUBMIT_OUTCOME_TOOL_NAME, SubmitOutcome, fallback_unable_outcome
from app.agent.prompts import LIMIT_REACHED_NOTE, REJECTION_TEMPLATE, SYSTEM_PROMPT
from app.agent.serialization import to_jsonable
from app.agent.state import AgentState
from app.agent.validation import validate_outcome
from app.application.incidents import IncidentService
from app.application.ports import IntegrationError, IntegrationTimeoutError
from app.application.reconciliation_service import ReconciliationService
from app.domain.errors import (
    AmbiguousInvoiceReferenceError,
    InvoiceNotFoundError,
    ResourceNotFoundError,
)
from app.domain.proposals import proposal_fingerprint
from app.domain.runs import RESUME_ROLES

if TYPE_CHECKING:
    from app.agent.graph import AgentLimits

Node = Callable[[AgentState, RunnableConfig], Awaitable[dict[str, Any]]]


def _format_errors(error: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())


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
            "proposal": None,
            "approval": None,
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


def _error_message(
    call: dict[str, Any],
    code: str,
    message: str,
    *,
    retryable: bool = False,
    attempts: int = 1,
    **extra: Any,
) -> ToolMessage:
    """Typed tool error the model can read (D34)."""
    error = {"code": code, "message": message, "retryable": retryable, "attempts": attempts}
    return ToolMessage(
        content=json.dumps({"error": {**error, **extra}}, ensure_ascii=False),
        name=call["name"],
        tool_call_id=call["id"],
        status="error",
    )


def _ignored_replies(calls: Sequence[dict[str, Any]]) -> list[ToolMessage]:
    """Answer extra tool calls so the history stays valid (one tool per step, D28)."""
    return [
        _error_message(
            call,
            "ignored_tool_call",
            "Se ejecuta una sola herramienta por paso; repetí esta llamada si la necesitás.",
        )
        for call in calls
    ]


async def _execute(
    tool: BaseTool, call: dict[str, Any], config: RunnableConfig, limits: "AgentLimits"
) -> tuple[dict[str, Any] | None, ToolMessage | None, int]:
    """Run one tool. Returns ``(output, None, attempts)`` or ``(None, typed_error, attempts)``.

    Only retryable integration failures are retried, with exponential backoff.
    """
    attempts = 0
    while True:
        attempts += 1
        try:
            return await tool.ainvoke(call["args"], config), None, attempts
        except ValidationError as error:
            message = "Argumentos inválidos: " + _format_errors(error)
            return None, _error_message(call, "invalid_arguments", message), attempts
        except InvoiceNotFoundError as error:
            return None, _error_message(call, "invoice_not_found", str(error)), attempts
        except AmbiguousInvoiceReferenceError as error:
            reply = _error_message(
                call,
                "ambiguous_invoice_reference",
                str(error),
                candidates=list(error.candidates),
            )
            return None, reply, attempts
        except ResourceNotFoundError as error:
            return None, _error_message(call, "not_found", str(error)), attempts
        except IntegrationError as error:
            if error.retryable and attempts <= limits.tool_max_retries:
                await asyncio.sleep(limits.tool_retry_backoff_seconds * 2 ** (attempts - 1))
                continue
            code = (
                "integration_timeout"
                if isinstance(error, IntegrationTimeoutError)
                else "integration_unavailable"
            )
            reply = _error_message(
                call, code, str(error), retryable=error.retryable, attempts=attempts
            )
            return None, reply, attempts


def make_tools_node(read_tools: Sequence[BaseTool], limits: "AgentLimits") -> Node:
    tools_by_name = {tool.name: tool for tool in read_tools}

    async def tools(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        ai = _last_ai(state)
        assert ai is not None and ai.tool_calls
        call, extras = ai.tool_calls[0], ai.tool_calls[1:]
        update: dict[str, Any] = {"tool_rounds": state.get("tool_rounds", 0) + 1}
        tool = tools_by_name.get(call["name"])
        if tool is None:
            reply = _error_message(
                call,
                "unknown_tool",
                f"La herramienta '{call['name']}' no existe. "
                f"Disponibles: {', '.join(tools_by_name)}.",
            )
            return {**update, "messages": [reply, *_ignored_replies(extras)]}
        output, error, attempts = await _execute(tool, call, config, limits)
        if error is not None or output is None:
            return {**update, "messages": [error, *_ignored_replies(extras)]}
        refs: list[str] = output["evidence_refs"]
        message = ToolMessage(
            content=json.dumps(output, ensure_ascii=False),
            name=call["name"],
            tool_call_id=call["id"],
            artifact={"evidence_refs": refs, "attempts": attempts},
        )
        update |= {"messages": [message, *_ignored_replies(extras)], "evidence_refs": refs}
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


def _violations(state: AgentState, args: dict[str, Any]) -> tuple[SubmitOutcome | None, list[str]]:
    try:
        outcome = SubmitOutcome.model_validate(args)
    except ValidationError as error:
        return None, ["Argumentos inválidos de submit_outcome: " + _format_errors(error)]
    violations = validate_outcome(
        outcome,
        ledger=state.get("evidence_refs", []),
        reconciliation=state.get("reconciliation"),
        tool_contents=_tool_contents(state["messages"]),
    )
    return outcome, violations


def make_validate_node(limits: "AgentLimits") -> Node:
    async def validate(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        invoice_number = state.get("invoice_number")
        ai = _last_ai(state)
        calls = ai.tool_calls if ai else []
        call = next((c for c in calls if c["name"] == SUBMIT_OUTCOME_TOOL_NAME), None)
        if call is None:
            return {"outcome": fallback_unable_outcome(invoice_number)}
        outcome, violations = _violations(state, call["args"])
        if outcome is not None and not violations:
            return {"outcome": outcome.model_dump(mode="json")}
        rejection = ToolMessage(
            content=REJECTION_TEMPLATE.format(violations="; ".join(violations)),
            name=SUBMIT_OUTCOME_TOOL_NAME,
            tool_call_id=call["id"],
            status="error",
        )
        replies = [rejection, *_ignored_replies([c for c in calls if c["id"] != call["id"]])]
        replans = state.get("replan_count", 0)
        if replans < limits.max_replans:
            return {"messages": replies, "replan_count": replans + 1, "outcome": None}
        return {"messages": replies, "outcome": fallback_unable_outcome(invoice_number)}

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


def _reply_unanswered(state: AgentState, text: str) -> list[ToolMessage]:
    """Answer every pending tool call (the accepted ``submit_outcome``) to keep history valid."""
    return [
        ToolMessage(text, name=call["name"], tool_call_id=call["id"])
        for call in _unanswered_calls(state["messages"])
    ]


def _require_role(decision: ResumeDecision) -> None:
    """Defense in depth: the service already checked the actor's role (D10)."""
    if RESUME_ROLES[decision.type] != decision.actor:
        raise ValueError(f"El actor '{decision.actor}' no puede ejecutar '{decision.type}'.")


def make_ask_clarification_node() -> Node:
    async def ask_clarification(state: AgentState, config: RunnableConfig) -> Command[Any]:
        outcome = state["outcome"]
        assert outcome is not None
        # Nothing with side effects before interrupt(): this node re-runs from the top on resume.
        decision = interrupt(clarification_payload(outcome), response_schema=ResumeDecision)
        if decision.type == "cancel":
            _require_role(decision)
            cancelled = cancelled_outcome("cancelled", outcome.get("invoice_number"))
            return Command(
                goto=END,
                update={
                    "messages": [
                        *_reply_unanswered(state, "El usuario canceló la aclaración."),
                        AIMessage(content=cancelled["answer"]),
                    ],
                    "outcome": cancelled,
                },
            )
        if decision.type != "answer" or not decision.answer:
            raise ValueError("Una aclaración sólo admite 'answer' (con texto) o 'cancel'.")
        _require_role(decision)
        return Command(
            goto="agent",
            update={
                "messages": [
                    *_reply_unanswered(state, "Se pidió una aclaración al usuario."),
                    AIMessage(content=outcome["answer"]),
                    HumanMessage(decision.answer),
                ],
                "outcome": None,
            },
        )

    return ask_clarification


def make_prepare_proposal_node() -> Node:
    async def prepare_proposal(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        outcome, reconciliation = state["outcome"], state["reconciliation"]
        assert outcome is not None and reconciliation is not None
        action = {
            key: outcome["proposed_action"][key]
            for key in ("type", "invoice_number", "category", "reason")
        }
        return {
            "proposal": {
                "proposal_id": uuid4().hex,
                "action": action,
                "fingerprint": proposal_fingerprint(action, reconciliation["data_version"]),
                "data_version": reconciliation["data_version"],
                "evidence_refs": list(outcome["evidence_refs"]),
            }
        }

    return prepare_proposal


def make_await_approval_node() -> Node:
    async def await_approval(state: AgentState, config: RunnableConfig) -> Command[Any]:
        proposal, reconciliation = state["proposal"], state["reconciliation"]
        outcome = state["outcome"]
        assert proposal is not None and reconciliation is not None and outcome is not None
        # Nothing with side effects before interrupt(): this node re-runs from the top on resume.
        decision = interrupt(
            approval_payload(proposal, reconciliation), response_schema=ResumeDecision
        )
        _require_role(decision)
        invoice_number = proposal["action"]["invoice_number"]
        if decision.type in ("approve", "reject", "revise") and (
            decision.proposal_id != proposal["proposal_id"]
        ):
            raise ValueError("La decisión no corresponde a la propuesta vigente.")
        if decision.type == "approve":
            return Command(
                goto="execute_action", update={"approval": {"approved_by": decision.actor}}
            )
        if decision.type == "revise":
            if not decision.feedback:
                raise ValueError("Una revisión requiere 'feedback'.")
            return Command(
                goto="agent",
                update={
                    "messages": [
                        *_reply_unanswered(state, "El analista pidió revisar la propuesta."),
                        AIMessage(content=outcome["answer"]),
                        HumanMessage(decision.feedback),
                    ],
                    "proposal": None,
                    "outcome": None,
                    "tool_rounds": 0,
                    "replan_count": 0,
                },
            )
        reason = "rejected" if decision.type == "reject" else "cancelled"
        cancelled = cancelled_outcome(reason, invoice_number)
        return Command(
            goto=END,
            update={
                "messages": [
                    *_reply_unanswered(state, "La propuesta no fue aprobada."),
                    AIMessage(content=cancelled["answer"]),
                ],
                "outcome": cancelled,
            },
        )

    return await_approval


def _system_notice(result: Any, approved_by: str) -> str:
    """How the model learns, in later runs, that the system (not itself) wrote the incident."""
    incident = result.incident
    if result.already_open:
        fact = f"ya existía la incidencia abierta {incident.id}; no se creó otra"
    else:
        fact = f"incidencia {incident.id} registrada"
    return (
        f"Acción ejecutada por el sistema tras la aprobación de {approved_by} (supervisor): "
        f"{fact} para la factura {incident.invoice_number} "
        f"(categoría {incident.category.value}). Evidencia: incident:{incident.id}."
    )


def _executed_answer(result: Any) -> str:
    incident = result.incident
    label = f"la factura {incident.invoice_number} ({incident.category.value})"
    if result.already_open:
        return f"Ya existe la incidencia abierta {incident.id} para {label}; no se creó otra."
    return f"Incidencia {incident.id} registrada para {label}."


def make_execute_action_node(
    reconciliation: ReconciliationService, incidents: IncidentService, limits: "AgentLimits"
) -> Node:
    """The only node that writes: revalidates the proposal against current data first."""

    async def execute_action(state: AgentState, config: RunnableConfig) -> Command[Any]:
        proposal, approval = state["proposal"], state["approval"]
        if proposal is None or approval is None:
            raise ValueError("No hay una propuesta aprobada para ejecutar.")
        action = proposal["action"]
        current = to_jsonable(await reconciliation.reconcile_invoice(action["invoice_number"]))
        if proposal_fingerprint(action, current["data_version"]) != proposal["fingerprint"]:
            return _replan_after_change(state, current, limits)
        result = await incidents.create_from_proposal(
            proposal=proposal,
            thread_id=config["configurable"]["thread_id"],
            run_id=state["run_id"],
            requested_by="analyst",
            approved_by=approval["approved_by"],
        )
        incident_ref = f"incident:{result.incident.id}"
        outcome = {
            "answer": _executed_answer(result),
            "outcome_type": "action_executed",
            "invoice_number": action["invoice_number"],
            "evidence_refs": [*proposal["evidence_refs"], incident_ref],
            "clarification": None,
            "proposed_action": None,
            "incident_id": result.incident.id,
            "already_open": result.already_open,
        }
        notice = _system_notice(result, approval["approved_by"])
        return Command(
            goto="finalize",
            update={
                "outcome": outcome,
                "evidence_refs": [incident_ref],
                "messages": _reply_unanswered(state, notice),
            },
        )

    return execute_action


def _replan_after_change(
    state: AgentState, current: dict[str, Any], limits: "AgentLimits"
) -> Command[Any]:
    """D41: nothing is written; the fresh reconciliation replaces the stale plan."""
    replans = state.get("replan_count", 0)
    invoice_number = state.get("invoice_number")
    notice = (
        "Los datos de la factura cambiaron desde la propuesta; no se registró nada. "
        "Revisá la conciliación vigente."
    )
    update: dict[str, Any] = {
        "messages": _reply_unanswered(state, notice),
        "reconciliation": current,
        "evidence_refs": current["evidence_refs"],
        "proposal": None,
        "approval": None,
        "replan_count": replans + 1,
    }
    if replans < limits.max_replans:
        return Command(goto="agent", update={**update, "outcome": None})
    return Command(
        goto="finalize", update={**update, "outcome": fallback_unable_outcome(invoice_number)}
    )
