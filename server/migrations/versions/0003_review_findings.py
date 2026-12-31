"""Store automated finding category, uncertainty, and product references."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003_review_findings"
down_revision: str | None = "0002_data_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("category", sa.String(40)))
    op.add_column("findings", sa.Column("uncertainty", sa.Text()))
    op.add_column(
        "findings",
        sa.Column("product_refs", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("findings", "product_refs")
    op.drop_column("findings", "uncertainty")
    op.drop_column("findings", "category")
