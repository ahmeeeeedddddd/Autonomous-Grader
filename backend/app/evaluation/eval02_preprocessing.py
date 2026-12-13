import json
import sys
import tempfile
from pathlib import Path
from typing import Any
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import GroundTruthSheet
from app.pipeline.step02_preprocessing import (
    AnonymizerStore,
    bbox_iou,
    estimate_skew_angle,
    preprocess_exam_page,
)


# Compute binary precision and recall for quality warning predictions.
def _precision_recall(y_true: list[bool], y_pred: list[bool]) -> dict[str, float]:
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if (not t) and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and (not p))
    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4), "recall": round(recall, 4)}


# Evaluate Task 2 preprocessing, layout segmentation, quality flags, and anonymization.
def evaluate_preprocessing_dataset(
    synthetic_dir: Path,
    repo_root: Path,
    output_path: Path | None = None,
) -> dict[str, Any]:
    manifest_path = synthetic_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Synthetic manifest not found: {manifest_path}")
    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))

    per_sheet: list[dict[str, Any]] = []
    blur_true: list[bool] = []
    blur_pred: list[bool] = []
    skew_true: list[bool] = []
    skew_pred: list[bool] = []
    template_total = 0
    template_fiducials_ok = 0
    angle_errors: list[float] = []
    ious: list[float] = []
    anon_pass = 0

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store = AnonymizerStore(tmp_path / "student_mappings.json")

        for entry in manifest:
            img_path = repo_root / entry["image_path"]
            gt_path = repo_root / entry["ground_truth_path"]
            gt = GroundTruthSheet.model_validate(json.loads(gt_path.read_text(encoding="utf-8")))

            out = preprocess_exam_page(
                image_path=img_path,
                exam_id=gt.exam_id,
                page_id=f"{entry['sheet_id']}_p1",
                student_id=entry["student_id"],
                student_name=entry["student_name"],
                output_dir=tmp_path / "processed",
                mapping_store=store,
            )

            if entry["has_fiducials"]:
                template_total += 1
                if out.used_fiducials:
                    template_fiducials_ok += 1

            # Check blur & skew warnings against manifest expectations.
            has_blur_warn = any("blurry" in w.lower() for w in out.quality.warnings)
            has_skew_warn = any("skew" in w.lower() for w in out.quality.warnings)
            blur_true.append(bool(entry["expected_blur_warning"]))
            blur_pred.append(has_blur_warn)
            skew_true.append(bool(entry["expected_skew_warning"]))
            skew_pred.append(has_skew_warn)

            angle_err = abs(abs(out.quality.skew_angle_deg) - abs(float(entry["applied_angle_deg"])))
            angle_errors.append(angle_err)

            # Check region IoU against GroundTruthSheet questions.
            pred_by_q = {r.question_id: r.bbox for r in out.regions}
            sheet_ious = []
            for q in gt.questions:
                if q.question_id in pred_by_q:
                    iou = bbox_iou(pred_by_q[q.question_id], q.region_bbox)
                    sheet_ious.append(iou)
                    ious.append(iou)

            # Verify name region masking and round-trip re-link recovery.
            masked_img = cv2.imread(out.page.image_path, cv2.IMREAD_COLOR)
            name_regions = [r for r in out.regions if r.kind == "name"]
            masked_ok = False
            if masked_img is not None and name_regions:
                nb = name_regions[0].bbox
                patch = masked_img[
                    int(nb.y) + 2 : int(nb.y + nb.h) - 2,
                    int(nb.x) + 2 : int(nb.x + nb.w) - 2,
                ]
                masked_ok = patch.size > 0 and float(np.std(patch)) == 0.0
            relinked = store.relink(out.page.student_ref)
            relink_ok = (
                relinked is not None
                and relinked.student_id == entry["student_id"]
                and relinked.student_name == entry["student_name"]
                and entry["student_name"].lower() not in Path(out.page.image_path).name.lower()
                and entry["student_id"] not in Path(out.page.image_path).name
            )
            if masked_ok and relink_ok:
                anon_pass += 1

            post_skew = estimate_skew_angle(masked_img) if masked_img is not None else 0.0
            per_sheet.append(
                {
                    "sheet_id": entry["sheet_id"],
                    "scenario": entry["scenario"],
                    "used_fiducials": out.used_fiducials,
                    "layout_method": out.layout_method,
                    "blur_score": out.quality.blur_score,
                    "est_skew_deg": out.quality.skew_angle_deg,
                    "applied_angle_deg": entry["applied_angle_deg"],
                    "angle_error_deg": round(angle_err, 3),
                    "post_deskew_deg": post_skew,
                    "warnings": out.quality.warnings,
                    "mean_region_iou": round(sum(sheet_ious) / len(sheet_ious), 4) if sheet_ious else 0.0,
                    "anonymization_ok": bool(masked_ok and relink_ok),
                }
            )

    report = {
        "summary": {
            "total_sheets": len(manifest),
            "fiducial_detection_rate": round(template_fiducials_ok / template_total, 4) if template_total else 0.0,
            "mean_angle_error_deg": round(sum(angle_errors) / len(angle_errors), 3) if angle_errors else 0.0,
            "blur_warning_metrics": _precision_recall(blur_true, blur_pred),
            "skew_warning_metrics": _precision_recall(skew_true, skew_pred),
            "mean_region_iou": round(sum(ious) / len(ious), 4) if ious else 0.0,
            "anonymization_pass_rate": round(anon_pass / len(manifest), 4) if manifest else 0.0,
        },
        "sheets": per_sheet,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# Print a concise summary of Task 2 preprocessing metrics.
def print_summary(report: dict[str, Any]) -> None:
    s = report["summary"]
    print(f"Task 2 Preprocessing Eval — sheets: {s['total_sheets']}")
    print(f"  Fiducial detection rate : {s['fiducial_detection_rate']:.4f}")
    print(f"  Mean angle error (deg)  : {s['mean_angle_error_deg']:.3f}")
    print(f"  Blur warning P / R      : {s['blur_warning_metrics']['precision']:.4f} / {s['blur_warning_metrics']['recall']:.4f}")
    print(f"  Skew warning P / R      : {s['skew_warning_metrics']['precision']:.4f} / {s['skew_warning_metrics']['recall']:.4f}")
    print(f"  Mean region IoU         : {s['mean_region_iou']:.4f}")
    print(f"  Anonymization pass rate : {s['anonymization_pass_rate']:.4f}")
    for row in report["sheets"]:
        print(
            f"  {row['sheet_id']} ({row['scenario']}): method={row['layout_method']} "
            f"iou={row['mean_region_iou']:.3f} blur={row['blur_score']:.1f} "
            f"skew={row['est_skew_deg']:+.2f}->{row['post_deskew_deg']:+.2f} anon={row['anonymization_ok']}"
        )


if __name__ == "__main__":
    repo = ROOT.parent
    result = evaluate_preprocessing_dataset(
        synthetic_dir=repo / "data" / "synthetic",
        repo_root=repo,
        output_path=repo / "results" / "task02_preprocessing_eval.json",
    )
    print_summary(result)
