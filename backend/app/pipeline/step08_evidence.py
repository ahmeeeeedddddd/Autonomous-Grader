import re
from difflib import SequenceMatcher
from typing import Sequence

from app.pipeline.step01_schemas import AnswerResult, BBox, EvidenceBox, McqMark, Word

try:
    from rapidfuzz import fuzz as _rapidfuzz
except ImportError:
    _rapidfuzz = None


# Normalize text by removing uncertainty brackets, punctuation, and extra spaces.
def _clean_text(text: str) -> str:
    cleaned = re.sub(r"[\[\]\?]", "", text.lower())
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    return " ".join(cleaned.split())


# Compute a 0-100 fuzzy similarity score between two cleaned strings.
def _fuzzy_score(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if _rapidfuzz is not None:
        return float(_rapidfuzz.ratio(a, b))
    return round(SequenceMatcher(None, a, b).ratio() * 100.0, 2)


# Convert a pixel bounding box into page-percentage coordinates clamped to [0, 100].
def bbox_to_percent(bbox: BBox, page_width: int, page_height: int) -> tuple[float, float, float, float]:
    if page_width <= 0 or page_height <= 0:
        raise ValueError("page_width and page_height must be positive")
    x = max(0.0, min(100.0, (bbox.x / page_width) * 100.0))
    y = max(0.0, min(100.0, (bbox.y / page_height) * 100.0))
    w = max(0.0, min(100.0 - x, (bbox.w / page_width) * 100.0))
    h = max(0.0, min(100.0 - y, (bbox.h / page_height) * 100.0))
    return round(x, 2), round(y, 2), round(w, 2), round(h, 2)


# Compute the tight enclosing pixel bounding box around a non-empty list of words.
def _union_bbox(words: Sequence[Word]) -> BBox:
    x1 = min(w.bbox.x for w in words)
    y1 = min(w.bbox.y for w in words)
    x2 = max(w.bbox.x + w.bbox.w for w in words)
    y2 = max(w.bbox.y + w.bbox.h for w in words)
    return BBox(x=x1, y=y1, w=max(0.0, x2 - x1), h=max(0.0, y2 - y1))


# Split a matched sequence of words into per-line groups so multi-line quotes stay clean.
def _group_words_by_line(words: Sequence[Word]) -> list[list[Word]]:
    if not words:
        return []
    heights = sorted(w.bbox.h for w in words)
    median_h = heights[len(heights) // 2] or 1.0
    line_tol = max(4.0, 0.6 * median_h)
    lines: list[list[Word]] = []
    line_cy: list[float] = []
    for word in words:
        cy = word.bbox.y + word.bbox.h / 2.0
        if not lines or abs(cy - line_cy[-1]) > line_tol:
            lines.append([word])
            line_cy.append(cy)
        else:
            lines[-1].append(word)
            line_cy[-1] = sum(w.bbox.y + w.bbox.h / 2.0 for w in lines[-1]) / len(lines[-1])
    return lines


# Locate the best contiguous span of recognized words matching a quoted evidence phrase.
def match_quote_to_words(
    quote: str,
    words: Sequence[Word],
    min_score: float = 70.0,
) -> list[Word]:
    target = _clean_text(quote)
    if not target or not words:
        return []
    cleaned_words = [_clean_text(w.text) for w in words]
    target_len = len(target.split())
    min_win = max(1, target_len - 1)
    max_win = min(len(words), target_len + 2)
    best_score = 0.0
    best_span: tuple[int, int] | None = None
    for win in range(min_win, max_win + 1):
        for start in range(0, len(words) - win + 1):
            candidate = " ".join(tok for tok in cleaned_words[start : start + win] if tok)
            score = _fuzzy_score(target, candidate)
            if score > best_score:
                best_score = score
                best_span = (start, start + win)
    if best_span is None or best_score < min_score:
        return []
    return list(words[best_span[0] : best_span[1]])


# Map graded written-answer criteria and quotes onto percentage-coordinate UI highlight boxes.
def highlight_written_evidence(
    result: AnswerResult,
    words: Sequence[Word],
    page_width: int,
    page_height: int,
    min_match_score: float = 70.0,
) -> list[EvidenceBox]:
    boxes: list[EvidenceBox] = []
    counter = 1
    for score in result.scores:
        kind = "earned" if score.earned > 0 else "missed"
        for quote in score.evidence_quotes:
            matched = match_quote_to_words(quote, words, min_score=min_match_score)
            if not matched:
                continue
            for line_words in _group_words_by_line(matched):
                merged = _union_bbox(line_words)
                x, y, w, h = bbox_to_percent(merged, page_width, page_height)
                boxes.append(
                    EvidenceBox(
                        box_id=f"b{counter}",
                        criterion_id=score.criterion_id,
                        kind=kind,
                        x=x,
                        y=y,
                        w=w,
                        h=h,
                        text=" ".join(word.text for word in line_words),
                    )
                )
                counter += 1
    return boxes


# Map a graded multiple-choice mark onto an earned (green) or missed (red) UI highlight box.
def highlight_mcq_evidence(
    result: AnswerResult,
    mark: McqMark,
    page_width: int,
    page_height: int,
    region_bbox: BBox | None = None,
) -> list[EvidenceBox]:
    if not result.scores:
        return []
    score = result.scores[0]
    kind = "earned" if score.earned > 0 else "missed"
    if mark.status == "blank" or not mark.selected:
        target_bbox = region_bbox or mark.bbox
        label = "No option selected"
        kind = "missed"
    else:
        opt = mark.selected.strip().upper()
        target_bbox = mark.option_boxes.get(opt, mark.bbox)
        label = f"Option {opt} ({mark.status})"
    x, y, w, h = bbox_to_percent(target_bbox, page_width, page_height)
    return [
        EvidenceBox(
            box_id="b1",
            criterion_id=score.criterion_id,
            kind=kind,
            x=x,
            y=y,
            w=w,
            h=h,
            text=label,
        )
    ]


# Produce UI highlight boxes for either a written or multiple-choice graded answer.
def build_evidence_boxes(
    result: AnswerResult,
    page_width: int,
    page_height: int,
    words: Sequence[Word] | None = None,
    mcq_mark: McqMark | None = None,
    region_bbox: BBox | None = None,
    min_match_score: float = 70.0,
) -> list[EvidenceBox]:
    if result.kind == "mcq":
        if mcq_mark is None:
            raise ValueError("mcq_mark is required to highlight a multiple-choice answer")
        return highlight_mcq_evidence(result, mcq_mark, page_width, page_height, region_bbox=region_bbox)
    return highlight_written_evidence(
        result,
        words or [],
        page_width,
        page_height,
        min_match_score=min_match_score,
    )
