"""Restore the checked-in fictional baseline within the active ClearPath schema."""

from ipaddress import ip_address

from psycopg import Connection, Error
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth import AccessDenied, StateConflict
from app.catalog import CATALOG_LOCK
from app.db import Base
from app.demo import EXAMPLES, seed_demo_submissions
from app.seed import POLICIES, PRODUCTS, SeedResult, seed_reference_data


def restore_demo_defaults(session: Session) -> int:
    """Clear and reseed the demo in the caller's transaction."""
    connection = session.connection()
    driver = connection.connection.driver_connection
    if not isinstance(driver, Connection):
        raise AccessDenied("Restore requires a local PostgreSQL demo database.")
    host_address = driver.info.hostaddr
    local = (
        ip_address(host_address).is_loopback if host_address else driver.info.host.startswith("/")
    )
    if not local:
        raise AccessDenied("Restore requires a local PostgreSQL demo database.")

    schema = session.scalar(select(func.current_schema()))
    if not schema:
        raise StateConflict("The ClearPath database schema is unavailable.")
    if not session.scalar(select(func.pg_try_advisory_xact_lock(CATALOG_LOCK))):
        raise StateConflict("The demo is busy. Try restoring again in a moment.")

    quote = connection.dialect.identifier_preparer.quote_identifier
    # Only ClearPath's model tables in the active schema. RESTRICT protects unrelated tables.
    tables = ", ".join(
        f"ONLY {quote(schema)}.{quote(table.name)}" for table in Base.metadata.sorted_tables
    )
    connection.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
    try:
        connection.exec_driver_sql(f"TRUNCATE TABLE {tables} RESTART IDENTITY RESTRICT")
    except DBAPIError as error:
        if isinstance(error.orig, Error) and error.orig.sqlstate in {"55P03", "40P01"}:
            raise StateConflict("The demo is busy. Try restoring again in a moment.") from None
        raise

    seeded = seed_reference_data(session)
    submissions = seed_demo_submissions(session)
    if seeded != SeedResult(len(PRODUCTS), len(POLICIES)) or submissions != len(EXAMPLES):
        raise StateConflict("The demo baseline is incomplete. The restore was rolled back.")
    return submissions
