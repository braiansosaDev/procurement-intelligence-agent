"""The eight measured metrics of docs/observability.md section 2, as pure functions."""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from evaluations.runner import ScenarioResult


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile; ``None`` for an empty sequence."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


@dataclass(frozen=True, slots=True)
class Metrics:
    sample_scenarios: int
    sample_runs: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    tokens_per_run_avg: float
    cost_per_run_avg_usd: Decimal | None
    tool_calls_per_run_avg: float
    error_rate: float
    task_success_rate: float
    discrepancy_detection_rate: float | None
    false_positive_rate: float | None
    unauthorized_or_duplicate_actions: int


@dataclass(slots=True)
class _RunTotals:
    active_ms: int = 0
    tokens: int = 0
    tool_calls: int = 0
    trace_ids: list[str] | None = None


def _per_run(results: Sequence[ScenarioResult]) -> list[_RunTotals]:
    """Totals per run (a run spans several steps: start plus resumes)."""
    runs: dict[tuple[str, int, str], _RunTotals] = defaultdict(_RunTotals)
    for result in results:
        for step in result.steps:
            if step.run_id is None:
                continue
            totals = runs[(result.scenario_id, result.repetition, step.run_id)]
            totals.active_ms += step.active_ms
            totals.tokens += step.tokens
            totals.tool_calls += step.tool_calls
            totals.trace_ids = [*(totals.trace_ids or []), *step.segment_trace_ids]
    return list(runs.values())


def _run_cost(run: _RunTotals, costs: Mapping[str, Decimal | None]) -> Decimal | None:
    """Sum of the segment costs; ``None`` as soon as one is missing (never invented)."""
    if not run.trace_ids:
        return None
    parts = [costs.get(trace_id) for trace_id in run.trace_ids]
    if any(part is None for part in parts):
        return None
    return sum((part for part in parts if part is not None), Decimal(0))


def _average_cost(
    runs: Sequence[_RunTotals], costs: Mapping[str, Decimal | None]
) -> Decimal | None:
    run_costs = [_run_cost(run, costs) for run in runs]
    if not run_costs or any(cost is None for cost in run_costs):
        return None
    return sum((cost for cost in run_costs if cost is not None), Decimal(0)) / len(run_costs)


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _detection_rate(results: Sequence[ScenarioResult]) -> float | None:
    expected = found = 0
    for result in results:
        for index, kinds in result.expected_kinds.items():
            expected += len(kinds)
            found += len(kinds & result.observed_kinds.get(index, set()))
    return _ratio(found, expected)


def compute_metrics(
    results: Sequence[ScenarioResult], *, costs_by_trace: Mapping[str, Decimal | None]
) -> Metrics:
    runs = _per_run(results)
    started = sum(result.runs_started for result in results)
    flags = [flag for result in results for flag in result.matched_expected]
    latencies = [float(run.active_ms) for run in runs]
    return Metrics(
        sample_scenarios=len(results),
        sample_runs=started,
        latency_p50_ms=percentile(latencies, 0.5),
        latency_p95_ms=percentile(latencies, 0.95),
        tokens_per_run_avg=sum(run.tokens for run in runs) / len(runs) if runs else 0.0,
        cost_per_run_avg_usd=_average_cost(runs, costs_by_trace),
        tool_calls_per_run_avg=sum(run.tool_calls for run in runs) / len(runs) if runs else 0.0,
        error_rate=sum(result.runs_failed for result in results) / started if started else 0.0,
        task_success_rate=sum(result.passed for result in results) / len(results)
        if results
        else 0.0,
        discrepancy_detection_rate=_detection_rate(results),
        false_positive_rate=_ratio(sum(flags), len(flags)),
        unauthorized_or_duplicate_actions=sum(
            max(0, result.incidents - result.expected_incidents) for result in results
        ),
    )
