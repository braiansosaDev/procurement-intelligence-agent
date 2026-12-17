from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError

from app.infrastructure.db.models import (
    InvoiceLineRow,
    PurchaseOrderLineRow,
    PurchaseOrderRow,
    SupplierRow,
)
from app.infrastructure.db.session import create_schema


def purchase_order_with_line(unit_price: Decimal | float) -> list[object]:
    supplier = SupplierRow(id=1, code="SUP-001", name="Proveedor", status="active")
    order = PurchaseOrderRow(
        id=1,
        number="OC-1",
        supplier_id=1,
        currency="ARS",
        status="open",
        created_at=date(2026, 10, 1),
        lines=[
            PurchaseOrderLineRow(
                sku="NB-14", description="Notebook", quantity=1, unit_price=unit_price
            )
        ],
    )
    return [supplier, order]


async def test_decimal_roundtrip_is_exact(session_factory):
    async with session_factory() as session:
        supplier, order = purchase_order_with_line(Decimal("0.10") + Decimal("0.20"))
        session.add(supplier)
        await session.flush()  # no ORM relationship links the two: persist the parent first
        session.add(order)
        await session.commit()
    async with session_factory() as session:
        order = await session.get(PurchaseOrderRow, 1)
        [line] = order.lines
        assert line.unit_price == Decimal("0.30")
        assert isinstance(line.unit_price, Decimal)
        raw = (
            await session.execute(text("SELECT unit_price FROM purchase_order_lines"))
        ).scalar_one()
        assert raw == "0.30"


async def test_float_amount_is_rejected(session_factory):
    async with session_factory() as session:
        supplier, order = purchase_order_with_line(0.3)
        session.add(supplier)
        await session.flush()
        session.add(order)
        with pytest.raises(StatementError):
            await session.flush()


async def test_foreign_keys_are_enforced(session_factory):
    async with session_factory() as session:
        session.add(
            InvoiceLineRow(invoice_id=999, sku="NB-14", quantity=1, unit_price=Decimal("1"))
        )
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_create_schema_is_idempotent(engine):
    await create_schema(engine)
    await create_schema(engine)
