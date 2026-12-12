# Dataset Annotation Guide

This guide describes how to collect, scan, and annotate handwritten exam sheets in `data/raw/` and `data/ground_truth/` so every module is evaluated consistently.

## 1. Collecting Sheets

- Print [bio101_midterm_template.html](../data/exam_template/bio101_midterm_template.html) and collect **20–30 completed sheets** across varied handwriting styles (neat, cursive, rushed, faint ink).
- Intentionally include hard MCQ cases across the dataset:
  - `ok`: cleanly circled, ticked, or filled bubble
  - `crossed`: one option crossed out and another selected
  - `multiple`: two options marked ambiguously
  - `faint`: light pencil mark
  - `blank`: unanswered
- Photograph or scan pages as JPEG/PNG under `data/raw/` named `sheet_001_p1.jpg`, `sheet_002_p1.jpg`, etc.
- Remove or cover real student names before committing images to the repository; assign an anonymized `student_ref` (e.g. `student_001`).

## 2. Transcribing Written Answers (for Task 3 CER/WER)

- Record `reference_transcript` **verbatim** as written by the student:
  - Keep spelling mistakes as written (e.g. `osmoses` stays `osmoses`).
  - Keep punctuation that is clearly written; join lines with a single space.
  - Mark completely illegible words as `[?]`.
- Optionally record `reference_words` with tight pixel `bbox` coordinates (`x, y, w, h` in page pixels) when validating word localization.

## 3. Recording MCQ Marks (for Task 4 Accuracy)

- Record `selected_option` as `"A"`, `"B"`, `"C"`, `"D"`, or `null` (for `blank` or genuinely ambiguous `multiple`).
- Set `mcq_case` to one of `"ok"`, `"multiple"`, `"crossed"`, `"faint"`, or `"blank"`.
- If a student crossed out option C and clearly circled B, set `selected_option: "B"` and `mcq_case: "crossed"`.

## 4. Human Grading (for Task 6 & Task 15 Agreement)

- Grade every criterion independently using the rubric in [EXAM_FORMAT.md](EXAM_FORMAT.md).
- Store per-criterion human scores in `human_scores` keyed by `criterion_id` (e.g. `{"c1": 2.0, "c2": 2.0, "c3": 1.0}`).
- Half-point partial credit (`0.5` increments) is allowed when an answer partially satisfies a criterion.
- When two annotators grade the same subset, resolve disagreements > 0.5 pts before finalizing the JSON file.

## 5. Validation

Every file in `data/ground_truth/*.json` must validate against `GroundTruthSheet` in `backend/app/pipeline/step01_schemas.py`.
