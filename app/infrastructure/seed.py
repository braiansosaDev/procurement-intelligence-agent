"""Idempotent import of the synthetic fixtures into the business database."""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, StrictInt, TypeAdapter
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.domain.entities import (
    InvoiceStatus,
    PurchaseOrderStatus,
    ReceiptStatus,
    SupplierStatus,
)
from app.domain.invoice_numbers import normalize_invoice_number
from app.infrastructure.db.models import (
    Base,
    ContractRow,
    GoodsReceiptLineRow,
    GoodsReceiptRow,
    InvoiceLineRow,
    InvoiceRow,
    PurchaseOrderLineRow,
    PurchaseOrderRow,
    SupplierRow,
)
from app.infrastructure.db.session import create_schema, drop_schema


def _require_amount_text(value: Any) -> Any:
    """Amounts must be JSON strings: a JSON number would already have lost exactness."""
    if not isinstance(value, str):
        raise ValueError('Los importes deben escribirse como texto, p. ej. "600000.00".')
    return value


Amount = Annotated[Decimal, BeforeValidator(_require_amount_text)]


class _Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupplierFixture(_Fixture):
    id: StrictInt
    code: str
    name: str
    status: SupplierStatus


class ContractFixture(_Fixture):
    id: StrictInt
    supplier_id: StrictInt
    effective_from: date
    effective_to: date | None
    pricing_terms: str
    policy_ref: str


class PurchaseOrderLineFixture(_Fixture):
    sku: str
    description: str
    quantity: StrictInt
    unit_price: Amount


class PurchaseOrderFixture(_Fixture):
    id: StrictInt
    number: str
    supplier_id: StrictInt
    currency: str
    status: PurchaseOrderStatus
    created_at: date
    lines: list[PurchaseOrderLineFixture]


class InvoiceLineFixture(_Fixture):
    sku: str
    quantity: StrictInt
    unit_price: Amount


class InvoiceFixture(_Fixture):
    id: StrictInt
    number: str
    supplier_id: StrictInt
    purchase_order_id: StrictInt | None
    currency: str
    status: InvoiceStatus
    issue_date: date
    lines: list[InvoiceLineFixture]


class GoodsReceiptLineFixture(_Fixture):
    sku: str
    quantity: StrictInt


class GoodsReceiptFixture(_Fixture):
    id: StrictInt
    number: str
    purchase_order_id: StrictInt
    status: ReceiptStatus
    received_at: date
    lines: list[GoodsReceiptLineFixture]


@dataclass(frozen=True, slots=True)
class SeedReport:
    counts: dict[str, int]


def _load[T: BaseModel](directory: Path, name: str, model: type[T]) -> list[T]:
    raw = json.loads((directory / name).read_text(encoding="utf-8"))
    return TypeAdapter(list[model]).validate_python(raw)


async def seed_database(
    session_factory: async_sessionmaker[AsyncSession], fixtures_dir: Path
) -> SeedReport:
    """Upsert parent rows by id and rebuild their lines, all in one transaction."""
    suppliers = _load(fixtures_dir, "suppliers.json", SupplierFixture)
    contracts = _load(fixtures_dir, "contracts.json", ContractFixture)
    orders = _load(fixtures_dir, "purchase_orders.json", PurchaseOrderFixture)
    invoices = _load(fixtures_dir, "invoices.json", InvoiceFixture)
    receipts = _load(fixtures_dir, "goods_receipts.json", GoodsReceiptFixture)

    async with session_factory() as session, session.begin():
        # Lines have no stable id: drop the lines of every seeded parent and reinsert them.
        await session.execute(
            delete(PurchaseOrderLineRow).where(
                PurchaseOrderLineRow.order_id.in_([o.id for o in orders])
            )
        )
        await session.execute(
            delete(InvoiceLineRow).where(InvoiceLineRow.invoice_id.in_([i.id for i in invoices]))
        )
        await session.execute(
            delete(GoodsReceiptLineRow).where(
                GoodsReceiptLineRow.receipt_id.in_([r.id for r in receipts])
            )
        )
        for supplier in suppliers:
            await session.merge(SupplierRow(**supplier.model_dump()))
        await session.flush()
        for contract in contracts:
            await session.merge(ContractRow(**contract.model_dump()))
        for order in orders:
            await session.merge(_order_row(order))
        await session.flush()
        for invoice in invoices:
            await session.merge(_invoice_row(invoice))
        for receipt in receipts:
            await session.merge(_receipt_row(receipt))
        await session.flush()
        return SeedReport(counts=await _count_rows(session))


def _order_row(order: PurchaseOrderFixture) -> PurchaseOrderRow:
    data = order.model_dump(exclude={"lines"})
    lines = [PurchaseOrderLineRow(**line.model_dump()) for line in order.lines]
    return PurchaseOrderRow(**data, lines=lines)


def _invoice_row(invoice: InvoiceFixture) -> InvoiceRow:
    data = invoice.model_dump(exclude={"lines"})
    lines = [InvoiceLineRow(**line.model_dump()) for line in invoice.lines]
    return InvoiceRow(
        **data, normalized_number=normalize_invoice_number(invoice.number), lines=lines
    )


def _receipt_row(receipt: GoodsReceiptFixture) -> GoodsReceiptRow:
    data = receipt.model_dump(exclude={"lines"})
    lines = [GoodsReceiptLineRow(**line.model_dump()) for line in receipt.lines]
    return GoodsReceiptRow(**data, lines=lines)


async def _count_rows(session: AsyncSession) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        counts[table.name] = (
            await session.execute(select(func.count()).select_from(table))
        ).scalar_one()
    return counts


async def reset_demo(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    fixtures_dir: Path,
) -> SeedReport:
    """Drop and recreate the schema, then seed it again (opt-in destructive reset)."""
    await drop_schema(engine)
    await create_schema(engine)
    return await seed_database(session_factory, fixtures_dir)
