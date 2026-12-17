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
