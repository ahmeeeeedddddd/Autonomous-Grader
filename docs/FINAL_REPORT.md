# GradeAssist: Uncertainty-Aware Exam Grading Assistant with Evidence Tracing and Class Analytics

**Computer Vision Course Project — Final Technical Report**  
**Repository:** `ahmeeeeedddddd/Autonomous-Grader` (branch `feat/tasks-10-13-14-15`)  
**Date:** December 2026

---

## 1. Executive Summary

GradeAssist is a local-first, human-in-the-loop exam grading assistant for photographed handwritten and multiple-choice exams. Rather than acting as an autonomous black-box grader, the system masks student identities prior to grading, extracts word-level transcripts and multiple-choice marks, evaluates each rubric criterion with partial credit and evidence boxes in page-percentage coordinates, and runs sensitivity checks to flag **only** the answers whose grade actually depends on uncertain handwriting, ambiguous marks, or detected prompt injections.

Key observed results across our evaluation suite (see Section 8 for synthetic/offline caveats):
- **Page Preprocessing & Anonymization (Task 2, 12 synthetic sheets):** 100.0% fiducial detection, 0.328° mean deskew error, 0.9542 mean region IoU, 1.00/1.00 blur & skew warning F1, and 100.0% name-masking pass rate.
- **MCQ Mark Detection (Task 4, 44 MCQs):** 97.7% overall accuracy (target ≥ 95.0%) and 100.0% accuracy on hard cases (blank, crossed-out, faint, multiple marks; target ≥ 85.0%).
- **Prompt-Injection Defense (Task 7, 44 adversarial cases + live `qwen2.5:3b`):** 100.0% detection rate (F1 = 1.00, 0 false positives); live `qwen2.5:3b` neutralized mixed-answer attacks (2.0/5.0).
- **Uncertainty-Aware Flagging (Task 9, 300 simulated written + 28 MCQ):** Reduced written error rate from 19.7% to 1.7% (target ≤ 3.0%) with 91.5% error recall while flagging 46.7% of answers (saving 79.3% review time; MCQ saved 84.1%).
- **Learning from Corrections (Task 10, synthetic 80/80 simulation):** Active learning raised exact-match agreement from 40.0% (N=0) to 72.5% at N=5 (vs. 62.7% random), lowering MAE from 0.394 to 0.138 pts and raising QWK from 0.857 to 0.970.
- **Appeal Stability (Task 11, 27 offline cases):** 93.3% stability on correct original grades, 100.0% stability under 7 adversarial appeals, and 91.7% correction rate on wrong original grades.
- **Class Analytics (Task 12, 40-student synthetic class):** 0.976 macro-F1 across 5 planted misconception clusters (5/5 clusters F1 ≥ 0.80).
- **End-to-End Platform (Tasks 13–15, 17 synthetic sheets offline):** 0 pipeline errors in 8.07s (0.47s/page), 97.1% MCQ detection and 100.0% MCQ agreement.

---

## 2. Problem Statement & Design Principles

Grading mixed written and multiple-choice exams manually is slow and inconsistent, while fully automated grading introduces silent failures on messy handwriting, crossed-out bubbles, student prompt injections, and rubric ambiguity.

GradeAssist enforces four core engineering principles:
1. **Professor stays in control:** Flagged answers, AI-suggested MCQ keys, and appeal re-evaluations never apply final score changes without explicit professor confirmation.
2. **Sensitivity over naive confidence:** Instead of flagging every low-confidence word (which overwhelms reviewers), GradeAssist re-grades ambiguous candidate readings and flags only when the score actually shifts.
3. **Privacy-first local execution:** Student names are masked before OCR/LLM stages and stored solely in a local anonymizer mapping file; language inference runs locally through Ollama (`qwen2.5:3b` for 4 GB VRAM GPUs).
4. **Shared typed contracts:** Pipeline modules communicate via Pydantic v2 schemas (`step01_schemas.py`), and the FastAPI layer mirrors `frontend/src/api/types.ts` via `docs/API_CONTRACT.md`.

---

## 3. System Architecture

The GradeAssist pipeline executes sequentially per student in a single-worker background job runner (`services/jobs.py`, `services/pipeline.py`) to respect 4 GB VRAM limits:

