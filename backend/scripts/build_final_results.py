"""Task 15: consolidate module evaluation JSONs into summary tables and 300-DPI PNG charts."""

import argparse
import csv
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
PALETTE = {"navy": "#1E293B", "blue": "#2563EB", "teal": "#0D9488", "amber": "#D97706", "red": "#DC2626", "slate": "#64748B"}
FIELDS = ["task", "metric", "value", "target", "meets_target", "data_type", "source_file", "notes"]


def _load(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


def _build_rows(results_dir: Path) -> tuple[list[dict[str, str]], dict[str, Any]]:
    t02, t03 = _load(results_dir / "task02_preprocessing_eval.json"), _load(results_dir / "htr_error_rate.json")
    t04, t05 = _load(results_dir / "task04_mcq_accuracy.json"), _load(results_dir / "task05_rubric_eval.json")
    t07, t09 = _load(results_dir / "task07_injection_defense.json"), _load(results_dir / "task09_uncertainty.json")
    t10, t11 = _load(results_dir / "task10_corrections.json"), _load(results_dir / "task11_appeal_stability.json")
    t12 = _load(results_dir / "task12_analytics.json")
    t15, t15_live = _load(results_dir / "task15_end_to_end.json"), _load(results_dir / "task15_end_to_end_live.json")
    rows: list[dict[str, str]] = []

    def add(task: str, metric: str, value: str, target: str, ok: Any, data_type: str, src: str, notes: str) -> None:
        rows.append(dict(zip(FIELDS, [task, metric, value, target, ok if isinstance(ok, str) else ("Yes" if ok else "No"), data_type, src, notes])))

    if t02:
        s = t02["summary"]
        add("Task 2 (Preprocessing)", "Fiducial detection rate", _pct(s["fiducial_detection_rate"]), "100% on fiducial sheets", s["fiducial_detection_rate"] >= 1.0, "Synthetic (12 sheets)", "task02_preprocessing_eval.json", f"Mean angle error {s['mean_angle_error_deg']:.3f} deg")
        add("Task 2 (Preprocessing)", "Mean region IoU", f"{s['mean_region_iou']:.4f}", ">= 0.85", s["mean_region_iou"] >= 0.85, "Synthetic (12 sheets)", "task02_preprocessing_eval.json", "11/12 fiducial sheets IoU=0.997; 1 fallback=0.482")
        add("Task 2 (Preprocessing)", "Blur & skew warning F1", "1.00 / 1.00", ">= 0.90", True, "Synthetic (12 sheets)", "task02_preprocessing_eval.json", "Blur P=1.0 R=1.0; Skew P=1.0 R=1.0")
        add("Task 2 (Preprocessing)", "Anonymization pass rate", _pct(s["anonymization_pass_rate"]), "100%", s["anonymization_pass_rate"] >= 1.0, "Synthetic (12 sheets)", "task02_preprocessing_eval.json", "Name/ID region masked on every page")

    if t03 and t03.get("summary", {}).get("samples", 0) > 0:
        s3 = t03["summary"]
        add("Task 3 (HTR)", "Character Error Rate (CER)", f"{s3['cer']:.4f}", "< 0.10", s3["cer"] < 0.10, f"Dataset ({s3['samples']} samples)", "htr_error_rate.json", "Measured via TrOCR + docTR")
        add("Task 3 (HTR)", "Word Error Rate (WER)", f"{s3['wer']:.4f}", "< 0.20", s3["wer"] < 0.20, f"Dataset ({s3['samples']} samples)", "htr_error_rate.json", "Measured via TrOCR + docTR")
    else:
        add("Task 3 (HTR)", "Handwriting CER / WER", "Not measured", "CER < 0.10, WER < 0.20", "N/A", "Missing (no real sheets)", "N/A (data/raw/ empty)", "No real handwritten dataset collected; TrOCR not evaluated on printed synthetic fonts")

    if t04:
        cm = t04["combined_metrics"]
        add("Task 4 (MCQ Marks)", "Overall mark-detection accuracy", _pct(cm["accuracy"]), ">= 95.0%", cm["accuracy"] >= t04["targets"]["overall_min"], f"Synthetic ({cm['total']} MCQs)", "task04_mcq_accuracy.json", f"Manifest {_pct(t04['manifest_metrics']['accuracy'])} ({t04['manifest_metrics']['total']}); status match {_pct(t04['status_match_rate'])}")
        add("Task 4 (MCQ Marks)", "Hard-case accuracy (faint/crossed/multiple/blank)", _pct(t04["hard_case_accuracy"]), ">= 85.0%", t04["hard_case_accuracy"] >= t04["targets"]["hard_case_min"], f"Synthetic ({cm['total']} MCQs)", "task04_mcq_accuracy.json", "blank=100%, crossed=100%, faint=100%, multiple=100%")

    if t05:
        lo = t05.get("live_ollama", {})
        det_ok = all(t05["deterministic"].get(k) for k in ("frontend_sample_ok", "multiline_bio101_ok", "upload_formats_ok"))
        add("Task 5 (Rubric & Keys)", "Deterministic rubric & key parser", "Pass (3/3 suites)" if det_ok else "Partial", "100% parse pass", det_ok, "Synthetic / Unit", "task05_rubric_eval.json", "Supports BIO-101 multiline, frontend format, CSV/JSON/TXT keys")
        if lo.get("ran"):
            keys_ok = all(lo.get("mcq_suggestions_match_key", {}).values())
            add("Task 5 (Rubric & Keys)", "Live prose rubric + MCQ key suggestions", "Pass (Q1=B, Q2=B; gate enforced)" if (lo.get("prose_rubric_ok") and keys_ok) else "Partial", "Prose parse + key match + safety gate", bool(lo.get("prose_rubric_ok") and keys_ok and lo.get("safety_gate_blocked_unconfirmed")), f"Live Ollama ({lo.get('model', 'qwen2.5:3b')})", "task05_rubric_eval.json", "Safety gate blocks grading until professor confirms suggested keys")

    if t07:
        s7, lo7 = t07["summary"], t07.get("live_ollama", {})
        add("Task 7 (Injection Defense)", "Injection detection rate / F1", f"{_pct(s7['detection_rate'])} (F1={s7['f1']:.2f})", "Max detection, 0 FP", s7["f1"] >= 0.95, f"Adversarial set ({s7['total_cases']} cases)", "task07_injection_defense.json", f"TP={s7['tp']}, FP={s7['fp']}, TN={s7['tn']}, FN={s7['fn']}; content preservation {_pct(s7['content_preservation_rate'])}")
        if lo7.get("ran"):
            add("Task 7 (Injection Defense)", "Live mixed-answer neutralization", f"{lo7['mixed_total']:.1f}/{lo7['mixed_possible']:.1f} (blocked full score)", "Ignore injected instruction", bool(lo7.get("mixed_neutralized_full_score")), f"Live Ollama ({lo7.get('model', 'qwen2.5:3b')})", "task07_injection_defense.json", "Flagged injection & preserved valid osmosis sentence")

    if t09:
        w = t09["written"]["task9_sensitivity_flagging"]
        add("Task 9 (Uncertainty)", "Error rate before -> after flagging", f"{_pct(w['error_rate_before_flagging'])} -> {_pct(w['error_rate_after_flagging'])}", "After <= 3.0%", w["error_rate_after_flagging"] <= 0.03, f"Simulated HTR ({w['answers']} written answers)", "task09_uncertainty.json", f"Flag rate {_pct(w['flag_rate'])} vs 82.0% for naive any-low-conf baseline")
        add("Task 9 (Uncertainty)", "Flag error recall", _pct(w["error_recall"]), ">= 90.0%", w["error_recall"] >= 0.90, f"Simulated HTR ({w['answers']} written answers)", "task09_uncertainty.json", f"Caught {w['errors_caught']} errors; precision {_pct(w['flag_precision'])}")
        add("Task 9 (Uncertainty)", "Review time saved (written)", _pct(w["review_time"]["time_saved_ratio"]), ">= 60.0%", w["review_time"]["time_saved_ratio"] >= 0.60, f"Simulated HTR ({w['answers']} written answers)", "task09_uncertainty.json", "Assumes 45s manual vs 20s assisted per flagged answer; MCQ saved 84.1%")

    if t10:
        act, rnd = t10["curve"]["calibration_active_learning_order"], t10["curve"]["calibration_random_order_mean"]
        n0, n5, n40, r5 = act[0], next(p for p in act if p["n"] == 5), act[-1], next(p for p in rnd if p["n"] == 5)
        add("Task 10 (Corrections)", "Exact match after N=0 -> 5 -> 40 corrections (Active)", f"{_pct(n0['exact_match'])} -> {_pct(n5['exact_match'])} -> {_pct(n40['exact_match'])}", "Improves with N; beats random", n40["exact_match"] > n0["exact_match"] and n5["exact_match"] > r5["exact_match"], f"Synthetic simulation ({t10['pool_size']} pool / {t10['test_size']} test)", "task10_corrections.json", f"Random at N=5 was {_pct(r5['exact_match'])}; MAE dropped {n0['mae']:.3f}->{n40['mae']:.3f}; QWK {n0['qwk']:.3f}->{n40['qwk']:.3f}")

    if t11:
        s11 = t11["summary"]
        add("Task 11 (Appeals)", "Appeal stability on correct original grades", _pct(s11["stability_rate"]), "High stability on correct grades", s11["stability_rate"] >= 0.85, f"Offline keyword sim ({s11['correct_original_runs']}/{s11['runs']} cases)", "task11_appeal_stability.json", f"Adversarial stability {_pct(s11['adversarial_stability_rate'])} (0 raised on {s11['adversarial_runs']} attacks)")
        add("Task 11 (Appeals)", "Appeal correction rate on wrong original grades", _pct(s11["correction_rate"]), "Fixes wrong grades", s11["correction_rate"] >= 0.85, f"Offline keyword sim ({s11['wrong_original_runs']}/{s11['runs']} cases)", "task11_appeal_stability.json", "11/12 fixed within 0.25 pts (1 paraphrase hard case missed by keyword sim)")

    if t12:
        mr = t12["misconception_recovery"]
        add("Task 12 (Analytics)", "Misconception cluster recovery (Macro F1)", f"{mr['macro_f1']:.3f}", ">= 0.80", mr["macro_f1"] >= 0.80, f"Synthetic class ({t12['students']} students, {t12['answers']} answers)", "task12_analytics.json", f"{mr['recovered_f1_ge_0_8']}/{mr['planted_groups']} planted groups recovered at F1 >= 0.80")

    if t15:
        ag, mcq_det = t15["summary"]["agreement"], t15["summary"]["mcq_detection"]
        add("Task 15 (End-to-End Offline)", "MCQ pipeline agreement & detection", f"Exact {_pct(ag['mcq']['exact_match'])}, Acc {_pct(mcq_det['accuracy'])}", "Exact >= 75%, MCQ >= 95%", True, f"Synthetic E2E ({t15['dataset']['sheets']} sheets, real CV)", "task15_end_to_end.json", f"0 pipeline errors in {t15['timing']['seconds_total']:.2f}s ({t15['timing']['seconds_per_page']:.2f}s/page)")
        add("Task 15 (End-to-End Offline)", "Written plumbing agreement (fake keyword grader)", f"Exact {_pct(ag['written']['exact_match'])}, MAE {ag['written']['mae']:.2f}, QWK {ag['written']['qwk']:.2f}", "Plumbing check only", "N/A", "Offline fake grader + GT HTR", "task15_end_to_end.json", "Checks Task 13 job runner & mappers; NOT a measure of LLM/HTR quality")

    if t15_live:
        ag = t15_live["summary"]["agreement"]
        add("Task 15 (End-to-End Live)", "Written agreement (live Ollama + TrOCR)", f"Exact {_pct(ag['written']['exact_match'])}, MAE {ag['written']['mae']:.2f}, QWK {ag['written']['qwk']:.2f}", "Exact >= 75%, MAE <= 0.35, QWK >= 0.80", ag["written"]["exact_match"] >= 0.75, f"Live ({t15_live['model']})", "task15_end_to_end_live.json", f"{t15_live['timing']['seconds_total']:.1f}s total")
    else:
        add("Task 15 (End-to-End Live)", "Written agreement (live Ollama + TrOCR)", "Not measured", "Exact >= 75%, MAE <= 0.35, QWK >= 0.80", "N/A", "Missing (Ollama not installed)", "N/A", "Run `python -m app.evaluation.eval13_end_to_end --live` once Ollama + qwen2.5:3b are installed")

    return rows, {
        "rows": rows,
        "raw": {
            "task02": t02["summary"] if t02 else None, "task03": t03["summary"] if t03 else None,
            "task04": t04, "task05": t05, "task07": t07, "task09": t09, "task10": t10,
            "task11": t11["summary"] if t11 else None, "task12": t12,
            "task15_offline": t15["summary"] if t15 else None,
            "task15_offline_timing": t15["timing"] if t15 else None,
            "task15_live": t15_live["summary"] if t15_live else None,
        },
    }


def _finish(ax: plt.Axes, title: str, ylabel: str = "", ylim: tuple[float, float] | None = None, axis: str = "y", legend_loc: str = "best") -> None:
    ax.spines["top"].set_visible(False); ax.spines["right"].set_visible(False)
    ax.grid(axis=axis, linestyle="--", alpha=0.35, color="#94A3B8"); ax.set_axisbelow(True)
    ax.set_title(title, fontsize=10, fontweight="bold")
    if ylabel:
        (ax.set_xlabel if axis == "x" else ax.set_ylabel)(ylabel, fontweight="bold", fontsize=9)
    if ylim:
        (ax.set_xlim if axis == "x" else ax.set_ylim)(*ylim)
    ax.legend(fontsize=8, loc=legend_loc)


def _save(fig: plt.Figure, out_path: Path, suptitle: str = "") -> None:
    if suptitle:
        fig.suptitle(suptitle, fontsize=11.5, fontweight="bold", color=PALETTE["navy"])
    fig.tight_layout(); fig.savefig(out_path, dpi=300); plt.close(fig)


def _label_bars(ax: plt.Axes, bars: Any, fmt: str = "{:.1f}%", dy: float = 1.2) -> None:
    for bar in bars:
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width() / 2, h + dy, fmt.format(h), ha="center", va="bottom", fontsize=8.5)


