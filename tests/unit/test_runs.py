from app.domain.runs import (
    ACTIVE_STATUSES,
    RESUME_ALLOWED,
    RESUME_ROLES,
    TERMINAL_STATUSES,
    RunStatus,
)


def test_resume_rules():
    assert RESUME_ALLOWED[RunStatus.WAITING_FOR_INPUT] == {"answer", "cancel"}
    assert RESUME_ALLOWED[RunStatus.WAITING_FOR_APPROVAL] == {
        "approve",
        "reject",
        "revise",
        "cancel",
    }
    assert RESUME_ROLES["approve"] == "supervisor" and RESUME_ROLES["reject"] == "supervisor"
    assert RESUME_ROLES["revise"] == "analyst" and RESUME_ROLES["answer"] == "analyst"
    assert RESUME_ROLES["cancel"] == "analyst"
    assert RunStatus.COMPLETED in TERMINAL_STATUSES and RunStatus.RUNNING in ACTIVE_STATUSES


def test_active_and_terminal_statuses_partition_all_statuses():
    assert set(RunStatus) == ACTIVE_STATUSES | TERMINAL_STATUSES
    assert not ACTIVE_STATUSES & TERMINAL_STATUSES
    assert {
        RunStatus.RUNNING,
        RunStatus.WAITING_FOR_INPUT,
        RunStatus.WAITING_FOR_APPROVAL,
    } == ACTIVE_STATUSES
    assert {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED} == TERMINAL_STATUSES
