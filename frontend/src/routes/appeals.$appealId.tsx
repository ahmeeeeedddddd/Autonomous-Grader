import { createFileRoute, Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Check, RefreshCw, X } from "lucide-react";
import { toast } from "sonner";
import { api, describeError, type AppealItem } from "@/api";
import { appealBadge } from "@/components/app/appeal-status";
import {
  ActionBtn,
  btn,
  EmptyState,
  ErrorState,
  PageHeader,
  Panel,
  Skeleton,
  StatusBadge,
} from "@/components/app/ui";
import { pageMeta } from "@/lib/utils";

export const Route = createFileRoute("/appeals/$appealId")({
  head: () => pageMeta("Appeal detail", "Re-evaluate a contested mark and compare results."),
  component: AppealDetail,
});

function AppealDetail() {
  const { appealId } = Route.useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["appeal", appealId], queryFn: () => api.getAppeal(appealId) });
  const [comment, setComment] = useState("");

  const refresh = (updated?: AppealItem) => {
    if (updated) qc.setQueryData(["appeal", appealId], updated);
    qc.invalidateQueries({ queryKey: ["appeal", appealId] });
    qc.invalidateQueries({ queryKey: ["appeals"] });
  };

  const reevaluate = useMutation({
    mutationFn: () => api.reevaluateAppeal(appealId),
    onSuccess: (res) => {
      const current = qc.getQueryData<AppealItem | null>(["appeal", appealId]);
      if (current) {
        qc.setQueryData<AppealItem>(["appeal", appealId], {
          ...current,
          original: res.original,
          reevaluated: res.reevaluated,
          status: res.status,
          justification: res.justification ?? null,
          comparison: res.comparison ?? null,
          decision: null,
        });
      }
      refresh();
      toast.success(res.status === "changed" ? "Re-evaluation suggests a change" : "Grade stable");
    },
    onError: (err) => toast.error("Re-evaluation failed", { description: describeError(err) }),
  });

  const decide = useMutation({
    mutationFn: (accept: boolean) =>
      api.decideAppeal(appealId, {
        accept,
        ...(comment.trim() ? { comment: comment.trim() } : {}),
      }),
    onSuccess: (updated, accept) => {
      refresh(updated);
      qc.invalidateQueries({ queryKey: ["answer", updated.answerId] });
      qc.invalidateQueries({ queryKey: ["queue"] });
      toast.success(accept ? "Re-evaluated grade applied" : "Original grade kept");
    },
    onError: (err) =>
      toast.error("Couldn't save the decision", { description: describeError(err) }),
  });

  if (q.isLoading) return <Skeleton className="h-80" />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const ap = q.data;
  if (!ap) {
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
  }

  const evaluated = ap.reevaluated != null;
  const decided = ap.decision != null;
  const [tone, label] = appealBadge(ap);
  const comparison = ap.comparison ?? [];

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
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-muted-foreground">
            Run the grader again on this answer with fresh eyes.
          </p>
          <StatusBadge tone={tone}>{label}</StatusBadge>
        </div>
        <button
          type="button"
          onClick={() => reevaluate.mutate()}
          disabled={reevaluate.isPending || decided}
          className={btn.primary}
        >
          <RefreshCw className={"h-5 w-5 " + (reevaluate.isPending ? "animate-spin" : "")} />
          {reevaluate.isPending
            ? "Re-evaluating…"
            : evaluated
              ? "Re-evaluate again"
              : "Re-evaluate"}
        </button>
      </Panel>
      <div className="grid gap-4 sm:grid-cols-2">
        <Panel>
          <p className="text-sm text-muted-foreground">Original</p>
          <p className="text-3xl font-semibold">
            {ap.original}/{ap.possible}
          </p>
        </Panel>
        <Panel>
          <p className="text-sm text-muted-foreground">Re-evaluated</p>
          <p className="text-3xl font-semibold">
            {evaluated ? `${ap.reevaluated}/${ap.possible}` : "—"}
          </p>
          {!evaluated && (
            <p className="mt-2 text-sm text-muted-foreground">Not re-evaluated yet.</p>
          )}
        </Panel>
      </div>
      {evaluated && ap.justification && (
        <Panel className="mt-4">
          <p className="font-medium">Justification</p>
          <p className="mt-1 text-muted-foreground">{ap.justification}</p>
        </Panel>
      )}
      {evaluated && comparison.length > 0 && (
        <Panel className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[32rem] text-left text-sm">
            <caption className="mb-3 text-left text-base font-medium">
              Per-criterion comparison
            </caption>
            <thead className="text-muted-foreground">
              <tr className="border-b">
                {["Criterion", "Original", "Re-evaluated", "Change"].map((h) => (
                  <th key={h} scope="col" className="py-2 pr-3 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {comparison.map((r) => (
                <tr key={r.criterionId} className="border-b align-top last:border-0">
                  <th scope="row" className="py-3 pr-3 font-medium">
                    {r.label}
                  </th>
                  <td className="py-3 pr-3">
                    <span className="font-medium">
                      {r.original}/{r.possible}
                    </span>
                    <span className="block text-muted-foreground">{r.originalJustification}</span>
                  </td>
                  <td className="py-3 pr-3">
                    <span className="font-medium">
                      {r.reevaluated}/{r.possible}
                    </span>
                    <span className="block text-muted-foreground">
                      {r.reevaluatedJustification}
                    </span>
                  </td>
                  <td className="py-3">
                    <StatusBadge
                      tone={r.delta > 0 ? "success" : r.delta < 0 ? "danger" : "neutral"}
                    >
                      {r.delta > 0 ? `+${r.delta}` : r.delta}
                    </StatusBadge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
      <Panel className="mt-4">
        <p className="font-medium">Your decision</p>
        {decided ? (
          <p className="mt-1 text-muted-foreground">
            {ap.decision === "accepted"
              ? "You accepted the re-evaluated grade."
              : "You kept the original grade."}
          </p>
        ) : (
          <>
            <p className="mt-1 text-sm text-muted-foreground">
              {evaluated
                ? "The re-evaluated grade is applied only if you accept it."
                : "Re-evaluate the answer before deciding."}
            </p>
            <label htmlFor="decision-comment" className="mt-3 block text-sm font-medium">
              Comment (optional)
            </label>
            <textarea
              id="decision-comment"
              rows={2}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className="mt-1 w-full rounded-xl border bg-background p-3"
            />
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <ActionBtn
                onClick={() => decide.mutate(true)}
                disabled={!evaluated || decide.isPending}
                loading={decide.isPending && decide.variables === true}
                icon={<Check className="h-5 w-5" />}
              >
                Accept re-evaluated grade
              </ActionBtn>
              <ActionBtn
                variant="outline"
                onClick={() => decide.mutate(false)}
                disabled={!evaluated || decide.isPending}
                loading={decide.isPending && decide.variables === false}
                icon={<X className="h-5 w-5" />}
              >
                Reject, keep original
              </ActionBtn>
            </div>
          </>
        )}
      </Panel>
    </>
  );
}
