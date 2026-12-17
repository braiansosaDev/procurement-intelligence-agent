"""Durable LangGraph checkpoints in their own SQLite file (D13, D14)."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver


def open_checkpointer(path: Path) -> AbstractAsyncContextManager[AsyncSqliteSaver]:
    """Open the checkpoint file (creating its folder) for the lifetime of the context.

    ``AsyncSqliteSaver`` creates its tables lazily on first use, so no explicit ``setup()``.
    """
    return _open(path)


@asynccontextmanager
async def _open(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        yield saver


def delete_checkpoints(path: Path) -> None:
    """Remove the checkpoint file and its WAL/SHM side files, if present."""
    for candidate in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        candidate.unlink(missing_ok=True)
