import argparse
import json
import random
import re
import sys
import time
from pathlib import Path
from statistics import mean, pstdev
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import grade_agreement
from app.pipeline.step01_schemas import AnswerResult, Criterion, Question
from app.pipeline.step06_grading import grade_written_answer
from app.pipeline.step10_corrections import Correction, CorrectionsConfig, ReviewCandidate, correction_stats, grade_with_corrections, rank_for_review

EXAM_ID, N_STEPS, RANDOM_SEEDS, LEVELS = "bio-101-mid", [0, 5, 10, 20, 40], [0, 1, 2, 3, 4], ("full", "partial", "zero")
QUESTION = Question(
    question_id="Q3", kind="written", topic="Osmosis",
    text="Explain how water moves across the cell membrane in a hypertonic solution.",
    criteria=[
        Criterion(criterion_id="c1", question_id="Q3", label="Names the correct process (osmosis)", points=2.0, topic="Osmosis"),
        Criterion(criterion_id="c2", question_id="Q3", label="Direction of water movement (out of the cell)", points=2.0, topic="Osmosis"),
        Criterion(criterion_id="c3", question_id="Q3", label="Consequence for the cell (shrinks)", points=1.0, topic="Osmosis"),
    ],
)
POINTS = {c.criterion_id: c.points for c in QUESTION.criteria}
CRITERIA_ORDER, OPENERS = ("c2", "c1", "c3"), ["", "In a hypertonic solution", "Because the outside is more concentrated,", "Here"]
LEVEL_WEIGHTS, PROFESSOR_NOISE = {"c1": (0.45, 0.30, 0.25), "c2": (0.45, 0.30, 0.25), "c3": (0.50, 0.25, 0.25)}, 0.10
_ANSWER_RE = re.compile(r"<STUDENT_ANSWER>\n(.*?)\n</STUDENT_ANSWER>", re.S)

FRAGMENTS: dict[str, list[tuple[str, str, float, float]]] = {
    "c2": [
        ("water moves out of the cell", "full", 2.0, 2.0), ("water leaves the cell", "full", 2.0, 2.0), ("the cell loses water to the outside", "full", 2.0, 2.0),
        ("water moves toward the salty side", "partial", 0.5, 1.0), ("water goes to where there is more solute", "partial", 1.0, 1.5), ("water moves to the higher concentration", "partial", 1.5, 2.0),
        ("water moves into the cell", "zero", 0.0, 0.0), ("water enters the cell", "zero", 0.0, 0.0), ("the cell takes in water", "zero", 0.0, 0.0),
    ],
    "c1": [
        ("by osmosis", "full", 2.0, 2.0), ("through osmosis", "full", 2.0, 2.0), ("via osmosis across the semi-permeable membrane", "full", 2.0, 2.0),
        ("passing through the membrane on its own", "partial", 0.5, 0.0), ("through the membrane", "partial", 1.0, 0.0), ("by passive movement across the membrane", "partial", 1.5, 0.5),
        ("by diffusion", "zero", 0.0, 0.0), ("by active transport", "zero", 0.0, 0.0), ("using energy from ATP", "zero", 0.0, 0.0),
    ],
    "c3": [
        ("so the cell shrinks", "full", 1.0, 1.0), ("and the cell shrivels up (plasmolysis)", "full", 1.0, 1.0), ("making the cell shrink", "full", 1.0, 1.0),
        ("so the cell changes shape", "partial", 0.5, 1.0), ("and the cell gets a bit smaller", "partial", 0.5, 1.0), ("and the cell looks different", "partial", 0.5, 0.5),
        ("so the cell bursts", "zero", 0.0, 0.0), ("and the cell swells", "zero", 0.0, 0.0), ("and nothing happens to the cell", "zero", 0.0, 0.0),
    ],
}


def build_answers(n: int, seed: int = 10) -> list[dict[str, Any]]:
    rng, answers = random.Random(seed), []
    for i in range(1, n + 1):
        chosen = {}
        for cid in CRITERIA_ORDER:
            level = rng.choices(LEVELS, weights=LEVEL_WEIGHTS[cid])[0]
            chosen[cid] = rng.choice([f for f in FRAGMENTS[cid] if f[1] == level])
        opener = rng.choice(OPENERS)
        answers.append({
            "answer_id": f"student_{i:03d}_Q3", "student_ref": f"student_{i:03d}",
            "text": (f"{opener} " if opener else "") + " ".join(chosen[cid][0] for cid in CRITERIA_ORDER) + ".",
            "levels": {cid: chosen[cid][1] for cid in sorted(chosen)},
            "professor_style": {cid: chosen[cid][3] for cid in sorted(chosen)},
        })
    return answers


