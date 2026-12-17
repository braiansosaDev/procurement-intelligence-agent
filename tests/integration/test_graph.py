from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from app.agent.tools import READ_TOOL_NAMES
from tests.support.agent import ANSWER_482, ask, make_test_graph
from tests.support.scripted_model import ScriptedChatModel, tool_call

ANSWER = ANSWER_482


async def test_happy_path_reconciles_and_submits(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            tool_call("reconcile_invoice", {"reference": "FC-00482"}),
            tool_call(
                "submit_outcome",
                {
                    "answer": ANSWER,
                    "outcome_type": "answer",
                    "invoice_number": "FC-00482",
                    "evidence_refs": ["invoice:FC-00482", "po:OC-1001", "receipt:REC-2001"],
                },
            ),
        ]
    )
    state = await ask(
        make_test_graph(seeded_session_factory, model), "Investigá la factura FC-00482"
    )
    assert state["outcome"]["outcome_type"] == "answer"
    assert state["reconciliation"]["status"] == "discrepant"
    assert state["invoice_number"] == "FC-00482" and state["tool_rounds"] == 1
    assert isinstance(state["messages"][-1], AIMessage) and state["messages"][-1].content == ANSWER
    assert isinstance(state["messages"][-2], ToolMessage)  # submit_outcome call answered
    assert all(
        kw == {"tool_choice": "required", "parallel_tool_calls": False} for kw in model.bind_kwargs
    )
    assert model.bound_tool_names[0] == [*READ_TOOL_NAMES, "submit_outcome"]
    assert isinstance(model.received[0][0], SystemMessage)


async def test_model_chooses_tools_dynamically(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            tool_call("get_supplier_contract", {"supplier_code": "SUP-001"}),
            tool_call(
                "submit_outcome",
                {
                    "answer": "El contrato fija el precio unitario de la OC.",
                    "outcome_type": "answer",
                    "evidence_refs": ["contract:1"],
                },
            ),
        ]
    )
    state = await ask(
        make_test_graph(seeded_session_factory, model), "¿Qué dice el contrato de SUP-001?"
    )
    assert state["outcome"]["outcome_type"] == "answer"
    assert state["reconciliation"] is None and "contract:1" in state["evidence_refs"]
