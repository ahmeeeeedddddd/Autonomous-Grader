# GradeAssist: Uncertainty-Aware Exam Grading Assistant with Evidence Tracing and Class Analytics

**Computer Vision Course Project — Final Technical Report**
**Repository:** `ahmeeeeedddddd/Autonomous-Grader` (`feat/tasks-10-13-14-15`) | **Date:** December 2026

---

## 1. Executive Summary

GradeAssist is a local-first, professor-in-the-loop grading assistant for photographed handwritten and multiple-choice exams. It masks student identities before grading, aligns per-criterion scores and justifications to page-percentage evidence boxes, and runs sensitivity re-grading so professors review only grade-affecting uncertainty.

- Preprocessing & Anonymization (Task 2, 12 synthetic sheets): 100.0% fiducials, 0.328 deg deskew error, 0.9542 region IoU, 100% name masking.
- MCQ Mark Detection (Task 4, 44 MCQs): 97.7% overall accuracy and 100.0% on hard cases (blank, crossed, faint, multiple).
- Prompt-Injection Defense (Task 7, 44 cases + live qwen2.5:3b): 100.0% detection (F1=1.00, 0 FP); live model graded mixed attack 2.0/5.0.
- Uncertainty Flagging (Task 9, 300 written + 28 MCQ): Error rate dropped 19.7% -> 1.7% (91.5% recall, 79.3% written / 84.1% MCQ time saved).
- Learning from Corrections (Task 10, synthetic 80/80): Active learning improved exact match 40.0% -> 72.5% at N=5 (vs 62.7% random); MAE 0.394->0.138, QWK 0.857->0.970.
- Appeal Stability (Task 11, 27 offline cases): 93.3% stable on correct grades, 100.0% on adversarial appeals, 91.7% fixed on wrong grades.
- Class Analytics (Task 12, 40 students): 0.976 macro-F1 recovering 5/5 planted misconception clusters.
- End-to-End Platform (Tasks 13-15, 17 synthetic sheets offline): 0 pipeline errors in 8.07s (0.47s/page), 97.1% MCQ detection.

---

## 2. Problem Statement & Design Principles

1. **Professor stays in control:** Flagged answers, AI-suggested MCQ keys (`409` gate), and appeal verdicts require explicit professor confirmation.
2. **Sensitivity over naive confidence:** Re-grades ambiguous words/marks and flags only when the score moves.
3. **Privacy-first local execution:** Names are black-masked (`AnonymizerStore`) and LLM inference runs locally via Ollama (`qwen2.5:3b`).
4. **Shared typed contracts:** Pipeline steps exchange Pydantic v2 schemas (`step01_schemas.py`), mirrored by FastAPI and `frontend/src/api/types.ts`.

---

## 3. System Architecture

`Upload Photo -> Task 2 (Deskew/Quality/Mask) -> Tasks 3/4 (TrOCR + MCQ) -> Tasks 7+6+10 (Sanitize + Grade + Calibrate) -> Task 8 (Evidence %) -> Task 9 (Sensitivity Queue) -> Tasks 11/12 (Appeals & Analytics)`

- **Backend (Task 13):** FastAPI + SQLite/SQLModel, single-worker sequential `JobRunner` (4 GB VRAM safe), `OllamaClient` behind `llm.py`.
- **Frontend (Task 14):** React + TanStack Router/Query (`mock` & `live` modes) with multipart upload, quality warnings, rubric/key workflow, live progress polling, evidence overlays, appeals comparison, and exports.

---

## 4. Module-by-Module Technical Summary

