import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { Camera, Images, UploadCloud, AlertTriangle, X, Plus, ArrowRight } from "lucide-react";
import { PageHeader, Panel, StatusBadge, btn } from "@/components/app/ui";

export const Route = createFileRoute("/upload")({
  head: () => ({
    meta: [
      { title: "New exam · GradeAssist" },
      { name: "description", content: "Upload scanned or photographed handwritten exams." },
      { property: "og:title", content: "New exam · GradeAssist" },
      { property: "og:description", content: "Upload scanned or photographed handwritten exams." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: UploadPage,
});

interface Page {
  id: number;
  name: string;
  url: string;
  warn?: string | undefined;
}
interface Sub {
  id: number;
  pages: Page[];
}

function UploadPage() {
  const [title, setTitle] = useState("");
  const [subs, setSubs] = useState<Sub[]>([{ id: 1, pages: [] }]);
  const [drag, setDrag] = useState(false);
  const add = (files: FileList | null, sid: number) => {
    if (!files) return;
    const pages = Array.from(files).map((f, i) => ({
      id: Date.now() + i,
      name: f.name,
      url: URL.createObjectURL(f),
      warn: i % 3 === 1 ? "Looks blurry" : i % 3 === 2 ? "Page is skewed" : undefined,
    }));
    setSubs((s) => s.map((x) => (x.id === sid ? { ...x, pages: [...x.pages, ...pages] } : x)));
  };
  return (
    <>
      <PageHeader
        title="New exam"
        subtitle="Upload each student's pages. Names are hidden during grading."
      />
      <Panel className="mb-4">
        <label htmlFor="t" className="mb-2 block font-medium">
          Exam title
        </label>
        <input
          id="t"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="e.g. BIO 101 Midterm"
          className="min-h-11 w-full rounded-xl border bg-background px-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
      </Panel>
      {subs.map((s, idx) => (
        <Panel key={s.id} className="mb-4">
          <p className="mb-3 font-medium">
            Student {String(idx + 1).padStart(3, "0")} · {s.pages.length} page(s)
          </p>
          <label
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              add(e.dataTransfer.files, s.id);
            }}
            className={
              "hidden cursor-pointer flex-col items-center rounded-2xl border-2 border-dashed p-10 text-center transition md:flex " +
              (drag ? "border-primary bg-secondary" : "hover:border-primary")
            }
          >
            <UploadCloud className="mb-2 h-10 w-10 text-primary" />
            <span className="font-medium">Drag & drop pages here</span>
            <span className="text-sm text-muted-foreground">
              or click to browse · JPG, PNG, PDF
            </span>
            <input
              type="file"
              multiple
              accept="image/*,.pdf"
              className="sr-only"
              onChange={(e) => add(e.target.files, s.id)}
            />
          </label>
          <div className="grid grid-cols-2 gap-3 md:hidden">
            <label className={btn.primary + " cursor-pointer"}>
              <Camera className="h-5 w-5" />
              Camera
              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="sr-only"
                onChange={(e) => add(e.target.files, s.id)}
              />
            </label>
            <label className={btn.outline + " cursor-pointer"}>
              <Images className="h-5 w-5" />
              Gallery
              <input
                type="file"
                multiple
                accept="image/*"
                className="sr-only"
                onChange={(e) => add(e.target.files, s.id)}
              />
            </label>
          </div>
          {s.pages.length > 0 && (
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {s.pages.map((p) => (
                <div key={p.id} className="relative overflow-hidden rounded-xl border">
                  <img src={p.url} alt={p.name} className="aspect-[3/4] w-full object-cover" />
                  <button
                    aria-label="Remove page"
                    onClick={() =>
                      setSubs((all) =>
                        all.map((x) =>
                          x.id === s.id ? { ...x, pages: x.pages.filter((y) => y.id !== p.id) } : x,
                        ),
                      )
                    }
                    className="absolute right-1 top-1 grid h-9 w-9 place-items-center rounded-full bg-card"
                  >
                    <X className="h-4 w-4" />
                  </button>
                  {p.warn && (
                    <div className="absolute inset-x-1 bottom-1">
                      <StatusBadge tone="warning">{p.warn}</StatusBadge>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
          {s.pages.some((p) => p.warn) && (
            <p className="mt-3 flex items-center gap-2 text-sm text-warning">
              <AlertTriangle className="h-4 w-4" />
              Some pages may be hard to read. Consider retaking them.
            </p>
          )}
        </Panel>
      ))}
      <div className="flex flex-col gap-3 sm:flex-row sm:justify-between">
        <button
          onClick={() => setSubs((s) => [...s, { id: Date.now(), pages: [] }])}
          className={btn.outline}
        >
          <Plus className="h-5 w-5" />
          Add another student
        </button>
        <Link to="/exams/$examId/rubric" params={{ examId: "bio-101-mid" }} className={btn.primary}>
          Continue to rubric
          <ArrowRight className="h-5 w-5" />
        </Link>
      </div>
    </>
  );
}
