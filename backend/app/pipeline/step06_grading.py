from typing import Any, Callable, Sequence
from pydantic import BaseModel, Field, ValidationError

from app.pipeline.llm import chat_json
from app.pipeline.step01_schemas import AnswerResult, Criterion, CriterionScore, McqMark, Question, Word
from app.pipeline.step03_handwriting import build_transcript
from app.pipeline.step06_prompts import GRADING_SYSTEM_PROMPT, build_written_grading_prompt

LlmJsonFn = Callable[..., dict[str, Any]]
_EMBEDDER = None


# Structured JSON item returned by the local model for a single criterion.
class _LlmCriterionItem(BaseModel):
    criterion_id: str
    earned: float
    justification: str
    confidence: float = Field(default=0.7)
    evidence_quotes: list[str] = Field(default_factory=list)


# Top-level structured JSON response expected from the local grading model.
class _LlmGradingResponse(BaseModel):
    scores: list[_LlmCriterionItem]


# Lazily load the optional MiniLM sentence embedder for semantic similarity checks.
def _get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        from sentence_transformers import SentenceTransformer
        _EMBEDDER = SentenceTransformer("all-MiniLM-L6-v2")
    return _EMBEDDER


# Compute cosine similarity in [0, 1] between a student transcript and a criterion label.
def compute_semantic_similarity(transcript: str, criterion_text: str) -> float:
    embedder = _get_embedder()
    vecs = embedder.encode([transcript, criterion_text], normalize_embeddings=True)
    score = float((vecs[0] * vecs[1]).sum())
    return max(0.0, min(1.0, score))


# Lower criterion confidence when the LLM score and semantic similarity strongly disagree.
def _adjust_confidence_with_similarity(
    earned: float,
    possible: float,
    confidence: float,
    transcript: str,
    criterion: Criterion,
) -> float:
    if not transcript.strip() or possible <= 0:
        return confidence
    try:
        sim = compute_semantic_similarity(transcript, f"{criterion.topic}: {criterion.label}")
    except ImportError:
        return confidence
    ratio = earned / possible
    disagrees = (ratio >= 0.8 and sim < 0.25) or (ratio <= 0.1 and sim > 0.75)
    return round(confidence * 0.7, 4) if disagrees else confidence


# Build a flat inline JSON schema for Ollama structured outputs without $defs references.
def _build_ollama_grading_schema(criterion_ids: Sequence[str]) -> dict[str, Any]:
    item_schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "criterion_id": {"type": "string", "enum": list(criterion_ids)} if criterion_ids else {"type": "string"},
            "earned": {"type": "number"},
            "justification": {"type": "string"},
            "confidence": {"type": "number"},
            "evidence_quotes": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["criterion_id", "earned", "justification", "confidence", "evidence_quotes"],
    }
    return {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": item_schema,
                "minItems": len(criterion_ids),
                "maxItems": len(criterion_ids),
            }
        },
        "required": ["scores"],
    }


# Call the LLM with structured JSON output and retry once if validation fails.
def _invoke_validated_grader(
    prompt: str,
    system_prompt: str,
    criterion_ids: Sequence[str],
    llm_fn: LlmJsonFn,
    model: str | None,
    temperature: float,
    seed: int | None,
    max_retries: int = 1,
) -> _LlmGradingResponse:
    schema = _build_ollama_grading_schema(criterion_ids)
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        retry_hint = "" if attempt == 0 else "\n\nPrevious output was invalid JSON; strictly follow the schema."
        try:
            raw = llm_fn(
                prompt=prompt + retry_hint,
                schema=schema,
                system_prompt=system_prompt,
                model=model,
                temperature=temperature,
                seed=seed,
            )
            return _LlmGradingResponse.model_validate(raw)
        except (ValueError, ValidationError) as exc:
            last_error = exc
    raise ValueError(f"Grader returned invalid structured output after retries: {last_error}")


