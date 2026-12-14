import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ChevronRight, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { api, describeError, type FlagReason } from "@/api";
import { useApp } from "@/components/app/app-context";
import {
  PageHeader,
  StatusBadge,
  ListSkeleton,
  EmptyState,
  ErrorState,
  btn,
} from "@/components/app/ui";

interface ReviewSearch {
  examId?: string;
}

export const Route = createFileRoute("/review/")({
  validateSearch: (search: Record<string, unknown>): ReviewSearch =>
    typeof search["examId"] === "string" && search["examId"] ? { examId: search["examId"] } : {},
  head: () => ({
    meta: [
      { title: "Review queue · GradeAssist" },
      { name: "description", content: "Answers flagged for your review, sorted by priority." },
      { property: "og:title", content: "Review queue · GradeAssist" },
      {
        property: "og:description",
        content: "Answers flagged for your review, sorted by priority.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Review,
});

const REASONS: FlagReason[] = [
  "Unclear handwriting",
  "Ambiguous mark",
  "Grade depends on unclear word",
  "Possible instruction in answer",
];

function Review() {
  const { examId } = Route.useSearch();
  const nav = useNavigate();
  const { anonymous } = useApp();
  const [reason, setReason] = useState("all");
  const [question, setQuestion] = useState("all");
  const [suggesting, setSuggesting] = useState(false);

  const exams = useQuery({ queryKey: ["exams"], queryFn: () => api.listExams() });
  // Unfiltered list: feeds the question dropdown so it doesn't collapse once a filter is set.
  const base = { ...(examId ? { examId } : {}) };
  const all = useQuery({ queryKey: ["queue", base], queryFn: () => api.listReviewQueue(base) });
  const filters = {
    ...base,
    ...(reason !== "all" ? { reason } : {}),
    ...(question !== "all" ? { question } : {}),
  };
  const q = useQuery({
    queryKey: ["queue", filters],
    queryFn: () => api.listReviewQueue(filters),
  });
  const students = useQuery({
    queryKey: ["students", examId ?? "all"],
    queryFn: () => api.listStudents(examId),
    enabled: !anonymous,
  });

  const items = q.data ?? [];
  const questions = [...new Set((all.data ?? []).map((a) => a.question))].sort();
  const nameOf = (studentId: string) => students.data?.find((s) => s.id === studentId)?.name;

  const gradeNext = async () => {
    setSuggesting(true);
    try {
      const next = await api.nextSuggested(examId);
      if (next.answerId) nav({ to: "/review/$answerId", params: { answerId: next.answerId } });
      else toast(next.reason || "Nothing left to review");
    } catch (err) {
      toast.error("Couldn't pick the next answer", { description: describeError(err) });
    } finally {
      setSuggesting(false);
    }
  };

  const sel =
    "min-h-11 rounded-xl border bg-card px-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
  return (
    <>
      <PageHeader
        title="Review queue"
        subtitle="You stay in control — check anything the system is unsure about."
        action={
          <button
            type="button"
            onClick={gradeNext}
            disabled={suggesting}
            className={btn.accent + " disabled:opacity-50"}
          >
            <Sparkles className="h-5 w-5" />
            Grade next suggested
          </button>
        }
      />
      <div className="mb-4 flex flex-wrap gap-3">
        <select
          aria-label="Filter by exam"
          value={examId ?? ""}
          onChange={(e) => {
            setQuestion("all");
            nav({ to: "/review", search: e.target.value ? { examId: e.target.value } : {} });
          }}
          className={sel + " max-w-full"}
        >
          <option value="">All exams</option>
          {(exams.data ?? []).map((e) => (
            <option key={e.id} value={e.id}>
              {[e.course, e.title].filter(Boolean).join(" · ")}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className={sel + " max-w-full"}
        >
          <option value="all">All reasons</option>
          {REASONS.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        <select
          aria-label="Filter by question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          className={sel}
        >
          <option value="all">All questions</option>
          {questions.map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {q.isLoading ? (
        <ListSkeleton rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          title="All caught up"
          text={
            reason !== "all" || question !== "all"
              ? "No answers match these filters."
              : "No flagged answers are waiting for review."
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {items.map((a) => {
            const label = (!anonymous && nameOf(a.studentId)) || a.studentCode || "Student";
            return (
              <Link
                key={a.id}
                to="/review/$answerId"
                params={{ answerId: a.id }}
                className="group flex min-w-0 items-center justify-between gap-3 rounded-2xl border bg-card p-5 shadow-card transition hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground">
                    #{a.priority} · {a.question} · {label}
                  </p>
                  <p className="truncate font-medium">{a.questionText}</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {a.reasons.map((r) => (
                      <StatusBadge key={r} tone={r.startsWith("Possible") ? "danger" : "warning"}>
                        {r}
                      </StatusBadge>
                    ))}
                  </div>
                </div>
                <ChevronRight className="h-5 w-5 shrink-0 text-muted-foreground group-hover:text-primary" />
              </Link>
            );
          })}
        </div>
      )}
    </>
  );
}
