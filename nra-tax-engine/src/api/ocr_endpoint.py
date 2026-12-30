"""Document endpoints: read one upload, then turn all of them into a draft."""

from __future__ import annotations

import threading
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

from src.api.auth import require_api_key
from src.api.consent import require_consent
from src.api.guard import MAX_UPLOAD_BYTES
from src.api.rate_limit import OCR_RATE_LIMIT, OCR_TOTAL_LIMIT, limiter
from src.intake.document_extractor import DocumentExtractor, OcrResult, Papers, merge_results
from src.intake.prefill import Draft, build_draft
from src.llm_config import ModelUnavailableError

router = APIRouter(tags=["documents"], dependencies=[Depends(require_api_key)])

# Starlette writes uploads above this size to /tmp. Keep every allowed one in memory.
MultiPartParser.spool_max_size = MAX_UPLOAD_BYTES + 1

# FastAPI has 40 threads for all requests. Uploads wait for the model for seconds, so
# they leave some for the filers who are finishing their return.
_places = threading.BoundedSemaphore(30)


@router.post("/api/v1/ocr", response_model=OcrResult, dependencies=[Depends(require_consent)])
@limiter.limit(OCR_RATE_LIMIT)
@limiter.limit(OCR_TOTAL_LIMIT, key_func=lambda: "everyone")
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
    if not _places.acquire(blocking=False):
        # A place is free again within seconds, so the client waits and repeats by itself.
        raise HTTPException(
            status_code=503,
            detail="Many people are uploading right now. Try again in a minute.",
            headers={"Retry-After": "3"},
        )
    try:
        return DocumentExtractor().read_file(data, (file.filename or "document")[:200], tax_year)
    except ModelUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="The service that reads papers is busy. Try again in a minute."
        ) from exc
    finally:
        _places.release()


class DraftRequest(BaseModel):
    documents: List[Papers] = Field(max_length=40, description="One result per upload.")
    tax_year: int = Field(default=2025, ge=2024, le=2100)


@router.post("/api/v1/draft", response_model=Draft)
def draft(payload: DraftRequest) -> Draft:
    """Merge the documents, prefill the intake and list what is still missing."""
    return build_draft(merge_results(payload.documents, payload.tax_year), payload.tax_year)
