import type { ParseRubricResponse, RubricMcQuestion, RubricParsedRow } from "../types";

const HEADER =
  /^\s*(Q\s*\d+[a-z]?)\s*\(\s*(\d+(?:\.\d+)?)\s*(?:pts?|points?)\s*(?:,\s*([^,)]+?))?\s*(?:,\s*(MCQ|MC|multiple[- ]choice))?\s*\)\s*[:.-]?\s*(.*)$/i;
const ITEM = /^(\d+(?:\.\d+)?)\s*(?:pts?|points?)\s*(?:for\s+)?(.+)$/i;

const capitalize = (s: string) =>
  s && !/^[a-z][A-Z]/.test(s) ? s.charAt(0).toUpperCase() + s.slice(1) : s;
const cleanLabel = (s: string) =>
  capitalize(
    s
      .trim()
      .replace(/[.;]+$/, "")
      .trim(),
  );

export function parseRubricText(raw: string): ParseRubricResponse {
  const parsedRows: RubricParsedRow[] = [];
  const mcQuestions: RubricMcQuestion[] = [];
  for (const line of raw.split(/\r?\n/)) {
    const m = HEADER.exec(line);
    if (!m) continue;
    const q = (m[1] ?? "").replace(/\s+/g, "").toUpperCase();
    const points = Number(m[2]);
    const topic = (m[3] ?? "").trim() || q;
    const body = (m[5] ?? "").trim();
    if (m[4]) {
      mcQuestions.push({ q, topic, points, text: body });
      continue;
    }
    const items: [string, number][] = [];
    for (const part of body.split(/[,;]\s*(?=\d)/)) {
      const im = ITEM.exec(part.trim());
      if (im?.[2]) items.push([cleanLabel(im[2]), Number(im[1])]);
    }
    if (!items.length) items.push([cleanLabel(body) || topic, points]);
    parsedRows.push({ q, topic, items });
  }
  return { parsedRows, mcQuestions };
}

export function parseMcOptions(text: string): { letter: string; text: string }[] {
  return Array.from(text.matchAll(/\(([A-H])\)\s*([^()]*)/g), (m) => ({
    letter: m[1] ?? "A",
    text: (m[2] ?? "").trim(),
  })).filter((o) => Boolean(o.letter));
}

export function parseAnswerKeyText(text: string): { q: string; key: string }[] {
  const trimmed = text.trim();
  const norm = (q: unknown, key: unknown) => {
    const qq = String(q ?? "")
      .replace(/\s+/g, "")
      .toUpperCase();
    const kk = String(key ?? "")
      .trim()
      .toUpperCase();
    return /^Q\d+[A-Z]?$/.test(qq) && /^[A-H]$/.test(kk) ? { q: qq, key: kk } : null;
  };
  const keep = <T>(x: T | null): x is T => x !== null;
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try {
      const data: unknown = JSON.parse(trimmed);
      if (Array.isArray(data)) {
        return data
          .map((d) =>
            d && typeof d === "object" ? norm(d.q ?? d.question, d.key ?? d.answer) : null,
          )
          .filter(keep);
      }
      if (data && typeof data === "object") {
        return Object.entries(data as Record<string, unknown>)
          .map(([q, key]) => norm(q, key))
          .filter(keep);
      }
    } catch {
      return [];
    }
  }
  return trimmed
    .split(/\r?\n/)
    .map((line) => /^\s*(Q\s*\d+[a-z]?)\s*[:,;=\t-]\s*([A-H])\b/i.exec(line))
    .map((m) => (m ? norm(m[1], m[2]) : null))
    .filter(keep);
}
