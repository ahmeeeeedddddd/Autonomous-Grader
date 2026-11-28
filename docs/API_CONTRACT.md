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
