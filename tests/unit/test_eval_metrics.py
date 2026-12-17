import json
from datetime import date
from decimal import Decimal

from evaluations.metrics import compute_metrics, percentile
from evaluations.report import render_markdown, write_report
from evaluations.runner import ScenarioResult, StepResult


def step(index, run_id, *, ms=100, tokens=10, tools=1, traces=(), failures=()):
    return StepResult(
        index=index,
        kind="message",
        actor="analyst",
        http_status=201,
        run_id=run_id,
        status="completed",
        outcome_type="answer",
        failures=list(failures),
        segment_trace_ids=list(traces),
        active_ms=ms,
        tokens=tokens,
        tool_calls=tools,
    )


def result(scenario_id, steps, *, repetition=1, passed=True, started=2, failed=0, **kwargs):
    defaults = {
        "incidents": 0,
        "expected_incidents": 0,
        "expected_kinds": {},
        "observed_kinds": {},
        "matched_expected": [],
    }
    return ScenarioResult(
        scenario_id=scenario_id,
        repetition=repetition,
        passed=passed,
        steps=steps,
        runs_started=started,
        runs_failed=failed,
        error=None,
        **(defaults | kwargs),
    )


# Two scenarios x two runs. A passes (detects 2 of 2 expected kinds, one matched invoice that is
# really matched); B fails (detects 1 of 2, one failed run, one unexpected incident).
SYNTHETIC_RESULTS = [
    result(
        "A",
        [step(1, "a1", ms=100, traces=["t1"]), step(2, "a2", ms=300, traces=["t1"])],
        expected_kinds={1: {"price_mismatch", "sku_not_in_po"}},
        observed_kinds={1: {"price_mismatch", "sku_not_in_po"}},
        matched_expected=[False],
    ),
    result(
        "B",
        [step(1, "b1", ms=200, traces=["t2"]), step(2, "b2", ms=400, traces=["t2"])],
        passed=False,
        failed=1,
        incidents=1,
        expected_kinds={1: {"duplicate_invoice", "supplier_blocked"}},
        observed_kinds={1: {"duplicate_invoice"}},
    ),
]


def test_percentile_nearest_rank():
    assert percentile([10, 20, 30, 40], 0.5) == 20
    assert percentile([10, 20, 30, 40], 0.95) == 40
    assert percentile([], 0.5) is None


def test_metrics_from_synthetic_results():
    m = compute_metrics(SYNTHETIC_RESULTS, costs_by_trace={"t1": Decimal("0.01"), "t2": None})
    assert m.task_success_rate == 0.5 and m.error_rate == 0.25
    assert m.discrepancy_detection_rate == 0.75 and m.false_positive_rate == 0.0
    assert m.unauthorized_or_duplicate_actions == 1 and m.cost_per_run_avg_usd is None
    assert m.sample_scenarios == 2 and m.sample_runs == 4
    assert m.latency_p50_ms == 200 and m.latency_p95_ms == 400
    assert m.tokens_per_run_avg == 10 and m.tool_calls_per_run_avg == 1


def test_cost_is_the_average_of_run_costs_when_all_are_known():
    costs = {"t1": Decimal("0.01"), "t2": Decimal("0.03")}
    m = compute_metrics(SYNTHETIC_RESULTS, costs_by_trace=costs)
    assert m.cost_per_run_avg_usd == Decimal("0.02")


def test_run_spanning_several_steps_is_one_run():
    steps = [step(1, "r1", ms=100, tokens=5, tools=1), step(2, "r1", ms=50, tokens=7, tools=2)]
    m = compute_metrics([result("C", steps, started=1)], costs_by_trace={})
    assert m.latency_p50_ms == 150 and m.tokens_per_run_avg == 12 and m.tool_calls_per_run_avg == 3


def test_false_positive_counts_matched_invoices_flagged_as_discrepant():
    flagged = result("D", [step(1, "d1")], matched_expected=[True, False])
    m = compute_metrics([flagged], costs_by_trace={})
    assert m.false_positive_rate == 0.5 and m.discrepancy_detection_rate is None


def test_repetitions_count_separately():
    first = result("A", [step(1, "a1")], repetition=1, started=1)
    second = result("A", [step(1, "a2")], repetition=2, started=1)
    m = compute_metrics([first, second], costs_by_trace={})
    assert m.sample_scenarios == 2 and m.sample_runs == 2


def test_report_says_not_available_and_lists_limitations(tmp_path):
    m = compute_metrics(SYNTHETIC_RESULTS, costs_by_trace={"t1": Decimal("0.01"), "t2": None})
    limitations = ["Dataset chico: no demuestra rendimiento productivo."]
    text = render_markdown(
        m,
        SYNTHETIC_RESULTS,
        model="gpt-x",
        run_date=date(2026, 12, 17),
        repetitions=1,
        limitations=limitations,
    )
    assert "no disponible" in text and limitations[0] in text and "gpt-x" in text
    assert "| B | 1 | falló |" in text and "2026-12-17" in text
    markdown, document = write_report(
        tmp_path,
        metrics=m,
        results=SYNTHETIC_RESULTS,
        model="gpt-x",
        run_date=date(2026, 12, 17),
        repetitions=1,
        limitations=limitations,
    )
    assert markdown.name == "2026-12-17-gpt-x.md" and markdown.read_text("utf-8") == text
    payload = json.loads(document.read_text("utf-8"))
    assert payload["metrics"]["cost_per_run_avg_usd"] is None
    assert payload["results"][0]["expected_kinds"]["1"] == ["price_mismatch", "sku_not_in_po"]
