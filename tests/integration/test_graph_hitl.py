import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError
from sqlalchemy import text

from tests.support.agent import (
    PROPOSED_ACTION_482,
    make_test_graph,
    propose_482,
    reconcile_482,
    resume,
    submit_po_ok,
)
from tests.support.scripted_model import ScriptedChatModel, tool_call

CFG = {"configurable": {"thread_id": "t1"}}


async def start(graph, message="Prepará una incidencia", run_id="r1", thread_id="t1"):
    return await graph.ainvoke(
        {"messages": [HumanMessage(message)], "run_id": run_id},
        {"configurable": {"thread_id": thread_id}},
        version="v2",
        durability="sync",
    )


async def count_incidents(session_factory) -> int:
    async with session_factory() as session:
        return (await session.execute(text("SELECT count(*) FROM incidents"))).scalar_one()


def approve(interrupt, actor="supervisor", proposal_id=None):
    return {
        "type": "approve",
        "actor": actor,
        "proposal_id": proposal_id or interrupt.value["proposal_id"],
    }


async def propose(factory, extra_script=()):
    model = ScriptedChatModel(script=[reconcile_482(), propose_482(), *extra_script])
    graph = make_test_graph(factory, model)
    out = await start(graph)
    (interrupt,) = out.interrupts
    return graph, model, interrupt


async def test_write_request_interrupts_with_zero_writes(seeded_session_factory):
    graph = make_test_graph(
        seeded_session_factory, ScriptedChatModel(script=[reconcile_482(), propose_482()])
    )
    out = await start(graph)
    (intr,) = out.interrupts
    assert intr.value["type"] == "approval"
    assert intr.value["proposed_action"]["invoice_number"] == "FC-00482"
    assert intr.value["message"] == "¿Autorizás registrar la incidencia?"
    assert intr.value["impact"]["reconciliation_status"] == "discrepant"
    assert intr.value["impact"]["discrepancies"][0]["difference"] == "600000.00"
    assert await count_incidents(seeded_session_factory) == 0
    state = await graph.aget_state(CFG)
    assert state.next == ("await_approval",) and state.interrupts[0].id == intr.id
    assert state.values["proposal"]["proposal_id"] == intr.value["proposal_id"]
    assert state.values["proposal"]["fingerprint"] and state.values["approval"] is None


async def test_approve_creates_one_incident(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory)
    out = await resume(graph, approve(intr))
    outcome = out.value["outcome"]
    assert outcome["outcome_type"] == "action_executed" and outcome["already_open"] is False
    assert out.interrupts == () and await count_incidents(seeded_session_factory) == 1
    assert outcome["incident_id"] in outcome["answer"]
    assert isinstance(out.value["messages"][-1], AIMessage)
    assert out.value["messages"][-1].content == outcome["answer"]
    assert out.value["approval"] == {"approved_by": "supervisor"}


async def test_executed_action_is_reported_as_a_system_fact(seeded_session_factory):
    # A later run must see that the system (not the model) registered the incident.
    graph, _, intr = await propose(seeded_session_factory)
    out = await resume(graph, approve(intr))
    incident_id = out.value["outcome"]["incident_id"]
    notice = out.value["messages"][-2]
    assert isinstance(notice, ToolMessage) and notice.name == "submit_outcome"
    assert notice.content.startswith("Acción ejecutada por el sistema")
    assert incident_id in notice.content and "supervisor" in notice.content
    assert f"incident:{incident_id}" in out.value["evidence_refs"]
    assert f"incident:{incident_id}" in out.value["outcome"]["evidence_refs"]


async def test_second_proposal_for_the_same_case_reports_the_open_incident(
    seeded_session_factory,
):
    graph, _, intr = await propose(seeded_session_factory)
    first = await resume(graph, approve(intr))
    other_model = ScriptedChatModel(
        script=[reconcile_482(), tool_call("submit_outcome", _proposal_args("Otra razón."))]
    )
    other = make_test_graph(seeded_session_factory, other_model)
    out = await start(other, run_id="r2", thread_id="t2")
    (second,) = out.interrupts
    assert second.value["proposal_id"] != intr.value["proposal_id"]
    done = await resume(other, approve(second), thread_id="t2")
    assert done.value["outcome"]["already_open"] is True
    assert done.value["outcome"]["incident_id"] == first.value["outcome"]["incident_id"]
    assert "Ya existe" in done.value["outcome"]["answer"]
    assert await count_incidents(seeded_session_factory) == 1


