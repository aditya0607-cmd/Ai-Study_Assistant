"""In-process indexing: extract -> chunk -> embed -> store float32 vectors."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import numpy as np
from sqlalchemy import delete, select, update

from app.config import get_settings
from app.db import SessionLocal
from app.llm.client import LLMClient, get_llm_client
from app.models.entities import Chunk, Document, utcnow
from app.services.chunking import chunk_blocks, derive_topics
from app.services.extraction import ExtractionError, extract_text

logger = logging.getLogger(__name__)


class IndexingWorker:
    """A single background task that indexes documents one at a time."""

    def __init__(
        self,
        session_factory=SessionLocal,
        client: LLMClient | None = None,
        storage_dir: Path | None = None,
    ):
        self._session_factory = session_factory
        self._client = client
        self._storage_dir = storage_dir
        self._queue: asyncio.Queue[int] | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def client(self) -> LLMClient:
        return self._client or get_llm_client()

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._queue = asyncio.Queue()
        self._task = asyncio.create_task(self._run(), name="indexing-worker")
        await self._requeue_interrupted()

    async def _requeue_interrupted(self) -> None:
        """Resume work left unfinished by a previous process.

        Indexing happens in-process, so a restart can strand documents in
        ``queued`` or ``processing`` forever. Put them back in the queue and
        let the fresh worker take over.
        """
        async with self._session_factory() as session:
            document_ids = list(
                (
                    await session.execute(
                        select(Document.id).where(
                            Document.status.in_(("queued", "processing"))
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not document_ids:
                return
            await session.execute(
                update(Document)
                .where(Document.id.in_(document_ids))
                .values(status="queued", error_message=None)
            )
            await session.commit()
        logger.info("Re-queueing %s interrupted document(s)", len(document_ids))
        for document_id in document_ids:
            await self.enqueue(document_id)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._task = None
        self._queue = None

    async def enqueue(self, document_id: int) -> None:
        if self._queue is None:
            await self.start()
        assert self._queue is not None
        await self._queue.put(document_id)

    async def _run(self) -> None:
        assert self._queue is not None
        while True:
            document_id = await self._queue.get()
            try:
                await self.process(document_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - never kill the worker loop
                logger.exception("Indexing worker crashed for document %s", document_id)
            finally:
                self._queue.task_done()

    async def process(self, document_id: int) -> None:
        settings = get_settings()
        async with self._session_factory() as session:
            document = await session.get(Document, document_id)
            if document is None:
                return
            document.status = "processing"
            document.error_message = None
            await session.commit()
            stored_path = (self._storage_dir or settings.storage_dir) / document.stored_name
            original_name = document.original_name

        try:
            data = await asyncio.to_thread(stored_path.read_bytes)
            extracted = await asyncio.to_thread(extract_text, original_name, data)
            if extracted.char_count > settings.max_extracted_chars:
                raise ExtractionError(
                    "This document is too large to index. Split it into smaller files."
                )
            drafts = await asyncio.to_thread(
                chunk_blocks,
                extracted.blocks,
                target_tokens=settings.chunk_target_tokens,
                overlap_tokens=settings.chunk_overlap_tokens,
            )
            if not drafts:
                raise ExtractionError("No readable text was found in this document.")
            embedded = await self.client.embed(
                [draft.text for draft in drafts],
                input_type="passage",
                kind="embedding:index",
            )
            topics = derive_topics(extracted.blocks)

            async with self._session_factory() as session:
                document = await session.get(Document, document_id)
                if document is None:
                    return
                await session.execute(
                    delete(Chunk).where(Chunk.document_id == document_id)
                )
                for draft, vector in zip(drafts, embedded.vectors):
                    array = np.asarray(vector, dtype=np.float32)
                    session.add(
                        Chunk(
                            document_id=document_id,
                            chunk_index=draft.index,
                            text=draft.text,
                            token_count=draft.token_count,
                            page_start=draft.page_start,
                            page_end=draft.page_end,
                            locator=draft.locator,
                            embedding=array.tobytes(),
                            embedding_dim=int(array.shape[0]),
                        )
                    )
                document.status = "ready"
                document.error_message = None
                document.page_count = extracted.page_count
                document.char_count = extracted.char_count
                document.chunk_count = len(drafts)
                document.embedded_count = len(embedded.vectors)
                document.topics = topics
                document.embed_model = embedded.model
                document.embedding_dim = embedded.dimensions
                document.indexed_at = utcnow()
                await session.commit()
        except Exception as exc:  # noqa: BLE001 - reported on the document row
            message = (
                str(exc)
                if isinstance(exc, ExtractionError)
                else "Indexing failed. Check the API log, then try re-indexing."
            )
            if not isinstance(exc, ExtractionError):
                logger.exception("Indexing failed for document %s", document_id)
            async with self._session_factory() as session:
                document = await session.get(Document, document_id)
                if document is not None:
                    document.status = "failed"
                    document.error_message = message[:500]
                    await session.commit()


worker = IndexingWorker()
