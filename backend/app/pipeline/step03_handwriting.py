from pathlib import Path
from typing import Protocol, Sequence
import math
import numpy as np
from PIL import Image

from app.pipeline.step01_schemas import BBox, Page, Region, Word, WordAlternative


# Protocol for word bounding-box detectors operating on a cropped region image.
class WordDetector(Protocol):
    def detect(self, crop: Image.Image) -> list[BBox]: ...


# Protocol for word-level recognizers returning candidate text and confidence pairs.
class WordRecognizer(Protocol):
    def recognize(self, word_crop: Image.Image, top_k: int = 3) -> list[WordAlternative]: ...


# Detect word boxes inside a region crop using docTR db_resnet50.
class DocTrWordDetector:
    def __init__(self, arch: str = "db_resnet50") -> None:
        self.arch = arch
        self._predictor = None

    # Lazily load the docTR detection model on first inference call.
    def _load(self):
        if self._predictor is None:
            from doctr.models import detection_predictor
            self._predictor = detection_predictor(arch=self.arch, pretrained=True)
        return self._predictor

    # Run word detection and return pixel boxes relative to the crop.
    def detect(self, crop: Image.Image) -> list[BBox]:
        predictor = self._load()
        arr = np.asarray(crop.convert("RGB"))
        height, width = arr.shape[:2]
        result = predictor([arr])
        boxes: list[BBox] = []
        raw_boxes = result[0]["words"] if isinstance(result[0], dict) else result[0]
        for box in raw_boxes:
            x1, y1, x2, y2 = [float(v) for v in box[:4]]
            # Convert normalized [0, 1] docTR geometry into pixel coordinates.
            px = max(0.0, x1 * width)
            py = max(0.0, y1 * height)
            pw = max(1.0, (x2 - x1) * width)
            ph = max(1.0, (y2 - y1) * height)
            boxes.append(BBox(x=px, y=py, w=pw, h=ph))
        return boxes


# Lightweight OpenCV contour fallback detector used when python-doctr is unavailable.
class OpenCvWordDetector:
    def __init__(self, min_area: int = 40) -> None:
        self.min_area = min_area

    # Segment ink blobs into approximate word bounding boxes via morphological dilation.
    def detect(self, crop: Image.Image) -> list[BBox]:
        import cv2
        gray = np.asarray(crop.convert("L"))
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 3))
        dilated = cv2.dilate(binary, kernel, iterations=1)
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[BBox] = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if w * h >= self.min_area:
                boxes.append(BBox(x=float(x), y=float(y), w=float(w), h=float(h)))
        return boxes


# Recognize handwritten word crops with TrOCR and extract beam-search confidences.
class TrOcrWordRecognizer:
    def __init__(self, model_name: str = "microsoft/trocr-base-handwritten", device: str | None = None) -> None:
        self.model_name = model_name
        self.device = device
        self._processor = None
        self._model = None

    # Lazily load the Hugging Face TrOCR processor and vision-encoder-decoder model.
    def _load(self):
        if self._processor is None or self._model is None:
            import torch
            from transformers import TrOCRProcessor, VisionEncoderDecoderModel
            self._processor = TrOCRProcessor.from_pretrained(self.model_name)
            self._model = VisionEncoderDecoderModel.from_pretrained(self.model_name)
            target_device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
            self._model.to(target_device)
            self._model.eval()
        return self._processor, self._model

    # Decode top-k word hypotheses with mean token probability as confidence.
    def recognize(self, word_crop: Image.Image, top_k: int = 3) -> list[WordAlternative]:
        import torch
        processor, model = self._load()
        device = next(model.parameters()).device
        pixel_values = processor(images=word_crop.convert("RGB"), return_tensors="pt").pixel_values.to(device)
        num_beams = max(1, top_k)
        with torch.no_grad():
            outputs = model.generate(
                pixel_values,
                max_new_tokens=32,
                num_beams=num_beams,
                num_return_sequences=num_beams,
                return_dict_in_generate=True,
                output_scores=True,
            )
        texts = processor.batch_decode(outputs.sequences, skip_special_tokens=True)
        # Convert sequence log-probabilities into [0, 1] confidence scores.
        seq_scores = getattr(outputs, "sequences_scores", None)
        alternatives: list[WordAlternative] = []
        seen: set[str] = set()
        for idx, raw_text in enumerate(texts):
            text = raw_text.strip()
            if not text or text in seen:
                continue
            seen.add(text)
            if seq_scores is not None:
                prob = math.exp(float(seq_scores[idx].item()))
                conf = max(0.0, min(1.0, round(prob, 4)))
            else:
                conf = 0.5
            alternatives.append(WordAlternative(text=text, confidence=conf))
        return alternatives or [WordAlternative(text="", confidence=0.0)]


