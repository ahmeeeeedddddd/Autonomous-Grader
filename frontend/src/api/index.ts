import { isLiveMode, mockDelay, fetchApi } from "./client";
import {
  mockExams,
  mockStudents,
  mockAnswers,
  mockAppeals,
  mockAnalytics,
  mockModels,
} from "./mock/data";
import type {
  Exam,
  Student,
  AnswerDetail,
  AppealItem,
  ClassAnalytics,
  UploadExamPayload,
  UploadExamResponse,
  SaveRubricPayload,
  ReevaluateAppealResponse,
  UpdateAnswerGradePayload,
} from "./types";

export * from "./types";
export * from "./client";
export { mockAnswers as answers } from "./mock/data";

// In-memory working state for mock mode mutations
const activeAppeals = [...mockAppeals];
let activeAnswers = [...mockAnswers];

// ============================================================================
// API Endpoints
// ============================================================================

/**
 * GET /api/v1/exams
 * Fetch list of all exams.
 */
export async function getExams(): Promise<Exam[]> {
  if (isLiveMode()) {
    return fetchApi<Exam[]>("/api/v1/exams");
  }
  return mockDelay([...mockExams]);
}

/**
 * GET /api/v1/exams/:examId
 * Fetch single exam by ID.
 */
export async function getExam(examId: string): Promise<Exam> {
  if (isLiveMode()) {
    return fetchApi<Exam>(`/api/v1/exams/${examId}`);
  }
  const found = mockExams.find((e) => e.id === examId) ?? mockExams[0]!;
  return mockDelay({ ...found });
}

/**
 * GET /api/v1/students?examId=:examId
 * Fetch student roster and their grading progress.
 */
export async function getStudents(examId?: string): Promise<Student[]> {
  if (isLiveMode()) {
    const query = examId ? `?examId=${encodeURIComponent(examId)}` : "";
    return fetchApi<Student[]>(`/api/v1/students${query}`);
  }
  return mockDelay([...mockStudents]);
}

/**
 * Synchronous / helper lookup for student by ID (used for instant badge & code rendering)
 */
export function getStudentById(studentId: string): Student | undefined {
  return mockStudents.find((s) => s.id === studentId);
}

/**
 * GET /api/v1/review/queue
 * Fetch answers flagged for professor review, ordered by priority.
 */
export async function getReviewQueue(filters?: {
  reason?: string;
  question?: string;
}): Promise<AnswerDetail[]> {
  if (isLiveMode()) {
    const params = new URLSearchParams();
    if (filters?.reason && filters.reason !== "all") params.set("reason", filters.reason);
    if (filters?.question && filters.question !== "all") params.set("question", filters.question);
    const query = params.toString() ? `?${params.toString()}` : "";
    return fetchApi<AnswerDetail[]>(`/api/v1/review/queue${query}`);
  }

  let list = [...activeAnswers].sort((a, b) => a.priority - b.priority);
  if (filters?.reason && filters.reason !== "all") {
    list = list.filter((a) => a.reasons.includes(filters.reason as never));
  }
  if (filters?.question && filters.question !== "all") {
    list = list.filter((a) => a.question === filters.question);
  }
  return mockDelay(list);
}

/**
 * GET /api/v1/review/answers/:answerId
 * Fetch complete grading details, OCR transcript, and bounding boxes for an answer.
 */
export async function getAnswerDetail(answerId: string): Promise<AnswerDetail | null> {
  if (isLiveMode()) {
    return fetchApi<AnswerDetail>(`/api/v1/review/answers/${answerId}`);
  }
  const answer = activeAnswers.find((a) => a.id === answerId) ?? null;
  return mockDelay(answer ? { ...answer } : null);
}

/**
 * POST /api/v1/review/answers/:answerId/grade
 * Submit professor's accepted or overridden criteria scores for an answer.
 */
