import json

import pytest
from sqlalchemy import text

from app.config import Settings
from app.infrastructure.db.conversation_store import SqlConversationStore
from app.infrastructure.db.session import create_session_factory
from app.main import create_app
from tests.support.agent import propose_482, reconcile_482, submit_482
from tests.support.api import as_analyst, as_supervisor
from tests.support.scripted_model import FailingChatModel, ScriptedChatModel

API = "/api/v1"


async def new_thread(client, title="FC-00482"):
    response = await client.post(f"{API}/threads", json={"title": title}, headers=as_analyst)
    assert response.status_code == 201
    return response.json()


async def post_run(client, thread_id, message):
    return await client.post(
        f"{API}/threads/{thread_id}/runs", json={"message": message}, headers=as_analyst
    )


async def test_full_happy_path_over_http(make_api):
    api = await make_api(reconcile_482, submit_482, propose_482)
    client = api.client
    t = await new_thread(client)
    assert t["status"] == "idle" and t["active_run_id"] is None
    r1 = await post_run(client, t["id"], "Investigá FC-00482")
    assert r1.status_code == 201
    body = r1.json()
    assert body["status"] == "completed" and body["result"]["outcome_type"] == "answer"
    assert body["result"]["reconciliation"]["status"] == "discrepant"
    assert "invoice:FC-00482" in body["result"]["evidence_refs"] and body["interrupt"] is None
    r3 = (await post_run(client, t["id"], "Prepará una incidencia")).json()
    assert r3["status"] == "waiting_for_approval" and r3["interrupt"]["type"] == "approval"
    assert r3["result"] is None
    detail = (await client.get(f"{API}/threads/{t['id']}", headers=as_analyst)).json()
    assert detail["status"] == "active" and detail["active_run_id"] == r3["id"]
    ok = await client.post(
        f"{API}/runs/{r3['id']}/resume",
        headers=as_supervisor,
        json={
            "type": "approve",
            "interrupt_id": r3["interrupt"]["id"],
            "proposal_id": r3["interrupt"]["proposal_id"],
        },
    )
    assert ok.status_code == 200 and ok.json()["status"] == "completed"
    assert ok.json()["id"] == r3["id"] and ok.json()["segments"] == 2
    incident_id = ok.json()["result"]["incident_id"]
    inc = await client.get(f"{API}/incidents/{incident_id}", headers=as_supervisor)
    assert inc.status_code == 200 and inc.json()["invoice_number"] == "FC-00482"
    assert inc.json()["approved_by"] == "supervisor" and inc.json()["status"] == "open"
    runs = (await client.get(f"{API}/threads/{t['id']}/runs", headers=as_analyst)).json()
    assert runs["limit"] == 20 and runs["offset"] == 0 and len(runs["items"]) == 2
    listed = (await client.get(f"{API}/threads", headers=as_analyst)).json()
    assert [item["id"] for item in listed["items"]] == [t["id"]]


async def test_unknown_user_is_401(make_api):
    client = (await make_api()).client
    for headers in ({}, {"X-Demo-User": "admin"}):
        response = await client.post(f"{API}/threads", json={"title": "x"}, headers=headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unknown_user"


async def test_supervisor_cannot_create_threads(make_api):
    client = (await make_api()).client
    response = await client.post(f"{API}/threads", json={"title": "x"}, headers=as_supervisor)
    assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden"


async def test_invalid_resume_combination_is_422(make_api):
    api = await make_api(reconcile_482, propose_482)
    t = await new_thread(api.client)
    run = (await post_run(api.client, t["id"], "Prepará una incidencia")).json()
    url = f"{API}/runs/{run['id']}/resume"
    bad_bodies = [
        {"type": "approve", "interrupt_id": "x"},
        {"type": "answer", "interrupt_id": "x"},
        {"type": "cancel", "interrupt_id": "x", "proposal_id": "p"},
        {"type": "teleport", "interrupt_id": "x"},
        {"type": "revise", "interrupt_id": "x", "proposal_id": "p"},
    ]
    for body in bad_bodies:
        response = await api.client.post(url, json=body, headers=as_supervisor)
        assert response.status_code == 422, body
        error = response.json()["error"]
        assert error["code"] == "invalid_request" and error["details"]["errors"]
        assert all(set(item) == {"loc", "message", "type"} for item in error["details"]["errors"])


async def test_error_envelope_and_no_traceback(make_api):
    client = (await make_api()).client
    response = await client.get(f"{API}/runs/does-not-exist", headers=as_analyst)
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "run_not_found", "message": "El run no existe.", "details": {}}
    }
    missing = await client.get(f"{API}/nowhere", headers=as_analyst)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    assert "Traceback" not in response.text + missing.text


