import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import text

from tests.support.agent import (
    propose_482,
    reconcile_482,
    submit_482,
    submit_contract,
)
from tests.support.api import as_analyst, as_supervisor
from tests.support.scripted_model import ScriptedChatModel, tool_call

API = "/api/v1"


async def count_incidents(api) -> int:
    async with api.app.engine.connect() as connection:
        return (await connection.execute(text("SELECT count(*) FROM incidents"))).scalar_one()


async def new_thread(api):
    response = await api.client.post(
        f"{API}/threads", json={"title": "FC-00482"}, headers=as_analyst
    )
    return response.json()["id"]


async def post_run(api, thread_id, message):
    response = await api.client.post(
        f"{API}/threads/{thread_id}/runs", json={"message": message}, headers=as_analyst
    )
    assert response.status_code == 201, response.text
    return response.json()


def resume(api, run, headers=as_supervisor, **body):
    interrupt = run["interrupt"]
    payload = {"type": "approve", "interrupt_id": interrupt["id"]}
    if interrupt["type"] == "approval":
        payload["proposal_id"] = interrupt["proposal_id"]
    return api.client.post(
        f"{API}/runs/{run['id']}/resume", json={**payload, **body}, headers=headers
    )


async def waiting_run(api):
    thread_id = await new_thread(api)
    run = await post_run(api, thread_id, "Prepará una incidencia")
    assert run["status"] == "waiting_for_approval"
    return thread_id, run


async def test_concurrent_approvals_create_one_incident(make_api):
    api = await make_api(reconcile_482, propose_482)
    _, run = await waiting_run(api)
    a, b = await asyncio.gather(resume(api, run), resume(api, run))
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    loser = a if a.status_code == 409 else b
    assert loser.json()["error"]["code"] in {"run_state_changed", "invalid_resume_type"}
    assert await count_incidents(api) == 1
    final = (await api.client.get(f"{API}/runs/{run['id']}", headers=as_supervisor)).json()
    assert final["status"] == "completed" and final["segments"] == 2


async def test_duplicate_approval_after_completion_is_409_without_effects(make_api):
    api = await make_api(reconcile_482, propose_482)
    _, run = await waiting_run(api)
    first = await resume(api, run)
    assert first.status_code == 200
    again = await resume(api, run)
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_resume_type"
    assert await count_incidents(api) == 1


async def test_analyst_approval_is_403_with_zero_writes(make_api):
    api = await make_api(reconcile_482, propose_482)
    _, run = await waiting_run(api)
    response = await resume(api, run, headers=as_analyst)
    assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden"
    assert await count_incidents(api) == 0
    still = (await api.client.get(f"{API}/runs/{run['id']}", headers=as_analyst)).json()
    assert still["status"] == "waiting_for_approval"


async def test_rejection_cancels_run(make_api):
    api = await make_api(reconcile_482, propose_482)
    thread_id, run = await waiting_run(api)
    response = await resume(api, run, type="reject", reason="No corresponde")
    body = response.json()
    assert response.status_code == 200 and body["status"] == "cancelled"
    assert body["cancel_reason"] == "rejected" and body["result"]["outcome_type"] == "cancelled"
    assert await count_incidents(api) == 0
    detail = (await api.client.get(f"{API}/threads/{thread_id}", headers=as_analyst)).json()
    assert detail["status"] == "idle"


async def test_revision_invalidates_previous_proposal(make_api):
    revised = tool_call(
        "submit_outcome",
        {
            "answer": "Propongo registrar la incidencia con el detalle ampliado.",
            "outcome_type": "proposed_action",
            "invoice_number": "FC-00482",
            "evidence_refs": ["invoice:FC-00482", "po:OC-1001"],
            "proposed_action": {
                "type": "create_incident",
                "invoice_number": "FC-00482",
                "category": "reconciliation_discrepancy",
                "reason": "Detalle ampliado.",
            },
        },
    )
    api = await make_api(model=ScriptedChatModel(script=[reconcile_482(), propose_482(), revised]))
    _, run = await waiting_run(api)
    response = await resume(
        api, run, headers=as_analyst, type="revise", feedback="Ampliá el detalle."
    )
    new = response.json()
    assert response.status_code == 200 and new["id"] == run["id"]
    assert new["status"] == "waiting_for_approval"
    assert new["interrupt"]["proposal_id"] != run["interrupt"]["proposal_id"]
    stale = await resume(api, run)  # approves the previous proposal
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "interrupt_mismatch"
    assert await count_incidents(api) == 0
    approved = await resume(api, new)
    assert approved.status_code == 200 and approved.json()["status"] == "completed"
    assert await count_incidents(api) == 1


