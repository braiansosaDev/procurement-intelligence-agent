import pytest
from sqlalchemy import text

from app.application.conversations import ConversationService
from app.application.errors import ConflictError, ForbiddenError, NotFoundError
from app.application.incidents import IncidentService
from app.domain.runs import RunStatus
from app.infrastructure.db.conversation_store import SqlConversationStore
from tests.support.agent import (
    ANSWER_482,
    NULL_OBS,
    make_test_graph,
    propose_482,
    reconcile_482,
    submit_482,
    submit_po_ok,
)
from tests.support.scripted_model import FailingChatModel, ScriptedChatModel, tool_call

PROPOSE_SCRIPT = [reconcile_482, propose_482]


@pytest.fixture
def build_service(seeded_session_factory):
    def build(*script, model=None) -> ConversationService:
        chat_model = model or ScriptedChatModel(script=[make() for make in script])
        graph = make_test_graph(seeded_session_factory, chat_model)
        store = SqlConversationStore(seeded_session_factory)
        return ConversationService(store, graph, NULL_OBS, recursion_limit=40)

    return build


@pytest.fixture
def count_incidents(seeded_session_factory):
    async def count() -> int:
        async with seeded_session_factory() as session:
            return (await session.execute(text("SELECT count(*) FROM incidents"))).scalar_one()

    return count


async def waiting_for_approval(service, message="Prepará una incidencia"):
    thread = await service.create_thread(actor="analyst", title="FC-00482")
    run = await service.start_run(actor="analyst", thread_id=thread.id, message=message)
    assert run.status == RunStatus.WAITING_FOR_APPROVAL
    return thread, run


def approve_request(run):
    return {
        "type": "approve",
        "interrupt_id": run.current_interrupt_id,
        "proposal_id": run.proposal_id,
    }


async def test_start_run_completes_and_is_listed(build_service):
    service = build_service(reconcile_482, submit_482)
    thread = await service.create_thread(actor="analyst", title="FC-00482")
    run = await service.start_run(
        actor="analyst", thread_id=thread.id, message="Investigá FC-00482"
    )
    assert run.status == RunStatus.COMPLETED and run.segments == 1 and run.finished_at is not None
    assert run.outcome["answer"] == ANSWER_482 and run.reconciliation["status"] == "discrepant"
    assert run.current_interrupt_id is None and run.error is None
    listed = await service.list_runs(actor="analyst", thread_id=thread.id, limit=10, offset=0)
    assert [r.id for r in listed] == [run.id]
    _, active = await service.get_thread(actor="analyst", thread_id=thread.id)
    assert active is None
    assert (await service.get_run(actor="analyst", run_id=run.id)).id == run.id
    audit = await service._store.list_audit(run.id)
    assert [e["type"] for e in audit] == [
        "run_created",
        "segment_started",
        "segment_finished",
        "run_transition",
    ]
    assert audit[2]["data"]["segment"] == 1 and audit[2]["data"]["status"] == "completed"
    assert audit[3]["data"] == {"from": "running", "to": "completed"}


async def test_new_run_while_waiting_is_409(build_service):
    service = build_service(*PROPOSE_SCRIPT)
    thread, run = await waiting_for_approval(service)
    assert run.interrupt["proposal_id"] == run.proposal_id
    assert run.interrupt["type"] == "approval" and run.interrupt["id"] == run.current_interrupt_id
    with pytest.raises(ConflictError) as exc:
        await service.start_run(actor="analyst", thread_id=thread.id, message="otra")
    assert exc.value.code == "run_active" and exc.value.details["active_run_id"] == run.id
    _, active = await service.get_thread(actor="analyst", thread_id=thread.id)
    assert active.id == run.id


async def test_analyst_cannot_approve(build_service, count_incidents):
    service = build_service(*PROPOSE_SCRIPT)
    _, run = await waiting_for_approval(service)
    with pytest.raises(ForbiddenError) as exc:
        await service.resume_run(actor="analyst", run_id=run.id, request=approve_request(run))
    assert exc.value.code == "forbidden"
    again = await service.get_run(actor="analyst", run_id=run.id)
    assert again.status == RunStatus.WAITING_FOR_APPROVAL and again.version == run.version
    assert await count_incidents() == 0


