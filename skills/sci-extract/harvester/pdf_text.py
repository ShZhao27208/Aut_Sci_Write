"""Convert a downloaded academic PDF into the harvester document model."""

from __future__ import annotations

import re
from pathlib import Path

from .identify import normalize_doi
from .jats import Document, Section

MIN_PDF_SIZE = 10_000
MIN_BODY_WORDS = 200
_DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9<>\[\]+]+", re.IGNORECASE)


def parse(
    path: Path,
    *,
    expected_doi: str = "",
    expected_page_count: int | None = None,
) -> Document:
    """Extract readable page text and conservative section boundaries."""
    document = Document(schema="pdf-extracted")
    try:
        try:
            import pymupdf as fitz
        except ImportError:  # PyMuPDF < 1.24 exposes only the legacy module name.
            import fitz
    except ImportError:
        document.parse_errors.append("PyMuPDF is not installed")
        return document

    try:
        pdf = fitz.open(path)
    except Exception as exc:  # noqa: BLE001 - PyMuPDF exposes several exception types
        document.parse_errors.append(f"PDF open failed: {exc}")
        return document

    actual_page_count = len(pdf)
    pages: list[str] = []
    try:
        for page in pdf:
            text = page.get_text("text", sort=True)
            pages.append(_clean_page(text))
    finally:
        pdf.close()

    identity_text = "\n".join(pages[:3])
    if expected_doi and not _identity_matches(identity_text, expected_doi):
        document.parse_errors.append(
            f"PDF identity mismatch: expected DOI {expected_doi}"
        )
        return document

    all_text = "\n\n".join(page for page in pages if page)
    if len(all_text.split()) < MIN_BODY_WORDS:
        document.parse_errors.append("PDF contains too little extractable text")
        return document

    if expected_page_count and actual_page_count < expected_page_count:
        document.schema = "pdf-partial"
        document.parse_errors.append(
            f"PDF is incomplete: downloaded {actual_page_count} of approximately "
            f"{expected_page_count} journal pages"
        )

    document.sections = _sections(all_text)
    if not document.sections:
        document.sections = [
            Section(title="Full Text", level=1, paragraphs=_paragraphs(all_text))
        ]
    return document


def expected_pages(page_range: str) -> int | None:
    """Return an inclusive journal-page count for simple numeric page ranges."""
    match = re.fullmatch(r"\s*(\d+)\s*[-–—]\s*(\d+)\s*", page_range or "")
    if not match:
        return None
    first, last = (int(value) for value in match.groups())
    return last - first + 1 if last >= first else None


def is_valid_pdf(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < MIN_PDF_SIZE:
            return False
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def _identity_matches(text: str, expected_doi: str) -> bool:
    expected = normalize_doi(expected_doi).lower()
    observed = {
        normalize_doi(match.group(0)).lower()
        for match in _DOI_RE.finditer(text)
        if normalize_doi(match.group(0))
    }
    return not observed or expected in observed


def _clean_page(text: str) -> str:
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _sections(text: str) -> list[Section]:
    sections: list[Section] = []
    title = "Full Text"
    body: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        cleaned = block.strip()
        if not cleaned:
            continue
        lines = cleaned.splitlines()
        if len(lines) == 1 and _looks_like_heading(lines[0]):
            if body:
                sections.append(Section(title=title, level=1, paragraphs=body))
            title = lines[0]
            body = []
        else:
            body.extend(_paragraphs(cleaned))
    if body:
        sections.append(Section(title=title, level=1, paragraphs=body))
    return [section for section in sections if section.paragraphs]


def _paragraphs(text: str) -> list[str]:
    paragraphs: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        cleaned = line.strip()
        if not cleaned:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        current.append(cleaned)
        if cleaned.endswith((".", "?", "!", ":")) and len(" ".join(current)) > 120:
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return [paragraph for paragraph in paragraphs if paragraph]


def _looks_like_heading(line: str) -> bool:
    normalized = line.strip()
    if not 2 <= len(normalized) <= 100 or normalized.endswith(('.', ',', ';')):
        return False
    words = normalized.split()
    if len(words) > 12:
        return False
    lowered = normalized.lower().lstrip("0123456789. ")
    known = (
        "abstract",
        "introduction",
        "background",
        "materials",
        "methods",
        "experimental",
        "results",
        "discussion",
        "conclusion",
        "references",
        "acknowledg",
        "supplementary",
    )
    return any(lowered.startswith(marker) for marker in known) or normalized.isupper()