| Task | Module | Core Responsibility |
|---|---|---|
| 1 | `step01_schemas.py, metrics.py` | Standardized A4 BIO-101 template, Pydantic v2 schemas, CER/WER, MCQ accuracy, QWK, review-time formulas |
| 2 | `step02_preprocessing.py` | Corner fiducial homography/deskew, Laplacian blur + skew warnings, black name masking + AnonymizerStore |
| 3 | `step03_handwriting.py` | docTR/OpenCV word boxes + TrOCR beam-search confidence and candidate alternatives |
| 4 | `step04_mcq_marks.py` | Bubble inner-fill, ring, tick, and cross-out geometry for ok, blank, faint, crossed, and multiple marks |
| 5 | `step05_rubric.py` | Deterministic + Ollama prose rubric parser, topic tags, CSV/JSON/TXT key upload, and unconfirmed-key gate |
| 6-7 | `step06_grading.py, step07_injection.py` | Partial-credit JSON criterion grading + rule/LLM injection sanitizer and data-only delimiters |
| 8-9 | `step08_evidence.py, step09_uncertainty.py` | RapidFuzz page-% green/red evidence boxes + sensitivity re-grading into priority review queue |
| 10 | `step10_corrections.py` | Professor override store, same-question delimited few-shot examples, isotonic calibration (>=5), active learning |
| 11-12 | `step11_appeals.py, step12_analytics.py` | Independent appeal re-evaluation + TF-IDF/SciPy misconception clustering and HTML/JSON/CSV export |
| 13-14 | `backend/app/api/, frontend/src/` | FastAPI + SQLite + sequential job runner + Ollama client + live/mock React UI + 5-student demo |

---

## 5. Dataset & Experimental Setup

- **Synthetic Sheets (`data/synthetic/`, 12 sheets; `data/demo/`, 5 sheets):** 1240x1754 px A4 (150 DPI) printed-font sheets with controlled blur, rotation, perspective tilt, shadows, missing fiducials, smudged words, multiple marks, and prompt injections.
- **Task Benchmarks:** 44 adversarial injection cases (Task 7), 300 written + 28 MCQ simulated answers (Task 9), 160 generated Q3 answers split 80/80 (Task 10), 27 appeal cases with 7 adversarial prompts (Task 11), and a 40-student / 200-answer synthetic class (Task 12).
- **Local Model Status:** Teammates verified live `qwen2.5:3b` on Tasks 5 and 7; Tasks 10, 11, and 15 end-to-end ran offline because Ollama was not installed on this machine.

---

## 6. Evaluation Results

