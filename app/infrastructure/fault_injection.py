"""Deterministic fault injection for the ERP reader (never random)."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.application.ports import (
    ErpReader,
    IntegrationError,
    IntegrationTimeoutError,
    IntegrationUnavailableError,
)
from app.domain.entities import (
    Contract,
    GoodsReceipt,
    Invoice,
    InvoiceStatus,
    PurchaseOrder,
    Supplier,
)

FaultKind = Literal["timeout", "unavailable"]

ERP_OPERATIONS = frozenset(
    name
    for name, member in vars(ErpReader).items()
    if not name.startswith("_") and callable(member)
)


@dataclass(frozen=True, slots=True)
class FaultSpec:
    operation: str
    kind: FaultKind
    remaining: int | None  # None = always


def _parse_one(entry: str) -> FaultSpec:
    parts = [part.strip() for part in entry.split(":")]
    if len(parts) != 3:
        raise ValueError(f"Falla inválida '{entry}': el formato es operacion:tipo:cantidad.")
    operation, kind, count = parts
    if operation not in ERP_OPERATIONS:
        raise ValueError(f"Operación desconocida '{operation}' en la inyección de fallas.")
    if kind not in ("timeout", "unavailable"):
        raise ValueError(f"Tipo de falla desconocido '{kind}': usar timeout o unavailable.")
    if count == "always":
        return FaultSpec(operation, kind, None)
    if not count.isdecimal() or int(count) < 1:
        raise ValueError(f"Cantidad inválida '{count}': usar un entero >= 1 o 'always'.")
    return FaultSpec(operation, kind, int(count))


def parse_fault_injection(spec: str) -> dict[str, FaultSpec]:
    """Parse ``operation:kind:count`` entries separated by commas; ``""`` means no faults."""
    if not spec.strip():
        return {}
    faults = [_parse_one(entry) for entry in spec.split(",")]
    return {fault.operation: fault for fault in faults}


class FaultInjectingErpReader:
    """Wraps an ``ErpReader`` and raises the configured failures before delegating."""

    def __init__(self, inner: ErpReader, faults: dict[str, FaultSpec]) -> None:
        self._inner = inner
        self._remaining = {op: fault.remaining for op, fault in faults.items()}
        self._kinds = {op: fault.kind for op, fault in faults.items()}

    def _maybe_fail(self, operation: str) -> None:
        if operation not in self._kinds:
            return
        remaining = self._remaining[operation]
        if remaining is not None:
            if remaining <= 0:
                return
            self._remaining[operation] = remaining - 1
        error: IntegrationError = (
            IntegrationTimeoutError(operation)
            if self._kinds[operation] == "timeout"
            else IntegrationUnavailableError(operation)
        )
        raise error

    async def find_invoices_by_reference(self, reference: str) -> list[Invoice]:
        self._maybe_fail("find_invoices_by_reference")
        return await self._inner.find_invoices_by_reference(reference)

    async def search_invoices(
        self,
        *,
        supplier_code: str | None = None,
        status: InvoiceStatus | None = None,
        limit: int = 10,
    ) -> list[Invoice]:
        self._maybe_fail("search_invoices")
        return await self._inner.search_invoices(
            supplier_code=supplier_code, status=status, limit=limit
        )

    async def list_supplier_invoices(self, supplier_id: int) -> list[Invoice]:
        self._maybe_fail("list_supplier_invoices")
        return await self._inner.list_supplier_invoices(supplier_id)

    async def get_purchase_order(self, order_id: int) -> PurchaseOrder | None:
        self._maybe_fail("get_purchase_order")
        return await self._inner.get_purchase_order(order_id)

    async def get_purchase_order_by_number(self, number: str) -> PurchaseOrder | None:
        self._maybe_fail("get_purchase_order_by_number")
        return await self._inner.get_purchase_order_by_number(number)

    async def list_open_purchase_orders(self, supplier_id: int) -> list[PurchaseOrder]:
        self._maybe_fail("list_open_purchase_orders")
        return await self._inner.list_open_purchase_orders(supplier_id)

    async def get_receipts_for_order(self, order_id: int) -> list[GoodsReceipt]:
        self._maybe_fail("get_receipts_for_order")
        return await self._inner.get_receipts_for_order(order_id)

    async def get_supplier(self, supplier_id: int) -> Supplier | None:
        self._maybe_fail("get_supplier")
        return await self._inner.get_supplier(supplier_id)

    async def get_supplier_by_code(self, code: str) -> Supplier | None:
        self._maybe_fail("get_supplier_by_code")
        return await self._inner.get_supplier_by_code(code)

    async def get_contract(self, supplier_id: int, on: date) -> Contract | None:
        self._maybe_fail("get_contract")
        return await self._inner.get_contract(supplier_id, on)
