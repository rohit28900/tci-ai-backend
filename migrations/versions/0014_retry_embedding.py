"""Retry existing chunks after the embedding response parser fix."""

from alembic import op

revision = "0014_retry_embedding"
down_revision = "0013_pgvector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE ingestion_jobs AS j
        SET status = 'extracted', attempt_count = 0, lease_until = NULL, error_code = NULL
        WHERE j.status = 'failed' AND j.error_code = 'vector_index_unavailable'
          AND EXISTS (
              SELECT 1 FROM documents AS d
              JOIN knowledge_bases AS k ON k.id = d.knowledge_base_id
              JOIN document_chunks AS c ON c.document_id = d.id
              WHERE d.id = j.document_id AND d.storage_status = 'stored' AND k.is_active
          )
    """)


def downgrade() -> None:
    pass
