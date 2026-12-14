"""Task 15: end-to-end evaluation through the backend pipeline (offline fake vs --live Ollama+TrOCR)."""

import argparse
import dataclasses
import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.eval09_uncertainty import flagging_metrics  # noqa: E402
from app.evaluation.metrics import grade_agreement, mcq_accuracy  # noqa: E402
from app.pipeline.step01_schemas import GroundTruthSheet  # noqa: E402

REPO = ROOT.parent
DEFAULT_DIRS = [REPO / "data" / "demo", REPO / "data" / "synthetic"]
DEFAULT_RUBRIC = """Q1 (2 pts, Organelles, MCQ): Which organelle produces ATP? (A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus
Q2 (2 pts, Cell membrane, MCQ): Which structure regulates what enters and leaves the cell? (A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole
Q3 (5 pts, Osmosis): 2 pts for naming osmosis, 2 pts for water moves out of the cell, 1 pt for the cell shrinks.
Q4 (3 pts, Cell wall): 1 pt structural support, 2 pts prevents bursting.
Q5 (4 pts, Protein synthesis): 2 pts reads mRNA, 2 pts links amino acids."""
ANSWER_KEYS = [{"q": "Q1", "key": "B", "confirmed": True}, {"q": "Q2", "key": "B", "confirmed": True}]


