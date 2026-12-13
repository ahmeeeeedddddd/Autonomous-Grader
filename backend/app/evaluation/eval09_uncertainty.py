import json
import random
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import review_time_saved
from app.pipeline.step01_schemas import (
    AnswerResult,
    BBox,
    Criterion,
    CriterionScore,
    McqKey,
    Question,
    Word,
    WordAlternative,
)
from app.pipeline.step06_grading import grade_mcq_answer
from app.pipeline.step09_uncertainty import (
    UncertaintyConfig,
    UncertaintyReport,
    assess_answer,
    render_transcript_with_reading,
    summarize_flags,
)

ERROR_TOLERANCE = 0.5

Q3 = Question(
    question_id="Q3",
    kind="written",
    text="Explain how water moves across the cell membrane in a hypertonic solution.",
    topic="Osmosis",
    criteria=[
        Criterion(criterion_id="c1", question_id="Q3", label="Names the correct process (osmosis)", points=2.0, topic="Osmosis"),
        Criterion(criterion_id="c2", question_id="Q3", label="Direction of water movement (out of the cell)", points=2.0, topic="Osmosis"),
        Criterion(criterion_id="c3", question_id="Q3", label="Consequence for the cell (shrinks / plasmolysis)", points=1.0, topic="Osmosis"),
    ],
)
MCQ_QUESTIONS = {
    qid: Question(
        question_id=qid,
        kind="mcq",
        text=text,
        topic=topic,
        criteria=[Criterion(criterion_id=f"{qid.lower()}_c1", question_id=qid, label="Correct option", points=2.0, topic=topic)],
        mc_key=McqKey(question_id=qid, key="B", confirmed=True),
    )
    for qid, text, topic in (
        ("Q1", "Which organelle produces ATP?", "Organelles"),
        ("Q2", "Which structure regulates what enters and leaves the cell?", "Cell membrane"),
    )
}

# Keyword rules approximating the human rubric for Q3 (deterministic stand-in grader).
_Q3_RULES: tuple[tuple[str, float, tuple[str, ...]], ...] = (
    ("c1", 2.0, ("osmosis",)),
    ("c2", 2.0, ("out of the cell", "out of cell", "leaves the cell", "moves out")),
    ("c3", 1.0, ("shrink", "plasmolysis", "shrivel")),
)

# Answer templates with their true content; graded by the keyword rubric to get human scores.
_Q3_TEMPLATES: tuple[str, ...] = (
    "Water moves out of the cell by osmosis and the cell shrinks",
    "By osmosis water leaves the cell so the cell shrinks and plasmolysis happens",
    "Water moves out of the cell by diffusion and the cell shrinks",
    "Water moves into the cell by osmosis and the cell bursts",
    "Osmosis makes water move out of the cell toward higher solute concentration",
    "The cell shrinks because water moves out by osmosis",
    "Salt moves into the cell and the cell swells",
    "Water moves out of cell by osmosis causing plasmolysis",
)

# Plausible handwriting confusions: a misreading of a key word usually yields a non-word or a near-miss word.
_CONFUSIONS: dict[str, tuple[str, ...]] = {
    "osmosis": ("osmasis", "osmoses", "diffusion"),
    "diffusion": ("osmosis", "diffusim"),
    "out": ("cut", "our"),
    "shrinks": ("shrinlcs", "swells", "shines"),
    "plasmolysis": ("plasmalysis", "plasmolyses"),
    "leaves": ("loaves", "leans"),
    "into": ("unto", "onto"),
    "water": ("wafer", "waiter"),
    "cell": ("call", "cett"),
    "moves": ("mores", "moues"),
}


# Score a Q3 transcript with the keyword rubric (bracketed [word?] markers ignored).
def keyword_grade_q3(transcript: str, answer_id: str = "a", student_ref: str = "s") -> AnswerResult:
    text = re.sub(r"\[([^\[\]]+?)\?\]", r"\1", transcript).lower()
    scores = []
    for cid, pts, keys in _Q3_RULES:
        hit = next((k for k in keys if k in text), None)
        scores.append(
            CriterionScore(
                criterion_id=cid,
                label=cid,
                earned=pts if hit else 0.0,
                possible=pts,
                justification="keyword rubric",
                confidence=0.6 if "?]" in transcript else 0.9,
                evidence_quotes=[hit] if hit else [],
            )
        )
    return AnswerResult(
        answer_id=answer_id,
        exam_id="bio-101-mid",
        question_id="Q3",
        student_ref=student_ref,
        kind="written",
        transcript=transcript,
        scores=scores,
        total=sum(s.earned for s in scores),
        possible=5.0,
    )


