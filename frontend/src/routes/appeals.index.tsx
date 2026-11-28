import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { api } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, StatusBadge, ListSkeleton, EmptyState } from "@/components/app/ui";

export const Route = createFileRoute("/appeals/")({
  head: () => ({
    meta: [
      { title: "Appeals · GradeAssist" },
      { name: "description", content: "Student appeals on contested marks." },
      { property: "og:title", content: "Appeals · GradeAssist" },
      { property: "og:description", content: "Student appeals on contested marks." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Appeals,
});

function Appeals() {
  const q = useQuery({ queryKey: ["appeals"], queryFn: api.listAppeals });
  const { anonymous } = useApp();
  return (
    <>
      <PageHeader title="Appeals" subtitle="Contested marks from students." />
      {q.isLoading ? (
        <ListSkeleton />
      ) : !q.data?.length ? (
        <EmptyState title="No appeals" text="Students haven't contested any marks." />
      ) : (
        <div className="grid gap-3">
          {q.data.map((ap) => {
            const s = api.studentById(ap.studentId);
            return (
              <Link
                key={ap.id}
                to="/appeals/$appealId"
                params={{ appealId: ap.id }}
                className="group flex items-center justify-between gap-3 rounded-2xl border bg-card p-5 shadow-card hover:border-primary"
              >
                <div>
                  <p className="text-sm text-muted-foreground">
                    {ap.question} · {anonymous ? s?.code : s?.name}
                  </p>
                  <p className="font-medium">"{ap.reason}"</p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge tone="warning">Open</StatusBadge>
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