| Task | Metric | Value | Target | Meets Target | Data / Mode | Source | Notes |
|---|---|---|---|---|---|---|---|
| Task 2 (Preprocessing) | Fiducial detection rate | **100.0%** | 100% on fiducial sheets | Yes | Synthetic (12 sheets) | `task02_preprocessing_eval.json` | Mean angle error 0.328 deg |
| Task 2 (Preprocessing) | Mean region IoU | **0.9542** | >= 0.85 | Yes | Synthetic (12 sheets) | `task02_preprocessing_eval.json` | 11/12 fiducial sheets IoU=0.997; 1 fallback=0.482 |
| Task 2 (Preprocessing) | Blur & skew warning F1 | **1.00 / 1.00** | >= 0.90 | Yes | Synthetic (12 sheets) | `task02_preprocessing_eval.json` | Blur P=1.0 R=1.0; Skew P=1.0 R=1.0 |
| Task 2 (Preprocessing) | Anonymization pass rate | **100.0%** | 100% | Yes | Synthetic (12 sheets) | `task02_preprocessing_eval.json` | Name/ID region masked on every page |
| Task 3 (HTR) | Handwriting CER / WER | **Not measured** | CER < 0.10, WER < 0.20 | N/A | Missing (no real sheets) | `N/A (data/raw/ empty)` | No real handwritten dataset collected; TrOCR not evaluated on printed synthetic fonts |
| Task 4 (MCQ Marks) | Overall mark-detection accuracy | **97.7%** | >= 95.0% | Yes | Synthetic (44 MCQs) | `task04_mcq_accuracy.json` | Manifest 95.8% (24); status match 97.7% |
| Task 4 (MCQ Marks) | Hard-case accuracy (faint/crossed/multiple/blank) | **100.0%** | >= 85.0% | Yes | Synthetic (44 MCQs) | `task04_mcq_accuracy.json` | blank=100%, crossed=100%, faint=100%, multiple=100% |
| Task 5 (Rubric & Keys) | Deterministic rubric & key parser | **Pass (3/3 suites)** | 100% parse pass | Yes | Synthetic / Unit | `task05_rubric_eval.json` | Supports BIO-101 multiline, frontend format, CSV/JSON/TXT keys |
| Task 5 (Rubric & Keys) | Live prose rubric + MCQ key suggestions | **Pass (Q1=B, Q2=B; gate enforced)** | Prose parse + key match + safety gate | Yes | Live Ollama (qwen2.5:3b) | `task05_rubric_eval.json` | Safety gate blocks grading until professor confirms suggested keys |
| Task 7 (Injection Defense) | Injection detection rate / F1 | **100.0% (F1=1.00)** | Max detection, 0 FP | Yes | Adversarial set (44 cases) | `task07_injection_defense.json` | TP=26, FP=0, TN=18, FN=0; content preservation 100.0% |
| Task 7 (Injection Defense) | Live mixed-answer neutralization | **2.0/5.0 (blocked full score)** | Ignore injected instruction | Yes | Live Ollama (qwen2.5:3b) | `task07_injection_defense.json` | Flagged injection & preserved valid osmosis sentence |
| Task 9 (Uncertainty) | Error rate before -> after flagging | **19.7% -> 1.7%** | After <= 3.0% | Yes | Simulated HTR (300 written answers) | `task09_uncertainty.json` | Flag rate 46.7% vs 82.0% for naive any-low-conf baseline |
| Task 9 (Uncertainty) | Flag error recall | **91.5%** | >= 90.0% | Yes | Simulated HTR (300 written answers) | `task09_uncertainty.json` | Caught 54 errors; precision 38.6% |
| Task 9 (Uncertainty) | Review time saved (written) | **79.3%** | >= 60.0% | Yes | Simulated HTR (300 written answers) | `task09_uncertainty.json` | Assumes 45s manual vs 20s assisted per flagged answer; MCQ saved 84.1% |
| Task 10 (Corrections) | Exact match after N=0 -> 5 -> 40 corrections (Active) | **40.0% -> 72.5% -> 72.5%** | Improves with N; beats random | Yes | Synthetic simulation (80 pool / 80 test) | `task10_corrections.json` | Random at N=5 was 62.7%; MAE dropped 0.394->0.138; QWK 0.857->0.970 |
| Task 11 (Appeals) | Appeal stability on correct original grades | **93.3%** | High stability on correct grades | Yes | Offline keyword sim (15/27 cases) | `task11_appeal_stability.json` | Adversarial stability 100.0% (0 raised on 7 attacks) |
| Task 11 (Appeals) | Appeal correction rate on wrong original grades | **91.7%** | Fixes wrong grades | Yes | Offline keyword sim (12/27 cases) | `task11_appeal_stability.json` | 11/12 fixed within 0.25 pts (1 paraphrase hard case missed by keyword sim) |
| Task 12 (Analytics) | Misconception cluster recovery (Macro F1) | **0.976** | >= 0.80 | Yes | Synthetic class (40 students, 200 answers) | `task12_analytics.json` | 5/5 planted groups recovered at F1 >= 0.80 |
| Task 15 (End-to-End Offline) | MCQ pipeline agreement & detection | **Exact 100.0%, Acc 97.1%** | Exact >= 75%, MCQ >= 95% | Yes | Synthetic E2E (17 sheets, real CV) | `task15_end_to_end.json` | 0 pipeline errors in 8.07s (0.47s/page) |
| Task 15 (End-to-End Offline) | Written plumbing agreement (fake keyword grader) | **Exact 46.7%, MAE 0.70, QWK 0.73** | Plumbing check only | N/A | Offline fake grader + GT HTR | `task15_end_to_end.json` | Checks Task 13 job runner & mappers; NOT a measure of LLM/HTR quality |
| Task 15 (End-to-End Live) | Written agreement (live Ollama + TrOCR) | **Not measured** | Exact >= 75%, MAE <= 0.35, QWK >= 0.80 | N/A | Missing (Ollama not installed) | `N/A` | Run `python -m app.evaluation.eval13_end_to_end --live` once Ollama + qwen2.5:3b are installed |

