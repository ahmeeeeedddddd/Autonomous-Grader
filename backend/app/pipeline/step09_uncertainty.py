import re
from typing import TYPE_CHECKING, Any, Callable, Literal, Sequence
from pydantic import BaseModel, Field

from app.pipeline.llm import chat_json
from app.pipeline.step01_schemas import AnswerResult, McqMark, Question, Word
from app.pipeline.step06_grading import LlmJsonFn, grade_mcq_answer, grade_written_answer
from app.pipeline.step07_injection import FLAG_REASON_INJECTION, InjectionReport

if TYPE_CHECKING:
    from app.pipeline.step04_mcq_marks import OptionAnalysis

# Flag reasons shared with the frontend FlagReason union and docs/API_CONTRACT.md.
FLAG_UNCLEAR_HANDWRITING: str = "Unclear handwriting"
FLAG_AMBIGUOUS_MARK: str = "Ambiguous mark"
FLAG_UNCLEAR_WORD: str = "Grade depends on unclear word"
FLAG_INJECTION: str = FLAG_REASON_INJECTION

FlagReason = Literal[
    "Unclear handwriting",
    "Ambiguous mark",
    "Grade depends on unclear word",
    "Possible instruction in answer",
]
REASON_ORDER: tuple[str, ...] = (FLAG_UNCLEAR_WORD, FLAG_AMBIGUOUS_MARK, FLAG_INJECTION, FLAG_UNCLEAR_HANDWRITING)

DEFAULT_MCQ_OPTIONS: tuple[str, ...] = ("A", "B", "C", "D")
BLANK_READING: str = "blank"

# Re-grade a written answer from a candidate transcript; returns the hypothetical AnswerResult.
RegradeFn = Callable[[str], AnswerResult]


# Tunable thresholds for the sensitivity check and flagging policy.
class UncertaintyConfig(BaseModel):
    low_conf_threshold: float = Field(default=0.65, ge=0.0, le=1.0)
    very_low_conf_threshold: float = Field(default=0.40, ge=0.0, le=1.0)
    unclear_fraction_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    min_words_for_fraction_rule: int = Field(default=4, ge=1)
    min_alt_confidence: float = Field(default=0.05, ge=0.0, le=1.0)
    max_words_to_test: int = Field(default=3, ge=0)
    max_readings_per_word: int = Field(default=3, ge=2)
    min_score_delta: float = Field(default=0.5, gt=0.0)
    mark_conf_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    grader_conf_threshold: float = Field(default=0.60, ge=0.0, le=1.0)


# Score obtained when one uncertain input is read a particular way.
class ReadingOutcome(BaseModel):
    reading: str
    input_confidence: float | None = None
    total: float = Field(..., ge=0.0)
    possible: float = Field(..., ge=0.0)


# Result of perturbing one uncertain word or mark and re-scoring the answer.
class SensitivityProbe(BaseModel):
    target_kind: Literal["word", "mark"]
    target_id: str
    observed: str | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    relevant: bool = True
    tested: bool = True
    outcomes: list[ReadingOutcome] = Field(default_factory=list)
    swing: float = Field(default=0.0, ge=0.0)
    changes_score: bool = False
    note: str = ""


# Per-source confidences and their combination for one answer.
class ConfidenceBreakdown(BaseModel):
    htr: float | None = None
    mark: float | None = None
    grader: float = Field(..., ge=0.0, le=1.0)
    combined: float = Field(..., ge=0.0, le=1.0)
    low_conf_words: int = 0
    total_words: int = 0


# Full uncertainty assessment of one graded answer, ready for the review queue.
class UncertaintyReport(BaseModel):
    answer_id: str
    question_id: str
    student_ref: str
    kind: Literal["written", "mcq"]
    flagged: bool
    reasons: list[FlagReason] = Field(default_factory=list)
    reason_details: list[str] = Field(default_factory=list)
    confidence: ConfidenceBreakdown
    probes: list[SensitivityProbe] = Field(default_factory=list)
    max_score_swing: float = Field(default=0.0, ge=0.0)
    possible: float = Field(default=0.0, ge=0.0)
    priority_score: float = Field(default=0.0, ge=0.0, le=1.0)
    priority: int = Field(default=0, ge=0)
    injection_text: str | None = None
    regrade_calls: int = 0


