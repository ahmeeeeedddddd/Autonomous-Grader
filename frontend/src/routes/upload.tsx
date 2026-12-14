import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import {
  Camera,
  Images,
  UploadCloud,
  AlertTriangle,
  X,
  Plus,
  ArrowRight,
  Loader2,
} from "lucide-react";
import { toast } from "sonner";
import { api, describeError, type UploadExamPayload, type UploadExamResponse } from "@/api";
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
  /** File sent to the server; its name is unique across the whole upload. */
  file: File;
  url: string;
  warnings: string[];
}
interface Sub {
  id: number;
  name: string;
  pages: Page[];
}

const input =
  "min-h-11 w-full rounded-xl border bg-background px-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

let nextId = 1;
const newId = () => nextId++;

/** Phone photos often share names (image.jpg); files are matched by name, so make them unique. */
function uniqueFile(file: File, taken: Set<string>): File {
  if (!taken.has(file.name)) return file;
  const dot = file.name.lastIndexOf(".");
  const stem = dot > 0 ? file.name.slice(0, dot) : file.name;
  const ext = dot > 0 ? file.name.slice(dot) : "";
  let n = 2;
  while (taken.has(`${stem}-${n}${ext}`)) n++;
  return new File([file], `${stem}-${n}${ext}`, {
    type: file.type,
    lastModified: file.lastModified,
  });
}

