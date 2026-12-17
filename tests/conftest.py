from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.infrastructure.db.session import create_engine, create_schema, create_session_factory
from app.infrastructure.seed import seed_database


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """Temporary SQLite database with the schema created; never touches var/business.db."""
    db_engine = create_engine(tmp_path / "business.db")
    await create_schema(db_engine)
    yield db_engine
    await db_engine.dispose()


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)


@pytest.fixture
async def seeded_session_factory(
    session_factory: async_sessionmaker[AsyncSession],
) -> async_sessionmaker[AsyncSession]:
    await seed_database(session_factory, Path("data/fixtures"))
    return session_factory


def should_isolate(node: pytest.Item) -> bool:
    """Evaluations are the only tests allowed to read the real credentials (D56)."""
    return node.get_closest_marker("eval") is None


@pytest.fixture(autouse=True)
def isolate_environment(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty credentials win over any real ``.env``: tests never reach OpenAI or Langfuse."""
    if not should_isolate(request.node):
        return
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "FAULT_INJECTION",
    ):
        monkeypatch.setenv(name, "")
