import asyncio

import pytest

from app.application.errors import ApplicationError, ConflictError, NotFoundError
from app.domain.runs import RunStatus
from app.infrastructure.db.conversation_store import SqlConversationStore


@pytest.fixture
def store(session_factory):
    return SqlConversationStore(session_factory)


async def _waiting_run(store, interrupt_id="i1"):
    thread = await store.create_thread(title="FC-00482", owner="analyst")
    run = await store.create_run(thread_id=thread.id, message="hola", created_by="analyst")
    return await store.transition(
        run.id,
        expected_version=1,
        expected_status=RunStatus.RUNNING,
        status=RunStatus.WAITING_FOR_APPROVAL,
        current_interrupt_id=interrupt_id,
        interrupt={"type": "approval", "proposal_id": "p1"},
        proposal_id="p1",
    )


def test_application_errors_expose_http_status():
    assert issubclass(ConflictError, ApplicationError) and ConflictError.http_status == 409
    assert NotFoundError.http_status == 404


async def test_only_one_active_run_per_thread(store):
    t = await store.create_thread(title="FC-00482", owner="analyst")
    r1 = await store.create_run(thread_id=t.id, message="hola", created_by="analyst")
    with pytest.raises(ConflictError) as exc:
        await store.create_run(thread_id=t.id, message="otra", created_by="analyst")
    assert exc.value.code == "run_active" and exc.value.details["active_run_id"] == r1.id
    await store.transition(
        r1.id, expected_version=1, expected_status=RunStatus.RUNNING, status=RunStatus.COMPLETED
    )
    second = await store.create_run(thread_id=t.id, message="otra", created_by="analyst")
    assert second.status == RunStatus.RUNNING and second.version == 1 and second.segments == 0


async def test_runs_of_different_threads_do_not_block_each_other(store):
    t1 = await store.create_thread(title="a", owner="analyst")
    t2 = await store.create_thread(title="b", owner="analyst")
    await store.create_run(thread_id=t1.id, message="x", created_by="analyst")
    await store.create_run(thread_id=t2.id, message="y", created_by="analyst")


async def test_compare_and_set_rejects_stale_version_and_interrupt(store):
    run = await _waiting_run(store)
    assert run.version == 2 and run.current_interrupt_id == "i1"
    with pytest.raises(ConflictError):
        await store.transition(
            run.id,
            expected_version=1,
            expected_status=RunStatus.WAITING_FOR_APPROVAL,
            status=RunStatus.RUNNING,
        )
    with pytest.raises(ConflictError):
        await store.transition(
            run.id,
            expected_version=2,
            expected_status=RunStatus.WAITING_FOR_APPROVAL,
            expected_interrupt_id="otro",
            status=RunStatus.RUNNING,
        )
    with pytest.raises(ConflictError):
        await store.transition(
            run.id,
            expected_version=2,
            expected_status=RunStatus.WAITING_FOR_INPUT,
            status=RunStatus.RUNNING,
        )
    moved = await store.transition(
        run.id,
        expected_version=2,
        expected_status=RunStatus.WAITING_FOR_APPROVAL,
        expected_interrupt_id="i1",
        status=RunStatus.RUNNING,
        current_interrupt_id=None,
    )
    assert moved.version == 3 and moved.current_interrupt_id is None
    assert moved.status == RunStatus.RUNNING and moved.proposal_id == "p1"


async def test_concurrent_claims_of_the_same_interrupt_have_one_winner(store):
    run = await _waiting_run(store)

    async def claim():
        return await store.transition(
            run.id,
            expected_version=2,
            expected_status=RunStatus.WAITING_FOR_APPROVAL,
            expected_interrupt_id="i1",
            status=RunStatus.RUNNING,
            current_interrupt_id=None,
        )

    results = await asyncio.gather(claim(), claim(), return_exceptions=True)
    assert sum(isinstance(r, ConflictError) for r in results) == 1
    assert sum(not isinstance(r, Exception) for r in results) == 1


