import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import gsap from "gsap";

import { api, BuildEvent } from "../lib/api";
import { reducedMotion } from "../lib/motion";

const STEPS = [
  { key: "intake", name: "Interview" },
  { key: "groundability", name: "Groundability" },
  { key: "checkpoint", name: "Sign-off" },
  { key: "generate", name: "Generate agent" },
  { key: "evals", name: "Generate evals" },
  { key: "tournament", name: "Prompt tournament" },
  { key: "baseline", name: "Test and fix" },
  { key: "holdout", name: "Holdout" },
  { key: "audit", name: "Judge audit" },
  { key: "done", name: "Report" },
];

type Case = { label: string; case_id: string; passed: boolean; question: string; reasons: string[] };

export default function Build() {
  const { job = "" } = useParams();
  const [params] = useSearchParams();
  const run = params.get("run") ?? "";
  const [events, setEvents] = useState<BuildEvent[]>([]);
  const feed = useRef<HTMLDivElement>(null);

  useEffect(() => api.events(job, (e) => setEvents((prev) => (prev.some((p) => p.seq === e.seq) ? prev : [...prev, e]))), [job]);

  const state = useMemo(() => {
    const stages: Record<string, "start" | "done" | "error"> = {};
    const cases: Case[] = [];
    const iterations: any[] = [];
    const changes: any[] = [];
    let question: any = null;
    let checkpoint: any = null;
    let finished = false;
    let error = "";
    let summary: any = null;
    for (const e of events) {
      const d = e.data;
      if (e.kind === "stage") {
        stages[d.name] = d.status;
        if (d.name === "done") summary = d;
      } else if (e.kind === "case") cases.push(d);
      else if (e.kind === "iteration") iterations.push(d);
      else if (e.kind === "changes") changes.push(d);
      else if (e.kind === "question") question = { ...d, seq: e.seq };
      else if (e.kind === "answer") question = null;
      else if (e.kind === "checkpoint") checkpoint = d;
      else if (e.kind === "finished") finished = true;
      else if (e.kind === "error") error = d.message;
    }
    if (stages.checkpoint === "done") checkpoint = null;
    return { stages, cases, iterations, changes, question, checkpoint, finished, error, summary };
  }, [events]);

  // new case cells pop in; that is the main "something happened" signal on this page
  useEffect(() => {
    if (reducedMotion() || !feed.current) return;
    const last = feed.current.querySelector(".cell:last-child");
    if (last) gsap.from(last, { scale: 0.2, opacity: 0, duration: 0.5, ease: "back.out(2)" });
  }, [state.cases.length]);

  const stepStatus = (key: string) => {
    if (key === "baseline") {
      if (state.stages.holdout) return "done";
      return state.stages.baseline ? "start" : undefined;
    }
    return state.stages[key];
  };

  const rows = useMemo(() => {
    const by: Record<string, Case[]> = {};
    state.cases.forEach((c) => (by[c.label] ??= []).push(c));
    return Object.entries(by);
  }, [state.cases]);

  return (
    <div className="build">
      <aside className="build-steps">
        <p className="label">Run</p>
        <h1 className="build-title mono">{run || job}</h1>
        <ol>
          {STEPS.filter((s) => (s.key === "checkpoint" || s.key === "tournament" ? state.stages[s.key] : true)).map((s) => {
            const st = stepStatus(s.key);
            return (
              <li key={s.key} className={`step step-${st ?? "pending"}`}>
                <span className="step-dot" aria-hidden />
                <span>{s.name}</span>
                <span className="label">{st === "done" ? "done" : st === "start" ? "running" : st === "error" ? "error" : ""}</span>
              </li>
            );
          })}
        </ol>
        {state.finished && (
          <Link className="btn btn-heat btn-wide" to={`/runs/${run}`}>
            Open the report <span aria-hidden>→</span>
          </Link>
        )}
        {state.error && <p className="notice notice-fail">The run stopped: {state.error}</p>}
      </aside>

      <section className="build-feed" ref={feed} aria-live="polite">
        {/* keyed per question, or the next card would inherit the previous one's "sent" state */}
        {state.question && <QuestionCard key={state.question.seq} job={job} q={state.question} />}
        {state.checkpoint && <CheckpointCard job={job} cp={state.checkpoint} />}

        {events.length === 0 && <p className="label">connecting…</p>}
        {state.summary && (
          <div className="build-summary">
            <p className="label">Finished</p>
            <p className="mono">{state.summary.baseline}</p>
            <p className="mono heat">{state.summary.final}</p>
            <p className="section-aside">{state.summary.stop_reason}</p>
          </div>
        )}

        {rows.map(([label, cs]) => {
          const it = state.iterations.find((i) => `iter${i.n}` === label);
          const ch = state.changes.find((c) => `iter${c.iteration}` === label);
          return (
            <div className="lane" key={label}>
              <div className="lane-head">
                <span className="label">{label.replace("iter", "iteration ")}</span>
                <span className="mono">
                  {cs.filter((c) => c.passed).length}/{cs.length}
                </span>
                {it && <span className={`label ${it.kept ? "heat" : ""}`}>{it.note}</span>}
              </div>
              {ch && (
                <ul className="fixes">
                  {ch.changes.map((c: any, i: number) => (
                    <li key={i}>
                      <span className="tag">{c.category.replace("_", " ")}</span>
                      <span className="mono">{c.target}</span>
                      <span>{c.rationale}</span>
                    </li>
                  ))}
                </ul>
              )}
              <div className="cells">
                {cs.map((c) => (
                  <span
                    key={c.case_id}
                    className={`cell ${c.passed ? "cell-pass" : "cell-fail"}`}
                    title={`${c.case_id}: ${c.question}${c.reasons.length ? "\n" + c.reasons.join("; ") : ""}`}
                  >
                    <span className="visually-hidden">
                      {c.case_id} {c.passed ? "passed" : "failed"}
                    </span>
                  </span>
                ))}
              </div>
              {cs.filter((c) => !c.passed).slice(-3).map((c) => (
                <p key={c.case_id} className="lane-fail">
                  <span className="mono">{c.case_id}</span> {c.question} <span className="fail">{c.reasons.join("; ")}</span>
                </p>
              ))}
            </div>
          );
        })}
      </section>
    </div>
  );
}

