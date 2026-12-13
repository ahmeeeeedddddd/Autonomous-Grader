import json
import math
import sys
from pathlib import Path
from typing import Any, Literal
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import BBox, GroundTruthQuestion, GroundTruthSheet
from app.pipeline.step02_preprocessing import A4_150DPI, FIDUCIAL_NORM_CENTERS, TEMPLATE_REGIONS

McqStyle = Literal["filled", "circled", "ticked", "crossed", "multiple", "faint", "blank"]

MCQ_TEXT = {
    "Q1": ("Q1 (2 pts). Which organelle produces ATP?", [("A", "Golgi"), ("B", "Mitochondria"), ("C", "Lysosome"), ("D", "Nucleus")]),
    "Q2": ("Q2 (2 pts). Which structure regulates what enters and leaves the cell?", [("A", "Cytoplasm"), ("B", "Plasma membrane"), ("C", "Ribosome"), ("D", "Vacuole")]),
}

WRITTEN_TEXT = {
    "Q3": "Q3 (5 pts). Explain how water moves across the cell membrane in a hypertonic solution.",
    "Q4": "Q4 (3 pts). What is the function of the cell wall?",
    "Q5": "Q5 (4 pts). Describe the role of ribosomes in protein synthesis.",
}

SAMPLE_ANSWERS = [
    {
        "Q3": "Water moves out of the cell by osmosis because the outside has more solute. Cell shrinks.",
        "Q4": "Provides structural support and protection and prevents the cell from bursting.",
        "Q5": "Ribosomes read the mRNA template and link amino acids with tRNA into a protein.",
    },
    {
        "Q3": "Osmosis moves water out into the hypertonic solution causing plasmolysis and shrinking.",
        "Q4": "Gives rigid support to the plant cell and stops lysis when water enters.",
        "Q5": "Ribosomes translate mRNA codons by matching tRNA to assemble polypeptide chains.",
    },
    {
        "Q3": "Water leaves the cell through diffusion across the membrane.",
        "Q4": "Protects the cell and keeps its shape.",
        "Q5": "Makes proteins inside the cytoplasm.",
    },
]


# Load a readable TrueType font with graceful fallback to PIL default font.
def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


# Compute canonical pixel centers for the 4 MCQ option bubbles inside a region box.
def get_mcq_bubble_centers(region_bbox: BBox) -> dict[str, tuple[int, int]]:
    cy = int(round(region_bbox.y + region_bbox.h * 0.64))
    xs = [0.10, 0.30, 0.54, 0.78]
    return {
        opt: (int(round(region_bbox.x + region_bbox.w * xf)), cy)
        for opt, xf in zip(("A", "B", "C", "D"), xs)
    }


# Draw one student MCQ mark (filled, circled, ticked, crossed, or faint) around a bubble center.
def _draw_mcq_mark(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: int,
    style: Literal["filled", "circled", "ticked", "crossed", "faint"],
) -> None:
    if style == "filled":
        draw.ellipse((cx - radius + 2, cy - radius + 2, cx + radius - 2, cy + radius - 2), fill=(25, 25, 30))
    elif style == "circled":
        r_out = radius + 8
        draw.ellipse((cx - r_out, cy - r_out, cx + r_out, cy + r_out), outline=(20, 30, 120), width=4)
    elif style == "ticked":
        pts = [(cx - radius - 2, cy + 1), (cx - 2, cy + radius - 2), (cx + radius + 6, cy - radius - 2)]
        draw.line(pts, fill=(20, 20, 25), width=4)
    elif style == "faint":
        draw.ellipse((cx - radius + 3, cy - radius + 3, cx + radius - 3, cy + radius - 3), fill=(185, 185, 190))
    elif style == "crossed":
        draw.ellipse((cx - radius + 2, cy - radius + 2, cx + radius - 2, cy + radius - 2), fill=(35, 35, 35))
        s = radius + 9
        draw.line([(cx - s, cy - s), (cx + s, cy + s)], fill=(15, 15, 15), width=5)
        draw.line([(cx - s, cy + s), (cx + s, cy - s)], fill=(15, 15, 15), width=5)
        draw.line([(cx - s - 2, cy), (cx + s + 2, cy)], fill=(15, 15, 15), width=4)


# Wrap long text cleanly inside a written answer box width.
def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current: list[str] = []
    for word in words:
        trial = " ".join(current + [word])
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current.append(word)
        else:
            lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))
    return lines


