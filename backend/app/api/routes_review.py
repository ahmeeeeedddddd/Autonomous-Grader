from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from app.api import schemas as api
from app.api.deps import get_ctx, get_session, require_row
from app.db.models import AnswerRow, ExamRow, OverrideRow, PageRow, StudentRow, utcnow
from app.pipeline.step01_schemas import AnswerResult, Question
from app.services.context import AppContext
from app.services.mappers import answer_to_detail, exam_max_score, student_to_api
from app.services.pipeline import exam_questions, load_corrections, masked_image_path, refresh_priorities, refresh_students

router = APIRouter(prefix="/api/v1", tags=["review"])


def _question_for(session: Session, row: AnswerRow, cache: dict[str, dict[str, Question]]) -> Optional[Question]:
    if row.exam_id not in cache:
        exam = session.get(ExamRow, row.exam_id)
        cache[row.exam_id] = {q.question_id: q for q in exam_questions(exam)} if exam else {}
    return cache[row.exam_id].get(row.question_id)


def _detail(session: Session, row: AnswerRow, cache: dict[str, dict[str, Question]]) -> api.AnswerDetail:
    return answer_to_detail(row, _question_for(session, row, cache), session.get(StudentRow, row.student_id), session.get(PageRow, row.page_id))


@router.get("/students", response_model=list[api.Student])
def list_students(examId: Optional[str] = None, ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)) -> list[api.Student]:
    stmt = select(StudentRow).where(StudentRow.exam_id == examId) if examId else select(StudentRow)
    students = session.exec(stmt.order_by(StudentRow.exam_id, StudentRow.seq)).all()
    max_scores: dict[str, float] = {}
    out = []
    for s in students:
        if s.exam_id not in max_scores:
            exam = session.get(ExamRow, s.exam_id)
            max_scores[s.exam_id] = exam_max_score(exam) if exam else 0.0
        out.append(student_to_api(session, s, ctx.student_name(s.student_ref), max_scores[s.exam_id]))
    return out


@router.get("/review/queue", response_model=list[api.AnswerDetail], response_model_exclude_none=True)
def review_queue(
    reason: Optional[str] = None, question: Optional[str] = None, examId: Optional[str] = None,
    includeReviewed: bool = False, session: Session = Depends(get_session),
) -> list[api.AnswerDetail]:
    stmt = select(AnswerRow).where(AnswerRow.flagged == True)  # noqa: E712
    if not includeReviewed:
        stmt = stmt.where(AnswerRow.reviewed == False)  # noqa: E712
    if examId:
        stmt = stmt.where(AnswerRow.exam_id == examId)
    if question and question != "all":
        stmt = stmt.where(AnswerRow.question_id == question)
    rows = sorted(session.exec(stmt).all(), key=lambda r: (r.priority <= 0, r.priority, r.exam_id, r.question_id))
    cache: dict[str, dict[str, Question]] = {}
    details = [_detail(session, r, cache) for r in rows]
    return [d for d in details if reason in d.reasons] if reason and reason != "all" else details


@router.get("/review/answers/{answer_id}", response_model=api.AnswerDetail, response_model_exclude_none=True)
def answer_detail(answer_id: str, session: Session = Depends(get_session)) -> api.AnswerDetail:
    return _detail(session, require_row(session, AnswerRow, answer_id, "Answer not found"), {})


