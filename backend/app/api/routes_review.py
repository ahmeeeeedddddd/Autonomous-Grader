from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from app.api import schemas as api
from app.api.deps import get_ctx, get_session
from app.db.models import AnswerRow, ExamRow, OverrideRow, PageRow, StudentRow, utcnow
from app.pipeline.step01_schemas import AnswerResult, Question
from app.services.context import AppContext
from app.services.mappers import answer_to_detail, exam_max_score, student_to_api
from app.services.pipeline import exam_questions, load_corrections, masked_image_path, refresh_priorities, refresh_students

router = APIRouter(prefix="/api/v1", tags=["review"])


# Question model for an answer (from its exam's stored rubric).
def _question_for(session: Session, row: AnswerRow, cache: dict[str, dict[str, Question]]) -> Optional[Question]:
    if row.exam_id not in cache:
        exam = session.get(ExamRow, row.exam_id)
        cache[row.exam_id] = {q.question_id: q for q in exam_questions(exam)} if exam else {}
    return cache[row.exam_id].get(row.question_id)


# Map one stored answer to the AnswerDetail payload.
def _detail(session: Session, row: AnswerRow, cache: dict[str, dict[str, Question]]) -> api.AnswerDetail:
    return answer_to_detail(
        row,
        _question_for(session, row, cache),
        session.get(StudentRow, row.student_id),
        session.get(PageRow, row.page_id),
    )


# GET /students: roster with status and score (names re-linked from the anonymizer mapping).
@router.get("/students", response_model=list[api.Student])
def list_students(
    examId: Optional[str] = None, ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)
) -> list[api.Student]:
    stmt = select(StudentRow)
    if examId:
        stmt = stmt.where(StudentRow.exam_id == examId)
    students = session.exec(stmt.order_by(StudentRow.exam_id, StudentRow.seq)).all()
    max_scores: dict[str, float] = {}
    out = []
    for s in students:
        if s.exam_id not in max_scores:
            exam = session.get(ExamRow, s.exam_id)
            max_scores[s.exam_id] = exam_max_score(exam) if exam else 0.0
        out.append(student_to_api(session, s, ctx.student_name(s.student_ref), max_scores[s.exam_id]))
    return out


# GET /review/queue: flagged answers waiting for the professor, in Task 9 priority order.
@router.get("/review/queue", response_model=list[api.AnswerDetail], response_model_exclude_none=True)
def review_queue(
    reason: Optional[str] = None,
    question: Optional[str] = None,
    examId: Optional[str] = None,
    includeReviewed: bool = False,
    session: Session = Depends(get_session),
) -> list[api.AnswerDetail]:
    stmt = select(AnswerRow).where(AnswerRow.flagged == True)  # noqa: E712
    if not includeReviewed:
        stmt = stmt.where(AnswerRow.reviewed == False)  # noqa: E712
    if examId:
        stmt = stmt.where(AnswerRow.exam_id == examId)
    if question and question != "all":
        stmt = stmt.where(AnswerRow.question_id == question)
    rows = session.exec(stmt).all()
    rows.sort(key=lambda r: (r.priority <= 0, r.priority, r.exam_id, r.question_id))
    cache: dict[str, dict[str, Question]] = {}
    details = [_detail(session, r, cache) for r in rows]
    if reason and reason != "all":
        details = [d for d in details if reason in d.reasons]
    return details


