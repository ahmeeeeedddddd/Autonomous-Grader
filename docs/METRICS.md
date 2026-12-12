# Evaluation Metrics Sheet

Metrics implemented in `backend/app/evaluation/metrics.py` for evaluating the pipeline end-to-end.

| Metric | Formula / Definition | Target | Function | Primary Task |
|---|---|---|---|---|
| **Character Error Rate (CER)** | `(S + D + I) / N_chars` over normalized transcripts | < 0.10 | `cer()`, `corpus_htr_metrics()` | Task 3, Task 15 |
| **Word Error Rate (WER)** | `(S + D + I) / N_words` over whitespace-split tokens | < 0.20 | `wer()`, `corpus_htr_metrics()` | Task 3, Task 15 |
| **MCQ Mark-Detection Accuracy** | `correct_selections / total_mcqs` (overall + per `mcq_case`) | >= 0.95 overall, >= 0.85 hard cases | `mcq_accuracy()` | Task 4, Task 15 |
| **Human Grade Agreement (Exact)** | Fraction of answers within tolerance of human score | >= 0.75 | `grade_agreement()` | Task 6, Task 15 |
| **Human Grade Agreement (MAE)** | Mean `|human_score - model_score|` in points | <= 0.35 pts | `grade_agreement()` | Task 6, Task 15 |
| **Human Grade Agreement (QWK)** | Quadratic Weighted Kappa on 0.5-pt score bins | >= 0.80 | `grade_agreement()` | Task 6, Task 15 |
| **Review Time Saved** | `(T_manual - T_assisted) / T_manual` where `T_assisted` covers flagged answers only | >= 0.60 | `review_time_saved()` | Task 9, Task 15 |

## Timing Baseline for Review Time Saved

- Default manual grading assumption: `45 s` per written/MCQ answer (`manual_sec_per_answer=45.0`).
- Default assisted review assumption: `20 s` per flagged answer with highlighted evidence boxes (`review_sec_per_flagged=20.0`).
- Replace defaults with measured timings during the Task 15 evaluation study.
