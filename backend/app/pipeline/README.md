# Pipeline Modules

Files are numbered by task order (`stepNN_...`) so every module plugs into the shared schemas defined in `step01_schemas.py`. All twelve pipeline steps are implemented. The backend (Task 13, `backend/app/services/pipeline.py`) chains them for every uploaded page: Task 2 → Task 3 / Task 4 → Task 7 + Task 6 (+ Task 10 once the professor has made corrections) → Task 8 → Task 9.

| Step | File | Task | Status | Reads | Writes |
|---|---|---|---|---|---|
| 01 | `step01_schemas.py` | Task 1: Scope, dataset & schemas | Implemented | — | Shared Pydantic models & JSON schemas |
| 02 | `step02_preprocessing.py` | Task 2: Preprocessing, layout & anonymization | Implemented | Raw exam image | `Page`, `list[Region]` |
| 03 | `step03_handwriting.py` | Task 3: Handwriting recognition (HTR) | Implemented | `Page`, written `Region`s | `list[Word]`, transcript |
| 04 | `step04_mcq_marks.py` | Task 4: Multiple-choice mark detection | Implemented | `Page`, MCQ `Region`s | `list[McqMark]` |
| 05 | `step05_rubric.py` | Task 5: Rubric parsing & answer key | Implemented | Professor raw criteria | `list[Question]` (`Criterion`, `McqKey`) |
| 06 | `step06_grading.py`, `step06_prompts.py` | Task 6: Answer evaluation & justification | Implemented | `Question`, `list[Word]` or `McqMark` | `AnswerResult` |
| 07 | `step07_injection.py` | Task 7: Prompt-injection defense | Implemented | `list[Word]`, `AnswerResult` | Sanitized transcript & flag |
| 08 | `step08_evidence.py` | Task 8: Evidence highlighting | Implemented | `AnswerResult`, `list[Word]` / `McqMark`, page size | `list[EvidenceBox]` (% coords for UI) |
| 09 | `step09_uncertainty.py` | Task 9: Uncertainty-aware grading | Implemented | `Question`, `AnswerResult`, `list[Word]` or `McqMark` (+ optional Task 4 `OptionAnalysis`), `InjectionReport` | `UncertaintyReport` (flag reasons, sensitivity, priority); `to_frontend_review_fields()` |
| 10 | `step10_corrections.py` | Task 10: Learning from professor corrections | Implemented | Professor corrections (`Correction`), `Question`, sanitized transcript | Few-shot calibrated grading, per-criterion score calibration, active-learning review order |
| 11 | `step11_appeals.py` | Task 11: Appeal assistant | Implemented | `AnswerResult`, `list[EvidenceBox]`, appeal reason | `AppealResult` |
| 12 | `step12_analytics.py` | Task 12: Class analytics | Implemented | `list[Question]`, `list[AnswerResult]` | `ClassAnalyticsReport`; `to_frontend_analytics()`; JSON/CSV/HTML export |
| — | `llm.py` | Shared Ollama entry point (Task 13 client behind it) | Implemented | Prompt + JSON schema | Parsed JSON dict |

## Plugging in teammate modules

1. Import the shared models from `app.pipeline.step01_schemas` (or validate against `backend/schemas/*.schema.json`).
2. Add your module using the matching `stepNN_<name>.py` filename from the table above.
3. `chat_json()` in `llm.py` now delegates to `app/services/ollama_client.py`. Keep its name and signature: every module binds it as a default `llm_fn` at import time. The model is resolved at call time from the professor's Settings.

## Task 9: uncertainty-aware grading (`step09_uncertainty.py`)

`assess_answer(question, result, words=..., mcq_mark=..., option_analyses=..., injection_report=...)` returns an `UncertaintyReport`:

- **Combined confidence** = HTR confidence (mean and weakest word, averaged) × mark confidence × points-weighted grader confidence.
- **Sensitivity check, written answers.** Each low-confidence word (relevant words first, at most 3 per answer) is re-graded once per distinct candidate reading from the HTR beam. If the total moves by at least 0.5 pts, the reason is `Grade depends on unclear word`. Regrading uses Task 6 through the Ollama client by default; pass `regrade_fn` to override it. Identical transcripts are cached.
- **Sensitivity check, MCQ.** Each plausible reading of an ambiguous mark (multiple, faint, crossed, or low confidence) is scored against the confirmed key. The reason `Ambiguous mark` is raised only when the key is among the readings, so the grade actually changes. Pass Task 4 `OptionAnalysis` rows for exact candidates; without them the candidate set is conservative.
- `Unclear handwriting` is raised when a relevant or very-low-confidence word cannot be tested (no alternatives, or regrading failed), or when at least 30% of the words are low confidence.
- `Possible instruction in answer` is always raised when Task 7 flagged an injection. Sensitivity then runs on the sanitized words.
- `build_review_queue(reports)` assigns priority 1..N. The score is 0.5·(score swing / possible) + 0.3·(1 − combined confidence) + 0.2·injection risk.
- `to_frontend_review_fields(report)` gives `reasons`, `priority`, `sensitivity {word, options[{reading, score}]}` and `injection` for `AnswerDetail`.

Evaluation: `python -m app.evaluation.eval09_uncertainty` writes `results/task09_uncertainty.json`.

## Task 12: class analytics (`step12_analytics.py`)

`compute_class_analytics(questions, results, exclude_answer_ids=..., use_llm=False)` returns a `ClassAnalyticsReport`:

- **Topic mastery.** Earned/possible points per criterion topic tag (falling back to the question topic), labelled strong (≥ 75%), moderate, or weak (< 50%).
- **Misconceptions.** Per written question, answers that missed a criterion (< 50% of its points) are clustered with TF-IDF text features plus a missed-criteria vector (SciPy average-linkage, cosine). Clusters that missed the same strict subset of criteria are merged. Each cluster is labelled from its missed criteria and the words that set it apart from correct answers. With `use_llm=True` the local model writes a short phrase instead, with the keyword label as fallback. Student text is passed to the model only as delimited data.
- **MCQ distractors.** Option distribution per question and the most-chosen wrong option, with option labels parsed from the question text.
- **Summary.** A template summary built from the computed numbers; `use_llm=True` lets the local model rephrase it from those facts only.
- **Export.** `to_frontend_analytics()` gives the `GET /api/v1/analytics` payload. `export_report(report, out_dir)` writes `analytics.json`, four CSVs, and a self-contained `analytics_report.html` with charts (light/dark, table views, all student text HTML-escaped).

Pass injection-flagged answer IDs in `exclude_answer_ids` so neutralized attacks are not reported as misconceptions. Evaluation: `python -m app.evaluation.eval12_analytics` writes `results/task12_analytics.json` and `results/task12_analytics_report/`.
