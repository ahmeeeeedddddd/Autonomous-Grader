# GradeAssist REST API Contract

This document specifies the REST API contract between the **GradeAssist** frontend and backend services. It is derived from the TypeScript API client layer in `frontend/src/api/` and serves as the authoritative specification for implementing the FastAPI backend.

All endpoints adhere to REST conventions with JSON payloads unless multipart file upload is used.

---

## Base URL & Conventions
- **Base URL**: `http://localhost:8000` (configurable via `VITE_API_BASE_URL`)
- **Prefix**: `/api/v1`
- **Data formats**:
  - Request bodies: `application/json` (or `multipart/form-data` for image scans)
  - Response bodies: `application/json; charset=utf-8`
  - Dates: ISO 8601 strings (`YYYY-MM-DD` or `YYYY-MM-DDTHH:mm:ssZ`)

---

## 1. System Health

### `GET /health`
Check service health and readiness.

- **Request**: None
- **Response** `200 OK`:
```json
{
  "status": "ok"
}
```

---

## 2. Exams & Submissions

### `GET /api/v1/exams`
Fetch list of all exams and high-level grading progress.

- **Request**: None
- **Response** `200 OK`:
```json
[
  {
    "id": "bio-101-mid",
    "title": "Midterm Exam",
    "course": "BIO 101 · Cell Biology",
    "date": "2026-11-14",
    "status": "review",
    "students": 5,
    "graded": 5,
    "needsReview": 4,
    "appeals": 1
  }
]
```
- **Statuses**: `"processing" | "review" | "completed"`

---

### `GET /api/v1/exams/{examId}`
Retrieve metadata and aggregate grading statistics for a specific exam.

- **Path Parameters**:
  - `examId` (string, required)
- **Response** `200 OK`:
```json
{
  "id": "bio-101-mid",
  "title": "Midterm Exam",
  "course": "BIO 101 · Cell Biology",
  "date": "2026-11-14",
  "status": "review",
  "students": 5,
  "graded": 5,
  "needsReview": 4,
  "appeals": 1
}
```
- **Response** `404 Not Found`:
```json
{
  "detail": "Exam not found"
}
```

---

### `POST /api/v1/exams/upload`
Upload batch scanned or photographed exam submissions.

- **Request Body** (`application/json` or `multipart/form-data`):
```json
{
  "title": "BIO 101 Midterm",
  "submissions": [
    {
      "studentId": 1,
      "fileNames": ["page1.jpg", "page2.jpg"]
    }
  ]
}
```
- **Response** `201 Created`:
```json
{
  "examId": "bio-101-mid",
  "status": "processing"
}
```

