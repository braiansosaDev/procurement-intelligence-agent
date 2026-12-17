from decimal import Decimal

import pytest

from app.application.reconciliation_service import ReconciliationService
from app.domain.errors import AmbiguousInvoiceReferenceError, InvoiceNotFoundError
from app.domain.reconciliation import DiscrepancyKind, ReconciliationStatus
from app.infrastructure.db.erp_repository import SqlErpRepository


@pytest.fixture
def service(seeded_session_factory):
    return ReconciliationService(SqlErpRepository(seeded_session_factory))


async def test_fc00482_stage_acceptance(service):
    result = await service.reconcile_invoice("FC-00482")
    assert result.status is ReconciliationStatus.DISCREPANT
    price = next(d for d in result.discrepancies if d.kind is DiscrepancyKind.PRICE_MISMATCH)
    qty = next(d for d in result.discrepancies if d.kind is DiscrepancyKind.QUANTITY_NOT_RECEIVED)
    assert (price.difference, price.difference_pct) == (Decimal("600000.00"), Decimal("5.00"))
    assert qty.difference == Decimal(2)


@pytest.mark.parametrize(
    ("ref", "status", "kinds", "limitation"),
    [
        ("FC-00510", "matched", [], None),
        ("FC-00511", "discrepant", ["quantity_not_received"], "ignored_receipt:REC-2004:pending"),
        ("FC 700", "discrepant", ["duplicate_invoice"], None),
        ("FC-00820", "discrepant", ["supplier_blocked"], None),
        ("FC-00905", "insufficient_evidence", [], "missing_purchase_order"),
        ("FC-00930", "matched", [], None),
        ("FC-00931", "discrepant", ["sku_not_in_po"], None),
    ],
)
async def test_seeded_scenarios(service, ref, status, kinds, limitation):
    result = await service.reconcile_invoice(ref)
    assert result.status.value == status
    assert [d.kind.value for d in result.discrepancies] == kinds
    if limitation is None:
        assert result.limitations == ()
    else:
        assert limitation in result.limitations


async def test_duplicate_points_to_same_supplier_only(service):
    result = await service.reconcile_invoice("FC 700")
    assert [d.related_ref for d in result.discrepancies] == ["invoice:FC-00700"]


@pytest.mark.parametrize("ref", [f"FC-{n:05d}" for n in range(1001, 1011)])
async def test_filler_invoices_match(service, ref):
    assert (await service.reconcile_invoice(ref)).status is ReconciliationStatus.MATCHED


async def test_not_found_and_ambiguous(service):
    with pytest.raises(InvoiceNotFoundError) as not_found:
        await service.reconcile_invoice("FC-99999")
    assert "FC-99999" in str(not_found.value)
    with pytest.raises(AmbiguousInvoiceReferenceError) as exc:
        await service.reconcile_invoice("FC700")
    assert exc.value.candidates == ("FC 700", "FC-00700", "FC-0700")
