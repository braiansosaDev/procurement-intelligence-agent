from pathlib import Path

from app.agent.runner import run_turn
from app.composition import create_agent_app
from app.config import Settings
from app.infrastructure.observability import LangfuseObservability
from tests.support.agent import reconcile_482, submit_482
from tests.support.scripted_model import ScriptedChatModel


async def test_composition_wires_a_working_agent(tmp_path, seeded_session_factory):
    # seeded_session_factory seeds tmp_path / "business.db", the same file the app opens.
    settings = Settings(
        _env_file=None, business_db_path=tmp_path / "business.db", data_dir=Path("data")
    )
    model = ScriptedChatModel(script=[reconcile_482(), submit_482()])
    app = await create_agent_app(settings, model=model)
    result = await run_turn(
        app.graph,
        thread_id="t",
        message="Investigá FC-00482",
        actor="analyst",
        observability=app.observability,
        recursion_limit=40,
    )
    await app.aclose()
    assert result.status == "completed" and result.trace_id is None
    assert result.outcome["outcome_type"] == "answer"


async def test_composition_uses_injected_observability(tmp_path, seeded_session_factory):
    settings = Settings(
        _env_file=None, business_db_path=tmp_path / "business.db", data_dir=Path("data")
    )
    obs = LangfuseObservability(settings, extra_tags=["eval"])
    app = await create_agent_app(settings, model=ScriptedChatModel(script=[]), observability=obs)
    await app.aclose()
    assert app.observability is obs