# Format a point value without a trailing ".0" (4.0 -> "4", 2.5 -> "2.5").
def format_points(value: float) -> str:
    rounded = round(float(value), 2)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:g}"


# Normalize a word reading for deduplication (case and surrounding punctuation ignored).
def _norm_reading(text: str) -> str:
    return re.sub(r"[^\w]+", "", text.lower())


# HTR confidence for a written answer: average of the mean and the weakest word, so one bad word still counts.
def htr_confidence(words: Sequence[Word]) -> float | None:
    confs = [w.confidence for w in words if w.text.strip()]
    if not confs:
        return None
    return round(0.5 * (sum(confs) / len(confs)) + 0.5 * min(confs), 4)


# Grader confidence: points-weighted mean of per-criterion confidences.
def grader_confidence(result: AnswerResult) -> float:
    if not result.scores:
        return 1.0 if result.graded else 0.0
    weight = sum(s.possible for s in result.scores)
    if weight <= 0:
        return round(sum(s.confidence for s in result.scores) / len(result.scores), 4)
    return round(sum(s.confidence * s.possible for s in result.scores) / weight, 4)


# Combine input (HTR or mark) confidence with grader confidence as independent sources.
def combine_confidences(htr: float | None, mark: float | None, grader: float) -> float:
    combined = grader
    for part in (htr, mark):
        if part is not None:
            combined *= part
    return round(max(0.0, min(1.0, combined)), 4)


# Render a transcript like step03.build_transcript, substituting one word with a hypothetical reading.
def render_transcript_with_reading(
    words: Sequence[Word],
    target_word_id: str | None = None,
    reading: str | None = None,
    low_conf_threshold: float | None = None,
) -> str:
    tokens: list[str] = []
    for word in words:
        if target_word_id is not None and word.word_id == target_word_id:
            # The hypothesis is rendered as a confident word so only its content differs between readings.
            text = (reading or "").strip()
            if text:
                tokens.append(text)
            continue
        text = word.text.strip()
        if not text:
            continue
        if low_conf_threshold is not None and word.confidence < low_conf_threshold:
            tokens.append(f"[{text}?]")
        else:
            tokens.append(text)
    return " ".join(tokens)


# Collect distinct candidate readings for a word: the primary reading first, then plausible alternatives.
def candidate_readings(word: Word, config: UncertaintyConfig) -> list[tuple[str, float]]:
    seen: set[str] = set()
    readings: list[tuple[str, float]] = []
    pool = [(word.text, word.confidence)] + [
        (alt.text, alt.confidence) for alt in sorted(word.alternatives, key=lambda a: a.confidence, reverse=True)
    ]
    for idx, (text, conf) in enumerate(pool):
        key = _norm_reading(text)
        if not key or key in seen:
            continue
        if idx > 0 and conf < config.min_alt_confidence:
            continue
        seen.add(key)
        readings.append((text.strip(), round(conf, 4)))
        if len(readings) >= config.max_readings_per_word:
            break
    return readings


# Decide whether an uncertain word plausibly matters for grading (quoted as evidence or rubric/question vocabulary).
def _word_is_relevant(word: Word, readings: Sequence[tuple[str, float]], result: AnswerResult, question: Question | None) -> bool:
    quote_text = " ".join(q for s in result.scores for q in s.evidence_quotes).lower()
    rubric_text = ""
    if question is not None:
        rubric_text = " ".join([question.text, question.topic, *(c.label for c in question.criteria)]).lower()
    for text, _ in readings:
        key = _norm_reading(text)
        if len(key) < 3:
            continue
        if key in re.sub(r"[^\w\s]", "", quote_text) or key in re.sub(r"[^\w\s]", "", rubric_text):
            return True
    return False


