# Pipeline Modules

Files are numbered by task order (`stepNN_...`) so every module plugs into the shared schemas defined in `step01_schemas.py`. Only Tasks **1, 3, 6, 8, and 11** are implemented here; the remaining steps are left open for teammates.

| Step | File | Task | Status | Reads | Writes |
|---|---|---|---|---|---|
| 01 | `step01_schemas.py` | Task 1: Scope, dataset & schemas | Implemented | — | Shared Pydantic models & JSON schemas |
| 02 | `step02_preprocessing.py` | Task 2: Preprocessing, layout & anonymization | Teammate (TODO) | Raw exam image | `Page`, `list[Region]` |
| 03 | `step03_handwriting.py` | Task 3: Handwriting recognition (HTR) | Implemented | `Page`, written `Region`s | `list[Word]`, transcript |
| 04 | `step04_mcq_marks.py` | Task 4: Multiple-choice mark detection | Teammate (TODO) | `Page`, MCQ `Region`s | `list[McqMark]` |
| 05 | `step05_rubric.py` | Task 5: Rubric parsing & answer key | Teammate (TODO) | Professor raw criteria | `list[Question]` (`Criterion`, `McqKey`) |
| 06 | `step06_grading.py`, `step06_prompts.py` | Task 6: Answer evaluation & justification | Implemented | `Question`, `list[Word]` or `McqMark` | `AnswerResult` |
| 07 | `step07_injection.py` | Task 7: Prompt-injection defense | Teammate (TODO) | `list[Word]`, `AnswerResult` | Sanitized transcript & flag |
| 08 | `step08_evidence.py` | Task 8: Evidence highlighting | Implemented | `AnswerResult`, `list[Word]` / `McqMark`, page size | `list[EvidenceBox]` (% coords for UI) |
| 09 | `step09_uncertainty.py` | Task 9: Uncertainty-aware grading | Teammate (TODO) | `list[Word]`, `McqMark`, `AnswerResult`, injection flag | Flag reasons & review priority |
| 10 | `step10_corrections.py` | Task 10: Learning from professor corrections | Teammate (TODO) | Professor overrides, `AnswerResult` | Calibration examples / adjustments |
| 11 | `step11_appeals.py` | Task 11: Appeal assistant | Implemented | `AnswerResult`, `list[EvidenceBox]`, appeal reason | `AppealResult` |
| 12 | `step12_analytics.py` | Task 12: Class analytics | Teammate (TODO) | `list[Question]`, `list[AnswerResult]` | Topic scores & misconceptions |
| — | `llm.py` | Temporary Ollama wrapper (replaced by Task 13) | Temporary shim | Prompt + JSON schema | Parsed JSON dict |

## Plugging in teammate modules

1. Import the shared models from `app.pipeline.step01_schemas` (or validate against `backend/schemas/*.schema.json`).
2. Add your module using the matching `stepNN_<name>.py` filename from the table above.
3. For Task 13: replace the body of `chat_json()` in `llm.py` with the real shared Ollama client so Tasks 6 and 11 pick it up automatically.
