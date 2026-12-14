import dataclasses
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.fakes import build_fake_runtime  # noqa: E402

RUBRIC = """Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus
Q2 (2 pts, Cell membrane, MCQ): Which structure regulates what enters and leaves the cell? (A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole
Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for water moves out of the cell, 1 pt for the cell shrinks.
Q4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.
Q5 (4 pts, Protein synthesis): 2 pts reads mRNA, 2 pts links amino acids."""
SHEETS = ["synth_001", "synth_003", "synth_010"]


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    from scripts.generate_synthetic_sheets import generate_dataset

    out = tmp_path_factory.mktemp("synth")
    generate_dataset(out)
    return out


@pytest.fixture(scope="module")
def client(synth, tmp_path_factory):
    storage = tmp_path_factory.mktemp("storage")
    settings = dataclasses.replace(
        load_settings(),
        storage_dir=storage,
        database_url=f"sqlite:///{(storage / 'test.db').as_posix()}",
        fake_models=True,
        fake_ground_truth_dirs=[synth / "ground_truth"],
    )
    app = create_app(settings, build_fake_runtime([synth / "ground_truth"]))
    with TestClient(app) as test_client:
        test_client.app_state = app.state
        yield test_client


# Upload the three synthetic sheets as three students (multipart) and return the response body.
def _upload(client, synth):
    payload = {
        "title": "BIO 101 Midterm",
        "course": "BIO 101",
        "submissions": [
            {"studentId": i + 1, "fileNames": [f"{s}_p1.png"], "name": f"Real Name {i + 1}"}
            for i, s in enumerate(SHEETS)
        ],
    }
    files = [("files", (f"{s}_p1.png", (synth / "images" / f"{s}_p1.png").read_bytes(), "image/png")) for s in SHEETS]
    res = client.post("/api/v1/exams/upload", data={"payload": json.dumps(payload)}, files=files)
    assert res.status_code == 201, res.text
    return res.json()


# Poll a job until it leaves queued/running.
def _wait(client, job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


@pytest.fixture(scope="module")
def graded(client, synth):
    body = _upload(client, synth)
    exam_id = body["examId"]
    parsed = client.post("/api/v1/rubric/parse", json={"rawCriteria": RUBRIC}).json()
    keys = [{"q": "Q1", "key": "B", "confirmed": True}, {"q": "Q2", "key": "B", "confirmed": True}]
    res = client.post(f"/api/v1/exams/{exam_id}/rubric",
                      json={"examId": exam_id, "rawCriteria": RUBRIC, "parsedRows": parsed["parsedRows"], "mcKeys": keys})
    assert res.status_code == 200, res.text
    start = client.post(f"/api/v1/exams/{exam_id}/grade")
    assert start.status_code == 202, start.text
    job = _wait(client, start.json()["jobId"])
    assert job["status"] == "done", job
    return {"exam_id": exam_id, "upload": body, "parsed": parsed}


def test_health_and_empty_lists(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert isinstance(client.get("/api/v1/exams").json(), list)
    assert client.get("/api/v1/exams/nope").status_code == 404


def test_upload_reports_quality_and_hides_names(graded, client):
    pages = graded["upload"]["pages"]
    assert len(pages) == 3
    blurry = next(p for p in pages if p["fileName"] == "synth_010_p1.png")
    assert blurry["qualityOk"] is False and blurry["warnings"]
    students = client.get("/api/v1/students", params={"examId": graded["exam_id"]}).json()
    assert [s["code"] for s in students] == ["Student 001", "Student 002", "Student 003"]
    assert students[0]["name"] == "Real Name 1"
    assert all(s["possible"] == 16 for s in students)


def test_rubric_parse_preview(graded):
    parsed = graded["parsed"]
    assert [r["q"] for r in parsed["parsedRows"]] == ["Q3", "Q4", "Q5"]
    assert [m["q"] for m in parsed["mcQuestions"]] == ["Q1", "Q2"]


def test_grading_results_and_invariants(graded, client):
    exam_id = graded["exam_id"]
    exam = client.get(f"/api/v1/exams/{exam_id}").json()
    assert exam["students"] == 3 and exam["graded"] == 3 and exam["maxScore"] == 16
    queue = client.get("/api/v1/review/queue", params={"examId": exam_id, "includeReviewed": "true"}).json()
    priorities = sorted(a["priority"] for a in queue if a["priority"] > 0)
    assert priorities == list(range(1, len(priorities) + 1))
    from app.db.models import AnswerRow
    from sqlmodel import Session, select

    ctx = client.app_state.ctx
    with Session(ctx.engine) as session:
        rows = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id)).all()
    assert len(rows) == 15
    for row in rows:
        detail = client.get(f"/api/v1/review/answers/{row.id}").json()
        total = sum(c["earned"] for c in detail["criteria"])
        assert abs(total - row.result["total"]) < 1e-6
        for c in detail["criteria"]:
            assert 0 <= c["earned"] <= c["possible"]
        for b in detail["boxes"]:
            assert 0 <= b["x"] <= 100 and 0 <= b["y"] <= 100 and b["x"] + b["w"] <= 100.01
        assert detail["type"] in ("written", "mc")
        assert "Real Name" not in json.dumps(detail)
        assert detail["pageImageUrl"].startswith("/api/v1/pages/")


