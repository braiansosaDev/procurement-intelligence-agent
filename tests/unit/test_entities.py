from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from app.domain.entities import Contract, Supplier, SupplierStatus


def make_contract(effective_to: date | None) -> Contract:
    return Contract(
        id=1,
        supplier_id=1,
        effective_from=date(2026, 1, 1),
        effective_to=effective_to,
        pricing_terms="Precio fijo.",
        policy_ref="POL-002",
    )


def test_contract_effective_range_is_inclusive():
    contract = make_contract(date(2026, 12, 31))
    assert contract.is_effective_on(date(2026, 1, 1))
    assert contract.is_effective_on(date(2026, 12, 31))
    assert not contract.is_effective_on(date(2027, 1, 1))
    assert not contract.is_effective_on(date(2025, 12, 31))


def test_contract_without_end_never_expires():
    assert make_contract(None).is_effective_on(date(2030, 1, 1))


def test_entities_are_immutable():
    supplier = Supplier(id=1, code="SUP-001", name="X", status=SupplierStatus.ACTIVE)
    with pytest.raises(FrozenInstanceError):
        supplier.name = "Y"  # type: ignore[misc]
