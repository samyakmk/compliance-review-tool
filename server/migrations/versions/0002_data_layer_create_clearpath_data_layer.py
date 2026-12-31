"""Create ClearPath data layer"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_data_layer"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


APPEND_ONLY = (
    "organizations",
    "products",
    "product_revisions",
    "policies",
    "policy_revisions",
    "assets",
    "submission_versions",
    "findings",
    "decisions",
    "finding_overrides",
    "audit_events",
)


def _record_columns() -> tuple[sa.Column[UUID], sa.Column[datetime]]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
    )


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=127), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "sha256 = encode(sha256(content), 'hex')", name=op.f("ck_assets_content_digest")
        ),
        sa.CheckConstraint(
            "size_bytes = octet_length(content)", name=op.f("ck_assets_content_length")
        ),
        sa.CheckConstraint("size_bytes BETWEEN 1 AND 5242880", name=op.f("ck_assets_size_limit")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assets")),
    )
    op.create_table(
        "organizations",
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "internal_team",
                "affiliate",
                name="organization_kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("slug", name=op.f("uq_organizations_slug")),
    )
    op.create_table(
        "policies",
        sa.Column("code", sa.String(length=80), nullable=False),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policies")),
        sa.UniqueConstraint("code", name=op.f("uq_policies_code")),
    )
    op.create_table(
        "products",
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "personal_loan",
                "credit_card",
                "mortgage_prequalification",
                name="category",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        *_record_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_products")),
        sa.UniqueConstraint("code", name=op.f("uq_products_code")),
    )
    op.create_table(
        "accounts",
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "submitter",
                "reviewer",
                "policy_admin",
                name="role",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=True),
        *_record_columns(),
        sa.CheckConstraint(
            "(role = 'submitter') = (organization_id IS NOT NULL)",
            name=op.f("ck_accounts_submitter_membership"),
        ),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_accounts_normalized_email")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_accounts_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        sa.UniqueConstraint("email", name=op.f("uq_accounts_email")),
        sa.UniqueConstraint("token_digest", name=op.f("uq_accounts_token_digest")),
    )
    op.create_table(
        "policy_revisions",
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "regulatory",
                "internal",
                name="policy_kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("requirement", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "personal_loan",
                "credit_card",
                "mortgage_prequalification",
                name="category",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column(
            "channel",
            sa.Enum(
                "email",
                "paid_social",
                "landing_page",
                "print",
                "other",
                name="channel",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column(
            "organization_kind",
            sa.Enum(
                "internal_team",
                "affiliate",
                name="organization_kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("published_by_id", sa.Uuid(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint("revision > 0", name=op.f("ck_policy_revisions_positive_revision")),
        sa.ForeignKeyConstraint(
            ["policy_id"], ["policies.id"], name=op.f("fk_policy_revisions_policy_id_policies")
        ),
        sa.ForeignKeyConstraint(
            ["published_by_id"],
            ["accounts.id"],
            name=op.f("fk_policy_revisions_published_by_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_revisions")),
        sa.UniqueConstraint(
            "policy_id", "revision", name=op.f("uq_policy_revisions_policy_id_revision")
        ),
    )
    op.create_table(
        "product_revisions",
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("terms", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("claims", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("disclosures", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_by_id", sa.Uuid(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint("revision > 0", name=op.f("ck_product_revisions_positive_revision")),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], name=op.f("fk_product_revisions_product_id_products")
        ),
        sa.ForeignKeyConstraint(
            ["published_by_id"],
            ["accounts.id"],
            name=op.f("fk_product_revisions_published_by_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_revisions")),
        sa.UniqueConstraint("id", "product_id", name=op.f("uq_product_revisions_id_product_id")),
        sa.UniqueConstraint(
            "product_id", "revision", name=op.f("uq_product_revisions_product_id_revision")
        ),
    )
    op.create_table(
        "submissions",
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        *_record_columns(),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["accounts.id"], name=op.f("fk_submissions_created_by_id_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_submissions_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], name=op.f("fk_submissions_product_id_products")
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["accounts.id"], name=op.f("fk_submissions_reviewer_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submissions")),
        sa.UniqueConstraint("id", "product_id", name=op.f("uq_submissions_id_product_id")),
    )
    op.create_index(
        op.f("ix_submissions_organization_id"), "submissions", ["organization_id"], unique=False
    )
    op.create_index(
        op.f("ix_submissions_reviewer_id"), "submissions", ["reviewer_id"], unique=False
    )
    op.create_table(
        "submission_versions",
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(
                "email",
                "paid_social",
                "landing_page",
                "print",
                "other",
                name="channel",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("audience", sa.String(length=200), nullable=False),
        sa.Column("campaign_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_record_columns(),
        sa.CheckConstraint("number > 0", name=op.f("ck_submission_versions_positive_number")),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["assets.id"], name=op.f("fk_submission_versions_asset_id_assets")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["accounts.id"],
            name=op.f("fk_submission_versions_created_by_id_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_id", "product_id"],
            ["submissions.id", "submissions.product_id"],
            name=op.f("fk_submission_versions_submission_id_product_id_submissions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_versions")),
        sa.UniqueConstraint("asset_id", name=op.f("uq_submission_versions_asset_id")),
        sa.UniqueConstraint("id", "product_id", name=op.f("uq_submission_versions_id_product_id")),
        sa.UniqueConstraint(
            "submission_id", "number", name=op.f("uq_submission_versions_submission_id_number")
        ),
    )
    op.create_table(
        "review_runs",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("product_revision_id", sa.Uuid(), nullable=False),
        sa.Column("policies", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=False),
        sa.Column("engine_version", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "succeeded",
                "failed",
                name="run_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "summary", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("error", sa.Text(), nullable=True),
        *_record_columns(),
        sa.CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND finished_at IS NULL AND error IS NULL "
            "AND summary IS NULL) OR (status = 'running' AND started_at IS NOT NULL AND "
            "finished_at IS NULL AND error IS NULL AND summary IS NULL) OR (status = 'succeeded' "
            "AND started_at IS NOT NULL AND finished_at IS NOT NULL AND error IS NULL AND "
            "summary IS NOT NULL) OR (status = 'failed' AND finished_at IS NOT NULL AND error IS "
            "NOT NULL AND summary IS NULL)",
            name=op.f("ck_review_runs_status_fields"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(policies) = 'object'", name=op.f("ck_review_runs_policy_snapshot_object")
        ),
        sa.CheckConstraint("attempt > 0", name=op.f("ck_review_runs_positive_attempt")),
        sa.ForeignKeyConstraint(
            ["product_revision_id", "product_id"],
            ["product_revisions.id", "product_revisions.product_id"],
            name=op.f("fk_review_runs_product_revision_id_product_id_product_revisions"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_id"],
            ["accounts.id"],
            name=op.f("fk_review_runs_requested_by_id_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id", "product_id"],
            ["submission_versions.id", "submission_versions.product_id"],
            name=op.f("fk_review_runs_version_id_product_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_runs")),
        sa.UniqueConstraint("id", "version_id", name=op.f("uq_review_runs_id_version_id")),
        sa.UniqueConstraint(
            "version_id", "attempt", name=op.f("uq_review_runs_version_id_attempt")
        ),
    )
    op.create_index(
        "uq_review_runs_open_version",
        "review_runs",
        ["version_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_table(
        "audit_events",
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column(
            "action",
            sa.Enum(
                "product_published",
                "policy_published",
                "version_submitted",
                "reviewer_assigned",
                "review_queued",
                "review_started",
                "review_finished",
                "decision_recorded",
                "finding_overridden",
                name="audit_action",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "run_id IS NULL OR version_id IS NOT NULL",
            name=op.f("ck_audit_events_run_requires_version"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["accounts.id"], name=op.f("fk_audit_events_actor_id_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "version_id"],
            ["review_runs.id", "review_runs.version_id"],
            name=op.f("fk_audit_events_run_id_version_id_review_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["submission_versions.id"],
            name=op.f("fk_audit_events_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_version_id"), "audit_events", ["version_id"], unique=False
    )
    op.create_table(
        "decisions",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column(
            "outcome",
            sa.Enum(
                "approved",
                "changes_requested",
                "escalated",
                name="outcome",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint("length(btrim(reason)) > 0", name=op.f("ck_decisions_reason_required")),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["accounts.id"], name=op.f("fk_decisions_reviewer_id_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "version_id"],
            ["review_runs.id", "review_runs.version_id"],
            name=op.f("fk_decisions_run_id_version_id_review_runs"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["submission_versions.id"],
            name=op.f("fk_decisions_version_id_submission_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
    )
    op.create_index(op.f("ix_decisions_version_id"), "decisions", ["version_id"], unique=False)
    op.create_table(
        "review_steps",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "succeeded",
                "failed",
                name="step_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "result", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        *_record_columns(),
        sa.CheckConstraint(
            "(status = 'running' AND finished_at IS NULL AND error IS NULL AND result IS NULL) "
            "OR (status = 'succeeded' AND finished_at IS NOT NULL AND error IS NULL AND result "
            "IS NOT NULL) OR (status = 'failed' AND finished_at IS NOT NULL AND error IS NOT "
            "NULL)",
            name=op.f("ck_review_steps_status_fields"),
        ),
        sa.CheckConstraint("position BETWEEN 1 AND 7", name=op.f("ck_review_steps_stage_position")),
        sa.ForeignKeyConstraint(
            ["run_id"], ["review_runs.id"], name=op.f("fk_review_steps_run_id_review_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_steps")),
        sa.UniqueConstraint("id", "run_id", name=op.f("uq_review_steps_id_run_id")),
        sa.UniqueConstraint("run_id", "position", name=op.f("uq_review_steps_run_id_position")),
    )
    op.create_table(
        "findings",
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("policy_code", sa.String(length=80), nullable=True),
        sa.Column(
            "severity",
            sa.Enum(
                "low", "medium", "high", name="severity", native_enum=False, create_constraint=True
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("correction", sa.Text(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "jsonb_array_length(evidence) > 0", name=op.f("ck_findings_has_evidence")
        ),
        sa.ForeignKeyConstraint(
            ["step_id", "run_id"],
            ["review_steps.id", "review_steps.run_id"],
            name=op.f("fk_findings_step_id_run_id_review_steps"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_findings")),
        sa.UniqueConstraint("id", "run_id", name=op.f("uq_findings_id_run_id")),
    )
    op.create_index("ix_findings_run_id", "findings", ["run_id"], unique=False)
    op.create_table(
        "finding_overrides",
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=False),
        sa.Column(
            "disposition",
            sa.Enum(
                "dismissed",
                "reinstated",
                name="disposition",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        *_record_columns(),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0", name=op.f("ck_finding_overrides_reason_required")
        ),
        sa.ForeignKeyConstraint(
            ["finding_id", "run_id"],
            ["findings.id", "findings.run_id"],
            name=op.f("fk_finding_overrides_finding_id_run_id_findings"),
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["accounts.id"], name=op.f("fk_finding_overrides_reviewer_id_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "version_id"],
            ["review_runs.id", "review_runs.version_id"],
            name=op.f("fk_finding_overrides_run_id_version_id_review_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding_overrides")),
    )
    op.create_index(
        op.f("ix_finding_overrides_finding_id"), "finding_overrides", ["finding_id"], unique=False
    )
    op.create_index(
        op.f("ix_finding_overrides_version_id"), "finding_overrides", ["version_id"], unique=False
    )

    _protect_history()


def _protect_history() -> None:
    op.execute("""
        CREATE FUNCTION clearpath_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '23514';
        END;
        $$
    """)
    for table in APPEND_ONLY:
        op.execute(f"""
            CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION clearpath_append_only()
        """)

    op.execute("""
        CREATE FUNCTION clearpath_protect_fields() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' OR to_jsonb(OLD) - TG_ARGV IS DISTINCT FROM
                to_jsonb(NEW) - TG_ARGV THEN
                RAISE EXCEPTION '% history cannot change', TG_TABLE_NAME USING ERRCODE = '23514';
            END IF;

            CASE TG_TABLE_NAME
                WHEN 'review_runs' THEN
                    IF NOT (
                        (OLD.status = 'queued' AND NEW.status IN ('running', 'failed')) OR
                        (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed')
                            AND NEW.started_at IS NOT DISTINCT FROM OLD.started_at)
                    ) THEN
                        RAISE EXCEPTION 'Invalid review run transition' USING ERRCODE = '23514';
                    END IF;
                WHEN 'review_steps' THEN
                    IF NOT (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed')) THEN
                        RAISE EXCEPTION 'Invalid review step transition' USING ERRCODE = '23514';
                    END IF;
                ELSE
                    NULL;
            END CASE;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON submissions
        FOR EACH ROW EXECUTE FUNCTION clearpath_protect_fields('reviewer_id', 'due_on')
    """)
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON review_runs
        FOR EACH ROW EXECUTE FUNCTION clearpath_protect_fields(
            'status', 'started_at', 'finished_at', 'summary', 'error'
        )
    """)
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON review_steps
        FOR EACH ROW EXECUTE FUNCTION clearpath_protect_fields(
            'status', 'finished_at', 'result', 'evidence', 'error'
        )
    """)

    op.execute("""
        CREATE FUNCTION clearpath_require_open_execution()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            run_status text;
            captured_policies jsonb;
            step_status text;
        BEGIN
            SELECT status, policies INTO run_status, captured_policies
                FROM review_runs WHERE id = NEW.run_id FOR SHARE;
            IF run_status IS DISTINCT FROM 'running' THEN
                RAISE EXCEPTION 'Review run must be running' USING ERRCODE = '23514';
            END IF;

            IF TG_TABLE_NAME = 'findings' THEN
                SELECT status INTO step_status FROM review_steps
                    WHERE id = NEW.step_id AND run_id = NEW.run_id FOR SHARE;
                IF step_status IS DISTINCT FROM 'running' THEN
                    RAISE EXCEPTION 'Review step must be running' USING ERRCODE = '23514';
                END IF;
                IF NEW.policy_code IS NOT NULL AND NOT (captured_policies ? NEW.policy_code) THEN
                    RAISE EXCEPTION 'Finding policy must be in the captured catalog'
                        USING ERRCODE = '23514';
                END IF;
            ELSIF NEW.status <> 'running' THEN
                RAISE EXCEPTION 'Review step must begin running' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    for table in ("review_steps", "findings"):
        op.execute(f"""
            CREATE TRIGGER require_open_execution BEFORE INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION clearpath_require_open_execution()
        """)