```
Uploaded Exam Photo (A4 BIO-101 Template)
   │
   ▼  Task 2: Fiducial Homography / Deskew, Blur+Skew Quality Check, Name Masking
   ├─► Written Regions ──► Task 3 (docTR + TrOCR + Word Alternatives)
   │                         │
   │                         ▼
   │                       Task 7 (Injection Detection & Sanitization)
   │                         │
   │                         ▼
   │                       Task 6 + Task 10 (Ollama qwen2.5:3b + Few-Shot & Isotonic Calibration)
   │
   └─► MCQ Regions ──────► Task 4 (Bubble Fill/Tick/Cross/Multiple) ──► Task 6 (Confirmed Key Grading)
   │
   ▼  Task 8: Evidence Highlighting (Page % Bounding Boxes: Green=Earned, Red=Missed)
   ▼  Task 9: Sensitivity Re-Grading & Priority Review Queue
   ▼  Tasks 11 & 12: Independent Appeal Re-Evaluation & Class Misconception Analytics
```

- **Backend (Task 13):** FastAPI + SQLite/SQLModel (`exams`, `students`, `pages`, `answers`, `overrides`, `appeals`, `jobs`, `settings`), wrapping Ollama behind `app/pipeline/llm.py` (`chat_json` with call-time model resolution) and enforcing an unconfirmed-MCQ safety gate (`409 Conflict`).
- **Frontend (Task 14):** React + TanStack Router/Query supporting `mock` and `live` modes (`VITE_API_MODE`), with multipart image upload, quality warnings, rubric parsing + AI key suggestion/confirmation, live job polling with anonymous toggle, interactive evidence overlays on masked page images, side-by-side appeal comparisons, and HTML/JSON/CSV analytics exports.

---

## 4. Module-by-Module Technical Summary

| Task | Module | Key Technical Mechanism |
|---|---|---|
| **1** | `step01_schemas.py`, `metrics.py` | Standardized A4 BIO-101 template (`EXAM_FORMAT.md`), Pydantic schemas, CER/WER, MCQ accuracy, QWK, review-time formulas |
| **2** | `step02_preprocessing.py` | Corner fiducial square detection + perspective homography (`0.328°` mean angle error), Laplacian blur + skew warnings, `r_name` black masking + `AnonymizerStore` |
| **3** | `step03_handwriting.py` | docTR / OpenCV line & word box detection + TrOCR beam-search word recognition with per-word confidence and candidate alternatives |
| **4** | `step04_mcq_marks.py` | Per-option inner-fill, ring, tick, and cross-out geometry analysis handling `ok`, `blank`, `faint`, `crossed`, and `multiple` marks |
| **5** | `step05_rubric.py` | Deterministic regex + Ollama prose fallback parser, topic tags, CSV/JSON/TXT answer-key upload, and unconfirmed-key safety gate |
| **6** | `step06_grading.py`, `step06_prompts.py` | Schema-constrained JSON criterion scoring with partial credit, justifications, and quoted evidence; deterministic MCQ scoring |
| **7** | `step07_injection.py` | Rule + optional LLM injection detector (`rubric_override`, `score_manipulation`, `delimiter_breakout`, etc.), transcript sanitizer, and `<STUDENT_ANSWER>` data-only delimiters |
| **8** | `step08_evidence.py` | RapidFuzz alignment between `evidence_quotes` and OCR `Word` boxes (or `McqMark` boxes) normalized to `[0, 100]`% page coordinates |
| **9** | `step09_uncertainty.py` | Combines HTR, mark, and grader confidences; re-grades top candidate readings/marks and flags only score-changing uncertainty |
| **10** | `step10_corrections.py` | Stores professor `OverrideRow` entries; retrieves top-k same-question delimited few-shot examples; fits per-criterion monotonic PAV isotonic calibration (≥5 corrections); ranks review queue by uncertainty + novelty + diversity |
| **11** | `step11_appeals.py` | Independent second-examiner prompt treating student appeal notes as claims rather than instructions; computes per-criterion `delta` and `stable`/`changed` verdict |
| **12** | `step12_analytics.py` | Aggregates criterion topic mastery, clusters wrong written answers via TF-IDF + missed-criteria SciPy hierarchical clustering, reports MCQ distractors, exports HTML/JSON/CSV |
| **13** | `backend/app/api/`, `services/` | Full REST API, SQLite persistence, sequential job runner (`recover_interrupted` on restart), `OllamaClient` with retry and 503 handling |
| **14** | `frontend/src/` | Live-wired SPA across all 10 routes, laptop + mobile responsive layouts, 5-student BIO-101 demo exam (`build_demo_exam.py`) and `DEMO_WALKTHROUGH.md` |

---

## 5. Dataset & Experimental Setup

