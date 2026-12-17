"""Threads and runs: lifecycle, resume validation, compare-and-set and audit (D35, D36)."""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent.runner import Observability, SegmentResult, SegmentStatus, run_segment
from app.application.errors import ConflictError, ForbiddenError, NotFoundError
from app.application.incidents import IncidentService
from app.domain.incidents import Incident
from app.domain.runs import RESUME_ALLOWED, RESUME_ROLES, RunStatus
from app.infrastructure.db.conversation_store import RunRecord, SqlConversationStore, ThreadRecord

_APPROVAL_DECISIONS = frozenset({"approve", "reject", "revise"})

RECOVERY_ERROR = {
    "code": "needs_manual_recovery",
    "message": "El run se interrumpió por un reinicio y requiere revisión manual.",
}


class ConversationService:
    def __init__(
        self,
        store: SqlConversationStore,
        graph: CompiledStateGraph,
        observability: Observability,
        recursion_limit: int,
        incidents: IncidentService | None = None,
    ) -> None:
        self._incidents = incidents
        self._store = store
        self._graph = graph
        self._observability = observability
        self._recursion_limit = recursion_limit

    # ---- threads -----------------------------------------------------------------------

    async def create_thread(self, *, actor: str, title: str) -> ThreadRecord:
        if actor != "analyst":
            raise ForbiddenError("forbidden", "Sólo un analista puede crear threads.")
        return await self._store.create_thread(title=title, owner=actor)

    async def list_threads(
        self, *, actor: str, limit: int, offset: int
    ) -> list[tuple[ThreadRecord, RunRecord | None]]:
        threads = await self._store.list_threads(owner=actor, limit=limit, offset=offset)
        active = await self._store.active_runs(thread.id for thread in threads)
        return [(thread, active.get(thread.id)) for thread in threads]

    async def get_thread(
        self, *, actor: str, thread_id: str
    ) -> tuple[ThreadRecord, RunRecord | None]:
        thread = await self._visible_thread(actor, thread_id)
        return thread, await self._store.active_run(thread.id)

    async def list_messages(self, *, actor: str, thread_id: str) -> list[dict[str, str]]:
        """Public history: user messages and final assistant answers only."""
        await self._visible_thread(actor, thread_id)
        snapshot = await self._graph.aget_state({"configurable": {"thread_id": thread_id}})
        messages: list[dict[str, str]] = []
        for message in (snapshot.values or {}).get("messages", []):
            if isinstance(message, HumanMessage):
                messages.append({"role": "user", "content": str(message.content)})
            elif isinstance(message, AIMessage) and not message.tool_calls and message.content:
                messages.append({"role": "assistant", "content": str(message.content)})
        return messages

    async def list_runs(
        self, *, actor: str, thread_id: str, limit: int, offset: int
    ) -> list[RunRecord]:
        await self._visible_thread(actor, thread_id)
        return await self._store.list_runs(thread_id=thread_id, limit=limit, offset=offset)

    async def get_run(self, *, actor: str, run_id: str) -> RunRecord:
        run = await self._store.get_run(run_id)
        if run is not None and actor != "supervisor":
            thread = await self._store.get_thread(run.thread_id)
            if thread is None or thread.owner != actor:
                run = None
        if run is None:
            raise NotFoundError("run_not_found", "El run no existe.")
        return run

    async def list_pending_approvals(
        self, *, actor: str, limit: int, offset: int
    ) -> list[RunRecord]:
        """Supervisor inbox: runs waiting for approval across all threads, oldest first."""
        if actor != "supervisor":
            raise ForbiddenError("forbidden", "Sólo un supervisor puede ver las aprobaciones.")
        return await self._store.list_runs_by_status(
            [RunStatus.WAITING_FOR_APPROVAL], limit=limit, offset=offset
        )

    async def get_incident(self, *, actor: str, incident_id: str) -> Incident:
        """Supervisors read any incident; analysts only those of their own threads."""
        assert self._incidents is not None
        incident = await self._incidents.get(incident_id)
        if actor != "supervisor":
            thread = await self._store.get_thread(incident.thread_id)
            if thread is None or thread.owner != actor:
                raise NotFoundError("incident_not_found", "La incidencia no existe.")
        return incident

    async def _visible_thread(self, actor: str, thread_id: str) -> ThreadRecord:
        thread = await self._store.get_thread(thread_id)
        if thread is None or thread.owner != actor:
            raise NotFoundError("thread_not_found", "El thread no existe.")
        return thread

    # ---- runs --------------------------------------------------------------------------

    async def start_run(self, *, actor: str, thread_id: str, message: str) -> RunRecord:
        if actor != "analyst":
            raise ForbiddenError("forbidden", "Sólo un analista puede iniciar runs.")
        thread = await self._visible_thread(actor, thread_id)
        run = await self._store.create_run(thread_id=thread.id, message=message, created_by=actor)
        await self._audit(run, "run_created", actor, {"message_length": len(message)})
        graph_input = {"messages": [HumanMessage(message)], "run_id": run.id}
        return await self._execute(run, graph_input, actor=actor, trace_name="run.start")

    async def resume_run(self, *, actor: str, run_id: str, request: dict[str, Any]) -> RunRecord:
        run = await self.get_run(actor=actor, run_id=run_id)
        resume_type = request["type"]
        if RESUME_ROLES[resume_type] != actor:
            raise ForbiddenError(
                "forbidden", f"El rol '{actor}' no puede ejecutar la acción '{resume_type}'."
            )
        allowed = RESUME_ALLOWED.get(run.status, frozenset())
        if resume_type not in allowed:
            raise ConflictError(
                "invalid_resume_type",
                f"El run está en '{run.status.value}' y no admite '{resume_type}'.",
                {"status": run.status.value, "allowed": sorted(allowed)},
            )
        if request["interrupt_id"] != run.current_interrupt_id:
            raise ConflictError(
                "interrupt_mismatch",
                "El interrupt ya fue respondido o no corresponde a este run.",
                {"current_interrupt_id": run.current_interrupt_id},
            )
        if resume_type in _APPROVAL_DECISIONS and request.get("proposal_id") != run.proposal_id:
            raise ConflictError(
                "proposal_mismatch",
                "La propuesta venció o no corresponde a este run.",
                {"current_proposal_id": run.proposal_id},
            )
        # D35: claim the interrupt before touching the graph; only one concurrent resume wins.
        claimed = await self._store.transition(
            run.id,
            expected_version=run.version,
            expected_status=run.status,
            expected_interrupt_id=run.current_interrupt_id,
            status=RunStatus.RUNNING,
            current_interrupt_id=None,
            interrupt=None,
        )
        await self._audit_transition(claimed, run.status, RunStatus.RUNNING, actor)
        if resume_type in _APPROVAL_DECISIONS:
            await self._audit(
                claimed,
                "approval_decision",
                actor,
                {"decision": resume_type, "proposal_id": request.get("proposal_id")},
            )
        decision = {key: value for key, value in request.items() if key != "interrupt_id"}
        command = Command(resume={**decision, "actor": actor})
        return await self._execute(claimed, command, actor=actor, trace_name="run.resume")

    # ---- recovery ----------------------------------------------------------------------

    async def recover(self) -> list[str]:
        """Reconcile runs left in ``running`` by a restart against their checkpoints (section 7).

        The two SQLite files share no transaction. The checkpoint is the source of truth for
        where the graph stopped; nothing is re-executed here, so no write can be repeated.
        """
        recovered: list[str] = []
        for run in await self._store.list_runs_by_status([RunStatus.RUNNING]):
            snapshot = await self._graph.aget_state({"configurable": {"thread_id": run.thread_id}})
            values = snapshot.values or {}
            mine = values.get("run_id") == run.id
            changes: dict[str, Any]
            if mine and snapshot.interrupts:
                interrupt = {"id": snapshot.interrupts[0].id, **snapshot.interrupts[0].value}
                changes = _changes_for(_recovered("interrupted", interrupt=interrupt))
            elif mine and not snapshot.next and values.get("outcome"):
                changes = _changes_for(
                    _recovered(
                        "completed",
                        outcome=values["outcome"],
                        reconciliation=values.get("reconciliation"),
                    )
                )
            else:
                changes = {"status": RunStatus.FAILED, "error": dict(RECOVERY_ERROR)}
            updated = await self._store.transition(
                run.id, expected_version=run.version, expected_status=RunStatus.RUNNING, **changes
            )
            await self._audit_transition(updated, RunStatus.RUNNING, updated.status, "system")
            recovered.append(run.id)
        return recovered

    # ---- segment execution -------------------------------------------------------------

    async def _execute(
        self, run: RunRecord, graph_input: dict[str, Any] | Command, *, actor: str, trace_name: Any
    ) -> RunRecord:
        segment = run.segments + 1
        await self._audit(run, "segment_started", actor, {"segment": segment, "name": trace_name})
        result = await run_segment(
            self._graph,
            graph_input=graph_input,
            thread_id=run.thread_id,
            run_id=run.id,
            actor=actor,
            segment=segment,
            trace_name=trace_name,
            observability=self._observability,
            recursion_limit=self._recursion_limit,
        )
        await self._audit(
            run,
            "segment_finished",
            actor,
            {
                "segment": segment,
                "trace_id": result.trace_id,
                "duration_ms": result.duration_ms,
                "status": result.status,
            },
        )
        return await self._apply(run, result, segment, actor)

    async def _apply(
        self, run: RunRecord, result: SegmentResult, segment: int, actor: str
    ) -> RunRecord:
        changes = _changes_for(result)
        updated = await self._store.transition(
            run.id,
            expected_version=run.version,
            expected_status=RunStatus.RUNNING,
            segments=segment,
            **changes,
        )
        await self._audit_transition(updated, RunStatus.RUNNING, updated.status, actor)
        return updated

    async def _audit(self, run: RunRecord, type: str, actor: str, data: dict[str, Any]) -> None:
        await self._store.add_audit(
            thread_id=run.thread_id, run_id=run.id, type=type, actor=actor, data=data
        )

    async def _audit_transition(
        self, run: RunRecord, source: RunStatus, target: RunStatus, actor: str
    ) -> None:
        data = {"from": source.value, "to": target.value}
        await self._audit(run, "run_transition", actor, data)


