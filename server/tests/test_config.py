from pathlib import Path

import pytest

from app.config import load_settings
from app.db import database_url


@pytest.fixture(autouse=True)
def use_temporary_database_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.db.load_settings", lambda: load_settings(tmp_path / ".env"))


def test_process_environment_overrides_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=sample-file-key\nDATABASE_URL=postgresql://localhost/clearpath\n")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    settings = load_settings(env)
    assert settings.openai_api_key == "sample-file-key"
    assert settings.database_url == "postgresql://localhost/clearpath"
    assert "sample-file-key" not in repr(settings)
    monkeypatch.setenv("OPENAI_API_KEY", "sample-process-key")
    assert load_settings(env).openai_api_key == "sample-process-key"


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_normalizes_postgresql_urls(scheme: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://reviewer:fake%25password@localhost/clearpath")
    url = database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "fake%password"


def test_rejects_non_postgresql_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///local.db")
    with pytest.raises(RuntimeError, match="must use PostgreSQL"):
        database_url()


def test_malformed_port_has_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost:invalid/clearpath")
    with pytest.raises(RuntimeError, match="must be a valid PostgreSQL URL"):
        database_url()
