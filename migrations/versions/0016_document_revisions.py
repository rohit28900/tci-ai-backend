"""Track explicit replacements for published documents."""

from alembic import op
import sqlalchemy as sa

revision = "0016_document_revisions"
down_revision = "0015_department_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("replaces_document_id", sa.Uuid()))
    op.create_foreign_key("fk_documents_replaces", "documents", "documents",
                          ["replaces_document_id"], ["id"], ondelete="RESTRICT")
    op.add_column("documents", sa.Column("superseded_at", sa.DateTime(timezone=True)))
    op.add_column("documents", sa.Column("version", sa.Integer(), server_default="1", nullable=False))


def downgrade() -> None:
    op.drop_column("documents", "version")
    op.drop_column("documents", "superseded_at")
    op.drop_constraint("fk_documents_replaces", "documents", type_="foreignkey")
    op.drop_column("documents", "replaces_document_id")
