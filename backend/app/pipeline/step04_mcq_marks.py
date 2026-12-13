import math
from pathlib import Path
from typing import Literal, Sequence
import cv2
import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from app.pipeline.step01_schemas import BBox, McqMark, Page, Region

DEFAULT_OPTIONS: tuple[str, ...] = ("A", "B", "C", "D")
TEMPLATE_OPTION_X_FRACS: tuple[float, ...] = (0.10, 0.30, 0.54, 0.78)
TEMPLATE_OPTION_Y_FRAC: float = 0.64


# Diagnostic breakdown of ink features and classification for a single MCQ option.
class OptionAnalysis(BaseModel):
    option: str
    bbox: BBox
    state: Literal["unmarked", "faint", "marked", "crossed"]
    mark_style: Literal["none", "filled", "circled", "ticked", "faint", "crossed"]
    strength: float = Field(..., ge=0.0, le=1.0)
    core_dark: float = 0.0
    core_faint: float = 0.0
    halo_dark: float = 0.0
    diag_sectors_hit: int = 0


# Convert an input path, PIL Image, or ndarray into a BGR uint8 numpy array.
def _load_bgr(image: Image.Image | np.ndarray | str | Path) -> np.ndarray:
    if isinstance(image, (str, Path)):
        arr = cv2.imread(str(image), cv2.IMREAD_COLOR)
        if arr is None:
            raise FileNotFoundError(f"Could not read image: {image}")
        return arr
    if isinstance(image, Image.Image):
        return cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    return image


# Convert an image array to single-channel uint8 grayscale.
def _to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


# Crop a pixel BBox from an image array safely clamped inside image bounds.
def _crop_region(image: np.ndarray, bbox: BBox) -> tuple[np.ndarray, int, int]:
    h, w = image.shape[:2]
    x1 = max(0, int(math.floor(bbox.x)))
    y1 = max(0, int(math.floor(bbox.y)))
    x2 = min(w, int(math.ceil(bbox.x + bbox.w)))
    y2 = min(h, int(math.ceil(bbox.y + bbox.h)))
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f"Invalid or out-of-bounds region bbox: {bbox}")
    return image[y1:y2, x1:x2], x1, y1


