import openai
import pytest
from langchain_core.messages import HumanMessage

from app.agent.runner import ERROR_MESSAGES, run_turn
from tests.support.agent import (
    NULL_OBS,
    make_test_graph,
    propose_482,
    reconcile_482,
    submit_482,
    submit_contract,
)
from tests.support.scripted_model import FailingChatModel, ScriptedChatModel, tool_call


async def _turn(graph, message, thread_id="t1", recursion_limit=40):
    return await run_turn(
        graph,
        thread_id=thread_id,
        message=message,
        actor="analyst",
        observability=NULL_OBS,
        recursion_limit=recursion_limit,
    )


async def test_second_turn_keeps_context_and_resets_run_fields(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            reconcile_482(),
            submit_482(),
            tool_call("get_supplier_contract", {"supplier_code": "SUP-001"}),
            submit_contract(),
        ]
    )
    graph = make_test_graph(seeded_session_factory, model)
    first = await _turn(graph, "Investigá FC-00482")
    second = await _turn(graph, "¿Qué dice el contrato?")
    assert first.status == second.status == "completed" and first.run_id != second.run_id
    state = (await graph.aget_state({"configurable": {"thread_id": "t1"}})).values
    assert state["tool_rounds"] == 1 and state["replan_count"] == 0
    assert {"po:OC-1001", "contract:1"} <= set(state["evidence_refs"])
    assert second.reconciliation["invoice_number"] == "FC-00482"  # thread context
    assert any(  # history is not resent: it comes from the checkpoint
        isinstance(m, HumanMessage) and "FC-00482" in m.content for m in model.received[-2]
    )


async def test_threads_are_isolated(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            reconcile_482(),
            submit_482(),
            tool_call("get_supplier_status", {"supplier_code": "SUP-001"}),
            tool_call(
                "submit_outcome",
                {
                    "answer": "El proveedor está activo.",
                    "outcome_type": "answer",
                    "evidence_refs": ["supplier:SUP-001"],
                },
            ),
        ]
    )
    graph = make_test_graph(seeded_session_factory, model)
    await _turn(graph, "Investigá FC-00482", thread_id="t1")
    other = await _turn(graph, "¿Cómo está SUP-001?", thread_id="t2")
    assert other.status == "completed" and other.reconciliation is None
    state = (await graph.aget_state({"configurable": {"thread_id": "t2"}})).values
    assert state["evidence_refs"] == ["supplier:SUP-001"]
    assert state["invoice_number"] is None


async def test_recursion_limit_is_a_controlled_failure(seeded_session_factory):
    model = ScriptedChatModel(script=[reconcile_482(), submit_482()])
    graph = make_test_graph(seeded_session_factory, model)
    result = await _turn(graph, "Investigá FC-00482", recursion_limit=3)
    assert result.status == "failed" and result.error["code"] == "recursion_limit"
    assert result.error["message"] == ERROR_MESSAGES["recursion_limit"]
    assert result.outcome is None


async def test_unexpected_error_is_internal_error_without_traceback(seeded_session_factory):
    graph = make_test_graph(seeded_session_factory, ScriptedChatModel(script=[]))
    result = await _turn(graph, "Hola")
    assert result.status == "failed"
    assert result.error == {"code": "internal_error", "message": ERROR_MESSAGES["internal_error"]}


async def test_llm_api_error_is_llm_unavailable(seeded_session_factory):
    import httpx
    import openai

    class FailingModel(ScriptedChatModel):
        def _generate(self, *args, **kwargs):
            request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
            raise openai.APIConnectionError(request=request)

    graph = make_test_graph(seeded_session_factory, FailingModel(script=[]))
    result = await _turn(graph, "Hola")
    assert result.status == "failed" and result.error["code"] == "llm_unavailable"


def _openai_error(cls, status):
    import httpx

    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return cls(message="boom", response=httpx.Response(status, request=request), body=None)


@pytest.mark.parametrize(
    ("error_class", "status"),
    [
        (openai.AuthenticationError, 401),
        (openai.PermissionDeniedError, 403),
        (openai.NotFoundError, 404),
    ],
)
async def test_llm_configuration_errors_are_llm_misconfigured(
    seeded_session_factory, error_class, status
):
    model = FailingChatModel(script=[], error=_openai_error(error_class, status))
    graph = make_test_graph(seeded_session_factory, model)
    result = await _turn(graph, "Hola")
    assert result.status == "failed" and result.error["code"] == "llm_misconfigured"
    assert result.error["message"] == ERROR_MESSAGES["llm_misconfigured"]


async def test_other_llm_api_errors_stay_llm_unavailable(seeded_session_factory):
    model = FailingChatModel(script=[], error=_openai_error(openai.InternalServerError, 500))
    graph = make_test_graph(seeded_session_factory, model)
    result = await _turn(graph, "Hola")
    assert result.error["code"] == "llm_unavailable"


async def test_interrupt_is_reported_as_interrupted_segment(seeded_session_factory):
    model = ScriptedChatModel(script=[reconcile_482(), propose_482()])
    graph = make_test_graph(seeded_session_factory, model)
    result = await _turn(graph, "Prepará una incidencia")
    assert result.status == "interrupted" and result.outcome is None and result.error is None
    assert result.interrupt["type"] == "approval" and result.interrupt["id"]
    assert result.interrupt["proposed_action"]["invoice_number"] == "FC-00482"


class _CountingObservability(type(NULL_OBS)):
    def __init__(self) -> None:
        self.flushes = 0

    def flush(self) -> None:
        self.flushes += 1


@pytest.mark.parametrize("script", [[reconcile_482(), submit_482()], []])
async def test_each_segment_flushes_its_trace(seeded_session_factory, script):
    # Traces must leave the process at the end of every segment, success or failure:
    # a restart between proposal and approval must not lose the proposal trace.
    observability = _CountingObservability()
    graph = make_test_graph(seeded_session_factory, ScriptedChatModel(script=script))
    await run_turn(
        graph,
        thread_id="t1",
        message="Investigá FC-00482",
        actor="analyst",
        observability=observability,
        recursion_limit=40,
    )
    assert observability.flushes == 1
