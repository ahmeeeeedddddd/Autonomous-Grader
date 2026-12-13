import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step01_schemas import BBox, Criterion, McqKey, McqMark, Question, Region
from app.pipeline.step02_preprocessing import A4_150DPI, AnonymizerStore, TEMPLATE_REGIONS, preprocess_exam_page
from app.pipeline.step04_mcq_marks import detect_mcq_mark, detect_page_mcq_marks
from app.pipeline.step06_grading import grade_mcq_answer
from app.pipeline.step08_evidence import highlight_mcq_evidence
from scripts.generate_synthetic_sheets import (
    apply_perspective_tilt,
    apply_rotation,
    apply_shadow_and_noise,
    render_clean_sheet,
)


def _template_mcq_regions(page_id: str = "p1") -> dict[str, Region]:
    w, h = A4_150DPI
    out: dict[str, Region] = {}
    for spec in TEMPLATE_REGIONS:
        if spec["kind"] != "mcq":
            continue
        out[spec["question_id"]] = Region(
            region_id=spec["region_id"],
            page_id=page_id,
            question_id=spec["question_id"],
            kind="mcq",
            bbox=BBox(
                x=round(spec["x"] / 100.0 * w, 2),
                y=round(spec["y"] / 100.0 * h, 2),
                w=round(spec["w"] / 100.0 * w, 2),
                h=round(spec["h"] / 100.0 * h, 2),
            ),
        )
    return out


def _render_mcq_pair(q1_marks, q2_marks):
    img, _ = render_clean_sheet(
        student_name="Test Student",
        student_id="2026999",
        q1_spec={"marks": q1_marks},
        q2_spec={"marks": q2_marks},
        written_answers={"Q3": "Osmosis", "Q4": "Support", "Q5": "Ribosomes"},
        include_fiducials=True,
    )
    return img, _template_mcq_regions()


def test_detect_ok_marks_filled_circled_and_ticked():
    img1, regs = _render_mcq_pair([("B", "filled")], [("D", "circled")])
    m1 = detect_mcq_mark(img1, regs["Q1"])
    m2 = detect_mcq_mark(img1, regs["Q2"])
    assert isinstance(m1, McqMark)
    assert m1.selected == "B" and m1.status == "ok" and m1.confidence >= 0.80
    assert m2.selected == "D" and m2.status == "ok" and m2.confidence >= 0.80
    assert set(m1.option_boxes.keys()) == {"A", "B", "C", "D"}

    img2, _ = _render_mcq_pair([("C", "ticked")], [("A", "ticked")])
    m3 = detect_mcq_mark(img2, regs["Q1"])
    m4 = detect_mcq_mark(img2, regs["Q2"])
    assert m3.selected == "C" and m3.status == "ok" and m3.confidence >= 0.80
    assert m4.selected == "A" and m4.status == "ok" and m4.confidence >= 0.80


def test_detect_crossed_out_mark_picks_remaining_option():
    img, regs = _render_mcq_pair(
        [("A", "crossed"), ("B", "filled")],
        [("C", "crossed"), ("D", "circled")],
    )
    m1 = detect_mcq_mark(img, regs["Q1"])
    m2 = detect_mcq_mark(img, regs["Q2"])
    assert m1.selected == "B" and m1.status == "crossed"
    assert m2.selected == "D" and m2.status == "crossed"

    # Crossed out with no replacement remains ambiguous (selected=None).
    img_only_crossed, _ = _render_mcq_pair([("B", "crossed")], [])
    m_none = detect_mcq_mark(img_only_crossed, regs["Q1"])
    assert m_none.selected is None and m_none.status == "crossed"
    assert m_none.confidence < 0.50


def test_detect_multiple_marks_returns_ambiguous():
    img, regs = _render_mcq_pair(
        [("A", "filled"), ("B", "filled")],
        [("B", "circled"), ("D", "circled")],
    )
    m1 = detect_mcq_mark(img, regs["Q1"])
    m2 = detect_mcq_mark(img, regs["Q2"])
    assert m1.selected is None and m1.status == "multiple" and m1.confidence < 0.55
    assert m2.selected is None and m2.status == "multiple" and m2.confidence < 0.55


