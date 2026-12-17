"""Scores sent to Langfuse and measured costs read back from it (D52)."""

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from typing import Any

from evaluations.runner import ScenarioResult

logger = logging.getLogger(__name__)


def post_scores(client: Any, results: Sequence[ScenarioResult]) -> int:
    """Send step and scenario scores to the traces of each segment; returns how many."""
    sent = 0
    for result in results:
        metadata = {"scenario": result.scenario_id, "repetition": str(result.repetition)}
        last_trace: str | None = None
        for step in result.steps:
            for trace_id in step.segment_trace_ids:
                client.create_score(
                    name="eval.step_passed",
                    value=0 if step.failures else 1,
                    trace_id=trace_id,
                    data_type="BOOLEAN",
                    comment="; ".join(step.failures) or "ok",
                    metadata={**metadata, "step": str(step.index)},
                )
                sent += 1
                last_trace = trace_id
        if last_trace is not None:
            client.create_score(
                name="eval.scenario_passed",
                value=1 if result.passed else 0,
                trace_id=last_trace,
                data_type="BOOLEAN",
                metadata=metadata,
            )
            sent += 1
    client.flush()
    return sent


def _generation_costs(client: Any, trace_id: str) -> list[Decimal | None]:
    response = client.api.observations.get_many(
        trace_id=trace_id, type="GENERATION", fields="core,usage", limit=100
    )
    costs: list[Decimal | None] = []
    for item in response.data:
        data = item.model_dump() if hasattr(item, "model_dump") else item
        total = (data.get("cost_details") or {}).get("total")
        costs.append(Decimal(str(total)) if total is not None else None)
    return costs


def _trace_cost(
    client: Any, trace_id: str, attempts: int, delay_seconds: float, sleep: Callable[[float], None]
) -> Decimal | None:
    for attempt in range(attempts):
        try:
            costs = _generation_costs(client, trace_id)
        except Exception:  # Langfuse trouble must not break the evaluation
            logger.warning("No se pudo leer el costo de la traza %s", trace_id, exc_info=True)
            return None
        if costs and all(cost is not None for cost in costs):
            return sum((cost for cost in costs if cost is not None), Decimal(0))
        if attempt < attempts - 1:  # generations (or their cost) are not ingested yet
            sleep(delay_seconds)
    return None


def fetch_costs(
    client: Any,
    trace_ids: Iterable[str],
    *,
    attempts: int = 6,
    delay_seconds: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Decimal | None]:
    """Cost per trace as calculated by Langfuse; ``None`` when it never arrived."""
    return {
        trace_id: _trace_cost(client, trace_id, attempts, delay_seconds, sleep)
        for trace_id in dict.fromkeys(trace_ids)
    }


def measured_costs(
    client: Any,
    results: Sequence[ScenarioResult],
    *,
    attempts: int = 6,
    delay_seconds: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Decimal | None]:
    """Cost of every segment trace of the results.

    A segment that made no LLM call (zero tokens measured locally, e.g. an approval or a
    rejection resume) has no generations in Langfuse: its cost is a known zero and Langfuse
    is not queried for it. The rest comes from ``fetch_costs``.
    """
    llm_free = {
        trace
        for result in results
        for step in result.steps
        if step.tokens == 0
        for trace in step.segment_trace_ids
    }
    with_llm = [
        trace
        for result in results
        for step in result.steps
        if step.tokens > 0
        for trace in step.segment_trace_ids
    ]
    costs: dict[str, Decimal | None] = dict.fromkeys(llm_free - set(with_llm), Decimal("0"))
    costs.update(
        fetch_costs(client, with_llm, attempts=attempts, delay_seconds=delay_seconds, sleep=sleep)
    )
    return costs
