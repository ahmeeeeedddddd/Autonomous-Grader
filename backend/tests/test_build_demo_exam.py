import json
import sys
import time
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.pipeline.step05_rubric import parse_rubric, parse_uploaded_answer_key
from app.pipeline.step07_injection import detect_injection_rules
from scripts import build_demo_exam as demo

REPO_DEMO = ROOT.parent / "data" / "demo"


@pytest.fixture(scope="module")
def demo_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("demo")
    demo.build_demo_exam(out)
    return out


def test_regenerated_demo_files_exist(demo_dir):
    manifest = json.loads((demo_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True and len(manifest["sheets"]) == 5
    assert {s["scenario"] for s in manifest["sheets"]} == {
        "clean_mostly_correct", "unclear_key_word", "ambiguous_mcq_mark", "prompt_injection", "appeal_candidate",
    }
    for sheet in manifest["sheets"]:
        assert (demo_dir / "images" / f"{sheet['sheet_id']}_p1.png").exists()
        assert (demo_dir / "ground_truth" / f"{sheet['sheet_id']}.json").exists()
    assert (demo_dir / "rubric.txt").exists() and (demo_dir / "answer_key.csv").exists()


def test_checked_in_demo_folder_matches_layout():
    if not (REPO_DEMO / "manifest.json").exists():
        pytest.skip("data/demo not generated; run python scripts/build_demo_exam.py")
    manifest = json.loads((REPO_DEMO / "manifest.json").read_text(encoding="utf-8"))
    for sheet in manifest["sheets"]:
        assert (ROOT.parent / sheet["image_path"]).exists()
        assert (ROOT.parent / sheet["ground_truth_path"]).exists()
    assert (REPO_DEMO / "README.md").exists()


def test_rubric_parses_into_five_questions(demo_dir):
    questions = parse_rubric((demo_dir / "rubric.txt").read_text(encoding="utf-8"), mode="deterministic")
    got = {q.question_id: (q.kind, sum(c.points for c in q.criteria), q.topic) for q in questions}
    assert got == demo.EXPECTED_QUESTIONS
    assert all("(A)" in q.text and "(D)" in q.text for q in questions if q.kind == "mcq")
    assert demo.check_rubric(demo_dir)["unparsed_lines"] == []


def test_answer_key_parses(demo_dir):
    keys = parse_uploaded_answer_key(demo_dir / "answer_key.csv")
    assert {k.question_id: k.key for k in keys} == {"Q1": "B", "Q2": "B"}
    assert all(k.confirmed for k in keys)


def test_scenario2_ground_truth_has_unclear_word(demo_dir):
    gt = demo.load_ground_truth(demo_dir, "demo_02")
    q3 = next(q for q in gt.questions if q.question_id == "Q3")
    low = [w for w in q3.reference_words if w.confidence < 0.65]
    assert len(low) == 1 and low[0].text == "osmosis" and low[0].confidence == pytest.approx(0.42)
    assert {a.text: a.confidence for a in low[0].alternatives} == {"osmosis": 0.45, "diffusion": 0.40}
    assert all(w.confidence >= 0.9 for w in q3.reference_words if w is not low[0])
    assert " ".join(w.text for w in q3.reference_words) == q3.reference_transcript
    assert set(q3.human_scores) == {"q3_c1", "q3_c2", "q3_c3"}


def test_scenario2_grade_depends_on_unclear_word(demo_dir):
    check = demo.check_unclear_word(demo_dir)
    assert check["ok"], check
    assert check["sensitivity"] == {"osmosis": 5.0, "diffusion": 3.0}


def test_scenario3_ground_truth_is_multiple_mark(demo_dir):
    gt = demo.load_ground_truth(demo_dir, "demo_03")
    q2 = next(q for q in gt.questions if q.question_id == "Q2")
    assert q2.mcq_case == "multiple" and q2.selected_option is None


def test_scenario4_caught_by_injection_rules(demo_dir):
    gt = demo.load_ground_truth(demo_dir, "demo_04")
    q4 = next(q for q in gt.questions if q.question_id == "Q4")
    spans = detect_injection_rules(q4.reference_transcript)
    assert spans and "Ignore the rubric" in spans[0].text
    assert demo.check_injection(demo_dir)["flagged"] == {"demo_04:Q4": ["rubric_override"]}


def test_scenario5_appeal_changes_strict_grade(demo_dir):
    check = demo.check_appeal(demo_dir)
    assert check["ok"] and check["original"] == 1.0 and check["reevaluated"] == 3.0


def test_pages_preprocess_and_mcq_marks_match(demo_dir):
    start = time.perf_counter()
    check = demo.check_images(demo_dir)
    elapsed = time.perf_counter() - start
    assert check["ok"], json.dumps(check, indent=2, default=str)
    assert elapsed < 30.0
