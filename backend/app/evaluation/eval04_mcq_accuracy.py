import json
import sys
import tempfile
from pathlib import Path
from typing import Any
import cv2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import mcq_accuracy
from app.pipeline.step01_schemas import GroundTruthSheet
from app.pipeline.step02_preprocessing import AnonymizerStore, preprocess_exam_page
from app.pipeline.step04_mcq_marks import detect_page_mcq_marks
from scripts.generate_synthetic_sheets import (
    apply_rotation,
    apply_shadow_and_noise,
    render_clean_sheet,
)

# Balanced supplementary suite covering all options (A-D) and hard cases under realistic noise.
BALANCED_SUITE: list[dict[str, Any]] = [
    {"id": "bal_01", "shadow": False, "angle": 0.0, "q1": ("A", "ok", [("A", "filled")]), "q2": ("D", "ok", [("D", "circled")])},
    {"id": "bal_02", "shadow": True, "angle": 4.0, "q1": ("B", "ok", [("B", "ticked")]), "q2": ("C", "ok", [("C", "ticked")])},
    {"id": "bal_03", "shadow": False, "angle": -5.0, "q1": ("C", "crossed", [("A", "crossed"), ("C", "filled")]), "q2": ("D", "crossed", [("B", "crossed"), ("D", "circled")])},
    {"id": "bal_04", "shadow": True, "angle": 3.0, "q1": ("A", "crossed", [("D", "crossed"), ("A", "ticked")]), "q2": ("B", "crossed", [("C", "crossed"), ("B", "filled")])},
    {"id": "bal_05", "shadow": False, "angle": 0.0, "q1": (None, "multiple", [("A", "filled"), ("C", "filled")]), "q2": (None, "multiple", [("B", "circled"), ("D", "filled")])},
    {"id": "bal_06", "shadow": True, "angle": -4.0, "q1": (None, "multiple", [("C", "ticked"), ("D", "ticked")]), "q2": ("A", "faint", [("A", "faint")])},
    {"id": "bal_07", "shadow": False, "angle": 2.0, "q1": ("C", "faint", [("C", "faint")]), "q2": ("D", "faint", [("D", "faint")])},
    {"id": "bal_08", "shadow": True, "angle": 0.0, "q1": ("B", "faint", [("B", "faint")]), "q2": (None, "blank", [])},
    {"id": "bal_09", "shadow": False, "angle": 6.0, "q1": (None, "blank", []), "q2": (None, "blank", [])},
    {"id": "bal_10", "shadow": True, "angle": -3.0, "q1": ("D", "ok", [("D", "filled")]), "q2": ("A", "ok", [("A", "circled")])},
]


