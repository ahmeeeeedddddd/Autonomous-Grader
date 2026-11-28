import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { api } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, StatusBadge, ListSkeleton, EmptyState, ErrorState } from "@/components/app/ui";

export const Route = createFileRoute("/review/")({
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

function Review() {
  const q = useQuery({ queryKey: ["queue"], queryFn: api.listReviewQueue });
  const { anonymous } = useApp();
  const [reason, setReason] = useState("all");
  const [question, setQuestion] = useState("all");
  const all = q.data ?? [];
  const items = all.filter(
    (a) =>
      (reason === "all" || a.reasons.includes(reason as never)) &&
      (question === "all" || a.question === question),
  );
  const sel =
    "min-h-11 rounded-xl border bg-card px-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
  return (
    <>
      <PageHeader
        title="Review queue"
        subtitle="You stay in control — check anything the system is unsure about."
      />
      <div className="mb-4 flex flex-wrap gap-3">
        <select
          aria-label="Filter by reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className={sel}
        >
          <option value="all">All reasons</option>
          {[
            "Unclear handwriting",
            "Ambiguous mark",
            "Grade depends on unclear word",
            "Possible instruction in answer",
          ].map((r) => (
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
          {[...new Set(all.map((a) => a.question))].sort().map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {q.isLoading ? (
        <ListSkeleton rows={4} />
      ) : q.isError ? (
        <ErrorState onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState title="All caught up" text="No answers match these filters." />
      ) : (
        <div className="grid gap-3">
          {items.map((a) => {
            const s = api.studentById(a.studentId);
            return (
              <Link
                key={a.id}
                to="/review/$answerId"
                params={{ answerId: a.id }}
                className="group flex items-center justify-between gap-3 rounded-2xl border bg-card p-5 shadow-card transition hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground">
                    #{a.priority} · {a.question} · {anonymous ? s?.code : s?.name}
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
