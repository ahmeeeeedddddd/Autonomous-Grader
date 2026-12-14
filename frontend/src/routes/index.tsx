import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { Plus, CheckCircle2, AlertTriangle, Scale, ChevronRight } from "lucide-react";
import { api } from "@/api";
import {
  PageHeader,
  Panel,
  StatusBadge,
  ListSkeleton,
  EmptyState,
  ErrorState,
  btn,
} from "@/components/app/ui";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Dashboard · GradeAssist" },
      { name: "description", content: "Your exams, grading status and items needing review." },
      { property: "og:title", content: "Dashboard · GradeAssist" },
      {
        property: "og:description",
        content: "Your exams, grading status and items needing review.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Dashboard,
});

const statusMap = {
  processing: ["info", "Processing"],
  review: ["warning", "Ready for review"],
  completed: ["success", "Completed"],
} as const;

function Dashboard() {
  const q = useQuery({ queryKey: ["exams"], queryFn: () => api.listExams() });
  const exams = q.data ?? [];
  const sum = (k: "graded" | "needsReview" | "appeals") => exams.reduce((a, e) => a + e[k], 0);
  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Good evening, Professor."
        action={
          <Link to="/upload" className={btn.primary}>
            <Plus className="h-5 w-5" />
            New exam
          </Link>
        }
      />
      <div className="mb-8 grid gap-4 sm:grid-cols-3">
        <Stat
          icon={<CheckCircle2 className="h-5 w-5 text-success" />}
          label="Graded"
          value={sum("graded")}
        />
        <Link to="/review">
          <Stat
            icon={<AlertTriangle className="h-5 w-5 text-warning" />}
            label="Needs review"
            value={sum("needsReview")}
          />
        </Link>
        <Link to="/appeals">
          <Stat
            icon={<Scale className="h-5 w-5 text-primary" />}
            label="Appeals"
            value={sum("appeals")}
          />
        </Link>
      </div>
      <h2 className="mb-3 text-lg font-semibold">Exams</h2>
      {q.isLoading ? (
        <ListSkeleton />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : exams.length === 0 ? (
        <EmptyState
          title="No exams yet"
          text="Upload your first set of scanned exams to get started."
          action={
            <Link to="/upload" className={btn.primary}>
              New exam
            </Link>
          }
        />
      ) : (
        <div className="grid gap-3">
          {exams.map((e) => {
            const [tone, label] = statusMap[e.status] ?? statusMap.processing;
            const className =
              "group rounded-2xl border bg-card p-5 shadow-card transition hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
            const body = (
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground">{e.course}</p>
                  <p className="font-semibold">{e.title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {e.graded}/{e.students} graded · {e.needsReview} to review
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge tone={tone}>{label}</StatusBadge>
                  <ChevronRight className="h-5 w-5 text-muted-foreground group-hover:text-primary" />
                </div>
              </div>
            );
            if (e.status === "review") {
              return (
                <Link key={e.id} to="/review" search={{ examId: e.id }} className={className}>
                  {body}
                </Link>
              );
            }
            // A new exam with no grading job yet still needs its rubric.
            const needsRubric = e.status === "processing" && !e.latestJobId;
            return (
              <Link
                key={e.id}
                to={needsRubric ? "/exams/$examId/rubric" : "/exams/$examId/progress"}
                params={{ examId: e.id }}
                className={className}
              >
                {body}
              </Link>
            );
          })}
        </div>
      )}
    </>
  );
}
function Stat({ icon, label, value }: { icon: React.ReactNode; label: string; value: number }) {
  return (
    <Panel className="flex items-center gap-4 transition hover:border-primary">
      <span className="grid h-11 w-11 place-items-center rounded-xl bg-muted">{icon}</span>
      <div>
        <p className="text-2xl font-semibold">{value}</p>
        <p className="text-sm text-muted-foreground">{label}</p>
      </div>
    </Panel>
  );
}
