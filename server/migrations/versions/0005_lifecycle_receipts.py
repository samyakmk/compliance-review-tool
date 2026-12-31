"""Extend account-scoped mutation receipts to human decisions and overrides."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_lifecycle_receipts"
down_revision: str | None = "0004_review_dispatch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column, table in (("decision_id", "decisions"), ("override_id", "finding_overrides")):
        op.add_column("review_requests", sa.Column(column, sa.Uuid()))
        op.create_foreign_key(
            op.f(f"fk_review_requests_{column}_{table}"),
            "review_requests", table, [column], ["id"],
        )
        op.create_unique_constraint(
            op.f(f"uq_review_requests_{column}"), "review_requests", [column],
        )
    op.alter_column("review_requests", "run_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_review_requests_one_result"), "review_requests",
        "num_nonnulls(run_id, decision_id, override_id) = 1",
    )


def downgrade() -> None:
    # Preserve all decisions and overrides. The older schema can store only run receipts.
    op.execute("DROP TRIGGER preserve_history ON review_requests")
    op.execute("DELETE FROM review_requests WHERE run_id IS NULL")
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON review_requests
        FOR EACH ROW EXECUTE FUNCTION clearpath_append_only()
    """)
    op.drop_constraint(op.f("ck_review_requests_one_result"), "review_requests", type_="check")
    op.alter_column("review_requests", "run_id", nullable=False)
    op.drop_column("review_requests", "override_id")
    op.drop_column("review_requests", "decision_id")
