"""Deterministic three-way reconciliation (invoice / purchase order / goods receipts).

Pure function over immutable entities: no I/O, no LLM. Rules are documented in
docs/business.md sections 5 and 6.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from enum import StrEnum

from app.domain.entities import (
    GoodsReceipt,
    Invoice,
    PurchaseOrder,
    ReceiptStatus,
    Supplier,
    SupplierStatus,
)
from app.domain.invoice_numbers import normalize_invoice_number
from app.domain.money import format_ars, percentage, to_money

SUPPORTED_CURRENCY = "ARS"


class ReconciliationStatus(StrEnum):
    MATCHED = "matched"
    DISCREPANT = "discrepant"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class DiscrepancyKind(StrEnum):
    PRICE_MISMATCH = "price_mismatch"
    QUANTITY_NOT_RECEIVED = "quantity_not_received"
    SKU_NOT_IN_PO = "sku_not_in_po"
    DUPLICATE_INVOICE = "duplicate_invoice"
    SUPPLIER_BLOCKED = "supplier_blocked"


@dataclass(frozen=True, slots=True)
class Discrepancy:
    kind: DiscrepancyKind
    rule: str
    detail: str
    sku: str | None = None
    expected: Decimal | None = None
    observed: Decimal | None = None
    difference: Decimal | None = None
    difference_pct: Decimal | None = None
    related_ref: str | None = None


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    invoice_number: str
    status: ReconciliationStatus
    discrepancies: tuple[Discrepancy, ...]
    evidence_refs: tuple[str, ...]
    rules_applied: tuple[str, ...]
    limitations: tuple[str, ...]
    data_version: str


def reconcile(
    invoice: Invoice,
    *,
    supplier: Supplier,
    purchase_order: PurchaseOrder | None,
    receipts: Sequence[GoodsReceipt],
    supplier_invoices: Sequence[Invoice],
) -> ReconciliationResult:
    """Reconcile one invoice against its purchase order and goods receipts."""
    evidence = [f"invoice:{invoice.number}", f"supplier:{supplier.code}"]
    blocking = _blocking_limitations(invoice, supplier, purchase_order)

    discrepancies = _supplier_checks(supplier)
    duplicates = _duplicate_checks(invoice, supplier_invoices)
    discrepancies += duplicates
    evidence += [d.related_ref for d in duplicates if d.related_ref]

    limitations = list(blocking)
    if not blocking and purchase_order is not None:
        line_discrepancies, line_evidence, ignored = _line_checks(invoice, purchase_order, receipts)
        discrepancies += line_discrepancies
        evidence += line_evidence
        limitations += ignored

    if blocking:
        status = ReconciliationStatus.INSUFFICIENT_EVIDENCE
    elif discrepancies:
        status = ReconciliationStatus.DISCREPANT
    else:
        status = ReconciliationStatus.MATCHED

    rules = ("POL-001", "POL-003") if blocking else ("POL-001", "POL-002", "POL-003")
    return ReconciliationResult(
        invoice_number=invoice.number,
        status=status,
        discrepancies=tuple(discrepancies),
        evidence_refs=tuple(dict.fromkeys(evidence)),
        rules_applied=rules,
        limitations=tuple(limitations),
        data_version=_data_version(invoice, supplier, purchase_order, receipts),
    )


def _blocking_limitations(
    invoice: Invoice, supplier: Supplier, purchase_order: PurchaseOrder | None
) -> list[str]:
    limitations: list[str] = []
    if invoice.currency != SUPPORTED_CURRENCY:
        limitations.append(f"unsupported_currency:{invoice.currency}")
    if purchase_order is None:
        limitations.append("missing_purchase_order")
    elif purchase_order.supplier_id != supplier.id:
        limitations.append("purchase_order_supplier_mismatch")
    return limitations


def _supplier_checks(supplier: Supplier) -> list[Discrepancy]:
    if supplier.status is not SupplierStatus.BLOCKED:
        return []
    return [
        Discrepancy(
            kind=DiscrepancyKind.SUPPLIER_BLOCKED,
            rule="POL-003",
            detail=f"El proveedor {supplier.code} está bloqueado.",
        )
    ]


def _duplicate_checks(invoice: Invoice, supplier_invoices: Sequence[Invoice]) -> list[Discrepancy]:
    normalized = normalize_invoice_number(invoice.number)
    others = sorted(
        (
            other
            for other in supplier_invoices
            if other.id != invoice.id
            and other.supplier_id == invoice.supplier_id
            and normalize_invoice_number(other.number) == normalized
        ),
        key=lambda other: other.number,
    )
    return [
        Discrepancy(
            kind=DiscrepancyKind.DUPLICATE_INVOICE,
            rule="POL-003",
            detail=(
                f"La factura {invoice.number} duplica a {other.number} "
                "(mismo proveedor y mismo número normalizado)."
            ),
            related_ref=f"invoice:{other.number}",
        )
        for other in others
    ]


def _line_checks(
    invoice: Invoice, purchase_order: PurchaseOrder, receipts: Sequence[GoodsReceipt]
) -> tuple[list[Discrepancy], list[str], list[str]]:
    evidence = [f"po:{purchase_order.number}"]
    ignored: list[str] = []
    received: defaultdict[str, int] = defaultdict(int)
    for receipt in receipts:
        if receipt.purchase_order_id != purchase_order.id:
            continue
        if receipt.status is ReceiptStatus.CONFIRMED:
            evidence.append(f"receipt:{receipt.number}")
            for line in receipt.lines:
                received[line.sku] += line.quantity
        else:
            ignored.append(f"ignored_receipt:{receipt.number}:{receipt.status}")

    billed_qty: defaultdict[str, int] = defaultdict(int)
    billed_amount: defaultdict[str, Decimal] = defaultdict(Decimal)
    for line in invoice.lines:
        billed_qty[line.sku] += line.quantity
        billed_amount[line.sku] += line.quantity * line.unit_price
    ordered = {line.sku: line for line in purchase_order.lines}

    discrepancies: list[Discrepancy] = []
    for sku in sorted(billed_qty):
        if sku not in ordered:
            discrepancies.append(
                Discrepancy(
                    kind=DiscrepancyKind.SKU_NOT_IN_PO,
                    rule="POL-002",
                    detail=(
                        f"El SKU {sku} está facturado pero no figura "
                        f"en la OC {purchase_order.number}."
                    ),
                    sku=sku,
                )
            )
            continue
        expected_price = to_money(ordered[sku].unit_price)
        discrepancies += _price_check(sku, billed_qty[sku], billed_amount[sku], expected_price)
        discrepancies += _quantity_check(sku, billed_qty[sku], received[sku])
    return discrepancies, evidence, ignored


def _price_check(
    sku: str, quantity: int, amount: Decimal, expected_price: Decimal
) -> list[Discrepancy]:
    # Zero tolerance (POL-002): compare exact totals, never a rounded average unit price.
    expected_total = expected_price * quantity
    if quantity == 0 or amount == expected_total:
        return []
    observed = to_money(amount / quantity)
    difference = to_money(amount - expected_total)
    pct = percentage(difference, expected_total) if expected_total else None
    return [
        Discrepancy(
            kind=DiscrepancyKind.PRICE_MISMATCH,
            rule="POL-002",
            detail=(
                f"SKU {sku}: precio unitario facturado {format_ars(observed)} "
                f"distinto del de la OC {format_ars(expected_price)}; "
                f"diferencia total {format_ars(difference)}."
            ),
            sku=sku,
            expected=expected_price,
            observed=observed,
            difference=difference,
            difference_pct=pct,
        )
    ]


def _quantity_check(sku: str, billed: int, received: int) -> list[Discrepancy]:
    if billed <= received:
        return []
    return [
        Discrepancy(
            kind=DiscrepancyKind.QUANTITY_NOT_RECEIVED,
            rule="POL-002",
            detail=(
                f"SKU {sku}: se facturaron {billed} unidades y hay {received} "
                f"recibidas y confirmadas; faltan {billed - received}."
            ),
            sku=sku,
            expected=Decimal(received),
            observed=Decimal(billed),
            difference=Decimal(billed - received),
        )
    ]


def _data_version(
    invoice: Invoice,
    supplier: Supplier,
    purchase_order: PurchaseOrder | None,
    receipts: Sequence[GoodsReceipt],
) -> str:
    payload = {
        "invoice": asdict(invoice),
        "supplier_status": supplier.status,
        "purchase_order": asdict(purchase_order) if purchase_order else None,
        "receipts": [asdict(receipt) for receipt in receipts],
    }
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
