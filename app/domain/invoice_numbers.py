"""Invoice number normalization (POL-003): case, separators and leading zeros are ignored."""

import re


def normalize_invoice_number(number: str) -> str:
    """Split into letter and digit groups, drop separators and leading zeros of digit groups."""
    tokens = re.findall(r"[A-Z]+|\d+", number.upper())
    if not tokens:
        raise ValueError("El número de factura está vacío.")
    return "-".join(str(int(t)) if t.isdigit() else t for t in tokens)
