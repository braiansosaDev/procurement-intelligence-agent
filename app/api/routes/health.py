import logging
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

Check = Literal["ok", "error"]


async def _business_db(request: Request) -> Check:
    try:
        async with request.app.state.agent_app.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Falló el chequeo de business.db")
        return "error"
    return "ok"


async def _checkpoints_db(request: Request) -> Check:
    saver = request.app.state.agent_app.graph.checkpointer
    connection = getattr(saver, "conn", None)  # only the SQLite saver holds a connection
    if connection is None:
        return "ok"
    try:
        await connection.execute("SELECT 1")
    except Exception:
        logger.exception("Falló el chequeo de checkpoints.db")
        return "error"
    return "ok"


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    """Service and database status. Never calls the LLM."""
    business, checkpoints = await _business_db(request), await _checkpoints_db(request)
    healthy = business == checkpoints == "ok"
    body = {
        "status": "ok" if healthy else "degraded",
        "business_db": business,
        "checkpoints_db": checkpoints,
    }
    return JSONResponse(status_code=200 if healthy else 503, content=body)
