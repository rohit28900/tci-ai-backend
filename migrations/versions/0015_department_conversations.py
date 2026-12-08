"""Add department-scoped chat history."""

from alembic import op
import sqlalchemy as sa

revision = "0015_department_conversations"
down_revision = "0014_retry_embedding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("department_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_conversations_department", "conversations", "departments",
        ["department_id"], ["id"], ondelete="RESTRICT",
    )
    op.alter_column("conversations", "knowledge_base_id", nullable=True)
    op.create_check_constraint(
        "ck_conversations_scope", "conversations",
        "(knowledge_base_id IS NULL) <> (department_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_conversations_scope", "conversations", type_="check")
    op.alter_column("conversations", "knowledge_base_id", nullable=False)
    op.drop_column("conversations", "department_id")
