"""HTTP API for the factory UI and the chat runner.

    uv run uvicorn server.app:app --port 7860
"""

import asyncio
import json
import os
import queue
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from forge.agent.spec import AgentSpec
from forge.config import ROOT
from forge.docs.loader import SUPPORTED
from forge.evals.judge import CaseResult
from forge.optimize.critic import classify
from forge.intake.requirements import Requirements
from forge.llm import LLM
from forge.optimize.loop import Budget
from forge.runtime.agent import Agent

RUNS = Path(os.getenv("FORGE_RUNS_DIR", ROOT / "runs"))
UPLOADS = Path(os.getenv("FORGE_UPLOADS_DIR", ROOT / ".cache" / "uploads"))
DEMOS = ROOT / "demos"
WEB = ROOT / "web" / "dist"
ANSWER_TIMEOUT = 180
APPROVE_TIMEOUT = 600
MAX_UPLOAD_MB = 20

app = FastAPI(title="ForgeAI")


# jobs

class Job:
    def __init__(self, run_name: str):
        self.id = uuid.uuid4().hex[:10]
        self.run_name = run_name
        self.events: list[dict] = []
        self.status = "running"
        self.answers: queue.Queue = queue.Queue()
        self.approvals: queue.Queue = queue.Queue()
        self.lock = threading.Lock()

    def emit(self, kind: str, data: dict):
        with self.lock:
            self.events.append({"seq": len(self.events), "kind": kind, "data": data, "t": round(time.time(), 2)})

    def ask(self, question: str, default: str) -> str | None:
        self.emit("question", {"question": question, "default": default, "timeout": ANSWER_TIMEOUT})
        try:
            ans = self.answers.get(timeout=ANSWER_TIMEOUT)
        except queue.Empty:
            ans = None
        self.emit("answer", {"question": question, "answer": ans or default, "defaulted": not ans})
        return ans

    def approve(self, req: Requirements) -> Requirements:
        self.emit("checkpoint", {"requirements": json.loads(req.model_dump_json()), "markdown": req.to_markdown(),
                                 "timeout": APPROVE_TIMEOUT})
        try:
            decision = self.approvals.get(timeout=APPROVE_TIMEOUT)
        except queue.Empty:
            req.approved_by = "nobody (no response within the checkpoint timeout)"
            return req
        if decision.get("requirements"):
            req = Requirements.model_validate(decision["requirements"])
        req.approved_by = decision.get("by") or "requester (web)"
        return req


JOBS: dict[str, Job] = {}
BUILD_LOCK = threading.Lock()  # free-tier rate limits: one factory run at a time


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "run"


@app.post("/api/build")
async def start_build(
    brief: str = Form(""),
    demo: str = Form(""),
    interactive: bool = Form(False),
    tournament: int = Form(0),
    max_minutes: float = Form(0),
    files: list[UploadFile] = File(default=[]),
):
    if not BUILD_LOCK.acquire(blocking=False):
        raise HTTPException(409, "a factory run is already in progress; try again when it finishes")
    try:
        if demo:
            src = DEMOS / _slug(demo)
            if not (src / "brief.md").exists():
                raise HTTPException(404, f"no demo called {demo}")
            brief = brief or (src / "brief.md").read_text(encoding="utf-8")
            docs_dir = src / "docs"
            name = f"{_slug(demo)}-{time.strftime('%m%d-%H%M%S')}"
        else:
            if not brief.strip() or not files:
                raise HTTPException(400, "give a brief and at least one document")
            name = f"{_slug(brief[:30])}-{time.strftime('%m%d-%H%M%S')}"
            docs_dir = UPLOADS / name
            docs_dir.mkdir(parents=True, exist_ok=True)
            total = 0
            for f in files:
                fname = Path(f.filename or "file").name
                if Path(fname).suffix.lower() not in SUPPORTED:
                    continue
                data = await f.read()
                total += len(data)
                if total > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(413, f"uploads are limited to {MAX_UPLOAD_MB} MB")
                (docs_dir / fname).write_bytes(data)
            if not any(docs_dir.iterdir()):
                raise HTTPException(400, f"no supported documents ({', '.join(sorted(SUPPORTED))})")
    except Exception:
        BUILD_LOCK.release()
        raise

    job = Job(name)
    JOBS[job.id] = job

    def work():
        from forge.intake.interviewer import auto_answer
        from forge.pipeline import Incomplete, build

        try:
            build(brief, docs_dir, RUNS / name,
                  ask=job.ask if interactive else auto_answer,
                  approve=job.approve if interactive else None,
                  budget=Budget(max_minutes=max_minutes or None), tournament=tournament, emit=job.emit)
            job.status = "done"
            job.emit("finished", {"run": name})
        except Incomplete as e:
            job.status = "error"
            message = f"{e.reason[:300]}. The untested agent and a partial report are saved as run {name}."
            job.emit("error", {"message": message, "run": name})
        except Exception as e:
            job.status = "error"
            job.emit("error", {"message": str(e)[:500]})
        finally:
            BUILD_LOCK.release()

    threading.Thread(target=work, daemon=True).start()
    return {"job": job.id, "run": name}


