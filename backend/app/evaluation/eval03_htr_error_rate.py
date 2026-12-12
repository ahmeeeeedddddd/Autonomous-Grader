import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import cer, corpus_htr_metrics, wer
from app.pipeline.step01_schemas import GroundTruthSheet, Region
from app.pipeline.step03_handwriting import WordDetector, WordRecognizer, transcribe_region


# Load all ground-truth sheet JSON files from the dataset directory.
def load_ground_truth_sheets(ground_truth_dir: Path) -> list[GroundTruthSheet]:
    sheets: list[GroundTruthSheet] = []
    for path in sorted(ground_truth_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        sheets.append(GroundTruthSheet.model_validate(data))
    return sheets


# Evaluate HTR CER and WER across all written questions with available raw images.
def evaluate_htr_dataset(
    ground_truth_dir: Path,
    repo_root: Path,
    output_path: Path | None = None,
    detector: WordDetector | None = None,
    recognizer: WordRecognizer | None = None,
) -> dict[str, Any]:
    sheets = load_ground_truth_sheets(ground_truth_dir)
    references: list[str] = []
    hypotheses: list[str] = []
    per_sample: list[dict[str, Any]] = []
    skipped = 0
    for sheet in sheets:
        image_path = Path(sheet.image_path)
        if not image_path.is_absolute():
            image_path = repo_root / image_path
        if not image_path.exists():
            skipped += 1
            continue
        for q in sheet.questions:
            if q.kind != "written" or not q.reference_transcript:
                continue
            region = Region(
                region_id=f"{sheet.sheet_id}_{q.question_id}",
                page_id=sheet.sheet_id,
                question_id=q.question_id,
                kind="written",
                bbox=q.region_bbox,
            )
            words, hypothesis = transcribe_region(
                image_path,
                region,
                detector=detector,
                recognizer=recognizer,
            )
            references.append(q.reference_transcript)
            hypotheses.append(hypothesis)
            per_sample.append(
                {
                    "sheet_id": sheet.sheet_id,
                    "question_id": q.question_id,
                    "reference": q.reference_transcript,
                    "hypothesis": hypothesis,
                    "word_count": len(words),
                    "cer": round(cer(q.reference_transcript, hypothesis), 4),
                    "wer": round(wer(q.reference_transcript, hypothesis), 4),
                }
            )
    summary = corpus_htr_metrics(references, hypotheses)
    report = {
        "summary": summary,
        "skipped_missing_images": skipped,
        "samples": per_sample,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# Print a compact summary table of HTR error rates.
def print_summary(report: dict[str, Any]) -> None:
    s = report["summary"]
    print(f"HTR Evaluation — samples: {s['samples']}, CER: {s['cer']:.4f}, WER: {s['wer']:.4f}")
    if report["skipped_missing_images"]:
        print(f"Skipped sheets with missing raw images: {report['skipped_missing_images']}")
    for row in report["samples"]:
        print(f"  {row['sheet_id']} {row['question_id']}: CER={row['cer']:.4f} WER={row['wer']:.4f}")


if __name__ == "__main__":
    repo = ROOT.parent
    result = evaluate_htr_dataset(
        ground_truth_dir=repo / "data" / "ground_truth",
        repo_root=repo,
        output_path=repo / "results" / "htr_error_rate.json",
    )
    print_summary(result)
