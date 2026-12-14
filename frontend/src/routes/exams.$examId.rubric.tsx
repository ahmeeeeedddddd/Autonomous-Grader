import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Sparkles, Check, ArrowRight, Upload, Wand2, Loader2, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import {
  api,
  describeError,
  type AnswerKeySuggestion,
  type MultipleChoiceKey,
  type RubricMcQuestion,
  type RubricParsedRow,
} from "@/api";
import { PageHeader, Panel, StatusBadge, btn } from "@/components/app/ui";

export const Route = createFileRoute("/exams/$examId/rubric")({
  head: () => ({
    meta: [
      { title: "Rubric setup · GradeAssist" },
      {
        name: "description",
        content: "Write grading criteria in plain text and confirm answer keys.",
      },
      { property: "og:title", content: "Rubric setup · GradeAssist" },
      {
        property: "og:description",
        content: "Write grading criteria in plain text and confirm answer keys.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Rubric,
});

const LETTERS = ["A", "B", "C", "D", "E", "F"];

/** Merge new keys into the current list, by question. */
function mergeKeys(current: MultipleChoiceKey[], incoming: MultipleChoiceKey[]) {
  const map = new Map(current.map((k) => [k.q, k]));
  for (const k of incoming) map.set(k.q, k);
  return Array.from(map.values());
}

function Rubric() {
  const { examId } = Route.useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [text, setText] = useState(() => api.defaultRubricText());
  const [parsedText, setParsedText] = useState<string | null>(null);
  const [rows, setRows] = useState<RubricParsedRow[]>([]);
  const [mcQuestions, setMcQuestions] = useState<RubricMcQuestion[]>([]);
  const [keys, setKeys] = useState<MultipleChoiceKey[]>([]);
  const [suggestions, setSuggestions] = useState<AnswerKeySuggestion[]>([]);

  const parse = useMutation({
    mutationFn: (raw: string) => api.parseRubric(raw),
    onSuccess: (res, raw) => {
      setRows(res.parsedRows);
      setMcQuestions(res.mcQuestions);
      setParsedText(raw);
      // Drop keys for questions that are no longer multiple choice.
      const mcSet = new Set(res.mcQuestions.map((q) => q.q));
      setKeys((k) => k.filter((x) => mcSet.has(x.q)));
    },
    onError: (err) =>
      toast.error("Couldn't parse the criteria", { description: describeError(err) }),
  });

  const uploadKey = useMutation({
    mutationFn: (file: File) => api.uploadAnswerKey(examId, file),
    onSuccess: (res) => {
      setKeys((k) => mergeKeys(k, res.mcKeys));
      toast.success(`Loaded ${res.mcKeys.length} answer key(s)`);
    },
    onError: (err) =>
      toast.error("Couldn't read the answer key", { description: describeError(err) }),
  });

  const suggest = useMutation({
    mutationFn: () => api.suggestAnswerKeys(examId, text),
    onSuccess: (res) => {
      // Never overwrite a key the professor already confirmed.
      setKeys((k) => {
        const confirmed = new Set(k.filter((x) => x.confirmed).map((x) => x.q));
        return mergeKeys(
          k,
          res.mcKeys.filter((x) => !confirmed.has(x.q)).map((x) => ({ ...x, confirmed: false })),
        );
      });
      setSuggestions(res.suggestions);
      if (res.mcKeys.length === 0) toast("No multiple-choice questions to suggest keys for.");
    },
    onError: (err) => toast.error("Couldn't suggest answers", { description: describeError(err) }),
  });

  const start = useMutation({
    mutationFn: async () => {
      await api.saveExamRubric({ examId, rawCriteria: text, parsedRows: rows, mcKeys: keys });
      return api.startGrading(examId);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["exams"] });
      qc.invalidateQueries({ queryKey: ["exam", examId] });
      qc.invalidateQueries({ queryKey: ["job", examId] });
      toast.success("Grading started");
      nav({ to: "/exams/$examId/progress", params: { examId } });
    },
    onError: (err) => toast.error("Couldn't start grading", { description: describeError(err) }),
  });

  const keyFor = (q: string) => keys.find((k) => k.q === q);
  const setKey = (q: string, patch: Partial<MultipleChoiceKey>) =>
    setKeys((all) =>
      all.some((k) => k.q === q)
        ? all.map((k) => (k.q === q ? { ...k, ...patch } : k))
        : [...all, { q, key: "", confirmed: false, ...patch }],
    );

  const keyQuestions = Array.from(
    new Set([...mcQuestions.map((q) => q.q), ...keys.map((k) => k.q)]),
  );
  const unconfirmed = keyQuestions.filter((q) => {
    const k = keyFor(q);
    return !k || !k.key || !k.confirmed;
  });
  const blocker =
    parsedText === null
      ? "Parse the criteria to check them before grading."
      : parsedText !== text
        ? "The criteria changed since the last parse. Parse again."
        : rows.length === 0 && mcQuestions.length === 0
          ? "No questions were found in the criteria."
          : unconfirmed.length > 0
            ? `Confirm the answer key for ${unconfirmed.join(", ")} before grading.`
            : null;

  const busy = parse.isPending || start.isPending;
  const showAiWarning = keys.some((k) => !k.confirmed) || suggestions.length > 0;

  return (
    <>
      <PageHeader title="Rubric setup" subtitle="Describe how to grade in plain language." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <label htmlFor="r" className="mb-2 block font-medium">
            Grading criteria
          </label>
          <textarea
            id="r"
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={10}
            placeholder={
              "Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria …\n" +
              "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for direction of water, 1 pt for consequence."
            }
            aria-describedby="r-help"
            className="w-full rounded-xl border bg-background p-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          <p id="r-help" className="mt-2 text-sm text-muted-foreground">
            One question per line: <code>Q3 (5 pts, Topic): 2 pts for …</code>. Add <code>MCQ</code>{" "}
            after the topic for multiple choice.
          </p>
          <button
            type="button"
            onClick={() => parse.mutate(text)}
            disabled={!text.trim() || busy}
            className={btn.outline + " mt-3 disabled:cursor-not-allowed disabled:opacity-50"}
          >
            {parse.isPending ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Wand2 className="h-5 w-5" />
            )}
            {parse.isPending ? "Parsing…" : "Parse"}
          </button>
        </Panel>
        <Panel>
          <p className="mb-3 font-medium">Parsed preview</p>
          {parsedText === null ? (
            <p className="text-sm text-muted-foreground">
              Write the criteria, then press Parse to check how they were understood.
            </p>
          ) : (
            <div className="space-y-4">
              {rows.map((r, i) => (
                <div key={r.q} className="rounded-xl border p-3">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className="font-semibold">{r.q}</span>
                    <input
                      aria-label={`Topic for ${r.q}`}
                      value={r.topic}
                      onChange={(e) =>
                        setRows(rows.map((x, j) => (j === i ? { ...x, topic: e.target.value } : x)))
                      }
                      className="min-h-9 w-40 min-w-0 rounded-full border bg-secondary px-3 text-sm text-secondary-foreground"
                    />
                  </div>
                  {r.items.map(([l, p], k) => (
                    <div key={`${l}-${k}`} className="flex justify-between gap-3 py-1 text-sm">
                      <span>{l}</span>
                      <span className="shrink-0 text-muted-foreground">{p} pts</span>
                    </div>
                  ))}
                </div>
              ))}
              {mcQuestions.map((m) => (
                <div key={m.q} className="rounded-xl border p-3">
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <span className="font-semibold">
                      {m.q} <span className="font-normal text-muted-foreground">· MCQ</span>
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {m.topic} · {m.points} pts
                    </span>
                  </div>
                  <p className="text-sm">{m.text}</p>
                </div>
              ))}
              {rows.length === 0 && mcQuestions.length === 0 && (
                <p className="text-sm text-muted-foreground">No questions found.</p>
              )}
            </div>
          )}
        </Panel>
      </div>
      <Panel className="mt-4">
        <p className="mb-3 font-medium">Multiple choice answer key</p>
        <div className="flex flex-col gap-3 sm:flex-row">
          <label
            className={
              btn.outline +
              " cursor-pointer" +
              (uploadKey.isPending ? " pointer-events-none opacity-50" : "")
            }
          >
            {uploadKey.isPending ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Upload className="h-5 w-5" />
            )}
            Upload answer key
            <input
              type="file"
              accept=".csv,.json,.txt,text/csv,application/json,text/plain"
              className="sr-only"
              aria-label="Upload answer key (CSV, JSON or text)"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) uploadKey.mutate(file);
                e.target.value = "";
              }}
            />
          </label>
          <button
            type="button"
            onClick={() => suggest.mutate()}
            disabled={suggest.isPending || !text.trim()}
            className={btn.accent + " disabled:cursor-not-allowed disabled:opacity-50"}
          >
            {suggest.isPending ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Sparkles className="h-5 w-5" />
            )}
            {suggest.isPending ? "Suggesting…" : "Suggest answers with AI"}
          </button>
        </div>
        {showAiWarning && (
          <div className="mt-4 rounded-xl bg-warning-soft p-3 text-sm font-medium text-warning">
            ⚠ AI-suggested keys must be reviewed and confirmed.
          </div>
        )}
        {keyQuestions.length === 0 ? (
          <p className="mt-3 text-sm text-muted-foreground">
            {parsedText === null
              ? "Multiple-choice questions appear here after parsing."
              : "No multiple-choice questions in this rubric."}
          </p>
        ) : (
          <ul className="mt-3 space-y-2">
            {keyQuestions.map((q) => {
              const k = keyFor(q);
              const s = suggestions.find((x) => x.q === q);
              const id = `key-${q}`;
              return (
                <li
                  key={q}
                  className="flex flex-col gap-2 rounded-xl border p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex items-center gap-3">
                    <label htmlFor={id} className="font-medium">
                      {q}
                    </label>
                    <select
                      id={id}
                      value={k?.key ?? ""}
                      // Changing the letter means it has to be confirmed again.
                      onChange={(e) => setKey(q, { key: e.target.value, confirmed: false })}
                      className="min-h-11 rounded-xl border bg-background px-3"
                    >
                      <option value="">—</option>
                      {LETTERS.map((l) => (
                        <option key={l} value={l}>
                          {l}
                        </option>
                      ))}
                    </select>
                    {s && (
                      <span className="text-sm text-muted-foreground">
                        AI {Math.round(s.confidence * 100)}% · {s.rationale}
                      </span>
                    )}
                  </div>
                  {k?.confirmed ? (
                    <StatusBadge tone="success">Confirmed</StatusBadge>
                  ) : (
                    <button
                      type="button"
                      disabled={!k?.key}
                      onClick={() => setKey(q, { confirmed: true })}
                      aria-label={`Confirm key for ${q}`}
                      className={btn.outline + " disabled:cursor-not-allowed disabled:opacity-50"}
                    >
                      <Check className="h-4 w-4" />
                      Confirm
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
      <div className="mt-6 flex flex-col items-stretch gap-2 sm:items-end">
        <button
          type="button"
          onClick={() => start.mutate()}
          disabled={blocker !== null || busy}
          aria-describedby={blocker ? "start-hint" : undefined}
          className={btn.primary + " disabled:cursor-not-allowed disabled:opacity-50"}
        >
          {start.isPending ? (
            <Loader2 className="h-5 w-5 animate-spin" />
          ) : (
            <ArrowRight className="h-5 w-5" />
          )}
          {start.isPending ? "Starting…" : "Save & start grading"}
        </button>
        {blocker && (
          <p id="start-hint" className="flex items-center gap-2 text-sm text-warning">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {blocker}
          </p>
        )}
      </div>
    </>
  );
}
