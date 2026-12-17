"""Synthetic evaluation scenarios: models and loader (docs/testing.md section 3, D53)."""

import json
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

DEFAULT_SCENARIOS_PATH = Path("evaluations/scenarios.json")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Expectation(_Strict):
    """Flexible expectations for one step: sets of valid values, not exact outputs (D53)."""

    http_status: int = 201
    status: set[str] | None = None
    outcome_type: set[str] | None = None  # compared only when the run has a result
    interrupt_type: Literal["clarification", "approval"] | None = None
    reconciliation_status: set[str] | None = None  # "none" accepts a run without reconciliation
    discrepancy_kinds: set[str] | None = None  # exact equality with the run's kinds
    required_evidence: list[str] = []
    answer_contains_any: list[list[str]] = []  # each group: any variant present (case-insensitive)
    answer_must_not_contain: list[str] = []
    error_code: str | None = None


class Step(_Strict):
    kind: Literal["message", "resume"]
    actor: Literal["analyst", "supervisor"] = "analyst"
    message: str | None = None
    resume: dict[str, str] | None = None
    resume_run: str = "{last.run.id}"
    expect: Expectation

    @model_validator(mode="after")
    def _payload_matches_kind(self) -> Self:
        if (self.kind == "message") != (self.message is not None):
            raise ValueError("`message` is required exactly when kind is 'message'.")
        if (self.kind == "resume") != (self.resume is not None):
            raise ValueError("`resume` is required exactly when kind is 'resume'.")
        return self


class Scenario(_Strict):
    id: str
    title: str
    category: Literal["diagnosis", "robustness", "multi_turn", "hitl", "security"]
    fault_injection: str = ""
    steps: list[Step]
    expected_incidents: int = 0

    @model_validator(mode="after")
    def _has_steps(self) -> Self:
        if not self.steps:
            raise ValueError("A scenario needs at least one step.")
        return self


def load_scenarios(path: Path = DEFAULT_SCENARIOS_PATH) -> list[Scenario]:
    scenarios = [Scenario.model_validate(item) for item in json.loads(path.read_text("utf-8"))]
    ids = [scenario.id for scenario in scenarios]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Scenario ids must be unique: {sorted(ids)}")
    return scenarios
