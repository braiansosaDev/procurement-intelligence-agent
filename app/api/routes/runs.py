from fastapi import APIRouter

from app.api.identity import Actor, Conversations
from app.api.schemas import ResumeRequest, RunResponse

router = APIRouter(prefix="/runs", tags=["runs"])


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
