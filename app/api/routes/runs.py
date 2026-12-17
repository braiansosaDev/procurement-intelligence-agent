from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.identity import Actor, Conversations
from app.api.schemas import Page, ResumeRequest, RunResponse

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("")
async def list_pending_approvals(
    actor: Actor,
    conversations: Conversations,
    status: Literal["waiting_for_approval"],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[RunResponse]:
    """Supervisor inbox: runs waiting for approval across threads, oldest first."""
    runs = await conversations.list_pending_approvals(actor=actor, limit=limit, offset=offset)
    return Page(items=[RunResponse.build(run) for run in runs], limit=limit, offset=offset)


@router.get("/{run_id}")
async def get_run(run_id: str, actor: Actor, conversations: Conversations) -> RunResponse:
    return RunResponse.build(await conversations.get_run(actor=actor, run_id=run_id))


@router.post("/{run_id}/resume")
async def resume_run(
    run_id: str, body: ResumeRequest, actor: Actor, conversations: Conversations
) -> RunResponse:
    run = await conversations.resume_run(
        actor=actor, run_id=run_id, request=body.model_dump(exclude_none=True)
    )
    return RunResponse.build(run)
