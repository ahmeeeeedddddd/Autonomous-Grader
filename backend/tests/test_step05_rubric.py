import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import BBox, McqMark, Question, Word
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
from app.pipeline.step06_grading import grade_mcq_answer, grade_written_answer

FRONTEND_RUBRIC = (
    "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for direction of water, 1 pt for consequence.\n"
    "Q4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.\n"
    "Q5 (4 pts, Protein synthesis): 2 pts reads mRNA, 2 pts tRNA / amino acids."
)

MULTILINE_RUBRIC = """
Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus
Q3 (5 pts, Osmosis): Explain how water moves across the cell membrane.
- 2 pts: Names osmosis
- 2.5 pts: Water moves out of the cell
- 0.5 pt: Cell shrinks / plasmolysis
""".strip()


def test_parse_frontend_single_line_rubric_and_adapter():
    questions = parse_rubric(FRONTEND_RUBRIC, mode="deterministic")
    assert len(questions) == 3
    assert [q.question_id for q in questions] == ["Q3", "Q4", "Q5"]
    assert [q.topic for q in questions] == ["Osmosis", "Cell wall", "Protein synthesis"]
    assert sum(c.points for c in questions[0].criteria) == 5.0
    assert sum(c.points for c in questions[1].criteria) == 3.0
    assert sum(c.points for c in questions[2].criteria) == 4.0

    rows = to_frontend_parsed_rows(questions)
    assert rows[0]["q"] == "Q3"
    assert rows[0]["topic"] == "Osmosis"
    assert len(rows[0]["items"]) == 3
    assert rows[0]["items"][0][1] == 2.0


def test_parse_multiline_bullet_and_mcq_rubric():
    questions = parse_rubric(MULTILINE_RUBRIC, mode="deterministic")
    assert len(questions) == 2
    q1, q3 = questions
    assert q1.kind == "mcq" and q1.topic == "Organelles" and q1.criteria[0].points == 2.0
    assert q3.kind == "written" and q3.topic == "Osmosis"
    assert [c.points for c in q3.criteria] == [2.0, 2.5, 0.5]


def test_infer_missing_topic_tags():
    raw = (
        "Q3 (5 pts): 2 pts for naming osmosis, 2 pts for water moving out, 1 pt for cell shrinks.\n"
        "Q4 (3 pts): 1 pt structural support, 2 pts prevents bursting of cell wall."
    )
    questions = parse_rubric(raw, mode="deterministic")
    assert questions[0].topic == "Osmosis"
    assert all(c.topic == "Osmosis" for c in questions[0].criteria)
    assert questions[1].topic == "Cell wall"
    assert all(c.topic == "Cell wall" for c in questions[1].criteria)


def test_parse_rubric_llm_mode_and_fallback():
    calls = {"n": 0}

    def flaky_llm(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"bad": "payload"}
        return {
            "questions": [
                {
                    "question_id": "3",
                    "kind": "written",
                    "text": "Explain osmosis in a hypertonic solution.",
                    "topic": "",
                    "criteria": [
                        {"label": "Names osmosis", "points": 2},
                        {"label": "Water exits cell", "points": 3},
                    ],
                }
            ]
        }

    # Unstructured prose triggers LLM escalation in auto mode, retrying once on bad JSON.
    questions = parse_rubric("Please grade question 3 out of 5 for osmosis and water exit.", mode="auto", llm_fn=flaky_llm)
    assert calls["n"] == 2
    assert len(questions) == 1
    assert questions[0].question_id == "Q3"
    assert questions[0].topic == "Osmosis"
    assert sum(c.points for c in questions[0].criteria) == 5.0

    # When LLM errors on structured input in llm mode, fallback_to_deterministic recovers cleanly.
    def broken_llm(**kwargs):
        raise RuntimeError("Ollama offline")

    fallback_qs = parse_rubric(FRONTEND_RUBRIC, mode="llm", llm_fn=broken_llm, fallback_to_deterministic=True)
    assert len(fallback_qs) == 3


