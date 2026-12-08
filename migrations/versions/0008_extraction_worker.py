"""Add worker leases and extracted document chunks."""

import sqlalchemy as sa
from alembic import op

revision = "0008_extraction_worker"
down_revision = "0007_ingestion_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", type_="check")
    op.create_check_constraint(
        "status", "ingestion_jobs", "status IN ('queued', 'processing', 'extracted', 'ready', 'failed', 'cancelled')"
    )
    op.add_column("ingestion_jobs", sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("ingestion_jobs", sa.Column("lease_until", sa.DateTime(timezone=True)))
    op.add_column("ingestion_jobs", sa.Column("error_code", sa.String(40)))
    op.create_table(
        "document_chunks",
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("document_chunks")
    op.execute("UPDATE ingestion_jobs SET status = 'queued' WHERE status IN ('extracted', 'processing')")
    op.drop_column("ingestion_jobs", "error_code")
    op.drop_column("ingestion_jobs", "lease_until")
    op.drop_column("ingestion_jobs", "attempt_count")
    op.drop_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", type_="check")
    op.create_check_constraint(
        "status", "ingestion_jobs", "status IN ('queued', 'processing', 'ready', 'failed', 'cancelled')"
    )