# Rank uncertain words for testing: relevant words first, then by lowest confidence.
def select_uncertain_words(
    words: Sequence[Word],
    result: AnswerResult,
    config: UncertaintyConfig,
    question: Question | None = None,
) -> list[tuple[Word, list[tuple[str, float]], bool]]:
    picked: list[tuple[Word, list[tuple[str, float]], bool]] = []
    for word in words:
        if not word.text.strip() or word.confidence >= config.low_conf_threshold:
            continue
        readings = candidate_readings(word, config)
        relevant = _word_is_relevant(word, readings, result, question)
        picked.append((word, readings, relevant))
    picked.sort(key=lambda item: (not item[2], item[0].confidence))
    return picked


# Build the default regrader that re-scores a candidate transcript with the Task 6 local-model grader.
def make_llm_regrader(
    question: Question,
    exam_id: str,
    student_ref: str,
    answer_id: str,
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    seed: int | None = 7,
    **grading_kwargs: Any,
) -> RegradeFn:
    def _regrade(transcript: str) -> AnswerResult:
        return grade_written_answer(
            question=question,
            words=None,
            exam_id=exam_id,
            student_ref=student_ref,
            answer_id=answer_id,
            transcript_override=transcript,
            llm_fn=llm_fn,
            model=model,
            temperature=0.0,
            seed=seed,
            **grading_kwargs,
        )

    return _regrade


# Re-grade each uncertain word under its candidate readings and record whether the total score moves.
def run_word_sensitivity(
    words: Sequence[Word],
    result: AnswerResult,
    regrade_fn: RegradeFn | None,
    config: UncertaintyConfig | None = None,
    question: Question | None = None,
) -> tuple[list[SensitivityProbe], int]:
    cfg = config or UncertaintyConfig()
    cache: dict[str, AnswerResult | None] = {}
    calls = 0
    probes: list[SensitivityProbe] = []
    candidates = select_uncertain_words(words, result, cfg, question=question)

    for rank, (word, readings, relevant) in enumerate(candidates):
        base = SensitivityProbe(
            target_kind="word",
            target_id=word.word_id,
            observed=word.text,
            confidence=round(word.confidence, 4),
            relevant=relevant,
        )
        if rank >= cfg.max_words_to_test:
            probes.append(base.model_copy(update={"tested": False, "note": "Not tested: per-answer test budget reached."}))
            continue
        if len(readings) < 2:
            probes.append(base.model_copy(update={"tested": False, "note": "Not tested: recognizer offered no alternative reading."}))
            continue
        if regrade_fn is None:
            probes.append(base.model_copy(update={"tested": False, "note": "Not tested: no regrader available."}))
            continue

        outcomes: list[ReadingOutcome] = []
        failed = False
        for text, conf in readings:
            transcript = render_transcript_with_reading(words, word.word_id, text, cfg.low_conf_threshold)
            if transcript not in cache:
                calls += 1
                try:
                    cache[transcript] = regrade_fn(transcript)
                except Exception:
                    cache[transcript] = None
            regraded = cache[transcript]
            if regraded is None:
                failed = True
                break
            outcomes.append(ReadingOutcome(reading=text, input_confidence=conf, total=regraded.total, possible=regraded.possible))
        if failed or not outcomes:
            probes.append(base.model_copy(update={"tested": False, "note": "Not tested: regrading failed."}))
            continue

        totals = [o.total for o in outcomes]
        swing = round(max(totals) - min(totals), 2)
        probes.append(
            base.model_copy(
                update={
                    "outcomes": outcomes,
                    "swing": swing,
                    "changes_score": swing >= cfg.min_score_delta,
                }
            )
        )
    return probes, calls


