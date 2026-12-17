from decimal import Decimal
from types import SimpleNamespace

from evaluations.langfuse_sync import fetch_costs, measured_costs, post_scores
from evaluations.runner import ScenarioResult, StepResult


class FakeLangfuse:
    """Records scores and serves the generations scripted per trace and attempt."""

    def __init__(self, generations=None, error=None):
        self.scores: list[dict] = []
        self.flushed = 0
        self.calls: list[dict] = []
        self._generations = generations or {}
        self._error = error
        self.api = SimpleNamespace(observations=SimpleNamespace(get_many=self._get_many))

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        self.flushed += 1

    def _get_many(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        attempts = self._generations.get(kwargs["trace_id"], [[]])
        done = sum(c["trace_id"] == kwargs["trace_id"] for c in self.calls)
        data = attempts[min(done, len(attempts)) - 1]
        return SimpleNamespace(data=[SimpleNamespace(model_dump=lambda d=d: d) for d in data])


def step(index, trace, failures=()):
    return StepResult(
        index=index,
        kind="message",
        actor="analyst",
        http_status=201,
        run_id="r",
        status="completed",
        outcome_type="answer",
        failures=list(failures),
        segment_trace_ids=[trace],
    )


def scenario_result(steps, passed=True):
    return ScenarioResult(
        scenario_id="E01",
        repetition=2,
        passed=passed,
        steps=steps,
        runs_started=1,
        runs_failed=0,
        incidents=0,
        expected_incidents=0,
        expected_kinds={},
        observed_kinds={},
        matched_expected=[],
    )


def test_scores_per_step_and_scenario():
    fake = FakeLangfuse()
    results = [scenario_result([step(1, "t1"), step(2, "t2", ["HTTP 500"])], passed=False)]
    assert post_scores(fake, results) == 3 and fake.flushed == 1
    assert [s["name"] for s in fake.scores] == [
        "eval.step_passed",
        "eval.step_passed",
        "eval.scenario_passed",
    ]
    assert all(s["data_type"] == "BOOLEAN" for s in fake.scores)
    first, second, final = fake.scores
    assert (first["value"], first["comment"], first["trace_id"]) == (1, "ok", "t1")
    assert (second["value"], second["comment"]) == (0, "HTTP 500")
    assert final["trace_id"] == "t2" and final["value"] == 0
    assert final["metadata"] == {"scenario": "E01", "repetition": "2"}


def test_scenarios_without_traces_send_nothing_but_still_flush():
    fake = FakeLangfuse()
    assert post_scores(fake, [scenario_result([])]) == 0
    assert fake.flushed == 1


def test_costs_wait_for_ingestion():
    fake = FakeLangfuse(
        generations={
            "t1": [[], [{"cost_details": {"total": 0.002}}, {"cost_details": {"total": 0.001}}]]
        }
    )
    waits: list[float] = []
    costs = fetch_costs(fake, ["t1"], sleep=waits.append)
    assert costs == {"t1": Decimal("0.003")} and waits == [5.0]
    assert fake.calls[0]["type"] == "GENERATION" and fake.calls[0]["fields"] == "core,usage"


def test_costs_give_up_as_none():
    fake = FakeLangfuse()
    waits: list[float] = []
    assert fetch_costs(fake, ["t1"], sleep=waits.append) == {"t1": None}
    assert len(fake.calls) == 6 and len(waits) == 5


def test_missing_cost_details_stay_none_instead_of_zero():
    fake = FakeLangfuse(generations={"t1": [[{"cost_details": {}}]]})
    assert fetch_costs(fake, ["t1"], attempts=2, sleep=lambda _: None) == {"t1": None}


def test_client_errors_become_none():
    fake = FakeLangfuse(error=RuntimeError("langfuse down"))
    assert fetch_costs(fake, ["t1", "t2"], sleep=lambda _: None) == {"t1": None, "t2": None}


def test_segments_without_llm_calls_cost_zero_without_querying_langfuse():
    # An approval or rejection resume executes no LLM call: its trace has no generations,
    # so its cost is a known zero, not "not available".
    llm_step = step(1, "t1")
    llm_step.tokens = 120
    approval = step(2, "t2")  # tokens == 0
    fake = FakeLangfuse(generations={"t1": [[{"cost_details": {"total": 0.004}}]]})
    costs = measured_costs(fake, [scenario_result([llm_step, approval])], sleep=lambda _: None)
    assert costs == {"t1": Decimal("0.004"), "t2": Decimal("0")}
    assert [c["trace_id"] for c in fake.calls] == ["t1"]
