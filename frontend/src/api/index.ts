import { ApiError, downloadFile, fetchApi, isLiveMode, mockDelay, saveBlob } from "./client";
import {
  mockAnalytics,
  mockAnswers,
  mockAppeals,
  mockDefaultRubricText,
  mockExams,
  mockModels,
  mockStudents,
} from "./mock/data";
import { parseAnswerKeyText, parseMcOptions, parseRubricText } from "./mock/rubric-parser";
import type {
  AnswerDetail,
  AnswerKeySuggestResponse,
  AnswerKeyUploadResponse,
  AppealComparisonRow,
  AppealDecisionPayload,
  AppealItem,
  AppSettings,
  ClassAnalytics,
  CorrectionStats,
  CreateAppealPayload,
  Exam,
  ExportFormat,
  GradingJob,
  MultipleChoiceKey,
  NextSuggested,
  OllamaStatus,
  ParseRubricResponse,
  ReevaluateAppealResponse,
  ReviewQueueFilters,
  SaveRubricPayload,
  StartGradingResponse,
  Student,
  UpdateAnswerGradePayload,
  UploadExamPayload,
  UploadExamResponse,
  UploadedPage,
} from "./types";

export * from "./types";
export * from "./client";

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const pad3 = (n: number) => String(n).padStart(3, "0");
const randomId = (p: string) => `${p}-${Math.random().toString(16).slice(2, 8)}`;
const enc = encodeURIComponent;
const notFound = (what: string) => new ApiError(404, `${what} not found`);
const answerTotal = (a: AnswerDetail) => a.criteria.reduce((t, c) => t + c.earned, 0);
const answerPossible = (a: AnswerDetail) => a.criteria.reduce((t, c) => t + c.possible, 0);

const postJson = <T>(path: string, body?: unknown, method = "POST") =>
  fetchApi<T>(path, { method, ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });

async function fetchOrNull<T>(path: string): Promise<T | null> {
  try {
    return await fetchApi<T>(path);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

const FIRST = ["Ava", "Omar", "Sofia", "Liam", "Noor", "Ethan", "Mila", "Yusuf", "Chloe", "Ravi"];
const LAST = ["Garcia", "Kim", "Nasser", "Brown", "Rossi", "Ali", "Novak", "Silva", "Chen", "Ito"];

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
    };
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

function createMockState() {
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
    rubrics: new Map<string, SaveRubricPayload>(),
    jobs,
    answers: clone(mockAnswers),
    appeals: clone(mockAppeals).map((a): AppealItem => ({ ...a, decision: null })),
    corrections: [] as { examId: string; question: string }[],
    settings: { model: mockModels[0] ?? "qwen2.5:3b", anonymous: true } as AppSettings,
  };
}

let mock = createMockState();
export function resetMockState(): void {
  mock = createMockState();
}

function mockExam(examId: string): Exam {
  const exam = mock.exams.find((e) => e.id === examId);
  if (!exam) throw notFound("Exam");
  return exam;
}

