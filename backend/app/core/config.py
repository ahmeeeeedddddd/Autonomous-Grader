import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


# Parse a comma-separated environment variable into a clean list of strings.
def _env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# Read a boolean environment flag ("1", "true", "yes" count as on).
def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# Runtime settings for the GradeAssist backend, read from environment variables.
@dataclass(frozen=True)
class Settings:
    storage_dir: Path
    database_url: str
    ollama_base_url: str
    default_model: str
    ollama_timeout: float
    cors_origins: list[str] = field(default_factory=list)
    fake_models: bool = False
    fake_ground_truth_dirs: list[Path] = field(default_factory=list)
    low_conf_threshold: float = 0.65
    use_llm_injection_detector: bool = False
    run_sensitivity: bool = True

    @property
    def mapping_path(self) -> Path:
        return self.storage_dir / "anonymizer_mapping.json"

    @property
    def exams_dir(self) -> Path:
        return self.storage_dir / "exams"


# Build settings from the environment; storage defaults to backend/storage (gitignored).
def load_settings() -> Settings:
    storage_dir = Path(os.getenv("GRADEASSIST_STORAGE_DIR", str(BACKEND_ROOT / "storage"))).resolve()
    database_url = os.getenv("GRADEASSIST_DATABASE_URL", f"sqlite:///{(storage_dir / 'gradeassist.db').as_posix()}")
    default_gt = [REPO_ROOT / "data" / "demo" / "ground_truth", REPO_ROOT / "data" / "synthetic" / "ground_truth"]
    gt_dirs = [Path(p) for p in _env_list("GRADEASSIST_FAKE_GT_DIRS", "")] or default_gt
    return Settings(
        storage_dir=storage_dir,
        database_url=database_url,
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
        default_model=os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
        ollama_timeout=float(os.getenv("OLLAMA_TIMEOUT", "180")),
        cors_origins=_env_list(
            "GRADEASSIST_CORS_ORIGINS",
            "http://localhost:5173,http://localhost:3000,http://localhost:8080,http://127.0.0.1:5173,http://127.0.0.1:8080",
        ),
        fake_models=_env_flag("GRADEASSIST_FAKE_MODELS"),
        fake_ground_truth_dirs=gt_dirs,
        low_conf_threshold=float(os.getenv("GRADEASSIST_LOW_CONF_THRESHOLD", "0.65")),
        use_llm_injection_detector=_env_flag("GRADEASSIST_LLM_INJECTION_DETECTOR"),
        run_sensitivity=_env_flag("GRADEASSIST_RUN_SENSITIVITY", True),
    )


# Cached settings for the running process.
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