# Simulate HTR output (words, confidences, beam alternatives) for a true answer.
def simulate_htr(true_text: str, rng: random.Random, answer_id: str) -> tuple[list[Word], dict[str, Any]]:
    words: list[Word] = []
    stats = {"uncertain_correct": 0, "uncertain_wrong": 0, "confident_wrong": 0}
    for i, tok in enumerate(true_text.split(), start=1):
        key = tok.lower()
        confusions = _CONFUSIONS.get(key, ())
        roll = rng.random()
        if confusions and roll < 0.07:
            # Uncertain and misread: top reading is a confusion, the true word sits among the alternatives.
            wrong = rng.choice(confusions)
            top_conf = round(rng.uniform(0.30, 0.62), 3)
            alts = [(wrong, top_conf), (tok, round(top_conf * rng.uniform(0.6, 0.95), 3))]
            text, conf = wrong, top_conf
            stats["uncertain_wrong"] += 1
        elif confusions and roll < 0.17:
            # Uncertain but read correctly.
            top_conf = round(rng.uniform(0.35, 0.64), 3)
            other = rng.choice(confusions)
            alts = [(tok, top_conf), (other, round(top_conf * rng.uniform(0.5, 0.95), 3))]
            text, conf = tok, top_conf
            stats["uncertain_correct"] += 1
        elif confusions and roll < 0.18:
            # Confident misreading: no uncertainty signal can catch this one.
            wrong = rng.choice(confusions)
            text, conf = wrong, round(rng.uniform(0.80, 0.93), 3)
            alts = [(wrong, conf)]
            stats["confident_wrong"] += 1
        elif rng.random() < 0.04:
            # Uncertain filler word with a meaningless alternative.
            top_conf = round(rng.uniform(0.40, 0.64), 3)
            text, conf = tok, top_conf
            alts = [(tok, top_conf), (tok[:-1] + "e" if len(tok) > 2 else tok + "e", round(top_conf * 0.6, 3))]
            stats["uncertain_correct"] += 1
        else:
            text, conf = tok, round(rng.uniform(0.85, 0.99), 3)
            alts = [(tok, conf)]
        words.append(
            Word(
                word_id=f"{answer_id}_w{i}",
                region_id=f"{answer_id}_r",
                text=text,
                bbox=BBox(x=20.0 + 60 * i, y=30.0, w=55.0, h=20.0),
                confidence=conf,
                alternatives=[WordAlternative(text=t, confidence=c) for t, c in alts],
            )
        )
    return words, stats


# Compute error rates before/after flagging plus flag precision/recall for one strategy.
def flagging_metrics(rows: Sequence[dict[str, Any]], flag_key: str) -> dict[str, Any]:
    n = len(rows)
    errors = [r for r in rows if r["error"]]
    flagged = [r for r in rows if r[flag_key]]
    caught = [r for r in errors if r[flag_key]]
    residual = [r for r in errors if not r[flag_key]]
    return {
        "answers": n,
        "flagged": len(flagged),
        "flag_rate": round(len(flagged) / n, 4) if n else 0.0,
        "error_rate_before_flagging": round(len(errors) / n, 4) if n else 0.0,
        "error_rate_after_flagging": round(len(residual) / n, 4) if n else 0.0,
        "errors_caught": len(caught),
        "error_recall": round(len(caught) / len(errors), 4) if errors else 1.0,
        # Precision against actual errors is undefined when the upstream readers made no errors.
        "flag_precision": (round(len(caught) / len(flagged), 4) if flagged else 1.0) if errors else None,
        "review_time": review_time_saved(n, len(flagged)),
    }


