from typing import Literal, Optional
from pydantic import BaseModel, Field


# Axis-aligned bounding box in pixel coordinates on the page image.
class BBox(BaseModel):
    x: float = Field(..., ge=0)
    y: float = Field(..., ge=0)
    w: float = Field(..., ge=0)
    h: float = Field(..., ge=0)


# Scanned or photographed exam page with anonymized student reference.
class Page(BaseModel):
    page_id: str
    exam_id: str
    student_ref: str
    image_path: str
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)
    quality_ok: bool = True
    quality_warnings: list[str] = Field(default_factory=list)


# Segmented area on a page corresponding to a written answer, MCQ, or name box.
class Region(BaseModel):
    region_id: str
    page_id: str
    question_id: str
    kind: Literal["written", "mcq", "name"]
    bbox: BBox


# Candidate transcription for a single word with its confidence score.
class WordAlternative(BaseModel):
    text: str
    confidence: float = Field(..., ge=0.0, le=1.0)


# Recognized handwritten word with page-space box, confidence, and beam alternatives.
class Word(BaseModel):
    word_id: str
    region_id: str
    text: str
    bbox: BBox
    confidence: float = Field(..., ge=0.0, le=1.0)
    alternatives: list[WordAlternative] = Field(default_factory=list)


# Detected multiple-choice mark with option bounding box and ambiguity status.
class McqMark(BaseModel):
    region_id: str
    question_id: str
    selected: Optional[str] = None
    bbox: BBox
    confidence: float = Field(..., ge=0.0, le=1.0)
    status: Literal["ok", "multiple", "crossed", "faint", "blank"] = "ok"
    option_boxes: dict[str, BBox] = Field(default_factory=dict)


# Single grading criterion tied to a question, point value, and topic tag.
class Criterion(BaseModel):
    criterion_id: str
    question_id: str
    label: str
    points: float = Field(..., gt=0)
    topic: str


# Multiple-choice answer key entry with explicit professor confirmation flag.
class McqKey(BaseModel):
    question_id: str
    key: str
    confirmed: bool = False


# Exam question definition combining rubric criteria and optional MCQ key.
class Question(BaseModel):
    question_id: str
    kind: Literal["written", "mcq"]
    text: str
    topic: str
    criteria: list[Criterion] = Field(default_factory=list)
    mc_key: Optional[McqKey] = None


# Awarded score, justification, confidence, and quoted evidence for one criterion.
class CriterionScore(BaseModel):
    criterion_id: str
    label: str
    earned: float = Field(..., ge=0.0)
    possible: float = Field(..., gt=0.0)
    justification: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence_quotes: list[str] = Field(default_factory=list)


# Complete graded result for one student answer across all criteria.
class AnswerResult(BaseModel):
    answer_id: str
    exam_id: str
    question_id: str
    student_ref: str
    kind: Literal["written", "mcq"]
    transcript: str
    scores: list[CriterionScore] = Field(default_factory=list)
    total: float = Field(..., ge=0.0)
    possible: float = Field(..., ge=0.0)
    graded: bool = True


# Highlight overlay rectangle in page percentages matching the frontend BoundingBox schema.
class EvidenceBox(BaseModel):
    box_id: str
    criterion_id: str
    kind: Literal["earned", "missed"]
    x: float = Field(..., ge=0.0, le=100.0)
    y: float = Field(..., ge=0.0, le=100.0)
    w: float = Field(..., ge=0.0, le=100.0)
    h: float = Field(..., ge=0.0, le=100.0)
    text: str


# Side-by-side comparison of one criterion before and after appeal re-evaluation.
class CriterionComparison(BaseModel):
    criterion_id: str
    label: str
    original_earned: float = Field(..., ge=0.0)
    reevaluated_earned: float = Field(..., ge=0.0)
    possible: float = Field(..., gt=0.0)
    delta: float
    original_justification: str
    reevaluated_justification: str


# Output of the appeal re-evaluation workflow including verdict and evidence boxes.
class AppealResult(BaseModel):
    appeal_id: str
    answer_id: str
    original: float = Field(..., ge=0.0)
    reevaluated: float = Field(..., ge=0.0)
    possible: float = Field(..., ge=0.0)
    status: Literal["stable", "changed"]
    justification: str
    evidence_boxes: list[EvidenceBox] = Field(default_factory=list)
    comparison: list[CriterionComparison] = Field(default_factory=list)
    requires_professor_review: bool = True


# Ground-truth annotation for a single question on a dataset exam sheet.
class GroundTruthQuestion(BaseModel):
    question_id: str
    kind: Literal["written", "mcq"]
    region_bbox: BBox
    reference_transcript: Optional[str] = None
    reference_words: list[Word] = Field(default_factory=list)
    selected_option: Optional[str] = None
    mcq_case: Literal["ok", "multiple", "crossed", "faint", "blank"] = "ok"
    human_scores: dict[str, float] = Field(default_factory=dict)


# Ground-truth annotation record for one exam sheet in the evaluation dataset.
class GroundTruthSheet(BaseModel):
    sheet_id: str
    exam_id: str
    student_ref: str
    image_path: str
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)
    questions: list[GroundTruthQuestion] = Field(default_factory=list)
