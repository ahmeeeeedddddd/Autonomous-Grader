const DEFAULT_BASE_URL = "http://localhost:8000";

export const getApiMode = (): string =>
  String(import.meta.env["VITE_API_MODE"] || "mock").toLowerCase();
export const getBaseUrl = (): string =>
  String(import.meta.env["VITE_API_BASE_URL"] || DEFAULT_BASE_URL).replace(/\/+$/, "");
export const isLiveMode = (): boolean => getApiMode() === "live";
export const mockDelay = <T>(value: T, ms = 250): Promise<T> =>
  new Promise<T>((resolve) => setTimeout(() => resolve(value), ms));

export const BACKEND_UNREACHABLE = "Can't reach the backend";
export const MODEL_NOT_RUNNING = "Local model not running";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 0) return BACKEND_UNREACHABLE;
    if (err.status === 503) {
      return err.detail && err.detail !== MODEL_NOT_RUNNING
        ? `${MODEL_NOT_RUNNING}: ${err.detail}`
        : MODEL_NOT_RUNNING;
    }
    return err.detail;
  }
  if (err instanceof TypeError) return BACKEND_UNREACHABLE;
  return err instanceof Error && err.message ? err.message : "Something went wrong.";
}

export function apiUrl(path: string): string;
export function apiUrl(path: string | null | undefined): string | null;
export function apiUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  if (/^(https?:|blob:|data:)/i.test(path)) return path;
  return `${getBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
}

async function readErrorDetail(response: Response): Promise<string> {
  const fallback = `HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ""}`;
  try {
    const body: unknown = JSON.parse(await response.text());
    if (body && typeof body === "object" && "detail" in body) {
      const d = (body as { detail: unknown }).detail;
      return Array.isArray(d)
        ? d
            .map((x) => (x && typeof x === "object" && "msg" in x ? String(x.msg) : String(x)))
            .join("; ")
        : String(d);
    }
  } catch {
    // Keep fallback status line for non-JSON responses
  }
  return fallback;
}

export async function requestApi(path: string, init?: RequestInit): Promise<Response> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const headers = new Headers(init?.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  if (init?.body != null && !isFormData && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(apiUrl(path), { ...init, headers });
  } catch {
    throw new ApiError(0, BACKEND_UNREACHABLE);
  }
  if (!response.ok) throw new ApiError(response.status, await readErrorDetail(response));
  return response;
}

export async function fetchApi<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await requestApi(path, init);
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (!text) return undefined as T;
  const type = response.headers.get("Content-Type") ?? "";
  if (type.includes("json") || /^[[{]/.test(text.trim())) {
    try {
      return JSON.parse(text) as T;
    } catch {
      if (type.includes("json")) throw new ApiError(response.status, "Invalid JSON from server");
    }
  }
  return text as T;
}

function filenameFromDisposition(header: string | null): string | null {
  if (!header) return null;
  const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // fall through
    }
  }
  return /filename\s*=\s*("?)([^";]+)\1/i.exec(header)?.[2]?.trim() ?? null;
}

export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), {
    href: url,
    download: filename,
    rel: "noopener",
  });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function downloadFile(path: string, fallbackName: string): Promise<string> {
  const response = await requestApi(path, { headers: { Accept: "*/*" } });
  const filename =
    filenameFromDisposition(response.headers.get("Content-Disposition")) ?? fallbackName;
  saveBlob(await response.blob(), filename);
  return filename;
}
