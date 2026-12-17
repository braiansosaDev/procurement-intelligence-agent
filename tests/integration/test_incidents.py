import asyncio

import pytest
from sqlalchemy import func, select

from app.application.errors import ConflictError, NotFoundError
from app.application.incidents import IncidentService
from app.infrastructure.db.incident_store import SqlIncidentStore
from app.infrastructure.db.models import AuditEventRow, IncidentRow

ACTION = {
    "type": "create_incident",
    "invoice_number": "FC-00482",
    "category": "reconciliation_discrepancy",
    "reason": "Diferencia de precio y cantidad sin recibir.",
}
PROPOSAL = {"proposal_id": "p1", "action": ACTION, "fingerprint": "f" * 64}


@pytest.fixture
def incidents(session_factory):
    return IncidentService(SqlIncidentStore(session_factory))


def _create(incidents, proposal=PROPOSAL, run_id="r"):
    return incidents.create_from_proposal(
        proposal=proposal,
        thread_id="t",
        run_id=run_id,
        requested_by="analyst",
        approved_by="supervisor",
    )


async def _count(session_factory, model):
    async with session_factory() as session:
        return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_replay_returns_same_incident(incidents):
    first = await _create(incidents)
    again = await _create(incidents)
    assert first.created and not again.created and not again.already_open
    assert again.incident.id == first.incident.id
    assert first.incident.status.value == "open" and first.incident.approved_by == "supervisor"
    assert (await incidents.get(first.incident.id)).idempotency_key == "f" * 64


async def test_same_key_different_content_conflicts(incidents):
    await _create(incidents)
    changed = {**PROPOSAL, "action": {**ACTION, "reason": "Otro motivo."}}
    with pytest.raises(ConflictError) as exc:
        await _create(incidents, changed)
    assert exc.value.code == "idempotency_conflict"


async def test_one_open_incident_per_invoice_and_category(incidents, session_factory):
    first = await _create(incidents)
    second_proposal = {**PROPOSAL, "proposal_id": "p2", "fingerprint": "a" * 64}
    second = await _create(incidents, second_proposal, run_id="r2")
    assert second.already_open and not second.created
    assert second.incident.id == first.incident.id
    assert await _count(session_factory, IncidentRow) == 1


async def test_same_invoice_other_category_is_a_new_incident(incidents, session_factory):
    await _create(incidents)
    other = {
        "proposal_id": "p3",
        "fingerprint": "b" * 64,
        "action": {**ACTION, "category": "supplier_blocked"},
    }
    assert (await _create(incidents, other)).created
    assert await _count(session_factory, IncidentRow) == 2


async def test_incident_and_audit_are_written_together(incidents, session_factory):
    result = await _create(incidents, run_id="run-9")
    async with session_factory() as session:
        (audit,) = (await session.scalars(select(AuditEventRow))).all()
    assert await _count(session_factory, IncidentRow) == 1
    assert audit.type == "incident_created" and audit.run_id == "run-9"
    assert audit.data["incident_id"] == result.incident.id and audit.actor == "supervisor"
    await _create(incidents, run_id="run-9")  # replay writes no second audit event
    assert await _count(session_factory, AuditEventRow) == 1


async def test_audit_failure_rolls_back_the_incident(incidents, session_factory, monkeypatch):
    original = AuditEventRow.__init__

    def broken(self, **kwargs):
        original(self, **kwargs)
        self.data = object()  # not JSON serializable: the flush fails

    with monkeypatch.context() as patch:
        patch.setattr(AuditEventRow, "__init__", broken)
        with pytest.raises(Exception, match=r"JSON|serializ"):
            await _create(incidents)
    assert await _count(session_factory, IncidentRow) == 0


async def test_concurrent_writes_create_a_single_incident(incidents, session_factory):
    proposals = [{**PROPOSAL, "proposal_id": f"p{i}", "fingerprint": str(i) * 64} for i in range(3)]
    results = await asyncio.gather(*(_create(incidents, p) for p in proposals))
    assert sum(r.created for r in results) == 1
    assert await _count(session_factory, IncidentRow) == 1


async def test_unknown_incident_is_not_found(incidents):
    with pytest.raises(NotFoundError) as exc:
        await incidents.get("missing")
    assert exc.value.code == "incident_not_found"
