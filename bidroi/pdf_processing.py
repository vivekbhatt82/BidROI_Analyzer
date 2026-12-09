"""Page-aware PDF text, table and optional OCR extraction for Phase 4A."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

import pymupdf


DEFAULT_MIN_TEXT_CHARACTERS = 30
DEFAULT_OCR_DPI = 200


@dataclass
class PageExtraction:
    page_number: int
    text: str
    text_char_count: int
    tables: list[list[list[str | None]]] = field(default_factory=list)
    is_scanned: bool = False
    image_count: int = 0
    ocr_attempted: bool = False
    ocr_used: bool = False
    ocr_error: str | None = None
    table_error: str | None = None


@dataclass
class PDFExtraction:
    filename: str
    page_count: int
    status: str
    pages: list[PageExtraction] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)
    ocr_status: str = "not_needed"
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Return page text with stable, explicit page markers."""
        return "\n\n".join(f"--- Page {page.page_number} ---\n{page.text}" for page in self.pages)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable result suitable for SQLite persistence."""
        result = asdict(self)
        result["text"] = self.text
        return result


def _text_character_count(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def _ocr_page(page: pymupdf.Page, language: str, dpi: int) -> str:
    """Invoke PyMuPDF's Tesseract-backed OCR and return page text."""
    text_page = page.get_textpage_ocr(language=language, dpi=dpi, full=True)
    return page.get_text("text", textpage=text_page, sort=True)


def _tables_on_page(page: pymupdf.Page) -> list[list[list[str | None]]]:
    finder = getattr(page, "find_tables", None)
    if finder is None:
        return []
    found = finder()
    if found is None:
        return []
    tables: list[list[list[str | None]]] = []
    for table in found.tables:
        rows = table.extract()
        tables.append([[None if cell is None else str(cell) for cell in row] for row in rows])
    return tables


def extract_pdf(
    filename: str,
    content: bytes,
    *,
    enable_ocr: bool = True,
    ocr_language: str = "eng",
    ocr_dpi: int = DEFAULT_OCR_DPI,
    min_text_characters: int = DEFAULT_MIN_TEXT_CHARACTERS,
) -> PDFExtraction:
    """Extract text and tables page by page, OCR-ing sparse image pages when possible.

    Scanned-page detection is heuristic: a page with fewer than ``min_text_characters``
    of non-whitespace text and at least one embedded image is marked as scanned. OCR
    uses PyMuPDF's Tesseract integration, so the Tesseract executable and requested
    language data must be installed separately.
    """
    if not filename.lower().endswith(".pdf"):
        return PDFExtraction(filename, 0, "unsupported_file", error="Please upload a PDF file.")
    if not content:
        return PDFExtraction(filename, 0, "empty_file", error="The selected PDF is empty.")
    if b"%PDF-" not in content[:1024]:
        return PDFExtraction(filename, 0, "invalid_pdf", error="The file does not contain a valid PDF header.")

    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        return PDFExtraction(filename, 0, "invalid_pdf", error=f"The PDF could not be opened: {exc}")

    try:
        if document.needs_pass:
            return PDFExtraction(
                filename,
                0,
                "password_protected",
                error="This PDF is password-protected. Remove the password and upload it again.",
            )
        page_count = document.page_count
        if page_count == 0:
            return PDFExtraction(filename, 0, "empty_pdf", error="The PDF contains no pages.")

        result = PDFExtraction(filename, page_count, "extracted")
        ocr_failures = 0
        ocr_attempts = 0
        ocr_successes = 0
        any_text = False

        for page_index in range(page_count):
            page = document.load_page(page_index)
            text = page.get_text("text", sort=True)
            image_count = len(page.get_images(full=True))
            char_count = _text_character_count(text)
            is_scanned = char_count < min_text_characters and image_count > 0
            page_result = PageExtraction(
                page_number=page_index + 1,
                text=text,
                text_char_count=char_count,
                is_scanned=is_scanned,
                image_count=image_count,
            )

            try:
                page_result.tables = _tables_on_page(page)
            except Exception as exc:
                page_result.table_error = f"Table detection failed on page {page_index + 1}: {exc}"
                result.warnings.append(page_result.table_error)

            if is_scanned:
                result.scanned_pages.append(page_index + 1)
                if enable_ocr:
                    page_result.ocr_attempted = True
                    ocr_attempts += 1
                    try:
                        ocr_text = _ocr_page(page, ocr_language, ocr_dpi)
                        ocr_successes += 1
                        if _text_character_count(ocr_text) > char_count:
                            page_result.text = ocr_text
                            page_result.text_char_count = _text_character_count(ocr_text)
                            page_result.ocr_used = True
                    except Exception as exc:
                        ocr_failures += 1
                        message = str(exc)
                        page_result.ocr_error = (
                            "Tesseract OCR is unavailable or its language data is missing."
                            if "tesseract" in message.lower() or "ocr" in message.lower()
                            else f"OCR failed on page {page_index + 1}: {message}"
                        )
                        result.warnings.append(page_result.ocr_error)

            any_text = any_text or bool(page_result.text.strip())
            result.pages.append(page_result)

        if not result.scanned_pages:
            result.ocr_status = "not_needed" if enable_ocr else "disabled"
            result.status = "extracted" if any_text else "no_text_found"
        elif not enable_ocr:
            result.ocr_status = "disabled"
            result.status = "scanned_pages_detected"
        elif ocr_failures:
            result.ocr_status = "unavailable" if ocr_successes == 0 else "partial"
            result.status = "ocr_unavailable" if ocr_successes == 0 else "partial_ocr"
        else:
            result.ocr_status = "completed"
            result.status = "extracted_with_ocr"
        return result
    except Exception as exc:
        return PDFExtraction(filename, 0, "invalid_pdf", error=f"The PDF could not be processed: {exc}")
    finally:
        document.close()
