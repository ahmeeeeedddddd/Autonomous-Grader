"""Offline stand-ins for the local model and handwriting recognition.

Used by the developer tests and by `GRADEASSIST_FAKE_MODELS=1` so the whole app can be demoed or
UI-tested on a machine without Ollama or torch. They are deliberately simple and are NOT used to
produce any reported evaluation number.
"""

import json
import re
from pathlib import Path
from typing import Any, Sequence

from PIL import Image

from app.pipeline.step01_schemas import BBox, GroundTruthSheet, Page, Region, Word, WordAlternative

_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "names", "name", "correct", "point", "points",
    "pts", "describes", "explains", "mentions", "states", "gives", "role", "cell's", "answer", "about",
}
_SYNONYMS = {
    "bursting": ["burst", "lysis", "bursting", "rupture"],
    "support": ["support", "structure", "structural", "rigid", "shape"],
    "protection": ["protect", "protection"],
    "shrinks": ["shrink", "shrinks", "plasmolysis", "shrivel"],
    "plasmolysis": ["plasmolysis", "shrink", "shrinks"],
    "direction": ["out", "leaves", "outward", "moves out"],
    "amino": ["amino", "polypeptide", "peptide", "trna"],
    "mrna": ["mrna", "messenger"],
}
_CRITERION_RE = re.compile(r"- id: (?P<id>\S+) \| label: (?P<label>.+?) \| max_points: (?P<pts>[\d.]+)")
_ANSWER_RE = re.compile(r"<STUDENT_ANSWER>\n?(?P<text>.*?)\n?</STUDENT_ANSWER>", re.S)
_OPTION_RE = re.compile(r"\(([A-E])\)\s*([^()]+?)(?=\s*\([A-E]\)|$)")
_MCQ_FACTS = {"atp": "mitochondria", "enters and leaves": "plasma membrane", "regulates": "plasma membrane"}


# Lower-case, strip [word?] markers and punctuation.
def _clean(text: str) -> str:
    text = re.sub(r"\[([^\]]*?)\?\]", r"\1", text.lower())
    return re.sub(r"[^a-z0-9\s]", " ", text)


# Content keywords of a criterion label (with a small synonym list for the BIO 101 rubric).
def _keywords(label: str) -> list[list[str]]:
    words = [w for w in _clean(label).split() if len(w) >= 4 and w not in _STOPWORDS]
    return [_SYNONYMS.get(w, [w]) for w in words]


# Deterministic keyword grader that answers the same JSON schemas as the local model.
class FakeKeywordLlm:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    # Mimic chat_json(prompt, schema, ...) for grading and MCQ-key suggestion; refuse anything else.
    def __call__(self, prompt: str, schema: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"prompt": prompt, "schema": schema, **kwargs})
        props = schema.get("properties", {})
        if "scores" in props:
            return self._grade(prompt)
        if "key" in props:
            return self._suggest_key(prompt)
        raise ValueError("Fake model only supports grading and answer-key suggestion")

    # Award each criterion by the share of its keywords found in the student answer.
    def _grade(self, prompt: str) -> dict[str, Any]:
        match = _ANSWER_RE.search(prompt)
        answer = match.group("text") if match else ""
        clean_answer = _clean(answer)
        uncertain = bool(re.search(r"\[[^\]]*\?\]", answer))
        scores = []
        for crit in _CRITERION_RE.finditer(prompt):
            pts = float(crit.group("pts"))
            groups = _keywords(crit.group("label")) or [[crit.group("label").lower()]]
            hits = [next((s for s in syns if s in clean_answer), None) for syns in groups]
            found = [h for h in hits if h]
            ratio = len(found) / len(groups)
            earned = pts if ratio >= 0.5 else (round(pts / 2 * 2) / 2 if found else 0.0)
            quotes = []
            for hit in found[:2]:
                pos = answer.lower().find(hit.split()[0])
                if pos >= 0:
                    end = answer.find(" ", pos + len(hit))
                    quotes.append(answer[pos: end if end > 0 else len(answer)].strip(" .,;[]?"))
            scores.append({
                "criterion_id": crit.group("id"),
                "earned": earned,
                "justification": (
                    f"Mentions {', '.join(found)}." if found else "The answer does not address this criterion."
                ),
                "confidence": 0.55 if uncertain else 0.85,
                "evidence_quotes": [q for q in quotes if q],
            })
        return {"scores": scores}

    # Suggest an MCQ key from a tiny fact list, defaulting to option A.
    def _suggest_key(self, prompt: str) -> dict[str, Any]:
        options = {letter: text.strip().lower() for letter, text in _OPTION_RE.findall(prompt)}
        lowered = prompt.lower()
        for cue, answer in _MCQ_FACTS.items():
            if cue in lowered:
                for letter, text in options.items():
                    if answer in text:
                        return {"key": letter, "confidence": 0.7, "rationale": f"{text.title()} matches the question."}
        return {"key": "A", "confidence": 0.3, "rationale": "Fake model default suggestion."}


