from pathlib import Path

from app.config import Settings


def test_settings_defaults(monkeypatch):
    monkeypatch.delenv("BUSINESS_DB_PATH", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)
    settings = Settings(_env_file=None)
    assert settings.business_db_path == Path("var/business.db")
    assert settings.data_dir == Path("data")


def test_settings_read_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("BUSINESS_DB_PATH", str(tmp_path / "x.db"))
    assert Settings(_env_file=None).business_db_path == tmp_path / "x.db"


def test_agent_defaults():
    s = Settings(_env_file=None)
    assert (s.max_tool_rounds, s.max_replans, s.tool_max_retries, s.recursion_limit) == (
        6,
        2,
        2,
        40,
    )
    assert s.openai_model is None and s.langfuse_public_key is None


def test_blank_credentials_become_none(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "  ")
    assert Settings(_env_file=None).openai_api_key is None


def test_env_file_credentials_do_not_leak_into_tests(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "LANGFUSE_PUBLIC_KEY=pk-real\nOPENAI_API_KEY=sk-real\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.langfuse_public_key is None and s.openai_api_key is None


def test_checkpoints_path_default(monkeypatch):
    monkeypatch.delenv("CHECKPOINTS_DB_PATH", raising=False)
    assert Settings(_env_file=None).checkpoints_db_path == Path("var/checkpoints.db")