async def test_terminal_runs_get_finished_at_and_are_never_overwritten(store):
    t = await store.create_thread(title="x", owner="analyst")
    run = await store.create_run(thread_id=t.id, message="m", created_by="analyst")
    assert run.finished_at is None
    done = await store.transition(
        run.id,
        expected_version=1,
        expected_status=RunStatus.RUNNING,
        status=RunStatus.COMPLETED,
        outcome={"answer": "ok"},
        segments=1,
    )
    assert done.finished_at is not None and done.finished_at.tzinfo is not None
    assert done.outcome == {"answer": "ok"} and done.segments == 1
    with pytest.raises(ConflictError):
        await store.transition(
            run.id,
            expected_version=2,
            expected_status=RunStatus.COMPLETED,
            status=RunStatus.FAILED,
        )
    assert (await store.get_run(run.id)).status == RunStatus.COMPLETED


async def test_transition_rejects_unknown_fields(store):
    t = await store.create_thread(title="x", owner="analyst")
    run = await store.create_run(thread_id=t.id, message="m", created_by="analyst")
    with pytest.raises(ValueError):
        await store.transition(
            run.id, expected_version=1, expected_status=RunStatus.RUNNING, version=99
        )


async def test_threads_are_listed_by_owner_with_pagination(store):
    mine = [await store.create_thread(title=f"t{i}", owner="analyst") for i in range(3)]
    await store.create_thread(title="ajeno", owner="otro")
    listed = await store.list_threads(owner="analyst", limit=2, offset=0)
    rest = await store.list_threads(owner="analyst", limit=2, offset=2)
    assert len(listed) == 2 and len(rest) == 1
    assert {t.id for t in [*listed, *rest]} == {t.id for t in mine}
    assert await store.get_thread("missing") is None
    assert (await store.get_thread(mine[0].id)).owner == "analyst"


async def test_runs_are_listed_by_thread_and_status(store):
    t = await store.create_thread(title="x", owner="analyst")
    r1 = await store.create_run(thread_id=t.id, message="1", created_by="analyst")
    await store.transition(
        r1.id, expected_version=1, expected_status=RunStatus.RUNNING, status=RunStatus.FAILED
    )
    r2 = await store.create_run(thread_id=t.id, message="2", created_by="analyst")
    assert {r.id for r in await store.list_runs(thread_id=t.id, limit=10, offset=0)} == {
        r1.id,
        r2.id,
    }
    assert [r.id for r in await store.list_runs_by_status([RunStatus.RUNNING])] == [r2.id]
    assert (await store.active_run(t.id)).id == r2.id


async def test_audit_events_are_ordered_per_run(store):
    t = await store.create_thread(title="x", owner="analyst")
    run = await store.create_run(thread_id=t.id, message="m", created_by="analyst")
    await store.add_audit(
        thread_id=t.id, run_id=run.id, type="run_created", actor="analyst", data={}
    )
    await store.add_audit(
        thread_id=t.id,
        run_id=run.id,
        type="run_transition",
        actor="system",
        data={"from": "running", "to": "completed"},
    )
    events = await store.list_audit(run.id)
    assert [e["type"] for e in events] == ["run_created", "run_transition"]
    assert events[1]["data"] == {"from": "running", "to": "completed"}
    assert await store.list_audit("other") == []


async def test_runs_by_status_support_pagination_oldest_first(store):
    first = await _waiting_run(store, "i1")
    second = await _waiting_run(store, "i2")
    third = await _waiting_run(store, "i3")
    waiting = [RunStatus.WAITING_FOR_APPROVAL]
    assert [r.id for r in await store.list_runs_by_status(waiting)] == [
        first.id,
        second.id,
        third.id,
    ]
    page = await store.list_runs_by_status(waiting, limit=1, offset=1)
    assert [r.id for r in page] == [second.id]
