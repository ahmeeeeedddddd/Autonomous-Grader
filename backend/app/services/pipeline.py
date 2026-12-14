import logging
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Sequence

import cv2
from PIL import Image
from sqlmodel import Session, select

from app.db.models import AnswerRow, ExamRow, JobRow, OverrideRow, PageRow, StudentRow, utcnow
from app.db.session import session_scope
from app.pipeline.step01_schemas import (
    AnswerResult,
    BBox,
    CriterionScore,
    McqMark,
    Page,
    Question,
    Region,
    Word,
)
from app.pipeline.step02_preprocessing import preprocess_exam_page
from app.pipeline.step04_mcq_marks import (
    DEFAULT_OPTIONS,
    OptionAnalysis,
    _crop_region,
    _to_gray,
    analyze_option_mark,
    detect_mcq_mark,
    locate_mcq_options,
)
from app.pipeline.step06_grading import grade_mcq_answer
from app.pipeline.step07_injection import InjectionReport, analyze_and_sanitize, grade_with_injection_defense
from app.pipeline.step08_evidence import build_evidence_boxes
from app.pipeline.step09_uncertainty import UncertaintyConfig, UncertaintyReport, assess_answer, build_review_queue
from app.services.context import AppContext
from app.services.ollama_client import OllamaUnavailable

log = logging.getLogger("gradeassist.pipeline")


# Short random id with a readable prefix.
def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


# Load the stored rubric of an exam as Task 5 Question models.
def exam_questions(exam: ExamRow) -> list[Question]:
    return [Question.model_validate(q) for q in (exam.questions or [])]


# Load every professor correction for one exam/question as Task 10 Correction models.
def load_corrections(session: Session, exam_id: str, question_id: str | None = None) -> list[Any]:
    from app.pipeline.step10_corrections import Correction

    stmt = select(OverrideRow).where(OverrideRow.exam_id == exam_id)
    if question_id is not None:
        stmt = stmt.where(OverrideRow.question_id == question_id)
    rows = session.exec(stmt.order_by(OverrideRow.id)).all()
    return [
        Correction(
            answer_id=r.answer_id,
            question_id=r.question_id,
            criterion_id=r.criterion_id,
            model_earned=r.model_earned,
            professor_earned=r.professor_earned,
            possible=r.possible,
            transcript=r.transcript,
            created_at=r.created_at,
        )
        for r in rows
    ]


# Zero-score result for an empty written answer (no model call needed).
def _empty_written_result(question: Question, exam_id: str, student_ref: str, answer_id: str) -> AnswerResult:
    scores = [
        CriterionScore(
            criterion_id=c.criterion_id,
            label=c.label,
            earned=0.0,
            possible=c.points,
            justification="No answer was found in this region.",
            confidence=0.9,
        )
        for c in question.criteria
    ]
    return AnswerResult(
        answer_id=answer_id,
        exam_id=exam_id,
        question_id=question.question_id,
        student_ref=student_ref,
        kind="written",
        transcript="",
        scores=scores,
        total=0.0,
        possible=round(sum(c.points for c in question.criteria), 2),
    )


# Grade one written answer: Task 7 injection defense + Task 6 grading (+ Task 10 corrections when available).
def grade_written(
    ctx: AppContext,
    question: Question,
    words: list[Word],
    exam_id: str,
    student_ref: str,
    answer_id: str,
    corrections: Sequence[Any],
) -> tuple[AnswerResult, InjectionReport]:
    rt = ctx.runtime
    thr = rt.low_conf_threshold
    report = analyze_and_sanitize(
        words=words,
        low_conf_threshold=thr,
        use_llm=rt.use_llm_injection_detector,
        llm_fn=rt.llm_fn,
        model=rt.model(),
    )
    has_content = bool(re.findall(r"[A-Za-z0-9]{2,}", report.sanitized_transcript))
    if not words or (not has_content and not report.flagged):
        return _empty_written_result(question, exam_id, student_ref, answer_id), report
    if corrections and has_content:
        from app.pipeline.step10_corrections import grade_with_corrections

        result = grade_with_corrections(
            question=question,
            transcript=report.sanitized_transcript,
            exam_id=exam_id,
            student_ref=student_ref,
            answer_id=answer_id,
            corrections=corrections,
            llm_fn=rt.llm_fn,
            model=rt.model(),
        )
        return result, report
    return grade_with_injection_defense(
        question=question,
        words=words,
        exam_id=exam_id,
        student_ref=student_ref,
        answer_id=answer_id,
        low_conf_threshold=thr,
        use_llm_detector=rt.use_llm_injection_detector,
        llm_fn=rt.llm_fn,
        model=rt.model(),
    )


# Detect the MCQ mark plus per-option analyses (Task 4) on a masked page image.
def detect_mark(bgr, region: Region) -> tuple[McqMark, list[OptionAnalysis]]:
    mark = detect_mcq_mark(bgr, region)
    crop, _, _ = _crop_region(bgr, region.bbox)
    gray = _to_gray(crop)
    circles, boxes = locate_mcq_options(bgr, region, options=DEFAULT_OPTIONS)
    analyses = [analyze_option_mark(gray, opt, *circles[opt], boxes[opt]) for opt in DEFAULT_OPTIONS]
    return mark, analyses


