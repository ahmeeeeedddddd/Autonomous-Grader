import dataclasses
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

from app.api import routes_analytics, routes_appeals, routes_exams, routes_review, routes_rubric, routes_settings
from app.api.deps import read_setting
from app.core.config import Settings, get_settings
from app.db.session import build_engine, init_db
from app.pipeline.step02_preprocessing import AnonymizerStore
from app.services import ollama_client
from app.services.context import AppContext
from app.services.jobs import JobRunner
from app.services.runtime import PipelineRuntime, build_live_runtime

log = logging.getLogger("gradeassist")


# Choose the pipeline runtime: real Ollama + handwriting models, or offline fakes when GRADEASSIST_FAKE_MODELS=1.
def _default_runtime(settings: Settings) -> PipelineRuntime:
    if settings.fake_models:
        from app.services.fakes import build_fake_runtime

        log.warning("GRADEASSIST_FAKE_MODELS=1: using the offline keyword grader and ground-truth transcripts")
        return build_fake_runtime(settings.fake_ground_truth_dirs, settings.run_sensitivity, settings.low_conf_threshold)
    return build_live_runtime(
        use_llm_injection_detector=settings.use_llm_injection_detector,
        run_sensitivity=settings.run_sensitivity,
        low_conf_threshold=settings.low_conf_threshold,
    )


# Build the FastAPI app. Tests pass their own settings/runtime; production uses the environment.
def create_app(settings: Optional[Settings] = None, runtime: Optional[PipelineRuntime] = None) -> FastAPI:
    settings = settings or get_settings()
    runtime = runtime or _default_runtime(settings)
    if runtime.name == "fake" and settings.default_model not in runtime.list_models():
        settings = dataclasses.replace(settings, default_model=runtime.list_models()[0])

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.storage_dir.mkdir(parents=True, exist_ok=True)
        settings.exams_dir.mkdir(parents=True, exist_ok=True)
        engine = build_engine(settings.database_url)
        init_db(engine)
        ctx = AppContext(settings=settings, engine=engine, runtime=runtime,
                         anonymizer=AnonymizerStore(settings.mapping_path))
        ctx.jobs = JobRunner(ctx)
        stale = ctx.jobs.recover_interrupted()
        if stale:
            log.warning("Marked %d interrupted grading job(s) as failed", stale)
        ollama_client.configure_client(ollama_client.OllamaClient(settings.ollama_base_url, settings.ollama_timeout))

        def _selected_model() -> str:
            with Session(engine) as session:
                return read_setting(session, "model", settings.default_model)

        ollama_client.set_model_resolver(_selected_model)
        app.state.ctx = ctx
        try:
            yield
        finally:
            ctx.jobs.shutdown(wait=True)
            ollama_client.set_model_resolver(None)
            engine.dispose()

    app = FastAPI(
        title="GradeAssist API",
        version="1.0.0",
        description="Backend REST API for GradeAssist, the uncertainty-aware exam grading assistant",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    # Health check endpoint to verify backend service status.
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    for module in (routes_exams, routes_rubric, routes_review, routes_appeals, routes_analytics, routes_settings):
        app.include_router(module.router)
    return app


app = create_app()
