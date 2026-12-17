"""Ports between the application layer and infrastructure."""

from datetime import date
from typing import Protocol

from app.domain.entities import (
    Contract,
    GoodsReceipt,
    Invoice,
    InvoiceStatus,
    PurchaseOrder,
    Supplier,
)


class IntegrationError(Exception):
    """Failure of an external system (ERP). Messages are user-facing, in Spanish."""

    def __init__(self, operation: str, message: str, *, retryable: bool) -> None:
        self.operation = operation
        self.retryable = retryable
        super().__init__(message)


class IntegrationTimeoutError(IntegrationError):
    def __init__(self, operation: str) -> None:
        super().__init__(
            operation,
            f"El ERP no respondió a tiempo en la operación '{operation}'.",
            retryable=True,
        )


class IntegrationUnavailableError(IntegrationError):
    def __init__(self, operation: str) -> None:
        super().__init__(
            operation,
            f"El ERP no está disponible para la operación '{operation}'.",
            retryable=True,
        )


class ErpReader(Protocol):
    """Read-only access to the simulated ERP (real and fault-injecting implementations)."""

    async def find_invoices_by_reference(self, reference: str) -> list[Invoice]: ...

    async def search_invoices(
        self,
        *,
        supplier_code: str | None = None,
        status: InvoiceStatus | None = None,
        limit: int = 10,
    ) -> list[Invoice]: ...

    async def list_supplier_invoices(self, supplier_id: int) -> list[Invoice]: ...

    async def get_purchase_order(self, order_id: int) -> PurchaseOrder | None: ...

    async def get_purchase_order_by_number(self, number: str) -> PurchaseOrder | None: ...

    async def list_open_purchase_orders(self, supplier_id: int) -> list[PurchaseOrder]: ...

    async def get_receipts_for_order(self, order_id: int) -> list[GoodsReceipt]: ...

    async def get_supplier(self, supplier_id: int) -> Supplier | None: ...

    async def get_supplier_by_code(self, code: str) -> Supplier | None: ...

    async def get_contract(self, supplier_id: int, on: date) -> Contract | None: ...
