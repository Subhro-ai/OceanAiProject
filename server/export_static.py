"""Writes the committed runs as static JSON next to a static web build, for hosting without a server.

    cd web && npm run build:static && cd ..
    uv run python -m server.export_static web/dist-static
"""

import json
import shutil
import sys
from pathlib import Path

from server.app import RUNS, get_run, list_runs

ARTIFACTS = ["agent.json", "report.md", "requirements.md", "evals.json", "scorecard.json", "iterations.jsonl"]


def export(out: Path):
    data = out / "data"
    shutil.rmtree(data, ignore_errors=True)
    (data / "runs").mkdir(parents=True)
    runs = list_runs()
    (data / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    for r in runs:
        name = r["name"]
        (data / "runs" / f"{name}.json").write_text(json.dumps(get_run(name)), encoding="utf-8")
        (data / "runs" / name).mkdir()
        for a in ARTIFACTS:
            if (RUNS / name / a).exists():
                shutil.copy(RUNS / name / a, data / "runs" / name / a)
    print(f"{len(runs)} runs -> {data}")


if __name__ == "__main__":
    export(Path(sys.argv[1] if len(sys.argv) > 1 else "web/dist-static"))
