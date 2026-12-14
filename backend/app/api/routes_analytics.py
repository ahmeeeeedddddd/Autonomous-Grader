import io
import tempfile
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlmodel import Session, select

from app.api import schemas as api
from app.api.deps import get_session
from app.api.routes_exams import default_exam_id
from app.db.models import AnswerRow, ExamRow
from app.pipeline.step01_schemas import AnswerResult
from app.pipeline.step07_injection import InjectionReport
from app.pipeline.step12_analytics import ClassAnalyticsReport, compute_class_analytics, export_report, to_frontend_analytics
from app.services.pipeline import exam_questions

router = APIRouter(prefix="/api/v1", tags=["analytics"])


# Run Task 12 on an exam's current (professor-reviewed where available) results.
def _report(session: Session, exam_id: Optional[str]) -> Optional[ClassAnalyticsReport]:
    exam_id = default_exam_id(session, exam_id)
    exam = session.get(ExamRow, exam_id) if exam_id else None
    if exam is None:
        return None
    rows = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam.id)).all()
    results = [AnswerResult.model_validate(r.result) for r in rows if r.result]
    results = [r for r in results if r.graded and r.scores]
    if not results:
        return None
    injected = [
        r.id for r in rows if r.injection and InjectionReport.model_validate(r.injection).flagged
    ]
    return compute_class_analytics(exam_questions(exam), results, exam_id=exam.id, exclude_answer_ids=injected)


# GET /analytics: topic mastery, misconceptions and MCQ distractors.
@router.get("/analytics", response_model=api.ClassAnalytics)
def analytics(examId: Optional[str] = None, session: Session = Depends(get_session)) -> api.ClassAnalytics:
    report = _report(session, examId)
    if report is None:
        return api.ClassAnalytics(topics=[], misconceptions=[], mcWrong=[], summary="No graded answers yet.")
    return api.ClassAnalytics.model_validate(to_frontend_analytics(report))


# GET /analytics/export: html, json, or a zip of the csv tables.
@router.get("/analytics/export")
def export(
    examId: Optional[str] = None,
    format: str = Query("html"),
    session: Session = Depends(get_session),
) -> Response:
    fmt = format.lower()
    if fmt not in {"html", "json", "csv"}:
        raise HTTPException(status_code=400, detail="format must be html, json or csv")
    report = _report(session, examId)
    if report is None:
        raise HTTPException(status_code=404, detail="This exam has no graded answers yet")
    stem = f"analytics_{report.exam_id or 'exam'}"
    with tempfile.TemporaryDirectory() as tmp:
        files = export_report(report, tmp, formats=(fmt,))
        if fmt == "csv":
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in files:
                    archive.write(path, arcname=Path(path).name)
            body, media, name = buffer.getvalue(), "application/zip", f"{stem}_csv.zip"
        else:
            body = Path(files[0]).read_bytes()
            media = "text/html; charset=utf-8" if fmt == "html" else "application/json"
            name = f"{stem}.{fmt}"
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
