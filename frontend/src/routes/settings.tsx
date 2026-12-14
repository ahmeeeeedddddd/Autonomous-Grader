import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { ShieldCheck, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api, describeError, type AppSettings, type OllamaStatus } from "@/api";
import { useApp } from "@/components/app/app-context";
import { PageHeader, Panel, StatusBadge, Skeleton, ErrorState } from "@/components/app/ui";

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

function OllamaBadge({ status, loading }: { status?: OllamaStatus | undefined; loading: boolean }) {
  if (loading) return <StatusBadge tone="neutral">Checking local model…</StatusBadge>;
  if (!status) return <StatusBadge tone="danger">Can't reach the backend</StatusBadge>;
  if (!status.connected) return <StatusBadge tone="danger">Ollama not running</StatusBadge>;
  if (!status.modelAvailable) return <StatusBadge tone="warning">Model missing</StatusBadge>;
  return <StatusBadge tone="success">Connected to local model</StatusBadge>;
}

function SettingsPage() {
  const qc = useQueryClient();
  const { dark, setDark, anonymous, setAnonymous } = useApp();
  const models = useQuery({ queryKey: ["models"], queryFn: () => api.listModels() });
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api.getSettings() });
  const status = useQuery({
    queryKey: ["ollama-status"],
    queryFn: () => api.ollamaStatus(),
    refetchInterval: 30_000,
  });

  // Take the server's anonymous-grading preference once it loads.
  const synced = useRef(false);
  useEffect(() => {
    if (settings.data && !synced.current) {
      synced.current = true;
      setAnonymous(settings.data.anonymous);
    }
  }, [settings.data, setAnonymous]);

  const update = useMutation({
    mutationFn: (patch: Partial<AppSettings>) => api.updateSettings(patch),
    onSuccess: (saved, patch) => {
      qc.setQueryData(["settings"], saved);
      qc.invalidateQueries({ queryKey: ["ollama-status"] });
      if (patch.model !== undefined) toast.success(`Model set to ${saved.model}`);
    },
    onError: (err) => {
      toast.error("Couldn't save settings", { description: describeError(err) });
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  const current =
    update.isPending && update.variables?.model ? update.variables.model : settings.data?.model;
  const options = [...(models.data ?? [])];
  if (current && !options.includes(current)) options.unshift(current);
  const s = status.data;

  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">Local AI model</p>
            <div className="flex items-center gap-2" aria-live="polite">
              <OllamaBadge status={s} loading={status.isLoading} />
              <button
                type="button"
                onClick={() => status.refetch()}
                aria-label="Check local model again"
                className="grid h-11 w-11 place-items-center rounded-xl border hover:bg-muted"
              >
                <RefreshCw className={"h-4 w-4 " + (status.isFetching ? "animate-spin" : "")} />
              </button>
            </div>
          </div>
          {models.isLoading || settings.isLoading ? (
            <Skeleton className="h-11" />
          ) : settings.isError ? (
            <ErrorState error={settings.error} onRetry={() => settings.refetch()} />
          ) : (
            <>
              <label htmlFor="model" className="sr-only">
                Model
              </label>
              <select
                id="model"
                value={current ?? ""}
                disabled={update.isPending || options.length === 0}
                onChange={(e) => update.mutate({ model: e.target.value })}
                className="min-h-11 w-full rounded-xl border bg-background px-3"
              >
                {options.length === 0 && <option value="">No models installed</option>}
                {options.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </>
          )}
          {s && (!s.connected || !s.modelAvailable || s.error) && (
            <p className="mt-3 text-sm text-muted-foreground" role="status">
              {!s.connected
                ? `Start Ollama on ${s.baseUrl} to grade and re-evaluate answers.`
                : !s.modelAvailable
                  ? `Model "${s.model}" is not installed. Run "ollama pull ${s.model}" or pick another.`
                  : null}
              {s.error ? ` ${s.error}` : ""}
            </p>
          )}
          {s?.connected && s.version && (
            <p className="mt-2 text-xs text-muted-foreground">Ollama {s.version}</p>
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
              onChange={(e) => {
                setAnonymous(e.target.checked);
                update.mutate({ anonymous: e.target.checked });
              }}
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
