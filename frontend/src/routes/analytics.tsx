import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Download } from "lucide-react";
import { toast } from "sonner";
import { api, describeError, type ExportFormat } from "@/api";
import {
  ActionBtn,
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
  Skeleton,
} from "@/components/app/ui";
import { pageMeta } from "@/lib/utils";

export const Route = createFileRoute("/analytics")({
  head: () =>
    pageMeta("Class analytics", "Strong and weak topics, misconceptions and common wrong answers."),
  component: Analytics,
});

const FORMATS: ExportFormat[] = ["html", "json", "csv"];

function Analytics() {
  const exams = useQuery({ queryKey: ["exams"], queryFn: () => api.listExams() });
  const [picked, setPicked] = useState<string | null>(null);
  const examId =
    picked ?? exams.data?.find((e) => e.graded > 0)?.id ?? exams.data?.[0]?.id ?? undefined;
  const exam = exams.data?.find((e) => e.id === examId);

  const q = useQuery({
    queryKey: ["analytics", examId ?? "all"],
    queryFn: () => api.getAnalytics(examId),
    enabled: !exams.isLoading,
  });
  const d = q.data;
  const exporter = useMutation({
    mutationFn: (format: ExportFormat) => api.exportAnalytics(format, examId),
    onSuccess: (name) => toast.success("Report downloaded", { description: name }),
    onError: (err) => toast.error("Export failed", { description: describeError(err) }),
  });

  const empty = d && !d.topics.length && !d.misconceptions.length && !d.mcWrong.length;
  return (
    <>
      <PageHeader
        title="Class analytics"
        subtitle={exam ? [exam.course, exam.title].filter(Boolean).join(" · ") : "All exams"}
        action={
          <div className="flex flex-wrap gap-2" role="group" aria-label="Export report">
            {FORMATS.map((format) => (
              <ActionBtn
                key={format}
                variant={format === "html" ? "primary" : "outline"}
                onClick={() => exporter.mutate(format)}
                disabled={!examId || exporter.isPending || !d || Boolean(empty)}
                loading={exporter.isPending && exporter.variables === format}
                aria-label={`Export report as ${format.toUpperCase()}`}
                icon={<Download className="h-5 w-5" />}
              >
                {format.toUpperCase()}
              </ActionBtn>
            ))}
          </div>
        }
      />
      {(exams.data?.length ?? 0) > 0 && (
        <div className="mb-4">
          <label htmlFor="exam" className="sr-only">
            Exam
          </label>
          <select
            id="exam"
            value={examId ?? ""}
            onChange={(e) => setPicked(e.target.value)}
            className="min-h-11 w-full max-w-md rounded-xl border bg-card px-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {exams.data?.map((e) => (
              <option key={e.id} value={e.id}>
                {[e.course, e.title].filter(Boolean).join(" · ")}
              </option>
            ))}
          </select>
        </div>
      )}
      {exams.isError ? (
        <ErrorState error={exams.error} onRetry={() => exams.refetch()} />
      ) : exams.data && !exams.data.length ? (
        <EmptyState title="No exams yet" text="Analytics appear once an exam has been graded." />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <div className="grid gap-4 lg:grid-cols-2" aria-busy="true">
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
        </div>
      ) : empty ? (
        <EmptyState title="No results yet" text="Grade some answers to see class analytics." />
      ) : (
        <>
          <Panel className="mb-4">
            <p className="font-medium">Summary</p>
            <p className="mt-1 text-muted-foreground">{d.summary}</p>
          </Panel>
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel>
              <p className="mb-4 font-medium">Topic strength</p>
              <div className="space-y-3">
                {d.topics.map((t) => (
                  <div key={t.topic}>
                    <div className="mb-1 flex justify-between text-sm">
                      <span>{t.topic}</span>
                      <span>
                        {t.score}% {t.score >= 70 ? "· strong" : "· weak"}
                      </span>
                    </div>
                    <div className="h-3 rounded-full bg-muted">
                      <div
                        className={
                          "h-full rounded-full " + (t.score >= 70 ? "bg-accent" : "bg-warning")
                        }
                        style={{ width: `${t.score}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
            <Panel>
              <p className="mb-4 font-medium">Most chosen wrong options</p>
              {!d.mcWrong.length ? (
                <p className="text-sm text-muted-foreground">No multiple-choice data.</p>
              ) : (
                d.mcWrong.map((m) => (
                  <div
                    key={`${m.q}-${m.option}`}
                    className="flex justify-between border-b py-3 last:border-0"
                  >
                    <span>
                      {m.q} · {m.option}
                    </span>
                    <span className="font-medium">{m.pct}%</span>
                  </div>
                ))
              )}
            </Panel>
          </div>
          <h2 className="mb-3 mt-6 text-lg font-semibold">Common misconceptions</h2>
          {!d.misconceptions.length ? (
            <p className="text-sm text-muted-foreground">No common misconceptions found.</p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-3">
              {d.misconceptions.map((m) => (
                <Panel key={m.text}>
                  <p className="text-3xl font-semibold text-primary">{m.pct}%</p>
                  <p className="mt-1">{m.text}</p>
                </Panel>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}
