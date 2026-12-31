import subprocess
import sys
from pathlib import Path
from textwrap import dedent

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


def test_pytest_connection_failure_output_contains_no_password(tmp_path: Path) -> None:
    # Exercise the actual failure reporter. The fake driver puts the password in both
    # its call arguments and the exception message, and never opens a network connection.
    case = tmp_path / "test_connection_traceback.py"
    case.write_text(dedent("""
        import os

        import psycopg
        import pytest
        from test_postgres import postgres

        @pytest.fixture(params=["userinfo", "query"], autouse=True)
        def failed_driver(monkeypatch, request):
            password = os.environ["FAKE_TEST_PASSWORD"]
            if request.param == "userinfo":
                url = f"postgresql+psycopg://test:{password}@localhost/postgres"
            else:
                url = f"postgresql+psycopg://test@localhost/postgres?password={password}"
            monkeypatch.setenv("CLEARPATH_TEST_DATABASE_URL", url)

            def fail(**kwargs):
                if kwargs.get("password") == os.environ["FAKE_TEST_PASSWORD"]:
                    print("Driver received the configured password.")
                raise psycopg.OperationalError(f"Driver failure: {kwargs}")

            monkeypatch.setattr(psycopg, "connect", fail)

        def test_failed_connection(postgres):
            pytest.fail("Expected the PostgreSQL fixture to report a connection error.")
    """))
    password = "fake-postgres-password-regression-815"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=long", "--showlocals", str(case)],
        cwd=Path(__file__).resolve().parents[1],
        env={
            "FAKE_TEST_PASSWORD": password,
            "PYTHONPATH": str(Path(__file__).resolve().parent),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        },
        capture_output=True, text=True, check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "2 errors" in output
    assert output.splitlines().count("Driver received the configured password.") == 2
    assert "Could not connect to PostgreSQL" in output
    assert password not in output