async def test_clarification_answer_resumes_same_run(make_api):
    needs_input = tool_call(
        "submit_outcome",
        {
            "answer": "Necesito saber qué factura investigar.",
            "outcome_type": "needs_input",
            "clarification": {"question": "¿Cuál factura?", "options": ["FC-00482"]},
        },
    )
    api = await make_api(
        model=ScriptedChatModel(script=[needs_input, reconcile_482(), submit_482()])
    )
    thread_id = await new_thread(api)
    run = await post_run(api, thread_id, "Investigá la factura")
    assert run["status"] == "waiting_for_input" and run["interrupt"]["type"] == "clarification"
    assert run["interrupt"]["options"] == ["FC-00482"]
    response = await api.client.post(
        f"{API}/runs/{run['id']}/resume",
        json={"type": "answer", "interrupt_id": run["interrupt"]["id"], "answer": "FC-00482"},
        headers=as_analyst,
    )
    body = response.json()
    assert response.status_code == 200 and body["id"] == run["id"]
    assert body["status"] == "completed" and body["segments"] == 2
    assert body["result"]["reconciliation"]["status"] == "discrepant"
    runs = (await api.client.get(f"{API}/threads/{thread_id}/runs", headers=as_analyst)).json()
    assert len(runs["items"]) == 1


async def test_new_run_during_interrupt_is_409(make_api):
    api = await make_api(reconcile_482, propose_482)
    thread_id, run = await waiting_run(api)
    response = await api.client.post(
        f"{API}/threads/{thread_id}/runs", json={"message": "otra cosa"}, headers=as_analyst
    )
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "run_active" and error["details"]["active_run_id"] == run["id"]


async def test_follow_up_run_keeps_context(make_api):
    contract = tool_call("get_supplier_contract", {"supplier_code": "SUP-001"})
    model = ScriptedChatModel(script=[reconcile_482(), submit_482(), contract, submit_contract()])
    api = await make_api(model=model)
    thread_id = await new_thread(api)
    await post_run(api, thread_id, "Investigá FC-00482")
    second = await post_run(api, thread_id, "¿Qué dice el contrato?")
    assert second["status"] == "completed"
    assert second["result"]["reconciliation"]["invoice_number"] == "FC-00482"
    assert "contract:1" in second["result"]["evidence_refs"]
    prompt = model.received[-1]
    assert any(isinstance(m, HumanMessage) and "FC-00482" in m.content for m in prompt)


async def test_independent_threads_do_not_mix(make_api):
    status = tool_call("get_supplier_status", {"supplier_code": "SUP-001"})
    answer = tool_call(
        "submit_outcome",
        {
            "answer": "El proveedor SUP-001 fue consultado.",
            "outcome_type": "answer",
            "evidence_refs": ["supplier:SUP-001"],
        },
    )
    api = await make_api(
        model=ScriptedChatModel(script=[reconcile_482(), submit_482(), status, answer])
    )
    first, second = await new_thread(api), await new_thread(api)
    await post_run(api, first, "Investigá FC-00482")
    other = await post_run(api, second, "¿Cómo está SUP-001?")
    assert other["result"]["reconciliation"] is None
    messages = (await api.client.get(f"{API}/threads/{second}/messages", headers=as_analyst)).json()
    assert all("FC-00482" not in m["content"] for m in messages)


async def test_r1_to_r4_sequence(make_api):
    contract = tool_call("get_supplier_contract", {"supplier_code": "SUP-001"})
    r4 = tool_call(
        "submit_outcome",
        {
            "answer": "La incidencia registrada corresponde a la factura FC-00482.",
            "outcome_type": "answer",
            "invoice_number": "FC-00482",
            "evidence_refs": ["invoice:FC-00482"],
        },
    )
    model = ScriptedChatModel(
        script=[reconcile_482(), submit_482(), contract, submit_contract(), propose_482(), r4]
    )
    api = await make_api(model=model)
    thread_id = await new_thread(api)
    r1 = await post_run(api, thread_id, "Investigá la factura FC-00482")
    r2 = await post_run(api, thread_id, "¿Qué dice el contrato?")
    r3 = await post_run(api, thread_id, "Prepará una incidencia por esas diferencias")
    assert (r1["status"], r2["status"], r3["status"]) == (
        "completed",
        "completed",
        "waiting_for_approval",
    )
    approved = (await resume(api, r3)).json()
    assert approved["id"] == r3["id"] and approved["status"] == "completed"
    incident_id = approved["result"]["incident_id"]
    r4_run = await post_run(api, thread_id, "¿Cuál fue la incidencia?")
    assert r4_run["status"] == "completed" and r4_run["id"] not in {r1["id"], r2["id"], r3["id"]}
    history = [m for m in model.received[-1] if isinstance(m, AIMessage)]
    assert any(incident_id in str(m.content) for m in history)  # R4 sees the incident in context
    runs = (await api.client.get(f"{API}/threads/{thread_id}/runs", headers=as_analyst)).json()
    assert len(runs["items"]) == 4
    assert await count_incidents(api) == 1
    messages = (
        await api.client.get(f"{API}/threads/{thread_id}/messages", headers=as_analyst)
    ).json()
    assert [m["role"] for m in messages].count("user") == 4
