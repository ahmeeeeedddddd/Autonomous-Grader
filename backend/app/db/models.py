from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


# Current UTC time, used for created/updated timestamps.
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# JSON column helper so Pydantic payloads can be stored as-is.
def _json_field(default_factory=dict) -> Any:
    return Field(default_factory=default_factory, sa_column=Column(JSON))


# One exam: metadata, the raw rubric text, and the parsed questions (list[Question] as JSON).
class ExamRow(SQLModel, table=True):
    __tablename__ = "exams"
    id: str = Field(primary_key=True)
    title: str
    course: str = ""
    date: str = ""
    rubric_raw: Optional[str] = None
    questions: list = _json_field(list)
    created_at: datetime = Field(default_factory=utcnow)


# One student submission. The real name is NOT stored here; it lives only in the anonymizer mapping.
class StudentRow(SQLModel, table=True):
    __tablename__ = "students"
    id: str = Field(primary_key=True)
    exam_id: str = Field(index=True)
    seq: int
    student_ref: str
    code: str
    status: str = "queued"


# One uploaded page image with its quality check and, after preprocessing, masked image and regions.
class PageRow(SQLModel, table=True):
    __tablename__ = "pages"
    id: str = Field(primary_key=True)
    exam_id: str = Field(index=True)
    student_id: str = Field(index=True)
    page_number: int = 1
    file_name: str
    original_path: str
    masked_path: Optional[str] = None
    width: int = 0
    height: int = 0
    quality_ok: bool = True
    quality_warnings: list = _json_field(list)
    regions: list = _json_field(list)
    processed: bool = False


# One graded answer (one question for one student) with every pipeline output stored as JSON.
class AnswerRow(SQLModel, table=True):
    __tablename__ = "answers"
    id: str = Field(primary_key=True)
    exam_id: str = Field(index=True)
    student_id: str = Field(index=True)
    page_id: str
    question_id: str
    kind: str
    result: dict = _json_field(dict)
    model_result: dict = _json_field(dict)
    words: list = _json_field(list)
    mcq_mark: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    option_analyses: list = _json_field(list)
    region_bbox: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    evidence: list = _json_field(list)
    uncertainty: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    injection: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    flagged: bool = False
    priority: int = 0
    reviewed: bool = False
    error: Optional[str] = None
    updated_at: datetime = Field(default_factory=utcnow)


# One professor correction of one criterion (feeds Task 10). Source is "review" or "appeal".
class OverrideRow(SQLModel, table=True):
    __tablename__ = "overrides"
    id: Optional[int] = Field(default=None, primary_key=True)
    answer_id: str = Field(index=True)
    exam_id: str = Field(index=True)
    question_id: str
    criterion_id: str
    model_earned: float
    professor_earned: float
    possible: float
    transcript: str = ""
    comment: str = ""
    source: str = "review"
    created_at: datetime = Field(default_factory=utcnow)


# One student appeal against an answer's grade, with the Task 11 re-evaluation result.
class AppealRow(SQLModel, table=True):
    __tablename__ = "appeals"
    id: str = Field(primary_key=True)
    answer_id: str = Field(index=True)
    exam_id: str = Field(index=True)
    student_id: str
    question_id: str
    reason: str
    status: str = "open"
    result: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    decision: Optional[str] = None
    decision_comment: str = ""
    created_at: datetime = Field(default_factory=utcnow)


# One background grading job with progress reporting.
class JobRow(SQLModel, table=True):
    __tablename__ = "jobs"
    id: str = Field(primary_key=True)
    exam_id: str = Field(index=True)
    status: str = "queued"
    progress: int = 0
    current_step: str = "Waiting to start"
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


# Simple key/value store for app settings (selected model, anonymous default).
class SettingRow(SQLModel, table=True):
    __tablename__ = "settings"
    key: str = Field(primary_key=True)
    value: str