def apply_professor_scores(session: Session, row: AnswerRow, scores: dict[str, float], comment: str, source: str) -> None:
    result = AnswerResult.model_validate(row.result)
    model_result = AnswerResult.model_validate(row.model_result or row.result)
    model_by_id = {s.criterion_id: s.earned for s in model_result.scores}
    by_id = {s.criterion_id: s for s in result.scores}
    if unknown := [cid for cid in scores if cid not in by_id]:
        raise HTTPException(status_code=422, detail=f"Unknown criterion id(s): {', '.join(unknown)}")
    for cid, value in scores.items():
        if value < 0 or value > by_id[cid].possible:
            raise HTTPException(status_code=422, detail=f"Score for {cid} must be between 0 and {by_id[cid].possible}")
    new_scores = []
    for s in result.scores:
        if s.criterion_id in scores:
            value = round(float(scores[s.criterion_id]), 2)
            note = f"{s.justification} [Professor set {value}/{s.possible}{': ' + comment if comment else ''}]" if abs(value - s.earned) > 1e-9 else s.justification
            s = s.model_copy(update={"earned": value, "justification": note, "confidence": 1.0})
            session.add(OverrideRow(
                answer_id=row.id, exam_id=row.exam_id, question_id=row.question_id, criterion_id=s.criterion_id,
                model_earned=model_by_id.get(s.criterion_id, s.earned), professor_earned=value, possible=s.possible,
                transcript=model_result.transcript, comment=comment, source=source,
            ))
        new_scores.append(s)
    row.result = result.model_copy(update={"scores": new_scores, "total": round(sum(s.earned for s in new_scores), 2)}).model_dump()
    row.reviewed, row.updated_at = True, utcnow()
    session.add(row)


@router.post("/review/answers/{answer_id}/grade", response_model=api.SuccessResponse)
def grade_answer(answer_id: str, payload: api.UpdateAnswerGradePayload, session: Session = Depends(get_session)) -> api.SuccessResponse:
    row = require_row(session, AnswerRow, answer_id, "Answer not found")
    if payload.answerId and payload.answerId != answer_id:
        raise HTTPException(status_code=422, detail="answerId in the body does not match the URL")
    if not AnswerResult.model_validate(row.result).scores:
        raise HTTPException(status_code=409, detail="This answer has no scores yet (grade it first)")
    apply_professor_scores(session, row, payload.scores, (payload.comment or "").strip(), "review")
    session.commit()
    refresh_priorities(session, row.exam_id)
    refresh_students(session, row.exam_id)
    return api.SuccessResponse(success=True)


@router.get("/review/next-suggested", response_model=api.NextSuggested)
def next_suggested(examId: Optional[str] = None, session: Session = Depends(get_session)) -> api.NextSuggested:
    from app.pipeline.step09_uncertainty import UncertaintyReport
    from app.pipeline.step10_corrections import ReviewCandidate, rank_for_review

    stmt = select(AnswerRow).where(AnswerRow.reviewed == False)  # noqa: E712
    if examId:
        stmt = stmt.where(AnswerRow.exam_id == examId)
    rows = [r for r in session.exec(stmt).all() if AnswerResult.model_validate(r.result).scores]
    if not rows:
        return api.NextSuggested(answerId=None, reason="Nothing left to review")
    candidates = [
        ReviewCandidate(
            answer_id=r.id, question_id=r.question_id, transcript=AnswerResult.model_validate(r.result).transcript,
            combined_confidence=UncertaintyReport.model_validate(r.uncertainty).confidence.combined if r.uncertainty else 0.5,
            flagged=r.flagged, priority=r.priority,
        )
        for r in rows
    ]
    corrections = [c for eid in {r.exam_id for r in rows} for c in load_corrections(session, eid)]
    ranked = rank_for_review(candidates, corrections)
    return api.NextSuggested(answerId=ranked[0].answer_id, reason=ranked[0].reason) if ranked else api.NextSuggested(answerId=None, reason="Nothing left to review")


@router.get("/corrections/stats", response_model=api.CorrectionStats)
def corrections_stats(examId: Optional[str] = None, session: Session = Depends(get_session)) -> api.CorrectionStats:
    from app.pipeline.step10_corrections import correction_stats

    exam_ids = [examId] if examId else session.exec(select(OverrideRow.exam_id).distinct()).all()
    corrections = [c for eid in exam_ids for c in load_corrections(session, eid)]
    return api.CorrectionStats.model_validate(correction_stats(corrections))


@router.get("/pages/{page_id}/image")
def page_image(page_id: str, session: Session = Depends(get_session)) -> FileResponse:
    page = require_row(session, PageRow, page_id, "Page not found")
    if (path := masked_image_path(page)) is None:
        raise HTTPException(status_code=404, detail="This page has not been processed yet")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