# Grade a written answer against every rubric criterion with clamped partial credit.
def grade_written_answer(
    question: Question,
    words: Sequence[Word] | None,
    exam_id: str,
    student_ref: str,
    answer_id: str,
    transcript_override: str | None = None,
    low_conf_threshold: float = 0.65,
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    temperature: float = 0.0,
    seed: int | None = None,
    use_semantic_similarity: bool = False,
    system_prompt: str = GRADING_SYSTEM_PROMPT,
    prompt_override: str | None = None,
) -> AnswerResult:
    if transcript_override is not None:
        annotated_transcript = transcript_override
    else:
        annotated_transcript = build_transcript(words or [], low_conf_threshold=low_conf_threshold)
    prompt = prompt_override or build_written_grading_prompt(question, annotated_transcript)
    parsed = _invoke_validated_grader(
        prompt=prompt,
        system_prompt=system_prompt,
        criterion_ids=[c.criterion_id for c in question.criteria],
        llm_fn=llm_fn,
        model=model,
        temperature=temperature,
        seed=seed,
    )
    by_id = {item.criterion_id: item for item in parsed.scores}
    criterion_scores: list[CriterionScore] = []
    for criterion in question.criteria:
        item = by_id.get(criterion.criterion_id)
        if item is None:
            criterion_scores.append(
                CriterionScore(
                    criterion_id=criterion.criterion_id,
                    label=criterion.label,
                    earned=0.0,
                    possible=criterion.points,
                    justification="Criterion omitted by model output; flagged with low confidence.",
                    confidence=0.2,
                    evidence_quotes=[],
                )
            )
            continue
        earned = round(max(0.0, min(criterion.points, float(item.earned))), 2)
        conf = round(max(0.0, min(1.0, float(item.confidence))), 4)
        if use_semantic_similarity:
            conf = _adjust_confidence_with_similarity(earned, criterion.points, conf, annotated_transcript, criterion)
        quotes = [q.strip() for q in item.evidence_quotes if q and q.strip()]
        criterion_scores.append(
            CriterionScore(
                criterion_id=criterion.criterion_id,
                label=criterion.label,
                earned=earned,
                possible=criterion.points,
                justification=item.justification.strip() or "No justification provided.",
                confidence=conf,
                evidence_quotes=quotes,
            )
        )
    # Recompute totals in code instead of relying on model arithmetic.
    total = round(sum(s.earned for s in criterion_scores), 2)
    possible = round(sum(c.points for c in question.criteria), 2)
    return AnswerResult(
        answer_id=answer_id,
        exam_id=exam_id,
        question_id=question.question_id,
        student_ref=student_ref,
        kind="written",
        transcript=annotated_transcript,
        scores=criterion_scores,
        total=total,
        possible=possible,
        graded=True,
    )


# Grade a multiple-choice answer directly against the professor-confirmed answer key.
def grade_mcq_answer(
    question: Question,
    mark: McqMark,
    exam_id: str,
    student_ref: str,
    answer_id: str,
) -> AnswerResult:
    criterion = question.criteria[0] if question.criteria else Criterion(
        criterion_id=f"{question.question_id.lower()}_c1",
        question_id=question.question_id,
        label=f"Correct option ({question.mc_key.key if question.mc_key else '?'})",
        points=1.0,
        topic=question.topic,
    )
    possible = round(criterion.points, 2)
    # Refuse to score MCQ automatically if the professor has not confirmed the key.
    if question.mc_key is None or not question.mc_key.confirmed:
        return AnswerResult(
            answer_id=answer_id,
            exam_id=exam_id,
            question_id=question.question_id,
            student_ref=student_ref,
            kind="mcq",
            transcript=f"Selected: {mark.selected or 'none'} (ungraded — answer key not confirmed)",
            scores=[],
            total=0.0,
            possible=possible,
            graded=False,
        )
    expected = question.mc_key.key.strip().upper()
    selected = mark.selected.strip().upper() if mark.selected else None
    if mark.status == "multiple":
        earned = 0.0
        justification = f"Multiple options marked ({selected or 'ambiguous'}); requires human review."
        transcript = f"Ambiguous multiple marks detected (status: {mark.status})."
    elif mark.status == "blank" or not selected:
        earned = 0.0
        justification = f"No option selected; expected {expected}."
        transcript = "No option marked."
    elif selected == expected:
        earned = possible
        justification = f"Selected option {selected} matches confirmed key {expected}."
        transcript = f"Selected option {selected} (status: {mark.status})."
    else:
        earned = 0.0
        justification = f"Selected option {selected}; expected confirmed key {expected}."
        transcript = f"Selected option {selected} (status: {mark.status})."
    score = CriterionScore(
        criterion_id=criterion.criterion_id,
        label=criterion.label,
        earned=earned,
        possible=possible,
        justification=justification,
        confidence=round(max(0.0, min(1.0, mark.confidence)), 4),
        evidence_quotes=[selected] if selected else [],
    )
    return AnswerResult(
        answer_id=answer_id,
        exam_id=exam_id,
        question_id=question.question_id,
        student_ref=student_ref,
        kind="mcq",
        transcript=transcript,
        scores=[score],
        total=earned,
        possible=possible,
        graded=True,
    )


# Dispatch grading to either the written or multiple-choice grader based on question kind.
def grade_answer(
    question: Question,
    exam_id: str,
    student_ref: str,
    answer_id: str,
    words: Sequence[Word] | None = None,
    mcq_mark: McqMark | None = None,
    **kwargs: Any,
) -> AnswerResult:
    if question.kind == "mcq":
        if mcq_mark is None:
            raise ValueError("mcq_mark is required to grade a multiple-choice question")
        return grade_mcq_answer(question, mcq_mark, exam_id=exam_id, student_ref=student_ref, answer_id=answer_id)
    return grade_written_answer(question, words, exam_id=exam_id, student_ref=student_ref, answer_id=answer_id, **kwargs)