@app.get("/api/build/{job_id}/events")
async def build_events(job_id: str, after: int = -1):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "unknown job")

    async def stream():
        seq = after
        while True:
            new = [e for e in job.events[seq + 1:]]
            for e in new:
                seq = e["seq"]
                yield {"id": str(seq), "event": e["kind"], "data": json.dumps(e)}
            if job.status != "running" and seq >= len(job.events) - 1:
                break
            await asyncio.sleep(0.4)

    return EventSourceResponse(stream(), ping=15)


class AnswerIn(BaseModel):
    answer: str = ""


@app.post("/api/build/{job_id}/answer")
def answer(job_id: str, body: AnswerIn):
    job = JOBS.get(job_id) or _404("unknown job")
    job.answers.put(body.answer)
    return {"ok": True}


class ApproveIn(BaseModel):
    requirements: dict | None = None
    by: str = ""


@app.post("/api/build/{job_id}/approve")
def approve(job_id: str, body: ApproveIn):
    job = JOBS.get(job_id) or _404("unknown job")
    if body.requirements:
        try:
            Requirements.model_validate(body.requirements)
        except Exception as e:
            raise HTTPException(422, f"requirements are not valid: {e}")
    job.approvals.put(body.model_dump())
    return {"ok": True}


def _404(msg):
    raise HTTPException(404, msg)


# runs

def _read(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _run_dir(name: str) -> Path:
    p = (RUNS / name).resolve()
    if RUNS.resolve() not in p.parents or not p.is_dir():
        raise HTTPException(404, "unknown run")
    return p


@app.get("/api/runs")
def list_runs():
    out = []
    if RUNS.exists():
        for d in sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            sc = _read(d / "scorecard.json")
            spec = _read(d / "agent.json")
            if not spec:
                continue
            out.append({
                "name": d.name,
                "agent": spec.get("name"),
                "description": spec.get("description", "")[:240],
                "tools": spec.get("tools", []),
                "baseline": (sc or {}).get("baseline", {}).get("overall"),
                "final": (sc or {}).get("final", {}).get("overall"),
                "iterations": (sc or {}).get("iterations"),
                "regression": (d / "regression.json").exists(),
            })
    return out


@app.get("/api/runs/{name}")
def get_run(name: str):
    d = _run_dir(name)
    its = []
    if (d / "iterations.jsonl").exists():
        its = [json.loads(x) for x in (d / "iterations.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    report = (d / "report.md").read_text(encoding="utf-8") if (d / "report.md").exists() else ""
    best = max([i["n"] for i in its if i["kept"]] or [0])
    why = {x["case_id"]: x for it in its for x in it.get("diagnoses", [])}
    why.update({x["case_id"]: x for x in _read(d / "final_diagnoses.json", []) or []})

    def annotate(rows):
        for r in rows:
            if not r.get("passed"):
                r["category"], r["evidence"] = classify(CaseResult.model_validate(r))
                r["why"] = why.get(r["case_id"], {}).get("why", "")
        return rows

    return {
        "name": name,
        "requirements": _read(d / "requirements.json"),
        "groundability": _read(d / "groundability.json", []),
        "agent": _read(d / "agent.json"),
        "baseline_agent": _read(d / "agents" / "agent.v1.json"),
        "evals": _read(d / "evals.json"),
        "iterations": its,
        "scorecard": _read(d / "scorecard.json"),
        "audit": _read(d / "judge_audit.json"),
        "tournament": _read(d / "tournament.json"),
        "regression": _read(d / "regression.json"),
        "results": {
            "final_dev": annotate(_read(d / "results" / f"dev_iter{best}.json", [])),
            "holdout": annotate(_read(d / "results" / "holdout_final.json", [])),
        },
        "report": report,
    }


@app.get("/api/runs/{name}/download/{artifact}")
def download(name: str, artifact: str):
    d = _run_dir(name)
    allowed = {"agent.json", "report.md", "requirements.md", "evals.json", "scorecard.json", "iterations.jsonl"}
    if artifact not in allowed:
        raise HTTPException(404, "not downloadable")
    return FileResponse(d / artifact, filename=f"{name}-{artifact}")


# chat

_AGENTS: dict[str, tuple[float, Agent]] = {}
_LLM: LLM | None = None


def _agent(name: str) -> Agent:
    global _LLM
    p = _run_dir(name) / "agent.json"
    if not p.exists():
        raise HTTPException(404, "this run has no finished agent yet")
    mtime = p.stat().st_mtime
    if name not in _AGENTS or _AGENTS[name][0] != mtime:
        _LLM = _LLM or LLM()
        _AGENTS[name] = (mtime, Agent(AgentSpec.load(p), _LLM))
    return _AGENTS[name][1]


class ChatIn(BaseModel):
    message: str
    history: list[tuple[str, str]] = []


@app.post("/api/runs/{name}/chat")
def chat(name: str, body: ChatIn):
    if not body.message.strip():
        raise HTTPException(400, "empty message")
    a = _agent(name).answer(body.message[:2000], body.history[-6:])
    return JSONResponse(json.loads(a.model_dump_json(exclude={"raw"})))


@app.get("/api/health")
def health():
    return {"ok": True, "busy": BUILD_LOCK.locked()}


# the built web UI, if present
if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (WEB / path).resolve()
        if path and WEB.resolve() in f.parents and f.is_file():
            return FileResponse(f)
        return FileResponse(WEB / "index.html")
