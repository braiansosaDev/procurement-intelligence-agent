"""Idempotent incident persistence: incident and audit event share one transaction (D39, D42)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.errors import ConflictError
from app.domain.incidents import Incident, IncidentCategory, IncidentStatus
from app.infrastructure.db.models import AuditEventRow, IncidentRow


@dataclass(frozen=True, slots=True)
class IncidentWrite:
    invoice_number: str
    category: IncidentCategory
    reason: str
    idempotency_key: str
    proposal_id: str
    thread_id: str
    run_id: str
    requested_by: str
    approved_by: str


@dataclass(frozen=True, slots=True)
class IncidentResult:
    incident: Incident
    created: bool
    already_open: bool


def _incident(row: IncidentRow) -> Incident:
    return Incident(
        id=row.id,
        invoice_number=row.invoice_number,
        category=IncidentCategory(row.category),
        reason=row.reason,
        status=IncidentStatus(row.status),
        idempotency_key=row.idempotency_key,
        proposal_id=row.proposal_id,
        thread_id=row.thread_id,
        run_id=row.run_id,
        requested_by=row.requested_by,
        approved_by=row.approved_by,
        created_at=row.created_at,
    )


def _idempotency_conflict(write: IncidentWrite) -> ConflictError:
    return ConflictError(
        "idempotency_conflict",
        "La clave de idempotencia ya se usó con un contenido distinto.",
        {"idempotency_key": write.idempotency_key},
    )


class SqlIncidentStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, incident_id: str) -> Incident | None:
        async with self._session_factory() as session:
            row = await session.get(IncidentRow, incident_id)
            return _incident(row) if row else None

    async def create_or_get(self, write: IncidentWrite) -> IncidentResult:
        try:
            return await self._attempt(write)
        except IntegrityError:
            # A concurrent writer won the unique index: re-read and apply the same rules.
            return await self._attempt(write)

    async def _attempt(self, write: IncidentWrite) -> IncidentResult:
        async with self._session_factory() as session, session.begin():
            same_key = (
                await session.scalars(
                    select(IncidentRow).where(IncidentRow.idempotency_key == write.idempotency_key)
                )
            ).first()
            if same_key is not None:
                same_content = (
                    same_key.invoice_number == write.invoice_number
                    and same_key.category == write.category.value
                    and same_key.reason == write.reason
                )
                if not same_content:
                    raise _idempotency_conflict(write)
                return IncidentResult(_incident(same_key), created=False, already_open=False)
            open_row = (
                await session.scalars(
                    select(IncidentRow).where(
                        IncidentRow.invoice_number == write.invoice_number,
                        IncidentRow.category == write.category.value,
                        IncidentRow.status == IncidentStatus.OPEN.value,
                    )
                )
            ).first()
            if open_row is not None:
                return IncidentResult(_incident(open_row), created=False, already_open=True)
            now = datetime.now(UTC)
            row = IncidentRow(
                id=str(uuid4()),
                invoice_number=write.invoice_number,
                category=write.category.value,
                reason=write.reason,
                status=IncidentStatus.OPEN.value,
                idempotency_key=write.idempotency_key,
                proposal_id=write.proposal_id,
                thread_id=write.thread_id,
                run_id=write.run_id,
                requested_by=write.requested_by,
                approved_by=write.approved_by,
                created_at=now,
            )
            session.add(row)
            session.add(
                AuditEventRow(
                    thread_id=write.thread_id,
                    run_id=write.run_id,
                    type="incident_created",
                    actor=write.approved_by,
                    data={
                        "incident_id": row.id,
                        "invoice_number": write.invoice_number,
                        "category": write.category.value,
                        "proposal_id": write.proposal_id,
                        "idempotency_key": write.idempotency_key,
                    },
                    created_at=now,
                )
            )
            await session.flush()
            return IncidentResult(_incident(row), created=True, already_open=False)
