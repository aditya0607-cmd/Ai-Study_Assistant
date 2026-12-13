from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models.entities import Document
from app.schemas.documents import DocumentListResponse, DocumentOut, UploadResponse
from app.services.extraction import SUPPORTED_EXTENSIONS, extension_for
from app.services.indexing import worker

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> UploadResponse:
    settings = get_settings()
    filename = (file.filename or "upload").strip()
    ext = extension_for(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Upload a PDF, DOCX, PPTX, TXT, or MD file.",
        )

    digest = hashlib.sha256()
    chunks: list[bytes] = []
    size = 0
    while True:
        block = await file.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > settings.max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File is larger than the {settings.max_upload_mb} MB limit.",
            )
        digest.update(block)
        chunks.append(block)
    if size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty."
        )

    file_hash = digest.hexdigest()
    existing = (
        await session.execute(select(Document).where(Document.file_hash == file_hash))
    ).scalar_one_or_none()
    if existing is not None:
        return UploadResponse(
            document=DocumentOut.model_validate(existing),
            duplicate=True,
            message="This file is already in your library.",
        )

    stored_name = f"{uuid.uuid4().hex}{ext}"
    destination = settings.storage_dir / stored_name
    await _write(destination, b"".join(chunks))

    document = Document(
        original_name=filename[:512],
        stored_name=stored_name,
        file_hash=file_hash,
        file_type=ext.lstrip("."),
        mime_type=file.content_type or "application/octet-stream",
        size_bytes=size,
        status="queued",
    )
    session.add(document)
    await session.commit()
    await session.refresh(document)
    await worker.enqueue(document.id)
    return UploadResponse(
        document=DocumentOut.model_validate(document),
        duplicate=False,
        message="Uploaded. Indexing has started.",
    )


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    session: AsyncSession = Depends(get_session),
) -> DocumentListResponse:
    result = await session.execute(select(Document).order_by(Document.created_at.desc()))
    documents = list(result.scalars().all())
    return DocumentListResponse(
        documents=[DocumentOut.model_validate(document) for document in documents],
        total=len(documents),
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: int, session: AsyncSession = Depends(get_session)
) -> DocumentOut:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentOut.model_validate(document)


@router.post("/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(
    document_id: int, session: AsyncSession = Depends(get_session)
) -> DocumentOut:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    document.status = "queued"
    document.error_message = None
    await session.commit()
    await session.refresh(document)
    await worker.enqueue(document_id)
    return DocumentOut.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: int, session: AsyncSession = Depends(get_session)
) -> Response:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    stored_name = document.stored_name
    await session.delete(document)
    await session.commit()
    path = get_settings().storage_dir / stored_name
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _write(path: Path, data: bytes) -> None:
    import asyncio

    path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, data)
