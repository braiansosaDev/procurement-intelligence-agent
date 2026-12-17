"""Numeric grounding: amounts and percentages in the answer must come from tool results."""

import json
import re
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from app.domain.money import to_money

_AMOUNT_RE = re.compile(r"(?:ARS|\$)\s?(-?\d[\d.,]*\d|\d)")
_PERCENT_RE = re.compile(r"(-?\d[\d.,]*)\s?%")
_PLAIN_NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")


def parse_es_number(token: str) -> Decimal:
    """Parse ``600.000``, ``600.000,00``, ``600,000.00`` or ``5.00`` into a 2-decimal value."""
    if "," in token and "." in token:
        decimal_sep = "," if token.rfind(",") > token.rfind(".") else "."
        thousands_sep = "." if decimal_sep == "," else ","
        normalized = token.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif "," in token:
        normalized = token.replace(",", ".")
    elif token.count(".") == 1 and 1 <= len(token.split(".")[1]) <= 2:
        normalized = token
    else:
        normalized = token.replace(".", "")
    return to_money(Decimal(normalized))


def claimed_figures(text: str) -> list[tuple[str, Decimal]]:
    """Amounts (``ARS``/``$``) and percentages in ``text``: original token and value."""
    found = [(m.start(), m.group(0), m.group(1)) for m in _AMOUNT_RE.finditer(text)]
    found += [(m.start(), m.group(0), m.group(1)) for m in _PERCENT_RE.finditer(text)]
    return [(token, parse_es_number(number)) for _, token, number in sorted(found)]


def _collect(value: Any, into: set[Decimal]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        into.add(to_money(value))
    elif isinstance(value, str):
        if _PLAIN_NUMBER_RE.fullmatch(value):
            into.add(to_money(value))
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, into)
    elif isinstance(value, list):
        for item in value:
            _collect(item, into)


def known_figures(tool_contents: Iterable[str]) -> set[Decimal]:
    """Every numeric value present in the JSON payloads returned by tools."""
    figures: set[Decimal] = set()
    for content in tool_contents:
        try:
            _collect(json.loads(content), figures)
        except json.JSONDecodeError:
            continue
    return figures


def ungrounded_figures(answer: str, tool_contents: Iterable[str]) -> list[str]:
    known = known_figures(tool_contents)
    return [
        token
        for token, value in claimed_figures(answer)
        if value not in known and abs(value) not in known
    ]