# GET /review/answers/{answerId}: full detail for one answer.
@router.get("/review/answers/{answer_id}", response_model=api.AnswerDetail, response_model_exclude_none=True)
def answer_detail(answer_id: str, session: Session = Depends(get_session)) -> api.AnswerDetail:
    row = session.get(AnswerRow, answer_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Answer not found")
    return _detail(session, row, {})


# Replace an answer's criterion scores and store one correction row per criterion (Task 10).
def apply_professor_scores(
    session: Session, row: AnswerRow, scores: dict[str, float], comment: str, source: str
) -> None:
    result = AnswerResult.model_validate(row.result)
    model_result = AnswerResult.model_validate(row.model_result or row.result)
    model_by_id = {s.criterion_id: s.earned for s in model_result.scores}
    by_id = {s.criterion_id: s for s in result.scores}
    unknown = [cid for cid in scores if cid not in by_id]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown criterion id(s): {', '.join(unknown)}")
    for cid, value in scores.items():
        possible = by_id[cid].possible
        if value < 0 or value > possible:
            raise HTTPException(status_code=422, detail=f"Score for {cid} must be between 0 and {possible}")
    new_scores = []
    for s in result.scores:
        if s.criterion_id in scores:
            value = round(float(scores[s.criterion_id]), 2)
            note = s.justification
            if abs(value - s.earned) > 1e-9:
                note = f"{s.justification} [Professor set {value}/{s.possible}{': ' + comment if comment else ''}]"
            s = s.model_copy(update={"earned": value, "justification": note, "confidence": 1.0})
            session.add(OverrideRow(
                answer_id=row.id, exam_id=row.exam_id, question_id=row.question_id, criterion_id=s.criterion_id,
                model_earned=model_by_id.get(s.criterion_id, s.earned), professor_earned=value, possible=s.possible,
                transcript=model_result.transcript, comment=comment, source=source,
            ))
        new_scores.append(s)
    total = round(sum(s.earned for s in new_scores), 2)
    row.result = result.model_copy(update={"scores": new_scores, "total": total}).model_dump()
    row.reviewed = True
    row.updated_at = utcnow()
    session.add(row)


# POST /review/answers/{answerId}/grade: accept or override the grade; the answer leaves the queue.
@router.post("/review/answers/{answer_id}/grade", response_model=api.SuccessResponse)
def grade_answer(
    answer_id: str, payload: api.UpdateAnswerGradePayload, session: Session = Depends(get_session)
) -> api.SuccessResponse:
    row = session.get(AnswerRow, answer_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Answer not found")
    if payload.answerId and payload.answerId != answer_id:
        raise HTTPException(status_code=422, detail="answerId in the body does not match the URL")
    if not AnswerResult.model_validate(row.result).scores:
        raise HTTPException(status_code=409, detail="This answer has no scores yet (grade it first)")
    apply_professor_scores(session, row, payload.scores, (payload.comment or "").strip(), "review")
    session.commit()
    refresh_priorities(session, row.exam_id)
    refresh_students(session, row.exam_id)
    return api.SuccessResponse(success=True)


# GET /review/next-suggested: Task 10 active-learning pick among unreviewed answers.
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
    candidates = []
    for r in rows:
        report = UncertaintyReport.model_validate(r.uncertainty) if r.uncertainty else None
        candidates.append(ReviewCandidate(
            answer_id=r.id,
            question_id=r.question_id,
            transcript=AnswerResult.model_validate(r.result).transcript,
            combined_confidence=report.confidence.combined if report else 0.5,
            flagged=r.flagged,
            priority=r.priority,
        ))
    exam_ids = {r.exam_id for r in rows}
    corrections = [c for eid in exam_ids for c in load_corrections(session, eid)]
    ranked = rank_for_review(candidates, corrections)
    if not ranked:
        return api.NextSuggested(answerId=None, reason="Nothing left to review")
    return api.NextSuggested(answerId=ranked[0].answer_id, reason=ranked[0].reason)


# GET /corrections/stats: how many professor corrections exist and where calibration is active.
@router.get("/corrections/stats", response_model=api.CorrectionStats)
def corrections_stats(examId: Optional[str] = None, session: Session = Depends(get_session)) -> api.CorrectionStats:
    from app.pipeline.step10_corrections import correction_stats

    if examId:
        corrections = load_corrections(session, examId)
    else:
        exam_ids = session.exec(select(OverrideRow.exam_id).distinct()).all()
        corrections = [c for eid in exam_ids for c in load_corrections(session, eid)]
    return api.CorrectionStats.model_validate(correction_stats(corrections))


# GET /pages/{pageId}/image: the name-masked page image only (never the original photo).
@router.get("/pages/{page_id}/image")
def page_image(page_id: str, session: Session = Depends(get_session)) -> FileResponse:
    page = session.get(PageRow, page_id)
    if page is None:
        raise HTTPException(status_code=404, detail="Page not found")
    path = masked_image_path(page)
    if path is None:
        raise HTTPException(status_code=404, detail="This page has not been processed yet")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})
