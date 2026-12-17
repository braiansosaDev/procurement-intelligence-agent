"""Helpers to drive the FastAPI app in-process (D43)."""

import httpx

from app.composition import AgentApp
from app.main import create_app

as_analyst = {"X-Demo-User": "analyst"}
as_supervisor = {"X-Demo-User": "supervisor"}


def api_client(agent_app: AgentApp, *, raise_app_exceptions: bool = True) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(
        app=create_app(agent_app), raise_app_exceptions=raise_app_exceptions
    )
    return httpx.AsyncClient(transport=transport, base_url="http://test")
