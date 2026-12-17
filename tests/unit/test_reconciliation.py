from datetime import date
from decimal import Decimal

from app.domain.entities import (
    GoodsReceipt,
    GoodsReceiptLine,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    ReceiptStatus,
    Supplier,
    SupplierStatus,
)
from app.domain.reconciliation import (
    DiscrepancyKind,
    ReconciliationStatus,
    reconcile,
)

NB14_PRICE = Decimal("600000.00")


def make_supplier(
    *, id: int = 1, code: str = "SUP-001", status: SupplierStatus = SupplierStatus.ACTIVE
) -> Supplier:
    return Supplier(id=id, code=code, name="Proveedor", status=status)


def make_po(
    *,
    id: int = 1001,
    number: str = "OC-1001",
    supplier_id: int = 1,
    lines: tuple[PurchaseOrderLine, ...] | None = None,
) -> PurchaseOrder:
    if lines is None:
        lines = (PurchaseOrderLine("NB-14", "Notebook", 20, NB14_PRICE),)
    return PurchaseOrder(
        id=id,
        number=number,
        supplier_id=supplier_id,
        currency="ARS",
        status=PurchaseOrderStatus.OPEN,
        created_at=date(2026, 10, 1),
        lines=lines,
    )


def make_receipt(
    number: str = "REC-2001",
    *,
    status: ReceiptStatus = ReceiptStatus.CONFIRMED,
    sku: str = "NB-14",
    quantity: int = 20,
    id: int = 2001,
) -> GoodsReceipt:
    return GoodsReceipt(
        id=id,
        number=number,
        purchase_order_id=1001,
        status=status,
        received_at=date(2026, 10, 15),
        lines=(GoodsReceiptLine(sku, quantity),),
    )


def make_invoice(
    *,
    id: int = 1,
    number: str = "FC-00482",
    supplier_id: int = 1,
    currency: str = "ARS",
    purchase_order_id: int | None = 1001,
    lines: tuple[InvoiceLine, ...] | None = None,
) -> Invoice:
    if lines is None:
        lines = (InvoiceLine("NB-14", 20, NB14_PRICE),)
    return Invoice(
        id=id,
        number=number,
        supplier_id=supplier_id,
        purchase_order_id=purchase_order_id,
        currency=currency,
        status=InvoiceStatus.BLOCKED,
        issue_date=date(2026, 11, 3),
        lines=lines,
    )


def test_fc00482_price_and_quantity():
    # OC-1001: NB-14 20 x 600000.00; REC-2001 confirmed 18; factura 20 x 630000.00
    invoice = make_invoice(lines=(InvoiceLine("NB-14", 20, Decimal("630000.00")),))
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=[make_receipt(quantity=18)],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.DISCREPANT
    price, qty = result.discrepancies
    assert (price.kind, price.expected, price.observed) == (
        DiscrepancyKind.PRICE_MISMATCH,
        Decimal("600000.00"),
        Decimal("630000.00"),
    )
    assert (price.difference, price.difference_pct) == (Decimal("600000.00"), Decimal("5.00"))
    assert (qty.kind, qty.expected, qty.observed, qty.difference) == (
        DiscrepancyKind.QUANTITY_NOT_RECEIVED,
        Decimal(18),
        Decimal(20),
        Decimal(2),
    )
    assert {"invoice:FC-00482", "po:OC-1001", "receipt:REC-2001", "supplier:SUP-001"} <= set(
        result.evidence_refs
    )
    assert result.rules_applied == ("POL-001", "POL-002", "POL-003")


def test_matching_invoice_is_matched():
    invoice = make_invoice()
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=[make_receipt()],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.MATCHED
    assert result.discrepancies == ()
    assert result.limitations == ()


def test_pending_and_rejected_receipts_are_ignored():
    invoice = make_invoice(lines=(InvoiceLine("NB-14", 30, NB14_PRICE),))
    po = make_po(lines=(PurchaseOrderLine("NB-14", "Notebook", 30, NB14_PRICE),))
    receipts = [
        make_receipt("REC-2003", quantity=20, id=2003),
        make_receipt("REC-2004", status=ReceiptStatus.PENDING, quantity=10, id=2004),
        make_receipt("REC-2005", status=ReceiptStatus.REJECTED, quantity=5, id=2005),
    ]
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=po,
        receipts=receipts,
        supplier_invoices=[invoice],
    )
    [qty] = result.discrepancies
    assert qty.kind is DiscrepancyKind.QUANTITY_NOT_RECEIVED
    assert qty.difference == Decimal(10)
    assert "ignored_receipt:REC-2004:pending" in result.limitations
    assert "ignored_receipt:REC-2005:rejected" in result.limitations
    assert "receipt:REC-2004" not in result.evidence_refs


def test_confirmed_receipts_accumulate():
    invoice = make_invoice()
    receipts = [
        make_receipt("REC-2001", quantity=10),
        make_receipt("REC-2002", quantity=10, id=2002),
    ]
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=receipts,
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.MATCHED


