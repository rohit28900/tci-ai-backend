"""Add a distinct leased vector-indexing state."""

from alembic import op

revision = "0009_indexing_status"
down_revision = "0008_extraction_worker"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", type_="check")
    op.create_check_constraint(
        "status", "ingestion_jobs",
        "status IN ('queued', 'processing', 'extracted', 'indexing', 'ready', 'failed', 'cancelled')",
    )
    op.execute("UPDATE ingestion_jobs SET attempt_count = 0 WHERE status = 'extracted'")


def downgrade() -> None:
    op.execute("UPDATE ingestion_jobs SET status = 'extracted', attempt_count = 0, lease_until = NULL WHERE status = 'indexing'")
    op.drop_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", type_="check")
    op.create_check_constraint(
        "status", "ingestion_jobs", "status IN ('queued', 'processing', 'extracted', 'ready', 'failed', 'cancelled')"
    )
