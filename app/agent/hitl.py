"""Human-in-the-loop contracts: resume decisions, interrupt payloads and cancelled outcomes."""

from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domain.runs import CancelReason, ResumeType


class ResumeDecision(BaseModel):
    """What a human answers to an interrupt. Validated again by ``interrupt()`` (defense)."""

    model_config = ConfigDict(extra="forbid")

    type: ResumeType
    actor: str
    answer: str | None = None
    feedback: str | None = None
    proposal_id: str | None = None
    reason: str | None = None


def clarification_payload(outcome: dict[str, Any]) -> dict[str, Any]:
    clarification = outcome["clarification"]
    return {
        "type": "clarification",
        "question": clarification["question"],
        "options": clarification.get("options", []),
        "evidence_refs": outcome.get("evidence_refs", []),
    }


def approval_payload(proposal: dict[str, Any], reconciliation: dict[str, Any]) -> dict[str, Any]:
    """Approval request; every figure is copied from the reconciliation engine's result."""
    return {
        "type": "approval",
        "proposal_id": proposal["proposal_id"],
        "message": "¿Autorizás registrar la incidencia?",
        "proposed_action": proposal["action"],
        "evidence_refs": proposal["evidence_refs"],
        "impact": {
            "reconciliation_status": reconciliation["status"],
            "discrepancies": [
                {
                    "kind": item["kind"],
                    "sku": item.get("sku"),
                    "difference": item.get("difference"),
                    "difference_pct": item.get("difference_pct"),
                }
                for item in reconciliation["discrepancies"]
            ],
        },
    }


_CANCELLED_ANSWERS: dict[str, str] = {
    "rejected": "La propuesta fue rechazada. No se registró ninguna incidencia.",
    "cancelled": "La operación fue cancelada. No se registró ninguna incidencia.",
}


def cancelled_outcome(reason: CancelReason, invoice_number: str | None) -> dict[str, Any]:
    return {
        "answer": _CANCELLED_ANSWERS[reason],
        "outcome_type": "cancelled",
        "invoice_number": invoice_number,
        "evidence_refs": [],
        "clarification": None,
        "proposed_action": None,
        "cancel_reason": reason,
    }