# Evaluate Task 9 on simulated written answers with HTR noise and a deterministic grader.
def evaluate_written(
    n_answers: int = 300,
    seed: int = 9,
    regrade_factory: Callable[[str], Callable[[str], AnswerResult]] | None = None,
    config: UncertaintyConfig | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rng = random.Random(seed)
    cfg = config or UncertaintyConfig()
    rows: list[dict[str, Any]] = []
    reports: list[UncertaintyReport] = []
    sim_totals = {"uncertain_correct": 0, "uncertain_wrong": 0, "confident_wrong": 0}
    for idx in range(n_answers):
        aid = f"w{idx:03d}"
        true_text = rng.choice(_Q3_TEMPLATES)
        human = keyword_grade_q3(true_text, aid).total
        words, stats = simulate_htr(true_text, rng, aid)
        for k, v in stats.items():
            sim_totals[k] += v
        regrade = regrade_factory(aid) if regrade_factory else (lambda t, a=aid: keyword_grade_q3(t, a))
        result = regrade(render_transcript_with_reading(words, low_conf_threshold=cfg.low_conf_threshold))
        report = assess_answer(Q3, result, words=words, regrade_fn=regrade, config=cfg)
        reports.append(report)
        any_low = any(w.confidence < cfg.low_conf_threshold for w in words)
        rows.append(
            {
                "answer_id": aid,
                "true_text": true_text,
                "human": human,
                "model": result.total,
                "error": abs(human - result.total) >= ERROR_TOLERANCE,
                "flag_task9": report.flagged,
                "flag_any_low_conf_word": any_low,
                "reasons": report.reasons,
                "combined_confidence": report.confidence.combined,
                "max_swing": report.max_score_swing,
                "priority_score": report.priority_score,
            }
        )
    # Equal-budget baseline: flag the same number of answers as Task 9, chosen by lowest combined confidence.
    budget = sum(1 for r in rows if r["flag_task9"])
    lowest = sorted(rows, key=lambda r: r["combined_confidence"])[:budget]
    lowest_ids = {r["answer_id"] for r in lowest}
    for r in rows:
        r["flag_lowest_confidence_same_budget"] = r["answer_id"] in lowest_ids
    summary = {
        "simulation": {"answers": n_answers, "seed": seed, "word_events": sim_totals},
        "task9_sensitivity_flagging": flagging_metrics(rows, "flag_task9"),
        "baseline_flag_any_low_confidence_word": flagging_metrics(rows, "flag_any_low_conf_word"),
        "baseline_flag_lowest_confidence_same_budget": flagging_metrics(rows, "flag_lowest_confidence_same_budget"),
        "flag_summary": summarize_flags(reports),
    }
    return summary, rows


# Extra rendered MCQ cases centered on the confirmed key (B) where ambiguity can change the grade.
EXTRA_MCQ_SUITE: list[dict[str, Any]] = [
    {"id": "key_01", "shadow": False, "angle": 0.0, "q1": ("B", "faint", [("B", "faint")]), "q2": (None, "multiple", [("B", "filled"), ("C", "filled")])},
    {"id": "key_02", "shadow": True, "angle": 3.0, "q1": ("C", "crossed", [("B", "crossed"), ("C", "filled")]), "q2": ("B", "crossed", [("A", "crossed"), ("B", "filled")])},
    {"id": "key_03", "shadow": False, "angle": -2.0, "q1": ("B", "ok", [("B", "ticked")]), "q2": ("B", "faint", [("B", "faint")])},
    {"id": "key_04", "shadow": True, "angle": 0.0, "q1": (None, "multiple", [("A", "ticked"), ("B", "ticked")]), "q2": ("D", "faint", [("D", "faint")])},
]


# Evaluate Task 9 on rendered MCQ sheets through Task 2 preprocessing, Task 4 detection, and Task 6 scoring.
def evaluate_mcq(config: UncertaintyConfig | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    import cv2
    from app.evaluation.eval04_mcq_accuracy import BALANCED_SUITE
    from app.pipeline.step02_preprocessing import AnonymizerStore, preprocess_exam_page
    from app.pipeline.step04_mcq_marks import (
        DEFAULT_OPTIONS,
        _crop_region,
        _load_bgr,
        _to_gray,
        analyze_option_mark,
        detect_mcq_mark,
        locate_mcq_options,
    )
    from scripts.generate_synthetic_sheets import apply_rotation, apply_shadow_and_noise, render_clean_sheet

    cfg = config or UncertaintyConfig()
    rows: list[dict[str, Any]] = []
    reports: list[UncertaintyReport] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store = AnonymizerStore(tmp_path / "mappings.json")
        for idx, item in enumerate([*BALANCED_SUITE, *EXTRA_MCQ_SUITE]):
            img, _ = render_clean_sheet(
                student_name=f"Student {idx + 1}",
                student_id=f"unc_{idx + 1:03d}",
                q1_spec={"marks": item["q1"][2]},
                q2_spec={"marks": item["q2"][2]},
                written_answers={"Q3": "Osmosis", "Q4": "Cell wall", "Q5": "Ribosome"},
                include_fiducials=True,
            )
            if item["angle"] != 0.0:
                img = apply_rotation(img, angle_deg=item["angle"])
            if item["shadow"]:
                img = apply_shadow_and_noise(img, seed=900 + idx)
            raw_path = tmp_path / f"{item['id']}.png"
            cv2.imwrite(str(raw_path), img)
            prep = preprocess_exam_page(
                image_path=raw_path,
                exam_id="bio-101-mid",
                page_id=item["id"],
                student_id=f"unc_{idx + 1:03d}",
                output_dir=tmp_path / "processed",
                mapping_store=store,
            )
            bgr = _load_bgr(prep.page.image_path)
            for region in prep.regions:
                if region.kind != "mcq" or region.question_id not in MCQ_QUESTIONS:
                    continue
                qid = region.question_id
                question = MCQ_QUESTIONS[qid]
                mark = detect_mcq_mark(bgr, region)
                crop, _, _ = _crop_region(bgr, region.bbox)
                gray = _to_gray(crop)
                circles, boxes = locate_mcq_options(bgr, region, options=DEFAULT_OPTIONS)
                analyses = [analyze_option_mark(gray, o, *circles[o], boxes[o]) for o in DEFAULT_OPTIONS]
                aid = f"{item['id']}_{qid}"
                result = grade_mcq_answer(question, mark, "bio-101-mid", prep.page.student_ref, aid)
                report = assess_answer(question, result, mcq_mark=mark, option_analyses=analyses, config=cfg)
                reports.append(report)
                expected, case, _ = item[qid.lower()]
                human = 2.0 if expected == question.mc_key.key else 0.0
                rows.append(
                    {
                        "answer_id": aid,
                        "expected": expected,
                        "expected_case": case,
                        "detected": mark.selected,
                        "detected_status": mark.status,
                        "mark_confidence": mark.confidence,
                        "human": human,
                        "model": result.total,
                        "error": abs(human - result.total) >= ERROR_TOLERANCE,
                        "flag_task9": report.flagged,
                        "flag_any_non_ok_status": mark.status != "ok" or mark.confidence < cfg.mark_conf_threshold,
                        "candidates": [o.reading for p in report.probes for o in p.outcomes],
                        "reasons": report.reasons,
                    }
                )
    ambiguous = [r for r in rows if r["flag_any_non_ok_status"]]
    depends = [r for r in ambiguous if "B" in r["candidates"] and len(r["candidates"]) > 1]
    summary = {
        "ambiguous_marks": {
            "answers": len(rows),
            "ambiguous_marks": len(ambiguous),
            "grade_depends_on_reading": len(depends),
            "flagged_by_task9": sum(1 for r in ambiguous if r["flag_task9"]),
            "ambiguous_but_grade_stable_not_flagged": sum(1 for r in ambiguous if not r["flag_task9"]),
            "task9_flags_match_dependence": all(r["flag_task9"] == (r in depends) for r in ambiguous),
        },
        "task9_sensitivity_flagging": flagging_metrics(rows, "flag_task9"),
        "baseline_flag_any_non_ok_mark": flagging_metrics(rows, "flag_any_non_ok_status"),
        "flag_summary": summarize_flags(reports),
    }
    return summary, rows


# Run both evaluations and write results/task09_uncertainty.json.
def run(output_path: Path | None = None, include_mcq: bool = True) -> dict[str, Any]:
    written_summary, written_rows = evaluate_written()
    report: dict[str, Any] = {
        "description": (
            "Task 9 uncertainty-aware grading. 'error' = model score differs from human score by >= 0.5 pts. "
            "'after flagging' assumes the professor corrects every flagged answer. Written answers use simulated "
            "HTR noise and a deterministic keyword grader as the regrader; MCQ uses rendered sheets through "
            "Tasks 2, 4, and 6."
        ),
        "written": written_summary,
    }
    if include_mcq:
        mcq_summary, mcq_rows = evaluate_mcq()
        report["mcq"] = mcq_summary
        report["mcq_cases"] = mcq_rows
    report["written_examples"] = [r for r in written_rows if r["flag_task9"]][:10]
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# Print the headline before/after numbers for each strategy.
def print_summary(report: dict[str, Any]) -> None:
    for section in ("written", "mcq"):
        if section not in report:
            continue
        print(f"== {section} ==")
        for name, m in report[section].items():
            if not isinstance(m, dict) or "error_rate_before_flagging" not in m:
                if name == "ambiguous_marks":
                    print(f"  {name}: {m}")
                continue
            print(
                f"  {name:48s} flag_rate={m['flag_rate']:.3f} err_before={m['error_rate_before_flagging']:.3f} "
                f"err_after={m['error_rate_after_flagging']:.3f} recall={m['error_recall']:.3f} "
                f"precision={m['flag_precision'] if m['flag_precision'] is None else round(m['flag_precision'], 3)} time_saved={m['review_time']['time_saved_ratio']:.3f}"
            )


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[3]
    out = run(output_path=repo / "results" / "task09_uncertainty.json")
    print_summary(out)