def _proposal_args(reason: str) -> dict:
    return {
        "answer": "Propongo registrar una incidencia por las diferencias de la conciliación.",
        "outcome_type": "proposed_action",
        "invoice_number": "FC-00482",
        "evidence_refs": ["invoice:FC-00482", "po:OC-1001"],
        "proposed_action": {**PROPOSED_ACTION_482, "reason": reason},
    }


@pytest.mark.parametrize(
    ("decision_type", "reason"), [("reject", "rejected"), ("cancel", "cancelled")]
)
async def test_reject_or_cancel_ends_without_writes(seeded_session_factory, decision_type, reason):
    graph, _, intr = await propose(seeded_session_factory)
    actor = "supervisor" if decision_type == "reject" else "analyst"
    decision = {"type": decision_type, "actor": actor, "proposal_id": intr.value["proposal_id"]}
    if decision_type == "cancel":
        decision.pop("proposal_id")
    out = await resume(graph, decision)
    assert out.value["outcome"]["outcome_type"] == "cancelled"
    assert out.value["outcome"]["cancel_reason"] == reason
    assert await count_incidents(seeded_session_factory) == 0
    state = await graph.aget_state(CFG)
    assert state.interrupts == () and state.next == ()
    assert isinstance(state.values["messages"][-1], AIMessage)


async def test_revise_produces_a_new_proposal(seeded_session_factory):
    revised = tool_call("submit_outcome", _proposal_args("Detallar también la recepción."))
    graph, model, first = await propose(seeded_session_factory, [revised])
    out = await resume(
        graph,
        {
            "type": "revise",
            "actor": "analyst",
            "proposal_id": first.value["proposal_id"],
            "feedback": "Detallá también la recepción parcial.",
        },
    )
    (second,) = out.interrupts
    assert second.value["proposal_id"] != first.value["proposal_id"] and second.id != first.id
    assert second.value["proposed_action"]["reason"] == "Detallar también la recepción."
    last_prompt = model.received[-1]
    assert any(
        isinstance(m, HumanMessage) and m.content == "Detallá también la recepción parcial."
        for m in last_prompt
    )
    assert await count_incidents(seeded_session_factory) == 0
    state = await graph.aget_state(CFG)
    assert state.values["tool_rounds"] == 0 and state.values["replan_count"] == 0
    # the old proposal cannot be approved any more
    with pytest.raises(ValueError, match="propuesta vigente"):
        await resume(graph, approve(first))
    assert await count_incidents(seeded_session_factory) == 0


async def test_clarification_answer_resumes_and_completes(seeded_session_factory):
    model = ScriptedChatModel(
        script=[
            tool_call("get_invoice", {"reference": "FC700"}),
            tool_call(
                "submit_outcome",
                {
                    "answer": "Hay varias facturas con ese número.",
                    "outcome_type": "needs_input",
                    "clarification": {
                        "question": "¿Cuál factura querés consultar?",
                        "options": ["FC-00700", "FC 700", "FC-0700"],
                    },
                },
            ),
            tool_call("get_invoice", {"reference": "FC-00700"}),
            tool_call(
                "submit_outcome",
                {
                    "answer": "La factura FC-00700 está registrada.",
                    "outcome_type": "answer",
                    "invoice_number": "FC-00700",
                    "evidence_refs": ["invoice:FC-00700"],
                },
            ),
        ]
    )
    graph = make_test_graph(seeded_session_factory, model)
    out = await start(graph, "Mostrame la factura FC700")
    (intr,) = out.interrupts
    assert intr.value["type"] == "clarification"
    assert intr.value["question"] == "¿Cuál factura querés consultar?"
    assert "FC-00700" in intr.value["options"]
    done = await resume(graph, {"type": "answer", "actor": "analyst", "answer": "FC-00700"})
    assert done.interrupts == () and done.value["outcome"]["outcome_type"] == "answer"
    assert done.value["run_id"] == "r1" and done.value["invoice_number"] == "FC-00700"
    humans = [m.content for m in done.value["messages"] if isinstance(m, HumanMessage)]
    assert humans == ["Mostrame la factura FC700", "FC-00700"]
    # every tool call of the history was answered
    answered = {m.tool_call_id for m in done.value["messages"] if isinstance(m, ToolMessage)}
    called = {
        c["id"] for m in done.value["messages"] if isinstance(m, AIMessage) for c in m.tool_calls
    }
    assert called <= answered