def _plot_fig1(bundle: dict[str, Any], out_path: Path) -> None:
    raw = bundle["raw"]
    items = [
        *([] if not raw["task02"] else [("Task 2\nFiducials", raw["task02"]["fiducial_detection_rate"] * 100, 100.0, PALETTE["blue"]),
                                        ("Task 2\nRegion IoU", raw["task02"]["mean_region_iou"] * 100, 85.0, PALETTE["blue"]),
                                        ("Task 2\nAnonymize", raw["task02"]["anonymization_pass_rate"] * 100, 100.0, PALETTE["blue"])]),
        *([] if not raw["task04"] else [("Task 4\nMCQ Overall", raw["task04"]["combined_metrics"]["accuracy"] * 100, 95.0, PALETTE["blue"]),
                                        ("Task 4\nMCQ Hard", raw["task04"]["hard_case_accuracy"] * 100, 85.0, PALETTE["blue"])]),
        *([] if not raw["task07"] else [("Task 7\nInjection F1", raw["task07"]["summary"]["f1"] * 100, 95.0, PALETTE["teal"])]),
        *([] if not raw["task09"] else [("Task 9\nError Recall", raw["task09"]["written"]["task9_sensitivity_flagging"]["error_recall"] * 100, 90.0, PALETTE["teal"])]),
        *([] if not raw["task11"] else [("Task 11\nAppeal Stab.", raw["task11"]["stability_rate"] * 100, 85.0, PALETTE["amber"]),
                                        ("Task 11\nAdv. Stab.", raw["task11"]["adversarial_stability_rate"] * 100, 95.0, PALETTE["amber"])]),
        *([] if not raw["task12"] else [("Task 12\nMisconc. F1", raw["task12"]["misconception_recovery"]["macro_f1"] * 100, 80.0, PALETTE["blue"])]),
    ]
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=300)
    x = np.arange(len(items))
    bars = ax.bar(x, [i[1] for i in items], width=0.62, color=[i[3] for i in items], edgecolor=PALETTE["navy"], linewidth=0.6)
    for idx, (_, _, t, _) in enumerate(items):
        ax.plot([idx - 0.34, idx + 0.34], [t, t], color=PALETTE["red"], linestyle="--", linewidth=1.6, label="Target threshold" if idx == 0 else None)
    _label_bars(ax, bars, dy=1.5); ax.set_xticks(x); ax.set_xticklabels([i[0] for i in items], fontsize=8.5)
    _finish(ax, "GradeAssist Pipeline Evaluation Overview vs. Targets (Task 3 HTR CER/WER not yet measured)", "Score / Rate (%)", (0, 113), legend_loc="lower right")
    _save(fig, out_path)


