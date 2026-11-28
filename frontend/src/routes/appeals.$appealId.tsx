import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "@/api";
import { PageHeader, Panel, StatusBadge, Skeleton, EmptyState, btn } from "@/components/app/ui";

export const Route = createFileRoute("/appeals/$appealId")({
  head: () => ({
    meta: [
      { title: "Appeal detail · GradeAssist" },
      { name: "description", content: "Re-evaluate a contested mark and compare results." },
      { property: "og:title", content: "Appeal detail · GradeAssist" },
      { property: "og:description", content: "Re-evaluate a contested mark and compare results." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: AppealDetail,
});

function AppealDetail() {
  const { appealId } = Route.useParams();
  const q = useQuery({ queryKey: ["appeal", appealId], queryFn: () => api.getAppeal(appealId) });
  const [state, setState] = useState<"idle" | "loading" | "done">("idle");
  if (q.isLoading) return <Skeleton className="h-80" />;
  const ap = q.data;
  if (!ap)
    return (
      <EmptyState
        title="Appeal not found"
        text="It may have been resolved."
        action={
          <Link to="/appeals" className={btn.primary}>
            Back
          </Link>
        }
      />
    );
  const after = ap.original;
  return (
    <>
      <PageHeader
        title={`Appeal · ${ap.question}`}
        subtitle={`"${ap.reason}"`}
        action={
          <Link to="/review/$answerId" params={{ answerId: ap.answerId }} className={btn.outline}>
            View original evidence
          </Link>
        }
      />
      <Panel className="mb-4">
        <p className="mb-3 text-muted-foreground">
          Run the grader again on this answer with fresh eyes.
        </p>
        <button
          onClick={() => {
            setState("loading");
            setTimeout(() => setState("done"), 1200);
          }}
          disabled={state === "loading"}
          className={btn.primary}
        >
          <RefreshCw className={"h-5 w-5 " + (state === "loading" ? "animate-spin" : "")} />
          {state === "loading" ? "Re-evaluating…" : "Re-evaluate"}
        </button>
      </Panel>
      {state === "done" && (
        <>
          <div className="mb-3">
            {after === ap.original ? (
              <StatusBadge tone="success">Grade stable</StatusBadge>
            ) : (
              <StatusBadge tone="warning">Grade changed</StatusBadge>
            )}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Panel>
              <p className="text-sm text-muted-foreground">Original</p>
              <p className="text-3xl font-semibold">
                {ap.original}/{ap.possible}
              </p>
              <p className="mt-2 text-sm">
                Structural support credited; prevents bursting credited.
              </p>
            </Panel>
            <Panel>
              <p className="text-sm text-muted-foreground">Re-evaluated</p>
              <p className="text-3xl font-semibold">
                {after}/{ap.possible}
              </p>
              <p className="mt-2 text-sm">
                Same criteria met. Turgor pressure noted but not required.
              </p>
            </Panel>
          </div>
        </>
      )}
    </>
  );
}