async def test_changed_invoice_is_not_written_and_replans(seeded_session_factory):
    changed = tool_call(
        "submit_outcome",
        {
            "answer": "Los datos de la factura cambiaron; hay que revisar la conciliación vigente.",
            "outcome_type": "answer",
            "invoice_number": "FC-00482",
            "evidence_refs": ["invoice:FC-00482"],
        },
    )
    graph, _, intr = await propose(seeded_session_factory, [changed])
    old_version = (await graph.aget_state(CFG)).values["reconciliation"]["data_version"]
    async with seeded_session_factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE invoice_lines SET unit_price='640000.00' WHERE invoice_id = "
                "(SELECT id FROM invoices WHERE number='FC-00482')"
            )
        )
    out = await resume(graph, approve(intr))
    assert await count_incidents(seeded_session_factory) == 0
    assert out.interrupts == () and out.value["outcome"]["outcome_type"] == "answer"
    assert out.value["reconciliation"]["data_version"] != old_version
    assert out.value["proposal"] is None and out.value["approval"] is None
    assert out.value["replan_count"] == 1
    notices = [
        m.content
        for m in out.value["messages"]
        if isinstance(m, ToolMessage) and "cambiaron" in str(m.content)
    ]
    assert len(notices) == 1


async def test_changed_invoice_with_no_replans_left_is_unable_to_complete(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory)
    await graph.aupdate_state(CFG, {"replan_count": 2}, as_node="prepare_proposal")
    async with seeded_session_factory() as session, session.begin():
        await session.execute(text("UPDATE invoice_lines SET unit_price='640000.00'"))
    out = await graph.ainvoke(_resume_command(approve(intr)), CFG, version="v2", durability="sync")
    assert out.value["outcome"]["outcome_type"] == "unable_to_complete"
    assert await count_incidents(seeded_session_factory) == 0


def _resume_command(decision):
    from langgraph.types import Command

    return Command(resume=decision)


async def test_mismatched_proposal_id_fails_closed(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory)
    with pytest.raises(ValueError, match="propuesta vigente"):
        await resume(graph, approve(intr, proposal_id="otra-propuesta"))
    assert await count_incidents(seeded_session_factory) == 0


async def test_analyst_cannot_approve_even_if_the_service_let_it_through(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory)
    with pytest.raises(ValueError, match="no puede"):
        await resume(graph, approve(intr, actor="analyst"))
    assert await count_incidents(seeded_session_factory) == 0


async def test_invalid_resume_payload_is_rejected_by_the_schema(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory)
    with pytest.raises(ValidationError):
        await resume(graph, {"type": "approve", "actor": "supervisor", "unexpected": 1})
    assert await count_incidents(seeded_session_factory) == 0
    done = await resume(graph, approve(intr))  # the interrupt can still be answered
    assert done.value["outcome"]["outcome_type"] == "action_executed"


async def test_new_run_resets_proposal_and_approval(seeded_session_factory):
    graph, _, intr = await propose(seeded_session_factory, [submit_po_ok()])
    await resume(graph, approve(intr))
    state = (await graph.aget_state(CFG)).values
    assert state["proposal"] is not None and state["approval"] is not None
    out = await start(graph, "¿Cómo está la OC-1001?", run_id="r2")
    assert out.interrupts == () and out.value["run_id"] == "r2"
    assert out.value["proposal"] is None and out.value["approval"] is None
    assert out.value["outcome"]["outcome_type"] == "answer"
