from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase

from app.config import load_settings


class Base(DeclarativeBase):
    """Attach database models to this metadata for Alembic."""


def database_url() -> URL:
    value = load_settings().database_url
    if not value:
        raise RuntimeError("Set DATABASE_URL in the root .env or server environment.")
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError("DATABASE_URL must be a valid PostgreSQL URL.") from None
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise RuntimeError("DATABASE_URL must use PostgreSQL with the psycopg driver.")
    return url.set(drivername="postgresql+psycopg")
