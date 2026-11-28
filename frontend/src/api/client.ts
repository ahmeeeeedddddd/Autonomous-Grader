/**
 * Base HTTP client that switches between "mock" and "live" mode based on VITE_API_MODE.
 */

const API_MODE = (import.meta.env.VITE_API_MODE || "mock").toLowerCase();
const BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const isLiveMode = (): boolean => API_MODE === "live";

export const mockDelay = <T>(value: T, ms = 250): Promise<T> =>
  new Promise<T>((resolve) => setTimeout(() => resolve(value), ms));

export async function fetchApi<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${BASE_URL.replace(/\/+$/, "")}${path.startsWith("/") ? path : `/${path}`}`;
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      ...init?.headers,
    },
    ...init,
  });

  if (!response.ok) {
    let errorDetail = `HTTP ${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body && typeof body === "object" && "detail" in body) {
        errorDetail = String(body.detail);
      }
    } catch {
      // Ignore json parse error
    }
    throw new Error(errorDetail);
  }

  return response.json() as Promise<T>;
}
