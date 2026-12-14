"""Task 15: generate FINAL_REPORT.md, GradeAssist_Final_Report.docx, and GradeAssist_Presentation.pptx from summary.json."""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches as PptxInches, Pt as PptxPt

REPO_ROOT = Path(__file__).resolve().parents[2]
NAVY, BLUE, TEAL, AMBER, SLATE, LIGHT_BG, WHITE = (
    (30, 41, 59), (37, 99, 235), (13, 148, 136), (217, 119, 6), (71, 85, 105), (241, 245, 249), (255, 255, 255),
)

MODULES = [
    ["1", "step01_schemas.py, metrics.py", "Standardized A4 BIO-101 template, Pydantic v2 schemas, CER/WER, MCQ accuracy, QWK, review-time formulas"],
    ["2", "step02_preprocessing.py", "Corner fiducial homography/deskew, Laplacian blur + skew warnings, black name masking + AnonymizerStore"],
    ["3", "step03_handwriting.py", "docTR/OpenCV word boxes + TrOCR beam-search confidence and candidate alternatives"],
    ["4", "step04_mcq_marks.py", "Bubble inner-fill, ring, tick, and cross-out geometry for ok, blank, faint, crossed, and multiple marks"],
    ["5", "step05_rubric.py", "Deterministic + Ollama prose rubric parser, topic tags, CSV/JSON/TXT key upload, and unconfirmed-key gate"],
    ["6-7", "step06_grading.py, step07_injection.py", "Partial-credit JSON criterion grading + rule/LLM injection sanitizer and data-only delimiters"],
    ["8-9", "step08_evidence.py, step09_uncertainty.py", "RapidFuzz page-% green/red evidence boxes + sensitivity re-grading into priority review queue"],
    ["10", "step10_corrections.py", "Professor override store, same-question delimited few-shot examples, isotonic calibration (>=5), active learning"],
    ["11-12", "step11_appeals.py, step12_analytics.py", "Independent appeal re-evaluation + TF-IDF/SciPy misconception clustering and HTML/JSON/CSV export"],
    ["13-14", "backend/app/api/, frontend/src/", "FastAPI + SQLite + sequential job runner + Ollama client + live/mock React UI + 5-student demo"],
]

LIMITATIONS = [
    "No real handwritten dataset: `data/raw/` is empty; all sheet images use printed fonts (`data/synthetic/`, `data/demo/`), so real handwriting CER/WER remains unmeasured.",
    "4 GB VRAM / 3B local model: Local inference runs sequentially (`max_workers=1`) to prevent OOM, and `qwen2.5:3b` is weaker on subtle free-form scientific paraphrases.",
    "Offline simulators for Tasks 10, 11, and 15 E2E: Ollama was not installed on this machine, so Task 10 measures score calibration only, Task 11 uses keyword rules, and `eval13_end_to_end.py` ran in offline plumbing mode (`--live` unexecuted).",
    "Constructed benchmark assumptions: Task 10 disagreements align with low-confidence partial fragments, and Task 9 review-time savings assume 45s manual vs 20s assisted timings.",
    "Fixed A4 fiducial template: Region IoU is 0.997 with corner fiducials and drops to 0.482 when fiducials are absent (`synth_012`).",
]


def _metrics_ctx(bundle: dict[str, Any]) -> dict[str, Any]:
    raw = bundle["raw"]
    act10, rnd10 = raw["task10"]["curve"]["calibration_active_learning_order"], raw["task10"]["curve"]["calibration_random_order_mean"]
    return {
        "t02": raw["task02"], "t04": raw["task04"], "t07": raw["task07"],
        "w9": raw["task09"]["written"]["task9_sensitivity_flagging"],
        "b9": raw["task09"]["written"]["baseline_flag_any_low_confidence_word"],
        "m9": raw["task09"]["mcq"]["task9_sensitivity_flagging"],
        "a0": act10[0], "a5": next(p for p in act10 if p["n"] == 5), "a40": act10[-1],
        "r5": next(p for p in rnd10 if p["n"] == 5),
        "t11": raw["task11"], "t12": raw["task12"],
        "t15": raw["task15_offline"], "t15_t": raw["task15_offline_timing"],
    }


