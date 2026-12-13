import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import AnswerResult, BBox, Criterion, CriterionScore, McqKey, McqMark, Question
from app.pipeline.step06_grading import grade_mcq_answer
from app.pipeline.step12_analytics import (
    AnalyticsConfig,
    compute_class_analytics,
    export_report,
    to_frontend_analytics,
)

EXAM_ID = "bio-101-mid"


# BIO-101 midterm questions matching data/exam_template and scripts/generate_synthetic_sheets.py.
def exam_questions() -> list[Question]:
    def crit(qid: str, cid: str, label: str, pts: float, topic: str) -> Criterion:
        return Criterion(criterion_id=cid, question_id=qid, label=label, points=pts, topic=topic)

    return [
        Question(
            question_id="Q1", kind="mcq", topic="Organelles",
            text="Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus",
            criteria=[crit("Q1", "q1_c1", "Correct option", 2.0, "Organelles")],
            mc_key=McqKey(question_id="Q1", key="B", confirmed=True),
        ),
        Question(
            question_id="Q2", kind="mcq", topic="Cell membrane",
            text="Which structure regulates what enters and leaves the cell? (A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole",
            criteria=[crit("Q2", "q2_c1", "Correct option", 2.0, "Cell membrane")],
            mc_key=McqKey(question_id="Q2", key="B", confirmed=True),
        ),
        Question(
            question_id="Q3", kind="written", topic="Osmosis",
            text="Explain how water moves across the cell membrane in a hypertonic solution.",
            criteria=[
                crit("Q3", "c1", "Names the correct process (osmosis)", 2.0, "Osmosis"),
                crit("Q3", "c2", "Direction of water movement (out of the cell)", 2.0, "Osmosis"),
                crit("Q3", "c3", "Consequence for the cell (shrinks)", 1.0, "Osmosis"),
            ],
        ),
        Question(
            question_id="Q4", kind="written", topic="Cell wall",
            text="What is the function of the cell wall?",
            criteria=[
                crit("Q4", "c1", "Structural support / rigidity", 2.0, "Cell wall"),
                crit("Q4", "c2", "Prevents bursting (lysis)", 1.0, "Cell wall"),
            ],
        ),
        Question(
            question_id="Q5", kind="written", topic="Protein synthesis",
            text="Describe the role of ribosomes in protein synthesis.",
            criteria=[
                crit("Q5", "c1", "Reads / translates mRNA", 2.0, "Protein synthesis"),
                crit("Q5", "c2", "Links amino acids via tRNA", 2.0, "Protein synthesis"),
            ],
        ),
    ]


# Answer pools per question: (group, earned-per-criterion, paraphrases). Groups other than "correct"/"noise" are planted misconceptions.
WRITTEN_POOLS: dict[str, list[tuple[str, dict[str, float], list[str]]]] = {
    "Q3": [
        ("correct", {"c1": 2, "c2": 2, "c3": 1}, [
            "Water moves out of the cell by osmosis and the cell shrinks.",
            "By osmosis water leaves the cell toward the salty side so the cell shrinks.",
            "Osmosis moves water out of the cell into the hypertonic solution causing plasmolysis and shrinking.",
            "The cell loses water by osmosis because outside has more solute, so it shrinks.",
        ]),
        ("diffusion", {"c1": 0, "c2": 2, "c3": 1}, [
            "Water moves out of the cell by diffusion and the cell shrinks.",
            "Diffusion of water out of the cell makes the cell shrink.",
            "The water diffuses out of the cell by simple diffusion so the cell shrinks.",
            "Water leaves the cell through diffusion, the cell gets smaller.",
        ]),
        ("inward", {"c1": 2, "c2": 0, "c3": 0}, [
            "Water moves into the cell by osmosis and the cell swells and bursts.",
            "By osmosis water enters the cell, so the cell swells up.",
            "Water flows into the cell by osmosis until the cell bursts.",
        ]),
        ("noise", {"c1": 0, "c2": 0, "c3": 0}, [
            "The mitochondria pump salt using ATP.",
            "Proteins carry the sugar across.",
            "Hypertonic means equal.",
        ]),
    ],
    "Q4": [
        ("correct", {"c1": 2, "c2": 1}, [
            "The cell wall gives structural support and rigidity and stops the cell bursting.",
            "It provides rigid support and prevents lysis when water enters.",
            "Supports the plant cell shape and prevents it from bursting.",
        ]),
        ("membrane", {"c1": 0, "c2": 0}, [
            "The cell wall controls what enters and leaves the cell.",
            "It regulates which substances enter or leave the cell like a gatekeeper.",
            "The cell wall decides what molecules can enter and leave.",
        ]),
        ("noise", {"c1": 0, "c2": 0}, [
            "Makes food by photosynthesis.",
            "Stores DNA.",
        ]),
    ],
    "Q5": [
        ("correct", {"c1": 2, "c2": 2}, [
            "Ribosomes read the mRNA and link amino acids brought by tRNA into a protein.",
            "They translate mRNA codons and tRNA delivers amino acids which are joined into a chain.",
            "Ribosomes translate mRNA, matching tRNA anticodons to add amino acids.",
        ]),
        ("no_trna", {"c1": 2, "c2": 0}, [
            "Ribosomes read the mRNA to make proteins.",
            "The ribosome reads mRNA and makes the protein.",
            "Ribosomes translate the mRNA message into proteins.",
        ]),
        ("atp", {"c1": 0, "c2": 0}, [
            "Ribosomes produce ATP energy for the cell.",
            "Ribosomes make energy (ATP) for protein synthesis.",
            "They produce ATP that powers the cell.",
        ]),
        ("noise", {"c1": 0, "c2": 0}, [
            "Ribosomes store water.",
            "They divide the cell.",
        ]),
    ],
}

