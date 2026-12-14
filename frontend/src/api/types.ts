export type ExamStatus = "processing" | "review" | "completed";
export type StudentStatus = "graded" | "grading" | "queued" | "review";
export type FlagReason =
  | "Unclear handwriting"
  | "Ambiguous mark"
  | "Grade depends on unclear word"
  | "Possible instruction in answer";
export type AppealStatus = "open" | "stable" | "changed";
export type AppealDecision = "accepted" | "rejected";
export type JobStatus = "queued" | "running" | "done" | "failed";
export type ExportFormat = "html" | "json" | "csv";

export interface Exam {
  id: string;
  title: string;
  course: string;
  date: string;
  status: ExamStatus;
  students: number;
  graded: number;
  needsReview: number;
  appeals: number;
  /** Total points available (sum of all question points). `0` until a rubric is saved. */
  maxScore?: number;
  /** Most recent grading job for this exam. */
  latestJobId?: string | null;
}

export interface Student {
  id: string;
  code: string;
  name: string;
  status: StudentStatus;
  score?: number | null;
  /** Same as the exam's `maxScore`. */
  possible?: number;
}

export interface Criterion {
  id: string;
  label: string;
  earned: number;
  possible: number;
  justification: string;
  confidence: number;
}

export interface BoundingBox {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  kind: "earned" | "missed";
  criterionId: string;
  text: string;
}

export interface SensitivityOption {
  reading: string;
  score: string;
}

export interface AnswerSensitivity {
  word: string;
  options: SensitivityOption[];
}

export interface AnswerDetail {
  id: string;
  examId: string;
  studentId: string;
  question: string;
  questionText: string;
  type: "written" | "mc";
  reasons: FlagReason[];
  priority: number;
  transcript: string;
  criteria: Criterion[];
  boxes: BoundingBox[];
  sensitivity?: AnswerSensitivity | null;
  injection?: string | null;
  /** Path (relative to the API base URL) of the name-masked page image. Boxes are % of it. */
  pageImageUrl?: string | null;
  /** Anonymous code, e.g. "Student 014". */
  studentCode?: string;
  /** `true` once the professor saved a grade for it. */
  reviewed?: boolean;
}

// For backwards-compatibility with existing code
export type Answer = AnswerDetail;
export type Box = BoundingBox;

export interface AppealItem {
  id: string;
  answerId: string;
  studentId: string;
  question: string;
  reason: string;
  original: number;
  possible: number;
  reevaluated?: number | null;
  status: AppealStatus;
  /** Verdict summary after re-evaluation. */
  justification?: string | null;
  /** Side-by-side per-criterion comparison after re-evaluation. */
  comparison?: AppealComparisonRow[] | null;
  /** Professor's decision on the re-evaluated grade. */
  decision?: AppealDecision | null;
}
export type Appeal = AppealItem;

export interface AppealComparisonRow {
  criterionId: string;
  label: string;
  original: number;
  reevaluated: number;
  possible: number;
  delta: number;
  originalJustification: string;
  reevaluatedJustification: string;
}

export interface CreateAppealPayload {
  answerId: string;
  reason: string;
}

export interface AppealDecisionPayload {
  accept: boolean;
  comment?: string;
}

export interface AnalyticsTopic {
  topic: string;
  score: number;
}

export interface AnalyticsMisconception {
  pct: number;
  text: string;
}

export interface AnalyticsMcOption {
  q: string;
  option: string;
  pct: number;
}

export interface ClassAnalytics {
  topics: AnalyticsTopic[];
  misconceptions: AnalyticsMisconception[];
  mcWrong: AnalyticsMcOption[];
  summary: string;
}

/** Server-side settings (`GET/PUT /api/v1/settings`). Dark mode stays client-only. */
export interface AppSettings {
  model: string;
  anonymous: boolean;
}

export interface OllamaStatus {
  connected: boolean;
  baseUrl: string;
  model: string;
  modelAvailable: boolean;
  version: string | null;
  error: string | null;
}

export interface UploadSubmission {
  studentId: number;
  fileNames: string[];
  /** Student's real name, kept only in the anonymizer mapping. */
  name?: string;
}

export interface UploadExamPayload {
  title: string;
  course?: string;
  submissions: UploadSubmission[];
}

/** Per-page image quality check returned by the multipart upload. */
export interface UploadedPage {
  studentId: number;
  fileName: string;
  pageId: string;
  qualityOk: boolean;
  warnings: string[];
}

export interface UploadExamResponse {
  examId: string;
  status: ExamStatus;
  /** Only present for the multipart form. */
  pages?: UploadedPage[];
}

export interface RubricParsedRow {
  q: string;
  topic: string;
  items: [string, number][];
}

export interface MultipleChoiceKey {
  q: string;
  key: string;
  confirmed: boolean;
}

export interface SaveRubricPayload {
  examId: string;
  rawCriteria: string;
  parsedRows: RubricParsedRow[];
  mcKeys?: MultipleChoiceKey[];
}

export interface ReevaluateAppealResponse {
  appealId: string;
  original: number;
  reevaluated: number;
  status: AppealStatus;
  justification?: string;
  comparison?: AppealComparisonRow[];
}

export interface UpdateAnswerGradePayload {
  answerId: string;
  scores: Record<string, number>;
  comment?: string;
}

export interface ReviewQueueFilters {
  reason?: string;
  question?: string;
  examId?: string;
  /** Default false: only flagged answers not yet reviewed. */
  includeReviewed?: boolean;
}

export interface NextSuggested {
  answerId: string | null;
  reason: string;
}

export interface CorrectionStats {
  total: number;
  minForCalibration: number;
  byQuestion: { question: string; count: number; calibrated: boolean }[];
}

// ---------------------------------------------------------------------------
// Grading jobs (contract 8.2)
// ---------------------------------------------------------------------------

export interface GradingJob {
  id: string;
  examId: string;
  status: JobStatus;
  /** Integer 0-100. */
  progress: number;
  currentStep: string | null;
  error: string | null;
  startedAt: string | null;
  finishedAt: string | null;
}

export interface StartGradingResponse {
  jobId: string;
  status: JobStatus;
}

// ---------------------------------------------------------------------------
// Rubric and answer key (contract 8.3)
// ---------------------------------------------------------------------------

export interface RubricMcQuestion {
  q: string;
  topic: string;
  points: number;
  text: string;
}

export interface ParseRubricResponse {
  parsedRows: RubricParsedRow[];
  mcQuestions: RubricMcQuestion[];
}

export interface AnswerKeyUploadResponse {
  mcKeys: MultipleChoiceKey[];
}

export interface AnswerKeySuggestion {
  q: string;
  key: string;
  confidence: number;
  rationale: string;
}

export interface AnswerKeySuggestResponse {
  /** Suggested keys are never confirmed. */
  mcKeys: MultipleChoiceKey[];
  suggestions: AnswerKeySuggestion[];
}
