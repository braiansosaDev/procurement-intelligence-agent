"""Demo identity (D10, D37): the ``X-Demo-User`` header. Not production authentication."""

from typing import Annotated, get_args

from fastapi import Depends, Header, Request

from app.application.conversations import ConversationService
from app.application.errors import UnauthenticatedError
from app.domain.runs import Role

KNOWN_ACTORS: tuple[str, ...] = get_args(Role)


def current_actor(
    x_demo_user: Annotated[str | None, Header(alias="X-Demo-User")] = None,
) -> Role:
    if x_demo_user not in KNOWN_ACTORS:
        raise UnauthenticatedError(
            "unknown_user",
            "Falta el header X-Demo-User o su valor es desconocido (analyst o supervisor).",
        )
    return x_demo_user  # type: ignore[return-value]


def get_conversations(request: Request) -> ConversationService:
    return request.app.state.agent_app.conversations


Actor = Annotated[Role, Depends(current_actor)]
Conversations = Annotated[ConversationService, Depends(get_conversations)]
