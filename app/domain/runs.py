"""Run lifecycle rules (docs/architecture.md section 6)."""

from enum import StrEnum
from typing import Literal


class RunStatus(StrEnum):
    RUNNING = "running"
    WAITING_FOR_INPUT = "waiting_for_input"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATUSES: frozenset[RunStatus] = frozenset(
    {RunStatus.RUNNING, RunStatus.WAITING_FOR_INPUT, RunStatus.WAITING_FOR_APPROVAL}
)
TERMINAL_STATUSES: frozenset[RunStatus] = frozenset(
    {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}
)

ResumeType = Literal["answer", "approve", "reject", "revise", "cancel"]
Role = Literal["analyst", "supervisor"]
CancelReason = Literal["rejected", "cancelled"]

RESUME_ALLOWED: dict[RunStatus, frozenset[str]] = {
    RunStatus.WAITING_FOR_INPUT: frozenset({"answer", "cancel"}),
    RunStatus.WAITING_FOR_APPROVAL: frozenset({"approve", "reject", "revise", "cancel"}),
}

RESUME_ROLES: dict[str, Role] = {
    "approve": "supervisor",
    "reject": "supervisor",
    "answer": "analyst",
    "revise": "analyst",
    "cancel": "analyst",
}