# Determine which options an ambiguous MCQ mark could plausibly mean.
def mcq_candidate_options(
    mark: McqMark,
    option_analyses: Sequence["OptionAnalysis"] | None = None,
    all_options: Sequence[str] | None = None,
) -> list[str | None]:
    options = list(all_options or mark.option_boxes.keys() or DEFAULT_MCQ_OPTIONS)
    selected = mark.selected.strip().upper() if mark.selected else None
    cands: list[str | None] = []

    def _add(opt: str | None) -> None:
        if opt not in cands:
            cands.append(opt)

    if selected:
        _add(selected)
    if option_analyses:
        # Every option with any ink is a candidate; a faint-only answer may also be a stray mark (blank).
        inked = sorted(
            (a for a in option_analyses if a.state != "unmarked"),
            key=lambda a: a.strength,
            reverse=True,
        )
        for analysis in inked:
            _add(analysis.option.upper())
        if mark.status in ("faint", "blank") or all(a.state != "marked" for a in option_analyses):
            _add(None)
        return cands

    # Without per-option analyses fall back to conservative candidate sets by status.
    if mark.status == "faint":
        _add(None)
    elif mark.status in ("multiple", "crossed"):
        for opt in options:
            _add(opt.upper())
        if mark.status == "crossed" and not selected:
            _add(None)
    elif mark.status == "blank":
        _add(None)
        for opt in options:
            _add(opt.upper())
    else:
        for opt in options:
            _add(opt.upper())
    return cands


# Decide whether an MCQ mark is uncertain enough to warrant a sensitivity check.
def mark_needs_check(
    mark: McqMark,
    config: UncertaintyConfig,
    option_analyses: Sequence["OptionAnalysis"] | None = None,
) -> bool:
    if mark.status != "ok" and mark.status != "blank":
        return True
    if mark.confidence < config.mark_conf_threshold:
        return True
    if option_analyses:
        extra_ink = [a for a in option_analyses if a.state != "unmarked" and a.option.upper() != (mark.selected or "").upper()]
        return bool(extra_ink)
    return False


# Re-score an MCQ answer for each plausible reading of an ambiguous mark against the confirmed key.
def run_mark_sensitivity(
    question: Question,
    mark: McqMark,
    result: AnswerResult,
    option_analyses: Sequence["OptionAnalysis"] | None = None,
    config: UncertaintyConfig | None = None,
) -> SensitivityProbe | None:
    cfg = config or UncertaintyConfig()
    if not mark_needs_check(mark, cfg, option_analyses):
        return None
    base = SensitivityProbe(
        target_kind="mark",
        target_id=question.question_id,
        observed=mark.selected,
        confidence=round(mark.confidence, 4),
        note=f"Mark status: {mark.status}",
    )
    if question.mc_key is None or not question.mc_key.confirmed:
        return base.model_copy(update={"tested": False, "note": "Not tested: answer key not confirmed by professor."})

    outcomes: list[ReadingOutcome] = []
    for opt in mcq_candidate_options(mark, option_analyses):
        hypothetical = mark.model_copy(update={"selected": opt, "status": "ok" if opt else "blank"})
        scored = grade_mcq_answer(
            question,
            hypothetical,
            exam_id=result.exam_id,
            student_ref=result.student_ref,
            answer_id=result.answer_id,
        )
        outcomes.append(ReadingOutcome(reading=opt or BLANK_READING, total=scored.total, possible=scored.possible))
    totals = [o.total for o in outcomes]
    swing = round(max(totals) - min(totals), 2) if totals else 0.0
    return base.model_copy(
        update={
            "outcomes": outcomes,
            "swing": swing,
            "changes_score": swing >= min(cfg.min_score_delta, result.possible or cfg.min_score_delta),
        }
    )


# Describe a score-changing probe in professor-facing language.
def _describe_probe(probe: SensitivityProbe) -> str:
    parts = [f"'{o.reading}' -> {format_points(o.total)}/{format_points(o.possible)}" for o in probe.outcomes]
    if probe.target_kind == "word":
        return f"Unclear word '{probe.observed}' ({probe.confidence:.0%} confident): " + ", ".join(parts)
    return f"Ambiguous mark ({probe.note.split(': ')[-1]}): if " + ", if ".join(parts)