def _changes_for(result: SegmentResult) -> dict[str, Any]:
    """Run columns that reflect the segment result."""
    if result.status == "interrupted":
        interrupt = result.interrupt or {}
        waiting = (
            RunStatus.WAITING_FOR_INPUT
            if interrupt.get("type") == "clarification"
            else RunStatus.WAITING_FOR_APPROVAL
        )
        return {
            "status": waiting,
            "current_interrupt_id": interrupt.get("id"),
            "interrupt": interrupt,
            "proposal_id": interrupt.get("proposal_id"),
        }
    if result.status == "failed":
        return {"status": RunStatus.FAILED, "error": result.error}
    outcome = result.outcome or {}
    if outcome.get("outcome_type") == "cancelled":
        return {
            "status": RunStatus.CANCELLED,
            "cancel_reason": outcome.get("cancel_reason"),
            "outcome": outcome,
            "reconciliation": result.reconciliation,
        }
    return {
        "status": RunStatus.COMPLETED,
        "outcome": outcome,
        "reconciliation": result.reconciliation,
    }


def _recovered(
    status: SegmentStatus,
    *,
    interrupt: dict[str, Any] | None = None,
    outcome: dict[str, Any] | None = None,
    reconciliation: dict[str, Any] | None = None,
) -> SegmentResult:
    return SegmentResult(
        status=status,
        outcome=outcome,
        reconciliation=reconciliation,
        interrupt=interrupt,
        error=None,
        trace_id=None,
        duration_ms=0,
    )