async def test_supervisor_approves_same_run(build_service, count_incidents):
    service = build_service(*PROPOSE_SCRIPT)
    _, run = await waiting_for_approval(service)
    done = await service.resume_run(actor="supervisor", run_id=run.id, request=approve_request(run))
    assert done.id == run.id and done.status == RunStatus.COMPLETED and done.segments == 2
    assert done.outcome["outcome_type"] == "action_executed" and done.outcome["incident_id"]
    assert done.current_interrupt_id is None and done.interrupt is None
    assert await count_incidents() == 1
    types = [e["type"] for e in await service._store.list_audit(run.id)]
    assert types.count("segment_started") == 2 and "approval_decision" in types
    assert "incident_created" in types
    decision = next(
        e for e in await service._store.list_audit(run.id) if e["type"] == "approval_decision"
    )
    assert decision["actor"] == "supervisor" and decision["data"]["decision"] == "approve"


async def test_answer_only_valid_while_waiting_for_input(build_service):
    service = build_service(*PROPOSE_SCRIPT)
    _, run = await waiting_for_approval(service)
    request = {"type": "answer", "interrupt_id": run.current_interrupt_id, "answer": "FC-00482"}
    with pytest.raises(ConflictError) as exc:
        await service.resume_run(actor="analyst", run_id=run.id, request=request)
    assert exc.value.code == "invalid_resume_type"


async def test_reject_cancels_with_reason(build_service, count_incidents):
    service = build_service(*PROPOSE_SCRIPT, submit_po_ok)
    thread, run = await waiting_for_approval(service)
    request = {**approve_request(run), "type": "reject", "reason": "No corresponde"}
    done = await service.resume_run(actor="supervisor", run_id=run.id, request=request)
    assert done.status == RunStatus.CANCELLED and done.cancel_reason == "rejected"
    assert done.outcome["outcome_type"] == "cancelled" and done.finished_at is not None
    assert await count_incidents() == 0
    nxt = await service.start_run(actor="analyst", thread_id=thread.id, message="¿Cómo está la OC?")
    assert nxt.status == RunStatus.COMPLETED and nxt.id != run.id


async def test_analyst_cancel_during_approval(build_service):
    service = build_service(*PROPOSE_SCRIPT)
    _, run = await waiting_for_approval(service)
    request = {"type": "cancel", "interrupt_id": run.current_interrupt_id}
    done = await service.resume_run(actor="analyst", run_id=run.id, request=request)
    assert done.status == RunStatus.CANCELLED and done.cancel_reason == "cancelled"


