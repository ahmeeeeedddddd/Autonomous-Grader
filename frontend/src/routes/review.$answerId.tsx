import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ShieldAlert, ArrowLeft, ArrowRight, Check, Pencil, Info } from "lucide-react";
import { api, answers } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, Panel, Confidence, Skeleton, EmptyState, btn } from "@/components/app/ui";
import { toast } from "sonner";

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
  const nav = useNavigate();
  const { anonymous } = useApp();
  const q = useQuery({ queryKey: ["answer", answerId], queryFn: () => api.getAnswer(answerId) });
  const [tab, setTab] = useState<"image" | "details">("image");
  const [active, setActive] = useState<string | null>(null);
  const [scores, setScores] = useState<Record<string, number>>({});
  const [reading, setReading] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const idx = answers.findIndex((a) => a.id === answerId);
  const prev = answers[idx - 1]?.id,
    next = answers[idx + 1]?.id;

  const accept = () => {
    toast.success("Grade accepted");
    if (next) nav({ to: "/review/$answerId", params: { answerId: next } });
    else nav({ to: "/review" });
  };
  const override = () => toast("Override saved — this helps the system learn your grading style.");
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input,textarea,select")) return;
      if (e.key === "a" || e.key === "A") accept();
      if (e.key === "o" || e.key === "O") override();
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
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-96" />
        <div className="space-y-3">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      </div>
    );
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
  const s = api.studentById(a.studentId);
  const total = a.criteria.reduce((t, c) => t + (scores[c.id] ?? c.earned), 0),
    max = a.criteria.reduce((t, c) => t + c.possible, 0);

  const image = (
    <Panel className="p-3">
      <div className="relative aspect-[4/3] overflow-hidden rounded-xl border bg-background">
        <div className="absolute inset-0 p-6 font-serif text-lg italic leading-[2.6rem] text-muted-foreground">
          {a.transcript}
        </div>
        {a.boxes.map((b) => (
          <button
            key={b.id}
            onClick={() => setActive(b.criterionId)}
            aria-label={`${b.kind === "earned" ? "Earned" : "Missed"}: ${b.text}`}
            className={
              "absolute rounded-md border-2 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring " +
              (b.kind === "earned"
                ? "border-success bg-success-soft/60"
                : "border-destructive bg-danger-soft/60") +
              (active === b.criterionId ? " ring-2 ring-primary" : "")
            }
            style={{ left: `${b.x}%`, top: `${b.y}%`, width: `${b.w}%`, height: `${b.h}%` }}
          />
        ))}
      </div>
      <p className="mt-2 text-sm text-muted-foreground">
        {active
          ? `Linked to: ${a.criteria.find((c) => c.id === active)?.label}`
          : "Tap a box to see which criterion it relates to. Green = earned, red = missed."}
      </p>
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
              value={scores[c.id] ?? c.earned}
              onChange={(e) => setScores({ ...scores, [c.id]: Number(e.target.value) })}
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
                onClick={() => setReading(o.reading)}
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
          <button onClick={accept} className={btn.primary}>
            <Check className="h-5 w-5" />
            Accept <kbd className="hidden text-xs opacity-70 md:inline">A</kbd>
          </button>
          <button onClick={override} className={btn.outline}>
            <Pencil className="h-5 w-5" />
            Override <kbd className="hidden text-xs opacity-70 md:inline">O</kbd>
          </button>
        </div>
        <p className="mt-3 flex gap-2 text-sm text-muted-foreground">
          <Info className="h-4 w-4 shrink-0" />
          Overrides help the system learn your grading style.
        </p>
      </Panel>
    </div>
  );

  return (
    <>
      <PageHeader
        title={`${a.question} · ${anonymous ? s?.code : s?.name}`}
        subtitle={a.questionText}
        action={
          <div className="flex items-center gap-2">
            <span className="mr-2 text-lg font-semibold">
              {total}/{max}
            </span>
            <Link
              to="/review/$answerId"
              params={{ answerId: prev ?? a.id }}
              disabled={!prev}
              aria-label="Previous"
              className={btn.outline + (prev ? "" : " opacity-40")}
            >
              <ArrowLeft className="h-5 w-5" />
            </Link>
            <Link
              to="/review/$answerId"
              params={{ answerId: next ?? a.id }}
              disabled={!next}
              aria-label="Next"
              className={btn.outline + (next ? "" : " opacity-40")}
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