# Render a clean canonical 1240x1754 A4 BIO 101 Midterm exam sheet image.
def render_clean_sheet(
    student_name: str,
    student_id: str,
    q1_spec: dict[str, Any],
    q2_spec: dict[str, Any],
    written_answers: dict[str, str],
    include_fiducials: bool = True,
    page_size: tuple[int, int] = A4_150DPI,
) -> tuple[np.ndarray, dict[str, BBox]]:
    w, h = page_size
    pil_img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(pil_img)

    font_title = _load_font(26, bold=True)
    font_q = _load_font(20, bold=True)
    font_body = _load_font(19, bold=False)
    font_small = _load_font(16, bold=False)
    font_hand = _load_font(22, bold=False)

    # Draw 4 solid black 6 mm x 6 mm corner fiducial squares matching docs/EXAM_FORMAT.md.
    if include_fiducials:
        fid_px = int(round((6.0 / 210.0) * w))
        half = fid_px // 2
        for cx_norm, cy_norm in FIDUCIAL_NORM_CENTERS:
            cx = int(round(cx_norm * w))
            cy = int(round(cy_norm * h))
            draw.rectangle((cx - half, cy - half, cx + half, cy + half), fill=(0, 0, 0))

    region_boxes: dict[str, BBox] = {}
    for spec in TEMPLATE_REGIONS:
        rx = int(round((spec["x"] / 100.0) * w))
        ry = int(round((spec["y"] / 100.0) * h))
        rw = int(round((spec["w"] / 100.0) * w))
        rh = int(round((spec["h"] / 100.0) * h))
        region_boxes[spec["question_id"]] = BBox(x=float(rx), y=float(ry), w=float(rw), h=float(rh))
        draw.rectangle((rx, ry, rx + rw, ry + rh), outline=(34, 34, 34), width=3)

        qid = spec["question_id"]
        if spec["kind"] == "name":
            draw.text((rx + 18, ry + 16), "BIO 101 · Cell Biology — Midterm Exam", fill=(17, 17, 17), font=font_title)
            draw.text((rx + 18, ry + 56), "Keep answers inside the boxes.", fill=(90, 90, 90), font=font_small)
            draw.text((rx + rw - 380, ry + 18), f"Name: {student_name}", fill=(20, 20, 90), font=font_body)
            draw.line((rx + rw - 310, ry + 44, rx + rw - 24, ry + 44), fill=(60, 60, 60), width=2)
            draw.text((rx + rw - 380, ry + 62), f"Student ID: {student_id}", fill=(20, 20, 90), font=font_body)
            draw.line((rx + rw - 270, ry + 88, rx + rw - 24, ry + 88), fill=(60, 60, 60), width=2)
        elif spec["kind"] == "mcq":
            q_prompt, options = MCQ_TEXT[qid]
            draw.text((rx + 18, ry + 16), q_prompt, fill=(17, 17, 17), font=font_q)
            centers = get_mcq_bubble_centers(region_boxes[qid])
            radius = 15
            for opt, label in options:
                cx, cy = centers[opt]
                draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(30, 30, 30), width=3)
                draw.text((cx - 6, cy - 11), opt, fill=(30, 30, 30), font=font_small)
                draw.text((cx + radius + 8, cy - 11), label, fill=(25, 25, 25), font=font_body)

            q_spec = q1_spec if qid == "Q1" else q2_spec
            for mark_opt, mark_style in q_spec.get("marks", []):
                cx, cy = centers[mark_opt]
                _draw_mcq_mark(draw, cx, cy, radius, mark_style)
        else:
            draw.text((rx + 18, ry + 14), WRITTEN_TEXT[qid], fill=(17, 17, 17), font=font_q)
            num_lines = 3 if qid == "Q4" else 4
            top_line_y = ry + 56
            line_step = (rh - 72) // num_lines
            for i in range(num_lines):
                ly = top_line_y + (i + 1) * line_step
                draw.line((rx + 18, ly, rx + rw - 18, ly), fill=(185, 185, 185), width=2)
            wrapped = _wrap_text(draw, written_answers.get(qid, ""), font_hand, rw - 44)
            for i, line in enumerate(wrapped[:num_lines]):
                ly = top_line_y + i * line_step + 8
                draw.text((rx + 22, ly), line, fill=(25, 35, 110), font=font_hand)

    return cv2.cvtColor(np.asarray(pil_img), cv2.COLOR_RGB2BGR), region_boxes


# Rotate an image cleanly around its center while keeping corners inside the frame.
def apply_rotation(image: np.ndarray, angle_deg: float) -> np.ndarray:
    h, w = image.shape[:2]
    rad = math.radians(abs(angle_deg))
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    bound_w = w * cos_a + h * sin_a
    bound_h = w * sin_a + h * cos_a
    scale = min(0.95, 0.94 * min(w / max(1.0, bound_w), h / max(1.0, bound_h)))
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, scale)
    return cv2.warpAffine(
        image,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(245, 245, 245),
    )


