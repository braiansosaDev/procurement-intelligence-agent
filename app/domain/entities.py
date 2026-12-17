"""Immutable domain entities of the simulated procurement ERP."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class SupplierStatus(StrEnum):
    ACTIVE = "active"
    BLOCKED = "blocked"


class PurchaseOrderStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class InvoiceStatus(StrEnum):
    RECEIVED = "received"
    BLOCKED = "blocked"


class ReceiptStatus(StrEnum):
    CONFIRMED = "confirmed"
    PENDING = "pending"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class Supplier:
    id: int
    code: str
    name: str
    status: SupplierStatus


@dataclass(frozen=True, slots=True)
class Contract:
    id: int
    supplier_id: int
    effective_from: date
    effective_to: date | None
    pricing_terms: str
    policy_ref: str

    def is_effective_on(self, day: date) -> bool:
        """Inclusive on both ends; ``effective_to=None`` means no expiry."""
        if day < self.effective_from:
            return False
        return self.effective_to is None or day <= self.effective_to


@dataclass(frozen=True, slots=True)
class PurchaseOrderLine:
    sku: str
    description: str
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True, slots=True)
class PurchaseOrder:
    id: int
    number: str
    supplier_id: int
    currency: str
    status: PurchaseOrderStatus
    created_at: date
    lines: tuple[PurchaseOrderLine, ...]


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    sku: str
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True, slots=True)
class Invoice:
    id: int
    number: str
    supplier_id: int
    purchase_order_id: int | None
    currency: str
    status: InvoiceStatus
    issue_date: date
    lines: tuple[InvoiceLine, ...]


@dataclass(frozen=True, slots=True)
class GoodsReceiptLine:
    sku: str
    quantity: int


@dataclass(frozen=True, slots=True)
class GoodsReceipt:
    id: int
    number: str
    purchase_order_id: int
    status: ReceiptStatus
    received_at: date
    lines: tuple[GoodsReceiptLine, ...]
