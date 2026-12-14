import { ApiError, downloadFile, fetchApi, isLiveMode, mockDelay, saveBlob } from "./client";
import {
  mockExams,
  mockStudents,
  mockAnswers,
  mockAppeals,
  mockAnalytics,
  mockModels,
  mockDefaultRubricText,
} from "./mock/data";
import { parseAnswerKeyText, parseMcOptions, parseRubricText } from "./mock/rubric-parser";
import type {
  Exam,
  Student,
  AnswerDetail,
  AppealItem,
  AppealComparisonRow,
  AppealDecisionPayload,
  AppSettings,
  AnswerKeySuggestResponse,
  AnswerKeyUploadResponse,
  ClassAnalytics,
  CorrectionStats,
  CreateAppealPayload,
  ExportFormat,
  GradingJob,
  MultipleChoiceKey,
  NextSuggested,
  OllamaStatus,
  ParseRubricResponse,
  ReviewQueueFilters,
  UploadExamPayload,
  UploadExamResponse,
  UploadedPage,
  SaveRubricPayload,
  StartGradingResponse,
  ReevaluateAppealResponse,
  UpdateAnswerGradePayload,
} from "./types";

export * from "./types";
export * from "./client";

// ============================================================================
// In-memory working state for mock mode (never imported by components)
// ============================================================================

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const pad3 = (n: number) => String(n).padStart(3, "0");
const randomId = (prefix: string) => `${prefix}-${Math.random().toString(16).slice(2, 8)}`;
const nowIso = () => new Date().toISOString();

const FIRST = ["Ava", "Omar", "Sofia", "Liam", "Noor", "Ethan", "Mila", "Yusuf", "Chloe", "Ravi"];
const LAST = ["Garcia", "Kim", "Nasser", "Brown", "Rossi", "Ali", "Novak", "Silva", "Chen", "Ito"];

/** Generate a roster for the seeded exams that have no hand-written students. */
function seedStudents(exam: Exam): Student[] {
  return Array.from({ length: exam.students }, (_, i) => {
    const graded = i < exam.graded;
    const possible = exam.maxScore ?? 0;
    return {
      id: `${exam.id}-s${i + 1}`,
      code: `Student ${pad3(101 + i)}`,
      name: `${FIRST[i % FIRST.length]} ${LAST[(i * 3) % LAST.length]}`,
      status: graded ? "graded" : i === exam.graded ? "grading" : "queued",
      ...(graded ? { score: Math.round(possible * (0.55 + ((i * 37) % 40) / 100)) } : {}),
      possible,
    } satisfies Student;
  });
}

function seedJob(exam: Exam): GradingJob | null {
  if (!exam.latestJobId) return null;
  const running = exam.status === "processing";
  return {
    id: exam.latestJobId,
    examId: exam.id,
    status: running ? "running" : "done",
    progress: running ? Math.round((exam.graded / Math.max(exam.students, 1)) * 100) : 100,
    currentStep: running ? `Reading handwriting · Student ${pad3(101 + exam.graded)} · Q3` : null,
    error: null,
    startedAt: `${exam.date}T09:00:00Z`,
    finishedAt: running ? null : `${exam.date}T09:20:00Z`,
  };
}

interface MockState {
  exams: Exam[];
  students: Map<string, Student[]>;
  rubrics: Map<string, SaveRubricPayload>;
  jobs: Map<string, GradingJob>;
  answers: AnswerDetail[];
  appeals: AppealItem[];
  corrections: { examId: string; question: string }[];
  settings: AppSettings;
}

function createMockState(): MockState {
  const exams = clone(mockExams);
  const students = new Map<string, Student[]>();
  const jobs = new Map<string, GradingJob>();
  for (const exam of exams) {
    students.set(exam.id, exam.id === "bio-101-mid" ? clone(mockStudents) : seedStudents(exam));
    const job = seedJob(exam);
    if (job) jobs.set(job.id, job);
  }
  return {
    exams,
    students,
    rubrics: new Map(),
    jobs,
    answers: clone(mockAnswers),
    appeals: clone(mockAppeals).map((a) => ({ ...a, decision: null })),
    corrections: [],
    settings: { model: mockModels[0] ?? "qwen2.5:3b", anonymous: true },
  };
}