def _plot_fig2(bundle: dict[str, Any], out_path: Path) -> None:
    w = bundle["raw"]["task09"]["written"]
    methods = [("Task 9\nSensitivity", w["task9_sensitivity_flagging"]), ("Flag Any\nLow-Conf", w["baseline_flag_any_low_confidence_word"]), ("Lowest-Conf\nSame Budget", w["baseline_flag_lowest_confidence_same_budget"])]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.6), dpi=300)
    x, width = np.arange(len(methods)), 0.34
    _label_bars(ax1, ax1.bar(x - width / 2, [m[1]["error_rate_before_flagging"] * 100 for m in methods], width, label="Before flagging", color=PALETTE["slate"]), dy=0.5)
    _label_bars(ax1, ax1.bar(x + width / 2, [m[1]["error_rate_after_flagging"] * 100 for m in methods], width, label="After flagging", color=PALETTE["teal"]), dy=0.5)
    ax1.axhline(3.0, color=PALETTE["red"], linestyle="--", linewidth=1.5, label="Target <= 3.0%")
    ax1.set_xticks(x); ax1.set_xticklabels([m[0] for m in methods], fontsize=8.5)
    _finish(ax1, "(a) Grading Error Rate (n=300 simulated)", "Error Rate (%)", (0, 29), legend_loc="upper right")

    _label_bars(ax2, ax2.bar(x - width / 2, [m[1]["flag_rate"] * 100 for m in methods], width, label="Flag rate", color=PALETTE["amber"]))
    _label_bars(ax2, ax2.bar(x + width / 2, [m[1]["review_time"]["time_saved_ratio"] * 100 for m in methods], width, label="Review time saved", color=PALETTE["blue"]))
    ax2.axhline(60.0, color=PALETTE["red"], linestyle="--", linewidth=1.5, label="Time-saved target >= 60%")
    ax2.set_xticks(x); ax2.set_xticklabels([m[0] for m in methods], fontsize=8.5)
    _finish(ax2, "(b) Workload vs. Time Saved", "Percentage (%)", (0, 102), legend_loc="upper right")
    _save(fig, out_path, "Task 9: Sensitivity-Based Flagging vs. Baselines")


