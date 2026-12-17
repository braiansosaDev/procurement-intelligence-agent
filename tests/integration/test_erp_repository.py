from datetime import date
from decimal import Decimal

import pytest

from app.domain.entities import InvoiceLine, InvoiceStatus, ReceiptStatus, SupplierStatus
from app.infrastructure.db.erp_repository import SqlErpRepository


@pytest.fixture
def repo(seeded_session_factory):
    return SqlErpRepository(seeded_session_factory)


async def test_find_by_exact_number(repo):
    [inv] = await repo.find_invoices_by_reference("FC-00482")
    assert inv.lines == (InvoiceLine("NB-14", 20, Decimal("630000.00")),)


@pytest.mark.parametrize("ref", ["fc 482", "FC00482", " FC-482 "])
async def test_find_by_differently_written_reference(repo, ref):
    assert [i.number for i in await repo.find_invoices_by_reference(ref)] == ["FC-00482"]


async def test_find_ambiguous_and_missing(repo):
    assert [i.number for i in await repo.find_invoices_by_reference("FC700")] == [
        "FC 700",
        "FC-00700",
        "FC-0700",
    ]
    assert [i.number for i in await repo.find_invoices_by_reference("FC-0700")] == ["FC-0700"]
    assert await repo.find_invoices_by_reference("FC-99999") == []
    assert await repo.find_invoices_by_reference("--") == []


async def test_search_invoices(repo):
    assert {i.number for i in await repo.search_invoices(supplier_code="SUP-005")} == {
        "FC-00511",
        "FC-00930",
        "FC-00931",
    }
    assert {i.number for i in await repo.search_invoices(status=InvoiceStatus.BLOCKED)} == {
        "FC-00482",
        "FC-00511",
        "FC 700",
        "FC-00820",
        "FC-00905",
        "FC-00931",
    }
    assert len(await repo.search_invoices(limit=2)) == 2
    with pytest.raises(ValueError):
        await repo.search_invoices(limit=0)
    with pytest.raises(ValueError):
        await repo.search_invoices(limit=51)


async def test_search_invoices_orders_by_issue_date_desc(repo):
    invoices = await repo.search_invoices(limit=50)
    keys = [(i.issue_date, i.number) for i in invoices]
    assert [k[0] for k in keys] == sorted((k[0] for k in keys), reverse=True)


async def test_list_supplier_invoices(repo):
    assert {i.number for i in await repo.list_supplier_invoices(2)} == {
        "FC-00700",
        "FC 700",
        "FC-01003",
        "FC-01004",
        "FC-01009",
        "FC-01010",
    }


async def test_orders_receipts_suppliers_contracts(repo):
    assert [r.status for r in await repo.get_receipts_for_order(1003)] == [
        ReceiptStatus.CONFIRMED,
        ReceiptStatus.PENDING,
    ]
    assert [o.number for o in await repo.list_open_purchase_orders(4)] == [
        "OC-1006",
        "OC-1007",
        "OC-1012",
        "OC-1015",
    ]
    assert (await repo.get_supplier_by_code("SUP-003")).status is SupplierStatus.BLOCKED
    assert (await repo.get_supplier(1)).code == "SUP-001"
    assert await repo.get_supplier(99) is None
    assert await repo.get_supplier_by_code("SUP-999") is None
    assert await repo.get_contract(4, date(2026, 12, 17)) is None
    assert (await repo.get_contract(1, date(2026, 12, 17))).supplier_id == 1
    assert await repo.get_purchase_order(9999) is None
    order = await repo.get_purchase_order_by_number("OC-1008")
    assert [line.sku for line in order.lines] == ["AP-WIFI", "CAB-CAT6"]
