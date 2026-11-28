import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { api } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, Panel, StatusBadge, Skeleton } from "@/components/app/ui";

export const Route = createFileRoute("/settings")({
  head: () => ({
    meta: [
      { title: "Settings · GradeAssist" },
      { name: "description", content: "Local model, privacy and display settings." },
      { property: "og:title", content: "Settings · GradeAssist" },
      { property: "og:description", content: "Local model, privacy and display settings." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: SettingsPage,
});

function SettingsPage() {
  const q = useQuery({ queryKey: ["models"], queryFn: api.listModels });
  const [model, setModel] = useState("");
  const { dark, setDark, anonymous, setAnonymous } = useApp();
  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <div className="mb-3 flex items-center justify-between">
            <p className="font-medium">Local AI model</p>
            <StatusBadge tone="success">Connected to local model</StatusBadge>
          </div>
          {q.isLoading ? (
            <Skeleton className="h-11" />
          ) : (
            <select
              aria-label="Model"
              value={model || q.data?.[0]}
              onChange={(e) => setModel(e.target.value)}
              className="min-h-11 w-full rounded-xl border bg-background px-3"
            >
              {q.data?.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          )}
        </Panel>
        <Panel>
          <p className="mb-3 font-medium">Preferences</p>
          <label className="flex min-h-11 items-center justify-between">
            <span>Dark mode</span>
            <input
              type="checkbox"
              checked={dark}
              onChange={(e) => setDark(e.target.checked)}
              className="h-6 w-6 accent-primary"
            />
          </label>
          <label className="flex min-h-11 items-center justify-between">
            <span>Anonymous grading</span>
            <input
              type="checkbox"
              checked={anonymous}
              onChange={(e) => setAnonymous(e.target.checked)}
              className="h-6 w-6 accent-primary"
            />
          </label>
        </Panel>
        <Panel className="lg:col-span-2">
          <p className="flex items-center gap-2 font-medium">
            <ShieldCheck className="h-5 w-5 text-accent" />
            Data privacy
          </p>
          <p className="mt-1 text-muted-foreground">
            All processing happens locally on your machine. Exam images and student data never leave
            your device.
          </p>
        </Panel>
      </div>
    </>
  );
}
