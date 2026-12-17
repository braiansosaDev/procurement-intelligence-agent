from decimal import Decimal

import pytest

from app.agent.grounding import parse_es_number, ungrounded_figures


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("600.000", "600000.00"),
        ("600.000,00", "600000.00"),
        ("600,000.00", "600000.00"),
        ("5,00", "5.00"),
        ("5.00", "5.00"),
        ("5", "5.00"),
        ("12.600.000", "12600000.00"),
    ],
)
def test_parse_es_number(token, value):
    assert parse_es_number(token) == Decimal(value)


def test_ungrounded_figures():
    contents = ['{"data": {"difference": "600000.00", "difference_pct": "5.00", "qty": 2}}']
    ok = "Diferencia de ARS 600.000 (5 %), y también $600.000,00 o 5.00%."
    assert ungrounded_figures(ok, contents) == []
    assert ungrounded_figures("Diferencia de ARS 650.000 (6 %).", contents) == [
        "ARS 650.000",
        "6 %",
    ]


def test_non_json_tool_content_is_ignored():
    assert ungrounded_figures("Total ARS 10", ["texto libre"]) == ["ARS 10"]
