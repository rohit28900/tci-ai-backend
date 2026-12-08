"""Record PDF chunk page numbers and requeue previously unsupported PDFs."""

import sqlalchemy as sa
from alembic import op

revision = "0011_pdf_page_numbers"
down_revision = "0010_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("page_number", sa.Integer(), nullable=True))
    op.execute("""
        UPDATE ingestion_jobs SET status = 'queued', attempt_count = 0, lease_until = NULL, error_code = NULL
        WHERE status = 'failed' AND error_code = 'unsupported_extraction_format'
          AND EXISTS (
              SELECT 1 FROM documents JOIN knowledge_bases ON knowledge_bases.id = documents.knowledge_base_id
              WHERE documents.id = ingestion_jobs.document_id AND documents.media_type = 'application/pdf'
                AND documents.storage_status = 'stored' AND knowledge_bases.is_active
          )
    """)


def downgrade() -> None:
    op.drop_column("document_chunks", "page_number")
