import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    database_url: str | None = field(repr=False)
    openai_api_key: str | None = field(repr=False)
    openai_review_model: str = "gpt-5.4-mini"
    demo_mode: bool = False


def load_settings(env_file: Path = REPO_ROOT / ".env") -> Settings:
    values = dotenv_values(env_file)
    return Settings(
        demo_mode=os.environ.get("CLEARPATH_DEMO_MODE", values.get("CLEARPATH_DEMO_MODE")) == "1",
        database_url=os.environ.get("DATABASE_URL", values.get("DATABASE_URL")) or None,
        openai_api_key=os.environ.get("OPENAI_API_KEY", values.get("OPENAI_API_KEY")) or None,
        openai_review_model=(
            os.environ.get("OPENAI_REVIEW_MODEL", values.get("OPENAI_REVIEW_MODEL"))
            or "gpt-5.4-mini"
        ),
    )
