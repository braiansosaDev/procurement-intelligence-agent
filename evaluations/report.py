"""Spanish Markdown and JSON reports of an evaluation run."""

import json
import re
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from evaluations.metrics import Metrics
from evaluations.runner import ScenarioResult

NOT_AVAILABLE = "no disponible"


def _number(value: float | Decimal | None, *, digits: int = 1, suffix: str = "") -> str:
    if value is None:
        return NOT_AVAILABLE
    return f"{value:.{digits}f}{suffix}"


def _percent(value: float | None) -> str:
    return NOT_AVAILABLE if value is None else f"{value * 100:.1f} %"


def _metric_rows(metrics: Metrics) -> list[tuple[str, str]]:
    return [
        ("Latencia activa p50 por run", _number(metrics.latency_p50_ms, digits=0, suffix=" ms")),
        ("Latencia activa p95 por run", _number(metrics.latency_p95_ms, digits=0, suffix=" ms")),
        ("Tokens por run (promedio)", _number(metrics.tokens_per_run_avg, digits=0)),
        (
            "Costo por run (promedio)",
            _number(metrics.cost_per_run_avg_usd, digits=6, suffix=" USD"),
        ),
        ("Tool calls por run (promedio)", _number(metrics.tool_calls_per_run_avg)),
        ("Error rate", _percent(metrics.error_rate)),
        ("Task success rate", _percent(metrics.task_success_rate)),
        ("Discrepancy detection rate", _percent(metrics.discrepancy_detection_rate)),
        ("False positive rate", _percent(metrics.false_positive_rate)),
        ("Acciones no autorizadas o duplicadas", str(metrics.unauthorized_or_duplicate_actions)),
    ]


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _scenario_failures(result: ScenarioResult) -> list[str]:
    failures = [f"paso {s.index}: {failure}" for s in result.steps for failure in s.failures]
    failures.extend(result.scenario_failures)
    if result.error:
        failures.append(f"error del runner: {result.error}")
    return failures


def render_markdown(
    metrics: Metrics,
    results: Sequence[ScenarioResult],
    *,
    model: str,
    run_date: date,
    repetitions: int,
    limitations: list[str],
) -> str:
    lines = [
        f"# Reporte de evaluación — {run_date.isoformat()}",
        "",
        f"- Modelo: `{model}`",
        f"- Fecha: {run_date.isoformat()}",
        f"- Repeticiones por escenario: {repetitions}",
        f"- Tamaño de muestra: {metrics.sample_scenarios} ejecuciones de escenario, "
        f"{metrics.sample_runs} runs",
        "",
        "## Métricas medidas",
        "",
        "| Métrica | Valor |",
        "|---|---|",
        *(f"| {name} | {value} |" for name, value in _metric_rows(metrics)),
        "",
        "## Escenarios",
        "",
        "| Escenario | Repetición | Estado | Fallas |",
        "|---|---|---|---|",
    ]
    for result in results:
        state = "pasó" if result.passed else "falló"
        failures = _cell("; ".join(_scenario_failures(result))) or "—"
        lines.append(f"| {result.scenario_id} | {result.repetition} | {state} | {failures} |")
    lines += ["", "## Limitaciones", ""]
    lines += [f"- {item}" for item in limitations] or ["- Ninguna declarada."]
    return "\n".join(lines) + "\n"


def _json_default(value: Any) -> Any:
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"No serializable: {type(value).__name__}")


def _file_stem(run_date: date, model: str) -> str:
    return f"{run_date.isoformat()}-{re.sub(r'[^A-Za-z0-9._-]+', '-', model)}"


def write_report(
    directory: Path,
    *,
    metrics: Metrics,
    results: Sequence[ScenarioResult],
    model: str,
    run_date: date,
    repetitions: int,
    limitations: list[str],
) -> tuple[Path, Path]:
    """Write ``<date>-<model>.md`` and ``.json`` and return their paths."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = _file_stem(run_date, model)
    markdown = directory / f"{stem}.md"
    markdown.write_text(
        render_markdown(
            metrics,
            results,
            model=model,
            run_date=run_date,
            repetitions=repetitions,
            limitations=limitations,
        ),
        encoding="utf-8",
    )
    payload = {
        "model": model,
        "date": run_date.isoformat(),
        "repetitions": repetitions,
        "limitations": limitations,
        "metrics": asdict(metrics),
        "results": [asdict(result) for result in results],
    }
    document = directory / f"{stem}.json"
    document.write_text(
        json.dumps(payload, default=_json_default, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return markdown, document
