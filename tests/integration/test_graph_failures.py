import json

from langchain_core.messages import ToolMessage

from app.agent.prompts import FALLBACK_UNABLE_ANSWER
from tests.support.agent import ANSWER_482, ask, make_test_graph, reconcile_482
from tests.support.scripted_model import ScriptedChatModel, tool_call


async def test_invented_evidence_is_rejected_then_corrected(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            reconcile_482(),
            tool_call(
                "submit_outcome",
                {
                    "answer": "No concilia.",
                    "outcome_type": "answer",
                    "evidence_refs": ["po:OC-9999"],
                },
            ),
            tool_call(
                "submit_outcome",
                {
                    "answer": "No concilia.",
                    "outcome_type": "answer",
                    "evidence_refs": ["po:OC-1001"],
                },
            ),
        ]
    )
    state = await ask(make_test_graph(seeded_session_factory, model), "Investigá FC-00482")
    assert state["replan_count"] == 1 and state["outcome"]["evidence_refs"] == ["po:OC-1001"]
    errors = [m for m in state["messages"] if isinstance(m, ToolMessage) and m.status == "error"]
    assert "po:OC-9999" in errors[0].content


async def test_ungrounded_amount_is_rejected(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            reconcile_482(),
            tool_call(
                "submit_outcome",
                {
                    "answer": "La diferencia es de ARS 650.000.",
                    "outcome_type": "answer",
                    "evidence_refs": ["invoice:FC-00482"],
                },
            ),
            tool_call(
                "submit_outcome",
                {
                    "answer": ANSWER_482,
                    "outcome_type": "answer",
                    "evidence_refs": ["invoice:FC-00482"],
                },
            ),
        ]
    )
    state = await ask(make_test_graph(seeded_session_factory, model), "Investigá FC-00482")
    errors = [m for m in state["messages"] if isinstance(m, ToolMessage) and m.status == "error"]
    assert len(errors) == 1 and "ARS 650.000" in errors[0].content
    assert state["replan_count"] == 1 and state["outcome"]["answer"] == ANSWER_482


async def test_invalid_submit_arguments_are_rejected(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            tool_call("submit_outcome", {"answer": "x", "outcome_type": "needs_input"}),
            tool_call("submit_outcome", {"answer": "No hay datos.", "outcome_type": "answer"}),
        ]
    )
    state = await ask(make_test_graph(seeded_session_factory, model), "Hola")
    assert state["replan_count"] == 1 and state["outcome"]["answer"] == "No hay datos."


async def test_replans_exhausted_returns_honest_partial_result(seeded_session_factory):
    def bad():
        return tool_call(
            "submit_outcome",
            {"answer": "x", "outcome_type": "answer", "evidence_refs": ["po:OC-9999"]},
        )

    model = ScriptedChatModel(script=[bad(), bad(), bad()])
    state = await ask(make_test_graph(seeded_session_factory, model), "Investigá FC-00482")
    assert state["outcome"]["outcome_type"] == "unable_to_complete"
    assert state["messages"][-1].content == FALLBACK_UNABLE_ANSWER


async def test_tool_round_limit_forces_submit(seeded_session_factory):
    reads = [tool_call("get_supplier_status", {"supplier_code": "SUP-001"}) for _ in range(6)]
    final = tool_call(
        "submit_outcome",
        {
            "answer": "Resultado parcial: el proveedor está activo.",
            "outcome_type": "answer",
            "evidence_refs": ["supplier:SUP-001"],
        },
    )
    model = ScriptedChatModel(script=[*reads, final])
    state = await ask(make_test_graph(seeded_session_factory, model), "Revisá el proveedor")
    assert model.bound_tool_names[-1] == ["submit_outcome"]
    assert state["tool_rounds"] == 6 and state["outcome"]["outcome_type"] == "answer"


async def test_unknown_tool_and_invalid_arguments_do_not_break_the_run(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            tool_call("delete_everything", {}),
            tool_call("search_invoices", {"limit": 500}),
            tool_call(
                "submit_outcome",
                {"answer": "No pude consultar.", "outcome_type": "unable_to_complete"},
            ),
        ]
    )
    state = await ask(make_test_graph(seeded_session_factory, model), "Buscá facturas")
    codes = [
        json.loads(m.content)["error"]["code"]
        for m in state["messages"]
        if isinstance(m, ToolMessage) and m.status == "error"
    ]
    assert codes == ["unknown_tool", "invalid_arguments"]
    assert state["outcome"]["outcome_type"] == "unable_to_complete"
    assert state["tool_rounds"] == 2
