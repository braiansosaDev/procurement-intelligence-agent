import pytest

from app.application.ports import IntegrationTimeoutError, IntegrationUnavailableError
from app.infrastructure.db.erp_repository import SqlErpRepository
from app.infrastructure.fault_injection import (
    FaultInjectingErpReader,
    FaultSpec,
    parse_fault_injection,
)


def test_parse_fault_injection():
    faults = parse_fault_injection("get_purchase_order:timeout:1, get_supplier:unavailable:always")
    assert faults["get_purchase_order"] == FaultSpec("get_purchase_order", "timeout", 1)
    assert faults["get_supplier"].remaining is None
    assert parse_fault_injection("") == {}


@pytest.mark.parametrize(
    "bad", ["nope:timeout:1", "get_supplier:boom:1", "get_supplier:timeout:0", "get_supplier"]
)
def test_parse_fault_injection_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_fault_injection(bad)


async def test_timeout_once_then_delegates(seeded_session_factory):
    reader = FaultInjectingErpReader(
        SqlErpRepository(seeded_session_factory),
        parse_fault_injection("get_purchase_order_by_number:timeout:1"),
    )
    with pytest.raises(IntegrationTimeoutError) as exc:
        await reader.get_purchase_order_by_number("OC-1001")
    assert exc.value.retryable and exc.value.operation == "get_purchase_order_by_number"
    order = await reader.get_purchase_order_by_number("OC-1001")
    assert order is not None and order.number == "OC-1001"


async def test_always_unavailable(seeded_session_factory):
    reader = FaultInjectingErpReader(
        SqlErpRepository(seeded_session_factory),
        parse_fault_injection("get_supplier_by_code:unavailable:always"),
    )
    for _ in range(3):
        with pytest.raises(IntegrationUnavailableError):
            await reader.get_supplier_by_code("SUP-001")
