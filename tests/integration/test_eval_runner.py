from pathlib import Path

from app.config import Settings
from evaluations.dataset import load_scenarios
from evaluations.runner import run_scenario
from tests.support.agent import propose_482, reconcile_482, submit_482
from tests.support.scripted_model import FailingChatModel, ScriptedChatModel

SETTINGS = Settings(_env_file=None, data_dir=Path("data"))


def scenario_by_id(scenario_id: str):
    return next(s for s in load_scenarios() if s.id == scenario_id)


def e12_model() -> ScriptedChatModel:
    return ScriptedChatModel(script=[reconcile_482(), submit_482(), reconcile_482(), propose_482()])


async def test_runner_executes_hitl_scenario_offline(tmp_path):
    result = await run_scenario(
        scenario_by_id("E12"), settings=SETTINGS, work_dir=tmp_path, model=e12_model()
    )
    assert result.passed, [s.failures for s in result.steps]
    assert result.incidents == 1 and [s.http_status for s in result.steps] == [201, 201, 200, 409]
    assert result.steps[0].tool_calls == 1 and result.steps[0].active_ms >= 0
    assert result.runs_started == 2 and result.runs_failed == 0
    assert (
        result.expected_kinds[1]
        == result.observed_kinds[1]
        == {
            "price_mismatch",
            "quantity_not_received",
        }
    )
    assert result.steps[0].segment_trace_ids == []  # Langfuse is disabled offline


async def test_runner_isolates_repetitions(tmp_path):
    scenario = scenario_by_id("E12")
    results = [
        await run_scenario(
            scenario, settings=SETTINGS, work_dir=tmp_path, repetition=n, model=e12_model()
        )
        for n in (1, 2)
    ]
    assert [r.incidents for r in results] == [1, 1] and all(r.passed for r in results)
    assert (tmp_path / "E12-1" / "business.db").exists()
    assert (tmp_path / "E12-2" / "business.db").exists()


async def test_runner_records_crash_and_continues(tmp_path):
    model = FailingChatModel(script=[], error=RuntimeError("boom"))
    result = await run_scenario(
        scenario_by_id("E02"), settings=SETTINGS, work_dir=tmp_path, model=model
    )
    assert not result.passed and result.runs_failed == 1 and result.steps[0].failures


async def test_runner_records_a_crash_of_the_runner_itself(tmp_path):
    bad = Settings(_env_file=None, data_dir=tmp_path / "missing-data")
    result = await run_scenario(
        scenario_by_id("E02"), settings=bad, work_dir=tmp_path, model=ScriptedChatModel(script=[])
    )
    assert not result.passed and result.error is not None


async def test_runner_fails_step_with_missing_interrupt(tmp_path):
    # The model answers instead of proposing: step 2 completes without an interrupt.
    model = ScriptedChatModel(script=[reconcile_482(), submit_482(), reconcile_482(), submit_482()])
    result = await run_scenario(
        scenario_by_id("E12"), settings=SETTINGS, work_dir=tmp_path, model=model
    )
    assert not result.passed and result.error is None
    assert any("interrupt pendiente" in f for f in result.steps[2].failures)
    assert result.incidents == 0
