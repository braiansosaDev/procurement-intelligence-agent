import pytest

from app.domain.invoice_numbers import normalize_invoice_number


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("FC-00482", "FC-482"),
        ("fc 482", "FC-482"),
        ("FC00482", "FC-482"),
        ("FC-00700", "FC-700"),
        ("FC 700", "FC-700"),
        ("FC-0700", "FC-700"),
        ("A-0001-00000123", "A-1-123"),
        ("A-11-23", "A-11-23"),
        ("X-000", "X-0"),
    ],
)
def test_normalize_invoice_number(raw, expected):
    assert normalize_invoice_number(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "--/"])
def test_normalize_rejects_empty(raw):
    with pytest.raises(ValueError):
        normalize_invoice_number(raw)
