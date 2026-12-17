"""Request and response schemas of the REST API (docs/api.md)."""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.incidents import Incident
from app.domain.runs import RunStatus
from app.infrastructure.db.conversation_store import RunRecord, ThreadRecord


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateThreadRequest(_Strict):
    title: str = Field(min_length=1, max_length=200)


class CreateRunRequest(_Strict):
    message: str = Field(min_length=1, max_length=4000)


class AnswerResume(_Strict):
    type: Literal["answer"]
    interrupt_id: str = Field(min_length=1)
    answer: str = Field(min_length=1, max_length=4000)


class ApproveResume(_Strict):
    type: Literal["approve"]
    interrupt_id: str = Field(min_length=1)
    proposal_id: str = Field(min_length=1)


class RejectResume(_Strict):
    type: Literal["reject"]
    interrupt_id: str = Field(min_length=1)
    proposal_id: str = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=1000)


class ReviseResume(_Strict):
    type: Literal["revise"]
    interrupt_id: str = Field(min_length=1)
    proposal_id: str = Field(min_length=1)
    feedback: str = Field(min_length=1, max_length=4000)


class CancelResume(_Strict):
    type: Literal["cancel"]
    interrupt_id: str = Field(min_length=1)


ResumeRequest = Annotated[
    AnswerResume | ApproveResume | RejectResume | ReviseResume | CancelResume,
    Field(discriminator="type"),
]


class ThreadResponse(BaseModel):
    id: str
    title: str
    status: Literal["idle", "active"]
    active_run_id: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, thread: ThreadRecord, active: RunRecord | None) -> "ThreadResponse":
        return cls(
            id=thread.id,
            title=thread.title,
            status="active" if active else "idle",
            active_run_id=active.id if active else None,
            created_at=thread.created_at,
            updated_at=thread.updated_at,
        )


class RunResult(BaseModel):
    answer: str
    outcome_type: str
    invoice_number: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    reconciliation: dict[str, Any] | None = None  # from the engine, never from the LLM
    incident_id: str | None = None


class RunResponse(BaseModel):
    id: str
    thread_id: str
    message: str
    status: RunStatus
    result: RunResult | None
    interrupt: dict[str, Any] | None
    error: dict[str, Any] | None
    cancel_reason: str | None
    segments: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, run: RunRecord) -> "RunResponse":
        outcome = run.outcome
        result = (
            RunResult(
                answer=outcome["answer"],
                outcome_type=outcome["outcome_type"],
                invoice_number=outcome.get("invoice_number"),
                evidence_refs=outcome.get("evidence_refs", []),
                reconciliation=run.reconciliation,
                incident_id=outcome.get("incident_id"),
            )
            if outcome
            else None
        )
        return cls(
            id=run.id,
            thread_id=run.thread_id,
            message=run.message,
            status=run.status,
            result=result,
            interrupt=run.interrupt,
            error=run.error,
            cancel_reason=run.cancel_reason,
            segments=run.segments,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )


class IncidentResponse(BaseModel):
    id: str
    invoice_number: str
    category: str
    reason: str
    status: str
    thread_id: str
    run_id: str
    proposal_id: str
    requested_by: str
    approved_by: str
    created_at: datetime

    @classmethod
    def build(cls, incident: Incident) -> "IncidentResponse":
        return cls(
            id=incident.id,
            invoice_number=incident.invoice_number,
            category=incident.category.value,
            reason=incident.reason,
            status=incident.status.value,
            thread_id=incident.thread_id,
            run_id=incident.run_id,
            proposal_id=incident.proposal_id,
            requested_by=incident.requested_by,
            approved_by=incident.approved_by,
            created_at=incident.created_at,
        )


class MessageResponse(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Page[T](BaseModel):
    items: list[T]
    limit: int
    offset: int
