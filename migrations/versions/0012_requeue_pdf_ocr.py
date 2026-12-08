"""Requeue active scanned PDFs for the new OCR worker."""

from alembic import op

revision = "0012_requeue_pdf_ocr"
down_revision = "0011_pdf_page_numbers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE ingestion_jobs SET status = 'queued', attempt_count = 0, lease_until = NULL, error_code = NULL
        WHERE status = 'failed' AND error_code = 'pdf_requires_ocr'
          AND EXISTS (
              SELECT 1 FROM documents JOIN knowledge_bases ON knowledge_bases.id = documents.knowledge_base_id
              WHERE documents.id = ingestion_jobs.document_id AND documents.media_type = 'application/pdf'
                AND documents.storage_status = 'stored' AND knowledge_bases.is_active
          )
    """)


def downgrade() -> None:
    # Jobs may have been processed since upgrade. Keep those results.
    pass