def test_page_image_is_masked_copy(graded, client):
    detail = client.get("/api/v1/review/queue", params={"examId": graded["exam_id"], "includeReviewed": "true"}).json()
    answers = detail or []
    from app.db.models import PageRow
    from sqlmodel import Session, select

    with Session(client.app_state.ctx.engine) as session:
        page = session.exec(select(PageRow).where(PageRow.exam_id == graded["exam_id"])).first()
    res = client.get(f"/api/v1/pages/{page.id}/image")
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    assert Path(page.masked_path).read_bytes() == res.content
    assert Path(page.original_path).read_bytes() != res.content
    assert client.get("/api/v1/pages/nope/image").status_code == 404
    assert isinstance(answers, list)


def test_override_feeds_corrections_and_leaves_queue(graded, client):
    exam_id = graded["exam_id"]
    queue = client.get("/api/v1/review/queue", params={"examId": exam_id, "includeReviewed": "true"}).json()
    written = [a for a in queue if a["type"] == "written"] or queue
    from app.db.models import AnswerRow
    from sqlmodel import Session, select

    with Session(client.app_state.ctx.engine) as session:
        row = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id, AnswerRow.kind == "written")).first()
    detail = client.get(f"/api/v1/review/answers/{row.id}").json()
    crit = detail["criteria"][0]
    new_value = 0.0 if crit["earned"] > 0 else crit["possible"]
    res = client.post(f"/api/v1/review/answers/{row.id}/grade",
                      json={"answerId": row.id, "scores": {crit["id"]: new_value}, "comment": "check"})
    assert res.status_code == 200, res.text
    after = client.get(f"/api/v1/review/answers/{row.id}").json()
    assert after["reviewed"] is True and after["criteria"][0]["earned"] == new_value
    stats = client.get("/api/v1/corrections/stats", params={"examId": exam_id}).json()
    assert stats["total"] >= 1 and stats["byQuestion"]
    bad = client.post(f"/api/v1/review/answers/{row.id}/grade", json={"scores": {crit["id"]: 99}})
    assert bad.status_code == 422
    assert client.post(f"/api/v1/review/answers/{row.id}/grade", json={"scores": {"zz": 1}}).status_code == 422
    nxt = client.get("/api/v1/review/next-suggested", params={"examId": exam_id}).json()
    assert nxt["answerId"] != row.id and nxt["reason"]
    assert isinstance(written, list)


def test_appeal_flow(graded, client):
    exam_id = graded["exam_id"]
    from app.db.models import AnswerRow
    from sqlmodel import Session, select

    with Session(client.app_state.ctx.engine) as session:
        row = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id, AnswerRow.kind == "written",
                                                   AnswerRow.reviewed == False)).first()  # noqa: E712
    created = client.post("/api/v1/appeals", json={"answerId": row.id, "reason": "I named the process."})
    assert created.status_code == 201, created.text
    appeal = created.json()
    assert appeal["status"] == "open"
    assert client.post("/api/v1/appeals", json={"answerId": row.id, "reason": "again"}).status_code == 409
    assert client.post(f"/api/v1/appeals/{appeal['id']}/decision", json={"accept": True}).status_code == 409
    re = client.post(f"/api/v1/appeals/{appeal['id']}/reevaluate")
    assert re.status_code == 200, re.text
    body = re.json()
    assert body["status"] in ("stable", "changed") and isinstance(body["comparison"], list)
    decided = client.post(f"/api/v1/appeals/{appeal['id']}/decision", json={"accept": False, "comment": "no"})
    assert decided.status_code == 200 and decided.json()["decision"] == "rejected"
    listed = client.get("/api/v1/appeals").json()
    assert any(a["id"] == appeal["id"] for a in listed)
    assert client.get("/api/v1/appeals/nope").status_code == 404


