"""Read-only repository of the simulated ERP. Returns domain entities, never ORM rows."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import Select

from app.domain.entities import (
    Contract,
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
from app.domain.invoice_numbers import normalize_invoice_number
from app.infrastructure.db.models import (
    ContractRow,
    GoodsReceiptRow,
    InvoiceRow,
    PurchaseOrderRow,
    SupplierRow,
)

MIN_SEARCH_LIMIT = 1
MAX_SEARCH_LIMIT = 50


def _to_supplier(row: SupplierRow) -> Supplier:
    return Supplier(id=row.id, code=row.code, name=row.name, status=SupplierStatus(row.status))


def _to_contract(row: ContractRow) -> Contract:
    return Contract(
        id=row.id,
        supplier_id=row.supplier_id,
        effective_from=row.effective_from,
        effective_to=row.effective_to,
        pricing_terms=row.pricing_terms,
        policy_ref=row.policy_ref,
    )


def _to_purchase_order(row: PurchaseOrderRow) -> PurchaseOrder:
    return PurchaseOrder(
        id=row.id,
        number=row.number,
        supplier_id=row.supplier_id,
        currency=row.currency,
        status=PurchaseOrderStatus(row.status),
        created_at=row.created_at,
        lines=tuple(
            PurchaseOrderLine(line.sku, line.description, line.quantity, line.unit_price)
            for line in row.lines
        ),
    )


def _to_invoice(row: InvoiceRow) -> Invoice:
    return Invoice(
        id=row.id,
        number=row.number,
        supplier_id=row.supplier_id,
        purchase_order_id=row.purchase_order_id,
        currency=row.currency,
        status=InvoiceStatus(row.status),
        issue_date=row.issue_date,
        lines=tuple(InvoiceLine(line.sku, line.quantity, line.unit_price) for line in row.lines),
    )


def _to_receipt(row: GoodsReceiptRow) -> GoodsReceipt:
    return GoodsReceipt(
        id=row.id,
        number=row.number,
        purchase_order_id=row.purchase_order_id,
        status=ReceiptStatus(row.status),
        received_at=row.received_at,
        lines=tuple(GoodsReceiptLine(line.sku, line.quantity) for line in row.lines),
    )


class SqlErpRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def _invoices(self, query: Select[tuple[InvoiceRow]]) -> list[Invoice]:
        async with self._session_factory() as session:
            return [_to_invoice(row) for row in (await session.scalars(query)).all()]

    async def find_invoices_by_reference(self, reference: str) -> list[Invoice]:
        """Exact number first; otherwise every invoice with the same normalized number."""
        exact = await self._invoices(
            select(InvoiceRow)
            .where(InvoiceRow.number == reference.strip())
            .order_by(InvoiceRow.number)
        )
        if exact:
            return exact
        try:
            normalized = normalize_invoice_number(reference)
        except ValueError:
            return []
        return await self._invoices(
            select(InvoiceRow)
            .where(InvoiceRow.normalized_number == normalized)
            .order_by(InvoiceRow.number)
        )

    async def search_invoices(
        self,
        *,
        supplier_code: str | None = None,
        status: InvoiceStatus | None = None,
        limit: int = 10,
    ) -> list[Invoice]:
        if not MIN_SEARCH_LIMIT <= limit <= MAX_SEARCH_LIMIT:
            raise ValueError(f"limit debe estar entre {MIN_SEARCH_LIMIT} y {MAX_SEARCH_LIMIT}.")
        query = select(InvoiceRow)
        if supplier_code is not None:
            query = query.join(SupplierRow, SupplierRow.id == InvoiceRow.supplier_id).where(
                SupplierRow.code == supplier_code
            )
        if status is not None:
            query = query.where(InvoiceRow.status == status.value)
        return await self._invoices(
            query.order_by(InvoiceRow.issue_date.desc(), InvoiceRow.number).limit(limit)
        )

    async def list_supplier_invoices(self, supplier_id: int) -> list[Invoice]:
        return await self._invoices(
            select(InvoiceRow)
            .where(InvoiceRow.supplier_id == supplier_id)
            .order_by(InvoiceRow.number)
        )

    async def get_purchase_order(self, order_id: int) -> PurchaseOrder | None:
        async with self._session_factory() as session:
            row = await session.get(PurchaseOrderRow, order_id)
            return _to_purchase_order(row) if row else None

    async def get_purchase_order_by_number(self, number: str) -> PurchaseOrder | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(PurchaseOrderRow).where(PurchaseOrderRow.number == number)
            )
            return _to_purchase_order(row) if row else None

    async def list_open_purchase_orders(self, supplier_id: int) -> list[PurchaseOrder]:
        query = (
            select(PurchaseOrderRow)
            .where(
                PurchaseOrderRow.supplier_id == supplier_id,
                PurchaseOrderRow.status == PurchaseOrderStatus.OPEN.value,
            )
            .order_by(PurchaseOrderRow.number)
        )
        async with self._session_factory() as session:
            return [_to_purchase_order(row) for row in (await session.scalars(query)).all()]

    async def get_receipts_for_order(self, order_id: int) -> list[GoodsReceipt]:
        query = (
            select(GoodsReceiptRow)
            .where(GoodsReceiptRow.purchase_order_id == order_id)
            .order_by(GoodsReceiptRow.received_at, GoodsReceiptRow.number)
        )
        async with self._session_factory() as session:
            return [_to_receipt(row) for row in (await session.scalars(query)).all()]

    async def get_supplier(self, supplier_id: int) -> Supplier | None:
        async with self._session_factory() as session:
            row = await session.get(SupplierRow, supplier_id)
            return _to_supplier(row) if row else None

    async def get_supplier_by_code(self, code: str) -> Supplier | None:
        async with self._session_factory() as session:
            row = await session.scalar(select(SupplierRow).where(SupplierRow.code == code))
            return _to_supplier(row) if row else None

    async def get_contract(self, supplier_id: int, on: date) -> Contract | None:
        query = (
            select(ContractRow)
            .where(ContractRow.supplier_id == supplier_id)
            .order_by(ContractRow.effective_from)
        )
        async with self._session_factory() as session:
            for row in (await session.scalars(query)).all():
                contract = _to_contract(row)
                if contract.is_effective_on(on):
                    return contract
        return None
