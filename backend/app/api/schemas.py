"""Response and request models mirroring frontend/src/api/types.ts and docs/API_CONTRACT.md.

Field names are camelCase on purpose: they are the exact JSON keys the frontend reads.
"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ExamStatus = Literal["processing", "review", "completed"]
StudentStatus = Literal["graded", "grading", "queued", "review"]
FlagReason = Literal[
    "Unclear handwriting",
    "Ambiguous mark",
    "Grade depends on unclear word",
    "Possible instruction in answer",
]
AppealStatus = Literal["open", "stable", "changed"]
JobStatus = Literal["queued", "running", "done", "failed"]


# Base model that rejects unknown request fields only where we choose to; responses stay strict.
class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Exam(ApiModel):
    id: str
    title: str
    course: str
    date: str
    status: ExamStatus
    students: int
    graded: int
    needsReview: int
    appeals: int
    maxScore: float = 0
    latestJobId: Optional[str] = None


class Student(ApiModel):
    id: str
    code: str
    name: str
    status: StudentStatus
    score: Optional[float] = None
    possible: float = 0


class Criterion(ApiModel):
    id: str
    label: str
    earned: float
    possible: float
    justification: str
    confidence: float


class BoundingBox(ApiModel):
    id: str
    x: float
    y: float
    w: float
    h: float
    kind: Literal["earned", "missed"]
    criterionId: str
    text: str


class SensitivityOption(ApiModel):
    reading: str
    score: str


class AnswerSensitivity(ApiModel):
    word: str
    options: list[SensitivityOption]


class AnswerDetail(ApiModel):
    id: str
    examId: str
    studentId: str
    question: str
    questionText: str
    type: Literal["written", "mc"]
    reasons: list[FlagReason]
    priority: int
    transcript: str
    criteria: list[Criterion]
    boxes: list[BoundingBox]
    sensitivity: Optional[AnswerSensitivity] = None
    injection: Optional[str] = None
    pageImageUrl: Optional[str] = None
    studentCode: str = ""
    reviewed: bool = False


class AppealComparisonRow(ApiModel):
    criterionId: str
    label: str
    original: float
    reevaluated: float
    possible: float
    delta: float
    originalJustification: str
    reevaluatedJustification: str


class AppealItem(ApiModel):
    id: str
    answerId: str
    studentId: str
    question: str
    reason: str
    original: float
    possible: float
    reevaluated: Optional[float] = None
    status: AppealStatus
    justification: Optional[str] = None
    comparison: Optional[list[AppealComparisonRow]] = None
    decision: Optional[Literal["accepted", "rejected"]] = None


class ReevaluateAppealResponse(ApiModel):
    appealId: str
    original: float
    reevaluated: float
    status: AppealStatus
    justification: Optional[str] = None
    comparison: list[AppealComparisonRow] = Field(default_factory=list)


class AnalyticsTopic(ApiModel):
    topic: str
    score: float


class AnalyticsMisconception(ApiModel):
    pct: float
    text: str


class AnalyticsMcOption(ApiModel):
    q: str
    option: str
    pct: float


class ClassAnalytics(ApiModel):
    topics: list[AnalyticsTopic]
    misconceptions: list[AnalyticsMisconception]
    mcWrong: list[AnalyticsMcOption]
    summary: str


class UploadPageResult(ApiModel):
    studentId: int
    fileName: str
    pageId: str
    qualityOk: bool
    warnings: list[str]


class UploadExamResponse(ApiModel):
    examId: str
    status: ExamStatus
    pages: Optional[list[UploadPageResult]] = None


class UploadSubmission(BaseModel):
    studentId: int
    fileNames: list[str] = Field(default_factory=list)
    name: Optional[str] = None


class UploadExamPayload(BaseModel):
    title: str = Field(..., min_length=1)
    course: Optional[str] = None
    submissions: list[UploadSubmission] = Field(default_factory=list)


class RubricParsedRow(BaseModel):
    q: str
    topic: str
    items: list[tuple[str, float]]


class MultipleChoiceKey(BaseModel):
    q: str
    key: str
    confirmed: bool


class SaveRubricPayload(BaseModel):
    examId: Optional[str] = None
    rawCriteria: str
    parsedRows: list[RubricParsedRow] = Field(default_factory=list)
    mcKeys: Optional[list[MultipleChoiceKey]] = None


class McQuestionPreview(ApiModel):
    q: str
    topic: str
    points: float
    text: str


class ParseRubricRequest(BaseModel):
    rawCriteria: str
    examId: Optional[str] = None


class ParseRubricResponse(ApiModel):
    parsedRows: list[RubricParsedRow]
    mcQuestions: list[McQuestionPreview]


class AnswerKeyResponse(ApiModel):
    mcKeys: list[MultipleChoiceKey]


class KeySuggestion(ApiModel):
    q: str
    key: str
    confidence: float
    rationale: str


class SuggestKeysRequest(BaseModel):
    rawCriteria: Optional[str] = None


class SuggestKeysResponse(ApiModel):
    mcKeys: list[MultipleChoiceKey]
    suggestions: list[KeySuggestion]


class StartGradingResponse(ApiModel):
    jobId: str
    status: JobStatus


class GradingJob(ApiModel):
    id: str
    examId: str
    status: JobStatus
    progress: int
    currentStep: str
    error: Optional[str] = None
    startedAt: Optional[str] = None
    finishedAt: Optional[str] = None


class UpdateAnswerGradePayload(BaseModel):
    answerId: Optional[str] = None
    scores: dict[str, float]
    comment: Optional[str] = None


class SuccessResponse(ApiModel):
    success: bool


class CreateAppealPayload(BaseModel):
    answerId: str
    reason: str = Field(..., min_length=1)


class AppealDecisionPayload(BaseModel):
    accept: bool
    comment: Optional[str] = None


class AppSettings(ApiModel):
    model: str
    anonymous: bool


class AppSettingsUpdate(BaseModel):
    model: Optional[str] = None
    anonymous: Optional[bool] = None


class OllamaStatus(ApiModel):
    connected: bool
    baseUrl: str
    model: str
    modelAvailable: bool
    version: Optional[str] = None
    error: Optional[str] = None


class NextSuggested(ApiModel):
    answerId: Optional[str] = None
    reason: str


class CorrectionQuestionStat(ApiModel):
    question: str
    count: int
    calibrated: bool


class CorrectionStats(ApiModel):
    total: int
    minForCalibration: int
    byQuestion: list[CorrectionQuestionStat]


class Health(ApiModel):
    status: str