def load_dataset(dirs: Sequence[Path]) -> list[tuple[GroundTruthSheet, Path, str]]:
    items: list[tuple[GroundTruthSheet, Path, str]] = []
    for base in dirs:
        gt_dir = base / "ground_truth"
        if not gt_dir.is_dir():
            continue
        for path in sorted(gt_dir.glob("*.json")):
            try:
                sheet = GroundTruthSheet.model_validate(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
            name = Path(sheet.image_path).name
            if (img := next((c for c in (base / "images" / name, REPO / sheet.image_path) if c.exists()), None)) is not None:
                items.append((sheet, img, base.name))
    return items


def human_total(question_scores: dict[str, float]) -> float | None:
    return round(sum(question_scores.values()), 2) if question_scores else None


def run_pipeline(items: list[tuple[GroundTruthSheet, Path, str]], live: bool, rubric: str, model: str | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from fastapi.testclient import TestClient
    from sqlmodel import Session, select
    from app.core.config import load_settings
    from app.db.models import AnswerRow, StudentRow
    from app.main import create_app
    from app.services.fakes import build_fake_runtime

    gt_dirs = sorted({str(img.parent.parent / "ground_truth") for _, img, _ in items})
    with tempfile.TemporaryDirectory() as tmp:
        settings = dataclasses.replace(load_settings(), storage_dir=Path(tmp), database_url=f"sqlite:///{(Path(tmp) / 'eval.db').as_posix()}", fake_models=not live)
        app = create_app(settings, None if live else build_fake_runtime([Path(d) for d in gt_dirs]))
        with TestClient(app) as client:
            if live and model:
                client.put("/api/v1/settings", json={"model": model})
            names = [f"{src}__{Path(img).name}" for _, img, src in items]
            payload = {"title": "Task 15 end-to-end evaluation", "submissions": [{"studentId": i + 1, "fileNames": [n]} for i, n in enumerate(names)]}
            files = [("files", (n, img.read_bytes(), "image/png")) for n, (_, img, _) in zip(names, items)]
            res = client.post("/api/v1/exams/upload", data={"payload": json.dumps(payload)}, files=files)
            res.raise_for_status()
            exam_id = res.json()["examId"]
            if not live:
                app.state.ctx.runtime.transcribe.sheets.update({n.lower(): s for n, (s, _, _) in zip(names, items)})
            client.post(f"/api/v1/exams/{exam_id}/rubric", json={"rawCriteria": rubric, "parsedRows": [], "mcKeys": ANSWER_KEYS}).raise_for_status()
            started = time.time()
            res = client.post(f"/api/v1/exams/{exam_id}/grade")
            if res.status_code != 202:
                raise RuntimeError(f"Could not start grading: {res.status_code} {res.text}")
            job_id = res.json()["jobId"]
            app.state.ctx.jobs.wait(job_id)
            elapsed = time.time() - started
            job = client.get(f"/api/v1/jobs/{job_id}").json()
            with Session(app.state.ctx.engine) as session:
                students = session.exec(select(StudentRow).where(StudentRow.exam_id == exam_id).order_by(StudentRow.seq)).all()
                answers = session.exec(select(AnswerRow).where(AnswerRow.exam_id == exam_id)).all()
            by_student = {s.id: idx for idx, s in enumerate(students)}
            rows = []
            for a in answers:
                sheet, _, source = items[by_student[a.student_id]]
                gt = next((q for q in sheet.questions if q.question_id == a.question_id), None)
                human = human_total(gt.human_scores) if gt else None
                model_total, mark = float(a.result.get("total", 0.0)), a.mcq_mark or {}
                rows.append({
                    "sheet_id": sheet.sheet_id, "source": source, "question_id": a.question_id, "kind": a.kind,
                    "model_total": model_total, "possible": float(a.result.get("possible", 0.0)), "human_total": human,
                    "error": (abs(model_total - human) >= 0.5) if human is not None else None,
                    "flagged": bool(a.flagged), "reasons": (a.uncertainty or {}).get("reasons", []), "pipeline_error": a.error,
                    "mcq_selected": mark.get("selected"), "mcq_status": mark.get("status"),
                    "gt_selected": gt.selected_option if gt else None, "gt_case": gt.mcq_case if gt else None,
                })
            timing = {"job_status": job["status"], "job_error": job.get("error"), "seconds_total": round(elapsed, 2),
                      "pages": len(items), "seconds_per_page": round(elapsed / max(1, len(items)), 2)}
    return rows, timing


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    graded = [r for r in rows if r["human_total"] is not None]
    summary: dict[str, Any] = {"answers": len(rows), "answers_with_human_grade": len(graded)}
    summary["agreement"] = {
        k: grade_agreement([r["human_total"] for r in sub], [r["model_total"] for r in sub], max(r["possible"] for r in sub) or 1.0)
        for k in ("written", "mcq") if (sub := [r for r in graded if r["kind"] == k])
    }
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in graded:
        groups[r["question_id"]].append(r)
    summary["agreement_by_question"] = {
        qid: grade_agreement([r["human_total"] for r in sub], [r["model_total"] for r in sub], max(r["possible"] for r in sub) or 1.0)
        for qid, sub in sorted(groups.items())
    }
    if graded:
        summary["flagging"] = flagging_metrics(graded, "flagged")
    if (mcq := [r for r in rows if r["kind"] == "mcq" and r["gt_case"] is not None]):
        summary["mcq_detection"] = mcq_accuracy([{"selected": r["gt_selected"], "mcq_case": r["gt_case"]} for r in mcq], [{"selected": r["mcq_selected"]} for r in mcq])
    summary["pipeline_errors"] = sum(1 for r in rows if r["pipeline_error"])
    reason_counts: dict[str, int] = defaultdict(int)
    for r in rows:
        for reason in r["reasons"]:
            reason_counts[reason] += 1
    summary["flag_reasons"] = dict(sorted(reason_counts.items()))
    return summary


def run(dirs: Sequence[Path] = DEFAULT_DIRS, live: bool = False, model: str | None = None, output_path: Path | None = None) -> dict[str, Any]:
    items = load_dataset(dirs)
    if not items:
        raise SystemExit("No dataset found. Run build_demo_exam.py and generate_synthetic_sheets.py first.")
    rubric_path = REPO / "data" / "demo" / "rubric.txt"
    rubric = rubric_path.read_text(encoding="utf-8") if rubric_path.exists() else DEFAULT_RUBRIC
    if live:
        from app.services.ollama_client import OllamaClient
        status = OllamaClient().status(model or "qwen2.5:3b")
        if not (status["connected"] and status["modelAvailable"]):
            raise SystemExit(f"Live run needs Ollama with the model installed: {status['error']}")
    rows, timing = run_pipeline(items, live, rubric, model)
    sources: dict[str, int] = defaultdict(int)
    for _, _, src in items:
        sources[src] += 1
    report = {
        "description": ("LIVE run: real Ollama and TrOCR. " if live else "OFFLINE run: fake keyword grader + ground-truth HTR checks plumbing; MCQ and preprocessing are real. ") + "All sheets are synthetic.",
        "mode": "live" if live else "offline", "model": model or ("qwen2.5:3b" if live else "fake-keyword-grader"),
        "dataset": {"sheets": len(items), "by_source": dict(sources)}, "timing": timing, "summary": summarize(rows), "rows": rows,
    }
    out = output_path or (REPO / "results" / ("task15_end_to_end_live.json" if live else "task15_end_to_end.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Task 15 end-to-end backend pipeline evaluation.")
    p.add_argument("--live", action="store_true"); p.add_argument("--model", default=None)
    p.add_argument("--data", nargs="*", type=Path, default=None)
    rep = run(p.parse_args().data or DEFAULT_DIRS, live=p.parse_args().live, model=p.parse_args().model)
    print(f"Mode: {rep['mode']} · sheets: {rep['dataset']['sheets']} · errors: {rep['summary']['pipeline_errors']}")

