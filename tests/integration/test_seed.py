import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.infrastructure.db.models import InvoiceRow
from app.infrastructure.seed import reset_demo, seed_database

FIXTURES = Path("data/fixtures")
EXPECTED = {
    "suppliers": 5,
    "contracts": 5,
    "purchase_orders": 15,
    "invoices": 20,
    "goods_receipts": 15,
}


async def fc00482_lines(session_factory):
    async with session_factory() as session:
        invoice = (
            await session.execute(select(InvoiceRow).where(InvoiceRow.number == "FC-00482"))
        ).scalar_one()
        return [(line.sku, line.quantity, line.unit_price) for line in invoice.lines]


async def test_seed_loads_expected_counts(session_factory):
    report = await seed_database(session_factory, FIXTURES)
    assert {k: report.counts[k] for k in EXPECTED} == EXPECTED
    assert report.counts["invoice_lines"] > 0
    assert report.counts["goods_receipt_lines"] > 0


async def test_seed_is_idempotent(session_factory):
    first = await seed_database(session_factory, FIXTURES)
    second = await seed_database(session_factory, FIXTURES)
    assert first == second
    assert await fc00482_lines(session_factory) == [("NB-14", 20, Decimal("630000.00"))]


async def test_reset_demo_restores_fixture_values(engine, session_factory):
    await seed_database(session_factory, FIXTURES)
    async with session_factory() as session:
        invoice = (
            await session.execute(select(InvoiceRow).where(InvoiceRow.number == "FC-00482"))
        ).scalar_one()
        invoice.lines[0].unit_price = Decimal("1.00")
        await session.commit()
    assert await fc00482_lines(session_factory) == [("NB-14", 20, Decimal("1.00"))]

    await reset_demo(engine, session_factory, FIXTURES)
    assert await fc00482_lines(session_factory) == [("NB-14", 20, Decimal("630000.00"))]


async def test_numeric_amount_in_fixture_is_rejected(session_factory, tmp_path):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    path = fixtures / "invoices.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["lines"][0]["unit_price"] = 630000.0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        await seed_database(session_factory, fixtures)


async def test_unknown_status_in_fixture_is_rejected(session_factory, tmp_path):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, fixtures)
    path = fixtures / "invoices.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["status"] = "paid"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValidationError):
        await seed_database(session_factory, fixtures)
