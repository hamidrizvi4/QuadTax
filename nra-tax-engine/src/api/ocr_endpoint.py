"""Document endpoints: read one upload, then turn all of them into a draft."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from src.api.auth import require_api_key
from src.api.rate_limit import OCR_RATE_LIMIT, limiter
from src.intake.document_extractor import DocumentExtractor, OcrResult, merge_results
from src.intake.prefill import Draft, build_draft

router = APIRouter(tags=["documents"], dependencies=[Depends(require_api_key)])

MAX_UPLOAD_BYTES = 15 * 1024 * 1024


@router.post("/api/v1/ocr", response_model=OcrResult)
@limiter.limit(OCR_RATE_LIMIT)
def read_document(
    request: Request,
    file: UploadFile = File(description="PDF, JPEG, PNG or WebP. Its type is detected."),
    tax_year: int = Form(default=2025, ge=2024, le=2100),
) -> OcrResult:
    """Read one document. The client sends files in parallel, one request each.

    A plain ``def`` on purpose: FastAPI runs it in a worker thread, so a slow model
    call never blocks the event loop for other users. The upload is processed in
    memory and never written to disk.
    """
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Files can be up to 15 MB.")
    if not data:
        raise HTTPException(status_code=422, detail="This file is empty.")
    return DocumentExtractor().read_file(data, file.filename or "document", tax_year)


class DraftRequest(BaseModel):
    documents: List[OcrResult] = Field(max_length=40, description="One result per upload.")
    tax_year: int = Field(default=2025, ge=2024, le=2100)


@router.post("/api/v1/draft", response_model=Draft)
def draft(payload: DraftRequest) -> Draft:
    """Merge the documents, prefill the intake and list what is still missing."""
    return build_draft(merge_results(payload.documents, payload.tax_year), payload.tax_year)