async def test_stale_interrupt_after_revise_is_409(build_service, count_incidents):
    revised = lambda: tool_call(  # noqa: E731
        "submit_outcome",
        {
            "answer": "Propongo registrar la incidencia con el detalle pedido.",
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
    service = build_service(*PROPOSE_SCRIPT, revised)
    _, run = await waiting_for_approval(service)
    request = {**approve_request(run), "type": "revise", "feedback": "Ampliá el detalle."}
    revised_run = await service.resume_run(actor="analyst", run_id=run.id, request=request)
    assert revised_run.status == RunStatus.WAITING_FOR_APPROVAL and revised_run.id == run.id
    assert revised_run.current_interrupt_id != run.current_interrupt_id
    assert revised_run.proposal_id != run.proposal_id and revised_run.segments == 2
    with pytest.raises(ConflictError) as exc:
        await service.resume_run(actor="supervisor", run_id=run.id, request=approve_request(run))
    assert exc.value.code == "interrupt_mismatch"
    assert await count_incidents() == 0
    done = await service.resume_run(
        actor="supervisor", run_id=run.id, request=approve_request(revised_run)
    )
    assert done.status == RunStatus.COMPLETED and await count_incidents() == 1


async def test_clarification_answer_resumes_the_same_run(build_service):
    needs_input = lambda: tool_call(  # noqa: E731
        "submit_outcome",
        {
            "answer": "Necesito saber cuál factura.",
            "outcome_type": "needs_input",
            "clarification": {"question": "¿Cuál factura?", "options": ["FC-00482"]},
        },
    )
    service = build_service(needs_input, reconcile_482, submit_482)
    thread = await service.create_thread(actor="analyst", title="x")
    run = await service.start_run(
        actor="analyst", thread_id=thread.id, message="Investigá la factura"
    )
    assert run.status == RunStatus.WAITING_FOR_INPUT and run.interrupt["type"] == "clarification"
    assert run.proposal_id is None
    request = {"type": "answer", "interrupt_id": run.current_interrupt_id, "answer": "FC-00482"}
    done = await service.resume_run(actor="analyst", run_id=run.id, request=request)
    assert done.id == run.id and done.status == RunStatus.COMPLETED and done.segments == 2
    assert done.outcome["answer"] == ANSWER_482


async def test_cancel_clarification(build_service):
    needs_input = lambda: tool_call(  # noqa: E731
        "submit_outcome",
        {
            "answer": "Necesito saber cuál factura.",
            "outcome_type": "needs_input",
            "clarification": {"question": "¿Cuál factura?"},
        },
    )
    service = build_service(needs_input)
    thread = await service.create_thread(actor="analyst", title="x")
    run = await service.start_run(actor="analyst", thread_id=thread.id, message="Investigá")
    request = {"type": "cancel", "interrupt_id": run.current_interrupt_id}
    done = await service.resume_run(actor="analyst", run_id=run.id, request=request)
    assert done.status == RunStatus.CANCELLED and done.cancel_reason == "cancelled"


async def test_failed_segment_marks_run_failed(build_service):
    model = FailingChatModel(script=[], error=RuntimeError("secret internal detail"))
    service = build_service(model=model)
    thread = await service.create_thread(actor="analyst", title="x")
    run = await service.start_run(actor="analyst", thread_id=thread.id, message="Hola")
    assert run.status == RunStatus.FAILED and run.finished_at is not None
    assert run.error["code"] == "internal_error" and set(run.error) == {"code", "message"}
    assert "secret" not in run.error["message"] and "Traceback" not in str(run.error)
    assert run.outcome is None
    _, active = await service.get_thread(actor="analyst", thread_id=thread.id)
    assert active is None  # a failed run frees the thread


async def test_messages_are_public_only(build_service):
    service = build_service(reconcile_482, submit_482)
    thread = await service.create_thread(actor="analyst", title="x")
    await service.start_run(actor="analyst", thread_id=thread.id, message="Investigá FC-00482")
    messages = await service.list_messages(actor="analyst", thread_id=thread.id)
    assert messages == [
        {"role": "user", "content": "Investigá FC-00482"},
        {"role": "assistant", "content": ANSWER_482},
    ]
    empty = await service.create_thread(actor="analyst", title="vacío")
    assert await service.list_messages(actor="analyst", thread_id=empty.id) == []


async def test_other_analyst_thread_is_not_found(build_service, seeded_session_factory):
    service = build_service()
    foreign = await SqlConversationStore(seeded_session_factory).create_thread(
        title="ajeno", owner="otro"
    )
    for call in (
        service.start_run(actor="analyst", thread_id=foreign.id, message="hola"),
        service.get_thread(actor="analyst", thread_id=foreign.id),
        service.list_messages(actor="analyst", thread_id=foreign.id),
        service.list_runs(actor="analyst", thread_id=foreign.id, limit=5, offset=0),
    ):
        with pytest.raises(NotFoundError) as exc:
            await call
        assert exc.value.code == "thread_not_found"


async def test_roles_on_threads_and_runs(build_service, seeded_session_factory):
    service = build_service(*PROPOSE_SCRIPT)
    with pytest.raises(ForbiddenError):
        await service.create_thread(actor="supervisor", title="x")
    thread, run = await waiting_for_approval(service)
    with pytest.raises(ForbiddenError):
        await service.start_run(actor="supervisor", thread_id=thread.id, message="hola")
    assert (await service.get_run(actor="supervisor", run_id=run.id)).id == run.id
    store = SqlConversationStore(seeded_session_factory)
    other = await store.create_thread(title="ajeno", owner="otro")
    foreign_run = await store.create_run(thread_id=other.id, message="m", created_by="otro")
    with pytest.raises(NotFoundError) as exc:
        await service.get_run(actor="analyst", run_id=foreign_run.id)
    assert exc.value.code == "run_not_found"
    with pytest.raises(NotFoundError):
        await service.get_run(actor="supervisor", run_id="missing")
    listed = await service.list_threads(actor="analyst", limit=10, offset=0)
    assert [(t.id, active.id) for t, active in listed] == [(thread.id, run.id)]
    assert await service.list_threads(actor="supervisor", limit=10, offset=0) == []


async def test_a_failed_resume_does_not_block_the_next_run(
    build_service, count_incidents, monkeypatch
):
    service = build_service(*PROPOSE_SCRIPT, submit_po_ok)
    thread, run = await waiting_for_approval(service)

    async def broken(self, **kwargs):
        raise RuntimeError("database exploded")

    with monkeypatch.context() as patch:
        patch.setattr(IncidentService, "create_from_proposal", broken)
        done = await service.resume_run(
            actor="supervisor", run_id=run.id, request=approve_request(run)
        )
    assert done.status == RunStatus.FAILED and done.error["code"] == "internal_error"
    assert await count_incidents() == 0
    nxt = await service.start_run(actor="analyst", thread_id=thread.id, message="¿Cómo está la OC?")
    assert nxt.status == RunStatus.COMPLETED and nxt.outcome["outcome_type"] == "answer"