def _highlights(c: dict[str, Any]) -> list[str]:
    t02, t04, t07, w9, m9, a0, a5, a40, r5, t11, t12, t15, t15_t = (
        c["t02"], c["t04"], c["t07"], c["w9"], c["m9"], c["a0"], c["a5"], c["a40"], c["r5"], c["t11"], c["t12"], c["t15"], c["t15_t"]
    )
    return [
        f"Preprocessing & Anonymization (Task 2, 12 synthetic sheets): {t02['fiducial_detection_rate']*100:.1f}% fiducials, {t02['mean_angle_error_deg']:.3f} deg deskew error, {t02['mean_region_iou']:.4f} region IoU, 100% name masking.",
        f"MCQ Mark Detection (Task 4, 44 MCQs): {t04['combined_metrics']['accuracy']*100:.1f}% overall accuracy and {t04['hard_case_accuracy']*100:.1f}% on hard cases (blank, crossed, faint, multiple).",
        f"Prompt-Injection Defense (Task 7, 44 cases + live qwen2.5:3b): {t07['summary']['detection_rate']*100:.1f}% detection (F1={t07['summary']['f1']:.2f}, 0 FP); live model graded mixed attack {t07['live_ollama']['mixed_total']:.1f}/{t07['live_ollama']['mixed_possible']:.1f}.",
        f"Uncertainty Flagging (Task 9, 300 written + 28 MCQ): Error rate dropped {w9['error_rate_before_flagging']*100:.1f}% -> {w9['error_rate_after_flagging']*100:.1f}% ({w9['error_recall']*100:.1f}% recall, {w9['review_time']['time_saved_ratio']*100:.1f}% written / {m9['review_time']['time_saved_ratio']*100:.1f}% MCQ time saved).",
        f"Learning from Corrections (Task 10, synthetic 80/80): Active learning improved exact match {a0['exact_match']*100:.1f}% -> {a5['exact_match']*100:.1f}% at N=5 (vs {r5['exact_match']*100:.1f}% random); MAE {a0['mae']:.3f}->{a40['mae']:.3f}, QWK {a0['qwk']:.3f}->{a40['qwk']:.3f}.",
        f"Appeal Stability (Task 11, 27 offline cases): {t11['stability_rate']*100:.1f}% stable on correct grades, {t11['adversarial_stability_rate']*100:.1f}% on adversarial appeals, {t11['correction_rate']*100:.1f}% fixed on wrong grades.",
        f"Class Analytics (Task 12, 40 students): {t12['misconception_recovery']['macro_f1']:.3f} macro-F1 recovering 5/5 planted misconception clusters.",
        f"End-to-End Platform (Tasks 13-15, 17 synthetic sheets offline): 0 pipeline errors in {t15_t['seconds_total']:.2f}s ({t15_t['seconds_per_page']:.2f}s/page), {t15['mcq_detection']['accuracy']*100:.1f}% MCQ detection.",
    ]


