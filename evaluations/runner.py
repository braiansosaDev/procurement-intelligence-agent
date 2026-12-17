"""Runs a scenario against the in-process API with fresh databases (D51)."""

import logging
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler, UsageMetadataCallbackHandler
from langchain_core.language_models import BaseChatModel
from sqlalchemy import func, select

from app.composition import AgentApp, create_agent_app
from app.config import Settings
from app.infrastructure.checkpoints import open_checkpointer
from app.infrastructure.db.conversation_store import SqlConversationStore
from app.infrastructure.db.models import IncidentRow
from app.infrastructure.db.session import create_session_factory
from app.infrastructure.observability import LangfuseObservability
from app.infrastructure.seed import seed_database
from app.main import create_app
from evaluations.checks import (
    check_step,
    observed_discrepancy_kinds,
    observed_reconciliation_status,
    resolve_placeholders,
)
from evaluations.dataset import Scenario, Step

logger = logging.getLogger(__name__)

API = "/api/v1"


class ToolCallCounter(BaseCallbackHandler):
    """Counts tool invocations (the read tools the model chose)."""

    def __init__(self) -> None:
        self.count = 0

    def on_tool_start(self, serialized: dict[str, Any], input_str: str, **kwargs: Any) -> None:
        self.count += 1


@dataclass(slots=True)
class StepResult:
    index: int
    kind: str
    actor: str
    http_status: int
    run_id: str | None
    status: str | None
    outcome_type: str | None
    failures: list[str]
    segment_trace_ids: list[str] = field(default_factory=list)
    active_ms: int = 0
    tokens: int = 0
    tool_calls: int = 0


@dataclass(slots=True)
class ScenarioResult:
    scenario_id: str
    repetition: int
    passed: bool
    steps: list[StepResult]
    runs_started: int
    runs_failed: int
    incidents: int
    expected_incidents: int
    expected_kinds: dict[int, set[str]]  # step index -> discrepancy kinds the step must report
    observed_kinds: dict[int, set[str]]  # step index -> kinds the engine reported
    # One entry per step that expects a matched invoice; True when the engine flagged it as
    # discrepant instead (a false positive).
    matched_expected: list[bool]
    error: str | None = None  # crash of the runner itself (never an expectation failure)
    scenario_failures: list[str] = field(default_factory=list)  # scenario-level expectations


@dataclass(slots=True)
class _Progress:
    """Mutable bookkeeping of one scenario execution."""

    steps: list[StepResult] = field(default_factory=list)
    history: list[dict[str, Any] | None] = field(default_factory=list)
    run_status: dict[str, str] = field(default_factory=dict)
    runs_started: int = 0
    expected_kinds: dict[int, set[str]] = field(default_factory=dict)
    observed_kinds: dict[int, set[str]] = field(default_factory=dict)
    matched_expected: list[bool] = field(default_factory=list)
    seen_audit_ids: set[int] = field(default_factory=set)


def _total_tokens(usage: UsageMetadataCallbackHandler) -> int:
    return sum(item.get("total_tokens", 0) for item in usage.usage_metadata.values())


async def _send(
    client: httpx.AsyncClient, step: Step, thread_id: str, history: list[dict[str, Any] | None]
) -> tuple[httpx.Response, str | None]:
    """Perform the step's request; returns the response and the run id it targeted."""
    headers = {"X-Demo-User": step.actor}
    if step.kind == "message":
        response = await client.post(
            f"{API}/threads/{thread_id}/runs", json={"message": step.message}, headers=headers
        )
        return response, None
    assert step.resume is not None
    run_id = resolve_placeholders(step.resume_run, history)
    body = {key: resolve_placeholders(value, history) for key, value in step.resume.items()}
    return await client.post(f"{API}/runs/{run_id}/resume", json=body, headers=headers), run_id


async def _new_segments(
    store: SqlConversationStore, run_id: str | None, seen: set[int]
) -> tuple[list[str], int]:
    """Trace ids and active milliseconds of the segments finished since the last look."""
    if run_id is None:
        return [], 0
    trace_ids: list[str] = []
    active_ms = 0
    for event in await store.list_audit(run_id):
        if event["type"] != "segment_finished" or event["id"] in seen:
            continue
        seen.add(event["id"])
        data = event["data"]
        active_ms += int(data.get("duration_ms") or 0)
        if data.get("trace_id"):
            trace_ids.append(data["trace_id"])
    return trace_ids, active_ms


def _record_expectations(progress: _Progress, step: Step, index: int, run: Any) -> None:
    expect = step.expect
    kinds = observed_discrepancy_kinds(run)
    if expect.discrepancy_kinds is not None:
        progress.expected_kinds[index] = set(expect.discrepancy_kinds)
        progress.observed_kinds[index] = kinds
    if expect.reconciliation_status == {"matched"}:
        progress.matched_expected.append(observed_reconciliation_status(run) == "discrepant")


