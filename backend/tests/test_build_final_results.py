import csv
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.build_final_results import build_all


def test_build_final_results_writes_tables_json_and_charts(tmp_path: Path) -> None:
    results_dir = REPO_ROOT / "results"
    bundle = build_all(results_dir, tmp_path)

    expected_files = [
        "summary_table.csv",
        "summary_table.md",
        "summary.json",
        "fig1_pipeline_metrics.png",
        "fig2_uncertainty_flagging.png",
        "fig3_corrections_curve.png",
        "fig4_appeal_stability.png",
        "fig5_class_analytics.png",
    ]
    for name in expected_files:
        target = tmp_path / name
        assert target.exists(), f"Missing output {name}"
        assert target.stat().st_size > 0, f"Empty output {name}"

    with (tmp_path / "summary_table.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(bundle["rows"]) >= 12
    assert any(r["task"] == "Task 3 (HTR)" and r["value"] == "Not measured" for r in rows)

    t04 = json.loads((results_dir / "task04_mcq_accuracy.json").read_text(encoding="utf-8"))
    summary_json = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary_json["raw"]["task04"]["combined_metrics"]["accuracy"] == t04["combined_metrics"]["accuracy"]
    assert summary_json["raw"]["task11"]["stability_rate"] == json.loads(
        (results_dir / "task11_appeal_stability.json").read_text(encoding="utf-8")
    )["summary"]["stability_rate"]

