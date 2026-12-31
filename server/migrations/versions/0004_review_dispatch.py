"""Track scheduled attempts, automatic retry lineage, and upload request receipts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_review_dispatch"
down_revision: str | None = "0003_review_findings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("review_runs", sa.Column("retry_of_run_id", sa.Uuid()))
    op.add_column(
        "review_runs",
        sa.Column(
            "available_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
    )
    op.create_unique_constraint(
        op.f("uq_review_runs_retry_of_run_id"), "review_runs", ["retry_of_run_id"],
    )
    op.create_foreign_key(
        op.f("fk_review_runs_retry_of_run_id_version_id_review_runs"),
        "review_runs", "review_runs", ["retry_of_run_id", "version_id"], ["id", "version_id"],
    )
    for name, column, status in (
        ("ix_review_runs_available", "available_at", "queued"),
        ("ix_review_runs_started", "started_at", "running"),
    ):
        op.create_index(
            name, "review_runs", [column, "id"], postgresql_where=sa.text(f"status = '{status}'"),
        )
    op.create_table(
        "review_requests",
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column(
            "run_id", sa.Uuid(), sa.ForeignKey("review_runs.id"), nullable=False, unique=True,
        ),
    )
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON review_requests
        FOR EACH ROW EXECUTE FUNCTION clearpath_append_only()
    """)


def downgrade() -> None:
    op.drop_table("review_requests")
    op.drop_index("ix_review_runs_started", table_name="review_runs")
    op.drop_index("ix_review_runs_available", table_name="review_runs")
    op.drop_constraint(
        op.f("fk_review_runs_retry_of_run_id_version_id_review_runs"),
        "review_runs", type_="foreignkey",
    )
    op.drop_constraint(
        op.f("uq_review_runs_retry_of_run_id"), "review_runs", type_="unique",
    )
    op.drop_column("review_runs", "available_at")
    op.drop_column("review_runs", "retry_of_run_id")