function QuestionCard({ job, q }: { job: string; q: any }) {
  const [answer, setAnswer] = useState("");
  const [sent, setSent] = useState(false);
  const send = async (value: string) => {
    setSent(true);
    await api.answer(job, value);
  };
  return (
    <div className="card card-heat">
      <p className="label">The interviewer asks</p>
      <p className="card-q serif">{q.question}</p>
      <textarea rows={3} value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder={q.default} disabled={sent} />
      <div className="card-actions">
        <button className="btn btn-heat" disabled={sent || !answer.trim()} onClick={() => send(answer)}>
          Answer
        </button>
        <button className="btn" disabled={sent} onClick={() => send("")}>
          Use the default
        </button>
        <span className="label">default after {Math.round(q.timeout / 60)} min</span>
      </div>
    </div>
  );
}

function CheckpointCard({ job, cp }: { job: string; cp: any }) {
  const [text, setText] = useState(JSON.stringify(cp.requirements, null, 2));
  const [editing, setEditing] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const req = cp.requirements;

  const approve = async (edited: boolean) => {
    setError("");
    try {
      const body = edited ? JSON.parse(text) : null;
      setSent(true);
      await api.approve(job, body);
    } catch (e) {
      setSent(false);
      setError((e as Error).message);
    }
  };

  return (
    <div className="card card-heat">
      <p className="label">Sign off the requirements before anything is generated</p>
      <h2 className="h3">{req.agent_name}</h2>
      <p>{req.purpose}</p>
      <div className="cp-cols">
        <div>
          <p className="label">Must answer</p>
          <ul>
            {req.must_answer.map((t: any) => (
              <li key={t.name}>
                {t.name} <span className={`tag tag-${t.support}`}>{t.support}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="label">Must refuse</p>
          <ul>
            {req.must_refuse.map((t: any) => (
              <li key={t.name}>{t.name}</li>
            ))}
          </ul>
        </div>
      </div>
      {req.gaps.length > 0 && (
        <p className="notice notice-fail">
          Not covered by your documents, so the agent will decline: {req.gaps.map((g: any) => g.name).join(", ")}
        </p>
      )}
      {editing && <textarea className="mono json-edit" rows={16} value={text} onChange={(e) => setText(e.target.value)} />}
      {error && <p className="notice notice-fail">{error}</p>}
      <div className="card-actions">
        <button className="btn btn-heat" disabled={sent} onClick={() => approve(editing)}>
          {editing ? "Approve edited version" : "Approve"}
        </button>
        {!editing && (
          <button className="btn" disabled={sent} onClick={() => setEditing(true)}>
            Edit
          </button>
        )}
      </div>
    </div>
  );
}