async def test_unexpected_errors_are_internal_error_without_traceback(make_api, monkeypatch):
    api = await make_api()

    async def boom(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(type(api.app.conversations), "list_threads", boom)
    response = await api.client.get(f"{API}/threads", headers=as_analyst)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text and "Traceback" not in response.text


async def test_pagination_bounds(make_api):
    client = (await make_api()).client
    for query in ("limit=0", "limit=101", "offset=-1"):
        response = await client.get(f"{API}/threads?{query}", headers=as_analyst)
        assert response.status_code == 422, query
    page = await client.get(f"{API}/threads?limit=100&offset=0", headers=as_analyst)
    assert page.status_code == 200 and page.json() == {"items": [], "limit": 100, "offset": 0}


async def test_messages_endpoint_is_public_view(make_api):
    api = await make_api(reconcile_482, submit_482)
    t = await new_thread(api.client)
    run = (await post_run(api.client, t["id"], "Investigá FC-00482")).json()
    messages = (
        await api.client.get(f"{API}/threads/{t['id']}/messages", headers=as_analyst)
    ).json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["content"] == run["result"]["answer"]
    assert "invoice:" not in json.dumps(messages) and "reconcile_invoice" not in json.dumps(
        messages
    )


async def test_health_does_not_need_llm(make_api):
    api = await make_api(model=FailingChatModel(script=[], error=RuntimeError("must not be used")))
    response = await api.client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "business_db": "ok", "checkpoints_db": "ok"}


async def test_analyst_cannot_read_foreign_incident(make_api):
    api = await make_api(reconcile_482, propose_482)
    mine = await new_thread(api.client)
    run = (await post_run(api.client, mine["id"], "Prepará una incidencia")).json()
    done = (
        await api.client.post(
            f"{API}/runs/{run['id']}/resume",
            headers=as_supervisor,
            json={
                "type": "approve",
                "interrupt_id": run["interrupt"]["id"],
                "proposal_id": run["interrupt"]["proposal_id"],
            },
        )
    ).json()
    incident_id = done["result"]["incident_id"]
    assert (
        await api.client.get(f"{API}/incidents/{incident_id}", headers=as_analyst)
    ).status_code == 200
    # Move the incident to a thread owned by somebody else.
    factory = create_session_factory(api.app.engine)
    foreign = await SqlConversationStore(factory).create_thread(title="ajeno", owner="otro")
    async with factory() as session, session.begin():
        await session.execute(
            text("UPDATE incidents SET thread_id = :t WHERE id = :i"),
            {"t": foreign.id, "i": incident_id},
        )
    hidden = await api.client.get(f"{API}/incidents/{incident_id}", headers=as_analyst)
    assert hidden.status_code == 404 and hidden.json()["error"]["code"] == "incident_not_found"
    seen = await api.client.get(f"{API}/incidents/{incident_id}", headers=as_supervisor)
    assert seen.status_code == 200
    missing = await api.client.get(f"{API}/incidents/nope", headers=as_supervisor)
    assert missing.status_code == 404


async def test_openapi_is_published(make_api):
    client = (await make_api()).client
    spec = (await client.get("/openapi.json")).json()
    assert {f"{API}/threads", f"{API}/runs/{{run_id}}/resume", "/health"} <= set(spec["paths"])


