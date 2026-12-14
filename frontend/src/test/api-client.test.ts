import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  BACKEND_UNREACHABLE,
  MODEL_NOT_RUNNING,
  apiUrl,
  createAppeal,
  decideAppeal,
  describeError,
  getCorrectionStats,
  getJob,
  getNextSuggested,
  getOllamaStatus,
  getReviewQueue,
  getSettings,
  parseRubric,
  reevaluateAppeal,
  startGrading,
  updateAnswerGrade,
  updateSettings,
  uploadExamSubmissions,
} from "@/api";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("API client (live mode)", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("builds URLs and formats network/HTTP errors cleanly", () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/");
    expect(apiUrl("/api/v1/exams")).toBe("http://localhost:8000/api/v1/exams");
    expect(apiUrl("api/v1/exams")).toBe("http://localhost:8000/api/v1/exams");
    expect(apiUrl("https://example.com/a.png")).toBe("https://example.com/a.png");
    expect(apiUrl(null)).toBeNull();

    expect(describeError(new ApiError(0, "down"))).toBe(BACKEND_UNREACHABLE);
    expect(describeError(new TypeError("Failed to fetch"))).toBe(BACKEND_UNREACHABLE);
    expect(describeError(new ApiError(503, MODEL_NOT_RUNNING))).toBe(MODEL_NOT_RUNNING);
    expect(describeError(new ApiError(503, "Ollama offline"))).toBe(
      `${MODEL_NOT_RUNNING}: Ollama offline`,
    );
    expect(describeError(new ApiError(409, "Confirm MCQ keys"))).toBe("Confirm MCQ keys");
  });

  it("maps network failures and FastAPI detail errors to ApiError", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValueOnce(new TypeError("network down")));
    await expect(getSettings()).rejects.toMatchObject({ status: 0, detail: BACKEND_UNREACHABLE });

    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          jsonResponse({ detail: [{ msg: "field required" }, { msg: "invalid value" }] }, 422),
        ),
    );
    await expect(parseRubric("bad")).rejects.toMatchObject({
      status: 422,
      detail: "field required; invalid value",
    });
  });

  it("sends multipart FormData without forcing Content-Type when uploading real images", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    const fetchMock = vi.fn().mockResolvedValueOnce(
      jsonResponse(
        {
          examId: "exam-123",
          status: "processing",
          pages: [
            {
              studentId: 1,
              fileName: "p1.png",
              pageId: "pg-1",
              qualityOk: true,
              warnings: [],
            },
          ],
        },
        201,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File([new Uint8Array([137, 80, 78, 71])], "p1.png", { type: "image/png" });
    const res = await uploadExamSubmissions(
      {
        title: "Midterm",
        submissions: [{ studentId: 1, fileNames: ["p1.png"], name: "Amira Saleh" }],
      },
      [file],
    );

    expect(res.examId).toBe("exam-123");
    expect(res.pages?.[0]?.pageId).toBe("pg-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://localhost:8000/api/v1/exams/upload");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    const headers = new Headers(init.headers);
    expect(headers.has("Content-Type")).toBe(false);
  });

  it("calls rubric, grading job, review, appeals, and settings endpoints with expected methods and params", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ parsedRows: [], mcQuestions: [] }))
      .mockResolvedValueOnce(jsonResponse({ jobId: "job-1", status: "queued" }, 202))
      .mockResolvedValueOnce(
        jsonResponse({
          id: "job-1",
          examId: "exam-1",
          status: "done",
          progress: 100,
          currentStep: "Grading complete",
          error: null,
          startedAt: null,
          finishedAt: null,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse({ success: true }))
      .mockResolvedValueOnce(jsonResponse({ answerId: "a1", reason: "Low confidence" }))
      .mockResolvedValueOnce(jsonResponse({ total: 5, minForCalibration: 5, byQuestion: [] }))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            id: "ap1",
            answerId: "a1",
            studentId: "s1",
            question: "Q4",
            reason: "Re-check",
            original: 1,
            possible: 3,
            status: "open",
          },
          201,
        ),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          appealId: "ap1",
          original: 1,
          reevaluated: 3,
          status: "changed",
          justification: "Fixed",
          comparison: [],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          id: "ap1",
          answerId: "a1",
          studentId: "s1",
          question: "Q4",
          reason: "Re-check",
          original: 1,
          possible: 3,
          reevaluated: 3,
          status: "changed",
          decision: "accepted",
        }),
      )
      .mockResolvedValueOnce(jsonResponse({ model: "qwen2.5:3b", anonymous: true }))
      .mockResolvedValueOnce(jsonResponse({ model: "qwen2.5:3b", anonymous: false }))
      .mockResolvedValueOnce(
        jsonResponse({
          connected: true,
          baseUrl: "http://localhost:11434",
          model: "qwen2.5:3b",
          modelAvailable: true,
          version: "0.13.0",
          error: null,
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    await parseRubric("Q3 (5 pts, Osmosis): ...");
    expect((await startGrading("exam-1")).jobId).toBe("job-1");
    expect((await getJob("job-1")).status).toBe("done");
    await getReviewQueue({
      reason: "Unclear handwriting",
      question: "Q3",
      examId: "exam-1",
      includeReviewed: true,
    });
    await updateAnswerGrade({ answerId: "a1", scores: { c1: 2 }, comment: "Clear" });
    expect((await getNextSuggested("exam-1")).answerId).toBe("a1");
    expect((await getCorrectionStats("exam-1")).total).toBe(5);
    expect((await createAppeal({ answerId: "a1", reason: "Re-check" })).id).toBe("ap1");
    expect((await reevaluateAppeal("ap1")).status).toBe("changed");
    expect((await decideAppeal("ap1", { accept: true })).decision).toBe("accepted");
    expect((await getSettings()).model).toBe("qwen2.5:3b");
    expect((await updateSettings({ anonymous: false })).anonymous).toBe(false);
    expect((await getOllamaStatus()).connected).toBe(true);

    const queueUrl = fetchMock.mock.calls[3]?.[0] as string;
    expect(queueUrl).toContain("/api/v1/review/queue?");
    expect(queueUrl).toContain("reason=Unclear+handwriting");
    expect(queueUrl).toContain("question=Q3");
    expect(queueUrl).toContain("examId=exam-1");
    expect(queueUrl).toContain("includeReviewed=true");
  });
});