def test_detect_faint_mark():
    img, regs = _render_mcq_pair([("D", "faint")], [("B", "faint")])
    m1 = detect_mcq_mark(img, regs["Q1"])
    m2 = detect_mcq_mark(img, regs["Q2"])
    assert m1.selected == "D" and m1.status == "faint" and 0.40 <= m1.confidence <= 0.72
    assert m2.selected == "B" and m2.status == "faint" and 0.40 <= m2.confidence <= 0.72


def test_detect_blank_unanswered():
    img, regs = _render_mcq_pair([], [])
    m1 = detect_mcq_mark(img, regs["Q1"])
    assert m1.selected is None and m1.status == "blank" and m1.confidence >= 0.75


def test_end_to_end_task2_to_task4_with_skew_and_shadow(tmp_path: Path):
    import cv2

    img, _ = _render_mcq_pair([("C", "crossed"), ("B", "filled")], [("B", "faint")])
    degraded = apply_shadow_and_noise(apply_rotation(apply_perspective_tilt(img, strength=0.045), angle_deg=6.0))
    raw_path = tmp_path / "degraded.png"
    cv2.imwrite(str(raw_path), degraded)

    store = AnonymizerStore(tmp_path / "mappings.json")
    prep = preprocess_exam_page(
        image_path=raw_path,
        exam_id="bio-101-mid",
        page_id="p1",
        student_id="2026555",
        output_dir=tmp_path / "processed",
        mapping_store=store,
    )
    marks = detect_page_mcq_marks(prep.page, prep.regions)
    by_q = {m.question_id: m for m in marks}
    assert by_q["Q1"].selected == "B" and by_q["Q1"].status == "crossed"
    assert by_q["Q2"].selected == "B" and by_q["Q2"].status == "faint"


def test_integration_with_step06_grading_and_step08_evidence():
    img, regs = _render_mcq_pair([("B", "filled")], [("A", "filled"), ("C", "filled")])
    m_ok = detect_mcq_mark(img, regs["Q1"])
    m_mult = detect_mcq_mark(img, regs["Q2"])

    q1 = Question(
        question_id="Q1",
        kind="mcq",
        text="Which organelle produces ATP?",
        topic="Organelles",
        criteria=[Criterion(criterion_id="q1_c1", question_id="Q1", label="Correct option B", points=2.0, topic="Organelles")],
        mc_key=McqKey(question_id="Q1", key="B", confirmed=True),
    )
    q2 = Question(
        question_id="Q2",
        kind="mcq",
        text="Which structure regulates cell entry/exit?",
        topic="Cell membrane",
        criteria=[Criterion(criterion_id="q2_c1", question_id="Q2", label="Correct option B", points=2.0, topic="Cell membrane")],
        mc_key=McqKey(question_id="Q2", key="B", confirmed=True),
    )

    res_ok = grade_mcq_answer(q1, m_ok, exam_id="bio-101-mid", student_ref="student_001", answer_id="a1")
    res_mult = grade_mcq_answer(q2, m_mult, exam_id="bio-101-mid", student_ref="student_001", answer_id="a2")
    assert res_ok.total == 2.0 and res_ok.graded is True
    assert res_mult.total == 0.0 and "multiple" in res_mult.transcript.lower()

    boxes_ok = highlight_mcq_evidence(res_ok, m_ok, A4_150DPI[0], A4_150DPI[1], region_bbox=regs["Q1"].bbox)
    boxes_mult = highlight_mcq_evidence(res_mult, m_mult, A4_150DPI[0], A4_150DPI[1], region_bbox=regs["Q2"].bbox)
    assert len(boxes_ok) == 1 and boxes_ok[0].kind == "earned"
    assert len(boxes_mult) == 1 and boxes_mult[0].kind == "missed"
