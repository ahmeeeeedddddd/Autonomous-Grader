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
from app.db.models import JobRow  # noqa: E402
from app.db.session import build_engine, init_db, session_scope  # noqa: E402
from app.main import create_app  # noqa: E402
from app.pipeline import llm  # noqa: E402
from app.services import ollama_client  # noqa: E402
from app.services.fakes import build_fake_runtime  # noqa: E402
from app.services.ollama_client import OllamaClient, OllamaUnavailable, extract_json_dict  # noqa: E402

RUBRIC = "Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for water moves out of the cell, 1 pt for the cell shrinks."


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    from scripts.generate_synthetic_sheets import generate_dataset

    out = tmp_path_factory.mktemp("synth_fail")
    generate_dataset(out)
    return out


# Settings pointing at a fresh temporary storage folder.
def _settings(tmp_path, gt_dir):
    return dataclasses.replace(
        load_settings(),
        storage_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'db.sqlite').as_posix()}",
        fake_ground_truth_dirs=[gt_dir],
    )


# Upload one sheet, save the one-question rubric, return the exam id.
def _prepare(client, synth, sheet="synth_001"):
    payload = {"title": "T", "submissions": [{"studentId": 1, "fileNames": [f"{sheet}_p1.png"]}]}
    img = (synth / "images" / f"{sheet}_p1.png").read_bytes()
    exam_id = client.post("/api/v1/exams/upload", data={"payload": json.dumps(payload)},
                          files=[("files", (f"{sheet}_p1.png", img, "image/png"))]).json()["examId"]
    assert client.post(f"/api/v1/exams/{exam_id}/rubric", json={"rawCriteria": RUBRIC, "parsedRows": []}).status_code == 200
    return exam_id


# Poll a job until it finishes.
def _wait(client, job_id):
    for _ in range(600):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_extract_json_dict_handles_fences():
    assert extract_json_dict('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json_dict("[1, 2]")


def test_unreachable_ollama_is_reported_cleanly():
    client = OllamaClient("http://127.0.0.1:9", timeout=2)
    with pytest.raises(OllamaUnavailable):
        client.list_models()
    status = client.status("qwen2.5:3b")
    assert status["connected"] is False and status["error"]


def test_chat_json_resolves_model_at_call_time(monkeypatch):
    seen = {}

    def fake_chat(self, prompt, schema, model, **kwargs):
        seen["model"] = model
        return {"ok": True}

    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)
    ollama_client.set_model_resolver(lambda: "model-a")
    try:
        llm.chat_json("p", {"type": "object"})
        assert seen["model"] == "model-a"
        ollama_client.set_model_resolver(lambda: "model-b")
        llm.chat_json("p", {"type": "object"})
        assert seen["model"] == "model-b"
        llm.chat_json("p", {"type": "object"}, model="explicit")
        assert seen["model"] == "explicit"
    finally:
        ollama_client.set_model_resolver(None)


def test_grade_returns_503_when_model_is_down(tmp_path, synth):
    runtime = build_fake_runtime([synth / "ground_truth"])
    runtime.llm_available = lambda: False
    app = create_app(_settings(tmp_path, synth / "ground_truth"), runtime)
    with TestClient(app) as client:
        exam_id = _prepare(client, synth)
        res = client.post(f"/api/v1/exams/{exam_id}/grade")
        assert res.status_code == 503 and "Local model not running" in res.json()["detail"]


def test_model_outage_mid_job_fails_the_job(tmp_path, synth):
    runtime = build_fake_runtime([synth / "ground_truth"])

    def down(**kwargs):
        raise OllamaUnavailable("connection refused")

    runtime.llm_fn = lambda prompt, schema, **kw: down()
    app = create_app(_settings(tmp_path, synth / "ground_truth"), runtime)
    with TestClient(app) as client:
        exam_id = _prepare(client, synth)
        job = _wait(client, client.post(f"/api/v1/exams/{exam_id}/grade").json()["jobId"])
        assert job["status"] == "failed" and "Local model not running" in job["error"]
        students = client.get("/api/v1/students", params={"examId": exam_id}).json()
        assert students[0]["status"] != "grading"


def test_broken_answer_does_not_stop_the_job(tmp_path, synth):
    runtime = build_fake_runtime([synth / "ground_truth"])

    def broken(page, region, image, source_name):
        raise RuntimeError("scanner glitch")

    runtime.transcribe = broken
    app = create_app(_settings(tmp_path, synth / "ground_truth"), runtime)
    with TestClient(app) as client:
        exam_id = _prepare(client, synth)
        job = _wait(client, client.post(f"/api/v1/exams/{exam_id}/grade").json()["jobId"])
        assert job["status"] == "done"
        queue = client.get("/api/v1/review/queue", params={"examId": exam_id}).json()
        assert len(queue) == 1 and "scanner glitch" in queue[0]["transcript"]
        assert queue[0]["priority"] == 1


def test_restart_marks_running_jobs_failed(tmp_path, synth):
    settings = _settings(tmp_path, synth / "ground_truth")
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = build_engine(settings.database_url)
    init_db(engine)
    with session_scope(engine) as session:
        session.add(JobRow(id="job-stale", exam_id="exam-x", status="running", progress=40))
    engine.dispose()
    app = create_app(settings, build_fake_runtime([synth / "ground_truth"]))
    with TestClient(app) as client:
        job = client.get("/api/v1/jobs/job-stale").json()
        assert job["status"] == "failed" and "restarted" in job["error"]


def test_regrade_keeps_reviewed_answers(tmp_path, synth):
    app = create_app(_settings(tmp_path, synth / "ground_truth"), build_fake_runtime([synth / "ground_truth"]))
    with TestClient(app) as client:
        exam_id = _prepare(client, synth)
        _wait(client, client.post(f"/api/v1/exams/{exam_id}/grade").json()["jobId"])
        queue = client.get("/api/v1/review/queue", params={"examId": exam_id, "includeReviewed": "true"}).json()
        from app.db.models import AnswerRow
        from sqlmodel import Session, select

        with Session(app.state.ctx.engine) as session:
            row = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id)).first()
        detail = client.get(f"/api/v1/review/answers/{row.id}").json()
        scores = {c["id"]: c["possible"] for c in detail["criteria"]}
        assert client.post(f"/api/v1/review/answers/{row.id}/grade", json={"scores": scores}).status_code == 200
        job = _wait(client, client.post(f"/api/v1/exams/{exam_id}/grade").json()["jobId"])
        assert job["status"] == "done"
        after = client.get(f"/api/v1/review/answers/{row.id}").json()
        assert after["reviewed"] and {c["id"]: c["earned"] for c in after["criteria"]} == scores
        assert isinstance(queue, list)
