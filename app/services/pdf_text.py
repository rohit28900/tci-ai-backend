import asyncio
import tempfile
from pathlib import Path

from anyio import to_thread

MAX_OUTPUT_BYTES = 4_000_000
MAX_PAGES = 200
MAX_OCR_PAGES = 20
PDF_TIMEOUT_SECONDS = 30
OCR_TIMEOUT_SECONDS = 120


class ExtractionError(Exception):
    pass


async def run_pdf_tool(
    command: list[str], *, limit: int, timeout: int, error_prefix: str,
) -> bytes:
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ExtractionError(f"{error_prefix}_unavailable") from exc

    try:
        async with asyncio.timeout(timeout):
            try:
                await process.stdout.readexactly(limit + 1)
            except asyncio.IncompleteReadError as exc:
                output = exc.partial
            else:
                raise ExtractionError(f"{error_prefix}_output_limit")
            if await process.wait():
                raise ExtractionError(f"{error_prefix}_failed")
            return output
    except TimeoutError as exc:
        raise ExtractionError(f"{error_prefix}_timeout") from exc
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.communicate()


def decode_text(output: bytes) -> str:
    try:
        return output.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError("invalid_document_text") from exc


async def ocr_pages(original: Path, pages: list[str], blank_positions: list[int]) -> None:
    if len(blank_positions) > MAX_OCR_PAGES:
        raise ExtractionError("pdf_ocr_page_limit_exceeded")
    output_prefix = original.parent / "ocr-page"
    image = output_prefix.with_suffix(".png")
    try:
        async with asyncio.timeout(OCR_TIMEOUT_SECONDS):
            for position in blank_positions:
                page = str(position + 1)
                try:
                    await run_pdf_tool(
                        ["pdftoppm", "-f", page, "-l", page, "-singlefile", "-gray",
                         "-scale-to", "2400", "-png", str(original), str(output_prefix)],
                        limit=1024, timeout=20, error_prefix="pdf_render",
                    )
                    result = await run_pdf_tool(
                        ["tesseract", str(image), "stdout", "-l", "eng"],
                        limit=200_000, timeout=20, error_prefix="pdf_ocr",
                    )
                    pages[position] = decode_text(result).strip()
                finally:
                    image.unlink(missing_ok=True)
    except TimeoutError as exc:
        raise ExtractionError("pdf_ocr_timeout") from exc


async def read_pdf_pages(data: bytes) -> list[str]:
    # Native tools receive private local paths without shell interpolation.
    with tempfile.TemporaryDirectory(prefix="tci-pdf-") as directory:
        original = Path(directory) / "document.pdf"
        await to_thread.run_sync(original.write_bytes, data)
        output = await run_pdf_tool(
            ["pdftotext", "-f", "1", "-l", str(MAX_PAGES + 1), "-enc", "UTF-8", str(original), "-"],
            limit=MAX_OUTPUT_BYTES, timeout=PDF_TIMEOUT_SECONDS, error_prefix="pdf_extraction",
        )
        # Poppler includes a form-feed after each rendered page.
        pages = decode_text(output).removesuffix("\f").split("\f")
        if len(pages) > MAX_PAGES:
            raise ExtractionError("pdf_page_limit_exceeded")
        blank_positions = [position for position, page in enumerate(pages) if not page.strip()]
        if blank_positions:
            await ocr_pages(original, pages, blank_positions)
        if not any(page.strip() for page in pages):
            raise ExtractionError("pdf_no_extractable_text")
        return pages
