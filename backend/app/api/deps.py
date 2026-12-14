from typing import Iterator

from fastapi import Depends, HTTPException, Request
from sqlmodel import Session

from app.db.models import ExamRow, SettingRow
from app.services.context import AppContext
from app.services.ollama_client import OllamaUnavailable


# The shared AppContext stored on the FastAPI app at startup.
def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


# One database session per request.
def get_session(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    with Session(ctx.engine, expire_on_commit=False) as session:
        yield session


# Load an exam or fail with 404.
def require_exam(session: Session, exam_id: str) -> ExamRow:
    exam = session.get(ExamRow, exam_id)
    if exam is None:
        raise HTTPException(status_code=404, detail="Exam not found")
    return exam


# Read a stored setting value.
def read_setting(session: Session, key: str, default: str) -> str:
    row = session.get(SettingRow, key)
    return row.value if row is not None else default


# Turn a local-model outage into the standard 503 response.
def model_unavailable(exc: OllamaUnavailable) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Local model not running: {exc}")
