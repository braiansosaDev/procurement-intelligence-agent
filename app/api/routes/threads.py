from typing import Annotated

from fastapi import APIRouter, Query

from app.api.identity import Actor, Conversations
from app.api.schemas import (
    CreateRunRequest,
    CreateThreadRequest,
    MessageResponse,
    Page,
    RunResponse,
    ThreadResponse,
)

router = APIRouter(prefix="/threads", tags=["threads"])

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", status_code=201)
async def create_thread(
    body: CreateThreadRequest, actor: Actor, conversations: Conversations
) -> ThreadResponse:
    thread = await conversations.create_thread(actor=actor, title=body.title)
    return ThreadResponse.build(thread, None)


@router.get("")
async def list_threads(
    actor: Actor, conversations: Conversations, limit: Limit = 20, offset: Offset = 0
) -> Page[ThreadResponse]:
    pairs = await conversations.list_threads(actor=actor, limit=limit, offset=offset)
    items = [ThreadResponse.build(thread, active) for thread, active in pairs]
    return Page(items=items, limit=limit, offset=offset)


@router.get("/{thread_id}")
async def get_thread(thread_id: str, actor: Actor, conversations: Conversations) -> ThreadResponse:
    thread, active = await conversations.get_thread(actor=actor, thread_id=thread_id)
    return ThreadResponse.build(thread, active)


@router.get("/{thread_id}/messages")
async def list_messages(
    thread_id: str, actor: Actor, conversations: Conversations
) -> list[MessageResponse]:
    messages = await conversations.list_messages(actor=actor, thread_id=thread_id)
    return [MessageResponse(**message) for message in messages]


@router.post("/{thread_id}/runs", status_code=201)
async def create_run(
    thread_id: str, body: CreateRunRequest, actor: Actor, conversations: Conversations
) -> RunResponse:
    run = await conversations.start_run(actor=actor, thread_id=thread_id, message=body.message)
    return RunResponse.build(run)


@router.get("/{thread_id}/runs")
async def list_runs(
    thread_id: str,
    actor: Actor,
    conversations: Conversations,
    limit: Limit = 20,
    offset: Offset = 0,
) -> Page[RunResponse]:
    runs = await conversations.list_runs(
        actor=actor, thread_id=thread_id, limit=limit, offset=offset
    )
    return Page(items=[RunResponse.build(run) for run in runs], limit=limit, offset=offset)
