/**
 * Dependency-free screen test helpers.
 *
 * `@testing-library/react` needs its `@testing-library/dom` peer, which is not installed, so these
 * helpers render with `react-dom/client` + `act` and query the DOM directly.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  type AnyRoute,
} from "@tanstack/react-router";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";

import { AppProvider } from "@/components/app/app-context";
// Importing the generated tree gives every file route its id, so `Route.useParams()` works.
import "@/routeTree.gen";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mounted: { root: Root; container: HTMLElement }[] = [];

export function cleanup() {
  for (const m of mounted.splice(0)) {
    act(() => m.root.unmount());
    m.container.remove();
  }
}

/**
 * Render one file route's component inside a minimal router (no <html> shell, no stylesheets).
 * `path` is the route's path pattern, `url` the location to open.
 */
export async function renderRoute(fileRoute: AnyRoute, path: string, url: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const root = createRootRoute({
    component: () => (
      <QueryClientProvider client={queryClient}>
        <AppProvider>
          <Outlet />
        </AppProvider>
      </QueryClientProvider>
    ),
  });
  const page = createRoute({
    getParentRoute: () => root,
    path,
    ...(fileRoute.options.component ? { component: fileRoute.options.component } : {}),
    ...(fileRoute.options.validateSearch
      ? { validateSearch: fileRoute.options.validateSearch }
      : {}),
  });
  const fallback = createRoute({
    getParentRoute: () => root,
    path: "$",
    component: () => <p>Navigated away</p>,
  });
  const router = createRouter({
    routeTree: root.addChildren([page, fallback]),
    history: createMemoryHistory({ initialEntries: [url] }),
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  const reactRoot = createRoot(container);
  mounted.push({ root: reactRoot, container });
  await act(async () => {
    reactRoot.render(<RouterProvider router={router} />);
  });
  return { container, router, queryClient };
}

/** Poll `fn` until it stops throwing (or returns a truthy value), flushing React between tries. */
export async function waitFor<T>(fn: () => T, timeout = 3000): Promise<NonNullable<T>> {
  const start = Date.now();
  let lastError: unknown;
  while (Date.now() - start < timeout) {
    try {
      const value = fn();
      if (value) return value as NonNullable<T>;
    } catch (err) {
      lastError = err;
    }
    await act(async () => {
      await new Promise((r) => setTimeout(r, 20));
    });
  }
  throw lastError instanceof Error ? lastError : new Error("waitFor timed out");
}

const textOf = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();

/** Find the smallest element whose text contains `text`. */
export function queryByText(text: string | RegExp, root: ParentNode = document.body) {
  const all = Array.from(root.querySelectorAll("*")).filter((el) => {
    const t = textOf(el);
    return typeof text === "string" ? t.includes(text) : text.test(t);
  });
  return all.find((el) => !all.some((other) => other !== el && el.contains(other))) ?? null;
}

export const findByText = (text: string | RegExp) => waitFor(() => queryByText(text));

/** Find a button (or link) by its accessible text or aria-label. */
export function queryButton(name: string | RegExp, root: ParentNode = document.body) {
  return (
    Array.from(root.querySelectorAll<HTMLElement>("button, a")).find((el) => {
      const label = el.getAttribute("aria-label") ?? textOf(el);
      return typeof name === "string" ? label.includes(name) : name.test(label);
    }) ?? null
  );
}

export const findButton = (name: string | RegExp) => waitFor(() => queryButton(name));

export async function click(el: Element) {
  await act(async () => {
    (el as HTMLElement).click();
  });
}

/** Set an input/textarea value the way React's onChange expects. */
export async function typeInto(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = Object.getPrototypeOf(el) as object;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
  await act(async () => {
    setter?.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

export async function selectOption(el: HTMLSelectElement, value: string) {
  await act(async () => {
    el.value = value;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

export async function chooseFiles(input: HTMLInputElement, files: File[]) {
  await act(async () => {
    Object.defineProperty(input, "files", { configurable: true, value: files });
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