**Multipart form (added for Task 13/14, recommended).** Send real image files with `multipart/form-data`:
- `payload` (text field): the JSON object above. Each submission may add an optional `"name"` (student's real name, kept only in the anonymizer mapping) and the top level may add an optional `"course"` string.
- `files` (repeated file field): every page image. A file is matched to a submission by its filename appearing in that submission's `fileNames`.

The multipart response adds a per-page image quality check (Task 2):
```json
{
  "examId": "exam-7f3a2c",
  "status": "processing",
  "pages": [
    { "studentId": 1, "fileName": "page1.jpg", "pageId": "pg-91ab", "qualityOk": false, "warnings": ["Looks blurry"] }
  ]
}
```
- `400` if no files are sent, a `fileNames` entry has no matching file, or a file is not a readable image.
- The JSON-only form is kept for backward compatibility; it creates the exam and students with no pages.

---

### `POST /api/v1/exams/{examId}/rubric`
Configure plain-text grading criteria and parsed breakdown for an exam.

- **Path Parameters**:
  - `examId` (string, required)
- **Request Body**:
```json
{
  "examId": "bio-101-mid",
  "rawCriteria": "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for direction of water, 1 pt for consequence.\nQ4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.",
  "parsedRows": [
    {
      "q": "Q3",
      "topic": "Osmosis",
      "items": [
        ["Names osmosis", 2],
        ["Direction of water", 2],
        ["Consequence", 1]
      ]
    }
  ],
  "mcKeys": [
    {
      "q": "Q1",
      "key": "B",
      "confirmed": true
    }
  ]
}
```
- **Response** `200 OK`:
```json
{
  "success": true
}
```

---

## 3. Students & Grading Progress

### `GET /api/v1/students`
List student roster and grading status.

- **Query Parameters**:
  - `examId` (string, optional)
- **Response** `200 OK`:
```json
[
  {
    "id": "s1",
    "code": "Student 014",
    "name": "Maya Thompson",
    "status": "review",
    "score": 31
  },
  {
    "id": "s2",
    "code": "Student 027",
    "name": "Daniel Okafor",
    "status": "graded",
    "score": 38
  }
]
```
- **Student Statuses**: `"graded" | "grading" | "queued" | "review"`

---

## 4. Review Queue & Answer Details

### `GET /api/v1/review/queue`
Retrieve flagged student answers requiring professor review, sorted by priority.

- **Query Parameters**:
  - `reason` (string, optional): Filter by flag reason (e.g. `"Grade depends on unclear word"`)
  - `question` (string, optional): Filter by question identifier (e.g. `"Q3"`)
- **Response** `200 OK`:
```json
[
  {
    "id": "a1",
    "examId": "bio-101-mid",
    "studentId": "s1",
    "question": "Q3",
    "questionText": "Explain how water moves across the cell membrane in a hypertonic solution. (5 pts)",
    "type": "written",
    "reasons": [
      "Grade depends on unclear word"
    ],
    "priority": 1,
    "transcript": "Water moves out of the cell by [osmosis?] because the solution outside has more solute. The cell shrinks (plasmolysis in plants).",
    "criteria": [
      {
        "id": "c1",
        "label": "Names the correct process",
        "earned": 0,
        "possible": 2,
        "justification": "Key word is unclear — could read 'osmosis' or 'diffusion'.",
        "confidence": 0.42
      }
    ],
    "boxes": [
      {
        "id": "b1",
        "x": 8,
        "y": 18,
        "w": 40,
        "h": 10,
        "kind": "earned",
        "criterionId": "c2",
        "text": "moves out of the cell"
      }
    ],
    "sensitivity": {
      "word": "osm?sis",
      "options": [
        { "reading": "osmosis", "score": "5/5" },
        { "reading": "diffusion", "score": "3/5" }
      ]
    },
    "injection": null
  }
]
```
- **Flag Reasons**:
  - `"Unclear handwriting"`
  - `"Ambiguous mark"`
  - `"Grade depends on unclear word"`
  - `"Possible instruction in answer"`

---

### `GET /api/v1/review/answers/{answerId}`
Retrieve complete answer grading details, OCR evidence, and bounding box annotations.

- **Path Parameters**:
  - `answerId` (string, required)
- **Response** `200 OK`:
  Matches the single `AnswerDetail` object schema shown above.

---

### `POST /api/v1/review/answers/{answerId}/grade`
Accept, override, or update criteria scores for a flagged answer.

- **Path Parameters**:
  - `answerId` (string, required)
- **Request Body**:
```json
{
  "answerId": "a1",
  "scores": {
    "c1": 2,
    "c2": 2,
    "c3": 1
  },
  "comment": "Clarified student wrote 'osmosis'."
}
```
- **Response** `200 OK`:
```json
{
  "success": true
}
```

---

## 5. Appeals

### `GET /api/v1/appeals`
List all student appeals on contested marks.

- **Request**: None
- **Response** `200 OK`:
```json
[
  {
    "id": "ap1",
    "answerId": "a4",
    "studentId": "s1",
    "question": "Q4",
    "reason": "I wrote 'structure' clearly and also mentioned turgor pressure.",
    "original": 3,
    "possible": 3,
    "status": "open"
  }
]
```
- **Appeal Statuses**: `"open" | "stable" | "changed"`

---

### `GET /api/v1/appeals/{appealId}`
Retrieve details for a single appeal.

- **Path Parameters**:
  - `appealId` (string, required)
- **Response** `200 OK`:
```json
{
  "id": "ap1",
  "answerId": "a4",
  "studentId": "s1",
  "question": "Q4",
  "reason": "I wrote 'structure' clearly and also mentioned turgor pressure.",
  "original": 3,
  "possible": 3,
  "status": "open"
}
```

---

### `POST /api/v1/appeals/{appealId}/reevaluate`
Re-evaluate a contested answer using the backend LLM grader.

- **Path Parameters**:
  - `appealId` (string, required)
- **Response** `200 OK`:
```json
{
  "appealId": "ap1",
  "original": 3,
  "reevaluated": 3,
  "status": "stable",
  "justification": "Same criteria met. Turgor pressure noted but not required."
}
```

---

## 6. Analytics

### `GET /api/v1/analytics`
Retrieve topic mastery, identified student misconceptions, and multiple-choice distractor statistics.

- **Query Parameters**:
  - `examId` (string, optional)
- **Response** `200 OK`:
```json
{
  "topics": [
    { "topic": "Cell membrane", "score": 82 },
    { "topic": "Osmosis", "score": 54 },
    { "topic": "Organelles", "score": 76 },
    { "topic": "Protein synthesis", "score": 48 },
    { "topic": "Cell wall", "score": 88 }
  ],
  "misconceptions": [
    { "pct": 58, "text": "confused osmosis with diffusion" },
    { "pct": 40, "text": "omitted the role of tRNA in translation" },
    { "pct": 22, "text": "thought lysosomes produce ATP" }
  ],
  "mcWrong": [
    { "q": "Q1", "option": "C · Lysosome", "pct": 30 },
    { "q": "Q2", "option": "A · Cytoplasm", "pct": 24 }
  ],
  "summary": "The class is strong on structural topics (cell wall, membranes) but struggles with transport processes and translation. Consider revisiting osmosis vs. diffusion with a worked example."
}
```

---

## 7. Settings & Models

### `GET /api/v1/settings/models`
Retrieve available local LLM models installed in Ollama.

- **Request**: None
- **Response** `200 OK`:
```json
[
  "llama-3.1-8b-instruct (local)",
  "qwen2.5-vl-7b (local)",
  "mistral-nemo-12b (local)"
]
```

---

## 8. Additions for Tasks 10, 13 and 14

Everything in this section is **additive**: no existing field or endpoint above changes shape. New fields on existing objects are optional.

### 8.1 New optional fields on existing objects

| Object | Field | Type | Meaning |
|---|---|---|---|
| `Exam` | `maxScore` | number | Total points available on the exam (sum of all question points). `0` until a rubric is saved. |
| `Exam` | `latestJobId` | string \| null | Most recent grading job for this exam. |
| `Student` | `possible` | number | Same as the exam's `maxScore`, for convenience. |
| `AnswerDetail` | `pageImageUrl` | string \| null | Path (relative to the API base URL) of the **name-masked** page image, e.g. `/api/v1/pages/pg-91ab/image`. Boxes in `boxes` are percentages of this image. |
| `AnswerDetail` | `studentCode` | string | Anonymous code, e.g. `"Student 014"`. |
| `AnswerDetail` | `reviewed` | boolean | `true` once the professor saved a grade for it. |
| `AppealItem` | `reevaluated` | number | Already in `types.ts`; filled after re-evaluation. |
| `AppealItem` | `justification` | string | Verdict summary after re-evaluation. |
| `AppealItem` | `comparison` | `AppealComparisonRow[]` | Side-by-side per-criterion comparison (see 8.6). |
| `AppealItem` | `decision` | `"accepted" \| "rejected" \| null` | Professor's decision on the re-evaluated grade. |
| `ReevaluateAppealResponse` | `comparison` | `AppealComparisonRow[]` | Same as above. |

### 8.2 Grading jobs

#### `POST /api/v1/exams/{examId}/grade`
Start grading every uploaded page of the exam in the background.
- **Response** `202 Accepted`: `{ "jobId": "job-12ab", "status": "queued" }`
- `404` unknown exam. `409` if no rubric is saved, if no pages are uploaded, or if any multiple-choice key is not confirmed (`detail` names the questions). `409` if a job for this exam is already queued or running. `503` if the exam has written questions and the local model is not running.
- Calling it again re-grades only the answers the professor has **not** reviewed yet. Stored handwriting results are reused, and the professor's corrections so far are applied (Task 10: few-shot examples and score calibration). Reviewed answers are never overwritten.

#### `GET /api/v1/jobs/{jobId}`
#### `GET /api/v1/exams/{examId}/jobs/latest`
- **Response** `200 OK`:
```json
{
  "id": "job-12ab",
  "examId": "exam-7f3a2c",
  "status": "running",
  "progress": 40,
  "currentStep": "Reading handwriting · Student 003 · Q4",
  "error": null,
  "startedAt": "2026-12-14T10:00:00Z",
  "finishedAt": null
}
```
- `status`: `"queued" | "running" | "done" | "failed"`. `progress` is an integer 0–100.
- `404` unknown job / exam has no job.

### 8.3 Rubric and answer key (Task 5)

#### `POST /api/v1/rubric/parse`
Parse plain-text criteria into a preview. Does not save anything.
- **Request**: `{ "rawCriteria": "Q1 (2 pts, Organelles, MCQ): Which organelle ...\nQ3 (5 pts, Osmosis): 2 pts for ..." }`
- **Response** `200 OK`:
```json
{
  "parsedRows": [ { "q": "Q3", "topic": "Osmosis", "items": [["Names osmosis", 2], ["Direction of water", 2], ["Consequence", 1]] } ],
  "mcQuestions": [ { "q": "Q1", "topic": "Organelles", "points": 2, "text": "Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus" } ]
}
```
- `422` if nothing could be parsed.

#### `POST /api/v1/exams/{examId}/answer-key/upload`
`multipart/form-data` with one `file` field (CSV, JSON or plain text such as `Q1: B`).
- **Response** `200 OK`: `{ "mcKeys": [ { "q": "Q1", "key": "B", "confirmed": true } ] }`. Uploaded keys count as professor-confirmed.
- `422` if the file has no valid keys.

#### `POST /api/v1/exams/{examId}/answer-key/suggest`
Ask the local model to suggest keys for the exam's multiple-choice questions (from the saved rubric, or from `rawCriteria` in the body if given).
- **Request** (optional): `{ "rawCriteria": "..." }`
- **Response** `200 OK`:
```json
{
  "mcKeys": [ { "q": "Q1", "key": "B", "confirmed": false } ],
  "suggestions": [ { "q": "Q1", "key": "B", "confidence": 0.82, "rationale": "Mitochondria produce ATP." } ]
}
```
- Suggested keys are **never** confirmed; the professor confirms them and the frontend sends them with `POST /rubric` (`confirmed: true`).
- `503` if the local model is not running.

`POST /api/v1/exams/{examId}/rubric` (section 2) is unchanged in shape. The backend parses `rawCriteria`, then applies the professor's edits from `parsedRows` (topics, criterion labels and points) and `mcKeys`.

### 8.4 Page images

#### `GET /api/v1/pages/{pageId}/image`
Returns the **name-masked**, deskewed page image (`image/png`). The original photo is never served. `404` unknown page.

### 8.5 Review helpers (Task 10)

`GET /api/v1/review/queue` also accepts an optional `examId` query parameter and an optional `includeReviewed=true` (default: only flagged answers not yet reviewed).

#### `GET /api/v1/review/next-suggested?examId=...`
Active-learning pick: the unreviewed answer whose professor grade would teach the grader the most.
- **Response** `200 OK`: `{ "answerId": "a-31", "reason": "Low confidence on Q3 and unlike answers you already graded" }`, or `{ "answerId": null, "reason": "Nothing left to review" }`.

#### `GET /api/v1/corrections/stats?examId=...`
- **Response** `200 OK`:
```json
{
  "total": 12,
  "minForCalibration": 5,
  "byQuestion": [ { "question": "Q3", "count": 7, "calibrated": true } ]
}
```

`POST /api/v1/review/answers/{answerId}/grade` (section 4) is unchanged in shape. Each changed criterion is stored as a professor correction (Task 10).

### 8.6 Appeals

#### `POST /api/v1/appeals`
- **Request**: `{ "answerId": "a-31", "reason": "I wrote 'osmosis' clearly." }`
- **Response** `201 Created`: the new `AppealItem` with `status: "open"`.
- `404` unknown answer. `409` if the answer already has an open appeal.

#### `POST /api/v1/appeals/{appealId}/reevaluate`
Unchanged, plus `comparison`:
```json
{
  "appealId": "ap1",
  "original": 3,
  "reevaluated": 4,
  "status": "changed",
  "justification": "Re-evaluation suggested score changes on c2 (Prevents bursting): 1 -> 2/2.",
  "comparison": [
    {
      "criterionId": "c2",
      "label": "Prevents bursting",
      "original": 1,
      "reevaluated": 2,
      "possible": 2,
      "delta": 1,
      "originalJustification": "...",
      "reevaluatedJustification": "..."
    }
  ]
}
```
- `503` if the local model is not running.

#### `POST /api/v1/appeals/{appealId}/decision`
The professor stays in control: a re-evaluated grade is applied only after this call.
- **Request**: `{ "accept": true, "comment": "Agree with second examiner." }`
- **Response** `200 OK`: the updated `AppealItem` (`decision` set). If accepted, the answer's scores become the re-evaluated scores.
- `409` if the appeal has not been re-evaluated yet.

### 8.7 Analytics export (Task 12)

#### `GET /api/v1/analytics/export?examId=...&format=html|json|csv`
- `html`: self-contained report (`text/html`), `json`: full report (`application/json`), `csv`: zip of the CSV tables (`application/zip`).
- Sent with `Content-Disposition: attachment`.
- `400` unknown format. `404` if the exam has no graded answers.

### 8.8 Settings and local model status

#### `GET /api/v1/settings`
#### `PUT /api/v1/settings`
- **Body / Response**: `{ "model": "qwen2.5:3b", "anonymous": true }`. `PUT` accepts any subset and returns the full settings.
- `422` if `model` is not one of `GET /settings/models`.

#### `GET /api/v1/settings/ollama/status`
```json
{ "connected": true, "baseUrl": "http://localhost:11434", "model": "qwen2.5:3b", "modelAvailable": true, "version": "0.13.0", "error": null }
```
`GET /api/v1/settings/models` returns the raw installed model names (e.g. `"qwen2.5:3b"`), which are the values accepted by `PUT /settings`. It returns `[]` when Ollama is not running.

### 8.9 Errors

All errors use `{ "detail": "<human-readable message>" }`. `503` always means the local model (Ollama) is not reachable.
