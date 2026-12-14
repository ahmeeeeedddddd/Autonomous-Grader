import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { XCircle } from "lucide-react";
import { api, type GradingJob } from "@/api";
import { useApp } from "@/components/app/app-context";
import {
  PageHeader,
  Panel,
  StatusBadge,
  ListSkeleton,
  EmptyState,
  ErrorState,
  Skeleton,
  btn,
} from "@/components/app/ui";

export const Route = createFileRoute("/exams/$examId/progress")({
  head: () => ({
    meta: [
      { title: "Grading progress · GradeAssist" },
      { name: "description", content: "Track grading progress for each student." },
      { property: "og:title", content: "Grading progress · GradeAssist" },
      { property: "og:description", content: "Track grading progress for each student." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Progress,
});

const tone = {
  graded: ["success", "Graded"],
  grading: ["info", "Grading"],
  queued: ["neutral", "Queued"],
  review: ["warning", "Needs review"],
} as const;

const jobTone = {
  queued: ["neutral", "Queued"],
  running: ["info", "Grading"],
  done: ["success", "Done"],
  failed: ["danger", "Failed"],
} as const;

const POLL_MS = 2000;
const isActive = (job: GradingJob | null | undefined) =>
  job?.status === "queued" || job?.status === "running";

function Progress() {
  const { examId } = Route.useParams();
  const { anonymous, setAnonymous } = useApp();
  const qc = useQueryClient();
  const exam = useQuery({ queryKey: ["exam", examId], queryFn: () => api.getExam(examId) });
  const job = useQuery({
    queryKey: ["job", examId],
    queryFn: () => api.getLatestJob(examId),
    refetchInterval: (q) => (isActive(q.state.data) ? POLL_MS : false),
  });
  const running = isActive(job.data);
  const st = useQuery({
    queryKey: ["students", examId],
    queryFn: () => api.listStudents(examId),
    refetchInterval: running ? POLL_MS : false,
  });

  // When the job finishes, refresh everything that depends on its results once.
  const lastStatus = useRef<string | undefined>(undefined);
  useEffect(() => {
    const status = job.data?.status;
    if (lastStatus.current && lastStatus.current !== status && !isActive(job.data)) {
      qc.invalidateQueries({ queryKey: ["exam", examId] });
      qc.invalidateQueries({ queryKey: ["exams"] });
      qc.invalidateQueries({ queryKey: ["students", examId] });
      qc.invalidateQueries({ queryKey: ["queue"] });
    }
    lastStatus.current = status;
  }, [job.data, examId, qc]);

  const pct = Math.max(0, Math.min(100, Math.round(job.data?.progress ?? 0)));
  const possibleFallback = exam.data?.maxScore;

  return (
    <>
      <PageHeader
        title="Grading progress"
        subtitle={
          exam.data
            ? [exam.data.course, exam.data.title].filter(Boolean).join(" · ")
            : exam.isError
              ? "Exam unavailable"
              : "Loading…"
        }
        action={
          <Link to="/review" search={{ examId }} className={btn.primary}>
            Open review queue
          </Link>
        }
      />
      {exam.isError && (
        <div className="mb-4">
          <ErrorState error={exam.error} onRetry={() => exam.refetch()} />
        </div>
      )}
      <Panel className="mb-4">
        {job.isLoading ? (
          <Skeleton className="h-16" />
        ) : job.isError ? (
          <ErrorState error={job.error} onRetry={() => job.refetch()} />
        ) : !job.data ? (
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-muted-foreground">Grading hasn't started for this exam yet.</p>
            <Link to="/exams/$examId/rubric" params={{ examId }} className={btn.outline}>
              Set up rubric
            </Link>
          </div>
        ) : (
          <>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="flex items-center gap-2">
                <StatusBadge tone={jobTone[job.data.status][0]}>
                  {jobTone[job.data.status][1]}
                </StatusBadge>
                <span aria-live="polite">
                  {job.data.status === "done"
                    ? "All pages graded."
                    : (job.data.currentStep ?? "Waiting to start…")}
                </span>
              </span>
              <span className="font-medium">{pct}%</span>
            </div>
            <div
              className="h-3 overflow-hidden rounded-full bg-muted"
              role="progressbar"
              aria-label="Grading progress"
              aria-valuenow={pct}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <div
                className={
                  "h-full rounded-full transition-all " +
                  (job.data.status === "failed" ? "bg-destructive" : "bg-primary")
                }
                style={{ width: `${pct}%` }}
              />
            </div>
            {job.data.status === "failed" && (
              <p role="alert" className="mt-3 flex items-start gap-2 text-sm text-destructive">
                <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                {job.data.error || "Grading failed."}
              </p>
            )}
          </>
        )}
        <label className="mt-4 flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span>
            <span className="font-medium">Anonymous grading</span>
            <span className="block text-sm text-muted-foreground">
              Hide student names while grading
            </span>
          </span>
          <input
            type="checkbox"
            checked={anonymous}
            onChange={(e) => setAnonymous(e.target.checked)}
            className="h-6 w-6 accent-primary"
          />
        </label>
      </Panel>
      {st.isLoading ? (
        <ListSkeleton rows={5} />
      ) : st.isError ? (
        <ErrorState error={st.error} onRetry={() => st.refetch()} />
      ) : !st.data?.length ? (
        <EmptyState title="No students" text="No submissions were uploaded for this exam." />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {st.data.map((s) => {
            const [t, l] = tone[s.status] ?? tone.queued;
            const possible = s.possible ?? possibleFallback;
            return (
              <Panel key={s.id} className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate font-medium">{anonymous ? s.code : s.name}</p>
                  <p className="text-sm text-muted-foreground">
                    {s.score ?? "—"} / {possible ? possible : "—"} pts
                  </p>
                </div>
                <StatusBadge tone={t}>{l}</StatusBadge>
              </Panel>
            );
          })}
        </div>
      )}
    </>
  );
}
