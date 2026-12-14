from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base, get_session
from app.llm.client import EmbeddingResult
from app.main import app
from app.models.entities import Chunk, Document
from app.services.chunking import chunk_blocks, derive_topics
from app.services.extraction import (
    ExtractedBlock,
    ExtractionError,
    extract_text,
)
from app.services.indexing import IndexingWorker


def test_extract_markdown_tracks_sections() -> None:
    data = b"# Photosynthesis\n\nPlants use light.\n\n## Light reactions\n\nWater splits."
    extracted = extract_text("notes.md", data)
    locators = [block.locator for block in extracted.blocks]
    assert locators == ["section 1", "section 2"]
    assert "Water splits." in extracted.blocks[1].text


def test_extract_plain_text_and_empty_file() -> None:
    extracted = extract_text("notes.txt", b"Hello world")
    assert extracted.blocks[0].locator == "document"
    with pytest.raises(ExtractionError):
        extract_text("empty.txt", b"   ")


def test_extract_rejects_unsupported_extension() -> None:
    with pytest.raises(ExtractionError):
        extract_text("slides.key", b"data")


def test_chunks_keep_locator_and_respect_target() -> None:
    blocks = [
        ExtractedBlock(locator="p. 1", text="word " * 300, page_number=1),
        ExtractedBlock(locator="p. 2", text="second page text", page_number=2),
    ]
    drafts = chunk_blocks(blocks, target_tokens=100, overlap_tokens=20)
    assert len(drafts) >= 3
    assert drafts[0].locator == "p. 1"
    assert drafts[-1].locator == "p. 2"
    assert all(draft.token_count <= 120 for draft in drafts)


def test_derive_topics_prefers_headings() -> None:
    blocks = [
        ExtractedBlock(locator="section 1", text="# Cell Biology\nCells are small."),
        ExtractedBlock(locator="section 2", text="# Mitosis\nDivision happens."),
    ]
    topics = derive_topics(blocks)
    assert "Cell Biology" in topics
    assert "Mitosis" in topics


class FakeEmbedClient:
    async def embed(self, texts, *, input_type="passage", kind="embedding"):
        assert input_type == "passage"
        return EmbeddingResult(
            vectors=[[float(i), 0.5, 0.25] for i, _ in enumerate(texts)],
            model="fake-embed",
            dimensions=3,
            latency_ms=1,
        )


@pytest.mark.asyncio
async def test_indexing_stores_float32_chunks(tmp_path: Path) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    stored = tmp_path / "doc.txt"
    stored.write_text("Cell biology basics. " * 40, encoding="utf-8")

    async with session_factory() as session:
        document = Document(
            original_name="notes.txt",
            stored_name="doc.txt",
            file_hash="hash",
            file_type="txt",
            size_bytes=stored.stat().st_size,
        )
        session.add(document)
        await session.commit()
        document_id = document.id

    worker = IndexingWorker(
        session_factory=session_factory,
        client=FakeEmbedClient(),  # type: ignore[arg-type]
        storage_dir=tmp_path,
    )
    await worker.process(document_id)

    async with session_factory() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == "ready"
        assert document.chunk_count >= 1
        assert document.embedding_dim == 3
        chunks = (await session.execute(Chunk.__table__.select())).all()
        assert len(chunks) == document.chunk_count
        assert chunks[0].embedding_dim == 3
        assert len(chunks[0].embedding) == 3 * 4  # float32 bytes
    await engine.dispose()


@pytest.mark.asyncio
async def test_worker_requeues_interrupted_documents(tmp_path: Path) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as session:
        for name, status in (("one.txt", "queued"), ("two.txt", "processing")):
            stored = tmp_path / name
            stored.write_text("Photosynthesis basics. " * 40, encoding="utf-8")
            session.add(
                Document(
                    original_name=name,
                    stored_name=name,
                    file_hash=name,
                    file_type="txt",
                    size_bytes=stored.stat().st_size,
                    status=status,
                )
            )
        await session.commit()

    worker = IndexingWorker(
        session_factory=session_factory,
        client=FakeEmbedClient(),  # type: ignore[arg-type]
        storage_dir=tmp_path,
    )
    await worker.start()
    assert worker._queue is not None
    await worker._queue.join()
    await worker.stop()

    async with session_factory() as session:
        statuses = sorted(
            row.status
            for row in (await session.execute(Document.__table__.select())).all()
        )
    assert statuses == ["ready", "ready"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_indexing_reports_scanned_pdf_failure(tmp_path: Path) -> None:
    from pypdf import PdfWriter

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    stored = tmp_path / "scan.pdf"
    with stored.open("wb") as handle:
        writer.write(handle)

    async with session_factory() as session:
        document = Document(
            original_name="scan.pdf",
            stored_name="scan.pdf",
            file_hash="scan",
            file_type="pdf",
            size_bytes=stored.stat().st_size,
        )
        session.add(document)
        await session.commit()
        document_id = document.id

    worker = IndexingWorker(
        session_factory=session_factory,
        client=FakeEmbedClient(),  # type: ignore[arg-type]
        storage_dir=tmp_path,
    )
    await worker.process(document_id)

    async with session_factory() as session:
        document = await session.get(Document, document_id)
        assert document is not None
        assert document.status == "failed"
        assert "scanned" in (document.error_message or "").lower()
    await engine.dispose()


def test_upload_rejects_unsupported_type() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/documents", files={"file": ("deck.key", b"data", "application/octet-stream")}
        )
    assert response.status_code == 400


def test_upload_duplicate_returns_existing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def noop(_document_id: int) -> None:
        return None

    monkeypatch.setattr("app.routers.documents.worker.enqueue", noop)
    with TestClient(app) as client:
        first = client.post(
            "/api/documents",
            files={"file": ("dup.txt", b"Same content", "text/plain")},
        )
        assert first.status_code == 201
        second = client.post(
            "/api/documents",
            files={"file": ("dup.txt", b"Same content", "text/plain")},
        )
    assert second.status_code == 201
    payload = second.json()
    assert payload["duplicate"] is True
    assert payload["document"]["id"] == first.json()["document"]["id"]
