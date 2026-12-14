/**
 * Base HTTP client that switches between "mock" and "live" mode based on VITE_API_MODE.
 *
 * The mode and base URL are read at call time (not at module load) so tests can switch them
 * with `vi.stubEnv` without re-importing the module.
 */

const DEFAULT_BASE_URL = "http://localhost:8000";

export const getApiMode = (): string =>
  String(import.meta.env["VITE_API_MODE"] || "mock").toLowerCase();

export const getBaseUrl = (): string =>
  String(import.meta.env["VITE_API_BASE_URL"] || DEFAULT_BASE_URL).replace(/\/+$/, "");

export const isLiveMode = (): boolean => getApiMode() === "live";

export const mockDelay = <T>(value: T, ms = 250): Promise<T> =>
  new Promise<T>((resolve) => setTimeout(() => resolve(value), ms));

/** Error thrown for any failed API call. `status` is 0 when the backend could not be reached. */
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

export const BACKEND_UNREACHABLE = "Can't reach the backend";
export const MODEL_NOT_RUNNING = "Local model not running";

/** Human-readable message for any error thrown by the API layer (used by toasts and ErrorState). */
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
  if (err instanceof Error && err.message) return err.message;
  return "Something went wrong.";
}

/** Turn an API path (e.g. `pageImageUrl` = `/api/v1/pages/pg-1/image`) into an absolute URL. */
export function apiUrl(path: string): string;
export function apiUrl(path: string | null | undefined): string | null;
export function apiUrl(path: string | null | undefined): string | null {
  if (!path) return null;
  if (/^(https?:|blob:|data:)/i.test(path)) return path;
  return `${getBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
}

async function readErrorDetail(response: Response): Promise<string> {
  let detail = `HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ""}`;
  try {
    const text = await response.text();
    if (text) {
      try {
        const body: unknown = JSON.parse(text);
        if (body && typeof body === "object" && "detail" in body) {
          const d = (body as { detail: unknown }).detail;
          // FastAPI validation errors send `detail` as a list of { msg } objects.
          detail = Array.isArray(d)
            ? d
                .map((x) => (x && typeof x === "object" && "msg" in x ? String(x.msg) : String(x)))
                .join("; ")
            : String(d);
        }
      } catch {
        // Not JSON: keep the status line.
      }
    }
  } catch {
    // Body unreadable: keep the status line.
  }
  return detail;
}

/** Low-level request: adds base URL + headers, maps network failures and non-2xx to ApiError. */
export async function requestApi(path: string, init?: RequestInit): Promise<Response> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const headers = new Headers(init?.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  // With FormData the browser must set the multipart boundary itself.
  if (init?.body != null && !isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(apiUrl(path), { ...init, headers });
  } catch {
    throw new ApiError(0, BACKEND_UNREACHABLE);
  }
  if (!response.ok) {
    throw new ApiError(response.status, await readErrorDetail(response));
  }
  return response;
}

/** JSON request. Returns `undefined` for 204 / empty bodies and the raw text for non-JSON bodies. */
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
  const plain = /filename\s*=\s*("?)([^";]+)\1/i.exec(header);
  return plain?.[2]?.trim() ?? null;
}

/** Save a Blob as a file in the browser. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * GET a file and trigger a browser download. Uses the `Content-Disposition` filename when the
 * browser exposes it (cross-origin it needs `Access-Control-Expose-Headers`), else `fallbackName`.
 */
export async function downloadFile(path: string, fallbackName: string): Promise<string> {
  const response = await requestApi(path, { headers: { Accept: "*/*" } });
  const blob = await response.blob();
  const filename =
    filenameFromDisposition(response.headers.get("Content-Disposition")) ?? fallbackName;
  saveBlob(blob, filename);
  return filename;
}
