"""Incident entity: the only business write of the system (docs/business.md section 7)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class IncidentCategory(StrEnum):
    RECONCILIATION_DISCREPANCY = "reconciliation_discrepancy"
    DUPLICATE_INVOICE = "duplicate_invoice"
    SUPPLIER_BLOCKED = "supplier_blocked"


class IncidentStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class Incident:
    id: str
    invoice_number: str
    category: IncidentCategory
    reason: str
    status: IncidentStatus
    idempotency_key: str
    proposal_id: str
    thread_id: str
    run_id: str
    requested_by: str
    approved_by: str
    created_at: datetime
