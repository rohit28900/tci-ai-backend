import asyncio
from hashlib import sha256

import pytest

from app.models import Document
from app.services.extraction import extract_chunks
from app.services.pdf_text import ExtractionError, read_pdf_pages


def executable(directory, name, script):
    target = directory / name
    target.write_text("#!/bin/sh\n" + script + "\n")
    target.chmod(0o755)


def test_mixed_pdf_ocr_keeps_original_page_numbers(tmp_path, monkeypatch):
    executable(tmp_path, "pdftotext", "printf 'First page\\f\\fThird page\\f'")
    executable(tmp_path, "pdftoppm", 'test "$2" = 2 && : > "${11}.png"')
    executable(tmp_path, "tesseract", 'test -f "$1" && printf "OCR second page"')
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    data = b"%PDF-test"
    document = Document(media_type="application/pdf", size_bytes=len(data), sha256=sha256(data).hexdigest())
    assert asyncio.run(extract_chunks(document, data)) == [(1, "First page"), (2, "OCR second page"), (3, "Third page")]


def test_pdf_with_no_readable_text_after_ocr(tmp_path, monkeypatch):
    executable(tmp_path, "pdftotext", "printf '\\f\\f'")
    executable(tmp_path, "pdftoppm", 'exit 0')
    executable(tmp_path, "tesseract", 'exit 0')
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    with pytest.raises(ExtractionError, match="pdf_no_extractable_text"):
        asyncio.run(read_pdf_pages(b"%PDF-test"))


def test_ocr_limit_is_checked_before_rendering(tmp_path, monkeypatch):
    executable(tmp_path, "pdftotext", 'for i in 1 2 3; do printf "\\f"; done')
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setattr("app.services.pdf_text.MAX_OCR_PAGES", 2)
    with pytest.raises(ExtractionError, match="pdf_ocr_page_limit_exceeded"):
        asyncio.run(read_pdf_pages(b"%PDF-test"))