# Group sampling weights per question (correct, misconceptions..., noise).
GROUP_WEIGHTS: dict[str, dict[str, float]] = {
    "Q3": {"correct": 0.35, "diffusion": 0.35, "inward": 0.20, "noise": 0.10},
    "Q4": {"correct": 0.65, "membrane": 0.25, "noise": 0.10},
    "Q5": {"correct": 0.40, "no_trna": 0.30, "atp": 0.20, "noise": 0.10},
}
MCQ_CHOICE_WEIGHTS: dict[str, dict[str | None, float]] = {
    "Q1": {"A": 0.10, "B": 0.55, "C": 0.30, "D": 0.03, None: 0.02},
    "Q2": {"A": 0.24, "B": 0.66, "C": 0.05, "D": 0.05},
}


# Generate a graded class with known planted misconceptions; returns results and the truth group per answer.
def build_synthetic_class(n_students: int = 40, seed: int = 12) -> tuple[list[Question], list[AnswerResult], dict[str, str]]:
    rng = random.Random(seed)
    questions = exam_questions()
    q_by_id = {q.question_id: q for q in questions}
    results: list[AnswerResult] = []
    truth: dict[str, str] = {}
    for s in range(1, n_students + 1):
        sref = f"student_{s:03d}"
        for qid, weights in MCQ_CHOICE_WEIGHTS.items():
            choice = rng.choices(list(weights), weights=list(weights.values()))[0]
            mark = McqMark(region_id=f"r_{qid}", question_id=qid, selected=choice, bbox=BBox(x=0, y=0, w=1, h=1),
                           confidence=0.95, status="ok" if choice else "blank")
            results.append(grade_mcq_answer(q_by_id[qid], mark, EXAM_ID, sref, f"{sref}_{qid}"))
        for qid, pool in WRITTEN_POOLS.items():
            weights = GROUP_WEIGHTS[qid]
            group_name = rng.choices(list(weights), weights=list(weights.values()))[0]
            _, earned, texts = next(p for p in pool if p[0] == group_name)
            text = rng.choice(texts)
            q = q_by_id[qid]
            scores = [
                CriterionScore(criterion_id=c.criterion_id, label=c.label, earned=float(earned[c.criterion_id]),
                               possible=c.points, justification="synthetic", confidence=0.9)
                for c in q.criteria
            ]
            aid = f"{sref}_{qid}"
            truth[aid] = f"{qid}:{group_name}"
            results.append(
                AnswerResult(answer_id=aid, exam_id=EXAM_ID, question_id=qid, student_ref=sref, kind="written",
                             transcript=text, scores=scores, total=sum(sc.earned for sc in scores),
                             possible=sum(c.points for c in q.criteria))
            )
    return questions, results, truth


