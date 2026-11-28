// Mock API layer: swap these implementations for real backend calls later.
import * as db from "./mock-data";
const delay = <T,>(v: T, ms = 300) => new Promise<T>((r) => setTimeout(() => r(v), ms));

export const api = {
  listExams: () => delay(db.exams),
  getExam: (id: string) => delay(db.exams.find((e) => e.id === id) ?? db.exams[0]!),
  listStudents: () => delay(db.students),
  listReviewQueue: () => delay([...db.answers].sort((a, b) => a.priority - b.priority)),
  getAnswer: (id: string) => delay(db.answers.find((a) => a.id === id) ?? null),
  listAppeals: () => delay(db.appeals),
  getAppeal: (id: string) => delay(db.appeals.find((a) => a.id === id) ?? null),
  getAnalytics: () => delay(db.analytics),
  listModels: () => delay(db.models),
  studentById: (id: string) => db.students.find((s) => s.id === id),
};