# Run Task 2 on one uploaded page and store the masked image, regions and quality result.
def preprocess_page(ctx: AppContext, page: PageRow, student: StudentRow) -> PageRow:
    out_dir = ctx.settings.exams_dir / page.exam_id / "processed"
    with ctx.anonymizer_lock:
        prep = preprocess_exam_page(
            image_path=page.original_path,
            exam_id=page.exam_id,
            page_id=page.id,
            student_id=student.id,
            output_dir=out_dir,
            mapping_store=ctx.anonymizer,
            save_binarized=False,
        )
    page.masked_path = prep.page.image_path
    page.width = prep.page.width
    page.height = prep.page.height
    page.quality_ok = prep.quality.quality_ok
    page.quality_warnings = list(prep.quality.warnings)
    page.regions = [r.model_dump() for r in prep.regions]
    page.processed = True
    return page


# Grade every region of one page and store one AnswerRow per question.
def grade_page(
    ctx: AppContext,
    session: Session,
    exam: ExamRow,
    student: StudentRow,
    page: PageRow,
    questions: dict[str, Question],
    on_answer: Callable[[str], None],
) -> None:
    rt = ctx.runtime
    page_model = Page(
        page_id=page.id,
        exam_id=exam.id,
        student_ref=student.student_ref,
        image_path=page.masked_path or page.original_path,
        width=page.width,
        height=page.height,
        quality_ok=page.quality_ok,
        quality_warnings=list(page.quality_warnings or []),
    )
    regions = [Region.model_validate(r) for r in page.regions or []]
    pil_image: Image.Image | None = None
    bgr = None
    config = UncertaintyConfig(low_conf_threshold=rt.low_conf_threshold)
    for region in regions:
        question = questions.get(region.question_id)
        if region.kind not in ("written", "mcq") or question is None:
            continue
        existing = session.exec(
            select(AnswerRow).where(
                AnswerRow.exam_id == exam.id,
                AnswerRow.student_id == student.id,
                AnswerRow.question_id == question.question_id,
            )
        ).first()
        if existing is not None and existing.reviewed:
            on_answer(f"Kept your reviewed grade · {student.code} · {question.question_id}")
            continue
        row = existing or AnswerRow(
            id=new_id("a"), exam_id=exam.id, student_id=student.id, page_id=page.id,
            question_id=question.question_id, kind=question.kind,
        )
        row.kind = question.kind
        row.page_id = page.id
        row.region_bbox = region.bbox.model_dump()
        row.error = None
        try:
            if question.kind == "written":
                on_answer(f"Reading handwriting · {student.code} · {question.question_id}")
                if existing is not None and existing.words:
                    words = [Word.model_validate(w) for w in existing.words]
                else:
                    if pil_image is None:
                        pil_image = Image.open(page_model.image_path).convert("RGB")
                    words, _ = rt.transcribe(page_model, region, pil_image, page.file_name)
                corrections = load_corrections(session, exam.id, question.question_id)
                result, injection = grade_written(
                    ctx, question, words, exam.id, student.student_ref, row.id, corrections
                )
                evidence = build_evidence_boxes(
                    result, page.width, page.height, words=injection.sanitized_words or words
                )
                report = assess_answer(
                    question, result, words=words, injection_report=injection,
                    run_sensitivity=rt.run_sensitivity, llm_fn=rt.llm_fn, model=rt.model(), config=config,
                )
                row.words = [w.model_dump() for w in words]
                row.injection = injection.model_dump()
                row.mcq_mark = None
                row.option_analyses = []
            else:
                on_answer(f"Detecting marks · {student.code} · {question.question_id}")
                if bgr is None:
                    bgr = cv2.imread(page_model.image_path, cv2.IMREAD_COLOR)
                mark, analyses = detect_mark(bgr, region)
                result = grade_mcq_answer(question, mark, exam.id, student.student_ref, row.id)
                evidence = build_evidence_boxes(
                    result, page.width, page.height, mcq_mark=mark, region_bbox=region.bbox
                )
                report = assess_answer(
                    question, result, mcq_mark=mark, option_analyses=analyses,
                    run_sensitivity=rt.run_sensitivity, llm_fn=rt.llm_fn, model=rt.model(), config=config,
                )
                row.words = []
                row.injection = None
                row.mcq_mark = mark.model_dump()
                row.option_analyses = [a.model_dump() for a in analyses]
            row.result = result.model_dump()
            row.model_result = result.model_dump()
            row.evidence = [b.model_dump() for b in evidence]
            row.uncertainty = report.model_dump()
            row.flagged = report.flagged or not result.graded
        except OllamaUnavailable:
            raise
        except Exception as exc:  # one broken answer must not stop the job
            log.exception("Grading failed for %s %s", student.code, question.question_id)
            row.error = f"{type(exc).__name__}: {exc}"
            row.flagged = True
            if not row.result:
                possible = round(sum(c.points for c in question.criteria), 2)
                row.result = AnswerResult(
                    answer_id=row.id, exam_id=exam.id, question_id=question.question_id,
                    student_ref=student.student_ref, kind=question.kind,
                    transcript=f"Grading failed: {exc}", total=0.0, possible=possible, graded=False,
                ).model_dump()
        row.updated_at = utcnow()
        session.add(row)
        session.commit()