def professor_scores(answers: Sequence[dict[str, Any]], seed: int = 99) -> dict[str, dict[str, float]]:
    rng = random.Random(seed)
    return {
        a["answer_id"]: {
            cid: max(0.0, min(POINTS[cid], value + (rng.choice((-0.5, 0.5)) if rng.random() < PROFESSOR_NOISE else 0.0)))
            for cid, value in a["professor_style"].items()
        }
        for a in answers
    }


def fake_grader_llm(prompt: str, schema: dict, system_prompt: str = "", model: str | None = None, temperature: float = 0.0, seed: int | None = None, **_: Any) -> dict[str, Any]:
    blocks = _ANSWER_RE.findall(prompt)
    text = (blocks[-1] if blocks else "").lower()
    items = []
    for cid in sorted(FRAGMENTS):
        hits = sorted((f for f in FRAGMENTS[cid] if f[0].lower() in text), key=lambda f: -len(f[0]))
        earned, conf = (hits[0][2], 0.5 if hits[0][1] == "partial" else 0.9) if hits else (0.0, 0.6)
        items.append({"criterion_id": cid, "earned": earned, "justification": "fake fragment grader", "confidence": conf, "evidence_quotes": []})
    return {"scores": items}


def combined_confidence(result: AnswerResult) -> float:
    total = sum(s.possible for s in result.scores) or 1.0
    return round(sum(s.confidence * s.possible for s in result.scores) / total, 4)


def corrections_for(answer: dict[str, Any], raw: AnswerResult, truth: dict[str, float]) -> list[Correction]:
    return [Correction(answer_id=answer["answer_id"], question_id="Q3", criterion_id=s.criterion_id, model_earned=s.earned, professor_earned=truth[s.criterion_id], possible=s.possible, transcript=answer["text"]) for s in raw.scores]


def agreement(results: Sequence[AnswerResult], truth: dict[str, dict[str, float]]) -> dict[str, float]:
    total = grade_agreement([sum(truth[r.answer_id].values()) for r in results], [r.total for r in results], max_score=sum(POINTS.values()))
    pairs = [(truth[r.answer_id][s.criterion_id], s.earned) for r in results for s in r.scores]
    crit_exact = sum(1 for h, m in pairs if abs(h - m) < 1e-6) / len(pairs) if pairs else 0.0
    return {"exact_match": total["exact_match"], "mae": total["mae"], "qwk": total["qwk"], "criterion_exact_match": round(crit_exact, 4)}


def grade_test_set(test: Sequence[dict[str, Any]], corrections: Sequence[Correction], llm_fn: Callable[..., dict], config: CorrectionsConfig, model: str | None = None) -> list[AnswerResult]:
    return [grade_with_corrections(QUESTION, a["text"], EXAM_ID, a["student_ref"], a["answer_id"], corrections, llm_fn=llm_fn, model=model, config=config, seed=0) for a in test]


def review_order(strategy: str, pool: Sequence[dict[str, Any]], raw: dict[str, AnswerResult], truth: dict[str, dict[str, float]], steps: Sequence[int], config: CorrectionsConfig, seed: int) -> list[str]:
    if strategy == "random":
        ids = [a["answer_id"] for a in pool]
        random.Random(seed).shuffle(ids)
        return ids
    by_id, picked, corrections = {a["answer_id"]: a for a in pool}, [], []
    for target in sorted(set(steps)):
        need = min(target, len(pool)) - len(picked)
        if need <= 0:
            continue
        candidates = [
            ReviewCandidate(answer_id=a["answer_id"], question_id="Q3", transcript=a["text"], combined_confidence=combined_confidence(raw[a["answer_id"]]), flagged=combined_confidence(raw[a["answer_id"]]) < config.low_confidence)
            for a in pool if a["answer_id"] not in picked
        ]
        for r in rank_for_review(candidates, corrections, config=config, seed=seed)[:need]:
            picked.append(r.answer_id)
            corrections.extend(corrections_for(by_id[r.answer_id], raw[r.answer_id], truth[r.answer_id]))
    return picked


def curve_for_order(order: Sequence[str], pool_by_id: dict[str, dict[str, Any]], raw: dict[str, AnswerResult], truth: dict[str, dict[str, float]], test: Sequence[dict[str, Any]], steps: Sequence[int], llm_fn: Callable[..., dict], config: CorrectionsConfig, model: str | None = None) -> list[dict[str, Any]]:
    return [{"n": n, **agreement(grade_test_set(test, [c for aid in order[:n] for c in corrections_for(pool_by_id[aid], raw[aid], truth[aid])], llm_fn, config, model), truth)} for n in steps]


