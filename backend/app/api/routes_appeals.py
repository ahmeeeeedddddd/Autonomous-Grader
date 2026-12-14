from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from app.api import schemas as api
from app.api.deps import get_ctx, get_session, model_unavailable
from app.api.routes_review import apply_professor_scores
from app.db.models import AnswerRow, AppealRow, ExamRow
from app.pipeline.step01_schemas import AnswerResult, AppealResult, EvidenceBox, McqMark, Word
from app.pipeline.step11_appeals import reevaluate_appeal
from app.services.context import AppContext
from app.services.mappers import appeal_to_api, comparison_rows
from app.services.ollama_client import OllamaUnavailable
from app.services.pipeline import exam_questions, new_id, refresh_priorities, refresh_students

router = APIRouter(prefix="/api/v1", tags=["appeals"])


# Load an appeal or fail with 404.
def _require_appeal(session: Session, appeal_id: str) -> AppealRow:
    appeal = session.get(AppealRow, appeal_id)
    if appeal is None:
        raise HTTPException(status_code=404, detail="Appeal not found")
    return appeal


# GET /appeals: all appeals, newest first.
@router.get("/appeals", response_model=list[api.AppealItem], response_model_exclude_none=True)
def list_appeals(session: Session = Depends(get_session)) -> list[api.AppealItem]:
    appeals = session.exec(select(AppealRow).order_by(AppealRow.created_at.desc())).all()
    return [appeal_to_api(a, session.get(AnswerRow, a.answer_id)) for a in appeals]


# GET /appeals/{appealId}: one appeal with its comparison once re-evaluated.
@router.get("/appeals/{appeal_id}", response_model=api.AppealItem, response_model_exclude_none=True)
def get_appeal(appeal_id: str, session: Session = Depends(get_session)) -> api.AppealItem:
    appeal = _require_appeal(session, appeal_id)
    return appeal_to_api(appeal, session.get(AnswerRow, appeal.answer_id))


# POST /appeals: a student contests the grade of one answer.
@router.post("/appeals", response_model=api.AppealItem, status_code=status.HTTP_201_CREATED,
             response_model_exclude_none=True)
def create_appeal(payload: api.CreateAppealPayload, session: Session = Depends(get_session)) -> api.AppealItem:
    answer = session.get(AnswerRow, payload.answerId)
    if answer is None:
        raise HTTPException(status_code=404, detail="Answer not found")
    if not AnswerResult.model_validate(answer.result).scores:
        raise HTTPException(status_code=409, detail="This answer has not been graded yet")
    open_appeal = session.exec(
        select(AppealRow).where(AppealRow.answer_id == answer.id, AppealRow.decision == None)  # noqa: E711
    ).first()
    if open_appeal is not None:
        raise HTTPException(status_code=409, detail=f"This answer already has an open appeal ({open_appeal.id})")
    appeal = AppealRow(
        id=new_id("ap"), answer_id=answer.id, exam_id=answer.exam_id, student_id=answer.student_id,
        question_id=answer.question_id, reason=payload.reason.strip(),
    )
    session.add(appeal)
    session.commit()
    return appeal_to_api(appeal, answer)


# POST /appeals/{appealId}/reevaluate: Task 11 second examiner; the result waits for the professor's decision.
@router.post("/appeals/{appeal_id}/reevaluate", response_model=api.ReevaluateAppealResponse)
def reevaluate(
    appeal_id: str, ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)
) -> api.ReevaluateAppealResponse:
    appeal = _require_appeal(session, appeal_id)
    if appeal.decision is not None:
        raise HTTPException(status_code=409, detail="This appeal is already decided")
    answer = session.get(AnswerRow, appeal.answer_id)
    exam = session.get(ExamRow, appeal.exam_id)
    if answer is None or exam is None:
        raise HTTPException(status_code=404, detail="The appealed answer no longer exists")
    question = next((q for q in exam_questions(exam) if q.question_id == answer.question_id), None)
    if question is None:
        raise HTTPException(status_code=409, detail="The question is no longer in the rubric")
    try:
        result = reevaluate_appeal(
            appeal_id=appeal.id,
            question=question,
            original_result=AnswerResult.model_validate(answer.result),
            evidence_boxes=[EvidenceBox.model_validate(b) for b in answer.evidence or []],
            appeal_reason=appeal.reason,
            words=[Word.model_validate(w) for w in answer.words or []] or None,
            mcq_mark=McqMark.model_validate(answer.mcq_mark) if answer.mcq_mark else None,
            llm_fn=ctx.runtime.llm_fn,
            model=ctx.runtime.model(),
        )
    except OllamaUnavailable as exc:
        raise model_unavailable(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"Re-evaluation failed: {exc}") from exc
    appeal.result = result.model_dump()
    appeal.status = result.status
    session.add(appeal)
    session.commit()
    return api.ReevaluateAppealResponse(
        appealId=appeal.id,
        original=result.original,
        reevaluated=result.reevaluated,
        status=result.status,
        justification=result.justification,
        comparison=comparison_rows(result),
    )


# POST /appeals/{appealId}/decision: the professor accepts or rejects the re-evaluated grade.
@router.post("/appeals/{appeal_id}/decision", response_model=api.AppealItem, response_model_exclude_none=True)
def decide(appeal_id: str, payload: api.AppealDecisionPayload, session: Session = Depends(get_session)) -> api.AppealItem:
    appeal = _require_appeal(session, appeal_id)
    if appeal.result is None:
        raise HTTPException(status_code=409, detail="Re-evaluate the appeal before deciding")
    if appeal.decision is not None:
        raise HTTPException(status_code=409, detail="This appeal is already decided")
    answer = session.get(AnswerRow, appeal.answer_id)
    if answer is None:
        raise HTTPException(status_code=404, detail="The appealed answer no longer exists")
    result = AppealResult.model_validate(appeal.result)
    comment = (payload.comment or "").strip()
    if payload.accept and result.status == "changed":
        scores = {c.criterion_id: c.reevaluated_earned for c in result.comparison}
        apply_professor_scores(session, answer, scores, comment or f"Appeal {appeal.id} accepted", "appeal")
    appeal.decision = "accepted" if payload.accept else "rejected"
    appeal.decision_comment = comment
    session.add(appeal)
    session.commit()
    refresh_priorities(session, appeal.exam_id)
    refresh_students(session, appeal.exam_id)
    return appeal_to_api(appeal, session.get(AnswerRow, appeal.answer_id))