function advanceMockJob(job: GradingJob): GradingJob {
  if (job.status === "done" || job.status === "failed") return job;
  const roster = mock.students.get(job.examId) ?? [];
  if (job.status === "queued") {
    job.status = "running";
    job.progress = 0;
    job.startedAt = new Date().toISOString();
  } else {
    job.progress = Math.min(100, job.progress + 25);
  }
  const graded = Math.floor((job.progress / 100) * roster.length);
  roster.forEach((s, i) => {
    s.status = i < graded ? "graded" : i === graded ? "grading" : "queued";
  });
  if (job.progress >= 100) {
    job.status = "done";
    job.currentStep = null;
    job.finishedAt = new Date().toISOString();
    const exam = mock.exams.find((e) => e.id === job.examId);
    const possible = exam?.maxScore ?? 0;
    roster.forEach((s, i) => {
      s.status = i % 3 === 0 ? "review" : "graded";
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
    const qs = mock.rubrics.get(job.examId)?.parsedRows.map((r) => r.q) ?? ["Q3"];
    job.currentStep = `Reading handwriting · ${student?.code ?? "Student 001"} · ${qs[Math.floor(job.progress / 25) % Math.max(qs.length, 1)] ?? "Q1"}`;
  }
  return job;
}

const KNOWN_CORRECT = ["mitochondria", "cytoplasm", "nucleus", "ribosome", "cell wall"];
function suggestKey(text: string) {
  const options = parseMcOptions(text);
  const lower = text.toLowerCase();
  for (const word of KNOWN_CORRECT) {
    const opt = options.find((o) => o.text.toLowerCase().includes(word));
    if (!opt) continue;
    if (word === "mitochondria" && lower.includes("atp"))
      return { key: opt.letter, confidence: 0.86, rationale: "Mitochondria produce most ATP." };
    if (word === "cytoplasm" && lower.includes("glycolysis"))
      return { key: opt.letter, confidence: 0.81, rationale: "Glycolysis runs in the cytoplasm." };
  }
  return {
    key: options[0]?.letter ?? "A",
    confidence: 0.35,
    rationale: "Low confidence: please check this key.",
  };
}

export const getExams = async (): Promise<Exam[]> =>
  isLiveMode() ? fetchApi<Exam[]>("/api/v1/exams") : mockDelay(clone(mock.exams));

export const getExam = async (examId: string): Promise<Exam> =>
  isLiveMode()
    ? fetchApi<Exam>(`/api/v1/exams/${enc(examId)}`)
    : mockDelay(clone(mockExam(examId)));

export const getStudents = async (examId?: string): Promise<Student[]> =>
  isLiveMode()
    ? fetchApi<Student[]>(`/api/v1/students${examId ? `?examId=${enc(examId)}` : ""}`)
    : mockDelay(
        clone(
          examId ? (mock.students.get(examId) ?? []) : Array.from(mock.students.values()).flat(),
        ),
      );

export const getStudentById = (studentId: string): Student | undefined =>
  Array.from(mock.students.values())
    .flat()
    .find((s) => s.id === studentId);

export async function getReviewQueue(filters?: ReviewQueueFilters): Promise<AnswerDetail[]> {
  const reason = filters?.reason && filters.reason !== "all" ? filters.reason : undefined;
  const question = filters?.question && filters.question !== "all" ? filters.question : undefined;
  if (isLiveMode()) {
    const params = new URLSearchParams();
    if (reason) params.set("reason", reason);
    if (question) params.set("question", question);
    if (filters?.examId) params.set("examId", filters.examId);
    if (filters?.includeReviewed) params.set("includeReviewed", "true");
    const q = params.toString();
    return fetchApi<AnswerDetail[]>(`/api/v1/review/queue${q ? `?${q}` : ""}`);
  }
  let list = [...mock.answers].sort((a, b) => a.priority - b.priority);
  if (!filters?.includeReviewed) list = list.filter((a) => !a.reviewed);
  if (filters?.examId) list = list.filter((a) => a.examId === filters.examId);
  if (reason) list = list.filter((a) => (a.reasons as string[]).includes(reason));
  if (question) list = list.filter((a) => a.question === question);
  return mockDelay(clone(list));
}

export const getAnswerDetail = async (answerId: string): Promise<AnswerDetail | null> =>
  isLiveMode()
    ? fetchOrNull<AnswerDetail>(`/api/v1/review/answers/${enc(answerId)}`)
    : mockDelay(clone(mock.answers.find((a) => a.id === answerId) ?? null));

export async function updateAnswerGrade(
  payload: UpdateAnswerGradePayload,
): Promise<{ success: boolean }> {
  if (isLiveMode())
    return postJson<{ success: boolean }>(
      `/api/v1/review/answers/${enc(payload.answerId)}/grade`,
      payload,
    );
  const answer = mock.answers.find((a) => a.id === payload.answerId);
  if (!answer) throw notFound("Answer");
  for (const c of answer.criteria) {
    const score = payload.scores[c.id];
    if (score === undefined) continue;
    if (score < 0 || score > c.possible)
      throw new ApiError(422, `Score for "${c.label}" must be between 0 and ${c.possible}`);
    if (score !== c.earned)
      mock.corrections.push({ examId: answer.examId, question: answer.question });
    c.earned = score;
  }
  answer.reviewed = true;
  const exam = mock.exams.find((e) => e.id === answer.examId);
  if (exam)
    exam.needsReview = mock.answers.filter((a) => a.examId === exam.id && !a.reviewed).length;
  return mockDelay({ success: true });
}

export async function getNextSuggested(examId?: string): Promise<NextSuggested> {
  if (isLiveMode())
    return fetchApi<NextSuggested>(
      `/api/v1/review/next-suggested${examId ? `?examId=${enc(examId)}` : ""}`,
    );
  const pending = mock.answers.filter((a) => !a.reviewed && (!examId || a.examId === examId));
  const minConf = (a: AnswerDetail) => Math.min(1, ...a.criteria.map((c) => c.confidence));
  const pick = [...pending].sort((a, b) => minConf(a) - minConf(b))[0];
  if (!pick) return mockDelay({ answerId: null, reason: "Nothing left to review" });
  const graded = new Set(mock.corrections.map((c) => c.question));
  return mockDelay({
    answerId: pick.id,
    reason: `Low confidence on ${pick.question} (${Math.round(minConf(pick) * 100)}%)${graded.has(pick.question) ? "" : " and unlike answers you already graded"}`,
  });
}

export async function getCorrectionStats(examId?: string): Promise<CorrectionStats> {
  if (isLiveMode())
    return fetchApi<CorrectionStats>(
      `/api/v1/corrections/stats${examId ? `?examId=${enc(examId)}` : ""}`,
    );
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

export const getAppeals = async (): Promise<AppealItem[]> =>
  isLiveMode() ? fetchApi<AppealItem[]>("/api/v1/appeals") : mockDelay(clone(mock.appeals));

export const getAppealDetail = async (appealId: string): Promise<AppealItem | null> =>
  isLiveMode()
    ? fetchOrNull<AppealItem>(`/api/v1/appeals/${enc(appealId)}`)
    : mockDelay(clone(mock.appeals.find((a) => a.id === appealId) ?? null));

export async function createAppeal(payload: CreateAppealPayload): Promise<AppealItem> {
  if (isLiveMode()) return postJson<AppealItem>("/api/v1/appeals", payload);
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

export async function reevaluateAppeal(appealId: string): Promise<ReevaluateAppealResponse> {
  if (isLiveMode())
    return postJson<ReevaluateAppealResponse>(`/api/v1/appeals/${enc(appealId)}/reevaluate`);
  const item = mock.appeals.find((a) => a.id === appealId);
  if (!item) throw notFound("Appeal");
  const answer = mock.answers.find((a) => a.id === item.answerId);
  const comparison: AppealComparisonRow[] = (answer?.criteria ?? []).map((c) => {
    const bump = c.confidence < 0.65 && c.earned < c.possible ? 1 : 0;
    const reevaluated = c.earned + bump;
    return {
      criterionId: c.id,
      label: c.label,
      original: c.earned,
      reevaluated,
      possible: c.possible,
      delta: bump,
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
    ? `Re-evaluation suggested score changes on ${changed.map((r) => `${r.criterionId} (${r.label}): ${r.original} -> ${r.reevaluated}/${r.possible}`).join("; ")}.`
    : "Same criteria met on re-evaluation. No score changes.";
  Object.assign(item, { original, reevaluated, status, justification, comparison, decision: null });
  return mockDelay(
    { appealId, original, reevaluated, status, justification, comparison: clone(comparison) },
    1000,
  );
}

export async function decideAppeal(
  appealId: string,
  payload: AppealDecisionPayload,
): Promise<AppealItem> {
  if (isLiveMode())
    return postJson<AppealItem>(`/api/v1/appeals/${enc(appealId)}/decision`, payload);
  const item = mock.appeals.find((a) => a.id === appealId);
  if (!item) throw notFound("Appeal");
  if (item.reevaluated == null) throw new ApiError(409, "Appeal has not been re-evaluated yet");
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

export const getClassAnalytics = async (examId?: string): Promise<ClassAnalytics> =>
  isLiveMode()
    ? fetchApi<ClassAnalytics>(`/api/v1/analytics${examId ? `?examId=${enc(examId)}` : ""}`)
    : mockDelay(clone(mockAnalytics));

const EXPORT_EXT: Record<ExportFormat, string> = { html: "html", json: "json", csv: "zip" };

export async function exportAnalytics(format: ExportFormat, examId?: string): Promise<string> {
  const base = `gradeassist-report${examId ? `-${examId}` : ""}`;
  if (isLiveMode()) {
    const params = new URLSearchParams({ format, ...(examId ? { examId } : {}) });
    return downloadFile(
      `/api/v1/analytics/export?${params.toString()}`,
      `${base}.${EXPORT_EXT[format]}`,
    );
  }
  const content =
    format === "json"
      ? JSON.stringify({ examId: examId ?? null, ...mockAnalytics }, null, 2)
      : format === "csv"
        ? ["topic,score", ...mockAnalytics.topics.map((t) => `"${t.topic}",${t.score}`)].join("\n")
        : `<!DOCTYPE html><html><head><meta charset="utf-8"><title>Class report</title></head><body><h1>Class report</h1><p>${mockAnalytics.summary}</p><ul>${mockAnalytics.topics.map((t) => `<li>${t.topic}: ${t.score}%</li>`).join("")}</ul></body></html>`;
  const name = format === "csv" ? `${base}-topics.csv` : `${base}.${format}`;
  const mime = format === "json" ? "application/json" : format === "csv" ? "text/csv" : "text/html";
  await mockDelay(null, 150);
  saveBlob(new Blob([content], { type: mime }), name);
  return name;
}

export const getAvailableModels = async (): Promise<string[]> =>
  isLiveMode() ? fetchApi<string[]>("/api/v1/settings/models") : mockDelay([...mockModels]);

export const getSettings = async (): Promise<AppSettings> =>
  isLiveMode() ? fetchApi<AppSettings>("/api/v1/settings") : mockDelay({ ...mock.settings });

export async function updateSettings(patch: Partial<AppSettings>): Promise<AppSettings> {
  if (isLiveMode()) return postJson<AppSettings>("/api/v1/settings", patch, "PUT");
  if (patch.model !== undefined && !mockModels.includes(patch.model)) {
    throw new ApiError(422, `Model "${patch.model}" is not installed`);
  }
  mock.settings = { ...mock.settings, ...patch };
  return mockDelay({ ...mock.settings });
}

export const getOllamaStatus = async (): Promise<OllamaStatus> =>
  isLiveMode()
    ? fetchApi<OllamaStatus>("/api/v1/settings/ollama/status")
    : mockDelay({
        connected: true,
        baseUrl: "http://localhost:11434",
        model: mock.settings.model,
        modelAvailable: mockModels.includes(mock.settings.model),
        version: "0.13.0",
        error: null,
      });

export async function uploadExamSubmissions(
  payload: UploadExamPayload,
  files: File[] = [],
): Promise<UploadExamResponse> {
  if (isLiveMode()) {
    if (!files.length) return postJson<UploadExamResponse>("/api/v1/exams/upload", payload);
    const form = new FormData();
    form.append("payload", JSON.stringify(payload));
    for (const file of files) form.append("files", file, file.name);
    return fetchApi<UploadExamResponse>("/api/v1/exams/upload", { method: "POST", body: form });
  }
  const byName = new Map(files.map((f) => [f.name, f]));
  if (files.length) {
    for (const sub of payload.submissions) {
      for (const name of sub.fileNames) {
        if (!byName.has(name)) throw new ApiError(400, `No file sent for "${name}"`);
        if (!byName.get(name)?.type.startsWith("image/"))
          throw new ApiError(400, `"${name}" is not a readable image`);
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
    date: new Date().toISOString().slice(0, 10),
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
      const f = byName.get(fileName);
      const warnings = [
        ...(f && f.size > 0 && f.size < 30_000 ? ["Low resolution — consider retaking"] : []),
        ...(f && /blur/i.test(f.name) ? ["Looks blurry"] : []),
        ...(f && /skew/i.test(f.name) ? ["Page is skewed"] : []),
      ];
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

export const getDefaultRubricText = (): string => (isLiveMode() ? "" : mockDefaultRubricText);

export async function parseRubric(rawCriteria: string): Promise<ParseRubricResponse> {
  if (isLiveMode()) return postJson<ParseRubricResponse>("/api/v1/rubric/parse", { rawCriteria });
  const parsed = parseRubricText(rawCriteria);
  if (!parsed.parsedRows.length && !parsed.mcQuestions.length) {
    await mockDelay(null, 150);
    throw new ApiError(
      422,
      'Nothing could be parsed. Start each question like "Q3 (5 pts, Topic): ..."',
    );
  }
  return mockDelay(parsed, 400);
}

export async function saveExamRubric(payload: SaveRubricPayload): Promise<{ success: boolean }> {
  if (isLiveMode())
    return postJson<{ success: boolean }>(`/api/v1/exams/${enc(payload.examId)}/rubric`, payload);
  const exam = mockExam(payload.examId);
  mock.rubrics.set(exam.id, clone(payload));
  const written = payload.parsedRows.reduce(
    (t, r) => t + r.items.reduce((s, [, p]) => s + p, 0),
    0,
  );
  const mc = parseRubricText(payload.rawCriteria).mcQuestions.reduce((t, q) => t + q.points, 0);
  exam.maxScore = written + mc;
  for (const s of mock.students.get(exam.id) ?? []) s.possible = exam.maxScore;
  return mockDelay({ success: true });
}

export async function uploadAnswerKey(
  examId: string,
  file: File,
): Promise<AnswerKeyUploadResponse> {
  if (isLiveMode()) {
    const form = new FormData();
    form.append("file", file, file.name);
    return fetchApi<AnswerKeyUploadResponse>(`/api/v1/exams/${enc(examId)}/answer-key/upload`, {
      method: "POST",
      body: form,
    });
  }
  mockExam(examId);
  const raw = typeof file.text === "function" ? await file.text() : await new Response(file).text();
  const keys = parseAnswerKeyText(raw);
  if (!keys.length) throw new ApiError(422, "The file has no valid answer keys");
  return mockDelay({ mcKeys: keys.map((k) => ({ ...k, confirmed: true })) });
}

export async function suggestAnswerKeys(
  examId: string,
  rawCriteria?: string,
): Promise<AnswerKeySuggestResponse> {
  if (isLiveMode()) {
    return postJson<AnswerKeySuggestResponse>(
      `/api/v1/exams/${enc(examId)}/answer-key/suggest`,
      rawCriteria !== undefined ? { rawCriteria } : {},
    );
  }
  mockExam(examId);
  const { mcQuestions } = parseRubricText(
    rawCriteria ?? mock.rubrics.get(examId)?.rawCriteria ?? "",
  );
  const suggestions = mcQuestions.map((q) => ({ q: q.q, ...suggestKey(q.text) }));
  return mockDelay(
    { mcKeys: suggestions.map((s) => ({ q: s.q, key: s.key, confirmed: false })), suggestions },
    800,
  );
}

export async function startGrading(examId: string): Promise<StartGradingResponse> {
  if (isLiveMode()) return postJson<StartGradingResponse>(`/api/v1/exams/${enc(examId)}/grade`);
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
    if (missing.length)
      throw new ApiError(409, `Multiple-choice keys not confirmed: ${missing.join(", ")}`);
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

export async function getJob(jobId: string): Promise<GradingJob> {
  if (isLiveMode()) return fetchApi<GradingJob>(`/api/v1/jobs/${enc(jobId)}`);
  const job = mock.jobs.get(jobId);
  if (!job) throw notFound("Job");
  return mockDelay(clone(advanceMockJob(job)));
}

export async function getLatestJob(examId: string): Promise<GradingJob | null> {
  if (isLiveMode()) return fetchOrNull<GradingJob>(`/api/v1/exams/${enc(examId)}/jobs/latest`);
  const jobId = mockExam(examId).latestJobId;
  const job = jobId ? mock.jobs.get(jobId) : undefined;
  return mockDelay(job ? clone(advanceMockJob(job)) : null);
}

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
  getSettings,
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
