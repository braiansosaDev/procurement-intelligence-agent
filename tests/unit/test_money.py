from decimal import Decimal

import pytest

from app.domain.money import format_ars, percentage, to_money


def test_to_money_quantizes_half_up():
    assert to_money("600000") == Decimal("600000.00")
    assert to_money(Decimal("1.005")) == Decimal("1.01")
    assert to_money(7) == Decimal("7.00")


def test_to_money_rejects_float_and_garbage():
    with pytest.raises(TypeError):
        to_money(0.1)
    with pytest.raises(ValueError):
        to_money("abc")


def test_percentage():
    assert percentage(Decimal("600000"), Decimal("12000000")) == Decimal("5.00")
    assert percentage(Decimal("1"), Decimal("3")) == Decimal("33.33")
    with pytest.raises(ValueError):
        percentage(Decimal("1"), Decimal("0"))


def test_format_ars():
    assert format_ars(Decimal("12600000")) == "ARS 12.600.000,00"
    assert format_ars(Decimal("-600000.5")) == "ARS -600.000,50"
    assert format_ars(Decimal("0")) == "ARS 0,00"
