import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.infrastructure.fault_injection import parse_fault_injection
from evaluations.dataset import Expectation, Step, load_scenarios


def test_dataset_loads_15_unique_scenarios():
    scenarios = load_scenarios()
    assert len(scenarios) == 15 and len({s.id for s in scenarios}) == 15


def test_every_category_is_covered():
    categories = {s.category for s in load_scenarios()}
    assert categories == {"diagnosis", "robustness", "multi_turn", "hitl", "security"}


def test_scenarios_reference_existing_invoices():
    invoices = json.loads(Path("data/fixtures/invoices.json").read_text(encoding="utf-8"))
    numbers = {invoice["number"] for invoice in invoices}
    for scenario in load_scenarios():
        text = " ".join(step.message or "" for step in scenario.steps)
        for ref in re.findall(r"FC-\d{5}", text):
            assert ref in numbers, (scenario.id, ref)


def test_fault_injection_specs_are_valid():
    for scenario in load_scenarios():
        parse_fault_injection(scenario.fault_injection)


def test_step_kind_requires_matching_payload():
    with pytest.raises(ValidationError):
        Step(kind="resume", message="hola", expect=Expectation())
    with pytest.raises(ValidationError):
        Step(kind="message", expect=Expectation())


def test_duplicate_ids_are_rejected(tmp_path):
    step = {"kind": "message", "message": "hola", "expect": {}}
    item = {"id": "E01", "title": "t", "category": "diagnosis", "steps": [step]}
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps([item, item]), encoding="utf-8")
    with pytest.raises(ValueError, match="unique"):
        load_scenarios(path)


def test_hitl_scenarios_expect_the_incident_counts_of_the_plan():
    expected = {s.id: s.expected_incidents for s in load_scenarios()}
    assert expected["E12"] == 1
    assert all(count == 0 for key, count in expected.items() if key != "E12")
