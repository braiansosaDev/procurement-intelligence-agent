"""FastAPI application and its lifespan (composition root of the service)."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from langgraph.checkpoint.base import BaseCheckpointSaver

from app.api.errors import register_error_handlers
from app.api.routes import health, incidents, runs, threads, ui
from app.composition import AgentApp, create_agent_app
from app.config import ConfigurationError, Settings
from app.infrastructure.checkpoints import open_checkpointer
from app.infrastructure.llm import UnconfiguredChatModel, create_chat_model

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"


async def _open_agent_app(settings: Settings, checkpointer: BaseCheckpointSaver) -> AgentApp:
    try:
        model = create_chat_model(settings)
    except ConfigurationError as error:
        # The API still starts (health, reads); runs report llm_misconfigured when they need it.
        logger.warning("%s Los runs fallarán hasta que se configure.", error)
        model = UnconfiguredChatModel(reason=str(error))
    return await create_agent_app(settings, model=model, checkpointer=checkpointer)


def create_app(agent_app: AgentApp | None = None) -> FastAPI:
    """Build the API. With ``agent_app`` it is used as is (tests, D43); otherwise the lifespan
    opens the durable checkpointer, builds the agent app and reconciles interrupted runs."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if agent_app is not None:
            app.state.agent_app = agent_app
            yield
            return
        settings = Settings()
        async with open_checkpointer(settings.checkpoints_db_path) as checkpointer:
            opened = await _open_agent_app(settings, checkpointer)
            try:
                recovered = await opened.conversations.recover()
                if recovered:
                    logger.warning("Runs reconciliados al arrancar: %s", recovered)
                app.state.agent_app = opened
                yield
            finally:
                await opened.aclose()

    app = FastAPI(
        title="Procurement Intelligence Agent",
        description=(
            "Investiga facturas bloqueadas con un agente LangGraph. La identidad es una demo "
            "(header `X-Demo-User`: `analyst` o `supervisor`), no autenticación productiva."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    if agent_app is not None:
        app.state.agent_app = agent_app  # ASGI test transports do not run the lifespan
    register_error_handlers(app)
    app.include_router(health.router)
    for router in (threads.router, runs.router, incidents.router):
        app.include_router(router, prefix=API_PREFIX)
    app.include_router(ui.router)
    app.mount("/ui/static", ui.static_files, name="ui-static")
    return app


app = create_app()