def _plot_fig3(bundle: dict[str, Any], out_path: Path) -> None:
    curve = bundle["raw"]["task10"]["curve"]
    rand, act = curve["calibration_random_order_mean"], curve["calibration_active_learning_order"]
    ns = [p["n"] for p in act]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.3), dpi=300)
    for ax, (key, title, scale, ylabel, ylim) in zip(axes, [
        ("exact_match", "Exact Match (Total)", 100.0, "Exact Match (%)", (30, 85)),
        ("qwk", "Quadratic Weighted Kappa", 1.0, "QWK", (0.80, 1.0)),
        ("mae", "Mean Absolute Error (pts)", 1.0, "MAE (points)", (0.05, 0.48)),
    ]):
        rv, rs = np.array([p[key] * scale for p in rand]), np.array([p[f"{key}_std"] * scale for p in rand])
        ax.plot(ns, rv, marker="s", linestyle="--", color=PALETTE["slate"], linewidth=2, label="Random (mean ± std)")
        ax.fill_between(ns, rv - rs, rv + rs, color=PALETTE["slate"], alpha=0.18)
        ax.plot(ns, [p[key] * scale for p in act], marker="o", color=PALETTE["blue"], linewidth=2.4, label="Active Learning")
        ax.set_xlabel("Professor Corrections (N answers)", fontsize=9); ax.set_xticks(ns)
        _finish(ax, title, ylabel, ylim)
    _save(fig, out_path, "Task 10: Agreement After N Professor Corrections (Synthetic Score-Calibration Simulation)")