# Recompute review priorities (Task 9) for all unreviewed answers of an exam.
def refresh_priorities(session: Session, exam_id: str) -> None:
    rows = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id)).all()
    reports = []
    for row in rows:
        row.priority = 0
        if row.reviewed or not row.uncertainty:
            continue
        reports.append(UncertaintyReport.model_validate(row.uncertainty))
    queue = build_review_queue(reports)
    priority_by_id = {r.answer_id: r.priority for r in queue}
    next_priority = len(queue) + 1
    for row in rows:
        if row.reviewed:
            continue
        if row.id in priority_by_id:
            row.priority = priority_by_id[row.id]
        elif row.flagged:  # flagged for an error or an unconfirmed key, outside Task 9's queue
            row.priority = next_priority
            next_priority += 1
        session.add(row)
    session.commit()


# Recompute each student's total score and status from their answers.
def refresh_students(session: Session, exam_id: str, running: bool = False) -> None:
    students = session.exec(select(StudentRow).where(StudentRow.exam_id == exam_id)).all()
    for student in students:
        answers = session.exec(select(AnswerRow).where(AnswerRow.student_id == student.id)).all()
        if not answers:
            if not running:
                student.status = "queued"
            session.add(student)
            continue
        needs_review = any(a.flagged and not a.reviewed for a in answers)
        student.status = "review" if needs_review else "graded"
        session.add(student)
    session.commit()


# Write job progress (0-100) and the current step text.
def _update_job(ctx: AppContext, job_id: str, **fields: Any) -> None:
    with session_scope(ctx.engine) as session:
        job = session.get(JobRow, job_id)
        if job is None:
            return
        for key, value in fields.items():
            setattr(job, key, value)
        session.add(job)


# Run a full grading job for one exam: preprocess pages, grade answers, then set review priorities.
def run_grading_job(ctx: AppContext, job_id: str) -> None:
    with session_scope(ctx.engine) as session:
        job = session.get(JobRow, job_id)
        if job is None:
            return
        exam_id = job.exam_id
    _update_job(ctx, job_id, status="running", started_at=utcnow(), progress=0, current_step="Starting")
    try:
        with Session(ctx.engine, expire_on_commit=False) as session:
            exam = session.get(ExamRow, exam_id)
            if exam is None:
                raise ValueError(f"Exam {exam_id} not found")
            questions = {q.question_id: q for q in exam_questions(exam)}
            students = session.exec(
                select(StudentRow).where(StudentRow.exam_id == exam_id).order_by(StudentRow.seq)
            ).all()
            pages_by_student = {
                s.id: session.exec(
                    select(PageRow).where(PageRow.student_id == s.id).order_by(PageRow.page_number)
                ).all()
                for s in students
            }
            total_units = sum(len(p) for p in pages_by_student.values()) * (1 + max(1, len(questions)))
            done = 0

            def tick(step: str) -> None:
                nonlocal done
                done += 1
                pct = min(99, int(100 * done / max(1, total_units)))
                _update_job(ctx, job_id, progress=pct, current_step=step)

            for student in students:
                student.status = "grading"
                session.add(student)
                session.commit()
                for page in pages_by_student[student.id]:
                    if not page.processed:
                        tick(f"Cleaning page · {student.code}")
                        preprocess_page(ctx, page, student)
                        session.add(page)
                        session.commit()
                    else:
                        tick(f"Page already cleaned · {student.code}")
                    grade_page(ctx, session, exam, student, page, questions, tick)
                refresh_students(session, exam_id, running=True)
            refresh_priorities(session, exam_id)
            refresh_students(session, exam_id)
        _update_job(ctx, job_id, status="done", progress=100, current_step="Grading complete", finished_at=utcnow())
    except OllamaUnavailable as exc:
        _update_job(ctx, job_id, status="failed", error=f"Local model not running: {exc}", finished_at=utcnow(),
                    current_step="Stopped")
        _reset_grading_students(ctx, exam_id)
    except Exception as exc:
        log.exception("Grading job %s failed", job_id)
        _update_job(ctx, job_id, status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=utcnow(),
                    current_step="Stopped")
        _reset_grading_students(ctx, exam_id)


# After a failed job, put students left in "grading" back to their real status.
def _reset_grading_students(ctx: AppContext, exam_id: str) -> None:
    with Session(ctx.engine) as session:
        refresh_students(session, exam_id)


# Page image path safe to serve: only the masked copy.
def masked_image_path(page: PageRow) -> Path | None:
    if not page.masked_path:
        return None
    path = Path(page.masked_path)
    return path if path.exists() else None


# Bounding box of a stored region (used by evidence and appeals).
def stored_region_bbox(row: AnswerRow) -> BBox | None:
    return BBox.model_validate(row.region_bbox) if row.region_bbox else None