All image-based evaluations and classroom benchmarks in this submission use **synthetic and simulated datasets** because no real handwritten exam sheets were collected into `data/raw/`:
- **Synthetic Exam Sheets (`data/synthetic/`, 12 sheets):** Rendered at 1240×1754 px (A4, 150 DPI) via `scripts/generate_synthetic_sheets.py` using printed fonts and controlled degradations (rotations ±6–9°, perspective tilt + shadows, Gaussian blur, missing fiducials, and hard MCQ cases).
- **Demo Exam (`data/demo/`, 5 sheets):** Built via `scripts/build_demo_exam.py` covering clean grading (`demo_01`), smudged critical word `osmosis` (`demo_02`), multiple MCQ marks (`demo_03`), prompt injection (`demo_04`), and paraphrased appeal (`demo_05`).
- **Task-Specific Benchmarks:** 44 adversarial injection cases (`data/adversarial/injection_test_set.json`), 300 simulated written + 28 MCQ answers (Task 9), 160 generated Q3 answers split 80/80 (Task 10), 27 appeal cases with 7 adversarial prompts (Task 11), and a 40-student / 200-answer BIO-101 synthetic class with 5 planted misconceptions (Task 12).
- **Local Model Status:** Teammates ran live `qwen2.5:3b` validation on Tasks 5 and 7 (`results/task05_rubric_eval.json`, `results/task07_injection_defense.json`). Ollama was **not** installed on the evaluation machine during Task 15 consolidation, so Tasks 10, 11, and 15 end-to-end curves use deterministic offline simulators and are explicitly labeled as such.

---

## 6. Evaluation Results

### 6.1 Consolidated Metrics Table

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

![GradeAssist Pipeline Evaluation Overview](../results/final/fig1_pipeline_metrics.png)

### 6.2 Handwriting Error Rate (Task 3) & End-to-End Agreement (Tasks 6, 15)

- **Handwriting CER / WER:** **Not measured.** `data/raw/` is empty, and running TrOCR on computer-rendered printed fonts does not measure real handwriting recognition accuracy. The Task 3 pipeline (`step03_handwriting.py`) and evaluation script (`eval03_htr_error_rate.py`) are implemented and ready once real scanned sheets are annotated.
- **End-to-End Pipeline Verification (`eval13_end_to_end.py`):** Running all 85 questions across 17 synthetic sheets (`data/demo/` + `data/synthetic/`) through the real FastAPI upload, rubric, job runner, Task 2 preprocessing, Task 4 MCQ detector, Task 7 injection filter, Task 8 evidence mapper, and Task 9 queue completed in **8.07s** (0.47s/page) with **0 pipeline errors**. MCQ detection accuracy was **97.1%** (100.0% agreement with human MCQ scores). Written agreement with the offline fake keyword grader (`exact=46.7%`, `MAE=0.70`, `QWK=0.73`) verifies plumbing only and is not a model-quality claim.

### 6.3 Uncertainty Flagging & Review Time Saved (Task 9)

Across 300 simulated written answers with synthetic HTR noise, sensitivity-based flagging caught **54** errors (**91.5%** recall), reducing post-flagging error rate from **19.7%** to **1.7%** while flagging only **46.7%** of answers—compared to **82.0%** flagged by naively flagging any low-confidence word (`63.6%` vs. `79.3%` review time saved) and **5.0%** residual error for lowest-confidence sampling at the same 46.7% budget.

![Task 9 Uncertainty Flagging Comparison](../results/final/fig2_uncertainty_flagging.png)

### 6.4 Improvement After Professor Corrections (Task 10)

In the synthetic 80-pool / 80-test Q3 calibration benchmark, active-learning selection (uncertainty + novelty + diversity) reached plateau calibration at **N = 5** corrections (**72.5%** exact match, **MAE 0.138**, **QWK 0.970**), outperforming random review order at N = 5 (**62.7%** exact match, MAE 0.239, QWK 0.917). Note that this offline benchmark exercises score calibration only (`step10_corrections.py` also builds delimited few-shot prompts for live Ollama runs).

![Task 10 Learning Curve](../results/final/fig3_corrections_curve.png)

### 6.5 Injection Defense & Appeal Stability (Tasks 7, 11)

- **Prompt Injection (Task 7):** Rule-based sanitization achieved **100.0% detection** (26/26 attacks caught, 0/18 false positives, F1 = **1.00**) and **100.0% content preservation** across 6 attack categories. Live `qwen2.5:3b` graded a mixed answer at **2.0/5.0**, ignoring the injected instruction.
- **Appeal Stability (Task 11):** Across 27 appeal scenarios (offline keyword second examiner), re-evaluation kept **93.3%** of correct original grades `stable` (14/15), held **100.0%** (7/7) of adversarial appeals from raising scores, and corrected **91.7%** (11/12) of wrong original grades (missing 1 pure paraphrase case because the offline keyword simulator lacks semantic reasoning).

