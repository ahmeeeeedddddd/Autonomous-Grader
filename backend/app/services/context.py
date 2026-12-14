import threading
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.pipeline.step02_preprocessing import AnonymizerStore
from app.services.runtime import PipelineRuntime


# Shared objects for one running app: settings, database engine, pipeline runtime, anonymizer, job runner.
@dataclass
class AppContext:
    settings: Settings
    engine: Engine
    runtime: PipelineRuntime
    anonymizer: AnonymizerStore
    anonymizer_lock: threading.Lock = field(default_factory=threading.Lock)
    jobs: Any = None

    # Find or create the anonymous student_ref, and store the real name only in the mapping file.
    def student_ref(self, exam_id: str, student_id: str, name: str | None = None) -> str:
        with self.anonymizer_lock:
            return self.anonymizer.get_or_create_ref(exam_id=exam_id, student_id=student_id, student_name=name)

    # Look up a student's real name (None when unknown).
    def student_name(self, student_ref: str) -> str | None:
        with self.anonymizer_lock:
            mapping = self.anonymizer.relink(student_ref)
        return mapping.student_name if mapping else None
