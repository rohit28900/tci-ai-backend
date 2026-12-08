"""Store and search document embeddings in PostgreSQL."""

from alembic import op

revision = "0013_pgvector"
down_revision = "0012_requeue_pdf_ocr"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE document_chunk_embeddings (
            document_id uuid NOT NULL,
            ordinal integer NOT NULL,
            fingerprint varchar(64) NOT NULL,
            embedding vector NOT NULL,
            PRIMARY KEY (document_id, ordinal, fingerprint),
            FOREIGN KEY (document_id, ordinal)
                REFERENCES document_chunks (document_id, ordinal) ON DELETE CASCADE
        )
    """)
    op.execute("""
        UPDATE ingestion_jobs AS j
        SET status = 'extracted', attempt_count = 0, lease_until = NULL, error_code = NULL
        WHERE (j.status IN ('ready', 'indexing')
               OR (j.status = 'failed' AND j.error_code IN ('vector_index_unavailable', 'lease_expired')))
          AND EXISTS (
              SELECT 1 FROM documents AS d
              JOIN knowledge_bases AS k ON k.id = d.knowledge_base_id
              JOIN document_chunks AS c ON c.document_id = d.id
              WHERE d.id = j.document_id AND d.storage_status = 'stored' AND k.is_active
          )
    """)


def downgrade() -> None:
    op.drop_table("document_chunk_embeddings")
