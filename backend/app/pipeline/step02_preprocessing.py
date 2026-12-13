import json
import math
from pathlib import Path
from typing import Any, Literal, Sequence
import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.pipeline.step01_schemas import BBox, Page, Region

# Canonical A4 page dimensions at 150 DPI and 300 DPI (210 mm x 297 mm).
A4_150DPI: tuple[int, int] = (1240, 1754)
A4_300DPI: tuple[int, int] = (2480, 3508)

# Normalized centers of the four 6 mm x 6 mm corner fiducial squares inset 6 mm from edges.
FIDUCIAL_NORM_CENTERS: tuple[tuple[float, float], ...] = (
    (9.0 / 210.0, 9.0 / 297.0),
    (201.0 / 210.0, 9.0 / 297.0),
    (201.0 / 210.0, 288.0 / 297.0),
    (9.0 / 210.0, 288.0 / 297.0),
)

# Normalized page-percentage region definitions matching docs/EXAM_FORMAT.md.
TEMPLATE_REGIONS: tuple[dict[str, Any], ...] = (
    {"region_id": "r_name", "question_id": "NAME", "kind": "name", "x": 6.0, "y": 5.0, "w": 88.0, "h": 7.0},
    {"region_id": "r_q1", "question_id": "Q1", "kind": "mcq", "x": 6.0, "y": 15.0, "w": 88.0, "h": 10.0},
    {"region_id": "r_q2", "question_id": "Q2", "kind": "mcq", "x": 6.0, "y": 26.5, "w": 88.0, "h": 10.0},
    {"region_id": "r_q3", "question_id": "Q3", "kind": "written", "x": 6.0, "y": 39.0, "w": 88.0, "h": 19.0},
    {"region_id": "r_q4", "question_id": "Q4", "kind": "written", "x": 6.0, "y": 60.0, "w": 88.0, "h": 16.0},
    {"region_id": "r_q5", "question_id": "Q5", "kind": "written", "x": 6.0, "y": 78.0, "w": 88.0, "h": 17.0},
)


# Image quality diagnostics computed on the raw exam scan or photo.
class ImageQualityReport(BaseModel):
    quality_ok: bool
    warnings: list[str] = Field(default_factory=list)
    blur_score: float
    skew_angle_deg: float
    contrast_score: float
    width: int
    height: int
    fiducials_found: int = 0


# Reversible mapping record linking an anonymous student_ref back to a student identity.
class StudentMapping(BaseModel):
    student_ref: str
    exam_id: str
    student_id: str
    student_name: str | None = None
    original_image_path: str | None = None
    masked_image_path: str | None = None
    name_bbox: BBox | None = None


# Bundled output produced by preprocessing, layout analysis, and anonymization.
class PreprocessOutput(BaseModel):
    page: Page
    regions: list[Region] = Field(default_factory=list)
    quality: ImageQualityReport
    binarized_path: str | None = None
    used_fiducials: bool = False
    deskew_angle_deg: float = 0.0
    layout_method: Literal["template", "contour"] = "template"


# Convert an arbitrary image array into single-channel uint8 grayscale.
def _to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


