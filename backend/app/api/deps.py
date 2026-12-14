from typing import Iterator, TypeVar

from fastapi import Depends, HTTPException, Request
from sqlmodel import Session

from app.db.models import ExamRow, SettingRow
from app.services.context import AppContext
from app.services.ollama_client import OllamaUnavailable

T = TypeVar("T")


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_session(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    with Session(ctx.engine, expire_on_commit=False) as session:
        yield session


def require_row(session: Session, model: type[T], row_id: str, detail: str) -> T:
    row = session.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=detail)
    return row


def require_exam(session: Session, exam_id: str) -> ExamRow:
    return require_row(session, ExamRow, exam_id, "Exam not found")


def read_setting(session: Session, key: str, default: str) -> str:
    row = session.get(SettingRow, key)
    return row.value if row is not None else default


def model_unavailable(exc: OllamaUnavailable) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Local model not running: {exc}")

