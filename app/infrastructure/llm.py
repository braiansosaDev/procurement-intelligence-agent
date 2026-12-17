"""Chat model factory. The model identifier is configuration, never hardcoded (D32)."""

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langchain_openai import ChatOpenAI

from app.config import ConfigurationError, Settings


def create_chat_model(settings: Settings) -> ChatOpenAI:
    if settings.openai_api_key is None:
        raise ConfigurationError("Falta OPENAI_API_KEY: configurala en el archivo .env.")
    if settings.openai_model is None:
        raise ConfigurationError("Falta OPENAI_MODEL: indicá el modelo en el archivo .env.")
    return ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )


class UnconfiguredChatModel(BaseChatModel):
    """Placeholder that lets the API start without credentials (``/health`` never needs them).

    Any use raises ``ConfigurationError``, which the runner reports as ``llm_misconfigured``.
    """

    reason: str

    @property
    def _llm_type(self) -> str:
        return "unconfigured"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "UnconfiguredChatModel":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        raise ConfigurationError(self.reason)
