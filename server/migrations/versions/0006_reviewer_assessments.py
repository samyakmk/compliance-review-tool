"""Record human review assessments and optional active handling samples."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_reviewer_assessments"
down_revision: str | None = "0005_lifecycle_receipts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_ACTIONS = (
    "product_published", "policy_published", "version_submitted", "reviewer_assigned",
    "review_queued", "review_started", "review_finished", "decision_recorded", "finding_overridden",
)


def _audit_actions(actions: tuple[str, ...]) -> None:
    name = op.f("ck_audit_events_audit_action")
    op.drop_constraint(name, "audit_events", type_="check")
    quoted = ", ".join(f"'{value}'" for value in actions)
    op.create_check_constraint(name, "audit_events", f"action IN ({quoted})")


def upgrade() -> None:
    _audit_actions((*OLD_ACTIONS, "review_adjusted"))
    op.add_column("review_requests", sa.Column("assessment_id", sa.Uuid()))
    op.create_foreign_key(
        op.f("fk_review_requests_assessment_id_audit_events"),
        "review_requests", "audit_events", ["assessment_id"], ["id"],
    )
    op.create_unique_constraint(
        op.f("uq_review_requests_assessment_id"), "review_requests", ["assessment_id"],
    )
    op.drop_constraint(op.f("ck_review_requests_one_result"), "review_requests", type_="check")
    op.create_check_constraint(
        op.f("ck_review_requests_one_result"), "review_requests",
        "num_nonnulls(run_id, decision_id, override_id, assessment_id) = 1",
    )
    op.add_column("decisions", sa.Column("review_mode", sa.String(8)))
    op.add_column("decisions", sa.Column("handling_seconds", sa.Integer()))
    op.create_check_constraint(
        op.f("ck_decisions_valid_handling_sample"), "decisions",
        "(review_mode IS NULL AND handling_seconds IS NULL) OR "
        "(review_mode IS NOT NULL AND review_mode IN ('assisted', 'manual') "
        "AND handling_seconds IS NOT NULL AND handling_seconds BETWEEN 1 AND 14400)",
    )


def downgrade() -> None:
    # A downgrade must not discard reviewer judgments or measured samples.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM audit_events WHERE action = 'review_adjusted')
                OR EXISTS (SELECT 1 FROM decisions WHERE handling_seconds IS NOT NULL) THEN
                RAISE EXCEPTION 'Reviewer assessments or handling samples exist';
            END IF;
        END $$
    """)
    op.drop_constraint(op.f("ck_decisions_valid_handling_sample"), "decisions", type_="check")
    op.drop_column("decisions", "handling_seconds")
    op.drop_column("decisions", "review_mode")
    op.drop_constraint(op.f("ck_review_requests_one_result"), "review_requests", type_="check")
    op.drop_column("review_requests", "assessment_id")
    op.create_check_constraint(
        op.f("ck_review_requests_one_result"), "review_requests",
        "num_nonnulls(run_id, decision_id, override_id) = 1",
    )
    _audit_actions(OLD_ACTIONS)
