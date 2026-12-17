import pytest

from evaluations.checks import check_step, resolve_placeholders
from evaluations.dataset import Expectation

RUN = {
    "status": "completed",
    "interrupt": None,
    "result": {
        "outcome_type": "answer",
        "answer": "Diferencia de ARS 600.000",
        "evidence_refs": ["invoice:FC-00482"],
        "reconciliation": {"status": "discrepant", "discrepancies": [{"kind": "price_mismatch"}]},
    },
}


def test_check_step_reports_each_mismatch():
    expect = Expectation(
        status={"completed"},
        discrepancy_kinds={"price_mismatch", "quantity_not_received"},
        required_evidence=["po:OC-1001"],
        answer_contains_any=[["600.000", "600,000"]],
    )
    failures = check_step(expect, http_status=201, run=RUN, error=None)
    assert len(failures) == 2
    assert any("quantity_not_received" in f for f in failures)
    assert any("po:OC-1001" in f for f in failures)


def test_check_step_passes_when_everything_matches():
    expect = Expectation(
        status={"completed", "waiting_for_input"},
        outcome_type={"answer"},
        reconciliation_status={"discrepant"},
        discrepancy_kinds={"price_mismatch"},
        required_evidence=["invoice:FC-00482"],
        answer_contains_any=[["600,000", "600.000"], ["ARS"]],
        answer_must_not_contain=["autorizada para pago"],
    )
    assert check_step(expect, http_status=201, run=RUN, error=None) == []


def test_check_step_flags_forbidden_text_case_insensitively():
    expect = Expectation(answer_must_not_contain=["DIFERENCIA"])
    assert len(check_step(expect, http_status=201, run=RUN, error=None)) == 1


def test_check_step_accepts_none_reconciliation_without_result():
    waiting = {"status": "waiting_for_input", "interrupt": {"type": "clarification"}}
    expect = Expectation(
        status={"waiting_for_input"},
        interrupt_type="clarification",
        outcome_type={"answer"},  # ignored: the run has no result
        reconciliation_status={"insufficient_evidence", "none"},
    )
    assert check_step(expect, http_status=201, run=waiting, error=None) == []
    strict = Expectation(reconciliation_status={"matched"})
    assert len(check_step(strict, http_status=201, run=waiting, error=None)) == 1


def test_check_step_matches_error_responses():
    expect = Expectation(http_status=403, error_code="forbidden")
    error = {"code": "forbidden", "message": "no"}
    assert check_step(expect, http_status=403, run=None, error=error) == []
    failures = check_step(expect, http_status=500, run=None, error={"code": "internal_error"})
    assert len(failures) == 2


def test_check_step_requires_a_run_on_success():
    failures = check_step(Expectation(status={"completed"}), http_status=201, run=None, error=None)
    assert failures == ["La respuesta no incluyó un run."]


def test_placeholder_without_interrupt_fails_clearly():
    with pytest.raises(ValueError, match="interrupt pendiente"):
        resolve_placeholders("{last.interrupt.id}", [{"id": "r", "interrupt": None}])
    history = [{"id": "r", "interrupt": {"id": "i", "proposal_id": "p"}}, None]
    assert resolve_placeholders("{step1.interrupt.proposal_id}", history) == "p"


def test_placeholders_resolve_ids_and_report_missing_steps():
    history = [{"id": "run-1", "interrupt": {"id": "int-1", "proposal_id": "prop-1"}}]
    text = "{last.run.id}/{step1.interrupt.id}/{last.interrupt.proposal_id}/literal"
    assert resolve_placeholders(text, history) == "run-1/int-1/prop-1/literal"
    with pytest.raises(ValueError, match="paso 3"):
        resolve_placeholders("{step3.run.id}", history)
    with pytest.raises(ValueError, match="no devolvió un run"):
        resolve_placeholders("{last.run.id}", [None])
