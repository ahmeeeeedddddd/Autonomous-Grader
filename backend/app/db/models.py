from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json_field(default: Any = dict) -> Any:
    return Field(default=None, sa_column=Column(JSON)) if default is None else Field(default_factory=default, sa_column=Column(JSON))


class ExamRow(SQLModel, table=True):
    __tablename__ = "exams"
    id: str = Field(primary_key=True)
    title: str
    course: str = ""
    date: str = ""
    rubric_raw: Optional[str] = None
    questions: list = _json_field(list)
    created_at: datetime = Field(default_factory=utcnow)


# Real student names live only in the anonymizer mapping file, never in SQLite.
class StudentRow(SQLModel, table=True):
    __tablename__ = "students"
    id: str = Field(primary_key=True)
    exam_id: str = Field(index=True)
    seq: int
    student_ref: str
    code: str
    status: str = "queued"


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
    mcq_mark: Optional[dict] = _json_field(None)
    option_analyses: list = _json_field(list)
    region_bbox: Optional[dict] = _json_field(None)
    evidence: list = _json_field(list)
    uncertainty: Optional[dict] = _json_field(None)
    injection: Optional[dict] = _json_field(None)
    flagged: bool = False
    priority: int = 0
    reviewed: bool = False
    error: Optional[str] = None
    updated_at: datetime = Field(default_factory=utcnow)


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


class AppealRow(SQLModel, table=True):
    __tablename__ = "appeals"
    id: str = Field(primary_key=True)
    answer_id: str = Field(index=True)
    exam_id: str = Field(index=True)
    student_id: str
    question_id: str
    reason: str
    status: str = "open"
    result: Optional[dict] = _json_field(None)
    decision: Optional[str] = None
    decision_comment: str = ""
    created_at: datetime = Field(default_factory=utcnow)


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


class SettingRow(SQLModel, table=True):
    __tablename__ = "settings"
    key: str = Field(primary_key=True)
    value: str