let mock = createMockState();

/** Reset mock-mode state (used by tests). */
export function resetMockState(): void {
  mock = createMockState();
}

const notFound = (what: string) => new ApiError(404, `${what} not found`);

function mockExam(examId: string): Exam {
  const exam = mock.exams.find((e) => e.id === examId);
  if (!exam) throw notFound("Exam");
  return exam;
}

const answerTotal = (a: AnswerDetail) => a.criteria.reduce((t, c) => t + c.earned, 0);
const answerPossible = (a: AnswerDetail) => a.criteria.reduce((t, c) => t + c.possible, 0);

/** Points of every question in a rubric (written rows + MCQ questions in the raw text). */
function rubricMaxScore(rubric: SaveRubricPayload): number {
  const written = rubric.parsedRows.reduce((t, r) => t + r.items.reduce((s, [, p]) => s + p, 0), 0);
  const mc = parseRubricText(rubric.rawCriteria).mcQuestions.reduce((t, q) => t + q.points, 0);
  return written + mc;
}

/** Mock grading: each poll moves a job one step forward, so it reaches `done` deterministically. */
function advanceMockJob(job: GradingJob): GradingJob {
  if (job.status === "done" || job.status === "failed") return job;
  const roster = mock.students.get(job.examId) ?? [];
  if (job.status === "queued") {
    job.status = "running";
    job.progress = 0;
    job.startedAt = nowIso();
  } else {
    job.progress = Math.min(100, job.progress + 25);
  }
  const graded = Math.floor((job.progress / 100) * roster.length);
  roster.forEach((s, i) => {
    if (i < graded) s.status = "graded";
    else if (i === graded) s.status = "grading";
    else s.status = "queued";
  });

  if (job.progress >= 100) {
    job.status = "done";
    job.currentStep = null;
    job.finishedAt = nowIso();
    const exam = mock.exams.find((e) => e.id === job.examId);
    const possible = exam?.maxScore ?? 0;
    roster.forEach((s, i) => {
      const needsReview = i % 3 === 0;
      s.status = needsReview ? "review" : "graded";
      if (s.score == null) s.score = Math.round(possible * (0.5 + ((i * 29) % 45) / 100));
      s.possible = possible;
    });
    if (exam) {
      exam.status = "review";
      exam.graded = roster.length;
      exam.needsReview = roster.filter((s) => s.status === "review").length;
    }
  } else {
    const student = roster[Math.min(graded, Math.max(roster.length - 1, 0))];
    const questions = mock.rubrics.get(job.examId)?.parsedRows.map((r) => r.q) ?? ["Q3"];
    const q = questions[Math.floor(job.progress / 25) % Math.max(questions.length, 1)] ?? "Q1";
    job.currentStep = `Reading handwriting · ${student?.code ?? "Student 001"} · ${q}`;
  }
  return job;
}

function mockQualityCheck(file: File): string[] {
  const warnings: string[] = [];
  if (file.size > 0 && file.size < 30_000) warnings.push("Low resolution — consider retaking");
  if (/blur/i.test(file.name)) warnings.push("Looks blurry");
  if (/skew/i.test(file.name)) warnings.push("Page is skewed");
  return warnings;
}

async function readFileText(file: Blob): Promise<string> {
  if (typeof file.text === "function") return file.text();
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error ?? new Error("Could not read file"));
    reader.readAsText(file);
  });
}

const KNOWN_CORRECT = ["mitochondria", "cytoplasm", "nucleus", "ribosome", "cell wall"];

function suggestKey(text: string): { key: string; confidence: number; rationale: string } {
  const options = parseMcOptions(text);
  const lower = text.toLowerCase();
  for (const word of KNOWN_CORRECT) {
    const opt = options.find((o) => o.text.toLowerCase().includes(word));
    if (!opt) continue;
    if (word === "mitochondria" && lower.includes("atp")) {
      return { key: opt.letter, confidence: 0.86, rationale: "Mitochondria produce most ATP." };
    }
    if (word === "cytoplasm" && lower.includes("glycolysis")) {
      return { key: opt.letter, confidence: 0.81, rationale: "Glycolysis runs in the cytoplasm." };
    }
  }
  const first = options[0]?.letter ?? "A";
  return { key: first, confidence: 0.35, rationale: "Low confidence: please check this key." };
}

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
  return mockDelay(clone(mock.exams));
}