# Apply a realistic perspective camera tilt with a subtle desk border around the page.
def apply_perspective_tilt(image: np.ndarray, strength: float = 0.05) -> np.ndarray:
    h, w = image.shape[:2]
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    dx = w * strength
    dy = h * strength
    dst = np.array(
        [
            [dx * 1.1, dy * 0.7],
            [w - 1 - dx * 0.6, dy * 1.1],
            [w - 1 - dx * 0.9, h - 1 - dy * 0.5],
            [dx * 0.5, h - 1 - dy * 0.9],
        ],
        dtype=np.float32,
    )
    mat = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(
        image,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(215, 205, 195),
    )


# Apply Gaussian blur simulating an out-of-focus camera capture.
def apply_blur(image: np.ndarray, sigma: float) -> np.ndarray:
    return cv2.GaussianBlur(image, (0, 0), sigmaX=sigma, sigmaY=sigma)


# Apply uneven phone-camera lighting gradient and light sensor noise.
def apply_shadow_and_noise(image: np.ndarray, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    h, w = image.shape[:2]
    gx = np.linspace(1.0, 0.68, w, dtype=np.float32)[None, :]
    gy = np.linspace(1.0, 0.80, h, dtype=np.float32)[:, None]
    gradient = (gx * gy)[:, :, None]
    noise = rng.normal(0.0, 4.5, size=image.shape).astype(np.float32)
    out = np.clip(image.astype(np.float32) * gradient + noise, 0, 255).astype(np.uint8)
    return out


# Generate 12 synthetic BIO 101 sheets covering Task 2 & Task 4 test scenarios.
def generate_dataset(output_root: Path) -> list[dict[str, Any]]:
    images_dir = output_root / "images"
    gt_dir = output_root / "ground_truth"
    images_dir.mkdir(parents=True, exist_ok=True)
    gt_dir.mkdir(parents=True, exist_ok=True)

    specs: list[dict[str, Any]] = [
        {
            "sheet_id": "synth_001", "student_id": "2026001", "student_name": "Maya Thompson",
            "scenario": "clean_filled", "angle": 0.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
            "q2": {"selected": "B", "case": "ok", "marks": [("B", "circled")]},
        },
        {
            "sheet_id": "synth_002", "student_id": "2026002", "student_name": "Daniel Okafor",
            "scenario": "clean_ticked", "angle": 0.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "C", "case": "ok", "marks": [("C", "ticked")]},
            "q2": {"selected": "A", "case": "ok", "marks": [("A", "filled")]},
        },
        {
            "sheet_id": "synth_003", "student_id": "2026003", "student_name": "Lina Haddad",
            "scenario": "clean_hard_mcq", "angle": 0.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "B", "case": "crossed", "marks": [("A", "crossed"), ("B", "circled")]},
            "q2": {"selected": None, "case": "blank", "marks": []},
        },
        {
            "sheet_id": "synth_004", "student_id": "2026004", "student_name": "Omar Farouk",
            "scenario": "moderate_skew_pos", "angle": 6.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
            "q2": {"selected": "D", "case": "ok", "marks": [("D", "ticked")]},
        },
        {
            "sheet_id": "synth_005", "student_id": "2026005", "student_name": "Sofia Alvarez",
            "scenario": "moderate_skew_neg", "angle": -9.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "D", "case": "faint", "marks": [("D", "faint")]},
            "q2": {"selected": None, "case": "multiple", "marks": [("A", "filled"), ("B", "filled")]},
        },
        {
            "sheet_id": "synth_006", "student_id": "2026006", "student_name": "Noah Patel",
            "scenario": "perspective_shadow_1", "angle": 2.0, "perspective": 0.05, "blur": 0.0, "shadow": True, "fiducials": True,
            "q1": {"selected": "B", "case": "crossed", "marks": [("C", "crossed"), ("B", "filled")]},
            "q2": {"selected": "B", "case": "faint", "marks": [("B", "faint")]},
        },
        {
            "sheet_id": "synth_007", "student_id": "2026007", "student_name": "Chloe Laurent",
            "scenario": "perspective_shadow_2", "angle": -3.0, "perspective": 0.06, "blur": 0.0, "shadow": True, "fiducials": True,
            "q1": {"selected": None, "case": "multiple", "marks": [("B", "circled"), ("D", "circled")]},
            "q2": {"selected": None, "case": "blank", "marks": []},
        },
        {
            "sheet_id": "synth_008", "student_id": "2026008", "student_name": "Youssef Mansour",
            "scenario": "excessive_skew_pos", "angle": 21.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
            "q2": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
        },
        {
            "sheet_id": "synth_009", "student_id": "2026009", "student_name": "Hannah Kim",
            "scenario": "excessive_skew_neg", "angle": -19.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "A", "case": "ok", "marks": [("A", "circled")]},
            "q2": {"selected": "C", "case": "ok", "marks": [("C", "ticked")]},
        },
        {
            "sheet_id": "synth_010", "student_id": "2026010", "student_name": "Tariq Nassar",
            "scenario": "blurry_1", "angle": 0.0, "perspective": 0.0, "blur": 4.0, "shadow": False, "fiducials": True,
            "q1": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
            "q2": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
        },
        {
            "sheet_id": "synth_011", "student_id": "2026011", "student_name": "Elena Novak",
            "scenario": "blurry_2", "angle": 1.5, "perspective": 0.0, "blur": 5.0, "shadow": True, "fiducials": True,
            "q1": {"selected": "D", "case": "ok", "marks": [("D", "circled")]},
            "q2": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
        },
        {
            "sheet_id": "synth_012", "student_id": "2026012", "student_name": "Lucas Bernard",
            "scenario": "no_fiducials_fallback", "angle": 5.0, "perspective": 0.0, "blur": 0.0, "shadow": False, "fiducials": False,
            "q1": {"selected": "B", "case": "ok", "marks": [("B", "filled")]},
            "q2": {"selected": "C", "case": "crossed", "marks": [("A", "crossed"), ("C", "filled")]},
        },
    ]

    manifest: list[dict[str, Any]] = []
    for idx, spec in enumerate(specs):
        ans = SAMPLE_ANSWERS[idx % len(SAMPLE_ANSWERS)]
        img, region_boxes = render_clean_sheet(
            student_name=spec["student_name"],
            student_id=spec["student_id"],
            q1_spec=spec["q1"],
            q2_spec=spec["q2"],
            written_answers=ans,
            include_fiducials=spec["fiducials"],
        )
        if spec["perspective"] > 0:
            img = apply_perspective_tilt(img, strength=spec["perspective"])
        if spec["angle"] != 0.0:
            img = apply_rotation(img, angle_deg=spec["angle"])
        if spec["shadow"]:
            img = apply_shadow_and_noise(img, seed=100 + idx)
        if spec["blur"] > 0:
            img = apply_blur(img, sigma=spec["blur"])

        img_path = images_dir / f"{spec['sheet_id']}_p1.png"
        cv2.imwrite(str(img_path), img)

        rel_img = f"data/synthetic/images/{spec['sheet_id']}_p1.png"
        gt = GroundTruthSheet(
            sheet_id=spec["sheet_id"],
            exam_id="bio-101-mid",
            student_ref=f"student_{idx + 1:03d}",
            image_path=rel_img,
            width=A4_150DPI[0],
            height=A4_150DPI[1],
            questions=[
                GroundTruthQuestion(
                    question_id="Q1",
                    kind="mcq",
                    region_bbox=region_boxes["Q1"],
                    selected_option=spec["q1"]["selected"],
                    mcq_case=spec["q1"]["case"],
                    human_scores={"q1_c1": 2.0 if spec["q1"]["selected"] == "B" else 0.0},
                ),
                GroundTruthQuestion(
                    question_id="Q2",
                    kind="mcq",
                    region_bbox=region_boxes["Q2"],
                    selected_option=spec["q2"]["selected"],
                    mcq_case=spec["q2"]["case"],
                    human_scores={"q2_c1": 2.0 if spec["q2"]["selected"] == "B" else 0.0},
                ),
                GroundTruthQuestion(
                    question_id="Q3",
                    kind="written",
                    region_bbox=region_boxes["Q3"],
                    reference_transcript=ans["Q3"],
                ),
                GroundTruthQuestion(
                    question_id="Q4",
                    kind="written",
                    region_bbox=region_boxes["Q4"],
                    reference_transcript=ans["Q4"],
                ),
                GroundTruthQuestion(
                    question_id="Q5",
                    kind="written",
                    region_bbox=region_boxes["Q5"],
                    reference_transcript=ans["Q5"],
                ),
            ],
        )
        gt_path = gt_dir / f"{spec['sheet_id']}.json"
        gt_path.write_text(gt.model_dump_json(indent=2) + "\n", encoding="utf-8")

        manifest.append(
            {
                "sheet_id": spec["sheet_id"],
                "scenario": spec["scenario"],
                "image_path": rel_img,
                "ground_truth_path": f"data/synthetic/ground_truth/{spec['sheet_id']}.json",
                "student_id": spec["student_id"],
                "student_name": spec["student_name"],
                "has_fiducials": spec["fiducials"],
                "applied_angle_deg": spec["angle"],
                "expected_blur_warning": spec["blur"] > 0.0,
                "expected_skew_warning": abs(spec["angle"]) > 15.0,
                "q1_case": spec["q1"]["case"],
                "q2_case": spec["q2"]["case"],
            }
        )

    manifest_path = output_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    repo_root = ROOT.parent
    out_dir = repo_root / "data" / "synthetic"
    entries = generate_dataset(out_dir)
    print(f"Generated {len(entries)} synthetic exam sheets in {out_dir}")
