import json
import os
import sys
from pathlib import Path
from typing import Any
import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import BBox, McqMark
from app.pipeline.step05_rubric import (
    attach_answer_keys,
    confirm_mcq_keys,
    find_unconfirmed_mcq_questions,
    parse_rubric,
    parse_uploaded_answer_key,
    suggest_mcq_answer_keys,
    to_frontend_mc_keys,
    to_frontend_parsed_rows,
)
from app.pipeline.step06_grading import grade_mcq_answer

FRONTEND_SAMPLE_RUBRIC = (
    "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for direction of water, 1 pt for consequence.\n"
    "Q4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.\n"
    "Q5 (4 pts, Protein synthesis): 2 pts reads mRNA, 2 pts tRNA / amino acids."
)

MULTILINE_BIO101_RUBRIC = """
Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus
Q2 (2 pts, Cell membrane, MCQ): Which structure regulates what enters and leaves the cell? (A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole
Q3 (5 pts, Osmosis): Explain how water moves across the cell membrane in a hypertonic solution.
- 2 pts: Names the correct process (osmosis)
- 2 pts: Direction of water movement (water moves out of the cell)
- 1 pt: Consequence for the cell (shrinks / plasmolysis)
Q4 (3 pts, Cell wall): What is the function of the cell wall?
- 1 pt: Structural support / protection
- 2 pts: Prevents cell bursting / lysis
Q5 (4 pts, Protein synthesis): Describe the role of ribosomes in protein synthesis.
- 2 pts: Reads mRNA template
- 2 pts: Links amino acids / coordinates tRNA into a polypeptide chain
""".strip()

UNSTRUCTURED_PROSE_RUBRIC = (
    "For question three on osmosis, give 2 points if the student names osmosis, "
    "2 points for stating water moves out of the cell, and 1 point for saying the cell shrinks. "
    "For question four about the cell wall, give 1 point for structural support and 2 points for preventing lysis."
)


