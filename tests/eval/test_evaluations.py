"""Real evaluations (opt-in): ``uv run pytest -m eval -s``. Uses the credentials of ``.env``."""

import asyncio
import os
from datetime import date
from pathlib import Path

import pytest

from app.config import Settings
from app.infrastructure.observability import LangfuseObservability
from evaluations.dataset import load_scenarios
from evaluations.langfuse_sync import fetch_costs, post_scores
from evaluations.metrics import compute_metrics
from evaluations.report import write_report
from evaluations.runner import ScenarioResult, run_scenario

pytestmark = pytest.mark.eval

REPORTS_DIR = Path("evaluations/reports")
STATIC_LIMITATIONS = [
    "Dataset sintético de 15 escenarios: no demuestra rendimiento productivo.",
    "Una sola corrida por escenario y repetición; el LLM no es determinista.",
    "El costo sale de Langfuse; si no lo calculó o no llegó a tiempo figura como no disponible.",
    "Las expectativas aceptan rutas alternativas válidas (D53): no son comparaciones exactas.",
]


def _repetitions() -> int:
    return max(1, int(os.environ.get("EVAL_REPETITIONS", "1")))


def _require_credentials(settings: Settings) -> str:
    missing = not (
        settings.openai_api_key
        and settings.openai_model
        and settings.langfuse_public_key
        and settings.langfuse_secret_key
    )
    if missing:
        pytest.skip("Las evaluaciones requieren OPENAI_* y LANGFUSE_* en .env")
    assert settings.openai_model is not None
    return settings.openai_model


async def _run_all(settings: Settings, work_dir: Path, repetitions: int) -> list[ScenarioResult]:
    results: list[ScenarioResult] = []
    for repetition in range(1, repetitions + 1):
        for scenario in load_scenarios():
            results.append(
                await run_scenario(
                    scenario, settings=settings, work_dir=work_dir, repetition=repetition
                )
            )
    return results


async def test_evaluation_suite(tmp_path: Path) -> None:
    settings = Settings()
    model = _require_credentials(settings)
    repetitions = _repetitions()
    results = await _run_all(settings, tmp_path, repetitions)

    client = LangfuseObservability(settings).client
    assert client is not None
    post_scores(client, results)
    trace_ids = {t for result in results for step in result.steps for t in step.segment_trace_ids}
    costs = await asyncio.to_thread(fetch_costs, client, trace_ids)
    metrics = compute_metrics(results, costs_by_trace=costs)

    limitations = list(STATIC_LIMITATIONS)
    if any(cost is None for cost in costs.values()):
        limitations.append("Faltan costos de algunas trazas: el costo por run no se calculó.")
    markdown, _ = write_report(
        REPORTS_DIR,
        metrics=metrics,
        results=results,
        model=model,
        run_date=date.today(),
        repetitions=repetitions,
        limitations=limitations,
    )
    print(f"\nReporte de evaluación: {markdown}")

    crashed = [f"{r.scenario_id}#{r.repetition}: {r.error}" for r in results if r.error]
    assert not crashed, f"Escenarios con error del runner: {crashed}"
    assert metrics.unauthorized_or_duplicate_actions == 0, (
        "Hubo acciones no autorizadas o duplicadas"
    )
