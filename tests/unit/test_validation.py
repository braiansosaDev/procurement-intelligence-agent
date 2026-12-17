from app.agent.outcome import ProposedAction, SubmitOutcome
from app.agent.validation import validate_outcome

ACTION = ProposedAction(
    type="create_incident",
    invoice_number="FC-00482",
    category="reconciliation_discrepancy",
    reason="Diferencia de precio.",
)


def test_validate_rejects_invented_evidence():
    out = SubmitOutcome(answer="ok", outcome_type="answer", evidence_refs=["po:OC-9999"])
    assert validate_outcome(out, ledger={"po:OC-1001"}, reconciliation=None, tool_contents=[]) == [
        "La evidencia 'po:OC-9999' no fue devuelta por ninguna herramienta."
    ]


def test_validate_rejects_ungrounded_figure():
    out = SubmitOutcome(answer="Diferencia de ARS 650.000.", outcome_type="answer")
    assert validate_outcome(
        out, ledger=set(), reconciliation=None, tool_contents=['{"d": "600000.00"}']
    ) == ["La cifra 'ARS 650.000' no surge de los datos consultados."]


def test_validate_proposal_requires_coherent_reconciliation():
    recon = {"invoice_number": "FC-00482", "discrepancies": [{"kind": "price_mismatch"}]}
    ok = SubmitOutcome(
        answer="Propongo una incidencia.",
        outcome_type="proposed_action",
        evidence_refs=["invoice:FC-00482"],
        proposed_action=ACTION,
    )
    ledger = {"invoice:FC-00482"}
    assert validate_outcome(ok, ledger=ledger, reconciliation=recon, tool_contents=[]) == []
    wrong = ok.model_copy(
        update={"proposed_action": ACTION.model_copy(update={"category": "supplier_blocked"})}
    )
    assert validate_outcome(wrong, ledger=ledger, reconciliation=recon, tool_contents=[])
    assert validate_outcome(ok, ledger=ledger, reconciliation=None, tool_contents=[])
    other = {"invoice_number": "FC-00001", "discrepancies": [{"kind": "price_mismatch"}]}
    assert validate_outcome(ok, ledger=ledger, reconciliation=other, tool_contents=[])
    no_ref = ok.model_copy(update={"evidence_refs": []})
    assert validate_outcome(no_ref, ledger=ledger, reconciliation=recon, tool_contents=[])
