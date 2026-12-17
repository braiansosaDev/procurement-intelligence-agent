from fastapi import APIRouter

from app.api.identity import Actor, Conversations
from app.api.schemas import IncidentResponse

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("/{incident_id}")
async def get_incident(
    incident_id: str, actor: Actor, conversations: Conversations
) -> IncidentResponse:
    incident = await conversations.get_incident(actor=actor, incident_id=incident_id)
    return IncidentResponse.build(incident)
