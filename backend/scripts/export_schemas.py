import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import (
    AnswerResult,
    AppealResult,
    BBox,
    Criterion,
    CriterionComparison,
    CriterionScore,
    EvidenceBox,
    GroundTruthQuestion,
    GroundTruthSheet,
    McqKey,
    McqMark,
    Page,
    Question,
    Region,
    Word,
    WordAlternative,
)

MODELS = [
    BBox,
    Page,
    Region,
    WordAlternative,
    Word,
    McqMark,
    Criterion,
    McqKey,
    Question,
    CriterionScore,
    AnswerResult,
    EvidenceBox,
    CriterionComparison,
    AppealResult,
    GroundTruthQuestion,
    GroundTruthSheet,
]


# Export every shared Pydantic model to a standalone JSON Schema file.
def export_all_schemas(output_dir: Path | None = None) -> list[Path]:
    target = output_dir or (ROOT / "schemas")
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for model in MODELS:
        path = target / f"{model.__name__}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    paths = export_all_schemas()
    print(f"Exported {len(paths)} schemas to {paths[0].parent}")