function UploadPage() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [course, setCourse] = useState("");
  const [subs, setSubs] = useState<Sub[]>(() => [{ id: newId(), name: "", pages: [] }]);
  const [drag, setDrag] = useState<number | null>(null);
  const [result, setResult] = useState<UploadExamResponse | null>(null);

  // Revoke preview URLs when the page goes away.
  const urls = useRef<string[]>([]);
  useEffect(() => () => urls.current.forEach((u) => URL.revokeObjectURL(u)), []);

  const add = (files: FileList | File[] | null, sid: number) => {
    if (!files || result) return;
    const images = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (images.length < Array.from(files).length) toast.error("Only image files can be uploaded.");
    if (!images.length) return;
    setSubs((all) => {
      const taken = new Set(all.flatMap((x) => x.pages.map((p) => p.file.name)));
      const pages = images.map((f) => {
        const file = uniqueFile(f, taken);
        taken.add(file.name);
        const url = URL.createObjectURL(file);
        urls.current.push(url);
        return { id: newId(), file, url, warnings: [] };
      });
      return all.map((x) => (x.id === sid ? { ...x, pages: [...x.pages, ...pages] } : x));
    });
  };

  const upload = useMutation({
    mutationFn: () => {
      const filled = subs.filter((s) => s.pages.length > 0);
      const payload: UploadExamPayload = {
        title: title.trim(),
        ...(course.trim() ? { course: course.trim() } : {}),
        submissions: filled.map((s, i) => ({
          studentId: i + 1,
          fileNames: s.pages.map((p) => p.file.name),
          ...(s.name.trim() ? { name: s.name.trim() } : {}),
        })),
      };
      return api.uploadExamSubmissions(
        payload,
        filled.flatMap((s) => s.pages.map((p) => p.file)),
      );
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["exams"] });
      const byName = new Map((res.pages ?? []).map((p) => [p.fileName, p.warnings]));
      setSubs((all) =>
        all.map((s) => ({
          ...s,
          pages: s.pages.map((p) => ({ ...p, warnings: byName.get(p.file.name) ?? [] })),
        })),
      );
      const flagged = (res.pages ?? []).filter((p) => !p.qualityOk || p.warnings.length).length;
      if (flagged === 0) {
        toast.success("Exam uploaded");
        nav({ to: "/exams/$examId/rubric", params: { examId: res.examId } });
      } else {
        // Stay so the professor sees which pages may be hard to read.
        setResult(res);
        toast.warning(`Uploaded. ${flagged} page(s) may be hard to read.`);
      }
    },
    onError: (err) => toast.error("Upload failed", { description: describeError(err) }),
  });

  const pageCount = subs.reduce((t, s) => t + s.pages.length, 0);
  const problem = !title.trim()
    ? "Enter an exam title."
    : pageCount === 0
      ? "Add at least one page."
      : null;
  const locked = upload.isPending || result !== null;

  return (
    <>
      <PageHeader
        title="New exam"
        subtitle="Upload each student's pages. Names are hidden during grading."
      />
      <Panel className="mb-4 grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="t" className="mb-2 block font-medium">
            Exam title
          </label>
          <input
            id="t"
            value={title}
            disabled={locked}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. BIO 101 Midterm"
            className={input}
          />
        </div>
        <div>
          <label htmlFor="course" className="mb-2 block font-medium">
            Course <span className="font-normal text-muted-foreground">(optional)</span>
          </label>
          <input
            id="course"
            value={course}
            disabled={locked}
            onChange={(e) => setCourse(e.target.value)}
            placeholder="e.g. BIO 101 · Cell Biology"
            className={input}
          />
        </div>
      </Panel>
      {subs.map((s, idx) => {
        const code = `Student ${String(idx + 1).padStart(3, "0")}`;
        return (
          <Panel key={s.id} className="mb-4">
            <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="font-medium">
                {code} · {s.pages.length} page(s)
              </p>
              <div className="flex items-center gap-2">
                <label htmlFor={`name-${s.id}`} className="sr-only">
                  Student name for {code} (optional)
                </label>
                <input
                  id={`name-${s.id}`}
                  value={s.name}
                  disabled={locked}
                  onChange={(e) =>
                    setSubs((all) =>
                      all.map((x) => (x.id === s.id ? { ...x, name: e.target.value } : x)),
                    )
                  }
                  placeholder="Student name (optional)"
                  className={input + " sm:w-64"}
                />
                {subs.length > 1 && !locked && (
                  <button
                    type="button"
                    aria-label={`Remove ${code}`}
                    onClick={() => setSubs((all) => all.filter((x) => x.id !== s.id))}
                    className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border hover:bg-muted"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>
            {!locked && (
              <>
                <label
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDrag(s.id);
                  }}
                  onDragLeave={() => setDrag(null)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDrag(null);
                    add(e.dataTransfer.files, s.id);
                  }}
                  className={
                    "hidden cursor-pointer flex-col items-center rounded-2xl border-2 border-dashed p-10 text-center transition md:flex " +
                    (drag === s.id ? "border-primary bg-secondary" : "hover:border-primary")
                  }
                >
                  <UploadCloud className="mb-2 h-10 w-10 text-primary" />
                  <span className="font-medium">Drag & drop pages here</span>
                  <span className="text-sm text-muted-foreground">
                    or click to browse · JPG, PNG
                  </span>
                  <input
                    type="file"
                    multiple
                    accept="image/*"
                    aria-label={`Add pages for ${code}`}
                    className="sr-only"
                    onChange={(e) => {
                      add(e.target.files, s.id);
                      e.target.value = "";
                    }}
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
                      onChange={(e) => {
                        add(e.target.files, s.id);
                        e.target.value = "";
                      }}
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
                      onChange={(e) => {
                        add(e.target.files, s.id);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
              </>
            )}
            {s.pages.length > 0 && (
              <ul
                className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4"
                aria-label={`${code} pages`}
              >
                {s.pages.map((p) => (
                  <li key={p.id} className="relative overflow-hidden rounded-xl border">
                    <img
                      src={p.url}
                      alt={p.file.name}
                      className="aspect-[3/4] w-full object-cover"
                    />
                    {!locked && (
                      <button
                        type="button"
                        aria-label={`Remove page ${p.file.name}`}
                        onClick={() =>
                          setSubs((all) =>
                            all.map((x) =>
                              x.id === s.id
                                ? { ...x, pages: x.pages.filter((y) => y.id !== p.id) }
                                : x,
                            ),
                          )
                        }
                        className="absolute right-1 top-1 grid h-9 w-9 place-items-center rounded-full bg-card"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    )}
                    {p.warnings.length > 0 && (
                      <div className="absolute inset-x-1 bottom-1 flex flex-col items-start gap-1">
                        {p.warnings.map((w) => (
                          <StatusBadge key={w} tone="warning">
                            {w}
                          </StatusBadge>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {s.pages.some((p) => p.warnings.length > 0) && (
              <p className="mt-3 flex items-center gap-2 text-sm text-warning">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                Some pages may be hard to read. Consider retaking them.
              </p>
            )}
          </Panel>
        );
      })}
      {result ? (
        <Panel className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm">
            Exam uploaded. Pages marked above may be graded less reliably; check them in the review
            queue.
          </p>
          <Link
            to="/exams/$examId/rubric"
            params={{ examId: result.examId }}
            className={btn.primary}
          >
            Continue to rubric
            <ArrowRight className="h-5 w-5" />
          </Link>
        </Panel>
      ) : (
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <button
            type="button"
            disabled={locked}
            onClick={() => setSubs((all) => [...all, { id: newId(), name: "", pages: [] }])}
            className={btn.outline}
          >
            <Plus className="h-5 w-5" />
            Add another student
          </button>
          <div className="flex flex-col gap-2 sm:items-end">
            <button
              type="button"
              onClick={() => upload.mutate()}
              disabled={problem !== null || upload.isPending}
              aria-describedby={problem ? "upload-hint" : undefined}
              className={btn.primary + " disabled:cursor-not-allowed disabled:opacity-50"}
            >
              {upload.isPending ? (
                <Loader2 className="h-5 w-5 animate-spin" />
              ) : (
                <UploadCloud className="h-5 w-5" />
              )}
              {upload.isPending ? "Uploading…" : "Upload & continue"}
            </button>
            {problem && (
              <p id="upload-hint" className="text-sm text-muted-foreground">
                {problem}
              </p>
            )}
          </div>
        </div>
      )}
    </>
  );
}
