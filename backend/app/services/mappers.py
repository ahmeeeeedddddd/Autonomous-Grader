from datetime import datetime
from typing import Optional

from sqlmodel import Session, func, select

from app.api import schemas as api
from app.db.models import AnswerRow, AppealRow, ExamRow, JobRow, PageRow, StudentRow
from app.pipeline.step01_schemas import AnswerResult, AppealResult, EvidenceBox, Question
from app.pipeline.step09_uncertainty import UncertaintyReport, to_frontend_review_fields

_VALID_REASONS = {
    "Unclear handwriting",
    "Ambiguous mark",
    "Grade depends on unclear word",
    "Possible instruction in answer",
}


# ISO-8601 UTC string for a stored timestamp.
def iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    text = value.isoformat()
    return text.replace("+00:00", "Z") if "+" in text else text + "Z"


# Total points available on an exam (sum over all question criteria).
def exam_max_score(exam: ExamRow) -> float:
    total = 0.0
    for q in exam.questions or []:
        total += sum(float(c.get("points", 0)) for c in q.get("criteria", []))
    return round(total, 2)


# Exam summary with live counters (students, graded, answers needing review, open appeals).
def exam_to_api(session: Session, exam: ExamRow) -> api.Exam:
    students = session.exec(select(StudentRow).where(StudentRow.exam_id == exam.id)).all()
    graded = sum(1 for s in students if s.status in ("graded", "review"))
    needs_review = session.exec(
        select(func.count()).select_from(AnswerRow).where(
            AnswerRow.exam_id == exam.id, AnswerRow.flagged == True, AnswerRow.reviewed == False  # noqa: E712
        )
    ).one()
    open_appeals = session.exec(
        select(func.count()).select_from(AppealRow).where(AppealRow.exam_id == exam.id, AppealRow.decision == None)  # noqa: E711
    ).one()
    latest = session.exec(
        select(JobRow).where(JobRow.exam_id == exam.id).order_by(JobRow.created_at.desc())
    ).first()
    if latest is not None and latest.status in ("queued", "running"):
        status = "processing"
    elif students and graded == len(students) and needs_review == 0:
        status = "completed"
    elif graded > 0:
        status = "review"
    else:
        status = "processing"
    return api.Exam(
        id=exam.id,
        title=exam.title,
        course=exam.course,
        date=exam.date,
        status=status,
        students=len(students),
        graded=graded,
        needsReview=int(needs_review),
        appeals=int(open_appeals),
        maxScore=exam_max_score(exam),
        latestJobId=latest.id if latest else None,
    )


# Student roster row; the real name comes from the anonymizer mapping (or the code if unknown).
def student_to_api(session: Session, student: StudentRow, name: Optional[str], possible: float) -> api.Student:
    answers = session.exec(select(AnswerRow).where(AnswerRow.student_id == student.id)).all()
    score = round(sum(float(a.result.get("total", 0)) for a in answers), 2) if answers else None
    return api.Student(
        id=student.id,
        code=student.code,
        name=name or student.code,
        status=student.status,
        score=score,
        possible=possible,
    )


# Full answer detail for the review screens, mapped from the stored pipeline outputs.
def answer_to_detail(
    row: AnswerRow,
    question: Optional[Question],
    student: Optional[StudentRow],
    page: Optional[PageRow],
) -> api.AnswerDetail:
    result = AnswerResult.model_validate(row.result)
    criteria = [
        api.Criterion(
            id=s.criterion_id,
            label=s.label,
            earned=s.earned,
            possible=s.possible,
            justification=s.justification,
            confidence=s.confidence,
        )
        for s in result.scores
    ]
    if not criteria and question is not None:
        reason = row.error or "Not graded yet (answer key not confirmed)."
        criteria = [
            api.Criterion(id=c.criterion_id, label=c.label, earned=0, possible=c.points,
                          justification=reason, confidence=0.0)
            for c in question.criteria
        ]
    boxes = [
        api.BoundingBox(
            id=b.box_id, x=b.x, y=b.y, w=b.w, h=b.h, kind=b.kind, criterionId=b.criterion_id, text=b.text
        )
        for b in (EvidenceBox.model_validate(e) for e in row.evidence or [])
    ]
    reasons: list[str] = []
    sensitivity = None
    injection = None
    if row.uncertainty:
        fields = to_frontend_review_fields(UncertaintyReport.model_validate(row.uncertainty))
        reasons = [r for r in fields["reasons"] if r in _VALID_REASONS]
        sensitivity = fields["sensitivity"]
        injection = fields["injection"]
    transcript = result.transcript
    if row.error:
        transcript = f"{transcript}\n\n[Grading error: {row.error}]".strip()
    image_url = f"/api/v1/pages/{page.id}/image" if page is not None and page.masked_path else None
    return api.AnswerDetail(
        id=row.id,
        examId=row.exam_id,
        studentId=row.student_id,
        question=row.question_id,
        questionText=question.text if question else row.question_id,
        type="mc" if row.kind == "mcq" else "written",
        reasons=reasons,
        priority=row.priority,
        transcript=transcript,
        criteria=criteria,
        boxes=boxes,
        sensitivity=sensitivity,
        injection=injection,
        pageImageUrl=image_url,
        studentCode=student.code if student else "",
        reviewed=row.reviewed,
    )


# Per-criterion comparison rows from a stored Task 11 AppealResult.
def comparison_rows(result: AppealResult) -> list[api.AppealComparisonRow]:
    return [
        api.AppealComparisonRow(
            criterionId=c.criterion_id,
            label=c.label,
            original=c.original_earned,
            reevaluated=c.reevaluated_earned,
            possible=c.possible,
            delta=c.delta,
            originalJustification=c.original_justification,
            reevaluatedJustification=c.reevaluated_justification,
        )
        for c in result.comparison
    ]


# Appeal item for the appeals screens.
def appeal_to_api(appeal: AppealRow, answer: Optional[AnswerRow]) -> api.AppealItem:
    result = AppealResult.model_validate(appeal.result) if appeal.result else None
    answer_result = AnswerResult.model_validate(answer.result) if answer is not None else None
    original = result.original if result else (answer_result.total if answer_result else 0.0)
    possible = result.possible if result else (answer_result.possible if answer_result else 0.0)
    return api.AppealItem(
        id=appeal.id,
        answerId=appeal.answer_id,
        studentId=appeal.student_id,
        question=appeal.question_id,
        reason=appeal.reason,
        original=original,
        possible=possible,
        reevaluated=result.reevaluated if result else None,
        status=appeal.status,
        justification=result.justification if result else None,
        comparison=comparison_rows(result) if result else None,
        decision=appeal.decision,
    )


# Job progress payload.
def job_to_api(job: JobRow) -> api.GradingJob:
    return api.GradingJob(
        id=job.id,
        examId=job.exam_id,
        status=job.status,
        progress=int(job.progress),
        currentStep=job.current_step,
        error=job.error,
        startedAt=iso(job.started_at),
        finishedAt=iso(job.finished_at),
    )
