# GradeAssist Consolidated Evaluation Results

> **Transparency note:** All sheet evaluations use synthetic printed BIO 101 sheets (`data/synthetic/` and `data/demo/`). Tasks 5 and 7 also include live `qwen2.5:3b` runs by teammates; Tasks 10, 11, and 15 end-to-end curves use offline deterministic simulations unless `--live` is run with Ollama installed. Task 3 HTR CER/WER is not measured because `data/raw/` contains no real handwritten exam sheets.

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
