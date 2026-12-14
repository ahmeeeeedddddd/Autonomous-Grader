import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  ShieldAlert,
  ArrowLeft,
  ArrowRight,
  Check,
  Pencil,
  Info,
  Sparkles,
  Scale,
  Loader2,
} from "lucide-react";
import { toast } from "sonner";
import { api, apiUrl, describeError, type AnswerDetail } from "@/api";
import { useApp } from "@/components/app/app-context";
import {
  PageHeader,
  Panel,
  Confidence,
  Skeleton,
  EmptyState,
  ErrorState,
  StatusBadge,
  btn,
} from "@/components/app/ui";

export const Route = createFileRoute("/review/$answerId")({
  head: () => ({
    meta: [
      { title: "Answer detail · GradeAssist" },
      {
        name: "description",
        content: "Review evidence, criteria and confidence for a flagged answer.",
      },
      { property: "og:title", content: "Answer detail · GradeAssist" },
      {
        property: "og:description",
        content: "Review evidence, criteria and confidence for a flagged answer.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Detail,
});

function Detail() {
  const { answerId } = Route.useParams();
  // Keyed so per-answer state (edited scores, comment) never leaks into the next answer.
  return <AnswerScreen key={answerId} answerId={answerId} />;
}

function AnswerScreen({ answerId }: { answerId: string }) {
  const nav = useNavigate();
  const qc = useQueryClient();
  const { anonymous } = useApp();
  const q = useQuery({ queryKey: ["answer", answerId], queryFn: () => api.getAnswer(answerId) });
  const examId = q.data?.examId;
  const queueFilters = { ...(examId ? { examId } : {}) };
  const queue = useQuery({
    queryKey: ["queue", queueFilters],
    queryFn: () => api.listReviewQueue(queueFilters),
    enabled: Boolean(examId),
  });
  const students = useQuery({
    queryKey: ["students", examId ?? "all"],
    queryFn: () => api.listStudents(examId),
    enabled: Boolean(examId) && !anonymous,
  });

  const [tab, setTab] = useState<"image" | "details">("image");
  const [active, setActive] = useState<string | null>(null);
  const [scores, setScores] = useState<Record<string, number>>({});
  const [reading, setReading] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [imageFailed, setImageFailed] = useState(false);
  const [appealOpen, setAppealOpen] = useState(false);
  const [appealReason, setAppealReason] = useState("");

  const list = queue.data ?? [];
  const idx = list.findIndex((x) => x.id === answerId);
  const prev = idx > 0 ? list[idx - 1]?.id : undefined;
  const next = idx >= 0 ? list[idx + 1]?.id : undefined;

  const goNext = (nextId: string | undefined) => {
    if (nextId) nav({ to: "/review/$answerId", params: { answerId: nextId } });
    else nav({ to: "/review", search: examId ? { examId } : {} });
  };

  const save = useMutation({
    mutationFn: async (kind: "accept" | "override") => {
      const a = q.data;
      if (!a) throw new Error("Answer not loaded");
      const values: Record<string, number> = {};
      for (const c of a.criteria) {
        const v = kind === "accept" ? c.earned : (scores[c.id] ?? c.earned);
        if (!Number.isFinite(v) || v < 0 || v > c.possible) {
          throw new Error(`"${c.label}" must be between 0 and ${c.possible}.`);
        }
        values[c.id] = v;
      }
      // Work out where to go before saving: the saved answer leaves the queue.
      const nextId = next;
      await api.updateAnswerGrade({
        answerId: a.id,
        scores: values,
        ...(comment.trim() ? { comment: comment.trim() } : {}),
      });
      return { kind, nextId };
    },
    onSuccess: ({ kind, nextId }) => {
      toast.success(
        kind === "accept"
          ? "Grade accepted"
          : "Override saved — this helps the system learn your grading style.",
      );
      qc.invalidateQueries({ queryKey: ["queue"] });
      qc.invalidateQueries({ queryKey: ["answer", answerId] });
      qc.invalidateQueries({ queryKey: ["exams"] });
      qc.invalidateQueries({ queryKey: ["corrections"] });
      goNext(nextId);
    },
    onError: (err) => toast.error("Couldn't save the grade", { description: describeError(err) }),
  });

  const suggestNext = useMutation({
    mutationFn: () => api.nextSuggested(examId),
    onSuccess: (res) => {
      if (res.answerId && res.answerId !== answerId) {
        toast(res.reason);
        nav({ to: "/review/$answerId", params: { answerId: res.answerId } });
      } else {
        toast(
          res.answerId ? "This is the suggested answer." : res.reason || "Nothing left to review",
        );
      }
    },
    onError: (err) =>
      toast.error("Couldn't pick the next answer", { description: describeError(err) }),
  });

  const appeal = useMutation({
    mutationFn: () => api.createAppeal({ answerId, reason: appealReason.trim() }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ["appeals"] });
      qc.invalidateQueries({ queryKey: ["exams"] });
      setAppealOpen(false);
      setAppealReason("");
      toast.success("Appeal created", {
        action: {
          label: "Open",
          onClick: () => nav({ to: "/appeals/$appealId", params: { appealId: created.id } }),
        },
      });
    },
    onError: (err) =>
      toast.error("Couldn't create the appeal", { description: describeError(err) }),
  });

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.closest?.("input,textarea,select")) return;
      if (!q.data || save.isPending) return;
      if (e.key === "a" || e.key === "A") save.mutate("accept");
      if (e.key === "o" || e.key === "O") save.mutate("override");
      if (e.key === "ArrowRight" && next)
        nav({ to: "/review/$answerId", params: { answerId: next } });
      if (e.key === "ArrowLeft" && prev)
        nav({ to: "/review/$answerId", params: { answerId: prev } });
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  if (q.isLoading)
    return (
      <div className="grid gap-4 lg:grid-cols-2" aria-busy="true">
        <Skeleton className="h-96" />
        <div className="space-y-3">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      </div>
    );
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const a = q.data;
  if (!a)
    return (
      <EmptyState
        title="Answer not found"
        text="It may have been reviewed already."
        action={
          <Link to="/review" className={btn.primary}>
            Back to queue
          </Link>
        }
      />
    );

  const studentName = students.data?.find((s) => s.id === a.studentId)?.name;
  const who = (!anonymous && studentName) || a.studentCode || "Student";
  const total = a.criteria.reduce((t, c) => t + (scores[c.id] ?? c.earned), 0),
    max = a.criteria.reduce((t, c) => t + c.possible, 0);
  const src = apiUrl(a.pageImageUrl);

  const image = (
    <Panel className="p-3">
      <AnswerEvidence
        answer={a}
        src={imageFailed ? null : src}
        active={active}
        onSelect={setActive}
        onImageError={() => setImageFailed(true)}
      />
      <p className="mt-2 text-sm text-muted-foreground">
        {active
          ? `Linked to: ${a.criteria.find((c) => c.id === active)?.label ?? "criterion"}`
          : "Tap a box to see which criterion it relates to. Green = earned, red = missed."}
      </p>
      {src && (
        <details className="mt-2 text-sm">
          <summary className="min-h-11 cursor-pointer py-2 font-medium">Transcript</summary>
          <p className="text-muted-foreground">{a.transcript}</p>
        </details>
      )}
    </Panel>
  );
  const details = (
    <div className="space-y-4">
      {a.injection && (
        <div role="alert" className="rounded-2xl border border-destructive bg-danger-soft p-4">
          <p className="flex items-center gap-2 font-semibold text-destructive">
            <ShieldAlert className="h-5 w-5" />
            Possible instruction in answer
          </p>
          <p className="mt-1 text-sm">The system ignored this text when grading:</p>
          <blockquote className="mt-2 rounded-lg bg-card p-3 text-sm italic">
            "{a.injection}"
          </blockquote>
        </div>
      )}
      {a.criteria.map((c) => (
        <Panel key={c.id} className={active === c.id ? "border-primary" : ""}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">{c.label}</p>
            <Confidence value={c.confidence} />
          </div>
          <p className="mt-1 text-sm text-muted-foreground">{c.justification}</p>
          <label className="mt-3 flex items-center gap-2 text-sm">
            Score
            <input
              type="number"
              min={0}
              max={c.possible}
              step="any"
              value={scores[c.id] ?? c.earned}
              onChange={(e) => setScores({ ...scores, [c.id]: Number(e.target.value) })}
              aria-label={`Score for ${c.label}`}
              className="min-h-11 w-20 rounded-lg border bg-background px-3"
            />
            / {c.possible}
          </label>
        </Panel>
      ))}
      {a.sensitivity && (
        <Panel className="border-warning">
          <p className="font-medium">Uncertain word: "{a.sensitivity.word}"</p>
          <div className="mt-3 grid gap-2">
            {a.sensitivity.options.map((o) => (
              <button
                key={o.reading}
                type="button"
                onClick={() => setReading(o.reading)}
                aria-pressed={reading === o.reading}
                className={
                  "flex min-h-11 items-center justify-between rounded-xl border px-4 text-left " +
                  (reading === o.reading ? "border-primary bg-secondary" : "hover:bg-muted")
                }
              >
                <span>
                  If this word is "<b>{o.reading}</b>"
                </span>
                <span>→ {o.score}</span>
              </button>
            ))}
          </div>
        </Panel>
      )}
      <Panel>
        <label htmlFor="cm" className="mb-2 block font-medium">
          Comment
        </label>
        <textarea
          id="cm"
          rows={3}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          className="w-full rounded-xl border bg-background p-3"
          placeholder="Optional feedback for the student"
        />
        <div className="mt-3 grid grid-cols-2 gap-3">
          <button
            type="button"
            onClick={() => save.mutate("accept")}
            disabled={save.isPending}
            className={btn.primary + " disabled:opacity-50"}
          >
            {save.isPending && save.variables === "accept" ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Check className="h-5 w-5" />
            )}
            Accept <kbd className="hidden text-xs opacity-70 md:inline">A</kbd>
          </button>
          <button
            type="button"
            onClick={() => save.mutate("override")}
            disabled={save.isPending}
            className={btn.outline + " disabled:opacity-50"}
          >
            {save.isPending && save.variables === "override" ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Pencil className="h-5 w-5" />
            )}
            Override <kbd className="hidden text-xs opacity-70 md:inline">O</kbd>
          </button>
        </div>
        <p className="mt-3 flex gap-2 text-sm text-muted-foreground">
          <Info className="h-4 w-4 shrink-0" />
          Overrides help the system learn your grading style.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => suggestNext.mutate()}
            disabled={suggestNext.isPending}
            className={btn.outline + " disabled:opacity-50"}
          >
            <Sparkles className="h-5 w-5" />
            Grade next suggested
          </button>
          <button
            type="button"
            onClick={() => setAppealOpen((v) => !v)}
            aria-expanded={appealOpen}
            aria-controls="appeal-form"
            className={btn.outline}
          >
            <Scale className="h-5 w-5" />
            Create appeal
          </button>
        </div>
        {appealOpen && (
          <form
            id="appeal-form"
            className="mt-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (appealReason.trim()) appeal.mutate();
            }}
          >
            <label htmlFor="appeal-reason" className="mb-2 block font-medium">
              Reason for appeal
            </label>
            <textarea
              id="appeal-reason"
              rows={3}
              required
              value={appealReason}
              onChange={(e) => setAppealReason(e.target.value)}
              className="w-full rounded-xl border bg-background p-3"
              placeholder="e.g. The student wrote 'osmosis' clearly."
            />
            <button
              type="submit"
              disabled={!appealReason.trim() || appeal.isPending}
              className={btn.primary + " mt-2 w-full disabled:opacity-50 sm:w-auto"}
            >
              {appeal.isPending && <Loader2 className="h-5 w-5 animate-spin" />}
              Submit appeal
            </button>
          </form>
        )}
      </Panel>
    </div>
  );

  return (
    <>
      <PageHeader
        title={`${a.question} · ${who}`}
        subtitle={a.questionText}
        action={
          <div className="flex flex-wrap items-center gap-2">
            {a.reviewed && <StatusBadge tone="success">Reviewed</StatusBadge>}
            <span className="mr-2 text-lg font-semibold" aria-label={`Total ${total} of ${max}`}>
              {total}/{max}
            </span>
            <Link
              to="/review/$answerId"
              params={{ answerId: prev ?? a.id }}
              disabled={!prev}
              aria-label="Previous"
              aria-disabled={!prev}
              className={btn.outline + (prev ? "" : " pointer-events-none opacity-40")}
            >
              <ArrowLeft className="h-5 w-5" />
            </Link>
            <Link
              to="/review/$answerId"
              params={{ answerId: next ?? a.id }}
              disabled={!next}
              aria-label="Next"
              aria-disabled={!next}
              className={btn.outline + (next ? "" : " pointer-events-none opacity-40")}
            >
              <ArrowRight className="h-5 w-5" />
            </Link>
          </div>
        }
      />
      <div className="mb-4 grid grid-cols-2 rounded-xl bg-muted p-1 lg:hidden" role="tablist">
        {(["image", "details"] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={
              "min-h-11 rounded-lg capitalize " +
              (tab === t ? "bg-card font-medium shadow-card" : "")
            }
          >
            {t}
          </button>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className={tab === "image" ? "" : "hidden lg:block"}>{image}</div>
        <div className={tab === "details" ? "" : "hidden lg:block"}>{details}</div>
      </div>
      <p className="mt-6 hidden text-sm text-muted-foreground md:block">
        Shortcuts: <kbd>A</kbd> accept · <kbd>O</kbd> override · <kbd>←</kbd>/<kbd>→</kbd>{" "}
        previous/next
      </p>
    </>
  );
}

/**
 * The masked page image with evidence boxes on top. Boxes are percentages of the image, so the
 * wrapper takes the image's own size (no fixed aspect ratio, no object-fit) to keep them aligned.
 * Without an image (mock mode) the transcript is shown on a paper-like card instead.
 */
function AnswerEvidence({
  answer,
  src,
  active,
  onSelect,
  onImageError,
}: {
  answer: AnswerDetail;
  src: string | null;
  active: string | null;
  onSelect: (criterionId: string) => void;
  onImageError: () => void;
}) {
  const boxes = answer.boxes.map((b) => (
    <button
      key={b.id}
      type="button"
      data-box={b.id}
      onClick={() => onSelect(b.criterionId)}
      aria-label={`${b.kind === "earned" ? "Earned" : "Missed"}: ${b.text}`}
      title={b.text}
      className={
        "absolute rounded-md border-2 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring " +
        (b.kind === "earned"
          ? "border-success bg-success-soft/40"
          : "border-destructive bg-danger-soft/40") +
        (active === b.criterionId ? " ring-2 ring-primary" : "")
      }
      style={{ left: `${b.x}%`, top: `${b.y}%`, width: `${b.w}%`, height: `${b.h}%` }}
    />
  ));

  if (src) {
    return (
      <div className="relative overflow-hidden rounded-xl border bg-background">
        <img
          src={src}
          alt={`Answer page for ${answer.question} (student name hidden)`}
          className="block h-auto w-full select-none"
          draggable={false}
          onError={onImageError}
        />
        {boxes}
      </div>
    );
  }
  return (
    <div className="relative aspect-[4/3] overflow-hidden rounded-xl border bg-background">
      <div className="absolute inset-0 p-6 font-serif text-lg italic leading-[2.6rem] text-muted-foreground">
        {answer.transcript}
      </div>
      {boxes}
    </div>
  );
}
