"""Chat model factory. The model identifier is configuration, never hardcoded (D32)."""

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