# Combine impact, uncertainty, and injection risk into a [0, 1] review priority score.
def compute_priority_score(
    reasons: Sequence[str],
    max_swing: float,
    possible: float,
    combined_confidence: float,
    injection_risk: float = 0.0,
    estimated_impact: float = 0.0,
) -> float:
    if not reasons:
        return 0.0
    impact = max(max_swing / possible if possible > 0 else 0.0, estimated_impact)
    score = 0.5 * min(1.0, impact) + 0.3 * (1.0 - combined_confidence) + 0.2 * injection_risk
    score += 0.05 * max(0, len(reasons) - 1)
    return round(max(0.0, min(1.0, score)), 4)


# Assess one graded answer: combine confidences, run sensitivity checks, and decide flag reasons.
def assess_answer(
    question: Question,
    result: AnswerResult,
    words: Sequence[Word] | None = None,
    mcq_mark: McqMark | None = None,
    option_analyses: Sequence["OptionAnalysis"] | None = None,
    injection_report: InjectionReport | None = None,
    regrade_fn: RegradeFn | None = None,
    run_sensitivity: bool = True,
    llm_fn: LlmJsonFn = chat_json,
    model: str | None = None,
    config: UncertaintyConfig | None = None,
) -> UncertaintyReport:
    cfg = config or UncertaintyConfig()
    reasons: list[str] = []
    details: list[str] = []
    probes: list[SensitivityProbe] = []
    calls = 0

    grader_conf = grader_confidence(result)
    htr_conf: float | None = None
    mark_conf: float | None = None
    low_words = 0
    total_words = 0
    estimated_impact = 0.0

    if result.kind == "written":
        # Probe the words the grader actually saw: sanitized words when an injection was neutralized.
        if injection_report is not None and injection_report.flagged and words is not None:
            active_words = list(injection_report.sanitized_words)
        else:
            active_words = list(words or [])
        content_words = [w for w in active_words if w.text.strip()]
        total_words = len(content_words)
        low_words = sum(1 for w in content_words if w.confidence < cfg.low_conf_threshold)
        htr_conf = htr_confidence(content_words)

        if content_words and result.graded:
            active_regrader = regrade_fn
            if active_regrader is None and run_sensitivity:
                active_regrader = make_llm_regrader(
                    question, result.exam_id, result.student_ref, result.answer_id, llm_fn=llm_fn, model=model
                )
            if not run_sensitivity:
                active_regrader = None
            word_probes, calls = run_word_sensitivity(content_words, result, active_regrader, cfg, question=question)
            probes.extend(word_probes)

        changing = [p for p in probes if p.changes_score]
        if changing:
            reasons.append(FLAG_UNCLEAR_WORD)
            details.extend(_describe_probe(p) for p in changing)

        # Untestable but important words, or a transcript that is mostly unreadable, cannot be certified stable.
        untested_critical = [
            p for p in probes
            if not p.tested and (p.relevant or p.confidence < cfg.very_low_conf_threshold)
            and "budget" not in p.note
        ]
        low_fraction = low_words / total_words if total_words else 0.0
        mostly_unreadable = total_words >= cfg.min_words_for_fraction_rule and low_fraction >= cfg.unclear_fraction_threshold
        if untested_critical or mostly_unreadable:
            reasons.append(FLAG_UNCLEAR_HANDWRITING)
            if mostly_unreadable:
                details.append(f"{low_words}/{total_words} words recognized with low confidence ({low_fraction:.0%}).")
            for p in untested_critical:
                details.append(f"Word '{p.observed}' ({p.confidence:.0%} confident) could not be checked. {p.note}")
            weak_points = sum(s.possible for s in result.scores if s.confidence < cfg.grader_conf_threshold)
            estimated_impact = max(0.25, weak_points / result.possible) if result.possible else 0.25

    elif result.kind == "mcq" and mcq_mark is not None:
        mark_conf = round(mcq_mark.confidence, 4)
        probe = run_mark_sensitivity(question, mcq_mark, result, option_analyses, cfg)
        if probe is not None:
            probes.append(probe)
            if probe.changes_score:
                reasons.append(FLAG_AMBIGUOUS_MARK)
                details.append(_describe_probe(probe))

    injection_text: str | None = None
    injection_risk = 0.0
    if injection_report is not None and injection_report.flagged:
        reasons.append(FLAG_INJECTION)
        injection_text = injection_report.suspicious_text
        injection_risk = injection_report.risk_score
        details.append(f"Possible instruction neutralized before grading: \"{injection_text}\"")

    ordered_reasons = [r for r in REASON_ORDER if r in reasons]
    combined = combine_confidences(htr_conf, mark_conf, grader_conf)
    max_swing = max((p.swing for p in probes if p.changes_score), default=0.0)
    priority_score = compute_priority_score(
        ordered_reasons,
        max_swing=max_swing,
        possible=result.possible,
        combined_confidence=combined,
        injection_risk=injection_risk,
        estimated_impact=estimated_impact,
    )
    return UncertaintyReport(
        answer_id=result.answer_id,
        question_id=result.question_id,
        student_ref=result.student_ref,
        kind=result.kind,
        flagged=bool(ordered_reasons),
        reasons=ordered_reasons,  # type: ignore[arg-type]
        reason_details=details,
        confidence=ConfidenceBreakdown(
            htr=htr_conf,
            mark=mark_conf,
            grader=grader_conf,
            combined=combined,
            low_conf_words=low_words,
            total_words=total_words,
        ),
        probes=probes,
        max_score_swing=max_swing,
        possible=result.possible,
        priority_score=priority_score,
        injection_text=injection_text,
        regrade_calls=calls,
    )