# Create the default word detector, preferring docTR with an OpenCV fallback.
def build_default_detector() -> WordDetector:
    try:
        import doctr  # noqa: F401
        return DocTrWordDetector()
    except ImportError:
        return OpenCvWordDetector()


# Crop a bounding box from an image safely clamped within image bounds.
def crop_bbox(image: Image.Image, bbox: BBox, pad: int = 0) -> Image.Image:
    x1 = max(0, int(math.floor(bbox.x)) - pad)
    y1 = max(0, int(math.floor(bbox.y)) - pad)
    x2 = min(image.width, int(math.ceil(bbox.x + bbox.w)) + pad)
    y2 = min(image.height, int(math.ceil(bbox.y + bbox.h)) + pad)
    if x2 <= x1 or y2 <= y1:
        return image.crop((0, 0, min(1, image.width), min(1, image.height)))
    return image.crop((x1, y1, x2, y2))


# Sort words into reading order by clustering lines on y-center then sorting x left-to-right.
def sort_words_reading_order(words: Sequence[Word]) -> list[Word]:
    if not words:
        return []
    heights = sorted(w.bbox.h for w in words)
    median_h = heights[len(heights) // 2] or 1.0
    line_tol = max(4.0, 0.5 * median_h)
    ordered = sorted(words, key=lambda w: w.bbox.y + w.bbox.h / 2.0)
    lines: list[list[Word]] = []
    line_centers: list[float] = []
    for word in ordered:
        cy = word.bbox.y + word.bbox.h / 2.0
        if not lines or abs(cy - line_centers[-1]) > line_tol:
            lines.append([word])
            line_centers.append(cy)
        else:
            lines[-1].append(word)
            line_centers[-1] = sum(w.bbox.y + w.bbox.h / 2.0 for w in lines[-1]) / len(lines[-1])
    sorted_words: list[Word] = []
    for line in lines:
        sorted_words.extend(sorted(line, key=lambda w: w.bbox.x))
    return sorted_words


# Join ordered words into a plain transcript, optionally marking uncertain words with [word?].
def build_transcript(words: Sequence[Word], low_conf_threshold: float | None = None) -> str:
    tokens: list[str] = []
    for word in words:
        text = word.text.strip()
        if not text:
            continue
        if low_conf_threshold is not None and word.confidence < low_conf_threshold:
            tokens.append(f"[{text}?]")
        else:
            tokens.append(text)
    return " ".join(tokens)


# Run word detection and handwriting recognition on one written-answer region.
def transcribe_region(
    image: Image.Image | str | Path,
    region: Region,
    detector: WordDetector | None = None,
    recognizer: WordRecognizer | None = None,
    top_k: int = 3,
    word_pad: int = 2,
) -> tuple[list[Word], str]:
    pil_img = Image.open(image).convert("RGB") if isinstance(image, (str, Path)) else image.convert("RGB")
    active_detector = detector or build_default_detector()
    active_recognizer = recognizer or TrOcrWordRecognizer()
    region_crop = crop_bbox(pil_img, region.bbox)
    local_boxes = active_detector.detect(region_crop)
    raw_words: list[Word] = []
    for idx, box in enumerate(local_boxes):
        word_crop = crop_bbox(region_crop, box, pad=word_pad)
        alts = active_recognizer.recognize(word_crop, top_k=top_k)
        best = alts[0] if alts else WordAlternative(text="", confidence=0.0)
        page_box = BBox(
            x=round(region.bbox.x + box.x, 2),
            y=round(region.bbox.y + box.y, 2),
            w=round(box.w, 2),
            h=round(box.h, 2),
        )
        raw_words.append(
            Word(
                word_id=f"{region.region_id}_w{idx + 1}",
                region_id=region.region_id,
                text=best.text,
                bbox=page_box,
                confidence=best.confidence,
                alternatives=alts,
            )
        )
    ordered_words = sort_words_reading_order(raw_words)
    # Re-index word_ids in reading order so downstream modules have stable sequential IDs.
    final_words = [
        word.model_copy(update={"word_id": f"{region.region_id}_w{i}"})
        for i, word in enumerate(ordered_words, start=1)
    ]
    return final_words, build_transcript(final_words)


# Run handwriting recognition across all written-answer regions on a page.
def transcribe_page(
    page: Page,
    regions: Sequence[Region],
    detector: WordDetector | None = None,
    recognizer: WordRecognizer | None = None,
    top_k: int = 3,
) -> dict[str, tuple[list[Word], str]]:
    pil_img = Image.open(page.image_path).convert("RGB")
    active_detector = detector or build_default_detector()
    active_recognizer = recognizer or TrOcrWordRecognizer()
    results: dict[str, tuple[list[Word], str]] = {}
    for region in regions:
        if region.kind != "written":
            continue
        results[region.region_id] = transcribe_region(
            pil_img,
            region,
            detector=active_detector,
            recognizer=active_recognizer,
            top_k=top_k,
        )
    return results