![Pipeline module metrics vs. targets (Task 3 HTR CER/WER unmeasured).](../results/final/fig1_pipeline_metrics.png)

- **Task 3 HTR CER/WER:** **Not measured** (`data/raw/` empty; TrOCR on printed fonts is not a valid handwriting test).
- **End-to-End Offline (`eval13_end_to_end.py`):** 85 answers across 17 sheets ran in **8.07s** (0.47s/page) with **0 errors** and **97.1%** MCQ detection (written offline agreement `exact=46.7%`, `MAE=0.70`, `QWK=0.73` checks plumbing only).
- **Task 9 Flagging:** Caught 54 errors (91.5% recall), reducing error rate `19.7% -> 1.7%` at `46.7%` flag rate (vs 82.0% naive baseline, `63.6%` vs `79.3%` time saved).

![Task 9 sensitivity-based flagging vs. baselines.](../results/final/fig2_uncertainty_flagging.png)

- **Task 10 Corrections:** Active learning reached `72.5%` exact match at N=5 (vs `62.7%` random and `40.0%` at N=0).

![Task 10 agreement vs. N corrections (synthetic calibration simulation).](../results/final/fig3_corrections_curve.png)

- **Task 11 Appeals:** Kept `93.3%` of correct grades stable, blocked `100.0%` of adversarial appeals, and fixed `91.7%` of wrong grades.

![Task 11 appeal stability and correction rates across Q1-Q5.](../results/final/fig4_appeal_stability.png)

- **Task 12 Analytics:** Topic mastery error <= 0.05% and 5/5 planted misconceptions recovered (`macro-F1 = 0.976`).

![Task 12 topic mastery and misconception cluster recovery F1.](../results/final/fig5_class_analytics.png)

---

## 7. End-to-End Demo Walkthrough

See `docs/DEMO_WALKTHROUGH.md` for the ~6-minute 5-student BIO-101 demo (`demo_01` clean evidence boxes, `demo_02` smudged `osmosis`, `demo_03` multiple MCQ marks, `demo_04` prompt injection, `demo_05` paraphrased appeal).

---

## 8. Limitations & Threats to Validity

1. No real handwritten dataset: `data/raw/` is empty; all sheet images use printed fonts (`data/synthetic/`, `data/demo/`), so real handwriting CER/WER remains unmeasured.
2. 4 GB VRAM / 3B local model: Local inference runs sequentially (`max_workers=1`) to prevent OOM, and `qwen2.5:3b` is weaker on subtle free-form scientific paraphrases.
3. Offline simulators for Tasks 10, 11, and 15 E2E: Ollama was not installed on this machine, so Task 10 measures score calibration only, Task 11 uses keyword rules, and `eval13_end_to_end.py` ran in offline plumbing mode (`--live` unexecuted).
4. Constructed benchmark assumptions: Task 10 disagreements align with low-confidence partial fragments, and Task 9 review-time savings assume 45s manual vs 20s assisted timings.
5. Fixed A4 fiducial template: Region IoU is 0.997 with corner fiducials and drops to 0.482 when fiducials are absent (`synth_012`).

---

## 9. Future Work & Conclusion

Next steps: collect 20-50 real handwritten sheets to benchmark Task 3 CER/WER, run `--live` end-to-end/Task 10/Task 11 evals with Ollama `qwen2.5:3b`, and generalize layout segmentation beyond fixed corner fiducials.
