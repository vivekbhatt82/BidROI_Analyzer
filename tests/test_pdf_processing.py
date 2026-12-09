from __future__ import annotations

import io

import pymupdf
import pytest
from PIL import Image, ImageDraw

import bidroi.pdf_processing as pdf_processing
from bidroi.pdf_processing import extract_pdf


def make_text_pdf(*page_texts: str) -> bytes:
    document = pymupdf.open()
    for text in page_texts:
        page = document.new_page()
        page.insert_text((72, 72), text)
    return document.tobytes()


def make_scanned_pdf() -> bytes:
    image = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(image).text((40, 60), "Scanned tender page", fill="black")
    image_buffer = io.BytesIO()
    image.save(image_buffer, format="PNG")

    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(page.rect, stream=image_buffer.getvalue())
    return document.tobytes()


def test_extracts_text_with_source_page_numbers():
    result = extract_pdf("terms.pdf", make_text_pdf("Eligibility criteria", "Payment terms"), enable_ocr=False)

    assert result.status == "extracted"
    assert result.page_count == 2
    assert [page.page_number for page in result.pages] == [1, 2]
    assert "Eligibility criteria" in result.pages[0].text
    assert "Payment terms" in result.pages[1].text
    assert "Page 2" in result.text


def test_extracts_tables_and_keeps_them_on_their_source_page():
    document = pymupdf.open()
    page = document.new_page()
    x_positions = (72, 200, 330)
    y_positions = (72, 105, 138)
    for x in x_positions:
        page.draw_line((x, y_positions[0]), (x, y_positions[-1]))
    for y in y_positions:
        page.draw_line((x_positions[0], y), (x_positions[-1], y))
    page.insert_text((82, 95), "Item")
    page.insert_text((210, 95), "Qty")
    page.insert_text((82, 128), "Router")
    page.insert_text((210, 128), "12")

    result = extract_pdf("schedule.pdf", document.tobytes(), enable_ocr=False)

    assert result.page_count == 1
    assert result.pages[0].tables
    assert any("Router" in str(row) for table in result.pages[0].tables for row in table)


def test_detects_scanned_page_and_uses_ocr_fallback(monkeypatch):
    monkeypatch.setattr(pdf_processing, "_ocr_page", lambda page, language, dpi: "Recognized tender text")

    result = extract_pdf("scan.pdf", make_scanned_pdf())

    assert result.scanned_pages == [1]
    assert result.pages[0].is_scanned is True
    assert result.pages[0].ocr_attempted is True
    assert result.pages[0].ocr_used is True
    assert result.pages[0].text == "Recognized tender text"
    assert result.status == "extracted_with_ocr"


def test_scanned_page_reports_gracefully_when_tesseract_is_unavailable(monkeypatch):
    def no_tesseract(page, language, dpi):
        raise RuntimeError("Tesseract OCR is not installed")

    monkeypatch.setattr(pdf_processing, "_ocr_page", no_tesseract)
    result = extract_pdf("scan.pdf", make_scanned_pdf())

    assert result.scanned_pages == [1]
    assert result.status == "ocr_unavailable"
    assert result.ocr_status == "unavailable"
    assert "Tesseract OCR is unavailable" in result.pages[0].ocr_error


@pytest.mark.parametrize(
    ("filename", "content", "expected_status"),
    [
        ("tender.docx", b"not a pdf", "unsupported_file"),
        ("empty.pdf", b"", "empty_file"),
        ("broken.pdf", b"%PDF-1.7\nnot a valid PDF document", "invalid_pdf"),
    ],
)
def test_handles_unsupported_empty_and_corrupted_files(filename, content, expected_status):
    result = extract_pdf(filename, content)

    assert result.status == expected_status
    assert result.error
    assert result.page_count == 0


def test_handles_password_protected_pdf():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Confidential tender")
    encrypted = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )

    result = extract_pdf("protected.pdf", encrypted)

    assert result.status == "password_protected"
    assert "password-protected" in result.error
    assert result.page_count == 0


def test_handles_blank_page_without_marking_it_as_scanned():
    document = pymupdf.open()
    document.new_page()

    result = extract_pdf("zero-pages.pdf", document.tobytes())

    assert result.status == "no_text_found"
    assert result.page_count == 1
    assert result.scanned_pages == []
