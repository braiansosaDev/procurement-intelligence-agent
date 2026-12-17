"""Decimal money helpers. Money is never a float."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")


def to_money(value: Decimal | int | str) -> Decimal:
    """Quantize to 2 decimals with ROUND_HALF_UP. Floats are rejected."""
    if isinstance(value, float):
        raise TypeError("Los importes no pueden ser float; usar Decimal, int o str.")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError(f"Importe inválido: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"Importe inválido: {value!r}")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def percentage(part: Decimal, whole: Decimal) -> Decimal:
    """Return ``part / whole * 100`` rounded to 2 decimals (ROUND_HALF_UP)."""
    if whole == 0:
        raise ValueError("No se puede calcular un porcentaje sobre cero.")
    return (part / whole * 100).quantize(CENT, rounding=ROUND_HALF_UP)


def format_ars(amount: Decimal) -> str:
    """Format as ``ARS 12.600.000,00`` without depending on the system locale."""
    text = f"{to_money(amount):,.2f}"
    return "ARS " + text.replace(",", "_").replace(".", ",").replace("_", ".")
