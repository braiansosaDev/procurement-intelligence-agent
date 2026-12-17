from pathlib import Path

import pytest

from app.composition import create_agent_app
from app.config import Settings
from app.domain.runs import RunStatus
from app.infrastructure.checkpoints import open_checkpointer
from app.infrastructure.db.conversation_store import SqlConversationStore
from app.infrastructure.db.session import create_engine, create_schema, create_session_factory
from app.infrastructure.seed import seed_database
from tests.support.agent import propose_482, reconcile_482, resume
from tests.support.scripted_model import ScriptedChatModel


@pytest.fixture
async def settings(tmp_path):
    config = Settings(
        _env_file=None,
        business_db_path=tmp_path / "business.db",
        checkpoints_db_path=tmp_path / "checkpoints.db",
        data_dir=Path("data"),
    )
    engine = create_engine(config.business_db_path)
    await create_schema(engine)
    await seed_database(create_session_factory(engine), Path("data/fixtures"))
    await engine.dispose()
    return config


def propose_model() -> ScriptedChatModel:
    return ScriptedChatModel(script=[reconcile_482(), propose_482()])


async def start_proposal(app):
    thread = await app.conversations.create_thread(actor="analyst", title="FC-00482")
    run = await app.conversations.start_run(
        actor="analyst", thread_id=thread.id, message="Prepará una incidencia"
    )
    assert run.status == RunStatus.WAITING_FOR_APPROVAL
    return thread, run


async def test_approval_after_restart_creates_the_incident(settings):
    async with open_checkpointer(settings.checkpoints_db_path) as saver:
        app = await create_agent_app(settings, model=propose_model(), checkpointer=saver)
        _, run = await start_proposal(app)
        await app.aclose()
    async with open_checkpointer(settings.checkpoints_db_path) as saver:  # "restart"
        app = await create_agent_app(
            settings, model=ScriptedChatModel(script=[]), checkpointer=saver
        )
        assert await app.conversations.recover() == []  # the waiting run needs no recovery
        done = await app.conversations.resume_run(
            actor="supervisor",
            run_id=run.id,
            request={
                "type": "approve",
                "interrupt_id": run.current_interrupt_id,
                "proposal_id": run.proposal_id,
            },
        )
        incident = await app.incidents.get(done.outcome["incident_id"])
        await app.aclose()
    assert done.id == run.id and done.status == RunStatus.COMPLETED
    assert incident.invoice_number == "FC-00482" and incident.run_id == run.id
    assert incident.approved_by == "supervisor" and incident.requested_by == "analyst"


async def test_recover_marks_orphan_running_run_failed(settings):
    async with open_checkpointer(settings.checkpoints_db_path) as saver:
        app = await create_agent_app(
            settings, model=ScriptedChatModel(script=[]), checkpointer=saver
        )
        store = SqlConversationStore(create_session_factory(app.engine))
        thread = await store.create_thread(title="x", owner="analyst")
        run = await store.create_run(thread_id=thread.id, message="m", created_by="analyst")
        assert await app.conversations.recover() == [run.id]
        recovered = await store.get_run(run.id)
        audit = await store.list_audit(run.id)
        await app.aclose()
    assert recovered.status == RunStatus.FAILED
    assert recovered.error["code"] == "needs_manual_recovery"
    assert audit[-1]["type"] == "run_transition" and audit[-1]["actor"] == "system"
    assert audit[-1]["data"] == {"from": "running", "to": "failed"}


async def test_recover_restores_waiting_state(settings):
    async with open_checkpointer(settings.checkpoints_db_path) as saver:
        app = await create_agent_app(settings, model=propose_model(), checkpointer=saver)
        _, run = await start_proposal(app)
        store = SqlConversationStore(create_session_factory(app.engine))
        # The service crashed right after claiming the interrupt, before the graph resumed.
        await store.transition(
            run.id,
            expected_version=run.version,
            expected_status=run.status,
            status=RunStatus.RUNNING,
            current_interrupt_id=None,
            interrupt=None,
        )
        assert await app.conversations.recover() == [run.id]
        restored = await store.get_run(run.id)
        await app.aclose()
    assert restored.status == RunStatus.WAITING_FOR_APPROVAL
    assert restored.current_interrupt_id == run.current_interrupt_id
    assert restored.proposal_id == run.proposal_id and restored.interrupt["type"] == "approval"


async def test_recover_completes_a_run_whose_graph_already_finished(settings):
    async with open_checkpointer(settings.checkpoints_db_path) as saver:
        app = await create_agent_app(settings, model=propose_model(), checkpointer=saver)
        thread, run = await start_proposal(app)
        store = SqlConversationStore(create_session_factory(app.engine))
        await store.transition(
            run.id,
            expected_version=run.version,
            expected_status=run.status,
            status=RunStatus.RUNNING,
            current_interrupt_id=None,
            interrupt=None,
        )
        # The graph finished (incident written) but the service died before saving the result.
        await resume(
            app.graph,
            {"type": "approve", "actor": "supervisor", "proposal_id": run.proposal_id},
            thread_id=thread.id,
        )
        assert await app.conversations.recover() == [run.id]
        done = await store.get_run(run.id)
        await app.aclose()
    assert done.status == RunStatus.COMPLETED and done.outcome["incident_id"]
    assert done.reconciliation["status"] == "discrepant"


async def test_recover_ignores_runs_that_are_not_running(settings):
    async with open_checkpointer(settings.checkpoints_db_path) as saver:
        app = await create_agent_app(settings, model=propose_model(), checkpointer=saver)
        await start_proposal(app)
        assert await app.conversations.recover() == []
        await app.aclose()
