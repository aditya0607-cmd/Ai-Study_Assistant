"""Text extraction for PDF, DOCX, PPTX, TXT, and Markdown.

Every extracted block carries a human-readable locator so answers can cite
"p. 4" (PDF/PPTX) or "section 2" (DOCX/Markdown), where page numbers are not
reliably available.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".txt", ".md"}
MIN_PDF_TEXT_CHARS = 80


class ExtractionError(ValueError):
    """A user-facing extraction problem."""


@dataclass
class ExtractedBlock:
    locator: str
    text: str
    page_number: int | None = None


@dataclass
class ExtractedDocument:
    blocks: list[ExtractedBlock]
    page_count: int

    @property
    def char_count(self) -> int:
        return sum(len(block.text) for block in self.blocks)

    @property
    def full_text(self) -> str:
        return "\n\n".join(block.text for block in self.blocks if block.text.strip())


def extension_for(filename: str) -> str:
    return Path(filename).suffix.lower()


def extract_text(filename: str, data: bytes) -> ExtractedDocument:
    ext = extension_for(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(
            "Unsupported file type. Upload a PDF, DOCX, PPTX, TXT, or MD file."
        )
    try:
        if ext == ".pdf":
            return _extract_pdf(data)
        if ext == ".docx":
            return _extract_docx(data)
        if ext == ".pptx":
            return _extract_pptx(data)
        return _extract_text_file(data, markdown=ext == ".md")
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001 - convert library errors
        raise ExtractionError(
            "Could not read this file. It may be corrupted or password protected."
        ) from exc


def _extract_pdf(data: bytes) -> ExtractedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError(
                "This PDF is password protected. Remove the password and try again."
            ) from exc
    blocks: list[ExtractedBlock] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - a single bad page should not kill the file
            text = ""
        text = _normalise(text)
        if text:
            blocks.append(
                ExtractedBlock(locator=f"p. {index}", text=text, page_number=index)
            )
    if sum(len(block.text) for block in blocks) < MIN_PDF_TEXT_CHARS:
        raise ExtractionError(
            "No selectable text was found in this PDF. It looks like a scanned "
            "document; OCR is not supported. Upload a text-based PDF instead."
        )
    return ExtractedDocument(blocks=blocks, page_count=len(reader.pages))


def _extract_docx(data: bytes) -> ExtractedDocument:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(data))
    blocks: list[ExtractedBlock] = []
    section = 1
    buffer: list[str] = []
    has_heading = False

    def flush() -> None:
        nonlocal buffer
        text = _normalise("\n".join(buffer))
        if text:
            locator = f"section {section}" if has_heading else "document"
            blocks.append(ExtractedBlock(locator=locator, text=text))
        buffer = []

    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            style = (paragraph.style.name or "").lower() if paragraph.style else ""
            text = paragraph.text.strip()
            if not text:
                continue
            if style.startswith("heading") or style == "title":
                flush()
                if has_heading:
                    section += 1
                has_heading = True
                buffer.append(text)
            else:
                buffer.append(text)
        elif tag == "tbl":
            table = Table(child, document)
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                line = " | ".join(cell for cell in cells if cell)
                if line:
                    buffer.append(line)
    flush()
    if not blocks:
        raise ExtractionError("This DOCX file has no readable text.")
    return ExtractedDocument(blocks=blocks, page_count=0)


def _extract_pptx(data: bytes) -> ExtractedDocument:
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(data))
    blocks: list[ExtractedBlock] = []
    for slide_number, slide in enumerate(presentation.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in paragraph.runs).strip()
                    if text:
                        parts.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    line = " | ".join(
                        cell.text.strip() for cell in row.cells if cell.text.strip()
                    )
                    if line:
                        parts.append(line)
        text = _normalise("\n".join(parts))
        if text:
            blocks.append(
                ExtractedBlock(
                    locator=f"slide {slide_number}",
                    text=text,
                    page_number=slide_number,
                )
            )
    if not blocks:
        raise ExtractionError("This PPTX file has no readable text.")
    return ExtractedDocument(blocks=blocks, page_count=len(presentation.slides))


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")


def _extract_text_file(data: bytes, *, markdown: bool) -> ExtractedDocument:
    raw = _decode(data)
    if not raw.strip():
        raise ExtractionError("This file is empty.")
    blocks: list[ExtractedBlock] = []
    if markdown:
        section = 0
        buffer: list[str] = []

        def flush_md() -> None:
            nonlocal buffer
            text = _normalise("\n".join(buffer))
            if text:
                locator = f"section {section}" if section else "document"
                blocks.append(ExtractedBlock(locator=locator, text=text))
            buffer = []

        for line in raw.splitlines():
            if _HEADING.match(line):
                flush_md()
                section += 1
                buffer.append(line)
            else:
                buffer.append(line)
        flush_md()
    else:
        text = _normalise(raw)
        if text:
            blocks.append(ExtractedBlock(locator="document", text=text))
    if not blocks:
        raise ExtractionError("This file has no readable text.")
    return ExtractedDocument(blocks=blocks, page_count=0)


def _normalise(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
