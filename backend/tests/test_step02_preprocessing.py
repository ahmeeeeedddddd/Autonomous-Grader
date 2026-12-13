import sys
from pathlib import Path
import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import Page, Region
from app.pipeline.step02_preprocessing import (
    A4_150DPI,
    AnonymizerStore,
    FIDUCIAL_NORM_CENTERS,
    assess_image_quality,
    bbox_iou,
    binarize_image,
    denoise_and_normalize,
    deskew_image,
    detect_fiducials,
    preprocess_exam_page,
    segment_page,
)
from app.pipeline.step03_handwriting import crop_bbox
from scripts.generate_synthetic_sheets import (
    apply_blur,
    apply_perspective_tilt,
    apply_rotation,
    apply_shadow_and_noise,
    render_clean_sheet,
)

SAMPLE_WRITTEN = {
    "Q3": "Water moves out of the cell by osmosis because the solution outside has more solute.",
    "Q4": "Provides structural support and prevents cell lysis.",
    "Q5": "Ribosomes read mRNA and link amino acids via tRNA.",
}


def _make_clean_sheet(include_fiducials: bool = True):
    return render_clean_sheet(
        student_name="Maya Thompson",
        student_id="2026014",
        q1_spec={"marks": [("B", "filled")]},
        q2_spec={"marks": [("B", "circled")]},
        written_answers=SAMPLE_WRITTEN,
        include_fiducials=include_fiducials,
    )


def test_clean_template_page_fiducials_and_regions(tmp_path: Path):
    img, gt_boxes = _make_clean_sheet(include_fiducials=True)
    raw_path = tmp_path / "clean_raw.png"
    cv2.imwrite(str(raw_path), img)

    store = AnonymizerStore(tmp_path / "mappings.json")
    out = preprocess_exam_page(
        image_path=raw_path,
        exam_id="bio-101-mid",
        page_id="p1",
        student_id="2026014",
        student_name="Maya Thompson",
        output_dir=tmp_path / "processed",
        mapping_store=store,
    )

    assert isinstance(out.page, Page)
    assert out.quality.quality_ok is True
    assert out.quality.fiducials_found == 4
    assert out.used_fiducials is True
    assert out.layout_method == "template"
    assert len(out.regions) == 6
    assert [r.kind for r in out.regions] == ["name", "mcq", "mcq", "written", "written", "written"]

    for region in out.regions:
        assert isinstance(region, Region)
        if region.question_id in gt_boxes:
            assert bbox_iou(region.bbox, gt_boxes[region.question_id]) >= 0.98


def test_perspective_and_skew_correction():
    img, _ = _make_clean_sheet(include_fiducials=True)
    warped_input = apply_rotation(apply_perspective_tilt(img, strength=0.05), angle_deg=8.0)

    deskewed, used_fiducials, angle = deskew_image(warped_input, target_size=A4_150DPI)
    assert used_fiducials is True
    assert abs(abs(angle) - 8.0) < 2.5
    assert (deskewed.shape[1], deskewed.shape[0]) == A4_150DPI

    re_fiducials = detect_fiducials(deskewed)
    assert re_fiducials is not None
    expected = np.array([[cx * A4_150DPI[0], cy * A4_150DPI[1]] for cx, cy in FIDUCIAL_NORM_CENTERS])
    max_corner_err = float(np.max(np.linalg.norm(re_fiducials - expected, axis=1)))
    assert max_corner_err <= 6.0


def test_blur_and_excessive_skew_warnings():
    img, _ = _make_clean_sheet(include_fiducials=True)
    clean_q = assess_image_quality(img)
    assert clean_q.quality_ok is True
    assert clean_q.warnings == []

    blurry = apply_blur(img, sigma=4.5)
    blur_q = assess_image_quality(blurry)
    assert blur_q.quality_ok is False
    assert any("blurry" in w.lower() for w in blur_q.warnings)

    skewed = apply_rotation(img, angle_deg=22.0)
    skew_q = assess_image_quality(skewed)
    assert skew_q.quality_ok is False
    assert any("skew" in w.lower() for w in skew_q.warnings)