def test_same_sku_lines_are_aggregated():
    invoice = make_invoice(
        lines=(InvoiceLine("NB-14", 10, NB14_PRICE), InvoiceLine("NB-14", 10, NB14_PRICE))
    )
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=[make_receipt(quantity=20)],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.MATCHED
    assert result.discrepancies == ()


def test_price_difference_hidden_by_rounding_is_detected():
    # Average unit price rounds back to the PO price, but the billed total is 0.01 higher.
    po = make_po(lines=(PurchaseOrderLine("NB-14", "Notebook", 3, Decimal("100.00")),))
    invoice = make_invoice(
        lines=(
            InvoiceLine("NB-14", 1, Decimal("100.00")),
            InvoiceLine("NB-14", 1, Decimal("100.00")),
            InvoiceLine("NB-14", 1, Decimal("100.01")),
        )
    )
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=po,
        receipts=[make_receipt(quantity=3)],
        supplier_invoices=[invoice],
    )
    [price] = result.discrepancies
    assert price.kind is DiscrepancyKind.PRICE_MISMATCH
    assert price.difference == Decimal("0.01")
    assert result.status is ReconciliationStatus.DISCREPANT


def test_duplicate_detected_excluding_self_and_other_suppliers():
    invoice = make_invoice(id=2, number="FC 700")
    original = make_invoice(id=1, number="FC-00700")
    other_supplier = make_invoice(id=3, number="FC-0700", supplier_id=4)
    kwargs = {
        "supplier": make_supplier(),
        "purchase_order": make_po(),
        "receipts": [make_receipt()],
    }

    result = reconcile(invoice, supplier_invoices=[original, invoice, other_supplier], **kwargs)
    [dup] = result.discrepancies
    assert dup.kind is DiscrepancyKind.DUPLICATE_INVOICE
    assert dup.rule == "POL-003"
    assert dup.related_ref == "invoice:FC-00700"
    assert "invoice:FC-00700" in result.evidence_refs

    alone = reconcile(invoice, supplier_invoices=[invoice], **kwargs)
    assert alone.discrepancies == ()


def test_blocked_supplier_is_discrepant():
    invoice = make_invoice()
    result = reconcile(
        invoice,
        supplier=make_supplier(status=SupplierStatus.BLOCKED),
        purchase_order=make_po(),
        receipts=[make_receipt()],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.DISCREPANT
    [only] = result.discrepancies
    assert only.kind is DiscrepancyKind.SUPPLIER_BLOCKED
    assert only.rule == "POL-003"


def test_missing_purchase_order_is_insufficient():
    invoice = make_invoice(purchase_order_id=None)
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=None,
        receipts=[],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.INSUFFICIENT_EVIDENCE
    assert result.limitations == ("missing_purchase_order",)
    assert result.discrepancies == ()
    assert result.rules_applied == ("POL-001", "POL-003")


def test_purchase_order_from_other_supplier_is_insufficient():
    invoice = make_invoice()
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(supplier_id=2),
        receipts=[make_receipt()],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.INSUFFICIENT_EVIDENCE
    assert "purchase_order_supplier_mismatch" in result.limitations
    assert result.discrepancies == ()


def test_foreign_currency_is_insufficient():
    invoice = make_invoice(currency="USD", lines=(InvoiceLine("NB-14", 20, Decimal("630000.00")),))
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=[make_receipt()],
        supplier_invoices=[invoice],
    )
    assert result.status is ReconciliationStatus.INSUFFICIENT_EVIDENCE
    assert "unsupported_currency:USD" in result.limitations
    assert all(d.kind is not DiscrepancyKind.PRICE_MISMATCH for d in result.discrepancies)


def test_sku_not_in_purchase_order():
    invoice = make_invoice(
        lines=(
            InvoiceLine("NB-14", 20, NB14_PRICE),
            InvoiceLine("FW-01", 1, Decimal("1500000.00")),
        )
    )
    result = reconcile(
        invoice,
        supplier=make_supplier(),
        purchase_order=make_po(),
        receipts=[make_receipt()],
        supplier_invoices=[invoice],
    )
    [only] = result.discrepancies
    assert only.kind is DiscrepancyKind.SKU_NOT_IN_PO
    assert only.sku == "FW-01"
    assert only.rule == "POL-002"


def test_data_version_is_stable_and_sensitive():
    invoice = make_invoice()
    kwargs = {
        "supplier": make_supplier(),
        "purchase_order": make_po(),
        "supplier_invoices": [invoice],
    }
    first = reconcile(invoice, receipts=[make_receipt(quantity=18)], **kwargs)
    again = reconcile(invoice, receipts=[make_receipt(quantity=18)], **kwargs)
    changed = reconcile(invoice, receipts=[make_receipt(quantity=19)], **kwargs)
    assert first.data_version == again.data_version
    assert len(first.data_version) == 64
    assert int(first.data_version, 16) >= 0
    assert changed.data_version != first.data_version
