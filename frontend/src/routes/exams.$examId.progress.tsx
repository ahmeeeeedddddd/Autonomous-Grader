import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, Panel, StatusBadge, ListSkeleton, btn } from "@/components/app/ui";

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

function Progress() {
  const { examId } = Route.useParams();
  const { anonymous, setAnonymous } = useApp();
  const exam = useQuery({ queryKey: ["exam", examId], queryFn: () => api.getExam(examId) });
  const st = useQuery({ queryKey: ["students"], queryFn: api.listStudents });
  const pct = exam.data ? Math.round((exam.data.graded / exam.data.students) * 100) : 0;
  return (
    <>
      <PageHeader
        title="Grading progress"
        subtitle={exam.data ? `${exam.data.course} · ${exam.data.title}` : "Loading…"}
        action={
          <Link to="/review" className={btn.primary}>
            Open review queue
          </Link>
        }
      />
      <Panel className="mb-4">
        <div className="mb-2 flex justify-between text-sm">
          <span>
            {exam.data?.graded ?? 0} of {exam.data?.students ?? 0} graded
          </span>
          <span className="font-medium">{pct}%</span>
        </div>
        <div
          className="h-3 overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div
            className="h-full rounded-full bg-primary transition-all"
            style={{ width: `${pct}%` }}
          />
        </div>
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
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {st.data!.map((s) => {
            const [t, l] = tone[s.status];
            return (
              <Panel key={s.id} className="flex items-center justify-between">
                <div>
                  <p className="font-medium">{anonymous ? s.code : s.name}</p>
                  <p className="text-sm text-muted-foreground">{s.score ?? "—"} / 45 pts</p>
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