def _build_markdown(bundle: dict[str, Any]) -> str:
    c = _metrics_ctx(bundle)
    w9, b9, t11, t12, t15, t15_t, a0, a5, r5 = c["w9"], c["b9"], c["t11"], c["t12"], c["t15"], c["t15_t"], c["a0"], c["a5"], c["r5"]
    return "\n".join([
        "# GradeAssist: Uncertainty-Aware Exam Grading Assistant with Evidence Tracing and Class Analytics", "",
        "**Computer Vision Course Project — Final Technical Report**",
        "**Repository:** `ahmeeeeedddddd/Autonomous-Grader` (`feat/tasks-10-13-14-15`) | **Date:** December 2026", "", "---", "",
        "## 1. Executive Summary", "",
        "GradeAssist is a local-first, professor-in-the-loop grading assistant for photographed handwritten and multiple-choice exams. It masks student identities before grading, aligns per-criterion scores and justifications to page-percentage evidence boxes, and runs sensitivity re-grading so professors review only grade-affecting uncertainty.", "",
        *[f"- {h}" for h in _highlights(c)], "", "---", "",
        "## 2. Problem Statement & Design Principles", "",
        "1. **Professor stays in control:** Flagged answers, AI-suggested MCQ keys (`409` gate), and appeal verdicts require explicit professor confirmation.",
        "2. **Sensitivity over naive confidence:** Re-grades ambiguous words/marks and flags only when the score moves.",
        "3. **Privacy-first local execution:** Names are black-masked (`AnonymizerStore`) and LLM inference runs locally via Ollama (`qwen2.5:3b`).",
        "4. **Shared typed contracts:** Pipeline steps exchange Pydantic v2 schemas (`step01_schemas.py`), mirrored by FastAPI and `frontend/src/api/types.ts`.", "", "---", "",
        "## 3. System Architecture", "",
        "`Upload Photo -> Task 2 (Deskew/Quality/Mask) -> Tasks 3/4 (TrOCR + MCQ) -> Tasks 7+6+10 (Sanitize + Grade + Calibrate) -> Task 8 (Evidence %) -> Task 9 (Sensitivity Queue) -> Tasks 11/12 (Appeals & Analytics)`", "",
        "- **Backend (Task 13):** FastAPI + SQLite/SQLModel, single-worker sequential `JobRunner` (4 GB VRAM safe), `OllamaClient` behind `llm.py`.",
        "- **Frontend (Task 14):** React + TanStack Router/Query (`mock` & `live` modes) with multipart upload, quality warnings, rubric/key workflow, live progress polling, evidence overlays, appeals comparison, and exports.", "", "---", "",
        "## 4. Module-by-Module Technical Summary", "",
        "| Task | Module | Core Responsibility |", "|---|---|---|",
        *[f"| {t} | `{m}` | {d} |" for t, m, d in MODULES], "", "---", "",
        "## 5. Dataset & Experimental Setup", "",
        "- **Synthetic Sheets (`data/synthetic/`, 12 sheets; `data/demo/`, 5 sheets):** 1240x1754 px A4 (150 DPI) printed-font sheets with controlled blur, rotation, perspective tilt, shadows, missing fiducials, smudged words, multiple marks, and prompt injections.",
        "- **Task Benchmarks:** 44 adversarial injection cases (Task 7), 300 written + 28 MCQ simulated answers (Task 9), 160 generated Q3 answers split 80/80 (Task 10), 27 appeal cases with 7 adversarial prompts (Task 11), and a 40-student / 200-answer synthetic class (Task 12).",
        "- **Local Model Status:** Teammates verified live `qwen2.5:3b` on Tasks 5 and 7; Tasks 10, 11, and 15 end-to-end ran offline because Ollama was not installed on this machine.", "", "---", "",
        "## 6. Evaluation Results", "",
        "| Task | Metric | Value | Target | Meets Target | Data / Mode | Source | Notes |",
        "|---|---|---|---|---|---|---|---|",
        *[f"| {r['task']} | {r['metric']} | **{r['value']}** | {r['target']} | {r['meets_target']} | {r['data_type']} | `{r['source_file']}` | {r['notes']} |" for r in bundle["rows"]],
        "", "![Pipeline module metrics vs. targets (Task 3 HTR CER/WER unmeasured).](../results/final/fig1_pipeline_metrics.png)", "",
        f"- **Task 3 HTR CER/WER:** **Not measured** (`data/raw/` empty; TrOCR on printed fonts is not a valid handwriting test).",
        f"- **End-to-End Offline (`eval13_end_to_end.py`):** {t15['answers']} answers across 17 sheets ran in **{t15_t['seconds_total']:.2f}s** ({t15_t['seconds_per_page']:.2f}s/page) with **0 errors** and **{t15['mcq_detection']['accuracy']*100:.1f}%** MCQ detection (written offline agreement `exact={t15['agreement']['written']['exact_match']*100:.1f}%`, `MAE={t15['agreement']['written']['mae']:.2f}`, `QWK={t15['agreement']['written']['qwk']:.2f}` checks plumbing only).",
        f"- **Task 9 Flagging:** Caught {w9['errors_caught']} errors ({w9['error_recall']*100:.1f}% recall), reducing error rate `{w9['error_rate_before_flagging']*100:.1f}% -> {w9['error_rate_after_flagging']*100:.1f}%` at `{w9['flag_rate']*100:.1f}%` flag rate (vs 82.0% naive baseline, `{b9['review_time']['time_saved_ratio']*100:.1f}%` vs `{w9['review_time']['time_saved_ratio']*100:.1f}%` time saved).", "",
        "![Task 9 sensitivity-based flagging vs. baselines.](../results/final/fig2_uncertainty_flagging.png)", "",
        f"- **Task 10 Corrections:** Active learning reached `{a5['exact_match']*100:.1f}%` exact match at N=5 (vs `{r5['exact_match']*100:.1f}%` random and `{a0['exact_match']*100:.1f}%` at N=0).", "",
        "![Task 10 agreement vs. N corrections (synthetic calibration simulation).](../results/final/fig3_corrections_curve.png)", "",
        f"- **Task 11 Appeals:** Kept `{t11['stability_rate']*100:.1f}%` of correct grades stable, blocked `100.0%` of adversarial appeals, and fixed `{t11['correction_rate']*100:.1f}%` of wrong grades.", "",
        "![Task 11 appeal stability and correction rates across Q1-Q5.](../results/final/fig4_appeal_stability.png)", "",
        f"- **Task 12 Analytics:** Topic mastery error <= 0.05% and 5/5 planted misconceptions recovered (`macro-F1 = {t12['misconception_recovery']['macro_f1']:.3f}`).", "",
        "![Task 12 topic mastery and misconception cluster recovery F1.](../results/final/fig5_class_analytics.png)", "", "---", "",
        "## 7. End-to-End Demo Walkthrough", "",
        "See `docs/DEMO_WALKTHROUGH.md` for the ~6-minute 5-student BIO-101 demo (`demo_01` clean evidence boxes, `demo_02` smudged `osmosis`, `demo_03` multiple MCQ marks, `demo_04` prompt injection, `demo_05` paraphrased appeal).", "", "---", "",
        "## 8. Limitations & Threats to Validity", "",
        *[f"{i}. {item}" for i, item in enumerate(LIMITATIONS, start=1)], "", "---", "",
        "## 9. Future Work & Conclusion", "",
        "Next steps: collect 20-50 real handwritten sheets to benchmark Task 3 CER/WER, run `--live` end-to-end/Task 10/Task 11 evals with Ollama `qwen2.5:3b`, and generalize layout segmentation beyond fixed corner fiducials.", "",
    ])


