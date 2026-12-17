"""Threads, runs and audit events in the business database (D12, D42)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.errors import ConflictError
from app.domain.runs import ACTIVE_STATUSES, TERMINAL_STATUSES, RunStatus
from app.infrastructure.db.models import AuditEventRow, RunRow, ThreadRow

_MUTABLE_RUN_FIELDS = frozenset(
    {
        "status",
        "message",
        "current_interrupt_id",
        "interrupt",
        "proposal_id",
        "outcome",
        "reconciliation",
        "error",
        "cancel_reason",
        "segments",
    }
)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ThreadRecord:
    id: str
    title: str
    owner: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: str
    thread_id: str
    status: RunStatus
    version: int
    message: str
    created_by: str
    current_interrupt_id: str | None
    interrupt: dict[str, Any] | None
    proposal_id: str | None
    outcome: dict[str, Any] | None
    reconciliation: dict[str, Any] | None
    error: dict[str, Any] | None
    cancel_reason: str | None
    segments: int
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


def _thread_record(row: ThreadRow) -> ThreadRecord:
    return ThreadRecord(row.id, row.title, row.owner, row.created_at, row.updated_at)


def _run_record(row: RunRow) -> RunRecord:
    return RunRecord(
        id=row.id,
        thread_id=row.thread_id,
        status=RunStatus(row.status),
        version=row.version,
        message=row.message,
        created_by=row.created_by,
        current_interrupt_id=row.current_interrupt_id,
        interrupt=row.interrupt,
        proposal_id=row.proposal_id,
        outcome=row.outcome,
        reconciliation=row.reconciliation,
        error=row.error,
        cancel_reason=row.cancel_reason,
        segments=row.segments,
        created_at=row.created_at,
        updated_at=row.updated_at,
        finished_at=row.finished_at,
    )


class SqlConversationStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create_thread(self, *, title: str, owner: str) -> ThreadRecord:
        now = _now()
        row = ThreadRow(id=str(uuid4()), title=title, owner=owner, created_at=now, updated_at=now)
        async with self._session_factory() as session, session.begin():
            session.add(row)
        return _thread_record(row)

    async def get_thread(self, thread_id: str) -> ThreadRecord | None:
        async with self._session_factory() as session:
            row = await session.get(ThreadRow, thread_id)
            return _thread_record(row) if row else None

    async def list_threads(self, *, owner: str, limit: int, offset: int) -> list[ThreadRecord]:
        query = (
            select(ThreadRow)
            .where(ThreadRow.owner == owner)
            .order_by(ThreadRow.created_at.desc(), ThreadRow.id)
            .limit(limit)
            .offset(offset)
        )
        async with self._session_factory() as session:
            return [_thread_record(row) for row in (await session.scalars(query))]

    async def active_run(self, thread_id: str) -> RunRecord | None:
        query = select(RunRow).where(
            RunRow.thread_id == thread_id,
            RunRow.status.in_([status.value for status in ACTIVE_STATUSES]),
        )
        async with self._session_factory() as session:
            row = (await session.scalars(query)).first()
            return _run_record(row) if row else None

    async def active_runs(self, thread_ids: Iterable[str]) -> dict[str, RunRecord]:
        """Active run per thread, in one query (at most one exists per thread)."""
        query = select(RunRow).where(
            RunRow.thread_id.in_(list(thread_ids)),
            RunRow.status.in_([status.value for status in ACTIVE_STATUSES]),
        )
        async with self._session_factory() as session:
            return {row.thread_id: _run_record(row) for row in (await session.scalars(query))}

    async def create_run(self, *, thread_id: str, message: str, created_by: str) -> RunRecord:
        now = _now()
        row = RunRow(
            id=str(uuid4()),
            thread_id=thread_id,
            status=RunStatus.RUNNING.value,
            version=1,
            message=message,
            created_by=created_by,
            segments=0,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._session_factory() as session, session.begin():
                session.add(row)
                await session.execute(
                    update(ThreadRow).where(ThreadRow.id == thread_id).values(updated_at=now)
                )
        except IntegrityError as error:
            active = await self.active_run(thread_id)
            if active is None:
                raise
            raise ConflictError(
                "run_active",
                "El thread ya tiene un run activo. Reanudalo o cancelalo antes de iniciar otro.",
                {"active_run_id": active.id, "status": active.status.value},
            ) from error
        return _run_record(row)

    async def get_run(self, run_id: str) -> RunRecord | None:
        async with self._session_factory() as session:
            row = await session.get(RunRow, run_id)
            return _run_record(row) if row else None

    async def list_runs(self, *, thread_id: str, limit: int, offset: int) -> list[RunRecord]:
        query = (
            select(RunRow)
            .where(RunRow.thread_id == thread_id)
            .order_by(RunRow.created_at.desc(), RunRow.id)
            .limit(limit)
            .offset(offset)
        )
        async with self._session_factory() as session:
            return [_run_record(row) for row in (await session.scalars(query))]

    async def list_runs_by_status(
        self, statuses: Iterable[RunStatus], *, limit: int | None = None, offset: int = 0
    ) -> list[RunRecord]:
        """Runs in the given statuses, oldest first; unbounded unless ``limit`` is given."""
        query = (
            select(RunRow)
            .where(RunRow.status.in_([status.value for status in statuses]))
            .order_by(RunRow.created_at, RunRow.id)
        )
        if limit is not None:
            query = query.limit(limit).offset(offset)
        async with self._session_factory() as session:
            return [_run_record(row) for row in (await session.scalars(query))]

    async def transition(
        self,
        run_id: str,
        *,
        expected_version: int,
        expected_status: RunStatus,
        expected_interrupt_id: str | None = None,
        **changes: Any,
    ) -> RunRecord:
        """Compare-and-set in a single UPDATE; 0 rows touched means someone else moved first."""
        unknown = set(changes) - _MUTABLE_RUN_FIELDS
        if unknown:
            raise ValueError(f"Campos de run no modificables: {sorted(unknown)}")
        new_status = RunStatus(changes["status"]) if "status" in changes else expected_status
        now = _now()
        values: dict[str, Any] = {
            **changes,
            "version": RunRow.version + 1,
            "updated_at": now,
        }
        if "status" in changes:
            values["status"] = new_status.value
        if new_status in TERMINAL_STATUSES:
            values["finished_at"] = now
        conditions = [
            RunRow.id == run_id,
            RunRow.version == expected_version,
            RunRow.status == expected_status.value,
        ]
        if expected_interrupt_id is not None:
            conditions.append(RunRow.current_interrupt_id == expected_interrupt_id)
        stale = expected_status in TERMINAL_STATUSES  # terminal states are never overwritten
        async with self._session_factory() as session, session.begin():
            result = (
                None
                if stale
                else await session.execute(
                    update(RunRow).where(*conditions).values(**values).returning(RunRow)
                )
            )
            row = result.scalar_one_or_none() if result is not None else None
            if row is None:
                raise ConflictError(
                    "run_state_changed",
                    "El run cambió de estado mientras se procesaba la solicitud.",
                    {"run_id": run_id},
                )
            await session.execute(
                update(ThreadRow).where(ThreadRow.id == row.thread_id).values(updated_at=now)
            )
            return _run_record(row)

    async def add_audit(
        self, *, thread_id: str, run_id: str, type: str, actor: str, data: dict[str, Any]
    ) -> None:
        async with self._session_factory() as session, session.begin():
            session.add(
                AuditEventRow(
                    thread_id=thread_id,
                    run_id=run_id,
                    type=type,
                    actor=actor,
                    data=data,
                    created_at=_now(),
                )
            )

    async def list_audit(self, run_id: str) -> list[dict[str, Any]]:
        query = (
            select(AuditEventRow).where(AuditEventRow.run_id == run_id).order_by(AuditEventRow.id)
        )
        async with self._session_factory() as session:
            return [
                {
                    "id": row.id,
                    "thread_id": row.thread_id,
                    "run_id": row.run_id,
                    "type": row.type,
                    "actor": row.actor,
                    "data": row.data,
                    "created_at": row.created_at,
                }
                for row in (await session.scalars(query))
            ]
