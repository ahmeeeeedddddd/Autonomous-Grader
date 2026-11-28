export type ExamStatus = "processing" | "review" | "completed";
export type StudentStatus = "graded" | "grading" | "queued" | "review";
export type FlagReason =
  | "Unclear handwriting"
  | "Ambiguous mark"
  | "Grade depends on unclear word"
  | "Possible instruction in answer";
export type AppealStatus = "open" | "stable" | "changed";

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
}

export interface Student {
  id: string;
  code: string;
  name: string;
  status: StudentStatus;
  score?: number;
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
  sensitivity?: AnswerSensitivity;
  injection?: string;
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
  reevaluated?: number;
  status: AppealStatus;
}
export type Appeal = AppealItem;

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

export interface AppSettings {
  model: string;
  dark: boolean;
  anonymous: boolean;
}

export interface UploadExamPayload {
  title: string;
  submissions: {
    studentId: number;
    fileNames: string[];
  }[];
}

export interface UploadExamResponse {
  examId: string;
  status: ExamStatus;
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
}

export interface UpdateAnswerGradePayload {
  answerId: string;
  scores: Record<string, number>;
  comment?: string;
}