def _shade_cell(cell: Any, rgb: tuple[int, int, int]) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), f"{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}")
    cell._tc.get_or_add_tcPr().append(shd)


def _add_table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.alignment, table.style = WD_TABLE_ALIGNMENT.CENTER, "Table Grid"
    for j, h in enumerate(headers):
        _shade_cell(table.rows[0].cells[j], NAVY)
        r = table.rows[0].cells[j].paragraphs[0].add_run(h)
        r.bold, r.font.size, r.font.color.rgb = True, Pt(8.5), RGBColor(*WHITE)
    for i, rdata in enumerate(rows, start=1):
        bg = LIGHT_BG if i % 2 == 0 else WHITE
        for j, val in enumerate(rdata):
            _shade_cell(table.rows[i].cells[j], bg)
            r = table.rows[i].cells[j].paragraphs[0].add_run(val)
            r.font.size, r.bold = Pt(8), (j == 2)


def _plain(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def build_docx(bundle: dict[str, Any], charts_dir: Path, out_path: Path) -> None:
    """Render Word report directly from _build_markdown + embedded 300-DPI charts."""
    doc = Document()
    doc.styles["Normal"].font.name, doc.styles["Normal"].font.size = "Calibri", Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.8)

    lines, i = _build_markdown(bundle).splitlines(), 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line == "---":
            i += 1
        elif line.startswith("# "):
            r = doc.add_paragraph().add_run(line[2:])
            r.bold, r.font.size, r.font.color.rgb = True, Pt(20), RGBColor(*NAVY)
            i += 1
        elif line.startswith("## "):
            for r in doc.add_heading(line[3:], level=1).runs:
                r.font.color.rgb = RGBColor(*NAVY)
            i += 1
        elif line.startswith("|"):
            tlines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tlines.append([_plain(c.strip()) for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body = [row for j, row in enumerate(tlines) if j != 1]
            _add_table(doc, body[0], body[1:])
        elif (m := re.match(r"^!\[(.*?)\]\((.*?)\)$", line)):
            img_path = charts_dir / Path(m.group(2)).name
            if img_path.exists():
                p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.add_run().add_picture(str(img_path), width=Inches(6.3))
                cp = doc.add_paragraph(); cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cr = cp.add_run(m.group(1)); cr.italic, cr.font.size, cr.font.color.rgb = True, Pt(9), RGBColor(*SLATE)
            i += 1
        elif line.startswith("- "):
            doc.add_paragraph(_plain(line[2:]), style="List Bullet")
            i += 1
        elif re.match(r"^\d+\.\s+", line):
            doc.add_paragraph(_plain(re.sub(r"^\d+\.\s+", "", line)), style="List Number")
            i += 1
        else:
            p = doc.add_paragraph().add_run(_plain(line))
            if line.startswith("**Computer Vision"):
                p.font.size, p.font.color.rgb = Pt(10.5), RGBColor(*BLUE)
            i += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def _set_run(p: Any, text: str, size: int, color: tuple[int, int, int], bold: bool = False) -> None:
    r = p.add_run(); r.text = text
    r.font.size, r.font.bold, r.font.color.rgb = PptxPt(size), bold, PptxRGB(*color)


def _bullets(slide: Any, left: float, top: float, w: float, h: float, items: list[str], size: int = 16) -> None:
    tf = slide.shapes.add_textbox(PptxInches(left), PptxInches(top), PptxInches(w), PptxInches(h)).text_frame
    tf.word_wrap = True
    for i, text in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = PptxPt(10)
        _set_run(p, f"•  {text}", size, NAVY)


def build_pptx(bundle: dict[str, Any], charts_dir: Path, out_path: Path) -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = PptxInches(13.333), PptxInches(7.5)
    blank = prs.slide_layouts[6]
    c = _metrics_ctx(bundle)
    t02, t04, t07, w9, m9 = c["t02"], c["t04"], c["t07"], c["w9"], c["m9"]
    a0, a5, a40, t11, t12, t15, t15_t = c["a0"], c["a5"], c["a40"], c["t11"], c["t12"], c["t15"], c["t15_t"]

    s1 = prs.slides.add_slide(blank)
    s1.background.fill.solid(); s1.background.fill.fore_color.rgb = PptxRGB(*NAVY)
    tf = s1.shapes.add_textbox(PptxInches(0.9), PptxInches(1.8), PptxInches(11.5), PptxInches(3.6)).text_frame
    tf.word_wrap = True
    _set_run(tf.paragraphs[0], "GradeAssist", 48, WHITE, bold=True)
    p2 = tf.add_paragraph(); p2.space_before = PptxPt(12); _set_run(p2, "Uncertainty-Aware Exam Grading Assistant with Evidence Tracing & Class Analytics", 24, (147, 197, 253))
    p3 = tf.add_paragraph(); p3.space_before = PptxPt(28); _set_run(p3, "Computer Vision Course Project  ·  Tasks 1–15 Integrated Pipeline  ·  Local-First (Ollama + CV)", 16, (203, 213, 225))

    specs: list[tuple[str, str, dict[str, Any]]] = [
        ("Problem & Design Principles", "Why autonomous black-box grading fails in real classrooms", {"bullets": [
            "Manual grading of mixed written + MCQ exams is slow and inconsistent across large cohorts.",
            "Blind AI graders silently misread messy handwriting, crossed-out bubbles, and prompt injections.",
            "Professor in control: AI never finalizes flagged grades, MCQ keys, or appeals without human approval.",
            "Sensitivity over raw confidence: Flag only when uncertainty actually changes the score.",
            "Local-first privacy: Name regions are masked before grading; inference runs locally via Ollama.",
        ], "size": 18}),
        ("End-to-End System Architecture", "Sequential local pipeline respecting 4 GB VRAM limits", {"bullets": [
            "Task 2 (Vision): Fiducial perspective deskew, blur/skew quality gates, region segmentation, name masking.",
            "Tasks 3 & 4 (Recognition): docTR + TrOCR beam search (written words) & OpenCV bubble geometry (MCQ).",
            "Tasks 5, 6, 7 & 10 (Grading): Rubric parser + safety gate, injection sanitizer, Ollama qwen2.5:3b + calibration.",
            "Tasks 8 & 9 (Trust): Page-% green/red evidence boxes + sensitivity re-grading into priority queue.",
            "Tasks 11 & 12 (Feedback): Independent appeal re-check + TF-IDF/SciPy misconception clustering.",
            "Tasks 13 & 14 (Platform): FastAPI + SQLite + single-worker job runner + React/TanStack live/mock UI.",
        ], "size": 16}),
        ("Computer Vision Front-End: Preprocessing & MCQ Marks", "Tasks 2 & 4 on BIO-101 A4 sheets (synthetic evaluation)", {
            "cards": [(0.7, 2.8, "Fiducial Detection", f"{t02['fiducial_detection_rate']*100:.1f}%", BLUE), (3.7, 2.8, "Mean Region IoU", f"{t02['mean_region_iou']:.3f}", TEAL),
                      (6.7, 2.8, "MCQ Overall (n=44)", f"{t04['combined_metrics']['accuracy']*100:.1f}%", BLUE), (9.7, 2.8, "MCQ Hard Cases", f"{t04['hard_case_accuracy']*100:.1f}%", TEAL)],
            "bullets": [
                f"Fiducial homography achieves {t02['mean_angle_error_deg']:.3f} deg mean angle error and 0.997 IoU (0.482 fallback without fiducials).",
                "Laplacian sharpness & skew detectors achieve 1.00/1.00 precision & recall on blurred/tilted synthetic sheets.",
                "Name/ID region (r_name) is masked on 100% of pages; real names live only in AnonymizerStore.",
                "MCQ detector handles filled, circled, ticked, faint, crossed-out, and multiple-mark bubbles (100% hard-case accuracy).",
            ],
        }),
        ("Handwriting Recognition & Evidence Overlays", "Tasks 3 & 8: Linking every point to pixels on the masked page", {"bullets": [
            "Task 3 detects word boxes (docTR / OpenCV fallback) and decodes words via TrOCR with beam-search alternatives.",
            "Status honesty: Task 3 CER/WER is NOT YET MEASURED because data/raw/ has no real handwritten sheets.",
            "Task 8 aligns grader evidence_quotes to OCR Word boxes via RapidFuzz in [0, 100]% page coordinates.",
            "In the UI, tapping any green (earned) or red (missed) box highlights its linked criterion card.",
        ], "size": 17}),
        ("Rubric Safety, Grading & Injection Defense", "Tasks 5, 6 & 7 (44 adversarial cases + live qwen2.5:3b)", {
            "cards": [(0.7, 3.7, "Injection F1 (44 cases)", f"{t07['summary']['f1']:.2f} (0 FP)", TEAL),
                      (4.8, 3.7, "Content Preserved", f"{t07['summary']['content_preservation_rate']*100:.1f}%", BLUE),
                      (8.9, 3.7, "Live Mixed Attack", f"{t07['live_ollama']['mixed_total']:.1f}/{t07['live_ollama']['mixed_possible']:.1f}", AMBER)],
            "bullets": [
                "Task 5 parses free-text rubrics, supports CSV/JSON/TXT keys & AI suggestions, and enforces a 409 confirmation gate.",
                "Task 7 strips adversarial sentences across 6 attack categories while preserving legitimate student answers.",
                "Task 6 wraps sanitized text in <STUDENT_ANSWER> delimiters and requests schema-constrained JSON from qwen2.5:3b.",
            ],
        }),
        ("Task 9: Sensitivity-Based Uncertainty Flagging", "Flag only when uncertainty changes the grade", {
            "chart": ("fig2_uncertainty_flagging.png", 0.55, 1.4, 8.1),
            "side_bullets": (8.8, 1.55, 4.1, [
                f"Error rate dropped {w9['error_rate_before_flagging']*100:.1f}% -> {w9['error_rate_after_flagging']*100:.1f}% (target <= 3%).",
                f"Error recall: {w9['error_recall']*100:.1f}% (target >= 90%). Flagged {w9['flag_rate']*100:.1f}% vs 82.0% naive.",
                f"Time saved: {w9['review_time']['time_saved_ratio']*100:.1f}% written, {m9['review_time']['time_saved_ratio']*100:.1f}% MCQ.",
                "Displays 'if word is osmosis -> 5/5, diffusion -> 3/5'.",
            ]),
        }),
        ("Task 10: Learning from Professor Corrections", "Few-shot examples, isotonic calibration & active learning", {
            "chart": ("fig3_corrections_curve.png", 0.45, 1.5, 8.5),
            "side_bullets": (9.1, 1.55, 3.8, [
                "Every override in Review/Appeals writes to SQLite OverrideRow.",
                f"Active learning hits {a5['exact_match']*100:.1f}% exact match by N=5 (vs {a0['exact_match']*100:.1f}% at N=0).",
                f"MAE improves {a0['mae']:.3f} -> {a40['mae']:.3f}; QWK {a0['qwk']:.3f} -> {a40['qwk']:.3f}.",
                "Caveat: synthetic calibration simulation; live few-shot needs Ollama.",
            ]),
        }),
        ("Task 11: Appeal Assistant & Stability", "Independent re-check resistant to persuasive appeal notes", {
            "chart": ("fig4_appeal_stability.png", 0.55, 1.45, 7.7),
            "side_bullets": (8.45, 1.6, 4.4, [
                f"Stability on correct original grades: {t11['stability_rate']*100:.1f}% (14/15).",
                f"Adversarial appeals blocked: {t11['adversarial_stability_rate']*100:.1f}% (0/7 raised).",
                f"Correction rate on wrong grades: {t11['correction_rate']*100:.1f}% (11/12).",
                "Side-by-side comparison; applied only after Accept/Reject (offline sim).",
            ]),
        }),
        ("Task 12: Class Analytics & Misconception Clustering", "Topic mastery, TF-IDF/SciPy clustering & HTML/JSON/CSV export", {
            "chart": ("fig5_class_analytics.png", 0.45, 1.55, 8.45),
            "side_bullets": (9.05, 1.6, 3.8, [
                f"Macro-F1 = {t12['misconception_recovery']['macro_f1']:.3f} across 5 planted misconceptions (40 students).",
                "Topic mastery error <= 0.05%; injection-flagged answers excluded.",
                "Exports self-contained HTML report, JSON, and CSV zip.",
            ]),
        }),
        ("Full-Stack Platform & 5-Student Demo Scenario", "Tasks 13 & 14: FastAPI + SQLite + React/TanStack", {"bullets": [
            "Task 13 Backend: REST API matching docs/API_CONTRACT.md, multipart upload + quality check, sequential job runner, Ollama 503 guards.",
            "Task 14 Frontend: Live + mock modes across all 10 routes, zero direct mock imports, Vitest + tsc + ESLint clean.",
            f"End-to-End Offline Check: {t15['answers']} answers across 17 sheets in {t15_t['seconds_total']:.2f}s (0 errors, {t15['mcq_detection']['accuracy']*100:.1f}% MCQ acc).",
            "Demo Exam (data/demo/): Amira (boxes), Jonas (word sensitivity), Priya (multiple marks), Kenji (injection), Laila (appeal).",
        ]}),
        ("Consolidated Evaluation Overview", "All measured modules meet or exceed target thresholds", {"chart": ("fig1_pipeline_metrics.png", 0.75, 1.35, 11.8)}),
        ("Honest Limitations & Threats to Validity", "Explicit scope of what was measured vs. simulated", {"bullets": [item.replace("`", "") for item in LIMITATIONS]}),
        ("Future Work & Live Walkthrough", "Next steps for real-classroom deployment", {"bullets": [
            "Collect 20–50 photographed handwritten exam sheets across varied lighting and pen styles to benchmark Task 3 CER/WER.",
            "Run eval13_end_to_end.py --live, eval10_corrections.py --live, and eval11_appeal_stability.py --live with qwen2.5:3b.",
            "Add layout-agnostic question header detection so arbitrary exam templates work without corner fiducials.",
            "Ready for Live Walkthrough (docs/DEMO_WALKTHROUGH.md) & Q&A.",
        ], "size": 18}),
    ]

    for title, sub, body in specs:
        slide = prs.slides.add_slide(blank)
        band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, PptxInches(0), PptxInches(0), PptxInches(13.333), PptxInches(1.15))
        band.fill.solid(); band.fill.fore_color.rgb = PptxRGB(*NAVY); band.line.fill.background()
        htf = slide.shapes.add_textbox(PptxInches(0.55), PptxInches(0.14), PptxInches(12.2), PptxInches(0.9)).text_frame
        htf.word_wrap = True
        _set_run(htf.paragraphs[0], title, 24, WHITE, bold=True)
        _set_run(htf.add_paragraph(), sub, 13, (191, 219, 254))
        for left, w, lbl, metric, color in body.get("cards", []):
            box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, PptxInches(left), PptxInches(1.5), PptxInches(w), PptxInches(1.5))
            box.fill.solid(); box.fill.fore_color.rgb = PptxRGB(*LIGHT_BG); box.line.color.rgb = PptxRGB(*color); box.line.width = PptxPt(2)
            ctf = box.text_frame; ctf.word_wrap = True
            p_m = ctf.paragraphs[0]; p_m.alignment = PP_ALIGN.CENTER; _set_run(p_m, metric, 24, color, bold=True)
            p_l = ctf.add_paragraph(); p_l.alignment = PP_ALIGN.CENTER; _set_run(p_l, lbl, 13, SLATE)
        if "chart" in body:
            img, x, y, w = body["chart"]
            slide.shapes.add_picture(str(charts_dir / img), PptxInches(x), PptxInches(y), width=PptxInches(w))
        if "side_bullets" in body:
            x, y, w, items = body["side_bullets"]
            _bullets(slide, x, y, w, 5.2, items, size=15)
        elif "bullets" in body:
            top = 3.35 if "cards" in body else 1.55
            _bullets(slide, 0.7, top, 11.8, 7.1 - top, body["bullets"], size=body.get("size", 16))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))


def main() -> int:
    p = argparse.ArgumentParser(description="Build Task 15 FINAL_REPORT.md, .docx, and .pptx.")
    p.add_argument("--summary-json", type=Path, default=REPO_ROOT / "results" / "final" / "summary.json")
    p.add_argument("--charts-dir", type=Path, default=REPO_ROOT / "results" / "final")
    p.add_argument("--docs-dir", type=Path, default=REPO_ROOT / "docs")
    args = p.parse_args()
    if not args.summary_json.exists():
        raise FileNotFoundError(f"Missing {args.summary_json}. Run `python scripts/build_final_results.py` first.")
    bundle = json.loads(args.summary_json.read_text(encoding="utf-8"))
    (args.docs_dir / "FINAL_REPORT.md").write_text(_build_markdown(bundle), encoding="utf-8")
    build_docx(bundle, args.charts_dir, args.docs_dir / "GradeAssist_Final_Report.docx")
    build_pptx(bundle, args.charts_dir, args.docs_dir / "GradeAssist_Presentation.pptx")
    print(f"Generated FINAL_REPORT.md, GradeAssist_Final_Report.docx, and GradeAssist_Presentation.pptx in {args.docs_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