def average_curves(curves: Sequence[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out = []
    for i, first in enumerate(curves[0]):
        row: dict[str, Any] = {"n": first["n"]}
        for key in ("exact_match", "mae", "qwk", "criterion_exact_match"):
            vals = [c[i][key] for c in curves]
            row[key], row[f"{key}_std"] = round(mean(vals), 4), round(pstdev(vals), 4)
        out.append(row)
    return out


def run_experiment(llm_fn: Callable[..., dict], pool_size: int = 80, test_size: int = 80, steps: Sequence[int] = N_STEPS, seeds: Sequence[int] = RANDOM_SEEDS, config: CorrectionsConfig | None = None, model: str | None = None) -> dict[str, Any]:
    cfg, answers = config or CorrectionsConfig(), build_answers(pool_size + test_size)
    truth, pool, test = professor_scores(answers), answers[:pool_size], answers[pool_size:]
    pool_by_id = {a["answer_id"]: a for a in pool}
    raw = {a["answer_id"]: grade_written_answer(QUESTION, None, EXAM_ID, a["student_ref"], a["answer_id"], transcript_override=a["text"], llm_fn=llm_fn, model=model, seed=0) for a in pool}
    random_curves = [curve_for_order(review_order("random", pool, raw, truth, steps, cfg, s), pool_by_id, raw, truth, test, steps, llm_fn, cfg, model) for s in seeds]
    active_order = review_order("active", pool, raw, truth, steps, cfg, seed=0)
    active_curve = curve_for_order(active_order, pool_by_id, raw, truth, test, steps, llm_fn, cfg, model)
    final_corrections = [c for aid in active_order[:max(steps)] for c in corrections_for(pool_by_id[aid], raw[aid], truth[aid])]
    return {
        "random_order_mean": average_curves(random_curves), "active_learning": active_curve,
        "active_first_10_levels": [pool_by_id[aid]["levels"] for aid in active_order[:10]],
        "store_stats_after_active": correction_stats(final_corrections, cfg),
    }


def ollama_reachable() -> bool:
    try:
        import httpx
        from app.pipeline.llm import DEFAULT_OLLAMA_URL
        return httpx.get(f"{DEFAULT_OLLAMA_URL.rstrip('/')}/api/tags", timeout=2.0).status_code == 200
    except Exception:
        return False


def run(output_path: Path | None = None, live: bool = False) -> dict[str, Any]:
    cfg, start = CorrectionsConfig(), time.perf_counter()
    sim = run_experiment(fake_grader_llm, config=cfg)
    payload: dict[str, Any] = {
        "description": "Task 10 learning from professor corrections (synthetic 80-pool / 80-test benchmark with simulated professor style + 10% half-point noise).",
        "caveats": [
            "Model and professor disagree only on partial low-confidence answers, favouring uncertainty sampling.",
            "flagged mirrors combined_confidence < 0.6; c3 partial fragments share model score 0.5 with differing professor targets.",
            "Calibration preserves out-of-range scores monotonically rather than extrapolating a global offset.",
        ],
        "synthetic": True, "config": cfg.model_dump(), "n_steps": N_STEPS, "random_seeds": RANDOM_SEEDS, "pool_size": 80, "test_size": 80,
        "curve": {"calibration_random_order_mean": sim["random_order_mean"], "calibration_active_learning_order": sim["active_learning"]},
        "active_first_10_levels": sim["active_first_10_levels"], "store_stats_after_active": sim["store_stats_after_active"],
    }
    if live:
        if ollama_reachable():
            from app.pipeline.llm import chat_json
            live_res = run_experiment(chat_json, pool_size=20, test_size=15, steps=[0, 10], seeds=[0], config=cfg)
            payload["live_ollama"] = {"random_order": live_res["random_order_mean"], "active_learning": live_res["active_learning"]}
        else:
            payload["live_ollama"] = {"skipped": "Ollama not reachable"}
    payload["runtime_seconds"] = round(time.perf_counter() - start, 2)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Task 10 corrections evaluation (synthetic).")
    p.add_argument("--live", action="store_true")
    out = run(output_path=Path(__file__).resolve().parents[3] / "results" / "task10_corrections.json", live=p.parse_args().live)
    for r, a in zip(out["curve"]["calibration_random_order_mean"], out["curve"]["calibration_active_learning_order"]):
        print(f"N={r['n']:>2} | rnd exact={r['exact_match']:.3f} mae={r['mae']:.3f} | act exact={a['exact_match']:.3f} mae={a['mae']:.3f}")