def test_shadow_denoising_and_binarization():
    img, _ = _make_clean_sheet(include_fiducials=True)
    shadowed = apply_shadow_and_noise(img, seed=7)
    cleaned = denoise_and_normalize(shadowed)
    assert cleaned.shape == shadowed.shape

    # Background brightness on right side should be recovered near white (>230).
    right_margin = cv2.cvtColor(cleaned[:, -30:], cv2.COLOR_BGR2GRAY)
    assert float(np.median(right_margin)) >= 230.0

    binary = binarize_image(cleaned)
    unique_vals = set(np.unique(binary).tolist())
    assert unique_vals.issubset({0, 255})


def test_fallback_non_template_deskew_and_contour_segmentation():
    img, _ = _make_clean_sheet(include_fiducials=False)
    rotated = apply_rotation(img, angle_deg=5.0)

    deskewed, used_fiducials, angle = deskew_image(rotated, target_size=A4_150DPI)
    assert used_fiducials is False
    assert abs(abs(angle) - 5.0) < 2.0

    cleaned = denoise_and_normalize(deskewed)
    regions, method = segment_page(cleaned, page_id="p_nf", used_fiducials=False, layout_mode="auto")
    assert method == "contour"
    kinds = [r.kind for r in regions]
    assert "name" in kinds
    assert kinds.count("mcq") == 2
    assert kinds.count("written") == 3


def test_anonymization_masks_name_and_relinks_students(tmp_path: Path):
    img, _ = _make_clean_sheet(include_fiducials=True)
    p1_raw = tmp_path / "maya_p1.png"
    p2_raw = tmp_path / "maya_p2.png"
    other_raw = tmp_path / "daniel_p1.png"
    cv2.imwrite(str(p1_raw), img)
    cv2.imwrite(str(p2_raw), img)
    cv2.imwrite(str(other_raw), img)

    mapping_file = tmp_path / "mappings.json"
    store = AnonymizerStore(mapping_file)

    out1 = preprocess_exam_page(
        p1_raw, exam_id="bio-101-mid", page_id="p1", student_id="2026014",
        student_name="Maya Thompson", output_dir=tmp_path / "out", mapping_store=store,
    )
    out2 = preprocess_exam_page(
        p2_raw, exam_id="bio-101-mid", page_id="p2", student_id="2026014",
        student_name="Maya Thompson", output_dir=tmp_path / "out", mapping_store=store,
    )
    out3 = preprocess_exam_page(
        other_raw, exam_id="bio-101-mid", page_id="p3", student_id="2026027",
        student_name="Daniel Okafor", output_dir=tmp_path / "out", mapping_store=store,
    )

    assert out1.page.student_ref == out2.page.student_ref
    assert out1.page.student_ref != out3.page.student_ref
    assert "maya" not in Path(out1.page.image_path).name.lower()
    assert "2026014" not in Path(out1.page.image_path).name

    masked = cv2.imread(out1.page.image_path, cv2.IMREAD_COLOR)
    name_box = next(r.bbox for r in out1.regions if r.kind == "name")
    patch = masked[int(name_box.y) + 2 : int(name_box.y + name_box.h) - 2, int(name_box.x) + 2 : int(name_box.x + name_box.w) - 2]
    assert float(np.std(patch)) == 0.0

    reloaded = AnonymizerStore(mapping_file)
    relinked = reloaded.relink(out1.page.student_ref)
    assert relinked is not None
    assert relinked.student_id == "2026014"
    assert relinked.student_name == "Maya Thompson"

    enriched = reloaded.relink_records([{"student_ref": out3.page.student_ref, "total": 14.0}])
    assert enriched[0]["student_id"] == "2026027"
    assert enriched[0]["student_name"] == "Daniel Okafor"


def test_schema_compatibility_with_step03_crop(tmp_path: Path):
    from PIL import Image

    img, _ = _make_clean_sheet(include_fiducials=True)
    raw_path = tmp_path / "compat.png"
    cv2.imwrite(str(raw_path), img)
    out = preprocess_exam_page(
        raw_path, exam_id="bio-101-mid", page_id="p1", student_id="2026099", output_dir=tmp_path / "out"
    )
    pil_page = Image.open(out.page.image_path)
    for region in out.regions:
        assert 0.0 <= region.bbox.x < out.page.width
        assert 0.0 <= region.bbox.y < out.page.height
        assert region.bbox.x + region.bbox.w <= out.page.width + 0.5
        assert region.bbox.y + region.bbox.h <= out.page.height + 0.5
        if region.kind == "written":
            crop = crop_bbox(pil_page, region.bbox)
            assert crop.width > 0 and crop.height > 0