# Locate circular MCQ option bubbles inside a cropped MCQ region and return page-space option boxes.
def locate_mcq_options(
    image: np.ndarray,
    region: Region,
    options: Sequence[str] = DEFAULT_OPTIONS,
) -> tuple[dict[str, tuple[float, float, float]], dict[str, BBox]]:
    page_h, page_w = image.shape[:2]
    crop, ox, oy = _crop_region(image, region.bbox)
    gray = _to_gray(crop)
    ch, cw = gray.shape[:2]

    num_opts = len(options)
    if num_opts == len(TEMPLATE_OPTION_X_FRACS):
        x_fracs = TEMPLATE_OPTION_X_FRACS
    else:
        x_fracs = tuple((0.10 + i * (0.76 / max(1, num_opts - 1))) for i in range(num_opts))

    exp_r = max(11.0, min(26.0, 0.085 * ch))
    anchors = [(xf * cw, TEMPLATE_OPTION_Y_FRAC * ch, exp_r) for xf in x_fracs]

    # Detect candidate printed option circles in the lower bubble band (tightly bounded around exp_r).
    blur = cv2.GaussianBlur(gray, (5, 5), 1.0)
    r_min = max(9, int(round(exp_r * 0.85)))
    r_max = max(r_min + 4, int(round(exp_r * 1.15)))
    raw_circles = cv2.HoughCircles(
        blur,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(28, int(0.12 * cw)),
        param1=95,
        param2=22,
        minRadius=r_min,
        maxRadius=r_max,
    )

    row_candidates: list[tuple[float, float, float]] = []
    if raw_circles is not None and raw_circles.size > 0:
        for cx, cy, cr in np.reshape(raw_circles, (-1, 3)):
            if 0.44 * ch <= cy <= 0.82 * ch and 0.04 * cw <= cx <= 0.90 * cw:
                row_candidates.append((float(cx), float(cy), float(cr)))

    # Keep only candidates lying on the dominant horizontal option row.
    aligned: list[tuple[float, float, float]] = []
    if row_candidates:
        best_row_y = max(
            (c[1] for c in row_candidates),
            key=lambda y_ref: sum(1 for c in row_candidates if abs(c[1] - y_ref) <= 14.0),
        )
        aligned = sorted(
            [c for c in row_candidates if abs(c[1] - best_row_y) <= 14.0],
            key=lambda c: c[0],
        )

    circles_by_opt: dict[str, tuple[float, float, float]] = {}
    # Share a uniform printed bubble radius across the row so halo/core rings never drift onto borders.
    row_r = float(np.median([c[2] for c in aligned])) if aligned else exp_r
    row_r = max(exp_r * 0.90, min(exp_r * 1.10, row_r))
    row_y = float(np.median([c[1] for c in aligned])) if aligned else (TEMPLATE_OPTION_Y_FRAC * ch)

    # Snap detected circles to nearest template slots when within 3.5% width, otherwise use template anchor.
    if aligned:
        used: set[int] = set()
        for opt, (ax, _, _) in zip(options, anchors):
            best_idx = None
            best_dx = 0.035 * cw
            for idx, (cx, cy, _) in enumerate(aligned):
                if idx in used:
                    continue
                dx = abs(cx - ax)
                if dx <= best_dx:
                    best_dx = dx
                    best_idx = idx
            if best_idx is not None:
                used.add(best_idx)
                circles_by_opt[opt] = (aligned[best_idx][0], aligned[best_idx][1], row_r)
            else:
                circles_by_opt[opt] = (ax, row_y, row_r)
    else:
        for opt, anc in zip(options, anchors):
            circles_by_opt[opt] = (anc[0], anc[1], exp_r)

    option_boxes: dict[str, BBox] = {}
    for opt, (cx, cy, cr) in circles_by_opt.items():
        half = max(14.0, cr * 1.45)
        bx1 = max(0.0, ox + cx - half)
        by1 = max(0.0, oy + cy - half)
        bx2 = min(float(page_w), ox + cx + half)
        by2 = min(float(page_h), oy + cy + half)
        option_boxes[opt] = BBox(
            x=round(bx1, 2),
            y=round(by1, 2),
            w=round(max(1.0, bx2 - bx1), 2),
            h=round(max(1.0, by2 - by1), 2),
        )
    return circles_by_opt, option_boxes