# Resize a grayscale image to a fixed reference width while preserving aspect ratio.
def _resize_to_width(gray: np.ndarray, target_width: int = 1240) -> np.ndarray:
    h, w = gray.shape[:2]
    if w == target_width or w <= 0:
        return gray
    scale = target_width / float(w)
    new_h = max(1, int(round(h * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    return cv2.resize(gray, (target_width, new_h), interpolation=interp)


# Check whether four 2D points [TL, TR, BR, BL] form a valid non-degenerate convex quad.
def _is_valid_quad(pts: np.ndarray, img_w: int, img_h: int) -> bool:
    if pts.shape != (4, 2):
        return False
    tl, tr, br, bl = pts
    top_w = float(np.linalg.norm(tr - tl))
    bot_w = float(np.linalg.norm(br - bl))
    left_h = float(np.linalg.norm(bl - tl))
    right_h = float(np.linalg.norm(br - tr))
    if min(top_w, bot_w) < 0.40 * img_w or min(left_h, right_h) < 0.40 * img_h:
        return False
    area = float(cv2.contourArea(pts.astype(np.float32)))
    if area < 0.25 * (img_w * img_h):
        return False
    return bool(cv2.isContourConvex(pts.astype(np.float32)))


# Detect the four solid black corner fiducial squares on an exam page image.
def detect_fiducials(image: np.ndarray) -> np.ndarray | None:
    gray = _to_gray(image)
    h, w = gray.shape[:2]
    img_area = float(h * w)
    if img_area <= 0:
        return None

    # Use adaptive thresholding first (handles shadows), then Otsu as fallback.
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    adapt = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 51, 15
    )
    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    for binary in (adapt, otsu):
        contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        candidates: list[tuple[np.ndarray, float]] = []
        for cnt in contours:
            area = float(cv2.contourArea(cnt))
            if area < 0.00012 * img_area or area > 0.008 * img_area:
                continue
            hull = cv2.convexHull(cnt)
            hull_area = float(cv2.contourArea(hull))
            if hull_area <= 0 or (area / hull_area) < 0.80:
                continue
            rect = cv2.minAreaRect(cnt)
            rw, rh = rect[1]
            if rw <= 0 or rh <= 0:
                continue
            aspect = rw / rh
            if not (0.65 <= aspect <= 1.55):
                continue
            rect_area = float(rw * rh)
            if (area / rect_area) < 0.78:
                continue
            # Ensure the interior is genuinely filled dark ink, not a hollow outline.
            bx, by, bw, bh = cv2.boundingRect(cnt)
            pad_x = max(1, bw // 5)
            pad_y = max(1, bh // 5)
            inner = gray[by + pad_y : max(by + pad_y + 1, by + bh - pad_y), bx + pad_x : max(bx + pad_x + 1, bx + bw - pad_x)]
            outer_pad = max(4, bw // 2)
            ox1 = max(0, bx - outer_pad)
            oy1 = max(0, by - outer_pad)
            ox2 = min(w, bx + bw + outer_pad)
            oy2 = min(h, by + bh + outer_pad)
            outer_patch = gray[oy1:oy2, ox1:ox2]
            if inner.size == 0 or outer_patch.size == 0:
                continue
            if float(np.mean(inner)) >= float(np.percentile(outer_patch, 85)) - 25.0:
                continue
            center = np.array([rect[0][0], rect[0][1]], dtype=np.float32)
            candidates.append((center, area))

        if len(candidates) < 4:
            continue

        # Select extreme corners [TL, TR, BR, BL] using sum/difference projections (rotation-invariant up to ~40 deg).
        tl = min(candidates, key=lambda c: float(c[0][0] + c[0][1]))
        tr = max(candidates, key=lambda c: float(c[0][0] - c[0][1]))
        br = max(candidates, key=lambda c: float(c[0][0] + c[0][1]))
        bl = min(candidates, key=lambda c: float(c[0][0] - c[0][1]))
        chosen = [tl, tr, br, bl]
        areas = [c[1] for c in chosen]
        if min(areas) / max(areas) < 0.45:
            continue
        quad = np.vstack([c[0] for c in chosen]).astype(np.float32)
        if _is_valid_quad(quad, w, h):
            return quad
    return None


# Estimate page rotation angle in degrees from fiducials or Hough line segments.
def estimate_skew_angle(image: np.ndarray, fiducials: np.ndarray | None = None) -> float:
    if fiducials is not None and fiducials.shape == (4, 2):
        tl, tr, br, bl = fiducials
        top_ang = math.degrees(math.atan2(float(tr[1] - tl[1]), float(tr[0] - tl[0])))
        bot_ang = math.degrees(math.atan2(float(br[1] - bl[1]), float(br[0] - bl[0])))
        return round((top_ang + bot_ang) / 2.0, 3)

    gray = _to_gray(image)
    h, w = gray.shape[:2]
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 50, 150)
    min_len = max(40, int(0.08 * min(w, h)))
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=80, minLineLength=min_len, maxLineGap=15)
    if lines is None or len(lines) == 0:
        return 0.0

    angles: list[float] = []
    weights: list[float] = []
    for line in np.reshape(lines, (-1, 4)):
        x1, y1, x2, y2 = [float(v) for v in line]
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        if length < min_len:
            continue
        ang = math.degrees(math.atan2(dy, dx))
        # Normalize angle to (-90, 90] and convert near-vertical lines to skew offset.
        if ang <= -90.0:
            ang += 180.0
        elif ang > 90.0:
            ang -= 180.0
        if abs(ang) <= 42.0:
            skew = ang
        elif ang > 48.0:
            skew = ang - 90.0
        elif ang < -48.0:
            skew = ang + 90.0
        else:
            continue
        angles.append(skew)
        weights.append(length)

    if not angles:
        return 0.0
    order = np.argsort(angles)
    sorted_ang = np.asarray(angles)[order]
    sorted_w = np.asarray(weights)[order]
    cum_w = np.cumsum(sorted_w)
    median_idx = int(np.searchsorted(cum_w, 0.5 * cum_w[-1]))
    median_idx = min(max(0, median_idx), len(sorted_ang) - 1)
    return round(float(sorted_ang[median_idx]), 3)


# Assess blur, skew, resolution, and contrast on an input exam page image.
def assess_image_quality(
    image: np.ndarray,
    blur_threshold: float = 120.0,
    max_skew_deg: float = 15.0,
    min_width: int = 800,
    min_height: int = 1000,
    min_contrast: float = 25.0,
) -> ImageQualityReport:
    gray = _to_gray(image)
    h, w = gray.shape[:2]
    norm_gray = _resize_to_width(gray, target_width=1240)
    # Apply light 3x3 Gaussian denoise before Laplacian so sensor noise doesn't masquerade as sharpness.
    smooth = cv2.GaussianBlur(norm_gray, (3, 3), 0.6)
    lap = cv2.Laplacian(smooth, cv2.CV_64F)
    lap_var = float(lap.var())

    # Also measure high-gradient edge sharpness on ink strokes so large white margins do not skew results.
    grad_x = cv2.Sobel(smooth, cv2.CV_64F, 1, 0, ksize=3)
    grad_y = cv2.Sobel(smooth, cv2.CV_64F, 0, 1, ksize=3)
    grad_mag = np.hypot(grad_x, grad_y)
    edge_p99 = float(np.percentile(grad_mag, 99.0))
    blur_score = round(0.5 * lap_var + 0.5 * edge_p99, 2)

    fiducials = detect_fiducials(gray)
    skew_angle = estimate_skew_angle(gray, fiducials=fiducials)
    contrast_score = round(float(np.percentile(gray, 98.0) - np.percentile(gray, 2.0)), 2)

    warnings: list[str] = []
    if w < min_width or h < min_height:
        warnings.append(f"Low resolution ({w}x{h} px; minimum recommended {min_width}x{min_height}).")
    if blur_score < blur_threshold:
        warnings.append(f"Image is too blurry (sharpness={blur_score:.1f} < {blur_threshold:.1f}).")
    if abs(skew_angle) > max_skew_deg:
        warnings.append(f"Excessive skew detected ({skew_angle:+.1f} deg; limit +/-{max_skew_deg:.1f} deg).")
    if contrast_score < min_contrast:
        warnings.append(f"Low contrast ({contrast_score:.1f} < {min_contrast:.1f}).")

    return ImageQualityReport(
        quality_ok=len(warnings) == 0,
        warnings=warnings,
        blur_score=blur_score,
        skew_angle_deg=skew_angle,
        contrast_score=contrast_score,
        width=w,
        height=h,
        fiducials_found=4 if fiducials is not None else 0,
    )


# Perspective-rectify using corner fiducials or affine-rotate using Hough skew fallback.
def deskew_image(
    image: np.ndarray,
    target_size: tuple[int, int] | None = A4_150DPI,
) -> tuple[np.ndarray, bool, float]:
    fiducials = detect_fiducials(image)
    h, w = image.shape[:2]
    if fiducials is not None:
        out_w, out_h = target_size or (w, h)
        dst = np.array(
            [[cx * out_w, cy * out_h] for cx, cy in FIDUCIAL_NORM_CENTERS],
            dtype=np.float32,
        )
        angle = estimate_skew_angle(image, fiducials=fiducials)
        matrix = cv2.getPerspectiveTransform(fiducials, dst)
        warped = cv2.warpPerspective(
            image,
            matrix,
            (out_w, out_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )
        return warped, True, angle

    angle = estimate_skew_angle(image, fiducials=None)
    rotated = image.copy()
    if abs(angle) > 0.25:
        rot_mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
        rotated = cv2.warpAffine(
            rotated,
            rot_mat,
            (w, h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )
    if target_size is not None and (rotated.shape[1], rotated.shape[0]) != target_size:
        rotated = cv2.resize(rotated, target_size, interpolation=cv2.INTER_AREA)
    return rotated, False, angle


# Denoise sensor noise and normalize uneven illumination while preserving ink intensity.
def denoise_and_normalize(image: np.ndarray) -> np.ndarray:
    gray = _to_gray(image)
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=28, sigmaSpace=28)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))
    background = cv2.morphologyEx(denoised, cv2.MORPH_CLOSE, kernel)
    background = np.maximum(background, 1).astype(np.float32)
    normalized = np.clip((denoised.astype(np.float32) / background) * 255.0, 0, 255).astype(np.uint8)
    return cv2.cvtColor(normalized, cv2.COLOR_GRAY2BGR)


# Convert a cleaned page image into a crisp binary (0/255) representation.
def binarize_image(image: np.ndarray, block_size: int = 31, c_offset: int = 12) -> np.ndarray:
    gray = _to_gray(image)
    smooth = cv2.GaussianBlur(gray, (3, 3), 0)
    bsize = block_size if block_size % 2 == 1 else block_size + 1
    return cv2.adaptiveThreshold(
        smooth,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        bsize,
        c_offset,
    )


# Compute intersection-over-union between two pixel BBox objects.
def bbox_iou(a: BBox, b: BBox) -> float:
    x1 = max(a.x, b.x)
    y1 = max(a.y, b.y)
    x2 = min(a.x + a.w, b.x + b.w)
    y2 = min(a.y + a.h, b.y + b.h)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.w * a.h + b.w * b.h - inter
    return round(inter / union, 4) if union > 0 else 0.0


# Build Regions from the fixed A4 percentage specification in docs/EXAM_FORMAT.md.
def _build_template_regions(page_id: str, width: int, height: int) -> list[Region]:
    regions: list[Region] = []
    for spec in TEMPLATE_REGIONS:
        bbox = BBox(
            x=round((spec["x"] / 100.0) * width, 2),
            y=round((spec["y"] / 100.0) * height, 2),
            w=round((spec["w"] / 100.0) * width, 2),
            h=round((spec["h"] / 100.0) * height, 2),
        )
        regions.append(
            Region(
                region_id=spec["region_id"],
                page_id=page_id,
                question_id=spec["question_id"],
                kind=spec["kind"],
                bbox=bbox,
            )
        )
    return regions


# Inspect a region crop to distinguish MCQ bubble rows from ruled written boxes.
def _looks_like_mcq_box(gray_crop: np.ndarray) -> bool:
    ch, cw = gray_crop.shape[:2]
    if ch < 20 or cw < 100:
        return False
    _, binary = cv2.threshold(gray_crop, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    bubble_candidates = 0
    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        if not (60.0 <= area <= 1600.0):
            continue
        perim = float(cv2.arcLength(cnt, True))
        if perim <= 0:
            continue
        circularity = 4.0 * math.pi * area / (perim * perim)
        _, _, bw, bh = cv2.boundingRect(cnt)
        if bh <= 0:
            continue
        aspect = bw / float(bh)
        if circularity >= 0.50 and 0.60 <= aspect <= 1.45 and 10 <= bw <= 45 and 10 <= bh <= 45:
            bubble_candidates += 1

    # Check for long horizontal ruled lines typical of written answer regions.
    edges = cv2.Canny(gray_crop, 50, 150)
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180.0, threshold=60, minLineLength=max(40, int(0.45 * cw)), maxLineGap=10
    )
    horiz_lines = 0
    if lines is not None and len(lines) > 0:
        for line in np.reshape(lines, (-1, 4)):
            x1, y1, x2, y2 = [float(v) for v in line]
            # Ignore top/bottom border lines near crop edges.
            mid_y = (y1 + y2) / 2.0
            if abs(y2 - y1) <= 6.0 and 0.12 * ch <= mid_y <= 0.88 * ch:
                horiz_lines += 1

    if bubble_candidates >= 3 and horiz_lines <= 1:
        return True
    return bubble_candidates >= 4


# Detect bordered question/header regions via contour analysis for non-template pages.
def _detect_contour_regions(image: np.ndarray, page_id: str) -> list[Region]:
    gray = _to_gray(image)
    h, w = gray.shape[:2]
    adapt = cv2.adaptiveThreshold(
        cv2.GaussianBlur(gray, (3, 3), 0),
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        35,
        10,
    )
    closed = cv2.morphologyEx(adapt, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    contours, _ = cv2.findContours(closed, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    raw_boxes: list[BBox] = []
    for cnt in contours:
        bx, by, bw, bh = cv2.boundingRect(cnt)
        if bw < 0.50 * w or bw > 0.96 * w:
            continue
        if bh < 0.045 * h or bh > 0.35 * h:
            continue
        area = float(cv2.contourArea(cnt))
        if area / float(bw * bh) < 0.72:
            continue
        cand = BBox(x=float(bx), y=float(by), w=float(bw), h=float(bh))
        # Deduplicate inner/outer border contours keeping the larger outer box.
        merged = False
        for idx, existing in enumerate(raw_boxes):
            if bbox_iou(cand, existing) > 0.70:
                if cand.w * cand.h > existing.w * existing.h:
                    raw_boxes[idx] = cand
                merged = True
                break
        if not merged:
            raw_boxes.append(cand)

    raw_boxes.sort(key=lambda b: b.y)
    if len(raw_boxes) < 2:
        return []

    regions: list[Region] = []
    q_num = 1
    for idx, box in enumerate(raw_boxes):
        x1 = max(0, int(round(box.x)))
        y1 = max(0, int(round(box.y)))
        x2 = min(w, int(round(box.x + box.w)))
        y2 = min(h, int(round(box.y + box.h)))
        crop = gray[y1:y2, x1:x2]
        if idx == 0 and box.y < 0.18 * h and box.h < 0.13 * h:
            regions.append(
                Region(
                    region_id="r_name",
                    page_id=page_id,
                    question_id="NAME",
                    kind="name",
                    bbox=box,
                )
            )
            continue
        kind: Literal["mcq", "written"] = "mcq" if _looks_like_mcq_box(crop) else "written"
        regions.append(
            Region(
                region_id=f"r_q{q_num}",
                page_id=page_id,
                question_id=f"Q{q_num}",
                kind=kind,
                bbox=box,
            )
        )
        q_num += 1
    return regions


# Segment a preprocessed page into name, MCQ, and written-answer regions.
def segment_page(
    image: np.ndarray,
    page_id: str,
    used_fiducials: bool = True,
    layout_mode: Literal["auto", "template", "contour"] = "auto",
) -> tuple[list[Region], Literal["template", "contour"]]:
    h, w = image.shape[:2]
    if layout_mode == "template" or (layout_mode == "auto" and used_fiducials):
        return _build_template_regions(page_id, w, h), "template"

    contour_regions = _detect_contour_regions(image, page_id)
    if len(contour_regions) >= 2:
        return contour_regions, "contour"
    return _build_template_regions(page_id, w, h), "template"


# Mask all name/ID regions on a page image so downstream grading is anonymous.
def mask_name_region(
    image: np.ndarray,
    regions: Sequence[Region],
    mask_color: tuple[int, int, int] = (210, 210, 210),
) -> tuple[np.ndarray, BBox | None]:
    masked = image.copy()
    h, w = masked.shape[:2]
    first_box: BBox | None = None
    fill: Any = mask_color[0] if masked.ndim == 2 else mask_color
    for region in regions:
        if region.kind != "name":
            continue
        x1 = max(0, int(math.floor(region.bbox.x)))
        y1 = max(0, int(math.floor(region.bbox.y)))
        x2 = min(w, int(math.ceil(region.bbox.x + region.bbox.w)))
        y2 = min(h, int(math.ceil(region.bbox.y + region.bbox.h)))
        if x2 > x1 and y2 > y1:
            cv2.rectangle(masked, (x1, y1), (x2 - 1, y2 - 1), fill, thickness=-1)
            if first_box is None:
                first_box = region.bbox
    return masked, first_box


# Persistent JSON store mapping anonymous student_ref IDs back to real students.
class AnonymizerStore:
    def __init__(self, mapping_path: str | Path) -> None:
        self.mapping_path = Path(mapping_path)
        self._records: dict[str, StudentMapping] = {}
        self._load()

    # Load existing mapping records from disk if present.
    def _load(self) -> None:
        if not self.mapping_path.exists():
            return
        raw = json.loads(self.mapping_path.read_text(encoding="utf-8"))
        for ref, payload in raw.items():
            self._records[ref] = StudentMapping.model_validate(payload)

    # Flush current mappings atomically to disk.
    def save(self) -> None:
        self.mapping_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = {ref: rec.model_dump() for ref, rec in sorted(self._records.items())}
        self.mapping_path.write_text(json.dumps(serialized, indent=2) + "\n", encoding="utf-8")

    # Find or create a deterministic anonymous student_ref for (exam_id, student_id).
    def get_or_create_ref(
        self,
        exam_id: str,
        student_id: str,
        student_name: str | None = None,
        original_image_path: str | None = None,
        masked_image_path: str | None = None,
        name_bbox: BBox | None = None,
    ) -> str:
        for ref, rec in self._records.items():
            if rec.exam_id == exam_id and rec.student_id == student_id:
                updated = rec.model_copy(
                    update={
                        "student_name": student_name if student_name is not None else rec.student_name,
                        "original_image_path": original_image_path or rec.original_image_path,
                        "masked_image_path": masked_image_path or rec.masked_image_path,
                        "name_bbox": name_bbox or rec.name_bbox,
                    }
                )
                self._records[ref] = updated
                self.save()
                return ref

        next_idx = len(self._records) + 1
        ref = f"student_{next_idx:03d}"
        while ref in self._records:
            next_idx += 1
            ref = f"student_{next_idx:03d}"

        self._records[ref] = StudentMapping(
            student_ref=ref,
            exam_id=exam_id,
            student_id=student_id,
            student_name=student_name,
            original_image_path=original_image_path,
            masked_image_path=masked_image_path,
            name_bbox=name_bbox,
        )
        self.save()
        return ref

    # Look up the original student record for an anonymous student_ref.
    def relink(self, student_ref: str) -> StudentMapping | None:
        return self._records.get(student_ref)

    # Enrich graded output dictionaries with re-linked student_id and student_name fields.
    def relink_records(
        self,
        records: Sequence[dict[str, Any]],
        ref_key: str = "student_ref",
    ) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for row in records:
            copy_row = dict(row)
            ref = copy_row.get(ref_key)
            mapping = self._records.get(str(ref)) if ref is not None else None
            if mapping is not None:
                copy_row["student_id"] = mapping.student_id
                copy_row["student_name"] = mapping.student_name
            enriched.append(copy_row)
        return enriched

    # List all stored student mappings, optionally filtered by exam_id.
    def list_mappings(self, exam_id: str | None = None) -> list[StudentMapping]:
        items = list(self._records.values())
        if exam_id is not None:
            items = [item for item in items if item.exam_id == exam_id]
        return items


# Run quality check, deskew, denoising, segmentation, and anonymization on one exam page.
def preprocess_exam_page(
    image_path: str | Path,
    exam_id: str,
    page_id: str,
    student_id: str,
    output_dir: str | Path,
    mapping_store: AnonymizerStore | None = None,
    student_name: str | None = None,
    target_size: tuple[int, int] | None = A4_150DPI,
    layout_mode: Literal["auto", "template", "contour"] = "auto",
    save_binarized: bool = True,
    blur_threshold: float = 120.0,
    max_skew_deg: float = 15.0,
) -> PreprocessOutput:
    src_path = Path(image_path)
    if not src_path.exists():
        raise FileNotFoundError(f"Exam image not found: {src_path}")
    raw = cv2.imread(str(src_path), cv2.IMREAD_COLOR)
    if raw is None:
        raise ValueError(f"Could not decode exam image: {src_path}")

    quality = assess_image_quality(raw, blur_threshold=blur_threshold, max_skew_deg=max_skew_deg)
    deskewed, used_fiducials, deskew_angle = deskew_image(raw, target_size=target_size)
    cleaned = denoise_and_normalize(deskewed)
    regions, layout_method = segment_page(
        cleaned, page_id=page_id, used_fiducials=used_fiducials, layout_mode=layout_mode
    )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if mapping_store is not None:
        student_ref = mapping_store.get_or_create_ref(
            exam_id=exam_id,
            student_id=student_id,
            student_name=student_name,
            original_image_path=str(src_path),
        )
    else:
        student_ref = f"anon_{abs(hash((exam_id, student_id))) % 100000:05d}"

    masked_clean, name_bbox = mask_name_region(cleaned, regions)
    clean_out_path = out_dir / f"{page_id}_{student_ref}_clean.png"
    cv2.imwrite(str(clean_out_path), masked_clean)

    binarized_path_str: str | None = None
    if save_binarized:
        binary = binarize_image(masked_clean)
        bin_out_path = out_dir / f"{page_id}_{student_ref}_binary.png"
        cv2.imwrite(str(bin_out_path), binary)
        binarized_path_str = str(bin_out_path)

    if mapping_store is not None:
        mapping_store.get_or_create_ref(
            exam_id=exam_id,
            student_id=student_id,
            student_name=student_name,
            original_image_path=str(src_path),
            masked_image_path=str(clean_out_path),
            name_bbox=name_bbox,
        )

    out_h, out_w = masked_clean.shape[:2]
    page = Page(
        page_id=page_id,
        exam_id=exam_id,
        student_ref=student_ref,
        image_path=str(clean_out_path),
        width=out_w,
        height=out_h,
        quality_ok=quality.quality_ok,
        quality_warnings=quality.warnings,
    )
    return PreprocessOutput(
        page=page,
        regions=regions,
        quality=quality,
        binarized_path=binarized_path_str,
        used_fiducials=used_fiducials,
        deskew_angle_deg=deskew_angle,
        layout_method=layout_method,
    )
