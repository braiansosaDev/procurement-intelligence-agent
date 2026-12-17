"""Code-level validation of the model's final result (evidence, figures, proposals)."""

from collections.abc import Collection, Sequence

from app.agent.grounding import ungrounded_figures
from app.agent.outcome import SubmitOutcome

CATEGORY_KINDS: dict[str, frozenset[str]] = {
    "reconciliation_discrepancy": frozenset(
        {"price_mismatch", "quantity_not_received", "sku_not_in_po"}
    ),
    "duplicate_invoice": frozenset({"duplicate_invoice"}),
    "supplier_blocked": frozenset({"supplier_blocked"}),
}


def _proposal_violations(outcome: SubmitOutcome, reconciliation: dict | None) -> list[str]:
    action = outcome.proposed_action
    if action is None:
        return []
    if reconciliation is None or reconciliation.get("invoice_number") != action.invoice_number:
        return [
            f"La propuesta sobre {action.invoice_number} requiere una conciliación vigente "
            "de esa factura (usá reconcile_invoice)."
        ]
    violations: list[str] = []
    kinds = {d.get("kind") for d in reconciliation.get("discrepancies", [])}
    if not kinds & CATEGORY_KINDS[action.category]:
        violations.append(
            f"La categoría '{action.category}' no se corresponde con las discrepancias "
            "de la conciliación."
        )
    if f"invoice:{action.invoice_number}" not in outcome.evidence_refs:
        violations.append(
            f"La propuesta debe citar la evidencia 'invoice:{action.invoice_number}'."
        )
    return violations


def validate_outcome(
    outcome: SubmitOutcome,
    *,
    ledger: Collection[str],
    reconciliation: dict | None,
    tool_contents: Sequence[str],
) -> list[str]:
    """Return the violations found, in Spanish; an empty list means the outcome is valid."""
    violations = [
        f"La evidencia '{ref}' no fue devuelta por ninguna herramienta."
        for ref in outcome.evidence_refs
        if ref not in ledger
    ]
    violations += [
        f"La cifra '{figure}' no surge de los datos consultados."
        for figure in ungrounded_figures(outcome.answer, tool_contents)
    ]
    violations += _proposal_violations(outcome, reconciliation)
    return violations
