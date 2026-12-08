"""Add department-scoped knowledge bases."""

import sqlalchemy as sa
from alembic import op

revision = "0005_knowledge_bases"
down_revision = "0004_departments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_bases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id", ondelete="RESTRICT")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("slug", name="uq_knowledge_bases_slug"),
    )
    op.create_index("ix_knowledge_bases_department_id", "knowledge_bases", ["department_id"])


def downgrade() -> None:
    op.drop_table("knowledge_bases")