/**
 * GET /api/v1/exams/:examId
 * Fetch single exam by ID.
 */
export async function getExam(examId: string): Promise<Exam> {
  if (isLiveMode()) {
    return fetchApi<Exam>(`/api/v1/exams/${encodeURIComponent(examId)}`);
  }
  const exam = clone(mockExam(examId));
  return mockDelay(exam);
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
  const list = examId
    ? (mock.students.get(examId) ?? [])
    : Array.from(mock.students.values()).flat();
  return mockDelay(clone(list));
}

/**
 * @deprecated Mock-only synchronous lookup. Components must use `getStudents()` or the answer's
 * `studentCode` instead; kept only for backwards compatibility of the exported API.
 */
export function getStudentById(studentId: string): Student | undefined {
  return Array.from(mock.students.values())
    .flat()
    .find((s) => s.id === studentId);
}

/**
 * GET /api/v1/review/queue?reason=&question=&examId=&includeReviewed=
 * Fetch answers flagged for professor review, ordered by priority.
 */
export async function getReviewQueue(filters?: ReviewQueueFilters): Promise<AnswerDetail[]> {
  const reason = filters?.reason && filters.reason !== "all" ? filters.reason : undefined;
  const question = filters?.question && filters.question !== "all" ? filters.question : undefined;
  if (isLiveMode()) {
    const params = new URLSearchParams();
    if (reason) params.set("reason", reason);
    if (question) params.set("question", question);
    if (filters?.examId) params.set("examId", filters.examId);
    if (filters?.includeReviewed) params.set("includeReviewed", "true");
    const query = params.toString() ? `?${params.toString()}` : "";
    return fetchApi<AnswerDetail[]>(`/api/v1/review/queue${query}`);
  }

  let list = [...mock.answers].sort((a, b) => a.priority - b.priority);
  if (!filters?.includeReviewed) list = list.filter((a) => !a.reviewed);
  if (filters?.examId) list = list.filter((a) => a.examId === filters.examId);
  if (reason) list = list.filter((a) => (a.reasons as string[]).includes(reason));
  if (question) list = list.filter((a) => a.question === question);
  return mockDelay(clone(list));
}

/**
 * GET /api/v1/review/answers/:answerId
 * Fetch complete grading details, OCR transcript, and bounding boxes for an answer.
 * Resolves to `null` when the answer does not exist (404).
 */