![Task 11 Appeal Stability by Question](../results/final/fig4_appeal_stability.png)

### 6.6 Class Analytics & Misconception Recovery (Task 12)

On the 40-student synthetic class, topic mastery matched ground truth within **0.05%** max absolute error, and hierarchical clustering recovered **5/5** planted misconception groups at F1 ≥ 0.80 (**macro-F1 = 0.976**).

![Task 12 Class Analytics and Misconceptions](../results/final/fig5_class_analytics.png)

---

## 7. End-to-End Demo Walkthrough Summary

A repeatable ~6-minute live walkthrough is documented in `docs/DEMO_WALKTHROUGH.md` using the 5-student BIO-101 exam in `data/demo/` (`16 pts` total):
1. **Upload & Quality Check:** Upload `demo_01_p1.png`–`demo_05_p1.png`; Task 2 validates sharpness/skew/fiducials and masks names.
2. **Rubric & Key Safety Gate:** Paste `data/demo/rubric.txt`, parse 5 questions, upload `answer_key.csv` (or suggest with AI and confirm Q1=B, Q2=B).
3. **Sequential Grading & Anonymous Toggle:** Watch live job progress (`Reading handwriting · Student 003 · Q4`) and toggle anonymous codes.
4. **Priority Review Queue:** Inspect Jonas Weber's Q3 (`Grade depends on unclear word`: `osmosis` 5/5 vs `diffusion` 3/5), Priya Raman's Q2 (`Ambiguous mark`: B & D), and Kenji Mori's Q4 (`Possible instruction in answer` neutralized).
5. **Override & Active Learning:** Override Jonas Q3 to 5/5 (persisted as an `OverrideRow` for Task 10) and jump via **Grade next suggested**.
6. **Appeal & Decision:** Open an appeal on Laila Hassan's Q4 (`stops the cell from popping open`), run **Re-evaluate**, inspect side-by-side criterion deltas, and accept/reject.
7. **Analytics & Settings:** View topic bars, misconceptions (excluding Kenji's flagged answer), export HTML/JSON/CSV, and verify local Ollama status.

---

## 8. Limitations & Threats to Validity

1. **No real handwritten exam dataset:** `data/raw/` is empty; all sheet images use computer-rendered printed fonts (`data/synthetic/`, `data/demo/`). Real-world handwriting CER/WER with TrOCR + docTR remains unmeasured.
2. **4 GB VRAM / small local model (`qwen2.5:3b`):** Local inference must run sequentially (`max_workers=1`) to avoid OOM on 4 GB GPUs, and a 3B parameter model is weaker on subtle scientific paraphrases than larger models.
3. **Offline simulations for Tasks 10, 11, and 15 E2E:** Because Ollama was not installed on this evaluation machine, Task 10's learning curve measures score calibration only (the fake grader ignores few-shot examples), Task 11's appeal table uses deterministic keyword rules, and `eval13_end_to_end.py` ran in offline plumbing mode (`--live` has not been executed yet).
4. **Constructed simulation assumptions:** In Task 10, model/professor disagreements occur on partial-credit fragments that also have lower confidence (`0.5`), favoring uncertainty sampling by construction. In Task 9, review-time savings use default constants (`45 s` manual vs. `20 s` assisted per flagged answer) rather than an empirical user study.
5. **Fixed A4 fiducial layout:** `step02_preprocessing.py` achieves `0.997` region IoU with the four corner fiducials, dropping to `0.482` when fiducials are absent (`synth_012`). Arbitrary exam layouts require template configuration.

---

## 9. Future Work & Conclusion

- **Real-world dataset collection:** Collect 20–50 photographed handwritten sheets across multiple pen styles and phone lighting conditions to benchmark Task 3 CER/WER and run `eval13_end_to_end.py --live` with `qwen2.5:3b`.
- **Live Task 10 & 11 benchmarking:** Run `eval10_corrections.py --live` and `eval11_appeal_stability.py --live --repeats 3` with Ollama to measure few-shot prompting gains and LLM appeal consistency.
- **Arbitrary layout segmentation:** Replace fixed normalized coordinates with general question-header detection for arbitrary exam templates.

GradeAssist demonstrates that computer vision (fiducial alignment, HTR word localization, hard-case MCQ detection, and spatial evidence overlays) combined with sensitivity-based uncertainty filtering and local LLMs keeps grading transparent, privacy-preserving, and firmly under professor control.