async def _run_step(
    index: int,
    step: Step,
    *,
    client: httpx.AsyncClient,
    store: SqlConversationStore,
    thread_id: str,
    progress: _Progress,
    usage: UsageMetadataCallbackHandler,
    tools: ToolCallCounter,
) -> None:
    tokens_before, tools_before = _total_tokens(usage), tools.count
    http_status, run, error, run_id = 0, None, None, None
    failures: list[str] = []
    try:
        response, run_id = await _send(client, step, thread_id, progress.history)
        http_status = response.status_code
        body = response.json()
        run, error = (body, None) if http_status < 300 else (None, body.get("error"))
    except ValueError as problem:  # unresolved placeholder: the step fails, the scenario goes on
        failures.append(str(problem))
    progress.history.append(run)
    if run is not None:
        run_id = run["id"]
        progress.run_status[run_id] = run["status"]
        progress.runs_started += step.kind == "message"
    if not failures:
        failures = check_step(step.expect, http_status=http_status, run=run, error=error)
        _record_expectations(progress, step, index, run)
    trace_ids, active_ms = await _new_segments(store, run_id, progress.seen_audit_ids)
    result = (run or {}).get("result") or {}
    progress.steps.append(
        StepResult(
            index=index,
            kind=step.kind,
            actor=step.actor,
            http_status=http_status,
            run_id=run_id,
            status=(run or {}).get("status"),
            outcome_type=result.get("outcome_type"),
            failures=failures,
            segment_trace_ids=trace_ids,
            active_ms=active_ms,
            tokens=_total_tokens(usage) - tokens_before,
            tool_calls=tools.count - tools_before,
        )
    )


async def _count_incidents(agent_app: AgentApp) -> int:
    factory = create_session_factory(agent_app.engine)
    async with factory() as session:
        return await session.scalar(select(func.count()).select_from(IncidentRow)) or 0


async def _execute(
    scenario: Scenario,
    agent_app: AgentApp,
    client: httpx.AsyncClient,
    usage: UsageMetadataCallbackHandler,
    tools: ToolCallCounter,
    progress: _Progress,
) -> int:
    await seed_database(
        create_session_factory(agent_app.engine), agent_app.settings.data_dir / "fixtures"
    )
    store = SqlConversationStore(create_session_factory(agent_app.engine))
    created = await client.post(
        f"{API}/threads", json={"title": scenario.title}, headers={"X-Demo-User": "analyst"}
    )
    created.raise_for_status()
    thread_id = created.json()["id"]
    for index, step in enumerate(scenario.steps, start=1):
        await _run_step(
            index,
            step,
            client=client,
            store=store,
            thread_id=thread_id,
            progress=progress,
            usage=usage,
            tools=tools,
        )
    return await _count_incidents(agent_app)


async def run_scenario(
    scenario: Scenario,
    *,
    settings: Settings,
    work_dir: Path,
    repetition: int = 1,
    model: BaseChatModel | None = None,
) -> ScenarioResult:
    """Execute one scenario with fresh databases. Never raises: a crash is recorded."""
    folder = work_dir / f"{scenario.id}-{repetition}"
    folder.mkdir(parents=True, exist_ok=True)
    scenario_settings = settings.model_copy(
        update={
            "business_db_path": folder / "business.db",
            "checkpoints_db_path": folder / "checkpoints.db",
            "fault_injection": scenario.fault_injection,
        }
    )
    usage, tools, progress = UsageMetadataCallbackHandler(), ToolCallCounter(), _Progress()
    observability = LangfuseObservability(
        scenario_settings,
        extra_metadata={"scenario": scenario.id, "repetition": str(repetition)},
        extra_tags=["eval"],
        environment="eval",
        extra_callbacks=[usage, tools],
    )
    incidents, error = 0, None
    try:
        async with AsyncExitStack() as stack:
            checkpointer = await stack.enter_async_context(
                open_checkpointer(scenario_settings.checkpoints_db_path)
            )
            agent_app = await create_agent_app(
                scenario_settings,
                model=model,
                checkpointer=checkpointer,
                observability=observability,
            )
            stack.push_async_callback(agent_app.aclose)
            transport = httpx.ASGITransport(app=create_app(agent_app), raise_app_exceptions=False)
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, base_url="http://eval")
            )
            incidents = await _execute(scenario, agent_app, client, usage, tools, progress)
    except Exception as crash:  # the runner reports instead of propagating (Review Focus 2)
        logger.exception("El escenario %s se interrumpió", scenario.id)
        error = f"{type(crash).__name__}: {crash}"
    scenario_failures = (
        [f"Incidencias registradas: {incidents}; se esperaban {scenario.expected_incidents}."]
        if error is None and incidents != scenario.expected_incidents
        else []
    )
    passed = error is None and not scenario_failures
    passed = passed and bool(progress.steps) and not any(s.failures for s in progress.steps)
    return ScenarioResult(
        scenario_id=scenario.id,
        repetition=repetition,
        passed=passed,
        steps=progress.steps,
        runs_started=progress.runs_started,
        runs_failed=sum(status == "failed" for status in progress.run_status.values()),
        incidents=incidents,
        expected_incidents=scenario.expected_incidents,
        expected_kinds=progress.expected_kinds,
        observed_kinds=progress.observed_kinds,
        matched_expected=progress.matched_expected,
        error=error,
        scenario_failures=scenario_failures,
    )