export async function updateAnswerGrade(
  payload: UpdateAnswerGradePayload,
): Promise<{ success: boolean }> {
  if (isLiveMode()) {
    return fetchApi<{ success: boolean }>(`/api/v1/review/answers/${payload.answerId}/grade`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  activeAnswers = activeAnswers.map((a) => {
    if (a.id !== payload.answerId) return a;
    return {
      ...a,
      criteria: a.criteria.map((c) => ({
        ...c,
        earned: payload.scores[c.id] ?? c.earned,
      })),
    };
  });
  return mockDelay({ success: true });
}

/**
 * GET /api/v1/appeals
 * Fetch all student contested marks.
 */
export async function getAppeals(): Promise<AppealItem[]> {
  if (isLiveMode()) {
    return fetchApi<AppealItem[]>("/api/v1/appeals");
  }
  return mockDelay([...activeAppeals]);
}

/**
 * GET /api/v1/appeals/:appealId
 * Fetch detail of a single contested mark.
 */
export async function getAppealDetail(appealId: string): Promise<AppealItem | null> {
  if (isLiveMode()) {
    return fetchApi<AppealItem>(`/api/v1/appeals/${appealId}`);
  }
  const item = activeAppeals.find((a) => a.id === appealId) ?? null;
  return mockDelay(item ? { ...item } : null);
}

/**
 * POST /api/v1/appeals/:appealId/reevaluate
 * Trigger AI re-evaluation of a contested mark.
 */
export async function reevaluateAppeal(appealId: string): Promise<ReevaluateAppealResponse> {
  if (isLiveMode()) {
    return fetchApi<ReevaluateAppealResponse>(`/api/v1/appeals/${appealId}/reevaluate`, {
      method: "POST",
    });
  }
  const item = activeAppeals.find((a) => a.id === appealId);
  const original = item?.original ?? 3;
  return mockDelay(
    {
      appealId,
      original,
      reevaluated: original,
      status: "stable",
      justification: "Same criteria met. Turgor pressure noted but not required.",
    },
    1000,
  );
}

/**
 * GET /api/v1/analytics?examId=:examId
 * Fetch class topic strengths, common misconceptions, and MC statistics.
 */
export async function getClassAnalytics(examId?: string): Promise<ClassAnalytics> {
  if (isLiveMode()) {
    const query = examId ? `?examId=${encodeURIComponent(examId)}` : "";
    return fetchApi<ClassAnalytics>(`/api/v1/analytics${query}`);
  }
  return mockDelay({ ...mockAnalytics });
}

/**
 * GET /api/v1/settings/models
 * Fetch locally installed Ollama models.
 */
export async function getAvailableModels(): Promise<string[]> {
  if (isLiveMode()) {
    return fetchApi<string[]>("/api/v1/settings/models");
  }
  return mockDelay([...mockModels]);
}

/**
 * POST /api/v1/exams/upload
 * Upload scanned exam images.
 */
export async function uploadExamSubmissions(
  payload: UploadExamPayload,
): Promise<UploadExamResponse> {
  if (isLiveMode()) {
    return fetchApi<UploadExamResponse>("/api/v1/exams/upload", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }
  return mockDelay({
    examId: `exam-${Date.now()}`,
    status: "processing",
  });
}

/**
 * POST /api/v1/exams/:examId/rubric
 * Save plain-text grading criteria and parsed breakdown.
 */
export async function saveExamRubric(payload: SaveRubricPayload): Promise<{ success: boolean }> {
  if (isLiveMode()) {
    return fetchApi<{ success: boolean }>(`/api/v1/exams/${payload.examId}/rubric`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }
  return mockDelay({ success: true });
}

// ============================================================================
// Backwards-compatible `api` object bundle matching prior route usage
// ============================================================================
export const api = {
  listExams: getExams,
  getExam,
  listStudents: () => getStudents(),
  studentById: getStudentById,
  listReviewQueue: () => getReviewQueue(),
  getAnswer: getAnswerDetail,
  updateAnswerGrade,
  listAppeals: getAppeals,
  getAppeal: getAppealDetail,
  reevaluateAppeal,
  getAnalytics: () => getClassAnalytics(),
  listModels: getAvailableModels,
  uploadExamSubmissions,
  saveExamRubric,
};
