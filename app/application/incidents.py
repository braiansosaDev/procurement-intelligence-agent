"""Incident use cases: the only business write, always from an approved proposal."""

from typing import Any

from app.application.errors import NotFoundError
from app.domain.incidents import Incident, IncidentCategory
from app.infrastructure.db.incident_store import IncidentResult, IncidentWrite, SqlIncidentStore


class IncidentService:
    def __init__(self, store: SqlIncidentStore) -> None:
        self._store = store

    async def create_from_proposal(
        self,
        *,
        proposal: dict[str, Any],
        thread_id: str,
        run_id: str,
        requested_by: str,
        approved_by: str,
    ) -> IncidentResult:
        action = proposal["action"]
        return await self._store.create_or_get(
            IncidentWrite(
                invoice_number=action["invoice_number"],
                category=IncidentCategory(action["category"]),
                reason=action["reason"],
                idempotency_key=proposal["fingerprint"],
                proposal_id=proposal["proposal_id"],
                thread_id=thread_id,
                run_id=run_id,
                requested_by=requested_by,
                approved_by=approved_by,
            )
        )

    async def get(self, incident_id: str) -> Incident:
        incident = await self._store.get(incident_id)
        if incident is None:
            raise NotFoundError("incident_not_found", "La incidencia no existe.")
        return incident