def downgrade() -> None:
    op.drop_index(op.f("ix_finding_overrides_version_id"), table_name="finding_overrides")
    op.drop_index(op.f("ix_finding_overrides_finding_id"), table_name="finding_overrides")
    op.drop_table("finding_overrides")
    op.drop_index("ix_findings_run_id", table_name="findings")
    op.drop_table("findings")
    op.drop_table("review_steps")
    op.drop_index(op.f("ix_decisions_version_id"), table_name="decisions")
    op.drop_table("decisions")
    op.drop_index(op.f("ix_audit_events_version_id"), table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index(
        "uq_review_runs_open_version",
        table_name="review_runs",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_table("review_runs")
    op.drop_table("submission_versions")
    op.drop_index(op.f("ix_submissions_reviewer_id"), table_name="submissions")
    op.drop_index(op.f("ix_submissions_organization_id"), table_name="submissions")
    op.drop_table("submissions")
    op.drop_table("product_revisions")
    op.drop_table("policy_revisions")
    op.drop_table("accounts")
    op.drop_table("products")
    op.drop_table("policies")
    op.drop_table("organizations")
    op.drop_table("assets")
    op.execute("DROP FUNCTION clearpath_require_open_execution()")
    op.execute("DROP FUNCTION clearpath_protect_fields()")
    op.execute("DROP FUNCTION clearpath_append_only()")