export async function getAnswerDetail(answerId: string): Promise<AnswerDetail | null> {
  if (isLiveMode()) {
    try {
      return await fetchApi<AnswerDetail>(`/api/v1/review/answers/${encodeURIComponent(answerId)}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }
  const answer = mock.answers.find((a) => a.id === answerId) ?? null;
  return mockDelay(answer ? clone(answer) : null);
}

/**
 * POST /api/v1/review/answers/:answerId/grade
 * Submit professor's accepted or overridden criteria scores for an answer.
 */
export async function updateAnswerGrade(
  payload: UpdateAnswerGradePayload,
): Promise<{ success: boolean }> {
  if (isLiveMode()) {
    return fetchApi<{ success: boolean }>(
      `/api/v1/review/answers/${encodeURIComponent(payload.answerId)}/grade`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  }

  const answer = mock.answers.find((a) => a.id === payload.answerId);
  if (!answer) throw notFound("Answer");
  for (const c of answer.criteria) {
    const score = payload.scores[c.id];
    if (score === undefined) continue;
    if (score < 0 || score > c.possible) {
      throw new ApiError(422, `Score for "${c.label}" must be between 0 and ${c.possible}`);
    }
    if (score !== c.earned)
      mock.corrections.push({ examId: answer.examId, question: answer.question });
    c.earned = score;
  }
  answer.reviewed = true;
  const exam = mock.exams.find((e) => e.id === answer.examId);
  if (exam) {
    exam.needsReview = mock.answers.filter((a) => a.examId === exam.id && !a.reviewed).length;
  }
  return mockDelay({ success: true });
}

/**
 * GET /api/v1/review/next-suggested?examId=
 * Active-learning pick: the unreviewed answer whose grade would teach the grader the most.
 */
export async function getNextSuggested(examId?: string): Promise<NextSuggested> {
  if (isLiveMode()) {
    const query = examId ? `?examId=${encodeURIComponent(examId)}` : "";
    return fetchApi<NextSuggested>(`/api/v1/review/next-suggested${query}`);
  }
  const pending = mock.answers.filter((a) => !a.reviewed && (!examId || a.examId === examId));
  const minConf = (a: AnswerDetail) => Math.min(1, ...a.criteria.map((c) => c.confidence));
  const pick = [...pending].sort((a, b) => minConf(a) - minConf(b))[0];
  if (!pick) return mockDelay({ answerId: null, reason: "Nothing left to review" });
  const graded = new Set(mock.corrections.map((c) => c.question));
  return mockDelay({
    answerId: pick.id,
    reason: `Low confidence on ${pick.question} (${Math.round(minConf(pick) * 100)}%)${
      graded.has(pick.question) ? "" : " and unlike answers you already graded"
    }`,
  });
}

/**
 * GET /api/v1/corrections/stats?examId=
 * How many professor corrections were stored, per question (Task 10).
 */
export async function getCorrectionStats(examId?: string): Promise<CorrectionStats> {
  if (isLiveMode()) {
    const query = examId ? `?examId=${encodeURIComponent(examId)}` : "";
    return fetchApi<CorrectionStats>(`/api/v1/corrections/stats${query}`);
  }
  const minForCalibration = 5;
  const list = mock.corrections.filter((c) => !examId || c.examId === examId);
  const counts = new Map<string, number>();
  for (const c of list) counts.set(c.question, (counts.get(c.question) ?? 0) + 1);
  return mockDelay({
    total: list.length,
    minForCalibration,
    byQuestion: Array.from(counts, ([question, count]) => ({
      question,
      count,
      calibrated: count >= minForCalibration,
    })),
  });
}

/**
 * GET /api/v1/appeals
 * Fetch all student contested marks.
 */
export async function getAppeals(): Promise<AppealItem[]> {
  if (isLiveMode()) {
    return fetchApi<AppealItem[]>("/api/v1/appeals");
  }
  return mockDelay(clone(mock.appeals));
}

/**
 * GET /api/v1/appeals/:appealId
 * Fetch detail of a single contested mark. Resolves to `null` on 404.
 */
export async function getAppealDetail(appealId: string): Promise<AppealItem | null> {
  if (isLiveMode()) {
    try {
      return await fetchApi<AppealItem>(`/api/v1/appeals/${encodeURIComponent(appealId)}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }
  const item = mock.appeals.find((a) => a.id === appealId) ?? null;
  return mockDelay(item ? clone(item) : null);
}

/**
 * POST /api/v1/appeals
 * Open an appeal on an answer.
 */
export async function createAppeal(payload: CreateAppealPayload): Promise<AppealItem> {
  if (isLiveMode()) {
    return fetchApi<AppealItem>("/api/v1/appeals", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }
  const answer = mock.answers.find((a) => a.id === payload.answerId);
  if (!answer) throw notFound("Answer");
  if (mock.appeals.some((a) => a.answerId === answer.id && a.status === "open")) {
    throw new ApiError(409, "This answer already has an open appeal");
  }
  const item: AppealItem = {
    id: randomId("ap"),
    answerId: answer.id,
    studentId: answer.studentId,
    question: answer.question,
    reason: payload.reason,
    original: answerTotal(answer),
    possible: answerPossible(answer),
    status: "open",
    reevaluated: null,
    justification: null,
    comparison: null,
    decision: null,
  };
  mock.appeals.push(item);
  const exam = mock.exams.find((e) => e.id === answer.examId);
  if (exam) exam.appeals += 1;
  return mockDelay(clone(item));
}

/**
 * POST /api/v1/appeals/:appealId/reevaluate
 * Trigger AI re-evaluation of a contested mark.
 */
export async function reevaluateAppeal(appealId: string): Promise<ReevaluateAppealResponse> {
  if (isLiveMode()) {
    return fetchApi<ReevaluateAppealResponse>(
      `/api/v1/appeals/${encodeURIComponent(appealId)}/reevaluate`,
      { method: "POST" },
    );
  }
  const item = mock.appeals.find((a) => a.id === appealId);
  if (!item) throw notFound("Appeal");
  const answer = mock.answers.find((a) => a.id === item.answerId);

  // Mock "second examiner": low-confidence criteria that lost points get one point back.
  const comparison: AppealComparisonRow[] = (answer?.criteria ?? []).map((c) => {
    const bump = c.confidence < 0.65 && c.earned < c.possible ? 1 : 0;
    const reevaluated = c.earned + bump;
    return {
      criterionId: c.id,
      label: c.label,
      original: c.earned,
      reevaluated,
      possible: c.possible,
      delta: reevaluated - c.earned,
      originalJustification: c.justification,
      reevaluatedJustification: bump
        ? "On a second reading the evidence supports partial credit."
        : "Same evidence found; score confirmed.",
    };
  });
  const original = answer ? answerTotal(answer) : item.original;
  const reevaluated = original + comparison.reduce((t, r) => t + r.delta, 0);
  const changed = comparison.filter((r) => r.delta !== 0);
  const status = changed.length ? "changed" : "stable";
  const justification = changed.length
    ? `Re-evaluation suggested score changes on ${changed
        .map(
          (r) => `${r.criterionId} (${r.label}): ${r.original} -> ${r.reevaluated}/${r.possible}`,
        )
        .join("; ")}.`
    : "Same criteria met on re-evaluation. No score changes.";

  Object.assign(item, { original, reevaluated, status, justification, comparison, decision: null });
  return mockDelay(
    { appealId, original, reevaluated, status, justification, comparison: clone(comparison) },
    1000,
  );
}

/**
 * POST /api/v1/appeals/:appealId/decision
 * Accept or reject the re-evaluated grade. Accepting applies the re-evaluated scores.
 */
export async function decideAppeal(
  appealId: string,
  payload: AppealDecisionPayload,
): Promise<AppealItem> {
  if (isLiveMode()) {
    return fetchApi<AppealItem>(`/api/v1/appeals/${encodeURIComponent(appealId)}/decision`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }
  const item = mock.appeals.find((a) => a.id === appealId);
  if (!item) throw notFound("Appeal");
  if (item.reevaluated == null) {
    throw new ApiError(409, "Appeal has not been re-evaluated yet");
  }
  item.decision = payload.accept ? "accepted" : "rejected";
  if (payload.accept) {
    const answer = mock.answers.find((a) => a.id === item.answerId);
    for (const row of item.comparison ?? []) {
      const c = answer?.criteria.find((x) => x.id === row.criterionId);
      if (c) c.earned = row.reevaluated;
    }
  }
  return mockDelay(clone(item));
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
  return mockDelay(clone(mockAnalytics));
}

const EXPORT_EXT: Record<ExportFormat, string> = { html: "html", json: "json", csv: "zip" };

/**
 * GET /api/v1/analytics/export?examId=&format=html|json|csv
 * Download the class report. Resolves to the saved file name.
 * (`csv` is a zip of CSV tables in live mode; mock mode saves a single CSV.)
 */
export async function exportAnalytics(format: ExportFormat, examId?: string): Promise<string> {
  const base = `gradeassist-report${examId ? `-${examId}` : ""}`;
  if (isLiveMode()) {
    const params = new URLSearchParams({ format });
    if (examId) params.set("examId", examId);
    return downloadFile(
      `/api/v1/analytics/export?${params.toString()}`,
      `${base}.${EXPORT_EXT[format]}`,
    );
  }
  const report = { examId: examId ?? null, ...mockAnalytics };
  let blob: Blob;
  let name: string;
  if (format === "json") {
    blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    name = `${base}.json`;
  } else if (format === "csv") {
    const rows = ["topic,score", ...mockAnalytics.topics.map((t) => `"${t.topic}",${t.score}`)];
    blob = new Blob([rows.join("\n")], { type: "text/csv" });
    name = `${base}-topics.csv`;
  } else {
    const items = mockAnalytics.topics.map((t) => `<li>${t.topic}: ${t.score}%</li>`).join("");
    blob = new Blob(
      [
        `<!DOCTYPE html><html><head><meta charset="utf-8"><title>Class report</title></head>` +
          `<body><h1>Class report</h1><p>${mockAnalytics.summary}</p><ul>${items}</ul></body></html>`,
      ],
      { type: "text/html" },
    );
    name = `${base}.html`;
  }
  await mockDelay(null, 150);
  saveBlob(blob, name);
  return name;
}

/**
 * GET /api/v1/settings/models
 * Fetch locally installed Ollama models (raw names, `[]` when Ollama is not running).
 */
export async function getAvailableModels(): Promise<string[]> {
  if (isLiveMode()) {
    return fetchApi<string[]>("/api/v1/settings/models");
  }
  return mockDelay([...mockModels]);
}

/**
 * GET /api/v1/settings
 */
export async function getSettings(): Promise<AppSettings> {
  if (isLiveMode()) {
    return fetchApi<AppSettings>("/api/v1/settings");
  }
  return mockDelay({ ...mock.settings });
}

/**
 * PUT /api/v1/settings
 * Accepts any subset and returns the full settings.
 */
export async function updateSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
  if (isLiveMode()) {
    return fetchApi<AppSettings>("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    });
  }
  if (patch.model !== undefined && !mockModels.includes(patch.model)) {
    throw new ApiError(422, `Model "${patch.model}" is not installed`);
  }
  mock.settings = { ...mock.settings, ...patch };
  return mockDelay({ ...mock.settings });
}

/**
 * GET /api/v1/settings/ollama/status
 */
export async function getOllamaStatus(): Promise<OllamaStatus> {
  if (isLiveMode()) {
    return fetchApi<OllamaStatus>("/api/v1/settings/ollama/status");
  }
  return mockDelay({
    connected: true,
    baseUrl: "http://localhost:11434",
    model: mock.settings.model,
    modelAvailable: mockModels.includes(mock.settings.model),
    version: "0.13.0",
    error: null,
  });
}

/**
 * POST /api/v1/exams/upload
 * Upload scanned exam images. Live mode sends `multipart/form-data` with a `payload` JSON text
 * field and one repeated `files` field per page; each file name must appear in its submission's
 * `fileNames`.
 */
export async function uploadExamSubmissions(
  payload: UploadExamPayload,
  files: File[] = [],
): Promise<UploadExamResponse> {
  if (isLiveMode()) {
    if (files.length === 0) {
      // JSON-only form (backward compatible): creates the exam and students with no pages.
      return fetchApi<UploadExamResponse>("/api/v1/exams/upload", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    }
    const form = new FormData();
    form.append("payload", JSON.stringify(payload));
    for (const file of files) form.append("files", file, file.name);
    return fetchApi<UploadExamResponse>("/api/v1/exams/upload", { method: "POST", body: form });
  }

  const byName = new Map(files.map((f) => [f.name, f]));
  if (files.length > 0) {
    for (const sub of payload.submissions) {
      for (const name of sub.fileNames) {
        if (!byName.has(name)) throw new ApiError(400, `No file sent for "${name}"`);
        if (!byName.get(name)?.type.startsWith("image/")) {
          throw new ApiError(400, `"${name}" is not a readable image`);
        }
      }
    }
  }

  const examId = randomId("exam");
  const roster: Student[] = payload.submissions.map((sub, i) => {
    const code = `Student ${pad3(i + 1)}`;
    return {
      id: `${examId}-s${sub.studentId}`,
      code,
      name: sub.name?.trim() || code,
      status: "queued",
      possible: 0,
    };
  });
  mock.exams.unshift({
    id: examId,
    title: payload.title,
    course: payload.course ?? "",
    date: nowIso().slice(0, 10),
    status: "processing",
    students: roster.length,
    graded: 0,
    needsReview: 0,
    appeals: 0,
    maxScore: 0,
    latestJobId: null,
  });
  mock.students.set(examId, roster);

  const pages: UploadedPage[] = payload.submissions.flatMap((sub) =>
    sub.fileNames.map((fileName) => {
      const file = byName.get(fileName);
      const warnings = file ? mockQualityCheck(file) : [];
      return {
        studentId: sub.studentId,
        fileName,
        pageId: randomId("pg"),
        qualityOk: warnings.length === 0,
        warnings,
      };
    }),
  );
  return mockDelay({ examId, status: "processing", ...(files.length ? { pages } : {}) }, 600);
}

/**
 * Default rubric text for the rubric screen: empty in live mode, an example in mock mode.
 */
export function getDefaultRubricText(): string {
  return isLiveMode() ? "" : mockDefaultRubricText;
}

/**
 * POST /api/v1/rubric/parse
 * Parse plain-text criteria into a preview. Does not save anything.
 */
export async function parseRubric(rawCriteria: string): Promise<ParseRubricResponse> {
  if (isLiveMode()) {
    return fetchApi<ParseRubricResponse>("/api/v1/rubric/parse", {
      method: "POST",
      body: JSON.stringify({ rawCriteria }),
    });
  }
  const parsed = parseRubricText(rawCriteria);
  if (parsed.parsedRows.length === 0 && parsed.mcQuestions.length === 0) {
    await mockDelay(null, 150);
    throw new ApiError(
      422,
      'Nothing could be parsed. Start each question like "Q3 (5 pts, Topic): ..."',
    );
  }
  return mockDelay(parsed, 400);
}

/**
 * POST /api/v1/exams/:examId/rubric
 * Save plain-text grading criteria and parsed breakdown.
 */
export async function saveExamRubric(payload: SaveRubricPayload): Promise<{ success: boolean }> {
  if (isLiveMode()) {
    return fetchApi<{ success: boolean }>(
      `/api/v1/exams/${encodeURIComponent(payload.examId)}/rubric`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  }
  const exam = mockExam(payload.examId);
  mock.rubrics.set(exam.id, clone(payload));
  exam.maxScore = rubricMaxScore(payload);
  for (const s of mock.students.get(exam.id) ?? []) s.possible = exam.maxScore;
  return mockDelay({ success: true });
}

/**
 * POST /api/v1/exams/:examId/answer-key/upload
 * Upload a CSV / JSON / plain-text answer key (`file` field). Uploaded keys count as confirmed.
 */
export async function uploadAnswerKey(
  examId: string,
  file: File,
): Promise<AnswerKeyUploadResponse> {
  if (isLiveMode()) {
    const form = new FormData();
    form.append("file", file, file.name);
    return fetchApi<AnswerKeyUploadResponse>(
      `/api/v1/exams/${encodeURIComponent(examId)}/answer-key/upload`,
      { method: "POST", body: form },
    );
  }
  mockExam(examId);
  const keys = parseAnswerKeyText(await readFileText(file));
  if (keys.length === 0) throw new ApiError(422, "The file has no valid answer keys");
  return mockDelay({ mcKeys: keys.map((k) => ({ ...k, confirmed: true })) });
}

/**
 * POST /api/v1/exams/:examId/answer-key/suggest
 * Ask the local model to suggest MCQ keys. Suggested keys are never confirmed.
 */
export async function suggestAnswerKeys(
  examId: string,
  rawCriteria?: string,
): Promise<AnswerKeySuggestResponse> {
  if (isLiveMode()) {
    return fetchApi<AnswerKeySuggestResponse>(
      `/api/v1/exams/${encodeURIComponent(examId)}/answer-key/suggest`,
      {
        method: "POST",
        body: JSON.stringify(rawCriteria !== undefined ? { rawCriteria } : {}),
      },
    );
  }
  mockExam(examId);
  const raw = rawCriteria ?? mock.rubrics.get(examId)?.rawCriteria ?? "";
  const { mcQuestions } = parseRubricText(raw);
  const suggestions = mcQuestions.map((q) => ({ q: q.q, ...suggestKey(q.text) }));
  return mockDelay(
    {
      mcKeys: suggestions.map((s) => ({ q: s.q, key: s.key, confirmed: false })),
      suggestions,
    },
    800,
  );
}

/**
 * POST /api/v1/exams/:examId/grade
 * Start grading every uploaded page of the exam in the background.
 */
export async function startGrading(examId: string): Promise<StartGradingResponse> {
  if (isLiveMode()) {
    return fetchApi<StartGradingResponse>(`/api/v1/exams/${encodeURIComponent(examId)}/grade`, {
      method: "POST",
    });
  }
  const exam = mockExam(examId);
  const rubric = mock.rubrics.get(examId);
  if (!rubric && !exam.maxScore) throw new ApiError(409, "Save a rubric before grading");
  if (rubric) {
    const confirmed = new Set(
      (rubric.mcKeys ?? []).filter((k: MultipleChoiceKey) => k.confirmed).map((k) => k.q),
    );
    const missing = parseRubricText(rubric.rawCriteria)
      .mcQuestions.map((q) => q.q)
      .filter((q) => !confirmed.has(q));
    if (missing.length) {
      throw new ApiError(409, `Multiple-choice keys not confirmed: ${missing.join(", ")}`);
    }
  }
  const current = exam.latestJobId ? mock.jobs.get(exam.latestJobId) : undefined;
  if (current && (current.status === "queued" || current.status === "running")) {
    throw new ApiError(409, "A grading job for this exam is already running");
  }
  const job: GradingJob = {
    id: randomId("job"),
    examId,
    status: "queued",
    progress: 0,
    currentStep: "Waiting to start",
    error: null,
    startedAt: null,
    finishedAt: null,
  };
  mock.jobs.set(job.id, job);
  exam.latestJobId = job.id;
  exam.status = "processing";
  for (const s of mock.students.get(examId) ?? []) s.status = "queued";
  return mockDelay({ jobId: job.id, status: job.status });
}

/**
 * GET /api/v1/jobs/:jobId
 */
export async function getJob(jobId: string): Promise<GradingJob> {
  if (isLiveMode()) {
    return fetchApi<GradingJob>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
  }
  const job = mock.jobs.get(jobId);
  if (!job) throw notFound("Job");
  return mockDelay(clone(advanceMockJob(job)));
}

/**
 * GET /api/v1/exams/:examId/jobs/latest
 * Resolves to `null` when the exam has no grading job yet (404).
 */
export async function getLatestJob(examId: string): Promise<GradingJob | null> {
  if (isLiveMode()) {
    try {
      return await fetchApi<GradingJob>(`/api/v1/exams/${encodeURIComponent(examId)}/jobs/latest`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }
  const exam = mockExam(examId);
  const job = exam.latestJobId ? mock.jobs.get(exam.latestJobId) : undefined;
  return mockDelay(job ? clone(advanceMockJob(job)) : null);
}

// ============================================================================
// Backwards-compatible `api` object bundle matching prior route usage
// ============================================================================
export const api = {
  listExams: () => getExams(),
  getExam,
  listStudents: (examId?: string) => getStudents(examId),
  listReviewQueue: (filters?: ReviewQueueFilters) => getReviewQueue(filters),
  getAnswer: getAnswerDetail,
  updateAnswerGrade,
  nextSuggested: (examId?: string) => getNextSuggested(examId),
  correctionStats: (examId?: string) => getCorrectionStats(examId),
  listAppeals: () => getAppeals(),
  getAppeal: getAppealDetail,
  createAppeal,
  reevaluateAppeal,
  decideAppeal,
  getAnalytics: (examId?: string) => getClassAnalytics(examId),
  exportAnalytics,
  listModels: () => getAvailableModels(),
  getSettings: () => getSettings(),
  updateSettings,
  ollamaStatus: () => getOllamaStatus(),
  uploadExamSubmissions,
  defaultRubricText: getDefaultRubricText,
  parseRubric,
  saveExamRubric,
  uploadAnswerKey,
  suggestAnswerKeys,
  startGrading,
  getJob,
  getLatestJob,
};
