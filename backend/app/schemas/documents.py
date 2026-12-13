from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_name: str
    file_type: str
    size_bytes: int
    status: str
    error_message: str | None = None
    page_count: int
    char_count: int
    chunk_count: int
    embedded_count: int
    topics: list[str]
    created_at: datetime
    updated_at: datetime
    indexed_at: datetime | None = None


class DocumentListResponse(BaseModel):
    documents: list[DocumentOut]
    total: int


class UploadResponse(BaseModel):
    document: DocumentOut
    duplicate: bool = False
    message: str