def test_analytics_and_exports(graded, client):
    exam_id = graded["exam_id"]
    data = client.get("/api/v1/analytics", params={"examId": exam_id}).json()
    assert set(data) == {"topics", "misconceptions", "mcWrong", "summary"} and data["topics"]
    for fmt, media in (("html", "text/html"), ("json", "application/json"), ("csv", "application/zip")):
        res = client.get("/api/v1/analytics/export", params={"examId": exam_id, "format": fmt})
        assert res.status_code == 200 and res.headers["content-type"].startswith(media)
        assert "attachment" in res.headers["content-disposition"]
    assert client.get("/api/v1/analytics/export", params={"examId": exam_id, "format": "pdf"}).status_code == 400


def test_settings(client):
    assert client.get("/api/v1/settings/models").json() == ["fake-keyword-grader"]
    assert client.put("/api/v1/settings", json={"model": "nope"}).status_code == 422
    res = client.put("/api/v1/settings", json={"anonymous": False})
    assert res.json() == {"model": "fake-keyword-grader", "anonymous": False}
    status = client.get("/api/v1/settings/ollama/status").json()
    assert status["connected"] and status["modelAvailable"]


def test_grade_guards(client, synth):
    body = _upload(client, synth)
    exam_id = body["examId"]
    assert client.post(f"/api/v1/exams/{exam_id}/grade").status_code == 409  # no rubric
    client.post(f"/api/v1/exams/{exam_id}/rubric",
                json={"rawCriteria": RUBRIC, "parsedRows": [], "mcKeys": [{"q": "Q1", "key": "B", "confirmed": False}]})
    res = client.post(f"/api/v1/exams/{exam_id}/grade")
    assert res.status_code == 409 and "Q1" in res.json()["detail"]
    assert client.get(f"/api/v1/exams/{exam_id}/jobs/latest").status_code == 404
    assert client.get("/api/v1/jobs/nope").status_code == 404


def test_upload_errors(client, synth):
    payload = {"title": "x", "submissions": [{"studentId": 1, "fileNames": ["missing.png"]}]}
    img = (synth / "images" / "synth_001_p1.png").read_bytes()
    res = client.post("/api/v1/exams/upload", data={"payload": json.dumps(payload)},
                      files=[("files", ("other.png", img, "image/png"))])
    assert res.status_code == 400 and "missing.png" in res.json()["detail"]
    payload["submissions"][0]["fileNames"] = ["bad.png"]
    res = client.post("/api/v1/exams/upload", data={"payload": json.dumps(payload)},
                      files=[("files", ("bad.png", b"not an image", "image/png"))])
    assert res.status_code == 400
    res = client.post("/api/v1/exams/upload", data={"payload": "{"}, files=[("files", ("a.png", img, "image/png"))])
    assert res.status_code == 422
    assert client.post("/api/v1/exams/upload", json={"title": "Only metadata", "submissions": []}).status_code == 201


def test_answer_key_upload_and_suggest(client, synth):
    exam_id = _upload(client, synth)["examId"]
    res = client.post(f"/api/v1/exams/{exam_id}/answer-key/upload",
                      files={"file": ("key.csv", b"question,key\nQ1,B\nQ2,B\n", "text/csv")})
    assert res.status_code == 200, res.text
    assert res.json()["mcKeys"] == [{"q": "Q1", "key": "B", "confirmed": True}, {"q": "Q2", "key": "B", "confirmed": True}]
    bad = client.post(f"/api/v1/exams/{exam_id}/answer-key/upload", files={"file": ("k.txt", b"nothing here", "text/plain")})
    assert bad.status_code == 422
    sug = client.post(f"/api/v1/exams/{exam_id}/answer-key/suggest", json={"rawCriteria": RUBRIC}).json()
    assert {k["q"] for k in sug["mcKeys"]} == {"Q1", "Q2"} and not any(k["confirmed"] for k in sug["mcKeys"])
    assert sug["mcKeys"][0]["key"] == "B"
