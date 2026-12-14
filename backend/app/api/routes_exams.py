import json
import uuid
from datetime import date
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from sqlmodel import Session, select

from app.api import schemas as api
from app.api.deps import get_ctx, get_session, require_exam
from app.db.models import ExamRow, JobRow, PageRow, StudentRow
from app.pipeline.step02_preprocessing import assess_image_quality
from app.pipeline.step05_rubric import find_unconfirmed_mcq_questions
from app.services.context import AppContext
from app.services.mappers import exam_to_api, job_to_api
from app.services.pipeline import exam_questions, new_id

router = APIRouter(prefix="/api/v1", tags=["exams"])

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
_MAX_FILE_BYTES = 25 * 1024 * 1024


# GET /exams: all exams, newest first.
@router.get("/exams", response_model=list[api.Exam])
def list_exams(session: Session = Depends(get_session)) -> list[api.Exam]:
    exams = session.exec(select(ExamRow).order_by(ExamRow.created_at.desc())).all()
    return [exam_to_api(session, e) for e in exams]


# GET /exams/{examId}: one exam with live counters.
@router.get("/exams/{exam_id}", response_model=api.Exam)
def get_exam(exam_id: str, session: Session = Depends(get_session)) -> api.Exam:
    return exam_to_api(session, require_exam(session, exam_id))


# Create the exam and one student row per submission (names go only to the anonymizer mapping).
def _create_exam(
    ctx: AppContext, session: Session, payload: api.UploadExamPayload
) -> tuple[ExamRow, dict[int, StudentRow]]:
    exam = ExamRow(
        id=f"exam-{uuid.uuid4().hex[:6]}",
        title=payload.title.strip(),
        course=(payload.course or "").strip(),
        date=date.today().isoformat(),
    )
    session.add(exam)
    students: dict[int, StudentRow] = {}
    for seq, sub in enumerate(payload.submissions, start=1):
        if sub.studentId in students:
            raise HTTPException(status_code=400, detail=f"Duplicate studentId {sub.studentId}")
        student_id = new_id("s")
        ref = ctx.student_ref(exam.id, student_id, (sub.name or "").strip() or None)
        student = StudentRow(id=student_id, exam_id=exam.id, seq=seq, student_ref=ref, code=f"Student {seq:03d}")
        session.add(student)
        students[sub.studentId] = student
    return exam, students


# POST /exams/upload: JSON (metadata only) or multipart with real page images.
@router.post("/exams/upload", response_model=api.UploadExamResponse, status_code=status.HTTP_201_CREATED,
             response_model_exclude_none=True)
async def upload_exam(
    request: Request,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> api.UploadExamResponse:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        return await _upload_multipart(request, ctx, session)
    try:
        payload = api.UploadExamPayload.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid upload payload: {exc}") from exc
    exam, _ = _create_exam(ctx, session, payload)
    session.commit()
    return api.UploadExamResponse(examId=exam.id, status="processing")


# Multipart upload: validate every file, store it, and run the Task 2 image quality check.
async def _upload_multipart(request: Request, ctx: AppContext, session: Session) -> api.UploadExamResponse:
    form = await request.form()
    raw_payload = form.get("payload")
    if not isinstance(raw_payload, str):
        raise HTTPException(status_code=400, detail="Missing 'payload' field (JSON text)")
    try:
        payload = api.UploadExamPayload.model_validate(json.loads(raw_payload))
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid upload payload: {exc}") from exc
    files = [f for f in form.getlist("files") if hasattr(f, "filename")]
    if not files:
        raise HTTPException(status_code=400, detail="No files were uploaded")
    by_name: dict[str, bytes] = {}
    for upload in files:
        name = Path(upload.filename or "").name
        if not name:
            raise HTTPException(status_code=400, detail="A file has no name")
        data = await upload.read()
        if len(data) > _MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail=f"{name} is larger than 25 MB")
        by_name[name] = data
    if not payload.submissions or not any(s.fileNames for s in payload.submissions):
        raise HTTPException(status_code=400, detail="No pages listed in payload.submissions")

    decoded: list[tuple[api.UploadSubmission, int, str, bytes, np.ndarray]] = []
    for sub in payload.submissions:
        for page_no, file_name in enumerate(sub.fileNames, start=1):
            name = Path(file_name).name
            if name not in by_name:
                raise HTTPException(status_code=400, detail=f"File '{name}' is listed but was not uploaded")
            suffix = Path(name).suffix.lower()
            if suffix == ".pdf":
                raise HTTPException(status_code=400, detail=f"{name}: PDF is not supported yet, upload photos or scans (JPG/PNG)")
            image = cv2.imdecode(np.frombuffer(by_name[name], np.uint8), cv2.IMREAD_COLOR)
            if image is None or suffix not in _IMAGE_SUFFIXES:
                raise HTTPException(status_code=400, detail=f"{name} is not a readable image (JPG or PNG)")
            decoded.append((sub, page_no, name, by_name[name], image))

    exam, students = _create_exam(ctx, session, payload)
    raw_dir = ctx.settings.exams_dir / exam.id / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    results: list[api.UploadPageResult] = []
    for sub, page_no, name, data, image in decoded:
        student = students[sub.studentId]
        page_id = new_id("pg")
        path = raw_dir / f"{page_id}{Path(name).suffix.lower()}"
        path.write_bytes(data)
        quality = assess_image_quality(image)
        session.add(PageRow(
            id=page_id, exam_id=exam.id, student_id=student.id, page_number=page_no, file_name=name,
            original_path=str(path), width=int(image.shape[1]), height=int(image.shape[0]),
            quality_ok=quality.quality_ok, quality_warnings=list(quality.warnings),
        ))
        results.append(api.UploadPageResult(
            studentId=sub.studentId, fileName=name, pageId=page_id,
            qualityOk=quality.quality_ok, warnings=list(quality.warnings),
        ))
    session.commit()
    return api.UploadExamResponse(examId=exam.id, status="processing", pages=results)


