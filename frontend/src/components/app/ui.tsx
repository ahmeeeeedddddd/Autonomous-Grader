import { AlertTriangle, CheckCircle2, Inbox, Loader2, XCircle } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { describeError } from "@/api/client";
import { cn } from "@/lib/utils";

export function PageHeader({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">{title}</h1>
        {subtitle && <p className="mt-1 text-muted-foreground">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn("rounded-2xl border bg-card p-5 shadow-card", className)}>{children}</div>
  );
}

type Tone = "success" | "warning" | "danger" | "info" | "neutral";
const tones: Record<Tone, string> = {
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-destructive",
  info: "bg-secondary text-secondary-foreground",
  neutral: "bg-muted text-muted-foreground",
};
const icons: Record<Tone, ReactNode> = {
  success: <CheckCircle2 className="h-3.5 w-3.5" />,
  warning: <AlertTriangle className="h-3.5 w-3.5" />,
  danger: <XCircle className="h-3.5 w-3.5" />,
  info: <Loader2 className="h-3.5 w-3.5" />,
  neutral: null,
};

export function StatusBadge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium",
        tones[tone],
      )}
    >
      {icons[tone]}
      {children}
    </span>
  );
}

export function Confidence({ value }: { value: number }) {
  const tone: Tone = value >= 0.8 ? "success" : value >= 0.55 ? "warning" : "danger";
  return (
    <StatusBadge tone={tone}>
      {Math.round(value * 100)}% {value >= 0.8 ? "confident" : "uncertain"}
    </StatusBadge>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-xl bg-muted", className)} />;
}

export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-busy="true">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-20" />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  text,
  action,
}: {
  title: string;
  text: string;
  action?: ReactNode;
}) {
  return (
    <Panel className="flex flex-col items-center py-12 text-center">
      <Inbox className="mb-3 h-10 w-10 text-muted-foreground" />
      <h2 className="font-semibold">{title}</h2>
      <p className="mt-1 max-w-sm text-muted-foreground">{text}</p>
      {action && <div className="mt-4">{action}</div>}
    </Panel>
  );
}

export function ErrorState({ onRetry, error }: { onRetry?: () => void; error?: unknown }) {
  return (
    <Panel className="py-10 text-center">
      <XCircle className="mx-auto mb-2 h-8 w-8 text-destructive" />
      <p className="font-medium" role="alert">
        Couldn't load this data.
      </p>
      {error != null && (
        <p className="mt-1 text-sm text-muted-foreground">{describeError(error)}</p>
      )}
      {onRetry && (
        <button onClick={onRetry} className="mt-3 min-h-11 rounded-lg border px-4 hover:bg-muted">
          Try again
        </button>
      )}
    </Panel>
  );
}

const baseBtn =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-5 font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50";

export const btn = {
  primary: `${baseBtn} bg-primary text-primary-foreground hover:opacity-90 focus-visible:ring-offset-2`,
  accent: `${baseBtn} bg-accent text-accent-foreground hover:opacity-90`,
  outline: `${baseBtn} border bg-card hover:bg-muted`,
};

export function ActionBtn({
  variant = "primary",
  loading = false,
  icon,
  disabled,
  className,
  children,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof btn;
  loading?: boolean;
  icon?: ReactNode | undefined;
}) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={cn(btn[variant], className)}
      {...props}
    >
      {loading ? <Loader2 className="h-5 w-5 animate-spin" /> : icon}
      {children}
    </button>
  );
}
