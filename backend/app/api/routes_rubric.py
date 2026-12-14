from typing import Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlmodel import Session

from app.api import schemas as api
from app.api.deps import get_ctx, get_session, model_unavailable, require_exam
from app.pipeline.step01_schemas import Criterion, McqKey, Question
from app.pipeline.step05_rubric import (
    attach_answer_keys,
    normalize_mcq_option,
    normalize_question_id,
    parse_rubric,
    parse_uploaded_answer_key,
    suggest_mcq_answer_keys,
    to_frontend_mc_keys,
    to_frontend_parsed_rows,
)
from app.services.context import AppContext
from app.services.ollama_client import OllamaUnavailable
from app.services.pipeline import exam_questions

router = APIRouter(prefix="/api/v1", tags=["rubric"])


# Parse plain-text criteria with Task 5 (deterministic first, local model only for free prose).
def _parse(ctx: AppContext, raw: str, existing: Optional[list[Question]] = None) -> list[Question]:
    return parse_rubric(raw, existing_questions=existing, mode="auto", llm_fn=ctx.runtime.llm_fn,
                        model=ctx.runtime.model())


# MCQ preview rows (question text, topic, points) for the rubric screen.
def _mc_previews(questions: list[Question]) -> list[api.McQuestionPreview]:
    return [
        api.McQuestionPreview(q=q.question_id, topic=q.topic, points=round(sum(c.points for c in q.criteria), 2) or 1.0,
                              text=q.text)
        for q in questions
        if q.kind == "mcq"
    ]


# POST /rubric/parse: preview only, nothing is saved.
@router.post("/rubric/parse", response_model=api.ParseRubricResponse)
def parse_rubric_preview(payload: api.ParseRubricRequest, ctx: AppContext = Depends(get_ctx)) -> api.ParseRubricResponse:
    questions = _parse(ctx, payload.rawCriteria)
    if not questions:
        raise HTTPException(status_code=422, detail="No questions could be parsed. Use lines like 'Q3 (5 pts, Topic): ...'")
    return api.ParseRubricResponse(
        parsedRows=[api.RubricParsedRow.model_validate(r) for r in to_frontend_parsed_rows(questions)],
        mcQuestions=_mc_previews(questions),
    )


# Apply the professor's edited preview rows (topics, labels, points) on top of the parsed questions.
def _apply_rows(questions: list[Question], rows: list[api.RubricParsedRow]) -> list[Question]:
    by_id = {q.question_id: q for q in questions}
    order = [q.question_id for q in questions]
    for row in rows:
        qid = normalize_question_id(row.q)
        topic = row.topic.strip() or "General"
        base = by_id.get(qid) or Question(question_id=qid, kind="written", text=f"{qid} ({topic})", topic=topic)
        criteria = base.criteria
        if row.items:
            criteria = [
                Criterion(criterion_id=f"{qid.lower()}_c{i}", question_id=qid, label=str(label).strip() or f"Criterion {i}",
                          points=float(points), topic=topic)
                for i, (label, points) in enumerate(row.items, start=1)
                if float(points) > 0
            ]
        else:
            criteria = [c.model_copy(update={"topic": topic}) for c in criteria]
        by_id[qid] = base.model_copy(update={"topic": topic, "criteria": criteria})
        if qid not in order:
            order.append(qid)
    return [by_id[qid] for qid in order]


# POST /exams/{examId}/rubric: parse, apply professor edits and MCQ keys, and save.
@router.post("/exams/{exam_id}/rubric", response_model=api.SuccessResponse)
def save_rubric(
    exam_id: str,
    payload: api.SaveRubricPayload,
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> api.SuccessResponse:
    exam = require_exam(session, exam_id)
    questions = _parse(ctx, payload.rawCriteria, existing=exam_questions(exam) or None)
    questions = _apply_rows(questions, payload.parsedRows)
    if payload.mcKeys:
        keys = []
        for item in payload.mcKeys:
            qid = normalize_question_id(item.q)
            try:
                letter = normalize_mcq_option(item.key)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"{qid}: {exc}") from exc
            keys.append(McqKey(question_id=qid, key=letter, confirmed=item.confirmed))
        known = {q.question_id for q in questions}
        for key in keys:
            if key.question_id not in known:
                questions.append(Question(question_id=key.question_id, kind="mcq", text=key.question_id, topic="General"))
        questions = attach_answer_keys(questions, keys)
    if not questions:
        raise HTTPException(status_code=422, detail="The rubric has no questions")
    for q in questions:
        if not q.criteria:
            raise HTTPException(status_code=422, detail=f"{q.question_id} has no criteria with points")
    exam.rubric_raw = payload.rawCriteria
    exam.questions = [q.model_dump() for q in questions]
    session.add(exam)
    session.commit()
    return api.SuccessResponse(success=True)


# POST /exams/{examId}/answer-key/upload: professor-uploaded keys count as confirmed.
@router.post("/exams/{exam_id}/answer-key/upload", response_model=api.AnswerKeyResponse)
async def upload_answer_key(
    exam_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> api.AnswerKeyResponse:
    exam = require_exam(session, exam_id)
    content = await file.read()
    try:
        keys = parse_uploaded_answer_key(content, confirmed=True)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=422, detail=f"Could not read answer key: {exc}") from exc
    if not keys:
        raise HTTPException(status_code=422, detail="The file has no valid answer keys (expected lines like 'Q1: B')")
    questions = exam_questions(exam)
    if questions:
        exam.questions = [q.model_dump() for q in attach_answer_keys(questions, keys)]
        session.add(exam)
        session.commit()
    return api.AnswerKeyResponse(
        mcKeys=[api.MultipleChoiceKey(q=k.question_id, key=k.key, confirmed=True) for k in keys]
    )


# POST /exams/{examId}/answer-key/suggest: local-model suggestions, never auto-confirmed.
@router.post("/exams/{exam_id}/answer-key/suggest", response_model=api.SuggestKeysResponse)
def suggest_answer_keys(
    exam_id: str,
    payload: Optional[api.SuggestKeysRequest] = Body(default=None),
    ctx: AppContext = Depends(get_ctx),
    session: Session = Depends(get_session),
) -> api.SuggestKeysResponse:
    exam = require_exam(session, exam_id)
    questions = _parse(ctx, payload.rawCriteria) if payload and payload.rawCriteria else exam_questions(exam)
    mcq = [q for q in questions if q.kind == "mcq"]
    if not mcq:
        raise HTTPException(status_code=422, detail="No multiple-choice questions found in the rubric")
    try:
        updated, suggestions = suggest_mcq_answer_keys(mcq, llm_fn=ctx.runtime.llm_fn, model=ctx.runtime.model())
    except OllamaUnavailable as exc:
        raise model_unavailable(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"The local model returned an invalid suggestion: {exc}") from exc
    return api.SuggestKeysResponse(
        mcKeys=[api.MultipleChoiceKey(q=k["q"], key=k["key"], confirmed=False) for k in to_frontend_mc_keys(updated)],
        suggestions=[
            api.KeySuggestion(q=s.question_id, key=s.suggested_key, confidence=s.confidence, rationale=s.rationale)
            for s in suggestions
        ],
    )