# Evaluate Task 2 -> Task 4 MCQ detection across synthetic manifest and balanced hard-case suite.
def evaluate_mcq_dataset(
    synthetic_dir: Path,
    repo_root: Path,
    output_path: Path | None = None,
) -> dict[str, Any]:
    manifest_path = synthetic_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Synthetic manifest not found: {manifest_path}")
    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))

    manifest_gt: list[dict[str, Any]] = []
    manifest_pred: list[dict[str, Any]] = []
    combined_gt: list[dict[str, Any]] = []
    combined_pred: list[dict[str, Any]] = []
    per_question: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store = AnonymizerStore(tmp_path / "mappings.json")

        for entry in manifest:
            gt = GroundTruthSheet.model_validate(
                json.loads((repo_root / entry["ground_truth_path"]).read_text(encoding="utf-8"))
            )
            prep = preprocess_exam_page(
                image_path=repo_root / entry["image_path"],
                exam_id=gt.exam_id,
                page_id=f"{entry['sheet_id']}_p1",
                student_id=entry["student_id"],
                student_name=entry["student_name"],
                output_dir=tmp_path / "processed",
                mapping_store=store,
            )
            marks = detect_page_mcq_marks(prep.page, prep.regions)
            by_q = {m.question_id: m for m in marks}
            for q in gt.questions:
                if q.kind != "mcq":
                    continue
                pred_mark = by_q[q.question_id]
                gt_row = {"selected": q.selected_option, "mcq_case": q.mcq_case}
                pred_row = {"selected": pred_mark.selected, "status": pred_mark.status}
                manifest_gt.append(gt_row)
                manifest_pred.append(pred_row)
                combined_gt.append(gt_row)
                combined_pred.append(pred_row)
                per_question.append(
                    {
                        "source": "manifest",
                        "sheet_id": entry["sheet_id"],
                        "scenario": entry["scenario"],
                        "question_id": q.question_id,
                        "expected": q.selected_option,
                        "expected_case": q.mcq_case,
                        "predicted": pred_mark.selected,
                        "predicted_status": pred_mark.status,
                        "confidence": pred_mark.confidence,
                        "correct": q.selected_option == pred_mark.selected,
                    }
                )

        # Evaluate supplementary balanced suite.
        for idx, item in enumerate(BALANCED_SUITE):
            img, _ = render_clean_sheet(
                student_name=f"Student {idx + 1}",
                student_id=f"bal_{idx + 1:03d}",
                q1_spec={"marks": item["q1"][2]},
                q2_spec={"marks": item["q2"][2]},
                written_answers={"Q3": "Osmosis", "Q4": "Cell wall", "Q5": "Ribosome"},
                include_fiducials=True,
            )
            if item["angle"] != 0.0:
                img = apply_rotation(img, angle_deg=item["angle"])
            if item["shadow"]:
                img = apply_shadow_and_noise(img, seed=500 + idx)
            raw_path = tmp_path / f"{item['id']}.png"
            cv2.imwrite(str(raw_path), img)
            prep = preprocess_exam_page(
                image_path=raw_path,
                exam_id="bio-101-mid",
                page_id=item["id"],
                student_id=f"bal_{idx + 1:03d}",
                output_dir=tmp_path / "processed_bal",
                mapping_store=store,
            )
            marks = detect_page_mcq_marks(prep.page, prep.regions)
            by_q = {m.question_id: m for m in marks}
            for qid, (exp_opt, exp_case, _) in (("Q1", item["q1"]), ("Q2", item["q2"])):
                pred_mark = by_q[qid]
                gt_row = {"selected": exp_opt, "mcq_case": exp_case}
                pred_row = {"selected": pred_mark.selected, "status": pred_mark.status}
                combined_gt.append(gt_row)
                combined_pred.append(pred_row)
                per_question.append(
                    {
                        "source": "balanced",
                        "sheet_id": item["id"],
                        "scenario": f"shadow={item['shadow']},angle={item['angle']}",
                        "question_id": qid,
                        "expected": exp_opt,
                        "expected_case": exp_case,
                        "predicted": pred_mark.selected,
                        "predicted_status": pred_mark.status,
                        "confidence": pred_mark.confidence,
                        "correct": exp_opt == pred_mark.selected,
                    }
                )

    manifest_metrics = mcq_accuracy(manifest_gt, manifest_pred)
    combined_metrics = mcq_accuracy(combined_gt, combined_pred)
    status_matches = sum(1 for row in per_question if row["expected_case"] == row["predicted_status"])
    hard_rows = [row for row in per_question if row["expected_case"] != "ok"]
    hard_acc = sum(1 for row in hard_rows if row["correct"]) / len(hard_rows) if hard_rows else 1.0

    report = {
        "manifest_metrics": manifest_metrics,
        "combined_metrics": combined_metrics,
        "hard_case_accuracy": round(hard_acc, 4),
        "status_match_rate": round(status_matches / len(per_question), 4) if per_question else 0.0,
        "targets": {"overall_min": 0.95, "hard_case_min": 0.85},
        "questions": per_question,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# Print a compact summary of Task 4 MCQ detection accuracy.
def print_summary(report: dict[str, Any]) -> None:
    m = report["manifest_metrics"]
    c = report["combined_metrics"]
    print(f"Task 4 MCQ Accuracy (Manifest {m['total']} Qs): {m['accuracy']:.4f} | by_case: {m['by_case']}")
    print(
        f"Task 4 MCQ Accuracy (Combined {c['total']} Qs): {c['accuracy']:.4f} "
        f"(hard-case={report['hard_case_accuracy']:.4f}, status_match={report['status_match_rate']:.4f})"
    )
    print(f"  by_case: {c['by_case']}")
    misses = [row for row in report["questions"] if not row["correct"] or row["expected_case"] != row["predicted_status"]]
    if misses:
        print("  Mismatches:")
        for row in misses:
            print(
                f"    {row['sheet_id']} {row['question_id']}: exp={row['expected']}({row['expected_case']}) "
                f"got={row['predicted']}({row['predicted_status']}) conf={row['confidence']}"
            )


if __name__ == "__main__":
    repo = ROOT.parent
    res = evaluate_mcq_dataset(
        synthetic_dir=repo / "data" / "synthetic",
        repo_root=repo,
        output_path=repo / "results" / "task04_mcq_accuracy.json",
    )
    print_summary(res)
