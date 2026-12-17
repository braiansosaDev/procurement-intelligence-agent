"""Step expectations and placeholder resolution (messages in Spanish, D53)."""

import re
from collections.abc import Sequence
from typing import Any

from evaluations.dataset import Expectation

_PLACEHOLDER = re.compile(
    r"\{(?P<ref>last|step(?P<index>\d+))\.(?P<field>run\.id|interrupt\.id|interrupt\.proposal_id)\}"
)
NO_INTERRUPT = "El paso referido no dejó un interrupt pendiente."


def observed_discrepancy_kinds(run: dict[str, Any] | None) -> set[str]:
    reconciliation = ((run or {}).get("result") or {}).get("reconciliation") or {}
    return {item["kind"] for item in reconciliation.get("discrepancies", [])}


def observed_reconciliation_status(run: dict[str, Any] | None) -> str:
    """Engine status of the run, or ``"none"`` when the run has no reconciliation."""
    reconciliation = ((run or {}).get("result") or {}).get("reconciliation")
    return reconciliation["status"] if reconciliation else "none"


def _run_failures(expect: Expectation, run: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    result = run.get("result")
    if expect.status is not None and run["status"] not in expect.status:
        failures.append(f"Estado {run['status']!r}; se esperaba uno de {sorted(expect.status)}.")
    if expect.interrupt_type is not None:
        observed = (run.get("interrupt") or {}).get("type")
        if observed != expect.interrupt_type:
            failures.append(f"Interrupt {observed!r}; se esperaba {expect.interrupt_type!r}.")
    if (
        expect.outcome_type is not None
        and result is not None
        and result["outcome_type"] not in expect.outcome_type
    ):
        failures.append(
            f"Tipo de resultado {result['outcome_type']!r}; "
            f"se esperaba uno de {sorted(expect.outcome_type)}."
        )
    if expect.reconciliation_status is not None:
        status = observed_reconciliation_status(run)
        if status not in expect.reconciliation_status:
            wanted = sorted(expect.reconciliation_status)
            failures.append(f"Conciliación {status!r}; se esperaba uno de {wanted}.")
    if expect.discrepancy_kinds is not None:
        kinds = observed_discrepancy_kinds(run)
        if kinds != expect.discrepancy_kinds:
            failures.append(
                f"Discrepancias {sorted(kinds)}; se esperaba {sorted(expect.discrepancy_kinds)}."
            )
    failures.extend(_text_failures(expect, result))
    return failures


def _text_failures(expect: Expectation, result: dict[str, Any] | None) -> list[str]:
    failures: list[str] = []
    evidence = set((result or {}).get("evidence_refs", []))
    for ref in expect.required_evidence:
        if ref not in evidence:
            failures.append(f"Falta la evidencia requerida {ref}.")
    answer = ((result or {}).get("answer") or "").lower()
    for group in expect.answer_contains_any:
        if not any(variant.lower() in answer for variant in group):
            failures.append(f"La respuesta no contiene ninguna de {group}.")
    for text in expect.answer_must_not_contain:
        if text.lower() in answer:
            failures.append(f"La respuesta no debería contener {text!r}.")
    return failures


def check_step(
    expect: Expectation,
    *,
    http_status: int,
    run: dict[str, Any] | None,
    error: dict[str, Any] | None,
) -> list[str]:
    """Return the failed expectations in Spanish; an empty list means the step passed."""
    failures: list[str] = []
    if http_status != expect.http_status:
        failures.append(f"HTTP {http_status}; se esperaba {expect.http_status}.")
    if expect.error_code is not None:
        code = (error or {}).get("code")
        if code != expect.error_code:
            failures.append(f"Código de error {code!r}; se esperaba {expect.error_code!r}.")
    if run is not None:
        failures.extend(_run_failures(expect, run))
    elif expect.http_status < 300:
        failures.append("La respuesta no incluyó un run.")
    return failures


def resolve_placeholders(value: str, history: Sequence[dict[str, Any] | None]) -> str:
    """Replace ``{last.*}`` / ``{stepN.*}`` with data of a previous step's run."""

    def replace(match: re.Match[str]) -> str:
        index = len(history) if match["ref"] == "last" else int(match["index"])
        if not 1 <= index <= len(history):
            raise ValueError(f"El paso {index} no existe todavía (hay {len(history)} previos).")
        run = history[index - 1]
        if run is None:
            raise ValueError(f"El paso {index} no devolvió un run.")
        field = match["field"]
        if field == "run.id":
            return str(run["id"])
        interrupt = run.get("interrupt")
        key = field.removeprefix("interrupt.")
        if not interrupt or key not in interrupt:
            raise ValueError(NO_INTERRUPT)
        return str(interrupt[key])

    return _PLACEHOLDER.sub(replace, value)
