import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetMockState } from "@/api";
import { Route as IndexRoute } from "@/routes/index";
import { Route as UploadRoute } from "@/routes/upload";
import { Route as RubricRoute } from "@/routes/exams.$examId.rubric";
import { Route as ProgressRoute } from "@/routes/exams.$examId.progress";
import { Route as ReviewIndexRoute } from "@/routes/review.index";
import { Route as ReviewDetailRoute } from "@/routes/review.$answerId";
import { Route as AppealsIndexRoute } from "@/routes/appeals.index";
import { Route as AppealDetailRoute } from "@/routes/appeals.$appealId";
import { Route as AnalyticsRoute } from "@/routes/analytics";
import { Route as SettingsRoute } from "@/routes/settings";
import {
  chooseFiles,
  cleanup,
  click,
  findButton,
  findByText,
  renderRoute,
  selectOption,
  typeInto,
  waitFor,
} from "./render-route";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("GradeAssist screens", () => {
  beforeEach(() => {
    resetMockState();
    if (typeof URL.createObjectURL !== "function") {
      Object.defineProperty(URL, "createObjectURL", {
        configurable: true,
        writable: true,
        value: () => "blob:mock-preview",
      });
    }
    if (typeof URL.revokeObjectURL !== "function") {
      Object.defineProperty(URL, "revokeObjectURL", {
        configurable: true,
        writable: true,
        value: () => {},
      });
    }
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders dashboard exams list in mock mode", async () => {
    await renderRoute(IndexRoute, "/", "/");
    expect(await findByText("Dashboard")).toBeTruthy();
    expect(await findByText("Midterm Exam")).toBeTruthy();
    expect(await findByText("Ready for review")).toBeTruthy();
  });

  it("uploads pages on Upload screen and navigates to the new exam rubric", async () => {
    const { container } = await renderRoute(UploadRoute, "/upload", "/upload");
    const titleInput = await waitFor(() => container.querySelector<HTMLInputElement>("input#t"));
    await typeInto(titleInput, "BIO 101 Demo");
    const fileInput = await waitFor(() =>
      container.querySelector<HTMLInputElement>('input[aria-label="Add pages for Student 001"]'),
    );
    const img = new File([new Uint8Array(32_000)], "demo_01_p1.png", { type: "image/png" });
    await chooseFiles(fileInput, [img]);
    expect(await findByText("Student 001 · 1 page(s)")).toBeTruthy();
    await click(await findButton("Upload & continue"));
    expect(await findByText("Navigated away")).toBeTruthy();
  });

  it("parses rubric, suggests/confirms MCQ keys, and starts grading on Rubric screen", async () => {
    await renderRoute(RubricRoute, "/exams/$examId/rubric", "/exams/bio-101-mid/rubric");
    expect(await findByText("Rubric setup")).toBeTruthy();
    await click(await findButton("Parse"));
    expect(await findByText("Naming osmosis")).toBeTruthy();
    await click(await findButton("Suggest answers with AI"));
    expect(await findByText(/Mitochondria produce most ATP/)).toBeTruthy();
    await click(await findButton("Confirm key for Q1"));
    await click(await findButton("Confirm key for Q2"));
    const startBtn = await waitFor(() => {
      const btn = Array.from(document.querySelectorAll("button")).find((b) =>
        (b.textContent ?? "").includes("Save & start grading"),
      );
      return btn && !btn.disabled ? btn : null;
    });
    await click(startBtn);
    expect(await findByText("Navigated away")).toBeTruthy();
  });

  it("toggles anonymous mode on Progress screen", async () => {
    const { container } = await renderRoute(
      ProgressRoute,
      "/exams/$examId/progress",
      "/exams/bio-101-mid/progress",
    );
    expect(await findByText("Student 014")).toBeTruthy();
    const toggle = await waitFor(() =>
      container.querySelector<HTMLInputElement>('input[type="checkbox"]'),
    );
    await click(toggle);
    expect(await findByText("Maya Thompson")).toBeTruthy();
  });

  it("filters review queue and handles override + appeal creation on Answer detail", async () => {
    const { container } = await renderRoute(ReviewIndexRoute, "/review/", "/review/");
    expect(await findByText("Review queue")).toBeTruthy();
    expect(await findByText(/Grade depends on unclear word/)).toBeTruthy();
    const reasonSelect = await waitFor(() =>
      container.querySelector<HTMLSelectElement>('select[aria-label="Filter by reason"]'),
    );
    await selectOption(reasonSelect, "Ambiguous mark");
    expect(await findByText(/Which organelle produces ATP/)).toBeTruthy();
    cleanup();

    const detail = await renderRoute(ReviewDetailRoute, "/review/$answerId", "/review/a1");
    expect(await findByText(/Uncertain word: "osm\?sis"/)).toBeTruthy();
    const scoreInput = await waitFor(() =>
      detail.container.querySelector<HTMLInputElement>(
        'input[aria-label="Score for Names the correct process"]',
      ),
    );
    await typeInto(scoreInput, "2");
    await click(await findButton("Override"));
    expect(await findByText("Navigated away")).toBeTruthy();
  });

  it("lists appeals and runs re-evaluate + decision on Appeal detail", async () => {
    await renderRoute(AppealsIndexRoute, "/appeals/", "/appeals/");
    expect(await findByText(/I wrote 'structure' clearly/)).toBeTruthy();
    cleanup();

    await renderRoute(AppealDetailRoute, "/appeals/$appealId", "/appeals/ap1");
    expect(await findByText("Appeal · Q4")).toBeTruthy();
    await click(await findButton("Re-evaluate"));
    expect(await findByText("Per-criterion comparison")).toBeTruthy();
    await click(await findButton("Accept re-evaluated grade"));
    expect(await findByText("You accepted the re-evaluated grade.")).toBeTruthy();
  });

  it("renders Analytics and Settings screens in mock mode", async () => {
    await renderRoute(AnalyticsRoute, "/analytics", "/analytics");
    expect(await findByText("Class analytics")).toBeTruthy();
    expect(await findByText(/Cell membrane/)).toBeTruthy();
    expect(await findByText(/confused osmosis with diffusion/)).toBeTruthy();
    cleanup();

    await renderRoute(SettingsRoute, "/settings", "/settings");
    expect(await findByText("Connected to local model")).toBeTruthy();
    expect(await findByText(/All processing happens locally/)).toBeTruthy();
  });

  it("shows real Ollama status error and stops progress polling in live mode", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/settings/models")) return jsonResponse([]);
      if (url.endsWith("/api/v1/settings")) {
        return jsonResponse({ model: "qwen2.5:3b", anonymous: true });
      }
      if (url.endsWith("/api/v1/settings/ollama/status")) {
        return jsonResponse({
          connected: false,
          baseUrl: "http://localhost:11434",
          model: "qwen2.5:3b",
          modelAvailable: false,
          version: null,
          error: "Local model not running",
        });
      }
      if (url.endsWith("/api/v1/exams/exam-live")) {
        return jsonResponse({
          id: "exam-live",
          title: "Live Midterm",
          course: "BIO 101",
          date: "2026-12-14",
          status: "review",
          students: 1,
          graded: 1,
          needsReview: 0,
          appeals: 0,
          maxScore: 16,
          latestJobId: "job-live",
        });
      }
      if (url.endsWith("/api/v1/exams/exam-live/jobs/latest")) {
        return jsonResponse({
          id: "job-live",
          examId: "exam-live",
          status: "done",
          progress: 100,
          currentStep: "Grading complete",
          error: null,
          startedAt: "2026-12-14T10:00:00Z",
          finishedAt: "2026-12-14T10:01:00Z",
        });
      }
      if (url.includes("/api/v1/students")) {
        return jsonResponse([
          {
            id: "s1",
            code: "Student 001",
            name: "Amira Saleh",
            status: "graded",
            score: 12,
            possible: 16,
          },
        ]);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    await renderRoute(SettingsRoute, "/settings", "/settings");
    expect(await findByText("Ollama not running")).toBeTruthy();
    cleanup();

    await renderRoute(ProgressRoute, "/exams/$examId/progress", "/exams/exam-live/progress");
    expect(await findByText("All pages graded.")).toBeTruthy();
    expect(await findByText("12 / 16 pts")).toBeTruthy();
    const jobCallsBefore = fetchMock.mock.calls.filter(([u]) =>
      String(u).endsWith("/jobs/latest"),
    ).length;
    await new Promise((r) => setTimeout(r, 100));
    const jobCallsAfter = fetchMock.mock.calls.filter(([u]) =>
      String(u).endsWith("/jobs/latest"),
    ).length;
    expect(jobCallsAfter).toBe(jobCallsBefore);
  });
});