# POST /exams/{examId}/grade: start (or re-run) the background grading job.
@router.post("/exams/{exam_id}/grade", response_model=api.StartGradingResponse, status_code=status.HTTP_202_ACCEPTED)
def start_grading(
    exam_id: str, ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)
) -> api.StartGradingResponse:
    exam = require_exam(session, exam_id)
    questions = exam_questions(exam)
    if not questions:
        raise HTTPException(status_code=409, detail="Save a rubric before grading")
    unconfirmed = find_unconfirmed_mcq_questions(questions)
    if unconfirmed:
        raise HTTPException(
            status_code=409,
            detail=f"Confirm the multiple-choice answer keys first: {', '.join(unconfirmed)}",
        )
    has_pages = session.exec(select(PageRow).where(PageRow.exam_id == exam_id)).first()
    if has_pages is None:
        raise HTTPException(status_code=409, detail="No pages uploaded for this exam")
    active = session.exec(
        select(JobRow).where(JobRow.exam_id == exam_id, JobRow.status.in_(["queued", "running"]))
    ).first()
    if active is not None:
        raise HTTPException(status_code=409, detail=f"Grading is already running (job {active.id})")
    if any(q.kind == "written" for q in questions) and not ctx.runtime.llm_available():
        raise HTTPException(
            status_code=503,
            detail="Local model not running: start Ollama and install the selected model, then try again",
        )
    job = ctx.jobs.submit(exam_id)
    return api.StartGradingResponse(jobId=job.id, status="queued")


# GET /jobs/{jobId}: progress of one grading job.
@router.get("/jobs/{job_id}", response_model=api.GradingJob)
def get_job(job_id: str, session: Session = Depends(get_session)) -> api.GradingJob:
    job = session.get(JobRow, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_to_api(job)


# GET /exams/{examId}/jobs/latest: the most recent grading job of an exam.
@router.get("/exams/{exam_id}/jobs/latest", response_model=api.GradingJob)
def latest_job(exam_id: str, session: Session = Depends(get_session)) -> api.GradingJob:
    require_exam(session, exam_id)
    job = session.exec(select(JobRow).where(JobRow.exam_id == exam_id).order_by(JobRow.created_at.desc())).first()
    if job is None:
        raise HTTPException(status_code=404, detail="This exam has no grading job yet")
    return job_to_api(job)


# Optional helper used by students route: look up an exam id, else the newest exam.
def default_exam_id(session: Session, exam_id: Optional[str]) -> Optional[str]:
    if exam_id:
        return exam_id
    newest = session.exec(select(ExamRow).order_by(ExamRow.created_at.desc())).first()
    return newest.id if newest else None
