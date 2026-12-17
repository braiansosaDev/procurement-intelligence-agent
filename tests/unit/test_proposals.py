from datetime import UTC, datetime

import pytest

from app.domain.incidents import Incident, IncidentCategory, IncidentStatus
from app.domain.proposals import proposal_fingerprint

ACTION = {
    "type": "create_incident",
    "invoice_number": "FC-00482",
    "category": "reconciliation_discrepancy",
    "reason": "x",
}


def test_fingerprint_is_stable_and_sensitive():
    fp = proposal_fingerprint(ACTION, "v1")
    assert fp == proposal_fingerprint(dict(reversed(ACTION.items())), "v1") and len(fp) == 64
    assert fp != proposal_fingerprint(ACTION, "v2")
    assert fp != proposal_fingerprint({**ACTION, "reason": "y"}, "v1")


def test_fingerprint_keeps_non_ascii_text_canonical():
    first = proposal_fingerprint({**ACTION, "reason": "diferencia de precio áé"}, "v1")
    assert first == proposal_fingerprint({**ACTION, "reason": "diferencia de precio áé"}, "v1")


def test_incident_categories_follow_business_rules():
    assert {c.value for c in IncidentCategory} == {
        "reconciliation_discrepancy",
        "duplicate_invoice",
        "supplier_blocked",
    }
    assert {s.value for s in IncidentStatus} == {"open", "closed"}


def test_incident_is_immutable():
    incident = Incident(
        id="i",
        invoice_number="FC-00482",
        category=IncidentCategory.RECONCILIATION_DISCREPANCY,
        reason="x",
        status=IncidentStatus.OPEN,
        idempotency_key="k",
        proposal_id="p",
        thread_id="t",
        run_id="r",
        requested_by="analyst",
        approved_by="supervisor",
        created_at=datetime.now(UTC),
    )
    with pytest.raises(AttributeError):
        incident.reason = "y"  # type: ignore[misc]
