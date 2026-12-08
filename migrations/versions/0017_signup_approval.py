"""Require approval for self-service accounts."""

from alembic import op
import sqlalchemy as sa

revision = "0017_signup_approval"
down_revision = "0016_document_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("signup_pending", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_check_constraint(
        op.f("ck_users_pending_signup"), "users", "NOT signup_pending OR (NOT is_active AND NOT is_admin)"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_pending_signup"), "users", type_="check")
    op.drop_column("users", "signup_pending")
