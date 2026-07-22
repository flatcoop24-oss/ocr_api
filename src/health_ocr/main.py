import os
from datetime import date
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile, status

from .backends import build_backend
from .models import ConfirmationRequest, JobStatus, OCRJob, OCRResult
from .service import JobConflict, JobNotFound, OCRService

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def create_app(service: OCRService | None = None) -> FastAPI:
    active_service = service or OCRService(build_backend(os.getenv("OCR_BACKEND", "paddle_vl")))
    max_upload_bytes = int(os.getenv("OCR_MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
    app = FastAPI(
        title="Health Screening OCR API",
        version="0.1.0",
        description="Self-hosted OCR extraction. It does not diagnose or interpret medical images.",
    )
    app.state.ocr_service = active_service

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok", "backend": active_service.backend.name}

    @app.post("/v1/ocr-jobs", response_model=OCRJob, status_code=status.HTTP_202_ACCEPTED)
    async def create_job(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        client_user_id: str | None = Form(default=None),
        screened_on: date | None = Form(default=None),
        provider_name: str | None = Form(default=None),
    ) -> OCRJob:
        content_type = (file.content_type or "").casefold()
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(status_code=415, detail="JPEG, PNG, WEBP, or PDF is required")
        content = await file.read(max_upload_bytes + 1)
        await file.close()
        if not content:
            raise HTTPException(status_code=400, detail="empty file")
        if len(content) > max_upload_bytes:
            raise HTTPException(status_code=413, detail="file is too large")
        job = active_service.submit(
            content=content, content_type=content_type, client_user_id=client_user_id, screened_on=screened_on, provider_name=provider_name
        )
        background_tasks.add_task(active_service.process, job.job_id)
        return job

    @app.get("/v1/ocr-jobs/{job_id}", response_model=OCRJob)
    def get_job(job_id: UUID) -> OCRJob:
        try:
            return active_service.get(job_id)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc

    @app.get("/v1/ocr-jobs/{job_id}/result", response_model=OCRResult)
    def get_result(job_id: UUID) -> OCRResult:
        try:
            job = active_service.get(job_id)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        if job.status == JobStatus.FAILED:
            raise HTTPException(status_code=422, detail={"code": job.error_code, "message": job.error_message})
        if job.status != JobStatus.COMPLETED or job.result is None:
            raise HTTPException(status_code=409, detail="job is not completed")
        return job.result

    @app.post("/v1/ocr-jobs/{job_id}/confirm", response_model=OCRResult)
    def confirm_result(job_id: UUID, request: ConfirmationRequest) -> OCRResult:
        try:
            return active_service.confirm(job_id, request)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        except JobConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return app


app = create_app()
