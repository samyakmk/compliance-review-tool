"""Allow multiple uploaded assets and Google Drive links per version."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_marketing_assets"
down_revision = "0006_reviewer_assessments"


def upgrade() -> None:
    op.alter_column("submission_versions", "asset_id", nullable=True)
    op.add_column("submission_versions", sa.Column(
        "google_drive_links", postgresql.JSONB(), nullable=False, server_default="[]",
    ))
    op.create_check_constraint(
        op.f("ck_submission_versions_marketing_assets"), "submission_versions",
        "jsonb_typeof(google_drive_links) = 'array' AND "
        "jsonb_array_length(google_drive_links) BETWEEN 0 AND 10 AND "
        "(asset_id IS NOT NULL OR jsonb_array_length(google_drive_links) > 0)",
    )
    op.create_table(
        "version_attachments",
        sa.Column("version_id", sa.Uuid(), sa.ForeignKey(
            "submission_versions.id", deferrable=True, initially="DEFERRED",
        ), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Uuid(), sa.ForeignKey("assets.id"), nullable=False, unique=True),
        sa.CheckConstraint("position BETWEEN 2 AND 10", name="additional_position"),
    )
    op.execute("""
        CREATE TRIGGER preserve_history BEFORE UPDATE OR DELETE ON version_attachments
        FOR EACH ROW EXECUTE FUNCTION clearpath_append_only()
    """)
    op.execute("""
        CREATE FUNCTION clearpath_new_version_attachment() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (SELECT 1 FROM submission_versions WHERE id = NEW.version_id) THEN
                RAISE EXCEPTION 'Version attachments must be set at submission'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER attach_to_new_version BEFORE INSERT ON version_attachments
        FOR EACH ROW EXECUTE FUNCTION clearpath_new_version_attachment()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM version_attachments) OR EXISTS (
                SELECT 1 FROM submission_versions WHERE google_drive_links <> '[]'::jsonb
            ) THEN
                RAISE EXCEPTION 'Multi-asset submissions or Google Drive links exist';
            END IF;
        END $$
    """)
    op.drop_table("version_attachments")
    op.execute("DROP FUNCTION clearpath_new_version_attachment()")
    op.drop_constraint(
        op.f("ck_submission_versions_marketing_assets"), "submission_versions", type_="check",
    )
    op.drop_column("submission_versions", "google_drive_links")
    op.alter_column("submission_versions", "asset_id", nullable=False)
