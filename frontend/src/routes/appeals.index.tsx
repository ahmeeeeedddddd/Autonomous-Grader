import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { api } from "@/api";
import { appealBadge } from "@/components/app/appeal-status";
import { useApp } from "@/components/app/app-context";
import { EmptyState, ErrorState, ListSkeleton, PageHeader, StatusBadge } from "@/components/app/ui";
import { pageMeta } from "@/lib/utils";

export const Route = createFileRoute("/appeals/")({
  head: () => pageMeta("Appeals", "Student appeals on contested marks."),
  component: Appeals,
});

function Appeals() {
  const q = useQuery({ queryKey: ["appeals"], queryFn: () => api.listAppeals() });
  const students = useQuery({ queryKey: ["students", "all"], queryFn: () => api.listStudents() });
  const { anonymous } = useApp();
  const label = (studentId: string) => {
    const s = students.data?.find((x) => x.id === studentId);
    return !s ? (students.isLoading ? "…" : "Student") : anonymous ? s.code : s.name;
  };
  return (
    <>
      <PageHeader title="Appeals" subtitle="Contested marks from students." />
      {q.isLoading ? (
        <ListSkeleton />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState title="No appeals" text="Students haven't contested any marks." />
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {q.data.map((ap) => {
            const [tone, text] = appealBadge(ap);
            return (
              <Link
                key={ap.id}
                to="/appeals/$appealId"
                params={{ appealId: ap.id }}
                className="group flex min-w-0 items-center justify-between gap-3 rounded-2xl border bg-card p-5 shadow-card hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground">
                    {ap.question} · {label(ap.studentId)} · {ap.original}/{ap.possible}
                    {ap.reevaluated != null && ` → ${ap.reevaluated}/${ap.possible}`}
                  </p>
                  <p className="font-medium">"{ap.reason}"</p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <StatusBadge tone={tone}>{text}</StatusBadge>
                  <ChevronRight className="h-5 w-5 text-muted-foreground" />
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </>
  );
}
