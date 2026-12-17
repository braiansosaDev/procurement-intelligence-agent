from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from app.composition import AgentApp, create_agent_app
from app.config import Settings
from app.infrastructure.db.session import create_engine, create_schema, create_session_factory
from app.infrastructure.seed import seed_database
from tests.support.agent import TEST_TODAY
from tests.support.api import api_client
from tests.support.scripted_model import ScriptedChatModel


@pytest.fixture
async def app_settings(tmp_path: Path) -> Settings:
    """Settings pointing at temporary, seeded business and checkpoint files."""
    config = Settings(
        _env_file=None,
        business_db_path=tmp_path / "business.db",
        checkpoints_db_path=tmp_path / "checkpoints.db",
        data_dir=Path("data"),
    )
    engine = create_engine(config.business_db_path)
    await create_schema(engine)
    await seed_database(create_session_factory(engine), Path("data/fixtures"))
    await engine.dispose()
    return config


@dataclass
class Api:
    client: httpx.AsyncClient
    app: AgentApp


@pytest.fixture
async def make_api(app_settings: Settings) -> AsyncIterator[Callable[..., "Api"]]:
    """Factory: ``await make_api(script_message_factories...)`` -> in-process client + app."""
    opened: list[tuple[httpx.AsyncClient, AgentApp]] = []

    async def build(*script: Callable[[], object], model: object = None) -> Api:
        chat_model = model or ScriptedChatModel(script=[make() for make in script])
        agent_app = await create_agent_app(
            app_settings,
            model=chat_model,  # type: ignore[arg-type]
            today=lambda: TEST_TODAY,
        )
        client = api_client(agent_app, raise_app_exceptions=False)
        opened.append((client, agent_app))
        return Api(client, agent_app)

    yield build  # type: ignore[misc]
    for client, agent_app in opened:
        await client.aclose()
        await agent_app.aclose()