def test_upload_answer_keys_json_csv_text_and_validation(tmp_path: Path):
    k_json = parse_uploaded_answer_key('{"Q1": "b", "Q2": "B"}')
    k_csv = parse_uploaded_answer_key("question,key\n1,B\n2,C")
    key_file = tmp_path / "keys.txt"
    key_file.write_text("# answer key\nQ1: B\n2. D\n", encoding="utf-8")
    k_txt = parse_uploaded_answer_key(key_file)

    assert [(k.question_id, k.key, k.confirmed) for k in k_json] == [("Q1", "B", True), ("Q2", "B", True)]
    assert [(k.question_id, k.key) for k in k_csv] == [("Q1", "B"), ("Q2", "C")]
    assert [(k.question_id, k.key) for k in k_txt] == [("Q1", "B"), ("Q2", "D")]

    with pytest.raises(ValueError):
        parse_uploaded_answer_key("Q1: Z")


def test_ai_suggestion_safety_gate_and_professor_confirmation():
    q_mcq = parse_rubric(
        "Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus\n"
        "Q2 (2 pts, Cell membrane, MCQ): Regulates cell entry? (A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole",
        mode="deterministic",
    )

    def mock_suggest(prompt: str, **kwargs):
        if "Q1" in prompt:
            return {"key": "B", "confidence": 0.96, "rationale": "Mitochondria generate ATP."}
        return {"key": "D", "confidence": 0.65, "rationale": "Uncertain guess."}

    drafted, suggestions = suggest_mcq_answer_keys(q_mcq, llm_fn=mock_suggest)
    assert len(suggestions) == 2
    assert all(s.confirmed is False for s in suggestions)
    assert find_unconfirmed_mcq_questions(drafted) == ["Q1", "Q2"]

    mark_q1 = McqMark(
        region_id="r_q1", question_id="Q1", selected="B", bbox=BBox(x=10, y=10, w=20, h=20), confidence=0.95, status="ok"
    )
    # Task 6 must refuse grading before professor confirmation.
    blocked = grade_mcq_answer(drafted[0], mark_q1, exam_id="bio-101-mid", student_ref="student_001", answer_id="a1")
    assert blocked.graded is False and blocked.total == 0.0

    # Professor confirms Q1 suggestion and overrides Q2 from D -> B.
    confirmed = confirm_mcq_keys(drafted, {"Q1": True, "Q2": "B"})
    assert find_unconfirmed_mcq_questions(confirmed) == []
    assert to_frontend_mc_keys(confirmed) == [
        {"q": "Q1", "key": "B", "confirmed": True},
        {"q": "Q2", "key": "B", "confirmed": True},
    ]

    graded = grade_mcq_answer(confirmed[0], mark_q1, exam_id="bio-101-mid", student_ref="student_001", answer_id="a1")
    assert graded.graded is True and graded.total == 2.0


def test_integration_parsed_rubric_with_step06_written_grader():
    questions = parse_rubric(FRONTEND_RUBRIC, mode="deterministic")
    q3 = questions[0]
    attached = attach_answer_keys(questions, [])
    assert len(attached) == 3

    words = [
        Word(word_id="w1", region_id="r_q3", text="Osmosis", bbox=BBox(x=10, y=10, w=50, h=20), confidence=0.95),
        Word(word_id="w2", region_id="r_q3", text="moves", bbox=BBox(x=65, y=10, w=40, h=20), confidence=0.92),
        Word(word_id="w3", region_id="r_q3", text="water", bbox=BBox(x=110, y=10, w=40, h=20), confidence=0.93),
        Word(word_id="w4", region_id="r_q3", text="out", bbox=BBox(x=155, y=10, w=30, h=20), confidence=0.91),
    ]

    def mock_grade(**kwargs):
        return {
            "scores": [
                {"criterion_id": c.criterion_id, "earned": c.points, "justification": "Clear.", "confidence": 0.9, "evidence_quotes": ["Osmosis"]}
                for c in q3.criteria
            ]
        }

    result = grade_written_answer(q3, words, exam_id="bio-101-mid", student_ref="student_001", answer_id="a3", llm_fn=mock_grade)
    assert isinstance(result.total, float)
    assert result.total == 5.0 and result.possible == 5.0
