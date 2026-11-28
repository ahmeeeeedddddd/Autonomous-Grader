import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { Sparkles, Check, ArrowRight, Upload } from "lucide-react";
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

const initial =
  "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for direction of water, 1 pt for consequence.\nQ4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.\nQ5 (4 pts, Protein synthesis): 2 pts reads mRNA, 2 pts tRNA / amino acids.";

function Rubric() {
  const { examId } = Route.useParams();
  const [text, setText] = useState(initial);
  const [rows, setRows] = useState([
    {
      q: "Q3",
      topic: "Osmosis",
      items: [
        ["Names osmosis", 2],
        ["Direction of water", 2],
        ["Consequence", 1],
      ],
    },
    {
      q: "Q4",
      topic: "Cell wall",
      items: [
        ["Structural support", 1],
        ["Prevents bursting", 2],
      ],
    },
    {
      q: "Q5",
      topic: "Protein synthesis",
      items: [
        ["Reads mRNA", 2],
        ["tRNA / amino acids", 2],
      ],
    },
  ] as { q: string; topic: string; items: [string, number][] }[]);
  const [mc, setMc] = useState<{ q: string; key: string; confirmed: boolean }[] | null>(null);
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
            className="w-full rounded-xl border bg-background p-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </Panel>
        <Panel>
          <p className="mb-3 font-medium">Parsed preview</p>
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
                    className="min-h-9 w-40 rounded-full border bg-secondary px-3 text-sm text-secondary-foreground"
                  />
                </div>
                {r.items.map(([l, p]) => (
                  <div key={l} className="flex justify-between py-1 text-sm">
                    <span>{l}</span>
                    <span className="text-muted-foreground">{p} pts</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </Panel>
      </div>
      <Panel className="mt-4">
        <p className="mb-3 font-medium">Multiple choice answer key</p>
        <div className="flex flex-col gap-3 sm:flex-row">
          <label className={btn.outline + " cursor-pointer"}>
            <Upload className="h-5 w-5" />
            Upload answer key
            <input type="file" className="sr-only" />
          </label>
          <button
            onClick={() =>
              setMc([
                { q: "Q1", key: "B", confirmed: false },
                { q: "Q2", key: "D", confirmed: false },
              ])
            }
            className={btn.accent}
          >
            <Sparkles className="h-5 w-5" />
            Suggest answers with AI
          </button>
        </div>
        {mc && (
          <>
            <div className="mt-4 rounded-xl bg-warning-soft p-3 text-sm font-medium text-warning">
              ⚠ AI-suggested keys must be reviewed and confirmed.
            </div>
            <div className="mt-3 space-y-2">
              {mc.map((m, i) => (
                <div key={m.q} className="flex items-center justify-between rounded-xl border p-3">
                  <span>
                    {m.q} → <b>{m.key}</b>
                  </span>
                  {m.confirmed ? (
                    <StatusBadge tone="success">Confirmed</StatusBadge>
                  ) : (
                    <button
                      onClick={() =>
                        setMc(mc.map((x, j) => (j === i ? { ...x, confirmed: true } : x)))
                      }
                      className={btn.outline}
                    >
                      <Check className="h-4 w-4" />
                      Confirm
                    </button>
                  )}
                </div>
              ))}
            </div>
          </>
        )}
      </Panel>
      <div className="mt-6 flex justify-end">
        <Link to="/exams/$examId/progress" params={{ examId }} className={btn.primary}>
          Start grading
          <ArrowRight className="h-5 w-5" />
        </Link>
      </div>
    </>
  );
}