# Reads written answers from ground-truth sheets instead of running handwriting recognition.
class GroundTruthTranscriber:
    def __init__(self, ground_truth_dirs: Sequence[Path]) -> None:
        self.sheets: dict[str, GroundTruthSheet] = {}
        for directory in ground_truth_dirs:
            if not Path(directory).is_dir():
                continue
            for path in sorted(Path(directory).glob("*.json")):
                try:
                    sheet = GroundTruthSheet.model_validate(json.loads(path.read_text(encoding="utf-8")))
                except Exception:
                    continue
                self.sheets[Path(sheet.image_path).name.lower()] = sheet

    # Lay a transcript out as evenly spaced word boxes inside the region (approximate positions).
    @staticmethod
    def _layout(text: str, region: Region) -> list[Word]:
        words: list[Word] = []
        line_h, char_w, pad = 40.0, 13.0, 12.0
        x, y = region.bbox.x + pad, region.bbox.y + pad
        right = region.bbox.x + region.bbox.w - pad
        for idx, token in enumerate(text.split(), start=1):
            width = max(char_w * 2, char_w * len(token))
            if x + width > right and x > region.bbox.x + pad:
                x, y = region.bbox.x + pad, y + line_h
            words.append(Word(
                word_id=f"{region.region_id}_w{idx}",
                region_id=region.region_id,
                text=token,
                bbox=BBox(x=round(x, 2), y=round(y, 2), w=round(width, 2), h=line_h - 8),
                confidence=0.95,
                alternatives=[WordAlternative(text=token, confidence=0.95)],
            ))
            x += width + char_w
        return words

    # Return the reference words for this page and question, or an empty answer if unknown.
    def __call__(self, page: Page, region: Region, image: Image.Image, source_name: str) -> tuple[list[Word], str]:
        sheet = self.sheets.get(Path(source_name).name.lower())
        if sheet is None:
            return [], ""
        gt = next((q for q in sheet.questions if q.question_id == region.question_id), None)
        if gt is None:
            return [], ""
        if gt.reference_words:
            words = [
                w.model_copy(update={"word_id": f"{region.region_id}_w{i}", "region_id": region.region_id})
                for i, w in enumerate(gt.reference_words, start=1)
            ]
        else:
            words = self._layout(gt.reference_transcript or "", region)
        return words, " ".join(w.text for w in words)


# Build an offline runtime: fake keyword grader + ground-truth "handwriting recognition".
def build_fake_runtime(ground_truth_dirs: Sequence[Path], run_sensitivity: bool = True, low_conf_threshold: float = 0.65):
    from app.services.runtime import PipelineRuntime

    fake_models = ["fake-keyword-grader"]
    return PipelineRuntime(
        llm_fn=FakeKeywordLlm(),
        transcribe=GroundTruthTranscriber(ground_truth_dirs),
        llm_available=lambda: True,
        list_models=lambda: list(fake_models),
        status=lambda model: {
            "connected": True,
            "baseUrl": "offline (fake models)",
            "model": model,
            "modelAvailable": model in fake_models,
            "version": "fake",
            "error": None if model in fake_models else f"Model '{model}' is not available in fake mode",
        },
        run_sensitivity=run_sensitivity,
        low_conf_threshold=low_conf_threshold,
        name="fake",
    )
