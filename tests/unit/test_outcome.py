import pytest
from pydantic import ValidationError

from app.agent.outcome import (
    SUBMIT_OUTCOME_TOOL_NAME,
    ProposedAction,
    SubmitOutcome,
    build_submit_outcome_tool,
    fallback_unable_outcome,
)
from app.agent.prompts import FALLBACK_UNABLE_ANSWER

ACTION = ProposedAction(
    type="create_incident",
    invoice_number="FC-00482",
    category="reconciliation_discrepancy",
    reason="Diferencia de precio.",
)


def test_outcome_cross_field_rules():
    with pytest.raises(ValidationError):
        SubmitOutcome(answer="x", outcome_type="needs_input")
    with pytest.raises(ValidationError):
        SubmitOutcome(answer="x", outcome_type="answer", proposed_action=ACTION)
    with pytest.raises(ValidationError):
        SubmitOutcome(answer="x", outcome_type="proposed_action")


def test_extra_fields_are_forbidden():
    with pytest.raises(ValidationError):
        SubmitOutcome.model_validate({"answer": "x", "outcome_type": "answer", "amount": "1"})


def test_fallback_outcome_is_unable_to_complete():
    outcome = fallback_unable_outcome("FC-00482")
    assert outcome["outcome_type"] == "unable_to_complete"
    assert outcome["answer"] == FALLBACK_UNABLE_ANSWER and outcome["invoice_number"] == "FC-00482"


def test_submit_tool_name():
    assert build_submit_outcome_tool().name == SUBMIT_OUTCOME_TOOL_NAME
