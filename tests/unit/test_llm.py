import pytest

from app.config import ConfigurationError, Settings
from app.infrastructure.llm import create_chat_model


def test_chat_model_requires_configuration():
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        create_chat_model(Settings(_env_file=None))
    with pytest.raises(ConfigurationError, match="OPENAI_MODEL"):
        create_chat_model(Settings(_env_file=None, openai_api_key="sk-test"))


def test_chat_model_uses_settings():
    model = create_chat_model(
        Settings(
            _env_file=None,
            openai_api_key="sk-test",
            openai_model="test-model",
            llm_timeout_seconds=12,
        )
    )
    assert (model.model_name, model.max_retries, model.request_timeout) == ("test-model", 2, 12)