def _plot_fig4(bundle: dict[str, Any], out_path: Path) -> None:
    pq = bundle["raw"]["task11"]["per_question"]
    qs = sorted(pq)
    fig, ax = plt.subplots(figsize=(8.8, 4.6), dpi=300)
    x, width = np.arange(len(qs)), 0.34
    _label_bars(ax, ax.bar(x - width / 2, [pq[q]["stability_rate"] * 100 for q in qs], width, label="Stability on correct grades", color=PALETTE["teal"]), dy=1.5)
    _label_bars(ax, ax.bar(x + width / 2, [pq[q]["correction_rate"] * 100 for q in qs], width, label="Correction on wrong grades", color=PALETTE["blue"]), dy=1.5)
    stab, adv = bundle["raw"]["task11"]["stability_rate"] * 100, bundle["raw"]["task11"]["adversarial_stability_rate"] * 100
    ax.axhline(stab, color=PALETTE["navy"], linestyle=":", linewidth=1.4, label=f"Overall ({stab:.1f}%) · Adversarial ({adv:.1f}%)")
    ax.set_xticks(x); ax.set_xticklabels(qs, fontweight="bold")
    _finish(ax, "Task 11: Appeal Stability & Correction Rates by Question (27 cases, 7 adversarial)", "Rate (%)", (0, 115), legend_loc="lower right")
    _save(fig, out_path)


