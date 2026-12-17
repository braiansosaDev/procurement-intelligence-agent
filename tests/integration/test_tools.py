import json
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.agent.tools import READ_TOOL_NAMES, build_read_tools
from app.application.reconciliation_service import ReconciliationService
from app.domain.errors import AmbiguousInvoiceReferenceError, ResourceNotFoundError
from app.infrastructure.db.erp_repository import SqlErpRepository
from app.infrastructure.policy_store import PolicyStore


@pytest.fixture
def tools(seeded_session_factory):
    erp = SqlErpRepository(seeded_session_factory)
    built = build_read_tools(
        erp=erp,
        reconciliation=ReconciliationService(erp),
        policies=PolicyStore.from_directory(Path("data/policies")),
        today=lambda: date(2026, 12, 17),
    )
    return {tool.name: tool for tool in built}


async def test_reconcile_tool_returns_jsonable_result_and_evidence(tools):
    out = await tools["reconcile_invoice"].ainvoke({"reference": "FC-00482"})
    assert out["data"]["status"] == "discrepant"
    assert out["data"]["discrepancies"][0]["difference"] == "600000.00"
    assert {"invoice:FC-00482", "po:OC-1001", "receipt:REC-2001"} <= set(out["evidence_refs"])
    json.dumps(out)  # serializable


async def test_get_invoice_has_total_and_refs(tools):
    out = await tools["get_invoice"].ainvoke({"reference": "fc 482"})
    assert out["data"]["total"] == "12600000.00"
    assert out["evidence_refs"] == ["invoice:FC-00482", "supplier:SUP-001", "po:OC-1001"]


async def test_contract_tool_respects_today(tools):
    out = await tools["get_supplier_contract"].ainvoke({"supplier_code": "SUP-004"})
    assert out["data"]["contract"] is None
    out = await tools["get_supplier_contract"].ainvoke({"supplier_code": "SUP-001"})
    assert "adenda" in out["data"]["contract"]["pricing_terms"]


async def test_policy_tool_refs(tools):
    out = await tools["search_internal_policies"].ainvoke({"query": "cantidad recibida"})
    assert out["evidence_refs"][0].startswith("policy:POL-002#")


async def test_domain_errors_propagate(tools):
    with pytest.raises(AmbiguousInvoiceReferenceError):
        await tools["get_invoice"].ainvoke({"reference": "FC700"})
    with pytest.raises(ResourceNotFoundError):
        await tools["get_purchase_order"].ainvoke({"number": "OC-9999"})


async def test_argument_bounds_are_validated(tools):
    with pytest.raises(ValidationError):
        await tools["search_invoices"].ainvoke({"limit": 500})


def test_tool_names_and_order(tools):
    assert tuple(tools) == READ_TOOL_NAMES


async def test_purchase_order_includes_supplier_code(tools):
    out = await tools["get_purchase_order"].ainvoke({"number": "OC-1001"})
    assert out["data"]["supplier_code"] == "SUP-001"
    assert "supplier:SUP-001" in out["evidence_refs"] and "po:OC-1001" in out["evidence_refs"]