# Match each planted misconception to its best cluster and compute precision/recall/F1.
def misconception_recovery(report_misconceptions: list[Any], truth: dict[str, str]) -> dict[str, Any]:
    planted = defaultdict(set)
    for aid, label in truth.items():
        if not label.endswith((":correct", ":noise")):
            planted[label].add(aid)
    per_group: dict[str, Any] = {}
    for label, members in sorted(planted.items()):
        best = {"f1": 0.0, "precision": 0.0, "recall": 0.0, "cluster": None}
        for m in report_misconceptions:
            got = set(m.answer_ids)
            tp = len(got & members)
            if not tp:
                continue
            p, r = tp / len(got), tp / len(members)
            f1 = 2 * p * r / (p + r)
            if f1 > best["f1"]:
                best = {"f1": round(f1, 4), "precision": round(p, 4), "recall": round(r, 4), "cluster": m.text}
        per_group[label] = {"planted_size": len(members), **best}
    f1s = [g["f1"] for g in per_group.values()]
    return {
        "planted_groups": len(per_group),
        "recovered_f1_ge_0_8": sum(1 for f in f1s if f >= 0.8),
        "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else 0.0,
        "groups": per_group,
    }


# Run the analytics evaluation, export the report bundle, and write results/task12_analytics.json.
def run(output_path: Path | None = None, export_dir: Path | None = None, n_students: int = 40, seed: int = 12) -> dict[str, Any]:
    questions, results, truth = build_synthetic_class(n_students, seed)
    start = time.perf_counter()
    report = compute_class_analytics(questions, results, exam_id=EXAM_ID, config=AnalyticsConfig())
    elapsed = time.perf_counter() - start

    # Independent check of topic scores straight from the planted points.
    expected: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    topic_of = {(q.question_id, c.criterion_id): c.topic for q in questions for c in q.criteria}
    for r in results:
        for s in r.scores:
            expected[topic_of[(r.question_id, s.criterion_id)]][0] += s.earned
            expected[topic_of[(r.question_id, s.criterion_id)]][1] += s.possible
    topic_errors = {t.topic: round(abs(t.score - 100 * expected[t.topic][0] / expected[t.topic][1]), 4) for t in report.topics}

    mcq_truth = Counter()
    for r in results:
        if r.kind == "mcq" and r.total == 0:
            mcq_truth[r.question_id] += 1

    payload = {
        "description": (
            "Task 12 class analytics on a synthetic 40-student BIO-101 class with planted misconceptions "
            "(Q3 diffusion vs osmosis, Q3 water moves inward, Q4 wall vs membrane, Q5 omits tRNA, Q5 ribosomes make ATP). "
            "Keyword labels only (no LLM)."
        ),
        "students": n_students,
        "answers": len(results),
        "runtime_seconds": round(elapsed, 3),
        "topic_score_max_abs_error": max(topic_errors.values()) if topic_errors else 0.0,
        "misconception_recovery": misconception_recovery(report.misconceptions, truth),
        "frontend_payload": to_frontend_analytics(report),
        "misconceptions": [m.model_dump(include={"question_id", "text", "pct", "count", "key_terms", "missed_criteria"}) for m in report.misconceptions],
    }
    if export_dir is not None:
        payload["exported_files"] = [p.as_posix() for p in export_report(report, export_dir)]
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[3]
    out = run(output_path=repo / "results" / "task12_analytics.json", export_dir=repo / "results" / "task12_analytics_report")
    rec = out["misconception_recovery"]
    print(f"topic score max abs error: {out['topic_score_max_abs_error']}")
    print(f"misconceptions recovered (F1>=0.8): {rec['recovered_f1_ge_0_8']}/{rec['planted_groups']}  macro F1={rec['macro_f1']}")
    for label, g in rec["groups"].items():
        print(f"  {label:14s} F1={g['f1']:.2f} P={g['precision']:.2f} R={g['recall']:.2f}  -> {g['cluster']}")
    print("summary:", out["frontend_payload"]["summary"])
    print("mcWrong:", out["frontend_payload"]["mcWrong"])