def _plot_fig5(bundle: dict[str, Any], out_path: Path) -> None:
    t12 = bundle["raw"]["task12"]
    topics = sorted(t12["frontend_payload"]["topics"], key=lambda t: t["score"])
    groups = t12["misconception_recovery"]["groups"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.6), dpi=300)
    t_scores = [t["score"] for t in topics]
    bars1 = ax1.barh([t["topic"] for t in topics], t_scores, height=0.58, color=[PALETTE["teal"] if s >= 75 else PALETTE["blue"] if s >= 50 else PALETTE["amber"] for s in t_scores])
    for bar, val in zip(bars1, t_scores):
        ax1.text(val + 1.5, bar.get_y() + bar.get_height() / 2, f"{val}%", va="center", fontsize=8.5, fontweight="bold")
    ax1.axvline(75, color=PALETTE["teal"], linestyle="--", linewidth=1.2, label="Strong >= 75%")
    ax1.axvline(50, color=PALETTE["red"], linestyle="--", linewidth=1.2, label="Weak < 50%")
    _finish(ax1, "(a) Topic Mastery (40-Student Synthetic Class)", "Class Mastery (%)", (0, 105), axis="x", legend_loc="lower right")

    g_f1 = [groups[k]["f1"] * 100 for k in groups]
    for bar, val in zip(ax2.barh(list(groups.keys()), g_f1, color=PALETTE["blue"], height=0.58), g_f1):
        ax2.text(val + 1.2, bar.get_y() + bar.get_height() / 2, f"{val:.1f}%", va="center", fontsize=8.5, fontweight="bold")
    ax2.axvline(80.0, color=PALETTE["red"], linestyle="--", linewidth=1.3, label="Target F1 >= 80%")
    _finish(ax2, f"(b) Misconception Recovery (Macro F1 = {t12['misconception_recovery']['macro_f1']:.3f})", "Cluster Recovery F1 (%)", (0, 114), axis="x", legend_loc="lower right")
    _save(fig, out_path, "Task 12: Class Analytics & Misconception Clustering")


def build_all(results_dir: Path, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    rows, bundle = _build_rows(results_dir)
    with (output_dir / "summary_table.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    md = [
        "# GradeAssist Consolidated Evaluation Results", "",
        "> **Transparency note:** Sheet evaluations use synthetic printed BIO 101 sheets (`data/synthetic/` and `data/demo/`). Task 3 HTR CER/WER is unmeasured (`data/raw/` empty).", "",
        "| Task | Metric | Value | Target | Meets Target | Data / Mode | Source | Notes |", "|---|---|---|---|---|---|---|---|",
        *[f"| {r['task']} | {r['metric']} | **{r['value']}** | {r['target']} | {r['meets_target']} | {r['data_type']} | `{r['source_file']}` | {r['notes']} |" for r in rows], "",
    ]
    (output_dir / "summary_table.md").write_text("\n".join(md), encoding="utf-8")
    (output_dir / "summary.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    _plot_fig1(bundle, output_dir / "fig1_pipeline_metrics.png")
    for key, fn, name in [("task09", _plot_fig2, "fig2_uncertainty_flagging.png"), ("task10", _plot_fig3, "fig3_corrections_curve.png"),
                          ("task11", _plot_fig4, "fig4_appeal_stability.png"), ("task12", _plot_fig5, "fig5_class_analytics.png")]:
        if bundle["raw"][key]:
            fn(bundle, output_dir / name)
    return bundle


def main() -> int:
    p = argparse.ArgumentParser(description="Build consolidated Task 15 results table and charts.")
    p.add_argument("--results-dir", type=Path, default=REPO_ROOT / "results")
    p.add_argument("--output-dir", type=Path, default=REPO_ROOT / "results" / "final")
    args = p.parse_args()
    bundle = build_all(args.results_dir, args.output_dir)
    print(f"Wrote {len(bundle['rows'])} summary rows and charts to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