@pytest.fixture
def lifespan_env(app_settings: Settings, monkeypatch):
    monkeypatch.setenv("BUSINESS_DB_PATH", str(app_settings.business_db_path))
    monkeypatch.setenv("CHECKPOINTS_DB_PATH", str(app_settings.checkpoints_db_path))
    monkeypatch.setenv("DATA_DIR", "data")
    return app_settings


async def test_lifespan_opens_checkpointer_and_recovers(lifespan_env, monkeypatch):
    import httpx

    from app.infrastructure.db.session import create_engine

    engine = create_engine(lifespan_env.business_db_path)
    store = SqlConversationStore(create_session_factory(engine))
    thread = await store.create_thread(title="x", owner="analyst")
    orphan = await store.create_run(thread_id=thread.id, message="m", created_by="analyst")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    model = ScriptedChatModel(script=[reconcile_482(), submit_482()])
    monkeypatch.setattr("app.main.create_chat_model", lambda settings: model)
    app = create_app()
    async with app.router.lifespan_context(app):
        assert lifespan_env.checkpoints_db_path.exists()
        recovered = await store.get_run(orphan.id)
        assert recovered.status.value == "failed"
        assert recovered.error["code"] == "needs_manual_recovery"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/health")).json()["checkpoints_db"] == "ok"
            t = await new_thread(client)
            run = await post_run(client, t["id"], "Investigá FC-00482")
            assert run.json()["status"] == "completed"
    await engine.dispose()


async def test_lifespan_starts_without_llm_configuration(lifespan_env):
    import httpx

    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/health")).status_code == 200
            t = await new_thread(client)
            run = (await post_run(client, t["id"], "Investigá FC-00482")).json()
    assert run["status"] == "failed" and run["error"]["code"] == "llm_misconfigured"


async def test_supervisor_lists_pending_approvals_across_threads(make_api):
    api = await make_api(reconcile_482, submit_482, propose_482)
    client = api.client
    t = await new_thread(client)
    done = (await post_run(client, t["id"], "Investigá FC-00482")).json()
    waiting = (await post_run(client, t["id"], "Prepará una incidencia")).json()
    assert done["message"] == "Investigá FC-00482"
    response = await client.get(
        f"{API}/runs", params={"status": "waiting_for_approval"}, headers=as_supervisor
    )
    assert response.status_code == 200
    page = response.json()
    assert [run["id"] for run in page["items"]] == [waiting["id"]]
    item = page["items"][0]
    assert item["message"] == "Prepará una incidencia"
    assert item["interrupt"]["type"] == "approval" and item["interrupt"]["impact"]
    assert page["limit"] == 20 and page["offset"] == 0


async def test_pending_approvals_are_supervisor_only_and_status_is_bounded(make_api):
    client = (await make_api()).client
    params = {"status": "waiting_for_approval"}
    forbidden = await client.get(f"{API}/runs", params=params, headers=as_analyst)
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "forbidden"
    other = await client.get(f"{API}/runs", params={"status": "completed"}, headers=as_supervisor)
    assert other.status_code == 422
    empty = await client.get(f"{API}/runs", params=params, headers=as_supervisor)
    assert empty.status_code == 200 and empty.json()["items"] == []


async def test_web_interface_pages_and_assets_are_served(make_api):
    client = (await make_api()).client
    root = await client.get("/")
    assert root.status_code in (302, 307) and root.headers["location"] == "/ui"
    for path, marker in (
        ("/ui", 'data-page="home"'),
        ("/ui/analista", 'data-page="analyst"'),
        ("/ui/supervisor", 'data-page="supervisor"'),
    ):
        page = await client.get(path)
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assert marker in page.text
    for asset in ("/ui/static/app.css", "/ui/static/app.js"):
        assert (await client.get(asset)).status_code == 200
    assert (await client.get("/ui/static/../main.py")).status_code == 404


async def test_run_response_exposes_the_initial_message(make_api):
    api = await make_api(reconcile_482, submit_482)
    t = await new_thread(api.client)
    run = (await post_run(api.client, t["id"], "Investigá FC-00482")).json()
    fetched = await api.client.get(f"{API}/runs/{run['id']}", headers=as_analyst)
    assert fetched.json()["message"] == "Investigá FC-00482"
