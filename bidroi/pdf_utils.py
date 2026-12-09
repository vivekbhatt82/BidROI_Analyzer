"""Lightweight upload validation helpers."""


def validate_pdf(filename: str, content: bytes) -> tuple[bool, str]:
    if not filename.lower().endswith(".pdf"):
        return False, "Please upload a PDF file."
    if not content:
        return False, "The selected PDF is empty."
    if b"%PDF-" not in content[:1024]:
        return False, "This file does not appear to contain a valid PDF header."
    return True, "PDF accepted for document processing."
