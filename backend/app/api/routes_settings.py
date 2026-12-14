from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.api import schemas as api
from app.api.deps import get_ctx, get_session, read_setting
from app.db.models import SettingRow
from app.services.context import AppContext

router = APIRouter(prefix="/api/v1", tags=["settings"])


def current_settings(session: Session, ctx: AppContext) -> api.AppSettings:
    return api.AppSettings(
        model=read_setting(session, "model", ctx.settings.default_model),
        anonymous=read_setting(session, "anonymous", "true") == "true",
    )


@router.get("/settings/models", response_model=list[str])
def list_models(ctx: AppContext = Depends(get_ctx)) -> list[str]:
    return ctx.runtime.list_models()


@router.get("/settings", response_model=api.AppSettings)
def get_settings_route(ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)) -> api.AppSettings:
    return current_settings(session, ctx)


@router.put("/settings", response_model=api.AppSettings)
def update_settings(payload: api.AppSettingsUpdate, ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)) -> api.AppSettings:
    if payload.model is not None:
        models = ctx.runtime.list_models()
        if not models:
            raise HTTPException(status_code=503, detail="Local model not running: cannot check installed models")
        if payload.model not in models:
            raise HTTPException(status_code=422, detail=f"Model '{payload.model}' is not installed in Ollama")
        session.merge(SettingRow(key="model", value=payload.model))
    if payload.anonymous is not None:
        session.merge(SettingRow(key="anonymous", value="true" if payload.anonymous else "false"))
    session.commit()
    return current_settings(session, ctx)


@router.get("/settings/ollama/status", response_model=api.OllamaStatus)
def ollama_status(ctx: AppContext = Depends(get_ctx), session: Session = Depends(get_session)) -> api.OllamaStatus:
    return api.OllamaStatus.model_validate(ctx.runtime.status(current_settings(session, ctx).model))