# Extract ink-darkness features and classify one MCQ option bubble.
def analyze_option_mark(
    gray_crop: np.ndarray,
    option: str,
    cx: float,
    cy: float,
    radius: float,
    option_bbox: BBox,
) -> OptionAnalysis:
    ch, cw = gray_crop.shape[:2]
    r = max(8.0, float(radius))

    # Estimate local paper brightness from a wide patch around the bubble.
    px1 = max(0, int(round(cx - 2.6 * r)))
    py1 = max(0, int(round(cy - 2.6 * r)))
    px2 = min(cw, int(round(cx + 2.6 * r)))
    py2 = min(ch, int(round(cy + 2.6 * r)))
    local_patch = gray_crop[py1:py2, px1:px2]
    bg = float(np.percentile(local_patch, 90.0)) if local_patch.size > 0 else 250.0
    bg = max(180.0, min(255.0, bg))

    yy, xx = np.mgrid[py1:py2, px1:px2]
    dx = xx.astype(np.float32) - float(cx)
    dy = yy.astype(np.float32) - float(cy)
    dist = np.hypot(dx, dy)
    angle = np.degrees(np.arctan2(dy, dx))
    darkness = np.clip(bg - local_patch.astype(np.float32), 0.0, 255.0)

    # Inner core features: strictly inside printed bubble ring to avoid border ink.
    core_mask = dist <= (0.74 * r)
    core_vals = darkness[core_mask]
    core_dark = float(np.mean(core_vals >= 95.0)) if core_vals.size > 0 else 0.0
    core_faint = float(np.mean(core_vals >= 32.0)) if core_vals.size > 0 else 0.0
    core_mid_only = float(np.mean((core_vals >= 32.0) & (core_vals < 95.0))) if core_vals.size > 0 else 0.0

    # Outer ring strictly outside printed bubble outline and excluding right-side option label text.
    halo_mask = (dist >= (1.28 * r)) & (dist <= (1.98 * r)) & (np.abs(angle) > 32.0)
    halo_vals = darkness[halo_mask]
    halo_dark = float(np.mean(halo_vals >= 70.0)) if halo_vals.size > 0 else 0.0
    halo_faint = float(np.mean((halo_vals >= 32.0) & (halo_vals < 70.0))) if halo_vals.size > 0 else 0.0

    ring_bins = ((-180.0, -130.0), (-130.0, -80.0), (-80.0, -32.0), (32.0, 80.0), (80.0, 130.0), (130.0, 180.0))
    ring_sectors_hit = 0
    for a_lo, a_hi in ring_bins:
        sec_mask = halo_mask & (angle >= a_lo) & (angle < a_hi)
        if np.any(sec_mask) and float(np.mean(darkness[sec_mask] >= 70.0)) >= 0.07:
            ring_sectors_hit += 1

    # Outer diagonal arms detect crossed-out X/scribble strokes extending past the bubble.
    diag_bins = ((-158.0, -112.0), (-68.0, -32.0), (32.0, 68.0), (112.0, 158.0))
    diag_ring = (dist >= (1.30 * r)) & (dist <= (2.15 * r))
    diag_sectors_hit = 0
    for a_lo, a_hi in diag_bins:
        d_mask = diag_ring & (angle >= a_lo) & (angle < a_hi)
        if np.any(d_mask) and float(np.mean(darkness[d_mask] >= 70.0)) >= 0.12:
            diag_sectors_hit += 1

    left_strike_mask = diag_ring & (np.abs(angle) >= 162.0)
    left_mid_strike = float(np.mean(darkness[left_strike_mask] >= 70.0)) if np.any(left_strike_mask) else 0.0

    state: Literal["unmarked", "faint", "marked", "crossed"]
    mark_style: Literal["none", "filled", "circled", "ticked", "faint", "crossed"]
    strength: float

    if (
        (core_dark >= 0.35 and diag_sectors_hit >= 3)
        or (core_dark >= 0.42 and diag_sectors_hit >= 2 and left_mid_strike >= 0.12)
        or (core_dark >= 0.30 and diag_sectors_hit == 4)
    ):
        state = "crossed"
        mark_style = "crossed"
        strength = min(1.0, 0.5 * core_dark + 0.125 * diag_sectors_hit)
    elif core_dark >= 0.42 and (halo_dark < 0.16 or ring_sectors_hit <= 3):
        state = "marked"
        mark_style = "filled"
        strength = min(1.0, max(0.35, (core_dark - 0.15) / 0.70))
    elif halo_dark >= 0.10 and ring_sectors_hit >= 4 and core_dark < 0.42:
        state = "marked"
        mark_style = "circled"
        strength = min(1.0, 0.45 + halo_dark * 1.6)
    elif (core_dark >= 0.22 and halo_dark >= 0.02 and ring_sectors_hit >= 1) or (
        halo_dark >= 0.055 and core_dark >= 0.18 and ring_sectors_hit <= 3
    ):
        state = "marked"
        mark_style = "ticked"
        strength = min(1.0, 0.40 + core_dark * 0.9 + halo_dark * 1.5)
    elif (core_mid_only >= 0.20 and core_faint >= 0.36) or (halo_faint >= 0.12 and core_dark < 0.30):
        state = "faint"
        mark_style = "faint"
        strength = min(1.0, max(core_mid_only, halo_faint) * 1.2)
    else:
        state = "unmarked"
        mark_style = "none"
        strength = max(0.0, min(1.0, max(core_dark - 0.18, halo_dark)))

    return OptionAnalysis(
        option=option,
        bbox=option_bbox,
        state=state,
        mark_style=mark_style,
        strength=round(float(strength), 4),
        core_dark=round(core_dark, 4),
        core_faint=round(core_faint, 4),
        halo_dark=round(halo_dark, 4),
        diag_sectors_hit=diag_sectors_hit,
    )