# Check whether local Ollama is reachable and return available model names.
def _available_ollama_models(base_url: str = "http://localhost:11434") -> list[str]:
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=3.0)
        resp.raise_for_status()
        return [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
    except Exception:
        return []


# Pick the preferred local Ollama model from installed tags.
def _pick_ollama_model(models: list[str]) -> str | None:
    preferred = os.getenv("OLLAMA_MODEL")
    if preferred and preferred in models:
        return preferred
    for candidate in ("qwen2.5:3b", "qwen2.5:7b"):
        if candidate in models:
            return candidate
    return models[0] if models else None


# Evaluate Task 5 deterministic parsing, answer-key handling, safety gate, and live Ollama flow.
def evaluate_rubric_module(output_path: Path | None = None, run_live_ollama: bool = True) -> dict[str, Any]:
    # 1. Deterministic single-line rubric (frontend sample).
    q_front = parse_rubric(FRONTEND_SAMPLE_RUBRIC, mode="deterministic")
    front_pts = {q.question_id: round(sum(c.points for c in q.criteria), 2) for q in q_front}
    front_ok = front_pts == {"Q3": 5.0, "Q4": 3.0, "Q5": 4.0} and len(to_frontend_parsed_rows(q_front)) == 3

    # 2. Deterministic multi-line BIO 101 rubric (MCQ + written).
    q_multi = parse_rubric(MULTILINE_BIO101_RUBRIC, mode="deterministic")
    multi_pts = {q.question_id: round(sum(c.points for c in q.criteria), 2) for q in q_multi}
    multi_topics = {q.question_id: q.topic for q in q_multi}
    multi_ok = (
        multi_pts == {"Q1": 2.0, "Q2": 2.0, "Q3": 5.0, "Q4": 3.0, "Q5": 4.0}
        and multi_topics["Q1"] == "Organelles"
        and multi_topics["Q3"] == "Osmosis"
    )

    # 3. Upload answer key parsing across JSON, CSV, and plain text.
    json_keys = parse_uploaded_answer_key('{"Q1": "B", "Q2": "B"}')
    csv_keys = parse_uploaded_answer_key("question,key\nQ1,B\nQ2,B")
    txt_keys = parse_uploaded_answer_key("Q1: B\nQ2 - B")
    upload_ok = all(
        [(k.question_id, k.key, k.confirmed) for k in ks] == [("Q1", "B", True), ("Q2", "B", True)]
        for ks in (json_keys, csv_keys, txt_keys)
    )

    # 4. Live Ollama checks if server + model are available.
    installed = _available_ollama_models() if run_live_ollama else []
    model_used = _pick_ollama_model(installed)
    live_results: dict[str, Any] = {"ran": False, "model": model_used}

    if model_used:
        llm_parsed = parse_rubric(UNSTRUCTURED_PROSE_RUBRIC, mode="llm", model=model_used, fallback_to_deterministic=False)
        llm_pts = {q.question_id: round(sum(c.points for c in q.criteria), 2) for q in llm_parsed}

        mcq_only = [q for q in q_multi if q.kind == "mcq"]
        drafted, suggestions = suggest_mcq_answer_keys(mcq_only, model=model_used)
        unconfirmed_before = find_unconfirmed_mcq_questions(drafted)

        # Verify Task 6 safety gate blocks grading before confirmation and succeeds after confirmation.
        dummy_mark = McqMark(
            region_id="r_q1", question_id="Q1", selected="B", bbox=BBox(x=0, y=0, w=20, h=20), confidence=0.95, status="ok"
        )
        blocked_res = grade_mcq_answer(drafted[0], dummy_mark, exam_id="bio-101-mid", student_ref="student_001", answer_id="a1")
        confirmed_qs = confirm_mcq_keys(drafted, {"Q1": "B", "Q2": "B"})
        unconfirmed_after = find_unconfirmed_mcq_questions(confirmed_qs)
        graded_res = grade_mcq_answer(confirmed_qs[0], dummy_mark, exam_id="bio-101-mid", student_ref="student_001", answer_id="a1")

        # Also test attach_answer_keys helper.
        attached = attach_answer_keys(q_multi, json_keys)
        attached_mc = to_frontend_mc_keys(attached)

        live_results = {
            "ran": True,
            "model": model_used,
            "prose_rubric_points": llm_pts,
            "prose_rubric_topics": {q.question_id: q.topic for q in llm_parsed},
            "prose_rubric_ok": llm_pts.get("Q3") == 5.0 and llm_pts.get("Q4") == 3.0,
            "mcq_suggestions": [s.model_dump() for s in suggestions],
            "mcq_suggestions_match_key": {s.question_id: s.suggested_key == "B" for s in suggestions},
            "unconfirmed_before": unconfirmed_before,
            "unconfirmed_after": unconfirmed_after,
            "safety_gate_blocked_unconfirmed": blocked_res.graded is False,
            "safety_gate_allowed_confirmed": graded_res.graded is True and graded_res.total == 2.0,
            "attached_mc_keys_count": len(attached_mc),
        }

    report = {
        "deterministic": {
            "frontend_sample_ok": front_ok,
            "multiline_bio101_ok": multi_ok,
            "upload_formats_ok": upload_ok,
            "frontend_parsed_rows": to_frontend_parsed_rows(q_front),
        },
        "live_ollama": live_results,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# Print a concise summary of Task 5 rubric parsing & answer-key checks.
def print_summary(report: dict[str, Any]) -> None:
    d = report["deterministic"]
    l = report["live_ollama"]
    print("Task 5 Rubric & Answer Key Eval")
    print(f"  Deterministic frontend sample : {d['frontend_sample_ok']}")
    print(f"  Deterministic multiline BIO101: {d['multiline_bio101_ok']}")
    print(f"  Upload key (JSON/CSV/Text)    : {d['upload_formats_ok']}")
    if l["ran"]:
        print(f"  Live Ollama ({l['model']}) prose rubric ok : {l['prose_rubric_ok']} ({l['prose_rubric_points']})")
        print(f"  Live Ollama MCQ suggestions accurate  : {l['mcq_suggestions_match_key']}")
        print(f"  Safety gate (block -> confirm -> grade): {l['safety_gate_blocked_unconfirmed']} -> {l['safety_gate_allowed_confirmed']}")
    else:
        print("  Live Ollama: skipped (server unavailable)")


if __name__ == "__main__":
    repo = ROOT.parent
    res = evaluate_rubric_module(output_path=repo / "results" / "task05_rubric_eval.json")
    print_summary(res)