# Order flagged answers for the review queue and assign 1-based priorities (1 = review first).
def build_review_queue(
    reports: Sequence[UncertaintyReport],
    include_unflagged: bool = False,
) -> list[UncertaintyReport]:
    pool = [r for r in reports if r.flagged or include_unflagged]
    ordered = sorted(
        pool,
        key=lambda r: (not r.flagged, -r.priority_score, -r.max_score_swing, r.confidence.combined, r.answer_id),
    )
    return [r.model_copy(update={"priority": idx}) for idx, r in enumerate(ordered, start=1)]


# Pick the most score-changing probe and convert it to the frontend AnswerSensitivity shape.
def to_frontend_sensitivity(report: UncertaintyReport) -> dict[str, Any] | None:
    changing = [p for p in report.probes if p.changes_score and p.outcomes]
    if not changing:
        return None
    best = max(changing, key=lambda p: (p.swing, -p.confidence))
    if best.target_kind == "word":
        label = f"{best.observed}?"
    else:
        label = f"{best.target_id} mark ({best.note.split(': ')[-1]})"
    return {
        "word": label,
        "options": [
            {"reading": o.reading, "score": f"{format_points(o.total)}/{format_points(o.possible)}"}
            for o in best.outcomes
        ],
    }


# Produce the Task 9 fields of the frontend AnswerDetail payload (reasons, priority, sensitivity, injection).
def to_frontend_review_fields(report: UncertaintyReport) -> dict[str, Any]:
    return {
        "reasons": list(report.reasons),
        "priority": report.priority,
        "sensitivity": to_frontend_sensitivity(report),
        "injection": report.injection_text,
    }


# Count how many answers each flag reason applies to, for queue filters and evaluation.
def summarize_flags(reports: Sequence[UncertaintyReport]) -> dict[str, Any]:
    total = len(reports)
    flagged = [r for r in reports if r.flagged]
    by_reason = {reason: sum(1 for r in flagged if reason in r.reasons) for reason in REASON_ORDER}
    return {
        "total_answers": total,
        "flagged_answers": len(flagged),
        "flag_rate": round(len(flagged) / total, 4) if total else 0.0,
        "by_reason": by_reason,
        "regrade_calls": sum(r.regrade_calls for r in reports),
        "mean_combined_confidence": round(
            sum(r.confidence.combined for r in reports) / total, 4
        ) if total else 0.0,
    }
