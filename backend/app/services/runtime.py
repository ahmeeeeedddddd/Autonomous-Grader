import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from PIL import Image

from app.pipeline.step01_schemas import Page, Region, Word
from app.services.ollama_client import OllamaUnavailable, get_client, resolve_model

LlmJsonFn = Callable[..., dict[str, Any]]


# Reads one written-answer region and returns its words and plain transcript.
class TranscribeFn(Protocol):
    def __call__(self, page: Page, region: Region, image: Image.Image, source_name: str) -> tuple[list[Word], str]: ...


# Loads the Task 3 handwriting models once and reuses them for every region (4 GB VRAM: never load twice).
class HandwritingModels:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._detector = None
        self._recognizer = None

    # Lazily build the docTR/OpenCV detector and TrOCR recognizer.
    def _load(self):
        with self._lock:
            if self._detector is None or self._recognizer is None:
                from app.pipeline.step03_handwriting import TrOcrWordRecognizer, build_default_detector

                self._detector = build_default_detector()
                self._recognizer = TrOcrWordRecognizer()
            return self._detector, self._recognizer

    # Transcribe one region with the real Task 3 module.
    def transcribe(self, page: Page, region: Region, image: Image.Image, source_name: str) -> tuple[list[Word], str]:
        from app.pipeline.step03_handwriting import transcribe_region

        try:
            detector, recognizer = self._load()
        except ImportError as exc:
            raise RuntimeError(
                "Handwriting model is not installed (install torch, transformers and python-doctr from requirements.txt)"
            ) from exc
        return transcribe_region(image, region, detector=detector, recognizer=recognizer)


# Everything the grading pipeline needs from the outside world, swappable for tests and offline demos.
@dataclass
class PipelineRuntime:
    llm_fn: LlmJsonFn
    transcribe: TranscribeFn
    llm_available: Callable[[], bool]
    list_models: Callable[[], list[str]]
    status: Callable[[str], dict[str, Any]]
    use_llm_injection_detector: bool = False
    run_sensitivity: bool = True
    low_conf_threshold: float = 0.65
    name: str = "live"
    extra: dict[str, Any] = field(default_factory=dict)

    # The model to pass to pipeline modules: always resolved at call time.
    def model(self) -> str:
        return resolve_model()


# True when Ollama answers and the selected model is installed.
def _ollama_ready() -> bool:
    status = get_client().status(resolve_model())
    return bool(status["connected"] and status["modelAvailable"])


# Installed model names, or an empty list when Ollama is down.
def _ollama_models() -> list[str]:
    try:
        return get_client().list_models()
    except (OllamaUnavailable, RuntimeError):
        return []


# Build the real runtime: shared Ollama client + Task 3 handwriting models.
def build_live_runtime(
    use_llm_injection_detector: bool = False,
    run_sensitivity: bool = True,
    low_conf_threshold: float = 0.65,
) -> PipelineRuntime:
    from app.pipeline.llm import chat_json

    models = HandwritingModels()
    return PipelineRuntime(
        llm_fn=chat_json,
        transcribe=models.transcribe,
        llm_available=_ollama_ready,
        list_models=_ollama_models,
        status=lambda model: get_client().status(model),
        use_llm_injection_detector=use_llm_injection_detector,
        run_sensitivity=run_sensitivity,
        low_conf_threshold=low_conf_threshold,
        name="live",
    )
