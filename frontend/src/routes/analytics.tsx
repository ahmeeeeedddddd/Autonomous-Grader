import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/api";
import { PageHeader, Panel, Skeleton, btn } from "@/components/app/ui";

export const Route = createFileRoute("/analytics")({
  head: () => ({
    meta: [
      { title: "Class analytics · GradeAssist" },
      {
        name: "description",
        content: "Strong and weak topics, misconceptions and common wrong answers.",
      },
      { property: "og:title", content: "Class analytics · GradeAssist" },
      {
        property: "og:description",
        content: "Strong and weak topics, misconceptions and common wrong answers.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Analytics,
});

function Analytics() {
  const q = useQuery({ queryKey: ["analytics"], queryFn: api.getAnalytics });
  const d = q.data;
  return (
    <>
      <PageHeader
        title="Class analytics"
        subtitle="BIO 101 · Midterm Exam"
        action={
          <button onClick={() => toast.success("Report exported (demo)")} className={btn.primary}>
            <Download className="h-5 w-5" />
            Export report
          </button>
        }
      />
      {!d ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-64" />
          <Skeleton className="h-64" />
        </div>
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
              {d.mcWrong.map((m) => (
                <div key={m.q} className="flex justify-between border-b py-3 last:border-0">
                  <span>
                    {m.q} · {m.option}
                  </span>
                  <span className="font-medium">{m.pct}%</span>
                </div>
              ))}
            </Panel>
          </div>
          <h2 className="mb-3 mt-6 text-lg font-semibold">Common misconceptions</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            {d.misconceptions.map((m) => (
              <Panel key={m.text}>
                <p className="text-3xl font-semibold text-primary">{m.pct}%</p>
                <p className="mt-1">{m.text}</p>
              </Panel>
            ))}
          </div>
        </>
      )}
    </>
  );
}