# Detect selected option, ambiguity status, bounding boxes, and confidence for one MCQ region.
def detect_mcq_mark(
    image: Image.Image | np.ndarray | str | Path,
    region: Region,
    options: Sequence[str] = DEFAULT_OPTIONS,
) -> McqMark:
    bgr = _load_bgr(image)
    crop, ox, oy = _crop_region(bgr, region.bbox)
    gray_crop = _to_gray(crop)
    circles_by_opt, option_boxes = locate_mcq_options(bgr, region, options=options)

    analyses: list[OptionAnalysis] = []
    for opt in options:
        cx, cy, cr = circles_by_opt[opt]
        analyses.append(analyze_option_mark(gray_crop, opt, cx, cy, cr, option_boxes[opt]))

    marked = sorted([a for a in analyses if a.state == "marked"], key=lambda a: a.strength, reverse=True)
    faint = sorted([a for a in analyses if a.state == "faint"], key=lambda a: a.strength, reverse=True)
    crossed = sorted([a for a in analyses if a.state == "crossed"], key=lambda a: a.strength, reverse=True)

    selected: str | None
    status: Literal["ok", "multiple", "crossed", "faint", "blank"]
    out_bbox: BBox
    confidence: float

    if len(marked) >= 2 or (len(marked) == 0 and len(faint) >= 2):
        count = len(marked) if marked else len(faint)
        selected = None
        status = "multiple"
        out_bbox = region.bbox
        confidence = round(max(0.15, 0.42 - 0.05 * count), 4)
    elif len(marked) == 1:
        winner = marked[0]
        selected = winner.option
        out_bbox = winner.bbox
        if crossed:
            status = "crossed"
            confidence = round(min(0.88, max(0.65, 0.70 + 0.18 * winner.strength)), 4)
        else:
            status = "ok"
            confidence = round(min(0.99, max(0.82, 0.84 + 0.15 * winner.strength)), 4)
    elif len(faint) == 1:
        winner = faint[0]
        selected = winner.option
        out_bbox = winner.bbox
        status = "crossed" if crossed else "faint"
        confidence = round(min(0.68, max(0.45, 0.48 + 0.20 * winner.strength)), 4)
    elif crossed:
        selected = None
        status = "crossed"
        out_bbox = crossed[0].bbox
        confidence = 0.35
    else:
        selected = None
        status = "blank"
        out_bbox = region.bbox
        max_noise = max((a.strength for a in analyses), default=0.0)
        confidence = round(max(0.78, min(0.98, 0.96 - max_noise)), 4)

    return McqMark(
        region_id=region.region_id,
        question_id=region.question_id,
        selected=selected,
        bbox=out_bbox,
        confidence=confidence,
        status=status,
        option_boxes=option_boxes,
    )


# Run multiple-choice mark detection across all MCQ regions on a preprocessed page.
def detect_page_mcq_marks(
    page: Page,
    regions: Sequence[Region],
    options: Sequence[str] = DEFAULT_OPTIONS,
) -> list[McqMark]:
    bgr = _load_bgr(page.image_path)
    marks: list[McqMark] = []
    for region in regions:
        if region.kind != "mcq":
            continue
        marks.append(detect_mcq_mark(bgr, region, options=options))
    return marks
