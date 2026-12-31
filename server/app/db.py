from collections.abc import Iterator
from functools import lru_cache

from psycopg import OperationalError
from pydantic import SecretStr
from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import URL, Dialect, Engine, make_url
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import Pool

from app.config import load_settings


class Base(DeclarativeBase):
    """Attach database models to this metadata for Alembic."""

    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def database_url() -> URL:
    settings = load_settings()
    if not settings.database_url:
        raise RuntimeError("Set DATABASE_URL in the root .env or server environment.")
    return parse_postgres_url(SecretStr(settings.database_url))


def parse_postgres_url(value: SecretStr) -> URL:
    url: URL | None
    try:
        url = make_url(value.get_secret_value())
    except (ArgumentError, ValueError):
        url = None
    if url is None:
        raise RuntimeError("DATABASE_URL must be a valid PostgreSQL URL.")
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise RuntimeError("DATABASE_URL must use PostgreSQL with the psycopg driver.")
    return url.set(drivername="postgresql+psycopg")


class _PostgresConnector:
    def __init__(self, url: URL) -> None:
        self._url = url

    def open(self, dialect: Dialect) -> DBAPIConnection:
        args, kwargs = dialect.create_connect_args(self._url)
        return dialect.connect(*args, **kwargs)


def create_database_engine(
    url: URL, *, poolclass: type[Pool] | None = None, pool_pre_ping: bool = False,
) -> Engine:
    connector = _PostgresConnector(url)

    def connect() -> DBAPIConnection:
        try:
            return connector.open(engine.dialect)
        except Exception:
            # Driver messages and traceback frames can contain the raw connection arguments.
            pass
        # Raise outside the handler so the credential-bearing exception is not even chained.
        raise OperationalError(
            "Could not connect to PostgreSQL. Check the server and database configuration."
        )

    # Only the connector needs the full URL. Keep credentials out of engine diagnostics.
    url = url.difference_update_query(("password", "sslpassword", "conninfo"))
    engine = create_engine(
        url,
        creator=connect, poolclass=poolclass, pool_pre_ping=pool_pre_ping, hide_parameters=True,
    )
    return engine


@lru_cache(maxsize=1)
def session_factory(url: URL) -> sessionmaker[Session]:
    engine = create_database_engine(url, pool_pre_ping=True)
    return sessionmaker(engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with session_factory(database_url())() as session:
        yield session
